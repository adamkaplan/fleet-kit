"""The S6f-2c cutover, legacy bodies deleted (Phase 3): tools/fleet_hud_velocity.py delegates its five public functions straight to fleetkit.hud.velocity and fails loudly without it."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

HVL_ROOT = Path(__file__).resolve().parents[2]
HVL_ROWS = [
    {"state": "completed", "landed_sha": "abc", "landed_at": 1700000000, "rounds": 2},
    {"state": "running"}, {"state": "queued"}, {"state": "needs_you"}, {"state": "failed", "rounds": 3},
    {"state": "working", "round_num": 1, "updated_at": "2026-01-01T00:00:00Z"}, "x", None, {},
]
HVL_VIEWS = [None, {}, {"landings_24h": 3, "sparkline": [0, 1, 5], "need_you": 2, "repair_rate": 0.5, "budget": 10}]
HVL_COUNTS = [None, [], [0, 0], [1, 2, 8], [True, -1, "a", 3.5]]


def hvl_load():
    spec = importlib.util.spec_from_file_location("hvl_fleet_hud_velocity", HVL_ROOT / "tools" / "fleet_hud_velocity.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@contextlib.contextmanager
def hvl_stderr():
    buf = io.StringIO()
    old = sys.stderr
    sys.stderr = buf
    try:
        yield buf
    finally:
        sys.stderr = old


def hvl_calls(mod):
    out = []
    for rows in (None, [], HVL_ROWS):
        for now in (1700003600, "2023-11-14T22:13:20Z", None):
            out.append(mod.velocity(rows, now, 5))
    out += [mod.is_landing(r) for r in HVL_ROWS]
    out += [mod.render_ascii(v) for v in HVL_VIEWS]
    out += [mod.sparkline_text(c) for c in HVL_COUNTS]
    out += [mod.need_you_badge(n) for n in (None, 0, 2, True, "3")]
    return out


class HvlDelegates(unittest.TestCase):
    def test_equal_to_golden_and_uses_fleetkit(self):
        mod = hvl_load()
        golden = json.loads((HVL_ROOT / "tests" / "switchboard" / "golden" / "fleet_hud_velocity.json").read_text())
        with hvl_stderr() as err:
            self.assertEqual(hvl_calls(mod), golden["cutover_calls"])
        self.assertEqual(err.getvalue(), "")
        self.assertIsNotNone(mod._fleetkit_hud_velocity())

    def test_the_public_names_return_what_fleetkit_returns(self):
        mod = hvl_load()

        class Stub:
            is_landing = staticmethod(lambda row: "hvl-a")
            velocity = staticmethod(lambda rows, now, budget: ("hvl-b", budget))
            sparkline_text = staticmethod(lambda counts: "hvl-c")
            need_you_badge = staticmethod(lambda n: "hvl-d")
            render_ascii = staticmethod(lambda view: "hvl-e")
        mod._FLEETKIT_HUD_VELOCITY[:] = [Stub()]
        with hvl_stderr() as err:
            got = [mod.is_landing({}), mod.velocity([], 1, 7), mod.sparkline_text([]), mod.need_you_badge(1), mod.render_ascii({})]
        self.assertEqual(got, ["hvl-a", ("hvl-b", 7), "hvl-c", "hvl-d", "hvl-e"])
        self.assertEqual(err.getvalue(), "")

    def test_resolver_caches(self):
        mod = hvl_load()
        first = mod._fleetkit_hud_velocity()
        self.assertIs(first, mod._fleetkit_hud_velocity())
        self.assertEqual(len(mod._FLEETKIT_HUD_VELOCITY), 1)


class HvlFallsBack(unittest.TestCase):
    def test_a_missing_package_is_an_import_error_naming_the_directory(self):
        mod = hvl_load()
        mod._FLEETKIT_HUD_VELOCITY[:] = []
        real = __import__

        def refuse(name, *a, **k):
            if name.startswith("fleetkit"):
                raise ModuleNotFoundError("No module named 'fleetkit'", name="fleetkit")
            return real(name, *a, **k)
        with mock.patch("builtins.__import__", refuse):
            with self.assertRaises(ImportError) as ctx:
                mod.sparkline_text([1])
        self.assertIn("fleetkit/", str(ctx.exception))
        self.assertEqual(mod._FLEETKIT_HUD_VELOCITY, [])

    def test_a_raising_function_propagates_with_its_message(self):
        mod = hvl_load()

        class Boom:
            def sparkline_text(self, counts):
                raise RuntimeError("boom")
        mod._FLEETKIT_HUD_VELOCITY[:] = [Boom()]
        with hvl_stderr() as err:
            with self.assertRaises(RuntimeError) as ctx:
                mod.sparkline_text([1, 2])
        self.assertEqual(str(ctx.exception), "boom")
        self.assertEqual(err.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
