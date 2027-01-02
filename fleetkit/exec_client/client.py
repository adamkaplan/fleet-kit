"""Thin FleetKit generic execution client shell.

Translates FleetKit roles to canonical `workspec.v1` capability requests,
delegates all admission/narrowing, lost-reply, completion-proof, and
supervisor-ack decisions to the compiled Lean `fleet-generic-exec-kernel`,
and persists durable local submission & result-receipt state across restarts.
"""
from __future__ import annotations

import base64
import contextlib
import errno
import fcntl
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import threading
import time
import uuid
from pathlib import Path

from fleetkit.core.safe_io import SafeIOError, read_bytes

from fleetkit.exec_client.catalog import compute_child_ceiling, load_role_catalog, resolve_role
from fleetkit.exec_client.codec import (
    CodecError,
    GITHUB_API_ACCESS_VALUES,
    WORKSPEC_SCHEMA,
    canonical_spec_sha256,
    compute_brief_digest,
    compute_result_id,
    compute_work_id,
    parse_strict_json,
    validate_workspec,
)
from fleetkit.exec_client.kernel import (
    decide_admission_step,
    decide_admit,
    decide_completion,
    decide_delivery_ack,
)


_PROCESS_LOCKS_GUARD = threading.Lock()
_PROCESS_LOCKS: dict[str, threading.Lock] = {}


@contextlib.contextmanager
def _file_lock(path: Path):
    """Acquire an exclusive thread + cross-process lock on a sibling `.lock` file."""
    lock_path = path.parent / f"{path.name}.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    key = str(lock_path.resolve())
    with _PROCESS_LOCKS_GUARD:
        tlock = _PROCESS_LOCKS.get(key)
        if tlock is None:
            tlock = threading.Lock()
            _PROCESS_LOCKS[key] = tlock
    with tlock:
        fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            os.chmod(lock_path, 0o600)
        except OSError:
            pass
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _atomic_write_json(path: Path, data: dict, *, max_bytes: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if max_bytes is None:
        encoded = None
    else:
        encoded = json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8")
        if len(encoded) > max_bytes:
            raise CodecError("store_capacity_exceeded", "submission store capacity exceeded")
    fd, tmp = tempfile.mkstemp(prefix=".exec-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb" if encoded is not None else "w", **({} if encoded is not None else {"encoding": "utf-8"})) as handle:
            if encoded is not None:
                handle.write(encoded)
            else:
                json.dump(data, handle, sort_keys=True, indent=2, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def translate_role_to_workspec(
    *,
    role_name: str,
    operation_id: str,
    idempotency_key: str,
    repo: str,
    ref: str,
    brief_text: str,
    deadline_epoch_s: int,
    branch: str = "",
    landing_destination: str = "",
    timeout_seconds: int | None = None,
    max_seats: int | None = None,
    max_brief_bytes: int | None = None,
    supervisor_delivery_target: str | None = None,
    correlation_id: str | None = None,
    child_landing_destinations: list[str] | tuple[str, ...] | None = None,
    child_delegatable_roles: list[str] | tuple[str, ...] | None = None,
    max_children: int | str | None = None,
    catalog: dict[str, dict] | None = None,
    catalog_path: str | Path | None = None,
) -> dict:
    """Translate a FleetKit-defined role into a canonical `workspec.v1` object.

    Used identically by direct launches and caretaker-delegated child launches.
    Never emits role names from `delegatable_roles` onto the wire: computes the
    tightest `authority.delegation.child_ceiling` capability object instead.
    """
    loaded_catalog = load_role_catalog(catalog_path) if catalog is None else catalog
    role = resolve_role(role_name, catalog=loaded_catalog)
    brief_sha, brief_bytes = compute_brief_digest(brief_text)
    defaults = role["default_limits"]
    deleg_in = role["authority"]["delegation"]
    cat_max_children = int(deleg_in["max_children"])
    eff_max_children = cat_max_children
    if max_children is not None:
        if isinstance(max_children, bool):
            raise CodecError("invalid_max_children", "max_children must be a positive integer")
        if isinstance(max_children, int):
            req_mc = max_children
        elif isinstance(max_children, str):
            raw_mc = max_children.strip()
            if not raw_mc or (raw_mc.startswith("-") and not raw_mc[1:].isdigit()) or (not raw_mc.startswith("-") and not raw_mc.isdigit()):
                raise CodecError("invalid_max_children", f"max_children must be an integer, got {max_children!r}")
            req_mc = int(raw_mc)
        else:
            raise CodecError("invalid_max_children", f"max_children must be an integer, got {type(max_children).__name__}")
        if not bool(deleg_in["allowed"]):
            raise CodecError("invalid_max_children", f"max_children is not allowed for non-delegating role {role_name!r}")
        if req_mc <= 0:
            raise CodecError("invalid_max_children", f"max_children must be >= 1, got {req_mc}")
        if req_mc > cat_max_children:
            raise CodecError(
                "invalid_max_children",
                f"max_children ({req_mc}) may only lower the role catalog value ({cat_max_children})",
            )
        eff_max_children = req_mc
    deleg_out: dict = {
        "allowed": bool(deleg_in["allowed"]),
        "max_depth": int(deleg_in["max_depth"]),
        "max_children": eff_max_children,
    }
    cc = compute_child_ceiling(
        role_name,
        loaded_catalog,
        landing_destinations=child_landing_destinations,
        delegatable_roles_override=child_delegatable_roles,
    )
    if cc is not None:
        deleg_out["child_ceiling"] = cc
    role_landing_policy = role["authority"]["landing_policy"]
    if role_landing_policy == "main_gated" and landing_destination and landing_destination != "refs/heads/main":
        role_landing_policy = "branch_gated"

    spec: dict = {
        "schema": WORKSPEC_SCHEMA,
        "operation_id": operation_id,
        "idempotency_key": idempotency_key,
        "client_label": role["client_label"],
        "target": {
            "repo": repo,
            "ref": ref,
            "branch": branch,
            "landing_destination": landing_destination,
        },
        "brief": {
            "text": brief_text,
            "sha256": brief_sha,
            "bytes": brief_bytes,
        },
        "authority": {
            "effect_class": role["authority"]["effect_class"],
            "repo_access": role["authority"]["repo_access"],
            "landing_policy": role_landing_policy,
            "preview_access": role["authority"]["preview_access"],
            "egress_profile": role["authority"]["egress_profile"],
            "delegation": deleg_out,
        },
        "limits": {
            "deadline_epoch_s": int(deadline_epoch_s),
            "timeout_seconds": int(defaults["timeout_seconds"] if timeout_seconds is None else timeout_seconds),
            "max_seats": int(defaults["max_seats"] if max_seats is None else max_seats),
            "max_brief_bytes": int(defaults["max_brief_bytes"] if max_brief_bytes is None else max_brief_bytes),
        },
        "proof_requirement": role["proof_requirement"],
    }
    if "github_api_access" in role["authority"]:
        spec["authority"]["github_api_access"] = role["authority"]["github_api_access"]
    if supervisor_delivery_target:
        hint: dict = {"delivery_target": supervisor_delivery_target}
        if correlation_id:
            hint["correlation_id"] = correlation_id
        spec["supervisor_hint"] = hint
    validate_workspec(spec)
    return spec


def _require_str(obj: dict, key: str) -> str:
    val = obj.get(key)
    if not isinstance(val, str):
        raise CodecError("unauthorized_origin", f"missing or invalid authenticated origin field: {key}")
    return val


def _require_nat(obj: dict, key: str) -> int:
    val = obj.get(key)
    if isinstance(val, bool) or not isinstance(val, int) or val < 0:
        raise CodecError("unauthorized_origin", f"missing or invalid authenticated origin integer: {key}")
    return val


def _parse_optional_github_api_access(obj: dict, label: str) -> str:
    """Only a missing `github_api_access` means `"none"`; any present non-enum value is refused."""
    if "github_api_access" not in obj:
        return "none"
    val = obj["github_api_access"]
    if not isinstance(val, str) or val not in GITHUB_API_ACCESS_VALUES:
        raise CodecError("authority_widening", f"invalid {label}.github_api_access value")
    return val


def _admit_params_from_spec(spec: dict, auth_origin: dict, has_unknown: bool = False) -> dict:
    """Build Lean `exec.admit` params. `auth_origin` MUST come from authenticated server/parent state, never client payload."""
    if not isinstance(auth_origin, dict):
        raise CodecError("unauthorized_origin", "authenticated origin context is required")
    ceiling = auth_origin.get("grant_ceiling")
    if not isinstance(ceiling, dict):
        raise CodecError("unauthorized_origin", "authenticated grant_ceiling is required")
    c_deleg = ceiling.get("delegation")
    if not isinstance(c_deleg, dict) or not isinstance(c_deleg.get("allowed"), bool):
        raise CodecError("unauthorized_origin", "authenticated grant_ceiling.delegation is required")
    origin_val = _require_str(auth_origin, "origin")
    parent_state = _require_str(auth_origin, "parent_state") if origin_val == "delegated" else str(auth_origin.get("parent_state") or "running")
    target = spec["target"]
    brief = spec["brief"]
    auth = spec["authority"]
    deleg = auth["delegation"]
    limits = spec["limits"]
    hint = spec.get("supervisor_hint") or {}
    sha, bcount = compute_brief_digest(brief["text"])
    digest_ok = (brief["sha256"] == sha and brief["bytes"] == bcount)
    return {
        "schema": spec["schema"],
        "has_unknown_or_origin_field": bool(has_unknown),
        "operation_id": spec["operation_id"],
        "idempotency_key": spec["idempotency_key"],
        "client_label": str(spec.get("client_label") or ""),
        "repo": target["repo"],
        "ref": target["ref"],
        "branch": str(target.get("branch") or ""),
        "landing_destination": str(target.get("landing_destination") or ""),
        "brief_sha256": brief["sha256"],
        "brief_bytes": int(brief["bytes"]),
        "brief_digest_matches": digest_ok,
        "effect_class": auth["effect_class"],
        "repo_access": auth["repo_access"],
        "landing_policy": auth["landing_policy"],
        "preview_access": auth["preview_access"],
        "egress_profile": auth["egress_profile"],
        "github_api_access": _parse_optional_github_api_access(auth, "authority"),
        "delegation_allowed": bool(deleg["allowed"]),
        "delegation_max_depth": int(deleg["max_depth"]),
        "delegation_max_children": int(deleg["max_children"]),
        "has_child_ceiling": "child_ceiling" in deleg,
        **({"child_ceiling": dict(deleg["child_ceiling"])} if "child_ceiling" in deleg else {}),
        "deadline_epoch_s": int(limits["deadline_epoch_s"]),
        "timeout_seconds": int(limits["timeout_seconds"]),
        "max_seats": int(limits["max_seats"]),
        "max_brief_bytes": int(limits["max_brief_bytes"]),
        "proof_requirement": spec["proof_requirement"],
        "supervisor_hint_target": str(hint.get("delivery_target") or ""),
        "origin": origin_val,
        "caller_id": str(auth_origin.get("caller_id") or ""),
        "owner": _require_str(auth_origin, "owner"),
        "parent_work_id": str(auth_origin.get("parent_work_id") or ""),
        "parent_state": parent_state,
        "allowed_supervisors": list(auth_origin.get("allowed_supervisors") or []),
        "allowed_repos": list(auth_origin.get("allowed_repos") or []),
        "allowed_landing_destinations": list(auth_origin.get("allowed_landing_destinations") or []),
        "ceiling": {
            "effect_class": _require_str(ceiling, "effect_class"),
            "repo_access": _require_str(ceiling, "repo_access"),
            "landing_policy": _require_str(ceiling, "landing_policy"),
            "preview_access": _require_str(ceiling, "preview_access"),
            "egress_profile": _require_str(ceiling, "egress_profile"),
            "github_api_access": _parse_optional_github_api_access(ceiling, "grant_ceiling"),
            "delegation_allowed": bool(c_deleg["allowed"]),
            "remaining_depth": _require_nat(c_deleg, "remaining_depth"),
            "remaining_children": _require_nat(c_deleg, "remaining_children"),
            "min_proof_requirement": _require_str(ceiling, "min_proof_requirement"),
            "deadline_epoch_s": _require_nat(ceiling, "deadline_epoch_s"),
            "remaining_timeout_seconds": _require_nat(ceiling, "remaining_timeout_seconds"),
            "remaining_seats": _require_nat(ceiling, "remaining_seats"),
            "max_inflight": _require_nat(ceiling, "max_inflight"),
            "current_inflight": _require_nat(ceiling, "current_inflight"),
            "max_brief_bytes": _require_nat(ceiling, "max_brief_bytes"),
        },
        "now_epoch_s": _require_nat(auth_origin, "now_epoch_s"),
    }


def effective_parent_child_ceiling(parent_grant: dict) -> dict:
    """THE one shared function for the ceiling in force for a parent's delegated children.

    When `parent_grant.delegation.child_ceiling` is present, children are bounded by it for
    the 7 capability fields; when missing, today's rule applies (parent's own rights).
    """
    if not isinstance(parent_grant, dict):
        raise CodecError("unauthorized_origin", "parent_grant must be a dict")
    deleg = parent_grant.get("delegation") or {}
    cc = deleg.get("child_ceiling") if isinstance(deleg, dict) else None
    if isinstance(cc, dict):
        return {
            "effect_class": cc["effect_class"],
            "repo_access": cc["repo_access"],
            "landing_policy": cc["landing_policy"],
            "allowed_landing_destinations": list(cc.get("allowed_landing_destinations") or []),
            "preview_access": cc["preview_access"],
            "egress_profile": cc["egress_profile"],
            "github_api_access": _parse_optional_github_api_access(cc, "child_ceiling"),
        }
    return {
        "effect_class": parent_grant["effect_class"],
        "repo_access": parent_grant["repo_access"],
        "landing_policy": parent_grant["landing_policy"],
        "allowed_landing_destinations": list(parent_grant.get("allowed_landing_destinations") or []),
        "preview_access": parent_grant["preview_access"],
        "egress_profile": parent_grant["egress_profile"],
        "github_api_access": _parse_optional_github_api_access(parent_grant, "parent_grant"),
    }


def check_delegated_child_against_parent(
    child_spec: dict,
    parent_context: dict,
    *,
    binary: str | None = None,
    expected_sha256: str | None = None,
) -> dict:
    """Pre-send check of a delegated child `workspec.v1` against the parent's effective ceiling via compiled Lean `exec.admit`.

    The platform still makes the authoritative decision; this gives an early, clear refusal when the
    parent's ceiling is known locally. Raises `CodecError` on rejection.
    """
    if not isinstance(parent_context, dict):
        raise CodecError("unauthorized_origin", "parent_context must be a dict")
    parent_grant = parent_context.get("effective_grant") if isinstance(parent_context.get("effective_grant"), dict) else parent_context
    eff = effective_parent_child_ceiling(parent_grant)
    p_deleg = parent_grant.get("delegation") or {}
    now_s = int(parent_context["now_epoch_s"]) if parent_context.get("now_epoch_s") is not None else 0
    p_deadline = int(parent_grant["deadline_epoch_s"]) if parent_grant.get("deadline_epoch_s") is not None else int(child_spec["limits"]["deadline_epoch_s"])
    rem_timeout = (
        int(parent_context["remaining_timeout_seconds"])
        if parent_context.get("remaining_timeout_seconds") is not None
        else max(0, p_deadline - now_s)
    )
    allowed_repos = (
        list(parent_context["allowed_repos"])
        if parent_context.get("allowed_repos") is not None
        else ([parent_grant["repo"]] if parent_grant.get("repo") else [child_spec["target"]["repo"]])
    )
    rem_seats = (
        int(parent_context["remaining_seats"])
        if parent_context.get("remaining_seats") is not None
        else (
            int(parent_grant["max_seats"])
            if parent_grant.get("max_seats") is not None
            else int(child_spec["limits"]["max_seats"])
        )
    )
    max_inflight = int(parent_context["max_inflight"]) if parent_context.get("max_inflight") is not None else 100
    cur_inflight = int(parent_context["current_inflight"]) if parent_context.get("current_inflight") is not None else 0
    max_brief_bytes = (
        int(parent_grant["max_brief_bytes"])
        if parent_grant.get("max_brief_bytes") is not None
        else int(child_spec["limits"]["max_brief_bytes"])
    )
    auth_origin = {
        "origin": "delegated",
        "caller_id": str(parent_context.get("caller_id") or ""),
        "owner": str(parent_context.get("owner") or "local-parent"),
        "parent_work_id": str(parent_context.get("parent_work_id") or parent_context.get("work_id") or "wrk_parent"),
        "parent_state": str(parent_context.get("parent_state") or "running"),
        "allowed_supervisors": list(parent_context["allowed_supervisors"]) if parent_context.get("allowed_supervisors") is not None else [],
        "allowed_repos": allowed_repos,
        "allowed_landing_destinations": list(eff["allowed_landing_destinations"]),
        "grant_ceiling": {
            "effect_class": eff["effect_class"],
            "repo_access": eff["repo_access"],
            "landing_policy": eff["landing_policy"],
            "preview_access": eff["preview_access"],
            "egress_profile": eff["egress_profile"],
            "github_api_access": eff["github_api_access"],
            "delegation": {
                "allowed": bool(p_deleg.get("allowed", False)),
                "remaining_depth": int(p_deleg.get("remaining_depth", p_deleg.get("max_depth", 0))),
                "remaining_children": int(p_deleg.get("remaining_children", p_deleg.get("max_children", 0))),
            },
            "min_proof_requirement": str(parent_grant.get("min_proof_requirement") or "turn_evidence"),
            "deadline_epoch_s": p_deadline,
            "remaining_timeout_seconds": rem_timeout,
            "remaining_seats": rem_seats,
            "max_inflight": max_inflight,
            "current_inflight": cur_inflight,
            "max_brief_bytes": max_brief_bytes,
        },
        "now_epoch_s": now_s,
    }
    res = admit_workspec(child_spec, auth_origin, binary=binary, expected_sha256=expected_sha256)
    if res["decision"] != "admit":
        code = res.get("error_code") or "authority_widening"
        raise CodecError(code, f"delegated child refused against parent ceiling ({code})")
    return res


def admit_workspec(spec: dict, auth_origin: dict, binary: str | None = None, expected_sha256: str | None = None) -> dict:
    """Validate `WorkSpec v1` and delegate admission/narrowing to the compiled Lean kernel."""
    try:
        meta = validate_workspec(spec)
        params = _admit_params_from_spec(spec, auth_origin, has_unknown=meta["has_unknown_or_origin_field"])
    except CodecError as err:
        return {"decision": "reject", "error_code": err.code, "work_id": "", "domain_key": "", "spec_sha256": ""}
    dec = decide_admit(params, binary=binary, expected_sha256=expected_sha256)
    if dec["decision"] == "admit":
        wid = compute_work_id(dec["domain_key"])
        return {
            "decision": "admit",
            "error_code": "",
            "work_id": wid,
            "domain_key": dec["domain_key"],
            "spec_sha256": meta["spec_sha256"],
        }
    return {
        "decision": "reject",
        "error_code": dec["error_code"],
        "work_id": "",
        "domain_key": "",
        "spec_sha256": meta["spec_sha256"],
    }


def evaluate_work_completion(
    *,
    proof_requirement: str,
    require_task_output: bool,
    turn_evidence: dict,
    expected_work_id: str,
    expected_session_id: str,
    expected_turn_num: int,
    expected_cmd_id: str,
    expected_prompt_sha256: str,
    expected_turn_nonce: str,
    verdict_verified: bool = False,
    landed_verified: bool = False,
    landing_dest_exact: bool = False,
    resolved_rev: str = "",
    work_cancelling_or_cancelled: bool = False,
    binary: str | None = None,
    expected_sha256: str | None = None,
) -> dict:
    """Verify turn-evidence binding and delegate completion policy to the compiled Lean kernel."""
    te = turn_evidence if isinstance(turn_evidence, dict) else {}
    binding_valid = (
        te.get("schema") == "turn_evidence.v1"
        and te.get("work_id") == expected_work_id
        and te.get("session_id") == expected_session_id
        and te.get("turn_num") == expected_turn_num
        and te.get("cmd_id") == expected_cmd_id
        and te.get("prompt_sha256") == expected_prompt_sha256
        and te.get("turn_nonce") == expected_turn_nonce
    )
    ev_sha = str(te.get("evidence_sha256") or "")
    ev_sha_valid = len(ev_sha) == 64 and all(c in "0123456789abcdef" for c in ev_sha)
    artifacts = te.get("fresh_artifacts") if isinstance(te.get("fresh_artifacts"), list) else []
    params = {
        "proof_requirement": str(proof_requirement),
        "require_task_output": bool(require_task_output),
        "classification": str(te.get("classification") or "unknown_outcome"),
        "exit_code": int(te.get("exit_code") if isinstance(te.get("exit_code"), int) else 1),
        "binding_valid": bool(binding_valid),
        "evidence_sha256_valid": bool(ev_sha_valid),
        "fresh_artifact_count": len(artifacts),
        "noop_reason_non_empty": bool(str(te.get("noop_reason") or "").strip()),
        "verdict_verified": bool(verdict_verified),
        "landed_verified": bool(landed_verified),
        "landing_dest_exact": bool(landing_dest_exact),
        "resolved_rev_non_empty": bool(str(resolved_rev or "").strip()),
        "work_cancelling_or_cancelled": bool(work_cancelling_or_cancelled),
    }
    return decide_completion(params, binary=binary, expected_sha256=expected_sha256)


class ReceiptStore:
    """Durable restart-persistent result receipt outbox & generation-fenced supervisor ack store."""

    def __init__(self, path: str | Path, binary: str | None = None, expected_sha256: str | None = None):
        self.path = Path(path)
        self.binary = binary
        self.expected_sha256 = expected_sha256

    def _load(self) -> dict:
        if not self.path.exists():
            return {"receipts": [], "cursors": {}, "acked_records": {}}
        raw = self.path.read_text(encoding="utf-8")
        doc = parse_strict_json(raw)
        if not isinstance(doc, dict) or not isinstance(doc.get("receipts"), list):
            raise CodecError("unknown_field", "corrupt receipt store")
        doc.setdefault("cursors", {})
        doc.setdefault("acked_records", {})
        return doc

    def _save(self, doc: dict) -> None:
        _atomic_write_json(self.path, doc)

    def record_receipt(
        self,
        *,
        work_id: str,
        operation_id: str,
        idempotency_key: str,
        origin: str,
        owner: str,
        parent_work_id: str,
        supervisor_id: str,
        supervisor_generation: int,
        terminal_state: str,
        consumed: bool,
        client_label: str,
        resolved_rev: str,
        proof: dict,
        artifacts: list[dict],
        error_code: str = "",
        summary: str = "",
    ) -> dict:
        doc = self._load()
        sup_key = f"{owner}:{supervisor_id}"
        existing_for_sup = [r for r in doc["receipts"] if f"{r['owner']}:{r['supervisor_id']}" == sup_key]
        seq = len(existing_for_sup) + 1
        ev_sha = str((proof or {}).get("evidence_sha256") or "")
        result_id = compute_result_id(work_id, seq, terminal_state, ev_sha)
        receipt = {
            "schema": "workspec.result.v1",
            "result_id": result_id,
            "work_id": work_id,
            "operation_id": operation_id,
            "idempotency_key": idempotency_key,
            "origin": origin,
            "owner": owner,
            "parent_work_id": parent_work_id,
            "supervisor_id": supervisor_id,
            "supervisor_generation": int(supervisor_generation),
            "seq": seq,
            "terminal_state": terminal_state,
            "consumed": bool(consumed),
            "client_label": client_label,
            "resolved_rev": resolved_rev,
            "proof": dict(proof),
            "artifacts": list(artifacts),
            "error_code": error_code,
            "summary": summary,
        }
        doc["receipts"].append(receipt)
        self._save(doc)
        return receipt

    def pending_for_supervisor(self, owner: str, supervisor_id: str) -> list[dict]:
        """Return all unacked receipts for `(owner, supervisor_id)` in contiguous `seq` order."""
        doc = self._load()
        sup_key = f"{owner}:{supervisor_id}"
        last_acked = int(doc["cursors"].get(sup_key, 0))
        pending = [
            r for r in doc["receipts"]
            if r["owner"] == owner and r["supervisor_id"] == supervisor_id and int(r["seq"]) > last_acked
        ]
        pending.sort(key=lambda r: int(r["seq"]))
        return pending

    def record_transport_wake(self, owner: str, supervisor_id: str, seq: int, active_supervisor_gen: int) -> dict:
        """Record a transport wake; Lean policy proves this NEVER marks the receipt acked."""
        doc = self._load()
        receipt = self._find_receipt(doc, owner, supervisor_id, seq)
        sup_key = f"{owner}:{supervisor_id}"
        last_acked = int(doc["cursors"].get(sup_key, 0))
        return decide_delivery_ack(
            {
                "receipt_supervisor": receipt["supervisor_id"],
                "receipt_supervisor_gen": int(receipt["supervisor_generation"]),
                "active_supervisor_gen": int(active_supervisor_gen),
                "receipt_seq": int(receipt["seq"]),
                "receipt_result_id": receipt["result_id"],
                "receipt_work_id": receipt["work_id"],
                "last_acked_seq": last_acked,
                "event": "transport_wake",
            },
            binary=self.binary,
            expected_sha256=self.expected_sha256,
        )

    def submit_ack(
        self,
        *,
        owner: str,
        ack_supervisor: str,
        ack_gen: int,
        active_supervisor_gen: int,
        ack_seq: int,
        ack_result_id: str,
        ack_work_id: str,
        disposition: str,
        target_supervisor: str | None = None,
    ) -> dict:
        """Submit an explicit supervisor ack; verified by compiled Lean `exec.delivery_ack`."""
        doc = self._load()
        sup = target_supervisor or ack_supervisor
        receipt = self._find_receipt(doc, owner, sup, ack_seq)
        sup_key = f"{owner}:{sup}"
        last_acked = int(doc["cursors"].get(sup_key, 0))
        committed = doc["acked_records"].get(f"{sup_key}:{ack_seq}") or {}
        dec = decide_delivery_ack(
            {
                "receipt_supervisor": receipt["supervisor_id"],
                "receipt_supervisor_gen": int(receipt["supervisor_generation"]),
                "active_supervisor_gen": int(active_supervisor_gen),
                "receipt_seq": int(receipt["seq"]),
                "receipt_result_id": receipt["result_id"],
                "receipt_work_id": receipt["work_id"],
                "last_acked_seq": last_acked,
                "committed_result_id": str(committed.get("result_id") or ""),
                "committed_work_id": str(committed.get("work_id") or ""),
                "committed_disposition": str(committed.get("disposition") or ""),
                "event": "supervisor_ack",
                "ack_supervisor": ack_supervisor,
                "ack_gen": int(ack_gen),
                "ack_seq": int(ack_seq),
                "ack_result_id": ack_result_id,
                "ack_work_id": ack_work_id,
                "disposition": disposition,
            },
            binary=self.binary,
            expected_sha256=self.expected_sha256,
        )
        if dec["acked"] and not dec["idempotent"]:
            doc["cursors"][sup_key] = dec["new_last_acked_seq"]
            doc["acked_records"][f"{sup_key}:{ack_seq}"] = {
                "result_id": ack_result_id,
                "work_id": ack_work_id,
                "disposition": disposition,
                "ack_gen": int(ack_gen),
            }
            self._save(doc)
        return dec

    @staticmethod
    def _find_receipt(doc: dict, owner: str, supervisor_id: str, seq: int) -> dict:
        for r in doc["receipts"]:
            if r["owner"] == owner and r["supervisor_id"] == supervisor_id and int(r["seq"]) == int(seq):
                return r
        raise CodecError("invalid_ack_sequence", "receipt not found for supervisor and seq")


_SUBMISSION_SUBMISSION_PROCESS_LOCKS_GUARD = threading.Lock()
_SUBMISSION_PROCESS_LOCKS: dict[str, threading.Lock] = {}


@contextlib.contextmanager
def _submission_store_lock(path: Path):
    lock_path = path.parent / f"{path.name}.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    key = str(lock_path.absolute())
    with _SUBMISSION_SUBMISSION_PROCESS_LOCKS_GUARD:
        lock = _SUBMISSION_PROCESS_LOCKS.setdefault(key, threading.Lock())
    with lock:
        flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        try:
            fd = os.open(str(lock_path), flags, 0o600)
        except OSError:
            raise CodecError("unsafe_submission_submission_store_lock", "submission store lock is not a safe regular file") from None
        try:
            lock_info = os.fstat(fd)
            if not stat.S_ISREG(lock_info.st_mode) or lock_info.st_uid != os.geteuid() or lock_info.st_nlink != 1:
                raise CodecError("unsafe_submission_submission_store_lock", "submission store lock is not an owned link-free regular file")
            os.fchmod(fd, 0o600)
            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


class SubmissionStore:
    """Exact submission identities in one bounded file per domain key."""

    # v2 was materialized by the capacity candidate.  It is accepted only by
    # the explicit v2->v3 manifest migration below; all new bytes use v3.
    _MANIFEST_SCHEMA = "submission-store.v3"
    _LEGACY_MANIFEST_SCHEMA = "submission-store.v2"
    _ENTRY_SCHEMA = "submission-entry.v1"
    # The logical entry remains at 4 MiB.  The on-disk envelope has a separate
    # bound because exact key/path bindings legitimately add bytes.
    _MAX_ENTRY_BYTES = 4 * 1024 * 1024
    _MAX_ENTRY_FILE_BYTES = _MAX_ENTRY_BYTES + 128 * 1024
    _MAX_MANIFEST_BYTES = 64 * 1024
    _MAX_LEGACY_BYTES = 16 * 1024 * 1024
    _MAX_ARCHIVE_LEGACY_BYTES = 16 * 1024 * 1024
    _MAX_DOMAIN_KEY_BYTES = 16 * 1024
    _MAX_PAGE_FILES = 1024
    _MAX_PAGE_SCAN_FILES = 128 * 1024
    _MAX_HOT_SHARD_ENTRIES = 8192
    _MAX_PAGE_BYTES = 8 * 1024 * 1024
    _MAX_CURSOR_BYTES = 4096
    _MAX_REVISION_BYTES = 256
    _MAX_TRANSACTION_BYTES = 64 * 1024
    _MIGRATION_TX_VERSION = 3
    _MAX_SCAN_SECONDS = 5.0
    _ENTRY_FIELDS = frozenset({
        "state", "spec_sha256", "work_id", "error_code", "owner", "supervisor_id",
        "environment", "worker", "idempotency_key", "caller_fingerprint", "deadline_epoch_s",
        "settled_at_epoch_s", "settlement_ack", "settlement_kind", "tombstone",
        "valid_json_padding",
    })

    def __init__(self, path: str | Path, binary: str | None = None, expected_sha256: str | None = None):
        self.path = Path(path)
        self.binary = binary
        self.expected_sha256 = expected_sha256
        self.entries_dir = self.path.with_name(self.path.stem + "-entries")
        self._checked_temp_roots: set[str] = set()

    def _temp_prefix(self, kind: str = "exec-submission") -> str:
        identity = hashlib.sha256(self._store_namespace().encode("utf-8")).hexdigest()[:20]
        return ".%s-%s-" % (kind, identity)

    def _is_private_temp_name(self, name: str) -> bool:
        for kind in ("exec-submission", "exec-submission-raw", "legacy-migration"):
            prefix = self._temp_prefix(kind)
            suffix = name[len(prefix):] if name.startswith(prefix) else ""
            if len(suffix) == 8 and all(ch in "abcdefghijklmnopqrstuvwxyz0123456789_" for ch in suffix):
                return True
        return False

    @property
    def archive_path(self) -> Path:
        return self.path.with_name(self.path.stem + "-settlement-archive" + self.path.suffix)

    @property
    def _legacy_path(self) -> Path:
        return self.path.with_name(self.path.name + ".legacy-migration")

    @property
    def _legacy_archive_path(self) -> Path:
        return self.archive_path.with_name(self.archive_path.name + ".legacy-migration")

    @property
    def _revision_path(self) -> Path:
        return self.entries_dir / "mutation-revision"

    @property
    def _migration_tx_path(self) -> Path:
        return self.path.with_name(self.path.name + ".migration-transaction")

    @staticmethod
    def _read_regular_at(parent_fd: int, name: str, limit: int) -> bytes:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        try:
            fd = os.open(name, flags, dir_fd=parent_fd)
        except OSError:
            raise CodecError("unsafe_submission_store", "submission temporary cannot be opened without following links") from None
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_size > limit:
                raise CodecError("unsafe_submission_store", "submission temporary is not a bounded owned regular file")
            chunks = []
            remaining = limit + 1
            while remaining:
                chunk = os.read(fd, min(65536, remaining))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            raw = b"".join(chunks)
            if len(raw) > limit or len(raw) != info.st_size:
                raise CodecError("unsafe_submission_store", "submission temporary changed during bounded recovery read")
            return raw
        finally:
            os.close(fd)

    def _cleanup_private_temps(self, directory: Path) -> None:
        """Remove only exact store-owned temporary grammar in a no-follow dirfd."""
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(str(directory), flags)
        except FileNotFoundError:
            return
        except OSError:
            raise CodecError("unsafe_submission_store", "submission temporary parent cannot be opened without following links") from None
        try:
            parent = os.fstat(fd)
            if (
                not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.geteuid()
                or (directory == self.path.parent and (parent.st_mode & 0o022))
                or (directory != self.path.parent and (parent.st_mode & 0o077))
            ):
                raise CodecError("unsafe_submission_store", "submission temporary parent is not an owned private real directory")
            with os.scandir(fd) as children:
                for child in children:
                    private_name = self._is_private_temp_name(child.name)
                    if directory != self.path.parent and not private_name:
                        for legacy_kind in ("exec-submission", "exec-submission-raw", "legacy-migration"):
                            legacy = "." + legacy_kind + "-"
                            suffix = child.name[len(legacy):] if child.name.startswith(legacy) else ""
                            if len(suffix) == 8 and all(ch in "abcdefghijklmnopqrstuvwxyz0123456789_" for ch in suffix):
                                private_name = True
                                break
                    if not private_name:
                        continue
                    try:
                        info = os.stat(child.name, dir_fd=fd, follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid():
                        raise CodecError("unsafe_submission_store", "recognized submission temporary path is unsafe")
                    # A post-link kill can leave the exact private temp and
                    # artifact on one inode.  Recover the known artifact to a
                    # new private single link; never classify another hard link
                    # as an owned temporary.
                    repair_path: Path | None = None
                    repair_raw: bytes | None = None
                    if info.st_nlink != 1:
                        if directory != self.path.parent:
                            raise CodecError("unsafe_submission_store", "multiply linked submission temporary is unowned")
                        for artifact in (self._legacy_path, self._legacy_archive_path):
                            try:
                                linked = os.lstat(artifact)
                            except FileNotFoundError:
                                continue
                            if linked.st_dev == info.st_dev and linked.st_ino == info.st_ino:
                                repair_path = artifact
                                repair_raw = self._read_regular_at(fd, child.name, self._MAX_LEGACY_BYTES)
                                break
                        if repair_path is None:
                            raise CodecError("unsafe_submission_store", "multiply linked submission temporary has a foreign peer")
                    try:
                        os.unlink(child.name, dir_fd=fd)
                    except FileNotFoundError:
                        pass
                    except OSError as err:
                        self._raise_io(err, "interrupted submission temporary file cannot be cleaned")
                    if repair_path is not None:
                        self._atomic_bytes(repair_path, repair_raw or b"", self._MAX_LEGACY_BYTES)
            os.fsync(fd)
        except CodecError:
            raise
        except OSError as err:
            self._raise_io(err, "submission temporary directory cannot be inspected")
        finally:
            os.close(fd)

    @staticmethod
    def _safe_parent(path: Path) -> None:
        try:
            info = os.lstat(path.parent)
        except FileNotFoundError:
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            info = os.lstat(path.parent)
        except OSError:
            raise CodecError("unreadable_submission_store", "submission store parent cannot be inspected") from None
        if (
            not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)
            or info.st_uid != os.geteuid() or (info.st_mode & 0o022)
        ):
            raise CodecError("unsafe_submission_store", "submission store parent is not an owned non-writable directory")

    def _ensure_entries_dir(self, *, cleanup: bool = True) -> None:
        self._safe_parent(self.path)
        try:
            info = os.lstat(self.entries_dir)
        except FileNotFoundError:
            try:
                os.mkdir(self.entries_dir, 0o700)
                info = os.lstat(self.entries_dir)
            except FileExistsError:
                info = os.lstat(self.entries_dir)
            except OSError as err:
                self._raise_io(err, "entries directory cannot be created")
        except OSError as err:
            self._raise_io(err, "entries directory cannot be inspected")
        if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode) or info.st_uid != os.geteuid():
            raise CodecError("unsafe_submission_store", "submission entries path is not an owned real directory")
        try:
            os.chmod(self.entries_dir, 0o700)
        except OSError:
            raise CodecError("unsafe_submission_store", "submission entries directory permissions cannot be enforced") from None
        roots_key = str(self.entries_dir)
        cleanup_now = cleanup or roots_key not in self._checked_temp_roots
        if cleanup_now:
            self._cleanup_private_temps(self.entries_dir)
        self._safe_dir(self.entries_dir / "index", cleanup=cleanup_now)
        self._checked_temp_roots.add(roots_key)

    def _safe_dir(self, path: Path, *, cleanup: bool = True) -> None:
        missing = []
        current = path
        while current != self.path.parent and not current.exists():
            missing.append(current)
            current = current.parent
        for directory in reversed(missing):
            try:
                os.mkdir(directory, 0o700)
            except FileExistsError:
                pass
            except OSError as err:
                self._raise_io(err, "submission storage directory cannot be created")
        try:
            info = os.lstat(path)
            if (
                not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)
                or info.st_uid != os.geteuid() or (info.st_mode & 0o077)
            ):
                raise CodecError("unsafe_submission_store", "submission storage directory is not a private owned directory")
            os.chmod(path, 0o700)
        except CodecError:
            raise
        except OSError:
            raise CodecError("unsafe_submission_store", "submission storage directory cannot be secured") from None
        if cleanup:
            self._cleanup_private_temps(path)

    @staticmethod
    def _raise_io(err: OSError, detail: str) -> None:
        code = "submission_store_io_full" if err.errno in (errno.ENOSPC, errno.EDQUOT) else "submission_store_io_error"
        raise CodecError(code, detail) from None

    def _atomic_json(self, path: Path, doc: dict, limit: int, *, sync_parent: bool = True, sync_file: bool = True) -> None:
        self._safe_parent(path)
        try:
            encoded = json.dumps(doc, sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8")
        except (TypeError, ValueError, UnicodeError):
            raise CodecError("corrupt_submission_store", "submission record cannot be encoded") from None
        if len(encoded) > limit:
            raise CodecError("store_capacity_exceeded", "bounded submission record exceeds its exact byte limit")
        fd = -1
        temp = ""
        try:
            fd, temp = tempfile.mkstemp(prefix=self._temp_prefix(), dir=str(path.parent))
            with os.fdopen(fd, "wb") as handle:
                fd = -1
                handle.write(encoded)
                handle.flush()
                if sync_file:
                    os.fsync(handle.fileno())
            if path == self.path and doc.get("schema") == self._MANIFEST_SCHEMA:
                self._migration_after_manifest_temp()
            os.chmod(temp, 0o600)
            if path.exists() and (path.is_symlink() or not path.is_file()):
                raise CodecError("unsafe_submission_store", "submission destination is not a regular file")
            os.replace(temp, path)
            temp = ""
            if path == self.path and doc.get("schema") == self._MANIFEST_SCHEMA:
                self._migration_after_manifest_replace()
            if sync_parent:
                self._fsync_dir(path.parent)
        except CodecError:
            raise
        except OSError as err:
            self._raise_io(err, "submission record cannot be committed")
        finally:
            if fd >= 0:
                os.close(fd)
            if temp:
                try:
                    os.unlink(temp)
                except OSError:
                    pass

    def _atomic_bytes(self, path: Path, encoded: bytes, limit: int) -> None:
        self._safe_parent(path)
        # `_atomic_json` cannot be used for arbitrary legacy bytes.  This
        # second implementation has the same fsync/replace protocol.
        if len(encoded) > limit:
            raise CodecError("store_capacity_exceeded", "bounded submission record exceeds its exact byte limit")
        fd = -1
        temp = ""
        try:
            fd, temp = tempfile.mkstemp(prefix=self._temp_prefix("exec-submission-raw"), dir=str(path.parent))
            with os.fdopen(fd, "wb") as handle:
                fd = -1
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temp, 0o600)
            os.replace(temp, path)
            temp = ""
            self._fsync_dir(path.parent)
        except CodecError:
            raise
        except OSError as err:
            self._raise_io(err, "submission artifact cannot be committed")
        finally:
            if fd >= 0:
                os.close(fd)
            if temp:
                try:
                    os.unlink(temp)
                except OSError:
                    pass

    @staticmethod
    def _fsync_dir(path: Path) -> None:
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(str(path), flags)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _read_regular(self, path: Path, limit: int, *, missing: bool) -> bytes | None:
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            return None if missing else self._missing(path)
        except OSError:
            raise CodecError("unreadable_submission_store", "submission file cannot be inspected") from None
        if not stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode):
            raise CodecError("unsafe_submission_store", "submission path is not a bounded regular file")
        try:
            return read_bytes(path, limit)
        except SafeIOError:
            raise CodecError("unsafe_submission_store", "submission file is not bounded and regular") from None
        except OSError:
            raise CodecError("unreadable_submission_store", "submission file cannot be read") from None

    @staticmethod
    def _private_regular(path: Path, *, allow_link: bool = False) -> os.stat_result:
        try:
            info = os.lstat(path)
        except OSError:
            raise CodecError("unreadable_submission_store", "submission storage file cannot be inspected") from None
        if (
            not stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode)
            or info.st_uid != os.geteuid() or (info.st_mode & 0o077)
            or (not allow_link and info.st_nlink != 1)
        ):
            raise CodecError("unsafe_submission_store", "submission storage file is not owned, private, and link-free")
        return info

    @staticmethod
    def _missing(path: Path):
        raise CodecError("missing_submission_entry", f"exact submission file is missing: {path.name}")

    @staticmethod
    def _parse(raw: bytes, code: str) -> object:
        depth = 0
        quoted = False
        escaped = False
        for byte in raw:
            if quoted:
                if escaped:
                    escaped = False
                elif byte == 92:
                    escaped = True
                elif byte == 34:
                    quoted = False
                continue
            if byte == 34:
                quoted = True
            elif byte in (91, 123):
                depth += 1
                if depth > 32:
                    raise CodecError(code, "submission storage JSON is nested too deeply")
            elif byte in (93, 125):
                depth -= 1
                if depth < 0:
                    raise CodecError(code, "submission storage JSON is corrupt")
        try:
            return parse_strict_json(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, CodecError, RecursionError):
            raise CodecError(code, "submission storage JSON is corrupt") from None

    def _validate_entry(self, entry: object) -> dict:
        if not isinstance(entry, dict) or set(entry) - self._ENTRY_FIELDS:
            raise CodecError("corrupt_submission_entry", "corrupt submission entry")
        if not isinstance(entry.get("state"), str) or not entry.get("state"):
            raise CodecError("corrupt_submission_entry", "invalid submission state")
        if not isinstance(entry.get("spec_sha256", ""), str) or not isinstance(entry.get("work_id", ""), str):
            raise CodecError("corrupt_submission_entry", "corrupt submission identity")
        for field in ("spec_sha256", "work_id", "owner", "supervisor_id", "environment", "worker", "idempotency_key", "caller_fingerprint"):
            value = entry.get(field, "")
            if not isinstance(value, str) or value != value.strip():
                raise CodecError("corrupt_submission_entry", "submission identity strings must be canonical")
        try:
            logical = json.dumps(entry, sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8")
        except (TypeError, ValueError, UnicodeError, RecursionError):
            raise CodecError("corrupt_submission_entry", "logical submission entry cannot be encoded") from None
        if len(logical) > self._MAX_ENTRY_BYTES:
            raise CodecError("store_capacity_exceeded", "logical submission entry exceeds its exact byte limit")
        return entry

    def _validate_aggregate(self, raw: bytes | None, *, archive: bool = False) -> dict[str, dict]:
        if raw is None:
            return {}
        doc = self._parse(raw, "corrupt_submission_settlement_archive" if archive else "corrupt_submission_store")
        if not isinstance(doc, dict) or set(doc) != {"entries"} or not isinstance(doc["entries"], dict):
            raise CodecError("corrupt_submission_settlement_archive" if archive else "corrupt_submission_store", "legacy submission store is corrupt")
        entries = doc["entries"]
        for key, value in entries.items():
            if not isinstance(key, str) or not key:
                raise CodecError("corrupt_submission_store", "corrupt legacy submission identity")
            self._validate_entry(value)
            if len(key.encode("utf-8")) > self._MAX_DOMAIN_KEY_BYTES:
                raise CodecError("corrupt_submission_store", "legacy submission identity is too large")
            if archive and (value.get("state") != "rejected" or not str(value.get("settlement_ack") or "").strip()):
                raise CodecError("corrupt_submission_settlement_archive", "legacy settlement archive lacks exact settlement proof")
        return dict(entries)

    def _key_bytes(self, domain_key: str) -> bytes:
        if not isinstance(domain_key, str) or not domain_key or domain_key != domain_key.strip():
            raise CodecError("invalid_submission_domain_key", "submission domain key has invalid or non-canonical whitespace")
        encoded = domain_key.encode("utf-8")
        if len(encoded) > self._MAX_DOMAIN_KEY_BYTES:
            raise CodecError("invalid_submission_domain_key", "submission domain key exceeds its byte bound")
        return encoded

    def _entry_name(self, domain_key: str) -> str:
        return hashlib.sha256(self._key_bytes(domain_key)).hexdigest() + ".json"

    def _entry_path(self, domain_key: str) -> Path:
        name = self._entry_name(domain_key)
        return self.entries_dir / name[:2] / name

    def _index_path(self, domain_key: str) -> Path:
        name = self._entry_name(domain_key)
        return self.entries_dir / "index" / name[:2] / (name[:-5] + ".idx")

    @staticmethod
    def _canonical_store_path(path: str | Path) -> Path:
        """Resolve only the platform's exact /var alias, never an arbitrary symlink.

        Production state is also checked with lstat at every use.  This additional
        lexical walk prevents a manifest or v2 envelope from turning an ordinary
        symlink into a store alias while retaining macOS's physical /var spelling.
        """
        raw_path = os.fspath(path)
        if not os.path.isabs(raw_path) or ".." in Path(raw_path).parts:
            raise CodecError("unsafe_submission_store", "submission store namespace is not an absolute canonical path")
        absolute = Path(os.path.abspath(raw_path))
        parts = absolute.parts
        seen = Path(parts[0]) if parts else Path("/")
        for index, part in enumerate(parts[1:], start=1):
            seen = seen / part
            if not seen.exists() and not seen.is_symlink():
                continue
            try:
                info = os.lstat(seen)
            except FileNotFoundError:
                continue
            if stat.S_ISLNK(info.st_mode):
                raw = os.path.join(*([str(absolute.anchor)] + list(parts[1:index + 1])))
                target = os.path.realpath(raw)
                if raw != "/var" or target != "/private/var":
                    raise CodecError("unsafe_submission_store", "submission store namespace traverses an unapproved symlink")
        normalized = os.path.normpath(str(absolute))
        if normalized == "/var":
            normalized = "/private/var"
        elif normalized.startswith("/var/"):
            normalized = "/private" + normalized
        return Path(normalized)

    def _store_namespace(self) -> str:
        return str(self._canonical_store_path(self.path))

    def _same_store_path(self, left: str | Path, right: str | Path) -> bool:
        try:
            return self._canonical_store_path(left) == self._canonical_store_path(right)
        except (CodecError, OSError, ValueError):
            return False

    def _manifest_binding(self, manifest: dict) -> dict:
        return {
            "store_id": manifest["store_id"],
            "generation": manifest["generation"],
            "base_path": manifest["base_path"],
        }

    def _ensure_shard(self, domain_key: str) -> None:
        path = self._entry_path(domain_key).parent
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            try:
                os.mkdir(path, 0o700)
                info = os.lstat(path)
            except FileExistsError:
                info = os.lstat(path)
            except OSError as err:
                self._raise_io(err, "submission entry shard cannot be created")
        except OSError as err:
            self._raise_io(err, "submission entry shard cannot be inspected")
        if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode) or info.st_uid != os.geteuid():
            raise CodecError("unsafe_submission_store", "submission entry shard is not an owned real directory")
        try:
            os.chmod(path, 0o700)
        except OSError:
            raise CodecError("unsafe_submission_store", "submission entry shard permissions cannot be enforced") from None

    def _read_manifest(self) -> dict | None:
        raw = self._read_regular(self.path, self._MAX_LEGACY_BYTES, missing=True)
        if raw is None:
            return None
        doc = self._parse(raw, "corrupt_submission_store_manifest")
        if isinstance(doc, dict) and set(doc) == {"entries"}:
            return None
        self._private_regular(self.path)
        if len(raw) > self._MAX_MANIFEST_BYTES:
            raise CodecError("corrupt_submission_store_manifest", "submission store manifest exceeds its byte bound")
        if not isinstance(doc, dict):
            raise CodecError("corrupt_submission_store_manifest", "submission store manifest is corrupt")
        if doc.get("schema") == self._LEGACY_MANIFEST_SCHEMA:
            return self._migrate_v2_manifest(doc, raw)
        expected = {"schema", "store_id", "generation", "base_path", "entries_dir", "legacy_files"}
        if set(doc) != expected or doc.get("schema") != self._MANIFEST_SCHEMA:
            code = "submission_store_schema_migration_required" if doc.get("schema") != self._MANIFEST_SCHEMA else "corrupt_submission_store_manifest"
            raise CodecError(code, "submission store manifest is unsupported or corrupt")
        self._validate_manifest_binding(doc)
        self.entries_dir = self.path.with_name(str(doc["entries_dir"]))
        return doc

    def _validate_manifest_legacy_facts(self, manifest: dict) -> None:
        if not isinstance(manifest.get("legacy_files"), list):
            raise CodecError("corrupt_submission_store_manifest", "legacy manifest fact is corrupt")
        for item in manifest["legacy_files"]:
            if not isinstance(item, dict) or set(item) != {"path", "size", "sha256"}:
                raise CodecError("corrupt_submission_store_manifest", "legacy manifest fact is corrupt")
            name, sha, size = str(item.get("path") or ""), item.get("sha256"), item.get("size")
            if (
                not name or Path(name).name != name
                or name not in (self._legacy_path.name, self._legacy_archive_path.name)
                or not isinstance(sha, str) or len(sha) != 64
                or any(ch not in "0123456789abcdef" for ch in sha)
                or not isinstance(size, int) or isinstance(size, bool)
                or not 0 <= size <= self._MAX_LEGACY_BYTES
            ):
                raise CodecError("corrupt_submission_store_manifest", "legacy manifest path is unsafe")

    def _validate_manifest_binding(self, manifest: dict) -> None:
        store_id = manifest.get("store_id")
        try:
            uuid.UUID(store_id) if isinstance(store_id, str) else (_ for _ in ()).throw(ValueError())
        except (ValueError, AttributeError):
            raise CodecError("corrupt_submission_store_manifest", "submission store ID is invalid") from None
        entries_name = manifest.get("entries_dir")
        if (
            not isinstance(store_id, str) or len(store_id) != 36
            or manifest.get("generation") != 1
            or not isinstance(manifest.get("base_path"), str)
            or not self._same_store_path(manifest["base_path"], self._store_namespace())
            or not isinstance(entries_name, str) or not entries_name or Path(entries_name).name != entries_name
            or manifest.get("schema") not in (self._MANIFEST_SCHEMA, self._LEGACY_MANIFEST_SCHEMA)
        ):
            raise CodecError("corrupt_submission_store_manifest", "submission store generation or namespace is unsupported")
        self._validate_manifest_legacy_facts(manifest)

    def _iter_v2_entries(self, manifest: dict):
        entries_name = manifest.get("entries_dir")
        if not isinstance(entries_name, str) or not entries_name or Path(entries_name).name != entries_name:
            raise CodecError("corrupt_submission_store_manifest", "legacy entry directory is unsafe")
        root = self.path.with_name(entries_name)
        self._safe_dir_info(root)
        self._cleanup_private_temps(root)
        bound = set(manifest) == {"schema", "store_id", "generation", "base_path", "entries_dir", "legacy_files"}
        shard_names: list[str] = []
        with os.scandir(root) as root_children:
            for child in root_children:
                if child.name in ("index", "mutation-revision"):
                    continue
                if not (len(child.name) == 2 and all(ch in "0123456789abcdef" for ch in child.name)):
                    raise CodecError("corrupt_submission_entry_index", "legacy entry root has an unknown candidate")
                shard_names.append(child.name)
        for shard_name in sorted(shard_names):
            shard = root / shard_name
            info = os.lstat(shard)
            if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode) or info.st_uid != os.geteuid():
                raise CodecError("unsafe_submission_store", "legacy submission shard is unsafe")
            self._cleanup_private_temps(shard)
            with os.scandir(shard) as children:
                for child in children:
                    if not (len(child.name) == 69 and child.name.endswith(".json") and all(ch in "0123456789abcdef" for ch in child.name[:-5])):
                        raise CodecError("corrupt_submission_entry", "legacy submission shard has an invalid entry name")
                    raw = self._read_regular(Path(child.path), self._MAX_ENTRY_FILE_BYTES, missing=False) or b""
                    self._private_regular(Path(child.path))
                    envelope = self._parse(raw, "corrupt_submission_entry")
                    expected = {"schema", "domain_key", "entry", "store_id", "generation", "base_path", "entry_path", "shard"} if bound else {"schema", "domain_key", "entry"}
                    if not isinstance(envelope, dict) or set(envelope) != expected or envelope.get("schema") != self._ENTRY_SCHEMA:
                        raise CodecError("corrupt_submission_entry", "legacy submission entry envelope is corrupt")
                    domain_key = envelope.get("domain_key")
                    if not isinstance(domain_key, str) or child.name != self._entry_name(domain_key) or shard_name != child.name[:2]:
                        raise CodecError("submission_entry_identity_mismatch", "legacy submission entry has a foreign exact key")
                    if bound:
                        expected_path = Path(manifest["base_path"]).with_name(entries_name) / shard_name / child.name
                        if (
                            envelope.get("store_id") != manifest["store_id"]
                            or envelope.get("generation") != manifest["generation"]
                            or not isinstance(envelope.get("base_path"), str)
                            or not self._same_store_path(envelope["base_path"], manifest["base_path"])
                            or not isinstance(envelope.get("entry_path"), str)
                            or not self._same_store_path(envelope["entry_path"], expected_path)
                            or envelope.get("shard") != shard_name
                        ):
                            raise CodecError("submission_entry_namespace_mismatch", "legacy entry belongs to a foreign store")
                    entry = self._validate_entry(envelope.get("entry"))
                    logical = json.dumps(entry, sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8")
                    if len(logical) > self._MAX_ENTRY_BYTES:
                        raise CodecError("store_capacity_exceeded", "legacy logical entry exceeds its exact byte limit")
                    if entry.get("state") == "rejected" and not str(entry.get("error_code") or "").strip():
                        entry = dict(entry, error_code="rejected")
                    yield domain_key, entry

    def _safe_dir_info(self, path: Path) -> os.stat_result:
        try:
            info = os.lstat(path)
        except OSError:
            raise CodecError("unsafe_submission_store", "submission storage directory cannot be inspected") from None
        if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode) or info.st_uid != os.geteuid() or (info.st_mode & 0o077):
            raise CodecError("unsafe_submission_store", "submission storage directory is not private and owned")
        return info

    def _v2_source_facts(self, manifest: dict, source_raw: bytes) -> list[dict]:
        entries_name = str(manifest.get("entries_dir") or "")
        root = self.path.with_name(entries_name)
        self._safe_dir_info(root)
        self._cleanup_private_temps(root)
        tree = hashlib.sha256()
        total = 0
        with os.scandir(root) as children:
            shards = []
            for child in children:
                if child.name in ("index", "mutation-revision"):
                    continue
                if not (len(child.name) == 2 and all(ch in "0123456789abcdef" for ch in child.name)):
                    raise CodecError("corrupt_submission_entry_index", "legacy entry root has an unknown candidate")
                shards.append(child.name)
        for shard_name in sorted(shards):
            shard = root / shard_name
            self._safe_dir_info(shard)
            self._cleanup_private_temps(shard)
            with os.scandir(shard) as children:
                names = sorted(child.name for child in children)
            for name in names:
                if not (len(name) == 69 and name.endswith(".json") and all(ch in "0123456789abcdef" for ch in name[:-5])):
                    raise CodecError("corrupt_submission_entry", "legacy submission shard has an invalid entry name")
                raw = self._read_regular(shard / name, self._MAX_ENTRY_FILE_BYTES, missing=False) or b""
                tree.update(shard_name.encode("ascii"))
                tree.update(name.encode("ascii"))
                tree.update(len(raw).to_bytes(8, "big"))
                tree.update(raw)
                total += len(raw)
        return [
            {"path": self.path.name, "size": len(source_raw), "sha256": hashlib.sha256(source_raw).hexdigest()},
            {"path": entries_name, "size": total, "sha256": tree.hexdigest()},
        ]

    def _new_migration_tx(self, store_id: str, entries_dir: str, sources: list[dict], *, phase: str = "preparing") -> dict:
        return {
            "version": self._MIGRATION_TX_VERSION, "phase": phase,
            "store_id": store_id, "generation": 1,
            "base_path": self._store_namespace(), "entries_dir": entries_dir,
            "sources": sources,
        }

    def _normalize_migration_tx(self, tx: object) -> dict:
        """Recognize only the two installed old shapes and the current v3 shape."""
        if not isinstance(tx, dict):
            raise CodecError("submission_store_migration_conflict", "migration transaction is corrupt")
        fields = set(tx)
        if fields == {"version", "phase", "store_id", "generation", "base_path", "entries_dir", "sources"}:
            if tx.get("version") != self._MIGRATION_TX_VERSION or tx.get("phase") not in ("preparing", "cutover_pending", "committed"):
                raise CodecError("submission_store_migration_conflict", "migration transaction version or phase is unsupported")
            entries_dir = tx.get("entries_dir")
            normalized = tx
        elif fields in (
            {"store_id", "generation", "base_path", "sources"},
            {"store_id", "generation", "base_path", "entries_dir", "sources"},
        ):
            entries_dir = tx.get("entries_dir") if "entries_dir" in tx else ""
            normalized = dict(tx, version=2 if "entries_dir" in tx else 1, phase="preparing")
        else:
            raise CodecError("submission_store_migration_conflict", "migration transaction fields are unsupported")
        sources = normalized.get("sources")
        if not isinstance(sources, list):
            raise CodecError("submission_store_migration_conflict", "migration transaction source facts are corrupt")
        for fact in sources:
            if not isinstance(fact, dict) or set(fact) != {"path", "size", "sha256"}:
                raise CodecError("submission_store_migration_conflict", "migration transaction source fact is corrupt")
            size = fact.get("size")
            digest = fact.get("sha256")
            name = fact.get("path")
            if (
                not isinstance(name, str) or not name or Path(name).name != name
                or not isinstance(size, int) or isinstance(size, bool) or not 0 <= size <= 0x7fffffffffffffff
                or not isinstance(digest, str) or len(digest) != 64
                or any(ch not in "0123456789abcdef" for ch in digest)
            ):
                raise CodecError("submission_store_migration_conflict", "migration transaction source fact is unsafe")
        if entries_dir and (not isinstance(entries_dir, str) or Path(entries_dir).name != entries_dir):
            raise CodecError("submission_store_migration_conflict", "migration transaction target is unsafe")
        try:
            uuid.UUID(str(normalized.get("store_id") or ""))
        except ValueError:
            raise CodecError("submission_store_migration_conflict", "migration transaction store ID is invalid") from None
        if normalized.get("generation") != 1 or not isinstance(normalized.get("base_path"), str):
            raise CodecError("submission_store_migration_conflict", "migration transaction binding is invalid")
        return normalized

    def _safe_preparation_path_for_tx(self, tx: dict, fallback_name: str) -> Path:
        """Resolve only the staging directory derived from this transaction's store ID."""
        del fallback_name
        store_id = str(tx.get("store_id") or "")
        derived = self._v3_entries_name(store_id)
        requested = str(tx.get("entries_dir") or derived)
        if (
            Path(requested).name != requested
            or requested != derived
            or requested in (self.path.name, self.path.parent.name, self.entries_dir.name, "cloud")
        ):
            raise CodecError("submission_store_migration_conflict", "migration preparation target is unsafe")
        target = self.path.parent / requested
        if target == self.path or target == self.path.parent or target == self.path.parent / self.entries_dir.name:
            raise CodecError("submission_store_migration_conflict", "migration preparation target is not disposable")
        return target

    def _preparation_has_authoritative_writes(self, path: Path) -> bool:
        try:
            revision = path / self._revision_path.name
            return revision.exists()
        except OSError:
            raise CodecError("unsafe_submission_store", "migration preparation authority cannot be inspected") from None

    def _rebase_changed_transaction(self, tx: dict, fallback_name: str) -> tuple[str, Path]:
        old_target = self._safe_preparation_path_for_tx(tx, fallback_name)
        if tx.get("phase") == "committed" or self._preparation_has_authoritative_writes(old_target):
            raise CodecError("submission_store_migration_conflict", "committed final migration tree is preserved without a manifest")
        self._discard_preparation_path(old_target)
        store_id = str(uuid.uuid4())
        return store_id, self.path.parent / self._v3_entries_name(store_id)

    def _migrate_v2_manifest(self, manifest: dict, source_raw: bytes) -> dict:
        original_shape = {"schema", "generation", "entries_dir", "legacy_files"}
        bound_shape = {"schema", "store_id", "generation", "base_path", "entries_dir", "legacy_files"}
        entries_name = manifest.get("entries_dir")
        if (
            set(manifest) not in (original_shape, bound_shape) or manifest.get("generation") != 1
            or not isinstance(entries_name, str) or not entries_name or Path(entries_name).name != entries_name
        ):
            raise CodecError("corrupt_submission_store_manifest", "legacy submission manifest is unsupported")
        if set(manifest) == bound_shape:
            self._validate_manifest_binding(manifest)
            store_id_hint = str(manifest["store_id"])
        else:
            self._validate_manifest_legacy_facts(manifest)
            store_id_hint = ""
        source_facts = self._v2_source_facts(manifest, source_raw)
        tx_raw = self._read_regular(self._migration_tx_path, self._MAX_TRANSACTION_BYTES, missing=True)
        if tx_raw is None:
            store_id = store_id_hint or str(uuid.uuid4())
            target = self.path.parent / self._v3_entries_name(store_id)
            tx = self._new_migration_tx(store_id, target.name, source_facts)
            self._atomic_json(self._migration_tx_path, tx, self._MAX_TRANSACTION_BYTES)
        else:
            self._private_regular(self._migration_tx_path)
            tx = self._normalize_migration_tx(self._parse(tx_raw, "submission_store_migration_conflict"))
            store_id = str(tx.get("store_id") or "")
            fallback_name = self._v3_entries_name(store_id)
            target = self._safe_preparation_path_for_tx(tx, fallback_name)
            if tx.get("phase") == "committed":
                raise CodecError("submission_store_migration_conflict", "committed final migration tree is preserved without a manifest")
            if (
                tx.get("generation") != 1
                or not self._same_store_path(str(tx.get("base_path") or ""), self._store_namespace())
                or tx.get("sources") != source_facts
            ):
                store_id, target = self._rebase_changed_transaction(tx, fallback_name)
                tx = self._new_migration_tx(store_id, target.name, source_facts)
                self._atomic_json(self._migration_tx_path, tx, self._MAX_TRANSACTION_BYTES)
            elif tx.get("version") != self._MIGRATION_TX_VERSION:
                tx = self._new_migration_tx(store_id, target.name, source_facts, phase=str(tx.get("phase") or "preparing"))
                self._atomic_json(self._migration_tx_path, tx, self._MAX_TRANSACTION_BYTES)
        prepared = {
            "schema": self._MANIFEST_SCHEMA, "store_id": store_id, "generation": 1,
            "base_path": self._store_namespace(), "entries_dir": target.name,
            "legacy_files": list(manifest["legacy_files"]),
        }
        previous_entries = self.entries_dir
        self.entries_dir = target
        try:
            self._ensure_entries_dir()
            for domain_key, entry in self._iter_v2_entries(manifest):
                self._write_entry(domain_key, entry, migration=True, manifest=prepared)
                self._migration_after_entry_prepare(domain_key)
            self._fsync_prepared_directories()
            self._migration_after_entry_files()
            current = self._read_regular(self.path, self._MAX_MANIFEST_BYTES, missing=False)
            if current != source_raw or self._v2_source_facts(manifest, source_raw) != source_facts:
                raise CodecError("submission_store_migration_conflict", "legacy v2 source changed before atomic v3 switch")
            self._atomic_json(
                self._migration_tx_path,
                self._new_migration_tx(store_id, target.name, source_facts, phase="cutover_pending"),
                self._MAX_TRANSACTION_BYTES,
            )
            self._atomic_json(self.path, prepared, self._MAX_MANIFEST_BYTES)
            self._atomic_json(
                self._migration_tx_path,
                self._new_migration_tx(store_id, target.name, source_facts, phase="committed"),
                self._MAX_TRANSACTION_BYTES,
            )
            self._migration_after_manifest()
            return prepared
        finally:
            if self._read_regular(self.path, self._MAX_MANIFEST_BYTES, missing=True) == source_raw:
                self.entries_dir = previous_entries

    def _cleanup_discarded_preparations(self) -> None:
        """Recover a kill between atomic staging rename and exact owned deletion."""
        try:
            authority = os.lstat(self.path)
        except FileNotFoundError:
            return
        if not stat.S_ISREG(authority.st_mode) or stat.S_ISLNK(authority.st_mode):
            raise CodecError("unsafe_submission_store", "canonical migration authority is unsafe")
        pattern = re.compile(
            r"^\." + re.escape(self.path.stem)
            + r"-entries(?:-v3-g1-[0-9a-f-]{36})?\.discard-[0-9a-f]{32}$"
        )
        try:
            with os.scandir(self.path.parent) as children:
                discarded = sorted(child.name for child in children if pattern.fullmatch(child.name))
        except OSError:
            raise CodecError("unreadable_submission_store", "submission parent cannot be scanned") from None
        for name in discarded:
            self._gc_abandoned_preparation(self.path.parent / name)

    def _fsync_prepared_directories(self) -> None:
        """Make an entire prepared generation durable with one bounded shard sweep."""
        index_root = self.entries_dir / "index"
        for root in (index_root, self.entries_dir):
            self._safe_dir_info(root)
            shard_names: list[str] = []
            with os.scandir(root) as children:
                for child in children:
                    if root == self.entries_dir and child.name in ("index", "mutation-revision"):
                        continue
                    if not (len(child.name) == 2 and all(ch in "0123456789abcdef" for ch in child.name)):
                        raise CodecError("corrupt_submission_entry_index", "migration preparation has an unknown candidate")
                    shard_names.append(child.name)
            for shard_name in sorted(shard_names):
                self._fsync_dir(root / shard_name)
            self._fsync_dir(root)
        self._fsync_dir(self.entries_dir.parent)

    def _migration_after_entry_prepare(self, domain_key: str) -> None:
        """Fault-injection seam: after one exact prepared entry and index."""

    def _migration_after_entry_files(self) -> None:
        """Fault-injection seam: after all exact v2 files exist, before source copy."""

    def _migration_after_legacy_preserve(self, artifact: Path) -> None:
        """Fault-injection seam: after one immutable legacy source copy."""

    def _migration_after_manifest_temp(self) -> None:
        """Fault-injection seam: after manifest bytes and file fsync, before replace."""

    def _migration_after_manifest_replace(self) -> None:
        """Fault-injection seam: after canonical replace, before directory fsync."""

    def _migration_after_legacy_rename(self) -> None:
        """Fault-injection seam: after legacy sources move, before manifest commit."""

    def _migration_after_manifest(self) -> None:
        """Fault-injection seam: after the authoritative manifest commits."""

    def _v3_entries_name(self, store_id: str) -> str:
        try:
            canonical = str(uuid.UUID(store_id)) if isinstance(store_id, str) else ""
        except (ValueError, AttributeError):
            canonical = ""
        if not canonical:
            raise CodecError("submission_store_migration_conflict", "v3 migration target identity is invalid")
        return self.path.stem + "-entries-v3-g1-" + canonical

    def _discard_preparation_path(self, path: Path) -> None:
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            return
        if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode) or info.st_uid != os.geteuid():
            raise CodecError("unsafe_submission_store", "migration preparation directory is unsafe")
        discarded = path.with_name("." + path.name + ".discard-" + uuid.uuid4().hex)
        try:
            os.replace(path, discarded)
            self._fsync_dir(path.parent)
        except OSError as err:
            self._raise_io(err, "stale migration preparation cannot be discarded")
        self._gc_abandoned_preparation(discarded)

    def _gc_abandoned_preparation(self, path: Path) -> None:
        # The canonical legacy authority has remained byte-for-byte present;
        # only an exact owned staging tree may be removed after the rename.
        try:
            info = os.lstat(path)
            if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode) or info.st_uid != os.geteuid():
                raise CodecError("unsafe_submission_store", "abandoned migration staging is unsafe")
            examined, started = 0, time.monotonic()
            for current, dirs, files in os.walk(path, topdown=True, followlinks=False):
                examined += len(dirs) + len(files)
                if examined > 65536 or time.monotonic() - started >= self._MAX_SCAN_SECONDS:
                    raise CodecError("submission_store_scan_bound", "abandoned migration staging exceeds its bounded cleanup sweep")
                for name in dirs + files:
                    child = os.lstat(Path(current) / name)
                    if child.st_uid != os.geteuid() or stat.S_ISLNK(child.st_mode):
                        raise CodecError("unsafe_submission_store", "abandoned migration staging contains an unsafe path")
            shutil.rmtree(path)
            self._fsync_dir(path.parent)
        except FileNotFoundError:
            return
        except CodecError:
            raise
        except OSError as err:
            self._raise_io(err, "abandoned migration staging cannot be garbage-collected")

    def _discard_preparation(self) -> None:
        self._discard_preparation_path(self.entries_dir)

    @staticmethod
    def _compatible_rejected_records(live: dict, tombstone: dict) -> bool:
        if live.get("state") != "rejected" or tombstone.get("state") != "rejected":
            return False
        required = ("spec_sha256", "error_code", "settlement_ack")
        if any(str(live.get(field) or "") != str(tombstone.get(field) or "") for field in required):
            return False
        identity = ("idempotency_key", "owner", "worker", "supervisor_id", "environment", "caller_fingerprint")
        return all(not tombstone.get(field) or str(tombstone[field]) == str(live.get(field) or "") for field in identity)

    def _ensure_manifest(self) -> dict:
        self._cleanup_private_temps(self.path.parent)
        self._cleanup_discarded_preparations()
        manifest = self._read_manifest()
        if manifest is not None:
            self._ensure_entries_dir(cleanup=False)
            return manifest
        self._ensure_entries_dir()

        sources = [(self.path, self._legacy_path, False), (self.archive_path, self._legacy_archive_path, True)]
        chosen: list[tuple[Path, Path, bytes, bool]] = []
        for original, artifact, is_archive in sources:
            raw_original = self._read_regular(original, self._MAX_LEGACY_BYTES, missing=True)
            raw_artifact = self._read_regular(artifact, self._MAX_LEGACY_BYTES, missing=True)
            if raw_original is not None and os.lstat(original).st_uid != os.geteuid():
                raise CodecError("unsafe_submission_store", "legacy migration source is owned by a foreign identity")
            if raw_original is None and raw_artifact is not None:
                self._private_regular(artifact)
            # The canonical v1 bytes are authoritative until the manifest is
            # installed.  An artifact from an older preparation is never a
            # reason to wedge or overwrite a changed canonical source.
            raw = raw_original if raw_original is not None else raw_artifact
            if raw is not None:
                chosen.append((original, artifact, raw, is_archive))

        merged: dict[str, dict] = {}
        archive_entries: dict[str, dict] = {}
        for _original, _artifact, raw, is_archive in chosen:
            for key, entry in self._validate_aggregate(raw, archive=is_archive).items():
                if is_archive:
                    archive_entries[key] = dict(entry)
                    continue
                merged[key] = dict(entry)
        for key, tombstone in archive_entries.items():
            live = merged.get(key)
            if live is None:
                merged[key] = tombstone
            elif live != tombstone:
                if self._compatible_rejected_records(live, tombstone):
                    continue
                raise CodecError("submission_store_migration_conflict", "live and archived legacy identity conflict")

        source_facts = [
            {"path": original.name, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
            for original, _artifact, raw, _is_archive in chosen
        ]
        tx_raw = self._read_regular(self._migration_tx_path, self._MAX_TRANSACTION_BYTES, missing=True)
        if tx_raw is None:
            prepared_store_id = str(uuid.uuid4())
            target = self.path.parent / self._v3_entries_name(prepared_store_id)
            tx = self._new_migration_tx(prepared_store_id, target.name, source_facts)
            self._atomic_json(self._migration_tx_path, tx, self._MAX_TRANSACTION_BYTES)
        else:
            self._private_regular(self._migration_tx_path)
            tx = self._normalize_migration_tx(self._parse(tx_raw, "submission_store_migration_conflict"))
            prepared_store_id = str(tx.get("store_id") or "")
            fallback_name = self.entries_dir.name
            target = self._safe_preparation_path_for_tx(tx, fallback_name)
            if tx.get("phase") == "committed":
                raise CodecError("submission_store_migration_conflict", "committed final migration tree is preserved without a manifest")
            if (
                tx.get("generation") != 1
                or not self._same_store_path(str(tx.get("base_path") or ""), self._store_namespace())
                or tx.get("sources") != source_facts
            ):
                prepared_store_id, target = self._rebase_changed_transaction(tx, fallback_name)
                tx = self._new_migration_tx(prepared_store_id, target.name, source_facts)
                self._atomic_json(self._migration_tx_path, tx, self._MAX_TRANSACTION_BYTES)
            elif tx.get("version") != self._MIGRATION_TX_VERSION:
                tx = self._new_migration_tx(
                    prepared_store_id, target.name, source_facts,
                    phase=str(tx.get("phase") or "preparing"),
                )
                self._atomic_json(self._migration_tx_path, tx, self._MAX_TRANSACTION_BYTES)
        self.entries_dir = target
        self._ensure_entries_dir(cleanup=False)
        prepared_manifest = {
            "schema": self._MANIFEST_SCHEMA,
            "store_id": prepared_store_id,
            "generation": 1,
            "base_path": self._store_namespace(),
            "entries_dir": self.entries_dir.name,
            "legacy_files": [],
        }
        for domain_key, entry in merged.items():
            self._write_entry(domain_key, entry, migration=True, manifest=prepared_manifest)
            self._migration_after_entry_prepare(domain_key)
        try:
            self._fsync_prepared_directories()
        except OSError as err:
            self._raise_io(err, "prepared submission directory cannot be synchronized")
        self._migration_after_entry_files()

        legacy_facts = []
        for original, artifact, raw, _is_archive in chosen:
            if original.exists():
                try:
                    info = os.lstat(original)
                    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid():
                        raise CodecError("unsafe_submission_store", "legacy migration source is not an owned regular file")
                    if self._read_regular(original, self._MAX_LEGACY_BYTES, missing=False) != raw:
                        raise CodecError("submission_store_migration_conflict", "legacy source changed before atomic switch")
                    os.chmod(original, 0o600)
                    fd, temp = tempfile.mkstemp(prefix=self._temp_prefix("legacy-migration"), dir=str(self.path.parent))
                    try:
                        with os.fdopen(fd, "wb") as handle:
                            handle.write(raw)
                            handle.flush()
                            os.fsync(handle.fileno())
                        os.chmod(temp, 0o600)
                        os.link(temp, artifact)
                        self._fsync_dir(self.path.parent)
                        self._migration_after_legacy_preserve(artifact)
                    finally:
                        try:
                            os.unlink(temp)
                        except FileNotFoundError:
                            pass
                except FileExistsError:
                    artifact_info = os.lstat(artifact)
                    if (
                        not stat.S_ISREG(artifact_info.st_mode) or stat.S_ISLNK(artifact_info.st_mode)
                        or artifact_info.st_uid != os.geteuid()
                    ):
                        raise CodecError("unsafe_submission_store", "legacy artifact is not an owned private regular file")
                    existing = self._read_regular(artifact, self._MAX_LEGACY_BYTES, missing=False)
                    if existing != raw or artifact_info.st_nlink != 1 or (artifact_info.st_mode & 0o077):
                        # The canonical source won.  Recreate changed bytes,
                        # unsafe link count, or an owned mode mismatch atomically.
                        self._atomic_bytes(artifact, raw, self._MAX_LEGACY_BYTES)
                except CodecError:
                    raise
                except OSError as err:
                    self._raise_io(err, "legacy aggregate cannot be preserved during migration")
            elif not artifact.exists():
                raise CodecError("missing_submission_entry", "legacy migration source disappeared before commit")
            legacy_facts.append({"path": artifact.name, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})

        self._migration_after_legacy_rename()
        for original, _artifact, raw, _is_archive in chosen:
            if original.exists() and self._read_regular(original, self._MAX_LEGACY_BYTES, missing=False) != raw:
                raise CodecError("submission_store_migration_conflict", "legacy source changed before atomic switch")
        prepared_manifest["legacy_files"] = legacy_facts
        self._atomic_json(
            self._migration_tx_path,
            self._new_migration_tx(prepared_store_id, target.name, source_facts, phase="cutover_pending"),
            self._MAX_TRANSACTION_BYTES,
        )
        self._atomic_json(self.path, prepared_manifest, self._MAX_MANIFEST_BYTES)
        self._atomic_json(
            self._migration_tx_path,
            self._new_migration_tx(prepared_store_id, target.name, source_facts, phase="committed"),
            self._MAX_TRANSACTION_BYTES,
        )
        self._migration_after_manifest()
        return prepared_manifest

    def _read_entry_unlocked(self, domain_key: str, *, manifest: dict | None = None) -> dict | None:
        manifest = manifest or self._read_manifest() or self._ensure_manifest()
        path = self._entry_path(domain_key)
        index_path = self._index_path(domain_key)
        expected_index = self._entry_binding(domain_key, path, manifest)
        index_limit = self._index_limit(expected_index)
        index_raw = self._read_regular(index_path, index_limit, missing=True)
        raw = self._read_regular(path, self._MAX_ENTRY_FILE_BYTES, missing=True)
        if raw is None:
            if index_raw is not None:
                raise CodecError("missing_submission_entry", f"exact submission file is missing: {path.name}")
            return None
        self._private_regular(path)
        doc = self._parse(raw, "corrupt_submission_entry")
        expected_keys = {"schema", "domain_key", "entry", "store_id", "generation", "base_path", "entry_path", "shard"}
        if not isinstance(doc, dict) or set(doc) != expected_keys or doc.get("schema") != self._ENTRY_SCHEMA:
            raise CodecError("corrupt_submission_entry", "submission entry envelope is corrupt")
        if any(doc.get(field) != expected_index[field] for field in ("store_id", "generation", "base_path", "entry_path", "shard")):
            raise CodecError("submission_entry_namespace_mismatch", "submission entry belongs to a foreign store or path")
        if doc.get("domain_key") != domain_key:
            raise CodecError("submission_entry_identity_mismatch", "submission entry does not bind its exact domain key")
        checked = self._validate_entry(doc["entry"])
        if index_raw is None:
            # The entry is already fully bound and authoritative.  A crash may
            # have occurred between its publication and membership index;
            # recover that exact index under the caller's store lock.
            self._safe_dir(index_path.parent)
            self._atomic_json(index_path, expected_index, index_limit)
            return checked
        self._private_regular(index_path)
        index = self._parse(index_raw, "corrupt_submission_entry_index")
        if index != expected_index:
            raise CodecError("submission_entry_index_mismatch", "submission membership index has a foreign or changed binding")
        return checked

    def _mutation_revision(self) -> int:
        raw = self._read_regular(self._revision_path, self._MAX_REVISION_BYTES, missing=True)
        if raw is None:
            return 0
        self._private_regular(self._revision_path)
        doc = self._parse(raw, "corrupt_submission_store_revision")
        if not isinstance(doc, dict) or set(doc) != {"revision"}:
            raise CodecError("corrupt_submission_store_revision", "submission mutation revision is corrupt")
        revision = doc["revision"]
        if not isinstance(revision, int) or isinstance(revision, bool) or revision < 0:
            raise CodecError("corrupt_submission_store_revision", "submission mutation revision is invalid")
        return revision

    def _advance_mutation_revision(self) -> int:
        revision = self._mutation_revision() + 1
        self._atomic_json(self._revision_path, {"revision": revision}, self._MAX_REVISION_BYTES)
        return revision

    @staticmethod
    def _cursor_scope_digest(owner: str, supervisor_id: str, environment: str) -> str:
        scope = json.dumps([owner, supervisor_id, environment], separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(scope).hexdigest()

    def _encode_page_cursor(self, token: str, manifest: dict, revision: int, *, owner: str, supervisor_id: str, environment: str) -> str:
        raw = json.dumps({
            "store_id": manifest["store_id"], "generation": manifest["generation"],
            "scope_digest": self._cursor_scope_digest(owner, supervisor_id, environment),
            "revision": revision, "token": token,
        }, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")

    def _decode_page_cursor(self, cursor: str, manifest: dict, *, owner: str, supervisor_id: str, environment: str) -> tuple[str, int | None]:
        if not cursor:
            return "", None
        if len(cursor.encode("utf-8")) > self._MAX_CURSOR_BYTES:
            raise CodecError("invalid_submission_page", "submission page cursor exceeds its bound")
        try:
            padded = cursor + "=" * (-len(cursor) % 4)
            raw = base64.b64decode(padded, altchars=b"-_", validate=True)
            doc = self._parse(raw, "invalid_submission_page")
        except (ValueError, UnicodeError, CodecError):
            raise CodecError("invalid_submission_page", "submission page cursor is invalid") from None
        if not isinstance(doc, dict) or set(doc) != {
            "store_id", "generation", "scope_digest", "revision", "token",
        }:
            raise CodecError("invalid_submission_page", "submission page cursor fields are invalid")
        if doc.get("store_id") != manifest["store_id"] or doc.get("generation") != manifest["generation"]:
            raise CodecError("submission_store_snapshot_changed", "submission page belongs to another store generation")
        wanted_scope = self._cursor_scope_digest(owner, supervisor_id, environment)
        if doc.get("scope_digest") != wanted_scope:
            raise CodecError("submission_store_snapshot_changed", "submission page belongs to another authorization scope")
        revision = doc.get("revision")
        if not isinstance(revision, int) or isinstance(revision, bool) or revision < 0:
            raise CodecError("invalid_submission_page", "submission page revision is invalid")
        return self._validate_page_token(doc.get("token")), revision

    @staticmethod
    def _validate_page_token(token: object) -> str:
        if not isinstance(token, str):
            raise CodecError("invalid_submission_page", "submission page token is invalid")
        if not token:
            return token
        parts = token.split("/")
        if not (
            len(parts) == 2 and len(parts[0]) == 2
            and all(ch in "0123456789abcdef" for ch in parts[0])
            and len(parts[1]) == 69 and parts[1].endswith(".json")
            and all(ch in "0123456789abcdef" for ch in parts[1][:-5])
        ):
            raise CodecError("invalid_submission_page", "submission page token is invalid")
        return token

    @staticmethod
    def _index_limit(binding: dict) -> int:
        # Exact canonical bytes plus a safety byte, derived from the actual
        # maximum key and namespace binding rather than a fixed 2048 ceiling.
        return len(json.dumps(binding, sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8")) + 1

    def _entry_binding(self, domain_key: str, path: Path, manifest: dict) -> dict:
        return {
            **self._manifest_binding(manifest),
            "schema": self._ENTRY_SCHEMA,
            "domain_key": domain_key,
            "entry_path": str(Path(manifest["base_path"]).with_name(self.entries_dir.name) / path.parent.name / path.name),
            "shard": path.parent.name,
        }

    def authority_present(self) -> bool:
        """Probe v1/v2 and recovery authority without creating or migrating it."""
        if self._read_regular(self.path, self._MAX_LEGACY_BYTES, missing=True) is not None:
            return True
        if self._read_regular(self.archive_path, self._MAX_ARCHIVE_LEGACY_BYTES, missing=True) is not None:
            return True
        if self._read_regular(self._legacy_path, self._MAX_LEGACY_BYTES, missing=True) is not None:
            raise CodecError("submission_store_migration_incomplete", "canonical authority is absent but a legacy recovery source exists")
        if self._read_regular(self._legacy_archive_path, self._MAX_LEGACY_BYTES, missing=True) is not None:
            raise CodecError("submission_store_migration_incomplete", "canonical authority is absent but legacy archive recovery exists")
        if self._read_regular(self._migration_tx_path, self._MAX_TRANSACTION_BYTES, missing=True) is not None:
            raise CodecError("submission_store_migration_incomplete", "submission migration transaction is incomplete")
        return False

    def migrate(self) -> dict:
        """Offline quiesced cutover command; returns the complete committed manifest."""
        with _submission_store_lock(self.path):
            return self._ensure_manifest()

    def inspect_entry_unlocked(self, domain_key: str) -> dict | None:
        """Read one recognized exact entry without creating or migrating storage."""
        domain_key = str(domain_key)
        self._key_bytes(domain_key)
        raw_authority = self._read_regular(self.path, self._MAX_LEGACY_BYTES, missing=True)
        raw_archive = self._read_regular(self.archive_path, self._MAX_ARCHIVE_LEGACY_BYTES, missing=True)
        if raw_authority is None:
            if raw_archive is not None:
                self._private_regular(self.archive_path)
                entries = self._validate_aggregate(raw_archive, archive=True)
                entry = entries.get(domain_key)
                return dict(entry) if isinstance(entry, dict) else None
            self.authority_present()
            return None
        authority = self._parse(raw_authority, "corrupt_submission_store")
        if isinstance(authority, dict) and set(authority) == {"entries"}:
            try:
                info = os.lstat(self.path)
            except OSError:
                raise CodecError("unreadable_submission_store", "legacy submission store cannot be inspected") from None
            if info.st_uid != os.geteuid():
                raise CodecError("unsafe_submission_store", "legacy migration source is owned by a foreign identity")
            entries = self._validate_aggregate(raw_authority)
            if raw_archive is not None:
                self._private_regular(self.archive_path)
                archived = self._validate_aggregate(raw_archive, archive=True)
                for key, tombstone in archived.items():
                    live = entries.get(key)
                    if live is None or live == tombstone:
                        entries[key] = tombstone
                    elif not self._compatible_rejected_records(live, tombstone):
                        raise CodecError("submission_store_migration_conflict", "live and archived legacy identity conflict")
            entry = entries.get(domain_key)
            return dict(entry) if isinstance(entry, dict) else None
        self._private_regular(self.path)
        if not isinstance(authority, dict):
            raise CodecError("corrupt_submission_store_manifest", "submission store manifest is corrupt")
        if len(raw_authority) > self._MAX_MANIFEST_BYTES:
            raise CodecError("corrupt_submission_store_manifest", "submission store manifest exceeds its byte bound")
        schema = authority.get("schema")
        if schema not in (self._LEGACY_MANIFEST_SCHEMA, self._MANIFEST_SCHEMA):
            code = "submission_store_schema_migration_required" if schema != self._MANIFEST_SCHEMA else "corrupt_submission_store_manifest"
            raise CodecError(code, "submission store manifest is unsupported or corrupt")
        entries_name = authority.get("entries_dir")
        if not isinstance(entries_name, str) or not entries_name or Path(entries_name).name != entries_name:
            raise CodecError("corrupt_submission_store_manifest", "submission entry directory is unsafe")
        bound_v2 = False
        if schema == self._LEGACY_MANIFEST_SCHEMA:
            original_shape = {"schema", "generation", "entries_dir", "legacy_files"}
            bound_shape = {"schema", "store_id", "generation", "base_path", "entries_dir", "legacy_files"}
            if set(authority) not in (original_shape, bound_shape) or authority.get("generation") != 1:
                raise CodecError("corrupt_submission_store_manifest", "legacy submission manifest is unsupported")
            bound_v2 = set(authority) == bound_shape
            if bound_v2:
                self._validate_manifest_binding(authority)
            else:
                self._validate_manifest_legacy_facts(authority)
        else:
            expected = {"schema", "store_id", "generation", "base_path", "entries_dir", "legacy_files"}
            if set(authority) != expected:
                raise CodecError("corrupt_submission_store_manifest", "submission store manifest is corrupt")
            self._validate_manifest_binding(authority)

        root = self.path.with_name(entries_name)
        self._safe_dir_info(root)
        if schema == self._MANIFEST_SCHEMA:
            self._safe_dir_info(root / "index")
        name = self._entry_name(domain_key)
        shard_name = name[:2]
        entry_path = root / shard_name / name
        index_root = root / "index"
        if os.path.lexists(entry_path.parent):
            self._safe_dir_info(entry_path.parent)
        entry_exists = os.path.lexists(entry_path)
        index_path = index_root / shard_name / (name[:-5] + ".idx")
        if os.path.lexists(index_path.parent):
            self._safe_dir_info(index_path.parent)
        index_exists = os.path.lexists(index_path)
        if not entry_exists:
            if index_exists:
                raise CodecError("missing_submission_entry", f"exact submission file is missing: {name}")
            return None
        self._private_regular(entry_path)
        raw_entry = self._read_regular(entry_path, self._MAX_ENTRY_FILE_BYTES, missing=False) or b""
        envelope = self._parse(raw_entry, "corrupt_submission_entry")
        bound_shape = schema == self._MANIFEST_SCHEMA or bound_v2
        expected_keys = (
            {"schema", "domain_key", "entry", "store_id", "generation", "base_path", "entry_path", "shard"}
            if bound_shape else {"schema", "domain_key", "entry"}
        )
        if not isinstance(envelope, dict) or set(envelope) != expected_keys or envelope.get("schema") != self._ENTRY_SCHEMA:
            raise CodecError("corrupt_submission_entry", "submission entry envelope is corrupt")
        if envelope.get("domain_key") != domain_key:
            raise CodecError("submission_entry_identity_mismatch", "submission entry does not bind its exact domain key")
        if bound_shape:
            expected_path = Path(authority["base_path"]).with_name(entries_name) / shard_name / name
            expected_binding = {
                "store_id": authority["store_id"], "generation": authority["generation"],
                "base_path": authority["base_path"], "entry_path": str(expected_path), "shard": shard_name,
            }
            if any(envelope.get(field) != expected_binding[field] for field in expected_binding):
                raise CodecError("submission_entry_namespace_mismatch", "submission entry belongs to a foreign store or path")
            if schema == self._MANIFEST_SCHEMA:
                if not index_exists:
                    raise CodecError("corrupt_submission_entry_index", "exact submission membership index is missing")
                index_limit = self._index_limit({"schema": self._ENTRY_SCHEMA, "domain_key": domain_key, **expected_binding})
                raw_index = self._read_regular(index_path, index_limit, missing=False) or b""
                self._private_regular(index_path)
                index = self._parse(raw_index, "corrupt_submission_entry_index")
                wanted_index = {"schema": self._ENTRY_SCHEMA, "domain_key": domain_key, **expected_binding}
                if index != wanted_index:
                    raise CodecError("submission_entry_index_mismatch", "submission membership index has a foreign or changed binding")
        return self._validate_entry(envelope.get("entry"))

    def inspect_entry(self, domain_key: str) -> dict | None:
        """Public no-migration exact-entry inspection for admission pre-CAS proof."""
        return self.inspect_entry_unlocked(domain_key)

    def get_unlocked(self, domain_key: str) -> dict | None:
        self._ensure_manifest()
        return self._read_entry_unlocked(str(domain_key))

    def get(self, domain_key: str) -> dict | None:
        with _submission_store_lock(self.path):
            return self.get_unlocked(domain_key)

    def _write_entry(self, domain_key: str, entry: dict, *, migration: bool = False, manifest: dict | None = None) -> None:
        self._ensure_entries_dir(cleanup=not migration)
        self._ensure_shard(domain_key)
        checked = self._validate_entry(dict(entry))
        active_manifest = manifest
        if active_manifest is None:
            active_manifest = self._read_manifest() or self._ensure_manifest()
        path = self._entry_path(domain_key)
        index_path = self._index_path(domain_key)
        self._safe_dir(index_path.parent, cleanup=not migration)
        existing = None
        try:
            existing = self._read_entry_unlocked(domain_key, manifest=active_manifest)
        except CodecError as err:
            if err.code not in ("submission_entry_index_mismatch", "corrupt_submission_entry", "missing_submission_entry"):
                raise
            if migration and path.exists():
                raise
        if existing is not None:
            if existing == checked:
                return
            if migration:
                raise CodecError("submission_store_migration_conflict", "per-entry migration conflicts with exact persisted state")
        binding = self._entry_binding(domain_key, path, active_manifest)
        envelope = {**binding, "entry": checked}
        if not migration:
            self._advance_mutation_revision()
        entry_bytes = json.dumps(checked, sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8")
        if len(entry_bytes) > self._MAX_ENTRY_BYTES:
            raise CodecError("store_capacity_exceeded", "logical submission entry exceeds its exact byte limit")
        self._atomic_json(path, envelope, self._MAX_ENTRY_FILE_BYTES, sync_parent=not migration)
        self._after_entry_write_before_index(domain_key)
        # Index membership is part of the committed transaction.  The file
        # itself must be durable before either a v3 manifest or a normal
        # admission mutation can trust that membership.
        self._atomic_json(index_path, binding, self._index_limit(binding), sync_parent=not migration, sync_file=True)
        self._after_index_write_before_cutover(domain_key)

    def _after_entry_write_before_index(self, domain_key: str) -> None:
        """Fault-injection seam after an exact entry write and before its index."""
        del domain_key

    def _after_index_write_before_cutover(self, domain_key: str) -> None:
        """Fault-injection seam after durable membership and before cutover."""
        del domain_key

    def _save(self, doc: dict, *, protect_key: str | None = None) -> None:
        del protect_key
        if not isinstance(doc, dict) or set(doc) != {"entries"} or not isinstance(doc["entries"], dict):
            raise CodecError("unknown_field", "corrupt submission store")
        with _submission_store_lock(self.path):
            self._ensure_manifest()
            for domain_key, entry in doc["entries"].items():
                self._write_entry(str(domain_key), self._validate_entry(entry))

    def _step_unlocked(self, doc: dict, domain_key: str, spec_sha256: str, event: str, **event_fields) -> dict:
        cur = doc["entries"].get(domain_key) or {"state": "not_submitted", "spec_sha256": spec_sha256, "work_id": ""}
        params = {
            "state": cur["state"], "stored_spec_sha256": cur["spec_sha256"],
            "stored_work_id": cur["work_id"], "event": event, **event_fields,
        }
        decision = decide_admission_step(params, binary=self.binary, expected_sha256=self.expected_sha256)
        updated = dict(cur)
        updated["state"] = decision["next_state"]
        updated["spec_sha256"] = cur["spec_sha256"]
        updated["work_id"] = decision["work_id"] or cur["work_id"]
        if decision["next_state"] in ("rejected", "indeterminate") and decision.get("error_code"):
            updated["error_code"] = str(decision["error_code"])
        elif decision["next_state"] == "admitted":
            updated.pop("error_code", None)
        doc["entries"][domain_key] = updated
        return decision

    @staticmethod
    def _attach_refusal_meta(entry: dict, meta: dict | None) -> None:
        if not isinstance(meta, dict):
            return
        for key in ("owner", "supervisor_id", "environment", "worker", "idempotency_key", "caller_fingerprint"):
            value = str(meta.get(key) or "").strip()
            if value and not entry.get(key):
                entry[key] = value
        deadline = meta.get("deadline_epoch_s")
        if isinstance(deadline, int) and not isinstance(deadline, bool) and deadline > 0 and not entry.get("deadline_epoch_s"):
            entry["deadline_epoch_s"] = deadline

    def _existing_rejection_reply(self, cur: dict, incoming_spec_sha256: str, refusal_meta: dict | None) -> dict:
        """Preserve the installed terminal-replay precedence without mutation."""
        incoming_fp = str((refusal_meta or {}).get("caller_fingerprint") or "").strip()
        stored_fp = str(cur.get("caller_fingerprint") or "").strip()
        stored_sha = str(cur.get("spec_sha256") or "").strip()
        wanted_sha = str(incoming_spec_sha256 or "").strip()
        if stored_fp and incoming_fp and stored_fp != incoming_fp:
            error_code = "spec_digest_mismatch"
        elif stored_fp and incoming_fp:
            error_code = str(cur.get("error_code") or "commissioning_refused")
        elif not stored_fp and stored_sha and wanted_sha and stored_sha != wanted_sha:
            error_code = "spec_digest_mismatch"
        else:
            error_code = str(cur.get("error_code") or "commissioning_refused")
        return {
            "next_state": "rejected",
            "action": "reject",
            "error_code": error_code,
            "work_id": "",
            "allow_new_execution": False,
            "preserved_existing": True,
        }

    def step(self, domain_key: str, spec_sha256: str, event: str, *, exact_identity: dict | None = None, allow_legacy_upgrade: bool = False, **event_fields) -> dict:
        domain_key = str(domain_key)
        with _submission_store_lock(self.path):
            self._ensure_manifest()
            current = self._read_entry_unlocked(domain_key)
            if current is not None and current.get("state") == "rejected":
                return self._existing_rejection_reply(current, spec_sha256, exact_identity)
            if exact_identity is not None:
                if not isinstance(exact_identity, dict) or current is None:
                    raise CodecError("incomplete_admission_binding" if isinstance(exact_identity, dict) else "incomplete_admission_binding", "exact submission entry is missing")
                expected = {
                    "spec_sha256": str(spec_sha256), "idempotency_key": str(exact_identity.get("idempotency_key") or "").strip(),
                    "owner": str(exact_identity.get("owner") or "").strip(), "worker": str(exact_identity.get("worker") or "").strip(),
                    "supervisor_id": str(exact_identity.get("supervisor_id") or "").strip(), "environment": str(exact_identity.get("environment") or "").strip(),
                }
                if any(not value for value in expected.values()):
                    raise CodecError("incomplete_admission_binding", "exact admission identity is incomplete")
                for field, wanted in expected.items():
                    stored = str(current.get(field) or "").strip()
                    if stored and stored != wanted:
                        raise CodecError(field + "_mismatch", "stored admission identity is foreign")
                    if not stored and (not allow_legacy_upgrade or current.get("state") != "transport_queued"):
                        raise CodecError("incomplete_admission_binding", "stored admission identity is incomplete")
                if allow_legacy_upgrade:
                    current = dict(current)
                    for field, wanted in expected.items():
                        if not current.get(field) and field != "spec_sha256":
                            current[field] = wanted
            doc = {"entries": {domain_key: current} if current is not None else {}}
            before = json.dumps(current, sort_keys=True, separators=(",", ":"))
            decision = self._step_unlocked(doc, domain_key, spec_sha256, event, **event_fields)
            updated = doc["entries"][domain_key]
            if before != json.dumps(updated, sort_keys=True, separators=(",", ":")):
                self._write_entry(domain_key, updated)
            return decision

    def try_begin_submit(self, domain_key: str, spec_sha256: str, *, submission_meta: dict | None = None) -> dict:
        domain_key = str(domain_key)
        with _submission_store_lock(self.path):
            self._ensure_manifest()
            current = self._read_entry_unlocked(domain_key)
            if isinstance(current, dict) and current.get("state") == "rejected":
                return self._existing_rejection_reply(current, spec_sha256, submission_meta)
            doc = {"entries": {domain_key: current} if current is not None else {}}
            decision = self._step_unlocked(doc, domain_key, spec_sha256, "submit_retry", incoming_spec_sha256=spec_sha256)
            if decision["action"] == "allow_initial_submit":
                self._step_unlocked(doc, domain_key, spec_sha256, "queue_enqueued")
                self._attach_refusal_meta(doc["entries"][domain_key], submission_meta)
            self._write_entry(domain_key, doc["entries"][domain_key])
            return decision

    def check_confirmed_work_id(self, domain_key: str, spec_sha256: str, idempotency_key: str, work_id: str, *, owner: str = "", worker: str = "", supervisor_id: str = "", environment: str = "") -> dict:
        domain_key, wid, idem, sha = str(domain_key or "").strip(), str(work_id or "").strip(), str(idempotency_key or "").strip(), str(spec_sha256 or "").strip()
        owner, worker, supervisor_id, environment = (str(value or "").strip() for value in (owner, worker, supervisor_id, environment))
        if not wid or not idem or len(sha) != 64 or not domain_key.endswith(":" + str(len(idem)) + ":" + idem):
            return {"ok": False, "created": False, "refusal": "incomplete_admission_binding"}
        with _submission_store_lock(self.path):
            self._ensure_manifest()
            entry = self._read_entry_unlocked(domain_key)
            if not isinstance(entry, dict):
                return {"ok": False, "created": False, "refusal": "missing_submission_entry"}
            if str(entry.get("state") or "") != "admitted":
                return {"ok": False, "created": False, "refusal": "submission_not_admitted"}
            if str(entry.get("spec_sha256") or "").strip() != sha:
                return {"ok": False, "created": False, "refusal": "spec_digest_mismatch"}
            stored_idem = str(entry.get("idempotency_key") or "").strip()
            if stored_idem and stored_idem != idem:
                return {"ok": False, "created": False, "refusal": "idempotency_key_mismatch"}
            stored_wid = str(entry.get("work_id") or "").strip()
            if stored_wid and stored_wid != wid:
                return {"ok": False, "created": False, "refusal": "work_id_conflict"}
            for field, wanted in (("owner", owner), ("worker", worker), ("supervisor_id", supervisor_id), ("environment", environment)):
                stored = str(entry.get(field) or "").strip()
                if wanted and stored and stored != str(wanted).strip():
                    return {"ok": False, "created": False, "refusal": field + "_mismatch"}
            needs = any(str(wanted or "").strip() and not str(entry.get(field) or "").strip() for field, wanted in (("owner", owner), ("worker", worker), ("supervisor_id", supervisor_id), ("environment", environment)))
            return {"ok": True, "created": not stored_wid or stored_idem != idem or needs, "refusal": ""}

    def bind_confirmed_work_id(self, domain_key: str, spec_sha256: str, idempotency_key: str, work_id: str, *, owner: str = "", worker: str = "", supervisor_id: str = "", environment: str = "") -> dict:
        # Normalize exactly once and use the same values for this single locked
        # CAS and commit.  No preflight values can drift before publication.
        domain_key, wid, idem, sha = (str(value or "").strip() for value in (domain_key, work_id, idempotency_key, spec_sha256))
        owner, worker, supervisor_id, environment = (str(value or "").strip() for value in (owner, worker, supervisor_id, environment))
        if not wid or not idem or len(sha) != 64 or not domain_key.endswith(":" + str(len(idem)) + ":" + idem):
            return {"ok": False, "created": False, "refusal": "incomplete_admission_binding"}
        with _submission_store_lock(self.path):
            self._ensure_manifest()
            entry = self._read_entry_unlocked(domain_key)
            if not isinstance(entry, dict) or entry.get("state") != "admitted":
                return {"ok": False, "created": False, "refusal": "missing_submission_entry" if entry is None else "submission_not_admitted"}
            if str(entry.get("spec_sha256") or "").strip() != sha:
                return {"ok": False, "created": False, "refusal": "spec_digest_mismatch"}
            stored_idem = str(entry.get("idempotency_key") or "").strip()
            stored_wid = str(entry.get("work_id") or "").strip()
            if stored_idem and stored_idem != idem:
                return {"ok": False, "created": False, "refusal": "idempotency_key_mismatch"}
            if stored_wid and stored_wid != wid:
                return {"ok": False, "created": False, "refusal": "work_id_conflict"}
            updated = dict(entry)
            for field, wanted in (("owner", owner), ("worker", worker), ("supervisor_id", supervisor_id), ("environment", environment)):
                stored = str(entry.get(field) or "").strip()
                if wanted and stored and stored != str(wanted).strip():
                    return {"ok": False, "created": False, "refusal": field + "_mismatch"}
                if wanted:
                    updated[field] = str(wanted).strip()
            updated["work_id"], updated["idempotency_key"] = wid, idem
            if updated != entry:
                self._write_entry(domain_key, updated)
            return {"ok": True, "created": not stored_wid, "refusal": ""}

    def mark_refusal_settled(self, domain_key: str, spec_sha256: str, idempotency_key: str, settlement_ack: str, *, error_code: str = "") -> bool:
        idem = str(idempotency_key or "").strip()
        ack = str(settlement_ack or "").strip()
        expected_ack = "rejected:" + idem
        if not idem or ack != expected_ack:
            return False
        domain_key = str(domain_key)
        with _submission_store_lock(self.path):
            self._ensure_manifest()
            entry = self._read_entry_unlocked(domain_key)
            if not isinstance(entry, dict) or entry.get("state") != "rejected":
                return False
            if str(entry.get("spec_sha256") or "").strip() != str(spec_sha256 or "").strip():
                return False
            stored_idem = str(entry.get("idempotency_key") or "").strip()
            if stored_idem and stored_idem != idem:
                return False
            stored_code = str(entry.get("error_code") or "").strip()
            normalized_code = stored_code or "rejected"
            requested_code = str(error_code or "").strip() or normalized_code
            if normalized_code != requested_code:
                return False
            stored_ack = str(entry.get("settlement_ack") or "").strip()
            if stored_ack:
                if stored_ack != expected_ack:
                    raise CodecError("settlement_ack_conflict", "different immutable settlement acknowledgement is pending conflict")
                return True
            updated = dict(entry)
            updated["idempotency_key"] = idem
            updated["error_code"] = normalized_code
            updated["settlement_ack"] = ack
            updated["settled_at_epoch_s"] = int(time.time())
            self._write_entry(domain_key, updated)
            return True

    def record_local_pre_send_refusal(self, domain_key: str, spec_sha256: str, error_code: str, *, refusal_meta: dict | None = None) -> dict:
        domain_key = str(domain_key)
        with _submission_store_lock(self.path):
            self._ensure_manifest()
            current = self._read_entry_unlocked(domain_key)
            if isinstance(current, dict) and current.get("state") != "not_submitted":
                if current.get("state") == "rejected":
                    return self._existing_rejection_reply(current, spec_sha256, refusal_meta)
                return dict(decide_admission_step({
                    "state": current["state"], "stored_spec_sha256": current["spec_sha256"],
                    "stored_work_id": current["work_id"], "event": "local_pre_send_rejected", "error_code": error_code,
                }, binary=self.binary, expected_sha256=self.expected_sha256), preserved_existing=True)
            doc = {"entries": {domain_key: current} if current is not None else {}}
            decision = self._step_unlocked(doc, domain_key, spec_sha256, "local_pre_send_rejected", error_code=error_code)
            self._attach_refusal_meta(doc["entries"][domain_key], refusal_meta)
            self._write_entry(domain_key, doc["entries"][domain_key])
            return decision

    def try_commission_and_begin_submit(self, domain_key: str, spec_sha256: str, commission_check_fn, *, refusal_meta: dict | None = None) -> dict:
        domain_key = str(domain_key)
        with _submission_store_lock(self.path):
            self._ensure_manifest()
            current = self._read_entry_unlocked(domain_key)
            if isinstance(current, dict) and current.get("state") == "rejected":
                return self._existing_rejection_reply(current, spec_sha256, refusal_meta)
            doc = {"entries": {domain_key: current} if current is not None else {}}
            pre = self._step_unlocked(doc, domain_key, spec_sha256, "submit_retry", incoming_spec_sha256=spec_sha256)
            if pre["action"] != "allow_initial_submit":
                updated = doc["entries"][domain_key]
                if current is None or updated != current:
                    self._write_entry(domain_key, updated)
                return pre
            commission = commission_check_fn()
            if not commission.get("eligible"):
                decision = self._step_unlocked(doc, domain_key, spec_sha256, "local_pre_send_rejected", error_code=str(commission.get("error_code") or "commissioning_refused"))
                self._attach_refusal_meta(doc["entries"][domain_key], refusal_meta)
                self._write_entry(domain_key, doc["entries"][domain_key])
                return decision
            self._step_unlocked(doc, domain_key, spec_sha256, "queue_enqueued")
            self._attach_refusal_meta(doc["entries"][domain_key], refusal_meta)
            self._write_entry(domain_key, doc["entries"][domain_key])
            return pre

    def _legacy_mutating_list_authorized_refusal_page(self, *, owner: str, supervisor_id: str, environment: str = "", cursor: str = "", page_size: int = 256, _already_locked: bool = False) -> dict:
        """Compatibility implementation retained for differential reference; not called by read/status paths."""
        own, sup = str(owner or "").strip(), str(supervisor_id or "").strip()
        env = str(environment or "").strip()
        if not own or not sup:
            return {"by_worker": {}, "next_cursor": "", "truncated": False}
        if not isinstance(page_size, int) or isinstance(page_size, bool) or not 1 <= page_size <= self._MAX_PAGE_FILES:
            raise CodecError("invalid_submission_page", "submission page size is invalid")
        lock_context = contextlib.nullcontext() if _already_locked else _submission_store_lock(self.path)
        with lock_context:
            manifest = self._ensure_manifest()
            start, fence_revision = self._decode_page_cursor(
                str(cursor or ""), manifest, owner=own, supervisor_id=sup, environment=env,
            )
            revision = self._mutation_revision()
            if fence_revision is not None and fence_revision != revision:
                raise CodecError("submission_store_snapshot_changed", "submission store changed between snapshot pages")
            index_root = self.entries_dir / "index"
            root_info = os.lstat(index_root)
            if not stat.S_ISDIR(root_info.st_mode) or stat.S_ISLNK(root_info.st_mode) or root_info.st_uid != os.geteuid():
                raise CodecError("unsafe_submission_store", "submission membership index directory is unsafe")
            self._cleanup_private_temps(index_root)
            started = time.monotonic()
            shard_names: set[str] = set()
            candidates: list[tuple[str, Path, Path]] = []
            known_bound_more = False
            examined = 0
            try:
                roots = ((index_root, "index"), (self.entries_dir, "entry"))
                for root, family in roots:
                    with os.scandir(root) as children:
                        for child in children:
                            if family == "entry" and child.name in ("index", self._revision_path.name):
                                continue
                            examined += 1
                            if not (len(child.name) == 2 and all(ch in "0123456789abcdef" for ch in child.name)):
                                raise CodecError("corrupt_submission_entry_index", "submission membership index has an invalid shard")
                            shard_names.add(child.name)
                            if examined > self._MAX_PAGE_FILES or time.monotonic() - started >= self._MAX_SCAN_SECONDS:
                                raise CodecError("submission_store_scan_bound", "submission index root scan exceeded its bound")
                start_shard = start[:2] if start else ""
                for shard_name in sorted(shard_names):
                    if start_shard and shard_name < start_shard:
                        continue
                    shard_tokens: set[str] = set()
                    for family, suffix, shard_path in (
                        ("index", ".idx", index_root / shard_name),
                        ("entry", ".json", self.entries_dir / shard_name),
                    ):
                        try:
                            info = os.lstat(shard_path)
                        except FileNotFoundError:
                            continue
                        if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode) or info.st_uid != os.geteuid():
                            raise CodecError("unsafe_submission_store", "submission membership shard is unsafe")
                        self._cleanup_private_temps(shard_path)
                        with os.scandir(shard_path) as files:
                            for item in files:
                                examined += 1
                                if examined > self._MAX_PAGE_SCAN_FILES:
                                    raise CodecError("submission_store_scan_bound", "submission page file scan exceeded its bound")
                                stem_len = 64
                                if not (len(item.name) == stem_len + len(suffix) and item.name.endswith(suffix) and all(ch in "0123456789abcdef" for ch in item.name[:-len(suffix)])):
                                    raise CodecError("corrupt_submission_entry_index", "submission membership has an invalid " + family + " candidate")
                                shard_tokens.add(shard_name + "/" + (item.name[:-len(suffix)] + ".json"))
                    ordered = sorted(token for token in shard_tokens if token > start)
                    consumed = 0
                    if len(shard_tokens) > self._MAX_HOT_SHARD_ENTRIES:
                        consumed = sum(token <= start for token in shard_tokens)
                        if consumed >= self._MAX_HOT_SHARD_ENTRIES:
                            raise CodecError("submission_store_scan_bound", "submission hot shard exceeds its known 8192-entry page limit")
                        allowance = self._MAX_HOT_SHARD_ENTRIES - consumed
                        if len(ordered) > allowance:
                            known_bound_more = True
                            ordered = ordered[:allowance]
                    needed = max(0, page_size + 1 - len(candidates))
                    for token in ordered[:needed]:
                        entry_name = token.split("/", 1)[1]
                        candidates.append((token, self.entries_dir / shard_name / entry_name, index_root / shard_name / (entry_name[:-5] + ".idx")))
                    if len(candidates) > page_size or known_bound_more:
                        break
            except OSError:
                raise CodecError("unreadable_submission_store", "submission directory cannot be enumerated safely") from None
            selected = candidates[:page_size]
            has_more = len(candidates) > page_size or known_bound_more
            by_worker: dict[str, list[dict]] = {}
            retained_bytes = 0
            next_token = start
            for token, entry_path, index_path in selected:
                # Conservative accounting includes the exact index and body
                # passed through the point read plus each byte that page code
                # itself parses.  It cannot grow toward a gigabyte under an
                # 8 MiB page label.
                try:
                    entry_info = os.lstat(entry_path)
                except FileNotFoundError:
                    raw_orphan_index = self._read_regular(index_path, self._MAX_ENTRY_BYTES, missing=True)
                    if raw_orphan_index is not None:
                        orphan = self._parse(raw_orphan_index, "corrupt_submission_entry_index")
                        if isinstance(orphan, dict) and isinstance(orphan.get("domain_key"), str):
                            if index_path != self._index_path(orphan["domain_key"]):
                                raise CodecError("submission_entry_index_mismatch", "submission index candidate is under a copied or foreign path") from None
                    raise CodecError("missing_submission_entry", "exact indexed submission entry is absent") from None
                if not stat.S_ISREG(entry_info.st_mode) or stat.S_ISLNK(entry_info.st_mode):
                    raise CodecError("unsafe_submission_store", "submission entry candidate is unsafe")
                self._private_regular(entry_path)
                raw_entry = self._read_regular(entry_path, self._MAX_ENTRY_FILE_BYTES, missing=False) or b""
                envelope = self._parse(raw_entry, "corrupt_submission_entry")
                if not isinstance(envelope, dict) or not isinstance(envelope.get("domain_key"), str):
                    raise CodecError("corrupt_submission_entry", "submission entry envelope is corrupt")
                domain_key = envelope["domain_key"]
                if entry_path != self._entry_path(domain_key):
                    raise CodecError("submission_entry_namespace_mismatch", "submission entry is under a copied or foreign path")
                index_limit = 6 * self._MAX_DOMAIN_KEY_BYTES + 6 * len(manifest["base_path"].encode("utf-8")) + 2048
                raw_index = self._read_regular(index_path, index_limit, missing=True) or b""
                if raw_index:
                    self._private_regular(index_path)
                    index = self._parse(raw_index, "corrupt_submission_entry_index")
                    if not isinstance(index, dict) or index.get("domain_key") != domain_key:
                        raise CodecError("corrupt_submission_entry_index", "submission membership index is corrupt")
                    if index_path != self._index_path(domain_key) or index_path.parent.name != index.get("shard"):
                        raise CodecError("submission_entry_index_mismatch", "submission index candidate is under a copied or foreign path")
                cost = len(raw_entry) + len(raw_index)
                if retained_bytes + cost > self._MAX_PAGE_BYTES:
                    if retained_bytes == 0:
                        raise CodecError("submission_store_page_bound", "one exact submission candidate exceeds the page byte bound")
                    has_more = True
                    break
                retained_bytes += cost
                expected_binding = self._entry_binding(domain_key, entry_path, manifest)
                if raw_index and index != expected_binding:
                    raise CodecError("submission_entry_index_mismatch", "submission membership index has a foreign or changed binding")
                expected_keys = {"schema", "domain_key", "entry", "store_id", "generation", "base_path", "entry_path", "shard"}
                if not isinstance(envelope, dict) or set(envelope) != expected_keys or envelope.get("schema") != self._ENTRY_SCHEMA:
                    raise CodecError("corrupt_submission_entry", "submission entry envelope is corrupt")
                if any(envelope.get(field) != expected_binding[field] for field in ("store_id", "generation", "base_path", "entry_path", "shard")):
                    raise CodecError("submission_entry_namespace_mismatch", "submission entry belongs to a foreign store or path")
                entry = self._validate_entry(envelope["entry"])
                if not raw_index:
                    self._atomic_json(index_path, expected_binding, self._index_limit(expected_binding))
                next_token = token
                if entry.get("state") != "rejected" or entry.get("owner") != own or entry.get("supervisor_id") != sup:
                    continue
                if env and entry.get("environment") != env:
                    continue
                worker = str(entry.get("worker") or "").strip()
                if not worker:
                    continue
                item = dict(entry)
                item["domain_key"] = domain_key
                by_worker.setdefault(worker, []).append(item)
            if has_more and not selected:
                raise CodecError("submission_store_scan_bound", "submission page cannot make cursor progress")
            next_cursor = self._encode_page_cursor(
                next_token, manifest, revision, owner=own, supervisor_id=sup, environment=env,
            )
            return {"by_worker": by_worker, "next_cursor": next_cursor, "truncated": bool(has_more)}

    def _readonly_snapshot_entries(self) -> tuple[str, list[tuple[str, str, dict]]]:
        """Return exact recognized entries and a byte/tree fence without creating storage."""
        raw = self._read_regular(self.path, self._MAX_LEGACY_BYTES, missing=True)
        raw_archive = self._read_regular(self.archive_path, self._MAX_ARCHIVE_LEGACY_BYTES, missing=True)
        if raw is None and raw_archive is None:
            self.authority_present()
            return hashlib.sha256(b"missing").hexdigest(), []
        if raw is not None:
            authority = self._parse(raw, "corrupt_submission_store")
        else:
            authority = None
        if authority is not None and not (isinstance(authority, dict) and set(authority) == {"entries"}):
            manifest = authority
            if not isinstance(manifest, dict):
                raise CodecError("corrupt_submission_store_manifest", "submission store manifest is corrupt")
            schema = manifest.get("schema")
            entries_name = manifest.get("entries_dir")
            if schema not in (self._LEGACY_MANIFEST_SCHEMA, self._MANIFEST_SCHEMA) or not isinstance(entries_name, str) or not entries_name or Path(entries_name).name != entries_name:
                raise CodecError("corrupt_submission_store_manifest", "submission store manifest is unsupported")
            if schema == self._LEGACY_MANIFEST_SCHEMA:
                bound = set(manifest) == {"schema", "store_id", "generation", "base_path", "entries_dir", "legacy_files"}
                original = set(manifest) == {"schema", "generation", "entries_dir", "legacy_files"}
                if manifest.get("generation") != 1 or not (bound or original):
                    raise CodecError("corrupt_submission_store_manifest", "legacy submission manifest is unsupported")
                self._validate_manifest_binding(manifest) if bound else self._validate_manifest_legacy_facts(manifest)
            else:
                if set(manifest) != {"schema", "store_id", "generation", "base_path", "entries_dir", "legacy_files"}:
                    raise CodecError("corrupt_submission_store_manifest", "submission store manifest is corrupt")
                self._validate_manifest_binding(manifest)
            root = self.path.with_name(entries_name)
            self._safe_dir_info(root)
            roots = [root]
            if schema == self._MANIFEST_SCHEMA:
                self._safe_dir_info(root / "index")
            candidates: list[tuple[str, Path]] = []
            examined = 0
            started = time.monotonic()
            with os.scandir(root) as children:
                shards = sorted(child.name for child in children if child.name not in ("index", self._revision_path.name))
            for shard in shards:
                examined += 1
                if not (len(shard) == 2 and all(ch in "0123456789abcdef" for ch in shard)):
                    raise CodecError("corrupt_submission_entry_index", "submission entry root has an invalid shard")
                shard_path = root / shard
                self._safe_dir_info(shard_path)
                with os.scandir(shard_path) as files:
                    names = sorted(item.name for item in files)
                for name in names:
                    examined += 1
                    if examined > self._MAX_PAGE_SCAN_FILES or time.monotonic() - started >= self._MAX_SCAN_SECONDS:
                        raise CodecError("submission_store_scan_bound", "submission page file scan exceeded its bound")
                    if not (len(name) == 69 and name.endswith(".json") and all(ch in "0123456789abcdef" for ch in name[:-5])):
                        raise CodecError("corrupt_submission_entry", "submission shard has an invalid entry candidate")
                    candidates.append((shard + "/" + name, shard_path / name))
            index_tokens: list[str] = []
            if schema == self._MANIFEST_SCHEMA:
                index_root = root / "index"
                with os.scandir(index_root) as children:
                    index_shards = sorted(child.name for child in children)
                for shard in index_shards:
                    examined += 1
                    if not (len(shard) == 2 and all(ch in "0123456789abcdef" for ch in shard)):
                        raise CodecError("corrupt_submission_entry_index", "submission index root has an invalid shard")
                    self._safe_dir_info(index_root / shard)
                    with os.scandir(index_root / shard) as files:
                        names = sorted(item.name for item in files)
                    for name in names:
                        examined += 1
                        if examined > self._MAX_PAGE_SCAN_FILES or time.monotonic() - started >= self._MAX_SCAN_SECONDS:
                            raise CodecError("submission_store_scan_bound", "submission page file scan exceeded its bound")
                        if not (len(name) == 68 and name.endswith(".idx") and all(ch in "0123456789abcdef" for ch in name[:-4])):
                            raise CodecError("corrupt_submission_entry_index", "submission index shard has an invalid candidate")
                        index_tokens.append(shard + "/" + name[:-4] + ".json")
                entry_tokens = [token for token, _path in sorted(candidates)]
                if set(index_shards) - set(shards):
                    raise CodecError("submission_entry_index_mismatch", "submission index shard belongs to no entry shard")
                if set(index_tokens) - set(entry_tokens):
                    raise CodecError("submission_entry_index_mismatch", "submission membership index has a foreign candidate")
            entries: list[tuple[str, str, dict]] = []
            hasher = hashlib.sha256(raw or b"")
            for token, entry_path in sorted(candidates):
                raw_entry = self._read_regular(entry_path, self._MAX_ENTRY_FILE_BYTES, missing=False) or b""
                hasher.update(token.encode("ascii"))
                hasher.update(raw_entry)
                envelope = self._parse(raw_entry, "corrupt_submission_entry")
                if not isinstance(envelope, dict) or not isinstance(envelope.get("domain_key"), str):
                    raise CodecError("corrupt_submission_entry", "submission entry envelope is corrupt")
                domain_key = str(envelope["domain_key"])
                entry = self.inspect_entry_unlocked(domain_key)
                if entry is None:
                    raise CodecError("missing_submission_entry", "exact submission entry disappeared during refusal inspection")
                if schema == self._MANIFEST_SCHEMA:
                    index_path = root / "index" / entry_path.parent.name / (entry_path.name[:-5] + ".idx")
                    index_raw = self._read_regular(index_path, self._MAX_ENTRY_FILE_BYTES, missing=False) or b""
                    hasher.update(index_raw)
                entries.append((token, domain_key, dict(entry)))
            # Re-read the authority and directory inventory.  A page never
            # claims completeness from a snapshot that changed while read.
            if self._read_regular(self.path, self._MAX_LEGACY_BYTES, missing=False) != raw:
                raise CodecError("submission_store_snapshot_changed", "submission authority changed during refusal inspection")
            with os.scandir(root) as children:
                final_shards = sorted(child.name for child in children if child.name not in ("index", self._revision_path.name))
            final_tokens: list[str] = []
            for shard in final_shards:
                with os.scandir(root / shard) as files:
                    final_tokens.extend(shard + "/" + name for name in sorted(item.name for item in files))
            if final_tokens != [token for token, _path in sorted(candidates)]:
                raise CodecError("submission_store_snapshot_changed", "submission membership changed during refusal inspection")
            if schema == self._MANIFEST_SCHEMA:
                final_index_tokens: list[str] = []
                for shard in sorted(index_shards):
                    with os.scandir(root / "index" / shard) as files:
                        final_index_tokens.extend(shard + "/" + name[:-4] + ".json" for name in sorted(item.name for item in files))
                if final_index_tokens != index_tokens:
                    raise CodecError("submission_store_snapshot_changed", "submission index membership changed during refusal inspection")
            return hasher.hexdigest(), entries

        live = self._validate_aggregate(raw) if raw is not None else {}
        if raw_archive is not None:
            self._private_regular(self.archive_path)
        archived = self._validate_aggregate(raw_archive, archive=True) if raw_archive is not None else {}
        for key, tombstone in archived.items():
            current = live.get(key)
            if current is None or current == tombstone:
                live[key] = tombstone
            elif not self._compatible_rejected_records(current, tombstone):
                raise CodecError("submission_store_migration_conflict", "live and archived legacy identity conflict")
        snapshot = hashlib.sha256((raw or b"") + b"\0" + (raw_archive or b"")).hexdigest()
        return snapshot, [("v1/" + hashlib.sha256(key.encode("utf-8")).hexdigest(), key, dict(entry)) for key, entry in sorted(live.items())]

    def _decode_readonly_cursor(self, cursor: str, snapshot: str, scope: str) -> str:
        if not cursor:
            return ""
        try:
            raw = base64.urlsafe_b64decode(cursor.encode("ascii") + b"=" * (-len(cursor) % 4))
            if len(raw) > self._MAX_CURSOR_BYTES:
                raise ValueError
            doc = self._parse(raw, "invalid_submission_page")
        except (ValueError, UnicodeError):
            raise CodecError("invalid_submission_page", "submission page cursor is invalid") from None
        if not isinstance(doc, dict) or set(doc) != {"scope", "snapshot", "token"}:
            raise CodecError("invalid_submission_page", "submission page cursor fields are invalid")
        if doc.get("scope") != scope or doc.get("snapshot") != snapshot:
            raise CodecError("submission_store_snapshot_changed", "submission refusal cursor no longer proves the exact snapshot")
        token = doc.get("token")
        if not isinstance(token, str):
            raise CodecError("invalid_submission_page", "submission page token is invalid")
        return token

    @staticmethod
    def _encode_readonly_cursor(token: str, snapshot: str, scope: str) -> str:
        raw = json.dumps({"scope": scope, "snapshot": snapshot, "token": token}, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")

    def list_authorized_refusal_page(self, *, owner: str, supervisor_id: str, environment: str = "", cursor: str = "", page_size: int = 256, _already_locked: bool = False) -> dict:
        """Inspect one exact refusal page without migration or other storage writes."""
        del _already_locked
        own, sup, env = (str(value or "").strip() for value in (owner, supervisor_id, environment))
        if not own or not sup:
            return {"by_worker": {}, "next_cursor": "", "truncated": False}
        if not isinstance(page_size, int) or isinstance(page_size, bool) or not 1 <= page_size <= self._MAX_PAGE_FILES:
            raise CodecError("invalid_submission_page", "submission page size is invalid")
        if len(str(cursor or "")) > self._MAX_CURSOR_BYTES:
            raise CodecError("invalid_submission_page", "submission page cursor exceeds its byte bound")
        snapshot, entries = self._readonly_snapshot_entries()
        scope = self._cursor_scope_digest(own, sup, env)
        start = self._decode_readonly_cursor(str(cursor or ""), snapshot, scope)
        ordered = sorted(entries, key=lambda row: row[0])
        start_shards: dict[str, int] = {}
        for token, _domain, _entry in ordered:
            shard = token[:2] if "/" in token and not token.startswith("v1/") else ""
            if shard:
                start_shards[shard] = start_shards.get(shard, 0) + 1
        hot_bound_more = any(count > self._MAX_HOT_SHARD_ENTRIES for count in start_shards.values())
        if hot_bound_more:
            consumed: dict[str, int] = {}
            for token, _domain, _entry in ordered:
                if token <= start:
                    shard = token[:2]
                    consumed[shard] = consumed.get(shard, 0) + 1
            if any(consumed.get(shard, 0) >= self._MAX_HOT_SHARD_ENTRIES and total > self._MAX_HOT_SHARD_ENTRIES for shard, total in start_shards.items()):
                first = sorted(token for token, _domain, _entry in ordered if token > start)[0] if any(token > start for token, _domain, _entry in ordered) else ""
                raise CodecError("submission_store_scan_bound", "submission hot shard exceeds its known 8192-entry page limit; first refused entry=%s" % first)
            allowed = []
            for token, domain, entry in ordered:
                shard = token[:2]
                if token <= start or shard not in start_shards or consumed.get(shard, 0) < self._MAX_HOT_SHARD_ENTRIES:
                    allowed.append((token, domain, entry))
                    consumed[shard] = consumed.get(shard, 0) + (1 if token > start else 0)
            ordered = allowed
        remaining = [row for row in ordered if row[0] > start]
        selected = remaining[:page_size]
        by_worker: dict[str, list[dict]] = {}
        for token, domain_key, entry in selected:
            if entry.get("state") != "rejected" or entry.get("owner") != own or entry.get("supervisor_id") != sup:
                continue
            if env and entry.get("environment") != env:
                continue
            worker = str(entry.get("worker") or "").strip()
            if not worker:
                continue
            item = dict(entry, domain_key=domain_key)
            by_worker.setdefault(worker, []).append(item)
        has_more = len(remaining) > len(selected) or hot_bound_more
        next_token = selected[-1][0] if selected else start
        if has_more and next_token == start:
            raise CodecError("submission_store_scan_bound", "submission page cannot make cursor progress")
        return {
            "by_worker": by_worker,
            "next_cursor": self._encode_readonly_cursor(next_token, snapshot, scope) if has_more else "",
            "truncated": bool(has_more),
        }

    def list_authorized_refusals(self, *, owner: str, supervisor_id: str, environment: str = "") -> dict[str, list[dict]]:
        for attempt in range(3):
            by_worker: dict[str, list[dict]] = {}
            cursor = ""
            try:
                while True:
                    page = self.list_authorized_refusal_page(
                        owner=owner, supervisor_id=supervisor_id, environment=environment,
                        cursor=cursor, page_size=256,
                    )
                    for worker, items in page["by_worker"].items():
                        by_worker.setdefault(worker, []).extend(items)
                    next_cursor = str(page["next_cursor"] or "")
                    if page["truncated"] and next_cursor == cursor:
                        raise CodecError("submission_store_scan_bound", "submission refusal enumeration exceeded its bounded page")
                    if not page["truncated"]:
                        return by_worker
                    cursor = next_cursor
            except CodecError as err:
                if err.code != "submission_store_snapshot_changed" or attempt == 2:
                    raise
        raise CodecError("submission_store_snapshot_changed", "submission refusal snapshot retries exhausted")

    def get_authorized_refusal(self, *, owner: str, supervisor_id: str, worker: str = "", idempotency_key: str = "", environment: str = "") -> tuple[dict | None, str]:
        own, sup = str(owner or "").strip(), str(supervisor_id or "").strip()
        wrk, ikey = str(worker or "").strip(), str(idempotency_key or "").strip()
        if not own or not sup or (not wrk and not ikey):
            return None, ""
        for attempt in range(3):
            matches = []
            cursor = ""
            try:
                while True:
                    page = self.list_authorized_refusal_page(owner=own, supervisor_id=sup, environment=environment, cursor=cursor, page_size=256)
                    for ent_worker, items in page["by_worker"].items():
                        if wrk and ent_worker != wrk:
                            continue
                        for item in items:
                            if not ikey or item.get("idempotency_key") == ikey:
                                matches.append(item)
                                if len(matches) > 1:
                                    return None, "ambiguous_refusal_record"
                    next_cursor = str(page["next_cursor"] or "")
                    if page["truncated"] and next_cursor == cursor:
                        return None, "submission_store_scan_bound"
                    if not page["truncated"]:
                        return (matches[0], "") if matches else (None, "")
                    cursor = next_cursor
            except CodecError as err:
                if err.code != "submission_store_snapshot_changed" or attempt == 2:
                    return None, err.code
        return None, "submission_store_snapshot_changed"
