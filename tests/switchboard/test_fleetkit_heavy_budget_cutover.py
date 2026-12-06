"""Cutover of bin/switchboard/heavy_budget.py to fleetkit.switchboard.heavy_budget (fk-t86): the wrappers, the legacy fallback, the real lookup."""
from __future__ import annotations

import ast
import io
import os
import re
import subprocess
import sys
import unittest
from contextlib import redirect_stderr
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

HBG_ROOT = Path(__file__).resolve().parents[2]
HBG_PART = HBG_ROOT / "bin" / "switchboard" / "heavy_budget.py"
HBG_FUNCS = ("validate_source_budgets", "source_budget_seconds", "coder_finished", "_cloud_boss", "_cloud_when", "cloud_record_live")


class HbgConfigError(Exception):
    """Stands in for the daemon's own ConfigError (not a ValueError)."""


class HbgObs:
    def __init__(self, name, session_id=None):
        self.name, self.session_id = name, session_id


class HbgBroken:
    """A fleetkit stand-in whose every function raises a non-daemon error."""
    def __getattr__(self, name):
        def boom(*args, **kwargs):
            raise RuntimeError("boom")
        return boom


def hbg_namespace():
    """The part's top-level assignments and functions (the daemon's names it reads are given), executed once."""
    text = HBG_PART.read_text()
    ns = {"ConfigError": HbgConfigError, "datetime": datetime, "timezone": timezone, "__file__": str(HBG_ROOT / "bin" / "fleet-switchboard")}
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


class HbgDelegates(unittest.TestCase):
    def setUp(self):
        self.ns = hbg_namespace()

    def test_the_real_module_is_used_and_agrees_with_legacy(self):
        self.assertEqual(self.ns["_fleetkit_heavy_budget"]().__name__, "fleetkit.switchboard.heavy_budget")
        now = 1800000000
        record = {"hard_deadline": hbg_stamp(now + 100), "last_report_at": hbg_stamp(now - 10)}
        stale = {"hard_deadline": hbg_stamp(now + 100), "last_report_at": hbg_stamp(now - 7200)}
        for rec in (record, stale, {}, {"retired": True}):
            for last in ({}, {"w": {"state": "done"}}):
                self.assertEqual(self.ns["cloud_record_live"](rec, "w", {}, last, now), self.ns["_legacy_cloud_record_live"](rec, "w", {}, last, now))
        self.assertTrue(self.ns["cloud_record_live"](record, "w", {}, {}, now))
        self.assertFalse(self.ns["cloud_record_live"](stale, "w", {}, {}, now))
        for value in ("main\x1b", "x" * 200, None, 5, " a "):
            self.assertEqual(self.ns["_cloud_boss"](value), self.ns["_legacy_cloud_boss"](value))
        for text in ("2030-01-01T00:00:00Z", "nope", None):
            self.assertEqual(self.ns["_cloud_when"](text), self.ns["_legacy_cloud_when"](text))
        obs = HbgObs("c1", "s1")
        for retired in ({}, {"c1": {"session": "s1"}}, {"c1": {"session": "other"}}):
            for last in ({}, {"c1": {"state": "failed"}}, {"c1": {"state": "working"}}):
                self.assertEqual(self.ns["coder_finished"](obs, retired, last), self.ns["_legacy_coder_finished"](obs, retired, last))
        for cfg in (None, {}, {"source_budgets": {"charters": 0}}):
            self.assertEqual(self.ns["source_budget_seconds"](cfg, "charters"), self.ns["_legacy_source_budget_seconds"](cfg, "charters"))

    def test_a_refusal_keeps_the_daemons_error_and_message(self):
        for bad in ({"source_budgets": 5}, {"source_budgets": {"nope": 1}}, {"source_budgets": {"charters": -1}}, {"source_budgets": {"charters": True}}):
            with self.assertRaises(HbgConfigError) as mine:
                self.ns["validate_source_budgets"](bad, "cfg")
            with self.assertRaises(HbgConfigError) as old:
                self.ns["_legacy_validate_source_budgets"](bad, "cfg")
            self.assertEqual(str(mine.exception), str(old.exception))
        self.assertIsNone(self.ns["validate_source_budgets"]({}, "cfg"))

    def test_the_part_keeps_each_legacy_body_and_wrapper_once(self):
        text = HBG_PART.read_text()
        for name in HBG_FUNCS:
            legacy = "_legacy" + name if name.startswith("_") else "_legacy_" + name
            self.assertEqual(len(re.findall(r"(?m)^def %s\(" % re.escape(name), text)), 1, name)
            self.assertEqual(len(re.findall(r"(?m)^def %s\(" % re.escape(legacy), text)), 1, legacy)

    def test_the_real_lookup_finds_fleetkit_with_only_the_bin_dir_on_the_path(self):
        code = ("import sys, os.path, importlib.util; sys.path[:] = [%r] + %r; ns = {'__file__': %r}; exec(compile(open(%r).read(), 'part', 'exec'), ns); "
                "m = ns['_fleetkit_heavy_budget'](); print(getattr(m, '__name__', None))" % (str(HBG_ROOT / "bin"), hbg_stdlib(), str(HBG_PART), str(HBG_PART)))
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd="/", timeout=60)
        self.assertEqual(done.stdout.strip(), "fleetkit.switchboard.heavy_budget", done.stderr)


class HbgFallsBack(unittest.TestCase):
    def setUp(self):
        self.ns = hbg_namespace()

    def test_absent_fleetkit_answers_from_legacy_silently(self):
        self.ns["_FLEETKIT_HEAVY_BUDGET"][:] = [None]
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(self.ns["source_budget_seconds"]({}, "catch_up"), 90)
            with self.assertRaises(HbgConfigError):
                self.ns["validate_source_budgets"]({"source_budgets": 1}, "cfg")
        self.assertEqual(err.getvalue(), "")

    def test_a_failure_is_said_once_and_legacy_answers(self):
        self.ns["_FLEETKIT_HEAVY_BUDGET"][:] = [HbgBroken()]
        err = io.StringIO()
        with redirect_stderr(err):
            for _ in range(3):
                self.assertEqual(self.ns["source_budget_seconds"]({}, "charters"), 15)
                self.assertEqual(self.ns["_cloud_boss"]("lane"), "lane")
                self.assertIsNone(self.ns["validate_source_budgets"]({}, "cfg"))
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertTrue(any("source_budget_seconds failed" in ln and "boom" in ln for ln in lines))

    def test_a_bad_argument_fails_with_the_legacy_error_and_no_note(self):
        self.ns["_FLEETKIT_HEAVY_BUDGET"][:] = [HbgBroken()]
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(HbgConfigError):
            self.ns["validate_source_budgets"]({"source_budgets": {"x": 1}}, "cfg")
        self.assertEqual(err.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
