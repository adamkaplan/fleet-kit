"""A part of the daemon computes the repository root from its own REAL path: the entry is installed as a symlink."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

slp_ROOT = Path(__file__).resolve().parents[2]
slp_PARTS = slp_ROOT / "bin" / "switchboard"
slp_ABS = re.compile(r"abspath\(\s*__file__|(?<![\w.])dirname\(\s*__file__|\.dirname\(\s*__file__")
# lines proved harmless (they do not compute a root or a sibling directory): none today
slp_ALLOW: set = set()
slp_RESOLVER = re.compile(r"^def (_fleetkit_[a-z0-9_]+)\((?:|cache, modname, probe)\):", re.M)
slp_LOAD = r"""
import ast, sys, os, re, json
path, name = sys.argv[1], sys.argv[2]
tree = ast.parse(open(path).read())
keep = [n for n in tree.body
        if (isinstance(n, ast.FunctionDef) and n.name.startswith("_fleetkit_"))
        or (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id.startswith("_FLEETKIT") for t in n.targets))]
ns = {"__file__": path, "__name__": "slp_probe", "os": os, "sys": sys, "re": re, "json": json}
exec(compile(ast.Module(body=keep, type_ignores=[]), path, "exec"), ns)
fn = ns[name]
args = ([], "fleetkit.switchboard.reminders", "_probe") if fn.__code__.co_argcount == 3 else ()
sys.exit(0 if fn(*args) is not None else 3)
"""


def slp_env():
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["FLEET_HEAVY"] = "off"
    return env


class SlpSymlinkRoots(unittest.TestCase):
    def test_no_part_computes_a_root_from_an_unresolved_file(self):
        bad = []
        for path in sorted(slp_PARTS.glob("*.py")):
            for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if slp_ABS.search(line) and (path.name, n) not in slp_ALLOW:
                    bad.append("%s:%d" % (path.name, n))
        self.assertEqual(bad, [], "resolve symlinks first: os.path.realpath(__file__)")

    def test_the_entry_runs_through_a_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            link = Path(tmp) / "fleet-switchboard"
            link.symlink_to(slp_ROOT / "bin" / "fleet-switchboard")
            run = subprocess.run([sys.executable, str(link), "--help"], cwd=tmp, env=slp_env(),
                                 capture_output=True, text=True, timeout=120)
            out = run.stdout + run.stderr
            self.assertEqual(run.returncode, 0, out[-800:])
            self.assertNotIn("ImportError", out)
            self.assertNotIn("directory is missing", out)

    def test_each_part_resolver_finds_fleetkit_through_a_symlinked_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            linked = Path(tmp) / "switchboard"
            linked.symlink_to(slp_PARTS)
            checked = 0
            for path in sorted(slp_PARTS.glob("*.py")):
                text = path.read_text(encoding="utf-8", errors="replace")
                for name in slp_RESOLVER.findall(text):
                    if name != "_fleetkit_import" and "def _fleetkit_import(" not in text and "_fleetkit_import(" in text:
                        continue   # it borrows reminders' resolver, which is checked under its own file
                    run = subprocess.run([sys.executable, "-c", slp_LOAD, str(linked / path.name), name],
                                         cwd=tmp, env=slp_env(), capture_output=True, text=True, timeout=120)
                    self.assertEqual(run.returncode, 0, "%s %s: %s" % (path.name, name, (run.stdout + run.stderr)[-600:]))
                    checked += 1
            self.assertGreater(checked, 0)


if __name__ == "__main__":
    unittest.main()
