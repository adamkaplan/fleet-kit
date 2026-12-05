"""fleetkit.floor.health: parity with the real functions of bin/fleet-heartbeat."""
from __future__ import annotations

import ast
import itertools
import re
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.floor import health  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
HEARTBEAT = ROOT / "bin" / "fleet-heartbeat"
FUNCS = ("format_ago", "last_accepted_ts", "compute_pane_health", "backoff_delay")
CONSTS = ("BACKOFF_STEPS",
          "CHRONIC_CONSECUTIVE_ERRORS", "CHRONIC_MIN_ATTEMPTS_ZERO_ACCEPTED",
          "CHRONIC_CONSECUTIVE_DEFERS", "CHRONIC_DROP_MIN_ATTEMPTS", "CHRONIC_DROP_RATE",
          "NOT_WAKEABLE_STATUSES")


def load_real(patch=None):
    """Exec only the named functions and constants of the daemon, never the script.

    `datetime` is the one stand-in: the script imports it at module level, so
    it is supplied from the stdlib here instead of running the script's imports.
    """
    src = HEARTBEAT.read_text(encoding="utf-8")
    if patch:
        src = src.replace(*patch)
    keep = []
    for node in ast.parse(src).body:
        if isinstance(node, ast.FunctionDef) and node.name.replace("_legacy_", "", 1) in FUNCS \
                and node.name.startswith("_legacy_"):
            node.name = node.name[len("_legacy_"):]   # S6f-3a: the legacy bodies are the parity reference
            keep.append(node)
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name) and node.targets[0].id in CONSTS:
            keep.append(node)
    ns = {"datetime": datetime}
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(HEARTBEAT), "exec"), ns)
    return ns


REAL = load_real()
ISO = "2024-01-01T00:00:00+00:00"
BASE = datetime.fromisoformat(ISO).timestamp()


def attempts(*statuses, **extra):
    return [dict({"status": s}, **extra) for s in statuses]


def pane_states():
    cases = [{}, {"attempts": []}, {"attempts": attempts(*["accepted"] * 9)},
             {"attempts": attempts(*["dropped"] * 9)},
             {"attempts": attempts(*["dropped"] * 4)},
             {"attempts": attempts(*["dropped"] * 5)},
             {"attempts": attempts("accepted", "wrong_agent_kind"), "last_accepted": ISO},
             {"attempts": attempts("wrong_agent_kind", agent_kind="codex")},
             {"last_accepted": "not a date"}, {"last_accepted": ""},
             {"last_accepted": ISO, "attempts": attempts("accepted")},
             {"last_accepted": "2999-01-01T00:00:00+00:00"}]
    for n in (0, 1, 2, 3):
        cases.append({"consecutive_errors": n, "attempts": attempts("accepted")})
    for n in (0, 5, 6, 7):
        cases.append({"consecutive_defers": n, "attempts": attempts("accepted")})
    for total in (7, 8, 9):
        for acc in (0, 1, 2, 3):
            if acc <= total:
                st = attempts(*(["accepted"] * acc + ["deferred"] * (total - acc)))
                for la in (None, ISO, "2023-12-31T23:59:59+00:00"):
                    d = {"attempts": st}
                    if la:
                        d["last_accepted"] = la
                    cases.append(d)
    # drop rate exactly 0.2 (2 of 10) and just above (3 of 10)
    for acc in (2, 3):
        cases.append({"attempts": attempts(*(["accepted"] * acc + ["deferred"] * (10 - acc))),
                      "last_accepted": ISO})
    return cases


class TestFleetkitFloorHealth(unittest.TestCase):
    def test_constants_match(self):
        for name in CONSTS:
            self.assertEqual(getattr(health, name), REAL[name], name)

    def test_format_ago(self):
        for s in (0, 1, 59, 60, 3599, 3600, 86399, 86400, None, -1, -3600, 59.9, 90.5):
            try:
                want = REAL["format_ago"](s)
            except Exception as exc:
                with self.assertRaises(type(exc)):
                    health.format_ago(s)
                continue
            self.assertEqual(health.format_ago(s), want, s)

    def test_last_accepted_ts(self):
        for st in pane_states():
            self.assertEqual(health.last_accepted_ts(st), REAL["last_accepted_ts"](st), st)

    def test_compute_pane_health_grid(self):
        n = 0
        nows = (BASE - 10, BASE, BASE + 899, BASE + 900, BASE + 5000, BASE + 10 ** 6)
        for st, m, now in itertools.product(pane_states(), (1, 5, 30), nows):
            self.assertEqual(health.compute_pane_health(st, m, now),
                             REAL["compute_pane_health"](st, m, now), (st, m, now))
            n += 1
        self.assertGreater(n, 100)

    def test_grid_reaches_every_reason(self):
        seen = set()
        for st, m, now in itertools.product(pane_states(), (1, 5, 30), (BASE + 10 ** 6,)):
            r = REAL["compute_pane_health"](st, m, now)["chronic_reason"]
            seen.add(re.split(r"[=:(]", r)[0] if r else None)
        for want in (None, "agent_kind_not_wakeable", "consecutive_errors",
                     "stalled_zero_accepted", "persistent_defers", "chronic_drop_rate"):
            self.assertIn(want, seen)

    def test_backoff_delay(self):
        for d, m in itertools.product(range(0, 11), (1, 5, 30)):
            self.assertEqual(health.backoff_delay(d, m), REAL["backoff_delay"](d, m), (d, m))

    def test_detects_drift(self):
        """A drifted real function must break parity (checked on a mutated copy)."""
        ns = load_real(("CHRONIC_CONSECUTIVE_ERRORS = 2", "CHRONIC_CONSECUTIVE_ERRORS = 3"))
        st = {"consecutive_errors": 2}
        self.assertNotEqual(ns["compute_pane_health"](st, 5, BASE),
                            health.compute_pane_health(st, 5, BASE))


class TestFleetkitFloorHealthHygiene(unittest.TestCase):
    def test_imports_only_stdlib_and_no_io(self):
        path = ROOT / "fleetkit" / "floor" / "health.py"
        text = path.read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                mods = [node.module or ""]
            else:
                continue
            for mod in mods:
                self.assertIn(mod.split(".")[0], sys.stdlib_module_names
                              if hasattr(sys, "stdlib_module_names") else ("__future__", "datetime"))
        for bad in ("open(", "os.", "environ", "logging", "time.time", "subprocess"):
            self.assertNotIn(bad, text, bad)


if __name__ == "__main__":
    unittest.main()
