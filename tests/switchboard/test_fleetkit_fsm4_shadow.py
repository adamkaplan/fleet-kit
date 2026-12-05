"""fleetkit.fsm4.shadow: the shadow comparator records divergences and never affects the host."""
from __future__ import annotations

import ast
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.fsm4 import shadow  # noqa: E402
from fleetkit.fsm4.shadow import Observation, ShadowRunner, compare, shadow_enabled  # noqa: E402
import test_fleetkit_fsm4 as _s3a  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "fleetkit" / "fsm4" / "testdata" / "fsm4-governance.json"


def boom(*a, **k):
    raise RuntimeError("boom")


class TestFleetkitFsm4Shadow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = json.loads(DATA.read_text(encoding="utf-8"))["rows"]

    def obs(self, row, observed=None):
        return Observation("op", tuple(row[:6]), tuple(row[6:]) if observed is None else observed)

    def test_parity_all_rows(self):
        got = []
        runner = ShadowRunner(True, got.append)
        for row in self.rows:
            self.assertIsNone(compare(self.obs(row)))
            self.assertIsNone(runner.run(self.obs(row)))
        self.assertEqual((got, runner.stats["compared"], runner.stats["diverged"]), ([], 840, 0))

    def test_each_column_divergence(self):
        for row in self.rows[::40]:
            for k, name in enumerate(shadow.OUTPUT_NAMES):
                out = list(row[6:])
                out[k] += 1
                got = []
                ShadowRunner(True, got.append).run(self.obs(row, tuple(out)))
                self.assertEqual(len(got), 1)
                self.assertEqual((got[0]["kind"], got[0]["columns"]), ("fsm4_divergence", [name]))

    def test_gate_truth_table(self):
        self.assertTrue(shadow_enabled({"FLEET_FSM4_SHADOW": "1"}))
        for bad in ({"FLEET_FSM4_SHADOW": v} for v in ("0", "", "true", "yes")):
            self.assertFalse(shadow_enabled(bad))
        for bad in ({}, None, ["FLEET_FSM4_SHADOW"], "1", 1):
            self.assertFalse(shadow_enabled(bad))

    def test_off_does_nothing(self):
        orig = shadow.step
        shadow.step = boom
        try:
            runner = ShadowRunner(False, boom, boom)
            runner.run(self.obs(self.rows[0], (9,) * 12))
            runner.run(Observation("x", (), None))
        finally:
            shadow.step = orig
        self.assertEqual(runner.stats, {"compared": 0, "diverged": 0, "unmapped": 0, "errors": 0})

    def test_fault_isolation(self):
        bad = self.obs(self.rows[0], (9,) * 12)
        r1 = ShadowRunner(True, boom)
        r1.run(bad)
        r2 = ShadowRunner(True, lambda r: None, boom)
        r2.run(bad)
        orig = shadow.step
        shadow.step = boom
        try:
            r3 = ShadowRunner(True, lambda r: None)
            r3.run(self.obs(self.rows[0]))
            self.assertIsNotNone(compare(self.obs(self.rows[0])))  # step failure is an unmapped record, no raise
        finally:
            shadow.step = orig
        self.assertGreaterEqual(min(r1.errors, r2.errors), 1)
        got = []
        r2 = ShadowRunner(True, got.append, boom)
        r2.run(bad)
        self.assertEqual([g["kind"] for g in got], ["fsm4_shadow_error"])

    def test_unmapped(self):
        row = list(self.rows[0])
        row[4] = 99
        self.assertEqual(compare(self.obs(row))["kind"], "fsm4_unmapped_input")
        self.assertEqual(compare(Observation("x", (0, 0), (0,) * 12))["kind"], "fsm4_unmapped_input")
        rec = compare(Observation("x", tuple(self.rows[0][:6]), None))
        self.assertEqual((rec["kind"], rec["observed"]), ("fsm4_unmapped_observation", None))
        for short in ((0,) * 11, (0,) * 13):
            rec = compare(Observation("x", tuple(self.rows[0][:6]), short))
            self.assertEqual(rec["kind"], "fsm4_unmapped_observation")
        got = []
        runner = ShadowRunner(True, got.append)
        runner.run(Observation("x", tuple(self.rows[0][:6]), None))
        self.assertEqual(runner.stats["unmapped"], 1)

    def test_records_are_json(self):
        rec = compare(self.obs(self.rows[3], (7,) * 12))
        self.assertEqual(json.loads(json.dumps(rec)), rec)
        self.assertEqual(set(rec), {"kind", "label", "inputs", "expected", "observed", "columns", "at"})
        got = []
        ShadowRunner(True, got.append, lambda: "t0").run(self.obs(self.rows[3], (7,) * 12))
        self.assertEqual(got[0]["at"], "t0")
        self.assertEqual(json.loads(json.dumps(got[0])), got[0])

    def test_import_hygiene(self):
        src = (ROOT / "fleetkit" / "fsm4" / "shadow.py").read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(src)):
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                mods = ["." * node.level + (node.module or "")]
            else:
                continue
            for m in mods:
                self.assertIn(m, ("__future__", "typing", ".model", ".step"), m)
        for bad in ("open(", "os.", "time.", "logging.", "import logging", "environ"):
            self.assertNotIn(bad, src.split('"""', 2)[2], bad)

    def test_escalation_invariants_still_hold(self):
        helper = _s3a.TestFleetkitFsm4("test_caretaker_never_escalates")
        helper.rows = self.rows
        helper.test_caretaker_never_escalates()
        helper.test_escalation_makes_a_decision_owned_by_human_only_when()


if __name__ == "__main__":
    unittest.main()
