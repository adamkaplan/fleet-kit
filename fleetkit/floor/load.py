"""Load and backlog figures of the floor, pure: no I/O, no clock reads (`now` is a parameter).

Extracted from bin/fleet_health.py, which still uses its own copies; parity is
checked in tests/switchboard/test_fleetkit_floor_load.py.
A strangler duplicate; the removal plan is in docs/fleetkit-cutover.md. `_same_repo` and
`_last_moves` are private copies of the helpers `figures` calls.
"""
from __future__ import annotations

import re

__all__ = ["WAIT_LABELS", "PARKED_MAX_DAYS", "ask_wait", "figures", "crossing", "waiting_phrase", "wake_text", "judge"]

WAIT_LABELS = ("awaiting-user", "awaiting-cos", "awaiting-live", "parked")
PARKED_MAX_DAYS = 366


def _same_repo(want, have):
    """A moved row names a repo as `owner/name`, `name` or nothing; an ask's repo is `owner/name`."""
    want, have = str(want or "").lower(), str(have or "").lower()
    return not have or not want or want == have or want.rpartition("/")[2] == have.rpartition("/")[2]


def _last_moves(asks, rows):
    """{(repo, number): the newest movement time among `rows`, or None}."""
    found = {}
    for ask in asks:
        times = [row["at"] for row in rows if ask["number"] in row["numbers"] and _same_repo(ask["repo"], row.get("repo"))]
        found[(ask["repo"], ask["number"])] = max(times) if times else None
    return found


def ask_wait(ask, now):
    """What an ask is waiting on, by its labels: "owner" (awaiting-user), "cos" (awaiting-cos), "live" (awaiting-live: it waits on a live event), "parked" (a parked label and a valid future date: the
    call site parsed the `Parked until:` line with the switchboard's own parser) or None. awaiting-user wins over awaiting-cos, awaiting-cos over awaiting-live, and all three over parked."""
    labels = [str(l) for l in (ask.get("labels") or [])]
    has = lambda name: any(l == name or l.endswith(":" + name) for l in labels)
    if has("awaiting-user"):
        return "owner"
    if has("awaiting-cos"):
        return "cos"
    if has("awaiting-live"):
        return "live"
    until = ask.get("parked_until")
    if has("parked") and isinstance(until, (int, float)) and not isinstance(until, bool) and now < until <= now + PARKED_MAX_DAYS * 86400.0:
        return "parked"
    if ask.get("via_pr") in ("owner_pr", "cos_pr"):
        return ask["via_pr"]   # a held pull request that serves it waits on the owner (tier human) or on the Chief of Staff (tier cos, not yet escalated)
    if ask.get("timed"):
        return "time"          # a pending reminder due later names it: a time somebody set
    return None


def figures(name, info, rows, now, cfg):
    """One orchestrator's figures. `info`: asks [{repo, number, first_seen}] or None (unreadable), busy, idle, messages, decisions."""
    out = {"name": name, "busy": info["busy"], "idle": info["idle"], "messages": info["messages"], "decisions": info["decisions"],
           "cloud": info.get("cloud") or 0, "open_asks": None, "active_asks": None, "stalled": None, "stalled_asks": [], "oldest_stall_hours": None, "moved_1h": None, "moved_backlog": None,
           "waiting_owner": None, "waiting_cos": None, "waiting_live": None, "parked": None, "charter_moves_1h": None,
           "waiting_owner_pr": None, "waiting_time": None}
    asks = info.get("asks")
    if asks is None:
        return out
    last = _last_moves(asks, rows)
    out["open_asks"] = len(asks)
    ages, stalled, waits = [], [], {"owner": 0, "cos": 0, "live": 0, "parked": 0, "owner_pr": 0, "cos_pr": 0, "time": 0}
    for ask in asks:
        wait = ask_wait(ask, now)
        if wait:
            waits[wait] += 1   # waiting on someone or deliberately parked: counted by itself, never as stalled
            continue
        at = last[(ask["repo"], ask["number"])]
        at = max(at, ask["first_seen"]) if at is not None else ask["first_seen"]   # never seen to move: unmoved since it was first seen
        ages.append(now - at)
        if now - at >= cfg["stalled_hours"] * 3600:
            stalled.append(ask["number"])
    out["stalled"], out["stalled_asks"] = len(stalled), sorted(stalled)
    out["waiting_owner"], out["waiting_cos"], out["waiting_live"], out["parked"] = waits["owner"] + waits["owner_pr"], waits["cos"] + waits["cos_pr"], waits["live"], waits["parked"]
    out["waiting_owner_pr"], out["waiting_time"] = waits["owner_pr"], waits["time"]
    out["active_asks"] = len(asks) - sum(waits.values())
    out["oldest_stall_hours"] = round(max(ages) / 3600.0, 1) if ages else 0.0
    moved = lambda hours: sum(1 for ask in asks if last[(ask["repo"], ask["number"])] is not None and now - last[(ask["repo"], ask["number"])] < hours * 3600)
    out["moved_1h"], out["moved_backlog"] = moved(1), moved(cfg["backlog_hours"])
    charter = info.get("charter")
    if isinstance(charter, int) and not isinstance(charter, bool):   # pull requests on issues under its charter, with no open ask on the chain: the lane is moving
        hits = {row["numbers"][0] for row in rows if now - row["at"] < 3600 and charter in row["numbers"][1:] and _same_repo(info.get("repo"), row.get("repo"))}
        out["charter_moves_1h"] = len(hits)
    return out


def crossing(fig, cfg):
    """(severity, reasons): 0 and [] when no threshold is crossed. Unreadable asks never cross."""
    if fig["open_asks"] is None:
        return 0, []
    reasons, severity = [], 0
    if fig["stalled"] >= cfg["stalled_asks"]:
        reasons.append("stalled"); severity += fig["stalled"]
    full = fig["busy"] is not None and fig["idle"] is not None and fig["busy"] - (fig.get("cloud") or 0) > 0 and fig["idle"] == 0   # #1487: busy counts running cloud workers; a lane with only those is not "full" by that alone
    if full and fig.get("moved_backlog") is not None and fig.get("moved_1h") is not None:
        # all coders busy: only when something is stuck (an ask stalled) or open asks clearly outnumber what moves and nothing moved in the last hour
        active = fig["active_asks"] if fig.get("active_asks") is not None else fig["open_asks"]   # asks waiting on someone or parked are not queued work
        outnumbered = active >= 2 * fig["moved_backlog"] and active > fig["moved_backlog"] and fig["moved_1h"] == 0 and not fig.get("charter_moves_1h")
        if fig["stalled"] >= 1 and "stalled" not in reasons:
            reasons.append("busy_stalled"); severity += max(1, fig["stalled"])
        elif outnumbered:
            reasons.append("outnumbered"); severity += max(1, active - fig["moved_backlog"])
    return severity, reasons


def waiting_phrase(fig):
    return "waiting on the owner: %d (via a held PR), on a set time: %d" % (fig.get("waiting_owner_pr") or 0, fig.get("waiting_time") or 0)


def wake_text(fig, reasons, cfg):
    asks = ", ".join("#%d" % n for n in fig["stalled_asks"][:5])
    name = re.sub(r"[\x00-\x1f\x7f]+|\s+", " ", str(fig["name"]))[:60]
    text = ("Load alert: %s is overloaded. %d open ask(s); %d with no real movement in %g h%s; moved %d in the last hour and %d in %g h; "
            "coders %s busy, %s idle; waiting on it: %s message(s), %s decision(s)." % (
                name, fig["open_asks"], fig["stalled"], cfg["stalled_hours"], " (%s)" % asks if asks else "",
                fig["moved_1h"], fig["moved_backlog"], cfg["backlog_hours"], *["not recorded" if fig[k] is None else fig[k] for k in ("busy", "idle", "messages", "decisions")]))
    actions = []
    if "stalled" in reasons:
        actions.append("move the stalled asks (%s) to another lane" % (asks or "named above"))
    if "busy_stalled" in reasons:
        actions.append("split a lane or add coders: all coders are busy and an ask is stalled (%s)" % (asks or "named above"))
    if "outnumbered" in reasons:
        actions.append("split a lane or add coders: all coders are busy, open asks are at least twice those moved in %g h and none moved in the last hour" % cfg["backlog_hours"])
    if fig.get("waiting_owner_pr") or fig.get("waiting_time"):
        text += " Not stalled, waiting: %s." % waiting_phrase(fig)
    return text + " Recommended: " + "; or ".join(actions) + "."


def judge(fig, cfg, previous, now=None):
    """(wake text or None, the episode's new state). Once per episode: again only when worse, or after recovery and a new crossing."""
    severity, reasons = crossing(fig, cfg)
    if fig["open_asks"] is None:
        return None, previous   # nothing believed: no change, no wake
    if not severity:
        return None, {"sent": 0}
    if severity > (previous or {}).get("sent", 0):
        return wake_text(fig, reasons, cfg), {"sent": severity, "at": now}
    return None, previous   # an unchanged severity is not repeated; a repeat is never sooner than 14400 seconds (4 hours) after the last wake
