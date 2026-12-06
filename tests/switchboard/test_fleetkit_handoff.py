"""fleetkit.switchboard.handoff: parity with bin/switchboard/handoff.py (parsed with ast, never imported)."""
from __future__ import annotations

import ast
import itertools
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import handoff as hf_mine  # noqa: E402

HF_ROOT = Path(__file__).resolve().parents[2]
HF_NAMES = ("HandoffRefused", "BRIEF_LIMIT", "BRIEF_LABELS", "_BRIEF_INLINE", "_BRIEF_HEADING", "_BRIEF_TITLE",
            "parse_brief", "goal_line", "handoff_markdown", "subagent_prompt", "reply_text")


def hf_real():
    path = HF_ROOT / "bin" / "switchboard" / "handoff.py"
    text = path.read_text()
    ns = {"re": re, "NO_INTENT": "no intent recorded"}
    dc_text = (HF_ROOT / "bin" / "decision_core.py").read_text()
    dc = [n for n in ast.parse(dc_text).body if isinstance(n, ast.FunctionDef) and n.name == "one_line"]
    assert len(dc) == 1
    exec(compile(ast.get_source_segment(dc_text, dc[0]), "one_line", "exec"), ns)   # the real one_line the daemon's _one_line calls
    ns["_one_line"] = ns["one_line"]
    seen = set()
    for node in ast.parse(text).body:
        name = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name in HF_NAMES and name not in seen:
            seen.add(name)
            exec(compile(ast.get_source_segment(text, node), name, "exec"), ns)
    assert seen == set(HF_NAMES), set(HF_NAMES) - seen
    return ns


def hf_outcome(fn, *args):
    try:
        return ("ok", fn(*args))
    except Exception as exc:   # the two refusal classes are compared by name and text
        return ("raise", type(exc).__name__, str(exc))


HF_LINES = ["", "Goal: ship it", "## Done so far", "Done so far: a", "- **Next steps**: b", "### Next steps ##",
            "Watch out for:", "stray words", "# Handoff: ask 3", "body line", "   Next steps:   c  ", "other: x",
            "x" * 90]


class TestFleetkitHandoffParity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real = hf_real()

    def test_parse_brief_over_generated_briefs(self):
        count = 0
        for size in range(0, 4):
            for combo in itertools.product(HF_LINES, repeat=size):
                text = "\n".join(combo)
                self.assertEqual(hf_outcome(self.real["parse_brief"], text), hf_outcome(hf_mine.parse_brief, text), text)
                count += 1
        self.assertGreater(count, 100)

    def test_parse_brief_over_the_limit_and_a_valid_brief(self):
        for text in ("a" * 20001, "Done so far: x\nNext steps: y\nWatch out for: z\nmore",
                     "Done so far:\n" + "w" * 19000 + "\nNext steps: y"):
            self.assertEqual(hf_outcome(self.real["parse_brief"], text), hf_outcome(hf_mine.parse_brief, text))

    def test_the_refusal_is_the_modules_own_class(self):
        with self.assertRaises(hf_mine.HandoffRefused):
            hf_mine.parse_brief("")

    def test_the_local_one_line_equals_the_real_one(self):
        for text in (None, "", "a  b\n c", "x" * 300, "x" * 301, "y " * 400):
            for limit in (None, 1, 80):
                args = (text,) if limit is None else (text, limit)
                self.assertEqual(self.real["_one_line"](*args), hf_mine._one_line(*args))

    def test_constants_equal(self):
        self.assertEqual(self.real["BRIEF_LIMIT"], hf_mine.BRIEF_LIMIT)
        self.assertEqual(self.real["BRIEF_LABELS"], hf_mine.BRIEF_LABELS)

    def test_goal_and_markdown(self):
        for intent, done_when, parsed in itertools.product(
                (None, "", "Fix it"), (None, "", "tests pass"),
                ({"done so far": "a", "next steps": "b"}, {"done so far": "a", "next steps": "b", "watch out for": "c"},
                 {"done so far": "a", "next steps": "b", "watch out for": ""}, {})):
            issue = SimpleNamespace(number=7, intent=intent, done_when=done_when)
            self.assertEqual(self.real["goal_line"](issue), hf_mine.goal_line(issue))
            self.assertEqual(hf_outcome(self.real["handoff_markdown"], issue, parsed),
                             hf_outcome(hf_mine.handoff_markdown, issue, parsed))

    def test_subagent_prompt(self):
        self.assertEqual(self.real["subagent_prompt"]("chief", 12, "## md\nbody"),
                         hf_mine.subagent_prompt("chief", 12, "## md\nbody"))

    def test_reply_text(self):
        cases = [None, "x", 3, {}, {"text": "hi"}, {"text": 4}, {"content": "no"},
                 {"content": [{"text": "a"}, {"text": 2}, "s", {"type": "x"}, {"text": "b"}]}, {"text": None, "content": []}]
        for case in cases:
            self.assertEqual(self.real["reply_text"](case), hf_mine.reply_text(case), case)


class TestFleetkitHandoffHygiene(unittest.TestCase):
    def test_imports_are_the_stdlib_only(self):
        text = (HF_ROOT / "fleetkit" / "switchboard" / "handoff.py").read_text()
        for node in ast.walk(ast.parse(text)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module] if isinstance(node, ast.ImportFrom) else []
            for name in names:
                self.assertIn(name.split(".")[0], {"__future__", "re"}, name)

    def test_no_environment_logging_or_clock(self):
        text = (HF_ROOT / "fleetkit" / "switchboard" / "handoff.py").read_text()
        for word in ("environ", "logging", "subprocess", "open(", "time.time", "datetime.now"):
            self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
