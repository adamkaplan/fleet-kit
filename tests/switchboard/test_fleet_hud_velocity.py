"""fleet_hud_velocity: empty input, hourly landing buckets, repair rate, unknowns as None, badge, ascii preview."""
import importlib.util
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("fleet_hud_velocity", REPO / "tools" / "fleet_hud_velocity.py")
fv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fv)

NOW = 1_800_000_000


def landed(ago_s, rounds=1, key="landed_at"):
    return {"state": "completed", "landed_sha": "abc1234", key: NOW - ago_s, "rounds": rounds}


def ctl(state, round_num=1, landed_sha=None, updated_at=NOW):
    return {"session_id": "ses_example1", "repo": "acme-org/widget-service", "ref": "main", "mode": "land", "state": state,
            "round_num": round_num, "candidate_sha": "c0ffee1", "landed_sha": landed_sha, "updated_at": updated_at}


class TestFleetHudVelocity(unittest.TestCase):
    def test_empty_input_is_unknown_and_does_not_raise(self):
        for rows in ([], None, "x", [None, 3]):
            v = fv.velocity(rows, NOW)
            self.assertEqual(v["landings_24h"], 0)
            self.assertEqual(len(v["sparkline"]), 24)
            for key in ("capacity_active", "queue_depth", "repair_rate", "cost_today", "budget", "need_you"):
                self.assertIsNone(v[key])
        self.assertIsNone(fv.velocity([], None)["sparkline"])

    def test_landings_bucketed_by_hour_oldest_first(self):
        v = fv.velocity([landed(10), landed(20), landed(3600 + 5), landed(23 * 3600 + 5, key="finished_at"), landed(25 * 3600),
                         {"state": "completed", "landed_at": NOW - 5}], NOW)
        self.assertEqual(v["landings_24h"], 4)
        self.assertEqual(v["sparkline"][23], 2)
        self.assertEqual(v["sparkline"][22], 1)
        self.assertEqual(v["sparkline"][0], 1)

    def test_iso_times(self):
        row = {"landed_sha": "a", "landed_at": "2027-01-15T07:59:00Z"}
        now = "2027-01-15T08:00:00+00:00"
        self.assertEqual(fv.velocity([row], now)["sparkline"][23], 1)

    def test_repair_rate(self):
        rows = [landed(10, rounds=2), landed(20, rounds=1), {"state": "failed", "rounds": 3}, {"state": "running", "rounds": 5}]
        v = fv.velocity(rows, NOW)
        self.assertAlmostEqual(v["repair_rate"], 2 / 3)
        self.assertEqual(v["capacity_active"], 1)

    def test_controller_landing_bucketed_by_updated_at(self):
        row = ctl("landed", round_num=1, landed_sha="abc1234", updated_at=NOW - 3700)
        v = fv.velocity([row], NOW)
        self.assertEqual(v["landings_24h"], 1)
        self.assertEqual(v["sparkline"][22], 1)

    def test_controller_repair_rate_uses_round_num(self):
        rows = [ctl("landed", round_num=2, landed_sha="a", updated_at=NOW - 5),
                ctl("landed", round_num=1, landed_sha="b", updated_at=NOW - 5),
                ctl("failed", round_num=3), ctl("running", round_num=5)]
        v = fv.velocity(rows, NOW)
        self.assertAlmostEqual(v["repair_rate"], 2 / 3)
        self.assertEqual(v["capacity_active"], 1)

    def test_controller_queue_depth(self):
        v = fv.velocity([ctl("queued"), ctl("pending"), ctl("running"), ctl("failed")], NOW)
        self.assertEqual(v["queue_depth"], 2)
        self.assertEqual(v["capacity_active"], 1)

    def test_mixed_old_and_new_rows(self):
        rows = [landed(10, rounds=2), ctl("landed", round_num=1, landed_sha="a", updated_at=NOW - 20),
                {"state": "running", "rounds": 4}, ctl("running", round_num=1), ctl("queued")]
        v = fv.velocity(rows, NOW)
        self.assertEqual(v["landings_24h"], 2)
        self.assertEqual(v["capacity_active"], 2)
        self.assertEqual(v["queue_depth"], 1)
        self.assertAlmostEqual(v["repair_rate"], 1 / 2)

    def test_needs_you_is_not_active_and_old_rows_ignore_updated_at(self):
        v = fv.velocity([ctl("needs_you"), ctl("awaiting_person"), ctl("running"),
                         {"state": "completed", "landed_sha": "a", "updated_at": NOW - 5}], NOW)
        self.assertEqual(v["capacity_active"], 1)
        self.assertEqual(v["landings_24h"], 0)

    def test_missing_data_gives_none(self):
        v = fv.velocity([{"state": "running"}], NOW)
        self.assertIsNone(v["repair_rate"])
        self.assertIsNone(v["cost_today"])
        self.assertEqual(fv.velocity([], NOW, budget=5)["budget"], 5)

    def test_huge_time_and_tuple_budget_do_not_raise(self):
        self.assertEqual(fv.velocity([{"landed_sha": "a", "landed_at": 10 ** 400}], NOW)["landings_24h"], 0)
        self.assertIn("(1, 2)", fv.render_ascii(fv.velocity([], NOW, budget=(1, 2))))

    def test_window_edges(self):
        v = fv.velocity([landed(86400), landed(0)], NOW)
        self.assertEqual(v["landings_24h"], 1)
        self.assertEqual(v["sparkline"][23], 1)

    def test_cost_line_only_when_known(self):
        self.assertNotIn("cost", fv.render_ascii(fv.velocity([], NOW)))

    def test_badge(self):
        self.assertEqual(fv.need_you_badge(3), "[3 NEED YOU]")
        for n in (0, None, -1):
            self.assertEqual(fv.need_you_badge(n), "")

    def test_sparkline_text(self):
        self.assertEqual(fv.sparkline_text([]), "")
        text = fv.sparkline_text([0, 1, 4])
        self.assertEqual(len(text), 3)
        self.assertEqual(text[-1], "█")

    def test_ascii_smoke(self):
        out = fv.render_ascii(fv.velocity([landed(10, rounds=2), {"state": "needs_you"}], NOW))
        self.assertIn("VELOCITY", out)
        self.assertIn("[1 NEED YOU]", out)
        self.assertGreater(len(out.splitlines()), 2)
        self.assertIn("VELOCITY", fv.render_ascii(None))


if __name__ == "__main__":
    unittest.main()
