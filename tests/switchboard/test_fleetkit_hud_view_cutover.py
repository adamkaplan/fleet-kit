"""The S6f-2b cutover, legacy bodies deleted (Phase 3): tools/fleet_hud_view.py delegates merge_caretakers, swarm_view and merge straight to
fleetkit.hud.view and fails loudly without it. Answers are compared with tests/switchboard/golden/fleet_hud_view.json (see tools/golden-hud-view)."""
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


def hvc_digest(obj):
    return hashlib.sha256(repr(obj).encode()).hexdigest()


def hvc_calls(call):
    """The recorded calls; `call(name)` gives the function of that name (the public one, or the legacy body when the golden is generated)."""
    out = [call("merge_caretakers")([dict(r) for r in HVC_CT])]
    out.append(call("merge")(HVC_ROWS, HVC_ROWS[::-1]))
    out.append(call("merge")(None, HVC_ROWS))
    for sw in HVC_SWARMS:
        for now in HVC_NOWS:
            out.append(call("swarm_view")(sw, now))
            out.append(call("swarm_view")(sw, now, {"execution_cost": 1}))
    return out


class HvcDelegates(unittest.TestCase):
    def test_equal_to_golden_and_uses_fleetkit(self):
        mod = hvc_load()
        golden = json.loads((HVC_ROOT / "tests" / "switchboard" / "golden" / "fleet_hud_view.json").read_text())["cutover"]
        with hvc_stderr() as err:
            got = hvc_calls(lambda n: getattr(mod, n))
        self.assertEqual([hvc_digest(x) for x in got], golden["calls"])
        self.assertEqual(err.getvalue(), golden["stderr"])   # the swarm fault lines are the ones the legacy bodies printed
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


class HvcFailsLoudly(unittest.TestCase):
    def _refusing(self, exc):
        real = __import__

        def refuse(name, *a, **k):
            if name.startswith("fleetkit"):
                raise exc
            return real(name, *a, **k)
        return mock.patch("builtins.__import__", refuse)

    def test_a_missing_package_is_an_import_error_naming_the_directory(self):
        mod = hvc_load()
        mod._FLEETKIT_HUD_VIEW[:] = []
        with self._refusing(ModuleNotFoundError("No module named 'fleetkit'", name="fleetkit")):
            with self.assertRaises(ImportError) as ctx:
                mod.merge([], [])
        self.assertIn("fleetkit/ directory missing", str(ctx.exception))
        self.assertEqual(mod._FLEETKIT_HUD_VIEW, [])

    def test_another_import_failure_names_its_real_cause_and_not_a_missing_directory(self):
        mod = hvc_load()
        mod._FLEETKIT_HUD_VIEW[:] = []
        with self._refusing(SyntaxError("bad token in view")):
            with self.assertRaises(ImportError) as ctx:
                mod.merge([], [])
        self.assertIn("SyntaxError: bad token in view", str(ctx.exception))
        self.assertNotIn("directory missing", str(ctx.exception))
        self.assertIsInstance(ctx.exception.__cause__, SyntaxError)

    def test_a_module_missing_inside_fleetkit_is_not_a_missing_directory(self):
        mod = hvc_load()
        mod._FLEETKIT_HUD_VIEW[:] = []
        with self._refusing(ModuleNotFoundError("No module named 'other'", name="other")):
            with self.assertRaises(ImportError) as ctx:
                mod.merge([], [])
        self.assertNotIn("directory missing", str(ctx.exception))
        self.assertIn("ModuleNotFoundError: No module named 'other'", str(ctx.exception))

    def test_a_raising_function_propagates_with_its_type_and_message(self):
        mod = hvc_load()

        class Boom:
            def merge(self, live, ctl):
                raise RuntimeError("boom")
        mod._FLEETKIT_HUD_VIEW[:] = [Boom()]
        with self.assertRaises(RuntimeError) as ctx:
            mod.merge(HVC_ROWS, [])
        self.assertIn("RuntimeError: boom", str(ctx.exception))

    def test_a_bare_exception_still_says_what_it_was(self):
        mod = hvc_load()

        class Boom:
            def merge(self, live, ctl):
                raise RuntimeError()
        mod._FLEETKIT_HUD_VIEW[:] = [Boom()]
        with self.assertRaises(RuntimeError) as ctx:
            mod.merge(HVC_ROWS, [])
        self.assertIn("RuntimeError", str(ctx.exception))

    def test_a_missing_attribute_propagates(self):
        mod = hvc_load()
        mod._FLEETKIT_HUD_VIEW[:] = [object()]
        with self.assertRaises(RuntimeError) as ctx:
            mod.merge_caretakers([dict(r) for r in HVC_CT])
        self.assertIn("AttributeError", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
