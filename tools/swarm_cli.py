"""swarm_cli: the `fleet-switchboard swarm board|btw|launch` commands, a urllib client of floor-acp (docs/swarm.md).

The contract is ASSUMED (see docs/swarm.md). `board` and `launch` also write state/swarm.json (0600), which the
Fleet HUD Swarm panel reads. The token (FLOOR_ACP_TOKEN) is sent as a Bearer header and is never printed.
"""
import argparse
import importlib.util
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

TIMEOUT_S, CAP_BYTES, STATE_FILE, STATE_BOARD = 10, 256 * 1024, "swarm.json", 20
# Every floor-acp path, in one place: a correction is a one-line change here. board_read and btw are confirmed by a
# live cluster proof; their HTTP method and parameters are UNVERIFIED. launch is UNVERIFIED against the live service.
ROUTES = {
    "board_read": "/v1/board/{project}/read",
    "btw": "/v1/btw",
    "launch": "/swarm",   # UNVERIFIED: the real launch route is not known yet
}
PROJECT_RE = re.compile(r"[A-Za-z0-9_.-]{1,64}")
NOT_SET = "swarm: FLOOR_ACP_URL is not set (see docs/swarm.md, open questions)"


def _sibling(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(os.path.dirname(os.path.abspath(__file__)), name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_contract = _sibling("swarm_contract")


class Fail(Exception):
    """A one-line failure; the message is the whole line."""


def _route(name, project=None):
    """The path of a route, with the project URL-quoted."""
    return ROUTES[name].format(project=urllib.parse.quote(project or "", safe=""))


def _project(text):
    if not PROJECT_RE.fullmatch(text) or text in (".", ".."):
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
    launch = sub.add_parser("launch", allow_abbrev=False, help="Launch a swarm of N seats")
    launch.add_argument("--seats", type=int, required=True)
    launch.add_argument("--project", type=_project, default="default")
    launch.add_argument("--role", action="append", default=[], help="Role of the next seat (repeatable)")
    return top


def _base(env):
    """The floor-acp base URL from the environment; Fail when unset or not a plain http(s) URL."""
    raw = (env.get("FLOOR_ACP_URL") or "").strip()
    if not raw:
        raise Fail(NOT_SET)
    parts = urllib.parse.urlsplit(raw)
    if parts.scheme not in ("http", "https") or not parts.hostname or "@" in parts.netloc or parts.query or parts.fragment:
        raise Fail("swarm: FLOOR_ACP_URL must be an http(s) URL without credentials, query or fragment")
    return raw.rstrip("/")


def _request(url, token, body):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method="GET" if body is None else "POST")
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if token:   # unredirected: a redirect to another host never carries it
        req.add_unredirected_header("Authorization", "Bearer " + token)
    return req


def _fetch(req, opener):
    """The parsed JSON answer; Fail with one line on any HTTP, connection, size or JSON problem."""
    try:
        with opener(req, timeout=TIMEOUT_S) as resp:
            raw = resp.read(CAP_BYTES + 1)
    except urllib.error.HTTPError as err:
        if err.code == 404:
            raise Fail("swarm: not available on this floor-acp (%s %s)" % (req.get_method(), urllib.parse.urlsplit(req.full_url).path))
        raise Fail("swarm: floor-acp answered with an error (HTTP %d)" % err.code)
    except urllib.error.URLError as err:
        raise Fail("swarm: cannot reach floor-acp (%s)" % type(err.reason).__name__)
    except OSError as err:
        raise Fail("swarm: request failed (%s)" % type(err).__name__)
    if len(raw) > CAP_BYTES:
        raise Fail("swarm: response too large (over %d bytes)" % CAP_BYTES)
    try:
        return json.loads(raw)
    except ValueError as err:
        raise Fail("swarm: response is not valid JSON (%s)" % type(err).__name__)


def _parse(parser, body):
    try:
        return parser(body)
    except ValueError as err:
        raise Fail("swarm: unexpected response shape (%s)" % type(err).__name__)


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


def _board(args, call, ctx):
    query = {k: v for k, v in (("limit", args.limit), ("kind", args.kind)) if v is not None}
    path = _route("board_read", args.project) + ("?" + urllib.parse.urlencode(query) if query else "")
    entries = _parse(_contract.parse_board, call(path))
    for line in _contract.format_board(entries, args.limit or 20):
        ctx["out"](line)
    counts = {k: sum(1 for e in entries if e["kind"] == k) for k in ("obs", "ruled_out", "claim", "done")}
    parts = {"seats": _prior(ctx["state_dir"], args.project, ctx["out"])["seats"], "board": list(reversed(entries))[:STATE_BOARD], "counts": counts}
    _write_state(ctx["state_dir"], args.project, ctx["now"], parts, ctx["out"])


def _btw(args, call, ctx):
    answer = _parse(_contract.parse_btw, call(_route("btw"), {"project": args.project, "question": args.question}))
    for line in _contract.format_btw(answer):
        ctx["out"](line)


def _launch(args, call, ctx):
    try:
        spec = _contract.build_launch_spec(args.project, args.seats, args.role)
    except ValueError as err:
        raise Fail("swarm: invalid launch arguments (%s)" % err)
    body = call(_route("launch"), spec)
    seats = body.get("seats") if isinstance(body, dict) else None
    if not isinstance(body, dict) or not isinstance(seats, list) or not all(isinstance(s, dict) for s in seats):
        raise Fail("swarm: unexpected response shape (ValueError)")
    ctx["out"]("swarm_id: %s" % body.get("swarm_id"))
    rows = [{"id": str(s.get("id")), "role": s.get("role"), "task": s.get("task")} for s in seats]
    for row in rows:
        ctx["out"]("seat: %s" % row["id"])
    old = _prior(ctx["state_dir"], args.project, ctx["out"])
    parts = {"seats": rows, "board": old["board"], "counts": old["counts"]}
    _write_state(ctx["state_dir"], args.project, ctx["now"], parts, ctx["out"])


def main(argv, env, out, opener=urllib.request.urlopen, now=time.time, state_dir=None):
    """Run one swarm command; `out(text, err=False)` prints a line. Returns the exit code (0, 1 failure, 2 usage)."""
    try:
        args = _parser().parse_args(argv)
    except SystemExit as stop:
        return stop.code if isinstance(stop.code, int) else 2
    try:
        base = _base(env)
    except Fail as err:
        out(str(err))
        return 2
    token = env.get("FLOOR_ACP_TOKEN") or None
    call = lambda path, body=None: _fetch(_request(base + path, token, body), opener)
    ctx = {"out": out, "now": now, "state_dir": state_dir}
    try:
        {"board": _board, "btw": _btw, "launch": _launch}[args.cmd](args, call, ctx)
    except Fail as err:
        out(str(err))
        return 1
    return 0
