"""The rearm path of a recurring reminder (strangler copy of `rearm_item`, `note_self_wake` and `write_text_atomic` of
bin/switchboard/reminders.py; the daemon calls these through its wrappers and keeps the `_legacy_` bodies).

Ids come from the injectable `new_id` and the moment is always the `now` parameter: no clock read. The self-wake note touches only
`self-wakes.json` and the lock file under `state_dir`; the safe JSON reader is the caller's (`read_record`), so this module parses
no untrusted JSON of its own. The parity tests are in tests/switchboard/test_fleetkit_reminders_rearm.py.
"""
from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

from fleetkit.switchboard.reminders import GRID_SECONDS, ReminderError, _is_number, next_tick
from fleetkit.switchboard.reminders_store import reminders_lock

SELF_WAKE_FILE = "self-wakes.json"

__all__ = ["ReminderError", "SELF_WAKE_FILE", "rearm_item", "prune_self_wakes", "note_self_wake", "write_text_atomic"]


def rearm_item(item, now, new_id=None):
    """The next tick of a delivered `--every` reminder, or None. `new_id` is a callable returning the id (default uuid4 hex[:12])."""
    if not _is_number(item.get("every")) or item["every"] < GRID_SECONDS:
        return None
    ident = new_id() if new_id is not None else uuid.uuid4().hex[:12]
    return dict(item, id=ident, at=float(next_tick(item["at"], item["every"], now)), created=float(now))


def prune_self_wakes(known, now):
    """The self-wake notes still recent (under two grid steps old); anything that is not a well-formed note is dropped."""
    return {k: v for k, v in (known if isinstance(known, dict) else {}).items()
            if isinstance(v, dict) and _is_number(v.get("at")) and now - v["at"] < 2 * GRID_SECONDS}


def write_text_atomic(path, text):
    temp = path.with_name("%s.%d.tmp" % (path.name, os.getpid()))
    fd = os.open(str(temp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(str(temp), str(path))
    finally:
        if os.path.exists(str(temp)):
            os.unlink(str(temp))


def note_self_wake(state_dir, name, now, read_record, write=write_text_atomic):
    """Remember that a self-set reminder reached `name` at `now`. `read_record(path)` is the caller's safe JSON reader."""
    with reminders_lock(state_dir):
        known = prune_self_wakes(read_record(Path(state_dir) / SELF_WAKE_FILE), now)
        known[name] = {"at": float(now)}
        write(Path(state_dir) / SELF_WAKE_FILE, json.dumps(known, sort_keys=True))
