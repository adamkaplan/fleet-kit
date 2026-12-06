"""fleetkit.switchboard.judge_request: parity with bin/switchboard/judge_request.py (parsed with ast, never imported)."""
from __future__ import annotations

import ast
import hashlib
import itertools
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import judge_request as jr_mine  # noqa: E402

JR_ROOT = Path(__file__).resolve().parents[2]
JR_NAMES = ("policy_reply", "_what_text", "escalation_reason", "tightened_reason", "policy_verdict_key",
            "_valid_session_fleet", "POLICY_FIRED_TEXT")


def jr_pick(path, ns, names):
    text = path.read_text()
    seen = set()
    for node in ast.parse(text).body:
        name = node.name if isinstance(node, ast.FunctionDef) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name in names and name not in seen:
            seen.add(name)
            exec(compile(ast.get_source_segment(text, node), name, "exec"), ns)
    assert seen == set(names), set(names) - seen


def jr_real():
    """The real bodies, with the real `one_line` (decision_core) and `_canonical` (jev), all by ast."""
    ns = {"hashlib": hashlib, "json": json, "PROG": "fleet-switchboard"}
    jr_pick(JR_ROOT / "bin" / "decision_core.py", ns, ("one_line",))
    jr_pick(JR_ROOT / "bin" / "switchboard" / "jev.py", ns, ("_canonical",))
    ns["_one_line"] = ns["one_line"]
    jr_pick(JR_ROOT / "bin" / "switchboard" / "judge_request.py", ns, ("POLICY_FIRED_TEXT",) + tuple("_legacy_" + n for n in JR_NAMES[:-1]))
    for name in JR_NAMES[:-1]:   # the public names are cut-over wrappers (fk-t79): the legacy bodies are what is compared
        ns[name] = ns["_legacy_" + name]
    return ns


def jr_outcome(fn, *args):
    try:
        return ("ok", fn(*args))
    except Exception as exc:
        return ("raise", type(exc).__name__, str(exc))


_JR_ARGS = ["", "ls -la", "  spaced \n out  ", "x" * 150, "x" * 700, None, 5]
_JR_REQUESTS = [{"tool": t, "arguments": a, "session": "ses_example1"}
                for t in ("shell", "edit", "other") for a in _JR_ARGS]
_JR_COMBINED = [{"fired": f, "outcome": o}
                for f in ([], ["outside_intent"], ["hard_to_reverse"], ["outside_intent", "speaks_for_you"], ["bogus"])
                for o in ("allow", "ask", "deny", "hard-deny")]


class TestFleetkitJudgeRequestParity(unittest.TestCase):
    def setUp(self):
        self.real = jr_real()

    def test_replies_match(self):
        for o, r, j, c, l in itertools.product(("allow", "deny"), ["", "a  b", "y" * 900, None],
                                               (0, 1, "", "x"), (0, 1), (0, 3, 7.9, "12")):
            self.assertEqual(jr_outcome(self.real["policy_reply"], o, r, j, c, l),
                             jr_outcome(jr_mine.policy_reply, o, r, j, c, l))

    def test_reasons_match(self):
        for req, fleet, ask in itertools.product(_JR_REQUESTS, (None, {}, {"role": "orchestrator"}, {"role": "x"}),
                                                 (0, None, 7)):
            self.assertEqual(jr_outcome(self.real["_what_text"], req), jr_outcome(jr_mine._what_text, req))
            self.assertEqual(jr_outcome(self.real["escalation_reason"], fleet, ask, req),
                             jr_outcome(jr_mine.escalation_reason, fleet, ask, req))
            for comb in _JR_COMBINED:
                self.assertEqual(jr_outcome(self.real["tightened_reason"], comb, fleet, ask, req),
                                 jr_outcome(jr_mine.tightened_reason, comb, fleet, ask, req))

    def test_failure_modes_match(self):
        for bad in ({}, {"tool": "shell"}, {"arguments": "x"}):
            self.assertEqual(jr_outcome(self.real["_what_text"], bad), jr_outcome(jr_mine._what_text, bad))
        self.assertEqual(jr_outcome(self.real["tightened_reason"], {}, None, 0, {}),
                         jr_outcome(jr_mine.tightened_reason, {}, None, 0, {}))
        self.assertEqual(jr_outcome(self.real["policy_reply"], "allow", "r", 0, 0, "bad"),
                         jr_outcome(jr_mine.policy_reply, "allow", "r", 0, 0, "bad"))
        self.assertEqual(jr_outcome(self.real["policy_verdict_key"], {}, "a", {}, "r"),
                         jr_outcome(jr_mine.policy_verdict_key, {}, "a", {}, "r"))

    def test_verdict_keys_match_and_depend_on_every_part(self):
        ctx = {"issue": 3, "intent": "i", "done_when": "d", "authority": "a"}
        for req in _JR_REQUESTS:
            for name, role in itertools.product(("w", "é"), ("worker", None)):
                self.assertEqual(self.real["policy_verdict_key"](req, name, ctx, role),
                                 jr_mine.policy_verdict_key(req, name, ctx, role))
        base = jr_mine.policy_verdict_key(_JR_REQUESTS[1], "w", ctx, "worker")
        self.assertNotEqual(base, jr_mine.policy_verdict_key(_JR_REQUESTS[1], "w", dict(ctx, intent="j"), "worker"))
        self.assertNotEqual(base, jr_mine.policy_verdict_key(_JR_REQUESTS[1], "v", ctx, "worker"))

    def test_session_fleet_matches(self):
        for value in (None, [], {}, {"fleet": None}, {"fleet": {}}, {"fleet": {"name": 3}}, {"fleet": {"name": "n"}}, "x"):
            self.assertEqual(self.real["_valid_session_fleet"](value), jr_mine._valid_session_fleet(value))

    def test_the_local_helpers_match_the_real_ones(self):
        real = self.real
        for text in ("", None, "a  b\n c", "x" * 99, "x" * 100, "x" * 101, "é" * 700):
            for limit in (1, 2, 100, 600):
                self.assertEqual(real["_one_line"](text, limit), jr_mine._one_line(text, limit))
        self.assertEqual(real["_one_line"]("x" * 500), jr_mine._one_line("x" * 500))
        for value in ({}, {"b": 1, "a": [1, "é"]}, [1, None], "s"):
            self.assertEqual(real["_canonical"](value), jr_mine._canonical(value))

    def test_the_constant_matches(self):
        self.assertEqual(self.real["POLICY_FIRED_TEXT"], jr_mine.POLICY_FIRED_TEXT)


class TestFleetkitJudgeRequestHygiene(unittest.TestCase):
    def test_imports_are_the_stdlib_only(self):
        text = (JR_ROOT / "fleetkit" / "switchboard" / "judge_request.py").read_text()
        for node in ast.walk(ast.parse(text)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module] if isinstance(node, ast.ImportFrom) else []
            for name in names:
                self.assertIn(name.split(".")[0], {"__future__", "hashlib", "json"}, name)

    def test_no_environment_logging_or_clock(self):
        text = (JR_ROOT / "fleetkit" / "switchboard" / "judge_request.py").read_text()
        for word in ("environ", "logging", "subprocess", "open(", "time.time", "datetime.now"):
            self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
