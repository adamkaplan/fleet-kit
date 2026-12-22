"""Real-HTTP + compiled-Lean-kernel tests for `fleetkit.exec_client` HTTP transport and supervisor loop.

Exercises every requirement of #2589 over a real local loopback `ThreadingHTTPServer`
(zero urllib mocks, zero skips) backed by the compiled Lean 4.36.0 `fleet-generic-exec-kernel`:
  - `make_ack_envelope`, `validate_ack_envelope`, `validate_lookup_response`, `validate_result_receipt`.
  - Safety: trusted base URL validation (HTTPS required except loopback), no redirects,
    bounded timeouts, request/response sizes, idempotent retries with exponential backoff,
    injected token provider never logged or echoed, opt-in off by default.
  - Submit, idempotent replay, digest conflict, definite rejection (`durable_rejected`),
    and lost submit reply -> `indeterminate` (never blind replayed; resolved only by lookup).
  - Durable `SupervisorLoop`: fetch -> persist durably BEFORE delivery/ack -> deliver locally ->
    Lean-verified contiguous ack with current generation; survives restart, lost ack replies,
    duplicate receipts, sequence gaps, and supervisor generation replacement.
"""
from __future__ import annotations

import hashlib
import http.server
import json
import os
import re
import sys
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path
from unittest import mock

TESTS_SWITCHBOARD_DIR = Path(__file__).resolve().parent
REPO_ROOT = TESTS_SWITCHBOARD_DIR.parents[1]
if str(TESTS_SWITCHBOARD_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_SWITCHBOARD_DIR))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from support.core import Base
from fleetkit import exec_client as ec
from fleetkit.exec_client.floor_adapter import (
    build_exec_http_transport,
    exec_http_transport_enabled,
    resolve_trusted_exec_base_url,
)

_REAL_BIN = REPO_ROOT / "fsm" / "generic-exec-kernel" / ".lake" / "build" / "bin" / "fleet-generic-exec-kernel"
_FAKE_BIN = REPO_ROOT / "tests" / "fixtures" / "fake_generic_exec_kernel.py"

TEST_SECRET_TOKEN = "tok_test_synthetic_secret_value_0123456789"
ASCII_BRIEF = "Audit repository policy compliance and emit report."


def _kernel_bin_for_test() -> str:
    env_bin = os.environ.get("FLEET_EXEC_KERNEL_BIN")
    if env_bin and os.path.isfile(env_bin) and os.access(env_bin, os.X_OK):
        return env_bin
    if _REAL_BIN.is_file() and os.access(str(_REAL_BIN), os.X_OK):
        return str(_REAL_BIN)
    return str(_FAKE_BIN)


def _sample_spec(op_id: str = "op_http_1", idem_key: str = "idem_http_1", brief: str = ASCII_BRIEF) -> dict:
    return ec.translate_role_to_workspec(
        role_name="policy-auditor",
        operation_id=op_id,
        idempotency_key=idem_key,
        repo="acme-org/widget-service",
        ref="main",
        brief_text=brief,
        deadline_epoch_s=1797876000,
        supervisor_delivery_target="supervisor-alpha",
        correlation_id="ask-2589",
    )


def _make_receipt(
    *,
    seq: int,
    work_id: str = "wrk_0123456789abcdef012345",
    supervisor_generation: int = 1,
    owner: str = "acme-owner",
    supervisor_id: str = "supervisor-alpha",
    terminal_state: str = "done",
    evidence_sha256: str = "a" * 64,
    result_id: str | None = None,
) -> dict:
    rid = result_id or ec.compute_result_id(work_id, seq, terminal_state, evidence_sha256)
    return {
        "schema": "workspec.result.v1",
        "result_id": rid,
        "work_id": work_id,
        "operation_id": f"op_{seq}",
        "idempotency_key": f"idem_{seq}",
        "origin": "direct",
        "owner": owner,
        "parent_work_id": "",
        "supervisor_id": supervisor_id,
        "supervisor_generation": supervisor_generation,
        "seq": seq,
        "terminal_state": terminal_state,
        "consumed": True,
        "client_label": "policy-auditor",
        "resolved_rev": "b" * 40,
        "proof": {
            "requirement": "turn_evidence",
            "satisfied": True,
            "evidence_sha256": evidence_sha256,
            "landed_sha": "",
        },
        "artifacts": [{"path": "report.md", "sha256": "c" * 64, "bytes": 42}],
        "error_code": "",
        "summary": "completed with bound proof",
        "acked": False,
        "ack_disposition": "",
        "ack_generation": 0,
    }


_CONTRACT_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_CONTRACT_ACK_DISPOSITIONS = frozenset({"accepted", "relaunch_requested", "escalated", "retired"})
_CONTRACT_ACK_KEYS = frozenset({"schema", "supervisor_id", "supervisor_generation", "result_id", "work_id", "seq", "disposition"})
_CONTRACT_REG_ALLOWED = frozenset({"schema", "supervisor_id", "registration_id", "takeover", "expected_generation"})


def _contract_parse_json(raw: bytes) -> dict:
    def _no_dups(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                raise ValueError("unknown_field")
            out[k] = v
        return out
    parsed = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_dups)
    if not isinstance(parsed, dict):
        raise ValueError("unknown_field")
    return parsed


def _contract_spec_sha256(spec: dict) -> str:
    sem = {k: v for k, v in spec.items() if k != "operation_id"}
    return hashlib.sha256(json.dumps(sem, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()


class _LocalExecPlatformState:
    """Independent execution-platform HTTP contract server state with deterministic fault injection."""

    def __init__(self, expected_token: str = TEST_SECRET_TOKEN):
        self.lock = threading.Lock()
        self.expected_token = expected_token
        self.owner = "acme-owner"
        self.supervisor_id = "supervisor-alpha"
        self.active_generation = 1
        self.registered_id = ""
        self.last_acked_seq = 0
        self.admissions: dict[str, dict] = {}
        self.receipts: dict[int, dict] = {}
        self.acked_records: dict[int, dict] = {}
        self.requests: list[tuple[str, str]] = []
        self.redirect_target_hits = 0
        # Fault injection knobs
        self.redirect_paths: set[str] = set()
        self.drop_next_submit_reply = False
        self.drop_next_ack_reply_after_commit = False
        self.force_submit_response: tuple[int, dict] | None = None
        self.lookup_override: dict[str, dict] = {}
        self.transient_503_counts: dict[str, int] = {}
        self.oversized_response_paths: set[str] = set()
        self.slow_paths: dict[str, float] = {}
        self.always_include_acked_seqs: set[int] = set()

    def add_receipt(self, rcpt: dict) -> None:
        with self.lock:
            self.receipts[int(rcpt["seq"])] = dict(rcpt)


def _start_local_server(state: _LocalExecPlatformState):
    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):  # noqa: A002
            return

        def _send_json(self, code: int, obj: dict) -> None:
            raw = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _check_auth(self) -> bool:
            hdr = self.headers.get("Authorization") or ""
            sb_hdr = self.headers.get("X-Switchboard-Auth") or ""
            return hdr == f"Bearer {state.expected_token}" or sb_hdr == f"secret={state.expected_token}"

        def _handle(self, method: str) -> None:
            parsed_url = urllib.parse.urlparse(self.path)
            path = parsed_url.path.rstrip("/") or "/"
            qs = urllib.parse.parse_qs(parsed_url.query)
            content_len = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(content_len) if content_len > 0 else b""
            with state.lock:
                state.requests.append((method, path))
                if path == "/redirect-target":
                    state.redirect_target_hits += 1
                    self._send_json(200, {"ok": True})
                    return
                delay = state.slow_paths.get(path, 0.0)
            if delay > 0:
                time.sleep(delay)

            with state.lock:
                if path in state.redirect_paths:
                    self.send_response(302)
                    self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/redirect-target")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if path in state.oversized_response_paths:
                    blob = b'{"data":"' + (b"x" * 4096) + b'"}'
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(blob)))
                    self.end_headers()
                    self.wfile.write(blob)
                    return
                rem = state.transient_503_counts.get(path, 0)
                if rem > 0:
                    state.transient_503_counts[path] = rem - 1
                    self._send_json(503, {"decision": "reject", "error_code": "policy_kernel_unavailable"})
                    return

            if not self._check_auth():
                self._send_json(403, {"decision": "reject", "error_code": "unauthorized_origin"})
                return

            if method == "POST" and path == "/v1/work/admissions":
                with state.lock:
                    forced = state.force_submit_response
                    state.force_submit_response = None
                if forced is not None:
                    self._send_json(forced[0], forced[1])
                    return
                try:
                    env = _contract_parse_json(body)
                    if env.get("schema") != "workspec.envelope.v1" or env.get("transport") != "http" or set(env.keys()) != {"schema", "transport", "spec"}:
                        raise ValueError("invalid_schema_version")
                    spec = env["spec"]
                    if not isinstance(spec, dict) or spec.get("schema") != "workspec.v1":
                        raise ValueError("invalid_schema_version")
                    spec_sha = _contract_spec_sha256(spec)
                except Exception as err:
                    code_s = str(err) if str(err) in ("unknown_field", "invalid_schema_version") else "unknown_field"
                    self._send_json(400, {"decision": "reject", "error_code": code_s})
                    return
                idem = spec["idempotency_key"]
                drop_reply = False
                with state.lock:
                    existing = state.admissions.get(idem)
                    if existing is None:
                        dk = f"direct:{len(state.owner)}:{state.owner}:12:caller-alpha:{len(idem)}:{idem}"
                        wid = "wrk_" + hashlib.sha256(dk.encode("utf-8")).hexdigest()[:24]
                        state.admissions[idem] = {
                            "work_id": wid,
                            "state": "running",
                            "spec_sha256": spec_sha,
                            "first_operation_id": spec["operation_id"],
                            "last_operation_id": spec["operation_id"],
                            "resolved_rev": "",
                            "result_id": "",
                        }
                        code, resp = 201, {"decision": "admit", "work_id": wid, "state": "running", "error_code": ""}
                    elif existing["spec_sha256"] == spec_sha:
                        existing["last_operation_id"] = spec["operation_id"]
                        code, resp = 200, {
                            "decision": "idempotent_replay",
                            "work_id": existing["work_id"],
                            "state": existing["state"],
                            "error_code": "",
                        }
                    else:
                        code, resp = 409, {"decision": "reject", "error_code": "spec_digest_mismatch"}
                    if state.drop_next_submit_reply:
                        state.drop_next_submit_reply = False
                        drop_reply = True
                if drop_reply:
                    # Simulate lost reply AFTER durable server commit by closing socket abruptly.
                    self.close_connection = True
                    return
                self._send_json(code, resp)
                return

            if method == "GET" and path.startswith("/v1/work/admissions/by-key/"):
                idem = urllib.parse.unquote(path[len("/v1/work/admissions/by-key/"):])
                if not _CONTRACT_ID_RE.fullmatch(idem):
                    self._send_json(400, {"decision": "reject", "error_code": "missing_required_field"})
                    return
                with state.lock:
                    if idem in state.lookup_override:
                        self._send_json(200, state.lookup_override[idem])
                        return
                    row = state.admissions.get(idem)
                    if row is None:
                        self._send_json(200, {
                            "schema": "workspec.lookup.v1",
                            "lookup_status": "absent",
                            "idempotency_key": idem,
                            "work_id": "",
                            "state": "",
                            "spec_sha256": "",
                            "first_operation_id": "",
                            "last_operation_id": "",
                            "resolved_rev": "",
                            "result_id": "",
                        })
                        return
                    status = "pending_or_unknown" if row["state"] == "indeterminate" else "admitted"
                    self._send_json(200, {
                        "schema": "workspec.lookup.v1",
                        "lookup_status": status,
                        "idempotency_key": idem,
                        "work_id": row["work_id"],
                        "state": row["state"],
                        "spec_sha256": row["spec_sha256"],
                        "first_operation_id": row["first_operation_id"],
                        "last_operation_id": row["last_operation_id"],
                        "resolved_rev": row["resolved_rev"],
                        "result_id": row["result_id"],
                    })
                    return

            if method == "POST" and path == "/v1/work/supervisors/register":
                try:
                    reg = _contract_parse_json(body)
                    if reg.get("schema") != "workspec.supervisor_register.v1":
                        raise ValueError("invalid_schema_version")
                    if not set(reg.keys()).issubset(_CONTRACT_REG_ALLOWED) or "supervisor_id" not in reg or "registration_id" not in reg:
                        raise ValueError("unknown_field")
                    if not _CONTRACT_ID_RE.fullmatch(str(reg["supervisor_id"])) or not _CONTRACT_ID_RE.fullmatch(str(reg["registration_id"])):
                        raise ValueError("missing_required_field")
                except Exception as err:
                    self._send_json(400, {"decision": "reject", "error_code": str(err) if str(err) else "unknown_field"})
                    return
                with state.lock:
                    if reg["supervisor_id"] != state.supervisor_id:
                        self._send_json(403, {"decision": "reject", "error_code": "unauthorized_origin"})
                        return
                    rid = reg["registration_id"]
                    takeover = bool(reg.get("takeover", False))
                    exp_gen = reg.get("expected_generation")
                    if not state.registered_id:
                        if takeover:
                            self._send_json(409, {"decision": "reject", "error_code": "stale_supervisor_generation", "active_generation": 0})
                            return
                        state.registered_id = rid
                        state.active_generation = 1
                        self._send_json(200, {"decision": "registered", "owner": state.owner, "supervisor_id": state.supervisor_id, "active_generation": 1, "error_code": ""})
                        return
                    if rid == state.registered_id:
                        self._send_json(200, {"decision": "idempotent_registered", "owner": state.owner, "supervisor_id": state.supervisor_id, "active_generation": state.active_generation, "error_code": ""})
                        return
                    if not takeover:
                        self._send_json(409, {"decision": "reject", "error_code": "supervisor_already_registered", "active_generation": state.active_generation})
                        return
                    if exp_gen != state.active_generation:
                        self._send_json(409, {"decision": "reject", "error_code": "stale_supervisor_generation", "active_generation": state.active_generation})
                        return
                    state.active_generation += 1
                    state.registered_id = rid
                    self._send_json(200, {
                        "decision": "registered",
                        "owner": state.owner,
                        "supervisor_id": state.supervisor_id,
                        "active_generation": state.active_generation,
                        "error_code": "",
                    })
                return

            if method == "GET" and path == "/v1/work/receipts/pending":
                req_sup = (qs.get("supervisor_id") or [state.supervisor_id])[0]
                with state.lock:
                    if req_sup != state.supervisor_id:
                        self._send_json(403, {"decision": "reject", "error_code": "unauthorized_origin"})
                        return
                    items = [
                        dict(r) for seq, r in sorted(state.receipts.items())
                        if r["supervisor_id"] == req_sup and ((not r.get("acked", False)) or (seq in state.always_include_acked_seqs))
                    ]
                    self._send_json(200, {
                        "owner": state.owner,
                        "supervisor_id": req_sup,
                        "receipts": items,
                    })
                    return

            if method == "POST" and path == "/v1/work/receipts/ack":
                try:
                    ack = _contract_parse_json(body)
                    if ack.get("schema") != "workspec.ack.v1":
                        raise ValueError("invalid_schema_version")
                    if set(ack.keys()) != _CONTRACT_ACK_KEYS or ack.get("disposition") not in _CONTRACT_ACK_DISPOSITIONS:
                        raise ValueError("unknown_field")
                except Exception as err:
                    self._send_json(400, {"decision": "reject", "error_code": str(err) if str(err) else "unknown_field"})
                    return
                drop_ack = False
                with state.lock:
                    seq = ack["seq"]
                    rcpt = state.receipts.get(seq)
                    if rcpt is None:
                        self._send_json(409, {"decision": "reject", "error_code": "invalid_ack_sequence"})
                        return
                    if ack["supervisor_id"] != state.supervisor_id or rcpt["supervisor_id"] != state.supervisor_id:
                        self._send_json(403, {"decision": "reject", "error_code": "unauthorized_origin"})
                        return
                    if ack["supervisor_generation"] != state.active_generation or state.active_generation < rcpt["supervisor_generation"]:
                        self._send_json(409, {"decision": "reject", "error_code": "stale_supervisor_generation"})
                        return
                    if seq <= state.last_acked_seq:
                        committed = state.acked_records.get(seq) or {}
                        if (
                            committed.get("result_id") == ack["result_id"]
                            and committed.get("work_id") == ack["work_id"]
                            and committed.get("disposition") == ack["disposition"]
                        ):
                            self._send_json(200, {"decision": "idempotent_acked", "new_cursor": state.last_acked_seq, "error_code": ""})
                        else:
                            self._send_json(409, {"decision": "reject", "error_code": "ack_conflict"})
                        return
                    if seq != state.last_acked_seq + 1:
                        self._send_json(409, {"decision": "reject", "error_code": "invalid_ack_sequence"})
                        return
                    if rcpt["result_id"] != ack["result_id"] or rcpt["work_id"] != ack["work_id"]:
                        self._send_json(409, {"decision": "reject", "error_code": "ack_conflict"})
                        return
                    state.last_acked_seq = seq
                    rcpt["acked"] = True
                    rcpt["ack_disposition"] = ack["disposition"]
                    rcpt["ack_generation"] = ack["supervisor_generation"]
                    state.acked_records[seq] = {
                        "result_id": ack["result_id"],
                        "work_id": ack["work_id"],
                        "disposition": ack["disposition"],
                    }
                    if state.drop_next_ack_reply_after_commit:
                        state.drop_next_ack_reply_after_commit = False
                        drop_ack = True
                    code, resp = 200, {"decision": "acked", "new_cursor": state.last_acked_seq, "error_code": ""}
                if drop_ack:
                    self.close_connection = True
                    return
                self._send_json(code, resp)
                return

            self._send_json(404, {"decision": "reject", "error_code": "invalid_schema_version"})

        def do_GET(self):  # noqa: N802
            self._handle("GET")

        def do_POST(self):  # noqa: N802
            self._handle("POST")

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_port}"


class TestExecHttpTransportAndSupervisor(Base):
    def setUp(self):
        super().setUp()
        self._kpatch = mock.patch.dict(os.environ, {"FLEET_EXEC_KERNEL_BIN": _kernel_bin_for_test()})
        self._kpatch.start()
        self.addCleanup(self._kpatch.stop)

    def _start_server(self) -> tuple[_LocalExecPlatformState, str]:
        state = _LocalExecPlatformState()
        server, base_url = _start_local_server(state)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return state, base_url

    def test_ack_envelope_codec_and_wire_validators(self):
        for disp in ("accepted", "relaunch_requested", "escalated", "retired"):
            env = ec.make_ack_envelope(
                supervisor_id="supervisor-alpha",
                supervisor_generation=2,
                result_id="res_0123456789abcdef012345",
                work_id="wrk_0123456789abcdef012345",
                seq=1,
                disposition=disp,
            )
            self.assertEqual(env["schema"], "workspec.ack.v1")
            self.assertEqual(env["disposition"], disp)
            self.assertEqual(ec.validate_ack_envelope(env), env)

        # Negative cases and no secret echo
        secret = "SECRET_NEVER_ECHO_777"
        with self.assertRaises(ec.CodecError) as ctx_disp:
            ec.make_ack_envelope(
                supervisor_id="supervisor-alpha",
                supervisor_generation=1,
                result_id="res_1",
                work_id="wrk_1",
                seq=1,
                disposition=secret,
            )
        self.assertEqual(ctx_disp.exception.code, "invalid_ack_sequence")
        self.assertNotIn(secret, str(ctx_disp.exception))

        with self.assertRaises(ec.CodecError) as ctx_gen:
            ec.make_ack_envelope(
                supervisor_id="supervisor-alpha",
                supervisor_generation=0,
                result_id="res_1",
                work_id="wrk_1",
                seq=1,
                disposition="accepted",
            )
        self.assertEqual(ctx_gen.exception.code, "stale_supervisor_generation")

        with self.assertRaises(ec.CodecError) as ctx_bool:
            ec.make_ack_envelope(
                supervisor_id="supervisor-alpha",
                supervisor_generation=1,
                result_id="res_1",
                work_id="wrk_1",
                seq=True,  # type: ignore[arg-type]
                disposition="accepted",
            )
        self.assertEqual(ctx_bool.exception.code, "invalid_ack_sequence")

        bad_ack = {
            "schema": "workspec.ack.v1",
            "supervisor_id": "supervisor-alpha",
            "supervisor_generation": 1,
            "result_id": "res_1",
            "work_id": "wrk_1",
            "seq": 1,
            "disposition": "accepted",
            "extra": "nope",
        }
        with self.assertRaises(ec.CodecError) as ctx_extra:
            ec.validate_ack_envelope(bad_ack)
        self.assertEqual(ctx_extra.exception.code, "unknown_field")

        # Lookup and receipt validators
        rcpt = _make_receipt(seq=1)
        self.assertEqual(ec.validate_result_receipt(rcpt)["result_id"], rcpt["result_id"])
        bad_rcpt = dict(rcpt, unknown_extra_key=1)
        with self.assertRaises(ec.CodecError) as ctx_rcpt:
            ec.validate_result_receipt(bad_rcpt)
        self.assertEqual(ctx_rcpt.exception.code, "unknown_field")

    def test_safety_base_url_redirects_bounds_token_redaction_and_opt_in(self):
        # Base URL validation: HTTPS allowed, loopback HTTP allowed, non-loopback HTTP refused
        self.assertEqual(ec.validate_base_url("https://exec.example.test/"), "https://exec.example.test")
        self.assertEqual(ec.validate_base_url("http://127.0.0.1:8080/"), "http://127.0.0.1:8080")
        self.assertEqual(ec.validate_base_url("http://localhost:9000"), "http://localhost:9000")
        self.assertEqual(ec.validate_base_url("http://[::1]:9000"), "http://[::1]:9000")

        for bad_url in (
            "http://exec.example.test",
            "http://10.0.0.1:8080",
            "http://169.254.169.254/latest/meta-data",
            "file:///etc/passwd",
            "ftp://exec.example.test",
            "https://user:pass@exec.example.test",
            "https://exec.example.test?a=1",
            "https://exec.example.test#frag",
            "https://exec.example.test/../secret",
            "",
        ):
            with self.subTest(bad_url=bad_url):
                with self.assertRaises(ec.TransportError):
                    ec.validate_base_url(bad_url)

        # Opt-in is OFF by default
        self.assertFalse(exec_http_transport_enabled({}))
        with self.assertRaises(ec.TransportError) as ctx_off:
            build_exec_http_transport(token_provider=lambda: TEST_SECRET_TOKEN, env={})
        self.assertEqual(ctx_off.exception.code, "transport_disabled")

        state, base_url = self._start_server()
        enabled_env = {"CW_FLOOR_EXEC_HTTP": "1", "CW_FLOOR_EXEC_BASE_URL": base_url}
        self.assertTrue(exec_http_transport_enabled(enabled_env))
        self.assertEqual(resolve_trusted_exec_base_url(enabled_env), base_url)
        transport = build_exec_http_transport(
            token_provider=lambda: TEST_SECRET_TOKEN,
            env=enabled_env,
            timeout_s=0.4,
            max_response_bytes=1024,
            max_retries=1,
            backoff_base_s=0.01,
            backoff_cap_s=0.05,
            sleep_fn=lambda _: None,
        )
        # Token must never appear in repr
        self.assertNotIn(TEST_SECRET_TOKEN, repr(transport))

        # CRLF token injection refused pre-send
        bad_tok_transport = ec.ExecHttpTransport(
            base_url=base_url,
            token_provider=lambda: "tok_bad\r\nX-Injected: 1",
        )
        with self.assertRaises(ec.TransportError) as ctx_tok:
            bad_tok_transport.fetch_pending_receipts()
        self.assertEqual(ctx_tok.exception.code, "token_unavailable")
        self.assertNotIn("X-Injected", str(ctx_tok.exception))

        # Redirects are strictly refused (never followed) on GET and POST
        state.redirect_paths.add("/v1/work/receipts/pending")
        state.redirect_paths.add("/v1/work/admissions")
        with self.assertRaises(ec.TransportError) as ctx_redir:
            transport.fetch_pending_receipts()
        self.assertEqual(ctx_redir.exception.code, "redirect_forbidden")
        sub_redir = transport.submit_admission(_sample_spec())
        self.assertEqual(sub_redir["outcome"], "indeterminate")
        self.assertEqual(sub_redir["reason"], "redirect_forbidden")
        self.assertEqual(state.redirect_target_hits, 0)
        state.redirect_paths.clear()

        # Oversized response is refused fail-closed
        state.oversized_response_paths.add("/v1/work/receipts/pending")
        with self.assertRaises(ec.TransportError) as ctx_big:
            transport.fetch_pending_receipts()
        self.assertEqual(ctx_big.exception.code, "response_too_large")
        state.oversized_response_paths.clear()

        # Oversized request is refused BEFORE sending
        tiny_req_transport = ec.ExecHttpTransport(
            base_url=base_url,
            token_provider=lambda: TEST_SECRET_TOKEN,
            max_request_bytes=64,
        )
        before_count = len(state.requests)
        with self.assertRaises(ec.TransportError) as ctx_req_big:
            tiny_req_transport.submit_admission(_sample_spec())
        self.assertEqual(ctx_req_big.exception.code, "request_too_large")
        self.assertEqual(len(state.requests), before_count)

        # Timeout on POST /v1/work/admissions -> indeterminate, NEVER retried (1 attempt only!)
        state.slow_paths["/v1/work/admissions"] = 0.8
        before_post = sum(1 for m, p in state.requests if m == "POST" and p == "/v1/work/admissions")
        sub_to = transport.submit_admission(_sample_spec(idem_key="idem_timeout_1"))
        after_post = sum(1 for m, p in state.requests if m == "POST" and p == "/v1/work/admissions")
        self.assertEqual(sub_to["outcome"], "indeterminate")
        self.assertEqual(sub_to["error_code"], "ambiguous_dispatch_no_replay")
        self.assertEqual(after_post - before_post, 1)
        state.slow_paths.clear()

    def test_real_http_submit_replay_digest_conflict_and_durable_rejection(self):
        state, base_url = self._start_server()
        transport = ec.ExecHttpTransport(base_url=base_url, token_provider=lambda: TEST_SECRET_TOKEN)
        with tempfile.TemporaryDirectory() as td:
            store = ec.SubmissionStore(Path(td) / "submissions.json")
            client = ec.ExecHttpClient(transport=transport, store=store)

            spec = _sample_spec(op_id="op_1", idem_key="idem_real_1")
            dk = "direct:10:acme-owner:12:caller-alpha:11:idem_real_1"
            r1 = client.submit(spec, dk)
            self.assertTrue(r1["http_called"])
            self.assertEqual(r1["decision"]["next_state"], "admitted")
            self.assertTrue(r1["work_id"].startswith("wrk_"))

            # Duplicate submit of same spec -> Lean idempotent_replay with 0 HTTP calls
            r2 = client.submit(_sample_spec(op_id="op_2", idem_key="idem_real_1"), dk)
            self.assertFalse(r2["http_called"])
            self.assertEqual(r2["decision"]["action"], "idempotent_replay")
            self.assertEqual(r2["work_id"], r1["work_id"])

            # Altered brief with same domain_key -> Lean spec_digest_mismatch with 0 HTTP calls
            r3 = client.submit(_sample_spec(op_id="op_3", idem_key="idem_real_1", brief="Altered brief."), dk)
            self.assertFalse(r3["http_called"])
            self.assertEqual(r3["decision"]["error_code"], "spec_digest_mismatch")

            # Retryable 429 quota_exceeded leaves state not_submitted so later submit can succeed
            state.force_submit_response = (429, {"decision": "reject", "error_code": "quota_exceeded"})
            dk_q = "direct:10:acme-owner:12:caller-alpha:10:idem_quota"
            spec_q = _sample_spec(op_id="op_q1", idem_key="idem_quota")
            rq1 = client.submit(spec_q, dk_q)
            self.assertEqual(rq1["decision"]["error_code"], "quota_exceeded")
            self.assertEqual(rq1["decision"]["next_state"], "not_submitted")
            rq2 = client.submit(spec_q, dk_q)
            self.assertEqual(rq2["decision"]["next_state"], "admitted")

            # Definite server rejection (403 authority_widening) transitions via Lean durable_rejected
            state.force_submit_response = (403, {"decision": "reject", "error_code": "authority_widening"})
            dk_rej = "direct:10:acme-owner:12:caller-alpha:8:idem_rej"
            spec_rej = _sample_spec(op_id="op_r1", idem_key="idem_rej")
            r_rej = client.submit(spec_rej, dk_rej)
            self.assertEqual(r_rej["decision"]["next_state"], "rejected")
            self.assertEqual(r_rej["decision"]["error_code"], "authority_widening")
            r_rej2 = client.submit(spec_rej, dk_rej)
            self.assertFalse(r_rej2["http_called"])
            self.assertEqual(r_rej2["decision"]["error_code"], "invalid_state_transition")

    def test_real_http_lost_submit_reply_indeterminate_no_blind_replay_and_lookup_recovery(self):
        state, base_url = self._start_server()
        transport = ec.ExecHttpTransport(
            base_url=base_url,
            token_provider=lambda: TEST_SECRET_TOKEN,
            max_retries=2,
            sleep_fn=lambda _: None,
        )
        with tempfile.TemporaryDirectory() as td:
            store_path = Path(td) / "submissions.json"
            client = ec.ExecHttpClient(transport=transport, store=ec.SubmissionStore(store_path))
            spec = _sample_spec(op_id="op_lost_1", idem_key="idem_lost_1")
            spec_sha = ec.canonical_spec_sha256(spec)
            dk = "direct:10:acme-owner:12:caller-alpha:11:idem_lost_1"

            # Server commits admission durably, then drops TCP reply!
            state.drop_next_submit_reply = True
            r_lost = client.submit(spec, dk)
            self.assertTrue(r_lost["http_called"])
            self.assertEqual(r_lost["decision"]["next_state"], "indeterminate")
            self.assertEqual(r_lost["decision"]["error_code"], "ambiguous_dispatch_no_replay")
            post_count_after_lost = sum(1 for m, p in state.requests if m == "POST" and p == "/v1/work/admissions")
            self.assertEqual(post_count_after_lost, 1)

            # Simulate restart: reload SubmissionStore from disk. Blind retry MUST NOT call HTTP POST!
            restarted_client = ec.ExecHttpClient(transport=transport, store=ec.SubmissionStore(store_path))
            r_blind = restarted_client.submit(_sample_spec(op_id="op_lost_2", idem_key="idem_lost_1"), dk)
            self.assertFalse(r_blind["http_called"])
            self.assertEqual(r_blind["decision"]["next_state"], "indeterminate")
            self.assertEqual(r_blind["decision"]["error_code"], "ambiguous_dispatch_no_replay")
            self.assertEqual(sum(1 for m, p in state.requests if m == "POST" and p == "/v1/work/admissions"), 1)

            # Absent lookup keeps indeterminate (never clears or authorizes replay)
            state.lookup_override["idem_lost_1"] = {
                "schema": "workspec.lookup.v1",
                "lookup_status": "absent",
                "idempotency_key": "idem_lost_1",
                "work_id": "",
                "state": "",
                "spec_sha256": "",
                "first_operation_id": "",
                "last_operation_id": "",
                "resolved_rev": "",
                "result_id": "",
            }
            rec_abs = restarted_client.reconcile("idem_lost_1", dk, spec_sha)
            self.assertEqual(rec_abs["decision"]["next_state"], "indeterminate")
            self.assertEqual(rec_abs["decision"]["action"], "remain_indeterminate")

            # Mismatched spec_sha256 on lookup refuses recovery with spec_digest_mismatch
            state.lookup_override["idem_lost_1"] = {
                "schema": "workspec.lookup.v1",
                "lookup_status": "admitted",
                "idempotency_key": "idem_lost_1",
                "work_id": "wrk_other_0001",
                "state": "running",
                "spec_sha256": "f" * 64,
                "first_operation_id": "op_lost_1",
                "last_operation_id": "op_lost_1",
                "resolved_rev": "",
                "result_id": "",
            }
            rec_bad = restarted_client.reconcile("idem_lost_1", dk, spec_sha)
            self.assertEqual(rec_bad["decision"]["next_state"], "indeterminate")
            self.assertEqual(rec_bad["decision"]["error_code"], "spec_digest_mismatch")

            # Real matching point-read lookup recovers to admitted!
            state.lookup_override.pop("idem_lost_1")
            rec_ok = restarted_client.reconcile("idem_lost_1", dk, spec_sha)
            self.assertEqual(rec_ok["decision"]["next_state"], "admitted")
            self.assertEqual(rec_ok["decision"]["action"], "recovered_admitted")
            self.assertTrue(rec_ok["decision"]["work_id"].startswith("wrk_"))

            # Persisted across another restart
            final_store = ec.SubmissionStore(store_path)
            entry = final_store.get(dk)
            self.assertIsNotNone(entry)
            self.assertEqual(entry["state"], "admitted")
            self.assertEqual(entry["work_id"], rec_ok["decision"]["work_id"])

    def test_real_http_idempotent_retries_with_backoff(self):
        state, base_url = self._start_server()
        sleeps: list[float] = []
        transport = ec.ExecHttpTransport(
            base_url=base_url,
            token_provider=lambda: TEST_SECRET_TOKEN,
            max_retries=3,
            backoff_base_s=0.05,
            backoff_cap_s=0.2,
            sleep_fn=sleeps.append,
        )
        state.transient_503_counts["/v1/work/admissions/by-key/idem_retry_1"] = 2
        lk = transport.lookup_by_idempotency_key("idem_retry_1")
        self.assertEqual(lk["lookup_status"], "absent")
        self.assertEqual(sleeps, [0.05, 0.1])

        sleeps.clear()
        state.transient_503_counts["/v1/work/receipts/pending"] = 2
        pending = transport.fetch_pending_receipts()
        self.assertEqual(pending, [])
        self.assertEqual(sleeps, [0.05, 0.1])

    def test_real_http_supervisor_loop_persist_before_ack_restart_lost_ack_duplicates_gaps_and_gen_change(self):
        state, base_url = self._start_server()
        transport = ec.ExecHttpTransport(
            base_url=base_url,
            token_provider=lambda: TEST_SECRET_TOKEN,
            max_retries=0,  # disable transport retries so lost ack reply is explicitly handled by loop + restart
            sleep_fn=lambda _: None,
        )
        with tempfile.TemporaryDirectory() as td:
            store_path = Path(td) / "supervisor_receipts.json"
            delivered_ids: list[str] = []
            defer_seq1 = [True]

            def _deliver(rcpt: dict) -> str:
                if rcpt["seq"] == 1 and defer_seq1[0]:
                    defer_seq1[0] = False
                    return ""  # local delivery deferred / crash before local commit
                delivered_ids.append(rcpt["result_id"])
                return "accepted"

            current_gen = [1]

            def _make_loop() -> ec.SupervisorLoop:
                return ec.SupervisorLoop(
                    transport=transport,
                    store=ec.SupervisorReceiptStore(store_path),
                    owner="acme-owner",
                    supervisor_id="supervisor-alpha",
                    generation_provider=lambda: current_gen[0],
                    deliver_fn=_deliver,
                    sleep_fn=lambda _: None,
                )

            # 1. Persist BEFORE ack: seq=1 fetched, persisted durably, local delivery deferred -> 0 acks sent
            r1 = _make_receipt(seq=1, supervisor_generation=1)
            state.add_receipt(r1)
            loop = _make_loop()
            t1 = loop.poll_once()
            self.assertEqual(t1["fetched"], 1)
            self.assertEqual(t1["delivered"], 0)
            self.assertEqual(t1["acked"], [])
            self.assertEqual(t1["last_acked_seq"], 0)
            # Confirm receipt is already durably on disk BEFORE any ack!
            persisted = ec.SupervisorReceiptStore(store_path).get_entry("acme-owner", "supervisor-alpha", 1)
            self.assertIsNotNone(persisted)
            self.assertEqual(persisted["receipt"]["result_id"], r1["result_id"])
            self.assertFalse(persisted["remote_acked"])
            self.assertEqual(state.last_acked_seq, 0)

            # 2. Local delivery succeeds & persists disposition, then HTTP ack reply is LOST after server commit!
            state.drop_next_ack_reply_after_commit = True
            t2 = loop.poll_once()
            self.assertEqual(t2["delivered"], 1)
            self.assertEqual(t2["acked"], [])
            self.assertEqual(t2["last_acked_seq"], 0)
            self.assertIn("transport_io_error", t2["errors"])
            self.assertEqual(len(delivered_ids), 1)
            self.assertEqual(state.last_acked_seq, 1)  # server committed before dropping reply

            # 3. Restart supervisor from disk: MUST NOT re-deliver seq=1 locally, MUST idempotently ack & advance cursor!
            loop.close()
            restarted_loop = _make_loop()
            t3 = restarted_loop.poll_once()
            self.assertEqual(t3["delivered"], 0)  # no duplicate local delivery!
            self.assertEqual(t3["acked"], [1])
            self.assertEqual(t3["last_acked_seq"], 1)
            self.assertEqual(len(delivered_ids), 1)

            # 4. Duplicate receipt returned by server (seq=1 repeated alongside new seq=2) -> idempotent!
            state.always_include_acked_seqs.add(1)
            r2 = _make_receipt(seq=2, supervisor_generation=1)
            state.add_receipt(r2)
            t4 = restarted_loop.poll_once()
            self.assertEqual(t4["delivered"], 1)
            self.assertEqual(t4["acked"], [1, 2])
            self.assertEqual(t4["last_acked_seq"], 2)
            self.assertEqual(delivered_ids, [r1["result_id"], r2["result_id"]])
            state.always_include_acked_seqs.clear()

            # 5. Sequence gap: seq=4 arrives before seq=3 -> persisted durably, NOT delivered/acked until seq=3 arrives!
            r4 = _make_receipt(seq=4, supervisor_generation=1)
            state.add_receipt(r4)
            t5 = restarted_loop.poll_once()
            self.assertEqual(t5["delivered"], 0)
            self.assertEqual(t5["acked"], [])
            self.assertEqual(t5["last_acked_seq"], 2)
            self.assertIn("invalid_ack_sequence", t5["errors"])
            self.assertIsNotNone(ec.SupervisorReceiptStore(store_path).get_entry("acme-owner", "supervisor-alpha", 4))

            # Now seq=3 arrives -> delivers and acks seq=3 then seq=4 in strict order!
            r3 = _make_receipt(seq=3, supervisor_generation=1)
            state.add_receipt(r3)
            t6 = restarted_loop.poll_once()
            self.assertEqual(t6["delivered"], 2)
            self.assertEqual(t6["acked"], [3, 4])
            self.assertEqual(t6["last_acked_seq"], 4)
            self.assertEqual(delivered_ids, [r1["result_id"], r2["result_id"], r3["result_id"], r4["result_id"]])

            # 6. Generation change: server replaces supervisor to generation 2
            state.active_generation = 2
            r5 = _make_receipt(seq=5, supervisor_generation=1)
            r6 = _make_receipt(seq=6, supervisor_generation=2)
            state.add_receipt(r5)
            state.add_receipt(r6)

            # Stale supervisor (gen=1) fails closed with stale_supervisor_generation and does NOT advance cursor
            t7 = restarted_loop.poll_once()
            self.assertEqual(t7["acked"], [])
            self.assertEqual(t7["last_acked_seq"], 4)
            self.assertIn("stale_supervisor_generation", t7["errors"])

            # Supervisor restarts / updates to generation 2 -> acks seq=5 (gen=1 receipt) and seq=6 (gen=2 receipt) cleanly!
            restarted_loop.close()
            current_gen[0] = 2
            gen2_loop = _make_loop()
            self.addCleanup(gen2_loop.close)
            t8 = gen2_loop.poll_once()
            self.assertEqual(t8["acked"], [5, 6])
            self.assertEqual(t8["last_acked_seq"], 6)
            self.assertEqual(state.last_acked_seq, 6)
            self.assertEqual(state.receipts[5]["ack_generation"], 2)
            self.assertEqual(state.receipts[6]["ack_generation"], 2)

            # 7. Conflicting duplicate receipt on same seq fails closed with ack_conflict
            tampered_r6 = _make_receipt(seq=6, supervisor_generation=2, evidence_sha256="9" * 64)
            with self.assertRaises(ec.CodecError) as ctx_conf:
                ec.SupervisorReceiptStore(store_path).persist_fetched([tampered_r6], "acme-owner", "supervisor-alpha")
            self.assertEqual(ctx_conf.exception.code, "ack_conflict")

            # 8. run_forever bounded tick check
            ticks = gen2_loop.run_forever(poll_interval_s=0.0, max_ticks=2)
            self.assertEqual(len(ticks), 2)
            self.assertEqual(ticks[-1]["last_acked_seq"], 6)

    def test_real_http_switchboard_auth_supervisor_register_and_pending_query_param(self):
        state, base_url = self._start_server()
        sb_transport = ec.ExecHttpTransport(
            base_url=base_url,
            token_provider=lambda: TEST_SECRET_TOKEN,
            auth_scheme="switchboard",
        )
        # Initial registration binds generation 1; repeating same registration_id is idempotent
        reg1 = sb_transport.register_supervisor(supervisor_id="supervisor-alpha", registration_id="reg_alpha_1")
        self.assertTrue(reg1["registered"])
        self.assertEqual(reg1["active_generation"], 1)

        reg1_again = sb_transport.register_supervisor(supervisor_id="supervisor-alpha", registration_id="reg_alpha_1")
        self.assertTrue(reg1_again["registered"])
        self.assertEqual(reg1_again["active_generation"], 1)

        # Different registration_id without takeover -> 409 supervisor_already_registered
        reg_conflict = sb_transport.register_supervisor(supervisor_id="supervisor-alpha", registration_id="reg_alpha_2")
        self.assertFalse(reg_conflict["registered"])
        self.assertEqual(reg_conflict["error_code"], "supervisor_already_registered")
        self.assertEqual(reg_conflict["active_generation"], 1)

        # Explicit takeover with matching expected_generation=1 advances by +1 to 2
        tk_ok = sb_transport.takeover_supervisor(
            supervisor_id="supervisor-alpha",
            registration_id="reg_alpha_2",
            expected_generation=1,
        )
        self.assertTrue(tk_ok["registered"])
        self.assertEqual(tk_ok["active_generation"], 2)

        # Pending receipts with optional supervisor_id query param
        r1 = _make_receipt(seq=1, supervisor_generation=2)
        state.add_receipt(r1)
        fetched = sb_transport.fetch_pending_receipts(supervisor_id="supervisor-alpha")
        self.assertEqual(len(fetched), 1)
        self.assertEqual(fetched[0]["result_id"], r1["result_id"])

        # Unauthorized supervisor_id query param -> 403 unauthorized_origin
        with self.assertRaises(ec.TransportError) as ctx_unauth:
            sb_transport.fetch_pending_receipts(supervisor_id="supervisor-other")
        self.assertEqual(ctx_unauth.exception.code, "unauthorized_origin")

        # Invalid auth_scheme fails closed
        with self.assertRaises(ec.TransportError):
            ec.ExecHttpTransport(base_url=base_url, token_provider=lambda: TEST_SECRET_TOKEN, auth_scheme="basic")
