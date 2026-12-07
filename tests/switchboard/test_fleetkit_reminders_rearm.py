"""fleetkit.switchboard.reminders_rearm: the answers of the deleted legacy bodies of rearm_item and note_self_wake (tests/switchboard/golden/reminders_m3.json),
write_text_atomic's file behaviour, and the daemon's direct delegation (the real `_fleetkit_rearm_direct` and public functions, executed from the source)."""
from __future__ import annotations

import ast
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import reminders as rra_reminders  # noqa: E402
from fleetkit.switchboard import reminders_rearm as rra_mine  # noqa: E402

RRA_ROOT = Path(__file__).resolve().parents[2]
RRA_SRC = (RRA_ROOT / "bin" / "switchboard" / "reminders.py").read_text()
RRA_GOLDEN = json.loads((RRA_ROOT / "tests" / "switchboard" / "golden" / "reminders_m3.json").read_text())
RRA_WRAPPED = ("rearm_item", "note_self_wake", "write_text_atomic")


def rra_safe_read(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


class RraParity(unittest.TestCase):
    def test_rearm_item_equals_the_golden(self):
        gold = RRA_GOLDEN["rearm_item"]
        cases = [(item, now) for item in gold["items"] for now in gold["nows"]]
        self.assertEqual(len(cases), len(gold["results"]))
        for (item, now), want in zip(cases, gold["results"]):
            self.assertEqual(rra_mine.rearm_item(item, now, new_id=lambda: gold["id"]), want, (item, now))
            if want:
                got = rra_mine.rearm_item(item, now)
                self.assertEqual((got["at"], len(got["id"])), (want["at"], 12))

    def test_note_self_wake_writes_the_golden_bytes(self):
        gold = RRA_GOLDEN["note_self_wake"]
        cases = [(known, now) for known in gold["knowns"] for now in gold["nows"]]
        self.assertEqual(len(cases), len(gold["results"]))
        for (known, now), want in zip(cases, gold["results"]):
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "self-wakes.json"
                if known is not None:
                    path.write_text(json.dumps(known))
                rra_mine.note_self_wake(tmp, "w", now, rra_safe_read)
                self.assertEqual({"text": path.read_text(), "mode": path.stat().st_mode & 0o777, "files": sorted(os.listdir(tmp))}, want, (known, now))

    def test_write_text_atomic_modes_and_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "new.json"
            rra_mine.write_text_atomic(path, "hello")
            rra_mine.write_text_atomic(path, "again")
            self.assertEqual((path.read_text(), path.stat().st_mode & 0o777), ("again", 0o600))
            self.assertEqual(sorted(p for p in os.listdir(tmp) if p.endswith(".tmp")), [])
            temp = Path(tmp) / ("new.json.%d.tmp" % os.getpid())
            os.symlink(str(Path(tmp) / "elsewhere"), str(temp))
            with self.assertRaises(OSError):
                rra_mine.write_text_atomic(path, "x")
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
              "_FLEETKIT_REMINDERS_REARM": [], "read_record_file": rra_safe_read, "_fleetkit_import": lambda cache, modname, probe: mod}
        wanted = RRA_WRAPPED + ("_fleetkit_rearm_direct", "_fleetkit_required")
        for node in ast.parse(RRA_SRC).body:
            if isinstance(node, ast.FunctionDef) and node.name in wanted:
                exec(compile(ast.get_source_segment(RRA_SRC, node), node.name, "exec"), ns)
        return ns

    def test_delegates_to_fleetkit_with_no_stderr(self):
        ns = self.namespace(rra_mine)
        item = {"id": "a", "to": "w", "at": 1000, "text": "t", "every": 900}
        err = io.StringIO()
        with redirect_stderr(err), tempfile.TemporaryDirectory() as tmp:
            got = ns["rearm_item"](item, 1000)
            ns["note_self_wake"](tmp, "w", 5)
            self.assertEqual(json.loads((Path(tmp) / "self-wakes.json").read_text()), {"w": {"at": 5.0}})
        self.assertEqual((got["at"], got["created"], len(got["id"])), (float(rra_reminders.next_tick(1000, 900, 1000)), 1000.0, 12))
        self.assertEqual(err.getvalue(), "")

    def test_absent_fleetkit_fails_loudly_and_writes_nothing(self):
        ns = self.namespace(None)
        with tempfile.TemporaryDirectory() as tmp, redirect_stderr(io.StringIO()) as err:
            for name, args in (("rearm_item", ({"id": "a", "at": 1000, "every": 900}, 1000)), ("note_self_wake", (tmp, "w", 5)),
                               ("write_text_atomic", (Path(tmp) / "x", "t"))):
                with self.assertRaises(ImportError) as ctx:
                    ns[name](*args)
                self.assertIn("fleetkit/", str(ctx.exception), name)
            self.assertEqual(os.listdir(tmp), [])
        self.assertEqual(err.getvalue(), "")

    def test_a_fleetkit_failure_propagates_with_its_own_type_and_no_fallback(self):
        class Broken:
            @staticmethod
            def rearm_item(*a, **k):
                raise RuntimeError("boom")
        ns = self.namespace(Broken)
        with redirect_stderr(io.StringIO()) as err, self.assertRaises(RuntimeError) as ctx:
            ns["rearm_item"]({"id": "a", "to": "w", "at": 1000, "text": "t", "every": 900}, 1000)
        self.assertEqual(str(ctx.exception), "boom")
        self.assertEqual(err.getvalue(), "")

    def test_a_fleetkit_refusal_becomes_the_daemons_error(self):
        class Refuses:
            ReminderError = rra_reminders.ReminderError

            @staticmethod
            def rearm_item(*a, **k):
                raise rra_reminders.ReminderError("refused")
        self.assertIs(rra_mine.ReminderError, rra_reminders.ReminderError)
        ns = self.namespace(Refuses)
        ns["ReminderError"] = type("RraDaemonError", (ValueError,), {})
        with redirect_stderr(io.StringIO()) as err, self.assertRaises(ns["ReminderError"]) as ctx:
            ns["rearm_item"]({"id": "a", "to": "w", "at": 1000, "text": "t", "every": 900}, 1000)
        self.assertEqual(str(ctx.exception), "refused")
        self.assertEqual(err.getvalue(), "")

    def test_no_legacy_body_or_fallback_is_left(self):
        funcs = {n.name: n for n in ast.parse(RRA_SRC).body if isinstance(n, ast.FunctionDef)}
        self.assertFalse([n for n in funcs if n.startswith("_legacy_") and n[len("_legacy_"):] in RRA_WRAPPED])
        for name in RRA_WRAPPED:
            calls = [c for c in ast.walk(funcs[name]) if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "_fleetkit_rearm_direct"]
            self.assertEqual(len(calls), 1, name)
            self.assertEqual(calls[0].args[0].value, name)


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
