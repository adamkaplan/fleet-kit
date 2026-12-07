"""bin/switchboard/agents_verify.py: the functions fk-t50 extracted delegate to fleetkit.switchboard.agents_verify and answer with no legacy fallback: an import failure is an ImportError naming fleetkit/ (Phase 3)."""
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
                name in AVC_PURE or name.startswith(("_fleetkit", "_via_fleetkit")) or name == "RehearseError"):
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
    RehearseError = type("AvcFleetkitRehearseError", (Exception,), {})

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

    def test_every_extracted_function_has_a_wrapper_and_no_legacy_body(self):
        for name in AVC_PURE:
            self.assertTrue(callable(getattr(self.av, name)), name)
            self.assertFalse(hasattr(self.av, "_legacy_" + name), name)
            self.assertTrue(hasattr(avc_mine, name), name)
        self.assertNotIn("_legacy_", AVC_PATH.read_text())

    def test_the_module_resolves_and_answers_like_fleetkit(self):
        self.assertIs(self.av._fleetkit_agents_verify(), sys.modules["fleetkit.switchboard.agents_verify"])
        self.assertEqual(self.av.rehearse_parse_plan(AVC_PLAN), avc_mine.rehearse_parse_plan(AVC_PLAN))
        self.assertEqual(self.av.edit_one_line(" a  b " * 100), avc_mine.edit_one_line(" a  b " * 100))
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
            argc = getattr(avc_mine, name).__code__.co_argcount
            self.assertEqual(getattr(self.av, name)(*([""] * argc)), "spy", name)
        self.assertEqual(sorted(seen), sorted(AVC_PURE))


class AvcFailsLoudly(unittest.TestCase):
    def setUp(self):
        self.av = avc_module()

    def test_a_fleetkit_failure_propagates_and_is_not_answered_elsewhere(self):
        self.av._FLEETKIT_AGENTS_VERIFY[:] = [AvcBroken()]
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(RuntimeError) as ctx:
            self.av.merge_ref_line("main", ["a" * 40], "b" * 40, "stale")
        self.assertEqual(str(ctx.exception), "planted")
        self.assertEqual(err.getvalue(), "")

    def test_a_missing_fleetkit_function_is_an_error(self):
        self.av._FLEETKIT_AGENTS_VERIFY[:] = [type("Empty", (), {})]
        with self.assertRaises(AttributeError):
            self.av.agent_body("a\n---\nbody")

    def test_the_daemons_own_error_class_is_raised_with_the_same_message(self):
        big = "x" * 200001
        self.av._FLEETKIT_AGENTS_VERIFY[:] = [avc_mine]
        got = avc_outcome(self.av.rehearse_find_block, big)
        self.assertEqual(got[:2], ("raise", "RehearseError"))
        with self.assertRaises(self.av.RehearseError) as ctx:
            self.av.rehearse_find_block(big)
        self.assertNotIsInstance(ctx.exception, avc_mine.RehearseError)
        with self.assertRaises(avc_mine.RehearseError) as theirs:
            avc_mine.rehearse_find_block(big)
        self.assertEqual(str(ctx.exception), str(theirs.exception))

    def test_an_import_failure_raises_naming_the_fleetkit_directory(self):
        import builtins
        self.av._FLEETKIT_AGENTS_VERIFY[:] = []
        real = builtins.__import__

        def refuse(name, *a, **k):
            if name.startswith("fleetkit.switchboard.agents_verify"):
                raise ModuleNotFoundError("planted", name="fleetkit")
            return real(name, *a, **k)
        err = io.StringIO()
        builtins.__import__ = refuse
        try:
            with redirect_stderr(err), self.assertRaises(ImportError) as ctx:
                self.av._fleetkit_agents_verify()
        finally:
            builtins.__import__ = real
        self.assertIn("fleetkit/", str(ctx.exception))
        self.assertEqual(self.av._FLEETKIT_AGENTS_VERIFY, [])


if __name__ == "__main__":
    unittest.main()
