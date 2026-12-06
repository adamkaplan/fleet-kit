"""fleetkit.switchboard.reminders_rearm: parity with the legacy bodies in bin/switchboard/reminders.py (parsed with ast, never
imported), and the daemon's cutover wrappers."""
from __future__ import annotations

import ast
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import contextmanager, redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import reminders as rra_reminders  # noqa: E402
from fleetkit.switchboard import reminders_rearm as rra_mine  # noqa: E402

RRA_ROOT = Path(__file__).resolve().parents[2]
RRA_SRC = (RRA_ROOT / "bin" / "switchboard" / "reminders.py").read_text()
RRA_LEGACY = ("_legacy_rearm_item", "_legacy_note_self_wake", "_legacy_write_text_atomic")
RRA_WRAPPED = ("rearm_item", "note_self_wake", "write_text_atomic")


def rra_segment(name):
    for node in ast.parse(RRA_SRC).body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.get_source_segment(RRA_SRC, node)
    raise AssertionError(name)


def rra_safe_read(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def rra_namespace(ids):
    class RraUuid:
        @staticmethod
        def uuid4():
            return type("U", (), {"hex": ids() + "ffff"})()

    @contextmanager
    def lock(state_dir):
        with rra_mine.reminders_lock(state_dir):
            yield

    ns = {"json": json, "os": os, "Path": Path, "uuid": RraUuid, "GRID_SECONDS": 900, "SELF_WAKE_FILE": "self-wakes.json",
          "_is_number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
          "next_tick": rra_reminders.next_tick, "reminders_lock": lock, "read_record_file": rra_safe_read}
    for name in RRA_LEGACY:
        exec(compile(rra_segment(name), name, "exec"), ns)
    ns["write_text_atomic"] = ns["_legacy_write_text_atomic"]
    return ns


def rra_seq():
    box = [0]

    def nxt():
        box[0] += 1
        return "%012x" % box[0]
    return nxt


class RraParity(unittest.TestCase):
    def test_rearm_item_table(self):
        items = [{"id": "a", "to": "w", "at": 1000, "text": "t", "every": 900, "key": "k", "from": "w"},
                 {"id": "b", "to": "w", "at": 1000.5, "text": "t", "every": 1800},
                 {"id": "c", "to": "w", "at": 1000, "text": "t", "every": 899},
                 {"id": "d", "to": "w", "at": 1000, "text": "t", "every": True},
                 {"id": "e", "to": "w", "at": 1000, "text": "t", "every": "900"},
                 {"id": "f", "to": "w", "at": 1000, "text": "t"},
                 {"id": "g", "to": "w", "at": 0, "text": "t", "every": 86400}]
        for item in items:
            for now in (0, 999, 1000, 1800.5, 99999):
                ns = rra_namespace(rra_seq())
                want = ns["_legacy_rearm_item"](item, now)
                self.assertEqual(rra_mine.rearm_item(item, now, new_id=rra_seq()), want, (item, now))
                if want:
                    self.assertEqual(rra_mine.rearm_item(item, now)["at"], want["at"])
                    self.assertEqual(len(rra_mine.rearm_item(item, now)["id"]), 12)

    def test_prune_and_note_self_wake(self):
        stale = {"a": {"at": 1}, "b": {"at": 5000}, "c": {"at": True}, "d": "x", "e": {"at": 2000}, "f": {}}
        for known in (stale, {}, [], None, "text", {"w": {"at": 4000}}):
            for now in (0, 2000, 2799, 2800, 4999, 9000):
                for first in (False, True):
                    with tempfile.TemporaryDirectory() as one, tempfile.TemporaryDirectory() as two:
                        if known is not None:
                            for d in (one, two):
                                (Path(d) / "self-wakes.json").write_text(json.dumps(known))
                        ns = rra_namespace(rra_seq())
                        ns["_legacy_note_self_wake"](one, "w", now)
                        rra_mine.note_self_wake(two, "w", now, rra_safe_read)
                        a, b = (Path(d) / "self-wakes.json" for d in (one, two))
                        self.assertEqual(a.read_bytes(), b.read_bytes(), (known, now))
                        self.assertEqual(a.stat().st_mode & 0o777, b.stat().st_mode & 0o777)
                        self.assertEqual(sorted(os.listdir(one)), sorted(os.listdir(two)))
                        if not first:
                            break

    def test_write_text_atomic_modes_and_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            for kind, fn in (("real", rra_namespace(rra_seq())["_legacy_write_text_atomic"]), ("new", rra_mine.write_text_atomic)):
                path = Path(tmp) / (kind + ".json")
                fn(path, "hello")
                fn(path, "again")
                self.assertEqual((path.read_text(), path.stat().st_mode & 0o777), ("again", 0o600))
                self.assertEqual(sorted(p for p in os.listdir(tmp) if p.endswith(".tmp")), [])
                temp = Path(tmp) / ("%s.json.%d.tmp" % (kind, os.getpid()))
                os.symlink(str(Path(tmp) / "elsewhere"), str(temp))
                with self.assertRaises(OSError):
                    fn(path, "x")
                self.assertFalse(Path(tmp, "elsewhere").exists())
                temp.unlink()

    def test_a_failing_write_leaves_no_temp_and_the_old_file(self):
        def boom(path, text):
            raise OSError("disk")
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "self-wakes.json").write_text("{}")
            with self.assertRaises(OSError):
                rra_mine.note_self_wake(tmp, "w", 10, rra_safe_read, write=boom)
            self.assertEqual((Path(tmp) / "self-wakes.json").read_text(), "{}")


class RraCutover(unittest.TestCase):
    def namespace(self, mod):
        ns = {"json": json, "os": os, "Path": Path, "uuid": __import__("uuid"), "ReminderError": rra_reminders.ReminderError,
              "_FLEETKIT_REMINDERS_REARM": [], "next_tick": rra_reminders.next_tick, "read_record_file": rra_safe_read,
              "reminders_lock": rra_mine.reminders_lock, "SELF_WAKE_FILE": "self-wakes.json", "GRID_SECONDS": 900,
              "_is_number": rra_reminders._is_number, "_fleetkit_note": lambda n, e: sys.stderr.write("note %s %s\n" % (n, e)),
              "_fleetkit_import": lambda cache, modname, probe: mod}
        wanted = RRA_LEGACY + RRA_WRAPPED + ("_via_fleetkit_rearm",)
        for node in ast.parse(RRA_SRC).body:
            if isinstance(node, ast.FunctionDef) and node.name in wanted:
                exec(compile(ast.get_source_segment(RRA_SRC, node), node.name, "exec"), ns)
        return ns

    def test_delegates_when_fleetkit_answers(self):
        ns = self.namespace(rra_mine)
        item = {"id": "a", "to": "w", "at": 1000, "text": "t", "every": 900}
        got = ns["rearm_item"](item, 1000)
        self.assertEqual((got["at"], got["created"], len(got["id"])), (float(rra_reminders.next_tick(1000, 900, 1000)), 1000.0, 12))

    def test_absent_fleetkit_uses_the_legacy_body(self):
        ns = self.namespace(None)
        item = {"id": "a", "to": "w", "at": 1000, "text": "t", "every": 900}
        self.assertEqual(ns["rearm_item"](item, 1000)["at"], float(rra_reminders.next_tick(1000, 900, 1000)))
        with tempfile.TemporaryDirectory() as tmp:
            ns["note_self_wake"](tmp, "w", 5)
            self.assertEqual(json.loads((Path(tmp) / "self-wakes.json").read_text()), {"w": {"at": 5.0}})

    def test_a_fleetkit_failure_writes_one_line_and_the_legacy_body_answers(self):
        class Broken:
            @staticmethod
            def rearm_item(*a, **k):
                raise RuntimeError("boom")
        ns = self.namespace(Broken)
        err = io.StringIO()
        with redirect_stderr(err):
            got = ns["rearm_item"]({"id": "a", "to": "w", "at": 1000, "text": "t", "every": 900}, 1000)
        self.assertEqual(got["at"], float(rra_reminders.next_tick(1000, 900, 1000)))
        self.assertEqual(err.getvalue().count("\n"), 1)
        self.assertIn("boom", err.getvalue())

    def test_a_fleetkit_refusal_becomes_the_daemons_error_without_the_legacy_body(self):
        class Refuses:
            ReminderError = rra_reminders.ReminderError

            @staticmethod
            def rearm_item(*a, **k):
                raise rra_reminders.ReminderError("refused")
        self.assertIs(rra_mine.ReminderError, rra_reminders.ReminderError)
        ns = self.namespace(Refuses)
        ns["ReminderError"] = type("RraDaemonError", (ValueError,), {})
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(ns["ReminderError"]) as ctx:
            ns["rearm_item"]({"id": "a", "to": "w", "at": 1000, "text": "t", "every": 900}, 1000)
        self.assertEqual(str(ctx.exception), "refused")
        self.assertEqual(err.getvalue(), "")

    def test_each_real_wrapper_routes_through_the_fleetkit_wrapper_under_its_own_name(self):
        funcs = {n.name: n for n in ast.parse(RRA_SRC).body if isinstance(n, ast.FunctionDef)}
        for name in RRA_WRAPPED:
            calls = [c for c in ast.walk(funcs[name]) if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "_via_fleetkit_rearm"]
            self.assertEqual(len(calls), 1, name)
            first, second = calls[0].args[0], calls[0].args[1]
            self.assertEqual((first.value, second.id), (name, "_legacy_" + name))


class RraHygiene(unittest.TestCase):
    def test_imports_stay_in_the_allowed_layers(self):
        text = (RRA_ROOT / "fleetkit" / "switchboard" / "reminders_rearm.py").read_text()
        for node in ast.walk(ast.parse(text)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else (
                [node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
            for name in names:
                if name.split(".")[0] == "fleetkit":
                    self.assertTrue(name.startswith("fleetkit.switchboard.reminders"), name)
                else:
                    allowed = sys.stdlib_module_names if hasattr(sys, "stdlib_module_names") else ("__future__", "json", "os", "uuid", "pathlib")
                    self.assertIn(name.split(".")[0], allowed, name)
        for word in ("environ", "logging", "subprocess", "time.time"):
            self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
