#!/usr/bin/env python3
"""Action A (owed-item surfacing without CoS) + Bounded Wait (02 Law 2a) via compiled Lean kernel."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
SB_PATH = REPO / "bin" / "fleet-switchboard"
WO_PATH = REPO / "tools" / "waiting_on.py"
VECTORS_PATH = REPO / "fsm" / "generic-exec-kernel" / "vectors.json"


def _load_mod(name: str, path: Path):
    if name in sys.modules:
        return sys.modules[name]
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    loader.exec_module(mod)
    return mod


def _write_private(path, text):
    Path(path).write_text(text, encoding="utf-8")
    os.chmod(path, 0o600)


class TestOwedDutyAndBoundedWait(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sb = _load_mod("sb_owed_duty_test", SB_PATH)
        cls.wo = _load_mod("wo_owed_duty_test", WO_PATH)
        cls.cw = cls.sb.load_module("cloud_worker").bind(vars(cls.sb))
        cls.cf = cls.cw.cloud_floor

    def test_lean_golden_vectors_replay_zero_diff(self) -> None:
        kernel_bin = os.environ.get("FLEET_EXEC_KERNEL_BIN") or ""
        self.assertTrue(kernel_bin and os.path.isfile(kernel_bin), "FLEET_EXEC_KERNEL_BIN must point to compiled Lean kernel")
        res = subprocess.run([kernel_bin, "--replay", str(VECTORS_PATH)], capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        summary = json.loads(res.stdout)
        self.assertEqual(summary["failures"], [])
        self.assertGreaterEqual(summary["total"], 100)
        self.assertEqual(summary["passed"], summary["total"])

    def test_no_cos_finished_job_dead_post_surfaces_after_30m_and_successor_at_20m_clears_and_receives_once(self) -> None:
        # Scenario A: NO cos anywhere, post dead when job finishes -> 0 entries at 20m, 1 human entry at 30m
        with tempfile.TemporaryDirectory() as d:
            state = Path(d)
            (state / "registry.json").write_text(json.dumps({"entries": {"post-alpha": {"session": "ses_1"}}}))
            t0 = 10000
            self.sb.record_owed_item(state, "job:w-1:res_1", "post-alpha", "finished job w-1 (done, result_id=res_1)", t0, repo="acme/api")

            eng = type("E", (), {"state_dir": state, "discovery": type("D", (), {"agents": {}, "problems": []})(), "config": {}})()
            # Minute 20 (1200s < 1800s): still in grace period -> 0 entries
            self.assertEqual(self.sb.owed_duty_pass(eng, t0 + 1200), [])
            # Minute 30 (1800s): 1 visible human entry with what is owed + restart command + stable since
            entries = self.sb.owed_duty_pass(eng, t0 + 1800)
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["tier"], "human")
            self.assertEqual(entries[0]["agent"], "post-alpha")
            self.assertIn("finished job w-1", entries[0]["headline"])
            self.assertIn("fleet-switchboard launch post-alpha --headless", entries[0]["headline"])
            since_30 = entries[0]["since"]
            # Minute 45: stable `since`
            entries_45 = self.sb.owed_duty_pass(eng, t0 + 2700)
            self.assertEqual(entries_45[0]["since"], since_30)

        # Scenario B: Successor starts at minute 20 -> finished job notice arrives ONCE, owed item cleared, 0 human entries at 30m
        with tempfile.TemporaryDirectory() as d:
            state = Path(d)
            (state / "cloud").mkdir()
            (state / "registry.json").write_text(json.dumps({"entries": {"post-beta": {"session": "ses_1"}}}))
            from fleetkit.exec_client.codec import compute_result_id
            wid_b = "wrk_0123456789abcdef01234567"
            rid_b = compute_result_id(wid_b, 1, "done", "b" * 64)
            (state / "cloud" / "w-beta.json").write_text(json.dumps({
                "worker": "w-beta", "backend": "floor", "exec_transport": "queue",
                "work_id": wid_b, "reports_to": "post-beta", "issue": 42, "repo": "acme/api",
            }))
            rcpt = {
                "schema": "workspec.result.v1", "seq": 1, "work_id": wid_b, "result_id": rid_b,
                "operation_id": "op_0123456789abcdef", "idempotency_key": "idem_beta_1", "owner": "acme-owner",
                "supervisor_id": "sup-acme-main", "supervisor_generation": 1, "origin": "direct",
                "parent_work_id": "", "client_label": "coder", "consumed": True, "acked": False,
                "ack_disposition": "", "ack_generation": 0, "terminal_state": "done", "error_code": "",
                "summary": "All checks passed", "resolved_rev": "a" * 40,
                "proof": {"requirement": "turn_evidence", "satisfied": True, "evidence_sha256": "b" * 64, "landed_sha": ""},
                "artifacts": [],
            }

            class _Tr:
                _supports_incremental_fetch = True

                def __init__(self):
                    self.cursor = 0
                    self.acked = []

                def register_supervisor(self, supervisor_id, registration_id, **kw):
                    return {"registered": True, "active_generation": 1, "last_acked_seq": self.cursor}

                def read_ack_cursor(self, supervisor_id):
                    return {"schema": "workspec.cursor.v1", "supervisor_id": supervisor_id, "active_generation": 1, "last_acked_seq": self.cursor}

                def fetch_pending_receipts_with_quarantine(self, *, supervisor_id, after_seq=0, **kw):
                    return ([rcpt] if after_seq < 1 else [], [])

                def ack_receipt(self, *, seq, **kw):
                    self.cursor = seq
                    self.acked.append(seq)
                    return {"acked": True, "last_acked_seq": self.cursor}

            post_alive = [False]
            delivered = []

            class _Eng:
                state_dir = state
                config = {}
                discovery = type("D", (), {"agents": {}, "problems": []})()

                def send(self, sender, recipient, text, issue=None, repo=None, dedup_key=None):
                    # NO cos anywhere! Only post-beta exists once successor starts at minute 20
                    if recipient == "post-beta" and post_alive[0]:
                        delivered.append((recipient, text))
                        return {"sent": True}
                    return {"sent": False}

            env = {
                "CW_FLOOR_URL": "https://floor.example.internal",
                "CW_FLOOR_EXEC_QUEUE": "1",
                "CW_FLOOR_EXEC_QUEUE_URL": "http://127.0.0.1:18080/q",
                "CW_FLOOR_EXEC_BLOB_URL": "http://127.0.0.1:18080/b",
                "CW_FLOOR_EXEC_OWNER": "acme-owner",
                "CW_FLOOR_EXEC_SUPERVISOR_ID": "sup-acme-main",
                "CW_SWITCHBOARD_AUTHORITY": "local",
            }
            tr = _Tr()
            eng = _Eng()
            runner = self.cf.ExecSupervisorRunner(state_dir=state, env=env)
            try:
                from tools import owed_items
                with mock.patch("fleetkit.exec_client.floor_adapter.build_exec_transport", return_value=tr):
                    # t=0: post-beta is dead, NO cos -> owed item recorded, cloud ACK proceeds (decoupled custody vs wake)
                    runner.tick(engine=eng)
                    self.assertEqual(delivered, [])
                    self.assertEqual(tr.acked, [1])
                    owed_before = owed_items.load_strict(state)
                    self.assertEqual(len(owed_before), 1)
                    # Minute 20: successor starts under same name post-beta -> owed_duty_pass delivers ONCE and clears!
                    post_alive[0] = True
                    self.assertEqual(self.sb.owed_duty_pass(eng, 10000 + 1200), [])
                    self.assertEqual(len(delivered), 1)
                    self.assertEqual(delivered[0][0], "post-beta")
                    self.assertEqual(owed_items.load_strict(state), {})
                    # Minute 30: 0 human entries and 0 duplicate deliveries!
                    self.assertEqual(self.sb.owed_duty_pass(eng, 10000 + 1800), [])
                    self.assertEqual(len(delivered), 1)
            finally:
                runner.close()

    def test_retired_and_unregistered_posts_with_owed_item_also_surface_after_30m(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            state = Path(d)
            (state / "retired.json").write_text(json.dumps({"post-retired": {"at": 9000}}))
            t0 = 10000
            self.sb.record_owed_item(state, "job:w-ret:res_r", "post-retired", "finished job w-ret", t0, repo="acme/api")
            self.sb.record_owed_item(state, "job:w-unr:res_u", "post-unregistered", "finished job w-unr", t0, repo="acme/api")
            eng = type("E", (), {"state_dir": state, "discovery": type("D", (), {"agents": {}, "problems": []})(), "config": {}})()
            self.assertEqual(self.sb.owed_duty_pass(eng, t0 + 1200), [])
            entries = self.sb.owed_duty_pass(eng, t0 + 1800)
            self.assertEqual(sorted(e["agent"] for e in entries), ["post-retired", "post-unregistered"])
            self.assertTrue(all(e["tier"] == "human" for e in entries))

    def test_two_posts_waiting_on_each_other_get_one_24h_periodic_check_each_and_no_spam(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            state = Path(d)
            (state / "registry.json").write_text(json.dumps({"entries": {"post-a": {"session": "s1"}, "post-b": {"session": "s2"}}}))
            self.wo.save(
                str(state / self.wo.FILE_NAME),
                {"post-a": ["issue:acme/api#101"], "post-b": ["issue:acme/api#102"]},
                _write_private,
            )
            sent = []

            class _Hub:
                def _read_one(self, repo, path, now, fresh=False):
                    return {"state": "open"}

            class _Eng:
                state_dir = state
                hub = _Hub()
                intents = None
                discovery = type("D", (), {"agents": {"post-a": object(), "post-b": object()}, "problems": []})()
                audit = None
                config = {}

                def send(self, sender, recipient, text, issue=None, repo=None, dedup_key=None):
                    sent.append((recipient, text))
                    return {"sent": True}

            eng = _Eng()
            t0 = 10000
            # t0: subscribed_at recorded, 0 wakes
            self.sb.waiting_on_pass(eng, float(t0))
            self.assertEqual(sent, [])
            # t0 + 23h59m: still silent
            self.sb.waiting_on_pass(eng, float(t0 + 86340))
            self.assertEqual(sent, [])
            # t0 + 24h: BOTH post-a and post-b get EXACTLY ONE "still open, check again" wake
            self.sb.waiting_on_pass(eng, float(t0 + 86400))
            self.assertEqual(sorted(r for r, _ in sent), ["post-a", "post-b"])
            for _, text in sent:
                self.assertIn("still open, check again", text)
            # t0 + 36h (< 24h since last wake): 0 additional wakes (at most once per period!)
            self.sb.waiting_on_pass(eng, float(t0 + 86400 + 43200))
            self.assertEqual(len(sent), 2)

    def test_missing_or_failed_lean_kernel_is_visible_and_surfaces_to_person_never_silent(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            state = Path(d)
            notes = []
            self.sb.record_owed_item(state, "job:w-k:res_k", "post-k", "finished job w-k", 10000, repo="acme/api")

            class _Eng:
                state_dir = state
                discovery = type("D", (), {"agents": {}, "problems": []})()
                config = {}

                def _note(self, event, subject, detail):
                    notes.append((event, detail))

            with mock.patch.dict(os.environ, {"FLEET_EXEC_KERNEL_BIN": "/nonexistent/path/to/missing-kernel"}):
                entries = self.sb.owed_duty_pass(_Eng(), 10500.0)
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["tier"], "human")
            self.assertIn("Lean kernel unavailable", entries[0]["headline"])
            self.assertIn("finished job w-k", entries[0]["headline"])
            self.assertTrue(any(ev == "waiting_on.kernel_unavailable" for ev, _ in notes))

    def test_with_cos_present_dead_post_successor_at_40m_and_other_post_unblocked(self) -> None:
        """Point 1: cos present, caretaker dead, job 1 finishes -> cos gets copy, job 2 for other-post
        arrives unblocked, 1 human entry at minute 30, successor starts at minute 40 -> receives job 1 ONCE
        and human entry disappears."""
        from fleetkit.exec_client.codec import compute_result_id
        from tools import owed_items

        with tempfile.TemporaryDirectory() as d:
            state = Path(d)
            (state / "cloud").mkdir()
            (state / "headless").mkdir()
            (state / "headless" / "caretaker.json").write_text(json.dumps({"name": "caretaker", "session": "ses_old"}))
            (state / "registry.json").write_text(
                json.dumps({
                    "entries": {
                        "caretaker": {"session": "ses_old", "role": "orchestrator", "dir": "/home/user/wt", "repo": "acme/api"},
                        "other-post": {"session": "ses_other"},
                        "cos": {"session": "ses_cos"},
                    }
                })
            )
            wid1 = "wrk_111111111111111111111111"
            wid2 = "wrk_222222222222222222222222"
            rid1 = compute_result_id(wid1, 1, "done", "1" * 64)
            rid2 = compute_result_id(wid2, 2, "done", "2" * 64)
            (state / "cloud" / "w-ct-1.json").write_text(json.dumps({
                "worker": "w-ct-1", "backend": "floor", "exec_transport": "queue",
                "work_id": wid1, "reports_to": "caretaker", "repo": "acme/api", "issue": 10,
            }))
            (state / "cloud" / "w-other-2.json").write_text(json.dumps({
                "worker": "w-other-2", "backend": "floor", "exec_transport": "queue",
                "work_id": wid2, "reports_to": "other-post", "repo": "acme/api", "issue": 11,
            }))
            rcpt1 = {
                "schema": "workspec.result.v1", "seq": 1, "work_id": wid1, "result_id": rid1,
                "operation_id": "op_1111111111111111", "idempotency_key": "idem_ct_1", "owner": "acme-owner",
                "supervisor_id": "sup-cos-test", "supervisor_generation": 1, "origin": "direct",
                "parent_work_id": "", "client_label": "coder", "consumed": True, "acked": False,
                "ack_disposition": "", "ack_generation": 0, "terminal_state": "done", "error_code": "",
                "summary": "job 1 done for caretaker", "resolved_rev": "a" * 40,
                "proof": {"requirement": "turn_evidence", "satisfied": True, "evidence_sha256": "1" * 64, "landed_sha": ""},
                "artifacts": [],
            }
            rcpt2 = {
                "schema": "workspec.result.v1", "seq": 2, "work_id": wid2, "result_id": rid2,
                "operation_id": "op_2222222222222222", "idempotency_key": "idem_other_2", "owner": "acme-owner",
                "supervisor_id": "sup-cos-test", "supervisor_generation": 1, "origin": "direct",
                "parent_work_id": "", "client_label": "coder", "consumed": True, "acked": False,
                "ack_disposition": "", "ack_generation": 0, "terminal_state": "done", "error_code": "",
                "summary": "job 2 done for other-post", "resolved_rev": "b" * 40,
                "proof": {"requirement": "turn_evidence", "satisfied": True, "evidence_sha256": "2" * 64, "landed_sha": ""},
                "artifacts": [],
            }

            class _Tr:
                _supports_incremental_fetch = True

                def __init__(self):
                    self.cursor = 0
                    self.acked: list[int] = []

                def register_supervisor(self, supervisor_id, registration_id, **kw):
                    return {"registered": True, "active_generation": 1, "last_acked_seq": self.cursor}

                def read_ack_cursor(self, supervisor_id):
                    return {"schema": "workspec.cursor.v1", "supervisor_id": supervisor_id, "active_generation": 1, "last_acked_seq": self.cursor}

                def fetch_pending_receipts_with_quarantine(self, *, supervisor_id, after_seq=0, **kw):
                    return ([r for r in (rcpt1, rcpt2) if r["seq"] > after_seq], [])

                def ack_receipt(self, *, seq, **kw):
                    self.cursor = seq
                    self.acked.append(seq)
                    return {"acked": True, "last_acked_seq": self.cursor}

            live_posts = {"chief-of-staff", "other-post"}
            delivered: list[tuple[str, str, str | None]] = []

            class _Eng:
                state_dir = state
                config = {}
                audit = None
                discovery = type("D", (), {"agents": {}, "problems": []})()

                def send(self, sender, recipient, text, issue=None, repo=None, dedup_key=None):
                    if recipient in live_posts:
                        delivered.append((recipient, text, dedup_key))
                        return {"sent": True}
                    return {"sent": False, "action": "hold"}

            env = {
                "CW_FLOOR_URL": "https://floor.example.internal",
                "CW_FLOOR_EXEC_QUEUE": "1",
                "CW_FLOOR_EXEC_QUEUE_URL": "http://127.0.0.1:18080/q",
                "CW_FLOOR_EXEC_BLOB_URL": "http://127.0.0.1:18080/b",
                "CW_FLOOR_EXEC_OWNER": "acme-owner",
                "CW_FLOOR_EXEC_SUPERVISOR_ID": "sup-cos-test",
                "CW_SWITCHBOARD_AUTHORITY": "local",
            }
            tr = _Tr()
            eng = _Eng()
            t0 = 1000.0
            runner = self.cf.ExecSupervisorRunner(state_dir=state, env=env)
            try:
                with mock.patch("fleetkit.exec_client.floor_adapter.build_exec_transport", return_value=tr), \
                     mock.patch("time.time", return_value=t0):
                    # Minute 0: job 1 finishes (caretaker dead -> cos gets copy, owed item persisted, cloud cursor advances),
                    # AND job 2 for other-post arrives immediately unblocked!
                    runner.tick(engine=eng)
                self.assertEqual(tr.acked, [1, 2])
                self.assertEqual([r for r, _, _ in delivered], ["chief-of-staff", "other-post"])
                self.assertIn(f"job:w-ct-1:{rid1}", owed_items.load_strict(state))

                # Minute 20 (<30m): still in grace -> 0 human entries
                self.assertEqual(self.sb.owed_duty_pass(eng, t0 + 1200.0), [])

                # Minute 30 (>=30m): 1 human entry for caretaker with working retire+launch command
                e30 = self.sb.owed_duty_pass(eng, t0 + 1800.0)
                self.assertEqual(len(e30), 1)
                self.assertEqual(e30[0]["tier"], "human")
                self.assertEqual(e30[0]["agent"], "caretaker")
                self.assertIn("retire caretaker --reason successor", e30[0]["headline"])
                self.assertIn("--agent orchestrator", e30[0]["headline"])
                self.assertIn("--dir /home/user/wt", e30[0]["headline"])

                # Minute 40: successor starts under the same name `caretaker` -> receives job 1 ONCE, entry disappears!
                live_posts.add("caretaker")
                e40 = self.sb.owed_duty_pass(eng, t0 + 2400.0)
                self.assertEqual(e40, [])
                ct_msgs = [(r, t, dk) for r, t, dk in delivered if r == "caretaker"]
                self.assertEqual(len(ct_msgs), 1)
                self.assertEqual(ct_msgs[0][2], rid1)
                self.assertEqual(owed_items.load_strict(state), {})

                # Minute 41: no duplicate delivery and no entries
                self.assertEqual(self.sb.owed_duty_pass(eng, t0 + 2460.0), [])
                self.assertEqual(len([1 for r, _, _ in delivered if r == "caretaker"]), 1)
            finally:
                runner.close()

    def test_corrupt_owed_items_file_kept_intact_and_surfaces_human_entry(self) -> None:
        """Point 3: unreadable owed-items.json is never silently empty, never overwritten, and surfaces a human entry."""
        from tools import owed_items

        with tempfile.TemporaryDirectory() as d:
            state = Path(d)
            bad_path = owed_items.owed_items_path(state)
            bad_path.write_text("{corrupt", encoding="utf-8")

            with self.assertRaises(owed_items.OwedItemsError):
                owed_items.record_owed_item(state, "job:w:r", post="p1", what="job w", first_failed_at=1000)
            self.assertEqual(bad_path.read_text(encoding="utf-8"), "{corrupt")

            notes = []

            class _Eng:
                state_dir = state
                discovery = type("D", (), {"agents": {}, "problems": []})()
                config = {}

                def _note(self, event, subject, detail):
                    notes.append((event, detail))

            entries = self.sb.owed_duty_pass(_Eng(), 1500.0)
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["tier"], "human")
            self.assertEqual(entries[0]["id"], "owed-items:unreadable")
            self.assertEqual(bad_path.read_text(encoding="utf-8"), "{corrupt")
            self.assertTrue(any(ev == "owed_duty.unreadable" for ev, _ in notes))

    def test_24h_periodic_wake_failure_says_still_open_not_closed_and_restart_hint_truthful(self) -> None:
        """Point 4: if a 24h periodic wake cannot be delivered while the issue is open, the entry says
        'still open' (never 'after ... closed') and names a working restart command."""
        with tempfile.TemporaryDirectory() as d:
            state = Path(d)
            (state / "registry.json").write_text(json.dumps({"entries": {"post-z": {"session": "sz", "role": "orchestrator", "dir": "/home/user/z", "repo": "acme/api"}}}))
            self.wo.save(str(state / self.wo.FILE_NAME), {"post-z": ["issue:acme/api#202"]}, _write_private)

            class _Hub:
                def _read_one(self, repo, path, now, fresh=False):
                    return {"state": "open"}

            class _Eng:
                state_dir = state
                hub = _Hub()
                intents = None
                discovery = type("D", (), {"agents": {}, "problems": []})()
                audit = None
                config = {}

                def send(self, sender, recipient, text, issue=None, repo=None, dedup_key=None):
                    return {"sent": False, "action": "hold"}

            eng = _Eng()
            t0 = 10000
            self.assertEqual(self.sb.waiting_on_pass(eng, float(t0)), [])
            # At 24h: periodic check-in fails -> enters 30m grace
            self.assertEqual(self.sb.waiting_on_pass(eng, float(t0 + 86400)), [])
            # At 24h + 30m: surfaces human entry truthfully naming 'still open' (NOT 'closed') and working launch flags
            e = self.sb.waiting_on_pass(eng, float(t0 + 86400 + 1800))
            self.assertEqual(len(e), 1)
            self.assertEqual(e[0]["tier"], "human")
            self.assertIn("still open", e[0]["headline"])
            self.assertNotIn("closed", e[0]["headline"])
            self.assertIn("--agent orchestrator", e[0]["headline"])
            self.assertIn("--dir /home/user/z", e[0]["headline"])
            self.assertIn("--repo acme/api", e[0]["headline"])


if __name__ == "__main__":
    unittest.main()
