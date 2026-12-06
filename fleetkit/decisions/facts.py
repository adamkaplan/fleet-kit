"""The pure fact readers of bin/switchboard/decision.py (strangler copy; parity tests in tests/switchboard/test_fleetkit_decisions_facts.py).

Here: `superseded_by`, `sent_at`, `in_late_scope`, `delayed_since`, `compose_order`, `fact_tier` and the constants they read.
A fact is any object with the attributes the legacy code reads. No file, process, network or clock is touched.
Status: the legacy functions in bin/switchboard/decision.py delegate here with a fallback; see docs/fleetkit-cutover.md (decision facts).
Not here: `compose`, `decide` and the clock formatting (they read the clock or build the message).
"""
from __future__ import annotations

DELAYED_AFTER = 1800                  # seconds: an alert or digest older than this at delivery is marked delayed
OWN_LATE_MARK_KINDS = ("reminder",)   # the kinds whose text already says how late they are


def superseded_by(facts):
    """{key of an older undelivered `send`: the newer `send` that replaces it}: the same sender, about the same issue (repo and number), to the same
    recipient. Never across senders or issues, and a send with no issue is never superseded. The older text is KEPT (the caller marks it, never drops it)."""
    newest = {}
    for fact in facts:
        if fact.kind == "send" and fact.sender and fact.issue:
            group = (fact.recipient, fact.sender, fact.repo, fact.issue)
            if group not in newest or (fact.created, fact.key) > (newest[group].created, newest[group].key):
                newest[group] = fact
    found = {}
    for fact in facts:
        if fact.kind == "send" and fact.sender and fact.issue:
            top = newest[(fact.recipient, fact.sender, fact.repo, fact.issue)]
            if top is not fact:
                found[fact.key] = top
    return found


def sent_at(fact):
    """When the fact was made: a merged wake fact keeps the oldest of its members."""
    return getattr(fact, "sent_min", fact.created)


def in_late_scope(fact):
    """Every delivered kind but the ones that carry their own mark: what the delayed mark is about."""
    return (fact.kind not in OWN_LATE_MARK_KINDS or bool(getattr(fact, "members", None)) or bool(getattr(fact, "wake_class", None)) or fact.kind in ("triage", "sweep"))


def delayed_since(facts, delivered):
    """The oldest sent time among the alerts and digests older than DELAYED_AFTER at `delivered`, or None."""
    late = [sent_at(f) for f in facts if in_late_scope(f) and delivered - (getattr(f, "bucket_target", None) or sent_at(f)) > DELAYED_AFTER]
    return min(late) if late else None


def compose_order(fact):
    """Pass-through facts sort BEFORE the merged wake fact whatever their age, newest first among themselves; the merged fact is LAST."""
    reminder = bool(getattr(fact, "members", None)) or fact.kind in ("sweep", "triage") or bool(getattr(fact, "wake_class", None))
    return (reminder, -fact.created, fact.key)


def fact_tier(fact):
    """0, 1, 2 or 3 for a fact bound for an orchestrator, or None for a kind this rule does not tier."""
    if not fact.batch or fact.kind in ("send", "report", "reminder", "intent.edit"):
        return 0
    if fact.rider:
        return 3
    return getattr(fact, "tier", None)
