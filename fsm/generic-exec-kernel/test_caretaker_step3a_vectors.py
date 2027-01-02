#!/usr/bin/env python3
"""Closed constructor/error/shape guard for Caretaker step 3a."""
import copy
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VECTORS = ROOT / "caretaker-step3a-vectors.json"
LEAN = ROOT / "CaretakerGovernanceTests.lean"
MODEL = ROOT / "CaretakerGovernance.lean"
BIN = ROOT / ".lake/build/bin/fleet-generic-exec-kernel"

def model_errors(name: str, source: str) -> set[str]:
    """Read the closed policy body, not a hand-counted expected vector total."""
    start = source.index(f"def {name}")
    following = source.find("\n/-", start + 1)
    next_def = source.find("\ndef ", start + 5)
    stops = [n for n in (following, next_def) if n >= 0]
    body = source[start:min(stops) if stops else len(source)]
    return set(re.findall(r'"((?:registry|caretaker|permission|request|initiative|approved|malformed|replacement|stale|successor|health|isolation|future|registration|lease|running|plan)[a-zA-Z0-9_]*)"', body))

def assert_parser_refuses(base: dict, method: str, fields: list[str]) -> None:
    probes = []
    for field in fields:
        missing = copy.deepcopy(base)
        missing.pop(field)
        probes.append((field, "missing", missing))
        wrong = copy.deepcopy(base)
        wrong[field] = {"wrong": "type"}
        probes.append((field, "type", wrong))
        extra = copy.deepcopy(base)
        extra["unknown_probe"] = True
        probes.append((field, "trailing", extra))
    for field, kind, params in probes:
        req = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        run = subprocess.run([str(BIN)], input=json.dumps(req) + "\n", text=True,
                             capture_output=True, check=True)
        response = json.loads(run.stdout)
        assert "error" in response, f"{method} accepted {kind} probe for {field}"
        assert response["error"]["code"] == -32602


def assert_nested_refuses(base: dict, method: str, path: list[str], fields: list[str]) -> None:
    probes = []
    for field in fields:
        for kind in ("missing", "type", "trailing"):
            params = copy.deepcopy(base)
            target = params
            for key in path:
                target = target[key]
            if kind == "missing":
                target.pop(field)
            elif kind == "type":
                target[field] = {"wrong": "type"}
            else:
                target["unknown_probe"] = True
            probes.append((field, kind, params))
    for field, kind, params in probes:
        req = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        run = subprocess.run([str(BIN)], input=json.dumps(req) + "\n", text=True,
                             capture_output=True, check=True)
        response = json.loads(run.stdout)
        assert "error" in response, f"{method} accepted nested {kind} probe for {field}"


def main() -> int:
    doc = json.loads(VECTORS.read_text())
    assert set(doc) == {"schema", "vectors"}, "vector document has open keys"
    rows = doc["vectors"]
    ids = []
    for row in rows:
        assert set(row) == {"id", "method", "params", "expected"}, row.get("id")
        assert isinstance(row["id"], str) and row["id"], "closed nonempty id required"
        ids.append(row["id"])
    assert len(ids) == len(set(ids)), "duplicate vector id"

    test_source = LEAN.read_text()
    model_source = MODEL.read_text()
    for vector_id in re.findall(r'\| \.[A-Za-z0-9_]+ => "([^"]+)"', test_source):
        assert vector_id in ids, f"Lean constructor anchor missing vector: {vector_id}"

    # Every emitted policy error class is represented by an expected row.  Deriving
    # this from syntax makes a new branch fail the guard without a magic row count.
    errors = set()
    for name in ("decideCaretakerLaunch", "decideCaretakerReplacement",
                 "decideGenerationFence", "decideEnvironmentIsolation",
                 "decideScopedCaretakerHealth", "decideInitiativeProgress",
                 "decideVisibleDuty", "decideChangedPlanWhileRunning"):
        errors |= model_errors(name, model_source)
    vector_errors = {r["expected"].get("error_code", "") for r in rows if "expected" in r}
    missing_errors = errors - vector_errors
    assert not missing_errors, f"model error classes missing vectors: {sorted(missing_errors)}"

    launch = next(r for r in rows if r["id"] == "launch_repo_valid")["params"]
    assert_parser_refuses(launch, "exec.caretaker_launch_step",
        ["role", "identity", "grant_identity", "key", "initiative_id", "item_key",
         "plan_digest", "operation_id", "graph_revision", "approved_areas", "charter",
         "facts_readable", "registry", "expected_permission_id", "expected_grant_version",
         "saved_permission", "saved_lease", "service", "caretaker_registration_id",
         "request_key", "now_epoch_s"])
    permission_fields = ["readable", "present", "permission_id", "state", "initiative_id",
        "item_key", "plan_digest", "operation_id", "graph_revision", "grant_version", "identity",
        "expires_epoch_s", "approved_areas", "max_replacements", "allowed_endpoints", "allowed_repos",
        "allowed_landing_destinations", "allowed_queues", "allowed_blobs", "allowed_supervisors",
        "allowed_charters", "allowed_epics", "allowed_child_landings"]
    lease_fields = ["readable", "present", "identity", "holder_id", "holder_generation",
        "expires_epoch_s", "service_registration_id"]
    service_fields = ["identity", "service_id", "holder_id", "holder_generation", "endpoint", "repository",
        "landing_destination", "queue_name", "blob_namespace", "supervisor_id", "charter_id",
        "epic_id", "child_landing", "registration_id"]
    assert_nested_refuses(launch, "exec.caretaker_launch_step", ["saved_permission"], permission_fields)
    assert_nested_refuses(launch, "exec.caretaker_launch_step", ["saved_lease"], lease_fields)
    assert_nested_refuses(launch, "exec.caretaker_launch_step", ["service"], service_fields)
    empty_epic = copy.deepcopy(launch)
    empty_epic["service"]["epic_id"] = ""
    request = {"jsonrpc": "2.0", "id": 1,
               "method": "exec.caretaker_launch_step", "params": empty_epic}
    run = subprocess.run([str(BIN)], input=json.dumps(request) + "\n", text=True,
                         capture_output=True, check=True)
    response = json.loads(run.stdout)
    assert response.get("result", {}).get("decision") == "launched", \
        "required epic_id field rejected an otherwise valid empty epic"
    assert_nested_refuses(launch, "exec.caretaker_launch_step", ["saved_permission", "identity"],
                          ["tenant", "environment", "repo"])
    assert_nested_refuses(launch, "exec.caretaker_launch_step", ["saved_lease", "identity"],
                          ["tenant", "environment", "repo"])
    replay_launch = next(r for r in rows if r["id"] == "launch_replay_live")["params"]
    assert_nested_refuses(replay_launch, "exec.caretaker_launch_step", ["registry", 0],
        list(replay_launch["registry"][0]))
    replacement = next(r for r in rows if r["id"] == "replacement_dead_spawns_next_generation")["params"]
    replacement_fields = list(replacement)
    assert_parser_refuses(replacement, "exec.caretaker_replacement_step", replacement_fields)
    assert_nested_refuses(replacement, "exec.caretaker_replacement_step", ["saved_permission"], permission_fields)
    assert_nested_refuses(replacement, "exec.caretaker_replacement_step", ["saved_lease"], lease_fields)
    assert_nested_refuses(replacement, "exec.caretaker_replacement_step", ["service"], service_fields)
    replay_replacement = next(r for r in rows if r["id"] == "replacement_successor_idempotent")["params"]
    assert_nested_refuses(replay_replacement, "exec.caretaker_replacement_step", ["successor"],
        list(replay_replacement["successor"]))
    isolation = next(r for r in rows if r["id"] == "isolation_exact_allowed")["params"]
    assert_parser_refuses(isolation, "exec.caretaker_environment_isolation", list(isolation))
    progress = next(r for r in rows if r["id"] == "initiative_progress_satisfied_advance")["params"]
    assert_parser_refuses(progress, "exec.initiative_progress_step", list(progress))
    saved_progress = next(r for r in rows if r["id"] == "initiative_progress_saved_advance_replay")["params"]
    assert_nested_refuses(saved_progress, "exec.initiative_progress_step", ["saved_progress"],
        list(saved_progress["saved_progress"]))
    health = next(r for r in rows if r["id"] == "health_scoped_exact")["params"]
    assert_nested_refuses(health, "exec.caretaker_scoped_health_step", ["health"],
        ["retired_on_order", "read_ok", "read_failed_since", "state", "error_code", "now",
         "grant_deadline", "backoff_since", "read_grace_seconds", "backoff_grace_seconds"])
    print(f"caretaker step3a vector guard: {len(rows)} closed rows, all derived families and parser probes present")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
