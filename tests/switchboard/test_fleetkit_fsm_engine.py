"""Tests for fleetkit.fsm (the generic table engine) on a toy 3-state table. Module-level names are prefixed fse_."""
from __future__ import annotations

import ast
import itertools
import sys
import unittest
from pathlib import Path

fse_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(fse_REPO))

from fleetkit.fsm import Machine as fse_Machine, Refused as fse_Refused, Step as fse_Step, Table as fse_Table  # noqa: E402
from fleetkit.fsm import TableError as fse_TableError, read_mode as fse_read_mode  # noqa: E402

fse_STATES = ("idle", "busy", "done")
fse_EVENTS = ("start", "finish", "reset")
# done is terminal: it has no row. Every pair not listed is a refusal.
fse_DELTA = {("idle", "start"): ("busy", "began"), ("busy", "finish"): ("done", "ended"), ("busy", "reset"): ("idle", "undone"),
             ("idle", "reset"): ("idle", "noop")}
fse_TABLE = fse_Table(fse_STATES, fse_EVENTS, fse_DELTA)


class fse_Boom(Exception):
    pass


def fse_parity(table):
    """The toy parity check: the table agrees with the reference cells."""
    return all(table.lookup(s, e) == fse_DELTA.get((s, e)) for s in fse_STATES for e in fse_EVENTS)


class fse_TestTable(unittest.TestCase):
    def test_totality_is_reported_over_declared_states_and_events(self):
        self.assertFalse(fse_TABLE.total)
        with self.assertRaises(fse_TableError):
            fse_TABLE.check_total()
        full = dict(fse_DELTA)
        for s, e in fse_TABLE.missing():
            full[(s, e)] = (s, None)
        fse_Table(fse_STATES, fse_EVENTS, full).check_total()

    def test_undeclared_names_are_rejected(self):
        with self.assertRaises(fse_TableError):
            fse_Table(fse_STATES, fse_EVENTS, {("idle", "nope"): ("busy", 1)})
        with self.assertRaises(fse_TableError):
            fse_Table(fse_STATES, fse_EVENTS, {("idle", "start"): ("nowhere", 1)})

    def test_immutable_and_hash_is_stable(self):
        with self.assertRaises(AttributeError):
            fse_TABLE.states = ()
        fse_TABLE.delta[("idle", "start")] = ("done", 0)
        self.assertEqual(fse_TABLE.lookup("idle", "start"), ("busy", "began"))
        self.assertEqual(fse_TABLE.spec_hash, fse_Table(fse_STATES, fse_EVENTS, dict(reversed(list(fse_DELTA.items())))).spec_hash)

    def test_hash_changes_with_a_cell(self):
        self.assertNotEqual(fse_TABLE.spec_hash, fse_TABLE.replace_cell("idle", "start", ("done", "began")).spec_hash)


class fse_TestStep(unittest.TestCase):
    def test_determinism_and_defined_pairs(self):
        m = fse_Machine(fse_TABLE)
        for (s, e), (n, o) in fse_DELTA.items():
            self.assertEqual(m.step(s, e), fse_Step(n, o))
            self.assertEqual(m.step(s, e), m.step(s, e))

    def test_every_pair_not_in_the_table_is_refused(self):
        m = fse_Machine(fse_TABLE)
        complement = [p for p in itertools.product(fse_STATES, fse_EVENTS) if p not in fse_DELTA]
        self.assertTrue(complement)
        for s, e in complement:
            r = m.step(s, e)
            self.assertIsInstance(r, fse_Refused)
            self.assertTrue(r.reason)

    def test_terminal_phase_refuses_every_event(self):
        m = fse_Machine(fse_TABLE)
        for e in fse_EVENTS:
            self.assertIsInstance(m.step("done", e), fse_Refused)

    def test_unknown_inputs_are_refused_not_raised(self):
        self.assertIsInstance(fse_Machine(fse_TABLE).step(["unhashable"], "start"), fse_Refused)


class fse_TestModes(unittest.TestCase):
    def test_mode_is_read_from_the_callers_mapping(self):
        self.assertEqual(fse_read_mode({"FLEET_FSM_MODE": "enforce"}), "enforce")
        for bad in (None, {}, {"FLEET_FSM_MODE": "bogus"}, {"FLEET_FSM_MODE": 3}, object()):
            self.assertEqual(fse_read_mode(bad), "off")

    def test_off_does_nothing(self):
        seen = []
        m = fse_Machine(fse_TABLE, {"FLEET_FSM_MODE": "off"}, seen.append, fse_Boom)
        self.assertIsNone(m.run("done", "start", (None, None)))
        self.assertEqual(seen, [])

    def test_shadow_records_a_divergence_and_never_raises(self):
        seen = []
        m = fse_Machine(fse_TABLE, {"FLEET_FSM_MODE": "shadow"}, seen.append, fse_Boom)
        self.assertEqual(m.run("idle", "start", fse_Step("busy", "began")), fse_Step("busy", "began"))
        self.assertEqual(seen, [])
        self.assertIsInstance(m.run("done", "start"), fse_Refused)
        self.assertEqual(m.run("idle", "start", fse_Step("done", "x")), fse_Step("busy", "began"))
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]["spec_hash"], fse_TABLE.spec_hash)

    def test_shadow_reports_a_failing_sink_and_still_returns_the_result(self):
        calls = []

        def bad(rec):
            calls.append(rec["kind"])
            if rec["kind"] == "fsm_divergence":
                raise RuntimeError("sink")
        m = fse_Machine(fse_TABLE, {"FLEET_FSM_MODE": "shadow"}, bad, fse_Boom)
        self.assertEqual(m.run("idle", "start", fse_Step("done", "x")), fse_Step("busy", "began"))
        self.assertEqual(calls, ["fsm_divergence", "fsm_shadow_error"])
        self.assertEqual(m.errors, 1)
        m2 = fse_Machine(fse_TABLE, {"FLEET_FSM_MODE": "shadow"}, lambda r: 1 / 0, fse_Boom)
        self.assertEqual(m2.run("idle", "start", fse_Step("done", "x")), fse_Step("busy", "began"))
        self.assertEqual(m2.errors, 1)

    def test_enforce_raises_the_callers_error_on_refusal_only(self):
        m = fse_Machine(fse_TABLE, {"FLEET_FSM_MODE": "enforce"}, None, fse_Boom)
        self.assertEqual(m.run("idle", "start"), fse_Step("busy", "began"))
        with self.assertRaises(fse_Boom):
            m.run("done", "start")


class fse_TestMutation(unittest.TestCase):
    def test_parity_holds_for_the_toy_and_fails_for_a_flipped_cell(self):
        self.assertTrue(fse_parity(fse_TABLE))
        for key, (n, o) in fse_DELTA.items():
            flipped = fse_TABLE.replace_cell(key[0], key[1], (n, str(o) + "!"))
            self.assertFalse(fse_parity(flipped), key)
        self.assertTrue(fse_parity(fse_TABLE))


class fse_TestHygiene(unittest.TestCase):
    def test_imports_are_stdlib_or_core_and_no_io_names(self):
        banned = {"os", "time", "logging", "subprocess", "sys", "socket", "pathlib"}
        for path in sorted((fse_REPO / "fleetkit" / "fsm").glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                mods = []
                if isinstance(node, ast.Import):
                    mods = [a.name.split(".")[0] for a in node.names]
                elif isinstance(node, ast.ImportFrom) and not node.level:
                    mods = [(node.module or "").split(".")[0]]
                self.assertFalse(banned & set(mods), path.name)
                if isinstance(node, ast.ImportFrom) and node.level:
                    self.assertEqual(node.level, 1, path.name)
                if isinstance(node, ast.Name):
                    self.assertNotIn(node.id, ("open", "print", "environ"), path.name)

    def test_engine_stays_small(self):
        self.assertLess(len((fse_REPO / "fleetkit/fsm/engine.py").read_text().splitlines()), 150)
