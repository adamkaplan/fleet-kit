"""Liveness readers of bin/host_liveness.py and bin/endpoint_liveness.py (fk-t35), extracted.

Host liveness: is the agent a charter names on that host's list of agents (alive, dead, unreachable; `check` never raises)?
Endpoint liveness: the answer for a row with no pane (alive with a time, or unknown; never dead). Every outside reader (the ssh
runner, the registry read, the cloud read, the clock) is injected; the only I/O of this module is the filesystem lookup of
`has_cloud_record` and the child process of `read_newest`, which the legacy code already did.

The legacy bodies stay in bin/ during the strangler period (docs/fleetkit-cutover.md); parity is checked in
tests/switchboard/test_fleetkit_floor_liveness.py.
"""
from __future__ import annotations

import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time

__all__ = [
    "SSH_SECONDS", "NAME", "LIVENESS_SECONDS", "LivenessRefused", "LivenessUnwired", "local_names", "remote_names",
    "default_ask", "check_host", "read_newest", "has_cloud_record", "unknown", "check", "check_all",
]

SSH_SECONDS = 5
NAME = "[A-Za-z0-9][A-Za-z0-9._-]{0,63}"
LIVENESS_SECONDS = 5


class LivenessRefused(RuntimeError):
    """A host's answer proves nothing (a failed ssh, or a discovery with problems)."""


class LivenessUnwired(Exception):
    """The caller gave no local reader for this host: a wiring error, never an answer about the host."""


def local_names(got):
    """The agent names that hold a session in a registry read `got`; refused when the read was not whole."""
    if not got.get("whole"):
        raise LivenessRefused("the registry was not read whole")
    return [name for name, row in got["agents"].items() if isinstance(row, dict) and row.get("session")]


def remote_names(host, runner=subprocess.run):
    """The agent names of another host's `status --json` over ssh; raises LivenessRefused (a RuntimeError) when it proves nothing."""
    done = runner(["ssh", "-o", "BatchMode=yes", "-o", "PasswordAuthentication=no", "-o", "ConnectTimeout=%d" % SSH_SECONDS,
                   "-o", "NumberOfPasswordPrompts=0", "--", host, "fleet-switchboard", "status", "--json"],
                  capture_output=True, text=True, timeout=SSH_SECONDS)
    if done.returncode != 0:
        raise LivenessRefused("ssh exited with status %s" % done.returncode)
    report = json.loads(done.stdout)
    agents = report["agents"]
    if report.get("ok") is not True or agents.get("problems") != []:
        raise LivenessRefused("the host's overview says its discovery had problems")
    entries = agents["list"]
    return [e.get("name") for e in entries if isinstance(e, dict) and e.get("name") and e.get("observation")]


def default_ask(host, agent, this_host=None, remote=remote_names, local=None):
    if host == (this_host or socket.gethostname()):
        if local is None:
            raise LivenessUnwired("no local reader was given")
        return local()
    return remote(host)


def check_host(host, agent, ask=None, this_host=None, remote=remote_names, local=None):
    try:
        if not (re.fullmatch(NAME, str(host)) and re.fullmatch(NAME, str(agent))):
            return {"verdict": "unreachable", "why": "the host or the agent name is not well formed"}
        names = ask(host, agent) if ask else default_ask(host, agent, this_host, remote, local)
        if not isinstance(names, (list, tuple, set)):
            return {"verdict": "unreachable", "why": "the host's answer was not a list"}
        if agent in names:
            return {"verdict": "alive", "why": "the agent is on the host's list"}
        return {"verdict": "dead", "why": "the host answered and the agent is not on its list"}
    except (KeyboardInterrupt, SystemExit, LivenessUnwired):
        raise   # an interrupt, an exit or a missing reader is never an answer about the host
    except BaseException as err:   # never raises
        # the legacy body raised a bare RuntimeError: keep its name in the answer
        kind = "RuntimeError" if isinstance(err, LivenessRefused) else type(err).__name__
        return {"verdict": "unreachable", "why": "the host could not be asked: %s" % kind}


_SWITCHBOARD = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))), "bin", "fleet-switchboard")


def read_newest(name, limit):
    """`fleet-switchboard read NAME --cloud-only --limit 1`: True when it exits 0 within `limit` seconds; its process group is killed at the limit."""
    child = subprocess.Popen([sys.executable, os.environ.get("FLEET_SWITCHBOARD_BIN") or _SWITCHBOARD, "read", name, "--cloud-only", "--limit", "1"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        return child.wait(timeout=limit) == 0
    except subprocess.TimeoutExpired:
        try:
            os.killpg(child.pid, signal.SIGTERM)
            child.wait(timeout=1)
        except Exception:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except Exception:
                pass
        return False


def has_cloud_record(name):
    """True when state/cloud/NAME.json exists. A local agent of that name is not one."""
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return bool(name) and "/" not in str(name) and os.path.exists(os.path.join(base, "fleet-switchboard", "cloud", str(name) + ".json"))


def unknown(why):
    return {"verdict": "unknown", "why": why}


def check(name, row, limit=LIVENESS_SECONDS, read=None, clock=time.time, record=None):
    """One request, only when a cloud record exists for NAME; else unknown. Never raises, never says dead."""
    try:
        if not isinstance(row, dict) or not row.get("endpoint"):
            return unknown("no endpoint")
        if not (record or has_cloud_record)(name):
            return unknown("no cloud record")
        if (read or read_newest)(name, limit):
            return {"verdict": "alive", "at": int(clock())}
        return unknown("the read did not answer")
    except Exception as err:   # failed, slow, partial, absent record: unknown
        return unknown(type(err).__name__)


def check_all(rows, limit=LIVENESS_SECONDS, read=None, clock=time.time, record=None):
    """{name: answer} for {name: row}: one thread per row, waiting at most `limit` seconds in all; a row not answered by then is unknown."""
    out = {name: unknown("no answer within %ss" % limit) for name in rows}
    lock = threading.Lock()

    def run(name, row):
        answer = check(name, row, limit, read, clock, record)
        with lock:
            out[name] = answer
    threads = [threading.Thread(target=run, args=(n, r), daemon=True) for n, r in sorted(rows.items())]
    for t in threads:
        t.start()
    end = time.monotonic() + limit
    for t in threads:
        t.join(max(0.0, end - time.monotonic()))
    with lock:
        return dict(out)
