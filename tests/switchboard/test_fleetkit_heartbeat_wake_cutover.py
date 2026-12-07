"""bin/fleet-heartbeat delegates the wake message and the two composer detectors to fleetkit.floor.wake (legacy bodies deleted, Phase 3): the public names agree with the golden results, and a missing or failing fleetkit is loud."""
from __future__ import annotations

import contextlib
import importlib.machinery
import importlib.util
import hashlib
import io
import json
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

HWC_ROOT = Path(__file__).resolve().parents[2]
HWC_ISO = "2024-01-01T00:00:00+00:00"
HWC_BASE = datetime.fromisoformat(HWC_ISO).timestamp()
HWC_CMD = "/opt/fleet/heartbeat-ack"
HWC_GOLDEN = json.loads((HWC_ROOT / "tests" / "switchboard" / "golden" / "heartbeat_wake.json").read_text(encoding="utf-8"))


def hwc_load():
    path = str(HWC_ROOT / "bin" / "fleet-heartbeat")
    loader = importlib.machinery.SourceFileLoader("hwc_fleet_heartbeat", path)
    spec = importlib.util.spec_from_loader("hwc_fleet_heartbeat", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    mod.ack_command = lambda: HWC_CMD
    return mod


@contextlib.contextmanager
def hwc_stderr():
    buf = io.StringIO()
    old = sys.stderr
    sys.stderr = buf
    try:
        yield buf
    finally:
        sys.stderr = old


def hwc_states():
    out = [{}, {"unacked_wakes": 2}, {"unacked_wakes": 3}, {"unacked_wakes": 7, "last_ack": "x"}]
    for stamp in (None, "garbage", HWC_ISO, "2023-06-01T00:00:00+00:00"):
        out.append({"last_accepted": stamp})
        out.append({"last_accepted": stamp, "unacked_wakes": 4})
    return out


def hwc_screens():
    bar = "\u2500" * 24
    oc_bottom = "  \u2579" + "\u2580" * 30
    oc = ["", "", "", "  \u2503", "  \u2503", "  \u2503", "  \u2503  build auto \u00b7 model x", oc_bottom]
    out = ["", "x", "\n", "\x1b[0m", "\n".join(oc), "\n".join(oc[:3] + ["  \u2503  draft"] + oc[4:]),
           "\n".join(oc[:6] + oc[7:])]
    for n in range(0, 5):
        out.append("\n".join(["header", bar, "", bar] + ["footer %d" % i for i in range(n)]))
        out.append("\n".join(["header", bar, "typed", bar] + ["f"] * n))
    return out


def hwc_digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def hwc_calls(mod):
    out = []
    for st in hwc_states():
        for m in (1, 5, 7.5, 30):
            for now in (HWC_BASE - 10, HWC_BASE, HWC_BASE + 900, HWC_BASE + 10 ** 6):
                out.append(hwc_digest(mod.build_wake_message("p1", now, st, m, HWC_CMD)))
    for scr in hwc_screens():
        out.append(mod.opencode_empty_composer(scr))
        out.append(mod.pi_empty_composer(scr))
    return out


class HwcDelegates(unittest.TestCase):
    def test_equal_to_the_golden_results_and_silent(self):
        mod = hwc_load()
        with hwc_stderr() as err:
            self.assertEqual(hwc_calls(mod), HWC_GOLDEN["cutover"])
        self.assertEqual(err.getvalue(), "")
        self.assertIsNotNone(mod._fleetkit_wake())

    def test_default_command_is_resolved_in_the_script(self):
        mod = hwc_load()
        a = mod.build_wake_message("p1", HWC_BASE, {}, 5)
        self.assertEqual(hwc_digest(a), HWC_GOLDEN["default_command_digest"])
        self.assertIn(HWC_CMD, a)

    def test_the_public_names_return_what_fleetkit_returns(self):
        mod = hwc_load()
        seen = []

        class Stub:
            @staticmethod
            def build_wake_message(*a):
                seen.append(a)
                return "hwc-msg"
            opencode_empty_composer = staticmethod(lambda s: "hwc-oc")
            pi_empty_composer = staticmethod(lambda s: "hwc-pi")
        mod._FLEETKIT_WAKE[:] = [Stub()]
        with hwc_stderr() as err:
            self.assertEqual(mod.build_wake_message("p", 1, {}, 5), "hwc-msg")
            self.assertEqual(mod.opencode_empty_composer(""), "hwc-oc")
            self.assertEqual(mod.pi_empty_composer(""), "hwc-pi")
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(seen[0][-1], HWC_CMD)

    def test_fleetkit_owns_the_constants_and_the_script_keeps_no_copy(self):
        mod = hwc_load()
        fk = mod._fleetkit_wake()
        for name in ("NON_ACK_ESCALATION_THRESHOLD", "PI_FOOTER_MAX_LINES"):
            self.assertEqual(getattr(fk, name), HWC_GOLDEN["constants"][name], name)
            self.assertFalse(hasattr(mod, name), name)
        self.assertEqual(sorted(mod.WAKEABLE_KINDS), sorted(fk.WAKEABLE_KINDS))

    def test_resolver_caches(self):
        mod = hwc_load()
        first = mod._fleetkit_wake()
        self.assertIs(first, mod._fleetkit_wake())
        self.assertEqual(len(mod._FLEETKIT_WAKE), 1)


class HwcFailsLoudly(unittest.TestCase):
    def test_an_import_failure_raises_naming_the_fleetkit_directory(self):
        mod = hwc_load()
        mod._FLEETKIT_WAKE[:] = []
        saved = {k: sys.modules.pop(k) for k in list(sys.modules) if k == "fleetkit" or k.startswith("fleetkit.")}
        sys.modules["fleetkit"] = None   # an import of it raises ImportError
        try:
            for call in (lambda: mod.pi_empty_composer("x"), lambda: mod.build_wake_message("p", 1, {}, 5)):
                with self.assertRaises(ImportError) as ctx:
                    call()
                self.assertIn("fleetkit/ directory", str(ctx.exception))
        finally:
            sys.modules.pop("fleetkit", None)
            sys.modules.update(saved)
        self.assertEqual(mod._FLEETKIT_WAKE, [])

    def test_a_raising_function_propagates_as_the_daemons_error_with_the_same_message(self):
        mod = hwc_load()

        class Boom:
            def opencode_empty_composer(self, screen):
                raise RuntimeError("boom")
        mod._FLEETKIT_WAKE[:] = [Boom()]
        with hwc_stderr() as err:
            with self.assertRaises(mod.FleetkitError) as ctx:
                mod.opencode_empty_composer("x")
            with self.assertRaises(mod.FleetkitError):
                mod.pi_empty_composer("x")   # attribute missing: the same class
        self.assertEqual(str(ctx.exception), "boom")
        self.assertEqual(err.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
