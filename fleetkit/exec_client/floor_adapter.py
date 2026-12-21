"""Thin opt-in Floor adapter bridging `bin/cloud_floor.py` args into `workspec.v1` envelopes."""
from __future__ import annotations

import hashlib
import os
import time

from fleetkit.exec_client.catalog import RoleCatalogError, resolve_role
from fleetkit.exec_client.codec import (
    CodecError,
    make_child_file_envelope,
    make_http_envelope,
    make_queue_inline_envelope,
)
from fleetkit.exec_client.client import translate_role_to_workspec


def _short_hash(*parts) -> str:
    return hashlib.sha256("\0".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:16]


def _positive_seconds(value, default: int) -> int:
    try:
        return int(value) if value and int(value) > 0 else default
    except (TypeError, ValueError):
        return default


def check_generic_role_admission(args, repo: str, env=None) -> None:
    """Resolve the requested FleetKit role; raises `RoleCatalogError` (fail closed) if unresolved."""
    source = os.environ if env is None else env
    role_name = getattr(args, "role", None) or getattr(args, "agent", None) or ""
    cat_path = (source.get("CW_ROLE_CATALOG_PATH") or "").strip() or None
    resolve_role(str(role_name), path=cat_path)


def translate_floor_workspec(
    args,
    brief,
    repo: str,
    branch: str = "",
    base: str = "main",
    operation_id: str | None = None,
    idempotency_key: str | None = None,
    deadline_epoch_s: int | None = None,
    landing_destination: str = "",
    transport_kind: str = "http",
    env=None,
    now=None,
) -> tuple[dict, dict]:
    """Translate a FleetKit role launch into `(workspec.v1, workspec.envelope.v1)` (fail closed)."""
    source = os.environ if env is None else env
    role_name = getattr(args, "role", None) or getattr(args, "agent", None) or ""
    cat_path = (source.get("CW_ROLE_CATALOG_PATH") or "").strip() or None
    now_s = int(time.time() if now is None else now)
    hard_s = _positive_seconds(getattr(args, "hard", None), 8 * 3600)
    dl = int(deadline_epoch_s) if deadline_epoch_s is not None else now_s + hard_s
    name = str(getattr(args, "name", None) or "worker")
    op_id = operation_id or ("op_" + _short_hash(name, repo, now_s, brief))
    idem = idempotency_key or ("idem_" + _short_hash(name, repo, base))
    spec = translate_role_to_workspec(
        role_name=str(role_name),
        operation_id=op_id,
        idempotency_key=idem,
        repo=repo,
        ref=base or "main",
        brief_text=str(brief or ""),
        deadline_epoch_s=dl,
        branch=str(branch or ""),
        landing_destination=str(landing_destination or ""),
        supervisor_delivery_target=getattr(args, "reports_to", None) or None,
        correlation_id=("issue-" + str(args.issue)) if getattr(args, "issue", None) is not None else None,
        catalog_path=cat_path,
    )
    if transport_kind == "http":
        envelope = make_http_envelope(spec)
    elif transport_kind == "queue":
        envelope = make_queue_inline_envelope(spec)
    elif transport_kind == "child_file":
        envelope = make_child_file_envelope([spec])
    else:
        raise CodecError("invalid_schema_version", "unsupported transport_kind")
    return spec, envelope
