#!/usr/bin/env python3
"""Offline stdlib JSON-RPC 2.0 test fixture for `fleet-receiver-kernel` on clean checkouts/CI.

Used ONLY by unit tests when no compiled Lean `fleet-receiver-kernel` binary is present;
production code (`fleetkit/core/receiver_kernel.py`) never falls back to this fixture.
"""
import json
import sys


def _is_safe_supervisor(raw):
    s = (raw or "").strip()
    if not s or "/" in s or "\\" in s or ".." in s:
        return False
    return all(32 <= ord(ch) < 127 for ch in s)


def _extract_secret(raw):
    s = (raw or "").strip()
    if not s:
        return None
    if s.startswith("secret=") or (";" in s and "=" in s.split(";", 1)[0]):
        for part in s.split(";"):
            if "=" in part:
                k, v = part.split("=", 1)
                if k.strip() == "secret":
                    v = v.strip()
                    return v if v else None
        return None
    return s


def _handle_drain_route(p):
    status = p.get("lookup_status")
    active_sid = str(p.get("active_session") or "")
    active_sup = str(p.get("active_supervisor") or "")
    receipt_sid = str(p.get("receipt_session") or "")
    receipt_sup = str(p.get("receipt_supervisor") or "")
    if status == "unavailable":
        return {"action": "defer_unavailable", "supervisor": "", "synthesize_disk_registration": False}
    if status not in ("found", "absent"):
        raise ValueError(f"invalid lookup_status: {status}")
    if not _is_safe_supervisor(receipt_sup):
        return {"action": "refuse_invalid_supervisor", "supervisor": "", "synthesize_disk_registration": False}
    sup = receipt_sup.strip()
    if status == "found" and active_sid == receipt_sid and active_sup.strip() == sup:
        return {"action": "deliver_via_active", "supervisor": sup, "synthesize_disk_registration": False}
    return {"action": "deliver_in_memory", "supervisor": sup, "synthesize_disk_registration": False}


def _handle_entry_policy(p):
    if int(p["uid"]) == 0:
        return {"allow": False, "secret": "", "reason": "must_not_run_as_root"}
    if not bool(p["code_parent_is_dir"]) or int(p["code_parent_uid"]) != 0 or bool(p["code_parent_writable"]):
        return {"allow": False, "secret": "", "reason": "code_parent_not_immutable_root"}
    if not bool(p["code_dir_is_dir"]) or int(p["code_dir_uid"]) != 0 or bool(p["code_dir_writable"]):
        return {"allow": False, "secret": "", "reason": "code_dir_not_immutable_root"}
    if not str(p["pinned_sha"]).strip():
        return {"allow": False, "secret": "", "reason": "missing_pinned_sha"}
    if bool(p["auth_secret_present"]):
        sec = _extract_secret(str(p.get("auth_secret_raw") or ""))
        if sec is None:
            return {"allow": False, "secret": "", "reason": "invalid_or_empty_auth_secret"}
        return {"allow": True, "secret": sec, "reason": ""}
    return {"allow": True, "secret": "", "reason": ""}


def main():
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}) + "\n")
            sys.stdout.flush()
            continue
        rid = req.get("id")
        method = req.get("method")
        params = req.get("params") or {}
        if method == "kernel.hello":
            resp = {"jsonrpc": "2.0", "id": rid, "result": {"kernel": "fake-receiver-kernel", "version": "0.1.0"}}
        elif method == "kernel.shutdown":
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": rid, "result": None}) + "\n")
            sys.stdout.flush()
            return 0
        elif method == "receiver.drain_route":
            try:
                resp = {"jsonrpc": "2.0", "id": rid, "result": _handle_drain_route(params)}
            except Exception as err:
                resp = {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": str(err)}}
        elif method == "receiver.entry_policy":
            try:
                resp = {"jsonrpc": "2.0", "id": rid, "result": _handle_entry_policy(params)}
            except Exception as err:
                resp = {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": str(err)}}
        else:
            resp = {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Method not found: {method}"}}
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
