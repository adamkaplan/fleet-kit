"""The fleet-hud herdr layout and mod: structure only. No project imports."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "herdr" / "layouts" / "fleet-hud"
MOD = ROOT / "mods" / "fleet-hud"
TYPES = {"row", "column", "block"}
BANNED = ("require(", "document.", "window.", "setInterval", "innerHTML", "<div", "style=", ".css", "process.", "fs.")


def walk(node):
    yield node
    for c in node.get("children", []):
        yield from walk(c)


class TestFleetHudLayout(unittest.TestCase):
    def setUp(self):
        self.layout = json.loads((ROOT / "fleet-hud.json").read_text())
        self.nodes = list(walk(self.layout))
        self.js = (MOD / "main.js").read_text()

    def test_layout_is_the_root_node(self):
        self.assertEqual(self.layout["id"], "root")
        self.assertEqual(self.layout["type"], "column")
        self.assertNotIn("root", self.layout)
        self.assertNotIn("name", self.layout)

    def test_ids_are_unique_and_types_valid(self):
        ids = [n["id"] for n in self.nodes]
        self.assertEqual(len(ids), len(set(ids)))
        for n in self.nodes:
            self.assertIn(n["type"], TYPES)

    def test_band_and_main_blocks(self):
        by = {n["id"]: n for n in self.nodes}
        band = by["hud-band"]
        self.assertTrue(150 <= band["size"]["px"] <= 170)
        self.assertEqual(band["content"]["mod"], "fleet-hud")
        self.assertEqual(by["main"]["content"]["tab"], "active")

    def test_mod_json_replaces_manifest(self):
        self.assertEqual(json.loads((MOD / "mod.json").read_text()), {"place": "none", "size": 160})
        self.assertFalse((MOD / "manifest.json").exists())

    def test_imports_and_default_class(self):
        mods = re.findall(r"^import\s.*?from\s+'([^']+)';", self.js, re.M)
        self.assertEqual(sorted(mods), ["gpui-base", "gpui-kit", "herdr"])
        self.assertRegex(self.js, r"export default class \w+ extends View")

    def test_checking_guards_the_timer(self):
        self.assertLess(self.js.index("checking()"), self.js.index("cx.timer.every"))

    def test_no_web_or_node_apis(self):
        for b in BANNED:
            self.assertNotIn(b, self.js)
        self.assertIsNone(re.search(r"^await ", self.js, re.M))

    def test_no_state_words_as_label_text(self):
        for lit in re.findall(r"'([^'\n]*)'", self.js):
            self.assertNotRegex(lit, r"(?i)\b(active|quiet)\b")

    def test_js_braces_balanced(self):
        for a, b in ("{}", "()", "[]"):
            self.assertEqual(self.js.count(a), self.js.count(b))

    def test_readme_has_each_install_step(self):
        t = (ROOT / "README.md").read_text()
        for s in ("layouts/", "mods/", "hud --write", "ctrl-shift-l", "ctrl-alt-shift-escape", "herdr-app check"):
            self.assertIn(s, t)


if __name__ == "__main__":
    unittest.main()
