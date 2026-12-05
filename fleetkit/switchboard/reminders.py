"""The pure reminder time grammar (strangler copy of bin/switchboard/reminders.py; the daemon still uses its own).

This copy is temporary: the wiring slice (S6b) makes `bin/` use this module through a shim and deletes the daemon's copies of
these functions, and the parity test goes with them. Until then the parity tests are what keep the two from drifting.

No I/O and no clock reads: `now` is always a parameter. Copied meanings: REMINDER_UNITS from bin/switchboard/handoff.py,
`iso` from bin/decision_core.py, `_is_number` from bin/fleet-switchboard. Error messages are byte for byte the real ones.
"""
from __future__ import annotations

import re
import time
import uuid
from datetime import datetime, timezone

REMINDER_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}
REMINDER_TTL_MAX = 86400
GRID_SECONDS = 900
DELAYED_MARK_SECONDS = 1800

__all__ = ["ReminderError", "REMINDER_UNITS", "REMINDER_TTL_MAX", "GRID_SECONDS", "DELAYED_MARK_SECONDS", "parse_when",
           "parse_ttl", "ttl_text", "grid_when", "parse_every", "next_tick", "rearm_item", "delayed_text", "queue_age"]


class ReminderError(ValueError):
    """A reminder cannot be made."""


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _iso(epoch):
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_when(text, now):
    """`30m`, `+2h`, `1d` (from now), or an ISO-8601 time with an offset or `Z`. Epoch seconds."""
    match = re.fullmatch(r"\+?([0-9]+)([smhd])", text.strip())
    if match:
        return now + int(match.group(1)) * REMINDER_UNITS[match.group(2)]
    try:
        moment = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        raise ReminderError("when must be a delay such as 30m, 2h or 1d, or an ISO time with a zone "
                            "such as 2030-01-02T09:00:00Z, got %r" % text) from None
    if moment.tzinfo is None:
        raise ReminderError("when %r has no time zone; add Z or an offset" % text)
    return moment.timestamp()


def parse_ttl(text):
    """`--ttl 30m` as whole seconds, 1 to 24 hours; ReminderError otherwise."""
    match = re.fullmatch(r"([0-9]{1,9})([smhd])", str(text).strip())
    seconds = int(match.group(1)) * REMINDER_UNITS[match.group(2)] if match else 0
    if not match or seconds < 1 or seconds > REMINDER_TTL_MAX:
        raise ReminderError("--ttl must be a duration such as 30m or 2h, from 1s to 24h, got %r" % str(text)[:40])
    return seconds


def ttl_text(seconds):
    """1800 as `30m`: the largest unit that divides it exactly."""
    seconds = int(seconds)
    for unit, size in (("h", 3600), ("m", 60)):
        if seconds % size == 0:
            return "%d%s" % (seconds // size, unit)
    return "%ds" % seconds


def grid_when(text, now):
    """A delay under 15m is refused, a longer one snaps UP onto the 15-minute UTC grid, an ISO time must be future and on it."""
    at = parse_when(text, now)
    if re.fullmatch(r"\+?[0-9]+[smhd]", text.strip()):
        if at - now < GRID_SECONDS:
            raise ReminderError("a --key or --every reminder needs at least 15m (got %r): use 15m or more, or arm upfront one-shots without --key" % text[:40])
        return float((int(at // GRID_SECONDS) + (1 if at % GRID_SECONDS else 0)) * GRID_SECONDS)
    if at <= now:
        raise ReminderError("a --key or --every reminder at an explicit time must be in the future: %r is in the past (now is %s)" % (text[:40], _iso(now)))
    if at % GRID_SECONDS:
        raise ReminderError("a --key or --every reminder at an explicit time must fall on :00, :15, :30 or :45 UTC with :00 seconds, got %r" % text[:40])
    return at


def parse_every(text):
    """`--every 30m`: seconds, at least 15m and a multiple of 15m."""
    match = re.fullmatch(r"([0-9]{1,6})([mhd])", str(text).strip())
    seconds = int(match.group(1)) * REMINDER_UNITS[match.group(2)] if match else 0
    if seconds < GRID_SECONDS or seconds % GRID_SECONDS:
        raise ReminderError("--every must be a multiple of 15m, at least 15m (15m, 30m, 1h, 2h, 1d), got %r" % str(text)[:40])
    return seconds


def next_tick(at, every, now):
    """The first tick after `now` of the series at, at+every, ...: anchored to the schedule."""
    return at + max(1, int((now - at) // every) + 1) * every


def rearm_item(item, now, new_id=None):
    """The next tick of a delivered `--every` reminder, or None. `new_id` is a callable returning the id (default uuid4 hex[:12])."""
    if not _is_number(item.get("every")) or item["every"] < GRID_SECONDS:
        return None
    ident = new_id() if new_id is not None else uuid.uuid4().hex[:12]
    return dict(item, id=ident, at=float(next_tick(item["at"], item["every"], now)), created=float(now))


def delayed_text(text, sent_at):
    """The reminder text with the first line "delayed: sent HH:MMZ" (UTC)."""
    return "delayed: sent %sZ\n%s" % (time.strftime("%H:%M", time.gmtime(sent_at)), text)


def queue_age(seconds):
    return "%dm" % (max(seconds, 0) // 60) if seconds < 7200 else "%dh" % (seconds // 3600)
