"""The pure shaping of a handoff record (bin/switchboard/handoff.py delegates here).

Holds `HandoffRefused`, `BRIEF_LIMIT`, `BRIEF_LABELS`, `parse_brief`, `goal_line`, `handoff_markdown`,
`subagent_prompt` and `reply_text`. The bin module delegates here with no fallback (docs/fleetkit-cutover.md, fk-t47 section); tests in
tests/switchboard/test_fleetkit_handoff.py hold it to golden answers recorded from the former bodies.

Differences from the real code: `_one_line` is a local copy of `decision_core.one_line` and `NO_INTENT` a constant
here. No I/O, no clock, no process settings.
"""
from __future__ import annotations

import re

NO_INTENT = "no intent recorded"
BRIEF_LIMIT = 20000  # characters; a GitHub comment holds 65536
BRIEF_LABELS = ("goal", "done so far", "next steps", "watch out for")
_BRIEF_INLINE = re.compile(r"^\s{0,3}(?:#{1,6}\s+)?(?:[-*]\s+)?\**(%s)\**\s*:\**\s*(.*?)\s*$"
                           % "|".join(BRIEF_LABELS), re.IGNORECASE)
_BRIEF_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(%s)\s*#*\s*$" % "|".join(BRIEF_LABELS), re.IGNORECASE)
_BRIEF_TITLE = re.compile(r"^\s{0,3}#{1,6}\s+handoff\b", re.IGNORECASE)


class HandoffRefused(Exception):
    """A handoff that was refused before anything was written."""


def _one_line(text, limit=300):
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit - 1] + "\u2026"


def parse_brief(text):
    """{label: text} from a Chief of Staff's brief: sections named `Done so far:`, `Next steps:`,
    `Watch out for:` (and a `Goal:`, which the switchboard replaces). Anything else is refused,
    so no written word is silently dropped. Raises HandoffRefused."""
    if len(text) > BRIEF_LIMIT:
        raise HandoffRefused("the brief is %d characters; the limit is %d: say less, link more" % (len(text), BRIEF_LIMIT))
    sections, label, stray = {}, None, []
    for line in text.splitlines():
        found = _BRIEF_INLINE.match(line) or _BRIEF_HEADING.match(line)
        if found:
            label = found.group(1).lower()
            sections[label] = [found.group(2)] if found.lastindex == 2 and found.group(2) else []
        elif label is not None:
            sections[label].append(line)
        elif line.strip() and not _BRIEF_TITLE.match(line):
            stray.append(line.strip())
    if stray:
        raise HandoffRefused("the brief has text outside its sections (%s): put it under Done so far, Next steps "
                             "or Watch out for" % _one_line(stray[0], 80))
    parsed = {name: "\n".join(lines).strip() for name, lines in sections.items()}
    missing = [name.capitalize() for name in ("done so far", "next steps") if not parsed.get(name)]
    if missing:
        raise HandoffRefused("the brief has no %s: a subagent cannot continue from a brief without them"
                             % " and no ".join(missing))
    return parsed


def goal_line(issue):
    """Goal, from the ask's own Intent and Done-when: never retyped by the Chief of Staff."""
    line = issue.intent or NO_INTENT
    return "%s (Done when: %s)" % (line, issue.done_when) if issue.done_when else line


def handoff_markdown(issue, parsed):
    """The doc's handoff markdown for ask `issue` (an IssueIntent) and a parsed brief."""
    lines = ["## Handoff: ask %d" % issue.number, "Goal: %s" % goal_line(issue),
             "Done so far: %s" % parsed["done so far"], "Next steps: %s" % parsed["next steps"],
             "Watch out for: %s" % (parsed.get("watch out for") or "nothing noted")]
    return "\n".join(lines)


def subagent_prompt(caller, issue, markdown):
    return ("%s\n\nYou are a background subagent for %s. Report with: fleet-switchboard send %s --issue %d \"...\" "
            "when you reach the ask's Done when, or when you are stuck." % (markdown, caller, caller, issue))


def reply_text(message):
    """The text of one v2 assistant message: `text`, or its text parts."""
    if not isinstance(message, dict):
        return ""
    text = message.get("text")
    if not isinstance(text, str):
        parts = message.get("content") if isinstance(message.get("content"), list) else []
        text = " ".join(part.get("text", "") for part in parts
                        if isinstance(part, dict) and isinstance(part.get("text"), str))
    return text
