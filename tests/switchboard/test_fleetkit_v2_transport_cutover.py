"""Cutover of bin/switchboard/v2_transport.py to fleetkit.switchboard.v2_transport (fk-t80; Phase 3: legacy bodies deleted, no fallback)."""
from __future__ import annotations

import ast
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

VTC_ROOT = Path(__file__).resolve().parents[2]
VTC_PART = VTC_ROOT / "bin" / "switchboard" / "v2_transport.py"
VTC_GOLDEN = VTC_ROOT / "tests" / "switchboard" / "golden" / "v2_transport.json"
VTC_NAMES = ("DESCRIPTION_MAX", "V2Error", "_FLEETKIT_V2_TRANSPORT", "_fleetkit_v2_transport", "_via_fleetkit_v2_transport",
             "_without", "valid_description")


def vtc_namespace(file_path=None):
    text = VTC_PART.read_text()
    ns = {"json": json, "__file__": str(file_path or VTC_ROOT / "bin" / "fleet-switchboard")}
    for node in ast.parse(text).body:
        name = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name in VTC_NAMES:
            exec(compile(ast.get_source_segment(text, node), name, "exec"), ns)
    return ns


class VtcDelegates(unittest.TestCase):
    def setUp(self):
        self.ns = vtc_namespace()
        self.golden = json.loads(VTC_GOLDEN.read_text(encoding="utf-8"))

    def test_the_real_module_is_used_and_agrees_with_the_golden(self):
        self.assertEqual(self.ns["_fleetkit_v2_transport"]().__name__, "fleetkit.switchboard.v2_transport")
        for row in self.golden["without"]:
            self.assertEqual(self.ns["_without"](row["body"], *row["names"]), row["answer"])
        for row in self.golden["valid_description"]:
            self.assertEqual(self.ns["valid_description"](row["value"]), row["answer"], repr(row["value"]))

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

    def test_no_legacy_body_or_fallback_is_left(self):
        text = VTC_PART.read_text()
        self.assertNotIn("_legacy_", text)
        self.assertNotIn("legacy body", text)
        for name in ("_without", "valid_description"):
            self.assertEqual(len(re.findall(r"(?m)^def %s\(" % name, text)), 1, name)


class VtcFailsLoudly(unittest.TestCase):
    def test_a_call_time_failure_propagates(self):
        ns = vtc_namespace()

        class Broken:
            def __getattr__(self, name):
                def boom(*args):
                    raise RuntimeError("boom")
                return boom
        ns["_FLEETKIT_V2_TRANSPORT"][:] = [Broken()]
        with self.assertRaisesRegex(RuntimeError, "boom"):
            ns["_without"]({"a": 1})
        with self.assertRaisesRegex(RuntimeError, "boom"):
            ns["valid_description"]("ok")

    def test_a_bad_argument_fails_with_fleetkits_error(self):
        with self.assertRaises(AttributeError):
            vtc_namespace()["_without"](None)

    def test_a_missing_fleetkit_directory_is_named(self):
        import tempfile
        saved = {k: v for k, v in sys.modules.items() if k == "fleetkit" or k.startswith("fleetkit.")}
        saved_path = list(sys.path)
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "bin" / "switchboard").mkdir(parents=True)
            ns = vtc_namespace(Path(tmp) / "bin" / "switchboard" / "v2_transport.py")
            for k in saved:
                del sys.modules[k]
            sys.path[:] = [p for p in sys.path if not (Path(p) / "fleetkit").is_dir()]
            try:
                with self.assertRaises(ImportError) as ctx:
                    ns["_fleetkit_v2_transport"]()
            finally:
                sys.modules.pop("fleetkit", None)
                sys.modules.update(saved)
                sys.path[:] = saved_path
        self.assertIn("fleetkit/ directory", str(ctx.exception))
        self.assertIsNotNone(ctx.exception.__cause__)

    def test_another_import_failure_is_not_called_a_missing_directory(self):
        import tempfile
        saved = {k: v for k, v in sys.modules.items() if k == "fleetkit" or k.startswith("fleetkit.")}
        saved_path = list(sys.path)
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "fleetkit" / "switchboard"
            pkg.mkdir(parents=True)
            (Path(tmp) / "fleetkit" / "__init__.py").write_text("")
            (pkg / "__init__.py").write_text("")
            (pkg / "v2_transport.py").write_text("def broken(:\n")
            ns = vtc_namespace(Path(tmp) / "bin" / "switchboard" / "v2_transport.py")
            for k in saved:
                del sys.modules[k]
            sys.path[:] = [tmp] + [p for p in sys.path if not (Path(p) / "fleetkit").is_dir()]
            try:
                with self.assertRaises(ImportError) as ctx:
                    ns["_fleetkit_v2_transport"]()
            finally:
                for k in [k for k in sys.modules if k == "fleetkit" or k.startswith("fleetkit.")]:
                    del sys.modules[k]
                sys.modules.update(saved)
                sys.path[:] = saved_path
        self.assertIn("SyntaxError", str(ctx.exception))
        self.assertNotIn("directory is missing", str(ctx.exception))

    def test_a_missing_submodule_is_not_called_a_missing_directory(self):
        import tempfile
        saved = {k: v for k, v in sys.modules.items() if k == "fleetkit" or k.startswith("fleetkit.")}
        saved_path = list(sys.path)
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "fleetkit").mkdir()
            (Path(tmp) / "fleetkit" / "__init__.py").write_text("")
            ns = vtc_namespace(Path(tmp) / "bin" / "switchboard" / "v2_transport.py")
            for k in saved:
                del sys.modules[k]
            sys.path[:] = [tmp] + [p for p in sys.path if not (Path(p) / "fleetkit").is_dir()]
            try:
                with self.assertRaises(ImportError) as ctx:
                    ns["_fleetkit_v2_transport"]()
            finally:
                for k in [k for k in sys.modules if k == "fleetkit" or k.startswith("fleetkit.")]:
                    del sys.modules[k]
                sys.modules.update(saved)
                sys.path[:] = saved_path
        self.assertIn("fleetkit.switchboard", str(ctx.exception))
        self.assertNotIn("directory is missing", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
