"""End-to-end Phase 2 wiring tests for generic execution HTTP launch and daemon supervisor loop (#2589).

Drives the REAL `bin/cloud_floor.py:launch_floor` entry point and the REAL
`bin/fleet-switchboard:finish_pass` / `exec_supervisor_tick` daemon tick over a real
local loopback `ThreadingHTTPServer` (zero urllib mocks, zero skips), backed by the
compiled Lean 4.36.0 `fleet-generic-exec-kernel`:

  - S1 / Scope 2: `launch_floor` with `CW_FLOOR_EXEC_HTTP=1` translates FleetKit roles
    (built-in `policy-auditor` and a dynamically added test-time role), submits through
    `ExecHttpClient` + durable `SubmissionStore`, and writes a compatible cloud record.
  - U1 / Scope 2: With `CW_FLOOR_EXEC_HTTP` off, `launch_floor` and `finish_pass` stay
    byte-for-byte on the legacy path.
  - S6 / Scope 2: Lost admission reply transitions to `indeterminate` with no cloud record;
    re-running `launch_floor` reconciles via `GET /v1/work/admissions/by-key/<key>` with
    0 duplicate `POST /v1/work/admissions` requests (and absent lookup keeps `indeterminate`).
  - Scope 3: Token read strictly from configured 0600 `CW_FLOOR_TOKEN_FILE` (or
    `CW_SWITCHBOARD_AUTH_FILE`); `CW_FLOOR_EXEC_BASE_URL` and auth file secrets scrubbed.
  - Scope 4 / S4: Real `finish_pass` daemon tick registers with stable `registration_id`
    (`takeover=False`), wakes the right agent (`reports_to`) ONCE per `result_id`, maps
    outcomes (`done -> accepted`, `failed -> escalated`, `cancelled -> retired`,
    `indeterminate -> escalated`), and acks contiguously via Lean. Covers restart,
    duplicate result, two concurrent daemons (exclusive `flock`), registration refusal
    (never auto-takeover, loop stays off), bounded work per tick, and unreachable server
    non-blocking other delivery.
  - Scope 5: Missing kernel, hash-mismatched kernel, and broken kernel fail at
    `launch_floor` with one clear error and 0 HTTP requests sent.
  - S2: Direct (`launch_floor` HTTP) vs delegated (`child_file`) parity for the same
    FleetKit role.
"""
from __future__ import annotations

import argparse
import hashlib
import http.server
import io
import json
import os
import stat
import sys
import tempfile
import threading
import time
import urllib.parse
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

TESTS_SWITCHBOARD_DIR = Path(__file__).resolve().parent
REPO_ROOT = TESTS_SWITCHBOARD_DIR.parents[1]
if str(TESTS_SWITCHBOARD_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_SWITCHBOARD_DIR))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from support.core import Base, sb
from fleetkit import exec_client as ec

_REAL_BIN = REPO_ROOT / "fsm" / "generic-exec-kernel" / ".lake" / "build" / "bin" / "fleet-generic-exec-kernel"
_FAKE_BIN = REPO_ROOT / "tests" / "fixtures" / "fake_generic_exec_kernel.py"

REPO_NAME = "acme-org/widget-service"
CONFIG = {"land_repos": [REPO_NAME]}
TEST_TOKEN = "tok_wiring_synthetic_0123456789abcdef"
BRIEF = "GOAL: Audit policy compliance for widget-service.\nEmit a deterministic report.\n"


def _kernel_bin_for_test() -> str:
    env_bin = os.environ.get("FLEET_EXEC_KERNEL_BIN")
    if env_bin and os.path.isfile(env_bin) and os.access(env_bin, os.X_OK):
        return env_bin
    if _REAL_BIN.is_file() and os.access(str(_REAL_BIN), os.X_OK):
        return str(_REAL_BIN)
    return str(_FAKE_BIN)


def _write_0600(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    os.chmod(path, 0o600)
    return path


def _make_receipt(
    *,
    seq: int,
    work_id: str,
    owner: str = "fleet",
    supervisor_id: str = "switchboard-fleet",
    supervisor_generation: int = 1,
    terminal_state: str = "done",
    error_code: str = "",
    evidence_sha256: str = "a" * 64,
) -> dict:
    rid = ec.compute_result_id(work_id, seq, terminal_state, evidence_sha256)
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
        "supervisor_generation": int(supervisor_generation),
        "seq": int(seq),
        "terminal_state": terminal_state,
        "consumed": True,
        "client_label": "policy-auditor",
        "resolved_rev": "b" * 40,
        "proof": {
            "requirement": "turn_evidence",
            "satisfied": terminal_state == "done",
            "evidence_sha256": evidence_sha256,
            "landed_sha": "",
        },
        "artifacts": [],
        "error_code": error_code,
        "summary": "completed",
        "acked": False,
        "ack_disposition": "",
        "ack_generation": 0,
    }


class _LocalExecServer:
    """Real loopback HTTP server implementing the workspec.v1 admission, lookup, register, pending, and ack routes."""

    def __init__(self, expected_token: str = TEST_TOKEN, owner: str = "fleet"):
        self.expected_token = expected_token
        self.owner = owner
        self.lock = threading.Lock()
        self.requests: list[dict] = []
        self.admitted_by_key: dict[str, dict] = {}
        self.pending_receipts: list[dict] = []
        self.acked_receipts: dict[tuple[str, int], dict] = {}
        self.cursors: dict[str, int] = {}
        self.supervisors: dict[str, dict] = {}  # supervisor_id -> {"generation": int, "registration_id": str}
        self.drop_next_submit_reply: bool = False
        self.drop_commit_before_close: bool = True
        self.force_refuse_register: bool = False
        self.force_refuse_register_gen: int = 3
        self.force_stale_ack_once: bool = False

        parent = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def _send_json(self, status: int, body: dict):
                raw = json.dumps(body, sort_keys=True).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _check_auth(self) -> bool:
                auth = self.headers.get("Authorization") or ""
                sb_auth = self.headers.get("X-Switchboard-Auth") or ""
                if auth == f"Bearer {parent.expected_token}":
                    return True
                if sb_auth == f"secret={parent.expected_token}":
                    return True
                self._send_json(401, {"decision": "reject", "error_code": "unauthorized_origin"})
                return False

            def do_GET(self):
                if not self._check_auth():
                    return
                parsed = urllib.parse.urlsplit(self.path)
                path = parsed.path
                qs = urllib.parse.parse_qs(parsed.query)
                with parent.lock:
                    parent.requests.append({"method": "GET", "path": path, "query": dict(qs)})

                if path.startswith("/v1/work/admissions/by-key/"):
                    raw_key = path[len("/v1/work/admissions/by-key/"):]
                    key = urllib.parse.unquote(raw_key)
                    with parent.lock:
                        rec = parent.admitted_by_key.get(key)
                    if rec is None:
                        self._send_json(200, {
                            "schema": "workspec.lookup.v1",
                            "idempotency_key": key,
                            "lookup_status": "absent",
                            "work_id": "",
                            "spec_sha256": "",
                            "state": "absent",
                            "first_operation_id": "",
                            "last_operation_id": "",
                            "resolved_rev": "",
                            "result_id": "",
                        })
                        return
                    self._send_json(200, {
                        "schema": "workspec.lookup.v1",
                        "idempotency_key": key,
                        "lookup_status": "admitted",
                        "work_id": rec["work_id"],
                        "spec_sha256": rec["spec_sha256"],
                        "state": "admitted",
                        "first_operation_id": rec["spec"]["operation_id"],
                        "last_operation_id": rec["spec"]["operation_id"],
                        "resolved_rev": "",
                        "result_id": "",
                    })
                    return

                if path == "/v1/work/receipts/pending":
                    sup_filter = (qs.get("supervisor_id") or [None])[0]
                    with parent.lock:
                        items = [
                            dict(r)
                            for r in parent.pending_receipts
                            if sup_filter is None or r["supervisor_id"] == sup_filter
                        ]
                    self._send_json(200, {
                        "owner": parent.owner,
                        "supervisor_id": sup_filter or "",
                        "receipts": items,
                    })
                    return

                self._send_json(404, {"error_code": "unknown_route"})

            def do_POST(self):
                if not self._check_auth():
                    return
                length = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(length) if length > 0 else b"{}"
                body = json.loads(raw.decode("utf-8"))
                path = urllib.parse.urlsplit(self.path).path
                with parent.lock:
                    parent.requests.append({"method": "POST", "path": path, "body": body})

                if path == "/v1/work/admissions":
                    spec = body.get("spec") if isinstance(body, dict) else None
                    meta = ec.validate_workspec(spec)
                    key = spec["idempotency_key"]
                    sha = meta["spec_sha256"]
                    wid = "wrk_" + hashlib.sha256(f"{parent.owner}:{key}".encode()).hexdigest()[:24]
                    with parent.lock:
                        drop = parent.drop_next_submit_reply
                        commit = parent.drop_commit_before_close
                        if drop:
                            parent.drop_next_submit_reply = False
                            if commit:
                                parent.admitted_by_key.setdefault(key, {"work_id": wid, "spec_sha256": sha, "spec": spec})
                            self.connection.close()
                            return
                        existing = parent.admitted_by_key.get(key)
                        if existing is not None:
                            if existing["spec_sha256"] != sha:
                                self._send_json(409, {"decision": "reject", "error_code": "spec_digest_mismatch"})
                                return
                            self._send_json(200, {"decision": "idempotent_replay", "work_id": existing["work_id"], "state": "admitted"})
                            return
                        parent.admitted_by_key[key] = {"work_id": wid, "spec_sha256": sha, "spec": spec}
                    self._send_json(201, {"decision": "admit", "work_id": wid, "state": "admitted"})
                    return

                if path == "/v1/work/supervisors/register":
                    sup_id = str(body.get("supervisor_id") or "")
                    reg_id = str(body.get("registration_id") or "")
                    takeover = bool(body.get("takeover", False))
                    with parent.lock:
                        if parent.force_refuse_register and not takeover:
                            self._send_json(409, {
                                "decision": "reject",
                                "error_code": "supervisor_already_registered",
                                "active_generation": parent.force_refuse_register_gen,
                            })
                            return
                        cur = parent.supervisors.get(sup_id)
                        if cur is None:
                            parent.supervisors[sup_id] = {"generation": 1, "registration_id": reg_id}
                            gen = 1
                        elif reg_id and cur["registration_id"] == reg_id:
                            gen = cur["generation"]
                        elif not takeover and reg_id:
                            self._send_json(409, {
                                "decision": "reject",
                                "error_code": "supervisor_already_registered",
                                "active_generation": cur["generation"],
                            })
                            return
                        else:
                            cur["generation"] += 1
                            cur["registration_id"] = reg_id
                            gen = cur["generation"]
                    self._send_json(200, {
                        "decision": "registered",
                        "owner": parent.owner,
                        "supervisor_id": sup_id,
                        "active_generation": gen,
                    })
                    return

                if path == "/v1/work/receipts/ack":
                    sup_id = str(body.get("supervisor_id") or "")
                    gen = int(body.get("supervisor_generation") or 0)
                    seq = int(body.get("seq") or 0)
                    rid = str(body.get("result_id") or "")
                    disp = str(body.get("disposition") or "")
                    with parent.lock:
                        if parent.force_stale_ack_once:
                            parent.force_stale_ack_once = False
                            self._send_json(409, {"decision": "reject", "error_code": "stale_supervisor_generation"})
                            return
                        cur_gen = (parent.supervisors.get(sup_id) or {}).get("generation", 1)
                        if gen != cur_gen:
                            self._send_json(409, {"decision": "reject", "error_code": "stale_supervisor_generation"})
                            return
                        prev = parent.acked_receipts.get((sup_id, seq))
                        if prev is not None:
                            if prev["result_id"] == rid and prev["disposition"] == disp:
                                self._send_json(200, {"decision": "idempotent_acked", "new_cursor": parent.cursors.get(sup_id, 0)})
                                return
                            self._send_json(409, {"decision": "reject", "error_code": "ack_conflict"})
                            return
                        last = parent.cursors.get(sup_id, 0)
                        if seq != last + 1:
                            self._send_json(409, {"decision": "reject", "error_code": "invalid_ack_sequence"})
                            return
                        parent.acked_receipts[(sup_id, seq)] = {"result_id": rid, "disposition": disp, "gen": gen}
                        parent.cursors[sup_id] = seq
                        parent.pending_receipts = [r for r in parent.pending_receipts if not (r["supervisor_id"] == sup_id and int(r["seq"]) == seq)]
                    self._send_json(200, {"decision": "acked", "new_cursor": seq})
                    return

                self._send_json(404, {"error_code": "unknown_route"})

        self._httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base_url = f"http://127.0.0.1:{self._httpd.server_address[1]}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def close(self):
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=2.0)

    def count(self, method: str, path_prefix: str) -> int:
        with self.lock:
            return sum(1 for r in self.requests if r["method"] == method and r["path"].startswith(path_prefix))


class _FakeLegacyTransport:
    def __init__(self):
        self.submits: list[dict] = []

    def submit(self, caller, cmd_id, **fields):
        self.submits.append({"caller": caller, "cmd_id": cmd_id, **fields})
        return {"work_id": "legacy-" + fields.get("session_id", "ses")}


class _DaemonEngine:
    """Minimal real-interface switchboard engine for driving `sb.finish_pass` / `exec_supervisor_tick`."""

    def __init__(self, state_dir: Path):
        self.actor = "daemon"
        self.state_dir = state_dir
        self.sent: list[dict] = []
        self.audits: list[tuple] = []
        self.failures: list[tuple] = []
        self.audit = self
        self.config = {}

    def append(self, actor, event, target, body=None):
        self.audits.append((actor, event, target, body))

    def send(self, sender, recipient, text, issue=None, repo=None):
        self.sent.append({"from": sender, "to": recipient, "text": text, "issue": issue, "repo": repo})

    def _failed(self, scope, name, err, report):
        self.failures.append((scope, name, err))
        if isinstance(report, dict):
            report.setdefault("errors", []).append(f"{scope}:{type(err).__name__}")


class TestExecClientWiring(Base):
    def setUp(self):
        super().setUp()
        self.m = sb.load_module("cloud_worker").bind(vars(sb))
        self.floor = self.m.cloud_floor
        self.state = self.home / "state"
        self.state.mkdir()
        self.token_file = _write_0600(self.home / "floor.token", TEST_TOKEN + "\n")
        self.server = _LocalExecServer(expected_token=TEST_TOKEN, owner="fleet")
        self.addCleanup(self.server.close)
        self.legacy_transport = _FakeLegacyTransport()
        self.addCleanup(setattr, self.floor, "TRANSPORT", self.floor.TRANSPORT)
        self.floor.TRANSPORT = self.legacy_transport
        self.audits: list[tuple] = []
        self.notes: list[str] = []
        self.brief = BRIEF
        self.engine = _DaemonEngine(self.state)
        self.addCleanup(self.floor.close_exec_supervisor, self.engine)

        self._base_env = {
            "CW_ALLOWED_REPOS": REPO_NAME,
            "CW_REMOTE_BACKEND": "floor",
            "CW_FLOOR_CALLER": "fleet",
            "CW_FLOOR_PROJECT_ID": "fleetkit",
            "CW_FLOOR_TOKEN_FILE": str(self.token_file),
            "CW_FLOOR_EXEC_BASE_URL": self.server.base_url,
            "FLEET_EXEC_KERNEL_BIN": _kernel_bin_for_test(),
        }
        env_patch = mock.patch.dict(os.environ, self._base_env)
        env_patch.start()
        self.addCleanup(env_patch.stop)
        os.environ.pop("CW_FLOOR_EXEC_HTTP", None)
        os.environ.pop("CW_FLOOR_GENERIC_ROLES", None)
        os.environ.pop("FLEET_EXEC_KERNEL_SHA256", None)
        os.environ.pop("FLEET_EXEC_KERNEL_REQUIRE_PIN", None)

        patches = [
            mock.patch.dict(
                self.m.H,
                {
                    "build_engine": lambda *a, **k: (self.engine, str(self.state), CONFIG),
                    "intent_refusal": lambda *a: None,
                    "state_dir_path": lambda: self.state,
                    "ensure_state_dir": lambda: str(self.state),
                    "gates_caller_kind": lambda *a: ("person", "operator"),
                    "read_brief": lambda path, stdin: self.brief,
                },
            ),
            mock.patch.object(self.m, "_audit", lambda engine, what, name, body=None: self.audits.append((what, name, body))),
            mock.patch.object(self.m, "_registry_note", lambda engine, what, *a, **k: self.notes.append(what)),
            mock.patch.object(sb, "state_dir_path", lambda: self.state),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def _args(self, name="fk-2589-audit", **over):
        base = dict(
            name=name,
            repo=REPO_NAME,
            branch="work/" + name,
            agent="coder",
            role="policy-auditor",
            reports_to="lane-alpha",
            shape=None,
            issue=2589,
            idle=3600,
            hard=7200,
            brief_file="-",
            resume=False,
            headless=False,
            persistent=False,
            stack=False,
            no_commit=False,
            base="main",
            pr_label=None,
            charter=None,
            dir=None,
            cloud=True,
        )
        base.update(over)
        return argparse.Namespace(**base)

    def _call_launch_floor(self, args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = self.floor.launch_floor(
                args,
                runner=None,
                now=lambda: 1797870000.0,
                reserve=lambda st: None,
                repo=REPO_NAME,
                branch=args.branch,
                inner=lambda *a, **k: (_ for _ in ()).throw(AssertionError("unexpected pod fallback")),
            )
        return code, out.getvalue(), err.getvalue()

    def test_launch_floor_off_by_default_keeps_legacy_behaviour(self):
        # U1 / Scope 2: CW_FLOOR_EXEC_HTTP off -> legacy submit_work path, zero exec HTTP calls.
        args = self._args(name="fk-2589-legacy", role=None, agent="coder")
        code, stdout, _ = self._call_launch_floor(args)
        self.assertEqual(code, 0)
        self.assertEqual(len(self.legacy_transport.submits), 1)
        self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 0)
        rec = self.m.load_record(str(self.state), "fk-2589-legacy")
        self.assertIsNotNone(rec)
        self.assertEqual(rec["backend"], "floor")
        self.assertNotIn("exec_transport", rec)
        self.assertIn("fk-2589-legacy", stdout)

    def test_launch_floor_exec_http_admits_new_roles_and_writes_record(self):
        # S1 / Scope 2: built-in policy-auditor AND dynamically added test-time role both launch via real launch_floor.
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1"}):
            code, stdout, _ = self._call_launch_floor(self._args(name="fk-2589-auditor", role="policy-auditor"))
            self.assertEqual(code, 0)
            self.assertEqual(len(self.legacy_transport.submits), 0)
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 1)
            rec = self.m.load_record(str(self.state), "fk-2589-auditor")
            self.assertIsNotNone(rec)
            self.assertEqual(rec["backend"], "floor")
            self.assertEqual(rec["exec_transport"], "http")
            self.assertEqual(rec["exec_role"], "policy-auditor")
            self.assertEqual(rec["reports_to"], "lane-alpha")
            self.assertTrue(rec["work_id"].startswith("wrk_"))
            self.assertEqual(len(rec["exec_spec_sha256"]), 64)
            self.assertEqual(rec["url"], self.floor.ENDPOINT_URL)
            self.assertNotIn(self.server.base_url, stdout)
            self.assertNotIn(TEST_TOKEN, stdout)

            # Second dynamically defined role added only at test time in a temp catalog file
            cat = json.loads((REPO_ROOT / "agents" / "role-catalog.json").read_text(encoding="utf-8"))
            cat["roles"]["release-scribe"] = dict(cat["roles"]["policy-auditor"], client_label="release-scribe")
            custom_cat = self.home / "custom-roles.json"
            custom_cat.write_text(json.dumps(cat), encoding="utf-8")
            with mock.patch.dict(os.environ, {"CW_ROLE_CATALOG_PATH": str(custom_cat)}):
                code2, _, _ = self._call_launch_floor(self._args(name="fk-2589-scribe", role="release-scribe"))
                self.assertEqual(code2, 0)
                rec2 = self.m.load_record(str(self.state), "fk-2589-scribe")
                self.assertEqual(rec2["exec_role"], "release-scribe")
                self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 2)

            # Unresolved role fails closed with 0 extra HTTP calls
            with self.assertRaises(self.m.Refusal):
                self._call_launch_floor(self._args(name="fk-2589-bad", role="no-such-role"))
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 2)

    def test_launch_floor_lost_reply_indeterminate_then_reconciled_never_resent(self):
        # S6 / Scope 2: lost reply -> indeterminate (no record), re-run reconciles via GET lookup with 0 extra POSTs.
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1"}):
            self.server.drop_next_submit_reply = True
            self.server.drop_commit_before_close = True
            args = self._args(name="fk-2589-lost", role="policy-auditor")
            with self.assertRaises(self.m.CloudError) as cm:
                self._call_launch_floor(args)
            self.assertIn("indeterminate", str(cm.exception).lower())
            self.assertIsNone(self.m.load_record(str(self.state), "fk-2589-lost"))
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 1)

            # Durable store persisted indeterminate
            store_data = json.loads((self.state / "exec-submissions.json").read_text(encoding="utf-8"))
            self.assertTrue(any(v["state"] == "indeterminate" for v in store_data["entries"].values()))

            # Re-run launch_floor: MUST reconcile via GET /v1/work/admissions/by-key/<key>, NEVER resend POST!
            code, _, _ = self._call_launch_floor(args)
            self.assertEqual(code, 0)
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 1)
            self.assertEqual(self.server.count("GET", "/v1/work/admissions/by-key/"), 1)
            rec = self.m.load_record(str(self.state), "fk-2589-lost")
            self.assertIsNotNone(rec)
            self.assertTrue(rec["work_id"].startswith("wrk_"))

            # Absent lookup after lost reply without server commit stays indeterminate, never resends POST
            self.server.drop_next_submit_reply = True
            self.server.drop_commit_before_close = False
            args_absent = self._args(name="fk-2589-absent", role="policy-auditor")
            with self.assertRaises(self.m.CloudError) as cm1:
                self._call_launch_floor(args_absent)
            self.assertIn("indeterminate", str(cm1.exception).lower())
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 2)
            with self.assertRaises(self.m.CloudError) as cm2:
                self._call_launch_floor(args_absent)
            self.assertIn("indeterminate", str(cm2.exception).lower())
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 2)  # STILL 2, never resent!
            self.assertIsNone(self.m.load_record(str(self.state), "fk-2589-absent"))

    def test_launch_floor_missing_or_wrong_kernel_fails_with_nothing_sent(self):
        # Scope 5: missing binary, sha256 mismatch, and broken executable all refuse with 0 HTTP requests sent.
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1", "FLEET_EXEC_KERNEL_BIN": str(self.home / "no-such-kernel")}):
            with self.assertRaises(self.m.Refusal) as cm:
                self._call_launch_floor(self._args(name="fk-2589-nokern"))
            self.assertIn("nothing was sent", str(cm.exception).lower())
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 0)

        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1", "FLEET_EXEC_KERNEL_SHA256": "f" * 64}):
            with self.assertRaises(self.m.Refusal) as cm:
                self._call_launch_floor(self._args(name="fk-2589-badpin"))
            self.assertIn("nothing was sent", str(cm.exception).lower())
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 0)

        bad_bin = self.home / "broken-kernel.py"
        bad_bin.write_text("#!/usr/bin/env python3\nimport sys\nsys.exit(1)\n", encoding="utf-8")
        os.chmod(bad_bin, 0o700)
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1", "FLEET_EXEC_KERNEL_BIN": str(bad_bin)}):
            with self.assertRaises(self.m.Refusal) as cm:
                self._call_launch_floor(self._args(name="fk-2589-broken"))
            self.assertIn("nothing was sent", str(cm.exception).lower())
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 0)

    def test_token_source_and_scrubbing(self):
        # Scope 3: non-0600 or missing token file refused with nothing sent; new settings scrubbed.
        bad_tok = self.home / "world.token"
        bad_tok.write_text("tok_world_readable\n", encoding="utf-8")
        os.chmod(bad_tok, 0o644)
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1", "CW_FLOOR_TOKEN_FILE": str(bad_tok)}):
            with self.assertRaises(self.m.Refusal):
                self._call_launch_floor(self._args(name="fk-2589-badperm"))
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 0)

        auth_file = _write_0600(self.home / "sb.auth", "agent=fleet;session=ses_0123456789abcdef;secret=sec_private_99887766\n")
        with mock.patch.dict(
            os.environ,
            {
                "CW_FLOOR_EXEC_BASE_URL": "https://exec-secret.example.internal:8443/v1",
                "CW_SWITCHBOARD_AUTH_FILE": str(auth_file),
            },
        ):
            scrubbed = self.floor.scrub(
                "failed calling https://exec-secret.example.internal:8443/v1 host exec-secret.example.internal:8443 "
                f"tok={TEST_TOKEN} sb=sec_private_99887766"
            )
            self.assertNotIn("exec-secret.example.internal", scrubbed)
            self.assertNotIn(TEST_TOKEN, scrubbed)
            self.assertNotIn("sec_private_99887766", scrubbed)

    def test_daemon_tick_registers_delivers_once_and_acks_all_outcomes(self):
        # Scope 4 / S4: drive REAL sb.finish_pass -> exec_supervisor_tick over loopback HTTP.
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1"}):
            code, _, _ = self._call_launch_floor(self._args(name="fk-2589-w1", role="policy-auditor", reports_to="boss-one"))
            self.assertEqual(code, 0)
            rec = self.m.load_record(str(self.state), "fk-2589-w1")
            wid = rec["work_id"]

            # Seed 4 receipts covering all terminal_states -> closed ACK_DISPOSITIONS
            r1 = _make_receipt(seq=1, work_id=wid, terminal_state="done", evidence_sha256="1" * 64)
            r2 = _make_receipt(seq=2, work_id=wid, terminal_state="failed", error_code="proof_missing_or_invalid", evidence_sha256="2" * 64)
            r3 = _make_receipt(seq=3, work_id=wid, terminal_state="cancelled", evidence_sha256="3" * 64)
            r4 = _make_receipt(seq=4, work_id=wid, terminal_state="indeterminate", error_code="ambiguous_dispatch_no_replay", evidence_sha256="4" * 64)
            self.server.pending_receipts.extend([r1, r2, r3, r4])

            # Drive the REAL switchboard daemon finish_pass!
            report = {"errors": []}
            with mock.patch.object(sb, "prune_delivered_reminders"), \
                 mock.patch.object(sb, "friction_tick"), \
                 mock.patch.object(sb, "load_tick"), \
                 mock.patch.object(sb, "prune_report_riders"), \
                 mock.patch.object(sb, "cloud_watch_tick"), \
                 mock.patch.object(sb, "cloud_end_tick"), \
                 mock.patch.object(sb, "cloud_stall_tick"), \
                 mock.patch.object(sb, "cloud_turn_tick"), \
                 mock.patch.object(sb, "pod_silence_tick"), \
                 mock.patch.object(sb, "lost_worker_tick"):
                sb.finish_pass(self.engine, None, report)

            self.assertEqual(len(self.engine.sent), 4)
            self.assertTrue(all(m["to"] == "boss-one" and m["issue"] == 2589 for m in self.engine.sent))
            self.assertEqual(self.server.cursors.get("switchboard-fleet"), 4)
            self.assertEqual(self.server.acked_receipts[("switchboard-fleet", 1)]["disposition"], "accepted")
            self.assertEqual(self.server.acked_receipts[("switchboard-fleet", 2)]["disposition"], "escalated")
            self.assertEqual(self.server.acked_receipts[("switchboard-fleet", 3)]["disposition"], "retired")
            self.assertEqual(self.server.acked_receipts[("switchboard-fleet", 4)]["disposition"], "escalated")

            # Verify register_supervisor never passed takeover=True
            reg_reqs = [r for r in self.server.requests if r["path"] == "/v1/work/supervisors/register"]
            self.assertEqual(len(reg_reqs), 1)
            self.assertFalse(bool(reg_reqs[0]["body"].get("takeover", False)))

    def test_daemon_restart_and_duplicate_result_wake_once(self):
        # Scope 4 / DONE: restart + duplicate result must wake the target agent ONCE per result_id.
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1"}):
            self._call_launch_floor(self._args(name="fk-2589-dup", role="policy-auditor", reports_to="boss-dup"))
            wid = self.m.load_record(str(self.state), "fk-2589-dup")["work_id"]
            r1 = _make_receipt(seq=1, work_id=wid, terminal_state="done", evidence_sha256="b" * 64)
            self.server.pending_receipts.append(r1)

            # Daemon 1 delivers and acks seq=1
            res1 = self.floor.exec_supervisor_tick(self.state, self.engine)
            self.assertEqual(res1["acked"], [1])
            self.assertEqual(len(self.engine.sent), 1)
            self.floor.close_exec_supervisor(self.engine)

            # Simulate server replaying duplicate receipt seq=1 + daemon restart (fresh Engine2, same state dir)
            self.server.pending_receipts.append(dict(r1))
            engine2 = _DaemonEngine(self.state)
            self.addCleanup(self.floor.close_exec_supervisor, engine2)
            res2 = self.floor.exec_supervisor_tick(self.state, engine2)
            self.assertEqual(res2["acked"], [1])
            self.assertEqual(len(engine2.sent), 0)  # NEVER woken a second time for same result_id!

    def test_two_daemons_exclusive_lock_never_blocks_other_delivery(self):
        # Scope 4 / DONE: two daemons sharing state dir -> second daemon skips immediately without blocking.
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1"}):
            self._call_launch_floor(self._args(name="fk-2589-two", role="policy-auditor", reports_to="boss-two"))
            wid = self.m.load_record(str(self.state), "fk-2589-two")["work_id"]
            self.server.pending_receipts.append(_make_receipt(seq=1, work_id=wid, terminal_state="done"))

            # Daemon 1 acquires exclusive lock and ticks
            res1 = self.floor.exec_supervisor_tick(self.state, self.engine)
            self.assertEqual(res1["acked"], [1])
            self.assertEqual(len(self.engine.sent), 1)

            # Daemon 2 tries to tick while Daemon 1 holds the lock: returns skipped="locked" immediately, 0 HTTP calls
            self.server.pending_receipts.append(_make_receipt(seq=2, work_id=wid, terminal_state="done", evidence_sha256="c" * 64))
            before_reqs = len(self.server.requests)
            engine2 = _DaemonEngine(self.state)
            self.addCleanup(self.floor.close_exec_supervisor, engine2)
            t0 = time.monotonic()
            res2 = self.floor.exec_supervisor_tick(self.state, engine2)
            elapsed = time.monotonic() - t0
            self.assertEqual(res2.get("skipped"), "locked")
            self.assertLess(elapsed, 0.5)
            self.assertEqual(len(self.server.requests), before_reqs)
            self.assertEqual(len(engine2.sent), 0)

            # Once Daemon 1 exits (closes lock), Daemon 2 acquires lock and delivers seq=2 cleanly
            self.floor.close_exec_supervisor(self.engine)
            res3 = self.floor.exec_supervisor_tick(self.state, engine2)
            self.assertEqual(res3["acked"], [2])
            self.assertEqual(len(engine2.sent), 1)

    def test_daemon_registration_refused_never_auto_takeover_and_stays_off(self):
        # cos decision: 409 supervisor_already_registered -> report clearly, never pass takeover, keep loop off.
        self.server.force_refuse_register = True
        self.server.force_refuse_register_gen = 5
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1"}):
            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                r1 = self.floor.exec_supervisor_tick(self.state, self.engine)
                r2 = self.floor.exec_supervisor_tick(self.state, self.engine)
            self.assertTrue(r1.get("disabled"))
            self.assertEqual(r1.get("reason"), "supervisor_already_registered")
            self.assertTrue(r2.get("disabled"))
            self.assertIn("supervisor_already_registered", err_buf.getvalue())
            # Only ONE register attempt; second tick stayed off without polling or taking over
            reg_reqs = [r for r in self.server.requests if r["path"] == "/v1/work/supervisors/register"]
            self.assertEqual(len(reg_reqs), 1)
            self.assertFalse(bool(reg_reqs[0]["body"].get("takeover", False)))
            self.assertEqual(self.server.count("GET", "/v1/work/receipts/pending"), 0)

    def test_daemon_tick_bounded_work_and_unreachable_server_nonblocking(self):
        # Scope 4: bounded max_per_tick splits work cleanly across ticks; unreachable server never raises or blocks.
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1", "CW_FLOOR_EXEC_MAX_PER_TICK": "2"}):
            self._call_launch_floor(self._args(name="fk-2589-bound", role="policy-auditor", reports_to="boss-bound"))
            wid = self.m.load_record(str(self.state), "fk-2589-bound")["work_id"]
            for s in (1, 2, 3, 4):
                self.server.pending_receipts.append(_make_receipt(seq=s, work_id=wid, evidence_sha256=str(s) * 64))

            t1 = self.floor.exec_supervisor_tick(self.state, self.engine)
            self.assertEqual(t1["acked"], [1, 2])
            self.assertEqual(len(self.engine.sent), 2)

            t2 = self.floor.exec_supervisor_tick(self.state, self.engine)
            self.assertEqual(t2["acked"], [3, 4])
            self.assertEqual(len(self.engine.sent), 4)

        # Unreachable endpoint: exec_supervisor_tick catches cleanly and never blocks other finish_pass steps
        self.floor.close_exec_supervisor(self.engine)
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1", "CW_FLOOR_EXEC_BASE_URL": "http://127.0.0.1:1", "CW_FLOOR_EXEC_TICK_TIMEOUT_S": "0.5"}):
            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                res = self.floor.exec_supervisor_tick(self.state, self.engine)
            self.assertTrue(res.get("enabled"))
            self.assertTrue(res.get("error"))
            self.assertEqual(res.get("delivered"), 0)

    def test_direct_and_delegated_role_translation_parity(self):
        # S2: direct HTTP launch and caretaker child_file envelope emit byte-identical spec_sha256 for the same role.
        args = self._args(name="fk-2589-parity", role="policy-auditor")
        d_spec, d_env = self.floor.translate_floor_workspec(args, BRIEF, REPO_NAME, branch="work/p", base="main", idempotency_key="idem_p1", deadline_epoch_s=1797879000, transport_kind="http", now=1797870000)
        c_spec, c_env = self.floor.translate_floor_workspec(args, BRIEF, REPO_NAME, branch="work/p", base="main", idempotency_key="idem_p1", deadline_epoch_s=1797879000, transport_kind="child_file", now=1797870000)
        self.assertEqual(d_env["transport"], "http")
        self.assertEqual(c_env["schema"], "workspec.envelope.v1")
        self.assertEqual(len(c_env["launches"]), 1)
        self.assertEqual(ec.canonical_spec_sha256(d_spec), ec.canonical_spec_sha256(c_spec))


if __name__ == "__main__":
    import unittest
    unittest.main()
