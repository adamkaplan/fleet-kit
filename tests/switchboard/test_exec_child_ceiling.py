"""Tests for additive `authority.delegation.child_ceiling` in WorkSpec v1 and FleetKit role catalog (#2589).

Verifies:
  1. Role catalog `delegatable_roles` validation (fail-closed on unknown role, duplicate, self, or delegation.allowed=false).
  2. Tightest `child_ceiling` computed from `delegatable_roles` (no larger than listed roles need; zero role names on the wire;
     omitted when `delegatable_roles` is absent or empty so today's rule applies).
  3. Strict `codec.validate_workspec` / `validate_child_ceiling` accepting valid `child_ceiling` and rejecting odd/unknown fields,
     invalid enums, bad `landing_destinations`, and `child_ceiling` when `delegation.allowed=false`.
  4. Compiled Lean 4.36.0 `exec.admit`: read-only caretaker with `child_ceiling` admitted; holder's own runtime authority stays
     read-only; delegated `coder` child admitted against parent's `child_ceiling`; widening any field or delegating without
     `delegation.allowed=true` refused fail-closed; shared `tests/fixtures/child_ceiling_vectors.json` hash parity.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import sys
from pathlib import Path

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
        "delegation": {"allowed": True, "remaining_depth": 2, "remaining_children": 20},
        "min_proof_requirement": "turn_evidence",
        "deadline_epoch_s": 1797900000,
        "remaining_timeout_seconds": 3600,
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
        "now_epoch_s": 1797870000,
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
            "now_epoch_s": 1797870000,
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

        # A mandate outage blocks the real delegated adapter at admission. A restored grant
        # releases the held wake, and duplicate replay carries the same idempotency key so the
        # admitted domain is one start rather than two. Withdrawal remains held and named.
        starts = set()
        def _child(key, action):
            ctx = copy.deepcopy(parent_ctx)
            ctx["mandate_action"] = action
            spec, envelope = ec.prepare_delegated_launch(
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
            self.assertEqual(envelope["launches"], [spec])
            starts.add((ctx["parent_work_id"], key))
        _child("idem_before_outage", {"allow_new_children": True, "new_children_hold_reason": ""})
        unreadable = {"allow_new_children": False, "new_children_hold_reason": "mandate_unreadable"}
        for _ in range(2):
            with self.assertRaises(ec.CodecError) as held:
                _child("idem_queued_during_outage", unreadable)
            self.assertEqual(held.exception.code, "mandate_unreadable")
        self.assertEqual(len(starts), 1)
        restored = {"allow_new_children": True, "new_children_hold_reason": ""}
        _child("idem_queued_during_outage", restored)
        _child("idem_queued_during_outage", restored)
        self.assertEqual(len(starts), 2)
        for reason in ("mandate_withdrawn", "mandate_expired"):
            with self.assertRaises(ec.CodecError) as revoked:
                _child("idem_held_" + reason, {"allow_new_children": False, "new_children_hold_reason": reason})
            self.assertEqual(revoked.exception.code, reason)
        self.assertEqual(len(starts), 2)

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
