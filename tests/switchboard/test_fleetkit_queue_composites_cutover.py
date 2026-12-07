"""fk-t16, Phase 3: the daemon's queue composites delegate to fleetkit, equal the golden answers of the deleted legacy bodies
(golden/launch_queue_composites.json) and never fall back."""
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
LQC_GOLDEN = LQC_ROOT / "tests" / "switchboard" / "golden" / "launch_queue_composites.json"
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
    wanted = {"_fleetkit_import", "_fleetkit_note", "_via_fleetkit", "_fleetkit_reminders", "_FLEETKIT_REMINDERS"}
    for node in ast.parse(src).body:
        name = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name and (name.startswith(("queue_", "_queue_", "_fleetkit_launch", "_FLEETKIT_LAUNCH", "QUEUE_", "_via_fleetkit_queue")) or name in wanted):
            exec(compile(ast.get_source_segment(src, node), "lqc", "exec"), ns)
    return ns


class LqcAudit:
    def __init__(self):
        self.rows = []

    def append(self, *row):
        self.rows.append(row)


def lqc_norm(value):
    return json.loads(json.dumps(value, sort_keys=True))


def lqc_run(api):
    """The input table: adds, refusals, notes, changes and the list, with the bytes of both files after each step (a fixed order)."""
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        def files():
            return {n: (Path(tmp) / n).read_text() for n in sorted(os.listdir(tmp))}

        def step(fn, *args):
            try:
                got = fn(*args)
            except Exception as err:   # the daemon's refusals: the message is the answer
                got = ["error", str(err)]
            out.append(lqc_norm([got, files()]))
            return got
        builder = dict(LQC_FIELDS, name="b1", kind="builder", plan_issue="acme-org/widget-service#3")
        key = step(api["queue_add"], tmp, "lane-a", dict(LQC_FIELDS), LQC_MOMENT)
        step(api["queue_add"], tmp, "lane-a", dict(LQC_FIELDS), LQC_MOMENT)
        for bad in (dict(LQC_FIELDS, name="w2", kind="nope"), dict(LQC_FIELDS, name="w3", ask=None), dict(LQC_FIELDS, name="-bad"),
                    dict(LQC_FIELDS, name="w4", brief_file="rel.md"), dict(builder, plan_issue=None), dict(builder, plan_issue="3"),
                    dict(builder, plan_issue="x")):
            step(api["queue_add"], tmp, "lane-a", bad, LQC_MOMENT + 1)
        step(api["queue_add"], tmp, "lane-a", dict(builder, plan_issue="3", repo="acme-org/widget-service"), LQC_MOMENT + 2)
        step(api["queue_add"], tmp, "lane-b", dict(builder, name="b2"), LQC_MOMENT + 3)
        step(api["queue_note"], tmp, key, "waiting", LQC_MOMENT + 4, None, "x")
        step(api["queue_note"], tmp, key, "refused", LQC_MOMENT + 5, "ses_example", "no-approval")
        audit = LqcAudit()
        step(api["queue_change"], tmp, "lane-a", key, "priority", LQC_MOMENT + 6, audit, 3)
        step(api["queue_change"], tmp, "lane-b", key, "priority", LQC_MOMENT + 6, audit, 3)
        step(api["queue_change"], tmp, "lane-a", key, "priority", LQC_MOMENT + 6, audit, 101)
        step(api["queue_change"], tmp, "lane-a", "q-none", "cancel", LQC_MOMENT + 6, audit)
        step(api["queue_change"], tmp, "lane-a", key, "cancel", LQC_MOMENT + 7, audit)
        step(api["queue_change"], tmp, "lane-a", key, "cancel", LQC_MOMENT + 7, audit)
        out.append(lqc_norm(audit.rows))
        for later in (60, 8000):
            step(api["queue_list_lines"], tmp, LQC_MOMENT + later)
    return out


class LqcCutover(unittest.TestCase):
    def setUp(self):
        self.ns = lqc_namespace()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name

    def test_composites_equal_the_golden_answers_of_the_legacy_bodies(self):
        golden = json.loads(LQC_GOLDEN.read_text())
        got = lqc_run({k: self.ns[k] for k in ("queue_add", "queue_note", "queue_change", "queue_list_lines")})
        self.assertEqual(len(got), len(golden))
        for index, (new, old) in enumerate(zip(got, golden)):
            with self.subTest(case=index):
                self.assertEqual(new, old)

    def test_a_refusal_is_the_daemons_error_with_the_same_message(self):
        with self.assertRaises(self.ns["FactError"]) as got:
            self.ns["queue_add"](self.dir, "lane-a", dict(LQC_FIELDS, kind="nope"), LQC_MOMENT)
        self.assertIn("kind is one of", str(got.exception))

    def test_a_failure_in_fleetkit_propagates_and_nothing_answers_in_its_place(self):
        mod = self.ns["_fleetkit_launch_queue"]()
        real = mod.queue_add

        def boom(*args):
            raise RuntimeError("lqc boom")
        mod.queue_add = boom
        try:
            with self.assertRaises(RuntimeError) as got:
                self.ns["queue_add"](self.dir, "lane-a", dict(LQC_FIELDS), LQC_MOMENT)
        finally:
            mod.queue_add = real
        self.assertEqual(str(got.exception), "lqc boom")
        self.assertFalse((Path(self.dir) / "launch-queue.jsonl").exists())

    def test_an_absent_fleetkit_is_an_import_error_naming_the_directory(self):
        self.ns["_FLEETKIT_LAUNCH_QUEUE"][:] = [None]
        with self.assertRaises(ImportError) as got:
            self.ns["queue_add"](self.dir, "lane-a", dict(LQC_FIELDS), LQC_MOMENT)
        self.assertIn("fleetkit/", str(got.exception))
        self.assertFalse((Path(self.dir) / "launch-queue.jsonl").exists())


if __name__ == "__main__":
    unittest.main()
