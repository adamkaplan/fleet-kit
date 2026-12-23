#!/usr/bin/env python3
"""token-service: a small HTTP service that mints the GitHub App installation token for the operator account (ask #2002).

POST /mint with the JSON body {"repo": "OWNER/NAME", "role": "worker"|"orchestrator"|"lander"|"reader"|"switchboard"} or, for orchestrator, reader and switchboard, {"repos": ["OWNER/NAME", ...up to 20, one owner, each allowed], "role": ...} and the header X-Caller-Token: Bearer <cluster token> (the API server removes Authorization of a proxied request).
Unless TOKEN_MINT_BEARER is set (see below), the caller is REVIEWED (the cluster's TokenReview API): system:serviceaccount:<namespace>:cw-operator is served for worker, orchestrator, reader and switchboard; floor-controller / CW_FLOOR_CONTROLLER_SA only for orchestrator, reader and switchboard (any other role is refused); floor-heavy-executor / CW_HEAVY_EXECUTOR_SA only for lander.
The repository must be on CW_ALLOWED_REPOS (the launcher's own check), the role in PERMISSIONS_BY_ROLE, the body at most 4096 bytes,
and the body carries no other key. The answer is GitHub's own: the token, the repositories, the permissions and the expiry.
The App id and key are read by the commands CW_APP_ID_CMD and CW_APP_KEY_CMD (default: cat of the files mounted from the cluster Secret).
Refusals: 400 bad body or role, 401 no usable caller token, 403 repository or caller not allowed, 413 body too large, 502 GitHub or the
review could not be asked. Each has ONE line naming the reason and no value. The log has the method, the status and the reason only.
GET /healthz (query string ignored) is the one unauthenticated route: 200 {"ok": true}, never logged, no review or mint; every other GET and PUT/DELETE/PATCH is 405.
Static bearer (ACA): when TOKEN_MINT_BEARER is set, a shared secret replaces the TokenReview (operator account only, no lander).
Cloud identity (aca-lander): when TOKEN_MINT_LANDER_JWKS_URL, TOKEN_MINT_LANDER_ISSUER, TOKEN_MINT_LANDER_TENANT_ID, TOKEN_MINT_LANDER_AUDIENCE, TOKEN_MINT_LANDER_OID, and TOKEN_MINT_LANDER_REPOS are set, RS256 OIDC JWTs are verified against the fixed HTTPS JWKS for the lander role on listed repositories only; the full contract is in cloud/launcher/README.md, section "Static bearer (ACA)".
No file is written. Python standard library only.
"""
import base64
import datetime as dt
import hashlib
import hmac
import http.server
import json
import math
import os
import re
import ssl
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import app_token  # noqa: E402
import cloud_worker  # noqa: E402  (check_repo_allowed: the launcher's one allow-list check; importing it has no side effect)

MAX_BODY = 4096
KEYS = {"repo", "role"}
KEYS_MULTI = {"repos", "role"}
MULTI_ROLES = ("orchestrator", "reader", "switchboard")
MAX_REPOS = 20
_PROJECT_MINT_SCOPE = {}   # token -> (project_id, repos, role): a token is never served under two project_ids
_SCOPE_LOCK = threading.Lock()
MAX_SCOPE_ENTRIES = 4096   # installation tokens expire within the hour: the oldest bindings are dropped past this bound


def valid_project_id(value):
    return (isinstance(value, str) and 0 < len(value) <= 128 and ".." not in value
            and "/" not in value and "\x00" not in value and not any(c.isspace() for c in value)
            and bool(re.fullmatch(r"[A-Za-z0-9_.-]+", value)))
SA_DIR = "/var/run/secrets/kubernetes.io/serviceaccount"
REVIEW_URL = "https://kubernetes.default.svc/apis/authentication.k8s.io/v1/tokenreviews"


class ReviewUnavailable(Exception):
    """The review could not be asked (a 502)."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def cluster_review(token, url=REVIEW_URL, sa_dir=SA_DIR):
    """Ask the cluster who owns token: (authenticated, username). Raises ReviewUnavailable when it cannot be asked."""
    try:
        with open(os.path.join(sa_dir, "token")) as f:
            own = f.read().strip()
        ctx = ssl.create_default_context(cafile=os.path.join(sa_dir, "ca.crt"))
        body = json.dumps({"apiVersion": "authentication.k8s.io/v1", "kind": "TokenReview", "spec": {"token": token}}).encode()
        req = urllib.request.Request(url, data=body, method="POST",
                                     headers={"Authorization": "Bearer " + own, "Content-Type": "application/json"})
        opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx), _NoRedirect)
        with opener.open(req, timeout=15) as r:
            ans = json.loads(r.read(1_000_000))
        status = ans.get("status") or {}
        user = (status.get("user") or {}).get("username")
        return status.get("authenticated") is True, user if isinstance(user, str) else None
    except Exception:
        raise ReviewUnavailable()


class BearerMisconfigured(Exception):
    """TOKEN_MINT_BEARER is set but shorter than 32 characters."""


def static_bearer(env):
    """None when TOKEN_MINT_BEARER is unset or empty (TokenReview path); the value when len >= 32; else raises BearerMisconfigured."""
    value = env.get("TOKEN_MINT_BEARER")
    if not value:
        return None
    if len(value) < 32:
        raise BearerMisconfigured("TOKEN_MINT_BEARER is set but shorter than 32 characters")
    return value


JWKS_TIMEOUT_S = 10
JWKS_MAX_BYTES = 256 * 1024
JWKS_CACHE_TTL_S = 300
JWKS_REFRESH_COOLDOWN_S = 30.0
JWT_MAX_BYTES = 8192
JWT_CLOCK_SKEW_S = 60
MIN_RSA_MODULUS_BITS = 2048   # exact 2048-bit minimum RSA key size
_JWKS_LOCK = threading.Lock()
_JWKS_CACHE = {}              # jwks_url -> (fetched_at_monotonic, {kid: pub_pem_bytes})
_JWKS_REFRESH_AT = {}         # jwks_url -> last_unknown_kid_or_failed_refresh_monotonic
_JWKS_FETCH_LOCKS = {}        # jwks_url -> threading.Lock (single-flight coalescing)
_JWKS_SSL_CONTEXT = None      # None -> ssl.create_default_context()


def clear_jwks_cache():
    with _JWKS_LOCK:
        _JWKS_CACHE.clear()
        _JWKS_REFRESH_AT.clear()


def _valid_https_jwks_url(url):
    if not isinstance(url, str) or not url.strip():
        return None
    raw = url.strip()
    if any(ord(ch) < 0x21 or ord(ch) == 0x7F for ch in raw):
        return None
    parsed = urllib.parse.urlsplit(raw)
    if (parsed.scheme or "").lower() != "https":
        return None
    if not (parsed.hostname or "").strip():
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    try:
        _ = parsed.port
    except ValueError:
        return None
    return raw


def lander_oidc_config(env):
    """Return validated OIDC/JWKS config for aca-lander, or None if any required setting is missing/invalid."""
    jwks_url = _valid_https_jwks_url(env.get("TOKEN_MINT_LANDER_JWKS_URL"))
    issuer = (env.get("TOKEN_MINT_LANDER_ISSUER") or "").strip()
    tenant_id = (env.get("TOKEN_MINT_LANDER_TENANT_ID") or "").strip()
    audience = (env.get("TOKEN_MINT_LANDER_AUDIENCE") or "").strip()
    oid = (env.get("TOKEN_MINT_LANDER_OID") or "").strip()
    if not (jwks_url and issuer and tenant_id and audience and oid):
        return None
    return {
        "jwks_url": jwks_url,
        "issuer": issuer,
        "tenant_id": tenant_id,
        "audience": audience,
        "oid": oid,
    }


LANDER_READER_PERMISSIONS = {"contents": "read", "metadata": "read"}


def _parse_strict_repo_list(raw):
    """Parse a comma-separated OWNER/NAME allowlist into lowercase strings.
    Fails closed (empty set) if unset, empty, or if ANY entry is empty, malformed, wildcard, or ends in .git."""
    if not isinstance(raw, str) or not raw.strip():
        return set()
    allowed = set()
    for part in raw.split(","):
        item = part.strip()
        if not item or item.lower().endswith(".git") or not app_token.valid_target(item):
            return set()
        allowed.add(item.lower())
    return allowed


def lander_allowed_repos(env):
    """Explicit lowercase OWNER/NAME allowlist for aca-lander (role=lander) from TOKEN_MINT_LANDER_REPOS."""
    return _parse_strict_repo_list(env.get("TOKEN_MINT_LANDER_REPOS") or "")


def lander_reader_allowed_repos(env):
    """Explicit lowercase OWNER/NAME allowlist for aca-lander (role=reader) from TOKEN_MINT_LANDER_READER_REPOS."""
    return _parse_strict_repo_list(env.get("TOKEN_MINT_LANDER_READER_REPOS") or "")


def _b64url_decode(segment):
    if (
        not isinstance(segment, str)
        or not segment
        or (len(segment) % 4) == 1
        or any(ch not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_" for ch in segment)
    ):
        raise ValueError("invalid base64url")
    pad = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + pad)


def _reject_json_constant(token):
    raise ValueError("non-finite JSON constant")


def _strict_json_loads(raw_bytes):
    def _no_dups(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                raise ValueError("duplicate key")
            out[k] = v
        return out
    obj = json.loads(raw_bytes.decode("utf-8"), object_pairs_hook=_no_dups, parse_constant=_reject_json_constant)
    if not isinstance(obj, dict):
        raise ValueError("not object")
    return obj


def _der_len(n):
    if n < 0x80:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(b)]) + b


def _der_int(raw_unsigned):
    trimmed = raw_unsigned.lstrip(b"\x00") or b"\x00"
    if trimmed[0] & 0x80:
        trimmed = b"\x00" + trimmed
    return b"\x02" + _der_len(len(trimmed)) + trimmed


def _rsa_jwk_to_pem(jwk):
    """Convert an RSA JWK (`kty=RSA`, `n`, `e`) into SubjectPublicKeyInfo PEM bytes for `openssl dgst -verify`."""
    if not isinstance(jwk, dict) or jwk.get("kty") != "RSA":
        return None
    if "use" in jwk and jwk.get("use") != "sig":
        return None
    if "alg" in jwk and jwk.get("alg") != "RS256":
        return None
    try:
        n_bytes = _b64url_decode(jwk.get("n"))
        e_bytes = _b64url_decode(jwk.get("e"))
    except Exception:
        return None
    n_trimmed = n_bytes.lstrip(b"\x00")
    n_int = int.from_bytes(n_trimmed, "big")
    e_int = int.from_bytes(e_bytes, "big")
    if n_int.bit_length() < MIN_RSA_MODULUS_BITS or e_int < 3 or (e_int % 2) == 0:
        return None
    rsa_body = _der_int(n_trimmed) + _der_int(e_bytes)
    rsa_seq = b"\x30" + _der_len(len(rsa_body)) + rsa_body
    # AlgorithmIdentifier: rsaEncryption OID 1.2.840.113549.1.1.1 + NULL
    alg_id = b"\x30\x0d\x06\x09\x2a\x86\x48\x86\xf7\x0d\x01\x01\x01\x05\x00"
    bit_str = b"\x03" + _der_len(1 + len(rsa_seq)) + b"\x00" + rsa_seq
    spki = b"\x30" + _der_len(len(alg_id) + len(bit_str)) + alg_id + bit_str
    b64 = base64.encodebytes(spki).decode("ascii")
    return ("-----BEGIN PUBLIC KEY-----\n" + b64 + "-----END PUBLIC KEY-----\n").encode("ascii")


def _fetch_jwks(jwks_url):
    """Fetch and parse JWKS from a fixed HTTPS URL (no proxy, no redirect, bounded time and size)."""
    ctx = _JWKS_SSL_CONTEXT if _JWKS_SSL_CONTEXT is not None else ssl.create_default_context()
    req = urllib.request.Request(jwks_url, method="GET", headers={"Accept": "application/json"})
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        _NoRedirect(),
        urllib.request.HTTPSHandler(context=ctx),
    )
    try:
        with opener.open(req, timeout=JWKS_TIMEOUT_S) as r:
            if int(r.getcode() or 0) != 200:
                return None
            raw = r.read(JWKS_MAX_BYTES + 1)
    except Exception:
        return None
    if len(raw) > JWKS_MAX_BYTES:
        return None
    try:
        doc = _strict_json_loads(raw)
    except Exception:
        return None
    keys = doc.get("keys")
    if not isinstance(keys, list):
        return None
    by_kid = {}
    for entry in keys:
        if not isinstance(entry, dict):
            continue
        kid = entry.get("kid")
        if not isinstance(kid, str) or not kid.strip() or kid in by_kid:
            continue
        pem = _rsa_jwk_to_pem(entry)
        if pem is not None:
            by_kid[kid] = pem
    return by_kid


def _get_jwks_key(jwks_url, kid):
    """Look up `kid` in cached JWKS with single-flight coalescing and per-URL unknown-`kid` refresh cooldown."""
    now_m = time.monotonic()
    with _JWKS_LOCK:
        cached = _JWKS_CACHE.get(jwks_url)
        if cached is not None and (now_m - cached[0]) < JWKS_CACHE_TTL_S:
            pem = cached[1].get(kid)
            if pem is not None:
                return pem
        fetch_lock = _JWKS_FETCH_LOCKS.setdefault(jwks_url, threading.Lock())

    with fetch_lock:
        now_m = time.monotonic()
        with _JWKS_LOCK:
            cached = _JWKS_CACHE.get(jwks_url)
            fresh_cache = cached is not None and (now_m - cached[0]) < JWKS_CACHE_TTL_S
            if fresh_cache:
                pem = cached[1].get(kid)
                if pem is not None:
                    return pem
            last_ref = _JWKS_REFRESH_AT.get(jwks_url)
            if last_ref is not None and (now_m - last_ref) < JWKS_REFRESH_COOLDOWN_S:
                return cached[1].get(kid) if fresh_cache else None
        was_unknown_kid_refresh = fresh_cache
        fresh = _fetch_jwks(jwks_url)
        done_m = time.monotonic()
        with _JWKS_LOCK:
            if fresh is None:
                _JWKS_REFRESH_AT[jwks_url] = done_m
                return None
            _JWKS_CACHE[jwks_url] = (done_m, fresh)
            found = fresh.get(kid)
            if was_unknown_kid_refresh or found is None:
                _JWKS_REFRESH_AT[jwks_url] = done_m
            return found


def _verify_rs256_signature(signing_input, signature, pub_pem, env=None):
    """Verify RSASSA-PKCS1-v1_5 SHA-256 signature via pipes (`/dev/fd/N`, zero files written) using `CW_OPENSSL`."""
    openssl_bin = (env or os.environ).get("CW_OPENSSL") or os.environ.get("CW_OPENSSL", "openssl")
    pub_r = pub_w = sig_r = sig_w = None
    threads = []
    try:
        pub_r, pub_w = os.pipe()
        sig_r, sig_w = os.pipe()

        def _feed(fd, data):
            with os.fdopen(fd, "wb") as fh:
                try:
                    fh.write(data)
                except OSError:
                    pass

        t_pub = threading.Thread(target=_feed, args=(pub_w, pub_pem), daemon=True)
        t_sig = threading.Thread(target=_feed, args=(sig_w, signature), daemon=True)
        pub_w = sig_w = None
        threads = [t_pub, t_sig]
        t_pub.start()
        t_sig.start()
        p = subprocess.run(
            [openssl_bin, "dgst", "-sha256", "-verify", "/dev/fd/%d" % pub_r, "-signature", "/dev/fd/%d" % sig_r],
            input=signing_input,
            capture_output=True,
            pass_fds=(pub_r, sig_r),
            timeout=5,
        )
        return p.returncode == 0 and p.stdout.strip() == b"Verified OK"
    except Exception:
        return False
    finally:
        for fd in (pub_r, pub_w, sig_r, sig_w):
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
        for t in threads:
            t.join(timeout=2.0)


def _finite_time_claim(payload, key):
    val = payload.get(key)
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    fval = float(val)
    if not math.isfinite(fval):
        return None
    return fval


def verify_lander_jwt(token, cfg, now=None, env=None):
    """Verify an RS256 OIDC JWT for aca-lander against exact iss/tid/aud/oid/exp/nbf/iat claims and fixed HTTPS JWKS.

    Checks header, exact iss/tid/aud/oid, and exp/nbf/iat BEFORE any JWKS fetch so non-matching tokens
    (including Kubernetes ServiceAccount JWTs) never touch the JWKS endpoint.
    """
    if not isinstance(token, str) or not token or len(token) > JWT_MAX_BYTES:
        return False
    parts = token.split(".")
    if len(parts) != 3 or not all(parts):
        return False
    h_b64, p_b64, s_b64 = parts
    try:
        header = _strict_json_loads(_b64url_decode(h_b64))
        payload = _strict_json_loads(_b64url_decode(p_b64))
        signature = _b64url_decode(s_b64)
    except Exception:
        return False
    # RS256 ONLY; never trust alg, jku, x5u, or jwk from the token.
    if header.get("alg") != "RS256":
        return False
    kid = header.get("kid")
    if not isinstance(kid, str) or not kid.strip():
        return False

    # Check exact issuer, tenant, audience, object id, and required finite time claims BEFORE any JWKS fetch.
    if payload.get("iss") != cfg["issuer"]:
        return False
    if payload.get("tid") != cfg["tenant_id"]:
        return False
    if payload.get("aud") != cfg["audience"]:
        return False
    if payload.get("oid") != cfg["oid"]:
        return False

    now_s = float(time.time() if now is None else now)
    exp = _finite_time_claim(payload, "exp")
    nbf = _finite_time_claim(payload, "nbf")
    iat = _finite_time_claim(payload, "iat")
    if exp is None or nbf is None or iat is None:
        return False
    if now_s > exp + JWT_CLOCK_SKEW_S:
        return False
    if now_s + JWT_CLOCK_SKEW_S < nbf:
        return False
    if iat > now_s + JWT_CLOCK_SKEW_S:
        return False

    pub_pem = _get_jwks_key(cfg["jwks_url"], kid)
    if pub_pem is None:
        return False
    signing_input = ("%s.%s" % (h_b64, p_b64)).encode("ascii")
    return _verify_rs256_signature(signing_input, signature, pub_pem, env=env)


def _check_exact_permissions(perms, expected):
    """Refuse unless perms matches expected exactly (key set and values). Names a key, never a value."""
    if not isinstance(perms, dict):
        app_token.die("refusing: the answer carries no permissions object", "permissions")
    for k in sorted(perms):
        if k not in expected:
            app_token.die("refusing: the token carries an extra permission: %s" % str(k)[:40], "permissions")
    for k, want in expected.items():
        if k not in perms:
            app_token.die("refusing: the token lacks the permission: %s" % k, "permissions")
        if perms[k] != want:
            app_token.die("refusing: the token has a different level for the permission: %s" % k, "permissions")


def mint_answer(target, role, permissions=None):
    """GitHub's own answer for ONE repository and the role's permissions (the steps of app_token.mint, which returns only the token).
    Exits through app_token.die() on any failure (SystemExit): the caller maps it to a 502."""
    targets = list(target) if isinstance(target, list) else [target]
    target = targets[0]
    names = [t.split("/", 1)[1] for t in targets]
    app_id = app_token.vault("CW_APP_ID_CMD", "cw-app-id").strip()
    if not app_id.isdigit():
        app_token.die("the app id must be a number")
    key = app_token.vault("CW_APP_KEY_CMD", "cw-app-key")
    now = int(dt.datetime.now(dt.timezone.utc).timestamp())
    b64 = app_token.b64
    head = b64(json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode())
    claims = b64(json.dumps({"iat": now - 30, "exp": now + 9 * 60, "iss": app_id}, separators=(",", ":")).encode())
    signing = "%s.%s" % (head, claims)
    jwt = signing + "." + b64(app_token.sign(key, signing.encode()))
    del key
    inst, _owner_id = app_token.find_installation(target, jwt)
    req_perms = dict(app_token.PERMISSIONS_BY_ROLE[role]) if permissions is None else dict(permissions)
    ans = app_token.github_json("POST", "/app/installations/%d/access_tokens" % inst, jwt,
                                {"repositories": names, "permissions": req_perms}, role=role)
    if not isinstance(ans, dict) or not isinstance(ans.get("token"), str) or not ans["token"]:
        app_token.die("the answer has no token")
    if permissions is None:
        app_token.check_permissions(ans.get("permissions"), role)
    else:
        _check_exact_permissions(ans.get("permissions"), req_perms)
    return ans


def handle(headers, body_length, read_body, review, env=None, mint_fn=None, audit_out=None):
    """One request to /mint: (status, answer dict or None, reason line). `review(token)` returns (authenticated, username)."""
    env = os.environ if env is None else env
    mint_fn = mint_fn or mint_answer
    audit = audit_out if isinstance(audit_out, dict) else {}
    audit.setdefault("caller", "-")
    audit.setdefault("role", "-")
    audit.setdefault("repo", "-")
    controller_sa = env.get("CW_FLOOR_CONTROLLER_SA") or ("system:serviceaccount:%s:floor-controller" % (env.get("CW_CLOUD_NAMESPACE") or "cw"))
    executor_sa = env.get("CW_HEAVY_EXECUTOR_SA") or ("system:serviceaccount:%s:floor-heavy-executor" % (env.get("CW_CLOUD_NAMESPACE") or "cw"))
    try:
        static = static_bearer(env)
    except BearerMisconfigured:
        return 503, None, "the static bearer is misconfigured"
    oidc_cfg = lander_oidc_config(env)
    if body_length is None or body_length < 0:
        return 400, None, "the request has no usable length"
    if body_length > MAX_BODY:
        return 413, None, "the body is larger than %d bytes" % MAX_BODY
    raw = read_body(body_length)
    x_caller = headers.get("X-Caller-Token") or ""
    auth_hdr = headers.get("Authorization") or ""
    auth = x_caller
    is_aca_lander = False
    is_aca_controller = False
    base_review = review
    if static is not None:
        auth = auth_hdr or x_caller
        want_ctrl = hashlib.sha256(static.encode()).digest()

        def review(token):
            nonlocal is_aca_lander, is_aca_controller
            if hmac.compare_digest(hashlib.sha256(token.encode()).digest(), want_ctrl):
                is_aca_controller = True
                return True, "system:serviceaccount:%s:cw-operator" % (env.get("CW_CLOUD_NAMESPACE") or "cw")
            if oidc_cfg is not None and verify_lander_jwt(token, oidc_cfg, env=env):
                is_aca_lander = True
                return True, executor_sa
            return False, None
    elif oidc_cfg is not None:
        # TokenReview mode: X-Caller-Token stays the ONLY header for base_review; Authorization is checked
        # ONLY against aca-lander OIDC (and never shadows X-Caller-Token or reaches base_review).
        auth_from_x_caller = bool(x_caller)
        auth = x_caller if auth_from_x_caller else auth_hdr

        def review(token):
            nonlocal is_aca_lander
            if verify_lander_jwt(token, oidc_cfg, env=env):
                is_aca_lander = True
                return True, executor_sa
            if auth_from_x_caller and base_review is not None:
                return base_review(token)
            return False, None
    scheme, _, token = auth.partition(" ")
    token = token.strip()
    user = None
    if scheme != "Bearer" or not token:
        return 401, None, "no caller token"
    try:
        authenticated, user = review(token)
    except ReviewUnavailable:
        return 502, None, "the caller review could not be asked"
    if authenticated is not True:
        return 401, None, "the caller token is not accepted"
    if user not in (controller_sa, "system:serviceaccount:%s:cw-operator" % (env.get("CW_CLOUD_NAMESPACE") or "cw"), env.get("CW_HEAVY_EXECUTOR_SA") or ("system:serviceaccount:%s:floor-heavy-executor" % (env.get("CW_CLOUD_NAMESPACE") or "cw"))):
        return 403, None, "the caller is not the operator account"
    audit["caller"] = "aca-lander" if is_aca_lander else ("aca-controller" if is_aca_controller else (user or "-"))
    try:
        body = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return 400, None, "the body is not JSON"
    if not isinstance(body, dict) or set(body) - {"project_id"} not in (KEYS, KEYS_MULTI):
        return 400, None, "the body must carry exactly repo and role, or repos and role"
    if "project_id" in body and not valid_project_id(body["project_id"]):
        return 400, None, "invalid project_id"
    multi = "repos" in body
    repo, role = (body["repos"] if multi else body["repo"]), body["role"]
    audit["role"] = role if (isinstance(role, str) and role in app_token.PERMISSIONS_BY_ROLE) else "<invalid>"
    if multi:
        audit["repo"] = ("multi:%d" % len(repo)) if isinstance(repo, list) else "<invalid>"
    else:
        audit["repo"] = repo if (isinstance(repo, str) and app_token.valid_target(repo)) else "<invalid>"
    if not isinstance(role, str) or role not in app_token.PERMISSIONS_BY_ROLE:
        return 400, None, "unknown role"
    if multi and role not in MULTI_ROLES:
        return 400, None, "repos is only for the %s roles" % ", ".join(MULTI_ROLES)
    if is_aca_lander:
        if role not in ("lander", "reader"):
            return 403, None, "aca-lander may mint only the lander or reader role"
        if multi:
            return 403, None, "aca-lander may mint for one repository only"
    elif user == controller_sa:
        if role not in MULTI_ROLES:
            return 403, None, "the controller account may mint only the %s roles" % ", ".join(MULTI_ROLES)
    elif user is not None:
        executor_sa = env.get("CW_HEAVY_EXECUTOR_SA") or ("system:serviceaccount:%s:floor-heavy-executor" % (env.get("CW_CLOUD_NAMESPACE") or "cw"))
        if (role == "lander") != (user == executor_sa):
            return 403, None, "only the heavy executor account may mint the lander role"
    if multi:
        if not isinstance(repo, list) or not 0 < len(repo) <= MAX_REPOS:
            return 400, None, "repos must be a list of 1 to %d repositories" % MAX_REPOS
        if not all(isinstance(r, str) and app_token.valid_target(r) for r in repo):
            return 400, None, "a repository is not OWNER/NAME"
        if len({r.split("/")[0].lower() for r in repo}) != 1:
            return 400, None, "the repositories must share one owner"
        checks = repo
    else:
        if not isinstance(repo, str) or not app_token.valid_target(repo):
            return 400, None, "the repository is not OWNER/NAME"
        checks = [repo]
    try:
        for r in checks:
            cloud_worker.check_repo_allowed(r, env)
    except cloud_worker.CloudError:
        return 403, None, "the repository is not on the allowed list"
    if is_aca_lander:
        if role == "lander":
            lander_repos = lander_allowed_repos(env)
            if not lander_repos or any(r.lower() not in lander_repos for r in checks):
                return 403, None, "the repository is not allowed for aca-lander"
        elif role == "reader":
            reader_repos = lander_reader_allowed_repos(env)
            if not reader_repos or len(checks) != 1 or checks[0].lower() not in reader_repos:
                return 403, None, "the repository is not allowed for aca-lander reader"
        else:
            return 403, None, "aca-lander may mint only the lander or reader role"
    try:
        if is_aca_lander and role == "reader" and mint_fn is mint_answer:
            ans = mint_fn(repo, role, permissions=LANDER_READER_PERMISSIONS)
        else:
            ans = mint_fn(repo, role)
    except SystemExit:
        return 502, None, "GitHub could not be asked or refused the mint"
    if "project_id" in body and isinstance(ans, dict):
        project_id, tok = body["project_id"], ans.get("token")
        with _SCOPE_LOCK:
            bound = _PROJECT_MINT_SCOPE.get(tok)
            if bound is not None and bound[0] != project_id:
                return 502, None, "token already bound to another project_id"
            _PROJECT_MINT_SCOPE.pop(tok, None)
            _PROJECT_MINT_SCOPE[tok] = (project_id, tuple(checks), role)
            while len(_PROJECT_MINT_SCOPE) > MAX_SCOPE_ENTRIES:
                del _PROJECT_MINT_SCOPE[next(iter(_PROJECT_MINT_SCOPE))]
        ans = dict(ans, project_id=project_id)
    return 200, ans, "served"


def make_server(review, port=8080, host="0.0.0.0", log=None, env=None, mint_fn=None, timeout=30):
    """A threading server (daemon threads). `log(line)` receives 'METHOD STATUS reason' and nothing else (default: stderr)."""
    emit = log or (lambda line: print(line, file=sys.stderr, flush=True))

    class Handler(http.server.BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(timeout)   # a request that promises more than it sends is dropped

        def log_message(self, *a):
            pass

        def _send(self, status, payload, reason, audit=None):
            out = json.dumps(payload).encode() if payload is not None else (reason + "\n").encode()
            if isinstance(audit, dict):
                emit("%s %d %s caller=%s role=%s repo=%s" % (
                    self.command, status, reason,
                    audit.get("caller", "-"), audit.get("role", "-"), audit.get("repo", "-"),
                ))
            else:
                emit("%s %d %s" % (self.command, status, reason))   # logged before the client can see the answer
            self.send_response(status)
            self.send_header("Content-Type", "application/json" if payload is not None else "text/plain")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def do_POST(self):
            if self.path != "/mint":
                return self._send(404, None, "not found")
            try:
                n = int(self.headers.get("Content-Length"))
            except (TypeError, ValueError):
                n = None
            if n is not None and MAX_BODY < n <= 1_000_000:
                self.rfile.read(n)   # drained and dropped, so the refusal reaches the caller
            audit = {}
            status, payload, reason = handle(self.headers, n, self.rfile.read, review, env, mint_fn, audit_out=audit)
            self._send(status, payload, reason, audit=audit)

        def _refuse(self):
            self._send(405, None, "method not allowed")

        def do_GET(self):
            if self.path.split("?", 1)[0] == "/healthz":
                # not logged (no emit): a platform probe hits this every few seconds
                out = b'{"ok": true}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)
                return
            self._refuse()

        do_PUT = do_DELETE = do_PATCH = _refuse

    class Server(http.server.ThreadingHTTPServer):
        daemon_threads = True

        def handle_error(self, request, client_address):
            pass   # silences the standard library's report of an aborted connection: the service's own log line is the only one

    return Server((host, port), Handler)


def main():
    os.environ.setdefault("CW_APP_ID_CMD", "cat /etc/token-mint/app-id")
    os.environ.setdefault("CW_APP_KEY_CMD", "cat /etc/token-mint/app-key")
    try:
        static_bearer(os.environ)
    except BearerMisconfigured as err:
        print("token-service: %s" % err, file=sys.stderr, flush=True)
        sys.exit(1)
    make_server(cluster_review).serve_forever()


if __name__ == "__main__":
    main()
