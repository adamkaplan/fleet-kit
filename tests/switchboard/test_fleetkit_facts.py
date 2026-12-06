"""fleetkit.switchboard.facts: parity with bin/switchboard/facts.py (parsed with ast, never imported), and the cutover wrappers."""
from __future__ import annotations

import ast
import io
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import facts as fa_mine  # noqa: E402

FA_ROOT = Path(__file__).resolve().parents[2]
FA_CONSTS = ("DISK_GUARD_DEFAULTS", "DISK_GUARD_KEYS")
FA_WRAP = ("_FLEETKIT_FACTS", "_fleetkit_facts", "_via_fleetkit_facts", "validate_disk_guard", "disk_guard_settings", "disk_status_line")
FA_LEGACY = ("_legacy_validate_disk_guard", "_legacy_disk_guard_settings", "_legacy_disk_status_line")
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


class FactsParity(unittest.TestCase):
    def setUp(self):
        self.ns = fa_namespace(FA_CONSTS + FA_LEGACY)
        self.ns["disk_guard_settings"] = self.ns["_legacy_disk_guard_settings"]   # the legacy line calls the public name

    def test_constants_equal_the_daemons(self):
        for name in FA_CONSTS:
            self.assertEqual(self.ns[name], getattr(fa_mine, name), name)

    def test_validate_equals_legacy(self):
        for raw in FA_RAWS:
            want = fa_outcome(self.ns["_legacy_validate_disk_guard"], raw, "cfg.json")
            got = fa_outcome(fa_mine.validate_disk_guard, raw, "cfg.json")
            self.assertEqual(want, got, raw)

    def test_validate_raises_its_own_error_class(self):
        with self.assertRaises(fa_mine.DiskGuardError):
            fa_mine.validate_disk_guard({"min_free_gb": -1}, "cfg.json")
        self.assertTrue(issubclass(fa_mine.DiskGuardError, ValueError))

    def test_settings_equal_legacy(self):
        for config in FA_CONFIGS:
            self.assertEqual(self.ns["_legacy_disk_guard_settings"](config), fa_mine.disk_guard_settings(config), config)
        self.assertEqual(fa_outcome(self.ns["_legacy_disk_guard_settings"], None), fa_outcome(fa_mine.disk_guard_settings, None))

    def test_status_line_equals_legacy(self):
        for config in FA_CONFIGS:
            for found in FA_FOUNDS:
                FA_STATE["found"] = found
                self.assertEqual(self.ns["_legacy_disk_status_line"](config, "/home/user/state"), fa_mine.disk_status_line(config, found), (config, found))

    def test_no_io_or_clock_in_the_module(self):
        text = (FA_ROOT / "fleetkit" / "switchboard" / "facts.py").read_text()
        for bad in ("import os", "import subprocess", "import time", "open(", "import socket", "import shutil"):
            self.assertNotIn(bad, text)


class FactsCutover(unittest.TestCase):
    def setUp(self):
        self.ns = fa_namespace(FA_CONSTS + FA_LEGACY + FA_WRAP)

    def test_delegates_and_equals_legacy_when_fleetkit_imports(self):
        self.assertEqual(self.ns["_fleetkit_facts"]().__name__, "fleetkit.switchboard.facts")
        for raw in FA_RAWS:
            self.assertEqual(fa_outcome(self.ns["_legacy_validate_disk_guard"], raw, "c"), fa_outcome(self.ns["validate_disk_guard"], raw, "c"), raw)
        for config in FA_CONFIGS:
            self.assertEqual(self.ns["_legacy_disk_guard_settings"](config), self.ns["disk_guard_settings"](config))
            for found in FA_FOUNDS:
                FA_STATE["found"] = found
                self.assertEqual(self.ns["_legacy_disk_status_line"](config, "/s"), self.ns["disk_status_line"](config, "/s"), (config, found))

    def test_a_config_error_is_the_daemons_with_the_same_message(self):
        with self.assertRaises(FaConfigError) as ctx:
            self.ns["validate_disk_guard"]({"min_free_gb": -1}, "cfg.json")
        self.assertEqual(str(ctx.exception), "cfg.json: 'disk_guard.min_free_gb' must be a number of gigabytes of at least 0, got -1")

    def test_the_wrapper_calls_fleetkit(self):
        seen = []

        class Fake:
            @staticmethod
            def disk_guard_settings(config):
                seen.append(config)
                return "from fleetkit"
        self.ns["_FLEETKIT_FACTS"][:] = [Fake]
        self.assertEqual(self.ns["disk_guard_settings"]({"a": 1}), "from fleetkit")
        self.assertEqual(seen, [{"a": 1}])

    def test_absent_fleetkit_answers_from_legacy_silently(self):
        self.ns["_FLEETKIT_FACTS"][:] = [None]
        FA_STATE["found"] = (30 * 10**9, 100 * 10**9)
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(self.ns["disk_guard_settings"]({}), {"min_free_gb": 50, "hard_free_gb": 10})
            self.assertIn("LOW", self.ns["disk_status_line"]({}, "/s"))
            self.assertIsNone(self.ns["validate_disk_guard"](None, "c"))
        self.assertEqual(err.getvalue(), "")

    def test_every_fleetkit_failure_is_said_and_legacy_answers(self):
        class Broken:
            @staticmethod
            def disk_guard_settings(config):
                raise RuntimeError("boom")
        self.ns["_FLEETKIT_FACTS"][:] = [Broken]
        err = io.StringIO()
        with redirect_stderr(err):
            for _ in range(3):
                self.assertEqual(self.ns["disk_guard_settings"]({}), {"min_free_gb": 50, "hard_free_gb": 10})
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn("disk_guard_settings failed", lines[0])
        self.assertIn("boom", lines[0])

    def test_a_bad_argument_raises_what_the_legacy_raises(self):
        err = io.StringIO()
        with redirect_stderr(err):
            got = fa_outcome(self.ns["disk_guard_settings"], None)
        self.assertEqual(got, fa_outcome(self.ns["_legacy_disk_guard_settings"], None))
        self.assertEqual(got[0], "raise")

    def test_an_unreadable_volume_answers_none(self):
        FA_STATE["found"] = None
        self.assertIsNone(self.ns["disk_status_line"]({}, "/s"))

    def test_the_real_part_keeps_the_legacy_bodies_and_the_wrappers(self):
        text = (FA_ROOT / "bin" / "switchboard" / "facts.py").read_text()
        for name in FA_LEGACY + ("validate_disk_guard", "disk_guard_settings", "disk_status_line"):
            self.assertRegex(text, r"(?m)^def %s\(" % name)
        self.assertIn("fleetkit.switchboard.facts", text)


if __name__ == "__main__":
    unittest.main()
