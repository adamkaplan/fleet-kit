"""fk-t19: the pure text of the queue command lives in fleetkit; the daemon's cmd_queue delegates and the legacy bodies stay as the fallback."""
from __future__ import annotations

import argparse
import ast
import contextlib
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

QCL_ROOT = Path(__file__).resolve().parents[2]
QCL_SRC = QCL_ROOT / "fleetkit" / "switchboard" / "launch_queue_cli.py"
QCL_ERRORS = ("plain", "a refusal: with colon", "", "unicode é")
QCL_KEYS = ("q1", "abc-123", "")
QCL_NOTES = (None, "", "note: q1 is refused (no-approval); it stays skipped until its lane appends a replacement line")


def qcl_namespace():
    import fleetkit.switchboard.launch_queue_cli  # noqa: F401
    src = (QCL_ROOT / "bin" / "switchboard" / "launch_queue.py").read_text() + "\n" + (QCL_ROOT / "bin" / "switchboard" / "reminders.py").read_text()
    ns = {"__file__": str(QCL_ROOT / "bin" / "fleet-switchboard"), "sys": sys, "argparse": argparse}
    wanted = {"_fleetkit_import", "_fleetkit_note", "_queue_cli", "_queue_help", "_queue_print", "_FLEETKIT_LAUNCH_QUEUE_CLI", "add_queue_parsers", "QUEUE_KEYS"}
    for node in ast.parse(src).body:
        name = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name and (name.startswith(("_legacy_queue_", "_LEGACY_QUEUE_")) or name in wanted):
            exec(compile(ast.get_source_segment(src, node), "qcl", "exec"), ns)
    return ns


class QclParity(unittest.TestCase):
    def setUp(self):
        import fleetkit.switchboard.launch_queue_cli as mod
        self.mod = mod
        self.ns = qcl_namespace()

    def test_add_lines(self):
        for key in QCL_KEYS:
            for failed in (False, True):
                self.assertEqual(self.mod.queue_add_lines(key, failed), self.ns["_legacy_queue_add_lines"](key, failed))

    def test_change_lines(self):
        for action in ("priority", "cancel"):
            for key in QCL_KEYS:
                for note in QCL_NOTES:
                    self.assertEqual(self.mod.queue_change_lines(action, key, note), self.ns["_legacy_queue_change_lines"](action, key, note))

    def test_join(self):
        for lines in ([], ["a"], ["a", "b"], [""], ["", ""]):
            self.assertEqual(self.mod.queue_join(lines), self.ns["_legacy_queue_join"](lines))

    def test_single_lines(self):
        for err in QCL_ERRORS:
            self.assertEqual(self.mod.queue_refusal_line(err), self.ns["_legacy_queue_refusal_line"](err))
        for key in QCL_KEYS:
            for state in ("launched", "refused"):
                self.assertEqual(self.mod.queue_status_line(key, state), self.ns["_legacy_queue_status_line"](key, state))

    def test_help(self):
        for name in ("queue", "add", "list", "next", "status", "add-repo", "priority", "cancel"):
            self.assertEqual(self.mod.queue_help(name), self.ns["_legacy_queue_help"](name))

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

    def qcl_call(self, *args):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            got = self.ns["_queue_cli"](*args)
        return got, err.getvalue()

    def test_delegates_without_a_note(self):
        got, err = self.qcl_call("queue_status_line", self.ns["_legacy_queue_status_line"], "q1", "launched")
        self.assertEqual(got, "status: q1 launched")
        self.assertEqual(err, "")

    def test_a_fleetkit_failure_is_noted_once_and_the_legacy_body_answers(self):
        self.ns["_FLEETKIT_LAUNCH_QUEUE_CLI"][:] = []

        def qcl_boom(*args):
            raise RuntimeError("boom")
        import fleetkit.switchboard.launch_queue_cli as mod
        original = mod.queue_status_line
        mod.queue_status_line = qcl_boom
        try:
            got, err = self.qcl_call("queue_status_line", self.ns["_legacy_queue_status_line"], "q1", "launched")
        finally:
            mod.queue_status_line = original
        self.assertEqual(got, "status: q1 launched")
        self.assertEqual(err.count("\n"), 1)
        self.assertIn("boom", err)

    def test_an_absent_function_answers_from_the_legacy_body(self):
        got, err = self.qcl_call("queue_no_such_function", self.ns["_legacy_queue_refusal_line"], "why")
        self.assertEqual(got, "queue: why")
        self.assertEqual(err, "")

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
