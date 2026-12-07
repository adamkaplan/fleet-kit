"""fleetkit.floor.health: agreement with the golden results recorded from the daemon's former in-file bodies (tests/switchboard/golden/heartbeat_health.json)."""
from __future__ import annotations

import ast
import itertools
import json
import re
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.floor import health  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
CONSTS = ("BACKOFF_STEPS",
          "CHRONIC_CONSECUTIVE_ERRORS", "CHRONIC_MIN_ATTEMPTS_ZERO_ACCEPTED",
          "CHRONIC_CONSECUTIVE_DEFERS", "CHRONIC_DROP_MIN_ATTEMPTS", "CHRONIC_DROP_RATE",
          "NOT_WAKEABLE_STATUSES")


fhg_GOLDEN = json.loads((ROOT / "tests" / "switchboard" / "golden" / "heartbeat_health.json").read_text(encoding="utf-8"))


def fhg_outcome(fn, *args):
    try:
        return ["ok", fn(*args)]
    except Exception as exc:
        return ["err", type(exc).__name__]


def fhg_flat(h):
    return [h["chronic_failure"], h["chronic_reason"], h["not_wakeable"], h["total_attempts"], h["accepted_attempts"],
            h["success_rate"], h["consecutive_errors"], h["consecutive_defers"], h["last_accepted_ts"]]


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
            want = fhg_GOLDEN["constants"][name]
            got = getattr(health, name)
            self.assertEqual(sorted(got) if isinstance(got, (set, frozenset)) else list(got) if isinstance(got, tuple) else got,
                             want, name)

    def test_format_ago(self):
        cases = (0, 1, 59, 60, 3599, 3600, 86399, 86400, None, -1, -3600, 59.9, 90.5)
        self.assertEqual([fhg_outcome(health.format_ago, s) for s in cases], fhg_GOLDEN["format_ago"])

    def test_last_accepted_ts(self):
        self.assertEqual([health.last_accepted_ts(st) for st in pane_states()], fhg_GOLDEN["last_accepted_ts"])

    def test_compute_pane_health_grid(self):
        got = [fhg_flat(health.compute_pane_health(st, m, now)) for st, m, now in itertools.product(
            pane_states(), (1, 5, 30), (BASE - 10, BASE + 899, BASE + 900, BASE + 10 ** 6))]
        self.assertEqual(got, fhg_GOLDEN["compute_pane_health"])
        self.assertGreater(len(got), 100)

    def test_grid_reaches_every_reason(self):
        seen = set()
        for row in fhg_GOLDEN["compute_pane_health"]:
            r = row[1]
            seen.add(re.split(r"[=:(]", r)[0] if r else None)
        for want in (None, "agent_kind_not_wakeable", "consecutive_errors",
                     "stalled_zero_accepted", "persistent_defers", "chronic_drop_rate"):
            self.assertIn(want, seen)

    def test_backoff_delay(self):
        got = [health.backoff_delay(d, m) for d, m in itertools.product(range(0, 11), (1, 5, 30))]
        self.assertEqual(got, fhg_GOLDEN["backoff_delay"])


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
