"""An entry script or tool computes the repository root from its own REAL path: it is installed as a symlink."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sle_ROOT = Path(__file__).resolve().parents[2]
sle_BIN = sle_ROOT / "bin"
sle_TOOLS = sle_ROOT / "tools"
sle_ABS = re.compile(r"abspath\(\s*(?:globals\(\)|__file__)|(?<![\w.])dirname\(\s*__file__|\.dirname\(\s*__file__")
# lines proved harmless: the daemon re-runs ITSELF by the path it was started with (no root, no sibling directory is derived)
sle_ALLOW = (("fleet-switchboard", "sys.executable, os.path.abspath(__file__), \"heavy\""),)


def sle_scope():
    files = [p for p in sorted(sle_BIN.glob("*")) if p.is_file() and not p.name.startswith("test-") and p.suffix in ("", ".py")]
    files += [p for p in sorted(sle_TOOLS.rglob("*")) if p.is_file() and p.suffix in ("", ".py")]
    return files


def sle_env():
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["FLEET_HEAVY"] = "off"
    return env


class SleSymlinkRootsEntries(unittest.TestCase):
    def test_no_entry_or_tool_computes_a_root_from_an_unresolved_file(self):
        bad = []
        for path in sle_scope():
            for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if sle_ABS.search(line) and not any(path.name == name and part in line for name, part in sle_ALLOW):
                    bad.append("%s:%d" % (path.relative_to(sle_ROOT), n))
        self.assertEqual(bad, [], "resolve symlinks first: os.path.realpath(__file__)")

    def test_each_entry_script_runs_help_through_a_symlink(self):
        ran = 0
        for script in sorted(sle_BIN.glob("fleet-*")):
            if script.suffix or not script.is_file() or "fleetkit" not in script.read_text(encoding="utf-8", errors="replace"):
                print("skip %s: not an extension-less script that uses fleetkit" % script.name)
                continue
            with tempfile.TemporaryDirectory() as tmp:
                link = Path(tmp) / script.name
                link.symlink_to(script)
                run = subprocess.run([sys.executable, str(link), "--help"], cwd=tmp, env=sle_env(),
                                     capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
                out = run.stdout + run.stderr
                self.assertEqual(run.returncode, 0, "%s: %s" % (script.name, out[-800:]))
                self.assertNotIn("ImportError", out, script.name)
                self.assertNotIn("directory is missing", out, script.name)
                ran += 1
        self.assertGreater(ran, 0)


if __name__ == "__main__":
    unittest.main()
