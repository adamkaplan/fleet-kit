"""fleetkit.switchboard.handoff: golden answers of the bodies it replaced, and the thin wrappers in bin/switchboard/handoff.py (parsed with ast, never imported)."""
from __future__ import annotations

import ast
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import handoff as hf_mine  # noqa: E402

HF_ROOT = Path(__file__).resolve().parents[2]
HF_GOLDEN = json.loads((HF_ROOT / "tests" / "switchboard" / "golden" / "handoff.json").read_text())
HF_NAMES = ("HandoffRefused", "BRIEF_LIMIT", "BRIEF_LABELS", "_FLEETKIT_HANDOFF", "_fleetkit_handoff", "_fleetkit_refusal",
            "parse_brief", "goal_line", "handoff_markdown", "subagent_prompt", "reply_text")


def hf_real():
    """The public functions of bin/switchboard/handoff.py (parsed with ast, never imported): thin wrappers over fleetkit."""
    path = HF_ROOT / "bin" / "switchboard" / "handoff.py"
    text = path.read_text()
    ns = {"__file__": str(path)}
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
        return ["ok", fn(*args)]
    except Exception as exc:   # the refusal classes are compared by name and text
        return ["raise", type(exc).__name__, str(exc)]


def hf_long_text(case):
    return "".join(piece * count for piece, count in case["parts"])


def hf_shrink(out):
    if out[0] == "ok":
        return ["ok", {k: [len(v), v[:20]] for k, v in out[1].items()}]
    return out


class TestFleetkitHandoffParity(unittest.TestCase):
    """Both the fleetkit functions and the bin wrappers answer as the recorded bodies did (tests/switchboard/golden/handoff.json)."""

    @classmethod
    def setUpClass(cls):
        cls.real = hf_real()

    def each(self):
        return (("wrapper", self.real), ("fleetkit", vars(hf_mine)))

    def test_parse_brief_over_generated_briefs(self):
        self.assertGreater(len(HF_GOLDEN["parse_brief"]), 100)
        for label, ns in self.each():
            for case in HF_GOLDEN["parse_brief"]:
                self.assertEqual(hf_outcome(ns["parse_brief"], "\n".join(case["lines"])), case["out"], (label, case["lines"]))

    def test_parse_brief_over_the_limit_and_a_valid_brief(self):
        for label, ns in self.each():
            for case in HF_GOLDEN["parse_brief_long"]:
                self.assertEqual(hf_shrink(hf_outcome(ns["parse_brief"], hf_long_text(case))), case["out"], label)

    def test_the_refusal_is_the_callers_class(self):
        with self.assertRaises(self.real["HandoffRefused"]):
            self.real["parse_brief"]("")
        with self.assertRaises(hf_mine.HandoffRefused):
            hf_mine.parse_brief("")

    def test_constants_agree(self):
        self.assertEqual(self.real["BRIEF_LIMIT"], hf_mine.BRIEF_LIMIT)
        self.assertEqual(self.real["BRIEF_LABELS"], hf_mine.BRIEF_LABELS)

    def test_goal_and_markdown(self):
        for label, ns in self.each():
            for case in HF_GOLDEN["goal_markdown"]:
                issue = SimpleNamespace(number=7, intent=case["intent"], done_when=case["done_when"])
                self.assertEqual(ns["goal_line"](issue), case["goal"], label)
                self.assertEqual(hf_outcome(ns["handoff_markdown"], issue, case["parsed"]), case["markdown"], label)

    def test_subagent_prompt(self):
        for label, ns in self.each():
            for case in HF_GOLDEN["subagent_prompt"]:
                self.assertEqual(ns["subagent_prompt"](*case["args"]), case["out"], label)

    def test_reply_text(self):
        for label, ns in self.each():
            for case in HF_GOLDEN["reply_text"]:
                self.assertEqual(ns["reply_text"](case["message"]), case["out"], (label, case["message"]))

    def test_a_missing_fleetkit_fails_loudly_and_names_the_directory(self):
        ns = hf_real()
        ns["__file__"] = "/nonexistent-hf-root/bin/switchboard/handoff.py"
        with self.assertRaises(ImportError) as caught:
            ns["parse_brief"]("Done so far: a\nNext steps: b")
        self.assertIn("fleetkit", str(caught.exception))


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
