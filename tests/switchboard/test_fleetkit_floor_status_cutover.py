"""bin/floor_status.py: the pure functions delegate directly to fleetkit.floor.status (Phase 3: legacy bodies deleted, no fallback).

The answers of the deleted bodies are the golden fixture tests/switchboard/golden/floor_status.json (tools/golden-floor-status, run at commit 29065717)."""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

FSC_ROOT = Path(__file__).resolve().parents[2]
FSC_GOLDEN = FSC_ROOT / "tests" / "switchboard" / "golden" / "floor_status.json"
FSC_PURE = ("session_rows", "format_status_rows", "format_findings", "format_console", "session_path")


def fsc_module(path=None):
    spec = importlib.util.spec_from_file_location("fsc_floor_status_under_test", str(path or FSC_ROOT / "bin" / "floor_status.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def fsc_outcome(fn, *args):
    try:
        return {"ok": fn(*args)}
    except Exception as exc:
        return {"raise": type(exc).__name__, "message": str(exc)}


class FscBroken:
    """A fleetkit stand-in whose every function fails."""
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)

        def boom(*args):
            raise RuntimeError("planted")
        return boom


class FscDelegates(unittest.TestCase):
    def setUp(self):
        self.fs = fsc_module()
        self.fs._FLEETKIT_FLOOR_STATUS[:] = []
        self.gold = json.loads(FSC_GOLDEN.read_text(encoding="utf-8"))

    def test_the_public_names_agree_with_the_golden(self):
        self.assertIs(self.fs._fleetkit_floor_status(), sys.modules["fleetkit.floor.status"])
        for name in ("session_rows", "format_status_rows"):
            for row in self.gold[name]:
                self.assertEqual(fsc_outcome(getattr(self.fs, name), self.gold["answers"][row["answer"]], row["repo"]), row["result"])
        for name in ("format_findings", "format_console"):
            for row in self.gold[name]:
                self.assertEqual(fsc_outcome(getattr(self.fs, name), row["answer"]), row["result"])
        for row in self.gold["session_path"]:
            self.assertEqual(fsc_outcome(self.fs.session_path, row["id"], row["suffix"]), row["result"])

    def test_the_daemons_error_class_and_message_are_kept(self):
        for fn, args in ((self.fs.session_rows, ({},)), (self.fs.session_path, ("a/b",)), (self.fs.session_path, ("",))):
            with self.assertRaises(self.fs.FloorStatusError) as ctx:
                fn(*args)
            self.assertEqual(type(ctx.exception), self.fs.FloorStatusError)
            self.assertTrue(str(ctx.exception).startswith("floor"))

    def test_no_legacy_body_or_fallback_is_left(self):
        text = (FSC_ROOT / "bin" / "floor_status.py").read_text(encoding="utf-8")
        self.assertNotIn("_legacy_", text)
        self.assertNotIn("legacy body", text)
        for name in FSC_PURE:
            self.assertTrue(callable(getattr(self.fs, name)), name)


class FscFailsLoudly(unittest.TestCase):
    def setUp(self):
        self.fs = fsc_module()

    def test_a_call_time_failure_propagates_unchanged(self):
        self.fs._FLEETKIT_FLOOR_STATUS[:] = [FscBroken()]
        for name, args in (("session_rows", ({"sessions": []},)), ("format_status_rows", ({"sessions": []},)), ("format_findings", ({},)),
                           ("format_console", ({},)), ("session_path", ("ses_example1",))):
            with self.assertRaisesRegex(RuntimeError, "planted"):
                getattr(self.fs, name)(*args)

    def test_a_missing_attribute_is_not_hidden(self):
        self.fs._FLEETKIT_FLOOR_STATUS[:] = [object()]
        with self.assertRaises(AttributeError):
            self.fs.session_path("ses_example1")

    def _import_failure(self, make):
        saved = {k: v for k, v in sys.modules.items() if k == "fleetkit" or k.startswith("fleetkit.")}
        saved_path = list(sys.path)
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "bin").mkdir()
            make(Path(tmp))
            text = (FSC_ROOT / "bin" / "floor_status.py").read_text(encoding="utf-8")
            (Path(tmp) / "bin" / "floor_status.py").write_text(text, encoding="utf-8")
            mod = fsc_module(Path(tmp) / "bin" / "floor_status.py")
            for k in saved:
                del sys.modules[k]
            sys.path[:] = ([tmp] if (Path(tmp) / "fleetkit").is_dir() else []) + [p for p in sys.path if not (Path(p) / "fleetkit").is_dir()]
            try:
                with self.assertRaises(ImportError) as ctx:
                    mod._fleetkit_floor_status()
            finally:
                for k in [k for k in sys.modules if k == "fleetkit" or k.startswith("fleetkit.")]:
                    del sys.modules[k]
                sys.modules.update(saved)
                sys.path[:] = saved_path
        self.assertIsNotNone(ctx.exception.__cause__)
        return str(ctx.exception)

    def test_a_missing_fleetkit_directory_is_named(self):
        self.assertIn("fleetkit/ directory", self._import_failure(lambda tmp: None))

    def test_another_import_failure_is_not_called_a_missing_directory(self):
        def make(tmp):
            (tmp / "fleetkit" / "floor").mkdir(parents=True)
            (tmp / "fleetkit" / "__init__.py").write_text("")
            (tmp / "fleetkit" / "floor" / "__init__.py").write_text("")
            (tmp / "fleetkit" / "floor" / "status.py").write_text("def broken(:\n")
        msg = self._import_failure(make)
        self.assertIn("SyntaxError", msg)
        self.assertNotIn("directory is missing", msg)

    def test_a_missing_submodule_is_not_called_a_missing_directory(self):
        def make(tmp):
            (tmp / "fleetkit").mkdir()
            (tmp / "fleetkit" / "__init__.py").write_text("")
        msg = self._import_failure(make)
        self.assertIn("fleetkit.floor", msg)
        self.assertNotIn("directory is missing", msg)


if __name__ == "__main__":
    unittest.main()
