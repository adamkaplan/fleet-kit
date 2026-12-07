"""fleetkit.floor.load and the public functions of bin/fleet_health.py against golden answers recorded from the former legacy bodies."""
from __future__ import annotations

import hashlib
import importlib.util
import itertools
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.floor import load as fkl_load  # noqa: E402

FKL_ROOT = Path(__file__).resolve().parents[2]
FKL_GOLDEN = json.loads((Path(__file__).resolve().parent / "golden" / "fleet_health_load.json").read_text(encoding="utf-8"))   # made from the former legacy bodies
FKL_NAMES = ("ask_wait", "figures", "crossing", "waiting_phrase", "wake_text", "judge")


def fkl_health():
    spec = importlib.util.spec_from_file_location("fkl_fleet_health_under_test", str(FKL_ROOT / "bin" / "fleet_health.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return {name: getattr(mod, name) for name in FKL_NAMES}


def fkl_digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]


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


def fkl_compute(fns):
    out = {"ask_wait": [fns["ask_wait"](a, FKL_NOW) for a in fkl_asks()], "cases": []}
    for info, rows in itertools.product(fkl_infos(), fkl_rows()):
        for cfg in (FKL_CFG, dict(FKL_CFG, stalled_asks=1, stalled_hours=0.5)):
            fig = fns["figures"]("Lane\x01 A", info, rows, FKL_NOW, cfg)
            sev = fns["crossing"](fig, cfg)
            case = {"figures": fkl_digest(fig), "phrase": fns["waiting_phrase"](fig), "crossing": list(sev)}
            if fig["open_asks"] is not None:
                if sev[0]:
                    case["wake"] = fkl_digest(fns["wake_text"](fig, sev[1], cfg))
                case["judge"] = [fkl_digest([fns["judge"](fig, cfg, p, FKL_NOW), fns["judge"](fig, cfg, p)])
                                 for p in (None, {}, {"sent": 0}, {"sent": 1, "at": 5}, {"sent": 99})]
            out["cases"].append(case)
    return out


class TestFleetkitFloorLoad(unittest.TestCase):
    def check(self, fns):
        got = json.loads(json.dumps(fkl_compute(fns)))
        self.assertEqual(got["ask_wait"], FKL_GOLDEN["ask_wait"])
        self.assertEqual(len(got["cases"]), len(FKL_GOLDEN["cases"]))
        for number, (have, want) in enumerate(zip(got["cases"], FKL_GOLDEN["cases"])):
            self.assertEqual(have, want, number)
        self.assertTrue(any("wake" in c for c in got["cases"]) and any(c["crossing"][0] for c in got["cases"]))

    def test_fleetkit_load_matches_the_golden_answers(self):
        self.check({name: getattr(fkl_load, name) for name in FKL_NAMES})

    def test_the_public_functions_of_fleet_health_match_the_golden_answers(self):
        self.check(fkl_health())

    def test_constants_are_the_legacy_ones(self):
        self.assertEqual(fkl_load.WAIT_LABELS, ("awaiting-user", "awaiting-cos", "awaiting-live", "parked"))
        self.assertEqual(fkl_load.PARKED_MAX_DAYS, 366)

    def test_waiting_phrase_waits_in_wake_text(self):
        fig = {"name": "a", "open_asks": 2, "stalled": 2, "stalled_asks": [1, 2], "moved_1h": 0, "moved_backlog": 0,
               "busy": 1, "idle": 1, "messages": 0, "decisions": None, "waiting_owner_pr": 1, "waiting_time": 2}
        for fns in (fkl_health(), {name: getattr(fkl_load, name) for name in FKL_NAMES}):
            text = fns["wake_text"](fig, ["stalled"], FKL_CFG)
            self.assertEqual(text, FKL_GOLDEN["wake_sample"])
            self.assertIn(fns["waiting_phrase"](fig), text)


if __name__ == "__main__":
    unittest.main()
