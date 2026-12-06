"""The delivery-judging functions of bin/switchboard/reminders.py (strangler copy; the daemon calls these through its wrappers and keeps
the `_legacy_` bodies; parity tests in tests/switchboard/test_fleetkit_delivery_judge.py).

Here: `is_digest`, `alert_subject`, `alert_stale`, `pass_subject`, `pass_stale`, `digest_replaced`, `judge_delivery` and the regexes and
tables they read. A fact is any object with `key`, `kind`, `recipient`, `created`, `summary`, `issue`, `batch`, `sender`, `rider`, `repo`.
Nothing is read from a file, process, network or clock: the fault switch (`fault`) and the way an unverified copy of a fact is built
(`unverified`) are injected by the caller; the present-state reader `read` and the standing-line check `standing` are the caller's too.
"""
from __future__ import annotations

import re

DIGEST_REPLACE_AFTER = 6 * 3600
MAX_PRESENT_READS = 10
DIGEST_KEY_RE = re.compile(r"^triage:[0-9a-f]{10}:[0-9]+$")
PULL_ALERT_RE = re.compile(r"^red-ci:pr(?:-unowned)?:([^#:\s]+/[^#:\s]+)#([0-9]+):([^:]*):")
ISSUE_ALERT_RE = re.compile(r"^alert:([^#:\s]+/[^#:\s]+)#([0-9]+) (.+):[^:]+$")
STANDING_ALERT_RE = re.compile(r"^alert-standing:([^#:\s]+/[^#:\s]+)#([0-9]+):")
UNVERIFIED_MARK = "[unverified: its present state could not be read] "
SUBJECT_ENDPOINT = {"pull": "pulls", "issue": "issues", "standing": "issues"}
PASS_SUBJECTS = {"sweep": "sweep_facts", "triage": "triage_facts", "plan": "plan_wake_facts"}
SWEEP_KEY_RE = re.compile(r"^sweep:[0-9a-f]{10}:[0-9]+$")
PLAN_KEY_RE = re.compile(r"^plan:([^#:\s]+/[^#:\s]+)#([0-9]+):(\S+):[^:\s]+$")

__all__ = ["is_digest", "alert_subject", "alert_stale", "pass_subject", "pass_stale", "digest_replaced", "judge_delivery"]


def is_digest(fact):
    return fact.kind == "triage" and bool(DIGEST_KEY_RE.match(fact.key))


def alert_subject(fact):
    """(kind, repo, number, expected) of what an alert says is true, or None when it names no subject."""
    if fact.kind != "alert":
        return None
    found = PULL_ALERT_RE.match(fact.key)
    if found:
        return ("pull", found.group(1), int(found.group(2)), found.group(3))
    found = STANDING_ALERT_RE.match(fact.key)
    if found:
        return ("standing", found.group(1), int(found.group(2)), None)
    found = ISSUE_ALERT_RE.match(fact.key)
    if found and fact.issue == int(found.group(2)):
        label = found.group(3).split(" ", 1)[1] if " " in found.group(3) else None
        return ("issue", found.group(1), int(found.group(2)), label)
    return None


def alert_stale(subject, record, fact, standing):
    """Why the alert is no longer true against its present record, or "" when it still is. Pure."""
    kind, _repo, _number, expected = subject
    if kind == "pull":
        sha = ((record.get("head") or {}).get("sha")) if isinstance(record.get("head"), dict) else None
        if record.get("merged") or record.get("merged_at"):
            return "the pull request is merged"
        if record.get("state") != "open":
            return "the pull request is closed"
        if isinstance(sha, str) and expected and sha.lower() != expected.lower():
            return "the head moved on to %s" % sha[:12]
        return ""
    if record.get("state") == "closed":
        return "the issue is closed"
    if kind == "issue":
        names = [l.get("name") if isinstance(l, dict) else l for l in record.get("labels") or []]
        if expected and "labels" in record and expected not in names:
            return "the label %s is gone" % expected
    if kind == "standing" and standing(record.get("body"), fact.created) is not None:
        return "a standing line is already posted"
    return ""


def pass_subject(fact):
    """(kind, repo, number, expected) of a sweep fact, a triage digest or a plan notice, or None."""
    if fact.kind == "sweep" and SWEEP_KEY_RE.match(fact.key):
        return ("sweep", "", 0, fact.key)
    if is_digest(fact):
        return ("triage", "", 0, fact.key)
    found = PLAN_KEY_RE.match(fact.key) if fact.kind == "plan" else None
    return ("plan", found.group(1), int(found.group(2)), found.group(3)) if found else None


def pass_stale(subject, record):
    """Why a sweep, triage or plan fact is no longer true against its pass's present state, or "" when it still is. Pure."""
    kind, _repo, _number, expected = subject
    if kind == "plan":
        now = record.get("hash")
        return "a newer plan (hash %s) replaced it" % str(now)[:12] if isinstance(now, str) and now != expected else ""
    pairs, present = record.get("pairs"), record.get("present")
    if not isinstance(pairs, list) or not isinstance(present, list) or not pairs or record.get("hidden"):
        return ""
    return "" if any(tuple(p) in {tuple(q) for q in present} for p in pairs) else "none of its %d finding%s is present any more" % (len(pairs), "" if len(pairs) == 1 else "s")


def digest_replaced(facts, delivered):
    """{key: the current digest} for each digest older than DIGEST_REPLACE_AFTER that a newer digest for the same recipient replaces."""
    newest = {}
    for fact in facts:
        if is_digest(fact):
            top = newest.get(fact.recipient)
            if top is None or (fact.created, fact.key) > (top.created, top.key):
                newest[fact.recipient] = fact
    return {f.key: newest[f.recipient] for f in facts
            if is_digest(f) and newest[f.recipient] is not f and delivered - f.created > DIGEST_REPLACE_AFTER}


def judge_delivery(facts, delivered, read, standing, fault=None, unverified=None):
    """(kept, dropped [(fact, kind, why)]) for the facts about to be delivered. `fault(name)` is the daemon's fault switch (default: off);
    `unverified(fact, summary)` builds the copy of a fact with a new summary (default: a shallow copy with that summary)."""
    fault = fault if fault is not None else (lambda name: False)
    if unverified is None:
        def unverified(fact, summary):
            import copy
            clone = copy.copy(fact)
            clone.summary = summary
            return clone
    kept, dropped = [], []
    replaced = {} if fault("keep-old-digest") else digest_replaced(facts, delivered)
    for fact in facts:
        if fact.key in replaced:
            dropped.append((fact, "digest", "replaced by the current digest %s" % replaced[fact.key].key))
            continue
        subject = (pass_subject(fact) or alert_subject(fact)) if read is not None else None
        if subject is None:
            kept.append(fact)
            continue
        try:
            record = read(subject)
        except Exception:
            record = None
        if not isinstance(record, dict):
            kept.append(unverified(fact, UNVERIFIED_MARK + fact.summary))
            continue
        mine = subject[0] in PASS_SUBJECTS
        why = pass_stale(subject, record) if mine else alert_stale(subject, record, fact, standing)
        if why and (mine or not fault("deliver-stale-alert")):
            dropped.append((fact, subject[0] if mine else "alert", why))
        else:
            kept.append(fact)
    return kept, dropped
