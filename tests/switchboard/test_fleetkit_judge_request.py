"""fleetkit.switchboard.judge_request against the golden answers of the deleted `_legacy_` bodies of bin/switchboard/judge_request.py.

tests/switchboard/golden/judge_request.json was recorded from those bodies at commit 6d07e3da (the parent of the p3-delete-judge-request change)
with `python3 tools/golden-judge-request > tests/switchboard/golden/judge_request.json`; the script reads the bodies by ast, so it only runs at a
commit before they were deleted."""
from __future__ import annotations

import ast
import hashlib
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import judge_request as jr_mine  # noqa: E402

JR_ROOT = Path(__file__).resolve().parents[2]
JR_GOLDEN = json.loads((JR_ROOT / "tests" / "switchboard" / "golden" / "judge_request.json").read_text())


def jr_pick(path, ns, names):
    text = path.read_text()
    seen = set()
    for node in ast.parse(text).body:
        name = node.name if isinstance(node, ast.FunctionDef) else None
        if name in names and name not in seen:
            seen.add(name)
            exec(compile(ast.get_source_segment(text, node), name, "exec"), ns)
    assert seen == set(names), set(names) - seen


def jr_real():
    """The real `one_line` (decision_core) and `_canonical` (jev), by ast."""
    ns = {"hashlib": hashlib, "json": json}
    jr_pick(JR_ROOT / "bin" / "decision_core.py", ns, ("one_line",))
    jr_pick(JR_ROOT / "bin" / "switchboard" / "jev.py", ns, ("_canonical",))
    ns["_one_line"] = ns["one_line"]
    return ns


def jr_outcome(fn, *args):
    try:
        return ["ok", fn(*args)]
    except Exception as exc:
        return ["raise", type(exc).__name__, str(exc)]


class TestFleetkitJudgeRequestParity(unittest.TestCase):
    def test_every_golden_case_is_answered_the_same(self):
        self.assertGreater(len(JR_GOLDEN["cases"]), 100)
        for name, args, want in JR_GOLDEN["cases"]:
            self.assertEqual(jr_outcome(getattr(jr_mine, name), *args), want, (name, args))

    def test_every_function_has_golden_cases(self):
        seen = {name for name, _args, _want in JR_GOLDEN["cases"]}
        self.assertEqual(seen, {"policy_reply", "_what_text", "escalation_reason", "tightened_reason", "policy_verdict_key",
                                "_valid_session_fleet"})

    def test_failure_modes_are_recorded(self):
        raised = {name for name, _args, want in JR_GOLDEN["cases"] if want[0] == "raise"}
        self.assertTrue({"_what_text", "policy_reply", "policy_verdict_key"} <= raised, raised)

    def test_verdict_keys_depend_on_every_part(self):
        req = {"tool": "edit", "arguments": "a", "session": "ses_example1"}
        ctx = {"issue": 3, "intent": "i", "done_when": "d", "authority": "a"}
        base = jr_mine.policy_verdict_key(req, "w", ctx, "worker")
        self.assertNotEqual(base, jr_mine.policy_verdict_key(req, "w", dict(ctx, intent="j"), "worker"))
        self.assertNotEqual(base, jr_mine.policy_verdict_key(req, "v", ctx, "worker"))

    def test_the_local_helpers_match_the_real_ones(self):
        real = jr_real()
        for text in ("", None, "a  b\n c", "x" * 99, "x" * 100, "x" * 101, "é" * 700):
            for limit in (1, 2, 100, 600):
                self.assertEqual(real["_one_line"](text, limit), jr_mine._one_line(text, limit))
        self.assertEqual(real["_one_line"]("x" * 500), jr_mine._one_line("x" * 500))
        for value in ({}, {"b": 1, "a": [1, "é"]}, [1, None], "s"):
            self.assertEqual(real["_canonical"](value), jr_mine._canonical(value))

    def test_the_constant_matches(self):
        self.assertEqual(JR_GOLDEN["fired_text"], jr_mine.POLICY_FIRED_TEXT)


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
