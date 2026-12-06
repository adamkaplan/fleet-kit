"""fleetkit.switchboard.reminders_repeat: parity with the legacy bodies in bin/switchboard/reminders.py (parsed with ast, never imported),
and the daemon's cutover wrappers (the real `_via_fleetkit_repeat` and the real public functions, executed from the source)."""
from __future__ import annotations

import ast
import io
import json
import os
import stat
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import reminders_repeat as rpx_mine  # noqa: E402
from fleetkit.switchboard import reminders_store as rpx_store  # noqa: E402

RPX_ROOT = Path(__file__).resolve().parents[2]
RPX_SRC = (RPX_ROOT / "bin" / "switchboard" / "reminders.py").read_text()
RPX_NAMES = ("read_record_file", "repeat_key", "last_send_at", "repeat_held", "repeat_record", "add_repeat_reminder")
RPX_NOW = 1767268800.0


class RpxReminderError(Exception):
    pass


def rpx_add(state_dir, to, at, created, text, **more):
    """A stand-in for the daemon's add_reminder: stores one line in the state dir and returns the item."""
    item = {"to": to, "at": at, "text": text}
    with open(os.path.join(str(state_dir), "added.log"), "a") as handle:
        handle.write(json.dumps(item) + "\n")
    return item


def rpx_namespace(mod=None):
    ns = {"os": os, "stat": stat, "json": json, "Path": Path, "ReminderError": RpxReminderError, "REPEAT_FILE": "reminder-repeats.json",
          "REPEAT_WINDOW": 6 * 3600, "RECORD_CAP": 1000000, "LAST_REPORT_FILE": "last-reports.json", "reminders_lock": rpx_store.reminders_lock,
          "load_module": lambda name: types.SimpleNamespace(parse_bounded=rpx_store.parse_bounded),
          "_is_number": lambda value: isinstance(value, (int, float)) and not isinstance(value, bool), "add_reminder": rpx_add,
          "_FLEETKIT_REMINDERS_REPEAT": [], "_fleetkit_note": lambda n, e: sys.stderr.write("note %s %s\n" % (n, e)),
          "_fleetkit_import": lambda cache, modname, probe: mod}
    funcs = {n.name: n for n in ast.parse(RPX_SRC).body if isinstance(n, ast.FunctionDef)}
    for name in tuple("_legacy_" + n for n in RPX_NAMES) + RPX_NAMES + ("_repeat_read", "_via_fleetkit_repeat"):
        exec(compile(ast.get_source_segment(RPX_SRC, funcs[name]), name, "exec"), ns)
    ns["_read_small"] = lambda state_dir, name: (lambda raw: {k: v for k, v in raw.items() if isinstance(v, dict)} if isinstance(raw, dict) else {})(
        ns["read_record_file"](Path(state_dir) / name))
    return ns


def rpx_files(root):
    return {p.name: p.read_bytes() for p in sorted(Path(root).iterdir()) if p.is_file() and not p.name.endswith(".lock")}


class RpxParity(unittest.TestCase):
    def setUp(self):
        self.legacy = rpx_namespace()

    def test_read_record_file_over_files(self):
        deep = "[" * 100 + "]" * 100
        cases = {"dict": '{"a": 1}', "list": "[1, 2]", "deep": deep, "bad": "{", "empty": "", "big": '{"a": "%s"}' % ("x" * 3000)}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, text in cases.items():
                (root / name).write_text(text)
            (root / "utf").write_bytes(b'{"a": "\xff"}')
            (root / "link").symlink_to(root / "dict")
            os.mkfifo(str(root / "fifo"))
            (root / "dir").mkdir()
            for name in list(cases) + ["utf", "link", "fifo", "dir", "missing"]:
                for cap in (1000000, 100):
                    self.assertEqual(self.legacy["_legacy_read_record_file"](root / name, cap), rpx_mine.read_record_file(root / name, cap), (name, cap))

    def test_repeat_key_and_last_send_over_tables(self):
        for args in (("k", "s", "t"), ("", "", ""), (1, None, 2.5)):
            self.assertEqual(self.legacy["_legacy_repeat_key"](*args), rpx_mine.repeat_key(*args))
        sends = [{}, {"w": {"send_to": {"r": 5}}}, {"w": {"send_to": {"r": 5.5}}}, {"w": {"send_to": {"r": "5"}}}, {"w": {"send_to": {"r": True}}},
                 {"w": {"send_to": [1]}}, {"w": {"send_to": None}}, {"w": {"state": "x"}}, {"w": 5}, [1], {"w": {"send_to": {"q": 1}}}]
        for data in sends:
            with tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / "last-reports.json").write_text(json.dumps(data))
                self.assertEqual(self.legacy["_legacy_last_send_at"](tmp, "w", "r"), rpx_mine.last_send_at(tmp, "w", "r"), data)
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.legacy["_legacy_last_send_at"](tmp, "w", "r"), rpx_mine.last_send_at(tmp, "w", "r"))

    def held_table(self):
        key = "k|s|t"
        records = [None, {}, {key: {"state": "a", "at": RPX_NOW}}, {key: {"state": "a", "at": "x"}}, {key: "str"}, [1],
                   {key: {"state": "b", "at": RPX_NOW}}]
        for rec in records:
            for state in ("a", "b"):
                for delta in (-100, 0, 100, 6 * 3600 - 1, 6 * 3600, 10 ** 6):
                    for first in (False, True):
                        for answered in (None, RPX_NOW - 5, RPX_NOW + 50, RPX_NOW + 6 * 3600 + 1):
                            for window in (None, 60):
                                yield rec, state, RPX_NOW + delta, first, answered, window

    def test_repeat_held_over_generated_tables(self):
        for rec, state, now, first, answered, window in self.held_table():
            with tempfile.TemporaryDirectory() as tmp:
                if rec is not None:
                    (Path(tmp) / "reminder-repeats.json").write_text(json.dumps(rec))
                args = (tmp, "t", "k", "s", state, now)
                kw = {"first": first, "answered_at": answered, "window": window}
                self.assertEqual(self.legacy["_legacy_repeat_held"](*args, **kw), rpx_mine.repeat_held(*args, **kw), (rec, args, kw))

    def test_repeat_record_writes_the_same_bytes(self):
        olds = [None, {}, {"x|y|z": {"state": "a", "at": RPX_NOW - 7 * 3600}}, {"x|y|z": {"state": "a", "at": RPX_NOW - 13 * 3600}},
                {"bad": 5, "bad2": {"at": "x"}}, [1], {"k|s|t": {"state": "old", "at": RPX_NOW - 1}}]
        for old in olds:
            for window in (None, 3600):
                dirs = []
                for fn in (self.legacy["_legacy_repeat_record"], rpx_mine.repeat_record):
                    tmp = tempfile.TemporaryDirectory()
                    self.addCleanup(tmp.cleanup)
                    if old is not None:
                        (Path(tmp.name) / "reminder-repeats.json").write_text(json.dumps(old))
                    fn(tmp.name, "t", "k", "s", "new", RPX_NOW, window=window)
                    dirs.append(rpx_files(tmp.name))
                self.assertEqual(dirs[0], dirs[1], (old, window))
                self.assertEqual(set(dirs[0]), {"reminder-repeats.json"})

    def test_add_repeat_reminder_stores_and_records_alike_and_holds_a_repeat(self):
        results = []
        for fn, extra in ((self.legacy["_legacy_add_repeat_reminder"], {}), (rpx_mine.add_repeat_reminder, {"add": rpx_add})):
            with tempfile.TemporaryDirectory() as tmp:
                got = [fn(tmp, "t", RPX_NOW + i * 100, RPX_NOW, "hello", "k", "s", state, **extra) for i, state in enumerate(("a", "a", "b"))]
                results.append((got, rpx_files(tmp)))
        self.assertEqual(results[0], results[1])
        self.assertIsNone(results[0][0][1])
        self.assertIsNotNone(results[0][0][0])

    def test_a_failed_add_records_nothing(self):
        def failing(*args, **kwargs):
            raise RpxReminderError("no")
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(rpx_mine.RepeatWriteError):
                rpx_mine.add_repeat_reminder(tmp, "t", RPX_NOW, RPX_NOW, "x", "k", "s", "a", add=failing)
            self.assertEqual(rpx_files(tmp), {})
            with self.assertRaises(ValueError):
                rpx_mine.add_repeat_reminder(tmp, "t", RPX_NOW, RPX_NOW, "x", "k", "s", "a")


class RpxCutover(unittest.TestCase):
    """The real wrappers and the real `_via_fleetkit_repeat`, with the real module (or a broken one) behind them."""

    def calls(self, tmp):
        return {"read_record_file": (Path(tmp) / "reminder-repeats.json", 1000000), "repeat_key": ("k", "s", "t"),
                "last_send_at": (tmp, "w", "r"), "repeat_held": (tmp, "t", "k", "s", "a", RPX_NOW + 10),
                "repeat_record": (tmp, "t", "k", "s", "a", RPX_NOW), "add_repeat_reminder": (tmp, "t", RPX_NOW + 500, RPX_NOW, "hi", "k", "s", "b")}

    def test_delegates_and_absent_fleetkit_uses_the_legacy_body(self):
        for mod in (rpx_mine, None):
            ns = rpx_namespace(mod)
            with tempfile.TemporaryDirectory() as tmp:
                err = io.StringIO()
                with redirect_stderr(err):
                    ns["repeat_record"](tmp, "t", "k", "s", "a", RPX_NOW)
                    self.assertTrue(ns["repeat_held"](tmp, "t", "k", "s", "a", RPX_NOW + 10))
                    self.assertIsNotNone(ns["read_record_file"](Path(tmp) / "reminder-repeats.json"))
                    self.assertEqual(ns["repeat_key"]("k", "s", "t"), "k|s|t")
                    self.assertIsNone(ns["last_send_at"](tmp, "w", "r"))
                    self.assertIsNone(ns["add_repeat_reminder"](tmp, "t", RPX_NOW + 20, RPX_NOW, "hi", "k", "s", "a"))
                    self.assertIsNotNone(ns["add_repeat_reminder"](tmp, "t", RPX_NOW + 20, RPX_NOW, "hi", "k", "s", "b"))
                self.assertEqual(err.getvalue(), "")
                self.assertEqual(len((Path(tmp) / "added.log").read_text().splitlines()), 1)

    def test_the_repeat_path_of_the_daemon_goes_through_the_public_reader(self):
        seen = []
        ns = rpx_namespace(rpx_mine)
        real = ns["read_record_file"]
        ns["read_record_file"] = lambda path, cap=1000000: (seen.append(str(path)), real(path, cap))[1]
        with tempfile.TemporaryDirectory() as tmp:
            ns["_legacy_repeat_held"](tmp, "t", "k", "s", "a", RPX_NOW)
            self.assertEqual(seen, [str(Path(tmp) / "reminder-repeats.json")])
        node = [n for n in ast.parse(RPX_SRC).body if isinstance(n, ast.FunctionDef) and n.name == "_repeat_read"][0]
        names = {getattr(c.func, "id", "") for c in ast.walk(node) if isinstance(c, ast.Call)}
        self.assertIn("read_record_file", names)
        self.assertNotIn("_legacy_read_record_file", names)

    def test_a_failure_before_any_write_falls_back_with_one_stderr_line(self):
        def boom(*a, **k):
            raise RuntimeError("boom")
        broken = types.SimpleNamespace(RepeatWriteError=rpx_mine.RepeatWriteError, **{n: boom for n in RPX_NAMES})
        ns = rpx_namespace(broken)
        with tempfile.TemporaryDirectory() as tmp:
            for name, args in self.calls(tmp).items():
                if name in ("repeat_record", "add_repeat_reminder"):
                    continue
                err = io.StringIO()
                with redirect_stderr(err):
                    got = ns[name](*args)
                self.assertEqual(got, getattr(rpx_mine, name)(*args) if name != "read_record_file" else None, name)
                self.assertIn("boom", err.getvalue(), name)   # one line per failing call (the legacy
                self.assertTrue(err.getvalue().startswith("note " + name), name)                          # last_send_at reads through the public reader)
            # a plain failure of a write function is a failure BEFORE a write: the legacy body answers
            err = io.StringIO()
            with redirect_stderr(err):
                ns["repeat_record"](tmp, "t", "k", "s", "a", RPX_NOW)
            self.assertIn("boom", err.getvalue())
            self.assertTrue((Path(tmp) / "reminder-repeats.json").exists())

    def test_a_failure_after_a_possible_write_is_raised_and_never_retried(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "reminder-repeats.json").mkdir()   # the temp file is written but cannot replace a directory: the write failed
            ns = rpx_namespace(rpx_mine)
            retried = []
            ns["_legacy_repeat_record"] = lambda *a, **k: retried.append("record")
            ns["_legacy_add_repeat_reminder"] = lambda *a, **k: retried.append("add")
            err = io.StringIO()
            with redirect_stderr(err), self.assertRaises(RpxReminderError):
                ns["repeat_record"](tmp, "t", "k", "s", "a", RPX_NOW)
            with redirect_stderr(err), self.assertRaises(RpxReminderError):
                ns["add_repeat_reminder"](tmp, "t", RPX_NOW, RPX_NOW, "hi", "k", "s", "a")
            self.assertEqual(retried, [])
            self.assertEqual(len((Path(tmp) / "added.log").read_text().splitlines()), 1)   # the reminder was stored once, not twice

    def test_a_failure_to_open_the_temp_file_is_before_any_write_and_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ("reminder-repeats.json.%d.tmp" % os.getpid())).mkdir()
            ns = rpx_namespace(rpx_mine)
            ns["_legacy_repeat_record"] = lambda *a, **k: "legacy"
            err = io.StringIO()
            with redirect_stderr(err):
                self.assertEqual(ns["repeat_record"](tmp, "t", "k", "s", "a", RPX_NOW), "legacy")
            self.assertEqual(err.getvalue().count("\n"), 1)

    def test_an_error_of_the_daemons_own_add_is_raised_as_it_was_and_nothing_is_recorded(self):
        ns = rpx_namespace(rpx_mine)
        refusal = RpxReminderError("self-poll")

        def refusing(*a, **k):
            raise refusal
        ns["add_reminder"] = refusing
        ns["_legacy_add_repeat_reminder"] = lambda *a, **k: self.fail("retried")
        with tempfile.TemporaryDirectory() as tmp, redirect_stderr(io.StringIO()):
            with self.assertRaises(RpxReminderError) as caught:
                ns["add_repeat_reminder"](tmp, "t", RPX_NOW, RPX_NOW, "hi", "k", "s", "a")
            self.assertIs(caught.exception, refusal)
            self.assertEqual(rpx_files(tmp), {})

    def test_each_real_wrapper_routes_through_the_fleetkit_wrapper_under_its_own_name(self):
        funcs = {n.name: n for n in ast.parse(RPX_SRC).body if isinstance(n, ast.FunctionDef)}
        for name in RPX_NAMES:
            calls = [c for c in ast.walk(funcs[name]) if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "_via_fleetkit_repeat"]
            self.assertEqual(len(calls), 1, name)
            self.assertEqual((calls[0].args[0].value, calls[0].args[1].id), (name, "_legacy_" + name))


class RpxHygiene(unittest.TestCase):
    def test_imports_stay_in_the_allowed_layers(self):
        text = (RPX_ROOT / "fleetkit" / "switchboard" / "reminders_repeat.py").read_text()
        for node in ast.walk(ast.parse(text)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else (
                [node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
            for name in names:
                self.assertTrue(name.split(".")[0] in ("__future__", "json", "os", "stat", "pathlib") or name.startswith("fleetkit.switchboard."), name)
        for word in ("environ", "logging", "subprocess", "time.time", "datetime", "utcnow"):
            self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
