"""The S6f-4a cutover: the daemon's queue_lines, queue_epoch, queue_fold and queue_view delegate to fleetkit and fall back to their legacy bodies."""
from __future__ import annotations

import ast
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

LQC_ROOT = Path(__file__).resolve().parents[2]
LQC_NOW = 1700000000.0
LQC_CONSTS = ("QUEUE_FILE", "QUEUE_STATUS_FILE", "QUEUE_LINE_MAX", "QUEUE_STALE_SECONDS", "QUEUE_GONE")
LQC_FUNCS = ("_FLEETKIT_LAUNCH_QUEUE", "_fleetkit_launch_queue", "_fleetkit_import", "_fleetkit_note", "_via_fleetkit_queue", "queue_lines",
             "queue_epoch", "queue_fold", "queue_view", "_legacy_queue_lines", "_legacy_queue_epoch", "_legacy_queue_fold", "_legacy_queue_view")


def lqc_namespace():
    import fleetkit.switchboard.launch_queue  # noqa: F401
    record_json = __import__("importlib.util").util.spec_from_file_location("lqc_record_json", str(LQC_ROOT / "bin" / "record_json.py"))
    mod = __import__("importlib.util").util.module_from_spec(record_json)
    record_json.loader.exec_module(mod)
    src = (LQC_ROOT / "bin" / "switchboard" / "launch_queue.py").read_text() + "\n" + (LQC_ROOT / "bin" / "switchboard" / "reminders.py").read_text()   # _fleetkit_import and _fleetkit_note stay in reminders.py

    class LqcFactError(Exception):
        pass
    ns = {"json": json, "os": os, "re": re, "datetime": datetime, "Path": Path, "FactError": LqcFactError,
          "__file__": str(LQC_ROOT / "bin" / "fleet-switchboard"), "load_module": lambda name: mod}
    for node in ast.parse(src).body:
        name = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name in LQC_CONSTS + LQC_FUNCS:
            exec(compile(ast.get_source_segment(src, node), "lqc", "exec"), ns)
    return ns


def lqc_entry(key, **more):
    rec = {"id": key, "name": "widget-" + key, "lane": "lane-a", "kind": "tester", "ask": 7, "enqueued": "2023-11-14T22:13:20Z"}
    rec.update(more)
    return json.dumps(rec).encode()


LQC_QUEUE = b"\n".join([
    lqc_entry("a"), lqc_entry("b", priority=2), lqc_entry("c", until="2023-11-15T00:00:00Z"), lqc_entry("d", enqueued="bad"),
    b'{"id":"b","op":"priority","lane":"lane-a","priority":9}', b'{"id":"c","op":"cancel","lane":"lane-a"}',
    b"not json", b"   ", b"\xff\xfe\x00{", b'{"id":"z","name":"' + b"x" * 2100 + b'"}', b'{"id":"x"}', b"[1]",
    b'{"id":"y","a":' + b"[" * 70 + b"]" * 70 + b"}", lqc_entry("a", lane="lane-z"), b""])
LQC_STATUS = b"\n".join([b'{"id":"a","state":"refused","rev":1}', b'{"id":"d","state":"launched"}', b"{", b'{"id":"b","state":"waiting","reason":"slots"}', b""])


def lqc_dir(queue=LQC_QUEUE, status=LQC_STATUS):
    tmp = tempfile.TemporaryDirectory()
    if queue is not None:
        (Path(tmp.name) / "launch-queue.jsonl").write_bytes(queue)
    if status is not None:
        (Path(tmp.name) / "launch-queue.status.jsonl").write_bytes(status)
    return tmp


class LqcBroken:
    class QueueError(ValueError):
        pass

    @staticmethod
    def queue_fold(state_dir):
        raise RuntimeError("boom")

    @staticmethod
    def queue_lines(path, keys, tail=None, parse=None):
        raise KeyError("boom")


class LqcDelegates(unittest.TestCase):
    def setUp(self):
        self.ns = lqc_namespace()

    def test_equal_to_the_legacy_bodies(self):
        for queue, status in ((LQC_QUEUE, LQC_STATUS), (None, None), (b"", b""), (LQC_QUEUE, None)):
            with lqc_dir(queue, status) as tmp:
                path = os.path.join(tmp, "launch-queue.jsonl")
                for tail in (None, 300, 10 ** 7):
                    self.assertEqual(self.ns["queue_lines"](path, ("id",), tail), self.ns["_legacy_queue_lines"](path, ("id",), tail))
                self.assertEqual(self.ns["queue_lines"](tmp, ("id",)), self.ns["_legacy_queue_lines"](tmp, ("id",)))
                self.assertEqual(self.ns["queue_fold"](tmp), self.ns["_legacy_queue_fold"](tmp))
                for delta in (0, 7205, 86400, 90000):
                    self.assertEqual(self.ns["queue_view"](tmp, LQC_NOW + delta), self.ns["_legacy_queue_view"](tmp, LQC_NOW + delta))
        for text in ("2023-11-14T22:13:20Z", "2023-11-14T22:13:20+00:00", "x", None):
            self.assertEqual(self.ns["queue_epoch"](text), self.ns["_legacy_queue_epoch"](text))
        self.assertIsNotNone(self.ns["_fleetkit_launch_queue"]())

    def test_the_fleetkit_path_is_reached_and_the_legacy_bodies_do_not_reach_it(self):
        calls = []

        class LqcSpy:
            QueueError = ValueError

            def __getattr__(self, name):
                import fleetkit.switchboard.launch_queue as real
                fn = getattr(real, name)
                return lambda *a, **k: (calls.append(name), fn(*a, **k))[1]
        self.ns["_FLEETKIT_LAUNCH_QUEUE"][:] = [LqcSpy()]
        with lqc_dir() as tmp:
            self.ns["queue_view"](tmp, LQC_NOW)
            self.assertIn("queue_view", calls)
            del calls[:]
            self.ns["_legacy_queue_view"](tmp, LQC_NOW)
            self.ns["_legacy_queue_fold"](tmp)
            self.assertEqual(calls, [])

    def test_the_cache_is_resolved_once_and_resettable(self):
        first = self.ns["_fleetkit_launch_queue"]()
        self.assertEqual(len(self.ns["_FLEETKIT_LAUNCH_QUEUE"]), 1)
        self.assertIs(first, self.ns["_fleetkit_launch_queue"]())
        self.ns["_FLEETKIT_LAUNCH_QUEUE"].clear()
        self.assertIs(first, self.ns["_fleetkit_launch_queue"]())
        self.assertEqual(len(self.ns["_FLEETKIT_LAUNCH_QUEUE"]), 1)


class LqcFallsBack(unittest.TestCase):
    def setUp(self):
        self.ns = lqc_namespace()
        self.saved = sys.modules.get("fleetkit.switchboard.launch_queue")

    def tearDown(self):
        if self.saved is None:
            sys.modules.pop("fleetkit.switchboard.launch_queue", None)
        else:
            sys.modules["fleetkit.switchboard.launch_queue"] = self.saved

    def test_import_absent_is_silent_and_legacy_answers(self):
        sys.modules["fleetkit.switchboard.launch_queue"] = None
        err = io.StringIO()
        with contextlib.redirect_stderr(err), lqc_dir() as tmp:
            self.assertEqual(self.ns["queue_fold"](tmp), self.ns["_legacy_queue_fold"](tmp))
            self.assertEqual(self.ns["queue_view"](tmp, LQC_NOW), self.ns["_legacy_queue_view"](tmp, LQC_NOW))
            self.assertEqual(self.ns["queue_epoch"]("x"), None)
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(self.ns["_FLEETKIT_LAUNCH_QUEUE"], [None])

    def test_missing_attribute_falls_back(self):
        self.ns["_FLEETKIT_LAUNCH_QUEUE"][:] = [object()]
        with lqc_dir() as tmp:
            self.assertEqual(self.ns["queue_fold"](tmp), self.ns["_legacy_queue_fold"](tmp))

    def test_a_raising_function_writes_one_line_each_time(self):
        self.ns["_FLEETKIT_LAUNCH_QUEUE"][:] = [LqcBroken]
        err = io.StringIO()
        with contextlib.redirect_stderr(err), lqc_dir() as tmp:
            want = self.ns["_legacy_queue_fold"](tmp)
            self.assertEqual(self.ns["queue_fold"](tmp), want)
            self.assertEqual(self.ns["queue_fold"](tmp), want)
            path = os.path.join(tmp, "launch-queue.jsonl")
            self.assertEqual(self.ns["queue_lines"](path, ("id",)), self.ns["_legacy_queue_lines"](path, ("id",)))
        self.assertEqual(err.getvalue().count("fleetkit queue_fold failed (RuntimeError: boom)"), 2)
        self.assertEqual(err.getvalue().count("fleetkit queue_lines failed (KeyError"), 1)

    def test_a_fleetkit_refusal_is_the_daemons_error(self):
        class LqcRefuses:
            class QueueError(ValueError):
                pass

            @staticmethod
            def queue_view(state_dir, moment):
                raise LqcRefuses.QueueError("planted")
        self.ns["_FLEETKIT_LAUNCH_QUEUE"][:] = [LqcRefuses]
        with self.assertRaises(self.ns["FactError"]) as got:
            self.ns["queue_view"]("/nowhere", LQC_NOW)
        self.assertEqual(str(got.exception), "planted")


if __name__ == "__main__":
    unittest.main()
