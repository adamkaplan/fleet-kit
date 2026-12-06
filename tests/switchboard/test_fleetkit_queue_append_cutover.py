"""The S6f-4b cutover: the daemon's queue_append and queue_hash delegate to fleetkit; a line is never written twice."""
from __future__ import annotations

import ast
import contextlib
import io
import json
import os
import re
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

LQW_ROOT = Path(__file__).resolve().parents[2]
LQW_CONSTS = ("QUEUE_LINE_MAX",)
LQW_FUNCS = ("_FLEETKIT_LAUNCH_QUEUE", "_fleetkit_launch_queue", "_fleetkit_import", "_fleetkit_note", "_via_fleetkit_queue",
             "queue_append", "queue_hash", "_legacy_queue_append", "_legacy_queue_hash")
LQW_HASH = "ab" * 32


def lqw_namespace():
    import fleetkit.switchboard.launch_queue  # noqa: F401
    src = (LQW_ROOT / "bin" / "switchboard" / "launch_queue.py").read_text() + "\n" + (LQW_ROOT / "bin" / "switchboard" / "reminders.py").read_text()   # _fleetkit_import and _fleetkit_note stay in reminders.py

    class LqwFactError(Exception):
        pass
    ns = {"json": json, "os": os, "re": re, "FactError": LqwFactError, "__file__": str(LQW_ROOT / "bin" / "fleet-switchboard"),
          "load_module": lambda name: None}
    for node in ast.parse(src).body:
        name = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name in LQW_CONSTS + LQW_FUNCS:
            exec(compile(ast.get_source_segment(src, node), "lqw", "exec"), ns)
    return ns


LQW_RECORDS = [{"id": "a", "name": "widget-a"}, {"id": "b", "op": "cancel"}, {"x": "\u00e9\u4e2d"}, {"id": "c", "pad": "x" * 100}]
LQW_VALUES = [LQW_HASH, "sha256:" + LQW_HASH, "sha256:" + "A" * 64, "x", None, 5, "", LQW_HASH + "0"]


class LqwDelegates(unittest.TestCase):
    def setUp(self):
        self.ns = lqw_namespace()

    def test_append_and_hash_equal_the_legacy_bodies(self):
        with tempfile.TemporaryDirectory() as tmp:
            one, two = os.path.join(tmp, "one"), os.path.join(tmp, "two")
            for record in LQW_RECORDS:
                self.ns["queue_append"](one, record)
                self.ns["_legacy_queue_append"](two, record)
            self.assertEqual(Path(one).read_bytes(), Path(two).read_bytes())
            self.assertEqual(stat.S_IMODE(os.stat(one).st_mode), stat.S_IMODE(os.stat(two).st_mode))
            self.assertEqual(stat.S_IMODE(os.stat(one).st_mode), 0o600)
        for value in LQW_VALUES:
            self.assertEqual(self.ns["queue_hash"](value), self.ns["_legacy_queue_hash"](value))
        self.assertIsNotNone(self.ns["_fleetkit_launch_queue"]())

    def test_the_long_line_error_is_the_daemons_with_the_same_message(self):
        big = {"pad": "x" * (self.ns["QUEUE_LINE_MAX"] + 10)}
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "q")
            with self.assertRaises(self.ns["FactError"]) as new:
                self.ns["queue_append"](path, big)
            with self.assertRaises(self.ns["FactError"]) as old:
                self.ns["_legacy_queue_append"](path, big)
            self.assertEqual(str(new.exception), str(old.exception))
            self.assertFalse(os.path.exists(path))

    def test_the_resolver_caches(self):
        first = self.ns["_fleetkit_launch_queue"]()
        self.assertEqual(len(self.ns["_FLEETKIT_LAUNCH_QUEUE"]), 1)
        self.assertIs(first, self.ns["_fleetkit_launch_queue"]())


class LqwFallsBack(unittest.TestCase):
    def setUp(self):
        self.ns = lqw_namespace()

    def _run(self, call):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            return call(), err.getvalue()

    def test_an_absent_package_answers_legacy_and_says_nothing(self):
        self.ns["_FLEETKIT_LAUNCH_QUEUE"][:] = [None]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "q")
            _, text = self._run(lambda: self.ns["queue_append"](path, LQW_RECORDS[0]))
            self.assertEqual(text, "")
            self.assertEqual(len(Path(path).read_bytes().splitlines()), 1)
        value, text = self._run(lambda: self.ns["queue_hash"](LQW_HASH))
        self.assertEqual((value, text), (LQW_HASH, ""))

    def test_a_forced_import_failure_resets_and_answers_legacy(self):
        saved = {k: v for k, v in sys.modules.items() if k.startswith("fleetkit.switchboard.launch_queue")}
        sys.modules["fleetkit.switchboard.launch_queue"] = None
        try:
            self.ns["_FLEETKIT_LAUNCH_QUEUE"][:] = []
            value, _ = self._run(lambda: self.ns["queue_hash"]("sha256:" + LQW_HASH))
            self.assertEqual(value, LQW_HASH)
            self.assertEqual(self.ns["_FLEETKIT_LAUNCH_QUEUE"], [None])
        finally:
            del sys.modules["fleetkit.switchboard.launch_queue"]
            sys.modules.update(saved)

    def test_a_raising_hash_falls_back_with_one_line_each_time(self):
        class Broken:
            QueueError = ValueError

            @staticmethod
            def queue_hash(value):
                raise RuntimeError("boom")
        self.ns["_FLEETKIT_LAUNCH_QUEUE"][:] = [Broken()]
        for _ in range(2):
            value, text = self._run(lambda: self.ns["queue_hash"](LQW_HASH))
            self.assertEqual(value, LQW_HASH)
            self.assertEqual(len(text.splitlines()), 1)
            self.assertIn("queue_hash", text)
            self.assertIn("RuntimeError", text)

    def test_a_failure_in_fleetkit_is_noted_and_never_retried(self):
        class Broken:
            QueueError = ValueError

            @staticmethod
            def queue_append(path, record):
                raise PermissionError("no open")
        self.ns["_FLEETKIT_LAUNCH_QUEUE"][:] = [Broken()]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "q")
            err = io.StringIO()
            with contextlib.redirect_stderr(err), self.assertRaises(self.ns["FactError"]):
                self.ns["queue_append"](path, LQW_RECORDS[0])
            self.assertEqual(len(err.getvalue().splitlines()), 1)
            self.assertFalse(os.path.exists(path))

    def test_a_failure_after_the_write_is_never_retried(self):
        import fleetkit.switchboard.launch_queue as real
        real_write = os.write

        def write_then_fail(fd, data):
            real_write(fd, data)
            raise OSError("after the write")

        class After:
            QueueError = real.QueueError

            @staticmethod
            def queue_append(path, record):
                os.write = write_then_fail
                try:
                    return real.queue_append(path, record)
                finally:
                    os.write = real_write
        self.ns["_FLEETKIT_LAUNCH_QUEUE"][:] = [After()]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "q")
            err = io.StringIO()
            with contextlib.redirect_stderr(err), self.assertRaises(self.ns["FactError"]):
                self.ns["queue_append"](path, LQW_RECORDS[0])
            self.assertEqual(len(Path(path).read_bytes().splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
