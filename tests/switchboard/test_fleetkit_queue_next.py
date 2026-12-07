"""fk-t17, Phase 3: the pure selection of queue_next lives in fleetkit; the daemon's queue_next delegates, equals the golden answers of the
deleted legacy body (golden/launch_queue_next.json) and never falls back."""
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
QNX_GOLDEN = QNX_ROOT / "tests" / "switchboard" / "golden" / "launch_queue_next.json"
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
    wanted = {"_fleetkit_import", "_fleetkit_note", "_via_fleetkit", "_fleetkit_reminders", "_FLEETKIT_REMINDERS"}
    for node in ast.parse(src).body:
        name = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name and (name.startswith(("queue_", "_queue_", "_fleetkit_launch", "_FLEETKIT_LAUNCH", "QUEUE_", "_via_fleetkit_queue")) or name in wanted):
            exec(compile(ast.get_source_segment(src, node), "qnx", "exec"), ns)
    return ns


def qnx_entry(name, kind, **more):
    return dict({"name": name, "kind": kind, "ask": 7, "brief_file": "/home/user/brief.md"}, **more)


def qnx_specs():
    plan = dict(plan_issue="acme/widget#3", plan_hash_full="sha256:" + QNX_HASH, approved_by="x", approved_at="2023-11-14T00:00:00Z")
    return [qnx_entry("a", "tester"), qnx_entry("b", "builder", **plan), qnx_entry("c", "builder", plan_issue="acme/widget#4"),
            qnx_entry("d", "builder", **dict(plan, plan_issue="acme/widget#5")), qnx_entry("e", "measure", priority=1)]


def qnx_state(root, label, specs, add, note=None):
    state = Path(root) / label
    state.mkdir()
    for index, fields in enumerate(specs):
        add(str(state), "lane-a", dict(fields, name="w%d" % index), QNX_MOMENT + index)
    return state


def qnx_files(state):
    return {n: (state / n).read_text() for n in sorted(os.listdir(str(state)))}


def qnx_status(state):
    """What a selection appends: the status file (the queue file is only read by it)."""
    path = state / "launch-queue.status.jsonl"
    return path.read_text() if path.exists() else None


def qnx_run(api):
    """The input table of the selection (tables of live hashes x approvals x free slots x clock), with the bytes written, in a fixed order."""
    fact = api["FactError"]

    def qnx_live(table):
        def read(issue):
            got = table.get(issue)
            if got == "raise":
                raise fact("boom")
            return got
        return read
    tables = [{"acme/widget#3": QNX_HASH, "acme/widget#5": QNX_HASH}, {"acme/widget#3": QNX_OTHER, "acme/widget#5": "raise"}, {"acme/widget#3": None, "acme/widget#5": QNX_HASH}]
    approvals = [set(), {("acme/widget#3", QNX_HASH)}, {("acme/widget#3", QNX_HASH), ("acme/widget#5", QNX_HASH)}]
    out = []
    with tempfile.TemporaryDirectory() as root:
        for n, (table, appr, free, later) in enumerate(itertools.product(tables, approvals, (0, 1, 2, 9), (0, 10_000))):
            state = qnx_state(root, "n%d" % n, qnx_specs(), api["queue_add"], api["queue_note"])
            got = api["queue_next"](str(state), free, QNX_MOMENT + 60 + later, qnx_live(table), appr)
            out.append([got[0], [i["id"] for i in got[1]], qnx_status(state)])
        # the notes due before a failing live read are written, then the read's own error is raised
        specs = [qnx_entry("s", "builder", plan_issue="acme/widget#9"), qnx_entry("t", "builder", plan_issue="acme/widget#3", plan_hash_full="sha256:" + QNX_HASH)]
        state = qnx_state(root, "failing", specs, api["queue_add"], api["queue_note"])

        def read(issue):
            raise KeyError("qnx")
        try:
            api["queue_next"](str(state), 5, QNX_MOMENT + 60, read, set())
            raised = None
        except KeyError as err:
            raised = type(err).__name__
        out.append([raised, qnx_status(state)])
    return json.loads(json.dumps(out, sort_keys=True))


class QnxQueueNext(unittest.TestCase):
    def setUp(self):
        self.ns = qnx_namespace()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_the_selection_equals_the_golden_answers_of_the_legacy_body(self):
        golden = json.loads(QNX_GOLDEN.read_text())
        got = qnx_run({k: self.ns[k] for k in ("FactError", "queue_add", "queue_note", "queue_next")})
        self.assertEqual(len(got), len(golden))
        for index, (new, old) in enumerate(zip(got, golden)):
            with self.subTest(case=index):
                self.assertEqual(new, old)
        self.assertIn("no-plan-hash", got[-1][1])

    def test_a_non_daemon_error_of_the_live_read_is_raised_as_it_came(self):
        state = qnx_state(self.root, "s", qnx_specs(), self.ns["queue_add"], self.ns["queue_note"])
        calls = []

        def read(issue):
            calls.append(issue)
            raise KeyError("qnx")
        with self.assertRaises(KeyError):
            self.ns["queue_next"](str(state), 5, QNX_MOMENT + 60, read, set())
        self.assertEqual(calls, ["acme/widget#3"])   # asked once

    def test_a_fleetkit_failure_propagates_and_writes_nothing(self):
        mod = self.ns["_fleetkit_launch_queue"]()
        real = mod.queue_next_plan

        def boom(*args):
            raise RuntimeError("qnx boom")
        mod.queue_next_plan = boom
        try:
            state = qnx_state(self.root, "n", qnx_specs(), self.ns["queue_add"], self.ns["queue_note"])
            before = qnx_files(state)
            with self.assertRaises(RuntimeError) as got:
                self.ns["queue_next"](str(state), 5, QNX_MOMENT + 60, lambda issue: QNX_HASH, {("acme/widget#3", QNX_HASH)})
        finally:
            mod.queue_next_plan = real
        self.assertEqual(str(got.exception), "qnx boom")
        self.assertEqual(qnx_files(state), before)

    def test_the_plan_itself_writes_nothing(self):
        mod = self.ns["_fleetkit_launch_queue"]()
        state = qnx_state(self.root, "p", qnx_specs(), self.ns["queue_add"], self.ns["queue_note"])
        before = qnx_files(state)
        view, _ = mod.queue_view(str(state), QNX_MOMENT + 60)
        out, picked, notes = mod.queue_next_plan(view, 5, lambda issue: None, set(), ValueError)
        self.assertTrue(notes)
        self.assertEqual(qnx_files(state), before)

    def test_an_absent_fleetkit_is_an_import_error_naming_the_directory(self):
        self.ns["_FLEETKIT_LAUNCH_QUEUE"][:] = [None]
        state = self.root
        with self.assertRaises(ImportError) as got:
            self.ns["queue_next"](str(state), 1, QNX_MOMENT + 60, lambda issue: QNX_HASH, set())
        self.assertIn("fleetkit/", str(got.exception))


if __name__ == "__main__":
    unittest.main()
