"""fleet_hud_view: the Caretaker/worker split, many rows, empty and junk input, idle Caretakers, and the `hud` command (--json, --write)."""
import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("fleet_hud_view", REPO / "tools" / "fleet_hud_view.py")
fv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fv)

NOW = 1_800_000_000
CONTRACT = {"generated_at", "caretakers", "tiles", "velocity", "need_you", "idle_caretakers"}
LIVE = [{"name": "ct-widget", "state": "running", "repo": "acme-org/widget-service", "mode": "orchestrator", "updated_at": NOW - 5},
        {"name": "w1", "state": "running", "repo": "acme-org/widget-service", "rounds": 2},
        {"name": "w2", "state": "needs_you", "repo": "acme-org/widget-service", "rounds": 1}]


class TestFleetHudView(unittest.TestCase):
    def test_caretakers_and_workers_are_split(self):
        v = fv.build_view(LIVE, {}, NOW)
        self.assertEqual([c["name"] for c in v["caretakers"]], ["ct-widget"])
        self.assertEqual({t["id"] for t in v["tiles"]}, {"w1", "w2"})
        self.assertEqual(v["need_you"], 1)
        self.assertEqual(v["caretakers"][0]["key"]["shape"], "solid")
        self.assertEqual(set(v), CONTRACT)
        json.dumps(v)

    def test_controller_rows_read_too(self):
        rows = [{"session_id": "ct-1", "repo": "acme/api", "mode": "orchestrator", "state": "running"},
                {"session_id": "ses_example1", "repo": "acme/api", "mode": "author", "state": "running", "round_num": 3}]
        v = fv.build_view(rows, {}, NOW)
        self.assertEqual(len(v["caretakers"]), 1)
        self.assertEqual(v["tiles"][0]["status"], "revising")

    def test_150_rows(self):
        rows = [{"session_id": "ses_example%03d" % i, "repo": "acme/api", "state": "running", "mode": "author"} for i in range(150)]
        v = fv.build_view(rows, {}, NOW)
        self.assertEqual(len(v["tiles"]), 150)
        self.assertEqual(v["velocity"]["capacity_active"], 150)

    def test_empty_and_junk_never_raise(self):
        for rows in ([], None, "x", 7, [None, 3, "s", [], {}, {"state": {"a": 1}, "round_num": "x", "updated_at": object()}]):
            for now in (NOW, None, "junk"):
                v = fv.build_view(rows, None, now, health=7, budget=object())
                self.assertEqual(set(v), CONTRACT)

    def test_junk_is_skipped_by_the_real_path_not_by_the_catch_all(self):
        rows = [None, 3, "s", {"state": {"a": 1}, "round_num": "x", "updated_at": object()}, LIVE[1]]
        v = fv._build(rows, None, NOW, None, None)   # the unguarded builder: it must not raise
        self.assertIn("w1", {t["id"] for t in v["tiles"]})
        self.assertEqual(fv.build_view(rows, None, NOW)["tiles"], v["tiles"])
        self.assertIsNone(fv.build_view([], {}, None)["generated_at"])

    def test_idle_caretakers(self):
        ct = {"name": "ct-widget", "state": "running", "repo": "acme/api", "mode": "orchestrator", "updated_at": NOW - 7200}
        self.assertEqual(fv.build_view([ct], {}, NOW)["idle_caretakers"], ["ct-widget"])
        busy = {"name": "w1", "state": "running", "repo": "acme/api", "mode": "author"}
        self.assertEqual(fv.build_view([ct, busy], {}, NOW)["idle_caretakers"], [])


class TestFleetHudViewCli(unittest.TestCase):
    def run_cli(self, home, *args):
        return subprocess.run([sys.executable, str(REPO / "bin" / "fleet-switchboard"), "hud"] + list(args),
                              capture_output=True, text=True, timeout=120, env={"PATH": "/usr/bin:/bin", "HOME": home})

    def state(self, home):
        d = Path(home) / ".local" / "state" / "fleet-switchboard"
        d.mkdir(parents=True)
        (d / "floor-live.json").write_text(json.dumps({"sessions": LIVE}))
        return d

    def test_json_has_the_contract_keys(self):
        with tempfile.TemporaryDirectory() as home:
            self.state(home)
            out = self.run_cli(home, "--json")
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertEqual(set(json.loads(out.stdout)), CONTRACT)

    def test_write_is_private_and_silent(self):
        with tempfile.TemporaryDirectory() as home:
            d = self.state(home)
            out = self.run_cli(home, "--write")
            self.assertEqual((out.returncode, out.stdout), (0, ""), out.stderr)
            self.assertEqual(stat.S_IMODE(os.stat(d / "hud.json").st_mode), 0o600)
            self.assertEqual(set(json.loads((d / "hud.json").read_text())), CONTRACT)
            self.assertEqual([p.name for p in d.iterdir() if p.name.startswith(".hud")], [])

    def test_an_unwritable_state_directory_exits_1_with_one_line(self):
        with tempfile.TemporaryDirectory() as home:
            d = self.state(home)
            (d / "hud.json").mkdir()   # a directory where the file goes: the atomic replace fails
            out = self.run_cli(home, "--write")
            self.assertEqual((out.returncode, out.stdout), (1, ""))
            self.assertIn("hud:", out.stderr)

    def test_plain_prints_the_preview(self):
        with tempfile.TemporaryDirectory() as home:
            out = self.run_cli(home)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn("VELOCITY", out.stdout)
            self.assertIn("tiles: 0", out.stdout)


if __name__ == "__main__":
    unittest.main()
