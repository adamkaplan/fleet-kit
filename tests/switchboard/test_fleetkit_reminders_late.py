"""fleetkit.switchboard.reminders_late: parity with the legacy bodies in bin/switchboard/reminders.py (parsed with ast, never
imported), and the daemon's cutover wrappers."""
from __future__ import annotations

import ast
import io
import json
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import reminders_late as rlx_mine  # noqa: E402
from fleetkit.switchboard import reminders_store as rlx_store  # noqa: E402

RLX_ROOT = Path(__file__).resolve().parents[2]
RLX_SRC = (RLX_ROOT / "bin" / "switchboard" / "reminders.py").read_text()
RLX_NAMES = ("reminder_bound", "late_reminder_counts", "late_reminder_worst", "late_reminder_lines")
RLX_BASE = 1767268800.0   # 2026-01-01T12:00:00Z


def rlx_namespace():
    ns = {"load_module": lambda name: types.SimpleNamespace(parse_bounded=rlx_store.parse_bounded),
          "_is_number": lambda value: isinstance(value, (int, float)) and not isinstance(value, bool)}   # the entry's own helper
    funcs = {n.name: n for n in ast.parse(RLX_SRC).body if isinstance(n, ast.FunctionDef)}
    for name in tuple("_legacy_" + n for n in RLX_NAMES):
        exec(compile(ast.get_source_segment(RLX_SRC, funcs[name]), name, "exec"), ns)
    return ns


def rlx_iso(offset):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(RLX_BASE + offset, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def rlx_audit_lines():
    def add(i, lane, at, for_=None):
        detail = {"id": i, "at": rlx_iso(at)}
        if for_:
            detail["for"] = for_
        return json.dumps({"event": "reminder.add", "subject": lane, "detail": detail, "ts": rlx_iso(at - 600)})

    def sent(i, ts):
        return json.dumps({"event": "v2.synthetic", "ts": rlx_iso(ts), "detail": {"keys": ["reminder:" + str(i), "other", 5]}})
    return [add("a", "coder", -3600), sent("a", -3600 + 30),            # on time
            add("b", "coder", -3600), sent("b", -3600 + 900),           # late (15 min over a 10 min bound)
            add("c", "planner", -3600, "boss"), sent("c", -3600 + 400),  # checkpoint: bound 5 min
            sent("c", -100),                                           # a second delivery: ignored
            add("d", "planner", -3600), "not json", "[1, 2]", "5", '{"event": 3}',
            json.dumps({"event": "reminder.add", "subject": "x", "detail": "str"}),
            add("e", "coder", -200000), sent("e", -100000),            # older than 24h
            json.dumps({"event": "reminder.add", "subject": "z", "detail": {"id": "f", "at": "garbage"}}), sent("f", -50),
            add(7, "coder", -1000), sent(7, -1)]


class RlxParity(unittest.TestCase):
    def test_bound_over_tables(self):
        ns = rlx_namespace()
        configs = [{}, {"reminder_bound_minutes": 3}, {"checkpoint_bound_minutes": 0}, {"reminder_bound_minutes": -1, "checkpoint_bound_minutes": "x"},
                   {"reminder_bound_minutes": True}, {"checkpoint_bound_minutes": 2.5}]
        items = [{}, {"condition": None}, {"condition": {"while_running": "w"}}, {"condition": {"unless_report_from": 1}}, {"condition": {"other": 1}}, {"condition": "x"}]
        for config in configs:
            for item in items:
                self.assertEqual(rlx_mine.reminder_bound(config, item), ns["_legacy_reminder_bound"](config, item), (config, item))

    def test_readers_over_audit_files(self):
        ns = rlx_namespace()
        lines = rlx_audit_lines()
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "audit.jsonl").write_text("\n".join(lines) + "\n")
            for config in ({}, {"reminder_bound_minutes": 20}, {"checkpoint_bound_minutes": 1}):
                for now in (RLX_BASE, RLX_BASE - 200000 + 50000, RLX_BASE + 86400):
                    self.assertEqual(rlx_mine.late_reminder_counts(tmp, config, now), ns["_legacy_late_reminder_counts"](tmp, config, now), (config, now))
                    self.assertEqual(rlx_mine.late_reminder_worst(tmp, now), ns["_legacy_late_reminder_worst"](tmp, now), now)
                    self.assertEqual(rlx_mine.late_reminder_lines(tmp, config, now), ns["_legacy_late_reminder_lines"](tmp, config, now), (config, now))
            counts = rlx_mine.late_reminder_counts(tmp, {}, RLX_BASE)
            self.assertEqual(counts["coder"], 2)
            self.assertEqual(counts["planner"], 1)

    def test_a_missing_or_unreadable_audit_answers_empty_on_both_paths(self):
        ns = rlx_namespace()
        with tempfile.TemporaryDirectory() as tmp:
            for state in (tmp, tmp + "/none"):
                self.assertEqual(rlx_mine.late_reminder_counts(state, {}, RLX_BASE), {})
                self.assertEqual(ns["_legacy_late_reminder_counts"](state, {}, RLX_BASE), {})
                self.assertEqual(rlx_mine.late_reminder_worst(state, RLX_BASE), ns["_legacy_late_reminder_worst"](state, RLX_BASE))
                self.assertEqual(rlx_mine.late_reminder_lines(state, {}, RLX_BASE), [])

    def test_a_large_audit_reads_only_the_tail_on_both_paths(self):
        ns = rlx_namespace()
        lines = rlx_audit_lines()
        with tempfile.TemporaryDirectory() as tmp:
            pad = json.dumps({"event": "noise", "detail": {"x": "y" * 1000}})
            head = "\n".join([pad] * 9000)   # more than the 8 MiB cap together with the real lines
            (Path(tmp) / "audit.jsonl").write_text(head + "\n" + "\n".join(lines) + "\n")
            self.assertGreater((Path(tmp) / "audit.jsonl").stat().st_size, rlx_mine.AUDIT_TAIL_BYTES)
            self.assertEqual(rlx_mine.late_reminder_counts(tmp, {}, RLX_BASE), ns["_legacy_late_reminder_counts"](tmp, {}, RLX_BASE))
            self.assertEqual(rlx_mine.late_reminder_worst(tmp, RLX_BASE), ns["_legacy_late_reminder_worst"](tmp, RLX_BASE))

    def test_the_counting_is_pure_over_lines(self):
        lines = rlx_audit_lines()
        counts = rlx_mine.late_counts_from_lines(lines, {}, RLX_BASE)
        self.assertEqual((counts["coder"], counts["planner"]), (2, 1))
        self.assertEqual(rlx_mine.late_counts_from_lines([], {}, RLX_BASE), {})
        self.assertEqual(rlx_mine.late_worst_from_lines([], RLX_BASE), {})
        self.assertEqual(rlx_mine.late_worst_from_lines(lines, RLX_BASE)["coder"], 999)


class RlxInjectedParser(unittest.TestCase):
    def test_the_injected_parser_decides_which_lines_count(self):
        lines = rlx_audit_lines()
        seen = []

        def refuse(text):
            seen.append(text)
            raise ValueError("refused")
        self.assertEqual(rlx_mine.late_counts_from_lines(lines, {}, RLX_BASE, refuse), {})
        self.assertEqual(rlx_mine.late_worst_from_lines(lines, RLX_BASE, refuse), {})
        self.assertEqual(len(seen), 2 * len(lines))


class RlxCutover(unittest.TestCase):
    def namespace(self, mod):
        ns = rlx_namespace()
        ns.update({"_FLEETKIT_REMINDERS_LATE": [], "_fleetkit_note": lambda n, e: sys.stderr.write("note %s %s\n" % (n, e)),
                   "_fleetkit_import": lambda cache, modname, probe: mod})
        funcs = {n.name: n for n in ast.parse(RLX_SRC).body if isinstance(n, ast.FunctionDef)}
        for name in RLX_NAMES + ("_via_fleetkit_late",):
            exec(compile(ast.get_source_segment(RLX_SRC, funcs[name]), name, "exec"), ns)
        return ns

    def calls(self, tmp):
        return {"reminder_bound": ({}, {"condition": {"while_running": "w"}}), "late_reminder_counts": (tmp, {}, RLX_BASE),
                "late_reminder_worst": (tmp, RLX_BASE), "late_reminder_lines": (tmp, {}, RLX_BASE)}

    def test_delegates_and_absent_fleetkit_uses_the_legacy_body(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "audit.jsonl").write_text("\n".join(rlx_audit_lines()) + "\n")
            for mod in (rlx_mine, None):
                ns = self.namespace(mod)
                err = io.StringIO()
                with redirect_stderr(err):
                    for name, args in self.calls(tmp).items():
                        self.assertEqual(ns[name](*args), getattr(rlx_mine, name)(*args), name)
                self.assertEqual(err.getvalue(), "")

    def test_every_wrapper_falls_back_with_one_stderr_line_when_fleetkit_raises(self):
        broken = types.SimpleNamespace(**{n: (lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))) for n in RLX_NAMES})
        ns = self.namespace(broken)
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "audit.jsonl").write_text("\n".join(rlx_audit_lines()) + "\n")
            for name, args in self.calls(tmp).items():
                err = io.StringIO()
                with redirect_stderr(err):
                    got = ns[name](*args)
                self.assertEqual(got, getattr(rlx_mine, name)(*args), name)
                self.assertEqual(err.getvalue().count("\n"), 1, name)
                self.assertIn("boom", err.getvalue(), name)

    def test_each_real_wrapper_routes_through_the_fleetkit_wrapper_under_its_own_name(self):
        funcs = {n.name: n for n in ast.parse(RLX_SRC).body if isinstance(n, ast.FunctionDef)}
        for name in RLX_NAMES:
            calls = [c for c in ast.walk(funcs[name]) if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "_via_fleetkit_late"]
            self.assertEqual(len(calls), 1, name)
            self.assertEqual((calls[0].args[0].value, calls[0].args[1].id), (name, "_legacy_" + name))


class RlxHygiene(unittest.TestCase):
    def test_imports_stay_in_the_allowed_layers(self):
        text = (RLX_ROOT / "fleetkit" / "switchboard" / "reminders_late.py").read_text()
        for node in ast.walk(ast.parse(text)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else (
                [node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
            for name in names:
                self.assertTrue(name.split(".")[0] in ("__future__", "datetime") or name.startswith("fleetkit.switchboard."), name)
        for word in ("environ", "logging", "subprocess", "time.time", "datetime.now", "utcnow"):
            self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
