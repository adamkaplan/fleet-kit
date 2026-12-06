"""bin/fleet-heartbeat: tick_pane delegates its decisions to fleetkit.floor.tick (fk-t29) and falls back to its legacy body."""
from __future__ import annotations

import contextlib
import importlib.machinery
import importlib.util
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

FTC_ROOT = Path(__file__).resolve().parents[2]
FTC_NOW = 1700000000.0
FTC_TARGET = {"pane_id": "p1", "tab_id": "t1", "workspace_id": "w1"}


def ftc_module():
    path = str(FTC_ROOT / "bin" / "fleet-heartbeat")
    loader = importlib.machinery.SourceFileLoader("ftc_heartbeat_under_test", path)
    spec = importlib.util.spec_from_loader("ftc_heartbeat_under_test", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class FtcTransport:
    def __init__(self, status="ready", send="accepted"):
        self.status, self.send, self.sent = status, send, []

    def inspect_pane(self, pane_id):
        return self.status, {"pid": 7, "agent_kind": "pi"}

    def send_pane(self, pane_id, message):
        self.sent.append(message)
        return self.send, {}


class FtcBroken:
    """A fleetkit stand-in whose functions fail, selectively."""
    def __init__(self, real, failing):
        self.real, self.failing = real, set(failing)

    def __getattr__(self, name):
        if name in self.failing:
            def boom(*args):
                raise RuntimeError("planted")
            return boom
        return getattr(self.real, name)


class FtcTick(unittest.TestCase):
    def setUp(self):
        self.hb = ftc_module()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.hb._FLEETKIT_TICK[:] = []
        self.hb.build_wake_message = lambda pane_id, now, ps, interval_m: "wake %s" % pane_id
        self.hb.calculate_next_due = lambda pane_id, now, interval_m: now + interval_m * 60
        self.state = {"panes": {}}
        self.writes = []
        self.hb.state_lock = lambda d: contextlib.nullcontext()
        self.hb.read_state = lambda d: self.state
        self.hb.write_state = lambda d, s: self.writes.append(1)
        self.hb.paused = lambda d: False

    def run_tick(self, tick, transport=None):
        transport = transport or FtcTransport()
        err = io.StringIO()
        with redirect_stderr(err):
            out = tick(self.dir, transport, FTC_TARGET, FTC_NOW)
        return out, transport, err.getvalue()

    def test_the_wrapper_answers_like_legacy(self):
        got, tr, _ = self.run_tick(self.hb.tick_pane)
        self.assertEqual(got, "accepted")
        self.assertEqual(tr.sent, ["wake p1"])
        pane = self.state["panes"]["p1"]
        self.assertEqual(pane["unacked_wakes"], 1)
        self.state = {"panes": {}}
        want, _, _ = self.run_tick(self.hb._legacy_tick_pane)
        self.assertEqual(want, got)
        for key in ("unacked_wakes", "next_due", "last_due", "consecutive_defers"):
            self.assertEqual(self.state["panes"]["p1"][key], pane[key], key)

    def test_not_due_and_paused_answer_without_a_write(self):
        self.state = {"panes": {"p1": {"next_due": FTC_NOW + 60}}}
        self.assertEqual(self.run_tick(self.hb.tick_pane)[0], "not_due")
        self.state = {"panes": {}}
        self.hb.paused = lambda d: True
        self.assertEqual(self.run_tick(self.hb.tick_pane)[0], "paused")
        self.assertEqual(self.writes, [])

    def test_absent_fleetkit_answers_from_legacy_silently(self):
        self.hb._FLEETKIT_TICK[:] = [None]
        got, tr, err = self.run_tick(self.hb.tick_pane)
        self.assertEqual((got, err), ("accepted", ""))
        self.assertEqual(len(tr.sent), 1)

    def test_a_failure_before_any_io_falls_back_and_sends_once(self):
        from fleetkit.floor import tick
        self.hb._FLEETKIT_TICK[:] = [FtcBroken(tick, ["claim_slot"])]
        got, tr, err = self.run_tick(self.hb.tick_pane)
        self.assertEqual(got, "accepted")
        self.assertEqual(len(tr.sent), 1)
        self.assertEqual(err.count("fleetkit tick failed"), 1)

    def test_a_missing_function_falls_back(self):
        self.hb._FLEETKIT_TICK[:] = [type("Empty", (), {})]
        got, tr, err = self.run_tick(self.hb.tick_pane)
        self.assertEqual(got, "accepted")
        self.assertIn("fleetkit tick failed", err)

    def test_a_failure_after_the_send_never_sends_again_and_never_raises(self):
        from fleetkit.floor import tick
        for name in ("finish_attempt", "settle_pane"):
            self.state = {"panes": {}}
            self.hb._FLEETKIT_TICK[:] = [FtcBroken(tick, [name])]
            got, tr, err = self.run_tick(self.hb.tick_pane)
            self.assertEqual(got, "accepted", name)
            self.assertEqual(len(tr.sent), 1, name)
            self.assertIn(name, err)
            self.assertEqual(len(self.state["panes"]["p1"]["attempts"]), 1, name)

    def test_a_failed_stderr_write_does_not_raise(self):
        from fleetkit.floor import tick
        self.hb._FLEETKIT_TICK[:] = [FtcBroken(tick, ["claim_slot"])]

        class Dead:
            def write(self, text):
                raise OSError("closed")
        old, sys.stderr = sys.stderr, Dead()
        try:
            got = self.hb.tick_pane(self.dir, FtcTransport(), FTC_TARGET, FTC_NOW)
        finally:
            sys.stderr = old
        self.assertEqual(got, "accepted")

    def test_the_transport_error_class_is_the_daemons_own(self):
        class Boom(FtcTransport):
            def inspect_pane(self, pane_id):
                raise self.hb_unavailable("cli_timeout")
        tr = Boom()
        tr.hb_unavailable = self.hb.Unavailable
        got, _, _ = self.run_tick(self.hb.tick_pane, tr)
        self.assertEqual(got, "cli_timeout")


if __name__ == "__main__":
    unittest.main()
