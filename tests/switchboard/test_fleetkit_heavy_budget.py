"""fleetkit.switchboard.heavy_budget against the golden fixture tests/switchboard/golden/heavy_budget.json. The legacy bodies of
bin/switchboard/heavy_budget.py were deleted in Phase 3; the golden was generated from them at commit 79a5cd15 by tools/golden-heavy-budget
(the command is in its docstring)."""
from __future__ import annotations

import ast
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import heavy_budget as hb_mine  # noqa: E402

HB_ROOT = Path(__file__).resolve().parents[2]
HB_GOLDEN = HB_ROOT / "tests" / "switchboard" / "golden" / "heavy_budget.json"


def hb_golden():
    return json.loads(HB_GOLDEN.read_text(encoding="utf-8"))


def hb_outcome(fn, *args):
    try:
        return ["ok", fn(*args)]
    except Exception as exc:   # compared by type name and message
        return ["raise", type(exc).__name__, str(exc)]


class HbObs:
    def __init__(self, name, session_id):
        self.name, self.session_id = name, session_id


class TestFleetkitHeavyBudget(unittest.TestCase):
    def test_constants_match_the_golden(self):
        consts = hb_golden()["constants"]
        self.assertEqual(consts["SOURCE_BUDGET_DEFAULTS"], hb_mine.SOURCE_BUDGET_DEFAULTS)
        self.assertEqual(consts["CLOUD_LOAD_STALE_SECONDS"], hb_mine.CLOUD_LOAD_STALE_SECONDS)
        self.assertEqual(consts["CLOUD_BOSS_MAX"], hb_mine.CLOUD_BOSS_MAX)

    def test_validate_source_budgets(self):
        rows = hb_golden()["validate_source_budgets"]
        self.assertTrue(any(r["answer"][0] == "raise" for r in rows))
        for row in rows:
            got = hb_outcome(hb_mine.validate_source_budgets, row["config"], "cfg.json")
            self.assertEqual(got, row["answer"], row["config"])

    def test_source_budget_seconds(self):
        for row in hb_golden()["source_budget_seconds"]:
            self.assertEqual(hb_outcome(hb_mine.source_budget_seconds, row["config"], row["name"]), row["answer"], row)

    def test_source_budget_spent(self):
        def spent_after(seconds, step):
            clock = [100.0]
            budget = hb_mine.SourceBudget(seconds, lambda: clock[0])
            clock[0] += step
            return budget.spent()

        self.assertFalse(spent_after(0, 100))
        for seconds in (5, 5.5):
            self.assertFalse(spent_after(seconds, 4))
            self.assertTrue(spent_after(seconds, seconds))
            self.assertTrue(spent_after(seconds, 100))

    def test_coder_finished(self):
        rows = hb_golden()["coder_finished"]
        self.assertTrue(any(r["answer"] == ["ok", True] for r in rows) and any(r["answer"] == ["ok", False] for r in rows))
        for row in rows:
            got = hb_outcome(hb_mine.coder_finished, HbObs("c", row["session"]), row["retired"], row["reports"])
            self.assertEqual(got, row["answer"], row)

    def test_cloud_boss(self):
        for row in hb_golden()["_cloud_boss"]:
            self.assertEqual(hb_outcome(hb_mine._cloud_boss, row["value"]), row["answer"], repr(row["value"]))

    def test_cloud_when(self):
        for row in hb_golden()["_cloud_when"]:
            self.assertEqual(hb_outcome(hb_mine._cloud_when, row["text"]), row["answer"], repr(row["text"]))

    def test_cloud_record_live(self):
        data = hb_golden()
        rows = data["cloud_record_live"]
        self.assertTrue(any(r["answer"] == ["ok", True] for r in rows) and any(r["answer"] == ["ok", False] for r in rows))
        for row in rows:
            got = hb_outcome(hb_mine.cloud_record_live, row["record"], "w", row["retired"], row["reports"], data["now"])
            self.assertEqual(got, row["answer"], row)


class TestFleetkitHeavyBudgetHygiene(unittest.TestCase):
    def test_imports_only_stdlib_and_core_and_no_io(self):
        text = (HB_ROOT / "fleetkit" / "switchboard" / "heavy_budget.py").read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                mods = [node.module or ""]
            else:
                continue
            for mod in mods:
                self.assertTrue(mod.split(".")[0] in ("__future__", "datetime") or mod.startswith("fleetkit.core"), mod)
        for bad in ("open(", "os.", "environ", "logging", "time.time", "subprocess"):
            self.assertNotIn(bad, text, bad)


if __name__ == "__main__":
    unittest.main()
