"""Pure zero-LLM wake decision for one initiative (see docs/plans/initiative-fsm-interpretation.md).

step(state, event, params) -> (state, effects). Plain dicts, no clock, no IO, no randomness.
State: {"krs": {name: bool done}, "deps": [sorted names], "phase": str, "strikes": int,
        "budget_used": int, "pending": bool (a future wake is already pending)}
Event: {"kind": ..., optional "k", "d", "progress"}. Effect: {"kind": ..., optional "channel", "reason"}.
"""
import copy

PARAMS = {"SELF_WAKE_BUDGET": 3, "STRIKE_LIMIT": 2}
PHASES = ("Active", "Waiting", "Escalated", "Retired")
EVENTS = ("KrDone", "KrReopened", "DepAdded", "DepResolved", "SelfWakeFired",
          "ProgressObserved", "WindowRolled", "PersonReplied")


def _all_done(s):
    return len(s["krs"]) > 0 and all(s["krs"].values())


def _wake(ch):
    return {"kind": "Wake", "channel": ch}


def _settle(s):
    """Re-derive the phase from krs/deps after an event (non-escalated, non-retired)."""
    if s["phase"] in ("Active", "Waiting"):
        s["phase"] = "Waiting" if s["deps"] else "Active"


def step(state, event, params=None):
    p = dict(PARAMS)
    p.update(params or {})
    s = copy.deepcopy(state)
    k = event["kind"]
    fx = []
    if s["phase"] == "Retired":
        # ASSUMED: Retired is absorbing, KrReopened included (state unchanged)
        return s, [{"kind": "NoOp"}]
    if k == "KrDone":
        s["krs"][event["k"]] = True
        fx.append(_wake("Targeted"))
    elif k == "KrReopened":
        if event["k"] in s["krs"]:
            s["krs"][event["k"]] = False
        fx.append(_wake("Targeted"))
    elif k == "DepAdded":
        if event["d"] not in s["deps"]:
            s["deps"] = sorted(s["deps"] + [event["d"]])
        if s["phase"] == "Active":
            s["phase"] = "Waiting"
        fx.append({"kind": "NoOp"})
    elif k == "DepResolved":
        was = event["d"] in s["deps"]
        s["deps"] = [d for d in s["deps"] if d != event["d"]]
        if was:
            fx.append(_wake("Targeted"))
            if s["phase"] == "Waiting" and not s["deps"]:
                s["phase"] = "Active"
            elif s["phase"] == "Escalated":
                s["phase"] = "Waiting" if s["deps"] else "Active"
                s["strikes"] = 0
        else:
            fx.append({"kind": "NoOp"})
    elif k == "SelfWakeFired":
        if s["phase"] == "Active" and s["budget_used"] < p["SELF_WAKE_BUDGET"]:
            s["budget_used"] += 1
            fx.append(_wake("SelfScheduled"))
            fx.append({"kind": "ScheduleSelfWake"})
            s["pending"] = True
        elif s["phase"] == "Active":
            fx.append(_wake("Progress"))   # budget spent: fall back to the progress channel
            s["pending"] = True
        else:
            fx.append({"kind": "NoOp"})
    elif k == "ProgressObserved":
        if s["phase"] == "Active":
            if event["progress"]:
                s["strikes"] = 0
                fx.append({"kind": "ScheduleSelfWake"})
                s["pending"] = True
            else:
                s["strikes"] += 1
                if s["strikes"] >= p["STRIKE_LIMIT"]:
                    s["phase"] = "Escalated"
                    s["pending"] = False
                    fx.append({"kind": "Escalate", "reason": "stalled"})
                else:
                    fx.append(_wake("Progress"))
                    s["pending"] = True
        else:
            fx.append({"kind": "NoOp"})
    elif k == "WindowRolled":
        s["budget_used"] = 0
        fx.append({"kind": "NoOp"})
    elif k == "PersonReplied":
        if s["phase"] == "Escalated":
            s["strikes"] = 0
            s["phase"] = "Waiting" if s["deps"] else "Active"
            fx.append(_wake("Targeted"))
        else:
            fx.append({"kind": "NoOp"})
    else:
        raise ValueError("unknown event " + str(k))
    _settle(s)
    if _all_done(s):
        s["phase"] = "Retired"
        s["pending"] = False
        return s, [{"kind": "Retire"}]
    # an Active initiative with work left always has a future wake
    if s["phase"] == "Active" and not s["pending"] and not any(
            e["kind"] in ("Wake", "ScheduleSelfWake", "Escalate") for e in fx):
        fx.append({"kind": "ScheduleSelfWake"})
        s["pending"] = True
    if s["phase"] in ("Waiting", "Escalated"):
        s["pending"] = False
    return s, fx

