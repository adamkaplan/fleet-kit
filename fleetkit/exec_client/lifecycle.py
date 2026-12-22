"""HTTP lifecycle operations for `fleetkit.exec_client`: cancel, observe/read, and delegated launches.

- Direct and delegated launches reuse the exact same `translate_role_to_workspec` path
  (zero second implementation), emitting byte-identical canonical `spec_sha256` payloads.
- Cancel and retire delegate every state decision to compiled Lean `exec.cancel_step`:
  a lost reply becomes `cancel_unknown` and is resolved only by lookup (never assumed cancelled).
- Observe and read combine point-read admission lookup with durable local/archived result
  receipts and delegate status-word classification (`running`, `finished`, `failed`,
  `cancelled`, `unknown`) to compiled Lean `exec.observe_state`.
"""
from __future__ import annotations

import json
from pathlib import Path

from fleetkit.exec_client.client import translate_role_to_workspec
from fleetkit.exec_client.codec import (
    CodecError,
    make_child_file_envelope,
    make_http_envelope,
)
from fleetkit.exec_client.http_transport import ExecHttpTransport, TransportError
from fleetkit.exec_client.kernel import decide_cancel_step, decide_observe_state
from fleetkit.exec_client.supervisor import SupervisorReceiptStore


def prepare_direct_launch(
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
    catalog: dict[str, dict] | None = None,
    catalog_path: str | Path | None = None,
) -> tuple[dict, dict]:
    """Translate a FleetKit catalog role into `(workspec.v1, http workspec.envelope.v1)`."""
    spec = translate_role_to_workspec(
        role_name=role_name,
        operation_id=operation_id,
        idempotency_key=idempotency_key,
        repo=repo,
        ref=ref,
        brief_text=brief_text,
        deadline_epoch_s=deadline_epoch_s,
        branch=branch,
        landing_destination=landing_destination,
        timeout_seconds=timeout_seconds,
        max_seats=max_seats,
        max_brief_bytes=max_brief_bytes,
        supervisor_delivery_target=supervisor_delivery_target,
        correlation_id=correlation_id,
        catalog=catalog,
        catalog_path=catalog_path,
    )
    return spec, make_http_envelope(spec)


def prepare_delegated_launch(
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
    catalog: dict[str, dict] | None = None,
    catalog_path: str | Path | None = None,
) -> tuple[dict, dict]:
    """Translate a FleetKit catalog role for caretaker delegation by reusing the exact direct path.

    Returns `(workspec.v1, child_file workspec.envelope.v1)` with byte-identical canonical
    `spec_sha256` to `prepare_direct_launch`; parent identity comes exclusively from
    authenticated platform parent context (never client payload fields).
    """
    spec, _ = prepare_direct_launch(
        role_name=role_name,
        operation_id=operation_id,
        idempotency_key=idempotency_key,
        repo=repo,
        ref=ref,
        brief_text=brief_text,
        deadline_epoch_s=deadline_epoch_s,
        branch=branch,
        landing_destination=landing_destination,
        timeout_seconds=timeout_seconds,
        max_seats=max_seats,
        max_brief_bytes=max_brief_bytes,
        supervisor_delivery_target=supervisor_delivery_target,
        correlation_id=correlation_id,
        catalog=catalog,
        catalog_path=catalog_path,
    )
    return spec, make_child_file_envelope([spec])


def cancel_http_work(
    *,
    transport: ExecHttpTransport,
    work_id: str,
    idempotency_key: str = "",
    prior_state: str = "active",
    binary: str | None = None,
    expected_sha256: str | None = None,
) -> dict:
    """Cancel an HTTP-admitted work item; routes outcome through compiled Lean `exec.cancel_step`."""
    res = transport.cancel_admission(work_id)
    if res["outcome"] == "confirmed":
        dec = decide_cancel_step(
            {
                "state": prior_state,
                "event": "cancel_confirmed",
                "platform_state": res["state"],
                "terminal_preserved": bool(res["terminal_preserved"]),
            },
            binary=binary,
            expected_sha256=expected_sha256,
        )
    elif res["outcome"] == "rejected":
        dec = decide_cancel_step(
            {
                "state": prior_state,
                "event": "cancel_rejected",
                "error_code": res["error_code"],
            },
            binary=binary,
            expected_sha256=expected_sha256,
        )
    else:
        dec = decide_cancel_step(
            {
                "state": prior_state,
                "event": "cancel_reply_lost",
            },
            binary=binary,
            expected_sha256=expected_sha256,
        )
    return {"decision": dec, "http": res, "work_id": work_id, "idempotency_key": idempotency_key}


def reconcile_cancel_http_work(
    *,
    transport: ExecHttpTransport,
    idempotency_key: str,
    prior_state: str = "cancel_unknown",
    binary: str | None = None,
    expected_sha256: str | None = None,
) -> dict:
    """Resolve an unknown or in-progress cancellation exclusively via point-read lookup."""
    try:
        lk = transport.lookup_by_idempotency_key(idempotency_key)
    except (TransportError, CodecError) as err:
        dec = decide_cancel_step(
            {
                "state": prior_state,
                "event": "lookup_observed",
                "lookup_status": "pending_or_unknown",
                "platform_state": "",
            },
            binary=binary,
            expected_sha256=expected_sha256,
        )
        return {"decision": dec, "lookup": None, "error_code": getattr(err, "code", "transport_io_error")}

    if lk["idempotency_key"] != idempotency_key:
        dec = decide_cancel_step(
            {
                "state": prior_state,
                "event": "lookup_observed",
                "lookup_status": "pending_or_unknown",
                "platform_state": "",
            },
            binary=binary,
            expected_sha256=expected_sha256,
        )
        return {"decision": dec, "lookup": lk, "error_code": "invalid_state_transition"}

    dec = decide_cancel_step(
        {
            "state": prior_state,
            "event": "lookup_observed",
            "lookup_status": lk["lookup_status"],
            "platform_state": lk["state"],
        },
        binary=binary,
        expected_sha256=expected_sha256,
    )
    return {"decision": dec, "lookup": lk, "error_code": dec["error_code"]}


def _find_local_receipt(
    receipt_store: SupervisorReceiptStore | None,
    *,
    owner: str = "",
    supervisor_id: str = "",
    work_id: str = "",
    idempotency_key: str = "",
    result_id: str = "",
) -> dict | None:
    if receipt_store is None:
        return None
    if owner and supervisor_id:
        for entry in receipt_store.pending_entries(owner, supervisor_id):
            rcpt = entry.get("receipt") or {}
            if _receipt_matches(rcpt, work_id=work_id, idempotency_key=idempotency_key, result_id=result_id):
                return dict(rcpt)
    if receipt_store.archive_path.is_file():
        try:
            with open(receipt_store.archive_path, "r", encoding="utf-8") as handle:
                matched: dict | None = None
                for line in handle:
                    s = line.strip()
                    if not s:
                        continue
                    try:
                        rec = json.loads(s)
                    except ValueError:
                        continue
                    rcpt = rec.get("receipt") if isinstance(rec, dict) else None
                    if isinstance(rcpt, dict) and _receipt_matches(rcpt, work_id=work_id, idempotency_key=idempotency_key, result_id=result_id):
                        matched = dict(rcpt)
                if matched is not None:
                    return matched
        except OSError:
            return None
    return None


def _receipt_matches(rcpt: dict, *, work_id: str, idempotency_key: str, result_id: str) -> bool:
    if result_id and rcpt.get("result_id") == result_id:
        return True
    if work_id and rcpt.get("work_id") == work_id:
        return True
    if idempotency_key and rcpt.get("idempotency_key") == idempotency_key:
        return True
    return False


def observe_http_work(
    *,
    transport: ExecHttpTransport,
    idempotency_key: str,
    receipt_store: SupervisorReceiptStore | None = None,
    owner: str = "",
    supervisor_id: str = "",
    work_id: str = "",
    binary: str | None = None,
    expected_sha256: str | None = None,
) -> dict:
    """Observe an HTTP-admitted work item using admission lookup + durable receipts via Lean `exec.observe_state`."""
    lookup: dict | None = None
    lookup_status = "pending_or_unknown"
    platform_state = ""
    resolved_rev = ""
    result_id = ""
    found_work_id = work_id
    lookup_error = ""

    try:
        lk = transport.lookup_by_idempotency_key(idempotency_key)
        if lk["idempotency_key"] == idempotency_key:
            lookup = lk
            lookup_status = lk["lookup_status"]
            platform_state = lk["state"]
            resolved_rev = lk["resolved_rev"]
            result_id = lk["result_id"]
            if lk["work_id"]:
                found_work_id = lk["work_id"]
        else:
            lookup_error = "idempotency_key_mismatch"
    except (TransportError, CodecError) as err:
        lookup_error = getattr(err, "code", "transport_io_error")

    receipt = _find_local_receipt(
        receipt_store,
        owner=owner,
        supervisor_id=supervisor_id,
        work_id=found_work_id,
        idempotency_key=idempotency_key,
        result_id=result_id,
    )
    has_receipt = receipt is not None
    rcpt_term = str(receipt.get("terminal_state") or "") if receipt else ""
    rcpt_proof_ok = bool((receipt.get("proof") or {}).get("satisfied", False)) if receipt else False
    if receipt and not resolved_rev:
        resolved_rev = str(receipt.get("resolved_rev") or "")
    if receipt and not result_id:
        result_id = str(receipt.get("result_id") or "")

    dec = decide_observe_state(
        {
            "lookup_status": lookup_status,
            "platform_state": platform_state,
            "has_receipt": has_receipt,
            "receipt_terminal_state": rcpt_term,
            "receipt_proof_satisfied": rcpt_proof_ok,
        },
        binary=binary,
        expected_sha256=expected_sha256,
    )
    return {
        "status": dec["status_word"],
        "is_terminal": dec["is_terminal"],
        "work_id": found_work_id,
        "idempotency_key": idempotency_key,
        "platform_state": platform_state,
        "lookup_status": lookup_status,
        "resolved_rev": resolved_rev,
        "result_id": result_id,
        "receipt": receipt,
        "lookup": lookup,
        "error_code": lookup_error or (str(receipt.get("error_code") or "") if receipt else ""),
        "summary": str(receipt.get("summary") or "") if receipt else "",
    }
