"""Wake message and composer detection of the heartbeat (S5b), pure: no I/O, no clock reads.

Extracted from bin/fleet-heartbeat, which still uses its own copies; parity is
checked in tests/switchboard/test_fleetkit_floor_wake.py. The copy is kept on
purpose so parity can be proven first; slice S5c points the daemon here (and at
fleetkit.floor.health) and deletes the copies, `format_ago` included.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from fleetkit.floor.health import format_ago, last_accepted_ts

__all__ = [
    "NON_ACK_ESCALATION_THRESHOLD", "PI_FOOTER_MAX_LINES", "WAKEABLE_KINDS",
    "build_wake_message", "opencode_empty_composer", "pi_empty_composer",
]

# Same value as the module constant of bin/fleet-heartbeat.
NON_ACK_ESCALATION_THRESHOLD = 3


def _utc(now):
    # bin/fleet-heartbeat has `utc = ack.utc` (bin/heartbeat-ack, `utc(ts)`);
    # reproduced for a given timestamp only: `now` is never read from a clock.
    return datetime.fromtimestamp(now, timezone.utc).isoformat(timespec="seconds")


def build_wake_message(pane_id, now, pane_state, interval_m, command):
    """One wake. Missed occurrences are coalesced into it, never stacked.

    `command` is required: the caller passes `ack_command()` (no default lookup here).
    """
    interval_s = interval_m * 60.0

    # If we are well past due, say so. An agent that reappears after an outage
    # should know it is looking at a backlog, not at the last five minutes.
    overdue = ""
    accepted_ts = last_accepted_ts(pane_state)
    if accepted_ts is not None:
        elapsed = max(0.0, now - accepted_ts)
        if elapsed > interval_s * 1.5:
            missed = max(1, int(round((elapsed - interval_s) / interval_s)))
            overdue = " (overdue: %d %s missed, last wake %s)" % (
                missed, "occurrence" if missed == 1 else "occurrences", format_ago(elapsed))

    cadence = "%dm" % interval_m if float(interval_m).is_integer() else "%.1fm" % interval_m
    unacked = int(pane_state.get("unacked_wakes", 0))
    escalation = ""
    if unacked >= NON_ACK_ESCALATION_THRESHOLD:
        never = not pane_state.get("last_ack")
        escalation = "\n%s; your cadence is stuck at %s and cannot adapt until you ack." % (
            ("You have NEVER acked (%d wakes unacknowledged)" % unacked) if never
            else ("You have not acked the last %d wakes" % unacked), cadence)

    return (
        "Heartbeat %s%s. Check your workers and the open sub-issues on your charter. "
        "Look for rabbit holes, repeated investigation, scope that nobody approved, and "
        "review loops that have stopped moving. Do the minimum that advances the approved "
        "goal: unblock or redirect stalled work, close finished gates, leave productive "
        "work alone, and do not invent new blockers. Report only meaningful change, with "
        "evidence."
        "%s\n"
        "REQUIRED before you finish this turn - run exactly one:\n"
        "  %s --pane %s --idle   --wake-again-in 45m   # nothing to do; next check in 45 min\n"
        "  %s --pane %s --active --wake-again-in 5m    # work in flight; check back in 5 min"
        % (_utc(now), overdue, escalation, command, pane_id, command, pane_id)
    )



def opencode_empty_composer(screen):
    """True only for a fully visible, empty, closed OpenCode input box.

    This is the draft guard, and it is deliberately the strictest thing here.
    Anything it cannot positively recognise as an empty composer — a clipped
    box, an expanded one, control characters, a prompt we do not know — reads as
    "maybe there is a draft", and the wake is deferred. False negatives cost a
    few minutes; a false positive destroys typed input that was never sent.
    """
    if any(ord(char) < 32 and char != "\n" for char in screen):
        return False
    lines = screen.splitlines()
    ends = [i for i, line in enumerate(lines) if re.fullmatch(r"\s*\u2579\u2580+", line)]
    if not ends:
        return False
    end = ends[-1]
    width = len(lines[end])
    if end < 4 or width < 20:
        return False
    # The row above the bottom border is the status line: "role [auto] · model".
    if not re.fullmatch(r"\s*\u2503\s+[A-Za-z0-9_-]+(?:\s+auto)?\s+\u00b7\s+.+", lines[end - 1][:width]):
        return False
    start = end - 2
    while start >= 0 and re.match(r"\s*\u2503", lines[start][:width]):
        start -= 1
    # An empty composer is exactly three bordered rows. More or fewer means the
    # box is expanded, clipped, or holding a draft above blank lines.
    if start < 0 or end - start - 2 != 3:
        return False
    return all(re.fullmatch(r"\s*\u2503\s*", line[:width]) for line in lines[start + 1:end - 1])


PI_FOOTER_MAX_LINES = 3


def pi_empty_composer(screen):
    """True only for pi's input box, empty, directly above its footer.

    pi draws its editor between two full-width `─` rules, with a short footer
    under the lower one (the working directory, then token and model stats).
    Empty means exactly one blank row between the last two rules, both rules
    the same width, and nothing but a footer of 1–3 non-blank rows below.
    A draft fills that row or adds rows; the slash-command menu opens below
    the lower rule and pushes the footer down. Both read as not ready.
    Captured live with pi 0.85.1.

    A candidate only: it is not in WAKEABLE_KINDS until a pi-native modal
    fixture reads as not ready (see the note there).
    """
    if any(ord(char) < 32 and char != "\n" for char in screen):
        return False
    lines = [line.rstrip() for line in screen.splitlines()]
    while lines and not lines[-1]:
        lines.pop()
    rules = [i for i, line in enumerate(lines) if re.fullmatch(r"\u2500{20,}", line)]
    if len(rules) < 2:
        return False
    top, bottom = rules[-2], rules[-1]
    footer = lines[bottom + 1:]
    if not 1 <= len(footer) <= PI_FOOTER_MAX_LINES or not all(footer):
        return False
    if bottom - top != 2 or len(lines[top]) != len(lines[bottom]):
        return False
    return lines[top + 1] == ""

# The draft guard, per herdr agent kind. A kind is wakeable only if it is listed
# here, and only once its check has fixtures for an empty box (ready), a typed
# draft (not ready) and a dialog or other non-empty screen (not ready). `idle`
# alone never licenses a send: only a positively recognised empty box does.
WAKEABLE_KINDS = {
    "opencode": opencode_empty_composer,
    # pi is a candidate, not registered: pi_empty_composer passes its empty,
    # draft and slash-menu captures, but no pi-native modal (a selector or menu
    # drawn over an empty editor) has been captured to prove it reads as not
    # ready. That is the case where herdr says idle and Enter lands in a menu.
}
