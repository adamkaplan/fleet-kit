"""floor_status: read-only views of the Floor author sessions, behind `fleet-switchboard floor status|findings`.

Client side only: the switchboard serves GET /v1/floor/sessions and GET /v1/floor/sessions/<id>/findings.
A transport is a callable `get(path) -> dict` that raises an error with a `status` attribute (HTTP status or None) when the call fails."""
import sys
import urllib.parse


class FloorStatusError(Exception):
    """A one-line message for the person; `main` prints it and exits 1."""


def _text(value, limit=200):
    return " ".join(str(value if value is not None else "-").split())[:limit] or "-"


def session_rows(answer, repo=None):
    """The session dicts of the answer (those of `repo` only, when given). Raises FloorStatusError when the answer has no sessions list."""
    rows = answer.get("sessions") if isinstance(answer, dict) else None
    if not isinstance(rows, list):
        raise FloorStatusError("floor: the switchboard's answer has no sessions list")
    return [row for row in rows if isinstance(row, dict) and not (repo and row.get("repo") != repo)]


def fetch_session_rows(get, repo=None):
    """GET /v1/floor/sessions through `get` and return the session dicts; raises FloorStatusError (404 included)."""
    return session_rows(_fetch(get, "/v1/floor/sessions"), repo)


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
        key = row.get("work_id") or row.get("session") or row.get("id")
        if isinstance(key, str) and key:
            out[key] = {"state": row.get("state"), "worker": row.get("name"), "title": row.get("title") or row.get("name"), "repo": row.get("repo"),
                        "issue": row.get("issue"), "branch": row.get("branch"), "busy": row.get("busy", True), "agent": row.get("agent"), "mode": row.get("mode"),
                        "rounds": row.get("rounds") if isinstance(row.get("rounds"), int) else row.get("round"), "started_at": row.get("started_at"),
                        "landed_sha": row.get("landed_sha"), "error": row.get("reason") if row.get("state") == "failed" else None, "session": key}
    return out


def format_status_rows(answer, repo=None):
    """One line per session: name, state, round, rc, landed_sha, reason. `repo` keeps only that repository's sessions."""
    out = []
    for row in session_rows(answer, repo):
        out.append("  ".join([_text(row.get("name"), 80), _text(row.get("state"), 30), "round=" + _text(row.get("round"), 10),
                              "rc=" + _text(row.get("rc"), 10), "sha=" + _text(row.get("landed_sha"), 40), _text(row.get("reason"))]))
    return out


def format_findings(answer):
    """The redacted findings text as returned (a string, or a list of strings, under `findings`)."""
    found = answer.get("findings") if isinstance(answer, dict) else None
    if isinstance(found, list):
        found = "\n".join(str(x) for x in found)
    return str(found) if found else "no findings"


def session_path(session_id, suffix=""):
    if not isinstance(session_id, str) or not session_id or "/" in session_id:
        raise FloorStatusError("floor findings: the session id must be non-empty and contain no '/'")
    return "/v1/floor/sessions/" + urllib.parse.quote(session_id, safe="") + suffix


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
