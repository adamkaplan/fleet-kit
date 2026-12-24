"""Isolated compiled commissioning fixture conformance tests (S-COM-1 .. S-COM-8, #2589).

Drives the outer Queue launcher (`bin/cloud_floor.py:launch_floor` with `CW_FLOOR_EXEC_QUEUE=1`)
and actual `cmd_read` / `status_lines` callers over:
  - Compiled Lean `fleet-generic-exec-kernel` (`exec.commission_check`, `exec.admission_step` `local_pre_send_rejected`)
  - Test-only immutable raw governance observations injected strictly via module dependency
    (`cloud_floor.COMMISSION_FACTS_PROVIDER`; zero env/CLI authority switches)
  - Isolated in-memory synthetic Queue+Blob transport (zero network calls; `urlopen` hard-blocked)
  - Neutral non-CoS identities throughout (`lead-ops`, `requester-1`, `owner-1`, `sup-1`)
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
from fleetkit.exec_client.kernel import decide_commission_check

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
        "repo_landing_available": True,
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

    def _args(self, *, name="w-comm-1", role="policy-auditor", hard="600", preview=False, reports_to="lead-ops", issue=2589, base="main", brief_file=None):
        return types.SimpleNamespace(
            name=name,
            role=role,
            agent=role,
            hard=hard,
            idle="300",
            preview=preview,
            reports_to=reports_to,
            issue=issue,
            base=base,
            brief_file=brief_file,
            shape="XS",
            no_commit=False,
            priority_class="production",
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
            "CW_ALLOWED_REPOS": REPO_NAME,
            "CW_FLOOR_REPOS": REPO_NAME,
            "CW_SWITCHBOARD_AUTHORITY": "local",
        }
        if catalog_path is not None:
            env["CW_ROLE_CATALOG_PATH"] = str(catalog_path)
        return env

    def _launch_outer(
        self,
        args,
        *,
        facts_provider,
        brief="Commissioned read-only audit brief",
        branch="work/comm-1",
        env=None,
        transport=None,
        who="requester-1",
    ):
        """Drive outer `cloud_floor.launch_floor` with isolated state and synthetic transport."""
        tr = self.transport if transport is None else transport
        eff_env = self._env() if env is None else dict(env)
        cfg = {"land_repos": [REPO_NAME]}
        eng = mock.Mock()
        eng.now.return_value = self.clock[0]
        brief_path = self.state / f"{args.name}.brief.txt"
        brief_path.write_text(brief, encoding="utf-8")
        args.brief_file = str(brief_path)

        def _fake_build_engine(_runner, _now, _mode, writable=True):
            return eng, self.state, cfg

        def _fake_read_brief(path_arg, _stdin):
            return Path(path_arg).read_text(encoding="utf-8")

        def _fake_save(st, rec):
            (Path(st) / "cloud" / f"{rec['worker']}.json").write_text(json.dumps(rec), encoding="utf-8")

        def _fake_load(st, wname):
            p = Path(st) / "cloud" / f"{wname}.json"
            return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None

        with mock.patch.dict(os.environ, eff_env, clear=False), \
             mock.patch.object(self.cf, "COMMISSION_FACTS_PROVIDER", facts_provider), \
             mock.patch.object(self.cf, "_verify_exec_kernel", return_value=None), \
             mock.patch.object(self.cf, "floor_who", return_value=who), \
             mock.patch.object(self.cf, "_ensure_floor_settings", return_value=eff_env), \
             mock.patch("fleetkit.exec_client.floor_adapter.build_exec_transport", return_value=tr), \
             mock.patch.dict(self.cf.D["H"], {
                 "build_engine": _fake_build_engine,
                 "state_dir_path": lambda: self.state,
                 "uses_spire_land": lambda _c, _r: True,
                 "read_brief": _fake_read_brief,
             }), \
             mock.patch.dict(self.cf.D, {
                 "save_record": _fake_save,
                 "load_record": _fake_load,
                 "route": lambda wname: _fake_load(self.state, wname),
             }):
            return self.cf.launch_floor(
                args, mock.Mock(), lambda: self.clock[0], lambda _state: None, REPO_NAME, branch, mock.Mock()
            )

    def _cache_bytes(self) -> bytes | None:
        p = self.state / "exec-spec-cache.json"
        return p.read_bytes() if p.is_file() else None

    def test_s_com_1_paired_approvals_same_destination_and_eligible_gated_code_control(self):
        # Paired arm A: report deliverable with repo_landing_available=True -> eligible & enqueued
        rc_rep = self._launch_outer(
            self._args(name="w-paired-report", role="policy-auditor"),
            facts_provider=lambda _n, _r, _s: _valid_raw_facts(deliverable_kind="report", repo_landing_available=True),
        )
        self.assertEqual(rc_rep, 0)
        self.assertEqual(len(self.transport.queue_posts), 1)
        cache_after_rep = self._cache_bytes()
        self.assertIsNotNone(cache_after_rep)

        # Paired arm B: required_landed_code with SAME artifact spec, permissions, and repo_landing_available=True -> durably refused, 0 writes, cache unchanged
        with self.assertRaises(self.cf.D["Refusal"]) as cm_ref:
            self._launch_outer(
                self._args(name="w-paired-landed", role="policy-auditor"),
                facts_provider=lambda _n, _r, _s: _valid_raw_facts(
                    approval_id="appr-2", deliverable_kind="required_landed_code", repo_landing_available=True
                ),
            )
        self.assertIn("contradictory_proof", str(cm_ref.exception))
        self.assertEqual(len(self.transport.queue_posts), 1)
        self.assertFalse((self.state / "cloud" / "w-paired-landed.json").exists())
        self.assertEqual(self._cache_bytes(), cache_after_rep)

        # Control: eligible gated-code launch (coder role: land_gated/write/main_gated/branch+dest/landed_commit) -> eligible & enqueued
        rc_code = self._launch_outer(
            self._args(name="w-gated-coder", role="coder", hard="1200"),
            branch="work/gated-coder",
            facts_provider=lambda _n, _r, _s: _valid_raw_facts(
                approval_id="appr-3", deliverable_kind="required_landed_code", repo_landing_available=True
            ),
        )
        self.assertEqual(rc_code, 0)
        self.assertEqual(len(self.transport.queue_posts), 2)

    def test_s_com_2_to_5_rejection_matrix_including_disguised_workspace_write_and_report_branch_dest(self):
        pre_cache = self.state / "exec-spec-cache.json"
        pre_bytes = json.dumps({"specs": {"preexisting": {"spec_json": "{}", "spec_sha256": "0" * 64, "deadline_epoch_s": 1, "work_id": ""}}}, sort_keys=True).encode("utf-8")
        pre_cache.write_bytes(pre_bytes)

        cat_path = self.state / "roles.json"
        cat_path.write_text(json.dumps({
            "schema": "fleetkit.role_catalog.v1",
            "roles": {
                "ws-only-coder": {
                    "authority": {"effect_class": "workspace_write", "repo_access": "write", "landing_policy": "none", "preview_access": "none", "egress_profile": "standard", "delegation": {"allowed": False, "max_depth": 0, "max_children": 0}},
                    "proof_requirement": "turn_evidence",
                    "default_limits": {"timeout_seconds": 300, "max_model_calls": 10},
                },
                "disguised-ws-gated": {
                    "authority": {"effect_class": "workspace_write", "repo_access": "write", "landing_policy": "main_gated", "preview_access": "none", "egress_profile": "standard", "delegation": {"allowed": False, "max_depth": 0, "max_children": 0}},
                    "proof_requirement": "landed_commit",
                    "default_limits": {"timeout_seconds": 300, "max_model_calls": 10},
                },
                "deleg-role": {
                    "authority": {"effect_class": "artifact_only", "repo_access": "read", "landing_policy": "none", "preview_access": "none", "egress_profile": "read_only", "delegation": {"allowed": True, "max_depth": 1, "max_children": 1}},
                    "proof_requirement": "turn_evidence",
                    "default_limits": {"timeout_seconds": 300, "max_model_calls": 10},
                },
                "verify-report": {
                    "authority": {"effect_class": "artifact_only", "repo_access": "read", "landing_policy": "none", "preview_access": "none", "egress_profile": "read_only", "delegation": {"allowed": False, "max_depth": 0, "max_children": 0}},
                    "proof_requirement": "verify_verdict",
                    "default_limits": {"timeout_seconds": 300, "max_model_calls": 10},
                },
            },
        }), encoding="utf-8")

        cases = [
            ("w-verdict-rep", "verify-report", {}, "contradictory_proof"),
            ("w-wsonly", "ws-only-coder", {}, "workspace_only_coding_refused"),
            ("w-disguised-ws", "disguised-ws-gated", {"deliverable_kind": "required_landed_code"}, "contradictory_proof"),
            ("w-revoked", "deleg-role", {"approval_revoked": True, "delegation_supported": True}, "approval_revoked"),
            ("w-stale", "deleg-role", {"approval_expires_epoch_s": 1900000000, "delegation_supported": True}, "approval_stale"),
            ("w-rev-mm", "deleg-role", {"approved_criteria_rev": "crit-old", "delegation_supported": True}, "criteria_revision_mismatch"),
            ("w-unsup-del", "deleg-role", {"delegation_supported": False}, "unsupported_delegation"),
            ("w-bad-appr", "deleg-role", {"approver_id": "other-principal", "delegation_supported": True}, "approver_principal_mismatch"),
            ("w-bad-assr", "deleg-role", {"assessor_id": "author-1", "delegation_supported": True}, "assessor_not_independent"),
            ("w-no-land-repo", "deleg-role", {"deliverable_kind": "required_landed_code", "repo_landing_available": False, "delegation_supported": True}, "required_landed_code_unavailable"),
        ]
        for wname, role, ov, want_code in cases:
            with self.subTest(case=wname):
                with self.assertRaises(self.cf.D["Refusal"]) as cm:
                    self._launch_outer(
                        self._args(name=wname, role=role),
                        facts_provider=lambda _n, _r, _s, _ov=ov: _valid_raw_facts(**_ov),
                        env=self._env(catalog_path=cat_path),
                    )
                self.assertIn(want_code, str(cm.exception))
                self.assertEqual(self.transport.queue_posts, [])
                self.assertFalse((self.state / "cloud" / f"{wname}.json").exists())
                self.assertEqual(self._cache_bytes(), pre_bytes)

        # Direct Lean kernel check: invalid report branch or destination refused as contradictory_proof
        for bad_field in ({"selected_branch": "work/bad"}, {"selected_landing_destination": "refs/heads/main"}):
            p = dict(_valid_raw_facts(deliverable_kind="report"),
                     now_epoch_s=1900000000, effect_class="artifact_only", repo_access="read",
                     landing_policy="none", proof_requirement="turn_evidence",
                     delegation_enabled=False, selected_branch="", selected_landing_destination="")
            p.update(bad_field)
            dec = decide_commission_check(p)
            self.assertEqual(dec, {"eligible": False, "error_code": "contradictory_proof"})

    def test_s_com_6_restart_read_status_changed_issue_recipient_corrupt_cache_and_catalog_drift(self):
        with self.assertRaises(self.cf.D["Refusal"]) as cm:
            self._launch_outer(
                self._args(name="w-persist-ref", role="policy-auditor", issue=2589, reports_to="lead-ops"),
                facts_provider=lambda _n, _r, _s: _valid_raw_facts(approval_revoked=True),
            )
        self.assertIn("approval_revoked", str(cm.exception))

        # Fresh restart: actual cmd_read & status_lines return original error_code verbatim for authorized owner+supervisor
        with mock.patch.dict(os.environ, self._env(owner="owner-1", supervisor_id="sup-1"), clear=False), \
             mock.patch.dict(self.cf.D["H"], {"state_dir_path": lambda: self.state}), \
             mock.patch.dict(self.cf.D, {"route": lambda _n: None, "list_records": lambda _st: []}):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = self.cw.cmd_read(types.SimpleNamespace(name="w-persist-ref", limit=20), mock.Mock(), lambda: self.clock[0])
            self.assertEqual(rc, 0)
            self.assertIn("error: approval_revoked", buf.getvalue())
            lines, rows = self.cw.status_lines(mock.Mock(), self.state)
            self.assertTrue(any("w-persist-ref" in ln and "approval_revoked" in ln for ln in lines))
            self.assertEqual(rows[0]["error_code"], "approval_revoked")

        # Unauthorized owner/supervisor cannot see refusal via cmd_read or status_lines
        with mock.patch.dict(os.environ, self._env(owner="other-owner", supervisor_id="sup-1"), clear=False), \
             mock.patch.dict(self.cf.D["H"], {"state_dir_path": lambda: self.state}), \
             mock.patch.dict(self.cf.D, {"route": lambda _n: None, "list_records": lambda _st: []}):
            ent, err = self.cf._authorized_refusal_for_read("w-persist-ref", self.state)
            self.assertIsNone(ent)
            self.assertEqual(err, "")
            u_lines, u_rows = self.cf._status_authorized_refusals(self.state, set())
            self.assertEqual(u_lines, [])
            self.assertEqual(u_rows, [])

        # Clock advance + missing/drifted catalog: identical raw inputs -> original error_code verbatim
        self.clock[0] += 180.0
        with self.assertRaises(self.cf.D["Refusal"]) as cm_same:
            self._launch_outer(
                self._args(name="w-persist-ref", role="policy-auditor", issue=2589, reports_to="lead-ops"),
                facts_provider=lambda _n, _r, _s: _valid_raw_facts(approval_revoked=False),
                env=self._env(catalog_path=self.state / "missing-catalog.json"),
            )
        self.assertIn("approval_revoked", str(cm_same.exception))

        # Changed issue OR changed reports_to -> spec_digest_mismatch, original record unmutated
        for label, ov_args in (("changed_issue", dict(issue=9999)), ("changed_recipient", dict(reports_to="other-lead"))):
            with self.subTest(case=label):
                with self.assertRaises(self.cf.D["Refusal"]) as cm_chg:
                    self._launch_outer(
                        self._args(name="w-persist-ref", role="policy-auditor", **ov_args),
                        facts_provider=lambda _n, _r, _s: _valid_raw_facts(approval_revoked=False),
                        env=self._env(catalog_path=self.state / "missing-catalog.json"),
                    )
                self.assertIn("spec_digest_mismatch", str(cm_chg.exception))
        self.assertEqual(self.transport.queue_posts, [])

        # Ambiguous worker name (>1 refused entries under same owner+supervisor) refused loudly in cmd_read & status_lines
        store = SubmissionStore(self.state / "exec-submissions.json")
        store.record_local_pre_send_refusal(
            "direct:7:owner-1:11:requester-2:10:extra-key", "b" * 64, "approval_stale",
            refusal_meta={"owner": "owner-1", "supervisor_id": "sup-1", "worker": "w-persist-ref", "idempotency_key": "extra-key"},
        )
        with mock.patch.dict(os.environ, self._env(owner="owner-1", supervisor_id="sup-1"), clear=False), \
             mock.patch.dict(self.cf.D["H"], {"state_dir_path": lambda: self.state}), \
             mock.patch.dict(self.cf.D, {"route": lambda _n: None, "list_records": lambda _st: []}):
            with self.assertRaises(self.cf.D["H"]["LaunchError"]) as cm_amb:
                self.cw.cmd_read(types.SimpleNamespace(name="w-persist-ref", limit=20), mock.Mock(), lambda: self.clock[0])
            self.assertIn("ambiguous_refusal_record", str(cm_amb.exception))
            a_lines, a_rows = self.cw.status_lines(mock.Mock(), self.state)
            self.assertTrue(any("ambiguous_refusal_record" in ln for ln in a_lines))
            self.assertEqual(a_rows[0]["error_code"], "ambiguous_refusal_record")

        # Corrupt cached spec digest refused loudly
        corrupt_dk = "direct:7:owner-1:11:requester-1:16:" + self.cf.launch_key("requester-1", "ses_w-corrupt")
        (self.state / "exec-spec-cache.json").write_text(json.dumps({
            "specs": {corrupt_dk: {"spec_json": json.dumps({"schema": "workspec.v1"}), "spec_sha256": "f" * 64, "deadline_epoch_s": 1900000600, "work_id": ""}}
        }), encoding="utf-8")
        with self.assertRaises(self.cf.D["Refusal"]):
            self.cf._load_or_save_exec_spec(self.state, corrupt_dk, "k", None, 1900000600, allow_create=False)

    def test_s_com_7_crash_before_send_reconciles_after_catalog_drift_with_zero_resends(self):
        crash_tr = _SyntheticQueueBlobTransport()
        crash_tr.fail_submit_exc = TransportError("transport_io_error", "simulated crash before send")
        with self.assertRaises(self.cf.D["CloudError"]):
            self._launch_outer(
                self._args(name="w-crash-drift", role="policy-auditor"),
                facts_provider=lambda _n, _r, _s: _valid_raw_facts(),
                transport=crash_tr,
            )
        self.assertEqual(len(crash_tr.queue_posts), 0)
        self.assertIsNotNone(self._cache_bytes())

        # Drift/delete catalog BEFORE queued restart -> reconciles cleanly via cached caller_fingerprint, 0 resends
        reconcile_tr = _SyntheticQueueBlobTransport()
        with self.assertRaises(self.cf.D["CloudError"]) as cm_rec:
            self._launch_outer(
                self._args(name="w-crash-drift", role="policy-auditor"),
                facts_provider=lambda _n, _r, _s: _valid_raw_facts(),
                env=self._env(catalog_path=self.state / "drifted-missing-catalog.json"),
                transport=reconcile_tr,
            )
        self.assertIn("indeterminate", str(cm_rec.exception))
        self.assertEqual(len(reconcile_tr.queue_posts), 0)
        self.assertEqual(len(reconcile_tr.lookups), 1)

    def test_s_com_8_real_concurrent_contenders_both_winner_orders_different_fingerprints_and_stray_cache(self):
        # Order A: real concurrent threads racing with different fingerprints where eligible wins lock first
        store_a = SubmissionStore(self.state / "race-a.json")
        dk_a = "direct:7:owner-1:11:requester-1:8:race-a-k"
        barrier_a = threading.Barrier(2)
        results_a: dict[str, dict] = {}

        def _t_elig():
            def _chk():
                barrier_a.wait(timeout=5.0)
                return {"eligible": True, "error_code": ""}
            results_a["elig"] = store_a.try_commission_and_begin_submit(
                dk_a, "a" * 64, _chk, refusal_meta={"caller_fingerprint": "fp-elig"}
            )

        def _t_ref():
            barrier_a.wait(timeout=5.0)
            results_a["ref"] = store_a.record_local_pre_send_refusal(
                dk_a, "b" * 64, "approval_revoked", refusal_meta={"caller_fingerprint": "fp-ref"}
            )

        t1, t2 = threading.Thread(target=_t_elig), threading.Thread(target=_t_ref)
        t1.start(); t2.start(); t1.join(5.0); t2.join(5.0)
        self.assertEqual(results_a["elig"]["action"], "allow_initial_submit")
        self.assertEqual(results_a["ref"]["next_state"], "transport_queued")
        self.assertEqual(store_a.get(dk_a)["state"], "transport_queued")

        # Order B: real concurrent threads where refusal wins lock first while eligible stages stray cache;
        # different fingerprint retry gets spec_digest_mismatch (original refusal preserved), same fingerprint gets original refusal, 0 sends
        store_b = SubmissionStore(self.state / "exec-submissions.json")
        sid_b = "ses_w-race-b"
        ikey_b = self.cf.launch_key("requester-1", sid_b)
        dk_b = "direct:7:owner-1:11:requester-1:%d:%s" % (len(ikey_b), ikey_b)
        fp_ref = self.cf._raw_caller_fingerprint(
            REPO_NAME, "work/comm-1", "main", "policy-auditor", "Commissioned read-only audit brief", False, 600,
            issue=2589, reports_to="lead-ops",
        )
        # Plant stray cache entry as if losing eligible racer staged exec-spec-cache.json before losing SubmissionStore lock
        (self.state / "exec-spec-cache.json").write_text(json.dumps({
            "specs": {dk_b: {"spec_json": "{}", "spec_sha256": "d" * 64, "deadline_epoch_s": 1900000600, "work_id": "", "caller_fingerprint": fp_ref}}
        }, sort_keys=True), encoding="utf-8")

        gate_ref_done = threading.Event()
        results_b: dict[str, dict] = {}

        def _b_ref():
            results_b["ref"] = store_b.record_local_pre_send_refusal(
                dk_b, "d" * 64, "required_landed_code_unavailable",
                refusal_meta={"owner": "owner-1", "supervisor_id": "sup-1", "worker": "w-race-b", "idempotency_key": ikey_b, "caller_fingerprint": fp_ref, "deadline_epoch_s": 1900000600},
            )
            gate_ref_done.set()

        def _b_elig_diff_fp():
            gate_ref_done.wait(timeout=5.0)
            results_b["elig_diff"] = store_b.try_commission_and_begin_submit(
                dk_b, "e" * 64, lambda: {"eligible": True, "error_code": ""},
                refusal_meta={"caller_fingerprint": "fp-different"},
            )

        tb1, tb2 = threading.Thread(target=_b_ref), threading.Thread(target=_b_elig_diff_fp)
        tb1.start(); tb2.start(); tb1.join(5.0); tb2.join(5.0)
        self.assertEqual(results_b["ref"]["next_state"], "rejected")
        self.assertEqual(results_b["elig_diff"]["error_code"], "spec_digest_mismatch")
        self.assertEqual(store_b.get(dk_b)["error_code"], "required_landed_code_unavailable")

        # Restart: stray cache MUST NOT authorize resend or mask authoritative refusal
        tr_b = _SyntheticQueueBlobTransport()
        with self.assertRaises(self.cf.D["Refusal"]) as cm_b:
            self._launch_outer(
                self._args(name="w-race-b", role="policy-auditor", issue=2589, reports_to="lead-ops"),
                facts_provider=lambda _n, _r, _s: _valid_raw_facts(deliverable_kind="report"),
                transport=tr_b,
            )
        self.assertIn("required_landed_code_unavailable", str(cm_b.exception))
        self.assertEqual(tr_b.queue_posts, [])
