"""The reminders.json store operations (strangler copy of bin/switchboard/reminders.py; the daemon still uses its own).

This copy is temporary (the second owner of the store, and of the parse below, ends with the daemon's copies): the wiring slice makes `bin/` use this module through a shim and deletes the daemon's copies; the
parity tests in tests/switchboard/test_fleetkit_reminders_store.py keep the two from drifting until then.

Not built on `fleetkit.core.state.StateStore`: its output is compact JSON without a trailing newline, it moves a corrupt file
aside instead of refusing, and it writes through `safe_io`; the real `write_reminders` writes `indent=1` JSON plus a newline
under `<name>.<pid>.tmp`, so the bytes would differ. The write is therefore done here with the stdlib.

Differences from the real code: `add_reminder` has no `check_chain` parameter (the self-poll refusal depends on the
delivered-chain logic, not extracted yet); ids come from the injectable `new_id` (default uuid4 hex[:12]); JSON is read through
the `parse` parameter, defaulting to a local copy of `record_json.parse_bounded` (same depth limit, same messages; a parity test
compares the two). This parser copy is deleted in the same wiring slice, when `bin/` is the only caller that supplies `parse`.
Only the filesystem under `state_dir` is touched: no process settings, log output or clock.
"""
from __future__ import annotations

import fcntl
import json
import os
import uuid
from contextlib import contextmanager
from pathlib import Path

from fleetkit.switchboard.reminders import ReminderError, _is_number

REMINDERS = "reminders.json"
REMINDER_LOCK = "reminders.lock"
RECORD_MAX_DEPTH = 64
DROP_HOOK = None  # test hook: called between the snapshot read and the locked drop

__all__ = ["REMINDERS", "REMINDER_LOCK", "reminders_lock", "read_reminders", "write_reminders", "add_reminder",
           "remove_reminders", "cancel_chain", "drop_superseded_item", "parse_bounded"]


def _too_deep(text, limit=RECORD_MAX_DEPTH):
    depth, in_string, escaped = 0, False, False
    for ch in text:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch in "[{":
            depth += 1
            if depth > limit:
                return True
        elif ch in "]}":
            depth -= 1
    return False


def parse_bounded(text):
    """json.loads with a nesting limit of RECORD_MAX_DEPTH; raises ValueError and nothing else."""
    if _too_deep(text):
        raise ValueError("nested deeper than %d" % RECORD_MAX_DEPTH)
    try:
        return json.loads(text)
    except RecursionError:
        raise ValueError("recursion limit") from None


@contextmanager
def reminders_lock(state_dir):
    """Serialises the CLI and the daemon around the read-modify-write of reminders.json."""
    fd = os.open(str(Path(state_dir) / REMINDER_LOCK), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def read_reminders(state_dir, parse=parse_bounded):
    path = Path(state_dir) / REMINDERS
    try:
        raw = parse(path.read_text())
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as err:
        raise ReminderError("cannot read %s: %s" % (path, err)) from None
    items = raw.get("reminders") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        raise ReminderError("%s must hold {\"reminders\": [...]}" % path)
    for item in items:
        if not (isinstance(item, dict) and isinstance(item.get("id"), str) and isinstance(item.get("to"), str)
                and _is_number(item.get("at")) and isinstance(item.get("text"), str)):
            raise ReminderError("%s has a reminder without id, to, at and text: %r" % (path, item))
        if item.get("condition") is not None and not isinstance(item["condition"], dict):
            raise ReminderError("%s has a reminder whose condition is not an object: %r" % (path, item))
    return items


def write_reminders(state_dir, items):
    """Replace reminders.json atomically, mode 0600: a crash leaves the old file or the new one."""
    path = Path(state_dir) / REMINDERS
    temp = path.with_name("%s.%d.tmp" % (REMINDERS, os.getpid()))
    fd = os.open(str(temp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump({"reminders": items}, handle, indent=1, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(str(temp), str(path))
    except BaseException:
        try:
            os.unlink(str(temp))
        except OSError:
            pass
        raise


def add_reminder(state_dir, to, at, created, text, issue=None, sender=None, repo=None, condition=None, key=None,
                 wake_class=None, ttl=None, every=None, new_id=None, parse=parse_bounded):
    if not isinstance(to, str) or not to.strip():
        raise ReminderError("a reminder needs the name of the agent it is for")
    if not text.strip():
        raise ReminderError("a reminder needs text")
    item = {"id": new_id() if new_id else uuid.uuid4().hex[:12], "to": to, "at": float(at), "created": float(created),
            "text": text, "issue": issue, "from": sender}
    for name, value in (("repo", repo), ("wake_class", wake_class)):
        if value:
            item[name] = value
    if condition:
        item["condition"] = dict(condition)
    if key:
        item["key"] = key
    if ttl:
        item["ttl"] = int(ttl)
    if every:
        item["every"] = int(every)
    with reminders_lock(state_dir):
        items = read_reminders(state_dir, parse)
        if key and isinstance(sender, str) and sender.strip():  # one pending per owner and key; others never touched
            items = [i for i in items if not (i.get("key") == key and i.get("from") == sender and i.get("at", 0) > created)]
        write_reminders(state_dir, items + [item])
    return item


def remove_reminders(state_dir, ids, parse=parse_bounded):
    """Drop these ids from reminders.json. Returns the ids that were there."""
    with reminders_lock(state_dir):
        items = read_reminders(state_dir, parse)
        gone = [item["id"] for item in items if item["id"] in ids]
        if gone:
            write_reminders(state_dir, [item for item in items if item["id"] not in ids])
    return gone


def cancel_chain(state_dir, sender, key, parse=parse_bounded):
    """Drop every waiting copy of the chain of this sender and key, in one locked step. Returns the ids dropped."""
    if not key or not isinstance(sender, str) or not sender.strip():
        return []
    with reminders_lock(state_dir):
        items = read_reminders(state_dir, parse)
        gone = [i["id"] for i in items if i.get("key") == key and i.get("from") == sender]
        if gone:
            write_reminders(state_dir, [i for i in items if i["id"] not in gone])
    return gone


def drop_superseded_item(state_dir, item_id, kept_id, parse=parse_bounded):
    """Remove item_id only if kept_id is STILL in the file: one read-modify-write under the lock."""
    if DROP_HOOK is not None:
        DROP_HOOK()
    with reminders_lock(state_dir):
        items = read_reminders(state_dir, parse)
        if not any(i["id"] == kept_id for i in items) or not any(i["id"] == item_id for i in items):
            return False
        write_reminders(state_dir, [i for i in items if i["id"] != item_id])
    return True
