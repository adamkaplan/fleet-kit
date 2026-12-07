"""The ONE mapping from live heartbeat tick values to the names of the generated heartbeat_tick table. Pure.

Both tools/fsm_table_heartbeat_tick.py (the generator) and fleetkit/floor/fsm_shadow.py (the shadow hook) import it:
a state is (phase, backoff), read from a real pane dict; the gate's answer is mapped to the table's output name; every
bucket is derived from the thresholds of fleetkit.floor and nothing is retyped.
"""
from __future__ import annotations

from fleetkit.floor import health as H
from fleetkit.floor import tick as T

__all__ = ["BACKOFFS", "OUTCOMES", "PHASES", "VERDICTS", "backoff_of", "camel", "gate_event", "interval_of",
           "next_due_probe", "output_of_gate", "phase_of", "probe_attempting", "state_name", "state_of"]

OUTCOMES = sorted(T.TRANSIENT_STATUSES | T.STRUCTURAL_STATUSES | H.NOT_WAKEABLE_STATUSES) + ["accepted", "paused"]
BACKOFFS = ["noBackoff"] + ["step%d" % s for s in H.BACKOFF_STEPS]
PHASES = ["idle", "attempting", "chronicFailure", "notWakeable"]
VERDICTS = {"chronic": H.CHRONIC_CONSECUTIVE_ERRORS, "healthy": H.CHRONIC_CONSECUTIVE_ERRORS - 1}


def camel(text):
    head, *rest = text.split("_")
    return head + "".join(w.capitalize() for w in rest)


def next_due_probe(pane_id, now, interval_m):
    return now + interval_m


def probe_attempting():
    """The status python gives a claimed slot, read from `claim_slot`."""
    return T.claim_slot("pane-1", {}, 1000000.0, next_due_probe)[0]["status"]


def state_name(state):
    return ".".join(state)


def interval_of(pane):
    return float(pane.get("interval_minutes", T.DEFAULT_INTERVAL_MINUTES))


def backoff_of(pane):
    defers = pane.get("consecutive_defers", 0)
    if not defers:
        return BACKOFFS[0]
    return "step%d" % H.backoff_delay(defers, max(H.BACKOFF_STEPS))


def phase_of(pane, now):
    attempts = pane.get("attempts", [])
    if attempts and attempts[-1].get("status") == probe_attempting():
        return "attempting"
    health = H.compute_pane_health(pane, interval_of(pane), now)
    return "notWakeable" if health["not_wakeable"] else ("chronicFailure" if health["chronic_failure"] else "idle")


def state_of(pane, now):
    """The abstract state (phase, backoff) of a live pane dict."""
    return (phase_of(pane, now), backoff_of(pane))


def gate_event(pane, now, is_paused):
    """The abstract event for the live inputs of `gate`."""
    if is_paused:
        return "paused"
    return "notDue" if now < pane.get("next_due", 0) else "due"


def output_of_gate(answer):
    """The table's output name for the live answer of `gate` (None: the slot may be claimed)."""
    return probe_attempting() if answer is None else camel(answer)
