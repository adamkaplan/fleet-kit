"""fleetkit.switchboard.v2_transport: parity with the real pure functions of bin/switchboard/v2_transport.py."""
from __future__ import annotations

import ast
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import v2_transport as v2t_mine  # noqa: E402

V2T_ROOT = Path(__file__).resolve().parents[2]
V2T_SRC = V2T_ROOT / "bin" / "switchboard" / "v2_transport.py"


def v2t_load_real():
    keep = []
    for node in ast.parse(V2T_SRC.read_text(encoding="utf-8")).body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in ("V2Error", "_without", "valid_description"):
            keep.append(node)
        elif isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "DESCRIPTION_MAX" for t in node.targets):
            keep.append(node)
    ns = {"json": json}
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(V2T_SRC), "exec"), ns)
    return ns


class TestFleetkitV2Transport(unittest.TestCase):
    real = v2t_load_real()

    def test_error_message_and_fields(self):
        for reason in ("http", "exit", "timeout"):
            for status in (None, 0, 404, "x"):
                for detail in (None, "", "boom", "a\nb"):
                    a, b = self.real["V2Error"](reason, status, detail), v2t_mine.V2Error(reason, status, detail)
                    self.assertEqual((str(a), a.reason, a.status, a.detail), (str(b), b.reason, b.status, b.detail))

    def test_without(self):
        bodies = [{}, {"a": 1}, {"b": [1, 2], "a": {"z": 1, "y": None}, "at": "t"}, {"é": "ü"}]
        for body in bodies:
            for names in ((), ("a",), ("at", "b"), ("missing",)):
                self.assertEqual(self.real["_without"](body, *names), v2t_mine.without(body, *names))

    def test_valid_description(self):
        values = [None, 5, "", "  ", "ok", "a\nb", "a\rb", "x" * 200, "x" * 201, " x ", "tab\tx", ["a"]]
        for value in values:
            self.assertEqual(self.real["valid_description"](value), v2t_mine.valid_description(value), repr(value))
        self.assertEqual(self.real["DESCRIPTION_MAX"], v2t_mine.DESCRIPTION_MAX)


class TestFleetkitV2TransportHygiene(unittest.TestCase):
    def test_imports_only_stdlib_and_no_io(self):
        text = (V2T_ROOT / "fleetkit" / "switchboard" / "v2_transport.py").read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                mods = [node.module or ""]
            else:
                continue
            for mod in mods:
                self.assertTrue(mod.split(".")[0] in ("__future__", "json") or mod.startswith("fleetkit.core"), mod)
        for bad in ("open(", "os.", "environ", "logging", "time.time", "subprocess", "socket"):
            self.assertNotIn(bad, text, bad)


if __name__ == "__main__":
    unittest.main()
