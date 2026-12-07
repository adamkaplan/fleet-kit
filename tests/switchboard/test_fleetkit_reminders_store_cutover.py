"""The daemon's read_reminders/write_reminders delegate directly to fleetkit (a missing fleetkit/ fails loudly) and answer as the legacy
bodies did (golden/reminders_p1a.json, taken before the bodies were deleted)."""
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
RSC_NAMES = ("_FLEETKIT_REMINDERS_STORE", "_parse_record_json", "_fleetkit_import", "_fleetkit_required", "_fleetkit_store_direct", "read_reminders",
             "write_reminders", "REMINDERS", "ReminderError", "_is_number")
RSC_GOLDEN = json.loads((RSC_ROOT / "tests" / "switchboard" / "golden" / "reminders_p1a.json").read_text())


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


class CutoverStoreDelegates(unittest.TestCase):
    def setUp(self):
        self.ns = rsc_namespace()

    def test_read_equals_the_golden_answers(self):
        for text in RSC_FILES:
            with rsc_dir(text) as tmp:
                self.assertEqual(list(rsc_outcome(self.ns["read_reminders"], tmp)), RSC_GOLDEN["read_reminders"][repr(text)], text)

    def test_write_bytes_match_the_golden_file(self):
        for items in RSC_ITEMS:
            with rsc_dir() as two:
                self.ns["write_reminders"](two, items)
                self.assertEqual((Path(two) / "reminders.json").read_text(), RSC_GOLDEN["write_reminders"][repr(items)])

    def test_error_type_is_the_daemons(self):
        with rsc_dir("[]") as tmp:
            with self.assertRaises(self.ns["ReminderError"]) as got:
                self.ns["read_reminders"](tmp)
            self.assertEqual(type(got.exception), self.ns["ReminderError"])

    def test_the_cache_is_resolved_once_and_resettable(self):
        with rsc_dir('{"reminders": []}') as tmp:
            self.ns["read_reminders"](tmp)
            first = self.ns["_FLEETKIT_REMINDERS_STORE"][0]
            self.assertEqual(len(self.ns["_FLEETKIT_REMINDERS_STORE"]), 1)
            self.ns["read_reminders"](tmp)
            self.assertIs(first, self.ns["_FLEETKIT_REMINDERS_STORE"][0])


class CutoverStoreFallsBack(unittest.TestCase):
    def setUp(self):
        self.ns = rsc_namespace()
        self.saved = sys.modules.get("fleetkit.switchboard.reminders_store")

    def tearDown(self):
        if self.saved is None:
            sys.modules.pop("fleetkit.switchboard.reminders_store", None)
        else:
            sys.modules["fleetkit.switchboard.reminders_store"] = self.saved

    def test_a_missing_fleetkit_raises_import_error_and_writes_nothing(self):
        sys.modules["fleetkit.switchboard.reminders_store"] = None
        err = io.StringIO()
        with contextlib.redirect_stderr(err), rsc_dir('{"reminders": []}') as tmp:
            with self.assertRaises(ImportError) as got:
                self.ns["read_reminders"](tmp)
            with self.assertRaises(ImportError):
                self.ns["write_reminders"](tmp, [])
        self.assertIn("fleetkit", str(got.exception))
        self.assertEqual(err.getvalue(), "")

    def test_a_raising_function_propagates_with_its_own_type_and_message(self):
        class RscBroken:
            ReminderError = ValueError

            @staticmethod
            def write_reminders(state_dir, items):
                raise KeyError("boom")
        self.ns["_FLEETKIT_REMINDERS_STORE"][:] = [RscBroken]
        with self.assertRaises(KeyError) as got:
            self.ns["write_reminders"]("/nowhere", [])
        self.assertIn("boom", str(got.exception))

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
