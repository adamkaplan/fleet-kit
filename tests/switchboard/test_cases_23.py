"""Test classes moved out of bin/test-switchboard (text unchanged): cases_23."""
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
from support.wire_fakes import EPOCH, _record_keys, fact
from support.baseline_adapters import baseline_assign_ids
from support.fake_hubs import FakeTriageHub, tri_issue
from support.import_fakes import load_judge_eval
from support.installs_and_keys import DECISIONS_PLUGIN
from support.orders_and_adapters import baseline_golden
from support.panel_harnesses import CAPTAIN_ROW_HARNESS, LAYOUT_HARNESS, LINK_HARNESS, NOTICE_HARNESS, ORDER_PANEL_HARNESS, STYLED_UNIT_HARNESS
from support.policy_and_import import FORBIDDEN_IN_PUBLIC_TEXT, NODE
from support.scenario_and_delivery import VIEW_HARNESS
from support.orders_and_adapters import BoundedOut
from support.orders_and_adapters import BoundedList
from support.herdr_world import StandInPids
from support.orders_and_adapters import report
from support.wire_fakes import SimClock
from support.process_and_ci import EXEC_CHILD
from support.service_and_merge import V2TransportBase
from support.service_and_merge import feed_line
from support.helper_fakes2 import StubHub
from support.import_fakes import ALERT_BAD_SHAPES
from support.installs_and_keys import FakeDaemons
from support.policy_and_doc_tables import CRED_CRITERIA, CRED_DOC_PATH, CRED_TOKEN_PATTERNS, IMPACT_TABLE, cred_doc_sections
from support.process_and_ci import USE_COMMANDS, ci_run
from support.scenario_and_delivery import DECISIONS_HARNESS
from support.scenario_roles import FAKE_GH
from support.service_and_merge import FakeMergedGh
from support.source_scans import load_check_public_names


from support.bodies_and_comments import converted_body
from support.core import FakeRunner
from support.fake_jev import FakeJev, noul_answers
from support.import_fakes import fake_import_problems
from support.panel_harnesses import HARNESS_CASES
from support.policy_and_doc_tables import CUTOVER_DOC, POLICY_CASES
from support.policy_and_import import FLEET_HOOKS, HARNESS
from support.process_and_ci import SHELL_HOOK_CASES, _alive, parse_plugin_manifest
from support.wire_fakes import SES
from support.bodies_and_comments import sb_form_arg_names, sb_form_args
from support.import_fakes import _fixture_path
from support.loader import _load, sc
from support.offline_fakes import OfflineRun, run_scenario
from support.policy_and_doc_tables import PR4_CATALOG, derived_forms, measured_table
from support.scenario_and_delivery import DELIVERY_FIXTURE, IDLE_CASES, _clock_at, delivery_fixture
from support.scenario_roles import format_scenario_report
from support.wire_fakes import FORBIDDEN_HERDR, FakeHTTP, FakeV2, herdr_typing_violations


class TestHerdrClient(Base):
    def client(self, stdout='{"result": {"agents": [], "agent": {}, "shown": true, "reason": "shown", '
                            '"process_info": {"foreground_processes": []}}}'):
        runner = FakeRunner(default=(0, stdout, ""))
        return sb.HerdrClient("/opt/herdr", runner), runner

    def test_argv_for_every_method(self):
        cases = [
            (lambda c: c.agent_list(), ["agent", "list"]),
            (lambda c: c.agent_get("w1:p2"), ["agent", "get", "w1:p2"]),
            # herdr 0.9.3: the pane id is the first positional argument, not --pane.
            (lambda c: c.pane_report_metadata_token("w1:p2", "unread", 3),
             ["pane", "report-metadata", "w1:p2", "--source", "fleet-switchboard", "--token", "unread=3"]),
            (lambda c: c.pane_report_metadata_token("w1:p2", "unread", 4, ttl_ms=60000),
             ["pane", "report-metadata", "w1:p2", "--source", "fleet-switchboard", "--token", "unread=4",
              "--ttl-ms", "60000"]),
            (lambda c: c.pane_clear_token("w1:p2", "unread"),
             ["pane", "report-metadata", "w1:p2", "--source", "fleet-switchboard", "--clear-token", "unread"]),
            # The title is positional, not --title.
            (lambda c: c.notification_show("Held", "coder is blocked"),
             ["notification", "show", "Held", "--body", "coder is blocked"]),
            (lambda c: c.notification_show("Held"), ["notification", "show", "Held"]),
            (lambda c: c.pane_process_info("w1:p2"), ["pane", "process-info", "--pane", "w1:p2"]),
            (lambda c: c.pane_close("w1:p2"), ["pane", "close", "w1:p2"]),
        ]
        for call, tail in cases:
            client, runner = self.client()
            call(client)
            with self.subTest(tail=tail):
                self.assertEqual(runner.argv, ["/opt/herdr"] + tail)
                self.assertEqual(runner.kwargs["stdin"], subprocess.DEVNULL)

    def test_S19_the_cli_call_carries_the_kept_socket_and_the_service_env_stays_clean(self):
        client, runner = self.client()
        with mock.patch.dict(os.environ, {sb.KEPT_SOCKET_ENV: "/x/custom.sock"}):
            os.environ.pop("HERDR_SOCKET_PATH", None)
            client.agent_list()
            service = sb.daemon_environment(dict(os.environ))
        self.assertEqual(runner.kwargs["env"]["HERDR_SOCKET_PATH"], "/x/custom.sock")
        self.assertEqual([n for n in service if n.startswith("HERDR_")], [])

    def test_the_strict_fake_refuses_the_old_argv_shapes(self):
        world = World(self, agents=("platform",))
        pane = world.panes["platform"]
        for argv in (["pane", "report-metadata", "--pane", pane, "--source", "x", "--token", "unread=1"],
                     ["notification", "show", "--title", "t", "--body", "b"],
                     ["pane", "report-metadata", pane, "--token", "unread=1"]):
            with self.subTest(argv=argv):
                self.assertEqual(world.herdr([FAKE_HERDR] + argv).returncode, 2)
        self.assertEqual(world.herdr.panes[pane]["tokens"], {})
        self.assertEqual(world.herdr.toasts, [])

    def test_token_and_toast_inputs_are_checked_before_herdr_is_asked(self):
        client, runner = self.client()
        for bad in (lambda: client.pane_report_metadata_token("w1:p1", "bad name", 1),
                    lambda: client.pane_report_metadata_token("w1:p1", "unread", "x" * 81),
                    lambda: client.pane_report_metadata_token("w1:p1", "unread", ""),
                    lambda: client.pane_clear_token("w1:p1", "no/slash")):
            with self.assertRaises(ValueError):
                bad()
        self.assertEqual(runner.calls, [])
        client.notification_show("t" * 200, "b" * 500)
        self.assertEqual((len(runner.argv[3]), len(runner.argv[5])), (80, 240))

    def test_a_toast_reply_says_whether_it_was_shown_and_why_not(self):
        for reason, shown in (("shown", True), ("rate_limited", False), ("no_foreground_client", False),
                              ("disabled", False), ("busy", False)):
            client, _ = self.client('{"result": {"type": "notification_show", "shown": %s, "reason": "%s"}}'
                                    % ("true" if shown else "false", reason))
            with self.subTest(reason=reason):
                self.assertEqual(client.notification_show("t"), {"shown": shown, "reason": reason})
        client, _ = self.client('{"result": {}}')
        with self.assertRaises(sb.HerdrError):
            client.notification_show("t")

    def test_replies_are_unwrapped_and_checked(self):
        client, _ = self.client('{"result": {"agents": [{"pane_id": "w1:p2"}]}}')
        self.assertEqual(client.agent_list(), [{"pane_id": "w1:p2"}])
        client, _ = self.client('{"result": {"agent": {"agent_status": "idle"}}}')
        self.assertEqual(client.agent_get("w1:p2"), {"agent_status": "idle"})
        client, _ = self.client('{"result": {"process_info": {"foreground_processes": [{"cmdline": "x y"}]}}}')
        self.assertEqual(client.pane_process_info("w1:p2"), [{"cmdline": "x y"}])
        client, _ = self.client('{"result": {}}')
        for call in (client.agent_list, lambda: client.pane_process_info("w1:p2")):
            with self.assertRaises(sb.HerdrError) as caught:
                call()
            self.assertEqual(caught.exception.reason, "bad_shape")

    def test_failures_map_to_one_error_type(self):
        for answer, reason in (((1, "", "no server\n"), "exit"), ((0, "nope", ""), "bad_json"),
                               (subprocess.TimeoutExpired(["herdr"], 15), "timeout"),
                               (FileNotFoundError(2, "No such file"), "unavailable")):
            with self.subTest(reason=reason):
                client = sb.HerdrClient("/opt/herdr", FakeRunner(default=answer))
                with self.assertRaises(sb.HerdrError) as caught:
                    client.agent_list()
                self.assertEqual(caught.exception.reason, reason)

    def test_it_can_only_read_badge_toast_open_a_program_and_close_its_own_pane(self):
        public = sorted(name for name, _ in inspect.getmembers(sb.HerdrClient, inspect.isfunction)
                        if not name.startswith("_"))
        self.assertEqual(public, ["agent_get", "agent_list", "notification_show", "open_tab_running",
                                  "pane_clear_token", "pane_close", "pane_get", "pane_list", "pane_process_info", "pane_read_visible",
                                  "pane_report_metadata_token", "tab_close", "tab_get", "tab_list", "workspace_create", "workspace_list"])  # PR 16; #973: tab_list is the one-time bell migration's read

    def test_a_workspace_is_listed_and_created_focused_with_the_one_focus_flag(self):
        body = '{"result": {"workspaces": [{"workspace_id": "w1", "label": "A"}], "workspace": {"workspace_id": "w2"}, ' \
               '"root_pane": {"pane_id": "w2:p1"}}}'
        client, runner = self.client(body)
        self.assertEqual(client.workspace_list(), [{"workspace_id": "w1", "label": "A"}])
        self.assertEqual(client.workspace_create("/work", "Chief of Staff"), {"workspace_id": "w2", "root_pane": "w2:p1"})
        self.assertEqual([argv for argv, _ in runner.calls],
                         [["/opt/herdr", "workspace", "list"],
                          ["/opt/herdr", "workspace", "create", "--cwd", "/work", "--label", "Chief of Staff", "--focus"]])

    def test_the_socket_admits_one_method_and_sends_no_focus_key(self):
        sent = []

        def socket_call(path, method, params, timeout):
            sent.append((path, method, params))
            return {"result": {"layout": {"tab_id": "w1:t2", "root": {"pane_id": "w1:p3"}}}}

        client = sb.HerdrClient("/opt/herdr", FakeRunner(), socket_call=socket_call, socket_path="/s/herdr.sock")
        self.assertEqual(client.open_tab_running("w1", "coder", "/work", ["/bin/oc", "-s", "ses_1"], {"A": "b"}),
                         {"tab_id": "w1:t2", "pane_id": "w1:p3"})
        path, method, params = sent[0]
        self.assertEqual((path, method), ("/s/herdr.sock", "layout.apply"))
        self.assertEqual(params, {"workspace_id": "w1", "tab_label": "coder", "root": {
            "type": "pane", "label": "coder", "cwd": "/work", "command": ["/bin/oc", "-s", "ses_1"],
            "env": {"A": "b", "FLEET_SWITCHBOARD_OWN_GH": ""}}})   # the marker for the switchboard's own gh calls never reaches an agent's pane
        self.assertNotIn("focus", json.dumps(params).lower())
        client.open_tab_running("w1", "coder", "/work", ["/bin/oc"], {"FLEET_SWITCHBOARD_OWN_GH": "1", "A": "b"})
        self.assertEqual(sent[1][2]["root"]["env"], {"A": "b", "FLEET_SWITCHBOARD_OWN_GH": ""}, "an inherited marker is overridden, not passed on")
        with self.assertRaises(ValueError):
            client._socket("pane.send_text", {})
        self.assertEqual(len(sent), 2)   # the two layout.apply calls above; the refused method sent nothing

    def test_a_socket_error_or_odd_reply_is_a_herdr_error(self):
        for reply in ({"error": {"code": "workspace_not_found"}}, {"result": {}}, {"result": {"layout": {}}}):
            client = sb.HerdrClient("/opt/herdr", FakeRunner(), socket_call=lambda *a, r=reply: r)
            with self.subTest(reply=reply), self.assertRaises(sb.HerdrError):
                client.open_tab_running("w1", "c", "/w", ["/x"], {})

    def test_the_real_socket_call_speaks_one_json_line_each_way(self):
        short = Path(tempfile.mkdtemp(prefix="sbs", dir="/tmp")); self.addCleanup(shutil.rmtree, short, True); path = str(short / "s.sock")   # a short home: an AF_UNIX path caps near 104 bytes
        server = sb.socket.socket(sb.socket.AF_UNIX, sb.socket.SOCK_STREAM)
        server.bind(path)
        server.listen(1)
        seen = []

        def serve():
            conn, _ = server.accept()
            seen.append(conn.recv(65536))
            conn.sendall(b'{"id":"x","result":{"ok":true}}\n')
            conn.close()

        thread = threading.Thread(target=serve)
        thread.start()
        try:
            reply = sb.unix_socket_call(path, "layout.apply", {"a": 1}, 5)
        finally:
            thread.join(5)
            server.close()
        self.assertEqual(reply, {"id": "x", "result": {"ok": True}})
        self.assertEqual(json.loads(seen[0]), {"id": "fleet-switchboard:layout.apply", "method": "layout.apply",
                                               "params": {"a": 1}})
        self.assertTrue(seen[0].endswith(b"\n"))
        with self.assertRaises(sb.HerdrError) as caught:
            sb.unix_socket_call(str(short / "nobody.sock"), "layout.apply", {}, 1)
        self.assertEqual(caught.exception.reason, "unavailable")

    def test_the_socket_path_follows_herdr(self):
        self.assertEqual(sb.herdr_socket_path({"HERDR_SOCKET_PATH": "/x/h.sock"}), "/x/h.sock")
        self.assertEqual(sb.herdr_socket_path({"XDG_CONFIG_HOME": "/cfg"}), "/cfg/herdr/herdr.sock")

    def test_no_call_it_makes_types_or_moves_focus(self):
        client, runner = self.client()
        client.agent_list()
        client.agent_get("w1:p2")
        client.pane_report_metadata_token("w1:p2", "unread", 1, ttl_ms=5)
        client.pane_clear_token("w1:p2", "unread")
        client.notification_show("t", "b")
        client.pane_process_info("w1:p2")
        client.pane_close("w1:p2")
        for argv, _ in runner.calls:
            subcommands = argv[1:3]
            for word in FORBIDDEN_HERDR:
                self.assertNotIn(word, subcommands, argv)
            self.assertFalse(any("focus" in part and not part.startswith("--no-") for part in argv), argv)

    def test_source_never_names_a_typing_or_focus_command(self):
        self.assertEqual(herdr_typing_violations(switchboard_source()), [])

    def test_the_source_scan_catches_a_planted_violation(self):
        # A gate never seen failing is decoration.
        planted = switchboard_source().replace(
            "    def notification_show(self, title, body=None):",
            "    def wake(self, pane, text):\n        return self._call(\"agent\", \"prompt\", pane, text)\n\n"
            "    def notification_show(self, title, body=None):")
        self.assertNotEqual(planted, switchboard_source())
        self.assertTrue(herdr_typing_violations(planted))
        for snippet in ('x = ["pane", "send-text", p]', 'x = ("pane", "run", p)', 'x = ["tab", "focus"]',
                        'x = "pane.send_text"', 'x = "agent.prompt"', 'y = {"focus": True}',
                        'x = ["workspace", "focus", w]', 'x = ["tab", "create", "--focus"]'):
            with self.subTest(snippet=snippet):
                self.assertTrue(herdr_typing_violations(snippet))
        self.assertEqual(herdr_typing_violations('x = ["tab", "create", "--no-focus"]'), [])
        # PR 16: the one `--focus` lives in HerdrClient.workspace_create and nowhere else
        self.assertEqual(herdr_typing_violations("def workspace_create(self):\n    return self._call('x', '--focus')\n"), [])
        self.assertEqual(herdr_typing_violations('x = "layout.apply"; y = "run.lock"'), [])


class TestDeliver(Base):
    def setUp(self):
        super().setUp()
        self.world = World(self, agents=("platform", "coder"))

    def pass_(self):
        return self.world.engine.run_pass()

    def test_a_ripe_batch_becomes_one_wake_with_keys_and_audit_around_it(self):
        self.world.fact("platform", "lab.fact:1", "First")
        self.world.tick(30)
        self.world.fact("platform", "lab.fact:2", "Second")
        self.assertEqual(self.pass_()["waiting"], ["platform"])
        self.world.tick(60)
        report = self.pass_()
        self.assertEqual([s["keys"] for s in report["sent"]], [["lab.fact:2", "lab.fact:1"]])
        (admitted,) = self.world.admissions("platform")
        sid = self.world.sessions["platform"]
        self.assertEqual((admitted["resume"], admitted["delivery"]), (True, "queue"))
        self.assertEqual(admitted["id"], sb.derive_message_id(sid, ["lab.fact:1", "lab.fact:2"]))
        self.assertEqual(admitted["from"], "switchboard")
        self.assertRegex(admitted["text"].splitlines()[0], r"^\[switchboard\] 2 for platform \(sent \d\d:\d\dZ(-\d\d:\d\dZ)?, delivered \d\d:\d\dZ\): Second")
        intent, result = [e for e in self.world.audit() if e["event"] == "v2.synthetic"]
        self.assertEqual((intent["phase"], result["phase"], result["ok"]), ("intent", "result", True))
        self.assertEqual(intent["detail"]["message_id"], admitted["id"])
        (write,) = self.world.v2.writes
        events = self.world.audit()
        intent_at = next(i for i, e in enumerate(events) if e["event"] == "v2.synthetic" and e["phase"] == "intent")
        self.assertEqual(write["audit_lines"], intent_at + 1)  # the intent was on disk first: the write saw every line up to and including it, whatever other lines the pass adds after
        self.world.tick(5)
        self.assertEqual(self.pass_()["sent"], [])  # delivered keys are never sent again

    def test_engaged_means_a_note_that_starts_no_turn(self):
        self.world.you("platform")
        self.world.fact("platform", "lab.fact:1")
        self.world.tick(90)
        before = len(self.world.model_calls("platform"))
        self.pass_()
        (admitted,) = self.world.admissions("platform")
        self.assertEqual((admitted["resume"], admitted["delivery"]), (False, "steer"))
        self.assertEqual(len(self.world.model_calls("platform")), before)
        self.world.tick(5)
        self.assertEqual(self.pass_()["sent"], [])  # waiting in the inbox counts as delivered

    def test_steer_not_queue_makes_wakes_steer(self):
        os.environ[sb.FAULT_ENV] = "steer-not-queue"
        self.world.fact("platform", "lab.fact:1")
        self.world.tick(90)
        self.pass_()
        (admitted,) = self.world.admissions("platform")
        self.assertEqual((admitted["resume"], admitted["delivery"]), (True, "steer"))

    def test_the_recheck_sends_nothing_when_the_agent_changed(self):
        self.world.fact("platform", "lab.fact:1")
        self.world.tick(90)
        engine = self.world.engine
        plan = engine.plan("platform", engine.collect_facts()[0], engine.discover(self.world.clock.now()),
                           self.world.clock.now())
        self.assertEqual(plan.action, "wake")
        self.world.herdr.panes[self.world.panes["platform"]]["status"] = "blocked"
        outcome = engine.deliver(plan)
        self.assertEqual((outcome["sent"], outcome["action"]), (False, "hold"))
        self.assertEqual(self.world.admissions("platform"), [])
        (recheck,) = [e for e in self.world.audit() if e["event"] == "recheck"]
        self.assertEqual((recheck["detail"]["was"], recheck["detail"]["now"]), ("wake", "hold"))
        os.environ[sb.FAULT_ENV] = "no-recheck"
        self.assertTrue(engine.deliver(plan)["sent"])

    def test_the_recheck_follows_a_pane_that_now_shows_another_session(self):
        self.world.fact("platform", "lab.fact:1")
        self.world.tick(90)
        engine = self.world.engine
        plan = engine.plan("platform", engine.collect_facts()[0], engine.discover(self.world.clock.now()),
                           self.world.clock.now())
        self.world.herdr.panes[self.world.panes["platform"]]["session"] = self.world.sessions["coder"]
        self.world.herdr.panes[self.world.panes["platform"]]["program"] = "%s -s %s" % (FAKE_OPENCODE, self.world.sessions["coder"])   # #1066: the process runs it too
        outcome = engine.deliver(plan)
        self.assertFalse(outcome["sent"])
        self.assertIn("no longer shows", outcome["reason"])

    def test_holds_are_audited_once_per_reason_and_send_nothing(self):
        self.world.herdr.panes[self.world.panes["platform"]]["status"] = "blocked"
        self.world.fact("platform", "lab.fact:1")
        self.world.tick(90)
        for _ in range(3):
            report = self.pass_()
            self.world.tick(5)
        self.assertEqual(report["held"][0]["recipient"], "platform")
        self.assertEqual(len([e for e in self.world.audit() if e["event"] == "hold"]), 1)
        self.assertEqual(self.world.v2.writes, [])
        self.world.fact("ghost", "lab.fact:2")
        self.world.tick(90)
        held = {h["recipient"]: h["reason"] for h in self.pass_()["held"]}
        self.assertIn("not found", held["ghost"])

    def test_v2_down_holds_everything(self):
        self.world.fact("platform", "lab.fact:1")
        self.world.tick(90)
        self.world.v2.down = True
        report = self.pass_()
        self.assertIn("v2 unreachable", report["held"][0]["reason"])

    def test_the_same_keys_always_derive_the_same_id(self):
        os.environ[sb.FAULT_ENV] = "no-dedupe"
        self.world.fact("platform", "lab.fact:1")
        self.world.tick(90)
        first = self.pass_()["sent"][0]["message_id"]
        self.world.tick(5)
        second = self.pass_()["sent"][0]["message_id"]
        self.assertEqual(first, second)
        self.assertEqual(len(self.world.admissions("platform")), 1)

    def test_crash_after_send_leaves_an_intent_and_the_next_pass_sends_nothing(self):
        self.world.fact("platform", "lab.fact:1")
        self.world.tick(90)
        os.environ[sb.FAULT_ENV] = "crash-after-send"
        with self.assertRaises(sb.SimulatedCrash):
            self.pass_()
        events = [(e["event"], e.get("phase")) for e in self.world.audit()]
        self.assertEqual(events, [("v2.synthetic", "intent")])
        os.environ[sb.FAULT_ENV] = ""
        self.world.engine = self.world.new_engine()
        self.world.tick(5)
        self.assertEqual(self.pass_()["sent"], [])
        self.assertEqual(len(self.world.admissions("platform")), 1)

    def test_one_agents_failure_never_stops_the_others(self):
        self.world.fact("platform", "lab.fact:1")
        self.world.fact("coder", "lab.fact:2")
        self.world.tick(90)
        real = self.world.v2.op_session_synthetic

        def flaky(params, body):
            if params["sessionID"] == self.world.sessions["coder"]:
                raise FakeHTTP(500, "InternalError", "boom")
            return real(params, body)

        self.world.v2.op_session_synthetic = flaky
        report = self.pass_()
        self.assertEqual([s["recipient"] for s in report["sent"]], ["platform"])
        self.assertEqual([e["subject"] for e in report["errors"]], ["coder"])
        failed = [e for e in self.world.audit() if e["event"] == "v2.synthetic" and e["subject"] == "coder"]
        self.assertEqual([(e["phase"], e.get("ok")) for e in failed], [("intent", None), ("result", False)])
        self.assertTrue(any(e["event"] == "error" and e["subject"] == "coder" for e in self.world.audit()))

    def test_a_failing_source_is_audited_and_the_rest_still_run(self):
        def broken():
            raise RuntimeError("source down")
        engine = self.world.engine
        engine.sources.insert(0, broken)
        self.world.fact("platform", "lab.fact:1")
        self.world.tick(90)
        self.assertEqual(len(engine.run_pass()["sent"]), 1)
        self.assertTrue(any(e["event"] == "source.error" for e in self.world.audit()))

    def test_overflow_goes_in_the_next_message(self):
        for n in range(30):
            self.world.fact("platform", "lab.fact:%02d" % n, "z" * 400)
        self.world.tick(90)
        first = self.pass_()["sent"][0]
        self.assertGreater(first["left"], 0)
        self.world.tick(5)
        second = self.pass_()["sent"][0]
        self.assertTrue(set(first["keys"]).isdisjoint(second["keys"]))

    def test_a_read_only_engine_refuses_to_write(self):
        self.world.fact("platform", "lab.fact:1")
        self.world.tick(90)
        engine = self.world.new_engine(writable=False)
        plan = engine.plan("platform", engine.collect_facts()[0], engine.discover(self.world.clock.now()),
                           self.world.clock.now())
        with self.assertRaises(RuntimeError):
            engine.deliver(plan)
        self.assertEqual(self.world.v2.writes, [])


class TestPr3Scenarios(Base):
    """D1 and L1 fail when the thing they guard fails, not only when the control says so."""

    def play(self, name):
        return OfflineRun(self, sc.load(sc.DEFAULT_DIR / name), "run").run()

    def results(self, run):
        return {r["label"]: r["ok"] for r in run.evaluate()}

    def test_d1_the_engine_types_nothing_and_the_draft_survives(self):
        run = self.play("d1-draft.json")
        self.assertEqual(self.results(run), {"draft-intact": True, "delivered": True})
        self.assertEqual(run.world.herdr.typing_attempts, [])
        self.assertEqual(run.implicit(), [])
        self.assertEqual(run.world.herdr.input_box[run.world.panes["platform"]], "also check the retry path")
        self.assertTrue([m for m in run.world.v2.sessions[run.world.sessions["platform"]]["messages"]
                         if m["type"] == "synthetic"])

    def test_d1_an_engine_that_typed_would_be_caught_twice(self):
        run = self.play("d1-draft.json")
        run.world.herdr([FAKE_HERDR, "agent", "prompt", run.world.panes["platform"], "wake"])  # refused, recorded
        self.assertTrue(any("asked to type" in p for p in run.implicit()))
        run.world.herdr.allow_typing = True  # and what typing does to the box and the transcript
        run.world.herdr([FAKE_HERDR, "agent", "prompt", run.world.panes["platform"], "wake"])
        self.assertFalse(self.results(run)["draft-intact"])

    def test_d1_the_baseline_types_with_agent_prompt_and_the_draft_is_sent(self):
        d1 = sc.load(sc.DEFAULT_DIR / "d1-draft.json")
        baseline = OfflineRun(self, d1, "control", baseline="fleet-heartbeat").run()
        typed = [argv for argv in baseline.world.herdr.calls if argv[1:3] == ["agent", "prompt"]]
        self.assertEqual(len(typed), 1)
        text = typed[0][-1]
        self.assertTrue(text.startswith("[heartbeat] "))
        self.assertEqual(self.results(baseline)["draft-intact"], False)
        messages = baseline.world.v2.sessions[baseline.world.sessions["platform"]]["messages"]
        self.assertTrue(any(m["type"] == "user" and "also check the retry path" in m["text"] for m in messages))

    def test_l1_launch_oracles_pass_on_a_launch(self):
        run = self.play("l1-launch.json")
        self.assertEqual(self.results(run), {"fleet-metadata": True, "runs-v2": True,
                                             "brief-as-fleet-prompt": True, "nothing-typed": True})
        self.assertEqual(run.implicit(), [])
        self.assertNotIn("platform", run.launched)
        self.assertIn("coder", run.launched)

    def test_l1_each_oracle_fails_when_its_fact_is_false(self):
        for what, damage, label in (
                ("a shell instead of the program", lambda w, p: w.herdr.panes[p].update(program="-zsh"), "runs-v2"),
                ("another version on the pane", lambda w, p: w.herdr.panes[p].update(
                    program="/opt/other/opencode -s " + w.herdr.panes[p]["session"]), "runs-v2"),
                ("the pane was not opened by argv", lambda w, p: w.herdr.panes[p].pop("argv"), "nothing-typed"),
                ("something was typed", lambda w, p: w.herdr.typing_attempts.append(["pane", "send-text"]),
                 "nothing-typed"),
                ("the wrong session", lambda w, p: w.herdr.panes[p].update(session="ses_fake000001"), "runs-v2"),
                ("the wrong metadata", lambda w, p: w.v2.sessions[w.herdr.panes[p]["session"]]["metadata"]["fleet"]
                 .update(role="orchestrator"), "fleet-metadata")):
            with self.subTest(what=what):
                run = self.play("l1-launch.json")
                pane = run.world.panes["coder"]
                damage(run.world, pane)
                self.assertFalse(self.results(run)[label])

    def test_a_launch_that_fails_verification_fails_the_scenario_play(self):
        l1 = sc.load(sc.DEFAULT_DIR / "l1-launch.json")
        run = OfflineRun(self, l1, "bad")
        run.world.herdr.launch_mode = "shell"
        with self.assertRaises(sb.LaunchError):
            run.run()

    def test_a_scenario_names_only_known_baselines(self):
        d1 = sc.load(sc.DEFAULT_DIR / "d1-draft.json")
        d1["control"]["baseline"] = "something-else"
        self.assertTrue(any("control.baseline" in e for e in sc.validate(d1)))


class TestOneVocabulary(unittest.TestCase):
    """Both runners speak bin/fleet-scenario's vocabulary and nothing else."""

    def test_each_runner_plays_only_known_kinds(self):
        lab = _load("t_proof_switchboard", BIN / "proof-switchboard")
        self.assertLessEqual(set(lab.RUN_ACTIONS), set(sc.ACTIONS))
        self.assertLessEqual(set(lab.RUN_EXPECTATIONS), set(sc.EXPECTATIONS))
        for that in lab.RUN_EXPECTATIONS:
            self.assertTrue(callable(getattr(lab.ScenarioRun, "check_" + that, None)), that)
        offline = {name[len("oracle_"):] for name in dir(OfflineRun) if name.startswith("oracle_")}
        self.assertLessEqual(offline, set(sc.EXPECTATIONS))
        self.assertEqual(set(lab.SYNTHETIC_DEFAULTS), {"synthetic", "note", "wake"})

    def test_every_kind_has_a_field_table_and_actors(self):
        self.assertEqual(set(sc.ACTIONS), set(sc.STEP_ACTORS))
        for table in (sc.STEP_FIELDS, sc.EXPECT_FIELDS):
            for kind, fields in table.items():
                for field, (required, check) in fields.items():
                    with self.subTest(kind=kind, field=field):
                        self.assertIsInstance(required, bool)
                        self.assertIn(check, sc._CHECK_TEXT)


class TestMeasuredDelivery(Base):
    """#1345: the answers measured on a real OpenCode v2 (tests/switchboard/fixtures/delivery_measure.json, the table of docs/switchboard.md) are the source. A fake v2 built from them reproduces each row, the
    daemon's wake to an idle agent is checked against them, and every set (forms, cases, rows) is derived from the table, never listed by hand."""

    def setUp(self):
        super().setUp()
        self.fixture = delivery_fixture()
        self.world = World(self, agents=("platform",))
        self.client = sb.V2Client(FAKE_OPENCODE, {}, self.world.v2, 5)

    # -- the fake replays each row
    def replay(self, table, case, form):
        """Put a fresh session of the fake (built from `table`) in `case`, deliver one message in `form` through the daemon's client, and say whether it reached the model: (reached, turn started at once)."""
        v2 = self.world.v2
        v2.measured = table
        sid = v2.create_session({"fleet": {"name": "m-%s-%s" % (case, form), "role": "coder"}})
        if case == "working":
            v2.start_turn(sid, "task", fleet=True, lasts=60, steps=3)
            self.world.tick(5)
        else:
            v2.start_turn(sid, "setup", fleet=False)
            self.world.tick(1)
            if case == "idle_after_provider_error":
                v2.sessions[sid]["outcome"] = "failed"
        key = "measure:%s:%s" % (case, form)
        meta = {"fleet": {"keys": [key], "from": "switchboard"}}
        delivery, resume = sb_form_args(form)
        before = len(v2.model_calls)
        if form == "prompt":
            self.client.prompt(sid, "text", meta)
        else:
            self.client.synthetic(sid, "text", meta, resume, delivery, sb.derive_message_id(sid, [key]))
        at_once = any(c["session"] == sid and key in [k for i in c["inputs"] for k in i["keys"]] for c in v2.model_calls[before:])
        self.world.tick(120)   # a working session reaches the model at its next step or after its last reply
        reached = any(c["session"] == sid and key in [k for i in c["inputs"] for k in i["keys"]] for c in v2.model_calls[before:])
        return reached, at_once

    def mismatches(self, table):
        """The rows the fake built from `table` does not reproduce (an idle row: a turn started at once; a working row: the message reached the model)."""
        wrong = []
        for row in self.fixture["rows"]:
            reached, at_once = self.replay(table, row["case"], row["form"])
            seen = reached if row["case"] == "working" else at_once
            if seen != row["turn_started"]:
                wrong.append((row["case"], row["form"]))
        return wrong

    def test_the_fake_reproduces_every_measured_row(self):
        self.assertEqual(self.mismatches(measured_table(self.fixture)), [])

    def test_the_fake_has_an_idle_session_that_ignores_a_queued_item_and_one_that_starts_a_turn_from_it(self):
        table = measured_table(self.fixture)
        for case in IDLE_CASES:
            self.assertEqual(self.replay(table, case, "queue"), (False, False), case)        # ignores a queued item (no resume): it waits in the inbox
            self.assertEqual(self.replay(table, case, "queue_resume"), (True, True), case)   # starts a turn from it

    def test_mutant_the_fake_ignoring_a_form_is_caught_for_every_row(self):
        """Each row of the table, flipped alone: a fake that ignores a form that starts a turn (or starts one for a form that does not) fails the replay at exactly that row."""
        table = measured_table(self.fixture)
        for key, answer in sorted(table.items()):
            with self.subTest(key=key):
                self.assertEqual(self.mismatches(measured_table(self.fixture, {key: not answer})), [key])

    def test_mutant_a_fake_that_starts_a_turn_from_every_item_is_caught(self):
        every = {key: True for key in measured_table(self.fixture)}
        self.assertNotEqual(self.mismatches(every), [])
        none = {key: False for key in measured_table(self.fixture)}
        self.assertNotEqual(self.mismatches(none), [])

    # -- the daemon's wake to an idle session
    def idle_wake(self, case, rewrite=None):
        """A wake to the one agent, idle in `case`, through the real pass. Returns (the form the daemon admitted it in, whether a turn started from it, how often the safety net ran)."""
        v2 = self.world.v2
        v2.measured = measured_table(self.fixture)
        sid = self.world.sessions["platform"]
        v2.start_turn(sid, "task", fleet=True)   # a turn of the fleet's own (nobody typed): the session is idle after it and not engaged, so the plan is a wake
        self.world.tick(1)
        if case == "idle_after_provider_error":
            v2.sessions[sid]["outcome"] = "failed"
        self.world.fact("platform", "lab.fact:1")
        self.world.tick(90)   # not engaged any more: the plan is a wake
        net = []
        real_net = sb.undelivered_wake_tick
        spy = lambda engine, discovery: (net.append(1), real_net(engine, discovery))[1]
        before = len(v2.model_calls)
        patches = [mock.patch.object(sb, "undelivered_wake_tick", spy)]
        if rewrite is not None:
            real = sb.V2Client.synthetic
            patches.append(mock.patch.object(sb.V2Client, "synthetic", lambda client, session, text, meta, resume, delivery, mid, description=None: real(
                client, session, text, meta, *rewrite(resume, delivery), mid, description)))
        with contextlib.ExitStack() as stack:
            for patcher in patches:
                stack.enter_context(patcher)
            self.world.engine.run_pass()
        (admitted,) = self.world.admissions("platform")
        used = FakeV2.form_of(admitted["delivery"], admitted["resume"])
        started = any(c["phase"] == "turn_start" and admitted["id"] in [i["id"] for i in c["inputs"]] for c in v2.model_calls[before:])
        return used, started, len(net)

    def check_wake(self, case, rewrite=None):
        """The rule: the wake to an idle session goes in a form the table says starts a turn in that case, and a turn did start, with the net called once."""
        used, started, net = self.idle_wake(case, rewrite)
        table = measured_table(self.fixture)
        self.assertTrue(table[(case, used)], "%s: the wake went as %s, which the table says starts no turn" % (case, used))
        self.assertTrue(started, "%s: no turn started from the wake (%s)" % (case, used))
        self.assertEqual(net, 1)
        return used

    def test_the_daemon_wakes_an_idle_session_in_a_form_that_starts_a_turn_in_each_idle_case(self):
        used = {}
        for case in IDLE_CASES:
            self.setUp()   # a fresh world for each case
            used[case] = self.check_wake(case)
        self.assertEqual(len(used), 2)   # both idle cases have a named delivery
        self.assertEqual(set(used.values()), {"queue_resume"})   # what the daemon sends today: queue with resume, and the table says it starts a turn in both

    def test_mutant_the_wrong_delivery_for_an_idle_agent_is_caught_for_every_form_that_starts_no_turn(self):
        """Derived from the table: every form that starts no turn on an idle session, sent for the wake instead, fails the rule."""
        table = measured_table(self.fixture)
        wrong = sorted({form for (case, form), started in table.items() if case in IDLE_CASES and not started})
        self.assertEqual(wrong, ["queue", "steer"])
        for form in wrong:
            for case in IDLE_CASES:
                with self.subTest(form=form, case=case):
                    self.setUp()
                    delivery, resume = sb_form_args(form)
                    with self.assertRaises(AssertionError):
                        self.check_wake(case, lambda r, d, delivery=delivery, resume=resume: (resume, delivery))

    # -- completeness
    def test_the_table_is_complete_over_the_delivery_forms_and_cases(self):
        forms = derived_forms()
        self.assertEqual(sorted(self.fixture["forms"]), sorted(forms))
        self.assertEqual(sorted(sb_form_arg_names()), sorted(forms))
        cases = sorted({row["case"] for row in self.fixture["rows"]})
        self.assertEqual(sorted(self.fixture["cases"]), cases)
        self.assertEqual(sorted((r["case"], r["form"]) for r in self.fixture["rows"]), sorted((c, f) for c in cases for f in forms))   # exactly one row per case and form
        self.assertEqual(len(self.fixture["rows"]), len(cases) * len(forms))
        for row in self.fixture["rows"]:
            self.assertIsInstance(row["turn_started"], bool)
            self.assertEqual(isinstance(row["ms"], int) and row["ms"] >= 0, row["turn_started"], row)   # a time in ms exactly when a turn started
        self.assertTrue(self.fixture["v2_version"])
        self.assertEqual(self.fixture["sessions"]["left"], 0)
        self.assertEqual(self.fixture["sessions"]["created"], self.fixture["sessions"]["removed"])

    def test_the_replay_covers_every_derived_form(self):
        """Not a hand list: the forms the replay drove are collected from the replay itself."""
        driven = set()
        real = self.replay
        def spy(table, case, form):
            driven.add((case, form))
            return real(table, case, form)
        self.replay = spy
        self.assertEqual(self.mismatches(measured_table(self.fixture)), [])
        self.assertEqual(driven, {(c, f) for c in self.fixture["cases"] for f in derived_forms()})

    def test_the_fixture_holds_no_secret_and_no_session_id(self):
        text = DELIVERY_FIXTURE.read_text()
        self.assertEqual(re.findall(r"ses_[A-Za-z0-9]{10,}", text), [])
        self.assertEqual(re.findall(r"(?i)token|secret|password|bearer|api[_-]?key", text), [])

    # -- the measurement helper (the live run is opt-in: it needs the Mac's opencode and takes a few minutes)
    def test_the_helper_removes_its_session_through_the_service_even_when_a_cell_fails(self):
        helper = importlib.import_module("support.delivery_measure")
        removed, created = [], []
        class Client:
            def session_create(client, agent, title, directory, metadata):
                created.append(title)
                return {"id": "ses_throwaway"}
            def prompt(client, *a, **k):
                raise RuntimeError("the service went away")
            def session_remove(client, sid):
                removed.append(sid)
        run = helper.Measurement.__new__(helper.Measurement)
        run.client, run.sb, run.created, run.removed, run.nonce, run.agent, run.workdir, run.wait = Client(), sb, [], [], "abcd1234", None, REPO, 1
        with self.assertRaises(RuntimeError):
            run.cell(1, "idle_after_normal_turn", "queue")
        self.assertEqual(removed, ["ses_throwaway"])
        self.assertTrue(all(title.startswith(helper.TITLE_PREFIX) for title in created))   # named so it is never mistaken for a fleet agent

    @unittest.skipUnless(os.access(os.environ.get("FLEET_KIT_LIVE_DELIVERY_MEASURE", ""), os.X_OK), "live: set FLEET_KIT_LIVE_DELIVERY_MEASURE to the path of an opencode v2 binary (it runs in a throwaway profile)")
    def test_live_the_measurement_runs_in_a_throwaway_profile_and_leaves_nothing(self):
        helper = importlib.import_module("support.delivery_measure")
        with mock.patch.dict(os.environ, {sb.ALLOW_REAL_V2_ENV: "1"}):   # this one test means to run the real binary, inside the helper's own throwaway profile; restored after
            result = helper.measure(os.environ["FLEET_KIT_LIVE_DELIVERY_MEASURE"])
        self.assertEqual(result["problems"], [])
        self.assertEqual(len(result["rows"]), len(helper.CASES) * len(helper.FORMS))
        self.assertEqual(result["sessions_left"], 0)
        self.assertEqual(result["sessions_created"], result["sessions_removed"])

    # -- the docs
    DOC_ROW = re.compile(r"^\| `(?P<case>[a-z_]+)` \| `(?P<form>[a-z_]+)` \| (?P<started>yes|no) \| (?P<ms>[0-9]+|-) \|$")

    def test_the_table_in_the_docs_equals_the_fixture(self):
        text = (REPO / "docs" / "switchboard.md").read_text()
        section = text[text.index("### Which delivery starts a turn (#1345)"):]
        section = section[:section.index("\n### ", 10)]
        rows = [m.groupdict() for m in map(self.DOC_ROW.match, section.splitlines()) if m]
        docs = [(r["case"], r["form"], r["started"] == "yes", None if r["ms"] == "-" else int(r["ms"])) for r in rows]
        fixture = [(r["case"], r["form"], r["turn_started"], r["ms"]) for r in self.fixture["rows"]]
        self.assertEqual(docs, fixture)
        self.assertIn(self.fixture["v2_version"], section)   # the measured version is named

    def test_the_docs_say_the_completeness_test_is_derived_from_the_table_and_name_the_mutants(self):
        text = (REPO / "docs" / "switchboard.md").read_text()
        section = text[text.index("### Which delivery starts a turn (#1345)"):]
        section = section[:section.index("\n### ", 10)]
        for word in ("completeness", "mutant", "derives the forms", "ended-turn state"):
            self.assertIn(word, section)


class TestGithubScenarios(Base):
    def test_the_catalog_has_g1_to_g3_and_the_spike(self):
        found = {s["id"]: s for s in map(sc.load, sc.scenario_files(sc.DEFAULT_DIR))}
        for sid in ("G1", "G2", "G3"):
            self.assertIn("offline", found[sid]["tiers"])
            self.assertEqual(found[sid]["since_pr"], 5)
            self.assertEqual(found[sid]["control"]["fault"], "no-dedupe")
        self.assertIn("spike", found["SG1"]["tags"])
        self.assertNotIn("offline", found["SG1"]["tiers"])

    def test_the_vocabulary_has_the_github_kinds(self):
        for do in ("kill-forwarder", "occupy-hook"):
            self.assertEqual(sc.STEP_ACTORS[do], ("world",))
        self.assertEqual(sorted(sc.STEP_FIELDS["comment"]), ["body", "from", "id", "issue", "repo"])
        self.assertEqual(sc.WATCH_STATES, sb.WATCH_STATES)

    def test_a_scenario_that_loses_its_forwarder_without_catch_up_loses_the_comment(self):
        g2 = sc.load(sc.DEFAULT_DIR / "g2-forwarder-dies.json")
        run = OfflineRun(self, g2, "nocatchup")
        run.hub.catch_up = lambda watch, now: setattr(watch, "catchup_at", None)
        run.run()
        results = {r["label"]: r["ok"] for r in run.evaluate()}
        self.assertTrue(results["first-once"])
        self.assertFalse(results["second-once"])
        self.assertFalse(results["third-once"])


class TestPR4Catalog(unittest.TestCase):
    def test_every_catalog_row_is_present_with_its_control(self):
        found = {s["id"]: s for s in map(sc.load, sc.scenario_files(sc.DEFAULT_DIR))}
        for sid, problem in PR4_CATALOG.items():
            with self.subTest(scenario=sid):
                self.assertIn(sid, found)
                self.assertEqual(found[sid]["since_pr"], 4)
                self.assertEqual(found[sid]["problem"], problem)
                self.assertIn("offline", found[sid]["tiers"])
                self.assertTrue(set(found[sid]["control"]) & {"fault", "baseline"})

    def test_the_lab_tier_can_play_every_scenario_that_claims_it(self):
        lab = _load("t_proof_pr4", BIN / "proof-switchboard")
        fs = lab.fleet_scenario()
        for path in sc.scenario_files(sc.DEFAULT_DIR):
            scenario = sc.load(path)
            if "lab-scripted" in scenario["tiers"] and scenario["since_pr"] >= 4 and "spike" not in scenario.get("tags", ()):
                with self.subTest(scenario=scenario["id"]):
                    self.assertEqual(lab.unsupported(scenario, fs), [])
                    self.assertTrue(lab.uses_engine(scenario))

    def test_the_two_hour_scenario_is_offline_only_for_now(self):
        self.assertEqual(sc.load(sc.DEFAULT_DIR / "q1-quiet-two-hours.json")["tiers"], ["offline"])


class TestIntentScenarios(Base):
    def test_a_variant_may_patch_the_issues(self):
        i2 = sc.load(sc.DEFAULT_DIR / "i2-no-intent-recorded.json")
        patched = sc.apply_variant(i2, i2["control"]["variant"])
        self.assertEqual(patched["issues"]["2"]["intent"], "Add a health check")
        self.assertIsNone(i2["issues"]["2"]["intent"])
        with self.assertRaises(sc.VariantError):
            sc.apply_variant(i2, {"issues": {"2": {}}})

    def test_the_pr6_catalog_is_present(self):
        found = {s["id"]: s for s in map(sc.load, sc.scenario_files(sc.DEFAULT_DIR))}
        for sid, tiers in (("I1", {"offline", "lab-model"}), ("I2", {"offline"}),  # the Lab runner cannot yet play
                           ("I3", {"offline"}),  # `message_shows` and `edit-intent`
                           ("I4", {"lab-model"}),
                           ("K1", {"lab-model"}), ("K2", {"lab-model"})):
            with self.subTest(scenario=sid):
                self.assertIn(sid, found)
                self.assertEqual(set(found[sid]["tiers"]), tiers)
                self.assertEqual(found[sid]["since_pr"], 6)
        for sid in ("K1", "K2", "I4"):
            self.assertEqual(found[sid]["control"]["fault"], "no-maxims")
        self.assertEqual(found["I1"]["control"]["fault"], "no-intent-header")

    def test_i3_surfaces_the_change_and_its_control_does_not(self):
        report = run_scenario(self, sc.load(sc.DEFAULT_DIR / "i3-intent-edited.json"))
        self.assertEqual([r["label"] for r in report["control"] if r["ok"]], [])
        self.assertEqual(report["failures"], [])

    def test_the_offline_runner_does_not_pass_judged_off_as_a_control_failure(self):
        report = run_scenario(self, sc.load(sc.DEFAULT_DIR / "i1-report-carries-intent.json"))
        judged = [r for r in report["run"] if r["that"] == "judged"]
        self.assertEqual(len(judged), 1)
        self.assertIn("not evaluated offline", judged[0]["seen"])
        self.assertNotIn("flags-divergence", report["proves_nothing"])


class TestM1(Base):
    PATH = sc.DEFAULT_DIR / "m1-v1-session-imported.json"

    def test_the_scenario_is_valid_and_in_the_catalog_shape(self):
        scenario = sc.load(self.PATH)
        self.assertEqual((scenario["id"], scenario["since_pr"], scenario["problem"]), ("M1", 10, None))
        self.assertEqual(scenario["tiers"], ["offline", "lab-model"])
        self.assertEqual(scenario["control"]["fault"], "no-import-metadata")
        self.assertEqual(sc.validate(scenario), [])

    def test_offline_it_passes_and_its_control_fails_what_it_names(self):
        report = run_scenario(self, sc.load(self.PATH))
        self.assertEqual(report["failures"], [], format_scenario_report(report))
        self.assertEqual(report["implicit"], [])
        self.assertEqual(report["proves_nothing"], [])
        self.assertEqual(sorted(r["label"] for r in report["control"] if not r["ok"]),
                         ["ask-2-listed", "ask-3-listed", "fleet-metadata"])
        self.assertTrue(next(r for r in report["control"] if r["label"] == "same-messages")["ok"],
                        "the messages are copied with or without metadata")

    def test_the_lab_model_tier_is_validated_only(self):
        lab = _load("t_proof_m1", BIN / "proof-switchboard")
        scenario = sc.load(self.PATH)
        self.assertNotIn("lab-scripted", scenario["tiers"])
        self.assertNotIn("import-v1", lab.RUN_ACTIONS)

    def test_a_variant_that_drops_a_message_fails_the_message_oracle(self):
        scenario = sc.load(self.PATH)
        run = OfflineRun(self, scenario, "dropped").run()
        self.assertTrue(run.oracle_imported_messages({"that": "imported_messages", "agent": "chief-of-staff"})[0])
        session = run.world.v2.sessions[run.world.sessions["chief-of-staff"]]
        session["messages"].pop(3)
        self.assertFalse(run.oracle_imported_messages({"that": "imported_messages", "agent": "chief-of-staff"})[0])

    def test_reordered_or_retimed_messages_fail_it_too(self):
        run = OfflineRun(self, sc.load(self.PATH), "reordered").run()
        e = {"that": "imported_messages", "agent": "chief-of-staff"}
        messages = run.world.v2.sessions[run.world.sessions["chief-of-staff"]]["messages"]
        messages[0], messages[1] = messages[1], messages[0]
        self.assertFalse(run.oracle_imported_messages(e)[0])
        messages[0], messages[1] = messages[1], messages[0]
        messages[2]["time"]["created"] += 1
        self.assertFalse(run.oracle_imported_messages(e)[0])
        messages[2]["time"]["created"] -= 1
        messages[0]["text"] = "something else"
        self.assertFalse(run.oracle_imported_messages(e)[0])

    def test_the_count_field_must_match(self):
        run = OfflineRun(self, sc.load(self.PATH), "count").run()
        e = {"that": "imported_messages", "agent": "chief-of-staff"}
        self.assertTrue(run.oracle_imported_messages(dict(e, count=7))[0])
        self.assertFalse(run.oracle_imported_messages(dict(e, count=6))[0])

    def test_the_oracles_say_so_when_there_was_no_import(self):
        scenario = sc.load(self.PATH)
        scenario["steps"] = [s for s in scenario["steps"] if s["do"] != "import-v1"]
        run = OfflineRun(self, scenario, "none").run()
        ok, seen = run.oracle_imported_messages({"that": "imported_messages", "agent": "chief-of-staff"})
        self.assertFalse(ok)
        self.assertIn("no import-v1 step", seen)

    def test_a_fixture_outside_the_repo_is_refused(self):
        with self.assertRaises(ValueError):
            _fixture_path("../../../etc/passwd")

    def test_the_vocabulary_is_in_the_readme_and_the_tables(self):
        readme = (REPO / "scenarios" / "switchboard" / "README.md").read_text()
        for word in ("`import-v1`", "`imported_messages`", "`lists_asks`", "v1-fixtures"):
            self.assertTrue(word in readme, word)
        self.assertEqual(set(sc.STEP_FIELDS["import-v1"]), {"agent", "fixture"})
        self.assertEqual(sc.STEP_ACTORS["import-v1"], ("world",))
        self.assertEqual(set(sc.EXPECT_FIELDS["imported_messages"]), {"agent", "count"})
        self.assertEqual(set(sc.EXPECT_FIELDS["lists_asks"]), {"agent", "issue"})


class TestMessageTimes(unittest.TestCase):
    def sends(self, *rows):
        return [fact("k%d" % n, created, kind="send", sender=sender, issue=issue, repo=repo, summary="text %d" % n)
                for n, (created, sender, issue, repo) in enumerate(rows)]

    def test_s1_the_header_says_when_it_was_sent_and_when_it_is_delivered(self):
        text, _ = sb.compose("platform", [fact("a", _clock_at(14, 2, 10), summary="First")], delivered=_clock_at(14, 5, 30))
        self.assertIn("sent 14:02Z, delivered 14:05Z", text.splitlines()[0])

    def test_a_batch_header_gives_the_range_and_no_delivery_time_means_none_in_the_header(self):
        text, _ = sb.compose("platform", [fact("a", _clock_at(14, 0)), fact("b", _clock_at(14, 4))], delivered=_clock_at(14, 5))
        self.assertIn("sent 14:00Z-14:04Z, delivered 14:05Z", text.splitlines()[0])
        plain, _ = sb.compose("platform", [fact("a", _clock_at(14, 0))])
        self.assertEqual(plain.splitlines()[0], "[switchboard] 1 for platform: s a")

    def test_s2_a_newer_send_from_the_same_sender_about_the_same_issue_marks_the_older_one_and_keeps_both(self):
        facts = self.sends((_clock_at(14, 0), "coder", 7, "acme/api"), (_clock_at(14, 4), "coder", 7, "acme/api"))
        text, carried = sb.compose("platform", facts, delivered=_clock_at(14, 5))
        lines = [l for l in text.splitlines() if l.startswith("- send from")]
        self.assertEqual(len(lines), 2)
        self.assertNotIn("superseded", lines[0])   # #1275: newest first, so the newer send leads and the older one (still shown, marked) follows
        self.assertIn("text 1", lines[0])
        self.assertIn("superseded", lines[1])
        self.assertIn("text 0", lines[1])
        self.assertEqual([f.key for f in carried], ["k1", "k0"], "both keys are carried, so both are acknowledged")

    def test_s3_another_sender_or_another_issue_or_repo_is_never_superseded(self):
        for rows in (((_clock_at(14, 0), "coder", 7, "acme/api"), (_clock_at(14, 4), "other", 7, "acme/api")),
                     ((_clock_at(14, 0), "coder", 7, "acme/api"), (_clock_at(14, 4), "coder", 8, "acme/api")),
                     ((_clock_at(14, 0), "coder", 7, "acme/api"), (_clock_at(14, 4), "coder", 7, "acme/web")),
                     ((_clock_at(14, 0), "coder", None, None), (_clock_at(14, 4), "coder", None, None))):
            with self.subTest(rows=rows):
                text, carried = sb.compose("platform", self.sends(*rows), delivered=_clock_at(14, 5))
                self.assertEqual(text.count("superseded"), 0)
                self.assertEqual(len(carried), 2)

    def test_s5_only_the_pending_facts_are_looked_at_so_a_delivered_message_is_never_marked(self):
        text, carried = sb.compose("platform", self.sends((_clock_at(14, 4), "coder", 7, "acme/api")), delivered=_clock_at(14, 5))   # the older one was delivered: not pending
        self.assertEqual((text.count("- send from"), text.count("superseded")), (1, 0))

    def test_no_message_is_lost_n_in_is_n_out_with_every_text_and_key_visible(self):   # the no-loss property of the marker
        rows = [(_clock_at(14, n), sender, issue, repo) for n, (sender, issue, repo) in enumerate(
            [("coder", 7, "acme/api"), ("coder", 7, "acme/api"), ("other", 7, "acme/api"), ("coder", 8, "acme/api"), ("coder", 7, "acme/api"),
             ("other", 7, "acme/api"), ("coder", None, None), ("coder", 7, "acme/web")])]
        facts = self.sends(*rows)
        text, carried = sb.compose("platform", facts, delivered=_clock_at(14, 30))
        self.assertEqual([f.key for f in carried], [f.key for f in reversed(facts)], "all keys, newest first (#1275)")
        self.assertEqual(text.count("- send from"), len(facts))
        for number in range(len(facts)):
            self.assertIn("text %d" % number, text)
        self.assertEqual(text.count("superseded"), 3, "k0 and k1 (by k4) and k2 (by k5) only")

    def test_three_sends_mark_the_two_older_ones_only(self):
        text, _ = sb.compose("platform", self.sends((_clock_at(14, 0), "coder", 7, "acme/api"), (_clock_at(14, 2), "coder", 7, "acme/api"),
                                                    (_clock_at(14, 4), "coder", 7, "acme/api")), delivered=_clock_at(14, 5))
        self.assertEqual([("superseded" in l) for l in text.splitlines() if l.startswith("- send from")], [False, True, True])

