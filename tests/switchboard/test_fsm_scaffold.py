"""The Lean scaffold under fsm/: static facts, and a real `lake build` when lake is installed."""
import re
import shutil
import subprocess
import unittest
from pathlib import Path

fsc_REPO = Path(__file__).resolve().parents[2]
fsc_FSM = fsc_REPO / "fsm"


class fsc_TestScaffold(unittest.TestCase):
    def test_files_exist(self):
        for rel in ("README.md", "lean-toolchain", "lakefile.toml", "Main.lean", "FleetKitFsm/Core.lean"):
            self.assertTrue((fsc_FSM / rel).is_file(), rel)
        self.assertTrue((fsc_REPO / "fleetkit" / "fsm" / "tables").is_dir())

    def test_toolchain_shape(self):
        lines = (fsc_FSM / "lean-toolchain").read_text().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertRegex(lines[0], r"^leanprover/lean4:v\d+\.\d+\.\d+$")

    def test_lakefile_names_lib_and_exe(self):
        text = (fsc_FSM / "lakefile.toml").read_text()
        self.assertIn('name = "FleetKitFsm"', text)
        self.assertIn('name = "fsm-export"', text)
        self.assertNotIn("[[require]]", text)

    def test_readme_is_short(self):
        self.assertLess(len((fsc_FSM / "README.md").read_text().splitlines()), 40)

    def test_lean_sources_are_plain(self):
        files = sorted(fsc_FSM.rglob("*.lean"))
        self.assertTrue(files)
        for f in files:
            text = f.read_text(encoding="utf-8")
            if not text.isascii():
                # the definitions use math symbols; only ASCII control bytes are refused
                self.assertIsNone(re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", text), f.name)
            for word in ("sorry", "native_decide", "axiom", "theorem", "lemma", "example"):
                self.assertIsNone(re.search(r"\b%s\b" % word, text), "%s in %s" % (word, f.name))

    def test_text_files_are_ascii(self):
        for rel in ("README.md", "lean-toolchain", "lakefile.toml"):
            self.assertTrue((fsc_FSM / rel).read_text().isascii(), rel)

    def test_lake_build(self):
        if shutil.which("lake") is None:
            self.skipTest("lake not installed: the fsm-proofs CI job builds this")
        r = subprocess.run(["lake", "build"], cwd=str(fsc_FSM), capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, (r.stdout + r.stderr)[-2000:])


if __name__ == "__main__":
    unittest.main()
