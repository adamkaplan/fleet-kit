"""bin/fleet_health.py: the load figures delegate directly to fleetkit.floor.load (legacy bodies deleted, Phase 3); a missing fleetkit fails loudly."""
from __future__ import annotations

import importlib.util
import io
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

FLC_ROOT = Path(__file__).resolve().parents[2]
FLC_PURE = ("ask_wait", "figures", "crossing", "waiting_phrase", "wake_text", "judge")
FLC_NOW = 1700000000.0
FLC_CFG = {"stalled_hours": 2.0, "stalled_asks": 1, "backlog_hours": 4.0}
FLC_ASKS = [{"repo": "acme-org/widget-service", "number": n, "first_seen": FLC_NOW - h * 3600, "labels": lab}
            for n, h, lab in [(1, 9, []), (2, 1, []), (3, 5, ["awaiting-user"])]]
FLC_INFO = {"busy": 2, "idle": 0, "messages": 3, "decisions": 1, "asks": FLC_ASKS}


def flc_module():
    spec = importlib.util.spec_from_file_location("flc_fleet_health_under_test", str(FLC_ROOT / "bin" / "fleet_health.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FlcBroken:
    """A fleetkit stand-in whose every function fails."""
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)

        def boom(*args):
            raise ValueError("planted %s" % name)
        return boom


class FlcDelegates(unittest.TestCase):
    def setUp(self):
        self.fh = flc_module()
        self.fh._FLEETKIT_LOAD[:] = []

    def test_no_legacy_body_is_left(self):
        for name in dir(self.fh):
            self.assertFalse(name.startswith("_legacy_"), name)

    def test_the_module_resolves_to_fleetkit(self):
        self.assertIs(self.fh._fleetkit_load(), sys.modules["fleetkit.floor.load"])
        fig = self.fh.figures("widget-lane", FLC_INFO, [], FLC_NOW, FLC_CFG)
        self.assertEqual(fig["open_asks"], 3)
        self.assertEqual(self.fh.ask_wait({"labels": ["awaiting-user"]}, FLC_NOW), "owner")

    def test_every_wrapper_reaches_fleetkit(self):
        seen = []

        class Spy:
            def __getattr__(self, name):
                def call(*args):
                    seen.append(name)
                    return "spy"
                return call
        self.fh._FLEETKIT_LOAD[:] = [Spy()]
        for name in FLC_PURE:
            self.assertEqual(self._call(name), "spy", name)
        self.assertEqual(sorted(seen), sorted(FLC_PURE))

    def _call(self, name):
        args = {"ask_wait": 2, "figures": 5, "crossing": 2, "waiting_phrase": 1, "wake_text": 3, "judge": 3}[name]
        return getattr(self.fh, name)(*([{}] * args))


class FlcFailsLoudly(unittest.TestCase):
    def setUp(self):
        self.fh = flc_module()
        self.fh._FLEETKIT_LOAD[:] = []

    def test_a_fleetkit_failure_propagates_with_its_own_message_and_no_fallback(self):
        self.fh._FLEETKIT_LOAD[:] = [FlcBroken()]
        err = io.StringIO()
        with redirect_stderr(err):
            with self.assertRaises(ValueError) as caught:
                self.fh.figures("w", FLC_INFO, [], FLC_NOW, FLC_CFG)
        self.assertEqual(str(caught.exception), "planted figures")
        self.assertEqual(err.getvalue(), "")

    def test_a_missing_fleetkit_fails_loudly_naming_the_directory(self):
        import builtins
        real = builtins.__import__

        def refuse(name, *a, **k):
            if name.startswith("fleetkit.floor.load"):
                raise ModuleNotFoundError("No module named 'fleetkit'", name="fleetkit")
            return real(name, *a, **k)
        builtins.__import__ = refuse
        try:
            with self.assertRaises(ImportError) as caught:
                self.fh.ask_wait({}, FLC_NOW)
        finally:
            builtins.__import__ = real
        self.assertIn("fleetkit/ directory", str(caught.exception))
        self.assertEqual(self.fh._FLEETKIT_LOAD, [])


if __name__ == "__main__":
    unittest.main()
