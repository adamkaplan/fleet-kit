"""The pure builders of the tool-call policy judge's replies and cache key (strangler copy of bin/switchboard/judge_request.py).

This copy is temporary: parity tests in tests/switchboard/test_fleetkit_judge_request.py keep it from drifting from the
real bodies until the cutover (docs/fleetkit-cutover.md, task fk-t48 section lists what is not extracted).

Differences from the real code: `one_line` and `canonical` are local copies of `decision_core.one_line` and
`jev._canonical`; `PROG` is a constant here. No I/O, no process settings, no clock.
"""
from __future__ import annotations

import hashlib
import json

PROG = "fleet-switchboard"

POLICY_FIRED_TEXT = {"hard_to_reverse": "hard to reverse",
                     "speaks_for_you": "speaks for you, which the standing authority does not cover",
                     "outside_scope": "outside this agent's assignment"}


def _one_line(text, limit=300):
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit - 1] + "\u2026"


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def policy_reply(outcome, reason, judged=False, cached=False, latency_ms=0):
    """The one JSON line `judge-tool` prints."""
    return {"outcome": outcome, "reason": _one_line(reason, 600), "judged": bool(judged),
            "cached": bool(cached), "latency_ms": int(latency_ms)}


def _what_text(request):
    return "%s: %s" % (request["tool"], _one_line(request["arguments"], 100))


def escalation_reason(fleet, ask, request):
    """The denial text for a call outside the ask's Intent: escalate, never argue."""
    where = " (ask #%d)" % ask if ask else ""
    route = ("Send the Chief of Staff the proposal with `%s send <chief-of-staff> --issue <n> \"...\"`" % PROG)
    if (fleet or {}).get("role") == "orchestrator":
        route += ", or label your charter awaiting-user with a Decision required section"
    return ("Denied: this call is outside the ask's Intent%s (%s). Do not retry it or work around it. Escalate: "
            "%s. Only the person you report to widens the ask." % (where, _what_text(request), route))


def tightened_reason(combined, fleet, ask, request):
    """The sentence for the outcome the judge reached, for the agent or for you."""
    fired = combined["fired"]
    if "outside_intent" in fired and combined["outcome"] in ("deny", "hard-deny"):
        return escalation_reason(fleet, ask, request)
    if fired and combined["outcome"] != "allow":
        return "Needs your yes: %s (%s)." % ("; ".join(POLICY_FIRED_TEXT[n] for n in fired if n in POLICY_FIRED_TEXT),
                                            _what_text(request))
    return "judge: nothing at its threshold; the configured outcome stands"


def policy_verdict_key(request, fleet_name, context, role):
    """A hash of everything the verdict depends on, for the cache: no text is kept."""
    parts = {"session": request["session"], "agent": fleet_name, "role": role, "ask": context["issue"],
             "intent": context["intent"], "done_when": context["done_when"], "authority": context["authority"],
             "tool": request["tool"], "arguments": request["arguments"]}
    return hashlib.sha256(_canonical(parts).encode("utf-8")).hexdigest()[:32]


def _valid_session_fleet(value):
    fleet = value.get("fleet") if isinstance(value, dict) else None
    return fleet if isinstance(fleet, dict) and isinstance(fleet.get("name"), str) else None
