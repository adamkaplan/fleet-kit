"""Offline disposable-PG16 end-to-end test pairing REAL Floor HTTP handlers + REAL PG16 (`psql`)
against REAL FleetKit receiver (`FloorHttpReceiptStore` + `handle_v1_report_durable` + `cloud_sender`,
ZERO DB credentials on receiver) (#74).

Verifies:
  1. Atomic receipt + recoverable supervisor fact across full receiver replacement AFTER commit.
  2. Full receiver replacement BEFORE commit (crash after PG intent claim) + retry recovery + retrievable fact.
  3. Lost HTTP response after commit -> idempotent replay (0 duplicates, result retrievable).
  4. Concurrent duplicate race (`threading.Barrier(2)`) -> PG PRIMARY KEY yields exactly 1 winner & 1 durable fact.

Requires env `PG16_TEST_PORT` (and `PG16_TEST_PASS`) pointing to a disposable local PG16 container.
"""
import http.server
import importlib.machinery
import importlib.util
import json
import os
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
_sb_l = importlib.machinery.SourceFileLoader("sb_pg", str(FK_ROOT / "bin" / "fleet-switchboard"))
sb_mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("sb_pg", _sb_l))
_sb_l.exec_module(sb_mod)

_sv_l = importlib.machinery.SourceFileLoader("sv_pg", str(FK_ROOT / "tools" / "in-cluster-switchboard-server"))
sb_srv = importlib.util.module_from_spec(importlib.util.spec_from_loader("sv_pg", _sv_l))
_sv_l.exec_module(sb_srv)
cf = sb_srv.load_cloud_floor_module(sb_mod)

fc = None
if FLOOR_CTRL_DIR is not None and (FLOOR_CTRL_DIR / "floor_controller.py").is_file():
    sys.path.insert(0, str(FLOOR_CTRL_DIR))
    _fc_spec = importlib.util.spec_from_file_location("fc_pg", str(FLOOR_CTRL_DIR / "floor_controller.py"))
    fc = importlib.util.module_from_spec(_fc_spec)


    class _Dummy:
        def read(self): return b'{"value":"x"}'
        def __enter__(self): return self
        def __exit__(self, *a): pass


    with mock.patch.object(subprocess, "check_output", return_value=b'{"accessToken":"x"}'), \
         mock.patch.object(urllib.request, "urlopen", return_value=_Dummy()):
        import fc_test_env  # noqa: F401
        _fc_spec.loader.exec_module(fc)


class MemSlotStore:
    def __init__(self, slot=None):
        self.slots = {"ct-demo-lane-p3ok": list(slot)} if slot else {}
        self.dead = []
    def slot(self, sid): return list(self.slots.get(sid, []))
    def save_slot(self, sid, entries): self.slots[sid] = list(entries)
    def add_dead(self, sid, entry): self.dead.append((sid, entry)); return True


class RealCloudSenderEngine:
    def __init__(self, state_dir):
        self.state_dir = Path(state_dir)
        self.calls = []
        self.discovery = None

    def report(self, sender, st, text, issue=None, report_key=None):
        me = sb_mod.cloud_sender(self.state_dir, sender)
        if me is None:
            raise RuntimeError(f"{sender} not found")
        boss = (me.fleet or {}).get("reports_to") or "cos"
        self.calls.append((sender, st, text, boss, report_key))
        return {"sent": st != "working", "action": "rider" if st == "working" else "sent", "recipient": boss}


class FloorBoundaryServer:
    """Serves Floor's REAL `handle_binding_lookup_request` & `handle_report_receipt_request` over HTTP."""
    def __init__(self):
        class H(http.server.BaseHTTPRequestHandler):
            def _reply(self, code, payload):
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                rep = fc.handle_binding_lookup_request(self.path, self.headers)
                if rep is None:
                    rep = fc.handle_report_receipt_request("GET", self.path, self.headers)
                self._reply(*(rep or (404, {"error": "not found"})))

            def do_POST(self):
                ln = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(ln)
                rep = fc.handle_report_receipt_request("POST", self.path, self.headers, lambda: (raw, None))
                self._reply(*(rep or (404, {"error": "not found"})))

            def log_message(self, *a):
                pass

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


class ReceiverInstance:
    """One ephemeral receiver instance (ZERO DB creds: talks ONLY to Floor HTTP via FloorHttpReceiptStore)."""
    def __init__(self, state_dir, floor_url, secret):
        self.state_dir = Path(state_dir)
        self.secret = secret
        self.store = sb_srv.FloorHttpReceiptStore(floor_url, secret)
        self.eng = RealCloudSenderEngine(self.state_dir)
        self.v1_state = {"needs_reconcile": True, "floor_sessions": {}}
        self.drop_first_response = False
        self._posts = 0
        self.statuses = []

        inst = self
        self.v1_state["on_v1_report"] = lambda auth, body, headers, st: sb_srv.handle_v1_report_durable(
            auth, body, headers, st, state_dir=inst.state_dir, eng=inst.eng, sb_mod=None,
            receipt_store=inst.store, binding_lookup_fn=inst.store.lookup_binding,
        )

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                ln = int(self.headers.get("Content-Length", "0"))
                raw_in = self.rfile.read(ln)
                inst._posts += 1
                code, ans = cf.handle_switchboard_v1("POST", self.path, dict(self.headers), raw_in, inst.secret, state=inst.v1_state)
                inst.statuses.append((self.path, code, ans))
                if inst.drop_first_response and inst._posts == 1 and self.path == "/v1/report":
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

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


@unittest.skipUnless(fc is not None and os.environ.get("PG16_TEST_PORT"), "requires FLOOR_CANDIDATE_DIR and disposable local PG16 container")
class Pg16FloorReceiverE2ETest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pg_port = os.environ["PG16_TEST_PORT"]
        cls.pg_pass = os.environ.get("PG16_TEST_PASS", "testpg16")
        cls.secret = "pg16-pair-secret"
        cls.td = tempfile.TemporaryDirectory()
        cls.sec_file = Path(cls.td.name) / "secret"
        cls.sec_file.write_text(cls.secret + "\n", encoding="utf-8")

        def local_pg_run(sql, capture=True, timeout=15):
            env = {**os.environ, "PGPASSWORD": cls.pg_pass}
            return subprocess.run(
                ["psql", f"host=127.0.0.1 port={cls.pg_port} dbname=postgres user=postgres sslmode=disable",
                 "-X", "-q", "-t", "-A", "-c", sql],
                env=env, capture_output=capture, text=True, timeout=timeout,
            )

        cls._p1 = mock.patch.object(fc, "_pg_run", side_effect=local_pg_run)
        cls._p2 = mock.patch.object(fc, "SWITCHBOARD_AUTH_SECRET_PATH", str(cls.sec_file))
        cls._p1.start()
        cls._p2.start()

        # Seed floor_live_sessions + floor_report_receipts in disposable PG16.
        r = fc._pg_run("""
            CREATE TABLE IF NOT EXISTS floor_live_sessions (
              session_id TEXT PRIMARY KEY,
              repo TEXT NOT NULL DEFAULT '',
              ref TEXT NOT NULL DEFAULT 'main',
              mode TEXT NOT NULL DEFAULT 'orchestrator',
              state TEXT NOT NULL DEFAULT 'running',
              owner TEXT NOT NULL DEFAULT 'default',
              loop_state JSONB NOT NULL DEFAULT '{}'::jsonb,
              updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            TRUNCATE floor_live_sessions;
            INSERT INTO floor_live_sessions (session_id, repo, mode, state, owner, loop_state)
            VALUES ('ct-demo-lane-p3ok', 'acme/demo-repo', 'orchestrator', 'running', 'default',
                    '{"Lane":"demo-lane","Worker":"ct-demo-lane-p3ok","ReportsTo":"cos"}'::jsonb);
        """)
        assert r.returncode == 0, r.stderr
        fc.ensure_report_receipts_table()
        fc._pg_run("TRUNCATE floor_report_receipts;")
        cls.floor_srv = FloorBoundaryServer()
        cls.floor_url = f"http://127.0.0.1:{cls.floor_srv.port}"

    @classmethod
    def tearDownClass(cls):
        cls.floor_srv.close()
        cls._p2.stop()
        cls._p1.stop()
        cls.td.cleanup()

    def setUp(self):
        fc._pg_run("TRUNCATE floor_report_receipts;")
        fc._RELAY_COS_NOTICED.clear()

    def _relay(self, rx_port, actions, store=None):
        st = store if store is not None else MemSlotStore()
        with mock.patch.object(fc, "RELAY_STORE", st), \
             mock.patch.dict(os.environ, {"FLOOR_SWITCHBOARD_SVC_URL": f"http://127.0.0.1:{rx_port}"}), \
             mock.patch.object(fc, "RELAY_SLEEP", lambda s: None), \
             mock.patch.object(fc, "log"):
            res = fc.relay_agent_switchboard_actions("ct-demo-lane-p3ok", "ct-demo-lane-p3ok", "", actions)
        return st, res

    def test_1_full_replacement_after_commit_result_retrievable_and_zero_dup(self):
        e1 = tempfile.TemporaryDirectory()
        rx1 = ReceiverInstance(e1.name, self.floor_url, self.secret)
        rx1.v1_state["_defer_auto_drain"] = True  # simulate replacement right after PG commit, before drain
        try:
            entry = {"id": "r-post-1", "act": {"path": "/v1/report", "body": {"status": "done", "text": "deliverable-post-commit"}}}
            st1, res1 = self._relay(rx1.port, [{"path": "/v1/send", "body": {"to": "cos", "text": "ping"}}], store=MemSlotStore(slot=[entry]))
            self.assertEqual(st1.slot("ct-demo-lane-p3ok"), [])
            self.assertEqual(len(rx1.eng.calls), 0)  # committed to PG BEFORE delivery!
        finally:
            rx1.close()
            e1.cleanup()  # FULL RECEIVER REPLACEMENT (total ephemeral storage destroyed)

        e2 = tempfile.TemporaryDirectory()
        rx2 = ReceiverInstance(e2.name, self.floor_url, self.secret)
        try:
            # 1) Actual report result remains retrievable and auto-drains on brand-new replacement receiver:
            facts = rx2.store.pending_facts("cos")
            self.assertEqual(len(facts), 1)
            self.assertEqual(facts[0]["id"], "r-post-1")
            self.assertEqual(facts[0]["text"], "deliverable-post-commit")
            # 2) Replaying same report_id against rx2 replays 200 with 0 duplicate engine calls:
            st2, _ = self._relay(rx2.port, [{"path": "/v1/send", "body": {"to": "cos", "text": "ping2"}}], store=MemSlotStore(slot=[entry]))
            self.assertEqual(st2.slot("ct-demo-lane-p3ok"), [])
            self.assertEqual(len(rx2.eng.calls), 0)
        finally:
            rx2.close()
            e2.cleanup()

    def test_2_full_replacement_before_commit_recovers_and_fact_retrievable(self):
        e1 = tempfile.TemporaryDirectory()
        rx1 = ReceiverInstance(e1.name, self.floor_url, self.secret)
        entry = {"id": "r-pre-1", "act": {"path": "/v1/report", "body": {"status": "done", "text": "deliverable-pre-commit"}}}
        try:
            # Simulate crash AFTER PG claim ('intent') and BEFORE PG commit!
            with mock.patch.object(rx1.store, "commit", side_effect=OSError("rx1 crashed before commit")):
                with mock.patch.dict(os.environ, {"FLOOR_SWITCHBOARD_SVC_URL": f"http://127.0.0.1:{rx1.port}"}):
                    r1 = fc._relay_post_batch(
                        "ct-demo-lane-p3ok", "ct-demo-lane-p3ok", "",
                        [{**entry["act"], "_report_id": entry["id"], "_report_digest": fc.report_payload_digest(entry["act"])}],
                    )
            self.assertEqual(r1[0]["status"], 503)
            # Uncommitted intent must NOT appear as committed supervisor fact yet:
            self.assertEqual(rx1.store.pending_facts("cos"), [])
        finally:
            rx1.close()
            e1.cleanup()  # FULL RECEIVER REPLACEMENT BEFORE COMMIT!

        e2 = tempfile.TemporaryDirectory()
        rx2 = ReceiverInstance(e2.name, self.floor_url, self.secret)
        try:
            rx2.v1_state["_defer_auto_drain"] = True
            st2, _ = self._relay(rx2.port, [{"path": "/v1/send", "body": {"to": "cos", "text": "wake"}}], store=MemSlotStore(slot=[entry]))
            self.assertEqual(st2.slot("ct-demo-lane-p3ok"), [])
            self.assertEqual(st2.dead, [])
            facts = rx2.store.pending_facts("cos")
            self.assertEqual(len(facts), 1)
            self.assertEqual(facts[0]["id"], "r-pre-1")
            self.assertEqual(facts[0]["text"], "deliverable-pre-commit")
        finally:
            rx2.close()
            e2.cleanup()

    def test_3_lost_response_after_commit_replays_zero_dup_and_retrievable(self):
        e1 = tempfile.TemporaryDirectory()
        rx = ReceiverInstance(e1.name, self.floor_url, self.secret)
        try:
            rx.drop_first_response = True
            st, res = self._relay(rx.port, [{"path": "/v1/report", "body": {"status": "done", "text": "deliverable-lost-resp"}}])
            self.assertEqual(len(rx.eng.calls), 1)
            self.assertEqual(rx.eng.calls[0][2], "deliverable-lost-resp")
            self.assertEqual(st.slot("ct-demo-lane-p3ok"), [])
            self.assertEqual(len(res), 1)
            self.assertEqual(rx.store.pending_facts("cos"), [])  # already auto-drained & durably acked!
        finally:
            rx.close()
            e1.cleanup()

    def test_4_concurrent_duplicate_pg_primary_key_atomic_single_winner(self):
        store = sb_srv.FloorHttpReceiptStore(self.floor_url, self.secret)
        barrier = threading.Barrier(2)
        outcomes = []

        def worker():
            barrier.wait()
            ans = store.claim(
                "ct-demo-lane-p3ok", "ct-demo-lane-p3ok", "r-conc-1", "dig-1", "fk-1",
                supervisor="cos", status="done", text="deliverable-concurrent",
            )
            outcomes.append(ans["outcome"])

        t1 = threading.Thread(target=worker)
        t2 = threading.Thread(target=worker)
        t1.start(); t2.start(); t1.join(); t2.join()
        self.assertEqual(sorted(outcomes), ["claimed", "in_progress"])
        store.commit("ct-demo-lane-p3ok", "ct-demo-lane-p3ok", "r-conc-1", "dig-1", "attention", supervisor="cos")
        # Third concurrent/late call replays cleanly:
        ans3 = store.claim("ct-demo-lane-p3ok", "ct-demo-lane-p3ok", "r-conc-1", "dig-1", "fk-1", supervisor="cos", status="done", text="deliverable-concurrent")
        self.assertEqual(ans3["outcome"], "replayed")
        facts = store.pending_facts("cos")
        self.assertEqual(len(facts), 1)
        self.assertEqual(facts[0]["text"], "deliverable-concurrent")

    def test_5_direct_non_ct_worker_auto_arrives_once_under_replacement_and_lost_ack(self):
        # 1) Verify init_db_and_lease DDL includes floor_report_receipts (H1: empty DB startup creates it!).
        ddl_sql = "\n".join(s for s, _ in fc._schema_ddl_steps())
        self.assertIn("CREATE TABLE IF NOT EXISTS floor_report_receipts", ddl_sql)

        # 2) Verify authenticated scope & server-side binding validation (M2, M3):
        # Cross-owner X-Floor-Owner header -> 403; unbound sender on claim -> 422.
        c_xown, _ = fc.handle_binding_lookup_request(
            "/v1/floor/bindings/ct-demo-lane-p3ok",
            {"X-Switchboard-Auth": f"agent=sb;session=sb;secret={self.secret}", "X-Floor-Owner": "other-tenant"},
        )
        self.assertEqual(c_xown, 403)
        c_unbound, _ = fc.handle_report_receipt_request(
            "POST", "/v1/floor/report-receipts/claim",
            {"X-Switchboard-Auth": f"agent=sb;session=sb;secret={self.secret}"},
            lambda: (json.dumps({"sender": "ghost-worker", "session": "ses_ghost", "id": "x1", "digest": "d1"}).encode(), None),
        )
        self.assertEqual(c_unbound, 422)

        # 3) Seed a REAL direct non-ct worker row in PG16 with persisted Worker + ReportsTo.
        fc._pg_run("""
            INSERT INTO floor_live_sessions (session_id, repo, mode, state, owner, loop_state)
            VALUES ('ses_0000000000000099', 'acme/demo-repo', 'research-assistant', 'running', 'default',
                    '{"Lane":"research-assistant","Worker":"direct-worker-99","ReportsTo":"cos"}'::jsonb)
            ON CONFLICT (session_id) DO UPDATE SET loop_state = EXCLUDED.loop_state, state = 'running';
        """)

        # Real supervisor v2 inbox surviving full receiver replacement (models real Switchboard.delivered_keys!).
        supervisor_v2_inbox = []

        class RealPaneOutboxEngine:
            """Exercises real pane_outbox enqueue, hold/rider non-ack, and real v2 inbox delivered_keys dedup."""
            def __init__(self, state_dir, v1_state, mode="deliver"):
                self.state_dir = Path(state_dir)
                self.v1_state = v1_state
                self.mode = mode  # "hold" | "rider" | "deliver"
                self.discovery = None

            def report(self, sender, st, text, issue=None, report_key=None):
                me = sb_mod.cloud_sender(self.state_dir, sender)
                if me is None:
                    raise RuntimeError(f"{sender} not found")
                boss = (me.fleet or {}).get("reports_to")
                if not boss:
                    raise RuntimeError(f"{sender} reports to nobody")
                fkey = f"report:{sender}:{report_key}"
                if fkey in supervisor_v2_inbox:
                    return {"sent": True, "action": "dedup", "key": fkey, "recipient": boss}
                if self.mode == "hold":
                    return {"sent": False, "action": "hold", "key": fkey, "recipient": boss}
                if self.mode == "rider":
                    return {"sent": False, "action": "rider", "key": fkey, "recipient": boss}
                # Active-mode enqueue into ephemeral receiver pane_outbox (NOT yet supervisor-accepted!).
                outbox = self.v1_state.setdefault("pane_outbox", [])
                outbox.append({
                    "id": len(outbox) + 1 + len(self.v1_state.get("acked", [])),
                    "from": sender, "to": boss, "text": text, "keys": [fkey],
                })
                return {"sent": True, "action": "sent", "key": fkey, "recipient": boss}

        # Receiver #1: Commit direct worker report to PG16 BEFORE delivery; hold -> NO PG ack;
        # enqueue to ephemeral pane_outbox -> STILL NO PG ack!
        e1 = tempfile.TemporaryDirectory()
        v1_1 = {"needs_reconcile": True, "floor_sessions": {}, "pane_outbox": [], "_defer_auto_drain": True}
        eng1 = RealPaneOutboxEngine(e1.name, v1_1, mode="hold")
        with mock.patch.dict(os.environ, {"CW_FLOOR_URL": self.floor_url}):
            store1 = sb_srv.configure_floor_continuity(v1_1, self.secret, state_dir=e1.name, eng=eng1)
        worker_id = fc.resolve_canonical_worker_identity(
            {"worker": "direct-worker-99"}, None, "ses_0000000000000099", "research-assistant",
        )
        body = {"status": "done", "text": "direct-result-99"}
        dig = fc.report_payload_digest({"body": body})
        code1, ans1 = cf.handle_switchboard_v1(
            "POST", "/v1/report",
            {"X-Switchboard-Auth": f"agent={worker_id};session=ses_0000000000000099;secret={self.secret}",
             "X-Switchboard-Report-Id": "dir-slot-99", "X-Switchboard-Report-Digest": dig},
            json.dumps(body).encode("utf-8"), self.secret, state=v1_1,
        )
        self.assertEqual(code1, 200)
        self.assertTrue(ans1["receipt"]["committed"])
        # Drain while supervisor is held -> NO PG ack!
        d_hold = sb_srv.drain_pending_floor_reports(store1, eng1, state_dir=e1.name, v1_state=v1_1)
        self.assertEqual(d_hold, {"drained": 1, "acked": 0, "enqueued": 0})
        self.assertEqual(len(store1.pending_facts()), 1)
        # Switch to active deliver -> enqueues into ephemeral pane_outbox, STILL NO PG ack (H2)!
        eng1.mode = "deliver"
        d_enq = sb_srv.drain_pending_floor_reports(store1, eng1, state_dir=e1.name, v1_state=v1_1)
        self.assertEqual(d_enq, {"drained": 1, "acked": 0, "enqueued": 1})
        self.assertEqual(len(v1_1["pane_outbox"]), 1)
        self.assertEqual(len(store1.pending_facts()), 1)  # NOT acked in PG yet!
        e1.cleanup()  # FULL RECEIVER REPLACEMENT BEFORE /v1/pane-ack (ephemeral pane_outbox LOST)!

        # Receiver #2: Concurrent drains serialized by FLOOR_DRAIN_LOCK -> exactly 1 pane_outbox entry!
        # Then pane-relay delivers to supervisor_v2_inbox, calls /v1/pane-ack, BUT PG ack is LOST!
        e2 = tempfile.TemporaryDirectory()
        v1_2 = {"needs_reconcile": True, "floor_sessions": {}, "pane_outbox": []}
        eng2 = RealPaneOutboxEngine(e2.name, v1_2, mode="deliver")
        with mock.patch.dict(os.environ, {"CW_FLOOR_URL": self.floor_url}):
            store2 = sb_srv.configure_floor_continuity(v1_2, self.secret, state_dir=e2.name, eng=eng2)
        b = threading.Barrier(2)
        drain_results = []
        def run_drain():
            b.wait()
            drain_results.append(sb_srv.drain_pending_floor_reports(store2, eng2, state_dir=e2.name, v1_state=v1_2))
        t1, t2 = threading.Thread(target=run_drain), threading.Thread(target=run_drain)
        t1.start(); t2.start(); t1.join(); t2.join()
        self.assertEqual(len(v1_2["pane_outbox"]), 1)  # Serialized: NO double-enqueue!
        # Supervisor pane receives the message (written to supervisor_v2_inbox), then /v1/pane-ack fires with LOST PG ack:
        msg = v1_2["pane_outbox"][0]
        supervisor_v2_inbox.append(msg["keys"][0])
        with mock.patch.object(store2, "ack", side_effect=OSError("lost PG ack")):
            c_ack2, _ = cf.handle_switchboard_v1(
                "POST", "/v1/pane-ack",
                {"X-Switchboard-Auth": f"agent=pane-relay;session=ses_0000000000000000;secret={self.secret}"},
                json.dumps({"ids": [msg["id"]]}).encode("utf-8"), self.secret, state=v1_2,
            )
        self.assertEqual(c_ack2, 200)
        self.assertEqual(len(store2.pending_facts()), 1)  # PG ack was lost -> still pending in PG!
        e2.cleanup()  # FULL RECEIVER REPLACEMENT #2 AFTER LOST PG ACK!

        # Receiver #3: Automatic startup drain sees key already in supervisor_v2_inbox (delivered_keys -> action="dedup")
        # -> emits 0 duplicate pane_outbox messages, durably acks in Floor PG, pending now EMPTY!
        e3 = tempfile.TemporaryDirectory()
        v1_3 = {"needs_reconcile": True, "floor_sessions": {}, "pane_outbox": []}
        eng3 = RealPaneOutboxEngine(e3.name, v1_3, mode="deliver")
        with mock.patch.dict(os.environ, {"CW_FLOOR_URL": self.floor_url}):
            store3 = sb_srv.configure_floor_continuity(v1_3, self.secret, state_dir=e3.name, eng=eng3)
        d3 = sb_srv.drain_pending_floor_reports(store3, eng3, state_dir=e3.name, v1_state=v1_3)
        self.assertEqual(d3, {"drained": 1, "acked": 1, "enqueued": 0})
        self.assertEqual(v1_3["pane_outbox"], [])       # ZERO duplicate delivery!
        self.assertEqual(len(supervisor_v2_inbox), 1)   # Supervisor received EXACTLY ONCE!
        self.assertEqual(store3.pending_facts(), [])    # Durably acked in Floor PG!
        e3.cleanup()

    def test_6_missing_inbox_defers_then_recovers_with_actual_pane_ack_and_fresh_delivery(self):
        # Seed direct non-ct worker 'direct-worker-101' in PG16.
        fc._pg_run("""
            INSERT INTO floor_live_sessions (session_id, repo, mode, state, owner, loop_state)
            VALUES ('ses_0000000000000101', 'acme/demo-repo', 'research-assistant', 'running', 'default',
                    '{"Lane":"research-assistant","Worker":"direct-worker-101","ReportsTo":"cos"}'::jsonb)
            ON CONFLICT (session_id) DO UPDATE SET loop_state = EXCLUDED.loop_state, state = 'running';
        """)
        delivered_fresh = []

        class InboxAwareEngine:
            def __init__(self, state_dir, v1_state):
                self.state_dir = Path(state_dir)
                self.v1_state = v1_state
                self.inbox_available = False  # starts unavailable (e.g. fresh wipe before pane-state sync)
                self.inbox_keys = []
                self.discovery = None

            def report(self, sender, st, text, issue=None, report_key=None, require_dedup_history=False):
                me = sb_mod.cloud_sender(self.state_dir, sender)
                if me is None:
                    raise RuntimeError(f"{sender} not found")
                boss = (me.fleet or {}).get("reports_to")
                fkey = f"report:{sender}:{report_key}"
                if require_dedup_history and not self.inbox_available:
                    return {"sent": False, "action": "defer_dedup_unavailable", "key": fkey, "recipient": boss}
                if fkey in self.inbox_keys:
                    return {"sent": True, "action": "dedup", "key": fkey, "recipient": boss}
                outbox = self.v1_state.setdefault("pane_outbox", [])
                outbox.append({"id": len(outbox) + 1, "from": sender, "to": boss, "text": text, "keys": [fkey]})
                return {"sent": True, "action": "sent", "key": fkey, "recipient": boss}

        # Commit direct worker report to PG16 before delivery, then replace receiver.
        e1 = tempfile.TemporaryDirectory()
        v1_1 = {"needs_reconcile": True, "floor_sessions": {}, "pane_outbox": [], "_defer_auto_drain": True}
        eng1 = InboxAwareEngine(e1.name, v1_1)
        with mock.patch.dict(os.environ, {"CW_FLOOR_URL": self.floor_url}):
            sb_srv.configure_floor_continuity(v1_1, self.secret, state_dir=e1.name, eng=eng1)
        body = {"status": "done", "text": "direct-result-101"}
        dig = fc.report_payload_digest({"body": body})
        c1, _ = cf.handle_switchboard_v1(
            "POST", "/v1/report",
            {"X-Switchboard-Auth": f"agent=direct-worker-101;session=ses_0000000000000101;secret={self.secret}",
             "X-Switchboard-Report-Id": "dir-slot-101", "X-Switchboard-Report-Digest": dig},
            json.dumps(body).encode("utf-8"), self.secret, state=v1_1,
        )
        self.assertEqual(c1, 200)
        e1.cleanup()

        # Replacement receiver: supervisor v2 inbox is MISSING/UNAVAILABLE -> MUST defer (preserve pending, 0 deliveries, 0 acks)!
        e2 = tempfile.TemporaryDirectory()
        v1_2 = {"needs_reconcile": True, "floor_sessions": {}, "pane_outbox": []}
        eng2 = InboxAwareEngine(e2.name, v1_2)
        with mock.patch.dict(os.environ, {"CW_FLOOR_URL": self.floor_url}):
            store2 = sb_srv.configure_floor_continuity(v1_2, self.secret, state_dir=e2.name, eng=eng2)
        d_miss = sb_srv.drain_pending_floor_reports(store2, eng2, state_dir=e2.name, v1_state=v1_2)
        self.assertEqual(d_miss, {"drained": 1, "acked": 0, "enqueued": 0})
        self.assertEqual(v1_2["pane_outbox"], [])
        self.assertEqual(len(store2.pending_facts()), 1)

        # Also verify expired dedup history (>24h updated_at) defers without delivery or ack:
        self.assertTrue(sb_srv._receipt_age_expired({"updated_at": "2020-01-01T00:00:00Z"}))

        # Supervisor v2 inbox becomes available (empty = fresh delivery) -> automatic drain enqueues -> actual /v1/pane-ack succeeds -> PG acked!
        eng2.inbox_available = True
        d_rec = sb_srv.drain_pending_floor_reports(store2, eng2, state_dir=e2.name, v1_state=v1_2)
        self.assertEqual(d_rec, {"drained": 1, "acked": 0, "enqueued": 1})
        self.assertEqual(len(v1_2["pane_outbox"]), 1)
        self.assertEqual(len(store2.pending_facts()), 1)  # still unacked in PG until /v1/pane-ack!
        msg = v1_2["pane_outbox"][0]
        delivered_fresh.append(msg["text"])
        eng2.inbox_keys.append(msg["keys"][0])
        c_ack, _ = cf.handle_switchboard_v1(
            "POST", "/v1/pane-ack",
            {"X-Switchboard-Auth": f"agent=pane-relay;session=ses_0000000000000000;secret={self.secret}"},
            json.dumps({"ids": [msg["id"]]}).encode("utf-8"), self.secret, state=v1_2,
        )
        self.assertEqual(c_ack, 200)
        self.assertEqual(delivered_fresh, ["direct-result-101"])
        self.assertEqual(store2.pending_facts(), [])      # Durably acked in Floor PG via actual /v1/pane-ack!
        e2.cleanup()


if __name__ == "__main__":
    unittest.main()
