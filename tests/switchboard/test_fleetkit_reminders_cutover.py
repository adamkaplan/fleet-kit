"""The S6f-1a cutover: the daemon's parse_ttl/ttl_text delegate to fleetkit and fall back to their legacy bodies."""
from __future__ import annotations

import ast
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

CUT_ROOT = Path(__file__).resolve().parents[2]
CUT_NAMES = ("_FLEETKIT_REMINDERS", "_fleetkit_reminders", "_via_fleetkit", "parse_ttl", "ttl_text", "_legacy_parse_ttl",
             "_legacy_ttl_text", "_fleetkit_import", "_fleetkit_note", "REMINDER_TTL_MAX", "ReminderError")
CUT_TTLS = ("0s", "1s", "24h", "25h", "999999999d", 30, None, "30m", " 2h ", "1440m", "1441m", "x" * 60)
CUT_SECONDS = (1, 59, 60, 1800, 3600, 5400, 7200, 86400, 0)


def cut_outcome(fn, *args):
    try:
        return ("ok", fn(*args))
    except Exception as exc:
        return ("raise", type(exc).__name__, str(exc))


def cut_namespace():
    text = (CUT_ROOT / "bin" / "switchboard" / "reminders.py").read_text()
    units = (CUT_ROOT / "bin" / "switchboard" / "handoff.py").read_text()
    class CutFactError(Exception):
        pass
    ns = {"re": re, "FactError": CutFactError, "__file__": str(CUT_ROOT / "bin" / "fleet-switchboard")}
    sources = []
    for src in (units, text):
        for node in ast.parse(src).body:
            name = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else (
                node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
            if name in CUT_NAMES + ("REMINDER_UNITS",):
                sources.append(ast.get_source_segment(src, node))
    for code in sources:
        exec(compile(code, "cut", "exec"), ns)
    return ns


class CutoverDelegates(unittest.TestCase):
    def setUp(self):
        self.ns = cut_namespace()

    def test_equal_to_legacy_when_fleetkit_imports(self):
        for arg in CUT_TTLS:
            self.assertEqual(cut_outcome(self.ns["_legacy_parse_ttl"], arg), cut_outcome(self.ns["parse_ttl"], arg), arg)
        for arg in CUT_SECONDS:
            self.assertEqual(cut_outcome(self.ns["_legacy_ttl_text"], arg), cut_outcome(self.ns["ttl_text"], arg), arg)
        self.assertIsNotNone(self.ns["_fleetkit_reminders"]())

    def test_error_type_and_message_are_the_daemons(self):
        with self.assertRaises(self.ns["ReminderError"]) as got:
            self.ns["parse_ttl"]("25h")
        self.assertEqual(type(got.exception), self.ns["ReminderError"])
        self.assertEqual(str(got.exception), cut_outcome(self.ns["_legacy_parse_ttl"], "25h")[2])

    def test_the_cache_is_resolved_once_and_resettable(self):
        first = self.ns["_fleetkit_reminders"]()
        self.assertEqual(len(self.ns["_FLEETKIT_REMINDERS"]), 1)
        self.assertIs(first, self.ns["_fleetkit_reminders"]())
        self.assertEqual(len(self.ns["_FLEETKIT_REMINDERS"]), 1)
        self.ns["_FLEETKIT_REMINDERS"].clear()
        self.assertIs(first, self.ns["_fleetkit_reminders"]())


class CutoverUsesFleetkit(unittest.TestCase):
    def test_the_fleetkit_function_answers_when_there_is_one(self):
        ns = cut_namespace()

        class CutSpy:
            ReminderError = ValueError

            @staticmethod
            def parse_ttl(text):
                return "spy-ttl"

            @staticmethod
            def ttl_text(seconds):
                return "spy-text"
        ns["_FLEETKIT_REMINDERS"][:] = [CutSpy]
        self.assertEqual(ns["parse_ttl"]("30m"), "spy-ttl")
        self.assertEqual(ns["ttl_text"](60), "spy-text")


class CutoverFallsBack(unittest.TestCase):
    def setUp(self):
        self.ns = cut_namespace()
        self.saved = sys.modules.get("fleetkit.switchboard.reminders")

    def tearDown(self):
        if self.saved is None:
            sys.modules.pop("fleetkit.switchboard.reminders", None)
        else:
            sys.modules["fleetkit.switchboard.reminders"] = self.saved

    def both(self):
        for arg in CUT_TTLS:
            self.assertEqual(cut_outcome(self.ns["_legacy_parse_ttl"], arg), cut_outcome(self.ns["parse_ttl"], arg), arg)
        for arg in CUT_SECONDS:
            self.assertEqual(cut_outcome(self.ns["_legacy_ttl_text"], arg), cut_outcome(self.ns["ttl_text"], arg), arg)

    def test_import_failure(self):
        sys.modules["fleetkit.switchboard.reminders"] = None
        self.both()
        self.assertEqual(self.ns["_FLEETKIT_REMINDERS"], [None])

    def test_a_broken_fleetkit_import_is_said_once_on_stderr(self):
        import contextlib
        import io

        class CutBrokenFinder:
            @staticmethod
            def find_spec(name, path=None, target=None):
                if name == "fleetkit.switchboard.reminders":
                    raise SyntaxError("planted")
                return None
        sys.modules.pop("fleetkit.switchboard.reminders", None)
        sys.meta_path.insert(0, CutBrokenFinder)
        err = io.StringIO()
        try:
            with contextlib.redirect_stderr(err):
                self.assertEqual(self.ns["parse_ttl"]("30m"), 1800)
        finally:
            sys.meta_path.remove(CutBrokenFinder)
        self.assertEqual(err.getvalue().count("did not import"), 1)

    def test_missing_attribute(self):
        self.ns["_FLEETKIT_REMINDERS"][:] = [object()]
        self.both()

    def test_raising_fleetkit_function(self):
        class CutBroken:
            ReminderError = ValueError

            @staticmethod
            def parse_ttl(text):
                raise RuntimeError("boom")

            @staticmethod
            def ttl_text(seconds):
                raise KeyError("boom")
        self.ns["_FLEETKIT_REMINDERS"][:] = [CutBroken]
        import contextlib
        import io
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.both()
        self.assertIn("fleetkit parse_ttl failed", err.getvalue())
        self.assertEqual(err.getvalue().count("fleetkit parse_ttl failed"), len(CUT_TTLS))
        self.assertEqual(err.getvalue().count("fleetkit ttl_text failed"), len(CUT_SECONDS))

    def test_a_raising_function_twice_writes_two_lines_and_returns_legacy_twice(self):
        class CutBroken:
            ReminderError = ValueError

            @staticmethod
            def parse_ttl(text):
                raise RuntimeError("boom")
        self.ns["_FLEETKIT_REMINDERS"][:] = [CutBroken]
        import contextlib
        import io
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(self.ns["parse_ttl"]("30m"), 1800)
            self.assertEqual(self.ns["parse_ttl"]("30m"), 1800)
        self.assertEqual(err.getvalue().count("fleetkit parse_ttl failed (RuntimeError: boom)"), 2)


if __name__ == "__main__":
    unittest.main()
