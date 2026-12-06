"""fleetkit.floor.status: parity with the real functions of bin/floor_status.py."""
from __future__ import annotations

import ast
import sys
import unittest
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.floor import status as fks_mod  # noqa: E402

FKS_SRC = Path(__file__).resolve().parents[2] / "bin" / "floor_status.py"
FKS_FUNCS = ("_text", "_fields", "_legacy_session_rows", "_legacy_format_status_rows", "_legacy_format_findings", "_legacy_format_console", "_legacy_session_path")


def fks_real():
    """Exec only the named class and functions of the real source, never the module."""
    keep = [n for n in ast.parse(FKS_SRC.read_text(encoding="utf-8")).body
            if (isinstance(n, ast.FunctionDef) and n.name in FKS_FUNCS) or (isinstance(n, ast.ClassDef) and n.name == "FloorStatusError")]
    ns = {"urllib": urllib}
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(FKS_SRC), "exec"), ns)
    for name in FKS_FUNCS:
        if name.startswith("_legacy_"):
            ns[name[len("_legacy_"):]] = ns[name]   # the parity test reads the legacy bodies under their plain names
    return ns


FKS_REAL = fks_real()

FKS_ROWS = [
    {"session_id": "ses_example1", "repo": "acme-org/widget-service", "ref": "swarm/x", "state": "landed", "rounds": 2, "landed_sha": "a" * 40, "reason": "ok"},
    {"work_id": "w2", "repo": "acme-org/widget-api", "branch": "b", "state": "failed", "round_num": 3, "rc": 0, "reason": "line one\n  line   two"},
    {"id": "i3", "state": None, "round": "x", "candidate_sha": "c" * 99, "rc": 7},
    {"name": "n4", "reason": "r" * 400},
    {},
    {"session": "s5", "rounds": True, "repo": "acme-org/widget-service"},
]
FKS_ANSWERS = [{"sessions": FKS_ROWS}, {"sessions": []}, {"sessions": FKS_ROWS + ["junk", 3, None]},
               {}, {"sessions": "no"}, None, [], "text", {"sessions": None}]
FKS_TEXTS = [None, "", [], ["a", "b"], ["a", 3], "one", {"x": 1}, 0]


def fks_outcome(fn, *args):
    try:
        return ("ok", fn(*args))
    except Exception as err:  # noqa: BLE001
        return (type(err).__name__, str(err))


class TestFleetkitFloorStatus(unittest.TestCase):
    def test_session_rows_and_status_lines_match(self):
        for answer in FKS_ANSWERS:
            for repo in (None, "", "acme-org/widget-service", "acme-org/widget-api", "other"):
                for name in ("session_rows", "format_status_rows"):
                    self.assertEqual(fks_outcome(getattr(fks_mod, name), answer, repo),
                                     fks_outcome(FKS_REAL[name], answer, repo), (name, answer, repo))

    def test_fields_and_text_match(self):
        for row in FKS_ROWS:
            self.assertEqual(fks_mod._fields(row), FKS_REAL["_fields"](row))
        for value in FKS_TEXTS + [" \n "]:
            for limit in (1, 10, 200):
                self.assertEqual(fks_mod._text(value, limit), FKS_REAL["_text"](value, limit))

    def test_findings_and_console_match(self):
        for value in FKS_TEXTS:
            for key in ("findings", "console", "text"):
                answer = {key: value}
                self.assertEqual(fks_mod.format_findings(answer), FKS_REAL["format_findings"](answer))
                self.assertEqual(fks_mod.format_console(answer), FKS_REAL["format_console"](answer))
        for answer in FKS_ANSWERS:
            self.assertEqual(fks_mod.format_findings(answer), FKS_REAL["format_findings"](answer))
            self.assertEqual(fks_mod.format_console(answer), FKS_REAL["format_console"](answer))
        self.assertEqual(fks_mod.format_console({"console": "a", "text": "b"}), "a")

    def test_session_path_matches_and_rejects(self):
        for sid in ("ses_example1", "a b", "a/b", "", None, 5, "é?#"):
            for suffix in ("", "/findings", "/console"):
                self.assertEqual(fks_outcome(fks_mod.session_path, sid, suffix), fks_outcome(FKS_REAL["session_path"], sid, suffix))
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
