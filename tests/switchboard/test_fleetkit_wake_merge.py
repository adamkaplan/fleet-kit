"""fleetkit.switchboard.wake_merge: parity with the legacy bodies in bin/switchboard/reminders.py (parsed with ast, never imported),
and the daemon's cutover wrappers."""
from __future__ import annotations

import ast
import hashlib
import io
import json
import re
import sys
import time
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import wake_merge as wkm_mine  # noqa: E402

WKM_ROOT = Path(__file__).resolve().parents[2]
WKM_SRC = (WKM_ROOT / "bin" / "switchboard" / "reminders.py").read_text()
WKM_LEGACY = ("_legacy_clean_line", "_legacy_merge_wake", "_legacy_wake_class_of", "_legacy_merge_wake_facts")
WKM_WRAPPED = ("_clean_line", "merge_wake", "wake_class_of", "merge_wake_facts")
WKM_GOLDEN = json.loads((WKM_ROOT / "tests" / "switchboard" / "golden" / "reminders_part2.json").read_text())["wake_copies"]


def wkm_canon(value):
    if isinstance(value, dict):
        return sorted(([wkm_canon(k), wkm_canon(v)] for k, v in value.items()), key=json.dumps)
    return [wkm_canon(v) for v in value] if isinstance(value, (list, tuple)) else value


def wkm_digest(value):   # the golden digests of the deleted merge_reminder_copies body (golden/reminders_part2.json)
    return hashlib.sha256(json.dumps(wkm_canon(value), default=repr).encode()).hexdigest()


class WkmFact:
    def __init__(self, key, recipient, kind, summary, created, issue=None, batch=True, sender=None, repo=None, **extra):
        self.key, self.recipient, self.kind, self.summary, self.created = key, recipient, kind, summary, created
        self.issue, self.batch, self.sender, self.repo = issue, batch, sender, repo
        for name, value in extra.items():
            setattr(self, name, value)

    def shape(self):
        return dict(vars(self))


def wkm_shapes(facts):
    return [f.shape() for f in facts]


def wkm_segment(name):
    for node in ast.parse(WKM_SRC).body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.get_source_segment(WKM_SRC, node)
    raise AssertionError(name)


def wkm_namespace():
    ns = {"re": re, "hashlib": hashlib, "time": time, "Fact": WkmFact, "WAKE_KINDS": wkm_mine.WAKE_KINDS,
          "WAKE_MERGE_BUDGET": wkm_mine.WAKE_MERGE_BUDGET, "_ESCAPES": wkm_mine._ESCAPES, "delayed_text": wkm_mine.delayed_text}
    for name in WKM_LEGACY:
        exec(compile(wkm_segment(name), name, "exec"), ns)
    return ns


def wkm_wake_facts():
    return [WkmFact("sweep:%d" % i, "w", "sweep" if i % 2 else "triage", "line %d\x1b[31m red\x1b[0m\n  two" % i, 100 + (i % 3), batch=bool(i % 3))
            for i in range(7)] + [WkmFact("send:1", "w", "send", "hi", 105), WkmFact("load:1", "w", "alert", "load", 99, wake_class="load")]


def wkm_reminder_facts():
    def one(key, text, created, **extra):
        return WkmFact(key, "w", "reminder", "s", created, issue=3, sender="a", repo="acme/widget", reminder_text=text, **extra)
    return [one("r1", "stand up", 3600), one("r2", "stand up", 7300, delayed=True), one("r3", "other", 5), one("r4", "stand up", 7300, delayed=True),
            WkmFact("x", "w", "send", "s", 1), one("r5", "stand up", 7300, delayed=True), WkmFact("y", "w", "reminder", "s", 2, wake_class="load", reminder_text="stand up")]


class WkmParity(unittest.TestCase):
    def test_clean_line_and_merge_wake(self):
        ns = wkm_namespace()
        lines = ["plain", "a\x1b[1mb\x1b[0m", "x\ty\n z", "\x1b]0;title\x07t", "", 5, None, "\x00\x7f\x9f"]
        for line in lines:
            self.assertEqual(wkm_mine.clean_line(line), ns["_legacy_clean_line"](line), repr(line))
        for items in ([], [("c", "l")], [("sweep", "a\x1b[1mb"), ("x\ny", 3)], [("c%d" % i, "l" * i) for i in range(5)]):
            self.assertEqual(wkm_mine.merge_wake(items), ns["_legacy_merge_wake"](items), items)

    def test_wake_class_of(self):
        ns = wkm_namespace()
        for fact in wkm_wake_facts() + [WkmFact("k", "w", "triage", "s", 1, wake_class="x")]:
            self.assertEqual(wkm_mine.wake_class_of(fact), ns["_legacy_wake_class_of"](fact), fact.key)

    def test_merge_wake_facts_table(self):
        ns = wkm_namespace()
        every = wkm_wake_facts()
        for subset in (every, every[:1], every[:2], every[7:], every[:0], every[6:], every[3:5]):
            for budget in (None, 0, 20, 60, 120, 200, 3000):
                want = ns["_legacy_merge_wake_facts"]("w", list(subset), budget)
                got = wkm_mine.merge_wake_facts("w", list(subset), budget, make_fact=WkmFact)
                self.assertEqual(wkm_shapes(got), wkm_shapes(want), (len(subset), budget))

    def test_merge_wake_facts_does_not_change_its_input(self):
        facts = wkm_wake_facts()
        before = [f.key for f in facts]
        wkm_mine.merge_wake_facts("w", facts, make_fact=WkmFact)
        self.assertEqual([f.key for f in facts], before)

    def test_merge_reminder_copies_table(self):
        every = wkm_reminder_facts()
        for i, subset in enumerate((every, every[:1], every[:2], every[2:], every[:0], [every[0], every[2], every[0]], every[:4])):
            got = wkm_mine.merge_reminder_copies(list(subset), make_fact=WkmFact)
            self.assertEqual(wkm_digest(wkm_shapes(got)), WKM_GOLDEN["copies:%d" % i], [f.key for f in subset])
        merged = wkm_mine.merge_reminder_copies(every, make_fact=WkmFact)
        self.assertIn("(4 copies, newest sent", merged[0].summary)
        self.assertTrue(merged[0].summary.startswith("delayed: sent "))

    def test_a_failing_fact_constructor_raises_its_own_error(self):
        def refuse(*a, **k):
            raise ValueError("fact refused")
        with self.assertRaises(ValueError):
            wkm_mine.merge_wake_facts("w", wkm_wake_facts(), make_fact=refuse)
        with self.assertRaises(ValueError):
            wkm_mine.merge_reminder_copies(wkm_reminder_facts(), make_fact=refuse)


class WkmCutover(unittest.TestCase):
    def namespace(self, mod):
        ns = {"re": re, "hashlib": hashlib, "time": time, "Fact": WkmFact, "WAKE_KINDS": wkm_mine.WAKE_KINDS,
              "WAKE_MERGE_BUDGET": wkm_mine.WAKE_MERGE_BUDGET, "_ESCAPES": wkm_mine._ESCAPES, "_FLEETKIT_WAKE_MERGE": [],
              "_fleetkit_note": lambda n, e: sys.stderr.write("note %s %s\n" % (n, e)),
              "_fleetkit_import": lambda cache, modname, probe: mod}
        ns["delayed_text"] = wkm_mine.delayed_text
        wanted = WKM_LEGACY + WKM_WRAPPED + ("_via_fleetkit_wake", "merge_reminder_copies", "_fleetkit_required")
        for node in ast.parse(WKM_SRC).body:
            if isinstance(node, ast.FunctionDef) and node.name in wanted:
                exec(compile(ast.get_source_segment(WKM_SRC, node), node.name, "exec"), ns)
        return ns

    def test_delegates_when_fleetkit_answers(self):
        ns = self.namespace(wkm_mine)
        want = wkm_mine.merge_wake_facts("w", wkm_wake_facts(), make_fact=WkmFact)
        self.assertEqual(wkm_shapes(ns["merge_wake_facts"]("w", wkm_wake_facts())), wkm_shapes(want))
        self.assertEqual(wkm_shapes(ns["merge_reminder_copies"](wkm_reminder_facts())),
                         wkm_shapes(wkm_mine.merge_reminder_copies(wkm_reminder_facts(), make_fact=WkmFact)))
        self.assertEqual(ns["merge_wake"]([("a", "b")]), "1 item this wake\n- a: b")

    def test_merge_reminder_copies_has_no_legacy_body_and_a_missing_fleetkit_fails_loudly(self):
        self.assertNotIn("_legacy_merge_reminder_copies", {n.name for n in ast.parse(WKM_SRC).body if isinstance(n, ast.FunctionDef)})
        with self.assertRaises(ImportError) as ctx:
            self.namespace(None)["merge_reminder_copies"](wkm_reminder_facts())
        self.assertIn("fleetkit/", str(ctx.exception))

        class Broken:
            @staticmethod
            def merge_reminder_copies(*a, **k):
                raise RuntimeError("boom")
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(RuntimeError) as raised:
            self.namespace(Broken)["merge_reminder_copies"](wkm_reminder_facts())
        self.assertEqual((str(raised.exception), err.getvalue()), ("boom", ""))

    def test_absent_fleetkit_uses_the_legacy_body(self):
        ns = self.namespace(None)
        self.assertEqual(ns["_clean_line"]("a\x1b[1m b"), "a b")
        self.assertEqual(wkm_shapes(ns["merge_wake_facts"]("w", wkm_wake_facts())),
                         wkm_shapes(wkm_mine.merge_wake_facts("w", wkm_wake_facts(), make_fact=WkmFact)))
        self.assertEqual(ns["wake_class_of"](WkmFact("k", "w", "sweep", "s", 1)), "sweep")

    def test_a_fleetkit_failure_writes_one_line_and_the_legacy_body_answers(self):
        class Broken:
            @staticmethod
            def merge_wake(*a, **k):
                raise RuntimeError("boom")
        ns = self.namespace(Broken)
        err = io.StringIO()
        with redirect_stderr(err):
            got = ns["merge_wake"]([("a", "b")])
        self.assertEqual(got, "1 item this wake\n- a: b")
        self.assertEqual(err.getvalue().count("\n"), 1)
        self.assertIn("boom", err.getvalue())

    def test_each_real_wrapper_routes_through_the_fleetkit_wrapper_under_its_own_name(self):
        funcs = {n.name: n for n in ast.parse(WKM_SRC).body if isinstance(n, ast.FunctionDef)}
        for name in WKM_WRAPPED:
            calls = [c for c in ast.walk(funcs[name]) if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "_via_fleetkit_wake"]
            self.assertEqual(len(calls), 1, name)
            first, second = calls[0].args[0], calls[0].args[1]
            self.assertEqual((first.value.lstrip("_") if name == "_clean_line" else first.value, second.id), (name.lstrip("_"), "_legacy_" + name.lstrip("_")))


class WkmHygiene(unittest.TestCase):
    def test_imports_stay_in_the_allowed_layers(self):
        text = (WKM_ROOT / "fleetkit" / "switchboard" / "wake_merge.py").read_text()
        for node in ast.walk(ast.parse(text)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else (
                [node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
            for name in names:
                if name.split(".")[0] == "fleetkit":
                    self.assertTrue(name.startswith("fleetkit.switchboard.reminders"), name)
                else:
                    self.assertIn(name.split(".")[0], ("__future__", "hashlib", "re", "time"), name)
        for word in ("environ", "logging", "subprocess", "open(", "time.time"):
            self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
