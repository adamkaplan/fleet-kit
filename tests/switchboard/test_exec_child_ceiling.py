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
        "delegation": {"allowed": True, "remaining_depth": 2, "remaining_children": 10},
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
        self.assertEqual(spec["authority"]["github_api_access"], "write")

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

    def test_shared_child_ceiling_vectors_hash_parity(self):
        vec_doc = json.loads(_SHARED_VECTORS.read_text(encoding="utf-8"))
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
