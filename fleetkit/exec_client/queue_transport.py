"""Fail-closed Azure Queue + Blob transport for laptop generic execution (`workspec.v1`).

Uses only what the owner's laptop already holds (Azure Queue + Blob SAS or owner's Azure AD sign-in),
with zero `/v1/work/*` proxy on the cloud switchboard and zero new credentials:
  - Submit: `workspec.envelope.v1` `op="admit"` (inline <= 60 KiB base64, else `spec_blob` + `spec_blob_sha256`)
    enqueued as `<QueueMessage><MessageText>base64</MessageText></QueueMessage>` (single attempt; never blind-retries).
  - Cancel: `workspec.envelope.v1` `op="cancel"` on the same queue (single attempt; returns `outcome="unknown"` so
    Lean `exec.cancel_step` keeps `cancel_unknown` until confirmed via Blob lookup).
  - Lookup: `GET <blob_url>/work/by-key/<sha256(key)>.json` (404 -> `lookup_status="absent"`, 200 -> `workspec.lookup.v1`).
  - Artifact fetch: `GET <artifacts_blob_url>/<work_id>/<path>` using an on-demand Azure AD storage bearer token
    (`https://storage.azure.com/`) from the owner's sign-in; token is never stored, logged, or sent elsewhere,
    `az login` is never invoked, and expired sign-in raises `TransportError("azure_login_expired", ...)`.
"""
from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
import re
import socket
import ssl
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable

from fleetkit.exec_client.codec import (
    LOOKUP_SCHEMA,
    CodecError,
    artifact_blob_path,
    blob_lookup_path_for_key,
    make_queue_blob_envelope,
    make_queue_cancel_envelope,
    make_queue_inline_envelope,
    parse_strict_json,
    validate_idempotency_key,
    validate_lookup_response,
)
from fleetkit.exec_client.http_transport import (
    DEFAULT_BACKOFF_BASE_S,
    DEFAULT_BACKOFF_CAP_S,
    DEFAULT_MAX_REQUEST_BYTES,
    DEFAULT_MAX_RESPONSE_BYTES,
    DEFAULT_MAX_RETRIES,
    DEFAULT_TIMEOUT_S,
    MAX_ARTIFACT_BYTES,
    MAX_REQUEST_BYTES_LIMIT,
    MAX_RESPONSE_BYTES_LIMIT,
    MAX_RETRIES_LIMIT,
    MAX_TIMEOUT_S,
    TransportError,
    _NoRedirectHandler,
    _read_bounded,
    validate_base_url,
)

QUEUE_INLINE_BASE64_LIMIT = 60 * 1024
AZURE_STORAGE_API_VERSION = "2020-10-02"
AZURE_STORAGE_RESOURCE = "https://storage.azure.com/"
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_RETRYABLE_HTTP_STATUS = frozenset({429, 502, 503, 504})


def exec_queue_enabled(env=None) -> bool:
    """True only when opt-in laptop Queue/Blob generic execution mode is enabled (`CW_FLOOR_EXEC_QUEUE`). Off by default."""
    source = os.environ if env is None else env
    return (source.get("CW_FLOOR_EXEC_QUEUE") or "").strip().lower() in ("1", "true", "yes")


def default_azure_storage_token_provider(
    *,
    azure_config_dir: str | None = None,
    timeout_s: float = 15.0,
    runner: Callable = subprocess.run,
) -> Callable[[], str]:
    """Return a callable fetching a fresh Azure AD storage bearer token via `az account get-access-token`.

    Never invokes `az login`, never caches tokens on disk, and fails closed with
    `TransportError("azure_login_expired", ...)` when the owner's sign-in is missing or expired.
    """
    def _fetch() -> str:
        env = dict(os.environ)
        cfg = (azure_config_dir or env.get("CW_AZURE_CONFIG_DIR") or "").strip()
        if cfg:
            env["AZURE_CONFIG_DIR"] = os.path.expanduser(cfg)
        argv = [
            "az",
            "account",
            "get-access-token",
            "--resource",
            AZURE_STORAGE_RESOURCE,
            "--query",
            "accessToken",
            "-o",
            "tsv",
        ]
        try:
            done = runner(argv, env=env, capture_output=True, text=True, timeout=timeout_s)
        except (OSError, subprocess.TimeoutExpired):
            raise TransportError(
                "azure_login_expired",
                "Azure sign-in expired or unavailable; run az login to fetch the full artifact",
            ) from None
        if done.returncode != 0:
            raise TransportError(
                "azure_login_expired",
                "Azure sign-in expired or unavailable; run az login to fetch the full artifact",
            )
        tok = (done.stdout or "").strip()
        if not tok or any(ord(ch) < 0x21 or ord(ch) > 0x7E for ch in tok):
            raise TransportError(
                "azure_login_expired",
                "Azure sign-in returned an empty or invalid token; run az login to fetch the full artifact",
            )
        return tok

    return _fetch


def derive_artifacts_blob_url(blob_url: str, container_name: str = "floor-artifacts") -> str:
    """Derive `https://<account>.blob.core.windows.net/<container_name>` from a configured `CW_FLOOR_BLOB_URL`."""
    clean = validate_base_url(blob_url)
    parts = urllib.parse.urlsplit(clean)
    cname = str(container_name or "").strip().strip("/")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,62}", cname):
        raise TransportError("invalid_base_url", "invalid artifacts container name")
    return f"{parts.scheme}://{parts.netloc}/{cname}"


def _clean_sas(provider: Callable[[], str] | None) -> str:
    if provider is None:
        return ""
    try:
        raw = provider()
    except Exception as err:
        raise TransportError("token_unavailable", f"SAS provider failed ({type(err).__name__})") from None
    if raw is None:
        return ""
    val = str(raw).strip().lstrip("?")
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F or ch in (" ", "\t") for ch in val):
        raise TransportError("token_unavailable", "SAS contains forbidden characters")
    return val


def _xml_queue_message(payload_dict: dict) -> tuple[bytes, int]:
    raw_json = json.dumps(payload_dict, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    b64 = base64.b64encode(raw_json).decode("ascii")
    xml = f"<QueueMessage><MessageText>{b64}</MessageText></QueueMessage>".encode("ascii")
    return xml, len(b64)


class ExecQueueBlobTransport:
    """Duck-typed Queue + Blob transport compatible with `ExecHttpClient` and `fleetkit.exec_client.lifecycle`."""

    def __init__(
        self,
        *,
        queue_url: str,
        blob_url: str,
        artifacts_blob_url: str | None = None,
        queue_sas_provider: Callable[[], str] | None = None,
        blob_sas_provider: Callable[[], str] | None = None,
        azure_token_provider: Callable[[], str] | None = None,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        max_request_bytes: int = DEFAULT_MAX_REQUEST_BYTES,
        max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
        max_retries: int = DEFAULT_MAX_RETRIES,
        backoff_base_s: float = DEFAULT_BACKOFF_BASE_S,
        backoff_cap_s: float = DEFAULT_BACKOFF_CAP_S,
        ssl_context: ssl.SSLContext | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ):
        self._queue_url = validate_base_url(queue_url)
        self._blob_url = validate_base_url(blob_url)
        self._artifacts_blob_url = (
            validate_base_url(artifacts_blob_url)
            if artifacts_blob_url
            else derive_artifacts_blob_url(self._blob_url)
        )
        if isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float)) or not (0 < float(timeout_s) <= MAX_TIMEOUT_S):
            raise TransportError("invalid_config", "timeout_s must be within (0, 60]")
        if isinstance(max_request_bytes, bool) or not isinstance(max_request_bytes, int) or not (1 <= max_request_bytes <= MAX_REQUEST_BYTES_LIMIT):
            raise TransportError("invalid_config", "max_request_bytes out of bounds")
        if isinstance(max_response_bytes, bool) or not isinstance(max_response_bytes, int) or not (1 <= max_response_bytes <= MAX_RESPONSE_BYTES_LIMIT):
            raise TransportError("invalid_config", "max_response_bytes out of bounds")
        if isinstance(max_retries, bool) or not isinstance(max_retries, int) or not (0 <= max_retries <= MAX_RETRIES_LIMIT):
            raise TransportError("invalid_config", "max_retries must be within [0, 5]")

        self._queue_sas_provider = queue_sas_provider
        self._blob_sas_provider = blob_sas_provider
        self._azure_token_provider = azure_token_provider
        self._timeout_s = float(timeout_s)
        self._max_request_bytes = int(max_request_bytes)
        self._max_response_bytes = int(max_response_bytes)
        self._max_retries = int(max_retries)
        self._backoff_base_s = float(backoff_base_s)
        self._backoff_cap_s = float(backoff_cap_s)
        self._sleep_fn = sleep_fn

        ctx = ssl_context if ssl_context is not None else ssl.create_default_context()
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            _NoRedirectHandler(),
            urllib.request.HTTPSHandler(context=ctx),
        )

    def __repr__(self) -> str:
        return (
            f"ExecQueueBlobTransport(queue_url={self._queue_url!r}, "
            f"blob_url={self._blob_url!r}, artifacts_blob_url={self._artifacts_blob_url!r})"
        )

    def _get_azure_token(self) -> str:
        if not callable(self._azure_token_provider):
            raise TransportError(
                "azure_login_expired",
                "Azure sign-in provider is not configured; run az login to fetch the full artifact",
            )
        try:
            tok = self._azure_token_provider()
        except TransportError:
            raise
        except Exception:
            raise TransportError(
                "azure_login_expired",
                "Azure sign-in expired or unavailable; run az login to fetch the full artifact",
            ) from None
        if not isinstance(tok, str) or not tok.strip():
            raise TransportError(
                "azure_login_expired",
                "Azure sign-in returned an empty token; run az login to fetch the full artifact",
            )
        stripped = tok.strip()
        if any(ord(ch) < 0x21 or ord(ch) > 0x7E for ch in stripped):
            raise TransportError("azure_login_expired", "Azure sign-in token contains forbidden characters")
        return stripped

    def _http_once(
        self,
        method: str,
        url: str,
        *,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
        max_response_bytes: int | None = None,
    ) -> tuple[int, bytes]:
        if body is not None and len(body) > self._max_request_bytes:
            raise TransportError("request_too_large", "HTTP request exceeds maximum byte limit")
        req = urllib.request.Request(url=url, data=body, headers=dict(headers or {}), method=method)
        limit = self._max_response_bytes if max_response_bytes is None else min(int(max_response_bytes), MAX_RESPONSE_BYTES_LIMIT)
        try:
            with self._opener.open(req, timeout=self._timeout_s) as resp:
                status = int(resp.getcode() or 0)
                if 300 <= status < 400:
                    raise TransportError("redirect_forbidden", f"HTTP redirect ({status}) is forbidden", status_code=status)
                return status, _read_bounded(resp, limit)
        except TransportError:
            raise
        except urllib.error.HTTPError as err:
            status = int(err.code or 0)
            if 300 <= status < 400:
                raise TransportError("redirect_forbidden", f"HTTP redirect ({status}) is forbidden", status_code=status) from None
            try:
                raw = _read_bounded(err, limit)
            except TransportError:
                raise
            except Exception:
                raw = b""
            return status, raw
        except (urllib.error.URLError, http.client.HTTPException, socket.timeout, TimeoutError, OSError) as err:
            raise TransportError("transport_io_error", f"HTTP transport error ({type(err).__name__})") from None

    def _http_idempotent(
        self,
        method: str,
        url: str,
        *,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
        max_response_bytes: int | None = None,
    ) -> tuple[int, bytes]:
        attempts = 1 + self._max_retries
        last_err: TransportError | None = None
        for attempt in range(attempts):
            try:
                status, raw = self._http_once(
                    method, url, body=body, headers=headers, max_response_bytes=max_response_bytes
                )
                if status in _RETRYABLE_HTTP_STATUS and attempt + 1 < attempts:
                    delay = min(self._backoff_cap_s, self._backoff_base_s * (2 ** attempt))
                    self._sleep_fn(delay)
                    continue
                return status, raw
            except TransportError as err:
                if err.code in ("redirect_forbidden", "request_too_large", "response_too_large", "token_unavailable", "azure_login_expired"):
                    raise
                last_err = err
                if attempt + 1 < attempts:
                    delay = min(self._backoff_cap_s, self._backoff_base_s * (2 ** attempt))
                    self._sleep_fn(delay)
                    continue
                raise last_err
        assert last_err is not None
        raise last_err

    def _with_sas_or_bearer(self, base_url: str, path: str, sas_provider: Callable[[], str] | None) -> tuple[str, dict[str, str]]:
        sas = _clean_sas(sas_provider)
        clean_path = "/" + path.lstrip("/")
        if sas:
            return f"{base_url}{clean_path}?{sas}", {}
        token = self._get_azure_token()
        return f"{base_url}{clean_path}", {
            "Authorization": f"Bearer {token}",
            "x-ms-version": AZURE_STORAGE_API_VERSION,
        }

    def prepare_admission(self, spec: dict) -> tuple[bytes, tuple[str, bytes] | None]:
        """Validate `spec`, build inline or blob `workspec.envelope.v1`, and check credentials pre-send."""
        inline_env = make_queue_inline_envelope(spec)
        xml_bytes, b64_len = _xml_queue_message(inline_env)
        blob_upload: tuple[str, bytes] | None = None
        if b64_len > QUEUE_INLINE_BASE64_LIMIT:
            op_id = str(spec.get("operation_id") or "op")
            blob_path = f"work/specs/{op_id}.json"
            blob_env, blob_bytes = make_queue_blob_envelope(spec, blob_path)
            if len(blob_bytes) > self._max_request_bytes:
                raise TransportError("request_too_large", "spec blob exceeds maximum request size")
            xml_bytes, _ = _xml_queue_message(blob_env)
            blob_upload = (blob_path, blob_bytes)
        if len(xml_bytes) > self._max_request_bytes:
            raise TransportError("request_too_large", "queue message exceeds maximum request size")
        # Validate credentials eagerly before persisting transport_queued.
        self._with_sas_or_bearer(self._queue_url, "/messages", self._queue_sas_provider)
        if blob_upload is not None:
            self._with_sas_or_bearer(self._blob_url, "/" + blob_upload[0], self._blob_sas_provider)
        return xml_bytes, blob_upload

    def submit_admission(self, spec: dict, *, prepared=None) -> dict:
        """Enqueue `workspec.envelope.v1` `op="admit"` (single attempt; NEVER blind-retries)."""
        if prepared is None:
            xml_bytes, blob_upload = self.prepare_admission(spec)
        else:
            xml_bytes, blob_upload = prepared

        try:
            if blob_upload is not None:
                blob_path, blob_bytes = blob_upload
                put_url, put_hdrs = self._with_sas_or_bearer(self._blob_url, "/" + blob_path, self._blob_sas_provider)
                put_hdrs.update({
                    "x-ms-blob-type": "BlockBlob",
                    "Content-Type": "application/json",
                })
                put_status, _ = self._http_once("PUT", put_url, body=blob_bytes, headers=put_hdrs)
                if put_status not in (200, 201):
                    return {
                        "outcome": "indeterminate",
                        "status_code": put_status,
                        "decision": "",
                        "work_id": "",
                        "state": "indeterminate",
                        "error_code": "ambiguous_dispatch_no_replay",
                        "reason": f"blob_put_status_{put_status}",
                    }
            q_url, q_hdrs = self._with_sas_or_bearer(self._queue_url, "/messages", self._queue_sas_provider)
            q_hdrs["Content-Type"] = "application/xml"
            status, _ = self._http_once("POST", q_url, body=xml_bytes, headers=q_hdrs)
        except TransportError as err:
            if err.code in ("request_too_large", "token_unavailable", "azure_login_expired"):
                raise
            return {
                "outcome": "indeterminate",
                "status_code": err.status_code,
                "decision": "",
                "work_id": "",
                "state": "indeterminate",
                "error_code": "ambiguous_dispatch_no_replay",
                "reason": err.code,
            }

        if status in (200, 201):
            return {
                "outcome": "queued",
                "status_code": status,
                "decision": "transport_queued",
                "work_id": "",
                "state": "transport_queued",
                "error_code": "",
            }
        return {
            "outcome": "indeterminate",
            "status_code": status,
            "decision": "",
            "work_id": "",
            "state": "indeterminate",
            "error_code": "ambiguous_dispatch_no_replay",
            "reason": f"queue_post_status_{status}",
        }

    def lookup_by_idempotency_key(self, idempotency_key: str) -> dict:
        """Read `work/by-key/<sha256(key)>.json` from Blob; 404 maps to `lookup_status="absent"`."""
        key = validate_idempotency_key(idempotency_key)
        path = blob_lookup_path_for_key(key)
        url, hdrs = self._with_sas_or_bearer(self._blob_url, "/" + path, self._blob_sas_provider)
        hdrs["Accept"] = "application/json"
        status, raw = self._http_idempotent("GET", url, headers=hdrs)
        if status == 404:
            return validate_lookup_response({
                "schema": LOOKUP_SCHEMA,
                "lookup_status": "absent",
                "idempotency_key": key,
                "work_id": "",
                "state": "",
                "spec_sha256": "",
                "first_operation_id": "",
                "last_operation_id": "",
                "resolved_rev": "",
                "result_id": "",
            })
        if status != 200:
            raise TransportError("transport_http_error", f"blob lookup failed with HTTP {status}", status_code=status)
        parsed = parse_strict_json(raw)
        return validate_lookup_response(parsed)

    def cancel_admission(self, work_id: str, *, operation_id: str | None = None) -> dict:
        """Enqueue `workspec.envelope.v1` `op="cancel"` (single attempt; never assumes cancelled on enqueue)."""
        wid = validate_idempotency_key(work_id)
        op_id = operation_id or ("op_cancel_" + hashlib.sha256(f"{wid}:{time.time_ns()}".encode("utf-8")).hexdigest()[:16])
        env = make_queue_cancel_envelope(wid, op_id)
        xml_bytes, _ = _xml_queue_message(env)
        q_url, q_hdrs = self._with_sas_or_bearer(self._queue_url, "/messages", self._queue_sas_provider)
        q_hdrs["Content-Type"] = "application/xml"
        try:
            status, _ = self._http_once("POST", q_url, body=xml_bytes, headers=q_hdrs)
        except TransportError as err:
            if err.code in ("request_too_large", "token_unavailable", "azure_login_expired"):
                raise
            return {
                "outcome": "unknown",
                "status_code": err.status_code,
                "work_id": wid,
                "state": "",
                "terminal_preserved": False,
                "cancelled_ids": [],
                "error_code": "cancel_outcome_unknown",
                "reason": err.code,
            }
        # Queue enqueue (even HTTP 201) never confirms platform cancellation; caller reconciles via Blob lookup.
        return {
            "outcome": "unknown",
            "status_code": status,
            "work_id": wid,
            "state": "",
            "terminal_preserved": False,
            "cancelled_ids": [],
            "error_code": "cancel_outcome_unknown",
            "reason": "cancel_enqueued_pending_lookup" if status in (200, 201) else f"queue_cancel_status_{status}",
        }

    def fetch_work_artifact(
        self,
        *,
        work_id: str,
        artifact_path: str,
        expected_sha256: str,
        expected_bytes: int,
        max_bytes: int = MAX_ARTIFACT_BYTES,
    ) -> bytes:
        """Fetch `<work_id>/<artifact_path>` from `floor-artifacts` via owner's Azure AD sign-in and verify sha256+bytes."""
        rel_path = artifact_blob_path(work_id, artifact_path)
        if not isinstance(expected_sha256, str) or not _SHA256_HEX_RE.fullmatch(expected_sha256):
            raise CodecError("invalid_brief_digest", "invalid expected_sha256")
        limit = min(int(max_bytes), MAX_ARTIFACT_BYTES)
        if isinstance(expected_bytes, bool) or not isinstance(expected_bytes, int) or expected_bytes < 0 or expected_bytes > limit:
            raise TransportError("response_too_large", "artifact expected_bytes exceeds maximum limit")
        encoded_rel = "/".join(urllib.parse.quote(seg, safe="._-:") for seg in rel_path.split("/"))
        token = self._get_azure_token()
        url = f"{self._artifacts_blob_url}/{encoded_rel}"
        hdrs = {
            "Authorization": f"Bearer {token}",
            "x-ms-version": AZURE_STORAGE_API_VERSION,
            "Accept": "*/*",
        }
        status, raw = self._http_idempotent("GET", url, headers=hdrs, max_response_bytes=limit)
        if status in (401, 403):
            raise TransportError(
                "azure_login_expired",
                "Azure sign-in expired or unauthorized for artifact blob; run az login to fetch the full artifact",
                status_code=status,
            )
        if status != 200:
            raise TransportError("not_found" if status == 404 else "transport_http_error", f"artifact blob fetch failed with HTTP {status}", status_code=status)
        if len(raw) != expected_bytes or hashlib.sha256(raw).hexdigest() != expected_sha256:
            raise CodecError("invalid_brief_digest", "fetched artifact sha256 or byte length mismatch")
        return raw
