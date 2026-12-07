"""bin/check-public-names scans the Lean tree fsm/ and the generated tables fleetkit/fsm/ (a planted term is found)."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

fnc_REPO = Path(__file__).resolve().parents[2]
fnc_TOOL = fnc_REPO / "bin" / "check-public-names"


class fnc_TestFsmNamesCoverage(unittest.TestCase):
    def _scan(self, rel, as_git):
        with tempfile.TemporaryDirectory() as outer:
            tree = Path(outer) / "tree"
            planted = tree / rel
            planted.parent.mkdir(parents=True)
            planted.write_text("-- fnc-planted-term here\n")
            if as_git:
                subprocess.run(["git", "-C", str(tree), "init", "-q"], check=True)
                subprocess.run(["git", "-C", str(tree), "add", "-A"], check=True)
            names = Path(outer) / "names.txt"   # outside the scanned tree
            names.write_text("fnc-planted-term\n")
            return subprocess.run([sys.executable, str(fnc_TOOL), "--root", str(tree), "--names-file", str(names)],
                                  capture_output=True, text=True, env=dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull))

    def test_planted_term_found_under_fsm_trees(self):
        for rel in ("fsm/FleetKitFsm/Core.lean", "fsm/README.md", "fleetkit/fsm/tables/planted.json", "fleetkit/fsm/engine.py"):
            for as_git in (True, False):
                res = self._scan(rel, as_git)
                self.assertEqual(res.returncode, 1, (rel, as_git, res.stdout, res.stderr))
                self.assertIn("term #1", res.stdout)
                self.assertNotIn("fnc-planted-term", res.stdout)
