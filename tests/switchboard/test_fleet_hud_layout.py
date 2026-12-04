"""The fleet-hud herdr layout and mod: structure only. No project imports."""
import json
import shutil
import subprocess
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "herdr" / "layouts" / "fleet-hud"
MOD = ROOT / "mods" / "fleet-hud"
TYPES = {"row", "column", "block"}
# Mods that ship with herdr-app, not mod folders of this repo. This test cannot
# prove herdr-app ships them; `herdr-app check` does that.
SHIPPED_MODS = ('tabs',)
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
        self.assertTrue(206 <= band["size"]["px"] <= 226)
        self.assertEqual(band["content"]["mod"], "fleet-hud")
        self.assertEqual(by["main"]["content"]["tab"], "active")

    def test_every_mod_exists_or_ships_with_herdr(self):
        mods = [n["content"]["mod"] for n in self.nodes if "mod" in n.get("content", {})]
        self.assertIn("fleet-hud", mods)
        for m in mods:
            if m not in SHIPPED_MODS:
                self.assertTrue((ROOT / "mods" / m / "mod.json").exists(), m)

    def test_tabs_block_sits_between_band_and_main(self):
        tabs = [n for n in self.nodes if n["id"] == "tabs"]
        self.assertEqual(len(tabs), 1)
        self.assertEqual(tabs[0]["size"]["px"], 30)
        self.assertEqual(tabs[0]["content"]["mod"], "tabs")
        order = [c["id"] for c in self.layout["children"]]
        self.assertEqual(order, ["hud-band", "tabs", "main"])

    def test_only_the_terminal_block_is_unsized(self):
        main = next(n for n in self.nodes if n["id"] == "main")
        self.assertEqual(main["content"]["tab"], "active")
        self.assertNotIn("px", main.get("size", {}))
        for n in self.nodes:
            if n is not main and n["type"] == "block":
                self.assertIn("px", n["size"])

    def test_mod_json_replaces_manifest(self):
        self.assertEqual(json.loads((MOD / "mod.json").read_text()), {"place": "none", "size": 216})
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
        used |= set(re.findall(r"\bt\.(\w+)", self._fn("caretakerRow")))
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
        self.assertRegex(self._fn("caretakerStrip"), r"panel\('CARETAKERS'[\s\S]*\)\.w\(364\);")
        self.assertRegex(self._fn("caretakerRow"), r"\.w\(166\)")
        self.assertRegex(self._fn("tileGrid"), r"panel\('WORK'[\s\S]*\)\.flex_1\(\);")
        self.assertRegex(self._fn("velocityPanel"), r"panel\('VELOCITY'[\s\S]*\)\.w\(320\);")
        self.assertRegex(self.js, r"render\(_cx\)[\s\S]*size_full\(\)\.pt\(26\)\.px\(12\)\.pb\(10\)")
        self.assertRegex(self._fn("tileBox"), r"w\(16\)\.h\(16\)\.rounded\(4\)[\s\S]*\.border\(2\)\.border_color\(t\.border")
        self.assertRegex(self._fn("panel"), r"bg\(theme\(\)\.surface\)\.border\(1\)\.border_color\(theme\(\)\.border\)\.rounded\(8\)")

    def test_hud_write_runs_before_the_read_inside_spawn(self):
        spawn = self.js.index("cx.spawn(async")
        ex = self.js.index("exec('fleet-switchboard', ['hud', '--write'])")
        self.assertRegex(self.js[ex - 10:ex], r"await\s+$")
        self.assertLess(spawn, ex)
        self.assertLess(ex, self.js.index("await readTextFile"))
        self.assertRegex(self.js[spawn:ex], r"try\s*\{\s*await\s+$")

    def test_band_height_matches_in_both_files(self):
        band = next(n for n in self.nodes if n["id"] == "hud-band")["size"]["px"]
        self.assertEqual(band, json.loads((MOD / "mod.json").read_text())["size"])
        self.assertEqual(band, 216)

    def test_proportions_and_typography(self):
        for s in ("w(364)", "w(166)", "w(320)", "w(12).h(12)", "w(16).h(16).rounded(4)"):
            self.assertIn(s, self.js)
        self.assertIn("text(c.name || '', FS.primary,", self.js)
        self.assertIn("text(label, FS.primary,", self.js)  # text() applies text_size(size)
        self.assertIn("fmt_pct", self.js)
        self.assertIn("fmt_money", self.js)
        for name in ("fmt_pct", "fmt_money"):
            self.assertIn("'—'", self._fn(name))

    def test_font_scale_constants(self):
        m = re.search(r"const FS = \{([^}]*)\}", self.js)
        self.assertTrue(m)
        sizes = dict((k, int(v)) for k, v in re.findall(r"(\w+):\s*(\d+)", m.group(1)))
        self.assertGreaterEqual(sizes["primary"], 13)
        self.assertGreaterEqual(sizes["title"], 13)
        self.assertIn(sizes["secondary"], (11, 12))
        self.assertIn(sizes["label"], (11, 12))
        self.assertNotRegex(self.js, r"text_size\(\s*\d+")
        # no text(...) call passes a bare numeric size either
        self.assertNotRegex(self.js, r"text\([^\n]*,\s*\d+\s*,\s*theme\(\)")

    def test_live_findings_tab(self):
        self.assertNotIn("no findings loaded", self.js)
        for s in ("loading findings", "findings unavailable", "(clipped)", "this.findings = {}"):
            self.assertIn(s, self.js)
        fn = self._fn_method("loadTab")
        self.assertIn("exec('fleet-switchboard', ['floor', kind, id])", fn)
        self.assertLess(fn.index("cx.spawn(async"), fn.index("exec("))
        self.assertRegex(fn, r"if \(checking\(\)\) return;")
        self.assertIn("try {", fn)
        self.assertIn("catch (e)", fn)
        self.assertIn("cache[id]", fn)
        spawn = self.js.index("cx.spawn(async")
        self.assertRegex(self.js[spawn:], r"await readTextFile")

    def test_console_tab_and_exit_reason(self):
        for s in ("loading console", "console unavailable", "this.consoles = {}"):
            self.assertIn(s, self.js)
        self.assertNotIn("exit reason: none", self.js)
        fn = self._fn_method("loadTab")
        self.assertLess(fn.index("if (checking()) return;"), fn.index("cx.spawn(async"))
        self.assertLess(fn.index("cx.spawn(async"), fn.index("exec('fleet-switchboard', ['floor', kind, id])"))
        self.assertIn("this.loadTab('findings'", self.js)
        self.assertIn("this.loadTab(name", self.js)
        self.assertNotIn("loadFindings", self.js)

    def test_tab_state_and_exit_reason_evaluate(self):
        node = shutil.which("node")
        if not node:
            self.fail("node is required to evaluate the tab helpers")
        code = (self._fn("tabState") + self._fn("reasonFromFindings") + "\n" + """
const v = {findings: {a: 'f'}, consoles: {a: 'c'}};
const long = 'x reason=' + 'y'.repeat(200);
console.log(JSON.stringify([tabState(v, 'console', 'a'), tabState(v, 'findings', 'a'), tabState({}, 'console', 'a'),
  reasonFromFindings('ok\\n  FAILED: boom'), reasonFromFindings(long).length, reasonFromFindings('findings unavailable (x reason=1)'),
  reasonFromFindings('loading'), reasonFromFindings('nothing here'), reasonFromFindings(undefined)]));""")
        out = subprocess.run([node, "-e", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(json.loads(out.stdout), ["c", "f", None, "FAILED: boom", 100, None, None, None, None])

    def _fn_method(self, name):
        m = re.search(r"^  %s\(.*?^  }" % name, self.js, re.M | re.S)
        self.assertTrue(m, name)
        return m.group(0)

    def test_format_helpers_evaluate(self):
        node = shutil.which("node")
        if not node:
            self.fail("node is required to evaluate the format helpers")
        src = "\n".join(self._fn(n) for n in ("fmt_pct", "fmt_count", "fmt_money"))
        code = src + "\nconsole.log(JSON.stringify([fmt_pct(0.6666666666666666), fmt_pct(null), fmt_pct(NaN), fmt_pct(42.4), fmt_money(null, null), fmt_money(12, 50), fmt_money(12.4, null), fmt_count(null), fmt_count(3)]));"
        out = subprocess.run([node, "-e", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(json.loads(out.stdout), ["67%", "—", "—", "42%", "—", "$12 / $50", "$12", "—", "3"])

    def test_hover_preview_and_cross_highlight(self):
        self.assertIn("function task_name", self.js)
        self.assertIn("Click to inspect", self.js)
        hl = self._fn("caretakerRow")
        for part in ("rounded(4)", "border(1)", "accent"):
            self.assertIn(part, hl)
        self.assertIn("hoveredTile", self._fn("caretakerStrip"))
        self.assertEqual(len(re.findall(r"ses_", self.js)), 1)
        self.assertIn("ses_", self._fn("task_name"))

    def test_caretaker_hover_filters_the_work_grid(self):
        for part in ("hoveredCaretakerId", "visibleTiles", "WORK \u00b7 "):
            self.assertIn(part, self.js)
        row = self._fn("caretakerRow")
        m = re.search(r"\.on_hover\(\(on, cx\) => \{(.*?)\}\)", row, re.S)
        self.assertIsNotNone(m)
        self.assertIn("cx.notify()", m.group(1))
        self.assertRegex(m.group(1), r"hoveredCaretakerId === c\.name \? null : view\.hoveredCaretakerId")
        self.assertRegex(self._fn("tileGrid"), r"h_flex\(\)\.flex_1\(\)\.min_h\(0\)")
        self.assertIn("legend(tiles)", self._fn("tileGrid"))
        self.assertIn("visibleTiles(", self._fn("tileGrid"))

    def test_visible_tiles_evaluates(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        code = self._fn("workOf") + self._fn("hoveredCaretaker") + self._fn("visibleTiles") + (
            "\nconst T=[{id:1,owner:'a'},{id:2,owner:'b'},{id:3,owner:'a'}],C=[{name:'a'},{name:'b'}];"
            "const ids=(x)=>x.map((t)=>t.id);"
            "console.log(JSON.stringify([ids(visibleTiles(T,C,null)),ids(visibleTiles(T,C,'a')),ids(visibleTiles(T,C,'zzz'))]));")
        out = subprocess.run([node, "-e", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(json.loads(out.stdout), [[1, 2, 3], [1, 3], [1, 2, 3]])

    def test_caretaker_row_box_is_constant(self):
        row = self._fn("caretakerRow")
        for call in (".border(1)", ".rounded(4)", ".px(6)", ".py(2)", ".gap(6)"):
            self.assertIn(call, row)
            self.assertNotRegex(row, r"(highlighted\s*\?|when\()[^\n]*" + re.escape(call))
        self.assertRegex(row, r"\.border_color\(highlighted \? \w+ : t\.surface\)")
        self.assertRegex(row, r"\.bg\(highlighted \? t\.background : t\.surface\)")
        self.assertNotIn("if (", row)

    def test_task_name_evaluates(self):
        node = shutil.which("node")
        if not node:
            self.fail("node is required to evaluate task_name")
        code = self._fn("task_name") + "\nconsole.log(JSON.stringify([task_name('ses_fk34hudlayoutv2_1796155305211_0'), task_name('fk-34-hud-layout-v2')]));"
        out = subprocess.run([node, "-e", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(json.loads(out.stdout), ["fk34hudlayoutv2", "fk-34-hud-layout-v2"])

    def test_owner_is_matched_by_name_not_colour(self):
        node = shutil.which("node")
        if not node:
            self.fail("node is required to evaluate ownerOf")
        code = self._fn("ownerOf") + "\nconsole.log(JSON.stringify([ownerOf({owner:'b',border:'#1'},[{name:'a',accent:'#1'},{name:'b',accent:'#1'}]).name, ownerOf({border:'#1'},[{name:'a',accent:'#1'}]), ownerOf(null,[])]));"
        out = subprocess.run([node, "-e", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(json.loads(out.stdout), ["b", None, None])

    def test_hover_card_cannot_widen_the_work_card(self):
        self.assertIn("function truncate(", self.js)
        card = self._fn("previewCard")
        self.assertIn("min_w(0)", self._fn("text"))
        self.assertIn("overflow_hidden()", self._fn("text"))
        self.assertRegex(card, r"return v_flex\(\)\.min_w\(0\)\.overflow_hidden\(\)")
        for row in re.findall(r"^.*\.flex_1\(\).*$", card, re.M):
            self.assertIn(".min_w(0).overflow_hidden()", row, row)
        work = self._fn("tileGrid")
        self.assertRegex(work, r"panel\('WORK'.*min_w\(0\)")
        self.assertIn("overflow_hidden()", work)
        self.assertRegex(work, r"hover-slot'\)\.h\(\w+\)\.min_h\(")

    def test_hover_card_truncates_exit_reason(self):
        card = self._fn("previewCard")
        self.assertRegex(card, r"truncate\(t\.exit_reason")
        self.assertNotRegex(card, r"[^(]t\.exit_reason")

    def test_truncate_evaluates(self):
        node = shutil.which("node")
        if not node:
            self.fail("node is required to evaluate truncate")
        code = self._fn("truncate") + "\nconst a=truncate('x'.repeat(300)),b=truncate('y'.repeat(72)),c=truncate('z'.repeat(73));console.log(JSON.stringify([a.length<=72&&a.endsWith('\u2026'),b==='y'.repeat(72),c.length===72&&c.endsWith('\u2026'),truncate(''),truncate(null)]));"
        out = subprocess.run([node, "-e", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(json.loads(out.stdout), [True, True, True, "", ""])

    def test_attempt_grouping_ui(self):
        for word in ("prior_attempts", "attempt", "prior failed", "back to latest", "selectedPrimaryId"):
            self.assertIn(word, self.js)
        pips = self._fn("attemptPips")
        self.assertRegex(pips, r"th\.dim|t\.dim")
        self.assertNotRegex(pips, r"#[0-9a-fA-F]{6}|blocked|crimson")
        self.assertNotRegex(pips, r"fill")
        self.assertRegex(self._fn("tileCell"), r"\.h\(")
        self.assertRegex(self._fn("tileCell"), r"\.min_h\(")

    def test_attempt_label_evaluates(self):
        node = shutil.which("node")
        if not node:
            self.fail("node is required to evaluate attemptLabel")
        code = self._fn("attemptLabel") + (
            "\nconsole.log(JSON.stringify([attemptLabel({attempt:1,prior_attempts:[]}),"
            "attemptLabel({attempt:3,prior_attempts:[{status:'stuck'},{status:'failed'}]})]));")
        out = subprocess.run([node, "-e", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(json.loads(out.stdout), ["attempt 1", "attempt 3 \u00b7 2 prior failed"])

    def test_attempt_pips_evaluate(self):
        node = shutil.which("node")
        if not node:
            self.fail("node is required to evaluate attemptPips")
        stub = (
            "const PIP_ROW_H=5,MAX_PIPS=3,FS={label:1};const theme=()=>({muted:'M',dim:'D'});"
            "const div=()=>{const o={kids:[],bgs:[]};const P=new Proxy(o,{get:(t,p)=>p in t?t[p]:(...a)=>{"
            "if(p==='child')t.kids.push(a[0]);if(p==='children')t.kids.push(...a[0]);if(p==='bg')t.bgs.push(a[0]);return P;}});return P;};"
            "const h_flex=div;const text=(s)=>({txt:s});"
        )
        code = stub + self._fn("attemptPips") + (
            "\nconst r=(n,st)=>attemptPips({prior_attempts:Array.from({length:n},()=>({status:st}))});"
            "const a=r(0,'stuck'),b=r(2,'stuck'),c=r(5,'failed');"
            "console.log(JSON.stringify([a.kids.length,b.kids.length,b.kids.every(k=>k.bgs[0]==='M'||k.bgs[0]==='D'),"
            "c.kids.length,c.kids[3].txt]));"
        )
        out = subprocess.run([node, "-e", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(json.loads(out.stdout), [0, 2, True, 4, "+2"])


    def _charter_block(self):
        m = re.search(r"// charter:begin\n(.*?)// charter:end", self.js, re.S)
        self.assertTrue(m, "charter:begin / charter:end markers")
        return m.group(1)

    def test_caretaker_inspector_is_wired(self):
        for word in ("selectedCaretakerId", "caretakerTab", "loadCharter", "parseCharter", "'charter'", "'work'",
                     "no charter issue linked", "charter unavailable"):
            self.assertIn(word, self.js, word)
        self.assertRegex(self._fn("backButton"), r"\[<- Grid\]")
        self.assertIn("backButton", self._fn("caretakerInspector"))
        self.assertIn("keySquare", self._fn("caretakerInspector"))
        row = self._fn("caretakerRow")
        click = re.search(r"\.on_click\(\(_e, cx\) => (\{[^\n]*\})", row)
        self.assertTrue(click, "the Caretaker row is clickable")
        self.assertRegex(click.group(1), r"selectedCaretakerId = c\.name")
        self.assertRegex(click.group(1), r"selectedTileId = null")

    def test_charter_issue_is_fetched_lazily_inside_spawn(self):
        method = self._fn_method("loadCharter")
        self.assertRegex(method, r"if \(checking\(\)\) return;")
        self.assertLess(method.index("checking()"), method.index("cx.spawn(async"))
        spawn = method[method.index("cx.spawn(async"):]
        self.assertRegex(spawn, r"await exec\('gh', \['issue', 'view', String\(c\.issue\), '--repo', c\.repo, '--json', 'title,body,url'\]\)")
        self.assertIn("!c.issue || !c.repo", method)

    def test_charter_parser_is_structurally_sound(self):
        block = self._charter_block()
        for name in ("parseCharter", "sections", "bullets", "clean", "firstParagraph"):
            self.assertRegex(block, r"(?m)^function %s\(" % name, name)
        self.assertNotRegex(block, r"\bimport\b")
        parse = re.search(r"^function parseCharter\(.*?^}", block, re.M | re.S).group(0)
        self.assertIn("try {", parse)
        self.assertIn("catch", parse)
        self.assertIn("typeof body !== 'string'", parse)

    def test_charter_parser_matches_the_fixtures(self):
        node = shutil.which("node")
        if not node:
            self.fail("node is required to evaluate parseCharter")
        cases = json.loads((Path(__file__).parent / "fixtures" / "charter_cases.json").read_text())
        self.assertTrue(cases)
        code = self._charter_block() + "\nconst c = JSON.parse(process.argv[1]);\nconsole.log(JSON.stringify(c.map((x) => parseCharter(x.body))));"
        out = subprocess.run([node, "-e", code, json.dumps(cases)], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr[:300])
        for case, got in zip(cases, json.loads(out.stdout)):
            self.assertEqual(got, case["expected"], case["name"])
        for junk in ("null", "undefined", "42", "{}"):
            out = subprocess.run([node, "-e", self._charter_block() + "\nconsole.log(JSON.stringify(parseCharter(%s)))" % junk],
                                 capture_output=True, text=True, timeout=30)
            self.assertEqual(json.loads(out.stdout), {"purpose": "", "success": [], "asks": [], "titleHint": ""}, junk)


    def test_swarm_panel_structure(self):
        card = self._fn("swarmCard")
        self.assertIn("hud.swarm", card)
        self.assertIn("SWARM", self._fn("swarmLines"))
        self.assertRegex(card, r"\.w\(280\)")
        lines = self._fn("swarmLines")
        for piece in ("exec ", "coord ", "cache hit "):
            self.assertIn(piece, lines)
        self.assertRegex(self._fn("dashboard"), r"if \((data|hud)\.swarm\)[^\n]*swarmCard")
        self.assertRegex(self._fn("tileGrid"), r"\.min_w\(0\)\.overflow_hidden\(\)\.flex_1\(\)")
        for bad in ("blocked", "crimson", "red"):
            self.assertNotRegex(card + lines, r"\b%s\b" % bad)
        self.assertIn("min_w(0).overflow_hidden()", card + self._fn("text"))
        self.assertNotIn("hover", card)

    def test_swarm_lines_evaluate(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        src = "\n".join(self._fn(n) for n in ("truncate", "fmt_pct", "swarmLines"))
        swarm = {"project": "widget-api", "seats": [{"id": "seat-%d" % i, "role": "scout"} for i in range(10)],
                 "board": [{"kind": "obs", "text": "t%d" % i} for i in range(8)],
                 "cost": {"execution_cost": 3, "coordination_cost": 1, "coordination_share": 0.25, "cache_hit_ratio": None}}
        code = src + "\nconst s = %s;\nconsole.log(JSON.stringify([swarmLines(s), swarmLines(null), swarmLines({...s, cost: null})]));" % json.dumps(swarm)
        out = subprocess.run([node, "-e", code], capture_output=True, text=True, timeout=30)
        full, none, nocost = json.loads(out.stdout)
        self.assertEqual((len(full["seats"]), full["more"], len(full["board"])), (2, 8, 3))
        self.assertEqual(full["title"], "SWARM \u00b7 widget-api")
        self.assertEqual(full["cost"], ["exec 3 \u00b7 coord 1 (25%)", "cache hit \u2014"])
        self.assertIsNone(none)
        self.assertEqual(nocost["cost"], [])


if __name__ == "__main__":
    unittest.main()
