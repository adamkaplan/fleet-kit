"""Vectors, generator parity and bounded property searches for the InitiativeFsm slice."""
import itertools
import json
import os
import re
import sys
import unittest

fif_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if fif_ROOT not in sys.path:
    sys.path.insert(0, fif_ROOT)
from fleetkit.fsm4 import initiative as fif_I  # noqa: E402
import importlib.util  # noqa: E402

fif_LEAN = os.path.join(fif_ROOT, "fsm", "FleetKitFsm", "InitiativeFsm.lean")
fif_JSON = os.path.join(fif_ROOT, "fsm", "FleetKitFsm", "vectors", "InitiativeFsm.json")
fif_DOC = os.path.join(fif_ROOT, "docs", "plans", "initiative-fsm-interpretation.md")
fif_THEOREMS = ["no_silent_idle_when_unblocked", "auto_retire_when_all_krs_done", "bounded_self_wake_budget",
                "escalation_terminates_stall_loop", "dep_event_unblocks_automatically"]


def fif_gen():
    spec = importlib.util.spec_from_file_location("fif_gen_mod", os.path.join(fif_ROOT, "tools", "fsm_vectors_initiative.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def fif_start(deps=(), krs=None):
    return {"krs": dict(krs if krs is not None else {"a": False, "b": False}), "deps": sorted(deps),
            "phase": "Waiting" if deps else "Active", "strikes": 0, "budget_used": 0, "pending": False}


FIF_ALPHABET = [{"kind": "KrDone", "k": "a"}, {"kind": "KrReopened", "k": "a"}, {"kind": "DepAdded", "d": "d"},
                {"kind": "DepResolved", "d": "d"}, {"kind": "SelfWakeFired"},
                {"kind": "ProgressObserved", "progress": False}, {"kind": "ProgressObserved", "progress": True},
                {"kind": "WindowRolled"}, {"kind": "PersonReplied"}]


def fif_runs(start, depth=6):
    """Yield (before, event, after, effects) for every sequence of up to `depth` events."""
    for n in range(1, depth + 1):
        for seq in itertools.product(FIF_ALPHABET[:7] if n > 5 else FIF_ALPHABET, repeat=n):
            s = start
            for e in seq:
                s2, fx = fif_I.step(s, e)
                yield s, e, s2, fx
                s = s2


class TestFleetkitInitiativeFsm(unittest.TestCase):
    def setUp(self):
        with open(fif_JSON) as f:
            self.vectors = json.load(f)

    def test_vector_count(self):
        self.assertGreaterEqual(len(self.vectors), 60)

    def test_vectors_have_unique_names_and_shape(self):
        names = [v["name"] for v in self.vectors]
        self.assertEqual(len(names), len(set(names)))
        for v in self.vectors:
            for key in ("name", "params", "state", "event", "expect_state", "expect_effects"):
                self.assertIn(key, v)

    def test_replay_every_vector(self):
        for v in self.vectors:
            s, fx = fif_I.step(v["state"], v["event"], v["params"])
            self.assertEqual(s, v["expect_state"], v["name"])
            self.assertEqual(fx, v["expect_effects"], v["name"])

    def test_every_event_in_every_phase_covered(self):
        seen = {(v["state"]["phase"], v["event"]["kind"]) for v in self.vectors}
        for ph in fif_I.PHASES:
            for ev in fif_I.EVENTS:
                self.assertIn((ph, ev), seen)

    def test_generator_matches_committed_file(self):
        with open(fif_JSON) as f:
            self.assertEqual(fif_gen().render(), f.read())

    def test_step_does_not_mutate_input(self):
        s = fif_start()
        before = json.dumps(s, sort_keys=True)
        for e in FIF_ALPHABET:
            fif_I.step(s, e)
        self.assertEqual(before, json.dumps(s, sort_keys=True))

    def test_strike_limit_is_two(self):
        self.assertEqual(fif_I.PARAMS["STRIKE_LIMIT"], 2)

    def test_prop_no_silent_idle(self):
        for _, _, s2, fx in fif_runs(fif_start()):
            if s2["phase"] == "Active" and not s2["deps"] and not all(s2["krs"].values()):
                self.assertTrue(s2["pending"] or any(e["kind"] in ("Wake", "ScheduleSelfWake", "Escalate") for e in fx))

    def test_prop_auto_retire(self):
        for _, _, s2, fx in fif_runs(fif_start()):
            if s2["krs"] and all(s2["krs"].values()):
                self.assertEqual(s2["phase"], "Retired")
        s, fx = fif_I.step(fif_start(deps=["d"], krs={"a": True, "b": False}), {"kind": "KrDone", "k": "b"})
        self.assertEqual((s["phase"], fx), ("Retired", [{"kind": "Retire"}]))

    def test_prop_bounded_self_wake_budget(self):
        budget = fif_I.PARAMS["SELF_WAKE_BUDGET"]
        for n in range(1, 7):
            for seq in itertools.product(FIF_ALPHABET, repeat=n):
                if any(e["kind"] == "WindowRolled" for e in seq):
                    continue
                s, count = fif_start(), 0
                for e in seq:
                    s, fx = fif_I.step(s, e)
                    count += sum(1 for x in fx if x.get("channel") == "SelfScheduled")
                self.assertLessEqual(count, budget)

    def test_prop_escalation_terminates_stall_loop(self):
        s = fif_start()
        s["pending"] = True
        escalations = 0
        for _ in range(10):
            s, fx = fif_I.step(s, {"kind": "ProgressObserved", "progress": False})
            escalations += sum(1 for x in fx if x["kind"] == "Escalate")
        self.assertEqual(escalations, 1)
        for e in ({"kind": "SelfWakeFired"}, {"kind": "ProgressObserved", "progress": False}):
            s2, fx = fif_I.step(s, e)
            self.assertEqual(fx, [{"kind": "NoOp"}])
        s2, fx = fif_I.step(s, {"kind": "PersonReplied"})
        self.assertEqual(s2["phase"], "Active")

    def test_prop_escalated_emits_no_self_wake_until_release(self):
        for s, e, s2, fx in fif_runs(fif_start(), 5):
            if s["phase"] == "Escalated" and e["kind"] not in ("PersonReplied", "DepResolved", "KrDone", "KrReopened"):
                self.assertFalse(any(x["kind"] == "ScheduleSelfWake" or x.get("channel") == "SelfScheduled" for x in fx))

    def test_prop_dep_event_unblocks(self):
        for s, e, s2, fx in fif_runs(fif_start(deps=["d"]), 4):
            if s["phase"] == "Waiting" and s["deps"] == ["d"] and e == {"kind": "DepResolved", "d": "d"} \
                    and not (s["krs"] and all(s["krs"].values())):
                self.assertEqual(s2["phase"], "Active")
                self.assertIn({"kind": "Wake", "channel": "Targeted"}, fx)

    def test_retired_is_absorbing(self):
        s = fif_start(krs={"a": True})
        s["phase"] = "Retired"
        for e in FIF_ALPHABET:
            s2, fx = fif_I.step(s, e)
            self.assertEqual(s2, s)
            self.assertEqual(fx, [{"kind": "NoOp"}])

    def test_lean_names_check_only_not_a_proof(self):
        with open(fif_LEAN) as f:
            text = f.read()
        for name in fif_THEOREMS:
            self.assertRegex(text, r"theorem " + name + r"\b")
        for line in text.splitlines():
            if re.search(r"\bsorry\b", line):
                self.assertIn("-- PENDING PROOF", line)

    def test_doc_lists_assumptions_and_questions(self):
        with open(fif_DOC) as f:
            text = f.read()
        self.assertGreaterEqual(len(re.findall(r"^ASSUMED: .+\(reason: .+\)", text, re.M)), 5)
        self.assertIn("Open questions", text)
        self.assertLess(len(text.splitlines()), 90)


if __name__ == "__main__":
    unittest.main()
