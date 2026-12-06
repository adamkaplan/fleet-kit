"""The wake-merge functions (strangler copy of `merge_wake`, `wake_class_of`, `merge_wake_facts`, `_clean_line` and
`merge_reminder_copies` of bin/switchboard/reminders.py; the daemon calls these through its wrappers and keeps the `_legacy_` bodies).

Pure: no file, process, network or clock is touched. The fact class belongs to the daemon, so the functions that build a merged fact take
the constructor as `make_fact` (the daemon passes its `Fact`). Parity tests: tests/switchboard/test_fleetkit_wake_merge.py.
"""
from __future__ import annotations

import hashlib
import re
import time

from fleetkit.switchboard.reminders import delayed_text

WAKE_KINDS = ("sweep", "triage")
WAKE_MERGE_BUDGET = 3000   # characters of merged text: the cap (4000) less compose's header, group lines and the "and N more" line

_ESCAPES = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-_]|[\x00-\x08\x0b-\x1f\x7f-\x9f]")

__all__ = ["WAKE_KINDS", "WAKE_MERGE_BUDGET", "clean_line", "merge_wake", "wake_class_of", "merge_wake_facts", "merge_reminder_copies"]


def clean_line(line):
    return " ".join(_ESCAPES.sub("", str(line)).split())


def merge_wake(items):
    """One message per wake: `items` is [(class, line)]; one line per item, one header with the count. Escape sequences are stripped."""
    lines = ["- %s: %s" % (clean_line(cls), clean_line(line)) for cls, line in items]
    return "%d item%s this wake\n%s" % (len(lines), "" if len(lines) == 1 else "s", "\n".join(lines))


def wake_class_of(fact):
    return fact.kind if fact.kind in WAKE_KINDS else getattr(fact, "wake_class", None)


def merge_wake_facts(recipient, facts, budget=None, *, make_fact):
    """The facts of ONE wake for `recipient` with the sweep, triage and load-alert items folded into one fact (one line per item, newest
    first); `make_fact` builds it (the daemon's Fact). Only as many items as FIT in `budget` (header included) are merged; the REST stay
    separate. Everything else passes through untouched. The merged fact keeps `members` (keys) and `member_lines`."""
    budget = WAKE_MERGE_BUDGET if budget is None else budget
    mine = [f for f in facts if wake_class_of(f)]
    if len(mine) < 2:
        return list(facts)
    mine.sort(key=lambda f: (-f.created, f.key))
    take = 0
    for count in range(1, len(mine) + 1):
        if len(merge_wake([(wake_class_of(f), f.summary) for f in mine[:count]])) > budget:
            break
        take = count
    if take < 2:
        return list(facts)
    group, rest = mine[:take], mine[take:]
    keys = [f.key for f in group]
    merged = make_fact("wake:" + hashlib.sha256("|".join(keys).encode()).hexdigest()[:12], recipient, "wake",
                       merge_wake([(wake_class_of(f), f.summary) for f in group]), max(f.created for f in group),
                       batch=all(f.batch for f in group), sender="switchboard")
    merged.members = keys
    merged.sent_min = min(f.created for f in group)   # the oldest member, so an old digest does not look new
    merged.member_lines = {f.key: "- %s: %s" % (clean_line(wake_class_of(f)), clean_line(f.summary)) for f in group}
    return [f for f in facts if not wake_class_of(f)] + rest + [merged]


def merge_reminder_copies(facts, make_fact):
    """Queued reminder copies with the same sender, recipient and text (keyed or not) become ONE fact with the count and the newest
    sent time; `make_fact` builds it. The merged fact carries every copy's key in `members`. Any other fact passes through untouched."""
    groups = {}
    for fact in facts:
        if fact.kind == "reminder" and not getattr(fact, "wake_class", None) and hasattr(fact, "reminder_text"):
            groups.setdefault((fact.sender, fact.recipient, fact.reminder_text), []).append(fact)
    merged_for = {}
    for (sender, recipient, text), group in groups.items():
        if len(group) < 2:
            continue
        newest = max(group, key=lambda f: (f.created, f.key))
        body = "%s (%d copies, newest sent %sZ)" % (text, len(group), time.strftime("%H:%M", time.gmtime(newest.created)))
        if getattr(newest, "delayed", False):
            body = delayed_text(body, newest.created)
        keys = sorted(f.key for f in group)
        merged = make_fact("reminder-merge:" + hashlib.sha256("|".join(keys).encode()).hexdigest()[:12], recipient, "reminder", body,
                           newest.created, issue=newest.issue, batch=False, sender=sender, repo=newest.repo)
        merged.members = keys
        for f in group:
            merged_for[id(f)] = merged
    out, seen = [], set()
    for fact in facts:
        merged = merged_for.get(id(fact))
        if merged is None:
            out.append(fact)
        elif id(merged) not in seen:
            seen.add(id(merged))
            out.append(merged)
    return out
