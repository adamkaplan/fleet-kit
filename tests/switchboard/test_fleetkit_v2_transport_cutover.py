"""Cutover of bin/switchboard/v2_transport.py to fleetkit.switchboard.v2_transport (fk-t80): wrappers, legacy fallback, the daemon's V2Error."""
from __future__ import annotations

import ast
import io
import json
import re
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

VTC_ROOT = Path(__file__).resolve().parents[2]
VTC_PART = VTC_ROOT / "bin" / "switchboard" / "v2_transport.py"
VTC_NAMES = ("DESCRIPTION_MAX", "V2Error", "_FLEETKIT_V2_TRANSPORT", "_fleetkit_v2_transport", "_via_fleetkit_v2_transport",
             "_legacy_without", "_without", "_legacy_valid_description", "valid_description")


def vtc_namespace():
    text = VTC_PART.read_text()
    ns = {"json": json, "__file__": str(VTC_ROOT / "bin" / "fleet-switchboard")}
    for node in ast.parse(text).body:
        name = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name in VTC_NAMES:
            exec(compile(ast.get_source_segment(text, node), name, "exec"), ns)
    return ns


class VtcBroken:
    """A fleetkit stand-in whose every function raises."""
    def __getattr__(self, name):
        def boom(*args):
            raise RuntimeError("boom")
        return boom


class VtcDelegates(unittest.TestCase):
    def setUp(self):
        self.ns = vtc_namespace()

    def test_the_real_module_is_used_and_agrees_with_legacy(self):
        self.assertEqual(self.ns["_fleetkit_v2_transport"]().__name__, "fleetkit.switchboard.v2_transport")
        body = {"b": 1, "a": [2], "skip": 3}
        self.assertEqual(self.ns["_without"](body, "skip"), self.ns["_legacy_without"](body, "skip"))
        self.assertEqual(self.ns["_without"]({}), "{}")
        for text in ("fine", "", "  ", "a\nb", "a\rb", "x" * 200, "x" * 201, None, 5):
            self.assertEqual(self.ns["valid_description"](text), self.ns["_legacy_valid_description"](text), repr(text))

    def test_every_wrapper_reaches_fleetkit(self):
        seen = []

        class Spy:
            def __getattr__(self, name):
                def call(*args):
                    seen.append(name)
                    return "spy"
                return call
        self.ns["_FLEETKIT_V2_TRANSPORT"][:] = [Spy()]
        self.assertEqual(self.ns["_without"]({}), "spy")
        self.assertEqual(self.ns["valid_description"]("x"), "spy")
        self.assertEqual(seen, ["without", "valid_description"])

    def test_the_daemons_error_class_and_messages_are_kept(self):
        from fleetkit.switchboard.v2_transport import V2Error as mine
        for args in (("http", 500, "boom"), ("timeout",), ("exit", None, "bad")):
            self.assertEqual(str(self.ns["V2Error"](*args)), str(mine(*args)))
        err = self.ns["V2Error"]("http", 404, "gone")
        self.assertEqual((err.reason, err.status, err.detail), ("http", 404, "gone"))
        self.assertEqual(len(re.findall(r"(?m)^class V2Error\(", VTC_PART.read_text())), 1)

    def test_each_name_is_defined_once_in_the_part(self):
        text = VTC_PART.read_text()
        for name in ("_legacy_without", "_without", "_legacy_valid_description", "valid_description"):
            self.assertEqual(len(re.findall(r"(?m)^def %s\(" % name, text)), 1, name)


class VtcFallsBack(unittest.TestCase):
    def setUp(self):
        self.ns = vtc_namespace()

    def test_absent_fleetkit_answers_from_legacy_silently(self):
        self.ns["_FLEETKIT_V2_TRANSPORT"][:] = [None]
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(self.ns["_without"]({"a": 1, "b": 2}, "a"), '{"b": 2}')
            self.assertTrue(self.ns["valid_description"]("ok"))
        self.assertEqual(err.getvalue(), "")

    def test_a_failure_is_said_every_time_and_legacy_answers(self):
        self.ns["_FLEETKIT_V2_TRANSPORT"][:] = [VtcBroken()]
        err = io.StringIO()
        with redirect_stderr(err):
            for _ in range(3):
                self.assertEqual(self.ns["_without"]({"a": 1}), '{"a": 1}')
                self.assertTrue(self.ns["valid_description"]("ok"))
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), 6)
        self.assertTrue(all("legacy body answered" in line for line in lines))

    def test_a_bad_argument_fails_with_the_legacy_error(self):
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(AttributeError):
            self.ns["_without"](None)
        self.assertEqual(err.getvalue(), "")   # no line claims an answer that never came
        with self.assertRaises(AttributeError):
            self.ns["_legacy_without"](None)


if __name__ == "__main__":
    unittest.main()
