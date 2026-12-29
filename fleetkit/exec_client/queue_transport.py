r"""Thin, fail-closed Azure Queue + Blob transport for laptop generic execution (`workspec.v1`).

Implements the exact same transport interface as `ExecHttpTransport` so the existing
reviewed `SupervisorLoop`, `SupervisorReceiptStore`, cross-process lock, `ExecHttpClient`,
and `fleetkit.exec_client.lifecycle` helpers run directly on top of Azure Queue + Blob
with the owner's own Azure sign-in (zero cloud switchboard changes, zero new credentials):
  - Submit: `workspec.envelope.v1` `op="admit"` (inline <= 60 KiB base64, else `spec_blob` + `spec_blob_sha256`),
    single attempt; never blind-retries.
  - Cancel: `workspec.envelope.v1` `op="cancel"` with one stable deterministic `operation_id`,
    single attempt; returns `outcome="unknown"` until Blob lookup confirms `cancelled`.
  - Lookup: `GET <blob_url>/work/by-key/<sha256(key)>.json`; 404 -> `lookup_status="pending_or_unknown"`.
  - Pending receipts: reads & verifies `work/cursors/<sha256(sup_id)>.json` (supervisor_id match),
    lists ONLY entries AFTER `last_acked_seq` with exact `^{prefix}([0-9]{20})\.json$` names,
    fails closed on truncated listing, stops the pass on sign-in/network `TransportError`,
    and quarantines only truly damaged (`CodecError`) records.
  - Ack: enqueues flat 8-key `workspec.envelope.v1` `op="ack"` and returns `queued=True, acked=False`
    ("sent, not confirmed"; confirmation comes from `work/cursors/<sha256(sup_id)>.json`).
  - Artifacts: `GET <artifacts_blob_url>/{work_id}/{sha256}-{safe_rel}` via owner's Azure AD sign-in
    (`https://storage.azure.com/`), pinned to `*.blob.core.windows.net` (port 443 only, same storage account),
    never storing/logging tokens, never running `az login`, verifying `sha256` and `bytes`.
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
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Callable

from fleetkit.exec_client.codec import (
    ACK_CURSOR_SCHEMA,
    LOOKUP_SCHEMA,
    CodecError,
    blob_ack_cursor_path,
    blob_lookup_path_for_key,
    blob_receipt_path,
    blob_receipt_prefix,
    make_ack_envelope,
    make_queue_ack_envelope,
    make_queue_blob_envelope,
    make_queue_cancel_envelope,
    make_queue_inline_envelope,
    parse_strict_json,
    validate_ack_cursor,
    validate_idempotency_key,
    validate_lookup_response,
    validate_result_receipt,
    validate_supervisor_id,
    work_artifact_blob_path,
)
from fleetkit.exec_client.http_transport import (
    DEFAULT_BACKOFF_BASE_S,
    DEFAULT_BACKOFF_CAP_S,
    DEFAULT_MAX_REQUEST_BYTES,
    DEFAULT_MAX_RESPONSE_BYTES,
    DEFAULT_MAX_RETRIES,
    DEFAULT_TIMEOUT_S,
    MAX_ARTIFACT_BYTES,
    MAX_BUNDLE_ARTIFACT_BYTES,
    MAX_REQUEST_BYTES_LIMIT,
    MAX_RESPONSE_BYTES_LIMIT,
    MAX_RETRIES_LIMIT,
    MAX_TIMEOUT_S,
    TransportError,
    _NoRedirectHandler,
    _is_loopback_host,
    _read_bounded,
    validate_base_url,
)

QUEUE_INLINE_BASE64_LIMIT = 60 * 1024
AZURE_STORAGE_API_VERSION = "2020-10-02"
AZURE_STORAGE_RESOURCE = "https://storage.azure.com/"
_AZURE_QUEUE_HOST_RE = re.compile(r"^[a-z0-9]{3,24}\.queue\.core\.windows\.net$")
_AZURE_BLOB_HOST_RE = re.compile(r"^[a-z0-9]{3,24}\.blob\.core\.windows\.net$")
_RETRYABLE_HTTP_STATUS = frozenset({429, 502, 503, 504})
MAX_LIST_PAGES = 100


def exec_queue_enabled(env=None) -> bool:
    """True only when opt-in laptop Queue/Blob generic execution mode is enabled (`CW_FLOOR_EXEC_QUEUE`). Off by default."""
    source = os.environ if env is None else env
    return (source.get("CW_FLOOR_EXEC_QUEUE") or "").strip().lower() in ("1", "true", "yes")


def _validate_storage_url(raw_url: str, *, kind: str) -> tuple[str, str]:
    """Validate and pin an Azure Storage URL (`kind` in `queue`, `blob`); returns `(clean_url, account_or_loopback)`."""
    clean = validate_base_url(raw_url)
    parsed = urllib.parse.urlsplit(clean)
    host = (parsed.hostname or "").strip().lower()
    if _is_loopback_host(host):
        return clean, f"loopback:{host}:{parsed.port or ''}"
    if parsed.port is not None and parsed.port != 443:
        raise TransportError("untrusted_storage_host", f"non-443 port forbidden on Azure Storage {kind} endpoint")
    pattern = _AZURE_QUEUE_HOST_RE if kind == "queue" else _AZURE_BLOB_HOST_RE
    if not pattern.fullmatch(host):
        raise TransportError(
            "untrusted_storage_host",
            f"non-loopback {kind}_url host must be a pinned Azure Storage {kind} endpoint",
        )
    account = host.split(".", 1)[0]
    return clean, account


def derive_artifacts_blob_url(blob_url: str, container_name: str | None = None) -> str:
    """Derive `https://<account>.blob.core.windows.net/<container_name>` from a validated `blob_url`.
    When `container_name` is omitted, derives `floor-artifacts-stg` for `-stg` blob containers
    and `floor-artifacts` for production containers (never cross-environment fallback)."""
    clean, _ = _validate_storage_url(blob_url, kind="blob")
    parts = urllib.parse.urlsplit(clean)
    if container_name is None:
        base_container = parts.path.strip("/")
        cname = "floor-artifacts-stg" if base_container.endswith("-stg") else "floor-artifacts"
    else:
        cname = str(container_name or "").strip().strip("/")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,62}", cname):
        raise TransportError("invalid_base_url", "invalid artifacts container name")
    return f"{parts.scheme}://{parts.netloc}/{cname}"


def default_azure_storage_token_provider(
    *,
    azure_config_dir: str | None = None,
    timeout_s: float = 15.0,
    runner: Callable = subprocess.run,
    refresh_margin_s: float = 300.0,
    clock: Callable[[], float] = time.time,
) -> Callable[[], str]:
    """Return a callable fetching an Azure AD storage bearer token via `az account get-access-token`,
    reusing it strictly in memory until `refresh_margin_s` seconds before expiry.

    Never invokes `az login`, never caches tokens on disk, and fails closed with
    `TransportError("azure_login_expired", ...)` when the owner's sign-in is missing or expired.
    """
    lock = threading.Lock()
    cache: list = [None, 0.0]  # [token, expires_at_epoch]

    def _invalidate() -> None:
        with lock:
            cache[0] = None
            cache[1] = 0.0

    def _fetch() -> str:
        now = float(clock())
        with lock:
            if cache[0] and now < (cache[1] - float(refresh_margin_s)):
                return cache[0]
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
            "--output",
            "json",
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
        raw_out = (done.stdout or "").strip()
        tok = ""
        expires_at = float(clock()) + 600.0  # conservative fallback if expires_on absent
        if raw_out.startswith("{"):
            try:
                parsed = json.loads(raw_out)
            except ValueError:
                parsed = None
            if isinstance(parsed, dict):
                tok = str(parsed.get("accessToken") or "").strip()
                exp_val = parsed.get("expires_on")
                if isinstance(exp_val, (int, float)) and not isinstance(exp_val, bool) and exp_val > 0:
                    expires_at = float(exp_val)
                elif isinstance(exp_val, str) and exp_val.strip().isdigit():
                    expires_at = float(int(exp_val.strip()))
        else:
            tok = raw_out
        if not tok or any(ord(ch) < 0x21 or ord(ch) > 0x7E for ch in tok):
            raise TransportError(
                "azure_login_expired",
                "Azure sign-in returned an empty or invalid token; run az login to fetch the full artifact",
            )
        with lock:
            cache[0] = tok
            cache[1] = expires_at
        return tok

    _fetch.invalidate = _invalidate  # type: ignore[attr-defined]
    return _fetch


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


def stable_cancel_operation_id(work_id: str) -> str:
    """Deterministic stable cancel operation_id derived solely from `work_id`."""
    wid = validate_idempotency_key(work_id)
    digest = hashlib.sha256(f"cancel\0{wid}".encode("utf-8")).hexdigest()[:24]
    return f"op_cancel_{digest}"


def _parse_blob_list_xml(raw: bytes) -> tuple[list[str], str]:
    """Parse Azure Storage `EnumerationResults` XML into `(blob_names, next_marker)`."""
    try:
        root = ET.fromstring(raw.decode("utf-8"))
    except (UnicodeDecodeError, ET.ParseError) as err:
        raise CodecError("missing_required_field", f"invalid blob list XML ({type(err).__name__})") from None
    names: list[str] = []
    blobs_el = root.find("Blobs")
    if blobs_el is not None:
        for blob_el in blobs_el.findall("Blob"):
            name_el = blob_el.find("Name")
            if name_el is not None and name_el.text:
                names.append(name_el.text.strip())
    marker_el = root.find("NextMarker")
    next_marker = (marker_el.text or "").strip() if marker_el is not None else ""
    return names, next_marker


def _bucket_prefixes_after(after_seq: int) -> list[str]:
    """Return 17-digit (1,000-seq bucket) prefixes starting at `after_seq + 1` (plus the next bucket).

    Uses real Azure Blob `List Blobs` (`prefix=...`) without ever scanning older 1,000-seq buckets
    retained under 7-day GC, while still detecting sequence gaps and crossing bucket boundaries.
    """
    next_seq = max(1, int(after_seq) + 1)
    cur_bucket = next_seq // 1000
    next_bucket = cur_bucket + 1
    return [f"{cur_bucket:017d}", f"{next_bucket:017d}"]


class ExecQueueBlobTransport:
    """Thin Azure Queue + Blob transport implementing the `SupervisorLoop` & `ExecHttpClient` interface."""

    _supports_incremental_fetch = True

    def __init__(
        self,
        *,
        queue_url: str,
        blob_url: str,
        artifacts_blob_url: str | None = None,
        queue_sas_provider: Callable[[], str] | None = None,
        blob_sas_provider: Callable[[], str] | None = None,
        azure_token_provider: Callable[[], str] | None = None,
        page_size: int = 50,
        max_list_pages: int = MAX_LIST_PAGES,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        max_request_bytes: int = DEFAULT_MAX_REQUEST_BYTES,
        max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
        max_retries: int = DEFAULT_MAX_RETRIES,
        backoff_base_s: float = DEFAULT_BACKOFF_BASE_S,
        backoff_cap_s: float = DEFAULT_BACKOFF_CAP_S,
        ssl_context: ssl.SSLContext | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ):
        self._queue_url, q_acct = _validate_storage_url(queue_url, kind="queue")
        self._blob_url, b_acct = _validate_storage_url(blob_url, kind="blob")
        if artifacts_blob_url:
            self._artifacts_blob_url, a_acct = _validate_storage_url(artifacts_blob_url, kind="blob")
            if not b_acct.startswith("loopback:") and a_acct != b_acct:
                raise TransportError(
                    "untrusted_storage_host",
                    "artifacts_blob_url must belong to the same Azure Storage account as blob_url",
                )
        else:
            self._artifacts_blob_url = derive_artifacts_blob_url(self._blob_url)
        if not q_acct.startswith("loopback:") and not b_acct.startswith("loopback:") and q_acct != b_acct:
            raise TransportError(
                "untrusted_storage_host",
                "queue_url and blob_url must belong to the same Azure Storage account",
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
        self._page_size = max(1, min(int(page_size), 500))
        self._max_list_pages = max(1, int(max_list_pages))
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
        limit = self._max_response_bytes if max_response_bytes is None else min(int(max_response_bytes), MAX_BUNDLE_ARTIFACT_BYTES)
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

    def _with_sas_or_bearer(
        self,
        base_url: str,
        path: str,
        sas_provider: Callable[[], str] | None,
        *,
        extra_query: dict[str, str] | None = None,
    ) -> tuple[str, dict[str, str], bool]:
        sas = _clean_sas(sas_provider)
        clean_path = ("/" + path.lstrip("/")) if path else ""
        query_parts = []
        if extra_query:
            query_parts.append(urllib.parse.urlencode(extra_query))
        if sas:
            query_parts.append(sas)
            qs = "&".join(query_parts)
            return f"{base_url}{clean_path}" + (f"?{qs}" if qs else ""), {}, False
        token = self._get_azure_token()
        qs = "&".join(query_parts)
        return (
            f"{base_url}{clean_path}" + (f"?{qs}" if qs else ""),
            {
                "Authorization": f"Bearer {token}",
                "x-ms-version": AZURE_STORAGE_API_VERSION,
            },
            True,
        )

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
                put_url, put_hdrs, put_bearer = self._with_sas_or_bearer(self._blob_url, "/" + blob_path, self._blob_sas_provider)
                put_hdrs.update({
                    "x-ms-blob-type": "BlockBlob",
                    "Content-Type": "application/json",
                })
                put_status, _ = self._http_once("PUT", put_url, body=blob_bytes, headers=put_hdrs)
                if put_status in (401, 403) and put_bearer:
                    raise TransportError("azure_login_expired", "Azure sign-in expired or unauthorized for spec blob; run az login", status_code=put_status)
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
            q_url, q_hdrs, q_bearer = self._with_sas_or_bearer(self._queue_url, "/messages", self._queue_sas_provider)
            q_hdrs["Content-Type"] = "application/xml"
            status, _ = self._http_once("POST", q_url, body=xml_bytes, headers=q_hdrs)
            if status in (401, 403) and q_bearer:
                raise TransportError("azure_login_expired", "Azure sign-in expired or unauthorized for queue submit; run az login", status_code=status)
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
        """Read `work/by-key/<sha256(key)>.json` from Blob; 404 maps to `pending_or_unknown` (never not accepted)."""
        key = validate_idempotency_key(idempotency_key)
        path = blob_lookup_path_for_key(key)
        url, hdrs, used_bearer = self._with_sas_or_bearer(self._blob_url, "/" + path, self._blob_sas_provider)
        hdrs["Accept"] = "application/json"
        status, raw = self._http_idempotent("GET", url, headers=hdrs)
        if status == 404:
            return validate_lookup_response({
                "schema": LOOKUP_SCHEMA,
                "lookup_status": "pending_or_unknown",
                "idempotency_key": key,
                "work_id": "",
                "state": "",
                "spec_sha256": "",
                "first_operation_id": "",
                "last_operation_id": "",
                "resolved_rev": "",
                "result_id": "",
            })
        if status in (401, 403) and used_bearer:
            raise TransportError("azure_login_expired", "Azure sign-in expired or unauthorized for lookup blob; run az login", status_code=status)
        if status != 200:
            raise TransportError("transport_http_error", f"blob lookup failed with HTTP {status}", status_code=status)
        return validate_lookup_response(parse_strict_json(raw))

    def cancel_admission(
        self,
        work_id: str,
        *,
        operation_id: str | None = None,
        idempotency_key: str = "",
    ) -> dict:
        """Enqueue `workspec.envelope.v1` `op="cancel"` with one stable `operation_id` (single attempt)."""
        del idempotency_key  # cancel key is derived strictly from work_id to avoid caller drift
        wid = validate_idempotency_key(work_id)
        op_id = validate_idempotency_key(operation_id) if operation_id else stable_cancel_operation_id(wid)
        env = make_queue_cancel_envelope(wid, op_id)
        xml_bytes, _ = _xml_queue_message(env)
        q_url, q_hdrs, q_bearer = self._with_sas_or_bearer(self._queue_url, "/messages", self._queue_sas_provider)
        q_hdrs["Content-Type"] = "application/xml"
        try:
            status, _ = self._http_once("POST", q_url, body=xml_bytes, headers=q_hdrs)
            if status in (401, 403) and q_bearer:
                raise TransportError("azure_login_expired", "Azure sign-in expired or unauthorized for queue cancel; run az login", status_code=status)
        except TransportError as err:
            if err.code in ("request_too_large", "token_unavailable", "azure_login_expired"):
                raise
            return {
                "outcome": "unknown",
                "status_code": err.status_code,
                "work_id": wid,
                "operation_id": op_id,
                "state": "",
                "terminal_preserved": False,
                "cancelled_ids": [],
                "error_code": "cancel_outcome_unknown",
                "reason": err.code,
            }
        return {
            "outcome": "unknown",
            "status_code": status,
            "work_id": wid,
            "operation_id": op_id,
            "state": "",
            "terminal_preserved": False,
            "cancelled_ids": [],
            "error_code": "cancel_outcome_unknown",
            "reason": "cancel_enqueued_pending_lookup" if status in (200, 201) else f"queue_cancel_status_{status}",
        }

    def read_ack_cursor(self, supervisor_id: str) -> dict:
        """Read `work/cursors/<sha256(sup_id)>.json` and verify `supervisor_id` matches fail-closed."""
        sup = validate_supervisor_id(supervisor_id)
        path = blob_ack_cursor_path(sup)
        url, hdrs, used_bearer = self._with_sas_or_bearer(self._blob_url, "/" + path, self._blob_sas_provider)
        hdrs["Accept"] = "application/json"
        status, raw = self._http_idempotent("GET", url, headers=hdrs)
        if status == 404:
            return {
                "schema": ACK_CURSOR_SCHEMA,
                "supervisor_id": sup,
                "active_generation": 0,
                "last_acked_seq": 0,
                "updated_at": "",
                "updated_epoch_s": 0,
            }
        if status in (401, 403) and used_bearer:
            self._invalidate_azure_token()
            raise TransportError("azure_login_expired", "Azure sign-in expired or unauthorized for ack cursor; run az login", status_code=status)
        if status != 200:
            raise TransportError("transport_http_error", f"ack cursor fetch failed with HTTP {status}", status_code=status)
        cursor = validate_ack_cursor(parse_strict_json(raw))
        if cursor["supervisor_id"] != sup:
            raise CodecError("unauthorized_origin", "ack cursor supervisor_id does not match requested supervisor")
        return cursor

    def list_receipt_seqs_after(self, supervisor_id: str, *, after_seq: int = 0) -> list[int]:
        """List exact receipt sequence numbers strictly > `after_seq`; fails closed on truncated listing."""
        sup = validate_supervisor_id(supervisor_id)
        base_prefix = blob_receipt_prefix(sup)
        exact_re = re.compile(r"^" + re.escape(base_prefix) + r"([0-9]{20})\.json$")
        seqs: set[int] = set()
        pages_used = 0

        for digit_prefix in _bucket_prefixes_after(after_seq):
            prefix = base_prefix + digit_prefix
            marker = ""
            while True:
                if pages_used >= self._max_list_pages:
                    raise TransportError("blob_list_truncated", "receipt blob listing exceeded maximum page bound")
                q = {"restype": "container", "comp": "list", "prefix": prefix, "maxresults": str(self._page_size)}
                if marker:
                    q["marker"] = marker
                url, hdrs, used_bearer = self._with_sas_or_bearer(self._blob_url, "", self._blob_sas_provider, extra_query=q)
                status, raw = self._http_idempotent("GET", url, headers=hdrs)
                pages_used += 1
                if status in (401, 403) and used_bearer:
                    self._invalidate_azure_token()
                    raise TransportError("azure_login_expired", "Azure sign-in expired or unauthorized for blob list; run az login", status_code=status)
                if status != 200:
                    raise TransportError("transport_http_error", f"blob list failed with HTTP {status}", status_code=status)
                names, next_marker = _parse_blob_list_xml(raw)
                for name in names:
                    m = exact_re.fullmatch(name)
                    if not m:
                        continue
                    seq = int(m.group(1))
                    if seq > after_seq:
                        seqs.add(seq)
                if not next_marker:
                    break
                marker = next_marker
        return sorted(seqs)

    def _fetch_receipt_blob_raw(self, supervisor_id: str, seq: int) -> bytes:
        path = blob_receipt_path(supervisor_id, seq)
        url, hdrs, used_bearer = self._with_sas_or_bearer(self._blob_url, "/" + path, self._blob_sas_provider)
        hdrs["Accept"] = "application/json"
        status, raw = self._http_idempotent("GET", url, headers=hdrs)
        if status in (401, 403) and used_bearer:
            self._invalidate_azure_token()
            raise TransportError("azure_login_expired", "Azure sign-in expired or unauthorized for receipt blob; run az login", status_code=status)
        if status != 200:
            raise TransportError("not_found" if status == 404 else "transport_http_error", f"receipt blob fetch failed with HTTP {status}", status_code=status)
        return raw

    def _invalidate_azure_token(self) -> None:
        inv = getattr(self._azure_token_provider, "invalidate", None)
        if callable(inv):
            inv()

    def fetch_pending_receipts_with_quarantine(
        self,
        *,
        supervisor_id: str | None = None,
        after_seq: int | None = None,
        skip_seqs: set[int] | frozenset[int] | None = None,
        max_fetch: int | None = None,
    ) -> tuple[list[dict], list[dict]]:
        """Read cursor (unless `after_seq` is already known), list receipts AFTER `last_acked_seq`,
        skip any `seq` already persisted locally in `skip_seqs`, fetch up to `max_fetch` new receipts
        in ascending `seq` order, propagate `TransportError`, quarantine only `CodecError`."""
        sup = validate_supervisor_id(supervisor_id)
        if after_seq is None:
            cursor = self.read_ack_cursor(sup)
            eff_after_seq = int(cursor["last_acked_seq"])
        else:
            eff_after_seq = int(after_seq)
        seqs = self.list_receipt_seqs_after(sup, after_seq=eff_after_seq)
        skip = skip_seqs or ()
        to_fetch = [s for s in seqs if s not in skip]
        if max_fetch is not None and max_fetch >= 0:
            to_fetch = to_fetch[:int(max_fetch)]
        valid: list[dict] = []
        quarantined: list[dict] = []
        for idx, seq in enumerate(to_fetch):
            # Sign-in or network errors propagate to stop the pass with one clear message.
            # On a CodecError (e.g. cut-off download or brief storage glitch), immediately
            # re-fetch once before treating the receipt as unreadable/quarantined.
            last_err: CodecError | None = None
            raw = b""
            for attempt in range(2):
                raw = self._fetch_receipt_blob_raw(sup, seq)
                try:
                    parsed = parse_strict_json(raw)
                    rcpt = validate_result_receipt(parsed)
                    if int(rcpt["seq"]) != seq:
                        raise CodecError("invalid_ack_sequence", "receipt seq does not match blob path seq")
                    valid.append(rcpt)
                    last_err = None
                    break
                except CodecError as err:
                    last_err = err
                    if attempt == 0:
                        continue
            if last_err is not None:
                wid, rid = "", ""
                try:
                    j = json.loads(raw.decode("utf-8", errors="replace"))
                    if isinstance(j, dict):
                        wid = str(j.get("work_id") or "")[:64]
                        rid = str(j.get("result_id") or "")[:64]
                except Exception:
                    pass
                quarantined.append({
                    "index": idx,
                    "error_code": last_err.code,
                    "seq": seq,
                    "result_id": rid,
                    "work_id": wid,
                    "raw_bytes": raw,
                })
        valid.sort(key=lambda r: int(r["seq"]))
        return valid, quarantined

    def fetch_pending_receipts(self, *, supervisor_id: str | None = None) -> list[dict]:
        """Fetch unacked `ResultReceipt v1` records via Blob; raises on any quarantined damaged record."""
        valid, quarantined = self.fetch_pending_receipts_with_quarantine(supervisor_id=supervisor_id)
        if quarantined:
            raise CodecError(quarantined[0]["error_code"], "invalid receipt in pending blob receipts")
        return valid

    def ack_receipt(
        self,
        *,
        supervisor_id: str,
        supervisor_generation: int,
        result_id: str,
        work_id: str,
        seq: int,
        disposition: str,
    ) -> dict:
        """Enqueue flat 8-key `op="ack"` on Azure Queue; returns `queued=True, acked=False` (sent, not confirmed)."""
        ack_env = make_ack_envelope(
            supervisor_id=supervisor_id,
            supervisor_generation=supervisor_generation,
            result_id=result_id,
            work_id=work_id,
            seq=seq,
            disposition=disposition,
        )
        q_env = make_queue_ack_envelope(ack_env)
        xml_bytes, _ = _xml_queue_message(q_env)
        q_url, q_hdrs, q_bearer = self._with_sas_or_bearer(self._queue_url, "/messages", self._queue_sas_provider)
        q_hdrs["Content-Type"] = "application/xml"
        status, _ = self._http_once("POST", q_url, body=xml_bytes, headers=q_hdrs)
        if status in (401, 403) and q_bearer:
            raise TransportError("azure_login_expired", "Azure sign-in expired or unauthorized for queue ack; run az login", status_code=status)
        if status in (200, 201):
            return {
                "acked": False,
                "queued": True,
                "idempotent": False,
                "decision": "queued",
                "new_cursor": 0,
                "error_code": "",
                "status_code": status,
            }
        raise TransportError("transport_http_error", f"queue ack failed with HTTP {status}", status_code=status)

    def fetch_work_artifact(
        self,
        *,
        work_id: str,
        artifact_path: str,
        expected_sha256: str,
        expected_bytes: int,
        max_bytes: int = MAX_ARTIFACT_BYTES,
        blob_ref: str = "",
    ) -> bytes:
        """Fetch `{work_id}/{sha256}-{safe_rel}` (or validated relative `blob_ref`) from `floor-artifacts` via owner's Azure AD sign-in and verify sha256+bytes."""
        if blob_ref:
            ref_s = str(blob_ref).strip()
            segs = [s for s in ref_s.split("/") if s]
            if (
                not ref_s
                or ref_s.startswith("/")
                or "://" in ref_s
                or "?" in ref_s
                or "#" in ref_s
                or len(segs) < 2
                or any(s in (".", "..") or not re.fullmatch(r"[A-Za-z0-9._:-]{1,256}", s) for s in segs)
            ):
                raise CodecError("unknown_field", "invalid artifact blob_ref")
            if segs[0] != str(work_id):
                raise CodecError("unauthorized_origin", "artifact blob_ref must be scoped to work_id")
            rel_path = "/".join(segs)
        else:
            rel_path = work_artifact_blob_path(work_id, artifact_path, expected_sha256)
        limit = min(int(max_bytes), MAX_BUNDLE_ARTIFACT_BYTES)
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
            self._invalidate_azure_token()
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

    def read_objective_check_confirmation(self, coding_work_id: str) -> dict | None:
        """Read Floor's stored `work/objective-checks/<coding_work_id>.json` confirmation blob, or None on 404."""
        if not isinstance(coding_work_id, str) or not coding_work_id.startswith("wrk_"):
            raise CodecError("invalid_work_id", "coding_work_id must start with wrk_")
        path = f"work/objective-checks/{coding_work_id}.json"
        url, hdrs, _ = self._with_sas_or_bearer(self._blob_url, path, self._blob_sas_provider)
        status, raw = self._http_idempotent("GET", url, headers=hdrs, max_response_bytes=65536)
        if status == 404:
            return None
        if status != 200:
            raise TransportError(
                "transport_http_error",
                f"objective check confirmation read failed with HTTP {status}",
                status_code=status,
            )
        parsed = parse_strict_json(raw)
        if not isinstance(parsed, dict):
            return None
        return parsed

    def submit_objective_check(
        self,
        check_spec: dict,
        *,
        confirm_timeout_s: float = 30.0,
        poll_interval_s: float = 1.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> dict:
        """Enqueue `workspec.objective_check.v1` and WAIT for Floor's stored
        `work/objective-checks/<coding_work_id>.json` (`workspec.objective_check.confirm.v1`)
        matching BOTH `coding_work_id` and `spec_sha256` before returning `admit`/`idempotent_replay`.

        If Floor refuses, returns a different digest, or stays silent past `confirm_timeout_s`,
        returns `decision="reject"` so the coding job is NEVER sent (safe to repeat the same launch).
        """
        from .codec import validate_objective_check_spec

        validated = validate_objective_check_spec(check_spec)
        wid = validated["coding_work_id"]
        want_sha = validated["spec_sha256"]
        xml_body, _ = _xml_queue_message(validated)
        url, hdrs, _ = self._with_sas_or_bearer(
            self._queue_url,
            "/messages",
            self._queue_sas_provider,
        )
        hdrs["Content-Type"] = "application/xml; charset=utf-8"
        status, _ = self._http_once("POST", url, headers=hdrs, body=xml_body)
        if status not in (200, 201, 202, 204):
            raise TransportError(
                "transport_http_error",
                f"objective check queue enqueue failed with HTTP {status}",
                status_code=status,
            )

        deadline = float(clock()) + max(0.0, float(confirm_timeout_s))
        confirm_path = f"work/objective-checks/{wid}.json"
        while True:
            doc = self.read_objective_check_confirmation(wid)
            if isinstance(doc, dict) and doc.get("schema") == "workspec.objective_check.confirm.v1":
                doc_wid = str(doc.get("coding_work_id") or "")
                doc_sha = str(doc.get("spec_sha256") or "")
                doc_dec = str(doc.get("decision") or "")
                if doc_wid == wid:
                    if doc_dec == "reject":
                        if doc_sha == want_sha:
                            return {
                                "decision": "reject",
                                "error_code": str(doc.get("error_code") or "objective_check_rejected"),
                                "coding_work_id": wid,
                                "spec_sha256": want_sha,
                                "confirmed": False,
                                "confirm_blob": confirm_path,
                            }
                        # Stale refusal for a different (older) spec_sha256: keep polling for the new spec.
                    elif doc_dec in ("admit", "idempotent_replay"):
                        if doc_sha == want_sha:
                            return {
                                "decision": doc_dec,
                                "coding_work_id": wid,
                                "spec_sha256": want_sha,
                                "state": str(doc.get("state") or "registered"),
                                "confirmed": True,
                                "confirm_blob": confirm_path,
                                "status_code": status,
                            }
                        return {
                            "decision": "reject",
                            "error_code": "objective_check_digest_mismatch",
                            "coding_work_id": wid,
                            "spec_sha256": want_sha,
                            "stored_spec_sha256": doc_sha,
                            "confirmed": False,
                            "confirm_blob": confirm_path,
                        }
            now_m = float(clock())
            if now_m >= deadline:
                return {
                    "decision": "reject",
                    "error_code": "objective_check_confirm_timeout",
                    "coding_work_id": wid,
                    "spec_sha256": want_sha,
                    "confirmed": False,
                    "confirm_blob": confirm_path,
                }
            self._sleep_fn(min(max(0.01, float(poll_interval_s)), max(0.0, deadline - now_m)))
