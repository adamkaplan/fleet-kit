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


    def test_theme_keys_are_real(self):
        self.assertNotRegex(self.js, r"theme\(\)\s*\.text\b")
        self.assertNotRegex(self.js, r"\{[^}]*\btext\b[^}]*\}\s*=\s*theme\(\)")

    def test_theme_keys_are_in_the_real_set(self):
        real = {"foreground", "muted", "dim", "accent", "surface", "background",
                "border", "working", "blocked", "done", "idle"}
        used = set(re.findall(r"theme\(\)\s*\.(\w+)", self.js))
        self.assertTrue(used)
        self.assertLessEqual(used, real)
        self.assertNotRegex(self.js, r"theme\(\)\s*\[")

    def test_no_raw_colour_names(self):
        for word in ("danger", "transparent"):
            self.assertNotRegex(self.js, r"['\"]%s['\"]" % word)

    def test_read_is_awaited_inside_spawn(self):
        self.assertRegex(self.js, r"cx\.spawn\(async")
        self.assertRegex(self.js, r"await\s+readTextFile")
        self.assertEqual(len(re.findall(r"readTextFile\(", self.js)), len(re.findall(r"await\s+readTextFile\(", self.js)))

    def test_callbacks_notify_with_their_own_cx(self):
        for name in ("on_hover", "on_click"):
            hits = re.findall(r"\.%s\(\s*\(([^)]*)\)\s*=>\s*(\{[^\n]*\}|[^\n]*)" % name, self.js)
            self.assertTrue(hits, name)
            for params, body in hits:
                self.assertIn("cx", [p.strip() for p in params.split(",")], name)
                self.assertRegex(body, r"\bcx\.notify\(\)")
        self.assertNotIn("this.cx", self.js)

    def _fn(self, name):
        m = re.search(r"^function %s\(.*?^}" % name, self.js, re.M | re.S)
        self.assertTrue(m, name)
        return m.group(0)

    def test_band_padding_panels_and_sizes(self):
        # each size lives in the function that draws that element
        self.assertRegex(self._fn("caretakerStrip"), r"panel\('CARETAKERS'[\s\S]*\)\.w\(250\);")
        self.assertRegex(self._fn("caretakerRow"), r"\.w\(116\)")
        self.assertRegex(self._fn("tileGrid"), r"panel\('WORK'[\s\S]*\)\.flex_1\(\);")
        self.assertRegex(self._fn("velocityPanel"), r"panel\('VELOCITY'[\s\S]*\)\.w\(230\);")
        self.assertRegex(self.js, r"render\(_cx\)[\s\S]*size_full\(\)\.pt\(26\)\.px\(12\)\.pb\(10\)")
        self.assertRegex(self._fn("tileBox"), r"w\(20\)\.h\(20\)\.rounded\(5\)[\s\S]*\.border\(2\)\.border_color\(t\.border")
        self.assertRegex(self._fn("panel"), r"bg\(theme\(\)\.surface\)\.border\(1\)\.border_color\(theme\(\)\.border\)\.rounded\(8\)")

    def test_hud_write_runs_before_the_read_inside_spawn(self):
        spawn = self.js.index("cx.spawn(async")
        ex = self.js.index("exec('fleet-switchboard', ['hud', '--write'])")
        self.assertRegex(self.js[ex - 10:ex], r"await\s+$")
        self.assertLess(spawn, ex)
        self.assertLess(ex, self.js.index("await readTextFile"))
        self.assertRegex(self.js[spawn:ex], r"try\s*\{\s*await\s+$")


if __name__ == "__main__":
    unittest.main()
