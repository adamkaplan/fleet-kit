"""The daemon's parse_ttl/ttl_text delegate directly to fleetkit (a missing fleetkit/ fails loudly) and answer as the legacy bodies did
(golden/reminders_p1a.json, taken before the bodies were deleted)."""
from __future__ import annotations

import ast
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

CUT_ROOT = Path(__file__).resolve().parents[2]
CUT_NAMES = ("_FLEETKIT_REMINDERS", "_fleetkit_grammar", "parse_ttl", "ttl_text", "_fleetkit_import", "_fleetkit_required", "REMINDER_TTL_MAX",
             "ReminderError")
CUT_GOLDEN = json.loads((CUT_ROOT / "tests" / "switchboard" / "golden" / "reminders_p1a.json").read_text())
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


def cut_listed(outcome):
    return json.loads(json.dumps(list(outcome), default=repr))


class CutoverDelegates(unittest.TestCase):
    def setUp(self):
        self.ns = cut_namespace()

    def test_equal_to_the_golden_answers(self):
        for arg in CUT_TTLS:
            self.assertEqual(cut_listed(cut_outcome(self.ns["parse_ttl"], arg)), CUT_GOLDEN["parse_ttl"][repr(arg)], arg)
        for arg in CUT_SECONDS:
            self.assertEqual(cut_listed(cut_outcome(self.ns["ttl_text"], arg)), CUT_GOLDEN["ttl_text"][repr(arg)], arg)

    def test_error_type_is_the_daemons(self):
        with self.assertRaises(self.ns["ReminderError"]) as got:
            self.ns["parse_ttl"]("25h")
        self.assertEqual(type(got.exception), self.ns["ReminderError"])

    def test_the_cache_is_resolved_once_and_resettable(self):
        self.ns["parse_ttl"]("30m")
        first = self.ns["_FLEETKIT_REMINDERS"][0]
        self.assertEqual(len(self.ns["_FLEETKIT_REMINDERS"]), 1)
        self.ns["parse_ttl"]("30m")
        self.assertEqual(len(self.ns["_FLEETKIT_REMINDERS"]), 1)
        self.assertIs(first, self.ns["_FLEETKIT_REMINDERS"][0])


class CutoverUsesFleetkit(unittest.TestCase):
    def setUp(self):
        self.ns = cut_namespace()

    def test_the_fleetkit_function_answers(self):
        class CutSpy:
            ReminderError = ValueError

            @staticmethod
            def parse_ttl(text):
                return "spy-ttl"

            @staticmethod
            def ttl_text(seconds):
                return "spy-text"
        self.ns["_FLEETKIT_REMINDERS"][:] = [CutSpy]
        self.assertEqual(self.ns["parse_ttl"]("30m"), "spy-ttl")
        self.assertEqual(self.ns["ttl_text"](60), "spy-text")


class CutoverFallsBack(unittest.TestCase):
    def setUp(self):
        self.ns = cut_namespace()
        self.saved = sys.modules.get("fleetkit.switchboard.reminders")

    def tearDown(self):
        if self.saved is None:
            sys.modules.pop("fleetkit.switchboard.reminders", None)
        else:
            sys.modules["fleetkit.switchboard.reminders"] = self.saved

    def test_a_missing_fleetkit_raises_import_error(self):
        import contextlib
        import io
        sys.modules["fleetkit.switchboard.reminders"] = None
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            with self.assertRaises(ImportError) as got:
                self.ns["parse_ttl"]("30m")
            with self.assertRaises(ImportError):
                self.ns["ttl_text"](60)
        self.assertIn("fleetkit", str(got.exception))
        self.assertEqual(err.getvalue(), "")

    def test_a_raising_function_propagates_with_its_own_type_and_message(self):
        class CutBroken:
            ReminderError = ValueError

            @staticmethod
            def parse_ttl(text):
                raise RuntimeError("boom")
        self.ns["_FLEETKIT_REMINDERS"][:] = [CutBroken]
        with self.assertRaises(RuntimeError) as got:
            self.ns["parse_ttl"]("30m")
        self.assertEqual(str(got.exception), "boom")


if __name__ == "__main__":
    unittest.main()
