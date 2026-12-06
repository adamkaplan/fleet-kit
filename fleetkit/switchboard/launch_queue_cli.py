"""The pure text of the `queue` command: what `cmd_queue` prints and the help text of `add_queue_parsers` (strangler copy).

The command itself (the engine, the caller, the wake, the reads and the writes) stays in `bin/switchboard/launch_queue.py`; only the
strings are here, so each function takes plain values and returns text. The duplicate of the legacy `_legacy_queue_*` bodies stays
during the strangler period (docs/fleetkit-cutover.md, fk-t19) and `tests/switchboard/test_fleetkit_queue_cli.py` keeps the two from
drifting. No I/O, no clock, no process settings.
"""
from __future__ import annotations

QUEUE_CLI_HELP = {
    "queue": "The standing launch queue: add, change, list; the cloud lane reads it at a free slot",
    "add": "Queue one pod to launch",
    "list": "The queue in launch order",
    "next": "The entries to launch at FREE free slots",
    "status": "The cloud lane's answer for an entry",
    "add-repo": "owner/repo for a bare --plan-issue number",
}


def queue_help(name):
    """The help text of the sub-command or flag `name`; "Priority an entry you queued"-style text for `priority` and `cancel`."""
    if name in ("priority", "cancel"):
        return "%s an entry you queued" % name.capitalize()
    return QUEUE_CLI_HELP[name]


def queue_add_lines(key, wake_failed):
    """The lines printed after an add: the id, then the one line saying the wake failed when it did."""
    lines = [str(key)]
    if wake_failed:
        lines.append("queue: the wake failed; the entry %s is written" % key)
    return lines


def queue_change_lines(action, key, note):
    """The lines printed after a priority or cancel: the action line, then the note when there is one."""
    lines = ["%s: %s" % (action, key)]
    if note:
        lines.append(note)
    return lines


def queue_join(lines):
    """The one text to print for a list of lines, or None when there is nothing to print."""
    return "\n".join(lines) if lines else None


def queue_status_line(key, state):
    return "status: %s %s" % (key, state)


def queue_refusal_line(err):
    return "queue: %s" % err
