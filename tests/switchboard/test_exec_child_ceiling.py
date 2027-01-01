"""Tests for additive `authority.delegation.child_ceiling` in WorkSpec v1 and FleetKit role catalog (#2589).

Verifies:
  1. Role catalog `delegatable_roles` validation (fail-closed on unknown role, duplicate, self, or delegation.allowed=false).
  2. Tightest `child_ceiling` computed from `delegatable_roles` (no larger than listed roles need; zero role names on the wire;
     omitted when `delegatable_roles` is absent or empty so today's rule applies).
  3. Strict `codec.validate_workspec` / `validate_child_ceiling` accepting valid `child_ceiling` and rejecting odd/unknown fields,
     invalid enums, bad `landing_destinations`, and `child_ceiling` when `delegation.allowed=false`.
  4. Compiled Lean 4.37.0 `exec.admit`: read-only caretaker with `child_ceiling` admitted; holder's own runtime authority stays
     read-only; delegated `coder` child admitted against parent's `child_ceiling`; widening any field or delegating without
     `delegation.allowed=true` refused fail-closed; shared `tests/fixtures/child_ceiling_vectors.json` hash parity.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import sys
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
from fleetkit.core.kernel_client import KernelError
from fleetkit.exec_client.kernel import MANDATE_CHILD_HOLD_REASONS

_REAL_BIN = REPO_ROOT / "fsm" / "generic-exec-kernel" / ".lake" / "build" / "bin" / "fleet-generic-exec-kernel"
_FAKE_BIN = REPO_ROOT / "tests" / "fixtures" / "fake_generic_exec_kernel.py"
_SHARED_VECTORS = REPO_ROOT / "tests" / "fixtures" / "child_ceiling_vectors.json"


def _kernel_bin_for_test() -> str:
    env_bin = os.environ.get("FLEET_EXEC_KERNEL_BIN")
    if env_bin and os.path.isfile(env_bin) and os.access(env_bin, os.X_OK):
        return env_bin
    if _REAL_BIN.is_file() and os.access(str(_REAL_BIN), os.X_OK):
        return str(_REAL_BIN)
    return str(_FAKE_BIN)


def _auth_origin(origin="direct", *, ceiling_override=None, allowed_landing_destinations=None):
    ceiling = {
        "effect_class": "land_gated",
        "repo_access": "write",
        "landing_policy": "main_gated",
        "preview_access": "none",
        "egress_profile": "standard",
        "github_api_access": "write",
        "delegation": {"allowed": True, "remaining_depth": 2, "remaining_children": 1000000},
        "min_proof_requirement": "turn_evidence",
        "deadline_epoch_s": 1797900000,
        "remaining_timeout_seconds": 10000,
        "remaining_seats": 4,
        "max_inflight": 10,
        "current_inflight": 0,
        "max_brief_bytes": 65536,
    }
    if ceiling_override:
        ceiling.update(ceiling_override)
    return {
        "origin": origin,
        "caller_id": "caller-alpha",
        "owner": "acme-owner",
        "parent_work_id": "wrk_parent_1" if origin == "delegated" else "",
        "parent_state": "running",
        "allowed_supervisors": ["supervisor-alpha"],
        "allowed_repos": ["acme-org/widget-service"],
        "allowed_landing_destinations": list(allowed_landing_destinations if allowed_landing_destinations is not None else ["refs/heads/main"]),
        "grant_ceiling": ceiling,
        "now_epoch_s": 1797868000,
    }


class TestExecChildCeiling(Base):
    def setUp(self):
        super().setUp()
        self.kbin = _kernel_bin_for_test()

    def test_caretaker_computes_tightest_child_ceiling_with_no_role_names_on_wire(self):
        # 1) Default caretaker (no explicit child_landing_destinations): landing is NEVER handed out by default!
        #    Ceiling allows coding work without landing (workspace_write, landing_policy="none", allowed_landing_destinations=[]).
        spec_default = ec.translate_role_to_workspec(
            role_name="caretaker",
            operation_id="op_ct_default",
            idempotency_key="idem_ct_default",
            repo="acme-org/widget-service",
            ref="main",
            brief_text="Supervise charter work.",
            deadline_epoch_s=1797876000,
            supervisor_delivery_target="supervisor-alpha",
            correlation_id="ask-2589",
        )
        self.assertEqual(spec_default["authority"]["delegation"]["child_ceiling"], {
            "effect_class": "workspace_write",
            "repo_access": "write",
            "landing_policy": "none",
            "allowed_landing_destinations": [],
            "preview_access": "none",
            "egress_profile": "standard",
            "github_api_access": "none",
        })
        self.assertEqual(ec.admit_workspec(spec_default, _auth_origin("direct"), binary=self.kbin)["decision"], "admit")

        # 2) Narrower child_delegatable_roles override (read-only caller launching read-only-delegating caretaker):
        spec_ro = ec.translate_role_to_workspec(
            role_name="caretaker",
            operation_id="op_ct_ro",
            idempotency_key="idem_ct_ro",
            repo="acme-org/widget-service",
            ref="main",
            brief_text="Read-only supervision.",
            deadline_epoch_s=1797876000,
            supervisor_delivery_target="supervisor-alpha",
            child_delegatable_roles=["tester", "policy-auditor"],
        )
        self.assertEqual(spec_ro["authority"]["delegation"]["child_ceiling"], {
            "effect_class": "artifact_only",
            "repo_access": "read",
            "landing_policy": "verify_only",
            "allowed_landing_destinations": [],
            "preview_access": "none",
            "egress_profile": "read_only",
            "github_api_access": "none",
        })
        ro_origin = _auth_origin("direct", ceiling_override={
            "effect_class": "artifact_only", "repo_access": "read", "landing_policy": "verify_only",
            "egress_profile": "standard", "github_api_access": "write",
        })
        self.assertEqual(ec.admit_workspec(spec_ro, ro_origin, binary=self.kbin)["decision"], "admit")

        # 3) Explicit child_landing_destinations opts into gated landing ONLY for those destinations:
        spec = ec.translate_role_to_workspec(
            role_name="caretaker",
            operation_id="op_ct_1",
            idempotency_key="idem_ct_1",
            repo="acme-org/widget-service",
            ref="main",
            brief_text="Supervise charter work.",
            deadline_epoch_s=1797876000,
            supervisor_delivery_target="supervisor-alpha",
            correlation_id="ask-2589",
            child_landing_destinations=["refs/heads/main"],
        )
        # Holder's OWN runtime rights stay strictly read-only!
        self.assertEqual(spec["authority"]["effect_class"], "artifact_only")
        self.assertEqual(spec["authority"]["repo_access"], "read")
        self.assertEqual(spec["authority"]["landing_policy"], "none")
        self.assertEqual(spec["authority"]["github_api_access"], "none")

        # Computed child_ceiling from ["coder", "tester", "policy-auditor"] is tightest union — no larger than needed!
        deleg = spec["authority"]["delegation"]
        self.assertNotIn("delegatable_roles", deleg)
        cc = deleg["child_ceiling"]
        self.assertEqual(cc, {
            "effect_class": "land_gated",
            "repo_access": "write",
            "landing_policy": "main_gated",
            "allowed_landing_destinations": ["refs/heads/main"],
            "preview_access": "none",
            "egress_profile": "standard",
            "github_api_access": "none",  # caretaker has write, but children don't need it -> stays none!
        })
        # No role names anywhere in authority.delegation
        deleg_json = json.dumps(deleg)
        for rname in ("coder", "tester", "policy-auditor", "caretaker"):
            self.assertNotIn(rname, deleg_json)

        # Admitted by compiled Lean exec.admit!
        adm = ec.admit_workspec(spec, _auth_origin("direct"), binary=self.kbin)
        self.assertEqual(adm["decision"], "admit", adm)

    def test_role_without_delegatable_roles_omits_child_ceiling_and_keeps_legacy_rule(self):
        cat = copy.deepcopy(ec.load_role_catalog())
        cat["caretaker"]["authority"]["delegation"].pop("delegatable_roles", None)
        spec = ec.translate_role_to_workspec(
            role_name="caretaker",
            operation_id="op_ct_nocc",
            idempotency_key="idem_ct_nocc",
            repo="acme-org/widget-service",
            ref="main",
            brief_text="Supervise charter work.",
            deadline_epoch_s=1797876000,
            catalog=cat,
        )
        self.assertNotIn("child_ceiling", spec["authority"]["delegation"])
        adm = ec.admit_workspec(spec, _auth_origin("direct"), binary=self.kbin)
        self.assertEqual(adm["decision"], "admit", adm)

    def test_delegated_coder_child_admitted_against_parent_child_ceiling_and_widening_refused(self):
        # Parent caretaker has read-only own rights + child_ceiling allowing coder (land_gated/write/main_gated, gh=none).
        parent_cc = ec.compute_child_ceiling("caretaker", ec.load_role_catalog(), landing_destinations=["refs/heads/main"])
        self.assertIsNotNone(parent_cc)

        # Server binds child's grant_ceiling from parent's child_ceiling:
        child_origin = _auth_origin(
            "delegated",
            ceiling_override={
                "effect_class": parent_cc["effect_class"],
                "repo_access": parent_cc["repo_access"],
                "landing_policy": parent_cc["landing_policy"],
                "preview_access": parent_cc["preview_access"],
                "egress_profile": parent_cc["egress_profile"],
                "github_api_access": parent_cc["github_api_access"],
            },
            allowed_landing_destinations=parent_cc["allowed_landing_destinations"],
        )

        # 1) Delegated coder child is ADMITTED under parent's child_ceiling!
        coder_spec = ec.translate_role_to_workspec(
            role_name="coder",
            operation_id="op_child_coder",
            idempotency_key="idem_child_coder",
            repo="acme-org/widget-service",
            ref="main",
            branch="work/fix-1",
            landing_destination="refs/heads/main",
            brief_text="Implement bounded fix.",
            deadline_epoch_s=1797876000,
            supervisor_delivery_target="supervisor-alpha",
        )
        adm_ok = ec.admit_workspec(coder_spec, child_origin, binary=self.kbin)
        self.assertEqual(adm_ok["decision"], "admit", adm_ok)

        # 2) Child trying to exceed parent's child_ceiling (github_api_access="write" or preview="read" or rogue dest) -> REJECTED!
        bad_gh = copy.deepcopy(coder_spec)
        bad_gh["authority"]["github_api_access"] = "write"
        self.assertEqual(ec.admit_workspec(bad_gh, child_origin, binary=self.kbin)["error_code"], "authority_widening")

        bad_dest = copy.deepcopy(coder_spec)
        bad_dest["target"]["landing_destination"] = "refs/heads/rogue"
        self.assertEqual(ec.admit_workspec(bad_dest, child_origin, binary=self.kbin)["error_code"], "landing_gate_bypass_forbidden")

        # 3) Delegated sub-caretaker narrowing child_ceiling (verify_only) -> ADMITTED; widening preview -> REJECTED!
        sub_spec = ec.translate_role_to_workspec(
            role_name="caretaker",
            operation_id="op_sub_ct",
            idempotency_key="idem_sub_ct",
            repo="acme-org/widget-service",
            ref="main",
            brief_text="Sub-caretaker.",
            deadline_epoch_s=1797876000,
            supervisor_delivery_target="supervisor-alpha",
        )
        sub_spec["authority"]["github_api_access"] = "none"
        sub_spec["authority"]["delegation"]["max_depth"] = 1
        sub_spec["authority"]["delegation"]["child_ceiling"] = {
            "effect_class": "read_only",
            "repo_access": "read",
            "landing_policy": "verify_only",
            "allowed_landing_destinations": [],
            "preview_access": "none",
            "egress_profile": "read_only",
            "github_api_access": "none",
        }
        self.assertEqual(ec.admit_workspec(sub_spec, child_origin, binary=self.kbin)["decision"], "admit")

        sub_widen = copy.deepcopy(sub_spec)
        sub_widen["authority"]["delegation"]["child_ceiling"]["preview_access"] = "read"
        self.assertEqual(ec.admit_workspec(sub_widen, child_origin, binary=self.kbin)["error_code"], "authority_widening")

    def test_codec_and_catalog_reject_odd_or_invalid_child_ceiling_and_delegatable_roles(self):
        # 1) Codec rejects unknown field, missing field, bad enum, bad landing_destinations, and present with allowed=False
        base_spec = ec.translate_role_to_workspec(
            role_name="caretaker",
            operation_id="op_bad_1",
            idempotency_key="idem_bad_1",
            repo="acme-org/widget-service",
            ref="main",
            brief_text="Check.",
            deadline_epoch_s=1797876000,
            child_landing_destinations=["refs/heads/main"],
        )
        s_unk = copy.deepcopy(base_spec)
        s_unk["authority"]["delegation"]["child_ceiling"]["extra"] = 1
        with self.assertRaises(ec.CodecError) as cm:
            ec.validate_workspec(s_unk)
        self.assertEqual(cm.exception.code, "unknown_field")

        s_no_deleg = copy.deepcopy(base_spec)
        s_no_deleg["authority"]["delegation"]["allowed"] = False
        with self.assertRaises(ec.CodecError) as cm2:
            ec.validate_workspec(s_no_deleg)
        self.assertEqual(cm2.exception.code, "delegation_forbidden")

        s_bad_enum = copy.deepcopy(base_spec)
        s_bad_enum["authority"]["delegation"]["child_ceiling"]["effect_class"] = "root_all"
        with self.assertRaises(ec.CodecError) as cm3:
            ec.validate_workspec(s_bad_enum)
        self.assertEqual(cm3.exception.code, "authority_widening")

        s_bad_dest = copy.deepcopy(base_spec)
        s_bad_dest["authority"]["delegation"]["child_ceiling"]["allowed_landing_destinations"] = ["refs/heads/main", "refs/heads/main"]
        with self.assertRaises(ec.CodecError):
            ec.validate_workspec(s_bad_dest)

        # Old key name "landing_destinations" is strictly refused (unknown_field); missing allowed_landing_destinations is refused
        s_old_key = copy.deepcopy(base_spec)
        s_old_key["authority"]["delegation"]["child_ceiling"]["landing_destinations"] = s_old_key["authority"]["delegation"]["child_ceiling"].pop("allowed_landing_destinations")
        with self.assertRaises(ec.CodecError) as cm_old:
            ec.validate_workspec(s_old_key)
        self.assertEqual(cm_old.exception.code, "unknown_field")

        s_no_dest_key = copy.deepcopy(base_spec)
        s_no_dest_key["authority"]["delegation"]["child_ceiling"].pop("allowed_landing_destinations")
        with self.assertRaises(ec.CodecError) as cm_miss:
            ec.validate_workspec(s_no_dest_key)
        self.assertEqual(cm_miss.exception.code, "missing_required_field")

        # Gated landing_policy in child_ceiling with empty allowed_landing_destinations is refused by Lean exec.admit
        s_empty_gated = copy.deepcopy(base_spec)
        s_empty_gated["authority"]["delegation"]["child_ceiling"]["allowed_landing_destinations"] = []
        self.assertEqual(ec.admit_workspec(s_empty_gated, _auth_origin("direct"), binary=self.kbin)["error_code"], "landing_gate_bypass_forbidden")

        # 2) Catalog rejects delegatable_roles with allowed=false, unknown role, duplicate, or self-reference
        raw_cat = json.loads((REPO_ROOT / "agents" / "role-catalog.json").read_text(encoding="utf-8"))
        for mut_name, mut_fn in (
            ("non_delegating", lambda d: d["roles"]["coder"]["authority"]["delegation"].__setitem__("delegatable_roles", ["tester"])),
            ("unknown_role", lambda d: d["roles"]["caretaker"]["authority"]["delegation"].__setitem__("delegatable_roles", ["no-such-role"])),
            ("duplicate", lambda d: d["roles"]["caretaker"]["authority"]["delegation"].__setitem__("delegatable_roles", ["coder", "coder"])),
            ("self_ref", lambda d: d["roles"]["caretaker"]["authority"]["delegation"].__setitem__("delegatable_roles", ["caretaker"])),
        ):
            bad = copy.deepcopy(raw_cat)
            mut_fn(bad)
            p = self.home / f"bad-{mut_name}.json"
            p.write_text(json.dumps(bad), encoding="utf-8")
            with self.assertRaises(ec.RoleCatalogError, msg=mut_name):
                ec.load_role_catalog(p)

    def test_prepare_delegated_launch_pre_send_check_and_cycle_and_strict_has_child_ceiling(self):
        # Decision 2: prepare_delegated_launch checks child against parent's effective ceiling via compiled Lean exec.admit!
        parent_cc = ec.compute_child_ceiling("caretaker", ec.load_role_catalog(), landing_destinations=["refs/heads/main"])
        parent_ctx = {
            "owner": "acme-owner",
            "parent_work_id": "wrk_ct_parent",
            "parent_state": "running",
            "allowed_supervisors": ["supervisor-alpha"],
            "allowed_repos": ["acme-org/widget-service"],
            "now_epoch_s": 1797868000,
            "effective_grant": {
                "repo": "acme-org/widget-service",
                "effect_class": "artifact_only",
                "repo_access": "read",
                "landing_policy": "none",
                "allowed_landing_destinations": [],
                "preview_access": "none",
                "egress_profile": "standard",
                "github_api_access": "write",
                "delegation": {"allowed": True, "max_depth": 2, "max_children": 10, "child_ceiling": parent_cc},
                "deadline_epoch_s": 1797900000,
                "max_seats": 4,
                "max_brief_bytes": 65536,
            },
        }
        # Allowed coder child -> passes pre-send Lean check and returns child_file envelope
        spec_ok, env_ok = ec.prepare_delegated_launch(
            role_name="coder",
            operation_id="op_del_ok",
            idempotency_key="idem_del_ok",
            repo="acme-org/widget-service",
            ref="main",
            branch="work/fix",
            landing_destination="refs/heads/main",
            brief_text="Implement fix.",
            deadline_epoch_s=1797876000,
            supervisor_delivery_target="supervisor-alpha",
            parent_context=parent_ctx,
            kernel_bin=self.kbin,
        )
        self.assertEqual(len(env_ok["launches"]), 1)
        # Widening child (rogue landing destination) -> refused BEFORE sending with landing_gate_bypass_forbidden!
        with self.assertRaises(ec.CodecError) as cm_wide:
            ec.prepare_delegated_launch(
                role_name="coder",
                operation_id="op_del_bad",
                idempotency_key="idem_del_bad",
                repo="acme-org/widget-service",
                ref="main",
                branch="work/fix",
                landing_destination="refs/heads/rogue",
                brief_text="Implement fix.",
                deadline_epoch_s=1797876000,
                supervisor_delivery_target="supervisor-alpha",
                parent_context=parent_ctx,
                kernel_bin=self.kbin,
            )
        self.assertEqual(cm_wide.exception.code, "landing_gate_bypass_forbidden")

        # When parent_context is None (not known locally), prepare_delegated_launch emits without guessing
        _, env_unknown = ec.prepare_delegated_launch(
            role_name="coder",
            operation_id="op_del_unk",
            idempotency_key="idem_del_unk",
            repo="acme-org/widget-service",
            ref="main",
            branch="work/fix",
            landing_destination="refs/heads/any",
            brief_text="Implement fix.",
            deadline_epoch_s=1797876000,
            parent_context=None,
        )
        self.assertEqual(len(env_unknown["launches"]), 1)

        # Optional mandate action is tri-state: absent is the legacy/not-mandate-bound path;
        # a present complete action is enforced; every present malformed value refuses.
        admissions = []
        real_check = ec.check_delegated_child_against_parent

        def _observed_check(child_spec, child_ctx, **kwargs):
            decision = real_check(child_spec, child_ctx, **kwargs)
            admissions.append(decision)
            return decision

        def _child(key, action_marker=...):
            ctx = copy.deepcopy(parent_ctx)
            if action_marker is not ...:
                ctx["mandate_action"] = action_marker
            return ec.prepare_delegated_launch(
                role_name="coder",
                operation_id="op_" + key,
                idempotency_key=key,
                repo="acme-org/widget-service",
                ref="main",
                branch="work/fix",
                landing_destination="refs/heads/main",
                brief_text="Implement fix.",
                deadline_epoch_s=1797876000,
                parent_context=ctx,
                kernel_bin=self.kbin,
            )

        with mock.patch("fleetkit.exec_client.client.check_delegated_child_against_parent", side_effect=_observed_check):
            # Legacy absent action still admits exactly once.
            legacy_spec, legacy_env = _child("idem_legacy_absent")
            self.assertEqual(legacy_env["launches"], [legacy_spec])
            self.assertEqual(admissions[-1]["decision"], "admit")

            # Every Lean closed reason is the exact delegated rejection reason.
            for reason in sorted(MANDATE_CHILD_HOLD_REASONS):
                with self.assertRaises(ec.CodecError) as held:
                    _child("idem_held_" + reason, {"allow_new_children": False, "new_children_hold_reason": reason})
                self.assertEqual(held.exception.code, reason)

            malformed = (
                None, [], "unreadable", {},
                {"allow_new_children": False},
                {"new_children_hold_reason": "mandate_expired"},
                {"allow_new_children": False, "new_children_hold_reason": "unknown_reason"},
                {"allow_new_children": True, "new_children_hold_reason": "mandate_expired"},
                {"allow_new_children": "false", "new_children_hold_reason": "mandate_unreadable"},
            )
            for index, action in enumerate(malformed):
                with self.subTest(action=index):
                    with self.assertRaises(ec.CodecError) as bad:
                        _child("idem_bad_%d" % index, action)
                    self.assertEqual(bad.exception.code, "malformed_mandate_action")

            unreadable = {"allow_new_children": False, "new_children_hold_reason": "mandate_unreadable"}
            for wake in range(2):
                with self.assertRaises(ec.CodecError) as held:
                    _child("idem_deferred_%d" % wake, unreadable)
                self.assertEqual(held.exception.code, "mandate_unreadable")

            restored = {"allow_new_children": True, "new_children_hold_reason": ""}
            first_spec, first_env = _child("idem_deferred", restored)
            second_spec, second_env = _child("idem_deferred", restored)

        self.assertEqual(first_env["launches"], [first_spec])
        self.assertEqual(second_env["launches"], [second_spec])
        restored_admissions = admissions[-2:]
        self.assertEqual(len(restored_admissions), 2)
        self.assertEqual(restored_admissions[0], restored_admissions[1])
        # Model the real idempotent submission boundary with the kernel's own returned domain,
        # not a test-populated set of (parent, idempotency-key) tuples.
        started_by_domain = {}
        for spec, envelope, admission in ((first_spec, first_env, restored_admissions[0]), (second_spec, second_env, restored_admissions[1])):
            self.assertEqual(envelope["launches"], [spec])
            started_by_domain.setdefault(admission["domain_key"], envelope)
        self.assertEqual(len(started_by_domain), 1)

        # Decision 3: circular delegatable_roles of length 2 (A->B->A) and length 3 (A->B->C->A) are refused!
        raw_cat = json.loads((REPO_ROOT / "agents" / "role-catalog.json").read_text(encoding="utf-8"))
        for cyc_name, edges in (
            ("len2", [("role-a", ["role-b"]), ("role-b", ["role-a"])]),
            ("len3", [("role-a", ["role-b"]), ("role-b", ["role-c"]), ("role-c", ["role-a"])]),
        ):
            bad_cat = copy.deepcopy(raw_cat)
            for rname, dr in edges:
                r = copy.deepcopy(raw_cat["roles"]["caretaker"])
                r["client_label"] = rname
                r["authority"]["delegation"]["delegatable_roles"] = dr
                bad_cat["roles"][rname] = r
            p = self.home / f"cycle-{cyc_name}.json"
            p.write_text(json.dumps(bad_cat), encoding="utf-8")
            with self.assertRaises(ec.RoleCatalogError, msg=cyc_name):
                ec.load_role_catalog(p)

        # Strict Main.lean parsing: wrong-type has_child_ceiling or mismatched child_ceiling raises KernelError!
        from fleetkit.core.kernel_client import KernelError
        vec0 = json.loads((REPO_ROOT / "fsm" / "generic-exec-kernel" / "vectors.json").read_text(encoding="utf-8"))["vectors"][0]["params"]
        bad_type = copy.deepcopy(vec0)
        bad_type["has_child_ceiling"] = "yes"
        with self.assertRaises(KernelError):
            ec.decide_admit(bad_type, binary=self.kbin)
        bad_mismatch = copy.deepcopy(vec0)
        bad_mismatch["has_child_ceiling"] = False
        bad_mismatch["child_ceiling"] = parent_cc
        with self.assertRaises(KernelError):
            ec.decide_admit(bad_mismatch, binary=self.kbin)

    def test_mandate_action_kernel_shape_parity_and_version_skew(self):
        lean_text = (REPO_ROOT / "fsm" / "generic-exec-kernel" / "GenericExecKernel.lean").read_text(encoding="utf-8")
        helper = lean_text.split("def isMandateChildHoldReason", 1)[1].split("def decideAdmit", 1)[0]
        lean_reasons = frozenset(re.findall(r'"(mandate_[a-z_]+)"', helper))
        self.assertEqual(lean_reasons, MANDATE_CHILD_HOLD_REASONS)

        doc = json.loads((REPO_ROOT / "fsm" / "generic-exec-kernel" / "vectors.json").read_text(encoding="utf-8"))
        delegated = next(v for v in doc["vectors"] if v["method"] == "exec.admit" and v["params"].get("origin") == "delegated" and v["expected"]["decision"] == "admit")
        base_params = copy.deepcopy(delegated["params"])
        for reason in sorted(MANDATE_CHILD_HOLD_REASONS):
            with self.subTest(reason=reason):
                held = copy.deepcopy(base_params)
                held["allow_new_children"] = False
                held["new_children_hold_reason"] = reason
                self.assertEqual(ec.decide_admit(held, binary=self.kbin)["error_code"], reason)
                ignored_allow = copy.deepcopy(held)
                ignored_allow["allow_new_children"] = True
                with self.assertRaises(KernelError):
                    ec.decide_admit(ignored_allow, binary=self.kbin)

        for broken in (
            ("allow_new_children", True),
            ("new_children_hold_reason", "mandate_unreadable"),
        ):
            malformed = copy.deepcopy(base_params)
            malformed.pop("allow_new_children", None)
            malformed.pop("new_children_hold_reason", None)
            malformed[broken[0]] = broken[1]
            with self.assertRaises(KernelError):
                ec.decide_admit(malformed, binary=self.kbin)

        running = next(v for v in doc["vectors"] if v["id"] == "mnd_14_running_unreadable_option_a")
        from fleetkit.exec_client import kernel as exec_kernel
        fake_path = str(_FAKE_BIN)
        for row in doc["vectors"]:
            if row.get("id", "").startswith("mnd_1") and row.get("method") == "exec.mandate_running_action":
                real = exec_kernel.decide_mandate_running_action(row["params"], binary=self.kbin)
                fake = exec_kernel.decide_mandate_running_action(row["params"], binary=fake_path)
                self.assertEqual(real, row["expected"], row["id"])
                self.assertEqual(fake, real, row["id"])
        entry = exec_kernel._CLIENTS.pop(fake_path, None)
        if entry is not None:
            entry[0].close()
        with mock.patch.dict(os.environ, {"FLEET_FAKE_MANDATE_ACTION_SHAPE": "three-key"}):
            with self.assertRaises(KernelError):
                exec_kernel.decide_mandate_running_action(running["params"], binary=fake_path)
        entry = exec_kernel._CLIENTS.pop(fake_path, None)
        if entry is not None:
            entry[0].close()

        with mock.patch.dict(os.environ, {"FLEET_FAKE_GENERIC_EXEC_VERSION": "0.1.0"}):
            with self.assertRaises(KernelError) as incompatible:
                exec_kernel.decide_mandate_running_action(running["params"], binary=fake_path)
            self.assertIn("incompatible generic exec kernel protocol version", str(incompatible.exception))

    def test_shared_child_ceiling_vectors_hash_parity(self):
        raw_bytes = _SHARED_VECTORS.read_bytes()
        self.assertEqual(
            hashlib.sha256(raw_bytes).hexdigest(),
            "051505f6f7c3b6a3e8fc9864d1b78847424fdad33d774000fcb7696ceaeaea16",
        )
        vec_doc = json.loads(raw_bytes.decode("utf-8"))
        base = vec_doc["base_spec"]
        for name, expected_sha in vec_doc["vectors"].items():
            s = copy.deepcopy(base)
            s["operation_id"] = f"op_vec_{name}"
            if name != "missing":
                s["authority"]["delegation"]["child_ceiling"] = copy.deepcopy(vec_doc["child_ceilings"][name])
            ec.validate_workspec(s)
            self.assertEqual(ec.canonical_spec_sha256(s), expected_sha, name)
        # All four vectors produce distinct hashes -> child_ceiling is bound into spec_sha256!
        self.assertEqual(len(set(vec_doc["vectors"].values())), 4)


if __name__ == "__main__":
    import unittest
    unittest.main()
