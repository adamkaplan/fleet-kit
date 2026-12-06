"""The pure phrase functions of bin/switchboard/sweep.py (strangler copy; parity tests in tests/switchboard/test_fleetkit_sweep.py).

Here: `sweep_phrase_re`, `sweep_strong_re`, `sweep_says_waiting`, `sweep_says_waiting_strong` and the word lists and patterns they read.
No file, process, network or clock is touched.
Status: bin/switchboard/sweep.py keeps its own bodies; see docs/fleetkit-cutover.md (sweep, fk-t46; cut over by fk-t77).
Not here: the sweep state, the engine reads, the findings and everything that takes a clock or the hub.
"""
from __future__ import annotations

import re

SWEEP_WAIT_VERBS = ("held for", "hold for", "waiting on", "waits on", "awaiting", "blocked on", "pending", "needs")

SWEEP_STRONG_VERBS = ("waiting on", "waits on", "held for")
SWEEP_STRONG_NEEDS = ("decision", "yes", "answer", "approval", "review", "ok")
SWEEP_HEDGE_RE = re.compile(r"\b(?:if|would|may|proposal|proposals|option|options|could|says|saying|said"
                            r"|when|once|before|after|later|deferred|parked|not started)\b", re.I)   # the later words name a FUTURE gate
SWEEP_FUTURE_AFTER_RE = re.compile(r"\b(?:deferred|parked|not started|when (?:picked up|a quiet window))\b", re.I)
SWEEP_NEGATION_RE = re.compile(r"\b(?:not|no longer|never|isn't|aren't|wasn't|don't|doesn't|didn't|nobody|without|was|were|had been|previously|formerly)\s+"
                               r"(?:\w+\s+){0,2}$", re.I)
SWEEP_QUOTED_RE = re.compile(r"(?s:```.*?```)|`[^`\n]*`|^[ \t]*>.*$", re.M)


def sweep_phrase_re(names):
    """The phrases that say an item waits on the person: held for / hold for / waiting on / waits on / awaiting /
    blocked on / pending / needs <name>, `<name> to review|approve|decide|merge|answer`, and `for <name>'s review`.
    Whole phrases, case-insensitive; a curly apostrophe is the straight one. `names` may hold a handle (`@login`)."""
    who = "|".join(re.escape(n) for n in names)
    verbs = "|".join(re.escape(v) for v in SWEEP_WAIT_VERBS)
    return re.compile(r"(?<![\w])(?:(?:%s)\s+(?:%s)|(?:%s)\s+to\s+(?:review|approve|decide|merge|answer)"
                      r"|for\s+(?:%s)'s\s+review)(?![\w])" % (verbs, who, who, who), re.I)


def sweep_strong_re(names):
    """The strong forms only (S3): waiting on / waits on / held for <name>, needs <name>'s decision|yes|answer|approval|
    review|OK, for <name>'s review. Whole phrases, any case."""
    who = "|".join(re.escape(n) for n in names)
    verbs = "|".join(re.escape(v) for v in SWEEP_STRONG_VERBS)
    needs = "|".join(SWEEP_STRONG_NEEDS)
    return re.compile(r"(?<![\w])(?:(?:%s)\s+(?:%s)|needs\s+(?:%s)'s\s+(?:%s)|for\s+(?:%s)'s\s+review)(?![\w])"
                      % (verbs, who, who, needs, who), re.I)


def sweep_says_waiting_strong(strong, text):
    """A strong form, outside code and quotes, not negated, in a sentence with no conditional or descriptive marker before it
    (if, would, may, could, proposal, option(s), and reported speech: says, saying, said): a statement that it waits, not a description of a plan."""
    if not isinstance(text, str):
        return False
    text = SWEEP_QUOTED_RE.sub(" ", text.replace("\u2019", "'"))
    for match in strong.finditer(text):
        start = max(text.rfind(c, 0, match.start()) for c in ".!?\n") + 1
        clause = text[start:match.start()]  # only what comes BEFORE the phrase hedges it: "waiting on the owner, if you agree" fires
        end = [i for i in (text.find(c, match.end()) for c in ".!?\n") if i >= 0]
        rest = text[match.end():min(end) if end else len(text)]   # a plain "deferred" / "parked" after it also makes it not-now
        if (SWEEP_HEDGE_RE.search(clause) or SWEEP_NEGATION_RE.search(text[max(0, match.start() - 30):match.start()])
                or SWEEP_FUTURE_AFTER_RE.search(rest)):
            continue
        return True
    return False


def sweep_says_waiting(regex, text):
    """True when the text, outside code blocks, inline code and quoted lines, says an item waits on the person and does
    not negate it ("not waiting on the owner", "no longer needs the owner"). Quoted text is somebody else's sentence."""
    if not isinstance(text, str):
        return False
    text = SWEEP_QUOTED_RE.sub(" ", text.replace("\u2019", "'"))
    for match in regex.finditer(text):
        if not SWEEP_NEGATION_RE.search(text[max(0, match.start() - 30):match.start()]):
            return True
    return False
