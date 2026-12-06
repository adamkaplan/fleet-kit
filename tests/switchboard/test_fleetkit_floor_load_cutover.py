"""bin/fleet_health.py: the load figures fk-t33 extracted delegate to fleetkit.floor.load and fall back to their `_legacy_` bodies."""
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


def flc_outcome(fn, *args):
    try:
        return ("ok", fn(*args))
    except Exception as exc:
        return ("raise", type(exc).__name__, str(exc))


class FlcBroken:
    """A fleetkit stand-in whose every function fails."""
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)

        def boom(*args):
            raise RuntimeError("planted")
        return boom


class FlcDelegates(unittest.TestCase):
    def setUp(self):
        self.fh = flc_module()
        self.fh._FLEETKIT_LOAD[:] = []

    def test_every_extracted_function_has_a_wrapper_and_a_legacy_body(self):
        from fleetkit.floor import load
        for name in FLC_PURE:
            self.assertTrue(callable(getattr(self.fh, name)), name)
            self.assertTrue(callable(getattr(self.fh, "_legacy_" + name)), name)
            self.assertTrue(hasattr(load, name), name)

    def test_the_module_resolves_and_answers_like_legacy(self):
        self.assertIs(self.fh._fleetkit_load(), sys.modules["fleetkit.floor.load"])
        fig = self.fh.figures("widget-lane", FLC_INFO, [], FLC_NOW, FLC_CFG)
        self.assertEqual(fig, self.fh._legacy_figures("widget-lane", FLC_INFO, [], FLC_NOW, FLC_CFG))
        self.assertEqual(self.fh.judge(fig, FLC_CFG, None, FLC_NOW), self.fh._legacy_judge(fig, FLC_CFG, None, FLC_NOW))
        self.assertEqual(self.fh.crossing(fig, FLC_CFG), self.fh._legacy_crossing(fig, FLC_CFG))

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
            argc = getattr(self.fh, "_legacy_" + name).__code__.co_argcount
            self.assertEqual(getattr(self.fh, name)(*([{}] * argc)), "spy", name)
        self.assertEqual(sorted(seen), sorted(FLC_PURE))


class FlcFallsBack(unittest.TestCase):
    def setUp(self):
        self.fh = flc_module()

    def test_absent_fleetkit_answers_from_legacy_silently(self):
        self.fh._FLEETKIT_LOAD[:] = [None]
        err = io.StringIO()
        with redirect_stderr(err):
            got = self.fh.figures("w", FLC_INFO, [], FLC_NOW, FLC_CFG)
        self.assertEqual(got, self.fh._legacy_figures("w", FLC_INFO, [], FLC_NOW, FLC_CFG))
        self.assertEqual(err.getvalue(), "")

    def test_every_fleetkit_failure_is_said_and_legacy_answers(self):
        self.fh._FLEETKIT_LOAD[:] = [FlcBroken()]
        err = io.StringIO()
        with redirect_stderr(err):
            first = self.fh.figures("w", FLC_INFO, [], FLC_NOW, FLC_CFG)
            second = self.fh.figures("w", FLC_INFO, [], FLC_NOW, FLC_CFG)
        self.assertEqual(first, self.fh._legacy_figures("w", FLC_INFO, [], FLC_NOW, FLC_CFG))
        self.assertEqual(second, first)
        self.assertEqual(err.getvalue().count("fleetkit figures failed"), 2)

    def test_the_legacy_bodies_never_re_enter_the_wrappers(self):
        self.fh._FLEETKIT_LOAD[:] = [FlcBroken()]
        err = io.StringIO()
        with redirect_stderr(err):
            self.fh.figures("w", FLC_INFO, [], FLC_NOW, FLC_CFG)
            fig = self.fh._legacy_figures("w", FLC_INFO, [], FLC_NOW, FLC_CFG)
            self.fh._legacy_judge(fig, FLC_CFG, None, FLC_NOW)
        self.assertEqual(err.getvalue().count("failed"), 1)   # only the one wrapper call said so

    def test_a_missing_fleetkit_function_falls_back(self):
        self.fh._FLEETKIT_LOAD[:] = [type("Empty", (), {})]
        self.assertEqual(self.fh.ask_wait({"labels": ["awaiting-user"]}, FLC_NOW), "owner")

    def test_a_bad_argument_raises_what_the_legacy_raises(self):
        self.fh._FLEETKIT_LOAD[:] = [None]
        want = flc_outcome(self.fh._legacy_figures, "w", {}, [], FLC_NOW, FLC_CFG)
        self.fh._FLEETKIT_LOAD[:] = [FlcBroken()]
        with redirect_stderr(io.StringIO()):
            got = flc_outcome(self.fh.figures, "w", {}, [], FLC_NOW, FLC_CFG)
        self.assertEqual(got, want)
        self.assertEqual(got[0], "raise")

    def test_an_import_failure_other_than_absence_is_said(self):
        import builtins
        self.fh._FLEETKIT_LOAD[:] = []
        real = builtins.__import__

        def refuse(name, *a, **k):
            if name.startswith("fleetkit.floor.load"):
                raise ImportError("planted")
            return real(name, *a, **k)
        err = io.StringIO()
        builtins.__import__ = refuse
        try:
            with redirect_stderr(err):
                self.assertIsNone(self.fh._fleetkit_load())
        finally:
            builtins.__import__ = real
        self.assertIn("did not import", err.getvalue())


if __name__ == "__main__":
    unittest.main()
