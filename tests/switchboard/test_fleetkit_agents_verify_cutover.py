"""bin/switchboard/agents_verify.py: the functions fk-t50 extracted delegate to fleetkit.switchboard.agents_verify and fall back to their `_legacy_` bodies."""
from __future__ import annotations

import ast
import io
import re
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import agents_verify as avc_mine  # noqa: E402

AVC_ROOT = Path(__file__).resolve().parents[2]
AVC_PATH = AVC_ROOT / "bin" / "switchboard" / "agents_verify.py"
AVC_PURE = ("agent_body", "marked_name", "edit_one_line", "merge_ref_line", "rehearse_sentences_of", "rehearse_section_of", "_rehearse_value",
            "rehearse_find_block", "rehearse_parse_plan", "rehearse_kind_of", "rehearse_reached", "rehearse_check_guards", "rehearse_brief",
            "rehearse_read_report", "rehearse_render_table")
AVC_PLAN = "```\nrehearsal:\nbase: main\nadditions:\n  - command: foo\ntests:\n  - TestA\n```\n"


def avc_module():
    """The part's source run on its own: its top-level definitions in a fresh namespace (the part is never imported by name)."""
    text = AVC_PATH.read_text()
    ns = {"re": re, "os": __import__("os"), "__file__": str(AVC_PATH), "__name__": "avc_under_test"}
    for node in ast.parse(text).body:
        name = getattr(node, "name", None)
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and name is not None and (
                name in AVC_PURE or name.startswith(("_legacy_", "_fleetkit", "_via_fleetkit")) or name == "RehearseError"):
            exec(compile(ast.get_source_segment(text, node), name, "exec"), ns)
        elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and (
                node.targets[0].id.startswith(("REHEARSE_", "_FLEETKIT_", "MARKER", "MERGE_REF", "_RULE", "_MAP", "COMMENT", "PLAN")) or node.targets[0].id == "EXPECTED_AGENTS"):
            exec(compile(ast.get_source_segment(text, node), "assign", "exec"), ns)
    return type("AvcModule", (), ns)


def avc_outcome(fn, *args):
    try:
        return ("ok", fn(*args))
    except Exception as exc:
        return ("raise", type(exc).__name__, str(exc))


class AvcBroken:
    """A fleetkit stand-in whose every function fails."""
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)

        def boom(*args):
            raise RuntimeError("planted")
        return boom


class AvcDelegates(unittest.TestCase):
    def setUp(self):
        self.av = avc_module()
        self.av._FLEETKIT_AGENTS_VERIFY[:] = []

    def test_every_extracted_function_has_a_wrapper_and_a_legacy_body(self):
        for name in AVC_PURE:
            self.assertTrue(callable(getattr(self.av, name)), name)
            self.assertTrue(callable(getattr(self.av, "_legacy_" + name)), name)
            self.assertTrue(hasattr(avc_mine, name), name)

    def test_the_module_resolves_and_answers_like_legacy(self):
        self.assertIs(self.av._fleetkit_agents_verify(), sys.modules["fleetkit.switchboard.agents_verify"])
        self.assertEqual(self.av.rehearse_parse_plan(AVC_PLAN), self.av._legacy_rehearse_parse_plan(AVC_PLAN))
        self.assertEqual(self.av.edit_one_line(" a  b " * 100), self.av._legacy_edit_one_line(" a  b " * 100))
        self.assertEqual(self.av.marked_name("x <!-- fleet-switchboard:from=lane-1 -->"), "lane-1")

    def test_every_wrapper_reaches_fleetkit(self):
        seen = []

        class Spy:
            def __getattr__(self, name):
                def call(*args):
                    seen.append(name)
                    return "spy"
                return call
        self.av._FLEETKIT_AGENTS_VERIFY[:] = [Spy()]
        for name in AVC_PURE:
            argc = getattr(self.av, "_legacy_" + name).__code__.co_argcount
            self.assertEqual(getattr(self.av, name)(*([""] * argc)), "spy", name)
        self.assertEqual(sorted(seen), sorted(AVC_PURE))


class AvcFallsBack(unittest.TestCase):
    def setUp(self):
        self.av = avc_module()

    def test_absent_fleetkit_answers_from_legacy_silently(self):
        self.av._FLEETKIT_AGENTS_VERIFY[:] = [None]
        err = io.StringIO()
        with redirect_stderr(err):
            got = self.av.rehearse_parse_plan(AVC_PLAN)
        self.assertEqual(got, self.av._legacy_rehearse_parse_plan(AVC_PLAN))
        self.assertEqual(err.getvalue(), "")

    def test_a_fleetkit_failure_is_said_and_legacy_answers(self):
        self.av._FLEETKIT_AGENTS_VERIFY[:] = [AvcBroken()]
        err = io.StringIO()
        with redirect_stderr(err):
            got = self.av.merge_ref_line("main", ["a" * 40], "b" * 40, "stale")
        self.assertEqual(got, self.av._legacy_merge_ref_line("main", ["a" * 40], "b" * 40, "stale"))
        self.assertIn("fleetkit merge_ref_line failed", err.getvalue())

    def test_a_missing_fleetkit_function_falls_back(self):
        self.av._FLEETKIT_AGENTS_VERIFY[:] = [type("Empty", (), {})]
        self.assertEqual(self.av.agent_body("a\n---\nbody"), "body")

    def test_the_daemons_own_error_class_is_raised(self):
        big = "x" * 200001
        self.av._FLEETKIT_AGENTS_VERIFY[:] = [avc_mine]
        got = avc_outcome(self.av.rehearse_find_block, big)
        self.assertEqual(got[:2], ("raise", "RehearseError"))
        with self.assertRaises(self.av.RehearseError):
            self.av.rehearse_find_block(big)
        self.av._FLEETKIT_AGENTS_VERIFY[:] = [AvcBroken()]
        with redirect_stderr(io.StringIO()), self.assertRaises(self.av.RehearseError):
            self.av.rehearse_find_block(big)

    def test_an_import_failure_other_than_absence_is_said(self):
        import builtins
        self.av._FLEETKIT_AGENTS_VERIFY[:] = []
        real = builtins.__import__

        def refuse(name, *a, **k):
            if name.startswith("fleetkit.switchboard.agents_verify"):
                raise ImportError("planted")
            return real(name, *a, **k)
        err = io.StringIO()
        builtins.__import__ = refuse
        try:
            with redirect_stderr(err):
                self.assertIsNone(self.av._fleetkit_agents_verify())
        finally:
            builtins.__import__ = real
        self.assertIn("did not import", err.getvalue())


if __name__ == "__main__":
    unittest.main()
