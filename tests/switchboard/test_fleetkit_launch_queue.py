"""fleetkit.switchboard.launch_queue: parity with the real queue store in bin/switchboard/launch_queue.py (parsed with ast, never imported)."""
from __future__ import annotations

import ast
import importlib.util
import json
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime as _lq_datetime
from pathlib import Path
from types import SimpleNamespace as _LqNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import launch_queue as _lq_mine  # noqa: E402

_LQ_ROOT = Path(__file__).resolve().parents[2]
_LQ_BIN = _LQ_ROOT / "bin"
_LQ_CONSTS = ("QUEUE_FILE", "QUEUE_STATUS_FILE", "QUEUE_LINE_MAX", "QUEUE_STALE_SECONDS", "QUEUE_CLOUD_LANE", "QUEUE_REFUSED",
              "QUEUE_KINDS", "QUEUE_KEYS", "QUEUE_STATES", "QUEUE_GONE")
_LQ_FUNCS = ("queue_append", "queue_lines", "queue_epoch", "queue_fold", "queue_view", "queue_age", "queue_note", "queue_add",
             "queue_change", "queue_hash", "queue_list_lines")
_LQ_NOW = 1700000000.0


def _lq_load_path(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _lq_pick(path, names):
    text = path.read_text()
    found = {}
    for node in ast.parse(text).body:
        if isinstance(node, ast.FunctionDef):
            name = node.name
        elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
        else:
            continue
        if name in names:
            found[name] = ast.get_source_segment(text, node)
    return found


def _lq_real():
    class QueueError(ValueError):
        pass

    record_json = _lq_load_path("record_json_real", _LQ_BIN / "record_json.py")
    decision_core = _lq_load_path("decision_core_real", _LQ_BIN / "decision_core.py")
    ns = {"json": json, "os": os, "re": re, "datetime": _lq_datetime, "Path": Path, "FactError": QueueError,
          "load_module": lambda name: record_json, "iso": decision_core.iso}
    sources = _lq_pick(_LQ_BIN / "switchboard" / "launch_queue.py", _LQ_CONSTS + _LQ_FUNCS)
    for name in _LQ_CONSTS + _LQ_FUNCS:
        assert name in sources, name
        exec(compile(sources[name], name, "exec"), ns)
    ns["QueueError"] = QueueError
    return _LqNamespace(**{k: ns[k] for k in _LQ_CONSTS + _LQ_FUNCS + ("QueueError",)})


def _lq_mine_ns():
    return _LqNamespace(**{k: getattr(_lq_mine, k) for k in _LQ_CONSTS + _LQ_FUNCS + ("QueueError",)})


class _LqAudit:
    def __init__(self):
        self.rows = []

    def append(self, *args):
        self.rows.append(args)


def _lq_snapshot(state):
    out = {}
    for name in ("launch-queue.jsonl", "launch-queue.status.jsonl"):
        path = Path(state) / name
        out[name] = (path.read_bytes(), oct(path.stat().st_mode & 0o777)) if path.exists() else None
    return out


def _lq_clean(value, state):
    return json.loads(json.dumps(value, default=repr).replace(str(state), "<state>"))


def _lq_run(impl, state, steps):
    """Each step: (label, callable(impl, state, audit)); the result is the value or the exception, plus the file bytes."""
    audit = _LqAudit()
    out = []
    for label, step in steps:
        try:
            got = ["ok", step(impl, str(state), audit)]
        except Exception as exc:   # the refusal is part of the behaviour
            got = ["raised", type(exc).__name__, str(exc).replace(str(state), "<state>")]
        out.append((label, _lq_clean(got, state), _lq_snapshot(state), _lq_clean(audit.rows, state)))
    return out


def _lq_fields(**more):
    base = {"name": "widget-1", "kind": "tester", "ask": 7, "brief_file": "/home/user/brief.md"}
    base.update(more)
    return base


def _lq_add(**more):
    return lambda i, s, a: i.queue_add(s, "lane-a", _lq_fields(**more), _LQ_NOW)


def _lq_raw(name, data):
    def step(i, s, a):
        fd = os.open(os.path.join(s, name), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.write(fd, data)
        finally:
            os.close(fd)
    return step


def _lq_steps():
    q, st = "launch-queue.jsonl", "launch-queue.status.jsonl"
    full = _lq_fields(name="full-1", kind="builder", plan_issue="acme-org/widget-service#2", base_branch="main", wip_branch="wip/x",
                      role="builder", reports_to="lane-a", shape="s", idle=5, hard=9, priority=3, plan_hash_full="a" * 64,
                      approved_by="p", approved_at="2023-11-14T00:00:00Z", until="2023-11-15T00:00:00Z", extra="dropped", repo=None)
    steps = [
        ("view-missing", lambda i, s, a: i.queue_view(s, _LQ_NOW)),
        ("list-missing", lambda i, s, a: i.queue_list_lines(s, _LQ_NOW)),
        ("add-plain", _lq_add()),
        ("add-dup", _lq_add()),
        ("add-full", lambda i, s, a: i.queue_add(s, "lane-b", full, _LQ_NOW + 5)),
        ("add-bare-issue-no-repo", lambda i, s, a: i.queue_add(s, "lane-b", _lq_fields(name="b2", kind="builder", plan_issue="12"), _LQ_NOW)),
        ("add-bare-issue-repo", lambda i, s, a: i.queue_add(s, "lane-b", _lq_fields(name="b3", kind="builder", plan_issue="12", repo="acme-org/widget-service"), _LQ_NOW + 1)),
        ("add-bad-plan", lambda i, s, a: i.queue_add(s, "lane-b", _lq_fields(name="b4", kind="builder", plan_issue="nope"), _LQ_NOW)),
        ("add-bad-kind", _lq_add(name="k1", kind="wizard")),
        ("add-no-ask", _lq_add(name="k2", ask=None)),
        ("add-bad-name", _lq_add(name="-bad name")),
        ("add-bad-brief", _lq_add(name="k3", brief_file="rel.md")),
        ("add-too-long", _lq_add(name="long-1", ask=8, role="x" * 2100)),
        ("add-priority-equal", lambda i, s, a: i.queue_add(s, "lane-a", _lq_fields(name="eq-1", ask=9, priority=5), _LQ_NOW + 2)),
        ("add-priority-eq-2", lambda i, s, a: i.queue_add(s, "lane-a", _lq_fields(name="eq-2", ask=10, priority=5), _LQ_NOW + 2)),
        ("raw-bad", _lq_raw(q, b"not json\n")),
        ("raw-blank", _lq_raw(q, b"   \n\n")),
        ("raw-binary", _lq_raw(q, b"\xff\xfe\x00{\n")),
        ("raw-long", _lq_raw(q, b'{"id":"z","name":"' + b"x" * 2100 + b'"}\n')),
        ("raw-deep", _lq_raw(q, b'{"id":"z"' + b',"a":' + b"[" * 70 + b"]" * 70 + b"}\n")),
        ("raw-no-name", _lq_raw(q, b'{"id":"nn"}\n')),
        ("raw-list", _lq_raw(q, b"[1]\n")),
        ("raw-readd-other-lane", _lq_raw(q, b'{"id":"q-20231114-221320-7","name":"again","lane":"lane-z"}\n')),
        ("raw-bad-status", _lq_raw(st, b"{\n")),
        ("view", lambda i, s, a: i.queue_view(s, _LQ_NOW + 10)),
        ("fold", lambda i, s, a: i.queue_fold(s)),
        ("lines-tail", lambda i, s, a: i.queue_lines(os.path.join(s, q), ("id",), tail=300)),
        ("lines-tail-big", lambda i, s, a: i.queue_lines(os.path.join(s, q), ("id",), tail=10 ** 7)),
        ("lines-dir", lambda i, s, a: i.queue_lines(s, ("id",))),
        ("change-priority", lambda i, s, a: i.queue_change(s, "lane-a", "q-20231114-221320-7", "priority", _LQ_NOW + 20, a, number=1)),
        ("change-priority-bad", lambda i, s, a: i.queue_change(s, "lane-a", "q-20231114-221320-7", "priority", _LQ_NOW + 20, a, number=101)),
        ("change-wrong-lane", lambda i, s, a: i.queue_change(s, "lane-x", "q-20231114-221320-7", "cancel", _LQ_NOW + 20, a)),
        ("change-unknown", lambda i, s, a: i.queue_change(s, "lane-a", "nope", "cancel", _LQ_NOW + 20, a)),
        ("change-no-audit", lambda i, s, a: i.queue_change(s, "lane-a", "q-20231114-221320-7", "priority", _LQ_NOW + 21, None, number=2)),
        ("note-queued", lambda i, s, a: i.queue_note(s, "q-20231114-221320-7", "queued", _LQ_NOW + 30)),
        ("note-waiting", lambda i, s, a: i.queue_note(s, "q-20231114-221320-7", "waiting", _LQ_NOW + 31, reason="slots")),
        ("note-refused", lambda i, s, a: i.queue_note(s, "q-20231114-221320-7", "refused", _LQ_NOW + 32, reason="hash")),
        ("change-refused-note", lambda i, s, a: i.queue_change(s, "lane-a", "q-20231114-221320-7", "priority", _LQ_NOW + 33, a, number=4)),
        ("view-refused-skipped", lambda i, s, a: i.queue_view(s, _LQ_NOW + 40)),
        ("add-after-refused", _lq_add(name="again", ask=11)),
        ("note-stale", lambda i, s, a: i.queue_note(s, "q-20231114-221325-12", "stale", _LQ_NOW + 41)),
        ("note-launched", lambda i, s, a: i.queue_note(s, "q-20231114-221325-12", "launched", _LQ_NOW + 42, pod="pod-1")),
        ("note-superseded", lambda i, s, a: i.queue_note(s, "q-20231114-221321-9", "superseded", _LQ_NOW + 43)),
        ("note-finished", lambda i, s, a: i.queue_note(s, "q-20231114-221322-10", "finished", _LQ_NOW + 44)),
        ("view-gone-hidden", lambda i, s, a: i.queue_view(s, _LQ_NOW + 50)),
        ("change-cancel", lambda i, s, a: i.queue_change(s, "lane-a", "q-20231114-221320-7", "cancel", _LQ_NOW + 60, a)),
        ("change-cancel-again", lambda i, s, a: i.queue_change(s, "lane-a", "q-20231114-221320-7", "cancel", _LQ_NOW + 61, a)),
    ]
    for label, delta in (("age-before", 7200), ("age-at", 7200 + 5), ("age-after", 7200 + 6), ("until-at", 86400), ("until-after", 86401 + 5),
                         ("minutes", 3000), ("hours", 20000)):
        steps.append((label, lambda i, s, a, d=delta: i.queue_list_lines(s, _LQ_NOW + d)))
        steps.append((label + "-view", lambda i, s, a, d=delta: [(x["id"], x["age"], x["stale"], x["skipped"], x["order"]) for x in i.queue_view(s, _LQ_NOW + d)[0]]))
    for label, value in (("sha", "sha256:" + "ab" * 32), ("bare", "ab" * 32), ("upper", "AB" * 32), ("short", "abc"), ("none", None),
                         ("int", 5), ("prefix-only", "sha256:"), ("trailing-newline", "ab" * 32 + "\n")):
        steps.append(("hash-" + label, lambda i, s, a, v=value: i.queue_hash(v)))
    for label, value in (("z", "2023-11-14T22:13:20Z"), ("offset", "2023-11-14T22:13:20+00:00"), ("bad", "x"), ("none", None)):
        steps.append(("epoch-" + label, lambda i, s, a, v=value: i.queue_epoch(v)))
    steps.append(("age-fn", lambda i, s, a: [i.queue_age(n) for n in (-5, 0, 59, 60, 7199, 7200, 90000)]))
    return steps


class TestFleetkitLaunchQueueParity(unittest.TestCase):
    def _run_both(self):
        steps = _lq_steps()
        with tempfile.TemporaryDirectory() as one, tempfile.TemporaryDirectory() as two:
            return _lq_run(_lq_real(), one, steps), _lq_run(_lq_mine_ns(), two, steps)

    def test_every_step_matches_the_real_code(self):
        real, mine = self._run_both()
        self.assertEqual(len(real), len(mine))
        for a, b in zip(real, mine):
            self.assertEqual(a, b, a[0])

    def test_the_scenario_reaches_the_interesting_states(self):
        real, _ = self._run_both()
        got = {label: value for label, value, _, _ in real}
        self.assertEqual(got["add-dup"][0], "raised")
        self.assertEqual(got["add-too-long"][0], "raised")
        self.assertEqual(got["change-refused-note"][0], "ok")
        self.assertTrue(got["change-refused-note"][1].startswith("note: "))
        self.assertEqual(got["add-plain"][0], "ok")
        files = real[-1][2]
        self.assertEqual(files["launch-queue.jsonl"][1], "0o600")
        self.assertEqual(files["launch-queue.status.jsonl"][1], "0o600")

    def test_drift_of_the_real_results_is_detected(self):
        real, mine = self._run_both()
        tampered = [(label, value, files, audit) for label, value, files, audit in mine]
        label, value, files, audit = tampered[2]
        tampered[2] = (label, ["ok", "other"], files, audit)
        self.assertNotEqual(real, tampered)

    def test_parse_bounded_matches_the_real_one(self):
        real = _lq_load_path("record_json_real2", _LQ_BIN / "record_json.py").parse_bounded
        for text in ("{}", "[1,2]", "[" * 64 + "]" * 64, "[" * 65 + "]" * 65, '{"a":"[[["}', "nope", "", '"\\"[["'):
            try:
                want = ["ok", real(text)]
            except ValueError as exc:
                want = ["err", str(exc)]
            try:
                got = ["ok", _lq_mine.parse_bounded(text)]
            except ValueError as exc:
                got = ["err", str(exc)]
            self.assertEqual(want[0], got[0], text)
            if want[0] == "err":
                self.assertEqual(want[1].split(":")[0][:6], got[1].split(":")[0][:6])
            else:
                self.assertEqual(want, got)

    def test_the_real_constants_are_equal(self):
        real = _lq_real()
        for name in _LQ_CONSTS:
            self.assertEqual(getattr(real, name), getattr(_lq_mine, name), name)


class TestFleetkitLaunchQueueHygiene(unittest.TestCase):
    def test_imports_are_the_stdlib_core_and_reminders_only(self):
        path = _LQ_ROOT / "fleetkit" / "switchboard" / "launch_queue.py"
        text = path.read_text()
        stdlib = set(sys.stdlib_module_names) if hasattr(sys, "stdlib_module_names") else {"__future__", "json", "os", "re", "datetime", "pathlib"}
        for node in ast.walk(ast.parse(text)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module] if isinstance(node, ast.ImportFrom) else []
            for name in names:
                top = name.split(".")[0]
                if top == "fleetkit":
                    self.assertTrue(name.startswith("fleetkit.core") or name in ("fleetkit.switchboard.reminders", "fleetkit.switchboard.reminders_store"), name)
                else:
                    self.assertIn(top, stdlib, name)

    def test_no_environment_logging_or_processes(self):
        text = (_LQ_ROOT / "fleetkit" / "switchboard" / "launch_queue.py").read_text()
        for word in ("environ", "logging", "subprocess", "time.time", "datetime.now", "utcnow"):
            self.assertNotIn(word, text)

    def test_the_stdlib_shadowing_name_is_not_used(self):
        self.assertFalse((_LQ_ROOT / "fleetkit" / "switchboard" / "queue.py").exists())


if __name__ == "__main__":
    unittest.main()
