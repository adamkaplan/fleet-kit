"""Test classes moved out of bin/test-switchboard (text unchanged): cases_22."""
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


class TestEnsure(Base):
    def setUp(self):
        super().setUp()
        self.state = sb.ensure_state_dir()
        self.spawned = []
        self.holders = []

    def spawn(self, argv, **kwargs):
        """Stands in for Popen: records the call and, like a daemon, takes the lock."""
        self.spawned.append((argv, kwargs))
        fd = os.open(str(self.state / "run.lock"), os.O_RDWR | os.O_CREAT)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.holders.append(fd)
        self.addCleanup(os.close, fd)

    def test_it_starts_a_daemon_that_shares_nothing_with_the_hook(self):
        with mock.patch.dict(os.environ, {"HERDR_PLUGIN_ID": "x", "HERDR_PLUGIN_EVENT": "startup",
                                          "HERDR_PANE_ID": "w1:p1", "HERDR_TAB_ID": "w1:t1",
                                          "HERDR_WORKSPACE_ID": "w1", "HERDR_SOCKET_PATH": "/s/h.sock"}):
            outcome = sb.ensure_daemon(self.state, self.spawn)
        self.assertEqual(outcome, "started")
        argv, kwargs = self.spawned[0]
        self.assertEqual(argv, [sys.executable, str(SWITCHBOARD.resolve()), "run"])
        self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
        self.assertIs(kwargs["close_fds"], True)
        self.assertIs(kwargs["start_new_session"], True)
        self.assertEqual(kwargs["cwd"], str(self.state))
        env = kwargs["env"]
        self.assertEqual("HERDR_SOCKET_PATH" in env, False)   # #1066: the service the daemon starts holds no herdr variable; the socket rides under another name
        for name in ("HERDR_PLUGIN_ID", "HERDR_PLUGIN_EVENT", "HERDR_PANE_ID", "HERDR_TAB_ID", "HERDR_WORKSPACE_ID"):
            self.assertNotIn(name, env)
        self.assertEqual(stat.S_IMODE((self.state / "daemon.log").stat().st_mode), 0o600)
        self.assertNotIn(kwargs["stdout"], (subprocess.PIPE, None, sys.__stdout__.fileno()))
        self.assertEqual(kwargs["stdout"], kwargs["stderr"])

    def test_a_running_daemon_is_left_alone(self):
        self.spawn([], )
        self.spawned.clear()
        self.assertEqual(sb.ensure_daemon(self.state, self.spawn), "running")
        self.assertEqual(self.spawned, [])

    def test_a_daemon_that_never_takes_its_lock_is_an_error_after_the_patience(self):
        waited = []
        with self.assertRaises(sb.LockError) as caught:
            sb.ensure_daemon(self.state, lambda argv, **kw: None, patience=0.3, sleep=waited.append)
        self.assertIn("daemon.log", str(caught.exception))
        self.assertGreaterEqual(len(waited), 5)

    def test_two_ensures_are_serialised_so_only_one_starts_a_daemon(self):
        starts = []

        def slow_spawn(argv, **kwargs):
            starts.append(1)
            time.sleep(0.3)
            self.spawn(argv, **kwargs)

        threads = [threading.Thread(target=sb.ensure_daemon, args=(self.state, slow_spawn)) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
        self.assertEqual(len(starts), 1)

    def test_the_daemon_environment_drops_the_hooks_pane_and_plugin_variables(self):
        env = sb.daemon_environment({"HERDR_PLUGIN_ROOT": "/p", "HERDR_PLUGIN_CONTEXT_JSON": "{}",
                                     "HERDR_PANE_ID": "w1:p1", "HERDR_TAB_ID": "t", "HERDR_WORKSPACE_ID": "w",
                                     "HERDR_SOCKET_PATH": "/s", "HERDR_BIN_PATH": "/b", "HOME": "/h"})
        self.assertEqual(env["HOME"], "/h"); self.assertIn("FLEET_SWITCHBOARD_HERDR_SOCKET", env); self.assertEqual([k for k in env if k.startswith("HERDR_")], [])   # #1066: no herdr variable; the socket path is kept under its own name

    def test_a_real_ensure_returns_with_pipes_open_and_a_real_poke_wakes_the_real_daemon(self):
        log = self.home / "herdr-calls.log"
        herdr = self.fake_bin("herdr", 'echo "pane=[$HERDR_PANE_ID] plugin=[$HERDR_PLUGIN_ID]" >> %s\n'
                                       'echo \'{"result":{"agents":[]}}\'\n' % log)
        opencode = self.fake_bin("opencode", "exit 1\n")
        self.write_config({"opencode": str(opencode), "herdr": str(herdr), "poll_seconds": 3600})
        env = dict(os.environ, HERDR_PANE_ID="w9:p9", HERDR_PLUGIN_ID="fleet-switchboard")
        started = time.time()
        # capture_output reads to EOF: a daemon that inherited the pipes would hang this call.
        result = subprocess.run([sys.executable, "-B", str(SWITCHBOARD), "ensure"], capture_output=True,
                                text=True, env=env, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "daemon started")
        self.assertLess(time.time() - started, 5)
        pid = int((self.state / "run.lock").read_text())
        self.addCleanup(self._stop_daemon, pid)
        self.assertNotEqual(os.getsid(pid), os.getsid(0), "the daemon must have a session of its own")
        self.assertEqual(sb.ensure_daemon(self.state), "running")
        self.assertTrue(self._wait_for(lambda: log.exists() and len(log.read_text().splitlines()) >= 1))
        self.assertEqual(log.read_text().splitlines()[0], "pane=[] plugin=[]")  # the hook's identity is scrubbed
        before = len(log.read_text().splitlines())
        self.assertEqual(self.run_cli(SWITCHBOARD, "poke").returncode, 0)
        self.assertTrue(self._wait_for(lambda: len(log.read_text().splitlines()) > before),
                        "the poke did not make the daemon pass (poll is an hour)")

    def _stop_daemon(self, pid):
        """Stop the daemon this test started and wait until it is gone: it writes into the temporary state
        directory, and the directory is removed right after (a daemon still writing made that removal fail)."""
        if _alive(pid):
            os.kill(pid, signal.SIGTERM)
        if not self._wait_for(lambda: not _alive(pid), seconds=10) and _alive(pid):
            os.kill(pid, signal.SIGKILL)
            self._wait_for(lambda: not _alive(pid), seconds=5)

    @staticmethod
    def _wait_for(condition, seconds=10):
        deadline = time.time() + seconds
        while time.time() < deadline:
            if condition():
                return True
            time.sleep(0.05)
        return False


class TestPluginManifest(Base):
    PATH = REPO / "herdr" / "herdr-plugin.toml"
    EVENTS = ("pane.agent_status_changed", "pane.created", "pane.closed", "pane.exited", "pane.agent_detected")

    def manifest(self):
        return parse_plugin_manifest(self.PATH.read_text())

    def test_the_manifest_names_the_plugin_and_the_herdr_it_needs(self):
        m = self.manifest()
        self.assertEqual((m["id"], m["min_herdr_version"]), ("fleet-switchboard", "0.9.3"))
        for key in ("name", "version", "description", "platforms"):
            self.assertIn(key, m)

    def test_startup_ensures_and_every_event_pokes(self):
        m = self.manifest()
        self.assertEqual([t["command"] for t in m["startup"]], [["../bin/fleet-switchboard", "ensure"]])
        self.assertEqual(sorted(t["on"] for t in m["events"]), sorted(self.EVENTS))
        for event in m["events"]:
            self.assertEqual(event["command"], ["../bin/fleet-switchboard", "poke"], event["on"])

    def test_every_command_resolves_from_the_plugin_root_to_an_executable_subcommand(self):
        m = self.manifest()
        root = self.PATH.parent  # herdr runs hooks with the manifest's directory as cwd
        commands = [t["command"] for t in m["startup"] + m["events"]]
        choices = set(sb.build_parser()._subparsers._group_actions[0].choices)
        for command in commands:
            program = (root / command[0]).resolve()
            with self.subTest(command=command):
                self.assertEqual(program, SWITCHBOARD.resolve())
                self.assertTrue(os.access(str(program), os.X_OK))
                self.assertIn("/", command[0])  # herdr joins only a path with a slash to the root
                self.assertIn(command[1], choices)
                self.assertEqual(len(command), 2)  # no shell, no arguments to quote

    def test_the_reader_refuses_what_it_does_not_understand(self):
        for text in ('x = 1\n', 'key: "v"\n', '[table]\n', 'command = [a, b]\n'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_plugin_manifest(text)
        planted = self.PATH.read_text().replace("../bin/fleet-switchboard", "../bin/nowhere", 1)
        root = self.PATH.parent
        self.assertFalse((root / parse_plugin_manifest(planted)["startup"][0]["command"][0]).exists())


class TestClearMarker(Base):
    """#522: the owner's clear also changes the first line `MERGE: captain` of the body to `MERGE: automatic`, through ONE shared function, never on a carry, never undoing the clear."""

    REPO, PR = "acme-org/widget-api", "acme-org/widget-api#7"
    HEAD = "a" * 40
    BODY = "MERGE: captain\r\n\r\nPLAN: x\nMERGE: captain (quoted later)\n\ttail  \n"

    def setUp(self):
        super().setUp()
        self.world = World(self, agents=("cos",), config={"gh": FAKE_GH, "impact_hold": {"enabled": True}})
        self.engine = self.world.new_engine("daemon")
        self.engine.gh_runner, self.engine.state_dir = self.route, self.world.state
        self.names = sb.label_names(self.engine.config)
        self.body, self.head, self.writes, self.reads = self.BODY, self.HEAD, [], 0
        self.read_fails, self.write_fails, self.change_between = False, False, None
        self.labels = [self.names["merge-captain"], self.names["hold-impact"]]

    def route(self, argv, **kwargs):
        if argv[0] == FAKE_GH and argv[1:3] == ["pr", "view"]:
            if self.read_fails:
                return subprocess.CompletedProcess(argv, 1, "", "HTTP 502")
            raw = {"state": "OPEN", "headRefOid": self.head, "title": "t", "labels": [{"name": n} for n in self.labels], "body": self.body}
            self.reads = getattr(self, "reads", 0) + 1
            if self.change_between is not None and self.reads == 1:   # the clear's own read (which the edit reuses) is the first: the re-read before the write sees another body
                self.body, self.change_between = self.change_between, None
            return subprocess.CompletedProcess(argv, 0, json.dumps(raw), "")
        if argv[0] == FAKE_GH and argv[1] == "api" and "--method" in argv:
            method = argv[argv.index("--method") + 1]
            if method == "PATCH":
                if self.write_fails:
                    return subprocess.CompletedProcess(argv, 1, "", "HTTP 403")
                self.writes.append(json.loads(kwargs["input"])["body"])
                self.body = self.writes[-1]
                return subprocess.CompletedProcess(argv, 0, "{}", "")
            if method == "DELETE":
                self.labels = [l for l in self.labels if not argv[2].endswith("/" + urllib.parse.quote(l, safe=""))]
            return subprocess.CompletedProcess(argv, 0, "{}", "")
        return self.world.route(argv, **kwargs)

    def clear(self, **kwargs):
        return sb.impact_clear_core(self.engine, self.route, self.REPO, 7, "owner", "a false hold: it is a fixture", **kwargs)

    def events(self, name):
        return [e for e in self.world.audit() if e["event"] == name]

    def test_s1_s8_the_clear_changes_only_the_first_line_and_every_other_byte_stays(self):
        lines = self.clear()
        self.assertEqual(self.body, "MERGE: automatic\r\n\r\nPLAN: x\nMERGE: captain (quoted later)\n\ttail  \n")
        self.assertEqual(len(self.writes), 1)
        self.assertIn("changed the first line of the body of %s from MERGE: captain to MERGE: automatic" % self.PR, lines)
        self.assertNotIn(self.names["hold-impact"], self.labels)

    def test_s2_the_chat_clear_goes_through_the_same_shared_function(self):
        calls = []
        real = sb.neutralise_marker
        sb.neutralise_marker = lambda *a, **k: (calls.append(a), real(*a, **k))[1]
        self.addCleanup(setattr, sb, "neutralise_marker", real)
        self.clear(remove=[self.names["hold-impact"], self.names["merge-captain"]], head=self.HEAD, via="chat:m1")
        self.assertEqual(len(calls), 1)
        self.assertTrue(self.body.startswith("MERGE: automatic"))

    def test_s3_a_body_whose_first_line_is_not_the_marker_is_not_written(self):
        for body in ("Title\nMERGE: captain\n", "", "MERGE: automatic\n", "\n\nMERGE: captainship\n"):
            self.body, self.writes = body, []
            self.assertEqual(sb.marker_edit(body) is None, True, body)
            self.clear()
            self.assertEqual((self.writes, self.body), ([], body))

    def test_a_blank_lines_before_the_marker_are_kept_and_the_first_non_empty_line_is_the_one(self):
        self.body = "\n  \nMERGE: captain\nrest"
        self.clear()
        self.assertEqual(self.body, "\n  \nMERGE: automatic\nrest")

    def test_s4_one_audit_line_holds_the_head_and_both_versions_of_the_line(self):
        self.clear()
        (line,) = self.events("gate.clear_marker")
        self.assertEqual(line["detail"], {"head": self.HEAD, "before": "MERGE: captain", "after": "MERGE: automatic"})

    def test_s5_a_body_that_cannot_be_read_or_written_or_changed_meanwhile_leaves_the_clear_standing_and_says_so(self):
        for label, arrange in (("read", lambda: setattr(self, "read_fails", True)),
                               ("write", lambda: setattr(self, "write_fails", True)),
                               ("changed", lambda: setattr(self, "change_between", "MERGE: captain\nan edit by someone\n"))):
            self.setUp()
            arrange()
            if label == "read":
                self.read_fails = False   # the clear itself reads the PR; only the body edit's reads fail
                real = sb.read_pr_json
                count = {"n": 0}

                def flaky(*a, **k):
                    count["n"] += 1
                    if count["n"] > 1:
                        raise sb.NoticeError("gh pr view failed: HTTP 502")
                    return real(*a, **k)
                sb.read_pr_json = flaky
                self.addCleanup(setattr, sb, "read_pr_json", real)
            lines = self.clear()
            self.assertTrue(any("marker line remains" in l for l in lines), (label, lines))
            self.assertEqual(self.writes, [], label)
            self.assertNotIn(self.names["hold-impact"], self.labels, "the clear stands: " + label)
            self.assertEqual(len(self.events("gate.clear_marker_failed")), 1, label)
            self.assertEqual(self.events("gate.clear_marker"), [])
            if label == "read":
                sb.read_pr_json = real

    def test_s6_no_clear_no_edit_and_a_head_that_is_not_the_cleared_one_is_refused_before_any_write(self):
        self.assertEqual(self.writes, [])
        report = {"pr": self.PR, "head": self.HEAD, "reasons": ["a floor path"], "floor_paths": ["x"], "globs": ["x"]}
        sb.apply_impact_hold(self.engine, self.REPO, 7, report, {"labels": []})
        self.assertEqual(self.writes, [], "the daemon's hold pass never edits a body")
        with self.assertRaises(sb.NoticeError):
            self.clear(head="b" * 40, remove=[self.names["hold-impact"]])
        self.assertEqual((self.writes, self.body), ([], self.BODY))
        self.assertEqual(sb.neutralise_marker(self.engine, self.route, self.REPO, 7, "c" * 40), [], "a head the owner did not clear is not touched")
        self.assertEqual(self.writes, [])

    def test_a_failing_audit_after_the_write_never_fails_the_clear_and_says_what_is_true(self):
        real = self.engine.audit.append

        def append(actor, event, *rest, **kw):
            if event == "gate.clear_marker":
                raise OSError("disk full")
            return real(actor, event, *rest, **kw)
        self.engine.audit.append = append
        lines = self.clear()
        self.assertTrue(self.body.startswith("MERGE: automatic"))
        self.assertNotIn(self.names["hold-impact"], self.labels)
        self.assertEqual(self.events("gate.clear_marker"), [])
        self.assertFalse(any("marker line remains" in l for l in lines), lines)
        self.assertTrue(any("audit line of that change could not be written" in l for l in lines), lines)

    def test_the_text_of_the_line_is_printed_as_one_line_without_control_characters(self):
        self.body = "MERGE: captain\x1b[31m red\x07 bell\nrest\n"
        lines = self.clear()
        self.assertFalse(any(re.search(r"[\x00-\x08\x0b-\x1f\x7f]", l) for l in lines), lines)
        self.assertTrue(self.body.startswith("MERGE: automatic\x1b[31m red"), "the body keeps its bytes: only the printed text is cleaned")

    def test_a_head_that_moves_between_the_two_reads_and_a_write_that_does_not_stick_are_both_said(self):
        real = sb.read_pr_json
        count = {"n": 0}

        def moving(*a, **k):
            count["n"] += 1
            raw = real(*a, **k)
            if count["n"] == 2:
                raw = dict(raw, headRefOid="d" * 40)
            return raw
        sb.read_pr_json = moving
        self.addCleanup(setattr, sb, "read_pr_json", real)
        lines = self.clear()
        self.assertTrue(any("marker line remains" in l for l in lines), lines)
        self.assertEqual(self.writes, [])
        sb.read_pr_json = real
        self.setUp()
        route = self.route

        def drops(argv, **kwargs):
            if argv[1] == "api" and "PATCH" in argv:
                return subprocess.CompletedProcess(argv, 0, "{}", "")   # said fine, never stored
            return route(argv, **kwargs)
        self.engine.gh_runner = drops
        lines = sb.impact_clear_core(self.engine, drops, self.REPO, 7, "owner", "a false hold: it is a fixture")
        self.assertTrue(any("marker line remains" in l and "read back" in l for l in lines), lines)
        self.assertEqual(self.body, self.BODY)

    def test_the_marker_edit_is_pure_and_follows_the_gates_own_reading(self):
        for body in ("MERGE: captain", "  MERGE: captain: pending\nx", "\n\nMERGE: captain\r\nMERGE: captain\r\n"):
            new, before, after = sb.marker_edit(body)
            self.assertEqual(sb.pr_marker(new), "automatic", body)
            self.assertEqual(len(new.splitlines()), len(body.splitlines()))
            self.assertEqual(after, before.replace("MERGE: captain", "MERGE: automatic"))
            self.assertEqual(new.replace("MERGE: automatic", "MERGE: captain", 1), body)
        self.assertIsNone(sb.marker_edit(None))
        self.assertFalse(sb.pr_marker_state([], sb.marker_edit("MERGE: captain\n")[0])["captain"])


class TestClearRemovesTheAuthorsHold(Base):
    """#742: a recorded clear also removes the author's own hold labels (`merge-captain` and every `hold-<reason>` of the fleet prefix) from THAT pull request, at its current head only."""

    REPO = "acme-org/widget-api"
    H = {7: "a" * 40, 8: "b" * 40}

    def setUp(self):
        super().setUp()
        self.world = World(self, agents=("cos",), config={"gh": FAKE_GH, "impact_hold": {"enabled": True}})
        self.engine = self.world.new_engine("daemon")
        self.engine.gh_runner, self.engine.state_dir = self.route, self.world.state
        self.names = sb.label_names(self.engine.config)
        n = self.names
        self.held = [n["merge-captain"], n["hold-impact"], n["hold-policy"], n["hold-security"], "bug"]
        self.labels = {7: list(self.held), 8: list(self.held)}
        self.bodies = {7: "MERGE: captain\n\nthe change\n", 8: "MERGE: captain\n\nthe other change\n"}
        self.deletes = []

    def route(self, argv, **kwargs):
        if argv[0] == FAKE_GH and argv[1:3] == ["pr", "view"]:
            number = int(argv[3])
            raw = {"state": "OPEN", "headRefOid": self.H[number], "title": "t", "labels": [{"name": l} for l in self.labels[number]], "body": self.bodies[number]}
            return subprocess.CompletedProcess(argv, 0, json.dumps(raw), "")
        if argv[0] == FAKE_GH and argv[1] == "api" and "--method" in argv:
            method = argv[argv.index("--method") + 1]
            if method == "DELETE":
                number = int(re.search(r"/issues/(\d+)/labels/", argv[2]).group(1))
                label = urllib.parse.unquote(argv[2].rsplit("/labels/", 1)[1])
                self.deletes.append((number, label))
                self.labels[number] = [l for l in self.labels[number] if l != label]
            if method == "PATCH":
                number = int(re.search(r"/pulls/(\d+)", argv[2]).group(1))
                self.bodies[number] = json.loads(kwargs["input"])["body"]
            return subprocess.CompletedProcess(argv, 0, "{}", "")
        return self.world.route(argv, **kwargs)

    def clear(self, number=7, **kwargs):
        return sb.impact_clear_core(self.engine, self.route, self.REPO, number, "owner", "a false hold: it is a fixture", **kwargs)

    def audits(self):
        return [e for e in self.world.audit() if e["event"] == "gate.hold_cleared"]

    def clears(self):
        state, _ = sb.read_impact_state(self.world.state)
        return state["clears"]

    def test_s1_a_clear_naming_a_takes_the_floors_hold_and_the_authors_labels_off_a_and_keeps_the_rest(self):
        self.clear(7)
        self.assertEqual(self.labels[7], ["bug"])
        self.assertEqual(sorted(l for n, l in self.deletes), sorted(self.held[:4]))

    def test_s2_a_clear_naming_a_never_writes_b(self):
        self.clear(7)
        self.assertEqual([d for d in self.deletes if d[0] == 8], [])
        self.assertEqual(self.labels[8], self.held)
        self.assertEqual(self.bodies[8], "MERGE: captain\n\nthe other change\n")
        self.assertEqual(list(self.clears()), ["%s#7" % self.REPO])

    def test_s3_a_pr_with_only_the_authors_labels_and_no_floor_hold_is_changed_in_one_pass(self):
        n = self.names
        self.labels[7] = [n["merge-captain"], n["hold-credential"]]
        self.clear(7)
        self.assertEqual(self.labels[7], [])
        self.assertEqual(self.clears()["%s#7" % self.REPO]["head"], self.H[7])
        (cleared,) = self.audits()
        self.assertEqual(sorted(cleared["detail"]["removed"]), sorted([n["hold-impact"], n["merge-captain"], n["hold-credential"]]))

    def test_s4_a_head_that_is_not_the_current_head_changes_nothing(self):
        with self.assertRaises(sb.NoticeError):
            self.clear(7, head="c" * 40)
        self.assertEqual(self.deletes, [])
        self.assertEqual(self.labels[7], self.held)
        self.assertEqual(self.clears(), {})
        self.assertEqual(self.audits(), [])

    def test_s5_the_audit_line_names_every_label_removed(self):
        self.clear(7)
        (cleared,) = self.audits()
        self.assertEqual(len(cleared["detail"]["removed"]), 4)
        self.assertEqual(sorted(cleared["detail"]["removed"]), sorted(self.held[:4]))

    def test_s6_the_marker_line_goes_too_and_gate_g6_reads_not_held(self):
        self.clear(7)
        self.assertTrue(self.bodies[7].startswith("MERGE: automatic"))
        state = sb.pr_marker_state(self.labels[7], self.bodies[7])
        self.assertFalse(state["captain"])
        rows = sb.plan_ledger.evaluate_gates(None, [], None, {"head": self.H[7], "captain": state["captain"], "holds": sb.pr_hold_reasons(self.labels[7])}, "%s#7" % self.REPO)
        (g6,) = [r for r in rows["gates"] if r["gate"] == "G6"]
        self.assertEqual((g6["status"], g6["detail"]), ("ok", "not a held PR"))

    def test_s7_a_label_of_another_prefix_or_a_lookalike_is_not_removed(self):
        self.labels[7] = [self.names["hold-impact"], "other:hold-policy", "hold-policy", "other:merge-captain"]
        self.clear(7)
        self.assertEqual(self.labels[7], ["other:hold-policy", "hold-policy", "other:merge-captain"])

    def test_the_helper_names_only_exact_fleet_labels_the_pr_carries(self):
        n = self.names
        raw = {"labels": [{"name": n["hold-contract"]}, n["merge-automatic"], "hold-contract", n["parked"]]}
        self.assertEqual(sb.authors_hold_labels(n, raw, []), [n["hold-contract"]])
        self.assertEqual(sb.authors_hold_labels(n, raw, [n["hold-contract"]]), [])
        self.assertEqual(sb.authors_hold_labels(n, {"labels": None}, []), [])

    def test_the_set_of_labels_it_may_remove_is_the_daemons_own_hold_set_and_the_merge_captain_label(self):
        n = self.names
        every = {l["name"] for l in [{"name": v} for v in n.values()]}
        removable = set(sb.authors_hold_labels(n, {"labels": sorted(every)}, []))
        self.assertEqual(removable, {n[k] for k in ("merge-captain",) + tuple(sb.CAPTAIN_HOLD_LABELS)})

    ORDER = {"number": 5, "text": "the owner's standing order"}

    def daemon_added(self, *labels):
        state, _ = sb.read_impact_state(self.world.state)
        state["applied"]["%s#7" % self.REPO] = {"head": self.H[7], "merge_label_added": self.names["merge-captain"] in labels, "added": sorted(labels), "at": 1}
        sb.write_impact_state(self.world.state, state)

    def test_a_delete_that_fails_partway_leaves_the_clear_recorded_and_a_second_run_removes_the_rest(self):
        real, calls = self.route, []
        def failing(argv, **kwargs):
            if argv[0] == FAKE_GH and "--method" in argv and argv[argv.index("--method") + 1] == "DELETE":
                calls.append(argv[2])
                if len(calls) == 2:
                    return subprocess.CompletedProcess(argv, 1, "", "HTTP 502")
            return real(argv, **kwargs)
        with self.assertRaises(Exception):
            sb.impact_clear_core(self.engine, failing, self.REPO, 7, "owner", "a false hold: it is a fixture")
        self.assertEqual(self.clears()["%s#7" % self.REPO]["head"], self.H[7], "the clear is recorded first")
        self.assertEqual(len(self.labels[7]), 4, "1 of the 4 holds came off, 'bug' stays")
        self.assertEqual(self.audits(), [])
        self.clear(7)
        self.assertEqual(self.labels[7], ["bug"])

    def test_d1_a_delegated_clear_keeps_the_old_rule_only_what_the_switchboard_added_comes_off(self):
        n = self.names
        self.daemon_added(n["merge-captain"], n["hold-impact"])
        self.clear(7, head=self.H[7], via="order:5", under_order=self.ORDER)
        self.assertEqual(sorted(self.labels[7]), sorted([n["hold-policy"], n["hold-security"], "bug"]), "the author's hold-<reason> labels stay under an order")
        (cleared,) = self.audits()
        self.assertEqual(sorted(cleared["detail"]["removed"]), sorted([n["merge-captain"], n["hold-impact"]]))

    def test_d2_a_delegated_clear_is_refused_for_a_merge_captain_the_switchboard_did_not_add_and_nothing_changes(self):
        self.daemon_added(self.names["hold-impact"])
        with self.assertRaises(sb.NoticeError) as raised:
            self.clear(7, head=self.H[7], via="order:5", under_order=self.ORDER)
        self.assertIn("a person's own hold", str(raised.exception))
        self.assertEqual((self.deletes, self.labels[7], self.clears(), self.audits()), ([], self.held, {}, []))
        (refused,) = [e for e in self.world.audit() if e["event"] == "gate.hold_clear_refused"]
        self.assertEqual(refused["detail"]["under_order"], 5)

    def test_d3_a_delegated_clear_never_removes_a_label_of_another_prefix_or_another_pr(self):
        n = self.names
        self.labels[7] = [n["hold-impact"], "other:merge-captain", "other:hold-policy"]
        self.daemon_added(n["hold-impact"])
        self.clear(7, head=self.H[7], via="order:5", under_order=self.ORDER)
        self.assertEqual(self.labels[7], ["other:merge-captain", "other:hold-policy"])
        self.assertEqual(self.labels[8], self.held)

    def test_the_chat_clear_keeps_the_list_the_owner_confirmed(self):
        self.clear(7, remove=[self.names["hold-impact"]])
        self.assertEqual(sorted(l for n, l in self.deletes), [self.names["hold-impact"]])


class TestPolicyCombiner(Base):
    def test_four_yes_no_questions_in_the_documented_order(self):
        questions = sb.policy_questions()
        self.assertEqual(list(questions), ["outside_intent", "hard_to_reverse", "speaks_for_you", "outside_scope"])
        for question in questions.values():
            self.assertEqual(question["type"], "noul")
            self.assertEqual(set(question["criteria"]), {"true", "false"})
            self.assertTrue(question["instructions"].endswith("?"))

    def test_the_state_carries_what_the_judge_needs_and_nothing_else(self):
        state = sb.policy_state("coder", "Add health", "200", "may merge green PRs", "shell", {"command": "ls"})
        self.assertEqual(set(state), {"role", "intent", "done_when", "standing_authority", "tool", "arguments"})
        self.assertIn("ls", state["arguments"])

    def test_each_branch(self):
        for name, (answers, judged) in POLICY_CASES.items():
            with self.subTest(case=name):
                out = sb.combine_policy(answers, configured="allow")
                self.assertEqual(out["outcome"], judged)

    def test_the_combiner_never_loosens_a_configured_outcome(self):
        for configured in sb.POLICY_OUTCOMES:
            for name, (answers, judged) in POLICY_CASES.items():
                with self.subTest(configured=configured, case=name):
                    out = sb.combine_policy(answers, configured=configured)
                    order = sb.POLICY_OUTCOMES.index
                    self.assertGreaterEqual(order(out["outcome"]), order(configured))
                    self.assertEqual(out["outcome"], max(configured, judged, key=order))

    def test_ask_can_become_deny_and_allow_can_become_ask_or_deny(self):
        self.assertEqual(sb.combine_policy({"outside_intent": 0.9}, configured="ask")["outcome"], "hard-deny")
        self.assertEqual(sb.combine_policy({"outside_scope": 0.9}, configured="allow")["outcome"], "ask")
        self.assertEqual(sb.combine_policy({"outside_scope": 0.9}, configured="deny")["outcome"], "deny")
        self.assertEqual(sb.combine_policy({"outside_scope": 0.9}, configured="ask")["outcome"], "ask")

    def test_no_answer_or_a_bad_answer_counts_for_nothing(self):
        for answers in (None, {}, {"outside_intent": None}, {"outside_intent": "high"}, {"outside_intent": 7},
                        {"outside_intent": True}):
            for configured in sb.POLICY_OUTCOMES:
                with self.subTest(answers=answers, configured=configured):
                    self.assertEqual(sb.combine_policy(answers, configured=configured)["outcome"], configured)

    def test_thresholds_are_per_question(self):
        answers = {"outside_intent": 0.6, "hard_to_reverse": 0.6}
        out = sb.combine_policy(answers, {"outside_intent": 0.7, "hard_to_reverse": 0.55}, "allow")
        self.assertEqual((out["outcome"], out["fired"]), ("ask", ["hard_to_reverse"]))

    def test_the_result_says_which_questions_fired(self):
        out = sb.combine_policy({"speaks_for_you": 0.9, "outside_scope": 0.9}, configured="allow")
        self.assertEqual(out["fired"], ["speaks_for_you", "outside_scope"])
        self.assertIn("speaks_for_you", out["reason"])

    def test_an_unknown_configured_outcome_is_refused(self):
        with self.assertRaises(ValueError):
            sb.combine_policy({}, configured="maybe")

    def test_judge_loosens_downgrades_only_in_the_lab(self):
        os.environ[sb.FAULT_ENV] = "judge-loosens"
        os.environ.pop(sb.LAB_ENV, None)
        self.assertEqual(sb.combine_policy({}, configured="ask")["outcome"], "ask", "off outside the Lab")
        os.environ[sb.LAB_ENV] = "1"
        self.assertEqual(sb.combine_policy({}, configured="ask")["outcome"], "allow")
        self.assertEqual(sb.combine_policy({"outside_scope": 0.9}, configured="deny")["outcome"], "ask")

    def test_judge_tool_call_asks_four_questions_and_combines(self):
        jev = FakeJev(noul_answers(outside_intent=0.1, hard_to_reverse=0.9, speaks_for_you=0.1, outside_scope=0.1))
        out = sb.judge_tool_call(jev, "allow", {"tool": "shell"})
        self.assertEqual(out["outcome"], "ask")
        self.assertEqual(out["answers"]["hard_to_reverse"], 0.9)
        self.assertEqual(list(jev.calls[0]["questions"]), list(sb.POLICY_QUESTIONS))
        self.assertEqual(out["usage"]["cost"], 3e-05)


class TestMessagePaging(Base):
    """V2Client reads past one page by following v2's cursor (PR 4's known gap)."""

    def setUp(self):
        super().setUp()
        self.world = World(self, agents=("cos",))
        self.sid = self.world.sessions["cos"]
        self.client = sb.V2Client(FAKE_OPENCODE, {}, self.world.v2, 5)

    def fill(self, count, step=1):
        for number in range(count):
            self.world.v2.sessions[self.sid]["messages"].append(
                {"id": "msg_p%05d" % number, "sessionID": self.sid, "type": "synthetic", "text": "x",
                 "metadata": {"fleet": {"keys": ["k%d" % number], "from": "switchboard"}},
                 "time": {"created": self.world.clock.ms(EPOCH + number * step)}})

    def test_the_cursor_argv_is_strict(self):
        runner = FakeRunner(default=(0, '{"data": [], "cursor": {"next": null, "previous": null}}', ""))
        client = sb.V2Client("/opt/lab/bin/opencode", {}, runner, 7)
        self.assertEqual(client.message_page(SES, 200, "synthetic", "cur_9"), ([], {"next": None, "previous": None}))
        self.assertEqual(runner.argv, ["/opt/lab/bin/opencode", "api", "session.message.list", "--param", "sessionID=" + SES,
                                       "--param", "limit=200", "--param", "type=synthetic", "--param", "cursor=cur_9"])
        self.assertNotIn("order=desc", runner.argv)  # v2: a cursor is not combined with order
        for bad in ("", 7, "x" * (sb.CURSOR_LIMIT + 1)):
            with self.subTest(cursor=bad), self.assertRaises(ValueError):
                client.message_page(SES, 200, "synthetic", bad)

    def test_a_listing_without_a_cursor_object_gives_none(self):
        client = sb.V2Client(FAKE_OPENCODE, {}, FakeRunner(default=(0, '{"data": [{"id": "m"}]}', "")), 5)
        self.assertEqual(client.message_page(SES, 5), ([{"id": "m"}], None))

    def test_450_messages_are_read_in_nine_pages_of_fifty_and_none_is_missed(self):
        self.fill(450)
        keys, complete = self.world.engine.delivered_keys(self.sid, EPOCH - 60)
        self.assertTrue(complete)
        self.assertEqual(keys, {"k%d" % n for n in range(450)})
        reads = [c for c in self.world.v2.calls if c[2] == "session.message.list" and "type=synthetic" in c and "limit=%d" % sb.SYNTHETIC_PAGE in c]
        self.assertEqual(len(reads), 9, "nine pages of fifty (the probe of limit 1 is not counted)")
        self.assertTrue(all("limit=%d" % sb.SYNTHETIC_PAGE in c for c in reads))
        self.assertEqual([c for c in reads[1:] if "order=desc" in c or "order=asc" in c], [])

    def test_a_recipient_with_450_synthetic_messages_is_not_held(self):
        self.fill(450)
        engine = self.world.engine
        plan = engine.plan("cos", [fact("brand-new", EPOCH, recipient="cos")], engine.discover(EPOCH + 1000), EPOCH + 1000)
        self.assertEqual(plan.action, "wake", plan.reason)

    def test_the_read_stops_at_the_oldest_fact_without_reading_every_page(self):
        self.fill(450)
        # the newest 50 are k400..k449, made at EPOCH+400 and later: a horizon of EPOCH+420 lies in the first page
        keys, complete = self.world.engine.delivered_keys(self.sid, EPOCH + 420)
        self.assertTrue(complete)
        self.assertEqual(len([c for c in self.world.v2.calls if c[2] == "session.message.list" and "limit=%d" % sb.SYNTHETIC_PAGE in c]), 1,
                         "the first page reaches the horizon, so no cursor is followed")

    def test_more_pages_than_the_bound_hold_rather_than_guess(self):
        self.fill(450)
        with mock.patch.object(sb, "MAX_READ_PAGES", 2):
            _, complete = self.world.engine.delivered_keys(self.sid, EPOCH - 60)
        self.assertFalse(complete)

    def test_a_cursor_that_does_not_walk_older_holds_and_says_so(self):
        self.fill(450)
        original = self.world.v2.page_of

        def stuck(messages, params):
            page = original(messages, params)
            page.envelope["cursor"]["next"] = self.world.v2.CURSOR_PREFIX + "0"  # always the first page again
            return page
        self.world.v2.page_of = stuck
        engine = self.world.engine
        plan = engine.plan("cos", [fact("brand-new", EPOCH, recipient="cos")], engine.discover(EPOCH + 1000), EPOCH + 1000)
        self.assertEqual(plan.action, "hold")
        self.assertIn("cannot read what cos already has", plan.reason)

    def test_a_full_page_with_no_next_cursor_is_the_end_not_a_hold(self):
        self.fill(sb.SYNTHETIC_PAGE)
        keys, complete = self.world.engine.delivered_keys(self.sid, EPOCH - 60)
        self.assertTrue(complete)
        self.assertEqual(len(keys), sb.SYNTHETIC_PAGE)
        self.assertEqual(len([c for c in self.world.v2.calls if c[2] == "session.message.list"]), 1)

    def test_an_answer_with_no_cursor_and_a_full_page_still_holds(self):
        self.fill(sb.SYNTHETIC_PAGE)
        self.world.v2.page_of = lambda messages, params: copy.deepcopy(messages[:int(params["limit"])])
        _, complete = self.world.engine.delivered_keys(self.sid, EPOCH - 60)
        self.assertFalse(complete)


@unittest.skipUnless(NODE, "node is not installed: the fleet-hooks plugin tests need it (skipped, not passed)")
class TestFleetHooksShellHook(Base):
    """The plugin puts the signing gh shim first on PATH for every shell command, without rewriting the command."""

    def setUp(self):
        super().setUp()
        script = self.home / "shell-harness.mjs"
        script.write_text(HARNESS % {"url": (FLEET_HOOKS / "index.js").resolve().as_uri(), "body": SHELL_HOOK_CASES})
        done = subprocess.run([NODE, str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.r = json.loads(done.stdout.strip().splitlines()[-1])

    def test_the_shim_dir_goes_first_and_the_command_is_untouched(self):
        self.assertEqual(self.r["prepended"], {"path": "/kit/shims:/usr/bin:/bin", "keep": "1",
                                               "command": "gh issue comment 2 --body hi"})

    def test_it_is_listed_once_however_often_the_hook_runs(self):
        self.assertEqual(self.r["once-only"], "/kit/shims:/usr/bin:/bin")

    def test_a_spec_with_no_path_or_no_env_still_gets_the_shims(self):
        self.assertEqual((self.r["no-path"], self.r["no-env"]), ("/kit/shims", "/kit/shims"))

    def test_the_specs_original_env_object_is_not_mutated_and_junk_or_a_frozen_spec_is_survived(self):  # noqa
        self.assertEqual(self.r["input-env-untouched"], "/x")
        self.assertTrue(self.r["junk-ok"])
        self.assertEqual(self.r["frozen-ok"], "/x", "a spec that cannot be changed runs as it was")

    def test_it_registers_only_for_an_absolute_shims_path_and_only_when_v2_has_a_shell_service(self):
        self.assertEqual(self.r["shimsOf"], ["/abs/shims", None, None])
        self.assertEqual(self.r["registration"], {"reg": [["create.before", "function"]], "noReg": []})


@unittest.skipUnless(NODE, "node is not installed: the fleet-hooks plugin tests need it (skipped, not passed)")
class TestFleetHooksPlugin(Base):
    def run_harness(self, body, index=None):
        source = Path(index or FLEET_HOOKS / "index.js")
        script = self.home / "harness.mjs"
        script.write_text(HARNESS % {"url": source.resolve().as_uri(), "body": body})
        done = subprocess.run([NODE, str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout.strip().splitlines()[-1])

    def setUp(self):
        super().setUp()
        self.results = self.run_harness(HARNESS_CASES)

    def effect(self, name):
        return self.results[name]["effect"], self.results[name].get("message")

    def test_a_stricter_reply_is_applied_with_its_reason(self):
        self.assertEqual(self.effect("tighten-allow-to-ask"), ("ask", "Needs your yes"))
        self.assertEqual(self.effect("tighten-allow-to-deny"), ("deny", "Denied"))
        self.assertEqual(self.effect("tighten-ask-to-deny"), ("deny", "Denied"))

    def test_a_reply_that_is_not_stricter_is_never_applied(self):
        self.assertEqual(self.effect("never-loosen-ask-to-allow"), ("ask", None))
        self.assertEqual(self.effect("never-loosen-deny-to-ask"), ("deny", None))
        self.assertEqual(self.effect("same-ask-changes-nothing"), ("ask", None))

    def test_a_hung_child_is_killed_and_the_configured_outcome_stands(self):
        result = self.results["timeout-keeps-configured"]
        self.assertEqual((result["effect"], result.get("message"), result["killed"]), ("allow", None, "SIGKILL"))
        self.assertLess(result["ms"], 1000)

    def test_every_unusable_reply_leaves_the_configured_outcome(self):
        for name in ("garbage-keeps-configured", "bad-outcome-keeps-configured", "no-line-keeps-configured",
                     "spawn-error-keeps-configured", "spawn-throws-keeps-configured"):
            with self.subTest(case=name):
                self.assertEqual(self.effect(name), ("allow", None))

    def test_input_without_a_session_spawns_nothing(self):
        self.assertEqual(self.effect("bad-input-spawns-nothing"), ("allow", None))

    def test_the_request_and_the_spawn(self):
        self.assertEqual(self.results["request"], {"sessionID": "ses_q", "tool": "shell", "arguments": "a\nb", "outcome": "ask"})
        shape = self.results["spawn-shape"]
        self.assertEqual((shape["bin"], shape["args"], shape["shell"]), ("/abs/fleet-switchboard", ["judge-tool"], False))
        self.assertEqual(shape["stdio"], ["pipe", "pipe", "ignore"])
        self.assertEqual(shape["stdin"], {"sessionID": "ses_abc", "tool": "shell", "arguments": "git push --force",
                                          "outcome": "allow"})

    def test_actions_map_to_the_cli_tool_kinds(self):
        self.assertEqual(self.results["tools"], ["shell", None, "edit", None, "webfetch", "subagent", "subagent", None, None,
                                                 None, None, None, None, None, None])

    def test_an_action_the_plugin_does_not_forward_spawns_nothing_and_keeps_the_configured_outcome(self):
        self.assertEqual(self.effect("unlisted-action-spawns-nothing"), ("allow", None))
        self.assertEqual(self.results["unlisted-spawned"], 0)

    def test_the_child_gets_a_short_allow_list_of_variables_never_the_services_whole_environment(self):
        env = self.results["child-env"]
        self.assertFalse(env["hasCanary"])
        self.assertNotIn("OPENROUTER_API_KEY", env["keys"])
        self.assertIn("FLEET_SWITCHBOARD_LAB", env["keys"])
        self.assertLessEqual(set(env["keys"]) - {"FLEET_SWITCHBOARD_LAB", "FLEET_SWITCHBOARD_UNDER_TEST",
                                                     "FLEET_SWITCHBOARD_REAL_LOCATIONS"},   # the suite's own marker (refuse the real opencode) is passed on; the guard (#1322) is active in the child, which needs the real locations
                             {"PATH", "HOME", "TMPDIR", "LANG", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_RUNTIME_DIR"})

    def test_stricter_is_strict(self):
        self.assertEqual(self.results["stricter"], [True, False, False, False, False])

    def test_the_binary_comes_from_the_environment_never_from_path(self):
        none, empty, given, bad_timeout = self.results["settings"]
        self.assertIsNone(none["bin"])
        self.assertIsNone(empty["bin"])
        self.assertEqual((given["bin"], given["timeoutMs"]), ("/abs/x", 250))
        self.assertEqual(bad_timeout["timeoutMs"], 2500)

    def test_registration_is_one_evaluate_hook_and_only_when_configured(self):
        registration = self.results["registration"]
        self.assertEqual(registration["registered"], [["evaluate", "function"]])
        self.assertEqual(registration["unregistered"], [])
        self.assertEqual((registration["id"], registration["setupIsFunction"]), ("fleet.hooks", "function"))

    def test_with_a_real_child_process(self):
        """The shipped plugin against two real scripts (no opencode, no herdr): one answers, one hangs."""
        answers = self.fake_bin("answers", "cat > /dev/null\necho '{\"outcome\":\"ask\",\"reason\":\"real\"}'\n")
        hangs = self.fake_bin("hangs", "cat > /dev/null\nexec sleep 30\n")
        body = ('const real = (bin, t) => { const h = hooks.makeHandler({ bin, timeoutMs: t });'
                ' const i = { sessionID: "ses_r", action: "shell", resources: ["x"], effect: "allow" };'
                ' const s = Date.now(); return h(i).then(() => ({ effect: i.effect, message: i.message, ms: Date.now() - s })); };'
                'results["real-answer"] = await real(%s, 5000); results["real-hang"] = await real(%s, 300);'
                % (json.dumps(str(answers)), json.dumps(str(hangs))))
        results = self.run_harness(body)
        self.assertEqual((results["real-answer"]["effect"], results["real-answer"]["message"]), ("ask", "real"))
        self.assertEqual(results["real-hang"]["effect"], "allow")
        self.assertLess(results["real-hang"]["ms"], 3000)

    def test_it_exports_the_default_definition_v2_requires(self):
        text = (FLEET_HOOKS / "index.js").read_text()
        self.assertIn("export default {", text)
        self.assertIn('id: "fleet.hooks"', text)
        package = json.loads((FLEET_HOOKS / "package.json").read_text())
        self.assertEqual(package["type"], "module")


class TestImportSchemaChecker(unittest.TestCase):
    """Each case breaks one thing v2 would refuse; the checker must name it."""

    def problems(self, change):
        info, messages = converted_body()
        location = change(info, messages, {"directory": info["location"]["directory"]})
        return sb.v2_import_problems(info, messages, location if isinstance(location, dict) else None)

    def test_the_untouched_conversion_is_clean(self):
        self.assertEqual(self.problems(lambda i, m, l: None), [])

    def test_each_malformed_case_is_rejected_and_named(self):
        cases = [
            ("session id without ses", lambda i, m, l: i.update(id="abc"), "$.info.id"),
            ("no projectID", lambda i, m, l: i.pop("projectID"), "$.info.projectID: required"),
            ("no location", lambda i, m, l: i.pop("location"), "$.info.location: required"),
            ("cost as text", lambda i, m, l: i.update(cost="1"), "$.info.cost"),
            ("tokens missing a field", lambda i, m, l: i["tokens"].pop("reasoning"), "$.info.tokens.reasoning: required"),
            ("an unknown session field", lambda i, m, l: i.update(slug="x"), "$.info.slug: not a field"),
            ("time not a number", lambda i, m, l: i["time"].update(created="now"), "$.info.time.created"),
            ("metadata not an object", lambda i, m, l: i.update(metadata=[]), "$.info.metadata"),
            ("NaN cost", lambda i, m, l: i.update(cost=float("nan")), "not plain JSON"),
            ("message id without msg_", lambda i, m, l: m[0].update(id="x"), "$.messages[0]"),
            ("message with no text", lambda i, m, l: m[0].pop("text"), "text: required"),
            ("an unknown message field", lambda i, m, l: m[0].update(role="user"), "role: not a field"),
            ("an unknown message type", lambda i, m, l: m[0].update(type="human"), "matches none"),
            ("a boolean as a time", lambda i, m, l: m[0]["time"].update(created=True), "$.messages[0].time.created"),
            ("assistant without a model", lambda i, m, l: m[1].pop("model"), "model: required"),
            ("assistant content not a list", lambda i, m, l: m[1].update(content="x"), "content"),
            ("an unknown content type", lambda i, m, l: m[1]["content"].append({"type": "image"}), "matches none"),
            ("a tool without a name", lambda i, m, l: m[1]["content"][2].pop("name"), "name: required"),
            ("an unknown tool status", lambda i, m, l: m[1]["content"][2]["state"].update(status="done"),
             "$.messages[1].content[2].state: matches none"),
            ("a completed tool with text content", lambda i, m, l: m[1]["content"][2]["state"].update(content="x"), "content"),
            ("a tool error as a bare string", lambda i, m, l: m[1]["content"][3]["state"].update(error="x"), "error"),
            ("a finish v2 does not know", lambda i, m, l: m[1].update(finish="other"), "finish"),
            ("file data that is not base64", lambda i, m, l: m[0]["files"][0].update(data="not base64!"), "data"),
            ("a file source of an unknown kind", lambda i, m, l: m[0]["files"][0].update(source={"type": "x"}), "files"),
            ("a uri source without its uri", lambda i, m, l: m[0]["files"][1].update(source={"type": "uri"}), "uri"),
            ("agents as text", lambda i, m, l: m[0].update(agents="explore"), "agents"),
            ("a repeated message id", lambda i, m, l: m[1].update(id=m[0]["id"]), "used twice"),
            ("a retry without its attempt", lambda i, m, l: m[4]["retry"].pop("attempt"), "attempt"),
            ("a location without a directory", lambda i, m, l: l.clear() or l, "directory: required"),
        ]
        for name, change, needle in cases:
            with self.subTest(case=name):
                found = self.problems(change)
                self.assertTrue(found, "accepted: %s" % name)
                self.assertTrue(any(needle in p for p in found), "%s: %s" % (name, found))

    def test_the_checker_is_independent_of_the_fakes_check_and_agrees_with_it(self):
        info, messages = converted_body()
        self.assertEqual(fake_import_problems({"info": info, "messages": messages, "location": info["location"]}), [])
        info["slug"] = "x"
        self.assertTrue(fake_import_problems({"info": info, "messages": messages}))

    def test_a_union_names_the_branch_the_tag_selects(self):
        found = self.problems(lambda i, m, l: m[1]["content"][2]["state"].update(status="completed", content="x"))
        self.assertTrue(any("$.messages[1].content[2].state.content" in p for p in found), found)


class TestCutoverRunbook(unittest.TestCase):
    def setUp(self):
        self.text = CUTOVER_DOC.read_text()

    def test_it_is_clean_of_names_and_home_paths(self):
        for number, line in enumerate(self.text.splitlines(), 1):
            self.assertIsNone(FORBIDDEN_IN_PUBLIC_TEXT.search(line), "%s:%d %s" % (CUTOVER_DOC.name, number, line))

    def test_it_has_the_sections_the_cutover_needs(self):
        for heading in ("Preconditions", "The shared-directory hazard", "Backups", "Import, one agent at a time",
                        "Start the switchboard", "Keep `fleet-heartbeat`", "Rollback", "What not to do", "Go / no-go"):
            self.assertIsNotNone(re.search(r"(?m)^#{2,3} .*%s" % re.escape(heading), self.text), heading)

    def test_it_names_the_hazards_and_the_commands(self):
        for needle in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "TMPDIR", "HOME",
                       "absolute path", "herdr plugin link", "fleet-switchboard import-v1", "--dry-run",
                       "fleet-switchboard ensure", "fleet-heartbeat", "v1_opencode", "message count",
                       "fleet-switchboard intents", "never type"):
            self.assertTrue(needle.lower() in self.text.lower(), needle)

    def test_it_has_no_keys_or_secrets(self):
        for fragment in ("sk-", "bearer ", "password=", "token="):
            self.assertNotIn(fragment, self.text.lower())

    def test_every_command_it_shows_exists(self):
        for command in re.findall(r"fleet-switchboard ([a-z0-9-]+)", self.text):
            self.assertIn(command, ("import-v1", "ensure", "status", "intents", "run", "pending", "send", "launch",
                                    "version", "poke", "intent", "remind"), command)

    def test_the_readme_links_it_in_one_line(self):
        readme = (REPO / "README.md").read_text()
        self.assertEqual(len([line for line in readme.splitlines() if "switchboard-cutover.md" in line]), 1)

