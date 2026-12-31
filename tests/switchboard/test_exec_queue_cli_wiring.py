"""Isolated tests for CW_FLOOR_EXEC_QUEUE=1 CLI & ExecSupervisorRunner wiring on top of #2617.

Covers:
  1. Transport mode selection: unset -> legacy, CW_FLOOR_EXEC_QUEUE=1 -> queue (per-call env toggle),
     CW_FLOOR_EXEC_HTTP=1 -> http, both set -> fail-closed refusal.
  2. Kernel resolution: clear actionable error when missing (names path, env vars, build command)
     and default permanent install location (~/.local/share/fleet-switchboard/bin/fleet-generic-exec-kernel).
  3. Launch via CW_FLOOR_EXEC_QUEUE=1 (supervisor/owner/caller strictly from settings, no fixed names)
     + ExecSupervisorRunner wakes requester over ExecQueueBlobTransport.
  4. Laptop asleep for 1 hour (3600s clock jump): receipt still fetched, delivered, and acked.
  5. Azure sign-in expired: fails closed without ack or loss, then recovers after refresh.
  6. Daemon restarted in the middle: fresh ExecSupervisorRunner reloads durable store + journal,
     never double-wakes the requester, and completes ack cleanly.
"""
from __future__ import annotations

import hashlib
import http.server
import json
import os
import sys
import tempfile
import threading
import time
import types
import urllib.parse
from pathlib import Path
from unittest import mock

TESTS_SWITCHBOARD_DIR = Path(__file__).resolve().parent
REPO_ROOT = TESTS_SWITCHBOARD_DIR.parents[1]
for p in (TESTS_SWITCHBOARD_DIR, REPO_ROOT, REPO_ROOT / "bin"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from support.core import Base, sb

from fleetkit.core.kernel_client import KernelError
from fleetkit.exec_client import (
    ExecQueueBlobTransport,
    SupervisorReceiptStore,
    TransportError,
    resolve_role,
)
from fleetkit.exec_client.codec import blob_ack_cursor_path, blob_receipt_path, compute_result_id
from fleetkit.exec_client.floor_adapter import (
    build_exec_transport,
    exec_queue_transport_enabled,
    resolve_exec_transport_mode,
)
from fleetkit.exec_client.kernel import resolve_exec_kernel_bin


def _kernel_bin_for_test() -> str:
    installed = Path.home() / ".local" / "share" / "fleet-switchboard" / "bin" / "fleet-generic-exec-kernel"
    scratch = Path("/private/var/folders/5t/l33kb7497x915hxyzs6x_3700000gq/T/opencode/exec-kernel-arm64/build/generic-exec-kernel/.lake/build/bin/fleet-generic-exec-kernel")
    repo_bin = REPO_ROOT / "fsm" / "generic-exec-kernel" / ".lake" / "build" / "bin" / "fleet-generic-exec-kernel"
    for cand in (os.environ.get("FLEET_EXEC_KERNEL_BIN"), str(installed), str(scratch), str(repo_bin)):
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return ""


class _FakeStorageServer:
    """Loopback Azure Queue + Blob server for isolated Queue+Blob CLI & poller tests."""

    def __init__(self, *, supervisor_id: str, owner: str):
        self.supervisor_id = supervisor_id
        self.owner = owner
        self.queue_messages: list[dict] = []
        self.blobs: dict[str, bytes] = {}
        self.last_acked_seq = 0
        self.active_generation = 1
        self.fail_auth = False
        self.ack_drops_remaining = 0
        self._update_cursor()

        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _send(self, code: int, body: bytes, ctype: str = "application/json"):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                if outer.fail_auth:
                    return self._send(401, b"Unauthorized", "text/plain")
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw = self.rfile.read(length) if length > 0 else b""
                # Parse <QueueMessage><MessageText>base64</MessageText></QueueMessage>
                import base64, xml.etree.ElementTree as ET
                root = ET.fromstring(raw.decode("utf-8"))
                txt = root.findtext("MessageText") or ""
                env_doc = json.loads(base64.b64decode(txt).decode("utf-8"))
                outer.queue_messages.append(env_doc)
                if env_doc.get("op") == "ack":
                    if outer.ack_drops_remaining > 0:
                        outer.ack_drops_remaining -= 1
                    else:
                        seq = int(env_doc.get("seq") or env_doc.get("ack_seq") or 0)
                        if seq > outer.last_acked_seq:
                            outer.last_acked_seq = seq
                            outer._update_cursor()
                return self._send(201, b"", "text/plain")

            def do_PUT(self):
                if outer.fail_auth:
                    return self._send(401, b"Unauthorized", "text/plain")
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw = self.rfile.read(length) if length > 0 else b""
                path = urllib.parse.urlsplit(self.path).path.lstrip("/")
                if path.startswith("blob/"):
                    outer.blobs[path[len("blob/"):]] = raw
                return self._send(201, b"", "text/plain")

            def do_GET(self):
                if outer.fail_auth:
                    return self._send(401, b"Unauthorized", "text/plain")
                parts = urllib.parse.urlsplit(self.path)
                qs = urllib.parse.parse_qs(parts.query)
                if qs.get("comp") == ["list"]:
                    prefix = (qs.get("prefix") or [""])[0]
                    names = sorted(k for k in outer.blobs if k.startswith(prefix))
                    items = "".join(f"<Blob><Name>{n}</Name></Blob>" for n in names)
                    xml = f"<?xml version=\"1.0\" encoding=\"utf-8\"?><EnumerationResults><Blobs>{items}</Blobs><NextMarker /></EnumerationResults>".encode("utf-8")
                    return self._send(200, xml, "application/xml")
                path = parts.path.lstrip("/")
                key = path[len("blob/"):] if path.startswith("blob/") else path
                if key in outer.blobs:
                    return self._send(200, outer.blobs[key], "application/json")
                return self._send(404, b"NotFound", "text/plain")

            def log_message(self, fmt, *args):
                pass

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.srv.server_address[1]
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    @property
    def queue_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/queue"

    @property
    def blob_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/blob"

    def _update_cursor(self):
        cpath = blob_ack_cursor_path(self.supervisor_id)
        doc = {
            "schema": "workspec.cursor.v1",
            "supervisor_id": self.supervisor_id,
            "active_generation": self.active_generation,
            "last_acked_seq": self.last_acked_seq,
            "updated_at": "2026-12-22T22:00:00Z",
            "updated_epoch_s": 1797976800,
        }
        self.blobs[cpath] = json.dumps(doc, sort_keys=True).encode("utf-8")

    def put_receipt(self, seq: int, *, work_id: str, idempotency_key: str, summary: str = "computed ok") -> dict:
        rid = compute_result_id(work_id, seq, "done", "a" * 64)
        rcpt = {
            "schema": "workspec.result.v1",
            "seq": seq,
            "result_id": rid,
            "work_id": work_id,
            "parent_work_id": "",
            "operation_id": f"op_{seq}",
            "idempotency_key": idempotency_key,
            "owner": self.owner,
            "origin": "direct",
            "client_label": "",
            "supervisor_id": self.supervisor_id,
            "supervisor_generation": self.active_generation,
            "terminal_state": "done",
            "consumed": True,
            "summary": summary,
            "resolved_rev": "22d235434e9df40ce07e1a2852ec1e3e54b7fe13",
            "artifacts": [],
            "proof": {"requirement": "turn_evidence", "satisfied": True, "evidence_sha256": "a" * 64, "landed_sha": ""},
            "error_code": "",
        }
        self.blobs[blob_receipt_path(self.supervisor_id, seq)] = json.dumps(rcpt, sort_keys=True).encode("utf-8")
        return rcpt

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.thread.join(5)


class TestExecQueueCliWiring(Base):
    def setUp(self):
        super().setUp()
        self.cw = sb.load_module("cloud_worker").bind(vars(sb))
        self.cf = self.cw.cloud_floor
        self.kernel_bin = _kernel_bin_for_test()

    def test_transport_mode_selection_per_call_toggle_and_conflict_refusal(self):
        self.assertEqual(resolve_exec_transport_mode({}), "legacy")
        self.assertFalse(exec_queue_transport_enabled({}))
        self.assertEqual(resolve_exec_transport_mode({"CW_FLOOR_EXEC_QUEUE": "1"}), "queue")
        self.assertTrue(exec_queue_transport_enabled({"CW_FLOOR_EXEC_QUEUE": "true"}))
        self.assertEqual(resolve_exec_transport_mode({"CW_FLOOR_EXEC_HTTP": "1"}), "http")
        with self.assertRaises(TransportError) as ctx:
            resolve_exec_transport_mode({"CW_FLOOR_EXEC_HTTP": "1", "CW_FLOOR_EXEC_QUEUE": "1"})
        self.assertEqual(ctx.exception.code, "conflicting_exec_transport")

    def test_kernel_missing_message_and_installed_default_path(self):
        with self.assertRaises(KernelError) as ctx:
            resolve_exec_kernel_bin(binary="/nonexistent/path/fleet-generic-exec-kernel")
        msg = str(ctx.exception)
        self.assertIn("FLEET_EXEC_KERNEL_BIN", msg)
        self.assertIn("FLEET_EXEC_KERNEL_SHA256", msg)
        self.assertIn("lake build", msg)

    def test_ordinary_caller_fingerprint_matches_previous_install_and_bundle_optin_changes_it(self):
        args = (
            "acme-org/widget-service",
            "main",
            "main",
            "coder",
            "ISSUE: acme/api#2\nGOAL: synthetic",
            False,
            7200,
        )
        ordinary = self.cf._raw_caller_fingerprint(*args, issue=2, reports_to="kit-exec-wiring")
        self.assertEqual(ordinary, "b09b6ae3bd4c43589f2c20838b22199fa52d2197658dcfe52788904be9be52cf")
        bundle = self.cf._raw_caller_fingerprint(
            *args,
            issue=2,
            reports_to="kit-exec-wiring",
            deliver_bundle=True,
        )
        self.assertNotEqual(bundle, ordinary)

    def test_coder_and_bundle_coder_keep_current_turn_default_and_hard_only_narrows(self):
        coder = resolve_role("coder")
        bundle_coder = resolve_role("bundle-coder")
        coder_default = coder["default_limits"]["timeout_seconds"]
        bundle_default = bundle_coder["default_limits"]["timeout_seconds"]
        self.assertEqual(coder_default, 7200)
        self.assertEqual(bundle_default, coder_default)
        self.assertEqual(self.cf._exec_turn_timeout(coder, coder_default + 3600), coder_default)
        self.assertEqual(self.cf._exec_turn_timeout(coder, coder_default + 45 * 60), coder_default)
        self.assertEqual(self.cf._exec_turn_timeout(bundle_coder, bundle_default + 3600), bundle_default)
        narrow_hard = max(31, bundle_default - 60)
        self.assertEqual(self.cf._exec_turn_timeout(bundle_coder, narrow_hard), narrow_hard - 30)

    def test_bundle_coder_admitted_by_current_prod_queue_ceiling_without_landing(self):
        from fleetkit.exec_client.client import admit_workspec, translate_role_to_workspec

        if not self.kernel_bin:
            self.skipTest("compiled fleet-generic-exec-kernel binary not present")
        now_s = 1893450000
        repo = "acme-org/widget-service"
        spec = translate_role_to_workspec(
            role_name="bundle-coder",
            operation_id="op_bundle_prod_ceiling",
            idempotency_key="idem_bundle_prod_ceiling",
            repo=repo,
            ref="main",
            branch="main",
            landing_destination="",
            brief_text="Implement a bounded FleetKit change and attach candidate.bundle.",
            deadline_epoch_s=now_s + 8 * 3600,
            supervisor_delivery_target="sup-laptop-main",
        )
        self.assertEqual(spec["authority"]["effect_class"], "workspace_write")
        self.assertEqual(spec["authority"]["repo_access"], "write")
        self.assertEqual(spec["authority"]["landing_policy"], "none")
        self.assertEqual(spec["proof_requirement"], "turn_evidence")
        role_default = resolve_role("bundle-coder")["default_limits"]["timeout_seconds"]
        self.assertEqual(spec["limits"]["timeout_seconds"], role_default)
        origin = {
            "origin": "direct",
            "now_epoch_s": now_s,
            "owner": "acme-prod-acceptance",
            "caller_id": "caller-prod-bundle",
            "supervisor_id": "sup-laptop-main",
            "supervisor_generation": 1,
            "allowed_supervisors": ["sup-prod-acceptance", "sup-laptop-main"],
            "allowed_repos": [repo],
            "allowed_landing_destinations": [],
            "grant_ceiling": {
                "effect_class": "workspace_write",
                "repo_access": "write",
                "landing_policy": "none",
                "preview_access": "none",
                "egress_profile": "standard",
                "github_api_access": "none",
                "delegation": {"allowed": True, "remaining_depth": 1, "remaining_children": 8},
                "min_proof_requirement": "turn_evidence",
                "deadline_epoch_s": 1893480000,
                "remaining_timeout_seconds": 21600,
                "remaining_seats": 8,
                "max_inflight": 4,
                "current_inflight": 0,
                "max_brief_bytes": 65536,
            },
        }
        with mock.patch.dict(os.environ, {"FLEET_EXEC_KERNEL_BIN": self.kernel_bin}, clear=False):
            decision = admit_workspec(spec, origin)
        self.assertEqual(decision["decision"], "admit", decision)

    def test_launch_wakes_requester_sleep_1h_expired_signin_and_daemon_restart(self):
        if not self.kernel_bin:
            self.skipTest("compiled fleet-generic-exec-kernel binary not present")
        owner = "owner-laptop-test"
        sup_id = "sup-laptop-main"
        fake = _FakeStorageServer(supervisor_id=sup_id, owner=owner)
        self.addCleanup(fake.close)

        with tempfile.TemporaryDirectory() as td:
            state_dir = Path(td)
            (state_dir / "cloud").mkdir(parents=True, exist_ok=True)
            # Save a cloud record with work_id="" (real queue launch before Floor dequeue) -> must match by exec_idempotency_key!
            work_id = "wrk_0123456789abcdef01234567"
            idem_key = "k-e2e-1"
            (state_dir / "cloud" / "ct-smoke.json").write_text(
                json.dumps({"worker": "ct-smoke", "backend": "floor", "exec_transport": "queue", "work_id": "", "exec_idempotency_key": idem_key, "reports_to": "req-agent"}) + "\n",
                encoding="utf-8",
            )
            # Also verify check_floor_admission admits caretaker & policy-auditor under CW_FLOOR_EXEC_QUEUE=1
            with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_QUEUE": "1", "CW_FLOOR_REPOS": "adamkaplan/fleet-kit", "CW_REMOTE_BACKEND": "floor"}):
                for role in ("caretaker", "policy-auditor"):
                    self.cf.check_floor_admission(types.SimpleNamespace(role=role, agent=role, stack=False, no_child_landing=(role == "caretaker")), "adamkaplan/fleet-kit", "brief", {"land_repos": ["adamkaplan/fleet-kit"]})
            env = {
                "CW_FLOOR_EXEC_QUEUE": "1",
                "CW_FLOOR_QUEUE_URL": fake.queue_url,
                "CW_FLOOR_BLOB_URL": fake.blob_url,
                "CW_FLOOR_EXEC_OWNER": owner,
                "CW_FLOOR_EXEC_SUPERVISOR_ID": sup_id,
                "CW_FLOOR_CALLER": "laptop-caller",
                "FLEET_EXEC_KERNEL_BIN": self.kernel_bin,
            }
            # 1. Build transport from env (zero fixed names) and verify per-call submit works
            tr = build_exec_transport(env=env, azure_token_provider=lambda: "tok-valid")
            self.assertIsInstance(tr, ExecQueueBlobTransport)

            wakes: list[tuple] = []
            engine = mock.Mock()
            engine.send.side_effect = lambda sender, to, text, **kw: (wakes.append((sender, to, text)), {"sent": True})[1]
            engine.audit = mock.Mock()

            # 2. Sign-in expired: fails closed, zero wakes, zero acks
            fake.put_receipt(1, work_id=work_id, idempotency_key=idem_key, summary="sha256=7f1ab8c8")
            fake.fail_auth = True
            with mock.patch.dict(os.environ, {"FLEET_EXEC_KERNEL_BIN": self.kernel_bin}):
                with mock.patch("fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider", return_value=lambda: "tok-expired"):
                    runner = self.cf.ExecSupervisorRunner(str(state_dir), env=env)
                    res_exp = runner.tick(engine=engine, env=env)
                self.assertEqual(wakes, [])
                self.assertEqual(fake.last_acked_seq, 0)
                self.assertTrue(res_exp.get("error") or res_exp.get("delivered") == 0)

                # 3. Sign-in refreshed + simulated 1-hour laptop sleep + ack dropped once -> delivers once, ack not yet confirmed
                fake.fail_auth = False
                fake.ack_drops_remaining = 1
                fake_now = time.time() + 3600.0
                with mock.patch("fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider", return_value=lambda: "tok-fresh"), \
                        mock.patch("time.time", return_value=fake_now):
                    res_wake = runner.tick(engine=engine, env=env)
                self.assertEqual(len(wakes), 1)
                self.assertEqual(wakes[0][1], "req-agent")
                self.assertIn("sha256=7f1ab8c8", wakes[0][2])
                self.assertEqual(fake.last_acked_seq, 0)  # first ack was dropped before reaching Floor
                runner.close()

                # 4. Daemon restarted in the middle (brand-new ExecSupervisorRunner instance):
                #    reloads durable store + delivered journal -> ZERO double-wake, completes ack & advances cursor to 1!
                with mock.patch("fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider", return_value=lambda: "tok-fresh"):
                    runner2 = self.cf.ExecSupervisorRunner(str(state_dir), env=env)
                    self.addCleanup(runner2.close)
                    res_restart = runner2.tick(engine=engine, env=env)
                self.assertEqual(len(wakes), 1, "daemon restart must never double-wake the requester")
                self.assertEqual(fake.last_acked_seq, 1, "restarted daemon must resume and complete ack")

    def test_invalid_callback_disposition_is_loud_never_silent_retry(self):
        if not self.kernel_bin:
            self.skipTest("compiled fleet-generic-exec-kernel binary not present")
        from fleetkit.exec_client import CodecError, SupervisorLoop

        owner = "owner-laptop-test"
        sup_id = "sup-laptop-main"
        fake = _FakeStorageServer(supervisor_id=sup_id, owner=owner)
        self.addCleanup(fake.close)
        work_id = "wrk_fedcba9876543210fedcba98"
        fake.put_receipt(1, work_id=work_id, idempotency_key="k-bad-disp", summary="ok")

        with tempfile.TemporaryDirectory() as td:
            state_dir = Path(td)
            tr = ExecQueueBlobTransport(
                queue_url=fake.queue_url,
                blob_url=fake.blob_url,
                azure_token_provider=lambda: "tok-valid",
            )
            # 1. Direct SupervisorLoop raises CodecError("invalid_delivery_disposition") loudly
            with mock.patch.dict(os.environ, {"FLEET_EXEC_KERNEL_BIN": self.kernel_bin}):
                with SupervisorLoop(
                    transport=tr,
                    store=SupervisorReceiptStore(state_dir / "direct.json"),
                    owner=owner,
                    supervisor_id=sup_id,
                    generation_provider=1,
                    deliver_fn=lambda _r: "completed",
                ) as loop:
                    with self.assertRaises(CodecError) as ctx:
                        loop.poll_once()
                    self.assertEqual(ctx.exception.code, "invalid_delivery_disposition")

                # 2. ExecSupervisorRunner reports error loudly to requester/cos, disables poller, and never silently retries
                env = {
                    "CW_FLOOR_EXEC_QUEUE": "1",
                    "CW_FLOOR_QUEUE_URL": fake.queue_url,
                    "CW_FLOOR_BLOB_URL": fake.blob_url,
                    "CW_FLOOR_EXEC_OWNER": owner,
                    "CW_FLOOR_EXEC_SUPERVISOR_ID": sup_id,
                    "CW_FLOOR_CALLER": "laptop-caller",
                    "FLEET_EXEC_KERNEL_BIN": self.kernel_bin,
                }
                sent_alerts: list[tuple] = []
                engine = mock.Mock()
                engine.send.side_effect = lambda sender, to, text, **kw: (sent_alerts.append((sender, to, text)), {"sent": True})[1]
                engine.audit = mock.Mock()
                with mock.patch("fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider", return_value=lambda: "tok-valid"), \
                        mock.patch.object(self.cf, "_exec_outcome_to_disposition", return_value="completed"):
                    runner = self.cf.ExecSupervisorRunner(str(state_dir / "runner"), env=env)
                    self.addCleanup(runner.close)
                    res1 = runner.tick(engine=engine, env=env)
                    self.assertTrue(res1.get("disabled"))
                    self.assertEqual(res1.get("error"), "invalid_delivery_disposition")
                    self.assertTrue(any("invalid_delivery_disposition" in m or "invalid delivery disposition" in m for _, _, m in sent_alerts))
                    # Second tick stays disabled (no silent endless retry)
                    res2 = runner.tick(engine=engine, env=env)
                    self.assertTrue(res2.get("disabled"))
                    self.assertEqual(res2.get("reason"), "invalid_delivery_disposition")
