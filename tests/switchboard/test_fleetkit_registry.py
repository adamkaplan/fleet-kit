"""fleetkit.switchboard.registry: the golden answers of the deleted legacy bodies (tests/switchboard/golden/registry_legacy.json), and the direct delegation of bin/registry.py (parsed with ast, never imported)."""
from __future__ import annotations

import ast
import io
import json
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import registry as rg_mine  # noqa: E402

RG_ROOT = Path(__file__).resolve().parents[2]
RG_FUNCS = ("covers", "endpoint_problem", "no_pane_to_judge", "route_for", "bell_of", "evidence_shows_absent")
RG_CONSTS = ("BELL_DEFAULT",)
RG_WRAP = ("_FLEETKIT_REGISTRY", "_fleetkit_registry") + RG_FUNCS
RG_GOLDEN = RG_ROOT / "tests" / "switchboard" / "golden" / "registry_legacy.json"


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
    ns = {"os": __import__("os"), "__file__": str(RG_ROOT / "bin" / "registry.py")}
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


def rg_golden():
    doc = json.loads(RG_GOLDEN.read_text())
    for case in doc["cases"]:
        for arg in case["args"]:
            if isinstance(arg, dict) and isinstance(arg.get("endpoint"), dict):
                spec = arg["endpoint"]
                arg["endpoint"] = spec["repeat"] * spec["times"]
    return doc


class RegistryParity(unittest.TestCase):
    def setUp(self):
        self.doc = rg_golden()

    def test_the_golden_fixture_has_cases_for_every_function(self):
        self.assertEqual({c["fn"] for c in self.doc["cases"]}, set(RG_FUNCS))

    def test_constants_equal_the_golden(self):
        self.assertEqual(self.doc["consts"]["BELL_DEFAULT"], rg_mine.BELL_DEFAULT)
        self.assertEqual(self.doc["consts"]["NO_PANE_KINDS"], list(rg_mine.NO_PANE_KINDS))

    def test_fleetkit_answers_equal_the_golden(self):
        for case in self.doc["cases"]:
            self.assertEqual(list(rg_outcome(getattr(rg_mine, case["fn"]), *case["args"])), case["out"], case)

    def test_a_credential_is_refused_and_no_secret_is_echoed(self):
        problem = rg_mine.endpoint_problem({"endpoint": "https://user:hunter2@host/"})
        self.assertIsNotNone(problem)
        self.assertNotIn("hunter2", problem)

    def test_no_io_or_clock_in_the_module(self):
        text = (RG_ROOT / "fleetkit" / "switchboard" / "registry.py").read_text()
        for bad in ("import os", "import subprocess", "import time", "open(", "import socket", "import json"):
            self.assertNotIn(bad, text)


class RegistryCutover(unittest.TestCase):
    def setUp(self):
        self.ns = rg_namespace(RG_CONSTS + RG_WRAP)

    def test_public_names_equal_the_golden(self):
        self.assertEqual(self.ns["_fleetkit_registry"]().__name__, "fleetkit.switchboard.registry")
        for case in rg_golden()["cases"]:
            self.assertEqual(list(rg_outcome(self.ns[case["fn"]], *case["args"])), case["out"], case)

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

    def test_a_fleetkit_failure_propagates_with_its_message(self):
        class Broken:
            @staticmethod
            def bell_of(agent):
                raise RuntimeError("boom")
        self.ns["_FLEETKIT_REGISTRY"][:] = [Broken]
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(RuntimeError) as ctx:
            self.ns["bell_of"]({"bell": True})
        self.assertEqual(str(ctx.exception), "boom")
        self.assertEqual(err.getvalue(), "")

    def test_a_missing_fleetkit_fails_loudly_naming_the_directory(self):
        saved = {k: v for k, v in sys.modules.items() if k == "fleetkit" or k.startswith("fleetkit.")}
        saved_path = list(sys.path)
        for k in saved:
            del sys.modules[k]
        sys.modules["fleetkit"] = None   # an import of fleetkit raises ImportError
        try:
            sys.path[:] = [x for x in sys.path if x != str(RG_ROOT)]
            self.ns["__file__"] = "/nonexistent/bin/registry.py"
            self.ns["_FLEETKIT_REGISTRY"][:] = []
            with self.assertRaises(ImportError) as ctx:
                self.ns["route_for"]({"pane": "%1"})
            self.assertIn("fleetkit/", str(ctx.exception))
        finally:
            sys.path[:] = saved_path
            del sys.modules["fleetkit"]
            sys.modules.update(saved)

    def test_the_real_part_has_no_legacy_bodies(self):
        text = (RG_ROOT / "bin" / "registry.py").read_text()
        self.assertNotIn("_legacy_", text)
        for name in RG_FUNCS:
            self.assertRegex(text, r"(?m)^def %s\(" % name)
        self.assertIn("fleetkit.switchboard.registry", text)


if __name__ == "__main__":
    unittest.main()
