"""Real-HTTP & real-SupervisorLoop tests for thin Azure Queue + Blob transport (#2589).

Drives the REAL `SupervisorLoop`, REAL `SupervisorReceiptStore`, REAL cross-process lock,
REAL files, and a REAL loopback HTTP Azure Queue/Blob stand-in with stop/restart between steps.
"""
from __future__ import annotations

import base64
import hashlib
import http.server
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
import xml.sax.saxutils as xml_escape
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from fleetkit.exec_client import (
    CodecError,
    ExecHttpClient,
    SubmissionStore,
    SupervisorLockError,
    SupervisorLoop,
    SupervisorReceiptStore,
    TransportError,
    cancel_http_work,
    compute_result_id,
    fetch_and_save_receipt_artifact,
    format_exec_result_wake,
    reconcile_cancel_http_work,
    validate_ack_envelope,
    validate_lookup_response,
    validate_result_receipt,
    validate_supervisor_register_envelope,
    validate_workspec,
)
from fleetkit.exec_client.codec import (
    blob_ack_cursor_path,
    blob_lookup_path_for_key,
    blob_receipt_path,
    blob_receipt_prefix,
    make_queue_ack_envelope,
    make_queue_blob_envelope,
    make_queue_cancel_envelope,
    make_queue_inline_envelope,
    validate_ack_cursor,
    validate_idempotency_key,
    work_artifact_blob_path,
)
from fleetkit.exec_client.queue_transport import (
    ExecQueueBlobTransport,
    default_azure_storage_token_provider,
    exec_queue_enabled,
)

VECTORS_PATH = REPO / "tests" / "fixtures" / "workspec_queue_ops_vectors.json"
FAKE_EXEC_KERNEL = REPO / "tests" / "fixtures" / "fake_generic_exec_kernel.py"
REAL_EXEC_KERNEL = REPO / "fsm" / "generic-exec-kernel" / ".lake" / "build" / "bin" / "fleet-generic-exec-kernel"
_XML_MSG_RE = re.compile(r"<QueueMessage><MessageText>([A-Za-z0-9+/=]+)</MessageText></QueueMessage>")


def _exec_kernel_bin() -> str:
    env_bin = os.environ.get("FLEET_EXEC_KERNEL_BIN")
    if env_bin and os.path.isfile(env_bin) and os.access(env_bin, os.X_OK):
        return env_bin
    if REAL_EXEC_KERNEL.is_file() and os.access(str(REAL_EXEC_KERNEL), os.X_OK):
        return str(REAL_EXEC_KERNEL)
    return str(FAKE_EXEC_KERNEL)


def _make_receipt(
    *,
    seq: int = 1,
    work_id: str = "wrk_q_001",
    idempotency_key: str = "idem_q_001",
    supervisor_id: str = "laptop-owner",
    supervisor_generation: int = 1,
    owner: str = "owner-1",
    summary: str = "Short verified summary from worker.",
    artifacts: list[dict] | None = None,
) -> dict:
    evidence_sha = "a" * 64
    rid = compute_result_id(work_id, seq, "done", evidence_sha)
    return {
        "schema": "workspec.result.v1",
        "result_id": rid,
        "work_id": work_id,
        "operation_id": f"op_{seq}",
        "idempotency_key": idempotency_key,
        "origin": "direct",
        "owner": owner,
        "parent_work_id": "",
        "supervisor_id": supervisor_id,
        "supervisor_generation": supervisor_generation,
        "seq": seq,
        "terminal_state": "done",
        "consumed": True,
        "client_label": "policy-auditor",
        "resolved_rev": "abc1234",
        "proof": {
            "requirement": "turn_evidence",
            "satisfied": True,
            "evidence_sha256": evidence_sha,
            "landed_sha": "",
        },
        "artifacts": list(artifacts or []),
        "error_code": "",
        "summary": summary,
    }


class _MockAzureQueueBlobServer:
    """Real loopback HTTP server speaking Azure Queue XML + Blob PUT/GET + paginated List Blobs XML."""

    def __init__(self):
        self.queue_messages: list[dict] = []
        self.raw_queue_posts: list[tuple[str, bytes, dict]] = []
        self.blob_gets: list[str] = []
        self.blobs: dict[str, bytes] = {}
        self.artifact_blobs: dict[str, bytes] = {}
        self.fail_next_queue_post: int = 0
        self.fail_blob_auth_401: bool = False
        self.fail_receipt_get_401: bool = False
        self.redirect_artifact: bool = False
        self.require_bearer: str = "SYNTH_AZ_BEARER_TOKEN"
        self.auto_apply_queue_acks: bool = False
        self.ack_cursor_by_sup: dict[str, int] = {}

        parent = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                parts = urllib.parse.urlsplit(self.path)
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw = self.rfile.read(length) if length > 0 else b""
                parent.raw_queue_posts.append((self.path, raw, dict(self.headers)))
                if parts.path == "/q-floor/messages":
                    if parent.fail_next_queue_post > 0:
                        parent.fail_next_queue_post -= 1
                        self.send_response(500)
                        self.end_headers()
                        return
                    m = _XML_MSG_RE.fullmatch(raw.decode("utf-8", errors="replace").strip())
                    if not m:
                        self.send_response(400)
                        self.end_headers()
                        return
                    decoded = json.loads(base64.b64decode(m.group(1)).decode("utf-8"))
                    parent.queue_messages.append(decoded)
                    if parent.auto_apply_queue_acks and decoded.get("op") == "ack":
                        sup = str(decoded.get("supervisor_id") or "")
                        seq = int(decoded.get("seq") or 0)
                        gen = int(decoded.get("supervisor_generation") or 1)
                        cur = parent.ack_cursor_by_sup.get(sup, 0)
                        if seq == cur + 1:
                            parent.ack_cursor_by_sup[sup] = seq
                            cursor_doc = {
                                "schema": "workspec.cursor.v1",
                                "supervisor_id": sup,
                                "active_generation": gen,
                                "last_acked_seq": seq,
                                "updated_at": "2026-12-22T00:00:00Z",
                                "updated_epoch_s": 1797897600,
                            }
                            parent.blobs[blob_ack_cursor_path(sup)] = json.dumps(cursor_doc).encode("utf-8")
                    self.send_response(201)
                    self.end_headers()
                    self.wfile.write(b"<QueueMessagesList/>")
                    return
                self.send_response(404)
                self.end_headers()

            def do_PUT(self):
                parts = urllib.parse.urlsplit(self.path)
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw = self.rfile.read(length) if length > 0 else b""
                if parts.path.startswith("/floor-f1-fleet/"):
                    key = parts.path[len("/floor-f1-fleet/"):]
                    parent.blobs[key] = raw
                    self.send_response(201)
                    self.end_headers()
                    return
                self.send_response(404)
                self.end_headers()

            def do_GET(self):
                parts = urllib.parse.urlsplit(self.path)
                qs = urllib.parse.parse_qs(parts.query)
                if parent.fail_blob_auth_401:
                    self.send_response(401)
                    self.end_headers()
                    return
                if parts.path == "/floor-f1-fleet" and qs.get("restype") == ["container"] and qs.get("comp") == ["list"]:
                    prefix = (qs.get("prefix") or [""])[0]
                    maxresults = int((qs.get("maxresults") or ["50"])[0])
                    marker = (qs.get("marker") or [""])[0]
                    matching = sorted(k for k in parent.blobs if k.startswith(prefix))
                    start = int(marker) if marker.isdigit() else 0
                    page = matching[start:start + maxresults]
                    next_marker = str(start + maxresults) if (start + maxresults) < len(matching) else ""
                    items_xml = "".join(f"<Blob><Name>{xml_escape.escape(name)}</Name></Blob>" for name in page)
                    xml = (
                        f'<?xml version="1.0" encoding="utf-8"?>'
                        f'<EnumerationResults><Blobs>{items_xml}</Blobs>'
                        f'<NextMarker>{next_marker}</NextMarker></EnumerationResults>'
                    ).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/xml")
                    self.send_header("Content-Length", str(len(xml)))
                    self.end_headers()
                    self.wfile.write(xml)
                    return
                if parts.path.startswith("/floor-f1-fleet/"):
                    key = parts.path[len("/floor-f1-fleet/"):]
                    parent.blob_gets.append(key)
                    if parent.fail_receipt_get_401 and key.startswith("work/receipts/"):
                        self.send_response(401)
                        self.end_headers()
                        return
                    if key not in parent.blobs:
                        self.send_response(404)
                        self.end_headers()
                        return
                    data = parent.blobs[key]
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if parts.path.startswith("/floor-artifacts/"):
                    key = parts.path[len("/floor-artifacts/"):]
                    if parent.redirect_artifact:
                        self.send_response(302)
                        self.send_header("Location", "https://example.invalid/evil")
                        self.end_headers()
                        return
                    auth = self.headers.get("Authorization") or ""
                    if auth != f"Bearer {parent.require_bearer}":
                        self.send_response(401)
                        self.end_headers()
                        return
                    if key not in parent.artifact_blobs:
                        self.send_response(404)
                        self.end_headers()
                        return
                    data = parent.artifact_blobs[key]
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                self.send_response(404)
                self.end_headers()

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def queue_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/q-floor"

    @property
    def blob_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/floor-f1-fleet"

    @property
    def artifacts_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/floor-artifacts"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


from support.core import Base

class TestThinQueueBlobTransportWithSupervisorLoop(Base):
    def setUp(self):
        self._env_patch = mock.patch.dict(os.environ, {"FLEET_EXEC_KERNEL_BIN": _exec_kernel_bin()})
        self._env_patch.start()
        self.addCleanup(self._env_patch.stop)
        self.storage = _MockAzureQueueBlobServer()
        self.addCleanup(self.storage.close)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.vectors = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))

    def _make_transport(
        self,
        *,
        token_provider=None,
        use_sas: bool = True,
        page_size: int = 50,
        max_list_pages: int = 100,
    ) -> ExecQueueBlobTransport:
        return ExecQueueBlobTransport(
            queue_url=self.storage.queue_url,
            blob_url=self.storage.blob_url,
            artifacts_blob_url=self.storage.artifacts_url,
            queue_sas_provider=(lambda: "sp=raup&sig=synth_q") if use_sas else None,
            blob_sas_provider=(lambda: "sp=rwl&sr=c&sig=synth_b") if use_sas else None,
            azure_token_provider=token_provider or (lambda: "SYNTH_AZ_BEARER_TOKEN"),
            page_size=page_size,
            max_list_pages=max_list_pages,
            max_retries=1,
            backoff_base_s=0.0,
            backoff_cap_s=0.0,
        )

    def test_shared_vectors_exact_values_and_no_dot_only_ids_anywhere(self):
        spec = self.vectors["queue_inline_admit"]["envelope"]["spec"]
        self.assertEqual(make_queue_inline_envelope(spec), self.vectors["queue_inline_admit"]["envelope"])

        env_blob, raw_blob = make_queue_blob_envelope(spec, self.vectors["queue_blob_admit"]["blob_path"])
        self.assertEqual(sorted(env_blob.keys()), self.vectors["queue_blob_admit"]["envelope_keys"])
        self.assertEqual(env_blob["spec_blob_sha256"], hashlib.sha256(raw_blob).hexdigest())

        qc = self.vectors["queue_cancel"]
        self.assertEqual(make_queue_cancel_envelope(qc["work_id"], qc["operation_id"]), qc["envelope"])

        qa = self.vectors["queue_ack"]
        self.assertEqual(make_queue_ack_envelope(qa["ack"]), qa["envelope"])

        bl = self.vectors["blob_lookup"]
        self.assertEqual(blob_lookup_path_for_key(bl["idempotency_key"]), bl["expected_path"])
        self.assertEqual(validate_lookup_response(bl["admitted_snapshot"])["lookup_seq"], 1)
        self.assertEqual(validate_lookup_response(bl["cancelled_snapshot"])["state"], "cancelled")
        rej = validate_lookup_response(bl["rejected_snapshot"])
        self.assertEqual(rej["lookup_status"], "rejected")
        self.assertEqual(rej["error_code"], "authority_widening")

        # Exact expected_prefix, expected_path, and cursor expected_path equality!
        br = self.vectors["blob_receipt"]
        self.assertEqual(blob_receipt_prefix(br["supervisor_id"]), br["expected_prefix"])
        self.assertEqual(blob_receipt_path(br["supervisor_id"], br["seq"]), br["expected_path"])

        bc = self.vectors["blob_ack_cursor"]
        self.assertEqual(blob_ack_cursor_path(bc["supervisor_id"]), bc["expected_path"])
        self.assertEqual(validate_ack_cursor(bc["record"]), bc["record"])

        ab = self.vectors["artifact_blob"]
        for case in ab["cases"]:
            self.assertEqual(
                work_artifact_blob_path(ab["work_id"], case["artifact_path"], ab["sha256"]),
                case["expected_blob_path"],
            )

        # Dot-only IDs rejected across ALL codec validators.
        for bad_id in ab["invalid_work_ids"]:
            with self.assertRaises(CodecError):
                validate_idempotency_key(bad_id)
            with self.assertRaises(CodecError):
                work_artifact_blob_path(bad_id, "report.md", ab["sha256"])
        bad_spec = dict(spec, operation_id="..")
        with self.assertRaises(CodecError):
            validate_workspec(bad_spec)
        with self.assertRaises(CodecError):
            validate_supervisor_register_envelope({"schema": "workspec.supervisor_register.v1", "supervisor_id": "sup1", "registration_id": ".."})
        with self.assertRaises(CodecError):
            validate_ack_envelope({**qa["ack"], "work_id": ".."})
        with self.assertRaises(CodecError):
            validate_result_receipt({**_make_receipt(), "work_id": ".."})

    def test_storage_host_pinning_and_port_443_only(self):
        tr_ok = ExecQueueBlobTransport(
            queue_url="https://stexample01.queue.core.windows.net/q-floor",
            blob_url="https://stexample01.blob.core.windows.net/floor-f1-fleet",
            artifacts_blob_url="https://stexample01.blob.core.windows.net/floor-artifacts",
            azure_token_provider=lambda: "SYNTH",
        )
        self.assertIn("stexample01", repr(tr_ok))

        for bad_kwargs in (
            {"queue_url": "https://evil.example.com/q", "blob_url": "https://stexample01.blob.core.windows.net/c"},
            {"queue_url": "https://stexample01.queue.core.windows.net:8443/q", "blob_url": "https://stexample01.blob.core.windows.net/c"},
            {"queue_url": "https://stexample01.queue.core.windows.net/q", "blob_url": "https://stexample01.blob.core.windows.net/c", "artifacts_blob_url": "https://stother99.blob.core.windows.net/a"},
        ):
            with self.assertRaises(TransportError) as cm:
                ExecQueueBlobTransport(**bad_kwargs)
            self.assertEqual(cm.exception.code, "untrusted_storage_host")

    def test_submit_inline_oversize_404_unknown_and_rejected_reconcile(self):
        spec = dict(self.vectors["queue_inline_admit"]["envelope"]["spec"])
        meta = validate_workspec(spec)
        tr = self._make_transport()
        store = SubmissionStore(Path(self.tmp.name) / "sub.json")
        client = ExecHttpClient(transport=tr, store=store)

        first = client.submit(spec, "direct:owner-1:idem_vec_001")
        self.assertTrue(first["http_called"])
        self.assertEqual(store.get("direct:owner-1:idem_vec_001")["state"], "transport_queued")

        # Duplicate submit refuses blind resend.
        dup = client.submit(spec, "direct:owner-1:idem_vec_001")
        self.assertFalse(dup["http_called"])
        self.assertEqual(dup["decision"]["error_code"], "ambiguous_dispatch_no_replay")
        self.assertEqual(len(self.storage.queue_messages), 1)

        # 404 -> pending_or_unknown (never absent).
        rec_404 = client.reconcile("idem_vec_001", "direct:owner-1:idem_vec_001", meta["spec_sha256"])
        self.assertEqual(rec_404["lookup"]["lookup_status"], "pending_or_unknown")
        self.assertEqual(rec_404["decision"]["next_state"], "indeterminate")

        # Refused lookup -> durable rejected!
        spec_rej = dict(spec, idempotency_key="idem_rej_001", operation_id="op_rej_001")
        meta_rej = validate_workspec(spec_rej)
        client.submit(spec_rej, "direct:owner-1:idem_rej_001")
        rej_snap = dict(self.vectors["blob_lookup"]["rejected_snapshot"], idempotency_key="idem_rej_001")
        self.storage.blobs[blob_lookup_path_for_key("idem_rej_001")] = json.dumps(rej_snap).encode("utf-8")
        rec_rej = client.reconcile("idem_rej_001", "direct:owner-1:idem_rej_001", meta_rej["spec_sha256"])
        self.assertEqual(rec_rej["decision"]["next_state"], "rejected")
        self.assertEqual(rec_rej["decision"]["error_code"], "authority_widening")

        # Oversize (> 60 KiB) uploads spec_blob + spec_blob_sha256.
        big_text = "x" * 52000
        big_spec = dict(spec, idempotency_key="idem_big_001", operation_id="op_big_001", brief={
            "text": big_text, "bytes": len(big_text), "sha256": hashlib.sha256(big_text.encode()).hexdigest(),
        })
        client.submit(big_spec, "direct:owner-1:idem_big_001")
        last_msg = self.storage.queue_messages[-1]
        self.assertIn("spec_blob", last_msg)
        self.assertEqual(hashlib.sha256(self.storage.blobs[last_msg["spec_blob"]]).hexdigest(), last_msg["spec_blob_sha256"])

    def test_stable_cancel_key_independent_of_idem_and_stale_lookup_guard(self):
        tr = self._make_transport()
        c1 = cancel_http_work(transport=tr, work_id="wrk_vec_001", idempotency_key="idem_vec_001")
        c2 = cancel_http_work(transport=tr, work_id="wrk_vec_001")  # omitted idempotency_key -> still same key!
        op = c1["http"]["operation_id"]
        self.assertEqual(op, c2["http"]["operation_id"])
        self.assertEqual(c1["decision"]["next_state"], "cancel_unknown")

        stale_snap = dict(self.vectors["blob_lookup"]["admitted_snapshot"])
        self.storage.blobs[blob_lookup_path_for_key("idem_vec_001")] = json.dumps(stale_snap).encode("utf-8")
        r_stale = reconcile_cancel_http_work(transport=tr, idempotency_key="idem_vec_001", cancel_operation_id=op)
        self.assertEqual(r_stale["decision"]["next_state"], "cancel_unknown")

        done_snap = dict(self.vectors["blob_lookup"]["cancelled_snapshot"], last_operation_id=op)
        self.storage.blobs[blob_lookup_path_for_key("idem_vec_001")] = json.dumps(done_snap).encode("utf-8")
        r_done = reconcile_cancel_http_work(transport=tr, idempotency_key="idem_vec_001", cancel_operation_id=op)
        self.assertEqual(r_done["decision"]["next_state"], "cancelled")

    def test_real_supervisor_loop_stop_after_every_step_no_dup_wake_lock_and_archive(self):
        sup_id = "laptop-owner"
        owner = "owner-1"
        store_path = Path(self.tmp.name) / "exec_supervisor_receipts.json"
        arts_dir = Path(self.tmp.name) / "arts"

        ans1 = b"# Full answer 1\n" + b"analysis line\n" * 100
        sha1 = hashlib.sha256(ans1).hexdigest()
        self.storage.artifact_blobs[work_artifact_blob_path("wrk_1", "reports/answer.md", sha1)] = ans1

        r1 = _make_receipt(seq=1, work_id="wrk_1", idempotency_key="idem_1", owner=owner, supervisor_id=sup_id,
                           artifacts=[{"path": "reports/answer.md", "sha256": sha1, "bytes": len(ans1)}])
        r3 = _make_receipt(seq=3, work_id="wrk_3", idempotency_key="idem_3", owner=owner, supervisor_id=sup_id)
        self.storage.blobs[blob_receipt_path(sup_id, 1)] = json.dumps(r1).encode("utf-8")
        self.storage.blobs[blob_receipt_path(sup_id, 2)] = b"{damaged json"
        self.storage.blobs[blob_receipt_path(sup_id, 3)] = json.dumps(r3).encode("utf-8")

        tr = self._make_transport(page_size=2)
        wakes: list[tuple[int, str, str]] = []
        delivered_wake_seqs: set[int] = set()

        def deliver(rcpt: dict) -> str:
            saved = fetch_and_save_receipt_artifact(transport=tr, rcpt=rcpt, dest_dir=arts_dir)
            seq = int(rcpt["seq"])
            if seq not in delivered_wake_seqs:
                wake = format_exec_result_wake(rcpt, artifact_path=saved.get("path", ""), artifact_pending=bool(rcpt.get("artifacts") and not saved.get("fetched")))
                wakes.append((seq, wake, saved.get("path", "")))
                delivered_wake_seqs.add(seq)
            return "accepted"

        # Step 1: Run loop -> delivers seq 1, quarantines damaged seq 2, queues ack for seq 1 (NOT confirmed yet!).
        # Concurrent second loop on same store MUST be refused by SupervisorLockError.
        rstore1 = SupervisorReceiptStore(store_path)
        with SupervisorLoop(transport=tr, store=rstore1, owner=owner, supervisor_id=sup_id, generation_provider=lambda: 1, deliver_fn=deliver) as loop1:
            with self.assertRaises(SupervisorLockError):
                SupervisorLoop(transport=tr, store=SupervisorReceiptStore(store_path), owner=owner, supervisor_id=sup_id, generation_provider=lambda: 1, deliver_fn=deliver)
            t1 = loop1.poll_once()

        self.assertEqual(t1["delivered"], 1)
        self.assertEqual(t1["acked"], [])
        self.assertEqual(t1.get("queued_acks"), [1])
        self.assertEqual(len(wakes), 1)
        self.assertEqual(Path(wakes[0][2]).read_bytes(), ans1)
        self.assertEqual(os.stat(wakes[0][2]).st_mode & 0o777, 0o600)
        self.assertEqual(len(self.storage.queue_messages), 1)
        first_ack_msg = dict(self.storage.queue_messages[0])

        # Step 2 (STOP & RESTART while ack is still unconfirmed / lost):
        # New SupervisorLoop MUST NOT re-deliver wake (len(wakes) stays 1!), and resends IDENTICAL op="ack"!
        rstore2 = SupervisorReceiptStore(store_path)
        with SupervisorLoop(transport=tr, store=rstore2, owner=owner, supervisor_id=sup_id, generation_provider=lambda: 1, deliver_fn=deliver) as loop2:
            t2 = loop2.poll_once()

        self.assertEqual(t2["delivered"], 0)
        self.assertEqual(len(wakes), 1)  # NO duplicate wake!
        self.assertEqual(len(self.storage.queue_messages), 2)
        self.assertEqual(self.storage.queue_messages[1], first_ack_msg)  # IDENTICAL resent ack!

        # Step 3 (Floor confirms ack in work/cursors/<sha256>.json -> STOP & RESTART):
        # New SupervisorLoop archives seq=1 to .archive.jsonl, prunes hot payload, NEVER re-fetches seq=1 blob!
        self.storage.blobs[blob_ack_cursor_path(sup_id)] = json.dumps({
            "schema": "workspec.cursor.v1",
            "supervisor_id": sup_id,
            "active_generation": 1,
            "last_acked_seq": 1,
            "updated_at": "2026-12-22T00:00:00Z",
            "updated_epoch_s": 1797897600,
        }).encode("utf-8")
        self.storage.blob_gets.clear()
        rstore3 = SupervisorReceiptStore(store_path)
        with SupervisorLoop(transport=tr, store=rstore3, owner=owner, supervisor_id=sup_id, generation_provider=lambda: 1, deliver_fn=deliver) as loop3:
            t3 = loop3.poll_once()

        self.assertEqual(t3["acked"], [1])
        self.assertEqual(t3["last_acked_seq"], 1)
        self.assertTrue(rstore3.archive_path.is_file())
        stub = rstore3.get_entry(owner, sup_id, 1)
        self.assertTrue(stub["remote_acked"])
        self.assertNotIn("receipt", stub)
        # Never re-fetched seq=1 blob because listing started AFTER seq=1!
        self.assertNotIn(blob_receipt_path(sup_id, 1), self.storage.blob_gets)
        # Damaged seq=2 reported in errors and stays unacknowledged!
        self.assertTrue(t3["errors"])

    def test_owned_recheck_hold_does_not_strand_later_receipt(self):
        owner = "owner-1"
        sup_id = "laptop-owner"
        rcpt_a = _make_receipt(seq=1, work_id="wrk_hold", idempotency_key="idem_hold", owner=owner, supervisor_id=sup_id)
        rcpt_b = _make_receipt(seq=2, work_id="wrk_later", idempotency_key="idem_later", owner=owner, supervisor_id=sup_id)
        store = SupervisorReceiptStore(Path(self.tmp.name) / "exec_liveness.json")
        store.persist_fetched([rcpt_a], owner, sup_id)
        store.record_local_delivery(owner, sup_id, 1, "accepted")
        store.sync_remote_cursor(owner, sup_id, 1)

        class RecheckTransport:
            def __init__(self):
                self.acks: list[tuple[int, str]] = []

            def read_ack_cursor(self, supervisor_id):
                return {
                    "schema": "workspec.cursor.v1",
                    "supervisor_id": supervisor_id,
                    "active_generation": 1,
                    "last_acked_seq": 0,
                    "updated_at": "2026-12-31T00:00:00Z",
                    "updated_epoch_s": 1798675200,
                }

            def fetch_pending_receipts_with_quarantine(self, **_kwargs):
                return [rcpt_a, rcpt_b], []

            def ack_receipt(self, **kwargs):
                self.acks.append((int(kwargs["seq"]), str(kwargs["result_id"])))
                return {"acked": True, "queued": False, "error_code": ""}

        transport = RecheckTransport()
        held: dict[str, str] = {"seq:1": "artifact_ack_held:blob_not_found"}
        delivery_calls: list[int] = []

        def deliver(rcpt):
            seq = int(rcpt["seq"])
            delivery_calls.append(seq)
            if seq == 1:
                return ""  # the ordinary receiver continues to own the bounded hold
            return "accepted"

        with SupervisorLoop(
            transport=transport,
            store=store,
            owner=owner,
            supervisor_id=sup_id,
            generation_provider=lambda: 1,
            deliver_fn=deliver,
        ) as loop:
            result = loop.poll_once()

        self.assertEqual(result["acked"], [2], result)
        self.assertEqual(result["delivered"], 1)
        self.assertEqual(delivery_calls, [1, 2])
        self.assertEqual(transport.acks, [(2, rcpt_b["result_id"])])
        self.assertEqual(held, {"seq:1": "artifact_ack_held:blob_not_found"})
        self.assertEqual(store.get_entry(owner, sup_id, 1)["local_disposition"], "accepted")
        self.assertEqual(store.get_entry(owner, sup_id, 2)["local_disposition"], "accepted")

    def test_wrong_supervisor_cursor_stale_gen_fresh_restart_truncation_and_auth_abort(self):
        sup_id = "laptop-owner"
        owner = "owner-1"
        tr = self._make_transport()

        # 1) Wrong supervisor_id in cursor -> fail closed (unauthorized_origin), never skips receipts!
        self.storage.blobs[blob_ack_cursor_path(sup_id)] = json.dumps({
            "schema": "workspec.cursor.v1",
            "supervisor_id": "other-supervisor",
            "active_generation": 1,
            "last_acked_seq": 99,
            "updated_at": "2026-12-22T00:00:00Z",
            "updated_epoch_s": 1797897600,
        }).encode("utf-8")
        with SupervisorLoop(transport=tr, store=SupervisorReceiptStore(Path(self.tmp.name) / "s_bad.json"), owner=owner, supervisor_id=sup_id, generation_provider=lambda: 1, deliver_fn=lambda r: "accepted") as lp:
            res_bad = lp.poll_once()
        self.assertIn("unauthorized_origin", res_bad["errors"])
        self.assertEqual(res_bad["last_acked_seq"], 0)

        # 2) Stale generation fencing: remote cursor active_generation=2, stale laptop gen=1 -> refused!
        self.storage.blobs[blob_ack_cursor_path(sup_id)] = json.dumps({
            "schema": "workspec.cursor.v1",
            "supervisor_id": sup_id,
            "active_generation": 2,
            "last_acked_seq": 5,
            "updated_at": "2026-12-22T00:00:00Z",
            "updated_epoch_s": 1797897600,
        }).encode("utf-8")
        with SupervisorLoop(transport=tr, store=SupervisorReceiptStore(Path(self.tmp.name) / "s_stale.json"), owner=owner, supervisor_id=sup_id, generation_provider=lambda: 1, deliver_fn=lambda r: "accepted") as lp:
            res_stale = lp.poll_once()
        self.assertIn("stale_supervisor_generation", res_stale["errors"])

        # 3) Fresh-state laptop restart at seq=5, gen=2 -> syncs cursor and delivers+queues ack for seq=6!
        r6 = _make_receipt(seq=6, work_id="wrk_6", idempotency_key="idem_6", owner=owner, supervisor_id=sup_id, supervisor_generation=2)
        self.storage.blobs[blob_receipt_path(sup_id, 6)] = json.dumps(r6).encode("utf-8")
        w6 = []
        with SupervisorLoop(transport=tr, store=SupervisorReceiptStore(Path(self.tmp.name) / "s_fresh.json"), owner=owner, supervisor_id=sup_id, generation_provider=lambda: 2, deliver_fn=lambda r: (w6.append(r["seq"]), "accepted")[1]) as lp:
            res_fresh = lp.poll_once()
        self.assertEqual(w6, [6])
        self.assertEqual(res_fresh.get("queued_acks"), [6])

        # 4) Sign-in 401 during receipt GET stops pass with ONE message and NEVER quarantines!
        self.storage.fail_receipt_get_401 = True
        tr_bearer = self._make_transport(use_sas=False)
        q_store = SupervisorReceiptStore(Path(self.tmp.name) / "s_auth.json")
        with SupervisorLoop(transport=tr_bearer, store=q_store, owner=owner, supervisor_id=sup_id, generation_provider=lambda: 2, deliver_fn=lambda r: "accepted") as lp:
            res_auth = lp.poll_once()
        self.assertEqual(res_auth["errors"], ["azure_login_expired"])
        self.assertEqual(q_store.quarantined_entries(), [])
        self.storage.fail_receipt_get_401 = False

        # 5) Truncated listing (max_list_pages hit) fails closed with blob_list_truncated!
        for s in range(7, 12):
            self.storage.blobs[blob_receipt_path(sup_id, s)] = json.dumps(_make_receipt(seq=s, work_id=f"wrk_{s}", idempotency_key=f"idem_{s}", owner=owner, supervisor_id=sup_id, supervisor_generation=2)).encode("utf-8")
        tr_cut = self._make_transport(page_size=1, max_list_pages=1)
        with self.assertRaises(TransportError) as cm_cut:
            tr_cut.list_receipt_seqs_after(sup_id, after_seq=5)
        self.assertEqual(cm_cut.exception.code, "blob_list_truncated")

        # 6) Artifact HTTP 302 redirect refused + expired az login never invokes `az login` + off by default.
        self.assertFalse(exec_queue_enabled({}))
        self.assertTrue(exec_queue_enabled({"CW_FLOOR_EXEC_QUEUE": "1"}))
        self.storage.redirect_artifact = True
        saved_redir = fetch_and_save_receipt_artifact(
            transport=tr,
            rcpt=_make_receipt(artifacts=[{"path": "report.md", "sha256": "a" * 64, "bytes": 10}]),
            dest_dir=Path(self.tmp.name) / "arts_redir",
        )
        self.assertFalse(saved_redir["fetched"])
        self.assertEqual(saved_redir["error"], "redirect_forbidden")
        self.storage.redirect_artifact = False

        az_calls = []

        def fake_az(argv, **kwargs):
            az_calls.append(list(argv))
            return subprocess.CompletedProcess(argv, 1, stdout="", stderr="ERROR: AADSTS50173")

        tr_exp = self._make_transport(token_provider=default_azure_storage_token_provider(runner=fake_az))
        saved_exp = fetch_and_save_receipt_artifact(
            transport=tr_exp,
            rcpt=_make_receipt(artifacts=[{"path": "report.md", "sha256": "a" * 64, "bytes": 10}]),
            dest_dir=Path(self.tmp.name) / "arts_exp",
        )
        self.assertFalse(saved_exp["fetched"])
        self.assertEqual(saved_exp["error"], "azure_login_expired")
        self.assertTrue(az_calls)
        for argv in az_calls:
            self.assertNotIn("login", argv)


if __name__ == "__main__":
    unittest.main()
