"""The S6f-1c cutover: the daemon's six reminder time-grammar functions delegate to fleetkit and fall back to their legacy bodies."""
from __future__ import annotations

import ast
import contextlib
import datetime
import io
import re
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

GCC_ROOT = Path(__file__).resolve().parents[2]
GCC_NOW = 1700000000.0
GCC_CONSTS = ("_FLEETKIT_REMINDERS",)
GCC_NAMES = ("parse_when", "grid_when", "parse_every", "next_tick", "delayed_text", "queue_age")
GCC_FUNCS = ("_fleetkit_import", "_fleetkit_reminders", "_fleetkit_note", "_via_fleetkit") + GCC_NAMES + tuple("_legacy_" + n for n in GCC_NAMES)
GCC_CASES = {
    "parse_when": [("30m", GCC_NOW), ("+2h", GCC_NOW), ("1d", GCC_NOW), ("2030-01-02T09:00:00Z", GCC_NOW), ("2030-01-02T09:00:00", GCC_NOW),
                   ("soon", GCC_NOW), ("", GCC_NOW)],
    "grid_when": [("10m", GCC_NOW), ("20m", GCC_NOW), ("2030-01-02T09:00:00Z", GCC_NOW), ("2030-01-02T09:07:00Z", GCC_NOW),
                  ("2001-01-02T09:00:00Z", GCC_NOW), ("x" * 90, GCC_NOW)],
    "parse_every": [("15m",), ("1h",), ("7m",), ("1d",), ("",), ("junk" * 20,), (30,)],
    "next_tick": [(1000.0, 900, 1000.0), (1000.0, 900, 5000.5), (1000.0, 900, 0.0)],
    "delayed_text": [("hello", GCC_NOW), ("two\nlines", 0)],
    "queue_age": [(0,), (-5,), (59,), (7199,), (7200,), (90000,)],
}


def gcc_namespace():
    import fleetkit.switchboard.reminders  # noqa: F401
    src = (GCC_ROOT / "bin" / "switchboard" / "reminders.py").read_text()

    class GccReminderError(ValueError):
        pass
    ns = {"datetime": datetime.datetime, "re": re, "time": time, "ReminderError": GccReminderError, "__file__": str(GCC_ROOT / "bin" / "fleet-switchboard"),
          "iso": lambda e: datetime.datetime.fromtimestamp(e, datetime.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
          "REMINDER_UNITS": {"s": 1, "m": 60, "h": 3600, "d": 86400}, "GRID_SECONDS": 900}
    for node in ast.parse(src).body:
        name = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name in GCC_CONSTS + GCC_FUNCS:
            exec(compile(ast.get_source_segment(src, node), "gcc", "exec"), ns)
    return ns


def gcc_run(fn, args):
    try:
        return ("ok", fn(*args))
    except Exception as err:
        return ("err", type(err).__name__, str(err))


def gcc_stderr(fn, *args):
    buf = io.StringIO()
    with contextlib.redirect_stderr(buf):
        out = fn(*args)
    return out, buf.getvalue()


class GccDelegates(unittest.TestCase):
    def setUp(self):
        self.ns = gcc_namespace()
        self.ns["_FLEETKIT_REMINDERS"].clear()

    def test_wrappers_equal_legacy_bodies(self):
        for name, cases in GCC_CASES.items():
            for args in cases:
                new = gcc_run(self.ns[name], args)
                old = gcc_run(self.ns["_legacy_" + name], args)
                self.assertEqual(new, old, (name, args))

    def test_the_fleetkit_function_answers(self):
        calls = []
        mod = self.ns["_fleetkit_reminders"]()
        self.assertIsNotNone(mod)
        real = mod.queue_age
        mod.queue_age = lambda s: calls.append(s) or "via"
        try:
            self.assertEqual(self.ns["queue_age"](5), "via")
        finally:
            mod.queue_age = real
        self.assertEqual(calls, [5])

    def test_refusal_is_the_daemons_error_with_the_same_message(self):
        with self.assertRaises(self.ns["ReminderError"]) as ctx:
            self.ns["parse_every"]("7m")
        with self.assertRaises(self.ns["ReminderError"]) as legacy:
            self.ns["_legacy_parse_every"]("7m")
        self.assertEqual(str(ctx.exception), str(legacy.exception))

    def test_resolver_caches(self):
        first = self.ns["_fleetkit_reminders"]()
        self.assertEqual(len(self.ns["_FLEETKIT_REMINDERS"]), 1)
        self.assertIs(self.ns["_fleetkit_reminders"](), first)
        self.assertEqual(len(self.ns["_FLEETKIT_REMINDERS"]), 1)


class GccFallsBack(unittest.TestCase):
    def setUp(self):
        self.ns = gcc_namespace()
        self.ns["_FLEETKIT_REMINDERS"].clear()

    def test_absent_package_answers_legacy_without_stderr(self):
        self.ns["_FLEETKIT_REMINDERS"][:] = [None]
        for name, cases in GCC_CASES.items():
            for args in cases:
                got, err = gcc_stderr(gcc_run, self.ns[name], args)
                self.assertEqual(got, gcc_run(self.ns["_legacy_" + name], args))
                self.assertEqual(err, "")

    def test_import_forced_to_fail_is_not_noted_when_the_package_is_absent(self):
        saved = {k: sys.modules.pop(k) for k in list(sys.modules) if k == "fleetkit" or k.startswith("fleetkit.")}
        sys.modules["fleetkit"] = None
        try:
            got, err = gcc_stderr(self.ns["queue_age"], 7300)
        finally:
            sys.modules.pop("fleetkit", None)
            sys.modules.update(saved)
        self.assertEqual(got, "2h")
        self.assertEqual(err, "")
        self.assertEqual(self.ns["_FLEETKIT_REMINDERS"], [None])

    def test_a_raising_fleetkit_function_falls_back_with_one_line_each_time(self):
        mod = self.ns["_fleetkit_reminders"]()
        saved = {n: getattr(mod, n) for n in GCC_NAMES}

        def boom(*a):
            raise RuntimeError("broken")
        try:
            for n in GCC_NAMES:
                setattr(mod, n, boom)
            for name, cases in GCC_CASES.items():
                args = cases[0]
                for _ in range(2):
                    got, err = gcc_stderr(gcc_run, self.ns[name], args)
                    self.assertEqual(got, gcc_run(self.ns["_legacy_" + name], args))
                    # the unchanged legacy grid_when calls the public parse_when, which notes its own failure too
                    self.assertEqual(len(err.splitlines()), 2 if name == "grid_when" else 1, (name, err))
                    self.assertIn(name, err)
                    self.assertIn("RuntimeError: broken", err)
        finally:
            for n, fn in saved.items():
                setattr(mod, n, fn)


if __name__ == "__main__":
    unittest.main()
