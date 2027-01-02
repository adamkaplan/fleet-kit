"""Thin JSON-RPC 2.0 client for the compiled Lean `fleet-generic-exec-kernel`.

IO shell only: never implements policy in Python and never falls back silently.
Absent, non-executable, hash-mismatched, crashed, timed-out, or invalid-response
kernels raise `KernelError` (fail closed).
"""
from __future__ import annotations

import hashlib
import os
import threading
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path

from fleetkit.core.kernel_client import KernelClient, KernelError

_REPO = Path(__file__).resolve().parents[2]
_INSTALLED_BIN = Path.home() / ".local" / "share" / "fleet-switchboard" / "bin" / "fleet-generic-exec-kernel"
_DEFAULT_BIN = _REPO / "fsm" / "generic-exec-kernel" / ".lake" / "build" / "bin" / "fleet-generic-exec-kernel"
_LOCK = threading.Lock()
# A persistent client is safe only while its configured executable is byte-identical.
# Calls are re-pinned before use so replacing a path cannot silently retarget policy.
_CLIENTS: dict[tuple[str, str], tuple[KernelClient, threading.Lock]] = {}

_ADMIT_DECISIONS = frozenset({"admit", "reject"})
_SUBMISSION_STATES = frozenset({"not_submitted", "transport_queued", "admitted", "indeterminate", "rejected"})
_TERMINAL_STATES = frozenset({"done", "failed", "cancelled", "indeterminate"})
_POLL_DISPOSITIONS = frozenset({"coding", "objective_waiting", "objective_answer", "objective_not_needed", "admission_rejected", "coding_cancelled"})


@dataclass(frozen=True)
class ExecKernelContext:
    """Immutable, byte-pinned kernel selection for one lifecycle transaction."""

    binary: str
    sha256: str
    require_pin: bool = True


_EXEC_KERNEL_CONTEXT: ContextVar[ExecKernelContext | None] = ContextVar("exec_kernel_context", default=None)


def bind_exec_kernel_context(binary: str, sha256: str, *, require_pin: bool = True):
    """Bind the verified kernel for this task/thread and return a reset token."""
    path = resolve_exec_kernel_bin(binary=binary, expected_sha256=sha256, require_pin=require_pin)
    return _EXEC_KERNEL_CONTEXT.set(ExecKernelContext(path, sha256.strip().lower(), require_pin))


def current_exec_kernel_context() -> ExecKernelContext | None:
    return _EXEC_KERNEL_CONTEXT.get()


def reset_exec_kernel_context(token) -> None:
    _EXEC_KERNEL_CONTEXT.reset(token)


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def resolve_exec_kernel_bin(binary: str | None = None, expected_sha256: str | None = None, require_pin: bool = False) -> str:
    explicit = binary or os.environ.get("FLEET_EXEC_KERNEL_BIN")
    if explicit:
        cand = explicit
    elif _INSTALLED_BIN.is_file() and os.access(str(_INSTALLED_BIN), os.X_OK):
        cand = str(_INSTALLED_BIN)
    else:
        cand = str(_DEFAULT_BIN)
    if not cand or not os.path.isfile(cand) or not os.access(cand, os.X_OK):
        raise KernelError(
            f"generic exec kernel binary missing or not executable at {cand}; "
            "build via `cd fsm/generic-exec-kernel && lake build`, install to "
            "~/.local/share/fleet-switchboard/bin/fleet-generic-exec-kernel (or set FLEET_EXEC_KERNEL_BIN), "
            "and pin FLEET_EXEC_KERNEL_SHA256"
        )
    pin = (expected_sha256 or os.environ.get("FLEET_EXEC_KERNEL_SHA256") or "").strip().lower()
    must_pin = require_pin or ((os.environ.get("FLEET_EXEC_KERNEL_REQUIRE_PIN") or "").strip().lower() in ("1", "true", "yes"))
    if must_pin and not pin:
        raise KernelError("generic exec kernel sha256 pin required (FLEET_EXEC_KERNEL_REQUIRE_PIN=1) but FLEET_EXEC_KERNEL_SHA256 is not configured")
    if pin:
        actual = _sha256_file(cand)
        if actual != pin:
            raise KernelError(f"generic exec kernel binary sha256 mismatch for {cand}")
    return cand


def _client_and_lock(binary: str | None = None, expected_sha256: str | None = None):
    path = resolve_exec_kernel_bin(binary=binary, expected_sha256=expected_sha256)
    # If the caller has no external pin, establish one from the exact bytes selected
    # at this point. Every subsequent call through this entry verifies that same pin.
    pin = (expected_sha256 or "").strip().lower() or _sha256_file(path)
    key = (path, pin)
    with _LOCK:
        entry = _CLIENTS.get(key)
        if entry is None:
            entry = (KernelClient(binary=path, timeout=5.0), threading.Lock())
            _CLIENTS[key] = entry
        return entry[0], entry[1], pin


def _call_serialized(method: str, params: dict, binary: str | None = None, expected_sha256: str | None = None) -> dict:
    context = _EXEC_KERNEL_CONTEXT.get()
    if context is not None:
        if binary is None:
            binary = context.binary
        if expected_sha256 is None:
            expected_sha256 = context.sha256
        if binary != context.binary or expected_sha256.strip().lower() != context.sha256:
            raise KernelError("generic exec kernel binding changed within lifecycle transaction")
    client, call_lock, pin = _client_and_lock(binary=binary, expected_sha256=expected_sha256)
    # Recheck under the serialized call lock: the path may have been replaced since
    # client creation, including by a restart/install in another process.
    with call_lock:
        try:
            actual = _sha256_file(client._binary)
        except OSError as err:
            raise KernelError("generic exec kernel binary became unavailable at point of use") from err
        if actual != pin:
            raise KernelError("generic exec kernel binary sha256 mismatch at point of use")
        res = client.call(method, params)
        # Recheck after RPC as well. If the executable changed between preflight and
        # a restart, no response from the replacement may leave this boundary.
        try:
            actual = _sha256_file(client._binary)
        except OSError as err:
            raise KernelError("generic exec kernel binary became unavailable at point of use") from err
        if actual != pin:
            raise KernelError("generic exec kernel binary sha256 mismatch at point of use")
    if not isinstance(res, dict):
        raise KernelError(f"invalid {method} response type")
    return res


def decide_admit(params: dict, binary: str | None = None, expected_sha256: str | None = None) -> dict:
    """Call compiled Lean `exec.admit` and validate the response shape strictly."""
    res = _call_serialized("exec.admit", params, binary=binary, expected_sha256=expected_sha256)
    if set(res.keys()) != {"decision", "domain_key", "error_code"}:
        raise KernelError("unexpected keys in exec.admit response")
    decision = res.get("decision")
    domain_key = res.get("domain_key")
    error_code = res.get("error_code")
    if decision not in _ADMIT_DECISIONS or not isinstance(domain_key, str) or not isinstance(error_code, str):
        raise KernelError("invalid exec.admit response shape")
    if decision == "admit" and (not domain_key or error_code):
        raise KernelError("inconsistent admit response from exec.admit")
    if decision == "reject" and (domain_key or not error_code):
        raise KernelError("inconsistent reject response from exec.admit")
    return {"decision": decision, "domain_key": domain_key, "error_code": error_code}


def decide_admission_step(params: dict, binary: str | None = None, expected_sha256: str | None = None) -> dict:
    """Call compiled Lean `exec.admission_step` and validate the response shape strictly."""
    res = _call_serialized("exec.admission_step", params, binary=binary, expected_sha256=expected_sha256)
    if set(res.keys()) != {"next_state", "action", "error_code", "work_id", "allow_new_execution"}:
        raise KernelError("unexpected keys in exec.admission_step response")
    if (
        res.get("next_state") not in _SUBMISSION_STATES
        or not isinstance(res.get("action"), str)
        or not isinstance(res.get("error_code"), str)
        or not isinstance(res.get("work_id"), str)
        or not isinstance(res.get("allow_new_execution"), bool)
    ):
        raise KernelError("invalid exec.admission_step response shape")
    return dict(res)


def decide_completion(params: dict, binary: str | None = None, expected_sha256: str | None = None) -> dict:
    """Call compiled Lean `exec.evaluate_completion` and validate the response shape strictly."""
    res = _call_serialized("exec.evaluate_completion", params, binary=binary, expected_sha256=expected_sha256)
    if set(res.keys()) != {"terminal_state", "proof_satisfied", "consumed", "publish_artifacts", "error_code"}:
        raise KernelError("unexpected keys in exec.evaluate_completion response")
    if (
        res.get("terminal_state") not in _TERMINAL_STATES
        or not isinstance(res.get("proof_satisfied"), bool)
        or not isinstance(res.get("consumed"), bool)
        or not isinstance(res.get("publish_artifacts"), bool)
        or not isinstance(res.get("error_code"), str)
    ):
        raise KernelError("invalid exec.evaluate_completion response shape")
    if res["terminal_state"] == "done" and not res["proof_satisfied"]:
        raise KernelError("inconsistent done without proof_satisfied")
    return dict(res)


def decide_delivery_ack(params: dict, binary: str | None = None, expected_sha256: str | None = None) -> dict:
    """Call compiled Lean `exec.delivery_ack` and validate the response shape strictly."""
    res = _call_serialized("exec.delivery_ack", params, binary=binary, expected_sha256=expected_sha256)
    if set(res.keys()) != {"acked", "idempotent", "new_last_acked_seq", "error_code"}:
        raise KernelError("unexpected keys in exec.delivery_ack response")
    if (
        not isinstance(res.get("acked"), bool)
        or not isinstance(res.get("idempotent"), bool)
        or isinstance(res.get("new_last_acked_seq"), bool)
        or not isinstance(res.get("new_last_acked_seq"), int)
        or res["new_last_acked_seq"] < 0
        or not isinstance(res.get("error_code"), str)
    ):
        raise KernelError("invalid exec.delivery_ack response shape")
    return dict(res)


def decide_supervisor_register(params: dict, binary: str | None = None, expected_sha256: str | None = None) -> dict:
    """Call compiled Lean `exec.supervisor_register` and validate the response shape strictly."""
    res = _call_serialized("exec.supervisor_register", params, binary=binary, expected_sha256=expected_sha256)
    if set(res.keys()) != {"decision", "active_generation", "new_registration_id", "error_code", "takeover_applied"}:
        raise KernelError("unexpected keys in exec.supervisor_register response")
    if (
        res.get("decision") not in ("registered", "idempotent_registered", "reject")
        or isinstance(res.get("active_generation"), bool)
        or not isinstance(res.get("active_generation"), int)
        or res["active_generation"] < 0
        or not isinstance(res.get("new_registration_id"), str)
        or not isinstance(res.get("error_code"), str)
        or not isinstance(res.get("takeover_applied"), bool)
    ):
        raise KernelError("invalid exec.supervisor_register response shape")
    return dict(res)


_CANCEL_STATES = frozenset({"active", "cancelling", "cancel_unknown", "cancelled", "terminal_preserved"})
_OBSERVE_WORDS = frozenset({"running", "finished", "failed", "cancelled", "rejected", "unknown"})


def decide_cancel_step(params: dict, binary: str | None = None, expected_sha256: str | None = None) -> dict:
    """Call compiled Lean `exec.cancel_step` and validate the response shape strictly."""
    res = _call_serialized("exec.cancel_step", params, binary=binary, expected_sha256=expected_sha256)
    if set(res.keys()) != {"next_state", "mark_record_cancelled", "allow_remove_record", "label", "error_code"}:
        raise KernelError("unexpected keys in exec.cancel_step response")
    if (
        res.get("next_state") not in _CANCEL_STATES
        or not isinstance(res.get("mark_record_cancelled"), bool)
        or not isinstance(res.get("allow_remove_record"), bool)
        or not isinstance(res.get("label"), str)
        or not isinstance(res.get("error_code"), str)
    ):
        raise KernelError("invalid exec.cancel_step response shape")
    return dict(res)


def decide_cancel_merge(params: dict, binary: str | None = None, expected_sha256: str | None = None) -> dict:
    """Merge one exact observed cancel state into durable state using compiled policy."""
    res = _call_serialized("exec.cancel_merge", params, binary=binary, expected_sha256=expected_sha256)
    keys = {"next_state", "write_state", "stale_marker", "write_stale_marker", "terminal"}
    if set(res) != keys or res.get("next_state") not in _CANCEL_STATES:
        raise KernelError("invalid exec.cancel_merge response shape")
    if (
        not isinstance(res.get("write_state"), bool)
        or not isinstance(res.get("stale_marker"), str)
        or not isinstance(res.get("write_stale_marker"), bool)
        or not isinstance(res.get("terminal"), bool)
    ):
        raise KernelError("invalid exec.cancel_merge response shape")
    return dict(res)


def decide_observe_state(params: dict, binary: str | None = None, expected_sha256: str | None = None) -> dict:
    """Call compiled Lean `exec.observe_state` and validate the response shape strictly."""
    res = _call_serialized("exec.observe_state", params, binary=binary, expected_sha256=expected_sha256)
    if set(res.keys()) != {"status_word", "is_terminal"}:
        raise KernelError("unexpected keys in exec.observe_state response")
    if res.get("status_word") not in _OBSERVE_WORDS or not isinstance(res.get("is_terminal"), bool):
        raise KernelError("invalid exec.observe_state response shape")
    return dict(res)


def decide_poll_obligation(params: dict, binary: str | None = None, expected_sha256: str | None = None) -> dict:
    """Call compiled Lean `exec.poll_obligation` and validate the response strictly."""
    res = _call_serialized("exec.poll_obligation", params, binary=binary, expected_sha256=expected_sha256)
    if (
        set(res.keys()) != {"keep_polling", "disposition"}
        or not isinstance(res.get("keep_polling"), bool)
        or res.get("disposition") not in _POLL_DISPOSITIONS
    ):
        raise KernelError("invalid exec.poll_obligation response shape")
    return dict(res)


def decide_artifact_read_auth(params: dict, binary: str | None = None, expected_sha256: str | None = None) -> dict:
    """Call compiled Lean `exec.artifact_read_auth` and validate the response shape strictly."""
    res = _call_serialized("exec.artifact_read_auth", params, binary=binary, expected_sha256=expected_sha256)
    if set(res.keys()) != {"allowed", "error_code"}:
        raise KernelError("unexpected keys in exec.artifact_read_auth response")
    if not isinstance(res.get("allowed"), bool) or not isinstance(res.get("error_code"), str):
        raise KernelError("invalid exec.artifact_read_auth response shape")
    return dict(res)


def decide_summary(params: dict, binary: str | None = None, expected_sha256: str | None = None) -> dict:
    """Call compiled Lean `exec.format_summary` and validate the response shape strictly."""
    res = _call_serialized("exec.format_summary", params, binary=binary, expected_sha256=expected_sha256)
    if set(res.keys()) != {"summary", "truncated"}:
        raise KernelError("unexpected keys in exec.format_summary response")
    if not isinstance(res.get("summary"), str) or not isinstance(res.get("truncated"), bool):
        raise KernelError("invalid exec.format_summary response shape")
    return dict(res)


def decide_commission_check(params: dict, binary: str | None = None, expected_sha256: str | None = None) -> dict:
    """Call compiled Lean `exec.commission_check` and validate the response shape strictly."""
    res = _call_serialized("exec.commission_check", params, binary=binary, expected_sha256=expected_sha256)
    if set(res.keys()) != {"eligible", "error_code"}:
        raise KernelError("unexpected keys in exec.commission_check response")
    if not isinstance(res.get("eligible"), bool) or not isinstance(res.get("error_code"), str):
        raise KernelError("invalid exec.commission_check response shape")
    if res["eligible"] and res["error_code"]:
        raise KernelError("eligible exec.commission_check response must not carry error_code")
    if not res["eligible"] and not res["error_code"]:
        raise KernelError("refused exec.commission_check response must carry non-empty error_code")
    return dict(res)


def decide_mandate_commission(params: dict, binary: str | None = None, expected_sha256: str | None = None) -> dict:
    """Call compiled Lean `exec.mandate_commission_check` and validate the response shape strictly."""
    res = _call_serialized("exec.mandate_commission_check", params, binary=binary, expected_sha256=expected_sha256)
    if set(res.keys()) != {"eligible", "mandate_id", "grant_version", "error_code"}:
        raise KernelError("unexpected keys in exec.mandate_commission_check response")
    if (
        not isinstance(res.get("eligible"), bool)
        or not isinstance(res.get("mandate_id"), str)
        or isinstance(res.get("grant_version"), bool)
        or not isinstance(res.get("grant_version"), int)
        or not isinstance(res.get("error_code"), str)
    ):
        raise KernelError("invalid exec.mandate_commission_check response shape")
    if res["eligible"] and (not res["mandate_id"] or res["grant_version"] <= 0 or res["error_code"]):
        raise KernelError("eligible exec.mandate_commission_check response inconsistent")
    if not res["eligible"] and not res["error_code"]:
        raise KernelError("refused exec.mandate_commission_check response must carry non-empty error_code")
    return dict(res)


def decide_mandate_running_action(params: dict, binary: str | None = None, expected_sha256: str | None = None) -> dict:
    """Call compiled Lean `exec.mandate_running_action` and validate the response shape strictly."""
    res = _call_serialized("exec.mandate_running_action", params, binary=binary, expected_sha256=expected_sha256)
    if set(res.keys()) != {"issue_cancel", "allow_new_children", "allow_landing"}:
        raise KernelError("unexpected keys in exec.mandate_running_action response")
    if (
        not isinstance(res.get("issue_cancel"), bool)
        or not isinstance(res.get("allow_new_children"), bool)
        or not isinstance(res.get("allow_landing"), bool)
    ):
        raise KernelError("invalid exec.mandate_running_action response shape")
    return dict(res)


def decide_owed_duty(params: dict, binary: str | None = None, expected_sha256: str | None = None) -> dict:
    """Call compiled Lean `exec.owed_duty_step` and validate the response shape strictly."""
    res = _call_serialized("exec.owed_duty_step", params, binary=binary, expected_sha256=expected_sha256)
    if set(res.keys()) != {"action", "reason", "since"}:
        raise KernelError("unexpected keys in exec.owed_duty_step response")
    if (
        res.get("action") not in ("none", "wait", "surface_human")
        or not isinstance(res.get("reason"), str)
        or isinstance(res.get("since"), bool)
        or not isinstance(res.get("since"), int)
    ):
        raise KernelError("invalid exec.owed_duty_step response shape")
    return dict(res)


def decide_bounded_wait(params: dict, binary: str | None = None, expected_sha256: str | None = None) -> dict:
    """Call compiled Lean `exec.bounded_wait_step` and validate the response shape strictly."""
    res = _call_serialized("exec.bounded_wait_step", params, binary=binary, expected_sha256=expected_sha256)
    if set(res.keys()) != {"action", "next_check_at"}:
        raise KernelError("unexpected keys in exec.bounded_wait_step response")
    if (
        res.get("action") not in ("silent", "emit_periodic_check")
        or isinstance(res.get("next_check_at"), bool)
        or not isinstance(res.get("next_check_at"), int)
    ):
        raise KernelError("invalid exec.bounded_wait_step response shape")
    return dict(res)


def decide_caretaker_health(params: dict, binary: str | None = None, expected_sha256: str | None = None) -> dict:
    """Call compiled Lean `exec.caretaker_health_step` and validate the response shape strictly."""
    res = _call_serialized("exec.caretaker_health_step", params, binary=binary, expected_sha256=expected_sha256)
    if set(res.keys()) != {"action", "reason"}:
        raise KernelError("unexpected keys in exec.caretaker_health_step response")
    if (
        res.get("action") not in ("none", "surface_dead", "surface_time_over", "surface_backoff", "surface_unknown")
        or not isinstance(res.get("reason"), str)
    ):
        raise KernelError("invalid exec.caretaker_health_step response shape")
    return dict(res)
