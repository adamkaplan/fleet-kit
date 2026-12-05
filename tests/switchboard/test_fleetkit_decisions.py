"""fleetkit.decisions: parity of the typed ledger with the 840 pinned vectors, and its invariants."""
from __future__ import annotations

import ast
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.decisions import tiers  # noqa: E402
from fleetkit.decisions.ledger import DecisionLedger  # noqa: E402
from fleetkit.decisions.model import Actor, Command, Kind, Owner  # noqa: E402
from fleetkit.fsm4 import model as fm  # noqa: E402
from fleetkit.fsm4.model import NONE, Result, decode_row, encode_outputs  # noqa: E402
from fleetkit.fsm4.step import step  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "fleetkit" / "fsm4" / "testdata" / "fsm4-governance.json"


def snap_of(state):
    return {"closed": state.closed, "go": state.go, "budget_left": state.budget_left,
            "decisions": [{"kind": d.kind, "owner": d.owner, "status": d.status} for d in state.ledger]}


def call(ledger, cmd, arg):
    if cmd == fm.DISPATCH:
        return ledger.dispatch(arg)
    if cmd == fm.EXTEND:
        return ledger.extend(arg)
    if cmd == fm.ORACLE_FAILED:
        return ledger.oracle_failed()
    if cmd == fm.OUT_OF_SCOPE:
        return ledger.out_of_scope(arg)
    if cmd == fm.GRANT_GO:
        return ledger.grant_go(arg)
    if cmd == fm.RESOLVE:
        return ledger.resolve(0, arg)
    if cmd == fm.ESCALATE:
        return ledger.escalate(arg)
    if cmd == fm.SUPERSEDE:
        return ledger.supersede(arg)
    if cmd == fm.CANCEL:
        return ledger.cancel()
    return ledger.unknown_unhealed()


def encoded(outcome):
    result = Result(int(outcome.code), NONE if outcome.kind is None else int(outcome.kind),
                    NONE if outcome.decision is None else outcome.decision)
    return encode_outputs(result, outcome.state)


class TestFleetkitDecisions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = json.loads(DATA.read_text(encoding="utf-8"))["rows"]

    def test_parity_840_of_840(self):
        self.assertEqual(len(self.rows), 840)
        bad = []
        for i, row in enumerate(self.rows):
            state, cmd, arg, expected = decode_row(row)
            ledger = DecisionLedger.from_snapshot(snap_of(state))
            if encoded(call(ledger, cmd, arg)) != expected:
                bad.append(i)
        self.assertEqual(bad, [])

    def test_rejected_leaves_ledger_unchanged_and_accepted_advances(self):
        seen = set()
        for row in self.rows:
            state, cmd, arg, _ = decode_row(row)
            ledger = DecisionLedger.from_snapshot(snap_of(state))
            before = ledger.snapshot()
            out = call(ledger, cmd, arg)
            accepted = int(out.code) == fm.ACCEPTED
            seen.add(accepted)
            if accepted:
                self.assertEqual(ledger.snapshot(), snap_of(out.state))
            else:
                self.assertEqual(ledger.snapshot(), before)
        self.assertEqual(seen, {True, False})
        led = DecisionLedger()
        before = led.snapshot()
        out = led.dispatch()
        self.assertEqual(out.kind, Kind.NO_GO)
        self.assertEqual(out.state.ledger[-1].kind, int(Kind.NO_GO))
        self.assertEqual(led.snapshot(), before)
        led.grant_go(1)
        self.assertEqual(led.snapshot()["go"], 1)

    def test_escalate_equals_step_for_every_actor(self):
        state = fm.State(0, 0, 1, fm.ledger_from_code(1))  # one pending cos-owned decision
        for actor in (0, 1, 2):
            led = DecisionLedger.from_snapshot(snap_of(state))
            out = led.escalate(actor)
            result, new = step(state, fm.ESCALATE, actor)
            self.assertEqual(encoded(out), encode_outputs(result, new))
            if actor != Actor.EXECUTIVE:
                self.assertEqual(out.kind, Kind.OUT_OF_SCOPE)
                self.assertEqual(out.state.ledger[-1].owner, Owner.COS)
                self.assertEqual(led.snapshot(), snap_of(state))
            else:
                self.assertEqual(led.head().owner, Owner.HUMAN)

    def test_snapshot_round_trip_and_rejects(self):
        for code in sorted({row[3] for row in self.rows}):
            snap = snap_of(fm.State(1, 0, 1, fm.ledger_from_code(code)))
            self.assertEqual(DecisionLedger.from_snapshot(snap).snapshot(), snap)
        good = DecisionLedger().snapshot()
        bad_values = [("closed", 2), ("go", -1), ("budget_left", True), ("closed", "1"), ("go", 1.0),
                      ("decisions", "x"), ("decisions", [{"kind": 99, "owner": 0, "status": 0}]),
                      ("decisions", [{"kind": 0, "owner": 0, "status": True}]),
                      ("decisions", [{"kind": 0, "owner": 0}])]
        for key, value in bad_values:
            with self.assertRaises(ValueError, msg=(key, value)):
                DecisionLedger.from_snapshot(dict(good, **{key: value}))
        with self.assertRaisesRegex(ValueError, "must be an int"):
            DecisionLedger.from_snapshot(dict(good, decisions=[{"kind": "1", "owner": 0, "status": 0}]))
        missing = dict(good)
        del missing["go"]
        with self.assertRaises(ValueError):
            DecisionLedger.from_snapshot(missing)
        with self.assertRaises(ValueError):
            DecisionLedger.from_snapshot(dict(good, extra=1))
        with self.assertRaises(ValueError):
            DecisionLedger.from_snapshot([])

    def test_read_helpers(self):
        led = DecisionLedger()
        self.assertIsNone(led.head())
        led.dispatch()
        self.assertIsNone(led.head())  # a blocked dispatch is not accepted, so nothing is recorded
        self.assertEqual(led.pending(), [])
        led = DecisionLedger.from_snapshot(snap_of(fm.State(0, 0, 1, fm.ledger_from_code(2))))
        self.assertEqual(len(led.pending()), 1)
        self.assertEqual(len(led.by_owner(Owner.HUMAN)), 1)
        self.assertEqual(led.by_owner(Owner.COS), [])
        with self.assertRaises(ValueError):
            led.resolve(1, 1)
        self.assertEqual(led.head().as_dict(), {"kind": "NO_GO", "owner": "HUMAN", "status": "PENDING"})

    def test_tiers_over_every_kind(self):
        for kind in Kind:
            self.assertEqual(tiers.owner_for(kind), fm.owner_of_kind(kind))
            self.assertEqual(tiers.requires_human(kind), fm.owner_of_kind(kind) == fm.OWNER_HUMAN)
            self.assertEqual(tiers.tier_of(kind), fm.owner_of_kind(kind))
        with self.assertRaises(ValueError):
            tiers.tier_of(99)
        self.assertEqual(len(Command), 10)

    def test_import_hygiene(self):
        banned = ("open(", "os.", "time.", "logging", "environ")
        for path in sorted((ROOT / "fleetkit" / "decisions").glob("*.py")):
            text = path.read_text(encoding="utf-8")
            for word in banned:
                self.assertNotIn(word, text, "%s has %s" % (path.name, word))
            for node in ast.walk(ast.parse(text)):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and not node.level:
                    names = [node.module]
                for name in names:
                    top = name.split(".")[0]
                    if top == "fleetkit":
                        self.assertIn(name.split(".")[1], ("core", "fsm4"))
                    else:
                        self.assertIn(top, ("__future__", "dataclasses", "enum", "typing"))

    def test_determinism_and_json(self):
        def run():
            led = DecisionLedger()
            outs = [led.dispatch(), led.grant_go(0), led.grant_go(1), led.dispatch(), led.out_of_scope(),
                    led.escalate(1), led.supersede(3), led.cancel()]
            return led.snapshot(), [o.as_dict() for o in outs]
        a, b = run(), run()
        self.assertEqual(a, b)
        self.assertEqual(json.loads(json.dumps(list(a))), list(a))


if __name__ == "__main__":
    unittest.main()
