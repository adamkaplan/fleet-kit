"""swarm_cli: the `fleet-switchboard swarm board|btw` commands, a THIN SHIM over fleetkit.swarm (docs/swarm.md).

The contract is pinned to floor-acp 0.1.4 (FLOOR_ACP_PIN = "0.1.4"); the client is fleetkit/swarm/client.py and the
parsers are fleetkit/swarm/contract.py. `board` also writes state/swarm.json (0600), which the Fleet HUD Swarm panel
reads. The token (FLOOR_ACP_TOKEN) is sent as `X-Switchboard-Auth` and is never printed. `launch` is gone: the pinned
contract has no launch route. The entry loads this file by path, so the repo root is not on sys.path: one bounded
insertion of the root, derived from __file__, makes `fleetkit` importable.
"""
import argparse
import json
import os
import sys
import time
import urllib.request

_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from fleetkit.core.clock import Clock  # noqa: E402
from fleetkit.core.config import ConfigError, Settings  # noqa: E402
from fleetkit.swarm import client as _client  # noqa: E402
from fleetkit.swarm import contract as _contract  # noqa: E402

CAP_BYTES, STATE_FILE, STATE_BOARD = _client.CAP_BYTES, "swarm.json", 20
NOT_SET = _client.NOT_SET
LAUNCH_GONE = "swarm launch: not available (the floor-acp 0.1.4 contract has no launch route)"
Fail = _client.SwarmError


def _project(text):
    if not _client.PROJECT_RE.fullmatch(text) or text in (".", ".."):
        raise argparse.ArgumentTypeError("must be 1-64 characters of letters, digits, '_', '.' or '-'")
    return text


def _positive(text):
    if not text.isdigit() or int(text) < 1:
        raise argparse.ArgumentTypeError("must be a whole number of at least 1")
    return int(text)


def _parser():
    top = argparse.ArgumentParser(prog="fleet-switchboard swarm", allow_abbrev=False)
    sub = top.add_subparsers(dest="cmd", required=True)
    board = sub.add_parser("board", allow_abbrev=False, help="Print the board of a project, newest first")
    board.add_argument("project", type=_project)
    board.add_argument("--limit", type=_positive, help="At most N entries")
    board.add_argument("--kind", help="Only entries of this kind")
    btw = sub.add_parser("btw", allow_abbrev=False, help="Ask the swarm a question")
    btw.add_argument("project", type=_project)
    btw.add_argument("question")
    return top


class _FnClock(Clock):
    def __init__(self, fn):
        self._fn = fn

    def now(self):
        return self._fn()


def _prior(state_dir, project, out):
    """The previous state file when it is for the same project, else an empty one. Never raises; an unreadable file warns."""
    try:
        with open(os.path.join(str(state_dir), STATE_FILE)) as fh:
            old = json.load(fh)
        if old["project"] == project:
            return old
    except (FileNotFoundError, NotADirectoryError):   # the write reports an unusable directory
        pass
    except (OSError, ValueError, KeyError, TypeError) as err:
        out("swarm: warning: ignoring unreadable %s (%s)" % (STATE_FILE, type(err).__name__), True)
    return {"seats": [], "board": [], "counts": {}}


def _write_state(state_dir, project, now, parts, out):
    """Write state/swarm.json atomically, mode 0600. Best effort: a failure is a stderr warning."""
    if state_dir is None:
        return
    doc = dict(parts, project=project, fetched_at=now())
    path, temp = os.path.join(str(state_dir), STATE_FILE), os.path.join(str(state_dir), ".%s.%d" % (STATE_FILE, os.getpid()))
    try:
        os.makedirs(str(state_dir), mode=0o700, exist_ok=True)
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump(doc, fh)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(temp, path)
    except OSError as err:
        out("swarm: warning: could not write %s (%s)" % (STATE_FILE, type(err).__name__), True)


def _board(args, client, ctx):
    entries = client.board(args.project, limit=args.limit, kind=args.kind)
    for line in _contract.format_board(entries, args.limit or 20):
        ctx["out"](line)
    counts = {k: sum(1 for e in entries if e["kind"] == k) for k in ("obs", "ruled_out", "claim", "done")}
    parts = {"seats": _prior(ctx["state_dir"], args.project, ctx["out"])["seats"], "board": list(reversed(entries))[:STATE_BOARD], "counts": counts}
    _write_state(ctx["state_dir"], args.project, ctx["now"], parts, ctx["out"])


def _btw(args, client, ctx):
    for line in _contract.format_btw(client.btw(args.project, args.question)):
        ctx["out"](line)


def main(argv, env, out, opener=urllib.request.urlopen, now=time.time, state_dir=None):
    """Run one swarm command; `out(text, err=False)` prints a line. Returns the exit code (0, 1 failure, 2 usage)."""
    if argv and argv[0] == "launch":
        out(LAUNCH_GONE)
        return 2
    try:
        args = _parser().parse_args(argv)
    except SystemExit as stop:
        return stop.code if isinstance(stop.code, int) else 2
    try:
        settings = Settings.from_env(env)
    except ConfigError as err:
        out("swarm: %s" % err)
        return 2
    if not settings.floor_acp_url:
        out(NOT_SET)
        return 2
    client = _client.SwarmClient(settings, opener=opener, clock=_FnClock(now))
    ctx = {"out": out, "now": client.clock.now, "state_dir": state_dir}
    try:
        {"board": _board, "btw": _btw}[args.cmd](args, client, ctx)
    except Fail as err:
        out(str(err))
        return 1
    return 0
