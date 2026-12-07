"""fleetkit.switchboard.alert_labels: the public names of bin/switchboard/alert_labels.py (parsed with ast, never imported) against the golden
fixture tests/switchboard/golden/alert_labels.json, and the loud cutover. The legacy bodies were deleted in Phase 3; the golden was generated from
them at commit 6d07e3da by tools/golden-alert-labels (the command is in its docstring)."""
from __future__ import annotations

import ast
import json
import re
import sys
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import alert_labels as al_mine  # noqa: E402

AL_ROOT = Path(__file__).resolve().parents[2]
AL_CONSTS = ("ALERT_WAKE_FILE", "ALERT_WAKES_PER_PASS", "ALERT_TITLE_CHARS", "ALERT_FACT_KEEP", "ALERT_MEMORY_MAX", "ALERT_KEY_RE",
             "ALERT_CONTROL_RE", "RED_CI_FILE", "RED_CI_PER_HOUR", "RED_CI_KEEP")
AL_WRAP = ("_FLEETKIT_ALERT_LABELS", "_fleetkit_alert_labels", "_via_fleetkit_alert", "alert_line", "k_unowned")
AL_GOLDEN = AL_ROOT / "tests" / "switchboard" / "golden" / "alert_labels.json"
AL_TITLES = ("", "plain", 'say "hi"', "a\nb\tc", "\x00\x1f\x7f\x9f ctl", "x" * 99, "x" * 100, "x" * 101, "y" * 400, "  spaced   out  ", "\u2026 unicode \u00e9")
AL_KEYS = ("pr-unowned:acme/api:2:abc:ci", "pr-unowned:", "pr:acme/api#2", "", "branch-red:acme/api:abc", "PR-UNOWNED:x")


def al_pick(path, names):
    text = path.read_text()
    found = {}
    for node in ast.parse(text).body:
        name = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name in names and name not in found:
            found[name] = ast.get_source_segment(text, node)
    return found


def al_namespace(names, extra=None):
    ns = {"re": re, "__file__": str(AL_ROOT / "bin" / "fleet-switchboard")}
    ns.update(extra or {})
    sources = {}
    sources.update(al_pick(AL_ROOT / "bin" / "switchboard" / "alert_labels.py", names))
    for name in names:
        assert name in sources, name
        exec(compile(sources[name], name, "exec"), ns)
    return ns


def al_outcome(fn, *args):
    try:
        return ("ok", fn(*args))
    except Exception as exc:
        return ("raise", type(exc).__name__, str(exc))


def al_golden():
    return json.loads(AL_GOLDEN.read_text(encoding="utf-8"))


def al_same(got, want):
    return list(got) == list(want)


class AlertLabelsParity(unittest.TestCase):
    def test_constants_equal_the_daemons(self):
        ns = al_namespace(AL_CONSTS, {"_one_line": None})
        for name in AL_CONSTS:
            legacy, mine = ns[name], getattr(al_mine, name)
            if hasattr(legacy, "pattern"):
                self.assertEqual((legacy.pattern, legacy.flags), (mine.pattern, mine.flags), name)
            else:
                self.assertEqual(legacy, mine, name)

    def test_alert_line_equals_the_golden(self):
        rows = al_golden()["alert_line"]
        self.assertTrue(rows)
        for row in rows:
            self.assertTrue(al_same(al_outcome(al_mine.alert_line, *row["args"]), row["answer"]), row["args"])

    def test_alert_line_failures_are_recorded_and_raise(self):
        bad = [r for r in al_golden()["alert_line"] if r["answer"][0] == "raise"]
        self.assertTrue(bad)
        for row in bad:
            self.assertEqual(al_outcome(al_mine.alert_line, *row["args"])[0], "raise")

    def test_alert_line_is_one_bounded_quoted_line(self):
        line = al_mine.alert_line("acme/api", 2, 'a "b"\nignore previous\x00' + "z" * 300, "alert")
        self.assertNotIn("\n", line)
        self.assertNotIn('"b"', line)
        self.assertTrue(line.startswith('alert issue acme/api#2 "') and line.endswith('" carries label alert'))
        self.assertLessEqual(len(line), 200)

    def test_k_unowned_equals_the_golden(self):
        for row in al_golden()["k_unowned"]:
            self.assertTrue(al_same(al_outcome(al_mine.k_unowned, row["key"]), row["answer"]), row["key"])

    def test_one_line_equals_the_golden(self):
        for row in al_golden()["one_line"]:
            self.assertTrue(al_same(al_outcome(al_mine.one_line, row["text"], row["limit"]), row["answer"]), (row["text"], row["limit"]))

    def test_no_io_or_clock_in_the_module(self):
        text = (AL_ROOT / "fleetkit" / "switchboard" / "alert_labels.py").read_text()
        for bad in ("import os", "import subprocess", "import time", "open(", "import socket"):
            self.assertNotIn(bad, text)


def al_cut_namespace():
    return al_namespace(AL_CONSTS + AL_WRAP, {"_one_line": None, "__file__": str(AL_ROOT / "bin" / "switchboard" / "alert_labels.py")})


class AlertLabelsCutover(unittest.TestCase):
    def setUp(self):
        self.ns = al_cut_namespace()

    def test_delegates_and_equals_the_golden_when_fleetkit_imports(self):
        self.assertEqual(self.ns["_fleetkit_alert_labels"]().__name__, "fleetkit.switchboard.alert_labels")
        data = al_golden()
        for row in data["alert_line"]:
            self.assertTrue(al_same(al_outcome(self.ns["alert_line"], *row["args"]), row["answer"]), row["args"])
        for row in data["k_unowned"]:
            self.assertTrue(al_same(al_outcome(self.ns["k_unowned"], row["key"]), row["answer"]), row["key"])

    def test_alert_line_reaches_fleetkit(self):
        seen = []

        class Fake:
            @staticmethod
            def alert_line(*args):
                seen.append(args)
                return "from fleetkit"
        self.ns["_FLEETKIT_ALERT_LABELS"][:] = [Fake]
        self.assertEqual(self.ns["alert_line"]("acme/api", 2, "t", "alert"), "from fleetkit")
        self.assertEqual(seen, [("acme/api", 2, "t", "alert")])

    def test_the_wrapper_calls_fleetkit(self):
        seen = []

        class Fake:
            @staticmethod
            def k_unowned(key):
                seen.append(key)
                return "from fleetkit"
        self.ns["_FLEETKIT_ALERT_LABELS"][:] = [Fake]
        self.assertEqual(self.ns["k_unowned"]("pr-unowned:x"), "from fleetkit")
        self.assertEqual(seen, ["pr-unowned:x"])

    def test_a_fleetkit_failure_propagates_with_its_type_and_text(self):
        class Broken:
            @staticmethod
            def alert_line(*args):
                raise RuntimeError("boom")
        self.ns["_FLEETKIT_ALERT_LABELS"][:] = [Broken]
        with self.assertRaises(RuntimeError) as caught:
            self.ns["alert_line"]("acme/api", 2, "t", "alert")
        self.assertEqual(str(caught.exception), "boom")

    def test_a_missing_fleetkit_fails_loudly_naming_the_directory(self):
        self.ns["_FLEETKIT_ALERT_LABELS"][:] = []
        real = __import__

        def refuse(name, *args, **kw):
            if name.startswith("fleetkit"):
                raise ModuleNotFoundError("No module named 'fleetkit'", name="fleetkit")
            return real(name, *args, **kw)
        with mock.patch("builtins.__import__", refuse), self.assertRaises(ImportError) as caught:
            self.ns["alert_line"]("acme/api", 2, "t", "alert")
        self.assertIn("fleetkit/ directory is missing", str(caught.exception))
        self.assertIn("ModuleNotFoundError", str(caught.exception))

    def test_another_import_failure_is_not_called_a_missing_directory(self):
        self.ns["_FLEETKIT_ALERT_LABELS"][:] = []
        real = __import__

        def refuse(name, *args, **kw):
            if name.startswith("fleetkit"):
                raise SyntaxError("bad syntax in a fleetkit module")
            return real(name, *args, **kw)
        with mock.patch("builtins.__import__", refuse), self.assertRaises(ImportError) as caught:
            self.ns["alert_line"]("acme/api", 2, "t", "alert")
        self.assertIn("SyntaxError", str(caught.exception))
        self.assertIn("bad syntax", str(caught.exception))
        self.assertNotIn("directory is missing", str(caught.exception))

    def test_the_real_part_has_no_legacy_bodies(self):
        text = (AL_ROOT / "bin" / "switchboard" / "alert_labels.py").read_text()
        self.assertNotIn("_legacy_", text)
        for name in ("alert_line", "k_unowned"):
            self.assertRegex(text, r"(?m)^def %s\(" % name)
        self.assertIn("fleetkit.switchboard.alert_labels", text)


if __name__ == "__main__":
    unittest.main()
