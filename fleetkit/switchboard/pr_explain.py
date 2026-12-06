"""The pure functions of bin/switchboard/pr_explain.py (strangler copy; parity tests in tests/switchboard/test_fleetkit_pr_explain.py).

Here: `explainer_text`, `explainer_block`, `held_none` (the legacy `_held_none`) and the
EXPLAINER_BEGIN / EXPLAINER_END markers. No file, process, network or clock is touched.
Status and what is left out: the fk-t54 bullet of docs/fleetkit-cutover.md.
Not here: the held-body and summary-flowchart scans, `explainer_insert`, `explainer_defects`, `_ascii_lower`, `_held_steps`, `_held_spend` and the command.
"""
from __future__ import annotations

EXPLAINER_BEGIN = "<!-- pr-explainer:begin -->"
EXPLAINER_END = "<!-- pr-explainer:end -->"


def explainer_text(text):
    """A before or after line made safe for the block: one line, and never a marker comment, a comment close or a code fence."""
    plain = " ".join(str(text or "").split())
    for bad in (EXPLAINER_BEGIN, EXPLAINER_END, "<!--", "-->", "```"):
        plain = plain.replace(bad, " ")
    return " ".join(plain.split())


def explainer_block(why_before, why_after):
    """The ONE block of a PR description: the why part (every PR), between two marker comments. Never a diagram."""
    why_before, why_after = explainer_text(why_before), explainer_text(why_after)
    parts = [EXPLAINER_BEGIN, ""]
    parts += ["**Why (before and after)**", "", "```text", "before: %s" % why_before, "after:  %s" % why_after, "```", "", EXPLAINER_END]
    return "\n".join(parts)


def held_none(line):
    """True for the line `Questions: none`, then an optional one-line parenthetical (and an optional final dot). Plain string tests: no backtracking."""
    line = line.strip()
    if not line.startswith("Questions: none"):
        return False
    tail = line[len("Questions: none"):].strip()
    return tail in ("", ".") or (tail.startswith("(") and (tail.endswith(")") or tail.endswith(").")))
