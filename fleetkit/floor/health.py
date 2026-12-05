"""Pane-liveness model of the heartbeat (S5a), pure: no I/O, no clock reads.

Extracted from bin/fleet-heartbeat, which still uses its own copies; parity is
checked in tests/switchboard/test_fleetkit_floor_health.py. The wiring slice
(S5b) points the daemon here and deletes the copies; the copy ends then.
"""
from __future__ import annotations

from datetime import datetime

__all__ = [
    "BACKOFF_STEPS",
    "CHRONIC_CONSECUTIVE_ERRORS", "CHRONIC_MIN_ATTEMPTS_ZERO_ACCEPTED",
    "CHRONIC_CONSECUTIVE_DEFERS", "CHRONIC_DROP_MIN_ATTEMPTS", "CHRONIC_DROP_RATE",
    "NOT_WAKEABLE_STATUSES", "format_ago", "last_accepted_ts",
    "compute_pane_health", "backoff_delay",
]

# Constants: same values as the module constants of bin/fleet-heartbeat.
BACKOFF_STEPS = (30.0, 60.0, 120.0)
CHRONIC_CONSECUTIVE_ERRORS = 2
CHRONIC_MIN_ATTEMPTS_ZERO_ACCEPTED = 5
CHRONIC_CONSECUTIVE_DEFERS = 6
CHRONIC_DROP_MIN_ATTEMPTS = 8
CHRONIC_DROP_RATE = 0.2          # success rate at or below this counts as dropping
NOT_WAKEABLE_STATUSES = {"wrong_agent_kind"}


def format_ago(seconds):
    seconds = int(seconds)
    if seconds < 0:
        return "just now"
    if seconds < 60:
        return "%ds ago" % seconds
    if seconds < 3600:
        return "%dm ago" % (seconds // 60)
    return "%dh ago" % (seconds // 3600)


def last_accepted_ts(pane_state):
    stamp = pane_state.get("last_accepted")
    if not stamp:
        return None
    try:
        return datetime.fromisoformat(stamp).timestamp()
    except ValueError:
        return None


def _reason(attempts, errors, defers, since_accepted, interval_m):
    """The first chronic-failure reason that applies, as (reason, not_wakeable)."""
    total = len(attempts)
    accepted = sum(1 for a in attempts if a.get("status") == "accepted")
    success_rate = (accepted / total) if total else 1.0
    latest = attempts[-1] if attempts else {}
    if latest.get("status") in NOT_WAKEABLE_STATUSES:
        kind = latest.get("agent_kind") or "unknown"
        return "agent_kind_not_wakeable:%s" % kind, kind
    if errors >= CHRONIC_CONSECUTIVE_ERRORS:
        return "consecutive_errors=%d" % errors, None
    if total >= CHRONIC_MIN_ATTEMPTS_ZERO_ACCEPTED and accepted == 0:
        return "stalled_zero_accepted(%d_attempts)" % total, None
    if defers >= CHRONIC_CONSECUTIVE_DEFERS:
        return "persistent_defers=%d" % defers, None
    if total >= CHRONIC_DROP_MIN_ATTEMPTS and success_rate <= CHRONIC_DROP_RATE:
        # Only chronic once nothing has landed for a long time.
        if since_accepted is not None and since_accepted >= max(3 * interval_m * 60.0, 900.0):
            return "chronic_drop_rate=%.0f%%" % ((1.0 - success_rate) * 100), None
    return None, None


def compute_pane_health(pane_state, interval_m, now_ts):
    """Delivery statistics and chronic-failure judgement for one pane."""
    attempts = pane_state.get("attempts", [])
    total = len(attempts)
    accepted = sum(1 for a in attempts if a.get("status") == "accepted")
    success_rate = (accepted / total) if total else 1.0
    errors = pane_state.get("consecutive_errors", 0)
    defers = pane_state.get("consecutive_defers", 0)
    accepted_ts = last_accepted_ts(pane_state)
    since = (now_ts - accepted_ts) if accepted_ts is not None else None
    reason, not_wakeable = _reason(attempts, errors, defers, since, interval_m)
    return {
        "chronic_failure": reason is not None and not_wakeable is None,
        "chronic_reason": reason,
        "not_wakeable": not_wakeable,
        "total_attempts": total,
        "accepted_attempts": accepted,
        "success_rate": success_rate,
        "consecutive_errors": errors,
        "consecutive_defers": defers,
        "last_accepted_ts": accepted_ts,
    }


def backoff_delay(consecutive_defers, interval_minutes):
    """30s, 60s, then 120s, never longer than the pane's own interval."""
    step = max(0, min(consecutive_defers - 1, len(BACKOFF_STEPS) - 1))
    return min(BACKOFF_STEPS[step], interval_minutes * 60.0)
