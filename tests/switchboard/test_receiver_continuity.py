"""Offline stdlib regression tests for durable /v1/report receipts, Switchboard.report dedup/defer,
bin/cloud_floor.py hooks, and tools/in-cluster-switchboard-server safety/locking/truthful-ack paths."""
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

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "bin"))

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


class TestReceiverContinuity(unittest.TestCase):
    def _make_switchboard_engine(self, tmpdir, delivered_keys_fn, boss_session="ses_0000000000000001"):
        agents = {
            "cos": _DummyObs("cos", boss_session, {"name": "cos", "role": "chief-of-staff"}),
            "worker-1": _DummyObs(
                "worker-1", "ses_0000000000000002",
                {"name": "worker-1", "role": "coder", "reports_to": "cos"},
            ),
        }
        eng = object.__new__(sb_mod.Switchboard)
        eng.config = {"intent_repo": "acme/demo-repo", "github_repos": ["acme/demo-repo"], "rider_max_age_seconds": 3600}
        eng.state_dir = Path(tmpdir)
        eng.light = False
        eng.intents = None
        eng.audit = None
        eng.actor = "daemon"
        eng.sources = ()
        eng.now = lambda: 1700000000.0
        eng.discover = lambda moment: _DummyDiscovery(agents)
        eng.delivered_keys = delivered_keys_fn
        sent_facts = []
        eng.send_fact = lambda fact, disc, now, waiting, folded=False: (
            sent_facts.append(fact) or {"sent": True, "action": "wake", "key": fact.key, "recipient": fact.recipient}
        )
        return eng, sent_facts

    def test_real_switchboard_report_deterministic_key_dedup_and_defer(self):
        with tempfile.TemporaryDirectory() as td:
            # 1) Deterministic report_key + delivered_keys hit returns action="dedup" with 0 sends.
            eng, sent = self._make_switchboard_engine(
                td, lambda sid, since: ({"report:worker-1:k1234"}, True),
            )
            out = eng.report("worker-1", "done", "all good", report_key="k1234", require_dedup_history=True)
            self.assertEqual(out["action"], "dedup")
            self.assertTrue(out["sent"])
            self.assertEqual(len(sent), 0)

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

    def test_floor_http_store_rejects_bad_scheme_redirects_and_oversized_body(self):
        with self.assertRaises(ValueError):
            sv_mod.FloorHttpReceiptStore("file:///etc/passwd", "sec1")

        # Spin up tiny local HTTP server returning 302 redirect and >256KiB body.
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
                self.send_response(404)
                self.end_headers()

            def log_message(self, *a):
                pass

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _H)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            store = sv_mod.FloorHttpReceiptStore(f"http://127.0.0.1:{srv.server_address[1]}", "topsecret")
            with self.assertRaises(sv_mod.FloorHttpStatusError) as cm:
                store.lookup_binding("redir")
            self.assertEqual(cm.exception.status, 302)
            with self.assertRaises(OSError):
                store.lookup_binding("big")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_durable_report_sanitization_session_binding_and_claim_outcomes(self):
        with tempfile.TemporaryDirectory() as td:
            cloud_dir = Path(td) / "cloud"
            cloud_dir.mkdir(parents=True)
            (cloud_dir / "worker-1.json").write_text(json.dumps({
                "worker": "worker-1", "backend": "floor",
                "session": "ses_0000000000000002", "reports_to": "cos",
            }), encoding="utf-8")
            eng = mock.MagicMock()
            eng.report = lambda sender, st, text, issue=None, report_key=None, require_dedup_history=False: {"sent": True, "action": "wake"}

            # 1) Mismatched session binding -> 422.
            c_mis, _ = sv_mod.handle_v1_report_durable(
                {"agent": "worker-1", "session": "ses_9999999999999999"},
                {"status": "done", "text": "hello"},
                {"X-Switchboard-Report-Id": "r1"},
                {}, state_dir=td, eng=eng, sb_mod=sb_mod,
            )
            self.assertEqual(c_mis, 422)

            # 2) Mismatched digest header -> 400.
            c_dig, _ = sv_mod.handle_v1_report_durable(
                {"agent": "worker-1", "session": "ses_0000000000000002"},
                {"status": "done", "text": "hello"},
                {"X-Switchboard-Report-Id": "r1", "X-Switchboard-Report-Digest": "0" * 64},
                {}, state_dir=td, eng=eng, sb_mod=sb_mod,
            )
            self.assertEqual(c_dig, 400)

            # 3) ANSI escape + control chars + secret shape scrubbed, and "withdrawn" -> kind="rider".
            committed_calls = []

            class _FakeStore:
                def __init__(self, outcome):
                    self.outcome = outcome
                    self.claimed_text = None

                def claim(self, sender, session, rid, digest, fk, supervisor="", status="", text="", issue=""):
                    self.claimed_text = text
                    return {"outcome": self.outcome, "receipt": {"id": rid, "digest": digest}}

                def commit(self, sender, session, rid, digest, kind, supervisor=""):
                    committed_calls.append((rid, kind))
                    return {"receipt": {"id": rid, "kind": kind, "committed": True}}

                def pending_facts(self, sup=""):
                    return []

            st_ok = _FakeStore("claimed")
            c_ok, ans_ok = sv_mod.handle_v1_report_durable(
                {"agent": "worker-1", "session": "ses_0000000000000002"},
                {"status": "withdrawn", "text": "\x1b[31mhi\x1b[0m\x07 token=supersecretvalue"},
                {"X-Switchboard-Report-Id": "r-wd"},
                {"_defer_auto_drain": True}, state_dir=td, eng=eng, sb_mod=sb_mod, receipt_store=st_ok,
            )
            self.assertEqual(c_ok, 200)
            self.assertNotIn("\x1b", st_ok.claimed_text)
            self.assertNotIn("\x07", st_ok.claimed_text)
            self.assertNotIn("supersecretvalue", st_ok.claimed_text)
            self.assertEqual(committed_calls[-1], ("r-wd", "rider"))

            # 4) Completeness test over CLAIM_OUTCOMES + unknown outcome.
            expected = {"claimed": 200, "in_progress": 200, "replayed": 200, "conflict": 409, "unexpected_value": 503}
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

            # 5) Local fallback without X-Switchboard-Report-Id returns committed=False.
            c_no_id, ans_no_id = sv_mod.handle_v1_report_durable(
                {"agent": "worker-1", "session": "ses_0000000000000002"},
                {"status": "done", "text": "ephemeral"},
                {}, {}, state_dir=td, eng=eng, sb_mod=sb_mod,
            )
            self.assertEqual(c_no_id, 200)
            self.assertFalse(ans_no_id["receipt"]["committed"])

            # 6) Corrupt cloud binding file returns 503 (never 422).
            (cloud_dir / "worker-1.json").write_text("{corrupt", encoding="utf-8")
            c_corrupt, _ = sv_mod.handle_v1_report_durable(
                {"agent": "worker-1", "session": "ses_0000000000000002"},
                {"status": "done", "text": "hello"},
                {"X-Switchboard-Report-Id": "r-corrupt"},
                {}, state_dir=td, eng=eng, sb_mod=sb_mod, receipt_store=_FakeStore("claimed"),
            )
            self.assertEqual(c_corrupt, 503)

    def test_drain_path_allowlist_shadow_guard_age_fail_closed_and_fact_key_tagging(self):
        # 1) _receipt_age_expired fail-closed boundaries with injected now_ts.
        now_ts = 1700100000.0
        fresh_iso = dt.datetime.fromtimestamp(now_ts - 86400, tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        old_iso = dt.datetime.fromtimestamp(now_ts - 86401, tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertFalse(sv_mod._receipt_age_expired({"updated_at": fresh_iso}, now_ts=now_ts))
        self.assertTrue(sv_mod._receipt_age_expired({"updated_at": old_iso}, now_ts=now_ts))
        self.assertTrue(sv_mod._receipt_age_expired({"updated_at": ""}, now_ts=now_ts))
        self.assertTrue(sv_mod._receipt_age_expired({"updated_at": "not-a-timestamp"}, now_ts=now_ts))

        # 2) Path allow-list rejects traversal, slash, backslash, NUL, control chars, overlength.
        with tempfile.TemporaryDirectory() as td:
            for bad in ("../evil", "a/b", "a\\b", "a\x00b", "a\nb", ".hidden", "a" * 65):
                with self.subTest(bad=bad):
                    self.assertIsNone(sv_mod._safe_cloud_record_path(td, bad))
            self.assertIsNotNone(sv_mod._safe_cloud_record_path(td, "ct-demo-lane-p3ok"))

            # 3) Shadow mode on production V1_STATE never acks Floor PG receipts.
            acked = []

            class _Store:
                def pending_facts(self, sup=""):
                    return [{"sender": "worker-1", "session": "ses_1", "id": "r1", "updated_at": fresh_iso, "text": "ok", "status": "done"}]

                def ack(self, *a):
                    acked.append(a)

            with mock.patch.dict(sv_mod.SHADOW_SUMMARY, {"mode": "shadow"}):
                res_sh = sv_mod.drain_pending_floor_reports(_Store(), mock.MagicMock(), state_dir=td, v1_state=sv_mod.V1_STATE)
            self.assertTrue(res_sh.get("deferred_shadow"))
            self.assertEqual(acked, [])

            # 4) Outbox tagging matches by deterministic fact_key even with concurrent trailing /v1/send,
            #    and poison-pill fact error does not starve subsequent healthy fact.
            (Path(td) / "cloud").mkdir(parents=True)
            (Path(td) / "cloud" / "worker-1.json").write_text(json.dumps({"worker": "worker-1", "session": "ses_1", "reports_to": "cos"}))
            (Path(td) / "cloud" / "worker-2.json").write_text(json.dumps({"worker": "worker-2", "session": "ses_2", "reports_to": "cos"}))
            cur_iso = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            v1_st = {"pane_outbox": []}

            class _MultiStore:
                def pending_facts(self, sup=""):
                    return [
                        {"sender": "../evil", "session": "ses_x", "id": "r-bad", "updated_at": cur_iso, "text": "x", "status": "done"},
                        {"sender": "worker-1", "session": "ses_1", "id": "r-err", "fact_key": "fkerr", "updated_at": cur_iso, "text": "boom", "status": "done"},
                        {"sender": "worker-2", "session": "ses_2", "id": "r-ok", "fact_key": "fkok", "updated_at": cur_iso, "text": "ok", "status": "done"},
                    ]

                def ack(self, *a):
                    acked.append(a)

            class _Eng:
                def report(self, sender, st, text, issue=None, report_key=None, require_dedup_history=False):
                    if sender == "worker-1":
                        raise RuntimeError("poison pill")
                    v1_st["pane_outbox"].append({"id": 10, "to": "cos", "keys": [f"report:{sender}:{report_key}"]})
                    # Simulate concurrent /v1/send appending AFTER our message.
                    v1_st["pane_outbox"].append({"id": 11, "to": "cos", "keys": ["send:other:1"]})
                    return {"sent": True, "action": "wake"}

            res_m = sv_mod.drain_pending_floor_reports(_MultiStore(), _Eng(), state_dir=td, v1_state=v1_st)
            self.assertEqual(res_m["enqueued"], 1)
            self.assertEqual(res_m["acked"], 0)
            self.assertEqual(v1_st["pane_outbox"][0].get("floor_receipt"), {"sender": "worker-2", "session": "ses_2", "id": "r-ok"})
            self.assertIsNone(v1_st["pane_outbox"][1].get("floor_receipt"))

    def test_shadow_v2_wiped_synthetic_messages_reports_incomplete_dedup_history(self):
        v2 = sv_mod.ShadowV2("/nonexistent-snap.json", sb_mod)
        with mock.patch.dict(sv_mod.V1_STATE, {"synthetic_messages": {}, "synthetic_messages_synced": False}):
            pages = list(v2.message_pages("ses_wiped", 10, type="synthetic", max_pages=1))
        self.assertEqual(len(pages), 1)
        self.assertEqual(pages[0], ([], True))
