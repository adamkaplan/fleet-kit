"""fleetkit.switchboard.sweep: golden answers of the phrase functions it replaced, and the thin wrappers in bin/switchboard/sweep.py (parsed with ast, never imported).

The golden file tests/switchboard/golden/sweep.json was generated from the former bin bodies at commit 9486b2e3 (the last commit
before they were deleted) by running them over the tables of the former parity test (name sets x texts, builders on odd names, a None
pattern). It cannot be regenerated from this tree; check out that commit, load the four bodies with `ast` and dump their answers.
"""
from __future__ import annotations

import ast
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import sweep as swpmine  # noqa: E402

SWP_ROOT = Path(__file__).resolve().parents[2]
SWP_GOLDEN = json.loads((SWP_ROOT / "tests" / "switchboard" / "golden" / "sweep.json").read_text())
SWP_NAMES = ("sweep_phrase_re", "sweep_strong_re", "sweep_says_waiting", "sweep_says_waiting_strong", "_fleetkit_sweep", "_sweep_call",
             "_FLEETKIT_SWEEP", "SWEEP_HEDGE_RE", "SWEEP_FUTURE_AFTER_RE", "SWEEP_NEGATION_RE", "SWEEP_QUOTED_RE")


def swp_namespace(file_path=None):
    path = SWP_ROOT / "bin" / "switchboard" / "sweep.py"
    text = path.read_text()
    ns = {"re": re, "__file__": file_path or str(path)}
    found = set()
    for node in ast.parse(text).body:
        name = node.name if isinstance(node, ast.FunctionDef) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name in SWP_NAMES:
            exec(compile(ast.get_source_segment(text, node), name, "exec"), ns)
            found.add(name)
    assert found == set(SWP_NAMES), set(SWP_NAMES) - found
    return ns


def swp_outcome(fn, *args):
    try:
        out = fn(*args)
    except Exception as exc:   # compared by type name and message
        return ["raise", type(exc).__name__, str(exc)]
    return ["ok", [out.pattern, out.flags]] if hasattr(out, "pattern") else ["ok", out]


class SwpParity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real = swp_namespace()

    def each(self):
        return (("wrapper", self.real), ("fleetkit", vars(swpmine)))

    def test_the_constants_match(self):
        for name in ("SWEEP_HEDGE_RE", "SWEEP_FUTURE_AFTER_RE", "SWEEP_NEGATION_RE", "SWEEP_QUOTED_RE"):
            theirs, ours = self.real[name], getattr(swpmine, name)
            self.assertEqual((theirs.pattern, theirs.flags), (ours.pattern, ours.flags), name)

    def test_the_builders_make_the_recorded_patterns(self):
        self.assertGreater(len(SWP_GOLDEN["builders"]), 5)
        for label, ns in self.each():
            for case in SWP_GOLDEN["builders"]:
                out = swp_outcome(ns[case["builder"]], case["names"])
                if out[0] == "raise":   # the wrapper keeps the type name in its text
                    self.assertEqual(case["out"][0], "raise")
                    self.assertIn(case["out"][1], out[2] if label == "wrapper" else out[1])
                else:
                    self.assertEqual(out, case["out"], (label, case["builder"], case["names"]))

    def test_the_readers_answer_as_recorded(self):
        self.assertGreater(len(SWP_GOLDEN["readers"]), 100)
        for label, ns in self.each():
            for case in SWP_GOLDEN["readers"]:
                regex = ns[case["builder"]](case["names"])
                self.assertEqual(ns[case["reader"]](regex, case["text"]), case["out"], (label, case["reader"], case["names"], case["text"]))

    def test_the_words_of_the_cases_really_fire_somewhere(self):   # a table that never fires proves nothing
        self.assertIn(True, [c["out"] for c in SWP_GOLDEN["readers"]])
        self.assertIn(False, [c["out"] for c in SWP_GOLDEN["readers"]])

    def test_a_bad_pattern_fails_as_recorded(self):
        for label, ns in self.each():
            for case in SWP_GOLDEN["bad_pattern"]:
                out = swp_outcome(ns[case["fn"]], None, case["text"])
                if case["out"][0] == "raise":
                    self.assertEqual(out[0], "raise")
                    self.assertIn(case["out"][1], out[2] if label == "wrapper" else out[1])   # the type name survives
                else:
                    self.assertEqual(out, case["out"], (label, case["fn"]))

    def test_a_missing_fleetkit_fails_loudly_and_names_the_directory(self):
        ns = swp_namespace("/nonexistent-swp-root/bin/switchboard/sweep.py")
        with self.assertRaises(ImportError) as caught:
            ns["sweep_phrase_re"](["the owner"])
        self.assertIn("fleetkit/ directory missing", str(caught.exception))

    def test_a_failure_inside_fleetkit_is_not_called_a_missing_directory(self):
        ns = swp_namespace()
        ns["_FLEETKIT_SWEEP"][:] = [type("M", (), {"sweep_phrase_re": staticmethod(lambda names: (_ for _ in ()).throw(ValueError("boom")))})]
        with self.assertRaises(RuntimeError) as caught:
            ns["sweep_phrase_re"](["x"])
        self.assertIn("ValueError: boom", str(caught.exception))
        self.assertNotIn("directory missing", str(caught.exception))


class SwpHygiene(unittest.TestCase):
    def test_no_io_or_clock_in_the_module(self):
        text = (SWP_ROOT / "fleetkit" / "switchboard" / "sweep.py").read_text()
        for bad in ("import os", "import subprocess", "import time", "import json", "open(", "import socket", ".now(", "environ"):
            self.assertNotIn(bad, text)


if __name__ == "__main__":
    unittest.main()
