"""The fleet-hud herdr layout and mod: structure only. No project imports."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "herdr" / "layouts" / "fleet-hud"
MOD = ROOT / "mods" / "fleet-hud"
TYPES = {"split", "block"}


def walk(node):
    yield node
    for c in node.get("children", []):
        yield from walk(c)


class TestFleetHudLayout(unittest.TestCase):
    def setUp(self):
        self.layout = json.loads((ROOT / "fleet-hud.json").read_text())
        self.nodes = list(walk(self.layout["root"]))

    def test_ids_are_unique_and_types_valid(self):
        ids = [n["id"] for n in self.nodes]
        self.assertEqual(len(ids), len(set(ids)))
        for n in self.nodes:
            self.assertIn(n["type"], TYPES)

    def test_every_mod_folder_has_its_manifest(self):
        for n in self.nodes:
            m = n.get("content", {}).get("mod")
            if m:
                self.assertTrue((ROOT / "mods" / m / "manifest.json").is_file(), m)

    def test_sizes_band_and_terminal(self):
        blocks = {n["id"]: n["size"] for n in self.nodes if n["type"] == "block"}
        for s in blocks.values():
            self.assertEqual(len(s), 1)
            self.assertTrue(set(s) <= {"px", "weight"})
        self.assertTrue(150 <= blocks["hud-band"]["px"] <= 170)
        self.assertGreater(blocks["primary-terminal"]["weight"], 50)

    def test_no_state_words_as_label_text(self):
        for f in MOD.glob("*.js"):
            for lit in re.findall(r'"([^"\n]*)"', f.read_text()):
                self.assertNotRegex(lit, r"(?i)\b(active|quiet)\b", f.name)

    def test_js_braces_balanced_and_files_short(self):
        for f in MOD.glob("*.js"):
            t = f.read_text()
            for a, b in ("{}", "()", "[]"):
                self.assertEqual(t.count(a), t.count(b), f.name)
            self.assertLess(len(t.splitlines()), 300)

    def test_readme_has_each_install_step(self):
        t = (ROOT / "README.md").read_text()
        for s in ("layouts/", "mods/", "hud --write", "ctrl-shift-l", "Decisions", "ctrl-alt-shift-escape", "herdr-app check"):
            self.assertIn(s, t)


if __name__ == "__main__":
    unittest.main()
