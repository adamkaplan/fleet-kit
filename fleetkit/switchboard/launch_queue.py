"""The launch queue store: the append-only `launch-queue.jsonl` and its status file (strangler copy of bin/switchboard/reminders.py).

This copy is temporary: the wiring slice makes `bin/` use this module through a shim and deletes the daemon's copies; the parity
tests in tests/switchboard/test_fleetkit_launch_queue.py keep the two from drifting until then.

Not built on `fleetkit.core.state.StateStore`: that reads and writes whole JSON documents, which does not fit an append-only
JSONL file with one O_APPEND write per line. The stdlib is used directly.

Not in this slice: the reads and writes of `queue_next` (only its selection is here, as `queue_next_plan`), `queue_live_hash`, `queue_approvals`, `cmd_queue`, `add_queue_parsers` and anything that
reads GitHub or the daemon's approvals.

Differences from the real code: refusals raise `QueueError` (a ValueError, same message); JSON is read through the `parse`
parameter, defaulting to `reminders_store.parse_bounded` (the one fleetkit copy of `record_json.parse_bounded`); `iso` is a local copy of the decision core's. Only the
filesystem under `state_dir` is touched: no process settings, log output or clock (`moment` is a parameter).
"""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from fleetkit.switchboard.reminders import queue_age
from fleetkit.switchboard.reminders_store import parse_bounded

QUEUE_FILE = "launch-queue.jsonl"
QUEUE_STATUS_FILE = "launch-queue.status.jsonl"
QUEUE_LINE_MAX = 2000
QUEUE_STALE_SECONDS = 120 * 60
QUEUE_CLOUD_LANE = "fleet-cloud"
QUEUE_REFUSED = 1
QUEUE_KINDS = ("builder", "tester", "measure")
QUEUE_KEYS = ("id", "enqueued", "lane", "name", "kind", "ask", "brief_file", "base_branch", "wip_branch", "role", "reports_to", "shape",
              "idle", "hard", "priority", "plan_issue", "plan_hash_full", "approved_by", "approved_at", "until")
QUEUE_STATES = ("queued", "waiting", "launched", "refused", "stale", "superseded", "finished")
QUEUE_GONE = ("launched", "finished", "superseded")
QUEUE_PLAIN_EVENTS = ("entry", "cancel", "priority")   # the live ops; a status line's event is `note` + its phase

__all__ = ["QueueError", "QUEUE_PLAIN_EVENTS", "abstract_event", "abstract_state", "abstract_state_name", "queue_abstract_state", "QUEUE_FILE", "QUEUE_STATUS_FILE", "QUEUE_LINE_MAX", "QUEUE_STALE_SECONDS", "QUEUE_CLOUD_LANE",
           "QUEUE_REFUSED", "QUEUE_KINDS", "QUEUE_KEYS", "QUEUE_STATES", "QUEUE_GONE", "queue_append", "queue_lines",
           "queue_epoch", "queue_fold", "queue_view", "queue_note", "queue_add", "queue_change", "queue_hash",
           "queue_list_lines", "queue_next_plan", "queue_age", "parse_bounded"]


class QueueError(ValueError):
    """A refusal of the queue, one line."""


def _iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def queue_append(path, record):
    data = (json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    if len(data) > QUEUE_LINE_MAX + 1:
        raise QueueError("a queue line is at most %d bytes" % QUEUE_LINE_MAX)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, data)   # one O_APPEND write: one line, never half read
    finally:
        os.close(fd)


def queue_lines(path, keys, tail=None, parse=parse_bounded):
    """([(line number, record)], [bad line numbers]): a missing file is empty; a bad line is counted, never raised."""
    try:
        with open(str(path), "rb") as handle:
            if tail:
                handle.seek(0, os.SEEK_END)
                handle.seek(max(0, handle.tell() - tail))
            raw = handle.read()
    except FileNotFoundError:
        return [], []
    except OSError:
        return [], [0]
    good, bad = [], []
    for number, line in enumerate(raw.split(b"\n"), 1):
        if not line.strip():
            continue
        try:
            if len(line) > QUEUE_LINE_MAX:
                raise ValueError("long")
            record = parse(line.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            bad.append(number)
            continue
        if isinstance(record, dict) and all(isinstance(record.get(key), str) for key in keys):
            good.append((number, record))
        else:
            bad.append(number)
    return good, bad


def queue_epoch(text):
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except (ValueError, AttributeError):
        return None


def queue_fold(state_dir):
    """(entries by id in file order, last status by id, bad entry lines, bad status lines): the last line of an id decides."""
    entries, status = {}, {}
    lines, bad = queue_lines(Path(state_dir) / QUEUE_FILE, ("id",))
    for number, rec in lines:
        key = rec["id"]
        if rec.get("op") is None:
            if isinstance(rec.get("name"), str) and (key not in entries or entries[key]["lane"] == rec.get("lane")):
                entries[key] = dict(rec, line=number)
            else:
                bad.append(number)
        elif key in entries and rec.get("lane") == entries[key]["lane"]:
            if rec["op"] == "priority" and isinstance(rec.get("priority"), int):
                entries[key]["priority"] = rec["priority"]
            elif rec["op"] == "cancel":
                entries[key]["cancelled"] = True
    rows, bad_status = queue_lines(Path(state_dir) / QUEUE_STATUS_FILE, ("id", "state"))
    for _, rec in rows:
        status[rec["id"]] = rec
    return entries, status, sorted(bad), bad_status


def abstract_event(live):
    """The table's event name of a live op or status phase: entry, cancel, priority, or note<Phase> (THE one mapping, shared by the
    table generator and the shadow hook)."""
    return live if live in QUEUE_PLAIN_EVENTS else "note" + str(live).capitalize()


def abstract_state(entries, status, key):
    """The table's state of an id, (phase, cancelled, skipped), from the fold's `entries` and `status`; None for an unknown id."""
    if key not in entries:
        return None
    last = status.get(key) or {}
    skipped = last.get("state") == "refused" and last.get("rev", 0) >= entries[key]["line"]   # queue_view's own test
    return (last.get("state") or "queued", bool(entries[key].get("cancelled")), skipped)


def abstract_state_name(state):
    """The table's name of a (phase, cancelled, skipped) state: the three fields joined with '.'."""
    return ".".join([state[0]] + ["true" if flag else "false" for flag in state[1:]])


def queue_abstract_state(state_dir, key):
    """`abstract_state` of the id as the files on disk fold now."""
    entries, status, _, _ = queue_fold(state_dir)
    return abstract_state(entries, status, key)


def queue_view(state_dir, moment):
    """(live entries in launch order, each with age, state and stale; the unreadable line numbers)."""
    entries, status, bad, bad_status = queue_fold(state_dir)
    view = []
    for key, entry in entries.items():
        last = status.get(key) or {}
        if entry.get("cancelled") or last.get("state") in QUEUE_GONE:
            continue
        queued = queue_epoch(entry.get("enqueued") or "")
        until = queue_epoch(entry["until"]) if isinstance(entry.get("until"), str) else None
        age = moment - queued if queued is not None else QUEUE_STALE_SECONDS + 1
        stale = moment > until if until is not None else age > QUEUE_STALE_SECONDS
        refused = last.get("state") == "refused" and last.get("rev", 0) >= entry["line"]
        priority = entry["priority"] if isinstance(entry.get("priority"), int) else 5
        view.append(dict(entry, age=age, state=last.get("state") or "queued", reason=last.get("reason"), stale=stale, skipped=refused, order=(priority, queued or 0, key)))
    view.sort(key=lambda item: item["order"])
    return view, bad + bad_status


def queue_note(state_dir, key, state, moment, pod=None, reason=None, env=None):
    """One status line of the cloud lane's answers; `rev` is how many lines of the queue it has seen.

    With FLEET_FSM_SHADOW_LAUNCH_QUEUE set in `env` (default: the process environment) the transition is also compared with the
    generated table, record-only (see launch_queue_shadow.py); the write and its result never change."""
    before = _shadow_before(state_dir, key, env)
    _note_write(state_dir, key, state, moment, pod, reason)
    _shadow_after(before, state_dir, key, state, env)


def _shadow_before(state_dir, key, env):
    try:
        from fleetkit.switchboard import launch_queue_shadow as shadow
        return shadow.before(state_dir, key, env)
    except Exception as exc:
        _shadow_failed(exc)


def _shadow_after(before, state_dir, key, state, env):
    if before is None:
        return
    try:
        from fleetkit.switchboard import launch_queue_shadow as shadow
        shadow.after(before, state_dir, key, state, env)
    except Exception as exc:
        _shadow_failed(exc)


def _shadow_failed(exc):
    try:
        print("fsm-shadow: %s: %s" % (type(exc).__name__, exc), file=sys.stderr)
    except Exception:
        pass


def _note_write(state_dir, key, state, moment, pod, reason):
    seen = max([n for n, _ in queue_lines(Path(state_dir) / QUEUE_FILE, ("id",))[0]] or [0])
    rec = {"id": key, "state": state, "at": _iso(moment), "rev": seen}
    if pod:
        rec["pod"] = pod
    if reason:
        rec["reason"] = reason
    queue_append(Path(state_dir) / QUEUE_STATUS_FILE, rec)


def _check_builder(fields):
    """The plan_issue of a builder entry, in owner/repo#N form."""
    issue = fields.get("plan_issue")
    if isinstance(issue, str) and re.fullmatch(r"[0-9]+", issue):
        if not (isinstance(fields.get("repo"), str) and re.fullmatch(r"[^/\s#]+/[^/\s#]+", fields["repo"])):
            raise QueueError("plan_issue %s is a bare number: give --repo owner/repo or the whole owner/repo#N" % issue)
        return dict(fields, plan_issue="%s#%s" % (fields["repo"], issue))
    if not (isinstance(issue, str) and re.fullmatch(r"[^/\s#]+/[^/\s#]+#[0-9]+", issue)):
        raise QueueError("plan_issue is owner/repo#N, the form of the plan.approved audit event")
    return fields


def queue_add(state_dir, lane, fields, moment):
    """The id of the new entry, or a QueueError with the one line of the refusal."""
    view, _ = queue_view(state_dir, moment)
    if any(item["name"] == fields.get("name") for item in view):
        raise QueueError("%s is already queued" % fields.get("name"))
    if not isinstance(fields.get("ask"), int):
        raise QueueError("--ask is required: the issue number the pod works under")
    if fields.get("kind") not in QUEUE_KINDS:
        raise QueueError("kind is one of %s" % ", ".join(QUEUE_KINDS))
    if not (isinstance(fields.get("name"), str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", fields["name"])):
        raise QueueError("name is 1 to 64 letters, digits, dots, dashes")
    if not (isinstance(fields.get("brief_file"), str) and fields["brief_file"].startswith("/")):
        raise QueueError("brief_file is the absolute path of the brief")
    if fields.get("kind") == "builder":
        fields = _check_builder(fields)
    digits = re.sub(r"[^0-9]", "", _iso(moment))
    key = "q-%s-%s-%s" % (digits[:8], digits[8:14], fields.get("ask"))
    entry = {k: v for k, v in fields.items() if k in QUEUE_KEYS and v is not None}
    entry.update(id=key, enqueued=_iso(moment), lane=lane)
    queue_append(Path(state_dir) / QUEUE_FILE, entry)
    return key


def queue_change(state_dir, lane, key, op, moment, audit, number=None):
    """Priority or cancel by the lane that queued the entry: one line appended, one audit line."""
    entries, _, _, _ = queue_fold(state_dir)
    entry = entries.get(key)
    if entry is None or entry.get("cancelled"):
        raise QueueError("no queued entry %s" % key)
    if entry["lane"] != lane:
        raise QueueError("%s was queued by %s, not by %s: refused" % (key, entry["lane"], lane))
    if op == "priority" and not (isinstance(number, int) and 0 <= number <= 100):
        raise QueueError("priority is a whole number from 0 to 100 (the plan gives no range): %r" % (number,))
    last = queue_fold(state_dir)[1].get(key) or {}
    note = "note: %s is refused (%s); it stays skipped until its lane appends a replacement line" % (key, last.get("reason")) if last.get("state") == "refused" else None
    rec = {"id": key, "op": op, "lane": lane, "at": _iso(moment)}
    old = entry.get("priority")
    if op == "priority":
        rec["priority"] = number
    queue_append(Path(state_dir) / QUEUE_FILE, rec)
    if audit is not None:
        audit.append("cli", "queue." + op, entry["name"], {"lane": lane, "id": key, "name": entry["name"], "old": old, "new": number})
    return note


def queue_hash(value):
    """The 64 hex characters of a plan hash given as `sha256:<64 hex>` or as bare 64 hex; None for anything else."""
    text = value[7:] if isinstance(value, str) and value.startswith("sha256:") else value
    return text if isinstance(text, str) and re.fullmatch(r"[0-9a-f]{64}", text) else None


def queue_list_lines(state_dir, moment):
    view, bad = queue_view(state_dir, moment)
    lines = ["unreadable: line %d" % number for number in bad]
    for item in view:
        lines.append("%s %s p%s age %s %s%s" % (item["id"], item["name"], item.get("priority"), queue_age(item["age"]), item["state"],
                                                " stale" if item["stale"] else ""))
    return lines


def queue_next_plan(view, free, live_hash, approvals, read_error=Exception, notes=None):
    """The selection of the daemon's `queue_next`, pure: (lines to print, entries to launch, status notes to append).

    `view` is the `queue_view` list, `live_hash(issue)` the live plan hash or None, `approvals` a set of (issue, plan_hash) and `read_error`
    the class `live_hash` raises when it cannot read. A note is (id, state, reason or None): the caller appends it with `queue_note`.
    Nothing is written here. A caller may pass its own `notes` list: it is filled as the selection goes, so a failing `live_hash` leaves
    the notes due before it in the caller's hands."""
    out, picked = [], []
    notes = [] if notes is None else notes
    if free <= 0:
        return out, picked, notes
    for item in view:
        if len(picked) >= free:
            break
        key, name = item["id"], item["name"]
        if item["stale"]:
            if item["state"] != "stale":
                notes.append((key, "stale", None))
            out.append("stale: %s, queued %s ago" % (name, queue_age(item["age"])))
            continue
        if item["skipped"]:
            continue
        if item["kind"] == "builder":
            full = queue_hash(item.get("plan_hash_full"))
            if full is None:
                notes.append((key, "refused", "no-plan-hash"))
                continue
            try:
                live = queue_hash(live_hash(item.get("plan_issue")))
                if live is None:
                    raise read_error("no 64-hex plan hash")
            except read_error as err:
                why = "hash-unread: %s" % err   # waiting, not refused: a read that failed may succeed at the next slot
                if item["state"] != "waiting" or item.get("reason") != why:
                    notes.append((key, "waiting", why))
                out.append("not launched: %s: the live plan hash could not be read: %s" % (name, err))
                continue
            if live != full:
                notes.append((key, "refused", "hash-mismatch %s" % live[:8]))
                out.append("not launched: %s: the live plan hash %s is not the one the entry needs %s" % (name, live[:8], full[:8]))
                continue
            if (item.get("plan_issue"), full) not in approvals:   # approvals hold normalised hashes
                notes.append((key, "refused", "no-approval"))
                continue
        picked.append(item)
        out.append(json.dumps({k: v for k, v in item.items() if k in QUEUE_KEYS}, sort_keys=True))
    return out, picked, notes
