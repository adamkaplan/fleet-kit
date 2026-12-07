"""bin/switchboard/judge_request.py: the six functions delegate directly to fleetkit.switchboard.judge_request (the `_legacy_` bodies are deleted).

The answers are pinned against tests/switchboard/golden/judge_request.json (recipe in test_fleetkit_judge_request.py)."""
from __future__ import annotations

import ast
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

JRC_ROOT = Path(__file__).resolve().parents[2]
JRC_PURE = ("policy_reply", "_what_text", "escalation_reason", "tightened_reason", "policy_verdict_key", "_valid_session_fleet")
JRC_WRAP = ("_FLEETKIT_JUDGE_REQUEST", "_fleetkit_judge_request") + JRC_PURE
JRC_GOLDEN = json.loads((JRC_ROOT / "tests" / "switchboard" / "golden" / "judge_request.json").read_text())


def jrc_namespace():
    text = (JRC_ROOT / "bin" / "switchboard" / "judge_request.py").read_text()
    ns = {"__file__": str(JRC_ROOT / "bin" / "fleet-switchboard")}
    for node in ast.parse(text).body:
        name = node.name if isinstance(node, ast.FunctionDef) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name in JRC_WRAP:
            exec(compile(ast.get_source_segment(text, node), name, "exec"), ns)
    return ns


def jrc_outcome(fn, *args):
    try:
        return ["ok", fn(*args)]
    except Exception as exc:
        return ["raise", type(exc).__name__, str(exc)]


class JrcDelegates(unittest.TestCase):
    def setUp(self):
        self.ns = jrc_namespace()
        self.ns["_FLEETKIT_JUDGE_REQUEST"][:] = []

    def test_no_legacy_body_is_left(self):
        self.assertNotIn("_legacy_", (JRC_ROOT / "bin" / "switchboard" / "judge_request.py").read_text().replace("_legacy_authority", ""))

    def test_the_module_resolves_and_answers_the_golden_cases(self):
        self.assertIs(self.ns["_fleetkit_judge_request"](), sys.modules["fleetkit.switchboard.judge_request"])
        for name, args, want in JRC_GOLDEN["cases"]:
            self.assertEqual(jrc_outcome(self.ns[name], *args), want, (name, args))

    def test_every_wrapper_reaches_fleetkit(self):
        seen = []

        class Spy:
            def __getattr__(self, name):
                def call(*args):
                    seen.append(name)
                    return "spy"
                return call
        self.ns["_FLEETKIT_JUDGE_REQUEST"][:] = [Spy()]
        calls = {name: args for name, args, _want in reversed(JRC_GOLDEN["cases"])}
        for name in JRC_PURE:
            self.assertEqual(self.ns[name](*calls[name]), "spy", name)
        self.assertEqual(sorted(seen), sorted(JRC_PURE))

    def test_a_call_time_failure_propagates_unchanged(self):
        class Broken:
            def policy_verdict_key(self, *args):
                raise RuntimeError("planted")
        self.ns["_FLEETKIT_JUDGE_REQUEST"][:] = [Broken()]
        with self.assertRaises(RuntimeError) as got:
            self.ns["policy_verdict_key"]({}, "a", {}, "r")
        self.assertEqual(str(got.exception), "planted")


class JrcFailsLoudly(unittest.TestCase):
    def refuse(self, error):
        import builtins
        real = builtins.__import__

        def fake(name, *a, **k):
            if name.startswith("fleetkit.switchboard.judge_request"):
                raise error
            return real(name, *a, **k)
        builtins.__import__ = fake
        self.addCleanup(setattr, builtins, "__import__", real)

    def test_a_missing_fleetkit_package_names_the_directory(self):
        ns = jrc_namespace()
        self.refuse(ModuleNotFoundError("No module named 'fleetkit'", name="fleetkit"))
        with self.assertRaises(ImportError) as got:
            ns["policy_reply"]("allow", "ok")
        self.assertIn("fleetkit/ directory missing", str(got.exception))
        self.assertIn("No module named 'fleetkit'", str(got.exception))

    def test_another_import_failure_is_not_called_a_missing_directory(self):
        ns = jrc_namespace()
        self.refuse(SyntaxError("planted syntax"))
        with self.assertRaises(ImportError) as got:
            ns["_what_text"]({})
        self.assertNotIn("directory missing", str(got.exception))
        self.assertIn("SyntaxError", str(got.exception))
        self.assertIn("planted syntax", str(got.exception))


if __name__ == "__main__":
    unittest.main()
