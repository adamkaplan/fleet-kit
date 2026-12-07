"""The S6f-2a cutover, legacy bodies deleted (Phase 3): tools/fleet_hud_tiles.py delegates straight to fleetkit.hud.tiles and fails loudly without it.

Golden answers: tests/switchboard/golden/fleet_hud_tiles.json (recorded from the deleted bodies at commit 486cf8ff, see test_fleetkit_hud_tiles.py)."""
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


def hct_calls(mod):
    out = []
    for row in HCT_ROWS:
        out.append(mod.tile_status(row))
        out.append(mod.work_key(row))
    for name in HCT_NAMES:
        out.append(mod.accent_for(name))
        for st in HCT_STATUSES:
            out.append(mod.caretaker_key(name, st))
    return out


def hct_same(got, want):
    return json.dumps(got, sort_keys=True) == json.dumps(want, sort_keys=True)


HCT_GOLD = json.loads((HCT_ROOT / "tests" / "switchboard" / "golden" / "fleet_hud_tiles.json").read_text())


def hct_group_calls(mod):
    rows = [r for r in HCT_ROWS if isinstance(r, dict)]
    owners = {"widget-api-r2": "widget-api", "r": "acme"}
    return [mod.group_attempts(rows), mod.group_attempts(None),
            mod.work_tiles(rows, owners), mod.work_tiles(rows, None),
            [mod._tile(r, owners) for r in rows]]


class HctDelegates(unittest.TestCase):
    def test_equal_to_golden_and_uses_fleetkit(self):
        mod = hct_load()
        with hct_stderr() as err:
            self.assertEqual(hct_calls(mod), HCT_GOLD["cutover_calls"])
            self.assertTrue(hct_same(hct_group_calls(mod), HCT_GOLD["cutover_group_calls"]))
        self.assertEqual(err.getvalue(), "")
        self.assertIsNotNone(mod._fleetkit_hud_tiles())

    def test_the_public_names_return_what_fleetkit_returns(self):
        mod = hct_load()

        class Stub:
            tile_status = staticmethod(lambda row: "hct-sentinel-status")
            accent_for = staticmethod(lambda name: "hct-sentinel-accent")
            caretaker_key = staticmethod(lambda name, statuses: {"hct": [name, statuses]})
            work_key = staticmethod(lambda row: "hct-sentinel-key")
            group_attempts = staticmethod(lambda rows: "hct-sentinel-groups")
            _tile = staticmethod(lambda row, owners: "hct-sentinel-tile")
            work_tiles = staticmethod(lambda rows, caretakers: "hct-sentinel-tiles")
        mod._FLEETKIT_HUD_TILES[:] = [Stub()]
        with hct_stderr() as err:
            self.assertEqual(mod.tile_status({}), "hct-sentinel-status")
            self.assertEqual(mod.accent_for("a"), "hct-sentinel-accent")
            self.assertEqual(mod.caretaker_key("a", ["b"]), {"hct": ["a", ["b"]]})
            self.assertEqual(mod.work_key({}), "hct-sentinel-key")
            self.assertEqual(mod.group_attempts([]), "hct-sentinel-groups")
            self.assertEqual(mod._tile({}, {}), "hct-sentinel-tile")
            self.assertEqual(mod.work_tiles([], {}), "hct-sentinel-tiles")
        self.assertEqual(err.getvalue(), "")

    def test_resolver_caches(self):
        mod = hct_load()
        first = mod._fleetkit_hud_tiles()
        self.assertIs(first, mod._fleetkit_hud_tiles())
        self.assertEqual(len(mod._FLEETKIT_HUD_TILES), 1)


class HctFailsLoudly(unittest.TestCase):
    def test_a_missing_package_is_an_import_error_naming_the_directory(self):
        mod = hct_load()
        mod._FLEETKIT_HUD_TILES[:] = []
        real = __import__

        def refuse(name, *a, **k):
            if name.startswith("fleetkit"):
                raise ModuleNotFoundError("No module named 'fleetkit'", name="fleetkit")
            return real(name, *a, **k)
        with mock.patch("builtins.__import__", refuse):
            with self.assertRaises(ImportError) as ctx:
                mod.accent_for("widget-api")
        self.assertIn("fleetkit/ directory missing", str(ctx.exception))
        self.assertIn("No module named 'fleetkit'", str(ctx.exception))
        self.assertEqual(mod._FLEETKIT_HUD_TILES, [])

    def test_a_failure_inside_fleetkit_is_not_called_a_missing_directory(self):
        mod = hct_load()
        mod._FLEETKIT_HUD_TILES[:] = []
        real = __import__

        def broken_import(name, *a, **k):
            if name.startswith("fleetkit"):
                raise ImportError("hct-cannot-import-name", name="fleetkit.hud.tiles")
            return real(name, *a, **k)
        with mock.patch("builtins.__import__", broken_import):
            with self.assertRaises(ImportError) as ctx:
                mod.accent_for("widget-api")
        self.assertIn("hct-cannot-import-name", str(ctx.exception))
        self.assertNotIn("directory missing", str(ctx.exception))

    def test_a_raising_function_propagates_with_its_message(self):
        mod = hct_load()

        class Boom:
            def tile_status(self, row):
                raise RuntimeError("boom")

            def _tile(self, row, owners):
                raise RuntimeError("boom-tile")
        mod._FLEETKIT_HUD_TILES[:] = [Boom()]
        with hct_stderr() as err:
            with self.assertRaises(RuntimeError) as ctx:
                mod.tile_status({"state": "failed"})
            with self.assertRaises(RuntimeError) as ctx2:
                mod._tile({}, {})
        self.assertEqual(str(ctx.exception), "boom")
        self.assertEqual(str(ctx2.exception), "boom-tile")
        self.assertEqual(err.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
