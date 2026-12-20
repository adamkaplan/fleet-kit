"""Offline stdlib regression tests for durable /v1/report receipts, Switchboard.report dedup/defer,
bin/cloud_floor.py hooks, and tools/in-cluster-switchboard-server safety/locking/truthful-ack paths.

Auto-discovered and run by bin/test-switchboard via tests/switchboard/support/discovery.py (bind_discovered).
"""
import datetime as dt
import http.server
import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

TESTS_SWITCHBOARD_DIR = Path(__file__).resolve().parent
REPO_ROOT = TESTS_SWITCHBOARD_DIR.parents[1]
if str(TESTS_SWITCHBOARD_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_SWITCHBOARD_DIR))
if str(REPO_ROOT / "bin") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "bin"))

from support.core import Base

_SB_LOADER = importlib.machinery.SourceFileLoader("sb_rc_unit", str(REPO_ROOT / "bin" / "fleet-switchboard"))
sb_mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("sb_rc_unit", _SB_LOADER))
_SB_LOADER.exec_module(sb_mod)

_SV_LOADER = importlib.machinery.SourceFileLoader("sv_rc_unit", str(REPO_ROOT / "tools" / "in-cluster-switchboard-server"))
sv_mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("sv_rc_unit", _SV_LOADER))
_SV_LOADER.exec_module(sv_mod)
cf_mod = sv_mod.load_cloud_floor_module(sb_mod)


class _DummyDiscovery:
    def __init__(self, agents):
        self.agents = agents
        self.problems = []

    def missing(self, name):
        return f"{name} not found"


class _DummyObs:
    def __init__(self, name, session_id, fleet):
        self.name = name
        self.session_id = session_id
        self.fleet = fleet
        self.pane = None
        self.status = "idle"
        self.wrong_program = False
        self.problem = None
        self.conflict = None


class TestReceiverContinuity(Base):
    def setUp(self):
        super().setUp()
        real_bin = REPO_ROOT / "fsm" / "receiver-kernel" / ".lake" / "build" / "bin" / "fleet-receiver-kernel"
        fake_bin = REPO_ROOT / "tests" / "fixtures" / "fake_receiver_kernel.py"
        env_bin = os.environ.get("FLEET_KERNEL_BIN")
        chosen = env_bin if (env_bin and os.path.isfile(env_bin) and os.access(env_bin, os.X_OK)) else (
            str(real_bin) if (real_bin.is_file() and os.access(str(real_bin), os.X_OK)) else str(fake_bin)
        )
        self._kpatch = mock.patch.dict(os.environ, {"FLEET_KERNEL_BIN": chosen})
        self._kpatch.start()
        self.addCleanup(self._kpatch.stop)
    def _make_switchboard_engine(self, tmpdir, delivered_keys_fn=None, boss_session="ses_0000000000000001", v2=None):
        agents = {
            "cos": _DummyObs("cos", boss_session, {"name": "cos", "role": "chief-of-staff"}),
            "worker-1": _DummyObs(
                "worker-1", "ses_0000000000000002",
                {"name": "worker-1", "role": "coder", "reports_to": "cos"},
            ),
        }
        eng = object.__new__(sb_mod.Switchboard)
        eng.config = {
            "intent_repo": "acme/demo-repo",
            "github_repos": ["acme/demo-repo"],
            "rider_max_age_seconds": 3600,
            "v2_cache_seconds": 0,
        }
        eng.state_dir = Path(tmpdir)
        eng.light = False
        eng.intents = None
        eng.audit = None
        eng.actor = "daemon"
        eng.sources = ()
        eng._delivered = {}
        eng.v2 = v2
        eng.now = lambda: 1700000000.0
        eng.discover = lambda moment: _DummyDiscovery(agents)
        if delivered_keys_fn is not None:
            eng.delivered_keys = delivered_keys_fn
        sent_facts = []
        eng.send_fact = lambda fact, disc, now, waiting, folded=False: (
            sent_facts.append(fact) or {"sent": True, "action": "wake", "key": fact.key, "recipient": fact.recipient}
        )
        return eng, sent_facts

    def test_real_switchboard_report_deterministic_key_dedup_and_defer(self):
        with tempfile.TemporaryDirectory() as td:
            seen_calls = []

            def _dk_hit(sid, since):
                seen_calls.append((sid, since))
                return ({"report:worker-1:k1234"}, True)

            # 1) Deterministic report_key + delivered_keys hit returns action="dedup" with 0 sends,
            #    and passes exact (boss_session, now - 86400) arguments.
            eng, sent = self._make_switchboard_engine(td, _dk_hit)
            out = eng.report("worker-1", "done", "all good", report_key="k1234", require_dedup_history=True)
            self.assertEqual(out["action"], "dedup")
            self.assertTrue(out["sent"])
            self.assertEqual(len(sent), 0)
            self.assertEqual(seen_calls, [("ses_0000000000000001", 1700000000.0 - 86400)])

            # 2) Incomplete dedup history with require_dedup_history=True defers fail-closed.
            eng2, sent2 = self._make_switchboard_engine(td, lambda sid, since: (set(), False))
            out2 = eng2.report("worker-1", "done", "all good", report_key="k1234", require_dedup_history=True)
            self.assertEqual(out2["action"], "defer_dedup_unavailable")
            self.assertFalse(out2["sent"])
            self.assertEqual(len(sent2), 0)

            # 3) Same incomplete history with require_dedup_history=False proceeds with deterministic key.
            out3 = eng2.report("worker-1", "done", "all good", report_key="k1234", require_dedup_history=False)
            self.assertTrue(out3["sent"])
            self.assertEqual(sent2[0].key, "report:worker-1:k1234")

            # 4) Missing boss session_id with require_dedup_history=True defers fail-closed.
            eng3, sent3 = self._make_switchboard_engine(td, lambda sid, since: (set(), True), boss_session=None)
            out4 = eng3.report("worker-1", "done", "all good", report_key="k1234", require_dedup_history=True)
            self.assertEqual(out4["action"], "defer_dedup_unavailable")
            self.assertEqual(len(sent3), 0)

    def test_shadow_v2_message_pages_wired_through_real_delivered_keys_and_report(self):
        with tempfile.TemporaryDirectory() as td:
            v2 = sv_mod.ShadowV2("/nonexistent-snap.json", sb_mod)
            eng, sent = self._make_switchboard_engine(td, delivered_keys_fn=None, v2=v2)
            boss_sid = "ses_0000000000000001"

            # 1) Unsynced empty store after wipe -> real delivered_keys reports complete=False -> defer!
            with mock.patch.dict(sv_mod.V1_STATE, {"synthetic_messages": {}, "synthetic_messages_synced": False}):
                pages = list(v2.message_pages(boss_sid, 10, type="synthetic", max_pages=1))
                self.assertEqual(pages, [([], True)])
                keys, complete = eng.delivered_keys(boss_sid, 1700000000.0 - 86400)
                self.assertFalse(complete)
                out = eng.report("worker-1", "done", "all good", report_key="kwipe", require_dedup_history=True)
                self.assertEqual(out["action"], "defer_dedup_unavailable")
                self.assertEqual(len(sent), 0)

            # 2) Unsynced store WITH a single post-wipe message -> STILL complete=False -> defer!
            post_wipe_msg = {
                "id": "m1", "created_at": 1700000000000,
                "metadata": {"fleet": {"keys": ["report:other:999"]}},
            }
            with mock.patch.dict(sv_mod.V1_STATE, {"synthetic_messages": {boss_sid: [post_wipe_msg]}, "synthetic_messages_synced": False}):
                keys_u, complete_u = eng.delivered_keys(boss_sid, 1700000000.0 - 86400)
                self.assertFalse(complete_u)
                out_u = eng.report("worker-1", "done", "all good", report_key="kwipe", require_dedup_history=True)
                self.assertEqual(out_u["action"], "defer_dedup_unavailable")
                self.assertEqual(len(sent), 0)

            # 3) Synced store with matching key -> complete=True -> dedup (0 sends).
            dup_msg = {
                "id": "m2", "created_at": 1700000000000,
                "metadata": {"fleet": {"keys": ["report:worker-1:kwipe"]}},
            }
            with mock.patch.dict(sv_mod.V1_STATE, {"synthetic_messages": {boss_sid: [dup_msg]}, "synthetic_messages_synced": True}):
                pages_s = list(v2.message_pages(boss_sid, 10, type="synthetic", max_pages=1))
                self.assertEqual(pages_s, [([dup_msg], False)])
                out_dup = eng.report("worker-1", "done", "all good", report_key="kwipe", require_dedup_history=True)
                self.assertEqual(out_dup["action"], "dedup")
                self.assertEqual(len(sent), 0)

            # 4) Synced store without matching key -> complete=True -> delivers once.
            with mock.patch.dict(sv_mod.V1_STATE, {"synthetic_messages": {boss_sid: [post_wipe_msg]}, "synthetic_messages_synced": True}):
                out_fresh = eng.report("worker-1", "done", "all good", report_key="kfresh", require_dedup_history=True)
                self.assertTrue(out_fresh["sent"])
                self.assertEqual(len(sent), 1)
                self.assertEqual(sent[0].key, "report:worker-1:kfresh")

    def test_cloud_floor_hooks_on_v1_report_and_on_pane_ack(self):
        seen_report = []
        seen_acks = []
        st = {
            "pane_outbox": [{"id": 1, "to": "cos", "text": "hi"}],
            "on_v1_report": lambda auth, body, hdrs, state: (seen_report.append(auth["agent"]) or (200, {"recorded": True, "hook": True})),
            "on_pane_ack": lambda msgs: seen_acks.append([m["id"] for m in msgs]),
        }
        hdrs = {"X-Switchboard-Auth": "agent=worker-1;session=ses_0000000000000002;secret=sec1"}
        code, body = cf_mod.handle_switchboard_v1("POST", "/v1/report", hdrs, b'{"status":"done","text":"ok"}', "sec1", state=st)
        self.assertEqual(code, 200)
        self.assertTrue(body.get("hook"))
        self.assertEqual(seen_report, ["worker-1"])

        # Empty ack match must NOT invoke on_pane_ack.
        hdr_cos = {"X-Switchboard-Auth": "agent=cos;session=ses_0000000000000001;secret=sec1"}
        code_e, _ = cf_mod.handle_switchboard_v1("POST", "/v1/pane-ack", hdr_cos, b'{"ids":[999]}', "sec1", state=st)
        self.assertEqual(code_e, 200)
        self.assertEqual(seen_acks, [])

        # Matching id invokes on_pane_ack once with exact acked messages.
        code_a, _ = cf_mod.handle_switchboard_v1("POST", "/v1/pane-ack", hdr_cos, b'{"ids":[1]}', "sec1", state=st)
        self.assertEqual(code_a, 200)
        self.assertEqual(seen_acks, [[1]])

    def test_floor_http_store_rejects_bad_scheme_redirects_oversized_and_error_passthrough(self):
        with self.assertRaises(ValueError):
            sv_mod.FloorHttpReceiptStore("file:///etc/passwd", "sec1")

        class _H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path.startswith("/v1/floor/bindings/redir"):
                    self.send_response(302)
                    self.send_header("Location", "http://127.0.0.1:9/leak")
                    self.end_headers()
                    return
                if self.path.startswith("/v1/floor/bindings/big"):
                    data = b'{"x":"' + (b"a" * (sv_mod.FLOOR_BODY_CAP + 32)) + b'"}'
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if self.path.startswith("/v1/floor/bindings/err500"):
                    self.send_response(500)
                    self.end_headers()
                    self.wfile.write(b'{"error":"internal"}')
                    return
                self.send_response(404)
                self.end_headers()

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(n) if n else b"{}"
                payload = json.loads(raw.decode("utf-8"))
                rid = payload.get("id", "")
                if rid == "c409":
                    body = json.dumps({"outcome": "conflict", "error": "digest conflict"}).encode("utf-8")
                    self.send_response(409)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if rid == "c422":
                    body = json.dumps({"error": "bad supervisor"}).encode("utf-8")
                    self.send_response(422)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(500)
                self.end_headers()

            def log_message(self, *a):
                pass

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _H)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            secret = "topsecret_never_leak_999"
            store = sv_mod.FloorHttpReceiptStore(f"http://127.0.0.1:{srv.server_address[1]}", secret)
            with self.assertRaises(sv_mod.FloorHttpStatusError) as cm:
                store.lookup_binding("redir")
            self.assertEqual(cm.exception.status, 302)
            self.assertNotIn(secret, str(cm.exception))
            with self.assertRaises(OSError):
                store.lookup_binding("big")
            with self.assertRaises(sv_mod.FloorHttpStatusError) as cm5:
                store.lookup_binding("err500")
            self.assertEqual(cm5.exception.status, 500)
            self.assertNotIn(secret, str(cm5.exception))
            r409 = store.claim("w1", "s1", "c409", "d", "fk")
            self.assertEqual(r409.get("_http_status"), 409)
            self.assertEqual(r409.get("outcome"), "conflict")
            r422 = store.claim("w1", "s1", "c422", "d", "fk")
            self.assertEqual(r422.get("_http_status"), 422)
            self.assertEqual(r422.get("error"), "bad supervisor")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_durable_report_sanitization_binding_claim_outcomes_local_pane_and_local_store(self):
        with tempfile.TemporaryDirectory() as td:
            cloud_dir = Path(td) / "cloud"
            cloud_dir.mkdir(parents=True)
            (cloud_dir / "worker-1.json").write_text(json.dumps({
                "worker": "worker-1", "backend": "floor",
                "session": "ses_0000000000000002", "reports_to": "cos",
            }), encoding="utf-8")
            report_calls = []
            eng = mock.MagicMock()
            eng.report = lambda sender, st, text, issue=None, report_key=None, require_dedup_history=False: (
                report_calls.append((sender, st, text, report_key)) or {"sent": True, "action": "wake"}
            )

            # 1) Mismatched session binding -> 422.
            c_mis, _ = sv_mod.handle_v1_report_durable(
                {"agent": "worker-1", "session": "ses_9999999999999999"},
                {"status": "done", "text": "hello"},
                {"X-Switchboard-Report-Id": "r1"},
                {}, state_dir=td, eng=eng, sb_mod=sb_mod,
            )
            self.assertEqual(c_mis, 422)

            # 2) Empty bound_session on existing cloud record -> 422 (R-SEC-8).
            (cloud_dir / "worker-empty.json").write_text(json.dumps({
                "worker": "worker-empty", "backend": "floor", "session": "", "reports_to": "cos",
            }), encoding="utf-8")
            c_emp, _ = sv_mod.handle_v1_report_durable(
                {"agent": "worker-empty", "session": "ses_0000000000000002"},
                {"status": "done", "text": "hello"},
                {"X-Switchboard-Report-Id": "r-emp"},
                {}, state_dir=td, eng=eng, sb_mod=sb_mod,
            )
            self.assertEqual(c_emp, 422)

            # 3) Mismatched digest header -> 400.
            c_dig, _ = sv_mod.handle_v1_report_durable(
                {"agent": "worker-1", "session": "ses_0000000000000002"},
                {"status": "done", "text": "hello"},
                {"X-Switchboard-Report-Id": "r1", "X-Switchboard-Report-Digest": "0" * 64},
                {}, state_dir=td, eng=eng, sb_mod=sb_mod,
            )
            self.assertEqual(c_dig, 400)

            # 4) ANSI escape + control chars + secret shape scrubbed, "withdrawn" -> kind="rider",
            #    and _in_state_lock defers drain into _pending_immediate_drain.
            committed_calls = []

            class _FakeStore:
                def __init__(self, outcome, bad_commit=False):
                    self.outcome = outcome
                    self.bad_commit = bad_commit
                    self.claimed_text = None

                def claim(self, sender, session, rid, digest, fk, supervisor="", status="", text="", issue=""):
                    self.claimed_text = text
                    return {"outcome": self.outcome, "receipt": {"id": rid, "digest": digest}}

                def commit(self, sender, session, rid, digest, kind, supervisor=""):
                    committed_calls.append((rid, kind))
                    if self.bad_commit:
                        return {"receipt": {}}
                    return {"receipt": {"id": rid, "kind": kind, "committed": True}}

                def pending_facts(self, sup=""):
                    return []

            st_ok = _FakeStore("claimed")
            locked_state = {"_in_state_lock": True}
            c_ok, _ = sv_mod.handle_v1_report_durable(
                {"agent": "worker-1", "session": "ses_0000000000000002"},
                {"status": "withdrawn", "text": "\x1b[31mhi\x1b[0m\x07 token=supersecretvalue"},
                {"X-Switchboard-Report-Id": "r-wd"},
                locked_state, state_dir=td, eng=eng, sb_mod=sb_mod, receipt_store=st_ok,
            )
            self.assertEqual(c_ok, 200)
            self.assertNotIn("\x1b", st_ok.claimed_text)
            self.assertNotIn("\x07", st_ok.claimed_text)
            self.assertNotIn("supersecretvalue", st_ok.claimed_text)
            self.assertEqual(committed_calls[-1], ("r-wd", "rider"))
            self.assertIn("_pending_immediate_drain", locked_state)

            # 5) Malformed commit response fails closed with 503.
            c_badc, _ = sv_mod.handle_v1_report_durable(
                {"agent": "worker-1", "session": "ses_0000000000000002"},
                {"status": "done", "text": "hello"},
                {"X-Switchboard-Report-Id": "r-badc"},
                {"_defer_auto_drain": True}, state_dir=td, eng=eng, sb_mod=sb_mod,
                receipt_store=_FakeStore("claimed", bad_commit=True),
            )
            self.assertEqual(c_badc, 503)

            # 6) Completeness test derived from sv_mod.CLAIM_OUTCOMES + unknown mutant.
            expected = {"claimed": 200, "in_progress": 200, "replayed": 200, "conflict": 409, "unexpected_value": 503}
            self.assertTrue(set(sv_mod.CLAIM_OUTCOMES) <= set(expected))
            for outcome_name, want_code in expected.items():
                with self.subTest(outcome=outcome_name):
                    before = len(committed_calls)
                    c_code, _ = sv_mod.handle_v1_report_durable(
                        {"agent": "worker-1", "session": "ses_0000000000000002"},
                        {"status": "done", "text": "hello"},
                        {"X-Switchboard-Report-Id": f"r-{outcome_name}"},
                        {"_defer_auto_drain": True}, state_dir=td, eng=eng, sb_mod=sb_mod,
                        receipt_store=_FakeStore(outcome_name),
                    )
                    self.assertEqual(c_code, want_code)
                    if outcome_name not in ("claimed", "in_progress"):
                        self.assertEqual(len(committed_calls), before)

            # 7) Relayed local-pane agent in state["pane_state"] succeeds even when FloorHttpReceiptStore
            #    and binding_lookup_fn are configured (never rejected with 422).
            pane_st = {"pane_state": {"local-pane-agent": {"session_id": "ses_local_1"}}}
            c_lp, ans_lp = sv_mod.handle_v1_report_durable(
                {"agent": "local-pane-agent", "session": "ses_local_1"},
                {"status": "done", "text": "from local pane"},
                {"X-Switchboard-Report-Id": "r-lp-1"},
                pane_st, state_dir=td, eng=eng, sb_mod=sb_mod,
                receipt_store=_FakeStore("claimed"),
                binding_lookup_fn=lambda w: None,
            )
            self.assertEqual(c_lp, 200)
            self.assertTrue(ans_lp["recorded"])

            # 8) Local report-receipts.json write-ahead, replay (no duplicate eng.report), conflict (409),
            #    corrupt JSON (503), oversized file (503), and pruning on save.
            before_lp = len(report_calls)
            c_l1, ans_l1 = sv_mod.handle_v1_report_durable(
                {"agent": "worker-1", "session": "ses_0000000000000002"},
                {"status": "done", "text": "local-first"},
                {"X-Switchboard-Report-Id": "r-local-1"},
                {}, state_dir=td, eng=eng, sb_mod=sb_mod,
            )
            self.assertEqual(c_l1, 200)
            self.assertTrue(ans_l1["receipt"]["committed"])
            self.assertEqual(len(report_calls), before_lp + 1)

            c_l2, _ = sv_mod.handle_v1_report_durable(
                {"agent": "worker-1", "session": "ses_0000000000000002"},
                {"status": "done", "text": "local-first"},
                {"X-Switchboard-Report-Id": "r-local-1"},
                {}, state_dir=td, eng=eng, sb_mod=sb_mod,
            )
            self.assertEqual(c_l2, 200)
            self.assertEqual(len(report_calls), before_lp + 1)  # replayed without re-running eng.report

            c_l3, _ = sv_mod.handle_v1_report_durable(
                {"agent": "worker-1", "session": "ses_0000000000000002"},
                {"status": "done", "text": "local-conflict"},
                {"X-Switchboard-Report-Id": "r-local-1"},
                {}, state_dir=td, eng=eng, sb_mod=sb_mod,
            )
            self.assertEqual(c_l3, 409)

            # Local fallback without X-Switchboard-Report-Id returns committed=False.
            c_no_id, ans_no_id = sv_mod.handle_v1_report_durable(
                {"agent": "worker-1", "session": "ses_0000000000000002"},
                {"status": "done", "text": "ephemeral"},
                {}, {}, state_dir=td, eng=eng, sb_mod=sb_mod,
            )
            self.assertEqual(c_no_id, 200)
            self.assertFalse(ans_no_id["receipt"]["committed"])

            # _save_receipts prunes oldest committed entries when exceeding RECEIPTS_MAX_BYTES.
            big_receipts = {
                f"k{i}": {"committed": True, "ts": f"2026-01-01T00:00:{i:02d}Z", "pad": "x" * 20000}
                for i in range(20)
            }
            sv_mod._save_receipts(td, big_receipts)
            self.assertLessEqual(sv_mod._receipts_path(td).stat().st_size, sv_mod.RECEIPTS_MAX_BYTES)
            loaded_pruned = sv_mod._load_receipts(td)
            self.assertIn("k19", loaded_pruned)
            self.assertNotIn("k0", loaded_pruned)

            # Corrupt and oversized report-receipts.json fail closed with 503.
            sv_mod._receipts_path(td).write_text("{corrupt", encoding="utf-8")
            c_badjson, _ = sv_mod.handle_v1_report_durable(
                {"agent": "worker-1", "session": "ses_0000000000000002"},
                {"status": "done", "text": "x"},
                {"X-Switchboard-Report-Id": "r-badjson"},
                {}, state_dir=td, eng=eng, sb_mod=sb_mod,
            )
            self.assertEqual(c_badjson, 503)

            sv_mod._receipts_path(td).write_bytes(b"{" + b" " * (sv_mod.RECEIPTS_MAX_BYTES + 10) + b"}")
            with self.assertRaises(ValueError):
                sv_mod._load_receipts(td)

            # Corrupt cloud binding file returns 503 (never 422).
            (cloud_dir / "worker-1.json").write_text("{corrupt", encoding="utf-8")
            c_corrupt, _ = sv_mod.handle_v1_report_durable(
                {"agent": "worker-1", "session": "ses_0000000000000002"},
                {"status": "done", "text": "hello"},
                {"X-Switchboard-Report-Id": "r-corrupt"},
                {}, state_dir=td, eng=eng, sb_mod=sb_mod, receipt_store=_FakeStore("claimed"),
            )
            self.assertEqual(c_corrupt, 503)

    def test_drain_path_allowlist_shadow_guard_age_caps_and_engine_fail_closed(self):
        # 1) _receipt_age_expired fail-closed boundaries with injected now_ts.
        now_ts = 1700100000.0
        fresh_iso = dt.datetime.fromtimestamp(now_ts - 86400, tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        old_iso = dt.datetime.fromtimestamp(now_ts - 86401, tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertFalse(sv_mod._receipt_age_expired({"updated_at": fresh_iso}, now_ts=now_ts))
        self.assertTrue(sv_mod._receipt_age_expired({"updated_at": old_iso}, now_ts=now_ts))
        self.assertTrue(sv_mod._receipt_age_expired({"updated_at": ""}, now_ts=now_ts))
        self.assertTrue(sv_mod._receipt_age_expired({"updated_at": "not-a-timestamp"}, now_ts=now_ts))

        # 2) _invoke_report_engine fails closed when engine has delivered_keys but lacks require_dedup_history.
        class _LegacyEng:
            def delivered_keys(self, sid, since):
                return (set(), True)

            def report(self, sender, st, text, issue=None, report_key=None):
                return {"sent": True, "action": "wake"}

        leg_out = sv_mod._invoke_report_engine(_LegacyEng(), "w1", "done", "hi", None, "fk1", require_dedup_history=True)
        self.assertEqual(leg_out["action"], "defer_dedup_unavailable")
        self.assertFalse(leg_out["sent"])

        # 3) Path allow-list rejects traversal, slash, backslash, NUL, control chars, leading dot, overlength.
        with tempfile.TemporaryDirectory() as td:
            for bad in ("../evil", "a/b", "a\\b", "a\x00b", "a\nb", ".hidden", "a" * 65):
                with self.subTest(bad=bad):
                    self.assertIsNone(sv_mod._safe_cloud_record_path(td, bad))
            self.assertIsNotNone(sv_mod._safe_cloud_record_path(td, "ct-demo-lane-p3ok"))

            # 4) Shadow mode on production V1_STATE never acks Floor PG receipts (both pre-drain and mid-drain switch).
            acked = []

            class _ShadowStore:
                def pending_facts(self, sup=""):
                    return [{"sender": "worker-1", "session": "ses_1", "id": "r1", "updated_at": fresh_iso, "text": "ok", "status": "done"}]

                def ack(self, *a):
                    acked.append(a)

            with mock.patch.object(sv_mod.time, "time", return_value=now_ts):
                with mock.patch.dict(sv_mod.SHADOW_SUMMARY, {"mode": "shadow"}):
                    res_sh = sv_mod.drain_pending_floor_reports(_ShadowStore(), mock.MagicMock(), state_dir=td, v1_state=sv_mod.V1_STATE)
                self.assertTrue(res_sh.get("deferred_shadow"))
                self.assertEqual(acked, [])

                # Mid-drain mode switch to shadow during eng.report must NEVER take the non-outbox ack fallback.
                (Path(td) / "cloud").mkdir(parents=True)
                (Path(td) / "cloud" / "worker-1.json").write_text(json.dumps({"worker": "worker-1", "session": "ses_1", "reports_to": "cos"}))

                class _SwitchToShadowEng:
                    def report(self, sender, st, text, issue=None, report_key=None, require_dedup_history=False):
                        sv_mod.SHADOW_SUMMARY["mode"] = "shadow"
                        return {"sent": True, "action": "wake"}

                with mock.patch.dict(sv_mod.SHADOW_SUMMARY, {"mode": "active"}):
                    res_mid = sv_mod.drain_pending_floor_reports(_ShadowStore(), _SwitchToShadowEng(), state_dir=td, v1_state=sv_mod.V1_STATE)
                self.assertEqual(res_mid["acked"], 0)
                self.assertEqual(acked, [])

            # 5) Drain handles: in_outbox dedup, poison-pill isolation, fact_key tagging with concurrent /v1/send,
            #    action=="dedup" ack, sent==False non-ack, and max_items cap — all with fixed clock.
            for w in ("worker-2", "worker-3", "worker-4", "worker-5"):
                (Path(td) / "cloud" / f"{w}.json").write_text(json.dumps({"worker": w, "session": f"ses_{w}", "reports_to": "cos"}))
            v1_st = {"pane_outbox": [{"id": 1, "to": "cos", "floor_receipt": {"sender": "worker-2", "session": "ses_worker-2", "id": "r-in-outbox"}}]}

            class _MultiStore:
                def pending_facts(self, sup=""):
                    return [
                        {"sender": "../evil", "session": "ses_x", "id": "r-bad", "updated_at": fresh_iso, "text": "x", "status": "done"},
                        {"sender": "worker-2", "session": "ses_worker-2", "id": "r-in-outbox", "updated_at": fresh_iso, "text": "already", "status": "done"},
                        {"sender": "worker-1", "session": "ses_1", "id": "r-err", "fact_key": "fkerr", "updated_at": fresh_iso, "text": "boom", "status": "done"},
                        {"sender": "worker-2", "session": "ses_worker-2", "id": "r-ok", "fact_key": "fkok", "updated_at": fresh_iso, "text": "ok", "status": "done"},
                        {"sender": "worker-3", "session": "ses_worker-3", "id": "r-dup", "fact_key": "fkdup", "updated_at": fresh_iso, "text": "dup", "status": "done"},
                        {"sender": "worker-4", "session": "ses_worker-4", "id": "r-hold", "fact_key": "fkhold", "updated_at": fresh_iso, "text": "hold", "status": "done"},
                        {"sender": "worker-5", "session": "ses_worker-5", "id": "r-capped", "fact_key": "fkcap", "updated_at": fresh_iso, "text": "cap", "status": "done"},
                    ]

                def ack(self, *a):
                    acked.append(a)

            class _Eng:
                def report(self, sender, st, text, issue=None, report_key=None, require_dedup_history=False):
                    if sender == "worker-1":
                        raise RuntimeError("poison pill")
                    if sender == "worker-3":
                        return {"sent": True, "action": "dedup"}
                    if sender == "worker-4":
                        return {"sent": False, "action": "hold"}
                    v1_st["pane_outbox"].append({"id": 10, "to": "cos", "keys": [f"report:{sender}:{report_key}"]})
                    v1_st["pane_outbox"].append({"id": 11, "to": "cos", "keys": ["send:other:1"]})
                    return {"sent": True, "action": "wake"}

            with mock.patch.object(sv_mod.time, "time", return_value=now_ts):
                res_m = sv_mod.drain_pending_floor_reports(_MultiStore(), _Eng(), state_dir=td, v1_state=v1_st, max_items=6)
            self.assertEqual(res_m["enqueued"], 1)
            self.assertEqual(res_m["acked"], 1)
            self.assertEqual(acked, [("worker-3", "ses_worker-3", "r-dup")])
            self.assertEqual(v1_st["pane_outbox"][1].get("floor_receipt"), {"sender": "worker-2", "session": "ses_worker-2", "id": "r-ok"})
            self.assertIsNone(v1_st["pane_outbox"][2].get("floor_receipt"))

    def test_reconcile_lookup_ack_and_configure_floor_continuity(self):
        with tempfile.TemporaryDirectory() as td:
            v1_st = {"needs_reconcile": True, "floor_sessions": {}, "pane_outbox": []}

            # 1) reconcile_floor_sessions_from_authoritative fails closed on incomplete or > cap lists.
            r_inc = sv_mod.reconcile_floor_sessions_from_authoritative(td, v1_st, {"sessions": [], "complete": False})
            self.assertFalse(r_inc["reconciled"])
            self.assertTrue(v1_st["needs_reconcile"])

            too_many = [{"session_id": f"ct-w-{i}", "work_id": f"ct-w-{i}", "state": "running"} for i in range(sv_mod.FLOOR_RECONCILE_MAX_SESSIONS + 1)]
            r_cap = sv_mod.reconcile_floor_sessions_from_authoritative(td, v1_st, {"sessions": too_many, "complete": True})
            self.assertFalse(r_cap["reconciled"])
            self.assertIn("FLOOR_RECONCILE_MAX_SESSIONS", r_cap["reason"])
            self.assertTrue(v1_st["needs_reconcile"])

            r_ok = sv_mod.reconcile_floor_sessions_from_authoritative(
                td, v1_st,
                {"sessions": [{"session_id": "ct-lane-1", "work_id": "ct-lane-1", "state": "running", "reports_to": "cos"}], "complete": True},
            )
            self.assertTrue(r_ok["reconciled"])
            self.assertEqual(r_ok["written"], 1)
            self.assertFalse(v1_st["needs_reconcile"])
            self.assertIn("ct-lane-1", v1_st["floor_sessions"])

            # 2) lookup_authoritative_binding handles invalid name, non-authoritative, absent, unavailable, and found.
            self.assertEqual(sv_mod.lookup_authoritative_binding(td, v1_st, "../evil", lambda w: {"authoritative": True, "found": True, "binding": {"worker": w, "session_id": "s"}})["status"], "unavailable")
            self.assertEqual(sv_mod.lookup_authoritative_binding(td, v1_st, "missing-w", lambda w: {"found": False})["status"], "unavailable")
            self.assertEqual(sv_mod.lookup_authoritative_binding(td, v1_st, "missing-w", lambda w: {"authoritative": True, "found": False})["status"], "absent")
            self.assertEqual(
                sv_mod.lookup_authoritative_binding(td, v1_st, "err-w", mock.MagicMock(side_effect=OSError("down")))["status"],
                "unavailable",
            )
            lk_ok = sv_mod.lookup_authoritative_binding(
                td, v1_st, "ct-lane-2",
                lambda w: {"authoritative": True, "found": True, "binding": {"worker": w, "session_id": w, "work_id": w, "reports_to": "cos", "state": "running"}},
            )
            self.assertEqual(lk_ok["status"], "found")
            self.assertTrue((Path(td) / "cloud" / "ct-lane-2.json").is_file())

            # 3) ack_floor_receipts_for_pane_messages acks tagged receipts and isolates errors.
            acked = []

            class _AckStore:
                def ack(self, s, sess, rid):
                    if rid == "bad":
                        raise OSError("boom")
                    acked.append((s, sess, rid))

            n_acked = sv_mod.ack_floor_receipts_for_pane_messages(_AckStore(), [
                {"id": 1, "to": "cos"},  # untagged
                {"id": 2, "to": "cos", "floor_receipt": {"sender": "w1", "session": "s1", "id": "bad"}},
                {"id": 3, "to": "cos", "floor_receipt": {"sender": "w2", "session": "s2", "id": "ok"}},
            ])
            self.assertEqual(n_acked, 1)
            self.assertEqual(acked, [("w2", "s2", "ok")])

            # 4) configure_floor_continuity wires hooks and pre-ready (eng=None) /v1/report fails closed with 503.
            boot_st = {"pane_outbox": []}
            store = sv_mod.configure_floor_continuity(boot_st, "sec1", floor_url="http://127.0.0.1:9", state_dir=td, eng=None)
            self.assertIsNotNone(store)
            self.assertTrue(callable(boot_st.get("on_v1_report")))
            self.assertTrue(callable(boot_st.get("on_pane_ack")))
            c_pre, _ = boot_st["on_v1_report"](
                {"agent": "ct-lane-1", "session": "ct-lane-1"},
                {"status": "done", "text": "too early"},
                {"X-Switchboard-Report-Id": "r-pre"},
                boot_st,
            )
            self.assertEqual(c_pre, 503)

            # 5) _on_pane_ack defers Floor HTTP acks into _pending_floor_acks when _in_state_lock=True,
            #    and ack_floor_receipts_for_pane_messages enforces max_acks cap.
            boot_st["_in_state_lock"] = True
            boot_st["on_pane_ack"]([{"id": 9, "floor_receipt": {"sender": "w", "session": "s", "id": "r"}}])
            self.assertEqual(len(boot_st.get("_pending_floor_acks") or []), 1)
            acked.clear()
            n_cap = sv_mod.ack_floor_receipts_for_pane_messages(_AckStore(), [
                {"id": i, "floor_receipt": {"sender": f"w{i}", "session": f"s{i}", "id": f"r{i}"}} for i in range(5)
            ], max_acks=2)
            self.assertEqual(n_cap, 2)

    def test_reconcile_incomplete_variants_binding_refresh_and_durable_failure_paths(self):
        with tempfile.TemporaryDirectory() as td:
            v1_st = {"needs_reconcile": True, "floor_sessions": {}, "pane_outbox": []}
            # 1) All incomplete/malformed reconcile variants fail closed without clearing needs_reconcile.
            for label, payload in (
                ("unmarked", {"sessions": []}),
                ("truncated", {"sessions": [], "complete": True, "truncated": True}),
                ("has_more", {"sessions": [], "complete": True, "has_more": True}),
                ("error", {"sessions": [], "complete": True, "error": "db_down"}),
                ("non_dict", None),
            ):
                with self.subTest(reconcile_variant=label):
                    res = sv_mod.reconcile_floor_sessions_from_authoritative(td, v1_st, payload)
                    self.assertFalse(res["reconciled"])
                    self.assertTrue(v1_st["needs_reconcile"])

            # Valid reconcile populates floor_sessions, and a later incomplete poll preserves it.
            r_ok = sv_mod.reconcile_floor_sessions_from_authoritative(
                td, v1_st,
                {"sessions": [{"session_id": "ct-keep", "work_id": "ct-keep", "state": "running", "reports_to": "cos"}], "complete": True},
            )
            self.assertTrue(r_ok["reconciled"])
            self.assertIn("ct-keep", v1_st["floor_sessions"])
            r_after = sv_mod.reconcile_floor_sessions_from_authoritative(td, v1_st, {"sessions": [], "truncated": True})
            self.assertFalse(r_after["reconciled"])
            self.assertIn("ct-keep", v1_st["floor_sessions"])

            # 2) handle_v1_report_durable binding_lookup_fn for missing AND stale-session cloud records.
            eng = mock.MagicMock()
            eng.report = lambda sender, st, text, issue=None, report_key=None, require_dedup_history=False: {"sent": True, "action": "wake"}

            # Missing cloud record: unavailable -> 503, absent -> 422, found -> materializes & 200.
            c_m_unavail, _ = sv_mod.handle_v1_report_durable(
                {"agent": "miss-w", "session": "ses_m"}, {"status": "done", "text": "ok"}, {}, {},
                state_dir=td, eng=eng, sb_mod=sb_mod, binding_lookup_fn=mock.MagicMock(side_effect=OSError("down")),
            )
            self.assertEqual(c_m_unavail, 503)
            c_m_abs, _ = sv_mod.handle_v1_report_durable(
                {"agent": "miss-w", "session": "ses_m"}, {"status": "done", "text": "ok"}, {}, {},
                state_dir=td, eng=eng, sb_mod=sb_mod, binding_lookup_fn=lambda w: {"authoritative": True, "found": False},
            )
            self.assertEqual(c_m_abs, 422)
            c_m_ok, _ = sv_mod.handle_v1_report_durable(
                {"agent": "miss-w", "session": "ses_m"}, {"status": "done", "text": "ok"}, {}, {},
                state_dir=td, eng=eng, sb_mod=sb_mod,
                binding_lookup_fn=lambda w: {"authoritative": True, "found": True, "binding": {"worker": w, "session_id": "ses_m", "work_id": "ses_m", "reports_to": "cos"}},
            )
            self.assertEqual(c_m_ok, 200)

            # Stale-session cloud record: unavailable -> 503, absent -> 422, found-still-wrong -> 422, found-refreshed -> 200.
            (Path(td) / "cloud" / "stale-w.json").write_text(json.dumps({"worker": "stale-w", "session": "ses_old", "reports_to": "cos"}))
            c_s_unavail, _ = sv_mod.handle_v1_report_durable(
                {"agent": "stale-w", "session": "ses_new"}, {"status": "done", "text": "ok"}, {}, {},
                state_dir=td, eng=eng, sb_mod=sb_mod, binding_lookup_fn=mock.MagicMock(side_effect=OSError("down")),
            )
            self.assertEqual(c_s_unavail, 503)
            c_s_abs, _ = sv_mod.handle_v1_report_durable(
                {"agent": "stale-w", "session": "ses_new"}, {"status": "done", "text": "ok"}, {}, {},
                state_dir=td, eng=eng, sb_mod=sb_mod, binding_lookup_fn=lambda w: {"authoritative": True, "found": False},
            )
            self.assertEqual(c_s_abs, 422)
            c_s_mis, _ = sv_mod.handle_v1_report_durable(
                {"agent": "stale-w", "session": "ses_new"}, {"status": "done", "text": "ok"}, {}, {},
                state_dir=td, eng=eng, sb_mod=sb_mod,
                binding_lookup_fn=lambda w: {"authoritative": True, "found": True, "binding": {"worker": w, "session_id": "ses_other", "work_id": "ses_other", "reports_to": "cos"}},
            )
            self.assertEqual(c_s_mis, 422)
            c_s_ok, _ = sv_mod.handle_v1_report_durable(
                {"agent": "stale-w", "session": "ses_new"}, {"status": "done", "text": "ok"}, {}, {},
                state_dir=td, eng=eng, sb_mod=sb_mod,
                binding_lookup_fn=lambda w: {"authoritative": True, "found": True, "binding": {"worker": w, "session_id": "ses_new", "work_id": "ses_new", "reports_to": "cos"}},
            )
            self.assertEqual(c_s_ok, 200)

            # 3) Transactional-outbox claim exception (503), claim HTTP 422, and commit exception (503).
            class _ErrStore:
                def __init__(self, mode):
                    self.mode = mode

                def claim(self, *a, **kw):
                    if self.mode == "claim_exc":
                        raise OSError("pg down")
                    if self.mode == "claim_422":
                        return {"_http_status": 422, "error": "invalid sender"}
                    return {"outcome": "claimed", "receipt": {"id": "r"}}

                def commit(self, *a, **kw):
                    raise OSError("commit failed")

            for mode, want in (("claim_exc", 503), ("claim_422", 422), ("commit_exc", 503)):
                with self.subTest(store_mode=mode):
                    code, _ = sv_mod.handle_v1_report_durable(
                        {"agent": "stale-w", "session": "ses_new"}, {"status": "done", "text": "ok"},
                        {"X-Switchboard-Report-Id": f"r-{mode}"}, {"_defer_auto_drain": True},
                        state_dir=td, eng=eng, sb_mod=sb_mod, receipt_store=_ErrStore(mode),
                    )
                    self.assertEqual(code, want)

            # 4) Local write-ahead intent save failure -> 503 + 0 eng.report calls;
            #    post-effect commit save failure -> 503, retry -> 200.
            calls = []
            eng_cnt = mock.MagicMock()
            eng_cnt.report = lambda sender, st, text, issue=None, report_key=None, require_dedup_history=False: (
                calls.append(report_key) or {"sent": True, "action": "wake"}
            )
            with mock.patch.object(sv_mod, "_save_receipts", side_effect=OSError("disk full")):
                c_int, _ = sv_mod.handle_v1_report_durable(
                    {"agent": "stale-w", "session": "ses_new"}, {"status": "done", "text": "ok"},
                    {"X-Switchboard-Report-Id": "r-int-fail"}, {}, state_dir=td, eng=eng_cnt, sb_mod=sb_mod,
                )
            self.assertEqual(c_int, 503)
            self.assertEqual(calls, [])

            real_save = sv_mod._save_receipts
            save_n = [0]

            def _fail_second_save(sdir, recs, keep_key=None):
                save_n[0] += 1
                if save_n[0] == 2:
                    raise OSError("post-effect save failed")
                return real_save(sdir, recs, keep_key=keep_key)

            with mock.patch.object(sv_mod, "_save_receipts", side_effect=_fail_second_save):
                c_post, _ = sv_mod.handle_v1_report_durable(
                    {"agent": "stale-w", "session": "ses_new"}, {"status": "done", "text": "ok"},
                    {"X-Switchboard-Report-Id": "r-post-fail"}, {}, state_dir=td, eng=eng_cnt, sb_mod=sb_mod,
                )
            self.assertEqual(c_post, 503)
            c_retry, _ = sv_mod.handle_v1_report_durable(
                {"agent": "stale-w", "session": "ses_new"}, {"status": "done", "text": "ok"},
                {"X-Switchboard-Report-Id": "r-post-fail"}, {}, state_dir=td, eng=eng_cnt, sb_mod=sb_mod,
            )
            self.assertEqual(c_retry, 200)

            # 5) eng.report exception -> 503 when needs_reconcile=True, 422 when False.
            eng_boom = mock.MagicMock()
            eng_boom.report = mock.MagicMock(side_effect=RuntimeError("unknown agent"))
            c_rec503, _ = sv_mod.handle_v1_report_durable(
                {"agent": "stale-w", "session": "ses_new"}, {"status": "done", "text": "ok"},
                {}, {"needs_reconcile": True}, state_dir=td, eng=eng_boom, sb_mod=sb_mod,
            )
            self.assertEqual(c_rec503, 503)
            c_rec422, _ = sv_mod.handle_v1_report_durable(
                {"agent": "stale-w", "session": "ses_new"}, {"status": "done", "text": "ok"},
                {}, {"needs_reconcile": False}, state_dir=td, eng=eng_boom, sb_mod=sb_mod,
            )
            self.assertEqual(c_rec422, 422)

            # 6) _save_receipts never evicts keep_key even if it sorts first alphabetically.
            recs = {f"z{i:02d}": {"committed": True, "ts": f"2026-01-01T00:00:{i:02d}Z", "pad": "x" * 20000} for i in range(18)}
            recs["a_newest"] = {"committed": True, "ts": "2026-01-01T00:00:00Z", "pad": "y" * 20000}
            sv_mod._save_receipts(td, recs, keep_key="a_newest")
            self.assertIn("a_newest", sv_mod._load_receipts(td))

    def test_drain_expired_lookup_direct_ack_rider_dedup_and_fresh_boot_recovery(self):
        now_ts = 1700100000.0
        fresh_iso = dt.datetime.fromtimestamp(now_ts - 60, tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        old_iso = dt.datetime.fromtimestamp(now_ts - 90000, tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "cloud").mkdir(parents=True)
            (Path(td) / "cloud" / "w-direct.json").write_text(json.dumps({"worker": "w-direct", "session": "s-dir", "reports_to": "cos"}))
            (Path(td) / "cloud" / "w-rider.json").write_text(json.dumps({"worker": "w-rider", "session": "s-rid", "reports_to": "cos"}))
            (Path(td) / "cloud" / "w-old.json").write_text(json.dumps({"worker": "w-old", "session": "s-old", "reports_to": "cos"}))

            # 1) pending_facts exception returns error dict cleanly.
            class _BoomStore:
                def pending_facts(self, sup=""):
                    raise OSError("floor unreachable")

            err_res = sv_mod.drain_pending_floor_reports(_BoomStore(), mock.MagicMock(), state_dir=td, v1_state={"pane_outbox": []})
            self.assertIn("error", err_res)

            # 2) Expired fact deferred, missing binding resolved on-demand via lookup_binding,
            #    direct durable delivery (no pane_outbox) acks immediately, and rider is staged once across 2 passes.
            acked = []
            seen_reports = []

            class _Store:
                def pending_facts(self, sup=""):
                    return [
                        {"sender": "w-old", "session": "s-old", "id": "r-old", "supervisor": "cos", "updated_at": old_iso, "text": "stale", "status": "done"},
                        {"sender": "w-ondemand", "session": "s-od", "id": "r-od", "supervisor": "cos", "updated_at": fresh_iso, "text": "od", "status": "done", "issue": "#42"},
                        {"sender": "w-direct", "session": "s-dir", "id": "r-dir", "supervisor": "cos", "updated_at": fresh_iso, "text": "direct", "status": "done"},
                        {"sender": "w-rider", "session": "s-rid", "id": "r-rid", "supervisor": "cos", "updated_at": fresh_iso, "text": "working", "status": "working"},
                    ]

                def lookup_binding(self, w):
                    smap = {"w-old": "s-old", "w-ondemand": "s-od", "w-direct": "s-dir", "w-rider": "s-rid"}
                    sid = smap.get(w, "s-od")
                    return {"authoritative": True, "found": True, "binding": {"worker": w, "session_id": sid, "work_id": sid, "reports_to": "cos"}}

                def ack(self, *a):
                    acked.append(a)

            class _Eng:
                def report(self, sender, st, text, issue=None, report_key=None, require_dedup_history=False):
                    seen_reports.append((sender, st, issue))
                    if sender == "w-rider":
                        return {"sent": False, "action": "rider"}
                    return {"sent": True, "action": "wake"}

            v1_st = {"pane_outbox": []}
            with mock.patch.object(sv_mod.time, "time", return_value=now_ts):
                r1 = sv_mod.drain_pending_floor_reports(_Store(), _Eng(), state_dir=td, v1_state=v1_st)
                r2 = sv_mod.drain_pending_floor_reports(_Store(), _Eng(), state_dir=td, v1_state=v1_st)
            self.assertEqual(r1["acked"], 2)  # w-ondemand + w-direct (direct durable delivery)
            self.assertIn(("w-ondemand", "done", "#42"), seen_reports)
            self.assertEqual(sum(1 for s, _, _ in seen_reports if s == "w-rider"), 1)  # NOT re-staged on pass 2!
            self.assertEqual(sum(1 for s, _, _ in seen_reports if s == "w-old"), 0)  # expired deferred
            self.assertEqual(r2["acked"], 2)

            # 3) Fresh ephemeral boot: load_synthetic_messages sets synced=True when file exists,
            #    and /v1/pane-state via handle_on_v1_action recovers synced=True after a wipe.
            syn_file = Path(td) / "synthetic-messages.json"
            syn_file.write_text(json.dumps({"ses_1": []}), encoding="utf-8")
            with mock.patch.object(sv_mod, "SYNTHETIC_MESSAGES_FILE", syn_file), \
                 mock.patch.dict(sv_mod.V1_STATE, {"synthetic_messages": {}, "synthetic_messages_synced": False}):
                sv_mod.load_synthetic_messages()
                self.assertTrue(sv_mod.V1_STATE["synthetic_messages_synced"])

            wiped_state = {"synthetic_messages": {}, "synthetic_messages_synced": False, "on_v1_report": lambda *a: (200, {}), "on_v1_action": sv_mod.handle_on_v1_action}
            dummy_eng = mock.MagicMock()
            with mock.patch.dict(sv_mod.ENGINE_REF, {"engine": dummy_eng, "sb_mod": sb_mod, "cf_mod": cf_mod}), \
                 mock.patch.object(sv_mod, "save_pane_state"):
                # Unauthorized worker calling /v1/pane-state MUST be refused (403) and preserve state unchanged (R-SEC-8).
                hdr_worker = {"X-Switchboard-Auth": "agent=worker-1;session=ses_0000000000000002;secret=sec1"}
                forged_body = json.dumps({
                    "agents": {"cos": {"session_id": "ses_1"}},
                    "synthetic_messages": {"ses_1": [{"id": "forged"}]},
                }).encode("utf-8")
                c_unauth, _ = cf_mod.handle_switchboard_v1("POST", "/v1/pane-state", hdr_worker, forged_body, "sec1", state=wiped_state)
                self.assertEqual(c_unauth, 403)
                self.assertFalse(wiped_state["synthetic_messages_synced"])
                self.assertEqual(wiped_state["synthetic_messages"], {})

                # Authorized pane-relay recovers synthetic_messages_synced=True.
                sv_mod.handle_on_v1_action("/v1/pane-state", {"agent": "pane-relay"}, {"agents": {"cos": {"session_id": "ses_1"}}}, wiped_state)
                self.assertTrue(wiped_state["synthetic_messages_synced"])
                # handle_on_v1_action returns early on /v1/report when on_v1_report is callable.
                sv_mod.handle_on_v1_action("/v1/report", {"agent": "w1"}, {"status": "done", "text": "x"}, wiped_state)
                dummy_eng.report.assert_not_called()

    def test_concurrent_thread_local_lock_state_no_leakage_or_stranded_drain(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "cloud").mkdir(parents=True)
            (Path(td) / "cloud" / "w-conc.json").write_text(json.dumps({
                "worker": "w-conc", "backend": "floor", "session": "ses_conc", "reports_to": "cos",
            }), encoding="utf-8")
            b_in_claim = threading.Event()
            a_holding = threading.Event()
            b_in_commit = threading.Event()
            wait_results = {}
            b_saw_lock_flag = []
            drain_called = []

            class _ConcStore:
                def claim(self, sender, session, rid, digest, fk, supervisor="", status="", text="", issue=""):
                    # Signal Thread A AFTER handle_v1_report_durable has released STATE_LOCK for pane_state,
                    # then wait for Thread A to actively hold STATE_LOCK with in_state_lock=True.
                    b_in_claim.set()
                    wait_results["a_holding"] = a_holding.wait(timeout=5)
                    b_saw_lock_flag.append(sv_mod._current_thread_holds_state_lock(sv_mod.V1_STATE))
                    return {"outcome": "claimed", "receipt": {"id": rid, "digest": digest}}

                def commit(self, sender, session, rid, digest, kind, supervisor=""):
                    b_in_commit.set()
                    return {"receipt": {"id": rid, "kind": kind, "committed": True}}

                def pending_facts(self, sup=""):
                    drain_called.append(sup)
                    return []

                def ack(self, *a):
                    pass

            def thread_a():
                wait_results["b_in_claim"] = b_in_claim.wait(timeout=5)
                with sv_mod.STATE_LOCK:
                    sv_mod._THREAD_LOCK_STATE.in_state_lock = True
                    try:
                        a_holding.set()
                        wait_results["b_in_commit"] = b_in_commit.wait(timeout=5)
                    finally:
                        sv_mod._THREAD_LOCK_STATE.in_state_lock = False

            orig_reports = list(sv_mod.V1_STATE.get("reports") or [])
            orig_mode = sv_mod.SHADOW_SUMMARY.get("mode")
            sv_mod.SHADOW_SUMMARY["mode"] = "active"
            b_result = []
            try:
                t_a = threading.Thread(target=thread_a)
                t_a.start()
                eng = mock.MagicMock()
                c, ans = sv_mod.handle_v1_report_durable(
                    {"agent": "w-conc", "session": "ses_conc"},
                    {"status": "done", "text": "concurrent ok"},
                    {"X-Switchboard-Report-Id": "r-conc-tl"},
                    sv_mod.V1_STATE, state_dir=td, eng=eng, sb_mod=sb_mod,
                    receipt_store=_ConcStore(),
                )
                b_result.append((c, ans))
                t_a.join(timeout=5)
                self.assertFalse(t_a.is_alive())
                self.assertEqual(wait_results, {"b_in_claim": True, "a_holding": True, "b_in_commit": True})
                self.assertEqual(b_result[0][0], 200)
                self.assertEqual(b_saw_lock_flag, [False])  # zero cross-thread leakage while Thread A held STATE_LOCK!
                self.assertEqual(drain_called, ["cos"])     # immediate drain ran, not stranded!
                self.assertIsNone(sv_mod.V1_STATE.get("_pending_immediate_drain"))
                self.assertTrue(any(r.get("from") == "w-conc" for r in sv_mod.V1_STATE.get("reports") or []))

                # Same-thread _THREAD_LOCK_STATE.in_state_lock=True defers pending_drain and pending_acks.
                drain_called.clear()
                sv_mod._THREAD_LOCK_STATE.in_state_lock = True
                sv_mod._THREAD_LOCK_STATE.pending_drain = None
                sv_mod._THREAD_LOCK_STATE.pending_acks = []
                try:
                    c_same, _ = sv_mod.handle_v1_report_durable(
                        {"agent": "w-conc", "session": "ses_conc"},
                        {"status": "done", "text": "same thread deferred"},
                        {"X-Switchboard-Report-Id": "r-same-tl"},
                        sv_mod.V1_STATE, state_dir=td, eng=eng, sb_mod=sb_mod,
                        receipt_store=_ConcStore(),
                    )
                    self.assertEqual(c_same, 200)
                    self.assertEqual(drain_called, [])
                    self.assertIsNotNone(sv_mod._THREAD_LOCK_STATE.pending_drain)
                    st_ack = {"pane_outbox": []}
                    sv_mod.configure_floor_continuity(st_ack, "sec1", floor_url="http://127.0.0.1:9", state_dir=td, eng=eng)
                    st_ack["on_pane_ack"]([{"id": 1, "floor_receipt": {"sender": "w", "session": "s", "id": "r"}}])
                    self.assertEqual(len(sv_mod._THREAD_LOCK_STATE.pending_acks), 1)
                finally:
                    sv_mod._THREAD_LOCK_STATE.in_state_lock = False
                    sv_mod._THREAD_LOCK_STATE.pending_drain = None
                    sv_mod._THREAD_LOCK_STATE.pending_acks = []
            finally:
                sv_mod.V1_STATE["reports"] = orig_reports
                sv_mod.SHADOW_SUMMARY["mode"] = orig_mode

    def test_over_cap_pending_riders_never_starve_attention_and_reconcile_ack_lost_ack_restart(self):
        now_ts = 1700100000.0
        fresh_iso = dt.datetime.fromtimestamp(now_ts - 60, tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "cloud").mkdir(parents=True)
            (Path(td) / "cloud" / "w-r.json").write_text(json.dumps({"worker": "w-r", "session": "s-r", "reports_to": "cos"}))
            (Path(td) / "cloud" / "w-a.json").write_text(json.dumps({"worker": "w-a", "session": "s-a", "reports_to": "cos"}))

            # 55 pending riders (> FLOOR_DRAIN_MAX_PER_PASS=50) BEFORE 2 attention reports.
            pending = [
                {"sender": "w-r", "session": "s-r", "id": f"rid-{i}", "fact_key": f"fk-{i}",
                 "updated_at": fresh_iso, "text": f"working {i}", "status": "working", "kind": "rider"}
                for i in range(55)
            ] + [
                {"sender": "w-a", "session": "s-a", "id": "attn-1", "fact_key": "fka-1",
                 "updated_at": fresh_iso, "text": "done 1", "status": "done", "kind": "attention"},
                {"sender": "w-a", "session": "s-a", "id": "attn-2", "fact_key": "fka-2",
                 "updated_at": fresh_iso, "text": "done 2", "status": "done", "kind": "attention"},
            ]
            acked_ids = []
            fail_ack = [False]
            delivered_set = set()
            stage_counts = {}

            class _Store:
                def pending_facts(self, sup=""):
                    return [f for f in pending if f["id"] not in acked_ids]

                def ack(self, sender, session, rid):
                    if fail_ack[0]:
                        raise OSError("lost pg ack")
                    acked_ids.append(rid)

            class _Eng:
                def __init__(self):
                    self.discovery = _DummyDiscovery({
                        "cos": _DummyObs("cos", "ses_cos", {"name": "cos", "role": "chief-of-staff"}),
                        "w-r": _DummyObs("w-r", "s-r", {"name": "w-r", "reports_to": "cos"}),
                        "w-a": _DummyObs("w-a", "s-a", {"name": "w-a", "reports_to": "cos"}),
                    })

                def delivered_keys(self, sid, since):
                    return (set(delivered_set), True)

                def report(self, sender, st, text, issue=None, report_key=None, require_dedup_history=False):
                    full_k = f"report:{sender}:{report_key}"
                    if full_k in delivered_set:
                        return {"sent": True, "action": "dedup"}
                    stage_counts[report_key] = stage_counts.get(report_key, 0) + 1
                    if st == "working":
                        return {"sent": False, "action": "rider"}
                    return {"sent": True, "action": "wake"}

            st_mem = {"pane_outbox": []}
            store = _Store()
            eng = _Eng()
            with mock.patch.object(sv_mod.time, "time", return_value=now_ts):
                # Pass 1: BOTH attention facts drained immediately despite 55 riders ahead of them!
                r1 = sv_mod.drain_pending_floor_reports(store, eng, state_dir=td, v1_state=st_mem)
                self.assertIn("attn-1", acked_ids)
                self.assertIn("attn-2", acked_ids)
                self.assertEqual(r1["acked"], 2)
                self.assertEqual(stage_counts.get("fk-0"), 1)
                self.assertIn(("w-r", "s-r", "rid-0"), st_mem["staged_floor_riders"])

                # Pass 2 (before delivery): already-staged riders are NOT re-staged and NOT acked.
                r2 = sv_mod.drain_pending_floor_reports(store, eng, state_dir=td, v1_state=st_mem)
                self.assertEqual(stage_counts.get("fk-0"), 1)
                self.assertEqual(r2["acked"], 0)

                # Pass 3 (confirmed delivery of rid-0 + LOST ACK): NOT evicted from staged_floor_riders!
                delivered_set.add("report:w-r:fk-0")
                fail_ack[0] = True
                r3 = sv_mod.drain_pending_floor_reports(store, eng, state_dir=td, v1_state=st_mem)
                self.assertEqual(r3["acked"], 0)
                self.assertIn(("w-r", "s-r", "rid-0"), st_mem["staged_floor_riders"])

                # Pass 4 (ack succeeds): rid-0 IS durably acked AND evicted from staged_floor_riders!
                fail_ack[0] = False
                r4 = sv_mod.drain_pending_floor_reports(store, eng, state_dir=td, v1_state=st_mem)
                self.assertEqual(r4["acked"], 1)
                self.assertIn("rid-0", acked_ids)
                self.assertNotIn(("w-r", "s-r", "rid-0"), st_mem["staged_floor_riders"])

                # Pass 5 (simulated container restart: empty staged_floor_riders) with rid-1 delivered ->
                # reconciles cleanly via action=="dedup" -> durably acked with 0 duplicate staging!
                delivered_set.add("report:w-r:fk-1")
                before_fk1 = stage_counts.get("fk-1", 0)
                st_restart = {"pane_outbox": []}
                r5 = sv_mod.drain_pending_floor_reports(store, eng, state_dir=td, v1_state=st_restart)
                self.assertIn("rid-1", acked_ids)
                self.assertEqual(stage_counts.get("fk-1", 0), before_fk1)
                self.assertGreaterEqual(r5["acked"], 1)

            # Cap diagnostic: ack_floor_receipts_for_pane_messages logs floor_ack_cap_hit naming FLOOR_ACK_MAX_PER_CALL.
            logged = []
            with mock.patch.object(sv_mod, "log_line", side_effect=lambda ev, **kw: logged.append((ev, kw))):
                sv_mod.ack_floor_receipts_for_pane_messages(
                    mock.MagicMock(),
                    [{"id": i, "floor_receipt": {"sender": "w", "session": "s", "id": f"r{i}"}} for i in range(4)],
                    max_acks=2,
                )
            self.assertTrue(any(ev == "floor_ack_cap_hit" and kw.get("cap_name") == "FLOOR_ACK_MAX_PER_CALL" for ev, kw in logged))

            # Pane-less cloud worker with reports_to="chief-of-staff" resolves via sb_mod.resolve_boss to "cos"
            # and automatically acks + evicts its delivered staged rider (R-CODE-8, R-TEST-1).
            (Path(td) / "cloud" / "w-cloud-alias.json").write_text(json.dumps({
                "worker": "w-cloud-alias", "backend": "floor", "session": "s-ca", "reports_to": "chief-of-staff",
            }), encoding="utf-8")
            alias_delivered = {"report:w-cloud-alias:fk-ca"}
            alias_acked = []

            class _AliasEng:
                def __init__(self):
                    # w-cloud-alias is intentionally ABSENT from disc.agents (pane-less cloud worker).
                    self.discovery = _DummyDiscovery({
                        "cos": _DummyObs("cos", "ses_cos_alias", {"name": "cos", "role": "chief-of-staff"}),
                    })

                def delivered_keys(self, sid, since):
                    if sid == "ses_cos_alias":
                        return (set(alias_delivered), True)
                    return (set(), True)

                def report(self, *a, **kw):
                    return {"sent": False, "action": "rider"}

            class _AliasStore:
                def pending_facts(self, sup=""):
                    return [{"sender": "w-cloud-alias", "session": "s-ca", "id": "rid-ca", "fact_key": "fk-ca",
                             "updated_at": fresh_iso, "text": "working", "status": "working", "kind": "rider"}]

                def ack(self, sender, session, rid):
                    alias_acked.append((sender, session, rid))

            alias_st = {"pane_outbox": [], "staged_floor_riders": {("w-cloud-alias", "s-ca", "rid-ca")}}
            with mock.patch.dict(sv_mod.ENGINE_REF, {"sb_mod": sb_mod}), \
                 mock.patch.object(sv_mod.time, "time", return_value=now_ts):
                self.assertTrue(sv_mod._check_rider_delivered(_AliasEng(), "w-cloud-alias", "report:w-cloud-alias:fk-ca", Path(td)))
                r_alias = sv_mod.drain_pending_floor_reports(_AliasStore(), _AliasEng(), state_dir=td, v1_state=alias_st)
            self.assertEqual(r_alias["acked"], 1)
            self.assertEqual(alias_acked, [("w-cloud-alias", "s-ca", "rid-ca")])
            self.assertNotIn(("w-cloud-alias", "s-ca", "rid-ca"), alias_st["staged_floor_riders"])
