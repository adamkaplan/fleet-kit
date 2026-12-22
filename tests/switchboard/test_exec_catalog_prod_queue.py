"""Verify default agents/role-catalog.json roles against the non-landing queue grant_ceiling."""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

TESTS_SWITCHBOARD_DIR = Path(__file__).resolve().parent
REPO_ROOT = TESTS_SWITCHBOARD_DIR.parents[1]
for p in (TESTS_SWITCHBOARD_DIR, REPO_ROOT, REPO_ROOT / "bin"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from support.core import Base

from fleetkit.exec_client import admit_workspec, prepare_direct_launch
from fleetkit.exec_client.codec import validate_workspec


def _kernel_bin() -> str:
    installed = Path.home() / ".local" / "share" / "fleet-switchboard" / "bin" / "fleet-generic-exec-kernel"
    scratch = Path("/private/var/folders/5t/l33kb7497x915hxyzs6x_3700000gq/T/opencode/exec-kernel-arm64/build/generic-exec-kernel/.lake/build/bin/fleet-generic-exec-kernel")
    repo_bin = REPO_ROOT / "fsm" / "generic-exec-kernel" / ".lake" / "build" / "bin" / "fleet-generic-exec-kernel"
    for cand in (os.environ.get("FLEET_EXEC_KERNEL_BIN"), str(installed), str(scratch), str(repo_bin)):
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return ""


NON_LANDING_QUEUE_CEILING = {
    "effect_class": "workspace_write",
    "repo_access": "write",
    "landing_policy": "none",
    "preview_access": "none",
    "egress_profile": "standard",
    "github_api_access": "none",
    "delegation": {"allowed": True, "remaining_depth": 1, "remaining_children": 8},
    "min_proof_requirement": "turn_evidence",
    "deadline_epoch_s": 1893456000,
    "remaining_timeout_seconds": 1800,
    "remaining_seats": 8,
    "max_inflight": 4,
    "current_inflight": 0,
    "max_brief_bytes": 65536,
}


class TestExecCatalogProdQueueParity(Base):
    def test_non_landing_roles_admitted_without_custom_catalog_file(self):
        kbin = _kernel_bin()
        if not kbin:
            self.skipTest("compiled fleet-generic-exec-kernel binary not present")
        now = int(time.time())
        auth_origin = {
            "origin": "direct",
            "owner": "owner-prod",
            "caller_id": "caller-prod-queue",
            "supervisor_id": "sup-laptop-main",
            "supervisor_generation": 1,
            "allowed_supervisors": ["sup-laptop-main"],
            "allowed_repos": ["acme-org/widget-service"],
            "allowed_landing_destinations": [],
            "grant_ceiling": NON_LANDING_QUEUE_CEILING,
            "now_epoch_s": now,
        }
        for role_name in ("draft-caretaker", "draft-coder", "policy-auditor"):
            spec, _ = prepare_direct_launch(
                role_name=role_name,
                operation_id=f"op_cat_{role_name}",
                idempotency_key=f"k-cat-{role_name}",
                repo="acme-org/widget-service",
                ref="main",
                brief_text="Bounded non-landing verification task.",
                deadline_epoch_s=now + 1800,
                branch="feat/draft-check" if role_name == "draft-coder" else "",
                supervisor_delivery_target="sup-laptop-main",
            )
            validate_workspec(spec)
            dec = admit_workspec(spec, auth_origin, binary=kbin)
            self.assertEqual(dec.get("decision"), "admit", (role_name, dec))

        # Landing/wider roles stay intact in the catalog and are refused by the non-landing ceiling
        for wider_role in ("coder", "tester", "caretaker"):
            spec, _ = prepare_direct_launch(
                role_name=wider_role,
                operation_id=f"op_wide_{wider_role}",
                idempotency_key=f"k-wide-{wider_role}",
                repo="acme-org/widget-service",
                ref="main",
                brief_text="Wider role check.",
                deadline_epoch_s=now + 1800,
                branch="feat/wide-check" if wider_role == "coder" else "",
                landing_destination="refs/heads/main" if wider_role == "coder" else "",
                supervisor_delivery_target="sup-laptop-main",
            )
            dec = admit_workspec(spec, auth_origin, binary=kbin)
            self.assertEqual(dec.get("decision"), "reject", (wider_role, dec))
