"""Pure Azure Queue + Blob transport and laptop receipt loop for generic execution (`workspec.v1`).

The laptop talks ONLY to Azure Queue + Blob storage using the owner's own sign-in
(zero cloud switchboard relay, zero shared-secret trust boundary, zero new credentials):
  - Submit: `workspec.envelope.v1` `op="admit"` (inline <= 60 KiB base64, else `spec_blob` + `spec_blob_sha256`),
    single attempt; never blind-retries.
  - Cancel: `workspec.envelope.v1` `op="cancel"` with one stable deterministic `operation_id`,
    single attempt; returns `outcome="unknown"` until Blob lookup confirms `cancelled`.
  - Lookup: `GET <blob_url>/work/by-key/<sha256(key)>.json`; 404 -> `lookup_status="pending_or_unknown"`.
  - Receipts: paginated Azure Blob XML listing of `work/receipts/<sha256(sup_id)>/<seq:020d>.json`,
    strict owner/supervisor binding, damaged record quarantine (visible & unacked without hiding later records),
    Queue `op="ack"` (idempotent resend on lost ack), `work/acks/<sha256(sup_id)>.json` cursor confirmation,
    and local `SupervisorReceiptStore` archival/pruning after each ack.
  - Artifacts: `GET <artifacts_blob_url>/{work_id}/{sha256}-{safe_rel}` via owner's Azure AD sign-in
    (`https://storage.azure.com/`), pinned to `*.blob.core.windows.net` (matching storage account host),
    never storing/logging tokens, never running `az login`, with `PendingArtifactQueue` retry after sign-in refresh.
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
import stat
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Callable

from fleetkit.exec_client.codec import (
    ACK_CURSOR_SCHEMA,
    LOOKUP_SCHEMA,
    CodecError,
    blob_ack_cursor_path,
    blob_lookup_path_for_key,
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
from fleetkit.exec_client.kernel import decide_delivery_ack
from fleetkit.exec_client.lifecycle import fetch_and_save_receipt_artifact, format_exec_result_wake
from fleetkit.exec_client.supervisor import SupervisorReceiptStore

QUEUE_INLINE_BASE64_LIMIT = 60 * 1024
AZURE_STORAGE_API_VERSION = "2020-10-02"
AZURE_STORAGE_RESOURCE = "https://storage.azure.com/"
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_AZURE_QUEUE_HOST_RE = re.compile(r"^[a-z0-9]{3,24}\.queue\.core\.windows\.net$")
_AZURE_BLOB_HOST_RE = re.compile(r"^[a-z0-9]{3,24}\.blob\.core\.windows\.net$")
_RECEIPT_SEQ_RE = re.compile(r"/([0-9]{1,20})\.json$")
_RETRYABLE_HTTP_STATUS = frozenset({429, 502, 503, 504})
MAX_LIST_PAGES = 100
MAX_PENDING_ARTIFACTS = 500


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
    pattern = _AZURE_QUEUE_HOST_RE if kind == "queue" else _AZURE_BLOB_HOST_RE
    if not pattern.fullmatch(host):
        raise TransportError(
            "untrusted_storage_host",
            f"non-loopback {kind}_url host must be a pinned Azure Storage {kind} endpoint",
        )
    account = host.split(".", 1)[0]
    return clean, account


def derive_artifacts_blob_url(blob_url: str, container_name: str = "floor-artifacts") -> str:
    """Derive `https://<account>.blob.core.windows.net/<container_name>` from a validated `blob_url`."""
    clean, _ = _validate_storage_url(blob_url, kind="blob")
    parts = urllib.parse.urlsplit(clean)
    cname = str(container_name or "").strip().strip("/")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,62}", cname):
        raise TransportError("invalid_base_url", "invalid artifacts container name")
    return f"{parts.scheme}://{parts.netloc}/{cname}"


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


def stable_cancel_operation_id(work_id: str, idempotency_key: str = "") -> str:
    """Deterministic stable cancel operation_id for `(work_id, idempotency_key)`."""
    wid = validate_idempotency_key(work_id)
    digest = hashlib.sha256(f"cancel\0{wid}\0{idempotency_key}".encode("utf-8")).hexdigest()[:24]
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


class ExecQueueBlobTransport:
    """Pinned Azure Queue + Blob transport compatible with `ExecHttpClient` and `fleetkit.exec_client.lifecycle`."""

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

    def _with_sas_or_bearer(
        self,
        base_url: str,
        path: str,
        sas_provider: Callable[[], str] | None,
        *,
        extra_query: dict[str, str] | None = None,
    ) -> tuple[str, dict[str, str], bool]:
        """Build URL and headers using SAS (if provided) else owner's Azure AD bearer token. Returns `(url, headers, used_bearer)`."""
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
                put_url, put_hdrs, _ = self._with_sas_or_bearer(self._blob_url, "/" + blob_path, self._blob_sas_provider)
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
            q_url, q_hdrs, _ = self._with_sas_or_bearer(self._queue_url, "/messages", self._queue_sas_provider)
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
            raise TransportError(
                "azure_login_expired",
                "Azure sign-in expired or unauthorized for lookup blob; run az login",
                status_code=status,
            )
        if status != 200:
            raise TransportError("transport_http_error", f"blob lookup failed with HTTP {status}", status_code=status)
        parsed = parse_strict_json(raw)
        return validate_lookup_response(parsed)

    def cancel_admission(
        self,
        work_id: str,
        *,
        operation_id: str | None = None,
        idempotency_key: str = "",
    ) -> dict:
        """Enqueue `workspec.envelope.v1` `op="cancel"` with one stable `operation_id` (single attempt)."""
        wid = validate_idempotency_key(work_id)
        op_id = validate_idempotency_key(operation_id) if operation_id else stable_cancel_operation_id(wid, idempotency_key)
        env = make_queue_cancel_envelope(wid, op_id)
        xml_bytes, _ = _xml_queue_message(env)
        q_url, q_hdrs, _ = self._with_sas_or_bearer(self._queue_url, "/messages", self._queue_sas_provider)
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

    def list_receipt_blobs(self, supervisor_id: str, *, page_size: int = 50) -> list[tuple[int, str]]:
        """List published receipt blobs under `work/receipts/<sha256(sup_id)>/` in paginated ascending `seq` order."""
        prefix = blob_receipt_prefix(supervisor_id)
        limit = max(1, min(int(page_size), 500))
        marker = ""
        found: list[tuple[int, str]] = []
        for _ in range(MAX_LIST_PAGES):
            q = {"restype": "container", "comp": "list", "prefix": prefix, "maxresults": str(limit)}
            if marker:
                q["marker"] = marker
            url, hdrs, used_bearer = self._with_sas_or_bearer(self._blob_url, "", self._blob_sas_provider, extra_query=q)
            status, raw = self._http_idempotent("GET", url, headers=hdrs)
            if status in (401, 403) and used_bearer:
                raise TransportError("azure_login_expired", "Azure sign-in expired or unauthorized for blob list; run az login", status_code=status)
            if status != 200:
                raise TransportError("transport_http_error", f"blob list failed with HTTP {status}", status_code=status)
            names, next_marker = _parse_blob_list_xml(raw)
            for name in names:
                m = _RECEIPT_SEQ_RE.search(name)
                if m:
                    found.append((int(m.group(1)), name))
            if not next_marker:
                break
            marker = next_marker
        found.sort(key=lambda item: item[0])
        return found

    def fetch_receipt_blob_raw(self, blob_path: str) -> bytes:
        """Fetch raw bytes of a published receipt blob."""
        url, hdrs, used_bearer = self._with_sas_or_bearer(self._blob_url, "/" + blob_path.lstrip("/"), self._blob_sas_provider)
        hdrs["Accept"] = "application/json"
        status, raw = self._http_idempotent("GET", url, headers=hdrs)
        if status in (401, 403) and used_bearer:
            raise TransportError("azure_login_expired", "Azure sign-in expired or unauthorized for receipt blob; run az login", status_code=status)
        if status != 200:
            raise TransportError("not_found" if status == 404 else "transport_http_error", f"receipt blob fetch failed with HTTP {status}", status_code=status)
        return raw

    def read_ack_cursor(self, supervisor_id: str) -> dict:
        """Read `work/acks/<sha256(sup_id)>.json`; 404 returns a zero cursor (`last_acked_seq=0, active_generation=0`)."""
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
            raise TransportError("azure_login_expired", "Azure sign-in expired or unauthorized for ack cursor; run az login", status_code=status)
        if status != 200:
            raise TransportError("transport_http_error", f"ack cursor fetch failed with HTTP {status}", status_code=status)
        return validate_ack_cursor(parse_strict_json(raw))

    def enqueue_ack(self, ack_envelope: dict) -> dict:
        """Enqueue `workspec.envelope.v1` `op="ack"` on the Azure Queue (idempotent; safe to resend with identical content)."""
        q_env = make_queue_ack_envelope(ack_envelope)
        xml_bytes, _ = _xml_queue_message(q_env)
        q_url, q_hdrs, _ = self._with_sas_or_bearer(self._queue_url, "/messages", self._queue_sas_provider)
        q_hdrs["Content-Type"] = "application/xml"
        try:
            status, _ = self._http_once("POST", q_url, body=xml_bytes, headers=q_hdrs)
        except TransportError as err:
            return {"queued": False, "status_code": err.status_code, "error_code": err.code}
        return {"queued": status in (200, 201), "status_code": status, "error_code": "" if status in (200, 201) else f"queue_ack_status_{status}"}

    def fetch_work_artifact(
        self,
        *,
        work_id: str,
        artifact_path: str,
        expected_sha256: str,
        expected_bytes: int,
        max_bytes: int = MAX_ARTIFACT_BYTES,
    ) -> bytes:
        """Fetch `{work_id}/{sha256}-{safe_rel}` from `floor-artifacts` via owner's Azure AD sign-in and verify sha256+bytes."""
        rel_path = work_artifact_blob_path(work_id, artifact_path, expected_sha256)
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


class PendingArtifactQueue:
    """Durable private `0o600` retry queue for failed artifact fetches (e.g. after expired `az login`)."""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def _load(self) -> list[dict]:
        if not self.path.is_file():
            return []
        try:
            st = os.lstat(str(self.path))
            if not stat.S_ISREG(st.st_mode) or st.st_size > 1024 * 1024:
                return []
            doc = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(doc, dict) and isinstance(doc.get("pending"), list):
                return [x for x in doc["pending"] if isinstance(x, dict)]
        except (OSError, ValueError):
            pass
        return []

    def _save(self, items: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(str(self.path.parent), 0o700)
        bounded = items[-MAX_PENDING_ARTIFACTS:]
        fd, tmp = tempfile.mkstemp(prefix=".pending-arts-", dir=str(self.path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"pending": bounded}, fh, indent=2, sort_keys=True)
                fh.write("\n")
                fh.flush()
                os.fsync(fh.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, str(self.path))
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def list_entries(self) -> list[dict]:
        return self._load()

    def add(self, rcpt: dict, artifact: dict, error_code: str) -> None:
        items = self._load()
        key = (str(rcpt.get("result_id") or ""), str(artifact.get("path") or ""))
        items = [x for x in items if (str(x.get("result_id") or ""), str((x.get("artifact") or {}).get("path") or "")) != key]
        items.append({
            "work_id": str(rcpt.get("work_id") or ""),
            "result_id": str(rcpt.get("result_id") or ""),
            "artifact": dict(artifact),
            "error": str(error_code or ""),
        })
        self._save(items)

    def remove(self, result_id: str, artifact_path: str) -> None:
        items = self._load()
        kept = [x for x in items if not (str(x.get("result_id") or "") == result_id and str((x.get("artifact") or {}).get("path") or "") == artifact_path)]
        if len(kept) != len(items):
            self._save(kept)


class ExecBlobReceiptLoop:
    """Laptop-only Blob receipt loop: paginated list -> durable store -> wake -> artifact fetch -> queue ack -> archive."""

    def __init__(
        self,
        *,
        transport: ExecQueueBlobTransport,
        store: SupervisorReceiptStore,
        owner: str,
        supervisor_id: str,
        artifacts_dir: str | Path,
        pending_artifacts: PendingArtifactQueue | None = None,
        on_deliver: Callable[[dict, str, str], None] | None = None,
        page_size: int = 50,
    ):
        self.transport = transport
        self.store = store
        self.owner = str(owner).strip()
        self.supervisor_id = validate_supervisor_id(supervisor_id)
        if not self.owner:
            raise CodecError("unauthorized_origin", "configured owner must be non-empty")
        self.artifacts_dir = Path(artifacts_dir)
        self.pending_artifacts = pending_artifacts or PendingArtifactQueue(self.artifacts_dir.parent / "exec-pending-artifacts.json")
        self.on_deliver = on_deliver
        self.page_size = max(1, int(page_size))

    def retry_pending_artifacts(self) -> list[dict]:
        """Retry previously failed artifact fetches (e.g. after owner refreshes `az login`)."""
        succeeded: list[dict] = []
        for entry in self.pending_artifacts.list_entries():
            rcpt_stub = {"work_id": entry.get("work_id", ""), "result_id": entry.get("result_id", "")}
            art = entry.get("artifact")
            if not isinstance(art, dict):
                continue
            saved = fetch_and_save_receipt_artifact(
                transport=self.transport,
                rcpt=rcpt_stub,
                dest_dir=self.artifacts_dir,
                artifact=art,
            )
            if saved.get("fetched"):
                self.pending_artifacts.remove(str(entry.get("result_id") or ""), str(art.get("path") or ""))
                succeeded.append(saved)
        return succeeded

    def _archive_confirmed_acks(self, remote_last_acked: int, active_gen: int) -> int:
        archived = 0
        if remote_last_acked <= 0:
            return 0
        for entry in list(self.store.pending_entries(self.owner, self.supervisor_id)):
            rcpt = entry.get("receipt") or {}
            seq = int(rcpt.get("seq") or 0)
            if 0 < seq <= remote_last_acked:
                disp = str(entry.get("disposition") or "accepted")
                gen = max(active_gen, int(rcpt.get("supervisor_generation") or 1))
                self.store.commit_remote_ack(
                    owner=self.owner,
                    supervisor_id=self.supervisor_id,
                    seq=seq,
                    ack_gen=gen,
                    disposition=disp,
                    new_last_acked_seq=remote_last_acked,
                )
                archived += 1
        return archived

    def poll_once(self) -> dict:
        """Run one durable poll pass: sync remote ack cursor, archive, retry pending artifacts, read/deliver/ack new receipts."""
        cursor = self.transport.read_ack_cursor(self.supervisor_id)
        remote_last_acked = int(cursor.get("last_acked_seq") or 0)
        active_gen = int(cursor.get("active_generation") or 0)

        archived = self._archive_confirmed_acks(remote_last_acked, active_gen)
        retried_artifacts = self.retry_pending_artifacts()

        blob_entries = self.transport.list_receipt_blobs(self.supervisor_id, page_size=self.page_size)
        quarantined: list[dict] = []
        delivered_seqs: list[int] = []
        acked_seqs: list[int] = []
        errors: list[str] = []

        ack_cursor = max(remote_last_acked, self.store.last_acked_seq(self.owner, self.supervisor_id))
        gap_hit = False

        for seq, blob_path in blob_entries:
            if seq <= remote_last_acked:
                continue
            if seq > ack_cursor + 1:
                gap_hit = True
            # Fetch and strictly validate each receipt blob; a damaged record is quarantined & visible
            # without hiding subsequent valid records or acking past the gap.
            try:
                raw = self.transport.fetch_receipt_blob_raw(blob_path)
                parsed = parse_strict_json(raw)
                rcpt = validate_result_receipt(parsed)
                if rcpt["owner"] != self.owner or rcpt["supervisor_id"] != self.supervisor_id or int(rcpt["seq"]) != seq:
                    raise CodecError("unauthorized_origin", "receipt owner, supervisor_id, or seq mismatch")
            except (CodecError, TransportError) as err:
                q_item = {
                    "seq": seq,
                    "blob_path": blob_path,
                    "error_code": getattr(err, "code", "corrupt_receipt"),
                    "result_id": "",
                    "work_id": "",
                }
                quarantined.append(q_item)
                self.store.record_quarantined([q_item])
                errors.append(f"damaged_receipt_seq_{seq}:{q_item['error_code']}")
                gap_hit = True
                continue

            existing = self.store.get_entry(self.owner, self.supervisor_id, seq)
            if existing is None:
                self.store.persist_fetched_with_quarantine(
                    [rcpt],
                    expected_owner=self.owner,
                    expected_supervisor_id=self.supervisor_id,
                )
                existing = self.store.get_entry(self.owner, self.supervisor_id, seq)

            if existing is not None and not existing.get("delivered"):
                art_path, art_note = "", ""
                arts = rcpt.get("artifacts") or []
                if arts:
                    saved = fetch_and_save_receipt_artifact(
                        transport=self.transport,
                        rcpt=rcpt,
                        dest_dir=self.artifacts_dir,
                        artifact=arts[0],
                    )
                    if saved.get("fetched"):
                        art_path = str(saved.get("path") or "")
                    else:
                        err_code = str(saved.get("error") or "fetch_failed")
                        self.pending_artifacts.add(rcpt, arts[0], err_code)
                        art_note = "Azure sign-in expired; run az login" if err_code == "azure_login_expired" else err_code
                wake = format_exec_result_wake(
                    rcpt,
                    artifact_path=art_path,
                    artifact_pending=bool(arts and not art_path),
                    artifact_note=art_note,
                )
                if callable(self.on_deliver):
                    self.on_deliver(rcpt, wake, art_path)
                self.store.record_local_delivery(self.owner, self.supervisor_id, seq, "accepted")
                delivered_seqs.append(seq)

            if not gap_hit and seq == ack_cursor + 1:
                gen = max(active_gen, int(rcpt["supervisor_generation"]))
                dec = decide_delivery_ack({
                    "receipt_supervisor": self.supervisor_id,
                    "receipt_supervisor_gen": int(rcpt["supervisor_generation"]),
                    "active_supervisor_gen": gen,
                    "receipt_seq": seq,
                    "receipt_result_id": rcpt["result_id"],
                    "receipt_work_id": rcpt["work_id"],
                    "last_acked_seq": ack_cursor,
                    "committed_result_id": "",
                    "committed_work_id": "",
                    "committed_disposition": "",
                    "event": "supervisor_ack",
                    "ack_supervisor": self.supervisor_id,
                    "ack_gen": gen,
                    "ack_seq": seq,
                    "ack_result_id": rcpt["result_id"],
                    "ack_work_id": rcpt["work_id"],
                    "disposition": "accepted",
                })
                if dec.get("acked"):
                    ack_env = make_ack_envelope(
                        supervisor_id=self.supervisor_id,
                        supervisor_generation=gen,
                        result_id=rcpt["result_id"],
                        work_id=rcpt["work_id"],
                        seq=seq,
                        disposition="accepted",
                    )
                    q_res = self.transport.enqueue_ack(ack_env)
                    if q_res.get("queued"):
                        acked_seqs.append(seq)
                        ack_cursor = seq
                    else:
                        errors.append(f"queue_ack_failed_seq_{seq}:{q_res.get('error_code', '')}")
                        gap_hit = True
                else:
                    errors.append(f"kernel_ack_refused_seq_{seq}:{dec.get('error_code', '')}")
                    gap_hit = True

        return {
            "archived": archived,
            "delivered": delivered_seqs,
            "acked": acked_seqs,
            "quarantined": quarantined,
            "retried_artifacts": retried_artifacts,
            "errors": errors,
        }
