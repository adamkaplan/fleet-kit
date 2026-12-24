"""Isolated compiled commissioning fixture conformance tests (S-COM-1 .. S-COM-8, #2589).

Exercises the actual Queue launcher (`bin/cloud_floor.py:_launch_floor_exec_http(..., exec_mode="queue")`)
and actual `cmd_read` / `status_lines` wrappers over:
  - Compiled Lean `fleet-generic-exec-kernel` (`exec.commission_check`, `exec.admission_step` `local_pre_send_rejected`)
  - Test-only immutable raw governance observations injected strictly via module dependency
    (`cloud_floor.COMMISSION_FACTS_PROVIDER`; zero env/CLI authority switches)
  - Isolated in-memory synthetic Queue+Blob transport (zero network calls; `urlopen` hard-blocked)
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import threading
import types
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

TESTS_SWITCHBOARD_DIR = Path(__file__).resolve().parent
REPO_ROOT = TESTS_SWITCHBOARD_DIR.parents[1]
for _p in (TESTS_SWITCHBOARD_DIR, REPO_ROOT, REPO_ROOT / "bin"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from support.core import Base, sb
from fleetkit.exec_client import SubmissionStore, TransportError
from fleetkit.exec_client.codec import LOOKUP_SCHEMA, validate_lookup_response, validate_workspec

REPO_NAME = "acme-org/widget-service"


def _blocked_network(*_args, **_kwargs):
    raise AssertionError("network call forbidden in isolated commissioning fixture")


class _SyntheticQueueBlobTransport:
    """Pure in-memory synthetic Queue+Blob transport recording every outbound write."""

    def __init__(self):
        self.queue_posts: list[dict] = []
        self.blob_puts: list[tuple[str, bytes]] = []
        self.lookups: list[str] = []
        self.fail_submit_exc: Exception | None = None

    def prepare_admission(self, spec: dict):
        validate_workspec(spec)
        return ("prepared", spec["operation_id"])

    def submit_admission(self, spec: dict, *, prepared=None) -> dict:
        if self.fail_submit_exc is not None:
            raise self.fail_submit_exc
        self.queue_posts.append(dict(spec))
        return {
            "outcome": "queued",
            "status_code": 201,
            "decision": "transport_queued",
            "work_id": "",
            "state": "transport_queued",
            "error_code": "",
        }

    def lookup_by_idempotency_key(self, idempotency_key: str) -> dict:
        self.lookups.append(idempotency_key)
        return validate_lookup_response({
            "schema": LOOKUP_SCHEMA,
            "lookup_status": "pending_or_unknown",
            "idempotency_key": idempotency_key,
            "work_id": "",
            "state": "",
            "spec_sha256": "",
            "first_operation_id": "",
            "last_operation_id": "",
            "resolved_rev": "",
            "result_id": "",
        })


def _valid_raw_facts(**overrides) -> dict:
    facts = {
        "authenticated_principal_id": "principal-1",
        "approver_id": "principal-1",
        "author_id": "author-1",
        "assessor_id": "assessor-1",
        "approval_id": "appr-1",
        "assessment_id": "asmt-1",
        "approved_assessment_id": "asmt-1",
        "approval_revoked": False,
        "approval_expires_epoch_s": 2000000000,
        "assessment_verdict": "pass",
        "requested_deliverable_rev": "deliv-rev-1",
        "approved_deliverable_rev": "deliv-rev-1",
        "assessed_deliverable_rev": "deliv-rev-1",
        "requested_plan_rev": "plan-rev-1",
        "approved_plan_rev": "plan-rev-1",
        "assessed_plan_rev": "plan-rev-1",
        "requested_criteria_rev": "crit-rev-1",
        "approved_criteria_rev": "crit-rev-1",
        "assessed_criteria_rev": "crit-rev-1",
        "deliverable_kind": "report",
        "repo_landing_available": False,
        "delegation_supported": False,
    }
    facts.update(overrides)
    return facts


class TestExecCommissioningFixture(Base):
    def setUp(self):
        super().setUp()
        self.cw = sb.load_module("cloud_worker").bind(vars(sb))
        self.cf = self.cw.cloud_floor
        self._td = tempfile.TemporaryDirectory(prefix="comm-fix-")
        self.addCleanup(self._td.cleanup)
        self.state = Path(self._td.name)
        (self.state / "cloud").mkdir(parents=True, exist_ok=True)
        self.clock = [1900000000.0]
        self.transport = _SyntheticQueueBlobTransport()
        self._net_p1 = mock.patch.object(urllib.request, "urlopen", side_effect=_blocked_network)
        self._net_p2 = mock.patch.object(urllib.request.OpenerDirector, "open", side_effect=_blocked_network)
        self._net_p1.start()
        self._net_p2.start()
        self.addCleanup(self._net_p1.stop)
        self.addCleanup(self._net_p2.stop)

    def _args(self, *, name="w-comm-1", role="policy-auditor", hard="600", preview=False, reports_to="cos", issue=2589):
        return types.SimpleNamespace(
            name=name,
            role=role,
            agent=role,
            hard=hard,
            idle="300",
            preview=preview,
            reports_to=reports_to,
            issue=issue,
            shape="XS",
            no_commit=False,
            child_landing_destinations=None,
            child_delegatable_roles=None,
        )

    def _env(self, *, owner="owner-1", supervisor_id="sup-1", catalog_path=None):
        env = {
            "CW_REMOTE_BACKEND": "floor",
            "CW_FLOOR_EXEC_QUEUE": "1",
            "CW_FLOOR_EXEC_OWNER": owner,
            "CW_FLOOR_EXEC_SUPERVISOR_ID": supervisor_id,
            "CW_FLOOR_CALLER": supervisor_id,
            "CW_SWITCHBOARD_AUTHORITY": "local",
        }
        if catalog_path is not None:
            env["CW_ROLE_CATALOG_PATH"] = str(catalog_path)
        return env

    def _launch(
        self,
        args,
        *,
        facts_provider,
        brief="Commissioned read-only audit brief",
        branch="main",
        base="main",
        env=None,
        transport=None,
        who="caller-1",
        session_id=None,
    ):
        tr = self.transport if transport is None else transport
        eff_env = self._env() if env is None else dict(env)
        sid = session_id or f"ses_{args.name}"
        cfg = {"land_repos": [REPO_NAME]}
        with mock.patch.dict(os.environ, eff_env, clear=False), \
             mock.patch.object(self.cf, "COMMISSION_FACTS_PROVIDER", facts_provider), \
             mock.patch.object(self.cf, "_verify_exec_kernel", return_value=None), \
             mock.patch("fleetkit.exec_client.floor_adapter.build_exec_transport", return_value=tr), \
             mock.patch.dict(self.cf.D["H"], {"state_dir_path": lambda: self.state}), \
             mock.patch.dict(self.cf.D, {"save_record": lambda st, rec: (Path(st) / "cloud" / f"{rec['worker']}.json").write_text(json.dumps(rec))}):
            return self.cf._launch_floor_exec_http(
                args, mock.Mock(), self.state, cfg, lambda: self.clock[0],
                REPO_NAME, branch, base, who, sid, None, brief, "production", exec_mode="queue",
            )

    def _cache_bytes(self) -> bytes | None:
        p = self.state / "exec-spec-cache.json"
        return p.read_bytes() if p.is_file() else None

    def test_s_com_1_two_valid_approvals_same_spec_report_eligible_landed_code_refused(self):
        # 1a) Report deliverable -> eligible and enqueued on synthetic Queue transport
        rc = self._launch(
            self._args(name="w-report-ok", role="policy-auditor"),
            facts_provider=lambda _n, _r, _s: _valid_raw_facts(deliverable_kind="report", repo_landing_available=False),
        )
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.transport.queue_posts), 1)
        self.assertEqual(len(self.transport.blob_puts), 0)
        cache_before = self._cache_bytes()
        self.assertIsNotNone(cache_before)
        cache_doc = json.loads(cache_before.decode("utf-8"))
        self.assertTrue(all("caller_fingerprint" in v for v in cache_doc["specs"].values()))

        # 1b) Required landed code with identical artifact spec & permissions -> durably refused, 0 outbound writes, cache untouched
        with self.assertRaises(self.cf.D["Refusal"]) as cm:
            self._launch(
                self._args(name="w-landed-refused", role="policy-auditor"),
                facts_provider=lambda _n, _r, _s: _valid_raw_facts(
                    approval_id="appr-2", deliverable_kind="required_landed_code", repo_landing_available=False
                ),
            )
        self.assertIn("required_landed_code_unavailable", str(cm.exception))
        self.assertEqual(len(self.transport.queue_posts), 1)
        self.assertEqual(len(self.transport.blob_puts), 0)
        self.assertFalse((self.state / "cloud" / "w-landed-refused.json").exists())
        self.assertEqual(self._cache_bytes(), cache_before)

    def test_s_com_2_to_5_rejection_matrix_zero_writes_and_cache_unchanged(self):
        # Seed a preexisting cache entry to prove isolated refusals keep cache byte-identical
        pre_cache = self.state / "exec-spec-cache.json"
        pre_bytes = json.dumps({"specs": {"preexisting": {"spec_json": "{}", "spec_sha256": "0" * 64, "deadline_epoch_s": 1, "work_id": ""}}}, sort_keys=True).encode("utf-8")
        pre_cache.write_bytes(pre_bytes)

        # Custom catalog with a workspace-only writer role (testing candidate-derived contract, no short-circuit)
        cat_path = self.state / "roles.json"
        cat_path.write_text(json.dumps({
            "schema": "fleetkit.role_catalog.v1",
            "roles": {
                "ws-only-coder": {
                    "authority": {
                        "effect_class": "workspace_write",
                        "repo_access": "write",
                        "landing_policy": "none",
                        "preview_access": "none",
                        "egress_profile": "standard",
                        "delegation": {"allowed": False, "max_depth": 0, "max_children": 0},
                    },
                    "proof_requirement": "turn_evidence",
                    "default_limits": {"timeout_seconds": 300, "max_model_calls": 10},
                },
                "deleg-role": {
                    "authority": {
                        "effect_class": "artifact_only",
                        "repo_access": "read",
                        "landing_policy": "none",
                        "preview_access": "none",
                        "egress_profile": "read_only",
                        "delegation": {"allowed": True, "max_depth": 1, "max_children": 1},
                    },
                    "proof_requirement": "turn_evidence",
                    "default_limits": {"timeout_seconds": 300, "max_model_calls": 10},
                },
                "contradict-proof": {
                    "authority": {
                        "effect_class": "artifact_only",
                        "repo_access": "read",
                        "landing_policy": "none",
                        "preview_access": "none",
                        "egress_profile": "read_only",
                        "delegation": {"allowed": False, "max_depth": 0, "max_children": 0},
                    },
                    "proof_requirement": "landed_commit",
                    "default_limits": {"timeout_seconds": 300, "max_model_calls": 10},
                },
            },
        }), encoding="utf-8")

        cases = [
            ("w-contra", "contradict-proof", {}, "contradictory_proof"),
            ("w-wsonly", "ws-only-coder", {}, "workspace_only_coding_refused"),
            ("w-revoked", "deleg-role", {"approval_revoked": True, "delegation_supported": True}, "approval_revoked"),
            ("w-stale", "deleg-role", {"approval_expires_epoch_s": 1900000000, "delegation_supported": True}, "approval_stale"),
            ("w-rev-mm", "deleg-role", {"approved_criteria_rev": "crit-old", "delegation_supported": True}, "criteria_revision_mismatch"),
            ("w-unsup-del", "deleg-role", {"delegation_supported": False}, "unsupported_delegation"),
            ("w-bad-appr", "deleg-role", {"approver_id": "other-principal", "delegation_supported": True}, "approver_principal_mismatch"),
            ("w-bad-assr", "deleg-role", {"assessor_id": "author-1", "delegation_supported": True}, "assessor_not_independent"),
        ]
        for wname, role, ov, want_code in cases:
            with self.subTest(case=wname):
                with self.assertRaises(self.cf.D["Refusal"]) as cm:
                    self._launch(
                        self._args(name=wname, role=role),
                        facts_provider=lambda _n, _r, _s, _ov=ov: _valid_raw_facts(**_ov),
                        env=self._env(catalog_path=cat_path),
                    )
                self.assertIn(want_code, str(cm.exception))
                self.assertEqual(self.transport.queue_posts, [])
                self.assertEqual(self.transport.blob_puts, [])
                self.assertFalse((self.state / "cloud" / f"{wname}.json").exists())
                self.assertEqual(self._cache_bytes(), pre_bytes)

    def test_s_com_6_restart_cmd_read_status_lines_scope_ambiguity_and_catalog_drift(self):
        with self.assertRaises(self.cf.D["Refusal"]) as cm:
            self._launch(
                self._args(name="w-persist-ref", role="policy-auditor"),
                facts_provider=lambda _n, _r, _s: _valid_raw_facts(approval_revoked=True),
            )
        self.assertIn("approval_revoked", str(cm.exception))

        # Fresh restart: cmd_read and status_lines return original error_code verbatim for authorized owner+supervisor
        with mock.patch.dict(os.environ, self._env(owner="owner-1", supervisor_id="sup-1"), clear=False), \
             mock.patch.dict(self.cf.D["H"], {"state_dir_path": lambda: self.state}), \
             mock.patch.dict(self.cf.D, {"route": lambda _n: None, "list_records": lambda _st: []}):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = self.cw.cmd_read(types.SimpleNamespace(name="w-persist-ref", limit=20), mock.Mock(), lambda: self.clock[0])
            self.assertEqual(rc, 0)
            self.assertIn("state rejected", buf.getvalue())
            self.assertIn("error: approval_revoked", buf.getvalue())

            lines, rows = self.cw.status_lines(mock.Mock(), self.state)
            self.assertTrue(any("w-persist-ref" in ln and "approval_revoked" in ln for ln in lines))
            self.assertEqual(rows[0]["error_code"], "approval_revoked")

        # Unauthorized owner cannot see refusal
        with mock.patch.dict(os.environ, self._env(owner="other-owner", supervisor_id="sup-1"), clear=False), \
             mock.patch.dict(self.cf.D["H"], {"state_dir_path": lambda: self.state}), \
             mock.patch.dict(self.cf.D, {"route": lambda _n: None, "list_records": lambda _st: []}):
            ent, err = self.cf._authorized_refusal_for_read("w-persist-ref", self.state)
            self.assertIsNone(ent)
            self.assertEqual(err, "")

        # Restart with clock advanced + missing/drifted catalog: identical raw caller inputs still return original error_code
        self.clock[0] += 120.0
        with self.assertRaises(self.cf.D["Refusal"]) as cm_same:
            self._launch(
                self._args(name="w-persist-ref", role="policy-auditor"),
                facts_provider=lambda _n, _r, _s: _valid_raw_facts(approval_revoked=False),
                env=self._env(catalog_path=self.state / "missing-catalog.json"),
            )
        self.assertIn("approval_revoked", str(cm_same.exception))

        # Changed raw caller inputs for same key -> spec_digest_mismatch, original entry preserved
        with self.assertRaises(self.cf.D["Refusal"]) as cm_chg:
            self._launch(
                self._args(name="w-persist-ref", role="policy-auditor"),
                brief="DIFFERENT brief text",
                facts_provider=lambda _n, _r, _s: _valid_raw_facts(approval_revoked=False),
                env=self._env(catalog_path=self.state / "missing-catalog.json"),
            )
        self.assertIn("spec_digest_mismatch", str(cm_chg.exception))
        self.assertEqual(self.transport.queue_posts, [])

        # Ambiguity (>1 refused entries for same worker under same owner+supervisor) refused loudly
        store = SubmissionStore(self.state / "exec-submissions.json")
        store.record_local_pre_send_refusal(
            "direct:7:owner-1:8:caller-2:10:extra-key", "b" * 64, "approval_stale",
            refusal_meta={"owner": "owner-1", "supervisor_id": "sup-1", "worker": "w-persist-ref", "idempotency_key": "extra-key"},
        )
        with mock.patch.dict(os.environ, self._env(owner="owner-1", supervisor_id="sup-1"), clear=False), \
             mock.patch.dict(self.cf.D["H"], {"state_dir_path": lambda: self.state}), \
             mock.patch.dict(self.cf.D, {"route": lambda _n: None, "list_records": lambda _st: []}):
            with self.assertRaises(self.cf.D["H"]["LaunchError"]) as cm_amb:
                self.cw.cmd_read(types.SimpleNamespace(name="w-persist-ref", limit=20), mock.Mock(), lambda: self.clock[0])
            self.assertIn("ambiguous_refusal_record", str(cm_amb.exception))

    def test_s_com_7_local_pre_send_rejected_non_not_submitted_and_crash_before_send(self):
        # Crash immediately after queue_enqueued _save (before submit_admission succeeds)
        crash_tr = _SyntheticQueueBlobTransport()
        crash_tr.fail_submit_exc = TransportError("transport_io_error", "simulated crash before send")
        with self.assertRaises(self.cf.D["CloudError"]):
            self._launch(
                self._args(name="w-crash-1", role="policy-auditor"),
                facts_provider=lambda _n, _r, _s: _valid_raw_facts(),
                transport=crash_tr,
            )
        self.assertEqual(len(crash_tr.queue_posts), 0)
        self.assertIsNotNone(self._cache_bytes())

        # Restart: reconciles via lookup, NEVER resends
        reconcile_tr = _SyntheticQueueBlobTransport()
        with self.assertRaises(self.cf.D["CloudError"]) as cm_rec:
            self._launch(
                self._args(name="w-crash-1", role="policy-auditor"),
                facts_provider=lambda _n, _r, _s: _valid_raw_facts(),
                transport=reconcile_tr,
            )
        self.assertIn("indeterminate", str(cm_rec.exception))
        self.assertEqual(len(reconcile_tr.queue_posts), 0)
        self.assertEqual(len(reconcile_tr.lookups), 1)

        # localPreSendRejected cannot overwrite transport_queued/indeterminate
        store = SubmissionStore(self.state / "exec-submissions.json")
        dk = next(iter(store._load()["entries"].keys()))
        before = store.get(dk)
        dec = store.record_local_pre_send_refusal(dk, "c" * 64, "approval_revoked")
        self.assertEqual(dec["next_state"], before["state"])
        self.assertEqual(store.get(dk)["state"], before["state"])

    def test_s_com_8_concurrency_both_winner_orders_and_stray_cache_not_permission(self):
        # Order A: eligible wins lock first -> concurrent refused racer cannot overwrite transport_queued
        store_a = SubmissionStore(self.state / "race-a.json")
        dk_a = "direct:7:owner-1:8:caller-1:8:race-key"
        sha_a = "a" * 64
        r1 = store_a.try_commission_and_begin_submit(dk_a, sha_a, lambda: {"eligible": True, "error_code": ""})
        self.assertEqual(r1["action"], "allow_initial_submit")
        r2 = store_a.record_local_pre_send_refusal(dk_a, sha_a, "approval_revoked")
        self.assertEqual(r2["next_state"], "transport_queued")
        self.assertEqual(store_a.get(dk_a)["state"], "transport_queued")

        # Order B: refusal wins lock first even if eligible racer staged exec-spec-cache.json ->
        # 0 sends, original refusal remains authoritative, and a later retry does NOT treat stray cache as permission
        tr_b = _SyntheticQueueBlobTransport()
        dk_b = "direct:7:owner-1:8:caller-1:16:" + self.cf.launch_key("caller-1", "ses_w-race-b")
        # Plant a stray cache entry as if an eligible racer staged exec-spec-cache.json before losing the SubmissionStore lock
        stray_cache = {
            "specs": {
                dk_b: {
                    "spec_json": "{}",
                    "spec_sha256": "d" * 64,
                    "deadline_epoch_s": int(self.clock[0]) + 600,
                    "work_id": "",
                }
            }
        }
        (self.state / "exec-spec-cache.json").write_text(json.dumps(stray_cache, sort_keys=True), encoding="utf-8")
        store = SubmissionStore(self.state / "exec-submissions.json")
        store.record_local_pre_send_refusal(
            dk_b, "d" * 64, "required_landed_code_unavailable",
            refusal_meta={
                "owner": "owner-1",
                "supervisor_id": "sup-1",
                "worker": "w-race-b",
                "idempotency_key": self.cf.launch_key("caller-1", "ses_w-race-b"),
                "caller_fingerprint": self.cf._raw_caller_fingerprint(REPO_NAME, "main", "main", "policy-auditor", "Commissioned read-only audit brief", False, 600),
                "deadline_epoch_s": int(self.clock[0]) + 600,
            },
        )
        # Later retry with eligible facts MUST still refuse with original error_code and send 0 messages despite stray cache
        with self.assertRaises(self.cf.D["Refusal"]) as cm_b:
            self._launch(
                self._args(name="w-race-b", role="policy-auditor"),
                facts_provider=lambda _n, _r, _s: _valid_raw_facts(deliverable_kind="report"),
                transport=tr_b,
            )
        self.assertIn("required_landed_code_unavailable", str(cm_b.exception))
        self.assertEqual(tr_b.queue_posts, [])
        self.assertEqual(store.get(dk_b)["error_code"], "required_landed_code_unavailable")
