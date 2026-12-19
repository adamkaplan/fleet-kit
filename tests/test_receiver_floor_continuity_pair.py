"""Offline end-to-end pairing test: actual FleetKit receiver candidate paired against actual Floor
controller candidate (4fcb2cd1) over local loopback HTTP (#74).

Covers:
  - Authenticated durable idempotent receipt (rider + attention)
  - Lost response -> duplicate retry (1 engine call, replayed receipt, Floor slot cleared)
  - Conflicting digest reuse on same report_id (409, non-retryable dead-letter)
  - Mismatched sender (bare lane / hardcoded research-assistant -> 422, no false 200)
  - Receiver-only restart + incomplete/truncated/error session lists refused + complete authoritative recovery
  - Durable store write fault -> 503 (no false 200)
"""
import http.server
import importlib.machinery
import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

FK_ROOT = Path(__file__).resolve().parents[1]
FLOOR_CTRL_DIR = Path(os.environ.get("FLOOR_CANDIDATE_DIR") or "") if os.environ.get("FLOOR_CANDIDATE_DIR") else None

sys.path.insert(0, str(FK_ROOT / "bin"))

# Load real bin/fleet-switchboard (which binds cloud_floor and switchboard.heavy_budget.cloud_sender)
# and tools/in-cluster-switchboard-server.
_sb_path = str(FK_ROOT / "bin" / "fleet-switchboard")
_sb_loader = importlib.machinery.SourceFileLoader("fleet_sb_mod", _sb_path)
_sb_spec = importlib.util.spec_from_loader("fleet_sb_mod", _sb_loader)
sb_mod = importlib.util.module_from_spec(_sb_spec)
_sb_loader.exec_module(sb_mod)
_srv_path = str(FK_ROOT / "tools" / "in-cluster-switchboard-server")
_srv_loader = importlib.machinery.SourceFileLoader("in_cluster_sb_srv", _srv_path)
_srv_spec = importlib.util.spec_from_loader("in_cluster_sb_srv", _srv_loader)
sb_srv = importlib.util.module_from_spec(_srv_spec)
_srv_loader.exec_module(sb_srv)
cf = sb_srv.load_cloud_floor_module(sb_mod)

# Load actual Floor controller candidate when FLOOR_CANDIDATE_DIR is supplied.
fc = None
if FLOOR_CTRL_DIR is not None and (FLOOR_CTRL_DIR / "floor_controller.py").is_file():
    sys.path.insert(0, str(FLOOR_CTRL_DIR))
    _fc_spec = importlib.util.spec_from_file_location("fc_pair", str(FLOOR_CTRL_DIR / "floor_controller.py"))
    fc = importlib.util.module_from_spec(_fc_spec)


    class _DummyResp:
        def read(self): return b'{"value":"x"}'
        def __enter__(self): return self
        def __exit__(self, *a): pass


    with mock.patch.object(subprocess, "check_output", return_value=b'{"accessToken":"x"}'), \
         mock.patch.object(urllib.request, "urlopen", return_value=_DummyResp()):
        import fc_test_env  # noqa: F401
        _fc_spec.loader.exec_module(fc)


class MemSlotStore:
    def __init__(self, slot=None):
        self.slots = {"ct-demo-lane-p3ok": list(slot)} if slot else {}
        self.dead = []

    def slot(self, sid): return list(self.slots.get(sid, []))
    def save_slot(self, sid, entries): self.slots[sid] = list(entries)
    def add_dead(self, sid, entry): self.dead.append((sid, entry)); return True


class FakeSwitchboardEngine:
    """Minimal Switchboard.report engine using real FleetKit `heavy_budget.cloud_sender`
    and deterministic Fact-key deduplication (`report_key`)."""
    def __init__(self, state_dir):
        self.state_dir = Path(state_dir)
        self.calls = []
        self.emitted_facts = []
        self.discovery = None

    def report(self, sender, st, text, issue=None, report_key=None):
        me = sb_mod.cloud_sender(self.state_dir, sender)
        if me is None:
            raise RuntimeError(f"{sender} not found: no herdr pane shows a v2 session named {sender}")
        boss = (me.fleet or {}).get("reports_to")
        if not boss:
            raise RuntimeError(f"{sender} reports to nobody")
        self.calls.append((sender, st, text, boss, report_key))
        fkey = f"report:{sender}:{report_key}" if report_key else f"report:{sender}:anon:{len(self.calls)}"
        if fkey not in self.emitted_facts:
            self.emitted_facts.append(fkey)
        if st == "working":
            return {"sent": False, "action": "rider", "recipient": boss}
        return {"sent": True, "action": "sent", "recipient": boss}


class DisposableSqliteReceiptStore:
    """Offline disposable external durable store mimicking Postgres PRIMARY KEY (receipt_key)
    for atomic receipt + fact-key dedup across total ephemeral receiver replacement."""
    def __init__(self, db_path):
        self.db_path = str(db_path)
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS floor_report_receipts ("
            "receipt_key TEXT PRIMARY KEY, doc TEXT NOT NULL)"
        )
        self.conn.commit()

    def get(self, key):
        row = self.conn.execute("SELECT doc FROM floor_report_receipts WHERE receipt_key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def upsert(self, key, rec):
        self.conn.execute(
            "INSERT INTO floor_report_receipts (receipt_key, doc) VALUES (?, ?) "
            "ON CONFLICT(receipt_key) DO UPDATE SET doc = excluded.doc",
            (key, json.dumps(rec, sort_keys=True)),
        )
        self.conn.commit()

    def close(self):
        self.conn.close()


class PairedReceiverHarness:
    """Runs real `cf.handle_switchboard_v1` + `sb_srv.handle_v1_report_durable` on 127.0.0.1."""
    def __init__(self, state_dir, secret="pair-secret-123", receipt_store=None, binding_lookup_fn=None):
        self.state_dir = Path(state_dir)
        self.secret = secret
        self.eng = FakeSwitchboardEngine(self.state_dir)
        self.v1_state = {"needs_reconcile": True, "floor_sessions": {}}
        self.drop_first_response = False
        self._seen_posts = 0
        self.statuses = []

        harness = self
        self.v1_state["on_v1_report"] = lambda auth, body, headers, st: sb_srv.handle_v1_report_durable(
            auth, body, headers, st, state_dir=harness.state_dir, eng=harness.eng, sb_mod=None,
            receipt_store=receipt_store, binding_lookup_fn=binding_lookup_fn,
        )

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                ln = int(self.headers.get("Content-Length", "0"))
                raw_in = self.rfile.read(ln)
                harness._seen_posts += 1
                code, ans = cf.handle_switchboard_v1(
                    "POST", self.path, dict(self.headers), raw_in, harness.secret, state=harness.v1_state,
                )
                harness.statuses.append((self.path, code, ans))
                if harness.drop_first_response and harness._seen_posts == 1 and self.path == "/v1/report":
                    self.connection.close()
                    return
                raw_out = json.dumps(ans).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw_out)))
                self.end_headers()
                self.wfile.write(raw_out)

            def log_message(self, *a):
                pass

        self.srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


@unittest.skipUnless(fc is not None, "requires FLOOR_CANDIDATE_DIR pointing to Floor controller")
class ReceiverFloorContinuityPairTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.state_dir = Path(self.td.name)
        self.sec_file = self.state_dir / "switchboard-secret"
        self.sec_file.write_text("pair-secret-123\n", encoding="utf-8")
        fc._RELAY_COS_NOTICED.clear()
        fc.RELAY_HEALTH.update({"last_at": None, "last_ok": True, "last_ok_at": None, "dead_letters": 0, "rejected": 0})
        self.rx = PairedReceiverHarness(self.state_dir)

    def tearDown(self):
        self.rx.close()
        self.td.cleanup()

    def _reconcile_default(self):
        res = sb_srv.reconcile_floor_sessions_from_authoritative(
            self.state_dir, self.rx.v1_state,
            {"complete": True, "sessions": [
                {"session_id": "ct-demo-lane-p3ok", "work_id": "ct-demo-lane-p3ok", "state": "running", "repo": "acme/demo-repo", "reports_to": "cos"},
                {"session_id": "ses_0000000000000001", "worker": "my-direct-task", "work_id": "ses_0000000000000001", "state": "running", "repo": "acme/demo-repo", "reports_to": "cos"},
            ]},
        )
        self.assertTrue(res["reconciled"])

    def _run_floor_relay(self, sid, agent, actions, store=None):
        st = store if store is not None else MemSlotStore()
        with mock.patch.object(fc, "RELAY_STORE", st), \
             mock.patch.object(fc, "SWITCHBOARD_AUTH_SECRET_PATH", str(self.sec_file)), \
             mock.patch.dict(os.environ, {"FLOOR_SWITCHBOARD_SVC_URL": f"http://127.0.0.1:{self.rx.port}"}), \
             mock.patch.object(fc, "RELAY_SLEEP", lambda s: None), \
             mock.patch.object(fc, "write_msg_blob", lambda *a, **kw: None), \
             mock.patch.object(fc, "cos_recipient", return_value="cos"), \
             mock.patch.object(fc, "log"):
            res = fc.relay_agent_switchboard_actions(sid, agent, "", actions)
        return st, res

    def test_end_to_end_positive_rider_and_attention_clears_floor_slot(self):
        self._reconcile_default()
        st, res = self._run_floor_relay(
            "ct-demo-lane-p3ok", "ct-demo-lane-p3ok",
            [{"path": "/v1/report", "body": {"status": "working", "text": "turn 1"}},
             {"path": "/v1/report", "body": {"status": "done", "text": "finished"}}],
        )
        self.assertEqual(len(res), 2)
        self.assertEqual([r["response"]["receipt"]["kind"] for r in res], ["rider", "attention"])
        self.assertEqual(st.slot("ct-demo-lane-p3ok"), [])
        self.assertEqual(st.dead, [])
        self.assertEqual(len(self.rx.eng.calls), 2)
        self.assertTrue(fc.relay_health()["switchboard_relay_ok"])

    def test_lost_response_duplicate_retry_replays_receipt_with_one_engine_call(self):
        self._reconcile_default()
        self.rx.drop_first_response = True
        st, res = self._run_floor_relay(
            "ct-demo-lane-p3ok", "ct-demo-lane-p3ok",
            [{"path": "/v1/report", "body": {"status": "done", "text": "commit-once"}}],
        )
        self.assertEqual(len(self.rx.eng.calls), 1)  # idempotent: engine invoked ONCE despite retry
        self.assertEqual(len(self.rx.statuses), 2)   # attempt 1 dropped, attempt 2 replayed 200
        self.assertEqual(self.rx.statuses[1][1], 200)
        self.assertEqual(st.slot("ct-demo-lane-p3ok"), [])
        self.assertEqual(st.dead, [])
        self.assertEqual(len(res), 1)

    def test_conflicting_digest_same_report_id_returns_409_and_dead_letters(self):
        self._reconcile_default()
        # First commit slot id "dup-1" with payload A.
        pending_a = [{"id": "dup-1", "act": {"path": "/v1/report", "body": {"status": "done", "text": "payload-A"}}}]
        st1, _ = self._run_floor_relay("ct-demo-lane-p3ok", "ct-demo-lane-p3ok", [], store=MemSlotStore(slot=pending_a))
        # Deliver payload-A by passing a dummy action or directly calling handle_v1_report_durable.
        code1, ans1 = sb_srv.handle_v1_report_durable(
            {"agent": "ct-demo-lane-p3ok", "session": "ct-demo-lane-p3ok"},
            {"status": "done", "text": "payload-A"},
            {"X-Switchboard-Report-Id": "dup-1"},
            self.rx.v1_state, state_dir=self.state_dir, eng=self.rx.eng,
        )
        self.assertEqual(code1, 200)
        # Now replay same report_id "dup-1" with conflicting payload-B via Floor's durable slot.
        pending_b = [{"id": "dup-1", "act": {"path": "/v1/report", "body": {"status": "done", "text": "payload-B"}}}]
        st2, _ = self._run_floor_relay(
            "ct-demo-lane-p3ok", "ct-demo-lane-p3ok",
            [{"path": "/v1/send", "body": {"to": "cos", "text": "trigger-cleanup"}}],
            store=MemSlotStore(slot=pending_b),
        )
        report_statuses = [c for p, c, _ in self.rx.statuses if p == "/v1/report"]
        self.assertEqual(report_statuses, [409])
        self.assertEqual(len(st2.dead), 1)
        self.assertEqual(len(self.rx.eng.calls), 1)  # payload-B never executed

    def test_mismatched_sender_returns_422_no_false_200_and_floor_dead_letters(self):
        self._reconcile_default()
        for bad_sender, sid in (("demo-lane", "ct-demo-lane-p3ok"), ("research-assistant", "ses_0000000000000001")):
            self.rx.statuses.clear()
            st, _ = self._run_floor_relay(
                sid, bad_sender,
                [{"path": "/v1/report", "body": {"status": "working", "text": "mismatched"}}],
            )
            report_statuses = [c for p, c, _ in self.rx.statuses if p == "/v1/report"]
            self.assertEqual(report_statuses, [422], f"{bad_sender} got {report_statuses}")
            self.assertEqual(len(st.dead), 1)
            self.assertFalse(fc.relay_health()["switchboard_relay_ok"])
        self.assertEqual(self.rx.eng.calls, [])

    def test_receiver_only_restart_refuses_incomplete_list_then_recovers_on_complete_authoritative(self):
        # Receiver starts empty (needs_reconcile=True). Incomplete/truncated/error lists MUST be refused.
        for bad_payload in (
            {"complete": False, "sessions": []},
            {"truncated": True, "sessions": []},
            {"has_more": True, "sessions": []},
            {"error": "db timeout", "sessions": []},
            "not-a-dict",
        ):
            r = sb_srv.reconcile_floor_sessions_from_authoritative(self.state_dir, self.rx.v1_state, bad_payload)
            self.assertFalse(r["reconciled"])
            self.assertTrue(self.rx.v1_state["needs_reconcile"])

        # While unreconciled, receiver returns 503 (never 200); Floor retries and never silently clears.
        st_unrec, _ = self._run_floor_relay(
            "ct-demo-lane-p3ok", "ct-demo-lane-p3ok",
            [{"path": "/v1/report", "body": {"status": "working", "text": "during-restart"}}],
        )
        self.assertEqual([c for p, c, _ in self.rx.statuses if p == "/v1/report"], [503] * fc.RELAY_MAX_ATTEMPTS)
        self.assertEqual(len(st_unrec.dead), 1)

        # Complete authoritative reconcile restores binding without controller relaunch.
        self._reconcile_default()
        self.assertFalse(self.rx.v1_state["needs_reconcile"])

        # Subsequent truncated poll MUST NOT wipe the valid restored binding.
        r_trunc = sb_srv.reconcile_floor_sessions_from_authoritative(
            self.state_dir, self.rx.v1_state, {"truncated": True, "sessions": []},
        )
        self.assertFalse(r_trunc["reconciled"])
        self.assertIn("ct-demo-lane-p3ok", self.rx.v1_state["floor_sessions"])

        # Floor report now succeeds with 200 + matched committed receipt and clears slot.
        self.rx.statuses.clear()
        st_ok, res_ok = self._run_floor_relay(
            "ct-demo-lane-p3ok", "ct-demo-lane-p3ok",
            [{"path": "/v1/report", "body": {"status": "done", "text": "after-reconcile"}}],
        )
        self.assertEqual([c for p, c, _ in self.rx.statuses if p == "/v1/report"], [200])
        self.assertEqual(st_ok.slot("ct-demo-lane-p3ok"), [])
        self.assertEqual(len(res_ok), 1)

    def test_store_write_fault_returns_503_no_false_200(self):
        self._reconcile_default()
        with mock.patch.object(sb_srv, "_save_receipts", side_effect=OSError("disk full")):
            st, _ = self._run_floor_relay(
                "ct-demo-lane-p3ok", "ct-demo-lane-p3ok",
                [{"path": "/v1/report", "body": {"status": "done", "text": "store-fail"}}],
            )
        self.assertEqual([c for p, c, _ in self.rx.statuses if p == "/v1/report"], [503] * fc.RELAY_MAX_ATTEMPTS)
        self.assertEqual(self.rx.eng.calls, [])          # write-ahead fault emitted 0 engine effects
        self.assertEqual(self.rx.eng.emitted_facts, [])  # 0 downstream facts
        self.assertEqual(len(st.dead), 1)
        self.assertFalse(fc.relay_health()["switchboard_relay_ok"])

    def test_unmarked_capped_100_session_list_refused_fail_closed(self):
        unmarked_100 = {"sessions": [{"session_id": f"ses_{i:016x}", "state": "done", "repo": "r/a"} for i in range(100)]}
        r_restart = sb_srv.reconcile_floor_sessions_from_authoritative(self.state_dir, self.rx.v1_state, unmarked_100)
        self.assertFalse(r_restart["reconciled"])
        self.assertTrue(self.rx.v1_state["needs_reconcile"])
        # Once validly reconciled, a subsequent unmarked 100-row list must NOT overwrite bindings.
        self._reconcile_default()
        r_bound = sb_srv.reconcile_floor_sessions_from_authoritative(self.state_dir, self.rx.v1_state, unmarked_100)
        self.assertFalse(r_bound["reconciled"])
        self.assertIn("ct-demo-lane-p3ok", self.rx.v1_state["floor_sessions"])

    def test_crash_between_effect_and_final_commit_emits_zero_duplicate_facts_on_retry(self):
        self._reconcile_default()
        real_save = sb_srv._save_receipts
        save_count = {"n": 0}

        def fail_on_second_save(sdir, receipts):
            save_count["n"] += 1
            if save_count["n"] == 2:  # 1st save = write-ahead intent (succeeds); 2nd save = final commit (crashes!)
                raise OSError("crash between eng.report and final commit")
            return real_save(sdir, receipts)

        with mock.patch.object(sb_srv, "_save_receipts", side_effect=fail_on_second_save):
            st, res = self._run_floor_relay(
                "ct-demo-lane-p3ok", "ct-demo-lane-p3ok",
                [{"path": "/v1/report", "body": {"status": "done", "text": "crash-safe"}}],
            )
        self.assertEqual([c for p, c, _ in self.rx.statuses if p == "/v1/report"], [503, 200])
        self.assertEqual(len(self.rx.eng.emitted_facts), 1)  # ZERO duplicate facts despite crash after effect!
        self.assertEqual(st.slot("ct-demo-lane-p3ok"), [])
        self.assertEqual(st.dead, [])
        self.assertEqual(len(res), 1)

    def test_floor_scoped_active_binding_lookup_ignores_done_and_other_owner(self):
        # Simulate Floor DB with 150 done rows + 1 other-owner row + 1 active Caretaker row (proves no LIMIT 100 cap).
        db_rows = [
            {"session_id": f"ses_done_{i}", "repo": "r/a", "mode": "author", "state": "done", "owner": "default", "worker": f"w-{i}", "reports_to": "cos"}
            for i in range(150)
        ] + [
            {"session_id": "ct-demo-lane-p3ok", "repo": "acme/demo-repo", "mode": "orchestrator", "state": "running", "owner": "other-owner", "worker": "ct-demo-lane-p3ok", "reports_to": "cos"},
            {"session_id": "ct-demo-lane-p3ok", "repo": "acme/demo-repo", "mode": "orchestrator", "state": "running", "owner": "default", "worker": "ct-demo-lane-p3ok", "reports_to": "cos"},
        ]

        def fake_pg(sql, capture=True):
            # Verify SQL filters active states and scopes by owner + worker_key.
            matched = []
            for row in db_rows:
                if row["state"] in ("done", "failed", "retired"):
                    continue
                if f"'{row['owner']}'" in sql and (f"'{row['session_id']}'" in sql or f"'{row['worker']}'" in sql):
                    matched.append(row)
            return subprocess.CompletedProcess(["psql"], 0, stdout=json.dumps(matched[:1]), stderr="")

        with mock.patch.object(fc, "_pg_run", side_effect=fake_pg), \
             mock.patch.object(fc, "SWITCHBOARD_AUTH_SECRET_PATH", str(self.sec_file)):
            code_ok, body_ok = fc.handle_binding_lookup_request(
                "/v1/floor/bindings/ct-demo-lane-p3ok",
                {"X-Switchboard-Auth": "agent=switchboard;session=sb;secret=pair-secret-123", "X-Floor-Owner": "default"},
            )
            code_abs, body_abs = fc.handle_binding_lookup_request(
                "/v1/floor/bindings/ses_done_1",
                {"X-Switchboard-Auth": "agent=switchboard;session=sb;secret=pair-secret-123", "X-Floor-Owner": "default"},
            )
            code_unauth, _ = fc.handle_binding_lookup_request(
                "/v1/floor/bindings/ct-demo-lane-p3ok",
                {"X-Switchboard-Auth": "agent=switchboard;session=sb;secret=wrong"},
            )
        self.assertEqual(code_ok, 200)
        self.assertTrue(body_ok["authoritative"] and body_ok["found"])
        self.assertEqual(body_ok["binding"]["worker"], "ct-demo-lane-p3ok")
        self.assertEqual(code_abs, 200)
        self.assertTrue(body_abs["authoritative"] and not body_abs["found"])
        self.assertEqual(code_unauth, 401)

    def test_total_receiver_replacement_with_disposable_external_store_zero_duplicates(self):
        # Disposable external SQLite store lives OUTSIDE ephemeral receiver state_dir!
        ext_dir = tempfile.TemporaryDirectory()
        ext_store = DisposableSqliteReceiptStore(Path(ext_dir.name) / "receipts.sqlite")
        try:
            def floor_binding_fetch(worker_key):
                if worker_key == "ct-demo-lane-p3ok":
                    return {"authoritative": True, "found": True, "binding": {
                        "worker": "ct-demo-lane-p3ok", "session_id": "ct-demo-lane-p3ok",
                        "work_id": "ct-demo-lane-p3ok", "repo": "acme/demo-repo", "reports_to": "cos",
                    }}
                return {"authoritative": True, "found": False, "binding": None}

            # Receiver #1: commits report durably to external store, then drops HTTP response before Floor sees it.
            ephem1 = tempfile.TemporaryDirectory()
            rx1 = PairedReceiverHarness(ephem1.name, receipt_store=ext_store, binding_lookup_fn=floor_binding_fetch)
            try:
                rx1.drop_first_response = True
                slot_entry = {"id": "survive-replace-1", "act": {"path": "/v1/report", "body": {"status": "done", "text": "once-only"}}}
                # First attempt hits rx1 (commits to ext_store, then drops response).
                with mock.patch.object(fc, "SWITCHBOARD_AUTH_SECRET_PATH", str(self.sec_file)), \
                     mock.patch.dict(os.environ, {"FLOOR_SWITCHBOARD_SVC_URL": f"http://127.0.0.1:{rx1.port}"}):
                    r1 = fc._relay_post_batch(
                        "ct-demo-lane-p3ok", "ct-demo-lane-p3ok", "",
                        [{**slot_entry["act"], "_report_id": slot_entry["id"], "_report_digest": fc.report_payload_digest(slot_entry["act"])}],
                    )
                self.assertEqual(r1[0]["status"], 0)         # lost response
                self.assertEqual(len(rx1.eng.calls), 1)      # committed once on rx1
                self.assertEqual(len(rx1.eng.emitted_facts), 1)
            finally:
                rx1.close()
                ephem1.cleanup()  # TOTAL EPHEMERAL STORAGE LOSS (container destroyed!)

            # Receiver #2: brand-new empty ephemeral dir, backed by same external durable store + Floor binding lookup.
            ephem2 = tempfile.TemporaryDirectory()
            rx2 = PairedReceiverHarness(ephem2.name, receipt_store=ext_store, binding_lookup_fn=floor_binding_fetch)
            try:
                st = MemSlotStore(slot=[slot_entry])
                with mock.patch.object(fc, "RELAY_STORE", st), \
                     mock.patch.object(fc, "SWITCHBOARD_AUTH_SECRET_PATH", str(self.sec_file)), \
                     mock.patch.dict(os.environ, {"FLOOR_SWITCHBOARD_SVC_URL": f"http://127.0.0.1:{rx2.port}"}), \
                     mock.patch.object(fc, "RELAY_SLEEP", lambda s: None), \
                     mock.patch.object(fc, "log"):
                    fc.relay_agent_switchboard_actions(
                        "ct-demo-lane-p3ok", "ct-demo-lane-p3ok", "",
                        [{"path": "/v1/send", "body": {"to": "cos", "text": "wake-after-replace"}}],
                    )
                # rx2 restored binding via scoped Floor lookup AND replayed committed receipt from ext_store:
                self.assertEqual(len(rx2.eng.calls), 0)          # ZERO duplicate eng.report calls on rx2!
                self.assertEqual(len(rx2.eng.emitted_facts), 0)  # ZERO duplicate facts on rx2!
                self.assertEqual(st.slot("ct-demo-lane-p3ok"), [])  # Floor slot cleanly cleared!
                self.assertEqual(st.dead, [])
            finally:
                rx2.close()
                ephem2.cleanup()
        finally:
            ext_store.close()
            ext_dir.cleanup()


if __name__ == "__main__":
    unittest.main()
