"""fleetkit.floor.status: parity with the golden answers of the deleted legacy bodies of bin/floor_status.py (tools/golden-floor-status) and the real `_text` and `_fields`."""
from __future__ import annotations

import ast
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.floor import status as fks_mod  # noqa: E402

FKS_SRC = Path(__file__).resolve().parents[2] / "bin" / "floor_status.py"
FKS_GOLDEN = Path(__file__).resolve().parents[2] / "tests" / "switchboard" / "golden" / "floor_status.json"
FKS_FUNCS = ("_text", "_fields")


def fks_real():
    """Exec only the named functions of the real source, never the module."""
    keep = [n for n in ast.parse(FKS_SRC.read_text(encoding="utf-8")).body if isinstance(n, ast.FunctionDef) and n.name in FKS_FUNCS]
    ns = {}
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(FKS_SRC), "exec"), ns)
    return ns


FKS_REAL = fks_real()
FKS_GOLD = json.loads(FKS_GOLDEN.read_text(encoding="utf-8"))   # answers of the deleted legacy bodies (tools/golden-floor-status)
FKS_ROWS = FKS_GOLD["answers"][0]["sessions"]
FKS_TEXTS = [None, "", [], ["a", "b"], ["a", 3], "one", {"x": 1}, 0]


def fks_outcome(fn, *args):
    try:
        return {"ok": fn(*args)}
    except Exception as err:  # noqa: BLE001
        return {"raise": type(err).__name__, "message": str(err)}


class TestFleetkitFloorStatus(unittest.TestCase):
    def test_session_rows_and_status_lines_match_the_golden(self):
        for name in ("session_rows", "format_status_rows"):
            for row in FKS_GOLD[name]:
                answer = FKS_GOLD["answers"][row["answer"]]
                self.assertEqual(fks_outcome(getattr(fks_mod, name), answer, row["repo"]), row["result"], (name, row["answer"], row["repo"]))

    def test_fields_and_text_match(self):
        for row in FKS_ROWS:
            self.assertEqual(fks_mod._fields(row), FKS_REAL["_fields"](row))
        for value in FKS_TEXTS + [" \n "]:
            for limit in (1, 10, 200):
                self.assertEqual(fks_mod._text(value, limit), FKS_REAL["_text"](value, limit))

    def test_findings_and_console_match_the_golden(self):
        for name in ("format_findings", "format_console"):
            for row in FKS_GOLD[name]:
                self.assertEqual(fks_outcome(getattr(fks_mod, name), row["answer"]), row["result"], (name, row["answer"]))

    def test_session_path_matches_the_golden_and_rejects(self):
        for row in FKS_GOLD["session_path"]:
            self.assertEqual(fks_outcome(fks_mod.session_path, row["id"], row["suffix"]), row["result"], row)
        with self.assertRaises(fks_mod.FloorStatusError):
            fks_mod.session_path("a/b")

    def test_no_failure_leaks_a_different_type(self):
        with self.assertRaises(fks_mod.FloorStatusError) as ctx:
            fks_mod.session_rows({})
        self.assertIn("no sessions list", str(ctx.exception))


class TestFleetkitFloorStatusHygiene(unittest.TestCase):
    def test_module_is_pure(self):
        tree = ast.parse(Path(fks_mod.__file__).read_text(encoding="utf-8"))
        imports = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        imports |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertFalse(imports & {"os", "subprocess", "socket", "time", "datetime", "sys"})


if __name__ == "__main__":
    unittest.main()
