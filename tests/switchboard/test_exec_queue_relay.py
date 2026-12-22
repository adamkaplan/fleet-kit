"""Failing-first real-HTTP & real-switchboard-process tests for laptop Queue/Blob generic execution (#2589).

Covers:
  - Shared wire-format vectors (`workspec_queue_ops_vectors.json`) for queue submit/cancel, blob lookup, artifact paths
  - Queue inline + oversize blob admission with Lean `SubmissionStore` (no blind resend; lookup-first recovery)
  - Queue cancel staying `cancel_unknown` until confirmed by Blob `workspec.lookup.v1`
  - Owner Azure AD Blob artifact read (`https://storage.azure.com/`) with sha256 + bytes check, no token storage/leak,
    expired sign-in (`AADSTS50173`) emitting one clear message without ever running `az login` while keeping the wake
  - Real `tools/in-cluster-switchboard-server` process result loop: acks Floor ONLY after laptop `/v1/pane-ack`
  - Offline laptop bounded outbox (never acks Floor), crash/restart recovery (may repeat wake, never loses one)
  - Off by default (`CW_FLOOR_EXEC_QUEUE`, `CW_SWITCHBOARD_EXEC_RESULT_LOOP`) and no `/v1/work/*` proxy on switchboard
  - `cloud/switchboard/Dockerfile.aca` compiling & verifying `fleet-generic-exec-kernel`
"""
from __future__ import annotations

import base64
import hashlib
import http.server
import importlib.machinery
import importlib.util
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
import urllib.request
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
    fetch_and_save_receipt_artifact,
    format_exec_result_wake,
    observe_http_work,
    reconcile_cancel_http_work,
    validate_workspec,
)
from fleetkit.exec_client.codec import (
    artifact_blob_path,
    blob_lookup_path_for_key,
    make_queue_blob_envelope,
    make_queue_cancel_envelope,
    make_queue_inline_envelope,
)
from fleetkit.exec_client.queue_transport import (
    ExecQueueBlobTransport,
    default_azure_storage_token_provider,
    exec_queue_enabled,
)

VECTORS_PATH = REPO / "tests" / "fixtures" / "workspec_queue_ops_vectors.json"
FAKE_EXEC_KERNEL = REPO / "tests" / "fixtures" / "fake_generic_exec_kernel.py"
REAL_EXEC_KERNEL = REPO / "fsm" / "generic-exec-kernel" / ".lake" / "build" / "bin" / "fleet-generic-exec-kernel"
FAKE_RCV_KERNEL = REPO / "tests" / "fixtures" / "fake_receiver_kernel.py"
REAL_RCV_KERNEL = REPO / "fsm" / "receiver-kernel" / ".lake" / "build" / "bin" / "fleet-receiver-kernel"

_XML_MSG_RE = re.compile(r"<QueueMessage><MessageText>([A-Za-z0-9+/=]+)</MessageText></QueueMessage>")


def _exec_kernel_bin() -> str:
    env_bin = os.environ.get("FLEET_EXEC_KERNEL_BIN")
    if env_bin and os.path.isfile(env_bin) and os.access(env_bin, os.X_OK):
        return env_bin
    if REAL_EXEC_KERNEL.is_file() and os.access(str(REAL_EXEC_KERNEL), os.X_OK):
        return str(REAL_EXEC_KERNEL)
    return str(FAKE_EXEC_KERNEL)


def _rcv_kernel_bin() -> str:
    if REAL_RCV_KERNEL.is_file() and os.access(str(REAL_RCV_KERNEL), os.X_OK):
        return str(REAL_RCV_KERNEL)
    return str(FAKE_RCV_KERNEL)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _make_receipt(
    *,
    seq: int = 1,
    result_id: str | None = None,
    work_id: str = "wrk_q_001",
    idempotency_key: str = "idem_q_001",
    supervisor_id: str = "switchboard",
    supervisor_generation: int = 1,
    owner: str = "owner-1",
    summary: str = "Short verified summary from worker.",
    artifacts: list[dict] | None = None,
) -> dict:
    evidence_sha = "a" * 64
    resolved_rev = "abc1234"
    derived_rid = result_id or compute_result_id(work_id, seq, "done", evidence_sha)
    return {
        "schema": "workspec.result.v1",
        "result_id": derived_rid,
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
        "resolved_rev": resolved_rev,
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


class _MockAzureStorageServer:
    """Real loopback HTTP server speaking Azure Queue XML + Blob PUT/GET + Bearer auth."""

    def __init__(self):
        self.queue_messages: list[dict] = []
        self.raw_queue_posts: list[tuple[str, bytes, dict]] = []
        self.blobs: dict[str, bytes] = {}
        self.artifact_blobs: dict[str, bytes] = {}
        self.artifact_requests: list[tuple[str, dict]] = []
        self.fail_next_queue_post: int = 0
        self.redirect_artifact: bool = False
        self.require_artifact_bearer: str = "SYNTH_AZ_BEARER_TOKEN"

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
                        self.wfile.write(b"internal error")
                        return
                    m = _XML_MSG_RE.fullmatch(raw.decode("utf-8", errors="replace").strip())
                    if not m:
                        self.send_response(400)
                        self.end_headers()
                        self.wfile.write(b"bad xml")
                        return
                    decoded = json.loads(base64.b64decode(m.group(1)).decode("utf-8"))
                    parent.queue_messages.append(decoded)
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
                    parent.artifact_requests.append((key, dict(self.headers)))
                    if parent.redirect_artifact:
                        self.send_response(302)
                        self.send_header("Location", "https://example.invalid/evil")
                        self.end_headers()
                        return
                    auth = self.headers.get("Authorization") or ""
                    if auth != f"Bearer {parent.require_artifact_bearer}":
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


class _MockFloorInternalServer:
    """Real loopback HTTP server implementing Floor's internal /v1/work/* supervisor/receipt endpoints."""

    def __init__(self, expected_secret: str):
        self.expected_secret = expected_secret
        self.pending: list[dict] = []
        self.acks: list[dict] = []
        self.registrations: list[dict] = []
        self.active_generation = 1
        self.last_cursor = 0
        self.lock = threading.Lock()

        parent = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _send(self, code: int, obj: dict):
                raw = json.dumps(obj, sort_keys=True).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _check_auth(self) -> bool:
                hdr = self.headers.get("X-Switchboard-Auth") or ""
                return f"secret={parent.expected_secret}" in hdr

            def do_GET(self):
                if not self._check_auth():
                    return self._send(401, {"error_code": "unauthorized_origin"})
                parts = urllib.parse.urlsplit(self.path)
                if parts.path == "/v1/work/receipts/pending":
                    with parent.lock:
                        items = [r for r in parent.pending if int(r["seq"]) > parent.last_cursor]
                    return self._send(200, {"receipts": items})
                if parts.path == "/v1/floor/sessions":
                    return self._send(200, {"sessions": []})
                return self._send(404, {"error_code": "not_found"})

            def do_POST(self):
                if not self._check_auth():
                    return self._send(401, {"error_code": "unauthorized_origin"})
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw = self.rfile.read(length) if length > 0 else b"{}"
                body = json.loads(raw.decode("utf-8") or "{}")
                parts = urllib.parse.urlsplit(self.path)
                if parts.path == "/v1/work/supervisors/register":
                    with parent.lock:
                        parent.registrations.append(body)
                        return self._send(200, {
                            "decision": "registered",
                            "owner": "owner-1",
                            "supervisor_id": body.get("supervisor_id", "switchboard"),
                            "active_generation": parent.active_generation,
                        })
                if parts.path == "/v1/work/receipts/ack":
                    with parent.lock:
                        seq = int(body.get("seq", 0))
                        gen = int(body.get("supervisor_generation", 0))
                        if gen != parent.active_generation:
                            return self._send(409, {"decision": "reject", "error_code": "stale_supervisor_generation"})
                        if seq <= parent.last_cursor:
                            return self._send(200, {"decision": "idempotent_acked", "new_cursor": parent.last_cursor})
                        if seq != parent.last_cursor + 1:
                            return self._send(409, {"decision": "reject", "error_code": "invalid_ack_sequence"})
                        parent.last_cursor = seq
                        parent.acks.append(body)
                        return self._send(200, {"decision": "acked", "new_cursor": parent.last_cursor})
                return self._send(404, {"error_code": "not_found"})

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class TestExecQueueAndRelay(unittest.TestCase):
    def setUp(self):
        self._env_patch = mock.patch.dict(os.environ, {
            "FLEET_EXEC_KERNEL_BIN": _exec_kernel_bin(),
            "FLEET_KERNEL_BIN": _rcv_kernel_bin(),
        })
        self._env_patch.start()
        self.addCleanup(self._env_patch.stop)
        self.storage = _MockAzureStorageServer()
        self.addCleanup(self.storage.close)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.vectors = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))

    def _make_transport(self, *, token_provider=None) -> ExecQueueBlobTransport:
        return ExecQueueBlobTransport(
            queue_url=self.storage.queue_url,
            blob_url=self.storage.blob_url,
            artifacts_blob_url=self.storage.artifacts_url,
            queue_sas_provider=lambda: "sp=raup&sig=synth_q",
            blob_sas_provider=lambda: "sp=rwl&sr=c&sig=synth_b",
            azure_token_provider=token_provider or (lambda: "SYNTH_AZ_BEARER_TOKEN"),
            max_retries=1,
            backoff_base_s=0.0,
            backoff_cap_s=0.0,
        )

    def test_shared_vectors_queue_cancel_lookup_and_artifact(self):
        spec = self.vectors["queue_inline_admit"]["envelope"]["spec"]
        self.assertEqual(make_queue_inline_envelope(spec), self.vectors["queue_inline_admit"]["envelope"])

        env_blob, raw_blob = make_queue_blob_envelope(spec, self.vectors["queue_blob_admit"]["blob_path"])
        self.assertEqual(sorted(env_blob.keys()), self.vectors["queue_blob_admit"]["envelope_keys"])
        self.assertEqual(env_blob["spec_blob_sha256"], hashlib.sha256(raw_blob).hexdigest())

        qc = self.vectors["queue_cancel"]
        self.assertEqual(make_queue_cancel_envelope(qc["work_id"], qc["operation_id"]), qc["envelope"])

        bl = self.vectors["blob_lookup"]
        self.assertEqual(blob_lookup_path_for_key(bl["idempotency_key"]), bl["expected_path"])

        ab = self.vectors["artifact_blob"]
        self.assertEqual(artifact_blob_path(ab["work_id"], ab["artifact_path"]), ab["expected_blob_path"])
        for bad in ab["invalid_paths"]:
            with self.assertRaises(CodecError, msg=f"expected CodecError for {bad!r}"):
                artifact_blob_path(ab["work_id"], bad)

    def test_queue_submit_inline_and_no_blind_resend(self):
        spec = dict(self.vectors["queue_inline_admit"]["envelope"]["spec"])
        meta = validate_workspec(spec)
        tr = self._make_transport()
        store = SubmissionStore(Path(self.tmp.name) / "sub.json")
        client = ExecHttpClient(transport=tr, store=store)

        # Initial submit enqueues once and stays transport_queued (not admitted).
        first = client.submit(spec, "direct:owner-1:idem_vec_001")
        self.assertTrue(first["http_called"])
        self.assertEqual(len(self.storage.queue_messages), 1)
        self.assertEqual(self.storage.queue_messages[0]["schema"], "workspec.envelope.v1")
        self.assertEqual(self.storage.queue_messages[0]["op"], "admit")
        self.assertEqual(store.get("direct:owner-1:idem_vec_001")["state"], "transport_queued")

        # Duplicate submit refuses blind resend (queue count stays 1).
        second = client.submit(spec, "direct:owner-1:idem_vec_001")
        self.assertFalse(second["http_called"])
        self.assertEqual(second["decision"]["error_code"], "ambiguous_dispatch_no_replay")
        self.assertEqual(len(self.storage.queue_messages), 1)

        # Reconcile when Blob is 404 stays indeterminate.
        rec_absent = client.reconcile("idem_vec_001", "direct:owner-1:idem_vec_001", meta["spec_sha256"])
        self.assertEqual(rec_absent["lookup"]["lookup_status"], "absent")
        self.assertEqual(rec_absent["decision"]["next_state"], "indeterminate")

        # Floor publishes lookup snapshot -> reconcile recovers to admitted.
        snap = dict(self.vectors["blob_lookup"]["admitted_snapshot"])
        snap["spec_sha256"] = meta["spec_sha256"]
        self.storage.blobs[blob_lookup_path_for_key("idem_vec_001")] = json.dumps(snap).encode("utf-8")
        rec_ok = client.reconcile("idem_vec_001", "direct:owner-1:idem_vec_001", meta["spec_sha256"])
        self.assertEqual(rec_ok["decision"]["next_state"], "admitted")
        self.assertEqual(rec_ok["decision"]["work_id"], "wrk_vec_001")

    def test_queue_submit_lost_reply_and_oversize_blob(self):
        # Lost reply on queue POST -> indeterminate, no blind resend.
        spec = dict(self.vectors["queue_inline_admit"]["envelope"]["spec"])
        spec["idempotency_key"] = "idem_lost_001"
        spec["operation_id"] = "op_lost_001"
        self.storage.fail_next_queue_post = 1
        tr = self._make_transport()
        store = SubmissionStore(Path(self.tmp.name) / "sub_lost.json")
        client = ExecHttpClient(transport=tr, store=store)

        res = client.submit(spec, "direct:owner-1:idem_lost_001")
        self.assertEqual(res["decision"]["next_state"], "indeterminate")
        self.assertEqual(len(self.storage.raw_queue_posts), 1)
        retry = client.submit(spec, "direct:owner-1:idem_lost_001")
        self.assertFalse(retry["http_called"])
        self.assertEqual(retry["decision"]["error_code"], "ambiguous_dispatch_no_replay")
        self.assertEqual(len(self.storage.raw_queue_posts), 1)

        # Oversize (> 60 KiB) uploads spec_blob and posts spec_blob + spec_blob_sha256.
        big_text = "x" * 52000
        big_spec = dict(self.vectors["queue_inline_admit"]["envelope"]["spec"])
        big_spec["idempotency_key"] = "idem_big_001"
        big_spec["operation_id"] = "op_big_001"
        big_spec["brief"] = {
            "text": big_text,
            "bytes": len(big_text.encode("utf-8")),
            "sha256": hashlib.sha256(big_text.encode("utf-8")).hexdigest(),
        }
        res_big = client.submit(big_spec, "direct:owner-1:idem_big_001")
        self.assertTrue(res_big["http_called"])
        self.assertEqual(len(self.storage.queue_messages), 1)
        enqueued = self.storage.queue_messages[0]
        self.assertEqual(enqueued["op"], "admit")
        self.assertIn("spec_blob", enqueued)
        self.assertIn(enqueued["spec_blob"], self.storage.blobs)
        self.assertEqual(
            hashlib.sha256(self.storage.blobs[enqueued["spec_blob"]]).hexdigest(),
            enqueued["spec_blob_sha256"],
        )

    def test_queue_cancel_stays_unknown_until_blob_lookup_confirms(self):
        tr = self._make_transport()
        res = cancel_http_work(transport=tr, work_id="wrk_vec_001", idempotency_key="idem_vec_001")
        self.assertEqual(res["decision"]["next_state"], "cancel_unknown")
        self.assertEqual(len(self.storage.queue_messages), 1)
        self.assertEqual(self.storage.queue_messages[0]["schema"], "workspec.envelope.v1")
        self.assertEqual(self.storage.queue_messages[0]["op"], "cancel")
        self.assertEqual(self.storage.queue_messages[0]["work_id"], "wrk_vec_001")

        # While Blob still shows running, reconcile confirms work is still active (NOT cancelled).
        running_snap = dict(self.vectors["blob_lookup"]["admitted_snapshot"])
        self.storage.blobs[blob_lookup_path_for_key("idem_vec_001")] = json.dumps(running_snap).encode("utf-8")
        r1 = reconcile_cancel_http_work(transport=tr, idempotency_key="idem_vec_001")
        self.assertEqual(r1["decision"]["next_state"], "active")

        # Once Blob shows cancelled, reconcile confirms cancelled.
        cancelled_snap = dict(self.vectors["blob_lookup"]["cancelled_snapshot"])
        self.storage.blobs[blob_lookup_path_for_key("idem_vec_001")] = json.dumps(cancelled_snap).encode("utf-8")
        r2 = reconcile_cancel_http_work(transport=tr, idempotency_key="idem_vec_001")
        self.assertEqual(r2["decision"]["next_state"], "cancelled")

    def test_artifact_blob_fetch_with_owner_az_token_and_sha256_verify(self):
        payload = ("# Full worker answer\n" + ("line of analysis\n" * 350)).encode("utf-8")
        sha = hashlib.sha256(payload).hexdigest()
        self.storage.artifact_blobs["wrk_q_001/reports/answer.md"] = payload

        tr = self._make_transport()
        rcpt = _make_receipt(artifacts=[{"path": "reports/answer.md", "sha256": sha, "bytes": len(payload)}])
        saved = fetch_and_save_receipt_artifact(transport=tr, rcpt=rcpt, dest_dir=Path(self.tmp.name) / "arts")
        self.assertTrue(saved["fetched"])
        self.assertEqual(Path(saved["path"]).read_bytes(), payload)
        self.assertEqual(os.stat(saved["path"]).st_mode & 0o777, 0o600)
        # Token never stored or leaked in repr.
        self.assertNotIn("SYNTH_AZ_BEARER_TOKEN", repr(tr))
        self.assertNotIn("SYNTH_AZ_BEARER_TOKEN", json.dumps({k: str(v) for k, v in tr.__dict__.items()}))

        # Digest mismatch refused.
        bad_rcpt = _make_receipt(artifacts=[{"path": "reports/answer.md", "sha256": "0" * 64, "bytes": len(payload)}])
        bad_saved = fetch_and_save_receipt_artifact(transport=tr, rcpt=bad_rcpt, dest_dir=Path(self.tmp.name) / "arts")
        self.assertFalse(bad_saved["fetched"])
        self.assertEqual(bad_saved["error"], "invalid_brief_digest")

        # Redirect refused.
        self.storage.redirect_artifact = True
        redir_saved = fetch_and_save_receipt_artifact(transport=tr, rcpt=rcpt, dest_dir=Path(self.tmp.name) / "arts")
        self.assertFalse(redir_saved["fetched"])
        self.assertEqual(redir_saved["error"], "redirect_forbidden")

    def test_expired_az_login_keeps_wake_and_never_runs_az_login(self):
        calls = []

        def fake_run(argv, **kwargs):
            calls.append(list(argv))
            return subprocess.CompletedProcess(argv, 1, stdout="", stderr="ERROR: AADSTS50173: The provided grant has expired")

        provider = default_azure_storage_token_provider(runner=fake_run)
        tr = self._make_transport(token_provider=provider)
        rcpt = _make_receipt(artifacts=[{"path": "answer.md", "sha256": "a" * 64, "bytes": 12}])
        saved = fetch_and_save_receipt_artifact(transport=tr, rcpt=rcpt, dest_dir=Path(self.tmp.name) / "arts")
        self.assertFalse(saved["fetched"])
        self.assertEqual(saved["error"], "azure_login_expired")
        # Never invokes `az login`.
        self.assertTrue(calls)
        for argv in calls:
            self.assertNotIn("login", argv)
        # Short summary wake still formats cleanly with one clear note.
        wake = format_exec_result_wake(rcpt, artifact_path="", artifact_pending=True, artifact_note="Azure sign-in expired; run az login")
        self.assertIn("Short verified summary from worker.", wake)
        self.assertIn("Azure sign-in expired; run az login", wake)

    def test_real_switchboard_process_result_loop_acks_only_after_laptop_pane_ack(self):
        secret = "SYNTH_SB_SECRET_999"
        floor = _MockFloorInternalServer(secret)
        self.addCleanup(floor.close)

        payload = b"Full durable answer body from blob storage."
        sha = hashlib.sha256(payload).hexdigest()
        self.storage.artifact_blobs["wrk_q_001/answer.md"] = payload
        rcpt = _make_receipt(
            seq=1,
            work_id="wrk_q_001",
            artifacts=[{"path": "answer.md", "sha256": sha, "bytes": len(payload)}],
        )
        floor.pending.append(rcpt)

        sb_port = _free_port()
        home_dir = Path(self.tmp.name) / "sb_home"
        state_dir = home_dir / ".local" / "state" / "fleet-switchboard"
        state_dir.mkdir(parents=True)
        os.symlink(str(REPO), str(home_dir / "app"))
        (state_dir / "switchboard-mode.json").write_text(json.dumps({"mode": "active"}), encoding="utf-8")

        loader_sha = importlib.machinery.SourceFileLoader("ics_sha_for_test", str(REPO / "tools/in-cluster-switchboard-server"))
        mod_sha = importlib.util.module_from_spec(importlib.util.spec_from_loader("ics_sha_for_test", loader_sha))
        loader_sha.exec_module(mod_sha)
        pinned_sha = mod_sha.compute_code_tree_hash(REPO)

        env = dict(os.environ)
        env.update({
            "HOME": str(home_dir),
            "PYTHONPATH": str(REPO),
            "SWITCHBOARD_PORT": str(sb_port),
            "SWITCHBOARD_PINNED_SHA": pinned_sha,
            "SWITCHBOARD_MODE": "active",
            "SWITCHBOARD_AUTH_SECRET": secret,
            "FLOOR_HTTP_URL": floor.url,
            "CW_FLOOR_URL": floor.url,
            "CW_SWITCHBOARD_EXEC_RESULT_LOOP": "1",
            "CW_SWITCHBOARD_EXEC_RESULT_POLL_S": "1",
            "SWITCHBOARD_PASS_INTERVAL": "1",
            "FLEET_EXEC_KERNEL_BIN": _exec_kernel_bin(),
            "FLEET_KERNEL_BIN": _rcv_kernel_bin(),
        })
        proc = subprocess.Popen(
            [sys.executable, str(REPO / "tools" / "in-cluster-switchboard-server")],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        def _stop_proc():
            proc.terminate()
            try:
                proc.wait(timeout=5)
            finally:
                if proc.stdout:
                    proc.stdout.close()
                if proc.stderr:
                    proc.stderr.close()
        self.addCleanup(_stop_proc)

        auth_hdr = f"agent=pane-relay;session=ses_0000000000000001;secret={secret}"
        # Wait for switchboard healthz and outbox message to appear.
        outbox_msgs = []
        deadline = time.time() + 15.0
        while time.time() < deadline:
            try:
                req = urllib.request.Request(
                    f"http://127.0.0.1:{sb_port}/v1/pane-outbox",
                    headers={"X-Switchboard-Auth": auth_hdr},
                )
                with urllib.request.urlopen(req, timeout=2) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                outbox_msgs = [m for m in (data.get("messages") or []) if m.get("exec_result_receipt")]
                if outbox_msgs:
                    break
            except Exception:
                pass
            time.sleep(0.2)

        self.assertEqual(len(outbox_msgs), 1, f"expected 1 exec_result_receipt in pane_outbox; stderr={proc.stderr.read() if proc.poll() is not None else ''}")
        # CRITICAL: Floor MUST NOT be acked yet before laptop /v1/pane-ack!
        self.assertEqual(len(floor.acks), 0)

        # Also verify no /v1/work/* proxy exists on the switchboard (must return 404).
        req_work = urllib.request.Request(
            f"http://127.0.0.1:{sb_port}/v1/work/admissions",
            data=b"{}",
            headers={"X-Switchboard-Auth": auth_hdr, "Content-Type": "application/json"},
            method="POST",
        )
        with self.assertRaises(urllib.error.HTTPError) as cm_404:
            urllib.request.urlopen(req_work, timeout=2)
        self.assertEqual(cm_404.exception.code, 404)

        # Laptop persists receipt durably and sends /v1/pane-ack.
        mid = outbox_msgs[0]["id"]
        ack_req = urllib.request.Request(
            f"http://127.0.0.1:{sb_port}/v1/pane-ack",
            data=json.dumps({"ids": [mid]}).encode("utf-8"),
            headers={"X-Switchboard-Auth": auth_hdr, "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(ack_req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)

        # NOW Floor must have received the exact contiguous ack.
        deadline_ack = time.time() + 5.0
        while time.time() < deadline_ack and not floor.acks:
            time.sleep(0.1)
        self.assertEqual(len(floor.acks), 1)
        self.assertEqual(floor.acks[0]["seq"], 1)
        self.assertEqual(floor.acks[0]["result_id"], rcpt["result_id"])

    def test_laptop_offline_bounds_outbox_and_never_acks(self):
        loader = importlib.machinery.SourceFileLoader("ics_relay_cap", str(REPO / "tools/in-cluster-switchboard-server"))
        mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("ics_relay_cap", loader))
        loader.exec_module(mod)

        secret = "SYNTH_CAP_SECRET"
        floor = _MockFloorInternalServer(secret)
        self.addCleanup(floor.close)
        for i in range(1, 8):
            floor.pending.append(_make_receipt(seq=i, work_id=f"wrk_cap_{i}", idempotency_key=f"idem_cap_{i}"))

        v1_state = {"pane_outbox": [], "acked": [], "reports": [], "reminders": [], "audit": []}
        relay = mod.ExecResultRelay(
            floor_url=floor.url,
            auth_secret=secret,
            state_dir=Path(self.tmp.name) / "relay_cap",
            outbox_cap=3,
        )
        # Multiple ticks while laptop is offline: outbox bounded at 3, deduplicated, 0 acks to Floor.
        relay.poll_once(v1_state, mode="active")
        relay.poll_once(v1_state, mode="active")
        self.assertEqual(len(v1_state["pane_outbox"]), 3)
        self.assertEqual([m["exec_ack_meta"]["seq"] for m in v1_state["pane_outbox"]], [1, 2, 3])
        self.assertEqual(len(floor.acks), 0)

    def test_switchboard_restart_redelivers_unacked_receipt_without_loss(self):
        loader = importlib.machinery.SourceFileLoader("ics_relay_rst", str(REPO / "tools/in-cluster-switchboard-server"))
        mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("ics_relay_rst", loader))
        loader.exec_module(mod)

        secret = "SYNTH_RST_SECRET"
        floor = _MockFloorInternalServer(secret)
        self.addCleanup(floor.close)
        floor.pending.append(_make_receipt(seq=1, work_id="wrk_rst_1"))

        sdir = Path(self.tmp.name) / "relay_rst"
        v1_state_before = {"pane_outbox": [], "acked": []}
        relay1 = mod.ExecResultRelay(floor_url=floor.url, auth_secret=secret, state_dir=sdir, outbox_cap=10)
        relay1.poll_once(v1_state_before, mode="active")
        self.assertEqual(len(v1_state_before["pane_outbox"]), 1)
        self.assertEqual(len(floor.acks), 0)

        # Simulated restart: fresh in-memory V1_STATE, same state_dir.
        v1_state_after = {"pane_outbox": [], "acked": []}
        relay2 = mod.ExecResultRelay(floor_url=floor.url, auth_secret=secret, state_dir=sdir, outbox_cap=10)
        relay2.poll_once(v1_state_after, mode="active")
        self.assertEqual(len(v1_state_after["pane_outbox"]), 1)
        self.assertEqual(len(floor.acks), 0)

        # Laptop acks after restart -> Floor gets acked once.
        acked_count = relay2.ack_for_pane_messages(v1_state_after["pane_outbox"])
        self.assertEqual(acked_count, 1)
        self.assertEqual(len(floor.acks), 1)

    def test_off_by_default_and_dockerfile_includes_generic_exec_kernel(self):
        self.assertFalse(exec_queue_enabled({}))
        self.assertFalse(exec_queue_enabled({"CW_FLOOR_EXEC_QUEUE": "0"}))
        self.assertTrue(exec_queue_enabled({"CW_FLOOR_EXEC_QUEUE": "1"}))

        df = (REPO / "cloud" / "switchboard" / "Dockerfile.aca").read_text(encoding="utf-8")
        self.assertIn("fsm/generic-exec-kernel", df)
        self.assertIn("/usr/local/bin/fleet-generic-exec-kernel", df)
        self.assertIn("FLEET_EXEC_KERNEL_BIN=/usr/local/bin/fleet-generic-exec-kernel", df)

    def test_drain_pane_outbox_persists_receipt_and_fetches_blob_artifact(self):
        """End-to-end laptop drain_pane_outbox: durable receipt -> Blob artifact -> wake -> /v1/pane-ack."""
        sb_loader = importlib.machinery.SourceFileLoader("sb_for_qtest", str(REPO / "bin/fleet-switchboard"))
        sb_mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("sb_for_qtest", sb_loader))
        sb_loader.exec_module(sb_mod)
        cf_mod = sb_mod.load_module("cloud_floor")
        cf_mod.D = {"parse_bounded": json.loads, "H": {"state_dir_path": lambda: FakeEngine.state_dir}}

        payload = b"Verified full answer from owner Azure Blob."
        sha = hashlib.sha256(payload).hexdigest()
        self.storage.artifact_blobs["wrk_drain_1/answer.md"] = payload
        rcpt = _make_receipt(
            seq=1,
            work_id="wrk_drain_1",
            artifacts=[{"path": "answer.md", "sha256": sha, "bytes": len(payload)}],
        )

        # Serve /v1/pane-outbox and /v1/pane-ack on a local relay mock.
        acked_ids = []
        outbox_payload = {
            "messages": [{
                "id": 7,
                "from": "switchboard",
                "to": "cos",
                "session": "ses_0000000000000001",
                "text": "placeholder",
                "keys": ["exec:wrk_drain_1"],
                "exec_result_receipt": rcpt,
            }]
        }

        class RelayH(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                raw = json.dumps(outbox_payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0") or "0")
                body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
                acked_ids.extend(body.get("ids") or [])
                raw = json.dumps({"acked": len(acked_ids)}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *args):
                pass

        relay_srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), RelayH)
        threading.Thread(target=relay_srv.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (relay_srv.shutdown(), relay_srv.server_close()))

        auth_file = Path(self.tmp.name) / "relay.auth"
        auth_file.write_text("agent=pane-relay;session=ses_0000000000000001;secret=s\n", encoding="utf-8")
        os.chmod(auth_file, 0o600)

        delivered_wakes = []

        class FakeV2:
            def synthetic(self, sid, text, meta, resume, delivery, mid, desc):
                delivered_wakes.append(text)

        class FakeEngine:
            state_dir = Path(self.tmp.name) / "laptop_state"
            v2 = FakeV2()
            audit = None

        FakeEngine.state_dir.mkdir(parents=True, exist_ok=True)
        env = {
            "CW_SWITCHBOARD_URL": f"http://127.0.0.1:{relay_srv.server_port}",
            "CW_SWITCHBOARD_AUTH_FILE": str(auth_file),
            "CW_SWITCHBOARD_AUTHORITY": "cluster",
            "CW_FLOOR_QUEUE_URL": self.storage.queue_url,
            "CW_FLOOR_BLOB_URL": self.storage.blob_url,
            "CW_FLOOR_EXEC_ARTIFACTS_URL": self.storage.artifacts_url,
        }
        with mock.patch("fleetkit.exec_client.default_azure_storage_token_provider", return_value=lambda: "SYNTH_AZ_BEARER_TOKEN"):
            out = cf_mod.drain_pane_outbox(FakeEngine(), env=env)
        self.assertEqual(out["delivered"], 1)
        self.assertEqual(acked_ids, [7])
        self.assertTrue((FakeEngine.state_dir / "exec_supervisor_receipts.json").is_file())
        self.assertEqual(len(delivered_wakes), 1)
        self.assertIn("full_answer=", delivered_wakes[0])
        self.assertIn("Short verified summary from worker.", delivered_wakes[0])


if __name__ == "__main__":
    unittest.main()
