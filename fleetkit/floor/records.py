"""The pure readers of bin/health_records.py (strangler copy; parity tests in tests/switchboard/test_fleetkit_floor_records.py).

Here: `num`, `name`, `message_tokens`, `context_limit`, `tool_series` and `tool_state`, with the constants they read. No file, process,
network or clock is touched: `now` is a parameter. Status: the legacy functions `message_tokens`, `context_limit`, `tool_series` and
`tool_state` delegate here directly, with no fallback; see docs/fleetkit-cutover.md (health_records).
Not here: `read_tool_file` (a file), `Recorder` (a lock and a clock) and `_hour`.
"""
from __future__ import annotations

__all__ = ["TOOL_STALE", "TOOL_WINDOW", "MAX_AGENTS", "NAME_MAX", "num", "name", "message_tokens", "context_limit", "tool_series", "tool_state"]

TOOL_STALE = 180
TOOL_WINDOW = 15
MAX_AGENTS = 500
NAME_MAX = 80


def num(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value and value not in (float("inf"), float("-inf"))


def name(value):
    """A name that is safe to keep: one line, bounded, printable."""
    text = "".join(c for c in str(value) if c.isprintable())[:NAME_MAX]
    return text or None


def message_tokens(message):
    """Tokens of the message's prompt and answer (input + output + reasoning + cache read and write), or None."""
    tokens = message.get("tokens") if isinstance(message, dict) else None
    if not isinstance(tokens, dict):
        return None
    cache = tokens.get("cache") if isinstance(tokens.get("cache"), dict) else {}
    parts = [tokens.get("input"), tokens.get("output"), tokens.get("reasoning"), cache.get("read"), cache.get("write")]
    if not any(num(p) for p in parts):
        return None
    return sum(p for p in parts if num(p))


def context_limit(message):
    """The model's context window where the message's own model info names it, else None (not recorded). Never guessed."""
    model = message.get("model") if isinstance(message, dict) else None
    if not isinstance(model, dict):
        return None
    for key in ("contextLimit", "context", "contextWindow"):
        if num(model.get(key)) and model[key] > 0:
            return model[key]
    limit = model.get("limit")
    if isinstance(limit, dict) and num(limit.get("context")) and limit["context"] > 0:
        return limit["context"]
    return None


def tool_series(body, now):
    """{session: [TOOL_WINDOW ints]} from the plugin's counter file body, or {} when it is missing, malformed or stale (not recorded)."""
    if not isinstance(body, dict) or not num(body.get("written_at")) or now - body["written_at"] > TOOL_STALE:
        return {}
    sessions = body.get("sessions")
    if not isinstance(sessions, dict):
        return {}
    end = int(now // 60)
    out = {}
    for session, minutes in list(sessions.items())[:MAX_AGENTS]:
        label = name(session)
        if label is None or not isinstance(minutes, dict):
            continue
        series = [0] * TOOL_WINDOW
        for key, count in minutes.items():
            try:
                age = end - int(key)
            except (TypeError, ValueError):
                continue
            if 0 <= age < TOOL_WINDOW and num(count) and count >= 0:
                series[TOOL_WINDOW - 1 - age] = int(count)
        out[label] = series
    return out


def tool_state(body, now):
    """Why the tool-call series is what it is: "ok" (a fresh counter file), "stale" (the plugin left one, but it is old: not running) or
    "missing" (no readable file: the plugin that counts is not installed in the agents' profile)."""
    if not isinstance(body, dict):
        return "missing"
    return "ok" if num(body.get("written_at")) and now - body["written_at"] <= TOOL_STALE else "stale"
