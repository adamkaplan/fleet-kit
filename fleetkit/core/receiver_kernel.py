"""Thin JSON-RPC 2.0 client for the compiled Lean `fleet-receiver-kernel`.

IO shell only: never implements policy in Python and never falls back silently.
Absent, non-executable, crashed, or invalid-response kernels raise KernelError (fail closed).
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

from fleetkit.core.kernel_client import KernelClient, KernelError

_REPO = Path(__file__).resolve().parents[2]
_DEFAULT_BIN = _REPO / "fsm" / "receiver-kernel" / ".lake" / "build" / "bin" / "fleet-receiver-kernel"
_LOCK = threading.Lock()
_CLIENTS: dict[str, tuple[KernelClient, threading.Lock]] = {}

_DRAIN_ACTIONS = frozenset({"defer_unavailable", "refuse_invalid_supervisor", "deliver_via_active", "deliver_in_memory"})
_DELIVER_ACTIONS = frozenset({"deliver_via_active", "deliver_in_memory"})


def resolve_kernel_bin(binary=None):
    cand = binary or os.environ.get("FLEET_KERNEL_BIN") or str(_DEFAULT_BIN)
    if not cand or not os.path.isfile(cand) or not os.access(cand, os.X_OK):
        raise KernelError("receiver kernel binary missing or not executable: %s" % cand)
    return cand


def _client_and_lock(binary=None):
    path = resolve_kernel_bin(binary)
    with _LOCK:
        entry = _CLIENTS.get(path)
        if entry is None:
            entry = (KernelClient(binary=path, timeout=5.0), threading.Lock())
            _CLIENTS[path] = entry
        return entry


def _call_serialized(method, params, binary=None):
    client, call_lock = _client_and_lock(binary)
    with call_lock:
        return client.call(method, params)


def _is_valid_supervisor_name(value):
    if not isinstance(value, str):
        return False
    s = value.strip()
    if not s or s != value or "/" in s or "\\" in s or ".." in s:
        return False
    return all(32 <= ord(ch) < 127 for ch in s)


def decide_drain_route(lookup_status, active_session, active_supervisor, receipt_session, receipt_supervisor, binary=None):
    """Ask compiled Lean `receiver.drain_route` how to route a pending Floor PG receipt."""
    expected_sup = str(receipt_supervisor or "").strip()
    res = _call_serialized("receiver.drain_route", {
        "lookup_status": str(lookup_status or ""),
        "active_session": str(active_session or ""),
        "active_supervisor": str(active_supervisor or ""),
        "receipt_session": str(receipt_session or ""),
        "receipt_supervisor": expected_sup,
    }, binary=binary)
    if not isinstance(res, dict):
        raise KernelError("invalid receiver.drain_route response type")
    action = res.get("action")
    sup = res.get("supervisor")
    synth = res.get("synthesize_disk_registration")
    if action not in _DRAIN_ACTIONS or not isinstance(sup, str) or synth is not False:
        raise KernelError("invalid receiver.drain_route response shape")
    if action in _DELIVER_ACTIONS:
        if not _is_valid_supervisor_name(sup) or sup != expected_sup:
            raise KernelError("missing, invalid, or mismatched supervisor in receiver.drain_route response")
    return {"action": action, "supervisor": sup, "synthesize_disk_registration": False}


def decide_entry_policy(uid, code_parent_uid, code_parent_writable, code_dir_uid, code_dir_writable,
                        pinned_sha, auth_secret_present, auth_secret_raw="",
                        code_parent_is_dir=True, code_dir_is_dir=True, binary=None):
    """Ask compiled Lean `receiver.entry_policy` whether container startup is allowed."""
    res = _call_serialized("receiver.entry_policy", {
        "uid": int(uid),
        "code_parent_is_dir": bool(code_parent_is_dir),
        "code_parent_uid": int(code_parent_uid),
        "code_parent_writable": bool(code_parent_writable),
        "code_dir_is_dir": bool(code_dir_is_dir),
        "code_dir_uid": int(code_dir_uid),
        "code_dir_writable": bool(code_dir_writable),
        "pinned_sha": str(pinned_sha or ""),
        "auth_secret_present": bool(auth_secret_present),
        "auth_secret_raw": str(auth_secret_raw or ""),
    }, binary=binary)
    if not isinstance(res, dict) or not isinstance(res.get("allow"), bool) or not isinstance(res.get("secret"), str) or not isinstance(res.get("reason"), str):
        raise KernelError("invalid receiver.entry_policy response shape")
    if res["allow"] and bool(auth_secret_present) and not res["secret"].strip():
        raise KernelError("empty secret in allowed receiver.entry_policy response")
    return {"allow": res["allow"], "secret": res["secret"], "reason": res["reason"]}
