"""fleetkit.hud.tiles: the real tools/fleet_hud_tiles.py (imported by path, delegating directly) against the golden answers, determinism, hygiene.

The golden answers (tests/switchboard/golden/fleet_hud_tiles.json) were recorded from the deleted `_legacy_` bodies at commit 486cf8ff:
at that commit, load tools/fleet_hud_tiles.py, call `_legacy_tile_status`, `_legacy_accent_for`, `_legacy_caretaker_key`, `_legacy_work_key`,
`_legacy_group_attempts`, `_legacy_work_tiles` (and the module's `_normalised`, `_name`, `_round`, `_epoch`) over the tables below and
over the cutover test's tables, and write the results with json.dumps(sort_keys=True, separators=(",", ":")). The generator cannot run any more."""
from __future__ import annotations

import copy
import importlib.util
import json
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


def _flat(rows):
    return rows if isinstance(rows, (list, tuple)) else [rows]


def _same(got, want):
    return json.dumps(got, sort_keys=True) == json.dumps(want, sort_keys=True)


GOLD = json.loads((ROOT / "tests" / "switchboard" / "golden" / "fleet_hud_tiles.json").read_text())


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
        rows = [r for rs, _ in _inputs() for r in _flat(rs)] + [None, 5, "x", [], {}]
        self.assertEqual(len(rows), len(GOLD["tile_status"]))
        for row, want in zip(rows, GOLD["tile_status"]):
            self.assertEqual(real.tile_status(row), want, row)

    def test_accent_for(self):
        names = ["name-%d" % i for i in range(30)] + ["", None, 5, "é", "\udc80"]
        self.assertEqual([real.accent_for(n) for n in names], GOLD["accent_for"])

    def test_caretaker_key(self):
        shapes = [[], None, "stuck", ["stuck"], ["working", "stuck"], ["queued"], ["validating"], ["revising"],
                  ["landed"], ["landed", 3, None], ("working",), {"stuck": 1}]
        got = [real.caretaker_key(n, st) for n in ("alice-bot", "", None) for st in shapes]
        self.assertEqual(got, GOLD["caretaker_key"])

    def test_work_key_and_helpers(self):
        rows = [r for rs, _ in _inputs() for r in _flat(rs)]
        self.assertEqual([real.work_key(r) for r in rows], GOLD["work_key"])
        dicts = [r for r in rows if isinstance(r, dict)]
        self.assertEqual([list(mine._normalised(r)) for r in dicts], GOLD["normalised"])
        self.assertEqual([real._name(r) for r in dicts], GOLD["name"])
        self.assertEqual([mine._round(r) for r in dicts], GOLD["round"])
        self.assertEqual([repr(real._epoch(e)) for e in EPOCHS], GOLD["epoch"])

    def test_group_attempts(self):
        self.assertTrue(_same([real.group_attempts(rows) for rows, _ in _inputs()], GOLD["group_attempts"]))

    def test_work_tiles(self):
        self.assertTrue(_same([real.work_tiles(rows, owners) for rows, owners in _inputs()], GOLD["work_tiles"]))

    def test_change_detector_sees_drift(self):
        rows = [{"name": "w", "state": "running"}]
        want = mine.work_tiles(rows, {})
        self.assertEqual(real.work_tiles(rows, {}), want)
        want[0]["status"] = "stuck"
        self.assertNotEqual(real.work_tiles(rows, {}), want)

    def test_deterministic_and_no_mutation(self):
        for rows, owners in _inputs():
            before = copy.deepcopy((rows, owners))
            a = real.work_tiles(rows, owners)
            self.assertTrue(_same(a, real.work_tiles(rows, owners)))
            real.group_attempts(rows)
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
