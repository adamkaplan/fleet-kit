"""The S6f-2c cutover: tools/fleet_hud_velocity.py delegates its five public functions to fleetkit.hud.velocity and falls back to the legacy bodies."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import sys
import unittest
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


def hvl_calls(mod, prefix):
    out = []
    for rows in (None, [], HVL_ROWS):
        for now in (1700003600, "2023-11-14T22:13:20Z", None):
            out.append(getattr(mod, prefix + "velocity")(rows, now, 5))
    out += [getattr(mod, prefix + "is_landing")(r) for r in HVL_ROWS]
    out += [getattr(mod, prefix + "render_ascii")(v) for v in HVL_VIEWS]
    out += [getattr(mod, prefix + "sparkline_text")(c) for c in HVL_COUNTS]
    out += [getattr(mod, prefix + "need_you_badge")(n) for n in (None, 0, 2, True, "3")]
    return out


class HvlDelegates(unittest.TestCase):
    def test_equal_to_legacy_and_uses_fleetkit(self):
        mod = hvl_load()
        with hvl_stderr() as err:
            self.assertEqual(hvl_calls(mod, ""), hvl_calls(mod, "_legacy_"))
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
    def test_absent_package_is_silent(self):
        mod = hvl_load()
        mod._FLEETKIT_HUD_VELOCITY[:] = [None]
        with hvl_stderr() as err:
            self.assertEqual(hvl_calls(mod, ""), hvl_calls(mod, "_legacy_"))
        self.assertEqual(err.getvalue(), "")

    def test_raising_function_writes_one_line_each_time(self):
        mod = hvl_load()

        class Boom:
            def sparkline_text(self, counts):
                raise RuntimeError("boom")
        mod._FLEETKIT_HUD_VELOCITY[:] = [Boom()]
        with hvl_stderr() as err:
            a = mod.sparkline_text([1, 2])
            b = mod.sparkline_text([1, 2])
            c = mod.need_you_badge(2)   # attribute missing: legacy, no line
        self.assertEqual(a, b)
        self.assertEqual(a, mod._legacy_sparkline_text([1, 2]))
        self.assertEqual(c, "[2 NEED YOU]")
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("sparkline_text", lines[0])
        self.assertIn("RuntimeError: boom", lines[0])


if __name__ == "__main__":
    unittest.main()
