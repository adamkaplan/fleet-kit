"""Protocol-neutral verification of normalized trusted-Land receipts.

This module performs no IO and does not know a Floor transport shape.  Its
candidate identity must be derived from durable saved result metadata and an
already-verified artifact manifest; verification never receives bundle bytes or
a bundle location.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, fields as dataclass_fields

from fleetkit.exec_client.http_transport import MAX_BUNDLE_ARTIFACT_BYTES

MAX_NORMALIZED_LAND_INPUT_BYTES = 16 * 1024
LAND_DESTINATION = "refs/heads/main"

# One table owns every identity member across the durable candidate, normalized
# receipt, and inactive receiver request.  The derived pair views preserve the
# verifier's established public vocabulary.
LAND_IDENTITY_FIELDS = (
    ("work_id", "work_id", "work_id"),
    ("result_id", "result_id", "result_id"),
    ("repo", "repo", "repo"),
    ("base_sha", "base_sha", "base_sha"),
    ("head_sha", "candidate_head_sha", "head_sha"),
    ("candidate_tree_sha", "candidate_tree_sha", "tree_sha"),
    ("bundle_sha256", "bundle_sha256", "bundle_sha256"),
    ("bundle_bytes", "bundle_bytes", "bytes"),
    ("destination", "destination", "destination"),
)
CANDIDATE_IDENTITY_FIELDS = tuple(
    (candidate_field, receipt_field)
    for candidate_field, receipt_field, _request_field in LAND_IDENTITY_FIELDS
)
REQUEST_IDENTITY_FIELDS = tuple(
    (candidate_field, request_field)
    for candidate_field, _receipt_field, request_field in LAND_IDENTITY_FIELDS
)
LAND_RESULT_REQUIREMENTS = (
    ("disposition", "accepted"),
    ("status", "done"),
    ("exec_role", "coder"),
    ("proof_requirement", "landed_commit"),
    ("proof_satisfied", True),
)
LAND_GRANT_REQUIREMENTS = (
    ("effect_class", "land_gated"),
    ("repo_access", "write"),
    ("landing_policy", "main_gated"),
    ("proof_requirement", "landed_commit"),
)
LAND_REPLAY_FIELDS = ("work_id", "result_id", "repo", "destination")

_CANDIDATE_KEYS = frozenset(field for field, _receipt_field in CANDIDATE_IDENTITY_FIELDS)
_RECEIPT_IDENTITY_KEYS = frozenset(receipt_field for _field, receipt_field in CANDIDATE_IDENTITY_FIELDS)
_PENDING_RECEIPT_KEYS = _RECEIPT_IDENTITY_KEYS | frozenset({"state"})
_RECEIPT_KEYS = _PENDING_RECEIPT_KEYS | frozenset({
    "landed_sha",
    "landed_tree_sha",
    "land_checks_receipt",
    "land_council_receipt",
})
_RECEIPT_REFUSAL_KEYS = _PENDING_RECEIPT_KEYS | frozenset({"refusal_reason"})
_ADAPTER_INPUT_KEYS = frozenset({
    "saved_result",
    "verified_artifact_manifest",
    "original_grant",
    "verified_candidate",
    "expected_repo",
    "destination",
})
_ORIGINAL_GRANT_KEYS = frozenset({
    "work_id",
    "result_id",
    "repo",
    "destination",
}) | frozenset(field for field, _expected in LAND_GRANT_REQUIREMENTS)
_VERIFIED_CANDIDATE_KEYS = frozenset({"head_sha", "tree_sha"})
_REQUEST_KEYS = frozenset(request_field for _field, request_field in REQUEST_IDENTITY_FIELDS) | frozenset({"idempotency_key"})
_REPLY_PENDING_KEYS = _REQUEST_KEYS | frozenset({"state"})
_REPLY_LANDED_KEYS = _REPLY_PENDING_KEYS | frozenset({
    "landed_sha",
    "landed_tree_sha",
    "checks_receipt",
    "council_receipt",
})
_REPLY_REFUSAL_KEYS = _REPLY_PENDING_KEYS | frozenset({"refusal_reason"})
_STATUS_BASE_KEYS = frozenset({"context", "state", "sha", "tree_sha"})
_STATUS_KEYS = _STATUS_BASE_KEYS | frozenset({"description"})
_SAVED_ARTIFACT_KEYS = frozenset({"path", "kind", "sha256", "bytes", "base_sha", "head_sha"})

_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_REPO_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
_SHA1_RE = re.compile(r"^[0-9a-f]{40}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_TREE_PREFIX_RE = re.compile(r"(?:^|[^0-9A-Za-z])tree=([0-9a-f]{12,40})(?![0-9a-f])")
_PENDING_STATES = frozenset({"pending", "unknown"})


class LandReceiptError(Exception):
    """Fixed, bounded trusted-Land verification failure."""

    retryable = False

    def __init__(self, code: str, summary: str, *, retryable: bool | None = None, field: str = ""):
        super().__init__(summary)
        self.code = code
        self.summary = summary
        self.retryable = self.retryable if retryable is None else bool(retryable)
        self.field = field


class LandReceiptPending(LandReceiptError):
    """The exact request is still pending and may be checked again."""

    retryable = True


class LandReceiptRefusal(LandReceiptError):
    """The supplied normalized material cannot prove a successful Land."""


class LandReceiptInputError(LandReceiptRefusal):
    """The normalized boundary was malformed or outside its fixed bounds."""


@dataclass(frozen=True)
class TrustedLandRequest:
    """Closed, operation-neutral identity passed to one injected receiver callable."""

    work_id: str
    result_id: str
    repo: str
    base_sha: str
    head_sha: str
    tree_sha: str
    bundle_sha256: str
    bytes: int
    destination: str
    idempotency_key: str

    def as_dict(self) -> dict:
        """Return only the provisional receiver fields, never artifact data or location."""
        return {
            field.name: getattr(self, field.name)
            for field in dataclass_fields(self)
        }


def _fail(code: str, summary: str, *, field: str = "") -> LandReceiptRefusal:
    return LandReceiptRefusal(code, summary, field=field)


def _is_valid_id(value: object) -> bool:
    return isinstance(value, str) and bool(_ID_RE.fullmatch(value)) and not all(ch == "." for ch in value)


def _bounded(value: object, label: str) -> None:
    try:
        raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    except (TypeError, ValueError, OverflowError, RecursionError):
        raise _fail("land_receipt_input_invalid", f"{label} is not a bounded normalized value") from None
    if len(raw) > MAX_NORMALIZED_LAND_INPUT_BYTES:
        raise _fail("land_receipt_input_too_large", f"{label} exceeds the fixed normalized bound")


def _require_closed_object(value: object, keys: frozenset[str], label: str) -> dict:
    if not isinstance(value, dict):
        raise _fail("land_receipt_input_invalid", f"{label} must be an object")
    if frozenset(value) - keys or keys - frozenset(value):
        raise _fail("land_receipt_input_invalid", f"{label} has invalid keys")
    return value


def _validate_candidate(identity: object) -> dict:
    _bounded(identity, "candidate identity")
    candidate = _require_closed_object(identity, _CANDIDATE_KEYS, "candidate identity")
    strings = ("work_id", "result_id", "repo", "base_sha", "head_sha", "candidate_tree_sha", "bundle_sha256", "destination")
    if not all(isinstance(candidate[key], str) for key in strings):
        raise _fail("land_receipt_input_invalid", "candidate identity has an invalid scalar type")
    if not _is_valid_id(candidate["work_id"]) or not _is_valid_id(candidate["result_id"]):
        raise _fail("land_receipt_input_invalid", "candidate identity is invalid")
    if not _REPO_RE.fullmatch(candidate["repo"]):
        raise _fail("land_receipt_input_invalid", "candidate identity is invalid")
    for key in ("base_sha", "head_sha", "candidate_tree_sha"):
        if not _SHA1_RE.fullmatch(candidate[key]):
            raise _fail("land_receipt_input_invalid", "candidate identity is invalid")
    if not _SHA256_RE.fullmatch(candidate["bundle_sha256"]):
        raise _fail("land_receipt_input_invalid", "candidate identity is invalid")
    size = candidate["bundle_bytes"]
    if (
        isinstance(size, bool)
        or not isinstance(size, int)
        or size <= 0
        or size > MAX_BUNDLE_ARTIFACT_BYTES
    ):
        raise _fail("land_receipt_input_invalid", "candidate identity is invalid")
    if candidate["destination"] != LAND_DESTINATION:
        raise _fail("land_receipt_destination_mismatch", "candidate destination is not the exact trusted-Land route")
    return candidate


def derive_trusted_land_candidate_identity(
    saved_result: object,
    verified_artifact_manifest: object,
    candidate_tree_sha: str,
    *,
    destination: str = LAND_DESTINATION,
) -> dict:
    """Select durable candidate identity without reading or accepting bundle bytes.

    ``saved_result`` is one accepted result-journal entry and
    ``verified_artifact_manifest`` is the single already-verified candidate
    manifest selected from it.  Unknown journal metadata is intentionally out
    of scope; the normalized identity itself is closed and validated below.
    """
    _bounded(saved_result, "saved result")
    _bounded(verified_artifact_manifest, "verified artifact manifest")
    if not isinstance(saved_result, dict) or not isinstance(verified_artifact_manifest, dict):
        raise _fail("land_receipt_input_invalid", "durable candidate source is invalid")
    if frozenset(verified_artifact_manifest) != _SAVED_ARTIFACT_KEYS:
        raise _fail("land_receipt_input_invalid", "verified artifact manifest has invalid keys")
    if (
        verified_artifact_manifest["path"] != "candidate.bundle"
        or verified_artifact_manifest["kind"] != "git_bundle"
    ):
        raise _fail("land_receipt_input_invalid", "durable artifact is not the exact candidate bundle")
    try:
        identity = {
            "work_id": saved_result["work_id"],
            "result_id": saved_result["result_id"],
            "repo": saved_result["repo"],
            "base_sha": verified_artifact_manifest["base_sha"],
            "head_sha": verified_artifact_manifest["head_sha"],
            "candidate_tree_sha": candidate_tree_sha,
            "bundle_sha256": verified_artifact_manifest["sha256"],
            "bundle_bytes": verified_artifact_manifest["bytes"],
            "destination": destination,
        }
    except KeyError:
        raise _fail("land_receipt_input_invalid", "durable candidate source is incomplete") from None
    return dict(_validate_candidate(identity))


def _validate_receipt(receipt: object) -> dict:
    _bounded(receipt, "Land receipt")
    if not isinstance(receipt, dict):
        raise _fail("land_receipt_input_invalid", "Land receipt must be an object")
    state = receipt.get("state")
    if not isinstance(state, str):
        raise _fail("land_receipt_input_invalid", "Land receipt state is invalid", field="state")
    if state in _PENDING_STATES:
        if frozenset(receipt) not in (_PENDING_RECEIPT_KEYS, _RECEIPT_KEYS):
            raise _fail("land_receipt_input_invalid", "Land receipt has invalid keys")
        return receipt
    if state == "landed" or "refusal_reason" not in receipt:
        return _require_closed_object(receipt, _RECEIPT_KEYS, "Land receipt")
    receipt = _require_closed_object(receipt, _RECEIPT_REFUSAL_KEYS, "Land receipt")
    reason = receipt["refusal_reason"]
    if not _is_valid_id(reason):
        raise _fail("land_receipt_input_invalid", "Land receipt refusal reason is invalid", field="refusal_reason")
    return receipt


def _single_status(value: object, label: str) -> dict:
    if isinstance(value, dict):
        return value
    if not isinstance(value, list) or not value:
        raise _fail("land_receipt_status_missing", f"{label} is missing", field=label)
    if len(value) != 1:
        raise _fail("land_receipt_status_duplicate", f"{label} is not unique", field=label)
    if not isinstance(value[0], dict):
        raise _fail("land_receipt_status_mismatch", f"{label} is invalid", field=label)
    return value[0]


def _validate_status(value: object, *, context: str, landed_sha: str, landed_tree_sha: str, checks: bool) -> None:
    label = "land/checks" if checks else "land/council"
    status = _single_status(value, label)
    if frozenset(status) - _STATUS_KEYS or (checks and _STATUS_KEYS - frozenset(status)) or (not checks and _STATUS_BASE_KEYS - frozenset(status)):
        raise _fail("land_receipt_status_mismatch", f"{label} has invalid fields", field=label)
    if status.get("context") != context:
        raise _fail("land_receipt_status_mismatch", f"{label} context is not exact", field=label)
    if status.get("state") != "success":
        raise _fail("land_receipt_status_mismatch", f"{label} is not successful", field=label)
    if status.get("sha") != landed_sha or status.get("tree_sha") != landed_tree_sha:
        raise _fail("land_receipt_status_mismatch", f"{label} is not bound to the landed object", field=label)
    if checks:
        description = status.get("description")
        if not isinstance(description, str):
            raise _fail("land_receipt_status_mismatch", "land/checks description is invalid", field=label)
        matches = _TREE_PREFIX_RE.findall(description)
        if len(matches) != 1 or not landed_tree_sha.startswith(matches[0]):
            raise _fail("land_receipt_status_mismatch", "land/checks description does not name the exact landed tree", field=label)


def verify_trusted_land_receipt(candidate_identity: object, normalized_receipt: object = None) -> dict:
    """Verify one normalized receipt against one bounded durable identity.

    The function never performs IO, reads candidate bytes, or mutates either
    input. Missing, ``pending``, and ``unknown`` replies raise the retryable
    :class:`LandReceiptPending`; every verified or refused outcome is exact.
    """
    candidate = _validate_candidate(candidate_identity)
    if normalized_receipt is None:
        raise LandReceiptPending("land_receipt_not_terminal", "Land receipt is pending")
    receipt = _validate_receipt(normalized_receipt)

    # Compare receipt identity strictly from the one production table before
    # interpreting terminal state or any presentation text.
    for candidate_field, receipt_field in CANDIDATE_IDENTITY_FIELDS:
        candidate_value = candidate[candidate_field]
        receipt_value = receipt[receipt_field]
        if type(receipt_value) is not type(candidate_value) or receipt_value != candidate_value:
            code = "land_receipt_destination_mismatch" if candidate_field == "destination" else "land_receipt_identity_mismatch"
            summary = "Land receipt destination mismatch" if candidate_field == "destination" else f"Land receipt identity mismatch in {candidate_field}"
            raise _fail(code, summary, field=candidate_field)

    state = receipt["state"]
    if state in _PENDING_STATES:
        raise LandReceiptPending("land_receipt_not_terminal", "Land receipt is pending")
    if state != "landed":
        if "refusal_reason" in receipt:
            raise _fail("land_receipt_refused", receipt["refusal_reason"], field="state")
        raise _fail("land_receipt_not_terminal", "Land receipt is not in the accepted terminal state", field="state")

    landed_sha = receipt["landed_sha"]
    landed_tree_sha = receipt["landed_tree_sha"]
    if not isinstance(landed_sha, str) or not _SHA1_RE.fullmatch(landed_sha):
        raise _fail("land_receipt_input_invalid", "landed SHA is invalid", field="landed_sha")
    if not isinstance(landed_tree_sha, str) or not _SHA1_RE.fullmatch(landed_tree_sha):
        raise _fail("land_receipt_tree_mismatch", "landed tree SHA is invalid", field="landed_tree_sha")
    if candidate["candidate_tree_sha"] != landed_tree_sha:
        raise _fail("land_receipt_tree_mismatch", "candidate and landed trees differ", field="landed_tree_sha")

    _validate_status(
        receipt["land_checks_receipt"], context="land/checks",
        landed_sha=landed_sha, landed_tree_sha=landed_tree_sha, checks=True,
    )
    _validate_status(
        receipt["land_council_receipt"], context="land/council",
        landed_sha=landed_sha, landed_tree_sha=landed_tree_sha, checks=False,
    )

    return {
        "schema": "trusted-land.receipt.verified.v1",
        "work_id": candidate["work_id"],
        "result_id": candidate["result_id"],
        "repo": candidate["repo"],
        "base_sha": candidate["base_sha"],
        "candidate_head_sha": candidate["head_sha"],
        "candidate_tree_sha": candidate["candidate_tree_sha"],
        "bundle_sha256": candidate["bundle_sha256"],
        "bundle_bytes": candidate["bundle_bytes"],
        "destination": candidate["destination"],
        "landed_sha": landed_sha,
        "landed_tree_sha": landed_tree_sha,
        "state": "verified",
    }


def _trusted_land_idempotency_key(candidate: dict) -> str:
    replay_resource = {
        field: candidate[field]
        for field in LAND_REPLAY_FIELDS
    }
    raw = json.dumps(replay_resource, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return "trusted-land.v1:" + hashlib.sha256(raw).hexdigest()


def _eligible_adapter_candidate(adapter_input: object) -> tuple[dict, TrustedLandRequest]:
    _bounded(adapter_input, "trusted-Land adapter input")
    value = _require_closed_object(adapter_input, _ADAPTER_INPUT_KEYS, "trusted-Land adapter input")
    saved_result = value["saved_result"]
    manifest = value["verified_artifact_manifest"]
    grant = value["original_grant"]
    verified_candidate = value["verified_candidate"]
    for external_value, label in (
        (saved_result, "saved result"),
        (manifest, "verified artifact manifest"),
        (grant, "original grant"),
        (verified_candidate, "verified candidate"),
    ):
        _bounded(external_value, label)
    if not isinstance(saved_result, dict) or not isinstance(manifest, dict):
        raise _fail("land_adapter_input_invalid", "saved result or artifact manifest is invalid")
    grant = _require_closed_object(grant, _ORIGINAL_GRANT_KEYS, "original grant")
    verified_candidate = _require_closed_object(
        verified_candidate,
        _VERIFIED_CANDIDATE_KEYS,
        "verified candidate",
    )

    if any(
        type(saved_result.get(field)) is not type(expected) or saved_result.get(field) != expected
        for field, expected in LAND_RESULT_REQUIREMENTS
    ):
        raise _fail("land_adapter_result_ineligible", "saved result is not an accepted landed-commit result")
    for identity_field in ("work_id", "result_id"):
        saved_identity = saved_result.get(identity_field)
        grant_identity = grant[identity_field]
        if type(grant_identity) is not type(saved_identity) or grant_identity != saved_identity:
            raise _fail(
                "land_adapter_grant_identity_mismatch",
                "original grant is not bound to the saved result",
                field=identity_field,
            )
    if any(
        type(grant[field]) is not type(expected) or grant[field] != expected
        for field, expected in LAND_GRANT_REQUIREMENTS
    ):
        raise _fail("land_adapter_grant_missing", "original exact main-gated grant is missing")
    if (
        type(grant["repo"]) is not type(value["expected_repo"])
        or grant["repo"] != value["expected_repo"]
        or type(saved_result.get("repo")) is not type(value["expected_repo"])
        or saved_result.get("repo") != value["expected_repo"]
    ):
        raise _fail("land_adapter_repo_mismatch", "expected repository is not bound to the saved result and grant")
    if (
        type(grant["destination"]) is not type(value["destination"])
        or grant["destination"] != value["destination"]
        or value["destination"] != LAND_DESTINATION
    ):
        raise _fail("land_adapter_destination_mismatch", "destination is not the exact main-gated route")

    saved_manifest = saved_result.get("artifact_manifest")
    manifest_truncated = saved_result.get("artifact_manifest_truncated")
    if type(manifest_truncated) is not bool or manifest_truncated or not isinstance(saved_manifest, list):
        raise _fail("land_adapter_manifest_invalid", "saved result manifest is incomplete")
    candidates = [
        item for item in saved_manifest
        if isinstance(item, dict) and item.get("path") == "candidate.bundle"
    ]
    if len(candidates) != 1 or not isinstance(candidates[0], dict):
        raise _fail("land_adapter_artifact_mismatch", "verified candidate does not match the exact saved result manifest")
    saved_candidate = _require_closed_object(
        candidates[0],
        _SAVED_ARTIFACT_KEYS,
        "saved candidate manifest",
    )
    if frozenset(manifest) != _SAVED_ARTIFACT_KEYS or any(
        type(saved_candidate[field]) is not type(manifest[field])
        or saved_candidate[field] != manifest[field]
        for field in _SAVED_ARTIFACT_KEYS
    ):
        raise _fail("land_adapter_artifact_mismatch", "verified candidate does not match the exact saved result manifest")
    if (
        type(verified_candidate["head_sha"]) is not type(manifest["head_sha"])
        or verified_candidate["head_sha"] != manifest["head_sha"]
    ):
        raise _fail("land_adapter_tree_head_mismatch", "verified candidate tree is not bound to the saved head")

    candidate = derive_trusted_land_candidate_identity(
        saved_result,
        manifest,
        verified_candidate["tree_sha"],
        destination=value["destination"],
    )
    request_values = {
        request_field: candidate[candidate_field]
        for candidate_field, request_field in REQUEST_IDENTITY_FIELDS
    }
    request = TrustedLandRequest(
        **request_values,
        idempotency_key=_trusted_land_idempotency_key(candidate),
    )
    return candidate, request


def normalize_trusted_land_request(adapter_input: object) -> TrustedLandRequest:
    """Validate durable eligibility and return one closed request without invoking a receiver."""
    _candidate, request = _eligible_adapter_candidate(adapter_input)
    return request


def _normalize_trusted_land_reply(request: TrustedLandRequest, reply: object) -> dict:
    if reply is None:
        raise LandReceiptPending("land_adapter_reply_missing", "Land receiver reply is pending")
    _bounded(reply, "trusted-Land receiver reply")
    if not isinstance(reply, dict):
        raise _fail("land_adapter_reply_invalid", "trusted-Land receiver reply is invalid")
    state = reply.get("state")
    if not isinstance(state, str):
        raise _fail("land_adapter_reply_invalid", "trusted-Land receiver state is invalid", field="state")
    if state in _PENDING_STATES:
        expected_keys = _REPLY_PENDING_KEYS
    elif state == "landed":
        expected_keys = _REPLY_LANDED_KEYS
    else:
        expected_keys = _REPLY_REFUSAL_KEYS
    reply = _require_closed_object(reply, expected_keys, "trusted-Land receiver reply")
    request_dict = request.as_dict()
    for field in _REQUEST_KEYS:
        reply_value = reply[field]
        request_value = request_dict[field]
        if type(reply_value) is not type(request_value) or reply_value != request_value:
            raise _fail("land_adapter_reply_identity_mismatch", f"trusted-Land reply identity mismatch in {field}", field=field)

    normalized = {
        receipt_field: reply[request_field]
        for _candidate_field, receipt_field, request_field in LAND_IDENTITY_FIELDS
    }
    normalized["state"] = state
    if state == "landed":
        normalized.update({
            "landed_sha": reply["landed_sha"],
            "landed_tree_sha": reply["landed_tree_sha"],
            "land_checks_receipt": reply["checks_receipt"],
            "land_council_receipt": reply["council_receipt"],
        })
    elif state not in _PENDING_STATES:
        reason = reply["refusal_reason"]
        if not _is_valid_id(reason):
            raise _fail("land_adapter_reply_invalid", "trusted-Land refusal reason is invalid", field="refusal_reason")
        normalized["refusal_reason"] = reason
    return normalized


def call_trusted_land_receiver(adapter_input: object, receiver) -> dict:
    """Call one injected provisional receiver and verify its exact stored-result receipt.

    There is no production caller, transport, URL, token, artifact read, status
    write, or retry loop here. A missing reply is retryable; repeating this call
    with the same saved inputs recreates the same request and idempotency key.
    """
    if not callable(receiver):
        raise _fail("land_adapter_input_invalid", "trusted-Land receiver callable is invalid")
    candidate, request = _eligible_adapter_candidate(adapter_input)
    reply = receiver(request)
    normalized = _normalize_trusted_land_reply(request, reply)
    verified = verify_trusted_land_receipt(candidate, normalized)
    verified["idempotency_key"] = request.idempotency_key
    return verified
