#!/usr/bin/env python3
"""Closed parser/coverage guard for the checked-in step 3a kernel vectors."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VECTORS = ROOT / "caretaker-step3a-vectors.json"
LEAN = ROOT / "CaretakerGovernanceTests.lean"


def main() -> int:
    doc = json.loads(VECTORS.read_text())
    assert set(doc) == {"schema", "vectors"}, "vector document has open keys"
    rows = doc["vectors"]
    ids = []
    for row in rows:
        assert set(row) == {"id", "method", "params", "expected"}, row.get("id", "missing id")
        assert isinstance(row["id"], str) and row["id"], "closed nonempty id required"
        ids.append(row["id"])
    assert len(ids) == len(set(ids)), "duplicate vector id"

    # The exhaustive Lean anchor table is a compile-time constructor guard.  This
    # parser guard keeps every named anchor executable in the checked-in JSON.
    source = LEAN.read_text()
    for vector_id in re.findall(r'\| \.[A-Za-z0-9_]+ => "([^"]+)"', source):
        assert vector_id in ids, f"Lean constructor anchor missing vector: {vector_id}"

    required = {
        "launch_repo_valid", "launch_duplicate_repo_live_refused",
        "launch_lane_valid_disjoint_p0", "launch_lane_missing_charter_refused",
        "launch_lane_overlapping_area_refused", "launch_lane_wrong_epic_refused",
        "replacement_dead_spawns_next_generation", "replacement_time_over_spawns_next_generation",
        "replacement_successor_exists_idempotent", "replacement_cap_reached_refused",
        "generation_stale_action_refused", "generation_old_ack_after_successor_refused",
        "environment_exact_staging_launch_allowed", "environment_cross_environment_request_refused",
    }
    missing = required.difference(ids)
    assert not missing, f"required vectors missing: {sorted(missing)}"
    assert sum(row["method"] == "exec.caretaker_health_step" for row in rows) >= 15
    print(f"caretaker step3a vector guard: {len(rows)} closed rows, all anchors present")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
