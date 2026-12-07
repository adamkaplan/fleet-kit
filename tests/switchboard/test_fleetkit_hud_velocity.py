"""fleetkit.hud.velocity: the public functions against golden answers recorded from the deleted legacy bodies (tests/switchboard/golden/fleet_hud_velocity.json)."""
from __future__ import annotations

import hashlib
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.hud import velocity as hv_mine  # noqa: E402

HV_ROOT = Path(__file__).resolve().parents[2]


HV_GOLDEN = json.loads((HV_ROOT / "tests" / "switchboard" / "golden" / "fleet_hud_velocity.json").read_text())


def hv_digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, allow_nan=True).encode()).hexdigest()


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

    def test_constants_and_helpers(self):
        self.assertEqual(hv_mine._FINISHED, ("completed", "failed", "cancelled"))
        self.assertEqual(hv_mine._ACTIVE, ("running", "working", "active"))
        self.assertEqual(hv_mine._QUEUED, ("queued", "pending", "waiting"))
        self.assertEqual(hv_mine._NEEDS_YOU, ("needs_you", "awaiting_person"))
        self.assertEqual(hv_mine._BLOCKS, "▁▂▃▄▅▆▇█")
        self.assertEqual(hv_mine._epoch("2027-01-15T07:59:00Z"), hv_mine._epoch(" 2027-01-15T07:59:00+00:00 "))
        self.assertEqual(hv_mine._epoch("2027-01-15T07:59:00+02:00"), hv_mine._epoch("2027-01-15T05:59:00Z"))
        self.assertIsNone(hv_mine._epoch(True))
        self.assertIsNone(hv_mine._epoch("junk"))
        self.assertEqual(hv_mine._epoch(3), 3.0)
        self.assertEqual(hv_mine._show(None), "-")
        self.assertEqual(hv_mine._show(0), "0")
        self.assertEqual(hv_mine._show(3.5, "%s!"), "3.5!")
        ctl = {"round_num": 2, "state": "working", "updated_at": 7}
        self.assertTrue(hv_mine._controller(ctl))
        self.assertEqual((hv_mine._rounds(ctl), hv_mine._landing_time(ctl), hv_mine._is_active(ctl), hv_mine._finished(ctl)), (2, 7, True, False))
        old = {"rounds": 3, "state": "completed", "landed_sha": "abc", "finished_at": 5}
        self.assertEqual((hv_mine._rounds(old), hv_mine._landing_time(old), hv_mine._is_active(old), hv_mine._finished(old), hv_mine._landed(old)), (3, 5, False, True, True))

    def test_velocity(self):
        rows = hv_rows()
        tables = [rows, rows[:7], [], None, "x", [None, 3, {}], tuple(rows[:20])]
        got = [hv_mine.velocity(table, now, budget) for table in tables
               for now in (HV_NOW, "2027-01-15T08:00:00Z", None, "junk", True, 0, 1e400) for budget in (None, 5)]
        self.assertEqual(len(got), HV_GOLDEN["velocity"]["count"])
        self.assertEqual(hv_digest(got), HV_GOLDEN["velocity"]["sha256"])

    def test_rows(self):
        got = [hv_mine.is_landing(row) for row in hv_rows() + [None, 3, [], {}]]
        self.assertEqual(len(got), HV_GOLDEN["is_landing"]["count"])
        self.assertEqual(hv_digest(got), HV_GOLDEN["is_landing"]["sha256"])

    def test_text(self):
        counts = (None, [], [0, 0], [1, 2, 3], (5, 0, 9), [True, -1, 2.5, "x"], [0] * 24, list(range(24)), "abc")
        self.assertEqual([hv_mine.sparkline_text(c) for c in counts], HV_GOLDEN["sparkline_text"])
        self.assertEqual([hv_mine.need_you_badge(n) for n in (None, 0, 1, 12, -3, True, "2", 2.0)], HV_GOLDEN["need_you_badge"])

    def test_render(self):
        views = HV_GOLDEN["render_views"]
        self.assertEqual([hv_mine.render_ascii(v) for v in views], HV_GOLDEN["render_ascii"])


class TestFleetkitHudVelocityHygiene(unittest.TestCase):
    def test_stdlib_and_pure(self):
        text = (HV_ROOT / "fleetkit" / "hud" / "velocity.py").read_text()
        mods = set(re.findall(r"^(?:import|from)\s+([\w.]+)", text, re.M))
        self.assertLessEqual(mods, {"__future__", "datetime"})
        for banned in ("open(", "os.", "environ", "logging", "subprocess", "importlib", "time.time()", "utcnow"):
            self.assertNotIn(banned, text, banned)


if __name__ == "__main__":
    unittest.main()
