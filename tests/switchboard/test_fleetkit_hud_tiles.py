"""fleetkit.hud.tiles: parity with the real tools/fleet_hud_tiles.py (imported by path), determinism, hygiene."""
from __future__ import annotations

import copy
import importlib.util
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from fleetkit.hud import tiles as mine  # noqa: E402

_spec = importlib.util.spec_from_file_location("real_fleet_hud_tiles", ROOT / "tools" / "fleet_hud_tiles.py")
real = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(real)

STATES = ("", "landed", "completed", "merged", "done", "failed", "cancelled", "stuck", "blocked", "error", "timeout",
          "queued", "pending", "waiting", "validating", "verifying", "checking", "reviewing", "revising", "repairing",
          "running", "working", "active", "authoring", "weird", " Landed ", "QUEUED", None, 5)
EPOCHS = (0, 1700000000, 1700000000.5, "2024-01-02T03:04:05Z", "2024-01-02T03:04:05+02:00", "2024-01-02T03:04:05",
          "garbage", "", None, True, float("nan"), float("inf"), 10 ** 400, [], {})
ROUNDS = (1, 2, 7, "3", 0, -1, None, True, 2.0)


def _rows():
    out = [[], None, "x", [{}], [{}, 5, None, {}], ({"state": "queued"},)]
    for s in STATES:
        out.append([{"session_id": "ses_a_%d" % len(out), "repo": "acme-org/widget-service", "state": s}])
    for r in ROUNDS:
        out.append([{"name": "widget-api", "state": "running", "round_num": r, "rounds": r, "round": r}])
        out.append([{"name": "n", "rounds": r}, {"name": "m", "round": r, "busy": True}])
    for e in EPOCHS:
        out.append([{"name": "widget-api-r1", "repo": "r", "updated_at": e, "state": "failed"},
                    {"name": "widget-api-r2", "repo": "r", "updated_at": EPOCHS[1], "landed_sha": "abc"},
                    {"name": "widget-api", "repo": "r", "started_at": e, "ref": "b", "candidate_sha": "c"}])
    out.append([{"session_id": "ses_widget_1700000000_1", "repo": "r"}, {"session_id": "ses_widget_1700000099_2", "repo": "r"},
                {"name": "widget_v3", "repo": "r"}, {"branch": "Widget-V2", "repo": "r"}, {"repo": "r"}, {"repo": "r"}])
    out.append([{"name": "dup", "repo": "a"}, {"name": "dup", "repo": "a"}, {"name": "dup", "repo": "b", "exit_reason": " x "}])
    out.append([{"name": "r1"}, {"name": "v22"}, {"name": "ses_"}, {"name": "a" * 3 + "r1v2r3"}])
    return out


def _owners():
    return [None, {}, [], "x", {"widget-api": "alice-bot"}, {"r": "bob", "dup": ""}, {"a": "c1", "b": 5, "ses_a_7": "c2"}]


def _inputs():
    rows, owners = _rows(), _owners()
    return [(rows[i], owners[i % len(owners)]) for i in range(len(rows))]


class TestFleetkitHudTilesParity(unittest.TestCase):
    def test_enough_inputs(self):
        self.assertGreaterEqual(len(_inputs()), 40)

    def test_constants(self):
        for n in ("PALETTE", "CRIMSON", "MUTED", "FILL"):
            self.assertEqual(getattr(mine, n), getattr(real, n), n)

    def test_tile_status(self):
        for rows, _ in _inputs():
            for row in (rows if isinstance(rows, (list, tuple)) else [rows]):
                self.assertEqual(mine.tile_status(row), real.tile_status(row), row)
        for row in (None, 5, "x", [], {}):
            self.assertEqual(mine.tile_status(row), real.tile_status(row))

    def test_accent_for(self):
        names = ["name-%d" % i for i in range(30)] + ["", None, 5, "é", "\udc80"]
        for n in names:
            self.assertEqual(mine.accent_for(n), real.accent_for(n), n)

    def test_caretaker_key(self):
        shapes = [[], None, "stuck", ["stuck"], ["working", "stuck"], ["queued"], ["validating"], ["revising"],
                  ["landed"], ["landed", 3, None], ("working",), {"stuck": 1}]
        for name in ("alice-bot", "", None):
            for st in shapes:
                self.assertEqual(mine.caretaker_key(name, st), real.caretaker_key(name, st))

    def test_work_key_and_helpers(self):
        for rows, _ in _inputs():
            for row in (rows if isinstance(rows, (list, tuple)) else [rows]):
                self.assertEqual(mine.work_key(row), real.work_key(row), row)
                if isinstance(row, dict):
                    self.assertEqual(mine._normalised(row), real._normalised(row))
                    self.assertEqual(mine._name(row), real._name(row))
                    self.assertEqual(mine._round(row), real._round(row))
        for e in EPOCHS:
            self.assertEqual(repr(mine._epoch(e)), repr(real._epoch(e)), e)

    def test_group_attempts(self):
        for rows, _ in _inputs():
            self.assertEqual(mine.group_attempts(rows), real.group_attempts(rows))

    def test_work_tiles(self):
        for rows, owners in _inputs():
            self.assertEqual(mine.work_tiles(rows, owners), real.work_tiles(rows, owners))

    def test_change_detector_sees_drift(self):
        rows = [{"name": "w", "state": "running"}]
        want = real.work_tiles(rows, {})
        self.assertEqual(mine.work_tiles(rows, {}), want)
        want[0]["status"] = "stuck"
        self.assertNotEqual(mine.work_tiles(rows, {}), want)

    def test_deterministic_and_no_mutation(self):
        for rows, owners in _inputs():
            before = copy.deepcopy((rows, owners))
            for mod in (mine, real):
                a = mod.work_tiles(rows, owners)
                self.assertEqual(a, mod.work_tiles(rows, owners))
                mod.group_attempts(rows)
                self.assertEqual(repr((rows, owners)), repr(before))


class TestFleetkitHudTilesHygiene(unittest.TestCase):
    def test_stdlib_only_and_pure(self):
        text = (ROOT / "fleetkit" / "hud" / "tiles.py").read_text()
        mods = set(re.findall(r"^(?:import|from)\s+([\w.]+)", text, re.M))
        self.assertLessEqual(mods, {"__future__", "datetime", "re", "zlib"})
        for banned in ("open(", "os.", "environ", "logging", "subprocess"):
            self.assertNotIn(banned, text, banned)
        self.assertIsNone(re.search(r"\btime\.time|\bos\.", text))


if __name__ == "__main__":
    unittest.main()
