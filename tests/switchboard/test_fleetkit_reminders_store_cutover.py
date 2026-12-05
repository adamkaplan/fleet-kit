"""The S6f-1b cutover: the daemon's read_reminders/write_reminders delegate to fleetkit and fall back to their legacy bodies."""
from __future__ import annotations

import ast
import contextlib
import io
import json
import re
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

RSC_ROOT = Path(__file__).resolve().parents[2]
RSC_NAMES = ("_FLEETKIT_REMINDERS_STORE", "_fleetkit_reminders_store", "_fleetkit_import", "_fleetkit_note", "_via_fleetkit_store", "read_reminders",
             "write_reminders", "_legacy_read_reminders", "_legacy_write_reminders", "REMINDERS", "ReminderError", "_is_number")


def rsc_outcome(fn, *args):
    try:
        return ("ok", fn(*args))
    except Exception as exc:
        return ("raise", type(exc).__name__, str(exc).replace(str(args[0]), "<dir>"))


def rsc_namespace():
    import fleetkit.switchboard.reminders_store as store
    src = (RSC_ROOT / "bin" / "switchboard" / "reminders.py").read_text()

    class RscFactError(Exception):
        pass
    ns = {"re": re, "json": json, "os": __import__("os"), "Path": Path, "FactError": RscFactError, "REMINDERS": "reminders.json",
          "__file__": str(RSC_ROOT / "bin" / "fleet-switchboard"), "load_module": lambda name: store,
          "_is_number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)}
    for node in ast.parse(src).body:
        name = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name in RSC_NAMES and name not in ("REMINDERS", "_is_number"):
            exec(compile(ast.get_source_segment(src, node), "rsc", "exec"), ns)
    return ns


@contextmanager
def rsc_dir(text=None):
    with tempfile.TemporaryDirectory() as tmp:
        if text is not None:
            (Path(tmp) / "reminders.json").write_text(text)
        yield tmp


RSC_FILES = (None, "{", "[]", '{"reminders": {}}', '{"reminders": [{"id": "a"}]}', '{"reminders": [{"id": "a", "to": "b", "at": 1, "text": "t"}]}',
             '{"reminders": [{"id": "a", "to": "b", "at": 1, "text": "t", "condition": 3}]}', "[" * 70)
RSC_ITEMS = ([], [{"id": "a", "to": "b", "at": 1.5, "text": "t"}])


class RscBroken:
    class ReminderError(ValueError):
        pass

    @staticmethod
    def read_reminders(state_dir, parse=None):
        raise RuntimeError("boom")

    @staticmethod
    def write_reminders(state_dir, items):
        raise KeyError("boom")


class CutoverStoreDelegates(unittest.TestCase):
    def setUp(self):
        self.ns = rsc_namespace()

    def test_read_equals_legacy_over_the_inputs(self):
        for text in RSC_FILES:
            with rsc_dir(text) as tmp:
                self.assertEqual(rsc_outcome(self.ns["_legacy_read_reminders"], tmp), rsc_outcome(self.ns["read_reminders"], tmp), text)
        self.assertIsNotNone(self.ns["_fleetkit_reminders_store"]())

    def test_write_equals_legacy_and_bytes_match(self):
        for items in RSC_ITEMS:
            with rsc_dir() as one, rsc_dir() as two:
                self.ns["_legacy_write_reminders"](one, items)
                self.ns["write_reminders"](two, items)
                self.assertEqual((Path(one) / "reminders.json").read_bytes(), (Path(two) / "reminders.json").read_bytes())

    def test_error_type_and_message_are_the_daemons(self):
        with rsc_dir("[]") as tmp:
            with self.assertRaises(self.ns["ReminderError"]) as got:
                self.ns["read_reminders"](tmp)
            self.assertEqual(type(got.exception), self.ns["ReminderError"])
            self.assertEqual(str(got.exception), rsc_outcome(self.ns["_legacy_read_reminders"], tmp)[2].replace("<dir>", tmp))

    def test_the_cache_is_resolved_once_and_resettable(self):
        first = self.ns["_fleetkit_reminders_store"]()
        self.assertEqual(len(self.ns["_FLEETKIT_REMINDERS_STORE"]), 1)
        self.assertIs(first, self.ns["_fleetkit_reminders_store"]())
        self.ns["_FLEETKIT_REMINDERS_STORE"].clear()
        self.assertIs(first, self.ns["_fleetkit_reminders_store"]())


class CutoverStoreFallsBack(unittest.TestCase):
    def setUp(self):
        self.ns = rsc_namespace()
        self.saved = sys.modules.get("fleetkit.switchboard.reminders_store")

    def tearDown(self):
        if self.saved is None:
            sys.modules.pop("fleetkit.switchboard.reminders_store", None)
        else:
            sys.modules["fleetkit.switchboard.reminders_store"] = self.saved

    def test_import_absent_is_silent_and_legacy_answers(self):
        sys.modules["fleetkit.switchboard.reminders_store"] = None
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            with rsc_dir('{"reminders": []}') as tmp:
                self.assertEqual(self.ns["read_reminders"](tmp), [])
                self.ns["write_reminders"](tmp, [])
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(self.ns["_FLEETKIT_REMINDERS_STORE"], [None])

    def test_missing_attribute(self):
        self.ns["_FLEETKIT_REMINDERS_STORE"][:] = [object()]
        with rsc_dir('{"reminders": []}') as tmp:
            self.assertEqual(self.ns["read_reminders"](tmp), [])
            self.ns["write_reminders"](tmp, [])

    def test_a_raising_function_twice_writes_two_lines_and_returns_legacy_twice(self):
        self.ns["_FLEETKIT_REMINDERS_STORE"][:] = [RscBroken]
        err = io.StringIO()
        with contextlib.redirect_stderr(err), rsc_dir('{"reminders": []}') as tmp:
            self.assertEqual(self.ns["read_reminders"](tmp), [])
            self.assertEqual(self.ns["read_reminders"](tmp), [])
            self.ns["write_reminders"](tmp, RSC_ITEMS[1])
            self.ns["write_reminders"](tmp, RSC_ITEMS[1])
            self.assertEqual(json.loads((Path(tmp) / "reminders.json").read_text())["reminders"], RSC_ITEMS[1])
        self.assertEqual(err.getvalue().count("fleetkit read_reminders failed (RuntimeError: boom)"), 2)
        self.assertEqual(err.getvalue().count("fleetkit write_reminders failed (KeyError"), 2)

    def test_a_failed_fleetkit_write_leaves_the_old_file_until_the_legacy_one_writes(self):
        class RscFailing:
            ReminderError = ValueError

            @staticmethod
            def write_reminders(state_dir, items):
                raise OSError("disk")
        self.ns["_FLEETKIT_REMINDERS_STORE"][:] = [RscFailing]
        with rsc_dir('{"reminders": []}') as tmp, contextlib.redirect_stderr(io.StringIO()):
            self.ns["write_reminders"](tmp, RSC_ITEMS[1])
            self.assertEqual(json.loads((Path(tmp) / "reminders.json").read_text())["reminders"], RSC_ITEMS[1])

    def test_a_fleetkit_refusal_is_reraised_as_the_daemons_error(self):
        class RscRefuses:
            class ReminderError(ValueError):
                pass

            @staticmethod
            def read_reminders(state_dir, parse=None):
                raise RscRefuses.ReminderError("planted")
        self.ns["_FLEETKIT_REMINDERS_STORE"][:] = [RscRefuses]
        with self.assertRaises(self.ns["ReminderError"]) as got:
            self.ns["read_reminders"]("/nowhere")
        self.assertEqual(str(got.exception), "planted")


if __name__ == "__main__":
    unittest.main()
