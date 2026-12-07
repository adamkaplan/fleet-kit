"""Test classes moved out of bin/test-switchboard (text unchanged except one path expression, now REPO): cases_101."""
import ast
import contextlib
import inspect
import io
import json
import os
import re
import stat
import subprocess
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock
from support.core import Base, REAL_NODE
from support.fake_hubs import write_report_replay
from support.herdr_world import World, daemon_text
from support.loader import captured, sb, switchboard_source
from support.paths import BIN, REPO
from support.policy_and_doc_tables import COS_ONLY_MAXIMS, HYGIENE_MAXIMS, ROLE_LINE_LIMITS, RUBRIC, SHARED_MAXIMS, STOPPED_NEWS_RULES, maxims_block
from support.scenario_roles import AGENT_FILES, ROLE_BYTE_LIMITS, WORKER_ROLES, role_of
from support.wire_fakes import FAKE_HERDR, FAKE_OPENCODE, herdr_typing_violations
from test_cases_27 import PR4Base
from test_cases_29 import TestClearNotice


class TestClearNoticeOrderMutants(unittest.TestCase):
    """#1720: the one test of the clear notice's order (TestClearNotice) run against two mutants of the code under test, each in a scratch rebuild of the function (the file on disk is not touched); the unmutated control passes."""

    TEST = "test_the_notice_is_last_and_a_send_that_blocks_neither_delays_nor_alters_the_clear"
    ORDER_TEXT = "must come before every send attempt"
    NEVER_TEXT = "the notice thread never reached the send"

    @contextlib.contextmanager
    def rebuilt(self, name, old, new):
        source = textwrap.dedent(inspect.getsource(getattr(sb, name)))
        self.assertIn(old, source, "the mutant target is in %s" % name)
        original = getattr(sb, name)
        exec(compile(source.replace(old, new, 1), "<mutant>", "exec"), sb.__dict__)
        try:
            yield
        finally:
            setattr(sb, name, original)

    def run_the_test(self, enter_wait=10):
        stream = io.StringIO()
        case = TestClearNotice(self.TEST)
        case.ENTER_WAIT_SECONDS = enter_wait
        result = unittest.TextTestRunner(stream=stream, verbosity=0).run(unittest.TestSuite([case]))
        return result.wasSuccessful(), stream.getvalue()

    def test_the_control_passes_and_both_mutants_of_the_notice_order_are_killed(self):
        ok, text = self.run_the_test()
        self.assertTrue(ok, "the unmutated control passes: %s" % text)
        killed = 0
        # MUTANT 1: the marker edit (neutralise_marker) moves AFTER notify_clear
        source = textwrap.dedent(inspect.getsource(sb.impact_clear_core))
        # since the move to bin/impact_hold.py (#924) the function carries its `@_unbound(...)` refusal decorator, a name only that module binds: drop that one line from the
        # scratch copy (the order of the notice is the property under test, and the latch's check is not set here, so the refusal would never fire either way)
        source = "".join(l for l in source.splitlines(True) if not l.startswith("@_unbound("))
        self.assertIn("+ neutralise_marker(engine, runner, repo, number, head_now, raw)\n", source)
        original = sb.impact_clear_core
        mutant = source.replace("+ neutralise_marker(engine, runner, repo, number, head_now, raw)\n", "\n", 1)
        mutant = mutant.replace("    if clear_notice_queued(engine, \"clear\"", "    lines += neutralise_marker(engine, runner, repo, number, head_now, raw)\n    if clear_notice_queued(engine, \"clear\"", 1)
        self.assertNotEqual(mutant, source)
        exec(compile(mutant, "<mutant1>", "exec"), sb.__dict__)
        try:
            ok1, text1 = self.run_the_test()
        finally:
            sb.impact_clear_core = original
        with self.rebuilt("notify_clear", "        worker.start()\n", "        pass\n"):
            ok2, text2 = self.run_the_test(enter_wait=0.3)
        k1 = (not ok1) and self.ORDER_TEXT in text1
        k2 = (not ok2) and self.NEVER_TEXT in text2 and self.ORDER_TEXT not in text2
        killed = int(k1) + int(k2)
        print("control passed; mutant 1 (marker edit after the notice) killed=%s; mutant 2 (the notice thread never starts) killed=%s; %d of 2 killed" % (k1, k2, killed))
        self.assertTrue(k1, "mutant 1 fails with the order text: %s" % text1[-600:])
        self.assertTrue(k2, "mutant 2 fails with the never-reached text only: %s" % text2[-600:])
        self.assertEqual(killed, 2)


class TestHeadlessPresence(Base):
    """#433 slice 2: a worker with NO terminal. Its state comes from the OpenCode service alone (bin/agent_presence.py); discovery lists it with the
    pane `(headless)`; a delivery to it is not held; a service that does not answer makes it `unknown`, never dead and never working."""

    def setUp(self):
        super().setUp()
        self.world = World(self, agents=("boss",))
        self.ap = sb.load_agent_presence()
        self.engine = self.world.new_engine("cli")
        self.url = "http://127.0.0.1:49374"

    def headless(self, name="hw", role="coder", reports_to="boss", register=True, fleet_name=None):
        sid = self.world.v2.create_session({"fleet": {"name": fleet_name or name, "role": role, "reports_to": reports_to, "headless": True}}, directory=str(self.home))
        if register:
            self.ap.save_record(self.world.state, name, sid, self.url, now=self.world.clock.now())
        return sid

    def discover(self):
        return self.engine.discover(self.world.clock.now())

    def run_cli(self, *argv):
        with captured() as (out, err):
            code = sb.main(list(argv), runner=self.world.route, now=self.world.clock.now, socket_call=self.world.herdr.socket)
        return code, out.getvalue(), err.getvalue()

    def test_state_of_is_the_rule_the_spike_measured(self):
        s, a = self.ap.state_of, {"type": "running"}
        idle_msg, user_msg = {"type": "idle"}, {"type": "user"}
        self.assertEqual(s(a, [], [], None, True), "working")
        self.assertEqual(s(a, [{"id": "per_1"}], [], None, True), "blocked", "a pending permission, while active, is blocked")
        self.assertEqual(s(a, None, [{"id": "frm_1"}], None, True), "blocked", "a pending form, while active, is blocked")
        self.assertEqual(s(None, [{"id": "per_1"}], [{"id": "frm_1"}], idle_msg, True), "idle", "lists alone never make a session blocked: it must be active")
        self.assertEqual(s(None, None, None, None, True), "idle", "a session with no message yet is idle")
        self.assertEqual(s(None, None, None, idle_msg, True), "idle")
        self.assertEqual(s(None, None, None, user_msg, True), "idle", "a prompt queued a moment before the turn starts is seen as idle until the next read")
        self.assertEqual(s(a, [{"id": "x"}], [{"id": "y"}], idle_msg, False), "unknown", "an unreachable service is unknown, whatever else was passed")
        self.assertEqual(s(None, None, None, None, False), "unknown")

    def test_a_headless_worker_is_discovered_with_its_state_from_the_service_and_never_as_not_found(self):
        sid = self.headless()
        found = self.discover().agents["hw"]
        self.assertEqual((found.headless, found.pane, found.status, found.session_id), (True, None, "idle", sid))
        self.assertIsNone(found.problem)
        self.world.v2.start_turn(sid, "work", False, lasts=600)
        self.assertEqual(self.discover().agents["hw"].status, "working")
        self.world.v2.__dict__.setdefault("asks", {})[sid] = [{"id": "per_1", "action": "shell", "resources": ["echo x"]}]
        self.assertEqual(self.discover().agents["hw"].status, "blocked")
        self.world.v2.__dict__["asks"][sid] = []
        self.world.v2.__dict__.setdefault("forms", {})[sid] = [{"id": "frm_1", "title": "Questions", "fields": []}]
        self.assertEqual(self.discover().agents["hw"].status, "blocked")
        self.world.v2.__dict__["forms"][sid] = []
        self.world.tick(1200)
        self.assertEqual(self.discover().agents["hw"].status, "idle")

    def test_an_unreachable_service_makes_it_unknown_with_a_problem_never_dead_never_working_and_it_is_not_dropped(self):
        sid = self.headless()
        self.world.v2.down = True
        found = self.discover().agents["hw"]
        self.assertEqual((found.status, found.headless, found.session_id), ("unknown", True, sid))
        self.assertIn("did not answer", found.problem)
        self.world.v2.down = False
        self.assertEqual(self.discover().agents["hw"].status, "idle", "back as soon as the service answers")

    def test_an_active_answer_that_is_not_a_dict_is_unknown_never_idle(self):
        sid = self.headless()
        class Stub:
            def __init__(self, answer):
                self.answer = answer
            def session_active(self):
                return self.answer
        for answer in ([], ["x"], "running", None, 7):
            state, why = self.ap.read_state(Stub(answer), sid)
            self.assertEqual(state, "unknown", repr(answer))
            self.assertIn("unreadable", why)
        self.assertEqual(self.ap.read_state(Stub({}), sid)[0], "idle", "an empty dict is a real answer: nothing is active")
        original = self.world.v2.op_session_active
        for answer in ([], "x", None):
            self.world.v2.op_session_active = lambda params, body, answer=answer: answer
            found = self.discover().agents["hw"]
            self.assertEqual(found.status, "unknown", repr(answer))
        self.world.v2.op_session_active = original

    def test_a_terminal_only_fleet_has_no_headless_key_and_a_headless_worker_has_it(self):
        sid = self.headless()
        agents = self.discover().agents
        self.assertIs(agents["hw"].to_json()["headless"], True)
        self.assertNotIn("headless", agents["boss"].to_json(), "a terminal worker's JSON is what it was before")

    def test_a_record_alone_is_not_presence_the_session_must_exist_and_carry_the_workers_name(self):
        self.headless(name="gone")
        del self.world.v2.sessions[next(iter(s for s, v in self.world.v2.sessions.items() if v["metadata"]["fleet"]["name"] == "gone"))]
        self.headless(name="other", fleet_name="someone-else")                      # a record pointing at another agent's session
        found = self.discover().agents
        self.assertNotIn("gone", found)
        self.assertNotIn("other", found)

    def test_a_terminal_that_runs_the_session_wins_over_the_headless_picture_of_it(self):
        self.world.add_agent("hw", fleet={"role": "coder", "reports_to": "boss"})
        sid = self.world.sessions["hw"]
        self.ap.save_record(self.world.state, "hw", sid, self.url)
        self.world.herdr.panes[self.world.panes["hw"]]["program"] = FAKE_OPENCODE + " -s " + sid
        found = self.discover().agents["hw"]
        self.assertEqual((found.headless, found.pane), (False, self.world.panes["hw"]))

    def test_a_delivery_to_a_headless_worker_is_not_held_and_reads_it_again_first_and_an_outage_holds_it_without_dropping_it(self):
        sid = self.headless()
        texts = lambda: [m.get("text", "") for m in self.world.v2.sessions[sid]["messages"] if m["type"] in ("user", "synthetic")]
        reads = []
        real = sb.Switchboard.reobserve
        with mock.patch.object(sb.Switchboard, "reobserve", lambda self_, previous, now: reads.append(previous.headless) or real(self_, previous, now)):
            outcome = self.engine.send("boss", "hw", "please start", None, None)
        self.assertTrue(outcome["sent"], outcome)
        self.assertEqual(reads, [True], "the headless worker was read again just before the write")
        self.assertTrue(any("please start" in t for t in texts()), texts())
        before = len(texts())
        self.world.v2.down = True
        held = self.engine.send("boss", "hw", "again", None, None)
        self.assertFalse(held["sent"])
        self.assertEqual(held["action"], "hold", held)
        self.assertIn("cannot reach the OpenCode service", held["reason"])
        self.world.v2.down = False
        self.assertEqual(len(texts()), before, "nothing reached the session during the outage")
        self.assertTrue(self.engine.send("boss", "hw", "again", None, None)["sent"], "the same send goes through once the service is back")
        self.assertTrue(any("again" in t for t in texts()))

    def test_herdr_down_still_discovers_the_headless_worker_and_a_404_or_a_changed_record_is_not_a_worker(self):
        sid = self.headless()
        self.world.herdr.down = True
        found = self.discover()
        self.assertEqual(found.agents["hw"].status, "idle")
        self.assertTrue(any("herdr unreachable" in p for p in found.problems))
        self.world.herdr.down = False
        before = self.discover().agents["hw"]
        other = self.headless(name="hw2", register=False)
        self.ap.save_record(self.world.state, "hw", other, self.url)               # the record now names another session
        self.assertIsNone(self.engine.reobserve(before, self.world.clock.now())[0], "a changed record is refused")
        self.ap.save_record(self.world.state, "hw", sid, self.url)
        fresh, why = self.engine.reobserve(before, self.world.clock.now())
        self.assertEqual((fresh.name, fresh.headless, why), ("hw", True, None))
        self.world.v2.down = True
        self.assertIsNone(self.engine.reobserve(before, self.world.clock.now())[0], "an unreachable service is never a delivery")
        self.world.v2.down = False
        del self.world.v2.sessions[sid]
        self.assertNotIn("hw", self.discover().agents, "a session the service no longer has is not a worker")

    def test_a_record_that_names_a_terminal_agent_with_another_session_is_a_conflict_not_a_takeover(self):
        self.world.add_agent("t1", fleet={"role": "coder", "reports_to": "boss"})
        imposter = self.world.v2.create_session({"fleet": {"name": "t1", "role": "coder", "reports_to": "boss"}})
        self.ap.save_record(self.world.state, "t1", imposter, self.url)
        found = self.discover().agents["t1"]
        self.assertFalse(found.headless, "the terminal's own session keeps the name")
        self.assertEqual(found.session_id, self.world.sessions["t1"])
        self.assertEqual(found.conflict, [imposter], "the other session is a conflict, and a conflict is never delivered to")

    def test_a_headless_worker_that_finishes_or_blocks_wakes_its_boss_like_any_worker(self):
        sid = self.headless()
        self.world.v2.start_turn(sid, "work", False, lasts=30)
        self.discover()
        self.world.tick(60)
        self.discover()
        facts, _ = self.engine.collect_facts()
        idle = [f for f in facts if f.kind in (sb.WORKER_IDLE, "worker.stopped") and f.recipient == "boss"]     # a bare idle is a rider; a stop the triage finds is a wake
        self.assertEqual(len(idle), 1, [(f.kind, f.recipient) for f in facts])
        self.assertIn("hw", idle[0].summary)
        self.world.v2.start_turn(sid, "more", False, lasts=600)
        self.world.v2.__dict__.setdefault("asks", {})[sid] = [{"id": "per_9", "action": "shell", "resources": ["echo hi"], "save": ["echo *"]}]
        self.discover()
        facts, _ = self.engine.collect_facts()
        blocked = [f for f in facts if f.kind == sb.WORKER_BLOCKED and f.recipient == "boss"]
        self.assertEqual(len(blocked), 1, [(f.kind, f.recipient) for f in facts])

    def watched(self):
        """A headless worker with a watch terminal open on it: (session id, pane)."""
        sid = self.headless()
        code, out, err = self.watch_cli()
        self.assertEqual(code, 0, err)
        return sid, json.loads(out)["pane"]

    def test_closing_a_watch_terminal_is_not_a_dead_pane_and_wakes_nobody(self):
        """Evidence: a watched headless worker's tab was closed; the pass that still held the old pane called it DEAD and its boss got a 'dead' report."""
        sid, pane = self.watched()
        engine = self.world.new_engine("cli")
        discovery = engine.discover(self.world.clock.now())
        self.assertEqual(discovery.agents["hw"].pane, pane, "the premise: the pass saw the watch pane")
        self.world.herdr.panes.pop(pane)                                  # the person closes the watch terminal between discovery and the check
        sb.pane_health_pass(engine, self.world.clock.now())
        self.assertEqual([e for e in self.world.audit() if e["event"] in ("fleetpane.dead", "fleetpane.detached")], [], "no dead event for a closed watch pane")
        self.assertEqual(engine.pane_alerts, {}, "and no alert for cos")
        later = engine.discover(self.world.clock.now() + 60)
        self.assertTrue(later.agents["hw"].headless)
        sb.pane_health_pass(engine, self.world.clock.now() + 60)
        self.assertEqual(engine.pane_alerts, {})
        self.assertNotIn("hw", sb.read_pane_health(self.world.state)["states"], "a headless worker keeps no pane verdict at all")

    def test_a_stale_dead_verdict_of_a_headless_worker_is_cleared_with_its_alert(self):
        sid, pane = self.watched()
        engine = self.world.new_engine("cli")
        engine.discover(self.world.clock.now())
        data = sb.read_pane_health(self.world.state)
        data["states"]["hw"] = {"state": sb.PANE_DEAD, "why": "left by an earlier pass", "pane": pane, "session": sid, "at": int(self.world.clock.now())}
        data["agents"]["hw"] = {"session": sid, "pane": pane}
        sb.write_pane_health(self.world.state, dict(data, at=int(self.world.clock.now())))
        self.world.herdr.panes.pop(pane)
        engine.discover(self.world.clock.now() + 1)                       # headless again
        sb.pane_health_pass(engine, self.world.clock.now() + 1)
        self.assertEqual(engine.pane_alerts, {})
        self.assertNotIn("hw", sb.read_pane_health(self.world.state)["states"])

    def test_a_headless_record_for_another_session_does_not_hide_a_dead_terminal_worker(self):
        self.world.add_agent("termworker", fleet={"role": "coder", "reports_to": "boss"})
        self.ap.save_record(self.world.state, "termworker", "ses_someoneelse", None, now=self.world.clock.now())   # a stale record from an earlier headless life of the name
        engine = self.world.new_engine("cli")
        pane = engine.discover(self.world.clock.now()).agents["termworker"].pane
        self.world.herdr.panes.pop(pane)
        sb.pane_health_pass(engine, self.world.clock.now())
        self.assertEqual([e["subject"] for e in self.world.audit() if e["event"] == "fleetpane.dead"], ["termworker"], "exactly one dead event")
        self.assertIn("termworker", engine.pane_alerts)

    def test_an_unreadable_headless_record_never_hides_a_dead_pane(self):
        sid, pane = self.watched()
        engine = self.world.new_engine("cli")
        engine.discover(self.world.clock.now())
        self.world.herdr.panes.pop(pane)
        with mock.patch.object(self.ap, "load_record", side_effect=OSError("unreadable")), mock.patch.object(sb, "load_agent_presence", lambda: self.ap):
            sb.pane_health_pass(engine, self.world.clock.now())
        self.assertEqual([e["subject"] for e in self.world.audit() if e["event"] == "fleetpane.dead"], ["hw"], "when in doubt the alert goes out")

    def test_a_terminal_worker_whose_pane_is_really_gone_is_still_dead(self):
        self.world.add_agent("termworker", fleet={"role": "coder", "reports_to": "boss"})
        engine = self.world.new_engine("cli")
        discovery = engine.discover(self.world.clock.now())
        pane = discovery.agents["termworker"].pane
        self.world.herdr.panes.pop(pane)
        sb.pane_health_pass(engine, self.world.clock.now())
        self.assertEqual([e["subject"] for e in self.world.audit() if e["event"] == "fleetpane.dead"], ["termworker"])
        self.assertIn("termworker", engine.pane_alerts)

    def test_the_status_command_lists_a_headless_worker_it_reads_the_records_from_the_state_directory(self):
        sid = self.headless()
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        report = sb.collect_status(self.world.route, self.world.clock.now)
        rows = {row["name"]: row for row in report["agents"]["list"]}
        self.assertIn("hw", rows, "status never listed a worker with no terminal: it built its engine with no state directory")
        self.assertEqual((rows["hw"]["observation"]["session"], rows["hw"]["observation"]["status"]), (sid, "idle"))
        self.assertTrue(rows["hw"]["observation"]["headless"])

    def test_a_discovery_that_did_not_scan_the_records_judges_nothing_lost(self):
        self.world.add_agent("cos", fleet={"role": "chief-of-staff"})
        sid = self.headless()
        engine = self.world.new_engine("cli")
        engine.discover(self.world.clock.now())
        del self.world.v2.sessions[sid]
        engine.discovery.headless_records = None                          # this look did not scan (or the scan failed)
        self.assertEqual([f for f in engine.collect_facts()[0] if f.kind in ("headless.lost", "headless.restarted")], [])
        engine.discover(self.world.clock.now())                           # the next look scans, sees the record, finds the session gone
        self.assertEqual(len([f for f in engine.collect_facts()[0] if f.kind == "headless.lost"]), 1)

    def test_the_status_command_writes_nothing_in_the_state_directory(self):
        self.headless()
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        state, writes = str(self.world.state), []
        real = {"replace": os.replace, "rename": os.rename, "open": os.open, "builtin": open}
        def note(path):
            if str(path).startswith(state) and not str(path).endswith(".lock"):
                writes.append(str(path))
        def replace(src, dst, *a, **k):
            note(dst); return real["replace"](src, dst, *a, **k)
        def rename(src, dst, *a, **k):
            note(dst); return real["rename"](src, dst, *a, **k)
        def os_open(path, flags, *a, **k):
            if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
                note(path)
            return real["open"](path, flags, *a, **k)
        def builtin_open(file, mode="r", *a, **k):
            if isinstance(file, (str, os.PathLike)) and any(c in str(mode) for c in "wax+"):
                note(file)
            return real["builtin"](file, mode, *a, **k)
        with mock.patch.object(os, "replace", replace), mock.patch.object(os, "rename", rename), \
                mock.patch.object(os, "open", os_open), mock.patch("builtins.open", builtin_open):
            report = sb.collect_status(self.world.route, self.world.clock.now)
        self.assertIn("hw", [row["name"] for row in report["agents"]["list"]], "the worker is listed (the premise of the check)")
        self.assertEqual(writes, [], "status wrote nothing in the state directory (lock files excepted: every command makes them)")

    def test_a_status_engine_given_a_real_state_directory_would_write_so_the_check_above_bites(self):
        """The mutation the writes test must catch: the same status engine with `state_dir` set records the remembered bosses."""
        self.headless()
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        real, wrote = sb.Switchboard.__init__, []
        def with_state_dir(engine, config, v2, herdr, audit, sources=(), now=None, actor="daemon", intents=None, state_dir=None):
            real(engine, config, v2, herdr, audit, sources, now, actor, intents, state_dir=self.world.state)
        original_write = sb._write_small
        with mock.patch.object(sb.Switchboard, "__init__", with_state_dir), \
                mock.patch.object(sb, "_write_small", lambda state, name, data: wrote.append(name) or original_write(state, name, data)):
            sb.collect_status(self.world.route, self.world.clock.now)
        self.assertIn(sb.HEADLESS_SERVICE_FILE, wrote, "with a state directory the engine writes: this is what the status engine must never be given")

    def test_a_reassigned_boss_is_shown_for_a_headless_worker_in_status_and_in_the_daemon_and_a_terminal_workers_row_is_unchanged(self):
        sid = self.headless()
        terminal = self.world.add_agent("termworker", fleet={"role": "coder", "reports_to": "boss"})
        reassign = sb.load_module("reassign")
        reassign.write_overrides(self.world.state, {
            "hw": {"boss": "boss2", "was": "boss", "original": "boss", "session": sid, "by": "operator", "at": self.world.clock.now()},
            "termworker": {"boss": "boss2", "was": "boss", "original": "boss", "session": self.world.sessions["termworker"], "by": "operator", "at": self.world.clock.now()}})
        daemon = self.world.new_engine("cli").discover(self.world.clock.now()).agents
        self.assertEqual((daemon["hw"].fleet["reports_to"], daemon["termworker"].fleet["reports_to"]), ("boss2", "boss2"), "the daemon follows the reassignment for both")
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        rows = {row["name"]: row["observation"] for row in sb.collect_status(self.world.route, self.world.clock.now)["agents"]["list"] if row.get("observation")}
        self.assertEqual(rows["hw"]["fleet"]["reports_to"], "boss2", "status shows the headless worker's reassigned boss")
        self.assertEqual(rows["termworker"]["fleet"]["reports_to"], "boss", "a terminal worker's status row is exactly as before (the status engine has no state directory)")

    def test_a_worker_launched_during_a_pass_is_never_reported_lost_by_that_pass(self):
        """The daemon discovers, THEN the fact sources run; a launch that lands between the two wrote its record after discovery looked."""
        self.world.add_agent("cos", fleet={"role": "chief-of-staff"})    # a lost report with no remembered boss goes to the Chiefs of Staff
        engine = self.world.new_engine("cli")
        engine.discover(self.world.clock.now())                           # the pass's discovery: no headless record yet
        sid = self.headless()                                             # the launch lands now: the session AND its record
        facts = [f for f in engine.collect_facts()[0] if f.kind == "headless.lost"]
        self.assertEqual(facts, [], "a record discovery never saw is not a lost session")
        self.assertEqual(self.discover().agents["hw"].session_id, sid)   # the next pass finds it
        self.assertEqual([f for f in engine.collect_facts()[0] if f.kind == "headless.lost"], [])

    def test_status_lists_it_with_the_pane_headless(self):
        self.headless()
        line = sb._agent_line({"name": "hw", "observation": self.discover().agents["hw"].to_json(), "plan": None})
        self.assertIn("(headless)", line)
        self.assertIn("idle", line)

    def test_the_record_is_private_and_only_a_loopback_local_worker_is_accepted(self):
        sid = self.headless(register=False)
        body = self.ap.save_record(self.world.state, "hw", sid, self.url, now=5)
        self.assertEqual((body["kind"], body["worker"], body["session"], body["url"]), ("local", "hw", sid, self.url))
        path = Path(self.world.state) / "headless" / "hw.json"
        self.assertEqual(oct(path.stat().st_mode & 0o777), "0o600")
        self.assertEqual(oct((Path(self.world.state) / "headless").stat().st_mode & 0o777), "0o700")
        for bad in ("https://example.test:443", "http://example.test:80", "http://127.0.0.1", "http://127.0.0.1:49374/x", "ftp://127.0.0.1:1"):
            with self.assertRaises(ValueError, msg=bad):
                self.ap.save_record(self.world.state, "hw", sid, bad)
        with self.assertRaises(ValueError):
            self.ap.save_record(self.world.state, "../escape", sid, self.url)
        with self.assertRaises(ValueError):
            self.ap.save_record(self.world.state, "hw", "not-a-session", self.url)
        path.chmod(0o644)
        self.assertIsNone(self.ap.load_record(self.world.state, "hw"), "a record anyone can write is not trusted")
        path.chmod(0o600)
        self.assertEqual(self.ap.load_record(self.world.state, "hw")["session"], sid)
        path.write_text("{not json")
        self.assertIsNone(self.ap.load_record(self.world.state, "hw"))
        self.assertEqual(self.ap.list_records(self.world.state), [])

    def test_an_unusable_record_is_said_in_discovery_one_line_each_and_reading_never_creates_the_directory(self):
        state = Path(self.world.state)
        self.assertEqual(self.discover().problems, [], "no directory, no records: silent")
        self.assertFalse((state / "headless").exists(), "a read creates nothing")
        sid = self.headless()
        (state / "headless" / "hw.json").chmod(0o644)
        (state / "headless" / "bad.json").write_text("{not json")
        (state / "headless" / "bad.json").chmod(0o600)
        problems = self.discover().problems
        self.assertEqual(len([p for p in problems if "headless record" in p]), 2, problems)
        self.assertTrue(any("hw" in p and "not private" in p for p in problems), problems)
        self.assertTrue(any("bad" in p and "not readable JSON" in p for p in problems), problems)
        self.assertNotIn("hw", self.discover().agents, "an untrusted record is not a worker")
        self.assertEqual(self.ap.read_record(self.world.state, "nobody"), (None, None))

    def test_the_scan_says_a_cap_a_misnamed_file_and_a_symlinked_directory_and_removing_creates_nothing(self):
        state = Path(self.world.state)
        self.assertFalse(self.ap.remove_record(self.world.state, "hw"))
        self.assertFalse((state / "headless").exists(), "removing a record that is not there makes no directory")
        sid = self.headless(register=False)
        for n in range(self.ap.MAX_RECORDS + 3):
            self.ap.save_record(self.world.state, "w%03d" % n, sid, self.url)
        (state / "headless" / "Bad Name.json").write_text("{}")
        records, problems = self.ap.scan_records(self.world.state)
        self.assertEqual(len(records), self.ap.MAX_RECORDS)
        self.assertTrue(any("more than %d headless records" % self.ap.MAX_RECORDS in p for p in problems), problems)
        self.assertTrue(any("Bad Name.json" in p and "not named for a worker" in p for p in problems), problems)
        real = state / "headless"
        moved = state / "headless-real"
        real.rename(moved)
        os.symlink(str(moved), str(real))
        records, problems = self.ap.scan_records(self.world.state)
        self.assertEqual(records, [])
        self.assertEqual(len(problems), 1)
        self.assertIn("not the user's own real directory", problems[0])
        self.assertIsNone(self.ap.load_record(self.world.state, "w000"))

    def launch_hl(self, **overrides):
        args = dict(name="hw", agent="coder", directory=str(self.home), role="coder", reports_to="boss", issue=9, brief="Add a health check")
        args.update(overrides)
        return sb.launch_headless(self.engine, **args)

    def test_scratch_a_headless_launch_makes_the_private_directory_names_it_in_the_brief_and_refuses_a_symlink(self):
        done = self.launch_hl()
        path = Path(self.world.state) / "scratch" / "hw"
        self.assertEqual(stat.S_IMODE(os.lstat(str(path)).st_mode), 0o700)
        text = [m["text"] for m in self.world.v2.sessions[done["session"]]["messages"] if m["type"] == "user"][0]
        self.assertEqual(text.count(str(path)), 1)
        (Path(self.world.state) / "scratch" / "linked").symlink_to(self.home)
        before = set(self.world.v2.sessions)
        with self.assertRaises(sb.LaunchError):
            self.launch_hl(name="linked")
        self.assertEqual(set(self.world.v2.sessions), before)

    def test_a_headless_launch_records_who_ran_it_so_a_headless_tester_can_count_for_its_orchestrator(self):
        done = self.launch_hl(name="hw-tst", role="tester", launched_by="boss")
        fleet = self.world.v2.sessions[done["session"]]["metadata"]["fleet"]
        self.assertEqual((fleet["role"], fleet["reports_to"], fleet.get("launched_by")), ("tester", "boss", "boss"))
        plain = self.launch_hl(name="hw-plain", role="tester")                       # launched from a plain shell: nobody, so it never counts
        self.assertNotIn("launched_by", self.world.v2.sessions[plain["session"]]["metadata"]["fleet"])

    def test_launch_headless_creates_the_session_and_its_record_sends_the_brief_and_opens_no_terminal(self):
        panes_before, calls_before, sessions_before = dict(self.world.herdr.panes), list(self.world.herdr.socket_calls), set(self.world.v2.sessions)
        done = self.launch_hl()
        self.assertEqual(set(self.world.v2.sessions) - sessions_before, {done["session"]}, "exactly one new session")
        self.assertEqual((done["name"], done["pane"], done["tab"], done["headless"]), ("hw", None, None, True))
        session = self.world.v2.sessions[done["session"]]
        self.assertEqual(session["metadata"]["fleet"], {"name": "hw", "role": "coder", "reports_to": "boss", "issue": 9, "headless": True})
        self.assertEqual((session["agent"], session["directory"], session["title"]), ("coder", str(self.home), "hw"))
        self.assertEqual(self.world.herdr.panes, panes_before, "no pane appeared")
        self.assertEqual(self.world.herdr.socket_calls, calls_before, "herdr was asked for no layout, tab or pane")
        brief = [m for m in session["messages"] if m["type"] == "user"]
        self.assertEqual([(m["text"], m["metadata"]) for m in brief], [(sb.scratch_brief("Add a health check", str(Path(self.world.state) / "scratch" / "hw")), {"fleet": {"from": "switchboard", "brief": True}})])
        record = self.ap.load_record(self.world.state, "hw")
        self.assertEqual((record["worker"], record["session"], record["kind"]), ("hw", done["session"], "local"))
        found = self.discover().agents["hw"]
        self.assertEqual((found.headless, found.pane, found.session_id), (True, None, done["session"]))
        self.assertTrue([e for e in self.world.audit() if e["event"] == "headless.launched" and e["subject"] == "hw"])

    def test_send_report_and_retire_work_for_a_headless_worker_unchanged(self):
        done = self.launch_hl()
        self.assertTrue(self.engine.send("boss", "hw", "second thought", None, None)["sent"])
        report = self.world.new_engine("cli").report("hw", "done", "finished the health check")
        self.assertTrue(report.get("sent"), report)
        boss_texts = [m.get("text", "") for m in self.world.v2.sessions[self.world.sessions["boss"]]["messages"] if m["type"] in ("user", "synthetic")]
        self.assertTrue(any("finished the health check" in t for t in boss_texts), boss_texts)
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        os.environ["HERDR_PANE_ID"] = self.world.panes["boss"]
        self.world.clock.t += 3600   # idle long enough for the close of a headless worker
        code, out, err = self.run_cli("retire", "hw", "--close")
        self.assertEqual(code, 0, err)
        self.assertIn("hw is retired", out)
        self.assertIn("ended the session", out)
        self.assertEqual(self.world.herdr.closed, [], "no pane was closed")
        self.assertIn("hw", sb.read_retired(self.world.state))

    def test_a_headless_launch_refuses_a_taken_name_bad_arguments_and_a_terminal_option_and_a_failed_brief_is_undone_and_says_what_was_cleaned(self):
        self.launch_hl()
        with self.assertRaises(sb.LaunchError) as raised:
            self.launch_hl()
        self.assertIn("already exists (headless)", str(raised.exception))
        self.world.add_agent("termworker", fleet={"role": "coder", "reports_to": "boss"})
        with self.assertRaises(sb.LaunchError) as raised:
            self.launch_hl(name="termworker")
        self.assertIn("in pane", str(raised.exception))
        for bad, fragment in ((dict(name="Bad Name"), "name must match"), (dict(directory="relative/dir"), "--dir must be an absolute path"),
                              (dict(agent=""), "--agent is required"), (dict(name="switchboard"), "is reserved")):
            with self.assertRaises(sb.LaunchError, msg=bad) as raised:
                self.launch_hl(**dict(bad, name=bad.get("name", "other")))
            self.assertIn(fragment, str(raised.exception), bad)
        self.assertEqual(sorted(p.stem for p in (Path(self.world.state) / "headless").glob("*.json")), ["hw"], "a refused launch writes no record")
        real_prompt = sb.V2Client.prompt

        def rejecting(self_, session_id, text, metadata=None, delivery=None, resume=None):
            raise sb.V2Error("exit", None, "the service refused the prompt")

        with mock.patch.object(sb.V2Client, "prompt", rejecting):
            with self.assertRaises(sb.LaunchError) as raised:
                self.launch_hl(name="halfway")
        text = str(raised.exception)
        self.assertIn("launch failed; session ses_", text)
        self.assertIn("was deleted", text)
        self.assertIn("its record was removed", text)
        self.assertIsNone(self.ap.load_record(self.world.state, "halfway"), "no record is left for a worker that was never handed over")
        self.assertEqual([s for s in self.world.v2.sessions.values() if s["metadata"].get("fleet", {}).get("name") == "halfway"], [], "no orphan session")
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        code, out, err = self.run_cli("launch", "again", "--agent", "coder", "--dir", str(self.home), "--headless", "--workspace", "w1")
        self.assertNotEqual(code, 0)
        self.assertIn("--headless opens no terminal", err)

    def test_a_failed_launch_after_the_session_exists_deletes_it_and_says_exactly_what_was_cleaned_and_what_remains(self):
        sessions_before = set(self.world.v2.sessions)
        with mock.patch.object(self.ap, "save_record", side_effect=OSError("disk full")):
            with self.assertRaises(sb.LaunchError) as raised:
                self.launch_hl(name="nosave")
        text = str(raised.exception)
        self.assertIn("disk full", text)
        self.assertRegex(text, r"session ses_\w+ was deleted")
        self.assertNotIn("record kept", text)
        self.assertEqual(set(self.world.v2.sessions), sessions_before, "the session created for the launch is gone: no orphan")
        self.assertIsNone(self.ap.load_record(self.world.state, "nosave"))
        events = [e for e in self.world.audit() if e["event"] == "headless.launch_undone" and e["subject"] == "nosave"]
        self.assertEqual(len(events), 1)
        self.world.v2.remove_fails = True       # the service cannot delete: the session remains and the message says so
        with mock.patch.object(self.ap, "save_record", side_effect=OSError("disk full")):
            with self.assertRaises(sb.LaunchError) as raised:
                self.launch_hl(name="nodel")
        text = str(raised.exception)
        self.assertRegex(text, r"session ses_\w+ could NOT be deleted")
        self.assertIn("it has no record", text)
        self.world.v2.remove_fails = False
        with mock.patch.object(sb.V2Client, "prompt", side_effect=sb.V2Error("exit", None, "refused")):
            self.world.v2.remove_fails = True
            with self.assertRaises(sb.LaunchError) as raised:
                self.launch_hl(name="keeps")
        text = str(raised.exception)
        self.assertIn("could NOT be deleted", text)
        self.assertIn("its record was kept", text, "a session that remains keeps its record so status shows it")
        self.assertIsNotNone(self.ap.load_record(self.world.state, "keeps"))

    def test_a_headless_launch_into_a_repo_with_a_named_gh_account_is_refused_and_any_other_says_what_identity_it_has(self):
        self.engine.accounts = sb.GhAccounts({"gh": "gh", "call_timeout_seconds": 5, "gh_users": {"acme/*": "acct-ops"}}, self.world.route, self.world.clock.now, environ={})
        sessions_before = set(self.world.v2.sessions)
        with self.assertRaises(sb.LaunchError) as raised:
            self.launch_hl(name="pinned", repo="acme/widget")
        text = str(raised.exception)
        self.assertIn("acct-ops", text)
        self.assertIn("Use a terminal launch", text)
        self.assertEqual(set(self.world.v2.sessions), sessions_before, "refused before anything was created")
        self.assertIsNone(self.ap.load_record(self.world.state, "pinned"))
        done = self.launch_hl(name="plain", repo="other/thing")
        self.assertIn("acts as the OpenCode service environment's own gh account", done["identity"])
        self.assertIn("other/thing", done["identity"])
        self.assertIn("it has no repo", self.launch_hl(name="norepo")["identity"])

    def mapped_route(self, check=None):
        self.engine.accounts = sb.GhAccounts({"gh": "gh", "call_timeout_seconds": 5, "gh_users": {"acme-org/*": "acme-bot"}}, self.world.route, self.world.clock.now,
                                             environ={"GH_TOKEN": "tok-FAKE-9f3a"})
        self.engine.route_check = check if check is not None else (lambda: None)

    def test_a_headless_launch_for_a_mapped_repo_is_accepted_when_the_route_is_proved_and_no_token_is_kept_anywhere(self):
        self.mapped_route()
        done = self.launch_hl(name="mapped", repo="acme-org/widget-api")
        self.assertIn("set up to act as the gh account acme-bot", done["identity"])
        self.assertIn("record resolves to that repo", done["identity"], "the line that only the proof returns, so a launch that never proved fails")
        self.assertIn("NOT checked", done["identity"])
        self.assertEqual(self.world.v2.sessions[done["session"]]["metadata"]["fleet"]["repo"], "acme-org/widget-api")
        self.assertEqual(len([m for m in self.world.v2.sessions[done["session"]]["messages"] if m["type"] == "user"]), 1, "the brief was sent")
        blob = json.dumps([done, self.world.v2.sessions[done["session"]], self.ap.load_record(self.world.state, "mapped")], default=str)
        for path in Path(self.world.state).rglob("*"):
            if path.is_file():
                blob += path.read_text(errors="replace")
        self.assertNotIn("tok-FAKE-9f3a", blob)

    def test_a_headless_launch_for_a_mapped_repo_is_refused_with_no_session_when_the_route_cannot_be_proved(self):
        before = set(self.world.v2.sessions)
        self.mapped_route(check=lambda: "the gh shim is not in place")
        with self.assertRaises(sb.LaunchError) as raised:
            self.launch_hl(name="nopath", repo="acme-org/widget-api")
        self.assertIn("the gh shim is not in place", str(raised.exception))
        self.assertEqual(set(self.world.v2.sessions), before)
        self.mapped_route()
        real_get = self.engine.v2.session_get
        self.engine.v2.session_get = lambda sid: ({"id": sid, "metadata": {"fleet": {"name": "norepo"}}} if sid not in before and self.world.v2.sessions[sid]["title"] == "norepo" else real_get(sid))
        with self.assertRaises(sb.LaunchError) as raised:
            self.launch_hl(name="norepo", repo="acme-org/widget-api")
        self.assertIn("names none as its repo", str(raised.exception))
        self.assertEqual(set(self.world.v2.sessions) - before, set(), "the session was deleted again")
        self.assertIsNone(self.ap.load_record(self.world.state, "norepo"))
        self.mapped_route()
        def down(sid):
            raise sb.V2Error("unreachable", None)
        self.engine.v2.session_get = down
        with self.assertRaises(sb.LaunchError) as raised:
            self.launch_hl(name="down", repo="acme-org/widget-api")
        self.assertIn("was deleted", str(raised.exception))
        self.engine.v2.session_get = real_get
        self.assertEqual(set(self.world.v2.sessions) - before, set())

    def test_the_route_proof_reads_the_session_record_and_no_per_session_environment_so_nothing_depends_on_service_memory(self):
        self.mapped_route()
        done = self.launch_hl(name="again", repo="acme-org/widget-api")
        for _ in range(2):   # the second read stands for the answer of a new service process: the record, never a per-session environment
            self.assertIn("acme-bot", sb.prove_headless_route(self.engine, done["session"], "again", "acme-org/widget-api", "acme-bot"))
        self.assertNotIn("environment", self.world.v2.sessions[done["session"]])
        self.world.v2.sessions[done["session"]]["metadata"]["fleet"]["repo"] = "other-org/thing"   # a record that maps to no (or another) account
        with self.assertRaises(sb.LaunchError) as raised:
            sb.prove_headless_route(self.engine, done["session"], "again", "acme-org/widget-api", "acme-bot")
        self.assertIn("other-org/thing", str(raised.exception))

    def test_a_mapped_repo_with_no_route_check_keeps_the_shipped_refusal_and_the_shim_check_names_what_is_missing(self):
        self.engine.accounts = sb.GhAccounts({"gh": "gh", "call_timeout_seconds": 5, "gh_users": {"acme-org/*": "acme-bot"}}, self.world.route, self.world.clock.now, environ={})
        self.engine.route_check = None
        before = set(self.world.v2.sessions)
        with self.assertRaises(sb.LaunchError) as raised:
            self.launch_hl(name="old", repo="acme-org/widget-api")
        self.assertIn("cannot be pinned to an account", str(raised.exception))
        self.assertEqual(set(self.world.v2.sessions), before)
        with tempfile.TemporaryDirectory() as d:
            self.assertIn("gh shim", sb.shim_route_problem({"FLEET_SWITCHBOARD_SHIMS": d}))
            for tool in ("gh", "git"):
                (Path(d) / tool).write_text("#!/bin/sh\n"); os.chmod(Path(d) / tool, 0o755)
            with tempfile.TemporaryDirectory() as cfg:
                (Path(cfg) / "plugins").mkdir()
                (Path(cfg) / "plugins" / "fleet-hooks.js").write_bytes((Path(sb.KIT_ROOT) / "plugins" / "fleet-hooks" / "index.js").read_bytes())
                self.assertIsNone(sb.shim_route_problem({"FLEET_SWITCHBOARD_SHIMS": d}, config_dir=cfg))
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "gh").write_text("#!/bin/sh\n"); os.chmod(Path(d) / "gh", 0o755)
            (Path(d) / "git").write_text("#!/bin/sh\n"); os.chmod(Path(d) / "git", 0o644)   # present, not executable
            self.assertIn("git shim", sb.shim_route_problem({"FLEET_SWITCHBOARD_SHIMS": d}))
        self.assertIn("absolute", sb.shim_route_problem({"FLEET_SWITCHBOARD_SHIMS": "rel"}))

    def test_the_launch_refuses_a_mapped_repo_when_the_plugin_file_is_not_installed_or_differs_from_this_checkout(self):
        with tempfile.TemporaryDirectory() as shims, tempfile.TemporaryDirectory() as cfg, tempfile.TemporaryDirectory() as kit:
            for tool in ("gh", "git"):
                (Path(shims) / tool).write_text("#!/bin/sh\n"); os.chmod(Path(shims) / tool, 0o755)
            (Path(kit) / "plugins" / "fleet-hooks").mkdir(parents=True)
            (Path(kit) / "plugins" / "fleet-hooks" / "index.js").write_text("export const a = 1\n")
            check = lambda: sb.shim_route_problem({"FLEET_SWITCHBOARD_SHIMS": shims}, config_dir=cfg, kit_root=kit)
            self.mapped_route(check=check)
            before = set(self.world.v2.sessions)
            for state in ("missing", "differs"):
                if state == "differs":
                    (Path(cfg) / "plugins").mkdir(parents=True)
                    (Path(cfg) / "plugins" / "fleet-hooks.js").write_text("export const a = 2\n")
                with self.assertRaises(sb.LaunchError, msg=state) as raised:
                    self.launch_hl(name="plug", repo="acme-org/widget-api")
                self.assertIn("fleet-hooks.js", str(raised.exception), state)
                self.assertEqual(set(self.world.v2.sessions), before, state)
            (Path(cfg) / "plugins" / "fleet-hooks.js").write_text("export const a = 1\n")
            self.assertIsNone(check())
            self.assertIn("acme-bot", self.launch_hl(name="plug", repo="acme-org/widget-api")["identity"])

    def test_each_comparison_of_the_route_proof_refuses_and_leaves_no_session_or_record(self):
        self.engine.accounts = sb.GhAccounts({"gh": "gh", "call_timeout_seconds": 5, "gh_users": {"acme-org/*": "acme-bot", "other-org/*": "other-bot"}}, self.world.route,
                                             self.world.clock.now, environ={})
        self.engine.route_check = lambda: None
        before = set(self.world.v2.sessions)
        real = self.engine.v2.session_get
        cases = {"another name": {"name": "someone-else", "repo": "acme-org/widget-api"}, "no repo": {"name": "cmp"},
                 "another account": {"name": "cmp", "repo": "other-org/thing"}, "another repo, same account": {"name": "cmp", "repo": "acme-org/other-api"}}
        for label, fleet in cases.items():
            self.engine.v2.session_get = lambda sid, fleet=fleet: {"id": sid, "metadata": {"fleet": fleet}}
            with self.assertRaises(sb.LaunchError, msg="direct " + label):   # the proof's own comparison, whatever the launcher checked before it
                sb.prove_headless_route(self.engine, "ses_x", "cmp", "acme-org/widget-api", "acme-bot")
            with self.assertRaises(sb.LaunchError, msg=label):
                self.launch_hl(name="cmp", repo="acme-org/widget-api")
            self.engine.v2.session_get = real
            self.assertEqual(set(self.world.v2.sessions) - before, set(), label)
            self.assertIsNone(self.ap.load_record(self.world.state, "cmp"), label)
        self.engine.v2.session_get = lambda sid: {"id": sid, "metadata": {"fleet": {"name": "cmp", "repo": "acme-org/widget-api"}}}
        with self.assertRaises(sb.LaunchError, msg="the map gives another account than the one launched for"):
            sb.prove_headless_route(self.engine, "ses_x", "cmp", "acme-org/widget-api", "other-bot")
        self.engine.v2.session_get = real

    def test_the_launch_output_and_the_docs_call_the_route_a_mistake_guard_and_a_terminal_launch_the_pane_environment_pin(self):
        self.mapped_route()
        line = self.launch_hl(name="words", repo="acme-org/widget-api")["identity"]
        self.assertIn("pins the account in the pane's environment", line)
        self.assertIn("mistake-guard", line)
        docs = (Path(sb.KIT_ROOT) / "docs" / "switchboard.md").read_text()
        paragraph = docs[docs.index("What differs from a terminal worker"):][:6000]
        for text in (line, paragraph):
            self.assertNotIn("is the boundary", text)
        self.assertIn("OPENCODE_SESSION_ID", paragraph)
        self.assertIn("mistake-guard", paragraph)

    def test_the_named_account_refusal_holds_for_every_spelling_of_a_mapped_repo_exact_and_wildcard_with_a_default_token_set(self):
        users = {"acme/widget": "acct-ops", "wild-org/*": "acct-ops"}
        self.engine.accounts = sb.GhAccounts({"gh": "gh", "call_timeout_seconds": 5, "gh_users": users}, self.world.route, self.world.clock.now, environ={"GH_TOKEN": "x"})
        sessions_before = set(self.world.v2.sessions)
        for spelling in ("acme/widget", "Acme/Widget", "ACME/WIDGET", " acme/widget ", "acme/widget.git", "acme/widget/", "wild-org/any", "WILD-ORG/any", "Wild-Org/Any.git"):
            with self.assertRaises(sb.LaunchError, msg=spelling) as raised:
                self.launch_hl(name="pin", repo=spelling)
            self.assertIn("Use a terminal launch", str(raised.exception), spelling)
        self.assertEqual(set(self.world.v2.sessions), sessions_before, "nothing was created for any spelling")
        mixed = {"Acme/Widget": "acct-ops", "WILD-ORG/*": "acct-ops"}   # the keys are spelled differently too
        self.engine.accounts = sb.GhAccounts({"gh": "gh", "call_timeout_seconds": 5, "gh_users": mixed}, self.world.route, self.world.clock.now, environ={"GH_TOKEN": "x"})
        for spelling in ("acme/widget", "ACME/WIDGET", "wild-org/any"):
            with self.assertRaises(sb.LaunchError, msg=spelling):
                self.launch_hl(name="pin", repo=spelling)
        done = self.launch_hl(name="free", repo="Other-Org/Thing")   # an unmapped repo still launches, whatever its case
        self.assertIn("gh_users has no entry for Other-Org/Thing", done["identity"])
        self.assertIn("it has no repo", self.launch_hl(name="norepo")["identity"], "no repo: nothing to map, so it acts as the service's own account, and says so")
        with self.assertRaises(sb.ConfigError) as raised:   # two spellings of one repo may not name two accounts: refused when the config loads
            sb.validate_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh_users": {"Acme/Widget": "acct-ops", "acme/widget": "acct-two"}})
        sb.validate_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh_users": {"Acme/Widget": "acct-ops", "acme/widget": "ACCT-OPS"}})   # the same account twice is fine
        self.assertIn("the same repo, with different accounts", str(raised.exception))
        accounts = self.engine.accounts
        self.assertEqual([accounts.account_for(r) for r in ("ACME/Widget", "acme/widget.git", "x/y", None, 5)], ["acct-ops", "acct-ops", None, None, None])

    def test_the_plugin_and_the_switchboard_agree_on_the_headless_temp_root_and_name_rule(self):
        node = REAL_NODE
        if node is None:
            self.skipTest("no node")
        plugin = REPO / "plugins" / "fleet-hooks" / "index.js"
        data = self.home / "xdg-data-cross"
        script = 'import(%r).then(m => { console.log(JSON.stringify([m.tmpRootOf({XDG_DATA_HOME: %r}, "/h"), m.AGENT_NAME_RE.source, m.LANE_PREFIX, m.RECORD_NAME_RE.source, m.RECORD_MAX])); })' % (plugin.as_uri(), str(data))
        out = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        root, source, lane, record_name, record_max = json.loads(out.stdout)
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(data)}):
            self.assertEqual(root, str(sb.headless_tmp_root()))
        self.assertEqual(source, sb.NAME_RE.pattern)
        self.assertEqual(lane, sb.LANE_NAME_PREFIX)
        self.assertTrue(sb.agent_tmp_shared_name("cos") and sb.agent_tmp_shared_name(lane + "x") and not sb.agent_tmp_shared_name("coder"))
        presence = self.ap
        self.assertEqual(record_name, presence.NAME_RE.pattern)
        self.assertEqual(record_max, presence.RECORD_MAX)
        self.assertIsNone(sb.reclaim_agent_tmp(self.engine, "coder\n", headless=True) or None)   # a trailing newline is not a name

    def test_s5_retire_of_a_headless_worker_handles_its_private_tmpdir_from_the_plugin(self):
        data = self.home / "xdg-data-846b"
        root = data / sb.PROG / "profile" / "tmp"
        self.launch_hl()
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        os.environ["HERDR_PANE_ID"] = self.world.panes["boss"]
        (root / "hw").mkdir(parents=True)
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(data)}):
            code, out, err = self.run_cli("retire", "hw")
        self.assertEqual(code, 0, err)
        self.assertRegex(out, r"tmpdir: .*hw: removed \(empty\)")
        self.assertFalse((root / "hw").exists())

    def test_retire_frees_the_name_of_a_headless_worker_and_undo_restores_the_record_unless_the_name_was_taken(self):
        done = self.launch_hl()
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        os.environ["HERDR_PANE_ID"] = self.world.panes["boss"]
        code, out, err = self.run_cli("retire", "hw")
        self.assertEqual(code, 0, err)
        self.assertIn("its headless record was removed, so the name is free", out)
        self.assertIsNone(self.ap.load_record(self.world.state, "hw"))
        self.assertIn(done["session"], self.world.v2.sessions, "the session itself keeps running: only the watching stopped")
        again = self.launch_hl()   # the name is free: a new worker can use it
        self.assertNotEqual(again["session"], done["session"])
        code, out, err = self.run_cli("retire", "--undo", "hw")
        self.assertEqual(code, 0, err)
        self.assertIn("a worker named hw exists again, so its old headless record was NOT restored", out)
        self.assertEqual(self.ap.load_record(self.world.state, "hw")["session"], again["session"], "the newer record is untouched")
        code, out, err = self.run_cli("retire", "hw")
        self.assertEqual(code, 0, err)
        code, out, err = self.run_cli("retire", "--undo", "hw")
        self.assertEqual(code, 0, err)
        self.assertIn("its headless record was restored", out)
        self.assertEqual(self.ap.load_record(self.world.state, "hw")["session"], again["session"])
        self.assertEqual(self.discover().agents["hw"].session_id, again["session"])

    def test_the_failure_branches_of_the_undo_and_of_retire_and_undo_each_say_one_line_and_the_cli_prints_the_identity(self):
        with mock.patch.object(sb.V2Client, "interrupt", side_effect=sb.V2Error("exit", None, "no")), \
                mock.patch.object(sb.V2Client, "prompt", side_effect=sb.V2Error("exit", None, "refused")):
            with self.assertRaises(sb.LaunchError) as raised:
                self.launch_hl(name="noint")
        self.assertIn("was deleted", str(raised.exception), "a failed interrupt does not stop the deletion")
        real_remove = sb.V2Client.session_remove
        with mock.patch.object(sb.V2Client, "session_remove", side_effect=sb.V2Error("http", 404, "gone")), \
                mock.patch.object(sb.V2Client, "prompt", side_effect=sb.V2Error("exit", None, "refused")):
            with self.assertRaises(sb.LaunchError) as raised:
                self.launch_hl(name="gone")
        self.assertIn("was already gone", str(raised.exception))
        self.assertIn("its record was removed", str(raised.exception))
        self.world.v2.remove_fails = True
        with mock.patch.object(sb.V2Client, "interrupt", side_effect=sb.V2Error("exit", None, "no")), \
                mock.patch.object(sb.V2Client, "prompt", side_effect=sb.V2Error("exit", None, "refused")):
            with self.assertRaises(sb.LaunchError) as raised:
                self.launch_hl(name="stuck")
        self.assertIn("may still be running", str(raised.exception))
        self.world.v2.remove_fails = False
        with mock.patch.object(sb, "agent_lock", side_effect=sb.ImpactStateBusy("busy")), self.assertRaises(sb.LaunchError) as raised:
            self.launch_hl(name="locked")
        self.assertIn("is running", str(raised.exception))
        self.launch_hl()
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        os.environ["HERDR_PANE_ID"] = self.world.panes["boss"]
        with mock.patch.object(self.ap, "remove_record", side_effect=OSError("read-only")):
            code, out, err = self.run_cli("retire", "hw")
        self.assertEqual(code, 0, err)
        self.assertIn("its headless record could NOT be removed (read-only): the name stays taken until it is", out)
        self.assertIn("hw", sb.read_retired(self.world.state), "the retirement is written anyway")
        code, out, err = self.run_cli("retire", "hw")   # this one frees the record
        self.assertEqual(code, 0, err)
        self.assertIsNone(self.ap.load_record(self.world.state, "hw"))
        code, out, err = self.run_cli("retire", "hw")   # retiring again: the worker is no longer seen, so it is refused and the first retirement is untouched
        self.assertEqual(code, 1)
        self.assertIn("session", sb.read_retired(self.world.state)["hw"].get("headless", {}))
        with mock.patch.object(self.ap, "save_record", side_effect=OSError("read-only")):
            code, out, err = self.run_cli("retire", "--undo", "hw")
        self.assertEqual(code, 1)
        self.assertIn("its headless record could NOT be restored (read-only)", err)
        self.assertIn("the retirement stays", err)
        self.assertIn("hw", sb.read_retired(self.world.state), "a failed restore changed nothing: the undo can be tried again")
        self.assertIsNone(self.ap.load_record(self.world.state, "hw"))
        real_lock = sb.agent_lock

        def busy_for_hw(state, name, *a, **k):
            if name == "hw":   # a launch of this name is in its locked step
                raise sb.ImpactStateBusy("busy")
            return real_lock(state, name, *a, **k)

        with mock.patch.object(sb, "agent_lock", busy_for_hw):
            code, out, err = self.run_cli("retire", "--undo", "hw")
        self.assertEqual(code, 1)
        self.assertIn("is running, so its old headless record was NOT restored", err)
        self.assertIsNone(self.ap.load_record(self.world.state, "hw"), "nothing was written while the launch held the name")
        code, out, err = self.run_cli("retire", "--undo", "hw")
        self.assertEqual(code, 0, err)
        self.assertIn("its headless record was restored", out)
        code, out, err = self.run_cli("launch", "viacli", "--agent", "coder", "--dir", str(self.home), "--headless")
        self.assertEqual(code, 0, err)
        self.assertIn("acts as the OpenCode service environment's own gh account (it has no repo)", err)

    def test_a_session_the_service_does_not_show_under_the_name_removes_the_record_and_two_launches_of_one_name_cannot_both_pass(self):
        real_get = sb.V2Client.session_get
        with mock.patch.object(sb.V2Client, "session_get", lambda self_, sid: dict(real_get(self_, sid), metadata={"fleet": {"name": "someone-else"}})):
            with self.assertRaises(sb.LaunchError) as raised:
                self.launch_hl(name="mismatch")
        self.assertIn("does not show the new session as mismatch", str(raised.exception))
        self.assertIn("its record was removed", str(raised.exception))
        self.assertIn("was deleted", str(raised.exception))
        self.assertIsNone(self.ap.load_record(self.world.state, "mismatch"))
        with sb.agent_lock(self.world.state, "busy", seconds=1):          # another launch of this name is in its locked step
            with mock.patch.object(sb, "AGENT_LOCK_SECONDS", 0.2), self.assertRaises(sb.LaunchError) as raised:
                inner = sb.agent_lock(self.world.state, "busy", seconds=0.2)
                with mock.patch.object(sb, "agent_lock", lambda state, name: inner):
                    self.launch_hl(name="busy")
        self.assertIn("another launch or reattach of busy is running", str(raised.exception))
        self.assertIsNone(self.ap.load_record(self.world.state, "busy"))

    def watch_cli(self, name="hw", *extra):
        os.environ["HERDR_WORKSPACE_ID"] = "w1"
        os.environ["HERDR_PANE_ID"] = self.world.panes["boss"]                      # the worker's own boss may watch it
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        return self.run_cli("watch", name, *extra)

    def test_watch_opens_one_terminal_on_the_existing_session_and_closing_it_leaves_the_worker_as_it_was(self):
        sid = self.headless()
        record_before = (Path(self.world.state) / "headless" / "hw.json").read_bytes()
        sessions, messages = set(self.world.v2.sessions), len(self.world.v2.sessions[sid]["messages"])
        panes = set(self.world.herdr.panes)
        code, out, err = self.watch_cli()
        self.assertEqual(code, 0, err)
        done = json.loads(out)
        self.assertEqual((done["name"], done["session"]), ("hw", sid))
        self.assertEqual(set(self.world.herdr.panes) - panes, {done["pane"]}, "exactly one terminal opened")
        self.assertEqual(set(self.world.v2.sessions), sessions, "no second session")
        self.assertEqual(len(self.world.v2.sessions[sid]["messages"]), messages, "no prompt was sent")
        self.assertEqual(self.discover().agents["hw"].pane, done["pane"], "the terminal now shows the worker")
        self.assertTrue([e for e in self.world.audit() if e["event"] == "headless.watched" and e["subject"] == "hw"])
        self.world.herdr.panes.pop(done["pane"])                                    # the person closes the terminal
        after = self.discover().agents["hw"]
        self.assertEqual((after.headless, after.session_id), (True, sid), "the worker is a headless worker again, on the same session")
        self.assertEqual(set(self.world.v2.sessions), sessions)
        self.assertEqual((Path(self.world.state) / "headless" / "hw.json").read_bytes(), record_before, "the record is untouched")
        self.assertFalse([m for m in self.world.v2.sessions[sid]["messages"] if m.get("type") == "user" and "abort" in str(m).lower()])

    def test_watch_refuses_a_worker_with_a_terminal_an_unknown_name_and_a_retired_worker_and_opens_nothing(self):
        self.headless()
        self.world.add_agent("termworker", fleet={"role": "coder", "reports_to": "boss"})
        panes = dict(self.world.herdr.panes)
        code, out, err = self.watch_cli("termworker")
        self.assertEqual(code, 1)
        self.assertIn("already has a terminal (pane %s)" % self.world.panes["termworker"], err)
        code, out, err = self.watch_cli("nobody")
        self.assertEqual(code, 1)
        self.assertIn("nobody", err)
        self.watch_cli("nobody")                                                    # sets the caller's environment for the retire below
        self.assertEqual(self.run_cli("retire", "hw")[0], 0)
        code, out, err = self.watch_cli("hw")
        self.assertEqual(code, 1)
        self.assertIn("retired", err)
        self.assertEqual(self.world.herdr.panes, panes, "no terminal was opened")
        self.assertEqual(len([e for e in self.world.audit() if e["event"] == "headless.watch_refused"]), 3, "the terminal and the unknown name (twice) are audited; the retired one is said without a record")

    def test_watch_is_refused_for_a_caller_who_is_not_the_boss_and_while_another_watch_holds_the_lock(self):
        self.headless()
        self.world.add_agent("other", fleet={"role": "coder", "reports_to": "boss"})
        panes = dict(self.world.herdr.panes)
        self.watch_cli("hw")                                                         # sets the environment; then the caller is a peer, not the boss
        os.environ["HERDR_PANE_ID"] = self.world.panes["other"]
        self.world.herdr.panes.clear(); self.world.herdr.panes.update(panes)
        code, out, err = self.run_cli("watch", "hw")
        self.assertEqual(code, 1)
        self.assertIn("may not reattach hw", err)
        self.assertEqual(self.world.herdr.panes, panes, "no terminal was opened")
        os.environ["HERDR_PANE_ID"] = self.world.panes["boss"]
        with sb.agent_lock(self.world.state, "hw", seconds=1), mock.patch.object(sb, "AGENT_LOCK_SECONDS", 0.2):
            inner = sb.agent_lock(self.world.state, "hw", seconds=0.2)
            with mock.patch.object(sb, "agent_lock", lambda state, name: inner):
                code, out, err = self.run_cli("watch", "hw")
        self.assertEqual(code, 1)
        self.assertIn("another watch or reattach of hw is running", err)

    def test_watch_without_a_workspace_or_with_a_terminal_that_cannot_open_fails_with_the_reason_and_leaves_the_worker_untouched(self):
        sid = self.headless()
        record_before = (Path(self.world.state) / "headless" / "hw.json").read_bytes()
        os.environ.pop("HERDR_WORKSPACE_ID", None)
        os.environ["HERDR_PANE_ID"] = self.world.panes["boss"]
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        code, out, err = self.run_cli("watch", "hw")
        self.assertEqual(code, 1)
        self.assertIn("--workspace", err)
        with mock.patch.object(sb.HerdrClient, "open_tab_running", side_effect=sb.HerdrError("exit", "no room")):
            code, out, err = self.watch_cli()
        self.assertEqual(code, 1)
        self.assertIn("no room", err)
        self.assertEqual((Path(self.world.state) / "headless" / "hw.json").read_bytes(), record_before)
        self.assertTrue(self.discover().agents["hw"].headless)
        self.assertFalse([e for e in self.world.audit() if e["event"] == "headless.watched"])

    def test_the_service_url_is_read_from_a_private_service_file_and_never_includes_the_password(self):
        service = self.home / "service" / "service.json"
        service.parent.mkdir(mode=0o700)
        service.write_text(json.dumps({"url": "http://127.0.0.1:49374", "password": "s3cret-value", "pid": os.getpid()}))
        service.chmod(0o600)
        http = sb.V2Http(service, 5)
        self.assertEqual(http.base_url(), "http://127.0.0.1:49374")
        self.assertNotIn("s3cret", http.base_url())
        service.chmod(0o644)
        self.assertIsNone(sb.V2Http(service, 5).base_url(), "a service file others can read is not trusted: no url")
        self.assertIsNone(sb.V2Http(self.home / "nowhere.json", 5).base_url())

    def test_the_headless_service_url_is_recorded_when_the_service_file_is_readable_and_never_a_password(self):
        with mock.patch.object(sb.V2Client, "service_url", lambda self_: "http://127.0.0.1:49374"):
            self.launch_hl()
        record = self.ap.load_record(self.world.state, "hw")
        self.assertEqual(record["url"], "http://127.0.0.1:49374")
        self.assertNotIn("password", json.dumps(record))
        self.assertIsNone(sb.V2Client(FAKE_OPENCODE, {}, self.world.v2, 5).service_url(), "no HTTP transport: no url, and the record says none")

    def test_remove_record_deletes_it_once_and_says_so(self):
        sid = self.headless()
        path = Path(self.world.state) / "headless" / "hw.json"
        self.assertTrue(path.exists())
        self.assertTrue(self.ap.remove_record(self.world.state, "hw"))
        self.assertFalse(path.exists())
        self.assertFalse(self.ap.remove_record(self.world.state, "hw"))
        self.assertFalse(self.ap.remove_record(self.world.state, "../x"))


class TestNoMultiplexer(Base):
    """#1072: `no_multiplexer` on: discovery reads the records only. A multiplexer that RAISES on any call proves none is made."""

    class Raising:
        def __init__(self):
            self.calls = []
        def __getattr__(self, name):
            if name.startswith("__"):
                raise AttributeError(name)
            def call(*args, **kwargs):
                self.calls.append(name)
                raise sb.HerdrError("no multiplexer here: %s" % name)
            return call

    def setUp(self):
        super().setUp()
        self.world = World(self, agents=("boss",))
        self.ap = sb.load_agent_presence()
        self.engine = self.world.new_engine("cli")
        self.url = "http://127.0.0.1:49374"
        self.headless = lambda: TestHeadlessPresence.headless(self)
        self.discover = lambda: TestHeadlessPresence.discover(self)
        self.sid = self.headless()
        self.fake = self.Raising()
        self.engine.herdr = self.fake

    def test_s2_the_switch_on_never_calls_agent_list_and_leaves_no_problem_and_the_agents_input_whole(self):
        self.engine.config = dict(self.engine.config, no_multiplexer=True)
        found = self.discover()
        self.assertEqual(self.fake.calls.count("agent_list"), 0)
        self.assertEqual([p for p in found.problems if "herdr unreachable" in p], [])
        self.assertEqual(found.problems, [])
        self.assertTrue(sb.whole(self.engine, "agents")[0])
        self.assertIn("hw", found.agents)

    def test_s3_pane_less_agents_get_no_badge_and_no_pane_call_and_no_error(self):
        self.engine.config = dict(self.engine.config, no_multiplexer=True)
        found = self.discover()
        report = {"badges": [], "errors": []}
        self.engine.render_badges(found, set(), report)
        self.assertEqual(self.fake.calls, [])
        self.assertEqual((report["badges"], report["errors"]), ([], []))

    def test_s2_a_whole_pass_with_the_switch_on_makes_no_multiplexer_call(self):
        self.engine.config = dict(self.engine.config, no_multiplexer=True)
        self.engine.audit = self.engine.audit
        self.engine.run_pass()
        self.assertEqual(self.fake.calls, [])
        self.assertEqual(self.engine.discovery.problems, [])

    def test_u1_the_switch_off_still_reports_herdr_unreachable_and_the_input_not_whole(self):
        self.assertFalse(self.engine.config["no_multiplexer"])
        found = self.discover()
        self.assertEqual(self.fake.calls, ["agent_list"])
        self.assertTrue(any(p.startswith("herdr unreachable: ") for p in found.problems))
        self.assertFalse(sb.whole(self.engine, "agents")[0])

    def test_the_key_must_be_a_boolean(self):
        with self.assertRaises(sb.ConfigError):
            sb.validate_config({"no_multiplexer": "yes"})

    def _owed_toast(self):
        found = self.discover()
        return found, mock.patch.object(sb.Switchboard, "toast_candidates", lambda *a: [("hw", "blocked", "hw is blocked", "waiting")])

    def test_s3_a_toast_owed_to_a_pane_less_agent_makes_no_multiplexer_call_and_no_failure_with_the_switch_on(self):
        self.engine.config = dict(self.engine.config, no_multiplexer=True)
        found, patch = self._owed_toast()
        report = {"toasts": [], "errors": []}
        with patch:
            self.engine.render_toast(found, {}, 0, report)
        self.assertEqual((self.fake.calls, report["toasts"], report["errors"]), ([], [], []))

    def test_s3_every_pane_call_site_is_guarded_or_unreachable_with_the_switch_on(self):
        """One row per pane-assuming path: badge and toast (guarded by the switch), check_program and observe (only fed by herdr entries, which the switch
        never lists), reread (no pane -> a stated refusal before any call), the pane sweep (skips an agent with no pane), close and release (need a listed pane)."""
        self.engine.config = dict(self.engine.config, no_multiplexer=True)
        found = self.discover()
        obs = found.agents["hw"]
        self.assertFalse(obs.pane)
        self.assertEqual(found.entries, [])
        self.engine.render_badges(found, set(), {"badges": [], "errors": []})
        self.assertEqual(self.fake.calls, [])
        obs.pane = "p1"   # an agent WITH a pane while the switch is on (a stale record): still no badge write, no toast
        report = {"badges": [], "errors": [], "toasts": []}
        self.engine.render_badges(found, set(), report)
        self.assertEqual((self.fake.calls, report["badges"], report["errors"]), ([], [], []))
        with mock.patch.object(sb.Switchboard, "toast_candidates", lambda *a: [("hw", "blocked", "t", "b")]):
            self.engine.render_toast(found, {}, 0, report)
        self.assertEqual((self.fake.calls, report["toasts"]), ([], []))

    def test_u1_the_switch_off_renders_badges_and_toasts_through_the_multiplexer_as_before(self):
        found = self.discover()
        found.agents["hw"].pane = "p1"
        report = {"badges": [], "errors": [], "toasts": []}
        with mock.patch.object(sb.Switchboard, "unread_count", lambda *a: 3):
            self.engine.render_badges(found, set(), report)
        self.assertTrue([c for c in self.fake.calls if c != "agent_list"], "the badge path reached the multiplexer with the switch off")
        self.fake.calls.clear()
        with mock.patch.object(sb.Switchboard, "toast_candidates", lambda *a: [("hw", "blocked", "t", "b")]):
            try:
                self.engine.render_toast(found, {}, 0, report)
            except sb.HerdrError:
                pass   # the double refuses the call; the call is what is counted
        self.assertEqual(self.fake.calls, ["notification_show"])

    # -- #1072 R-TEST-4: each mutant removes ONE guard from the REAL function (its source, with the guard's condition replaced), never wraps the double

    GUARD = '(getattr(self, "config", None) or {}).get("no_multiplexer") is True'

    @staticmethod
    def without_guard(owner, name, old, new="False"):
        """The REAL function `owner.name`, recompiled from its own source with the one guard condition `old` replaced by `new`."""
        source = textwrap.dedent(inspect.getsource(getattr(owner, name)))
        assert source.count(old) == 1, "the guard moved: %s.%s" % (owner.__name__, name)
        scratch = {}
        exec(compile(source.replace(old, new), "<mutant %s>" % name, "exec"), vars(sb), scratch)
        return scratch[name]

    def test_each_guard_removed_from_the_real_function_fails_the_test_that_names_it(self):
        engine_guard = self.GUARD
        rows = (
            ("discovery switch", sb.Switchboard, "_discover", engine_guard, "test_s2_the_switch_on_never_calls_agent_list_and_leaves_no_problem_and_the_agents_input_whole"),
            ("badge guard", sb.Switchboard, "render_badges", engine_guard, "test_s3_every_pane_call_site_is_guarded_or_unreachable_with_the_switch_on"),
            ("toast guard", sb.Switchboard, "render_toast", engine_guard, "test_s3_a_toast_owed_to_a_pane_less_agent_makes_no_multiplexer_call_and_no_failure_with_the_switch_on"),
        )
        for label, owner, name, old, named in rows:
            with self.subTest(mutant=label):
                self.setUp()   # a fresh world for each: the real function first, then the mutant
                getattr(self, named)()   # the real function: the named test holds
                self.setUp()
                with mock.patch.object(owner, name, self.without_guard(owner, name, old)):
                    with self.assertRaises((AssertionError, sb.HerdrError), msg="the %s removed from the real function passed %s" % (label, named)):
                        getattr(self, named)()

    def test_the_discovery_switch_always_on_fails_the_u1_test_that_names_it(self):
        """U1: the guard that holds whatever the switch says (the switch off behaves as on) fails the switch-off test."""
        self.test_u1_the_switch_off_still_reports_herdr_unreachable_and_the_input_not_whole()
        self.setUp()
        with mock.patch.object(sb.Switchboard, "_discover", self.without_guard(sb.Switchboard, "_discover", self.GUARD, "True")):
            with self.assertRaises(AssertionError):
                self.test_u1_the_switch_off_still_reports_herdr_unreachable_and_the_input_not_whole()


class TestAgentDefinitions(unittest.TestCase):
    def test_there_are_eight_role_files(self):
        self.assertEqual(sorted(role_of(p) for p in AGENT_FILES),
                         sorted(["coder", "orchestrator", "chief-of-staff", "cos-subagent"] * 2))

    def test_each_has_a_short_maxims_block_with_its_roles_phrases(self):
        for path in AGENT_FILES:
            with self.subTest(file=str(path.relative_to(REPO))):
                block = maxims_block(path.read_text())
                self.assertTrue(block, "no ## Maxims block")
                role = role_of(path)
                for phrase in SHARED_MAXIMS:
                    # `Say it failed` lives in CODING_STANDARDS.md (R-CODE-1); the coder keeps a pointer, not the text. Chesterton's fence and cut the root stay in EVERY definition: Copilot coders and other installs load no global AGENTS.md
                    if role == "coder" and phrase in HYGIENE_MAXIMS:
                        self.assertNotIn(phrase, block)
                    else:
                        self.assertIn(phrase, block)
                self.assertEqual("CODING_STANDARDS.md" in block, role == "coder")
                self.assertEqual("Trust, but verify" in block, role not in WORKER_ROLES)
                for phrase in COS_ONLY_MAXIMS:
                    self.assertEqual(phrase in block, role == "chief-of-staff", phrase)

    # the one maxim the two chief-of-staff copies word under different names today (reported on PR #2107, not edited here)
    DIVERGENT_COS_MAXIMS = ("**The last message stands alone.**", "**A news message stands alone.**")

    def maxim_name_problems(self, copies):
        """copies: {file label: text}. Per role, every copy carries the same `- **Name.**` maxim lines; returns messages naming the file that misses one."""
        by_role = {}
        for label, text in copies.items():
            role = "orchestrator" if label.startswith("cloud/") else role_of(REPO / label)
            names = set(re.findall(r"^- (\*\*[^*\n]+\.\*\*)", maxims_block(text), re.M)) - set(self.DIVERGENT_COS_MAXIMS)
            by_role.setdefault(role, {})[label] = names
        problems = []
        for role, group in by_role.items():
            union = set().union(*group.values())
            for label, names in sorted(group.items()):
                if union - names:
                    problems.append("%s misses %s" % (label, sorted(union - names)))
        return problems

    def test_every_definition_and_cloud_copy_carries_the_same_maxim_lines_per_role(self):
        labels = [str(p.relative_to(REPO)) for p in AGENT_FILES] + ["cloud/worker/agents/orchestrator.md", "cloud/worker/tests/golden/orchestrator.md"]
        self.assertTrue(labels)
        copies = {label: (REPO / label).read_text() for label in labels}
        self.assertEqual(self.maxim_name_problems(copies), [])
        planted = dict(copies)
        victim = "cloud/worker/tests/golden/orchestrator.md"
        planted[victim] = planted[victim].replace("- **Festina lente.**", "- Festina lente.", 1)
        problems = self.maxim_name_problems(planted)
        self.assertEqual(len(problems), 1)
        self.assertIn(victim, problems[0])

    def test_the_maxims_come_before_the_rest_of_the_body(self):
        for path in AGENT_FILES:
            with self.subTest(file=path.name):
                headings = re.findall(r"^## (.*)$", path.read_text(), re.M)
                self.assertEqual(headings[0], "Maxims")

    def test_chief_of_staff_and_orchestrator_carry_the_rubric(self):
        for path in AGENT_FILES:
            text = path.read_text()
            with self.subTest(file=path.name):
                for phrase in RUBRIC:
                    self.assertEqual(phrase in text, role_of(path) not in WORKER_ROLES, phrase)

    def test_each_explains_a_switchboard_message_and_forbids_typing_into_a_pane(self):
        for path in AGENT_FILES:
            text = path.read_text()
            with self.subTest(file=path.name):
                self.assertIn("[switchboard]", text)
                self.assertIn("fleet-switchboard send", text)
                self.assertRegex(text, r"never by typing")
        for path in AGENT_FILES:
            if role_of(path) == "chief-of-staff":
                self.assertIn("Done when", path.read_text())

    def test_every_role_is_told_its_github_comments_are_signed_for_it_so_plain_gh_is_fine(self):
        """Agents share the user's GitHub account; an unsigned comment comes back to its author as a wake. The
        harness's gh shim signs, so nothing depends on an agent remembering a special command."""
        for path in AGENT_FILES:
            with self.subTest(file=path.name):
                text = " ".join(path.read_text().split())
                self.assertIn("Your comments on GitHub are signed for you", text)
                self.assertIn("use plain `gh`", text)
                self.assertNotIn("not `gh issue comment`", text)
        skill = " ".join((REPO / "skills" / "fleet-charter" / "SKILL.md").read_text().split())
        self.assertIn("Use plain `gh` for what you say on GitHub", skill)

    def test_a_switchboard_wake_is_never_told_to_run_heartbeat_ack(self):
        """The trial found the Chief of Staff running `heartbeat-ack` after a [switchboard] wake, against a
        state directory that does not exist there. Only a `Heartbeat` message may send an agent to it."""
        for path in AGENT_FILES:
            if role_of(path) not in ("chief-of-staff", "orchestrator"):
                continue
            text = path.read_text()
            section = " ".join(text.split("## Wake protocol", 1)[1].split("\n## ", 1)[0].split())
            with self.subTest(file=path.name):
                self.assertIn("[switchboard]", section)
                self.assertIn("does not apply to you", section)
                self.assertIn("starting `Heartbeat`", section)
                self.assertNotIn("heartbeat-ack --pane", text, "no unconditional ack command in the role file")
                self.assertNotIn("You run under the heartbeat service", text)

    def test_the_role_files_keep_their_frontmatter_and_placeholders(self):
        for path in AGENT_FILES:
            text = path.read_text()
            with self.subTest(file=path.name):
                self.assertTrue(text.startswith("---\n"))
                if role_of(path) in ("chief-of-staff", "cos-subagent") and path.parent.name == "opencode":
                    self.assertNotRegex(text.split("\n---\n")[0], r"(?m)^name:")  # v2: a named agent loses its `permissions:` list
                else:
                    self.assertRegex(text.split("\n---\n")[0], r"(?m)^name: %s$" % role_of(path))
                self.assertRegex(text, r"(?m)^model: __(PROVIDER__/__MODEL_ID|MODEL_ID)__$")

    def test_the_coder_and_the_orchestrator_say_never_poll_github_in_a_shell_loop_and_name_pr_state(self):
        sentence = "Never poll GitHub in a shell loop; wait with `fleet-switchboard remind` and read with `fleet-switchboard pr-state <owner/repo#N>`."
        found = [p for p in AGENT_FILES if role_of(p) in ("coder", "orchestrator")]
        self.assertTrue(found, "coder and orchestrator definitions are found")
        for path in found:
            with self.subTest(file=path.name):
                self.assertEqual(path.read_text().count(sentence), 1)

    def test_the_role_files_do_not_grow(self):
        for path in AGENT_FILES:
            text = path.read_text()
            if role_of(path) in ("chief-of-staff", "cos-subagent") and path.parent.name == "opencode":
                text = text.split("\n---\n", 1)[1]  # the permissions list is configuration, not prompt: only the body counts
            role = role_of(path)
            with self.subTest(file=path.name):
                self.assertLessEqual(len(text.splitlines()), ROLE_LINE_LIMITS[role])
                self.assertLessEqual(len(text.encode("utf-8")), ROLE_BYTE_LIMITS[role])

    def test_the_skills_carry_the_ask_level(self):
        charter = (REPO / "skills" / "fleet-charter" / "SKILL.md").read_text()
        for phrase in ("## Intent", "Done when:", "ask", "work item", "never widen"):
            self.assertIn(phrase, charter, phrase)
        coordination = (REPO / "skills" / "fleet-coordination" / "SKILL.md").read_text()
        for phrase in ("ASK:", "fleet-switchboard intent"):
            self.assertIn(phrase, coordination, phrase)


class TestPR8Source(unittest.TestCase):
    def test_the_foreground_section_is_one_clearly_marked_block(self):
        source = switchboard_source()
        self.assertEqual(source.count("\n# PR 8: foreground and background"), 1)

    def test_the_engine_still_never_types(self):
        self.assertEqual(herdr_typing_violations(switchboard_source()), [])

    @staticmethod
    def names_defined_twice(text):
        """[(name, first line, second line)] for each top-level name a def, a class or an assignment defines a second time. A `del name` is not a definition (the daemon deletes its builder once built)."""
        seen, twice = {}, []
        for node in ast.parse(text).body:
            names = [node.name] if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else [
                t.id for t in (node.targets if isinstance(node, ast.Assign) else []) if isinstance(t, ast.Name)]
            for each in names:
                if each in seen:
                    twice.append((each, seen[each], node.lineno))
                seen[each] = node.lineno
        return twice
    def test_no_top_level_name_is_defined_twice_in_the_big_files(self):
        for name in ("fleet-switchboard", "test-switchboard", "fleet-scenario", "proof-switchboard"):
            self.assertEqual(self.names_defined_twice(daemon_text(BIN / name)), [], name)


class TestStoppedNews(PR4Base):
    def make_world(self, mode="on", **kwargs):
        config = {"jev": {"replay": write_report_replay(self.home, STOPPED_NEWS_RULES)},
                  "report_triage": {"stopped_news": mode}}
        world = World(self, agents=(), config=config)
        world.add_agent("cos", fleet={"role": "chief-of-staff"})
        world.add_agent("coder", fleet={"role": "coder", "reports_to": "cos", "issue": 2})
        return world

    def stopped_twice(self, reply, outcome=None):
        """A worker stops, is nudged, and stops again with `reply`: the second stop is a worker.stopped."""
        self.world.v2.start_turn(self.coder, "fleet task", fleet=True)
        self.world.v2.sessions[self.coder]["messages"][-1]["text"] = "OWED-ME first"
        self.world.tick(1)
        self.world.engine.run_pass()      # the nudge
        self.world.tick(2)
        self.world.v2.sessions[self.coder]["messages"][-1]["text"] = reply
        if outcome:
            self.world.v2.sessions[self.coder]["outcome"] = outcome

    def passes(self, seconds=100):
        self.world.tick(seconds)
        return self.world.engine.run_pass()

    def told(self):
        return [k for a in self.world.admissions("cos") for k in a["keys"] if k.startswith("worker.stopped:")]

    def events(self):
        return [e for e in self.world.audit() if e["event"] == "stopped.news"]

    def test_a_clearly_no_news_stop_alone_is_dropped_and_audited_with_its_cost(self):
        self.stopped_twice("NEWS-NO nothing changed")
        self.passes()
        self.passes()
        self.assertEqual(self.told(), [])
        (event,) = self.events()
        detail = event["detail"]
        self.assertEqual((detail["outcome"], detail["mode"], detail["worker"]), ("dropped", "on", "coder"))
        self.assertEqual(detail["answer"], {"stopped_news": 0.02})
        self.assertEqual(detail["question"]["ids"], ["stopped_news"])
        self.assertIn("NEWS-NO", detail["question"]["state"]["last_reply"])
        for field in ("latency_ms", "model", "usage", "threshold", "reason"):
            self.assertIn(field, detail)

    def test_doubt_or_news_wakes_and_each_note_is_judged_once(self):
        for reply in ("NEWS-YES merged it", "NEWS-MID maybe"):
            with self.subTest(reply=reply):
                self.tearDown()
                self.setUp()
                self.stopped_twice(reply)
                self.passes()
                self.passes()
                self.assertEqual(len(self.told()), 1)
                (event,) = self.events()
                self.assertEqual(event["detail"]["outcome"], "wakes")

    def test_every_failure_wakes(self):
        self.stopped_twice("NEWS-DOWN")  # the model is unreachable
        self.passes()
        self.assertEqual(len(self.told()), 1)
        self.assertEqual(self.events()[0]["detail"]["outcome"], "wakes")
        self.assertIn("unavailable", self.events()[0]["detail"]["reason"])

    def test_no_decision_model_and_a_stop_with_no_judging_info_wake(self):
        self.world.engine.config["jev"] = None
        self.stopped_twice("NEWS-NO nothing changed")
        self.passes()
        self.assertEqual(len(self.told()), 1)
        self.assertIn("no decision model", self.events()[0]["detail"]["reason"])
        fact = sb.Fact("worker.stopped:x:1", "cos", "worker.stopped", "x stopped", 1, sender="x")
        self.assertEqual(sb.judge_stopped_news(self.world.engine, fact)[0], False)

    def test_a_worker_that_did_not_end_cleanly_is_never_dropped_and_costs_no_call(self):
        self.stopped_twice("NEWS-NO nothing changed", outcome="failed")
        self.passes()
        self.assertEqual(len(self.told()), 1)
        (event,) = self.events()
        self.assertIn("did not end cleanly", event["detail"]["reason"])
        self.assertIsNone(event["detail"]["answer"])

    def test_only_a_stop_that_would_wake_alone_is_judged(self):
        self.stopped_twice("NEWS-NO nothing changed")
        self.world.fact("cos", "lab:news", "a real fact")
        self.passes()
        self.assertEqual(len(self.told()), 1)  # carried with the real fact: not alone, not judged
        self.assertEqual(self.events(), [])

    def test_an_orchestrators_boss_keeps_its_wakes(self):
        self.world.v2.sessions[self.world.sessions["cos"]]["metadata"]["fleet"]["role"] = "orchestrator"
        self.stopped_twice("NEWS-NO nothing changed")
        self.passes()
        self.assertEqual(len(self.told()), 1)
        self.assertEqual(self.events(), [])

    def test_shadow_judges_and_audits_but_drops_nothing(self):
        self.tearDown()
        self.world = self.make_world("shadow")
        self.coder = self.world.sessions["coder"]
        self.stopped_twice("NEWS-NO nothing changed")
        self.passes()
        self.assertEqual(len(self.told()), 1)
        self.assertEqual(self.events()[0]["detail"]["outcome"], "would_drop")

    def test_a_filter_that_raises_anything_still_delivers_every_fact_and_is_audited_once(self):
        for error in (RuntimeError("boom"), KeyError("k"), TypeError("t")):
            with self.subTest(error=type(error).__name__):
                self.tearDown()
                self.setUp()
                self.stopped_twice("NEWS-NO nothing changed")

                def broken(*args, **kwargs):
                    raise error
                with mock.patch.object(sb, "filter_stopped_news", broken):
                    self.passes()
                    self.passes()
                self.assertEqual(len(self.told()), 1)
                errors = [e for e in self.world.audit() if e["event"] == "stopped_news.error"]
                self.assertEqual(len(errors), 1)
                self.assertIn(type(error).__name__, errors[0]["detail"]["reason"])

    def test_off_is_the_default_and_judges_nothing(self):
        self.assertEqual(sb.REPORT_TRIAGE_DEFAULTS["stopped_news"], "off")
        self.tearDown()
        self.world = self.make_world("off")
        self.coder = self.world.sessions["coder"]
        self.stopped_twice("NEWS-NO nothing changed")
        self.passes()
        self.assertEqual(len(self.told()), 1)
        self.assertEqual(self.events(), [])

    def test_the_settings_are_validated_and_status_counts_the_last_hour(self):
        for bad in ({"stopped_news": "yes"}, {"news_threshold": 0}, {"news_threshold": 1}):
            with self.assertRaises(sb.ConfigError):
                sb.validate_config({"opencode": FAKE_OPENCODE, "report_triage": bad})
        self.stopped_twice("NEWS-NO nothing changed")
        self.passes()
        counts = sb.stopped_news_summary(self.world.state, time.time())
        self.assertEqual(counts, {"judged": 1, "dropped": 1, "would_drop": 0})
        self.assertIsNone(sb.stopped_news_summary(self.world.state, time.time() + 7200))
