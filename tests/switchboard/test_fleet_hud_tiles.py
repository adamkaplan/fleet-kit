"""fleet_hud_tiles: status mapping, caretaker key shapes, stable palette, stable tile order, missing fields."""
import importlib.util
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("fleet_hud_tiles", REPO / "tools" / "fleet_hud_tiles.py")
ft = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ft)

NOW = 1_800_000_000


class TestFleetHudTiles(unittest.TestCase):
    def test_status_mapping(self):
        cases = [({"state": "queued"}, "queued"), ({"state": "running", "round_num": 1}, "working"),
                 ({"state": "validating"}, "validating"), ({"state": "running", "round_num": 2}, "revising"),
                 ({"state": "running", "rounds": 3}, "revising"), ({"state": "completed"}, "landed"),
                 ({"state": "running", "landed_sha": "abc1234"}, "landed"),
                 ({"state": "running", "round_num": 4, "landed_sha": "abc1234"}, "landed"),
                 ({"state": "failed", "round_num": 3}, "stuck"), ({"state": "zzz-new"}, "working"), ({}, "working")]
        for row, want in cases:
            self.assertEqual(ft.tile_status(row), want, row)

    def test_key_shapes(self):
        k, q, s = ft.caretaker_key("ct", ["working"]), ft.caretaker_key("ct", ["landed"]), ft.caretaker_key("ct", ["working", "stuck"])
        self.assertEqual((k["shape"], k["pulse"]), ("solid", True))
        self.assertEqual((q["shape"], q["pulse"]), ("hollow", False))
        self.assertEqual((s["shape"], s["pulse"]), ("ring", False))
        for key in (k, q, s):
            self.assertTrue(all(not isinstance(v, str) or v in ("solid", "hollow", "ring") or v.startswith("#") for v in key.values()))

    def test_palette_stable_across_runs(self):
        code = "import importlib.util as u;s=u.spec_from_file_location('m','tools/fleet_hud_tiles.py');m=u.module_from_spec(s);s.loader.exec_module(m);print(m.accent_for('widget-api'))"
        outs = {subprocess.run([sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True,
                               env={"PYTHONHASHSEED": str(i)}).stdout for i in (1, 2)}
        self.assertEqual(outs, {ft.accent_for("widget-api") + "\n"})
        self.assertIn(ft.accent_for("x"), ft.PALETTE)

    def test_no_palette_colour_looks_like_the_stuck_red(self):
        def rgb(h):
            return [int(h[i:i + 2], 16) for i in (1, 3, 5)]
        for colour in ft.PALETTE:
            self.assertGreater(sum(abs(a - b) for a, b in zip(rgb(colour), rgb(ft.CRIMSON))), 120, colour)

    def test_many_tiles_keep_a_stable_order(self):
        rows = [{"session_id": "s%03d" % ((i * 7) % 150), "repo": "acme-org/widget-service", "state": "running"} for i in range(150)]
        a = ft.work_tiles(rows, {"acme-org/widget-service": "widget-api"})
        b = ft.work_tiles(list(reversed(rows)), {"acme-org/widget-service": "widget-api"})
        self.assertEqual(len(a), 150)
        self.assertEqual([t["id"] for t in a], [t["id"] for t in b])
        self.assertEqual(a[0]["border"], ft.accent_for("widget-api"))
        self.assertIn("running", a[0]["tooltip"])

    def test_tiles_carry_the_preview_fields(self):
        row = {"session_id": "ses_a_1796155305211_0", "repo": "acme-org/widget-service", "state": "running", "round_num": 2,
               "ref": "feat/x", "candidate_sha": "abcdef1234567", "exit_reason": "none"}
        t = ft.work_tiles([row], {"acme-org/widget-service": "widget-api"})[0]
        self.assertEqual((t["title"], t["round"], t["repo"], t["owner"]), (t["id"], 2, "acme-org/widget-service", "widget-api"))
        self.assertEqual((t["branch"], t["sha"], t["exit_reason"]), ("feat/x", "abcdef1234567", "none"))

    def test_missing_fields_never_raise(self):
        for row in (None, 3, {}, {"state": None, "round_num": "x", "updated_at": "bad"}, {"name": 5}, {"updated_at": 10**400}, {"updated_at": float("inf")}):
            ft.tile_status(row)
            ft.caretaker_key(row, [row])
            ft.caretaker_key(None, None)
        self.assertEqual(ft.work_tiles(None, None), [])
        self.assertEqual(len(ft.work_tiles([None, {}, {"name": "a"}], "x")), 2)
        ft.accent_for(None)
