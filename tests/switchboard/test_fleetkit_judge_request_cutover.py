"""bin/switchboard/judge_request.py: the six functions fk-t48 extracted delegate to fleetkit.switchboard.judge_request and fall back to their `_legacy_` bodies."""
from __future__ import annotations

import ast
import hashlib
import io
import json
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import judge_request as jrc_mine  # noqa: E402

JRC_ROOT = Path(__file__).resolve().parents[2]
JRC_PURE = ("policy_reply", "_what_text", "escalation_reason", "tightened_reason", "policy_verdict_key", "_valid_session_fleet")
JRC_WRAP = ("_FLEETKIT_JUDGE_REQUEST", "_fleetkit_judge_request", "_via_fleetkit_judge_request", "POLICY_FIRED_TEXT") + JRC_PURE \
    + tuple("_legacy_" + n for n in JRC_PURE)
JRC_REQUEST = {"tool": "shell", "arguments": "ls -la", "session": "ses_example1"}
JRC_COMBINED = {"fired": ["outside_intent"], "outcome": "deny"}
JRC_CONTEXT = {"issue": 2, "intent": "i", "done_when": "d", "authority": "a"}


def jrc_namespace():
    text = (JRC_ROOT / "bin" / "switchboard" / "judge_request.py").read_text()
    ns = {"hashlib": hashlib, "json": json, "PROG": "fleet-switchboard", "__file__": str(JRC_ROOT / "bin" / "fleet-switchboard")}
    for node in ast.parse(text).body:
        name = node.name if isinstance(node, ast.FunctionDef) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name == "_one_line":
            continue
        if name in JRC_WRAP:
            exec(compile(ast.get_source_segment(text, node), name, "exec"), ns)
    ns["_one_line"] = lambda value, limit=300: " ".join(str(value).split())[:limit]
    ns["_canonical"] = lambda value: json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return ns


def jrc_outcome(fn, *args):
    try:
        return ("ok", fn(*args))
    except Exception as exc:
        return ("raise", type(exc).__name__, str(exc))


class JrcBroken:
    """A fleetkit stand-in whose every function fails."""
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)

        def boom(*args):
            raise RuntimeError("planted")
        return boom


def jrc_calls(ns):
    return {"policy_reply": ("deny", "a  b", 1, 0, 5), "_what_text": (JRC_REQUEST,),
            "escalation_reason": ({"role": "orchestrator"}, 3, JRC_REQUEST), "tightened_reason": (JRC_COMBINED, None, 0, JRC_REQUEST),
            "policy_verdict_key": (JRC_REQUEST, "widget-api", JRC_CONTEXT, "worker"), "_valid_session_fleet": ({"fleet": {"name": "x"}},)}


class JrcDelegates(unittest.TestCase):
    def setUp(self):
        self.ns = jrc_namespace()
        self.ns["_FLEETKIT_JUDGE_REQUEST"][:] = []

    def test_every_function_has_a_wrapper_a_legacy_body_and_a_fleetkit_twin(self):
        for name in JRC_PURE:
            self.assertTrue(callable(self.ns[name]), name)
            self.assertTrue(callable(self.ns["_legacy_" + name]), name)
            self.assertTrue(hasattr(jrc_mine, name), name)

    def test_the_module_resolves_and_answers_like_legacy(self):
        self.assertIs(self.ns["_fleetkit_judge_request"](), sys.modules["fleetkit.switchboard.judge_request"])
        for name, args in jrc_calls(self.ns).items():
            self.assertEqual(jrc_outcome(self.ns[name], *args), jrc_outcome(self.ns["_legacy_" + name], *args), name)
            self.assertEqual(jrc_outcome(self.ns[name], *args), jrc_outcome(getattr(jrc_mine, name), *args), name)

    def test_every_wrapper_reaches_fleetkit(self):
        seen = []

        class Spy:
            def __getattr__(self, name):
                def call(*args):
                    seen.append(name)
                    return "spy"
                return call
        self.ns["_FLEETKIT_JUDGE_REQUEST"][:] = [Spy()]
        for name, args in jrc_calls(self.ns).items():
            self.assertEqual(self.ns[name](*args), "spy", name)
        self.assertEqual(sorted(seen), sorted(JRC_PURE))


class JrcFallsBack(unittest.TestCase):
    def setUp(self):
        self.ns = jrc_namespace()

    def test_absent_fleetkit_answers_from_legacy_silently(self):
        self.ns["_FLEETKIT_JUDGE_REQUEST"][:] = [None]
        err = io.StringIO()
        with redirect_stderr(err):
            got = self.ns["policy_reply"]("allow", "ok")
        self.assertEqual(got, self.ns["_legacy_policy_reply"]("allow", "ok"))
        self.assertEqual(err.getvalue(), "")

    def test_every_fleetkit_failure_is_said_once_per_name_and_legacy_answers(self):
        self.ns["_FLEETKIT_JUDGE_REQUEST"][:] = [JrcBroken()]
        err = io.StringIO()
        with redirect_stderr(err):
            for name, args in jrc_calls(self.ns).items():
                self.assertEqual(self.ns[name](*args), self.ns["_legacy_" + name](*args), name)
            self.ns["policy_reply"]("allow", "ok")
        self.assertEqual(err.getvalue().count("fleetkit policy_reply failed"), 1)
        for name in JRC_PURE:
            self.assertIn("fleetkit %s failed" % name, err.getvalue())

    def test_a_missing_fleetkit_function_falls_back(self):
        self.ns["_FLEETKIT_JUDGE_REQUEST"][:] = [type("Empty", (), {})]
        self.assertEqual(self.ns["_what_text"](JRC_REQUEST), "shell: ls -la")

    def test_a_bad_argument_raises_what_the_legacy_raises(self):
        self.ns["_FLEETKIT_JUDGE_REQUEST"][:] = [None]
        want = jrc_outcome(self.ns["_legacy_policy_verdict_key"], {}, "a", {}, "r")
        self.ns["_FLEETKIT_JUDGE_REQUEST"][:] = [JrcBroken()]
        with redirect_stderr(io.StringIO()):
            got = jrc_outcome(self.ns["policy_verdict_key"], {}, "a", {}, "r")
        self.assertEqual(got, want)
        self.assertEqual(got[0], "raise")

    def test_an_import_failure_other_than_absence_is_said(self):
        self.ns["_FLEETKIT_JUDGE_REQUEST"][:] = []
        import builtins
        real = builtins.__import__

        def refuse(name, *a, **k):
            if name.startswith("fleetkit.switchboard.judge_request"):
                raise ImportError("planted")
            return real(name, *a, **k)
        err = io.StringIO()
        builtins.__import__ = refuse
        try:
            with redirect_stderr(err):
                self.assertIsNone(self.ns["_fleetkit_judge_request"]())
        finally:
            builtins.__import__ = real
        self.assertIn("did not import", err.getvalue())


if __name__ == "__main__":
    unittest.main()
