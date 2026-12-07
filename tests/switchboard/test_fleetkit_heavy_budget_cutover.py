"""bin/switchboard/heavy_budget.py delegates directly to fleetkit.switchboard.heavy_budget (legacy bodies deleted, Phase 3): the public names against
tests/switchboard/golden/heavy_budget.json (generated at commit 79a5cd15 by tools/golden-heavy-budget), the loud failures, the real lookup."""
from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import unittest
from unittest import mock
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

HBG_ROOT = Path(__file__).resolve().parents[2]
HBG_PART = HBG_ROOT / "bin" / "switchboard" / "heavy_budget.py"
HBG_GOLDEN = HBG_ROOT / "tests" / "switchboard" / "golden" / "heavy_budget.json"


class HbgConfigError(Exception):
    """Stands in for the daemon's own ConfigError (not a ValueError)."""


class HbgObs:
    def __init__(self, name, session_id=None):
        self.name, self.session_id = name, session_id


def hbg_namespace():
    """The part's top-level assignments and functions (the daemon's names it reads are given), executed once."""
    text = HBG_PART.read_text()
    ns = {"ConfigError": HbgConfigError, "datetime": datetime, "timezone": timezone, "__file__": str(HBG_PART)}
    stop = "def cloud_sender("
    for node in ast.parse(text[:text.index(stop)]).body:
        exec(compile(ast.Module([node], []), "heavy_budget", "exec"), ns)
    return ns


def hbg_stamp(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def hbg_stdlib():
    """The interpreter's own library directories: everything on sys.path that is not the repository or one of its folders."""
    return [p for p in sys.path if p and not Path(p).resolve().is_relative_to(HBG_ROOT)] if hasattr(Path, "is_relative_to") else [
        p for p in sys.path if p and str(HBG_ROOT) not in str(Path(p).resolve())]


def hbg_outcome(fn, *args):
    try:
        return ["ok", fn(*args)]
    except Exception as exc:
        return ["raise", type(exc).__name__, str(exc)]


class HbgDelegates(unittest.TestCase):
    def setUp(self):
        self.ns = hbg_namespace()
        self.data = json.loads(HBG_GOLDEN.read_text(encoding="utf-8"))

    def test_the_real_module_is_used_and_equals_the_golden(self):
        ns, data = self.ns, self.data
        self.assertEqual(ns["_fleetkit_heavy_budget"]().__name__, "fleetkit.switchboard.heavy_budget")
        for row in data["cloud_record_live"]:
            self.assertEqual(hbg_outcome(ns["cloud_record_live"], row["record"], "w", row["retired"], row["reports"], data["now"]), row["answer"], row)
        for row in data["_cloud_boss"]:
            self.assertEqual(hbg_outcome(ns["_cloud_boss"], row["value"]), row["answer"], row)
        for row in data["_cloud_when"]:
            self.assertEqual(hbg_outcome(ns["_cloud_when"], row["text"]), row["answer"], row)
        for row in data["coder_finished"]:
            self.assertEqual(hbg_outcome(ns["coder_finished"], HbgObs("c", row["session"]), row["retired"], row["reports"]), row["answer"], row)
        for row in data["source_budget_seconds"]:
            self.assertEqual(hbg_outcome(ns["source_budget_seconds"], row["config"], row["name"]), row["answer"], row)

    def test_a_refusal_is_the_daemons_error_with_the_golden_message(self):
        rows = [r for r in self.data["validate_source_budgets"] if r["answer"][0] == "raise"]
        self.assertTrue(rows)
        for row in rows:
            with self.assertRaises(HbgConfigError) as mine:
                self.ns["validate_source_budgets"](row["config"], "cfg.json")
            self.assertEqual(["raise", "ConfigError", str(mine.exception)], row["answer"], row)
        for row in (r for r in self.data["validate_source_budgets"] if r["answer"][0] == "ok"):
            self.assertEqual(hbg_outcome(self.ns["validate_source_budgets"], row["config"], "cfg.json"), row["answer"], row)

    def test_the_part_has_no_legacy_bodies(self):
        text = HBG_PART.read_text()
        self.assertNotIn("_legacy_", text)
        self.assertIn("fleetkit.switchboard.heavy_budget", text)

    def test_the_real_lookup_finds_fleetkit_with_only_the_bin_dir_on_the_path(self):
        code = ("import sys, os.path, importlib.util; sys.path[:] = [%r] + %r; ns = {'__file__': %r}; exec(compile(open(%r).read(), 'part', 'exec'), ns); "
                "m = ns['_fleetkit_heavy_budget'](); print(getattr(m, '__name__', None))" % (str(HBG_ROOT / "bin"), hbg_stdlib(), str(HBG_PART), str(HBG_PART)))
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd="/", timeout=60)
        self.assertEqual(done.stdout.strip(), "fleetkit.switchboard.heavy_budget", done.stderr)


class HbgLoud(unittest.TestCase):
    def setUp(self):
        self.ns = hbg_namespace()

    def refuse(self, error):
        self.ns["_FLEETKIT_HEAVY_BUDGET"][:] = []
        real = __import__

        def refuse(name, *args, **kw):
            if name.startswith("fleetkit"):
                raise error
            return real(name, *args, **kw)
        return mock.patch("builtins.__import__", refuse)

    def test_a_missing_fleetkit_fails_loudly_naming_the_directory(self):
        with self.refuse(ModuleNotFoundError("No module named 'fleetkit'", name="fleetkit")), self.assertRaises(ImportError) as caught:
            self.ns["source_budget_seconds"]({}, "catch_up")
        self.assertIn("fleetkit/ directory is missing", str(caught.exception))
        self.assertIn("ModuleNotFoundError", str(caught.exception))

    def test_another_import_failure_is_not_called_a_missing_directory(self):
        with self.refuse(SyntaxError("bad syntax in a fleetkit module")), self.assertRaises(ImportError) as caught:
            self.ns["source_budget_seconds"]({}, "catch_up")
        self.assertIn("SyntaxError", str(caught.exception))
        self.assertIn("bad syntax", str(caught.exception))
        self.assertNotIn("directory is missing", str(caught.exception))

    def test_a_fleetkit_failure_propagates_with_its_type_and_text(self):
        class Broken:
            ConfigError = type("ConfigError", (ValueError,), {})

            @staticmethod
            def source_budget_seconds(*args):
                raise RuntimeError("boom")

            @staticmethod
            def validate_source_budgets(*args):
                raise RuntimeError("boom")
        self.ns["_FLEETKIT_HEAVY_BUDGET"][:] = [Broken]
        for name, args in (("source_budget_seconds", ({}, "charters")), ("validate_source_budgets", ({}, "cfg"))):
            with self.assertRaises(RuntimeError) as caught:
                self.ns[name](*args)
            self.assertEqual(str(caught.exception), "boom")

    def test_a_fleetkit_refusal_becomes_the_daemons_error_with_the_same_message(self):
        class Refusing:
            ConfigError = type("ConfigError", (ValueError,), {})

            @staticmethod
            def validate_source_budgets(*args):
                raise Refusing.ConfigError("cfg: refused")
        self.ns["_FLEETKIT_HEAVY_BUDGET"][:] = [Refusing]
        with self.assertRaises(HbgConfigError) as caught:
            self.ns["validate_source_budgets"]({}, "cfg")
        self.assertEqual(str(caught.exception), "cfg: refused")


if __name__ == "__main__":
    unittest.main()
