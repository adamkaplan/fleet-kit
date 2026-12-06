"""fleetkit.floor.tick: parity with the real tick_pane of bin/fleet-heartbeat."""
from __future__ import annotations

import ast
import copy
import itertools
import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.floor import tick as ftk_tick  # noqa: E402
from fleetkit.floor import health as ftk_health  # noqa: E402

FTK_ROOT = Path(__file__).resolve().parents[2]
FTK_HEARTBEAT = FTK_ROOT / "bin" / "fleet-heartbeat"
FTK_CONSTS = ("ATTEMPT_HISTORY", "TRANSIENT_STATUSES", "STRUCTURAL_STATUSES", "NOT_WAKEABLE_STATUSES")
FTK_NOW = 1700000000.0
FTK_FINISHED = FTK_NOW + 3.0


class FtkUnavailable(Exception):
    pass


def ftk_source_nodes():
    tree = ast.parse(FTK_HEARTBEAT.read_text(encoding="utf-8"))
    out = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "_legacy_tick_pane":
            out["tick_pane"] = node
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name):
            out[node.targets[0].id] = node
    return out


def ftk_utc(ts=None):
    return ftk_tick._utc(ts)


def ftk_next_due(pane_id, now=None, interval_minutes=5.0):
    return now + interval_minutes * 60.0 + len(pane_id)


class FtkTransport:
    def __init__(self, inspect, send=("accepted", {"pid": 7}), raises=None):
        self.inspect, self.send, self.raises, self.sent = inspect, send, raises, []

    def inspect_pane(self, pane_id):
        if self.raises:
            raise self.raises
        return copy.deepcopy(self.inspect)

    def send_pane(self, pane_id, message):
        self.sent.append(message)
        return copy.deepcopy(self.send)


class FtkEnv:
    """In-memory state, pause sentinel and log capture for one tick."""

    def __init__(self, state, paused_seq):
        self.state, self.paused_seq, self.logs, self.writes = state, list(paused_seq), [], 0

    def paused(self, _dir):
        return self.paused_seq.pop(0) if len(self.paused_seq) > 1 else self.paused_seq[0]


def ftk_real_ns(env):
    nodes = ftk_source_nodes()
    keep = [nodes[c] for c in FTK_CONSTS] + [nodes["tick_pane"]]
    import contextlib

    class Log:
        @staticmethod
        def info(fmt, *a):
            env.logs.append(("info", fmt % a))

        @staticmethod
        def warning(fmt, *a):
            env.logs.append(("warning", fmt % a))

        @staticmethod
        def exception(fmt, *a):
            env.logs.append(("exception", fmt % a))

    def write_state(_d, state):
        env.writes += 1

    ns = {
        "time": types.SimpleNamespace(time=lambda: FTK_FINISHED),
        "state_lock": lambda d: contextlib.nullcontext(),
        "read_state": lambda d: env.state,
        "write_state": write_state,
        "paused": env.paused,
        "new_pane": lambda t: {"pane_id": t["pane_id"], "created": True},
        "utc": ftk_utc,
        "calculate_next_due": ftk_next_due,
        "build_wake_message": lambda pane_id, now, ps, interval_m: "wake %s %s" % (pane_id, interval_m),
        "Unavailable": FtkUnavailable,
        "DEFAULT_INTERVAL_MINUTES": ftk_tick.DEFAULT_INTERVAL_MINUTES,
        "compute_pane_health": ftk_health.compute_pane_health,
        "backoff_delay": ftk_health.backoff_delay,
        "logging": Log,
    }
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(FTK_HEARTBEAT), "exec"), ns)
    ns["tick_pane"] = ns["_legacy_tick_pane"]   # the legacy body, since the public name became the wrapper (fk-t29)
    return ns


def ftk_reference(env, transport, target):
    """tick_pane re-composed from fleetkit.floor.tick, same effects as the daemon's."""
    pane_id = target["pane_id"]
    state = env.state
    pane_state = state["panes"].setdefault(pane_id, {"pane_id": pane_id, "created": True})
    early = ftk_tick.gate(pane_state, FTK_NOW, env.paused(None))
    if early:
        return early
    attempt, interval_m = ftk_tick.claim_slot(pane_id, pane_state, FTK_NOW, ftk_next_due)
    env.writes += 1
    status, observed, delivered = ftk_tick.run_transport(
        pane_id, transport, lambda: "wake %s %s" % (pane_id, interval_m),
        lambda: env.paused(None), FtkUnavailable,
        lambda p: env.logs.append(("exception", "pane %s inspection failed" % p)))
    ftk_tick.finish_attempt(attempt, status, observed, FTK_FINISHED)
    pane = state["panes"].setdefault(pane_id, pane_state)
    interval_m, logs = ftk_tick.settle_pane(pane_id, pane, attempt, status, observed,
                                            delivered, FTK_NOW, ftk_next_due)
    env.writes += 1
    env.logs.extend(logs)
    env.logs.append(("info", "pane=%s status=%s interval=%.1fm defers=%d next_due=%s" % (
        pane_id, status, interval_m, pane.get("consecutive_defers", 0), ftk_utc(pane["next_due"]))))
    return status


def ftk_states():
    panes = [None, {}, {"interval_minutes": 10, "next_due": FTK_NOW + 5},
             {"next_due": FTK_NOW - 5, "attempts": [{"status": "x"}] * 25},
             {"next_due": 0, "consecutive_defers": 3, "interval_minutes": 7.5},
             {"next_due": 0, "consecutive_errors": 1, "unacked_wakes": 2},
             {"next_due": 0, "consecutive_errors": 5, "attempts": [{"status": "cli_error"}] * 4},
             {"next_due": 0, "attempts": [{"status": "wrong_agent_kind"}] * 3}]
    return panes


def ftk_transports():
    obs = {"pid": 4, "agent_kind": "pi"}
    out = []
    for st in ("ready", "busy_or_blocked_or_unknown", "draft_or_unknown", "cli_timeout",
               "wrong_agent_kind", "socket_unavailable", "other"):
        out.append(("inspect:" + st, lambda st=st: FtkTransport((st, dict(obs)))))
    for sst in ("accepted", "cli_error", "draft_or_unknown", "zzz"):
        out.append(("send:" + sst, lambda sst=sst: FtkTransport(("ready", dict(obs)), (sst, {"pid": 9}))))
    out.append(("send-none", lambda: FtkTransport(("ready", {}), ("accepted", None))))
    for code in ("cli_error", "cli_timeout", "weird"):
        out.append(("unavail:" + code, lambda code=code: FtkTransport(None, raises=FtkUnavailable(code))))
    out.append(("boom", lambda: FtkTransport(None, raises=RuntimeError("boom"))))
    return out


class TestFleetkitFloorTick(unittest.TestCase):
    def test_tick_parity_over_generated_tables(self):
        count = 0
        for pane, paused_seq, (name, make) in itertools.product(
                ftk_states(), ([False], [True], [False, True]), ftk_transports()):
            state = {"panes": {} if pane is None else {"%7": copy.deepcopy(pane)}}
            runs = []
            for use_real in (True, False):
                env = FtkEnv(copy.deepcopy(state), paused_seq)
                transport = make()
                target = {"pane_id": "%7"}
                if use_real:
                    status = ftk_real_ns(env)["tick_pane"]("d", transport, target, FTK_NOW)
                else:
                    status = ftk_reference(env, transport, target)
                runs.append((status, env.state, env.logs, env.writes, transport.sent))
            with self.subTest(pane=pane, paused=paused_seq, transport=name):
                self.assertEqual(runs[0], runs[1])
            count += 1
        self.assertGreater(count, 100)

    def test_constants_equal_the_daemon_constants(self):
        nodes = ftk_source_nodes()
        for name in FTK_CONSTS:
            value = ast.literal_eval(nodes[name].value)
            self.assertEqual(getattr(ftk_tick, name), value, name)

    def test_gate(self):
        self.assertEqual(ftk_tick.gate({}, 5, True), "paused")
        self.assertEqual(ftk_tick.gate({"next_due": 9}, 5, False), "not_due")
        self.assertIsNone(ftk_tick.gate({"next_due": 5}, 5, False))

    def test_claim_slot_spends_the_slot(self):
        pane = {"interval_minutes": 10}
        attempt, interval = ftk_tick.claim_slot("%1", pane, FTK_NOW, ftk_next_due)
        self.assertEqual(interval, 10.0)
        self.assertEqual(pane["attempts"], [attempt])
        self.assertEqual(attempt["status"], "attempting")
        self.assertEqual(pane["last_due"], FTK_NOW)

    def test_failures_become_statuses(self):
        self.assertEqual(ftk_tick.status_of_unavailable("cli_error"), "cli_error")
        self.assertEqual(ftk_tick.status_of_unavailable("nonsense"), "unavailable")
        seen = []
        status, observed, delivered = ftk_tick.run_transport(
            "%1", FtkTransport(None, raises=ValueError("x")), lambda: "m", lambda: False,
            FtkUnavailable, seen.append)
        self.assertEqual((status, observed, delivered, seen), ("inspection_error", {}, None, ["%1"]))

    def test_pause_between_inspect_and_send_wins(self):
        transport = FtkTransport(("ready", {}))
        status, _o, delivered = ftk_tick.run_transport(
            "%1", transport, lambda: "m", lambda: True, FtkUnavailable, lambda p: None)
        self.assertEqual((status, delivered, transport.sent), ("paused", None, []))


class TestFleetkitFloorTickHygiene(unittest.TestCase):
    def test_imports_only_stdlib_and_fleetkit_floor_and_no_io(self):
        text = (FTK_ROOT / "fleetkit" / "floor" / "tick.py").read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                mods = [node.module or ""]
            else:
                continue
            for mod in mods:
                self.assertTrue(mod.split(".")[0] in ("__future__", "datetime", "fleetkit"), mod)
        for bad in ("open(", "os.", "environ", "logging", "time.time", "subprocess"):
            self.assertNotIn(bad, text, bad)


if __name__ == "__main__":
    unittest.main()
