"""Failing-first real-HTTP tests for pure Queue+Blob laptop generic execution (#2589).

Zero cloud switchboard changes: the laptop talks ONLY to Azure Queue + Blob storage
using the owner's own sign-in.

Covers:
  - Shared wire-format vectors (`workspec_queue_ops_vectors.json`)
  - No dot-only IDs (`.` / `..` / `...` refused; container traversal blocked)
  - Queue inline + oversize blob submit with Lean `SubmissionStore` (no blind resend; 404 -> `pending_or_unknown`)
  - Stable cancel `operation_id` + stale lookup protection (`last_operation_id` / `lookup_seq` older than cancel stays `cancel_unknown`)
  - Refused/rejected 14-key Blob lookup records decoded cleanly
  - Pure Blob receipt loop (`ExecBlobReceiptLoop`): paginated Azure Blob XML `EnumerationResults` listing,
    configured owner/supervisor binding (never self-referential), damaged record quarantined & visible without
    hiding later records or acking past the gap, Queue `op="ack"` (same content on lost ack),
    `work/acks/<sha256(sup_id)>.json` cursor confirmation, and local `SupervisorReceiptStore` archived/pruned after each ack
  - Azure Storage host pinning (`*.queue.core.windows.net` / `*.blob.core.windows.net`, matching account host)
  - Owner Azure AD sign-in safety: never runs `az login`, never stores/logs token, 401/403 -> `azure_login_expired`,
    keeps short summary wake, queues pending artifact and retries cleanly after sign-in refresh
  - Off by default (`CW_FLOOR_EXEC_QUEUE`)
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
    SupervisorReceiptStore,
    TransportError,
    cancel_http_work,
    compute_result_id,
    reconcile_cancel_http_work,
    validate_lookup_response,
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
    ExecBlobReceiptLoop,
    ExecQueueBlobTransport,
    PendingArtifactQueue,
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
        self.blobs: dict[str, bytes] = {}
        self.artifact_blobs: dict[str, bytes] = {}
        self.fail_next_queue_post: int = 0
        self.fail_blob_auth_401: bool = False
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
                        ack = decoded.get("ack") or {}
                        sup = str(ack.get("supervisor_id") or "")
                        seq = int(ack.get("seq") or 0)
                        gen = int(ack.get("supervisor_generation") or 1)
                        cur = parent.ack_cursor_by_sup.get(sup, 0)
                        if seq == cur + 1:
                            parent.ack_cursor_by_sup[sup] = seq
                            cursor_doc = {
                                "schema": "workspec.ack_cursor.v1",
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
                # Azure Blob List Blobs XML pagination on /floor-f1-fleet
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


class TestPureQueueBlobTransport(unittest.TestCase):
    def setUp(self):
        self._env_patch = mock.patch.dict(os.environ, {"FLEET_EXEC_KERNEL_BIN": _exec_kernel_bin()})
        self._env_patch.start()
        self.addCleanup(self._env_patch.stop)
        self.storage = _MockAzureQueueBlobServer()
        self.addCleanup(self.storage.close)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.vectors = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))

    def _make_transport(self, *, token_provider=None, use_sas: bool = True) -> ExecQueueBlobTransport:
        return ExecQueueBlobTransport(
            queue_url=self.storage.queue_url,
            blob_url=self.storage.blob_url,
            artifacts_blob_url=self.storage.artifacts_url,
            queue_sas_provider=(lambda: "sp=raup&sig=synth_q") if use_sas else None,
            blob_sas_provider=(lambda: "sp=rwl&sr=c&sig=synth_b") if use_sas else None,
            azure_token_provider=token_provider or (lambda: "SYNTH_AZ_BEARER_TOKEN"),
            max_retries=1,
            backoff_base_s=0.0,
            backoff_cap_s=0.0,
        )

    def test_shared_vectors_and_no_dot_only_ids(self):
        spec = self.vectors["queue_inline_admit"]["envelope"]["spec"]
        self.assertEqual(make_queue_inline_envelope(spec), self.vectors["queue_inline_admit"]["envelope"])

        env_blob, raw_blob = make_queue_blob_envelope(spec, self.vectors["queue_blob_admit"]["blob_path"])
        self.assertEqual(sorted(env_blob.keys()), self.vectors["queue_blob_admit"]["envelope_keys"])
        self.assertEqual(env_blob["spec_blob_sha256"], hashlib.sha256(raw_blob).hexdigest())

        qc = self.vectors["queue_cancel"]
        self.assertEqual(make_queue_cancel_envelope(qc["work_id"], qc["operation_id"]), qc["envelope"])

        qa = self.vectors["queue_ack"]["envelope"]
        self.assertEqual(make_queue_ack_envelope(qa["ack"]), qa)

        bl = self.vectors["blob_lookup"]
        self.assertEqual(blob_lookup_path_for_key(bl["idempotency_key"]), bl["expected_path"])
        self.assertEqual(validate_lookup_response(bl["admitted_snapshot"])["lookup_seq"], 1)
        self.assertEqual(validate_lookup_response(bl["cancelled_snapshot"])["state"], "cancelled")
        rej = validate_lookup_response(bl["rejected_snapshot"])
        self.assertEqual(rej["lookup_status"], "rejected")
        self.assertEqual(rej["error_code"], "authority_widened")

        br = self.vectors["blob_receipt"]
        self.assertTrue(blob_receipt_path(br["supervisor_id"], br["seq"]).endswith(br["expected_path_suffix"]))
        self.assertTrue(blob_receipt_path(br["supervisor_id"], br["seq"]).startswith(blob_receipt_prefix(br["supervisor_id"])))

        bc = self.vectors["blob_ack_cursor"]
        self.assertEqual(validate_ack_cursor(bc["record"])["last_acked_seq"], 1)

        ab = self.vectors["artifact_blob"]
        for case in ab["cases"]:
            self.assertEqual(
                work_artifact_blob_path(ab["work_id"], case["artifact_path"], ab["sha256"]),
                case["expected_blob_path"],
            )
        for bad_wid in ab["invalid_work_ids"]:
            with self.assertRaises(CodecError, msg=f"expected CodecError for work_id={bad_wid!r}"):
                validate_idempotency_key(bad_wid)
            with self.assertRaises(CodecError, msg=f"expected CodecError for work_id={bad_wid!r}"):
                work_artifact_blob_path(bad_wid, "report.md", ab["sha256"])
        for bad_path in ab["invalid_paths"]:
            with self.assertRaises(CodecError, msg=f"expected CodecError for path={bad_path!r}"):
                work_artifact_blob_path(ab["work_id"], bad_path, ab["sha256"])

    def test_storage_host_pinning_refuses_non_azure_hosts(self):
        # Valid Azure Storage hosts accepted.
        tr_ok = ExecQueueBlobTransport(
            queue_url="https://stexample01.queue.core.windows.net/q-floor",
            blob_url="https://stexample01.blob.core.windows.net/floor-f1-fleet",
            artifacts_blob_url="https://stexample01.blob.core.windows.net/floor-artifacts",
            azure_token_provider=lambda: "SYNTH",
        )
        self.assertIn("stexample01", repr(tr_ok))

        # Arbitrary non-Azure HTTPS host refused.
        with self.assertRaises(TransportError) as cm1:
            ExecQueueBlobTransport(
                queue_url="https://evil.example.com/q-floor",
                blob_url="https://stexample01.blob.core.windows.net/floor-f1-fleet",
            )
        self.assertEqual(cm1.exception.code, "untrusted_storage_host")

        # Mismatched storage account between blob_url and artifacts_blob_url refused.
        with self.assertRaises(TransportError) as cm2:
            ExecQueueBlobTransport(
                queue_url="https://stexample01.queue.core.windows.net/q-floor",
                blob_url="https://stexample01.blob.core.windows.net/floor-f1-fleet",
                artifacts_blob_url="https://stother99.blob.core.windows.net/floor-artifacts",
            )
        self.assertEqual(cm2.exception.code, "untrusted_storage_host")

    def test_queue_submit_404_is_unknown_and_no_blind_resend(self):
        spec = dict(self.vectors["queue_inline_admit"]["envelope"]["spec"])
        meta = validate_workspec(spec)
        tr = self._make_transport()
        store = SubmissionStore(Path(self.tmp.name) / "sub.json")
        client = ExecHttpClient(transport=tr, store=store)

        first = client.submit(spec, "direct:owner-1:idem_vec_001")
        self.assertTrue(first["http_called"])
        self.assertEqual(store.get("direct:owner-1:idem_vec_001")["state"], "transport_queued")

        # Duplicate submit refuses blind resend.
        second = client.submit(spec, "direct:owner-1:idem_vec_001")
        self.assertFalse(second["http_called"])
        self.assertEqual(second["decision"]["error_code"], "ambiguous_dispatch_no_replay")
        self.assertEqual(len(self.storage.queue_messages), 1)

        # Missing blob (404) MUST be pending_or_unknown (never absent/not-accepted).
        rec_404 = client.reconcile("idem_vec_001", "direct:owner-1:idem_vec_001", meta["spec_sha256"])
        self.assertEqual(rec_404["lookup"]["lookup_status"], "pending_or_unknown")
        self.assertEqual(rec_404["decision"]["next_state"], "indeterminate")

        # Once Floor publishes 14-key admitted snapshot, reconcile recovers.
        snap = dict(self.vectors["blob_lookup"]["admitted_snapshot"])
        snap["spec_sha256"] = meta["spec_sha256"]
        self.storage.blobs[blob_lookup_path_for_key("idem_vec_001")] = json.dumps(snap).encode("utf-8")
        rec_ok = client.reconcile("idem_vec_001", "direct:owner-1:idem_vec_001", meta["spec_sha256"])
        self.assertEqual(rec_ok["decision"]["next_state"], "admitted")
        self.assertEqual(rec_ok["decision"]["work_id"], "wrk_vec_001")

    def test_stable_cancel_key_and_stale_lookup_stays_unknown(self):
        tr = self._make_transport()
        c1 = cancel_http_work(transport=tr, work_id="wrk_vec_001", idempotency_key="idem_vec_001")
        c2 = cancel_http_work(transport=tr, work_id="wrk_vec_001", idempotency_key="idem_vec_001")
        # Stable deterministic cancel operation_id across calls for same work_id.
        op1 = c1["http"]["operation_id"]
        op2 = c2["http"]["operation_id"]
        self.assertTrue(op1)
        self.assertEqual(op1, op2)
        self.assertEqual(c1["decision"]["next_state"], "cancel_unknown")

        # Stale pre-cancel lookup (last_operation_id != op1, state=running) MUST stay cancel_unknown!
        stale_snap = dict(self.vectors["blob_lookup"]["admitted_snapshot"])
        self.storage.blobs[blob_lookup_path_for_key("idem_vec_001")] = json.dumps(stale_snap).encode("utf-8")
        r_stale = reconcile_cancel_http_work(
            transport=tr,
            idempotency_key="idem_vec_001",
            cancel_operation_id=op1,
        )
        self.assertEqual(r_stale["decision"]["next_state"], "cancel_unknown")

        # Once Floor writes cancelled snapshot with last_operation_id == op1, confirms cancelled.
        done_snap = dict(self.vectors["blob_lookup"]["cancelled_snapshot"])
        done_snap["last_operation_id"] = op1
        self.storage.blobs[blob_lookup_path_for_key("idem_vec_001")] = json.dumps(done_snap).encode("utf-8")
        r_done = reconcile_cancel_http_work(
            transport=tr,
            idempotency_key="idem_vec_001",
            cancel_operation_id=op1,
        )
        self.assertEqual(r_done["decision"]["next_state"], "cancelled")

    def test_blob_receipt_loop_paginated_damaged_isolation_ack_and_archive(self):
        self.storage.auto_apply_queue_acks = True
        sup_id = "laptop-owner"
        owner = "owner-1"

        # Publish 4 receipts: seq 1 valid, seq 2 DAMAGED JSON, seq 3 valid, seq 4 valid.
        ans1 = b"# Full answer 1\n" + b"detail\n" * 100
        sha1 = hashlib.sha256(ans1).hexdigest()
        self.storage.artifact_blobs[work_artifact_blob_path("wrk_1", "reports/answer.md", sha1)] = ans1

        r1 = _make_receipt(seq=1, work_id="wrk_1", idempotency_key="idem_1", owner=owner, supervisor_id=sup_id,
                           artifacts=[{"path": "reports/answer.md", "sha256": sha1, "bytes": len(ans1)}])
        r3 = _make_receipt(seq=3, work_id="wrk_3", idempotency_key="idem_3", owner=owner, supervisor_id=sup_id)
        r4 = _make_receipt(seq=4, work_id="wrk_4", idempotency_key="idem_4", owner=owner, supervisor_id=sup_id)

        self.storage.blobs[blob_receipt_path(sup_id, 1)] = json.dumps(r1).encode("utf-8")
        self.storage.blobs[blob_receipt_path(sup_id, 2)] = b"{corrupt json"
        self.storage.blobs[blob_receipt_path(sup_id, 3)] = json.dumps(r3).encode("utf-8")
        self.storage.blobs[blob_receipt_path(sup_id, 4)] = json.dumps(r4).encode("utf-8")

        tr = self._make_transport()
        store_path = Path(self.tmp.name) / "exec_supervisor_receipts.json"
        rstore = SupervisorReceiptStore(store_path)
        pending_arts = PendingArtifactQueue(Path(self.tmp.name) / "exec-pending-artifacts.json")
        wakes = []

        loop = ExecBlobReceiptLoop(
            transport=tr,
            store=rstore,
            owner=owner,
            supervisor_id=sup_id,
            artifacts_dir=Path(self.tmp.name) / "artifacts",
            pending_artifacts=pending_arts,
            on_deliver=lambda rcpt, wake, art_path: wakes.append((rcpt["seq"], wake, art_path)),
            page_size=2,  # forces multi-page EnumerationResults listing
        )

        # Tick 1: reads across 2 pages; delivers seq 1, quarantines damaged seq 2 (visible & unacked!),
        # still delivers seq 3 & 4 without hiding them, and acks ONLY seq 1 on the queue!
        s1 = loop.poll_once()
        self.assertEqual(s1["acked"], [1])
        self.assertEqual(len(s1["quarantined"]), 1)
        self.assertEqual(s1["quarantined"][0]["seq"], 2)
        self.assertEqual([w[0] for w in wakes], [1, 3, 4])
        # Artifact for seq 1 fetched, verified, saved 0o600.
        self.assertTrue(wakes[0][2] and Path(wakes[0][2]).read_bytes() == ans1)
        self.assertEqual(os.stat(wakes[0][2]).st_mode & 0o777, 0o600)

        # Tick 2: Floor ack cursor confirms seq=1 -> local store archives & prunes full payload from hot store!
        s2 = loop.poll_once()
        self.assertGreaterEqual(s2["archived"], 1)
        self.assertTrue(rstore.archive_path.is_file())
        archived_stub = rstore.get_entry(owner, sup_id, 1)
        self.assertTrue(archived_stub["remote_acked"])
        self.assertNotIn("receipt", archived_stub)
        self.assertEqual(rstore.last_acked_seq(owner, sup_id), 1)
        # Seq 2 is STILL unacknowledged on Floor!
        self.assertEqual(self.storage.ack_cursor_by_sup.get(sup_id), 1)

    def test_lost_ack_resends_same_content_and_expired_az_retries_after_signin(self):
        self.storage.auto_apply_queue_acks = True
        sup_id = "laptop-owner"
        owner = "owner-1"
        ans = b"Full answer fetched after owner refreshes az login."
        sha = hashlib.sha256(ans).hexdigest()
        self.storage.artifact_blobs[work_artifact_blob_path("wrk_az", "report.md", sha)] = ans

        r1 = _make_receipt(seq=1, work_id="wrk_az", idempotency_key="idem_az", owner=owner, supervisor_id=sup_id,
                           artifacts=[{"path": "report.md", "sha256": sha, "bytes": len(ans)}])
        self.storage.blobs[blob_receipt_path(sup_id, 1)] = json.dumps(r1).encode("utf-8")

        az_calls = []
        az_signed_in = {"ok": False}

        def fake_runner(argv, **kwargs):
            az_calls.append(list(argv))
            if not az_signed_in["ok"]:
                return subprocess.CompletedProcess(argv, 1, stdout="", stderr="ERROR: AADSTS50173: grant expired")
            return subprocess.CompletedProcess(argv, 0, stdout="SYNTH_AZ_BEARER_TOKEN\n", stderr="")

        tr = self._make_transport(token_provider=default_azure_storage_token_provider(runner=fake_runner))
        rstore = SupervisorReceiptStore(Path(self.tmp.name) / "rstore_az.json")
        pending_arts = PendingArtifactQueue(Path(self.tmp.name) / "pending_az.json")
        wakes = []

        # Fail the first queue POST (lost ack).
        self.storage.fail_next_queue_post = 1

        loop = ExecBlobReceiptLoop(
            transport=tr,
            store=rstore,
            owner=owner,
            supervisor_id=sup_id,
            artifacts_dir=Path(self.tmp.name) / "arts_az",
            pending_artifacts=pending_arts,
            on_deliver=lambda rcpt, wake, art_path: wakes.append((rcpt["seq"], wake, art_path)),
        )

        # Tick 1: sign-in expired -> wake still delivered with clear note, never ran `az login`,
        # artifact queued for retry, and lost ack leaves Floor cursor at 0.
        loop.poll_once()
        self.assertEqual(len(wakes), 1)
        self.assertIn("Azure sign-in expired; run az login", wakes[0][1])
        self.assertIn("Short verified summary from worker.", wakes[0][1])
        self.assertEqual(len(pending_arts.list_entries()), 1)
        for argv in az_calls:
            self.assertNotIn("login", argv)
        self.assertEqual(self.storage.ack_cursor_by_sup.get(sup_id, 0), 0)

        # Owner signs in again -> Tick 2 resends the EXACT SAME ack content AND fetches the pending artifact!
        az_signed_in["ok"] = True
        s2 = loop.poll_once()
        self.assertEqual(self.storage.ack_cursor_by_sup.get(sup_id), 1)
        self.assertEqual(len(s2["retried_artifacts"]), 1)
        self.assertEqual(Path(s2["retried_artifacts"][0]["path"]).read_bytes(), ans)
        self.assertEqual(len(pending_arts.list_entries()), 0)

    def test_blob_401_with_bearer_auth_maps_to_azure_login_expired_and_off_by_default(self):
        self.assertFalse(exec_queue_enabled({}))
        self.assertFalse(exec_queue_enabled({"CW_FLOOR_EXEC_QUEUE": "0"}))
        self.assertTrue(exec_queue_enabled({"CW_FLOOR_EXEC_QUEUE": "1"}))

        self.storage.fail_blob_auth_401 = True
        tr = self._make_transport(use_sas=False)
        with self.assertRaises(TransportError) as cm:
            tr.lookup_by_idempotency_key("idem_401")
        self.assertEqual(cm.exception.code, "azure_login_expired")

    def test_fresh_state_restart_at_seq_gt_1_syncs_from_remote_cursor(self):
        self.storage.auto_apply_queue_acks = True
        sup_id = "laptop-owner"
        owner = "owner-1"
        # Floor already acked through seq=5 at generation=2; laptop restarts with empty local store.
        self.storage.ack_cursor_by_sup[sup_id] = 5
        self.storage.blobs[blob_ack_cursor_path(sup_id)] = json.dumps({
            "schema": "workspec.ack_cursor.v1",
            "supervisor_id": sup_id,
            "active_generation": 2,
            "last_acked_seq": 5,
            "updated_at": "2026-12-22T00:00:00Z",
            "updated_epoch_s": 1797897600,
        }).encode("utf-8")
        r6 = _make_receipt(seq=6, work_id="wrk_6", idempotency_key="idem_6", owner=owner, supervisor_id=sup_id, supervisor_generation=2)
        self.storage.blobs[blob_receipt_path(sup_id, 6)] = json.dumps(r6).encode("utf-8")

        tr = self._make_transport()
        rstore = SupervisorReceiptStore(Path(self.tmp.name) / "fresh_restart_store.json")
        wakes = []
        loop = ExecBlobReceiptLoop(
            transport=tr,
            store=rstore,
            owner=owner,
            supervisor_id=sup_id,
            artifacts_dir=Path(self.tmp.name) / "fresh_arts",
            on_deliver=lambda rcpt, wake, art: wakes.append(rcpt["seq"]),
        )
        res = loop.poll_once()
        self.assertEqual(wakes, [6])
        self.assertEqual(res["acked"], [6])
        self.assertEqual(self.storage.ack_cursor_by_sup[sup_id], 6)


if __name__ == "__main__":
    unittest.main()
