"""The S6f-2a cutover: tools/fleet_hud_tiles.py delegates four pure functions to fleetkit.hud.tiles and falls back to the legacy bodies."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

HCT_ROOT = Path(__file__).resolve().parents[2]
HCT_STATES = ("", "landed", "done", "failed", "stuck", "queued", "validating", "revising", "running", "weird", " Landed ", None, 5)
HCT_ROWS = [None, "x", {}, {"landed_sha": "abc"}, {"name": "widget-api-r2", "repo": "acme-org/widget-service", "rounds": 3},
            {"session_id": "ses_widget_1700000000_1", "repo": "r"}, {"branch": "Widget-V2", "repo": "r"}, {"repo": "r", "round": True}]
HCT_ROWS += [{"state": s, "name": "n"} for s in HCT_STATES]
HCT_NAMES = ("", "widget-api", "acme", None, 5, "caf\u00e9")
HCT_STATUSES = (None, [], ["stuck"], ["landed"], ["working", 5], ("queued",), "stuck", ["revising", "landed"])


def hct_load():
    spec = importlib.util.spec_from_file_location("hct_fleet_hud_tiles", HCT_ROOT / "tools" / "fleet_hud_tiles.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@contextlib.contextmanager
def hct_stderr():
    buf = io.StringIO()
    old = sys.stderr
    sys.stderr = buf
    try:
        yield buf
    finally:
        sys.stderr = old


def hct_calls(mod, prefix):
    out = []
    for row in HCT_ROWS:
        out.append(getattr(mod, prefix + "tile_status")(row))
        out.append(getattr(mod, prefix + "work_key")(row))
    for name in HCT_NAMES:
        out.append(getattr(mod, prefix + "accent_for")(name))
        for st in HCT_STATUSES:
            out.append(getattr(mod, prefix + "caretaker_key")(name, st))
    return out


class HctDelegates(unittest.TestCase):
    def test_equal_to_legacy_and_uses_fleetkit(self):
        mod = hct_load()
        with hct_stderr() as err:
            self.assertEqual(hct_calls(mod, ""), hct_calls(mod, "_legacy_"))
        self.assertEqual(err.getvalue(), "")
        self.assertIsNotNone(mod._fleetkit_hud_tiles())

    def test_the_public_names_return_what_fleetkit_returns(self):
        mod = hct_load()

        class Stub:
            tile_status = staticmethod(lambda row: "hct-sentinel-status")
            accent_for = staticmethod(lambda name: "hct-sentinel-accent")
            caretaker_key = staticmethod(lambda name, statuses: {"hct": [name, statuses]})
            work_key = staticmethod(lambda row: "hct-sentinel-key")
        mod._FLEETKIT_HUD_TILES[:] = [Stub()]
        with hct_stderr() as err:
            self.assertEqual(mod.tile_status({}), "hct-sentinel-status")
            self.assertEqual(mod.accent_for("a"), "hct-sentinel-accent")
            self.assertEqual(mod.caretaker_key("a", ["b"]), {"hct": ["a", ["b"]]})
            self.assertEqual(mod.work_key({}), "hct-sentinel-key")
        self.assertEqual(err.getvalue(), "")

    def test_resolver_caches(self):
        mod = hct_load()
        first = mod._fleetkit_hud_tiles()
        self.assertIs(first, mod._fleetkit_hud_tiles())
        self.assertEqual(len(mod._FLEETKIT_HUD_TILES), 1)


class HctFallsBack(unittest.TestCase):
    def test_absent_package_is_silent(self):
        mod = hct_load()
        mod._FLEETKIT_HUD_TILES[:] = [None]
        with hct_stderr() as err:
            self.assertEqual(hct_calls(mod, ""), hct_calls(mod, "_legacy_"))
        self.assertEqual(err.getvalue(), "")

    def test_raising_function_writes_one_line_each_time(self):
        mod = hct_load()

        class Boom:
            def tile_status(self, row):
                raise RuntimeError("boom")
        mod._FLEETKIT_HUD_TILES[:] = [Boom()]
        with hct_stderr() as err:
            a = mod.tile_status({"state": "failed"})
            b = mod.tile_status({"state": "failed"})
            c = mod.accent_for("widget-api")   # attribute missing: legacy, no line
        self.assertEqual((a, b), ("stuck", "stuck"))
        self.assertEqual(c, mod._legacy_accent_for("widget-api"))
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("tile_status", lines[0])
        self.assertIn("RuntimeError: boom", lines[0])


if __name__ == "__main__":
    unittest.main()
