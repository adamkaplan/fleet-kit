"""Failing-first regression tests for PR #2591 review findings #1-#12 (High and Medium).

Uses independent execution-platform HTTP contract fixtures (zero imports of
`fleetkit.exec_client.codec` inside the stand-in server) so wire mismatches surface.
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
import urllib.parse
import urllib.request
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

_REAL_BIN = REPO_ROOT / "fsm" / "generic-exec-kernel" / ".lake" / "build" / "bin" / "fleet-generic-exec-kernel"
_FAKE_BIN = REPO_ROOT / "tests" / "fixtures" / "fake_generic_exec_kernel.py"
TEST_TOKEN = "tok_findings_synthetic_0123456789"
_SERVER_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


def _kernel_bin_for_test() -> str:
    env_bin = os.environ.get("FLEET_EXEC_KERNEL_BIN")
    if env_bin and os.path.isfile(env_bin) and os.access(env_bin, os.X_OK):
        return env_bin
    if _REAL_BIN.is_file() and os.access(str(_REAL_BIN), os.X_OK):
        return str(_REAL_BIN)
    return str(_FAKE_BIN)


def _sample_spec(op_id: str = "op_f1", idem_key: str = "idem:scope:1") -> dict:
    return ec.translate_role_to_workspec(
        role_name="policy-auditor",
        operation_id=op_id,
        idempotency_key=idem_key,
        repo="acme-org/widget-service",
        ref="main",
        brief_text="Audit repository policy compliance and emit report.",
        deadline_epoch_s=1797876000,
        supervisor_delivery_target="supervisor-alpha",
    )


def _contract_receipt(
    *,
    seq: int,
    owner: str = "acme-owner",
    supervisor_id: str = "supervisor-alpha",
    supervisor_generation: int = 1,
    work_id: str = "wrk_0123456789abcdef012345",
    terminal_state: str = "done",
    evidence_sha256: str = "a" * 64,
) -> dict:
    raw = f"{work_id}:{seq}:{terminal_state}:{evidence_sha256}".encode("utf-8")
    rid = "res_" + hashlib.sha256(raw).hexdigest()[:24]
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
        "summary": "completed",
        "acked": False,
        "ack_disposition": "",
        "ack_generation": 0,
    }


def _start_contract_server(handler_fn):
    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):  # noqa: A002
            return

        def _dispatch(self, method: str) -> None:
            clen = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(clen) if clen > 0 else b""
            status, payload = handler_fn(method, self.path, dict(self.headers), body)
            raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):  # noqa: N802
            self._dispatch("GET")

        def do_POST(self):  # noqa: N802
            self._dispatch("POST")

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}"


class TestExecTransportFindings(Base):
    def setUp(self):
        super().setUp()
        self._kpatch = mock.patch.dict(os.environ, {"FLEET_EXEC_KERNEL_BIN": _kernel_bin_for_test()})
        self._kpatch.start()
        self.addCleanup(self._kpatch.stop)

    def test_f01_env_proxy_never_intercepts_credentials(self):
        proxy_hits = []
        real_hits = []

        def _proxy(method, path, headers, body):
            proxy_hits.append((method, path, headers.get("Authorization")))
            return 200, {"owner": "acme-owner", "supervisor_id": "supervisor-alpha", "receipts": []}

        def _real(method, path, headers, body):
            real_hits.append((method, path))
            return 200, {"owner": "acme-owner", "supervisor_id": "supervisor-alpha", "receipts": []}

        psrv, purl = _start_contract_server(_proxy)
        rsrv, rurl = _start_contract_server(_real)
        self.addCleanup(psrv.server_close)
        self.addCleanup(psrv.shutdown)
        self.addCleanup(rsrv.server_close)
        self.addCleanup(rsrv.shutdown)

        with mock.patch.dict(os.environ, {"HTTP_PROXY": purl, "http_proxy": purl, "ALL_PROXY": purl, "NO_PROXY": "", "no_proxy": ""}):
            transport = ec.ExecHttpTransport(base_url=rurl, token_provider=lambda: TEST_TOKEN)
            proxy_handlers = [h for h in transport._opener.handlers if isinstance(h, urllib.request.ProxyHandler)]
            for ph in proxy_handlers:
                self.assertEqual(ph.proxies, {})
            self.assertEqual(transport.fetch_pending_receipts(), [])
        self.assertEqual(proxy_hits, [])
        self.assertEqual(len(real_hits), 1)

    def test_f02_submit_persists_in_flight_before_network_send(self):
        post_count = [0]
        spec = _sample_spec(op_id="op_crash_1", idem_key="idem_crash_1")
        spec_sha = ec.canonical_spec_sha256(spec)
        dk = "direct:10:acme-owner:12:caller-alpha:12:idem_crash_1"

        def _srv(method, path, headers, body):
            if method == "POST" and path == "/v1/work/admissions":
                post_count[0] += 1
                return 201, {"decision": "admit", "work_id": "wrk_committed_after_crash", "state": "running", "error_code": ""}
            if method == "GET" and path.startswith("/v1/work/admissions/by-key/"):
                idem = urllib.parse.unquote(path[len("/v1/work/admissions/by-key/"):])
                return 200, {
                    "schema": "workspec.lookup.v1",
                    "lookup_status": "admitted",
                    "idempotency_key": idem,
                    "work_id": "wrk_committed_after_crash",
                    "state": "running",
                    "spec_sha256": spec_sha,
                    "first_operation_id": "op_crash_1",
                    "last_operation_id": "op_crash_1",
                    "resolved_rev": "",
                    "result_id": "",
                }
            return 404, {"decision": "reject", "error_code": "invalid_schema_version"}

        srv, base_url = _start_contract_server(_srv)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        transport = ec.ExecHttpTransport(base_url=base_url, token_provider=lambda: TEST_TOKEN)

        with tempfile.TemporaryDirectory() as td:
            store_path = Path(td) / "sub.json"
            client = ec.ExecHttpClient(transport=transport, store=ec.SubmissionStore(store_path))

            orig_submit = transport.submit_admission
            state_seen_at_send = []

            def _crash_after_send(s):
                # State MUST ALREADY be persisted as transport_queued before/at send!
                on_disk = ec.SubmissionStore(store_path).get(dk)
                state_seen_at_send.append(on_disk["state"] if on_disk else None)
                orig_submit(s)
                raise RuntimeError("simulated hard crash after HTTP send")

            with mock.patch.object(transport, "submit_admission", side_effect=_crash_after_send):
                with self.assertRaises(RuntimeError):
                    client.submit(spec, dk)

            self.assertEqual(state_seen_at_send, ["transport_queued"])
            self.assertEqual(post_count[0], 1)

            # After restart, blind submit MUST be refused with 0 new POSTs
            restarted = ec.ExecHttpClient(transport=transport, store=ec.SubmissionStore(store_path))
            r_retry = restarted.submit(spec, dk)
            self.assertFalse(r_retry["http_called"])
            self.assertEqual(r_retry["decision"]["error_code"], "ambiguous_dispatch_no_replay")
            self.assertEqual(post_count[0], 1)

            # Lookup reconciles transport_queued / indeterminate -> admitted
            rec = restarted.reconcile("idem_crash_1", dk, spec_sha)
            self.assertEqual(rec["decision"]["next_state"], "admitted")
            self.assertEqual(rec["decision"]["work_id"], "wrk_committed_after_crash")

    def test_f03_supervisor_registration_contract_no_generation_field_no_accidental_takeover_no_retry(self):
        # Rule 5: client cannot choose generation; unknown field rejected
        with self.assertRaises(ec.CodecError) as ctx_gen:
            ec.validate_supervisor_register_envelope({
                "schema": "workspec.supervisor_register.v1",
                "supervisor_id": "supervisor-alpha",
                "registration_id": "reg_inst_1",
                "generation": 2,
            })
        self.assertEqual(ctx_gen.exception.code, "unknown_field")

        # Rule 1: registration_id is required
        with self.assertRaises(ec.CodecError):
            ec.validate_supervisor_register_envelope({
                "schema": "workspec.supervisor_register.v1",
                "supervisor_id": "supervisor-alpha",
            })

        reg_state = {"active_gen": 0, "reg_id": "", "calls": 0, "fail_503": False}

        def _srv(method, path, headers, body):
            if method == "POST" and path == "/v1/work/supervisors/register":
                reg_state["calls"] += 1
                if reg_state["fail_503"]:
                    return 503, {"decision": "reject", "error_code": "service_unavailable"}
                req = json.loads(body.decode("utf-8"))
                rid = req["registration_id"]
                takeover = bool(req.get("takeover", False))
                exp_gen = req.get("expected_generation")
                if reg_state["active_gen"] == 0:
                    reg_state["active_gen"] = 1
                    reg_state["reg_id"] = rid
                    return 200, {"decision": "registered", "owner": "acme-owner", "supervisor_id": "supervisor-alpha", "active_generation": 1, "error_code": ""}
                if rid == reg_state["reg_id"]:
                    return 200, {"decision": "registered", "owner": "acme-owner", "supervisor_id": "supervisor-alpha", "active_generation": reg_state["active_gen"], "error_code": ""}
                if not takeover:
                    return 409, {"decision": "reject", "error_code": "supervisor_already_registered", "active_generation": reg_state["active_gen"]}
                if exp_gen != reg_state["active_gen"]:
                    return 409, {"decision": "reject", "error_code": "stale_supervisor_generation", "active_generation": reg_state["active_gen"]}
                reg_state["active_gen"] += 1
                reg_state["reg_id"] = rid
                return 200, {"decision": "registered", "owner": "acme-owner", "supervisor_id": "supervisor-alpha", "active_generation": reg_state["active_gen"], "error_code": ""}
            return 404, {"decision": "reject", "error_code": "invalid_schema_version"}

        srv, base_url = _start_contract_server(_srv)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        transport = ec.ExecHttpTransport(base_url=base_url, token_provider=lambda: TEST_TOKEN, max_retries=3, sleep_fn=lambda _: None)

        # Rule 2: initial register -> gen 1
        r1 = transport.register_supervisor(supervisor_id="supervisor-alpha", registration_id="reg_inst_1")
        self.assertTrue(r1["registered"])
        self.assertEqual(r1["active_generation"], 1)

        # Rule 1: repeat same registration_id -> same gen 1, no advance
        r2 = transport.register_supervisor(supervisor_id="supervisor-alpha", registration_id="reg_inst_1")
        self.assertTrue(r2["registered"])
        self.assertEqual(r2["active_generation"], 1)

        # Rule 3: different registration_id without takeover -> refused 409 supervisor_already_registered
        r3 = transport.register_supervisor(supervisor_id="supervisor-alpha", registration_id="reg_inst_2")
        self.assertFalse(r3["registered"])
        self.assertEqual(r3["error_code"], "supervisor_already_registered")
        self.assertEqual(r3["active_generation"], 1)

        # Rule 4: explicit takeover with wrong expected_generation -> refused 409 stale_supervisor_generation
        t_bad = transport.takeover_supervisor(supervisor_id="supervisor-alpha", registration_id="reg_inst_2", expected_generation=99)
        self.assertFalse(t_bad["registered"])
        self.assertEqual(t_bad["error_code"], "stale_supervisor_generation")

        # Rule 4: explicit takeover with matching expected_generation -> advances by +1 to 2
        t_ok = transport.takeover_supervisor(supervisor_id="supervisor-alpha", registration_id="reg_inst_2", expected_generation=1)
        self.assertTrue(t_ok["registered"])
        self.assertEqual(t_ok["active_generation"], 2)

        # Rule 6: repeating completed takeover with same id returns same gen 2, no second advance
        t_rep = transport.takeover_supervisor(supervisor_id="supervisor-alpha", registration_id="reg_inst_2", expected_generation=1)
        self.assertTrue(t_rep["registered"])
        self.assertEqual(t_rep["active_generation"], 2)

        # No automatic retry of takeover on 503 (single attempt only!)
        reg_state["fail_503"] = True
        before = reg_state["calls"]
        t_503 = transport.takeover_supervisor(supervisor_id="supervisor-alpha", registration_id="reg_inst_3", expected_generation=2)
        self.assertFalse(t_503["registered"])
        self.assertEqual(reg_state["calls"] - before, 1)

    def test_f04_cross_process_store_lock_and_exclusive_supervisor_loop_lock(self):
        srv, base_url = _start_contract_server(lambda m, p, h, b: (200, {"owner": "acme-owner", "supervisor_id": "supervisor-alpha", "receipts": []}))
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        transport = ec.ExecHttpTransport(base_url=base_url, token_provider=lambda: TEST_TOKEN)

        with tempfile.TemporaryDirectory() as td:
            store_path = Path(td) / "sup.json"
            loop1 = ec.SupervisorLoop(
                transport=transport,
                store=ec.SupervisorReceiptStore(store_path),
                owner="acme-owner",
                supervisor_id="supervisor-alpha",
                generation_provider=1,
                deliver_fn=lambda r: "accepted",
            )
            self.addCleanup(loop1.close)
            with self.assertRaises(ec.SupervisorLockError):
                ec.SupervisorLoop(
                    transport=transport,
                    store=ec.SupervisorReceiptStore(store_path),
                    owner="acme-owner",
                    supervisor_id="supervisor-alpha",
                    generation_provider=1,
                    deliver_fn=lambda r: "accepted",
                )

    def test_f05_bad_or_foreign_receipt_quarantined_without_blocking_valid_batch(self):
        r1 = _contract_receipt(seq=1)
        r2 = _contract_receipt(seq=2)
        foreign = _contract_receipt(seq=99, owner="other-owner", supervisor_id="other-sup")
        malformed = {"schema": "workspec.result.v1", "seq": 98, "bogus": True}
        acked = []

        def _srv(method, path, headers, body):
            if method == "GET" and path.startswith("/v1/work/receipts/pending"):
                return 200, {"owner": "acme-owner", "supervisor_id": "supervisor-alpha", "receipts": [r1, malformed, foreign, r2]}
            if method == "POST" and path == "/v1/work/receipts/ack":
                req = json.loads(body.decode("utf-8"))
                acked.append(req["seq"])
                return 200, {"decision": "acked", "new_cursor": req["seq"], "error_code": ""}
            return 404, {"decision": "reject", "error_code": "invalid_schema_version"}

        srv, base_url = _start_contract_server(_srv)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        transport = ec.ExecHttpTransport(base_url=base_url, token_provider=lambda: TEST_TOKEN)

        with tempfile.TemporaryDirectory() as td:
            store = ec.SupervisorReceiptStore(Path(td) / "sup.json")
            loop = ec.SupervisorLoop(
                transport=transport,
                store=store,
                owner="acme-owner",
                supervisor_id="supervisor-alpha",
                generation_provider=1,
                deliver_fn=lambda r: "accepted",
            )
            self.addCleanup(loop.close)
            res = loop.poll_once()
            self.assertEqual(res["acked"], [1, 2])
            self.assertEqual(acked, [1, 2])
            self.assertGreaterEqual(len(store.quarantined_entries()), 2)

    def test_f06_lean_decides_429_retryable_and_409_ambiguous_becomes_indeterminate(self):
        mode = ["409_ambig"]

        def _srv(method, path, headers, body):
            if method == "POST" and path == "/v1/work/admissions":
                if mode[0] == "409_ambig":
                    return 409, {"decision": "reject", "error_code": "ambiguous_dispatch_no_replay"}
                return 429, {"decision": "reject", "error_code": "quota_exceeded"}
            return 404, {"decision": "reject", "error_code": "invalid_schema_version"}

        srv, base_url = _start_contract_server(_srv)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        transport = ec.ExecHttpTransport(base_url=base_url, token_provider=lambda: TEST_TOKEN)

        with tempfile.TemporaryDirectory() as td:
            store = ec.SubmissionStore(Path(td) / "sub.json")
            client = ec.ExecHttpClient(transport=transport, store=store)

            # 409 ambiguous_dispatch_no_replay MUST become indeterminate (not rejected!)
            r_amb = client.submit(_sample_spec(op_id="op_a", idem_key="idem_a"), "dk_a")
            self.assertEqual(r_amb["decision"]["next_state"], "indeterminate")
            self.assertEqual(store.get("dk_a")["state"], "indeterminate")

            # 429 quota_exceeded MUST be decided by Lean retryable_rejected -> action == "retryable_reject"
            mode[0] = "429_quota"
            r_429 = client.submit(_sample_spec(op_id="op_q", idem_key="idem_q"), "dk_q")
            self.assertEqual(r_429["decision"]["action"], "retryable_reject")
            self.assertEqual(r_429["decision"]["next_state"], "not_submitted")

    def test_f07_supervisor_loop_passes_supervisor_id_query_and_server_filters(self):
        seen_queries = []
        r_alpha = _contract_receipt(seq=1, supervisor_id="supervisor-alpha")
        r_beta = _contract_receipt(seq=1, supervisor_id="supervisor-beta")

        def _srv(method, path, headers, body):
            parsed = urllib.parse.urlparse(path)
            qs = urllib.parse.parse_qs(parsed.query)
            if method == "GET" and parsed.path == "/v1/work/receipts/pending":
                seen_queries.append(qs)
                req_sup = (qs.get("supervisor_id") or [""])[0]
                items = [r for r in (r_alpha, r_beta) if r["supervisor_id"] == req_sup]
                return 200, {"owner": "acme-owner", "supervisor_id": req_sup, "receipts": items}
            if method == "POST" and parsed.path == "/v1/work/receipts/ack":
                req = json.loads(body.decode("utf-8"))
                return 200, {"decision": "acked", "new_cursor": req["seq"], "error_code": ""}
            return 404, {"decision": "reject", "error_code": "invalid_schema_version"}

        srv, base_url = _start_contract_server(_srv)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        transport = ec.ExecHttpTransport(base_url=base_url, token_provider=lambda: TEST_TOKEN)

        with tempfile.TemporaryDirectory() as td:
            loop = ec.SupervisorLoop(
                transport=transport,
                store=ec.SupervisorReceiptStore(Path(td) / "sup.json"),
                owner="acme-owner",
                supervisor_id="supervisor-alpha",
                generation_provider=1,
                deliver_fn=lambda r: "accepted",
            )
            self.addCleanup(loop.close)
            res = loop.poll_once()
            self.assertEqual(seen_queries, [{"supervisor_id": ["supervisor-alpha"]}])
            self.assertEqual(res["acked"], [1])

    def test_f08_stale_generation_checked_before_deliver_fn_runs(self):
        r_gen2 = _contract_receipt(seq=1, supervisor_generation=2)
        deliver_calls = []

        def _srv(method, path, headers, body):
            if method == "GET" and path.startswith("/v1/work/receipts/pending"):
                return 200, {"owner": "acme-owner", "supervisor_id": "supervisor-alpha", "receipts": [r_gen2]}
            return 404, {"decision": "reject", "error_code": "invalid_schema_version"}

        srv, base_url = _start_contract_server(_srv)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        transport = ec.ExecHttpTransport(base_url=base_url, token_provider=lambda: TEST_TOKEN)

        with tempfile.TemporaryDirectory() as td:
            loop = ec.SupervisorLoop(
                transport=transport,
                store=ec.SupervisorReceiptStore(Path(td) / "sup.json"),
                owner="acme-owner",
                supervisor_id="supervisor-alpha",
                generation_provider=1,
                deliver_fn=lambda r: (deliver_calls.append(r["result_id"]), "accepted")[1],
            )
            self.addCleanup(loop.close)
            res = loop.poll_once()
            self.assertIn("stale_supervisor_generation", res["errors"])
            self.assertEqual(deliver_calls, [])

    def test_f09_supervisor_store_keys_collision_free_with_colons(self):
        with tempfile.TemporaryDirectory() as td:
            store = ec.SupervisorReceiptStore(Path(td) / "sup.json")
            r_a = _contract_receipt(seq=1, owner="a", supervisor_id="b:c", work_id="wrk_aaaaaaaaaaaaaaaaaaaaaaaa")
            r_b = _contract_receipt(seq=1, owner="a:b", supervisor_id="c", work_id="wrk_bbbbbbbbbbbbbbbbbbbbbbbb")
            store.persist_fetched([r_a], "a", "b:c")
            store.persist_fetched([r_b], "a:b", "c")
            self.assertEqual(store.get_entry("a", "b:c", 1)["receipt"]["work_id"], "wrk_aaaaaaaaaaaaaaaaaaaaaaaa")
            self.assertEqual(store.get_entry("a:b", "c", 1)["receipt"]["work_id"], "wrk_bbbbbbbbbbbbbbbbbbbbbbbb")
            self.assertEqual(store.pending_entries("a", "b"), [])

    def test_f10_token_rejects_semicolon_whitespace_and_non_ascii_without_echo(self):
        srv, base_url = _start_contract_server(lambda m, p, h, b: (200, {"owner": "o", "supervisor_id": "s", "receipts": []}))
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        for bad_tok in ("tok;agent=spoof", "tok bad", "tok_caf\u00e9"):
            with self.subTest(bad_tok=bad_tok):
                tr = ec.ExecHttpTransport(base_url=base_url, token_provider=lambda t=bad_tok: t, auth_scheme="switchboard")
                with self.assertRaises(ec.TransportError) as ctx:
                    tr.fetch_pending_receipts()
                self.assertEqual(ctx.exception.code, "token_unavailable")
                self.assertNotIn(bad_tok, str(ctx.exception))

    def test_f11_store_archives_acked_handles_short_reads_and_survives_fetch_outage(self):
        fail_fetch = [True]
        r1 = _contract_receipt(seq=1)

        def _srv(method, path, headers, body):
            if method == "GET" and path.startswith("/v1/work/receipts/pending"):
                if fail_fetch[0]:
                    return 503, {"decision": "reject", "error_code": "service_unavailable"}
                return 200, {"owner": "acme-owner", "supervisor_id": "supervisor-alpha", "receipts": [r1]}
            if method == "POST" and path == "/v1/work/receipts/ack":
                req = json.loads(body.decode("utf-8"))
                return 200, {"decision": "acked", "new_cursor": req["seq"], "error_code": ""}
            return 404, {"decision": "reject", "error_code": "invalid_schema_version"}

        srv, base_url = _start_contract_server(_srv)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        transport = ec.ExecHttpTransport(base_url=base_url, token_provider=lambda: TEST_TOKEN, max_retries=0, sleep_fn=lambda _: None)

        with tempfile.TemporaryDirectory() as td:
            store_path = Path(td) / "sup.json"
            store = ec.SupervisorReceiptStore(store_path)
            loop = ec.SupervisorLoop(
                transport=transport,
                store=store,
                owner="acme-owner",
                supervisor_id="supervisor-alpha",
                generation_provider=1,
                deliver_fn=lambda r: "accepted",
                sleep_fn=lambda _: None,
            )
            self.addCleanup(loop.close)
            # Tick 1: fetch outage -> MUST NOT raise; recorded in errors
            t1 = loop.poll_once()
            self.assertTrue(t1["errors"])
            self.assertEqual(t1["acked"], [])

            # Tick 2: outage clears -> acked and archived to sibling archive file
            fail_fetch[0] = False
            t2 = loop.poll_once()
            self.assertEqual(t2["acked"], [1])
            archive_path = store.archive_path
            self.assertTrue(archive_path.is_file())
            lines = [json.loads(ln) for ln in archive_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
            self.assertEqual(len(lines), 1)
            self.assertEqual(lines[0]["receipt"]["result_id"], r1["result_id"])

            # Short-read resilience on _read_regular_json_file
            from fleetkit.exec_client import supervisor as sup_mod
            real_read = os.read
            with mock.patch("fleetkit.exec_client.supervisor.os.read", side_effect=lambda fd, n: real_read(fd, min(n, 7))):
                doc = sup_mod._read_regular_json_file(store_path)
                self.assertEqual(doc["schema"], sup_mod.SUPERVISOR_STORE_SCHEMA)

    def test_f12_reconcile_checks_idempotency_key_and_rejects_admitted_indeterminate(self):
        # validate_lookup_response rejects lookup_status=admitted with state=indeterminate
        with self.assertRaises(ec.CodecError):
            ec.validate_lookup_response({
                "schema": "workspec.lookup.v1",
                "lookup_status": "admitted",
                "idempotency_key": "idem_1",
                "work_id": "wrk_1",
                "state": "indeterminate",
                "spec_sha256": "a" * 64,
                "first_operation_id": "op_1",
                "last_operation_id": "op_1",
                "resolved_rev": "",
                "result_id": "",
            })

        spec = _sample_spec(op_id="op_lk", idem_key="idem_expected")
        spec_sha = ec.canonical_spec_sha256(spec)

        def _srv(method, path, headers, body):
            return 200, {
                "schema": "workspec.lookup.v1",
                "lookup_status": "admitted",
                "idempotency_key": "idem_WRONG_KEY",
                "work_id": "wrk_wrong",
                "state": "running",
                "spec_sha256": spec_sha,
                "first_operation_id": "op_lk",
                "last_operation_id": "op_lk",
                "resolved_rev": "",
                "result_id": "",
            }

        srv, base_url = _start_contract_server(_srv)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        transport = ec.ExecHttpTransport(base_url=base_url, token_provider=lambda: TEST_TOKEN)
        with tempfile.TemporaryDirectory() as td:
            store = ec.SubmissionStore(Path(td) / "sub.json")
            store.step("dk_lk", spec_sha, "reply_lost")
            client = ec.ExecHttpClient(transport=transport, store=store)
            with self.assertRaises(ec.CodecError):
                client.reconcile("idem_expected", "dk_lk", spec_sha)
            self.assertEqual(store.get("dk_lk")["state"], "indeterminate")

            # Finding #16: validate_supervisor_id raises unauthorized_origin
            self.assertEqual(ec.validate_supervisor_id("supervisor-alpha"), "supervisor-alpha")
            with self.assertRaises(ec.CodecError) as ctx_sup:
                ec.validate_supervisor_id("bad supervisor!")
            self.assertEqual(ctx_sup.exception.code, "unauthorized_origin")

    def test_f13_to_f16_and_github_api_access_contract(self):
        # Finding #14: control chars and backslash rejected in base URL
        for bad in ("https://exec.example.test/\x07a", "https://exec.example.test\\path"):
            with self.assertRaises(ec.TransportError):
                ec.validate_base_url(bad)

        # Finding #15: validate_result_receipt verifies derived result_id and proof/artifacts shape
        rcpt = _contract_receipt(seq=1)
        self.assertEqual(ec.validate_result_receipt(rcpt)["result_id"], rcpt["result_id"])
        bad_rid = dict(rcpt, result_id="res_000000000000000000000000")
        with self.assertRaises(ec.CodecError) as ctx_rid:
            ec.validate_result_receipt(bad_rid)
        self.assertEqual(ctx_rid.exception.code, "ack_conflict")

        # Finding #13: submit_admission invokes token_provider exactly once
        tok_calls = [0]

        def _tok():
            tok_calls[0] += 1
            return TEST_TOKEN

        srv, base_url = _start_contract_server(
            lambda m, p, h, b: (201, {"decision": "admit", "work_id": "wrk_tok_once", "state": "running", "error_code": ""})
        )
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        tr = ec.ExecHttpTransport(base_url=base_url, token_provider=_tok)
        tr.submit_admission(_sample_spec(op_id="op_tok", idem_key="idem_tok"))
        self.assertEqual(tok_calls[0], 1)

        # authority.github_api_access: caretaker asks for write; others omit (no default inserted before hashing)
        caretaker_spec = ec.translate_role_to_workspec(
            role_name="caretaker",
            operation_id="op_ct",
            idempotency_key="idem_ct",
            repo="acme-org/widget-service",
            ref="main",
            brief_text="Coordinate bounded child work.",
            deadline_epoch_s=1797876000,
        )
        self.assertEqual(caretaker_spec["authority"]["github_api_access"], "write")

        auditor_spec = _sample_spec(op_id="op_aud", idem_key="idem_aud")
        self.assertNotIn("github_api_access", auditor_spec["authority"])
        # Digest differs between missing and explicit "none" (no default inserted before hashing)
        auditor_none = json.loads(json.dumps(auditor_spec))
        auditor_none["authority"]["github_api_access"] = "none"
        self.assertNotEqual(ec.canonical_spec_sha256(auditor_spec), ec.canonical_spec_sha256(auditor_none))

        # Invalid github_api_access value refused
        auditor_bad = json.loads(json.dumps(auditor_spec))
        auditor_bad["authority"]["github_api_access"] = "admin"
        with self.assertRaises(ec.CodecError):
            ec.validate_workspec(auditor_bad)
