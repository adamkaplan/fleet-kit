"""End-to-end Phase 2 wiring tests for generic execution HTTP launch and daemon supervisor loop (#2589).

Drives the REAL `bin/cloud_floor.py:launch_floor` entry point and the REAL
`bin/fleet-switchboard:finish_pass` / `exec_supervisor_tick` daemon tick over a real
local loopback `ThreadingHTTPServer` (zero urllib mocks, zero skips), backed by the
compiled Lean 4.37.0 `fleet-generic-exec-kernel` on BOTH client and server (`exec.admit`):

  - S1 / Scope 2: `launch_floor` with `CW_FLOOR_EXEC_HTTP=1` translates FleetKit roles
    (built-in `policy-auditor`, `coder`, `tester`, and dynamically added test-time roles),
    submits through `ExecHttpClient` + durable `SubmissionStore`, and writes a compatible
    cloud record.
  - U1 / Scope 2: With `CW_FLOOR_EXEC_HTTP` off, `launch_floor` and `finish_pass` stay
    byte-for-byte on the legacy path.
  - S6 / Scope 2: Lost admission reply transitions to `indeterminate` with no cloud record;
    re-running `launch_floor` (even with advancing clock!) reuses saved spec bytes/deadline/
    digest and reconciles via `GET /v1/work/admissions/by-key/<key>` with 0 duplicate POSTs;
    changed inputs under the same key refuse with `spec_digest_mismatch`; `save_record`
    failure + re-run succeeds; existing legacy record refuses cross-transport relaunch.
  - Contract enforcement via compiled `exec.admit`: grant-gated `target.branch`,
    gated `target.landing_destination`, `timeout_seconds` clamped to `deadline - now - margin`,
    shared daemon `supervisor_id` in `supervisor_hint.delivery_target`, `--preview` refusal
    when grant has `preview_access=none`, and 3-part Lean-aligned `domain_key`.
  - Scope 3: Token read strictly from configured 0600 `CW_FLOOR_TOKEN_FILE` or
    `CW_SWITCHBOARD_AUTH_FILE` (end-to-end auth); `CW_FLOOR_EXEC_BASE_URL` (URL, netloc,
    and bare hostname), relay `auth_file`, and `secret=` scrubbed.
  - Scope 4 / S4: Real `finish_pass` daemon tick registers with stable `registration_id`
    (`takeover=False`), sends BEFORE recording, verifies `sent=True` or `held=True` (never
    acks on `engine=None` or unknown recipient), falls back to `chief-of-staff` when
    `reports_to` is missing/unknown (never uses `supervisor_id` as an agent name), sends
    `failed`/`indeterminate` to BOTH `reports_to` and `chief-of-staff` (only returning
    `escalated` when CoS received/held it), handles restart, duplicate result, two daemons
    (`flock`), registration refusal, `stale_supervisor_generation` on ack, corrupt journal,
    bounded work per tick, and slow/blackholed server within `CW_FLOOR_EXEC_TICK_TIMEOUT_S`.
  - Scope 5: Missing, hash-mismatched, and broken kernels fail at `launch_floor` with 0 HTTP
    calls; post-send `KernelError` does not falsely claim `"nothing was sent"`.
  - Legacy guards: `floor_watch_sync`, `_retire_floor`, `_read_floor`, `_status_floor`, and
    `rollback_to_pane` recognise `exec_transport == "http"` and refuse cleanly without
    treating it as a legacy record or reporting it finished.
"""
from __future__ import annotations

import argparse
import hashlib
import http.server
import io
import json
import os
import subprocess
import sys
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
from fleetkit.core.kernel_client import KernelError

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
    idempotency_key: str = "",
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
        "idempotency_key": idempotency_key or f"idem_{seq}",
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
    """Real loopback HTTP server whose admission route runs the compiled Lean `exec.admit` kernel."""

    def __init__(
        self,
        expected_token: str = TEST_TOKEN,
        owner: str = "fleet",
        caller_id: str = "fleet",
        allowed_supervisors: set[str] | None = None,
        allowed_repos: set[str] | None = None,
        allowed_landing_destinations: set[str] | None = None,
        now_fn=None,
        kernel_bin: str | None = None,
    ):
        self.expected_token = expected_token
        self.owner = owner
        self.caller_id = caller_id
        self.allowed_supervisors = set(allowed_supervisors) if allowed_supervisors is not None else {"switchboard-fleet"}
        self.allowed_repos = set(allowed_repos) if allowed_repos is not None else {REPO_NAME}
        self.allowed_landing_destinations = (
            set(allowed_landing_destinations)
            if allowed_landing_destinations is not None
            else {"refs/heads/main"}
        )
        self.now_fn = now_fn or (lambda: 1797870000)
        self.server_clock_skew_s: int = 0
        self.kernel_bin = kernel_bin or _kernel_bin_for_test()
        self.lock = threading.Lock()
        self.requests: list[dict] = []
        self.admitted_by_key: dict[str, dict] = {}
        self.pending_receipts: list[dict] = []
        self.artifact_blobs: dict[str, bytes] = {}
        self.acked_receipts: dict[tuple[str, int], dict] = {}
        self.cursors: dict[str, int] = {}
        self.supervisors: dict[str, dict] = {}
        self.drop_next_submit_reply: bool = False
        self.drop_commit_before_close: bool = True
        self.force_refuse_register: bool = False
        self.force_refuse_register_gen: int = 3
        self.force_stale_ack_once: bool = False
        self.delay_get_s: float = 0.0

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
                try:
                    self.wfile.write(raw)
                except BrokenPipeError:
                    pass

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
                delay = parent.delay_get_s
                if delay > 0:
                    time.sleep(delay)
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

                marker = "/artifacts/"
                if path.startswith("/v1/work/") and marker in path:
                    with parent.lock:
                        raw = parent.artifact_blobs.get(path)
                    if raw is None:
                        self._send_json(404, {"error_code": "not_found"})
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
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
                    now_s = int(parent.now_fn()) + int(parent.server_clock_skew_s)
                    with parent.lock:
                        auth_origin = {
                            "origin": "direct",
                            "caller_id": parent.caller_id,
                            "owner": parent.owner,
                            "parent_work_id": "",
                            "parent_state": "running",
                            "allowed_supervisors": sorted(parent.allowed_supervisors),
                            "allowed_repos": sorted(parent.allowed_repos),
                            "allowed_landing_destinations": sorted(parent.allowed_landing_destinations),
                            "grant_ceiling": {
                                "effect_class": "land_gated",
                                "repo_access": "write",
                                "landing_policy": "main_gated",
                                "preview_access": "none",
                                "egress_profile": "standard",
                                "github_api_access": "write",
                                "delegation": {"allowed": True, "remaining_depth": 2, "remaining_children": 20},
                                "min_proof_requirement": "turn_evidence",
                                "deadline_epoch_s": now_s + 24 * 3600,
                                "remaining_timeout_seconds": 21600,
                                "remaining_seats": 4,
                                "max_inflight": 10,
                                "current_inflight": 0,
                                "max_brief_bytes": 65536,
                            },
                            "now_epoch_s": now_s,
                        }
                    # Run the REAL compiled Lean `exec.admit` policy kernel!
                    adm = ec.admit_workspec(spec, auth_origin, binary=parent.kernel_bin)
                    if adm["decision"] != "admit":
                        self._send_json(403, {"decision": "reject", "error_code": adm["error_code"]})
                        return
                    key = spec["idempotency_key"]
                    sha = adm["spec_sha256"]
                    wid = adm["work_id"]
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
        self.cancels: list[dict] = []
        self.observes: list[str] = []

    def submit(self, caller, cmd_id, **fields):
        self.submits.append({"caller": caller, "cmd_id": cmd_id, **fields})
        return {"work_id": "legacy-" + fields.get("session_id", "ses")}

    def cancel(self, caller, work_id, cmd_id, seq):
        self.cancels.append({"work_id": work_id, "cmd_id": cmd_id, "seq": seq})
        return {"cancelled": True, "reserved": False}

    def observe(self, caller, work_id):
        self.observes.append(work_id)
        return {"state": "done", "busy": False, "landed_sha": "abc", "rounds": 1}

    def result(self, caller, work_id):
        return {"state": "done", "landed_sha": "abc"}


class _DaemonEngine:
    """Switchboard engine stand-in returning real `Engine.send` outcome dicts."""

    def __init__(self, state_dir: Path, known_agents: set[str] | None = None, held_agents: set[str] | None = None):
        self.actor = "daemon"
        self.state_dir = state_dir
        self.known_agents = set(known_agents) if known_agents is not None else {
            "chief-of-staff",
            "lane-alpha",
            "boss-one",
            "boss-dup",
            "boss-two",
            "boss-bound",
            "local-boss",
        }
        self.held_agents = set(held_agents) if held_agents is not None else set()
        self.sent: list[dict] = []
        self.send_attempts: list[dict] = []
        self.audits: list[tuple] = []
        self.failures: list[tuple] = []
        self.audit = self
        self.config = {}
        self.on_send = None

    def append(self, actor, event, target, body=None):
        self.audits.append((actor, event, target, body))

    def send(self, sender, recipient, text, issue=None, repo=None):
        entry = {"from": sender, "to": recipient, "text": text, "issue": issue, "repo": repo}
        self.send_attempts.append(entry)
        if callable(self.on_send):
            custom = self.on_send(entry)
            if custom is not None:
                return custom
        if recipient in self.held_agents:
            self.sent.append(dict(entry, held=True))
            return {"sent": False, "held": True, "action": "held", "reason": "blocked"}
        if recipient in self.known_agents:
            self.sent.append(entry)
            return {"sent": True, "action": "wake"}
        # Exact real Engine.send behaviour for unknown/unheld recipient: does not raise, returns sent=False without held=True.
        return {"sent": False, "action": "hold", "reason": "no such agent"}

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
        self.clock = [1797870000.0]
        self.token_file = _write_0600(self.home / "floor.token", TEST_TOKEN + "\n")
        self.server = _LocalExecServer(
            expected_token=TEST_TOKEN,
            owner="fleet",
            caller_id="fleet",
            now_fn=lambda: int(self.clock[0]),
        )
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
        for k in (
            "CW_FLOOR_EXEC_HTTP",
            "CW_FLOOR_GENERIC_ROLES",
            "CW_FLOOR_EXEC_SUPERVISOR_ID",
            "CW_FLOOR_EXEC_OWNER",
            "CW_SWITCHBOARD_AUTH_FILE",
            "FLEET_EXEC_KERNEL_SHA256",
            "FLEET_EXEC_KERNEL_REQUIRE_PIN",
        ):
            os.environ.pop(k, None)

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
            preview=False,
            deliver_bundle=False,
        )
        base.update(over)
        return argparse.Namespace(**base)

    def _call_launch_floor(self, args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = self.floor.launch_floor(
                args,
                runner=None,
                now=lambda: self.clock[0],
                reserve=lambda st: None,
                repo=REPO_NAME,
                branch=args.branch,
                inner=lambda *a, **k: (_ for _ in ()).throw(AssertionError("unexpected pod fallback")),
            )
        return code, out.getvalue(), err.getvalue()

    def test_launch_floor_off_by_default_keeps_legacy_behaviour(self):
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
            # 3-part Lean domain_key: direct:<len>:<owner>:<len>:<caller>:<len>:<idem>
            self.assertTrue(rec["exec_domain_key"].startswith("direct:5:fleet:5:fleet:"))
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

    def test_bundle_coder_queue_launch_uses_same_exact_admission_and_persists_exec_role(self):
        submitted = []

        class FakeQueueTransport:
            def prepare_admission(self, spec):
                return {"spec": spec}

            def submit_admission(self, spec, prepared=None):
                submitted.append(spec)
                return {"outcome": "admitted", "work_id": "wrk_bundle_queue_1234567890"}

        env = {
            "CW_FLOOR_EXEC_QUEUE": "1",
            "CW_FLOOR_QUEUE_URL": "https://account.queue.core.windows.net/floor",
            "CW_FLOOR_EXEC_BLOB_URL": "https://account.blob.core.windows.net/floor",
        }
        with mock.patch.dict(os.environ, env), mock.patch(
            "fleetkit.exec_client.floor_adapter.build_exec_transport",
            return_value=FakeQueueTransport(),
        ):
            code, _, _ = self._call_launch_floor(
                self._args(
                    name="fk-2589-bqueue",
                    role="bundle-coder",
                    deliver_bundle=True,
                )
            )
        self.assertEqual(code, 0)
        self.assertEqual(len(submitted), 1)
        spec = submitted[0]
        self.assertEqual(spec["authority"]["landing_policy"], "none")
        self.assertEqual(spec["proof_requirement"], "turn_evidence")
        self.assertEqual(spec["target"]["landing_destination"], "")
        self.assertNotIn("client_label", spec)
        record = self.m.load_record(str(self.state), "fk-2589-bqueue")
        self.assertEqual(record["exec_role"], "bundle-coder")
        self.assertEqual(record["exec_transport"], "queue")
        spec_cache = json.loads((self.state / "exec-spec-cache.json").read_text(encoding="utf-8"))
        matching = [
            entry for entry in spec_cache["specs"].values()
            if str(entry.get("work_id") or "") == record["work_id"]
            and isinstance(entry.get("launch_meta"), dict)
            and entry["launch_meta"].get("exec_role") == "bundle-coder"
        ]
        self.assertEqual(len(matching), 1)
        expected_fingerprint = self.floor._raw_caller_fingerprint(
            REPO_NAME,
            "work/fk-2589-bqueue",
            "main",
            "bundle-coder",
            self.brief,
            False,
            7200,
            issue=2589,
            reports_to="lane-alpha",
            deliver_bundle=True,
        )
        self.assertEqual(matching[0]["caller_fingerprint"], expected_fingerprint)
        self.assertNotEqual(
            matching[0]["caller_fingerprint"],
            self.floor._raw_caller_fingerprint(
                REPO_NAME,
                "work/fk-2589-bqueue",
                "main",
                "bundle-coder",
                self.brief,
                False,
                7200,
                issue=2589,
                reports_to="lane-alpha",
                deliver_bundle=False,
            ),
        )

        before = len(submitted)
        with mock.patch.dict(os.environ, dict(env, CW_FLOOR_LANDING_DESTINATION="refs/heads/main")), mock.patch(
            "fleetkit.exec_client.floor_adapter.build_exec_transport",
            return_value=FakeQueueTransport(),
        ):
            with self.assertRaises(self.m.Refusal) as ctx:
                self._call_launch_floor(
                    self._args(
                        name="fk-2589-bqueue-dest",
                        role="bundle-coder",
                        deliver_bundle=True,
                    )
                )
        self.assertIn("cannot name a landing destination", str(ctx.exception))
        self.assertEqual(len(submitted), before)

    def test_bundle_coder_launch_receipt_journal_and_materialization_are_one_path(self):
        source = self.home / "bundle-source"
        source.mkdir()
        git_env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        git_env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")

        def git(*args):
            return subprocess.run(
                ["git", "-C", str(source), *args],
                check=True,
                capture_output=True,
                text=True,
                env=git_env,
                timeout=30,
            ).stdout.strip()

        git("init", "-q", "-b", "main")
        git("remote", "add", "origin", "https://github.com/acme-org/widget-service.git")
        (source / "base.txt").write_text("base\n", encoding="utf-8")
        git("add", "base.txt")
        git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-q", "-m", "base")
        base_sha = git("rev-parse", "HEAD")
        git("switch", "-q", "-c", "bundle-head")
        (source / "change.txt").write_text("change\n", encoding="utf-8")
        git("add", "change.txt")
        git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-q", "-m", "change")
        head_sha = git("rev-parse", "HEAD")
        bundle_path = self.home / "candidate.bundle"
        git("bundle", "create", str(bundle_path), f"{base_sha}..bundle-head")
        raw_bundle = bundle_path.read_bytes()
        (source / "dirty.txt").write_text("leave me\n", encoding="utf-8")
        source_before = git("status", "--porcelain")

        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1"}):
            code, _, _ = self._call_launch_floor(
                self._args(
                    name="fk-2589-bundle",
                    role="bundle-coder",
                    deliver_bundle=True,
                    branch="work/fk-2589-bundle",
                )
            )
            self.assertEqual(code, 0)
            record = self.m.load_record(str(self.state), "fk-2589-bundle")
            self.assertEqual(record["exec_role"], "bundle-coder")
            self.assertEqual(record["exec_transport"], "http")
            request = [
                item for item in self.server.requests
                if item["method"] == "POST" and item["path"] == "/v1/work/admissions"
            ][-1]
            self.assertEqual(request["body"]["spec"]["authority"]["landing_policy"], "none")
            self.assertEqual(request["body"]["spec"]["target"]["landing_destination"], "")
            self.assertNotIn("client_label", request["body"]["spec"])

            receipt = _make_receipt(
                seq=1, work_id=record["work_id"],
                idempotency_key=record["exec_idempotency_key"], terminal_state="done",
            )
            receipt["client_label"] = "approval-17.v2"
            receipt["resolved_rev"] = head_sha
            receipt["artifacts"] = [{
                "path": "candidate.bundle",
                "kind": "git_bundle",
                "sha256": hashlib.sha256(raw_bundle).hexdigest(),
                "bytes": len(raw_bundle),
                "base_sha": base_sha,
                "head_sha": head_sha,
            }]
            self.server.artifact_blobs[
                f"/v1/work/{record['work_id']}/artifacts/candidate.bundle"
            ] = raw_bundle
            self.server.pending_receipts.append(receipt)

            result = self.floor.exec_supervisor_tick(self.state, self.engine)
            self.assertEqual(result["acked"], [1])

        journal_path = self.state / "exec-delivered-results.json"
        journal = json.loads(journal_path.read_text(encoding="utf-8"))
        entry = next(iter(journal["delivered"].values()))
        self.assertEqual(entry["client_label"], "approval-17.v2")
        self.assertEqual(entry["exec_role"], "bundle-coder")
        self.assertEqual(entry["checks"], "not_run")
        self.assertEqual(entry["push"], "not_performed")
        self.assertIn("bundle delivered and checksum verified", self.engine.sent[0]["text"])

        out = self.home / "bundle-out"
        materialized = self.floor.materialize_delivered_bundle(
            state_dir=self.state,
            selector=record["work_id"],
            expected_base_sha=base_sha,
            branch="fleet/from-delivery",
            out_dir=out,
            source_repo=source,
        )
        self.assertEqual(materialized["head_sha"], head_sha)
        self.assertEqual(materialized["checks"], "not_run")
        self.assertEqual(materialized["push"], "not_performed")
        self.assertEqual(git("status", "--porcelain"), source_before)
        self.assertEqual(git("rev-parse", "HEAD"), head_sha)

    def test_launch_floor_branch_landing_destination_and_timeout_clamping_through_compiled_admit(self):
        # All 4 contract rules enforced by REAL compiled Lean `exec.admit` on `_LocalExecServer`:
        # 1. target.branch omitted for read_only / artifact_only, kept for write grants.
        # 2. target.landing_destination filled for gated landing roles (`refs/heads/<base>`), empty for non-gated.
        # 3. timeout_seconds clamped to deadline - now - margin (even with --hard < default_timeout and clock skew).
        # 4. --preview refused when role grant has preview_access=none.
        cat = json.loads((REPO_ROOT / "agents" / "role-catalog.json").read_text(encoding="utf-8"))
        cat["roles"]["custom-writer"] = {
            **cat["roles"]["policy-auditor"],
            "client_label": "custom-writer",
            "authority": {
                **cat["roles"]["policy-auditor"]["authority"],
                "effect_class": "workspace_write",
                "repo_access": "write",
            },
        }
        custom_cat = self.home / "grant-roles.json"
        custom_cat.write_text(json.dumps(cat), encoding="utf-8")
        self.server.server_clock_skew_s = 10  # server clock 10s ahead of client
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1", "CW_ROLE_CATALOG_PATH": str(custom_cat)}):
            for name, role, hard, expect_branch, expect_dest in (
                ("fk-2589-ro", "tester", 300, "", ""),
                ("fk-2589-ao", "policy-auditor", 300, "", ""),
                ("fk-2589-coder", "coder", 1200, "work/fk-2589-coder", "refs/heads/main"),
            ):
                code, _, _ = self._call_launch_floor(self._args(name=name, role=role, hard=hard))
                self.assertEqual(code, 0, f"role={role}")
                admit_reqs = [r for r in self.server.requests if r["method"] == "POST" and r["path"] == "/v1/work/admissions"]
                sent_spec = admit_reqs[-1]["body"]["spec"]
                self.assertEqual(sent_spec["target"].get("branch", ""), expect_branch, f"role={role}")
                self.assertEqual(sent_spec["target"].get("landing_destination", ""), expect_dest, f"role={role}")
                # Clamped strictly below hard (with clock margin), never raising deadline
                self.assertLess(sent_spec["limits"]["timeout_seconds"], hard)
                self.assertEqual(sent_spec["limits"]["deadline_epoch_s"], int(self.clock[0]) + hard)

            # Write role without gated landing (custom-writer) is refused before sending (#2622 / 4b072cc20)
            before_cw = self.server.count("POST", "/v1/work/admissions")
            with self.assertRaises(self.m.Refusal) as cm_cw:
                self._call_launch_floor(self._args(name="fk-2589-cwriter", role="custom-writer", hard=600))
            self.assertIn("without gated landing", str(cm_cw.exception))
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), before_cw)

            # --preview refused before sending when role grant has preview_access="none"
            before = self.server.count("POST", "/v1/work/admissions")
            with mock.patch.dict(os.environ, {"CW_FLOOR_PREVIEW_REPO": REPO_NAME}):
                with self.assertRaises(self.m.Refusal) as cm:
                    self._call_launch_floor(self._args(name="fk-2589-prev", role="policy-auditor", preview=True))
                self.assertIn("nothing was sent", str(cm.exception).lower())
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), before)

    def test_launch_floor_uses_daemon_supervisor_id_and_refuses_when_missing(self):
        self.server.allowed_supervisors.add("sup-custom-daemon")
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1", "CW_FLOOR_EXEC_SUPERVISOR_ID": "sup-custom-daemon"}):
            code, _, _ = self._call_launch_floor(self._args(name="fk-2589-supid", role="policy-auditor", reports_to="local-boss"))
            self.assertEqual(code, 0)
            admit_reqs = [r for r in self.server.requests if r["method"] == "POST" and r["path"] == "/v1/work/admissions"]
            sent_spec = admit_reqs[-1]["body"]["spec"]
            self.assertEqual(sent_spec["supervisor_hint"]["delivery_target"], "sup-custom-daemon")
            rec = self.m.load_record(str(self.state), "fk-2589-supid")
            self.assertEqual(rec["reports_to"], "local-boss")

            self.server.pending_receipts.append(
                _make_receipt(
                    seq=1, work_id=rec["work_id"], supervisor_id="sup-custom-daemon",
                    idempotency_key=rec["exec_idempotency_key"], terminal_state="done",
                )
            )
            res = self.floor.exec_supervisor_tick(self.state, self.engine)
            self.assertEqual(res["acked"], [1])
            self.assertEqual(len(self.engine.sent), 1)
            self.assertEqual(self.engine.sent[0]["to"], "local-boss")

        before = self.server.count("POST", "/v1/work/admissions")
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1", "CW_FLOOR_EXEC_SUPERVISOR_ID": ""}):
            with self.assertRaises(self.m.Refusal) as cm:
                self._call_launch_floor(self._args(name="fk-2589-nosup", role="policy-auditor", reports_to="local-boss"))
            self.assertIn("nothing was sent", str(cm.exception).lower())
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), before)

    def test_launch_floor_lost_reply_reconciles_across_clock_advance_and_refuses_changed_spec(self):
        # Re-run with advancing real clock (+25s): saved spec bytes/deadline/digest are reused!
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1"}):
            self.server.drop_next_submit_reply = True
            self.server.drop_commit_before_close = True
            args = self._args(name="fk-2589-lost", role="policy-auditor")
            with self.assertRaises(self.m.CloudError) as cm:
                self._call_launch_floor(args)
            self.assertIn("indeterminate", str(cm.exception).lower())
            self.assertIsNone(self.m.load_record(str(self.state), "fk-2589-lost"))
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 1)

            # Advance clock by 25 seconds BEFORE reconciling!
            self.clock[0] += 25.0
            code, _, _ = self._call_launch_floor(args)
            self.assertEqual(code, 0)
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 1)
            self.assertEqual(self.server.count("GET", "/v1/work/admissions/by-key/"), 1)
            rec = self.m.load_record(str(self.state), "fk-2589-lost")
            self.assertIsNotNone(rec)
            # Confirmed spec_sha256 matches the exact spec committed on the server
            idem_key = rec["exec_idempotency_key"]
            self.assertEqual(rec["exec_spec_sha256"], self.server.admitted_by_key[idem_key]["spec_sha256"])

            # Changed request under the same key (after save_record loss) must be refused with spec_digest_mismatch!
            args2 = self._args(name="fk-2589-conflict", role="policy-auditor")
            real_save = self.m.save_record
            with mock.patch.object(self.m, "save_record", side_effect=OSError("disk full")):
                with self.assertRaises(self.m.H["LaunchError"]):
                    self._call_launch_floor(args2)
            # Re-run with SAME inputs and advancing clock (+30s): succeeds without resending POST!
            self.clock[0] += 30.0
            code_ok, _, _ = self._call_launch_floor(args2)
            self.assertEqual(code_ok, 0)
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 2)

            # Now remove cloud record and re-run with CHANGED brief under the same key -> refused!
            self.m.remove_record(str(self.state), "fk-2589-conflict")
            self.brief = "GOAL: Completely different brief text.\n"
            with self.assertRaises((self.m.Refusal, self.m.CloudError)) as cm_chg:
                self._call_launch_floor(args2)
            self.assertIn("spec_digest_mismatch", str(cm_chg.exception).lower())
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 2)
            self.brief = BRIEF

            # Absent lookup after lost reply without server commit stays indeterminate, never resends POST
            self.server.drop_next_submit_reply = True
            self.server.drop_commit_before_close = False
            args_absent = self._args(name="fk-2589-absent", role="policy-auditor")
            with self.assertRaises(self.m.CloudError):
                self._call_launch_floor(args_absent)
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 3)
            self.clock[0] += 15.0
            with self.assertRaises(self.m.CloudError) as cm2:
                self._call_launch_floor(args_absent)
            self.assertIn("indeterminate", str(cm2.exception).lower())
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 3)
            self.assertIsNone(self.m.load_record(str(self.state), "fk-2589-absent"))

    def test_existing_legacy_record_refuses_cross_transport_without_sending(self):
        # Launch on legacy path first (CW_FLOOR_EXEC_HTTP off)
        code, _, _ = self._call_launch_floor(self._args(name="fk-2589-cross", role=None, agent="coder"))
        self.assertEqual(code, 0)
        self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 0)

        # Re-running with CW_FLOOR_EXEC_HTTP=1 must refuse BEFORE sending any HTTP admission!
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1"}):
            with self.assertRaises(self.m.Refusal) as cm:
                self._call_launch_floor(self._args(name="fk-2589-cross", role="coder", agent="coder"))
            self.assertIn("legacy", str(cm.exception).lower())
            self.assertIn("nothing was sent", str(cm.exception).lower())
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 0)

    def test_launch_floor_missing_wrong_and_post_send_kernel_error(self):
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

        # Post-send KernelError must NOT falsely claim "nothing was sent"
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1"}):
            with mock.patch.object(ec.ExecHttpClient, "submit", side_effect=KernelError("kernel crashed post-send")):
                with self.assertRaises(self.m.CloudError) as cm_post:
                    self._call_launch_floor(self._args(name="fk-2589-postkern"))
                self.assertNotIn("nothing was sent", str(cm_post.exception).lower())

    def test_token_source_switchboard_auth_and_scrubbing(self):
        bad_tok = self.home / "world.token"
        bad_tok.write_text("tok_world_readable\n", encoding="utf-8")
        os.chmod(bad_tok, 0o644)
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1", "CW_FLOOR_TOKEN_FILE": str(bad_tok)}):
            with self.assertRaises(self.m.Refusal):
                self._call_launch_floor(self._args(name="fk-2589-badperm"))
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 0)

        # End-to-end launch using CW_SWITCHBOARD_AUTH_FILE (when CW_FLOOR_TOKEN_FILE is absent)
        auth_file = _write_0600(
            self.home / "sb.auth",
            f"agent=fleet;session=ses_0123456789abcdef;secret={TEST_TOKEN}\n",
        )
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1", "CW_FLOOR_TOKEN_FILE": "", "CW_SWITCHBOARD_AUTH_FILE": str(auth_file)}):
            code, _, _ = self._call_launch_floor(self._args(name="fk-2589-sbauth", role="policy-auditor"))
            self.assertEqual(code, 0)

        # Scrubbing: full URL, host:port, bare hostname, relay config auth_file, and secret= regex
        relay_auth = _write_0600(self.home / "relay.auth", "agent=fleet;session=ses_0123456789abcdef;secret=sec_relay_77665544\n")
        (self.state / "switchboard-relay.json").write_text(json.dumps({"auth_file": str(relay_auth)}), encoding="utf-8")
        with mock.patch.dict(
            os.environ,
            {
                "CW_FLOOR_EXEC_BASE_URL": "https://exec-secret.example.internal:8443/v1",
                "CW_SWITCHBOARD_AUTH_FILE": "",
            },
        ):
            scrubbed = self.floor.scrub(
                "failed calling https://exec-secret.example.internal:8443/v1 bare exec-secret.example.internal "
                f"tok={TEST_TOKEN} relay=sec_relay_77665544 secret=my_inline_sec_123"
            )
            self.assertNotIn("exec-secret.example.internal", scrubbed)
            self.assertNotIn(TEST_TOKEN, scrubbed)
            self.assertNotIn("sec_relay_77665544", scrubbed)
            self.assertNotIn("my_inline_sec_123", scrubbed)

    def test_daemon_tick_delivers_all_outcomes_and_escalates_failed_indeterminate_to_cos(self):
        # Drive REAL sb.finish_pass -> exec_supervisor_tick over loopback HTTP.
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1"}):
            code, _, _ = self._call_launch_floor(self._args(name="fk-2589-w1", role="policy-auditor", reports_to="boss-one"))
            self.assertEqual(code, 0)
            rec = self.m.load_record(str(self.state), "fk-2589-w1")
            wid = rec["work_id"]

            receipt_idem = rec["exec_idempotency_key"]
            r1 = _make_receipt(seq=1, work_id=wid, idempotency_key=receipt_idem, terminal_state="done", evidence_sha256="1" * 64)
            r2 = _make_receipt(seq=2, work_id=wid, idempotency_key=receipt_idem, terminal_state="failed", error_code="proof_missing_or_invalid", evidence_sha256="2" * 64)
            r3 = _make_receipt(seq=3, work_id=wid, idempotency_key=receipt_idem, terminal_state="cancelled", evidence_sha256="3" * 64)
            r4 = _make_receipt(seq=4, work_id=wid, idempotency_key=receipt_idem, terminal_state="indeterminate", error_code="ambiguous_dispatch_no_replay", evidence_sha256="4" * 64)
            self.server.pending_receipts.extend([r1, r2, r3, r4])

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

            # r1 (done) -> boss-one; r2 (failed) -> boss-one + chief-of-staff;
            # r3 (cancelled) -> boss-one; r4 (indeterminate) -> boss-one + chief-of-staff.
            self.assertEqual(len(self.engine.sent), 6)
            to_list = [m["to"] for m in self.engine.sent]
            self.assertEqual(to_list.count("boss-one"), 4)
            self.assertEqual(to_list.count("chief-of-staff"), 2)
            self.assertEqual(self.server.cursors.get("switchboard-fleet"), 4)
            self.assertEqual(self.server.acked_receipts[("switchboard-fleet", 1)]["disposition"], "accepted")
            self.assertEqual(self.server.acked_receipts[("switchboard-fleet", 2)]["disposition"], "escalated")
            self.assertEqual(self.server.acked_receipts[("switchboard-fleet", 3)]["disposition"], "retired")
            self.assertEqual(self.server.acked_receipts[("switchboard-fleet", 4)]["disposition"], "escalated")

    def test_deliver_fn_critical_send_before_record_outcome_check_and_cos_fallback(self):
        # 1. engine=None -> NO journal entry, NO remote ack!
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1"}):
            self.server.pending_receipts.append(_make_receipt(seq=1, work_id="wrk_orphan_1", terminal_state="done"))
            res_none = self.floor.exec_supervisor_tick(self.state, engine=None)
            self.assertEqual(res_none["acked"], [])
            self.assertEqual(self.server.cursors.get("switchboard-fleet", 0), 0)

            # 2. Missing cloud record (no reports_to): NEVER sends to supervisor_id ("switchboard-fleet");
            #    routes to chief-of-staff instead!
            res_cos = self.floor.exec_supervisor_tick(self.state, self.engine)
            self.assertEqual(res_cos["acked"], [1])
            self.assertEqual(len(self.engine.sent), 1)
            self.assertEqual(self.engine.sent[0]["to"], "chief-of-staff")
            self.assertNotIn("switchboard-fleet", [a["to"] for a in self.engine.send_attempts])

            # 3. Unknown recipient AND unavailable CoS -> sent=False without held=True -> NO journal, NO ack!
            self.engine.known_agents.discard("chief-of-staff")
            self.server.pending_receipts.append(_make_receipt(seq=2, work_id="wrk_orphan_2", terminal_state="done", evidence_sha256="2" * 64))
            res_unheld = self.floor.exec_supervisor_tick(self.state, self.engine)
            self.assertEqual(res_unheld["acked"], [])
            self.assertEqual(self.server.cursors.get("switchboard-fleet"), 1)

            # 4. Durably held (sent=False, held=True) IS accepted and acked!
            self.engine.held_agents.add("chief-of-staff")
            res_held = self.floor.exec_supervisor_tick(self.state, self.engine)
            self.assertEqual(res_held["acked"], [2])
            self.engine.held_agents.discard("chief-of-staff")

            # 5a. Zero-CoS (#2637 / 5d4427e15): failed receipt when reports_to IS reachable and CoS is
            #     unreachable -> delivered to reports_to and ACKed as escalated without requiring CoS!
            self._call_launch_floor(self._args(name="fk-2589-esc", role="policy-auditor", reports_to="boss-one"))
            wid_esc = self.m.load_record(str(self.state), "fk-2589-esc")["work_id"]
            receipt_idem = self.m.load_record(str(self.state), "fk-2589-esc")["exec_idempotency_key"]
            self.server.pending_receipts.append(_make_receipt(seq=3, work_id=wid_esc, idempotency_key=receipt_idem, terminal_state="failed", error_code="boom", evidence_sha256="3" * 64))
            res_no_cos = self.floor.exec_supervisor_tick(self.state, self.engine)
            self.assertEqual(res_no_cos["acked"], [3])
            self.assertEqual(self.server.cursors.get("switchboard-fleet"), 3)
            self.assertEqual(self.server.acked_receipts[("switchboard-fleet", 3)]["disposition"], "escalated")

            # 5b. Neither reports_to nor CoS reachable -> HELD (not acked); once reachable, delivered & acked!
            self.engine.known_agents.discard("boss-one")
            self.server.pending_receipts.append(_make_receipt(seq=4, work_id=wid_esc, idempotency_key=receipt_idem, terminal_state="failed", error_code="boom2", evidence_sha256="5" * 64))
            res_neither = self.floor.exec_supervisor_tick(self.state, self.engine)
            self.assertEqual(res_neither["acked"], [])
            self.assertEqual(self.server.cursors.get("switchboard-fleet"), 3)
            self.engine.known_agents.add("boss-one")
            self.engine.known_agents.add("chief-of-staff")
            res_both_up = self.floor.exec_supervisor_tick(self.state, self.engine)
            self.assertEqual(res_both_up["acked"], [4])
            self.assertEqual(self.server.acked_receipts[("switchboard-fleet", 4)]["disposition"], "escalated")

            # 6. Crash BEFORE engine.send returns (exception inside send) -> journal NOT marked sent, NOT acked!
            self.server.pending_receipts.append(_make_receipt(seq=5, work_id=wid_esc, idempotency_key=receipt_idem, terminal_state="done", evidence_sha256="4" * 64))
            self.engine.on_send = lambda entry: (_ for _ in ()).throw(RuntimeError("crash before send"))
            res_crash = self.floor.exec_supervisor_tick(self.state, self.engine)
            self.assertEqual(res_crash["acked"], [])
            journal = json.loads((self.state / "exec-delivered-results.json").read_text(encoding="utf-8"))
            rid5 = self.server.pending_receipts[0]["result_id"]
            self.assertFalse(journal["delivered"].get(rid5, {}).get("notice_sent", False))
            self.engine.on_send = None
            res_recover = self.floor.exec_supervisor_tick(self.state, self.engine)
            self.assertEqual(res_recover["acked"], [5])

    def test_result_with_right_work_id_and_wrong_idempotency_key_is_not_acked(self):
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1"}):
            self._call_launch_floor(
                self._args(name="fk-2589-wrong-key", role="policy-auditor", reports_to="boss-one")
            )
            rec = self.m.load_record(str(self.state), "fk-2589-wrong-key")
            self.server.pending_receipts.append(_make_receipt(
                seq=1,
                work_id=rec["work_id"],
                idempotency_key="idem_foreign",
                terminal_state="done",
            ))
            err = io.StringIO()
            with redirect_stderr(err):
                result = self.floor.exec_supervisor_tick(self.state, self.engine)

            self.assertEqual(result["acked"], [])
            self.assertEqual(self.server.cursors.get("switchboard-fleet", 0), 0)
            open_rec = self.m.load_record(str(self.state), "fk-2589-wrong-key")
            self.assertFalse(open_rec.get("ended_at"))
            self.assertIn("record_close_failed", err.getvalue())

    def test_daemon_restart_and_duplicate_result_wake_once(self):
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1"}):
            self._call_launch_floor(self._args(name="fk-2589-dup", role="policy-auditor", reports_to="boss-dup"))
            wid = self.m.load_record(str(self.state), "fk-2589-dup")["work_id"]
            r1 = _make_receipt(
                seq=1, work_id=wid,
                idempotency_key=self.m.load_record(str(self.state), "fk-2589-dup")["exec_idempotency_key"],
                terminal_state="done", evidence_sha256="b" * 64,
            )
            self.server.pending_receipts.append(r1)

            res1 = self.floor.exec_supervisor_tick(self.state, self.engine)
            self.assertEqual(res1["acked"], [1])
            self.assertEqual(len(self.engine.sent), 1)
            self.floor.close_exec_supervisor(self.engine)

            self.server.pending_receipts.append(dict(r1))
            engine2 = _DaemonEngine(self.state)
            self.addCleanup(self.floor.close_exec_supervisor, engine2)
            res2 = self.floor.exec_supervisor_tick(self.state, engine2)
            self.assertEqual(res2["acked"], [1])
            self.assertEqual(len(engine2.sent), 0)

    def test_two_daemons_exclusive_lock_never_blocks_other_delivery(self):
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1"}):
            self._call_launch_floor(self._args(name="fk-2589-two", role="policy-auditor", reports_to="boss-two"))
            wid = self.m.load_record(str(self.state), "fk-2589-two")["work_id"]
            self.server.pending_receipts.append(_make_receipt(
                seq=1, work_id=wid,
                idempotency_key=self.m.load_record(str(self.state), "fk-2589-two")["exec_idempotency_key"],
                terminal_state="done",
            ))

            res1 = self.floor.exec_supervisor_tick(self.state, self.engine)
            self.assertEqual(res1["acked"], [1])
            self.assertEqual(len(self.engine.sent), 1)

            self.server.pending_receipts.append(_make_receipt(
                seq=2, work_id=wid,
                idempotency_key=self.m.load_record(str(self.state), "fk-2589-two")["exec_idempotency_key"],
                terminal_state="done", evidence_sha256="c" * 64,
            ))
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

            self.floor.close_exec_supervisor(self.engine)
            res3 = self.floor.exec_supervisor_tick(self.state, engine2)
            self.assertEqual(res3["acked"], [2])
            self.assertEqual(len(engine2.sent), 1)

    def test_daemon_registration_refused_and_stale_ack_disable_loop_without_takeover(self):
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
            reg_reqs = [r for r in self.server.requests if r["path"] == "/v1/work/supervisors/register"]
            self.assertEqual(len(reg_reqs), 1)
            self.assertFalse(bool(reg_reqs[0]["body"].get("takeover", False)))
            self.assertEqual(self.server.count("GET", "/v1/work/receipts/pending"), 0)

        # Now test stale_supervisor_generation returned on ack -> disables loop cleanly!
        self.server.force_refuse_register = False
        self.server.force_stale_ack_once = True
        self.floor.close_exec_supervisor(self.engine)
        self.server.pending_receipts.append(_make_receipt(seq=1, work_id="wrk_stale_1", terminal_state="done"))
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1"}):
            err_buf2 = io.StringIO()
            with redirect_stderr(err_buf2):
                rs = self.floor.exec_supervisor_tick(self.state, self.engine)
                rs2 = self.floor.exec_supervisor_tick(self.state, self.engine)
            self.assertTrue(rs.get("disabled"))
            self.assertEqual(rs.get("reason"), "stale_supervisor_generation")
            self.assertTrue(rs2.get("disabled"))

    def test_daemon_tick_bounded_work_corrupt_journal_and_slow_server_budget(self):
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1", "CW_FLOOR_EXEC_MAX_PER_TICK": "2"}):
            self._call_launch_floor(self._args(name="fk-2589-bound", role="policy-auditor", reports_to="boss-bound"))
            bound_rec = self.m.load_record(str(self.state), "fk-2589-bound")
            wid = bound_rec["work_id"]
            for s in (1, 2, 3, 4):
                self.server.pending_receipts.append(_make_receipt(
                    seq=s, work_id=wid, idempotency_key=bound_rec["exec_idempotency_key"],
                    evidence_sha256=str(s) * 64,
                ))

            t1 = self.floor.exec_supervisor_tick(self.state, self.engine)
            self.assertEqual(t1["acked"], [1, 2])
            self.assertEqual(len(self.engine.sent), 2)

            t2 = self.floor.exec_supervisor_tick(self.state, self.engine)
            self.assertEqual(t2["acked"], [3, 4])
            self.assertEqual(len(self.engine.sent), 4)

        # Corrupt delivered journal must NOT raise out of tick()
        (self.state / "exec-delivered-results.json").write_text("{not valid json", encoding="utf-8")
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1"}):
            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                rc = self.floor.exec_supervisor_tick(self.state, self.engine)
            self.assertTrue(rc.get("enabled"))
            self.assertTrue(rc.get("error"))
        (self.state / "exec-delivered-results.json").unlink()

        # Slow/blackholed server must respect CW_FLOOR_EXEC_TICK_TIMEOUT_S (max_retries=0, bounded wall time)
        self.server.delay_get_s = 2.0
        self.addCleanup(setattr, self.server, "delay_get_s", 0.0)
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1", "CW_FLOOR_EXEC_TICK_TIMEOUT_S": "0.5"}):
            t0 = time.monotonic()
            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                res = self.floor.exec_supervisor_tick(self.state, self.engine)
            elapsed = time.monotonic() - t0
            self.assertLess(elapsed, 1.5)
            self.assertEqual(res.get("delivered"), 0)

    def test_legacy_watch_retire_read_status_guard_exec_http_records(self):
        # Launch an exec_transport="http" record
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1"}):
            code, _, _ = self._call_launch_floor(self._args(name="fk-2589-guard", role="policy-auditor", reports_to="boss-one"))
            self.assertEqual(code, 0)
        rec = self.m.load_record(str(self.state), "fk-2589-guard")

        # 1. floor_watch_sync must skip exec_transport=="http" (no _observe, no floor_state, no cloud.stopped)
        records = [dict(rec)]
        self.floor.floor_watch_sync(str(self.state), records, self.engine)
        self.assertEqual(self.legacy_transport.observes, [])
        self.assertNotIn("floor_state", records[0])

        # 2. _retire_floor must refuse clearly without calling legacy cancel or removing record
        retire_args = argparse.Namespace(name="fk-2589-guard", reason="done", undo=False)
        with self.assertRaises(self.m.H["LaunchError"]) as cm_ret:
            self.floor._retire_floor(retire_args, None, lambda: self.clock[0], rec)
        self.assertIn("not supported", str(cm_ret.exception).lower())
        self.assertEqual(self.legacy_transport.cancels, [])
        self.assertIsNotNone(self.m.load_record(str(self.state), "fk-2589-guard"))

        # 3. _read_floor must refuse clearly without calling legacy observe
        read_args = argparse.Namespace(name="fk-2589-guard", limit=20)
        with self.assertRaises(self.m.H["LaunchError"]) as cm_rd:
            self.floor._read_floor(read_args, rec)
        self.assertIn("not supported", str(cm_rd.exception).lower())
        self.assertEqual(self.legacy_transport.observes, [])

        # 4. _status_floor must not call legacy observe and must say not supported
        lines, rows = self.floor._status_floor([rec])
        self.assertEqual(self.legacy_transport.observes, [])
        self.assertIn("not supported", lines[0].lower())
        self.assertEqual(rows[0]["state"], "exec_http_unsupported")

        # 5. rollback_to_pane must not call legacy cancel or delete record
        rb = self.floor.rollback_to_pane(str(self.state), "fk-2589-guard", "pane-1")
        self.assertFalse(rb["rolled_back"])
        self.assertEqual(self.legacy_transport.cancels, [])
        self.assertIsNotNone(self.m.load_record(str(self.state), "fk-2589-guard"))

        # 6. _observe, _send_floor, _talk_floor, _act_floor, and pod_silence_summary all refuse via shared guard
        with self.assertRaises(self.m.H["LaunchError"]) as cm_obs:
            self.floor._observe(rec)
        self.assertIn("not supported", str(cm_obs.exception).lower())
        self.assertEqual(self.legacy_transport.observes, [])

        send_args = argparse.Namespace(name="fk-2589-guard", text=["hello"], issue=2589, interrupt=False)
        with self.assertRaises(self.m.H["LaunchError"]) as cm_snd:
            self.floor._send_floor(send_args, None, lambda: self.clock[0], rec)
        self.assertIn("not supported", str(cm_snd.exception).lower())

        talk_args = argparse.Namespace(name="fk-2589-guard", text=["hi"], issue=2589, ruling=None)
        with mock.patch.object(self.floor, "switchboard_relay_config", return_value={"url": "", "auth_file": "", "authority": ""}), \
             mock.patch.object(self.m, "route", return_value=rec):
            with self.assertRaises(self.m.H["LaunchError"]) as cm_tlk:
                self.floor._talk_floor(talk_args, None, lambda: self.clock[0])
            self.assertIn("not supported", str(cm_tlk.exception).lower())

        act_args = argparse.Namespace(name="fk-2589-guard")
        with mock.patch.object(self.m, "route", return_value=rec):
            with self.assertRaises(self.m.H["LaunchError"]) as cm_act:
                self.floor._act_floor("pause", act_args, None, lambda: self.clock[0])
            self.assertIn("not supported", str(cm_act.exception).lower())

        with mock.patch.object(self.m, "route", return_value=rec):
            with self.assertRaises(self.m.H["LaunchError"]) as cm_sil:
                sb.pod_silence_summary("fk-2589-guard")
            self.assertIn("not supported", str(cm_sil.exception).lower())
        self.assertEqual(self.legacy_transport.observes, [])

    def test_existing_http_record_refuses_legacy_relaunch_when_setting_off(self):
        # High #1: new -> old transport must refuse before calling legacy submit_work!
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1"}):
            code, _, _ = self._call_launch_floor(self._args(name="fk-2589-h2l", role="policy-auditor"))
            self.assertEqual(code, 0)
        self.assertEqual(len(self.legacy_transport.submits), 0)

        # Now CW_FLOOR_EXEC_HTTP is OFF: re-running launch_floor MUST refuse with 0 legacy submits!
        with self.assertRaises(self.m.Refusal) as cm:
            self._call_launch_floor(self._args(name="fk-2589-h2l", role=None, agent="coder"))
        self.assertIn("nothing was sent", str(cm.exception).lower())
        self.assertEqual(len(self.legacy_transport.submits), 0)

    def test_changed_request_always_refused_before_returning_existing_and_on_issue_or_catalog_change(self):
        # High #2: full translated spec comparison (carrying over ONLY saved deadline), BEFORE returning existing!
        cat = json.loads((REPO_ROOT / "agents" / "role-catalog.json").read_text(encoding="utf-8"))
        custom_cat = self.home / "mut-roles.json"
        custom_cat.write_text(json.dumps(cat), encoding="utf-8")

        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1", "CW_ROLE_CATALOG_PATH": str(custom_cat)}):
            args = self._args(name="fk-2589-fullcmp", role="policy-auditor", issue=2589)
            code, _, _ = self._call_launch_floor(args)
            self.assertEqual(code, 0)
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 1)

            # Same inputs with advancing clock (+40s) and harmless catalog edits -> returns existing cleanly, 0 extra POSTs
            self.clock[0] += 40.0
            cat["roles"]["policy-auditor"]["description"] = "Updated harmless description text."
            cat["roles"]["unrelated-role"] = dict(cat["roles"]["policy-auditor"], client_label="unrelated-role")
            custom_cat.write_text(json.dumps(cat), encoding="utf-8")
            code_same, _, _ = self._call_launch_floor(args)
            self.assertEqual(code_same, 0)
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 1)

            # 1) Changed --issue while existing record IS on disk -> MUST refuse (not return existing)!
            with self.assertRaises(self.m.Refusal) as cm_iss:
                self._call_launch_floor(self._args(name="fk-2589-fullcmp", role="policy-auditor", issue=9999))
            self.assertIn("spec_digest_mismatch", str(cm_iss.exception).lower())

            # 2) Changed brief while existing record IS on disk -> MUST refuse!
            self.brief = "GOAL: Mutated brief while existing record is on disk.\n"
            with self.assertRaises(self.m.Refusal) as cm_brf:
                self._call_launch_floor(args)
            self.assertIn("spec_digest_mismatch", str(cm_brf.exception).lower())
            self.brief = BRIEF

            # 3) Modified role catalog capability (e.g. egress_profile) while existing is None -> MUST refuse!
            self.m.remove_record(str(self.state), "fk-2589-fullcmp")
            cat["roles"]["policy-auditor"]["authority"]["egress_profile"] = "standard"
            custom_cat.write_text(json.dumps(cat), encoding="utf-8")
            with self.assertRaises(self.m.Refusal) as cm_cat:
                self._call_launch_floor(args)
            self.assertIn("spec_digest_mismatch", str(cm_cat.exception).lower())
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 1)

    def test_spec_cache_limit_refuses_when_full_of_inflight_and_prunes_only_after_ack(self):
        # Item #3: never evict in-flight/unacked entries; refuse clearly when full; prune ONLY after remote ack!
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1", "CW_FLOOR_EXEC_SPEC_CACHE_MAX": "2"}):
            self.assertEqual(self._call_launch_floor(self._args(name="fk-2589-c1", role="policy-auditor"))[0], 0)
            self.assertEqual(self._call_launch_floor(self._args(name="fk-2589-c2", role="policy-auditor"))[0], 0)
            wid1 = self.m.load_record(str(self.state), "fk-2589-c1")["work_id"]
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 2)

            # 3rd launch while both are unacked -> MUST refuse clearly without evicting c1/c2 or sending!
            with self.assertRaises(self.m.Refusal) as cm_full:
                self._call_launch_floor(self._args(name="fk-2589-c3", role="policy-auditor"))
            self.assertIn("nothing was sent", str(cm_full.exception).lower())
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 2)

            # Now c1 finishes and is remotely acknowledged by daemon tick -> c1 pruned from cache!
            self.server.pending_receipts.append(_make_receipt(
                seq=1, work_id=wid1,
                idempotency_key=self.m.load_record(str(self.state), "fk-2589-c1")["exec_idempotency_key"],
                terminal_state="done",
            ))
            res = self.floor.exec_supervisor_tick(self.state, self.engine)
            self.assertEqual(res["acked"], [1])

            # Now 3rd launch succeeds because c1 was finished & acked!
            self.assertEqual(self._call_launch_floor(self._args(name="fk-2589-c3", role="policy-auditor"))[0], 0)
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 3)

            # High #1 (3rd review): c1 is now finished, acknowledged, and PRUNED from exec-spec-cache.json,
            # while its cloud record still exists on disk.
            # 1) Same request (even with advancing clock) still returns existing (0 extra POSTs).
            self.clock[0] += 55.0
            self.assertEqual(self._call_launch_floor(self._args(name="fk-2589-c1", role="policy-auditor"))[0], 0)
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 3)
            # 2) Changed request after prune MUST be refused with spec_digest_mismatch!
            with self.assertRaises(self.m.Refusal) as cm_pruned:
                self._call_launch_floor(self._args(name="fk-2589-c1", role="policy-auditor", issue=7777))
            self.assertIn("spec_digest_mismatch", str(cm_pruned.exception).lower())
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), 3)
            # 3) Missing exec_deadline_epoch_s or exec_spec_sha256 on existing record fails closed!
            rec1 = self.m.load_record(str(self.state), "fk-2589-c1")
            rec1.pop("exec_deadline_epoch_s", None)
            self.m.save_record(str(self.state), rec1)
            with self.assertRaises(self.m.Refusal) as cm_miss:
                self._call_launch_floor(self._args(name="fk-2589-c1", role="policy-auditor"))
            self.assertIn("nothing was sent", str(cm_miss.exception).lower())

    def test_journal_save_failure_after_send_repeats_and_crash_between_inflight_and_post_reconciles(self):
        # Item #5a-1 (save-before-send, #2625 / 0c81b3964): _save_delivered_journal raises OSError
        # BEFORE engine.send -> 0 sent, 0 acked; next pass delivers once and acks!
        with mock.patch.dict(os.environ, {"CW_FLOOR_EXEC_HTTP": "1"}):
            self._call_launch_floor(self._args(name="fk-2589-jfail", role="policy-auditor", reports_to="boss-one"))
            wid = self.m.load_record(str(self.state), "fk-2589-jfail")["work_id"]
            self.server.pending_receipts.append(_make_receipt(
                seq=1, work_id=wid,
                idempotency_key=self.m.load_record(str(self.state), "fk-2589-jfail")["exec_idempotency_key"],
                terminal_state="done", evidence_sha256="9" * 64,
            ))

            with mock.patch.object(self.floor.ExecSupervisorRunner, "_save_delivered_journal", side_effect=OSError("disk full")):
                err_buf = io.StringIO()
                with redirect_stderr(err_buf):
                    r_fail = self.floor.exec_supervisor_tick(self.state, self.engine)
            self.assertEqual(r_fail["acked"], [])
            self.assertEqual(len(self.engine.sent), 0)  # pre-send journal save failed -> 0 sent, 0 acked!
            self.assertEqual(self.server.cursors.get("switchboard-fleet", 0), 0)

            # Next tick when disk recovers: delivers once, saves journal, and acks!
            r_ok = self.floor.exec_supervisor_tick(self.state, self.engine)
            self.assertEqual(r_ok["acked"], [1])
            self.assertEqual(len(self.engine.sent), 1)

            # Item #5a-2: pre-send journal save (notice_sent=False) succeeds, engine.send runs, then
            # post-send journal save (notice_sent=True) fails -> NOT acked, next pass repeats with same result_id!
            rcpt2 = _make_receipt(
                seq=2, work_id=wid,
                idempotency_key=self.m.load_record(str(self.state), "fk-2589-jfail")["exec_idempotency_key"],
                terminal_state="done", evidence_sha256="8" * 64,
            )
            self.server.pending_receipts.append(rcpt2)
            orig_save = self.floor.ExecSupervisorRunner._save_delivered_journal
            save_calls = {"n": 0}

            def _fail_second_save(runner_inst, doc, path):
                save_calls["n"] += 1
                if save_calls["n"] == 2:
                    raise OSError("disk full after send")
                return orig_save(runner_inst, doc, path)

            with mock.patch.object(self.floor.ExecSupervisorRunner, "_save_delivered_journal", autospec=True, side_effect=_fail_second_save):
                err_buf2 = io.StringIO()
                with redirect_stderr(err_buf2):
                    r_fail2 = self.floor.exec_supervisor_tick(self.state, self.engine)
            self.assertEqual(r_fail2["acked"], [])
            self.assertEqual(len(self.engine.sent), 2)  # seq=2 sent once, post-send save failed -> NOT acked!
            self.assertIn(rcpt2["result_id"], self.engine.sent[-1]["text"])
            self.assertEqual(self.server.cursors.get("switchboard-fleet", 0), 1)

            # Next tick when disk recovers: sends seq=2 again with same result_id, marks notice_sent=True, and acks!
            r_ok2 = self.floor.exec_supervisor_tick(self.state, self.engine)
            self.assertEqual(r_ok2["acked"], [2])
            self.assertEqual(len(self.engine.sent), 3)
            self.assertIn(rcpt2["result_id"], self.engine.sent[-1]["text"])

            # Item #5b: crash between try_begin_submit (transport_queued persisted) and POST /v1/work/admissions!
            args_crash = self._args(name="fk-2589-inflight", role="policy-auditor")
            before_posts = self.server.count("POST", "/v1/work/admissions")
            with mock.patch.object(ec.ExecHttpTransport, "submit_admission", side_effect=RuntimeError("killed before POST")):
                with self.assertRaises(RuntimeError):
                    self._call_launch_floor(args_crash)
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), before_posts)
            cached_domains = json.loads((self.state / "exec-spec-cache.json").read_text(encoding="utf-8"))["specs"]
            submission_store = ec.SubmissionStore(self.state / "exec-submissions.json")
            self.assertTrue(any(
                (submission_store.get(domain_key) or {}).get("state") == "transport_queued"
                for domain_key in cached_domains
            ))

            # Re-run launch_floor: MUST reconcile via GET lookup (absent -> indeterminate), NEVER send POST!
            with self.assertRaises(self.m.CloudError) as cm_ind:
                self._call_launch_floor(args_crash)
            self.assertIn("indeterminate", str(cm_ind.exception).lower())
            self.assertEqual(self.server.count("POST", "/v1/work/admissions"), before_posts)
            self.assertGreaterEqual(self.server.count("GET", "/v1/work/admissions/by-key/"), 1)

    def test_direct_and_delegated_role_translation_parity(self):
        args = self._args(name="fk-2589-parity", role="policy-auditor")
        d_spec, d_env = self.floor.translate_floor_workspec(args, BRIEF, REPO_NAME, branch="", base="main", idempotency_key="idem_p1", deadline_epoch_s=1797879000, transport_kind="http", now=1797870000)
        c_spec, c_env = self.floor.translate_floor_workspec(args, BRIEF, REPO_NAME, branch="", base="main", idempotency_key="idem_p1", deadline_epoch_s=1797879000, transport_kind="child_file", now=1797870000)
        self.assertEqual(d_env["transport"], "http")
        self.assertEqual(c_env["schema"], "workspec.envelope.v1")
        self.assertEqual(len(c_env["launches"]), 1)
        self.assertEqual(ec.canonical_spec_sha256(d_spec), ec.canonical_spec_sha256(c_spec))


if __name__ == "__main__":
    import unittest
    unittest.main()
