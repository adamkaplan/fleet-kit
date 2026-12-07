"""fleetkit.floor.records against golden/health_records.json (generated from the deleted legacy bodies), and the direct delegation of bin/health_records.py."""
from __future__ import annotations

import ast
import io
import json
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.floor import records as hrx_mine  # noqa: E402

HRX_ROOT = Path(__file__).resolve().parents[2]
HRX_SRC = HRX_ROOT / "bin" / "health_records.py"
HRX_CONSTS = ("TOOL_STALE", "TOOL_WINDOW", "MAX_AGENTS", "NAME_MAX")
HRX_WRAP = ("_FLEETKIT_RECORDS", "_fleetkit_records", "message_tokens", "context_limit", "tool_series", "tool_state")
HRX_GOLDEN = json.loads((Path(__file__).resolve().parent / "golden" / "health_records.json").read_text())
HRX_NUMS = (0, 1, -1, 2.5, True, None, "1", float("nan"), float("inf"), float("-inf"), [], {})
HRX_NOW = 1_800_000_000.0
HRX_NOWS = (HRX_NOW, HRX_NOW + 60, HRX_NOW + 179, HRX_NOW - 3600)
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
        out = ("ok", fn(*args))
    except Exception as exc:
        out = ("raise", type(exc).__name__, str(exc))
    return json.loads(json.dumps(out))


class TestFleetkitFloorRecords(unittest.TestCase):
    def test_constants_equal_the_golden(self):
        for label, value in HRX_GOLDEN["constants"].items():
            self.assertEqual(value, getattr(hrx_mine, label), label)

    def test_num_and_name_equal_golden(self):
        for value, want in zip(HRX_NUMS, HRX_GOLDEN["num"]):
            self.assertEqual(want, hrx_outcome(hrx_mine.num, value), repr(value))
        for value, want in zip(HRX_NAMES, HRX_GOLDEN["name"]):
            self.assertEqual(want, hrx_outcome(hrx_mine.name, value), repr(value))
        self.assertEqual(len(HRX_NUMS), len(HRX_GOLDEN["num"]))
        self.assertEqual(len(HRX_NAMES), len(HRX_GOLDEN["name"]))

    def test_message_readers_equal_golden(self):
        for label in ("message_tokens", "context_limit"):
            self.assertEqual(len(HRX_MESSAGES), len(HRX_GOLDEN["message"][label]))
            for message, want in zip(HRX_MESSAGES, HRX_GOLDEN["message"][label]):
                self.assertEqual(want, hrx_outcome(getattr(hrx_mine, label), message), (label, message))

    def test_tool_readers_equal_golden(self):
        for label in ("tool_series", "tool_state"):
            self.assertEqual(len(HRX_BODIES), len(HRX_GOLDEN["tool"][label]))
            for body, wants in zip(HRX_BODIES, HRX_GOLDEN["tool"][label]):
                for now, want in zip(HRX_NOWS, wants):
                    self.assertEqual(want, hrx_outcome(getattr(hrx_mine, label), body, now), (label, now))

    def test_failures_are_the_golden(self):
        for label in ("tool_series", "tool_state"):
            for args, want in zip((({"written_at": 1}, None), ({"written_at": 1}, "x"), (None, None)), HRX_GOLDEN["failures"][label]):
                self.assertEqual(want, hrx_outcome(getattr(hrx_mine, label), *args), (label, args))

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
        self.ns = hrx_namespace(HRX_CONSTS + HRX_WRAP)

    def test_public_names_equal_golden_through_the_real_import(self):
        self.assertEqual(self.ns["_fleetkit_records"]().__name__, "fleetkit.floor.records")
        for message, want in zip(HRX_MESSAGES, HRX_GOLDEN["message"]["message_tokens"]):
            self.assertEqual(want, hrx_outcome(self.ns["message_tokens"], message))
        for message, want in zip(HRX_MESSAGES, HRX_GOLDEN["message"]["context_limit"]):
            self.assertEqual(want, hrx_outcome(self.ns["context_limit"], message))
        for body, wants in zip(HRX_BODIES, HRX_GOLDEN["tool"]["tool_series"]):
            self.assertEqual(wants[0], hrx_outcome(self.ns["tool_series"], body, HRX_NOW))
        for body, wants in zip(HRX_BODIES, HRX_GOLDEN["tool"]["tool_state"]):
            self.assertEqual(wants[0], hrx_outcome(self.ns["tool_state"], body, HRX_NOW))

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

    def test_a_fleetkit_failure_propagates_with_its_message_and_no_fallback(self):
        class Broken:
            @staticmethod
            def tool_state(*args):
                raise RuntimeError("boom")
        self.ns["_FLEETKIT_RECORDS"][:] = [Broken]
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(RuntimeError) as ctx:
            self.ns["tool_state"](None, 1)
        self.assertEqual(str(ctx.exception), "boom")
        self.assertEqual(err.getvalue(), "")

    def test_an_absent_fleetkit_fails_loudly_naming_the_directory(self):
        saved = {k: v for k, v in sys.modules.items() if k == "fleetkit" or k.startswith("fleetkit.")}
        for k in saved:
            del sys.modules[k]
        saved_path = list(sys.path)
        sys.path[:] = [p for p in sys.path if p != str(HRX_ROOT)]
        ns = hrx_namespace(HRX_CONSTS + HRX_WRAP)
        ns["__file__"] = "/nonexistent-root/bin/health_records.py"
        try:
            with self.assertRaises(ImportError) as ctx:
                ns["tool_state"](None, 1)
            self.assertIn("fleetkit/", str(ctx.exception))
            self.assertEqual(ns["_FLEETKIT_RECORDS"], [])
        finally:
            sys.path[:] = saved_path
            sys.modules.update(saved)

    def test_a_bad_argument_raises_what_fleetkit_raises(self):
        got = hrx_outcome(self.ns["tool_state"], {"written_at": 1}, None)
        self.assertEqual(got, HRX_GOLDEN["failures"]["tool_state"][0])
        self.assertEqual(got[:2], ["raise", "TypeError"])

    def test_the_real_part_has_no_legacy_bodies(self):
        text = HRX_SRC.read_text()
        self.assertNotIn("_legacy_", text)
        for label in ("message_tokens", "context_limit", "tool_series", "tool_state"):
            self.assertRegex(text, r"(?m)^def %s\(" % label)
        self.assertIn("fleetkit.floor.records", text)


if __name__ == "__main__":
    unittest.main()
