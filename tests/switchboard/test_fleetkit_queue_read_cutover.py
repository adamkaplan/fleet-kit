"""The S6f-4a cutover, Phase 3: the daemon's queue_lines, queue_epoch, queue_fold and queue_view delegate to fleetkit, equal the golden
answers of the deleted legacy bodies (golden/launch_queue_read.json) and fail loudly when fleetkit/ is missing."""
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
LQC_GOLDEN = LQC_ROOT / "tests" / "switchboard" / "golden" / "launch_queue_read.json"
LQC_NOW = 1700000000.0
LQC_CONSTS = ("QUEUE_FILE", "QUEUE_STATUS_FILE", "QUEUE_LINE_MAX", "QUEUE_STALE_SECONDS", "QUEUE_GONE")
LQC_FUNCS = ("_FLEETKIT_LAUNCH_QUEUE", "_queue_missing", "_fleetkit_launch_queue", "_fleetkit_import", "_fleetkit_note", "_via_fleetkit_queue", "queue_lines",
             "queue_epoch", "queue_fold", "queue_view")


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


def lqc_norm(value):
    return json.loads(json.dumps(value, sort_keys=True))


def lqc_run(api):
    """The input table: every answer of the four readers, in a fixed order (the golden file holds the legacy bodies' answers)."""
    out = []
    for queue, status in ((LQC_QUEUE, LQC_STATUS), (None, None), (b"", b""), (LQC_QUEUE, None)):
        with lqc_dir(queue, status) as tmp:
            path = os.path.join(tmp, "launch-queue.jsonl")
            for tail in (None, 300, 10 ** 7):
                out.append(lqc_norm(api["queue_lines"](path, ("id",), tail)))
            out.append(lqc_norm(api["queue_lines"](tmp, ("id",))))
            out.append(lqc_norm(api["queue_fold"](tmp)))
            for delta in (0, 7205, 86400, 90000):
                out.append(lqc_norm(api["queue_view"](tmp, LQC_NOW + delta)))
    for text in ("2023-11-14T22:13:20Z", "2023-11-14T22:13:20+00:00", "x", None):
        out.append(lqc_norm(api["queue_epoch"](text)))
    return out


class LqcBroken:
    class QueueError(ValueError):
        pass

    @staticmethod
    def queue_fold(state_dir):
        raise RuntimeError("boom")


class LqcDelegates(unittest.TestCase):
    def setUp(self):
        self.ns = lqc_namespace()

    def test_equal_to_the_golden_answers_of_the_legacy_bodies(self):
        golden = json.loads(LQC_GOLDEN.read_text())
        got = lqc_run({k: self.ns[k] for k in ("queue_lines", "queue_fold", "queue_view", "queue_epoch")})
        self.assertEqual(len(got), len(golden))
        for index, (new, old) in enumerate(zip(got, golden)):
            with self.subTest(case=index):
                self.assertEqual(new, old)
        self.assertIsNotNone(self.ns["_fleetkit_launch_queue"]())

    def test_the_fleetkit_path_is_reached(self):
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

    def test_the_cache_is_resolved_once_and_resettable(self):
        first = self.ns["_fleetkit_launch_queue"]()
        self.assertEqual(len(self.ns["_FLEETKIT_LAUNCH_QUEUE"]), 1)
        self.assertIs(first, self.ns["_fleetkit_launch_queue"]())
        self.ns["_FLEETKIT_LAUNCH_QUEUE"].clear()
        self.assertIs(first, self.ns["_fleetkit_launch_queue"]())
        self.assertEqual(len(self.ns["_FLEETKIT_LAUNCH_QUEUE"]), 1)


class LqcFallsBack(unittest.TestCase):
    """The class keeps its historic name (its registration line is shared); nothing falls back any more: a missing fleetkit/ or a failure is loud."""

    def setUp(self):
        self.ns = lqc_namespace()
        self.saved = sys.modules.get("fleetkit.switchboard.launch_queue")

    def tearDown(self):
        if self.saved is None:
            sys.modules.pop("fleetkit.switchboard.launch_queue", None)
        else:
            sys.modules["fleetkit.switchboard.launch_queue"] = self.saved

    def test_a_missing_fleetkit_is_an_import_error_naming_the_directory(self):
        sys.modules["fleetkit.switchboard.launch_queue"] = None
        with lqc_dir() as tmp:
            for call in (lambda: self.ns["queue_fold"](tmp), lambda: self.ns["queue_view"](tmp, LQC_NOW), lambda: self.ns["queue_epoch"]("x")):
                with self.assertRaises(ImportError) as got:
                    call()
                self.assertIn("fleetkit/", str(got.exception))

    def test_a_raising_function_propagates_as_it_came(self):
        self.ns["_FLEETKIT_LAUNCH_QUEUE"][:] = [LqcBroken]
        err = io.StringIO()
        with contextlib.redirect_stderr(err), lqc_dir() as tmp:
            with self.assertRaises(RuntimeError) as got:
                self.ns["queue_fold"](tmp)
        self.assertEqual(str(got.exception), "boom")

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
