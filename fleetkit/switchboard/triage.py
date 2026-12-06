"""The pure functions of bin/switchboard/triage.py (strangler copy; parity tests in tests/switchboard/test_fleetkit_triage.py).

Here: `parked_line_count`, `parked_until`, `triage_says_reviewed`, `triage_names_owner`, `triage_owner_name`, `triage_digest_text` and the
regular expressions and the kind table they read (TRIAGE_KINDS, the sweep's SWEEP_QUOTED_RE).
No file, process, network or clock is touched (the moment is always a parameter).
Status: the legacy functions in bin/switchboard/triage.py delegate here with a fallback; see docs/fleetkit-cutover.md (triage).
Not here: the passes, the state, the engine reads and every function that takes the engine or the clock.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

SWEEP_QUOTED_RE = re.compile(r"(?s:```.*?```)|`[^`\n]*`|^[ \t]*>.*$", re.M)
TRIAGE_OWNER_RE = re.compile(r"^[ \t]*(?:[-*][ \t]+)?(?:\*\*|__)?(?:owner|owned by)(?:\*\*|__)?[ \t]*:?(?:\*\*|__)?[ \t]*([A-Za-z0-9@_`\"'\[(][^\n]*)$", re.I | re.M)
TRIAGE_OWNER_PLACEHOLDER_RE = re.compile(r"^[\W_]*(?:tbd|tbc|none|n/?a|na|nobody|no one|unknown|unassigned|unowned|todo|\?+)[\W_]*$", re.I)
TRIAGE_NOT_APPROVING_RE = re.compile(r"\b(?:not\s+(?:yet\s+)?(?:approved|lgtm)|changes\s+requested|needs?\s+changes|request(?:s|ed)?\s+changes)\b", re.I)
PARKED_UNTIL_RE = re.compile(r"^[ \t]*Parked until:[ \t]*([0-9]{4}-[0-9]{2}-[0-9]{2})[ \t]*\r?$", re.M)
TRIAGE_REVIEW_RE = re.compile(r"\b(?:review of [0-9a-f]{7}|approved?|changes requested|lgtm)\b", re.I)
TRIAGE_KINDS = {"T1": "owner missing", "T2": "required label missing", "T3": "no next step",
                "T5": "human-tier decision unanswered", "T6": "merge-captain PR waiting", "T7": "PR with no review",
                "T8": "blocked ask", "T9": "ask with no activity", "T10": "closed but still labelled awaiting",
                "T11": "orphan", "T12": "plan issue still open after its PR merged", "OO": "other-owner (flag only)"}


def parked_line_count(body, labels):
    """How many `Parked until:` lines an item states (outside quotes and code); 0 without the `<user>:parked` label."""
    if not any(isinstance(l, str) and l.endswith(":parked") for l in labels or ()) or not isinstance(body, str):
        return 0
    return len(PARKED_UNTIL_RE.findall(SWEEP_QUOTED_RE.sub(" ", body)))


def parked_until(body, labels):
    """The epoch second a `<user>:parked` item is parked until, or None. It counts ONLY with the label AND one line
    `Parked until: YYYY-MM-DD` in the body (outside quotes and code); a missing, malformed or impossible date is None, and the day
    is parked through its end (UTC). Strict by design: a deferral that cannot be read is not a deferral."""
    if not any(isinstance(l, str) and l.endswith(":parked") for l in labels or ()) or not isinstance(body, str):
        return None
    found = PARKED_UNTIL_RE.findall(SWEEP_QUOTED_RE.sub(" ", body))
    if len(found) != 1:
        return None
    try:
        day = datetime.strptime(found[0], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return day.timestamp() + 86400.0


def triage_says_reviewed(text):
    """A comment that reads as an approving review: it says review/approved/lgtm and does not say `not approved`, `changes
    requested` or `needs changes`. (A review that asks for changes is not a reason to call the PR reviewed.)"""
    return bool(isinstance(text, str) and TRIAGE_REVIEW_RE.search(text) and not TRIAGE_NOT_APPROVING_RE.search(text))


def triage_names_owner(body):
    """True when a line of the body (outside code and quotes) says `Owner: <name>` or `owned by <name>` with a real name: a
    placeholder (TBD, none, n/a, unknown, ?) is not an owner."""
    if not isinstance(body, str):
        return False
    return any(not TRIAGE_OWNER_PLACEHOLDER_RE.match(m.group(1)) for m in TRIAGE_OWNER_RE.finditer(SWEEP_QUOTED_RE.sub(" ", body)))


def triage_owner_name(body):
    """The name on the FIRST `Owner:` line of the body (outside code and quotes): its first word, or None. Only that one word is kept."""
    if not isinstance(body, str):
        return None
    for m in TRIAGE_OWNER_RE.finditer(SWEEP_QUOTED_RE.sub(" ", body)):
        word = re.match(r"[\W_]*([A-Za-z0-9][A-Za-z0-9._-]*)", m.group(1))
        return word.group(1) if word and not TRIAGE_OWNER_PLACEHOLDER_RE.match(m.group(1)) else None
    return None


def triage_digest_text(state, total, shown, kinds, other_owner, invalid):
    if not shown:   # only the once-only flag of an invalid park: one message, and nothing else in it
        return "triage: no stale item to show; parked without a valid `Parked until: YYYY-MM-DD` line (treated as not parked): %s." % ", ".join(invalid)
    summary = "triage: %d finding%s: %s%s. %s. Resolve, route or escalate each; the triage changes nothing on GitHub." % (
        total, "" if total == 1 else "s", ", ".join("%s %s%s" % (ref, rule, " (%s)" % state.reasons[(rule, ref)] if (rule, ref) in state.reasons else "") for rule, ref in shown),
        " (+%d more)" % (total - len(shown)) if total > len(shown) else "",
        "; ".join("%s = %s" % (k, TRIAGE_KINDS[k]) for k in kinds))
    if other_owner:
        summary += " Also %d other-owner flag(s): not ours, nothing to do." % other_owner
    if invalid:
        summary += " Parked without a valid `Parked until: YYYY-MM-DD` line (treated as not parked): %s." % ", ".join(invalid)
    return summary
