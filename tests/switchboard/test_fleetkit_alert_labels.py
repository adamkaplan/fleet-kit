"""fleetkit.switchboard.alert_labels: parity with bin/switchboard/alert_labels.py (parsed with ast, never imported), and the cutover wrappers."""
from __future__ import annotations

import ast
import io
import re
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import alert_labels as al_mine  # noqa: E402

AL_ROOT = Path(__file__).resolve().parents[2]
AL_CONSTS = ("ALERT_WAKE_FILE", "ALERT_WAKES_PER_PASS", "ALERT_TITLE_CHARS", "ALERT_FACT_KEEP", "ALERT_MEMORY_MAX", "ALERT_KEY_RE",
             "ALERT_CONTROL_RE", "RED_CI_FILE", "RED_CI_PER_HOUR", "RED_CI_KEEP")
AL_WRAP = ("_FLEETKIT_ALERT_LABELS", "_fleetkit_alert_labels", "_via_fleetkit_alert", "alert_line", "k_unowned", "_legacy_alert_line", "_legacy_k_unowned")
AL_TITLES = ("", "plain", 'say "hi"', "a\nb\tc", "\x00\x1f\x7f\x9f ctl", "x" * 99, "x" * 100, "x" * 101, "y" * 400, "  spaced   out  ", "\u2026 unicode \u00e9")
AL_KEYS = ("pr-unowned:acme/api:2:abc:ci", "pr-unowned:", "pr:acme/api#2", "", "branch-red:acme/api:abc", "PR-UNOWNED:x")


def al_pick(path, names):
    text = path.read_text()
    found = {}
    for node in ast.parse(text).body:
        name = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name in names and name not in found:
            found[name] = ast.get_source_segment(text, node)
    return found


def al_namespace(names, extra=None):
    ns = {"re": re, "__file__": str(AL_ROOT / "bin" / "fleet-switchboard")}
    ns.update(extra or {})
    sources = {}
    sources.update(al_pick(AL_ROOT / "bin" / "switchboard" / "alert_labels.py", names))
    for name in names:
        assert name in sources, name
        exec(compile(sources[name], name, "exec"), ns)
    return ns


def al_outcome(fn, *args):
    try:
        return ("ok", fn(*args))
    except Exception as exc:
        return ("raise", type(exc).__name__, str(exc))


def al_legacy_one_line():
    """The daemon's own `_one_line` (bin/switchboard/v2_transport.py): a delegate of decision_core.one_line, whose body is run here."""
    core = al_pick(AL_ROOT / "bin" / "decision_core.py", ("one_line",))["one_line"]
    wrapper = al_pick(AL_ROOT / "bin" / "switchboard" / "v2_transport.py", ("_one_line",))["_one_line"]
    ns = {}
    exec(compile(core, "one_line", "exec"), ns)
    ns["decision_core"] = type("al_core", (), {"one_line": staticmethod(ns["one_line"])})
    exec(compile(wrapper, "_one_line", "exec"), ns)
    return ns["_one_line"]


class AlertLabelsParity(unittest.TestCase):
    def setUp(self):
        self.one = al_legacy_one_line()
        self.ns = al_namespace(AL_CONSTS + ("_legacy_alert_line", "_legacy_k_unowned"), {"_one_line": self.one})

    def test_constants_equal_the_daemons(self):
        for name in AL_CONSTS:
            legacy, mine = self.ns[name], getattr(al_mine, name)
            if hasattr(legacy, "pattern"):
                self.assertEqual((legacy.pattern, legacy.flags), (mine.pattern, mine.flags), name)
            else:
                self.assertEqual(legacy, mine, name)

    def test_alert_line_equals_legacy(self):
        for title in AL_TITLES:
            for label in ("alert", "p0 urgent", ""):
                for number in (1, 2392):
                    args = ("acme-org/widget-service", number, title, label)
                    self.assertEqual(al_outcome(self.ns["_legacy_alert_line"], *args), al_outcome(al_mine.alert_line, *args), args)

    def test_alert_line_failures_are_the_same(self):
        for args in (("r", "x", "t", "l"), ("r", 1, None, "l"), ("r", 1, 5, "l")):
            got = al_outcome(al_mine.alert_line, *args)
            self.assertEqual(al_outcome(self.ns["_legacy_alert_line"], *args), got, args)
            self.assertEqual(got[0], "raise")

    def test_alert_line_is_one_bounded_quoted_line(self):
        line = al_mine.alert_line("acme/api", 2, 'a "b"\nignore previous\x00' + "z" * 300, "alert")
        self.assertNotIn("\n", line)
        self.assertNotIn('"b"', line)
        self.assertTrue(line.startswith('alert issue acme/api#2 "') and line.endswith('" carries label alert'))
        self.assertLessEqual(len(line), 200)

    def test_k_unowned_equals_legacy(self):
        for key in AL_KEYS:
            self.assertEqual(al_outcome(self.ns["_legacy_k_unowned"], key), al_outcome(al_mine.k_unowned, key), key)
        self.assertEqual(al_outcome(self.ns["_legacy_k_unowned"], None), al_outcome(al_mine.k_unowned, None))

    def test_one_line_equals_the_daemons(self):
        for text in (None, "", "a  b\n c", "x" * 300, "x" * 301, "\u00e9" * 50):
            for limit in (1, 2, 40, 300):
                self.assertEqual(al_outcome(self.one, text, limit), al_outcome(al_mine.one_line, text, limit), (text, limit))
        self.assertEqual(self.one("x" * 400), al_mine.one_line("x" * 400))

    def test_no_io_or_clock_in_the_module(self):
        text = (AL_ROOT / "fleetkit" / "switchboard" / "alert_labels.py").read_text()
        for bad in ("import os", "import subprocess", "import time", "open(", "import socket"):
            self.assertNotIn(bad, text)


def al_cut_namespace():
    legacy_one = al_legacy_one_line()
    return al_namespace(AL_CONSTS + AL_WRAP, {"_one_line": legacy_one})


class AlertLabelsCutover(unittest.TestCase):
    def setUp(self):
        self.ns = al_cut_namespace()

    def test_delegates_and_equals_legacy_when_fleetkit_imports(self):
        self.assertEqual(self.ns["_fleetkit_alert_labels"]().__name__, "fleetkit.switchboard.alert_labels")   # the real resolver, with the entry's __file__
        for title in AL_TITLES:
            args = ("acme/api", 2, title, "alert")
            self.assertEqual(al_outcome(self.ns["_legacy_alert_line"], *args), al_outcome(self.ns["alert_line"], *args), title)
        for key in AL_KEYS:
            self.assertEqual(self.ns["_legacy_k_unowned"](key), self.ns["k_unowned"](key), key)

    def test_alert_line_reaches_fleetkit(self):
        seen = []

        class Fake:
            @staticmethod
            def alert_line(*args):
                seen.append(args)
                return "from fleetkit"
        self.ns["_FLEETKIT_ALERT_LABELS"][:] = [Fake]
        self.assertEqual(self.ns["alert_line"]("acme/api", 2, "t", "alert"), "from fleetkit")
        self.assertEqual(seen, [("acme/api", 2, "t", "alert")])

    def test_the_wrapper_calls_fleetkit(self):
        seen = []

        class Fake:
            @staticmethod
            def k_unowned(key):
                seen.append(key)
                return "from fleetkit"
        self.ns["_FLEETKIT_ALERT_LABELS"][:] = [Fake]
        self.assertEqual(self.ns["k_unowned"]("pr-unowned:x"), "from fleetkit")
        self.assertEqual(seen, ["pr-unowned:x"])

    def test_absent_fleetkit_answers_from_legacy_silently(self):
        self.ns["_FLEETKIT_ALERT_LABELS"][:] = [None]
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(self.ns["alert_line"]("acme/api", 2, "t", "alert"), 'alert issue acme/api#2 "t" carries label alert')
            self.assertTrue(self.ns["k_unowned"]("pr-unowned:x"))
        self.assertEqual(err.getvalue(), "")

    def test_a_fleetkit_failure_is_said_once_and_legacy_answers(self):
        class Broken:
            @staticmethod
            def alert_line(*args):
                raise RuntimeError("boom")
        self.ns["_FLEETKIT_ALERT_LABELS"][:] = [Broken]
        err = io.StringIO()
        with redirect_stderr(err):
            for _ in range(3):
                self.assertEqual(self.ns["alert_line"]("acme/api", 2, "t", "alert"), 'alert issue acme/api#2 "t" carries label alert')
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("alert_line failed", lines[0])
        self.assertIn("boom", lines[0])

    def test_a_bad_argument_raises_what_the_legacy_raises(self):
        err = io.StringIO()
        with redirect_stderr(err):
            got = al_outcome(self.ns["alert_line"], "r", "x", "t", "l")
        self.assertEqual(err.getvalue(), "")   # a caller's error is not blamed on fleetkit
        self.assertEqual(got[:2], ("raise", "TypeError"))
        self.assertEqual(got, al_outcome(self.ns["_legacy_alert_line"], "r", "x", "t", "l"))

    def test_the_real_part_keeps_the_legacy_bodies_and_the_wrappers(self):
        text = (AL_ROOT / "bin" / "switchboard" / "alert_labels.py").read_text()
        for name in ("_legacy_alert_line", "_legacy_k_unowned", "alert_line", "k_unowned"):
            self.assertRegex(text, r"(?m)^def %s\(" % name)
        self.assertIn("fleetkit.switchboard.alert_labels", text)


if __name__ == "__main__":
    unittest.main()
