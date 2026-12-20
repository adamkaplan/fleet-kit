"""Offline regression & golden-parity tests for compiled Lean `fleet-receiver-kernel` JSON-RPC.

Verifies:
  1. All checked-in golden vectors in `fsm/receiver-kernel/vectors.json` match the compiled native
     Lean `fleet-receiver-kernel` over JSON-RPC 2.0 (0 diffs).
  2. Absent or invalid kernel binaries fail closed (`KernelError`, 0 deliveries, 0 acks).
  3. Historical PG receipt drain routes to the exact receipt supervisor even when the worker's
     active supervisor changed (same session), synthesizes zero disk registrations, and emits
     zero duplicates after restart + lost ack.
  4. Container entrypoint startup policy verifies immutable root-owned code parent and code dir.
"""
import importlib.machinery
import importlib.util
import json
import os
import stat
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

TESTS_SWITCHBOARD_DIR = Path(__file__).resolve().parent
REPO_ROOT = TESTS_SWITCHBOARD_DIR.parents[1]
if str(TESTS_SWITCHBOARD_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_SWITCHBOARD_DIR))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(REPO_ROOT / "bin") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "bin"))
if str(REPO_ROOT / "cloud" / "switchboard") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "cloud" / "switchboard"))

from support.core import Base
from fleetkit.core import receiver_kernel as rk
from fleetkit.core.kernel_client import KernelError
import aca_switchboard_entry as entry

_SB_LOADER = importlib.machinery.SourceFileLoader("sb_rk_unit", str(REPO_ROOT / "bin" / "fleet-switchboard"))
sb_mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("sb_rk_unit", _SB_LOADER))
_SB_LOADER.exec_module(sb_mod)

_SV_LOADER = importlib.machinery.SourceFileLoader("sv_rk_unit", str(REPO_ROOT / "tools" / "in-cluster-switchboard-server"))
sv_mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("sv_rk_unit", _SV_LOADER))
_SV_LOADER.exec_module(sv_mod)

VECTORS_PATH = REPO_ROOT / "fsm" / "receiver-kernel" / "vectors.json"


class _DummyDiscovery:
    def __init__(self, agents):
        self.agents = agents
        self.problems = []


class _DummyObs:
    def __init__(self, name, session_id, fleet):
        self.name = name
        self.session_id = session_id
        self.fleet = fleet


class TestReceiverKernel(Base):
    def test_checked_in_golden_vectors_zero_diff_over_json_rpc(self):
        vectors = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))["vectors"]
        self.assertGreaterEqual(len(vectors), 15)
        for v in vectors:
            with self.subTest(vector=v["id"]):
                p = v["params"]
                if v["method"] == "receiver.drain_route":
                    got = rk.decide_drain_route(
                        p["lookup_status"], p["active_session"], p["active_supervisor"],
                        p["receipt_session"], p["receipt_supervisor"],
                    )
                elif v["method"] == "receiver.entry_policy":
                    got = rk.decide_entry_policy(
                        p["uid"], p["code_parent_uid"], p["code_parent_writable"],
                        p["code_dir_uid"], p["code_dir_writable"],
                        p["pinned_sha"], p["auth_secret_present"], p["auth_secret_raw"],
                        code_parent_is_dir=p["code_parent_is_dir"],
                        code_dir_is_dir=p["code_dir_is_dir"],
                    )
                else:
                    self.fail(f"unexpected vector method: {v['method']}")
                self.assertEqual(got, v["expected"])

    def test_absent_and_invalid_kernel_fail_closed(self):
        with self.assertRaises(KernelError):
            rk.decide_drain_route("absent", "", "", "ses_1", "cos", binary="/nonexistent/fleet-kernel")

        with tempfile.TemporaryDirectory() as td:
            bad_bin = Path(td) / "bad-kernel"
            bad_bin.write_text("#!/bin/sh\necho 'not-json'\n", encoding="utf-8")
            os.chmod(str(bad_bin), 0o755)
            with self.assertRaises(KernelError):
                rk.decide_drain_route("absent", "", "", "ses_1", "cos", binary=str(bad_bin))

            bad_schema = Path(td) / "bad-schema-kernel"
            bad_schema.write_text(
                "#!/bin/sh\nread line\necho '{\"jsonrpc\":\"2.0\",\"id\":1,\"result\":{\"action\":\"deliver_in_memory\",\"supervisor\":\"cos\",\"synthesize_disk_registration\":true}}'\n",
                encoding="utf-8",
            )
            os.chmod(str(bad_schema), 0o755)
            with self.assertRaises(KernelError):
                rk.decide_drain_route("absent", "", "", "ses_1", "cos", binary=str(bad_schema))

            # Drain with absent kernel fails closed: 0 deliveries, 0 acks.
            now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            acked = []

            class _Store:
                def pending_facts(self, sup=""):
                    return [{"sender": "w1", "session": "s1", "id": "r1", "fact_key": "fk1", "supervisor": "cos", "status": "done", "text": "hi", "updated_at": now_iso}]

                def lookup_binding(self, w):
                    return {"authoritative": True, "found": False}

                def ack(self, *a):
                    acked.append(a)

            eng = mock.Mock()
            with mock.patch.dict(os.environ, {"FLEET_KERNEL_BIN": "/nonexistent/fleet-kernel"}), \
                 mock.patch.object(sv_mod, "SHADOW_SUMMARY", {"mode": "active"}):
                res = sv_mod.drain_pending_floor_reports(_Store(), eng, state_dir=td, v1_state={"pane_outbox": []})
            self.assertEqual(res["drained"], 0)
            self.assertEqual(res["acked"], 0)
            self.assertEqual(acked, [])
            eng.send_fact.assert_not_called()

    def test_exact_receipt_supervisor_when_active_supervisor_changed_and_no_dup_after_restart_lost_ack(self):
        with tempfile.TemporaryDirectory() as td:
            sdir = Path(td)
            now_ts = 1700100000.0
            fresh_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now_ts - 30))
            # Worker w-chg has SAME session ses_1, but its active supervisor changed from "cos" -> "boss2".
            # Worker w-abs is absent (finished session).
            facts = [
                {"sender": "w-chg", "session": "ses_1", "id": "r-chg", "fact_key": "fkchg", "supervisor": "cos", "status": "done", "text": "for cos only", "issue": "74", "kind": "attention", "updated_at": fresh_iso},
                {"sender": "w-abs", "session": "ses_old", "id": "r-abs", "fact_key": "fkabs", "supervisor": "cos", "status": "done", "text": "absent worker", "issue": "74", "kind": "attention", "updated_at": fresh_iso},
            ]
            lookup_map = {
                "w-chg": {"authoritative": True, "found": True, "binding": {"worker": "w-chg", "session_id": "ses_1", "work_id": "ses_1", "reports_to": "boss2"}},
                "w-abs": {"authoritative": True, "found": False},
            }
            acked = []
            fail_ack = [True]

            class _Store:
                def pending_facts(self, sup=""):
                    return [f for f in facts if f["id"] not in [a[2] for a in acked]]

                def lookup_binding(self, w):
                    return lookup_map[w]

                def ack(self, s, sess, rid):
                    if fail_ack[0]:
                        raise OSError("lost pg ack")
                    acked.append((s, sess, rid))

            delivered_keys_mem = set()
            sent_facts = []

            class _Eng:
                def now(self):
                    return now_ts

                def discover(self, moment):
                    return _DummyDiscovery({
                        "cos": _DummyObs("cos", "ses_cos", {"name": "cos", "role": "chief-of-staff"}),
                        "boss2": _DummyObs("boss2", "ses_boss2", {"name": "boss2", "role": "orchestrator"}),
                    })

                def delivered_keys(self, sid, since):
                    return (set(delivered_keys_mem) if sid == "ses_cos" else set(), True)

                def send_fact(self, fact, disc, now):
                    sent_facts.append((fact.key, fact.recipient, fact.sender))
                    delivered_keys_mem.add(fact.key)
                    return {"sent": True, "action": "wake", "key": fact.key, "recipient": fact.recipient}

            store = _Store()
            eng = _Eng()
            with mock.patch.dict(sv_mod.ENGINE_REF, {"sb_mod": sb_mod}), \
                 mock.patch.object(sv_mod, "SHADOW_SUMMARY", {"mode": "active"}), \
                 mock.patch.object(sv_mod.time, "time", return_value=now_ts):
                # Pass 1: delivers BOTH to exact receipt supervisor "cos" (NOT "boss2"!), loses PG ack!
                r1 = sv_mod.drain_pending_floor_reports(store, eng, state_dir=sdir, v1_state={"pane_outbox": []})
                self.assertEqual(r1["acked"], 0)
                self.assertEqual(sent_facts, [
                    ("report:w-chg:fkchg", "cos", "w-chg"),
                    ("report:w-abs:fkabs", "cos", "w-abs"),
                ])
                # Zero registration synthesis for absent worker; active worker keeps its active boss2 on disk.
                self.assertFalse((sdir / "cloud" / "w-abs.json").exists())
                self.assertEqual(json.loads((sdir / "cloud" / "w-chg.json").read_text())["reports_to"], "boss2")

                # Pass 2 (simulated container restart: fresh v1_state, PG ack now succeeds):
                # delivered_keys hits -> action=="dedup" -> acks both with ZERO duplicate send_fact calls!
                fail_ack[0] = False
                r2 = sv_mod.drain_pending_floor_reports(store, eng, state_dir=sdir, v1_state={"pane_outbox": []})
                self.assertEqual(r2["acked"], 2)
                self.assertEqual(len(sent_facts), 2)  # zero duplicates after restart + lost ack!

    def test_entry_policy_verifies_immutable_code_parent_and_dir(self):
        # Non-root code parent refused; root-owned non-writable parent+dir allowed.
        fake_root_ro = os.stat_result((stat.S_IFDIR | 0o755, 0, 0, 1, 0, 0, 0, 0, 0, 0))
        fake_worker_parent = os.stat_result((stat.S_IFDIR | 0o755, 0, 0, 1, 10001, 10001, 0, 0, 0, 0))
        fake_writable_parent = os.stat_result((stat.S_IFDIR | 0o775, 0, 0, 1, 0, 0, 0, 0, 0, 0))

        with mock.patch.object(os, "lstat", side_effect=[fake_worker_parent, fake_root_ro]):
            dec1 = entry.evaluate_startup_policy("/run/home/app", "sha123", True, "secret=SYNTH_1", uid=10001)
        self.assertFalse(dec1["allow"])
        self.assertEqual(dec1["reason"], "code_parent_not_immutable_root")

        with mock.patch.object(os, "lstat", side_effect=[fake_writable_parent, fake_root_ro]):
            dec2 = entry.evaluate_startup_policy("/run/home/app", "sha123", True, "secret=SYNTH_1", uid=10001)
        self.assertFalse(dec2["allow"])
        self.assertEqual(dec2["reason"], "code_parent_not_immutable_root")

        with mock.patch.object(os, "lstat", side_effect=[fake_root_ro, fake_root_ro]):
            dec3 = entry.evaluate_startup_policy("/run/home/app", "sha123", True, "agent=relay;secret=SYNTH_1", uid=10001)
        self.assertTrue(dec3["allow"])
        self.assertEqual(dec3["secret"], "SYNTH_1")

        # Symlink (non-directory) code parent or code dir refused even if root-owned & non-writable.
        fake_root_symlink = os.stat_result((stat.S_IFLNK | 0o755, 0, 0, 1, 0, 0, 0, 0, 0, 0))
        with mock.patch.object(os, "lstat", side_effect=[fake_root_symlink, fake_root_ro]):
            dec4 = entry.evaluate_startup_policy("/run/home/app", "sha123", False, "", uid=10001)
        self.assertFalse(dec4["allow"])
        self.assertEqual(dec4["reason"], "code_parent_not_immutable_root")

        with mock.patch.object(os, "lstat", side_effect=[fake_root_ro, fake_root_symlink]):
            dec5 = entry.evaluate_startup_policy("/run/home/app", "sha123", False, "", uid=10001)
        self.assertFalse(dec5["allow"])
        self.assertEqual(dec5["reason"], "code_dir_not_immutable_root")

    def test_concurrent_shared_kernel_calls_and_malformed_replies(self):
        import concurrent.futures

        # 1) Concurrent multi-threaded JSON-RPC exchanges sharing the cached KernelClient serialize cleanly.
        def _worker(idx):
            if idx % 2 == 0:
                res = rk.decide_drain_route("found", "ses_a", "boss2", "ses_a", "cos")
                return res == {"action": "deliver_in_memory", "supervisor": "cos", "synthesize_disk_registration": False}
            res = rk.decide_entry_policy(10001, 0, False, 0, False, "sha123", True, "secret=SYNTH_CONC")
            return res == {"allow": True, "secret": "SYNTH_CONC", "reason": ""}

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(_worker, range(64)))
        self.assertTrue(all(results), f"concurrent shared kernel calls failed: {results.count(False)} failures")

        # 2) Malformed / missing / mismatched supervisor replies fail closed with KernelError (zero fallback).
        for bad_reply in (
            {"action": "deliver_in_memory", "supervisor": "", "synthesize_disk_registration": False},
            {"action": "deliver_via_active", "supervisor": "", "synthesize_disk_registration": False},
            {"action": "deliver_in_memory", "supervisor": "evil-boss", "synthesize_disk_registration": False},
            {"action": "deliver_via_active", "supervisor": "boss2", "synthesize_disk_registration": False},
            {"action": "deliver_in_memory", "supervisor": "../cos", "synthesize_disk_registration": False},
        ):
            with mock.patch.object(rk, "_call_serialized", return_value=bad_reply):
                with self.assertRaises(KernelError):
                    rk.decide_drain_route("found", "ses_1", "cos", "ses_1", "cos")

        # 3) Allowed entry_policy with empty secret when auth_secret_present=True fails closed with KernelError.
        with mock.patch.object(rk, "_call_serialized", return_value={"allow": True, "secret": "", "reason": ""}):
            with self.assertRaises(KernelError):
                rk.decide_entry_policy(10001, 0, False, 0, False, "sha123", True, "secret=SYNTH")
