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
from fleetkit.exec_client.http_transport import ExecHttpTransport, TransportError, validate_base_url


def exec_http_transport_enabled(env=None) -> bool:
    """True only when opt-in HTTP transport mode is enabled (`CW_FLOOR_EXEC_HTTP` in 1/true/yes). Off by default."""
    source = os.environ if env is None else env
    return (source.get("CW_FLOOR_EXEC_HTTP") or "").strip().lower() in ("1", "true", "yes")


def resolve_trusted_exec_base_url(env=None) -> str:
    """Read and validate the execution-platform base URL strictly from trusted config (`CW_FLOOR_EXEC_BASE_URL`)."""
    source = os.environ if env is None else env
    raw = (source.get("CW_FLOOR_EXEC_BASE_URL") or "").strip()
    return validate_base_url(raw)


def build_exec_http_transport(*, token_provider, env=None, **kwargs) -> ExecHttpTransport:
    """Construct an `ExecHttpTransport` only when opt-in mode is enabled, using trusted config base URL."""
    if not exec_http_transport_enabled(env=env):
        raise TransportError("transport_disabled", "generic execution HTTP transport is disabled by default (set CW_FLOOR_EXEC_HTTP=1)")
    base_url = resolve_trusted_exec_base_url(env=env)
    return ExecHttpTransport(base_url=base_url, token_provider=token_provider, **kwargs)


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
    child_landing_destinations: list[str] | tuple[str, ...] | None = None,
    child_delegatable_roles: list[str] | tuple[str, ...] | None = None,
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
    ref_base = base or "main"
    eff_child_dests = child_landing_destinations if child_landing_destinations is not None else getattr(args, "child_landing_destinations", None)
    eff_child_roles = child_delegatable_roles if child_delegatable_roles is not None else getattr(args, "child_delegatable_roles", None)
    spec = translate_role_to_workspec(
        role_name=str(role_name),
        operation_id=op_id,
        idempotency_key=idem,
        repo=repo,
        ref=ref_base,
        brief_text=str(brief or ""),
        deadline_epoch_s=dl,
        branch=str(branch or ""),
        landing_destination=str(landing_destination or ""),
        supervisor_delivery_target=getattr(args, "reports_to", None) or None,
        correlation_id=("issue-" + str(args.issue)) if getattr(args, "issue", None) is not None else None,
        child_landing_destinations=eff_child_dests,
        child_delegatable_roles=eff_child_roles,
        catalog_path=cat_path,
    )
    if transport_kind in ("http", "child_file"):
        spec.pop("client_label", None)
    if transport_kind == "http":
        envelope = make_http_envelope(spec)
    elif transport_kind == "queue":
        envelope = make_queue_inline_envelope(spec)
    elif transport_kind == "child_file":
        envelope = make_child_file_envelope([spec])
    else:
        raise CodecError("invalid_schema_version", "unsupported transport_kind")
    return spec, envelope
