"""The S6f-3a cutover: bin/fleet-heartbeat delegates four pure functions to fleetkit.floor.health and falls back to the legacy bodies."""
from __future__ import annotations

import contextlib
import importlib.machinery
import importlib.util
import io
import itertools
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

HBC_ROOT = Path(__file__).resolve().parents[2]
HBC_ISO = "2024-01-01T00:00:00+00:00"
HBC_BASE = datetime.fromisoformat(HBC_ISO).timestamp()


def hbc_load():
    path = str(HBC_ROOT / "bin" / "fleet-heartbeat")
    loader = importlib.machinery.SourceFileLoader("hbc_fleet_heartbeat", path)
    spec = importlib.util.spec_from_loader("hbc_fleet_heartbeat", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


@contextlib.contextmanager
def hbc_stderr():
    buf = io.StringIO()
    old = sys.stderr
    sys.stderr = buf
    try:
        yield buf
    finally:
        sys.stderr = old


def hbc_states():
    def att(*sts):
        return [{"status": s} for s in sts]
    return [{}, {"attempts": []}, {"attempts": att(*["accepted"] * 9)}, {"attempts": att(*["dropped"] * 9)},
            {"attempts": att(*["dropped"] * 5)}, {"attempts": att("accepted", "wrong_agent_kind"), "last_accepted": HBC_ISO},
            {"attempts": att("error", "error"), "consecutive_errors": 2}, {"consecutive_defers": 7, "last_accepted": "junk"},
            {"last_accepted": HBC_ISO, "consecutive_defers": 3}]


def hbc_calls(mod, prefix):
    out = []
    for sec in (-5, 0, 59, 60, 3599, 3600, 90000, 7.9, "12"):
        out.append(getattr(mod, prefix + "format_ago")(sec))
    for st in hbc_states():
        out.append(getattr(mod, prefix + "last_accepted_ts")(st))
        for m, now in itertools.product((1, 5, 30), (HBC_BASE - 10, HBC_BASE, HBC_BASE + 900, HBC_BASE + 10 ** 6)):
            out.append(getattr(mod, prefix + "compute_pane_health")(st, m, now))
    for d, m in itertools.product(range(0, 9), (1, 5, 30)):
        out.append(getattr(mod, prefix + "backoff_delay")(d, m))
    return out


class HbcDelegates(unittest.TestCase):
    def test_equal_to_legacy_and_uses_fleetkit(self):
        mod = hbc_load()
        with hbc_stderr() as err:
            self.assertEqual(hbc_calls(mod, ""), hbc_calls(mod, "_legacy_"))
        self.assertEqual(err.getvalue(), "")
        self.assertIsNotNone(mod._fleetkit_health())

    def test_the_public_names_return_what_fleetkit_returns(self):
        mod = hbc_load()

        class Stub:
            format_ago = staticmethod(lambda s: "hbc-ago")
            last_accepted_ts = staticmethod(lambda st: "hbc-ts")
            compute_pane_health = staticmethod(lambda st, m, now: {"hbc": [m, now]})
            backoff_delay = staticmethod(lambda d, m: "hbc-delay")
        mod._FLEETKIT_HEALTH[:] = [Stub()]
        with hbc_stderr() as err:
            self.assertEqual(mod.format_ago(1), "hbc-ago")
            self.assertEqual(mod.last_accepted_ts({}), "hbc-ts")
            self.assertEqual(mod.compute_pane_health({}, 5, 7), {"hbc": [5, 7]})
            self.assertEqual(mod.backoff_delay(1, 1), "hbc-delay")
        self.assertEqual(err.getvalue(), "")

    def test_the_constants_the_legacy_bodies_read_match_fleetkit(self):
        mod = hbc_load()
        fk = mod._fleetkit_health()
        for name in ("BACKOFF_STEPS", "CHRONIC_CONSECUTIVE_ERRORS", "CHRONIC_MIN_ATTEMPTS_ZERO_ACCEPTED",
                     "CHRONIC_CONSECUTIVE_DEFERS", "CHRONIC_DROP_MIN_ATTEMPTS", "CHRONIC_DROP_RATE", "NOT_WAKEABLE_STATUSES"):
            self.assertEqual(getattr(mod, name), getattr(fk, name), name)

    def test_resolver_caches(self):
        mod = hbc_load()
        first = mod._fleetkit_health()
        self.assertIs(first, mod._fleetkit_health())
        self.assertEqual(len(mod._FLEETKIT_HEALTH), 1)


class HbcFallsBack(unittest.TestCase):
    def test_absent_package_is_silent(self):
        mod = hbc_load()
        mod._FLEETKIT_HEALTH[:] = [None]
        with hbc_stderr() as err:
            self.assertEqual(hbc_calls(mod, ""), hbc_calls(mod, "_legacy_"))
        self.assertEqual(err.getvalue(), "")

    def test_import_forced_to_fail_is_silent_when_the_package_is_absent(self):
        mod = hbc_load()
        mod._FLEETKIT_HEALTH[:] = []
        saved = {k: sys.modules.pop(k) for k in list(sys.modules) if k == "fleetkit" or k.startswith("fleetkit.")}
        sys.modules["fleetkit"] = None   # an import of it raises ModuleNotFoundError
        try:
            with hbc_stderr() as err:
                self.assertEqual(hbc_calls(mod, ""), hbc_calls(mod, "_legacy_"))
        finally:
            sys.modules.pop("fleetkit", None)
            sys.modules.update(saved)
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(mod._FLEETKIT_HEALTH, [None])

    def test_raising_function_writes_one_line_each_time(self):
        mod = hbc_load()

        class Boom:
            def format_ago(self, seconds):
                raise RuntimeError("boom")
        mod._FLEETKIT_HEALTH[:] = [Boom()]
        with hbc_stderr() as err:
            a = mod.format_ago(5)
            b = mod.format_ago(5)
            c = mod.backoff_delay(2, 5)   # attribute missing: legacy, no line
        self.assertEqual((a, b), ("5s ago", "5s ago"))
        self.assertEqual(c, mod._legacy_backoff_delay(2, 5))
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("format_ago", lines[0])
        self.assertIn("RuntimeError: boom", lines[0])


if __name__ == "__main__":
    unittest.main()
