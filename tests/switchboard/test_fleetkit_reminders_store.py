"""fleetkit.switchboard.reminders_store: parity with the real store in bin/switchboard/reminders.py (parsed with ast, never imported)."""
from __future__ import annotations

import ast
import contextlib
import fcntl
import importlib.util
import json
import os
import re
import sys
import tempfile
import unittest
import uuid
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import reminders_store as mine  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
BIN = ROOT / "bin"
FUNCS = ("reminders_lock", "read_reminders", "write_reminders", "add_reminder", "remove_reminders", "cancel_chain",
         "drop_superseded_item", "DROP_HOOK")


def _pick(path, names):
    text = path.read_text()
    found = {}
    for node in ast.parse(text).body:
        name = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name in names and name not in found:
            found[name] = ast.get_source_segment(text, node)
        if name and name.startswith("_legacy_") and name[len("_legacy_"):] in names:   # S6f-1a/b: the daemon's public name is a wrapper; the parity is against the legacy body
            found[name[len("_legacy_"):]] = ast.get_source_segment(text, node).replace("def " + name + "(", "def " + name[len("_legacy_"):] + "(", 1)
    return found


def _record_json():
    spec = importlib.util.spec_from_file_location("record_json_real", str(BIN / "record_json.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def real_namespace():
    class FactError(Exception):
        pass

    class Loader:
        parse_bounded = staticmethod(_record_json().parse_bounded)

    ns = {"json": json, "os": os, "fcntl": fcntl, "uuid": uuid, "Path": Path, "contextmanager": contextmanager,
          "FactError": FactError, "load_module": lambda name: Loader, "self_poll_chain": lambda *a: None}
    sources = {}
    sources.update(_pick(BIN / "switchboard" / "reminders.py", FUNCS + ("ReminderError",)))
    sources.update(_pick(BIN / "switchboard" / "handoff.py", ("REMINDERS", "REMINDER_LOCK")))
    sources.update(_pick(BIN / "fleet-switchboard", ("_is_number",)))
    for name in ("REMINDERS", "REMINDER_LOCK", "_is_number", "ReminderError") + FUNCS:
        assert name in sources, name
        exec(compile(sources[name], name, "exec"), ns)
        if name == "reminders_lock":   # ast takes the def without its decorator
            ns[name] = contextmanager(ns[name])
    return ns


class Seq:
    """A deterministic id source, one per implementation."""
    def __init__(self):
        self.n = 0

    def __call__(self):
        self.n += 1
        return "%012x" % self.n


class Impl:
    """One implementation bound to its own directory and its own id sequence."""
    def __init__(self, kind, state):
        self.kind, self.state, self.seq = kind, state, Seq()
        self.ns = real_namespace() if kind == "real" else None

    def call(self, name, *args, **kw):
        if self.kind == "real":
            fn = self.ns[name]
            with mock.patch.object(uuid, "uuid4", lambda: type("U", (), {"hex": self.seq() + "ffff"})()):
                return fn(self.state, *args, **kw)
        if name == "add_reminder":
            kw["new_id"] = self.seq
        return getattr(mine, name)(self.state, *args, **kw)

    def set_hook(self, fn):
        if self.kind == "real":
            self.ns["DROP_HOOK"] = fn
        else:
            mine.DROP_HOOK = fn


def run(impl, name, *args, **kw):
    try:
        res = ("ok", impl.call(name, *args, **kw))
    except Exception as exc:
        res = ("raised", type(exc).__name__, str(exc).replace(str(impl.state), "<DIR>"))
    path = Path(impl.state) / "reminders.json"
    snap = (path.read_bytes(), path.stat().st_mode & 0o777) if path.exists() else None
    return res, snap


class Pair(unittest.TestCase):
    def setUp(self):
        self.tmp = [tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()]
        for t in self.tmp:
            self.addCleanup(t.cleanup)
        self.real, self.new = Impl("real", self.tmp[0].name), Impl("new", self.tmp[1].name)
        self.addCleanup(self.new.set_hook, None)

    def both(self, name, *args, **kw):
        a, b = run(self.real, name, *args, **kw), run(self.new, name, *args, **kw)
        self.assertEqual(a, b, name)
        return a

    def put(self, text):
        for t in self.tmp:
            (Path(t.name) / "reminders.json").write_text(text)


class TestFleetkitRemindersStore(Pair):
    def test_add_every_field_combination(self):
        res, snap = self.both("add_reminder", "w1", 2000, 1000, "hello")
        self.assertEqual(snap[1], 0o600)
        full = dict(issue=5, sender="boss", repo="acme-org/widget-service", condition={"while_running": True},
                    key="k", wake_class="sweep", ttl="60", every="900")
        self.both("add_reminder", "w2", 3000.5, 1000, "full", **full)
        for k in full:
            self.both("add_reminder", "w3", 3000, 1000, "one", **{k: full[k]})
        self.both("add_reminder", "w3", 3000, 1000, "zero", ttl="0", every=0)

    def test_add_refusals(self):
        self.both("add_reminder", " ", 1, 1, "x")
        self.both("add_reminder", None, 1, 1, "x")
        self.both("add_reminder", "w", 1, 1, "  ")

    def test_key_replacement(self):
        self.both("add_reminder", "w", 2000, 1000, "a", sender="s1", key="k")
        self.both("add_reminder", "w", 2000, 1000, "b", sender="s1", key="k")
        self.both("add_reminder", "w", 2000, 1000, "c", sender="s2", key="k")
        self.both("add_reminder", "w", 2000, 1000, "d", sender="s1", key="other")
        self.both("add_reminder", "w", 2000, 1000, "e", key="k")
        self.both("add_reminder", "w", 2000, 1000, "f", sender="  ", key="k")
        self.both("add_reminder", "w", 2000, 1000, "g", sender="s1", key="k")
        self.both("add_reminder", "w", 2000, 5000, "h", sender="s1", key="k")   # the earlier ones already fired

    def test_read_cases(self):
        self.assertEqual(self.both("read_reminders")[0], ("ok", []))
        good = {"id": "a", "to": "w", "at": 1, "text": "t"}
        cases = ['{"reminders": []}', "{not json", "[]", '{"reminders": {}}', '{"reminders": [1]}',
                 json.dumps({"reminders": [{"id": "a", "to": "w", "at": 1}]}),
                 json.dumps({"reminders": [{"id": "a", "to": "w", "at": True, "text": "t"}]}),
                 json.dumps({"reminders": [dict(good, condition=[1])]}),
                 json.dumps({"reminders": [dict(good, condition=None)]}),
                 json.dumps({"reminders": [good]}), "[" * 70 + "]" * 70, '{"a": "' + "[" * 80 + '"}', ""]
        for text in cases:
            self.put(text)
            self.both("read_reminders")

    def test_remove_and_cancel(self):
        for i, (sender, key) in enumerate([("s", "k"), ("s", "k"), ("t", "k"), ("s", "z"), (None, "k")]):
            self.both("add_reminder", "w", 2000 + i, 1000, "x%d" % i, sender=sender, key=key)
        self.both("remove_reminders", ["nothing"])
        self.both("remove_reminders", ["%012x" % 3])
        self.both("cancel_chain", "", "k")
        self.both("cancel_chain", "  ", "k")
        self.both("cancel_chain", "s", "")
        self.both("cancel_chain", "u", "k")
        self.both("cancel_chain", "s", "k")
        self.both("remove_reminders", ["%012x" % 4, "%012x" % 5, "%012x" % 3])
        self.both("remove_reminders", ["%012x" % 4])

    def test_drop_superseded(self):
        for i in range(3):
            self.both("add_reminder", "w", 2000, 1000, "x%d" % i)
        calls = []
        for impl in (self.real, self.new):
            impl.set_hook(lambda: calls.append(1))
        self.both("drop_superseded_item", "%012x" % 1, "%012x" % 2)
        self.assertEqual(len(calls), 2)
        self.both("drop_superseded_item", "%012x" % 2, "absent")
        self.both("drop_superseded_item", "gone", "%012x" % 2)
        self.both("drop_superseded_item", "%012x" % 2, "%012x" % 2)
        self.both("drop_superseded_item", "%012x" % 3, "%012x" % 2)

    def test_default_parser_matches_record_json(self):
        real = _record_json().parse_bounded
        for text in ("[" * 64 + "]" * 64, "[" * 65 + "]" * 65, '{"a": "[[[\\"[["}', "{bad", '"' + "[" * 99 + '"'):
            outs = []
            for fn in (real, mine.parse_bounded):
                try:
                    outs.append(("ok", fn(text)))
                except ValueError as exc:
                    outs.append(("err", str(exc)))
            self.assertEqual(outs[0], outs[1], text[:20])

    def test_default_ids_are_uuid_hex(self):
        item = mine.add_reminder(self.tmp[1].name, "w", 2, 1, "t")
        self.assertRegex(item["id"], r"^[0-9a-f]{12}$")


class TestFleetkitRemindersStoreSafety(Pair):
    def test_failed_write_keeps_old_file_and_no_temp(self):
        self.both("add_reminder", "w", 2000, 1000, "keep")
        before = [(Path(t.name) / "reminders.json").read_bytes() for t in self.tmp]
        with mock.patch.object(os, "replace", side_effect=OSError("boom")):
            res = self.both("add_reminder", "w", 2000, 1000, "lost")
        self.assertEqual(res[0][0], "raised")
        for t, old in zip(self.tmp, before):
            self.assertEqual((Path(t.name) / "reminders.json").read_bytes(), old)
            self.assertEqual([p.name for p in Path(t.name).glob("*.tmp")], [])

    def test_lock_is_reusable_and_private(self):
        for t in self.tmp:
            with mine.reminders_lock(t.name):
                pass
            with mine.reminders_lock(t.name):
                pass

        for t in self.tmp:
            self.assertEqual((Path(t.name) / "reminders.lock").stat().st_mode & 0o777, 0o600)


class TestFleetkitRemindersStoreHygiene(unittest.TestCase):
    def test_imports_and_forbidden_words(self):
        text = (ROOT / "fleetkit" / "switchboard" / "reminders_store.py").read_text()
        std = set(sys.stdlib_module_names) if hasattr(sys, "stdlib_module_names") else None
        for node in ast.walk(ast.parse(text)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else (
                [node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
            for name in names:
                top = name.split(".")[0]
                if top == "fleetkit":
                    self.assertIn(name, ("fleetkit.core", "fleetkit.switchboard.reminders", "__future__")
                                  + tuple("fleetkit.core." + x for x in ("state", "safe_io")), name)
                elif std is not None:
                    self.assertIn(top, std, name)
                else:
                    self.assertIn(top, ("__future__", "fcntl", "json", "os", "uuid", "contextlib", "pathlib"), name)
        for word in ("environ", "logging", "subprocess"):
            self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
