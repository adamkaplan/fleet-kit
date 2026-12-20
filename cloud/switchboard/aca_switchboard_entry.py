#!/usr/bin/env python3
"""Reproducible container entrypoint for tools/in-cluster-switchboard-server.

Thin IO shell: delegates startup policy (non-root UID, immutable root-owned code parent & code dir,
pinned SHA, and SWITCHBOARD_AUTH_SECRET extraction) to the compiled native Lean `fleet-receiver-kernel`
over JSON-RPC 2.0 (`receiver.entry_policy`). Fails closed if the kernel is absent, invalid, or refuses.
"""
import http.server
import json
import os
import runpy
import stat
import sys
import tempfile
from pathlib import Path

CANONICAL_HEADERS = (
    "X-Switchboard-Auth",
    "X-Switchboard-Report-Id",
    "X-Switchboard-Report-Digest",
)

for _cand in (Path("/run/home/app"), Path(__file__).resolve().parents[2]):
    if (_cand / "fleetkit").is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from fleetkit.core import receiver_kernel  # noqa: E402


def _is_writable_by_uid(st, uid):
    mode = st.st_mode
    if st.st_uid == uid and (mode & 0o200):
        return True
    if mode & 0o002:
        return True
    if mode & 0o020:
        return True
    return False


def evaluate_startup_policy(code_dir, pinned_sha, auth_secret_present, auth_secret_raw="", uid=None, binary=None):
    """Inspect code_dir and its parent via lstat (without resolving symlinks) and ask compiled Lean `receiver.entry_policy`."""
    cur_uid = os.getuid() if uid is None else int(uid)
    norm_dir = os.path.abspath(str(code_dir))
    norm_parent = os.path.dirname(norm_dir)
    st_parent = os.lstat(norm_parent)
    st_dir = os.lstat(norm_dir)
    return receiver_kernel.decide_entry_policy(
        uid=cur_uid,
        code_parent_is_dir=stat.S_ISDIR(st_parent.st_mode),
        code_parent_uid=st_parent.st_uid,
        code_parent_writable=_is_writable_by_uid(st_parent, cur_uid),
        code_dir_is_dir=stat.S_ISDIR(st_dir.st_mode),
        code_dir_uid=st_dir.st_uid,
        code_dir_writable=_is_writable_by_uid(st_dir, cur_uid),
        pinned_sha=pinned_sha,
        auth_secret_present=auth_secret_present,
        auth_secret_raw=auth_secret_raw,
        binary=binary,
    )


def extract_secret(raw, binary=None):
    """Delegate secret extraction to compiled Lean `receiver.entry_policy` (no Python re-implementation)."""
    dec = receiver_kernel.decide_entry_policy(
        uid=10001,
        code_parent_uid=0,
        code_parent_writable=False,
        code_dir_uid=0,
        code_dir_writable=False,
        pinned_sha="check",
        auth_secret_present=True,
        auth_secret_raw="" if raw is None else str(raw),
        binary=binary,
    )
    return dec["secret"] if dec["allow"] else ""


def canonicalize_request_headers(headers):
    if headers is None:
        return
    raw_keys = set(dict(headers).keys())
    for canon in CANONICAL_HEADERS:
        val = headers.get(canon)
        if val is not None and canon not in raw_keys:
            del headers[canon]
            headers[canon] = val


def bootstrap_config(home_dir, opencode_bin):
    bin_val = (opencode_bin or "").strip()
    if not bin_val:
        return
    cfg_dir = Path(home_dir) / ".config" / "fleet-switchboard"
    cfg_path = cfg_dir / "config.json"
    cfg_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
    os.chmod(str(cfg_dir), 0o700)
    cfg = {}
    if cfg_path.is_file():
        loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            cfg = loaded
    changed = False
    if not cfg.get("opencode_executable"):
        cfg["opencode_executable"] = bin_val
        changed = True
    if not cfg.get("opencode"):
        cfg["opencode"] = bin_val
        changed = True
    if changed or not cfg_path.is_file():
        fd, tmp_path = tempfile.mkstemp(prefix=".config.json.", dir=str(cfg_dir))
        try:
            os.chmod(tmp_path, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(cfg, fh, indent=2, sort_keys=True)
                fh.write("\n")
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, str(cfg_path))
        except BaseException:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise


def _read_bounded_code_sha(code_dir):
    code_sha_file = Path(code_dir) / "CODE_SHA"
    try:
        st = os.lstat(str(code_sha_file))
    except OSError:
        return ""
    if not stat.S_ISREG(st.st_mode):
        return ""
    with open(str(code_sha_file), "rb") as fh:
        raw = fh.read(256)
    return raw.decode("utf-8", errors="replace").strip()


def main():
    code_dir = Path(os.environ.get("SWITCHBOARD_APP_DIR", "/run/home/app"))
    pinned_sha = (os.environ.get("SWITCHBOARD_PINNED_SHA") or "").strip()
    if not pinned_sha:
        pinned_sha = _read_bounded_code_sha(code_dir)
        if pinned_sha:
            os.environ["SWITCHBOARD_PINNED_SHA"] = pinned_sha

    auth_present = "SWITCHBOARD_AUTH_SECRET" in os.environ
    auth_raw = os.environ.get("SWITCHBOARD_AUTH_SECRET") or ""
    try:
        decision = evaluate_startup_policy(
            code_dir=code_dir,
            pinned_sha=pinned_sha,
            auth_secret_present=auth_present,
            auth_secret_raw=auth_raw,
        )
    except Exception as err:
        sys.stderr.write("fatal: receiver kernel entry check failed: %s\n" % type(err).__name__)
        sys.exit(1)

    if not decision.get("allow"):
        sys.stderr.write("fatal: receiver entry policy refused: %s\n" % decision.get("reason"))
        sys.exit(1)

    if auth_present:
        os.environ["SWITCHBOARD_AUTH_SECRET"] = decision["secret"]

    orig_parse = http.server.BaseHTTPRequestHandler.parse_request

    def _norm_parse_request(self):
        ok = orig_parse(self)
        if ok:
            canonicalize_request_headers(self.headers)
        return ok

    http.server.BaseHTTPRequestHandler.parse_request = _norm_parse_request

    home = Path(os.environ.get("HOME", "/run/home"))
    state_dir = home / ".local" / "state" / "fleet-switchboard"
    try:
        state_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
        os.chmod(str(state_dir), 0o700)
    except OSError as err:
        sys.stderr.write("fatal: state dir setup failed (%s): %s\n" % (state_dir, err.strerror or type(err).__name__))
        sys.exit(1)

    try:
        bootstrap_config(home, os.environ.get("OPENCODE_EXECUTABLE") or "/opt/homebrew/bin/opencode")
    except OSError as err:
        sys.stderr.write("fatal: config bootstrap failed (%s): %s\n" % (home, err.strerror or type(err).__name__))
        sys.exit(1)

    runpy.run_path(str(code_dir / "tools" / "in-cluster-switchboard-server"), run_name="__main__")


if __name__ == "__main__":
    main()
