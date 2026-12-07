"""bin/fleet-heartbeat delegates four pure functions to fleetkit.floor.health (legacy bodies deleted, Phase 3): the public names agree with the golden results, and a missing or failing fleetkit is loud."""
from __future__ import annotations

import contextlib
import importlib.machinery
import importlib.util
import io
import itertools
import json
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

HBC_ROOT = Path(__file__).resolve().parents[2]
HBC_ISO = "2024-01-01T00:00:00+00:00"
HBC_BASE = datetime.fromisoformat(HBC_ISO).timestamp()
HBC_GOLDEN = json.loads((HBC_ROOT / "tests" / "switchboard" / "golden" / "heartbeat_health.json").read_text(encoding="utf-8"))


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


def hbc_flat(h):
    return [h["chronic_failure"], h["chronic_reason"], h["not_wakeable"], h["total_attempts"], h["accepted_attempts"],
            h["success_rate"], h["consecutive_errors"], h["consecutive_defers"], h["last_accepted_ts"]]


def hbc_calls(mod):
    out = []
    for sec in (-5, 0, 59, 60, 3599, 3600, 90000, 7.9, "12"):
        out.append(mod.format_ago(sec))
    for st in hbc_states():
        out.append(mod.last_accepted_ts(st))
        for m, now in itertools.product((1, 5, 30), (HBC_BASE - 10, HBC_BASE, HBC_BASE + 900, HBC_BASE + 10 ** 6)):
            out.append(hbc_flat(mod.compute_pane_health(st, m, now)))
    for d, m in itertools.product(range(0, 9), (1, 5, 30)):
        out.append(mod.backoff_delay(d, m))
    return out


class HbcDelegates(unittest.TestCase):
    def test_equal_to_the_golden_results_and_silent(self):
        mod = hbc_load()
        with hbc_stderr() as err:
            self.assertEqual(hbc_calls(mod), HBC_GOLDEN["cutover"])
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

    def test_resolver_caches(self):
        mod = hbc_load()
        first = mod._fleetkit_health()
        self.assertIs(first, mod._fleetkit_health())
        self.assertEqual(len(mod._FLEETKIT_HEALTH), 1)


class HbcFailsLoudly(unittest.TestCase):
    def test_an_import_failure_raises_naming_the_fleetkit_directory(self):
        mod = hbc_load()
        mod._FLEETKIT_HEALTH[:] = []
        saved = {k: sys.modules.pop(k) for k in list(sys.modules) if k == "fleetkit" or k.startswith("fleetkit.")}
        sys.modules["fleetkit"] = None   # an import of it raises ImportError
        try:
            for call in (lambda: mod.format_ago(5), lambda: mod.backoff_delay(2, 5)):
                with self.assertRaises(ImportError) as ctx:
                    call()
                self.assertIn("fleetkit/ directory", str(ctx.exception))
        finally:
            sys.modules.pop("fleetkit", None)
            sys.modules.update(saved)
        self.assertEqual(mod._FLEETKIT_HEALTH, [])   # a failure is never cached as an answer

    def test_a_raising_function_propagates_as_the_daemons_error_with_the_same_message(self):
        mod = hbc_load()

        class Boom:
            def format_ago(self, seconds):
                raise RuntimeError("boom")
        mod._FLEETKIT_HEALTH[:] = [Boom()]
        with hbc_stderr() as err:
            with self.assertRaises(mod.FleetkitError) as ctx:
                mod.format_ago(5)
            with self.assertRaises(mod.FleetkitError):
                mod.backoff_delay(2, 5)   # attribute missing: the same class
        self.assertEqual(str(ctx.exception), "boom")
        self.assertEqual(err.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
