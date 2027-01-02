"""Thin FleetKit generic execution client shell.

Translates FleetKit roles to canonical `workspec.v1` capability requests,
delegates all admission/narrowing, lost-reply, completion-proof, and
supervisor-ack decisions to the compiled Lean `fleet-generic-exec-kernel`,
and persists durable local submission & result-receipt state across restarts.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import errno
import tempfile
import threading
import stat
import time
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
        try:
            fd = os.open(
                str(lock_path),
                os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0),
                0o600,
            )
        except OSError as err:
            raise CodecError("unsafe_submission_store_lock", "submission store lock is unsafe") from err
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > 4096:
                raise CodecError("unsafe_submission_store_lock", "submission store lock is unsafe")
            os.fchmod(fd, 0o600)
        except (OSError, CodecError):
            os.close(fd)
            raise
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


class SubmissionStore:
    """Durable local submission state store backed by compiled Lean `exec.admission_step`."""

    _MAX_BYTES = 4 * 1024 * 1024
    _MAX_LEGACY_BYTES = 16 * 1024 * 1024
    _MAX_ENTRIES = 2048
    _ARCHIVE_MAX_ENTRIES = 2048
    _ARCHIVE_MAX_BYTES = 4 * 1024 * 1024
    # One production classification table. Active and unknown states are never compacted.
    _ACTIVE_STATES = frozenset({"not_submitted", "transport_queued", "indeterminate", "admitted"})
    _SETTLED_TERMINAL_STATES = frozenset({"rejected"})
    _KNOWN_STATES = _ACTIVE_STATES | _SETTLED_TERMINAL_STATES
    _MAX_PRUNE_PER_WRITE = 64
    _ENTRY_FIELDS = frozenset({
        "state", "spec_sha256", "work_id", "error_code", "owner", "supervisor_id",
        "environment", "worker", "idempotency_key", "caller_fingerprint", "deadline_epoch_s",
        "settled_at_epoch_s", "settlement_ack", "settlement_kind", "tombstone",
        # Kept for bounded one-time readers of stores written by earlier releases.
        "valid_json_padding",
    })

    def __init__(self, path: str | Path, binary: str | None = None, expected_sha256: str | None = None):
        self.path = Path(path)
        self.binary = binary
        self.expected_sha256 = expected_sha256

    def _validate_doc(self, doc: object) -> dict:
        if not isinstance(doc, dict) or set(doc) != {"entries"} or not isinstance(doc.get("entries"), dict):
            raise CodecError("unknown_field", "corrupt submission store")
        entries = doc["entries"]
        for domain_key, entry in entries.items():
            if not isinstance(domain_key, str) or not domain_key or not isinstance(entry, dict):
                raise CodecError("unknown_field", "corrupt submission store")
            if set(entry) - self._ENTRY_FIELDS:
                raise CodecError("unknown_field", "corrupt submission store entry")
            if not isinstance(entry.get("state"), str) or not entry.get("state"):
                raise CodecError("unknown_field", "invalid submission state")
            if not isinstance(entry.get("spec_sha256", ""), str) or not isinstance(entry.get("work_id", ""), str):
                raise CodecError("unknown_field", "corrupt submission identity")
        return doc

    @property
    def archive_path(self) -> Path:
        return self.path.with_name(self.path.stem + "-settlement-archive" + self.path.suffix)

    def _load_archive(self) -> dict:
        try:
            info = os.lstat(self.archive_path)
            if not isinstance(info.st_mode, int) or info.st_size > self._ARCHIVE_MAX_BYTES:
                raise CodecError("submission_settlement_archive_full", "submission settlement archive capacity exceeded")
            if not stat.S_ISREG(info.st_mode):
                raise CodecError("unsafe_submission_settlement_archive", "submission settlement archive is not a regular file")
        except FileNotFoundError:
            return {"entries": {}}
        except OSError:
            raise CodecError("unreadable_submission_settlement_archive", "submission settlement archive cannot be inspected") from None
        try:
            raw = read_bytes(self.archive_path, self._ARCHIVE_MAX_BYTES)
        except OSError as err:
            if isinstance(err, SafeIOError):
                raise CodecError("unsafe_submission_settlement_archive", "submission settlement archive is not a bounded regular file") from None
            raise CodecError("unreadable_submission_settlement_archive", "submission settlement archive cannot be read") from None
        if len(raw) > self._ARCHIVE_MAX_BYTES:
            raise CodecError("submission_settlement_archive_full", "submission settlement archive capacity exceeded")
        try:
            doc = parse_strict_json(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, CodecError):
            raise CodecError("corrupt_submission_settlement_archive", "submission settlement archive is corrupt") from None
        if not isinstance(doc, dict) or set(doc) != {"entries"} or not isinstance(doc["entries"], dict):
            raise CodecError("corrupt_submission_settlement_archive", "submission settlement archive is corrupt")
        if len(doc["entries"]) > self._ARCHIVE_MAX_ENTRIES:
            raise CodecError("submission_settlement_archive_full", "submission settlement archive capacity exceeded")
        try:
            self._validate_entries(doc["entries"])
        except CodecError:
            raise CodecError("corrupt_submission_settlement_archive", "submission settlement archive is corrupt") from None
        for entry in doc["entries"].values():
            if not isinstance(entry, dict) or entry.get("state") != "rejected" or not str(entry.get("settlement_ack") or "").strip():
                raise CodecError("corrupt_submission_settlement_archive", "submission settlement archive lacks exact settlement proof")
        return doc

    def _validate_entries(self, entries: dict) -> None:
        for domain_key, entry in entries.items():
            if not isinstance(domain_key, str) or not domain_key or not isinstance(entry, dict):
                raise CodecError("unknown_field", "corrupt submission identity")
            if set(entry) - self._ENTRY_FIELDS:
                raise CodecError("unknown_field", "corrupt submission entry")
            if not isinstance(entry.get("state"), str) or not entry.get("state"):
                raise CodecError("unknown_field", "invalid submission state")
            if not isinstance(entry.get("spec_sha256", ""), str) or not isinstance(entry.get("work_id", ""), str):
                raise CodecError("unknown_field", "corrupt submission identity")

    def _load_bytes(self, limit: int) -> bytes | None:
        try:
            os.lstat(self.path)
        except FileNotFoundError:
            return None
        except OSError:
            raise CodecError("unreadable_submission_store", "submission store cannot be inspected") from None
        try:
            return read_bytes(self.path, limit)
        except OSError as err:
            if isinstance(err, SafeIOError):
                raise CodecError("unsafe_submission_store", "submission store is not a bounded regular file") from None
            if err.errno == errno.ENOENT:
                return None
            raise CodecError("unreadable_submission_store", "submission store cannot be read") from None

    @staticmethod
    def _tombstone(entry: dict) -> dict:
        tombstone = {
            key: entry[key]
            for key in (
                "state", "spec_sha256", "work_id", "error_code", "owner", "supervisor_id",
                "environment", "worker", "idempotency_key", "caller_fingerprint", "settled_at_epoch_s",
                "settlement_ack",
            )
            if key in entry
        }
        tombstone["tombstone"] = True
        tombstone["settlement_kind"] = "consumed_refusal"
        return tombstone

    def _load(self) -> dict:
        raw_bytes = self._load_bytes(self._MAX_LEGACY_BYTES)
        if raw_bytes is None:
            return {"entries": {}}
        try:
            doc = self._validate_doc(parse_strict_json(raw_bytes.decode("utf-8")))
        except UnicodeDecodeError:
            raise CodecError("unknown_field", "corrupt submission store") from None
        if len(doc["entries"]) <= self._MAX_ENTRIES and len(raw_bytes) <= self._MAX_BYTES:
            archive = self._load_archive()["entries"]
            for domain_key, archived in archive.items():
                live = doc["entries"].get(domain_key)
                if isinstance(live, dict) and live != archived and self._tombstone(live) != archived:
                    raise CodecError(
                        "settlement_archive_identity_conflict",
                        "settled submission identity conflicts with archive",
                    )
            return doc
        # Legacy recovery is proof-driven only. Move settled exact identities to the
        # bounded read-through archive and leave every active/malformed byte untouched
        # if one excess identity cannot be proven.
        recovered = {"entries": dict(doc["entries"])}
        if self._archive_settled_excess(recovered, required=True):
            try:
                _atomic_write_json(self.path, recovered, max_bytes=self._MAX_BYTES)
            except CodecError:
                raise CodecError("store_capacity_exceeded", "legacy submission store recovery cannot fit safely") from None
            return recovered
        raise CodecError("store_capacity_exceeded", "oversized submission store has unproved active entries")

    def _archive_settled_excess(self, doc: dict, *, required: bool) -> bool:
        entries = doc.get("entries") if isinstance(doc, dict) else None
        if not isinstance(entries, dict):
            return False
        archive = self._load_archive()
        candidates = [
            (str(entry.get("settled_at_epoch_s") or entry.get("deadline_epoch_s") or 0), key, entry)
            for key, entry in entries.items()
            if isinstance(entry, dict) and self._settled_candidate(entry)
        ]
        candidates.sort(key=lambda row: (row[0], row[1]))
        needed_count = max(0, len(entries) - self._MAX_ENTRIES)
        needed_bytes = max(0, len(json.dumps(doc, sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8")) - self._MAX_BYTES)
        moved = 0
        for _age, key, entry in candidates:
            if key in archive["entries"] and archive["entries"][key] != self._tombstone(entry):
                raise CodecError("settlement_archive_identity_conflict", "settled submission identity conflicts with archive")
            archive["entries"][key] = self._tombstone(entry)
            del entries[key]
            moved += 1
            if len(entries) <= self._MAX_ENTRIES and len(json.dumps(doc, sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8")) <= self._MAX_BYTES:
                break
        if (needed_count and len(entries) > self._MAX_ENTRIES) or (needed_bytes and len(json.dumps(doc, sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8")) > self._MAX_BYTES):
            return False
        if not moved:
            return len(entries) <= self._MAX_ENTRIES and len(json.dumps(doc, sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8")) <= self._MAX_BYTES
        if len(archive["entries"]) > self._ARCHIVE_MAX_ENTRIES:
            raise CodecError("submission_settlement_archive_full", "submission settlement archive entry capacity exceeded")
        try:
            _atomic_write_json(self.archive_path, archive, max_bytes=self._ARCHIVE_MAX_BYTES)
        except CodecError:
            raise CodecError("submission_settlement_archive_full", "submission settlement archive capacity exceeded") from None
        return True

    def _settled_candidate(self, entry: dict) -> bool:
        return (
            str(entry.get("state") or "") in self._SETTLED_TERMINAL_STATES
            and bool(str(entry.get("settlement_ack") or "").strip())
        )

    def _compact_to_limit(self, doc: dict, *, protect_key: str | None) -> bool:
        if len(json.dumps(doc, sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8")) <= self._MAX_BYTES:
            return True
        entries = doc.get("entries") if isinstance(doc, dict) else None
        if not isinstance(entries, dict):
            return False
        settled = []
        for key, entry in entries.items():
            if key == protect_key or not isinstance(entry, dict) or not self._settled_candidate(entry):
                continue
            try:
                age = int(entry.get("settled_at_epoch_s") or entry.get("deadline_epoch_s") or 0)
            except (TypeError, ValueError):
                age = 0
            compacted = self._tombstone(entry)
            if compacted != entry:
                settled.append((age, str(key), compacted))
        settled.sort(key=lambda row: (row[0], row[1]))
        for _age, key, compacted in settled[:self._MAX_PRUNE_PER_WRITE]:
            entries[key] = compacted
            if len(json.dumps(doc, sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8")) <= self._MAX_BYTES:
                return True
        return len(json.dumps(doc, sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8")) <= self._MAX_BYTES

    def _save(self, doc: dict, *, protect_key: str | None = None) -> None:
        """Save atomically, archiving only externally acknowledged refused identities."""
        candidate = self._validate_doc(doc)
        if len(candidate["entries"]) > self._MAX_ENTRIES or len(json.dumps(candidate, sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8")) > self._MAX_BYTES:
            if not self._archive_settled_excess(candidate, required=True):
                raise CodecError("store_capacity_exceeded", "submission store has unproved active entries at capacity")
        if not self._compact_to_limit(candidate, protect_key=protect_key):
            raise CodecError("store_capacity_exceeded", "submission store capacity exceeded without proven-settled entries")
        _atomic_write_json(self.path, candidate, max_bytes=self._MAX_BYTES)

    def get(self, domain_key: str) -> dict | None:
        with _file_lock(self.path):
            live = self._load()["entries"].get(domain_key)
            return live if live is not None else self._load_archive()["entries"].get(domain_key)

    def _step_unlocked(self, doc: dict, domain_key: str, spec_sha256: str, event: str, **event_fields) -> dict:
        cur = doc["entries"].get(domain_key) or {
            "state": "not_submitted",
            "spec_sha256": spec_sha256,
            "work_id": "",
        }
        params = {
            "state": cur["state"],
            "stored_spec_sha256": cur["spec_sha256"],
            "stored_work_id": cur["work_id"],
            "event": event,
            **event_fields,
        }
        dec = decide_admission_step(params, binary=self.binary, expected_sha256=self.expected_sha256)
        updated = dict(cur)
        updated["state"] = dec["next_state"]
        updated["spec_sha256"] = cur["spec_sha256"]
        updated["work_id"] = dec["work_id"] or cur["work_id"]
        if dec["next_state"] in ("rejected", "indeterminate") and dec.get("error_code"):
            updated["error_code"] = str(dec["error_code"])
        elif dec["next_state"] == "admitted":
            updated.pop("error_code", None)
        doc["entries"][domain_key] = updated
        return dec

    def step(
        self,
        domain_key: str,
        spec_sha256: str,
        event: str,
        *,
        exact_identity: dict | None = None,
        allow_legacy_upgrade: bool = False,
        **event_fields,
    ) -> dict:
        """Run one compiled transition, optionally upgrading only exact legacy identity metadata."""
        with _file_lock(self.path):
            doc = self._load()
            archived = self._load_archive()["entries"].get(str(domain_key))
            if isinstance(archived, dict):
                return self._existing_rejection_reply(archived, spec_sha256, None)
            if exact_identity is not None:
                if not isinstance(exact_identity, dict):
                    raise CodecError("incomplete_admission_binding", "exact admission identity is invalid")
                cur = doc["entries"].get(str(domain_key))
                if not isinstance(cur, dict):
                    raise CodecError("missing_submission_entry", "exact submission entry is missing")
                expected = {
                    "spec_sha256": str(spec_sha256),
                    "idempotency_key": str(exact_identity.get("idempotency_key") or "").strip(),
                    "owner": str(exact_identity.get("owner") or "").strip(),
                    "worker": str(exact_identity.get("worker") or "").strip(),
                    "supervisor_id": str(exact_identity.get("supervisor_id") or "").strip(),
                    "environment": str(exact_identity.get("environment") or "").strip(),
                }
                if any(not value for value in expected.values()):
                    raise CodecError("incomplete_admission_binding", "exact admission identity is incomplete")
                for field, wanted in expected.items():
                    stored = str(cur.get(field) or "").strip()
                    if stored and stored != wanted:
                        raise CodecError(field + "_mismatch", "stored admission identity is foreign")
                    if not stored and (not allow_legacy_upgrade or cur.get("state") != "transport_queued"):
                        raise CodecError("incomplete_admission_binding", "stored admission identity is incomplete")
                if allow_legacy_upgrade:
                    updated = dict(cur)
                    changed = False
                    for field, wanted in expected.items():
                        if not str(updated.get(field) or "").strip() and field != "spec_sha256":
                            updated[field] = wanted
                            changed = True
                    if changed:
                        doc["entries"][str(domain_key)] = updated
            before = json.dumps(doc["entries"].get(str(domain_key)), sort_keys=True, separators=(",", ":"))
            dec = self._step_unlocked(doc, domain_key, spec_sha256, event, **event_fields)
            after = json.dumps(doc["entries"].get(str(domain_key)), sort_keys=True, separators=(",", ":"))
            if before != after:
                self._save(doc, protect_key=domain_key)
            return dec

    def try_begin_submit(
        self, domain_key: str, spec_sha256: str, *, submission_meta: dict | None = None
    ) -> dict:
        """Atomically check `submit_retry` and claim a fully identified queued submission."""
        with _file_lock(self.path):
            doc = self._load()
            archived = self._load_archive()["entries"].get(str(domain_key))
            if isinstance(archived, dict):
                return self._existing_rejection_reply(archived, spec_sha256, submission_meta)
            pre = self._step_unlocked(doc, domain_key, spec_sha256, "submit_retry", incoming_spec_sha256=spec_sha256)
            if pre["action"] == "allow_initial_submit":
                self._step_unlocked(doc, domain_key, spec_sha256, "queue_enqueued")
                self._attach_refusal_meta(doc["entries"][domain_key], submission_meta)
            self._save(doc, protect_key=domain_key)
            return pre

    def check_confirmed_work_id(
        self,
        domain_key: str,
        spec_sha256: str,
        idempotency_key: str,
        work_id: str,
        *,
        owner: str = "",
        worker: str = "",
        supervisor_id: str = "",
        environment: str = "",
    ) -> dict:
        """Validate an exact admitted store bind without writing any byte."""
        wid = str(work_id or "").strip()
        idem = str(idempotency_key or "").strip()
        sha = str(spec_sha256 or "").strip()
        if not wid or not idem or len(sha) != 64 or not str(domain_key or "").endswith(":" + str(len(idem)) + ":" + idem):
            return {"ok": False, "created": False, "refusal": "incomplete_admission_binding"}
        with _file_lock(self.path):
            doc = self._load()
            entry = doc["entries"].get(str(domain_key))
            if not isinstance(entry, dict):
                return {"ok": False, "created": False, "refusal": "missing_submission_entry"}
            if str(entry.get("state") or "") != "admitted":
                return {"ok": False, "created": False, "refusal": "submission_not_admitted"}
            if str(entry.get("spec_sha256") or "") != sha:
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
            needs_meta = any(
                str(wanted or "").strip() and not str(entry.get(field) or "").strip()
                for field, wanted in (("owner", owner), ("worker", worker), ("supervisor_id", supervisor_id), ("environment", environment))
            )
            return {"ok": True, "created": not stored_wid or stored_idem != idem or needs_meta, "refusal": ""}

    def bind_confirmed_work_id(
        self,
        domain_key: str,
        spec_sha256: str,
        idempotency_key: str,
        work_id: str,
        *,
        owner: str = "",
        worker: str = "",
        supervisor_id: str = "",
        environment: str = "",
    ) -> dict:
        """Idempotently bind one Lean-admitted store identity to an exact confirmed work ID."""
        wid = str(work_id or "").strip()
        idem = str(idempotency_key or "").strip()
        sha = str(spec_sha256 or "").strip()
        preflight = self.check_confirmed_work_id(
            str(domain_key), sha, idem, wid,
            owner=owner, worker=worker, supervisor_id=supervisor_id, environment=environment,
        )
        if not preflight.get("ok"):
            return preflight
        with _file_lock(self.path):
            doc = self._load()
            entry = doc["entries"].get(str(domain_key))
            if not isinstance(entry, dict):
                return {"ok": False, "created": False, "refusal": "missing_submission_entry"}
            if str(entry.get("state") or "") != "admitted":
                return {"ok": False, "created": False, "refusal": "submission_not_admitted"}
            if str(entry.get("spec_sha256") or "") != sha:
                return {"ok": False, "created": False, "refusal": "spec_digest_mismatch"}
            stored_idem = str(entry.get("idempotency_key") or "").strip()
            if stored_idem and stored_idem != idem:
                return {"ok": False, "created": False, "refusal": "idempotency_key_mismatch"}
            stored_wid = str(entry.get("work_id") or "").strip()
            if stored_wid and stored_wid != wid:
                return {"ok": False, "created": False, "refusal": "work_id_conflict"}
            created = not stored_wid
            for field, wanted in (("owner", owner), ("worker", worker), ("supervisor_id", supervisor_id), ("environment", environment)):
                stored = str(entry.get(field) or "").strip()
                if wanted and stored and stored != str(wanted).strip():
                    return {"ok": False, "created": False, "refusal": field + "_mismatch"}
            needed_meta = any(
                str(wanted or "").strip() and not str(entry.get(field) or "").strip()
                for field, wanted in (("owner", owner), ("worker", worker), ("supervisor_id", supervisor_id), ("environment", environment))
            )
            if stored_wid == wid and stored_idem == idem and not needed_meta:
                return {"ok": True, "created": False, "refusal": ""}
            updated = dict(entry)
            updated["work_id"] = wid
            updated["idempotency_key"] = idem
            if owner:
                updated["owner"] = str(owner)
            if worker:
                updated["worker"] = str(worker)
            if supervisor_id:
                updated["supervisor_id"] = str(supervisor_id)
            if environment:
                updated["environment"] = str(environment)
            doc["entries"][str(domain_key)] = updated
            self._save(doc, protect_key=str(domain_key))
            return {"ok": True, "created": created, "refusal": ""}

    def mark_refusal_settled(
        self,
        domain_key: str,
        spec_sha256: str,
        idempotency_key: str,
        settlement_ack: str,
        *,
        error_code: str = "",
    ) -> bool:
        """Prove durable external consumption of one exact rejected identity."""
        ack = str(settlement_ack or "").strip()
        if not ack:
            return False
        with _file_lock(self.path):
            doc = self._load()
            archived = self._load_archive()["entries"].get(str(domain_key))
            if isinstance(archived, dict):
                return (
                    str(archived.get("spec_sha256") or "") == str(spec_sha256 or "")
                    and str(archived.get("idempotency_key") or "") == str(idempotency_key or "")
                    and str(archived.get("settlement_ack") or "") == ack
                    and (not error_code or str(archived.get("error_code") or "") == str(error_code))
                )
            entry = doc["entries"].get(str(domain_key))
            if not isinstance(entry, dict) or str(entry.get("state") or "") != "rejected":
                return False
            if str(entry.get("spec_sha256") or "") != str(spec_sha256 or ""):
                return False
            stored_idem = str(entry.get("idempotency_key") or "").strip()
            if stored_idem and stored_idem != str(idempotency_key or ""):
                return False
            if error_code and str(entry.get("error_code") or "") != str(error_code):
                return False
            updated = dict(entry)
            updated["idempotency_key"] = str(idempotency_key)
            updated["settlement_ack"] = ack
            updated["settled_at_epoch_s"] = int(time.time())
            doc["entries"][str(domain_key)] = updated
            self._save(doc, protect_key=str(domain_key))
            return True

    def _attach_refusal_meta(self, entry: dict, meta: dict | None) -> None:
        if not isinstance(meta, dict):
            return
        for k in ("owner", "supervisor_id", "environment", "worker", "idempotency_key", "caller_fingerprint"):
            val = str(meta.get(k) or "").strip()
            if val and not entry.get(k):
                entry[k] = val
        dl = meta.get("deadline_epoch_s")
        if isinstance(dl, int) and not isinstance(dl, bool) and dl > 0 and not entry.get("deadline_epoch_s"):
            entry["deadline_epoch_s"] = dl

    def _existing_rejection_reply(self, cur: dict, incoming_spec_sha256: str, refusal_meta: dict | None) -> dict:
        """Return authoritative reply for an already-rejected entry without mutating it; never mask digest/fingerprint conflicts."""
        incoming_fp = str((refusal_meta or {}).get("caller_fingerprint") or "").strip()
        stored_fp = str(cur.get("caller_fingerprint") or "").strip()
        stored_sha = str(cur.get("spec_sha256") or "").strip()
        if stored_fp and incoming_fp and stored_fp != incoming_fp:
            return {
                "next_state": "rejected",
                "action": "reject",
                "error_code": "spec_digest_mismatch",
                "work_id": "",
                "allow_new_execution": False,
                "preserved_existing": True,
            }
        if not stored_fp and stored_sha and incoming_spec_sha256 and stored_sha != incoming_spec_sha256:
            return {
                "next_state": "rejected",
                "action": "reject",
                "error_code": "spec_digest_mismatch",
                "work_id": "",
                "allow_new_execution": False,
                "preserved_existing": True,
            }
        return {
            "next_state": "rejected",
            "action": "reject",
            "error_code": str(cur.get("error_code") or "commissioning_refused"),
            "work_id": "",
            "allow_new_execution": False,
            "preserved_existing": True,
        }

    def record_local_pre_send_refusal(
        self,
        domain_key: str,
        spec_sha256: str,
        error_code: str,
        *,
        refusal_meta: dict | None = None,
    ) -> dict:
        """Atomically record a compiled `local_pre_send_rejected` refusal ONLY from `not_submitted` under one lock."""
        with _file_lock(self.path):
            doc = self._load()
            archived = self._load_archive()["entries"].get(str(domain_key))
            if isinstance(archived, dict):
                return self._existing_rejection_reply(archived, spec_sha256, refusal_meta)
            cur = doc["entries"].get(domain_key)
            if cur is not None and cur.get("state") != "not_submitted":
                if cur.get("state") == "rejected":
                    return self._existing_rejection_reply(cur, spec_sha256, refusal_meta)
                dec = decide_admission_step(
                    {
                        "state": cur["state"],
                        "stored_spec_sha256": cur["spec_sha256"],
                        "stored_work_id": cur["work_id"],
                        "event": "local_pre_send_rejected",
                        "error_code": error_code,
                    },
                    binary=self.binary,
                    expected_sha256=self.expected_sha256,
                )
                return dict(dec, preserved_existing=True)
            dec = self._step_unlocked(doc, domain_key, spec_sha256, "local_pre_send_rejected", error_code=error_code)
            self._attach_refusal_meta(doc["entries"][domain_key], refusal_meta)
            self._save(doc, protect_key=domain_key)
            return dec

    def try_commission_and_begin_submit(
        self,
        domain_key: str,
        spec_sha256: str,
        commission_check_fn,
        *,
        refusal_meta: dict | None = None,
    ) -> dict:
        """Atomically check state, re-evaluate compiled commissioning check, and either refuse or claim `transport_queued` under one lock."""
        with _file_lock(self.path):
            doc = self._load()
            archived = self._load_archive()["entries"].get(str(domain_key))
            if isinstance(archived, dict):
                return self._existing_rejection_reply(archived, spec_sha256, refusal_meta)
            cur = doc["entries"].get(domain_key)
            if cur is not None and cur.get("state") == "rejected":
                return self._existing_rejection_reply(cur, spec_sha256, refusal_meta)
            pre = self._step_unlocked(doc, domain_key, spec_sha256, "submit_retry", incoming_spec_sha256=spec_sha256)
            if pre["action"] != "allow_initial_submit":
                if cur is None or cur.get("state") == "not_submitted":
                    self._save(doc, protect_key=domain_key)
                return pre
            comm = commission_check_fn()
            if not comm.get("eligible"):
                code = str(comm.get("error_code") or "commissioning_refused")
                dec = self._step_unlocked(doc, domain_key, spec_sha256, "local_pre_send_rejected", error_code=code)
                self._attach_refusal_meta(doc["entries"][domain_key], refusal_meta)
                self._save(doc, protect_key=domain_key)
                return dec
            self._step_unlocked(doc, domain_key, spec_sha256, "queue_enqueued")
            self._attach_refusal_meta(doc["entries"][domain_key], refusal_meta)
            self._save(doc, protect_key=domain_key)
            return pre

    def list_authorized_refusals(
        self,
        *,
        owner: str,
        supervisor_id: str,
    ) -> dict[str, list[dict]]:
        """Lock-scoped public read of all `rejected` entries belonging to `(owner, supervisor_id)`, grouped by worker."""
        own = str(owner or "").strip()
        sup = str(supervisor_id or "").strip()
        if not own or not sup:
            return {}
        by_worker: dict[str, list[dict]] = {}
        with _file_lock(self.path):
            entries = dict(self._load().get("entries") or {})
            archive = self._load_archive().get("entries") or {}
            for dk, ent in archive.items():
                entries.setdefault(dk, ent)
            for dk, ent in entries.items():
                if not isinstance(ent, dict) or ent.get("state") != "rejected":
                    continue
                if ent.get("owner") != own or ent.get("supervisor_id") != sup:
                    continue
                w = str(ent.get("worker") or "").strip()
                if not w:
                    continue
                item = dict(ent)
                item["domain_key"] = dk
                by_worker.setdefault(w, []).append(item)
        return by_worker

    def get_authorized_refusal(
        self,
        *,
        owner: str,
        supervisor_id: str,
        worker: str = "",
        idempotency_key: str = "",
    ) -> tuple[dict | None, str]:
        """Return `(entry, "")` for an exact owner+supervisor-scoped rejected submission, `(None, "ambiguous_refusal_record")` on >1 matches, else `(None, "")`."""
        own = str(owner or "").strip()
        sup = str(supervisor_id or "").strip()
        wrk = str(worker or "").strip()
        ikey = str(idempotency_key or "").strip()
        if not own or not sup or (not wrk and not ikey):
            return None, ""
        with _file_lock(self.path):
            entries = dict(self._load().get("entries") or {})
            archive = self._load_archive().get("entries") or {}
            for dk, ent in archive.items():
                entries.setdefault(dk, ent)
            matches = []
            for dk, ent in entries.items():
                if not isinstance(ent, dict) or ent.get("state") != "rejected":
                    continue
                if ent.get("owner") != own or ent.get("supervisor_id") != sup:
                    continue
                if wrk and ent.get("worker") != wrk:
                    continue
                if ikey and ent.get("idempotency_key") != ikey:
                    continue
                item = dict(ent)
                item["domain_key"] = dk
                matches.append(item)
            if len(matches) > 1:
                return None, "ambiguous_refusal_record"
            return (matches[0], "") if len(matches) == 1 else (None, "")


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
