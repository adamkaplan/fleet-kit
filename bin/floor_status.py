"""floor_status: read-only views of the Floor author sessions, behind `fleet-switchboard floor status|findings`.

Client side only: the switchboard serves GET /v1/floor/sessions GET /v1/floor/sessions/<id>/findings and GET /v1/floor/sessions/<id>/console.
A transport is a callable `get(path) -> dict` that raises an error with a `status` attribute (HTTP status or None) when the call fails."""
import sys
import urllib.parse


class FloorStatusError(Exception):
    """A one-line message for the person; `main` prints it and exits 1."""


def _text(value, limit=200):
    return " ".join(str(value if value is not None else "-").split())[:limit] or "-"


def _legacy_session_rows(answer, repo=None):
    """The session dicts of the answer (those of `repo` only, when given). Raises FloorStatusError when the answer has no sessions list."""
    rows = answer.get("sessions") if isinstance(answer, dict) else None
    if not isinstance(rows, list):
        raise FloorStatusError("floor: the switchboard's answer has no sessions list")
    return [row for row in rows if isinstance(row, dict) and not (repo and row.get("repo") != repo)]


def fetch_session_rows(get, repo=None, limit=None):
    """GET /v1/floor/sessions (with `?limit=N` when given) through `get` and return the session dicts; raises FloorStatusError (404 included)."""
    return session_rows(_fetch(get, "/v1/floor/sessions" + ("?limit=%d" % limit if isinstance(limit, int) else "")), repo)


def live_sessions(get, err_out=None):
    """The sessions of `get` keyed by session id, in the shape the Floor watch reads (state, worker, title, repo, issue, branch, busy, agent, mode, rounds, started_at).
    A failed read (404 included) warns once on `err_out` (default stderr) and gives {}."""
    try:
        rows = fetch_session_rows(get)
    except FloorStatusError as err:
        print("floor_watch_sync: the Floor session list was not read (%s)" % _text(err, 160), file=err_out or sys.stderr)
        return {}
    out = {}
    for row in rows:
        f = _fields(row)
        key = f["id"]
        if isinstance(key, str) and key:
            name = row.get("name") or row.get("title") or key
            out[key] = {"state": f["state"], "worker": name, "title": row.get("title") or name, "repo": f["repo"],
                        "issue": row.get("issue"), "branch": f["ref"], "busy": row.get("busy", f["state"] not in _FINISHED),
                        "agent": row.get("agent"), "mode": row.get("mode"), "rounds": f["round"],
                        "started_at": row.get("started_at") or row.get("updated_at"),
                        "landed_sha": row.get("landed_sha"), "error": row.get("reason") if f["state"] == "failed" else None, "session": key}
    return out


_FINISHED = ("landed", "completed", "merged", "done", "failed", "retired", "cancelled", "canceled", "closed", "abandoned")


def _fields(row):
    """One reading of a session row, the controller's shape or the older one: id, repo, ref, state, round, sha."""
    rounds = row.get("rounds") if isinstance(row.get("rounds"), int) else row.get("round_num", row.get("round"))
    return {"id": row.get("session_id") or row.get("work_id") or row.get("session") or row.get("id") or row.get("name"), "repo": row.get("repo"),
            "ref": row.get("ref") or row.get("branch"), "state": row.get("state"), "round": rounds, "sha": row.get("landed_sha") or row.get("candidate_sha")}


def _legacy_format_status_rows(answer, repo=None):
    """One line per session: id, repo (unless filtered), ref, state, round, rc (when known), sha, reason. `repo` keeps only that repository's sessions."""
    out = []
    for row in _legacy_session_rows(answer, repo):
        f = _fields(row)
        cols = [_text(f["id"], 80)] + ([] if repo else [_text(f["repo"], 80)]) + [_text(f["ref"], 80), _text(f["state"], 30), "round=" + _text(f["round"], 10)]
        cols += ["rc=" + _text(row.get("rc"), 10)] if row.get("rc") is not None else []
        out.append("  ".join(cols + ["sha=" + _text(f["sha"], 40), _text(row.get("reason"))]))
    return out


def _legacy_format_findings(answer):
    """The redacted findings text as returned (a string, or a list of strings, under `findings`)."""
    found = answer.get("findings") if isinstance(answer, dict) else None
    if isinstance(found, list):
        found = "\n".join(str(x) for x in found)
    return str(found) if found else "no findings"


def _legacy_format_console(answer):
    """The console text as returned (a string, or a list of strings, under `console` or `text`); nothing is unredacted here."""
    found = answer.get("console", answer.get("text")) if isinstance(answer, dict) else None
    if isinstance(found, list):
        found = "\n".join(str(x) for x in found)
    return str(found) if found else "no console output"


def _legacy_session_path(session_id, suffix=""):
    if not isinstance(session_id, str) or not session_id or "/" in session_id:
        raise FloorStatusError("floor findings: the session id must be non-empty and contain no '/'")
    return "/v1/floor/sessions/" + urllib.parse.quote(session_id, safe="") + suffix


_FLEETKIT_FLOOR_STATUS = []   # fk-t31: [module or None, once resolved] (see docs/fleetkit-cutover.md); tests reset it by slice assignment


def _fleetkit_floor_status():
    """fleetkit.floor.status, or None when it does not import. Resolved once, never raises."""
    if _FLEETKIT_FLOOR_STATUS:
        return _FLEETKIT_FLOOR_STATUS[0]
    found = None
    try:
        import os.path as _p
        for attempt in (1, 2):
            try:
                found = __import__("fleetkit.floor.status", fromlist=["session_rows"])
                break
            except ImportError:
                root = _p.dirname(_p.dirname(_p.abspath(__file__)))
                if attempt == 2 or root in sys.path:
                    raise
                sys.path.insert(0, root)
    except Exception as err:   # an absent fleetkit is the documented legacy case; any other import failure is said once
        found = None
        if not (isinstance(err, ModuleNotFoundError) and str(getattr(err, "name", "")).startswith("fleetkit")):
            _fks_note("fleetkit.floor.status did not import (%s: %s); the legacy bodies answer" % (type(err).__name__, err))
    _FLEETKIT_FLOOR_STATUS.append(found)
    return found


def _fks_note(line):
    try:
        sys.stderr.write(line + "\n")
    except Exception:
        pass


def _via_fleetkit_fks(name, legacy, *args):
    """The fleetkit function when there is one, else the legacy body. A fleetkit FloorStatusError becomes the daemon's with the same message;
    any other failure writes one stderr line and the legacy result stands. These functions only read their arguments: a fallback is always safe."""
    mod = _fleetkit_floor_status()
    fn = getattr(mod, name, None) if mod is not None else None
    if fn is None:
        return legacy(*args)
    try:
        return fn(*args)
    except Exception as err:
        if type(err).__name__ == "FloorStatusError":
            raise FloorStatusError(str(err)) from None
        _fks_note("fleetkit floor status %s failed (%s: %s); the legacy body answered" % (name, type(err).__name__, err))
        return legacy(*args)


def session_rows(answer, repo=None):
    return _via_fleetkit_fks("session_rows", _legacy_session_rows, answer, repo)


def format_status_rows(answer, repo=None):
    return _via_fleetkit_fks("format_status_rows", _legacy_format_status_rows, answer, repo)


def format_findings(answer):
    return _via_fleetkit_fks("format_findings", _legacy_format_findings, answer)


def format_console(answer):
    return _via_fleetkit_fks("format_console", _legacy_format_console, answer)


def session_path(session_id, suffix=""):
    return _via_fleetkit_fks("session_path", _legacy_session_path, session_id, suffix)


def _fetch(get, path):
    try:
        return get(path)
    except FloorStatusError:
        raise
    except Exception as err:
        if getattr(err, "status", None) == 404:
            raise FloorStatusError("floor: not available on this switchboard") from None
        raise FloorStatusError("floor: " + _text(err)) from None


def _run(out, action):
    try:
        action()
    except FloorStatusError as err:
        out(str(err), True)
        return 1
    return 0


def status(get, repo, out):
    """`floor status [--repo R]`: lines go to `out`. Returns the exit code."""
    def action():
        for line in format_status_rows(_fetch(get, "/v1/floor/sessions"), repo) or ["no floor sessions"]:
            out(line)
    return _run(out, action)


def findings(get, session_id, out):
    """`floor findings ID`: the id is checked before any call. Returns the exit code."""
    return _run(out, lambda: out(format_findings(_fetch(get, session_path(session_id, "/findings")))))


def console(get, session_id, out):
    """`floor console ID`: the same id check and client as findings. Returns the exit code."""
    return _run(out, lambda: out(format_console(_fetch(get, session_path(session_id, "/console")))))
