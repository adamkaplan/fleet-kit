"""Protocol-neutral verification of normalized trusted-Land receipts.

This module performs no IO and does not know a Floor transport shape.  Its
candidate identity must be derived from durable saved result metadata and an
already-verified artifact manifest; verification never receives bundle bytes or
a bundle location.
"""
from __future__ import annotations

import json
import re

MAX_NORMALIZED_LAND_INPUT_BYTES = 16 * 1024
LAND_DESTINATION = "refs/heads/main"

# The single identity table used to validate and compare durable candidates.
# Each pair is (candidate field, normalized receipt field).
CANDIDATE_IDENTITY_FIELDS = (
    ("work_id", "work_id"),
    ("result_id", "result_id"),
    ("repo", "repo"),
    ("base_sha", "base_sha"),
    ("head_sha", "candidate_head_sha"),
    ("candidate_tree_sha", "candidate_tree_sha"),
    ("bundle_sha256", "bundle_sha256"),
    ("bundle_bytes", "bundle_bytes"),
    ("destination", "destination"),
)

_CANDIDATE_KEYS = frozenset(field for field, _receipt_field in CANDIDATE_IDENTITY_FIELDS)
_RECEIPT_IDENTITY_KEYS = frozenset(receipt_field for _field, receipt_field in CANDIDATE_IDENTITY_FIELDS)
_PENDING_RECEIPT_KEYS = _RECEIPT_IDENTITY_KEYS | frozenset({"state"})
_RECEIPT_KEYS = _PENDING_RECEIPT_KEYS | frozenset({
    "landed_sha",
    "landed_tree_sha",
    "land_checks_receipt",
    "land_council_receipt",
})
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
    if isinstance(size, bool) or not isinstance(size, int) or size <= 0:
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
    if state in _PENDING_STATES:
        if frozenset(receipt) not in (_PENDING_RECEIPT_KEYS, _RECEIPT_KEYS):
            raise _fail("land_receipt_input_invalid", "Land receipt has invalid keys")
        return receipt
    return _require_closed_object(receipt, _RECEIPT_KEYS, "Land receipt")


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
        if candidate[candidate_field] != receipt[receipt_field]:
            code = "land_receipt_destination_mismatch" if candidate_field == "destination" else "land_receipt_identity_mismatch"
            summary = "Land receipt destination mismatch" if candidate_field == "destination" else f"Land receipt identity mismatch in {candidate_field}"
            raise _fail(code, summary, field=candidate_field)

    state = receipt["state"]
    if state in _PENDING_STATES:
        raise LandReceiptPending("land_receipt_not_terminal", "Land receipt is pending")
    if state != "landed":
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
