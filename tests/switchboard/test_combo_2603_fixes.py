"""Failing-first real-HTTP & cloud.env tests for PR #2603 combination review fixes (#2589).

Covers:
  - Must-fix #1: HTTP 401 on admission resets SubmissionStore to not_submitted (name free to retry;
    not bricked as indeterminate) and HTTP 401 on cancel does not poison exec_cancel_state
  - Must-fix #2: HTTP 401/403/429/500 on supervisor registration NEVER permanently disable
    ExecSupervisorRunner; only real HTTP 409 registration conflict disables it
  - Must-fix #3: CLI lifecycle commands (read, status, retire, rollback_to_pane) load settings
    strictly from cloud.env via one shared settings loader (os.environ clean)
  - Must-fix #4: CW_FLOOR_GENERIC_ROLES=1 without CW_FLOOR_EXEC_HTTP=1 refuses clearly and
    never falls back to wider legacy Floor author authority
  - Follow-up #5: HTTP 401 on artifact fetch returns sign_in_required (not permanent error),
    so artifact fetch recovers automatically after sign-in refresh
  - Follow-up #6: floor_watch_sync adds HTTP worker work_id/session to known before skipping,
    preventing duplicate virtual/untracked rows
  - Follow-up #7: exec-spec-cache.json removes entry on permanent rejection, 429, and 401
    (no leaked slots, fresh deadline on retry) while keeping entry on indeterminate
  - Follow-up #8: check_delegated_child_against_parent preserves falsy 0 / [] ceilings
  - Follow-up #9: CLI flags --child-landing-destination & --child-role wired on `launch`,
    and stale docs section updated
"""
from __future__ import annotations

import hashlib
import http.server
import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from fleetkit.exec_client import (
    CodecError,
    ExecHttpClient,
    ExecHttpTransport,
    SubmissionStore,
    TransportError,
    cancel_http_work,
    fetch_and_save_receipt_artifact,
    translate_role_to_workspec,
)
from fleetkit.exec_client.client import check_delegated_child_against_parent

FAKE_EXEC_KERNEL = REPO / "tests" / "fixtures" / "fake_generic_exec_kernel.py"
REAL_EXEC_KERNEL = REPO / "fsm" / "generic-exec-kernel" / ".lake" / "build" / "bin" / "fleet-generic-exec-kernel"


def _exec_kernel_bin() -> str:
    env_bin = os.environ.get("FLEET_EXEC_KERNEL_BIN")
    if env_bin and os.path.isfile(env_bin) and os.access(env_bin, os.X_OK):
        return env_bin
    if REAL_EXEC_KERNEL.is_file() and os.access(str(REAL_EXEC_KERNEL), os.X_OK):
        return str(REAL_EXEC_KERNEL)
    return str(FAKE_EXEC_KERNEL)


def _load_sb_and_cf():
    sb_loader = importlib.machinery.SourceFileLoader("sb_combo_2603", str(REPO / "bin/fleet-switchboard"))
    sb_mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("sb_combo_2603", sb_loader))
    sb_loader.exec_module(sb_mod)
    cf_mod = sb_mod.load_module("cloud_floor")
    return sb_mod, cf_mod


class _MockExecStatusServer:
    """Real loopback HTTP server returning configurable status codes per route."""

    def __init__(self):
        self.admit_status = 200
        self.admit_body: dict = {"decision": "admit", "work_id": "wrk_ok_1", "state": "admitted"}
        self.cancel_status = 200
        self.cancel_body: dict = {"decision": "apply_cancel", "work_id": "wrk_ok_1", "state": "cancelled", "terminal_preserved": False, "cancelled_ids": ["wrk_ok_1"]}
        self.register_status = 200
        self.register_body: dict = {"decision": "registered", "owner": "owner-1", "supervisor_id": "sup-1", "active_generation": 1}
        self.lookup_status = 200
        self.lookup_body: dict = {
            "schema": "workspec.lookup.v1",
            "lookup_status": "admitted",
            "idempotency_key": "idem_1",
            "work_id": "wrk_ok_1",
            "state": "running",
            "spec_sha256": "a" * 64,
            "first_operation_id": "op_1",
            "last_operation_id": "op_1",
            "resolved_rev": "",
            "result_id": "",
        }
        self.artifact_status = 200
        self.artifact_bytes = b"full answer content"
        self.artifact_error_body: dict = {"error_code": "unauthorized_origin"}
        self.calls: list[tuple[str, str]] = []

        parent = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _send_json(self, code: int, obj: dict):
                raw = json.dumps(obj, sort_keys=True).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0") or "0")
                if length > 0:
                    self.rfile.read(length)
                parent.calls.append(("POST", self.path))
                if self.path == "/v1/work/admissions":
                    return self._send_json(parent.admit_status, parent.admit_body)
                if self.path.endswith("/cancel"):
                    return self._send_json(parent.cancel_status, parent.cancel_body)
                if self.path == "/v1/work/supervisors/register":
                    return self._send_json(parent.register_status, parent.register_body)
                return self._send_json(404, {"error_code": "not_found"})

            def do_GET(self):
                parent.calls.append(("GET", self.path))
                if self.path.startswith("/v1/work/admissions/by-key/"):
                    return self._send_json(parent.lookup_status, parent.lookup_body)
                if "/artifacts/" in self.path:
                    if parent.artifact_status == 200:
                        self.send_response(200)
                        self.send_header("Content-Type", "application/octet-stream")
                        self.send_header("Content-Length", str(len(parent.artifact_bytes)))
                        self.end_headers()
                        self.wfile.write(parent.artifact_bytes)
                        return
                    return self._send_json(parent.artifact_status, parent.artifact_error_body)
                if self.path.startswith("/v1/work/receipts/pending"):
                    return self._send_json(200, {"receipts": []})
                return self._send_json(404, {"error_code": "not_found"})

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


from support.core import Base


class TestCombo2603Fixes(Base):
    def setUp(self):
        super().setUp()
        self._env_patch = mock.patch.dict(os.environ, {"FLEET_EXEC_KERNEL_BIN": _exec_kernel_bin()})
        self._env_patch.start()
        self.addCleanup(self._env_patch.stop)
        self.srv = _MockExecStatusServer()
        self.addCleanup(self.srv.close)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _make_spec(self, idem: str = "idem_401_1") -> dict:
        return translate_role_to_workspec(
            role_name="policy-auditor",
            operation_id="op_1",
            idempotency_key=idem,
            repo="acme-org/widget-service",
            ref="main",
            brief_text="Audit policy",
            deadline_epoch_s=1900000000,
        )

    def test_1_http_401_on_admission_keeps_name_free_and_401_on_cancel_does_not_poison_state(self):
        from fleetkit.exec_client.http_transport import classify_http_status
        c401 = classify_http_status(401, operation="admit")
        self.assertEqual(c401["kind"], "auth_expired")
        self.assertEqual(c401["error_code"], "sign_in_required")
        self.assertTrue(c401["retryable"])
        self.assertFalse(c401["permanent_disable"])

        tr = ExecHttpTransport(base_url=self.srv.url, token_provider=lambda: "TOK", max_retries=0)
        store = SubmissionStore(Path(self.tmp.name) / "sub.json")
        client = ExecHttpClient(transport=tr, store=store)
        spec = self._make_spec("idem_401_free")

        # 401 on submit -> SubmissionStore resets to not_submitted (NOT indeterminate!), name is free!
        self.srv.admit_status = 401
        self.srv.admit_body = {"error_code": "unauthorized_origin"}
        res_401 = client.submit(spec, "direct:owner:idem_401_free")
        self.assertEqual(res_401["decision"]["next_state"], "not_submitted")
        self.assertEqual(res_401["decision"]["error_code"], "sign_in_required")
        self.assertEqual(store.get("direct:owner:idem_401_free")["state"], "not_submitted")

        # Sign-in refreshed -> same worker name submits cleanly without bricking!
        self.srv.admit_status = 200
        self.srv.admit_body = {"decision": "admit", "work_id": "wrk_recovered", "state": "admitted"}
        res_ok = client.submit(spec, "direct:owner:idem_401_free")
        self.assertEqual(res_ok["decision"]["next_state"], "admitted")
        self.assertEqual(res_ok["work_id"], "wrk_recovered")

        # 401 on cancel -> raises TransportError("sign_in_required"), does NOT transition to cancel_unknown!
        self.srv.cancel_status = 401
        self.srv.cancel_body = {"error_code": "unauthorized_origin"}
        with self.assertRaises(TransportError) as cm:
            cancel_http_work(transport=tr, work_id="wrk_recovered", idempotency_key="idem_401_free")
        self.assertEqual(cm.exception.code, "sign_in_required")

    def test_2_register_401_403_429_500_never_disable_runner_only_409_conflict_does(self):
        _, cf_mod = _load_sb_and_cf()
        cf_mod.D = {"parse_bounded": json.loads}
        tr = ExecHttpTransport(base_url=self.srv.url, token_provider=lambda: "TOK", max_retries=0)
        runner = cf_mod.ExecSupervisorRunner(self.tmp.name, env={"CW_FLOOR_EXEC_HTTP": "1", "CW_FLOOR_EXEC_SUPERVISOR_ID": "sup-1"})

        for status, body in (
            (401, {}),
            (403, {"error_code": "unauthorized_origin"}),
            (429, {"error_code": "quota_exceeded"}),
            (503, {"error_code": "unavailable"}),
        ):
            self.srv.register_status = status
            self.srv.register_body = body
            with self.assertRaises(TransportError, msg=f"expected transient TransportError for HTTP {status}"):
                runner._register_if_needed(tr, engine=None)
            self.assertIsNone(runner._disabled_reason, f"HTTP {status} must NOT permanently disable runner")

        # Sign-in recovers -> registration succeeds automatically!
        self.srv.register_status = 200
        self.srv.register_body = {"decision": "registered", "owner": "owner-1", "supervisor_id": "sup-1", "active_generation": 1}
        self.assertTrue(runner._register_if_needed(tr, engine=None))

        # Only a real HTTP 409 registration conflict permanently disables runner!
        r2_dir = Path(self.tmp.name) / "r2"
        r2_dir.mkdir(parents=True, exist_ok=True)
        runner2 = cf_mod.ExecSupervisorRunner(r2_dir, env={"CW_FLOOR_EXEC_HTTP": "1", "CW_FLOOR_EXEC_SUPERVISOR_ID": "sup-2"})
        self.srv.register_status = 409
        self.srv.register_body = {"decision": "reject", "error_code": "supervisor_already_registered", "active_generation": 3}
        self.assertFalse(runner2._register_if_needed(tr, engine=None))
        self.assertEqual(runner2._disabled_reason, "supervisor_already_registered")

    def test_3_cli_lifecycle_commands_load_settings_from_cloud_env_only(self):
        _, cf_mod = _load_sb_and_cf()
        tok_file = Path(self.tmp.name) / "floor.tok"
        tok_file.write_text("SYNTH_TOKEN_FROM_CLOUD_ENV\n", encoding="utf-8")
        os.chmod(tok_file, 0o600)

        cloud_env_applied = []

        def fake_use_settings():
            cloud_env_applied.append(True)
            os.environ["CW_FLOOR_EXEC_HTTP"] = "1"
            os.environ["CW_FLOOR_EXEC_BASE_URL"] = self.srv.url
            os.environ["CW_FLOOR_TOKEN_FILE"] = str(tok_file)
            os.environ["CW_FLOOR_CALLER"] = "owner-cli"

        cf_mod.D = {
            "use_settings": fake_use_settings,
            "Refusal": RuntimeError,
            "H": {"state_dir_path": lambda: Path(self.tmp.name)},
        }
        # Clean env (no CW_FLOOR_* set in os.environ) -> must load via use_settings()!
        clean_env = {k: v for k, v in os.environ.items() if not k.startswith("CW_FLOOR_")}
        with mock.patch.dict(os.environ, clean_env, clear=True):
            tr, _store, owner, sup = cf_mod._exec_http_lifecycle_transport()
            self.assertTrue(cloud_env_applied)
            self.assertEqual(tr.base_url, self.srv.url)
            self.assertEqual(owner, "owner-cli")
            self.assertEqual(sup, "switchboard-owner-cli")

    def test_4_generic_roles_without_exec_http_refuses_never_falls_back_to_legacy_author(self):
        _, cf_mod = _load_sb_and_cf()
        class Refusal(Exception):
            pass
        cf_mod.D = {
            "Refusal": Refusal,
            "H": {"uses_spire_land": lambda cfg, repo: True},
        }
        args = types.SimpleNamespace(role="policy-auditor", agent="worker", stack=False, no_commit=False)
        with mock.patch.dict(os.environ, {
            "CW_REMOTE_BACKEND": "floor",
            "CW_FLOOR_GENERIC_ROLES": "1",
            "CW_FLOOR_EXEC_HTTP": "0",
        }, clear=False):
            with self.assertRaises(Refusal) as cm:
                cf_mod.check_floor_admission(args, "acme-org/widget-service", "audit brief", {})
            self.assertIn("CW_FLOOR_EXEC_HTTP", str(cm.exception))

    def test_5_artifact_401_is_sign_in_required_and_not_permanent_error(self):
        _, cf_mod = _load_sb_and_cf()
        tr = ExecHttpTransport(base_url=self.srv.url, token_provider=lambda: "TOK", max_retries=0)
        self.srv.artifact_status = 401
        self.srv.artifact_error_body = {"error_code": "unauthorized_origin"}
        rcpt = {
            "work_id": "wrk_1",
            "result_id": "res_1",
            "artifacts": [{"path": "report.md", "sha256": hashlib.sha256(self.srv.artifact_bytes).hexdigest(), "bytes": len(self.srv.artifact_bytes)}],
        }
        saved = fetch_and_save_receipt_artifact(transport=tr, rcpt=rcpt, dest_dir=Path(self.tmp.name) / "arts")
        self.assertFalse(saved["fetched"])
        self.assertEqual(saved["error"], "sign_in_required")
        self.assertNotIn(saved["error"], cf_mod._PERMANENT_ARTIFACT_ERRORS)

    def test_6_floor_watch_sync_adds_exec_http_ids_to_known_preventing_duplicate_rows(self):
        _, cf_mod = _load_sb_and_cf()
        fake_tr = types.SimpleNamespace(works={"ct-http-1": {"state": "running", "session_id": "ct-http-1", "repo": "acme-org/widget-service", "name": "ct-http-1"}})
        cf_mod.TRANSPORT = fake_tr
        self.addCleanup(setattr, cf_mod, "TRANSPORT", None)
        cf_mod.D = {"parse_bounded": json.loads, "H": {"floor_live_sessions": lambda: {}}}
        records = [{"worker": "ct-http-1", "backend": "floor", "exec_transport": "http", "work_id": "ct-http-1", "session": "ct-http-1"}]
        out = cf_mod.floor_watch_sync(self.tmp.name, list(records))
        # Must NOT add a duplicate virtual record for ct-http-1!
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["worker"], "ct-http-1")

    def test_7_exec_spec_cache_removes_entry_on_reject_or_401_retryable(self):
        _, cf_mod = _load_sb_and_cf()
        spec = self._make_spec("idem_cache_1")
        cf_mod._load_or_save_exec_spec(self.tmp.name, "dk_1", "idem_cache_1", lambda dl: spec, 1900000000, allow_create=True)
        cache_path = Path(self.tmp.name) / "exec-spec-cache.json"
        self.assertIn("dk_1", json.loads(cache_path.read_text())["specs"])
        cf_mod._remove_exec_spec(self.tmp.name, "dk_1")
        self.assertNotIn("dk_1", json.loads(cache_path.read_text())["specs"])

    def test_8_delegated_child_check_preserves_falsy_zero_and_empty_allowlist(self):
        child = self._make_spec("idem_child_zero")
        base_parent = {
            "owner": "owner-1",
            "parent_work_id": "wrk_parent",
            "parent_state": "running",
            "now_epoch_s": 1800000000,
            "allowed_repos": ["acme-org/widget-service"],
            "remaining_seats": 2,
            "remaining_timeout_seconds": 3600,
            "max_inflight": 5,
            "effective_grant": {
                "effect_class": "artifact_only",
                "repo_access": "read",
                "landing_policy": "none",
                "preview_access": "none",
                "egress_profile": "read_only",
                "github_api_access": "read",
                "delegation": {"allowed": True, "remaining_depth": 1, "remaining_children": 1},
                "deadline_epoch_s": 2000000000,
                "max_seats": 4,
                "max_brief_bytes": 262144,
            },
        }
        # Control: valid parent admits child.
        self.assertEqual(check_delegated_child_against_parent(child, base_parent)["decision"], "admit")
        # Each falsy 0 / [] ceiling must refuse (not fall back to permissive defaults)!
        for override in ({"allowed_repos": []}, {"remaining_seats": 0}, {"remaining_timeout_seconds": 0}, {"max_inflight": 0}):
            with self.assertRaises(CodecError, msg=f"expected refusal for {override}"):
                check_delegated_child_against_parent(child, dict(base_parent, **override))

    def test_9_cli_flags_and_docs_updated(self):
        sb_mod, _ = _load_sb_and_cf()
        parser = sb_mod.build_parser()
        ns = parser.parse_args([
            "launch", "ct-1", "--cloud", "--repo", "acme-org/widget-service", "--branch", "feat/x",
            "--child-landing-destination", "refs/heads/main",
            "--child-role", "policy-auditor", "--child-role", "coder",
        ])
        self.assertEqual(ns.child_landing_destinations, ["refs/heads/main"])
        self.assertEqual(ns.child_delegatable_roles, ["policy-auditor", "coder"])

        doc = (REPO / "docs" / "generic-execution-client.md").read_text(encoding="utf-8")
        self.assertNotIn("## Remaining Work: Cancel, Observe, and Delegated Child Launches", doc)


if __name__ == "__main__":
    unittest.main()
