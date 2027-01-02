"""The Floor remote-worker transport (ask #2564): a repository that routes to Floor is worked by an ACA sandbox author, not by a pod.

Loaded by bin/cloud_inspect.py: its `bind` wraps `_launch`, `cmd_send`, `cmd_read`, `status_lines` and `cmd_retire` of bin/cloud_worker.py. Every wrapper
decides by the RECORD (`backend` is `floor` or a pod), never by the setting of the day. Settings (CW_REMOTE_BACKEND, CW_FLOOR_*, CW_POD_ROLLBACK_WINDOW)
live in cloud.env or the environment. The transport has six calls (submit, message, act, cancel, observe, result); commands are idempotent by key.
"""
import base64
import contextlib
import datetime
import fcntl
import hashlib
import hmac
import html
import importlib.util
import json
import os
import time
import re
import signal
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import types
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


def _load_local_owed_items():
    """Load FleetKit's own tools/owed_items.py by file path (immune to any foreign `tools` package on sys.path)."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "tools", "owed_items.py")
    existing = sys.modules.get("owed_items")
    if existing is not None and os.path.realpath(getattr(existing, "__file__", "") or "") == path:
        return existing
    spec = importlib.util.spec_from_file_location("owed_items", path)
    if spec is None or spec.loader is None:
        raise ImportError("cannot load local tools/owed_items.py from %s" % path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["owed_items"] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        sys.modules.pop("owed_items", None)
        raise
    return mod


_OWED_ITEMS = _load_local_owed_items()
D: object   # set by the loader before this file runs
TRANSPORT = None   # a test seam: an object with submit, message, cancel, observe and result
ENDPOINT_URL = "https://floor.example.internal"   # the placeholder the record carries: the real URL stays in the private settings
TIMEOUT_SECONDS = 30
RESPONSE_MAX = 1 << 20
STATE_RESPONSE_MAX = 8 << 20   # published Floor state.json holds historical sessions+acks (~2 MiB in prod)
PAYLOAD_LIMIT = 60 * 1024   # a queue message whose base64 text is longer than this carries its brief or text in a payload blob
TOKEN_MAX = 512
CALLER_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")
NOT_AUTHORS = ("orchestrator", "caretaker")   # an agent that is not a sandbox author
AUTHORS = ("coder", "worker")
FLOOR_AUTHOR_PREAMBLE = """Floor Author Contract (brief in, commit out):
- Work in the repository checkout on branch %(branch)s (created from %(base)s).
- Use bounded local edits and git commit only: do NOT run git push, gh pr create, prove, verdict, or spire land in this sandbox.
- When your candidate commit is ready, commit it cleanly and report done with the candidate commit SHA so Floor's workflow and heavy executor run spire land and deliver it.

Task:
"""
DELIVERY_LINE = re.compile(
    r"\bgit\s+push\b|\bgh\s+pr\s+(?:create|edit|merge)\b|(?<![\w-])(?:prove|verdict)\s+(?:--|\S+@)|fleet-switchboard\s+heavy|nohup\b.*\bspire\s+land\b|"
    r"/work/land\.log|\bspire\s+land\b", re.I)
REMOVED_LINE = "(a delivery step stood here: Floor delivers the commit, so there is nothing to run for it)"

class FloorError(Exception):
    """A call of Floor that did not finish; `status` is the HTTP status or None, the text is already scrubbed."""
    def __init__(self, text, status=None):
        super().__init__(text)
        self.status = status

class UnavailableArtifactError(FloorError):
    """Floor answered, but an artifact it names (`art-...`) cannot be read now."""
    def __init__(self, artifact, status=503):
        super().__init__("the artifact %s is unavailable" % artifact, status)
        self.artifact = artifact


class FloorBundleError(FloorError):
    """A stored candidate bundle could not be verified and checked out safely."""


def env_of():
    return os.environ

def floor_project_id(env=None, project_id=None):
    """The Floor project id from the explicit argument or CW_FLOOR_PROJECT_ID / CW_FLOOR_CALLER in configuration."""
    source = env_of() if env is None else env
    pid = (project_id or source.get("CW_FLOOR_PROJECT_ID") or source.get("CW_FLOOR_CALLER") or "").strip()
    if not D["valid_name"](pid): raise FloorError("Floor project_id is not configured: pass project_id or set CW_FLOOR_PROJECT_ID (or CW_FLOOR_CALLER in cloud.env)")
    return pid

def scrub(text, limit=200):
    """One line of `text` with every URL, host, bearer token, signature and long opaque string of the settings taken out."""
    text = str(text)
    env = env_of()
    url = (env.get("CW_FLOOR_URL") or "").strip()
    url_parts = urllib.parse.urlsplit(url) if url else None
    forms = [url, url_parts.netloc if url_parts else "", url_parts.hostname if url_parts else ""]
    for key in ("CW_FLOOR_QUEUE_URL", "CW_FLOOR_BLOB_URL", "CW_FLOOR_EXEC_BASE_URL"):
        value = (env.get(key) or "").strip()
        parts = urllib.parse.urlsplit(value) if value else None
        forms += [value, parts.netloc if parts else "", parts.hostname if parts else ""]
    for key in ("CW_FLOOR_QUEUE_SAS", "CW_FLOOR_BLOB_SAS"):
        value = (env.get(key) or "").strip().lstrip("?")
        forms += [value] if len(value) > 3 else []
        forms += [part.partition("=")[2] for part in value.split("&") if len(part.partition("=")[2]) >= 6]   # each parameter value of the SAS alone
    for key in ("CW_FLOOR_QUEUE_SAS_FILE", "CW_FLOOR_BLOB_SAS_FILE"):
        sfile = (env.get(key) or "").strip()
        if sfile:
            try:
                value = open(sfile).read(TOKEN_MAX).strip().lstrip("?")
                forms += [value] if len(value) > 3 else []
                forms += [part.partition("=")[2] for part in value.split("&") if len(part.partition("=")[2]) >= 6]
            except OSError:
                pass
    token_file = env.get("CW_FLOOR_TOKEN_FILE")
    if token_file:
        try:
            with open(token_file, encoding="utf-8") as handle:
                forms.append(handle.read(TOKEN_MAX).strip())
        except OSError:
            pass
    auth_file = (env.get("CW_SWITCHBOARD_AUTH_FILE") or "").strip()
    if not auth_file:
        try:
            auth_file = (switchboard_relay_config(env).get("auth_file") or "").strip()
        except Exception:
            auth_file = ""
    if auth_file:
        try:
            with open(auth_file, encoding="utf-8") as handle:
                raw_auth = handle.read(TOKEN_MAX).strip()
            if raw_auth:
                forms.append(raw_auth)
                for part in raw_auth.split(";"):
                    k, sep, v = part.partition("=")
                    if sep and k.strip() == "secret" and v.strip():
                        forms.append(v.strip())
        except OSError:
            pass
    for form in sorted((f for f in forms if f), key=len, reverse=True): text = text.replace(form, "<floor>")
    text = re.sub(r"https?://\S+", "<url>", text)
    text = re.sub(r"(?i)\b(sig|sv|se|sp|sas|token|access_token|secret|key|bearer)([=:\s]+)[^&\s]+", r"\1\2<hidden>", text)
    text = re.sub(r"\b(?![0-9a-f]{40}\b|[0-9a-f]{64}\b)[A-Za-z0-9_+/=-]{40,}\b", "<hidden>", text)
    return " ".join(re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", text).split())[:limit]

BRIEF_SKIP_HEADER = re.compile(
    r"^\s*(?:CANONICAL\s+ISSUE|ISSUE|REPO|BRANCH|BASE|WORKTREE|PLAN|CHECKPOINT|OVERDUE|ASK|DONE(?:\s+WHEN)?|ACCEPTANCE|STOP|NEXT|AUTH|AUTHORITY|VERIFY|NEEDS|ROLE|AGENT|REPORTS[_-]TO|FILES)\s*:",
    re.I,
)
BRIEF_TASK_HEADER = re.compile(r"^(?:GOAL|TASK|INTENT|SUMMARY|OBJECTIVE|SCOPE)\s*:\s*(.*)$", re.I)

def brief_summary(brief, fallback=""):
    raw = [l for l in str(brief or "").splitlines() if l.strip()]
    for line in raw[:15]:
        if not line[:1].isspace():
            m = BRIEF_TASK_HEADER.match(line)
            if m and m.group(1).strip(): return scrub(m.group(1).strip(), 120)
    for line in raw:
        s = line.strip()
        if not (BRIEF_SKIP_HEADER.match(s) or BRIEF_TASK_HEADER.match(s) or s.startswith("#")): return scrub(s, 120)
    return scrub(fallback or "", 120)

def _matches(entry, repo):
    entry, repo = entry.strip().lower(), repo.lower()
    if entry == "*": return True
    owner, _, name = repo.partition("/")
    e_owner, _, e_name = entry.partition("/")
    return bool(e_name) and e_owner == owner and e_name in ("*", name)

def route_repo(repo, config, env=None):
    """`floor` or `pod` for a repository. `CW_REMOTE_BACKEND=pod` is the rollback switch and wins; else `floor` when the backend is `floor` or the repository is in CW_FLOOR_REPOS; else `pod`. `config` is the switchboard's."""
    env = env_of() if env is None else env
    backend = (env.get("CW_REMOTE_BACKEND") or "").strip().lower()
    if backend == "pod": return "pod"
    if backend == "floor": return "floor"
    listed = [e for e in (env.get("CW_FLOOR_REPOS") or "").split(",") if e.strip()]
    return "floor" if isinstance(repo, str) and any(_matches(e, repo) for e in listed) else "pod"

def is_floor(record):
    """A record belongs to Floor by its own `backend`, never by the setting of the day."""
    return isinstance(record, dict) and record.get("backend") == "floor"

def is_exec_http(record):
    """True when a Floor record was launched through the generic `workspec.v1` transport (`http` or `queue`)."""
    return is_floor(record) and record.get("exec_transport") in ("http", "queue")

def require_legacy_floor_record(record, operation, name=None):
    """ONE shared guard: refuse legacy Floor operations on `exec_transport == 'http'` records."""
    if is_exec_http(record):
        who = name or (record.get("worker") if isinstance(record, dict) else "?")
        raise D["H"]["LaunchError"](
            "%s: %s is not supported yet for exec_transport=http (generic HTTP lifecycle endpoint not yet wired); the record is unchanged"
            % (who, operation)
        )

def floor_who():
    who = (env_of().get("CW_FLOOR_CALLER") or "fleet").strip()
    if not CALLER_RE.fullmatch(who): raise D["Refusal"]("CW_FLOOR_CALLER is not a caller id (a-z, 0-9, _ and -, up to 32); nothing was created")
    return who

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def _request(method, url, data=None, headers=(), missing_ok=False, max_bytes=RESPONSE_MAX):
    """(status, body bytes) of one request: no redirect followed, 30 s, the answer cut at `max_bytes`. An HTTP error is a FloorError (a 503 that names `art-...` is an UnavailableArtifactError); a 404 is returned as (404, b"") when `missing_ok`."""
    request = urllib.request.Request(url, data=data, method=method)
    for key, value in headers: request.add_header(key, value)
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=TIMEOUT_SECONDS) as answer:
            status, raw = answer.status, answer.read(max_bytes + 1)
    except urllib.error.HTTPError as err:
        if err.code == 404 and missing_ok: return 404, b""
        raw = err.read(RESPONSE_MAX + 1) if err.fp else b""
        found = re.search(r"\bart-[A-Za-z0-9]{1,40}\b", raw[:RESPONSE_MAX].decode("utf-8", "replace"))
        if err.code == 503 and found: raise UnavailableArtifactError(found.group(0)) from None
        if err.code == 409 and b"dedup_key_conflict" in raw[:512]: raise FloorError("dedup_key_conflict", 409) from None
        raise FloorError("Floor answered HTTP %d" % err.code, err.code) from None
    except (urllib.error.URLError, OSError, ValueError) as err:
        raise FloorError("Floor could not be reached (%s)" % scrub(type(err).__name__, 60)) from None
    if len(raw) > max_bytes: raise FloorError("Floor's answer is larger than %d bytes" % max_bytes)
    return status, raw

def _parse(raw):
    try: parsed = D["parse_bounded"](raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError): raise FloorError("Floor's answer is not JSON") from None
    if not isinstance(parsed, dict): raise FloorError("Floor's answer is not an object")
    return parsed
def _load_floor_status():
    for attempt in (1, 2):
        try:
            return __import__("fleetkit.floor.status", fromlist=["FINISHED_STATES", "repo_key"])
        except ImportError:
            root = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
            if attempt == 2 or root in sys.path:
                raise
            sys.path.insert(0, root)

_FLOOR_STATUS = _load_floor_status()
FINISHED_STATES = _FLOOR_STATUS.FINISHED_STATES
_shared_repo_key = _FLOOR_STATUS.repo_key

class HttpTransport:
    """The six calls of the Floor caller API over HTTP: a JSON body in, a bounded JSON answer out. Paths are under /v1/callers/<caller>/."""
    def __init__(self, base, token=None):
        self.base, self.token = base.rstrip("/"), token
    def _call(self, method, path, body=None):
        data = None if body is None else json.dumps(body, sort_keys=True).encode()
        headers = [("Accept", "application/json")] + ([("Content-Type", "application/json")] if data is not None else [])
        if self.token: headers.append(("Authorization", "Bearer " + self.token))
        return _parse(_request(method, self.base + path, data, headers)[1])
    def _root(self, caller):
        return "/v1/callers/" + urllib.parse.quote(caller, safe="")
    def submit(self, caller, cmd_id, **fields):
        return self._call("POST", self._root(caller) + "/submissions", dict(fields, cmd_id=cmd_id))
    def message(self, caller, work_id, cmd_id, seq, text):
        return self._call("POST", "%s/works/%s/messages" % (self._root(caller), urllib.parse.quote(work_id, safe="")), {"cmd_id": cmd_id, "seq": seq, "text": text})
    def act(self, caller, work_id, op, cmd_id, seq):
        return self._call("POST", "%s/works/%s/%s" % (self._root(caller), urllib.parse.quote(work_id, safe=""), op), {"cmd_id": cmd_id, "seq": seq})
    def cancel(self, caller, work_id, cmd_id, seq):
        return self._call("POST", "%s/works/%s/cancel" % (self._root(caller), urllib.parse.quote(work_id, safe="")), {"cmd_id": cmd_id, "seq": seq})
    def observe(self, caller, work_id):
        return self._call("GET", "%s/works/%s" % (self._root(caller), urllib.parse.quote(work_id, safe="")))
    def result(self, caller, work_id):
        return self._call("GET", "%s/works/%s/result" % (self._root(caller), urllib.parse.quote(work_id, safe="")))

def rfc3339(moment=None):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() if moment is None else moment))

_STORAGE_TOKEN_PROVIDER = None
_AZURE_QUEUE_HOST_RE = re.compile(r"^[a-z0-9]{3,24}\.queue\.core\.windows\.net$")
_AZURE_BLOB_HOST_RE = re.compile(r"^[a-z0-9]{3,24}\.blob\.core\.windows\.net$")
FLOOR_WATCH_HEALTH_FILE = "floor-watch-health.json"
FLOOR_WATCH_UNREADABLE_GRACE_S = 900   # 15 minutes


def _launchd_safe_runner(argv, **kwargs):
    env = dict(kwargs.get("env") or os.environ)
    cur = env.get("PATH") or ""
    extra = [p for p in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin") if p not in cur.split(":")]
    if extra:
        env["PATH"] = (cur + ":" if cur else "") + ":".join(extra)
    kwargs["env"] = env
    return subprocess.run(argv, **kwargs)


def _storage_token_provider(env=None):
    global _STORAGE_TOKEN_PROVIDER
    if _STORAGE_TOKEN_PROVIDER is None:
        from fleetkit.exec_client.queue_transport import default_azure_storage_token_provider
        cfg_dir = ((env or env_of()).get("CW_AZURE_CONFIG_DIR") or "").strip() or None
        _STORAGE_TOKEN_PROVIDER = default_azure_storage_token_provider(
            azure_config_dir=cfg_dir,
            runner=_launchd_safe_runner,
        )
    return _STORAGE_TOKEN_PROVIDER


def _storage_account_of(url, kind):
    """Validate Azure Queue/Blob URL (`https`, port 443, `*.queue|blob.core.windows.net`, no query/fragment/creds)
    and return the lowercase storage account name, or raise Refusal."""
    try:
        parts = urllib.parse.urlsplit(str(url or "").strip())
        port = parts.port
    except ValueError:
        raise D["Refusal"]("Floor %s URL is not a valid URL; nothing was sent" % kind) from None
    if parts.scheme != "https" or port not in (None, 443) or parts.username or parts.password or parts.query or parts.fragment:
        raise D["Refusal"]("Floor %s URL must be https port 443 with no query, fragment or credentials; nothing was sent" % kind)
    host = (parts.hostname or "").lower()
    rx = _AZURE_QUEUE_HOST_RE if kind == "queue" else _AZURE_BLOB_HOST_RE
    if not rx.fullmatch(host):
        raise D["Refusal"]("Floor %s host is not a pinned Azure %s endpoint; nothing was sent" % (kind, kind))
    return host.split(".", 1)[0]


def _sas_expired(sas, now=None):
    if not sas:
        return True
    try:
        se_vals = urllib.parse.parse_qs(sas.lstrip("?")).get("se") or []
        if not se_vals:
            return False
        se = se_vals[0].strip()
        if se.endswith("Z"):
            se = se[:-1] + "+00:00"
        exp = datetime.datetime.fromisoformat(se).timestamp()
        return (time.time() if now is None else float(now)) >= exp
    except (ValueError, TypeError):
        return False


class QueueBlobTransport:
    """Floor's Queue + Blob v1 wire format. Supports SAS auth (legacy, unchanged when valid) and Azure AD Bearer auth (`token_provider`, with single 403 retry via `fallback_token_provider`, never looping)."""
    def __init__(self, queue_url, queue_sas, blob_url, blob_sas, *, token_provider=None, fallback_token_provider=None):
        self.queue, self.queue_sas, self.blob, self.blob_sas = queue_url.rstrip("/"), (queue_sas or "").lstrip("?"), blob_url.rstrip("/"), (blob_sas or "").lstrip("?")
        self.token_provider = token_provider
        self.fallback_token_provider = fallback_token_provider
        self._fallback_tried = False
    @staticmethod
    def _url(base, path, sas):
        return base + path + ("?" + sas if sas else "")
    def _bearer_headers(self, provider):
        try:
            tok = str(provider())
        except Exception as err:
            raise FloorError("Azure storage sign-in unavailable (%s)" % scrub(type(err).__name__, 40)) from None
        return [("Authorization", "Bearer " + tok), ("x-ms-version", "2020-10-02")]
    def _call_storage(self, method, base, path, sas, data, headers, missing_ok=False, max_bytes=RESPONSE_MAX):
        if self.token_provider is not None:
            return _request(method, self._url(base, path, ""), data, list(headers) + self._bearer_headers(self.token_provider), missing_ok=missing_ok, max_bytes=max_bytes)
        try:
            return _request(method, self._url(base, path, sas), data, list(headers), missing_ok=missing_ok, max_bytes=max_bytes)
        except FloorError as err:
            if err.status == 403 and self.fallback_token_provider is not None and not self._fallback_tried:
                self._fallback_tried = True
                res = _request(method, self._url(base, path, ""), data, list(headers) + self._bearer_headers(self.fallback_token_provider), missing_ok=missing_ok, max_bytes=max_bytes)
                self.token_provider = self.fallback_token_provider
                return res
            raise
    def _enqueue(self, command, payload=None):
        """Send `command` (a dict); `payload` holds the large fields (brief or text), which go in the message or, when it would be over 60 KiB, in a blob."""
        full = dict(command, **(payload or {}))
        text = base64.b64encode(json.dumps(full, sort_keys=True).encode("utf-8")).decode("ascii")
        if payload and len(text) > PAYLOAD_LIMIT:
            path = "payload/%s.json" % command["cmd_id"]
            blob = json.dumps(dict({"env": {}}, **payload), sort_keys=True).encode("utf-8")
            self._call_storage("PUT", self.blob, "/" + path, self.blob_sas, blob, [("x-ms-blob-type", "BlockBlob"), ("Content-Type", "application/json")])
            text = base64.b64encode(json.dumps(dict(command, payload=path), sort_keys=True).encode("utf-8")).decode("ascii")
        body = ("<QueueMessage><MessageText>%s</MessageText></QueueMessage>" % text).encode("ascii")
        self._call_storage("POST", self.queue, "/messages", self.queue_sas, body, [("Content-Type", "application/xml")])
    def _command(self, op, cmd_id, session_id, seq, **more):
        return dict({"v": 1, "cmd_id": cmd_id, "op": op, "session_id": session_id, "seq": int(seq), "at": rfc3339()}, **more)
    def _state(self):
        state = _parse(self._call_storage("GET", self.blob, "/state.json", self.blob_sas, None, [("Accept", "application/json")], max_bytes=STATE_RESPONSE_MAX)[1])
        sessions, acks = state.get("sessions"), state.get("acks")
        v = state.get("v")
        if (v is not None and v != 1) or not isinstance(sessions, dict):
            raise FloorError("the published state is not v1 (v=%r)" % (v,))
        state["floor_seq"] = state.get("seq", state.get("state_seq"))
        state["acks"] = acks if isinstance(acks, dict) else {}
        return state
    def _blob(self, session_id):
        status, raw = self._call_storage("GET", self.blob, "/msg/%s.json" % urllib.parse.quote(session_id, safe=""), self.blob_sas, None, [("Accept", "application/json")], missing_ok=True)
        return {} if status == 404 else _parse(raw)
    def submit(self, caller, cmd_id, session_id=None, repo=None, ref=None, brief="", mode=None, env=None, priority_class=None, preview=False, project_id=None, reports_to=None, **ignored):
        pid = floor_project_id(project_id=project_id)
        pclass = priority_class or "production"
        extras = {"class": pclass, "priority_class": pclass} if pclass != "production" else {}
        if reports_to:
            extras["reports_to"] = reports_to
        command = self._command("launch", cmd_id, session_id, 1, repo="https://github.com/%s.git" % repo, ref=ref or "main", project_id=pid, **({"mode": mode} if mode else {}), **extras, **({"preview": True} if preview else {}))
        self._enqueue(command, dict({"brief": brief, "project_id": pid}, **({"env": env} if env else {})))
        return {"work_id": session_id, "session_id": session_id, "seq": 1}
    def message(self, caller, work_id, cmd_id, seq, text):
        self._enqueue(self._command("send", cmd_id, work_id, seq), {"text": text})
        return {"id": cmd_id, "seq": int(seq)}
    def act(self, caller, work_id, op, cmd_id, seq):
        self._enqueue(self._command(op, cmd_id, work_id, seq))
        return {"id": cmd_id, "seq": int(seq)}
    def cancel(self, caller, work_id, cmd_id, seq):
        self._enqueue(self._command("retire", cmd_id, work_id, seq))
        try: state = self._state()
        except FloorError: return {"cancelled": True, "reserved": True}   # sent, not yet seen applied: custody is not confirmed
        ack = state["acks"].get(cmd_id)
        if isinstance(ack, str) and ack.startswith("rejected"): raise FloorError("Floor rejected the retire (%s)" % scrub(ack, 80))
        finished = (state["sessions"].get(work_id) or {}).get("state") in FINISHED_STATES
        return {"cancelled": True, "reserved": not finished}
    def observe(self, caller, work_id):
        state = self._state()
        found = state["sessions"].get(work_id)
        found = found if isinstance(found, dict) else {}
        blob = self._blob(work_id)
        text = blob.get("text") if isinstance(blob.get("text"), str) else ""
        return {"manifest": blob.get("manifest"), "log_tail": blob.get("log_tail"), "findings": blob.get("findings"), "state": found.get("state", "queued"), "busy": bool(found.get("busy")), "landed_sha": found.get("landed_sha"), "rounds": found.get("rounds", 0),
                "error": found.get("error"), "last_update": found.get("last_update"), "messages": [{"role": "assistant", "text": text}] if text else []}
    def result(self, caller, work_id):
        seen = self.observe(caller, work_id)
        return {"state": seen["state"], "landed_sha": seen["landed_sha"], "error": seen["error"], "manifest": seen["manifest"], "log_tail": seen["log_tail"], "findings": seen.get("findings")}

def _private_file(setting):
    path = (env_of().get(setting) or "").strip()
    if not path: return None
    try:
        found = os.lstat(path)
        if not stat.S_ISREG(found.st_mode) or found.st_uid != os.getuid() or found.st_mode & 0o077:
            raise D["Refusal"]("%s is not a regular 0600 file of the user's own; nothing was called" % setting)
        with open(path) as handle:
            return handle.read(TOKEN_MAX + 1).strip() or None
    except OSError:
        raise D["Refusal"]("%s cannot be read; nothing was called" % setting) from None

def _token():
    return _private_file("CW_FLOOR_TOKEN_FILE")

def _sas(val_key, file_key):
    val = (env_of().get(val_key) or "").strip()
    return val if val else _private_file(file_key)

def _base_problem(value):
    """Why a queue or blob URL (it may carry a path, the queue name) is refused, or None: the host part is judged as an endpoint is, and no query, fragment or credentials."""
    try:
        parts = urllib.parse.urlsplit(value)
        parts.port
    except ValueError:
        return "not a URL"
    if parts.query or parts.fragment: return "it must not carry a query or fragment (the SAS is a separate setting)"
    return D["endpoint_problem"]("%s://%s" % (parts.scheme, parts.netloc))

def transport(queue_url=None, blob_url=None):
    """The transport: the test seam, else an HTTP/queue client (optionally targeting `queue_url` / `blob_url` for a Caretaker's own queue)."""
    if TRANSPORT is not None:
        if queue_url and callable(getattr(TRANSPORT, "for_queue", None)):
            return TRANSPORT.for_queue(queue_url)
        return TRANSPORT
    D["use_settings"]()
    env = env_of()
    default_q = (env.get("CW_FLOOR_QUEUE_URL") or "").strip()
    default_b = (env.get("CW_FLOOR_BLOB_URL") or "").strip()
    queue = (str(queue_url or "").strip()) or default_q
    blob = (str(blob_url or "").strip()) or default_b
    mode = "queue" if (queue_url or blob_url) else ((env.get("CW_FLOOR_TRANSPORT") or "").strip().lower() or ("queue" if queue and blob else "http"))
    if mode not in ("queue", "http"): raise D["Refusal"]("CW_FLOOR_TRANSPORT is not queue or http; nothing was created")
    if mode == "queue":
        if not queue or not blob:
            raise D["Refusal"]("the queue transport needs CW_FLOOR_QUEUE_URL and CW_FLOOR_BLOB_URL in the private settings; nothing was created")
        for value in (queue, blob):
            problem = _base_problem(value)
            if problem: raise D["Refusal"]("a Floor queue or blob URL is refused: %s; nothing was created" % problem)
        q_sas = _sas("CW_FLOOR_QUEUE_SAS", "CW_FLOOR_QUEUE_SAS_FILE")
        b_sas = _sas("CW_FLOOR_BLOB_SAS", "CW_FLOOR_BLOB_SAS_FILE")
        custom_target = bool((queue_url and queue != default_q) or (blob_url and blob != default_b))
        use_aad = custom_target or (not q_sas) or (not b_sas) or _sas_expired(q_sas) or _sas_expired(b_sas)
        if use_aad or custom_target:
            # Pin both queue and blob URLs to Azure Storage HTTPS:443 AND the configured storage account (never a foreign host/account).
            q_acct = _storage_account_of(queue, "queue")
            b_acct = _storage_account_of(blob, "blob")
            cfg_acct = None
            if default_q:
                try:
                    cfg_acct = _storage_account_of(default_q, "queue")
                except Exception:
                    cfg_acct = None
            if cfg_acct is None and default_b:
                try:
                    cfg_acct = _storage_account_of(default_b, "blob")
                except Exception:
                    cfg_acct = None
            if custom_target and cfg_acct is None:
                raise D["Refusal"]("Floor custom queue/blob URL requires a configured storage account; nothing was sent")
            if cfg_acct is not None and (q_acct != cfg_acct or b_acct != cfg_acct):
                raise D["Refusal"]("Floor queue/blob URL must match the configured storage account; nothing was sent")
            if q_acct != b_acct:
                raise D["Refusal"]("Floor queue and blob URLs must belong to the same storage account; nothing was sent")
            return QueueBlobTransport(queue, "", blob, "", token_provider=_storage_token_provider(env))
        # Valid SAS on configured default URLs: unchanged, with single-retry Entra fallback only on 403.
        fallback_tp = None
        try:
            if _storage_account_of(queue, "queue") == _storage_account_of(blob, "blob"):
                fallback_tp = _storage_token_provider(env)
        except Exception:
            fallback_tp = None
        return QueueBlobTransport(queue, q_sas, blob, b_sas, fallback_token_provider=fallback_tp)
    url = (env.get("CW_FLOOR_URL") or "").strip()
    if not url: raise D["Refusal"]("a repository routes to Floor but CW_FLOOR_URL is not set in the private settings; nothing was created")
    problem = D["endpoint_problem"](url)
    if problem: raise D["Refusal"]("CW_FLOOR_URL is refused: %s; nothing was created" % problem)
    return HttpTransport(url, _token())

def _call(function, *args, **kwargs):
    """One call of the transport; a failure is a CloudError whose text holds no URL, host or token."""
    try: return function(*args, **kwargs)
    except UnavailableArtifactError: raise
    except FloorError as err:
        raise D["CloudError"]("Floor: %s" % scrub(err)) from None
    except (OSError, ValueError, KeyError, TypeError) as err:
        raise D["CloudError"]("Floor: %s" % scrub("the call failed (%s)" % type(err).__name__)) from None

def verify_enabled(env=None):
    """True when Floor's verify workflows are on (CW_FLOOR_VERIFY_ENABLED is `1` or `true`)."""
    return ((env_of() if env is None else env).get("CW_FLOOR_VERIFY_ENABLED") or "").strip().lower() in ("1", "true", "yes")

def agents_enabled(env=None):
    """True when the Cloud Agents profiles are on (CW_FLOOR_AGENTS_ENABLED is `1`, `true` or `yes`)."""
    return ((env_of() if env is None else env).get("CW_FLOOR_AGENTS_ENABLED") or "").strip().lower() in ("1", "true", "yes")

def generic_roles_enabled(env=None):
    """True when FleetKit generic role-to-WorkSpec v1 translation is on (CW_FLOOR_GENERIC_ROLES is `1`, `true` or `yes`)."""
    return ((env_of() if env is None else env).get("CW_FLOOR_GENERIC_ROLES") or "").strip().lower() in ("1", "true", "yes")

def exec_http_enabled(env=None):
    """True when opt-in generic execution HTTP transport mode is on (CW_FLOOR_EXEC_HTTP is `1`, `true` or `yes`). Off by default."""
    return ((env_of() if env is None else env).get("CW_FLOOR_EXEC_HTTP") or "").strip().lower() in ("1", "true", "yes")

def exec_queue_enabled(env=None):
    """True when opt-in generic execution Queue+Blob transport mode is on (CW_FLOOR_EXEC_QUEUE is `1`, `true` or `yes`). Off by default."""
    return ((env_of() if env is None else env).get("CW_FLOOR_EXEC_QUEUE") or "").strip().lower() in ("1", "true", "yes")

def exec_transport_mode(env=None):
    """Return 'queue', 'http', or 'legacy'; refuse when both CW_FLOOR_EXEC_HTTP and CW_FLOOR_EXEC_QUEUE are enabled."""
    from fleetkit.exec_client.floor_adapter import resolve_exec_transport_mode
    from fleetkit.exec_client.http_transport import TransportError
    try:
        return resolve_exec_transport_mode(env_of() if env is None else env)
    except TransportError as err:
        raise D["Refusal"]("refused: %s; nothing was sent" % scrub(err, 160)) from None

def translate_floor_workspec(args, brief, repo, *rest, **kwargs):
    """Translate a FleetKit role launch into `(workspec.v1, workspec.envelope.v1)` via `fleetkit.exec_client`."""
    from fleetkit.exec_client import CodecError, RoleCatalogError
    from fleetkit.exec_client.floor_adapter import translate_floor_workspec as _translate
    try: return _translate(args, brief, repo, *rest, **kwargs)
    except (RoleCatalogError, CodecError) as err:
        raise D["Refusal"]("refused: generic role translation failed (%s); nothing was created" % err.code) from None

def _read_private_token_file(path, setting):
    try:
        found = os.lstat(path)
        if not stat.S_ISREG(found.st_mode) or found.st_uid != os.getuid() or found.st_mode & 0o077:
            raise D["Refusal"]("%s is not a regular 0600 file of the user's own; nothing was sent" % setting)
        with open(path, encoding="utf-8") as handle:
            val = handle.read(TOKEN_MAX + 1).strip()
        if not val or len(val) > TOKEN_MAX:
            raise D["Refusal"]("%s is empty or oversized; nothing was sent" % setting)
        return val
    except OSError:
        raise D["Refusal"]("%s cannot be read; nothing was sent" % setting) from None

def _extract_switchboard_secret(raw):
    if ";" in raw or raw.startswith("secret="):
        for part in raw.split(";"):
            k, sep, v = part.partition("=")
            if sep and k.strip() == "secret" and v.strip():
                return v.strip()
        raise D["Refusal"]("CW_SWITCHBOARD_AUTH_FILE contains no secret field; nothing was sent")
    return raw

def _exec_http_token_and_scheme(env=None):
    """Return `(token_provider, auth_scheme)` strictly from existing configured private token files."""
    source = env_of() if env is None else env
    explicit_scheme = (source.get("CW_FLOOR_EXEC_AUTH_SCHEME") or "").strip().lower()
    if explicit_scheme and explicit_scheme not in ("bearer", "switchboard"):
        raise D["Refusal"]("CW_FLOOR_EXEC_AUTH_SCHEME must be bearer or switchboard; nothing was sent")
    token_path = (source.get("CW_FLOOR_TOKEN_FILE") or "").strip()
    if token_path:
        _read_private_token_file(token_path, "CW_FLOOR_TOKEN_FILE")   # validate eagerly before sending
        return (lambda p=token_path: _read_private_token_file(p, "CW_FLOOR_TOKEN_FILE")), (explicit_scheme or "bearer")
    auth_path = (source.get("CW_SWITCHBOARD_AUTH_FILE") or "").strip()
    if not auth_path:
        try:
            auth_path = (switchboard_relay_config(source).get("auth_file") or "").strip()
        except FloorError:
            auth_path = ""
    if auth_path:
        _extract_switchboard_secret(_read_private_token_file(auth_path, "CW_SWITCHBOARD_AUTH_FILE"))
        return (lambda p=auth_path: _extract_switchboard_secret(_read_private_token_file(p, "CW_SWITCHBOARD_AUTH_FILE"))), (explicit_scheme or "switchboard")
    raise D["Refusal"]("CW_FLOOR_TOKEN_FILE is not set in the private settings; nothing was sent")

def _verify_exec_kernel(binary=None, expected_sha256=None, require_pin=None):
    """Verify the compiled Lean `fleet-generic-exec-kernel` exists, matches any pin, and answers RPC before sending anything."""
    from fleetkit.core.kernel_client import KernelError
    from fleetkit.exec_client.kernel import decide_admission_step, resolve_exec_kernel_bin, current_exec_kernel_context
    context = current_exec_kernel_context()
    if context is not None:
        binary = binary or context.binary
        expected_sha256 = expected_sha256 or context.sha256
        require_pin = "1"
    try:
        if require_pin is not None and str(require_pin).strip().lower() in ("1", "true", "yes"):
            eff_sha = (expected_sha256 or os.environ.get("FLEET_EXEC_KERNEL_SHA256") or "").strip()
            if not eff_sha:
                raise KernelError("FLEET_EXEC_KERNEL_REQUIRE_PIN=1 requires FLEET_EXEC_KERNEL_SHA256 to be set")
        resolved = resolve_exec_kernel_bin(binary=binary, expected_sha256=expected_sha256)
        probe_sha = "0" * 64
        dec = decide_admission_step(
            {
                "state": "not_submitted",
                "stored_spec_sha256": probe_sha,
                "stored_work_id": "",
                "event": "submit_retry",
                "incoming_spec_sha256": probe_sha,
            },
            binary=resolved,
            expected_sha256=expected_sha256,
        )
        if dec.get("action") != "allow_initial_submit":
            raise KernelError("generic exec kernel probe returned unexpected decision")
        return resolved
    except KernelError as err:
        raise D["Refusal"]("refused: generic execution kernel unavailable (%s); nothing was sent" % scrub(err, 120)) from None
AGENT_MODES = ("research-assistant", "orchestrator", "caretaker")
COMMISSION_FACTS_PROVIDER = None   # test-only trusted module dependency (None in production; never set via CLI or env)

# The one production table for complete approved-order membership. It drives creation,
# canonical hashing, exact cache comparison order, and bounded record validation.
_APPROVED_ORDER_FIELDS = (
    "delegated_child_inputs",
    "launch_control",
    "source_binding",
    "role_grant",
    "environment_grant",
    "canonical_spec",
    "approved_commission_request",
)


def _raw_caller_fingerprint(repo, branch, base, role_name, brief, preview, hard_s, *, issue=None, reports_to="", deliver_bundle=False):
    """SHA-256 fast negative-path hint; never positive proof of an existing launch identity."""
    payload = {
        "repo": str(repo or ""),
        "branch": str(branch or ""),
        "base": str(base or ""),
        "role": str(role_name or ""),
        "brief_sha256": hashlib.sha256(str(brief or "").encode("utf-8")).hexdigest(),
        "preview": bool(preview),
        "hard_s": int(hard_s),
        "issue": None if issue is None else int(issue),
        "reports_to": str(reports_to or ""),
    }
    if deliver_bundle:
        payload["deliver_bundle"] = True
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _canonical_spec_order(spec):
    """Copy the complete semantic WorkSpec order, excluding only operation_id as canonical_spec_sha256 does."""
    if not isinstance(spec, dict):
        return {}
    return json.loads(json.dumps({k: v for k, v in spec.items() if k != "operation_id"}, sort_keys=True, separators=(",", ":"), ensure_ascii=False))


def _canonical_delegated_inputs(args):
    """Preserve every explicit delegated-child choice, normalizing role/destination sets canonically."""
    def _set_value(name):
        raw = getattr(args, name, None)
        return None if raw is None else sorted(str(value) for value in raw)
    max_children = getattr(args, "max_children", None)
    return {
        "child_landing_destinations": _set_value("child_landing_destinations"),
        "child_delegatable_roles": _set_value("child_delegatable_roles"),
        "no_child_landing": bool(getattr(args, "no_child_landing", False)),
        "max_children": max_children,
    }


def _approved_order(
    args, spec, role_name, role_definition, source_binding, *, priority_class,
    exec_mode, approved_commission_request=None,
):
    """Build the one canonical, complete launch-order identity used for save and exact replay comparison."""
    role_grant = json.loads(json.dumps(role_definition, sort_keys=True, separators=(",", ":"), ensure_ascii=False))
    # Descriptions are explanatory catalog prose, not delegated authority or a grant dimension.
    role_grant.pop("description", None)
    target_env, target_tenant = _resolve_target_floor_env_and_tenant(env_of())
    delegation_supported = (env_of().get("CW_FLOOR_DELEGATION_SUPPORTED") or "").strip().lower() in ("1", "true", "yes")
    members = {
        "delegated_child_inputs": _canonical_delegated_inputs(args),
        "canonical_spec": _canonical_spec_order(spec),
        "role_grant": role_grant,
        "environment_grant": {
            "environment": target_env,
            "tenant_id": target_tenant,
            "delegation_supported": delegation_supported,
        },
        "source_binding": json.loads(json.dumps(source_binding or {}, sort_keys=True, separators=(",", ":"))),
        "launch_control": {
            "role_name": str(role_name or ""),
            "agent": str(getattr(args, "agent", None) or ""),
            "priority_class": str(priority_class or ""),
            "exec_mode": str(exec_mode or ""),
            "deliver_bundle": bool(getattr(args, "deliver_bundle", False)),
            "shape": str(getattr(args, "shape", None) or ""),
            "idle": str(getattr(args, "idle", None) or ""),
            "preview": bool(getattr(args, "preview", False)),
            "objective_check_cmd": str(getattr(args, "objective_check_cmd", None) or ""),
            "objective_check_files": list(getattr(args, "objective_check_files", None) or ()),
            "objective_check_timeout": int(getattr(args, "objective_check_timeout", 0) or 0),
            "objective_check_red_evidence": str(getattr(args, "objective_check_red_evidence", None) or ""),
        },
        "approved_commission_request": json.loads(json.dumps(
            approved_commission_request, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )) if isinstance(approved_commission_request, dict) else None,
    }
    return {field: members[field] for field in _APPROVED_ORDER_FIELDS}


def _canonical_order_member_sha256(value):
    encoded = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _approved_order_sha256_map(approved_order):
    """Hash every and only every required top-level approved-order member."""
    if not isinstance(approved_order, dict):
        raise ValueError("approved order is not an object")
    missing = [field for field in _APPROVED_ORDER_FIELDS if field not in approved_order]
    extra = sorted(set(approved_order) - set(_APPROVED_ORDER_FIELDS))
    if missing or extra:
        raise ValueError("approved order members are incomplete")
    return {
        field: _canonical_order_member_sha256(approved_order[field])
        for field in _APPROVED_ORDER_FIELDS
    }


def _approved_order_digest_refusal(idem_key, field):
    raise D["Refusal"](
        "refused: launch inputs changed for existing submission key %s (field=%s; spec_digest_mismatch); nothing was sent"
        % (idem_key, field)
    )


def _validated_approved_order_sha256_map(saved_digests, idem_key):
    """Refuse missing, extra, or malformed bounded record proof, naming its top-level field."""
    if not isinstance(saved_digests, dict):
        return _approved_order_digest_refusal(idem_key, _APPROVED_ORDER_FIELDS[0])
    for field in _APPROVED_ORDER_FIELDS:
        value = saved_digests.get(field)
        if field not in saved_digests or not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
            return _approved_order_digest_refusal(idem_key, field)
    extra = sorted(set(saved_digests) - set(_APPROVED_ORDER_FIELDS))
    if extra:
        return _approved_order_digest_refusal(idem_key, extra[0])
    return dict(saved_digests)


def _require_same_approved_order_digests(saved_digests, candidate_order, idem_key):
    """Compare the bounded record proof field-by-field without accepting a subset fingerprint."""
    actual = _validated_approved_order_sha256_map(saved_digests, idem_key)
    try:
        expected = _approved_order_sha256_map(candidate_order)
    except (TypeError, ValueError):
        return _approved_order_digest_refusal(idem_key, "canonical_spec")
    for field in _APPROVED_ORDER_FIELDS:
        if actual[field] != expected[field]:
            return _approved_order_digest_refusal(idem_key, field)


def _first_order_difference(saved, candidate, path=""):
    """Return the exact first field/index/member whose saved and candidate values differ."""
    if isinstance(saved, dict) and isinstance(candidate, dict):
        saved_keys = set(saved)
        candidate_keys = set(candidate)
        preferred = _APPROVED_ORDER_FIELDS if not path else ()
        ordered = [key for key in preferred if key in saved_keys or key in candidate_keys]
        ordered.extend(sorted((saved_keys | candidate_keys) - set(ordered)))
        for key in ordered:
            nxt = "%s.%s" % (path, key) if path else str(key)
            if key not in saved or key not in candidate:
                return nxt
            found = _first_order_difference(saved[key], candidate[key], nxt)
            if found:
                return found
        return ""
    if isinstance(saved, list) and isinstance(candidate, list):
        for index in range(max(len(saved), len(candidate))):
            nxt = "%s[%d]" % (path, index)
            if index >= len(saved) or index >= len(candidate):
                return nxt
            found = _first_order_difference(saved[index], candidate[index], nxt)
            if found:
                return found
        return ""
    return "" if saved == candidate and type(saved) is type(candidate) else path


def _require_same_approved_order(saved_order, candidate_order, idem_key):
    """Refuse an existing launch unless its exact saved complete order equals the current candidate."""
    if not isinstance(saved_order, dict):
        raise D["Refusal"](
            "refused: launch inputs changed for existing submission key %s (field=approved_order; spec_digest_mismatch); nothing was sent"
            % idem_key
        )
    field = _first_order_difference(saved_order, candidate_order)
    if field:
        raise D["Refusal"](
            "refused: launch inputs changed for existing submission key %s (field=%s; spec_digest_mismatch); nothing was sent"
            % (idem_key, field)
        )


def _build_commission_check_params(spec, raw_facts, now_epoch_s):
    """Combine exact candidate `workspec.v1` contract fields with injected raw governance observations (no precomputed booleans)."""
    auth = spec.get("authority") if isinstance(spec.get("authority"), dict) else {}
    target = spec.get("target") if isinstance(spec.get("target"), dict) else {}
    deleg = auth.get("delegation") if isinstance(auth.get("delegation"), dict) else {}
    deleg_enabled = bool(deleg.get("allowed", False))
    deleg_supported = bool(raw_facts.get("delegation_supported", False))
    return {
        "authenticated_principal_id": str(raw_facts.get("authenticated_principal_id") or ""),
        "approver_id": str(raw_facts.get("approver_id") or ""),
        "author_id": str(raw_facts.get("author_id") or ""),
        "assessor_id": str(raw_facts.get("assessor_id") or ""),
        "approval_id": str(raw_facts.get("approval_id") or ""),
        "assessment_id": str(raw_facts.get("assessment_id") or ""),
        "approved_assessment_id": str(raw_facts.get("approved_assessment_id") or ""),
        "approval_revoked": bool(raw_facts.get("approval_revoked", False)),
        "approval_expires_epoch_s": int(raw_facts.get("approval_expires_epoch_s") or 0),
        "now_epoch_s": int(now_epoch_s),
        "assessment_verdict": str(raw_facts.get("assessment_verdict") or "fail"),
        "requested_deliverable_rev": str(raw_facts.get("requested_deliverable_rev") or ""),
        "approved_deliverable_rev": str(raw_facts.get("approved_deliverable_rev") or ""),
        "assessed_deliverable_rev": str(raw_facts.get("assessed_deliverable_rev") or ""),
        "requested_plan_rev": str(raw_facts.get("requested_plan_rev") or ""),
        "approved_plan_rev": str(raw_facts.get("approved_plan_rev") or ""),
        "assessed_plan_rev": str(raw_facts.get("assessed_plan_rev") or ""),
        "requested_criteria_rev": str(raw_facts.get("requested_criteria_rev") or ""),
        "approved_criteria_rev": str(raw_facts.get("approved_criteria_rev") or ""),
        "assessed_criteria_rev": str(raw_facts.get("assessed_criteria_rev") or ""),
        "deliverable_kind": str(raw_facts.get("deliverable_kind") or ""),
        "repo_landing_available": bool(raw_facts.get("repo_landing_available", False)),
        "effect_class": str(auth.get("effect_class") or ""),
        "repo_access": str(auth.get("repo_access") or ""),
        "landing_policy": str(auth.get("landing_policy") or "none"),
        "proof_requirement": str(spec.get("proof_requirement") or ""),
        "delegation_enabled": deleg_enabled,
        "delegation_supported": deleg_supported,
        "selected_branch": str(target.get("branch") or ""),
        "selected_landing_destination": str(target.get("landing_destination") or ""),
    }

def _build_mandate_commission_request(spec, raw_facts, captured_source, now_epoch_s, repo):
    """Build the exact approved mandate request member from trusted current observations."""
    mandate_facts = raw_facts.get("mandate")
    mf = mandate_facts if isinstance(mandate_facts, dict) else {}
    target_env, target_tenant = _resolve_target_floor_env_and_tenant(env_of())
    auth = spec.get("authority") if isinstance(spec.get("authority"), dict) else {}
    target = spec.get("target") if isinstance(spec.get("target"), dict) else {}
    deleg = auth.get("delegation") if isinstance(auth.get("delegation"), dict) else {}
    limits = spec.get("limits") if isinstance(spec.get("limits"), dict) else {}
    brief_obj = spec.get("brief")
    brief_bytes = (
        int(brief_obj.get("bytes") or 0)
        if isinstance(brief_obj, dict)
        else len(str(brief_obj or "").encode("utf-8"))
    )
    params = {
        "lookup": str(mf.get("lookup") or "absent"),
        "events": list(mf.get("events") or []),
        "mandate_id": str(mf.get("mandate_id") or ""),
        "grant_version": int(mf.get("grant_version") or 0),
        "commissioner_id": str(mf.get("commissioner_id") or ""),
        "mode_chooser_id": str(mf.get("mode_chooser_id") or ""),
        "action_held": bool(mf.get("action_held", False)),
        "requested_goal_rev": str(mf.get("requested_goal_rev") or ""),
        "requested_source_repo": captured_source["source_repo"],
        "requested_source_issue": captured_source["source_issue"],
        "requested_source_body_sha256": captured_source["source_body_sha256"],
        "requested_snapshot_sha256": captured_source["snapshot_sha256"],
        "requested_tenant_id": target_tenant,
        "requested_environment": target_env,
        "requested_repo": str(target.get("repo") or repo or ""),
        "requested_source_ref": str(target.get("ref") or ""),
        "requested_preview_access": str(auth.get("preview_access") or "none"),
        "requested_egress_profile": str(auth.get("egress_profile") or "standard"),
        "requested_github_api_access": str(auth.get("github_api_access") or "none"),
        "requested_deadline_epoch_s": int(limits.get("deadline_epoch_s") or 0),
        "requested_timeout_seconds": int(limits.get("timeout_seconds") or 0),
        "requested_seats": int(limits.get("max_seats") or 1),
        "requested_brief_bytes": brief_bytes,
        "requested_deleg_depth": int(deleg.get("max_depth") or 0),
        "requested_deleg_children": int(deleg.get("max_children") or 0),
        "base": _build_commission_check_params(spec, raw_facts, int(now_epoch_s)),
    }
    if isinstance(deleg.get("child_ceiling"), dict):
        params["child_ceiling"] = dict(deleg["child_ceiling"])
    return json.loads(json.dumps(params, sort_keys=True, separators=(",", ":"), ensure_ascii=False))


def _role_skips_land(role):
    """True when a role writes to the repository without gated landing (`main_gated`/`branch_gated` + `landed_commit`)."""
    auth = (role or {}).get("authority") if isinstance(role, dict) else {}
    if not isinstance(auth, dict):
        return False
    writes_repo = auth.get("repo_access") == "write" or auth.get("effect_class") in ("workspace_write", "land_gated")
    if not writes_repo:
        return False
    policy = str(auth.get("landing_policy") or "none")
    proof = str((role or {}).get("proof_requirement") or "")
    return policy not in ("main_gated", "branch_gated") or proof != "landed_commit"


def _bundle_delivery_allowed(args, role_name, role):
    """Admit only the shipped, exact `bundle-coder` catalog entry as the explicit no-Land exception."""
    if not bool(getattr(args, "deliver_bundle", False)) or str(role_name or "") != "bundle-coder" or not isinstance(role, dict):
        return False
    from fleetkit.exec_client import RoleCatalogError, resolve_role
    try:
        canonical = resolve_role("bundle-coder")
    except RoleCatalogError:
        return False
    return role == canonical


def verify_mode(args, brief):
    """`research-assistant` or `orchestrator` for those profiles (agents enabled), `verify-only` for a tester, else None (an author launch)."""
    if agents_enabled():
        for profile in AGENT_MODES:
            if getattr(args, "role", None) == profile or getattr(args, "agent", None) == profile: return "orchestrator" if profile == "caretaker" else profile
    if getattr(args, "role", None) == "tester": return "verify-only"
    return None

def check_floor_admission(args, repo, brief, config):
    """Refuse what Floor cannot work, except the exact explicit non-landing `bundle-coder` capability."""
    Refusal = D["Refusal"]
    routed_floor = route_repo(repo, config) == "floor"
    agent = getattr(args, "agent", None)
    role_name = getattr(args, "role", None) or agent or ""
    deliver_bundle = bool(getattr(args, "deliver_bundle", False))
    if str(role_name) == "bundle-coder" and not deliver_bundle:
        raise Refusal("refused: role bundle-coder requires explicit --deliver-bundle; nothing was created")
    if deliver_bundle and str(role_name) != "bundle-coder":
        raise Refusal("refused: --deliver-bundle is allowed only for role bundle-coder; nothing was created")
    if not routed_floor:
        if deliver_bundle:
            raise Refusal("refused: --deliver-bundle requires a repository routed to Floor; nothing was created")
        return
    uses_land = bool(D["H"]["uses_spire_land"](config, repo))
    if not uses_land and not (deliver_bundle and str(role_name) == "bundle-coder"):
        raise Refusal("refused: %s lands through pull requests and gates (not in land_repos): Floor only supports spire land repositories until a "
                      "PR-and-gates workflow exists; nothing was created" % repo)
    text = str(brief or "")
    if getattr(args, "no_commit", False):
        raise Refusal("refused: %s routes to Floor: --no-commit skips Land and is not allowed on Floor; nothing was created" % repo)
    if text.lstrip().startswith("REHEARSAL BRIEF"):
        raise Refusal("refused: %s routes to Floor: REHEARSAL BRIEF skips Land and is not allowed on Floor; nothing was created" % repo)
    exec_mode = exec_transport_mode()
    if (deliver_bundle or str(role_name) == "bundle-coder") and exec_mode not in ("http", "queue"):
        raise Refusal("refused: %s bundle-coder delivery requires CW_FLOOR_EXEC_HTTP=1 or CW_FLOOR_EXEC_QUEUE=1; nothing was created" % repo)
    if generic_roles_enabled() and exec_mode == "legacy":
        raise Refusal(
            "refused: %s routes to Floor with CW_FLOOR_GENERIC_ROLES=1 without CW_FLOOR_EXEC_HTTP=1 or CW_FLOOR_EXEC_QUEUE=1 "
            "(refusing fallback to wider legacy Floor author authority); enable CW_FLOOR_EXEC_QUEUE=1 / CW_FLOOR_EXEC_HTTP=1 or unset CW_FLOOR_GENERIC_ROLES; nothing was created"
            % repo
        )
    if exec_mode in ("http", "queue"):
        if getattr(args, "stack", False) or re.search(r"^\s*NEEDS:\s*docker\s*$", text, re.I | re.M):
            raise Refusal("refused: %s routes to Floor: --stack and NEEDS: docker are not valid for an ACA sandbox; nothing was created" % repo)
        from fleetkit.exec_client import RoleCatalogError, resolve_role
        cat_path = (env_of().get("CW_ROLE_CATALOG_PATH") or "").strip() or None
        try:
            role_def = resolve_role(str(role_name), path=cat_path)
        except RoleCatalogError as err:
            if COMMISSION_FACTS_PROVIDER is not None:
                from fleetkit.exec_client import SubmissionStore
                _st = D["H"]["state_dir_path"]()
                _sp = os.path.join(str(_st), "exec-submissions.json")
                if os.path.isfile(_sp):
                    _owner, _ = _exec_supervisor_identity(_ensure_floor_settings())
                    _who = floor_who()
                    _cid = (_ensure_floor_settings().get("CW_FLOOR_EXEC_CALLER_ID") or _who).strip()
                    _sid = session_key(_who, getattr(args, "name", ""), repo)
                    _ik = launch_key(_who, _sid)
                    _dk = "direct:%d:%s:%d:%s:%d:%s" % (len(_owner), _owner, len(_cid), _cid, len(_ik), _ik)
                    _prior = SubmissionStore(_sp).get(_dk)
                    if _prior is not None and _prior.get("state") in ("rejected", "indeterminate", "transport_queued", "in_flight"):
                        return   # allow terminal refusal retrieval or read-only pending reconciliation
            raise Refusal("refused: %s routes to Floor: role could not be resolved (%s); nothing was created" % (repo, err.code)) from None
        if str(role_name) == "bundle-coder" and not deliver_bundle:
            raise Refusal("refused: %s role bundle-coder requires explicit --deliver-bundle; nothing was created" % repo)
        if deliver_bundle and not _bundle_delivery_allowed(args, role_name, role_def):
            raise Refusal("refused: %s --deliver-bundle is allowed only for the exact catalog role bundle-coder; nothing was created" % repo)
        bundle_allowed = _bundle_delivery_allowed(args, role_name, role_def)
        if not uses_land and not bundle_allowed:
            raise Refusal("refused: %s lands through pull requests and gates (not in land_repos): only explicit bundle-coder delivery may skip Land; nothing was created" % repo)
        if _role_skips_land(role_def) and not bundle_allowed and COMMISSION_FACTS_PROVIDER is None:
            raise Refusal("refused: %s routes to Floor: role %s writes to the repository without gated landing (coding work must enter Land); nothing was created" % (repo, scrub(role_name, 48)))
        deleg = (role_def.get("authority") or {}).get("delegation") if isinstance(role_def, dict) else None
        if isinstance(deleg, dict) and deleg.get("allowed") and (deleg.get("delegatable_roles") or []):
            has_dest = bool(getattr(args, "child_landing_destinations", None))
            no_land = bool(getattr(args, "no_child_landing", False))
            if has_dest and no_land:
                raise Refusal(
                    "refused: %s --child-landing-destination and --no-child-landing contradict each other (field=no_child_landing); nothing was created" % repo
                )
            if not has_dest and not no_land:
                raise Refusal(
                    "refused: %s delegating caretaker launch must specify either --child-landing-destination <ref> "
                    "or --no-child-landing (or --profile caretaker-land) (field=no_child_landing); nothing was created" % repo
                )
            issue_val = getattr(args, "issue", None)
            if (
                str(role_name) == "caretaker"
                and isinstance(issue_val, int)
                and not isinstance(issue_val, bool)
                and issue_val > 0
                and not getattr(args, "snapshot_issue", False)
            ):
                raise Refusal(
                    "refused: %s issue-backed caretaker launch requires --snapshot-issue "
                    "(or --profile caretaker-land) so issue_body_sha is recorded; nothing was created" % repo
                )
        return   # admitted via FleetKit role catalog without hardcoded platform role branches
    profile = verify_mode(args, brief) if agents_enabled() else None
    if profile in AGENT_MODES:
        if getattr(args, "stack", False) or re.search(r"^\s*NEEDS:\s*docker\s*$", text, re.I | re.M):
            raise Refusal("refused: %s routes to Floor: --stack and NEEDS: docker are not valid for an ACA sandbox; nothing was created" % repo)
        return   # a persistent orchestrator is intended here
    if agent in NOT_AUTHORS or getattr(args, "persistent", False):
        raise Refusal("refused: %s routes to Floor: --agent orchestrator and --persistent are not Floor authors; nothing was created" % repo)
    if getattr(args, "role", None) == "reviewer" or str(agent or "").startswith("reviewer"):
        raise Refusal("refused: %s routes to Floor: reviewer pods are not launched separately (Floor runs council in the workflow); nothing was created" % repo)
    mode = verify_mode(args, brief)
    if mode and not verify_enabled():
        raise Refusal("refused: %s routes to Floor: --role tester, --no-commit and rehearsal pods have no standalone Floor author equivalent yet "
                      "(Floor runs checks on the heavy executor; CW_FLOOR_VERIFY_ENABLED turns the verify workflows on); nothing was created" % repo)
    if getattr(args, "stack", False) or re.search(r"^\s*NEEDS:\s*docker\s*$", text, re.I | re.M):
        raise Refusal("refused: %s routes to Floor: --stack and NEEDS: docker are not valid for an ACA author sandbox (heavy services run on Floor's "
                      "heavy executor pool); nothing was created" % repo)
    if mode:
        return   # no author runs: the agent name is not mapped
    if agent not in AUTHORS:
        raise Refusal("refused: %s routes to Floor: --agent %s has no Floor author mapping (only coder/worker authors route to Floor); nothing was created"
                      % (repo, str(agent)[:40]))
    if re.search(r"\bgh\s+pr\s+merge\b", text) and not re.search(r"\b(implement|write|fix|add|change|refactor|edit|commit|create)\b", text, re.I):
        raise Refusal("refused: %s routes to Floor: merger pods have no Floor equivalent (Floor delivers via spire land); nothing was created" % repo)

def translate_brief(brief, repo, branch, base=None):
    """The brief a pod was written for, as a Floor author reads it: the pod header, setup and landing line taken off, every line that runs a delivery command (push, pull request, prove, verdict, heavy, land) replaced by a plain note, and the author contract put first."""
    text = str(brief or "")
    held = D["H"]
    header = D["POD_HEADER"]
    if text.startswith(header): text = text[len(header):]
    values = {"repo": repo, "branch": branch}
    for setup in (D["H"]["setup_with_land"](D["SETUP_PREAMBLE"], {"land_repos": [repo]}, repo) % values, D["SETUP_PREAMBLE"] % values,
                  D["SETUP_PREAMBLE"][len(header):] % values):
        if text.startswith(setup):
            text = text[len(setup):]
            break
    land_line = held.get("LAND_SETUP_LINE")
    if land_line: text = text.replace(land_line, "")
    lines = [REMOVED_LINE if DELIVERY_LINE.search(line) else line for line in text.splitlines()]
    body = "\n".join(lines).strip("\n")
    return FLOOR_AUTHOR_PREAMBLE % {"branch": branch, "base": base or "the default branch"} + body + "\n"

def _hash(*parts):
    return hashlib.sha256("\0".join(str(p) for p in parts).encode()).hexdigest()[:16]

def session_key(who, name, repo):
    return "ses_" + hashlib.sha256(("%s\0%s\0%s" % (who, name, repo)).encode()).hexdigest()[:16]

def launch_key(who, session_id):
    return "c-" + hashlib.sha256(("%s\0launch\0%s" % (who, session_id)).encode()).hexdigest()[:16]

def send_key(session_id, seq, text):
    return "c-" + hashlib.sha256(("%s\0send\0%d\0%s" % (session_id, seq, text)).encode()).hexdigest()[:16]

def cancel_key(session_id, seq):
    return "c-" + _hash(session_id, "cancel", seq)

def act_key(session_id, op, seq):
    return "c-" + _hash(session_id, op, seq)

def _safe_floor_error(err, limit=120):
    """Short, credential-safe summary of a Floor/storage error: includes HTTP status if present, never URLs, query strings, or tokens."""
    status = getattr(err, "status", None)
    msg = str(err or "")
    msg = re.sub(r"https?://\S+", "<url>", msg)
    msg = re.sub(r"\?\S+", "", msg)
    msg = re.sub(r"(?i)bearer\s+\S+", "Bearer <redacted>", msg)
    msg = re.sub(r"(?i)(sig|sv|se|sp|skt|ske|skoid|sktid)=[^&\s]+", r"\1=<redacted>", msg)
    msg = scrub(msg, limit)
    if isinstance(status, int) and status > 0:
        prefix = "HTTP %d" % status
        return "%s: %s" % (prefix, msg) if msg and prefix not in msg else prefix
    return msg or type(err).__name__


def _wait_ack(held, cmd_id, initial=None, sleep_fn=time.sleep, timeout=15.0, last_error=None):
    if isinstance(initial, dict) and isinstance(initial.get("ack"), str): return initial["ack"]
    if not hasattr(held, "_state"): return None   # no ack and no state to read: nothing shows Floor applied it
    deadline = time.time() + timeout
    seen_err = None
    while True:
        try:
            ack = held._state()["acks"].get(cmd_id)
            if isinstance(ack, str): return ack
            seen_err = None
        except FloorError as err:
            seen_err = _safe_floor_error(err)
        if time.time() >= deadline:
            if seen_err and isinstance(last_error, list):
                last_error.append(seen_err)
            return None
        sleep_fn(0.5)

def submit_work(who, cmd_id, **fields):
    """The one submit of a launch; a failure raises before any record is written."""
    return _call(transport().submit, who, cmd_id, **fields)

def _stamp(seconds, now):
    import time
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now + seconds))

def _seconds(value, default, *, flag="duration"):
    from fleetkit.exec_client.floor_adapter import parse_positive_duration_seconds
    try:
        return parse_positive_duration_seconds(value, default, flag=flag)
    except ValueError as err:
        raise D["Refusal"]("refused: %s; nothing was sent" % scrub(err, 120)) from None


def _describe_mandate_ceiling_exceeded(m_params):
    """Text-only diagnostic explaining which ceiling field(s) failed when Lean returned `mandate_ceiling_exceeded`."""
    if not isinstance(m_params, dict):
        return ""
    mid = str(m_params.get("mandate_id") or "")
    ver = int(m_params.get("grant_version") or 0)
    rec = None
    for ev in m_params.get("events") or []:
        if isinstance(ev, dict) and ev.get("kind") == "issued":
            r = ev.get("record")
            if isinstance(r, dict) and str(r.get("mandate_id") or "") == mid and int(r.get("grant_version") or 0) == ver:
                rec = r
    if not isinstance(rec, dict):
        return ""
    ceil = rec.get("ceiling") if isinstance(rec.get("ceiling"), dict) else {}
    base = m_params.get("base") if isinstance(m_params.get("base"), dict) else {}
    parts = []
    if str(m_params.get("requested_tenant_id") or "") != str(rec.get("tenant_id") or ""):
        parts.append("tenant_id requested=%s allowed=%s" % (m_params.get("requested_tenant_id"), rec.get("tenant_id")))
    if str(m_params.get("requested_environment") or "") != str(rec.get("environment") or ""):
        parts.append("environment requested=%s allowed=%s" % (m_params.get("requested_environment"), rec.get("environment")))
    for label, req_k, ceil_k in (
        ("deadline_epoch_s", "requested_deadline_epoch_s", "deadline_epoch_s"),
        ("timeout_seconds", "requested_timeout_seconds", "remaining_timeout_seconds"),
        ("seats", "requested_seats", "remaining_seats"),
        ("brief_bytes", "requested_brief_bytes", "max_brief_bytes"),
    ):
        rv = int(m_params.get(req_k) or 0)
        av = int(ceil.get(ceil_k) or 0)
        if rv > av:
            parts.append("%s requested=%d allowed=%d" % (label, rv, av))
    req_repo = str(m_params.get("requested_repo") or "")
    if req_repo not in (rec.get("allowed_repos") or []):
        parts.append("repo requested=%s allowed=%s" % (req_repo, rec.get("allowed_repos") or []))
    req_ref = str(m_params.get("requested_source_ref") or "")
    if req_ref not in (rec.get("allowed_source_refs") or []):
        parts.append("source_ref requested=%s allowed=%s" % (req_ref, rec.get("allowed_source_refs") or []))
    lp = str(base.get("landing_policy") or "none")
    dest = str(base.get("selected_landing_destination") or "")
    if lp != "none" and dest not in (rec.get("allowed_landing_destinations") or []):
        parts.append("landing_destination requested=%s allowed=%s" % (dest, rec.get("allowed_landing_destinations") or []))
    eff_rank = {"read_only": 0, "artifact_only": 1, "workspace_write": 2, "land_gated": 3}
    acc_rank = {"none": 0, "read": 1, "write": 2}
    lp_rank = {"none": 0, "verify_only": 1, "branch_gated": 2, "main_gated": 3}
    pr_rank = {"turn_evidence": 0, "verify_verdict": 1, "landed_commit": 2}
    if eff_rank.get(str(base.get("effect_class") or ""), 99) > eff_rank.get(str(ceil.get("effect_class") or ""), -1):
        parts.append("effect_class requested=%s allowed=%s" % (base.get("effect_class"), ceil.get("effect_class")))
    if acc_rank.get(str(base.get("repo_access") or ""), 99) > acc_rank.get(str(ceil.get("repo_access") or ""), -1):
        parts.append("repo_access requested=%s allowed=%s" % (base.get("repo_access"), ceil.get("repo_access")))
    if lp_rank.get(lp, 99) > lp_rank.get(str(ceil.get("landing_policy") or ""), -1):
        parts.append("landing_policy requested=%s allowed=%s" % (lp, ceil.get("landing_policy")))
    if pr_rank.get(str(base.get("proof_requirement") or ""), -1) < pr_rank.get(str(ceil.get("min_proof_requirement") or ""), 99):
        parts.append("proof_requirement requested=%s allowed_min=%s" % (base.get("proof_requirement"), ceil.get("min_proof_requirement")))
    return "; ".join(parts)

def check_priority_tier(args, engine, runner, now, repo=None, config=None):
    """The class and preview of a Floor launch, checked before anything is sent."""
    pclass = getattr(args, "priority_class", None) or "production"
    if pclass not in ("outage", "production", "background"):
        raise D["Refusal"]("refused: --class must be outage, production or background; nothing was created")
    if getattr(args, "preview", False) and repo != (env_of().get("CW_FLOOR_PREVIEW_REPO") or (config or {}).get("intent_repo")):
        raise D["Refusal"]("refused: --preview is only supported on the configured preview repository (got %s); nothing was created" % repo)
    if pclass == "outage":
        kind = D["H"]["gates_caller_kind"](runner, now)
        by = kind[1] if len(kind) > 1 else "?"
        ok = kind[0] == "person" or (kind[0] == "agent" and (kind[1] == "cos" or (len(kind) > 2 and kind[2] == "chief-of-staff")))
        body = {"caller": by, "kind": kind[0], "priority_class": pclass}
        if not ok:
            D["_audit"](engine, "cloud.outage_refused", getattr(args, "name", "?"), body)
            raise D["Refusal"]("priority class outage is reserved for cos or the owner's shell (caller: %s); raise the outage to cos; nothing was created" % by)
        D["_audit"](engine, "cloud.outage_allowed", getattr(args, "name", "?"), body)
    return pclass

_EXEC_DEADLINE_MARGIN_S = 30


def _exec_turn_timeout(role, hard_s):
    """Clamp the catalog's per-turn default to the explicit whole-job hard deadline, never raise it."""
    max_timeout = int(hard_s) - _EXEC_DEADLINE_MARGIN_S
    if max_timeout < 1:
        raise D["Refusal"](
            "refused: launch hard deadline (%ds) is too short for clock margin (%ds); nothing was sent"
            % (int(hard_s), _EXEC_DEADLINE_MARGIN_S)
        )
    default_timeout = int((role.get("default_limits") or {}).get("timeout_seconds") or 600)
    return min(default_timeout, max_timeout)


_EXEC_SPEC_CACHE_MAX_BYTES = 4 * 1024 * 1024
_EXEC_SPEC_CACHE_DEFAULT_MAX_ENTRIES = 128

def _role_allows_repo_write(role):
    """True iff the resolved role's capability grant allows writing to the repository (never decided by role name)."""
    auth = (role or {}).get("authority") if isinstance(role, dict) else None
    if not isinstance(auth, dict):
        return False
    return auth.get("repo_access") == "write" and auth.get("effect_class") in ("workspace_write", "land_gated")

def _exec_landing_destination(role, base, branch):
    """Resolve `target.landing_destination` strictly from the role grant and launch target; refuse if gated and unknown."""
    auth = (role or {}).get("authority") if isinstance(role, dict) else {}
    policy = str((auth or {}).get("landing_policy") or "none")
    if policy == "main_gated":
        dest = str(base or "").strip()
        if not dest:
            raise D["Refusal"]("refused: gated landing role requires a known base branch (landing_destination); nothing was sent")
        return dest if dest.startswith("refs/") else ("refs/heads/" + dest)
    if policy == "branch_gated":
        dest = str(branch or "").strip()
        if not dest:
            raise D["Refusal"]("refused: branch-gated landing role requires a target branch (landing_destination); nothing was sent")
        return dest if dest.startswith("refs/") else ("refs/heads/" + dest)
    return ""

class _ExecSpecCacheLock:
    """Cross-process exclusive `flock` on `<state>/exec-spec-cache.lock`."""

    def __init__(self, state):
        self._state = str(state)
        self._fd = None

    def __enter__(self):
        os.makedirs(self._state, exist_ok=True)
        lock_path = os.path.join(self._state, "exec-spec-cache.lock")
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(lock_path, flags, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
        except BaseException:
            os.close(fd)
            raise
        self._fd = fd
        return self

    def __exit__(self, exc_type, exc, tb):
        if self._fd is not None:
            try:
                fcntl.flock(self._fd, fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                os.close(self._fd)
            except OSError:
                pass
            self._fd = None

def _load_or_save_exec_spec(state, domain_key, idem_key, build_spec_fn, default_deadline_epoch_s, allow_create=True, *, caller_fingerprint="", prebuilt_spec=None, allow_fingerprint_reuse=False, launch_meta=None):
    """Persist exact spec bytes, deadline, digest, and caller fingerprint under a cross-process lock; reuse on retry or refuse any changed request.

    Compares the FULL translated spec (carrying over ONLY the saved `deadline_epoch_s`).
    Never evicts potentially in-flight entries; refuses clearly when full.
    `allow_fingerprint_reuse=True` is restricted to read-only reuse of an already-dispatched
    submission (pending reconciliation or an exact existing-admission return), never to a new effect.
    """
    from fleetkit.exec_client.codec import canonical_spec_sha256, parse_strict_json, validate_workspec
    path = os.path.join(str(state), "exec-spec-cache.json")
    with _ExecSpecCacheLock(state):
        doc = _read_safe_json_obj(path, max_bytes=_EXEC_SPEC_CACHE_MAX_BYTES) or {"specs": {}}
        if not isinstance(doc.get("specs"), dict):
            doc = {"specs": {}}
        cached = doc["specs"].get(domain_key)
        if isinstance(cached, dict):
            spec_json = cached.get("spec_json")
            cached_deadline = cached.get("deadline_epoch_s")
            if not isinstance(spec_json, str) or not spec_json or not isinstance(cached_deadline, int) or isinstance(cached_deadline, bool):
                raise D["Refusal"]("refused: corrupt cached spec for %s; nothing was sent" % idem_key)
            cached_spec = parse_strict_json(spec_json)
            validate_workspec(cached_spec)
            actual_sha = canonical_spec_sha256(cached_spec)
            stored_sha = str(cached.get("spec_sha256") or "")
            if stored_sha and stored_sha != actual_sha:
                raise D["Refusal"]("refused: corrupt cached spec digest for %s; nothing was sent" % idem_key)
            cached_sha = stored_sha or actual_sha
            if allow_fingerprint_reuse and caller_fingerprint:
                cached_fp = str(cached.get("caller_fingerprint") or "")
                if cached_fp and cached_fp != caller_fingerprint:
                    # Negative fast path only. A match still has to pass the exact spec/order comparison below.
                    raise D["Refusal"]("refused: launch inputs changed for existing submission key %s (spec_digest_mismatch); nothing was sent" % idem_key)
            if build_spec_fn is not None:
                candidate_spec = build_spec_fn(int(cached_deadline))
                cached_label = str(cached_spec.get("client_label") or "")
                if cached_label:
                    candidate_spec = dict(candidate_spec)
                    candidate_spec["client_label"] = cached_label
                validate_workspec(candidate_spec)
                if canonical_spec_sha256(candidate_spec) != cached_sha:
                    raise D["Refusal"]("refused: launch inputs changed for existing submission key %s (spec_digest_mismatch); nothing was sent" % idem_key)
            return cached_spec, cached_sha
        if not allow_create:
            return None, ""
        max_entries = _bounded_int_env(env_of(), "CW_FLOOR_EXEC_SPEC_CACHE_MAX", _EXEC_SPEC_CACHE_DEFAULT_MAX_ENTRIES, 1, 1024)
        if len(doc["specs"]) >= max_entries:
            raise D["Refusal"](
                "refused: exec-spec-cache.json is full of %d in-flight/unacknowledged submissions (limit %d); wait for results to be acknowledged; nothing was sent"
                % (len(doc["specs"]), max_entries)
            )
        spec = prebuilt_spec if prebuilt_spec is not None else build_spec_fn(int(default_deadline_epoch_s))
        validate_workspec(spec)
        spec_sha256 = canonical_spec_sha256(spec)
        spec_json = json.dumps(spec, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        entry = {
            "spec_json": spec_json,
            "spec_sha256": spec_sha256,
            "deadline_epoch_s": int(spec["limits"]["deadline_epoch_s"]),
            "work_id": "",
        }
        if caller_fingerprint:
            entry["caller_fingerprint"] = str(caller_fingerprint)
        if isinstance(launch_meta, dict):
            lm = {}
            for _k in (
                "worker", "reports_to", "repo", "issue_repo", "idempotency_key", "exec_role",
                "mandate_repo", "source_body_sha256", "snapshot_sha256",
            ):
                _v = launch_meta.get(_k)
                if isinstance(_v, str) and _v.strip():
                    lm[_k] = _v.strip()
            _iss = launch_meta.get("issue")
            if isinstance(_iss, int) and not isinstance(_iss, bool) and _iss > 0:
                lm["issue"] = _iss
            _missue = launch_meta.get("mandate_issue")
            if isinstance(_missue, int) and not isinstance(_missue, bool) and _missue > 0:
                lm["mandate_issue"] = _missue
            if lm:
                entry["launch_meta"] = lm
        doc["specs"][domain_key] = entry
        serialized = json.dumps(doc, sort_keys=True)
        # Reserve 64 bytes of headroom so binding `work_id` after admission never exceeds `_EXEC_SPEC_CACHE_MAX_BYTES`.
        if len(serialized.encode("utf-8")) > _EXEC_SPEC_CACHE_MAX_BYTES - 64:
            raise D["Refusal"](
                "refused: exec-spec-cache.json would exceed %d bytes of in-flight/unacknowledged submissions; wait for results to be acknowledged; nothing was sent"
                % _EXEC_SPEC_CACHE_MAX_BYTES
            )
        _write_private(path, serialized)
        return spec, spec_sha256

def _bind_exec_spec_work_id(state, domain_key, work_id, *, spec_sha256="", worker="", idempotency_key="", created_out=None):
    """Bind a reconciled work ID to one exact cached spec, or fail without changing any record.

    ``created_out`` records whether this call created the binding, so rollback never clears
    a value that was already durable before this caller began.
    """
    if not domain_key or not work_id:
        return False
    path = os.path.join(str(state), "exec-spec-cache.json")
    with _ExecSpecCacheLock(state):
        doc = _read_safe_json_obj(path, max_bytes=_EXEC_SPEC_CACHE_MAX_BYTES)
        if not isinstance(doc, dict) or not isinstance(doc.get("specs"), dict):
            return False
        entry = doc["specs"].get(domain_key)
        if not isinstance(entry, dict):
            return False
        if spec_sha256 and str(entry.get("spec_sha256") or "") != spec_sha256:
            return False
        if worker or idempotency_key:
            launch_meta = entry.get("launch_meta")
            if not isinstance(launch_meta, dict):
                return False
            if worker and str(launch_meta.get("worker") or "") != worker:
                return False
            if idempotency_key and str(launch_meta.get("idempotency_key") or "") != idempotency_key:
                return False
        existing = str(entry.get("work_id") or "")
        if existing and existing != work_id:
            return False
        if existing == work_id:
            if created_out is not None:
                created_out.append(False)
            return True
        entry["work_id"] = str(work_id)
        if created_out is not None:
            created_out.append(True)
        serialized = json.dumps(doc, sort_keys=True)
        if len(serialized.encode("utf-8")) > _EXEC_SPEC_CACHE_MAX_BYTES:
            return False
        _write_private(path, serialized)
        return True

def _clear_exec_spec_work_id(state, domain_key, work_id):
    """Reverse a staged spec bind after the corresponding record write fails."""
    path = os.path.join(str(state), "exec-spec-cache.json")
    try:
        with _ExecSpecCacheLock(state):
            doc = _read_safe_json_obj(path, max_bytes=_EXEC_SPEC_CACHE_MAX_BYTES)
            entry = doc["specs"].get(domain_key) if isinstance(doc, dict) and isinstance(doc.get("specs"), dict) else None
            if isinstance(entry, dict) and entry.get("work_id") == work_id:
                entry["work_id"] = ""
                _write_private(path, json.dumps(doc, sort_keys=True))
    except (FloorError, OSError, ValueError):
        pass

def _cached_exec_entry(state, domain_key):
    """Return one immutable exec-spec-cache entry for read-only exact identity checks."""
    path = os.path.join(str(state), "exec-spec-cache.json")
    try:
        doc = _read_safe_json_obj(path, max_bytes=_EXEC_SPEC_CACHE_MAX_BYTES)
        entry = (doc.get("specs") or {}).get(domain_key) if isinstance(doc, dict) else None
        return dict(entry) if isinstance(entry, dict) else {}
    except (FloorError, OSError, ValueError):
        return {}

def _cached_exec_launch_meta(state, domain_key):
    """Return the immutable launch metadata stored beside a pending exact spec, without inventing replacements."""
    meta = _cached_exec_entry(state, domain_key).get("launch_meta")
    return dict(meta) if isinstance(meta, dict) else {}

def _cached_exec_approved_order(state, domain_key):
    """Return the complete order captured before the first submission, when the cache has not been pruned."""
    order = _cached_exec_entry(state, domain_key).get("approved_order")
    return dict(order) if isinstance(order, dict) else None

def _save_exec_approved_order(state, domain_key, approved_order):
    """Bind the complete approved order beside its exact spec before the first transport write."""
    if not isinstance(approved_order, dict):
        raise D["Refusal"]("refused: complete approved order capture is unavailable; nothing was sent")
    path = os.path.join(str(state), "exec-spec-cache.json")
    with _ExecSpecCacheLock(state):
        doc = _read_safe_json_obj(path, max_bytes=_EXEC_SPEC_CACHE_MAX_BYTES)
        entry = ((doc or {}).get("specs") or {}).get(domain_key) if isinstance(doc, dict) else None
        if not isinstance(entry, dict):
            raise D["Refusal"]("refused: complete approved order cannot be bound to a missing cached spec; nothing was sent")
        entry["approved_order"] = json.loads(json.dumps(approved_order, sort_keys=True, separators=(",", ":"), ensure_ascii=False))
        serialized = json.dumps(doc, sort_keys=True)
        if len(serialized.encode("utf-8")) > _EXEC_SPEC_CACHE_MAX_BYTES:
            raise D["Refusal"](
                "refused: exec-spec-cache.json would exceed %d bytes with the complete approved order; nothing was sent"
                % _EXEC_SPEC_CACHE_MAX_BYTES
            )
        _write_private(path, serialized)

def _mandate_source_binding(mandate_optin, raw_facts, snapshot_meta=None):
    """Freeze the exact captured source identity/body/snapshot from trusted launch IO (not approval prose)."""
    facts = raw_facts if isinstance(raw_facts, dict) else {}
    repo = str(facts.get("source_repo") or "").strip()
    issue_raw = facts.get("source_issue")
    issue = int(issue_raw) if isinstance(issue_raw, int) and not isinstance(issue_raw, bool) else 0
    if isinstance(mandate_optin, dict):
        if not repo:
            repo = str(mandate_optin.get("mandate_repo") or "").strip()
        opt_issue = mandate_optin.get("mandate_issue")
        if issue <= 0 and isinstance(opt_issue, int) and not isinstance(opt_issue, bool):
            issue = int(opt_issue)
    body = snapshot_meta[2] if snapshot_meta is not None else facts.get("issue_body")
    body_sha = hashlib.sha256(body.encode("utf-8")).hexdigest() if isinstance(body, str) else ""
    if snapshot_meta is not None:
        snapshot_sha = str(snapshot_meta[5] or "") if len(snapshot_meta) >= 6 else ""
    else:
        snapshot_sha = str(facts.get("snapshot_sha256") or "").strip()
    return {
        "source_repo": repo,
        "source_issue": issue,
        "source_body_sha256": body_sha,
        "snapshot_sha256": snapshot_sha,
    }

def _record_exec_spec_work_id(state, domain_key, work_id):
    """Compatibility bind for existing admitted-write call sites; reconciliation uses the exact helper above."""
    try:
        return _bind_exec_spec_work_id(state, domain_key, work_id)
    except (FloorError, OSError, ValueError):
        return False

def _remove_exec_spec(state, domain_key):
    """Remove a cached spec entry after permanent rejection or retryable auth/429 rejection (never on indeterminate/admitted)."""
    if not domain_key:
        return
    path = os.path.join(str(state), "exec-spec-cache.json")
    if not os.path.exists(path):
        return
    try:
        with _ExecSpecCacheLock(state):
            doc = _read_safe_json_obj(path, max_bytes=_EXEC_SPEC_CACHE_MAX_BYTES)
            if not isinstance(doc, dict) or not isinstance(doc.get("specs"), dict):
                return
            if domain_key in doc["specs"]:
                del doc["specs"][domain_key]
                _write_private(path, json.dumps(doc, sort_keys=True))
    except (FloorError, OSError, ValueError):
        pass

def _prune_acked_exec_specs(state, acked_work_ids):
    """Remove `exec-spec-cache.json` entries ONLY for works that have finished and been remotely acknowledged."""
    wanted = {str(w) for w in (acked_work_ids or ()) if w}
    if not wanted:
        return
    path = os.path.join(str(state), "exec-spec-cache.json")
    if not os.path.exists(path):
        return
    try:
        with _ExecSpecCacheLock(state):
            doc = _read_safe_json_obj(path, max_bytes=_EXEC_SPEC_CACHE_MAX_BYTES)
            if not isinstance(doc, dict) or not isinstance(doc.get("specs"), dict):
                return
            kept = {k: v for k, v in doc["specs"].items() if not (isinstance(v, dict) and v.get("work_id") in wanted)}
            if len(kept) != len(doc["specs"]):
                doc["specs"] = kept
                _write_private(path, json.dumps(doc, sort_keys=True))
    except (FloorError, OSError, ValueError):
        pass

def _resolve_launch_mandate_optin(args, env=None):
    """Resolve per-launch mandate opt-in from CLI flags (--mandate-id, --mandate-version, --mandate-repo)
    or env (CW_MANDATE_ID, CW_MANDATE_GRANT_VERSION, CW_MANDATE_ISSUE_REPO).
    Returns (opted_in: bool, mandate_id: str, grant_version: int, mandate_repo: str).
    If ANY approval flag is present (even as empty string "") or CW_MANDATE_ID is set in env
    without a valid id, version >= 1, repo (owner/repo), and --issue, raises Refusal (rc 2,
    nothing sent; NEVER falls back to legacy)."""
    src = env_of() if env is None else env
    cli_id = getattr(args, "mandate_id", None)
    cli_ver = getattr(args, "mandate_version", None)
    cli_repo = getattr(args, "mandate_repo", None)
    env_has_id = "CW_MANDATE_ID" in src
    env_id = (src.get("CW_MANDATE_ID") or "").strip()
    env_ver_raw = (src.get("CW_MANDATE_GRANT_VERSION") or "").strip()
    env_repo = (src.get("CW_MANDATE_ISSUE_REPO") or "").strip()
    any_named = (cli_id is not None) or (cli_ver is not None) or (cli_repo is not None) or env_has_id
    if not any_named:
        return False, "", 0, ""
    mid = str(cli_id if cli_id is not None else env_id).strip()
    ver_val = cli_ver if cli_ver is not None else (int(env_ver_raw) if env_ver_raw.isdigit() else 0)
    mrepo = str(cli_repo if cli_repo is not None else env_repo).strip()
    issue_val = getattr(args, "issue", None)
    issue_ok = isinstance(issue_val, int) and not isinstance(issue_val, bool) and issue_val > 0
    if not mid or isinstance(ver_val, bool) or not isinstance(ver_val, int) or ver_val <= 0 or "/" not in mrepo or not issue_ok:
        raise D["Refusal"](
            "refused: incomplete approval opt-in (requires --mandate-id, --mandate-version >= 1, --mandate-repo owner/repo, and --issue); nothing was sent"
        )
    return True, mid, int(ver_val), mrepo


def _launch_floor_exec_http(args, engine, state, config, now, repo, branch, base, who, session_id, existing, brief, pclass, exec_mode="http", mandate_optin=None, check_only=False, prefetched_raw_facts=None, snapshot_meta=None):
    """Bind one verified kernel to the complete direct/bulk launch lifecycle."""
    source = env_of()
    resolved = _verify_exec_kernel(
        binary=(source.get("FLEET_EXEC_KERNEL_BIN") or "").strip() or None,
        expected_sha256=(source.get("FLEET_EXEC_KERNEL_SHA256") or "").strip() or None,
        require_pin=(source.get("FLEET_EXEC_KERNEL_REQUIRE_PIN") or "").strip() or None,
    )
    # Unit controls may replace the verifier to isolate transport wiring; production
    # always returns a real path. Keep the binding seam explicit without inventing one.
    if not isinstance(resolved, (str, os.PathLike)) or not str(resolved):
        return _launch_floor_exec_http_impl(
            args, engine, state, config, now, repo, branch, base, who, session_id,
            existing, brief, pclass, exec_mode=exec_mode, mandate_optin=mandate_optin,
            check_only=check_only, prefetched_raw_facts=prefetched_raw_facts,
            snapshot_meta=snapshot_meta,
        )
    pin = (source.get("FLEET_EXEC_KERNEL_SHA256") or "").strip().lower() or hashlib.sha256(Path(resolved).read_bytes()).hexdigest()
    from fleetkit.exec_client.kernel import bind_exec_kernel_context, reset_exec_kernel_context
    token = bind_exec_kernel_context(resolved, pin, require_pin=True)
    try:
        return _launch_floor_exec_http_impl(
            args, engine, state, config, now, repo, branch, base, who, session_id,
            existing, brief, pclass, exec_mode=exec_mode, mandate_optin=mandate_optin,
            check_only=check_only, prefetched_raw_facts=prefetched_raw_facts,
            snapshot_meta=snapshot_meta,
        )
    finally:
        reset_exec_kernel_context(token)


def _launch_floor_exec_http_impl(args, engine, state, config, now, repo, branch, base, who, session_id, existing, brief, pclass, exec_mode="http", mandate_optin=None, check_only=False, prefetched_raw_facts=None, snapshot_meta=None):
    """Opt-in generic execution launch (`CW_FLOOR_EXEC_HTTP=1` or `CW_FLOOR_EXEC_QUEUE=1`): check existing, verify kernel, translate role, submit/reconcile durably, write cloud record."""
    from fleetkit.core.kernel_client import KernelError
    from fleetkit.exec_client import CodecError, ExecHttpClient, RoleCatalogError, SubmissionStore, TransportError, resolve_role
    from fleetkit.exec_client.codec import validate_workspec
    from fleetkit.exec_client.floor_adapter import build_exec_transport

    LaunchError, name = D["H"]["LaunchError"], args.name
    # Never cross legacy Floor -> generic exec transport for the same worker.
    if existing is not None and not is_exec_http(existing):
        raise D["Refusal"]("refused: worker %s already exists on legacy Floor transport; cannot relaunch with exec_transport=%s; nothing was sent" % (name, exec_mode))

    owner, supervisor_id = _exec_supervisor_identity()
    if not supervisor_id or not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", supervisor_id):
        raise D["Refusal"]("refused: generic execution supervisor_id is not configured (set CW_FLOOR_EXEC_SUPERVISOR_ID or CW_FLOOR_CALLER); nothing was sent")
    role_name = str(getattr(args, "role", None) or getattr(args, "agent", None) or "")
    preview = bool(getattr(args, "preview", False))
    stamp = now()
    hard_s = _seconds(getattr(args, "hard", None), 8 * 3600, flag="--hard")
    idle_s = _seconds(getattr(args, "idle", None), 3600, flag="--idle")
    idem_key = launch_key(who, session_id)
    exec_caller_id = (env_of().get("CW_FLOOR_EXEC_CALLER_ID") or who).strip()
    # 3-part Lean-aligned domain key: direct:<len>:<owner>:<len>:<caller_id>:<len>:<idempotency_key>
    domain_key = "direct:%d:%s:%d:%s:%d:%s" % (len(owner), owner, len(exec_caller_id), exec_caller_id, len(idem_key), idem_key)
    fingerprint_brief = (
        "issue-snapshot:" + str(snapshot_meta[5])
        if snapshot_meta is not None and len(snapshot_meta) >= 6
        else brief
    )
    caller_fp = _raw_caller_fingerprint(
        repo, branch, base, role_name, fingerprint_brief, preview, hard_s,
        issue=getattr(args, "issue", None), reports_to=getattr(args, "reports_to", None) or "",
        deliver_bundle=bool(getattr(args, "deliver_bundle", False)),
    )
    captured_source = _mandate_source_binding(mandate_optin, prefetched_raw_facts, snapshot_meta)
    captured_source_body = (
        snapshot_meta[2]
        if snapshot_meta is not None
        else (prefetched_raw_facts.get("issue_body") if isinstance(prefetched_raw_facts, dict) else None)
    )
    has_captured_mandate_source = bool(
        captured_source["source_repo"] and captured_source["source_issue"] > 0
        and captured_source["source_body_sha256"]
    )

    store_path = os.path.join(str(state), "exec-submissions.json")
    store = SubmissionStore(store_path)
    # Pre-catalog shortcut strictly for isolated commissioning terminal refusal retrieval or read-only
    # pending reconciliation (NEVER for existing admission return, fresh claim, or non-commissioned paths).
    if COMMISSION_FACTS_PROVIDER is not None and existing is None:
        prior = store.get(domain_key)
        if prior is not None and prior.get("state") == "rejected":
            prior_fp = str(prior.get("caller_fingerprint") or "")
            if prior_fp and prior_fp != caller_fp:
                raise D["Refusal"]("refused: launch inputs changed for existing submission key %s (spec_digest_mismatch); nothing was sent" % idem_key)
            prior_code = str(prior.get("error_code") or "commissioning_refused")
            raise D["Refusal"]("refused: commissioning refused (%s); nothing was sent" % scrub(prior_code, 80))
        if prior is not None and prior.get("state") in ("indeterminate", "transport_queued", "in_flight"):
            cached_meta = _cached_exec_launch_meta(state, domain_key)
            cached_approved_order = _cached_exec_approved_order(state, domain_key)
            if not isinstance(cached_approved_order, dict):
                raise D["Refusal"](
                    "refused: pending launch cannot prove its complete approved order without exec-spec-cache.json (field=canonical_spec); nothing was sent"
                )
            cached_issue_raw = cached_meta.get("mandate_issue")
            cached_issue = (
                int(cached_issue_raw)
                if isinstance(cached_issue_raw, int) and not isinstance(cached_issue_raw, bool)
                else 0
            )
            cached_source = {
                "source_repo": str(cached_meta.get("mandate_repo") or ""),
                "source_issue": cached_issue,
                "source_body_sha256": str(cached_meta.get("source_body_sha256") or ""),
                "snapshot_sha256": str(cached_meta.get("snapshot_sha256") or ""),
            }
            if isinstance(mandate_optin, dict) and has_captured_mandate_source and cached_source != captured_source:
                raise D["Refusal"](
                    "refused: pending launch cannot prove the exact captured mandate source; the original snapshot is retained; nothing was sent"
                )
            cached_spec, cached_sha = _load_or_save_exec_spec(
                state, domain_key, idem_key, None, int(stamp) + hard_s,
                allow_create=False, caller_fingerprint=caller_fp, allow_fingerprint_reuse=True,
            )
            reconcile_sha = cached_sha or str(prior.get("spec_sha256") or "")
            if not isinstance(reconcile_sha, str) or len(reconcile_sha) != 64:
                raise D["Refusal"]("refused: pending submission %s is missing authoritative spec digest; nothing was sent" % idem_key)
            _verify_exec_kernel()
            token_provider, auth_scheme = (_exec_http_token_and_scheme() if exec_mode == "http" else (None, "bearer"))
            try:
                exec_transport = build_exec_transport(token_provider=token_provider, auth_scheme=auth_scheme, env=env_of())
            except (TransportError, CodecError) as err:
                raise D["Refusal"]("refused: generic execution transport misconfigured (%s); nothing was sent" % scrub(err, 120)) from None
            client = ExecHttpClient(transport=exec_transport, store=store)
            try:
                rec = client.reconcile(idem_key, domain_key, reconcile_sha)
            except (KernelError, TransportError, CodecError) as err:
                raise D["CloudError"]("Floor: %s" % scrub(err, 120)) from None
            dec = rec["decision"]
            if dec.get("action") == "reject" or dec.get("error_code"):
                err_code = dec.get("error_code") or "rejected"
                if dec.get("next_state") == "indeterminate" and err_code == "ambiguous_dispatch_no_replay":
                    raise D["CloudError"]("Floor: submission %s is indeterminate (not confirmed by lookup; never resent)" % idem_key)
                raise D["CloudError"]("Floor: submission %s reconciliation rejected (%s)" % (idem_key, scrub(err_code, 80)))
            work_id = dec.get("work_id") or ""
            if dec.get("next_state") != "admitted" or not work_id:
                raise D["CloudError"]("Floor: submission %s is indeterminate (not confirmed by lookup; never resent)" % idem_key)
            confirmed_sha = (rec.get("lookup") or {}).get("spec_sha256")
            if not isinstance(confirmed_sha, str) or len(confirmed_sha) != 64 or confirmed_sha != reconcile_sha:
                raise D["CloudError"]("Floor: submission %s reconciliation rejected (spec_digest_mismatch)" % idem_key)
            _record_exec_spec_work_id(state, domain_key, work_id)
            rec_deadline = int((cached_spec or {}).get("limits", {}).get("deadline_epoch_s") or (int(stamp) + hard_s))
            rec_label = str((cached_spec or {}).get("client_label") or "")
            reconciled_source = cached_source if any(cached_source.values()) else captured_source
            rec_env = (env_of().get("CW_FLOOR_ENVIRONMENT") or "production").strip() or "production"
            _rec_queue_url = (env_of().get("CW_FLOOR_EXEC_QUEUE_URL") or env_of().get("CW_FLOOR_QUEUE_URL") or "").strip()
            _rec_blob_url = (env_of().get("CW_FLOOR_EXEC_BLOB_URL") or "").strip()
            record = {"worker": name, "backend": "floor", "exec_transport": exec_mode, "exec_role": role_name,
                      "exec_owner": owner, "exec_supervisor_id": supervisor_id, "exec_environment": rec_env,
                      "exec_idempotency_key": idem_key, "exec_spec_sha256": reconcile_sha,
                      "exec_caller_fingerprint": caller_fp,
                      "exec_approved_order_sha256": _approved_order_sha256_map(cached_approved_order),
                      "exec_deadline_epoch_s": rec_deadline, "exec_domain_key": domain_key,
                      **({"floor_queue_url": _rec_queue_url} if _rec_queue_url else {}),
                      **({"floor_blob_url": _rec_blob_url} if _rec_blob_url else {}),
                      **({"mode": "orchestrator"} if (args.agent in NOT_AUTHORS or role_name in NOT_AUTHORS) else {}),
                      **({"exec_client_label": rec_label} if rec_label else {}),
                      **({"exec_mandate_repo": str((mandate_optin or {}).get("mandate_repo") or "")} if isinstance(mandate_optin, dict) and (mandate_optin or {}).get("mandate_repo") else {}),
                      **({"exec_mandate_issue": int((mandate_optin or {}).get("mandate_issue") or 0)} if isinstance(mandate_optin, dict) and int((mandate_optin or {}).get("mandate_issue") or 0) > 0 else {}),
                      **({"exec_mandate_source_body_sha256": reconciled_source["source_body_sha256"]} if reconciled_source["source_body_sha256"] else {}),
                      **({"exec_mandate_snapshot_sha256": reconciled_source["snapshot_sha256"]} if reconciled_source["snapshot_sha256"] else {}),
                      "session": session_id, "work_id": work_id, "runtime_id": "floor/" + session_id, "url": ENDPOINT_URL,
                      "seq": 1, "repo": repo, "branch": branch, "base": base, "agent": args.agent, "priority_class": pclass,
                      **({"preview": True} if preview else {}),
                      "idle_deadline": _stamp(idle_s, stamp), "hard_deadline": _stamp(hard_s, stamp),
                      "started_at": int(stamp), "summary": brief_summary(brief, name)}
            if getattr(args, "reports_to", None): record.update(reports_to=args.reports_to)
            if isinstance(getattr(args, "shape", None), str) and args.shape: record["shape"] = args.shape
            issue = getattr(args, "issue", None)
            record["issue"] = None if issue is None else int(issue)
            _ask_repo = str(getattr(issue, "repo", None) or (getattr(getattr(engine, "intents", None), "repo", None) if engine is not None else "") or "").strip()
            if record["issue"] is not None and _ask_repo and "/" in _ask_repo:
                record["issue_repo"] = _ask_repo
            D["save_record"](state, record)
            print("launched %s on Floor (session %s)" % (name, session_id), file=sys.stderr)
            print(_json(D["cloud_launch_again"]._launch_line(record, existing=False)))
            return D["H"]["EXIT_OK"]

    cat_path = (env_of().get("CW_ROLE_CATALOG_PATH") or "").strip() or None
    try:
        role_def = resolve_role(role_name, path=cat_path)
    except RoleCatalogError as err:
        raise D["Refusal"]("refused: generic role translation failed (%s); nothing was sent" % err.code) from None
    bundle_allowed = _bundle_delivery_allowed(args, role_name, role_def)
    if _role_skips_land(role_def) and not bundle_allowed and COMMISSION_FACTS_PROVIDER is None:
        raise D["Refusal"]("refused: role %s writes to the repository without gated landing (coding work must enter Land); nothing was sent" % scrub(role_name, 48))
    if preview and (role_def.get("authority") or {}).get("preview_access") != "read":
        raise D["Refusal"]("refused: --preview requires a role grant with preview_access=read; nothing was sent")
    effective_branch = branch if _role_allows_repo_write(role_def) else ""
    landing_destination = (env_of().get("CW_FLOOR_LANDING_DESTINATION") or "").strip() or _exec_landing_destination(role_def, base, branch)
    if bundle_allowed and landing_destination:
        raise D["Refusal"]("refused: bundle-coder cannot name a landing destination; candidate.bundle is the only delivery path")
    clamped_timeout = _exec_turn_timeout(role_def, hard_s)

    spec_args = types.SimpleNamespace(**dict(vars(args), reports_to=supervisor_id))

    def _build_spec(deadline_epoch_s):
        built, _envelope = translate_floor_workspec(
            spec_args,
            brief,
            repo,
            branch=effective_branch,
            base=base,
            idempotency_key=idem_key,
            deadline_epoch_s=int(deadline_epoch_s),
            landing_destination=landing_destination,
            transport_kind="http",
            now=int(stamp),
        )
        built["limits"]["timeout_seconds"] = clamped_timeout
        # Allow strictly narrowing main_gated -> branch_gated when targeting a non-main branch (e.g., staging test branch).
        if (
            (built.get("authority") or {}).get("landing_policy") == "main_gated"
            and (env_of().get("CW_FLOOR_LANDING_POLICY") or "").strip() == "branch_gated"
            and landing_destination.startswith("refs/heads/")
            and landing_destination != "refs/heads/main"
        ):
            built["authority"] = dict(built["authority"], landing_policy="branch_gated")
        validate_workspec(built)
        return built

    # Compare the full translated request against the cached spec (or saved record digest+deadline when pruned) BEFORE returning existing.
    if existing is not None:
        if check_only:
            print(_json({
                "check_only": True,
                "approval_checked": False,
                "eligible": False,
                "worker_exists": True,
                "error_code": "worker_already_exists",
                "note": "worker name already exists; a real launch would return the existing worker and start nothing new",
            }))
            return D["H"]["EXIT_OK"]
        from fleetkit.exec_client.codec import canonical_spec_sha256
        saved_deadline = existing.get("exec_deadline_epoch_s")
        saved_sha = existing.get("exec_spec_sha256")
        if (
            isinstance(saved_deadline, bool)
            or not isinstance(saved_deadline, int)
            or saved_deadline <= 0
            or not isinstance(saved_sha, str)
            or len(saved_sha) != 64
        ):
            raise D["Refusal"](
                "refused: existing exec_transport=http record for %s is missing exec_deadline_epoch_s or exec_spec_sha256; cannot verify re-run; nothing was sent"
                % name
            )
        saved_dk = existing.get("exec_domain_key")
        if isinstance(saved_dk, str) and saved_dk and saved_dk != domain_key:
            raise D["Refusal"]("refused: launch inputs changed for existing submission key %s (field=domain_key; spec_digest_mismatch); nothing was sent" % idem_key)
        try:
            cached_spec, cached_sha = _load_or_save_exec_spec(
                state, domain_key, idem_key, None, int(stamp) + hard_s, allow_create=False,
            )
            candidate = _build_spec(int(saved_deadline))
            saved_label = str(existing.get("exec_client_label") or "")
            if saved_label:
                candidate = dict(candidate)
                candidate["client_label"] = saved_label
        except (CodecError, FloorError, OSError) as err:
            raise D["Refusal"]("refused: could not verify existing launch spec (%s); nothing was sent" % scrub(err, 120)) from None
        candidate_sha = canonical_spec_sha256(candidate)
        if cached_spec is not None and cached_sha != saved_sha:
            raise D["Refusal"]("refused: existing exec_transport=http cache for %s disagrees with its record (field=exec_spec_sha256); nothing was sent" % name)
        saved_order = _cached_exec_approved_order(state, domain_key)
        candidate_commission_request = None
        if isinstance(prefetched_raw_facts, dict):
            mandate_facts = prefetched_raw_facts.get("mandate")
            mandate_requested = (
                isinstance(mandate_facts, dict)
                or bool(prefetched_raw_facts.get("require_mandate"))
                or MANDATE_EVENTS_PROVIDER is not None
                or bool(mandate_optin)
                or (env_of().get("CW_FLOOR_REQUIRE_MANDATE") or "").strip().lower() in ("1", "true", "yes")
            )
            if mandate_requested:
                candidate_commission_request = _build_mandate_commission_request(
                    candidate, prefetched_raw_facts, captured_source, int(stamp), repo,
                )
        candidate_order = _approved_order(
            args, candidate, role_name, role_def, captured_source,
            priority_class=pclass, exec_mode=exec_mode,
            approved_commission_request=(
                saved_order.get("approved_commission_request")
                if isinstance(saved_order, dict)
                else candidate_commission_request
            ),
        )
        saved_digests = existing.get("exec_approved_order_sha256")
        if isinstance(saved_order, dict):
            _validated_approved_order_sha256_map(saved_digests, idem_key)
            _require_same_approved_order(saved_order, candidate_order, idem_key)
            _require_same_approved_order_digests(saved_digests, saved_order, idem_key)
        else:
            _require_same_approved_order_digests(saved_digests, candidate_order, idem_key)
        if candidate_sha != saved_sha:
            raise D["Refusal"](
                "refused: launch inputs changed for existing submission key %s (field=canonical_spec; spec_digest_mismatch); nothing was sent"
                % idem_key
            )
        D["cloud_launch_again"].RETURNED.add(name)
        print("exists: returned worker %s (Floor session %s)" % (name, session_id), file=sys.stderr)
        print(_json(D["cloud_launch_again"]._launch_line(existing, existing=True)))
        return D["H"]["EXIT_OK"]

    _verify_exec_kernel()
    if check_only:
        exec_transport = None
        client = None
        cur = None
    else:
        token_provider, auth_scheme = (_exec_http_token_and_scheme() if exec_mode == "http" else (None, "bearer"))
        transport_env = dict(env_of())
        if exec_mode == "queue" and not (transport_env.get("CW_FLOOR_EXEC_QUEUE") or "").strip():
            transport_env["CW_FLOOR_EXEC_QUEUE"] = "1"
        try:
            exec_transport = build_exec_transport(token_provider=token_provider, auth_scheme=auth_scheme, env=transport_env)
        except (TransportError, CodecError) as err:
            raise D["Refusal"]("refused: generic execution transport misconfigured (%s); nothing was sent" % scrub(err, 120)) from None

        client = ExecHttpClient(transport=exec_transport, store=store)
        cur = store.get(domain_key)

    from fleetkit.exec_client.codec import canonical_spec_sha256, compute_work_id
    commission_fn = None
    refusal_meta = None
    prepared_admission = None
    approved_commission_request = None

    mandate_required_by_env = (env_of().get("CW_FLOOR_REQUIRE_MANDATE") or "").strip().lower() in ("1", "true", "yes") or bool(mandate_optin)
    mandate_meta = {}
    if (COMMISSION_FACTS_PROVIDER is not None or mandate_required_by_env) and (cur is None or cur.get("state") == "not_submitted"):
        from fleetkit.exec_client.kernel import decide_commission_check, decide_mandate_commission
        try:
            if check_only:
                spec = _build_spec(int(stamp) + hard_s)
                spec_sha256 = canonical_spec_sha256(spec)
            else:
                cached_spec, cached_sha = _load_or_save_exec_spec(
                    state, domain_key, idem_key, _build_spec, int(stamp) + hard_s, allow_create=False, caller_fingerprint=caller_fp
                )
                if cached_spec is not None:
                    spec, spec_sha256 = cached_spec, cached_sha
                else:
                    spec = _build_spec(int(stamp) + hard_s)
                    spec_sha256 = canonical_spec_sha256(spec)
        except (CodecError, FloorError, OSError) as err:
            raise D["Refusal"]("refused: could not prepare candidate launch spec (%s); nothing was sent" % scrub(err, 120)) from None
        refusal_meta = {
            "owner": owner,
            "supervisor_id": supervisor_id,
            "environment": (env_of().get("CW_FLOOR_ENVIRONMENT") or "production").strip() or "production",
            "worker": name,
            "idempotency_key": idem_key,
            "caller_fingerprint": caller_fp,
            "deadline_epoch_s": int(spec["limits"]["deadline_epoch_s"]),
        }
        last_mandate_params = [None]
        last_raw_facts = [None]
        prefetched_slot = [prefetched_raw_facts]
        def _run_commission_check():
            reused = prefetched_slot[0]
            if reused is not None:
                prefetched_slot[0] = None
                raw_facts = reused
            elif COMMISSION_FACTS_PROVIDER is not None:
                raw_facts = COMMISSION_FACTS_PROVIDER(name, repo, spec) or {}
            else:
                if isinstance(mandate_optin, dict):
                    m_repo = str(mandate_optin.get("mandate_repo") or "").strip()
                    m_id = str(mandate_optin.get("mandate_id") or "").strip()
                    m_ver = int(mandate_optin.get("grant_version") or 0)
                    m_issue = int(mandate_optin.get("mandate_issue") or getattr(args, "issue", None) or 0)
                else:
                    m_repo = (env_of().get("CW_MANDATE_ISSUE_REPO") or repo or "").strip()
                    m_id = (env_of().get("CW_MANDATE_ID") or "").strip()
                    m_ver_s = (env_of().get("CW_MANDATE_GRANT_VERSION") or "0").strip()
                    m_ver = int(m_ver_s) if m_ver_s.isdigit() else 0
                    m_issue = int(getattr(args, "issue", None) or 0)
                raw_facts = build_github_mandate_facts(
                    m_repo,
                    m_issue,
                    mandate_id=m_id,
                    grant_version=m_ver,
                    env=env_of(),
                    engine=engine,
                    repo_landing_available=bool(D["H"]["uses_spire_land"](config, repo)),
                    issue_snapshot_digest=snapshot_meta is not None,
                    snapshot_owner_logins=_snapshot_owner_logins(m_repo, config=config, env=env_of()) if snapshot_meta is not None else (),
                )
            last_raw_facts[0] = raw_facts
            current_source = _mandate_source_binding(mandate_optin, raw_facts)
            current_body = raw_facts.get("issue_body") if isinstance(raw_facts, dict) else None
            if has_captured_mandate_source and (
                current_source != captured_source or current_body != captured_source_body
            ):
                code = "snapshot_changed_before_send" if snapshot_meta is not None else "brief_issue_changed_before_send"
                return {"eligible": False, "error_code": code, "mandate_id": "", "grant_version": 0}
            base_params = _build_commission_check_params(spec, raw_facts, int(stamp))
            mandate_facts = raw_facts.get("mandate")
            require_mandate = (
                isinstance(mandate_facts, dict)
                or bool(raw_facts.get("require_mandate"))
                or MANDATE_EVENTS_PROVIDER is not None
                or mandate_required_by_env
            )
            if require_mandate:
                mf = mandate_facts if isinstance(mandate_facts, dict) else {}
                if mf.get("mandate_repo"):
                    mandate_meta["exec_mandate_repo"] = str(mf["mandate_repo"])
                if isinstance(mf.get("mandate_issue"), int) and mf["mandate_issue"] > 0:
                    mandate_meta["exec_mandate_issue"] = int(mf["mandate_issue"])
                if isinstance(raw_facts.get("source_body_sha256"), str) and raw_facts["source_body_sha256"]:
                    mandate_meta["exec_mandate_source_body_sha256"] = str(raw_facts["source_body_sha256"])
                if isinstance(raw_facts.get("snapshot_sha256"), str) and raw_facts["snapshot_sha256"]:
                    mandate_meta["exec_mandate_snapshot_sha256"] = str(raw_facts["snapshot_sha256"])
                m_params = _build_mandate_commission_request(
                    spec, raw_facts, captured_source, int(stamp), repo,
                )
                last_mandate_params[0] = m_params
                return decide_mandate_commission(m_params)
            return decide_commission_check(base_params)
        commission_fn = _run_commission_check
        try:
            pre_comm = commission_fn()
        except (KernelError, ValueError, TypeError) as err:
            raise D["CloudError"]("Floor: commissioning check failed (%s); nothing was sent" % scrub(err, 120)) from None
        if not pre_comm.get("eligible"):
            ref_code = str(pre_comm.get("error_code") or "commissioning_refused")
            if check_only:
                out_code = ref_code
            else:
                rec_dec = store.record_local_pre_send_refusal(domain_key, spec_sha256, ref_code, refusal_meta=refusal_meta)
                out_code = str(rec_dec.get("error_code") or ref_code)
            detail = _describe_mandate_ceiling_exceeded(last_mandate_params[0]) if out_code == "mandate_ceiling_exceeded" else ""
            if out_code == "child_ceiling_missing":
                detail = "the approved mandate has no child_ceiling; reissue the mandate with the approved child ceiling"
            if detail:
                raise D["Refusal"]("refused: commissioning refused (%s: %s); nothing was sent" % (scrub(out_code, 80), scrub(detail, 240)))
            raise D["Refusal"]("refused: commissioning refused (%s); nothing was sent" % scrub(out_code, 80))
        if check_only:
            rf = last_raw_facts[0] if isinstance(last_raw_facts[0], dict) else {}
            brief_obj = spec.get("brief") if isinstance(spec.get("brief"), dict) else {}
            print(_json({
                "check_only": True,
                "approval_checked": True,
                "eligible": True,
                "worker_exists": False,
                "error_code": "",
                "mandate_id": str(pre_comm.get("mandate_id") or ""),
                "grant_version": int(pre_comm.get("grant_version") or 0),
                "brief_sha256": str(brief_obj.get("sha256") or ""),
                "brief_bytes": int(brief_obj.get("bytes") or 0),
                "plan_rev": str(rf.get("requested_plan_rev") or ""),
            }))
            return D["H"]["EXIT_OK"]
        approved_commission_request = (
            json.loads(json.dumps(last_mandate_params[0], sort_keys=True, separators=(",", ":"), ensure_ascii=False))
            if isinstance(last_mandate_params[0], dict)
            else None
        )
        if captured_source["source_body_sha256"]:
            mandate_meta["exec_mandate_source_body_sha256"] = captured_source["source_body_sha256"]
        if captured_source["snapshot_sha256"]:
            mandate_meta["exec_mandate_snapshot_sha256"] = captured_source["snapshot_sha256"]
        if pre_comm.get("mandate_id") and int(pre_comm.get("grant_version") or 0) > 0:
            # Stamp opaque approval reference in client_label (matches workspec _LABEL_RE ^[A-Za-z0-9._-]{0,64}$).
            spec = dict(spec)
            spec["client_label"] = "%s.v%d" % (pre_comm["mandate_id"], int(pre_comm["grant_version"]))
            spec_sha256 = canonical_spec_sha256(spec)
        _pre_issue = getattr(args, "issue", None)
        _pre_ask_repo = str(getattr(_pre_issue, "repo", None) or (getattr(getattr(engine, "intents", None), "repo", None) if engine is not None else "") or "").strip()
        _launch_meta = {
            "worker": name,
            "reports_to": str(getattr(args, "reports_to", None) or "").strip(),
            "repo": str(repo or "").strip(),
            **({"issue_repo": _pre_ask_repo} if (_pre_issue is not None and _pre_ask_repo and "/" in _pre_ask_repo) else {}),
            "issue": int(_pre_issue) if (_pre_issue is not None and not isinstance(_pre_issue, bool)) else None,
            "idempotency_key": idem_key,
            "exec_role": role_name,
            "mandate_repo": captured_source["source_repo"],
            "mandate_issue": captured_source["source_issue"],
            "source_body_sha256": captured_source["source_body_sha256"],
            "snapshot_sha256": captured_source["snapshot_sha256"],
        }
        try:
            spec, spec_sha256 = _load_or_save_exec_spec(
                state, domain_key, idem_key, _build_spec, int(stamp) + hard_s,
                allow_create=True, caller_fingerprint=caller_fp, prebuilt_spec=spec,
                launch_meta=_launch_meta,
            )
            prepared_admission = exec_transport.prepare_admission(spec)
        except (CodecError, FloorError, TransportError, OSError) as err:
            raise D["Refusal"]("refused: could not prepare cached launch spec (%s); nothing was sent" % scrub(err, 120)) from None
    else:
        if check_only:
            try:
                spec = _build_spec(int(stamp) + hard_s)
            except (CodecError, FloorError, OSError) as err:
                raise D["Refusal"]("refused: could not prepare candidate launch spec (%s); nothing was sent" % scrub(err, 120)) from None
            _coding_wid = compute_work_id(domain_key)
            _chk_spec, _ = _prepare_launch_objective_check(args, _coding_wid, supervisor_id=supervisor_id)
            brief_obj = spec.get("brief") if isinstance(spec.get("brief"), dict) else {}
            auth_obj = spec.get("authority") if isinstance(spec.get("authority"), dict) else {}
            tgt_obj = spec.get("target") if isinstance(spec.get("target"), dict) else {}
            print(_json({
                "check_only": True,
                "approval_checked": False,
                "eligible": False,
                "worker_exists": False,
                "error_code": "",
                "mandate_id": "",
                "grant_version": 0,
                "coding_work_id": _coding_wid,
                "brief_sha256": str(brief_obj.get("sha256") or ""),
                "brief_bytes": int(brief_obj.get("bytes") or 0),
                "plan_rev": "",
                "landing_policy": str(auth_obj.get("landing_policy") or ""),
                "landing_destination": str(tgt_obj.get("landing_destination") or ""),
                "objective_check_sha256": str((_chk_spec or {}).get("spec_sha256") or ""),
                "objective_check_supervisor_id": str((_chk_spec or {}).get("supervisor_id") or ""),
                "floor_ceiling_checked": False,
                "floor_ceiling_note": "Floor's own permission limits are only checked by Floor",
            }))
            return D["H"]["EXIT_OK"]
        _pre_issue = getattr(args, "issue", None)
        _pre_ask_repo = str(getattr(_pre_issue, "repo", None) or (getattr(getattr(engine, "intents", None), "repo", None) if engine is not None else "") or "").strip()
        _launch_meta = {
            "worker": name,
            "reports_to": str(getattr(args, "reports_to", None) or "").strip(),
            "repo": str(repo or "").strip(),
            **({"issue_repo": _pre_ask_repo} if (_pre_issue is not None and _pre_ask_repo and "/" in _pre_ask_repo) else {}),
            "issue": int(_pre_issue) if (_pre_issue is not None and not isinstance(_pre_issue, bool)) else None,
            "idempotency_key": idem_key,
            "exec_role": role_name,
            "mandate_repo": captured_source["source_repo"],
            "mandate_issue": captured_source["source_issue"],
            "source_body_sha256": captured_source["source_body_sha256"],
            "snapshot_sha256": captured_source["snapshot_sha256"],
        }
        try:
            spec, spec_sha256 = _load_or_save_exec_spec(
                state, domain_key, idem_key, _build_spec, int(stamp) + hard_s,
                allow_create=(cur is None or cur.get("state") == "not_submitted"),
                caller_fingerprint=caller_fp,
                launch_meta=_launch_meta,
            )
            if spec is None and cur is not None:
                spec_sha256 = str(cur.get("spec_sha256") or "")
        except (CodecError, FloorError, OSError) as err:
            raise D["Refusal"]("refused: could not prepare cached launch spec (%s); nothing was sent" % scrub(err, 120)) from None

    saved_approved_order = _cached_exec_approved_order(state, domain_key)
    if (
        isinstance(cur, dict)
        and str(cur.get("state") or "") in (
            "not_submitted", "pending", "queued", "transport_queued", "in_flight", "indeterminate", "admitted"
        )
        and not isinstance(saved_approved_order, dict)
    ):
        raise D["Refusal"](
            "refused: approved_order_missing_for_existing_submission; recovery duty required; nothing was sent"
        )
    candidate_approved_order = _approved_order(
        args, spec, role_name, role_def, captured_source,
        priority_class=pclass, exec_mode=exec_mode,
        approved_commission_request=(
            saved_approved_order.get("approved_commission_request")
            if isinstance(saved_approved_order, dict)
            else approved_commission_request
        ),
    )
    if isinstance(saved_approved_order, dict):
        _require_same_approved_order(saved_approved_order, candidate_approved_order, idem_key)
    else:
        saved_approved_order = candidate_approved_order
        _save_exec_approved_order(state, domain_key, saved_approved_order)

    obj_check_spec, obj_check_red_ev = _prepare_launch_objective_check(args, compute_work_id(domain_key), supervisor_id=supervisor_id)
    if obj_check_spec is not None and not hasattr(exec_transport, "submit_objective_check"):
        raise D["Refusal"]("refused: --objective-check-cmd requires workspec queue transport (submit_objective_check unavailable); nothing was sent")

    def build_persisted_record(candidate_work_id):
        spec_label = str(spec.get("client_label") or "")
        rec_env = (env_of().get("CW_FLOOR_ENVIRONMENT") or "production").strip() or "production"
        obj_check_meta = (
            {
                "exec_objective_check_status": "registered",
                "exec_objective_check_sha256": str(obj_check_spec["spec_sha256"]),
                "exec_objective_check_red_evidence": obj_check_red_ev,
                "exec_objective_check_red_evidence_note": "given by the requester, not verified",
            }
            if obj_check_spec is not None else {"exec_objective_check_status": "no_check_given"}
        )
        rec_queue_url = (env_of().get("CW_FLOOR_EXEC_QUEUE_URL") or env_of().get("CW_FLOOR_QUEUE_URL") or "").strip()
        rec_blob_url = (env_of().get("CW_FLOOR_EXEC_BLOB_URL") or "").strip()
        candidate = {"worker": name, "backend": "floor", "exec_transport": exec_mode, "exec_role": role_name,
                  "exec_owner": owner, "exec_supervisor_id": supervisor_id, "exec_environment": rec_env,
                  "exec_idempotency_key": idem_key, "exec_spec_sha256": spec_sha256,
                  "exec_caller_fingerprint": caller_fp,
                  "exec_approved_order_sha256": _approved_order_sha256_map(saved_approved_order),
                  "exec_deadline_epoch_s": int(spec["limits"]["deadline_epoch_s"]), "exec_domain_key": domain_key,
                  **({"floor_queue_url": rec_queue_url} if rec_queue_url else {}),
                  **({"floor_blob_url": rec_blob_url} if rec_blob_url else {}),
                  **({"mode": "orchestrator"} if (args.agent in NOT_AUTHORS or role_name in NOT_AUTHORS) else {}),
                  **({"exec_client_label": spec_label} if spec_label else {}),
                  **obj_check_meta, **mandate_meta,
                  "session": session_id, "work_id": str(candidate_work_id or ""), "runtime_id": "floor/" + session_id,
                  "url": ENDPOINT_URL, "seq": 1, "repo": repo, "branch": branch, "base": base,
                  "agent": args.agent, "priority_class": pclass,
                  **({"preview": True} if preview else {}),
                  "idle_deadline": _stamp(idle_s, stamp), "hard_deadline": _stamp(hard_s, stamp),
                  "started_at": int(stamp), "summary": brief_summary(brief, name)}
        if getattr(args, "reports_to", None):
            candidate["reports_to"] = args.reports_to
        if isinstance(getattr(args, "shape", None), str) and args.shape:
            candidate["shape"] = args.shape
        issue_value = getattr(args, "issue", None)
        candidate["issue"] = None if issue_value is None else int(issue_value)
        ask_repo = str(getattr(issue_value, "repo", None) or (getattr(getattr(engine, "intents", None), "repo", None) if engine is not None else "") or "").strip()
        if candidate["issue"] is not None and ask_repo and "/" in ask_repo:
            candidate["issue_repo"] = ask_repo
        labels = D["cloud_pr_labels"].labels_of(args)
        if labels:
            candidate["pr_labels"] = labels
        if snapshot_meta is not None:
            candidate["issue_body_sha"] = hashlib.sha256(snapshot_meta[2].encode("utf-8")).hexdigest()
            candidate["post_results_to_issue"] = True
            if snapshot_meta[0]:
                candidate["issue_repo"] = str(snapshot_meta[0]).strip()
            if len(snapshot_meta) >= 4 and snapshot_meta[3]:
                candidate["issue_snapshot_updated_at"] = str(snapshot_meta[3]).strip()
            if len(snapshot_meta) >= 5 and isinstance(snapshot_meta[4], list):
                candidate["issue_snapshot_comment_ids"] = [str(x).strip() for x in snapshot_meta[4] if str(x).strip()]
            if len(snapshot_meta) >= 6 and snapshot_meta[5]:
                candidate["issue_snapshot_sha256"] = str(snapshot_meta[5])
        return candidate

    try:
        D["validate_record_size"](build_persisted_record(
            str((cur or {}).get("work_id") or "") or compute_work_id(domain_key)
        ))
    except D["CloudError"] as err:
        raise D["Refusal"]("refused: record_capacity_preflight_failed (%s); nothing was sent" % scrub(err, 120)) from None

    try:
        cur = store.get(domain_key)
        if cur is not None and cur.get("state") in ("indeterminate", "transport_queued", "in_flight"):
            rec = client.reconcile(idem_key, domain_key, spec_sha256 or str(cur.get("spec_sha256") or ""))
            dec = rec["decision"]
            if dec.get("action") == "reject" or dec.get("error_code"):
                err_code = dec.get("error_code") or "rejected"
                if dec.get("next_state") == "indeterminate" and err_code == "ambiguous_dispatch_no_replay":
                    raise D["CloudError"]("Floor: submission %s is indeterminate (not confirmed by lookup; never resent)" % idem_key)
                raise D["CloudError"]("Floor: submission %s reconciliation rejected (%s)" % (idem_key, scrub(err_code, 80)))
            work_id = dec.get("work_id") or ""
            if dec.get("next_state") != "admitted" or not work_id:
                raise D["CloudError"]("Floor: submission %s is indeterminate (not confirmed by lookup; never resent)" % idem_key)
            confirmed_sha = (rec.get("lookup") or {}).get("spec_sha256")
            if isinstance(confirmed_sha, str) and len(confirmed_sha) == 64:
                spec_sha256 = confirmed_sha
        else:
            if refusal_meta is None:
                refusal_meta = {
                    "owner": owner,
                    "supervisor_id": supervisor_id,
                    "environment": (env_of().get("CW_FLOOR_ENVIRONMENT") or "production").strip() or "production",
                    "worker": name,
                    "idempotency_key": idem_key,
                    "caller_fingerprint": caller_fp,
                    "deadline_epoch_s": int(spec["limits"]["deadline_epoch_s"]),
                }
            if obj_check_spec is not None:
                from fleetkit.exec_client.lifecycle import submit_objective_check_before_coding

                _chk_reply, submitted = submit_objective_check_before_coding(
                    exec_transport.submit_objective_check,
                    lambda _s: client.submit(
                        _s, domain_key,
                        commission_check=commission_fn,
                        refusal_meta=refusal_meta,
                        prepared=prepared_admission,
                    ),
                    obj_check_spec,
                    spec,
                )
            else:
                submitted = client.submit(
                    spec, domain_key,
                    commission_check=commission_fn,
                    refusal_meta=refusal_meta,
                    prepared=prepared_admission,
                )
            dec = submitted["decision"]
            next_state = dec.get("next_state")
            err_code = dec.get("error_code") or ""
            if next_state in ("rejected", "not_submitted") and commission_fn is None:
                _remove_exec_spec(state, domain_key)
            if dec.get("action") == "reject" or err_code:
                if next_state == "indeterminate":
                    raise D["CloudError"]("Floor: submission %s is indeterminate (lost reply; never resent; re-run launch to reconcile)" % idem_key)
                if err_code == "sign_in_required":
                    raise D["CloudError"]("Floor: sign in again (HTTP 401); nothing was lost and the worker name is free to retry")
                if commission_fn is not None and next_state == "rejected" and not submitted.get("http_called"):
                    raise D["Refusal"]("refused: commissioning refused (%s); nothing was sent" % scrub(err_code or "commissioning_refused", 80))
                raise D["CloudError"]("Floor: admission rejected (%s)" % scrub(err_code or "rejected", 80))
            work_id = submitted.get("work_id") or dec.get("work_id") or ""
            if next_state == "indeterminate":
                raise D["CloudError"]("Floor: submission %s is indeterminate (lost reply; never resent; re-run launch to reconcile)" % idem_key)
            if exec_mode == "queue" and next_state == "transport_queued":
                work_id = work_id or ""
                if not work_id and hasattr(exec_transport, "lookup_by_idempotency_key"):
                    try:
                        _confirm_s = max(0.0, float((env_of().get("CW_FLOOR_LAUNCH_CONFIRM_S") or "2.0").strip()))
                    except ValueError:
                        _confirm_s = 2.0
                    _confirm_deadline = time.monotonic() + _confirm_s
                    while True:
                        try:
                            _lk = exec_transport.lookup_by_idempotency_key(idem_key)
                        except Exception:
                            _lk = None
                        if isinstance(_lk, dict):
                            _lstat = str(_lk.get("lookup_status") or "").strip()
                            if _lstat == "rejected":
                                _lerr = str(_lk.get("error_code") or "workspec_rejected").strip()
                                _remove_exec_spec(state, domain_key)
                                raise D["CloudError"]("Floor: admission rejected (%s)" % scrub(_lerr, 80))
                            if _lstat == "admitted" and str(_lk.get("work_id") or "").strip():
                                work_id = str(_lk.get("work_id") or "").strip()
                                break
                            if _lstat != "pending_or_unknown":
                                break
                        else:
                            break
                        if time.monotonic() >= _confirm_deadline:
                            break
                        time.sleep(min(0.4, max(0.05, _confirm_deadline - time.monotonic())))
                    if not work_id:
                        print(
                            "%s: notice: launch queued (Floor admission not yet confirmed; daemon will reconcile)" % (D["H"]["PROG"],),
                            file=sys.stderr,
                        )
            elif next_state != "admitted" or not work_id:
                raise D["CloudError"]("Floor: admission rejected (%s)" % scrub(err_code or "rejected", 80))
    except KernelError as err:
        raise D["CloudError"]("Floor: generic execution kernel failed during submission (%s); check submission state before retrying" % scrub(err, 120)) from None
    except (TransportError, CodecError, RoleCatalogError) as err:
        raise D["CloudError"]("Floor: %s" % scrub(err, 120)) from None

    if work_id:
        _record_exec_spec_work_id(state, domain_key, work_id)

    if obj_check_spec is None:
        print(
            "%s: notice: objective_check=no_check_given (landing will NOT be automatically checked; "
            "pass --objective-check-cmd and --objective-check-red-evidence to attach one)" % (D["H"]["PROG"],),
            file=sys.stderr,
        )
    else:
        print(
            "%s: objective_check=registered (spec_sha256=%s, coding_work_id=%s, "
            "red_evidence=%s [given by the requester, not verified])"
            % (D["H"]["PROG"], obj_check_spec["spec_sha256"], obj_check_spec["coding_work_id"], scrub(obj_check_red_ev, 120)),
            file=sys.stderr,
        )
    record = build_persisted_record(work_id)
    try:
        D["save_record"](state, record)
        if snapshot_meta is not None:
            record_caretaker_initial_body_sha(state, name, snapshot_meta[0], snapshot_meta[1], snapshot_meta[2], now=stamp)
        if switchboard_authority() == "cluster":
            call_switchboard_v1("/v1/cloud-record", {"worker": record["worker"], "record": D["relay_record"](record)})
    except (D["CloudError"], FloorError, OSError) as err:
        raise LaunchError("Floor accepted the work %s but its record could not be stored (%s); launch again to finish: the same work is returned" % (work_id, scrub(err, 80))) from None
    D["_audit"](engine, "cloud.created", name, {"runtime_id": record["runtime_id"], "backend": "floor", "exec_transport": exec_mode, "idle_deadline": record["idle_deadline"], "hard_deadline": record["hard_deadline"]})
    D["_registry_note"](engine, "upsert", state, name, {"session": session_id, "repo": repo, "role": getattr(args, "role", None), "kind": "cloud", "run_id": work_id, "state": "working"}, address=ENDPOINT_URL)
    print(_json(D["cloud_launch_again"]._launch_line(record)))
    return D["H"]["EXIT_OK"]

_PLACEHOLDER_RED_EVIDENCE = frozenset({
    "tbd", "todo", "none", "n/a", "na", "placeholder", "fake", "test", "xxx", "...", "null", "unknown", "pending",
})


def _prepare_launch_objective_check(args, coding_work_id, supervisor_id=None):
    """Parse and strictly validate optional `--objective-check-*` launch flags BEFORE anything is sent.

    Enforces:
    - `--objective-check-file` and `--objective-check-red-evidence` require `--objective-check-cmd`.
    - `--objective-check-cmd` requires a non-placeholder `--objective-check-red-evidence`
      (recorded as given by the requester, not verified).
    - Builds and validates the closed `workspec.objective_check.v1` payload (including 32 KiB queue cap).
    """
    from fleetkit.exec_client.codec import build_objective_check_spec

    cmd = getattr(args, "objective_check_cmd", None)
    raw_files = getattr(args, "objective_check_files", None) or []
    red_ev = str(getattr(args, "objective_check_red_evidence", None) or "").strip()
    timeout_s = getattr(args, "objective_check_timeout", 300)
    if timeout_s is None:
        timeout_s = 300

    if not cmd:
        if raw_files or red_ev:
            raise D["Refusal"]("refused: --objective-check-file and --objective-check-red-evidence require --objective-check-cmd; nothing was sent")
        return None, ""
    cmd_s = str(cmd).strip()
    if not cmd_s:
        raise D["Refusal"]("refused: --objective-check-cmd must not be empty; nothing was sent")
    try:
        _bn = subprocess.run(["bash", "-n"], input=cmd_s + "\n", text=True, capture_output=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise D["Refusal"]("refused: could not syntax-check --objective-check-cmd with bash -n (%s); nothing was sent" % scrub(exc, 80)) from None
    if _bn.returncode != 0:
        _err_line = ((_bn.stderr or _bn.stdout or "").strip().splitlines() or ["syntax error"])[0]
        raise D["Refusal"]("refused: --objective-check-cmd failed bash -n syntax check (%s); nothing was sent" % scrub(_err_line, 160))
    red_norm = red_ev.lower().strip("<>[]()\"' ")
    if not red_ev or len(red_norm) < 4 or red_norm in _PLACEHOLDER_RED_EVIDENCE or red_ev.startswith("<") and red_ev.endswith(">"):
        raise D["Refusal"](
            "refused: --objective-check-cmd requires a concrete non-placeholder --objective-check-red-evidence "
            "(given by the requester, not verified) proving the check was red once before coding; nothing was sent"
        )

    check_files = []
    for item in raw_files:
        if not isinstance(item, str) or "=" not in item:
            raise D["Refusal"]("refused: --objective-check-file must be RELPATH=LOCALPATH, got %r; nothing was sent" % (item,))
        rel_p, local_p = item.split("=", 1)
        rel_p, local_p = rel_p.strip(), local_p.strip()
        if not rel_p or not local_p:
            raise D["Refusal"]("refused: --objective-check-file must be RELPATH=LOCALPATH; nothing was sent")
        try:
            with open(local_p, "rb") as _fh:
                raw_bytes = _fh.read()
        except OSError as exc:
            raise D["Refusal"]("refused: could not read --objective-check-file %s (%s); nothing was sent" % (scrub(local_p, 80), scrub(exc, 80))) from None
        check_files.append((rel_p, raw_bytes))

    try:
        spec = build_objective_check_spec(
            coding_work_id,
            cmd_s,
            timeout_seconds=int(timeout_s),
            check_files=check_files,
            supervisor_id=supervisor_id,
        )
    except (CodecError, ValueError, TypeError) as err:
        raise D["Refusal"]("refused: invalid objective check spec (%s); nothing was sent" % scrub(err, 120)) from None
    return spec, red_ev


def launch_floor(args, runner, now, reserve, repo, branch, inner):
    """The Floor half of `launch --cloud`: everything is checked before the one submit, and the record is written only after Floor accepted it."""
    LaunchError, name = D["H"]["LaunchError"], args.name
    check_only = bool(getattr(args, "check", False))
    brief_from_issue = bool(getattr(args, "brief_from_issue", False))
    snapshot_issue = bool(getattr(args, "snapshot_issue", False))
    if brief_from_issue and getattr(args, "brief_file", None) is not None:
        raise D["Refusal"]("refused: --brief-from-issue and --brief-file do not combine; nothing was sent")
    if snapshot_issue and getattr(args, "brief_file", None) is not None:
        raise D["Refusal"]("refused: --snapshot-issue and --brief-file do not combine; nothing was sent")
    if snapshot_issue and brief_from_issue:
        raise D["Refusal"]("refused: --snapshot-issue and --brief-from-issue do not combine; nothing was sent")
    engine, state, config = D["H"]["build_engine"](runner, now, "cli")
    opted_in, opt_mid, opt_ver, opt_repo = _resolve_launch_mandate_optin(args, env_of())
    mandate_optin = {"mandate_id": opt_mid, "grant_version": opt_ver, "mandate_repo": opt_repo, "mandate_issue": int(getattr(args, "issue", None) or 0)} if opted_in else None
    mandate_required = (env_of().get("CW_FLOOR_REQUIRE_MANDATE") or "").strip().lower() in ("1", "true", "yes") or bool(mandate_optin)
    # Restore mandate identity before choosing/reading a brief.  This closes the
    # flagless re-launch path: a file cannot bypass a mandate recorded on the worker.
    early_existing = D["load_record"](state, name)
    if early_existing is not None and is_exec_http(early_existing) and (early_existing.get("exec_client_label") or early_existing.get("exec_mandate_repo")):
        rec_mid, rec_ver = _parse_client_label_mandate(early_existing.get("exec_client_label"))
        rec_repo = str(early_existing.get("exec_mandate_repo") or "").strip()
        rec_issue_raw = early_existing.get("exec_mandate_issue") if early_existing.get("exec_mandate_issue") is not None else early_existing.get("issue")
        rec_issue_ok = isinstance(rec_issue_raw, int) and not isinstance(rec_issue_raw, bool) and rec_issue_raw > 0
        if not rec_mid or rec_ver <= 0 or "/" not in rec_repo or not rec_issue_ok:
            raise D["Refusal"]("refused: existing approval record for worker %s is incomplete; nothing was sent" % name)
        if opted_in and (opt_mid, opt_ver, opt_repo, int(getattr(args, "issue", None) or 0)) != (rec_mid, rec_ver, rec_repo, int(rec_issue_raw)):
            raise D["Refusal"]("refused: re-launch approval flags differ from existing record for worker %s; nothing was sent" % name)
        mandate_optin = {"mandate_id": rec_mid, "grant_version": rec_ver, "mandate_repo": rec_repo, "mandate_issue": int(rec_issue_raw)}
        mandate_required = True
    if mandate_required and not (brief_from_issue or snapshot_issue):
        raise D["Refusal"](
            "refused: mandate launches require --brief-from-issue or --snapshot-issue; local, stdin, or --brief-file text is not an approved exact source; nothing was sent"
        )
    prefetched_raw_facts = None
    snapshot_meta = None
    if snapshot_issue and early_existing is not None:
        saved_dk = early_existing.get("exec_domain_key")
        saved_snapshot_order = (
            _cached_exec_approved_order(state, saved_dk)
            if isinstance(saved_dk, str) and saved_dk
            else None
        )
        if not isinstance(saved_snapshot_order, dict):
            raise D["Refusal"](
                "refused: existing mandate snapshot cannot prove its saved approved bytes without exec-spec-cache.json (field=canonical_spec); nothing was sent"
            )
    if brief_from_issue:
        issue_val = getattr(args, "issue", None)
        if not isinstance(issue_val, int) or isinstance(issue_val, bool) or issue_val <= 0:
            raise D["Refusal"]("refused: --brief-from-issue requires --issue N; nothing was sent")
        if isinstance(mandate_optin, dict):
            m_repo = str(mandate_optin.get("mandate_repo") or "").strip()
            m_id = str(mandate_optin.get("mandate_id") or "").strip()
            m_ver = int(mandate_optin.get("grant_version") or 0)
            m_issue = int(mandate_optin.get("mandate_issue") or issue_val)
        else:
            m_repo = (env_of().get("CW_MANDATE_ISSUE_REPO") or repo or "").strip()
            m_id = (env_of().get("CW_MANDATE_ID") or "").strip()
            m_ver_s = (env_of().get("CW_MANDATE_GRANT_VERSION") or "0").strip()
            m_ver = int(m_ver_s) if m_ver_s.isdigit() else 0
            m_issue = int(issue_val)
        prefetched_raw_facts = build_github_mandate_facts(
            m_repo,
            m_issue,
            mandate_id=m_id,
            grant_version=m_ver,
            env=env_of(),
            engine=engine,
            repo_landing_available=bool(D["H"]["uses_spire_land"](config, repo)),
        )
        brief = extract_brief_from_issue_body(prefetched_raw_facts.get("issue_body"))
    elif snapshot_issue:
        issue_val = getattr(args, "issue", None)
        if not isinstance(issue_val, int) or isinstance(issue_val, bool) or issue_val <= 0:
            raise D["Refusal"]("refused: --snapshot-issue requires --issue N; nothing was sent")
        snap_repo = str((mandate_optin or {}).get("mandate_repo") or repo or "").strip()
        gh_env = None
        if engine is not None and getattr(engine, "accounts", None) is not None:
            gh_env = engine.accounts.env_for(snap_repo)
        gh_bin = str((config or {}).get("gh") or "gh")
        _snap_res = _fetch_github_issue_snapshot(
            snap_repo, int(issue_val), gh_bin=gh_bin, runner=runner, gh_env=gh_env,
            return_updated_at=True,
        )
        if len(_snap_res) == 4:
            issue_title, issue_body, gh_comments, issue_updated_at = _snap_res
        else:
            issue_title, issue_body, gh_comments = _snap_res
            issue_updated_at = ""
        owners = _snapshot_owner_logins(snap_repo, config=config, env=env_of())
        brief = build_issue_snapshot_brief(
            snap_repo, int(issue_val), issue_body, gh_comments,
            fetched_at=rfc3339(now()), owner_logins=owners, title=issue_title,
        )
        snapshot_sha = issue_snapshot_brief_sha256(brief)
        prefetched_raw_facts = build_github_mandate_facts(
            snap_repo,
            int(issue_val),
            mandate_id=str((mandate_optin or {}).get("mandate_id") or ""),
            grant_version=int((mandate_optin or {}).get("grant_version") or 0),
            env=env_of(),
            engine=engine,
            repo_landing_available=bool(D["H"]["uses_spire_land"](config, repo)),
            issue_snapshot=(issue_title, issue_body, gh_comments),
            issue_snapshot_sha256=snapshot_sha,
        ) if mandate_required else None
        _snap_cids = [str(c["id"]).strip() for c in (gh_comments or []) if isinstance(c, dict) and c.get("id") is not None and str(c.get("id")).strip()]
        snapshot_meta = (snap_repo, int(issue_val), issue_body, str(issue_updated_at or "").strip(), _snap_cids, snapshot_sha)
    else:
        brief = D["H"]["read_brief"](args.brief_file, sys.stdin)
    if mandate_required:
        if early_existing is not None and (early_existing.get("exec_client_label") or early_existing.get("exec_mandate_repo")):
            saved_dk = early_existing.get("exec_domain_key")
            saved_order = _cached_exec_approved_order(state, saved_dk) if isinstance(saved_dk, str) and saved_dk else None
            current_source = _mandate_source_binding(mandate_optin, prefetched_raw_facts, snapshot_meta)
            if isinstance(saved_order, dict) and isinstance(saved_order.get("source_binding"), dict):
                stored_source = saved_order["source_binding"]
            else:
                stored_source = {
                    "source_repo": str(early_existing.get("exec_mandate_repo") or ""),
                    "source_issue": int(early_existing.get("exec_mandate_issue") or early_existing.get("issue") or 0),
                    "source_body_sha256": str(early_existing.get("exec_mandate_source_body_sha256") or ""),
                    "snapshot_sha256": str(early_existing.get("exec_mandate_snapshot_sha256") or ""),
                }
            for field in ("source_repo", "source_issue", "source_body_sha256"):
                if not stored_source.get(field) or stored_source.get(field) != current_source.get(field):
                    raise D["Refusal"](
                        "refused: existing mandate record cannot prove the exact captured source (field=source_binding.%s); nothing was sent"
                        % field
                    )
            if snapshot_issue:
                saved_spec = (saved_order or {}).get("canonical_spec") if isinstance(saved_order, dict) else None
                saved_brief = (saved_spec.get("brief") or {}).get("text") if isinstance(saved_spec, dict) else None
                saved_snapshot_sha = str(stored_source.get("snapshot_sha256") or "")
                if not isinstance(saved_brief, str) or not saved_snapshot_sha:
                    raise D["Refusal"](
                        "refused: existing mandate snapshot cannot prove its saved approved bytes (field=canonical_spec.brief.text); nothing was sent"
                    )
                # Title and comment drift after approval is not new authority. Reuse the exact
                # saved bytes; only the issue body/source identity above must still match live.
                brief = saved_brief
                if isinstance(prefetched_raw_facts, dict):
                    prefetched_raw_facts = dict(prefetched_raw_facts, snapshot_sha256=saved_snapshot_sha)
                if snapshot_meta is not None:
                    snapshot_meta = (
                        snapshot_meta[0], snapshot_meta[1], snapshot_meta[2], snapshot_meta[3],
                        snapshot_meta[4], saved_snapshot_sha,
                    )
        captured_source = _mandate_source_binding(mandate_optin, prefetched_raw_facts, snapshot_meta)
        if not (
            captured_source["source_repo"]
            and captured_source["source_issue"] > 0
            and captured_source["source_body_sha256"]
        ):
            raise D["Refusal"]("refused: mandate source capture is incomplete; nothing was sent")
        if snapshot_issue and not captured_source["snapshot_sha256"]:
            raise D["Refusal"]("refused: mandate snapshot digest capture is incomplete; nothing was sent")
        if early_existing is not None and (early_existing.get("exec_client_label") or early_existing.get("exec_mandate_repo")):
            saved_dk = early_existing.get("exec_domain_key")
            saved_order = _cached_exec_approved_order(state, saved_dk) if isinstance(saved_dk, str) and saved_dk else None
            stored_source = saved_order.get("source_binding") if isinstance(saved_order, dict) else None
            if not isinstance(stored_source, dict):
                stored_source = {
                    "source_repo": str(early_existing.get("exec_mandate_repo") or ""),
                    "source_issue": int(early_existing.get("exec_mandate_issue") or early_existing.get("issue") or 0),
                    "source_body_sha256": str(early_existing.get("exec_mandate_source_body_sha256") or ""),
                    "snapshot_sha256": str(early_existing.get("exec_mandate_snapshot_sha256") or ""),
                }
            if not stored_source.get("source_body_sha256") or stored_source != captured_source:
                field = "snapshot_sha256" if snapshot_issue and stored_source.get("snapshot_sha256") != captured_source.get("snapshot_sha256") else "source_binding"
                raise D["Refusal"](
                    "refused: existing mandate record cannot prove the exact captured source; reissue or use the exact original snapshot (field=%s); nothing was sent"
                    % field
                )
    args.brief_text = brief
    check_floor_admission(args, repo, brief, config)
    if not re.fullmatch(r"[a-z][a-z0-9]*-[0-9]+-[a-z0-9]+(?:-[a-z0-9]+){0,3}", str(name or "")):
        print("%s: warning: worker name %s does not follow <repo-short>-<issue>-<slug> (e.g. fk-1011-orders-in-context)" % (D["H"]["PROG"], name), file=sys.stderr)
    pclass = check_priority_tier(args, engine, runner, now, repo=repo, config=config)
    D["check_allowed"](repo)
    D["cloud_pr_labels"].cloud_base.check(args)   # a base that is not a branch name is refused before anything is sent
    if not check_only:
        reserve(state)
    existing = early_existing
    if existing is not None and not is_floor(existing):
        if check_only:
            raise D["Refusal"]("refused: --check is not supported on legacy pod record %s; nothing was sent" % name)
        return inner(args, runner, now, reserve)   # a name that holds a pod: the old launch-again rules answer
    who = floor_who()
    session_id = existing.get("session") if existing else None
    session_id = session_id if isinstance(session_id, str) and session_id else session_key(who, name, repo)
    base = getattr(args, "base", None) or "main"
    exec_mode = exec_transport_mode()
    if opted_in and exec_mode == "legacy":
        exec_mode = "queue"
    if existing is not None and is_exec_http(existing) and (existing.get("exec_client_label") or existing.get("exec_mandate_repo")):
        # Re-launch of a mandate-labelled record MUST stay on the new path AND enforce the record's approval
        # (never skip approval check when flags are omitted; refuse if record is incomplete or flags differ).
        if COMMISSION_FACTS_PROVIDER is None:
            rec_mid, rec_ver = _parse_client_label_mandate(existing.get("exec_client_label"))
            rec_repo = str(existing.get("exec_mandate_repo") or "").strip()
            rec_issue_raw = existing.get("exec_mandate_issue") if existing.get("exec_mandate_issue") is not None else existing.get("issue")
            rec_issue_ok = isinstance(rec_issue_raw, int) and not isinstance(rec_issue_raw, bool) and rec_issue_raw > 0
            if not rec_mid or rec_ver <= 0 or "/" not in rec_repo or not rec_issue_ok:
                raise D["Refusal"]("refused: existing approval record for worker %s is incomplete; nothing was sent" % name)
            if opted_in:
                if (opt_mid, opt_ver, opt_repo, int(getattr(args, "issue", None) or 0)) != (rec_mid, rec_ver, rec_repo, int(rec_issue_raw)):
                    raise D["Refusal"]("refused: re-launch approval flags differ from existing record for worker %s; nothing was sent" % name)
            else:
                mandate_optin = {"mandate_id": rec_mid, "grant_version": rec_ver, "mandate_repo": rec_repo, "mandate_issue": int(rec_issue_raw)}
        if exec_mode == "legacy":
            exec_mode = str(existing.get("exec_transport") or "queue")
    if exec_mode in ("http", "queue"):
        return _launch_floor_exec_http(args, engine, state, config, now, repo, branch, base, who, session_id, existing, brief, pclass, exec_mode=exec_mode, mandate_optin=mandate_optin, check_only=check_only, prefetched_raw_facts=prefetched_raw_facts, snapshot_meta=snapshot_meta)
    if check_only:
        raise D["Refusal"]("refused: --check requires workspec queue/http mode or --mandate-id; nothing was sent")
    if existing is not None and is_exec_http(existing):
        raise D["Refusal"]("refused: worker %s already exists on exec_transport=%s; cannot relaunch with CW_FLOOR_EXEC_HTTP/CW_FLOOR_EXEC_QUEUE off; nothing was sent" % (name, existing.get("exec_transport")))
    mode = verify_mode(args, brief)
    extra = {"mode": mode, "env": {"FLOOR_WORKFLOW": mode}} if mode else {}
    # Floor persists the supervisor at admission, before the local record exists.
    if mode == "verify-only" and getattr(args, "reports_to", None):
        extra["reports_to"] = args.reports_to
    if mode in AGENT_MODES:
        extra["env"]["FLOOR_PROFILE"] = mode
        cval = getattr(args, "charter", None) or getattr(args, "issue", None)
        if mode == "orchestrator" and cval is not None:
            cs = str(cval).strip().lstrip("#")
            if not (cs.isdigit() or re.fullmatch(r"[^/#\s]+/[^/#\s]+#\d+", cs)): raise FloorError("charter must be an issue number or owner/repo#N, not %s" % scrub(cs, 60))
            extra["env"]["FLOOR_CHARTER"] = cs if "#" in cs else "%s#%s" % (repo, cs)   # a verify launch: Floor runs it on the heavy executor, nothing is translated to author commits
    preview = bool(getattr(args, "preview", False))
    legacy_idle_s = _seconds(getattr(args, "idle", None), 3600, flag="--idle")
    legacy_hard_s = _seconds(getattr(args, "hard", None), 8 * 3600, flag="--hard")
    extra.update(**({"priority_class": pclass} if pclass != "production" else {}), **({"preview": True} if preview else {}))
    answer = submit_work(who, launch_key(who, session_id), session_id=session_id, repo=repo, ref=base, branch=branch, title=name,
                         brief=str(brief or "") if mode else translate_brief(brief, repo, branch, base), **extra)
    work_id = answer.get("work_id") if isinstance(answer, dict) else None
    if not isinstance(work_id, str) or not work_id: raise D["CloudError"]("Floor: the answer to the submit names no work")
    returned_sid = (answer.get("session_id") or answer.get("session")) if isinstance(answer, dict) else None
    if isinstance(returned_sid, str) and returned_sid.strip():
        session_id = returned_sid.strip()
    if existing is not None:   # a second launch of the name: the same work, nothing new
        D["cloud_launch_again"].RETURNED.add(name)
        print("exists: returned worker %s (Floor session %s)" % (name, session_id), file=sys.stderr)
        print(_json(D["cloud_launch_again"]._launch_line(existing, existing=True)))
        return D["H"]["EXIT_OK"]
    stamp = now()
    _legacy_queue_url = (env_of().get("CW_FLOOR_QUEUE_URL") or "").strip()
    record = {"worker": name, "backend": "floor", "session": session_id, "work_id": work_id, "runtime_id": "floor/" + session_id, "url": ENDPOINT_URL,
              "seq": 1, "repo": repo, "branch": branch, "base": base, "agent": args.agent, **({"mode": mode} if mode else {}), "priority_class": pclass, **({"preview": True} if preview else {}),
              **({"floor_queue_url": _legacy_queue_url} if _legacy_queue_url else {}),
              "exec_deadline_epoch_s": int(stamp) + int(legacy_hard_s),
              "idle_deadline": _stamp(legacy_idle_s, stamp), "hard_deadline": _stamp(legacy_hard_s, stamp),
              "started_at": int(stamp), "summary": brief_summary(brief, name),
              **({"stopped_audited": True} if mode in AGENT_MODES else {})}
    if getattr(args, "reports_to", None): record.update(reports_to=args.reports_to)
    if isinstance(getattr(args, "shape", None), str) and args.shape: record["shape"] = args.shape
    issue = getattr(args, "issue", None)
    record["issue"] = None if issue is None else int(issue)
    labels = D["cloud_pr_labels"].labels_of(args)   # the labels only: the base is already in the record, and the setup text of the pods is not touched
    if labels: record["pr_labels"] = labels
    if snapshot_meta is not None:
        record["issue_body_sha"] = hashlib.sha256(snapshot_meta[2].encode("utf-8")).hexdigest()
        record["post_results_to_issue"] = True
        if snapshot_meta[0]:
            record["issue_repo"] = str(snapshot_meta[0]).strip()
        if len(snapshot_meta) >= 4 and snapshot_meta[3]:
            record["issue_snapshot_updated_at"] = str(snapshot_meta[3]).strip()
        if len(snapshot_meta) >= 5 and isinstance(snapshot_meta[4], list):
            record["issue_snapshot_comment_ids"] = [str(x).strip() for x in snapshot_meta[4] if str(x).strip()]
    try:
        D["save_record"](state, record)
        if snapshot_meta is not None:
            record_caretaker_initial_body_sha(state, name, snapshot_meta[0], snapshot_meta[1], snapshot_meta[2], now=now())
        if switchboard_authority() == "cluster": call_switchboard_v1("/v1/cloud-record", {"worker": record["worker"], "record": D["relay_record"](record)})
    except (D["CloudError"], FloorError, OSError) as err:
        raise LaunchError("Floor accepted the work %s but its record could not be stored (%s); launch again to finish: the same work is returned" % (work_id, scrub(err, 80))) from None
    D["_audit"](engine, "cloud.created", name, {"runtime_id": record["runtime_id"], "backend": "floor", "idle_deadline": record["idle_deadline"], "hard_deadline": record["hard_deadline"]})
    D["_registry_note"](engine, "upsert", state, name, {"session": session_id, "repo": repo, "role": getattr(args, "role", None), "kind": "cloud", "run_id": work_id, "state": "working"}, address=ENDPOINT_URL)
    print(_json(D["cloud_launch_again"]._launch_line(record)))
    return D["H"]["EXIT_OK"]

def _json(value):
    return json.dumps(value, sort_keys=True)

def _launch_wrapper(inner):
    def _launch(args, runner, now, reserve):
        name, branch = getattr(args, "name", None), getattr(args, "branch", None)
        repo = D["H"]["launch_repo"](args)
        if (not D["valid_name"](name) or not repo or not branch or getattr(args, "resume", False) or getattr(args, "headless", False)
                or not re.fullmatch(r"[A-Za-z0-9._/-]{1,200}", branch or "") or str(branch).startswith("-")):
            return inner(args, runner, now, reserve)   # every usage error is the old code's, in its words
        D["use_settings"]()
        if route_repo(repo, None) != "floor":
            if (env_of().get("CW_POD_ROLLBACK_WINDOW") or "open").strip().lower() == "closed":
                raise D["Refusal"]("refused: the cloud pod backend is retired (CW_POD_ROLLBACK_WINDOW=closed); route %s to Floor (CW_REMOTE_BACKEND=floor)" % repo)
            return inner(args, runner, now, reserve)
        return launch_floor(args, runner, now, reserve, repo, branch, inner)
    return _launch

def _send_floor(args, runner, now, record):
    require_legacy_floor_record(record, "send", args.name)
    LaunchError, H = D["H"]["LaunchError"], D["H"]
    engine, state, config = H["build_engine"](runner, now, "cli")
    refusal = H["intent_refusal"](config, args.issue)
    if refusal:
        sys.stderr.write("%s: %s\n" % (H["PROG"], refusal))
        return H["EXIT_USAGE"]
    if args.interrupt:
        sys.stderr.write("%s: --interrupt is not supported for a Floor worker: nothing sent\n" % H["PROG"])
        return H["EXIT_USAGE"]
    text = " ".join(args.text).strip()
    if not text or len(text) > D["MESSAGE_MAX"]:
        sys.stderr.write("%s: %s\n" % (H["PROG"], "nothing to send" if not text else "the message is too long"))
        return H["EXIT_USAGE"]
    kind = H["gates_caller_kind"](runner, now)
    if kind[0] == "unknown":
        sys.stderr.write("%s: not sent: %s\n" % (H["PROG"], kind[1]))
        return H["EXIT_HELD"]
    sender = "operator" if kind[0] == "person" else kind[1]
    who, session_id = floor_who(), record["session"]
    seq = int(record.get("seq", 1)) + 1   # a send that failed before the record moved is asked again with the same seq and the same key
    held, key = transport(), send_key(session_id, seq, text)
    receipt = _call(held.message, who, record["work_id"], key, seq, text)
    saved, why = _merge_cloud_record(state, record, {"seq": seq})
    if not saved:
        raise LaunchError("%s: message may have been sent but record sequence could not be saved (%s)" % (args.name, scrub(why, 60)))
    record["seq"] = seq
    ack = _wait_ack(held, key, receipt)
    D["_audit"](engine, "cloud.send", args.name, {"from": sender, "chars": len(text), "backend": "floor", "seq": seq, "ack": ack})
    if ack is None: raise LaunchError("send to %s was queued (Floor seq %d) but not acknowledged within 15s; state is unknown" % (args.name, seq))
    if str(ack).startswith(("refused", "rejected")):
        sys.stderr.write("%s: not sent to %s: %s\n" % (H["PROG"], args.name, scrub(ack, 120)))
        return H["EXIT_HELD"]
    print((receipt.get("id") or receipt.get("message_id") or "sent") if isinstance(receipt, dict) else "sent")
    note = scrub(ack, 80) if str(ack).startswith("delivered-into-turn") else "delivered"
    sys.stderr.write("%s: %s to %s (Floor seq %d)\n" % (H["PROG"], note, args.name, seq))
    return H["EXIT_OK"]

def _name_artifact(err, name):
    return D["H"]["LaunchError"]("%s: %s: the record is unchanged" % (name, scrub(err)))

def _observe(record):
    require_legacy_floor_record(record, "observe")
    who = floor_who()
    return _call(transport().observe, who, record["work_id"])

def _line(message, limit=4000):
    if not isinstance(message, dict): return scrub(message, limit)
    return scrub("%s: %s" % (str(message.get("role") or message.get("type") or "?")[:20], message.get("text") or ""), limit)

EXEC_SUPERVISOR_RECEIPTS_FILENAME = "exec-supervisor-receipts.json"
_PERMANENT_ARTIFACT_ERRORS = frozenset({
    "not_found",
    "invalid_brief_digest",
    "response_too_large",
    "unknown_field",
    "no_artifact",
})
_EXEC_ARTIFACT_MAX_ATTEMPTS = 6
_EXEC_ARTIFACT_MAX_AGE_S = 24 * 3600
_EXEC_ARTIFACT_FETCH_TIMEOUT_S = 1.5


def _ensure_floor_settings(env=None):
    """ONE shared settings loader for every Floor CLI/lifecycle command: applies cloud.env when `env` is None."""
    if env is None:
        try:
            use_settings = D["use_settings"] if D is not None else None
        except (KeyError, TypeError):
            use_settings = None
        if callable(use_settings):
            use_settings()
        return env_of()
    return env


def _exec_http_lifecycle_transport(env=None, record_mode=None):
    """Build `(transport, SupervisorReceiptStore|None, owner, supervisor_id)` when `CW_FLOOR_EXEC_HTTP` / `CW_FLOOR_EXEC_QUEUE` is on
    or when reading/retiring a per-launch mandate record whose own `exec_transport` is `queue`/`http`."""
    from fleetkit.exec_client import SupervisorReceiptStore
    from fleetkit.exec_client.floor_adapter import build_exec_transport, resolve_exec_transport_mode
    source = dict(_ensure_floor_settings(env))
    mode = resolve_exec_transport_mode(source)
    if mode == "legacy" and record_mode in ("queue", "http"):
        source["CW_FLOOR_EXEC_QUEUE" if record_mode == "queue" else "CW_FLOOR_EXEC_HTTP"] = "1"
        mode = record_mode
    token_provider, auth_scheme = (_exec_http_token_and_scheme(source) if mode == "http" else (None, "bearer"))
    tr = build_exec_transport(token_provider=token_provider, auth_scheme=auth_scheme, env=source)
    owner, supervisor_id = _exec_supervisor_identity(source)
    sup_store = None
    try:
        state_dir = str(D["H"]["state_dir_path"]())
        store_path = os.path.join(state_dir, EXEC_SUPERVISOR_RECEIPTS_FILENAME)
        stem, _ = os.path.splitext(EXEC_SUPERVISOR_RECEIPTS_FILENAME)
        archive_path = os.path.join(state_dir, stem + ".archive.jsonl")
        if os.path.isfile(store_path) or os.path.isfile(archive_path):
            sup_store = SupervisorReceiptStore(store_path)
    except Exception:
        sup_store = None
    return tr, sup_store, owner, supervisor_id


def _format_saved_artifacts_for_read(state_dir, paths):
    """Format `saved_artifacts` for `fleet-switchboard read`.
    Never loosens `scrub()`: shows a path unredacted ONLY when it is a regular non-symlink file
    that FleetKit itself saved inside `<state_dir>/exec-results/` with a `res_<hex>_<name>` filename
    whose `<name>` suffix contains no token-like string (`scrub(name) == name`). Everything else is scrubbed."""
    if not isinstance(paths, list):
        return scrub(json.dumps(paths), 4000)
    results_root = os.path.realpath(os.path.join(str(state_dir), "exec-results"))
    out = []
    for p in paths:
        if (
            isinstance(p, str)
            and p
            and not any(ord(ch) < 32 for ch in p)
            and os.path.isfile(p)
            and not os.path.islink(p)
            and os.path.dirname(os.path.realpath(p)) == results_root
        ):
            fname = os.path.basename(os.path.realpath(p))
            m = re.fullmatch(r"res_[0-9a-f]{16,64}_(.+)", fname)
            if m and scrub(m.group(1), 200) == m.group(1):
                out.append(p)
                continue
        out.append(scrub(str(p), 4000))
    return json.dumps(out)


def _read_delivered_journal_doc(state):
    """One globally locked bounded read of the shared delivered-result journal."""
    with _exec_shared_state_lock(state):
        path = os.path.join(str(state), "exec-delivered-results.json")
        return _read_safe_json_obj(path, max_bytes=2 * 1024 * 1024)


def _lookup_delivered_results_for_read(state, worker_name="", work_id=""):
    """Read-only lookup of all durably saved delivered results in exec-delivered-results.json
    matching `worker_name` or `work_id`, sorted oldest-first by `seq`."""
    doc = _read_delivered_journal_doc(state)
    if not isinstance(doc, dict) or not isinstance(doc.get("delivered"), dict):
        return []
    matches = []
    for rid, ent in doc["delivered"].items():
        if not isinstance(ent, dict):
            continue
        match_wid = bool(work_id) and str(ent.get("work_id") or "") == str(work_id)
        match_worker = bool(worker_name) and str(ent.get("worker") or "") == str(worker_name)
        if not (match_wid or match_worker):
            continue
        matches.append(dict(ent, result_id=str(rid)))
    matches.sort(key=lambda e: (int(e.get("seq") or 0), str(e.get("result_id") or "")))
    return matches


def _lookup_delivered_result_for_read(state, worker_name="", work_id=""):
    """Read-only lookup of the newest durably saved delivered result in exec-delivered-results.json.
    Never mutates state, never sends an ACK, and returns None if not found."""
    matches = _lookup_delivered_results_for_read(state, worker_name=worker_name, work_id=work_id)
    return matches[-1] if matches else None


_BUNDLE_SHA1_RE = re.compile(r"^[0-9a-f]{40}$")
_BUNDLE_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_BUNDLE_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_BUNDLE_GIT_TIMEOUT_SECONDS = 60
_BUNDLE_GIT_OUTPUT_MAX_BYTES = 8 * 1024 * 1024


def _bundle_git(args, cwd, operation, *, timeout=_BUNDLE_GIT_TIMEOUT_SECONDS):
    """Run one bounded Git command with a clean repository-selection environment and capped output."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(
        GIT_TERMINAL_PROMPT="0",
        GCM_INTERACTIVE="never",
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
    )
    try:
        with tempfile.TemporaryFile() as stdout_file, tempfile.TemporaryFile() as stderr_file:
            proc = None
            try:
                proc = subprocess.Popen(
                    ["git", "-C", str(cwd), *list(args)],
                    stdin=subprocess.DEVNULL,
                    stdout=stdout_file,
                    stderr=stderr_file,
                    env=env,
                    start_new_session=True,
                )
                deadline = time.monotonic() + float(timeout)
                rc = None
                while rc is None:
                    try:
                        rc = proc.wait(timeout=0.1)
                    except subprocess.TimeoutExpired:
                        pass
                    too_large = (
                        os.fstat(stdout_file.fileno()).st_size > _BUNDLE_GIT_OUTPUT_MAX_BYTES
                        or os.fstat(stderr_file.fileno()).st_size > _BUNDLE_GIT_OUTPUT_MAX_BYTES
                    )
                    if rc is None and (too_large or time.monotonic() >= deadline):
                        try:
                            os.killpg(proc.pid, signal.SIGKILL)
                        except OSError:
                            pass
                        try:
                            proc.wait(timeout=2)
                        except subprocess.TimeoutExpired:
                            pass
                        if too_large:
                            raise FloorBundleError("%s output exceeded its bound" % operation)
                        raise FloorBundleError("%s timed out" % operation)
                out_size = os.fstat(stdout_file.fileno()).st_size
                err_size = os.fstat(stderr_file.fileno()).st_size
                if out_size > _BUNDLE_GIT_OUTPUT_MAX_BYTES or err_size > _BUNDLE_GIT_OUTPUT_MAX_BYTES:
                    raise FloorBundleError("%s output exceeded its bound" % operation)
                stdout_file.seek(0)
                out = stdout_file.read()
            except BaseException:
                if proc is not None and proc.poll() is None:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except OSError:
                        pass
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        pass
                raise
    except FloorBundleError:
        raise
    except (OSError, subprocess.SubprocessError) as err:
        raise FloorBundleError("%s failed (%s)" % (operation, type(err).__name__)) from None
    if rc != 0:
        raise FloorBundleError("%s failed (git exit %d)" % (operation, int(rc)))
    return out


def _bundle_decode(raw, operation, *, encoding="utf-8"):
    try:
        return bytes(raw).decode(encoding, "strict")
    except UnicodeDecodeError:
        raise FloorBundleError("%s returned invalid text" % operation) from None


def _bundle_publish_no_replace(source, destination):
    """Atomically publish a directory only when the destination is still absent."""
    import ctypes
    import errno

    libc = ctypes.CDLL(None, use_errno=True)
    src_b = os.fsencode(str(source))
    dst_b = os.fsencode(str(destination))
    if sys.platform == "darwin":
        rename_excl = getattr(libc, "renamex_np", None)
        if rename_excl is None:
            raise OSError(errno.ENOTSUP, "no-replace directory rename is unavailable")
        rename_excl.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
        rename_excl.restype = ctypes.c_int
        rc = rename_excl(src_b, dst_b, 0x00000004)  # RENAME_EXCL
    elif sys.platform.startswith("linux"):
        rename_noreplace = getattr(libc, "renameat2", None)
        if rename_noreplace is None:
            raise OSError(errno.ENOTSUP, "no-replace directory rename is unavailable")
        rename_noreplace.argtypes = (
            ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint,
        )
        rename_noreplace.restype = ctypes.c_int
        rc = rename_noreplace(-100, src_b, -100, dst_b, 0x00000001)  # AT_FDCWD, RENAME_NOREPLACE
    else:
        raise OSError(errno.ENOTSUP, "no-replace directory rename is unavailable on %s" % sys.platform)
    if rc != 0:
        err_no = ctypes.get_errno()
        raise OSError(err_no, os.strerror(err_no), str(destination))


def _github_repo_from_git_url(raw_url):
    """Normalize one HTTPS or SSH GitHub remote to owner/repo; never returns a URL containing credentials."""
    text = str(raw_url or "").strip()
    if not text or len(text) > 512 or any(ord(ch) < 32 for ch in text):
        raise FloorBundleError("source repository origin is invalid")
    ssh = re.fullmatch(r"git@github\.com:([^/]+)/([^/]+?)(?:\.git)?", text, re.I)
    if ssh:
        repo = "%s/%s" % (ssh.group(1), ssh.group(2))
    else:
        try:
            parts = urllib.parse.urlsplit(text)
        except ValueError:
            raise FloorBundleError("source repository origin is invalid") from None
        if (
            parts.scheme != "https"
            or str(parts.hostname or "").lower() != "github.com"
            or parts.username
            or parts.password
            or parts.query
            or parts.fragment
        ):
            raise FloorBundleError("source repository origin must be a credential-free GitHub HTTPS or SSH URL")
        path = parts.path.strip("/")
        if path.endswith(".git"):
            path = path[:-4]
        repo = path
    if not _BUNDLE_REPO_RE.fullmatch(repo):
        raise FloorBundleError("source repository origin is not owner/repo")
    return repo.lower()


def _delivered_bundle_artifact(entry):
    if str(entry.get("exec_role") or "") != "bundle-coder":
        raise FloorBundleError("stored result was not delivered by the bundle-coder role")
    if str(entry.get("status") or "") != "done" or entry.get("disposition") != "accepted" or entry.get("notice_sent") is not True:
        raise FloorBundleError("stored result is not durably delivered")
    if entry.get("checks") != "not_run" or entry.get("push") != "not_performed":
        raise FloorBundleError("stored bundle result delivery accounting is invalid")
    if str(entry.get("proof_requirement") or "") != "turn_evidence" or entry.get("proof_satisfied") is not True:
        raise FloorBundleError("stored result is not satisfied turn_evidence")
    if entry.get("artifact_manifest_truncated") is True:
        raise FloorBundleError("stored artifact manifest is truncated")
    manifest = entry.get("artifact_manifest")
    if not isinstance(manifest, list):
        raise FloorBundleError("stored result has no durable bundle artifact manifest")
    candidates = [
        art for art in manifest
        if isinstance(art, dict) and str(art.get("path") or "") == "candidate.bundle"
    ]
    if len(candidates) != 1:
        raise FloorBundleError("stored result must contain exactly one candidate.bundle artifact")
    art = candidates[0]
    if art.get("omitted") is True:
        raise FloorBundleError("candidate.bundle was omitted from the delivered result")
    if str(art.get("kind") or "") != "git_bundle":
        raise FloorBundleError("candidate.bundle is not declared as a git_bundle")
    sha = str(art.get("sha256") or "")
    base_sha = str(art.get("base_sha") or "")
    head_sha = str(art.get("head_sha") or "")
    size = art.get("bytes")
    if not _BUNDLE_SHA256_RE.fullmatch(sha):
        raise FloorBundleError("candidate.bundle sha256 is invalid")
    if not _BUNDLE_SHA1_RE.fullmatch(base_sha) or not _BUNDLE_SHA1_RE.fullmatch(head_sha):
        raise FloorBundleError("candidate.bundle base_sha or head_sha is invalid")
    if isinstance(size, bool) or not isinstance(size, int) or size <= 0:
        raise FloorBundleError("candidate.bundle declared byte size is invalid")
    return {
        "path": "candidate.bundle",
        "kind": "git_bundle",
        "sha256": sha,
        "bytes": size,
        "base_sha": base_sha,
        "head_sha": head_sha,
    }


def materialize_delivered_bundle(state_dir, selector, expected_base_sha, branch, out_dir, source_repo, *, transport=None):
    """Fetch one delivered turn-evidence candidate bundle and create it in a NEW isolated worktree.

    The command reads only the durable delivered-result journal plus the artifact store through the
    existing queue/Blob transport. It never consumes a signed URL, never pushes, and never runs checks.
    `turn_evidence` means the bundle was delivered and verified, not that its code checks passed.
    """
    from fleetkit.core.safe_io import SafeIOError, read_bytes
    from fleetkit.exec_client.lifecycle import MAX_BUNDLE_ARTIFACT_BYTES, artifact_result_prefix, receipt_artifact_save_path

    ident = str(selector or "").strip()
    if not ident or len(ident) > 128 or "/" in ident or any(ord(ch) < 32 for ch in ident):
        raise FloorBundleError("bundle selector is invalid")
    base_arg = str(expected_base_sha or "").strip().lower()
    if not _BUNDLE_SHA1_RE.fullmatch(base_arg):
        raise FloorBundleError("--base-sha must be one 40-hex commit")
    branch_name = str(branch or "").strip()
    if not branch_name or len(branch_name) > 200 or branch_name.startswith("-"):
        raise FloorBundleError("--branch is invalid")

    try:
        if ident.startswith("wrk_"):
            matches = _lookup_delivered_results_for_read(state_dir, work_id=ident)
        else:
            matches = _lookup_delivered_results_for_read(state_dir, worker_name=ident)
    except Exception as err:
        raise FloorBundleError("stored delivered-result journal is unreadable (%s)" % type(err).__name__) from None
    if not matches:
        raise FloorBundleError("no durably delivered result was found for that selector")
    entry = matches[-1]
    art = _delivered_bundle_artifact(entry)
    if art["base_sha"] != base_arg:
        raise FloorBundleError("candidate.bundle base_sha does not equal the ordered base commit")
    if art["bytes"] > MAX_BUNDLE_ARTIFACT_BYTES:
        raise FloorBundleError("candidate.bundle declared byte size exceeds the bundle limit")
    repo = str(entry.get("repo") or "").strip()
    if not _BUNDLE_REPO_RE.fullmatch(repo):
        raise FloorBundleError("stored result has no valid repository")
    work_id = str(entry.get("work_id") or "")
    result_id = str(entry.get("result_id") or "")
    if not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", work_id) or all(ch == "." for ch in work_id):
        raise FloorBundleError("stored result work identity is invalid")
    if not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", result_id) or all(ch == "." for ch in result_id):
        raise FloorBundleError("stored result identity is invalid")
    if not work_id or not result_id:
        raise FloorBundleError("stored result identity is incomplete")

    source_arg = os.fspath(source_repo)
    if not isinstance(source_arg, str) or not source_arg or len(source_arg) > 4096 or "\x00" in source_arg:
        raise FloorBundleError("--source-repo path is invalid")
    source_abs = os.path.abspath(source_arg)
    try:
        source_stat = os.lstat(source_abs)
    except OSError:
        raise FloorBundleError("--source-repo is not a real directory") from None
    if not stat.S_ISDIR(source_stat.st_mode) or stat.S_ISLNK(source_stat.st_mode):
        raise FloorBundleError("--source-repo must be a real directory, not a link")
    source = os.path.realpath(source_abs)
    if not stat.S_ISDIR(os.lstat(source).st_mode):
        raise FloorBundleError("--source-repo must be a real directory, not a link")
    _bundle_git(["rev-parse", "--git-dir"], source, "source git repository check")
    origin_raw = _bundle_decode(
        _bundle_git(["remote", "get-url", "origin"], source, "source origin read"),
        "source origin read",
    ).strip()
    source_repo_slug = _github_repo_from_git_url(origin_raw)
    if source_repo_slug != repo.lower():
        raise FloorBundleError("source repository does not match the delivered result")
    _bundle_git(["cat-file", "-e", base_arg + "^{commit}"], source, "ordered base commit check")
    checked_branch = _bundle_decode(
        _bundle_git(["check-ref-format", "--branch", branch_name], source, "branch validation"),
        "branch validation",
    ).strip()
    if checked_branch != branch_name:
        raise FloorBundleError("--branch is not a stable git branch name")
    existing_ref = _bundle_decode(
        _bundle_git(
            ["for-each-ref", "--format=%(refname)", "refs/heads/" + branch_name],
            source,
            "existing local branch check",
        ),
        "existing local branch check",
    ).strip()
    if existing_ref:
        raise FloorBundleError("--branch already exists in the source worktree; refusing to overwrite it")

    out_arg = os.fspath(out_dir)
    if not isinstance(out_arg, str) or not out_arg or len(out_arg) > 4096 or "\x00" in out_arg:
        raise FloorBundleError("--out path is invalid")
    out_path = Path(os.path.abspath(out_arg))
    parent = out_path.parent
    try:
        parent_stat = os.lstat(str(parent))
    except OSError:
        raise FloorBundleError("output parent directory does not exist") from None
    if not stat.S_ISDIR(parent_stat.st_mode) or stat.S_ISLNK(parent_stat.st_mode):
        raise FloorBundleError("output parent must be a real directory")
    if os.path.lexists(str(out_path)):
        raise FloorBundleError("output path already exists; refusing to overwrite a worktree")
    try:
        out_path.resolve(strict=False).relative_to(Path(source).resolve(strict=True))
    except ValueError:
        pass
    else:
        raise FloorBundleError("output worktree must be outside the source worktree")

    raw_bytes = None
    results_root = os.path.realpath(os.path.join(str(state_dir), "exec-results"))
    saved_paths = entry.get("artifact_paths") if isinstance(entry.get("artifact_paths"), list) else []
    if len(saved_paths) > _EXEC_RESULT_ARTIFACT_MAX_ITEMS:
        raise FloorBundleError("stored result names too many saved artifacts")
    expected_candidate_name = receipt_artifact_save_path(
        rcpt={"result_id": result_id},
        dest_dir=results_root,
        artifact=art,
    ).name
    legacy_candidate_name = artifact_result_prefix(result_id) + "candidate.bundle"
    for raw_path in saved_paths:
        if not isinstance(raw_path, str) or Path(raw_path).name not in (expected_candidate_name, legacy_candidate_name):
            continue
        try:
            if os.path.dirname(os.path.realpath(raw_path)) != results_root:
                continue
            candidate = read_bytes(raw_path, min(MAX_BUNDLE_ARTIFACT_BYTES, art["bytes"]))
        except SafeIOError:
            continue
        if len(candidate) == art["bytes"] and hashlib.sha256(candidate).hexdigest() == art["sha256"]:
            raw_bytes = candidate
            break
    if raw_bytes is None:
        try:
            if transport is None:
                transport, _store, _owner, _supervisor_id = _exec_http_lifecycle_transport(record_mode="queue")
            raw = transport.fetch_work_artifact(
                work_id=work_id,
                artifact_path=art["path"],
                expected_sha256=art["sha256"],
                expected_bytes=art["bytes"],
                max_bytes=MAX_BUNDLE_ARTIFACT_BYTES,
            )
        except Exception as err:
            from fleetkit.exec_client import CodecError, TransportError
            if isinstance(err, (CodecError, TransportError)):
                code = scrub(getattr(err, "code", type(err).__name__), 80)
                raise FloorBundleError("candidate.bundle fetch failed (%s); run az login if required and retry" % code) from None
            raise FloorBundleError("candidate.bundle fetch failed (%s)" % type(err).__name__) from None
        if not isinstance(raw, (bytes, bytearray)):
            raise FloorBundleError("candidate.bundle fetch returned invalid bytes")
        raw_bytes = bytes(raw)
    if len(raw_bytes) != art["bytes"] or hashlib.sha256(raw_bytes).hexdigest() != art["sha256"]:
        raise FloorBundleError("candidate.bundle bytes or sha256 do not match the delivered manifest")

    temp_root = None
    temp_out = None
    bundle_tmp = None
    try:
        temp_root = Path(tempfile.mkdtemp(prefix=".fleet-bundle-worktree-", dir=str(parent)))
        temp_root.chmod(0o700)
        temp_out = temp_root / "checkout"
        _bundle_git(["clone", "--no-hardlinks", "--no-checkout", source, str(temp_out)], temp_root, "isolated checkout clone", timeout=120)
        os.chmod(str(temp_out), 0o700)
        _bundle_git(["remote", "set-url", "origin", origin_raw], temp_out, "isolated checkout origin")
        fd, bundle_tmp = tempfile.mkstemp(prefix=".fleet-bundle-", dir=str(temp_root))
        try:
            handle = os.fdopen(fd, "wb")
        except BaseException:
            os.close(fd)
            raise
        with handle:
            handle.write(raw_bytes)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(bundle_tmp, 0o600)

        _bundle_git(["bundle", "verify", bundle_tmp], temp_out, "git bundle verify")
        refs_raw = _bundle_decode(
            _bundle_git(["bundle", "list-heads", bundle_tmp], temp_out, "git bundle ref count"),
            "git bundle ref count",
        )
        lines = [line for line in refs_raw.splitlines() if line.strip()]
        if len(lines) != 1:
            raise FloorBundleError("candidate.bundle must contain exactly one ref")
        ref_parts = lines[0].split(maxsplit=1)
        if len(ref_parts) != 2:
            raise FloorBundleError("candidate.bundle ref line is invalid")
        bundle_head, source_ref = ref_parts
        if not _BUNDLE_SHA1_RE.fullmatch(bundle_head) or bundle_head != art["head_sha"]:
            raise FloorBundleError("candidate.bundle ref does not match the declared head_sha")
        if source_ref == "HEAD":
            pass
        elif source_ref.startswith("refs/heads/") and len(source_ref) <= 256:
            _bundle_git(["check-ref-format", source_ref], temp_out, "candidate bundle ref validation")
        else:
            raise FloorBundleError("candidate.bundle ref is neither HEAD nor one valid branch ref")

        temp_ref = "refs/fleetkit-bundle/" + hashlib.sha256(raw_bytes).hexdigest()[:24]
        _bundle_git(["fetch", "--quiet", "--no-tags", "--no-write-fetch-head", bundle_tmp, source_ref + ":" + temp_ref], temp_out, "candidate bundle fetch", timeout=120)
        fetched_head = _bundle_decode(
            _bundle_git(["rev-parse", temp_ref + "^{commit}"], temp_out, "candidate head read"),
            "candidate head read",
            encoding="ascii",
        ).strip()
        if fetched_head != art["head_sha"]:
            raise FloorBundleError("fetched candidate head changed")
        _bundle_git(["merge-base", "--is-ancestor", base_arg, fetched_head], temp_out, "base ancestry check")
        target_ref = "refs/heads/" + branch_name
        _bundle_git(["update-ref", target_ref, fetched_head, "0" * 40], temp_out, "new branch creation")
        _bundle_git(["update-ref", "-d", temp_ref], temp_out, "temporary ref cleanup")
        _bundle_git(["switch", "--quiet", branch_name], temp_out, "new branch checkout")
        final_head = _bundle_decode(
            _bundle_git(["rev-parse", "HEAD"], temp_out, "final head check"),
            "final head check",
            encoding="ascii",
        ).strip()
        if final_head != fetched_head:
            raise FloorBundleError("new worktree HEAD does not match the verified candidate")
        if _bundle_git(["status", "--porcelain"], temp_out, "new worktree cleanliness check").strip():
            raise FloorBundleError("new worktree is not clean after bundle materialization")
        if os.path.lexists(str(out_path)):
            raise FloorBundleError("output path appeared during materialization; refusing to overwrite it")
        try:
            _bundle_publish_no_replace(temp_out, out_path)
        except OSError as err:
            import errno
            if err.errno in (errno.EEXIST, errno.ENOTEMPTY):
                raise FloorBundleError("output path appeared during materialization; refusing to overwrite it") from None
            raise FloorBundleError("verified worktree could not be installed (%s)" % type(err).__name__) from None
        temp_out = None
    finally:
        if bundle_tmp:
            try:
                os.unlink(bundle_tmp)
            except OSError:
                pass
        if temp_root is not None:
            try:
                shutil.rmtree(str(temp_root))
            except OSError as err:
                print(
                    "floor bundle: private checkout cleanup failed (%s); remove the .fleet-bundle-worktree-* sibling before retrying"
                    % type(err).__name__,
                    file=sys.stderr,
                )

    return {
        "work_id": work_id,
        "result_id": result_id,
        "repo": repo.lower(),
        "base_sha": base_arg,
        "head_sha": art["head_sha"],
        "bundle_sha256": art["sha256"],
        "bundle_bytes": art["bytes"],
        "branch": branch_name,
        "out": str(out_path),
        "delivery": "candidate_bundle_verified",
        "proof_requirement": "turn_evidence",
        "checks": "not_run",
        "push": "not_performed",
    }


def _print_saved_result_history(entries):
    """When a job has multiple saved receipts (e.g. an original cancelled/indeterminate result plus
    a linked follow-up resolution), print every result in sequence order so `read` never hides the first."""
    if len(entries) < 2:
        return
    for ent in entries:
        rid = str(ent.get("result_id") or "")
        seq = int(ent.get("seq") or 0)
        st = str(ent.get("status") or "unknown")
        parts = [f"seq={seq}", f"result_id={rid}", f"state={st}"]
        if ent.get("resolves_result_id"):
            parts.append(f"follow-up to {ent['resolves_result_id']}")
        if ent.get("resolution_kind"):
            parts.append(f"resolution {ent['resolution_kind']}")
        if ent.get("landed_sha"):
            parts.append(f"landed {ent['landed_sha']}")
        line = "result: " + ", ".join(parts)
        if ent.get("summary"):
            line += " — " + str(ent["summary"])
        print(scrub(line, 1000))


def _read_floor(args, record):
    if is_exec_http(record):
        from fleetkit.core.kernel_client import KernelError
        from fleetkit.exec_client import CodecError, TransportError, observe_http_work
        from fleetkit.exec_client.floor_adapter import resolve_exec_transport_mode
        try:
            rec_mode = str(record.get("exec_transport") or "") if (record.get("exec_client_label") or record.get("exec_mandate_repo")) else None
            if resolve_exec_transport_mode(_ensure_floor_settings()) == "legacy" and not rec_mode:
                require_legacy_floor_record(record, "read/observe", args.name)
            tr, sup_store, owner, supervisor_id = _exec_http_lifecycle_transport(record_mode=rec_mode)
            obs = observe_http_work(
                transport=tr,
                idempotency_key=str(record.get("exec_idempotency_key") or ""),
                receipt_store=sup_store,
                owner=owner,
                supervisor_id=supervisor_id,
                work_id=str(record.get("work_id") or ""),
            )
        except (D["Refusal"], TransportError, CodecError, KernelError) as err:
            raise D["H"]["LaunchError"]("%s: %s" % (args.name, scrub(err, 120))) from None
        print(scrub("floor: state %s, resolved_rev %s" % (obs["status"], obs.get("resolved_rev") or "")))
        if obs.get("summary"):
            print(scrub("summary: " + str(obs["summary"]), 4000))
        if obs.get("error_code"):
            print(scrub("error: " + str(obs["error_code"]), 4000))
        rcpt = obs.get("receipt")
        if isinstance(rcpt, dict):
            proof_obj = rcpt.get("proof") if isinstance(rcpt.get("proof"), dict) else {}
            if proof_obj.get("landed_sha"):
                print(scrub("landed_sha: " + str(proof_obj["landed_sha"]), 200))
            if "satisfied" in proof_obj:
                print("proof_satisfied: " + ("yes" if proof_obj.get("satisfied") else "no"))
            if rcpt.get("artifacts"):
                print("artifacts: " + scrub(json.dumps(rcpt["artifacts"], sort_keys=True), 4000))
        saved_all = _lookup_delivered_results_for_read(D["H"]["state_dir_path"](), worker_name=args.name, work_id=str(record.get("work_id") or obs.get("work_id") or ""))
        saved = saved_all[-1] if saved_all else None
        if isinstance(saved, dict):
            if not (isinstance(rcpt, dict) and isinstance(rcpt.get("proof"), dict)):
                if saved.get("landed_sha"):
                    print(scrub("landed_sha: " + str(saved["landed_sha"]), 200))
                if "proof_satisfied" in saved:
                    print("proof_satisfied: " + ("yes" if saved.get("proof_satisfied") else "no"))
            if saved.get("artifact_paths"):
                print("saved_artifacts: " + _format_saved_artifacts_for_read(D["H"]["state_dir_path"](), saved["artifact_paths"]))
        _print_saved_result_history(saved_all)
        return D["H"]["EXIT_OK"]
    require_legacy_floor_record(record, "read/observe", args.name)
    limit = max(1, min(int(args.limit), 200))
    who = floor_who()
    try:
        seen = _call(transport().observe, who, record["work_id"])
        done = _call(transport().result, who, record["work_id"])
    except UnavailableArtifactError as err:
        raise _name_artifact(err, args.name) from None
    for message in [m for m in (seen.get("messages") or []) if isinstance(m, dict) or isinstance(m, str)][-limit:]:
        print(_line(message))
    print(scrub("floor: state %s, landed_sha %s" % (done.get("state", seen.get("state")), done.get("landed_sha", seen.get("landed_sha")))))
    if done.get("error") or seen.get("error"): print(scrub("error: " + str(done.get("error") or seen.get("error")), 4000))
    if done.get("findings") or seen.get("findings"): print("findings: " + scrub(json.dumps(done.get("findings") or seen.get("findings"), sort_keys=True), 16000))
    manifest = done.get("manifest", seen.get("manifest"))
    if manifest is not None: print(scrub("manifest: " + json.dumps(manifest, sort_keys=True), 2000))
    tail = done.get("log_tail", seen.get("log_tail"))
    tail = tail.splitlines() if isinstance(tail, str) else tail if isinstance(tail, list) else []
    for line in tail[-40:]: print(scrub("log_tail: " + str(line), 2000))
    return D["H"]["EXIT_OK"]

def _status_floor(records):
    lines, rows = [], []
    for record in records:
        row = {"worker": record["worker"], "backend": "floor", "runtime_id": record.get("runtime_id"), "session": record.get("session"),
               "idle_deadline": record.get("idle_deadline"), "hard_deadline": record.get("hard_deadline")}
        if is_exec_http(record):
            row["exec_transport"] = record.get("exec_transport") or "http"
            from fleetkit.exec_client import TransportError
            from fleetkit.exec_client.floor_adapter import resolve_exec_transport_mode
            try:
                _mode = resolve_exec_transport_mode(_ensure_floor_settings())
            except TransportError as err:
                row["state"] = "unknown"
                lines.append("      cloud %s: Floor exec_transport=%s (%s)" % (record["worker"], row["exec_transport"], scrub(err, 120)))
                rows.append(row)
                continue
            if _mode == "legacy":
                row["state"] = "exec_http_unsupported"
                lines.append("      cloud %s: Floor exec_transport=%s session %s (observe is not supported yet)" % (record["worker"], row["exec_transport"], record.get("session")))
                rows.append(row)
                continue
            from fleetkit.core.kernel_client import KernelError
            from fleetkit.exec_client import CodecError, TransportError, observe_http_work
            try:
                tr, sup_store, owner, supervisor_id = _exec_http_lifecycle_transport()
                obs = observe_http_work(
                    transport=tr,
                    idempotency_key=str(record.get("exec_idempotency_key") or ""),
                    receipt_store=sup_store,
                    owner=owner,
                    supervisor_id=supervisor_id,
                    work_id=str(record.get("work_id") or ""),
                )
                row["state"] = obs["status"]
                row["resolved_rev"] = obs.get("resolved_rev") or ""
                row["result_id"] = obs.get("result_id") or ""
                lines.append("      cloud %s: Floor session %s, state %s, resolved_rev %s" % (
                    record["worker"], record.get("session"), scrub(obs["status"], 40), scrub(obs.get("resolved_rev") or "-", 40)))
            except (D["Refusal"], TransportError, CodecError, KernelError) as err:
                row["state"] = "unknown"
                row["problem"] = scrub(err, 100)
                lines.append("      cloud %s: Floor session %s, state unknown (%s)" % (record["worker"], record.get("session"), scrub(err, 100)))
            rows.append(row)
            continue
        try:
            seen = _observe(record)
            row.update({k: seen.get(k) for k in ("state", "busy", "landed_sha", "rounds")})
            lines.append("      cloud %s: Floor session %s, state %s, busy %s, landed_sha %s, rounds %s" % (
                record["worker"], record.get("session"), *(scrub(seen.get(k, "?"), 40) for k in ("state", "busy", "landed_sha", "rounds"))))
        except UnavailableArtifactError as err:
            row["unavailable"] = err.artifact
            lines.append("      cloud %s: Floor session %s, artifact %s is unavailable (the record is unchanged)" % (record["worker"], record.get("session"), err.artifact))
        except (D["CloudError"], D["Refusal"]) as err:
            row["problem"] = scrub(err, 100)
            lines.append("      cloud %s: Floor session %s not read (%s)" % (record["worker"], record.get("session"), scrub(err, 100)))
        rows.append(row)
    return lines, rows

def _retire_floor(args, runner, now, record):
    H = D["H"]
    LaunchError = H["LaunchError"]
    if is_exec_http(record):
        from fleetkit.exec_client import TransportError
        from fleetkit.exec_client.floor_adapter import resolve_exec_transport_mode
        try:
            _mode = resolve_exec_transport_mode(_ensure_floor_settings())
        except TransportError as err:
            raise LaunchError("%s: %s; the record is unchanged" % (args.name, scrub(err, 120))) from None
        if _mode == "legacy":
            require_legacy_floor_record(record, "retire/cancel", args.name)
        engine, state, _ = H["build_engine"](runner, now, "cli")
        kind = H["gates_caller_kind"](runner, now)
        if not D["_may_retire"](kind, record):
            D["_audit"](engine, "cloud.retire_refused", args.name, {"why": scrub(kind[1], 120)})
            raise LaunchError("refused: only the operator, the Chief of Staff or %s's own boss may retire it" % args.name)
        if args.undo:
            raise LaunchError("a Floor worker's session is cancelled once retired: there is nothing to undo")
        reason = " ".join(re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", args.reason or "").split())[:200] or "finished"
        from fleetkit.core.kernel_client import KernelError
        from fleetkit.exec_client import CodecError, TransportError, cancel_http_work, reconcile_cancel_http_work
        record_path = os.path.join(str(state), "cloud", args.name + ".json")
        expected_before_cancel = _read_safe_json_obj(record_path, max_bytes=65536) or dict(record)
        cancel_result = None
        try:
            prior_cancel = str(record.get("exec_cancel_state") or "active")
            idem_key = str(record.get("exec_idempotency_key") or "")
            wid = str(record.get("work_id") or "")
            if prior_cancel in ("cancelled", "terminal_preserved"):
                dec = {
                    "next_state": prior_cancel,
                    "mark_record_cancelled": prior_cancel == "cancelled",
                    "allow_remove_record": True,
                    "label": "cancelled" if prior_cancel == "cancelled" else "finished",
                    "error_code": "",
                }
            else:
                tr, _, _, _ = _exec_http_lifecycle_transport()
                if prior_cancel in ("cancel_unknown", "cancelling"):
                    if not idem_key:
                        raise LaunchError("%s: cannot reconcile cancellation without exec_idempotency_key; the record is unchanged" % args.name)
                    cancel_result = reconcile_cancel_http_work(transport=tr, idempotency_key=idem_key, work_id=wid, prior_state=prior_cancel)
                else:
                    cancel_result = cancel_http_work(transport=tr, work_id=wid, idempotency_key=idem_key, prior_state=prior_cancel)
                dec = cancel_result["decision"]
        except LaunchError:
            raise
        except (D["Refusal"], TransportError, CodecError, KernelError) as err:
            raise LaunchError("%s: %s" % (args.name, scrub(err, 120))) from None
        identity_ok, confirmed_work_id = _confirmed_lifecycle_work_id(expected_before_cancel, cancel_result)
        if not identity_ok:
            raise LaunchError("%s: cancellation reply changed work identity; the record is unchanged" % args.name)
        if not dec["allow_remove_record"]:
            def cancel_owned(fresh):
                fresh_wid = str(fresh.get("work_id") or "").strip()
                if confirmed_work_id and fresh_wid and fresh_wid != confirmed_work_id:
                    return None
                fields = _monotonic_exec_cancel_fields(fresh, dec["next_state"])
                if confirmed_work_id and not fresh_wid:
                    fields["work_id"] = confirmed_work_id
                return fields
            saved, why = _merge_cloud_record(state, record, cancel_owned)
            if not saved:
                raise LaunchError("%s: cancellation took effect but record state could not be persisted (%s)" % (args.name, scrub(why, 60)))
            record["exec_cancel_state"] = dec["next_state"]
            if confirmed_work_id and not str(record.get("work_id") or "").strip():
                record["work_id"] = confirmed_work_id
            D["_audit"](engine, "cloud.cancel_recorded", args.name, {"state": dec["next_state"], "backend": "floor", "exec_transport": "http"})
            print("%s: cancellation state is %s (not confirmed cancelled): record kept; `%s retire %s` again to check" % (args.name, dec["label"], H["PROG"], args.name))
            return H["EXIT_ERROR"]
        fresh_record = _read_safe_json_obj(record_path, max_bytes=65536)
        if not isinstance(fresh_record, dict) or not _same_cloud_record_identity(
            fresh_record, expected_before_cancel, confirmed_work_id=confirmed_work_id
        ):
            raise LaunchError("%s: record identity changed during cancellation; the replacement was not modified" % args.name)
        lifecycle_record = dict(fresh_record, exec_cancel_state=dec["next_state"])
        if confirmed_work_id and not str(lifecycle_record.get("work_id") or "").strip():
            lifecycle_record["work_id"] = confirmed_work_id
        record["exec_cancel_state"] = dec["next_state"]
        objective_registered = bool(
            str(lifecycle_record.get("exec_objective_check_status") or "") in ("registered", "acknowledged")
            or str(lifecycle_record.get("exec_objective_check_sha256") or "").strip()
        )
        if objective_registered:
            try:
                obligation = _objective_lifecycle_poll_obligation(state, lifecycle_record)
            except (D["Refusal"], KernelError, CodecError) as err:
                raise LaunchError("%s: objective custody policy unavailable (%s); the record is retained" % (args.name, scrub(err, 120))) from None
            if obligation["keep_polling"]:
                def retain_owned(fresh):
                    fresh_wid = str(fresh.get("work_id") or "").strip()
                    if confirmed_work_id and fresh_wid and fresh_wid != confirmed_work_id:
                        return None
                    fields = _monotonic_exec_cancel_fields(fresh, dec["next_state"])
                    if confirmed_work_id and not fresh_wid:
                        fields["work_id"] = confirmed_work_id
                    return fields
                kept, why = _merge_cloud_record(state, expected_before_cancel, retain_owned)
                if not kept:
                    raise LaunchError("%s: terminal result is finished, but the objective-owned record could not be retained atomically (%s)" % (args.name, scrub(why, 60)))
                print("%s is finished; the record is retained for its registered objective result" % args.name)
                return H["EXIT_OK"]
        if not _remove_cloud_record_if_expected(
            record_path, expected_before_cancel, confirmed_work_id=confirmed_work_id
        ):
            raise LaunchError("%s: record identity changed during retirement; final record removal was refused" % args.name)
        D["_audit"](engine, "cloud.stopped", args.name, {"exit": 0, "reason": reason, "runtime_id": record.get("runtime_id"), "backend": "floor", "exec_transport": "http", "final_state": dec["label"]})
        D["_final_message"](engine, state, record, args.name, reason, None)
        D["_registry_note"](engine, "retire", state, args.name, reason)
        D["_keep_boss"](state, record)
        if switchboard_authority() == "cluster":
            try: call_switchboard_v1("/v1/cloud-record", {"worker": args.name, "delete": True, "reason": reason})
            except FloorError as err: _warn("cluster copy of the %s record was not deleted" % args.name, err)
        print("%s is retired (Floor session %s %s)" % (args.name, record.get("session"), dec["label"]))
        return H["EXIT_OK"]
    require_legacy_floor_record(record, "retire/cancel", args.name)
    engine, state, _ = H["build_engine"](runner, now, "cli")
    kind = H["gates_caller_kind"](runner, now)
    if not D["_may_retire"](kind, record):
        D["_audit"](engine, "cloud.retire_refused", args.name, {"why": scrub(kind[1], 120)})
        raise LaunchError("refused: only the operator, the Chief of Staff or %s's own boss may retire it" % args.name)
    if args.undo: raise LaunchError("a Floor worker's session is cancelled once retired: there is nothing to undo")
    reason = " ".join(re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", args.reason or "").split())[:200] or "finished"
    seq = int(record.get("cancel_seq") or int(record.get("seq", 1)) + 1)   # a retire that waited is asked again with the same seq and key
    answer = _call(transport().cancel, floor_who(), record["work_id"], cancel_key(record["session"], seq), seq)
    if isinstance(answer, dict) and answer.get("reserved"):
        owned_seq = max(seq, int(record.get("seq", 1)))
        saved, why = _merge_cloud_record(state, record, {"cancel_seq": seq, "seq": owned_seq})
        if not saved:
            raise LaunchError("%s: cancellation was reserved but record sequence could not be saved (%s)" % (args.name, scrub(why, 60)))
        record["cancel_seq"], record["seq"] = seq, owned_seq
        D["_audit"](engine, "cloud.cancel_recorded", args.name, {"seq": seq, "backend": "floor"})
        print("%s: cancellation is recorded and waiting for heavy-job custody confirmation: record kept; `%s retire %s` again" % (args.name, H["PROG"], args.name))
        return H["EXIT_ERROR"]
    remove_refusal = []
    if not _remove_exact_cloud_record(state, record, detail_out=remove_refusal):
        raise LaunchError("%s: cancellation finished but exact record removal refused (%s); no replacement was removed"
                          % (args.name, scrub((remove_refusal or ["record_removed"])[0], 60)))
    D["_audit"](engine, "cloud.stopped", args.name, {"exit": 0, "reason": reason, "runtime_id": record.get("runtime_id"), "backend": "floor"})
    D["_final_message"](engine, state, record, args.name, reason, None)
    D["_registry_note"](engine, "retire", state, args.name, reason)
    D["_keep_boss"](state, record)
    if switchboard_authority() == "cluster":
        try: call_switchboard_v1("/v1/cloud-record", {"worker": args.name, "delete": True, "reason": reason})
        except FloorError as err: _warn("cluster copy of the %s record was not deleted" % args.name, err)
    print("%s is retired (Floor session %s cancelled)" % (args.name, record.get("session")))
    return H["EXIT_OK"]

def _talk_floor(args, runner, now):
    H, ruling = D["H"], getattr(args, "ruling", None)
    text = (" ".join(args.text or []) + ("\n[ruling] " + ruling if ruling else "")).strip()
    record = D["route"](args.name) if D["valid_name"](args.name) else None
    if switchboard_relay_config()["url"]: relay_cli_if_configured("talk", {"to": args.name, "text": text, "issue": getattr(args, "issue", None), "ruling": ruling})
    elif not is_floor(record): raise H["LaunchError"]("%s has no Floor session record" % args.name)
    else:
        require_legacy_floor_record(record, "talk", args.name)
        args.text, args.interrupt = [text], False; _send_floor(args, runner, now, record)
    print("%s: talk recorded" % args.name)
    return H["EXIT_OK"]

def _acp_floor(args, runner, now):
    H, LaunchError = D["H"], D["H"]["LaunchError"]
    record = D["route"](args.name) if D["valid_name"](getattr(args, "name", None)) else None
    sid = record.get("session") if is_floor(record) else None
    if not sid:
        try:
            with open(os.path.join(str(H["state_dir_path"]()), "registry.json"), encoding="utf-8") as handle:
                row = ((D["parse_bounded"](handle.read()).get("agents") or {}) if D["valid_name"](getattr(args, "name", None)) else {}).get(args.name)
            sid = row.get("session") if isinstance(row, dict) and row.get("kind") == "cloud" else None
        except (OSError, ValueError):
            sid = None
    if not isinstance(sid, str) or not sid.startswith("ses_"):
        raise LaunchError("%s has no Floor session record" % getattr(args, "name", "?"))
    bin_path = (env_of().get("FLOOR_ACP_BIN") or "floor-acp").strip() or "floor-acp"
    argv = [bin_path, "--session", sid] + list(getattr(args, "acp_args", None) or [])
    try:
        os.execvp(bin_path, argv)
    except OSError as err:
        raise LaunchError("cannot exec %s for %s (%s): %s" % (bin_path, args.name, sid, scrub(err, 80))) from None

MANDATE_EVENTS_PROVIDER = None  # seam: callable(record, env) -> {'lookup': ..., 'events': ...}

_MANDATE_EVENT_BLOCK_RE = re.compile(r"```fleet-mandate-event\s*\n(.*?)\n```", re.DOTALL)
_ASSESSMENT_BLOCK_RE = re.compile(r"```fleet-assessment\s*\n(.*?)\n```", re.DOTALL)
_REV_LINE_RE = re.compile(r"^\s*(goal_rev|plan_rev|criteria_rev|delivery_rev)\s*:\s*([A-Za-z0-9._:/-]{1,128})\s*$", re.MULTILINE)


_GH_MANDATE_READ_TIMEOUT_S = 3.0
_MANDATE_ISSUE_POLL_MIN_GAP_S = 30.0
_TERMINAL_DELIVERED_STATES = frozenset({"done", "failed", "cancelled"})
_OBJECTIVE_OUTCOMES = frozenset({"met", "missed", "could_not_run", "not_needed"})
_PARENT_TERMINAL_STATES = frozenset({"done", "failed", "cancelled", "indeterminate"})


def _objective_poll_raw_facts(record, *, coding_result_acked, parent_result, answer, answer_acked,
                              objective_result_linked, admission_rejected):
    """Build the sole receiver-to-Lean raw-fact shape for objective polling.

    This helper performs no outcome decision.  A landing is evidence only when a terminal
    coding receipt has a satisfied ``landed_commit`` proof; arbitrary ``resolved_rev`` values
    are deliberately excluded.  Both receiver call sites use this exact builder.
    """
    rec = record if isinstance(record, dict) else {}
    parent = parent_result if isinstance(parent_result, dict) else {}
    item = answer if isinstance(answer, dict) else {}

    registered = bool(
        str(rec.get("exec_objective_check_status") or "") in ("registered", "acknowledged")
        or str(rec.get("exec_objective_check_sha256") or "").strip()
    )
    parent_state = str(parent.get("status") or rec.get("state") or "").strip().lower()
    parent_terminal = parent_state in _PARENT_TERMINAL_STATES
    proof_requirement = str(parent.get("proof_requirement") or rec.get("exec_result_proof_requirement") or "").strip()
    proof_satisfied = bool(parent.get("proof_satisfied", rec.get("exec_result_proof_satisfied", False)))
    journal_sha = str(parent.get("landed_sha") or "").strip()
    record_sha = str(rec.get("exec_result_landed_sha") or "").strip()
    proof_sha = journal_sha or record_sha
    matching_landed_sha = bool(
        parent_terminal
        and parent_state == "done"
        and proof_requirement == "landed_commit"
        and proof_satisfied is True
        and proof_sha
        and (not journal_sha or not record_sha or journal_sha == record_sha)
    )
    expected_sha = proof_sha if matching_landed_sha else ""
    return {
        "objective_registered": registered,
        "coding_result_acked": bool(coding_result_acked),
        "objective_result_acked": bool(answer_acked),
        "objective_result_linked": bool(objective_result_linked and answer_acked),
        "objective_outcome": str(item.get("outcome") or ""),
        "expected_landed_sha": expected_sha,
        "observed_landed_sha": str(item.get("landed_sha") or ""),
        "parent_did_not_land": bool(parent_terminal and not matching_landed_sha),
        "admission_rejected": bool(admission_rejected),
        "coding_cancelled": bool(str(rec.get("exec_cancel_state") or "") == "cancelled" and not admission_rejected),
    }


def _objective_lifecycle_poll_obligation(state_dir, record, *, delivered_map=None, source=None):
    """Derive one exact durable objective duty and ask the compiled decision.

    The daemon, retire, and rollback all use this table.  Journal entries are useful while
    present, but an exact ``acknowledged`` cloud record is the durable discharge fact and
    remains sufficient after bounded journal eviction.  Foreign journal rows are never used
    as linkage evidence; acknowledged rows still have to carry a terminal result identity.
    """
    from fleetkit.exec_client import SupervisorReceiptStore
    from fleetkit.exec_client.kernel import decide_poll_obligation

    rec = record if isinstance(record, dict) else {}
    wid = str(rec.get("work_id") or "").strip()
    idem = str(rec.get("exec_idempotency_key") or "").strip()
    if delivered_map is None:
        journal = _read_delivered_journal_doc(state_dir)
        delivered = journal.get("delivered") if isinstance(journal, dict) and isinstance(journal.get("delivered"), dict) else {}
    else:
        delivered = delivered_map if isinstance(delivered_map, dict) else {}

    confirmed_seq = 0
    store_path = os.path.join(str(state_dir), EXEC_SUPERVISOR_RECEIPTS_FILENAME)
    if os.path.isfile(store_path):
        try:
            confirmed_seq = int(
                SupervisorReceiptStore(store_path).last_acked_seq(
                    str(rec.get("exec_owner") or ""), str(rec.get("exec_supervisor_id") or "")
                ) or 0
            )
        except Exception:
            confirmed_seq = 0

    parent_result = next(
        (
            entry for entry in delivered.values()
            if isinstance(entry, dict)
            and wid
            and str(entry.get("work_id") or "").strip() == wid
            and not str(entry.get("parent_work_id") or "").strip()
        ),
        None,
    )
    coding_acked = bool(
        confirmed_seq
        and any(
            isinstance(entry, dict)
            and int(entry.get("seq") or 0) > 0
            and int(entry.get("seq") or 0) <= confirmed_seq
            and (
                (wid and str(entry.get("work_id") or "").strip() == wid)
                or (idem and str(entry.get("idempotency_key") or "").strip() == idem)
            )
            and _terminal_delivered_at_boundary(entry)
            for entry in delivered.values()
        )
    )

    objective_status = str(rec.get("exec_objective_check_status") or "")
    durable_result_id = str(rec.get("exec_objective_check_result_id") or "").strip()
    durable_outcome = str(rec.get("exec_objective_check_outcome") or "").strip()
    durable_ack = bool(objective_status == "acknowledged" and wid and durable_result_id and durable_outcome in _OBJECTIVE_OUTCOMES)
    durable_entry = delivered.get(durable_result_id) if durable_result_id else None
    if durable_ack and isinstance(durable_entry, dict):
        durable_ack = bool(
            str(durable_entry.get("parent_work_id") or "").strip() == wid
            and str(durable_entry.get("objective_check_outcome") or "").strip() == durable_outcome
        )
    candidates = []
    if durable_ack:
        candidates.append({
            "result_id": durable_result_id,
            "seq": int(rec.get("exec_objective_check_result_seq") or 0),
            "outcome": durable_outcome,
            "landed_sha": str(rec.get("exec_objective_check_landed_sha") or ""),
            "linked": True,
            "acked": True,
        })
        # The ACK writer first confirmed both the exact linked objective answer and its
        # preceding coding cursor, so this durable fact survives journal pruning as a unit.
        coding_acked = True
    else:
        for result_id, entry in delivered.items():
            if not isinstance(entry, dict):
                continue
            if str(entry.get("parent_work_id") or "").strip() != wid:
                continue
            outcome = str(entry.get("objective_check_outcome") or "").strip()
            seq = int(entry.get("seq") or 0)
            if outcome not in _OBJECTIVE_OUTCOMES or not seq or seq > confirmed_seq:
                continue
            candidates.append({
                "result_id": str(result_id),
                "seq": seq,
                "outcome": outcome,
                "landed_sha": str(entry.get("landed_sha") or ""),
                "linked": True,
                "acked": True,
            })
    if not candidates:
        candidates = [{}]

    rejection = delivered.get("rejected:" + idem) if idem else None
    admission_rejected = bool(
        isinstance(rejection, dict)
        and rejection.get("notice_sent") is True
        and (not rejection.get("idempotency_key") or str(rejection.get("idempotency_key") or "").strip() == idem)
    ) or bool(
        rec.get("exec_admission_rejected") is True
        and not wid
        and str(rec.get("exec_cancel_state") or "") == "terminal_preserved"
        and not durable_ack
    )
    source_map = env_of() if source is None else source
    last_decision = None
    discharged_answer = None
    for item in candidates:
        decision = decide_poll_obligation(
            _objective_poll_raw_facts(
                rec,
                coding_result_acked=coding_acked,
                parent_result=parent_result,
                answer=item,
                answer_acked=bool(item.get("acked")),
                objective_result_linked=bool(item.get("linked")),
                admission_rejected=admission_rejected,
            ),
            binary=(source_map.get("FLEET_EXEC_KERNEL_BIN") or "").strip() or None,
            expected_sha256=(source_map.get("FLEET_EXEC_KERNEL_SHA256") or "").strip() or None,
        )
        last_decision = decision
        if not decision["keep_polling"]:
            discharged_answer = item or None
            break
    result = dict(last_decision or {"keep_polling": True, "disposition": "objective_waiting"})
    result["discharged_answer"] = discharged_answer
    return result


def _terminal_delivered_at_boundary(entry):
    """Objective indeterminate is terminal only as a linked registered-objective answer."""
    if not isinstance(entry, dict):
        return False
    status = str(entry.get("status") or "").strip()
    if status in _TERMINAL_DELIVERED_STATES:
        return True
    return bool(
        status == "indeterminate"
        and str(entry.get("parent_work_id") or "").strip()
        and str(entry.get("objective_check_outcome") or "").strip() in _OBJECTIVE_OUTCOMES
    )



def _normalize_gh_comment(item):
    """Normalize a GitHub REST or GraphQL issue comment dict into {id, author, created_at, updated_at, body}."""
    if not isinstance(item, dict):
        return None
    author = item.get("author")
    if isinstance(author, dict):
        author = author.get("login") or ""
    if not author and isinstance(item.get("user"), dict):
        author = item["user"].get("login") or ""
    return {
        "id": item.get("id"),
        "author": str(author or "").strip(),
        "created_at": str(item.get("created_at") or "").strip(),
        "updated_at": str(item.get("updated_at") or "").strip(),
        "body": item.get("body"),
    }


def _read_disk_reminders(state):
    """Read reminders.json from `state['state_dir']` if configured; returns `(has_store, items)`."""
    state_dir = state.get("state_dir") if isinstance(state, dict) else None
    if not state_dir:
        return False, []
    rfile = os.path.join(str(state_dir), "reminders.json")
    if not os.path.isfile(rfile):
        return True, []
    try:
        with open(rfile, encoding="utf-8") as handle:
            raw = handle.read(1 << 20)
        loaded = D["parse_bounded"](raw) if raw.strip() else []
        items = loaded.get("reminders", []) if isinstance(loaded, dict) else (loaded if isinstance(loaded, list) else [])
        return True, [r for r in items if isinstance(r, dict)]
    except (OSError, ValueError):
        return True, []


def _mandate_alert_recipient(rec, supervisor_id=""):
    """Recipient for mandate reconciliation alerts (`[mandate approval unreadable]` and
    `[mandate cancel error]`): the job's requester (`reports_to`) when it is a valid
    agent name (and not this supervisor itself), falling back to `chief-of-staff`."""
    cos_agent = (D["H"].get("COS_AGENT") if isinstance(D["H"], dict) else None) or "chief-of-staff"
    raw = (rec or {}).get("reports_to")
    cand = raw.strip() if isinstance(raw, str) else ""
    if cand and cand != str(supervisor_id or "") and CALLER_RE.fullmatch(cand):
        return cand
    return cos_agent


def _resolve_intents_gh(engine, repo, *, gh_bin="gh", runner=None):
    """Resolve `(eff_gh, eff_env, eff_runner)` from `engine.intents` for per-repo GitHub auth."""
    intents = getattr(engine, "intents", None) if engine is not None else None
    eff_gh = (getattr(intents, "gh", None) if intents is not None else None) or gh_bin
    eff_env = intents.env_for(repo) if (intents is not None and callable(getattr(intents, "env_for", None))) else None
    return eff_gh, eff_env, runner


def _fetch_github_issue_snapshot(issue_repo, issue_number, *, gh_bin="gh", timeout_s=_GH_MANDATE_READ_TIMEOUT_S, runner=None, gh_env=None, return_updated_at=False):
    """Read an issue's title, full body, and comments via authenticated `gh` CLI (bypassing cache).
    Returns `(title, body, comments)` (or `(title, body, comments, updated_at)` when `return_updated_at=True`)."""
    run = subprocess.run if runner is None else runner
    _empty = (None, None, None, "") if return_updated_at else (None, None, None)
    repo_s = str(issue_repo or "").strip()
    if not repo_s or "/" not in repo_s or not isinstance(issue_number, int) or issue_number <= 0:
        return _empty
    t_s = max(0.2, min(float(timeout_s), 10.0))
    eff_env = dict(gh_env) if isinstance(gh_env, dict) else dict(os.environ)
    eff_env["FLEET_SHIM_CACHE"] = "off"
    run_kw = {"capture_output": True, "text": True, "timeout": t_s, "env": eff_env}
    try:
        r_issue = run(
            [str(gh_bin or "gh"), "api", "repos/%s/issues/%d" % (repo_s, issue_number)],
            **run_kw,
        )
        if r_issue.returncode != 0:
            return _empty
        issue_doc = D["parse_bounded"](r_issue.stdout or "")
        if not isinstance(issue_doc, dict) or not isinstance(issue_doc.get("body"), str):
            return _empty
        r_com = run(
            [str(gh_bin or "gh"), "api", "--paginate", "repos/%s/issues/%d/comments?per_page=100" % (repo_s, issue_number)],
            **run_kw,
        )
        if r_com.returncode != 0:
            return _empty
        raw_comments = D["parse_bounded"](r_com.stdout or "")
        if not isinstance(raw_comments, list):
            return _empty
        norm = [_normalize_gh_comment(c) for c in raw_comments]
        if any(c is None for c in norm):
            return _empty
        title = str(issue_doc.get("title") or "").strip()
        upd = str(issue_doc.get("updated_at") or "").strip()
        return (title, issue_doc["body"], norm, upd) if return_updated_at else (title, issue_doc["body"], norm)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return _empty


def _fetch_github_issue_and_comments(issue_repo, issue_number, *, gh_bin="gh", timeout_s=_GH_MANDATE_READ_TIMEOUT_S, runner=None, gh_env=None):
    """Read an issue body and its comments via the existing authenticated `gh` CLI (zero new secrets).
    Fails closed (returns (None, None)) on any non-zero exit, timeout, or malformed JSON.

    NOTE: All fleet agents post from one GitHub account, so an approval or assessment comment
    does NOT cryptographically prove which human or agent wrote it; do not claim owner
    approval proof from GitHub comment authorship alone."""
    _, body, norm = _fetch_github_issue_snapshot(
        issue_repo, issue_number, gh_bin=gh_bin, timeout_s=timeout_s, runner=runner, gh_env=gh_env,
    )
    return body, norm


def parse_assessment_issue_comments(comments, *, expected_comment_authors=None):
    """Parse `fleet-assessment` blocks from GitHub issue comments with the same fail-closed
    author-pinning and unedited (`created_at == updated_at`) rules as `parse_mandate_issue_comments`.

    NOTE: All fleet agents post from one GitHub account, so an assessment comment does NOT
    cryptographically prove which agent or human wrote it."""
    if comments is None or not isinstance(comments, list) or expected_comment_authors is None:
        return {"lookup": "unreadable", "assessment": None}
    allowed = {str(a).strip().lower() for a in expected_comment_authors if str(a).strip()}
    if not allowed:
        return {"lookup": "unreadable", "assessment": None}
    latest = None
    for item in comments:
        if not isinstance(item, dict):
            return {"lookup": "unreadable", "assessment": None}
        author = str(item.get("author") or "").strip().lower()
        if author not in allowed:
            continue
        body = item.get("body")
        if not isinstance(body, str):
            return {"lookup": "unreadable", "assessment": None}
        matches = list(_ASSESSMENT_BLOCK_RE.finditer(body))
        if matches:
            created_at = str(item.get("created_at") or "").strip()
            updated_at = str(item.get("updated_at") or "").strip()
            if not created_at or not updated_at or created_at != updated_at:
                return {"lookup": "unreadable", "assessment": None}
        for match in matches:
            try:
                parsed = D["parse_bounded"](match.group(1))
            except ValueError:
                return {"lookup": "unreadable", "assessment": None}
            if not isinstance(parsed, dict):
                return {"lookup": "unreadable", "assessment": None}
            latest = parsed
    if latest is None:
        return {"lookup": "absent", "assessment": None}
    return {"lookup": "present", "assessment": latest}


_SIGNED_IN_OID_CACHE = None


def _resolve_signed_in_principal_oid(env=None, *, runner=None):
    """Read the real signed-in Azure principal OID of this process once via `az ad signed-in-user show`.
    Returns '' (fail-closed) if unavailable; NEVER reads caller identity from an approval record."""
    global _SIGNED_IN_OID_CACHE
    if runner is None and _SIGNED_IN_OID_CACHE is not None:
        return _SIGNED_IN_OID_CACHE
    run = subprocess.run if runner is None else runner
    try:
        r = run(["az", "ad", "signed-in-user", "show", "--query", "id", "-o", "tsv"], capture_output=True, text=True, timeout=5.0)
        oid = (r.stdout or "").strip() if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        oid = ""
    if runner is None:
        _SIGNED_IN_OID_CACHE = oid
    return oid


def build_github_mandate_facts(
    issue_repo,
    issue_number,
    *,
    mandate_id,
    grant_version,
    env=None,
    runner=None,
    engine=None,
    principal_oid_provider=None,
    repo_landing_available=False,
    timeout_s=_GH_MANDATE_READ_TIMEOUT_S,
    issue_snapshot=None,
    issue_snapshot_sha256="",
    issue_snapshot_digest=False,
    snapshot_owner_logins=(),
):
    """Build commissioning raw_facts from real independent sources (ZERO tautological copying):
    - Caller identity (`authenticated_principal_id`, `commissioner_id`, `mode_chooser_id`):
      from the signed-in Azure principal OID of this process (missing -> '' -> refused).
    - Current revisions (`requested_*_rev`): hashed directly from the current GitHub issue body.
    - Approved revisions (`approved_criteria_rev`, `approved_deliverable_rev`): strictly from
      the matched approval record (NEVER from the current issue body).
    - Approved plan revision (`approved_plan_rev`) and approved assessment id
      (`approved_assessment_id`): strictly from the matched `fleet-mandate-event` approval record
      (`matched_rec['plan_rev']`, `matched_rec['approved_assessment_id']`) — NEVER from the
      current issue body and NEVER from the `fleet-assessment` comment.
    - `author_id`, `assessor_id`, `assessment_id`, `assessed_*_rev`:
      strictly from the unedited pinned-author `fleet-assessment` comment (NO hardcoded fallbacks).
    - `approval_revoked`: derived strictly from withdrawn events in the comment log.
    - `repo_landing_available`: strictly from caller's real `uses_spire_land` check (default False).
    Off by default (invoked only when CW_FLOOR_REQUIRE_MANDATE=1 and no custom provider is set)."""
    src = env_of() if env is None else env
    authors_raw = (src.get("CW_MANDATE_COMMENT_AUTHORS") or "").strip()
    allowed_authors = {a.strip() for a in authors_raw.split(",") if a.strip()} if authors_raw else None
    gh_bin = (src.get("CW_GH_BIN") or "gh").strip() or "gh"
    eff_gh, eff_env, eff_runner = _resolve_intents_gh(engine, issue_repo, gh_bin=gh_bin, runner=runner)
    if issue_snapshot is not None and isinstance(issue_snapshot, (tuple, list)) and len(issue_snapshot) >= 3:
        _title, body, comments = issue_snapshot[:3]
    else:
        if issue_snapshot_digest:
            _title, body, comments = _fetch_github_issue_snapshot(
                issue_repo, issue_number, gh_bin=eff_gh, timeout_s=timeout_s,
                runner=eff_runner, gh_env=eff_env,
            )
        else:
            _title = ""
            body, comments = _fetch_github_issue_and_comments(
                issue_repo, issue_number, gh_bin=eff_gh, timeout_s=timeout_s,
                runner=eff_runner, gh_env=eff_env,
            )
    if body is not None and comments is not None and issue_snapshot_digest and not issue_snapshot_sha256:
        rendered_snapshot = build_issue_snapshot_brief(
            issue_repo, int(issue_number or 0), body, comments,
            fetched_at="1970-01-01T00:00:00Z", owner_logins=snapshot_owner_logins, title=_title,
        )
        issue_snapshot_sha256 = issue_snapshot_brief_sha256(rendered_snapshot)
    if body is None or comments is None:
        return {
            "require_mandate": True,
            "deliverable_kind": "report",
            "assessment_verdict": "fail",
            "mandate": {"lookup": "unreadable", "events": [], "mandate_id": str(mandate_id or ""), "grant_version": int(grant_version or 0)},
        }
    revs = extract_exact_plan_revisions(body)
    m_parsed = parse_mandate_issue_comments(comments, expected_comment_authors=allowed_authors)
    a_parsed = parse_assessment_issue_comments(comments, expected_comment_authors=allowed_authors)
    asmt = a_parsed["assessment"] if a_parsed["lookup"] == "present" and isinstance(a_parsed["assessment"], dict) else {}
    matched_rec = {}
    for ev in m_parsed["events"]:
        if ev.get("kind") == "issued":
            r = ev.get("record") or {}
            if r.get("mandate_id") == str(mandate_id or "") and int(r.get("grant_version") or 0) == int(grant_version or 0):
                matched_rec = r
                break
    is_revoked = any(
        ev.get("kind") == "withdrawn"
        and ev.get("mandate_id") == str(mandate_id or "")
        and int(ev.get("grant_version") or 0) == int(grant_version or 0)
        for ev in m_parsed["events"]
    )
    ceil = matched_rec.get("ceiling") if isinstance(matched_rec.get("ceiling"), dict) else {}
    caller_oid = str(principal_oid_provider() if callable(principal_oid_provider) else _resolve_signed_in_principal_oid(src)).strip()
    deliverable_kind = str(matched_rec.get("deliverable_kind") or "")
    if deliverable_kind not in ("report", "required_landed_code"):
        # Pass syntactically valid wire enums so Lean's checkMandateActive runs first and returns
        # a typed refusal (mandate_absent / mandate_unreadable, rc 2, recorded & readable)
        # instead of JSON-RPC -32602 Invalid params.
        fail_lookup = "absent" if (m_parsed["lookup"] == "absent" or not matched_rec) else "unreadable"
        if m_parsed["lookup"] == "unreadable":
            fail_lookup = "unreadable"
        return {
            "require_mandate": True,
            "issue_body": body,
            "source_repo": str(issue_repo or "").strip(),
            "source_issue": int(issue_number or 0),
            "source_body_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
            "snapshot_sha256": str(issue_snapshot_sha256 or "").strip(),
            "deliverable_kind": "report",
            "assessment_verdict": "fail",
            "mandate": {
                "lookup": fail_lookup,
                "events": m_parsed["events"],
                "mandate_id": str(mandate_id or ""),
                "grant_version": int(grant_version or 0),
                "mandate_repo": str(issue_repo or ""),
                "mandate_issue": int(issue_number or 0),
            },
        }
    return {
        "require_mandate": True,
        "issue_body": body,
        "source_repo": str(issue_repo or "").strip(),
        "source_issue": int(issue_number or 0),
        "source_body_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
        "snapshot_sha256": str(issue_snapshot_sha256 or "").strip(),
        "authenticated_principal_id": caller_oid,
        "approver_id": str(matched_rec.get("granted_approve_actor") or ""),
        "author_id": str(asmt.get("author_id") or ""),
        "approval_id": "%s:%d" % (str(mandate_id or ""), int(grant_version or 0)),
        "approval_revoked": is_revoked,
        "approval_expires_epoch_s": int(ceil.get("deadline_epoch_s") or 0),
        "deliverable_kind": deliverable_kind,
        "repo_landing_available": bool(repo_landing_available),
        "delegation_supported": (src.get("CW_FLOOR_DELEGATION_SUPPORTED") or "").strip().lower() in ("1", "true", "yes"),
        "requested_deliverable_rev": revs["delivery_rev"],
        "approved_deliverable_rev": str(matched_rec.get("delivery_rev") or ""),
        "assessed_deliverable_rev": str(asmt.get("assessed_deliverable_rev") or ""),
        "requested_plan_rev": revs["plan_rev"],
        "approved_plan_rev": str(matched_rec.get("plan_rev") or ""),
        "assessed_plan_rev": str(asmt.get("assessed_plan_rev") or ""),
        "requested_criteria_rev": revs["criteria_rev"],
        "approved_criteria_rev": str(matched_rec.get("criteria_rev") or ""),
        "assessed_criteria_rev": str(asmt.get("assessed_criteria_rev") or ""),
        "assessor_id": str(asmt.get("assessor_id") or ""),
        "assessment_id": str(asmt.get("assessment_id") or ""),
        "approved_assessment_id": str(matched_rec.get("approved_assessment_id") or ""),
        "assessment_verdict": str(asmt.get("assessment_verdict") or "fail"),
        "mandate": {
            "lookup": m_parsed["lookup"],
            "events": m_parsed["events"],
            "mandate_id": str(mandate_id or ""),
            "grant_version": int(grant_version or 0),
            "commissioner_id": caller_oid,
            "mode_chooser_id": caller_oid,
            "action_held": bool(asmt.get("action_held", False)),
            "requested_goal_rev": revs["goal_rev"],
            "mandate_repo": str(issue_repo or ""),
            "mandate_issue": int(issue_number or 0),
        },
    }


def _resolve_target_floor_env_and_tenant(env=None):
    """Derive target Floor (environment, tenant_id) strictly from transport/Floor config,
    NEVER from approval facts. Unknown values return '' so Lean refuses fail-closed."""
    src = env_of() if env is None else env
    target_env = (src.get("CW_FLOOR_ENVIRONMENT") or src.get("FLOOR_ENVIRONMENT") or "").strip().lower()
    if not target_env:
        base_url = (src.get("CW_FLOOR_EXEC_BASE_URL") or src.get("FLOOR_URL") or "").strip().lower()
        if "-stg." in base_url or "-stg/" in base_url:
            target_env = "staging"
    target_tenant = (src.get("CW_FLOOR_TENANT_ID") or src.get("FLOOR_TENANT_ID") or "").strip()
    return target_env, target_tenant


def _parse_client_label_mandate(label):
    """Parse '<mandate_id>.v<grant_version>' from client_label; returns (mandate_id, version) or ('', 0)."""
    raw = str(label or "").strip()
    if ".v" not in raw:
        return "", 0
    mid, _, ver_s = raw.rpartition(".v")
    if not mid or not ver_s.isdigit() or int(ver_s) <= 0:
        return "", 0
    return mid, int(ver_s)


def format_mandate_issue_comment(event):
    """Format a mandate `issued` or `withdrawn` event as a Markdown issue comment block."""
    if not isinstance(event, dict) or event.get("kind") not in ("issued", "withdrawn"):
        raise ValueError("mandate event must be a dict with kind 'issued' or 'withdrawn'")
    payload = json.dumps(event, sort_keys=True, indent=2)
    return "```fleet-mandate-event\n%s\n```\n" % payload


def parse_mandate_issue_comments(comments, *, expected_comment_authors=None):
    """Parse append-only mandate events from GitHub issue comments (fail-closed).
    Returns {'lookup': 'present'|'absent'|'unreadable', 'events': [...]}.
    Fail-closed rules:
    - Missing/empty expected_comment_authors -> lookup='unreadable' (never trusts every author).
    - Any comment carrying a fleet-mandate-event block that was edited after posting
      (missing created_at/updated_at or created_at != updated_at) -> lookup='unreadable'.
    - Any unreadable source or malformed fleet-mandate-event block -> lookup='unreadable'."""
    if comments is None or not isinstance(comments, list):
        return {"lookup": "unreadable", "events": []}
    if expected_comment_authors is None:
        return {"lookup": "unreadable", "events": []}
    allowed = {str(a).strip().lower() for a in expected_comment_authors if str(a).strip()}
    if not allowed:
        return {"lookup": "unreadable", "events": []}
    events = []
    for item in comments:
        if not isinstance(item, dict):
            return {"lookup": "unreadable", "events": []}
        author = str(item.get("author") or "").strip().lower()
        if author not in allowed:
            continue
        body = item.get("body")
        if not isinstance(body, str):
            return {"lookup": "unreadable", "events": []}
        matches = list(_MANDATE_EVENT_BLOCK_RE.finditer(body))
        if matches:
            created_at = str(item.get("created_at") or "").strip()
            updated_at = str(item.get("updated_at") or "").strip()
            if not created_at or not updated_at or created_at != updated_at:
                return {"lookup": "unreadable", "events": []}
        for match in matches:
            try:
                ev = D["parse_bounded"](match.group(1))
            except ValueError:
                return {"lookup": "unreadable", "events": []}
            if not isinstance(ev, dict) or ev.get("kind") not in ("issued", "withdrawn"):
                return {"lookup": "unreadable", "events": []}
            if ev["kind"] == "issued" and not isinstance(ev.get("record"), dict):
                return {"lookup": "unreadable", "events": []}
            if ev["kind"] == "withdrawn" and (not isinstance(ev.get("mandate_id"), str) or not isinstance(ev.get("grant_version"), int)):
                return {"lookup": "unreadable", "events": []}
            events.append(ev)
    if not events:
        return {"lookup": "absent", "events": []}
    return {"lookup": "present", "events": events}


def _markdown_section_text(body, headings):
    """Extract normalized text under the first matching Markdown H2 heading, ignoring
    `## ` lines inside fenced code blocks, or '' if absent."""
    lines = (body or "").splitlines()
    wanted = {h.strip().lower() for h in headings}
    collecting = False
    in_fence = False
    buf = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            if collecting:
                buf.append(line.rstrip())
            continue
        if not in_fence and stripped.startswith("## "):
            if collecting:
                break
            if stripped[3:].strip().lower() in wanted:
                collecting = True
            continue
        if collecting:
            buf.append(line.rstrip())
    return "\n".join(buf).strip()


def extract_brief_from_issue_body(issue_body):
    """Extract the verbatim `## Goal`, `## Plan`, and `## Criteria` sections from `issue_body`.

    Ignores `## ` lines inside fenced code blocks. Refuses fail-closed if any of the
    three sections is missing, duplicated, or empty. Excludes `## Delivery` and all
    other sections.
    """
    if not isinstance(issue_body, str) or not issue_body.strip():
        raise D["Refusal"]("refused: --brief-from-issue issue body is empty or unreadable; nothing was sent")
    required = ("goal", "plan", "criteria")
    counts = {k: 0 for k in required}
    sections = {}
    current_key = None
    current_heading = ""
    current_lines = []
    in_fence = False

    def _flush():
        if current_key is not None and current_key not in sections:
            body_text = "\n".join(current_lines).strip()
            sections[current_key] = (current_heading, body_text)

    for line in issue_body.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            if current_key is not None:
                current_lines.append(line.rstrip())
            continue
        if not in_fence and stripped.startswith("## "):
            _flush()
            current_key = None
            current_heading = ""
            current_lines = []
            title = stripped[3:].strip().lower()
            if title in counts:
                counts[title] += 1
                current_key = title
                current_heading = stripped
            continue
        if current_key is not None:
            current_lines.append(line.rstrip())
    _flush()

    missing = [k for k in required if counts[k] == 0]
    if missing:
        raise D["Refusal"]("refused: --brief-from-issue missing required section(s): %s; nothing was sent" % ", ".join(missing))
    dups = [k for k in required if counts[k] > 1]
    if dups:
        raise D["Refusal"]("refused: --brief-from-issue duplicate section(s): %s; nothing was sent" % ", ".join(dups))
    empty = [k for k in required if not sections.get(k, ("", ""))[1]]
    if empty:
        raise D["Refusal"]("refused: --brief-from-issue empty section(s): %s; nothing was sent" % ", ".join(empty))

    parts = [f"{sections[k][0]}\n\n{sections[k][1]}" for k in required]
    return "\n\n".join(parts) + "\n"


_LAST_LINE_FLEET_FROM_RE = re.compile(r"^<!--\s*fleet-switchboard:from=([A-Za-z0-9_.-]+)\s*-->$")
SNAPSHOT_BRIEF_MAX_BYTES = 65536


def last_line_fleet_signer(text):
    """Return the fleet signer ONLY when the last non-empty line of the FULL text is an exact
    `<!-- fleet-switchboard:from=<agent> -->` marker. Ignores markers embedded earlier in text."""
    if not isinstance(text, str):
        return None
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return None
    m = _LAST_LINE_FLEET_FROM_RE.match(lines[-1])
    return m.group(1) if m else None


def _snapshot_owner_logins(repo, *, config=None, env=None):
    """Collect allowed owner GitHub logins for `repo` from CW_MANDATE_COMMENT_AUTHORS and config['gh_users']."""
    found = set()
    src_env = env if isinstance(env, dict) else env_of()
    raw_authors = str(src_env.get("CW_MANDATE_COMMENT_AUTHORS") or "").strip()
    for part in raw_authors.split(","):
        login = part.strip().lower()
        if login:
            found.add(login)
    gh_users = (config or {}).get("gh_users") if isinstance(config, dict) else None
    if isinstance(gh_users, dict) and repo:
        owner_prefix = repo.split("/", 1)[0].lower() + "/*" if "/" in repo else ""
        for pat, login in gh_users.items():
            p = str(pat or "").strip().lower()
            if p == repo.lower() or (owner_prefix and p == owner_prefix):
                val = str(login or "").strip().lower()
                if val:
                    found.add(val)
    return sorted(found)


def issue_snapshot_brief_sha256(rendered):
    """Digest exact rendered snapshot instructions, excluding only fetch timestamp metadata."""
    if not isinstance(rendered, str):
        return ""
    parts = rendered.splitlines(keepends=True)
    for index, line in enumerate(parts):
        if line.startswith("- Snapshot-At: "):
            del parts[index]
            break
    canonical = "".join(parts)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_issue_snapshot_brief(
    repo, number, issue_body, comments=None, *,
    fetched_at=None, owner_logins=(), title="", max_bytes=SNAPSHOT_BRIEF_MAX_BYTES,
):
    """Build a self-contained order snapshot for ANY ordinary issue (no Goal/Plan/Criteria duty).

    - Header carries source link, UTC timestamp, canonical SHA-256 checksum, and title.
    - Comments are filtered strictly to those from an owner login (`owner_logins`) that are either
      unsigned or signed on their last non-empty line by `cos`. Strangers (even with a `from=cos`
      marker) and non-cos agent comments are omitted and counted, never included.
    - No silent truncation: preserves full text up to `max_bytes` (default 65536 bytes) and refuses
      visibly if the assembled snapshot exceeds `max_bytes`.
    """
    repo_s = str(repo or "").strip()
    if not repo_s or "/" not in repo_s:
        raise D["Refusal"]("refused: --snapshot-issue requires owner/repo; nothing was sent")
    if not isinstance(number, int) or isinstance(number, bool) or number <= 0:
        raise D["Refusal"]("refused: --snapshot-issue requires a positive --issue number; nothing was sent")
    if not isinstance(issue_body, str) or not issue_body.strip():
        raise D["Refusal"]("refused: --snapshot-issue issue body is empty or unreadable; nothing was sent")

    stamp = str(fetched_at or rfc3339()).strip()
    owner_set = {str(u).strip().lower() for u in (owner_logins or ()) if str(u).strip()}
    included = []
    omitted_count = 0
    for c in comments or ():
        if not isinstance(c, dict):
            omitted_count += 1
            continue
        author = str(((c.get("user") or {}).get("login") if isinstance(c.get("user"), dict) else c.get("author")) or "").strip()
        body = c.get("body") if isinstance(c.get("body"), str) else ""
        # Governance records describe approval state; they are not owner instructions and
        # cannot contain a digest of a snapshot in which that record is itself embedded.
        if _MANDATE_EVENT_BLOCK_RE.search(body) or _ASSESSMENT_BLOCK_RE.search(body):
            omitted_count += 1
            continue
        sig = last_line_fleet_signer(body)
        is_owner_acct = bool(author and author.lower() in owner_set)
        is_cos_signed = is_owner_acct and (sig == "cos")
        is_owner_unsigned = is_owner_acct and (sig is None)
        if not (is_cos_signed or is_owner_unsigned):
            omitted_count += 1
            continue
        cid = str(c.get("id") or "")
        created = str(c.get("created_at") or c.get("updated_at") or "")
        included.append({"id": cid, "author": author, "created_at": created, "signed_by": sig or "", "body": body})

    canonical = json.dumps(
        {
            "repo": repo_s,
            "number": int(number),
            "title": str(title or ""),
            "body": issue_body,
            "comments": included,
            "omitted_other_comments": omitted_count,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    checksum = hashlib.sha256(canonical).hexdigest()

    lines = [
        "## Issue Snapshot (read-only order input)",
        "- Source: https://github.com/%s/issues/%d" % (repo_s, int(number)),
        "- Snapshot-At: %s" % stamp,
        "- Snapshot-SHA256: %s" % checksum,
        "- Included-Comments: %d (owner account unsigned or last-line cos-signed only; omitted_other_comments=%d)" % (len(included), omitted_count),
        "- Scope-Rule: Later edits and comments arrive as op=send messages and NEVER alter an approved plan; if scope changes, a new plan is required.",
    ]
    if title:
        lines.append("- Title: %s" % scrub(title, 200))
    lines.append("")
    lines.append("### Issue Body")
    lines.append(issue_body.strip())
    if included:
        lines.append("")
        lines.append("### Relevant Comments (owner or cos-signed)")
        for inc in included:
            tag = " [signed:cos]" if inc["signed_by"] == "cos" else ""
            lines.append("")
            lines.append("#### Comment %s by @%s (%s)%s" % (inc["id"] or "?", inc["author"], inc["created_at"] or "unknown-time", tag))
            lines.append(inc["body"].strip())
    rendered = "\n".join(lines) + "\n"
    size_b = len(rendered.encode("utf-8"))
    if size_b > int(max_bytes):
        raise D["Refusal"](
            "refused: --snapshot-issue brief is %d bytes (limit %d bytes); shorten the issue or pass --brief-file; nothing was sent"
            % (size_b, int(max_bytes))
        )
    return rendered


def extract_exact_plan_revisions(issue_body, *, comments=None):
    """Read exact goal_rev, plan_rev, criteria_rev, delivery_rev from an issue body.
    - plan_rev is ALWAYS the full 64-hex sha256 of the entire issue_body (if a ## Plan
      section exists; missing ## Plan returns '').
    - goal_rev, criteria_rev, delivery_rev are ALWAYS the full 64-hex sha256 of their
      respective Markdown sections (ignoring ## inside code fences; missing returns '').
    - If a written `<key>: <val>` line is present and disagrees with the computed hash,
      that revision is set to '' (refused fail-closed; written lines never override hashes)."""
    if not isinstance(issue_body, str) or not issue_body.strip():
        return {"goal_rev": "", "plan_rev": "", "criteria_rev": "", "delivery_rev": "", "assessment": None}
    written = {}
    for m in _REV_LINE_RE.finditer(issue_body):
        written[m.group(1)] = m.group(2)

    revs = {}
    plan_sec = _markdown_section_text(issue_body, ("plan",))
    revs["plan_rev"] = ("sha256:" + hashlib.sha256(issue_body.encode("utf-8")).hexdigest()) if plan_sec else ""
    section_map = {
        "goal_rev": ("goal", "intent"),
        "criteria_rev": ("criteria", "done when"),
        "delivery_rev": ("delivery",),
    }
    for key, headings in section_map.items():
        sec = _markdown_section_text(issue_body, headings)
        revs[key] = ("sha256:" + hashlib.sha256(sec.encode("utf-8")).hexdigest()) if sec else ""

    for key, val in written.items():
        if revs.get(key) and val != revs[key]:
            revs[key] = ""

    assessment = None
    if isinstance(comments, list):
        for item in comments:
            if not isinstance(item, dict) or not isinstance(item.get("body"), str):
                continue
            for match in _ASSESSMENT_BLOCK_RE.finditer(item["body"]):
                try:
                    parsed = D["parse_bounded"](match.group(1))
                except ValueError:
                    assessment = None
                    continue
                if isinstance(parsed, dict):
                    assessment = parsed
    revs["assessment"] = assessment
    return revs


def reconcile_mandate_running_work(record, *, lookup, events, mandate_id, grant_version, now_epoch_s, transport, save_record=None, bind_work_id=None):
    """Evaluate running work against compiled Lean `exec.mandate_running_action` and drive
    Floor cancel retries via the existing `cancel_http_work` / `reconcile_cancel_http_work`
    loop until Floor confirms terminal state. Zero policy logic in Python; zero new store."""
    from fleetkit.exec_client import cancel_http_work, reconcile_cancel_http_work
    from fleetkit.exec_client.codec import CodecError, validate_idempotency_key
    from fleetkit.exec_client.kernel import decide_mandate_running_action

    action = decide_mandate_running_action({
        "lookup": str(lookup),
        "events": list(events or []),
        "mandate_id": str(mandate_id),
        "grant_version": int(grant_version),
        "now_epoch_s": int(now_epoch_s),
    })
    if not action["issue_cancel"]:
        return {"action": action, "cancel_decision": None, "confirmed": False}

    prior_cancel = str(record.get("exec_cancel_state") or "active")
    idem_key = str(record.get("exec_idempotency_key") or "")
    original_wid = str(record.get("work_id") or "").strip()
    wid = original_wid
    exact_lookup = None

    # An empty queued-record binding is authorized only by an exact admitted point read.
    # Resolve it before changing any cancel-owned field so a mismatched generation stays byte-identical.
    if not wid:
        if not idem_key or not hasattr(transport, "lookup_by_idempotency_key"):
            return {"action": action, "cancel_decision": None, "confirmed": False}
        exact_lookup = transport.lookup_by_idempotency_key(idem_key)
        lookup_problem = _admission_lookup_problem(
            exact_lookup,
            idem_key=idem_key,
            spec_sha256=str(record.get("exec_spec_sha256") or ""),
        )
        if lookup_problem:
            detail = "spec digest mismatch" if lookup_problem == "admission_lookup_spec_mismatch" else lookup_problem
            raise D["CloudError"]("mandate lookup refused (%s: %s)" % (lookup_problem, detail))
        if str(exact_lookup.get("lookup_status") or "") != "admitted":
            return {"action": action, "cancel_decision": None, "confirmed": False}
        try:
            wid = validate_idempotency_key(exact_lookup.get("work_id"))
        except CodecError:
            return {"action": action, "cancel_decision": None, "confirmed": False}

    # Record withdrawal reason on the cloud record BEFORE sending cancel so it survives a restart
    # between cancel and receipt delivery (manual cancels never set exec_cancel_reason_kind='approval_withdrawn').
    for ev in reversed(list(events or [])):
        if (
            isinstance(ev, dict)
            and ev.get("kind") == "withdrawn"
            and str(ev.get("mandate_id") or "") == str(mandate_id)
            and int(ev.get("grant_version") or 0) == int(grant_version)
        ):
            record["exec_cancel_reason_kind"] = "approval_withdrawn"
            w_reason = str(ev.get("reason") or "").strip()
            if w_reason:
                record["exec_cancel_reason"] = scrub(w_reason, 160)
            if save_record is not None:
                save_record(record)
            break

    pending_save_error = None
    if wid and wid != original_wid:
        record["work_id"] = wid
        try:
            if bind_work_id is not None:
                bind_work_id(wid, exact_lookup)
            elif save_record is not None:
                save_record(record)
        except Exception as err:
            # The exact point read still authorizes cancellation, but never copy an unbound ID
            # into a replacement generation or lose its visible save error.
            pending_save_error = err
            record["work_id"] = original_wid

    try:
        if prior_cancel in ("cancelled", "terminal_preserved"):
            dec = {
                "next_state": prior_cancel,
                "mark_record_cancelled": prior_cancel == "cancelled",
                "allow_remove_record": True,
                "label": "cancelled" if prior_cancel == "cancelled" else "finished",
                "error_code": "",
            }
        elif prior_cancel in ("cancel_unknown", "cancelling"):
            res = reconcile_cancel_http_work(transport=transport, idempotency_key=idem_key, work_id=wid, prior_state=prior_cancel)
            dec = res["decision"]
            if str(dec.get("next_state") or "") == "active":
                # A point read still showing the job running did not observe the
                # prior cancel. Retry the same cancel in this pass, and let the
                # authoritative cancel result determine the persisted state.
                res = cancel_http_work(transport=transport, work_id=wid, idempotency_key=idem_key, prior_state=prior_cancel)
                dec = res["decision"]
        elif exact_lookup is not None and str(exact_lookup.get("state") or "") in ("cancelled", "done", "failed"):
            res = reconcile_cancel_http_work(transport=transport, idempotency_key=idem_key, work_id=wid, prior_state="cancel_unknown")
            dec = res["decision"]
        else:
            res = cancel_http_work(transport=transport, work_id=wid, idempotency_key=idem_key, prior_state=prior_cancel)
            dec = res["decision"]
    except Exception as cancel_err:
        if pending_save_error is not None:
            raise pending_save_error from cancel_err
        raise

    record["exec_cancel_state"] = dec["next_state"]
    if save_record is not None:
        try:
            save_record(record)
        except Exception as state_err:
            if pending_save_error is not None:
                raise pending_save_error from state_err
            raise
    if pending_save_error is not None:
        raise pending_save_error
    return {
        "action": action,
        "cancel_decision": dec,
        "confirmed": bool(dec.get("allow_remove_record")),
    }


def _act_floor(op, args, runner, now):
    H, LaunchError = D["H"], D["H"]["LaunchError"]
    record = D["route"](args.name) if D["valid_name"](getattr(args, "name", None)) else None
    if not is_floor(record): raise LaunchError("%s has no Floor session record" % getattr(args, "name", "?"))
    require_legacy_floor_record(record, op, args.name)
    engine, state, _ = H["build_engine"](runner, now, "cli")
    kind = H["gates_caller_kind"](runner, now)
    if not D["_may_retire"](kind, record):
        D["_audit"](engine, "cloud.%s_denied" % op, args.name, {"why": scrub(kind[1], 120)})
        raise LaunchError("only the operator, the Chief of Staff or %s's own boss may %s it" % (args.name, op))
    seq, held = int(record.get("seq", 1)) + 1, transport()
    key = act_key(record["session"], op, seq)
    receipt = _call(held.act, floor_who(), record["work_id"], op, key, seq)
    saved, why = _merge_cloud_record(state, record, {"seq": seq})
    if not saved:
        raise LaunchError("%s: action may have taken effect but record sequence could not be saved (%s)" % (args.name, scrub(why, 60)))
    record["seq"] = seq
    ack = _wait_ack(held, key, receipt)
    D["_audit"](engine, "cloud." + op, args.name, {"seq": seq, "backend": "floor", "ack": ack})
    if ack is None or str(ack).startswith(("refused", "rejected")):
        raise LaunchError("%s: %s" % (args.name, scrub(ack or ("%s was not acknowledged within 15s" % op), 120)))
    print("%s: %s (Floor session %s)" % (args.name, scrub(ack, 80), record.get("session")))
    return H["EXIT_OK"]

def rollback_to_pane(state, name, pane_id, cancel_fn=None):
    """Rollback of a cloud orchestrator to a local pane: cancel its Floor session, remove the record once retired, name the pane."""
    record = D["load_record"](state, name)
    if record is not None and is_exec_http(record):
        record_path = os.path.join(str(state), "cloud", name + ".json")
        expected_before_cancel = _read_safe_json_obj(record_path, max_bytes=65536) or dict(record)
        from fleetkit.core.kernel_client import KernelError
        from fleetkit.exec_client import CodecError, TransportError, cancel_http_work, reconcile_cancel_http_work
        from fleetkit.exec_client.floor_adapter import resolve_exec_transport_mode
        try:
            if cancel_fn is None and resolve_exec_transport_mode(_ensure_floor_settings()) == "legacy":
                return {"worker": name, "pane": pane_id, "rolled_back": False, "error": "cancel is not supported yet for exec_transport=%s" % (record.get("exec_transport") or "http")}
            if cancel_fn is not None:
                res = cancel_fn(record)
            else:
                prior_cancel = str(record.get("exec_cancel_state") or "active")
                idem_key = str(record.get("exec_idempotency_key") or "")
                wid = str(record.get("work_id") or "")
                if prior_cancel in ("cancelled", "terminal_preserved"):
                    res = {
                        "decision": {
                            "next_state": prior_cancel,
                            "mark_record_cancelled": prior_cancel == "cancelled",
                            "allow_remove_record": True,
                            "label": "cancelled" if prior_cancel == "cancelled" else "finished",
                            "error_code": "",
                        }
                    }
                elif prior_cancel in ("cancel_unknown", "cancelling") and not idem_key:
                    return {
                        "worker": name,
                        "pane": pane_id,
                        "rolled_back": False,
                        "state": "unknown",
                        "error": "missing_idempotency_key",
                    }
                else:
                    tr, _, _, _ = _exec_http_lifecycle_transport()
                    if prior_cancel in ("cancel_unknown", "cancelling"):
                        res = reconcile_cancel_http_work(transport=tr, idempotency_key=idem_key, work_id=wid, prior_state=prior_cancel)
                    else:
                        res = cancel_http_work(transport=tr, work_id=wid, idempotency_key=idem_key, prior_state=prior_cancel)
        except (D["Refusal"], TransportError, CodecError, KernelError) as err:
            return {"worker": name, "pane": pane_id, "rolled_back": False, "error": scrub(err, 120)}
        dec = (res or {}).get("decision") if isinstance(res, dict) else None
        identity_ok, confirmed_work_id = _confirmed_lifecycle_work_id(expected_before_cancel, res)
        if not identity_ok:
            return {"worker": name, "pane": pane_id, "rolled_back": False, "state": "unknown", "error": "record_changed_concurrently"}
        if not isinstance(dec, dict) or not dec.get("allow_remove_record"):
            if isinstance(dec, dict) and dec.get("next_state"):
                def cancel_owned(fresh):
                    fresh_wid = str(fresh.get("work_id") or "").strip()
                    if confirmed_work_id and fresh_wid and fresh_wid != confirmed_work_id:
                        return None
                    fields = _monotonic_exec_cancel_fields(fresh, dec["next_state"])
                    if confirmed_work_id and not fresh_wid:
                        fields["work_id"] = confirmed_work_id
                    return fields
                saved, why = _merge_cloud_record(state, record, cancel_owned)
                if not saved:
                    return {"worker": name, "pane": pane_id, "rolled_back": False, "state": dec.get("label", "unknown"), "error": "cancel_record_persist_failed:%s" % why}
                record["exec_cancel_state"] = dec["next_state"]
                if confirmed_work_id and not str(record.get("work_id") or "").strip():
                    record["work_id"] = confirmed_work_id
            return {
                "worker": name,
                "pane": pane_id,
                "rolled_back": False,
                "state": (dec or {}).get("label", "unknown"),
                "error": (dec or {}).get("error_code", "cancel_outcome_unknown"),
            }
        fresh_record = _read_safe_json_obj(record_path, max_bytes=65536)
        if not isinstance(fresh_record, dict) or not _same_cloud_record_identity(
            fresh_record, expected_before_cancel, confirmed_work_id=confirmed_work_id
        ):
            return {"worker": name, "pane": pane_id, "rolled_back": False, "state": "unknown", "error": "record_changed_concurrently"}
        lifecycle_record = dict(fresh_record, exec_cancel_state=dec.get("next_state") or "active")
        if confirmed_work_id and not str(lifecycle_record.get("work_id") or "").strip():
            lifecycle_record["work_id"] = confirmed_work_id
        objective_registered = bool(
            str(lifecycle_record.get("exec_objective_check_status") or "") in ("registered", "acknowledged")
            or str(lifecycle_record.get("exec_objective_check_sha256") or "").strip()
        )
        if objective_registered:
            try:
                obligation = _objective_lifecycle_poll_obligation(state, lifecycle_record)
            except (D["Refusal"], KernelError, CodecError) as err:
                return {"worker": name, "pane": pane_id, "rolled_back": False, "state": "finished", "error": "objective_policy_unavailable: %s" % scrub(err, 80)}
            if obligation["keep_polling"]:
                def retain_owned(fresh):
                    fresh_wid = str(fresh.get("work_id") or "").strip()
                    if confirmed_work_id and fresh_wid and fresh_wid != confirmed_work_id:
                        return None
                    fields = _monotonic_exec_cancel_fields(fresh, dec.get("next_state") or "active")
                    if confirmed_work_id and not fresh_wid:
                        fields["work_id"] = confirmed_work_id
                    return fields
                retained, why = _merge_cloud_record(state, expected_before_cancel, retain_owned)
                if not retained:
                    return {"worker": name, "pane": pane_id, "rolled_back": False, "state": "finished", "error": "record_retention_failed:%s" % why}
                return {"worker": name, "pane": pane_id, "rolled_back": False, "state": "finished", "error": "objective_result_pending"}
        if not _remove_cloud_record_if_expected(
            record_path, expected_before_cancel, confirmed_work_id=confirmed_work_id
        ):
            return {"worker": name, "pane": pane_id, "rolled_back": False, "state": "unknown", "error": "record_changed_concurrently"}
        return {"worker": name, "pane": pane_id, "rolled_back": True, "state": dec.get("label", "cancelled")}
    if record is not None and is_floor(record):
        cancel = cancel_fn or (lambda rec: _call(transport().cancel, floor_who(), rec["work_id"], cancel_key(rec["session"], int(rec.get("seq", 1)) + 1),
                                                 int(rec.get("seq", 1)) + 1))
        answer = cancel(record)
        if isinstance(answer, dict) and answer.get("reserved"): return {"worker": name, "pane": pane_id, "rolled_back": False}
        remove_refusal = []
        if not _remove_exact_cloud_record(state, record, detail_out=remove_refusal):
            return {"worker": name, "pane": pane_id, "rolled_back": False,
                    "error": (remove_refusal or ["record_removed"])[0]}
    return {"worker": name, "pane": pane_id, "rolled_back": True}
SESSION_RE = re.compile(r"ses_[0-9a-f]{16}|wrk_[0-9a-f]{24}|ct-[a-z0-9-]+|floor-controller")  # ses_+16 hex = session_key; wrk_+24 hex = WorkSpec session; ct-<slug> = Caretaker /v1/report, a deliberate second shape owned here (hook-event checks stay ses_-only); floor-controller = the Floor controller's own fixed identity (no session record; its requests still need the shared secret)
CHARTER_RE = re.compile(r"(?:[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)?#[0-9]+")
REPORT_STATES = ("done", "failed", "blocked", "question", "working")

def verify_switchboard_auth(header_value, expected_secret):
    """The sender identity from the egress proxy's X-Switchboard-Auth header; anything else raises FloorError 401."""
    bad = FloorError("unauthenticated switchboard request", 401)
    if not isinstance(header_value, str) or not header_value or not expected_secret or len(header_value) > 512: raise bad
    fields = {}
    for part in header_value.split(";"):
        key, sep, value = part.partition("=")
        key = key.strip()
        if not sep or not key or key in fields: raise bad
        fields[key] = value
    agent, session, charter, secret = fields.get("agent"), fields.get("session"), fields.get("charter"), fields.get("secret")
    if set(fields) - {"agent", "session", "charter", "secret"} or secret is None: raise bad
    if not (agent and CALLER_RE.fullmatch(agent) and session and SESSION_RE.fullmatch(session)): raise bad
    if charter is not None and not CHARTER_RE.fullmatch(charter): raise bad
    if not hmac.compare_digest(secret.encode("utf-8"), str(expected_secret).encode("utf-8")): raise bad
    return {"agent": agent, "session": session, "charter": charter}

def ensure_switchboard_auth_file(env=None, fetch_secret=None):
    """The relay credential file: the configured 0600 file when present, else fetched from Key Vault and written atomically (0600). Returns its path, or None."""
    env = os.environ if env is None else env
    auth_file = (env.get("CW_SWITCHBOARD_AUTH_FILE") or "").strip()
    if auth_file and os.path.isfile(auth_file) and stat.S_IMODE(os.stat(auth_file).st_mode) == 0o600: return auth_file
    vault = (env.get("CW_SWITCHBOARD_KEYVAULT") or "").strip()
    secret_name = (env.get("CW_SWITCHBOARD_SECRET_NAME") or "switchboard-relay-auth").strip()
    if not vault: return None
    if fetch_secret is None:
        def fetch_secret(vault_name, name):
            import subprocess
            try:
                done = subprocess.run(["az", "keyvault", "secret", "show", "--vault-name", vault_name, "--name", name, "--query", "value", "-o", "tsv"],
                                      capture_output=True, text=True, timeout=15)
            except subprocess.TimeoutExpired:
                raise FloorError(504, "reading secret %s from vault %s timed out after 15s: retry" % (name, vault_name))
            if done.returncode != 0:
                raise FloorError(502, "could not read secret %s from vault %s (az exit %d): check az login and access" % (name, vault_name, done.returncode))
            return done.stdout.strip()
    value = fetch_secret(vault, secret_name)
    if not isinstance(value, str) or not value.strip(): return None
    path = auth_file or os.path.join(os.path.expanduser("~"), ".config", "fleet-switchboard", "switchboard-relay.auth")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    import tempfile
    fd, tmp = tempfile.mkstemp(prefix=".relay-auth-", dir=os.path.dirname(path) or ".")
    with os.fdopen(fd, "w") as handle:
        handle.write(value.strip() + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    return path

FLOOR_SESSION_SUBROUTE_RE = re.compile(r"\A/v1/floor/sessions/(?!\.\.?(?:/|\Z))([A-Za-z0-9_.-]{1,128})/(findings|console)\Z")
CALLER_KIND_RELAY = "relay"
CALLER_KIND_COS = "cos"
CALLER_KIND_AGENT = "agent"
COS_AGENT_NAMES = frozenset(("cos", "chief-of-staff"))
OPERATOR_CALLER_KINDS = frozenset((CALLER_KIND_RELAY, CALLER_KIND_COS))
ALL_CALLER_KINDS = frozenset((CALLER_KIND_RELAY, CALLER_KIND_COS, CALLER_KIND_AGENT))

# Single authoritative route policy for every /v1 route on the cloud switchboard.
# Any (method, route) absent from this table is refused before any handler runs.
SWITCHBOARD_V1_ROUTE_POLICY = {
    ("GET", "/v1/mode"): OPERATOR_CALLER_KINDS,
    ("POST", "/v1/mode"): OPERATOR_CALLER_KINDS,
    ("POST", "/v1/cloud-sync"): OPERATOR_CALLER_KINDS,
    ("POST", "/v1/cloud-record"): OPERATOR_CALLER_KINDS,
    ("POST", "/v1/pane-state"): OPERATOR_CALLER_KINDS,
    ("POST", "/v1/pane-command"): OPERATOR_CALLER_KINDS,
    ("GET", "/v1/shadow-status"): ALL_CALLER_KINDS,
    ("GET", "/v1/pane-outbox"): ALL_CALLER_KINDS,
    ("POST", "/v1/pane-ack"): ALL_CALLER_KINDS,
    ("POST", "/v1/send"): ALL_CALLER_KINDS,
    ("POST", "/v1/report"): ALL_CALLER_KINDS,
    ("POST", "/v1/remind"): ALL_CALLER_KINDS,
    ("POST", "/v1/talk"): ALL_CALLER_KINDS,
    ("POST", "/v1/retire"): ALL_CALLER_KINDS,
    ("GET", "/v1/intent"): ALL_CALLER_KINDS,
    ("POST", "/v1/intent"): ALL_CALLER_KINDS,
    ("GET", "/v1/decisions"): ALL_CALLER_KINDS,
    ("POST", "/v1/decisions"): ALL_CALLER_KINDS,
    ("POST", "/v1/orders"): ALL_CALLER_KINDS,
    ("POST", "/v1/artifact"): ALL_CALLER_KINDS,
    ("POST", "/v1/waiting-on/event"): ALL_CALLER_KINDS,
    ("GET", "/v1/floor/sessions"): ALL_CALLER_KINDS,
    ("GET", "/v1/floor/sessions/<id>/findings"): ALL_CALLER_KINDS,
    ("GET", "/v1/floor/sessions/<id>/console"): ALL_CALLER_KINDS,
}


def caller_kind_of(auth):
    """Classify a verified X-Switchboard-Auth identity into 'relay', 'cos', or 'agent'."""
    agent = (auth or {}).get("agent") or ""
    if agent == "pane-relay":
        return CALLER_KIND_RELAY
    if agent in COS_AGENT_NAMES:
        return CALLER_KIND_COS
    return CALLER_KIND_AGENT


def effective_v1_sender(auth, body):
    """Sender identity for a /v1 action: always auth['agent'], except when the caller is
    the laptop relay (older laptops that do not rewrite X-Switchboard-Auth) and body provides
    a valid CALLER_RE name."""
    agent = (auth or {}).get("agent") or ""
    if caller_kind_of(auth) == CALLER_KIND_RELAY and isinstance(body, dict):
        claimed = body.get("sender") or body.get("from")
        if isinstance(claimed, str) and CALLER_RE.fullmatch(claimed):
            return claimed
    return agent


def is_caretaker_caller(auth, state=None):
    """True when the verified caller is a Caretaker (ct-* session or caretaker session record)."""
    if not isinstance(auth, dict):
        return False
    if str(auth.get("session") or "").startswith("ct-"):
        return True
    agent = auth.get("agent") or ""
    rec = ((state or {}).get("floor_sessions") or {}).get(agent)
    if isinstance(rec, dict) and (rec.get("mode") == "caretaker" or rec.get("agent") == "caretaker" or rec.get("role") == "caretaker"):
        return True
    p_rec = ((state or {}).get("pane_state") or {}).get(agent)
    if isinstance(p_rec, dict) and isinstance(p_rec.get("fleet"), dict) and p_rec["fleet"].get("role") == "caretaker":
        return True
    return False


def may_retire_v1(auth, name, state=None):
    """True when auth may retire or un-retire `name` (cloud session or any other name).

    Rule: relay and cos may retire any name; an agent may retire itself or a worker it launched
    (reports_to in floor_sessions, pane_state, or registry.json); everyone else is refused.
    """
    if not isinstance(auth, dict) or not name:
        return False
    if caller_kind_of(auth) in OPERATOR_CALLER_KINDS:
        return True
    agent = auth.get("agent") or ""
    if agent == name:
        return True
    target = ((state or {}).get("floor_sessions") or {}).get(name)
    if isinstance(target, dict) and target.get("reports_to") == agent:
        return True
    p_rec = ((state or {}).get("pane_state") or {}).get(name)
    if isinstance(p_rec, dict) and isinstance(p_rec.get("fleet"), dict) and p_rec["fleet"].get("reports_to") == agent:
        return True
    state_dir = (state or {}).get("state_dir")
    if state_dir:
        try:
            rfile = os.path.join(str(state_dir), "registry.json")
            if os.path.isfile(rfile):
                with open(rfile, encoding="utf-8") as handle:
                    raw = handle.read(1 << 20)
                reg = D["parse_bounded"](raw) if raw.strip() else {}
                entry = (reg.get("agents") or {}).get(name) if isinstance(reg, dict) else None
                if isinstance(entry, dict) and agent in (entry.get("reports_to"), entry.get("boss")):
                    return True
        except (OSError, ValueError):
            pass
    return False


def canonical_switchboard_v1_route(path):
    """Normalize a /v1 path (stripping query string and parameterized Floor session ids)."""
    clean = (path or "").split("?", 1)[0]
    match = FLOOR_SESSION_SUBROUTE_RE.fullmatch(clean)
    if match:
        return "/v1/floor/sessions/<id>/" + match.group(2)
    return clean


def authorize_switchboard_v1_route(method, path, auth):
    """Single pre-handler authorization gate against SWITCHBOARD_V1_ROUTE_POLICY.

    Returns (allowed, status, error_message, canonical_route, caller_kind).
    Any route absent from SWITCHBOARD_V1_ROUTE_POLICY is refused (405 if another
    method is defined for the route, else 404). Disallowed caller kinds get 403.
    """
    method_up = (method or "").upper()
    canonical = canonical_switchboard_v1_route(path)
    kind = caller_kind_of(auth)
    allowed = SWITCHBOARD_V1_ROUTE_POLICY.get((method_up, canonical))
    if allowed is None:
        if any(route == canonical for _, route in SWITCHBOARD_V1_ROUTE_POLICY):
            return False, 405, "method not allowed", canonical, kind
        return False, 404, "no such route", canonical, kind
    if kind not in allowed:
        return False, 403, "route restricted to relay and cos", canonical, kind
    return True, 200, None, canonical, kind


def _header_ci(headers, name):
    target = name.lower()
    for k, v in (headers or {}).items():
        if isinstance(k, str) and k.lower() == target:
            return v
    return None


def _v1_load_send_dedup(state):
    """Load durable `send-dedup.json` (when `state_dir` is bound) merged with in-memory `state['send_dedup']`."""
    mem = state.get("send_dedup") if isinstance(state.get("send_dedup"), dict) else {}
    sdir = state.get("state_dir")
    if sdir:
        disk = _read_safe_json_obj(os.path.join(str(sdir), "send-dedup.json"), max_bytes=2 * 1024 * 1024)
        if isinstance(disk, dict):
            merged = dict(disk)
            merged.update(mem)
            return merged
    return dict(mem)


def _v1_record_send_dedup(state, full_key, to, text_sha):
    """Persist `full_key -> {to, text_sha256, at}` AFTER message storage succeeds (24h TTL, 4096 cap)."""
    now_s = int(time.time())
    cutoff = now_s - 86400
    cur = _v1_load_send_dedup(state)
    cleaned = {
        k: v for k, v in cur.items()
        if isinstance(k, str) and isinstance(v, dict) and isinstance(v.get("at"), (int, float)) and v["at"] >= cutoff
    }
    cleaned[full_key] = {"to": to, "text_sha256": text_sha, "at": now_s}
    if len(cleaned) > 4096:
        for old in sorted(cleaned, key=lambda k: cleaned[k]["at"])[:len(cleaned) - 4096]:
            cleaned.pop(old, None)
    state["send_dedup"] = cleaned
    sdir = state.get("state_dir")
    if sdir:
        try:
            _write_private(os.path.join(str(sdir), "send-dedup.json"), json.dumps(cleaned, sort_keys=True))
        except OSError:
            pass


def handle_switchboard_v1(method, path, headers, body_bytes, expected_secret, state=None, artifact_put=None):
    """One request to the in-cluster switchboard: returns (status, body). The sender is the proxy-injected header's agent, never a body field."""
    try: auth = verify_switchboard_auth(_header_ci(headers, "X-Switchboard-Auth"), expected_secret)
    except FloorError as err: return err.status, {"error": str(err)}
    allowed, status, err_msg, _, _ = authorize_switchboard_v1_route(method, path, auth)
    if not allowed:
        return status, {"error": err_msg}
    state = state if state is not None else {}
    for key in ("pane_outbox", "reports", "reminders", "audit"): state.setdefault(key, [])
    route = (method.upper(), path.split("?", 1)[0])
    if route == ("GET", "/v1/mode"):
        if "mode" not in state and state.get("state_dir"): state["mode"] = cluster_switchboard_mode(state["state_dir"])
        return 200, {"mode": state.get("mode") or "shadow"}
    if route == ("GET", "/v1/pane-outbox"):
        return 200, {"messages": [m for m in state["pane_outbox"] if m.get("to") == auth["agent"] or caller_kind_of(auth) in OPERATOR_CALLER_KINDS]}
    body = {}
    if route[0] == "POST":
        try: body = D["parse_bounded"](body_bytes.decode("utf-8")) if body_bytes else {}
        except ValueError: return 400, {"error": "bad request body"}
        if not isinstance(body, dict): return 400, {"error": "bad request body"}
    def _emit_action():
        if route[0] == "POST" and callable(state.get("on_v1_action")):
            state["on_v1_action"](route[1], auth, body, state)
    sender = effective_v1_sender(auth, body)
    if caller_kind_of(auth) != CALLER_KIND_RELAY:
        for spoof in ("sender", "from"):
            if spoof in body and body[spoof] != auth["agent"]:
                state["audit"].append({"event": "spoofed_sender", "agent": auth["agent"], "session": auth["session"], "claimed": scrub(body[spoof], 40)})
    text = scrub(body.get("text", ""), 4000) if isinstance(body.get("text", ""), str) else ""
    if route in (("POST", "/v1/intent"), ("GET", "/v1/intent")):
        if route[0] == "GET" or body.get("action") in ("list", "show"): return 200, {"intents": state.get("intents") or []}
        _emit_action()
        state.setdefault("intents", []).append({"action": body.get("action") or "set", "issue": body.get("issue"), "text": text, "from": auth["agent"]})
        return 200, {"recorded": True, "intents": state["intents"]}
    if route in (("POST", "/v1/decisions"), ("GET", "/v1/decisions")):
        if route[0] == "GET" or body.get("action") in ("list", "show"):
            _emit_action()
            out = {"decisions": state.get("decisions") or []}
            if isinstance(state.get("decisions_file"), dict): out["decisions_file"] = state["decisions_file"]
            return 200, out
        if body.get("action") == "promote":
            is_op = caller_kind_of(auth) in OPERATOR_CALLER_KINDS
            if not is_op and not is_caretaker_caller(auth, state):
                return 403, {"error": "only the Chief of Staff, relay, or a Caretaker may promote a decision"}
            if not is_op:
                claimed_from = body.get("from") or body.get("sender")
                if claimed_from is not None and claimed_from != auth["agent"]:
                    return 403, {"error": "a Caretaker may only promote decisions under its own name"}
                pid = body.get("id")
                if pid and state.get("state_dir"):
                    try:
                        dfile = os.path.join(str(state["state_dir"]), "decisions.json")
                        if os.path.isfile(dfile):
                            with open(dfile, encoding="utf-8") as handle:
                                raw = handle.read(1 << 20)
                            cur = D["parse_bounded"](raw) if raw.strip() else {}
                            for existing in (cur.get("decisions") or []) if isinstance(cur, dict) else []:
                                if isinstance(existing, dict) and existing.get("id") == pid and existing.get("from") not in (None, auth["agent"]):
                                    return 403, {"error": "a Caretaker may not overwrite another caller's decision"}
                    except (OSError, ValueError):
                        pass
        _emit_action()
        title = body.get("title", "")
        cal = {k: scrub(body.get(k) or (body["calibration"] if isinstance(body.get("calibration"), dict) else {}).get(k) or "", 400) for k in ("proposal", "predicted_ruling", "date")}
        entry = {"action": body.get("action") or "batch", "id": body.get("id"), "issue": body.get("issue"), "repo": body.get("repo"),
                 "title": scrub(title, 200) if isinstance(title, str) else "", "rows": body.get("rows") if isinstance(body.get("rows"), list) else [], "from": auth["agent"]}
        if cal["proposal"] or cal["predicted_ruling"] or body.get("action") == "promote": entry["calibration"] = dict(cal, date=cal["date"] or rfc3339())
        state.setdefault("decisions", []).append(entry)
        return 200, dict({"recorded": True, "decisions": state["decisions"]}, **({"decisions_file": state["decisions_file"]} if isinstance(state.get("decisions_file"), dict) else {}))
    if route == ("POST", "/v1/talk"):
        to, ruling = body.get("to") or body.get("name"), body.get("ruling")
        if not isinstance(to, str) or not CALLER_RE.fullmatch(to) or not text: return 400, {"error": "to and text are required"}
        _emit_action()
        state.setdefault("talks", []).append({"from": auth["agent"], "to": to, "text": text, "issue": body.get("issue"), "repo": body.get("repo"),
                                              **({"ruling": ruling} if isinstance(ruling, (dict, str)) and ruling else {}), "at": rfc3339()})
        target = (state.get("floor_sessions") or {}).get(to)
        if not (isinstance(target, dict) and target.get("work_id")):
            state["pane_outbox"].append({"from": auth["agent"], "session": auth["session"], "to": to, "text": text, "issue": body.get("issue"), "repo": body.get("repo")})
            return 200, {"queued": "pane", "recorded": True}
        seq = int(target.get("seq", 1)) + 1
        _call(transport().message, floor_who(), target["work_id"], send_key(target.get("session", to), seq, text), seq, text)
        target["seq"] = seq
        return 200, {"queued": "floor", "recorded": True}
    if route == ("POST", "/v1/mode"):
        if body.get("mode") not in ("shadow", "active"): return 400, {"error": "mode must be shadow or active"}
        state["mode"] = body["mode"]
        if state.get("state_dir"): write_cluster_switchboard_mode(state["state_dir"], body["mode"])
        return 200, {"mode": state["mode"]}
    if route == ("POST", "/v1/send"):
        to = body.get("to")
        if not isinstance(to, str) or not CALLER_RE.fullmatch(to) or not text: return 400, {"error": "to and text are required"}
        raw_dk = body.get("dedup_key")
        dedup_full_key = None
        text_sha = ""
        if raw_dk is not None and raw_dk != "":
            if not isinstance(raw_dk, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,96}", raw_dk.strip()):
                return 400, {"error": "invalid dedup_key"}
            dedup_full_key = "send:%s:%s" % (sender, raw_dk.strip())
            text_sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
            now_d = int(time.time())
            dedup_map = _v1_load_send_dedup(state)
            prior = dedup_map.get(dedup_full_key)
            if isinstance(prior, dict) and isinstance(prior.get("at"), (int, float)) and (now_d - prior["at"]) <= 86400:
                if prior.get("to") == to and prior.get("text_sha256") == text_sha:
                    return 200, {"queued": "pane", "dedup": True}
                print("switchboard_v1: dedup_key_conflict for %s (sender=%s)" % (scrub(dedup_full_key, 80), scrub(sender, 40)), file=sys.stderr)
                return 409, {"error": "dedup_key_conflict", "message": "dedup_key reused with different recipient or text"}
            # Same-process in-memory check while still unacked in pane_outbox (never persisted until /v1/pane-ack).
            for om in state["pane_outbox"]:
                if isinstance(om, dict) and om.get("_dedup_key") == dedup_full_key:
                    if om.get("to") == to and om.get("_dedup_sha") == text_sha:
                        return 200, {"queued": "pane", "dedup": True}
                    print("switchboard_v1: dedup_key_conflict for %s (sender=%s)" % (scrub(dedup_full_key, 80), scrub(sender, 40)), file=sys.stderr)
                    return 409, {"error": "dedup_key_conflict", "message": "dedup_key reused with different recipient or text"}
        state.pop("_v1_action_failed", None)
        state.pop("_v1_send_outcome", None)
        _emit_action()
        failed_act = state.pop("_v1_action_failed", False)
        send_outcome = state.pop("_v1_send_outcome", None)
        if dedup_full_key is not None and failed_act:
            return 502, {"error": "send_failed"}
        outcome_extra = {}
        if isinstance(send_outcome, dict):
            outcome_extra["sent"] = bool(send_outcome.get("sent"))
            outcome_extra["held"] = bool(send_outcome.get("held"))
            if "action" in send_outcome:
                outcome_extra["action"] = str(send_outcome.get("action") or "")
            if "reason" in send_outcome:
                outcome_extra["reason"] = scrub(str(send_outcome.get("reason") or ""), 240)
        message = {"from": sender, "session": auth["session"], "to": to, "text": text, "issue": body.get("issue"), "repo": body.get("repo")}
        if dedup_full_key is not None:
            message["_dedup_key"] = dedup_full_key
            message["_dedup_sha"] = text_sha
        if isinstance(body.get("oversize_files"), dict):
            message["oversize_files"] = {k: str(v) for k, v in body["oversize_files"].items() if isinstance(k, str) and re.fullmatch(r"send-[A-Za-z0-9_.-]+\.txt", k)}
        if is_canary(dict(message, canary=body.get("canary"))):
            state["pane_outbox"].append(dict(message, id=len(state["pane_outbox"]) + 1 + len(state.get("acked", []))))
            return 200, {"queued": "pane"}
        target = (state.get("floor_sessions") or {}).get(to)
        if target:
            seq = int(target.get("seq", 1)) + 1
            _call(transport().message, floor_who(), target["work_id"], send_key(target.get("session", to), seq, text), seq, text)
            target["seq"] = seq
            if dedup_full_key is not None:
                _v1_record_send_dedup(state, dedup_full_key, to, text_sha)
            return 200, {"queued": "floor", **outcome_extra}
        state["pane_outbox"].append(dict(message, id=len(state["pane_outbox"]) + 1 + len(state.get("acked", []))))
        return 200, {"queued": "pane", **outcome_extra}
    if route == ("POST", "/v1/report"):
        if callable(state.get("on_v1_report")): return state["on_v1_report"](auth, body, headers or {}, state)
        status = body.get("state") or body.get("status")
        if status not in REPORT_STATES: return 400, {"error": "status must be one of " + ", ".join(REPORT_STATES)}
        _emit_action()
        state["reports"].append({"from": sender, "session": auth["session"], "status": status, "text": text, "repo": body.get("repo")}); return 200, {"recorded": True}
    if route == ("POST", "/v1/remind"):
        when = body.get("when")
        every = body.get("every")
        if not isinstance(when, (str, int, float)) and isinstance(every, str) and every.strip():
            when = every.strip()
        action = body.get("action")
        manage = action in ("list", "cancel", "cancel_key")
        if not manage and (not isinstance(when, (str, int, float)) or not text): return 400, {"error": "when and text are required"}
        to = body.get("to") or body.get("name") or sender
        if not isinstance(to, str) or not CALLER_RE.fullmatch(to): return 400, {"error": "bad recipient"}
        if action == "list":
            has_disk, disk_items = _read_disk_reminders(state)
            source = disk_items if has_disk else state["reminders"]
            return 200, {"recorded": False, "reminders": [r for r in source if sender in (r.get("to"), r.get("from"))]}
        if manage:
            target, field = (body.get("cancel"), "id") if action == "cancel" else (body.get("cancel_key"), "key")
            is_op = caller_kind_of(auth) in OPERATOR_CALLER_KINDS
            def _owns_reminder(r):
                return is_op or sender in (r.get("from"), r.get("to"))
            if target is not None and not is_op:
                _has_disk, disk_items = _read_disk_reminders(state)
                all_matching = [r for r in (list(state["reminders"]) + list(disk_items)) if isinstance(r, dict) and r.get(field) == target]
                if all_matching and any(not _owns_reminder(r) for r in all_matching):
                    return 403, {"error": "only the reminder owner or the Chief of Staff may cancel it"}
            _emit_action()
            keep = [r for r in state["reminders"] if not (target is not None and r.get(field) == target and _owns_reminder(r))]
            removed = len(state["reminders"]) - len(keep)
            state["reminders"][:] = keep
            return 200, {"recorded": True, "cancelled": removed}
        _emit_action()
        keys = ("issue", "repo", "key", "ttl", "every", "until_closed", "until_merged", "keep_if_closed", "action", "cancel", "cancel_key")
        entry = {"to": to, "from": sender, "when": when, "text": text}
        entry.update({k: body.get(k) for k in keys})
        state["reminders"].append(entry)
        return 200, {"recorded": True, **(state.pop("last_remind", None) or {})}
    if route == ("POST", "/v1/artifact"):
        name = body.get("name")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", name) or artifact_put is None:
            return 400, {"error": "a plain name is required"}
        try: data = base64.b64decode(body.get("data_b64") or "", validate=True)
        except ValueError: return 400, {"error": "data_b64 is not base64"}
        digest = hashlib.sha256(data).hexdigest()
        url = artifact_put(auth["session"], "%s-%s" % (digest, name), data)
        if not isinstance(url, str) or not url.startswith("https://"): return 502, {"error": "artifact store refused"}
        return 200, {"url": url, "sha256": digest, "sp": "r"}
    if route == ("POST", "/v1/retire"):
        name, reason = body.get("worker") or body.get("name"), scrub(body.get("reason", ""), 200) if isinstance(body.get("reason", ""), str) else ""
        if not isinstance(name, str) or not CALLER_RE.fullmatch(name): return 400, {"error": "worker is required"}
        if not may_retire_v1(auth, name, state):
            return 403, {"error": "only the Chief of Staff, relay, the agent itself, or the worker's own boss may retire it"}
        target = (state.get("floor_sessions") or {}).get(name)
        _emit_action()
        state.setdefault("retires", []).append({"worker": name, "reason": reason, "undo": bool(body.get("undo")), "from": auth["agent"]})
        if target:
            seq = int(target.get("seq", 1)) + 1
            _call(transport().cancel, floor_who(), target["work_id"], cancel_key(target.get("session", name), seq), seq)
            target["seq"] = seq
        return 200, {"retired": True, "worker": name}
    if route == ("POST", "/v1/orders"):
        action = body.get("action")
        if action not in ("list", "add", "remove", "copy", "cos", None): return 400, {"error": "action must be list, add, remove or copy"}
        if action in ("add", "remove", "copy") and caller_kind_of(auth) not in OPERATOR_CALLER_KINDS:
            return 403, {"error": "only the Chief of Staff or the relay may write standing orders"}
        orders = state.setdefault("orders", [])
        if action != "list":
            if action in ("add", "remove", "copy"):
                _emit_action()
            orders.append({"action": action or "cos", "charter": body.get("charter"), "source": body.get("source"), "text": text, "number": body.get("number"), "from": auth["agent"]})
        return 200, {"recorded": True, "orders": orders}
    if route == ("POST", "/v1/pane-state"):
        agents = body.get("agents")
        if not isinstance(agents, dict): return 400, {"error": "agents is required"}
        _emit_action()
        wanted = ("status", "errored", "turn_error", "turn_error_id", "idle_at", "permission_waiting", "form_waiting", "pane", "session_id", "fleet")
        state["pane_state"] = {k: {f: v[f] for f in wanted if f in v} for k, v in agents.items() if isinstance(v, dict)}
        state["pane_state_at"] = body.get("at")
        commands = list(state.setdefault("pane_commands", []))
        state["pane_commands"].clear()
        return 200, {"updated": len(state["pane_state"]), "commands": commands}
    if route == ("POST", "/v1/pane-command"):
        agent, action = body.get("agent"), body.get("action")
        if not isinstance(agent, str) or not CALLER_RE.fullmatch(agent) or action not in ("resume", "interrupt", "retire"):
            return 400, {"error": "agent and a known action are required"}
        _emit_action()
        command = {"action": action, "agent": agent, "reason": scrub(body.get("reason", ""), 200) if isinstance(body.get("reason", ""), str) else "", "from": auth["agent"]}
        state.setdefault("pane_commands", []).append(command)
        state["pane_outbox"].append({"from": auth["agent"], "session": auth["session"], "to": "pane-relay", "command": command, "text": "%s %s" % (action, agent),
                                     "id": len(state["pane_outbox"]) + 1 + len(state.get("acked", []))})
        return 200, {"queued": True}
    if route == ("POST", "/v1/pane-ack"):
        ids = body.get("ids")
        if not isinstance(ids, list): return 400, {"error": "ids is required"}
        mine = lambda m: m.get("id") in ids and (m.get("to") == auth["agent"] or auth["agent"] == "pane-relay")   # an agent acks only its own messages
        acked_now = [m for m in state["pane_outbox"] if mine(m)]
        state.setdefault("acked", []).extend(acked_now); state["pane_outbox"][:] = [m for m in state["pane_outbox"] if not mine(m)]
        for am in acked_now:
            if isinstance(am, dict) and am.get("_dedup_key"):
                _v1_record_send_dedup(state, am["_dedup_key"], str(am.get("to") or ""), str(am.get("_dedup_sha") or ""))
        if acked_now and callable(state.get("on_pane_ack")): state["on_pane_ack"](acked_now)
        return 200, {"acked": len(state["acked"])}
    return 404, {"error": "no such route"}

OVERSIZE_RE = re.compile(r"(\[oversize send \(\d+ chars\) stored at )([^\]]+?/(oversize-sends/(send-[A-Za-z0-9_.-]+\.txt)))(\])")
SYNC_STATE_FILES = ("registry.json", "retired.json", "boss-overrides.json", "escalated-requests.json", "pr-notices.json", "order-notices.json")
_PASSTHROUGH_AUTH = []
STATE_WRITING_COMMANDS = ("talk", "send", "report", "remind", "retire", "orders", "decisions", "move", "reassign", "resume", "notice", "intent")
CLUSTER_ONLY_RELAY_COMMANDS = ("send", "report", "remind", "talk")
PASSTHROUGH_COMMANDS = ("orders", "decisions", "intent", "retire")

def _write_private(path, content):
    tmp = "%s.tmp%d" % (path, os.getpid())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(content)
    os.replace(tmp, path)

def _under_test_runner():
    return ((os.environ.get("FLEET_SWITCHBOARD_UNDER_TEST") or "").strip().lower() in ("1", "true", "yes")
            or "unittest" in sys.modules or "pytest" in sys.modules)

def _is_temp_path(path):
    real = os.path.realpath(str(path))
    roots = {os.path.realpath(tempfile.gettempdir()), os.path.realpath("/tmp")}
    return any(real == root or real.startswith(root + os.sep) for root in roots)

def switchboard_relay_config(env=None):
    """url, auth_file and authority from the environment, else from the state file switchboard-relay.json (never raises)."""
    if env is None and _PASSTHROUGH_AUTH:
        prev = _PASSTHROUGH_AUTH.pop()
        if prev is not None: os.environ["CW_SWITCHBOARD_AUTHORITY"] = prev
    env_arg = env
    env = os.environ if env is None else env
    got = {"url": (env.get("CW_SWITCHBOARD_URL") or "").strip(), "auth_file": (env.get("CW_SWITCHBOARD_AUTH_FILE") or "").strip(),
           "authority": (env.get("CW_SWITCHBOARD_AUTHORITY") or "").strip()}
    if all(got.values()): return got
    try: path = os.path.join(str(D["H"]["state_dir_path"]()), "switchboard-relay.json")
    except Exception: return got   # no state directory bound: no file to read
    if env_arg is None and _under_test_runner() and not _is_temp_path(path):
        return got   # never read the live user's switchboard-relay.json under a test runner
    try:
        with open(path, encoding="utf-8") as handle:
            data = D["parse_bounded"](handle.read(65536))
    except FileNotFoundError:
        return got
    except Exception as err:   # a present but unreadable or corrupt file must not silently turn into local writes
        raise FloorError("switchboard-relay.json cannot be read (%s); fix or remove it" % type(err).__name__) from None
    if not isinstance(data, dict): return got
    for key, names in (("url", ("url", "switchboard_url")), ("auth_file", ("auth_file", "switchboard_auth_file")), ("authority", ("authority", "switchboard_authority"))):
        for name in names:
            if not got[key] and isinstance(data.get(name), str): got[key] = data[name].strip()
    return got

def switchboard_authority(env=None):
    if env is None and _PASSTHROUGH_AUTH:
        prev = _PASSTHROUGH_AUTH.pop()
        if prev is not None: os.environ["CW_SWITCHBOARD_AUTHORITY"] = prev
        return "local"
    return switchboard_relay_config(env)["authority"]

def call_switchboard_v1(path, payload, env=None, sleep_fn=time.sleep):
    """POST `payload` to the in-cluster switchboard (CW_SWITCHBOARD_URL, header from the 0600 file CW_SWITCHBOARD_AUTH_FILE); None when no URL is set."""
    config = switchboard_relay_config(env)
    base = config["url"]
    if not base: return None
    caller_agent = None
    if isinstance(payload, dict): payload = dict(payload); caller_agent = payload.pop("_caller_agent", None)
    header = _auth_header(config)
    if isinstance(caller_agent, str) and CALLER_RE.fullmatch(caller_agent): header = re.sub(r"(^|;)agent=[^;]+", lambda m: m.group(1) + "agent=" + caller_agent, header)
    data = json.dumps(payload, sort_keys=True).encode()
    headers = [("Accept", "application/json"), ("Content-Type", "application/json"), ("X-Switchboard-Auth", header)]
    for delay in (1.5, 3.0, None):
        try:
            return _parse(_request("POST", base.rstrip("/") + path, data, headers)[1])
        except FloorError as err:
            if delay is None or (err.status or 0) in range(1, 500): raise
            if err.status is None and "127.0.0.1" in base and env is None and delay == 1.5:
                try: _start_port_forward(D["_lib"]()); sleep_fn(1.5)
                except Exception as pf_err: _warn("port-forward restart", pf_err)
            _warn("switchboard relay (retrying in %ss)" % delay, err); sleep_fn(delay)
def _cluster_known_agents(env=None):
    """Query the in-cluster switchboard (`GET /v1/shadow-status`) for the set of real known agents
    (`v1_state.pane_state_agents` union any `floor_sessions` keys).
    Returns `set[str]` on success, or `None` if the relay URL is unset or unreachable (fail closed)."""
    config = switchboard_relay_config(env)
    base = config.get("url")
    if not base:
        return None
    try:
        header = _auth_header(config)
        _, raw = _request(
            "GET",
            base.rstrip("/") + "/v1/shadow-status",
            None,
            [("Accept", "application/json"), ("X-Switchboard-Auth", header)],
        )
        doc = _parse(raw)
    except Exception:
        return None
    if not isinstance(doc, dict):
        return None
    v1 = doc.get("v1_state") if isinstance(doc.get("v1_state"), dict) else {}
    known = set()
    pane_agents = v1.get("pane_state_agents")
    if isinstance(pane_agents, list):
        for name in pane_agents:
            if isinstance(name, str) and name.strip():
                known.add(name.strip())
    floor_sessions = v1.get("floor_sessions")
    if isinstance(floor_sessions, dict):
        for name in floor_sessions:
            if isinstance(name, str) and name.strip():
                known.add(name.strip())
    return known


def _cluster_resolve_recipient(recipient, known_agents, supervisor_id="", cos_agent="chief-of-staff"):
    """Resolve a real cluster recipient against `known_agents`.
    - Rejects `recipient == supervisor_id` (a supervisor_id is never an agent name).
    - If `recipient` is known, returns `recipient`.
    - Otherwise falls back to the Chief of Staff under the name the cluster knows (`cos` or `chief-of-staff`).
    - If neither is known, returns `''` (caller must NOT mark delivered or ACK)."""
    if not isinstance(known_agents, (set, frozenset)):
        return ""
    cand = str(recipient or "").strip()
    sup = str(supervisor_id or "").strip()
    if cand and cand != sup and cand in known_agents:
        return cand
    for cos_name in ("cos", "chief-of-staff", str(cos_agent or "").strip()):
        if cos_name and cos_name != sup and cos_name in known_agents:
            return cos_name
    return ""


PANE_RELAY_PORT = 18080   # the local end of the port-forward to the in-cluster switchboard

def _warn(what, err):
    print("pane-relay: %s failed: %s" % (what, scrub(str(err))), file=sys.stderr)

def _auth_header(config):
    auth_file = config["auth_file"]
    if not auth_file: raise FloorError("CW_SWITCHBOARD_AUTH_FILE is not set")
    try:
        info = os.stat(auth_file)
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_uid != os.getuid():
            raise FloorError("CW_SWITCHBOARD_AUTH_FILE is not a regular 0600 file of the user's own")
        with open(auth_file, encoding="utf-8") as handle:
            return handle.read().strip()
    except OSError:
        raise FloorError("CW_SWITCHBOARD_AUTH_FILE cannot be read") from None

def _stale_disk_alert(engine, keys, text):
    """True when a disk.low alert is stale: the local state volume has at least min_free_gb free."""
    if not (any(str(k).startswith("disk.low:") for k in keys) or (not keys and "disk low:" in str(text or ""))): return False
    try: st = os.statvfs(str(getattr(engine, "state_dir", None) or D["H"]["state_dir_path"]()))
    except Exception: return False
    return st.f_bavail * st.f_frsize / 1e9 >= ((getattr(engine, "config", None) or {}).get("disk_guard") or {}).get("min_free_gb", 50)

def drain_pane_outbox(engine, sb_mod=None, discovery=None, env=None):
    """Fetch the cluster's pane outbox, deliver what the Mac owns (cluster authority only), and ack."""
    config = switchboard_relay_config(env)
    if not config["url"]: return {"delivered": 0, "acked": 0}
    header = _auth_header(config)
    ans = _parse(_request("GET", config["url"].rstrip("/") + "/v1/pane-outbox", None, [("Accept", "application/json"), ("X-Switchboard-Auth", header)])[1])
    messages = (ans.get("messages") if isinstance(ans, dict) else None) or []
    if not messages: return {"delivered": 0, "acked": 0}
    authority = config.get("authority") or "shadow"
    ack_ids, delivered, canaries = [], 0, []
    for m in messages:
        mid = m.get("id")
        if mid is None: continue
        if is_canary(m):
            canaries.append(m.get("text"))
            ack_ids.append(mid)
            continue
        if authority != "cluster":
            if m.get("from") != "switchboard":
                ack_ids.append(mid)
            continue
        if m.get("from") == "switchboard":
            recipient = m.get("to")
            session_id = m.get("session")
            text = m.get("text") or ""
            keys = m.get("keys") or []
            message_id = m.get("message_id") or ("msg_cluster_%s" % mid)
            delivery = m.get("delivery") or "queue"
            resume = bool(m.get("resume", True))
            description = m.get("description") or ("cluster switchboard -> %s" % recipient)
            if isinstance(m.get("oversize_files"), dict) and m["oversize_files"]:
                sdir = getattr(engine, "state_dir", None)
                if not isinstance(sdir, (str, os.PathLike)):
                    try: sdir = D["H"]["state_dir_path"]()
                    except Exception: sdir = None
                if sdir:
                    try:
                        ov_dir = os.path.join(str(sdir), "oversize-sends")
                        os.makedirs(ov_dir, exist_ok=True)
                        for fname, content in m["oversize_files"].items():
                            if isinstance(fname, str) and re.fullmatch(r"send-[A-Za-z0-9_.-]+\.txt", fname) and isinstance(content, str):
                                _write_private(os.path.join(ov_dir, fname), content)
                        text = OVERSIZE_RE.sub(lambda match: match.group(1) + os.path.join(str(sdir), match.group(3)) + match.group(5), text)
                    except OSError as err:
                        _warn("oversize files of outbox message %s" % mid, err)
            if discovery is not None and recipient in getattr(discovery, "agents", {}):
                session_id = discovery.agents[recipient].session_id
            if _stale_disk_alert(engine, keys, text):
                getattr(engine, "audit", None) is not None and engine.audit.append("daemon", "disk.recovered_at_delivery", recipient, {"keys": list(keys)})
                ack_ids.append(mid)
                continue
            try:
                engine.v2.synthetic(session_id, text, {"fleet": {"keys": keys, "from": "switchboard"}}, resume, delivery, message_id, description)
            except Exception as err:
                if "409" not in str(err):
                    _warn("delivery of outbox message %s" % mid, err)
                    continue
            else:
                try:
                    if getattr(engine, "audit", None) is not None:
                        engine.audit.append("daemon", "v2.synthetic", recipient, {"keys": list(keys), "delivery": delivery, "resume": bool(resume)})
                except Exception as err:
                    _warn("audit of outbox message %s" % mid, err)
            ack_ids.append(mid)
            delivered += 1
        elif isinstance(m.get("command"), dict):
            command = m["command"]
            if command.get("action") == "resume" and sb_mod is not None and discovery is not None:
                sb_mod.resume_ended_turn(engine, "switchboard", command["agent"], command.get("reason") or "cluster resume", discovery, window=0)
            ack_ids.append(mid)
        else:
            ack_ids.append(mid)
    if ack_ids:
        call_switchboard_v1("/v1/pane-ack", {"ids": ack_ids}, env=env)
    return {"delivered": delivered, "acked": len(ack_ids), **({"canaries": canaries} if canaries else {})}

def pane_relay_pass(engine, sb_mod, env=None):
    """One Mac pane-relay pass: discover, collect worker facts, push pane state, drain the outbox."""
    discovery = engine.discover(engine.now())
    facts = getattr(sb_mod, "WorkerFacts", None)
    for source in getattr(engine, "sources", ()):
        if facts is not None and isinstance(source, facts):
            try: source()   # WorkerFacts is callable and reads engine.discovery, the one discover() just took
            except Exception as err: _warn("worker fact collection", err)
    try: sb_mod.cloud_push_pane_state(engine, discovery)
    except Exception as err: _warn("pane state push", err)
    return drain_pane_outbox(engine, sb_mod=sb_mod, discovery=discovery, env=env)

def is_canary(m):
    return m.get("to") == "pane-relay" and (m.get("canary") is True or str(m.get("text") or "").startswith("canary:"))

def cluster_switchboard_mode(state_dir, env=None):
    env_mode = ((os.environ if env is None else env).get("SWITCHBOARD_MODE") or "").strip()
    file_mode, path = None, os.path.join(str(state_dir), "switchboard-mode.json")
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as handle:
                file_mode = D["parse_bounded"](handle.read()).get("mode")
            file_mode = file_mode if file_mode in ("active", "shadow") else None
        except (OSError, ValueError, AttributeError) as err:
            _warn("reading switchboard-mode.json (falling back to the environment)", err)
    if file_mode and env_mode in ("active", "shadow") and env_mode != file_mode:
        raise FloorError("refused: switchboard mode mismatch (SWITCHBOARD_MODE=%s != switchboard-mode.json=%s)" % (env_mode, file_mode), 500)
    return file_mode or (env_mode if env_mode in ("active", "shadow") else "shadow")

def write_cluster_switchboard_mode(state_dir, mode):
    if mode not in ("shadow", "active"):
        raise FloorError("mode must be shadow or active")
    path = os.path.join(str(state_dir), "switchboard-mode.json")
    os.makedirs(str(state_dir), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(state_dir), prefix=".switchboard-mode.")
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(json.dumps({"mode": mode}))
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    return {"mode": mode}

def notify_macos_alarm(title, text, runner=subprocess.run):
    if sys.platform != "darwin" and runner is subprocess.run:
        return None
    script = 'display notification %s with title %s sound name "Sosumi"' % (json.dumps(str(text)[:240]), json.dumps(str(title)[:80]))
    try: return runner(["/usr/bin/osascript", "-e", script], capture_output=True, text=True, timeout=10)
    except Exception as err: _warn("macOS notification", err)

def mac_daemon_paused(state_dir, runner=subprocess.run):
    pid = None
    for name in ("daemon.json", "run.lock"):
        try:
            with open(os.path.join(str(state_dir), name), encoding="utf-8") as handle:
                pid = D["parse_bounded"](handle.read()).get("pid")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(pid, int) and pid > 0:
            break
        pid = None
    if pid is None:
        return True
    done = runner(["ps", "-o", "state=", "-p", str(pid)], capture_output=True, text=True, timeout=5)
    return done.returncode != 0 or (done.stdout or "").strip().startswith("T")

def check_single_authority(cluster_mode, mac_authority, mac_paused):
    """None when exactly one side holds authority; else a description of the mismatch."""
    if cluster_mode == "active" and mac_authority == "cluster" and mac_paused is True:
        return None
    if cluster_mode == "shadow" and mac_authority != "cluster" and mac_paused is False:
        return None
    if cluster_mode == "shadow" and mac_paused:
        return "no active switchboard authority: cluster is shadow and Mac daemon is paused"
    if cluster_mode == "active" and not mac_paused:
        return "split-brain authority: cluster is active and Mac daemon is running"
    return "authority mismatch: cluster=%s, mac_authority=%s, mac_paused=%s" % (cluster_mode, mac_authority, mac_paused)

class PaneRelayMonitor:
    """Relay alarm state: reachability, single authority, end-to-end canary."""
    def __init__(self, notify=notify_macos_alarm, down_after=120, canary_every=600, canary_wait=60):
        self.notify, self.down_after, self.canary_every, self.canary_wait = notify, down_after, canary_every, canary_wait
        self.unreachable_since = self.azure_warned_exp = self.azure_expired_exp = None
        self.reachability_alerted = self.authority_alerted = self.canary_alerted = False
        self.canary_token = self.canary_sent_at = self.last_canary = None; self.failed_canaries = 0
    def tick(self, now, reachable, cluster_mode=None, mac_authority=None, mac_paused=None, canaries=(), azure_expiry=None, work_waiting=False):
        """Returns {"restart": bool, "send_canary": token or None}."""
        out = {"restart": False, "send_canary": None, "rollback": False}
        if azure_expiry is not None:
            if 0 < azure_expiry - now <= 7200 and self.azure_warned_exp != azure_expiry:
                self.notify("fleet-kit Azure login expiring", "AZURE_CONFIG_DIR=~/.azure-fleetkit expires in %dm; run az login" % max(1, int((azure_expiry - now) // 60)))
                self.azure_warned_exp, out["azure_notice"] = azure_expiry, "expiring"
            elif now >= azure_expiry and work_waiting and self.azure_expired_exp != azure_expiry:
                self.notify("fleet-kit Azure login expired", "AZURE_CONFIG_DIR=~/.azure-fleetkit expired with work waiting; run az login")
                self.azure_expired_exp, out["azure_notice"] = azure_expiry, "expired"
        if not reachable:
            self.unreachable_since = self.unreachable_since if self.unreachable_since is not None else now
            if now - self.unreachable_since >= self.down_after and not self.reachability_alerted:
                self.notify("fleet-switchboard relay down", "Cannot reach in-cluster switchboard for 2 minutes")
                self.reachability_alerted = out["restart"] = True
            return out
        self.unreachable_since = None
        if self.reachability_alerted:
            self.notify("fleet-switchboard relay recovered", "In-cluster switchboard tunnel recovered")
            self.reachability_alerted = False
        if cluster_mode is not None:
            problem = check_single_authority(cluster_mode, mac_authority, mac_paused)
            if problem is None:
                self.authority_alerted = False
            elif not self.authority_alerted:
                self.notify("fleet-switchboard authority mismatch", problem)
                self.authority_alerted = True
        if self.canary_token and self.canary_token in [str(c) for c in canaries]:
            self.canary_token, self.canary_alerted, self.failed_canaries = None, False, 0
        if self.canary_token and now - self.canary_sent_at >= self.canary_wait:
            self.failed_canaries += 1
            if self.failed_canaries >= 2 and mac_authority == "cluster":
                out["rollback"], self.failed_canaries = True, 0
                self.notify("fleet-switchboard rolled back", "2 consecutive canaries failed; reverted switchboard authority to Mac")
            elif not self.canary_alerted:
                self.notify("fleet-switchboard canary failed", "End-to-end canary wake was not delivered and acked")
            self.canary_alerted, self.canary_token = True, None
        if mac_authority in ("cluster", "shadow") and self.canary_token is None and (self.last_canary is None or now - self.last_canary >= self.canary_every):
            self.canary_token, self.canary_sent_at, self.last_canary = "canary:%d" % now, now, now
            out["send_canary"] = self.canary_token
        return out

def fetch_cluster_mode(env=None):
    config = switchboard_relay_config(env)
    base, hdr = config["url"].rstrip("/"), [("Accept", "application/json"), ("X-Switchboard-Auth", _auth_header(config))]
    try:
        ans = _parse(_request("GET", base + "/v1/mode", None, hdr)[1])
    except FloorError as err:
        if err.status != 404:
            raise
        ans = _parse(_request("GET", base + "/healthz")[1])  # older pod
    return ans.get("mode") if isinstance(ans, dict) else None

def rollback_switchboard_authority(state_dir, env=None, kill_fn=os.kill):
    """Rehearsed rollback from cluster authority to the Mac daemon."""
    try: call_switchboard_v1("/v1/mode", {"mode": "shadow"}, env=env)
    except Exception as err: _warn("cluster mode switch to shadow (the cluster may still hold authority)", err)
    relay_path = os.path.join(str(state_dir), "switchboard-relay.json")
    if os.path.exists(relay_path):
        with open(relay_path, encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            data["authority"] = "shadow"
            fd, tmp = tempfile.mkstemp(dir=str(state_dir), prefix=".relay-")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as out:
                    json.dump(data, out, sort_keys=True)
                os.chmod(tmp, 0o600)
                os.replace(tmp, relay_path)
            except BaseException:
                if os.path.exists(tmp):
                    os.unlink(tmp)
                raise
    pid = None
    for name in ("daemon.json", "run.lock"):
        try:
            with open(os.path.join(str(state_dir), name), encoding="utf-8") as handle:
                got = json.load(handle)
            pid = got.get("pid") if isinstance(got, dict) else None
        except (OSError, ValueError):
            continue
        if pid is not None:
            break
    if isinstance(pid, int) and pid > 1:
        try: kill_fn(pid, signal.SIGCONT)
        except (ProcessLookupError, OSError): pass
    return {"authority": "shadow", "resumed_pid": pid}

def fleetkit_azure_dir(home_dir):
    """The fleet-kit Azure config directory under a home, or None when it does not exist."""
    path = os.path.join(str(home_dir), ".azure-fleetkit")
    return path if os.path.isdir(path) else None

def render_pane_relay_plist(python_bin, kit_root, home_dir, state_dir, path_env):
    """The LaunchAgent plist that keeps the pane-relay loop running."""
    e = lambda v: html.escape(str(v), quote=False)
    args = [python_bin, "-B", os.path.join(str(kit_root), "bin", "cloud_floor.py"), "pane-relay", "--kit-root", str(kit_root), "--state-dir", str(state_dir)]
    env = (("HOME", home_dir), ("PATH", path_env), ("CW_SWITCHBOARD_URL", "http://127.0.0.1:%d" % PANE_RELAY_PORT))
    azure_dir = fleetkit_azure_dir(home_dir)
    if azure_dir:
        env += (("AZURE_CONFIG_DIR", azure_dir),)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        '<plist version="1.0">\n<dict>\n'
        "  <key>Label</key>\n  <string>com.fleet-kit.pane-relay</string>\n"
        "  <key>ProgramArguments</key>\n  <array>\n" + "".join("    <string>%s</string>\n" % e(a) for a in args) + "  </array>\n"
        "  <key>EnvironmentVariables</key>\n  <dict>\n" + "".join("    <key>%s</key>\n    <string>%s</string>\n" % (k, e(v)) for k, v in env) + "  </dict>\n"
        "  <key>RunAtLoad</key>\n  <true/>\n"
        "  <key>KeepAlive</key>\n  <true/>\n"
        "  <key>ThrottleInterval</key>\n  <integer>10</integer>\n"
        "  <key>StandardOutPath</key>\n  <string>" + e(os.path.join(str(state_dir), "pane-relay-stdout.log")) + "</string>\n"
        "  <key>StandardErrorPath</key>\n  <string>" + e(os.path.join(str(state_dir), "pane-relay-stderr.log")) + "</string>\n"
        "</dict>\n</plist>\n"
    )
def azure_login_expiry(home_dir=None):
    """Epoch when the 12h Conditional Access session of ~/.azure-fleetkit ends, or None."""
    try:
        with open(os.path.join(home_dir or os.path.expanduser("~"), ".azure-fleetkit", "msal_token_cache.json"), encoding="utf-8") as h: tokens = (D["parse_bounded"](h.read()).get("RefreshToken") or {}).values()
        return max(float(e["last_modification_time"]) for e in tokens) + 12 * 3600
    except Exception: return None

def _azure_work_waiting(state_dir, decisions_file=None):
    if decisions_file is None:
        try:
            with open(os.path.join(str(state_dir), "decisions.json"), encoding="utf-8") as h: decisions_file = D["parse_bounded"](h.read())
        except Exception: decisions_file = {}
    cloud = os.path.join(str(state_dir), "cloud")
    return any(".azure-fleetkit" in json.dumps(d) or "az login" in json.dumps(d) for d in decisions_file.get("decisions") or [] if d.get("id") != "azure:fleetkit-login") or (os.path.isdir(cloud) and any(n.endswith(".json") for n in os.listdir(cloud)))

def _write_decisions(state_dir, df):
    try:
        exp, now = azure_login_expiry(), time.time()
        if exp is not None and (0 < exp - now <= 7200 or (now >= exp and _azure_work_waiting(state_dir, df))):
            what = "expires in %dm" % max(1, int((exp - now) // 60)) if exp > now else "expired"
            title = "AZURE_CONFIG_DIR=~/.azure-fleetkit az login (%s)" % what
            df["decisions"] = [d for d in df.get("decisions") or [] if d.get("id") != "azure:fleetkit-login"] + [{"id": "azure:fleetkit-login", "kind": "notice", "tier": "human", "title": title, "headline": title}]
    except Exception as err: _warn("azure login notice", err)
    try: _write_private(os.path.join(str(state_dir), "decisions.json"), json.dumps(df, indent=2))
    except OSError as err: _warn("decisions.json sync", err)

def _write_floor_live(state_dir, body):
    try: _write_private(os.path.join(str(state_dir), "floor-live.json"), json.dumps(body, indent=2))
    except OSError as err: _warn("floor-live.json sync", err)

def _mirror_floor_live(state_dir, ans):
    if isinstance(ans, dict) and isinstance(ans.get("floor_live"), dict):
        _write_floor_live(state_dir, ans["floor_live"])

def sync_cloud_records_to_cluster(state_dir, env=None):
    """Push the Mac's cloud records (and, while not cluster authority, reminders) to the cluster."""
    def read(path):
        try:
            with open(path, encoding="utf-8") as handle:
                return json.load(handle)
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as err:
            raise FloorError("%s cannot be read (%s); the sync is skipped so the cluster keeps its copy" % (os.path.basename(path), type(err).__name__)) from None
    if switchboard_authority(env) == "cluster":
        ans = call_switchboard_v1("/v1/cloud-sync", {"mirror_only": True}, env=env)
        if isinstance(ans, dict) and isinstance(ans.get("decisions_file"), dict):
            _write_decisions(state_dir, ans["decisions_file"])
        _mirror_floor_live(state_dir, ans)
        return {"synced": 0}
    records, reminders = {}, None
    cloud = os.path.join(str(state_dir), "cloud")
    if os.path.isdir(cloud):
        for name in sorted(os.listdir(cloud)):
            if name.endswith(".json"):
                got = read(os.path.join(cloud, name))
                if got is not None:
                    records[name[:-5]] = got
    if switchboard_authority(env) != "cluster":
        reminders = read(os.path.join(str(state_dir), "reminders.json"))
    payload = {"records": records, "reminders": reminders}
    state_files = {}
    for fname in SYNC_STATE_FILES:
        got = read(os.path.join(str(state_dir), fname))
        if got is not None:
            state_files[fname] = json.dumps(got)
    if state_files:
        payload["state_files"] = state_files
    ans = call_switchboard_v1("/v1/cloud-sync", payload, env=env)
    if isinstance(ans, dict) and isinstance(ans.get("decisions_file"), dict) and switchboard_authority(env) == "cluster":
        _write_decisions(state_dir, ans["decisions_file"])
        _mirror_floor_live(state_dir, ans)   # only the cluster's copy is mirrored; here this machine's own floor_watch_sync owns the file
    return {"synced": len(records)}

def _healthy(url="http://127.0.0.1:%d/healthz" % PANE_RELAY_PORT):
    try: return urllib.request.urlopen(url, timeout=3).status == 200
    except Exception: return False

def _kube_base(lib):
    base = ["kubectl"]
    for flag, name in (("--server", "CW_CLOUD_SERVER"), ("--certificate-authority", "CW_CLOUD_CA_FILE")):
        if os.environ.get(name):
            base += [flag, os.environ[name]]
    D["use_settings"]()
    return base + ["--token", lib.cluster_token(os.environ, duration="30m")]

def remediate_wedged_kata_nodes(base_cmd, runner=subprocess.run, notify_fn=None):
    """Backstop: taint a Kata node reporting ContainerRuntimeProblem=True and gracefully evict its pods."""
    kw, k = dict(capture_output=True, text=True, timeout=30), list(base_cmd)
    nodes = json.loads(runner(k + ["get", "nodes", "-l", "spire-floor-pool=heavy-kata", "-o", "json"], check=True, **kw).stdout)
    done = []
    for item in nodes.get("items", []):
        name = item["metadata"]["name"]
        wedged = any(c.get("type") == "ContainerRuntimeProblem" and c.get("status") == "True" for c in (item.get("status") or {}).get("conditions") or [])
        if not wedged or any(t.get("key") == "spire-floor/runtime-wedged" for t in (item.get("spec") or {}).get("taints") or []):
            continue
        if runner(k + ["taint", "nodes", name, "spire-floor/runtime-wedged=true:NoSchedule", "--overwrite"], check=False, **kw).returncode != 0:
            _warn("kata node %s taint failed; its pods were not evicted" % name, "nonzero exit"); continue
        got = runner(k + ["-n", "cw-floor-kata", "get", "pods", "--field-selector=spec.nodeName=" + name, "-o", "json"], check=False, **kw)
        for pod in json.loads(got.stdout or "{}").get("items", []):
            runner(k + ["-n", "cw-floor-kata", "delete", "pod", pod["metadata"]["name"], "--wait=false"], check=False, **kw)
        notify_fn and notify_fn(name, "ContainerRuntimeProblem=True")
        done.append(name)
    return done

def _out(cmd, what, runner):
    try: return runner(cmd, capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError) as err: raise FloorError("cannot %s (%s is needed to clear a stale port-forward): %s" % (what, cmd[0], err)) from None
def _listener_pids(port=PANE_RELAY_PORT, runner=subprocess.run):
    return [int(x) for x in _out(["lsof", "-nP", "-t", "-iTCP:%d" % port, "-sTCP:LISTEN"], "look up port %d" % port, runner).split() if x.isdigit()]
def _is_port_forward(pid, port=PANE_RELAY_PORT, runner=subprocess.run):
    return bool(argv := _out(["ps", "-o", "command=", "-p", str(pid)], "read pid %d" % pid, runner).split()) and os.path.basename(argv[0]) == "kubectl" and "port-forward" in argv and any(a.startswith("%d:" % port) for a in argv)
def clear_stale_port_forward(port=PANE_RELAY_PORT, healthy_fn=None, pids_fn=None, is_pf_fn=None, kill_fn=os.kill, sleep_fn=time.sleep):  # healthz fails: kill an orphaned kubectl port-forward on the port, refuse any other listener
    pids = [] if (healthy_fn or _healthy)() else (pids_fn or _listener_pids)(port)
    for pid in pids:
        if not (is_pf_fn or (lambda p: _is_port_forward(p, port)))(pid): raise FloorError("port %d is held by pid %d, not a kubectl port-forward; not killing it" % (port, pid))
    for pid in pids:
        try: kill_fn(pid, signal.SIGTERM); _warn("killed stale kubectl port-forward", "pid %d on port %d" % (pid, port)); sleep_fn(1)
        except ProcessLookupError: pass  # it exited on its own between the lookup and the kill
    return pids

def _start_port_forward(lib):
    clear_stale_port_forward()
    base = _kube_base(lib) + ["-n", os.environ.get("CW_CLOUD_NAMESPACE") or "cw"]
    pods = json.loads(subprocess.run(base + ["get", "pods", "-o", "json"], capture_output=True, text=True, timeout=60, check=True).stdout)
    for item in pods.get("items", []):
        if item["metadata"]["name"].startswith("fleet-switchboard") and item.get("status", {}).get("phase") == "Running":
            return subprocess.Popen(base + ["port-forward", "pod/" + item["metadata"]["name"], "%d:8080" % PANE_RELAY_PORT], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    raise FloorError("no running fleet-switchboard pod")

def run_pane_relay_loop(poll_seconds=5.0, max_passes=None, env=None):
    H = D["H"]
    azure_dir = fleetkit_azure_dir(os.path.expanduser("~"))
    if not os.environ.get("AZURE_CONFIG_DIR") and azure_dir:
        os.environ["AZURE_CONFIG_DIR"] = azure_dir
    lib = D["_lib"]()
    D["use_settings"]()
    engine, state_dir, _ = H["build_engine"](subprocess.run, time.time, "pane-relay")
    sb_mod = types.SimpleNamespace(**H)
    child, started, passes = None, 0.0, 0
    monitor, canaries = PaneRelayMonitor(), []
    try:
        while max_passes is None or passes < max_passes:
            passes += 1
            if max_passes is None and (child is None or child.poll() is not None or time.time() - started > 900 or not _healthy()):
                if child is not None and child.poll() is None:
                    child.terminate()
                try:
                    child, started = _start_port_forward(lib), time.time()
                    time.sleep(2)
                except Exception as err:
                    child = None
                    _warn("port-forward start (check kubectl and the cluster settings)", err)
            try: sync_cloud_records_to_cluster(state_dir, env=env)
            except Exception as err: _warn("cloud record sync", err)
            try: canaries = (pane_relay_pass(engine, sb_mod, env=env) or {}).get("canaries") or []
            except Exception as err: _warn("pane relay pass", err)
            if max_passes is None and passes % 12 == 1:
                try: remediate_wedged_kata_nodes(_kube_base(lib), notify_fn=lambda node, why: _warn("kata node %s tainted and evicted" % node, why))
                except Exception as err: _warn("kata node remediation", err)
            if max_passes is None:
                try:
                    reachable = _healthy()
                    mode = fetch_cluster_mode(env) if reachable else None
                    act = monitor.tick(time.time(), reachable, mode, switchboard_authority(env), mac_daemon_paused(state_dir), canaries, azure_login_expiry(), _azure_work_waiting(state_dir))
                    if act["send_canary"]:
                        call_switchboard_v1("/v1/send", {"to": "pane-relay", "text": act["send_canary"], "canary": True}, env=env)
                    if act.get("rollback"):
                        try:
                            rc = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "tools", "sync-in-cluster-switchboard"), "--rollback"], timeout=120, check=False).returncode
                            rc and _warn("rollback sync", rc)
                        finally: rollback_switchboard_authority(state_dir, env=env)
                    if act["restart"]:
                        started = 0.0
                except Exception as err:
                    _warn("relay monitor", err)
            if max_passes is None or passes < max_passes:
                time.sleep(poll_seconds)
    finally:
        if child is not None and child.poll() is None:
            child.terminate()

def relay_cli_if_configured(command, payload, env=None):
    """Forward a Mac CLI action to the in-cluster switchboard; None when CW_SWITCHBOARD_URL is not set."""
    cfg = switchboard_relay_config(env)
    if not cfg["url"]:
        return None
    if cfg["authority"] == "cluster" and command not in PASSTHROUGH_COMMANDS and command not in CLUSTER_ONLY_RELAY_COMMANDS:
        raise FloorError("refused: %s is not in PASSTHROUGH_COMMANDS or CLUSTER_ONLY_RELAY_COMMANDS under cluster authority" % command)
    orig_payload = payload
    if command in STATE_WRITING_COMMANDS and isinstance(payload, dict):
        payload = _resolve_local_caller_and_repo(payload, env=env)
    if command == "send" and isinstance(payload, dict) and isinstance(payload.get("text"), str):
        found = {}
        for match in OVERSIZE_RE.finditer(payload["text"]):
            full = match.group(2)
            try:
                if os.path.isfile(full):
                    with open(full, encoding="utf-8", errors="replace") as handle:
                        found[match.group(4)] = handle.read()
            except OSError:
                pass
        if found:
            payload = dict(payload, oversize_files=found)
    ans = call_switchboard_v1("/v1/" + command, payload, env=env)
    if command == "decisions" and isinstance(ans, dict) and isinstance(ans.get("decisions_file"), dict):
        try: _write_private(os.path.join(str(D["H"]["state_dir_path"]()), "decisions.json"), json.dumps(ans["decisions_file"], indent=2))
        except Exception as err: _warn("decisions.json update", err)
    if env is None and command in PASSTHROUGH_COMMANDS and isinstance(ans, dict):
        _PASSTHROUGH_AUTH[:] = [os.environ.pop("CW_SWITCHBOARD_AUTHORITY", None)]
    if command == "remind" and isinstance(ans, dict):
        if isinstance(orig_payload, dict):
            orig_payload["_relay_ans"] = ans
        if switchboard_authority(env) != "cluster" and payload.get("action") in (None, "add") and ans.get("id") and ans.get("at") is not None:
            try:
                H = D["H"]
                if "build_engine" in H:
                    engine = H["build_engine"](subprocess.run, time.time, "cli")[0]
                    engine.audit.append("cli", "reminder.add", payload.get("to") or payload.get("name"), {
                        "id": ans["id"], "at": ans.get("at_iso") or H["iso"](float(ans["at"])),
                        "from": payload.get("_caller_agent"), "issue": payload.get("issue"), "repo": payload.get("repo"),
                        **({"key": str(payload["key"])[:60]} if payload.get("key") else {})})
            except Exception as err:
                _warn("local audit of reminder %s" % ans.get("id"), err)
    return ans

def _resolve_local_caller_and_repo(payload, env=None):
    """Best effort: name the calling lane (`_caller_agent`) and fill `repo` + numeric `issue` from its default repo."""
    try:
        H = D["H"]
        if "build_engine" not in H:
            return payload
    except Exception:   # no engine in this process (a bare unit-test load): nothing to resolve
        return payload
    try:
        engine, _, config = H["build_engine"](subprocess.run, time.time, "cli")
        caller = payload.get("sender") or payload.get("from") or H["identify_caller"](engine.herdr, engine.v2, env or os.environ)
        if isinstance(caller, str) and CALLER_RE.fullmatch(caller):
            payload = dict(payload, _caller_agent=caller)
        if payload.get("issue") is not None and not payload.get("repo") and "resolve_for_sender" in H:
            repo, number = H["resolve_for_sender"](engine, config, payload["issue"], caller)
            if repo and number is not None:
                payload = dict(payload, repo=repo, issue=int(number))
    except Exception as err:   # the action still goes, without the caller or repo: say so
        _warn("resolving the caller and repo (sent without them)", err)
    return payload

def push_pane_state(observations, env=None, now=None):
    """Push the Mac's pane observations; returns the commands the cluster answers with."""
    ans = call_switchboard_v1("/v1/pane-state", {"agents": observations, "at": now}, env=env)
    return (ans.get("commands") or []) if isinstance(ans, dict) else []

def _stayed_name(name):
    """D[name], or an unmatchable class when the name is not there (`D` has no `get` and no membership test)."""
    try: return D[name]
    except KeyError: return ()

def _one_line_text(err):
    return " ".join(str(err).split())[:160]
def _not_author(mode, agent): return mode in AGENT_MODES or agent in NOT_AUTHORS
def _live_row(record, found, state):
    g, r = found.get, record.get
    return {"name": r("worker"), "session": r("session"), "repo": r("repo"), "issue": r("issue") or g("issue"), "branch": r("branch") or g("branch"),
            "mode": r("mode") or ("orchestrator" if r("agent") in NOT_AUTHORS else "author"), "agent": r("agent") or g("agent"),
            "state": state or r("floor_state") or "running", "busy": bool(g("busy", True)), "rounds": g("rounds") if isinstance(g("rounds"), int) else 1,
            "started_at": g("started_at") or r("started_at"), "last_output_at": g("last_output_at"), "summary": brief_summary(g("title") or r("summary"), r("branch") or g("branch") or "")}
_FLOOR_WATCH_READ_STATE = {}
_FLOOR_WATCH_READ_STATE_MAX = 500

def _log_watch_once(log_key, sig, message):
    if _FLOOR_WATCH_READ_STATE.get(log_key) != sig:
        if len(_FLOOR_WATCH_READ_STATE) >= _FLOOR_WATCH_READ_STATE_MAX and log_key not in _FLOOR_WATCH_READ_STATE:
            _FLOOR_WATCH_READ_STATE.pop(next(iter(_FLOOR_WATCH_READ_STATE)), None)
        _FLOOR_WATCH_READ_STATE[log_key] = sig
        print(message, file=sys.stderr)

def _match_floor_session(record, sessions, claimed=()):
    """Match a local Floor cloud record against the controller's session map by exact session id or work id ONLY.

    Never falls back to `owner`. Returns `(key, row, 'matched')`, `(None, None, 'ambiguous')`, or `(None, None, 'missing')`.
    """
    rec_wid = str(record.get("work_id") or "").strip()
    rec_sid = str(record.get("session") or "").strip()
    matched = []
    for k, row in sessions.items():
        if not isinstance(row, dict):
            continue
        row_wid = str(row.get("work_id") or "").strip()
        row_sids = {str(row.get(f) or "").strip() for f in ("session_id", "session")} - {""}
        wid_hit = bool(rec_wid and (k == rec_wid or row_wid == rec_wid))
        sid_hit = bool(rec_sid and (k == rec_sid or rec_sid in row_sids))
        if wid_hit or sid_hit:
            matched.append((k, row))
    if not matched:
        return None, None, "missing"
    if len(matched) > 1:
        return None, None, "ambiguous"
    key, row = matched[0]
    if key in claimed:
        return None, None, "ambiguous"
    rec_repo = _shared_repo_key(record.get("repo"))
    row_repo = _shared_repo_key(row.get("repo"))
    if rec_repo and row_repo and rec_repo != row_repo:
        return None, None, "ambiguous"
    return key, row, "matched"

def _floor_watch_health_load(state_dir):
    path = os.path.join(str(state_dir), FLOOR_WATCH_HEALTH_FILE)
    if not os.path.exists(path):
        return {"failed_since": 0, "alerted": False, "last_error": ""}
    try:
        with open(path, encoding="utf-8") as handle:
            doc = json.loads(handle.read())
        return doc if isinstance(doc, dict) else {"failed_since": 0, "alerted": False, "last_error": ""}
    except (OSError, ValueError):
        return {"failed_since": 0, "alerted": False, "last_error": ""}


def _floor_watch_health_save(state_dir, doc):
    path = os.path.join(str(state_dir), FLOOR_WATCH_HEALTH_FILE)
    try:
        _write_private(path, json.dumps(doc, indent=2, sort_keys=True) + "\n")
    except OSError:
        pass


def _note_floor_watch_result(state_dir, ok, now_s, error="", engine=None):
    """Track consecutive Floor-state read failures across restarts:
    - Unreadable for >= 15m (900s): `floor_watch_health_decisions` surfaces ONE human entry.
    - Readable again after alerting: emits ONE recovery notice + clears state (no repetition)."""
    if not state_dir:
        return
    doc = _floor_watch_health_load(state_dir)
    if ok:
        was_alerted = bool(doc.get("alerted"))
        if doc.get("failed_since") or was_alerted or doc.get("last_error"):
            doc["failed_since"] = 0
            doc["alerted"] = False
            doc["last_error"] = ""
            doc["recovered_at"] = int(now_s)
            _floor_watch_health_save(state_dir, doc)
            if was_alerted:
                print("floor_watch_sync: Floor state is readable again", file=sys.stderr)
                if engine is not None:
                    D["_audit"](engine, "floor_watch.recovered", "floor-watch", {"at": int(now_s)})
    else:
        changed = False
        if not int(doc.get("failed_since") or 0):
            doc["failed_since"] = int(now_s)
            changed = True
        clean_err = scrub(error, 120)
        if clean_err != doc.get("last_error"):
            doc["last_error"] = clean_err
            changed = True
        if not doc.get("alerted") and (int(now_s) - int(doc["failed_since"])) >= FLOOR_WATCH_UNREADABLE_GRACE_S:
            doc["alerted"] = True
            changed = True
            if engine is not None:
                D["_audit"](engine, "floor_watch.unreadable_15m", "floor-watch", {"failed_since": int(doc["failed_since"]), "error": clean_err})
        if changed:
            _floor_watch_health_save(state_dir, doc)


def floor_watch_health_decisions(state_dir, now):
    """Return ONE `tier='human'` heads-up when Floor state has been unreadable for >= 15m; clears automatically when readable."""
    if not state_dir:
        return []
    doc = _floor_watch_health_load(state_dir)
    failed_since = int(doc.get("failed_since") or 0)
    if failed_since <= 0 or (int(now) - failed_since) < FLOOR_WATCH_UNREADABLE_GRACE_S:
        return []
    err = scrub(doc.get("last_error") or "FloorError", 120)
    return [{
        "id": "floor-watch:unreadable",
        "title": "Floor state unreadable for over 15m",
        "headline": "Floor state could not be read for over 15m (%s) — Caretaker health and answer wakes may be blocked; check Azure sign-in / Floor storage" % err,
        "ask": None,
        "repo": None,
        "agent": "switchboard",
        "kind": "floor-watch-unreadable",
        "since": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(failed_since)),
        "tier": "human",
    }]


def floor_watch_sync(state_dir, records, engine=None, now=None):
    """Read the Floor controller's sessions (the source of truth for backend=floor): audit `cloud.stopped` once for a finished session and add a virtual record for a session no local file holds. Never raises: an offline pass is not broken by it."""
    now_s = int(time.time() if now is None else now)
    # Ensure every tracked Floor Caretaker record is included on every pass, even if read_records_bounded capped at 50.
    seen_workers = {str(r.get("worker") or "") for r in records if isinstance(r, dict)}
    try:
        for disk_rec in D["list_records"](state_dir):
            wname = str(disk_rec.get("worker") or "") if isinstance(disk_rec, dict) else ""
            if is_floor_caretaker(disk_rec) and wname and wname not in seen_workers:
                records.append(disk_rec)
                seen_workers.add(wname)
    except Exception:
        pass
    list_truncated = False
    try:
        held = transport()
        sessions = held._state()["sessions"] if hasattr(held, "_state") else getattr(held, "works", None)
        if sessions is None and not hasattr(held, "_state"):
            sessions = D["H"]["floor_live_sessions"]()   # no session map (HTTP): the controller's session list ({} on an error); each record is also observed below
        if not isinstance(sessions, dict):
            _LAST_WATCH_SYNC[str(state_dir)] = {"records": list(records), "read_ok": False, "at": now_s}
            _note_floor_watch_result(state_dir, False, now_s, "sessions_not_dict", engine=engine)
            return records
        list_truncated = bool(getattr(sessions, "truncated", False))
        sessions = {k: v for k, v in sessions.items() if isinstance(v, dict)}
    except Exception as err:
        _LAST_WATCH_SYNC[str(state_dir)] = {"records": list(records), "read_ok": False, "at": now_s}
        if isinstance(err, _stayed_name("Refusal")):
            env = env_of()
            if not any((env.get(k) or "").strip() for k in ("CW_FLOOR_URL", "CW_FLOOR_QUEUE_URL", "CW_FLOOR_BLOB_URL", "CW_FLOOR_TRANSPORT")):
                return records   # no Floor is configured: nothing to read, and nothing to say
            _note_floor_watch_result(state_dir, False, now_s, _one_line_text(err), engine=engine)
            print("floor_watch_sync: the Floor state could not be read (%s)" % _one_line_text(err), file=sys.stderr)
            return records
        safe_err = _safe_floor_error(err)
        _note_floor_watch_result(state_dir, False, now_s, safe_err, engine=engine)
        print("%s floor_watch_sync: the Floor state could not be read (%s)" % (rfc3339(now_s), safe_err), file=sys.stderr)
        return records
    _note_floor_watch_result(state_dir, True, now_s, engine=engine)
    # Read any Caretaker's explicit `floor_blob_url` into a separate map so prod and staging sessions never mix.
    custom_blob_sessions = {}
    default_blob = (env_of().get("CW_FLOOR_BLOB_URL") or "").strip().rstrip("/")
    for rec in records:
        if not isinstance(rec, dict) or not is_floor_caretaker(rec):
            continue
        cb = str(rec.get("floor_blob_url") or "").strip().rstrip("/")
        if cb and cb != default_blob and cb not in custom_blob_sessions:
            try:
                ct_held = transport(blob_url=cb)
                ct_s = ct_held._state().get("sessions") if hasattr(ct_held, "_state") else None
                custom_blob_sessions[cb] = {k: v for k, v in ct_s.items() if isinstance(v, dict)} if isinstance(ct_s, dict) else None
            except Exception:
                custom_blob_sessions[cb] = None
    wakes_path = os.path.join(str(state_dir), "floor-terminal-wakes.json")
    woken = {}
    try:
        with open(wakes_path, encoding="utf-8") as handle:
            got = D["parse_bounded"](handle.read())
        woken = got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        woken = {}
    known = set()
    claimed = set()
    live_rows = []
    sdir_key = str(state_dir)
    for record in list(records):
        if not isinstance(record, dict) or record.get("backend") != "floor":
            continue
        for kid in (record.get("work_id"), record.get("session")):
            if kid:
                known.add(kid)
        is_exec = is_exec_http(record)
        if is_exec and not is_floor_caretaker(record):
            continue
        worker_label = scrub(record.get("worker"), 40)
        log_key = (sdir_key, str(record.get("worker") or record.get("session") or ""))
        rec_cb = str(record.get("floor_blob_url") or "").strip().rstrip("/")
        if rec_cb and rec_cb != default_blob:
            rec_sessions = custom_blob_sessions.get(rec_cb)
            if not isinstance(rec_sessions, dict):
                record["floor_state"] = "unknown"
                continue
        else:
            rec_sessions = sessions
        matched_key, found, match_status = _match_floor_session(record, rec_sessions, claimed=claimed)
        if match_status == "ambiguous":
            record["floor_state"] = "unknown"
            _log_watch_once(log_key, "ambiguous", "floor_watch_sync: the Floor session of %s is ambiguous; state is unknown" % worker_label)
            continue
        if matched_key:
            claimed.add(matched_key)
            known.add(matched_key)
        if found is None and list_truncated:
            _log_watch_once(
                (sdir_key, str(record.get("worker") or record.get("session") or ""), "truncated"),
                "truncated",
                "floor_watch_sync: the Floor session list was cut at its limit and did not include %s; state is unknown" % worker_label,
            )
        if found is None and not hasattr(held, "_state"):
            try:
                found = _observe(record)
            except Exception as err:
                err_detail = scrub(err, 80)
                err_status = getattr(err, "status", None)
                err_sig = "%s:%s:%s" % (type(err).__name__, "" if err_status is None else err_status, err_detail)
                _log_watch_once(
                    log_key,
                    err_sig,
                    "floor_watch_sync: the Floor session of %s was not read (%s: %s)" % (worker_label, type(err).__name__, err_detail),
                )
                record["floor_state"] = "unknown"
                continue
        if not isinstance(found, dict):
            record["floor_state"] = "unknown"
            continue
        raw_state = found.get("state")
        s_state = raw_state.strip().lower() if isinstance(raw_state, str) and raw_state.strip() else "unknown"
        if s_state == "unknown":
            record["floor_state"] = "unknown"
            continue
        _FLOOR_WATCH_READ_STATE.pop(log_key, None)
        _FLOOR_WATCH_READ_STATE.pop((sdir_key, str(record.get("worker") or record.get("session") or ""), "truncated"), None)
        record["floor_state"] = s_state
        record["landed_sha"] = found.get("landed_sha")
        record["floor_error"] = found.get("error")
        if s_state not in FINISHED_STATES:
            if _not_author(record.get("mode"), record.get("agent")): record["stopped_audited"] = True
            live_rows.append(_live_row(record, found, s_state))
            continue
        if is_exec:
            continue   # workspec.v1 terminal receipts are owned by exec_supervisor_tick; only live state is read here
        if getattr(engine, "audit", None) and not record.get("stopped_audited"):
            try:
                engine.audit.append(engine.actor, "cloud.stopped", record["worker"], {"exit": 0 if s_state != "failed" else 1, "reason": s_state, "runtime_id": record.get("runtime_id"), "backend": "floor"})
                record["stopped_audited"] = True
                saved, why = _merge_cloud_record(state_dir, record, {"stopped_audited": True})
                if not saved:
                    raise FloorError("record was not saved (%s)" % why)
            except Exception as err:   # not marked audited: the next pass tries again, and says so
                record.pop("stopped_audited", None)
                print("floor_watch_sync: cloud.stopped for %s was not recorded (%s)" % (scrub(record.get("worker"), 40), type(err).__name__), file=sys.stderr)
        if s_state in ("done", "failed") and engine is not None and hasattr(engine, "send") and not record.get("terminal_woken") and not woken.get("%s:%s" % (record["worker"], s_state)):
            boss = record.get("reports_to")
            if isinstance(boss, str) and boss.strip():
                if s_state == "done":
                    msg = "Floor worker %s finished (done): landed_sha=%s" % (record["worker"], scrub(found.get("landed_sha") or "none", 60))
                else:
                    msg = "Floor worker %s finished (failed): %s" % (record["worker"], scrub(found.get("error") or "unknown error", 200))
                try:
                    wkey = "%s:%s" % (record["worker"], s_state)
                    woken[wkey] = True
                    _write_private(wakes_path, json.dumps(woken, sort_keys=True))
                    record["terminal_woken"] = True   # saved BEFORE the send: a failed save never leads to a second wake
                    saved, why = _merge_cloud_record(state_dir, record, {"terminal_woken": True})
                    if not saved:
                        raise FloorError("record was not saved (%s)" % why)
                    engine.send("switchboard", boss.strip(), msg, issue=record.get("issue"), repo=record.get("repo"))
                except Exception as err:
                    record.pop("terminal_woken", None)
                    woken.pop("%s:%s" % (record["worker"], s_state), None)
                    try: _write_private(wakes_path, json.dumps(woken, sort_keys=True))
                    except OSError: pass
                    print("floor_watch_sync: terminal wake for %s failed (%s)" % (scrub(record.get("worker"), 40), type(err).__name__), file=sys.stderr)
    for work_id, found in sessions.items():   # one pass: a session no local record tracks (a Caretaker's direct launch or an untracked ct- caretaker) gets a virtual record and, when active, a live row
        name, repo = found.get("worker") or found.get("title"), found.get("repo")
        if work_id in known or not name or not repo or any(isinstance(r, dict) and r.get("worker") == name for r in records):
            continue
        v_raw = found.get("state")
        v_state = v_raw.strip().lower() if isinstance(v_raw, str) and v_raw.strip() else "unknown"
        sid = found.get("session", work_id)
        records.append({"worker": name, "backend": "floor", "work_id": work_id, "session": sid, "repo": repo, "floor_state": v_state, "virtual": True})
        if v_state != "unknown" and v_state not in FINISHED_STATES:
            if str(work_id).startswith("ct-") or str(sid).startswith("ct-"):
                row = _live_row(records[-1], found, v_state)
                raw_mode = found.get("mode")
                row["mode"] = raw_mode.strip() if isinstance(raw_mode, str) and raw_mode.strip() else "unknown"
                row["untracked"] = True
                row["summary"] = "%s, not tracked here" % v_state
                live_rows.append(row)
            elif not _not_author(found.get("mode"), found.get("agent")):
                live_rows.append(_live_row(records[-1], found, v_state))
    _write_floor_live(state_dir, {"sessions": live_rows})
    _LAST_WATCH_SYNC[str(state_dir)] = {"records": list(records), "read_ok": True, "at": now_s}
    return records


_LAST_WATCH_SYNC = {}   # state_dir -> {"records": [...], "read_ok": bool, "at": int}
CARETAKER_ANSWER_WAKES_FILE = "caretaker-answer-wakes.json"
CARETAKER_ANSWER_WAKES_LOCK = "caretaker-answer-wakes.lock"
CARETAKER_HEALTH_STATE_FILE = "caretaker-health-state.json"
CARETAKER_ISSUE_POSTS_FILE = "caretaker-issue-posts.json"
CARETAKER_ISSUE_POSTS_LOCK = "caretaker-issue-posts.lock"
CARETAKER_ISSUE_POST_MAX_CHARS = 4000
CARETAKER_READ_GRACE_S = 600
CARETAKER_BACKOFF_GRACE_S = 1800
CARETAKER_WAKE_BACKOFF_BASE_S = 15
CARETAKER_WAKE_BACKOFF_MAX_S = 300


def is_floor_caretaker(record):
    """True when `record` is a tracked Floor Caretaker / orchestrator record."""
    return (
        isinstance(record, dict)
        and is_floor(record)
        and (
            _not_author(record.get("mode"), record.get("agent"))
            or str(record.get("exec_role") or "").strip().lower() in NOT_AUTHORS
        )
    )


def find_floor_caretaker_record(state_dir, name):
    """Return the tracked Floor Caretaker record for `name`, or None."""
    if not state_dir or not isinstance(name, str) or not name.strip():
        return None
    target = name.strip()
    try:
        records = D["list_records"](state_dir)
    except Exception:
        return None
    for rec in records:
        if is_floor_caretaker(rec) and str(rec.get("worker") or "").strip() == target:
            return rec
    return None


_CARETAKER_LOOKUP_ERR_STATE = {}
_EXEC_ADMISSION_LOOKUP_ERR_STATE = {}
_EXEC_RECORD_IO_ERR_STATE = {}


def _log_exec_record_io_refusal(worker, cause):
    w = str(worker or "worker")[:60]
    detail = scrub(type(cause).__name__, 40) if isinstance(cause, BaseException) else scrub(cause, 80)
    if _EXEC_RECORD_IO_ERR_STATE.get(w) == detail:
        return
    _EXEC_RECORD_IO_ERR_STATE[w] = detail
    print("exec_supervisor: refused cloud record %s (%s); later workers continue" % (scrub(w, 48), detail), file=sys.stderr)


def _log_exec_admission_lookup_error(worker, err):
    cause = scrub("%s: %s" % (type(err).__name__, err) if isinstance(err, Exception) else str(err), 120)
    w = str(worker or "worker")
    if _EXEC_ADMISSION_LOOKUP_ERR_STATE.get(w) == cause:
        return
    _EXEC_ADMISSION_LOOKUP_ERR_STATE[w] = cause
    print(
        "exec_admission_lookup: failed for %s (%s); daemon will retry without resubmission"
        % (scrub(w, 60), cause),
        file=sys.stderr,
    )


def _log_exec_admission_lookup_recovered(worker):
    w = str(worker or "worker")
    if w in _EXEC_ADMISSION_LOOKUP_ERR_STATE:
        _EXEC_ADMISSION_LOOKUP_ERR_STATE.pop(w, None)
        print("exec_admission_lookup: recovered for %s" % scrub(w, 60), file=sys.stderr)


def _log_caretaker_lookup_error(worker, err):
    cause = scrub("%s: %s" % (type(err).__name__, err) if isinstance(err, Exception) else str(err), 120)
    w = str(worker or "caretaker")
    if _CARETAKER_LOOKUP_ERR_STATE.get(w) == cause:
        return
    _CARETAKER_LOOKUP_ERR_STATE[w] = cause
    print("caretaker_work_id_lookup: failed for %s (%s)" % (scrub(w, 60), cause), file=sys.stderr)


def _log_caretaker_lookup_recovered(worker):
    w = str(worker or "caretaker")
    if w in _CARETAKER_LOOKUP_ERR_STATE:
        _CARETAKER_LOOKUP_ERR_STATE.pop(w, None)
        print("caretaker_work_id_lookup: recovered for %s" % scrub(w, 60), file=sys.stderr)


def _caretaker_env_from_record(rec, base_source=None):
    """Build a Floor settings dict targeting a specific Caretaker record's own
    (owner, supervisor_id, environment, queue_url, blob_url), inheriting Azure/auth defaults."""
    env = dict(_read_floor_settings_copy() if base_source is None else base_source)
    if not isinstance(rec, dict):
        return env
    rec_owner = str(rec.get("exec_owner") or "").strip()
    rec_sup = str(rec.get("exec_supervisor_id") or "").strip()
    rec_env = str(rec.get("exec_environment") or "").strip()
    rec_q = str(rec.get("floor_queue_url") or "").strip()
    rec_b = str(rec.get("floor_blob_url") or "").strip()
    rec_mode = str(rec.get("exec_transport") or "").strip().lower()
    if rec_owner:
        env["CW_FLOOR_EXEC_OWNER"] = rec_owner
    if rec_sup:
        env["CW_FLOOR_EXEC_SUPERVISOR_ID"] = rec_sup
    if rec_env:
        env["CW_FLOOR_ENVIRONMENT"] = rec_env
    if rec_q:
        env["CW_FLOOR_EXEC_QUEUE_URL"] = rec_q
        env["CW_FLOOR_QUEUE_URL"] = rec_q
    if rec_b:
        env["CW_FLOOR_EXEC_BLOB_URL"] = rec_b
        env["CW_FLOOR_BLOB_URL"] = rec_b
    if rec_mode == "queue" and not (env.get("CW_FLOOR_EXEC_QUEUE") or "").strip():
        env["CW_FLOOR_EXEC_QUEUE"] = "1"
    elif rec_mode == "http" and not (env.get("CW_FLOOR_EXEC_HTTP") or "").strip():
        env["CW_FLOOR_EXEC_HTTP"] = "1"
    return env


def _cloud_record_identity_refusal(expected, fresh):
    """Exact generation comparison; an admitted bind may fill an empty expected work ID."""
    for field, refusal in (
        ("runtime_id", "runtime_id_mismatch"),
        ("exec_idempotency_key", "idempotency_key_mismatch"),
        ("exec_domain_key", "domain_key_mismatch"),
        ("exec_spec_sha256", "spec_digest_mismatch"),
        ("exec_owner", "owner_mismatch"),
        ("exec_supervisor_id", "supervisor_mismatch"),
        ("exec_environment", "environment_mismatch"),
        ("session", "session_mismatch"),
    ):
        want = str((expected or {}).get(field) or "").strip()
        got = str((fresh or {}).get(field) or "").strip()
        if want and want != got:
            return refusal
    expected_wid = str((expected or {}).get("work_id") or "").strip()
    fresh_wid = str((fresh or {}).get("work_id") or "").strip()
    if expected_wid and expected_wid != fresh_wid:
        return "work_id_conflict"
    return ""


_CLOUD_RECORD_REMOVE_FIELD = object()


def _merge_cloud_record(state_dir, expected, merge_fields):
    """Locked read/compare/merge writer for one exact cloud-record generation.

    The callback may update only its owned fields. A removed or replaced record is never
    recreated, and ``save_record`` rotates the local generation token atomically.
    """
    if not isinstance(expected, dict):
        return False, "invalid_record"
    worker = str(expected.get("worker") or "").strip()
    if not state_dir or not D["valid_name"](worker):
        return False, "invalid_worker"
    with D["record_lock"](state_dir, worker):
        path = os.path.join(str(state_dir), "cloud", worker + ".json")
        try:
            fresh = _read_safe_json_obj(path, max_bytes=D["RECORD_MAX"])
        except FileNotFoundError:
            return False, "record_removed"
        except (OSError, ValueError, FloorError, D["CloudError"]):
            return False, "record_io_error"
        if not isinstance(fresh, dict) or fresh.get("worker") != worker:
            return False, "record_removed"
        refusal = _cloud_record_identity_refusal(expected, fresh)
        if refusal:
            return False, refusal
        # Same-identity field ownership may merge across a concurrent token rotation
        # (for example cancel + delayed bind); runtime/admission identity is the generation fence.
        updates = merge_fields(dict(fresh)) if callable(merge_fields) else merge_fields
        if not isinstance(updates, dict):
            return False, "record_merge_refused"
        changed = False
        for key, value in updates.items():
            if value is _CLOUD_RECORD_REMOVE_FIELD:
                if key in fresh:
                    del fresh[key]
                    changed = True
            elif fresh.get(key) != value:
                fresh[key] = value
                changed = True
        if not changed:
            return True, "unchanged"
        try:
            D["save_record"](state_dir, fresh)
        except (OSError, ValueError, D["CloudError"]):
            return False, "record_save_failed"
        try:
            persisted = _read_safe_json_obj(path, max_bytes=D["RECORD_MAX"])
        except (OSError, ValueError, FloorError, D["CloudError"]):
            return False, "record_save_failed"
        if not isinstance(persisted, dict):
            return False, "record_save_mismatch"
        for key, value in updates.items():
            if value is _CLOUD_RECORD_REMOVE_FIELD:
                if key in persisted:
                    return False, "record_save_mismatch"
            elif persisted.get(key) != value:
                return False, "record_save_mismatch"
        return True, "saved"


def _monotonic_exec_cancel_fields(fresh, requested_state, *, reason_kind="", reason=""):
    """Render the exact compiled cancel merge; Python performs only owned-field IO."""
    from fleetkit.exec_client.kernel import decide_cancel_merge

    current = str((fresh or {}).get("exec_cancel_state") or "active")
    dec = decide_cancel_merge({
        "current_state": current,
        "observed_state": str(requested_state or ""),
        "stale_marker": str((fresh or {}).get("exec_cancel_stale_reason") or ""),
    })
    fields = {}
    if dec["write_state"] and (fresh or {}).get("exec_cancel_state") != dec["next_state"]:
        fields["exec_cancel_state"] = dec["next_state"]
    if dec["write_stale_marker"]:
        if dec["stale_marker"]:
            fields["exec_cancel_stale_reason"] = dec["stale_marker"]
        elif "exec_cancel_stale_reason" in (fresh or {}):
            fields["exec_cancel_stale_reason"] = _CLOUD_RECORD_REMOVE_FIELD

    if reason_kind and (fresh or {}).get("exec_cancel_reason_kind") != str(reason_kind):
        fields["exec_cancel_reason_kind"] = str(reason_kind)
    if reason and (fresh or {}).get("exec_cancel_reason") != str(reason):
        fields["exec_cancel_reason"] = str(reason)
    return fields


def _persist_exec_cancel_state(state_dir, expected, next_state, *, reason_kind="", reason=""):
    """Persist cancel-owned fields with the one monotonic owned-field merge."""
    return _merge_cloud_record(
        state_dir, expected,
        lambda fresh: _monotonic_exec_cancel_fields(
            fresh, next_state, reason_kind=reason_kind, reason=reason,
        ),
    )


def _remove_exact_cloud_record(state_dir, expected, *, detail_out=None, confirmed_work_id=""):
    """Remove only the exact identity, optionally reporting its typed refusal."""
    worker = str((expected or {}).get("worker") or "").strip()
    if not state_dir or not D["valid_name"](worker):
        if detail_out is not None:
            detail_out.append("invalid_record")
        return False
    with D["record_lock"](state_dir, worker):
        path = os.path.join(str(state_dir), "cloud", worker + ".json")
        try:
            fresh = _read_safe_json_obj(path, max_bytes=D["RECORD_MAX"])
        except FileNotFoundError:
            if detail_out is not None:
                detail_out.append("record_removed")
            return False
        except (OSError, ValueError, FloorError, D["CloudError"]):
            if detail_out is not None:
                detail_out.append("record_io_error")
            return False
        if not isinstance(fresh, dict) or fresh.get("worker") != worker:
            if detail_out is not None:
                detail_out.append("record_removed")
            return False
        refusal = _cloud_record_identity_refusal(expected, fresh)
        if not refusal:
            expected_wid = str((expected or {}).get("work_id") or "").strip()
            fresh_wid = str(fresh.get("work_id") or "").strip()
            proved_wid = str(confirmed_work_id or "").strip()
            if not expected_wid and fresh_wid and fresh_wid != proved_wid:
                refusal = "work_id_conflict"
        if refusal:
            if detail_out is not None:
                detail_out.append(refusal)
            return False
        D["remove_record"](state_dir, worker)
        return True


def _exec_spec_bind_failure_reason(state_dir, domain_key, *, spec_sha256, worker, idempotency_key, work_id):
    """Return a bounded diagnostic for an exact spec/cache bind failure without mutating it."""
    path = os.path.join(str(state_dir), "exec-spec-cache.json")
    try:
        with _ExecSpecCacheLock(state_dir):
            doc = _read_safe_json_obj(path, max_bytes=_EXEC_SPEC_CACHE_MAX_BYTES)
    except (OSError, ValueError, FloorError):
        return "spec_cache_unreadable"
    if not isinstance(doc, dict) or not isinstance(doc.get("specs"), dict):
        return "spec_cache_unreadable"
    entry = doc["specs"].get(domain_key)
    if not isinstance(entry, dict):
        return "spec_entry_missing"
    if str(entry.get("spec_sha256") or "") != spec_sha256:
        return "spec_digest_mismatch"
    meta = entry.get("launch_meta")
    if not isinstance(meta, dict) or str(meta.get("worker") or "") != worker or str(meta.get("idempotency_key") or "") != idempotency_key:
        return "spec_launch_meta_mismatch"
    existing = str(entry.get("work_id") or "")
    if existing and existing != work_id:
        return "work_id_conflict"
    return "spec_bind_failed"


def _persist_confirmed_exec_work_id_unchecked(
    state_dir, worker_name, idempotency_key, confirmed_wid, *, domain_key="", spec_sha256="",
    admitted_lookup=None, expected_record=None, refusal_out=None
):
    """Bind one fully identified queued admission under the exact record writer lock."""
    wid = str(confirmed_wid or "").strip()
    wname = str(worker_name or "").strip()
    idem_key = str(idempotency_key or "").strip()
    expected_domain = str(domain_key or "").strip()
    expected_sha = str(spec_sha256 or "").strip()
    def refuse(reason):
        if refusal_out is not None:
            refusal_out.append(str(reason))
        return ""

    if (
        not state_dir or not D["valid_name"](wname) or not idem_key or not wid
        or not expected_domain or not re.fullmatch(r"[0-9a-f]{64}", expected_sha)
        or _exec_domain_record_owner(expected_domain, idem_key) == ""
        or not isinstance(expected_record, dict)
    ):
        return refuse("incomplete_admission_binding")
    expected_values = {
        "worker": wname,
        "exec_idempotency_key": idem_key,
        "exec_domain_key": expected_domain,
        "exec_spec_sha256": expected_sha,
        "exec_owner": str(expected_record.get("exec_owner") or "").strip(),
        "exec_supervisor_id": str(expected_record.get("exec_supervisor_id") or "").strip(),
        "exec_environment": str(expected_record.get("exec_environment") or "").strip(),
        "runtime_id": str(expected_record.get("runtime_id") or "").strip(),
    }
    if any(not value for field, value in expected_values.items() if field != "runtime_id"):
        return refuse("incomplete_admission_binding")
    expected_snapshot_refusals = {
        "worker": "worker_mismatch",
        "exec_idempotency_key": "idempotency_key_mismatch",
        "exec_domain_key": "domain_key_mismatch",
        "exec_spec_sha256": "spec_digest_mismatch",
    }
    for field, refusal in expected_snapshot_refusals.items():
        if str(expected_record.get(field) or "").strip() != expected_values[field]:
            return refuse(refusal)
    expected_work_id = str(expected_record.get("work_id") or "").strip()

    with D["record_lock"](state_dir, wname):
        rpath = os.path.join(str(state_dir), "cloud", wname + ".json")
        fresh = _read_safe_json_obj(rpath, max_bytes=65536)
        if not isinstance(fresh, dict):
            return refuse("record_removed")
        record_refusals = {
            "worker": "worker_mismatch",
            "exec_idempotency_key": "idempotency_key_mismatch",
            "exec_domain_key": "domain_key_mismatch",
            "exec_spec_sha256": "spec_digest_mismatch",
            "exec_owner": "owner_mismatch",
            "exec_supervisor_id": "supervisor_mismatch",
            "exec_environment": "environment_mismatch",
            "runtime_id": "runtime_generation_mismatch",
        }
        for field, wanted in expected_values.items():
            if str(fresh.get(field) or "").strip() != wanted:
                return refuse(record_refusals[field])
        owner = expected_values["exec_owner"]
        supervisor_id = expected_values["exec_supervisor_id"]
        if _exec_domain_record_owner(expected_domain, idem_key) != owner:
            return refuse("domain_owner_mismatch")
        if str(fresh.get("exec_cancel_state") or "") in ("cancelled", "terminal_preserved") or fresh.get("ended_at"):
            return refuse("record_terminal")
        existing = str(fresh.get("work_id") or "").strip()
        if existing != expected_work_id:
            return refuse("work_id_state_mismatch")
        if existing and existing != wid:
            return refuse("work_id_conflict")

        spec_problem = _exec_spec_admission_problem(
            state_dir, expected_domain, expected_sha, wname, idem_key, owner,
        )
        if spec_problem:
            return refuse(spec_problem)
        try:
            from fleetkit.exec_client import SubmissionStore
            submission_store = SubmissionStore(os.path.join(str(state_dir), "exec-submissions.json"))
            stored = submission_store.get(expected_domain)
            if not isinstance(stored, dict):
                return refuse("missing_submission_entry")
            stored_refusals = {
                "spec_sha256": "stored_spec_digest_mismatch",
                "idempotency_key": "stored_idempotency_key_mismatch",
                "owner": "stored_owner_mismatch",
                "worker": "stored_worker_mismatch",
                "supervisor_id": "stored_supervisor_mismatch",
                "environment": "stored_environment_mismatch",
            }
            stored_expected = {
                "spec_sha256": expected_sha,
                "idempotency_key": idem_key,
                "owner": owner,
                "worker": wname,
                "supervisor_id": supervisor_id,
                "environment": expected_values["exec_environment"],
            }
            stored_state = str(stored.get("state") or "").strip()
            if stored_state not in ("transport_queued", "indeterminate", "admitted"):
                return refuse("stored_submission_state_mismatch")
            for field, wanted in stored_expected.items():
                stored_value = str(stored.get(field) or "").strip()
                if stored_value and stored_value != wanted:
                    return refuse(stored_refusals[field])
                if not stored_value and (
                    field != "spec_sha256" and stored_state != "transport_queued"
                ):
                    return refuse("incomplete_admission_binding")
            if str(stored.get("spec_sha256") or "").strip() != expected_sha:
                return refuse("stored_spec_digest_mismatch")
            stored_wid = str(stored.get("work_id") or "").strip()
            if stored_state in ("transport_queued", "indeterminate") and stored_wid:
                return refuse("stored_work_id_state_mismatch")
            if stored_wid and stored_wid != wid:
                return refuse("stored_work_id_conflict")

            if stored_state in ("transport_queued", "indeterminate"):
                exact_lookup = admitted_lookup if isinstance(admitted_lookup, dict) else None
                if exact_lookup is None:
                    return refuse("admission_lookup_missing")
                lookup_checks = (
                    ("lookup_status", "admitted", "admission_lookup_status_mismatch"),
                    ("idempotency_key", idem_key, "admission_lookup_idempotency_mismatch"),
                    ("work_id", wid, "admission_lookup_work_id_mismatch"),
                    ("spec_sha256", expected_sha, "admission_lookup_spec_mismatch"),
                )
                for field, wanted, refusal in lookup_checks:
                    if str(exact_lookup.get(field) or "").strip() != wanted:
                        return refuse(refusal)
                lookup_sources = [str(exact_lookup.get(field) or "").strip() for field in ("first_operation_id", "last_operation_id")]
                if bool(lookup_sources[0]) != bool(lookup_sources[1]):
                    return refuse("admission_lookup_source_mismatch")
                decision = submission_store.step(
                    expected_domain, expected_sha, "stored_observation",
                    exact_identity=stored_expected,
                    allow_legacy_upgrade=True,
                    expected_idempotency_key=idem_key,
                    lookup_status="admitted",
                    lookup_idempotency_key=idem_key,
                    work_id=wid,
                    found_spec_sha256=expected_sha,
                    lookup_error_code=str(exact_lookup.get("error_code") or ""),
                )
                if str(decision.get("next_state") or "") != "admitted" or str(decision.get("work_id") or "") != wid:
                    return refuse("stored_observation_refused")
                stored = submission_store.get(expected_domain)
                if (
                    not isinstance(stored, dict)
                    or str(stored.get("state") or "") != "admitted"
                    or str(stored.get("spec_sha256") or "") != expected_sha
                    or str(stored.get("idempotency_key") or "") != idem_key
                    or str(stored.get("work_id") or "") != wid
                    or str(stored.get("owner") or "") != owner
                    or str(stored.get("worker") or "") != wname
                    or str(stored.get("supervisor_id") or "") != supervisor_id
                    or str(stored.get("environment") or "") != expected_values["exec_environment"]
                ):
                    return refuse("stored_observation_bind_mismatch")

            preflight = submission_store.check_confirmed_work_id(
                expected_domain, expected_sha, idem_key, wid,
                owner=owner, worker=wname, supervisor_id=supervisor_id,
                environment=expected_values["exec_environment"],
            )
        except Exception as err:
            code = str(getattr(err, "code", "") or "")
            return refuse(code or ("submission_store_io:%s" % type(err).__name__))
        if not preflight.get("ok"):
            return refuse(str(preflight.get("refusal") or "submission_bind_failed"))
        created_bind = []
        try:
            bound = _bind_exec_spec_work_id(
                state_dir, expected_domain, wid,
                spec_sha256=expected_sha, worker=wname, idempotency_key=idem_key,
                created_out=created_bind,
            )
        except Exception as err:
            print(
                "exec_admission: failed to bind cached spec for %s (%s); daemon will retry safely"
                % (scrub(wname, 60), scrub(type(err).__name__, 40)),
                file=sys.stderr,
            )
            return refuse("spec_cache_unreadable")
        if not bound:
            why = _exec_spec_bind_failure_reason(
                state_dir, expected_domain, spec_sha256=expected_sha, worker=wname,
                idempotency_key=idem_key, work_id=wid,
            )
            _log_exec_admission_lookup_error(wname, "%s domain=%s idem=%s" % (why, expected_domain, idem_key))
            return refuse(why)
        try:
            store_result = submission_store.bind_confirmed_work_id(
                expected_domain, expected_sha, idem_key, wid,
                owner=owner, worker=wname, supervisor_id=supervisor_id,
                environment=expected_values["exec_environment"],
            )
        except Exception as err:
            if created_bind == [True]:
                _clear_exec_spec_work_id(state_dir, expected_domain, wid)
            code = str(getattr(err, "code", "") or "")
            return refuse(code or ("submission_store_io:%s" % type(err).__name__))
        if not store_result.get("ok"):
            if created_bind == [True]:
                _clear_exec_spec_work_id(state_dir, expected_domain, wid)
            return refuse(str(store_result.get("refusal") or "submission_bind_failed"))
        if existing == wid:
            return wid
        try:
            saved, why = _merge_cloud_record(state_dir, fresh, {"work_id": wid})
        except Exception as err:
            if created_bind == [True]:
                _clear_exec_spec_work_id(state_dir, expected_domain, wid)
            print(
                "exec_admission: failed to persist confirmed work_id for %s (%s); daemon will retry safely"
                % (scrub(wname, 60), scrub(type(err).__name__, 40)),
                file=sys.stderr,
            )
            return refuse("record_save_failed")
        if not saved:
            if created_bind == [True]:
                _clear_exec_spec_work_id(state_dir, expected_domain, wid)
            return refuse(why)
        return wid


def _persist_confirmed_exec_work_id(
    state_dir, worker_name, idempotency_key, confirmed_wid, *, domain_key="", spec_sha256="",
    admitted_lookup=None, expected_record=None, refusal_out=None
):
    try:
        return _persist_confirmed_exec_work_id_unchecked(
            state_dir, worker_name, idempotency_key, confirmed_wid,
            domain_key=domain_key, spec_sha256=spec_sha256,
            admitted_lookup=admitted_lookup, expected_record=expected_record,
            refusal_out=refusal_out,
        )
    except (OSError, ValueError, FloorError) as err:
        _log_exec_admission_lookup_error(worker_name, "record_io_error:%s" % type(err).__name__)
        if refusal_out is not None:
            refusal_out.append("record_io_error")
        return ""


def _admission_observation(*, idem_key, lookup_status, platform_state="", work_id="", error_code="", lookup=None):
    """Render a validated transport/submission shape through the compiled observe-state decision."""
    from fleetkit.exec_client.kernel import decide_observe_state

    status = "pending_or_unknown" if lookup_status not in ("admitted", "rejected") else lookup_status
    decision = decide_observe_state({
        "lookup_status": status,
        "platform_state": platform_state,
        "has_receipt": False,
        "receipt_terminal_state": "",
        "receipt_proof_satisfied": False,
    })
    return {
        "lookup_status": status,
        "status": decision["status_word"],
        "is_terminal": decision["is_terminal"],
        "work_id": work_id if status == "admitted" else "",
        "idempotency_key": idem_key,
        "platform_state": platform_state,
        "resolved_rev": str((lookup or {}).get("resolved_rev") or ""),
        "result_id": str((lookup or {}).get("result_id") or ""),
        "receipt": None,
        "lookup": lookup,
        "error_code": str(error_code or ""),
        "summary": "",
    }


_EXEC_SHARED_LOCKS_GUARD = threading.Lock()
_EXEC_SHARED_LOCKS = {}
_EXEC_SHARED_LOCK_LOCAL = threading.local()


@contextlib.contextmanager
def _exec_shared_state_lock(state_dir):
    """The one process-thread/cross-process lock for all shared exec duties and journals."""
    base = str(Path(state_dir).resolve())
    lock_path = Path(base) / "exec-shared-state.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    key = str(lock_path)
    held = getattr(_EXEC_SHARED_LOCK_LOCAL, "held", None)
    if held and key in held:
        yield
        return
    with _EXEC_SHARED_LOCKS_GUARD:
        thread_lock = _EXEC_SHARED_LOCKS.get(key)
        if thread_lock is None:
            thread_lock = threading.RLock()
            _EXEC_SHARED_LOCKS[key] = thread_lock
    with thread_lock:
        try:
            fd = os.open(
                str(lock_path),
                os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0),
                0o600,
            )
        except OSError as err:
            raise FloorError("shared exec state lock is unsafe") from err
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > 4096:
                raise FloorError("shared exec state lock is unsafe")
            os.fchmod(fd, 0o600)
            fcntl.flock(fd, fcntl.LOCK_EX)
            if held is None:
                held = set()
                _EXEC_SHARED_LOCK_LOCAL.held = held
            held.add(key)
            try:
                yield
            finally:
                held.discard(key)
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _persist_admission_recovery_duty(state_dir, rec, error_code, *, resolved=False, reason_out=None):
    """One durable bounded visibility record for kernel/binding recovery; never a policy fallback."""
    if not state_dir or not isinstance(rec, dict):
        return False
    raw_code = str(error_code or "").strip()
    if raw_code.startswith("compiled_kernel_incompatible"):
        code = "kernel_upgrade_required"
    elif raw_code in (
        "incomplete_admission_binding", "domain_owner_mismatch", "submission_not_admitted",
        "spec_entry_missing", "missing_submission_entry",
    ):
        code = "incomplete_admission_binding"
    elif raw_code in (
        "record_removed", "worker_mismatch", "idempotency_key_mismatch", "domain_key_mismatch",
        "spec_digest_mismatch", "owner_mismatch", "supervisor_mismatch", "environment_mismatch",
        "runtime_generation_mismatch", "work_id_state_mismatch", "work_id_conflict",
        "record_terminal", "spec_cache_unreadable", "spec_launch_meta_mismatch",
        "stored_spec_digest_mismatch", "stored_idempotency_key_mismatch",
        "stored_owner_mismatch", "stored_worker_mismatch", "stored_supervisor_mismatch",
        "stored_environment_mismatch", "stored_submission_state_mismatch", "stored_work_id_state_mismatch",
        "stored_work_id_conflict", "admission_lookup_missing",
        "admission_lookup_status_mismatch", "admission_lookup_idempotency_mismatch",
        "admission_lookup_work_id_mismatch", "admission_lookup_spec_mismatch",
        "admission_lookup_source_mismatch", "stored_observation_refused",
        "stored_observation_bind_mismatch",
    ):
        code = raw_code
    else:
        return False
    worker = str(rec.get("worker") or "").strip()
    if not D["valid_name"](worker):
        return False
    idem = str(rec.get("exec_idempotency_key") or "").strip()
    domain = str(rec.get("exec_domain_key") or "").strip()
    spec_sha = str(rec.get("exec_spec_sha256") or "").strip()
    # Keep the duty stable while missing binding fields are corrected. Runtime generation
    # prevents a same-name replacement from resolving the old identity's duty.
    duty_id = "admission:%s" % hashlib.sha256(
        (worker + "\0" + str(rec.get("runtime_id") or "") + "\0" + idem).encode("utf-8")
    ).hexdigest()
    missing = [name for name in (
        "exec_idempotency_key", "exec_domain_key", "exec_spec_sha256", "exec_owner",
        "exec_supervisor_id", "exec_environment",
    ) if not str(rec.get(name) or "").strip()]
    path = os.path.join(str(state_dir), "exec-admission-recovery-duties.json")
    os.makedirs(str(state_dir), mode=0o700, exist_ok=True)
    try:
        lock = _exec_shared_state_lock(state_dir)
        lock.__enter__()
    except (FloorError, OSError):
        return False
    try:
        try:
            doc = _read_safe_json_obj(path, max_bytes=1024 * 1024) if os.path.exists(path) else {"duties": {}}
        except (OSError, ValueError, FloorError, D["CloudError"]):
            if reason_out is not None:
                reason_out.append("admission_duty_journal_unreadable")
            return False
        if not isinstance(doc, dict) or not isinstance(doc.get("duties"), dict):
            if reason_out is not None:
                reason_out.append("admission_duty_journal_wrong_shape")
            return False
        # Resolved rows are closed, not retained. A repeated close is a no-op.
        duties = doc["duties"]
        pruned = [key for key, value in duties.items() if isinstance(value, dict) and value.get("state") == "resolved"]
        duties = {key: value for key, value in duties.items() if key not in pruned}
        doc["duties"] = duties
        existing = duties.get(duty_id)
        if resolved:
            if existing is None:
                if pruned:
                    _write_private(path, json.dumps(doc, sort_keys=True))
                return True
            del duties[duty_id]
            payload = json.dumps(doc, sort_keys=True)
            _write_private(path, payload)
            return True
        desired = {
            "error_code": code,
            "state": "pending",
            "worker": worker,
            "runtime_id": str(rec.get("runtime_id") or ""),
            "idempotency_key": idem,
            "domain_key": domain,
            "spec_sha256": spec_sha,
            "owner": str(rec.get("exec_owner") or ""),
            "supervisor_id": str(rec.get("exec_supervisor_id") or ""),
            "environment": str(rec.get("exec_environment") or ""),
            "missing_fields": missing,
        }
        if existing == desired:
            if pruned:
                _write_private(path, json.dumps(doc, sort_keys=True))
            return True
        if len(duties) >= 256 and duty_id not in duties:
            if reason_out is not None:
                reason_out.append("admission_duty_capacity_exceeded")
            print("exec_supervisor: admission_duty_capacity_exceeded worker=%s" % scrub(worker, 48), file=sys.stderr)
            return False
        duties[duty_id] = desired
        payload = json.dumps(doc, sort_keys=True)
        if len(payload.encode("utf-8")) > 1024 * 1024:
            if reason_out is not None:
                reason_out.append("admission_duty_capacity_exceeded")
            print("exec_supervisor: admission_duty_capacity_exceeded worker=%s" % scrub(worker, 48), file=sys.stderr)
            return False
        _write_private(path, payload)
        return True
    finally:
        lock.__exit__(None, None, None)


def _exec_domain_record_owner(domain_key, idempotency_key):
    """Validate the exact length-prefixed domain shape and return its owner, or ''."""
    parts = str(domain_key or "").split(":", 1)
    if len(parts) != 2 or parts[0] not in ("direct", "delegated"):
        return ""
    rest, values = parts[1], []
    for _ in range(3):
        length, sep, tail = rest.partition(":")
        if not sep or not length.isdigit():
            return ""
        size = int(length)
        if size < 0 or len(tail) < size + (1 if len(values) < 2 else 0):
            return ""
        value, rest = tail[:size], tail[size + 1:] if len(values) < 2 else tail[size:]
        if len(values) < 2 and not (len(tail) > size and tail[size] == ":"):
            return ""
        values.append(value)
    if rest or not values or values[2] != idempotency_key:
        return ""
    return values[0]


def _exec_spec_admission_problem(state_dir, domain_key, spec_sha256, worker, idempotency_key, owner):
    if _exec_domain_record_owner(domain_key, idempotency_key) != owner or not owner:
        return "domain_key_mismatch"
    path = os.path.join(str(state_dir), "exec-spec-cache.json")
    try:
        with _ExecSpecCacheLock(state_dir):
            doc = _read_safe_json_obj(path, max_bytes=_EXEC_SPEC_CACHE_MAX_BYTES)
    except (OSError, ValueError, FloorError):
        return "spec_cache_unreadable"
    if not isinstance(doc, dict) or not isinstance(doc.get("specs"), dict):
        return "spec_cache_unreadable"
    entry = doc["specs"].get(domain_key)
    if not isinstance(entry, dict):
        return "spec_entry_missing"
    if str(entry.get("spec_sha256") or "") != spec_sha256:
        return "spec_digest_mismatch"
    meta = entry.get("launch_meta")
    if not isinstance(meta, dict) or str(meta.get("worker") or "") != worker or str(meta.get("idempotency_key") or "") != idempotency_key:
        return "spec_launch_meta_mismatch"
    return ""


def _admission_record_problem_unlocked(state_dir, expected):
    worker = str((expected or {}).get("worker") or "").strip()
    if not state_dir or not D["valid_name"](worker):
        return "incomplete_admission_binding"
    required = (
        "exec_idempotency_key", "exec_domain_key", "exec_spec_sha256",
        "exec_owner", "exec_supervisor_id", "exec_environment",
    )
    if any(not str((expected or {}).get(field) or "").strip() for field in required):
        return "incomplete_admission_binding"
    path = os.path.join(str(state_dir), "cloud", worker + ".json")
    try:
        fresh = _read_safe_json_obj(path, max_bytes=D["RECORD_MAX"])
    except FileNotFoundError:
        return "record_removed"
    except (OSError, ValueError, FloorError):
        return "record_io_error"
    if not isinstance(fresh, dict) or str(fresh.get("worker") or "") != worker:
        return "worker_mismatch"
    refusal_fields = {
        "runtime_id": "runtime_generation_mismatch",
        "exec_idempotency_key": "idempotency_key_mismatch",
        "exec_domain_key": "domain_key_mismatch",
        "exec_spec_sha256": "spec_digest_mismatch",
        "exec_owner": "owner_mismatch",
        "exec_supervisor_id": "supervisor_mismatch",
        "exec_environment": "environment_mismatch",
    }
    for field, refusal in refusal_fields.items():
        if str(fresh.get(field) or "").strip() != str(expected.get(field) or "").strip():
            return refusal
    if fresh.get("ended_at") or str(fresh.get("exec_cancel_state") or "") in ("cancelled", "terminal_preserved"):
        return "record_terminal"
    if str(fresh.get("work_id") or "").strip():
        return "record_already_bound"
    return ""


def _admission_record_problem(state_dir, expected):
    """Prove that the exact admission record generation is still present and complete."""
    worker = str((expected or {}).get("worker") or "").strip()
    if not state_dir or not D["valid_name"](worker):
        return "incomplete_admission_binding"
    with D["record_lock"](state_dir, worker):
        return _admission_record_problem_unlocked(state_dir, expected)


def _admission_stored_problem(prior, rec):
    """Validate a stored row, allowing absent newer metadata only on a queued legacy row."""
    if not isinstance(prior, dict):
        return "missing_submission_entry"
    state = str(prior.get("state") or "").strip()
    expected = {
        "spec_sha256": str(rec.get("exec_spec_sha256") or "").strip(),
        "idempotency_key": str(rec.get("exec_idempotency_key") or "").strip(),
        "owner": str(rec.get("exec_owner") or "").strip(),
        "worker": str(rec.get("worker") or "").strip(),
        "supervisor_id": str(rec.get("exec_supervisor_id") or "").strip(),
        "environment": str(rec.get("exec_environment") or "").strip(),
    }
    for field, wanted in expected.items():
        stored = str(prior.get(field) or "").strip()
        if stored and stored != wanted:
            return "stored_" + ("spec_digest" if field == "spec_sha256" else field.replace("supervisor_id", "supervisor")) + "_mismatch"
        if not stored and not (state == "transport_queued" and field != "spec_sha256"):
            return "incomplete_admission_binding"
    return ""


def _admission_lookup_problem(lookup, *, idem_key, spec_sha256):
    """Reject foreign or contradictory point-read evidence before any store step."""
    if not isinstance(lookup, dict):
        return "admission_lookup_missing"
    allowed = {
        "schema", "lookup_status", "idempotency_key", "work_id", "state", "spec_sha256",
        "first_operation_id", "last_operation_id", "resolved_rev", "result_id", "error_code",
        "lookup_seq", "updated_at", "updated_epoch_s",
    }
    if set(lookup) - allowed:
        return "admission_lookup_shape_mismatch"
    for field in (
        "lookup_status", "idempotency_key", "work_id", "state", "spec_sha256",
        "first_operation_id", "last_operation_id", "error_code",
    ):
        if field in lookup and not isinstance(lookup.get(field), str):
            return "admission_lookup_shape_mismatch"
    status = str(lookup.get("lookup_status") or "").strip()
    if status not in ("absent", "pending_or_unknown", "admitted", "rejected"):
        return "admission_lookup_status_mismatch"
    if str(lookup.get("idempotency_key") or "").strip() != idem_key:
        return "admission_lookup_idempotency_mismatch"
    wid = str(lookup.get("work_id") or "").strip()
    sha = str(lookup.get("spec_sha256") or "").strip()
    state = str(lookup.get("state") or "").strip()
    error = str(lookup.get("error_code") or "").strip()
    first = str(lookup.get("first_operation_id") or "").strip()
    last = str(lookup.get("last_operation_id") or "").strip()
    if status == "admitted":
        if not wid:
            return "admission_lookup_work_id_mismatch"
        if sha != spec_sha256:
            return "admission_lookup_spec_mismatch"
        if bool(first) != bool(last):
            return "admission_lookup_source_mismatch"
        if state not in ("admitted", "running", "cancelling", "done", "completed", "failed", "cancelled", "expired"):
            return "admission_lookup_status_mismatch"
        if error:
            return "admission_lookup_status_mismatch"
    elif status == "rejected":
        if wid or (sha and sha != spec_sha256) or state not in ("", "rejected"):
            return "admission_lookup_status_mismatch"
        if bool(first) != bool(last):
            return "admission_lookup_source_mismatch"
    elif wid or (sha and sha != spec_sha256):
        return "admission_lookup_status_mismatch"
    return ""


def _observe_pending_exec_admission(state_dir, rec, exec_transport):
    """Reconcile one exact admission; persist only verified non-admitted observations."""
    from fleetkit.exec_client import SubmissionStore
    from fleetkit.exec_client.kernel import decide_admission_step
    from fleetkit.core.kernel_client import KernelError

    if not isinstance(rec, dict):
        return _admission_observation(idem_key="", lookup_status="pending_or_unknown", error_code="incomplete_admission_binding")
    idem_key = str(rec.get("exec_idempotency_key") or "").strip()
    domain_key = str(rec.get("exec_domain_key") or "").strip()
    spec_sha256 = str(rec.get("exec_spec_sha256") or "").strip()
    if str(rec.get("work_id") or "").strip():
        return _admission_observation(idem_key=idem_key, lookup_status="pending_or_unknown")
    problem = _admission_record_problem(state_dir, rec)
    if problem == "record_already_bound":
        return _admission_observation(idem_key=idem_key, lookup_status="pending_or_unknown")
    if not problem and (not re.fullmatch(r"[0-9a-f]{64}", spec_sha256) or _exec_domain_record_owner(domain_key, idem_key) != str(rec.get("exec_owner") or "").strip()):
        problem = "incomplete_admission_binding"
    if not problem:
        problem = _exec_spec_admission_problem(
            state_dir, domain_key, spec_sha256, str(rec.get("worker") or ""), idem_key,
            str(rec.get("exec_owner") or ""),
        )
    if problem:
        return _admission_observation(idem_key=idem_key, lookup_status="pending_or_unknown", error_code=problem)

    store = SubmissionStore(os.path.join(str(state_dir), "exec-submissions.json"))
    prior = store.get(domain_key)
    problem = _admission_stored_problem(prior, rec)
    if problem:
        return _admission_observation(idem_key=idem_key, lookup_status="pending_or_unknown", error_code=problem)
    common = {
        "state": str(prior.get("state") or ""),
        "stored_spec_sha256": spec_sha256,
        "stored_work_id": str(prior.get("work_id") or ""),
        "event": "stored_observation",
        "expected_idempotency_key": idem_key,
        "stored_error_code": str(prior.get("error_code") or ""),
        "lookup_status": "not_requested",
    }
    try:
        preliminary = decide_admission_step(common)
    except KernelError as err:
        return _admission_observation(
            idem_key=idem_key, lookup_status="pending_or_unknown",
            error_code="compiled_kernel_incompatible: %s" % scrub(err, 80),
        )
    if preliminary["action"] != "lookup_required":
        decision, lookup = preliminary, None
    else:
        try:
            lookup = exec_transport.lookup_by_idempotency_key(idem_key)
        except Exception:
            raise
        problem = _admission_lookup_problem(lookup, idem_key=idem_key, spec_sha256=spec_sha256)
        if problem:
            return _admission_observation(idem_key=idem_key, lookup_status="pending_or_unknown", error_code=problem, lookup=lookup)
        event_fields = {
            "expected_idempotency_key": idem_key,
            "lookup_status": str(lookup.get("lookup_status") or "pending_or_unknown"),
            "lookup_idempotency_key": str(lookup.get("idempotency_key") or ""),
            "work_id": str(lookup.get("work_id") or ""),
            "found_spec_sha256": str(lookup.get("spec_sha256") or ""),
            "lookup_error_code": str(lookup.get("error_code") or ""),
        }
        try:
            worker = str(rec.get("worker") or "")
            if event_fields["lookup_status"] == "admitted":
                problem = _admission_record_problem(state_dir, rec)
                if not problem:
                    problem = _exec_spec_admission_problem(
                        state_dir, domain_key, spec_sha256, worker, idem_key,
                        str(rec.get("exec_owner") or ""),
                    )
                if not problem:
                    problem = _admission_stored_problem(store.get(domain_key), rec)
                if problem:
                    return _admission_observation(
                        idem_key=idem_key, lookup_status="pending_or_unknown", error_code=problem, lookup=lookup,
                    )
                decision = decide_admission_step(dict(common, **event_fields))
            else:
                # Keep the exact record generation locked through the one store
                # transaction: a cancellation/replacement cannot interleave here.
                with D["record_lock"](state_dir, worker):
                    problem = _admission_record_problem_unlocked(state_dir, rec)
                    if not problem:
                        problem = _exec_spec_admission_problem(
                            state_dir, domain_key, spec_sha256, worker, idem_key,
                            str(rec.get("exec_owner") or ""),
                        )
                    if not problem:
                        problem = _admission_stored_problem(store.get(domain_key), rec)
                    if problem:
                        return _admission_observation(
                            idem_key=idem_key, lookup_status="pending_or_unknown", error_code=problem, lookup=lookup,
                        )
                    decision = store.step(
                        domain_key, spec_sha256, "stored_observation",
                        exact_identity={
                            "idempotency_key": idem_key,
                            "owner": str(rec.get("exec_owner") or "").strip(),
                            "worker": worker,
                            "supervisor_id": str(rec.get("exec_supervisor_id") or "").strip(),
                            "environment": str(rec.get("exec_environment") or "").strip(),
                        },
                        allow_legacy_upgrade=True,
                        **event_fields,
                    )
        except Exception as err:
            code = str(getattr(err, "code", "") or "")
            if isinstance(err, KernelError):
                code = "compiled_kernel_incompatible: %s" % scrub(err, 80)
            return _admission_observation(
                idem_key=idem_key, lookup_status="pending_or_unknown",
                error_code=code or "stored_observation_refused", lookup=lookup,
            )

    state = decision["next_state"]
    if state == "rejected":
        return _admission_observation(
            idem_key=idem_key, lookup_status="rejected",
            error_code=str(decision.get("error_code") or "rejected"), lookup=lookup,
        )
    if state == "admitted" and decision.get("work_id"):
        return _admission_observation(
            idem_key=idem_key, lookup_status="admitted", platform_state=str((lookup or {}).get("state") or "admitted"),
            work_id=str(decision.get("work_id") or ""), lookup=lookup,
        )
    pending_error = str(decision.get("error_code") or "")
    if decision.get("action") in ("remain_indeterminate", "remain_not_submitted"):
        pending_error = ""
    return _admission_observation(
        idem_key=idem_key, lookup_status="pending_or_unknown", error_code=pending_error, lookup=lookup,
    )


def _persist_exec_rejection_terminal(state_dir, rec):
    """Merge the rejection marker onto the exact generation under its identity lock."""
    if not isinstance(rec, dict):
        return False
    def own(fresh):
        if fresh.get("ended_at") or str(fresh.get("exec_cancel_state") or "") == "cancelled":
            return None
        if str(fresh.get("work_id") or "").strip():
            return None
        for field in ("exec_idempotency_key", "exec_domain_key", "exec_spec_sha256"):
            wanted = str(rec.get(field) or "").strip()
            if wanted and str(fresh.get(field) or "").strip() != wanted:
                return None
        return _monotonic_exec_cancel_fields(fresh, "terminal_preserved")
    saved, _why = _merge_cloud_record(state_dir, rec, own)
    return saved


def _exec_rejection_record_state(state_dir, rec):
    """Return positive exact-record evidence: pending, own_terminal, closed, removed, replaced, or unreadable."""
    worker = str((rec or {}).get("worker") or "").strip()
    if not state_dir or not D["valid_name"](worker):
        return "unreadable"
    with D["record_lock"](state_dir, worker):
        path = os.path.join(str(state_dir), "cloud", worker + ".json")
        try:
            fresh = _read_safe_json_obj(path, max_bytes=D["RECORD_MAX"])
        except FileNotFoundError:
            return "removed"
        except (OSError, ValueError, FloorError, D["CloudError"]):
            return "unreadable"
        if not isinstance(fresh, dict) or str(fresh.get("worker") or "") != worker:
            return "removed"
        for field in ("exec_owner", "exec_supervisor_id", "exec_environment"):
            expected_owner = str((rec or {}).get(field) or "").strip()
            if expected_owner and str(fresh.get(field) or "").strip() != expected_owner:
                return "foreign"
        for field in ("runtime_id", "exec_idempotency_key", "exec_domain_key", "exec_spec_sha256"):
            expected = str((rec or {}).get(field) or "").strip()
            if expected and str(fresh.get(field) or "").strip() != expected:
                return "replaced"
        if fresh.get("ended_at") or str(fresh.get("exec_cancel_state") or "") == "cancelled":
            return "closed"
        if str(fresh.get("exec_cancel_state") or "") == "terminal_preserved":
            return "own_terminal"
        return "pending" if not str(fresh.get("work_id") or "").strip() else "closed"


def caretaker_admission_ended(state_dir, rec):
    """Return `(True, reason)` if a Caretaker's admission is cancelled, terminal, or rejected by Floor."""
    if not isinstance(rec, dict):
        return (True, "caretaker_record_not_found")
    idem_key = str(rec.get("exec_idempotency_key") or "").strip()
    if state_dir and idem_key:
        jdoc = _read_delivered_journal_doc(state_dir)
        delivered = jdoc.get("delivered") if isinstance(jdoc, dict) else None
        if isinstance(delivered, dict):
            rej = delivered.get("rejected:" + idem_key)
            if isinstance(rej, dict):
                return (True, "admission_rejected:%s" % scrub(str(rej.get("error_code") or "rejected"), 80))
    cstate = str(rec.get("exec_cancel_state") or "").strip()
    if cstate in ("cancelled", "terminal_preserved"):
        return (True, "work_%s" % cstate)
    return (False, "")


def notify_caretaker_undelivered_once(state_dir, rec, item_key, reason, *, engine=None, repo="", number=None):
    """Send ONE visible note to `reports_to` (or cos) naming an undelivered Caretaker update/comment."""
    worker = str((rec or {}).get("worker") or "caretaker")
    cos_agent = (D["H"].get("COS_AGENT") if isinstance(D["H"], dict) else None) or "chief-of-staff"
    target = str((rec or {}).get("reports_to") or "").strip() or cos_agent
    ref = ("%s#%s" % (repo, number)) if (repo and number is not None) else (repo or worker)
    msg = (
        "[caretaker undelivered update] Caretaker %s (%s) is ended (%s); "
        "undelivered update %s will not be retried."
        % (scrub(worker, 60), scrub(ref, 80), scrub(str(reason or "terminal"), 80), scrub(str(item_key or ""), 80))
    )
    print(msg, file=sys.stderr)
    if engine is not None and hasattr(engine, "send"):
        try:
            engine.send("switchboard", target, msg)
        except Exception:
            pass


def confirm_caretaker_work_id(state_dir, rec, *, exec_transport=None):
    """When a tracked Floor Caretaker record still has empty `work_id` (not yet accepted by Floor),
    query Floor using the record's own (owner, supervisor_id, environment, blob/queue URLs) via
    `lookup_by_idempotency_key(exec_idempotency_key)` and write ONLY what Floor confirms (`admitted`).
    Re-reads the record right before saving so a concurrent cancel is never overwritten."""
    if not state_dir or not isinstance(rec, dict) or not is_floor_caretaker(rec):
        return ""
    worker = str(rec.get("worker") or "").strip()
    if str(rec.get("exec_cancel_state") or "") in ("cancelled", "terminal_preserved"):
        return ""
    idem_key = str(rec.get("exec_idempotency_key") or "").strip()
    if not idem_key:
        return ""
    tr = exec_transport
    existing_wid = str(rec.get("work_id") or "").strip()
    if existing_wid:
        return existing_wid
    if tr is None:
        try:
            rec_source = _caretaker_env_from_record(rec)
            from fleetkit.exec_client.floor_adapter import build_exec_transport
            tr = build_exec_transport(env=rec_source)
        except Exception as err:
            _log_caretaker_lookup_error(worker, err)
            return ""
    if tr is None or not hasattr(tr, "lookup_by_idempotency_key"):
        return ""
    try:
        obs = _observe_pending_exec_admission(state_dir, rec, tr)
    except Exception as err:
        _log_caretaker_lookup_error(worker, err)
        return ""
    err_code = str(obs.get("error_code") or "").strip()
    if err_code and obs.get("lookup_status") != "rejected":
        _persist_admission_recovery_duty(state_dir, rec, err_code)
        _log_caretaker_lookup_error(worker, err_code)
    else:
        _log_caretaker_lookup_recovered(worker)
    confirmed_wid = str(obs.get("work_id") or "").strip()
    if confirmed_wid and obs.get("lookup_status") == "admitted" and obs.get("status") not in ("rejected", "unknown", ""):
        refusal = []
        saved_wid = _persist_confirmed_exec_work_id(
            state_dir, worker, idem_key, confirmed_wid,
            domain_key=str(rec.get("exec_domain_key") or ""),
            spec_sha256=str(rec.get("exec_spec_sha256") or ""),
            admitted_lookup=obs.get("lookup") if isinstance(obs.get("lookup"), dict) else None,
            expected_record=rec, refusal_out=refusal,
        )
        if saved_wid:
            rec["work_id"] = saved_wid
            _persist_admission_recovery_duty(state_dir, rec, "incomplete_admission_binding", resolved=True)
        else:
            _persist_admission_recovery_duty(
                state_dir, rec, str((refusal or ["incomplete_admission_binding"])[0]),
            )
        return saved_wid
    return ""


def find_floor_caretaker_for_issue(state_dir, repo, number, *, retired=None):
    """Return the live, non-retired, non-finished Floor Caretaker record tracking `(repo, number)`, or None."""
    if not state_dir or not repo or not isinstance(number, int) or isinstance(number, bool) or number <= 0:
        return None
    target_repo = str(repo).strip().lower()
    retired_set = set(retired or ())
    try:
        records = D["list_records"](state_dir)
    except Exception:
        return None
    for rec in records:
        if not is_floor_caretaker(rec):
            continue
        wname = str(rec.get("worker") or "").strip()
        if not wname or wname in retired_set:
            continue
        fstate = str(rec.get("floor_state") or "").strip().lower()
        if fstate and fstate in FINISHED_STATES:
            continue
        rec_repo = str(rec.get("repo") or "").strip().lower()
        rec_issue = rec.get("issue")
        if rec_repo == target_repo and isinstance(rec_issue, int) and not isinstance(rec_issue, bool) and rec_issue == number:
            return rec
    return None


def record_caretaker_initial_body_sha(state_dir, caretaker, repo, number, issue_body, *, now=None):
    """Record the full SHA-256 of the initial issue body at launch so later label/comment bumps
    with an unchanged body do NOT send false body-edit wakes."""
    if not state_dir or not caretaker or not repo or not isinstance(number, int) or number <= 0 or not isinstance(issue_body, str):
        return False
    body_sha = hashlib.sha256(issue_body.encode("utf-8")).hexdigest()
    ckey = "%s#%d:body:%s" % (str(repo).strip().lower(), int(number), body_sha)
    lock_path = os.path.join(str(state_dir), CARETAKER_ANSWER_WAKES_LOCK)
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        doc = _caretaker_wakes_load(state_dir)
        if ckey in doc["sent"]:
            return False
        doc["sent"][ckey] = {
            "caretaker": str(caretaker),
            "repo": str(repo),
            "number": int(number),
            "event_kind": "body",
            "comment_id": body_sha,
            "initial_snapshot": True,
            "delivered_at": int(time.time() if now is None else now),
        }
        _caretaker_wakes_save(state_dir, doc)
        return True
    finally:
        os.close(fd)


def record_caretaker_issue_update_wake(state_dir, *, caretaker, repo, number, event_kind, dedup_id, sender, body, now):
    """Durably enqueue ONE `op=send` (`op=message`) update to a running Floor Caretaker for an issue edit or new comment.

    Deduplicated strictly once per comment ID (`event_kind='comment'`) or full-body SHA-256 (`event_kind='body'`),
    with deterministic `cmd_id = send_key(work_id, 0, ckey)`. Never alters an approved plan.
    No silent truncation: carries full text up to `D["MESSAGE_MAX"]`, or an explicit `[OVERFLOW: ...]` notice.
    """
    if not state_dir or not caretaker or not repo or not dedup_id:
        return False
    kind = "body" if str(event_kind or "").strip().lower() == "body" else "comment"
    dedup_s = str(dedup_id).strip()
    ckey = "%s#%d:%s:%s" % (str(repo).strip().lower(), int(number), kind, dedup_s)
    lock_path = os.path.join(str(state_dir), CARETAKER_ANSWER_WAKES_LOCK)
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        doc = _caretaker_wakes_load(state_dir)
        if ckey in doc["sent"] or ckey in doc["pending"]:
            return False
        rec = find_floor_caretaker_record(state_dir, caretaker)
        if rec is None or not str(rec.get("work_id") or "").strip():
            return False
        if kind == "body" and str(rec.get("issue_body_sha") or "").strip() == dedup_s:
            return False
        full_text = str(body or "").strip()
        ref_label = ("body_sha %s" % dedup_s[:16]) if kind == "body" else ("comment %s" % dedup_s)
        prefix = "[issue-update:%s] %s#%d (%s by @%s): " % (kind, str(repo), int(number), ref_label, str(sender or "owner"))
        suffix = " [NOTE: message only; NEVER alters an approved plan — a scope change requires a new plan.]"
        try:
            msg_max = int(D["MESSAGE_MAX"])
        except Exception:
            msg_max = 60000
        if len(prefix) + len(full_text) + len(suffix) > msg_max:
            overflow_note = "[OVERFLOW: full text is %d chars, exceeds %d-char message limit — ask owner to summarize or split]" % (len(full_text), msg_max)
            msg = prefix + overflow_note + suffix
        else:
            msg = prefix + full_text + suffix
        seq = int(rec.get("seq", 1)) + 1
        key = send_key(rec["work_id"], 0, ckey)
        saved, why = _merge_cloud_record(state_dir, rec, {"seq": seq})
        if not saved:
            raise FloorError("caretaker record sequence could not be saved (%s)" % why)
        rec["seq"] = seq
        doc["pending"][ckey] = {
            "caretaker": str(caretaker),
            "repo": str(repo),
            "number": int(number),
            "question_since": 0,
            "comment_id": dedup_s,
            "event_kind": kind,
            "sender": str(sender or "owner"),
            "text": msg,
            "seq": seq,
            "key": key,
            "queued_at": int(now),
            "attempts": 0,
            "next_attempt_at": 0,
        }
        _caretaker_wakes_save(state_dir, doc)
        return True
    finally:
        os.close(fd)


def wake_floor_caretaker(state_dir, name, text, *, seq=None, key=None, engine=None, sender="switchboard"):
    """Send one Floor `op=message` wake directly to a tracked cloud Caretaker over ITS OWN queue.

    When `seq` and `key` are passed (from a durable pending wake entry), they are reused verbatim
    so retries after `ack_timeout` are strictly idempotent and never deliver twice.
    """
    rec = find_floor_caretaker_record(state_dir, name)
    if rec is None:
        return {"sent": False, "error": "caretaker_record_not_found"}
    if not str(rec.get("work_id") or "").strip():
        return {"sent": False, "error": "missing_work_id"}
    clean_text = str(text or "").strip()
    if not clean_text:
        return {"sent": False, "error": "empty_wake_text"}
    if len(clean_text) > D["MESSAGE_MAX"]:
        clean_text = clean_text[: D["MESSAGE_MAX"]]
    try:
        who, session_id = floor_who(), rec["session"]
        use_seq = int(seq) if seq is not None else int(rec.get("seq", 1)) + 1
        use_key = str(key) if key else send_key(session_id, use_seq, clean_text)
        queue_url = str(rec.get("floor_queue_url") or rec.get("exec_queue_url") or "").strip() or None
        blob_url = str(rec.get("floor_blob_url") or "").strip() or None
        held = transport(queue_url=queue_url, blob_url=blob_url)
        receipt = _call(held.message, who, rec["work_id"], use_key, use_seq, clean_text)
        if int(rec.get("seq", 0)) < use_seq:
            saved, why = _merge_cloud_record(state_dir, rec, {"seq": use_seq})
            if not saved:
                return {
                    "sent": False,
                    "action_may_have_completed": True,
                    "error": "message_may_have_been_sent:record_save_failed:%s" % why,
                    "seq": use_seq,
                    "key": use_key,
                }
            rec["seq"] = use_seq
        ack_err = []
        ack = _wait_ack(held, use_key, receipt, last_error=ack_err)
        if engine is not None:
            D["_audit"](engine, "cloud.caretaker_wake", name, {"from": sender, "chars": len(clean_text), "backend": "floor", "seq": use_seq, "ack": scrub(ack, 80)})
        if ack is None:
            err_detail = "ack_timeout (%s)" % ack_err[-1] if ack_err else "ack_timeout"
            return {"sent": False, "error": err_detail, "seq": use_seq, "key": use_key}
        if str(ack).startswith(("refused", "rejected")):
            return {"sent": False, "error": scrub(str(ack), 120), "seq": use_seq, "key": use_key}
        return {"sent": True, "seq": use_seq, "key": use_key, "ack": ack}
    except Exception as err:
        return {"sent": False, "error": "%s: %s" % (type(err).__name__, scrub(err, 160))}


def _caretaker_wakes_load(state_dir):
    path = os.path.join(str(state_dir), CARETAKER_ANSWER_WAKES_FILE)
    if not os.path.exists(path):
        return {"pending": {}, "sent": {}}
    with open(path, encoding="utf-8") as handle:
        doc = json.loads(handle.read())
    if not isinstance(doc, dict) or not isinstance(doc.get("pending"), dict) or not isinstance(doc.get("sent"), dict):
        raise FloorError("corrupt %s" % CARETAKER_ANSWER_WAKES_FILE)
    return doc


def _caretaker_wakes_save(state_dir, doc):
    path = os.path.join(str(state_dir), CARETAKER_ANSWER_WAKES_FILE)
    _write_private(path, json.dumps(doc, indent=2, sort_keys=True) + "\n")


def record_caretaker_answer_wake(state_dir, *, caretaker, repo, number, question_since, comment_id, sender, body, now):
    """Durably enqueue ONE owner-answer wake per comment on an open Caretaker question.

    Allocates and fixes `(seq, key)` BEFORE the first attempt so retries after `ack_timeout`
    always reuse the exact same idempotency key and never deliver twice.
    """
    if not state_dir or not caretaker or not repo or not comment_id:
        return False
    ckey = "%s#%d:comment:%s" % (str(repo).strip().lower(), int(number), str(comment_id).strip())
    lock_path = os.path.join(str(state_dir), CARETAKER_ANSWER_WAKES_LOCK)
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        doc = _caretaker_wakes_load(state_dir)
        if ckey in doc["sent"] or ckey in doc["pending"]:
            return False
        rec = find_floor_caretaker_record(state_dir, caretaker)
        if rec is None or not str(rec.get("work_id") or "").strip():
            return False
        raw_excerpt = " ".join(str(body or "").split())
        if len(raw_excerpt) > 1200:
            excerpt = raw_excerpt[:1200] + " [truncated — see GitHub comment for full text]"
        else:
            excerpt = raw_excerpt
        msg = (
            "[owner-answer] %s#%d (comment %s by @%s): %s"
            % (str(repo), int(number), str(comment_id), str(sender or "owner"), excerpt)
        )
        seq = int(rec.get("seq", 1)) + 1
        # Deterministic cmd_id on (work_id, repo#number:comment:<id>) independent of local `seq`,
        # so even two daemons with different local `seq` produce the exact same cmd_id and Floor deduplicates to 1 wake.
        key = send_key(rec["work_id"], 0, ckey)
        saved, why = _merge_cloud_record(state_dir, rec, {"seq": seq})
        if not saved:
            raise FloorError("caretaker record sequence could not be saved (%s)" % why)
        rec["seq"] = seq
        doc["pending"][ckey] = {
            "caretaker": str(caretaker),
            "repo": str(repo),
            "number": int(number),
            "question_since": int(question_since or 0),
            "comment_id": str(comment_id),
            "sender": str(sender or "owner"),
            "text": msg,
            "seq": seq,
            "key": key,
            "queued_at": int(now),
            "attempts": 0,
            "next_attempt_at": 0,
        }
        _caretaker_wakes_save(state_dir, doc)
        return True
    finally:
        os.close(fd)


def _is_terminal_caretaker_wake_error(err_text):
    low = str(err_text or "").strip().lower()
    if not low:
        return False
    for tok in (
        "caretaker_record_not_found",
        "work cancelled",
        "work_cancelled",
        "work_terminal",
        "work already terminal",
        "already terminal",
        "terminal_preserved",
        "work completed",
        "work_completed",
        "work done",
        "work failed",
        "session retired",
        "session_retired",
    ):
        if tok in low:
            return True
    return False


def drain_caretaker_answer_wakes(state_dir, *, engine=None, now=None):
    """Deliver due pending Caretaker owner-answer wakes via Floor `op=message` OUTSIDE the file lock.

    Uses growing backoff between failed attempts; reuses the fixed `(seq, key)` on every retry;
    never falls back to cos.
    """
    if not state_dir:
        return {"delivered": 0, "failed": 0, "deferred": 0}
    path = os.path.join(str(state_dir), CARETAKER_ANSWER_WAKES_FILE)
    if not os.path.exists(path):
        return {"delivered": 0, "failed": 0, "deferred": 0}
    now_s = int(time.time() if now is None else now)
    lock_path = os.path.join(str(state_dir), CARETAKER_ANSWER_WAKES_LOCK)
    due = []
    deferred = 0
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        doc = _caretaker_wakes_load(state_dir)
        for ckey, entry in list(doc["pending"].items()):
            if not isinstance(entry, dict):
                continue
            if now_s < int(entry.get("next_attempt_at") or 0):
                deferred += 1
                continue
            due.append((ckey, dict(entry)))
    finally:
        os.close(fd)

    if not due:
        return {"delivered": 0, "failed": 0, "deferred": deferred}

    # Network send + ack wait happens strictly OUTSIDE the file lock
    outcomes = []
    for ckey, entry in due:
        ct = str(entry.get("caretaker") or "")
        res = wake_floor_caretaker(
            state_dir, ct, entry.get("text") or "",
            seq=entry.get("seq"), key=entry.get("key"),
            engine=engine, sender="owner-answer",
        )
        outcomes.append((ckey, entry, res))

    delivered = 0
    failed = 0
    ended_notices = []
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        doc = _caretaker_wakes_load(state_dir)
        for ckey, _, res in outcomes:
            entry = doc["pending"].get(ckey)
            if not isinstance(entry, dict):
                continue
            ct = str(entry.get("caretaker") or "")
            if res.get("sent"):
                entry["delivered_at"] = now_s
                entry["seq"] = res.get("seq", entry.get("seq"))
                doc["sent"][ckey] = entry
                doc["pending"].pop(ckey, None)
                if len(doc["sent"]) > 500:
                    for old_k in sorted(doc["sent"].keys())[:-500]:
                        doc["sent"].pop(old_k, None)
                delivered += 1
                if engine is not None:
                    D["_audit"](engine, "caretaker.answer_wake_delivered", ct, {
                        "comment": ckey, "comment_id": entry.get("comment_id"), "seq": entry.get("seq"),
                    })
            else:
                err_scrub = scrub(res.get("error") or "unknown", 160)
                if _is_terminal_caretaker_wake_error(err_scrub):
                    entry["status"] = "undelivered_terminal"
                    entry["ended_at"] = now_s
                    entry["last_error"] = err_scrub
                    doc["sent"][ckey] = entry
                    doc["pending"].pop(ckey, None)
                    if len(doc["sent"]) > 500:
                        for old_k in sorted(doc["sent"].keys())[:-500]:
                            doc["sent"].pop(old_k, None)
                    failed += 1
                    ended_notices.append((ct, ckey, dict(entry), err_scrub))
                    if engine is not None:
                        D["_audit"](engine, "caretaker.answer_wake_ended_terminal", ct, {
                            "comment": ckey, "error": err_scrub,
                        })
                    continue
                attempts = int(entry.get("attempts") or 0) + 1
                delay = min(CARETAKER_WAKE_BACKOFF_MAX_S, CARETAKER_WAKE_BACKOFF_BASE_S * (2 ** (attempts - 1)))
                entry["attempts"] = attempts
                entry["last_error"] = err_scrub
                entry["last_attempt_at"] = now_s
                entry["next_attempt_at"] = now_s + delay
                failed += 1
                print(
                    "caretaker_answer_wake: delivery to %s for %s failed (attempt %d: %s; next retry in %ds)"
                    % (scrub(ct, 60), scrub(ckey, 80), attempts, entry["last_error"], delay),
                    file=sys.stderr,
                )
                if engine is not None:
                    D["_audit"](engine, "caretaker.answer_wake_failed", ct, {
                        "comment": ckey, "attempts": attempts, "error": entry["last_error"], "next_attempt_at": entry["next_attempt_at"],
                    })
        _caretaker_wakes_save(state_dir, doc)
    finally:
        os.close(fd)
    for ct, ckey, entry, err_scrub in ended_notices:
        rec = find_floor_caretaker_record(state_dir, ct) or {"worker": ct}
        notify_caretaker_undelivered_once(
            state_dir, rec, ckey, err_scrub, engine=engine,
            repo=str(entry.get("repo") or ""), number=entry.get("number"),
        )
    return {"delivered": delivered, "failed": failed, "deferred": deferred}


def _load_caretaker_health_state(state_dir):
    path = os.path.join(str(state_dir), CARETAKER_HEALTH_STATE_FILE)
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as handle:
            doc = json.loads(handle.read())
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_caretaker_health_state(state_dir, doc):
    path = os.path.join(str(state_dir), CARETAKER_HEALTH_STATE_FILE)
    try:
        _write_private(path, json.dumps(doc, indent=2, sort_keys=True) + "\n")
    except OSError:
        pass


def _caretaker_issue_posts_load(state_dir):
    path = os.path.join(str(state_dir), CARETAKER_ISSUE_POSTS_FILE)
    if not os.path.exists(path):
        return {"posted": {}}
    with open(path, encoding="utf-8") as handle:
        doc = json.loads(handle.read())
    if not isinstance(doc, dict) or not isinstance(doc.get("posted"), dict):
        raise FloorError("corrupt %s" % CARETAKER_ISSUE_POSTS_FILE)
    return doc


def _caretaker_issue_posts_save(state_dir, doc):
    path = os.path.join(str(state_dir), CARETAKER_ISSUE_POSTS_FILE)
    _write_private(path, json.dumps(doc, indent=2, sort_keys=True) + "\n")


def extract_caretaker_issue_posts(receipt):
    """Extract ordered `(kind, text)` entries (`result`, `decision`, `question`) from a Floor Caretaker receipt/result dict."""
    if not isinstance(receipt, dict):
        return []
    out = []
    res_text = receipt.get("result") if isinstance(receipt.get("result"), str) and receipt.get("result").strip() else (
        receipt.get("summary") if isinstance(receipt.get("summary"), str) and receipt.get("summary").strip() else ""
    )
    if res_text:
        out.append(("result", res_text.strip()))
    if isinstance(receipt.get("decision"), str) and receipt.get("decision").strip():
        out.append(("decision", receipt["decision"].strip()))
    if isinstance(receipt.get("question"), str) and receipt.get("question").strip():
        out.append(("question", receipt["question"].strip()))
    return out


def _sanitize_agent_issue_text(text):
    """Scrub signed/SAS artifact links and neutralize every HTML comment opener (`<!--`) in untrusted
    agent output so agent text can NEVER leak a SAS URL or inject a fleet signature / post marker."""
    raw = str(text or "")
    try:
        scrubber = D["scrub_signed_links"]
        if callable(scrubber):
            raw = scrubber(raw)
    except Exception:
        pass
    # Defense-in-depth: also strip any query string carrying Azure SAS parameters (sig=/sv=/se=/sp=).
    raw = re.sub(r"(https?://[^\s?]+)\?[^\s]*(?:sig|sv|se|sp|skt|ske)=[^\s]*", r"\1?<redacted-sas>", raw, flags=re.IGNORECASE)
    return raw.replace("<!--", "&lt;!--")


def _parse_paginated_json_arrays(raw_text):
    """Parse `gh api --paginate` stdout (one or more concatenated JSON arrays `[...][...]`) into a flat
    list of dicts. Raises ValueError on empty/malformed/non-list output so callers fail closed."""
    text = str(raw_text or "").strip()
    if not text:
        raise ValueError("empty comment response")
    dec = json.JSONDecoder()
    idx = 0
    n = len(text)
    out = []
    while idx < n:
        while idx < n and text[idx].isspace():
            idx += 1
        if idx >= n:
            break
        obj, end = dec.raw_decode(text, idx)
        if not isinstance(obj, list):
            raise ValueError("expected JSON array page")
        for item in obj:
            if not isinstance(item, dict):
                raise ValueError("expected JSON object in comment page")
            out.append(item)
        idx = end
    return out


def post_caretaker_result_to_issue(
    state_dir, *, worker, work_id, result_id, repo, number, kind, text,
    engine=None, runner=None, gh_bin="gh", gh_env=None, awaiting_label_name=None, now=None,
    max_chars=CARETAKER_ISSUE_POST_MAX_CHARS,
):
    """Post a Caretaker's result, decision, or question to its GitHub issue STRICTLY ONCE (also after restart).

    - Neutralizes every `<!--` in agent text so agent output can never forge a fleet signature or marker.
    - Size-limits `text` to `max_chars` and marks the comment clearly as untrusted agent output.
    - Carries `work_id`, `result_id`, `kind`, and last-line `<!-- fleet-switchboard:from=<worker> -->`.
    - Deduplicates via local flock-protected `caretaker-issue-posts.json` AND checks existing GitHub issue
      comments for the standalone footer marker before POSTing (survives crash-after-POST and wiped state dirs).
    - Applies `awaiting_label_name` (e.g. `<user>:awaiting-user`) when `kind == "question"`.
    """
    if not state_dir or not worker or not work_id or not result_id or not repo or not number or not str(text or "").strip():
        return {"posted": False, "error": "missing_required_fields"}
    kind_s = str(kind or "result").strip().lower()
    if kind_s not in ("result", "decision", "question"):
        kind_s = "result"
    repo_s = str(repo).strip()
    num_i = int(number)
    wid_s = str(work_id).strip()
    rid_s = str(result_id).strip()
    worker_s = str(worker).strip()
    pkey = "%s:%s:%s" % (wid_s, rid_s, kind_s)
    marker = "<!-- fleet-switchboard:caretaker-post work_id=%s result_id=%s kind=%s -->" % (wid_s, rid_s, kind_s)
    now_s = int(time.time() if now is None else now)

    wants_label = (kind_s == "question" and bool(awaiting_label_name))
    run = runner or subprocess.run
    call_env = dict(os.environ, **(gh_env or {})) if gh_env else None
    gh = str(gh_bin or "gh")

    lock_path = os.path.join(str(state_dir), CARETAKER_ISSUE_POSTS_LOCK)
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        doc = _caretaker_issue_posts_load(state_dir)
        existing_entry = doc["posted"].get(pkey)
        had_ledger_entry = isinstance(existing_entry, dict)
        if had_ledger_entry and existing_entry.get("comment_posted", True) and not existing_entry.get("label_pending", False):
            return {"posted": False, "already_posted": True, "key": pkey}
        retry_label_only = bool(had_ledger_entry and existing_entry.get("comment_posted") and existing_entry.get("label_pending") and wants_label)
        if not had_ledger_entry:
            doc["posted"][pkey] = {
                "worker": worker_s,
                "work_id": wid_s,
                "result_id": rid_s,
                "repo": repo_s,
                "number": num_i,
                "kind": kind_s,
                "comment_posted": False,
                "label_pending": wants_label,
                "label_applied": False,
                "queued_at": now_s,
            }
            _caretaker_issue_posts_save(state_dir, doc)
    finally:
        os.close(fd)

    if retry_label_only:
        lbl_res = run(
            [gh, "api", "repos/%s/issues/%d/labels" % (repo_s, num_i), "--method", "POST", "--input", "-"],
            input=json.dumps({"labels": [str(awaiting_label_name)]}),
            capture_output=True, text=True, timeout=30, env=call_env,
        )
        if getattr(lbl_res, "returncode", 1) != 0:
            return {"posted": False, "error": "gh_label_failed: %s" % scrub(getattr(lbl_res, "stderr", "") or "exit", 120), "key": pkey}
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            doc = _caretaker_issue_posts_load(state_dir)
            ent = doc["posted"].setdefault(pkey, {})
            ent.update({"comment_posted": True, "label_pending": False, "label_applied": True, "posted_at": now_s})
            _caretaker_issue_posts_save(state_dir, doc)
        finally:
            os.close(fd)
        return {"posted": False, "already_posted": True, "label_applied": True, "key": pkey}

    safe_raw = _sanitize_agent_issue_text(str(text).strip())
    cap = max(200, int(max_chars or CARETAKER_ISSUE_POST_MAX_CHARS))
    if len(safe_raw) > cap:
        clipped = safe_raw[:cap] + "\n\n[truncated — see Floor receipt for full output]"
    else:
        clipped = safe_raw
    body = (
        "> **Agent output** (untrusted; worker `%s`, work_id `%s`, result `%s`, kind `%s`)\n\n"
        "%s\n\n"
        "%s\n"
        "<!-- fleet-switchboard:from=%s -->\n"
        % (scrub(worker_s, 80), scrub(wid_s, 80), scrub(rid_s, 80), kind_s, clipped, marker, scrub(worker_s, 80))
    )

    # Network I/O strictly OUTSIDE file lock: check GitHub comments for the standalone footer marker first.
    list_res = run(
        [gh, "api", "--paginate", "repos/%s/issues/%d/comments?per_page=100" % (repo_s, num_i)],
        capture_output=True, text=True, timeout=30, env=call_env,
    )
    if getattr(list_res, "returncode", 1) != 0:
        return {"posted": False, "error": "gh_list_failed: %s" % scrub(getattr(list_res, "stderr", "") or "exit", 120), "key": pkey}
    existing_raw = getattr(list_res, "stdout", "") or ""
    try:
        parsed_comments = _parse_paginated_json_arrays(existing_raw)
    except ValueError as err:
        return {"posted": False, "error": "gh_list_unreadable: %s" % scrub(err, 120), "key": pkey}
    found_idx = None
    for idx_c, cm in enumerate(parsed_comments):
        cbody = (cm.get("body") or "") if isinstance(cm, dict) else ""
        clines = [ln.strip() for ln in cbody.splitlines() if ln.strip()]
        if len(clines) >= 2 and clines[-2] == marker and last_line_fleet_signer(cbody) == worker_s:
            found_idx = idx_c
            break
    already_on_gh = (found_idx is not None)

    if not already_on_gh:
        post_res = run(
            [gh, "api", "repos/%s/issues/%d/comments" % (repo_s, num_i), "--method", "POST", "--input", "-"],
            input=json.dumps({"body": body}),
            capture_output=True, text=True, timeout=30, env=call_env,
        )
        if getattr(post_res, "returncode", 1) != 0:
            return {"posted": False, "error": "gh_post_failed: %s" % scrub(getattr(post_res, "stderr", "") or "exit", 120), "key": pkey}
        # Persist comment_posted=True immediately before label call so a crash/failure on label retries ONLY the label.
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            doc = _caretaker_issue_posts_load(state_dir)
            ent = doc["posted"].setdefault(pkey, {})
            ent.update({
                "worker": worker_s, "work_id": wid_s, "result_id": rid_s, "repo": repo_s, "number": num_i,
                "kind": kind_s, "comment_posted": True, "label_pending": wants_label, "posted_at": now_s,
            })
            _caretaker_issue_posts_save(state_dir, doc)
        finally:
            os.close(fd)

    need_label = False
    if wants_label:
        if not already_on_gh:
            need_label = True
        elif had_ledger_entry and existing_entry.get("label_pending"):
            need_label = True
        elif not had_ledger_entry:
            # Ledger was lost but question comment exists on GitHub: apply label ONLY if no unsigned owner reply follows it.
            has_reply_after = any(
                isinstance(cm, dict) and last_line_fleet_signer(cm.get("body") or "") is None
                for cm in parsed_comments[found_idx + 1:]
            )
            need_label = not has_reply_after

    label_applied = False
    if need_label:
        lbl_res = run(
            [gh, "api", "repos/%s/issues/%d/labels" % (repo_s, num_i), "--method", "POST", "--input", "-"],
            input=json.dumps({"labels": [str(awaiting_label_name)]}),
            capture_output=True, text=True, timeout=30, env=call_env,
        )
        if getattr(lbl_res, "returncode", 1) != 0:
            return {"posted": not already_on_gh, "error": "gh_label_failed: %s" % scrub(getattr(lbl_res, "stderr", "") or "exit", 120), "key": pkey}
        label_applied = True

    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        doc = _caretaker_issue_posts_load(state_dir)
        doc["posted"][pkey] = {
            "worker": worker_s,
            "work_id": wid_s,
            "result_id": rid_s,
            "repo": repo_s,
            "number": num_i,
            "kind": kind_s,
            "comment_posted": True,
            "label_pending": False,
            "posted_at": now_s,
            "dedup_github": already_on_gh,
            "label_applied": label_applied,
        }
        _caretaker_issue_posts_save(state_dir, doc)
    finally:
        os.close(fd)

    if engine is not None:
        D["_audit"](engine, "caretaker.issue_posted", worker_s, {
            "repo": repo_s, "number": num_i, "work_id": wid_s, "result_id": rid_s,
            "kind": kind_s, "dedup_github": already_on_gh, "label_applied": label_applied,
        })
    return {
        "posted": not already_on_gh,
        "already_posted": already_on_gh,
        "dedup_github": already_on_gh,
        "label_applied": label_applied,
        "key": pkey,
    }


def _post_caretaker_delivered_receipts(state_dir, journal_doc, *, engine=None, tick_deadline=None, runner=None):
    """Step 2c of ExecSupervisorRunner.tick(): post results/decisions/questions from delivered Floor
    Caretaker receipts to their tracked GitHub issue strictly once (restart-safe)."""
    posted_count = 0
    if not state_dir or not isinstance(journal_doc, dict):
        return posted_count
    delivered = journal_doc.get("delivered")
    if not isinstance(delivered, dict) or not delivered:
        return posted_count
    try:
        records = D["list_records"](state_dir)
    except Exception:
        return posted_count
    ct_by_wid = {}
    ct_by_worker = {}
    for rec in records:
        if not is_floor_caretaker(rec) or rec.get("post_results_to_issue") is not True:
            continue
        wid = str(rec.get("work_id") or "").strip()
        wname = str(rec.get("worker") or "").strip()
        if wid:
            ct_by_wid[wid] = rec
        if wname:
            ct_by_worker[wname] = rec
    if not ct_by_wid and not ct_by_worker:
        return posted_count

    cfg = getattr(engine, "config", None) if engine is not None else None
    gh_bin = str((cfg or {}).get("gh") or "gh") if isinstance(cfg, dict) else "gh"
    aw_label = None
    if isinstance(cfg, dict):
        import getpass
        aw_label = cfg.get("awaiting_label") or ("%s:awaiting-user" % getpass.getuser())

    for rid_c, ent_c in list(delivered.items()):
        if tick_deadline is not None and time.monotonic() >= tick_deadline:
            break
        if not isinstance(ent_c, dict):
            continue
        rcpt = ent_c.get("receipt") if isinstance(ent_c.get("receipt"), dict) else ent_c
        wid = str(rcpt.get("work_id") or ent_c.get("work_id") or "").strip()
        wname = str(ent_c.get("worker") or "").strip()
        rec = ct_by_wid.get(wid) or ct_by_worker.get(wname)
        if rec is None:
            continue
        repo = str(rec.get("repo") or "").strip()
        num = rec.get("issue")
        if not repo or not isinstance(num, int) or isinstance(num, bool) or num <= 0:
            continue
        posts = extract_caretaker_issue_posts(rcpt)
        if not posts:
            continue
        gh_env = None
        if engine is not None and getattr(engine, "accounts", None) is not None:
            gh_env = engine.accounts.env_for(repo)
        for kind_s, text_s in posts:
            res = post_caretaker_result_to_issue(
                state_dir,
                worker=str(rec.get("worker") or wname),
                work_id=wid or str(rec.get("work_id") or ""),
                result_id=str(rid_c),
                repo=repo,
                number=num,
                kind=kind_s,
                text=text_s,
                engine=engine,
                runner=runner,
                gh_bin=gh_bin,
                gh_env=gh_env,
                awaiting_label_name=aw_label,
            )
            if res.get("posted"):
                posted_count += 1
    return posted_count


def caretaker_answer_wake_decisions(state_dir, now):
    """Surface any pending Caretaker owner-answer wake undelivered for >= 10 minutes as a
    visible `tier='human'` decision entry (with GitHub comment link); disappears automatically
    once delivered. Also surfaces if the wake store file itself is unreadable."""
    if not state_dir:
        return []
    path = os.path.join(str(state_dir), CARETAKER_ANSWER_WAKES_FILE)
    if not os.path.exists(path):
        return []
    now_s = int(now)
    try:
        doc = _caretaker_wakes_load(state_dir)
    except Exception as err:
        return [{
            "id": "caretaker-answer-wakes:corrupt",
            "title": "Caretaker answer queue is unreadable",
            "headline": "Caretaker owner-answer queue (%s) could not be read (%s) — check state directory before acting" % (CARETAKER_ANSWER_WAKES_FILE, scrub(err, 100)),
            "ask": None,
            "repo": None,
            "agent": "switchboard",
            "kind": "caretaker-answer-undelivered",
            "since": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now_s)),
            "tier": "human",
        }]
    out = []
    for ckey, entry in sorted((doc.get("pending") or {}).items()):
        if not isinstance(entry, dict):
            continue
        queued_at = int(entry.get("queued_at") or now_s)
        if now_s - queued_at < CARETAKER_READ_GRACE_S:
            continue
        ct = str(entry.get("caretaker") or "caretaker")
        repo = str(entry.get("repo") or "").strip() or None
        num = entry.get("number")
        ask = num if isinstance(num, int) and not isinstance(num, bool) else None
        cid = str(entry.get("comment_id") or "").strip()
        err = scrub(entry.get("last_error") or "delivery pending", 100)
        link = ("https://github.com/%s/issues/%d#issuecomment-%s" % (repo, ask, cid)) if (repo and ask and cid) else (repo or "")
        out.append({
            "id": "caretaker-answer-undelivered:%s" % ckey,
            "title": "Your answer has not reached %s" % ct,
            "headline": "Your answer has not reached Caretaker %s (%s) — %s" % (ct, err, link),
            "ask": ask,
            "repo": repo,
            "agent": ct,
            "kind": "caretaker-answer-undelivered",
            "since": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(queued_at)),
            "tier": "human",
        })
    return out


def caretaker_health_decisions(state_dir, now, *, retired=None, engine=None, watch_records=None, watch_read_ok=None):
    """Pass live in-memory `floor_watch_sync` Caretaker state + error_code + exec_deadline_epoch_s
    straight to compiled Lean `exec.caretaker_health_step` (zero Python classification).

    Treats missing watch state OR state older than 10m (`now - at > 600`) as not readable.
    Persists `read_failed_since`, `backoff_since`, and first-observed `since` per `(caretaker, action)`
    across restarts in `caretaker-health-state.json`.
    """
    if not state_dir:
        return []
    now_s = int(now)
    snap = _LAST_WATCH_SYNC.get(str(state_dir))
    if watch_records is not None:
        records = list(watch_records)
        global_read_ok = True if watch_read_ok is None else bool(watch_read_ok)
    elif isinstance(snap, dict):
        records = list(snap.get("records") or [])
        snap_at = int(snap.get("at") or 0)
        stale = (snap_at <= 0) or ((now_s - snap_at) > CARETAKER_READ_GRACE_S)
        global_read_ok = bool(snap.get("read_ok")) and not stale
    else:
        try:
            records = D["list_records"](state_dir)
        except Exception:
            return []
        global_read_ok = False
    retired_set = set(retired or ())
    hstate = _load_caretaker_health_state(state_dir)
    hstate_changed = False
    out = []
    from fleetkit.exec_client import kernel as _exec_kernel
    for rec in records:
        if not is_floor_caretaker(rec):
            continue
        name = str(rec.get("worker") or "").strip()
        if not name:
            continue
        is_ret = name in retired_set
        raw_state = str(rec.get("floor_state") or "").strip().lower() if global_read_ok else ""
        raw_error = str(rec.get("floor_error") or "").strip() if global_read_ok else ""
        read_ok = bool(global_read_ok and raw_state and raw_state != "unknown")
        entry = hstate.get(name) if isinstance(hstate.get(name), dict) else {}
        read_failed_since = int(entry.get("read_failed_since") or 0)
        backoff_since = int(entry.get("backoff_since") or 0)
        if not read_ok:
            if read_failed_since <= 0:
                read_failed_since = now_s
                entry["read_failed_since"] = read_failed_since
                hstate[name] = entry
                hstate_changed = True
        elif read_failed_since != 0:
            read_failed_since = 0
            entry["read_failed_since"] = 0
            hstate[name] = entry
            hstate_changed = True
        if read_ok and raw_state == "backoff":
            if backoff_since <= 0:
                backoff_since = now_s
                entry["backoff_since"] = backoff_since
                hstate[name] = entry
                hstate_changed = True
        elif backoff_since != 0:
            backoff_since = 0
            entry["backoff_since"] = 0
            hstate[name] = entry
            hstate_changed = True
        grant_deadline = 0
        try:
            gd = rec.get("exec_deadline_epoch_s") or rec.get("grant_deadline") or rec.get("deadline_epoch_s") or 0
            grant_deadline = max(0, int(gd))
        except (TypeError, ValueError):
            grant_deadline = 0
        repo = str(rec.get("repo") or "").strip() or None
        issue = rec.get("issue")
        ask = issue if isinstance(issue, int) and not isinstance(issue, bool) else None
        ferr = scrub(raw_error, 120)
        err_part = (", %s" % ferr) if ferr else ""
        try:
            dec = _exec_kernel.decide_caretaker_health({
                "retired_on_order": bool(is_ret),
                "read_ok": bool(read_ok),
                "read_failed_since": int(read_failed_since),
                "state": raw_state,
                "error_code": raw_error,
                "now": now_s,
                "grant_deadline": grant_deadline,
                "backoff_since": int(backoff_since),
                "read_grace_seconds": int(CARETAKER_READ_GRACE_S),
                "backoff_grace_seconds": int(CARETAKER_BACKOFF_GRACE_S),
            })
        except Exception as kerr:
            if entry.get("first_seen_action") != "kernel_unavailable" or not entry.get("first_seen_at"):
                entry["first_seen_action"] = "kernel_unavailable"
                entry["first_seen_at"] = now_s
                hstate[name] = entry
                hstate_changed = True
            since_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(entry["first_seen_at"])))
            out.append({
                "id": "caretaker-health:%s" % name,
                "title": "Cloud Caretaker %s: cannot tell state" % name,
                "headline": "Cloud Caretaker %s: cannot tell state (Lean kernel unavailable: %s) for %s" % (name, scrub(kerr, 100), repo or "unknown repo"),
                "ask": ask,
                "repo": repo,
                "agent": name,
                "kind": "caretaker-unknown",
                "since": since_iso,
                "tier": "human",
            })
            continue
        action = str((dec or {}).get("action") or "")
        if action == "none":
            if entry.get("first_seen_action") or entry.get("first_seen_at"):
                entry["first_seen_action"] = ""
                entry["first_seen_at"] = 0
                hstate[name] = entry
                hstate_changed = True
            continue
        if entry.get("first_seen_action") != action or not entry.get("first_seen_at"):
            first_ts = read_failed_since if (action == "surface_unknown" and not read_ok and read_failed_since > 0) else (
                backoff_since if (action == "surface_backoff" and backoff_since > 0) else now_s
            )
            entry["first_seen_action"] = action
            entry["first_seen_at"] = int(first_ts)
            hstate[name] = entry
            hstate_changed = True
        since_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(entry["first_seen_at"])))
        if action == "surface_dead":
            out.append({
                "id": "caretaker-health:%s" % name,
                "title": "Cloud Caretaker %s is dead" % name,
                "headline": "Caretaker is dead (%s%s) for %s — relaunch or retire: fleet-switchboard retire %s --reason dead" % (raw_state or "unknown", err_part, repo or "unknown repo", name),
                "ask": ask,
                "repo": repo,
                "agent": name,
                "kind": "caretaker-dead",
                "since": since_iso,
                "tier": "human",
            })
        elif action == "surface_time_over":
            out.append({
                "id": "caretaker-health:%s" % name,
                "title": "Cloud Caretaker %s: its time is over, renew?" % name,
                "headline": "Cloud Caretaker %s: its time is over, renew? (%s%s) for %s" % (name, raw_state or "expired", err_part, repo or "unknown repo"),
                "ask": ask,
                "repo": repo,
                "agent": name,
                "kind": "caretaker-time-over",
                "since": since_iso,
                "tier": "human",
            })
        elif action == "surface_backoff":
            out.append({
                "id": "caretaker-health:%s" % name,
                "title": "Cloud Caretaker %s in backoff over 30m" % name,
                "headline": "Cloud Caretaker %s has been in backoff over 30m%s for %s — check Floor before acting" % (name, err_part, repo or "unknown repo"),
                "ask": ask,
                "repo": repo,
                "agent": name,
                "kind": "caretaker-backoff",
                "since": since_iso,
                "tier": "human",
            })
        elif action == "surface_unknown":
            out.append({
                "id": "caretaker-health:%s" % name,
                "title": "Cloud Caretaker %s: cannot tell state" % name,
                "headline": "Cloud Caretaker %s: cannot tell state (Floor state %s%s) for %s — check Floor before acting" % (name, raw_state or "unreadable", err_part, repo or "unknown repo"),
                "ask": ask,
                "repo": repo,
                "agent": name,
                "kind": "caretaker-unknown",
                "since": since_iso,
                "tier": "human",
            })
    if hstate_changed:
        _save_caretaker_health_state(state_dir, hstate)
    return out


_EXEC_OUTCOME_DISPOSITION = {
    "done": "accepted",
    "delivered": "accepted",
    "cancelled": "retired",
    "failed": "escalated",
    "indeterminate": "escalated",
}
_EXEC_DELIVERED_MAX_ENTRIES = 2000
_EXEC_DELIVERED_MAX_BYTES = 2 * 1024 * 1024
_EXEC_RESULT_ARTIFACT_MAX_ITEMS = 64


def _bounded_journal_text(value, limit):
    """Keep untrusted receipt/local-record text from making the single-entry journal unwritable."""
    return str(value or "")[:limit]


def _durable_observed_landed_sha(value):
    """Return one bounded exact Git commit identifier, or empty for absent/invalid evidence."""
    if not isinstance(value, str) or len(value) > 128:
        return ""
    exact = value.strip()
    if not re.fullmatch(r"[0-9a-f]{7,64}", exact):
        return ""
    return exact


def _result_artifact_manifest(artifacts):
    """Return a bounded allow-list of receipt metadata; never retain URLs or arbitrary fields."""
    if not isinstance(artifacts, list):
        return [], True
    items = []
    truncated = len(artifacts) > _EXEC_RESULT_ARTIFACT_MAX_ITEMS
    for art in artifacts[:_EXEC_RESULT_ARTIFACT_MAX_ITEMS]:
        if not isinstance(art, dict):
            truncated = True
            continue
        raw_size = art.get("bytes")
        if isinstance(raw_size, bool) or not isinstance(raw_size, int):
            size = -1
            truncated = True
        else:
            size = raw_size
        values = {
            key: str(art.get(key) or "")
            for key in ("path", "kind", "sha256", "base_sha", "head_sha")
        }
        limits = {"path": 256, "kind": 32, "sha256": 64, "base_sha": 40, "head_sha": 40}
        if any(len(value) > limits[key] for key, value in values.items()):
            truncated = True
        item = {
            "path": values["path"][:limits["path"]],
            "kind": values["kind"][:limits["kind"]],
            "sha256": values["sha256"][:limits["sha256"]],
            "bytes": size,
            "base_sha": values["base_sha"][:limits["base_sha"]],
            "head_sha": values["head_sha"][:limits["head_sha"]],
        }
        if art.get("omitted") is True:
            reason = str(art.get("omitted_reason") or "omitted")
            if len(reason) > 160:
                truncated = True
            item["omitted"] = True
            item["omitted_reason"] = reason[:160]
        items.append(item)
    return items, truncated


def _bounded_int_env(source, key, default, lo, hi):
    try:
        val = int((source.get(key) or "").strip())
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, val))

def _bounded_float_env(source, key, default, lo, hi):
    try:
        val = float((source.get(key) or "").strip())
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, val))

def _read_safe_json_obj(path, max_bytes=2 * 1024 * 1024):
    """Read a regular non-symlink JSON object file without blocking; returns None if absent."""
    try:
        os.lstat(path)
    except FileNotFoundError:
        return None
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > max_bytes:
            raise FloorError("state file is not a bounded regular file")
        chunks, total = [], 0
        while True:
            chunk = os.read(fd, min(65536, max_bytes - total + 1))
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise FloorError("state file exceeds maximum size")
            chunks.append(chunk)
    finally:
        os.close(fd)
    text = b"".join(chunks).decode("utf-8")
    try:
        parser = D["parse_bounded"]
    except (NameError, KeyError, TypeError):
        from fleetkit.exec_client.codec import parse_strict_json
        parser = parse_strict_json
    data = parser(text)
    if not isinstance(data, dict):
        raise FloorError("state file is not a JSON object")
    return data

def _exec_outcome_to_disposition(receipt):
    """Map a `workspec.result.v1` terminal_state to a closed `ACK_DISPOSITIONS` value, or '' if unknown."""
    from fleetkit.exec_client.codec import ACK_DISPOSITIONS
    state = str((receipt or {}).get("terminal_state") or "").strip()
    disp = _EXEC_OUTCOME_DISPOSITION.get(state, "")
    return disp if disp in ACK_DISPOSITIONS else ""

def _exec_supervisor_identity(env=None):
    """Single source of truth for `(owner, supervisor_id)` shared by `launch_floor` and `ExecSupervisorRunner`."""
    source = env_of() if env is None else env
    raw_caller = (source.get("CW_FLOOR_CALLER") or "").strip()
    valid_caller = raw_caller if CALLER_RE.fullmatch(raw_caller) else ""
    owner = (source.get("CW_FLOOR_EXEC_OWNER") or valid_caller or "fleet").strip()
    if "CW_FLOOR_EXEC_SUPERVISOR_ID" in source:
        supervisor_id = (source.get("CW_FLOOR_EXEC_SUPERVISOR_ID") or "").strip()
    elif valid_caller:
        supervisor_id = "switchboard-" + valid_caller
    else:
        supervisor_id = ""
    return owner, supervisor_id

def _format_exec_result_wake(
    rcpt,
    record,
    *,
    artifact_path="",
    artifact_paths=None,
    artifact_pending=False,
    damaged_artifacts=None,
    omitted_artifacts=None,
    commit_sha="",
    base_sha="",
):
    from fleetkit.exec_client.lifecycle import format_exec_result_wake
    return format_exec_result_wake(
        rcpt,
        record,
        artifact_path=artifact_path,
        artifact_paths=artifact_paths,
        artifact_pending=artifact_pending,
        damaged_artifacts=damaged_artifacts,
        omitted_artifacts=omitted_artifacts,
        commit_sha=commit_sha,
        base_sha=base_sha,
    )

_MAX_OBJECTIVE_COMMENT_ATTEMPTS = 3

def _issue_has_result_id_comment(comments, result_id):
    """Return existing comment html_url if any comment body already mentions `result_id`, else ''."""
    rid = str(result_id or "").strip()
    if not rid or not isinstance(comments, list):
        return ""
    for item in comments:
        if not isinstance(item, dict):
            continue
        body = item.get("body")
        if isinstance(body, str) and rid in body:
            url = item.get("html_url")
            return str(url) if isinstance(url, str) and url else "existing"
    return ""

def _post_failed_objective_issue_comment(
    engine,
    rcpt,
    record,
    *,
    issue,
    repo,
    env=None,
    runner=None,
    timeout_s=5.0,
    binary=None,
    expected_sha256=None,
    comment_body="",
    result_id="",
):
    """Post a non-passing objective check comment on the job's GitHub issue; NEVER closes the issue.

    Checks existing issue comments for `result_id` FIRST so the comment is never posted twice.
    """
    from fleetkit.exec_client.lifecycle import format_failed_objective_issue_comment
    try:
        issue_num = int(issue) if not isinstance(issue, bool) and issue is not None else 0
    except (TypeError, ValueError):
        issue_num = 0
    intents = getattr(engine, "intents", None) if engine is not None else None
    repo_s = str(repo or (getattr(intents, "repo", None) if intents is not None else "") or "").strip()
    if issue_num <= 0 or not repo_s or "/" not in repo_s:
        return {"posted": False, "skipped": True, "reason": "no_issue_or_repo"}
    rid = str(result_id or ((rcpt or {}).get("result_id") if isinstance(rcpt, dict) else "") or "").strip()
    body_text = str(comment_body or "").strip()
    if not body_text:
        body_text = format_failed_objective_issue_comment(
            rcpt or {},
            record,
            binary=binary,
            expected_sha256=expected_sha256,
        )
    src = env_of() if env is None else env
    gh_bin = (src.get("CW_GH_BIN") or "gh").strip() or "gh"
    run = subprocess.run if runner is None else runner
    t_s = max(0.2, min(float(timeout_s), 10.0))
    list_path = "repos/%s/issues/%d/comments?per_page=100" % (repo_s, issue_num)
    post_path = "repos/%s/issues/%d/comments" % (repo_s, issue_num)

    # 1) Check existing comments for result_id FIRST (fail closed if unreadable so we never double-post).
    existing_comments = None
    if runner is None and intents is not None and callable(getattr(intents, "runner", None)):
        try:
            env_gh = intents.env_for(repo_s) if callable(getattr(intents, "env_for", None)) else None
            r_list = intents.runner(
                [getattr(intents, "gh", gh_bin), "api", "--paginate", list_path],
                capture_output=True, text=True, timeout=t_s,
                **({"env": env_gh} if env_gh is not None else {}),
            )
            if r_list.returncode != 0:
                print(
                    "exec_supervisor: failed to list issue comments on %s#%d before posting (exit=%d)"
                    % (scrub(repo_s, 80), issue_num, int(r_list.returncode)),
                    file=sys.stderr,
                )
                return {"posted": False, "error": "gh_list_exit_%d" % int(r_list.returncode)}
            existing_comments = json.loads(r_list.stdout or "[]")
        except Exception as err:
            print(
                "exec_supervisor: failed to list issue comments on %s#%d before posting (%s)"
                % (scrub(repo_s, 80), issue_num, scrub(type(err).__name__, 40)),
                file=sys.stderr,
            )
            return {"posted": False, "error": type(err).__name__}
    else:
        try:
            r_list = run(
                [str(gh_bin), "api", "--paginate", list_path],
                capture_output=True, text=True, timeout=t_s,
            )
            if r_list.returncode != 0:
                print(
                    "exec_supervisor: failed to list issue comments on %s#%d before posting (exit=%d)"
                    % (scrub(repo_s, 80), issue_num, int(r_list.returncode)),
                    file=sys.stderr,
                )
                return {"posted": False, "error": "gh_list_exit_%d" % int(r_list.returncode)}
            existing_comments = json.loads(r_list.stdout or "[]")
        except (OSError, ValueError, subprocess.TimeoutExpired) as err:
            print(
                "exec_supervisor: failed to list issue comments on %s#%d before posting (%s)"
                % (scrub(repo_s, 80), issue_num, scrub(type(err).__name__, 40)),
                file=sys.stderr,
            )
            return {"posted": False, "error": type(err).__name__}

    if not isinstance(existing_comments, list):
        return {"posted": False, "error": "gh_list_malformed"}
    existing_url = _issue_has_result_id_comment(existing_comments, rid)
    if existing_url:
        return {"posted": True, "already_present": True, "url": "" if existing_url == "existing" else existing_url}

    # 2) Post the comment once (never closing or patching the issue).
    if runner is None and intents is not None and callable(getattr(intents, "runner", None)):
        try:
            host_ns = D["H"] if D is not None else None
            post_fn = host_ns.get("post_ask_comment") if isinstance(host_ns, dict) else None
            if not callable(post_fn):
                raise RuntimeError("host post_ask_comment binding unavailable")
            url = post_fn(engine, issue_num, body_text, author="exec-supervisor", repo=repo_s)
            return {"posted": True, "url": str(url or "")}
        except Exception as err:
            print(
                "exec_supervisor: failed to post objective-check comment on %s#%d (%s)"
                % (scrub(repo_s, 80), issue_num, scrub(type(err).__name__, 40)),
                file=sys.stderr,
            )
            return {"posted": False, "error": type(err).__name__}
    try:
        res = run(
            [str(gh_bin), "api", post_path, "--method", "POST", "--input", "-"],
            input=json.dumps({"body": body_text}),
            capture_output=True,
            text=True,
            timeout=t_s,
        )
        if res.returncode != 0:
            print(
                "exec_supervisor: failed to post objective-check comment on %s#%d (exit=%d)"
                % (scrub(repo_s, 80), issue_num, int(res.returncode)),
                file=sys.stderr,
            )
            return {"posted": False, "error": "gh_exit_%d" % int(res.returncode)}
        url = ""
        try:
            parsed = json.loads(res.stdout or "{}")
            if isinstance(parsed, dict) and isinstance(parsed.get("html_url"), str):
                url = parsed["html_url"]
        except ValueError:
            pass
        return {"posted": True, "url": url}
    except (OSError, subprocess.TimeoutExpired) as err:
        print(
            "exec_supervisor: failed to post objective-check comment on %s#%d (%s)"
            % (scrub(repo_s, 80), issue_num, scrub(type(err).__name__, 40)),
            file=sys.stderr,
        )
        return {"posted": False, "error": type(err).__name__}

class ExecSupervisorRunner:
    """Single-instance, non-blocking, bounded supervisor runner for the switchboard daemon tick.

    Holds an exclusive non-blocking `flock` on `<state_dir>/exec-supervisor.lock`,
    persists a stable `registration_id` (never passes `takeover=True` automatically),
    delivers each `result_id` locally at most once, and delegates ack policy to the
    compiled Lean `fleet-generic-exec-kernel` via `SupervisorLoop`.
    """

    def __init__(self, state_dir, env=None, *, lock_name="exec-supervisor.lock"):
        self.state_dir = str(state_dir)
        self._env = dict(env_of() if env is None else env)
        self._lock_name = str(lock_name or "exec-supervisor.lock")
        self.owner, self.supervisor_id = _exec_supervisor_identity(self._env)
        self._lock_fd = None
        self._active_generation = None
        self._disabled_reason = None
        self._refusal_reported = False
        self._kernel_error_reported = False
        self._verified_kernel_key = None
        self._mandate_cancel_alerted = set()
        self._mandate_unreadable_counts = {}
        self._mandate_unreadable_alerted = set()
        self._mandate_issue_cache = {}
        self._cached_az_token_key = None
        self._cached_az_token_provider = None
        self._last_no_progress_log = None
        self._last_poll_kernel_error = None

    def _get_cached_az_token_provider(self, source):
        """Return an in-memory cached Azure storage token provider reused across ticks until near expiry."""
        from fleetkit.exec_client import floor_adapter as _fa
        az_cfg = (str(source.get("CW_AZURE_CONFIG_DIR") or "").strip() if isinstance(source, dict) else "") or None
        fn = getattr(_fa, "default_azure_storage_token_provider", None)
        key = (az_cfg, id(fn))
        if self._cached_az_token_provider is None or self._cached_az_token_key != key:
            self._cached_az_token_provider = fn(azure_config_dir=az_cfg) if callable(fn) else None
            self._cached_az_token_key = key
        return self._cached_az_token_provider

    def _log_objective_policy_error_rate_limited(self, cause):
        """Keep polling, but make a missing/mismatched policy kernel visible once per minute."""
        now_m = time.monotonic()
        key = "%s:%s" % (type(cause).__name__, getattr(cause, "args", ()))
        previous = self._last_poll_kernel_error
        if previous is not None and previous[0] == key and (now_m - previous[1]) < 60.0:
            return
        self._last_poll_kernel_error = (key, now_m)
        print(
            "exec_supervisor: objective poll policy unavailable (%s); keeping custody and polling; "
            "next step: build/install the pinned fsm/generic-exec-kernel binary or correct FLEET_EXEC_KERNEL_SHA256"
            % scrub(str(cause) or type(cause).__name__, 180),
            file=sys.stderr,
        )

    def _log_no_progress_rate_limited(self, next_seq, reason):
        """Emit one clear stderr line when a tick made no progress despite waiting results (at most once per 60s per key)."""
        now_m = time.monotonic()
        key = (int(next_seq), str(reason or "unknown"))
        prev = self._last_no_progress_log
        if prev is not None and prev[0] == key and (now_m - prev[1]) < 60.0:
            return
        self._last_no_progress_log = (key, now_m)
        print(
            "exec_supervisor: tick made no progress with waiting results (next_seq=%d, reason=%s)"
            % (int(next_seq), scrub(str(reason or "unknown"), 60)),
            file=sys.stderr,
        )

    def close(self):
        if self._lock_fd is not None:
            try:
                fcntl.flock(self._lock_fd, fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                os.close(self._lock_fd)
            except OSError:
                pass
            self._lock_fd = None

    def _acquire_lock(self):
        if self._lock_fd is not None:
            return True
        os.makedirs(self.state_dir, exist_ok=True)
        lock_path = os.path.join(self.state_dir, self._lock_name)
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            return False
        self._lock_fd = fd
        return True

    def _load_or_create_state(self):
        path = os.path.join(self.state_dir, "exec-supervisor-state.json")
        doc = _read_safe_json_obj(path, max_bytes=65536) or {}
        reg_id = doc.get("registration_id")
        if not isinstance(reg_id, str) or not reg_id.strip():
            reg_id = "reg_" + os.urandom(16).hex()
            doc["registration_id"] = reg_id
            doc["owner"] = self.owner
            doc["supervisor_id"] = self.supervisor_id
            _write_private(path, json.dumps(doc, sort_keys=True))
        return doc, path

    def _load_delivered_journal(self):
        with _exec_shared_state_lock(self.state_dir):
            path = os.path.join(self.state_dir, "exec-delivered-results.json")
            try:
                doc = _read_safe_json_obj(path, max_bytes=2 * 1024 * 1024)
            except (FloorError, OSError, ValueError):
                # Preserve the exact bad bytes in place. The caller reports a typed
                # journal failure; another identity's files remain processable.
                raise ValueError("delivered_journal_unreadable") from None
            if doc is None:
                doc = {"delivered": {}}
            if not isinstance(doc, dict) or set(doc) != {"delivered"} or not isinstance(doc.get("delivered"), dict):
                raise ValueError("delivered_journal_wrong_shape")
            return doc, path

    def _save_delivered_journal(self, doc, path):
        with _exec_shared_state_lock(self.state_dir):
            self._save_delivered_journal_locked(doc, path)

    def _save_delivered_journal_locked(self, doc, path):
        delivered = doc.get("delivered") if isinstance(doc.get("delivered"), dict) else {}

        def order_key(item):
            key, entry = item
            try:
                stamp = int((entry or {}).get("delivered_at", 0)) if isinstance(entry, dict) else 0
            except (TypeError, ValueError):
                stamp = 0
            return stamp, str(key)

        ordered = sorted(delivered.items(), key=order_key)

        def protected(item):
            _key, entry = item
            return not (
                isinstance(entry, dict)
                and entry.get("notice_sent", True) is True
                and entry.get("objective_issue_comment_pending") is not True
                and entry.get("settlement_ack_pending") is not True
            )

        bounded = dict(doc)
        bounded["delivered"] = dict(ordered)
        payload = json.dumps(bounded, sort_keys=True)

        def evict_oldest_settled():
            for index, item in enumerate(ordered):
                if not protected(item):
                    ordered.pop(index)
                    return True
            return False

        while len(ordered) > _EXEC_DELIVERED_MAX_ENTRIES and evict_oldest_settled():
            bounded["delivered"] = dict(ordered)
            payload = json.dumps(bounded, sort_keys=True)
        while len(payload.encode("utf-8")) > _EXEC_DELIVERED_MAX_BYTES and evict_oldest_settled():
            bounded["delivered"] = dict(ordered)
            payload = json.dumps(bounded, sort_keys=True)
        if len(ordered) > _EXEC_DELIVERED_MAX_ENTRIES:
            raise OSError("delivered journal protected entries exceed count limit")
        if len(payload.encode("utf-8")) > _EXEC_DELIVERED_MAX_BYTES:
            raise OSError("delivered journal protected entries exceed maximum byte limit")
        _write_private(path, payload)
        doc["delivered"] = bounded["delivered"]

    def _load_pending_artifacts(self):
        path = os.path.join(self.state_dir, "exec-pending-artifacts.json")
        try:
            doc = _read_safe_json_obj(path, max_bytes=512 * 1024)
            if doc is None:
                return {"pending": {}}, path
            if not isinstance(doc, dict) or not isinstance(doc.get("pending"), dict):
                raise ValueError("invalid pending artifacts structure")
            return doc, path
        except (FloorError, OSError, ValueError) as err:
            # Set aside damaged file and log; never stop or crash the supervisor loop.
            try:
                if os.path.exists(path):
                    corrupt_path = "%s.corrupt.%d" % (path, int(time.time()))
                    os.replace(path, corrupt_path)
            except OSError:
                pass
            print("exec_supervisor: damaged pending artifacts file set aside (%s)" % scrub(err, 120), file=sys.stderr)
            return {"pending": {}}, path

    def _save_pending_artifacts(self, doc, path):
        try:
            pending = doc.get("pending") or {}
            if len(pending) > 128:
                ordered = sorted(pending.items(), key=lambda kv: int((kv[1] or {}).get("queued_at", 0)))
                doc["pending"] = dict(ordered[-128:])
            _write_private(path, json.dumps(doc, sort_keys=True))
        except (FloorError, OSError, ValueError) as err:
            print("exec_supervisor: failed to save pending artifacts (%s)" % scrub(err, 120), file=sys.stderr)

    def _lookup_record_for_work(self, work_id, idempotency_key=None):
        try:
            reader = D["read_records_bounded"]
            records = (reader(self.state_dir) or {}).get("records") or []
        except Exception as err:
            records = []
            print(
                "exec_supervisor: local work record scan failed for %s (%s); trying durable spec fallback"
                % (scrub(work_id or idempotency_key or "unknown", 64), type(err).__name__),
                file=sys.stderr,
            )
        matched = None
        for rec in records:
            if not isinstance(rec, dict):
                continue
            if (work_id and rec.get("work_id") == work_id) or (
                idempotency_key and rec.get("exec_idempotency_key") == idempotency_key
            ):
                matched = rec
                if str(rec.get("exec_role") or "").strip():
                    return rec
                break
        if work_id or idempotency_key:
            try:
                spec_doc = _read_safe_json_obj(os.path.join(self.state_dir, "exec-spec-cache.json"), max_bytes=_EXEC_SPEC_CACHE_MAX_BYTES)
                specs = spec_doc.get("specs") if isinstance(spec_doc, dict) and isinstance(spec_doc.get("specs"), dict) else {}
                for dkey, ent in specs.items():
                    if not isinstance(ent, dict):
                        continue
                    lm = ent.get("launch_meta") if isinstance(ent.get("launch_meta"), dict) else None
                    if not lm:
                        continue
                    match_wid = bool(work_id) and str(ent.get("work_id") or "") == str(work_id)
                    match_idem = bool(idempotency_key) and (
                        str(lm.get("idempotency_key") or "") == str(idempotency_key)
                        or str(dkey).endswith(":" + str(idempotency_key))
                    )
                    if match_wid or match_idem:
                        fallback = {
                            "_cloud_record_persisted": isinstance(matched, dict),
                            "worker": str(lm.get("worker") or ""),
                            "reports_to": str(lm.get("reports_to") or ""),
                            "repo": str(lm.get("repo") or ""),
                            **({"issue_repo": str(lm["issue_repo"])} if isinstance(lm.get("issue_repo"), str) and lm["issue_repo"] else {}),
                            "issue": lm.get("issue"),
                            "work_id": str(ent.get("work_id") or work_id or ""),
                            "exec_idempotency_key": str(lm.get("idempotency_key") or idempotency_key or ""),
                            "exec_role": str(lm.get("exec_role") or ""),
                        }
                        if isinstance(matched, dict):
                            for key, value in matched.items():
                                if value is None or (isinstance(value, str) and not value.strip()):
                                    continue
                                fallback[key] = value
                        return fallback
            except Exception as err:
                print(
                    "exec_supervisor: durable spec fallback failed for %s (%s)"
                    % (scrub(work_id or idempotency_key or "unknown", 64), type(err).__name__),
                    file=sys.stderr,
                )
        return matched

    def _report_disabled(self, engine, reason, detail=""):
        if self._refusal_reported:
            return
        self._refusal_reported = True
        msg = scrub("exec_supervisor: registration refused for %s (%s)%s; loop disabled (manual takeover required)" % (
            self.supervisor_id, reason, (": " + detail) if detail else ""), 220)
        print(msg, file=sys.stderr)
        if engine is not None and getattr(engine, "audit", None) is not None:
            try:
                engine.audit.append(getattr(engine, "actor", "daemon"), "exec_supervisor.disabled", self.supervisor_id, {"reason": reason})
            except Exception:
                pass

    def _register_if_needed(self, exec_transport, engine):
        if self._active_generation is not None:
            return True
        from fleetkit.exec_client import TransportError
        if not hasattr(exec_transport, "register_supervisor"):
            cursor = exec_transport.read_ack_cursor(supervisor_id=self.supervisor_id)
            gen = int(cursor.get("active_generation") or 1) if isinstance(cursor, dict) else 1
            self._active_generation = max(1, gen)
            return True
        state_doc, state_path = self._load_or_create_state()
        reg_id = state_doc["registration_id"]
        # Never call takeover_supervisor automatically (cos decision): register_supervisor sends takeover=False.
        reg = exec_transport.register_supervisor(supervisor_id=self.supervisor_id, registration_id=reg_id)
        if not reg.get("registered"):
            reason = str(reg.get("error_code") or "supervisor_already_registered")
            status_code = int(reg.get("status_code") or 0)
            if not reg.get("permanent_disable"):
                msg = str(reg.get("message") or "supervisor registration transiently unavailable")
                raise TransportError(reason, msg, status_code=status_code)
            self._disabled_reason = reason
            cur_gen = reg.get("active_generation") or reg.get("current_generation") or 0
            detail = ("current_generation=%s" % cur_gen) if cur_gen else ""
            self._report_disabled(engine, reason, detail)
            return False
        self._active_generation = int(reg["active_generation"])
        state_doc["active_generation"] = self._active_generation
        _write_private(state_path, json.dumps(state_doc, sort_keys=True))
        return True

    def tick(self, engine=None, env=None):
        """Run one bounded poll under one task-local verified kernel binding."""
        self._kernel_scope_token = None
        try:
            with _exec_shared_state_lock(self.state_dir):
                return self._tick_impl(engine=engine, env=env)
        except (FloorError, OSError):
            return {"enabled": True, "error": "shared_state_lock_unavailable", "delivered": 0, "acked": []}
        finally:
            token = self._kernel_scope_token
            self._kernel_scope_token = None
            if token is not None:
                from fleetkit.exec_client.kernel import reset_exec_kernel_context
                reset_exec_kernel_context(token)

    def _tick_impl(self, engine=None, env=None):
        """Run one bounded, non-blocking supervisor poll/deliver/ack pass. Never raises."""
        source = self._env if env is None else env
        from fleetkit.exec_client import TransportError
        from fleetkit.exec_client.floor_adapter import resolve_exec_transport_mode
        try:
            mode = resolve_exec_transport_mode(source)
        except TransportError as err:
            print("exec_supervisor: %s" % scrub(err, 160), file=sys.stderr)
            return {"enabled": True, "error": err.code, "delivered": 0, "acked": []}
        if mode == "legacy":
            # Condition 3: Keep polling automatically whenever any per-launch exec record is still
            # active (not yet saved AND ACK-confirmed by the cursor, including after a restart).
            if self._has_active_exec_works(source=source):
                source = dict(source, CW_FLOOR_EXEC_QUEUE="1")
                mode = "queue"
            else:
                return {"enabled": False}
        if not self.supervisor_id:
            print("exec_supervisor: supervisor_id is not configured (set CW_FLOOR_EXEC_SUPERVISOR_ID or CW_FLOOR_CALLER)", file=sys.stderr)
            return {"enabled": True, "error": "missing_supervisor_id", "delivered": 0, "acked": []}
        if self._disabled_reason is not None:
            return {"enabled": True, "disabled": True, "reason": self._disabled_reason, "delivered": 0, "acked": []}
        if not self._acquire_lock():
            return {"enabled": True, "skipped": "locked", "delivered": 0, "acked": []}

        from fleetkit.core.kernel_client import KernelError
        from fleetkit.exec_client import CodecError, SupervisorLockError, SupervisorLoop, SupervisorReceiptStore, TransportError
        from fleetkit.exec_client.floor_adapter import build_exec_transport

        max_per_tick = _bounded_int_env(source, "CW_FLOOR_EXEC_MAX_PER_TICK", 16, 1, 64)
        tick_timeout_s = _bounded_float_env(source, "CW_FLOOR_EXEC_TICK_TIMEOUT_S", 5.0, 0.5, 10.0)
        tick_deadline = time.monotonic() + tick_timeout_s

        kernel_key = (
            (source.get("FLEET_EXEC_KERNEL_BIN") or "").strip(),
            (source.get("FLEET_EXEC_KERNEL_SHA256") or "").strip(),
            (source.get("FLEET_EXEC_KERNEL_REQUIRE_PIN") or "").strip(),
        )
        if self._verified_kernel_key != kernel_key:
            try:
                resolved_kernel = _verify_exec_kernel(
                    binary=kernel_key[0] or None,
                    expected_sha256=kernel_key[1] or None,
                    require_pin=kernel_key[2] or None,
                )
                verified_sha = (kernel_key[1] or hashlib.sha256(Path(resolved_kernel).read_bytes()).hexdigest()).strip().lower()
                from fleetkit.exec_client.kernel import bind_exec_kernel_context
                self._kernel_scope_token = bind_exec_kernel_context(
                    resolved_kernel, verified_sha, require_pin=True,
                )
                self._verified_kernel_key = kernel_key
                self._kernel_error_reported = False
            except Exception as err:
                if not self._kernel_error_reported:
                    self._kernel_error_reported = True
                    print("exec_supervisor: %s" % scrub(err, 180), file=sys.stderr)
                return {"enabled": True, "error": "kernel_unavailable", "delivered": 0, "acked": []}

        # A previously verified key is still checked byte-for-byte on every tick.
        # This closes process-environment and path-replacement drift while reusing
        # the cached runner.
        if self._kernel_scope_token is None:
            resolved_kernel = kernel_key[0] or _verify_exec_kernel()
            verified_sha = hashlib.sha256(Path(resolved_kernel).read_bytes()).hexdigest()
            configured_sha = (kernel_key[1] or "").strip().lower()
            if configured_sha and configured_sha != verified_sha:
                return {"enabled": True, "error": "kernel_unavailable", "delivered": 0, "acked": []}
            from fleetkit.exec_client.kernel import bind_exec_kernel_context
            self._kernel_scope_token = bind_exec_kernel_context(
                resolved_kernel, configured_sha or verified_sha, require_pin=True,
            )

        try:
            journal_doc, journal_path = self._load_delivered_journal()
        except (FloorError, OSError, ValueError) as err:
            print("exec_supervisor: delivered journal unreadable (%s)" % scrub(err, 160), file=sys.stderr)
            return {"enabled": True, "error": "journal_corrupt", "delivered": 0, "acked": []}

        rem_s = tick_deadline - time.monotonic()
        if rem_s <= 0.05:
            return {"enabled": True, "error": "tick_budget_exhausted", "delivered": 0, "acked": []}
        try:
            token_provider, auth_scheme = (_exec_http_token_and_scheme(source) if mode == "http" else (None, "bearer"))
            tr_kwargs = {}
            if mode == "queue":
                az_tp = self._get_cached_az_token_provider(source)
                if callable(az_tp):
                    tr_kwargs["azure_token_provider"] = az_tp
            exec_transport = build_exec_transport(
                token_provider=token_provider,
                env=source,
                auth_scheme=auth_scheme,
                timeout_s=max(0.2, min(rem_s, tick_timeout_s)),
                max_retries=0,
                **tr_kwargs,
            )
            if not self._register_if_needed(exec_transport, engine):
                return {"enabled": True, "disabled": True, "reason": self._disabled_reason, "delivered": 0, "acked": []}
        except (TransportError, CodecError, KernelError, FloorError, OSError) as err:
            if isinstance(err, KernelError):
                self._verified_kernel_key = None
            print("exec_supervisor: setup failed (%s)" % scrub(err, 160), file=sys.stderr)
            return {"enabled": True, "error": scrub(type(err).__name__, 40), "delivered": 0, "acked": []}
        except Exception as err:
            if isinstance(err, _stayed_name("Refusal")):
                print("exec_supervisor: %s" % scrub(err, 160), file=sys.stderr)
                return {"enabled": True, "error": "config_refused", "delivered": 0, "acked": []}
            print("exec_supervisor: setup failed (%s)" % scrub(type(err).__name__, 40), file=sys.stderr)
            return {"enabled": True, "error": scrub(type(err).__name__, 40), "delivered": 0, "acked": []}

        if time.monotonic() >= tick_deadline:
            return {"enabled": True, "error": "tick_budget_exhausted", "delivered": 0, "acked": []}

        delivered_budget = [0]
        no_progress_reason = [""]
        runner_self = self
        cos_agent = (D["H"].get("COS_AGENT") if isinstance(D["H"], dict) else None) or "chief-of-staff"
        use_cluster_relay = (switchboard_authority(source) == "cluster")
        cluster_known_cache = [None, False]  # [known_set_or_None, fetched]

        def _get_cluster_known():
            if not cluster_known_cache[1]:
                cluster_known_cache[0] = _cluster_known_agents(source)
                cluster_known_cache[1] = True
            return cluster_known_cache[0]

        def _resolve_target(raw_recipient):
            cand = str(raw_recipient or "").strip()
            if cand == runner_self.supervisor_id:
                cand = ""
            if use_cluster_relay:
                known = _get_cluster_known()
                if known is None:
                    return ""
                return _cluster_resolve_recipient(cand, known, supervisor_id=runner_self.supervisor_id, cos_agent=cos_agent)
            return cand or cos_agent

        last_send_crashed = [False]

        def _send_and_confirm(recipient, msg, issue, repo, dedup_key=None):
            last_send_crashed[0] = False
            if use_cluster_relay:
                known = _get_cluster_known()
                if known is None:
                    return False
                chosen = _cluster_resolve_recipient(recipient, known, supervisor_id=runner_self.supervisor_id, cos_agent=cos_agent)
                if not chosen:
                    return False
                payload = {"to": chosen, "text": msg, "issue": issue, "repo": repo, "_caller_agent": "exec-supervisor"}
                if isinstance(dedup_key, str) and dedup_key.strip():
                    payload["dedup_key"] = dedup_key.strip()
                try:
                    ans = call_switchboard_v1(
                        "/v1/send",
                        payload,
                        env=source,
                    )
                except FloorError as err:
                    if getattr(err, "status", None) == 409 and str(err) == "dedup_key_conflict":
                        print("exec_supervisor: dedup_key_conflict for %s (already accepted); counting as sent" % scrub(str(dedup_key or chosen), 64), file=sys.stderr)
                        return True
                    print("exec_supervisor: cluster relay delivery to %s failed (%s)" % (scrub(chosen, 40), type(err).__name__), file=sys.stderr)
                    return False
                except Exception as err:
                    print("exec_supervisor: cluster relay delivery to %s failed (%s)" % (scrub(chosen, 40), type(err).__name__), file=sys.stderr)
                    return False
                return isinstance(ans, dict) and ans.get("queued") in ("pane", "floor") and not ans.get("error")
            if engine is None or not hasattr(engine, "send"):
                return False
            if hasattr(engine, "discover"):
                try:
                    _disc = engine.discover(engine.now() if hasattr(engine, "now") else time.time())
                    _agents = getattr(_disc, "agents", None) if _disc is not None else None
                    if isinstance(_agents, dict):
                        _obs = _agents.get(recipient)
                        if _obs is None or getattr(_obs, "problem", None) or (hasattr(_obs, "status") and _obs.status not in ("idle", "working", "blocked")):
                            return False
                except Exception:
                    pass
            try:
                if isinstance(dedup_key, str) and dedup_key.strip():
                    try:
                        outcome = engine.send("switchboard", recipient, msg, issue=issue, repo=repo, dedup_key=dedup_key.strip())
                    except TypeError:
                        outcome = engine.send("switchboard", recipient, msg, issue=issue, repo=repo)
                else:
                    outcome = engine.send("switchboard", recipient, msg, issue=issue, repo=repo)
            except Exception as err:
                last_send_crashed[0] = True
                print("exec_supervisor: local delivery to %s failed (%s)" % (scrub(recipient, 40), type(err).__name__), file=sys.stderr)
                return False
            if isinstance(outcome, dict) and outcome.get("action") == "dedup_conflict":
                print("exec_supervisor: dedup_key_conflict for %s (already accepted); counting as sent" % scrub(str(dedup_key or recipient), 64), file=sys.stderr)
                return True
            return isinstance(outcome, dict) and (outcome.get("sent") is True or outcome.get("held") is True)

        from fleetkit.exec_client.lifecycle import (
            artifact_result_prefix,
            fetch_and_save_all_receipt_artifacts,
            fetch_and_save_receipt_artifact,
            prune_saved_artifacts,
            receipt_artifact_save_path,
            verify_saved_receipt_artifact,
        )
        results_dir = os.path.join(self.state_dir, "exec-results")
        pending_art_doc, pending_art_path = self._load_pending_artifacts()
        runner_env_name = (str(source.get("CW_FLOOR_ENVIRONMENT") or "").strip() or "production")

        def _short_artifact_transport(deadline, *, allow_first=False):
            rem_tick = (tick_deadline - time.monotonic())
            if allow_first and rem_tick < _EXEC_ARTIFACT_FETCH_TIMEOUT_S:
                rem_fetch = min(_EXEC_ARTIFACT_FETCH_TIMEOUT_S, max(0.0, deadline - time.monotonic()))
            else:
                rem_fetch = min(_EXEC_ARTIFACT_FETCH_TIMEOUT_S, deadline - time.monotonic(), rem_tick)
            if rem_fetch <= 0.05:
                return None
            # Reuse the already-constructed exec_transport's token provider (avoids re-running `az` inline).
            az_tp = getattr(exec_transport, "_azure_token_provider", None)
            extra = {"azure_token_provider": az_tp} if callable(az_tp) else {}
            return build_exec_transport(
                token_provider=token_provider,
                env=source,
                auth_scheme=auth_scheme,
                timeout_s=rem_fetch,
                max_retries=0,
                **extra,
            )

        comment_attempted_this_tick = set()

        def _attempt_objective_issue_comment(rid_arg, entry_arg):
            if not isinstance(entry_arg, dict) or entry_arg.get("objective_issue_comment_pending") is not True:
                return
            attempts = int(entry_arg.get("objective_issue_comment_attempts") or 0)
            if attempts >= _MAX_OBJECTIVE_COMMENT_ATTEMPTS:
                entry_arg["objective_issue_comment_pending"] = False
                try:
                    runner_self._save_delivered_journal(journal_doc, journal_path)
                except OSError:
                    pass
                return
            comment_attempted_this_tick.add(rid_arg)
            com_res = _post_failed_objective_issue_comment(
                engine,
                None,
                None,
                issue=entry_arg.get("objective_issue_comment_issue"),
                repo=entry_arg.get("objective_issue_comment_repo"),
                env=source,
                comment_body=entry_arg.get("objective_issue_comment_body") or "",
                result_id=rid_arg,
            )
            attempts += 1
            entry_arg["objective_issue_comment_attempts"] = attempts
            if com_res.get("posted"):
                entry_arg["objective_issue_comment_posted"] = True
                entry_arg["objective_issue_comment_pending"] = False
                if com_res.get("url"):
                    entry_arg["objective_issue_comment_url"] = str(com_res["url"])
            else:
                entry_arg["objective_issue_comment_posted"] = False
                if attempts >= _MAX_OBJECTIVE_COMMENT_ATTEMPTS:
                    entry_arg["objective_issue_comment_pending"] = False
                    c_repo_f = str(entry_arg.get("objective_issue_comment_repo") or "")
                    c_issue_f = int(entry_arg.get("objective_issue_comment_issue") or 0)
                    c_err_f = str(com_res.get("error") or "unknown")
                    print(
                        "exec_supervisor: gave up posting objective-check comment on %s#%d for %s after %d attempts (%s)"
                        % (scrub(c_repo_f, 80), c_issue_f, scrub(rid_arg, 40), attempts, scrub(c_err_f, 60)),
                        file=sys.stderr,
                    )
                    c_target_f = str(entry_arg.get("target") or "").strip()
                    if c_target_f and not entry_arg.get("objective_issue_comment_failure_notified"):
                        _send_and_confirm(
                            c_target_f,
                            "Objective-check issue comment for %s (%s#%d) could not be posted after %d attempts (%s); issue stays open."
                            % (scrub(rid_arg, 40), scrub(c_repo_f, 80), c_issue_f, attempts, scrub(c_err_f, 60)),
                            c_issue_f if c_issue_f > 0 else None,
                            c_repo_f or None,
                            dedup_key="send:exec-supervisor:%s:objcomment-failed" % rid_arg,
                        )
                        entry_arg["objective_issue_comment_failure_notified"] = True
            try:
                runner_self._save_delivered_journal(journal_doc, journal_path)
            except OSError as err:
                print(
                    "exec_supervisor: failed to save objective-check comment state for %s (%s)"
                    % (scrub(rid_arg, 40), type(err).__name__),
                    file=sys.stderr,
                )

        def deliver_fn(rcpt):
            # Order is always: verify reachable recipient (fail closed if relay down or unknown),
            # fetch verified artifact (hold ACK until all non-omitted files verify),
            # save result durably FIRST (notice_sent=False), send notice, mark notice_sent=True,
            # persist work_id onto cloud record, then return disposition so SupervisorLoop ACKs.
            if (not use_cluster_relay) and (engine is None or not hasattr(engine, "send")):
                no_progress_reason[0] = "no_engine"
                return ""
            # Always allow at least 1 contiguous result to be delivered per tick once fetched;
            # subsequent results in the same tick stop when tick_deadline or max_per_tick is reached.
            if delivered_budget[0] >= max_per_tick or (delivered_budget[0] > 0 and time.monotonic() >= tick_deadline):
                no_progress_reason[0] = "tick_budget_exhausted"
                return ""
            rid = str(rcpt.get("result_id") or "")
            if not rid:
                return ""
            prior = journal_doc["delivered"].get(rid)
            prior_notice_sent = bool(
                isinstance(prior, dict)
                and prior.get("disposition")
                and prior.get("notice_sent", True)
            )
            disp = _exec_outcome_to_disposition(rcpt)
            if not disp:
                return ""
            record = runner_self._lookup_record_for_work(rcpt.get("work_id"), idempotency_key=rcpt.get("idempotency_key"))
            if record is None and str(rcpt.get("parent_work_id") or "").strip():
                record = runner_self._lookup_record_for_work(str(rcpt.get("parent_work_id") or "").strip())
            raw_boss = (record or {}).get("reports_to")
            reports_to = raw_boss.strip() if isinstance(raw_boss, str) and raw_boss.strip() else ""
            if reports_to == runner_self.supervisor_id:
                reports_to = ""
            issue = (record or {}).get("issue")
            repo = (record or {}).get("repo")

            # Rule 2 (fail closed before saving-as-delivered or ACKing): under cluster authority,
            # require a real known recipient (or known CoS fallback) before writing journal or sending.
            primary_target = _resolve_target(reports_to)
            if not primary_target:
                no_progress_reason[0] = "recipient_unresolved"
                return ""

            saved_paths = (
                [str(path) for path in (prior.get("artifact_paths") or []) if isinstance(path, str) and path]
                if prior_notice_sent else []
            )
            damaged_arts = []
            pending_arts = []
            arts = rcpt.get("artifacts") if isinstance(rcpt.get("artifacts"), list) else []
            omitted_arts = [
                {
                    "artifact_path": str(a.get("path") or ""),
                    "reason": str(a.get("omitted_reason") or "omitted"),
                    "bytes": int(a.get("bytes") or 0) if isinstance(a.get("bytes"), int) else 0,
                    "max_bytes": int(a.get("max_bytes") or 0) if isinstance(a.get("max_bytes"), int) else 0,
                }
                for a in arts if isinstance(a, dict) and a.get("omitted") is True
            ]
            has_fetchable_arts = any(not (isinstance(a, dict) and a.get("omitted") is True) for a in arts)
            bundle_guard_error = ""
            bundle_role_unavailable = False
            proof_obj = rcpt.get("proof") if isinstance(rcpt.get("proof"), dict) else {}
            raw_observed_sha = proof_obj.get("landed_sha")
            prior_observed_sha = _durable_observed_landed_sha(prior.get("landed_sha")) if isinstance(prior, dict) else ""
            observed_landed_sha = _durable_observed_landed_sha(raw_observed_sha)
            if raw_observed_sha not in (None, "") and not observed_landed_sha:
                no_progress_reason[0] = "observed_landed_sha_invalid"
                return ""
            if prior_observed_sha and observed_landed_sha and prior_observed_sha != observed_landed_sha:
                no_progress_reason[0] = "observed_landed_sha_conflict"
                return ""
            if not observed_landed_sha:
                observed_landed_sha = prior_observed_sha
            names_bundle_candidate = any(
                isinstance(a, dict) and str(a.get("path") or "") == "candidate.bundle"
                for a in arts
            )
            local_role = str((record or {}).get("exec_role") or "")
            bundle_result = local_role == "bundle-coder"
            if (
                str(rcpt.get("terminal_state") or "") == "done"
                and names_bundle_candidate
                and proof_obj.get("requirement") == "turn_evidence"
                and not local_role
            ):
                bundle_role_unavailable = True
            if bundle_result and str(rcpt.get("terminal_state") or "") == "done":
                if proof_obj.get("requirement") != "turn_evidence" or proof_obj.get("satisfied") is not True:
                    bundle_guard_error = "bundle_proof_not_satisfied"
                candidates = [
                    a for a in arts
                    if isinstance(a, dict) and str(a.get("path") or "") == "candidate.bundle"
                ]
                if not bundle_guard_error and len(candidates) != 1:
                    bundle_guard_error = "bundle_candidate_missing_or_duplicate"
                if not bundle_guard_error and candidates[0].get("omitted") is True:
                    bundle_guard_error = "bundle_candidate_omitted"
                if not bundle_guard_error and candidates[0].get("kind") != "git_bundle":
                    bundle_guard_error = "bundle_candidate_wrong_kind"
            commit_sha = ""
            base_sha = ""
            for a in arts:
                if isinstance(a, dict) and a.get("kind") == "git_bundle":
                    if not commit_sha and a.get("head_sha"):
                        commit_sha = _durable_observed_landed_sha(a.get("head_sha"))
                    if not base_sha and a.get("base_sha"):
                        base_sha = _durable_observed_landed_sha(a.get("base_sha"))
            proof_obj_pre = rcpt.get("proof") if isinstance(rcpt.get("proof"), dict) else {}
            if not commit_sha:
                commit_sha = observed_landed_sha or _durable_observed_landed_sha(rcpt.get("resolved_rev"))

            now_s = int(time.time())
            raw_hold = pending_art_doc["pending"].get(rid)
            hold_entry = raw_hold if isinstance(raw_hold, dict) and raw_hold.get("ack_held") is True else None
            if has_fetchable_arts or bundle_role_unavailable or hold_entry is not None:

                def _send_artifact_hold_alarm(err_code, failed_items):
                    worker_lbl = str((record or {}).get("worker") or rcpt.get("work_id") or "worker")
                    failed_paths = ", ".join(
                        scrub(str(x.get("artifact_path") or x.get("path") or "?"), 64)
                        for x in (failed_items or []) if isinstance(x, dict)
                    )
                    alarm_msg = (
                        "[floor artifact alarm] Floor worker %s (seq=%s, result_id=%s): "
                        "artifact custody failed (%s; paths=%s); ACK is HELD and later results on %s wait until resolved"
                        % (
                            scrub(worker_lbl, 64),
                            int(rcpt.get("seq") or 0),
                            scrub(rid, 64),
                            scrub(err_code or "fetch_failed", 40),
                            failed_paths or "unknown",
                            scrub(runner_self.supervisor_id, 48),
                        )
                    )
                    return _send_and_confirm(primary_target, alarm_msg, issue, repo, dedup_key="alarm:" + rid)

                role_hold_recovered = (
                    hold_entry is not None
                    and hold_entry.get("custody_error") == "bundle_local_role_record_unavailable"
                    and not bundle_role_unavailable
                )
                role_hold_terminal = (
                    hold_entry is not None
                    and hold_entry.get("custody_error") == "bundle_local_role_record_unavailable"
                    and hold_entry.get("exhausted") is True
                    and hold_entry.get("all_artifacts_saved") is True
                    and bundle_role_unavailable
                )

                required_arts = [
                    a for a in arts
                    if isinstance(a, dict) and a.get("omitted") is not True
                ]
                stored_saved_paths = [
                    str(path) for path in (
                        (hold_entry.get("saved_paths") or [])
                        if hold_entry is not None
                        else (prior.get("artifact_paths") or []) if prior_notice_sent else []
                    )
                    if isinstance(path, str) and path
                ]
                stored_saved_records = [
                    dict(item) for item in (hold_entry.get("saved_artifacts") or [])
                    if isinstance(item, dict)
                ] if hold_entry is not None else []
                verified_saved_artifacts = []
                arts_to_fetch = []
                saved_recheck_failed = False
                for art in required_arts:
                    art_path = str(art.get("path") or art.get("name") or "")
                    expected_path = str(receipt_artifact_save_path(
                        rcpt=rcpt,
                        dest_dir=results_dir,
                        artifact=art,
                    ))
                    association = next((
                        item for item in stored_saved_records
                        if str(item.get("artifact_path") or "") == art_path
                        and str(item.get("saved_path") or "") == expected_path
                    ), None)
                    claimed = association is not None or expected_path in stored_saved_paths
                    verified = verify_saved_receipt_artifact(path=expected_path, artifact=art) if claimed else None
                    if verified is not None and verified.get("valid") is True:
                        verified_saved_artifacts.append({
                            "artifact_path": art_path,
                            "saved_path": expected_path,
                            "bytes": int(art.get("bytes") or 0),
                            "sha256": str(art.get("sha256") or ""),
                            "kind": str(art.get("kind") or ""),
                            "base_sha": str(art.get("base_sha") or ""),
                            "head_sha": str(art.get("head_sha") or ""),
                        })
                    else:
                        if claimed:
                            saved_recheck_failed = True
                        arts_to_fetch.append(art)

                # Permanent fetch damage and exhausted recheck failures stay held. Local
                # corruption is retried only while the existing bounded hold remains live;
                # it cannot reset the cap and cause an endless recheck/fetch loop.
                if (
                    hold_entry is not None
                    and hold_entry.get("exhausted") is True
                    and not (role_hold_recovered or role_hold_terminal)
                ):
                    if hold_entry.get("alarm_sent") is not True:
                        if _send_artifact_hold_alarm(
                            str(hold_entry.get("last_error") or "fetch_failed"),
                            hold_entry.get("damaged_artifacts") or hold_entry.get("pending_artifacts") or [],
                        ):
                            hold_entry["alarm_sent"] = True
                            pending_art_doc["pending"][rid] = hold_entry
                            runner_self._save_pending_artifacts(pending_art_doc, pending_art_path)
                    no_progress_reason[0] = "artifact_ack_held_exhausted"
                    return ""

                # Backoff survives daemon restarts, except that a newly readable role record
                # must be allowed to settle the recovered custody hold immediately.
                if (
                    hold_entry is not None
                    and now_s < int(hold_entry.get("next_retry_at") or 0)
                    and not (role_hold_recovered or role_hold_terminal)
                    and not saved_recheck_failed
                ):
                    no_progress_reason[0] = "artifact_ack_held_backoff"
                    return ""

                # Reuse only saved files proven against the receipt's exact length and
                # digest, including the notice_sent ACK-retry path. Missing or damaged
                # entries were already isolated above; do not turn a healthy journal
                # retry into a refetch of its entire artifact set.
                prev_saved = [item["saved_path"] for item in verified_saved_artifacts]

                fetch_errors = []
                allow_first_fetch = (delivered_budget[0] == 0)
                inline_fetch_deadline = time.monotonic() + (
                    _EXEC_ARTIFACT_FETCH_TIMEOUT_S
                    if allow_first_fetch
                    else min(_EXEC_ARTIFACT_FETCH_TIMEOUT_S, max(0.0, tick_deadline - time.monotonic()))
                )
                art_tr = _short_artifact_transport(inline_fetch_deadline, allow_first=allow_first_fetch) if time.monotonic() < inline_fetch_deadline else None
                if art_tr is not None:
                    multi_res = fetch_and_save_all_receipt_artifacts(
                        transport=art_tr,
                        rcpt=rcpt,
                        dest_dir=results_dir,
                        artifacts=arts_to_fetch,
                        permanent_errors=_PERMANENT_ARTIFACT_ERRORS,
                    )
                    saved_paths = list(prev_saved)
                    for x in multi_res["fetched"]:
                        if x["saved_path"] not in saved_paths:
                            saved_paths.append(x["saved_path"])
                        if not any(
                            old.get("artifact_path") == x.get("artifact_path")
                            for old in verified_saved_artifacts
                        ):
                            verified_saved_artifacts.append(dict(x))
                    damaged_arts = list(multi_res["damaged"])
                    pending_arts = list(multi_res["pending"])
                    fetch_errors = list(multi_res.get("errors") or [])
                    for err_item in fetch_errors:
                        print(
                            "exec_supervisor: artifact fetch failed for %s path=%s (%s); ACK held"
                            % (scrub(rid, 40), scrub(err_item.get("artifact_path") or "", 64), scrub(err_item.get("error") or "fetch_failed", 40)),
                            file=sys.stderr,
                        )
                else:
                    print("exec_supervisor: artifact fetch deferred for %s (tick_budget_exhausted); ACK held" % scrub(rid, 40), file=sys.stderr)
                    saved_paths = list(prev_saved)
                    damaged_arts = []
                    pending_arts = [a for a in arts_to_fetch if not (isinstance(a, dict) and a.get("omitted") is True)]
                    fetch_errors = [
                        {"artifact_path": str(a.get("path") or "") if isinstance(a, dict) else "<invalid>", "error": "tick_budget_exhausted"}
                        for a in pending_arts
                    ]

                # Final custody check covers both recovered files and files reused after a
                # restart. A concurrent local change is unresolved custody, never a completed
                # wake; retry it from the authorized source on the next pass.
                final_saved_artifacts = []
                final_saved_paths = []
                for art in required_arts:
                    art_path = str(art.get("path") or art.get("name") or "")
                    expected_path = str(receipt_artifact_save_path(
                        rcpt=rcpt,
                        dest_dir=results_dir,
                        artifact=art,
                    ))
                    saved_record = next((
                        item for item in verified_saved_artifacts
                        if str(item.get("artifact_path") or "") == art_path
                        and str(item.get("saved_path") or "") == expected_path
                    ), None)
                    verified = verify_saved_receipt_artifact(path=expected_path, artifact=art) if saved_record else None
                    if verified is not None and verified.get("valid") is True:
                        final_saved_artifacts.append(saved_record)
                        if expected_path not in final_saved_paths:
                            final_saved_paths.append(expected_path)
                    elif not any(
                        str(item.get("path") or item.get("name") or "") == art_path
                        for item in pending_arts if isinstance(item, dict)
                    ) and not any(item.get("artifact_path") == art_path for item in damaged_arts):
                        pending_arts.append(dict(art))
                        fetch_errors.append({"artifact_path": art_path, "error": "saved_artifact_changed"})
                verified_saved_artifacts = final_saved_artifacts
                saved_paths = final_saved_paths

                # #587 custody rule: NO ACK and NO completion notice until EVERY non-omitted
                # file is saved and verified. An unavailable local role is a retryable custody
                # fact: preserve all saved sidecars, then wait for the authoritative role record.
                custody_error = (
                    "bundle_local_role_record_unavailable"
                    if bundle_role_unavailable and not role_hold_terminal
                    else ""
                )
                if damaged_arts or pending_arts or custody_error:
                    prev_attempts = int(hold_entry.get("attempts") or 0) if hold_entry is not None else 0
                    attempts = prev_attempts + 1
                    queued_at = int(hold_entry.get("queued_at") or now_s) if hold_entry is not None else now_s
                    first_err = (
                        str(damaged_arts[0].get("error") or "damaged")
                        if damaged_arts
                        else (
                            str(fetch_errors[0].get("error") or "fetch_failed")
                            if fetch_errors
                            else custody_error or "fetch_failed"
                        )
                    )
                    is_permanent = bool(damaged_arts) or (first_err in _PERMANENT_ARTIFACT_ERRORS)
                    expired = (now_s - queued_at) >= _EXEC_ARTIFACT_MAX_AGE_S
                    exhausted = is_permanent or (attempts >= _EXEC_ARTIFACT_MAX_ATTEMPTS) or expired
                    delay = min(3600, 30 * (2 ** (attempts - 1)))
                    alarm_sent = bool(hold_entry.get("alarm_sent")) if hold_entry is not None else False
                    if exhausted and not alarm_sent:
                        alarm_sent = _send_artifact_hold_alarm(first_err, damaged_arts or pending_arts)
                    pending_art_doc["pending"][rid] = {
                        "ack_held": True,
                        "rcpt": rcpt,
                        "saved_paths": saved_paths,
                        "saved_artifacts": verified_saved_artifacts,
                        "pending_artifacts": pending_arts,
                        "damaged_artifacts": damaged_arts,
                        "all_artifacts_saved": not damaged_arts and not pending_arts,
                        "custody_error": custody_error,
                        "record": {
                            "worker": (record or {}).get("worker") or rcpt.get("work_id") or "worker",
                            "exec_role": local_role,
                        },
                        "owner": runner_self.owner,
                        "supervisor_id": runner_self.supervisor_id,
                        "environment": runner_env_name,
                        "target": primary_target,
                        "issue": issue,
                        "repo": repo,
                        "queued_at": queued_at,
                        "attempts": attempts,
                        "next_retry_at": now_s + delay,
                        "last_error": first_err,
                        "exhausted": exhausted,
                        "alarm_sent": alarm_sent,
                    }
                    runner_self._save_pending_artifacts(pending_art_doc, pending_art_path)
                    no_progress_reason[0] = "artifact_ack_held:" + first_err
                    return ""

                # All non-omitted files are saved and any local role record is now readable.
                if hold_entry is not None:
                    pending_art_doc["pending"].pop(rid, None)
                    runner_self._save_pending_artifacts(pending_art_doc, pending_art_path)

            if bundle_guard_error or (
                hold_entry is not None
                and hold_entry.get("custody_error") == "bundle_local_role_record_unavailable"
                and hold_entry.get("exhausted") is True
                and bundle_role_unavailable
            ):
                # The bundle verdict is terminally wrong, but every fetchable sidecar/artifact
                # above has already satisfied normal custody. ACK only the receipt after the
                # truthful non-delivery wake; a later receipt may then move forward.
                terminal_bundle_error = bundle_guard_error or "bundle_local_role_record_unavailable"
                bundle_guard_error = terminal_bundle_error
                damaged_arts = list(damaged_arts) + [
                    {"artifact_path": "candidate.bundle", "error": terminal_bundle_error}
                ]

            if prior_notice_sent:
                # The already-delivered notice is never duplicated, but its ACK path is not
                # exempt from custody: the block above had to reverify every declared file,
                # or recover it from the authorized artifact source, before reaching here.
                prior["artifact_paths"] = [str(path)[:4096] for path in saved_paths[:_EXEC_RESULT_ARTIFACT_MAX_ITEMS]]
                if observed_landed_sha and str(prior.get("landed_sha") or "") != observed_landed_sha:
                    prior["landed_sha"] = observed_landed_sha
                try:
                    runner_self._save_delivered_journal(journal_doc, journal_path)
                except OSError as err:
                    print(
                        "exec_supervisor: failed to persist reverified delivered journal for %s (%s)"
                        % (scrub(rid, 40), type(err).__name__),
                        file=sys.stderr,
                    )
                    no_progress_reason[0] = "journal_write_failed"
                    return ""
                rec_worker = str((record or {}).get("worker") or "").strip()
                rcpt_wid = str(rcpt.get("work_id") or "").strip()
                rcpt_idem = str(prior.get("idempotency_key") or rcpt.get("idempotency_key") or "").strip()
                if (
                    rec_worker
                    and (record or {}).get("_cloud_record_persisted", True) is not False
                    and not rcpt_wid.endswith(":objective_check")
                ):
                    if not _close_cloud_record_from_result(
                        runner_self.state_dir,
                        rec_worker,
                        work_id=rcpt_wid,
                        idempotency_key=rcpt_idem,
                        status=str(rcpt.get("terminal_state") or prior.get("status") or "done"),
                        result_id=rid,
                        ended_at_epoch=prior.get("delivered_at") or now_s,
                        landed_sha=observed_landed_sha,
                        proof_requirement=str(prior.get("proof_requirement") or ""),
                        proof_satisfied=prior.get("proof_satisfied") is True,
                    ):
                        no_progress_reason[0] = "record_close_failed"
                        return ""
                delivered_budget[0] += 1
                return str(prior["disposition"])

            msg = _format_exec_result_wake(
                rcpt,
                record,
                artifact_paths=saved_paths,
                artifact_pending=False,
                damaged_artifacts=damaged_arts,
                omitted_artifacts=omitted_arts,
                commit_sha=commit_sha,
                base_sha=base_sha,
            )

            # Rule 3: Save result durably FIRST (notice_sent=False), then send notice, then mark
            # notice_sent=True and save BEFORE any GitHub comment call, then post objective-check
            # comment (if needed) and save again, then return disposition for ACK.
            from fleetkit.exec_client.lifecycle import (
                classify_objective_check_outcome,
                format_failed_objective_issue_comment,
                is_failed_objective_check,
            )
            proof_obj = rcpt.get("proof") if isinstance(rcpt.get("proof"), dict) else {}
            artifact_manifest, artifact_manifest_truncated = _result_artifact_manifest(arts)
            journal_entry = {
                "disposition": disp,
                "work_id": _bounded_journal_text(rcpt.get("work_id") or "", 128),
                "idempotency_key": _bounded_journal_text(rcpt.get("idempotency_key") or (record or {}).get("exec_idempotency_key") or "", 128),
                "worker": _bounded_journal_text((record or {}).get("worker") or "", 128),
                "repo": _bounded_journal_text((record or {}).get("repo") or "", 256),
                "seq": int(rcpt.get("seq") or 0),
                "target": _bounded_journal_text(primary_target, 128),
                "delivered_at": now_s,
                "status": _bounded_journal_text(rcpt.get("terminal_state") or "", 64),
                "notice_sent": False,
                "resolved_rev": _bounded_journal_text(rcpt.get("resolved_rev") or "", 128),
                "landed_sha": observed_landed_sha,
                "proof_requirement": _bounded_journal_text(proof_obj.get("requirement") or "", 64),
                "proof_satisfied": bool(proof_obj.get("satisfied", False)),
                "summary": _bounded_journal_text(rcpt.get("summary") or "", 4096),
                "error_code": _bounded_journal_text(rcpt.get("error_code") or "", 256),
                "client_label": _bounded_journal_text(rcpt.get("client_label") or "", 128),
                "parent_work_id": _bounded_journal_text(rcpt.get("parent_work_id") or "", 128),
                "objective_check_outcome": classify_objective_check_outcome(rcpt, record),
                "exec_role": _bounded_journal_text((record or {}).get("exec_role") or "", 64),
                "artifact_paths": [str(path)[:4096] for path in saved_paths[:_EXEC_RESULT_ARTIFACT_MAX_ITEMS]],
                "artifact_manifest": artifact_manifest,
                "artifact_manifest_truncated": artifact_manifest_truncated,
                "checks": "not_run" if (str((record or {}).get("exec_role") or "") == "bundle-coder" or bundle_guard_error) else "as_reported",
                "push": "not_performed" if (str((record or {}).get("exec_role") or "") == "bundle-coder" or bundle_guard_error) else "landing_managed",
            }
            if bundle_guard_error:
                journal_entry["bundle_delivery_error"] = bundle_guard_error
            for _fk in ("resolves_work_id", "resolves_result_id", "resolves_terminal_state", "resolution_kind"):
                if rcpt.get(_fk):
                    journal_entry[_fk] = str(rcpt[_fk])
            if is_failed_objective_check(rcpt) and not (isinstance(prior, dict) and prior.get("objective_issue_comment_posted")):
                try:
                    c_issue = int(issue) if not isinstance(issue, bool) and issue is not None else 0
                except (TypeError, ValueError):
                    c_issue = 0
                c_intents = getattr(engine, "intents", None) if engine is not None else None
                c_issue_repo = str(
                    (record.get("issue_repo") if isinstance(record, dict) else "")
                    or (record.get("mandate_repo") if isinstance(record, dict) else "")
                    or ""
                ).strip()
                c_intent_repo = str((getattr(c_intents, "repo", None) if c_intents is not None else "") or "").strip()
                c_repo = c_issue_repo or c_intent_repo or str(repo or "").strip()
                if c_issue > 0 and c_repo and "/" in c_repo:
                    journal_entry["objective_issue_comment_pending"] = True
                    journal_entry["objective_issue_comment_attempts"] = int((prior or {}).get("objective_issue_comment_attempts") or 0) if isinstance(prior, dict) else 0
                    journal_entry["objective_issue_comment_issue"] = c_issue
                    journal_entry["objective_issue_comment_repo"] = c_repo
                    journal_entry["objective_issue_comment_body"] = format_failed_objective_issue_comment(
                        rcpt,
                        record,
                        binary=kernel_key[0] or None,
                        expected_sha256=kernel_key[1] or None,
                    )
            journal_doc["delivered"][rid] = journal_entry
            try:
                runner_self._save_delivered_journal(journal_doc, journal_path)
            except OSError as err:
                journal_doc["delivered"].pop(rid, None)
                print("exec_supervisor: failed to persist delivered journal for %s (%s)" % (scrub(rid, 40), type(err).__name__), file=sys.stderr)
                no_progress_reason[0] = "journal_write_failed"
                return ""

            if disp == "escalated":
                # Failed / indeterminate: the notice to the requester is what counts — no
                # lifecycle step or acknowledgement may require a Chief of Staff.
                # If the requester is notified, save and ACK; any copy to CoS is best-effort
                # when a CoS exists, and its failure never holds up delivery or ACK.
                # Only if NEITHER requester nor CoS can be reached does the result stay held.
                cos_target = _resolve_target("")
                has_req = bool(primary_target and primary_target != cos_target)
                req_ok = False
                cos_msg = msg
                if has_req:
                    prior_req_done = isinstance(prior, dict) and bool(prior.get("requester_notified"))
                    if prior_req_done:
                        req_ok = True
                        journal_entry["requester_notified"] = True
                    else:
                        req_ok = _send_and_confirm(primary_target, msg, issue, repo, dedup_key=rid + ":req")
                        if req_ok:
                            journal_entry["requester_notified"] = True
                        else:
                            prev_att = int((prior or {}).get("requester_send_attempts") or 0) if isinstance(prior, dict) else 0
                            attempts = prev_att + 1
                            journal_entry["requester_send_attempts"] = attempts
                            if attempts < 3:
                                try:
                                    runner_self._save_delivered_journal(journal_doc, journal_path)
                                except OSError:
                                    pass
                                no_progress_reason[0] = "requester_send_retry"
                                return ""
                            journal_entry["requester_unreachable"] = primary_target
                            cos_msg = msg + "\n[requester %s was not reached after %d attempts]" % (scrub(primary_target, 64), attempts)
                if req_ok:
                    if cos_target and cos_target != primary_target:
                        _send_and_confirm(cos_target, msg, issue, repo, dedup_key=rid)
                else:
                    if not cos_target or not _send_and_confirm(cos_target, cos_msg, issue, repo, dedup_key=rid):
                        try:
                            runner_self._save_delivered_journal(journal_doc, journal_path)
                        except OSError:
                            pass
                        no_progress_reason[0] = "recipient_unreachable"
                        return ""
                    if has_req and primary_target and primary_target != cos_target:
                        _owed = _OWED_ITEMS
                        _owed_key = "job:%s:%s" % (str((record or {}).get("worker") or rcpt.get("work_id") or "worker"), rid)
                        try:
                            _owed.record_owed_item(
                                runner_self.state_dir,
                                _owed_key,
                                post=str(primary_target),
                                what=("finished job %s (%s, result_id=%s)" % (str((record or {}).get("worker") or rcpt.get("work_id") or ""), str(rcpt.get("terminal_state") or ""), rid))[:240],
                                first_failed_at=int(now_s),
                                repo=str(repo or "") or None,
                                message=msg,
                                dedup_key=rid + ":req",
                                issue=issue if isinstance(issue, int) and not isinstance(issue, bool) else None,
                                kind="finished_job",
                            )
                            journal_entry["owed_post_pending"] = primary_target
                        except (_owed.OwedItemsError, OSError) as _oerr:
                            print("exec_supervisor: failed to persist owed item for %s (%s)" % (scrub(primary_target, 64), scrub(str(_oerr), 160)), file=sys.stderr)
                            no_progress_reason[0] = "owed_item_write_failed"
                            return ""
                    primary_target = cos_target
            else:
                _owed = _OWED_ITEMS
                owed_key = "job:%s:%s" % (str((record or {}).get("worker") or rcpt.get("work_id") or "worker"), rid)
                owed_post = reports_to or primary_target

                ok = _send_and_confirm(primary_target, msg, issue, repo, dedup_key=rid)
                if ok:
                    try:
                        _owed.clear_owed_item(runner_self.state_dir, owed_key)
                    except (_owed.OwedItemsError, OSError) as _oerr:
                        print("exec_supervisor: failed to clear owed item %s (%s)" % (scrub(owed_key, 80), scrub(str(_oerr), 160)), file=sys.stderr)
                else:
                    if not last_send_crashed[0] and owed_post and owed_post != cos_agent:
                        try:
                            _owed.record_owed_item(
                                runner_self.state_dir,
                                owed_key,
                                post=str(owed_post),
                                what=("finished job %s (%s, result_id=%s)" % (str((record or {}).get("worker") or rcpt.get("work_id") or ""), str(rcpt.get("terminal_state") or ""), rid))[:240],
                                first_failed_at=int(now_s),
                                repo=str(repo or "") or None,
                                message=msg,
                                dedup_key=rid,
                                issue=issue if isinstance(issue, int) and not isinstance(issue, bool) else None,
                                kind="finished_job",
                            )
                        except (_owed.OwedItemsError, OSError) as _oerr:
                            print("exec_supervisor: failed to persist owed item for %s (%s)" % (scrub(owed_post, 64), scrub(str(_oerr), 160)), file=sys.stderr)
                            journal_doc["delivered"].pop(rid, None)
                            try:
                                runner_self._save_delivered_journal(journal_doc, journal_path)
                            except OSError:
                                pass
                            no_progress_reason[0] = "owed_item_write_failed"
                            return ""
                        # Copy to cos is informational only: NEVER counts as delivery to owed_post and NEVER clears owed_key.
                        if not use_cluster_relay and primary_target != cos_agent:
                            _send_and_confirm(cos_agent, msg, issue, repo, dedup_key=rid + ":cos")
                        # Result is durably saved & verified locally (exec-results + receipt store + owed-items.json);
                        # ACK cloud cursor so a dead post never head-of-line-blocks other posts' results.
                        journal_entry["owed_post_pending"] = owed_post
                        ok = True
                if not ok:
                    journal_doc["delivered"].pop(rid, None)
                    try:
                        runner_self._save_delivered_journal(journal_doc, journal_path)
                    except OSError:
                        pass
                    return ""

            journal_entry["target"] = primary_target
            journal_entry["notice_sent"] = True
            try:
                runner_self._save_delivered_journal(journal_doc, journal_path)
            except OSError as err:
                print("exec_supervisor: failed to mark notice_sent for %s (%s)" % (scrub(rid, 40), type(err).__name__), file=sys.stderr)
                return ""
            if journal_entry.get("objective_issue_comment_pending") is True:
                _attempt_objective_issue_comment(rid, journal_entry)
            # Close the local cloud record (ended_at, state, floor_state, result_id, work_id) when a final result is accepted.
            rcpt_wid = str(rcpt.get("work_id") or "").strip()
            rcpt_idem = str(journal_entry.get("idempotency_key") or rcpt.get("idempotency_key") or "").strip()
            rec_worker = str((record or {}).get("worker") or "").strip()
            if (
                rec_worker
                and (record or {}).get("_cloud_record_persisted", True) is not False
                and not rcpt_wid.endswith(":objective_check")
            ):
                if not _close_cloud_record_from_result(
                    runner_self.state_dir,
                    rec_worker,
                    work_id=rcpt_wid,
                    idempotency_key=rcpt_idem,
                    status=str(rcpt.get("terminal_state") or journal_entry.get("status") or "done"),
                    result_id=rid,
                    ended_at_epoch=journal_entry.get("delivered_at") or now_s,
                    landed_sha=observed_landed_sha,
                    proof_requirement=proof_obj.get("requirement") or "",
                    proof_satisfied=proof_obj.get("satisfied") is True,
                ):
                    no_progress_reason[0] = "record_close_failed"
                    return ""

            delivered_budget[0] += 1
            if getattr(engine, "audit", None) is not None:
                try:
                    engine.audit.append(
                        getattr(engine, "actor", "daemon"),
                        "exec_supervisor.delivered",
                        primary_target,
                        {"result_id": rid, "work_id": rcpt.get("work_id"), "seq": rcpt.get("seq"), "disposition": disp},
                    )
                except Exception:
                    pass
            return disp

        # Step 1: New wakes ALWAYS go first!
        receipt_store = SupervisorReceiptStore(
            os.path.join(self.state_dir, EXEC_SUPERVISOR_RECEIPTS_FILENAME),
            binary=kernel_key[0] or None,
            expected_sha256=kernel_key[1] or None,
        )
        try:
            with SupervisorLoop(
                transport=exec_transport,
                store=receipt_store,
                owner=self.owner,
                supervisor_id=self.supervisor_id,
                generation_provider=lambda: self._active_generation,
                deliver_fn=deliver_fn,
            ) as loop:
                summary = loop.poll_once()
        except SupervisorLockError:
            return {"enabled": True, "skipped": "locked", "delivered": 0, "acked": []}
        except (TransportError, CodecError, KernelError, OSError) as err:
            if isinstance(err, KernelError):
                self._verified_kernel_key = None
            err_code = scrub(getattr(err, "code", type(err).__name__), 60)
            print("exec_supervisor: poll failed (%s)" % scrub(err, 160), file=sys.stderr)
            if isinstance(err, CodecError) and err.code == "invalid_delivery_disposition":
                self._disabled_reason = "invalid_delivery_disposition"
                self._report_disabled(engine, "invalid_delivery_disposition", scrub(err, 160))
                if engine is not None and hasattr(engine, "send"):
                    try:
                        engine.send("switchboard", cos_agent, "[exec_supervisor error] invalid delivery disposition (%s); poller paused to prevent endless retries" % scrub(err, 160))
                    except Exception:
                        pass
                return {"enabled": True, "disabled": True, "error": "invalid_delivery_disposition", "delivered": 0, "acked": []}
            return {"enabled": True, "error": err_code, "delivered": 0, "acked": []}

        # One-time quarantine alerts (per recipient, surviving restarts): notify matched requester AND cos
        # once each about each unreadable receipt (job if readable, seq, reason, raw file path; never "delivered"/"landed").
        try:
            active_q_items = receipt_store.quarantined_for_alerts(self.supervisor_id)
        except Exception:
            active_q_items = []
        def _find_record_by_work_id(wid):
            if not wid:
                return None
            cdir = os.path.join(self.state_dir, "cloud")
            if not os.path.isdir(cdir):
                return None
            for fname in sorted(os.listdir(cdir)):
                if not fname.endswith(".json"):
                    continue
                try:
                    with open(os.path.join(cdir, fname), encoding="utf-8") as _fh:
                        rec_obj = json.load(_fh)
                except Exception:
                    continue
                if isinstance(rec_obj, dict) and str(rec_obj.get("work_id") or "").strip() == wid:
                    return rec_obj
            return None

        if active_q_items and (use_cluster_relay or (engine is not None and hasattr(engine, "send"))):
            for q_item in active_q_items:
                q_seq = int(q_item.get("seq") or 0)
                q_err = scrub(str(q_item.get("error_code") or "invalid_receipt"), 80)
                q_wid = scrub(str(q_item.get("work_id") or "").strip(), 80)
                q_path = str(q_item.get("raw_path") or "").strip()
                q_rec = _find_record_by_work_id(q_wid) if q_wid else None
                q_worker = str(q_rec.get("worker") or "").strip() if isinstance(q_rec, dict) else ""
                q_issue = q_rec.get("issue") if isinstance(q_rec, dict) else None
                q_repo = str(q_rec.get("repo") or "").strip() if isinstance(q_rec, dict) else ""
                q_req = str(q_rec.get("reports_to") or "").strip() if isinstance(q_rec, dict) else ""
                job_desc = ("worker=%s work_id=%s" % (q_worker, q_wid)) if (q_worker and q_wid) else (("work_id=%s" % q_wid) if q_wid else "work_id=unreadable")
                path_desc = (" raw=%s" % q_path) if q_path else ""
                q_msg = (
                    "[exec_supervisor quarantine] unreadable receipt seq=%d (%s, reason=%s);%s "
                    "ACK held until settled (later results still processed)."
                    % (q_seq, job_desc, q_err, path_desc)
                )
                already_alerted = set(str(r) for r in (q_item.get("alerted_recipients") or []))
                targets = []
                if q_req and q_req != cos_agent:
                    targets.append((q_req, "q:%s:%d:req" % (self.supervisor_id, q_seq)))
                targets.append((cos_agent, "q:%s:%d:cos" % (self.supervisor_id, q_seq)))
                for tgt, dkey in targets:
                    if tgt in already_alerted:
                        continue
                    try:
                        if _send_and_confirm(tgt, q_msg, q_issue, q_repo, dedup_key=dkey):
                            if q_seq > 0:
                                receipt_store.mark_quarantined_recipient_alerted(self.supervisor_id, q_seq, tgt)
                            already_alerted.add(tgt)
                    except Exception:
                        pass

        # Rate-limited diagnostic whenever a tick ends with 0 progress despite waiting or quarantined results.
        if (
            int(summary.get("delivered") or 0) == 0
            and not (summary.get("acked") or [])
            and not (summary.get("queued_acks") or [])
        ):
            try:
                waiting = receipt_store.pending_entries(self.owner, self.supervisor_id)
            except Exception:
                waiting = []
            try:
                q_waiting = receipt_store.quarantined_seqs(self.supervisor_id)
            except Exception:
                q_waiting = set()
            if waiting or q_waiting or int(summary.get("fetched") or 0) > 0:
                next_seq_wait = receipt_store.last_acked_seq(self.owner, self.supervisor_id) + 1
                err_tag = ("quarantined:" + ",".join(str(e) for e in (summary.get("errors") or [])[:2])) if (next_seq_wait in q_waiting or (summary.get("errors") or [])) else ""
                self._log_no_progress_rate_limited(next_seq_wait, no_progress_reason[0] or err_tag or "no_contiguous_next_seq")

        # Step 2: Pending artifact retries come AFTER new wakes, at most ONE per tick,
        # guarded per entry so damaged fields or kernel/network/disk errors never raise out of tick().
        if pending_art_doc["pending"] and (use_cluster_relay or (engine is not None and hasattr(engine, "send"))) and time.monotonic() < tick_deadline:
            now_s = int(time.time())
            due_items = []
            damaged_rids = []
            for rid, ent in list(pending_art_doc["pending"].items()):
                try:
                    if not isinstance(ent, dict) or not isinstance(ent.get("rcpt"), dict):
                        raise ValueError("missing or non-dict entry/rcpt")
                    rec_obj = ent.get("record")
                    if rec_obj is not None and not isinstance(rec_obj, dict):
                        raise ValueError("non-dict record")
                    if ent.get("ack_held") is True:
                        continue
                    if not self._pending_artifact_belongs_to_runner(ent, source=source):
                        continue
                    nra = ent.get("next_retry_at", 0)
                    qat = ent.get("queued_at", now_s)
                    att = ent.get("attempts", 1)
                    if (
                        isinstance(nra, bool) or not isinstance(nra, int)
                        or isinstance(qat, bool) or not isinstance(qat, int)
                        or isinstance(att, bool) or not isinstance(att, int)
                        or att < 1
                    ):
                        raise ValueError("invalid integer retry fields")
                    if nra <= now_s:
                        due_items.append((nra, str(rid), ent, qat, att))
                except (TypeError, ValueError) as err:
                    damaged_rids.append((rid, str(err)))
            if damaged_rids:
                for bad_rid, why in damaged_rids:
                    pending_art_doc["pending"].pop(bad_rid, None)
                    print("exec_supervisor: damaged pending artifact entry %s set aside (%s)" % (scrub(bad_rid, 40), scrub(why, 80)), file=sys.stderr)
                self._save_pending_artifacts(pending_art_doc, pending_art_path)
            due_items.sort(key=lambda t: (t[0], t[1]))
            if due_items:
                _, p_rid, p_entry, queued_at, attempts = due_items[0]
                p_rcpt = p_entry["rcpt"]
                p_rec = p_entry.get("record") if isinstance(p_entry.get("record"), dict) else {}
                p_target = str(p_entry.get("target") or cos_agent)

                def _advance_or_end_pending(err_code):
                    """ONE shared function to advance or terminate a failed pending artifact retry."""
                    next_attempts = attempts + 1
                    expired = (now_s - queued_at) >= _EXEC_ARTIFACT_MAX_AGE_S
                    if err_code in _PERMANENT_ARTIFACT_ERRORS or next_attempts >= _EXEC_ARTIFACT_MAX_ATTEMPTS or expired:
                        worker_lbl = str(p_rec.get("worker") or p_rcpt.get("work_id") or "worker")
                        notice = "Floor worker %s (result_id=%s): full text not available (%s)" % (
                            scrub(worker_lbl, 64), scrub(p_rid, 64), scrub(err_code or "expired", 40)
                        )
                        _send_and_confirm(p_target, notice, p_entry.get("issue"), p_entry.get("repo"))
                        pending_art_doc["pending"].pop(p_rid, None)
                    else:
                        delay = min(3600, 30 * (2 ** (next_attempts - 1)))
                        p_entry["attempts"] = next_attempts
                        p_entry["next_retry_at"] = now_s + delay
                        pending_art_doc["pending"][p_rid] = p_entry
                    self._save_pending_artifacts(pending_art_doc, pending_art_path)

                try:
                    art_tr = _short_artifact_transport(tick_deadline)
                    p_arts = p_entry.get("pending_artifacts") if isinstance(p_entry.get("pending_artifacts"), list) else None
                    if art_tr is None:
                        _advance_or_end_pending("tick_budget_exhausted")
                    else:
                        multi_res = fetch_and_save_all_receipt_artifacts(
                            transport=art_tr,
                            rcpt=p_rcpt,
                            dest_dir=results_dir,
                            artifacts=p_arts,
                            permanent_errors=_PERMANENT_ARTIFACT_ERRORS,
                        )
                        saved_p = [x["saved_path"] for x in multi_res["fetched"]]
                        dmg_p = list(multi_res["damaged"])
                        rem_p = list(multi_res["pending"])
                        om_p = list(multi_res["omitted"])
                        errs_p = list(multi_res.get("errors") or [])
                        for err_item in errs_p:
                            print(
                                "exec_supervisor: pending artifact retry error for %s path=%s (%s)"
                                % (scrub(p_rid, 40), scrub(err_item.get("artifact_path") or "", 64), scrub(err_item.get("error") or "fetch_failed", 40)),
                                file=sys.stderr,
                            )
                        if saved_p:
                            j_ent = journal_doc["delivered"].get(p_rid)
                            if isinstance(j_ent, dict):
                                cur_paths = list(j_ent.get("artifact_paths") or [])
                                for sp in saved_p:
                                    if sp not in cur_paths:
                                        cur_paths.append(sp)
                                j_ent["artifact_paths"] = cur_paths
                                try:
                                    self._save_delivered_journal(journal_doc, journal_path)
                                except OSError:
                                    pass
                        if saved_p or dmg_p or om_p:
                            c_sha = ""
                            b_sha = ""
                            for x in multi_res["fetched"]:
                                if x.get("kind") == "git_bundle":
                                    c_sha = c_sha or str(x.get("head_sha") or "")
                                    b_sha = b_sha or str(x.get("base_sha") or "")
                            if not c_sha:
                                c_sha = str(p_rcpt.get("resolved_rev") or "")
                            follow_msg = _format_exec_result_wake(
                                p_rcpt,
                                p_rec,
                                artifact_paths=saved_p,
                                artifact_pending=bool(rem_p),
                                damaged_artifacts=dmg_p,
                                omitted_artifacts=om_p,
                                commit_sha=c_sha,
                                base_sha=b_sha,
                            )
                            sent_ok = _send_and_confirm(p_target, follow_msg, p_entry.get("issue"), p_entry.get("repo"))
                            if sent_ok:
                                if rem_p:
                                    p_entry["pending_artifacts"] = rem_p
                                    _advance_or_end_pending(errs_p[0]["error"] if errs_p else "partial_artifacts_pending")
                                else:
                                    pending_art_doc["pending"].pop(p_rid, None)
                                    self._save_pending_artifacts(pending_art_doc, pending_art_path)
                            else:
                                _advance_or_end_pending("delivery_failed")
                        else:
                            _advance_or_end_pending(errs_p[0]["error"] if errs_p else "fetch_failed")
                except (KernelError, TransportError, CodecError, FloorError, OSError, Exception) as err:
                    if isinstance(err, KernelError):
                        self._verified_kernel_key = None
                    err_name = scrub(getattr(err, "code", None) or type(err).__name__, 40)
                    print("exec_supervisor: pending artifact retry failed for %s (%s); advancing retry" % (scrub(p_rid, 40), err_name), file=sys.stderr)
                    try:
                        _advance_or_end_pending(err_name)
                    except Exception:
                        pass

        # Step 3: Prune saved full-answer files (14d / 500 MB oldest-first, sweep stale .art-*),
        # never removing any file whose wake is still unacked (using shared filename prefix helper).
        try:
            unacked_prefixes = set()
            for ent in receipt_store.pending_entries(self.owner, self.supervisor_id):
                urid = str((ent.get("receipt") or {}).get("result_id") or "")
                if urid:
                    unacked_prefixes.add(artifact_result_prefix(urid))
            for prid in pending_art_doc["pending"]:
                if prid:
                    unacked_prefixes.add(artifact_result_prefix(str(prid)))
            prune_saved_artifacts(results_dir, protected_prefixes=unacked_prefixes)
        except Exception:
            pass
        acked_seqs = set(summary.get("acked") or ())
        if acked_seqs:
            acked_entries = [
                (rid, entry)
                for rid, entry in (journal_doc.get("delivered") or {}).items()
                if isinstance(entry, dict) and entry.get("seq") in acked_seqs
            ]
            acked_wids = [
                str(entry.get("work_id") or "")
                for _rid, entry in acked_entries
                if entry.get("work_id")
            ]
            _prune_acked_exec_specs(self.state_dir, acked_wids)
            from fleetkit.exec_client.kernel import decide_poll_obligation

            for result_id, entry in acked_entries:
                parent_wid = str(entry.get("parent_work_id") or "").strip()
                outcome = str(entry.get("objective_check_outcome") or "").strip()
                if not parent_wid or outcome not in ("met", "missed", "could_not_run", "not_needed"):
                    continue
                parent_record = runner_self._lookup_record_for_work(parent_wid)
                if not isinstance(parent_record, dict):
                    continue
                linked = str(parent_record.get("work_id") or "").strip() == parent_wid
                parent_result = next(
                    (
                        j_ent
                        for j_ent in (journal_doc.get("delivered") or {}).values()
                        if isinstance(j_ent, dict)
                        and str(j_ent.get("work_id") or "").strip() == parent_wid
                    ),
                    None,
                )
                try:
                    obligation = decide_poll_obligation(
                        _objective_poll_raw_facts(
                            parent_record,
                            coding_result_acked=True,
                            parent_result=parent_result,
                            answer={"outcome": outcome, "landed_sha": str(entry.get("landed_sha") or "")},
                            answer_acked=True,
                            objective_result_linked=linked,
                            admission_rejected=False,
                        ),
                        binary=kernel_key[0] or None,
                        expected_sha256=kernel_key[1] or None,
                    )
                except Exception as err:
                    self._log_objective_policy_error_rate_limited(err)
                    continue
                if not obligation["keep_polling"]:
                    _mark_objective_check_acknowledged(
                        self.state_dir,
                        parent_wid,
                        result_id=str(result_id),
                        seq=int(entry.get("seq") or 0),
                        outcome=outcome,
                        landed_sha=str(entry.get("landed_sha") or "").strip(),
                    )
        if "stale_supervisor_generation" in (summary.get("errors") or ()):
            self._disabled_reason = "stale_supervisor_generation"
            self._report_disabled(engine, "stale_supervisor_generation")
            summary["disabled"] = True
            summary["reason"] = self._disabled_reason
        # Step 2b: Retry any pending objective-check issue comments (up to 3 total attempts,
        # checking existing comments for result_id first, never delaying ACKs or next results).
        if time.monotonic() < tick_deadline:
            for rid_c, ent_c in list((journal_doc.get("delivered") or {}).items()):
                if time.monotonic() >= tick_deadline:
                    break
                if rid_c in comment_attempted_this_tick:
                    continue
                if (
                    isinstance(ent_c, dict)
                    and ent_c.get("objective_issue_comment_pending") is True
                    and int(ent_c.get("objective_issue_comment_attempts") or 0) < _MAX_OBJECTIVE_COMMENT_ATTEMPTS
                ):
                    _attempt_objective_issue_comment(rid_c, ent_c)
        # Step 2c: Post delivered Floor Caretaker results/decisions/questions to their tracked GitHub issue once.
        if time.monotonic() < tick_deadline:
            summary["caretaker_issue_posts"] = _post_caretaker_delivered_receipts(
                self.state_dir, journal_doc, engine=engine, tick_deadline=tick_deadline,
                runner=getattr(self, "_gh_runner", None),
            )
        # Step 4: Detect Floor-rejected queued admissions (no receipt) via lookup -> save first as
        # notice_sent=False, wake requester once (retrying pending notices on error/restart),
        # mark notice_sent=True + terminal after successful send, send ZERO ACKs.
        if time.monotonic() < tick_deadline:
            summary["rejected_admissions"] = self._reconcile_rejected_admissions(exec_transport, engine, tick_deadline=tick_deadline, source=source)
        # Step 5: Reconcile active mandate-bound Floor jobs against governance approval events
        # and retry Floor cancellation until Floor confirms terminal state. Always grant a small
        # bounded window even if Step 1 consumed tick_deadline so a receipt stall cannot starve a withdrawal cancel.
        mandate_deadline = max(tick_deadline, time.monotonic() + 2.5)
        summary["mandate_reconciled"] = self._reconcile_mandate_works(exec_transport, source, int(time.time()), tick_deadline=mandate_deadline, engine=engine)
        summary["enabled"] = True
        return summary

    def _record_belongs_to_runner(self, rec, source=None):
        """True iff `rec` belongs to this runner's configured (owner, supervisor_id, environment).
        Foreign records (different environment/owner/supervisor, or legacy staging records without
        ownership fields) are ignored so 'no approval = nothing changes' holds even if old records
        sit in the state folder."""
        if not isinstance(rec, dict) or not is_exec_http(rec):
            return False
        src = self._env if source is None else source
        cfg_owner = str(self.owner or "").strip()
        cfg_sup = str(self.supervisor_id or "").strip()
        cfg_env = (str(src.get("CW_FLOOR_ENVIRONMENT") or "") if isinstance(src, dict) else "").strip() or "production"
        rec_owner = str(rec.get("exec_owner") or "").strip()
        rec_sup = str(rec.get("exec_supervisor_id") or "").strip()
        rec_env = str(rec.get("exec_environment") or "").strip()
        return bool(cfg_owner and cfg_sup and rec_owner == cfg_owner and rec_sup == cfg_sup and rec_env == cfg_env)

    def _reconcile_rejected_admissions(self, exec_transport, engine=None, *, tick_deadline=None, source=None):
        """Reconcile unconfirmed queued admissions without resubmitting work.

        - Binds an exact Floor-confirmed work ID for any exec role, including the durable spec and
          Lean-backed submission store when present.
        - Skips foreign, already admitted, terminal, or saved-result records.
        - Saves a rejection with `notice_sent=False` before notifying and retries it without a repeat lookup.
        - Sends zero ACKs and never submits a work item again.
        """
        from fleetkit.exec_client import SubmissionStore

        records_dir = os.path.join(self.state_dir, "cloud")
        if not os.path.isdir(records_dir):
            return []
        journal_doc, journal_path = self._load_delivered_journal()
        cos_agent = (D["H"].get("COS_AGENT") if isinstance(D["H"], dict) else None) or "chief-of-staff"
        saved_idem_keys = set()
        for k_ent, ent in journal_doc["delivered"].items():
            if not isinstance(ent, dict):
                continue
            if str(ent.get("status") or "") == "rejected" and ent.get("notice_sent") is False:
                continue
            ek = str(ent.get("idempotency_key") or "").strip()
            if ek:
                saved_idem_keys.add(ek)
        noticed = []
        seen_pending_rejections = set()
        for fname in sorted(os.listdir(records_dir)):
            if tick_deadline is not None and time.monotonic() >= tick_deadline:
                break
            if not fname.endswith(".json"):
                continue
            rpath = os.path.join(records_dir, fname)
            try:
                rec = _read_safe_json_obj(rpath, max_bytes=65536)
            except (OSError, ValueError, FloorError) as err:
                _log_exec_record_io_refusal(fname[:-5], err)
                continue
            if not self._record_belongs_to_runner(rec, source=source):
                continue
            idem_key = str(rec.get("exec_idempotency_key") or "").strip()
            if not idem_key:
                continue
            rej_key = "rejected:" + idem_key
            existing_rej = journal_doc["delivered"].get(rej_key)
            if isinstance(existing_rej, dict) and existing_rej.get("notice_sent") is True:
                # The notice fact and settlement proof are independent durability facts.
                # Retry proof only: never re-send a notice or re-lookup after notice_sent.
                try:
                    store = SubmissionStore(os.path.join(str(self.state_dir), "exec-submissions.json"))
                    stored = store.get(str(existing_rej.get("domain_key") or rec.get("exec_domain_key") or ""))
                    needs_ack = not (isinstance(stored, dict) and str(stored.get("settlement_ack") or "").strip())
                    if needs_ack:
                        settled = store.mark_refusal_settled(
                            str(existing_rej.get("domain_key") or rec.get("exec_domain_key") or ""),
                            str(existing_rej.get("spec_sha256") or rec.get("exec_spec_sha256") or ""),
                            str(existing_rej.get("idempotency_key") or idem_key),
                            rej_key,
                            error_code=str(existing_rej.get("error_code") or ""),
                        )
                        existing_rej["settlement_ack_pending"] = not settled
                    else:
                        existing_rej["settlement_ack_pending"] = False
                    self._save_delivered_journal(journal_doc, journal_path)
                except (OSError, ValueError, FloorError, D["CloudError"]):
                    existing_rej["settlement_ack_pending"] = True
                continue
            pending_retry = isinstance(existing_rej, dict) and existing_rej.get("notice_sent") is False
            if pending_retry:
                seen_pending_rejections.add(rej_key)
                # This runner's terminal marker is the durable at-least-once fence and
                # remains eligible after a failed send/crash.  Only a real terminal
                # cancellation/end closes without notification.
                record_state = _exec_rejection_record_state(self.state_dir, rec)
                if record_state == "closed":
                    existing_rej["notice_sent"] = True
                    existing_rej["closed_without_notice"] = True
                    existing_rej["close_reason"] = "record_cancelled_or_ended"
                    try:
                        self._save_delivered_journal(journal_doc, journal_path)
                    except OSError:
                        pass
                    continue
                if record_state in ("removed", "replaced"):
                    existing_rej["notice_sent"] = True
                    existing_rej["closed_without_notice"] = True
                    existing_rej["close_reason"] = "record_%s" % record_state
                    try:
                        self._save_delivered_journal(journal_doc, journal_path)
                    except OSError:
                        pass
                    continue
                if record_state == "unreadable":
                    continue
            if not pending_retry:
                if rec.get("ended_at") or str(rec.get("exec_cancel_state") or "") in ("cancelled", "terminal_preserved"):
                    continue
                # A record with a work ID may still have a missing spec/store bind.
                # Re-observe its exact state so the one binder can finish the durable fence.
                if rej_key in journal_doc["delivered"] or idem_key in saved_idem_keys:
                    # Already has a saved result -> skip lookup!
                    continue
                worker_nm = str(rec.get("worker") or fname[:-5])
                try:
                    obs = _observe_pending_exec_admission(self.state_dir, rec, exec_transport)
                except Exception as _lerr:
                    if is_floor_caretaker(rec):
                        _log_caretaker_lookup_error(worker_nm, _lerr)
                    else:
                        _log_exec_admission_lookup_error(worker_nm, _lerr)
                    continue
                obs_err = str(obs.get("error_code") or "").strip()
                if obs_err and obs.get("lookup_status") != "rejected":
                    _persist_admission_recovery_duty(self.state_dir, rec, obs_err)
                if is_floor_caretaker(rec):
                    if obs_err and obs.get("lookup_status") != "rejected":
                        _log_caretaker_lookup_error(worker_nm, obs_err)
                    else:
                        _log_caretaker_lookup_recovered(worker_nm)
                elif obs_err and obs.get("lookup_status") != "rejected":
                    _log_exec_admission_lookup_error(worker_nm, obs_err)
                else:
                    _log_exec_admission_lookup_recovered(worker_nm)
                confirmed_wid = str(obs.get("work_id") or "").strip()
                if confirmed_wid and obs.get("lookup_status") == "admitted":
                    refusal = []
                    if _persist_confirmed_exec_work_id(
                        self.state_dir, worker_nm, idem_key, confirmed_wid,
                        domain_key=str(rec.get("exec_domain_key") or ""),
                        spec_sha256=str(rec.get("exec_spec_sha256") or ""),
                        admitted_lookup=obs.get("lookup") if isinstance(obs.get("lookup"), dict) else None,
                        expected_record=rec, refusal_out=refusal,
                    ):
                        bound_rec = dict(rec)
                        bound_rec["work_id"] = confirmed_wid
                        _persist_admission_recovery_duty(
                            self.state_dir, bound_rec, "incomplete_admission_binding", resolved=True,
                        )
                    else:
                        _persist_admission_recovery_duty(
                            self.state_dir, rec,
                            str((refusal or ["incomplete_admission_binding"])[0]),
                        )
                    continue
                if obs.get("lookup_status") != "rejected" or not obs.get("is_terminal") or obs.get("receipt") is not None:
                    continue
                err_code = str(obs.get("error_code") or "rejected")
                worker_name = str(rec.get("worker") or fname[:-5])
                target = str(rec.get("reports_to") or "").strip() or cos_agent
                # 1) Save durably as notice_sent=False BEFORE waking requester so crashes/send-errors retry safely.
                existing_rej = {
                    "disposition": "rejected",
                    "work_id": "",
                    "idempotency_key": idem_key,
                    "worker": worker_name,
                    "seq": 0,
                    "target": target,
                    "delivered_at": int(time.time()),
                    "status": "rejected",
                    "notice_sent": False,
                    "resolved_rev": str(obs.get("resolved_rev") or ""),
                    "landed_sha": "",
                    "proof_satisfied": False,
                    "summary": "",
                    "error_code": err_code,
                    "client_label": str(rec.get("exec_client_label") or ""),
                    "runtime_id": str(rec.get("runtime_id") or ""),
                    "domain_key": str(rec.get("exec_domain_key") or ""),
                    "spec_sha256": str(rec.get("exec_spec_sha256") or ""),
                    "owner": str(rec.get("exec_owner") or ""),
                    "supervisor_id": str(rec.get("exec_supervisor_id") or ""),
                    "environment": str(rec.get("exec_environment") or ""),
                    "artifact_paths": [],
                }
                journal_doc["delivered"][rej_key] = existing_rej
                try:
                    self._save_delivered_journal(journal_doc, journal_path)
                except OSError:
                    journal_doc["delivered"].pop(rej_key, None)
                    continue
            else:
                err_code = str(existing_rej.get("error_code") or "rejected")
                worker_name = str(existing_rej.get("worker") or rec.get("worker") or fname[:-5])
                target = str(existing_rej.get("target") or rec.get("reports_to") or "").strip() or cos_agent

            # 2) Wake requester once with typed reason (NO ACK sent — there is no receipt or seq).
            # The exact record is terminal before any outside effect; CAS/lock prevents a cancellation,
            # removal, or same-name replacement from being resurrected by this stale tick.
            try:
                terminal_saved = _persist_exec_rejection_terminal(self.state_dir, rec)
            except (OSError, ValueError, FloorError, D["CloudError"]):
                print("exec_supervisor: rejection record lock refused for %s; continuing" % scrub(worker_name, 48), file=sys.stderr)
                terminal_saved = False
            if not terminal_saved:
                record_state = _exec_rejection_record_state(self.state_dir, rec)
                if record_state in ("closed", "removed", "replaced"):
                    existing_rej["notice_sent"] = True
                    existing_rej["closed_without_notice"] = True
                    existing_rej["close_reason"] = "record_%s" % record_state
                    try:
                        self._save_delivered_journal(journal_doc, journal_path)
                    except OSError:
                        pass
                continue
            # If engine.send raises (or process crashed before here), notice_sent remains False and will retry!
            send_ok = False
            if engine is not None and hasattr(engine, "send"):
                try:
                    engine.send(
                        "switchboard",
                        target,
                        "[floor rejected] worker=%s: Floor rejected admission (%s); nothing was resent" % (scrub(worker_name, 48), scrub(err_code, 80)),
                        issue=rec.get("exec_mandate_issue") or rec.get("issue"),
                        repo=rec.get("exec_mandate_repo") or rec.get("repo"),
                    )
                    send_ok = True
                except Exception:
                    send_ok = False
            if send_ok:
                existing_rej["notice_sent"] = True
                existing_rej["settlement_ack_pending"] = True
                try:
                    self._save_delivered_journal(journal_doc, journal_path)
                    # The durable notice is the production settlement proof that permits
                    # later capacity compaction to a compact refusal tombstone.
                    try:
                        from fleetkit.exec_client import SubmissionStore
                        settled = SubmissionStore(os.path.join(str(self.state_dir), "exec-submissions.json")).mark_refusal_settled(
                            str(existing_rej.get("domain_key") or rec.get("exec_domain_key") or ""),
                            str(existing_rej.get("spec_sha256") or rec.get("exec_spec_sha256") or ""),
                            str(idem_key), rej_key,
                            error_code=str(err_code),
                        )
                        if settled:
                            existing_rej["settlement_ack_pending"] = False
                            self._save_delivered_journal(journal_doc, journal_path)
                    except Exception as err:
                        print("exec_supervisor: refusal settlement proof not saved for %s (%s)" %
                              (scrub(worker_name, 48), scrub(type(err).__name__, 40)), file=sys.stderr)
                except OSError:
                    pass
                noticed.append({"worker": worker_name, "idempotency_key": idem_key, "error_code": err_code})
        # Positive-evidence sweep: never infer removal from "not visited". Deadline,
        # unreadable files, and foreign ownership retain the journal. Exact worker-name
        # lookup proves removed/replaced without assuming records skipped by this tick.
        journal_changed = False
        for rejection_key, rejection in list(journal_doc["delivered"].items()):
            if not (isinstance(rejection, dict) and str(rejection.get("status") or "") == "rejected"
                    and rejection.get("notice_sent") is False):
                continue
            if str(rejection.get("owner") or "") not in ("", self.owner):
                continue
            expected = {
                "worker": str(rejection.get("worker") or ""),
                "runtime_id": str(rejection.get("runtime_id") or ""),
                "exec_idempotency_key": str(rejection.get("idempotency_key") or ""),
                "exec_domain_key": str(rejection.get("domain_key") or ""),
                "exec_spec_sha256": str(rejection.get("spec_sha256") or ""),
                "exec_owner": str(rejection.get("owner") or ""),
                "exec_supervisor_id": str(rejection.get("supervisor_id") or ""),
                "exec_environment": str(rejection.get("environment") or ""),
            }
            state = _exec_rejection_record_state(self.state_dir, expected)
            if state in ("removed", "replaced"):
                rejection["notice_sent"] = True
                rejection["closed_without_notice"] = True
                rejection["close_reason"] = "record_%s" % state
                journal_changed = True
        if journal_changed:
            try:
                self._save_delivered_journal(journal_doc, journal_path)
            except OSError:
                pass
        return noticed

    def _confirmed_acked_keys(self):
        """Return confirmed coding keys plus ACKed linked objective answers.

        Every item is present locally in exec-delivered-results.json AND ACK-confirmed by the
        remote cursor (`seq <= last_acked_seq`). Never matches by worker name (which can be reused).
        """
        from fleetkit.exec_client import SupervisorReceiptStore
        store_path = os.path.join(self.state_dir, EXEC_SUPERVISOR_RECEIPTS_FILENAME)
        confirmed_seq = 0
        if os.path.isfile(store_path):
            try:
                confirmed_seq = int(SupervisorReceiptStore(store_path).last_acked_seq(self.owner, self.supervisor_id) or 0)
            except Exception:
                confirmed_seq = 0
        confirmed_wids = set()
        confirmed_idems = set()
        confirmed_objective_answers = {}
        delivered_doc = _read_delivered_journal_doc(self.state_dir)
        if isinstance(delivered_doc, dict) and isinstance(delivered_doc.get("delivered"), dict):
            for result_id, ent in delivered_doc["delivered"].items():
                if _terminal_delivered_at_boundary(ent):
                    wid_done = str(ent.get("work_id") or "").strip()
                    idem_done = str(ent.get("idempotency_key") or "").strip()
                    seq_done = int(ent.get("seq") or 0)
                    if confirmed_seq > 0 and seq_done > 0 and seq_done <= confirmed_seq:
                        if wid_done:
                            confirmed_wids.add(wid_done)
                        if idem_done:
                            confirmed_idems.add(idem_done)
                        parent_wid = str(ent.get("parent_work_id") or "").strip()
                        objective_outcome = str(ent.get("objective_check_outcome") or "").strip()
                        if parent_wid and objective_outcome in ("met", "missed", "could_not_run", "not_needed"):
                            confirmed_objective_answers.setdefault(parent_wid, []).append({
                                "result_id": str(result_id),
                                "seq": seq_done,
                                "outcome": objective_outcome,
                                "landed_sha": str(ent.get("landed_sha") or "").strip(),
                            })
        return confirmed_wids, confirmed_idems, confirmed_objective_answers

    def _pending_artifact_belongs_to_runner(self, ent, source=None):
        """True iff a pending artifact entry in exec-pending-artifacts.json belongs to THIS
        runner's configured (owner, supervisor_id, environment). Foreign runner entries never
        keep this runner polling and are never retried by this runner."""
        if not isinstance(ent, dict) or not isinstance(ent.get("rcpt"), dict):
            return False
        src = self._env if source is None else source
        cfg_owner = str(self.owner or "").strip()
        cfg_sup = str(self.supervisor_id or "").strip()
        cfg_env = (str(src.get("CW_FLOOR_ENVIRONMENT") or "") if isinstance(src, dict) else "").strip() or "production"
        rcpt = ent["rcpt"]
        ent_owner = str(ent.get("owner") or rcpt.get("owner") or "").strip()
        ent_sup = str(ent.get("supervisor_id") or rcpt.get("supervisor_id") or "").strip()
        rec_obj = ent.get("record") if isinstance(ent.get("record"), dict) else {}
        ent_env = str(ent.get("environment") or rec_obj.get("exec_environment") or "").strip()
        if not (cfg_owner and cfg_sup and ent_owner == cfg_owner and ent_sup == cfg_sup):
            return False
        if ent_env and ent_env != cfg_env:
            return False
        return True

    def _has_active_exec_works(self, source=None):
        """True iff at least one exec_transport=queue/http record belonging to THIS runner's
        (owner, supervisor_id, environment) still has a coding or linked-objective custody
        obligation, OR a receipt/artifact remains unacked."""
        from fleetkit.exec_client import SupervisorReceiptStore
        source_map = self._env if source is None else source
        store_path = os.path.join(self.state_dir, EXEC_SUPERVISOR_RECEIPTS_FILENAME)
        if os.path.isfile(store_path):
            try:
                if SupervisorReceiptStore(store_path).pending_entries(self.owner, self.supervisor_id):
                    return True
            except Exception:
                pass
        pending_doc = _read_safe_json_obj(os.path.join(self.state_dir, "exec-pending-artifacts.json"), max_bytes=2 * 1024 * 1024)
        pending_map = pending_doc.get("pending") if isinstance(pending_doc, dict) and isinstance(pending_doc.get("pending"), dict) else {}
        for ent in pending_map.values():
            if self._pending_artifact_belongs_to_runner(ent, source=source):
                return True
        records_dir = os.path.join(self.state_dir, "cloud")
        if not os.path.isdir(records_dir):
            return False
        delivered_doc = _read_delivered_journal_doc(self.state_dir)
        delivered_map = delivered_doc.get("delivered") if isinstance(delivered_doc, dict) and isinstance(delivered_doc.get("delivered"), dict) else {}
        for ent in delivered_map.values():
            if (
                isinstance(ent, dict)
                and ent.get("objective_issue_comment_pending") is True
                and int(ent.get("objective_issue_comment_attempts") or 0) < _MAX_OBJECTIVE_COMMENT_ATTEMPTS
            ):
                return True
        for fname in os.listdir(records_dir):
            if not fname.endswith(".json"):
                continue
            rec = _read_safe_json_obj(os.path.join(records_dir, fname), max_bytes=65536)
            if not self._record_belongs_to_runner(rec, source=source):
                continue
            idem_key = str(rec.get("exec_idempotency_key") or "").strip()
            rej_ent = delivered_map.get("rejected:" + idem_key) if idem_key else None
            if isinstance(rej_ent, dict) and rej_ent.get("notice_sent") is False:
                return True
            objective_registered = bool(
                str(rec.get("exec_objective_check_status") or "") in ("registered", "acknowledged")
                or str(rec.get("exec_objective_check_sha256") or "").strip()
            )
            if str(rec.get("exec_cancel_state") or "") in ("cancelled", "terminal_preserved") and not objective_registered:
                continue
            rec_wid = str(rec.get("work_id") or "").strip()
            try:
                obligation = _objective_lifecycle_poll_obligation(
                    self.state_dir, rec, delivered_map=delivered_map, source=source_map
                )
            except Exception as err:
                self._log_objective_policy_error_rate_limited(err)
                return True
            if obligation["keep_polling"]:
                return True
            discharged_answer = obligation.get("discharged_answer")
            if (
                discharged_answer
                and discharged_answer.get("outcome") in _OBJECTIVE_OUTCOMES
                and str(rec.get("exec_objective_check_status") or "") == "registered"
                and not _mark_objective_check_acknowledged(
                    self.state_dir,
                    rec_wid,
                    result_id=str(discharged_answer.get("result_id") or ""),
                    seq=int(discharged_answer.get("seq") or 0),
                    outcome=str(discharged_answer.get("outcome") or ""),
                    landed_sha=str(discharged_answer.get("landed_sha") or ""),
                )
            ):
                return True
            continue
        return False

    def _reconcile_mandate_works(self, exec_transport, source, now_epoch_s, *, tick_deadline=None, gh_runner=None, engine=None, min_poll_gap_s=_MANDATE_ISSUE_POLL_MIN_GAP_S, monotonic_fn=None):
        """Scan active exec_transport=http/queue records carrying an approval client_label and drive
        compiled-Lean `exec.mandate_running_action` + Floor cancel retries.
        Decides PER RECORD (label + approval issue), so per-launch mandate jobs are watched even when
        CW_FLOOR_REQUIRE_MANDATE is unset globally.
        - Skips records ONLY when their work_id has a saved terminal result AND ACK is confirmed by the cursor.
        - Reads each (mandate_repo, mandate_issue) at most once per tick and at most once per `min_poll_gap_s` (30s).
        - Per-job comment-read failures are isolated and bounded so one failed read never slows or blocks other jobs."""
        provider = MANDATE_EVENTS_PROVIDER
        comments_file = (source.get("CW_MANDATE_COMMENTS_FILE") or "").strip()
        gh_mandate_on = (source.get("CW_FLOOR_REQUIRE_MANDATE") or "").strip().lower() in ("1", "true", "yes")
        records_dir = os.path.join(self.state_dir, "cloud")
        if not os.path.isdir(records_dir):
            return []
        # Skip ONLY records whose terminal result is BOTH saved AND ACK-confirmed by the cursor
        # (if no receipt store exists yet, fall back to saved terminal status only when confirmed_seq > 0).
        terminal_work_ids, terminal_idem_keys, _confirmed_objective_answers = self._confirmed_acked_keys()
        if not os.path.isfile(os.path.join(self.state_dir, EXEC_SUPERVISOR_RECEIPTS_FILENAME)):
            # Backward-compatible for unit tests without a SupervisorReceiptStore file:
            delivered_doc = _read_delivered_journal_doc(self.state_dir)
            if isinstance(delivered_doc, dict) and isinstance(delivered_doc.get("delivered"), dict):
                for ent in delivered_doc["delivered"].values():
                    if _terminal_delivered_at_boundary(ent):
                        wid_done = str(ent.get("work_id") or "").strip()
                        idem_done = str(ent.get("idempotency_key") or "").strip()
                        if wid_done:
                            terminal_work_ids.add(wid_done)
                        if idem_done:
                            terminal_idem_keys.add(idem_done)
        authors_raw = (source.get("CW_MANDATE_COMMENT_AUTHORS") or "").strip()
        allowed_authors = {a.strip() for a in authors_raw.split(",") if a.strip()} if authors_raw else None
        gh_bin = (source.get("CW_GH_BIN") or "gh").strip() or "gh"
        mono = time.monotonic if monotonic_fn is None else monotonic_fn
        tick_issue_cache = {}
        results = []
        for fname in sorted(os.listdir(records_dir)):
            if tick_deadline is not None and time.monotonic() >= tick_deadline:
                break
            if not fname.endswith(".json"):
                continue
            rpath = os.path.join(records_dir, fname)
            try:
                rec = _read_safe_json_obj(rpath, max_bytes=65536)
            except (OSError, ValueError, FloorError) as err:
                _log_exec_record_io_refusal(fname[:-5], err)
                continue
            if not isinstance(rec, dict) or not is_exec_http(rec):
                continue
            mid, ver = _parse_client_label_mandate(rec.get("exec_client_label"))
            if not mid or ver <= 0:
                continue
            has_record_mandate_issue = bool(str(rec.get("exec_mandate_repo") or "").strip()) and isinstance(rec.get("exec_mandate_issue") or rec.get("issue"), int)
            if provider is None and not comments_file and not gh_mandate_on:
                if not (has_record_mandate_issue and self._record_belongs_to_runner(rec, source=source)):
                    continue
            if str(rec.get("exec_cancel_state") or "") in ("cancelled", "terminal_preserved"):
                continue
            rec_wid = str(rec.get("work_id") or "").strip()
            rec_idem = str(rec.get("exec_idempotency_key") or "").strip()
            if (rec_wid and rec_wid in terminal_work_ids) or (rec_idem and rec_idem in terminal_idem_keys):
                continue
            fresh_read = True
            try:
                if provider is not None:
                    m_state = provider(rec, source)
                elif comments_file:
                    # CW_MANDATE_COMMENTS_FILE is local test-only; production reads comments from GitHub.
                    raw_comments = D["parse_bounded"](Path(comments_file).read_text(encoding="utf-8"))
                    m_state = parse_mandate_issue_comments(raw_comments, expected_comment_authors=allowed_authors)
                else:
                    m_repo = str(rec.get("exec_mandate_repo") or rec.get("repo") or "").strip()
                    m_issue = rec.get("exec_mandate_issue") or rec.get("issue")
                    m_issue_int = int(m_issue) if isinstance(m_issue, int) and not isinstance(m_issue, bool) else 0
                    cache_key = (m_repo, m_issue_int)
                    if cache_key in tick_issue_cache:
                        m_state, fresh_read = tick_issue_cache[cache_key]
                    else:
                        now_m = mono()
                        cached_entry = self._mandate_issue_cache.get(cache_key)
                        if cached_entry is not None and (now_m - cached_entry[0]) < float(min_poll_gap_s):
                            m_state = cached_entry[1]
                            fresh_read = False
                        else:
                            rem = _GH_MANDATE_READ_TIMEOUT_S if tick_deadline is None else min(_GH_MANDATE_READ_TIMEOUT_S, max(0.2, tick_deadline - time.monotonic()))
                            eff_gh, eff_env, eff_runner = _resolve_intents_gh(engine, m_repo, gh_bin=gh_bin, runner=gh_runner)
                            _body, gh_comments = _fetch_github_issue_and_comments(m_repo, m_issue_int, gh_bin=eff_gh, timeout_s=rem, runner=eff_runner, gh_env=eff_env)
                            m_state = parse_mandate_issue_comments(gh_comments, expected_comment_authors=allowed_authors)
                            self._mandate_issue_cache[cache_key] = (now_m, m_state)
                            fresh_read = True
                        tick_issue_cache[cache_key] = (m_state, fresh_read)
                lookup = str((m_state or {}).get("lookup") or "unreadable")
                events = list((m_state or {}).get("events") or [])
            except Exception:
                lookup, events, fresh_read = "unreadable", [], True
            u_key = (str(rec.get("worker") or ""), mid, ver)
            if lookup == "unreadable":
                if fresh_read:
                    u_cnt = self._mandate_unreadable_counts.get(u_key, 0) + 1
                    self._mandate_unreadable_counts[u_key] = u_cnt
                    if u_cnt >= 3 and u_key not in self._mandate_unreadable_alerted and engine is not None and hasattr(engine, "send"):
                        self._mandate_unreadable_alerted.add(u_key)
                        alert_recipient = _mandate_alert_recipient(rec, self.supervisor_id)
                        u_repo = str(rec.get("exec_mandate_repo") or rec.get("repo") or "").strip()
                        u_issue = rec.get("exec_mandate_issue") or rec.get("issue")
                        u_issue_lbl = "%s#%s" % (scrub(u_repo, 80), scrub(u_issue, 20)) if u_repo and u_issue else scrub(u_issue or "unknown", 20)
                        try:
                            engine.send(
                                "switchboard",
                                alert_recipient,
                                "[mandate approval unreadable] worker=%s issue=%s: approval cannot be read; a withdrawal would not stop this job"
                                % (scrub(rec.get("worker"), 40), u_issue_lbl),
                                issue=u_issue,
                                repo=u_repo or None,
                            )
                        except Exception:
                            pass
            else:
                self._mandate_unreadable_counts.pop(u_key, None)
                self._mandate_unreadable_alerted.discard(u_key)
            try:
                expected_rec = dict(rec)
                bound_wid = [str(expected_rec.get("work_id") or "").strip()]
                def save_mandate_fields(updated):
                    wid = str(updated.get("work_id") or "").strip()
                    old_wid = str(expected_rec.get("work_id") or "").strip()
                    if wid and wid != old_wid and wid != bound_wid[0]:
                        refusal = []
                        bound = _persist_confirmed_exec_work_id(
                            self.state_dir,
                            str(expected_rec.get("worker") or ""),
                            str(expected_rec.get("exec_idempotency_key") or ""),
                            wid,
                            domain_key=str(expected_rec.get("exec_domain_key") or ""),
                            spec_sha256=str(expected_rec.get("exec_spec_sha256") or ""),
                            expected_record=expected_rec, refusal_out=refusal,
                        )
                        if bound != wid:
                            raise D["CloudError"]("mandate work_id bind refused (%s)" % ((refusal or ["work_id_bind_failed"])[0]))
                        bound_wid[0] = wid
                        # The bind rotated the generation token. Every later owned-field
                        # save in this reconciliation starts from that exact fresh record.
                        refreshed = _read_safe_json_obj(
                            os.path.join(self.state_dir, "cloud", str(expected_rec.get("worker") or "") + ".json"),
                            max_bytes=D["RECORD_MAX"],
                        )
                        if not isinstance(refreshed, dict):
                            raise D["CloudError"]("mandate record disappeared after work_id bind")
                        expected_rec.clear()
                        expected_rec.update(refreshed)
                    def owned(fresh):
                        fields = {}
                        if "exec_cancel_state" in updated:
                            fields.update(_monotonic_exec_cancel_fields(
                                fresh,
                                updated.get("exec_cancel_state"),
                                reason_kind=str(updated.get("exec_cancel_reason_kind") or ""),
                                reason=str(updated.get("exec_cancel_reason") or ""),
                            ))
                        else:
                            for key in ("exec_cancel_reason_kind", "exec_cancel_reason"):
                                if key in updated:
                                    fields[key] = updated[key]
                        return fields
                    saved, why = _merge_cloud_record(self.state_dir, expected_rec, owned)
                    if not saved:
                        raise D["CloudError"]("mandate record was not saved (%s)" % why)
                    refreshed = _read_safe_json_obj(
                        os.path.join(self.state_dir, "cloud", str(expected_rec.get("worker") or "") + ".json"),
                        max_bytes=D["RECORD_MAX"],
                    )
                    if not isinstance(refreshed, dict):
                        raise D["CloudError"]("mandate record disappeared after owned-field save")
                    expected_rec.clear()
                    expected_rec.update(refreshed)

                def bind_mandate_work_id(wid, exact_lookup):
                    refusal = []
                    bound = _persist_confirmed_exec_work_id(
                        self.state_dir,
                        str(expected_rec.get("worker") or ""),
                        str(expected_rec.get("exec_idempotency_key") or ""),
                        wid,
                        domain_key=str(expected_rec.get("exec_domain_key") or ""),
                        spec_sha256=str(expected_rec.get("exec_spec_sha256") or ""),
                        admitted_lookup=exact_lookup,
                        expected_record=expected_rec, refusal_out=refusal,
                    )
                    if bound != wid:
                        raise D["CloudError"](
                            "mandate work_id bind refused (%s)"
                            % ((refusal or ["work_id_bind_failed"])[0])
                        )
                    bound_wid[0] = wid
                    refreshed = _read_safe_json_obj(
                        os.path.join(self.state_dir, "cloud", str(expected_rec.get("worker") or "") + ".json"),
                        max_bytes=D["RECORD_MAX"],
                    )
                    if not isinstance(refreshed, dict):
                        raise D["CloudError"]("mandate record disappeared after work_id bind")
                    expected_rec.clear()
                    expected_rec.update(refreshed)

                out = reconcile_mandate_running_work(
                    rec,
                    lookup=lookup,
                    events=events,
                    mandate_id=mid,
                    grant_version=ver,
                    now_epoch_s=now_epoch_s,
                    transport=exec_transport,
                    save_record=save_mandate_fields,
                    bind_work_id=bind_mandate_work_id,
                )
                self._mandate_cancel_alerted.discard((str(rec.get("worker") or ""), mid, ver))
                results.append({"worker": rec.get("worker"), "mandate_id": mid, "grant_version": ver, "confirmed": out["confirmed"], "issue_cancel": out["action"]["issue_cancel"]})
            except Exception as err:
                err_txt = scrub(err, 140)
                print("exec_supervisor: mandate reconcile failed for %s (%s)" % (scrub(rec.get("worker"), 40), err_txt), file=sys.stderr)
                alert_key = (str(rec.get("worker") or ""), mid, ver)
                if alert_key not in self._mandate_cancel_alerted and engine is not None and hasattr(engine, "send"):
                    self._mandate_cancel_alerted.add(alert_key)
                    alert_recipient = _mandate_alert_recipient(rec, self.supervisor_id)
                    try:
                        engine.send(
                            "switchboard",
                            alert_recipient,
                            "[mandate cancel error] worker=%s mandate=%s.v%d could not send/confirm cancel: %s" % (scrub(rec.get("worker"), 40), mid, ver, err_txt),
                            issue=rec.get("exec_mandate_issue") or rec.get("issue"),
                            repo=rec.get("exec_mandate_repo") or rec.get("repo"),
                        )
                    except Exception:
                        pass
        return results

def close_exec_supervisor(engine):
    """Release any held `ExecSupervisorRunner` lock attached to `engine`."""
    runner = getattr(engine, "_exec_supervisor_runner", None) if engine is not None else None
    if runner is not None:
        runner.close()
        engine._exec_supervisor_runner = None
        engine._exec_supervisor_key = None

def _read_floor_settings_copy():
    """Read cloud.env into a fresh dict copy of os.environ WITHOUT mutating os.environ.
    Used by the daemon's exec_supervisor_tick so cloud.env settings never leak into other
    daemon passes (cloud_watch_tick, cloud_end_tick, land_report, child processes) and a
    missing or broken cloud.env never stops other deliveries."""
    copy = dict(os.environ)
    try:
        lib_fn = D["_lib"] if D is not None else None
    except (KeyError, TypeError):
        lib_fn = None
    if callable(lib_fn):
        try:
            lib_fn().apply_settings(env=copy)
        except Exception as err:
            print("exec_supervisor: settings file unreadable (%s); using process environment" % scrub(type(err).__name__, 40), file=sys.stderr)
    return copy


def _caretaker_runner_envs(state_dir, base_source):
    """Discover extra `(key, ct_env, lock_name)` identities for Floor Caretaker records
    belonging to the same environment as `base_source` (e.g. `production` service handles
    `production` Caretakers like `sup-prod-caretaker`, while ignoring `staging` records).
    Includes cancelled Caretakers until their terminal receipt is delivered in exec-delivered-results.json."""
    records_dir = os.path.join(str(state_dir), "cloud")
    if not os.path.isdir(records_dir):
        return []
    delivered_wids = set()
    delivered_idems = set()
    try:
        jdoc = _read_delivered_journal_doc(state_dir)
    except (FloorError, OSError, ValueError, UnicodeError) as err:
        print("exec_supervisor: caretaker discovery skipped unreadable delivered journal (%s)" % scrub(type(err).__name__, 40), file=sys.stderr)
        return []
    if isinstance(jdoc, dict) and isinstance(jdoc.get("delivered"), dict):
        for ent in jdoc["delivered"].values():
            if not isinstance(ent, dict):
                continue
            w = str(ent.get("work_id") or "").strip()
            ik = str(ent.get("idempotency_key") or "").strip()
            if w:
                delivered_wids.add(w)
            if ik:
                delivered_idems.add(ik)
    prim_owner, prim_sup = _exec_supervisor_identity(base_source)
    base_env = (str(base_source.get("CW_FLOOR_ENVIRONMENT") or "") if isinstance(base_source, dict) else "").strip() or "production"
    seen = set()
    out = []
    for fname in sorted(os.listdir(records_dir)):
        if not fname.endswith(".json"):
            continue
        try:
            rec = _read_safe_json_obj(os.path.join(records_dir, fname), max_bytes=65536)
        except (FloorError, OSError, ValueError, UnicodeError) as err:
            print("exec_supervisor: caretaker discovery skipped unreadable record %s (%s)" % (scrub(fname, 80), scrub(type(err).__name__, 40)), file=sys.stderr)
            continue
        if not isinstance(rec, dict) or not is_floor_caretaker(rec) or not is_exec_http(rec):
            continue
        cstate = str(rec.get("exec_cancel_state") or "")
        if cstate in ("cancelled", "terminal_preserved"):
            rwid = str(rec.get("work_id") or "").strip()
            rik = str(rec.get("exec_idempotency_key") or "").strip()
            if (rwid and rwid in delivered_wids) or (rik and rik in delivered_idems):
                continue
        rec_owner = str(rec.get("exec_owner") or "").strip()
        rec_sup = str(rec.get("exec_supervisor_id") or "").strip()
        rec_env = str(rec.get("exec_environment") or "").strip()
        if not rec_owner or not rec_sup or rec_env != base_env:
            continue
        if (rec_owner, rec_sup, rec_env) == (prim_owner, prim_sup, base_env):
            continue
        rec_q = str(rec.get("floor_queue_url") or "").strip()
        rec_b = str(rec.get("floor_blob_url") or "").strip()
        ident = (str(state_dir), (base_source.get("CW_FLOOR_EXEC_BASE_URL") or "").strip(), rec_owner, rec_sup, rec_env, rec_q, rec_b)
        if ident in seen:
            continue
        seen.add(ident)
        ct_env = _caretaker_env_from_record(rec, base_source)
        lock_tag = hashlib.sha256(("%s:%s:%s" % (rec_owner, rec_sup, rec_env)).encode("utf-8")).hexdigest()[:12]
        out.append((ident, ct_env, "exec-supervisor-%s.lock" % lock_tag))
    return out


def _utc_iso_from_epoch(epoch):
    try:
        ts = float(epoch)
    except (TypeError, ValueError):
        ts = time.time()
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


_CLOUD_RECORD_IDENTITY_FIELDS = (
    "worker", "exec_idempotency_key", "exec_owner", "exec_supervisor_id", "exec_environment",
    "runtime_id", "session",
)


def _same_cloud_record_identity(record, expected_record, *, confirmed_work_id=""):
    """Compare launch identity, allowing only one network-confirmed empty-to-bound work ID."""
    if not isinstance(record, dict) or not isinstance(expected_record, dict):
        return False
    if any(record.get(field) != expected_record.get(field) for field in _CLOUD_RECORD_IDENTITY_FIELDS):
        return False
    expected_wid = str(expected_record.get("work_id") or "").strip()
    fresh_wid = str(record.get("work_id") or "").strip()
    confirmed_wid = str(confirmed_work_id or "").strip()
    if expected_wid:
        return fresh_wid == expected_wid
    return fresh_wid == "" or (confirmed_wid and fresh_wid == confirmed_wid)


def _confirmed_lifecycle_work_id(expected_record, result):
    """Return (exact, work_id) for lifecycle replies; never authorize unrelated binding."""
    expected_wid = str(expected_record.get("work_id") or "").strip()
    expected_idem = str(expected_record.get("exec_idempotency_key") or "").strip()
    candidates = []
    if isinstance(result, dict):
        reply_idem = str(result.get("idempotency_key") or "").strip()
        if reply_idem and reply_idem != expected_idem:
            return False, expected_wid
        for source in (result, result.get("http"), result.get("lookup")):
            if not isinstance(source, dict):
                continue
            source_idem = str(source.get("idempotency_key") or "").strip()
            if source_idem and source_idem != expected_idem:
                return False, expected_wid
            candidate = str(source.get("work_id") or "").strip()
            if candidate:
                candidates.append(candidate)
    if expected_wid:
        return all(candidate == expected_wid for candidate in candidates), expected_wid
    if not candidates:
        return True, ""
    if not expected_idem or len(set(candidates)) != 1:
        return False, ""
    # A binding is confirmed only by a reply that also ties it to the original exact key.
    keyed = bool(str(result.get("idempotency_key") or "").strip() == expected_idem) if isinstance(result, dict) else False
    if isinstance(result, dict) and isinstance(result.get("lookup"), dict):
        keyed = keyed or str(result["lookup"].get("idempotency_key") or "").strip() == expected_idem
    if isinstance(result, dict) and isinstance(result.get("http"), dict):
        keyed = keyed or str(result["http"].get("idempotency_key") or "").strip() == expected_idem
    return keyed, candidates[0] if keyed else ""


def _cloud_record_path_state(path, expected_record):
    """Return ``(state_dir, worker)`` only for this state directory's cloud record path."""
    path = os.path.abspath(os.fspath(path))
    worker = str((expected_record or {}).get("worker") or "").strip()
    cloud_dir = os.path.dirname(path)
    if not worker or os.path.basename(path) != worker + ".json" or os.path.basename(cloud_dir) != "cloud":
        return "", ""
    return os.path.dirname(cloud_dir), worker


def _remove_cloud_record_if_expected(path, expected_record, *, confirmed_work_id=""):
    """Delegate removal to the one shared generation writer and exact-identity lock."""
    state_dir, worker = _cloud_record_path_state(path, expected_record)
    if not state_dir or not worker:
        return False
    refusal = []
    return _remove_exact_cloud_record(
        state_dir, expected_record, detail_out=refusal,
        confirmed_work_id=confirmed_work_id,
    )


def _atomic_update_cloud_record(path, expected_record, mutate, *, confirmed_work_id=""):
    """Compatibility adapter: update via ``_merge_cloud_record`` and ``save_record`` only."""
    state_dir, worker = _cloud_record_path_state(path, expected_record)
    if not state_dir or not worker or not callable(mutate):
        return False

    def owned(fresh):
        expected_wid = str((expected_record or {}).get("work_id") or "").strip()
        fresh_wid = str(fresh.get("work_id") or "").strip()
        proved_wid = str(confirmed_work_id or "").strip()
        if not _same_cloud_record_identity(fresh, expected_record, confirmed_work_id=proved_wid):
            return None
        updated = dict(fresh)
        if mutate(updated) is not True:
            return None
        # A callback may change the confirmed empty-to-bound ID, never an unrelated ID.
        updated_wid = str(updated.get("work_id") or "").strip()
        if not expected_wid and updated_wid and updated_wid != proved_wid:
            return None
        if fresh_wid and not expected_wid and fresh_wid != proved_wid:
            return None
        delta = {key: value for key, value in updated.items() if fresh.get(key) != value}
        for key in fresh.keys() - updated.keys():
            delta[key] = _CLOUD_RECORD_REMOVE_FIELD
        return delta

    saved, _why = _merge_cloud_record(state_dir, expected_record, owned)
    return saved


def _merge_cloud_record_owned_fields(path, expected_record, changes, *, removed=(), confirmed_work_id=""):
    """Compatibility adapter for exact owned fields through the one CAS writer."""
    if not isinstance(expected_record, dict) or not isinstance(changes, dict):
        return False
    changed = dict(changes)
    removed_fields = set(removed or ())

    def merge(fresh):
        for field in set(changed) | removed_fields:
            if fresh.get(field) != expected_record.get(field):
                if not (
                    field == "work_id"
                    and not str(expected_record.get(field) or "").strip()
                    and str(fresh.get(field) or "").strip() == str(confirmed_work_id or "").strip()
                ):
                    return False
        for field in removed_fields:
            fresh.pop(field, None)
        fresh.update(changed)
        return True

    return _atomic_update_cloud_record(
        path, expected_record, merge, confirmed_work_id=confirmed_work_id
    )


def _mark_objective_check_acknowledged(state_dir, parent_work_id, *, result_id, seq, outcome, landed_sha=""):
    """Persist a compiled-terminal objective answer by exact fresh record identity."""
    parent_work_id = str(parent_work_id or "").strip()
    cloud_dir = os.path.join(str(state_dir), "cloud")
    if not parent_work_id or not os.path.isdir(cloud_dir):
        return False
    try:
        names = sorted(os.listdir(cloud_dir))
    except OSError:
        return False
    for fname in names:
        if not fname.endswith(".json"):
            continue
        path = os.path.join(cloud_dir, fname)
        try:
            expected = _read_safe_json_obj(path, max_bytes=65536)
        except (OSError, ValueError):
            continue
        if not isinstance(expected, dict) or str(expected.get("work_id") or "").strip() != parent_work_id:
            continue
        if str(expected.get("exec_objective_check_status") or "") != "registered":
            return str(expected.get("exec_objective_check_status") or "") == "acknowledged"

        ok = _merge_cloud_record_owned_fields(path, expected, {
            "exec_objective_check_status": "acknowledged",
            "exec_objective_check_result_id": str(result_id or ""),
            "exec_objective_check_result_seq": int(seq or 0),
            "exec_objective_check_outcome": str(outcome or ""),
            "exec_objective_check_landed_sha": str(landed_sha or ""),
            "exec_objective_check_acknowledged_at": int(time.time()),
        })
        if not ok:
            print(
                "exec_supervisor: failed to persist objective ACK for %s; custody remains owned and the next retry will rewrite after identity recheck"
                % scrub(parent_work_id, 80),
                file=sys.stderr,
            )
        return ok
    return False


def _close_cloud_record_from_result(state_dir, worker, *, work_id="", idempotency_key="", status="done",
                                    result_id="", ended_at_epoch=None, landed_sha="",
                                    proof_requirement="", proof_satisfied=False):
    """Conditionally close the exact cloud record without replacing concurrent fields."""
    worker = str(worker or "").strip()
    if not worker or "/" in worker or "\\" in worker or worker in (".", ".."):
        return False
    rec_path = os.path.join(str(state_dir), "cloud", worker + ".json")
    try:
        expected = _read_safe_json_obj(rec_path, max_bytes=65536)
    except (OSError, ValueError):
        return False
    if not isinstance(expected, dict):
        return False
    wid = str(work_id or "").strip()
    idem = str(idempotency_key or "").strip()
    disk_wid = str(expected.get("work_id") or "").strip()
    disk_idem = str(expected.get("exec_idempotency_key") or "").strip()
    if disk_wid and wid and disk_wid != wid:
        return False
    if disk_idem and idem and disk_idem != idem:
        return False
    if not disk_wid and disk_idem and idem != disk_idem:
        return False
    if disk_wid and not wid and (not disk_idem or idem != disk_idem):
        return False
    term = str(status or "done").strip().lower() or "done"

    def close(fresh):
        changed = False
        if wid and not str(fresh.get("work_id") or "").strip():
            fresh["work_id"] = wid
            changed = True
        if not fresh.get("ended_at"):
            fresh["ended_at"] = _utc_iso_from_epoch(ended_at_epoch)
            changed = True
        for field in ("state", "floor_state"):
            if str(fresh.get(field) or "").strip().lower() != term:
                fresh[field] = term
                changed = True
        rid = str(result_id or "").strip()
        if rid and not str(fresh.get("result_id") or "").strip():
            fresh["result_id"] = rid
            changed = True
        # Observed terminal evidence is durable independently of proof satisfaction.
        # A retry without a SHA is a no-op; a different exact SHA is an ownership conflict.
        raw_evidence = landed_sha
        evidence = _durable_observed_landed_sha(raw_evidence)
        if raw_evidence not in (None, "") and not evidence:
            return False
        stored_evidence = _durable_observed_landed_sha(fresh.get("exec_result_landed_sha"))
        if evidence and stored_evidence and evidence != stored_evidence:
            return False
        if evidence and not stored_evidence:
            fresh["exec_result_landed_sha"] = evidence
            changed = True
        requirement = str(proof_requirement or "")
        if str(fresh.get("exec_result_proof_requirement") or "") != requirement:
            fresh["exec_result_proof_requirement"] = requirement
            changed = True
        if (
            "exec_result_proof_satisfied" not in fresh
            or bool(fresh.get("exec_result_proof_satisfied", False)) != bool(proof_satisfied)
        ):
            fresh["exec_result_proof_satisfied"] = bool(proof_satisfied)
            changed = True
        return True

    return _atomic_update_cloud_record(
        rec_path, expected, close,
        confirmed_work_id=wid if wid and disk_idem and disk_idem == idem else "",
    )


def reconcile_closed_cloud_records(state_dir, delivered_doc=None):
    """Close any open `<state_dir>/cloud/*.json` records whose accepted final result is already stored in
    `exec-delivered-results.json` (covers existing records and restarts without manual cleanup). Returns count closed."""
    cloud_dir = os.path.join(str(state_dir), "cloud")
    if not os.path.isdir(cloud_dir):
        return 0
    if delivered_doc is None:
        try:
            delivered_doc = _read_delivered_journal_doc(state_dir)
        except (FloorError, OSError, ValueError):
            return 0
    delivered = (delivered_doc or {}).get("delivered") if isinstance(delivered_doc, dict) else None
    if not isinstance(delivered, dict) or not delivered:
        return 0
    by_wid, by_idem = {}, {}
    for rid, entry in delivered.items():
        if not isinstance(entry, dict) or not entry.get("notice_sent"):
            continue
        if str(entry.get("disposition") or "") != "accepted":
            continue
        wid = str(entry.get("work_id") or "").strip()
        if wid.endswith(":objective_check"):
            continue
        item = (str(rid), entry)
        if wid:
            by_wid[wid] = item
        idem = str(entry.get("idempotency_key") or "").strip()
        if idem:
            by_idem[idem] = item
    if not by_wid and not by_idem:
        return 0
    closed = 0
    try:
        names = sorted(os.listdir(cloud_dir))
    except OSError:
        return 0
    for fn in names:
        if not fn.endswith(".json"):
            continue
        worker = fn[:-5]
        rec_path = os.path.join(cloud_dir, fn)
        try:
            rec = _read_safe_json_obj(rec_path, max_bytes=65536)
        except (OSError, ValueError):
            continue
        if not isinstance(rec, dict) or rec.get("ended_at"):
            continue
        rec_wid = str(rec.get("work_id") or "").strip()
        rec_idem = str(rec.get("exec_idempotency_key") or "").strip()
        # Match ONLY by exact work_id or exact exec_idempotency_key (never by bare worker name, so a reused name cannot close a running worker).
        match = by_wid.get(rec_wid) if rec_wid else None
        if match is None and rec_idem:
            cand = by_idem.get(rec_idem)
            if cand is not None:
                cand_wid = str(cand[1].get("work_id") or "").strip()
                if not rec_wid or not cand_wid or rec_wid == cand_wid:
                    match = cand
        if match is None:
            continue
        rid, entry = match
        if _close_cloud_record_from_result(
            state_dir,
            worker,
            work_id=str(entry.get("work_id") or ""),
            idempotency_key=str(entry.get("idempotency_key") or ""),
            status=str(entry.get("status") or "done"),
            result_id=rid,
            ended_at_epoch=entry.get("delivered_at"),
            landed_sha=entry.get("landed_sha") or "",
            proof_requirement=entry.get("proof_requirement") or "",
            proof_satisfied=entry.get("proof_satisfied") is True,
        ):
            closed += 1
    return closed


def exec_supervisor_tick(state_dir, engine=None, env=None):
    """One bounded switchboard-daemon supervisor tick (`CW_FLOOR_EXEC_HTTP=1`, `CW_FLOOR_EXEC_QUEUE=1`,
    or per-launch opt-in records in `state_dir/cloud/`). Off by default; never blocks other delivery."""
    try:
        reconcile_closed_cloud_records(state_dir)
    except Exception as _rec_err:
        print("exec_supervisor: reconcile_closed_cloud_records failed (%s)" % type(_rec_err).__name__, file=sys.stderr)
    source = _read_floor_settings_copy() if env is None else env
    owner, sup_id = _exec_supervisor_identity(source)
    key = (str(state_dir), (source.get("CW_FLOOR_EXEC_BASE_URL") or "").strip(), owner, sup_id, (source.get("CW_FLOOR_ENVIRONMENT") or "").strip())
    ct_specs = _caretaker_runner_envs(state_dir, source)
    if engine is None:
        runner = ExecSupervisorRunner(state_dir, env=source)
        try:
            res = runner.tick(engine=None, env=source)
        finally:
            runner.close()
        for _, ct_env, lock_name in ct_specs:
            ct_runner = ExecSupervisorRunner(state_dir, env=ct_env, lock_name=lock_name)
            try:
                ct_runner.tick(engine=None, env=ct_env)
            except Exception as _ct_err:
                print("exec_supervisor: caretaker identity tick failed (%s)" % scrub(str(_ct_err), 120), file=sys.stderr)
            finally:
                ct_runner.close()
        return res
    runner = getattr(engine, "_exec_supervisor_runner", None)
    if runner is None or getattr(engine, "_exec_supervisor_key", None) != key:
        if runner is not None:
            runner.close()
        runner = ExecSupervisorRunner(state_dir, env=source)
        engine._exec_supervisor_runner = runner
        engine._exec_supervisor_key = key
    res = runner.tick(engine=engine, env=source)
    ct_cache = getattr(engine, "_exec_caretaker_runners", None)
    if not isinstance(ct_cache, dict):
        ct_cache = {}
        engine._exec_caretaker_runners = ct_cache
    active_keys = {ident for ident, _, _ in ct_specs}
    for stale_k in list(ct_cache.keys()):
        if stale_k not in active_keys:
            try:
                ct_cache.pop(stale_k).close()
            except Exception:
                pass
    for ident, ct_env, lock_name in ct_specs:
        ct_runner = ct_cache.get(ident)
        if ct_runner is None:
            ct_runner = ExecSupervisorRunner(state_dir, env=ct_env, lock_name=lock_name)
            ct_cache[ident] = ct_runner
        try:
            ct_runner.tick(engine=engine, env=ct_env)
        except Exception as _ct_err:
            print("exec_supervisor: caretaker identity tick failed (%s)" % scrub(str(_ct_err), 120), file=sys.stderr)
    return res

def drain_check(state, expected_workers):
    """{"lost": N, "twice": M} over the records of `state`: lost is an expected worker with no usable record; twice is a work that two records claim, or a Floor record that still carries what only a pod holds (its password file, its pod uid): two authorities for one worker."""
    records = D["list_records"](state)
    by_name = {r.get("worker"): r for r in records if "problem" not in r}
    lost = sum(1 for name in set(expected_workers) if name not in by_name)
    claims, twice = {}, 0
    for record in by_name.values():
        if is_floor(record):
            claims.setdefault(record.get("work_id"), []).append(record["worker"])
            if record.get("pod_uid") or record.get("auth_ref") or D["password_path"](state, record["worker"]).exists():
                twice += 1
    twice += sum(len(names) - 1 for names in claims.values() if len(names) > 1)
    return {"lost": lost, "twice": twice}
def retire_pod_launcher(state, env=None):
    """Whether the pod launcher may be retired: only when the backend is `floor`, the rollback window is `closed`, no pod worker is live and no record is unreadable. It decides and changes nothing: a refusal says why (exit 2 through the command that asks)."""
    env = env_of() if env is None else env
    Refusal = D["Refusal"]
    if (env.get("CW_REMOTE_BACKEND") or "").strip().lower() != "floor":
        raise Refusal("the pod launcher stays: CW_REMOTE_BACKEND is not floor; nothing was changed")
    if (env.get("CW_POD_ROLLBACK_WINDOW") or "open").strip().lower() != "closed":
        raise Refusal("the pod launcher stays: the rollback window is still open (CW_POD_ROLLBACK_WINDOW is not closed); nothing was changed")
    records = D["list_records"](state)
    pods = [r.get("worker") for r in records if "problem" not in r and not is_floor(r)]
    unknown = [r.get("worker") for r in records if "problem" in r]
    if pods:
        raise Refusal("the pod launcher stays: %d pod worker(s) are still live (%s); nothing was changed" % (len(pods), ", ".join(str(p) for p in pods[:5])))
    if unknown:
        raise Refusal("the pod launcher stays: %d record(s) have an unknown outcome (%s); nothing was changed" % (len(unknown), ", ".join(str(p) for p in unknown[:5])))
    drained = drain_check(state, [r["worker"] for r in records])
    if drained["lost"] or drained["twice"]:
        raise Refusal("the pod launcher stays: the drain found %d lost and %d run twice; nothing was changed" % (drained["lost"], drained["twice"]))
    return dict(drained, ready=True)

def _authorized_refusal_for_read(worker_name, state):
    """Look up an owner+supervisor-scoped persisted pre-send refusal when no cloud record exists; refuses ambiguity."""
    from fleetkit.exec_client import SubmissionStore
    store_path = os.path.join(str(state), "exec-submissions.json")
    if not os.path.isfile(store_path):
        return None, ""
    owner, supervisor_id = _exec_supervisor_identity(_ensure_floor_settings())
    if not owner or not supervisor_id:
        return None, ""
    return SubmissionStore(store_path).get_authorized_refusal(
        owner=owner, supervisor_id=supervisor_id, worker=worker_name
    )

def _status_authorized_refusals(state, seen_workers):
    """List owner+supervisor-scoped persisted pre-send refusals for absent cloud records; flags ambiguity loudly."""
    from fleetkit.exec_client import SubmissionStore
    store_path = os.path.join(str(state), "exec-submissions.json")
    if not os.path.isfile(store_path):
        return [], []
    owner, supervisor_id = _exec_supervisor_identity(_ensure_floor_settings())
    if not owner or not supervisor_id:
        return [], []
    store = SubmissionStore(store_path)
    by_worker = {
        w: [(str(ent.get("domain_key") or ""), ent) for ent in items]
        for w, items in store.list_authorized_refusals(owner=owner, supervisor_id=supervisor_id).items()
        if w not in seen_workers
    }
    lines, rows = [], []
    for w in sorted(by_worker):
        items = by_worker[w]
        if len(items) > 1:
            lines.append("      cloud %s: Floor state rejected (error=ambiguous_refusal_record)" % scrub(w, 64))
            rows.append({"worker": w, "backend": "floor", "state": "rejected", "error_code": "ambiguous_refusal_record"})
            continue
        _, ent = items[0]
        code = str(ent.get("error_code") or "commissioning_refused")
        lines.append("      cloud %s: Floor state rejected (error=%s)" % (scrub(w, 64), scrub(code, 80)))
        rows.append({"worker": w, "backend": "floor", "state": "rejected", "error_code": code, "spec_sha256": str(ent.get("spec_sha256") or "")})
    return lines, rows

def bind(namespace):
    """Wrap `_launch`, `cmd_send`, `cmd_read`, `status_lines` and `cmd_retire` of bin/cloud_worker.py. Each keeps `__wrapped__` and takes a pod record to the old code."""
    refusals = namespace["refusals"]
    inner_launch, inner_send, inner_read = namespace["_launch"], namespace["cmd_send"], namespace["cmd_read"]
    inner_status, inner_retire = namespace["status_lines"], namespace["cmd_retire"]
    real_list = namespace["list_records"]
    _launch = _launch_wrapper(inner_launch)
    @refusals
    def cmd_send(args, runner, now, record):
        if not is_floor(record):
            return inner_send(args, runner, now, record)
        return _send_floor(args, runner, now, record)
    @refusals
    def cmd_read(args, runner, now):
        record = D["route"](args.name) if D["valid_name"](args.name) else None
        if record is None and D["valid_name"](args.name):
            state = D["H"]["state_dir_path"]()
            ref_entry, ref_err = _authorized_refusal_for_read(args.name, state)
            if ref_err == "ambiguous_refusal_record":
                raise D["H"]["LaunchError"]("%s: refused: ambiguous_refusal_record" % args.name)
            if ref_entry is not None:
                code = str(ref_entry.get("error_code") or "commissioning_refused")
                print(scrub("floor: state rejected, resolved_rev "))
                print(scrub("error: " + code, 4000))
                return D["H"]["EXIT_OK"]
            saved_all = _lookup_delivered_results_for_read(state, worker_name=args.name)
            saved = saved_all[-1] if saved_all else None
            if isinstance(saved, dict):
                print(scrub("floor: state %s, resolved_rev %s" % (saved.get("status") or "unknown", saved.get("resolved_rev") or "")))
                if saved.get("landed_sha"):
                    print(scrub("landed_sha: " + str(saved["landed_sha"]), 200))
                if "proof_satisfied" in saved:
                    print("proof_satisfied: " + ("yes" if saved.get("proof_satisfied") else "no"))
                if saved.get("summary"):
                    print(scrub("summary: " + str(saved["summary"]), 4000))
                if saved.get("error_code"):
                    print(scrub("error: " + str(saved["error_code"]), 4000))
                if saved.get("artifact_paths"):
                    print("saved_artifacts: " + _format_saved_artifacts_for_read(state, saved["artifact_paths"]))
                _print_saved_result_history(saved_all)
                return D["H"]["EXIT_OK"]
        if not is_floor(record):
            return inner_read(args, runner, now)
        return _read_floor(args, record)
    def status_lines(runner, state, *args, **kwargs):
        records = D["list_records"](state)
        floors = [r for r in records if is_floor(r)]
        seen_workers = {str(r.get("worker") or "") for r in records if isinstance(r, dict)}
        ref_lines, ref_rows = _status_authorized_refusals(state, seen_workers)
        if not floors and not ref_lines:
            return inner_status(runner, state, *args, **kwargs)
        pods = [r for r in records if not is_floor(r)]
        lines, rows = [], []
        if pods:   # the pod read sees the pod records only: a Floor record is never given to the launcher
            namespace["list_records"] = lambda _state: pods
            try:
                lines, rows = inner_status(runner, state, *args, **kwargs)
            finally:
                namespace["list_records"] = real_list
        elif floors:
            lines = ["      cloud: %d Floor session(s), no pod worker" % len(floors)]
        more, extra = _status_floor(floors) if floors else ([], [])
        return lines + more + ref_lines, rows + extra + ref_rows
    @refusals
    def cmd_retire(args, runner, now, record):
        if not is_floor(record):
            return inner_retire(args, runner, now, record)
        return _retire_floor(args, runner, now, record)
    for wrapper, inner in ((_launch, inner_launch), (cmd_send, inner_send), (cmd_read, inner_read), (status_lines, inner_status), (cmd_retire, inner_retire)):
        wrapper.__wrapped__ = inner
        wrapper.__name__, wrapper.__doc__ = inner.__name__, inner.__doc__
    namespace["_launch"], namespace["cmd_send"], namespace["cmd_read"] = _launch, cmd_send, cmd_read
    namespace["status_lines"], namespace["cmd_retire"] = status_lines, cmd_retire

def apply_pane_state_to_discovery(pane_state, discovery):
    for name, data in (pane_state or {}).items() if isinstance(pane_state, dict) else ():
        if not isinstance(data, dict):
            continue
        obs = discovery.agents.get(name)
        if obs is None and "Observation" in D["H"]:
            obs = D["H"]["Observation"](name, data.get("session_id") or ("ses_" + name), data.get("pane"), data.get("status") or "idle", data.get("fleet") if isinstance(data.get("fleet"), dict) else {})
            discovery.agents[name] = obs
        if obs is not None:
            obs.status = data.get("status") or obs.status
            obs.errored = bool(data.get("errored"))
            obs.turn_error = data.get("turn_error") or ""
            obs.turn_error_id = data.get("turn_error_id")
            obs.idle_at = data.get("idle_at")
            obs.outcome = data["outcome"] if "outcome" in data else getattr(obs, "outcome", None)
            obs.outcome = obs.outcome or ("succeeded" if obs.status == "idle" and not obs.errored else None)
            obs.permission_waiting = bool(data.get("permission_waiting"))
            obs.form_waiting = bool(data.get("form_waiting"))
    return discovery
def queue_pane_resume_command(state, agent, reason):
    cmd = {"action": "resume", "agent": agent, "reason": scrub(reason or "", 200), "from": "switchboard"}
    state.setdefault("pane_commands", []).append(cmd)
    state.setdefault("pane_outbox", []).append(cmd)
    return cmd
if __name__ == "__main__":
    import sys as _sys
    _args = _sys.argv[1:]
    if _args[:1] != ["pane-relay"]:
        raise SystemExit("usage: cloud_floor.py pane-relay --kit-root DIR --state-dir DIR")
    _kit = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    for _flag in ("--kit-root", "--state-dir"):
        if _flag in _args:
            if _args.index(_flag) + 1 >= len(_args):
                raise SystemExit("%s needs a value" % _flag)
    if "--kit-root" in _args:
        _kit = _args[_args.index("--kit-root") + 1]
    if "--state-dir" in _args:
        os.environ.setdefault("FLEET_STATE_DIR", _args[_args.index("--state-dir") + 1])
    # The switchboard entry runs the loop itself: no code is loaded by name here.
    os.execv(_sys.executable, [_sys.executable, "-B", os.path.join(_kit, "bin", "fleet-switchboard"), "--run-pane-relay-loop"])
