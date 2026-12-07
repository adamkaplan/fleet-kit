"""The S6f-1c cutover: the daemon's six reminder time-grammar functions delegate to fleetkit and fall back to their legacy bodies."""
from __future__ import annotations

import ast
import contextlib
import datetime
import hashlib
import io
import json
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
GCC_MINE = ("grid_when", "parse_every", "delayed_text", "parse_when", "next_tick")   # part 2 of the reminders deletion: no legacy body, direct delegation, golden digests
GCC_FUNCS = ("_fleetkit_import", "_fleetkit_reminders", "_fleetkit_note", "_via_fleetkit", "_fleetkit_required", "_fleetkit_grammar") + GCC_NAMES + tuple(
    "_legacy_" + n for n in GCC_NAMES if n not in GCC_MINE)
GCC_GOLDEN = json.loads((GCC_ROOT / "tests" / "switchboard" / "golden" / "reminders_part2.json").read_text())["grammar"]
GCC_P1A = json.loads((GCC_ROOT / "tests" / "switchboard" / "golden" / "reminders_p1a.json").read_text())["parse_when"]   # parse_when: lost its legacy body in p3-delete-reminders-p1a
GCC_M3 = json.loads((GCC_ROOT / "tests" / "switchboard" / "golden" / "reminders_m3.json").read_text())["next_tick"]   # next_tick: lost its legacy body in p3-delete-reminders-m3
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


def gcc_digest(value):
    return hashlib.sha256(json.dumps(value, default=repr).encode()).hexdigest()


def gcc_legacy(ns, name, args):
    """The answer of the legacy body, or for a deleted one the golden digest taken from it (compared by digest)."""
    return gcc_run(ns["_legacy_" + name], args)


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
                if name == "parse_when":
                    self.assertEqual(list(json.loads(json.dumps(new))), GCC_P1A[repr(args)], (name, args))
                    continue
                if name == "next_tick":
                    self.assertEqual(new, ("ok", GCC_M3["results"][GCC_M3["cases"].index(list(args))]), (name, args))
                    continue
                if name in GCC_MINE:
                    self.assertEqual(gcc_digest(json.loads(json.dumps(new))), GCC_GOLDEN["gcc:%s:%r" % (name, args)], (name, args))
                    continue
                self.assertEqual(new, gcc_legacy(self.ns, name, args), (name, args))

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
        self.assertEqual(str(ctx.exception), gcc_run(self.ns["parse_every"], ("7m",))[2])
        self.assertNotIn("_legacy_parse_every", self.ns)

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
                if name in GCC_MINE:
                    self.assertEqual(got[:2], ("err", "ImportError"), (name, got))   # loud, naming the fleetkit directory
                    self.assertIn("fleetkit/", got[2])
                else:
                    self.assertEqual(got, gcc_legacy(self.ns, name, args))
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
                    if name in GCC_MINE:   # no legacy body: the failure propagates with its message and nothing is written
                        self.assertEqual((got, err), (("err", "RuntimeError", "broken"), ""), name)
                        continue
                    self.assertEqual(got, gcc_legacy(self.ns, name, args))
                    self.assertEqual(len(err.splitlines()), 1, (name, err))
                    self.assertIn(name, err)
                    self.assertIn("RuntimeError: broken", err)
        finally:
            for n, fn in saved.items():
                setattr(mod, n, fn)


if __name__ == "__main__":
    unittest.main()
