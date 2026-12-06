"""fleetkit.switchboard.agents_verify: parity with the pure parts of bin/switchboard/agents_verify.py (parsed with ast, never imported)."""
from __future__ import annotations

import ast
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import agents_verify as av_mine  # noqa: E402

AV_ROOT = Path(__file__).resolve().parents[2]
AV_NAMES = ("EXPECTED_AGENTS", "_RULE_LINE", "_MAP_LINE", "agent_body", "MARKER", "COMMENT_URL", "PLAN_MARK", "marked_name", "edit_one_line",
            "MERGE_REF_PR", "merge_ref_line", "REHEARSE_RULE_SENTENCES", "REHEARSE_HEADING", "REHEARSE_TABLE_HEADER", "REHEARSE_KINDS",
            "REHEARSE_MAX_PLAN_BYTES", "REHEARSE_FENCE_RE", "REHEARSE_KEY_RE", "RehearseError", "rehearse_sentences_of", "rehearse_section_of",
            "_rehearse_value", "rehearse_find_block", "rehearse_parse_plan", "rehearse_kind_of", "rehearse_reached", "rehearse_check_guards",
            "rehearse_brief", "rehearse_read_report", "rehearse_render_table")
AV_PATH = AV_ROOT / "bin" / "switchboard" / "agents_verify.py"


def av_real():
    text = AV_PATH.read_text()
    ns = {"re": re}
    found = set()
    for node in ast.parse(text).body:
        name = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        legacy = name is not None and name.startswith("_legacy_") and name[len("_legacy_"):] in AV_NAMES   # fk-t81: the bodies are kept as _legacy_<name>
        name = name[len("_legacy_"):] if legacy else name
        if name in AV_NAMES and name not in found and (legacy or not isinstance(node, ast.FunctionDef)):
            found.add(name)
            exec(compile(ast.get_source_segment(text, node), name, "exec"), ns)
            if legacy:
                ns[name] = ns["_legacy_" + name]
    assert found == set(AV_NAMES), set(AV_NAMES) - found
    return ns


def av_outcome(fn, *args):
    try:
        return ("ok", fn(*args))
    except Exception as exc:   # compared by type name and message
        return ("raise", type(exc).__name__, str(exc))


AV_PLANS = [
    "```\nrehearsal:\nbase: main\npins:\n  - file: a.py\n    old: \"x\"\n    new: y\n    why: z\nadditions:\n  - command: foo\n  - bin/x.py\n"
    "  - tests/test_a.py\ntests:\n  - TestA\n```\n",
    "```\nrehearsal:\nbase: main\n```\n", "no block", "```\nrehearsal:\npins: x\n```", "```\nrehearsal:\nbase: m\nbogus\n```",
    "```\nrehearsal:\nbase: m\npins:\n  - file: a\n```", "~~~\nrehearsal:\nbase: m\n~~~", "x" * 200001, "```\nother:\n```",
    "```\nrehearsal:\nbase: \"a\\\"b\\nc\"\nadditions:\n  - fact key: k\n  - new thing\ntests:\n  - T\n# c\n```",
]
AV_GUARDS = [
    [], [{"class": "C", "file": "f", "guards": "g", "reach": ["new command"], "one_process": True}],
    [{"class": "C", "file": "f", "guards": "g", "reach": ["new test file", "new module"], "one_process": False}],
    {}, [{"class": "C"}], [{"class": "C", "file": "f", "guards": "g", "reach": ["bad"], "one_process": True}],
    [{"class": "C", "file": "f", "guards": "g", "reach": [], "one_process": 1}], ["x"],
]
AV_REPORTS = [
    "", "branch: b\nfile | line | old text | the test that failed or the line that must change\n|---|---|---|---|\na | 1 | x | y\n",
    "branch: b\n", "File | Line | Old Text | The test that failed or the line that must change\na | 1 | x\n",
    "x\nfile | line | old text | the test that failed or the line that must change\n", "branch: b\nbranch: c\nfile | line | old text | the test that failed or the line that must change\n| a | b | c | d |",
]
AV_TEXTS = ["", "a\n---\nbody", "---\nfront\n---\nbody\n---\nmore", "plain", " a  b \n c ", None, 5,
            "x <!-- fleet-switchboard:from=lane-1 --> y", "<!--fleet-switchboard:from=" + "a" * 65 + "-->", "## Rehearse before approval\nbody\n## Next\nz",
            "# Rehearse before approval\n", "### Other\nq"]


class TestFleetkitAgentsVerifyParity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real = av_real()

    def same(self, name, *args):
        self.assertEqual(av_outcome(self.real[name], *args), av_outcome(getattr(av_mine, name), *args), (name, args))

    def test_constants(self):
        for name in AV_NAMES:
            a, b = self.real[name], getattr(av_mine, name)
            if isinstance(a, re.Pattern):
                self.assertEqual((a.pattern, a.flags), (b.pattern, b.flags), name)
            elif not callable(a):
                self.assertEqual(a, b, name)

    def test_text_functions(self):
        for text in AV_TEXTS:
            for name in ("agent_body", "marked_name", "edit_one_line", "rehearse_sentences_of", "rehearse_section_of", "rehearse_find_block"):
                if isinstance(text, str) or name in ("marked_name", "edit_one_line"):
                    self.same(name, text)
        self.same("edit_one_line", "a b c" * 100, 7)
        self.same("rehearse_section_of", "## H\nb", "H")
        self.same("rehearse_sentences_of", " ".join(av_mine.REHEARSE_RULE_SENTENCES[::-1]))

    def test_plans_and_briefs(self):
        for plan in AV_PLANS:
            self.same("rehearse_find_block", plan)
            self.same("rehearse_parse_plan", plan)
            for guards in AV_GUARDS:
                self.same("rehearse_brief", plan, guards)

    def test_guards_and_kinds(self):
        for guards in AV_GUARDS:
            self.same("rehearse_check_guards", guards)
            for adds in ([], ["command: x"], ["bin/a.py", "tests/test_a.py"], ["nothing"]):
                if isinstance(guards, list) and all(isinstance(g, dict) for g in guards):
                    self.same("rehearse_reached", guards, adds)
        for add in ("command: x", "Fact Key = k", "test class:T", "bin/a.py", "tests/x/test_a.py", "test/test_b.py", "docs/a.md", " bin/z.py "):
            self.same("rehearse_kind_of", add)

    def test_reports_and_tables(self):
        for text in AV_REPORTS:
            self.same("rehearse_read_report", text)
        self.same("rehearse_render_table", [("a", "1", "x", "y"), ("b", "2", "z", "w")])
        self.same("rehearse_render_table", [])

    def test_merge_ref_line(self):
        head = "a" * 40
        for parents in ([head], ["b" * 40, head]):
            for word in ("stale", "behind"):
                self.same("merge_ref_line", "main", parents, head, word)

    def test_patterns(self):
        for text in ("https://github.com/acme-org/widget-service/pull/12", "acme/api#2", "7", "0", "acme/api#", "https://github.com/a/b/issues/3"):
            self.assertEqual(bool(self.real["MERGE_REF_PR"].match(text)), bool(av_mine.MERGE_REF_PR.match(text)), text)
        for text in ("https://github.com/acme/api/pull/3#issuecomment-9", "https://github.com/acme/api/issues/3#issuecomment-x"):
            self.assertEqual(bool(self.real["COMMENT_URL"].match(text)), bool(av_mine.COMMENT_URL.match(text)), text)
        for line in ('  - {action: "a", resource: "b", effect: allow}', "  edit: allow # c", "  bash: ask", "  - junk"):
            for pat in ("_RULE_LINE", "_MAP_LINE"):
                got = self.real[pat].match(line)
                mine = getattr(av_mine, pat).match(line)
                self.assertEqual(got and got.groups(), mine and mine.groups())


class TestFleetkitAgentsVerifyHygiene(unittest.TestCase):
    def test_imports_stay_in_the_stdlib(self):
        tree = ast.parse(Path(av_mine.__file__).read_text())
        mods = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                mods.add((node.module or "").split(".")[0])
        self.assertLessEqual(mods, {"__future__", "re", "fleetkit"})


if __name__ == "__main__":
    unittest.main()
