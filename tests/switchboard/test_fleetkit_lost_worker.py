"""fleetkit.switchboard.lost_worker: parity with bin/lost_worker.py (parsed with ast, never imported)."""
from __future__ import annotations

import ast
import copy
import importlib.util
import json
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


def lw_public():
    """bin/lost_worker.py loaded as a module of its own (its public names delegate to fleetkit)."""
    spec = importlib.util.spec_from_file_location("lw_public_under_test", str(LW_ROOT / "bin" / "lost_worker.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def lw_outcome(fn, *args):
    try:
        return ("ok", fn(*args))
    except Exception as exc:   # compared by type name and message
        return ("raise", type(exc).__name__, str(exc))



LWH2_NAMES = ("_c_gap", "_c_num", "_c_flag", "_c_never", "_sanitize", "_reaper", "_recent", "_longest_slow", "_ask_of", "_iso", "text_of", "stopped_cleanly")
LWH2_GOLDEN = LW_ROOT / "tests" / "switchboard" / "golden" / "lost-worker_h2.json"



def lwh2_run(fn, args):
    """[outcome, arguments after the call]: the outcome is compared by type name and message, the arguments catch a change made in place."""
    args = copy.deepcopy(args)
    out = lw_outcome(fn, *args)
    return json.loads(json.dumps([list(out), args]))



LWH1_NAMES = ("_clean", "_name", "_num", "_valid_record", "_table", "_is_text", "_c_offsets", "_c_new", "_c_slow", "_c_outage", "_note_slow", "_is_slow_line")
LWH1_GOLDEN = LW_ROOT / "tests" / "switchboard" / "golden" / "lost-worker_h1v2.json"
LWH1_VALIDS = {"equals-one": lambda v: v == 1, "is-dict": lambda v: isinstance(v, dict)}



def lwh1_run(source, fn, args):
    """[outcome, arguments after the call] of the function `fn` of `source` (a module or namespace)."""
    args = copy.deepcopy(args)
    if fn == "_table":
        target = lambda name, value: getattr(source, "_table")(LWH1_VALIDS[name])(value)   # noqa: E731
    elif fn.startswith("_CLEANERS:"):
        target = getattr(source, "_CLEANERS")[fn.split(":", 1)[1]]
    else:
        target = getattr(source, fn)
    out = lw_outcome(target, *args)
    return json.loads(json.dumps([list(out), args]))



class TestFleetkitLostWorker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.public = lw_public()

    def test_constants_match(self):
        for name in LW_NAMES:
            if name[0].isupper():
                real, mine = getattr(self.public, name), getattr(lw_mine, name)
                if name == "SLOW_RE":
                    real, mine = real.pattern, mine.pattern
                self.assertEqual(real, mine, name)
        self.assertEqual(sorted(self.public._CLEANERS), sorted(lw_mine._CLEANERS))

    def test_part_h1v2_matches_the_goldens(self):
        golden = json.loads(LWH1_GOLDEN.read_text())
        self.assertEqual(sorted({row[0].split(":")[0] for row in golden["cases"]}), sorted(LWH1_NAMES + ("_CLEANERS",)))
        for fn, args, want in golden["cases"]:
            for source in (lw_mine, self.public):
                got = lwh1_run(source, fn, args)
                self.assertEqual(json.dumps(got, sort_keys=True), json.dumps(want, sort_keys=True), (fn, args))

    def test_part_h2_matches_the_goldens(self):
        golden = json.loads(LWH2_GOLDEN.read_text())
        self.assertEqual(sorted({row[0] for row in golden["cases"]}), sorted(LWH2_NAMES))
        for fn, args, want in golden["cases"]:
            for source in (lw_mine, self.public):
                got = lwh2_run(getattr(source, fn), args)
                self.assertEqual(json.dumps(got, sort_keys=True), json.dumps(want, sort_keys=True), (fn, args))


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
