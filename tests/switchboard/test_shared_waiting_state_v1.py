"""Tests for shared waiting state (`workspec.wait.v1` / `workspec.wait_answer.v1`),
compiled Lean `exec.wait_governance_step`, and non-terminal waiting notices (`spire-project#514`)."""

from __future__ import annotations

import json
from pathlib import Path
import unittest

from fleetkit.exec_client.codec import (
    WAIT_ANSWER_SCHEMA,
    WAIT_SCHEMA,
    CodecError,
    build_wait_answer,
    build_wait_event,
    compute_result_id,
    compute_wait_id,
    validate_wait_answer,
    validate_wait_event,
)
from fleetkit.exec_client.kernel import decide_wait_governance
from fleetkit.exec_client.lifecycle import format_exec_result_wake, format_wait_notice

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "workspec_wait_v1_vectors.json"


class TestSharedWaitingStateV1(unittest.TestCase):
    def test_frozen_shared_vectors_v2_schema_and_protocol(self) -> None:
        doc = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(doc["schema"], "workspec.wait.v1.vectors")
        self.assertEqual(doc["version"], 4)

        for vec in doc["positive"]:
            with self.subTest(positive=vec["name"]):
                payload = vec["payload"]
                if payload["schema"] == WAIT_SCHEMA:
                    out = validate_wait_event(payload)
                    self.assertEqual(out["wait_id"], compute_wait_id(payload["work_id"], payload["cause"], payload["occurrence"]))
                else:
                    self.assertEqual(payload["schema"], WAIT_ANSWER_SCHEMA)
                    out = validate_wait_answer(payload)
                    self.assertEqual(out["msg_sha256"], payload["msg_sha256"])

        for vec in doc["negative_schema"]:
            with self.subTest(negative_schema=vec["name"]):
                fn = validate_wait_event if vec["schema_target"] == WAIT_SCHEMA else validate_wait_answer
                with self.assertRaises(CodecError) as ctx:
                    fn(vec["payload"])
                self.assertEqual(ctx.exception.code, vec["expected_error"])

        # Protocol-level refusals verified via compiled Lean `exec.wait_governance_step`
        for vec in doc["negative_protocol"]:
            with self.subTest(negative_protocol=vec["name"]):
                w = validate_wait_event(vec["wait"])
                a = validate_wait_answer(vec["answer"])
                dec = decide_wait_governance(
                    {
                        "event": "submit_answer",
                        "cause": w["cause"],
                        "status": w["status"],
                        "epoch": w["epoch"],
                        "answer_epoch": a["epoch"],
                        "wake_at": w["wake_at"],
                        "candidate_expires_at": w["candidate_expires_at"],
                        "resumptions_used": w["resumptions_used"],
                        "max_resumptions": w["max_resumptions"],
                        "disposition": a["disposition"],
                        "carrier": a["carrier"],
                        "simulated": a["simulated"],
                        "is_production": vec.get("environment") == "production",
                        "option_in_allowed": True,
                    }
                )
                self.assertFalse(dec["accepted"])
                self.assertEqual(dec["error_code"], vec["expected_error"])

    def test_compiled_lean_governance_rules(self) -> None:
        # 1) open_auto for trunk_contention while resumptions_used < max_resumptions (no question asked)
        d_auto = decide_wait_governance(
            {
                "event": "open_wait",
                "cause": "trunk_contention",
                "status": "open_auto",
                "epoch": 1,
                "wake_at": 1798383600,
                "candidate_expires_at": 1798980000,
                "resumptions_used": 0,
                "max_resumptions": 3,
                "requester_alive": True,
            }
        )
        self.assertTrue(d_auto["accepted"])
        self.assertEqual(d_auto["next_status"], "open_auto")
        self.assertEqual(d_auto["recipient"], "requester")
        self.assertTrue(d_auto["emit_notice"])
        self.assertFalse(d_auto["forward_to_floor"])

        # 2) Exhausted resumptions (3/3) promotes to owner and requires complete promotion packet
        d_exh_inc = decide_wait_governance(
            {
                "event": "open_wait",
                "cause": "trunk_contention",
                "status": "open_promoted",
                "epoch": 1,
                "wake_at": 1798383600,
                "candidate_expires_at": 1798980000,
                "resumptions_used": 3,
                "max_resumptions": 3,
                "has_question": True,
                "has_options": True,
                "has_evidence": False,
                "has_recommendation": True,
            }
        )
        self.assertFalse(d_exh_inc["accepted"])
        self.assertEqual(d_exh_inc["error_code"], "incomplete_promotion_packet")

        d_exh = decide_wait_governance(
            {
                "event": "open_wait",
                "cause": "trunk_contention",
                "status": "open_promoted",
                "epoch": 1,
                "wake_at": 1798383600,
                "candidate_expires_at": 1798980000,
                "resumptions_used": 3,
                "max_resumptions": 3,
                "has_question": True,
                "has_options": True,
                "has_evidence": True,
                "has_recommendation": True,
            }
        )
        self.assertTrue(d_exh["accepted"])
        self.assertEqual(d_exh["next_status"], "open_promoted")
        self.assertEqual(d_exh["recipient"], "owner")

        # 3) Dead requester routes to successor if present, else principal_inbox (NEVER cos)
        d_succ = decide_wait_governance(
            {
                "event": "open_wait",
                "cause": "trunk_contention",
                "status": "open_auto",
                "epoch": 1,
                "wake_at": 100,
                "candidate_expires_at": 200,
                "resumptions_used": 0,
                "max_resumptions": 3,
                "requester_alive": False,
                "has_successor": True,
            }
        )
        self.assertEqual(d_succ["recipient"], "successor")

        d_prin = decide_wait_governance(
            {
                "event": "open_wait",
                "cause": "trunk_contention",
                "status": "open_auto",
                "epoch": 1,
                "wake_at": 100,
                "candidate_expires_at": 200,
                "resumptions_used": 0,
                "max_resumptions": 3,
                "requester_alive": False,
                "has_successor": False,
            }
        )
        self.assertEqual(d_prin["recipient"], "principal_inbox")

        # 4) clarify leaves epoch unchanged, does NOT settle, does NOT forward to Floor; subsequent retry at epoch 1 succeeds
        d_clar = decide_wait_governance(
            {
                "event": "submit_answer",
                "cause": "trunk_contention",
                "status": "open_promoted",
                "epoch": 1,
                "answer_epoch": 1,
                "resumptions_used": 0,
                "max_resumptions": 3,
                "disposition": "clarify",
                "carrier": "requester",
                "option_in_allowed": True,
            }
        )
        self.assertTrue(d_clar["accepted"])
        self.assertFalse(d_clar["settled"])
        self.assertFalse(d_clar["forward_to_floor"])
        self.assertEqual(d_clar["next_epoch"], 1)

        d_retry = decide_wait_governance(
            {
                "event": "submit_answer",
                "cause": "trunk_contention",
                "status": "open_promoted",
                "epoch": d_clar["next_epoch"],
                "answer_epoch": 1,
                "resumptions_used": 0,
                "max_resumptions": 3,
                "disposition": "retry",
                "carrier": "requester",
                "simulated": True,
                "is_production": False,
                "option_in_allowed": True,
            }
        )
        self.assertTrue(d_retry["accepted"])
        self.assertTrue(d_retry["settled"])
        self.assertTrue(d_retry["forward_to_floor"])

        # 5) Second answer after settled rejected (first-settling-wins)
        d_dup = decide_wait_governance(
            {
                "event": "submit_answer",
                "cause": "trunk_contention",
                "status": "settled",
                "epoch": 1,
                "answer_epoch": 1,
                "disposition": "cancel",
                "carrier": "person",
            }
        )
        self.assertFalse(d_dup["accepted"])
        self.assertEqual(d_dup["error_code"], "already_settled")

        # 6) cancel succeeds even with outdated candidate_sha
        d_can = decide_wait_governance(
            {
                "event": "submit_answer",
                "cause": "trunk_contention",
                "status": "open_promoted",
                "epoch": 1,
                "answer_epoch": 1,
                "disposition": "cancel",
                "carrier": "requester",
                "candidate_matches": False,
                "option_in_allowed": True,
            }
        )
        self.assertTrue(d_can["accepted"])
        self.assertTrue(d_can["settled"])
        self.assertEqual(d_can["next_status"], "cancelled")

        # 7) hold + accept refused in production without real person approval
        d_hold_prod = decide_wait_governance(
            {
                "event": "submit_answer",
                "cause": "hold",
                "status": "open_promoted",
                "epoch": 1,
                "answer_epoch": 1,
                "disposition": "accept",
                "carrier": "person",
                "candidate_matches": True,
                "target_branch_matches": True,
                "is_production": True,
                "real_person_approval": False,
                "simulated": False,
                "option_in_allowed": True,
            }
        )
        self.assertFalse(d_hold_prod["accepted"])
        self.assertEqual(d_hold_prod["error_code"], "protected_path_refused")

    def test_non_terminal_wait_notice_and_person_rejected_display(self) -> None:
        ev = build_wait_event(
            work_id="wrk_0123456789abcdef01234567",
            cause="trunk_contention",
            occurrence=1,
            epoch=1,
            status="open_auto",
            wake_at=1798383600,
            candidate_expires_at=1798980000,
            candidate_sha="a" * 40,
            target_branch="refs/heads/main",
            resumptions_used=0,
            max_resumptions=3,
            wake_reason="auto_retry",
            evidence={"error_code": "trunk_contention", "rounds_used": 1, "artifact_ref": ""},
        )
        notice = format_wait_notice(ev, "requester", worker="w-trunk")
        self.assertIn("waiting: trunk_contention, on requester, until 1798383600", notice)
        self.assertNotIn("finished", notice)
        self.assertNotIn("failed", notice)

        # reject receipt displays "declined by person" (NEVER "failed")
        wid = "wrk_0123456789abcdef01234567"
        rcpt = {
            "schema": "workspec.result.v1",
            "work_id": wid,
            "result_id": compute_result_id(wid, 1, "cancelled", "a" * 64),
            "terminal_state": "cancelled",
            "error_code": "person_rejected",
            "proof": {"requirement": "none", "satisfied": False, "evidence_sha256": "a" * 64, "landed_sha": ""},
            "summary": "Person declined the waiting operation",
            "artifacts": [],
        }
        wake = format_exec_result_wake(rcpt, {"worker": "w-rej"})
        self.assertIn("declined by person", wake)
        self.assertNotIn("(failed,", wake)

        # build_wait_answer round-trip for dated_not_now and edit closed payloads
        a_defer = build_wait_answer(
            work_id=wid,
            wait_id=ev["wait_id"],
            epoch=1,
            answer_id="ans_defer01",
            disposition="dated_not_now",
            carrier="requester",
            simulated=False,
            expected_candidate_sha="a" * 40,
            expected_target_branch="refs/heads/main",
            payload={"wake_at": 1798470000},
        )
        self.assertEqual(a_defer["payload"], {"wake_at": 1798470000})

    def test_real_receiver_tick_reads_wait_blob_dedups_across_restart_and_queues_answer(self) -> None:
        """End-to-end through REAL `ExecSupervisorRunner.tick()` + REAL `ExecQueueBlobTransport`
        against a real HTTP mock of Azure Queue + Blob (no direct calls to wait helpers):
        1) `open_auto` sends 1 notice, stores 0 open questions, 0 duplicates across tick + restart.
        2) `open_promoted` sends 1 notice, stores durable open question surviving restart with 0 duplicates.
        3) `clarify` keeps epoch unchanged and sends 0 queue messages; `retry` sends `workspec.wait_answer.v1`
           through the ordinary Azure Storage Queue (`POST /messages`); duplicate/late answer rejected.
        4) `receipts/<sup_id>/` cursor is completely unaffected (older receivers never stall).
        """
        import base64
        import http.server
        import tempfile
        import threading
        import unittest.mock
        import urllib.parse
        import xml.etree.ElementTree as ET
        from tests.switchboard.support.core import sb
        cloud_floor = sb.load_module("cloud_worker").bind(vars(sb)).cloud_floor
        from fleetkit.exec_client.queue_transport import ExecQueueBlobTransport

        blobs: dict[str, bytes] = {}
        queue_messages: list[dict] = []

        class _FakeAzHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                qs = urllib.parse.parse_qs(parsed.query)
                if parsed.path.startswith("/blob") and qs.get("comp") == ["list"]:
                    prefix = (qs.get("prefix") or [""])[0]
                    names = sorted(k for k in blobs if k.startswith(prefix))
                    items = "".join(f"<Blob><Name>{n}</Name></Blob>" for n in names)
                    xml = f'<?xml version="1.0" encoding="utf-8"?><EnumerationResults><Blobs>{items}</Blobs></EnumerationResults>'.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/xml")
                    self.end_headers()
                    self.wfile.write(xml)
                    return
                if parsed.path.startswith("/blob/"):
                    key = parsed.path[len("/blob/"):]
                    if key in blobs:
                        self.send_response(200)
                        self.send_header("Content-Type", "application/json")
                        self.end_headers()
                        self.wfile.write(blobs[key])
                    else:
                        self.send_response(404)
                        self.end_headers()
                    return
                self.send_response(404)
                self.end_headers()

            def do_POST(self):
                parsed = urllib.parse.urlparse(self.path)
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length)
                if parsed.path == "/queue/messages":
                    root = ET.fromstring(body)
                    txt = root.findtext("MessageText") or ""
                    decoded = json.loads(base64.b64decode(txt).decode("utf-8"))
                    queue_messages.append(decoded)
                    self.send_response(201)
                    self.end_headers()
                    return
                self.send_response(404)
                self.end_headers()

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _FakeAzHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                state_dir = Path(tmp)
                (state_dir / "cloud").mkdir(parents=True, exist_ok=True)
                wid = "wrk_0123456789abcdef01234567"
                sup_id = "sup-wait-test"
                # Register matching cloud worker record so requester target resolves to `widget-lead`
                (state_dir / "cloud" / "w-trunk.json").write_text(
                    json.dumps({
                        "worker": "w-trunk",
                        "work_id": wid,
                        "reports_to": "widget-lead",
                        "issue": 42,
                        "repo": "acme-org/widget-service",
                        "exec_transport": "http",
                        "owner": "owner-a",
                        "supervisor_id": sup_id,
                    }),
                    encoding="utf-8",
                )

                sent_notices: list[tuple[str, str, str | None]] = []

                class _FakeEngine:
                    actor = "daemon"

                    def send(self, sender, recipient, text, issue=None, repo=None, dedup_key=None, **_kw):
                        sent_notices.append((recipient, text, dedup_key))
                        return {"sent": True, "action": "wake"}

                eng = _FakeEngine()
                env = {
                    "CW_FLOOR_EXEC_QUEUE": "1",
                    "CW_FLOOR_EXEC_QUEUE_URL": f"http://127.0.0.1:{port}/queue",
                    "CW_FLOOR_EXEC_BLOB_URL": f"http://127.0.0.1:{port}/blob",
                    "CW_FLOOR_EXEC_QUEUE_SAS": "sv=2022-11-02&sig=fake",
                    "CW_FLOOR_EXEC_BLOB_SAS": "sv=2022-11-02&sig=fake",
                    "CW_FLOOR_EXEC_SUPERVISOR_ID": sup_id,
                    "CW_FLOOR_EXEC_OWNER": "owner-a",
                }
                if "FLEET_EXEC_KERNEL_BIN" in __import__("os").environ:
                    env["FLEET_EXEC_KERNEL_BIN"] = __import__("os").environ["FLEET_EXEC_KERNEL_BIN"]

                # Step 1: Floor writes `open_auto` wait event to `waits/<sup_id>/<wait_id>.json`
                ev_auto = build_wait_event(
                    work_id=wid,
                    cause="trunk_contention",
                    occurrence=1,
                    epoch=1,
                    status="open_auto",
                    wake_at=1798383600,
                    candidate_expires_at=1798980000,
                    candidate_sha="a" * 40,
                    target_branch="refs/heads/main",
                    resumptions_used=0,
                    max_resumptions=3,
                    wake_reason="auto_retry",
                    evidence={"error_code": "trunk_contention", "rounds_used": 1, "artifact_ref": ""},
                )
                wait_blob_key = f"waits/{sup_id}/{ev_auto['wait_id']}.json"
                blobs[wait_blob_key] = json.dumps(ev_auto).encode("utf-8")

                # Older receiver listing only `receipts/` sees nothing and never stalls
                tr = ExecQueueBlobTransport(
                    queue_url=env["CW_FLOOR_EXEC_QUEUE_URL"],
                    blob_url=env["CW_FLOOR_EXEC_BLOB_URL"],
                    queue_sas_provider=lambda: env["CW_FLOOR_EXEC_QUEUE_SAS"],
                    blob_sas_provider=lambda: env["CW_FLOOR_EXEC_BLOB_SAS"],
                )
                self.assertEqual(tr.fetch_pending_receipts(supervisor_id=sup_id), [])

                # Real receiver tick #1 (`open_auto`) -> 1 notice, 0 open questions
                with unittest.mock.patch(
                    "fleetkit.exec_client.queue_transport.default_azure_storage_token_provider",
                    return_value=lambda: "fake-az-token",
                ), unittest.mock.patch(
                    "fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider",
                    return_value=lambda: "fake-az-token",
                ):
                    runner1 = cloud_floor.ExecSupervisorRunner(str(state_dir), env=env)
                    s1 = runner1.tick(engine=eng)
                    self.assertEqual(s1.get("waits_processed"), 1)
                    self.assertEqual(len(sent_notices), 1)
                    self.assertEqual(sent_notices[0][0], "widget-lead")
                    self.assertIn("waiting: trunk_contention, on widget-lead, until 1798383600", sent_notices[0][1])
                    self.assertEqual(runner1._wait_store().open_questions(), [])

                    # Tick #2 + simulated restart (fresh runner2) -> 0 duplicate notices
                    s2 = runner1.tick(engine=eng)
                    self.assertEqual(s2.get("waits_processed"), 0)
                    runner1.close()
                    runner2 = cloud_floor.ExecSupervisorRunner(str(state_dir), env=env)
                    s3 = runner2.tick(engine=eng)
                    self.assertEqual(s3.get("waits_processed"), 0)
                    self.assertEqual(len(sent_notices), 1)

                    # Step 2: Floor promotes wait to `open_promoted` (same wait_id, new dedup_key)
                    ev_prom = build_wait_event(
                        work_id=wid,
                        cause="trunk_contention",
                        occurrence=1,
                        epoch=1,
                        status="open_promoted",
                        wake_at=1798387200,
                        candidate_expires_at=1798980000,
                        candidate_sha="a" * 40,
                        target_branch="refs/heads/main",
                        resumptions_used=1,
                        max_resumptions=3,
                        wake_reason="promoted",
                        evidence={"error_code": "trunk_contention_exhausted", "rounds_used": 2, "artifact_ref": ""},
                    )
                    blobs[wait_blob_key] = json.dumps(ev_prom).encode("utf-8")

                    s4 = runner2.tick(engine=eng)
                    self.assertEqual(s4.get("waits_processed"), 1)
                    self.assertEqual(len(sent_notices), 2)
                    self.assertIn("question:", sent_notices[1][1])
                    self.assertEqual(len(runner2._wait_store().open_questions()), 1)

                    # Simulated restart (fresh runner3): question survives durably AND 0 duplicate notices on tick!
                    runner2.close()
                    runner3 = cloud_floor.ExecSupervisorRunner(str(state_dir), env=env)
                    try:
                        s5 = runner3.tick(engine=eng)
                        self.assertEqual(s5.get("waits_processed"), 0)
                        self.assertEqual(len(sent_notices), 2)
                        self.assertEqual(len(runner3._wait_store().open_questions()), 1)

                        # Step 3: `clarify` leaves question open, unchanged epoch=1, 0 queue messages sent
                        r_clar = runner3.answer_wait(
                            ev_prom["wait_id"],
                            disposition="clarify",
                            carrier="requester",
                            answer_id="ans_clar1",
                            exec_transport=tr,
                        )
                        self.assertTrue(r_clar["accepted"])
                        self.assertFalse(r_clar["settled"])
                        self.assertFalse(r_clar["queued"])
                        self.assertEqual(r_clar["next_epoch"], 1)
                        self.assertEqual(len(queue_messages), 0)

                        # Step 4: `retry` settles wait and enqueues `workspec.wait_answer.v1` on the ordinary Azure Queue!
                        r_ret = runner3.answer_wait(
                            ev_prom["wait_id"],
                            disposition="retry",
                            carrier="requester",
                            answer_id="ans_retry1",
                            simulated=True,
                            is_production=False,
                            exec_transport=tr,
                        )
                        self.assertTrue(r_ret["accepted"])
                        self.assertTrue(r_ret["settled"])
                        self.assertTrue(r_ret["queued"])
                        self.assertEqual(len(queue_messages), 1)
                        queued_msg = validate_wait_answer(queue_messages[0])
                        self.assertEqual(queued_msg["disposition"], "retry")
                        self.assertEqual(queued_msg["wait_id"], ev_prom["wait_id"])
                        self.assertEqual(queued_msg["epoch"], 1)
                        self.assertEqual(runner3._wait_store().open_questions(), [])

                        # Step 5: Duplicate/late answer after settlement is rejected and enqueues 0 more messages
                        r_late = runner3.answer_wait(
                            ev_prom["wait_id"],
                            disposition="cancel",
                            carrier="person",
                            answer_id="ans_late1",
                            exec_transport=tr,
                        )
                        self.assertFalse(r_late["accepted"])
                        self.assertEqual(r_late["error_code"], "already_settled")
                        self.assertEqual(len(queue_messages), 1)
                    finally:
                        runner3.close()
        finally:
            srv.shutdown()
            srv.server_close()

    def test_cos_review_seven_fixes_owner_inbox_store_first_close_defer_options_cli_pagination(self) -> None:
        """Proves all 7 CoS review items on PR #2651:
        1) owner/principal_inbox -> durable inbox file (0 sends to cos even when cos is known & owner unknown).
        2) Question stored FIRST before send; failed send keeps question open and retries notice on next tick.
        3) Final receipt closes all waits for work_id (0 re-opens, answer_wait -> wait_closed).
        4) dated_not_now holds re-prompting until wake_at.
        5) trunk_contention + deadline_reached omits retry (and omits accept/edit in this slice).
        6) tools.wait_answer CLI works and derives is_production from env (never defaults False).
        7) Multi-page list_wait_ids (NextMarker) reads all pages; invalid wait blob reported once.
        """
        import base64
        import http.server
        import io
        import tempfile
        import threading
        import time
        import unittest.mock
        import urllib.parse
        import xml.etree.ElementTree as ET
        from contextlib import redirect_stdout
        from tests.switchboard.support.core import sb
        cloud_floor = sb.load_module("cloud_worker").bind(vars(sb)).cloud_floor
        from fleetkit.exec_client.queue_transport import ExecQueueBlobTransport

        blobs: dict[str, bytes] = {}
        queue_messages: list[dict] = []

        class _PagedAzHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                qs = urllib.parse.parse_qs(parsed.query)
                if parsed.path.startswith("/blob") and qs.get("comp") == ["list"]:
                    prefix = (qs.get("prefix") or [""])[0]
                    marker = (qs.get("marker") or [""])[0]
                    names = sorted(k for k in blobs if k.startswith(prefix))
                    start = int(marker) if marker.isdigit() else 0
                    page = names[start:start + 1]
                    nxt = str(start + 1) if (start + 1) < len(names) else ""
                    items = "".join(f"<Blob><Name>{n}</Name></Blob>" for n in page)
                    m_xml = f"<NextMarker>{nxt}</NextMarker>" if nxt else ""
                    xml = f'<?xml version="1.0" encoding="utf-8"?><EnumerationResults><Blobs>{items}</Blobs>{m_xml}</EnumerationResults>'.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/xml")
                    self.end_headers()
                    self.wfile.write(xml)
                    return
                if parsed.path.startswith("/blob/"):
                    key = parsed.path[len("/blob/"):]
                    if key in blobs:
                        self.send_response(200)
                        self.send_header("Content-Type", "application/json")
                        self.end_headers()
                        self.wfile.write(blobs[key])
                        return
                self.send_response(404)
                self.end_headers()

            def do_POST(self):
                parsed = urllib.parse.urlparse(self.path)
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length)
                if parsed.path == "/queue/messages":
                    root = ET.fromstring(body)
                    txt = root.findtext("MessageText") or ""
                    queue_messages.append(json.loads(base64.b64decode(txt).decode("utf-8")))
                    self.send_response(201)
                    self.end_headers()
                    return
                self.send_response(404)
                self.end_headers()

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _PagedAzHandler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                state_dir = Path(tmp)
                (state_dir / "cloud").mkdir(parents=True, exist_ok=True)
                staging_inbox = state_dir / "staging-test-inbox.json"
                sup_id = "sup-review-test"
                wid_owner = "wrk_111111111111111111111111"
                wid_req = "wrk_222222222222222222222222"
                (state_dir / "cloud" / "w-req.json").write_text(
                    json.dumps({"worker": "w-req", "work_id": wid_req, "reports_to": "widget-lead", "exec_transport": "http", "owner": "owner-a", "supervisor_id": sup_id}),
                    encoding="utf-8",
                )

                env_stg = {
                    "CW_FLOOR_ENVIRONMENT": "staging",
                    "CW_FLOOR_EXEC_QUEUE": "1",
                    "CW_FLOOR_EXEC_QUEUE_URL": f"http://127.0.0.1:{port}/queue",
                    "CW_FLOOR_EXEC_BLOB_URL": f"http://127.0.0.1:{port}/blob",
                    "CW_FLOOR_EXEC_SUPERVISOR_ID": sup_id,
                    "CW_FLOOR_EXEC_OWNER": "owner-a",
                    "CW_FLOOR_WAIT_INBOX_FILE": str(staging_inbox),
                }
                if "FLEET_EXEC_KERNEL_BIN" in __import__("os").environ:
                    env_stg["FLEET_EXEC_KERNEL_BIN"] = __import__("os").environ["FLEET_EXEC_KERNEL_BIN"]

                ev_owner = build_wait_event(
                    work_id=wid_owner,
                    cause="trunk_contention",
                    occurrence=1,
                    epoch=1,
                    status="open_promoted",
                    wake_at=int(time.time()) + 300,
                    candidate_expires_at=int(time.time()) + 86400,
                    candidate_sha="a" * 40,
                    target_branch="refs/heads/main",
                    resumptions_used=3,
                    max_resumptions=3,
                    wake_reason="deadline",
                    evidence={"error_code": "deadline_reached", "rounds_used": 3, "artifact_ref": ""},
                )
                blobs[f"waits/{sup_id}/{ev_owner['wait_id']}.json"] = json.dumps(ev_owner).encode("utf-8")

                ev_req = build_wait_event(
                    work_id=wid_req,
                    cause="trunk_contention",
                    occurrence=1,
                    epoch=1,
                    status="open_promoted",
                    wake_at=int(time.time()) + 300,
                    candidate_expires_at=int(time.time()) + 86400,
                    candidate_sha="b" * 40,
                    target_branch="refs/heads/main",
                    resumptions_used=1,
                    max_resumptions=3,
                    wake_reason="promoted",
                    evidence={"error_code": "trunk_contention_exhausted", "rounds_used": 2, "artifact_ref": ""},
                )
                blobs[f"waits/{sup_id}/{ev_req['wait_id']}.json"] = json.dumps(ev_req).encode("utf-8")
                blobs[f"waits/{sup_id}/wait_ffffffffffffffff.json"] = b'{"schema":"workspec.wait.v1","extra":1}'

                sent_log: list[tuple[str, str]] = []
                fail_first = {"flag": True}

                class _Engine:
                    actor = "daemon"

                    def send(self, sender, recipient, text, **_kw):
                        if recipient in ("cos", "chief-of-staff"):
                            sent_log.append((recipient, text))
                            return {"sent": True, "action": "wake"}
                        if recipient == "widget-lead" and fail_first["flag"]:
                            fail_first["flag"] = False
                            return {"sent": False, "action": "retry"}
                        sent_log.append((recipient, text))
                        return {"sent": True, "action": "wake"}

                eng = _Engine()
                tr = ExecQueueBlobTransport(
                    queue_url=env_stg["CW_FLOOR_EXEC_QUEUE_URL"],
                    blob_url=env_stg["CW_FLOOR_EXEC_BLOB_URL"],
                    azure_token_provider=lambda: "fake-az-token",
                )

                self.assertEqual(len(tr.list_wait_ids(sup_id)), 3)

                with unittest.mock.patch(
                    "fleetkit.exec_client.queue_transport.default_azure_storage_token_provider",
                    return_value=lambda: "fake-az-token",
                ), unittest.mock.patch(
                    "fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider",
                    return_value=lambda: "fake-az-token",
                ):
                    runner = cloud_floor.ExecSupervisorRunner(str(state_dir), env=env_stg)
                    try:
                        runner.tick(engine=eng)
                        self.assertEqual([r for r, _ in sent_log if r in ("cos", "chief-of-staff")], [])
                        inbox_items = runner._wait_store().principal_inbox_items()
                        self.assertEqual(len(inbox_items), 1)
                        self.assertEqual(inbox_items[0]["wait_id"], ev_owner["wait_id"])
                        self.assertNotIn("retry", inbox_items[0]["options"])
                        self.assertNotIn("accept", inbox_items[0]["options"])
                        self.assertNotIn("edit", inbox_items[0]["options"])
                        self.assertIsNotNone(runner._wait_store().get_wait(ev_req["wait_id"])["open_question"])
                        self.assertEqual(len(sent_log), 0)
                        self.assertEqual(len(runner._wait_store().reported_errors()), 1)

                        runner.tick(engine=eng)
                        self.assertEqual(len(sent_log), 1)
                        self.assertEqual(sent_log[0][0], "widget-lead")
                        self.assertEqual(len(runner._wait_store().reported_errors()), 1)

                        defer_until = int(time.time()) + 3600
                        r_def = runner.answer_wait(
                            ev_req["wait_id"],
                            disposition="dated_not_now",
                            carrier="requester",
                            answer_id="ans_def1",
                            payload={"wake_at": defer_until},
                            exec_transport=tr,
                        )
                        self.assertTrue(r_def["accepted"])
                        self.assertFalse(r_def["settled"])
                        ev_req_e2 = build_wait_event(
                            work_id=wid_req,
                            cause="trunk_contention",
                            occurrence=1,
                            epoch=2,
                            status="open_promoted",
                            wake_at=defer_until,
                            candidate_expires_at=defer_until + 86400,
                            candidate_sha="b" * 40,
                            target_branch="refs/heads/main",
                            resumptions_used=1,
                            max_resumptions=3,
                            wake_reason="deferred",
                            evidence={"error_code": "trunk_contention", "rounds_used": 2, "artifact_ref": ""},
                        )
                        blobs[f"waits/{sup_id}/{ev_req['wait_id']}.json"] = json.dumps(ev_req_e2).encode("utf-8")
                        # Before wake_at: held (0 new notices, no re-opened question yet)
                        runner.tick(engine=eng)
                        self.assertEqual(len(sent_log), 1)
                        # After wake_at: question comes back and notifies once!
                        with unittest.mock.patch("time.time", return_value=float(defer_until + 5)):
                            runner.tick(engine=eng)
                        self.assertEqual(len(sent_log), 2)
                        self.assertEqual(sent_log[1][0], "widget-lead")
                        self.assertIsNotNone(runner._wait_store().get_wait(ev_req["wait_id"])["open_question"])

                        env_prod = dict(env_stg, CW_FLOOR_ENVIRONMENT="production")
                        buf_prod = io.StringIO()
                        with redirect_stdout(buf_prod):
                            rc_prod = cloud_floor.cmd_wait_answer(
                                [
                                    "--state-dir", str(state_dir),
                                    "--wait-id", ev_owner["wait_id"],
                                    "--disposition", "cancel",
                                    "--carrier", "person",
                                    "--simulated",
                                ],
                                exec_transport=tr,
                                env=env_prod,
                            )
                        self.assertEqual(rc_prod, 1)
                        self.assertEqual(json.loads(buf_prod.getvalue())["error_code"], "simulated_not_allowed_in_production")

                        buf_stg = io.StringIO()
                        with redirect_stdout(buf_stg):
                            rc_stg = cloud_floor.cmd_wait_answer(
                                [
                                    "--state-dir", str(state_dir),
                                    "--wait-id", ev_owner["wait_id"],
                                    "--disposition", "cancel",
                                    "--carrier", "person",
                                    "--simulated",
                                ],
                                exec_transport=tr,
                                env=env_stg,
                            )
                        self.assertEqual(rc_stg, 0)
                        self.assertTrue(json.loads(buf_stg.getvalue())["queued"])
                        self.assertEqual(runner._wait_store().principal_inbox_items(), [])

                        # Item 3: Real terminal receipt for wid_req arrives via Blob -> real runner.tick() closes wait & inbox (NO direct close_waits_for_work call!)
                        from fleetkit.exec_client.codec import blob_receipt_path
                        term_rcpt = {
                            "schema": "workspec.result.v1",
                            "seq": 1,
                            "work_id": wid_req,
                            "result_id": compute_result_id(wid_req, 1, "done", "c" * 64),
                            "operation_id": "op_term_req1",
                            "idempotency_key": "idem_term_req1",
                            "owner": "owner-a",
                            "supervisor_id": sup_id,
                            "supervisor_generation": 1,
                            "origin": "direct",
                            "parent_work_id": "",
                            "client_label": "w-req",
                            "consumed": True,
                            "summary": "Landed cleanly on main",
                            "error_code": "",
                            "terminal_state": "done",
                            "resolved_rev": "c" * 40,
                            "proof": {
                                "requirement": "landed_commit",
                                "satisfied": True,
                                "evidence_sha256": "c" * 64,
                                "landed_sha": "c" * 40,
                            },
                            "artifacts": [],
                        }
                        blobs[blob_receipt_path(sup_id, 1)] = json.dumps(term_rcpt).encode("utf-8")
                        tick_term = runner.tick(engine=eng)
                        self.assertEqual(tick_term.get("delivered"), 1)
                        self.assertEqual(runner._wait_store().get_wait(ev_req["wait_id"])["status"], "closed")
                        self.assertEqual(runner._wait_store().open_questions(), [])
                        self.assertEqual(runner._wait_store().principal_inbox_items(), [])
                        r_closed = runner.answer_wait(
                            ev_req["wait_id"],
                            disposition="cancel",
                            carrier="person",
                            answer_id="ans_after_close",
                            exec_transport=tr,
                        )
                        self.assertFalse(r_closed["accepted"])
                        self.assertEqual(r_closed["error_code"], "wait_closed")
                        self.assertFalse(r_closed["queued"])
                    finally:
                        runner.close()
        finally:
            srv.shutdown()
            srv.server_close()

    def test_cloud_floor_cli_subprocess_supports_pane_relay_wait_answer_and_rejects_unknown(self) -> None:
        """Start `bin/cloud_floor.py` as a REAL subprocess with `pane-relay`, `wait-answer`, and an unknown subcommand."""
        import subprocess
        import sys
        script = str(Path(__file__).resolve().parents[2] / "bin" / "cloud_floor.py")

        # 1) pane-relay branch is STILL reached (missing --kit-root value hits pane-relay's own validation, not wait-answer!)
        p_relay = subprocess.run([sys.executable, script, "pane-relay", "--kit-root"], capture_output=True, text=True, timeout=15)
        self.assertNotEqual(p_relay.returncode, 0)
        self.assertIn("--kit-root needs a value", p_relay.stderr + p_relay.stdout)

        # 2) wait-answer branch works as a real subprocess
        p_wait = subprocess.run([sys.executable, script, "wait-answer", "--help"], capture_output=True, text=True, timeout=15)
        self.assertEqual(p_wait.returncode, 0)
        self.assertIn("--wait-id", p_wait.stdout)

        # 3) unknown subcommand fails with usage
        p_unk = subprocess.run([sys.executable, script, "unknown-subcmd"], capture_output=True, text=True, timeout=15)
        self.assertNotEqual(p_unk.returncode, 0)
        self.assertIn("usage: cloud_floor.py", p_unk.stderr + p_unk.stdout)


if __name__ == "__main__":
    unittest.main()
