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


V2T_GOLDEN = V2T_ROOT / "tests" / "switchboard" / "golden" / "v2_transport.json"   # generated from the legacy bodies before deletion (Phase 3); see tools/golden-v2-transport


def v2t_load_real():
    """The daemon's public names, loaded from the part without running the rest of the entry."""
    keep = []
    for node in ast.parse(V2T_SRC.read_text(encoding="utf-8")).body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in (
                "V2Error", "_without", "valid_description", "_fleetkit_v2_transport", "_via_fleetkit_v2_transport"):
            keep.append(node)
        elif isinstance(node, ast.Assign) and any(getattr(t, "id", "") in ("DESCRIPTION_MAX", "_FLEETKIT_V2_TRANSPORT") for t in node.targets):
            keep.append(node)
    ns = {"json": json, "__file__": str(V2T_SRC)}
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(V2T_SRC), "exec"), ns)
    return ns


class TestFleetkitV2Transport(unittest.TestCase):
    real = v2t_load_real()
    golden = json.loads(V2T_GOLDEN.read_text(encoding="utf-8"))

    def test_error_message_and_fields(self):
        for reason in ("http", "exit", "timeout"):
            for status in (None, 0, 404, "x"):
                for detail in (None, "", "boom", "a\nb"):
                    a, b = self.real["V2Error"](reason, status, detail), v2t_mine.V2Error(reason, status, detail)
                    self.assertEqual((str(a), a.reason, a.status, a.detail), (str(b), b.reason, b.status, b.detail))

    def test_without_matches_golden(self):
        self.assertTrue(self.golden["without"])
        for row in self.golden["without"]:
            self.assertEqual(self.real["_without"](row["body"], *row["names"]), row["answer"])
            self.assertEqual(v2t_mine.without(row["body"], *row["names"]), row["answer"])

    def test_valid_description_matches_golden(self):
        self.assertTrue(self.golden["valid_description"])
        for row in self.golden["valid_description"]:
            self.assertEqual(self.real["valid_description"](row["value"]), row["answer"], repr(row["value"]))
            self.assertEqual(v2t_mine.valid_description(row["value"]), row["answer"], repr(row["value"]))
        self.assertEqual(self.golden["description_max"], v2t_mine.DESCRIPTION_MAX)
        self.assertEqual(self.golden["description_max"], self.real["DESCRIPTION_MAX"])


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
