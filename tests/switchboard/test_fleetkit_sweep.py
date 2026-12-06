"""fleetkit.switchboard.sweep: parity with the real phrase functions in bin/switchboard/sweep.py (parsed with ast, never imported)."""
from __future__ import annotations

import ast
import itertools
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import sweep as swpmine  # noqa: E402

SWP_ROOT = Path(__file__).resolve().parents[2]
SWP_NAMES = ("sweep_phrase_re", "sweep_strong_re", "sweep_says_waiting", "sweep_says_waiting_strong", "SWEEP_WAIT_VERBS",
             "SWEEP_STRONG_VERBS", "SWEEP_STRONG_NEEDS", "SWEEP_HEDGE_RE", "SWEEP_FUTURE_AFTER_RE", "SWEEP_NEGATION_RE", "SWEEP_QUOTED_RE")


def swp_namespace():
    path = SWP_ROOT / "bin" / "switchboard" / "sweep.py"
    text = path.read_text()
    ns = {"re": re}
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
        return ("ok", fn(*args))
    except Exception as exc:   # compared by type name and message
        return ("raise", type(exc).__name__, str(exc))


SWP_TEXTS = (
    "waiting on the owner", "Not waiting on the owner", "no longer needs the owner's decision", "held for the owner.",
    "If we agree this is held for the owner", "held for the owner, if you agree", "held for the owner. deferred",
    "held for the owner deferred", "needs the owner to review", "for the owner\u2019s review", "needs the owner's OK",
    "`waiting on the owner`", "```\nwaiting on the owner\n```", "> waiting on the owner\nnothing", "he said: waiting on the owner",
    "Pending the owner. Awaiting @login", "awaiting @login to approve", "was waiting on the owner", "", "plain text", None, 5, b"x",
    "x\nwaiting on the owner", "v3.3, waiting on the owner", "blocked on the owner; parked later",
)
SWP_NAME_SETS = (["the owner"], ["the owner", "@login"], ["a.b"], [], ["x|y"])


class SwpParity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real = swp_namespace()

    def test_the_constants_match(self):
        for name in SWP_NAMES:
            if name.startswith("sweep_"):
                continue
            theirs, ours = self.real[name], getattr(swpmine, name)
            if hasattr(theirs, "pattern"):
                self.assertEqual((theirs.pattern, theirs.flags), (ours.pattern, ours.flags), name)
            else:
                self.assertEqual(theirs, ours, name)

    def test_the_builders_make_the_same_patterns(self):
        for names in SWP_NAME_SETS:
            for builder in ("sweep_phrase_re", "sweep_strong_re"):
                a, b = swp_outcome(self.real[builder], names), swp_outcome(getattr(swpmine, builder), names)
                self.assertEqual(a[0], b[0])
                if a[0] == "ok":
                    self.assertEqual((a[1].pattern, a[1].flags), (b[1].pattern, b[1].flags), (builder, names))
        self.assertEqual(swp_outcome(self.real["sweep_phrase_re"], 5), swp_outcome(swpmine.sweep_phrase_re, 5))

    def test_the_readers_answer_the_same(self):
        for names, text in itertools.product(SWP_NAME_SETS[:3], SWP_TEXTS):
            for builder, reader in (("sweep_phrase_re", "sweep_says_waiting"), ("sweep_strong_re", "sweep_says_waiting_strong")):
                theirs = self.real[reader](self.real[builder](names), text)
                ours = getattr(swpmine, reader)(getattr(swpmine, builder)(names), text)
                self.assertEqual(theirs, ours, (reader, names, text))

    def test_the_words_of_the_cases_really_fire_somewhere(self):   # a table that never fires proves nothing
        regex, strong = swpmine.sweep_phrase_re(["the owner"]), swpmine.sweep_strong_re(["the owner"])
        self.assertTrue(swpmine.sweep_says_waiting(regex, "waiting on the owner"))
        self.assertFalse(swpmine.sweep_says_waiting(regex, "not waiting on the owner"))
        self.assertTrue(swpmine.sweep_says_waiting_strong(strong, "held for the owner."))
        self.assertFalse(swpmine.sweep_says_waiting_strong(strong, "if so, held for the owner"))

    def test_a_bad_pattern_fails_the_same_way(self):
        for fn in ("sweep_says_waiting", "sweep_says_waiting_strong"):
            self.assertEqual(swp_outcome(self.real[fn], None, "waiting on the owner"), swp_outcome(getattr(swpmine, fn), None, "waiting on the owner"))
            self.assertEqual(swp_outcome(self.real[fn], None, 5), swp_outcome(getattr(swpmine, fn), None, 5))


class SwpHygiene(unittest.TestCase):
    def test_no_io_or_clock_in_the_module(self):
        text = (SWP_ROOT / "fleetkit" / "switchboard" / "sweep.py").read_text()
        for bad in ("import os", "import subprocess", "import time", "import json", "open(", "import socket", ".now(", "environ"):
            self.assertNotIn(bad, text)


if __name__ == "__main__":
    unittest.main()
