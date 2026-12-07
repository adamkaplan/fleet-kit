"""fk-t19, Phase 3: the pure text of the queue command lives in fleetkit; the daemon's cmd_queue delegates and the fleetkit answers equal the
golden answers of the deleted legacy bodies (golden/launch_queue_cli.json)."""
from __future__ import annotations

import argparse
import ast
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

QCL_ROOT = Path(__file__).resolve().parents[2]
QCL_SRC = QCL_ROOT / "fleetkit" / "switchboard" / "launch_queue_cli.py"
QCL_GOLDEN = QCL_ROOT / "tests" / "switchboard" / "golden" / "launch_queue_cli.json"
QCL_ERRORS = ("plain", "a refusal: with colon", "", "unicode é")
QCL_KEYS = ("q1", "abc-123", "")
QCL_NOTES = (None, "", "note: q1 is refused (no-approval); it stays skipped until its lane appends a replacement line")


def qcl_namespace():
    import fleetkit.switchboard.launch_queue_cli  # noqa: F401
    src = (QCL_ROOT / "bin" / "switchboard" / "launch_queue.py").read_text() + "\n" + (QCL_ROOT / "bin" / "switchboard" / "reminders.py").read_text()
    ns = {"__file__": str(QCL_ROOT / "bin" / "fleet-switchboard"), "sys": sys, "argparse": argparse}
    wanted = {"_fleetkit_import", "_fleetkit_note", "_queue_missing", "_queue_cli", "_queue_help", "_queue_print", "_FLEETKIT_LAUNCH_QUEUE_CLI", "add_queue_parsers", "QUEUE_KEYS"}
    for node in ast.parse(src).body:
        name = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name and name in wanted:
            exec(compile(ast.get_source_segment(src, node), "qcl", "exec"), ns)
    return ns


def qcl_run(api):
    """The input table: every text function over the keys, notes, errors and help names (the golden file holds the legacy bodies' answers)."""
    out = []
    for key in QCL_KEYS:
        for failed in (False, True):
            out.append(api["queue_add_lines"](key, failed))
    for action in ("priority", "cancel"):
        for key in QCL_KEYS:
            for note in QCL_NOTES:
                out.append(api["queue_change_lines"](action, key, note))
    for lines in ([], ["a"], ["a", "b"], [""], ["", ""]):
        out.append(api["queue_join"](lines))
    for err in QCL_ERRORS:
        out.append(api["queue_refusal_line"](err))
    for key in QCL_KEYS:
        for state in ("launched", "refused"):
            out.append(api["queue_status_line"](key, state))
    for name in ("queue", "add", "list", "next", "status", "add-repo", "priority", "cancel"):
        out.append(api["queue_help"](name))
    return out


class QclParity(unittest.TestCase):
    def setUp(self):
        import fleetkit.switchboard.launch_queue_cli as mod
        self.mod = mod
        self.ns = qcl_namespace()

    def test_every_text_equals_the_golden_answers_of_the_legacy_bodies(self):
        golden = json.loads(QCL_GOLDEN.read_text())
        names = ("queue_add_lines", "queue_change_lines", "queue_join", "queue_refusal_line", "queue_status_line", "queue_help")
        got = qcl_run({n: getattr(self.mod, n) for n in names})
        self.assertEqual(json.loads(json.dumps(got)), golden)

    def test_help_matches_the_parser_text(self):
        top = argparse.ArgumentParser()
        self.ns["add_queue_parsers"](top.add_subparsers(dest="cmd"))
        sub = next(a for a in top._actions if isinstance(a, argparse._SubParsersAction))
        helps = {a.dest: a.help for a in sub._choices_actions}
        self.assertEqual(helps["queue"], self.mod.queue_help("queue"))
        queue = sub.choices["queue"]
        inner = next(a for a in queue._actions if isinstance(a, argparse._SubParsersAction))
        got = {a.dest: a.help for a in inner._choices_actions}
        for name in ("add", "list", "next", "status", "priority", "cancel"):
            self.assertEqual(got[name], self.mod.queue_help(name))
        repo = [a for a in inner.choices["add"]._actions if a.dest == "repo"][0]
        self.assertEqual(repo.help, self.mod.queue_help("add-repo"))


class QclCutover(unittest.TestCase):
    def setUp(self):
        self.ns = qcl_namespace()

    def test_delegates_without_a_note(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            got = self.ns["_queue_cli"]("queue_status_line", "q1", "launched")
        self.assertEqual(got, "status: q1 launched")
        self.assertEqual(err.getvalue(), "")

    def test_a_fleetkit_failure_propagates_as_it_came(self):
        def qcl_boom(*args):
            raise RuntimeError("boom")
        import fleetkit.switchboard.launch_queue_cli as mod
        original = mod.queue_status_line
        mod.queue_status_line = qcl_boom
        try:
            self.ns["_FLEETKIT_LAUNCH_QUEUE_CLI"][:] = []
            with self.assertRaises(RuntimeError) as got:
                self.ns["_queue_cli"]("queue_status_line", "q1", "launched")
        finally:
            mod.queue_status_line = original
        self.assertEqual(str(got.exception), "boom")

    def test_an_absent_package_is_an_import_error_naming_the_directory(self):
        self.ns["_FLEETKIT_LAUNCH_QUEUE_CLI"][:] = [None]
        with self.assertRaises(ImportError) as got:
            self.ns["_queue_cli"]("queue_refusal_line", "why")
        self.assertIn("fleetkit/", str(got.exception))

    def test_print_writes_nothing_for_none_and_joins_a_list(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.ns["_queue_print"](None)
            self.ns["_queue_print"](["a", "b"])
            self.ns["_queue_print"]("c")
        self.assertEqual(out.getvalue(), "a\nb\nc\n")


class QclHygiene(unittest.TestCase):
    def test_the_module_imports_nothing_but_the_future(self):
        tree = ast.parse(QCL_SRC.read_text())
        names = [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
        names += [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
        self.assertEqual([n for n in names if n != "__future__"], [])

    def test_no_io_or_clock_call(self):
        text = QCL_SRC.read_text()
        for token in ("open(", "print(", "os.", "time.", "subprocess"):
            self.assertNotIn(token, text)


if __name__ == "__main__":
    unittest.main()
