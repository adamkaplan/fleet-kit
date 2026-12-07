"""fleetkit.switchboard.pr_explain against golden fixtures, and the loud cutover wrappers of bin/switchboard/pr_explain.py.

The golden file tests/switchboard/golden/pr_explain.json was generated from the `_legacy_*` bodies (commit 89e7bce6, before their deletion) by running them over
PXE_TEXTS and PXE_LINES below with the outcome shape ("ok", value) or ("raise", type name, message): a one-off script that loaded the three legacy bodies with
ast, exec'd them and dumped `{"explainer_text": [[repr(input), outcome]], "explainer_block": [[repr(before), repr(after), outcome]], "held_none": [[repr(line), outcome]]}`
with json.dumps(indent=0, sort_keys=True). It cannot be re-run now that the bodies are gone; the inputs are the tables below."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import pr_explain as pxe_mine  # noqa: E402

PXE_ROOT = Path(__file__).resolve().parents[2]
PXE_PART = PXE_ROOT / "bin" / "switchboard" / "pr_explain.py"
PXE_GOLDEN = json.loads((Path(__file__).resolve().parent / "golden" / "pr_explain.json").read_text())
PXE_TEXTS = (None, "", "plain", "a\nb\tc", "x <!-- pr-explainer:begin --> y", "a --> b <!-- c", "``` fence ```", "  spaced   out  ", "\u0130 ASCII \u00e9",
             "<!-- pr-explainer:end -->", 5, 0, "z" * 500)
PXE_LINES = ("Questions: none", "Questions: none.", "  Questions: none (nothing to ask)  ", "Questions: none (a).", "Questions: none (open", "Questions: none x",
             "questions: none", "", "Questions: some", "Questions: none ()")


def pxe_outcome(fn, *args):
    try:
        return ["ok", fn(*args)]
    except Exception as exc:
        return ["raise", type(exc).__name__, str(exc)]


class PxeParity(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(pxe_mine.EXPLAINER_BEGIN, "<!-- pr-explainer:begin -->")
        self.assertEqual(pxe_mine.EXPLAINER_END, "<!-- pr-explainer:end -->")

    def test_explainer_text_equals_golden(self):
        self.assertEqual(len(PXE_GOLDEN["explainer_text"]), len(PXE_TEXTS))
        for text, (key, want) in zip(PXE_TEXTS, PXE_GOLDEN["explainer_text"]):
            self.assertEqual(key, repr(text))
            self.assertEqual(want, pxe_outcome(pxe_mine.explainer_text, text), text)

    def test_explainer_block_equals_golden(self):
        pairs = [(b, a) for b in PXE_TEXTS for a in PXE_TEXTS[:8]]
        self.assertEqual(len(PXE_GOLDEN["explainer_block"]), len(pairs))
        for (before, after), (kb, ka, want) in zip(pairs, PXE_GOLDEN["explainer_block"]):
            self.assertEqual((kb, ka), (repr(before), repr(after)))
            self.assertEqual(want, pxe_outcome(pxe_mine.explainer_block, before, after), (before, after))

    def test_explainer_block_is_one_block_with_both_markers(self):
        block = pxe_mine.explainer_block("a <!-- b", "c\n```d")
        self.assertEqual(block.count(pxe_mine.EXPLAINER_BEGIN), 1)
        self.assertEqual(block.count(pxe_mine.EXPLAINER_END), 1)
        self.assertEqual(block.count("```"), 2)

    def test_held_none_equals_golden(self):
        lines = list(PXE_LINES) + [None]
        self.assertEqual(len(PXE_GOLDEN["held_none"]), len(lines))
        for line, (key, want) in zip(lines, PXE_GOLDEN["held_none"]):
            self.assertEqual(key, repr(line))
            self.assertEqual(want, pxe_outcome(pxe_mine.held_none, line), line)

    def test_no_io_or_clock_in_the_module(self):
        text = (PXE_ROOT / "fleetkit" / "switchboard" / "pr_explain.py").read_text()
        for bad in ("import os", "import subprocess", "import time", "open(", "import socket"):
            self.assertNotIn(bad, text)


class PxeCutover(unittest.TestCase):
    def setUp(self):
        import re
        self.ns = {"re": re, "__file__": str(PXE_PART)}
        text = PXE_PART.read_text()
        import ast
        for node in ast.parse(text).body:
            name = node.name if isinstance(node, ast.FunctionDef) else (
                node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
            if name in ("_FLEETKIT_PR_EXPLAIN", "_fleetkit_pr_explain", "explainer_text", "explainer_block", "_held_none"):
                exec(compile(ast.get_source_segment(text, node), name, "exec"), self.ns)

    def test_public_names_equal_golden(self):
        for text, (_, want) in zip(PXE_TEXTS, PXE_GOLDEN["explainer_text"]):
            self.assertEqual(want, pxe_outcome(self.ns["explainer_text"], text), text)
        for line, (_, want) in zip(list(PXE_LINES) + [None], PXE_GOLDEN["held_none"]):
            self.assertEqual(want, pxe_outcome(self.ns["_held_none"], line), line)
        self.assertEqual(self.ns["explainer_block"]("a", "b"), pxe_mine.explainer_block("a", "b"))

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

    def test_a_fleetkit_failure_propagates_with_its_message(self):
        class Broken:
            @staticmethod
            def explainer_text(text):
                raise RuntimeError("boom")
        self.ns["_FLEETKIT_PR_EXPLAIN"][:] = [Broken]
        with self.assertRaises(RuntimeError) as ctx:
            self.ns["explainer_text"]("a  b")
        self.assertEqual(str(ctx.exception), "boom")

    def test_a_bad_argument_raises_what_the_golden_records(self):
        got = pxe_outcome(self.ns["_held_none"], None)
        self.assertEqual(got[:2], ["raise", "AttributeError"])
        self.assertEqual(got, PXE_GOLDEN["held_none"][-1][1])

    def test_a_missing_fleetkit_package_fails_loudly_naming_the_directory(self):
        import builtins
        real = builtins.__import__

        def refuse(name, *a, **k):
            if name.startswith("fleetkit"):
                raise ModuleNotFoundError("No module named 'fleetkit'", name="fleetkit")
            return real(name, *a, **k)
        self.ns["_FLEETKIT_PR_EXPLAIN"][:] = []
        builtins.__import__ = refuse
        self.addCleanup(setattr, builtins, "__import__", real)
        with self.assertRaises(ImportError) as ctx:
            self.ns["_fleetkit_pr_explain"]()
        self.assertIn("fleetkit/ directory missing", str(ctx.exception))
        self.assertIn("ModuleNotFoundError", str(ctx.exception))

    def test_held_defects_lets_an_import_failure_through(self):
        import ast
        import builtins
        import re
        text = PXE_PART.read_text()
        ns = {"re": re, "__file__": str(PXE_PART), "HELD_BODY_MAX": 70000, "_one_line": lambda t, n: t[:n]}
        for node in ast.parse(text).body:
            name = node.name if isinstance(node, ast.FunctionDef) else None
            if name in ("held_defects",):
                exec(compile(ast.get_source_segment(text, node), name, "exec"), ns)

        def boom(body):
            raise ImportError("fleetkit/ directory missing: x")
        ns["_held_defects"] = boom
        with self.assertRaises(ImportError):
            ns["held_defects"]("body")
        ns["_held_defects"] = lambda body: (_ for _ in ()).throw(ValueError("odd"))
        self.assertIn("ValueError: odd", ns["held_defects"]("body")[0])

    def test_another_import_failure_is_not_called_a_missing_directory(self):
        import builtins
        real = builtins.__import__

        def refuse(name, *a, **k):
            if name.startswith("fleetkit"):
                raise SyntaxError("bad syntax here")
            return real(name, *a, **k)
        self.ns["_FLEETKIT_PR_EXPLAIN"][:] = []
        builtins.__import__ = refuse
        self.addCleanup(setattr, builtins, "__import__", real)
        with self.assertRaises(ImportError) as ctx:
            self.ns["_fleetkit_pr_explain"]()
        self.assertNotIn("directory missing", str(ctx.exception))
        self.assertIn("SyntaxError: bad syntax here", str(ctx.exception))

    def test_the_real_part_holds_no_legacy_bodies(self):
        text = PXE_PART.read_text()
        self.assertNotIn("_legacy_", text)
        for name in ("explainer_text", "explainer_block", "_held_none"):
            self.assertRegex(text, r"(?m)^def %s\(" % name)


if __name__ == "__main__":
    unittest.main()
