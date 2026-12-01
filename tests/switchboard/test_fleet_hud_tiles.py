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

    def test_work_key(self):
        R = "acme-org/widget-service"
        k = lambda n, repo=R: ft.work_key({"name": n, "repo": repo})
        self.assertEqual(k("fk-34-hud-layout"), R + "|fk34hudlayout")
        self.assertEqual(k("ses_FK-34-hud-layout_1796157374698_0"), k("fk-34-hud-layout"))
        for n in ("fk-34-hud-layout-r2", "fk-34-hud-layout-v3", "fk34hudlayoutv2", "fk34hudlayoutr2", "fk-34-hud-layout-r2-v3"):
            self.assertEqual(k(n), k("fk-34-hud-layout"), n)
        self.assertEqual(k("fk34"), R + "|fk34")
        self.assertEqual(k("fk-34-swarm-r4-graph-v5"), R + "|fk34swarmr4graph")
        self.assertNotEqual(k("a"), k("a", "acme-org/other"))
        self.assertEqual(ft.work_key({"ref": "feat/x-r2", "repo": "r"}), "r|featx")
        self.assertEqual(ft.work_key({"session_id": "ses_abc_1796157374698", "repo": "r"}), "r|abc")

    def test_three_attempts_one_tile(self):
        rows = [{"session_id": "ses_job_r1", "repo": "r", "state": "failed", "updated_at": 100},
                {"session_id": "ses_job_r2", "repo": "r", "state": "failed", "updated_at": 200},
                {"session_id": "ses_job_r3", "repo": "r", "state": "running", "updated_at": 300}]
        for rs in (rows, rows[::-1], [rows[1], rows[2], rows[0]]):
            (t,) = ft.work_tiles(rs, {"r": "ct"})
            self.assertEqual((t["id"], t["status"], t["attempt"]), ("ses_job_r3", "working", 3))
            self.assertEqual([p["id"] for p in t["prior_attempts"]], ["ses_job_r2", "ses_job_r1"])
            self.assertEqual(t["border"], ft.accent_for("ct"))

    def test_landed_retry_after_failures(self):
        rows = [{"session_id": "a_v1", "repo": "r", "state": "failed", "updated_at": "2026-01-01T00:00:00Z"},
                {"session_id": "a_v2", "repo": "r", "state": "completed", "updated_at": "2026-01-02T00:00:00Z"}]
        (t,) = ft.work_tiles(rows, {})
        self.assertEqual((t["id"], t["status"], t["attempt"]), ("a_v2", "landed", 2))
        self.assertEqual(t["prior_attempts"][0]["status"], "stuck")

    def test_mixed_time_formats_and_suffix_fallback(self):
        rows = [{"session_id": "b", "repo": "r", "updated_at": "1970-01-01T00:20:00Z"}, {"session_id": "b-r2", "repo": "r", "updated_at": 600}]
        self.assertEqual(ft.work_tiles(rows, {})[0]["id"], "b")
        rows = [{"session_id": "c-r3", "repo": "r"}, {"session_id": "c-r2", "repo": "r"}]
        self.assertEqual(ft.work_tiles(rows, {})[0]["id"], "c-r3")
        self.assertEqual(ft.work_tiles(rows[::-1], {})[0]["id"], "c-r3")
        self.assertEqual(ft.work_tiles([{"session_id": "d"}], {})[0]["prior_attempts"], [])

    def test_150_sessions_40_retried(self):
        rows = [{"session_id": "t%03d" % i, "repo": "r", "state": "running"} for i in range(110)]
        rows += [{"session_id": "t%03d-r2" % i, "repo": "r", "state": "running"} for i in range(40)]
        tiles = ft.work_tiles(rows, {})
        self.assertEqual(len(tiles), 110)
        self.assertEqual(sum(1 for t in tiles if t["attempt"] == 2), 40)

    def test_junk_never_raises(self):
        junk = [None, 3, "x", {}, {"name": 5}, {"name": "v2"}, {"name": "r1", "repo": None, "updated_at": 10**400}, {"ref": "_1234567890123"}]
        ft.work_key(None)
        ft.group_attempts(junk)
        ft.group_attempts(None)
        self.assertIsInstance(ft.work_tiles(junk, None), list)
