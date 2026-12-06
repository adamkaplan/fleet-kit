"""fleetkit.switchboard.pr_explain: parity with bin/switchboard/pr_explain.py (parsed with ast, never imported), and the cutover wrappers."""
from __future__ import annotations

import ast
import io
import re
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import pr_explain as pxe_mine  # noqa: E402

PXE_ROOT = Path(__file__).resolve().parents[2]
PXE_PART = PXE_ROOT / "bin" / "switchboard" / "pr_explain.py"
PXE_CONSTS = ("EXPLAINER_BEGIN", "EXPLAINER_END")
PXE_LEGACY = ("_legacy_explainer_text", "_legacy_explainer_block", "_legacy_held_none")
PXE_WRAP = ("_FLEETKIT_PR_EXPLAIN", "_fleetkit_pr_explain", "_via_fleetkit_pr_explain", "explainer_text", "explainer_block", "_held_none")
PXE_TEXTS = (None, "", "plain", "a\nb\tc", "x <!-- pr-explainer:begin --> y", "a --> b <!-- c", "``` fence ```", "  spaced   out  ", "\u0130 ASCII \u00e9",
             "<!-- pr-explainer:end -->", 5, 0, "z" * 500)
PXE_LINES = ("Questions: none", "Questions: none.", "  Questions: none (nothing to ask)  ", "Questions: none (a).", "Questions: none (open", "Questions: none x",
             "questions: none", "", "Questions: some", "Questions: none ()")


def pxe_pick(names):
    text = PXE_PART.read_text()
    found = {}
    for node in ast.parse(text).body:
        name = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name in names and name not in found:
            found[name] = ast.get_source_segment(text, node)
    return found


def pxe_namespace(names):
    ns = {"re": re, "__file__": str(PXE_ROOT / "bin" / "fleet-switchboard")}
    sources = pxe_pick(names)
    for name in names:
        assert name in sources, name
        exec(compile(sources[name], name, "exec"), ns)
    return ns


def pxe_outcome(fn, *args):
    try:
        return ("ok", fn(*args))
    except Exception as exc:
        return ("raise", type(exc).__name__, str(exc))


class PxeParity(unittest.TestCase):
    def setUp(self):
        self.ns = pxe_namespace(PXE_CONSTS + PXE_LEGACY)

    def test_constants_equal_the_daemons(self):
        for name in ("EXPLAINER_BEGIN", "EXPLAINER_END"):
            self.assertEqual(self.ns[name], getattr(pxe_mine, name))

    def test_explainer_text_equals_legacy(self):
        for text in PXE_TEXTS:
            self.assertEqual(pxe_outcome(self.ns["_legacy_explainer_text"], text), pxe_outcome(pxe_mine.explainer_text, text), text)

    def test_explainer_block_equals_legacy(self):
        for before in PXE_TEXTS:
            for after in PXE_TEXTS[:8]:
                self.assertEqual(pxe_outcome(self.ns["_legacy_explainer_block"], before, after), pxe_outcome(pxe_mine.explainer_block, before, after), (before, after))

    def test_explainer_block_is_one_block_with_both_markers(self):
        block = pxe_mine.explainer_block("a <!-- b", "c\n```d")
        self.assertEqual(block.count(pxe_mine.EXPLAINER_BEGIN), 1)
        self.assertEqual(block.count(pxe_mine.EXPLAINER_END), 1)
        self.assertEqual(block.count("```"), 2)

    def test_held_none_equals_legacy(self):
        for line in PXE_LINES:
            self.assertEqual(pxe_outcome(self.ns["_legacy_held_none"], line), pxe_outcome(pxe_mine.held_none, line), line)
        self.assertEqual(pxe_outcome(self.ns["_legacy_held_none"], None), pxe_outcome(pxe_mine.held_none, None))

    def test_no_io_or_clock_in_the_module(self):
        text = (PXE_ROOT / "fleetkit" / "switchboard" / "pr_explain.py").read_text()
        for bad in ("import os", "import subprocess", "import time", "open(", "import socket"):
            self.assertNotIn(bad, text)


class PxeCutover(unittest.TestCase):
    def setUp(self):
        self.ns = pxe_namespace(PXE_CONSTS + PXE_LEGACY + PXE_WRAP)

    def test_delegates_and_equals_legacy_when_fleetkit_imports(self):
        self.assertEqual(self.ns["_fleetkit_pr_explain"]().__name__, "fleetkit.switchboard.pr_explain")
        for text in PXE_TEXTS:
            self.assertEqual(pxe_outcome(self.ns["_legacy_explainer_text"], text), pxe_outcome(self.ns["explainer_text"], text), text)
        for line in PXE_LINES:
            self.assertEqual(self.ns["_legacy_held_none"](line), self.ns["_held_none"](line), line)
        self.assertEqual(self.ns["explainer_block"]("a", "b"), self.ns["_legacy_explainer_block"]("a", "b"))

    def test_the_wrapper_calls_fleetkit(self):
        seen = []

        class Fake:
            @staticmethod
            def held_none(line):
                seen.append(line)
                return "from fleetkit"
        self.ns["_FLEETKIT_PR_EXPLAIN"][:] = [Fake]
        self.assertEqual(self.ns["_held_none"]("Questions: none"), "from fleetkit")
        self.assertEqual(seen, ["Questions: none"])

    def test_absent_fleetkit_answers_from_legacy_silently(self):
        self.ns["_FLEETKIT_PR_EXPLAIN"][:] = [None]
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(self.ns["explainer_text"]("a  b"), "a b")
            self.assertTrue(self.ns["_held_none"]("Questions: none"))
        self.assertEqual(err.getvalue(), "")

    def test_a_fleetkit_failure_is_said_once_and_legacy_answers(self):
        class Broken:
            @staticmethod
            def explainer_text(text):
                raise RuntimeError("boom")
        self.ns["_FLEETKIT_PR_EXPLAIN"][:] = [Broken]
        err = io.StringIO()
        with redirect_stderr(err):
            for _ in range(3):
                self.assertEqual(self.ns["explainer_text"]("a  b"), "a b")
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("explainer_text failed", lines[0])
        self.assertIn("boom", lines[0])

    def test_a_bad_argument_raises_what_the_legacy_raises(self):
        err = io.StringIO()
        with redirect_stderr(err):
            got = pxe_outcome(self.ns["_held_none"], None)
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(got[:2], ("raise", "AttributeError"))
        self.assertEqual(got, pxe_outcome(self.ns["_legacy_held_none"], None))

    def test_the_legacy_block_does_not_route_through_fleetkit(self):
        body = pxe_pick(("_legacy_explainer_block",))["_legacy_explainer_block"]
        self.assertIn("_legacy_explainer_text(why_before)", body)
        self.assertNotRegex(body, r"(?<![\w])explainer_text\(")
        self.ns["_FLEETKIT_PR_EXPLAIN"][:] = [None]
        self.assertEqual(self.ns["_legacy_explainer_block"]("a", "b"), pxe_mine.explainer_block("a", "b"))

    def test_the_real_part_keeps_the_legacy_bodies_and_the_wrappers(self):
        text = PXE_PART.read_text()
        for name in ("_legacy_explainer_text", "_legacy_explainer_block", "_legacy_held_none",
                     "explainer_text", "explainer_block", "_held_none"):
            self.assertRegex(text, r"(?m)^def %s\(" % name)
        self.assertIn("fleetkit.switchboard.pr_explain", text)


if __name__ == "__main__":
    unittest.main()
