"""The repeat-suppression store of bin/switchboard/reminders.py (strangler copy; the daemon calls these through its wrappers and keeps the
`_legacy_` bodies; parity tests in tests/switchboard/test_fleetkit_reminders_repeat.py).

Here: `read_record_file`, `repeat_key`, `last_send_at`, `repeat_held`, `repeat_record` and `add_repeat_reminder`. The only I/O is the
files under `state_dir` the legacy code already touches (`reminder-repeats.json`, `last-reports.json`, the reminders lock), byte for byte
the same. `now` is a parameter. JSON is read through the `parse` parameter (the daemon passes its own `record_json.parse_bounded`; the
default is the fleetkit copy in reminders_store). `add_repeat_reminder` takes the reminder writer as `add` (the daemon passes its own
`add_reminder`, which carries the self-poll chain check this module does not know).

Live state: once `repeat_record` starts to write, or `add` has been called, a failure is raised as `RepeatWriteError` (its `__cause__` is
the real error) so that the caller never repeats the write; a failure before that is the plain error and a fallback repeats nothing.
"""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path

from fleetkit.switchboard.reminders import _is_number
from fleetkit.switchboard.reminders_store import parse_bounded, reminders_lock

REPEAT_WINDOW = 6 * 3600
REPEAT_FILE = "reminder-repeats.json"
LAST_REPORT_FILE = "last-reports.json"
RECORD_CAP = 1000000   # bytes a state record may have before it is not read

__all__ = ["REPEAT_WINDOW", "REPEAT_FILE", "LAST_REPORT_FILE", "RECORD_CAP", "RepeatWriteError", "read_record_file", "repeat_key",
           "last_send_at", "repeat_held", "repeat_record", "add_repeat_reminder"]


class RepeatWriteError(Exception):
    """A failure after a write may have started; `__cause__` is the real error. Never retry."""


def read_record_file(path, cap=RECORD_CAP, parse=None):
    """THE safe reader of a small JSON state record: never follows a symlink, never blocks on a FIFO or device, refuses a file that is not
    regular or is over `cap` bytes. Returns the parsed value or None (missing, unsafe, too big or damaged)."""
    parse = parse_bounded if parse is None else parse
    try:
        fd = os.open(str(path), os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > cap:
            return None
        data = os.read(fd, cap + 1)
    except OSError:
        return None
    finally:
        os.close(fd)
    try:
        return parse(data.decode("utf-8"))
    except (ValueError, UnicodeError):
        return None


def _repeat_read(state_dir, parse=None):
    raw = read_record_file(Path(state_dir) / REPEAT_FILE, parse=parse)
    return raw if isinstance(raw, dict) else {}


def _read_small(state_dir, name, parse=None):
    raw = read_record_file(Path(state_dir) / name, parse=parse)
    return {k: v for k, v in raw.items() if isinstance(v, dict)} if isinstance(raw, dict) else {}


def last_send_at(state_dir, sender, recipient, parse=None):
    """When `sender` last sent to `recipient` (last-reports.json `send_to`), or None."""
    try:
        entry = _read_small(state_dir, LAST_REPORT_FILE, parse).get(sender, {})
        sent = (entry.get("send_to") or {}).get(recipient)
    except (OSError, AttributeError):
        return None
    return float(sent) if _is_number(sent) else None


def repeat_key(kind, subject, to):
    return "%s|%s|%s" % (kind, subject, to)


def repeat_held(state_dir, to, kind, subject, state, now, first=False, answered_at=None, window=None, parse=None):
    """True when a reminder of this (kind, subject, state) for `to` is a repeat to hold back. Writes nothing.
    A first sight, a changed state and a `first` report are never held. An unchanged state is held for `window` seconds (6 hours) after it
    was delivered. ANSWERED means `answered_at`: it silences an unchanged state for `window` after the answer, never longer.
    A clock that went backwards (now before the record) is no reason to hold: it is due."""
    window = REPEAT_WINDOW if window is None else window
    before = _repeat_read(state_dir, parse).get(repeat_key(kind, subject, to))
    if first or not (isinstance(before, dict) and before.get("state") == state and _is_number(before.get("at"))):
        return False
    if now < before["at"]:
        return False
    if answered_at is not None and answered_at >= before["at"] and now - answered_at < window:
        return True
    return now - before["at"] < window


def repeat_record(state_dir, to, kind, subject, state, now, window=None, parse=None):
    """Remember that this (kind, subject, state) was delivered at `now`; forgets the keys older than twice the window."""
    window = REPEAT_WINDOW if window is None else window
    with reminders_lock(state_dir):
        known = _repeat_read(state_dir, parse)
        known[repeat_key(kind, subject, to)] = {"state": state, "at": float(now)}
        known = {k: v for k, v in known.items() if isinstance(v, dict) and _is_number(v.get("at")) and not now - v["at"] > 2 * window}
        path = Path(state_dir) / REPEAT_FILE
        temp = path.with_name("%s.%d.tmp" % (REPEAT_FILE, os.getpid()))
        fd = os.open(str(temp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)   # a failure to open is before any write: the plain error
        try:   # from here a write may have started
            try:
                with os.fdopen(fd, "w") as handle:
                    handle.write(json.dumps(known, sort_keys=True))
                os.replace(str(temp), str(path))
            except BaseException:
                try:
                    os.unlink(str(temp))
                except OSError:
                    pass
                raise
        except Exception as err:
            raise RepeatWriteError(str(err)) from err


def add_repeat_reminder(state_dir, to, at, created, text, kind, subject, state, first=False, answered_at=None, window=REPEAT_WINDOW,
                        add=None, parse=None, **more):
    """`add(state_dir, to, at, created, text, **more)` behind the repeat rule: returns the item, or None when it is a repeat held back. The
    repeat is recorded only AFTER the reminder was stored: a failed add leaves nothing recorded, so the next tick delivers it."""
    if add is None:
        raise ValueError("add_repeat_reminder needs the reminder writer `add`")
    if repeat_held(state_dir, to, kind, subject, state, at, first=first, answered_at=answered_at, window=window, parse=parse):
        return None
    try:   # from here the reminder may have been stored
        item = add(state_dir, to, at, created, text, **more)
        repeat_record(state_dir, to, kind, subject, state, at, window=window, parse=parse)
    except Exception as err:
        raise RepeatWriteError(str(err)) from err
    return item
