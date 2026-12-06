"""The pure record readers of bin/registry.py (strangler copy; parity tests in tests/switchboard/test_fleetkit_registry.py).

Here: `covers`, `endpoint_problem`, `no_pane_to_judge`, `route_for`, `bell_of`, `evidence_shows_absent` and the constants they read.
No file, process, network or clock is touched.
Status: the legacy functions in bin/registry.py delegate here with a fallback; see docs/fleetkit-cutover.md (registry).
Not here: everything that reads or writes registry.json, the folds and the locks, the charter readers, `pane_record`, `shows_dead`.
"""
from __future__ import annotations

from urllib.parse import parse_qsl, urlsplit

BELL_DEFAULT = False
NO_PANE_KINDS = ("cloud", "orchestrator")
_SECRET_QUERY = ("token", "access_token", "auth", "key", "apikey", "api_key", "secret", "password", "passwd", "sig", "signature", "credential")


def covers(entry, session):
    """True when the retirement `entry` is for THIS session (no session on the record covers nothing)."""
    return isinstance(entry, dict) and entry.get("session") is not None and entry.get("session") == session


def endpoint_problem(fields):
    """Why a row may not be written for its endpoint, or None."""
    if not isinstance(fields, dict) or fields.get("endpoint") is None:
        return None
    value = fields["endpoint"]
    if not isinstance(value, str) or not value.strip() or len(value) > 2000:
        return "endpoint must be a non-empty address string: nothing written"
    if fields.get("pane") is not None:
        return "a row with an endpoint holds no pane: nothing written"
    try:
        parts = urlsplit(value if "//" in value else "//" + value)
        userinfo = "@" in (parts.netloc or "")
        query = parse_qsl(parts.query, keep_blank_values=True)
    except ValueError:
        return "endpoint is not an address: nothing written"
    if userinfo or any(k.lower() in _SECRET_QUERY for k, _ in query):
        return "endpoint holds a credential (an address only): nothing written"
    return None


def no_pane_to_judge(row):
    """This row has no pane to judge: kind `cloud` or `orchestrator`, or an endpoint and no pane."""
    if not isinstance(row, dict):
        return False
    if row.get("kind") in NO_PANE_KINDS:
        return True
    return row.get("endpoint") is not None and not row.get("pane")


def route_for(row):
    """Where a message to this agent would go: its pane, else its registry endpoint; None when neither."""
    if not isinstance(row, dict):
        return None
    if row.get("pane") is not None:
        return {"via": "pane", "to": row["pane"]}
    if row.get("endpoint") is not None:
        return {"via": "endpoint", "to": row["endpoint"]}
    return None


def bell_of(agent):
    """The heartbeat's opt-in of an Agent: its `bell` field when it is a bool, else BELL_DEFAULT."""
    value = agent.get("bell") if isinstance(agent, dict) else None
    return value if isinstance(value, bool) else BELL_DEFAULT


def evidence_shows_absent(evidence):
    """The pane was read (pane_listed is not None) and the process was checked and not found."""
    return isinstance(evidence, dict) and evidence.get("pane_listed") is not None and evidence.get("process_found") is False
