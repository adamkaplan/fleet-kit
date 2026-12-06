"""The late-reminder readers of bin/switchboard/reminders.py (strangler copy; the daemon calls these through its wrappers and keeps the
`_legacy_` bodies; parity tests in tests/switchboard/test_fleetkit_reminders_late.py).

Here: `reminder_bound`, `late_reminder_counts`, `late_reminder_worst` and `late_reminder_lines`. The only I/O is the bounded tail read of
`<state_dir>/audit.jsonl` (`audit_tail_lines`); the counting itself is pure over those lines (`late_counts_from_lines`,
`late_worst_from_lines`) and `now` is a parameter. The audit parser is injected (`parse`; the daemon passes its own `record_json.parse_bounded`, the
default is the fleetkit copy of it in reminders_store). The two legacy readers repeated one parse loop; here it is `_pair_reminders`.
"""
from __future__ import annotations

from datetime import datetime

from fleetkit.switchboard.facts import is_number
from fleetkit.switchboard.reminders_store import parse_bounded

AUDIT_TAIL_BYTES = 8 * 1024 * 1024   # only a bounded TAIL of the audit is ever read

__all__ = ["reminder_bound", "audit_tail_lines", "late_counts_from_lines", "late_worst_from_lines",
           "late_reminder_counts", "late_reminder_worst", "late_reminder_lines"]


def reminder_bound(config, item):
    """#1728: the bound in SECONDS of a due reminder: `checkpoint_bound_minutes` (default 5) for one a launch checkpoint set (its condition names
    the worker, or the overdue one to its boss), else `reminder_bound_minutes` (default 10)."""
    condition = item.get("condition") if isinstance(item.get("condition"), dict) else {}
    checkpoint = "while_running" in condition or "unless_report_from" in condition
    key, default = ("checkpoint_bound_minutes", 5) if checkpoint else ("reminder_bound_minutes", 10)
    minutes = config.get(key, default)
    return (minutes if is_number(minutes) and minutes >= 0 else default) * 60


def _epoch(text):
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def audit_tail_lines(state_dir):
    """The lines of the last AUDIT_TAIL_BYTES of `<state_dir>/audit.jsonl` (the first partial line dropped); None when it cannot be read."""
    try:
        with open(str(state_dir) + "/audit.jsonl", "rb") as handle:
            size = handle.seek(0, 2)
            handle.seek(max(0, size - AUDIT_TAIL_BYTES))
            data = handle.read(AUDIT_TAIL_BYTES)
            if size > AUDIT_TAIL_BYTES:
                data = data.partition(b"\n")[2]
        return data.decode("utf-8", errors="replace").splitlines()
    except OSError:
        return None


def _pair_reminders(lines, with_condition, parse):
    """({id: (lane, due epoch[, item])}, {id: first delivery epoch}) from the audit lines: each `reminder.add` is paired with the FIRST
    `v2.synthetic` line whose keys hold `reminder:<id>`."""
    added, delivered = {}, {}
    for line in lines:
        try:
            entry = parse(line)
        except ValueError:
            continue
        if not isinstance(entry, dict):
            continue
        detail = entry.get("detail") if isinstance(entry.get("detail"), dict) else {}
        if entry.get("event") == "reminder.add" and detail.get("id") is not None:
            row = (entry.get("subject"), _epoch(detail.get("at")))
            if with_condition:
                row += ({"condition": {"unless_report_from": 1} if detail.get("for") else {}},)
            added[str(detail["id"])] = row
        elif entry.get("event") == "v2.synthetic":
            for key in detail.get("keys") or []:
                if isinstance(key, str) and key.startswith("reminder:"):
                    delivered.setdefault(key[len("reminder:"):], _epoch(entry.get("ts")))
    return added, delivered


def late_counts_from_lines(lines, config, now, parse=parse_bounded):
    """{lane: reminders delivered LATER than their bound in the last 24 hours} from the audit lines."""
    added, delivered = _pair_reminders(lines, True, parse)
    counts = {}
    for item_id, (lane, due, item) in added.items():
        counts.setdefault(lane, 0)
        sent = delivered.get(item_id)
        if due is not None and sent is not None and sent >= now - 86400 and sent - due > reminder_bound(config, item):
            counts[lane] += 1
    return counts


def late_worst_from_lines(lines, now, parse=parse_bounded):
    """{lane: worst lateness in seconds (0 when on time)} for reminders delivered in the last 24 hours, from the audit lines."""
    added, delivered = _pair_reminders(lines, False, parse)
    worst = {}
    for item_id, (lane, due) in added.items():
        sent = delivered.get(item_id)
        if due is not None and sent is not None and sent >= now - 86400:
            worst[lane] = max(worst.get(lane, 0), sent - due, 0)
    return worst


def late_reminder_counts(state_dir, config, now, parse=parse_bounded):
    """#1728: {lane: reminders delivered later than their bound in the last 24 hours}; {} when the audit cannot be read."""
    lines = audit_tail_lines(state_dir)
    return {} if lines is None else late_counts_from_lines(lines, config, now, parse)


def late_reminder_worst(state_dir, now, parse=parse_bounded):
    """{lane: worst lateness in seconds} for reminders delivered in the last 24 hours; {} when the audit cannot be read."""
    lines = audit_tail_lines(state_dir)
    return {} if lines is None else late_worst_from_lines(lines, now, parse)


def late_reminder_lines(state_dir, config, now, parse=parse_bounded):
    """One `status` line per lane: how many reminders came later than their bound in the last 24 hours, and the worst lateness."""
    worst = late_reminder_worst(state_dir, now, parse)
    return ["      reminders  %s: %d later than the bound in 24h, worst %dm" % (lane, n, int(worst.get(lane, 0) // 60))
            for lane, n in sorted(late_reminder_counts(state_dir, config, now, parse).items())]
