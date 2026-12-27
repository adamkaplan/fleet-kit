"""Strict `workspec.v1` wire codec, canonical digests, and transport envelopes.

Enforces `onlyKeys`, duplicate JSON key rejection, exact UTF-8 brief byte length
and SHA-256 digests, canonical `spec_sha256` (excluding `operation_id`),
deterministic `work_id` / `result_id`, and strict transport envelopes
(`http`, `queue` inline/blob, and `floor_launches.json` child-file).
Never echoes rejected field values in error messages.
"""
from __future__ import annotations

import hashlib
import json
import re

WORKSPEC_SCHEMA = "workspec.v1"
ENVELOPE_SCHEMA = "workspec.envelope.v1"
LOOKUP_SCHEMA = "workspec.lookup.v1"
RESULT_SCHEMA = "workspec.result.v1"
ARTIFACT_RESULT_SCHEMA = "workspec.result.artifact.v1"
ACK_SCHEMA = "workspec.ack.v1"
ACK_CURSOR_SCHEMA = "workspec.cursor.v1"
SUPERVISOR_REGISTER_SCHEMA = "workspec.supervisor_register.v1"
TURN_EVIDENCE_SCHEMA = "turn_evidence.v1"

_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_SAFE_ART_CHAR_RE = re.compile(r"[^A-Za-z0-9_.-]")


def _is_valid_id(value: object) -> bool:
    """True iff `value` is a valid non-dot-only identifier (`[A-Za-z0-9._:-]{1,128}`, never `.`, `..`, etc.)."""
    return isinstance(value, str) and bool(_ID_RE.fullmatch(value)) and not all(ch == "." for ch in value)
_LABEL_RE = re.compile(r"^[A-Za-z0-9._-]{0,64}$")
_REPO_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

_WORKSPEC_REQUIRED_KEYS = frozenset({
    "schema",
    "operation_id",
    "idempotency_key",
    "target",
    "brief",
    "authority",
    "limits",
    "proof_requirement",
})
_WORKSPEC_OPTIONAL_KEYS = frozenset({"client_label", "supervisor_hint"})
_WORKSPEC_ALL_KEYS = _WORKSPEC_REQUIRED_KEYS | _WORKSPEC_OPTIONAL_KEYS

_FORBIDDEN_ORIGIN_KEYS = frozenset({
    "owner",
    "namespace",
    "caller_id",
    "parent_work_id",
    "origin",
    "supervisor_generation",
})

_TARGET_REQUIRED = frozenset({"repo", "ref"})
_TARGET_OPTIONAL = frozenset({"branch", "landing_destination"})
_TARGET_ALL = _TARGET_REQUIRED | _TARGET_OPTIONAL

_BRIEF_KEYS = frozenset({"text", "sha256", "bytes"})
_AUTHORITY_REQUIRED_KEYS = frozenset({"effect_class", "repo_access", "landing_policy", "preview_access", "egress_profile", "delegation"})
_AUTHORITY_OPTIONAL_KEYS = frozenset({"github_api_access"})
_AUTHORITY_KEYS = _AUTHORITY_REQUIRED_KEYS | _AUTHORITY_OPTIONAL_KEYS
GITHUB_API_ACCESS_VALUES = frozenset({"none", "read", "write"})
_EFFECT_CLASS_VALUES = frozenset({"read_only", "artifact_only", "workspace_write", "land_gated"})
_REPO_ACCESS_VALUES = frozenset({"read", "write"})
_LANDING_POLICY_VALUES = frozenset({"none", "verify_only", "branch_gated", "main_gated"})
_PREVIEW_ACCESS_VALUES = frozenset({"none", "read"})
_EGRESS_PROFILE_VALUES = frozenset({"read_only", "standard"})
_DELEGATION_REQUIRED_KEYS = frozenset({"allowed", "max_depth", "max_children"})
_DELEGATION_OPTIONAL_KEYS = frozenset({"child_ceiling"})
_DELEGATION_KEYS = _DELEGATION_REQUIRED_KEYS | _DELEGATION_OPTIONAL_KEYS
_CHILD_CEILING_REQUIRED_KEYS = frozenset({"effect_class", "repo_access", "landing_policy", "allowed_landing_destinations", "preview_access", "egress_profile"})
_CHILD_CEILING_OPTIONAL_KEYS = frozenset({"github_api_access"})
_CHILD_CEILING_ALL_KEYS = _CHILD_CEILING_REQUIRED_KEYS | _CHILD_CEILING_OPTIONAL_KEYS
_LIMITS_KEYS = frozenset({"deadline_epoch_s", "timeout_seconds", "max_seats", "max_brief_bytes"})
_SUPERVISOR_HINT_REQUIRED = frozenset({"delivery_target"})
_SUPERVISOR_HINT_ALL = frozenset({"delivery_target", "correlation_id"})

_HTTP_ENVELOPE_KEYS = frozenset({"schema", "transport", "spec"})
_QUEUE_INLINE_ENVELOPE_KEYS = frozenset({"schema", "op", "spec"})
_QUEUE_BLOB_ENVELOPE_KEYS = frozenset({"schema", "op", "spec_blob", "spec_blob_sha256"})
_CHILD_FILE_ENVELOPE_KEYS = frozenset({"schema", "launches"})

ACK_DISPOSITIONS = frozenset({"accepted", "relaunch_requested", "escalated", "retired"})
_ACK_ENVELOPE_KEYS = frozenset({
    "schema",
    "supervisor_id",
    "supervisor_generation",
    "result_id",
    "work_id",
    "seq",
    "disposition",
})
_SUPERVISOR_REGISTER_REQUIRED_KEYS = frozenset({"schema", "supervisor_id", "registration_id"})
_SUPERVISOR_REGISTER_ALL_KEYS = frozenset({"schema", "supervisor_id", "registration_id", "takeover", "expected_generation"})
_ORIGIN_VALUES = frozenset({"direct", "delegated"})
_PROOF_REQUIREMENTS = frozenset({"turn_evidence", "verify_verdict", "landed_commit"})
_PROOF_REQUIRED_KEYS = frozenset({"requirement", "satisfied", "evidence_sha256", "landed_sha"})
_ARTIFACT_REQUIRED_KEYS = frozenset({"path", "sha256", "bytes"})
_LOOKUP_STATUS_VALUES = frozenset({"absent", "pending_or_unknown", "admitted", "rejected"})
_WORK_LIFECYCLE_STATES = frozenset({"admitted", "running", "cancelling", "indeterminate", "done", "completed", "failed", "cancelled", "rejected", "expired"})
_TERMINAL_RECEIPT_STATES = frozenset({"done", "failed", "cancelled", "indeterminate"})
_LOOKUP_REQUIRED_KEYS = frozenset({
    "schema",
    "lookup_status",
    "idempotency_key",
    "work_id",
    "state",
    "spec_sha256",
    "first_operation_id",
    "last_operation_id",
    "resolved_rev",
    "result_id",
})
_LOOKUP_OPTIONAL_KEYS = frozenset({
    "error_code",
    "lookup_seq",
    "updated_at",
    "updated_epoch_s",
})
_LOOKUP_ALL_KEYS = _LOOKUP_REQUIRED_KEYS | _LOOKUP_OPTIONAL_KEYS
_ACK_CURSOR_KEYS = frozenset({
    "schema",
    "supervisor_id",
    "active_generation",
    "last_acked_seq",
    "updated_at",
    "updated_epoch_s",
})
_RESULT_REQUIRED_KEYS = frozenset({
    "schema",
    "result_id",
    "work_id",
    "operation_id",
    "idempotency_key",
    "origin",
    "owner",
    "parent_work_id",
    "supervisor_id",
    "supervisor_generation",
    "seq",
    "terminal_state",
    "consumed",
    "client_label",
    "resolved_rev",
    "proof",
    "artifacts",
    "error_code",
    "summary",
})
_RESULT_LINKED_FOLLOWUP_KEYS = frozenset({
    "resolves_work_id",
    "resolves_result_id",
    "resolves_terminal_state",
    "resolution_kind",
})
_RESOLVES_TERMINAL_STATES = frozenset({"cancelled", "indeterminate"})
_RESOLUTION_KINDS = frozenset({"late_observed_land", "confirmed_absent"})
_RESULT_OPTIONAL_KEYS = frozenset({"acked", "ack_disposition", "ack_generation", "result_sha256"}) | _RESULT_LINKED_FOLLOWUP_KEYS
_RESULT_ALL_KEYS = _RESULT_REQUIRED_KEYS | _RESULT_OPTIONAL_KEYS

_ARTIFACT_RESULT_REQUIRED_KEYS = frozenset({
    "schema",
    "seq",
    "work_id",
    "result_id",
    "operation_id",
    "idempotency_key",
    "owner",
    "supervisor_id",
    "supervisor_generation",
    "origin",
    "parent_work_id",
    "client_label",
    "consumed",
    "summary",
    "error_code",
    "terminal_state",
    "proof",
    "artifacts",
    "optional_outcomes",
})
_ARTIFACT_RESULT_OPTIONAL_KEYS = frozenset({"acked", "ack_disposition", "ack_generation", "result_sha256"})
_ARTIFACT_RESULT_ALL_KEYS = _ARTIFACT_RESULT_REQUIRED_KEYS | _ARTIFACT_RESULT_OPTIONAL_KEYS
_ARTIFACT_TERMINAL_STATES = frozenset({"delivered", "failed", "cancelled", "indeterminate"})
_ARTIFACT_PROOF_KEYS = frozenset({"requirement", "satisfied", "candidate_sha256", "sources_sha256", "round_num"})
_ARTIFACT_ENTRY_KEYS = frozenset({"name", "sha256", "bytes", "blob_ref"})
_ARTIFACT_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_OPTIONAL_OUTCOME_KEYS = frozenset({"check_id", "status"})
_OPTIONAL_OUTCOME_STATUSES = frozenset({"passed", "failed", "unavailable", "skipped"})


class CodecError(Exception):
    """Typed wire-codec error (never echoes raw input values)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _no_duplicate_keys_hook(pairs: list[tuple[str, object]]) -> dict:
    out: dict = {}
    for k, v in pairs:
        if k in out:
            raise CodecError("unknown_field", "duplicate JSON object key")
        out[k] = v
    return out


def parse_strict_json(raw: str | bytes) -> object:
    """Parse UTF-8 JSON while rejecting duplicate object keys."""
    if isinstance(raw, bytes):
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise CodecError("invalid_brief_digest", "payload is not valid UTF-8") from None
    elif isinstance(raw, str):
        text = raw
    else:
        raise CodecError("missing_required_field", "JSON input must be str or bytes")
    try:
        return json.loads(text, object_pairs_hook=_no_duplicate_keys_hook)
    except CodecError:
        raise
    except ValueError:
        raise CodecError("unknown_field", "malformed JSON payload") from None


def compute_brief_digest(text: str) -> tuple[str, int]:
    """Return `(lowercase_sha256_hex, exact_utf8_byte_length)` for `text`."""
    if not isinstance(text, str):
        raise CodecError("missing_required_field", "brief text must be a string")
    raw = text.encode("utf-8")
    return hashlib.sha256(raw).hexdigest(), len(raw)


def canonical_spec_sha256(spec: dict) -> str:
    """Canonical UTF-8 SHA-256 of `WorkSpec v1` excluding `operation_id`."""
    if not isinstance(spec, dict):
        raise CodecError("missing_required_field", "spec must be an object")
    semantic = {k: v for k, v in spec.items() if k != "operation_id"}
    encoded = json.dumps(semantic, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def compute_work_id(domain_key: str) -> str:
    """Deterministic `wrk_<24-hex>` derived from the kernel's disjoint domain key."""
    if not isinstance(domain_key, str) or not domain_key:
        raise CodecError("missing_required_field", "domain_key is required")
    return "wrk_" + hashlib.sha256(domain_key.encode("utf-8")).hexdigest()[:24]


def compute_result_id(work_id: str, seq: int, terminal_state: str, evidence_sha256: str) -> str:
    """Immutable `res_<24-hex>` identity for a `ResultReceipt v1`."""
    raw = f"{work_id}:{int(seq)}:{terminal_state}:{evidence_sha256}".encode("utf-8")
    return "res_" + hashlib.sha256(raw).hexdigest()[:24]


def _check_nat(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def validate_child_ceiling(cc: object) -> dict:
    """Strictly validate an optional `authority.delegation.child_ceiling` object (`onlyKeys`, closed enums)."""
    if not isinstance(cc, dict):
        raise CodecError("missing_required_field", "child_ceiling must be a JSON object")
    keys = set(cc.keys())
    if keys - _CHILD_CEILING_ALL_KEYS:
        raise CodecError("unknown_field", "unknown field in child_ceiling")
    if _CHILD_CEILING_REQUIRED_KEYS - keys:
        raise CodecError("missing_required_field", "missing required field in child_ceiling")
    if (
        not isinstance(cc["effect_class"], str) or cc["effect_class"] not in _EFFECT_CLASS_VALUES
        or not isinstance(cc["repo_access"], str) or cc["repo_access"] not in _REPO_ACCESS_VALUES
        or not isinstance(cc["landing_policy"], str) or cc["landing_policy"] not in _LANDING_POLICY_VALUES
        or not isinstance(cc["preview_access"], str) or cc["preview_access"] not in _PREVIEW_ACCESS_VALUES
        or not isinstance(cc["egress_profile"], str) or cc["egress_profile"] not in _EGRESS_PROFILE_VALUES
    ):
        raise CodecError("authority_widening", "invalid capability enum value in child_ceiling")
    if "github_api_access" in cc:
        gh_api = cc["github_api_access"]
        if not isinstance(gh_api, str) or gh_api not in GITHUB_API_ACCESS_VALUES:
            raise CodecError("authority_widening", "invalid github_api_access in child_ceiling")
    dests = cc["allowed_landing_destinations"]
    if not isinstance(dests, list) or len(dests) > 32:
        raise CodecError("missing_required_field", "child_ceiling.allowed_landing_destinations must be a bounded string list")
    seen: set[str] = set()
    for item in dests:
        if (
            not isinstance(item, str)
            or not (1 <= len(item) <= 128)
            or ".." in item
            or any(ord(c) < 0x20 or ord(c) == 0x7f or c.isspace() for c in item)
            or item in seen
        ):
            raise CodecError("missing_required_field", "invalid entry in child_ceiling.allowed_landing_destinations")
        seen.add(item)
    return dict(cc)


def validate_workspec(spec: object) -> dict:
    """Validate `WorkSpec v1` structure (`onlyKeys`, digests, required fields).

    Returns a normalized dict `{spec_sha256, brief_digest_matches, has_unknown_or_origin_field}`.
    Raises `CodecError` with a closed typed error code on structural failure.
    """
    if not isinstance(spec, dict):
        raise CodecError("missing_required_field", "workspec must be a JSON object")
    schema = spec.get("schema")
    if schema != WORKSPEC_SCHEMA:
        raise CodecError("invalid_schema_version", "unsupported workspec schema")
    keys = set(spec.keys())
    if keys & _FORBIDDEN_ORIGIN_KEYS or (keys - _WORKSPEC_ALL_KEYS):
        raise CodecError("unknown_field", "unknown or client-asserted origin field in workspec")
    missing = _WORKSPEC_REQUIRED_KEYS - keys
    if missing:
        raise CodecError("missing_required_field", "missing required workspec field")

    op_id = spec["operation_id"]
    idem = spec["idempotency_key"]
    if not (_is_valid_id(op_id) and _is_valid_id(idem)):
        raise CodecError("missing_required_field", "invalid operation_id or idempotency_key")

    label = spec.get("client_label", "")
    if not (isinstance(label, str) and _LABEL_RE.fullmatch(label)):
        raise CodecError("unknown_field", "invalid client_label")

    target = spec["target"]
    if not isinstance(target, dict):
        raise CodecError("missing_required_field", "target must be an object")
    tkeys = set(target.keys())
    if tkeys - _TARGET_ALL:
        raise CodecError("unknown_field", "unknown field in target")
    if _TARGET_REQUIRED - tkeys:
        raise CodecError("missing_required_field", "missing required field in target")
    if not (isinstance(target["repo"], str) and _REPO_RE.fullmatch(target["repo"])):
        raise CodecError("missing_required_field", "invalid target.repo")
    if not (isinstance(target["ref"], str) and 1 <= len(target["ref"]) <= 128):
        raise CodecError("missing_required_field", "invalid target.ref")
    branch = target.get("branch", "")
    dest = target.get("landing_destination", "")
    if not (isinstance(branch, str) and len(branch) <= 128 and isinstance(dest, str) and len(dest) <= 128):
        raise CodecError("missing_required_field", "invalid target branch or landing_destination")

    brief = spec["brief"]
    if not isinstance(brief, dict) or set(brief.keys()) != _BRIEF_KEYS:
        raise CodecError("missing_required_field", "brief must carry exact keys text, sha256, bytes")
    if not (isinstance(brief["text"], str) and isinstance(brief["sha256"], str) and _check_nat(brief["bytes"])):
        raise CodecError("invalid_brief_digest", "invalid brief field types")
    actual_sha, actual_bytes = compute_brief_digest(brief["text"])
    if not _SHA256_RE.fullmatch(brief["sha256"]) or brief["sha256"] != actual_sha or brief["bytes"] != actual_bytes:
        raise CodecError("invalid_brief_digest", "brief digest or UTF-8 byte length mismatch")

    auth = spec["authority"]
    if not isinstance(auth, dict):
        raise CodecError("missing_required_field", "authority must be an object")
    if set(auth.keys()) - _AUTHORITY_KEYS:
        raise CodecError("unknown_field", "unknown field in authority")
    if _AUTHORITY_REQUIRED_KEYS - set(auth.keys()):
        raise CodecError("missing_required_field", "missing required field in authority")
    if "github_api_access" in auth:
        gh_api = auth["github_api_access"]
        if not isinstance(gh_api, str) or gh_api not in GITHUB_API_ACCESS_VALUES:
            raise CodecError("authority_widening", "invalid github_api_access value")
    deleg = auth["delegation"]
    if not isinstance(deleg, dict):
        raise CodecError("missing_required_field", "invalid delegation object")
    dkeys = set(deleg.keys())
    if dkeys - _DELEGATION_KEYS:
        raise CodecError("unknown_field", "unknown field in delegation")
    if _DELEGATION_REQUIRED_KEYS - dkeys:
        raise CodecError("missing_required_field", "missing required field in delegation")
    if not (isinstance(deleg["allowed"], bool) and _check_nat(deleg["max_depth"]) and _check_nat(deleg["max_children"])):
        raise CodecError("missing_required_field", "invalid delegation field types")
    if "child_ceiling" in deleg:
        if not deleg["allowed"]:
            raise CodecError("delegation_forbidden", "child_ceiling is forbidden when delegation.allowed is false")
        validate_child_ceiling(deleg["child_ceiling"])

    limits = spec["limits"]
    if not isinstance(limits, dict):
        raise CodecError("missing_required_field", "limits must be an object")
    if set(limits.keys()) - _LIMITS_KEYS:
        raise CodecError("unknown_field", "unknown field in limits")
    if _LIMITS_KEYS - set(limits.keys()):
        raise CodecError("missing_required_field", "missing required field in limits")
    if not all(_check_nat(limits[k]) for k in _LIMITS_KEYS):
        raise CodecError("missing_required_field", "invalid limits field types")

    if not isinstance(spec["proof_requirement"], str) or not spec["proof_requirement"]:
        raise CodecError("missing_required_field", "proof_requirement is required")

    if "supervisor_hint" in spec:
        hint = spec["supervisor_hint"]
        if not isinstance(hint, dict):
            raise CodecError("missing_required_field", "supervisor_hint must be an object")
        hkeys = set(hint.keys())
        if hkeys - _SUPERVISOR_HINT_ALL:
            raise CodecError("unknown_field", "unknown field in supervisor_hint")
        if _SUPERVISOR_HINT_REQUIRED - hkeys:
            raise CodecError("missing_required_field", "missing delivery_target in supervisor_hint")
        if not isinstance(hint["delivery_target"], str) or not hint["delivery_target"].strip():
            raise CodecError("missing_required_field", "invalid supervisor_hint.delivery_target")
        if "correlation_id" in hint and not isinstance(hint["correlation_id"], str):
            raise CodecError("missing_required_field", "invalid supervisor_hint.correlation_id")

    return {
        "spec_sha256": canonical_spec_sha256(spec),
        "brief_digest_matches": True,
        "has_unknown_or_origin_field": False,
    }


def make_http_envelope(spec: dict) -> dict:
    validate_workspec(spec)
    return {"schema": ENVELOPE_SCHEMA, "transport": "http", "spec": spec}


def make_queue_inline_envelope(spec: dict) -> dict:
    validate_workspec(spec)
    return {"schema": ENVELOPE_SCHEMA, "op": "admit", "spec": spec}


def make_queue_blob_envelope(spec: dict, blob_path: str) -> tuple[dict, bytes]:
    validate_workspec(spec)
    if not isinstance(blob_path, str) or not blob_path.strip():
        raise CodecError("missing_required_field", "blob_path is required")
    blob_bytes = json.dumps(spec, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    blob_sha = hashlib.sha256(blob_bytes).hexdigest()
    env = {
        "schema": ENVELOPE_SCHEMA,
        "op": "admit",
        "spec_blob": blob_path,
        "spec_blob_sha256": blob_sha,
    }
    return env, blob_bytes


def make_queue_cancel_envelope(work_id: str, operation_id: str) -> dict:
    """Build a strict 4-key `workspec.envelope.v1` `op="cancel"` message for the Azure Queue."""
    wid = validate_idempotency_key(work_id)
    op_id = validate_idempotency_key(operation_id)
    return {
        "schema": ENVELOPE_SCHEMA,
        "op": "cancel",
        "work_id": wid,
        "operation_id": op_id,
    }


def make_queue_ack_envelope(ack: dict) -> dict:
    """Build a strict flat 8-key `workspec.envelope.v1` `op="ack"` message from a validated `workspec.ack.v1`."""
    validated = validate_ack_envelope(ack)
    return {
        "schema": ENVELOPE_SCHEMA,
        "op": "ack",
        "supervisor_id": validated["supervisor_id"],
        "supervisor_generation": validated["supervisor_generation"],
        "result_id": validated["result_id"],
        "work_id": validated["work_id"],
        "seq": validated["seq"],
        "disposition": validated["disposition"],
    }


def blob_lookup_path_for_key(idempotency_key: str) -> str:
    """Deterministic Blob lookup path `work/by-key/<sha256(key)>.json` in the queue/blob container."""
    key = validate_idempotency_key(idempotency_key)
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    return f"work/by-key/{digest}.json"


def blob_receipt_prefix(supervisor_id: str) -> str:
    """Deterministic Blob prefix `work/receipts/<sha256(supervisor_id)>/` in the queue/blob container."""
    sup = validate_supervisor_id(supervisor_id)
    digest = hashlib.sha256(sup.encode("utf-8")).hexdigest()
    return f"work/receipts/{digest}/"


def blob_receipt_path(supervisor_id: str, seq: int) -> str:
    """Deterministic 20-digit zero-padded Blob path `work/receipts/<sha256(sup)>/<seq:020d>.json`."""
    if not _check_nat(seq) or int(seq) < 1:
        raise CodecError("invalid_ack_sequence", "receipt seq must be an integer >= 1")
    return f"{blob_receipt_prefix(supervisor_id)}{int(seq):020d}.json"


def blob_ack_cursor_path(supervisor_id: str) -> str:
    """Deterministic Blob path `work/cursors/<sha256(supervisor_id)>.json` for acknowledged-up-to cursor."""
    sup = validate_supervisor_id(supervisor_id)
    digest = hashlib.sha256(sup.encode("utf-8")).hexdigest()
    return f"work/cursors/{digest}.json"


def validate_ack_cursor(obj: object) -> dict:
    """Strictly validate a `workspec.cursor.v1` Blob cursor record."""
    if not isinstance(obj, dict):
        raise CodecError("missing_required_field", "ack cursor must be a JSON object")
    if obj.get("schema") != ACK_CURSOR_SCHEMA:
        raise CodecError("invalid_schema_version", "unsupported ack cursor schema")
    keys = set(obj.keys())
    if keys - _ACK_CURSOR_KEYS:
        raise CodecError("unknown_field", "unknown field in ack cursor")
    if _ACK_CURSOR_KEYS - keys:
        raise CodecError("missing_required_field", "missing required field in ack cursor")
    validate_supervisor_id(obj["supervisor_id"])
    if not _check_nat(obj["active_generation"]):
        raise CodecError("stale_supervisor_generation", "invalid active_generation in ack cursor")
    if not _check_nat(obj["last_acked_seq"]):
        raise CodecError("invalid_ack_sequence", "invalid last_acked_seq in ack cursor")
    if not isinstance(obj["updated_at"], str):
        raise CodecError("missing_required_field", "invalid updated_at in ack cursor")
    if not _check_nat(obj["updated_epoch_s"]):
        raise CodecError("missing_required_field", "invalid updated_epoch_s in ack cursor")
    return dict(obj)


def work_artifact_blob_path(work_id: str, artifact_path: str, sha256_hex: str) -> str:
    """Shared Floor #116 artifact blob layout: `{work_id}/{sha256}-{safe_rel}` (`/` -> `__`, non-[A-Za-z0-9_.-] -> `_`)."""
    wid = validate_idempotency_key(work_id)
    if not isinstance(sha256_hex, str) or not _SHA256_RE.fullmatch(sha256_hex):
        raise CodecError("invalid_brief_digest", "invalid artifact sha256")
    if not isinstance(artifact_path, str) or not artifact_path or artifact_path.startswith("/") or "\\" in artifact_path:
        raise CodecError("unknown_field", "invalid artifact_path")
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in artifact_path):
        raise CodecError("unknown_field", "artifact_path contains control characters")
    segments = artifact_path.split("/")
    if any(not seg or seg in (".", "..") or all(ch == "." for ch in seg) for seg in segments):
        raise CodecError("unknown_field", "artifact_path contains invalid path segment")
    safe_segments = [_SAFE_ART_CHAR_RE.sub("_", seg) for seg in segments]
    safe_rel = "__".join(safe_segments)
    return f"{wid}/{sha256_hex}-{safe_rel}"


def make_child_file_envelope(specs: list[dict]) -> dict:
    if not isinstance(specs, list):
        raise CodecError("missing_required_field", "launches must be a list")
    for s in specs:
        validate_workspec(s)
    return {"schema": ENVELOPE_SCHEMA, "launches": list(specs)}


def validate_envelope(envelope: object, transport_kind: str, blob_loader=None) -> list[dict]:
    """Strictly validate a transport envelope and return its contained `WorkSpec v1` list."""
    if not isinstance(envelope, dict):
        raise CodecError("missing_required_field", "envelope must be a JSON object")
    if envelope.get("schema") != ENVELOPE_SCHEMA:
        raise CodecError("invalid_schema_version", "unsupported envelope schema")
    keys = set(envelope.keys())
    if keys & _FORBIDDEN_ORIGIN_KEYS:
        raise CodecError("unknown_field", "client-asserted origin field forbidden in envelope")

    if transport_kind == "http":
        if keys != _HTTP_ENVELOPE_KEYS:
            raise CodecError("unknown_field" if (keys - _HTTP_ENVELOPE_KEYS) else "missing_required_field", "invalid http envelope keys")
        if envelope.get("transport") != "http":
            raise CodecError("invalid_schema_version", "http envelope transport mismatch")
        validate_workspec(envelope["spec"])
        return [envelope["spec"]]

    if transport_kind == "queue":
        if envelope.get("op") != "admit":
            raise CodecError("invalid_schema_version", "unsupported queue envelope op")
        if keys == _QUEUE_INLINE_ENVELOPE_KEYS:
            validate_workspec(envelope["spec"])
            return [envelope["spec"]]
        if keys == _QUEUE_BLOB_ENVELOPE_KEYS:
            bpath = envelope["spec_blob"]
            bsha = envelope["spec_blob_sha256"]
            if not (isinstance(bpath, str) and bpath.strip() and isinstance(bsha, str) and _SHA256_RE.fullmatch(bsha)):
                raise CodecError("invalid_brief_digest", "invalid spec_blob reference or digest")
            if blob_loader is None:
                raise CodecError("missing_required_field", "blob_loader required to verify spec_blob")
            raw_blob = blob_loader(bpath)
            if not isinstance(raw_blob, bytes):
                raise CodecError("invalid_brief_digest", "blob_loader must return bytes")
            if hashlib.sha256(raw_blob).hexdigest() != bsha:
                raise CodecError("invalid_brief_digest", "spec_blob sha256 mismatch")
            parsed = parse_strict_json(raw_blob)
            validate_workspec(parsed)
            return [parsed]
        if keys - (_QUEUE_INLINE_ENVELOPE_KEYS | _QUEUE_BLOB_ENVELOPE_KEYS):
            raise CodecError("unknown_field", "unknown field in queue envelope")
        raise CodecError("missing_required_field", "queue envelope missing spec or spec_blob")

    if transport_kind == "child_file":
        if keys != _CHILD_FILE_ENVELOPE_KEYS:
            raise CodecError("unknown_field" if (keys - _CHILD_FILE_ENVELOPE_KEYS) else "missing_required_field", "invalid child_file envelope keys")
        launches = envelope.get("launches")
        if not isinstance(launches, list):
            raise CodecError("missing_required_field", "launches must be a list")
        for item in launches:
            validate_workspec(item)
        return list(launches)

    raise CodecError("invalid_schema_version", "unknown transport_kind")


def validate_idempotency_key(idempotency_key: object) -> str:
    """Validate a `workspec.v1` identifier (`[A-Za-z0-9._:-]{1,128}`, never dot-only like `.` or `..`)."""
    if not _is_valid_id(idempotency_key):
        raise CodecError("missing_required_field", "invalid idempotency_key")
    return str(idempotency_key)


def validate_supervisor_id(supervisor_id: object) -> str:
    """Validate a supervisor identifier (`[A-Za-z0-9._:-]{1,128}`, never dot-only)."""
    if not _is_valid_id(supervisor_id):
        raise CodecError("unauthorized_origin", "invalid supervisor_id")
    return str(supervisor_id)


def make_supervisor_register_envelope(
    *,
    supervisor_id: str,
    registration_id: str,
    takeover: bool = False,
    expected_generation: int | None = None,
) -> dict:
    """Build and strictly validate a `workspec.supervisor_register.v1` envelope.

    Clients cannot choose a generation (`generation` is forbidden). `registration_id`
    is required and stable per supervisor installation; `takeover=True` requires
    `expected_generation` equal to the current active generation.
    """
    env: dict = {
        "schema": SUPERVISOR_REGISTER_SCHEMA,
        "supervisor_id": supervisor_id,
        "registration_id": registration_id,
    }
    if takeover:
        env["takeover"] = True
    if expected_generation is not None:
        env["expected_generation"] = expected_generation
    return validate_supervisor_register_envelope(env)


def validate_supervisor_register_envelope(obj: object) -> dict:
    """Strictly validate a `workspec.supervisor_register.v1` registration request."""
    if not isinstance(obj, dict):
        raise CodecError("missing_required_field", "supervisor register envelope must be a JSON object")
    if obj.get("schema") != SUPERVISOR_REGISTER_SCHEMA:
        raise CodecError("invalid_schema_version", "unsupported supervisor register schema")
    keys = set(obj.keys())
    if keys - _SUPERVISOR_REGISTER_ALL_KEYS:
        raise CodecError("unknown_field", "unknown field in supervisor register envelope")
    if _SUPERVISOR_REGISTER_REQUIRED_KEYS - keys:
        raise CodecError("missing_required_field", "missing required field in supervisor register envelope")
    sup_id = validate_supervisor_id(obj["supervisor_id"])
    reg_id = obj["registration_id"]
    if not _is_valid_id(reg_id):
        raise CodecError("missing_required_field", "invalid registration_id in supervisor register envelope")
    takeover = obj.get("takeover", False)
    if not isinstance(takeover, bool):
        raise CodecError("unknown_field", "takeover must be a boolean")
    out: dict = {
        "schema": SUPERVISOR_REGISTER_SCHEMA,
        "supervisor_id": sup_id,
        "registration_id": reg_id,
    }
    if "takeover" in obj:
        out["takeover"] = takeover
    if "expected_generation" in obj:
        exp_gen = obj["expected_generation"]
        if not _check_nat(exp_gen):
            raise CodecError("stale_supervisor_generation", "expected_generation must be a non-negative integer")
        if takeover and exp_gen < 1:
            raise CodecError("stale_supervisor_generation", "takeover requires expected_generation >= 1")
        out["expected_generation"] = int(exp_gen)
    elif takeover:
        raise CodecError("stale_supervisor_generation", "takeover requires expected_generation")
    return out


def make_ack_envelope(
    *,
    supervisor_id: str,
    supervisor_generation: int,
    result_id: str,
    work_id: str,
    seq: int,
    disposition: str,
) -> dict:
    """Build and strictly validate a `workspec.ack.v1` supervisor acknowledgment envelope."""
    env = {
        "schema": ACK_SCHEMA,
        "supervisor_id": supervisor_id,
        "supervisor_generation": supervisor_generation,
        "result_id": result_id,
        "work_id": work_id,
        "seq": seq,
        "disposition": disposition,
    }
    return validate_ack_envelope(env)


def validate_ack_envelope(ack: object) -> dict:
    """Strictly validate a `workspec.ack.v1` object (`onlyKeys`, positive gen/seq, closed disposition)."""
    if not isinstance(ack, dict):
        raise CodecError("missing_required_field", "ack envelope must be a JSON object")
    if ack.get("schema") != ACK_SCHEMA:
        raise CodecError("invalid_schema_version", "unsupported ack envelope schema")
    keys = set(ack.keys())
    if keys != _ACK_ENVELOPE_KEYS:
        raise CodecError("unknown_field" if (keys - _ACK_ENVELOPE_KEYS) else "missing_required_field", "invalid ack envelope keys")
    sup_id = ack["supervisor_id"]
    res_id = ack["result_id"]
    work_id = ack["work_id"]
    if not _is_valid_id(sup_id):
        raise CodecError("unauthorized_origin", "invalid supervisor_id in ack envelope")
    if not (_is_valid_id(res_id) and _is_valid_id(work_id)):
        raise CodecError("invalid_ack_sequence", "invalid result_id or work_id in ack envelope")
    sup_gen = ack["supervisor_generation"]
    if not _check_nat(sup_gen) or sup_gen < 1:
        raise CodecError("stale_supervisor_generation", "supervisor_generation must be a positive integer")
    seq = ack["seq"]
    if not _check_nat(seq) or seq < 1:
        raise CodecError("invalid_ack_sequence", "seq must be a positive integer")
    disp = ack["disposition"]
    if not isinstance(disp, str) or disp not in ACK_DISPOSITIONS:
        raise CodecError("invalid_ack_sequence", "invalid ack disposition")
    return {
        "schema": ACK_SCHEMA,
        "supervisor_id": sup_id,
        "supervisor_generation": int(sup_gen),
        "result_id": res_id,
        "work_id": work_id,
        "seq": int(seq),
        "disposition": disp,
    }


def validate_lookup_response(obj: object) -> dict:
    """Strictly validate a `workspec.lookup.v1` point-read lookup response."""
    if not isinstance(obj, dict):
        raise CodecError("missing_required_field", "lookup response must be a JSON object")
    if obj.get("schema") != LOOKUP_SCHEMA:
        raise CodecError("invalid_schema_version", "unsupported lookup response schema")
    keys = set(obj.keys())
    if keys - _LOOKUP_ALL_KEYS:
        raise CodecError("unknown_field", "unknown field in lookup response")
    if _LOOKUP_REQUIRED_KEYS - keys:
        raise CodecError("missing_required_field", "missing required field in lookup response")
    status = obj["lookup_status"]
    if not isinstance(status, str) or status not in _LOOKUP_STATUS_VALUES:
        raise CodecError("invalid_schema_version", "invalid lookup_status value")
    validate_idempotency_key(obj["idempotency_key"])
    for str_key in ("work_id", "state", "spec_sha256", "first_operation_id", "last_operation_id", "resolved_rev", "result_id"):
        if not isinstance(obj[str_key], str):
            raise CodecError("missing_required_field", "invalid string field in lookup response")
    if "error_code" in obj and not isinstance(obj["error_code"], str):
        raise CodecError("missing_required_field", "invalid error_code in lookup response")
    if "updated_at" in obj and not isinstance(obj["updated_at"], str):
        raise CodecError("missing_required_field", "invalid updated_at in lookup response")
    if "lookup_seq" in obj and (not _check_nat(obj["lookup_seq"]) or obj["lookup_seq"] < 1):
        raise CodecError("invalid_state_transition", "lookup_seq must be an integer >= 1")
    if "updated_epoch_s" in obj and not _check_nat(obj["updated_epoch_s"]):
        raise CodecError("invalid_state_transition", "updated_epoch_s must be a non-negative integer")
    if status == "admitted":
        if not _is_valid_id(obj["work_id"]):
            raise CodecError("missing_required_field", "admitted lookup missing valid work_id")
        if not _SHA256_RE.fullmatch(obj["spec_sha256"]):
            raise CodecError("invalid_brief_digest", "admitted lookup missing valid spec_sha256")
        if obj["state"] not in _WORK_LIFECYCLE_STATES or obj["state"] == "indeterminate":
            raise CodecError("invalid_state_transition", "admitted lookup has invalid work state")
    return dict(obj)


def validate_artifact_result_receipt(obj: object) -> dict:
    """Strictly validate a `workspec.result.artifact.v1` durable artifact result receipt.

    Keeps `workspec.result.v1` byte-for-byte separate. Enforces closed keys,
    `terminal_state` in `{"delivered", "failed", "cancelled", "indeterminate"}`
    (never `"landed"`), `proof` without `landed_sha`, artifact SHA-256 entries,
    and named `optional_outcomes`.
    """
    if not isinstance(obj, dict):
        raise CodecError("missing_required_field", "artifact result receipt must be a JSON object")
    if obj.get("schema") != ARTIFACT_RESULT_SCHEMA:
        raise CodecError("invalid_schema_version", "unsupported artifact result receipt schema")
    keys = set(obj.keys())
    if keys - _ARTIFACT_RESULT_ALL_KEYS:
        raise CodecError("unknown_field", "unknown field in artifact result receipt")
    if _ARTIFACT_RESULT_REQUIRED_KEYS - keys:
        raise CodecError("missing_required_field", "missing required field in artifact result receipt")
    if not _is_valid_id(obj["result_id"]):
        raise CodecError("missing_required_field", "invalid result_id in artifact result receipt")
    if not _is_valid_id(obj["work_id"]):
        raise CodecError("missing_required_field", "invalid work_id in artifact result receipt")
    if obj["origin"] not in _ORIGIN_VALUES:
        raise CodecError("unauthorized_origin", "invalid origin in artifact result receipt")
    if not (isinstance(obj["owner"], str) and obj["owner"].strip()):
        raise CodecError("unauthorized_origin", "invalid owner in artifact result receipt")
    if not _is_valid_id(obj["supervisor_id"]):
        raise CodecError("unauthorized_origin", "invalid supervisor_id in artifact result receipt")
    if not _check_nat(obj["supervisor_generation"]) or obj["supervisor_generation"] < 1:
        raise CodecError("stale_supervisor_generation", "invalid supervisor_generation in artifact result receipt")
    if not _check_nat(obj["seq"]) or obj["seq"] < 1:
        raise CodecError("invalid_ack_sequence", "invalid seq in artifact result receipt")
    tstate = obj["terminal_state"]
    if tstate not in _ARTIFACT_TERMINAL_STATES:
        raise CodecError("invalid_state_transition", "invalid terminal_state in artifact result receipt")
    if not isinstance(obj["consumed"], bool):
        raise CodecError("missing_required_field", "consumed must be a boolean in artifact result receipt")
    if not isinstance(obj["summary"], str) or not isinstance(obj["error_code"], str):
        raise CodecError("missing_required_field", "summary and error_code must be strings")

    proof = obj["proof"]
    if not isinstance(proof, dict) or set(proof.keys()) != _ARTIFACT_PROOF_KEYS:
        raise CodecError("proof_missing_or_invalid", "invalid proof keys in artifact result receipt")
    if (
        proof["requirement"] != "artifact_verified"
        or not isinstance(proof["satisfied"], bool)
        or not isinstance(proof["candidate_sha256"], str)
        or not isinstance(proof["sources_sha256"], str)
        or not _check_nat(proof["round_num"])
    ):
        raise CodecError("proof_missing_or_invalid", "invalid proof field types in artifact result receipt")
    cand_sha = proof["candidate_sha256"]
    src_sha = proof["sources_sha256"]
    if cand_sha and not _SHA256_RE.fullmatch(cand_sha):
        raise CodecError("proof_missing_or_invalid", "invalid proof.candidate_sha256")
    if src_sha and not _SHA256_RE.fullmatch(src_sha):
        raise CodecError("proof_missing_or_invalid", "invalid proof.sources_sha256")
    if tstate == "delivered":
        if not proof["satisfied"] or not cand_sha or not src_sha or proof["round_num"] < 1:
            raise CodecError("proof_missing_or_invalid", "delivered receipt requires satisfied proof and valid digests")
    elif proof["satisfied"]:
        raise CodecError("proof_missing_or_invalid", "non-delivered artifact receipt cannot carry proof.satisfied=true")

    artifacts = obj["artifacts"]
    if not isinstance(artifacts, list):
        raise CodecError("missing_required_field", "artifacts must be a list in artifact result receipt")
    seen_art_names: set[str] = set()
    for art in artifacts:
        if not isinstance(art, dict) or set(art.keys()) != _ARTIFACT_ENTRY_KEYS:
            raise CodecError("missing_required_field", "invalid artifact entry in artifact result receipt")
        if (
            not (isinstance(art["name"], str) and _ARTIFACT_NAME_RE.fullmatch(art["name"]) and not all(ch == "." for ch in art["name"]))
            or not (isinstance(art["sha256"], str) and _SHA256_RE.fullmatch(art["sha256"]))
            or not _check_nat(art["bytes"])
            or not (isinstance(art["blob_ref"], str) and art["blob_ref"].strip())
        ):
            raise CodecError("invalid_brief_digest", "invalid artifact entry values in artifact result receipt")
        if tstate == "delivered" and art["bytes"] < 1:
            raise CodecError("proof_missing_or_invalid", "delivered artifact must be non-empty")
        if art["name"] in seen_art_names:
            raise CodecError("proof_missing_or_invalid", "duplicate artifact name in artifact result receipt")
        seen_art_names.add(art["name"])
        bref = art["blob_ref"].strip()
        bsegs = [s for s in bref.split("/") if s]
        if (
            bref.startswith("/")
            or "://" in bref
            or "?" in bref
            or "#" in bref
            or len(bsegs) < 2
            or any(s in (".", "..") for s in bsegs)
            or bsegs[0] != obj["work_id"]
        ):
            raise CodecError("unauthorized_origin", "artifact blob_ref must be a relative path under receipt work_id")
    if tstate == "delivered":
        if not artifacts:
            raise CodecError("proof_missing_or_invalid", "delivered artifact receipt requires at least one artifact")
        norm_pkg = sorted([[a["name"], a["sha256"]] for a in artifacts])
        expected_cand_sha = hashlib.sha256(
            json.dumps(norm_pkg, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
        ).hexdigest()
        if cand_sha != expected_cand_sha:
            raise CodecError("proof_missing_or_invalid", "proof.candidate_sha256 does not match delivered artifacts")

    opt_outcomes = obj["optional_outcomes"]
    if not isinstance(opt_outcomes, list):
        raise CodecError("missing_required_field", "optional_outcomes must be a list")
    for oo in opt_outcomes:
        if not isinstance(oo, dict) or set(oo.keys()) != _OPTIONAL_OUTCOME_KEYS:
            raise CodecError("missing_required_field", "invalid optional_outcomes entry")
        if not (isinstance(oo["check_id"], str) and oo["check_id"].strip()) or oo["status"] not in _OPTIONAL_OUTCOME_STATUSES:
            raise CodecError("missing_required_field", "invalid optional_outcomes values")

    return dict(obj)


def validate_result_receipt(obj: object) -> dict:
    """Strictly validate a `workspec.result.v1` or `workspec.result.artifact.v1` durable result receipt."""
    if not isinstance(obj, dict):
        raise CodecError("missing_required_field", "result receipt must be a JSON object")
    if obj.get("schema") == ARTIFACT_RESULT_SCHEMA:
        return validate_artifact_result_receipt(obj)
    if obj.get("schema") != RESULT_SCHEMA:
        raise CodecError("invalid_schema_version", "unsupported result receipt schema")
    keys = set(obj.keys())
    if keys - _RESULT_ALL_KEYS:
        raise CodecError("unknown_field", "unknown field in result receipt")
    if _RESULT_REQUIRED_KEYS - keys:
        raise CodecError("missing_required_field", "missing required field in result receipt")
    if not _is_valid_id(obj["result_id"]):
        raise CodecError("missing_required_field", "invalid result_id in result receipt")
    if not _is_valid_id(obj["work_id"]):
        raise CodecError("missing_required_field", "invalid work_id in result receipt")
    if obj["origin"] not in _ORIGIN_VALUES:
        raise CodecError("unauthorized_origin", "invalid origin in result receipt")
    if not (isinstance(obj["owner"], str) and obj["owner"].strip()):
        raise CodecError("unauthorized_origin", "invalid owner in result receipt")
    if not _is_valid_id(obj["supervisor_id"]):
        raise CodecError("unauthorized_origin", "invalid supervisor_id in result receipt")
    if not _check_nat(obj["supervisor_generation"]) or obj["supervisor_generation"] < 1:
        raise CodecError("stale_supervisor_generation", "invalid supervisor_generation in result receipt")
    if not _check_nat(obj["seq"]) or obj["seq"] < 1:
        raise CodecError("invalid_ack_sequence", "invalid seq in result receipt")
    if obj["terminal_state"] not in _TERMINAL_RECEIPT_STATES:
        raise CodecError("invalid_state_transition", "invalid terminal_state in result receipt")
    if not isinstance(obj["consumed"], bool):
        raise CodecError("missing_required_field", "consumed must be a boolean in result receipt")
    proof = obj["proof"]
    if not isinstance(proof, dict) or _PROOF_REQUIRED_KEYS - set(proof.keys()):
        raise CodecError("missing_required_field", "invalid proof object in result receipt")
    if (
        proof.get("requirement") not in _PROOF_REQUIREMENTS
        or not isinstance(proof.get("satisfied"), bool)
        or not isinstance(proof.get("evidence_sha256"), str)
        or not isinstance(proof.get("landed_sha"), str)
    ):
        raise CodecError("proof_missing_or_invalid", "invalid proof field types in result receipt")
    ev_sha = proof["evidence_sha256"]
    if ev_sha and not _SHA256_RE.fullmatch(ev_sha):
        raise CodecError("proof_missing_or_invalid", "invalid proof.evidence_sha256 in result receipt")
    expected_rid = compute_result_id(obj["work_id"], int(obj["seq"]), obj["terminal_state"], ev_sha)
    if obj["result_id"] != expected_rid:
        raise CodecError("ack_conflict", "result_id does not match derived receipt identity")
    present_fu = keys & _RESULT_LINKED_FOLLOWUP_KEYS
    if present_fu:
        if present_fu != _RESULT_LINKED_FOLLOWUP_KEYS:
            raise CodecError("missing_required_field", "linked follow-up fields must all be present together")
        r_wid = obj["resolves_work_id"]
        r_rid = obj["resolves_result_id"]
        r_state = obj["resolves_terminal_state"]
        r_kind = obj["resolution_kind"]
        if not _is_valid_id(r_wid) or r_wid != obj["work_id"]:
            raise CodecError("ack_conflict", "resolves_work_id must match work_id")
        if not _is_valid_id(r_rid) or r_rid == obj["result_id"]:
            raise CodecError("ack_conflict", "resolves_result_id must be a distinct valid result_id")
        if r_state not in _RESOLVES_TERMINAL_STATES:
            raise CodecError("invalid_state_transition", "resolves_terminal_state must be cancelled or indeterminate")
        if r_kind not in _RESOLUTION_KINDS:
            raise CodecError("invalid_state_transition", "unsupported resolution_kind in result receipt")
        if r_state == "cancelled" and obj["terminal_state"] == "done":
            raise CodecError("invalid_state_transition", "cancelled job follow-up cannot carry done")
        if r_kind == "late_observed_land":
            if not proof["landed_sha"].strip():
                raise CodecError("proof_missing_or_invalid", "late_observed_land requires proof.landed_sha")
        elif r_kind == "confirmed_absent":
            if obj["terminal_state"] == "done" or proof["landed_sha"].strip():
                raise CodecError("invalid_state_transition", "confirmed_absent cannot carry done or landed_sha")
    artifacts = obj["artifacts"]
    if not isinstance(artifacts, list):
        raise CodecError("missing_required_field", "artifacts must be a list in result receipt")
    for art in artifacts:
        if not isinstance(art, dict) or _ARTIFACT_REQUIRED_KEYS - set(art.keys()):
            raise CodecError("missing_required_field", "invalid artifact entry in result receipt")
        if (
            not isinstance(art["path"], str)
            or not isinstance(art["sha256"], str)
            or not _SHA256_RE.fullmatch(art["sha256"])
            or not _check_nat(art["bytes"])
        ):
            raise CodecError("invalid_brief_digest", "invalid artifact field values in result receipt")
    return dict(obj)


def validate_cancel_response(obj: object) -> dict:
    """Strictly validate a `POST /v1/work/admissions/<work_id>/cancel` response."""
    if not isinstance(obj, dict):
        raise CodecError("missing_required_field", "cancel response must be a JSON object")
    decision = obj.get("decision")
    if decision == "apply_cancel":
        wid = obj.get("work_id")
        state = obj.get("state")
        tp = obj.get("terminal_preserved")
        cids = obj.get("cancelled_ids")
        if not _is_valid_id(wid):
            raise CodecError("missing_required_field", "invalid work_id in cancel response")
        if not (isinstance(state, str) and state in _WORK_LIFECYCLE_STATES):
            raise CodecError("invalid_state_transition", "invalid state in cancel response")
        if not isinstance(tp, bool):
            raise CodecError("missing_required_field", "terminal_preserved must be boolean in cancel response")
        if not isinstance(cids, list) or not all(isinstance(x, str) for x in cids):
            raise CodecError("missing_required_field", "cancelled_ids must be a list of strings")
        return {
            "decision": "apply_cancel",
            "work_id": wid,
            "state": state,
            "terminal_preserved": tp,
            "cancelled_ids": list(cids),
            "error_code": str(obj.get("error_code") or ""),
        }
    if decision == "reject":
        err = obj.get("error_code")
        if not isinstance(err, str) or not err.strip():
            raise CodecError("missing_required_field", "missing error_code in reject cancel response")
        return {"decision": "reject", "error_code": err}
    raise CodecError("invalid_state_transition", "invalid decision in cancel response")


WAIT_SCHEMA = "workspec.wait.v1"
WAIT_ANSWER_SCHEMA = "workspec.wait_answer.v1"
WAIT_CAUSES = frozenset({
    "hold",
    "trunk_contention",
    "reviewer_unavailable",
    "undecided_group",
    "repeated_noop_repair",
    "limit_reached",
    "unknown_failure",
})
WAIT_LIMIT_KINDS = frozenset({
    "deadline_reached",
    "budget_exhausted",
    "turn_allowance_spent",
    "fuse_spent",
    "explicit_stop",
    "approval_revoked",
})
WAIT_STATUSES = frozenset({"open_auto", "open_promoted"})
WAIT_ANSWER_DISPOSITIONS = frozenset({"retry", "cancel", "accept", "edit", "reject", "dated_not_now"})
WAIT_ANSWER_CARRIERS = frozenset({"person", "requester"})

_WAIT_KEYS = frozenset({
    "schema",
    "work_id",
    "wait_id",
    "occurrence",
    "epoch",
    "cause",
    "status",
    "wake_at",
    "candidate_expires_at",
    "candidate_sha",
    "target_branch",
    "resumptions_used",
    "max_resumptions",
    "dedup_key",
    "evidence",
    "msg_sha256",
})
_WAIT_EVIDENCE_KEYS = frozenset({"error_code", "rounds_used", "artifact_ref"})
_WAIT_ANSWER_KEYS = frozenset({
    "schema",
    "work_id",
    "wait_id",
    "epoch",
    "answer_id",
    "disposition",
    "carrier",
    "simulated",
    "expected_candidate_sha",
    "expected_target_branch",
    "payload",
    "msg_sha256",
})
_SHA1_HEX_RE = re.compile(r"^[0-9a-f]{40}$")


def _wait_canonical_sha256(body_without_digest: dict) -> str:
    raw = json.dumps(
        body_without_digest,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def compute_wait_id(work_id: str, cause: str, occurrence: int) -> str:
    """Deterministic `wait_id` excluding `epoch`: `wait_<sha256(work_id:cause:occurrence)[:16]>`."""
    if not _is_valid_id(work_id):
        raise CodecError("invalid_work_id", "invalid work_id for wait_id")
    if not isinstance(cause, str) or cause not in WAIT_CAUSES:
        raise CodecError("invalid_wait_cause", "invalid cause for wait_id")
    if not _check_nat(occurrence) or occurrence < 1:
        raise CodecError("invalid_occurrence", "occurrence must be an integer >= 1")
    digest = hashlib.sha256(f"{work_id}:{cause}:{occurrence}".encode("utf-8")).hexdigest()[:16]
    return f"wait_{digest}"


def validate_wait_event(obj: object) -> dict:
    """Strictly validate a closed `workspec.wait.v1` non-terminal wait event."""
    if not isinstance(obj, dict):
        raise CodecError("missing_required_field", "wait event must be a JSON object")
    if obj.get("schema") != WAIT_SCHEMA:
        raise CodecError("invalid_schema", "unsupported wait event schema")
    keys = set(obj.keys())
    if keys - _WAIT_KEYS:
        raise CodecError("unknown_field", "unknown field in workspec.wait.v1")
    if _WAIT_KEYS - keys:
        raise CodecError("missing_required_field", "missing required field in workspec.wait.v1")
    wid = obj["work_id"]
    if not _is_valid_id(wid):
        raise CodecError("invalid_work_id", "invalid work_id in workspec.wait.v1")
    cause = obj["cause"]
    if not isinstance(cause, str) or cause not in WAIT_CAUSES:
        raise CodecError("invalid_wait_cause", "invalid cause in workspec.wait.v1")
    occ = obj["occurrence"]
    if not _check_nat(occ) or occ < 1:
        raise CodecError("invalid_occurrence", "occurrence must be an integer >= 1")
    expected_wait_id = compute_wait_id(wid, cause, occ)
    if obj["wait_id"] != expected_wait_id:
        raise CodecError("invalid_wait_id", "wait_id must equal wait_<sha256(work_id:cause:occurrence)[:16]>")
    epoch = obj["epoch"]
    if not _check_nat(epoch) or epoch < 1:
        raise CodecError("invalid_epoch", "epoch must be an integer >= 1")
    status = obj["status"]
    if not isinstance(status, str) or status not in WAIT_STATUSES:
        raise CodecError("invalid_wait_status", "status must be open_auto or open_promoted")
    wake_at = obj["wake_at"]
    cand_exp = obj["candidate_expires_at"]
    if not (_check_nat(wake_at) and _check_nat(cand_exp)) or not (wake_at < cand_exp):
        raise CodecError("invalid_wake_window", "wake_at must be strictly before candidate_expires_at")
    cand_sha = obj["candidate_sha"]
    if not isinstance(cand_sha, str) or (cand_sha != "" and not _SHA1_HEX_RE.fullmatch(cand_sha)):
        raise CodecError("invalid_candidate_sha", "candidate_sha must be 40-hex or empty")
    tbranch = obj["target_branch"]
    if not isinstance(tbranch, str):
        raise CodecError("invalid_target_branch", "target_branch must be a string")
    res_used = obj["resumptions_used"]
    max_res = obj["max_resumptions"]
    if not (_check_nat(res_used) and _check_nat(max_res)) or max_res < 1:
        raise CodecError("invalid_resumptions", "resumptions_used >= 0 and max_resumptions >= 1 required")
    dedup_key = obj["dedup_key"]
    if not isinstance(dedup_key, str) or not dedup_key.startswith(f"wait:{expected_wait_id}:{epoch}:"):
        raise CodecError("invalid_dedup_key", "dedup_key must start with wait:<wait_id>:<epoch>:")
    ev = obj["evidence"]
    if not isinstance(ev, dict) or set(ev.keys()) != _WAIT_EVIDENCE_KEYS:
        raise CodecError("invalid_evidence", "evidence must have exact keys error_code, rounds_used, artifact_ref")
    if (
        not isinstance(ev["error_code"], str)
        or not _check_nat(ev["rounds_used"])
        or not isinstance(ev["artifact_ref"], str)
    ):
        raise CodecError("invalid_evidence", "invalid evidence field types")
    if cause == "limit_reached" and ev["error_code"] not in WAIT_LIMIT_KINDS:
        raise CodecError(
            "invalid_limit_kind",
            "limit_reached requires typed evidence.error_code in WAIT_LIMIT_KINDS",
        )
    msg_sha = obj["msg_sha256"]
    if not isinstance(msg_sha, str) or not _SHA256_RE.fullmatch(msg_sha):
        raise CodecError("invalid_msg_digest", "invalid msg_sha256 format")
    body = {k: v for k, v in obj.items() if k != "msg_sha256"}
    if _wait_canonical_sha256(body) != msg_sha:
        raise CodecError("invalid_msg_digest", "msg_sha256 mismatch")
    return dict(obj)


def build_wait_event(
    *,
    work_id: str,
    cause: str,
    occurrence: int,
    epoch: int,
    status: str,
    wake_at: int,
    candidate_expires_at: int,
    candidate_sha: str,
    target_branch: str,
    resumptions_used: int,
    max_resumptions: int,
    wake_reason: str,
    evidence: dict,
) -> dict:
    """Build and strictly validate a sealed `workspec.wait.v1` event."""
    w_id = compute_wait_id(work_id, cause, occurrence)
    body = {
        "schema": WAIT_SCHEMA,
        "work_id": work_id,
        "wait_id": w_id,
        "occurrence": occurrence,
        "epoch": epoch,
        "cause": cause,
        "status": status,
        "wake_at": wake_at,
        "candidate_expires_at": candidate_expires_at,
        "candidate_sha": candidate_sha,
        "target_branch": target_branch,
        "resumptions_used": resumptions_used,
        "max_resumptions": max_resumptions,
        "dedup_key": f"wait:{w_id}:{epoch}:{wake_reason}",
        "evidence": dict(evidence),
    }
    body["msg_sha256"] = _wait_canonical_sha256(body)
    return validate_wait_event(body)


def validate_wait_answer(obj: object) -> dict:
    """Strictly validate a closed `workspec.wait_answer.v1` Governance -> Floor answer envelope."""
    if not isinstance(obj, dict):
        raise CodecError("missing_required_field", "wait answer must be a JSON object")
    if obj.get("schema") != WAIT_ANSWER_SCHEMA:
        raise CodecError("invalid_schema", "unsupported wait answer schema")
    keys = set(obj.keys())
    if keys - _WAIT_ANSWER_KEYS:
        raise CodecError("unknown_field", "unknown field in workspec.wait_answer.v1")
    if _WAIT_ANSWER_KEYS - keys:
        raise CodecError("missing_required_field", "missing required field in workspec.wait_answer.v1")
    if not _is_valid_id(obj["work_id"]):
        raise CodecError("invalid_work_id", "invalid work_id in workspec.wait_answer.v1")
    if not _is_valid_id(obj["wait_id"]) or not str(obj["wait_id"]).startswith("wait_"):
        raise CodecError("invalid_wait_id", "invalid wait_id in workspec.wait_answer.v1")
    if not _check_nat(obj["epoch"]) or obj["epoch"] < 1:
        raise CodecError("invalid_epoch", "epoch must be an integer >= 1")
    if not _is_valid_id(obj["answer_id"]):
        raise CodecError("invalid_answer_id", "invalid answer_id in workspec.wait_answer.v1")
    disp = obj["disposition"]
    if not isinstance(disp, str) or disp not in WAIT_ANSWER_DISPOSITIONS:
        raise CodecError("invalid_disposition", "disposition must be one of retry, cancel, accept, edit, reject, dated_not_now")
    carrier = obj["carrier"]
    if not isinstance(carrier, str) or carrier not in WAIT_ANSWER_CARRIERS:
        raise CodecError("invalid_carrier", "carrier must be person or requester")
    if not isinstance(obj["simulated"], bool):
        raise CodecError("invalid_simulated", "simulated must be a boolean")
    exp_sha = obj["expected_candidate_sha"]
    if not isinstance(exp_sha, str) or (exp_sha != "" and not _SHA1_HEX_RE.fullmatch(exp_sha)):
        raise CodecError("invalid_candidate_sha", "expected_candidate_sha must be 40-hex or empty")
    if not isinstance(obj["expected_target_branch"], str):
        raise CodecError("invalid_target_branch", "expected_target_branch must be a string")
    payload = obj["payload"]
    if not isinstance(payload, dict):
        raise CodecError("invalid_payload", "payload must be a JSON object")
    if disp in ("retry", "cancel", "accept", "reject"):
        if payload != {}:
            raise CodecError("invalid_payload", f"payload must be empty object for {disp}")
    elif disp == "dated_not_now":
        if set(payload.keys()) != {"wake_at"} or not _check_nat(payload["wake_at"]) or payload["wake_at"] < 1:
            raise CodecError("invalid_payload", "dated_not_now payload must be {wake_at: int >= 1}")
    elif disp == "edit":
        if set(payload.keys()) != {"delta_brief"} or not isinstance(payload["delta_brief"], str) or not payload["delta_brief"].strip():
            raise CodecError("invalid_payload", "edit payload must be {delta_brief: non-empty str}")
    msg_sha = obj["msg_sha256"]
    if not isinstance(msg_sha, str) or not _SHA256_RE.fullmatch(msg_sha):
        raise CodecError("invalid_msg_digest", "invalid msg_sha256 format")
    body = {k: v for k, v in obj.items() if k != "msg_sha256"}
    if _wait_canonical_sha256(body) != msg_sha:
        raise CodecError("invalid_msg_digest", "msg_sha256 mismatch")
    return dict(obj)


def build_wait_answer(
    *,
    work_id: str,
    wait_id: str,
    epoch: int,
    answer_id: str,
    disposition: str,
    carrier: str,
    simulated: bool,
    expected_candidate_sha: str,
    expected_target_branch: str,
    payload: dict | None = None,
) -> dict:
    """Build and strictly validate a sealed `workspec.wait_answer.v1` envelope."""
    body = {
        "schema": WAIT_ANSWER_SCHEMA,
        "work_id": work_id,
        "wait_id": wait_id,
        "epoch": epoch,
        "answer_id": answer_id,
        "disposition": disposition,
        "carrier": carrier,
        "simulated": simulated,
        "expected_candidate_sha": expected_candidate_sha,
        "expected_target_branch": expected_target_branch,
        "payload": dict(payload or {}),
    }
    body["msg_sha256"] = _wait_canonical_sha256(body)
    return validate_wait_answer(body)
