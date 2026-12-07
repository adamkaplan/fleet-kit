"""fleetkit.switchboard.facts: parity with bin/switchboard/facts.py (parsed with ast, never imported), and the cutover wrappers."""
from __future__ import annotations

import ast
import builtins
import io
import json
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import facts as fa_mine  # noqa: E402

FA_ROOT = Path(__file__).resolve().parents[2]
FA_CONSTS = ("DISK_GUARD_DEFAULTS", "DISK_GUARD_KEYS")
FA_WRAP = ("_FLEETKIT_FACTS", "_fleetkit_facts", "_via_fleetkit_facts", "validate_disk_guard", "disk_guard_settings", "disk_status_line")
FA_RAWS = (None, False, True, {}, [], "x", 5, {"min_free_gb": 20, "hard_free_gb": 5}, {"min_free_gb": 5, "hard_free_gb": 20},
           {"hard_free_gb": 60}, {"min_free_gb": -1}, {"min_free_gb": True}, {"min_free_gb": "5"}, {"prune": True}, {"prune": "yes"},
           {"prune": False, "min_free_gb": 1.5}, {"bogus": 1, "alpha": 2}, {"min_free_gb": 0, "hard_free_gb": 0})
FA_CONFIGS = ({}, {"disk_guard": False}, {"disk_guard": None}, {"disk_guard": {"min_free_gb": 20}}, {"disk_guard": {"hard_free_gb": 3, "prune": True}})
FA_FOUNDS = (None, (238 * 10**9, 1000 * 10**9), (30 * 10**9, 100 * 10**9), (5 * 10**9, 100 * 10**9), (0, 0), (10**9, 0), (49999999999, 10**12))


class FaConfigError(Exception):
    pass


def fa_namespace(names, extra=None):
    text = (FA_ROOT / "bin" / "switchboard" / "facts.py").read_text()
    ns = {"ConfigError": FaConfigError, "_is_number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
          "__file__": str(FA_ROOT / "bin" / "fleet-switchboard"), "disk_free": lambda path: FA_STATE["found"]}
    ns.update(extra or {})
    found = {}
    for node in ast.parse(text).body:
        name = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name in names and name not in found:
            found[name] = ast.get_source_segment(text, node)
    for name in names:
        assert name in found, name
        exec(compile(found[name], name, "exec"), ns)
    return ns


FA_STATE = {"found": None}


def fa_outcome(fn, *args):
    try:
        return ("ok", fn(*args))
    except Exception as exc:
        return ("raise", str(exc))


FA_GOLDEN = json.loads((Path(__file__).resolve().parent / "golden" / "facts_disk_guard.json").read_text())


class FactsParity(unittest.TestCase):
    """The fleetkit functions against the answers the daemon's own legacy bodies gave (golden/facts_disk_guard.json, generated before they were deleted)."""

    def test_constants_equal_the_daemons(self):
        ns = fa_namespace(FA_CONSTS)
        for name in FA_CONSTS:
            self.assertEqual(ns[name], getattr(fa_mine, name), name)

    def test_validate_equals_golden(self):
        for raw, want in FA_GOLDEN["validate"]:
            got = fa_outcome(lambda r, s: self._validate_as_daemon(r, s), raw, "cfg.json")
            self.assertEqual(want, list(got), raw)

    def _validate_as_daemon(self, raw, source):
        try:
            return fa_mine.validate_disk_guard(raw, source)
        except fa_mine.DiskGuardError as err:
            raise FaConfigError(str(err))

    def test_validate_raises_its_own_error_class(self):
        with self.assertRaises(fa_mine.DiskGuardError):
            fa_mine.validate_disk_guard({"min_free_gb": -1}, "cfg.json")
        self.assertTrue(issubclass(fa_mine.DiskGuardError, ValueError))

    def test_settings_equal_golden(self):
        for config, want in FA_GOLDEN["settings"]:
            self.assertEqual(want, list(fa_outcome(fa_mine.disk_guard_settings, config)), config)

    def test_status_line_equals_golden(self):
        for config, found, want in FA_GOLDEN["status"]:
            self.assertEqual(want, list(fa_outcome(fa_mine.disk_status_line, config, tuple(found) if found else None)), (config, found))

    def test_no_io_or_clock_in_the_module(self):
        text = (FA_ROOT / "fleetkit" / "switchboard" / "facts.py").read_text()
        for bad in ("import os", "import subprocess", "import time", "open(", "import socket", "import shutil"):
            self.assertNotIn(bad, text)


class FactsCutover(unittest.TestCase):
    def setUp(self):
        self.ns = fa_namespace(FA_CONSTS + FA_WRAP)

    def test_delegates_and_equals_golden(self):
        self.assertEqual(self.ns["_fleetkit_facts"]().__name__, "fleetkit.switchboard.facts")
        for raw, want in FA_GOLDEN["validate"]:
            self.assertEqual(want, list(fa_outcome(self.ns["validate_disk_guard"], raw, "cfg.json")), raw)
        for config, want in FA_GOLDEN["settings"]:
            self.assertEqual(want, list(fa_outcome(self.ns["disk_guard_settings"], config)), config)
        for config, found, want in FA_GOLDEN["status"]:
            FA_STATE["found"] = tuple(found) if found else None
            self.assertEqual(want, list(fa_outcome(self.ns["disk_status_line"], config, "/home/user/state")), (config, found))

    def test_a_config_error_is_the_daemons_with_the_same_message(self):
        with self.assertRaises(FaConfigError) as ctx:
            self.ns["validate_disk_guard"]({"min_free_gb": -1}, "cfg.json")
        self.assertEqual(str(ctx.exception), "cfg.json: 'disk_guard.min_free_gb' must be a number of gigabytes of at least 0, got -1")

    def test_the_wrapper_calls_fleetkit(self):
        seen = []

        class Fake:
            DiskGuardError = ValueError

            @staticmethod
            def disk_guard_settings(config):
                seen.append(config)
                return "from fleetkit"
        self.ns["_FLEETKIT_FACTS"][:] = [Fake]
        self.assertEqual(self.ns["disk_guard_settings"]({"a": 1}), "from fleetkit")
        self.assertEqual(seen, [{"a": 1}])

    def test_a_fleetkit_failure_propagates_with_its_message(self):
        class Broken:
            class DiskGuardError(ValueError):
                pass

            @staticmethod
            def disk_guard_settings(config):
                raise RuntimeError("boom")
        self.ns["_FLEETKIT_FACTS"][:] = [Broken]
        err = io.StringIO()
        with redirect_stderr(err):
            with self.assertRaises(RuntimeError) as ctx:
                self.ns["disk_guard_settings"]({})
        self.assertEqual(str(ctx.exception), "boom")
        self.assertEqual(err.getvalue(), "")

    def test_an_absent_fleetkit_fails_loudly_naming_the_directory(self):
        self.ns["_FLEETKIT_FACTS"][:] = []
        saved = {k: v for k, v in sys.modules.items() if k == "fleetkit" or k.startswith("fleetkit.")}
        for k in saved:
            del sys.modules[k]
        real_import = builtins.__import__

        def refuse(name, *a, **kw):
            if name.startswith("fleetkit"):
                raise ModuleNotFoundError("No module named 'fleetkit'", name="fleetkit")
            return real_import(name, *a, **kw)
        try:
            builtins.__import__ = refuse
            with self.assertRaises(ImportError) as ctx:
                self.ns["disk_guard_settings"]({})
        finally:
            builtins.__import__ = real_import
            sys.modules.update(saved)
        self.assertIn("fleetkit/", str(ctx.exception))
        self.assertEqual(self.ns["_FLEETKIT_FACTS"], [])

    def test_an_unreadable_volume_answers_none(self):
        FA_STATE["found"] = None
        self.assertIsNone(self.ns["disk_status_line"]({}, "/s"))

    def test_the_real_part_has_no_legacy_bodies(self):
        text = (FA_ROOT / "bin" / "switchboard" / "facts.py").read_text()
        self.assertNotIn("_legacy_", text)
        for name in ("validate_disk_guard", "disk_guard_settings", "disk_status_line"):
            self.assertRegex(text, r"(?m)^def %s\(" % name)
        self.assertIn("fleetkit.switchboard.facts", text)


if __name__ == "__main__":
    unittest.main()
