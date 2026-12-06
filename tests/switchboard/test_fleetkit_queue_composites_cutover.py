"""fk-t16: the daemon's queue composites delegate to fleetkit; the legacy body answers only when nothing was appended."""
from __future__ import annotations

import ast
import json
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

LQC_ROOT = Path(__file__).resolve().parents[2]
LQC_MOMENT = 1_700_000_000
LQC_FIELDS = {"name": "widget-a", "kind": "tester", "ask": 7, "brief_file": "/home/user/brief.md"}


def lqc_namespace():
    import fleetkit.switchboard.launch_queue  # noqa: F401
    src = (LQC_ROOT / "bin" / "switchboard" / "launch_queue.py").read_text() + "\n" + (LQC_ROOT / "bin" / "switchboard" / "reminders.py").read_text()

    class LqcFactError(Exception):
        pass

    def lqc_iso(moment):
        return datetime.fromtimestamp(moment, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    ns = {"datetime": datetime, "timezone": timezone, "json": json, "os": os, "re": re, "sys": sys, "Path": Path, "FactError": LqcFactError, "iso": lqc_iso, "_iso": lqc_iso,
          "__file__": str(LQC_ROOT / "bin" / "fleet-switchboard"),
          "load_module": lambda name: __import__("fleetkit.switchboard.launch_queue", fromlist=["x"])}
    wanted = {"_fleetkit_import", "_fleetkit_note", "_via_fleetkit"}
    for node in ast.parse(src).body:
        name = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name and (name.startswith(("queue_", "_queue_", "_legacy_queue", "_fleetkit_launch", "_FLEETKIT_LAUNCH", "QUEUE_", "_via_fleetkit_queue")) or name in wanted):
            exec(compile(ast.get_source_segment(src, node), "lqc", "exec"), ns)
    return ns


class LqcCutover(unittest.TestCase):
    def setUp(self):
        self.ns = lqc_namespace()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name

    def lqc_files(self):
        return {n: (Path(self.dir) / n).read_bytes() for n in sorted(os.listdir(self.dir))}

    def test_composites_equal_the_legacy_bodies(self):
        other = tempfile.mkdtemp(dir=self.dir)
        self.assertEqual(self.ns["queue_add"](self.dir, "lane-a", dict(LQC_FIELDS), LQC_MOMENT),
                         self.ns["_legacy_queue_add"](other, "lane-a", dict(LQC_FIELDS), LQC_MOMENT))
        key = self.ns["queue_add"](self.dir, "lane-a", dict(LQC_FIELDS, name="w2"), LQC_MOMENT)
        self.ns["queue_note"](self.dir, key, "waiting", LQC_MOMENT, reason="x")
        self.assertEqual(self.ns["queue_change"](self.dir, "lane-a", key, "priority", LQC_MOMENT, None, 3), None)
        self.assertEqual(self.ns["queue_list_lines"](self.dir, LQC_MOMENT + 60), self.ns["_legacy_queue_list_lines"](self.dir, LQC_MOMENT + 60))
        self.assertEqual(len(self.ns["queue_list_lines"](self.dir, LQC_MOMENT + 60)), 1)

    def test_a_refusal_is_the_daemons_error_with_the_same_message(self):
        with self.assertRaises(self.ns["FactError"]) as got:
            self.ns["queue_add"](self.dir, "lane-a", dict(LQC_FIELDS, kind="nope"), LQC_MOMENT)
        self.assertIn("kind is one of", str(got.exception))

    def test_a_failure_before_any_append_falls_back_to_legacy(self):
        mod = self.ns["_fleetkit_launch_queue"]()
        real = mod.queue_add

        def boom(*args):
            raise RuntimeError("lqc boom")
        mod.queue_add = boom
        try:
            self.ns["_fleetkit_note"] = lambda name, e: None
            key = self.ns["queue_add"](self.dir, "lane-a", dict(LQC_FIELDS), LQC_MOMENT)
        finally:
            mod.queue_add = real
        self.assertIn(key, (Path(self.dir) / "launch-queue.jsonl").read_text())
        self.assertEqual(len((Path(self.dir) / "launch-queue.jsonl").read_text().splitlines()), 1)

    def test_a_failure_after_an_append_raises_and_is_never_retried(self):
        mod = self.ns["_fleetkit_launch_queue"]()
        real = mod.queue_add
        path = Path(self.dir) / "launch-queue.jsonl"

        def late(*args):
            path.write_text('{"id": "x"}\n')
            raise RuntimeError("lqc late")
        mod.queue_add = late
        self.ns["_fleetkit_note"] = lambda name, e: None
        try:
            with self.assertRaises(self.ns["FactError"]) as got:
                self.ns["queue_add"](self.dir, "lane-a", dict(LQC_FIELDS), LQC_MOMENT)
        finally:
            mod.queue_add = real
        self.assertIn("may have been appended", str(got.exception))
        self.assertEqual(len(path.read_text().splitlines()), 1)

    def test_an_absent_fleetkit_answers_from_the_legacy_body(self):
        self.ns["_FLEETKIT_LAUNCH_QUEUE"][:] = [None]
        key = self.ns["queue_add"](self.dir, "lane-a", dict(LQC_FIELDS), LQC_MOMENT)
        self.assertTrue(key.startswith("q-"))


if __name__ == "__main__":
    unittest.main()
