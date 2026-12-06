"""fk-t17: the pure selection of queue_next lives in fleetkit; the daemon's queue_next delegates and the legacy body stays as the fallback."""
from __future__ import annotations

import ast
import itertools
import json
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

QNX_ROOT = Path(__file__).resolve().parents[2]
QNX_MOMENT = 1_700_000_000
QNX_HASH = "a" * 64
QNX_OTHER = "b" * 64


def qnx_namespace():
    import fleetkit.switchboard.launch_queue  # noqa: F401
    src = (QNX_ROOT / "bin" / "switchboard" / "launch_queue.py").read_text() + "\n" + (QNX_ROOT / "bin" / "switchboard" / "reminders.py").read_text()

    class QnxFactError(Exception):
        pass

    def qnx_iso(moment):
        return datetime.fromtimestamp(moment, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    ns = {"datetime": datetime, "timezone": timezone, "json": json, "os": os, "re": re, "sys": sys, "Path": Path, "FactError": QnxFactError,
          "iso": qnx_iso, "_iso": qnx_iso, "__file__": str(QNX_ROOT / "bin" / "fleet-switchboard"),
          "load_module": lambda name: __import__("fleetkit.switchboard.launch_queue", fromlist=["x"])}
    wanted = {"_fleetkit_import", "_fleetkit_note", "_via_fleetkit"}
    for node in ast.parse(src).body:
        name = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name and (name.startswith(("queue_", "_queue_", "_legacy_queue", "_fleetkit_launch", "_FLEETKIT_LAUNCH", "QUEUE_", "_via_fleetkit_queue")) or name in wanted):
            exec(compile(ast.get_source_segment(src, node), "qnx", "exec"), ns)
    return ns


def qnx_entry(name, kind, **more):
    return dict({"name": name, "kind": kind, "ask": 7, "brief_file": "/home/user/brief.md"}, **more)


class QnxQueueNext(unittest.TestCase):
    def setUp(self):
        self.ns = qnx_namespace()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def qnx_state(self, label, specs, status=()):
        state = self.root / label
        state.mkdir()
        for index, fields in enumerate(specs):
            self.ns["_legacy_queue_add"](str(state), "lane-a", dict(fields, name="w%d" % index), QNX_MOMENT + index)
        for key, st, reason in status:
            self.ns["_legacy_queue_note"](str(state), key, st, QNX_MOMENT + 50, reason=reason)
        return state

    def qnx_files(self, state):
        return {n: (state / n).read_bytes() for n in sorted(os.listdir(str(state)))}

    def qnx_specs(self):
        plan = dict(plan_issue="acme/widget#3", plan_hash_full="sha256:" + QNX_HASH, approved_by="x", approved_at="2023-11-14T00:00:00Z")
        return [qnx_entry("a", "tester"), qnx_entry("b", "builder", **plan), qnx_entry("c", "builder", plan_issue="acme/widget#4"),
                qnx_entry("d", "builder", **dict(plan, plan_issue="acme/widget#5")), qnx_entry("e", "measure", priority=1)]

    def test_the_selection_equals_the_legacy_body_over_a_table(self):
        fact = self.ns["FactError"]

        def qnx_live(table):
            def read(issue):
                got = table.get(issue)
                if got == "raise":
                    raise fact("boom")
                return got
            return read
        tables = [{"acme/widget#3": QNX_HASH, "acme/widget#5": QNX_HASH}, {"acme/widget#3": QNX_OTHER, "acme/widget#5": "raise"}, {"acme/widget#3": None, "acme/widget#5": QNX_HASH}]
        approvals = [set(), {("acme/widget#3", QNX_HASH)}, {("acme/widget#3", QNX_HASH), ("acme/widget#5", QNX_HASH)}]
        for n, (table, appr, free, later) in enumerate(itertools.product(tables, approvals, (0, 1, 2, 9), (0, 10_000))):
            new = self.qnx_state("n%d" % n, self.qnx_specs())
            old = self.qnx_state("o%d" % n, self.qnx_specs())
            moment = QNX_MOMENT + 60 + later
            got = self.ns["queue_next"](str(new), free, moment, qnx_live(table), appr)
            want = self.ns["_legacy_queue_next"](str(old), free, moment, qnx_live(table), appr)
            self.assertEqual((got[0], [i["id"] for i in got[1]]), (want[0], [i["id"] for i in want[1]]))
            self.assertEqual(self.qnx_files(new), self.qnx_files(old))

    def test_a_non_daemon_error_of_the_live_read_is_raised_as_it_came(self):
        state = self.qnx_state("s", self.qnx_specs())
        calls = []

        def read(issue):
            calls.append(issue)
            raise KeyError("qnx")
        with self.assertRaises(KeyError):
            self.ns["queue_next"](str(state), 5, QNX_MOMENT + 60, read, set())
        self.assertEqual(calls, ["acme/widget#3"])   # asked once: never retried by the legacy body

    def test_the_notes_due_before_a_failing_live_read_are_written_as_the_legacy_body_writes_them(self):
        specs = [qnx_entry("s", "builder", plan_issue="acme/widget#9"), qnx_entry("t", "builder", plan_issue="acme/widget#3", plan_hash_full="sha256:" + QNX_HASH)]
        new, old = self.qnx_state("n", specs), self.qnx_state("o", specs)

        def read(issue):
            raise KeyError("qnx")
        for ns_fn, state in (("queue_next", new), ("_legacy_queue_next", old)):
            with self.assertRaises(KeyError):
                self.ns[ns_fn](str(state), 5, QNX_MOMENT + 60, read, set())
        self.assertEqual(self.qnx_files(new), self.qnx_files(old))
        self.assertIn("no-plan-hash", (new / "launch-queue.status.jsonl").read_text())

    def test_a_fleetkit_failure_writes_nothing_and_the_legacy_body_answers(self):
        mod = self.ns["_fleetkit_launch_queue"]()
        notes = []
        self.ns["_fleetkit_note"] = lambda name, err: notes.append(name)
        real = mod.queue_next_plan

        def boom(*args):
            raise RuntimeError("qnx boom")
        mod.queue_next_plan = boom
        try:
            new = self.qnx_state("n", self.qnx_specs())
            old = self.qnx_state("o", self.qnx_specs())
            got = self.ns["queue_next"](str(new), 5, QNX_MOMENT + 60, lambda issue: QNX_HASH, {("acme/widget#3", QNX_HASH)})
        finally:
            mod.queue_next_plan = real
        want = self.ns["_legacy_queue_next"](str(old), 5, QNX_MOMENT + 60, lambda issue: QNX_HASH, {("acme/widget#3", QNX_HASH)})
        self.assertEqual(got[0], want[0])
        self.assertEqual(notes, ["queue_next"])
        self.assertEqual(self.qnx_files(new), self.qnx_files(old))

    def test_the_plan_itself_writes_nothing(self):
        mod = self.ns["_fleetkit_launch_queue"]()
        state = self.qnx_state("p", self.qnx_specs())
        before = self.qnx_files(state)
        view, _ = mod.queue_view(str(state), QNX_MOMENT + 60)
        out, picked, notes = mod.queue_next_plan(view, 5, lambda issue: None, set(), ValueError)
        self.assertTrue(notes)
        self.assertEqual(self.qnx_files(state), before)

    def test_an_absent_fleetkit_answers_from_the_legacy_body(self):
        self.ns["_FLEETKIT_LAUNCH_QUEUE"][:] = [None]
        state = self.qnx_state("s", self.qnx_specs())
        out, picked = self.ns["queue_next"](str(state), 1, QNX_MOMENT + 60, lambda issue: QNX_HASH, set())
        self.assertEqual(len(picked), 1)


if __name__ == "__main__":
    unittest.main()
