"""fleetkit.switchboard.agents_verify: parity with the pure parts of bin/switchboard/agents_verify.py (parsed with ast, never imported)."""
from __future__ import annotations

import ast
import hashlib
import json
import os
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
AV_GOLDEN = AV_ROOT / "tests" / "switchboard" / "golden" / "agents_verify.json"   # generated from the legacy bodies before they were deleted (Phase 3)


def av_real():
    """The constants of the bin part (parsed with ast, never imported): the legacy bodies are gone, the golden fixture holds their answers."""
    text = AV_PATH.read_text()
    ns = {"re": re}
    found = set()
    for node in ast.parse(text).body:
        name = (node.name if isinstance(node, ast.ClassDef) else
                node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name in AV_NAMES and name not in found:
            found.add(name)
            exec(compile(ast.get_source_segment(text, node), name, "exec"), ns)
    wrappers = set(AV_NAMES) - found
    assert all(callable(getattr(av_mine, n)) for n in wrappers), wrappers
    assert all(n[0].islower() or n[0] == "_" for n in wrappers), wrappers
    return ns


def av_pub():
    """The bin part's public functions (the fleetkit-backed wrappers), run on their own from the part's source."""
    text = AV_PATH.read_text()
    ns = {"re": re, "os": os, "__file__": str(AV_PATH), "__name__": "av_part_under_test"}
    for node in ast.parse(text).body:
        name = getattr(node, "name", None) or (node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.Assign)) and name and (
                name in AV_NAMES or name.startswith(("_fleetkit", "_via_fleetkit", "_FLEETKIT_", "REHEARSE_"))):
            exec(compile(ast.get_source_segment(text, node), name, "exec"), ns)
    return type("AvPart", (), ns)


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


def av_cases():
    """Every (function name, args) the golden fixture answers; the same list generates and checks it."""
    cases = []
    for text in AV_TEXTS:
        for name in ("agent_body", "marked_name", "edit_one_line", "rehearse_sentences_of", "rehearse_section_of", "rehearse_find_block"):
            if isinstance(text, str) or name in ("marked_name", "edit_one_line"):
                cases.append((name, [text]))
    cases.append(("edit_one_line", ["a b c" * 100, 7]))
    cases.append(("rehearse_section_of", ["## H\nb", "H"]))
    cases.append(("rehearse_sentences_of", [" ".join(av_mine.REHEARSE_RULE_SENTENCES[::-1])]))
    for plan in AV_PLANS:
        cases.append(("rehearse_find_block", [plan]))
        cases.append(("rehearse_parse_plan", [plan]))
        for guards in AV_GUARDS:
            cases.append(("rehearse_brief", [plan, guards]))
    for guards in AV_GUARDS:
        cases.append(("rehearse_check_guards", [guards]))
        for adds in ([], ["command: x"], ["bin/a.py", "tests/test_a.py"], ["nothing"]):
            if isinstance(guards, list) and all(isinstance(g, dict) for g in guards):
                cases.append(("rehearse_reached", [guards, adds]))
    for add in ("command: x", "Fact Key = k", "test class:T", "bin/a.py", "tests/x/test_a.py", "test/test_b.py", "docs/a.md", " bin/z.py "):
        cases.append(("rehearse_kind_of", [add]))
    for text in AV_REPORTS:
        cases.append(("rehearse_read_report", [text]))
    cases.append(("rehearse_render_table", [[("a", "1", "x", "y"), ("b", "2", "z", "w")]]))
    cases.append(("rehearse_render_table", [[]]))
    head = "a" * 40
    for parents in ([head], ["b" * 40, head]):
        for word in ("stale", "behind"):
            cases.append(("merge_ref_line", ["main", parents, head, word]))
    return cases


def av_key(name, args):
    return name + ":" + hashlib.sha256(json.dumps(args, sort_keys=True, default=sorted).encode()).hexdigest()[:16]   # the long inputs stay out of the fixture


def av_norm(outcome):
    return json.loads(json.dumps(outcome, default=sorted))


class TestFleetkitAgentsVerifyParity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real = av_real()
        cls.golden = json.loads(AV_GOLDEN.read_text())

    def test_constants(self):
        for name in AV_NAMES:
            if name not in self.real:   # a function: its answers are in the golden fixture
                continue
            a, b = self.real[name], getattr(av_mine, name)
            if isinstance(a, re.Pattern):
                self.assertEqual((a.pattern, a.flags), (b.pattern, b.flags), name)
            elif not callable(a):
                self.assertEqual(a, b, name)

    def test_the_golden_fixture_covers_every_case(self):
        self.assertEqual(sorted(self.golden), sorted({av_key(n, a) for n, a in av_cases()}))

    def test_public_functions_answer_like_the_golden_fixture(self):
        for name, args in av_cases():
            got = av_norm(av_outcome(getattr(av_pub(), name), *args))
            self.assertEqual(got, self.golden[av_key(name, args)], (name, args))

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
