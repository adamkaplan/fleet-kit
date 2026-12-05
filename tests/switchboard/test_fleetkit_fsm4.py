"""fleetkit.fsm4: parity of the pure governance engine with the 840 pinned vectors, and its invariants."""
from __future__ import annotations

import ast
import copy
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.fsm4.model import (ACCEPTED, ESCALATE, OWNER_HUMAN, State, decode_row,  # noqa: E402
                                 encode_outputs, ledger_from_code)
from fleetkit.fsm4.step import step  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "fleetkit" / "fsm4" / "testdata" / "fsm4-governance.json"


class TestFleetkitFsm4(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = json.loads(DATA.read_text(encoding="utf-8"))["rows"]

    def test_parity_840_of_840(self):
        bad = []
        for i, row in enumerate(self.rows):
            state, cmd, arg, expected = decode_row(row)
            actual = encode_outputs(*step(state, cmd, arg))
            if actual != expected:
                bad.append((i, expected, actual))
        self.assertEqual(len(self.rows), 840)
        self.assertEqual(bad, [], "%d/840 match; first mismatches: %r" % (840 - len(bad), bad[:5]))

    def test_caretaker_never_escalates(self):
        seen = 0
        for row in self.rows:
            state, cmd, arg, _ = decode_row(row)
            if cmd != ESCALATE or arg != 0:
                continue
            seen += 1
            result, new = step(state, cmd, arg)
            self.assertNotEqual(result.code, ACCEPTED)
            added = new.ledger[len(state.ledger):]
            # the only human-owned decision a caretaker creates is the unknownDecision of an empty ledger
            self.assertTrue(all(d.owner != OWNER_HUMAN or not state.ledger for d in added))
            if state.ledger:
                self.assertEqual(new.ledger[0].owner, state.ledger[0].owner)
        self.assertGreater(seen, 0)

    def test_escalation_makes_a_decision_owned_by_human_only_when(self):
        # Decision 0 turns human-owned only for the executive actor (arg 1) when decision 0 is pending and cos-owned.
        # A new human-owned decision appears only for an empty ledger (unknownDecision) or a pending decision 0 that is
        # already human-owned (tierViolation); the caretaker and human actors get a cos-owned outOfScope decision.
        for row in self.rows:
            state, cmd, arg, _ = decode_row(row)
            if cmd != ESCALATE:
                continue
            result, new = step(state, cmd, arg)
            d0 = state.ledger[0] if state.ledger else None
            if d0 is not None and d0.owner != OWNER_HUMAN and new.ledger[0].owner == OWNER_HUMAN:
                self.assertEqual((arg, d0.status), (1, 0))
            added = new.ledger[len(state.ledger):]
            for d in added:
                if d.owner == OWNER_HUMAN:
                    self.assertTrue(d0 is None or (d0.owner == OWNER_HUMAN and d0.status == 0 and arg == 1))

    def test_input_never_mutated_and_deterministic(self):
        for row in self.rows:
            state, cmd, arg, _ = decode_row(row)
            before = copy.deepcopy(state)
            first = step(state, cmd, arg)
            self.assertEqual(state, before)
            self.assertEqual(first, step(state, cmd, arg))

    def test_outside_the_space_raises(self):
        state = State(0, 0, 0, ledger_from_code(0))
        for args in ((state, 10, 0), (state, 0, 1), (state, 6, 3), (state, 7, 8), (state, -1, 0),
                     (State(2, 0, 0, ()), 0, 0), (State(0, 0, 0, ledger_from_code(1)[:0] + ((9, 9, 9),)), 0, 0),
                     ("x", 0, 0)):
            with self.assertRaises(ValueError):
                step(*args)
        with self.assertRaises(ValueError):
            ledger_from_code(5)

    def test_import_hygiene(self):
        for name in ("model.py", "step.py"):
            src = (ROOT / "fleetkit" / "fsm4" / name).read_text(encoding="utf-8")
            for node in ast.walk(ast.parse(src)):
                if isinstance(node, ast.Import):
                    mods = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    mods = ["." * node.level + (node.module or "")]
                else:
                    continue
                for m in mods:
                    self.assertIn(m, ("__future__", "typing", ".model"), (name, m))
            for bad in ("open(", " os.", "time.", "random.", "logging"):
                self.assertNotIn(bad, src, (name, bad))


if __name__ == "__main__":
    unittest.main()
