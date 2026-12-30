"""Thin opt-in Floor adapter bridging `bin/cloud_floor.py` args into `workspec.v1` envelopes."""
from __future__ import annotations

import hashlib
import os
import re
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
from fleetkit.exec_client.queue_transport import ExecQueueBlobTransport, default_azure_storage_token_provider


def exec_http_transport_enabled(env=None) -> bool:
    """True only when opt-in HTTP transport mode is enabled (`CW_FLOOR_EXEC_HTTP` in 1/true/yes). Off by default."""
    source = os.environ if env is None else env
    return (source.get("CW_FLOOR_EXEC_HTTP") or "").strip().lower() in ("1", "true", "yes")


def exec_queue_transport_enabled(env=None) -> bool:
    """True only when opt-in Queue+Blob transport mode is enabled (`CW_FLOOR_EXEC_QUEUE` in 1/true/yes). Off by default."""
    source = os.environ if env is None else env
    return (source.get("CW_FLOOR_EXEC_QUEUE") or "").strip().lower() in ("1", "true", "yes")


def resolve_exec_transport_mode(env=None) -> str:
    """Select generic execution transport from env: 'queue', 'http', or 'legacy'.

    Fails closed (`TransportError('conflicting_exec_transport', ...)`) when both
    `CW_FLOOR_EXEC_HTTP` and `CW_FLOOR_EXEC_QUEUE` are enabled simultaneously.
    """
    http_on = exec_http_transport_enabled(env=env)
    queue_on = exec_queue_transport_enabled(env=env)
    if http_on and queue_on:
        raise TransportError(
            "conflicting_exec_transport",
            "both CW_FLOOR_EXEC_HTTP and CW_FLOOR_EXEC_QUEUE are enabled; set at most one",
        )
    if queue_on:
        return "queue"
    if http_on:
        return "http"
    return "legacy"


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


def build_exec_queue_transport(*, env=None, azure_token_provider=None, **kwargs) -> ExecQueueBlobTransport:
    """Construct an `ExecQueueBlobTransport` using owner Azure AD sign-in and configured storage URLs."""
    source = os.environ if env is None else env
    if not exec_queue_transport_enabled(env=source):
        raise TransportError("transport_disabled", "generic execution Queue+Blob transport is disabled by default (set CW_FLOOR_EXEC_QUEUE=1)")
    queue_url = (source.get("CW_FLOOR_EXEC_QUEUE_URL") or source.get("CW_FLOOR_QUEUE_URL") or "").strip()
    blob_url = (source.get("CW_FLOOR_EXEC_BLOB_URL") or source.get("CW_FLOOR_BLOB_URL") or "").strip()
    artifacts_url = (source.get("CW_FLOOR_EXEC_ARTIFACTS_BLOB_URL") or source.get("CW_FLOOR_ARTIFACTS_BLOB_URL") or "").strip() or None
    if not queue_url or not blob_url:
        raise TransportError(
            "missing_storage_url",
            "CW_FLOOR_QUEUE_URL and CW_FLOOR_BLOB_URL (or CW_FLOOR_EXEC_QUEUE_URL / CW_FLOOR_EXEC_BLOB_URL) are required for CW_FLOOR_EXEC_QUEUE=1",
        )
    env_name = (source.get("CW_FLOOR_ENVIRONMENT") or source.get("FLOOR_ENVIRONMENT") or "").strip().lower()
    blob_is_stg = blob_url.rstrip("/").endswith("-stg")
    is_stg = (env_name == "staging") or blob_is_stg
    is_prod = (not blob_is_stg) and env_name in ("", "production")
    if artifacts_url:
        art_is_stg = artifacts_url.rstrip("/").endswith("-stg")
        if is_stg and not art_is_stg:
            raise TransportError(
                "artifacts_environment_mismatch",
                "staging job cannot use non-staging artifacts container",
            )
        if is_prod and art_is_stg:
            raise TransportError(
                "artifacts_environment_mismatch",
                "production job cannot use staging artifacts container",
            )
    elif is_stg:
        from .queue_transport import derive_artifacts_blob_url
        artifacts_url = derive_artifacts_blob_url(blob_url, container_name="floor-artifacts-stg")
    az_cfg = (source.get("CW_AZURE_CONFIG_DIR") or "").strip() or None
    provider = azure_token_provider if azure_token_provider is not None else default_azure_storage_token_provider(azure_config_dir=az_cfg)
    return ExecQueueBlobTransport(
        queue_url=queue_url,
        blob_url=blob_url,
        artifacts_blob_url=artifacts_url,
        azure_token_provider=provider,
        **kwargs,
    )


def build_exec_transport(*, token_provider=None, auth_scheme: str = "bearer", env=None, azure_token_provider=None, **kwargs):
    """Build the configured generic execution transport (`queue` or `http`); fails closed on conflict or disabled."""
    mode = resolve_exec_transport_mode(env=env)
    if mode == "queue":
        return build_exec_queue_transport(env=env, azure_token_provider=azure_token_provider, **kwargs)
    if mode == "http":
        return build_exec_http_transport(token_provider=token_provider, auth_scheme=auth_scheme, env=env, **kwargs)
    raise TransportError("transport_disabled", "generic execution transport is disabled (set CW_FLOOR_EXEC_QUEUE=1 or CW_FLOOR_EXEC_HTTP=1)")


def _short_hash(*parts) -> str:
    return hashlib.sha256("\0".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:16]


_DURATION_SECONDS_RE = re.compile(r"^([0-9]+)([smh]?)$")
_DURATION_UNIT_SECONDS = {"": 1, "s": 1, "m": 60, "h": 3600}


def parse_positive_duration_seconds(value, default: int, *, flag: str = "duration") -> int:
    """Parse a positive duration in whole seconds or `<N><s|m|h>`; return `default` only when omitted.

    Raises `ValueError` naming `value` for zero, negative, or malformed inputs (never silent fallback).
    """
    if value is None:
        return default
    if isinstance(value, bool):
        raise ValueError(f"bad {flag} {value!r} (use positive seconds or a number with s, m, h, e.g. 1800, 30m, 2h)")
    if isinstance(value, int):
        if value <= 0:
            raise ValueError(f"bad {flag} {value!r} (must be > 0; use seconds or s, m, h, e.g. 1800, 30m, 2h)")
        return value
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return default
        m = _DURATION_SECONDS_RE.fullmatch(raw)
        if not m:
            raise ValueError(f"bad {flag} {value!r} (use positive seconds or a number with s, m, h, e.g. 1800, 30m, 2h)")
        total = int(m.group(1)) * _DURATION_UNIT_SECONDS[m.group(2)]
        if total <= 0:
            raise ValueError(f"bad {flag} {value!r} (must be > 0; use seconds or s, m, h, e.g. 1800, 30m, 2h)")
        return total
    raise ValueError(f"bad {flag} {value!r} (use positive seconds or a number with s, m, h, e.g. 1800, 30m, 2h)")


def _positive_seconds(value, default: int, *, flag: str = "duration") -> int:
    return parse_positive_duration_seconds(value, default, flag=flag)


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
    max_children: int | str | None = None,
    transport_kind: str = "http",
    env=None,
    now=None,
) -> tuple[dict, dict]:
    """Translate a FleetKit role launch into `(workspec.v1, workspec.envelope.v1)` (fail closed)."""
    source = os.environ if env is None else env
    role_name = getattr(args, "role", None) or getattr(args, "agent", None) or ""
    cat_path = (source.get("CW_ROLE_CATALOG_PATH") or "").strip() or None
    now_s = int(time.time() if now is None else now)
    hard_s = _positive_seconds(getattr(args, "hard", None), 8 * 3600, flag="--hard")
    dl = int(deadline_epoch_s) if deadline_epoch_s is not None else now_s + hard_s
    name = str(getattr(args, "name", None) or "worker")
    op_id = operation_id or ("op_" + _short_hash(name, repo, now_s, brief))
    idem = idempotency_key or ("idem_" + _short_hash(name, repo, base))
    ref_base = base or "main"
    eff_child_dests = child_landing_destinations if child_landing_destinations is not None else getattr(args, "child_landing_destinations", None)
    eff_child_roles = child_delegatable_roles if child_delegatable_roles is not None else getattr(args, "child_delegatable_roles", None)
    eff_max_children = max_children if max_children is not None else getattr(args, "max_children", None)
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
        max_children=eff_max_children,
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
