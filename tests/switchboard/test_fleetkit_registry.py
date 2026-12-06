"""fleetkit.switchboard.registry: parity with bin/registry.py (parsed with ast, never imported), and the cutover wrappers."""
from __future__ import annotations

import ast
import io
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import registry as rg_mine  # noqa: E402

RG_ROOT = Path(__file__).resolve().parents[2]
RG_FUNCS = ("covers", "endpoint_problem", "no_pane_to_judge", "route_for", "bell_of", "evidence_shows_absent")
RG_CONSTS = ("BELL_DEFAULT", "NO_PANE_KINDS", "_SECRET_QUERY")
RG_WRAP = ("_FLEETKIT_REGISTRY", "_fleetkit_registry", "_via_fleetkit_registry") + RG_FUNCS + tuple("_legacy_" + n for n in RG_FUNCS)
RG_ROWS = (None, 5, [], {}, {"pane": "%1"}, {"pane": None, "endpoint": "host:80"}, {"endpoint": "host:80", "pane": ""}, {"kind": "cloud"},
           {"kind": "orchestrator", "pane": "%2"}, {"kind": "local", "pane": "%3", "endpoint": "h"}, {"bell": True}, {"bell": False}, {"bell": "yes"},
           {"bell": 1}, {"endpoint": "h", "pane": 0})
RG_ENDPOINTS = ("host:80", "https://host/path?x=1", "https://user:pw@host/", "host?token=abc", "host?KEY=1&a=b", "host?note=1", "", "   ", "x" * 2001, "x" * 2000,
                5, "http://[::1", "//h?Password=", "h?sig")
RG_EVIDENCE = (None, [], {}, {"pane_listed": None, "process_found": False}, {"pane_listed": False, "process_found": False},
               {"pane_listed": True, "process_found": False}, {"pane_listed": True, "process_found": None}, {"pane_listed": True, "process_found": 0})


def rg_pick(names):
    text = (RG_ROOT / "bin" / "registry.py").read_text()
    found = {}
    for node in ast.parse(text).body:
        name = node.name if isinstance(node, ast.FunctionDef) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name in names and name not in found:
            found[name] = ast.get_source_segment(text, node)
    return found


def rg_namespace(names):
    ns = {"urlsplit": urlsplit, "parse_qsl": parse_qsl, "os": __import__("os"), "__file__": str(RG_ROOT / "bin" / "registry.py")}
    sources = rg_pick(names)
    for name in names:
        assert name in sources, name
        exec(compile(sources[name], name, "exec"), ns)
    return ns


def rg_outcome(fn, *args):
    try:
        return ("ok", fn(*args))
    except Exception as exc:
        return ("raise", type(exc).__name__, str(exc))


class RegistryParity(unittest.TestCase):
    def setUp(self):
        self.ns = rg_namespace(RG_CONSTS + tuple("_legacy_" + n for n in RG_FUNCS))

    def test_constants_equal_the_legacy(self):
        for name in RG_CONSTS:
            self.assertEqual(self.ns[name], getattr(rg_mine, name), name)

    def test_row_readers_equal_legacy(self):
        for fn in ("no_pane_to_judge", "route_for", "bell_of"):
            for row in RG_ROWS:
                self.assertEqual(rg_outcome(self.ns["_legacy_" + fn], row), rg_outcome(getattr(rg_mine, fn), row), (fn, row))

    def test_covers_equals_legacy(self):
        entries = (None, {}, {"session": None}, {"session": "ses_example1"}, {"session": "ses_example2"}, "x")
        for entry in entries:
            for session in (None, "ses_example1", "ses_example2", 3):
                self.assertEqual(rg_outcome(self.ns["_legacy_covers"], entry, session), rg_outcome(rg_mine.covers, entry, session), (entry, session))

    def test_endpoint_problem_equals_legacy(self):
        for endpoint in RG_ENDPOINTS:
            for pane in (None, "%1"):
                for fields in ({"endpoint": endpoint, "pane": pane}, {"endpoint": endpoint}):
                    self.assertEqual(rg_outcome(self.ns["_legacy_endpoint_problem"], fields), rg_outcome(rg_mine.endpoint_problem, fields), fields)
        for fields in (None, [], {}, {"endpoint": None}):
            self.assertEqual(rg_outcome(self.ns["_legacy_endpoint_problem"], fields), rg_outcome(rg_mine.endpoint_problem, fields))

    def test_a_credential_is_refused_and_no_secret_is_echoed(self):
        problem = rg_mine.endpoint_problem({"endpoint": "https://user:hunter2@host/"})
        self.assertIsNotNone(problem)
        self.assertNotIn("hunter2", problem)

    def test_evidence_equals_legacy(self):
        for evidence in RG_EVIDENCE:
            self.assertEqual(rg_outcome(self.ns["_legacy_evidence_shows_absent"], evidence), rg_outcome(rg_mine.evidence_shows_absent, evidence), evidence)

    def test_no_io_or_clock_in_the_module(self):
        text = (RG_ROOT / "fleetkit" / "switchboard" / "registry.py").read_text()
        for bad in ("import os", "import subprocess", "import time", "open(", "import socket", "import json"):
            self.assertNotIn(bad, text)


class RegistryCutover(unittest.TestCase):
    def setUp(self):
        self.ns = rg_namespace(RG_CONSTS + RG_WRAP)

    def test_delegates_and_equals_legacy_when_fleetkit_imports(self):
        self.assertEqual(self.ns["_fleetkit_registry"]().__name__, "fleetkit.switchboard.registry")
        for row in RG_ROWS:
            for fn in ("no_pane_to_judge", "route_for", "bell_of"):
                self.assertEqual(rg_outcome(self.ns["_legacy_" + fn], row), rg_outcome(self.ns[fn], row), (fn, row))
        for evidence in RG_EVIDENCE:
            self.assertEqual(rg_outcome(self.ns["_legacy_evidence_shows_absent"], evidence), rg_outcome(self.ns["evidence_shows_absent"], evidence))
        for endpoint in RG_ENDPOINTS:
            self.assertEqual(rg_outcome(self.ns["_legacy_endpoint_problem"], {"endpoint": endpoint}), rg_outcome(self.ns["endpoint_problem"], {"endpoint": endpoint}))
        self.assertTrue(self.ns["covers"]({"session": "s"}, "s"))

    def test_the_wrapper_calls_fleetkit(self):
        seen = []

        class Fake:
            @staticmethod
            def route_for(row):
                seen.append(row)
                return "from fleetkit"
        self.ns["_FLEETKIT_REGISTRY"][:] = [Fake]
        self.assertEqual(self.ns["route_for"]({"pane": "%1"}), "from fleetkit")
        self.assertEqual(seen, [{"pane": "%1"}])

    def test_absent_fleetkit_answers_from_legacy_silently(self):
        self.ns["_FLEETKIT_REGISTRY"][:] = [None]
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(self.ns["route_for"]({"pane": "%1"}), {"via": "pane", "to": "%1"})
            self.assertTrue(self.ns["no_pane_to_judge"]({"kind": "cloud"}))
        self.assertEqual(err.getvalue(), "")

    def test_a_fleetkit_failure_is_said_once_and_legacy_answers(self):
        class Broken:
            @staticmethod
            def bell_of(agent):
                raise RuntimeError("boom")
        self.ns["_FLEETKIT_REGISTRY"][:] = [Broken]
        err = io.StringIO()
        with redirect_stderr(err):
            for _ in range(3):
                self.assertIs(self.ns["bell_of"]({"bell": True}), True)
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("bell_of failed", lines[0])
        self.assertIn("boom", lines[0])

    def test_a_non_dict_agent_answers_the_default_in_both_bodies(self):
        err = io.StringIO()
        with redirect_stderr(err):
            got = rg_outcome(self.ns["bell_of"], 5)   # not a dict: both answer the default, no failure
        self.assertEqual(got, ("ok", False))
        self.assertEqual(err.getvalue(), "")

    def test_the_real_part_keeps_the_legacy_bodies_and_the_wrappers(self):
        text = (RG_ROOT / "bin" / "registry.py").read_text()
        for name in RG_FUNCS:
            self.assertRegex(text, r"(?m)^def _legacy_%s\(" % name)
            self.assertRegex(text, r"(?m)^def %s\(" % name)
        self.assertIn("fleetkit.switchboard.registry", text)


if __name__ == "__main__":
    unittest.main()
