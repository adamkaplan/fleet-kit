"""fleetkit.floor.load: parity with the real functions of bin/fleet_health.py."""
from __future__ import annotations

import ast
import itertools
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.floor import load as fkl_load  # noqa: E402

FKL_SRC = Path(__file__).resolve().parents[2] / "bin" / "fleet_health.py"
FKL_FUNCS = ("_same_repo", "last_moves", "ask_wait", "figures", "crossing", "waiting_phrase", "wake_text", "judge")
FKL_CONSTS = ("WAIT_LABELS", "PARKED_MAX_DAYS")


def fkl_real():
    """Exec only the named functions and constants of the real source, never the module."""
    keep = []
    for node in ast.parse(FKL_SRC.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.FunctionDef) and node.name.replace("_legacy_", "", 1) in FKL_FUNCS and node.name.startswith(("_legacy_", "_same_repo", "last_moves")):
            keep.append(node)   # the cut-over bodies are kept as _legacy_<name>
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name) and node.targets[0].id in FKL_CONSTS:
            keep.append(node)
    ns = {"re": re}
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(FKL_SRC), "exec"), ns)
    for name in FKL_FUNCS:
        if "_legacy_" + name in ns:
            ns[name] = ns["_legacy_" + name]   # the parity side reads the legacy bodies under the public names
    return ns


FKL_REAL = fkl_real()
FKL_NOW = 1_700_000_000.0
FKL_CFG = {"stalled_hours": 2.0, "stalled_asks": 2, "backlog_hours": 4.0}


def fkl_asks():
    label_sets = [[], ["awaiting-user"], ["x:awaiting-cos"], ["awaiting-live"], ["parked"],
                  ["awaiting-cos", "awaiting-user"], [7], None]
    untils = [None, FKL_NOW + 3600, FKL_NOW - 5, FKL_NOW + 400 * 86400, True, "x"]
    extras = [{}, {"via_pr": "owner_pr"}, {"via_pr": "cos_pr"}, {"via_pr": "other"}, {"timed": True}]
    for labels, until, extra in itertools.product(label_sets, untils, extras):
        ask = {"repo": "acme-org/widget-service", "number": 1, "first_seen": FKL_NOW - 9 * 3600,
               "labels": labels, "parked_until": until}
        ask.update(extra)
        yield ask


def fkl_infos():
    asks = [{"repo": "acme-org/widget-service", "number": n, "first_seen": FKL_NOW - h * 3600,
             "labels": lab} for n, h, lab in
            [(1, 9, []), (2, 1, []), (3, 5, ["awaiting-user"]), (4, 3, []), (5, 8, [])]]
    base = {"busy": 2, "idle": 0, "messages": 3, "decisions": None}
    for ask_list in (None, [], asks, asks[:2], asks[1:2]):
        for extra in ({}, {"cloud": 2}, {"charter": 9, "repo": "widget-service"}, {"charter": True}):
            yield dict(base, asks=ask_list, **extra)
    yield {"busy": None, "idle": None, "messages": None, "decisions": 1, "asks": asks}
    yield {"busy": 1, "idle": 1, "messages": 0, "decisions": 0, "asks": asks}


def fkl_rows():
    t = FKL_NOW
    return [[], [{"at": t - 600, "numbers": [1], "repo": "widget-service"}],
            [{"at": t - 600, "numbers": [2, 9], "repo": "other/repo"},
             {"at": t - 7200, "numbers": [4], "repo": None},
             {"at": t - 100, "numbers": [8, 9], "repo": "acme-org/widget-service"}],
            [{"at": t - 20000, "numbers": [1, 2, 3, 4, 5]}]]


class TestFleetkitFloorLoad(unittest.TestCase):
    def test_ask_wait_parity(self):
        for ask in fkl_asks():
            self.assertEqual(FKL_REAL["ask_wait"](ask, FKL_NOW), fkl_load.ask_wait(ask, FKL_NOW), ask)

    def test_constants_parity(self):
        self.assertEqual(FKL_REAL["WAIT_LABELS"], fkl_load.WAIT_LABELS)
        self.assertEqual(FKL_REAL["PARKED_MAX_DAYS"], fkl_load.PARKED_MAX_DAYS)

    def test_figures_crossing_judge_wake_parity(self):
        seen_wake = seen_cross = 0
        for info, rows in itertools.product(fkl_infos(), fkl_rows()):
            for cfg in (FKL_CFG, dict(FKL_CFG, stalled_asks=1, stalled_hours=0.5)):
                want = FKL_REAL["figures"]("Lane\x01 A", info, rows, FKL_NOW, cfg)
                got = fkl_load.figures("Lane\x01 A", info, rows, FKL_NOW, cfg)
                self.assertEqual(want, got)
                self.assertEqual(FKL_REAL["waiting_phrase"](want), fkl_load.waiting_phrase(got))
                w_sev = FKL_REAL["crossing"](want, cfg)
                self.assertEqual(w_sev, fkl_load.crossing(got, cfg))
                seen_cross += bool(w_sev[0])
                if want["open_asks"] is None:
                    continue
                if w_sev[0]:
                    self.assertEqual(FKL_REAL["wake_text"](want, w_sev[1], cfg),
                                     fkl_load.wake_text(got, w_sev[1], cfg))
                    seen_wake += 1
                for prev in (None, {}, {"sent": 0}, {"sent": 1, "at": 5}, {"sent": 99}):
                    self.assertEqual(FKL_REAL["judge"](want, cfg, prev, FKL_NOW),
                                     fkl_load.judge(got, cfg, prev, FKL_NOW))
                    self.assertEqual(FKL_REAL["judge"](want, cfg, prev), fkl_load.judge(got, cfg, prev))
        self.assertTrue(seen_wake and seen_cross)

    def test_waiting_phrase_waits_in_wake_text(self):
        fig = {"name": "a", "open_asks": 2, "stalled": 2, "stalled_asks": [1, 2], "moved_1h": 0, "moved_backlog": 0,
               "busy": 1, "idle": 1, "messages": 0, "decisions": None, "waiting_owner_pr": 1, "waiting_time": 2}
        text = fkl_load.wake_text(fig, ["stalled"], FKL_CFG)
        self.assertEqual(text, FKL_REAL["wake_text"](fig, ["stalled"], FKL_CFG))
        self.assertIn(fkl_load.waiting_phrase(fig), text)


if __name__ == "__main__":
    unittest.main()
