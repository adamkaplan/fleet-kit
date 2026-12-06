"""fleetkit.floor.records: parity with bin/health_records.py (parsed with ast, never imported), and the cutover wrappers."""
from __future__ import annotations

import ast
import io
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.floor import records as hrx_mine  # noqa: E402

HRX_ROOT = Path(__file__).resolve().parents[2]
HRX_SRC = HRX_ROOT / "bin" / "health_records.py"
HRX_CONSTS = ("TOOL_STALE", "TOOL_WINDOW", "MAX_AGENTS", "NAME_MAX")
HRX_PURE = ("_num", "_name", "_legacy_message_tokens", "_legacy_context_limit", "_legacy_tool_series", "_legacy_tool_state")
HRX_WRAP = ("_FLEETKIT_RECORDS", "_fleetkit_records", "_via_fleetkit_records", "message_tokens", "context_limit", "tool_series", "tool_state")
HRX_NOW = 1_800_000_000.0
HRX_MESSAGES = (
    None, "x", [], {}, {"tokens": None}, {"tokens": {}}, {"tokens": {"input": 1}}, {"tokens": {"input": 1, "output": 2, "reasoning": 3, "cache": {"read": 4, "write": 5}}},
    {"tokens": {"input": True, "output": float("nan")}}, {"tokens": {"input": float("inf"), "output": 2.5}}, {"tokens": {"cache": {"read": 7}}},
    {"tokens": {"cache": "x", "input": 3}}, {"tokens": {"input": "5", "output": None}},
    {"model": None}, {"model": {}}, {"model": {"contextLimit": 200000}}, {"model": {"context": 0, "contextWindow": 9}}, {"model": {"contextWindow": -1}},
    {"model": {"limit": {"context": 128000}}}, {"model": {"limit": {"context": 0}}}, {"model": {"limit": 5}}, {"model": {"contextLimit": True}},
)
HRX_BODIES = (
    None, [], {}, {"written_at": HRX_NOW}, {"written_at": True}, {"written_at": HRX_NOW - 180, "sessions": {}}, {"written_at": HRX_NOW - 181, "sessions": {}},
    {"written_at": HRX_NOW, "sessions": []}, {"written_at": HRX_NOW + 5, "sessions": {"ses_a": {str(int(HRX_NOW // 60)): 3, str(int(HRX_NOW // 60) - 14): 2, str(int(HRX_NOW // 60) - 15): 9}}},
    {"written_at": HRX_NOW, "sessions": {"ses_a": {"x": 1, None: 2, str(int(HRX_NOW // 60)): -1}, "": {}, "ses_b": "no", "bad\nname": {str(int(HRX_NOW // 60)): 1.7}}},
    {"written_at": HRX_NOW, "sessions": {"s%d" % i: {str(int(HRX_NOW // 60)): i} for i in range(520)}},
    {"written_at": HRX_NOW, "sessions": {"n" * 200: {str(int(HRX_NOW // 60)): 1}}},
)
HRX_NAMES = (None, "", "ses_example", "a\nb", "\x00\x01", "x" * 100, 5, ("t",), "\u00e9\u2028z")


def hrx_namespace(names):
    text = HRX_SRC.read_text()
    ns = {"__file__": str(HRX_SRC)}
    found = {}
    for node in ast.parse(text).body:
        label = node.name if isinstance(node, ast.FunctionDef) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if label in names and label not in found:
            found[label] = ast.get_source_segment(text, node)
    for label in names:
        assert label in found, label
        exec(compile(found[label], label, "exec"), ns)
    return ns


def hrx_outcome(fn, *args):
    try:
        return ("ok", fn(*args))
    except Exception as exc:
        return ("raise", type(exc).__name__, str(exc))


class TestFleetkitFloorRecords(unittest.TestCase):
    def setUp(self):
        self.ns = hrx_namespace(HRX_CONSTS + HRX_PURE)

    def test_constants_equal_the_legacy(self):
        for label in HRX_CONSTS:
            self.assertEqual(self.ns[label], getattr(hrx_mine, label), label)

    def test_num_and_name_equal_legacy(self):
        for value in (0, 1, -1, 2.5, True, None, "1", float("nan"), float("inf"), float("-inf"), [], {}):
            self.assertEqual(hrx_outcome(self.ns["_num"], value), hrx_outcome(hrx_mine.num, value), repr(value))
        for value in HRX_NAMES:
            self.assertEqual(hrx_outcome(self.ns["_name"], value), hrx_outcome(hrx_mine.name, value), repr(value))

    def test_message_readers_equal_legacy(self):
        for message in HRX_MESSAGES:
            for label in ("message_tokens", "context_limit"):
                self.assertEqual(hrx_outcome(self.ns["_legacy_" + label], message), hrx_outcome(getattr(hrx_mine, label), message), (label, message))

    def test_tool_readers_equal_legacy(self):
        for body in HRX_BODIES:
            for now in (HRX_NOW, HRX_NOW + 60, HRX_NOW + 179, HRX_NOW - 3600):
                for label in ("tool_series", "tool_state"):
                    self.assertEqual(hrx_outcome(self.ns["_legacy_" + label], body, now), hrx_outcome(getattr(hrx_mine, label), body, now), (label, now))

    def test_failures_are_the_same(self):
        for args in (({"written_at": 1}, None), ({"written_at": 1}, "x"), (None, None)):
            for label in ("tool_series", "tool_state"):
                self.assertEqual(hrx_outcome(self.ns["_legacy_" + label], *args), hrx_outcome(getattr(hrx_mine, label), *args), (label, args))

    def test_series_is_bounded_and_oldest_first(self):
        out = hrx_mine.tool_series(HRX_BODIES[8], HRX_NOW)
        self.assertEqual(out["ses_a"][-1], 3)
        self.assertEqual(out["ses_a"][0], 2)
        self.assertEqual(len(out["ses_a"]), hrx_mine.TOOL_WINDOW)
        self.assertLessEqual(len(hrx_mine.tool_series(HRX_BODIES[10], HRX_NOW)), hrx_mine.MAX_AGENTS)

    def test_no_io_or_clock_in_the_module(self):
        text = (HRX_ROOT / "fleetkit" / "floor" / "records.py").read_text()
        for bad in ("import os", "import subprocess", "import time", "open(", "import socket", "import json", "threading"):
            self.assertNotIn(bad, text)


class TestFleetkitFloorRecordsCutover(unittest.TestCase):
    def setUp(self):
        self.ns = hrx_namespace(HRX_CONSTS + HRX_PURE + HRX_WRAP)

    def test_delegates_and_equals_legacy_when_fleetkit_imports(self):
        self.assertEqual(self.ns["_fleetkit_records"]().__name__, "fleetkit.floor.records")
        for message in HRX_MESSAGES:
            self.assertEqual(hrx_outcome(self.ns["_legacy_message_tokens"], message), hrx_outcome(self.ns["message_tokens"], message))
            self.assertEqual(hrx_outcome(self.ns["_legacy_context_limit"], message), hrx_outcome(self.ns["context_limit"], message))
        for body in HRX_BODIES:
            self.assertEqual(hrx_outcome(self.ns["_legacy_tool_series"], body, HRX_NOW), hrx_outcome(self.ns["tool_series"], body, HRX_NOW))
            self.assertEqual(hrx_outcome(self.ns["_legacy_tool_state"], body, HRX_NOW), hrx_outcome(self.ns["tool_state"], body, HRX_NOW))

    def test_the_wrappers_call_fleetkit(self):
        seen = []

        class Fake:
            @staticmethod
            def tool_state(*args):
                seen.append(args)
                return "from fleetkit"
        self.ns["_FLEETKIT_RECORDS"][:] = [Fake]
        self.assertEqual(self.ns["tool_state"]({}, 5), "from fleetkit")
        self.assertEqual(seen, [({}, 5)])

    def test_absent_fleetkit_answers_from_legacy_silently(self):
        self.ns["_FLEETKIT_RECORDS"][:] = [None]
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(self.ns["tool_state"](None, 1), "missing")
            self.assertEqual(self.ns["message_tokens"]({"tokens": {"input": 2}}), 2)
        self.assertEqual(err.getvalue(), "")

    def test_a_fleetkit_failure_is_said_once_and_legacy_answers(self):
        class Broken:
            @staticmethod
            def tool_state(*args):
                raise RuntimeError("boom")
        self.ns["_FLEETKIT_RECORDS"][:] = [Broken]
        err = io.StringIO()
        with redirect_stderr(err):
            for _ in range(3):
                self.assertEqual(self.ns["tool_state"](None, 1), "missing")
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("tool_state failed", lines[0])
        self.assertIn("boom", lines[0])

    def test_a_bad_argument_raises_what_the_legacy_raises(self):
        err = io.StringIO()
        with redirect_stderr(err):
            got = hrx_outcome(self.ns["tool_state"], {"written_at": 1}, None)
        self.assertEqual(got[:2], ("raise", "TypeError"))
        self.assertEqual(got, hrx_outcome(self.ns["_legacy_tool_state"], {"written_at": 1}, None))

    def test_the_real_part_keeps_the_legacy_bodies_and_the_wrappers(self):
        text = HRX_SRC.read_text()
        for label in ("_legacy_message_tokens", "_legacy_context_limit", "_legacy_tool_series", "_legacy_tool_state", "message_tokens", "context_limit", "tool_series", "tool_state"):
            self.assertRegex(text, r"(?m)^def %s\(" % label)
        self.assertIn("fleetkit.floor.records", text)


if __name__ == "__main__":
    unittest.main()
