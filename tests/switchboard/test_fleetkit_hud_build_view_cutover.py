"""The fk-t27 cutover, legacy body deleted (Phase 3): tools/fleet_hud_view.py delegates build_view straight to fleetkit.hud.view and fails
loudly without it. Answers are compared with tests/switchboard/golden/fleet_hud_view.json (see tools/golden-hud-view)."""
from __future__ import annotations

import contextlib
import importlib.util
import hashlib
import io
import json
import sys
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

BVC_ROOT = Path(__file__).resolve().parents[2]
BVC_ROWS = [
    {"session": "ct-widget-api-p3ok", "name": "widget-api", "repo": "acme-org/widget-service", "agent": "caretaker", "updated_at": 5},
    {"session_id": "ct-widget-api-p3ok", "state": "running", "round_num": 2},
    {"session": "ses_a", "name": "alpha", "agent": "author", "repo": "acme-org/widget-service", "state": "running", "branch": "widget-api/x"},
    {"session_id": "ses_b", "state": "landed", "repo": "acme-org/other"},
    {"id": "x1"}, {}, "junk", None,
]
BVC_CASES = [
    (BVC_ROWS, {}, 150, None, None),
    (BVC_ROWS, {"acme-org/other": "widget-api"}, 150, [("widget-api", "idle")], 10),
    (BVC_ROWS, None, None, None, None),
    (BVC_ROWS, {}, "2026-01-01T00:00:00Z", None, None),
    (None, {}, 1, None, None),
    ("junk", 5, 1, 7, "x"),
]


def bvc_load():
    spec = importlib.util.spec_from_file_location("bvc_fleet_hud_view", BVC_ROOT / "tools" / "fleet_hud_view.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@contextlib.contextmanager
def bvc_stderr():
    buf = io.StringIO()
    old = sys.stderr
    sys.stderr = buf
    try:
        yield buf
    finally:
        sys.stderr = old


def bvc_digest(obj):
    return hashlib.sha256(repr(obj).encode()).hexdigest()


def bvc_calls(fn):
    """The recorded calls of a build_view function (the public one, or the legacy body when the golden is generated)."""
    return [fn(r, c, n, h, b, "src", "err") for r, c, n, h, b in BVC_CASES]


class BvcDelegates(unittest.TestCase):
    def test_equal_to_golden_and_uses_fleetkit(self):
        mod = bvc_load()
        golden = json.loads((BVC_ROOT / "tests" / "switchboard" / "golden" / "fleet_hud_view.json").read_text())["build_cutover"]
        with bvc_stderr() as err:
            got = bvc_calls(mod.build_view)
        self.assertEqual([bvc_digest(x) for x in got], golden["calls"])
        self.assertNotIn("fleetkit ", err.getvalue())
        self.assertIsNotNone(mod._fleetkit_hud_view())

    def test_the_siblings_are_passed_to_fleetkit(self):
        mod = bvc_load()
        seen = {}

        class Stub:
            @staticmethod
            def build_view(*args, **kw):
                seen.update(kw)
                seen["args"] = args
                return "bvc-view"
        mod._FLEETKIT_HUD_VIEW[:] = [Stub()]
        self.assertEqual(mod.build_view([], {}, 1), "bvc-view")
        self.assertIs(seen["velocity"], mod._velocity.velocity)
        self.assertIs(seen["idle"], mod._health.check_idle_caretakers)
        self.assertEqual(len(seen["args"]), 7)

    def test_a_view_fault_is_named_on_stderr_and_stays_an_empty_view(self):
        mod = bvc_load()
        golden = json.loads((BVC_ROOT / "tests" / "switchboard" / "golden" / "fleet_hud_view.json").read_text())["build_cutover"]
        with bvc_stderr() as err:
            view = mod.build_view([{"session_id": "a"}], {}, 1, [object()])
        self.assertEqual(bvc_digest(view), golden["fault_view"])
        self.assertIn("hud: view data unusable", err.getvalue())


class BvcFailsLoudly(unittest.TestCase):
    def test_a_missing_package_is_an_import_error_naming_the_directory(self):
        mod = bvc_load()
        mod._FLEETKIT_HUD_VIEW[:] = []
        real = __import__

        def refuse(name, *a, **k):
            if name.startswith("fleetkit"):
                raise ModuleNotFoundError("No module named 'fleetkit'", name="fleetkit")
            return real(name, *a, **k)
        with mock.patch("builtins.__import__", refuse):
            with self.assertRaises(ImportError) as ctx:
                mod.build_view(BVC_ROWS, {}, 150)
        self.assertIn("fleetkit/ directory missing", str(ctx.exception))

    def test_a_raising_function_propagates_with_its_type_and_message(self):
        mod = bvc_load()

        class Boom:
            def build_view(self, *a, **k):
                raise RuntimeError("boom")
        mod._FLEETKIT_HUD_VIEW[:] = [Boom()]
        with self.assertRaises(RuntimeError) as ctx:
            mod.build_view(BVC_ROWS, {}, 150)
        self.assertIn("RuntimeError: boom", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
