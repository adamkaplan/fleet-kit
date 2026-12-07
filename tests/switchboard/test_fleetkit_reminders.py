"""fleetkit.switchboard.reminders: parity with the real grammar in bin/switchboard/reminders.py (parsed with ast, never imported)."""
from __future__ import annotations

import ast
import hashlib
import json
import re
import sys
import time
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import reminders as mine  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
BIN = ROOT / "bin"
NAMES = ("parse_when", "parse_ttl", "ttl_text", "next_tick", "rearm_item",
         "queue_age", "REMINDER_TTL_MAX", "GRID_SECONDS", "DELAYED_MARK_SECONDS", "ReminderError")
FIXED_ID = "0123456789abcdef"
GOLDEN = json.loads((ROOT / "tests" / "switchboard" / "golden" / "reminders_part2.json").read_text())["grammar"]   # digests taken from the deleted grid_when, parse_every and delayed_text bodies


def golden_digest(value):
    return hashlib.sha256(json.dumps(value, default=repr).encode()).hexdigest()


def _pick(path, names):
    """The source of the named top-level functions, classes and constants of a file, by ast."""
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


def real_namespace():
    class FactError(Exception):   # hand-written: the entry's FactError carries daemon wiring that is not needed here
        pass

    ns = {"re": re, "datetime": datetime, "timezone": timezone, "time": time, "uuid": uuid, "FactError": FactError,
          "decision_core": None}
    sources = {}
    sources.update(_pick(BIN / "switchboard" / "reminders.py", NAMES))
    sources.update(_pick(BIN / "switchboard" / "handoff.py", ("REMINDER_UNITS",)))
    sources.update(_pick(BIN / "decision_core.py", ("iso",)))
    sources.update(_pick(BIN / "fleet-switchboard", ("_is_number",)))
    for name in NAMES + ("REMINDER_UNITS", "iso", "_is_number"):
        assert name in sources, name
        exec(compile(sources[name], name, "exec"), ns)
    return ns


class Fixed:
    hex = FIXED_ID


def outcome(fn, *args, **kw):
    try:
        return ("ok", fn(*args, **kw))
    except Exception as exc:   # compared by type name and message
        return ("raise", type(exc).__name__, str(exc))


class TestFleetkitReminders(unittest.TestCase):
    NOW = 1893456000.0   # 2030-01-01T00:00:00Z

    @classmethod
    def setUpClass(cls):
        cls.real = real_namespace()

    def same(self, name, *args, **kw):
        theirs = outcome(self.real[name], *args, **kw)
        ours = outcome(getattr(mine, name), *args, **kw)
        self.assertEqual(theirs, ours, "%s%r" % (name, args))
        return ours

    def golden(self, key, name, *args):
        ours = outcome(getattr(mine, name), *args)
        self.assertEqual(golden_digest(json.loads(json.dumps(ours))), GOLDEN[key], "%s%r" % (name, args))

    def test_the_constants_match(self):
        for name in ("REMINDER_TTL_MAX", "GRID_SECONDS", "DELAYED_MARK_SECONDS", "REMINDER_UNITS"):
            self.assertEqual(self.real[name], getattr(mine, name), name)

    def test_parse_when(self):
        for text in ("30m", "+2h", "1d", "0m", "5x", "", " 30m ", "2030-01-02T09:00:00Z", "2030-01-02T09:00:00+02:00",
                     "2030-01-02T09:00:00", "garbage", "+1s"):
            self.same("parse_when", text, self.NOW)

    def test_parse_ttl(self):
        for text in ("0s", "1s", "24h", "25h", "999999999d", 30, None, "30m", " 2h ", "1440m", "1441m", "x" * 60):
            self.same("parse_ttl", text)

    def test_ttl_text(self):
        for seconds in (1, 59, 60, 1800, 3600, 5400, 7200, 86400, 0):
            self.same("ttl_text", seconds)

    def test_grid_when(self):
        for text in ("10m", "14m", "15m", "16m", "7h", "1d", "2030-01-01T01:00:00Z", "2030-01-01T01:07:00Z",
                     "2030-01-01T01:00:30Z", "2029-12-31T23:00:00Z", "2030-01-01T01:00:00", "junk"):
            self.golden("grid:%s:0" % text, "grid_when", text, self.NOW)
            self.golden("grid:%s:17" % text, "grid_when", text, self.NOW + 17)

    def test_parse_every(self):
        for text in ("14m", "15m", "20m", "30m", "1h", "2h", "1d", "7d", "junk", "", 15, "1000000m", "0m"):
            self.golden("every:%r" % (text,), "parse_every", text)

    def test_next_tick(self):
        for at in (self.NOW, self.NOW + 900.0, self.NOW - 3600):
            for every in (900, 1800, 86400):
                for now in (self.NOW - 5000, self.NOW, at, at + 1, at + every, self.NOW + 10 ** 6):
                    self.same("next_tick", at, every, now)

    def test_rearm_item_with_an_injected_id(self):
        items = [{"id": "a", "at": self.NOW, "every": 900, "text": "t"}, {"id": "b", "at": self.NOW, "every": 899},
                 {"id": "c", "at": self.NOW}, {"id": "d", "at": self.NOW, "every": True},
                 {"id": "e", "at": self.NOW, "every": 1800.0, "to": "x"}]
        real_uuid = self.real["uuid"]
        fake = type("U", (), {"uuid4": staticmethod(lambda: Fixed())})
        self.real["uuid"] = fake
        try:
            for item in items:
                for now in (self.NOW - 1, self.NOW, self.NOW + 5000):
                    theirs = outcome(self.real["rearm_item"], dict(item), now)
                    ours = outcome(mine.rearm_item, dict(item), now, new_id=lambda: FIXED_ID)
                    self.assertEqual(theirs[0], ours[0])
                    if theirs[1] is not None:
                        self.assertEqual(theirs[1]["id"], FIXED_ID[:12])
                        self.assertEqual(ours[1]["id"], FIXED_ID)
                        self.assertEqual(dict(theirs[1], id=0), dict(ours[1], id=0))
                    else:
                        self.assertIsNone(ours[1])
        finally:
            self.real["uuid"] = real_uuid

    def test_rearm_item_default_id_is_a_12_char_hex(self):
        out = mine.rearm_item({"at": 0.0, "every": 900}, 10)
        self.assertRegex(out["id"], r"^[0-9a-f]{12}$")

    def test_delayed_text(self):
        for sent in (0, 59, 3600, 86399, self.NOW, self.NOW + 45296):
            self.golden("delayed:%r" % (sent,), "delayed_text", "hello\nworld", sent)

    def test_queue_age(self):
        for seconds in (0, 59, 60, 7199, 7200, 86400, -5, -7300):
            self.same("queue_age", seconds)

    def test_a_changed_real_function_fails_the_parity(self):
        """The detector compares results through same(): a doctored real source is caught by the same comparison."""
        real = self.real
        self.real = dict(real)
        try:
            exec(compile("def queue_age(seconds):\n    return '%dm' % (seconds // 60)\n", "x", "exec"), self.real)
            self.same("queue_age", 59)   # unchanged on this input
            for seconds in (7200, -60):
                with self.assertRaises(AssertionError):
                    self.same("queue_age", seconds)
        finally:
            self.real = real

    def test_the_error_is_a_value_error(self):
        self.assertTrue(issubclass(mine.ReminderError, ValueError))

    def test_import_hygiene(self):
        text = (ROOT / "fleetkit" / "switchboard" / "reminders.py").read_text()
        roots = set()
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Import):
                roots.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                roots.add((node.module or "").split(".")[0])
        self.assertLessEqual(roots, {"__future__", "re", "time", "uuid", "datetime", "fleetkit"})
        for banned in ("open(", "os.", "environ", "logging", "time.time"):
            self.assertNotIn(banned, text, banned)


if __name__ == "__main__":
    unittest.main()
