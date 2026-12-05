"""Test classes moved out of bin/test-switchboard (text unchanged): cases_15."""
import argparse
import ast
import traceback
import base64
import calendar
import collections
import concurrent.futures
import multiprocessing
import contextlib
import errno
import copy
import datetime as _dt
import fcntl
import gzip
import fnmatch
import hashlib
import hmac
import importlib.machinery
import importlib.util
import inspect
import http.client
import io
import itertools
import select
import json
import os
from pathlib import Path
import re
from urllib.parse import unquote
import shlex
import shutil
import textwrap
import zipfile
import signal
import socket
import stat
import tarfile
import subprocess
import sys
import sysconfig
import tempfile
import threading
import time
import types
import unittest
import uuid
import urllib.parse
from unittest import mock
from support.core import Base, SAFE_PATH
from support.fake_jev import GIT_SHIM, SHIM
from support.installs_and_keys import GOOD_DONE_WHEN, GOOD_PLAN
from support.loader import SWITCHBOARD, SWITCHBOARD_SOURCE_FILES, captured, sb, switchboard_source
from support.paths import BIN, REPO
from support.installer_tables import ORIGINAL_MEMORY_READING, ORIGINAL_PROCESS_TABLE
from support.orders_and_adapters import FakePruneDocker, janitor_review
from support.wire_fakes import FAKE_HERDR, FAKE_OPENCODE
from support.herdr_world import World


class TestEngineCLI(Base):
    def setUp(self):
        super().setUp()
        self.world = World(self, agents=("platform", "coder"))
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})

    def main(self, *argv):
        with captured() as (out, err):
            code = sb.main(list(argv), runner=self.world.route, now=self.world.clock.now,
                           wait=lambda sock, seconds: False, socket_call=self.world.herdr.socket)
        return code, out.getvalue(), err.getvalue()

    def test_send_identifies_the_caller_by_its_pane_and_delivers_at_once(self):
        os.environ["HERDR_PANE_ID"] = self.world.panes["coder"]
        code, out, err = self.main("send", "platform", "--issue", "7", "PR", "is", "up")
        self.assertEqual(code, 0, err)
        (admitted,) = self.world.admissions("platform")
        self.assertEqual(out.strip(), admitted["id"])
        (key,) = admitted["keys"]
        self.assertTrue(key.startswith("send:coder:"), key)
        self.assertIn("- send from coder (issue #7): PR is up", admitted["text"])
        self.assertTrue(admitted["resume"])
        cli = [e for e in self.world.audit() if e["event"] == "v2.synthetic"]
        self.assertEqual({e["actor"] for e in cli}, {"cli"})

    def test_send_is_a_note_while_you_talk_to_the_recipient(self):
        self.world.you("platform")
        os.environ["HERDR_PANE_ID"] = self.world.panes["coder"]
        self.assertEqual(self.main("send", "platform", "hi")[0], 0)
        self.assertFalse(self.world.admissions("platform")[0]["resume"])

    def test_send_without_a_known_caller_is_refused(self):
        code, _, err = self.main("send", "platform", "hi")
        self.assertEqual(code, 1)
        self.assertIn("HERDR_PANE_ID", err)
        stranger = self.world.v2.create_session({})
        self.world.herdr.add("w5:p5", stranger)
        os.environ["HERDR_PANE_ID"] = "w5:p5"
        code, _, err = self.main("send", "platform", "hi")
        self.assertEqual(code, 1)
        self.assertIn("not a fleet agent", err)
        self.assertEqual(self.world.v2.writes, [])

    def test_from_is_only_for_the_lab(self):
        os.environ.pop(sb.LAB_ENV)
        code, _, err = self.main("send", "platform", "--from", "coder", "hi")
        self.assertEqual(code, 2)
        self.assertIn("only for the Lab", err)
        os.environ[sb.LAB_ENV] = "1"
        self.assertEqual(self.main("send", "platform", "--from", "coder", "hi")[0], 0)

    def test_a_held_send_says_why_and_sends_nothing(self):
        self.world.herdr.panes[self.world.panes["platform"]]["status"] = "blocked"
        code, out, err = self.main("send", "platform", "--from", "coder", "hi")
        self.assertEqual((code, out), (0, ""))
        self.assertIn("blocked", err)
        self.assertIn("held for platform: platform is blocked; it will be delivered when it unblocks", err)
        self.assertEqual(self.world.v2.writes, [])
        self.assertEqual(self.main("send", "nobody", "--from", "coder", "hi")[0], sb.EXIT_HELD)

    def test_pending_is_read_only_and_says_why(self):
        self.world.fact("platform", "lab.fact:1", "First")
        self.world.tick(10)
        code, out, _ = self.main("pending", "platform")
        self.assertEqual(code, 0)
        self.assertIn("lab.fact:1", out)
        self.assertIn("wait (batching until", out)
        code, out, _ = self.main("pending", "platform", "--json")
        self.assertEqual(json.loads(out)["plan"]["action"], "wait")
        self.assertEqual(self.world.v2.writes, [])
        self.assertEqual(self.world.audit(), [])

    def test_status_lists_the_fleet(self):
        self.world.fact("ghost", "lab.fact:9")
        code, out, _ = self.main("status")
        self.assertEqual(code, 0, out)
        self.assertIn("2 fleet agent(s)", out)
        self.assertRegex(out, r"platform +idle +ses_")
        self.assertRegex(out, r"ghost +\(not found\) +1 pending: wait")
        report = json.loads(self.main("status", "--json")[1])
        self.assertEqual([a["name"] for a in report["agents"]["list"]], ["coder", "ghost", "platform"])
        self.assertEqual(self.world.v2.writes, [])

    def test_run_once_delivers_and_reports(self):
        self.world.fact("platform", "lab.fact:1")
        self.world.tick(90)
        code, out, _ = self.main("run", "--once", "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(json.loads(out)["sent"]), 1)
        self.assertEqual(len(self.world.admissions("platform")), 1)

    def test_run_once_under_crash_after_send_exits_like_a_crash(self):
        self.world.fact("platform", "lab.fact:1")
        self.world.tick(90)
        os.environ[sb.FAULT_ENV] = "crash-after-send"
        code, _, err = self.main("run", "--once")
        self.assertEqual(code, sb.EXIT_CRASH)
        self.assertIn("crashed", err)

    def test_an_unconfigured_v2_is_refused_before_anything_runs(self):
        self.write_config({"herdr": FAKE_HERDR})
        for argv in (("run", "--once"), ("send", "platform", "--from", "coder", "x"), ("pending", "platform")):
            code, _, err = self.main(*argv)
            self.assertEqual(code, 1, argv)
            self.assertIn("'opencode' is not configured", err)
        self.assertEqual(self.world.v2.calls + self.world.herdr.calls, [])

    def test_real_processes_answer_in_one_line_when_v2_is_down(self):
        opencode = self.fake_bin("opencode", "echo '{\"name\":\"Down\"}'\necho 'HTTP 503 Service Unavailable' >&2\nexit 1\n")
        agent = '{"pane_id":"w1:p1","agent_status":"idle","agent_session":"ses_1"}'
        herdr = self.fake_bin("herdr", "echo '{\"result\":{\"agents\":[%s],\"agent\":%s}}'\n" % (agent, agent))
        self.write_config({"opencode": str(opencode), "herdr": str(herdr), "call_timeout_seconds": 5})
        os.environ["HERDR_PANE_ID"] = "w1:p1"
        for argv, code in ((("run", "--once"), 0), (("pending", "platform"), 0), (("send", "platform", "hi"), 1)):
            with self.subTest(argv=argv):
                proc = self.run_cli(SWITCHBOARD, *argv)
                self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
                self.assertNotIn("Traceback", proc.stdout + proc.stderr)
        self.assertIn("v2 unreachable: http 503", self.run_cli(SWITCHBOARD, "pending", "platform").stdout)


class TestDaemon(Base):
    def setUp(self):
        super().setUp()
        self.world = World(self, agents=("platform",))

    def test_a_forgotten_fake_cannot_reach_a_real_binary(self):
        # Every test runs with PATH pinned; default clients find nothing to run.
        self.assertIsNone(shutil.which("herdr"))
        self.assertIsNone(shutil.which("opencode"))
        with self.assertRaises(sb.HerdrError) as caught:
            sb.HerdrClient(sb.DEFAULTS["herdr"]).agent_list()
        self.assertEqual(caught.exception.reason, "unavailable")

    def test_the_lock_admits_one_run(self):
        with sb.single_instance(self.world.state):
            with self.assertRaises(sb.LockError) as caught:
                with sb.single_instance(self.world.state):
                    pass
            self.assertIn("pid %d" % os.getpid(), str(caught.exception))
        with sb.single_instance(self.world.state):
            pass  # released when the holder ended
        self.assertEqual(stat.S_IMODE((self.world.state / "run.lock").stat().st_mode), 0o600)

    def test_run_refuses_while_another_holds_the_lock(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        with sb.single_instance(self.world.state):
            with captured() as (_, err):
                code = sb.main(["run", "--once"], runner=self.world.route, now=self.world.clock.now)
        self.assertEqual(code, 1)
        self.assertIn("holds", err.getvalue())

    def test_the_loop_passes_every_poll_and_survives_a_failing_pass(self):
        sleeps = []
        engine = self.world.engine
        real = engine.run_pass
        calls = []

        def run_pass():
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError("one bad pass")
            return real()

        engine.run_pass = run_pass
        self.assertEqual(sb.run_daemon(engine, self.world.state, 5, lambda sock, t: sleeps.append(t), passes=3), 3)
        self.assertEqual(sleeps, [5, 5])
        self.assertTrue(any(e["event"] == "error" and e["detail"]["step"] == "pass" for e in self.world.audit()))

    def test_run_without_once_stops_cleanly_on_interrupt(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "poll_seconds": 7})
        sleeps = []

        def wait(sock, seconds):
            sleeps.append(seconds)
            if len(sleeps) == 2:
                raise KeyboardInterrupt

        code = sb.main(["run"], runner=self.world.route, now=self.world.clock.now, wait=wait)
        self.assertEqual((code, sleeps), (0, [7, 7]))


class TestDaemonRelayLoop(Base):
    """#1477: the relay is not pulled inline after run_pass; it has its own loop, so a stuck relay does not stall passes."""

    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(sys.modules, {sb.__name__: sb})   # run_daemon looks its own module up by name (strictly: a missing host fails the start)
        patch.start()
        self.addCleanup(patch.stop)
        self.world = World(self, agents=("platform",))

    def test_a_blocked_relay_does_not_stop_the_engine_passes(self):
        import os as _os
        relay = sb.load_module("cloud_relay_daemon")
        gate, orig = threading.Event(), relay.pass_if_configured
        entered = threading.Event()
        relay.pass_if_configured = lambda *a, **k: (entered.set(), gate.wait(20))
        env = {"FLEET_RELAY_HUB_URL": "http://127.0.0.1:9", "FLEET_RELAY_HUB_TOKEN_FILE": "/nonexistent"}
        saved = {k: _os.environ.get(k) for k in env}
        _os.environ.update(env)
        try:
            self.assertEqual(sb.run_daemon(self.world.engine, self.world.state, 5, lambda sock, t: None, passes=3, relay_engine=lambda: self.world.engine), 3)   # returns while the relay is still blocked
            self.assertTrue(entered.wait(30))   # the relay did run, and was still blocked while the passes completed
        finally:
            gate.set()
            relay.pass_if_configured = orig
            for k, v in saved.items():
                _os.environ.pop(k, None) if v is None else _os.environ.__setitem__(k, v)

    def test_twenty_calls_are_answered_inside_the_wait_while_a_45_second_pass_runs(self):
        """S1/S2 on the real run_daemon with a fake 45 s engine pass (fake clock). Each call is answered by the relay loop while the
        pass is still running. Mutant: the relay pulled inline after run_pass: the pass waits for an answer that only comes after it,
        so the first wait times out and fewer than 20 calls are answered."""
        import os as _os
        relay = sb.load_module("cloud_relay_daemon")
        import importlib.machinery, importlib.util, tempfile
        loader = importlib.machinery.SourceFileLoader("t_relay_daemon_tests", str(Path(sb.__file__).parent / "test-cloud-relay-daemon"))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        rt = importlib.util.module_from_spec(spec)
        loader.exec_module(rt)   # its FakeBackend and FakeHub; the Executor is the REAL one, on a temp ledger
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        backend, hub = rt.FakeBackend(), rt.FakeHub()
        real_exec = rt.relay.Executor(tmp.name, backend, lambda: 1000)
        clock, answered = [0.0], {}
        pending_cid = "r-pending"   # a report claimed and never delivered, as in the S13 proof: its replay is refused 409
        real_exec.reports.claim(rt.CODER, pending_cid, {"command": "report", "pr": rt.PR, "args": rt.relay.args_digest({"state": "done", "text": "x"}), "state": "pending"})

        got = threading.Event()

        def pull(*a, **k):
            def post(rid, body):
                answered[rid] = (clock[0], body)
                hub.post(rid, body)
                got.set()
            return relay.pass_once(real_exec, hub.fetch, post)
        orig_pull, orig_cadence = relay.pass_if_configured, relay.CADENCE
        relay.pass_if_configured, relay.CADENCE = pull, 0.01
        saved = {k: _os.environ.get(k) for k in ("FLEET_RELAY_HUB_URL", "FLEET_RELAY_HUB_TOKEN_FILE")}
        _os.environ.update({"FLEET_RELAY_HUB_URL": "http://127.0.0.1:9", "FLEET_RELAY_HUB_TOKEN_FILE": "/nonexistent"})
        asked, pass_end = {}, []
        lock = threading.Lock()
        engine, real = self.world.engine, self.world.engine.run_pass

        def long_pass():
            if pass_end:
                return real()
            for i in range(20):   # a pod call every 2 s of fake time; the pass lasts 45 s of fake time
                clock[0] = 2.0 * i
                kind = i % 4
                if kind == 0:
                    rid = hub.submit(rt.CODER, "prove", cid="c%d" % i, **rt.PROVE)
                elif kind == 1:
                    rid = hub.submit(rt.TESTER, "verdict", cid="c%d" % i, **rt.VERDICT)
                elif kind == 2:
                    rid = hub.submit(rt.CODER, "gates", head=None, cid="c%d" % i)
                else:
                    rid = hub.submit(rt.CODER, "report", head=None, cid=pending_cid if i == 3 else "c%d" % i, state="done", text="x")
                asked[rid] = clock[0]
                got.wait(60)   # a loose bound (the loop answers by its own cadence): the assertions below count answers, not seconds
                got.clear()
            clock[0] = 45.0
            pass_end.append(clock[0])
        engine.run_pass = long_pass
        try:
            sb.run_daemon(engine, self.world.state, 5, lambda sock, t: None, passes=1, relay_engine=lambda: engine)
        finally:
            relay.pass_if_configured, relay.CADENCE = orig_pull, orig_cadence
            for k, v in saved.items():
                _os.environ.pop(k, None) if v is None else _os.environ.__setitem__(k, v)
        self.assertEqual(len(answered), 20)
        statuses = [answered[r][1]["status"] for r in sorted(asked)]
        self.assertEqual(statuses, [409 if i == 3 else 200 for i in range(20)])   # the pending report is refused as the real executor does
        self.assertEqual(answered["%032x" % 4][1]["reason"], rt.relay.PENDING_REASON)
        self.assertLess(max(v[0] for v in answered.values()), pass_end[0])   # all answered while the 45 s pass was still running

    def test_without_a_hub_the_audit_is_that_of_the_bare_passes(self):
        """U3: FLEET_RELAY_HUB_URL unset: run_daemon writes the audit bytes of the same 3 bare engine passes (the loop body before the
        relay existed). Mutant: a relay loop started with no hub adds a thread and relay lines."""
        import os as _os
        saved = _os.environ.pop("FLEET_RELAY_HUB_URL", None)
        relay, started = sb.load_module("cloud_relay_daemon"), []
        orig_run = relay.RelayLoop.run
        relay.RelayLoop.run = lambda loop: started.append(1)
        try:
            sb.run_daemon(self.world.engine, self.world.state, 5, lambda sock, t: None, passes=3, relay_engine=lambda: self.world.engine)
            relay.RelayLoop.run = orig_run
            self.assertEqual(started, [])   # no relay thread ran
            via_daemon = self.world.audit()
            other = World(self, agents=("platform",))
            for _ in range(3):
                other.engine.run_pass()
            bare = other.audit()
        finally:
            if saved is not None:
                _os.environ["FLEET_RELAY_HUB_URL"] = saved
        def lines(rows):   # the clock stamp is real time (and repeats are rate-limited by it): compare what was said, byte for byte
            return sorted({json.dumps({k: v for k, v in r.items() if k != "ts"}, sort_keys=True) for r in rows})
        self.assertEqual(lines(via_daemon), lines(bare))
        self.assertFalse([r for r in via_daemon if str(r.get("event")).startswith("relay.")])

    def relay_env(self):
        import os as _os
        env = {"FLEET_RELAY_HUB_URL": "http://127.0.0.1:9", "FLEET_RELAY_HUB_TOKEN_FILE": "/nonexistent"}
        saved = {k: _os.environ.get(k) for k in env}
        _os.environ.update(env)

        def restore():
            for k, v in saved.items():
                _os.environ.pop(k, None) if v is None else _os.environ.__setitem__(k, v)
        self.addCleanup(restore)

    def test_a_start_loop_that_raises_does_not_stop_the_daemon(self):
        self.relay_env()
        relay = sb.load_module("cloud_relay_daemon")
        orig = relay.start_loop

        def boom(*a, **k):
            raise RuntimeError("no relay today")
        relay.start_loop = boom
        self.addCleanup(setattr, relay, "start_loop", orig)
        self.assertEqual(sb.run_daemon(self.world.engine, self.world.state, 5, lambda sock, t: None, passes=3, relay_engine=lambda: self.world.engine), 3)
        failures = [e for e in self.world.audit() if e["event"] == "error" and e["detail"].get("step") == "pass"]
        self.assertEqual(len(failures), 1)

    def test_the_relay_loop_is_stopped_when_run_daemon_returns(self):
        self.relay_env()
        relay = sb.load_module("cloud_relay_daemon")
        orig_pull, orig_start, loops = relay.pass_if_configured, relay.start_loop, []
        relay.pass_if_configured = lambda *a, **k: 0
        relay.start_loop = lambda *a, **k: (loops.append(orig_start(*a, **k)), loops[-1])[1]
        self.addCleanup(setattr, relay, "pass_if_configured", orig_pull)
        self.addCleanup(setattr, relay, "start_loop", orig_start)
        sb.run_daemon(self.world.engine, self.world.state, 5, lambda sock, t: None, passes=2, relay_engine=lambda: self.world.engine)
        self.assertEqual(len(loops), 1)
        self.assertFalse(loops[0].thread.is_alive())   # stop() ran in the finally and the loop (a 5 s wait) ended at once

    def test_a_hub_without_a_relay_engine_is_audited_and_the_passes_go_on(self):
        self.relay_env()
        self.assertEqual(sb.run_daemon(self.world.engine, self.world.state, 5, lambda sock, t: None, passes=2), 2)
        failures = [e for e in self.world.audit() if e["event"] == "error" and e["detail"].get("step") == "pass"]
        self.assertEqual(len(failures), 1)
        self.assertIn("engine factory", json.dumps(failures[0]["detail"]))

    def relayed_report_during_a_pass(self, relay_engine):
        """The pass thread discovers and holds its result while the relay thread relays a `report` (the real SwitchboardBackend.report on the
        engine the loop was given). Returns (the pass's discovery is still the engine's, the riders recorded, the errors)."""
        self.relay_env()
        world = self.world
        world.add_agent("coder", fleet={"role": "coder", "reports_to": "platform"})
        relay = sb.load_module("cloud_relay_daemon")
        engine, seen, errors = world.engine, {}, []
        discovered, reported = threading.Event(), threading.Event()
        orig_pull = relay.pass_if_configured
        done_once = []

        def pull(loop_engine, host, runner, now, environ, budget=None):
            if done_once:
                return 0
            done_once.append(1)
            try:
                if not discovered.wait(60):
                    errors.append("the pass never discovered")
                relay.SwitchboardBackend(host, (loop_engine, world.state, world.config), runner, now).report("coder", {"state": "working", "text": "half way"})
            except Exception as err:
                errors.append(repr(err))
            finally:
                reported.set()
            return 0

        def fake_pass():
            mine = engine.discover(world.clock.now())
            discovered.set()
            reported.wait(60)
            seen["intact"] = engine.discovery is mine
            return {}
        relay.pass_if_configured = pull
        self.addCleanup(setattr, relay, "pass_if_configured", orig_pull)
        engine.run_pass = fake_pass
        sb.run_daemon(engine, world.state, 5, lambda sock, t: None, passes=1, relay_engine=relay_engine)
        riders = [r for r in sb.read_report_riders(world.state) if r["from"] == "coder"]
        return seen.get("intact"), riders, errors

    def test_a_relayed_report_does_not_touch_the_pass_threads_engine(self):
        intact, riders, errors = self.relayed_report_during_a_pass(lambda: self.world.new_engine())
        self.assertEqual(errors, [])
        self.assertTrue(intact)   # the pass's discovery was not replaced under it
        self.assertEqual(len(riders), 1)   # and the rider was recorded

    def test_mutant_sharing_the_engine_again_is_caught(self):
        intact, riders, errors = self.relayed_report_during_a_pass(lambda: self.world.engine)   # explicit sharing: the relay thread runs on the pass thread's engine
        self.assertEqual(errors, [])
        self.assertFalse(intact)   # the relay's discover replaced the pass's discovery: the guard above fails


class TestDaemonWaits(Base):
    def setUp(self):
        super().setUp()
        self.world = World(self, agents=("platform",))

    def counted(self, on_pass=None):
        passes = []
        real = self.world.engine.run_pass

        def run_pass():
            passes.append(time.time())
            if on_pass:
                on_pass(len(passes))
            return real()

        self.world.engine.run_pass = run_pass
        return passes

    def test_a_poke_makes_a_pass_at_once_not_after_the_poll(self):
        passes = self.counted()
        thread = threading.Thread(target=sb.run_daemon, args=(self.world.engine, self.world.state, 30, None, 2))
        thread.start()
        deadline = time.time() + 5
        while not passes and time.time() < deadline:
            time.sleep(0.01)
        self.assertTrue(passes)
        started = time.time()
        while not sb.send_poke(self.world.state) and time.time() < deadline:
            time.sleep(0.01)  # the socket is bound just after the lock is taken
        thread.join(8)
        self.assertFalse(thread.is_alive(), "30 s poll: the poke did not wake the daemon")
        self.assertEqual(len(passes), 2)
        self.assertLess(time.time() - started, 5)

    def test_every_poke_waiting_is_drained_before_the_next_pass(self):
        def burst(number):
            if number == 1:  # three events arrive during the first pass
                for _ in range(3):
                    sb.send_poke(self.world.state)

        passes = self.counted(burst)
        sb.run_daemon(self.world.engine, self.world.state, 0.6, None, passes=3)
        # pass 2 follows the burst at once; the burst made no pass 3 of its own,
        # so pass 3 waited out the poll.
        self.assertLess(passes[1] - passes[0], 0.4)
        self.assertGreaterEqual(passes[2] - passes[1], 0.5)

    def test_the_socket_is_closed_when_the_daemon_stops(self):
        sb.run_daemon(self.world.engine, self.world.state, 5, lambda sock, t: None, passes=1)
        self.assertFalse(sb.send_poke(self.world.state))

    def test_a_socket_that_cannot_be_bound_costs_only_the_wakeups(self):
        with mock.patch.object(sb, "open_poke_socket", side_effect=OSError(48, "Address already in use")):
            waits = []
            done = sb.run_daemon(self.world.engine, self.world.state, 5, lambda sock, t: waits.append(sock),
                                 passes=2)
        self.assertEqual((done, waits), (2, [None]))
        self.assertTrue(any(e["event"] == "poke.unavailable" for e in self.world.audit()))


class TestPaneBoundByProcess(Base):
    """The multiplexer's agent report names session B for a pane whose process runs session A: A keeps the pane."""

    def setUp(self):
        super().setUp()
        self.world = World(self, agents=("agent-a", "agent-b"))
        self.engine = self.world.engine
        self.engine.state_dir = self.world.state
        self.a, self.b = self.world.sessions["agent-a"], self.world.sessions["agent-b"]
        self.pane_a, self.pane_b = self.world.panes["agent-a"], self.world.panes["agent-b"]
        self.registry = sb.load_module("registry")

    def lines(self, event):
        return [e for e in self.world.audit() if e["event"] == event]

    def lie(self):
        """The report for A's pane names B's session; A's process still runs A. B's own pane is gone."""
        self.world.herdr.panes[self.pane_a]["session"] = self.b
        del self.world.herdr.panes[self.pane_b]

    def run_pass(self):
        found = self.engine.discover(self.world.clock.now())
        sb.pane_health_pass(self.engine, self.world.clock.now())
        return found

    def test_S2_a_disagreeing_report_keeps_a_bound_and_alive_and_b_gets_no_pane(self):
        self.lie()
        found = self.run_pass()
        self.assertEqual(found.agents["agent-a"].pane, self.pane_a)
        self.assertNotIn("agent-b", found.agents)
        rows = self.registry.read(self.world.state)["agents"]
        self.assertEqual(rows["agent-a"]["pane"], self.pane_a)
        self.assertNotEqual(rows["agent-a"]["state"], "dead")
        self.assertFalse(rows.get("agent-b", {}).get("pane"))
        self.run_pass()
        lines = self.lines("fleetpane.report_disagrees")
        self.assertEqual(len(lines), 1)
        self.assertIn(self.a, json.dumps(lines[0]))
        self.assertIn(self.b, json.dumps(lines[0]))

    def test_S4_a_live_pane_is_not_rebound_and_an_unreadable_process_list_binds_nothing_new(self):
        self.run_pass()
        got = self.registry.upsert(self.world.state, "agent-b", {"session": self.b, "pane": self.pane_a, "role": "coder"})
        self.assertIn("agent-a", got["problem"])
        self.assertIn("agent-b", got["problem"])
        self.assertEqual(self.registry.read(self.world.state)["agents"]["agent-a"]["pane"], self.pane_a)
        sb.record_launch_charter(self.engine, "agent-b", self.b, {"role": "orchestrator", "charter": 5}, pane=self.pane_a)
        self.assertEqual(self.registry.read(self.world.state)["agents"]["agent-a"]["pane"], self.pane_a)
        self.assertNotEqual(self.registry.read(self.world.state)["agents"].get("agent-b", {}).get("pane"), self.pane_a)
        with mock.patch.object(sb.HerdrClient, "pane_process_info", side_effect=sb.HerdrError("down", "herdr is down")):
            found = self.engine.discover(self.world.clock.now())
        self.assertIn("cannot read", found.agents["agent-a"].problem)

    def test_S3_a_cloud_worker_is_never_recorded_with_a_pane(self):
        got = self.registry.upsert(self.world.state, "cloud-w", {"session": "ses_cloud", "kind": "cloud", "pane": self.pane_a})
        self.assertIn("no pane", got["problem"])
        self.assertNotIn("cloud-w", self.registry.read(self.world.state)["agents"])

    def test_S5_the_wrong_records_of_the_case_are_put_right_by_the_pass(self):
        self.run_pass()
        self.registry.upsert(self.world.state, "agent-a", {"session": self.a, "pane": self.pane_a, "state": "dead"})
        self.registry.upsert(self.world.state, "cloud-w", {"session": "ses_cloud", "pane": "w9:p9"})
        cloud = self.world.state / "cloud"
        cloud.mkdir(exist_ok=True)
        (cloud / "cloud-w.json").write_text(json.dumps({"worker": "cloud-w", "hard_deadline": "2999-01-01T00:00:00Z"}))
        self.world.clock.advance(sb.PANE_CHECK_SECONDS + 1) if hasattr(self.world.clock, "advance") else self.world.tick(sb.PANE_CHECK_SECONDS + 1)
        self.run_pass()
        rows = self.registry.read(self.world.state)["agents"]
        self.assertNotEqual(rows["agent-a"]["state"], "dead")
        self.assertEqual((rows["cloud-w"]["kind"], rows["cloud-w"]["pane"]), ("cloud", None))

    def test_S6_a_pane_whose_process_runs_the_session_is_never_dead_even_when_the_list_omits_it(self):
        self.run_pass()
        del self.world.herdr.panes[self.pane_b]
        self.world.herdr.panes[self.pane_a]["session"] = None
        self.world.herdr.panes[self.pane_a]["undetected"] = True
        for _ in range(sb.PANE_MISSING_PASSES + 2):
            self.run_pass()
        self.assertNotEqual(self.registry.read(self.world.state)["agents"]["agent-a"]["state"], "dead")


    # -- S11: a local agent that reuses the name of a FINISHED cloud worker keeps its pane

    def cloud_record(self, name, **extra):
        cloud = self.world.state / "cloud"
        cloud.mkdir(exist_ok=True)
        (cloud / (name + ".json")).write_text(json.dumps(dict({"worker": name, "hard_deadline": "2999-01-01T00:00:00Z"}, **extra)))

    def collide(self, how):
        if how == "ended":
            self.cloud_record("agent-a", retired=True)
        elif how == "deadline":
            self.cloud_record("agent-a", hard_deadline="2001-01-01T00:00:00Z")
        elif how == "reported":
            self.cloud_record("agent-a")
            (self.world.state / sb.LAST_REPORT_FILE).write_text(json.dumps({"agent-a": {"state": "done", "at": int(self.world.clock.now())}}))

    def test_S11_a_local_agent_reusing_a_finished_cloud_workers_name_keeps_its_pane_and_state(self):
        for how in ("ended", "deadline", "reported", "retired"):
            with self.subTest(how=how):
                self.run_pass()
                before = self.registry.read(self.world.state)["agents"]["agent-a"]["state"]
                if how == "retired":
                    self.cloud_record("agent-a")
                    self.registry.retire(self.world.state, "agent-a", "test", "finished", session="ses_old_cloud")
                else:
                    self.collide(how)
                self.run_pass()
                row = self.registry.read(self.world.state)["agents"]["agent-a"]
                self.assertEqual((row.get("kind") or "local", row["pane"]), ("local", self.pane_a))
                self.assertEqual(row["state"], before)
                self.assertEqual(self.lines("fleetpane.cloud_repaired"), [])

    def test_S11_a_mutant_that_repairs_on_file_existence_fails(self):
        self.run_pass()
        self.cloud_record("agent-a", hard_deadline="2001-01-01T00:00:00Z")
        with mock.patch.object(sb, "live_cloud_record", lambda state, name, retired, now: (Path(state) / "cloud" / (name + ".json")).is_file()):
            self.run_pass()
        self.assertTrue(self.lines("fleetpane.cloud_repaired"))   # the mutant repairs: the test above would catch it

    # -- S12: when the terminal report is trusted

    def test_S12_a_report_is_trusted_when_the_process_line_names_no_session(self):
        self.world.herdr.panes[self.pane_a]["program"] = self.world.herdr.panes[self.pane_a]["program"].split(" -s")[0]
        entry = {"pane_id": self.pane_a, "agent_session": self.a, "agent_status": "idle"}
        self.assertEqual(self.engine.pane_truth(entry), entry)

    def test_S12_a_cloud_session_in_the_report_is_never_bound(self):
        self.registry.upsert(self.world.state, "cloud-w", {"session": "ses_cloud", "kind": "cloud"})
        self.world.herdr.panes[self.pane_a]["program"] = self.world.herdr.panes[self.pane_a]["program"].split(" -s")[0]
        self.assertIsNone(self.engine.pane_truth({"pane_id": self.pane_a, "agent_session": "ses_cloud", "agent_status": "idle"}))

    def test_S12_a_disagreeing_report_binds_nothing_for_the_reported_agent(self):
        got = self.engine.pane_truth({"pane_id": self.pane_a, "agent_session": self.b, "agent_status": "idle"})
        self.assertEqual(got["agent_session"], self.a)
        self.assertEqual(len(self.lines("fleetpane.report_disagrees")), 1)

    # -- S13: several sessions in one pane

    def procs(self, *cmdlines):
        return [{"cmdline": c, "name": c.split(" ")[0], "pid": 1} for c in cmdlines]

    def truth_with(self, processes, reported):
        with mock.patch.object(sb.HerdrClient, "pane_process_info", return_value=processes):
            return self.engine.pane_truth({"pane_id": self.pane_a, "agent_session": reported, "agent_status": "idle"})

    def test_S13_the_result_is_the_same_in_both_process_orders_and_a_grep_names_no_session(self):
        exe = self.engine.executable
        mine, other = "%s -s %s" % (exe, self.a), "grep -s ses_other"
        for order in ((mine, other), (other, mine)):
            with self.subTest(order=order):
                got = self.truth_with(self.procs(*order), self.b)
                self.assertEqual(got["agent_session"], self.a)

    def test_S13_two_distinct_sessions_bind_nothing_with_one_audit_line(self):
        exe = self.engine.executable
        for order in ((self.a, self.b), (self.b, self.a)):
            self.assertIsNone(self.truth_with(self.procs(*["%s -s %s" % (exe, s) for s in order]), self.a))
        self.assertEqual(len(self.lines("fleetpane.report_ambiguous")), 1)

    # -- S14: a lingering process is held, and said

    def test_S14_a_pane_gone_from_the_list_but_alive_by_process_is_said_once_after_many_passes(self):
        self.run_pass()
        del self.world.herdr.panes[self.pane_b]
        self.world.herdr.panes[self.pane_a]["session"] = None
        self.world.herdr.panes[self.pane_a]["undetected"] = True
        for _ in range(sb.PANE_HELD_PASSES + 5):
            self.run_pass()
        self.assertEqual(len(self.lines("fleetpane.missing_held")), 1)
        self.assertNotEqual(self.registry.read(self.world.state)["agents"]["agent-a"]["state"], "dead")


class TestRestartGuard(Base):
    """After a herdr restart a pane can come back as a shell, and herdr resumes
    the agent by typing `opencode` into it, which may start another OpenCode.
    Nothing is delivered to a pane that does not run the configured v2."""

    def setUp(self):
        super().setUp()
        self.world = World(self, agents=("platform",))
        self.pane = self.world.panes["platform"]

    def wrong_program(self, program="/opt/homebrew/bin/opencode --session ses_x"):
        self.world.herdr.panes[self.pane]["program"] = program

    def test_runs_program_means_the_executable_alone_or_with_arguments(self):
        exe = "/v2/bin/opencode"
        for cmdline, expected in ((exe, True), (exe + " -s ses_1", True), (exe + "-v1 -s x", False),
                                  ("/opt/homebrew/bin/opencode", False), ("-zsh", False), (None, False)):
            with self.subTest(cmdline=cmdline):
                self.assertEqual(sb.runs_program(cmdline, exe), expected)

    def test_a_pane_on_another_program_is_held_and_nothing_is_written(self):
        self.wrong_program()
        self.world.fact("platform", "lab.fact:1", batch=False)
        report = self.world.engine.run_pass()
        self.assertEqual(self.world.v2.writes, [])
        self.assertEqual(report["sent"], [])
        self.assertIn("different opencode", report["held"][0]["reason"])
        self.assertTrue(any(e["event"] == "hold" and "different opencode" in e["detail"]["reason"]
                            for e in self.world.audit()))

    def test_the_guard_is_audited_even_when_nothing_is_pending(self):
        self.wrong_program()
        self.world.engine.run_pass()
        self.world.engine.run_pass()  # a steady state is audited once, not every pass
        guards = [e for e in self.world.audit() if e["event"] == "program.guard"]
        self.assertEqual(len(guards), 1)
        self.assertEqual(guards[0]["subject"], "platform")

    def test_it_is_toasted_once_and_the_hold_ends_when_the_pane_is_right(self):
        self.wrong_program("-zsh")
        self.world.fact("platform", "lab.fact:1", batch=False)
        self.world.engine.run_pass()
        self.world.tick(5)
        self.world.engine.run_pass()
        self.assertEqual([t["title"] for t in self.world.herdr.toasts], ["platform: pane runs a different opencode"])
        self.wrong_program("%s -s %s" % (FAKE_OPENCODE, self.world.sessions["platform"]))
        self.world.tick(5)
        report = self.world.engine.run_pass()
        self.assertEqual(len(report["sent"]), 1)

    def test_the_recheck_before_a_write_sees_a_pane_that_changed_meanwhile(self):
        self.world.fact("platform", "lab.fact:1", batch=False)
        engine = self.world.engine
        discovery = engine.discover(self.world.clock.now())
        facts, _ = engine.collect_facts()
        plan = engine.plan("platform", facts, discovery, self.world.clock.now())
        self.assertEqual(plan.action, "wake")
        self.wrong_program()
        outcome = engine.deliver(plan)
        self.assertFalse(outcome["sent"])
        self.assertEqual(outcome["action"], "hold")
        self.assertEqual(self.world.v2.writes, [])

    def test_send_is_refused_for_such_a_pane(self):
        self.wrong_program()
        outcome = self.world.new_engine("cli").send("coder", "platform", "hi")
        self.assertFalse(outcome["sent"])
        self.assertIn(outcome["action"], ("hold", "held"))   # #2051: a send to a held agent is kept until it unblocks, not refused outright
        self.assertEqual(self.world.v2.writes, [])

    def test_a_pane_that_cannot_be_read_is_held_not_assumed_fine(self):
        self.world.herdr.panes[self.pane]["program"] = None
        original = self.world.herdr._process_info

        def failing(rest):
            raise LookupError("no such pane")

        self.world.herdr._process_info = failing
        self.world.fact("platform", "lab.fact:1", batch=False)
        report = self.world.engine.run_pass()
        self.assertEqual(report["sent"], [])
        self.assertIn("cannot read what pane", report["held"][0]["reason"])
        self.world.herdr._process_info = original

    def test_a_wrapper_is_checked_by_the_executable_it_runs(self):
        world = World(self, agents=("platform",), config={
            "opencode": "/fake/bin/wrapper", "opencode_executable": FAKE_OPENCODE})
        world.fact("platform", "lab.fact:1", batch=False)
        self.assertEqual(len(world.engine.run_pass()["sent"]), 1)  # the pane runs FAKE_OPENCODE
        other = World(self, agents=("platform",), config={
            "opencode": "/fake/bin/wrapper", "opencode_executable": "/fake/bin/the-real-one"},
            state=self.home / "other")
        other.fact("platform", "lab.fact:1", batch=False)
        self.assertEqual(other.engine.run_pass()["sent"], [])

    def test_a_relative_executable_is_a_config_error(self):
        with self.assertRaises(sb.ConfigError):
            sb.validate_config({"opencode_executable": "opencode"})
        with self.assertRaises(sb.ConfigError):
            sb.validate_config({"launch_env": {"A": 1}})


class TestRender(Base):
    def setUp(self):
        super().setUp()
        self.world = World(self, agents=("platform", "coder"))
        self.engine = self.world.engine

    def pane(self, name="platform"):
        return self.world.herdr.panes[self.world.panes[name]]

    def block(self, name="platform"):
        self.pane(name)["status"] = "blocked"

    def badge_writes(self):
        return [a for a in self.world.herdr.calls if a[2:3] == ["report-metadata"]]

    def test_held_items_are_the_badge_and_it_is_written_only_when_it_changes(self):
        self.block()
        self.world.fact("platform", "lab.fact:1", batch=False)
        self.world.fact("platform", "lab.fact:2", batch=False)
        report = self.engine.run_pass()
        self.assertEqual(report["badges"], [{"agent": "platform", "count": 2}])
        self.assertEqual(self.pane()["tokens"], {"unread": "2"})
        self.assertEqual(len(self.badge_writes()), 1)
        self.world.tick(5)
        self.engine.run_pass()
        self.assertEqual(len(self.badge_writes()), 1)  # the agent list already shows 2

    def test_the_badge_is_restored_after_herdr_forgets_its_tokens(self):
        self.block()
        self.world.fact("platform", "lab.fact:1", batch=False)
        self.engine.run_pass()
        self.pane()["tokens"] = {}  # a herdr restart
        self.engine.run_pass()
        self.assertEqual(self.pane()["tokens"], {"unread": "1"})

    def test_it_clears_when_nothing_is_unread_and_not_before(self):
        self.engine.run_pass()
        self.assertEqual(self.badge_writes(), [])  # nothing unread, no token: no write
        self.block()
        self.world.fact("platform", "lab.fact:1", batch=False)
        self.engine.run_pass()
        self.pane()["status"] = None
        self.world.tick(5)
        self.engine.run_pass()  # unblocked: the item is delivered as a wake
        self.assertEqual(self.pane()["tokens"], {})
        self.assertEqual(self.badge_writes()[-1][2:], ["report-metadata", self.world.panes["platform"],
                                                      "--source", "fleet-switchboard", "--clear-token", "unread"])

    def test_a_note_is_unread_until_a_turn_carries_it(self):
        self.world.you("platform")  # you are engaged: the next item is a note
        self.world.tick(1)
        self.world.fact("platform", "lab.fact:1", batch=False)
        self.world.fact("platform", "lab.fact:2", batch=False)
        self.engine.run_pass()
        self.assertEqual(len(self.world.v2.sessions[self.world.sessions["platform"]]["inbox"]), 1)
        self.assertEqual(self.pane()["tokens"], {"unread": "2"})  # one note, two facts
        self.world.tick(5)
        self.engine.run_pass()
        self.assertEqual(self.pane()["tokens"], {"unread": "2"})
        self.world.you("platform", "and next?")  # a turn starts and carries the note
        self.world.tick(5)
        self.engine.run_pass()
        self.assertEqual(self.pane()["tokens"], {})

    def test_a_wake_is_never_unread(self):
        self.world.fact("platform", "lab.fact:1", batch=False)
        self.engine.run_pass()
        self.assertEqual(self.pane()["tokens"], {})

    def test_badge_writes_are_audited_before_and_after(self):
        self.block()
        self.world.fact("platform", "lab.fact:1", batch=False)
        self.engine.run_pass()
        entries = [e for e in self.world.audit() if e["event"] == "herdr.badge"]
        self.assertEqual([e["phase"] for e in entries], ["intent", "result"])
        self.assertEqual((entries[0]["detail"]["count"], entries[0]["detail"]["was"]), (1, None))

    def test_a_blocked_agent_is_toasted_once_until_the_reason_changes(self):
        self.block()
        for _ in range(3):
            self.engine.run_pass()
            self.world.tick(5)
        self.assertEqual([t["title"] for t in self.world.herdr.toasts], ["platform is blocked"])
        self.pane()["status"] = None
        self.engine.run_pass()
        self.world.tick(5)
        self.block()  # blocked again: a new reason after the old one cleared
        self.engine.run_pass()
        self.assertEqual(len(self.world.herdr.toasts), 2)

    def test_an_item_held_fifteen_minutes_is_toasted_and_not_before(self):
        self.world.fact("ghost", "lab.fact:1", batch=False)
        self.engine.run_pass()
        self.world.tick(14 * 60)
        self.engine.run_pass()
        self.assertEqual(self.world.herdr.toasts, [])
        self.world.tick(61)
        self.engine.run_pass()
        self.assertEqual([t["title"] for t in self.world.herdr.toasts], ["ghost: 1 item(s) held"])
        self.assertIn("ghost not found", self.world.herdr.toasts[0]["body"])
        self.world.tick(5)
        self.engine.run_pass()
        self.assertEqual(len(self.world.herdr.toasts), 1)

    def test_a_changed_hold_reason_is_a_new_toast(self):
        self.world.fact("platform", "lab.fact:1", batch=False)
        self.world.herdr.panes[self.world.panes["platform"]]["status"] = "unknown"
        self.engine.run_pass()
        self.world.tick(16 * 60)
        self.engine.run_pass()
        self.assertEqual(len(self.world.herdr.toasts), 1)
        self.block()
        self.world.tick(5)
        self.engine.run_pass()
        self.assertEqual([t["title"] for t in self.world.herdr.toasts],
                         ["platform: 1 item(s) held", "platform is blocked"])

    def test_one_notification_call_per_pass_even_with_two_reasons(self):
        self.block("platform")
        self.block("coder")
        self.engine.run_pass()
        calls = [a for a in self.world.herdr.calls if a[1] == "notification"]
        self.assertEqual(len(calls), 1)
        self.world.tick(5)
        self.engine.run_pass()
        self.assertEqual(sorted(t["title"] for t in self.world.herdr.toasts),
                         ["coder is blocked", "platform is blocked"])

    def test_rate_limited_busy_and_no_client_are_owed_and_retried_next_pass(self):
        self.block()
        self.world.herdr.toast_replies = ["rate_limited", "busy", "no_foreground_client"]
        for expected in (0, 0, 0, 1):
            report = self.engine.run_pass()
            self.assertEqual(len(self.world.herdr.toasts), expected)
            self.world.tick(5)
        self.assertEqual([t["why"] for t in report["toasts"]], ["shown"])

    def test_disabled_is_final_and_not_retried(self):
        self.block()
        self.world.herdr.toast_replies = ["disabled"]
        for _ in range(3):
            self.engine.run_pass()
            self.world.tick(5)
        self.assertEqual(len([a for a in self.world.herdr.calls if a[1] == "notification"]), 1)

    def test_the_reply_is_audited(self):
        self.block()
        self.world.herdr.toast_replies = ["rate_limited"]
        self.engine.run_pass()
        entries = [e for e in self.world.audit() if e["event"] == "herdr.notification"]
        self.assertEqual([e["phase"] for e in entries], ["intent", "result"])
        self.assertEqual(entries[1]["detail"]["reply"], {"shown": False, "reason": "rate_limited"})

    def test_a_failing_toast_never_stops_a_delivery(self):
        self.block("coder")
        self.world.fact("platform", "lab.fact:1", batch=False)
        self.world.herdr.toast_replies = []
        real = self.world.herdr._notification_show
        self.world.herdr._notification_show = lambda rest: (_ for _ in ()).throw(LookupError("herdr broke"))
        report = self.engine.run_pass()
        self.world.herdr._notification_show = real
        self.assertEqual(len(report["sent"]), 1)
        self.assertEqual([e["step"] for e in report["errors"]] if False else
                         [e["subject"] for e in report["errors"]], [None])

    def test_a_read_only_engine_renders_nothing(self):
        self.block()
        self.world.fact("platform", "lab.fact:1", batch=False)
        self.world.new_engine(writable=False).run_pass()
        self.assertEqual(self.badge_writes(), [])
        self.assertEqual(self.world.herdr.toasts, [])


class TestV2CallAccounting(Base):
    """Every v2 call is an `opencode api` process: they are counted, shown in `status`, and the suite can never reach the real service."""

    def client(self, runner, clock):
        return sb.V2Client("/opt/lab/bin/opencode", {}, runner, 5, clock=clock)

    @staticmethod
    def ok(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 0, '{"data": []}', "")

    def test_every_call_is_counted_by_operation_over_a_window(self):
        now = [1000.0]
        v2 = self.client(self.ok, lambda: now[0])
        for _ in range(3):
            v2.session_get("ses_example1")
        v2.inbox_list("ses_example1")
        now[0] += 90
        v2.message_list("ses_example1", limit=5)
        self.assertEqual(v2.calls_by_operation(60.0), {"session.message.list": 1})
        self.assertEqual(v2.calls_by_operation(300.0), {"session.get": 3, "session.inbox.list": 1, "session.message.list": 1})

    def test_many_threads_calling_at_once_never_raise_and_every_call_is_counted(self):
        v2 = self.client(self.ok, time.time)
        errors, per_thread, threads = [], 1500, 8
        def work():
            try:
                for n in range(per_thread):
                    v2.session_get("ses_example1")
                    if n % 5 == 0:
                        v2.calls_by_operation(60.0)   # a reader at the same time
            except BaseException as err:   # pragma: no cover - the failure this test exists to catch
                errors.append(err)
        pool = [threading.Thread(target=work) for _ in range(threads)]
        for t in pool:
            t.start()
        for t in pool:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(v2.calls_by_operation(60.0), {"session.get": per_thread * threads})
        self.assertEqual(v2.count_errors, 0)

    def test_the_trim_the_append_and_the_read_all_run_under_the_lock(self):
        class Recording:
            held, entered = False, 0
            def __enter__(self):
                Recording.held, Recording.entered = True, Recording.entered + 1
            def __exit__(self, *exc):
                Recording.held = False
        v2 = self.client(self.ok, lambda: 1.0)
        v2.calls_lock = Recording()
        seen = []
        class Watched(collections.deque):
            def append(self, item):
                seen.append(Recording.held)
                super().append(item)
            def popleft(self):
                seen.append(Recording.held)
                return super().popleft()
            def __iter__(self):
                seen.append(Recording.held)
                return super().__iter__()
        watched = Watched(maxlen=sb.V2_CALLS_KEEP_MAX)
        v2.calls = watched
        v2.session_get("a")
        v2.clock = lambda: 1.0 + sb.V2_CALLS_KEEP_SECONDS + 1   # the first call is now old: the next call trims it
        v2.session_get("b")
        v2.calls_by_operation(60.0)
        self.assertGreaterEqual(len(seen), 4, "an append, an append, a trim and a read happened")
        self.assertTrue(all(seen), "each of them under the lock: %r" % seen)

    def test_the_list_is_bounded_and_a_call_never_fails_because_accounting_did(self):
        v2 = self.client(self.ok, lambda: 1.0)
        self.assertEqual(v2.calls.maxlen, sb.V2_CALLS_KEEP_MAX)
        broken = self.client(self.ok, mock.Mock(side_effect=RuntimeError("clock broke")))
        self.assertEqual(broken.session_get("x"), [], "the call went through")
        self.assertEqual(broken.count_errors, 1, "and the accounting failure was counted")

    def test_the_record_file_is_private(self):
        world = World(self, agents=("platform",))
        world.engine.v2 = self.client(self.ok, world.clock.now)
        world.engine.v2.session_get("x")
        sb.record_v2_calls(world.engine)
        self.assertEqual(stat.S_IMODE((world.state / sb.V2_CALLS_FILE).stat().st_mode), 0o600)

    def test_only_the_last_ten_minutes_are_remembered(self):
        now = [0.0]
        v2 = self.client(self.ok, lambda: now[0])
        v2.session_get("a")
        now[0] = sb.V2_CALLS_KEEP_SECONDS + 5
        v2.session_get("b")
        self.assertEqual(len(v2.calls), 1)

    def test_a_failing_call_is_counted_too(self):
        v2 = self.client(lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "", "boom"), lambda: 5.0)
        with self.assertRaises(sb.V2Error):
            v2.session_get("x")
        self.assertEqual(v2.calls_by_operation(60.0, 5.0), {"session.get": 1})

    def test_the_daemon_leaves_the_figures_and_status_prints_one_line(self):
        world = World(self, agents=("platform",))
        world.engine.v2 = self.client(self.ok, world.clock.now)
        for op in ("session.get",) * 3 + ("session.message.list",):
            world.engine.v2._call(op, {"sessionID": "s"})
        sb.record_v2_calls(world.engine)
        body = json.loads((world.state / sb.V2_CALLS_FILE).read_text())
        self.assertEqual(body["last_minute"], {"session.get": 3, "session.message.list": 1})
        line = sb.v2_calls_status(world.state, world.clock.now())
        self.assertEqual(body["by_transport"], {"cli": 4}, "the same record, with the way each call travelled")
        self.assertEqual(line, "4/min (session.get 3, session.message.list 1; 5-min average 1/min); by transport: cli 4")
        world.tick(300)
        self.assertIn("the daemon is not passing", sb.v2_calls_status(world.state, world.clock.now()))
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        (self.state_dir / sb.V2_CALLS_FILE).write_text(json.dumps({"at": sb.iso(world.clock.now()), "last_minute": {"session.get": 2}, "avg_5min": {"session.get": 1.0}}))
        text = sb.format_status(sb.collect_status(world.route, world.clock.now))
        self.assertRegex(text, r"(?m)^      v2 calls   2/min \(session.get 2; 5-min average 1/min\)$")

    def test_a_real_pass_writes_the_record(self):
        world = World(self, agents=("platform", "coder"))
        world.engine.run_pass()
        body = json.loads((world.state / sb.V2_CALLS_FILE).read_text())
        self.assertGreater(sum(body["last_minute"].values()), 0, "the pass read v2 and the daemon left the figures")

    def test_a_failure_to_record_is_said_once_leaves_no_temp_file_and_never_fails_the_pass(self):
        world = World(self, agents=("platform",))
        real = os.replace

        def failing(src, dst):
            if str(dst).endswith(sb.V2_CALLS_FILE):
                raise OSError("disk full")
            return real(src, dst)
        with mock.patch.object(sb.os, "replace", failing):
            world.engine.run_pass()
            world.engine.run_pass()
        errors = [e for e in world.audit() if e["event"] == "v2_calls.error"]
        self.assertEqual(len(errors), 1, "said once per change, not once per pass")
        self.assertIn("disk full", errors[0]["detail"]["error"])
        self.assertEqual([p.name for p in world.state.iterdir() if p.name.endswith(".tmp") and "v2-calls" in p.name], [])
        sb.record_v2_calls(types.SimpleNamespace(state_dir=None, v2=world.engine.v2, now=world.clock.now))   # nowhere to write: nothing happens

    def test_a_corrupt_record_prints_no_line(self):
        self.state_dir.mkdir(parents=True, exist_ok=True)
        for text in ("not json", "{}", '{"at": "x", "last_minute": 3, "avg_5min": {}}', "[]"):
            with self.subTest(text=text):
                (self.state_dir / sb.V2_CALLS_FILE).write_text(text)
                self.assertIsNone(sb.v2_calls_status(self.state_dir, time.time()))

    def test_no_record_no_line_and_a_fake_client_leaves_no_file(self):
        self.assertIsNone(sb.v2_calls_status(self.state_dir, time.time()))
        world = World(self, agents=())
        world.engine.v2 = types.SimpleNamespace()   # a client that keeps no record
        sb.record_v2_calls(world.engine)
        self.assertFalse((world.state / sb.V2_CALLS_FILE).exists(), "a client that keeps no record writes nothing")

    def test_under_test_the_real_runner_is_refused_and_a_fake_is_not(self):
        self.assertEqual(os.environ.get(sb.UNDER_TEST_ENV), "1")
        real = sb.V2Client("/opt/lab/bin/opencode", {}, subprocess.run, 5)
        with self.assertRaises(sb.V2Error) as caught:
            real.session_get("ses_example1")
        self.assertEqual(caught.exception.reason, "refused")
        self.assertEqual(self.client(self.ok, time.time).session_get("x"), [])
        self.assertEqual(sb.agents_found(subprocess.run, "/opt/lab/bin/opencode", 5)[0], "down")
        with mock.patch.dict(os.environ, {sb.ALLOW_REAL_V2_ENV: "1"}):
            with self.assertRaises(sb.V2Error) as caught:
                real.session_get("ses_example1")
            self.assertNotEqual(caught.exception.reason, "refused", "allowed: it tries (and the fake binary does not exist)")

    def test_outside_the_suite_the_real_runner_is_not_refused(self):
        with mock.patch.dict(os.environ):
            os.environ.pop(sb.UNDER_TEST_ENV, None)
            sb.refuse_real_opencode_under_test(subprocess.run, "opencode")


class TestV2ReadVolume(Base):
    """The daemon's reads of v2 (each an `opencode api` process): many idle agents over many passes cost a small bounded number of calls, a long
    history never triggers a big read, and a read before a write is never from memory."""

    AGENTS = tuple("agent%d" % n for n in range(20))

    def world(self, **config):
        config.setdefault("v2_cache_seconds", 120)   # the memory on (the other tests' World has it off)
        return World(self, agents=self.AGENTS, config=config)

    @staticmethod
    def ops(world, since=0):
        found = collections.Counter(call[2] for call in world.v2.calls[since:] if len(call) > 2 and call[1] == "api")
        return dict(found)

    @staticmethod
    def params(call):
        return {call[i + 1].split("=", 1)[0]: call[i + 1].split("=", 1)[1] for i, x in enumerate(call) if x == "--param"}

    def passes(self, world, count, gap=5):
        for _ in range(count):
            world.engine.run_pass()
            world.tick(gap)

    def test_twenty_idle_agents_over_thirty_passes_cost_a_small_bounded_number_of_calls(self):
        world = self.world()
        self.passes(world, 30)
        total = sum(self.ops(world).values())
        self.assertLessEqual(total, 260, self.ops(world))
        uncached = self.world(v2_cache_seconds=0)
        self.passes(uncached, 30)
        before = sum(self.ops(uncached).values())
        self.assertGreater(before, 5 * total, "without the memory the same passes read about %d times: %s" % (before, self.ops(uncached)))

    def test_twenty_agents_are_refreshed_by_one_session_list_not_twenty_session_gets(self):
        world = self.world()
        self.passes(world, 40)                      # 200 s: the 120 s memory expires once
        ops = self.ops(world)
        self.assertEqual(ops.get("session.get", 0), 0, ops)
        self.assertEqual(ops.get("session.list", 0), 2, "one at the start and one when the memory expires: %s" % ops)
        self.assertEqual(len(world.engine.discover(world.clock.now()).agents), 20)

    def test_a_session_whose_time_moved_shows_its_new_time_after_the_next_list(self):
        world = self.world()
        self.passes(world, 2)
        sid = world.sessions["agent4"]
        before = world.engine.reads.sessions[sid][0]["time"]["updated"]
        world.v2.sessions[sid]["messages"].append({"id": "msg_new", "type": "assistant", "time": {"created": world.clock.ms(world.clock.now()) + 5000}, "text": "x"})
        world.tick(130)
        mark = len(world.v2.calls)
        world.engine.run_pass()
        self.assertGreaterEqual(world.engine.reads.sessions[sid][0]["time"]["updated"], before + 1)
        self.assertEqual(self.ops(world, mark).get("session.get", 0), 0)

    def test_a_state_change_after_the_list_was_read_is_read_alone_not_from_the_older_list(self):
        world = self.world()
        self.passes(world, 2)                       # the list was read in the first pass
        sid = world.sessions["agent3"]
        world.tick(20)
        world.v2.start_turn(sid, "a task", fleet=True, lasts=30)
        mark = len(world.v2.calls)
        world.engine.run_pass()
        ops = self.ops(world, mark)
        self.assertEqual((ops.get("session.get"), ops.get("session.list")), (1, None), ops)

    def test_a_record_taken_from_the_list_ages_from_when_the_list_was_read(self):
        world = self.world()
        self.passes(world, 2)
        listed_at = world.engine.reads.listed_at
        world.tick(130)
        world.engine.run_pass()
        entry = world.engine.reads.sessions[world.sessions["agent5"]]
        self.assertEqual(entry[1], world.engine.reads.listed_at)
        self.assertGreater(entry[1], listed_at)

    def test_a_session_the_list_page_does_not_hold_is_read_alone(self):
        world = self.world()
        world.engine.reads.LIST_PAGE = 5
        world.v2.list_page_cap = 5
        self.passes(world, 2)
        ops = self.ops(world)
        self.assertGreaterEqual(ops.get("session.get", 0), 15, "the 15 sessions past the page are read one by one: %s" % ops)
        self.assertEqual(len(world.engine.discover(world.clock.now()).agents), 20)

    def test_a_failed_list_falls_back_to_the_session_reads_and_is_not_retried_at_once(self):
        world = self.world()
        real, tries = world.engine.v2.session_list_page, []
        world.engine.v2.session_list_page = lambda *a, **k: tries.append(1) or (_ for _ in ()).throw(sb.V2Error("timeout", None, "slow"))
        try:
            self.passes(world, 6)
        finally:
            world.engine.v2.session_list_page = real
        self.assertEqual(self.ops(world).get("session.get", 0), 20, "every agent is still read, once")
        self.assertEqual(len(tries), 1, "one attempt, and none again within half the memory")

    def test_a_read_before_a_write_is_never_from_the_list(self):
        world = self.world()
        self.passes(world, 2)
        mark = len(world.v2.calls)
        world.engine.reads.session_info(world.sessions["agent1"], "idle", world.clock.now(), fresh=True)
        ops = self.ops(world, mark)
        self.assertEqual((ops.get("session.get"), ops.get("session.list")), (1, None))

    def test_under_light_mode_no_list_is_read(self):
        world = self.world(v2_light=True)
        self.passes(world, 3)
        self.assertEqual(self.ops(world).get("session.list", 0), 0)

    def test_once_warm_a_pass_of_idle_agents_reads_almost_nothing(self):
        world = self.world()
        self.passes(world, 2)
        mark = len(world.v2.calls)
        self.passes(world, 10)   # 50 s: inside the 120 s memory
        self.assertLessEqual(sum(self.ops(world, mark).values()), 12, self.ops(world, mark))

    def test_no_pass_reads_a_two_hundred_message_page_of_a_long_history(self):
        world = self.world()
        sid = world.sessions["agent0"]
        for n in range(500):
            world.v2.sessions[sid]["messages"].append({"id": "msg_%d" % n, "type": "assistant", "time": {"created": world.clock.ms(world.clock.now())}, "text": "x"})
        self.passes(world, 6)
        limits = [self.params(call).get("limit") for call in world.v2.calls if len(call) > 2 and call[2] == "session.message.list"]
        self.assertNotIn("200", limits)
        self.assertTrue(set(limits) <= {"10", "1"}, set(limits))

    def test_a_cache_fill_budget_per_pass_shares_the_reads_out_in_turn(self):
        world = self.world(v2_cache_seconds=30, v2_reads_per_pass=3, v2_reads_per_minute=1000)
        world.engine.reads.LIST_PAGE = 1             # the list holds one session: the rest are read alone, which is what the budget shares out
        world.v2.list_page_cap = 1
        self.passes(world, 1)                       # the first read of every agent is always made
        world.tick(40)                              # all 20 records are now old
        mark = len(world.v2.calls)
        world.engine.run_pass()
        gets = [call for call in world.v2.calls[mark:] if len(call) > 2 and call[2] == "session.get"]
        self.assertLessEqual(len(gets), 3, "3 background reads in one pass, the rest wait")
        seen = {self.params(call)["sessionID"] for call in gets}
        for _ in range(8):
            mark = len(world.v2.calls)
            world.engine.run_pass()
            seen |= {self.params(call)["sessionID"] for call in world.v2.calls[mark:] if len(call) > 2 and call[2] == "session.get"}
        self.assertEqual(len(seen), 19, "every agent but the one the list holds is refreshed within a few passes: the stalest goes first")

    def test_a_per_minute_cap_keeps_what_is_remembered_and_the_stale_record_is_still_used(self):
        world = self.world(v2_cache_seconds=30, v2_reads_per_pass=100, v2_reads_per_minute=5)
        self.passes(world, 1)
        world.tick(40)
        mark = len(world.v2.calls)
        world.engine.run_pass()
        self.assertLessEqual(self.ops(world, mark).get("session.get", 0), 6)
        self.assertEqual(len(world.engine.discover(world.clock.now()).agents), 20, "an agent is never lost to the cap: its remembered record is used")

    def test_a_state_flap_storm_is_read_at_most_once_per_gap_and_counts_against_the_budget(self):
        world = self.world(v2_reads_per_pass=1000, v2_reads_per_minute=1000)
        self.passes(world, 2)
        sid = world.sessions["agent3"]
        pane = world.panes["agent3"]
        mark = len(world.v2.calls)
        for n in range(40):                      # the status flips every pass, a second apart
            world.herdr.panes[pane]["status"] = "working" if n % 2 else "idle"
            world.engine.run_pass()
            world.tick(1)
        gets = [self.params(c)["sessionID"] for c in world.v2.calls[mark:] if len(c) > 2 and c[2] == "session.get"]
        self.assertLessEqual(gets.count(sid), 40 // sb.STATUS_REREAD_GAP + 1, "40 flips in 40 s: one read per gap")
        tight = self.world(v2_reads_per_pass=0, v2_reads_per_minute=1000)
        self.passes(tight, 2)
        tight.herdr.panes[tight.panes["agent3"]]["status"] = "working"
        mark = len(tight.v2.calls)
        tight.tick(10)
        tight.engine.run_pass()
        self.assertEqual([c for c in tight.v2.calls[mark:] if len(c) > 2 and c[2] == "session.get" and tight.sessions["agent3"] in " ".join(c)], [],
                         "a state change is a read like any other: with no budget it waits for the next pass")

    def test_no_read_in_a_long_history_is_bigger_than_fifty_messages_including_the_assigning_one(self):
        world = self.world()
        sid = world.sessions["agent1"]
        session = world.v2.sessions[sid]
        for n in range(900):
            kind = "user" if n % 3 == 0 else "synthetic" if n % 3 == 1 else "assistant"
            world.v2._message(session, kind, "m%d" % n, {"fleet": {"from": "fleet-task", "keys": ["send:agent0:%d" % n]}} if kind != "assistant" else None, world.clock.now())
            world.tick(0)
        observation = world.engine.discover(world.clock.now()).agents["agent1"]
        self.passes(world, 4)
        found = sb.assigning_input(world.engine, observation, "agent0")
        self.assertIsNotNone(found)
        sizes = [int(self.params(c)["limit"]) for c in world.v2.calls if len(c) > 2 and c[2] == "session.message.list" and "limit" in self.params(c)]
        self.assertLessEqual(max(sizes), 50, sorted(set(sizes)))

    def test_a_state_change_in_herdr_reads_the_record_at_once(self):
        world = self.world()
        self.passes(world, 2)
        sid = world.sessions["agent3"]
        world.v2.start_turn(sid, "a task", fleet=True, lasts=30)   # herdr now says working
        mark = len(world.v2.calls)
        world.engine.run_pass()
        gets = [self.params(call)["sessionID"] for call in world.v2.calls[mark:] if len(call) > 2 and call[2] == "session.get"]
        self.assertIn(sid, gets)
        self.assertLessEqual(len(gets), 2, "only the agent whose state changed")

    def test_a_read_before_a_write_is_never_from_memory(self):
        world = self.world()
        self.passes(world, 2)
        previous = world.engine.discover(world.clock.now()).agents["agent2"]
        mark = len(world.v2.calls)
        fresh, why = world.engine.reobserve(previous, world.clock.now())
        self.assertIsNotNone(fresh, why)
        ops = self.ops(world, mark)
        self.assertEqual((ops.get("session.get"), ops.get("session.message.list")), (1, 1), "reobserve reads the record and the prompts again")

    def test_a_person_typing_is_seen_by_the_next_refresh_and_at_once_by_a_fresh_read(self):
        world = self.world()
        self.passes(world, 2)
        sid = world.sessions["agent4"]
        world.v2.start_turn(sid, "hello there", fleet=False, lasts=1)   # a person's prompt
        world.tick(2)
        previous = world.engine.discover(world.clock.now()).agents["agent4"]
        fresh, _ = world.engine.reobserve(previous, world.clock.now())
        self.assertIsNotNone(fresh.last_human_prompt, "a fresh read sees the prompt at once")
        world.tick(125)
        self.assertIsNotNone(world.engine.discover(world.clock.now()).agents["agent4"].last_human_prompt, "and the daemon's own read catches up within the memory")

    def test_the_inbox_is_remembered_and_read_again_after_the_daemon_writes_to_the_session(self):
        world = self.world()
        self.passes(world, 2)
        sid = world.sessions["agent5"]
        engine = world.engine
        engine.reads.inbox(sid, world.clock.now())
        mark = len(world.v2.calls)
        engine.reads.inbox(sid, world.clock.now())
        self.assertEqual(self.ops(world, mark), {}, "remembered")
        engine.reads.forget(sid)
        engine.reads.inbox(sid, world.clock.now())
        self.assertEqual(self.ops(world, mark), {"session.inbox.list": 1})

    def test_an_agent_with_something_pending_has_its_inbox_read_afresh_every_pass_the_others_do_not(self):
        world = self.world()
        self.passes(world, 2)
        engine = world.engine
        observation = engine.discover(world.clock.now()).agents["agent7"]
        plan = types.SimpleNamespace(pending=[object()])
        mark = len(world.v2.calls)
        engine.unread_count(observation, {})
        self.assertEqual(self.ops(world, mark), {}, "nothing pending: the remembered inbox")
        engine.unread_count(observation, {"agent7": plan})
        engine.unread_count(observation, {"agent7": plan})
        self.assertEqual(self.ops(world, mark), {"session.inbox.list": 2}, "pending: read afresh every time, so a new note is noticed at the next pass")

    def test_delivered_keys_probes_with_one_small_read_when_nothing_changed(self):
        world = self.world()
        engine = world.engine
        sid = world.sessions["agent6"]
        engine.delivered_keys(sid, world.clock.now() - 100)
        mark = len(world.v2.calls)
        keys, complete = engine.delivered_keys(sid, world.clock.now() - 100)
        self.assertTrue(complete)
        self.assertEqual(self.ops(world, mark), {"session.message.list": 1, "session.inbox.list": 1}, "one probe and the inbox: no pages")

    def test_zero_remembers_nothing_and_a_bad_setting_is_refused(self):
        world = self.world(v2_cache_seconds=0)
        self.passes(world, 3)
        self.assertGreaterEqual(self.ops(world).get("session.get", 0), 60)
        for key, value in (("v2_cache_seconds", -1), ("v2_reads_per_pass", "8"), ("v2_reads_per_minute", True)):
            with self.subTest(key=key), self.assertRaises(sb.ConfigError):
                sb.validate_config({"opencode": FAKE_OPENCODE, key: value})


class TestV2ReadCorrectness(Base):
    """The remembered reads never make the daemon act on a stale world: keys, prompts, compactions, the budget."""

    def world(self, **config):
        config.setdefault("v2_cache_seconds", 120)
        return World(self, agents=("coder", "platform"), config=config)

    def synthetic(self, world, sid, key, text="note"):
        world.v2._message(world.v2.sessions[sid], "synthetic", text, {"fleet": {"keys": [key], "from": "switchboard"}}, world.clock.now())

    @staticmethod
    def count(world, op, since=0):
        return len([c for c in world.v2.calls[since:] if len(c) > 2 and c[2] == op])

    def test_a_synthetic_message_that_lands_after_the_probe_is_found_and_the_pages_are_read_again(self):
        world = self.world()
        sid, engine = world.sessions["coder"], world.engine
        self.synthetic(world, sid, "k1")
        since = world.clock.now() - 100
        first, complete = engine.delivered_keys(sid, since)
        self.assertEqual((sorted(first), complete), (["k1"], True))
        mark = len(world.v2.calls)
        again, _ = engine.delivered_keys(sid, since)
        self.assertEqual(sorted(again), ["k1"])
        self.assertEqual(self.count(world, "session.message.list", mark), 1, "nothing changed: the probe alone")
        world.tick(3)
        self.synthetic(world, sid, "k2")
        mark = len(world.v2.calls)
        later, _ = engine.delivered_keys(sid, since)
        self.assertEqual(sorted(later), ["k1", "k2"], "the new key is found, not served from memory")
        self.assertGreater(self.count(world, "session.message.list", mark), 1, "the pages were read again")

    def test_an_earlier_since_than_the_remembered_one_reads_the_pages_again(self):
        world = self.world()
        sid, engine = world.sessions["coder"], world.engine
        self.synthetic(world, sid, "old")
        world.tick(500)
        self.synthetic(world, sid, "new")
        recent, _ = engine.delivered_keys(sid, world.clock.now() - 100)
        self.assertEqual(sorted(recent), ["new"])
        older, _ = engine.delivered_keys(sid, world.clock.now() - 1000)
        self.assertEqual(sorted(older), ["new", "old"], "a longer look-back is a new read, not the remembered short one")

    def test_a_person_s_prompt_behind_more_than_ten_fleet_messages_is_still_seen(self):
        world = self.world()
        sid = world.sessions["coder"]
        session = world.v2.sessions[sid]
        world.v2._message(session, "user", "please stop", None, world.clock.now())          # a person
        for n in range(15):
            world.tick(1)
            world.v2._message(session, "user", "task %d" % n, {"fleet": {"from": "fleet-task"}}, world.clock.now())
        prompts = world.engine.reads.human_prompts_newest(sid)
        self.assertEqual([m["text"] for m in prompts], ["please stop"])
        for n in range(60):
            world.tick(1)
            world.v2._message(session, "user", "more %d" % n, {"fleet": {"from": "fleet-task"}}, world.clock.now())
        self.assertEqual(world.engine.reads.human_prompts_newest(sid), [], "buried under more than the wide read covers: said in the docstring, and a write is re-checked")

    def test_compactions_are_remembered_for_the_memory_but_never_more_than_thirty_seconds_and_a_write_forgets_them(self):
        world = self.world(v2_cache_seconds=300)
        sid, engine = world.sessions["coder"], world.engine
        engine.reads.compaction_page(sid, 5, world.clock.now())
        mark = len(world.v2.calls)
        engine.reads.compaction_page(sid, 5, world.clock.now() + 29)
        self.assertEqual(self.count(world, "session.message.list", mark), 0)
        engine.reads.compaction_page(sid, 5, world.clock.now() + 31)
        self.assertEqual(self.count(world, "session.message.list", mark), 1, "at most 30 s, whatever v2_cache_seconds says")
        engine.reads.forget(sid)
        engine.reads.compaction_page(sid, 5, world.clock.now() + 32)
        self.assertEqual(self.count(world, "session.message.list", mark), 2, "a write to the session forgets it")

    def test_a_prompt_is_read_again_only_when_the_session_moved_and_forget_clears_it(self):
        world = self.world()
        sid, engine = world.sessions["coder"], world.engine
        info = world.v2.op_session_get({"sessionID": sid}, None)
        engine.reads.human_prompt(sid, info, world.clock.now())
        mark = len(world.v2.calls)
        engine.reads.human_prompt(sid, info, world.clock.now())
        self.assertEqual(self.count(world, "session.message.list", mark), 0, "time.updated did not move")
        engine.reads.forget(sid)
        engine.reads.human_prompt(sid, info, world.clock.now())
        self.assertEqual(self.count(world, "session.message.list", mark), 1, "forgotten: read again")

    def test_a_prompt_read_past_the_budget_returns_what_is_remembered(self):
        world = self.world(v2_reads_per_pass=0)
        sid, engine = world.sessions["coder"], world.engine
        info = world.v2.op_session_get({"sessionID": sid}, None)
        engine.reads.human_prompt(sid, info, world.clock.now())   # the first read is always made
        moved = dict(info, time=dict(info["time"], updated=info["time"]["updated"] + 5000))
        mark = len(world.v2.calls)
        engine.reads.begin_pass()
        engine.reads.human_prompt(sid, moved, world.clock.now())
        self.assertEqual(self.count(world, "session.message.list", mark), 0, "no budget: the remembered prompt stands")
        self.assertEqual(engine.reads.deferred, 1)

    def test_the_brief_a_launch_sends_forgets_what_was_remembered(self):
        world = self.world()
        sid = world.sessions["coder"]
        info = world.v2.op_session_get({"sessionID": sid}, None)
        world.engine.reads.inbox(sid, world.clock.now())
        world.engine.reads.human_prompt(sid, info, world.clock.now())
        self.assertTrue(sid in world.engine.reads.inboxes and sid in world.engine.reads.prompts)
        world.v2.prompt = lambda *args, **kwargs: None   # the fake takes no brief: what matters is what the daemon forgets afterwards
        sb.send_brief(world.engine, "coder", sid, "Do the thing")
        self.assertFalse(sid in world.engine.reads.inboxes or sid in world.engine.reads.prompts or sid in world.engine.reads.sessions)

    def test_the_delivered_keys_memory_drops_its_oldest_entry_not_all_of_them(self):
        world = self.world()
        engine = world.engine
        engine._delivered = {"ses_%d" % n: (None, 0, sb.KeyTimes()) for n in range(201)}
        sid = world.sessions["coder"]
        engine.delivered_keys(sid, world.clock.now() - 100)
        self.assertEqual(len(engine._delivered), 201, "one in, the oldest out")
        self.assertNotIn("ses_0", engine._delivered)
        self.assertIn("ses_200", engine._delivered)


class TestV2ClientBackpressure(Base):
    """The client over a latency-injecting fake CLI: the breaker's effect on real calls, the audit once per episode, the status line."""

    def setUp(self):
        super().setUp()
        self.clock = [0.0]
        self.calls = []
        self.delay = 0.1
        self.timeout = False

    def runner(self, argv, **kwargs):
        self.calls.append(argv[2])
        self.clock[0] += self.delay
        if self.timeout:
            raise subprocess.TimeoutExpired(argv, 1)
        return subprocess.CompletedProcess(argv, 0, json.dumps({"data": []}), "")

    def client(self):
        return sb.V2Client("/fake/bin/opencode", {}, self.runner, 1, monotonic=lambda: self.clock[0])

    def test_after_timeouts_an_optional_read_fails_fast_without_a_process_and_a_write_still_goes(self):
        client = self.client()
        self.timeout = True
        for _ in range(sb.V2_TIMEOUT_STREAK):
            with self.assertRaises(sb.V2Error):
                client.session_active()
        self.timeout = False
        before = len(self.calls)
        with self.assertRaises(sb.V2Error) as caught:
            client.session_active()
        self.assertEqual(caught.exception.reason, "backoff")
        self.assertEqual(len(self.calls), before, "no process was started for a skipped read")
        client._call("session.synthetic", {"sessionID": "ses_a"}, {"id": "msg_1", "text": "wake"})
        client.session_get("ses_a")   # discovery and the re-check before a write: a delivery cannot go without it
        client.inbox_list("ses_a")
        client.message_page("ses_a", 10, "synthetic")
        self.assertEqual(len(self.calls), before + 4, "a write, the session read, the inbox and the delivery key read all went through")
        self.assertEqual(client.breaker.skipped, 1, "the one skipped read is counted once, in one place")
        with self.assertRaises(sb.V2Error):
            client.message_list("ses_a", limit=5)   # an ordinary transcript read is optional

    def test_it_resumes_by_itself_once_the_service_answers_quickly_again(self):
        client = self.client()
        self.timeout = True
        for _ in range(sb.V2_TIMEOUT_STREAK):
            with self.assertRaises(sb.V2Error):
                client.session_active()
        self.timeout = False
        self.clock[0] += sb.V2_BACKOFF_BASE + 1
        for _ in range(sb.V2_RECOVER_OK):
            client.session_active()
        self.assertEqual(client.breaker.state, "closed")
        client.session_get("ses_a")

    def test_the_engine_audits_one_v2_backoff_per_episode_and_the_daemons_link_status_says_so(self):
        world = World(self, agents=("platform",))
        engine = world.new_engine()
        client = engine.v2
        client.monotonic = lambda: self.clock[0]
        client.breaker.clock = client.monotonic
        client.state_dir = world.state
        world.v2.fail_with = None
        real = client.runner

        def slow(argv, **kwargs):
            self.clock[0] += 30
            return real(argv, **kwargs)
        client.runner = slow
        for _ in range(sb.V2_SLOW_MIN_SAMPLES + 4):
            try:
                client.session_active()
            except sb.V2Error:
                pass
        events = [e for e in world.audit() if e["event"] in ("v2.backoff", "v2.resume")]
        self.assertEqual([e["event"] for e in events], ["v2.backoff"], "one line for the episode, not one per skipped read")
        self.assertEqual(events[0]["detail"]["episode"], 1)
        line = sb.v2_link_status_line(world.state, time.time())
        self.assertIn("OPEN", line)
        self.assertIn("v2.backoff", line)
        self.assertEqual(stat.S_IMODE((world.state / sb.V2_LINK_STATUS_FILE).stat().st_mode), 0o600)

    def test_a_status_line_is_only_shown_for_a_written_file_and_reads_closed_when_healthy(self):
        self.assertIsNone(sb.v2_link_status_line(self.home, time.time()))
        client = self.client()
        client.state_dir = self.home
        client.session_active()
        line = sb.v2_link_status_line(self.home, time.time())
        self.assertIn("breaker CLOSED", line)
        self.assertIn("fell back to the CLI", line)
