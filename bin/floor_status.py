"""floor_status: read-only views of the Floor author sessions, behind `fleet-switchboard floor status|findings`.

Client side only: the switchboard serves GET /v1/floor/sessions and GET /v1/floor/sessions/<id>/findings.
A transport is a callable `get(path) -> dict` that raises an error with a `status` attribute (HTTP status or None) when the call fails."""
import urllib.parse


class FloorStatusError(Exception):
    """A one-line message for the person; `main` prints it and exits 1."""


def _text(value, limit=200):
    return " ".join(str(value if value is not None else "-").split())[:limit] or "-"


def format_status_rows(answer, repo=None):
    """One line per session: name, state, round, rc, landed_sha, reason. `repo` keeps only that repository's sessions."""
    rows = answer.get("sessions") if isinstance(answer, dict) else None
    if not isinstance(rows, list):
        raise FloorStatusError("floor: the switchboard's answer has no sessions list")
    out = []
    for row in rows:
        if not isinstance(row, dict) or (repo and row.get("repo") != repo):
            continue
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
