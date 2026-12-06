"""fleetkit.switchboard.lost_worker: parity with bin/lost_worker.py (parsed with ast, never imported)."""
from __future__ import annotations

import ast
import copy
import datetime
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import lost_worker as lw_mine  # noqa: E402

LW_ROOT = Path(__file__).resolve().parents[2]
LW_NAMES = ("KINDS", "NAME_MAX", "EVIDENCE_MAX", "REAPER_ID", "SLOW_WINDOW", "SLOW_MAX", "RECENT_SECONDS", "SLOW_RE", "EPOCH_MAX", "COUNT_MAX",
            "_CLEANERS", "_clean", "_name", "_num", "_valid_record", "_table", "_is_text", "_c_offsets", "_c_new", "_c_slow", "_c_outage",
            "_c_gap", "_c_num", "_c_flag", "_c_never", "_sanitize", "_note_slow", "_is_slow_line", "_reaper", "_recent", "_longest_slow",
            "_ask_of", "_iso", "text_of", "stopped_cleanly")


def lw_real():
    text = (LW_ROOT / "bin" / "lost_worker.py").read_text()
    ns = {"re": re}
    found = set()
    last = {}
    for node in ast.parse(text).body:   # Python runs the last definition of a name: that one is compared
        name = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name and name.startswith("_legacy_") and name[len("_legacy_"):] in LW_NAMES:   # fk-t90: the legacy bodies are the parity reference
            node.name = name = name[len("_legacy_"):]
            last[name] = node
        elif name in LW_NAMES and not isinstance(node, ast.FunctionDef):
            last[name] = node
    for name, node in last.items():
        found.add(name)
        src = ast.get_source_segment(text, node).replace("def _legacy_", "def ", 1)
        if name == "_iso":   # the legacy body imports datetime inside; the copy imports it once at the top
            src = src.replace("    import datetime\n", "")
            ns["datetime"] = datetime
        exec(compile(src, name, "exec"), ns)
    assert found == set(LW_NAMES), set(LW_NAMES) - found
    return ns


def lw_outcome(fn, *args):
    try:
        return ("ok", fn(*args))
    except Exception as exc:   # compared by type name and message
        return ("raise", type(exc).__name__, str(exc))


LW_VALUES = [None, True, False, 0, 1, -1, 5, 1.5, float("nan"), 4102444800, 4102444801, "", "x", "a\x00b\x1f\x7fc\x9fd" + "z" * 300, [], {}, [1], ["a", True, "t"],
             {"first": 1, "latest": 2, "count": 3, "reason": "r\x01s", "sent": True, "closed_by": 5}, {"first": 1, "latest": 2, "count": 0, "reason": "r"},
             {"first": 1, "latest": 2, "count": 3, "reason": 4}, {"first": 1, "latest": 2, "count": 3, "reason": "r", "sent": "yes"}]


class TestFleetkitLostWorker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real = lw_real()

    def test_constants_match(self):
        for name in LW_NAMES:
            if name[0].isupper():
                real, mine = self.real[name], getattr(lw_mine, name)
                if name == "SLOW_RE":
                    real, mine = real.pattern, mine.pattern
                if name == "_CLEANERS":
                    real, mine = sorted(real), sorted(mine)
                self.assertEqual(real, mine, name)
        self.assertEqual(sorted(self.real["_CLEANERS"]), sorted(lw_mine._CLEANERS))

    def test_text_helpers(self):
        for value in LW_VALUES:
            for fn in ("_clean", "_name", "_num", "_is_text", "_c_offsets", "_c_new", "_c_slow", "_c_outage", "_c_gap", "_c_num", "_c_flag", "_c_never"):
                self.assertEqual(lw_outcome(self.real[fn], value), lw_outcome(getattr(lw_mine, fn), value), (fn, value))
            self.assertEqual(lw_outcome(self.real["_clean"], value, 7), lw_outcome(lw_mine._clean, value, 7))
            for outage in (True, False):
                self.assertEqual(lw_outcome(self.real["_valid_record"], value, outage), lw_outcome(lw_mine._valid_record, value, outage), (value, outage))

    def test_table_and_cleaners(self):
        for value in LW_VALUES + [{"a": 1, 2: 3, "b": "x"}, {"a": {"at": 1, "ask": "x"}}]:
            for valid in (lambda v: v == 1, lambda v: isinstance(v, dict)):
                self.assertEqual(self.real["_table"](valid)(value), lw_mine._table(valid)(value))
            for key, real_fn in self.real["_CLEANERS"].items():
                self.assertEqual(lw_outcome(real_fn, value), lw_outcome(lw_mine._CLEANERS[key], value), (key, value))

    def test_sanitize(self):
        states = [{}, {"offsets": {"switchboard": 3, "launcher": True, "x": 1}, "alerted": {"k": {"at": 1, "ask": "a"}, "j": 1}, "junk": 1},
                  {"slow": [[1, 2], [1], "x"], "slow_bad": "no", "catchup": True, "reaper": {"a": 1}, "_gap_ready": 5},
                  {"reaper_new": [[1, True, "x"], [2, 1, "y"]], "reaper_outage": {"first": 1, "latest": 2, "count": 1, "reason": "r", "sent": False}},
                  {"seen": {"w": {"at": 1, "ask": "a", "lane": None}, "v": {"at": 1, "ask": "a", "lane": 3}}, "stop": {"w": 3, "v": "x"}}]
        for state in states:
            a, b = copy.deepcopy(state), copy.deepcopy(state)
            self.real["_sanitize"](a)
            lw_mine._sanitize(b)
            self.assertEqual(a, b, state)

    def test_slow_lines(self):
        items = [{}, {"action": "slow-reap-pass"}, {"action": "slow-reap-pass", "reason": "the pass took 12 seconds (limit 60)"},
                 {"action": "slow-reap-pass", "reason": "the pass took x seconds"}, {"runtime_id": "reaper", "action": "slow-reap-pass", "reason": "the pass took 99 seconds (limit 60)"},
                 {"runtime_id": "reaper", "action": "slow-reap-pass", "reason": "odd"}, {"runtime_id": "reaper", "action": "slow-reap-pass", "reason": 4},
                 {"runtime_id": "other", "action": "slow-reap-pass", "reason": "the pass took 9 seconds (limit 60)"}]
        states = [{}, {"slow": [[10, 3], "x", [5000, 9]], "slow_bad": 3}, {"slow": [[i, i] for i in range(0, 60000, 1000)]}]
        for item in items:
            self.assertEqual(self.real["_is_slow_line"](item), lw_mine._is_slow_line(item), item)
            for state in states:
                a, b = copy.deepcopy(state), copy.deepcopy(state)
                self.assertEqual(lw_outcome(self.real["_note_slow"], a, item, 9000), lw_outcome(lw_mine._note_slow, b, item, 9000))
                self.assertEqual(a, b)

    def test_recent_and_longest_slow(self):
        for stamp in (None, "x", True, 0, 100, 3000, 9000, 20000):
            self.assertEqual(self.real["_recent"](stamp, 10000), lw_mine._recent(stamp, 10000), stamp)
        states = [{}, {"slow": [[9000, 5], [100, 99]]}, {"slow": [[9000, 5]], "slow_bad": 9500}, {"slow": [[9000, 5]], "slow_bad": 1}]
        for state in states:
            for now in (0, 9000, 10000, 20000):
                self.assertEqual(self.real["_longest_slow"](state, now), lw_mine._longest_slow(state, now), (state, now))

    def test_reaper(self):
        now = 100000
        events = [[[now - 10, False, "login failed"]], [[now - 10, True, "ok"]], [[now - 9000, False, "old"]], [[now - 5, False, "a"], [now - 4, False, "b"]],
                  [[now - 5, False, "a"], [now - 4, True, ""], [now - 3, False, "c"]], [["x"], [now, False, "z"]], [[now - 9000, False, "o1"], [now - 9500, False, "o2"]]]
        bases = [{}, {"reaper_outage": {"first": now - 100, "latest": now - 50, "count": 2, "reason": "r", "sent": True, "closed_by": None}},
                 {"reaper_outage": {"first": 1, "latest": 2, "count": 2, "reason": "r", "sent": True, "closed_by": 3}},
                 {"reaper_gap": {"first": 1, "latest": 2, "count": 2, "reason": "r"}}, {"reaper_ok": 5, "junk": 1}]
        for base in bases:
            for ev in events:
                state = dict(copy.deepcopy(base), reaper_new=copy.deepcopy(ev))
                a, b = copy.deepcopy(state), copy.deepcopy(state)
                self.assertEqual(lw_outcome(self.real["_reaper"], a, now), lw_outcome(lw_mine._reaper, b, now))
                self.assertEqual(a, b, (base, ev))

    def test_ask_of(self):
        records = [{}, {"issue": 5}, {"issue": "12"}, {"issue": "0"}, {"issue": True}, {"issue": 12345678901}, {"branch": "b" * 100}, {"ask": "a\x00b"},
                   {"issue": "x", "branch": "", "ask": "q"}, {"branch": 4}]
        for rec in records:
            self.assertEqual(self.real["_ask_of"]("worker-1", rec), lw_mine._ask_of("worker-1", rec), rec)

    def test_text_and_stop(self):
        for kind in lw_mine.KINDS:
            for lane in (None, "", "lane-a"):
                for earlier in (0, 2):
                    loss = {"kind": kind, "name": "w\x00" + "n" * 100, "ask": "#7", "at": 1893456000, "line": "e\nv" * 100}
                    if lane is not None:
                        loss["lane"] = lane
                    self.assertEqual(self.real["text_of"](loss, earlier), lw_mine.text_of(loss, earlier), (kind, lane, earlier))
        for epoch in (0, 1, 1893456000.5):
            self.assertEqual(self.real["_iso"](epoch), lw_mine._iso(epoch))
        losses = [{}, {"kind": "reaper_missed", "lane": "a", "name": "w", "at": 5}, {"kind": "pod_no_stop", "lane": "", "name": "w", "at": 5},
                  {"kind": "pod_no_stop", "lane": "a", "name": "w", "at": 5}, {"kind": "pod_no_stop", "lane": "a", "name": "w", "at": 9}]
        for state in ({}, {"stop": {"w": 5}}, {"stop": {"w": "5"}}, {"stop": {"x": 9}}):
            for loss in losses:
                self.assertEqual(lw_outcome(self.real["stopped_cleanly"], state, loss), lw_outcome(lw_mine.stopped_cleanly, state, loss), (state, loss))


class TestFleetkitLostWorkerHygiene(unittest.TestCase):
    def test_imports_only_stdlib_and_core_and_no_io(self):
        text = (LW_ROOT / "fleetkit" / "switchboard" / "lost_worker.py").read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                mods = [node.module or ""]
            else:
                continue
            for mod in mods:
                self.assertTrue(mod.split(".")[0] in ("__future__", "datetime", "re") or mod.startswith("fleetkit.core"), mod)
        for bad in ("open(", "os.", "environ", "logging", "time.time(", "subprocess"):
            self.assertNotIn(bad, text, bad)


if __name__ == "__main__":
    unittest.main()
