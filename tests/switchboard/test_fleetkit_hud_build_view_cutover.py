"""The fk-t27 cutover: tools/fleet_hud_view.py delegates build_view to fleetkit.hud.view, with the legacy body as fallback."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import sys
import unittest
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


def bvc_calls(mod, name):
    return [getattr(mod, name)(r, c, n, h, b, "src", "err") for r, c, n, h, b in BVC_CASES]


class BvcDelegates(unittest.TestCase):
    def test_equal_to_legacy_and_uses_fleetkit(self):
        mod = bvc_load()
        with bvc_stderr() as err:
            got = bvc_calls(mod, "build_view")
        want = bvc_calls(mod, "_legacy_build_view")
        self.assertEqual(got, want)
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
        with bvc_stderr() as err:
            view = mod.build_view([{"session_id": "a"}], {}, 1, [object()])
        self.assertEqual(view, mod._legacy_build_view([{"session_id": "a"}], {}, 1, [object()]))
        self.assertIn("hud: view data unusable", err.getvalue())


class BvcFallsBack(unittest.TestCase):
    def test_absent_package_is_silent(self):
        mod = bvc_load()
        mod._FLEETKIT_HUD_VIEW[:] = [None]
        with bvc_stderr() as err:
            got = bvc_calls(mod, "build_view")
        self.assertEqual(got, bvc_calls(mod, "_legacy_build_view"))
        self.assertEqual(err.getvalue(), "")

    def test_raising_function_writes_one_line_and_legacy_answers(self):
        mod = bvc_load()

        class Boom:
            def build_view(self, *a, **k):
                raise RuntimeError("boom")
        mod._FLEETKIT_HUD_VIEW[:] = [Boom()]
        with bvc_stderr() as err:
            got = mod.build_view(BVC_ROWS, {}, 150)
        self.assertEqual(got, mod._legacy_build_view(BVC_ROWS, {}, 150))
        lines = [x for x in err.getvalue().splitlines() if "build_view" in x]   # the legacy body's own merge_caretakers call may add its own line
        self.assertEqual(len(lines), 1)
        self.assertIn("RuntimeError: boom", lines[0])


if __name__ == "__main__":
    unittest.main()
