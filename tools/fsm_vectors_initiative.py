#!/usr/bin/env python3
"""Write fsm/FleetKitFsm/vectors/InitiativeFsm.json from fleetkit/fsm4/initiative.py (deterministic)."""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from fleetkit.fsm4 import initiative as I  # noqa: E402

OUT = os.path.join(ROOT, "fsm", "FleetKitFsm", "vectors", "InitiativeFsm.json")


def st(phase, krs=None, deps=(), strikes=0, used=0, pending=False):
    return {"krs": dict(krs if krs is not None else {"kr1": False, "kr2": False}), "deps": sorted(deps),
            "phase": phase, "strikes": strikes, "budget_used": used, "pending": pending}


def ev(kind, **kw):
    e = {"kind": kind}
    e.update(kw)
    return e


def cases():
    out = []
    phases = {
        "active": st("Active", pending=True),
        "waiting": st("Waiting", deps=["d1"]),
        "escalated": st("Escalated", strikes=2),
        "retired": st("Retired", krs={"kr1": True, "kr2": True}),
    }
    events = [ev("KrDone", k="kr1"), ev("KrReopened", k="kr1"), ev("DepAdded", d="d2"),
              ev("DepResolved", d="d1"), ev("SelfWakeFired"), ev("ProgressObserved", progress=True),
              ev("ProgressObserved", progress=False), ev("WindowRolled"), ev("PersonReplied")]
    for pn, s in sorted(phases.items()):
        for e in events:
            tag = e["kind"] + ("_" + str(e["progress"]).lower() if "progress" in e else "")
            out.append(("matrix_%s_%s" % (pn, tag), s, e))
    out += [
        ("budget_exactly_exhausted_last_self_wake", st("Active", used=2, pending=True), ev("SelfWakeFired")),
        ("budget_exhausted_falls_back_to_progress", st("Active", used=3, pending=True), ev("SelfWakeFired")),
        ("budget_window_roll_restores", st("Active", used=3, pending=True), ev("WindowRolled")),
        ("strike_1_no_escalation", st("Active", strikes=0, pending=True), ev("ProgressObserved", progress=False)),
        ("strike_2_escalates", st("Active", strikes=1, pending=True), ev("ProgressObserved", progress=False)),
        ("progress_resets_strikes", st("Active", strikes=1, pending=True), ev("ProgressObserved", progress=True)),
        ("last_dep_resolved_unblocks", st("Waiting", deps=["d1"]), ev("DepResolved", d="d1")),
        ("non_last_dep_resolved_stays_waiting", st("Waiting", deps=["d1", "d2"]), ev("DepResolved", d="d1")),
        ("unknown_dep_resolved_is_noop", st("Waiting", deps=["d1"]), ev("DepResolved", d="zz")),
        ("duplicate_dep_added", st("Waiting", deps=["d1"]), ev("DepAdded", d="d1")),
        ("empty_kr_set_never_retires", st("Active", krs={}, pending=True), ev("WindowRolled")),
        ("empty_kr_set_kr_done_adds_and_retires", st("Active", krs={}, pending=True), ev("KrDone", k="kr1")),
        ("last_kr_done_retires", st("Active", krs={"kr1": True, "kr2": False}, pending=True), ev("KrDone", k="kr2")),
        ("last_kr_done_retires_despite_deps", st("Waiting", krs={"kr1": True, "kr2": False}, deps=["d1"]),
         ev("KrDone", k="kr2")),
        ("last_kr_done_retires_when_escalated", st("Escalated", krs={"kr1": True, "kr2": False}, strikes=2),
         ev("KrDone", k="kr2")),
        ("retired_absorbs_kr_reopened", st("Retired", krs={"kr1": True}), ev("KrReopened", k="kr1")),
        ("person_reply_with_deps_waits", st("Escalated", deps=["d1"], strikes=2), ev("PersonReplied")),
        ("escalated_self_wake_silent", st("Escalated", strikes=2), ev("SelfWakeFired")),
        ("escalated_progress_does_not_reescalate", st("Escalated", strikes=2), ev("ProgressObserved", progress=False)),
        ("escalated_targeted_dep_event", st("Escalated", deps=["d1"], strikes=2), ev("DepResolved", d="d1")),
        ("waiting_self_wake_silent", st("Waiting", deps=["d1"]), ev("SelfWakeFired")),
        ("active_dep_added_waits", st("Active", pending=True), ev("DepAdded", d="d1")),
        ("kr_reopened_unknown_kr_is_ignored", st("Active", pending=True), ev("KrReopened", k="zz")),
        ("active_without_pending_gets_a_wake", st("Active"), ev("WindowRolled")),
    ]
    return out


def build():
    vs = []
    for name, s, e in cases():
        ns, fx = I.step(s, e, I.PARAMS)
        vs.append({"name": name, "params": dict(I.PARAMS), "state": s, "event": e,
                   "expect_state": ns, "expect_effects": fx})
    return vs


def render():
    return json.dumps(build(), sort_keys=True, indent=1) + "\n"


if __name__ == "__main__":
    with open(OUT, "w") as f:
        f.write(render())
