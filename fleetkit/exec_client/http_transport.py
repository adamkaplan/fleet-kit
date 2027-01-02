"""Thin, fail-closed HTTP transport for the FleetKit generic execution client (`workspec.v1`).

Implements the four authenticated HTTP operations against the execution platform:
  - `POST /v1/work/admissions`               (submit WorkSpec v1 envelope; never blind-replayed)
  - `GET  /v1/work/admissions/by-key/<key>`  (authenticated scoped point-read lookup)
  - `GET  /v1/work/receipts/pending`         (fetch unacked durable ResultReceipts)
  - `POST /v1/work/receipts/ack`             (explicit generation-fenced contiguous ack)

Safety invariants:
  - Base URL comes strictly from trusted configuration (never from untrusted payloads).
  - HTTPS required for all non-loopback hosts (`http://` allowed only for loopback).
  - HTTP redirects are strictly refused (never followed).
  - Bounded request/response sizes, timeouts, and retries with exponential backoff
    (idempotent operations only; `POST /v1/work/admissions` NEVER blind-retries on lost reply).
  - Bearer token comes from an injected callable provider and is never stored or logged.
  - All submission/lost-reply/recovery state transitions execute in the compiled Lean
    `fleet-generic-exec-kernel` via `SubmissionStore`.
"""
from __future__ import annotations

import hashlib
import http.client
import ipaddress
import json
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable

from fleetkit.exec_client.codec import (
    CodecError,
    make_ack_envelope,
    make_http_envelope,
    make_supervisor_register_envelope,
    parse_strict_json,
    validate_cancel_response,
    validate_idempotency_key,
    validate_lookup_response,
    validate_result_receipt,
    validate_supervisor_id,
    validate_workspec,
)
from fleetkit.exec_client.client import SubmissionStore

DEFAULT_TIMEOUT_S = 10.0
MAX_TIMEOUT_S = 60.0
DEFAULT_MAX_REQUEST_BYTES = 256 * 1024
MAX_REQUEST_BYTES_LIMIT = 1024 * 1024
DEFAULT_MAX_RESPONSE_BYTES = 1024 * 1024
MAX_RESPONSE_BYTES_LIMIT = 4 * 1024 * 1024
MAX_ARTIFACT_BYTES = 4 * 1024 * 1024
MAX_BUNDLE_ARTIFACT_BYTES = 16 * 1024 * 1024
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
DEFAULT_MAX_RETRIES = 3
MAX_RETRIES_LIMIT = 5
DEFAULT_BACKOFF_BASE_S = 0.1
DEFAULT_BACKOFF_CAP_S = 2.0

_RETRYABLE_HTTP_STATUS = frozenset({429, 502, 503, 504})
_DEFINITE_REJECT_HTTP_STATUS = frozenset({400, 403, 409, 429})
_AUTH_SCHEMES = frozenset({"bearer", "switchboard"})
_REGISTRATION_CONFLICT_CODES = frozenset({
    "supervisor_already_registered",
    "stale_supervisor_generation",
    "registration_conflict",
})


def classify_http_status(status_code: int, *, operation: str, error_code: str = "") -> dict:
    """Single shared HTTP answer classifier used by admit, cancel, register, lookup, pending, ack, and artifact fetch.

    - 401 -> `auth_expired` (`sign_in_required`): nothing lost, nothing marked final, auto-resumes after sign-in.
    - 403 -> `forbidden` (`caller_not_allowed` or server code): clear message, never permanently disables daemon loop.
    - 429 / 5xx -> `transient`: wait and try again, never permanently disables daemon loop.
    - 409 on `register` with a real registration conflict -> `registration_conflict` (`permanent_disable=True`).
    """
    code = int(status_code or 0)
    err = (error_code or "").strip()
    if code == 401:
        return {
            "kind": "auth_expired",
            "error_code": "sign_in_required",
            "message": "sign in again (HTTP 401); nothing was lost and work will resume once sign-in is refreshed",
            "retryable": True,
            "permanent_disable": False,
        }
    if code == 403:
        return {
            "kind": "forbidden",
            "error_code": err or "caller_not_allowed",
            "message": f"caller is not allowed (HTTP 403, {err or 'caller_not_allowed'})",
            "retryable": True,
            "permanent_disable": False,
        }
    if code == 429 or code >= 500 or code == 0:
        fallback = "rate_limited" if code == 429 else ("transport_io_error" if code == 0 else "upstream_unavailable")
        return {
            "kind": "transient",
            "error_code": err or fallback,
            "message": f"{operation} temporarily unavailable (HTTP {code})",
            "retryable": True,
            "permanent_disable": False,
        }
    if operation == "register" and code == 409 and (not err or err in _REGISTRATION_CONFLICT_CODES):
        return {
            "kind": "registration_conflict",
            "error_code": err or "supervisor_already_registered",
            "message": f"supervisor registration conflict ({err or 'supervisor_already_registered'})",
            "retryable": False,
            "permanent_disable": True,
        }
    return {
        "kind": "client_rejected",
        "error_code": err or ("not_found" if code == 404 else "transport_http_error"),
        "message": f"{operation} refused with HTTP {code}",
        "retryable": False,
        "permanent_disable": False,
    }


class TransportError(Exception):
    """Typed HTTP transport error (never includes bearer tokens or raw payload secrets)."""

    def __init__(self, code: str, message: str, status_code: int = 0):
        super().__init__(message)
        self.code = code
        self.status_code = int(status_code)


def _is_loopback_host(host: str) -> bool:
    h = host.strip().lower()
    if h == "localhost":
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


def validate_base_url(base_url: object) -> str:
    """Validate a trusted execution-platform base URL (HTTPS required except loopback)."""
    if not isinstance(base_url, str) or not base_url.strip():
        raise TransportError("invalid_base_url", "base_url must be a non-empty string")
    raw = base_url.strip()
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F or ch in (" ", "\t", "\\") for ch in raw):
        raise TransportError("invalid_base_url", "base_url contains forbidden control, backslash, or whitespace characters")
    parsed = urllib.parse.urlsplit(raw)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("https", "http"):
        raise TransportError("invalid_base_url", "base_url scheme must be https (or http for loopback only)")
    if parsed.username is not None or parsed.password is not None:
        raise TransportError("invalid_base_url", "base_url must not contain embedded credentials")
    if parsed.query or parsed.fragment:
        raise TransportError("invalid_base_url", "base_url must not contain query or fragment")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise TransportError("invalid_base_url", "base_url must include a host")
    try:
        _ = parsed.port
    except ValueError:
        raise TransportError("invalid_base_url", "base_url has an invalid port") from None
    if scheme == "http" and not _is_loopback_host(host):
        raise TransportError("insecure_base_url", "plain http is forbidden for non-loopback base_url")
    path_parts = [seg for seg in (parsed.path or "").split("/") if seg]
    if ".." in path_parts:
        raise TransportError("invalid_base_url", "base_url path must not contain traversal segments")
    return raw.rstrip("/")


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Fail-closed redirect handler: never follows HTTP 3xx responses."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise TransportError("redirect_forbidden", f"HTTP redirect ({code}) is forbidden", status_code=code)


def _read_bounded(stream, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = stream.read(min(65536, max_bytes - total + 1))
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise TransportError("response_too_large", "HTTP response exceeds maximum byte limit")
        chunks.append(chunk)
    return b"".join(chunks)


def _encode_json_bounded(obj: dict, max_bytes: int) -> bytes:
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(raw) > max_bytes:
        raise TransportError("request_too_large", "HTTP request exceeds maximum byte limit")
    return raw


class ExecHttpTransport:
    """Thin stdlib HTTP transport for `workspec.v1` admission, lookup, pending receipts, and ack."""

    def __init__(
        self,
        *,
        base_url: str,
        token_provider: Callable[[], str],
        auth_scheme: str = "bearer",
        timeout_s: float = DEFAULT_TIMEOUT_S,
        max_request_bytes: int = DEFAULT_MAX_REQUEST_BYTES,
        max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
        max_retries: int = DEFAULT_MAX_RETRIES,
        backoff_base_s: float = DEFAULT_BACKOFF_BASE_S,
        backoff_cap_s: float = DEFAULT_BACKOFF_CAP_S,
        ssl_context: ssl.SSLContext | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ):
        self._base_url = validate_base_url(base_url)
        if not callable(token_provider):
            raise TransportError("invalid_token_provider", "token_provider must be callable")
        if not isinstance(auth_scheme, str) or auth_scheme not in _AUTH_SCHEMES:
            raise TransportError("invalid_config", "auth_scheme must be 'bearer' or 'switchboard'")
        if isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float)) or not (0 < float(timeout_s) <= MAX_TIMEOUT_S):
            raise TransportError("invalid_config", "timeout_s must be within (0, 60]")
        if isinstance(max_request_bytes, bool) or not isinstance(max_request_bytes, int) or not (1 <= max_request_bytes <= MAX_REQUEST_BYTES_LIMIT):
            raise TransportError("invalid_config", "max_request_bytes out of bounds")
        if isinstance(max_response_bytes, bool) or not isinstance(max_response_bytes, int) or not (1 <= max_response_bytes <= MAX_RESPONSE_BYTES_LIMIT):
            raise TransportError("invalid_config", "max_response_bytes out of bounds")
        if isinstance(max_retries, bool) or not isinstance(max_retries, int) or not (0 <= max_retries <= MAX_RETRIES_LIMIT):
            raise TransportError("invalid_config", "max_retries must be within [0, 5]")
        if isinstance(backoff_base_s, bool) or not isinstance(backoff_base_s, (int, float)) or float(backoff_base_s) < 0:
            raise TransportError("invalid_config", "backoff_base_s must be non-negative")
        if isinstance(backoff_cap_s, bool) or not isinstance(backoff_cap_s, (int, float)) or float(backoff_cap_s) < float(backoff_base_s):
            raise TransportError("invalid_config", "backoff_cap_s must be >= backoff_base_s")

        self._token_provider = token_provider
        self._auth_scheme = auth_scheme
        self._timeout_s = float(timeout_s)
        self._max_request_bytes = int(max_request_bytes)
        self._max_response_bytes = int(max_response_bytes)
        self._max_retries = int(max_retries)
        self._backoff_base_s = float(backoff_base_s)
        self._backoff_cap_s = float(backoff_cap_s)
        self._sleep_fn = sleep_fn

        ctx = ssl_context if ssl_context is not None else ssl.create_default_context()
        # ProxyHandler({}) disables environment/OS proxies so credentials go only to the configured host.
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            _NoRedirectHandler(),
            urllib.request.HTTPSHandler(context=ctx),
        )

    @property
    def base_url(self) -> str:
        return self._base_url

    def __repr__(self) -> str:
        return f"ExecHttpTransport(base_url={self._base_url!r}, timeout_s={self._timeout_s!r})"

    def _get_bearer_token(self) -> str:
        try:
            tok = self._token_provider()
        except Exception as err:
            raise TransportError("token_unavailable", f"token provider failed ({type(err).__name__})") from None
        if not isinstance(tok, str) or not tok.strip():
            raise TransportError("token_unavailable", "token provider returned empty token")
        stripped = tok.strip()
        if any(ord(ch) < 0x21 or ord(ch) > 0x7E or ch == ";" for ch in stripped):
            raise TransportError("token_unavailable", "token contains forbidden non-ASCII, whitespace, or delimiter characters")
        return stripped

    def _request_once(
        self,
        method: str,
        path: str,
        body_bytes: bytes | None = None,
        *,
        token: str | None = None,
        accept: str = "application/json",
        max_response_bytes: int | None = None,
    ) -> tuple[int, bytes]:
        if body_bytes is not None and len(body_bytes) > self._max_request_bytes:
            raise TransportError("request_too_large", "HTTP request exceeds maximum byte limit")
        auth_token = self._get_bearer_token() if token is None else token
        url = f"{self._base_url}{path}"
        headers = {
            "Accept": accept,
        }
        if self._auth_scheme == "switchboard":
            headers["X-Switchboard-Auth"] = f"secret={auth_token}"
        else:
            headers["Authorization"] = f"Bearer {auth_token}"
        if body_bytes is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url=url, data=body_bytes, headers=headers, method=method)
        resp_limit = self._max_response_bytes if max_response_bytes is None else min(int(max_response_bytes), MAX_BUNDLE_ARTIFACT_BYTES)
        try:
            with self._opener.open(req, timeout=self._timeout_s) as resp:
                status = int(resp.getcode() or 0)
                if 300 <= status < 400:
                    raise TransportError("redirect_forbidden", f"HTTP redirect ({status}) is forbidden", status_code=status)
                raw = _read_bounded(resp, resp_limit)
                return status, raw
        except TransportError:
            raise
        except urllib.error.HTTPError as err:
            status = int(err.code or 0)
            if 300 <= status < 400:
                raise TransportError("redirect_forbidden", f"HTTP redirect ({status}) is forbidden", status_code=status) from None
            try:
                raw = _read_bounded(err, resp_limit)
            except TransportError:
                raise
            except Exception:
                raw = b""
            return status, raw
        except (urllib.error.URLError, http.client.HTTPException, socket.timeout, TimeoutError, OSError) as err:
            raise TransportError("transport_io_error", f"HTTP transport error ({type(err).__name__})") from None

    def _request_idempotent(
        self,
        method: str,
        path: str,
        body_bytes: bytes | None = None,
        *,
        accept: str = "application/json",
        max_response_bytes: int | None = None,
    ) -> tuple[int, bytes]:
        """Execute an idempotent request with bounded retries and exponential backoff."""
        attempts = 1 + self._max_retries
        last_err: TransportError | None = None
        for attempt in range(attempts):
            try:
                status, raw = self._request_once(
                    method,
                    path,
                    body_bytes=body_bytes,
                    accept=accept,
                    max_response_bytes=max_response_bytes,
                )
                if status in _RETRYABLE_HTTP_STATUS and attempt + 1 < attempts:
                    delay = min(self._backoff_cap_s, self._backoff_base_s * (2 ** attempt))
                    self._sleep_fn(delay)
                    continue
                return status, raw
            except TransportError as err:
                if err.code in ("redirect_forbidden", "request_too_large", "response_too_large", "token_unavailable", "invalid_base_url", "insecure_base_url"):
                    raise
                last_err = err
                if attempt + 1 < attempts:
                    delay = min(self._backoff_cap_s, self._backoff_base_s * (2 ** attempt))
                    self._sleep_fn(delay)
                    continue
                raise last_err
        assert last_err is not None
        raise last_err

    def prepare_admission(self, spec: dict) -> tuple[bytes, str]:
        """Validate `spec`, encode its bounded HTTP envelope, and fetch a valid bearer token pre-send."""
        envelope = make_http_envelope(spec)
        body_bytes = _encode_json_bounded(envelope, self._max_request_bytes)
        token = self._get_bearer_token()
        return body_bytes, token

    def submit_admission(
        self,
        spec: dict,
        *,
        prepared: tuple[bytes, str] | None = None,
    ) -> dict:
        """Submit `WorkSpec v1` via `POST /v1/work/admissions` (single attempt; NEVER blind-retries).

        Pre-send validation/encoding/token failures raise `CodecError`/`TransportError`.
        Post-send lost replies, timeouts, 5xx, redirects, or malformed responses return
        `outcome="indeterminate"` so the caller transitions via Lean `reply_lost`.
        """
        if prepared is None:
            body_bytes, token = self.prepare_admission(spec)
        else:
            body_bytes, token = prepared
        try:
            status, raw = self._request_once("POST", "/v1/work/admissions", body_bytes=body_bytes, token=token)
        except TransportError as err:
            if err.code in ("request_too_large", "token_unavailable"):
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

        if status == 401:
            cls = classify_http_status(status, operation="admit", error_code=_extract_error_code(raw))
            return {
                "outcome": "auth_expired",
                "status_code": status,
                "decision": "reject",
                "work_id": "",
                "state": "not_submitted",
                "error_code": cls["error_code"],
                "reason": cls["message"],
            }

        try:
            parsed = parse_strict_json(raw)
        except CodecError:
            return {
                "outcome": "indeterminate",
                "status_code": status,
                "decision": "",
                "work_id": "",
                "state": "indeterminate",
                "error_code": "ambiguous_dispatch_no_replay",
                "reason": "malformed_response_json",
            }
        if not isinstance(parsed, dict):
            return {
                "outcome": "indeterminate",
                "status_code": status,
                "decision": "",
                "work_id": "",
                "state": "indeterminate",
                "error_code": "ambiguous_dispatch_no_replay",
                "reason": "non_object_response",
            }

        decision = parsed.get("decision")
        if status in (200, 201) and decision in ("admit", "idempotent_replay"):
            work_id = parsed.get("work_id")
            if isinstance(work_id, str) and work_id.strip():
                return {
                    "outcome": "admitted",
                    "status_code": status,
                    "decision": decision,
                    "work_id": work_id,
                    "state": str(parsed.get("state") or "admitted"),
                    "error_code": "",
                    "body": parsed,
                }
            return {
                "outcome": "indeterminate",
                "status_code": status,
                "decision": "",
                "work_id": "",
                "state": "indeterminate",
                "error_code": "ambiguous_dispatch_no_replay",
                "reason": "missing_work_id",
            }

        if status in _DEFINITE_REJECT_HTTP_STATUS and decision == "reject":
            err_code = parsed.get("error_code")
            if isinstance(err_code, str) and err_code.strip():
                if err_code == "ambiguous_dispatch_no_replay":
                    return {
                        "outcome": "indeterminate",
                        "status_code": status,
                        "decision": "reject",
                        "work_id": "",
                        "state": "indeterminate",
                        "error_code": "ambiguous_dispatch_no_replay",
                        "reason": "server_reported_indeterminate",
                        "body": parsed,
                    }
                return {
                    "outcome": "rejected",
                    "status_code": status,
                    "decision": "reject",
                    "work_id": "",
                    "state": "rejected",
                    "error_code": err_code,
                    "body": parsed,
                }

        return {
            "outcome": "indeterminate",
            "status_code": status,
            "decision": "",
            "work_id": "",
            "state": "indeterminate",
            "error_code": "ambiguous_dispatch_no_replay",
            "reason": f"ambiguous_http_status_{status}",
        }

    def lookup_by_idempotency_key(self, idempotency_key: str) -> dict:
        """Query `GET /v1/work/admissions/by-key/<key>` with strict key and response validation."""
        key = validate_idempotency_key(idempotency_key)
        encoded_key = urllib.parse.quote(key, safe="._-:")
        status, raw = self._request_idempotent("GET", f"/v1/work/admissions/by-key/{encoded_key}")
        if status != 200:
            cls = classify_http_status(status, operation="lookup", error_code=_extract_error_code(raw))
            raise TransportError(cls["error_code"], cls["message"], status_code=status)
        parsed = parse_strict_json(raw)
        return validate_lookup_response(parsed)

    def cancel_admission(self, work_id: str) -> dict:
        """Request cancellation via `POST /v1/work/admissions/<work_id>/cancel` (single attempt).

        Pre-send validation/token errors raise `CodecError`/`TransportError`.
        Post-send lost replies, timeouts, 5xx, redirects, or malformed responses return
        `outcome="unknown"` so Lean `cancel_reply_lost` keeps the record un-cancelled until checked.
        """
        wid = validate_idempotency_key(work_id)
        encoded_wid = urllib.parse.quote(wid, safe="._-:")
        token = self._get_bearer_token()
        try:
            status, raw = self._request_once("POST", f"/v1/work/admissions/{encoded_wid}/cancel", body_bytes=b"", token=token)
        except TransportError as err:
            if err.code in ("request_too_large", "token_unavailable"):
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
        if status == 401:
            cls = classify_http_status(status, operation="cancel", error_code=_extract_error_code(raw))
            raise TransportError(cls["error_code"], cls["message"], status_code=status)
        try:
            parsed = validate_cancel_response(parse_strict_json(raw))
        except CodecError:
            return {
                "outcome": "unknown",
                "status_code": status,
                "work_id": wid,
                "state": "",
                "terminal_preserved": False,
                "cancelled_ids": [],
                "error_code": "cancel_outcome_unknown",
                "reason": "malformed_cancel_response",
            }
        if status == 200 and parsed["decision"] == "apply_cancel":
            if parsed["work_id"] != wid:
                return {
                    "outcome": "unknown",
                    "status_code": status,
                    "work_id": wid,
                    "state": "",
                    "terminal_preserved": False,
                    "cancelled_ids": [],
                    "error_code": "cancel_outcome_unknown",
                    "reason": "work_id_mismatch",
                }
            return {
                "outcome": "confirmed",
                "status_code": status,
                "work_id": parsed["work_id"],
                "state": parsed["state"],
                "terminal_preserved": parsed["terminal_preserved"],
                "cancelled_ids": parsed["cancelled_ids"],
                "error_code": "",
            }
        if status in _DEFINITE_REJECT_HTTP_STATUS and parsed["decision"] == "reject":
            return {
                "outcome": "rejected",
                "status_code": status,
                "work_id": wid,
                "state": "",
                "terminal_preserved": False,
                "cancelled_ids": [],
                "error_code": parsed["error_code"],
            }
        return {
            "outcome": "unknown",
            "status_code": status,
            "work_id": wid,
            "state": "",
            "terminal_preserved": False,
            "cancelled_ids": [],
            "error_code": "cancel_outcome_unknown",
            "reason": f"ambiguous_http_status_{status}",
        }

    def fetch_pending_receipts_with_quarantine(self, *, supervisor_id: str | None = None) -> tuple[list[dict], list[dict]]:
        """Fetch unacked `ResultReceipt v1` records, quarantining invalid items without discarding valid ones."""
        path = "/v1/work/receipts/pending"
        if supervisor_id is not None:
            sup = validate_supervisor_id(supervisor_id)
            path = f"{path}?supervisor_id={urllib.parse.quote(sup, safe='')}"
        status, raw = self._request_idempotent("GET", path)
        if status != 200:
            cls = classify_http_status(status, operation="pending", error_code=_extract_error_code(raw))
            raise TransportError(cls["error_code"], cls["message"], status_code=status)
        parsed = parse_strict_json(raw)
        if not isinstance(parsed, dict) or not isinstance(parsed.get("receipts"), list):
            raise CodecError("missing_required_field", "pending receipts response missing receipts list")
        valid: list[dict] = []
        quarantined: list[dict] = []
        for idx, item in enumerate(parsed["receipts"]):
            try:
                valid.append(validate_result_receipt(item))
            except CodecError as err:
                quarantined.append({
                    "index": idx,
                    "error_code": err.code,
                    "seq": item.get("seq") if isinstance(item, dict) and isinstance(item.get("seq"), int) and not isinstance(item.get("seq"), bool) else 0,
                    "result_id": str(item.get("result_id") or "")[:64] if isinstance(item, dict) else "",
                    "work_id": str(item.get("work_id") or "")[:64] if isinstance(item, dict) else "",
                })
        valid.sort(key=lambda r: int(r["seq"]))
        return valid, quarantined

    def fetch_work_artifact(
        self,
        *,
        work_id: str,
        artifact_path: str,
        expected_sha256: str,
        expected_bytes: int,
        max_bytes: int = MAX_ARTIFACT_BYTES,
    ) -> bytes:
        """Fetch a receipt-listed artifact via `GET /v1/work/{work_id}/artifacts/{path}` and verify sha256 + length.

        Reuses the configured transport (host, token, ProxyHandler({}), no redirects, timeout, bounded size).
        """
        wid = validate_idempotency_key(work_id)
        if not isinstance(artifact_path, str) or not artifact_path or artifact_path.startswith("/") or "\\" in artifact_path:
            raise CodecError("unknown_field", "invalid artifact_path")
        if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in artifact_path):
            raise CodecError("unknown_field", "artifact_path contains control characters")
        segments = artifact_path.split("/")
        if any(not seg or seg in (".", "..") for seg in segments):
            raise CodecError("unknown_field", "artifact_path contains invalid path segment")
        if not isinstance(expected_sha256, str) or not _SHA256_HEX_RE.fullmatch(expected_sha256):
            raise CodecError("invalid_brief_digest", "invalid expected_sha256")
        limit = min(int(max_bytes), MAX_BUNDLE_ARTIFACT_BYTES)
        if isinstance(expected_bytes, bool) or not isinstance(expected_bytes, int) or expected_bytes < 0 or expected_bytes > limit:
            raise TransportError("response_too_large", "artifact expected_bytes exceeds maximum limit")
        encoded_wid = urllib.parse.quote(wid, safe="._-:")
        encoded_path = "/".join(urllib.parse.quote(seg, safe="._-") for seg in segments)
        status, raw = self._request_idempotent(
            "GET",
            f"/v1/work/{encoded_wid}/artifacts/{encoded_path}",
            accept="*/*",
            max_response_bytes=limit,
        )
        if status != 200:
            cls = classify_http_status(status, operation="artifact", error_code=_extract_error_code(raw))
            raise TransportError(cls["error_code"], cls["message"], status_code=status)
        if len(raw) != expected_bytes or hashlib.sha256(raw).hexdigest() != expected_sha256:
            raise CodecError("invalid_brief_digest", "fetched artifact sha256 or byte length mismatch")
        return raw

    def fetch_pending_receipts(self, *, supervisor_id: str | None = None) -> list[dict]:
        """Fetch unacked `ResultReceipt v1` records via `GET /v1/work/receipts/pending`."""
        valid, quarantined = self.fetch_pending_receipts_with_quarantine(supervisor_id=supervisor_id)
        if quarantined:
            raise CodecError(quarantined[0]["error_code"], "invalid receipt in pending receipts response")
        return valid

    def _post_supervisor_register(
        self,
        *,
        supervisor_id: str,
        registration_id: str,
        takeover: bool,
        expected_generation: int | None,
    ) -> dict:
        envelope = make_supervisor_register_envelope(
            supervisor_id=supervisor_id,
            registration_id=registration_id,
            takeover=takeover,
            expected_generation=expected_generation,
        )
        body_bytes = _encode_json_bounded(envelope, self._max_request_bytes)
        token = self._get_bearer_token()
        # Single-attempt: never auto-retry supervisor registration or takeover.
        try:
            status, raw = self._request_once("POST", "/v1/work/supervisors/register", body_bytes=body_bytes, token=token)
        except TransportError as err:
            if err.code in ("request_too_large", "token_unavailable"):
                raise
            return {
                "registered": False,
                "decision": "reject",
                "owner": "",
                "supervisor_id": supervisor_id,
                "active_generation": 0,
                "error_code": err.code,
                "status_code": err.status_code,
            }
        if status != 200:
            parsed_err = _extract_error_code(raw)
            cls = classify_http_status(status, operation="register", error_code=parsed_err)
            cur_gen = 0
            owner_val = ""
            try:
                p_err = parse_strict_json(raw)
                if isinstance(p_err, dict):
                    owner_val = str(p_err.get("owner") or "")
                    cg = p_err.get("active_generation", 0)
                    if not isinstance(cg, bool) and isinstance(cg, int) and cg >= 0:
                        cur_gen = cg
                elif status >= 500:
                    raise TransportError(cls["error_code"], cls["message"], status_code=status)
            except CodecError:
                if status >= 500 or not raw.strip():
                    raise TransportError(cls["error_code"], cls["message"], status_code=status) from None
            return {
                "registered": False,
                "decision": "reject",
                "owner": owner_val,
                "supervisor_id": supervisor_id,
                "active_generation": cur_gen,
                "error_code": cls["error_code"],
                "status_code": status,
                "permanent_disable": cls["permanent_disable"],
                "kind": cls["kind"],
                "message": cls["message"],
            }
        try:
            parsed = parse_strict_json(raw)
        except CodecError:
            if status >= 500 or not raw.strip():
                raise TransportError("transport_http_error", f"supervisor register failed with HTTP {status}", status_code=status) from None
            raise
        if not isinstance(parsed, dict):
            if status >= 500:
                raise TransportError("transport_http_error", f"supervisor register failed with HTTP {status}", status_code=status)
            raise CodecError("missing_required_field", "supervisor register response must be a JSON object")
        decision = parsed.get("decision")
        if status == 200 and decision in ("registered", "idempotent_registered"):
            active_gen = parsed.get("active_generation")
            if isinstance(active_gen, bool) or not isinstance(active_gen, int) or active_gen < 1:
                raise CodecError("stale_supervisor_generation", "invalid active_generation in supervisor register response")
            return {
                "registered": True,
                "decision": decision,
                "owner": str(parsed.get("owner") or ""),
                "supervisor_id": str(parsed.get("supervisor_id") or supervisor_id),
                "active_generation": active_gen,
                "error_code": "",
                "status_code": status,
            }
        err_code = parsed.get("error_code")
        if not isinstance(err_code, str) or not err_code.strip():
            err_code = "stale_supervisor_generation"
        cur_gen = parsed.get("active_generation", 0)
        if isinstance(cur_gen, bool) or not isinstance(cur_gen, int) or cur_gen < 0:
            cur_gen = 0
        return {
            "registered": False,
            "decision": "reject",
            "owner": str(parsed.get("owner") or ""),
            "supervisor_id": supervisor_id,
            "active_generation": cur_gen,
            "error_code": err_code,
            "status_code": status,
        }

    def register_supervisor(self, *, supervisor_id: str, registration_id: str) -> dict:
        """Register this supervisor installation (`takeover=False`, single-attempt, never takes over)."""
        return self._post_supervisor_register(
            supervisor_id=supervisor_id,
            registration_id=registration_id,
            takeover=False,
            expected_generation=None,
        )

    def takeover_supervisor(
        self,
        *,
        supervisor_id: str,
        registration_id: str,
        expected_generation: int,
    ) -> dict:
        """Explicitly take over a supervisor registration (`takeover=True`, CAS `expected_generation`, single-attempt)."""
        return self._post_supervisor_register(
            supervisor_id=supervisor_id,
            registration_id=registration_id,
            takeover=True,
            expected_generation=expected_generation,
        )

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
        """Submit explicit `workspec.ack.v1` via `POST /v1/work/receipts/ack` (idempotent, bounded retry)."""
        envelope = make_ack_envelope(
            supervisor_id=supervisor_id,
            supervisor_generation=supervisor_generation,
            result_id=result_id,
            work_id=work_id,
            seq=seq,
            disposition=disposition,
        )
        body_bytes = _encode_json_bounded(envelope, self._max_request_bytes)
        status, raw = self._request_idempotent("POST", "/v1/work/receipts/ack", body_bytes=body_bytes)
        if status in (401, 403, 429) or status >= 500:
            cls = classify_http_status(status, operation="ack", error_code=_extract_error_code(raw))
            raise TransportError(cls["error_code"], cls["message"], status_code=status)
        try:
            parsed = parse_strict_json(raw)
        except CodecError:
            if status >= 500 or not raw.strip():
                raise TransportError("transport_http_error", f"ack failed with HTTP {status}", status_code=status) from None
            raise
        if not isinstance(parsed, dict):
            if status >= 500:
                raise TransportError("transport_http_error", f"ack failed with HTTP {status}", status_code=status)
            raise CodecError("missing_required_field", "ack response must be a JSON object")
        decision = parsed.get("decision")
        if status == 200 and decision in ("acked", "idempotent_acked"):
            new_cursor = parsed.get("new_cursor", 0)
            if isinstance(new_cursor, bool) or not isinstance(new_cursor, int) or new_cursor < 0:
                raise CodecError("invalid_ack_sequence", "invalid new_cursor in ack response")
            return {
                "acked": True,
                "idempotent": decision == "idempotent_acked",
                "decision": decision,
                "new_cursor": new_cursor,
                "error_code": "",
                "status_code": status,
            }
        err_code = parsed.get("error_code")
        if not isinstance(err_code, str) or not err_code.strip():
            err_code = "invalid_ack_sequence"
        return {
            "acked": False,
            "idempotent": False,
            "decision": "reject",
            "new_cursor": 0,
            "error_code": err_code,
            "status_code": status,
        }


def _extract_error_code(raw: bytes) -> str:
    try:
        parsed = parse_strict_json(raw)
    except CodecError:
        return ""
    if isinstance(parsed, dict) and isinstance(parsed.get("error_code"), str):
        return parsed["error_code"].strip()
    return ""


class ExecHttpClient:
    """Lean-backed HTTP submission and lookup reconciliation client.

    Every submission state transition (`not_submitted -> admitted | indeterminate | rejected`,
    duplicate replay vs `spec_digest_mismatch`, and `indeterminate` recovery via lookup)
    executes in the compiled Lean `fleet-generic-exec-kernel` via `SubmissionStore`.
    """

    def __init__(self, *, transport: ExecHttpTransport, store: SubmissionStore):
        self.transport = transport
        self.store = store

    def submit(
        self,
        spec: dict,
        domain_key: str,
        *,
        commission_check=None,
        refusal_meta: dict | None = None,
        prepared=None,
    ) -> dict:
        """Submit `spec` safely; persists in-flight state BEFORE sending and refuses blind replay."""
        meta = validate_workspec(spec)
        spec_sha = meta["spec_sha256"]
        if prepared is None:
            existing = self.store.get(domain_key)
            if existing is None or existing.get("state") == "not_submitted":
                # Validate encoded request size and bearer token BEFORE persisting `transport_queued`,
                # so pre-send configuration/token errors never burn the domain_key.
                prepared = self.transport.prepare_admission(spec)
        # Atomically check `submit_retry` (and optional compiled commissioning recheck) and persist
        # `transport_queued` (or `rejected`) under one cross-process lock BEFORE any network send,
        # so neither concurrent callers nor crashes can double-claim or blind-replay.
        if commission_check is not None:
            pre = self.store.try_commission_and_begin_submit(
                domain_key, spec_sha, commission_check, refusal_meta=refusal_meta
            )
        else:
            pre = self.store.try_begin_submit(domain_key, spec_sha, submission_meta=refusal_meta)
        if pre["action"] != "allow_initial_submit":
            return {
                "decision": pre,
                "http_called": False,
                "work_id": pre["work_id"],
                "spec_sha256": spec_sha,
            }

        res = self.transport.submit_admission(spec, prepared=prepared)
        if res["outcome"] == "queued":
            return {
                "decision": {
                    "next_state": "transport_queued",
                    "action": "transport_queued",
                    "error_code": "",
                    "work_id": "",
                    "allow_new_execution": False,
                },
                "http_called": True,
                "work_id": "",
                "spec_sha256": spec_sha,
                "http": res,
            }
        if res["outcome"] == "admitted":
            dec = self.store.step(domain_key, spec_sha, "durable_admitted", work_id=res["work_id"])
            return {
                "decision": dec,
                "http_called": True,
                "work_id": dec["work_id"],
                "spec_sha256": spec_sha,
                "http": res,
            }
        if res["outcome"] == "auth_expired":
            dec = self.store.step(domain_key, spec_sha, "retryable_rejected", error_code=res["error_code"])
            return {
                "decision": dec,
                "http_called": True,
                "work_id": "",
                "spec_sha256": spec_sha,
                "http": res,
            }
        if res["outcome"] == "rejected":
            if res["status_code"] == 429 and res["error_code"] == "quota_exceeded":
                dec = self.store.step(domain_key, spec_sha, "retryable_rejected", error_code=res["error_code"])
                return {
                    "decision": dec,
                    "http_called": True,
                    "work_id": "",
                    "spec_sha256": spec_sha,
                    "http": res,
                }
            dec = self.store.step(domain_key, spec_sha, "durable_rejected", error_code=res["error_code"])
            return {
                "decision": dec,
                "http_called": True,
                "work_id": "",
                "spec_sha256": spec_sha,
                "http": res,
            }
        dec = self.store.step(domain_key, spec_sha, "reply_lost")
        return {
            "decision": dec,
            "http_called": True,
            "work_id": "",
            "spec_sha256": spec_sha,
            "http": res,
        }

    def reconcile(self, idempotency_key: str, domain_key: str, spec_sha256: str) -> dict:
        """Resolve an `indeterminate` or `transport_queued` submission exclusively via authenticated point-read lookup."""
        lk = self.transport.lookup_by_idempotency_key(idempotency_key)
        if lk["idempotency_key"] != idempotency_key:
            raise CodecError("invalid_state_transition", "lookup response idempotency_key mismatch")
        if lk["lookup_status"] == "admitted":
            dec = self.store.step(
                domain_key,
                spec_sha256,
                "lookup_confirmed",
                work_id=lk["work_id"],
                found_spec_sha256=lk["spec_sha256"],
            )
        elif lk["lookup_status"] == "rejected":
            dec = self.store.step(
                domain_key,
                spec_sha256,
                "durable_rejected",
                error_code=str(lk.get("error_code") or "rejected"),
            )
        else:
            dec = self.store.step(domain_key, spec_sha256, "lookup_absent_or_unknown")
        return {"decision": dec, "lookup": lk}
