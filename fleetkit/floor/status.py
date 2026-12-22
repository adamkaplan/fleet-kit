"""Status model of the Floor author sessions, pure: no I/O, no clock reads.

A strangler duplicate of the same-named functions of bin/floor_status.py; the plan (cutover task fk-t31) is in docs/fleetkit-cutover.md.
"""
from __future__ import annotations

import urllib.parse

__all__ = ["FINISHED_STATES", "FloorStatusError", "repo_key", "session_rows", "format_status_rows", "format_findings", "format_console", "session_path"]

FINISHED_STATES = ("landed", "completed", "merged", "done", "failed", "retired", "cancelled", "canceled", "closed", "abandoned")


def repo_key(value):
    """A repository name for comparing: owner/repo, lower case, from a bare name or a URL form (scheme, host, `.git`, trailing slash dropped)."""
    text = str(value or "").strip().lower()
    for prefix in ("https://", "http://", "ssh://", "git@"):
        if text.startswith(prefix):
            text = text[len(prefix):]
    text = text.rstrip("/")
    if text.endswith(".git"):
        text = text[:-4]
    if "/" in text and (text.split("/", 1)[0] == "github.com" or "." in text.split("/", 1)[0] or ":" in text.split("/", 1)[0]):
        text = text.split("/", 1)[1]
    return text.replace(":", "/", 1) if text.count("/") == 0 and ":" in text else text


class FloorStatusError(Exception):
    """A one-line message for the person."""


def _text(value, limit=200):
    return " ".join(str(value if value is not None else "-").split())[:limit] or "-"


def _fields(row):
    """One reading of a session row, the controller's shape or the older one: id, repo, ref, state, round, sha."""
    rounds = row.get("rounds") if isinstance(row.get("rounds"), int) else row.get("round_num", row.get("round"))
    return {"id": row.get("session_id") or row.get("work_id") or row.get("session") or row.get("id") or row.get("name"), "repo": row.get("repo"),
            "ref": row.get("ref") or row.get("branch"), "state": row.get("state"), "round": rounds, "sha": row.get("landed_sha") or row.get("candidate_sha")}


def session_rows(answer, repo=None):
    """The session dicts of the answer (those of `repo` only, when given). Raises FloorStatusError when the answer has no sessions list."""
    rows = answer.get("sessions") if isinstance(answer, dict) else None
    if not isinstance(rows, list):
        raise FloorStatusError("floor: the switchboard's answer has no sessions list")
    return [row for row in rows if isinstance(row, dict) and not (repo and row.get("repo") != repo)]


def format_status_rows(answer, repo=None):
    """One line per session: id, repo (unless filtered), ref, state, round, rc (when known), sha, reason. `repo` keeps only that repository's sessions."""
    out = []
    for row in session_rows(answer, repo):
        f = _fields(row)
        cols = [_text(f["id"], 80)] + ([] if repo else [_text(f["repo"], 80)]) + [_text(f["ref"], 80), _text(f["state"], 30), "round=" + _text(f["round"], 10)]
        cols += ["rc=" + _text(row.get("rc"), 10)] if row.get("rc") is not None else []
        out.append("  ".join(cols + ["sha=" + _text(f["sha"], 40), _text(row.get("reason"))]))
    return out


def format_findings(answer):
    """The redacted findings text as returned (a string, or a list of strings, under `findings`)."""
    found = answer.get("findings") if isinstance(answer, dict) else None
    if isinstance(found, list):
        found = "\n".join(str(x) for x in found)
    return str(found) if found else "no findings"


def format_console(answer):
    """The console text as returned (a string, or a list of strings, under `console` or `text`); nothing is unredacted here."""
    found = answer.get("console", answer.get("text")) if isinstance(answer, dict) else None
    if isinstance(found, list):
        found = "\n".join(str(x) for x in found)
    return str(found) if found else "no console output"


def session_path(session_id, suffix=""):
    if not isinstance(session_id, str) or not session_id or "/" in session_id:
        raise FloorStatusError("floor findings: the session id must be non-empty and contain no '/'")
    return "/v1/floor/sessions/" + urllib.parse.quote(session_id, safe="") + suffix
