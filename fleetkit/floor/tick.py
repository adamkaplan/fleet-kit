"""The decision logic of the heartbeat pane tick (fk-t28), pure: no I/O, no clock reads.

Extracted from `tick_pane` of bin/fleet-heartbeat, which keeps its own body
during the strangler period (docs/fleetkit-cutover.md). The lock, the state
file and the pause sentinel stay with the caller; the transport, the clock, the
next-due function and the wake message builder are injected.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fleetkit.floor.health import NOT_WAKEABLE_STATUSES, backoff_delay, compute_pane_health

__all__ = [
    "ATTEMPT_HISTORY", "DEFAULT_INTERVAL_MINUTES", "NOT_WAKEABLE_STATUSES",
    "STRUCTURAL_STATUSES", "TRANSIENT_STATUSES",
    "claim_slot", "finish_attempt", "gate", "run_transport", "settle_pane",
    "status_of_unavailable",
]

ATTEMPT_HISTORY = 20
DEFAULT_INTERVAL_MINUTES = 5.0
TRANSIENT_STATUSES = {"busy_or_blocked_or_unknown", "draft_or_unknown", "cli_timeout"}
STRUCTURAL_STATUSES = {"socket_unavailable", "cli_error", "cli_unavailable",
                       "inspection_error", "unavailable"}


def _utc(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds")


def gate(pane_state, now, is_paused):
    """"paused", "not_due", or None when the pane may be ticked."""
    if is_paused:
        return "paused"
    if now < pane_state.get("next_due", 0):
        return "not_due"
    return None


def claim_slot(pane_id, pane_state, now, next_due):
    """Spend the slot before any I/O. Mutates pane_state; returns (attempt, interval_m)."""
    interval_m = float(pane_state.get("interval_minutes", DEFAULT_INTERVAL_MINUTES))
    attempt = {"due": _utc(now), "status": "attempting"}
    pane_state["last_due"] = now
    pane_state["next_due"] = next_due(pane_id, now, interval_m)
    pane_state["attempts"] = (pane_state.get("attempts", []) + [attempt])[-ATTEMPT_HISTORY:]
    return attempt, interval_m


def status_of_unavailable(code):
    """The status for an Unavailable carrying `code`."""
    code = str(code)
    return code if code in (TRANSIENT_STATUSES | STRUCTURAL_STATUSES) else "unavailable"


def run_transport(pane_id, transport, build_message, is_paused, unavailable, on_error):
    """Inspect, then send. Returns (status, observed, delivered).

    `unavailable` is the exception class of a herdr call that could not complete;
    `on_error(pane_id)` is told of any other exception (the caller logs it).
    """
    observed = {}
    delivered = None
    try:
        status, observed = transport.inspect_pane(pane_id)
        if status == "ready":
            message = build_message()
            if is_paused():
                status = "paused"
            else:
                status, send_observed = transport.send_pane(pane_id, message)
                observed.update(send_observed or {})
                if status == "accepted":
                    delivered = message
    except unavailable as err:
        status = status_of_unavailable(err)
    except Exception:
        on_error(pane_id)
        status = "inspection_error"
    return status, observed, delivered


def finish_attempt(attempt, status, observed, finished_ts):
    """Record the outcome on the attempt (mutates it) and return it."""
    attempt.update(status=status, finished=_utc(finished_ts))
    if status == "accepted":
        attempt["accepted"] = _utc(finished_ts)
    if observed.get("pid"):
        attempt["observed_pid"] = observed["pid"]
    if status in NOT_WAKEABLE_STATUSES:
        attempt["agent_kind"] = observed.get("agent_kind")
    return attempt


def settle_pane(pane_id, pane, attempt, status, observed, delivered, now, next_due):
    """Fold the outcome into the re-read pane (mutates it). Returns (interval_m, log lines).

    Each log line is a (level, text) pair for the caller to emit.
    """
    logs = []
    pane["attempts"] = (pane.get("attempts", [])[:-1] + [attempt])[-ATTEMPT_HISTORY:]
    pane["last_due"] = now
    interval_m = float(pane.get("interval_minutes", DEFAULT_INTERVAL_MINUTES))
    if observed:
        pane["last_observed"] = observed

    if status == "accepted":
        pane["consecutive_defers"] = 0
        pane["consecutive_errors"] = 0
        pane["last_accepted"] = _utc(now)
        pane["unacked_wakes"] = int(pane.get("unacked_wakes", 0)) + 1
        if delivered:
            pane["last_message"] = {"timestamp": _utc(now), "text": delivered}
        if pane.get("next_due", 0) <= now:
            pane["next_due"] = next_due(pane_id, now, interval_m)
    elif status in TRANSIENT_STATUSES:
        pane["consecutive_defers"] = pane.get("consecutive_defers", 0) + 1
        delay = backoff_delay(pane["consecutive_defers"], interval_m)
        pane["next_due"] = now + delay
        logs.append(("info", "pane %s deferred (%s, try %d): retrying in %ds" % (
            pane_id, status, pane["consecutive_defers"], int(delay))))
    else:
        pane["consecutive_defers"] = 0
        if pane.get("next_due", 0) <= now:
            pane["next_due"] = next_due(pane_id, now, interval_m)

    if status in STRUCTURAL_STATUSES:
        pane["consecutive_errors"] = pane.get("consecutive_errors", 0) + 1

    health = compute_pane_health(pane, interval_m, now)
    pane["chronic_failure"] = health["chronic_failure"]
    pane["chronic_reason"] = health["chronic_reason"]
    pane["not_wakeable"] = health["not_wakeable"]
    if health["chronic_failure"]:
        logs.append(("warning", "pane %s chronic failure: %s" % (pane_id, health["chronic_reason"])))
    return interval_m, logs
