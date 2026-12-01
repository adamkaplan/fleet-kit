"""fleet_hud_inspector: landed, running, refused, check-failed, ANSI and clip, missing fields, no-repair-progress."""
import importlib.util
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("fleet_hud_inspector", REPO / "tools" / "fleet_hud_inspector.py")
fi = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fi)


def states(out):
    return {s["name"]: s["state"] for s in out["stages"]}


class TestFleetHudInspector(unittest.TestCase):
    def test_landed_row(self):
        row = {"session_id": "ses_example1", "repo": "acme-org/widget-service", "ref": "fix/x", "mode": "author",
               "state": "completed", "round_num": 1, "candidate_sha": "a" * 40, "landed_sha": "b" * 40, "updated_at": 5}
        out = fi.inspector(row)
        self.assertEqual(out["id"], "ses_example1")
        self.assertEqual(out["metadata"]["landed_sha"], "b" * 40)
        self.assertEqual(set(states(out).values()), {"done", "pending"})
        self.assertEqual(states(out)["landed"], "done")
        self.assertIn({"kind": "commit", "ref": "b" * 40}, out["artifacts"])
        self.assertIn({"kind": "branch", "ref": "fix/x"}, out["artifacts"])
        self.assertIsNone(out["exit_reason"])
        self.assertIsNone(out["tabs"]["console"])

    def test_running_row(self):
        out = fi.inspector({"name": "w1", "state": "running", "repo": "acme/api", "branch": "b", "rounds": 1},
                           wake_evidence="\n".join("line %d" % i for i in range(50)))
        self.assertEqual(states(out)["author"], "active")
        self.assertEqual(states(out)["landed"], "pending")
        self.assertEqual(out["tabs"]["console"].splitlines()[-1], "line 49")
        self.assertLessEqual(len(out["tabs"]["console"].splitlines()), 20)

    def test_refused_row(self):
        text = "Unresolved council finding(s) refused before landing (action=repair, reason=P1 open)"
        out = fi.inspector({"session_id": "s", "state": "running", "round_num": 2}, text)
        self.assertEqual(states(out)["council"], "failed")
        self.assertEqual(states(out)["repair"], "active")
        self.assertIn("council finding", out["exit_reason"])

    def test_check_failed(self):
        out = fi.inspector({"session_id": "s", "state": "running", "round_num": 1}, "land: check FAILED: guard-set")
        self.assertEqual(states(out)["checks"], "failed")
        self.assertIn("guard-set", out["exit_reason"])

    def test_ansi_and_clip(self):
        self.assertEqual(fi.adapt_findings("\x1b[31mred\x1b[0m\x07 ok\x00"), "red ok")
        text = "\n".join("row %03d" % i for i in range(1000))
        out = fi.adapt_findings(text)
        self.assertTrue(out.endswith("... (clipped)"))
        self.assertLessEqual(len(out), 2048 + 20)
        self.assertTrue(out.splitlines()[-2].startswith("row "))
        self.assertEqual(len(out.splitlines()[-2]), 7)
        self.assertEqual(fi.adapt_findings("keep  as given"), "keep  as given")

    def test_missing_fields_never_raise(self):
        for row in (None, {}, [], "x", {"state": None, "round_num": "z"}):
            for text in (None, 5, "\x1b[", "Land-Council: ran"):
                out = fi.inspector(row, text, 7)
                self.assertEqual([s["name"] for s in out["stages"]], list(fi.STAGE_NAMES))
                self.assertIn("summary", out["tabs"])
        self.assertIn("warning", fi.inspector(None)["tabs"]["summary"])

    def test_no_repair_progress(self):
        text = "Terminal landing stop after round 3 (action=needs-a-person, reason=no-repair-progress same findings)"
        out = fi.inspector({"session_id": "s", "state": "failed", "round_num": 3}, text)
        self.assertIn("no-repair-progress", out["exit_reason"])
        self.assertEqual(states(out)["repair"], "failed")
        self.assertNotIn("\n", out["exit_reason"])


if __name__ == "__main__":
    unittest.main()
