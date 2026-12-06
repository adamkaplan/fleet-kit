"""fleetkit.switchboard.heavy_budget: parity with bin/switchboard/heavy_budget.py (parsed with ast, never imported)."""
from __future__ import annotations

import ast
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import heavy_budget as hb_mine  # noqa: E402

HB_ROOT = Path(__file__).resolve().parents[2]
HB_NAMES = ("SOURCE_BUDGET_DEFAULTS", "validate_source_budgets", "source_budget_seconds", "SourceBudget", "coder_finished",
            "CLOUD_LOAD_STALE_SECONDS", "CLOUD_BOSS_MAX", "_cloud_boss", "_cloud_when", "cloud_record_live")


def hb_real():
    path = HB_ROOT / "bin" / "switchboard" / "heavy_budget.py"
    text = path.read_text()
    class ConfigError(Exception):
        pass
    ns = {"datetime": datetime, "timezone": timezone, "ConfigError": ConfigError}
    found = set()
    for node in ast.parse(text).body:
        name = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name in HB_NAMES and name not in found:
            found.add(name)
            exec(compile(ast.get_source_segment(text, node), name, "exec"), ns)
    assert found == set(HB_NAMES), set(HB_NAMES) - found
    return ns


def hb_outcome(fn, *args):
    try:
        return ("ok", fn(*args))
    except Exception as exc:   # compared by type name and message
        return ("raise", type(exc).__name__, str(exc))


class HbObs:
    def __init__(self, name, session_id):
        self.name, self.session_id = name, session_id


class TestFleetkitHeavyBudget(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real = hb_real()

    def test_defaults_match(self):
        self.assertEqual(self.real["SOURCE_BUDGET_DEFAULTS"], hb_mine.SOURCE_BUDGET_DEFAULTS)
        self.assertEqual(self.real["CLOUD_LOAD_STALE_SECONDS"], hb_mine.CLOUD_LOAD_STALE_SECONDS)
        self.assertEqual(self.real["CLOUD_BOSS_MAX"], hb_mine.CLOUD_BOSS_MAX)

    def test_validate_source_budgets(self):
        values = [None, {}, [], "x", 5, {"load_alert": 0}, {"load_alert": 3600}, {"load_alert": 3601}, {"load_alert": -1},
                  {"charters": True}, {"catch_up": "9"}, {"catch_up": 1.5}, {"nope": 1}, {"zed": 1, "abc": 2, "load_alert": 1},
                  {"load_alert": None}, {"charters": float("nan")}]
        for raw in values:
            cfg = {} if raw is None else {"source_budgets": raw}
            a = hb_outcome(self.real["validate_source_budgets"], cfg, "cfg.json")
            b = hb_outcome(hb_mine.validate_source_budgets, cfg, "cfg.json")
            self.assertEqual(a, b, raw)

    def test_source_budget_seconds(self):
        configs = [None, {}, {"source_budgets": None}, {"source_budgets": []}, {"source_budgets": {"charters": 0}},
                   {"source_budgets": {"charters": 7}}, {"source_budgets": {"load_alert": 2.5}}]
        for cfg in configs:
            for name in ("load_alert", "charters", "catch_up", "other"):
                self.assertEqual(hb_outcome(self.real["source_budget_seconds"], cfg, name),
                                 hb_outcome(hb_mine.source_budget_seconds, cfg, name), (cfg, name))

    def test_source_budget_spent(self):
        def spent_after(cls, seconds, step):
            clock = [100.0]
            budget = cls(seconds, lambda: clock[0])
            clock[0] += step
            return budget.spent()

        for seconds in (0, 5, 5.5):
            for step in (0, 4, 5, 5.5, 6, 100):
                self.assertEqual(spent_after(self.real["SourceBudget"], seconds, step),
                                 spent_after(hb_mine.SourceBudget, seconds, step), (seconds, step))

    def test_coder_finished(self):
        retired_sets = [{}, {"c": {"session": None}}, {"c": {"session": "s1"}}, {"c": {"session": "s2"}}, {"c": "x"}, {"c": None}]
        reports = [{}, {"c": {"state": "done"}}, {"c": {"state": "failed"}}, {"c": {"state": "working"}}, {"c": None}, {"c": {}}]
        for sid in ("s1", None):
            for retired in retired_sets:
                for last in reports:
                    obs = HbObs("c", sid)
                    self.assertEqual(self.real["coder_finished"](obs, retired, last), hb_mine.coder_finished(obs, retired, last))

    def test_cloud_boss(self):
        values = [None, 5, "", "  lane  ", "a\x00b\nc", "x" * 100, " " + "y" * 70, "tab\there", "ünï"]
        for value in values:
            self.assertEqual(self.real["_cloud_boss"](value), hb_mine._cloud_boss(value), repr(value))

    def test_cloud_when(self):
        for value in (None, 5, "", "2030-01-01T00:00:00Z", "2030-01-01T00:00:00", "2030-13-01T00:00:00Z", "2030-01-01T00:00:00+00:00"):
            self.assertEqual(self.real["_cloud_when"](value), hb_mine._cloud_when(value), repr(value))

    def test_cloud_record_live(self):
        now = 1893456000.0   # 2030-01-01T00:00:00Z
        deadlines = [None, "bad", "2029-12-31T23:59:59Z", "2030-01-01T00:00:00Z", "2030-01-02T00:00:00Z"]
        seens = [None, "bad", "2030-01-01T00:00:01Z", "2029-12-31T23:00:00Z", "2029-12-31T22:59:59Z", "2029-12-31T23:59:59Z"]
        for deadline in deadlines:
            for seen in seens:
                for extra in ({}, {"retired": True}, {"retired": False}):
                    record = dict(extra)
                    if deadline is not None:
                        record["hard_deadline"] = deadline
                    if seen is not None:
                        record["last_report_at"] = seen
                    for retired in ({}, {"w": {}}):
                        for last in ({}, {"w": {"state": "done"}}, {"w": {"state": "working"}}):
                            self.assertEqual(self.real["cloud_record_live"](record, "w", retired, last, now),
                                             hb_mine.cloud_record_live(record, "w", retired, last, now), (record, retired, last))
        self.assertEqual(hb_outcome(self.real["cloud_record_live"], {"hard_deadline": "2030-01-02T00:00:00Z", "last_report_at": 1}, "w", {}, {}, now),
                         hb_outcome(hb_mine.cloud_record_live, {"hard_deadline": "2030-01-02T00:00:00Z", "last_report_at": 1}, "w", {}, {}, now))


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
