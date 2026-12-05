"""The S6f-2b cutover: tools/fleet_hud_view.py delegates merge_caretakers, swarm_view and merge to fleetkit.hud.view, with the legacy bodies as fallback."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

HVC_ROOT = Path(__file__).resolve().parents[2]
HVC_CT = [
    {"session": "ct-widget-api-p3ok", "name": "widget-api", "repo": "acme-org/widget-service", "agent": "caretaker"},
    {"session_id": "ct-widget-api-p3ok", "state": "running", "round_num": 2, "updated_at": 5},
    {"session_id": "ct-widget-pool", "state": "idle"},
    {"name": "ct-solo", "state": "x", "rounds": 1},
    {"session_id": "ct-p1"},
]
HVC_ROWS = [
    {"session": "ses_a", "name": "alpha", "agent": "author", "repo": "r"},
    {"session_id": "ses_a", "state": "running", "round_num": 3, "landed_sha": None},
    {"session_id": "ses_b", "state": "landed", "name": None},
    {"name": "ct-widget-api", "mode": "orchestrator"},
    {"id": "x1"}, {}, "junk", None,
]
HVC_SWARMS = [
    None, "x", {}, {"project": "p", "seats": [{"id": 1, "role": "r", "task": 5}, "bad", {"id": None}],
                    "board": [{"kind": "obs", "text": "  a   b " * 20, "author": "z"}] * 10 + ["bad"],
                    "counts": {"obs": 2, "done": True, "claim": 1.5}, "fetched_at": 100},
    {"seats": 5, "board": 5, "counts": 5}, {"board": [{"text": 5}], "fetched_at": True},
]
HVC_NOWS = (None, 150, "2026-01-01T00:00:00Z", True)


def hvc_load():
    spec = importlib.util.spec_from_file_location("hvc_fleet_hud_view", HVC_ROOT / "tools" / "fleet_hud_view.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@contextlib.contextmanager
def hvc_stderr():
    buf = io.StringIO()
    old = sys.stderr
    sys.stderr = buf
    try:
        yield buf
    finally:
        sys.stderr = old


def hvc_calls(mod, prefix):
    out = [getattr(mod, prefix + "merge_caretakers")([dict(r) for r in HVC_CT])]
    out.append(getattr(mod, prefix + "merge")(HVC_ROWS, HVC_ROWS[::-1]))
    out.append(getattr(mod, prefix + "merge")(None, HVC_ROWS))
    for sw in HVC_SWARMS:
        for now in HVC_NOWS:
            out.append(getattr(mod, prefix + "swarm_view")(sw, now))
            out.append(getattr(mod, prefix + "swarm_view")(sw, now, {"execution_cost": 1}))
    return out


class HvcDelegates(unittest.TestCase):
    def test_equal_to_legacy_and_uses_fleetkit(self):
        mod = hvc_load()
        with hvc_stderr() as err:
            got = hvc_calls(mod, "")
        with hvc_stderr() as want_err:
            want = hvc_calls(mod, "_legacy_")
        self.assertEqual(got, want)
        self.assertEqual(err.getvalue(), want_err.getvalue())   # the swarm fault lines are the legacy ones
        self.assertNotIn("fleetkit ", err.getvalue())
        self.assertIsNotNone(mod._fleetkit_hud_view())

    def test_the_public_names_return_what_fleetkit_returns(self):
        mod = hvc_load()

        class Stub:
            merge_caretakers = staticmethod(lambda rows: "hvc-ct")
            swarm_view = staticmethod(lambda swarm, now, cost=None, note=None: "hvc-swarm")
            merge = staticmethod(lambda live, ctl: "hvc-merge")
        mod._FLEETKIT_HUD_VIEW[:] = [Stub()]
        with hvc_stderr() as err:
            self.assertEqual(mod.merge_caretakers([]), "hvc-ct")
            self.assertEqual(mod.swarm_view({}, 1), "hvc-swarm")
            self.assertEqual(mod.merge([], []), "hvc-merge")
        self.assertEqual(err.getvalue(), "")

    def test_resolver_caches(self):
        mod = hvc_load()
        first = mod._fleetkit_hud_view()
        self.assertIs(first, mod._fleetkit_hud_view())
        self.assertEqual(len(mod._FLEETKIT_HUD_VIEW), 1)

    def test_the_swarm_fault_line_still_reaches_stderr(self):
        mod = hvc_load()

        class Bad(dict):
            def get(self, *a):
                raise ValueError("x")
        with hvc_stderr() as err:
            self.assertIsNone(mod.swarm_view(Bad(), 1))
        self.assertIn("hud: swarm data unusable (ValueError)", err.getvalue())


class HvcFallsBack(unittest.TestCase):
    def test_absent_package_is_silent(self):
        mod = hvc_load()
        mod._FLEETKIT_HUD_VIEW[:] = [None]
        with hvc_stderr() as err:
            got = hvc_calls(mod, "")
        with hvc_stderr() as want_err:
            want = hvc_calls(mod, "_legacy_")
        self.assertEqual(got, want)
        self.assertEqual(err.getvalue(), want_err.getvalue())
        self.assertNotIn("fleetkit ", err.getvalue())

    def test_raising_function_writes_one_line_each_time(self):
        mod = hvc_load()

        class Boom:
            def merge(self, live, ctl):
                raise RuntimeError("boom")
        mod._FLEETKIT_HUD_VIEW[:] = [Boom()]
        with hvc_stderr() as err:
            a = mod.merge(HVC_ROWS, [])
            b = mod.merge(HVC_ROWS, [])
        self.assertEqual(a, mod._legacy_merge(HVC_ROWS, []))
        self.assertEqual(a, b)
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("merge", lines[0])
        self.assertIn("RuntimeError: boom", lines[0])

    def test_a_missing_attribute_writes_a_line_and_falls_back(self):
        mod = hvc_load()
        mod._FLEETKIT_HUD_VIEW[:] = [object()]
        with hvc_stderr() as err:
            got = mod.merge_caretakers([dict(r) for r in HVC_CT])
        self.assertEqual(got, mod._legacy_merge_caretakers([dict(r) for r in HVC_CT]))
        self.assertEqual(len(err.getvalue().splitlines()), 1)
        self.assertIn("AttributeError", err.getvalue())


if __name__ == "__main__":
    unittest.main()
