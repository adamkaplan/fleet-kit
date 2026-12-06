"""fleetkit.hud.velocity: parity with the real tools/fleet_hud_velocity.py (functions taken by ast, never imported)."""
from __future__ import annotations

import ast
import datetime
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.hud import velocity as hv_mine  # noqa: E402

HV_ROOT = Path(__file__).resolve().parents[2]


def hv_real():
    text = (HV_ROOT / "tools" / "fleet_hud_velocity.py").read_text()
    keep = []
    for node in ast.parse(text).body:
        if isinstance(node, ast.FunctionDef):
            keep.append(ast.get_source_segment(text, node))
        elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and node.targets[0].id in (
                "_FINISHED", "_ACTIVE", "_QUEUED", "_NEEDS_YOU", "_BLOCKS"):
            keep.append(ast.get_source_segment(text, node))
    ns = {"datetime": datetime}
    exec("\n\n".join(keep), ns)
    return ns


HV_REAL = hv_real()
HV_NOW = 1_800_000_000.0
HV_STATES = (None, "", "running", "working", "active", "queued", "pending", "waiting", "needs_you", "awaiting_person",
             "completed", "failed", "cancelled", "landed", 5)
HV_SHAS = (None, "", "  ", "abc123", 5)
HV_TIMES = (None, True, "", "junk", HV_NOW - 10, HV_NOW - 3600 * 5 - 1, HV_NOW - 86400, HV_NOW + 5, 1e400,
            "2027-01-15T07:59:00Z", "2027-01-15T07:59:00", [])


def hv_rows():
    out = []
    for s in HV_STATES:
        for sha in HV_SHAS:
            for i, t in enumerate(HV_TIMES):
                out.append({"state": s, "landed_sha": sha, "landed_at": t, "rounds": (None, 1, 2, 3, True, "2")[i % 6]})
                out.append({"state": s, "landed_sha": sha, "finished_at": t, "updated_at": HV_TIMES[(i + 4) % len(HV_TIMES)],
                            "round_num": (None, 1, 2, 3, True, "2")[i % 6]})
    return out


class TestFleetkitHudVelocityParity(unittest.TestCase):
    def test_enough_inputs(self):
        self.assertGreater(len(hv_rows()), 100)

    def test_constants(self):
        for k in ("_FINISHED", "_ACTIVE", "_QUEUED", "_NEEDS_YOU", "_BLOCKS"):
            self.assertEqual(getattr(hv_mine, k), HV_REAL[k], k)

    def test_velocity(self):
        rows = hv_rows()
        tables = [rows, rows[:7], [], None, "x", [None, 3, {}], tuple(rows[:20])]
        for table in tables:
            for now in (HV_NOW, "2027-01-15T08:00:00Z", None, "junk", True, 0, 1e400):
                for budget in (None, 5):
                    self.assertEqual(hv_mine.velocity(table, now, budget), HV_REAL["velocity"](table, now, budget))

    def test_rows(self):
        for row in hv_rows() + [None, 3, [], {}]:
            self.assertEqual(hv_mine.is_landing(row), HV_REAL["is_landing"](row))
            if isinstance(row, dict):
                for fn in ("_landed", "_controller", "_rounds", "_landing_time", "_is_active", "_finished"):
                    self.assertEqual(getattr(hv_mine, fn)(row), HV_REAL[fn](row), fn)

    def test_epoch(self):
        for v in HV_TIMES + (3, 2.5, " 2027-01-15T07:59:00+02:00 "):
            self.assertEqual(hv_mine._epoch(v), HV_REAL["_epoch"](v), v)

    def test_text(self):
        counts = (None, [], [0, 0], [1, 2, 3], (5, 0, 9), [True, -1, 2.5, "x"], [0] * 24, list(range(24)), "abc")
        for c in counts:
            self.assertEqual(hv_mine.sparkline_text(c), HV_REAL["sparkline_text"](c))
        for n in (None, 0, 1, 12, -3, True, "2", 2.0):
            self.assertEqual(hv_mine.need_you_badge(n), HV_REAL["need_you_badge"](n))
        for v in (None, 0, "a", 3.5):
            self.assertEqual(hv_mine._show(v), HV_REAL["_show"](v))
            self.assertEqual(hv_mine._show(v, "%s!"), HV_REAL["_show"](v, "%s!"))

    def test_render(self):
        views = [None, 3, {}, {"repair_rate": 0.456, "need_you": 2, "landings_24h": 4, "sparkline": [1, 0, 3],
                               "capacity_active": 1, "queue_depth": 0, "cost_today": 1.5, "budget": 10}]
        views += [hv_mine.velocity(hv_rows(), HV_NOW, b) for b in (None, 9)]
        views += [hv_mine.velocity(hv_rows()[:5], HV_NOW)]
        for v in views:
            self.assertEqual(hv_mine.render_ascii(v), HV_REAL["render_ascii"](v))


class TestFleetkitHudVelocityHygiene(unittest.TestCase):
    def test_stdlib_and_pure(self):
        text = (HV_ROOT / "fleetkit" / "hud" / "velocity.py").read_text()
        mods = set(re.findall(r"^(?:import|from)\s+([\w.]+)", text, re.M))
        self.assertLessEqual(mods, {"__future__", "datetime"})
        for banned in ("open(", "os.", "environ", "logging", "subprocess", "importlib", "time.time()", "utcnow"):
            self.assertNotIn(banned, text, banned)


if __name__ == "__main__":
    unittest.main()
