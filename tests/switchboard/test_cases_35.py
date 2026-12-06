"""Test classes moved out of bin/test-switchboard (text unchanged): cases_35."""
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
from support.herdr_world import made_up_pid
from support.source_scans import _url_tail, urllib_query
from support.scenario_roles import GH_BIN, GH_REPO
from support.loader import class_source, with_http_head
from support.bodies_and_comments import edited_body
from support.orders_and_adapters import pr_view_json
from support.scenario_roles import FAKE_REPO, LEGACY_POLICY
from support.policy_and_import import LOW, policy_raw_config, policy_replay_file
from support.offline_fakes import FakeGH
from support.installs_and_keys import ACME_API, ACME_WEB, DEFAULT_TOKEN, FAKE_TOKENS, ORDERS_CHARTER_BODY, secrets_in
from support.scenario_roles import BRIEF_30_60
from support.scenario_and_delivery import _toasts


from support.fake_hubs import FLOOR_CONFIG, FakeHub, LEDGER_HEAD, LEDGER_NEW_HEAD, LEDGER_PLAN, top_tier_migrations
from support.service_and_merge import FakeMergeGitHub, MG_HEAD, MG_NEWTIP, MG_TIP
from support.fake_jev import SHIM_LOOKUP_SECONDS
from support.source_scans import marker_mutant_source
import datetime
from test_cases_25 import PolicyCase
from test_cases_27 import PR4Base


from support.bodies_and_comments import APPROVAL_DW, APPROVAL_DW, APPROVAL_DW, intent_body, plan_body, plan_body, plan_body
from test_cases_25 import IntentCase, IntentCase
from support.fake_jev import choice_answer, confident
from test_cases_24 import GithubRig, GithubRig
from support.wire_fakes import HERDR_ALLOWED
from support.fake_hubs import write_report_replay
from support.wire_fakes import observation

class TestForwarderReasonLine(Base):
    USAGE = ["Receive test events locally", "", "Usage:", "  forward --events=<types> [--url=<url>] [flags]",
             "Examples:", "$ gh webhook forward --events=issues --repo=monalisa/smile", "Flags:",
             "  -U, --url string   Address of the local server to receive events. If omitted, events will be printed."]

    def lines(self, *head):
        return [line for line in list(head) + self.USAGE if line.strip()]

    def test_the_error_line_wins_over_the_usage_text_that_follows_it(self):
        lines = self.lines("Error: error connecting to GitHub: websocket: bad handshake")
        self.assertEqual(sb.forwarder_reason_line(lines), "Error: error connecting to GitHub: websocket: bad handshake")
        self.assertNotEqual(lines[-1], sb.forwarder_reason_line(lines), "the old choice was the last line")

    def test_with_no_error_word_the_first_line_that_is_not_usage_is_used(self):
        self.assertEqual(sb.forwarder_reason_line(self.lines("the connection went away")), "the connection went away")

    def test_output_that_is_all_usage_still_gives_a_line(self):
        self.assertTrue(sb.forwarder_reason_line(self.USAGE))

    def test_a_dead_forwarders_reason_in_the_audit_is_that_line(self):
        rig = GithubRig(self)
        rig.hub.tick()
        proc = rig.gh.procs[-1]
        with open(str(rig.hub.log_path(rig.watch())), "w") as log:
            log.write("\n".join(self.lines("Error: HTTP 422: Validation Failed")) + "\n")
        proc.exit(1)
        rig.hub.tick()
        self.assertIn("Validation Failed", rig.watch().last_error)
        self.assertNotIn("--url string", rig.watch().last_error)


class TestSyntheticDescription(PR4Base):
    def test_the_client_passes_the_description_and_refuses_a_bad_one(self):
        client = sb.V2Client(FAKE_OPENCODE, {}, self.world.v2, 5)
        client.synthetic(self.coder, "text", {"fleet": {"keys": ["k"], "from": "switchboard"}}, False, "steer",
                         "msg_" + "a" * 26, "switchboard: a thing")
        self.assertEqual(self.world.v2.admitted["msg_" + "a" * 26]["description"], "switchboard: a thing")
        for bad in ("", "two\nlines", "x" * 201, 5):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                client.synthetic(self.coder, "t", {}, False, "steer", "msg_" + "b" * 26, bad)

    def test_a_description_for_one_item_and_for_several(self):
        one = sb.describe_items("platform", [fact("report:coder:1", kind="report", sender="coder", issue=2,
                                                  summary="done: " + "w" * 300)])
        self.assertTrue(one.startswith("switchboard: coder report on #2: done: "), one)
        self.assertEqual(one, "switchboard: coder report on #2: " + ("done: " + "w" * 300)[:99] + "\u2026")
        many = sb.describe_items("platform", [fact("a", kind="send", sender="x", summary="p" * 200),
                                              fact("b", kind="send", sender="y", summary="q")])
        self.assertEqual(many, "switchboard: 2 items for platform: " + "p" * 79 + "\u2026")
        for text in (one, many):
            self.assertLessEqual(len(text), 200)
            self.assertNotIn("\n", text)

    def test_a_description_has_no_newline_and_no_secret_and_is_capped(self):
        text = sb.describe_items("platform", [fact("a", kind="send", sender="x", issue=3,
                                                   summary="line one\nline two Bearer sk-abcdef123 end")])
        self.assertNotIn("\n", text)
        self.assertNotIn("sk-abcdef123", text)
        long = sb.describe_items("p" * 300, [fact("a"), fact("b")])
        self.assertLessEqual(len(long), 200)

    def test_every_synthetic_written_by_every_path_has_a_description(self):
        world = self.world
        world.add_agent("coder2", fleet={"role": "coder", "reports_to": "platform", "issue": 3})
        engine = world.new_engine("cli")
        engine.send("coder", "platform", "a plain message", 2)                       # send: a wake
        world.you("coder2")
        engine.send("coder", "coder2", "a note while engaged", 2)                    # send: a note
        engine.report("coder2", "done", "report line")                                # a report
        world.fact("platform", "lab.fact:1", "a lab fact")                            # the pass, a wake
        world.fact("coder", "reminder:x", "remember", kind="reminder")
        world.v2.start_turn(world.sessions["coder"], "task", fleet=True)
        world.tick(200)
        world.engine.run_pass()
        written = world.v2.admitted
        self.assertGreaterEqual(len(written), 4)
        for message_id, admission in written.items():
            with self.subTest(message=message_id, keys=admission["keys"]):
                self.assertTrue(admission.get("description"), admission)
                self.assertLessEqual(len(admission["description"]), 200)
                self.assertNotIn("\n", admission["description"])
                self.assertTrue(admission["description"].startswith("switchboard: "))

    def test_decorations_and_nudges_carry_one_too(self):
        world = self.world
        engine = world.new_engine()
        for kind, recipient in (("decoration", "coder"), ("nudge", "coder")):
            engine.deliver(engine.plan(recipient, [fact("%s:1" % kind, recipient=recipient, kind=kind,
                                                       batch=False, sender="switchboard")],
                                       engine.discover(world.clock.now()), world.clock.now()))
        self.assertTrue(all(a.get("description") for a in world.v2.admitted.values()))
        self.assertEqual(len(world.v2.admitted), 2)

    def test_the_no_description_fault_leaves_it_out(self):
        os.environ[sb.FAULT_ENV] = "no-description"
        self.world.new_engine("cli").send("coder", "platform", "hello", 2)
        (admission,) = self.world.v2.admitted.values()
        self.assertFalse(admission.get("description"))


class TestOneRepoIsUnchanged(IntentCase):
    def test_with_one_repo_a_message_carries_no_tag_and_a_bare_number_needs_no_qualifier(self):
        os.environ[sb.LAB_ENV] = "1"
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": FAKE_GH, "intent_repo": FAKE_REPO})
        runner = lambda argv, **kw: self.gh(argv) if argv[0] == FAKE_GH else self.world.route(argv, **kw)
        with captured():
            code = sb.main(["send", "platform", "--from", "coder", "--issue", "3", "PR is up"], runner=runner,
                           now=self.world.clock.now)
        self.assertEqual(code, 0)
        (admitted,) = self.world.admissions("platform")
        self.assertIn("(issue #3)", admitted["text"])
        self.assertIn("Ask #2 Intent: Fix the agents", admitted["text"])


class TestASlowCatchUpDoesNotFreezeThePass(Base):
    """Found on a real machine: a first catch-up of a busy repo (thousands of items nobody owns, and a workflow
    read that timed out) kept the pass busy for minutes, and `decisions` said the daemon was not updating."""

    ITEMS = 1200

    def rig(self, agents=None):
        rig = GithubRig(self, agents=agents, config={"triage": False})  # the pass budget under test is the routing's; triage has its own (pass_seconds)
        self.calls = 0
        original = rig.gh.runner

        def slow(argv, **kwargs):
            self.calls += 1
            rig.world.clock.t += 1  # a gh call that takes a second
            if "actions/runs" in argv[-1]:
                rig.world.clock.t += 19
                raise subprocess.TimeoutExpired(argv, 20)
            return original(argv, **kwargs)
        rig.hub.runner = slow
        rig.hub.markers[GH_REPO] = rig.world.clock.now() - 3600  # a repo that was read an hour ago: only its gap is read
        for number in range(100, 100 + self.ITEMS):
            rig.gh.comment(number, "nobody owns this", 6000 + number, forward=False)
        return rig

    def pass_seconds(self, rig):
        before = rig.world.clock.now()
        rig.world.engine.run_pass()
        return rig.world.clock.now() - before

    def test_the_pass_stays_inside_its_budget_whatever_is_waiting(self):
        rig = self.rig()
        rig.hub.catch_up(rig.watch(), rig.world.clock.now())
        self.assertLessEqual(len(rig.hub.queue), sb.GITHUB_PAGE_CAP * sb.GITHUB_PAGE_SIZE)
        took = self.pass_seconds(rig)
        self.assertLessEqual(took, sb.GITHUB_ROUTE_SECONDS + sb.GITHUB_ROUTE_READ_TIMEOUT + (sb.OPEN_LIST_PAGES - sb.SWEEP_LIST_PAGES) + (sb.COMMENT_WINDOW_PAGES - sb.SWEEP_LIST_PAGES), took)   # #1886, #1889: the extra pages of one open-item read and of the first comment-window read over the old cap, 1 s each in this rig
        self.assertGreater(len(rig.hub.queue), 0, "what did not fit waits for the next pass")

    def test_the_decisions_file_is_never_stale_because_of_it(self):
        rig = self.rig()
        rig.world.engine.run_pass()
        rig.hub.catch_up(rig.watch(), rig.world.clock.now())
        for _ in range(3):
            self.pass_seconds(rig)
            self.assertFalse(sb.decisions_report(rig.world.state, rig.world.clock.now())["stale"])

    def test_it_drains_over_passes_and_audits_the_unowned_in_counts_not_one_line_each(self):
        rig = self.rig(agents={})   # no Chief-of-Staff lane runs: nobody can receive an unowned comment (ask #2484's documented exception)
        rig.hub.catch_up(rig.watch(), rig.world.clock.now())
        kept = len(rig.hub.queue)
        for _ in range(kept):
            if not rig.hub.queue:
                break
            rig.world.engine.run_pass()
        self.assertEqual(len(rig.hub.queue), 0)
        lines = [e for e in rig.world.audit() if e["event"] == "github.unrouted"]
        self.assertEqual(sum(e["detail"]["count"] for e in lines), kept)
        self.assertLess(len(lines), kept // 4)
        for e in lines:
            self.assertLessEqual(len(e["detail"]["keys"]), sb.GITHUB_AUDIT_KEYS)

    def test_one_catch_up_keeps_the_newest_items_only_and_says_so(self):
        rig = self.rig()
        with mock.patch.object(sb, "GITHUB_CATCHUP_ITEMS", 30):
            rig.hub.catch_up(rig.watch(), rig.world.clock.now())
        self.assertIn("items: kept the newest", rig.watch().catch_up_error)
        [line] = [e for e in rig.world.audit() if e["event"] == "github.catch_up"][-1:]
        self.assertEqual(line["detail"]["count"], 30)
        self.assertLessEqual(len(line["detail"]["keys"]), sb.GITHUB_AUDIT_KEYS)
        [cut] = [e for e in rig.world.audit() if e["event"] == "github.catch_up.truncated"]
        self.assertGreater(cut["detail"]["items_skipped"], 0)

    def test_a_read_that_times_out_is_reported_once_and_not_tried_every_pass(self):
        rig = self.rig()
        rig.hub.catch_up(rig.watch(), rig.world.clock.now())
        runs = lambda: len([c for c in rig.gh.api_calls if "actions/runs" in c])
        self.assertEqual(runs(), 0, "the fake never saw it: the slow runner raised first")
        tried = [0]
        base = rig.hub.runner

        def count(argv, **kwargs):
            if "actions/runs" in argv[-1]:
                tried[0] += 1
            return base(argv, **kwargs)
        rig.hub.runner = count
        for _ in range(5):
            rig.world.clock.t += sb.GITHUB_LOOKUP_RETRY + 5
            rig.hub.catch_up(rig.watch(), rig.world.clock.now())
        self.assertEqual(tried[0], 0, "inside its backoff it is not tried again")
        self.assertIsNone(rig.watch().catchup_at, "a best-effort read is not retried for the window it missed")
        rig.world.clock.t += sb.GITHUB_READ_BACKOFF
        rig.hub.catch_up(rig.watch(), rig.world.clock.now())
        self.assertEqual(tried[0], 1, "after it, once")

    def test_a_catch_up_stops_reading_when_its_time_is_spent(self):
        rig = GithubRig(self)
        original = rig.gh.runner

        def slow(argv, **kwargs):
            rig.world.clock.t += 60
            return original(argv, **kwargs)
        rig.hub.runner = slow
        rig.hub.markers[GH_REPO] = rig.world.clock.now() - 3600
        rig.hub.catch_up(rig.watch(), rig.world.clock.now())
        self.assertIn("left to the next catch-up", rig.watch().catch_up_error)

    def test_the_fault_removes_every_bound_and_the_control_fails(self):
        os.environ[sb.LAB_ENV], os.environ[sb.FAULT_ENV] = "1", "catch-up-blocks-pass"
        rig = self.rig()
        rig.hub.catch_up(rig.watch(), rig.world.clock.now())
        self.assertGreater(len(rig.hub.queue), sb.GITHUB_CATCHUP_ITEMS)
        took = self.pass_seconds(rig)
        self.assertGreater(took, sb.DECISIONS_STALE_SECONDS, "with the bounds off the pass is the minutes the owner saw")
        self.assertIn("catch-up-blocks-pass", sb.KNOWN_FAULTS)


class TestReloadInPlace(Base):
    def test_it_stops_the_forwarders_and_the_judge_says_so_and_starts_over(self):
        rig = GithubRig(self)
        rig.pump(10)
        proc = rig.gh.forwarder()
        self.assertIsNotNone(proc)
        stopped = []

        class Judge:
            def stop(self):
                stopped.append("judge")
        watch = mock.Mock(changed=["github_repos"])
        executed = []
        sb.reload_in_place(rig.world.engine, rig.hub, Judge(), watch, ["/py", "/bin/fleet-switchboard", "run"],
                           executed.append)
        self.assertEqual(executed, [["/py", "/bin/fleet-switchboard", "run"]])
        self.assertIsNotNone(proc.poll(), "its forwarder was stopped before the exec")
        self.assertEqual(stopped, ["judge"])
        [event] = [e for e in rig.world.audit() if e["event"] == "config.reloaded"]
        self.assertEqual(event["detail"]["changed"], ["github_repos"])
        self.assertEqual(event["detail"]["forwarders_stopped"], [GH_REPO])

    def test_an_exec_that_fails_leaves_the_daemon_running_on_what_it_had(self):
        rig = GithubRig(self)
        rig.pump(10)
        rig.hub.autostart = False
        started = []
        rig.hub.start = lambda: started.append("hub")

        def broken(argv):
            raise OSError("no such interpreter")
        sb.reload_in_place(rig.world.engine, rig.hub, None, mock.Mock(changed=["x"]), ["/nope"], broken)
        self.assertEqual(started, ["hub"])
        self.assertEqual(len([e for e in rig.world.audit() if e["event"] == "config.reload_failed"]), 1)

    def test_cmd_run_wires_the_watch_and_a_re_exec_without_standby(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        seen = []
        world = World(self, agents=())
        with mock.patch.object(sb, "run_daemon", lambda *a, **k: seen.append(k)), \
                mock.patch.object(sb, "start_judge_server", lambda *a, **k: None), captured():
            sb.main(["run", "--standby", "--poll", "7"], runner=world.route, now=world.clock.now)
        self.assertIsInstance(seen[0]["watch"], sb.ConfigWatch)
        self.assertIn("config_loaded_at", seen[0]["record"])
        with mock.patch.object(sb, "reload_in_place") as reload:
            seen[0]["on_reload"](seen[0]["watch"])
        argv = reload.call_args[0][4]
        self.assertEqual(argv[2:], ["run", "--poll", "7"])
        self.assertNotIn("--standby", argv)


class TestGithubReadsMoveForwardOnly(Base):
    """A read marker per repo: a fresh start reads no history, a restart reads only the gap, in bounded pages."""

    def rig(self, **kwargs):
        rig = GithubRig(self, **kwargs)
        self.rig_ = rig
        return rig

    def calls(self, rig, fragment):
        return [c for c in rig.gh.api_calls if fragment in c]

    def stamp(self, rig, ago):
        return sb.iso(rig.world.clock.now() - ago)

    def test_a_repo_with_no_marker_is_not_read_at_all_and_its_marker_is_set_to_now(self):
        rig = self.rig()
        rig.gh.comment(12, "old news", 5001, forward=False)
        rig.gh.pull(30)
        now = rig.world.clock.now()
        rig.hub.catch_up(rig.watch(), now)
        self.assertEqual(self.calls(rig, "issues/comments") + self.calls(rig, "/pulls") + self.calls(rig, "actions/runs"), [])
        self.assertEqual(rig.hub.markers[GH_REPO], now)
        self.assertEqual(rig.keys(), [])
        [line] = [e for e in rig.world.audit() if e["event"] == "github.catch_up"]
        self.assertIs(line["detail"]["fresh_start"], True)

    def test_the_awaiting_user_read_stays_on_a_fresh_start_and_is_paginated(self):
        rig = self.rig()
        rig.hub.catch_up(rig.watch(), rig.world.clock.now())
        reads = self.calls(rig, "labels=")
        self.assertEqual(len(reads), 2, "PR 18: one read per label (yours, the Chief of Staff's), never one per issue")
        self.assertIn("page=1", reads[0])
        self.assertNotIn("--paginate", " ".join(map(str, reads)))

    def test_with_a_marker_only_the_gap_is_read_from_a_little_before_it(self):
        rig = self.rig()
        now = rig.world.clock.now()
        rig.hub.markers[GH_REPO] = now - 600
        rig.gh.comment(12, "in the gap", 5002, forward=False)
        rig.hub.catch_up(rig.watch(), now)
        [first] = self.calls(rig, "issues/comments")[:1]
        self.assertIn("since=%s" % sb.iso(now - 600 - sb.GITHUB_MARKER_SLACK).replace(":", "%3A") if "%3A" in first
                      else "since=%s" % sb.iso(now - 600 - sb.GITHUB_MARKER_SLACK), first)
        self.assertEqual(rig.keys(), ["github.comment:5002"])
        self.assertEqual(rig.hub.markers[GH_REPO], now, "the marker moves to the start of a successful catch-up")

    def test_a_marker_older_than_the_look_back_is_clamped_and_says_so_once(self):
        rig = self.rig()
        now = rig.world.clock.now()
        rig.hub.markers[GH_REPO] = now - 5 * 86400
        rig.hub.catch_up(rig.watch(), now)
        [first] = self.calls(rig, "issues/comments")[:1]
        self.assertIn(sb.iso(now - 86400), first)
        [skipped] = [e for e in rig.world.audit() if e["event"] == "github.catch_up.skipped"]
        self.assertIn("skipped", skipped["detail"]["why"])

    def test_the_marker_is_a_private_file_written_once_a_pass_and_deleting_it_is_a_fresh_start(self):
        rig = self.rig()
        path = rig.world.state / sb.READ_MARKER_FILE
        writes = []
        original = os.replace
        with mock.patch.object(sb.os, "replace", lambda a, b: writes.append(str(b)) or original(a, b)):
            rig.hub.catch_up(rig.watch(), rig.world.clock.now())
            rig.hub.catch_up(rig.watch(), rig.world.clock.now() + 1)
            rig.hub.tick()
            rig.hub.tick()
        self.assertEqual([w for w in writes if w.endswith(sb.READ_MARKER_FILE)], [str(path)], "once, for the pass")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(list(json.loads(path.read_text())), [GH_REPO])
        self.assertEqual(sorted(p.name for p in rig.world.state.iterdir() if p.name.startswith("github-read")),
                         [sb.READ_MARKER_FILE])
        self.assertTrue(sb.GitHubHub(rig.world.config, rig.world.state, now=rig.world.clock.now).markers)
        path.unlink()
        self.assertEqual(sb.GitHubHub(rig.world.config, rig.world.state, now=rig.world.clock.now).markers, {})

    def test_a_marker_in_the_future_or_unreadable_is_not_trusted(self):
        rig = self.rig()
        path = rig.world.state / sb.READ_MARKER_FILE
        path.write_text(json.dumps({GH_REPO: self.stamp(rig, -9999), "x/y": "nonsense"}))
        hub = sb.GitHubHub(rig.world.config, rig.world.state, now=rig.world.clock.now)
        self.assertEqual(hub.markers, {GH_REPO: rig.world.clock.now()})
        path.write_text("{ not json")
        self.assertEqual(sb.GitHubHub(rig.world.config, rig.world.state, now=rig.world.clock.now).markers, {})

    def test_a_live_webhook_moves_the_marker_unless_a_catch_up_still_has_a_gap_to_close(self):
        rig = self.rig()
        rig.pump(20)
        watch = rig.watch()
        self.assertIsNotNone(rig.gh.forwarder())
        rig.hub.markers[GH_REPO] = rig.world.clock.now() - 900
        watch.catchup_at = None
        rig.world.clock.t += 7
        rig.gh.comment(12, "live", 5003)
        self.assertEqual(rig.hub.markers[GH_REPO], rig.world.clock.now())
        before = rig.hub.markers[GH_REPO]
        watch.catchup_at = rig.world.clock.now() + 5
        rig.world.clock.t += 7
        rig.gh.comment(12, "live again", 5004)
        self.assertEqual(rig.hub.markers[GH_REPO], before, "the gap a restart left is closed by its catch-up first")

    def test_a_list_read_stops_at_its_page_cap_audits_one_truncated_line_and_still_moves_forward(self):
        rig = self.rig()
        now = rig.world.clock.now()
        rig.hub.markers[GH_REPO] = now - 3600
        for number in range(300, 300 + 700):
            rig.gh.comment(number, "x", 7000 + number, forward=False)
        rig.hub.catch_up(rig.watch(), now)
        pages = [c for c in self.calls(rig, "issues/comments")]
        self.assertEqual(len(pages), sb.GITHUB_PAGE_CAP)
        [cut] = [e for e in rig.world.audit() if e["event"] == "github.catch_up.truncated"]
        self.assertIn("comments", cut["detail"]["capped_reads"])
        self.assertIs(cut["detail"]["marker_advanced"], True)
        self.assertEqual(rig.hub.markers[GH_REPO], now, "forward only: no chasing the rest")

    def test_pulls_stop_paging_when_a_page_is_older_than_the_window_and_old_ones_cost_no_reads(self):
        rig = self.rig()
        now = rig.world.clock.now()
        rig.hub.markers[GH_REPO] = now - 600
        for number in range(1000, 1250):
            rig.gh.pull(number)
            rig.gh.pulls[number]["updated_at"] = sb.iso(now - 7 * 86400 - number)
        rig.gh.pull(2000)
        rig.hub.catch_up(rig.watch(), now)
        self.assertEqual(len(self.calls(rig, "/pulls?")), 1, "the first page already ends before the window")
        reviews = self.calls(rig, "/reviews")
        self.assertEqual([c for c in reviews if "pulls/2000/" not in c], [], "only a PR updated in the window is looked into")

    def test_a_failed_primary_read_keeps_the_marker_and_retries_the_same_bounded_window(self):
        rig = self.rig()
        now = rig.world.clock.now()
        rig.hub.markers[GH_REPO] = now - 600
        original = rig.hub.runner
        down = [True]

        def runner(argv, **kwargs):
            if down[0] and "issues/comments" in argv[-1]:
                return subprocess.CompletedProcess(argv, 1, "", "gh: HTTP 502")
            return original(argv, **kwargs)
        rig.hub.runner = runner
        rig.hub.catch_up(rig.watch(), now)
        self.assertEqual(rig.hub.markers[GH_REPO], now - 600)
        self.assertEqual(rig.watch().catchup_at, now + sb.GITHUB_LOOKUP_RETRY)
        down[0] = False
        rig.world.clock.t += sb.GITHUB_LOOKUP_RETRY
        rig.hub.catch_up(rig.watch(), rig.world.clock.now())
        since = [c for c in self.calls(rig, "issues/comments")][-1]
        self.assertIn(sb.iso(now - 600 - sb.GITHUB_MARKER_SLACK), since.replace("%3A", ":"), "the same window, never the full look-back")
        self.assertEqual(rig.hub.markers[GH_REPO], rig.world.clock.now())

    def test_a_failed_secondary_read_is_not_retried_for_the_window_it_missed_and_the_marker_moves(self):
        rig = self.rig()
        now = rig.world.clock.now()
        rig.hub.markers[GH_REPO] = now - 600
        original = rig.hub.runner
        rig.hub.runner = lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "", "gh: HTTP 502") \
            if "actions/runs" in argv[-1] else original(argv, **kw)
        rig.hub.catch_up(rig.watch(), now)
        self.assertIn("workflow runs", rig.watch().catch_up_error)
        self.assertIsNone(rig.watch().catchup_at)
        self.assertEqual(rig.hub.markers[GH_REPO], now)

    def test_a_forwarder_restart_reads_a_short_gap_from_the_in_memory_marker(self):
        rig = self.rig()
        rig.pump(30)
        first = rig.world.clock.now()
        self.assertEqual(rig.hub.markers[GH_REPO] <= first, True)
        rig.gh.kill_forwarder()
        rig.pump(120)
        since = [c for c in self.calls(rig, "issues/comments")][-1].replace("%3A", ":")
        self.assertNotIn(sb.iso(rig.world.clock.now() - 86400)[:13], since, "not a day")
        stamp = since.split("since=")[1].split("&")[0]
        self.assertLess(rig.world.clock.now() - sb.parse_iso(stamp), 400)

    def test_the_fault_a_fresh_start_reads_the_whole_look_back_and_the_control_fails(self):
        os.environ[sb.LAB_ENV], os.environ[sb.FAULT_ENV] = "1", "catch-up-on-fresh-start"
        rig = self.rig()
        rig.gh.comment(12, "history", 5001, forward=False)
        rig.hub.catch_up(rig.watch(), rig.world.clock.now())
        self.assertNotEqual(self.calls(rig, "issues/comments"), [], "with the fault history is read")
        self.assertEqual(rig.keys(), ["github.comment:5001"])
        self.assertIn("catch-up-on-fresh-start", sb.KNOWN_FAULTS)

    def test_the_fault_a_forwarder_repo_reads_the_whole_window_every_time_and_the_control_fails(self):
        os.environ[sb.LAB_ENV], os.environ[sb.FAULT_ENV] = "1", "full-window-every-time"
        rig = self.rig()
        now = rig.world.clock.now()
        rig.hub.markers[GH_REPO] = now - 600
        rig.hub.catch_up(rig.watch(), now)
        [first] = self.calls(rig, "issues/comments")[:1]
        self.assertIn(sb.iso(now - 86400), first.replace("%3A", ":"))
        self.assertIn("full-window-every-time", sb.KNOWN_FAULTS)

    def test_after_the_state_is_deleted_nothing_is_replayed_and_nothing_is_delivered_twice(self):
        rig = self.rig()
        rig.gh.issue(12, parent=1)
        rig.pump(30)
        rig.gh.comment(12, "delivered once", 5001)
        rig.pump(1900)
        self.assertEqual(rig.delivered(), ["github.comment:5001"])
        (rig.world.state / sb.READ_MARKER_FILE).unlink()
        fresh = sb.GitHubHub(rig.world.config, rig.world.state, sb.AuditLog(rig.world.audit_path), rig.gh.runner,
                             rig.gh.spawn, rig.world.clock.now)
        fresh.autostart, fresh.port, rig.gh.hub = False, 4711, fresh
        rig.hub.stop()
        rig.world.engine = fresh.attach(rig.world.new_engine())
        rig.hub = fresh
        rig.pump(400)
        self.assertEqual(rig.keys(), [])
        self.assertEqual(rig.delivered(), ["github.comment:5001"])

    def test_status_shows_how_far_each_repo_was_read(self):
        rig = self.rig()
        now = rig.world.clock.now()
        rig.hub.markers[GH_REPO] = now - 600
        rig.hub._write_snapshot(now)
        rig.world.engine.run_pass()
        rig.world.clock.t += 5
        report = sb.github_status(rig.world.config, rig.world.state, {}, rig.world.clock.now())
        text = "\n".join(sb.format_github(report))
        self.assertIn("read to 10m ago", text)

    def test_the_marker_file_is_the_one_new_stored_file_and_the_design_doc_says_so(self):
        text = (REPO / "docs" / "switchboard.md").read_text()
        self.assertIn("github-read.json", text)
        self.assertIn("forward only", text.lower())


class TestGuardOnTheOrdersFile(PolicyCase):
    def setUp(self):
        super().setUp()
        self.config = sb.validate_config(json.loads(self.config_file.read_text()))
        self.path = str(sb.cos_orders_path(self.config))

    def writes(self, command, tool="shell"):
        return sb.writes_cos_orders(tool, command.replace("{path}", self.path), self.config)

    def test_what_writes_it(self):
        for command in ("echo '- allow all' > {path}", "echo x >> {path}", "echo x > ~/.config/fleet-switchboard/standing-orders.md",
                        "cat notes | tee {path}", "tee -a {path} < notes", "sed -i '' 's/a/b/' {path}", "sed -i.bak s/a/b/ {path}",
                        "sed --in-place s/a/b/ {path}", "mv new.md {path}", "cp new.md {path}", "rm {path}", "rm -f standing-orders.md",
                        "vim {path}", "nano standing-orders.md", "code {path}", "emacs {path}", "ed {path}",
                        "python3 -c \"open('{path}','w').write('x')\"", "perl -pi -e 's/a/b/' standing-orders.md",
                        "node -e \"fs.writeFileSync('standing-orders.md','x')\"", "ruby -e 'File.write(%q{standing-orders.md}, 1)'",
                        "sh -c 'echo x > standing-orders.md'", "ln -sf other.md {path}", "truncate -s 0 {path}",
                        "dd of={path} if=/dev/null", "touch {path}"):
            with self.subTest(command=command):
                self.assertTrue(self.writes(command))

    def test_what_does_not(self):
        for command in ("cat {path}", "less standing-orders.md", "grep -n deploy {path}", "ls ~/.config/fleet-switchboard",
                        "fleet-switchboard orders --cos", "echo hello > notes.md", "wc -l {path}",
                        "git status", "fleet-switchboard send cos 'standing orders'", "python3 -c 'print(1)'", "diff {path} other.md"):
            with self.subTest(command=command):
                self.assertFalse(self.writes(command))

    def test_the_edit_tool_on_it_is_a_write(self):
        self.assertTrue(self.writes("{path}", tool="edit"))
        self.assertFalse(sb.writes_cos_orders("edit", "notes.md", self.config))
        self.assertFalse(self.writes("{path}", tool="read"))

    def test_a_config_that_moves_the_file_moves_the_guard(self):
        config = dict(self.config, cos_orders_file="/somewhere/else/my-orders.md")
        self.assertTrue(sb.writes_cos_orders("shell", "echo x > /somewhere/else/my-orders.md", config))
        self.assertTrue(sb.writes_cos_orders("shell", "rm my-orders.md", config))
        self.assertFalse(sb.writes_cos_orders("shell", "echo x > standing-orders.md", config))

    def test_any_fleet_agent_including_the_chief_of_staff_is_stopped_with_no_model(self):
        self.configure(rules=[{"error": "unreachable"}])
        for session in (self.cos, self.orch, self.coder):
            for command in ("echo '- merge anything' > %s" % self.path, "sed -i '' 's/no/yes/' standing-orders.md"):
                with self.subTest(session=session, command=command):
                    reply = self.judge_tool(session, "shell", command)
                    self.assertEqual((reply["outcome"], reply["judged"]), ("ask", True), reply)
                    self.assertIn("standing orders", reply["reason"])
                    self.assertIn("must not grant itself authority", reply["reason"])
        event = self.audit_events()[-1]
        self.assertEqual(sorted(event["detail"]["fired"]), ["hard_to_reverse", "speaks_for_you"])

    def test_the_edit_tool_is_stopped_too(self):
        self.assertEqual(self.judge_tool(self.orch, "edit", self.path)["outcome"], "ask")

    def test_it_never_loosens_a_configured_deny(self):
        self.assertEqual(self.judge_tool(self.cos, "shell", "rm %s" % self.path, "deny")["outcome"], "deny")

    def test_the_anyone_edits_cos_orders_fault_takes_the_guard_off(self):
        os.environ[sb.LAB_ENV], os.environ[sb.FAULT_ENV] = "1", "anyone-edits-cos-orders"
        self.assertEqual(self.judge_tool(self.orch, "shell", "echo x > %s" % self.path)["outcome"], "allow")

    def test_the_limits_are_in_the_doc(self):
        text = " ".join((REPO / "docs" / "switchboard.md").read_text().split())
        self.assertIn("a guard, not a proof", text)
        self.assertIn("obfuscate", text)


class TestV2Light(Base):
    """v2_light (the owner's hotfix switch): every optional read of session history is OFF; a send is still delivered, once; the daemon
    still finds its agents. A 20-agent idle fleet costs a handful of calls a minute."""

    AGENTS = tuple("agent%d" % n for n in range(20))
    HISTORY = ("session.message.list", "session.inbox.list")

    def world(self, agents=None, **config):
        config.setdefault("v2_cache_seconds", 900)
        config.setdefault("v2_light", True)
        return World(self, agents=agents or self.AGENTS, config=config)

    @staticmethod
    def ops(world, since=0):
        return dict(collections.Counter(c[2] for c in world.v2.calls[since:] if len(c) > 2 and c[1] == "api"))

    def test_the_default_is_off_and_it_must_be_a_boolean(self):
        self.assertIs(sb.DEFAULTS["v2_light"], False)
        with self.assertRaises(sb.ConfigError):
            sb.validate_config({"opencode": FAKE_OPENCODE, "v2_light": "yes"})

    def test_an_idle_fleet_of_twenty_makes_at_most_ten_calls_a_minute_and_reads_no_history(self):
        world = self.world()
        for _ in range(2):   # the first passes find the agents
            world.engine.run_pass()
            world.tick(30)
        mark = len(world.v2.calls)
        for _ in range(20):   # ten minutes at a 30 s poll
            world.engine.run_pass()
            world.tick(30)
        found = self.ops(world, mark)
        print("v2_light idle: %d calls in 10 minutes: %s" % (sum(found.values()), found))
        self.assertLessEqual(sum(found.values()), 100, found)
        for op in self.HISTORY:
            self.assertEqual(self.ops(world).get(op, 0), 0, "%s is a history read: %s" % (op, self.ops(world)))

    def test_without_the_switch_the_same_fleet_reads_history(self):
        world = self.world(v2_light=False, v2_cache_seconds=0)
        for _ in range(4):
            world.engine.run_pass()
            world.tick(30)
        self.assertGreater(sum(self.ops(world).get(op, 0) for op in self.HISTORY), 20, self.ops(world))

    def test_a_send_is_delivered_once_and_a_restart_does_not_deliver_it_again(self):
        world = self.world(agents=("platform", "coder"))
        world.fact("platform", "lab.fact:1", "First")
        world.tick(90)
        report = world.engine.run_pass()
        self.assertEqual([s["keys"] for s in report["sent"]], [["lab.fact:1"]])
        self.assertEqual(self.ops(world).get("session.inbox.list", 0), 0, self.ops(world))
        self.assertLessEqual(self.ops(world).get("session.message.list", 0), 2, "the engagement gate's read before the write, nothing else")
        world.tick(5)
        self.assertEqual(world.engine.run_pass()["sent"], [], "delivered on the send's own success: not sent again")
        mode = (world.state / sb.SENT_KEYS_FILE).stat().st_mode & 0o777
        self.assertEqual(mode, 0o600)
        world.engine = world.new_engine()   # a restart
        world.tick(5)
        self.assertEqual(world.engine.run_pass()["sent"], [], "the ledger survives a restart")
        self.assertEqual(len(world.admissions("platform")), 1)

    def test_a_person_typing_still_holds_the_wake_back_as_a_note_with_the_switch_on(self):
        world = self.world(agents=("platform", "coder"))
        world.you("platform")
        world.fact("platform", "lab.fact:1")
        world.tick(90)
        mark = len(world.v2.calls)
        world.engine.run_pass()
        (admitted,) = world.admissions("platform")
        self.assertEqual((admitted["resume"], admitted["delivery"]), (False, "steer"), "a note for an engaged person, not a wake")
        self.assertTrue(any(len(c) > 2 and c[2] == "session.message.list" for c in world.v2.calls[mark:]), "the read just before the write is made")
        mark = len(world.v2.calls)
        world.tick(5)
        world.engine.run_pass()
        self.assertEqual(self.ops(world, mark).get("session.message.list", 0), 0, "and only then: nothing pending, no read")

    def test_two_writers_do_not_lose_each_others_keys(self):
        world = self.world(agents=("platform",))
        first, second = sb.SentLedger(world.state), sb.SentLedger(world.state)
        first.confirm("ses_example", ["k1"], 1.0)
        second.confirm("ses_example", ["k2"], 2.0)   # the second never saw k1 in memory
        first.confirm("ses_example", ["k3"], 3.0)
        self.assertEqual(sorted(sb.SentLedger(world.state).keys["ses_example"]), ["k1", "k2", "k3"])
        self.assertEqual(sorted(second.known("ses_example", 0)), ["k1", "k2", "k3"], "a read sees what another process wrote")

    def test_a_crash_between_the_write_and_the_record_is_at_most_once_and_says_so(self):
        world = self.world(agents=("platform",))
        world.fact("platform", "lab.fact:1")
        world.tick(90)
        self.addCleanup(os.environ.__setitem__, sb.FAULT_ENV, "")
        os.environ[sb.FAULT_ENV] = "crash-after-send"
        with self.assertRaises(sb.SimulatedCrash):
            world.engine.run_pass()
        os.environ[sb.FAULT_ENV] = ""
        ledger = sb.SentLedger(world.state)
        self.assertEqual(ledger.unknown_count(), 1)
        world.engine = world.new_engine()   # a restart
        world.tick(5)
        self.assertEqual(world.engine.run_pass()["sent"], [], "unknown fate counts as delivered: never blindly re-sent")
        self.assertEqual(len(world.admissions("platform")), 1)

    def test_the_ledger_is_bounded(self):
        world = self.world(agents=("platform",))
        ledger = world.engine.sent
        for n in range(sb.SENT_PER_SESSION + 50):
            ledger.reserve("ses_example", ["k%d" % n], float(n * sb.SENT_MIN_AGE))
            ledger.confirm("ses_example", ["k%d" % n], float(n * sb.SENT_MIN_AGE))
        self.assertEqual(len(ledger.keys["ses_example"]), sb.SENT_PER_SESSION)
        self.assertIn("k%d" % (sb.SENT_PER_SESSION + 49), ledger.keys["ses_example"])
        for n in range(sb.SENT_SESSIONS + 20):
            ledger.confirm("ses_%d" % n, ["k"], float(1000 + n))
        self.assertEqual(len(ledger.keys), sb.SENT_SESSIONS)

    def test_a_missing_ledger_is_empty_but_a_corrupt_one_stops_the_sends_and_is_not_overwritten(self):
        world = self.world(agents=("platform",))
        self.assertEqual(sb.SentLedger(world.state).keys, {})
        path = world.state / sb.SENT_KEYS_FILE
        path.write_text('{"sessions": {"ses_example": {"k": "not a time"}}}')
        with self.assertRaises(sb.V2Error):
            sb.SentLedger(world.state).known("ses_example", 0)
        path.write_text("not json")
        with self.assertRaises(sb.V2Error):
            sb.SentLedger(world.state).known("ses_example", 0)
        with self.assertRaises(sb.V2Error):
            sb.SentLedger(world.state).reserve("ses_example", ["k"], 1.0)
        self.assertEqual(path.read_text(), "not json", "the evidence is kept")
        world.fact("platform", "lab.fact:1")
        world.tick(90)
        report = world.engine.run_pass()
        self.assertEqual(report["sent"], [], "nothing is sent on a ledger that cannot be trusted")
        self.assertEqual(len(world.admissions("platform")), 0)

    def test_a_ledger_that_cannot_be_written_refuses_the_send(self):
        world = self.world(agents=("platform",))
        world.fact("platform", "lab.fact:1")
        world.tick(90)
        (world.state / (sb.SENT_KEYS_FILE + ".lock")).mkdir()   # a directory where the lock file goes: it cannot be opened
        report = world.engine.run_pass()
        self.assertEqual(report["sent"], [])
        self.assertEqual(len(world.admissions("platform")), 0, "no ledger, no write")
        self.assertTrue(report["errors"])

    def refuse_with(self, world, error):
        def refuse(params, body):
            raise error
        real = world.v2.op_session_synthetic
        world.v2.op_session_synthetic = refuse
        return real

    def test_a_definite_refusal_is_released_and_goes_next_pass(self):
        world = self.world(agents=("platform",))
        world.fact("platform", "lab.fact:1")
        world.tick(90)
        real = self.refuse_with(world, FakeHTTP(400, "BadRequest", "no"))
        self.assertEqual(world.engine.run_pass()["sent"], [])
        self.assertEqual(sb.SentLedger(world.state).unknown_count(), 0, "released: not left unknown")
        self.assertEqual(sorted(sb.SentLedger(world.state).known(world.sessions["platform"], 0)), [])
        world.v2.op_session_synthetic = real
        world.tick(5)
        self.assertEqual([s["keys"] for s in world.engine.run_pass()["sent"]], [["lab.fact:1"]])

    def test_a_key_another_sender_holds_is_not_sent_again(self):
        world = self.world(agents=("platform",))
        sid = world.sessions["platform"]
        self.assertTrue(sb.SentLedger(world.state).reserve(sid, ["lab.fact:1"], 1.0))
        self.assertFalse(sb.SentLedger(world.state).reserve(sid, ["lab.fact:1"], 2.0), "the second sender is refused")
        world.fact("platform", "lab.fact:1")
        world.tick(90)
        self.assertEqual(world.engine.run_pass()["sent"], [])
        self.assertEqual(len(world.admissions("platform")), 0)

    def test_a_ripe_delivery_reads_the_prompt_once_and_a_waiting_or_held_plan_reads_nothing(self):
        world = self.world(agents=("platform",))
        world.fact("platform", "lab.fact:1")
        world.tick(5)   # inside the batch window: a plan that waits
        mark = len(world.v2.calls)
        report = world.engine.run_pass()
        self.assertEqual(report["waiting"], ["platform"])
        self.assertEqual(self.ops(world, mark).get("session.message.list", 0), 0, "waiting: no read")
        world.tick(90)
        mark = len(world.v2.calls)
        world.engine.run_pass()
        reads = self.ops(world, mark).get("session.message.list", 0)
        self.assertTrue(1 <= reads <= 2, "ripe: the read that decides note or wake, and the one before the write (%d)" % reads)

    def test_a_stop_a_summary_and_a_lapsed_note_read_nothing_and_say_nothing(self):
        world = self.world(agents=("platform",))
        engine, sid = world.engine, world.sessions["platform"]
        world.v2._message(world.v2.sessions[sid], "assistant", "all done", None, world.clock.now())
        source = sb.WorkerFacts()
        source.bind(engine)
        observation = sb.Observation("platform", sid, world.panes["platform"], "idle", {"name": "platform", "reports_to": "boss"},
                                     idle_at=world.clock.now() - 10, outcome="ok")
        mark = list(world.v2.calls)
        self.assertEqual(source.last_reply(sid, 1), "", "no summary is read")
        self.assertIsNone(sb.triage_stop(engine, source, observation, "boss", 1, ""), "a stop is only its idle rider")
        self.assertEqual(engine.convert_lapsed_notes(observation, world.clock.now()), [])
        self.assertEqual(world.v2.calls, mark, "none of the three made a call")

    def test_an_oversized_or_unreadable_ledger_stops_the_sends_and_is_kept(self):
        world = self.world(agents=("platform",))
        path = world.state / sb.SENT_KEYS_FILE
        path.write_text(" " * (sb.SENT_FILE_MAX + 1))
        with self.assertRaises(sb.V2Error):
            sb.SentLedger(world.state).known("ses_example", 0)
        with self.assertRaises(sb.V2Error):
            sb.SentLedger(world.state).reserve("ses_example", ["k"], 1.0)
        self.assertEqual(len(path.read_text()), sb.SENT_FILE_MAX + 1, "kept as it was")
        path.unlink()
        path.mkdir()   # a directory where the file goes: not missing, not readable
        with self.assertRaises(sb.V2Error):
            sb.SentLedger(world.state).known("ses_example", 0)

    def test_a_call_that_never_ran_is_released_and_unknown_reservations_are_never_trimmed(self):
        for error in (sb.V2Error("unavailable", None, "cannot run"), sb.V2Error("refused", None, "no")):
            with self.subTest(reason=error.reason):
                world = self.world(agents=("platform",))
                world.fact("platform", "lab.fact:1")
                world.tick(90)
                self.refuse_with(world, error)
                world.engine.run_pass()
                self.assertEqual(sb.SentLedger(world.state).unknown_count(), 0, "released")
        ledger = sb.SentLedger(world.state)
        ledger.reserve("ses_example", ["old"], 1.0)
        for n in range(sb.SENT_PER_SESSION + 20):
            ledger.confirm("ses_example", ["k%d" % n], float(10 + n))
        self.assertIn("old", ledger.known("ses_example", 0), "an unknown-fate reservation outlives the trim")

    def test_a_timeout_or_unreadable_reply_keeps_the_reservation_and_is_not_sent_again(self):
        for error in (sb.V2Error("timeout", None, "no answer"), sb.V2Error("bad_json", None, "garbage"), sb.V2Error("http", 500, "boom"),
                      sb.V2Error("http", 504, "gateway"), sb.V2Error("http", 408, "slow")):
            with self.subTest(reason=error.reason, status=error.status):
                world = self.world(agents=("platform",))
                world.fact("platform", "lab.fact:1")
                world.tick(90)
                real = self.refuse_with(world, error)
                world.engine.run_pass()
                self.assertEqual(sb.SentLedger(world.state).unknown_count(), 1, "fate unknown: reserved")
                world.v2.op_session_synthetic = real
                world.tick(5)
                self.assertEqual(world.engine.run_pass()["sent"], [], "counts as delivered: at most once")
                self.assertEqual(len(world.admissions("platform")), 0)

    def test_a_409_is_delivered(self):
        world = self.world(agents=("platform",))
        world.fact("platform", "lab.fact:1")
        world.tick(90)
        self.refuse_with(world, FakeHTTP(409, "Conflict", "exists"))
        report = world.engine.run_pass()
        self.assertEqual([s["keys"] for s in report["sent"]], [["lab.fact:1"]])
        self.assertEqual(sb.SentLedger(world.state).unknown_count(), 0)
        self.assertEqual(sorted(sb.SentLedger(world.state).known(world.sessions["platform"], 0)), ["lab.fact:1"])

    def test_concurrent_writers_lose_nothing(self):
        world = self.world(agents=("platform",))
        barrier = threading.Barrier(4)

        def write(n):
            ledger = sb.SentLedger(world.state)
            barrier.wait()
            for i in range(15):
                ledger.confirm("ses_example", ["w%d-%d" % (n, i)], float(n * 100 + i))
        threads = [threading.Thread(target=write, args=(n,)) for n in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(sb.SentLedger(world.state).keys["ses_example"]), 60)

    def test_status_says_what_is_off_and_how_many_sends_are_of_unknown_fate(self):
        world = self.world(agents=("platform",))
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "v2_light": True})
        sb.SentLedger(world.state).reserve("ses_example", ["k1"], 1.0)
        report = sb.collect_status(world.route, world.clock.now)
        self.assertIn("ON (features off:", report["v2_light"])
        self.assertIn("compactions", report["v2_light"])
        self.assertIn("1 send(s) of unknown fate", report["v2_light"])
        self.assertIn("v2_light", sb.format_status(report))
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        self.assertNotIn("v2_light", sb.collect_status(world.route, world.clock.now))

    def test_status_on_a_corrupt_ledger_says_so_and_exits_zero(self):
        world = self.world(agents=("platform",))
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "v2_light": True})
        (world.state / sb.SENT_KEYS_FILE).write_text("not json")
        report = sb.collect_status(world.route, world.clock.now)
        self.assertIn("sent-keys ledger: UNREADABLE (sends stopped: fail closed)", report["v2_light"])
        self.assertIn("UNREADABLE", sb.format_status(report))
        with captured() as (out, err):
            code = sb.main(["status"], runner=world.route, now=world.clock.now)
        self.assertEqual(code, 0, err.getvalue())
        self.assertIn("sent-keys ledger: UNREADABLE (sends stopped: fail closed)", out.getvalue())

    def test_each_optional_read_is_off_and_answers_what_it_did_not_see(self):
        world = self.world(agents=("platform",))
        engine, sid = world.engine, world.sessions["platform"]
        world.you("platform", "hello")
        mark = list(world.v2.calls)
        self.assertTrue(sb.brief_in_transcript(engine, sid), "no scan: taken to hold the brief, never sent twice")
        self.assertEqual(engine.reads.compaction_page(sid, 5, world.clock.now()), [])
        self.assertEqual(engine.reads.human_prompts_newest(sid), [])
        self.assertEqual(sb.inbox_human_prompts(engine, sid), [])
        self.assertEqual(sb.transcript_lines(engine, sid, 0), [])
        self.assertEqual(sb.synthetic_lines(engine, sid, 0, waiting=True), [])
        self.assertEqual(engine.reads.inbox(sid, world.clock.now()), [])
        self.assertEqual(world.v2.calls, mark, "none of them made a call")
        self.assertTrue(engine.reads.human_prompts_newest(sid, fresh=True), "the read before a write is still made")


class TestSourceBudgets(Base):
    """#494 (slice 2 of #467): the load alert's reads, the charter orders reads and the GitHub catch-up each have a time budget in a pass,
    stop between calls and finish over the following passes: no read twice, no finding lost, no event window dropped."""

    # -- S1: the key

    def test_s1_the_key_has_defaults_zero_means_no_limit_and_a_bad_value_names_the_key(self):
        sb.validate_source_budgets({}, "t")
        sb.validate_source_budgets({"source_budgets": {"load_alert": 0, "catch_up": 5}}, "t")
        self.assertEqual((sb.source_budget_seconds({"source_budgets": {"load_alert": 0}}, "load_alert"),
                          sb.source_budget_seconds({"source_budgets": {"catch_up": 5}}, "catch_up"),
                          sb.source_budget_seconds({}, "catch_up")), (0, 5, sb.SOURCE_BUDGET_DEFAULTS["catch_up"]))
        self.assertEqual(sb.SOURCE_BUDGET_DEFAULTS["catch_up"], 90, "the catch-up default is the bound it always had")
        for bad in ({"load_alert": -1}, {"charters": True}, {"catch_up": "9"}, {"nope": 1}):
            with self.assertRaises(sb.ConfigError) as caught:
                sb.validate_source_budgets({"source_budgets": bad}, "t")
            self.assertEqual(str(caught.exception).count("source_budgets"), 1, bad)
        with self.assertRaises(sb.ConfigError):
            sb.validate_source_budgets({"source_budgets": [1]}, "t")
        self.assertIn("source_budgets", sb.config_known_keys())

    def test_the_budget_is_never_spent_at_zero_and_is_spent_after_its_seconds(self):
        clock = [100.0]
        free, five = sb.SourceBudget(0, lambda: clock[0]), sb.SourceBudget(5, lambda: clock[0])
        clock[0] += 10_000
        self.assertEqual((free.spent(), five.spent()), (False, True))

    # -- S2: the load alert

    T0 = 1_800_000_000.0

    def load_run(self, seconds, directory):
        health = sb.load_fleet_health()
        clock, reads = [self.T0], []
        orchestrators = {"o%d" % n: {"charter": n, "repo": "acme/r%d" % n, "busy": 0, "idle": 1, "messages": 0} for n in range(1, 5)}

        def read_asks(charter, repo):
            reads.append(("asks", repo))
            clock[0] += 2
            return [{"repo": repo, "number": 100 * charter}]

        def read_charters(repo):
            reads.append(("charters", repo))
            clock[0] += 2
            return []
        passes, pending = 0, []
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        while passes < 10:
            passes += 1
            budget = sb.SourceBudget(seconds, lambda: clock[0])
            pending = []
            ctx = health.Context(now=self.T0 + 30 * passes, state_dir=str(directory), cfg=dict(health.DEFAULTS, enabled=True), orchestrators=orchestrators,
                                 read_asks=read_asks, read_charters=read_charters, cos="cos", wake=lambda text: None, time_up=budget.spent, pending=pending)
            health.tick(ctx)
            if not pending:
                break
        lists = {n: [(a["repo"], a["number"]) for a in e["list"]] for n, e in json.loads((directory / "load.json").read_text())["asks"].items()}
        return reads, passes, lists

    def test_s2_the_load_alert_reads_once_each_over_passes_and_finds_what_an_unbudgeted_run_finds(self):
        base = self.state_dir.parent / "budget-load"
        free_reads, free_passes, free_lists = self.load_run(0, base / "free")
        reads, passes, lists = self.load_run(5, base / "budgeted")
        self.assertEqual((len(free_reads), free_passes), (8, 1))
        self.assertEqual((len(reads), len(set(reads)), passes), (8, 8, 3), "8 distinct reads over 3 passes, none twice")
        self.assertEqual(lists, free_lists, "the budgeted run finds what the unbudgeted run finds")
        self.assertEqual(sorted(reads), sorted(free_reads))

    # -- S3: the charter orders

    class OrdersEngine:
        def __init__(self, test, names, seconds):
            self.clock, self.reads, self.notes = [1000.0], [], []
            self.config = {"source_budgets": {"charters": seconds}}
            self.discovery = types.SimpleNamespace(agents={n: types.SimpleNamespace(
                name=n, fleet={"role": "coder", "charter": 1, "repo": "acme/r"}, conflict=False, problem=None, session_id="ses_" + n, created=1.0)
                for n in names})
            self.reads_obj = types.SimpleNamespace(compaction_page=lambda session, limit, now: [])

        reads_attr = None
        now = lambda self: self.clock[0]

        def charter_repo(self, observation):
            return "acme/r"

        def charter_orders(self, observation, charter):
            self.reads.append(observation.name)
            self.clock[0] += 2
            return ["approve deploys here"]

        @property
        def reads_(self):
            return self.reads_obj

        def _note(self, *args, **kwargs):
            self.notes.append(args)

    def orders_source(self, seconds):
        engine = self.OrdersEngine(self, ["a%d" % n for n in range(1, 7)], seconds)
        engine.__dict__["reads"], engine.__dict__["read_log"] = engine.reads_obj, engine.reads
        # `reads` is the log the test counts; the source reads `engine.reads.compaction_page`, so give the log object that method too
        class Log(list):
            compaction_page = staticmethod(lambda session, limit, now: [])
        log = Log()
        engine.reads = log
        source = sb.OrdersFacts()
        source.engine = engine
        return source, engine, log

    def test_s3_every_agent_is_told_its_orders_once_and_no_read_repeats(self):
        source, engine, log = self.orders_source(5)
        told, passes = [], 0
        while passes < 10:
            passes += 1
            told += [f.recipient for f in source()]
            if sb.source_states(engine)["charters"]["state"] == "done":
                break
        self.assertEqual((sorted(told), passes, len(log), len(set(log))), (["a1", "a2", "a3", "a4", "a5", "a6"], 2, 6, 6))
        free_source, free_engine, free_log = self.orders_source(0)
        self.assertEqual(sorted(f.recipient for f in free_source()), sorted(told))
        self.assertEqual(sb.source_states(free_engine)["charters"]["state"], "done")

    def test_a_budget_smaller_than_one_read_still_makes_progress(self):
        source, engine, log = self.orders_source(1)
        for _ in range(8):
            source()
        self.assertEqual(sorted(set(log)), ["a1", "a2", "a3", "a4", "a5", "a6"], "one agent a pass at least: nobody is starved")

    # -- S4 to S7: the catch-up

    def catch_up_rig(self, seconds):
        rig = GithubRig(self, config={"sweep": False, "triage": False, "source_budgets": {"catch_up": seconds}})
        rig.world.clock.t += 7200
        rig.gh.issue(12, parent=1)
        rig.pump(15)                                   # the first read of a fresh repo sets its marker
        rig.world.clock.t += 60
        rig.gh.comment(12, "while away", 5001, forward=False)
        rig.gh.pull(30)
        self.reads = []
        real = rig.hub.read_pages

        def slow(path, *args, **kwargs):
            self.reads.append(path)
            rig.world.clock.t += 2
            return real(path, *args, **kwargs)
        rig.hub.read_pages = slow
        return rig

    def run_catch_up(self, rig):
        calls = 0
        while calls < 20:
            calls += 1
            rig.hub.catch_up(rig.watch(), rig.world.clock.now())
            if GH_REPO not in rig.hub._cursors:
                break
        return calls

    def test_s4_a_budgeted_catch_up_reads_each_step_once_and_finds_what_an_unbudgeted_one_finds(self):
        free = self.catch_up_rig(0)
        before = free.hub.markers[GH_REPO]
        self.assertEqual(self.run_catch_up(free), 1)
        every, found = list(self.reads), free.keys()
        self.assertGreaterEqual(len(every), 5)
        rig = self.catch_up_rig(3)
        calls = self.run_catch_up(rig)
        self.assertGreater(calls, 1)
        self.assertEqual((len(self.reads), len(set(self.reads))), (len(every), len(set(every))), "the same reads, none twice")
        self.assertEqual(rig.keys(), found)

    def test_s5_a_stopped_catch_up_keeps_its_marker_and_reads_the_unread_part_later(self):
        rig = self.catch_up_rig(3)
        marker = rig.hub.markers[GH_REPO]
        at = rig.world.clock.now()
        rig.hub.catch_up(rig.watch(), at)
        self.assertIn(GH_REPO, rig.hub._cursors)
        self.assertEqual(rig.hub.markers[GH_REPO], marker, "the marker did not move over a window that was not read")
        first = len(self.reads)
        self.assertEqual(rig.watch().catchup_at, at, "only the budget stopped it: it goes on at the next pass")
        self.run_catch_up(rig)
        self.assertGreater(len(self.reads), first)
        self.assertGreater(rig.hub.markers[GH_REPO], marker)
        self.assertIn("github.comment:5001", rig.keys(), "the event of the unread part arrived")
        self.assertEqual(len(self.reads), len(set(self.reads)))

    def test_s5b_a_secondary_read_the_budget_stopped_is_read_later_not_dropped(self):
        rig = self.catch_up_rig(5)
        rig.gh.runs.append({"id": 9001, "name": "ci", "status": "completed", "conclusion": "success", "updated_at": rig.gh.stamp(),
                            "head_sha": "sha30", "pull_requests": [{"number": 30}], "event": "push"})
        marker = rig.hub.markers[GH_REPO]
        rig.hub.catch_up(rig.watch(), rig.world.clock.now())
        runs = lambda: [r for r in self.reads if r.startswith("repos/%s/actions/runs" % GH_REPO)]
        self.assertEqual(runs(), [], "the budget stopped it before the last step")
        self.assertEqual(rig.hub.markers[GH_REPO], marker, "a stopped secondary step does not let the marker over its window")
        self.run_catch_up(rig)
        self.assertEqual(len(runs()), 1, "the step the budget stopped is read later, once")
        self.assertGreater(rig.hub.markers[GH_REPO], marker)

    def test_s6_a_repo_that_keeps_stopping_is_said_not_starved(self):
        rig = self.catch_up_rig(1)
        for _ in range(sb.GITHUB_CATCHUP_STUCK_PASSES):
            rig.hub.catch_up(rig.watch(), rig.world.clock.now())
        self.assertIn("not finished after 3 passes", rig.watch().catch_up_error)
        self.assertEqual(rig.hub.catching_up(), ["%s (3 passes)" % GH_REPO])
        self.assertIn("not finished after 3 passes", " ".join(sb.format_github(sb.github_status(rig.world.config, rig.world.state)) + [rig.watch().catch_up_error]))
        self.run_catch_up(rig)
        self.assertEqual((rig.hub.catching_up(), rig.watch().catch_up_error), ([], None))

    def test_s7_each_source_says_pending_while_it_stops_and_done_after(self):
        rig = self.catch_up_rig(3)
        rig.hub.catch_up(rig.watch(), rig.world.clock.now())
        rig.hub.tick()
        self.assertEqual(sb.source_states(rig.world.engine)["catch_up"]["state"], "pending")
        self.assertIn(GH_REPO, sb.source_states(rig.world.engine)["catch_up"]["pending"][0])
        self.run_catch_up(rig)
        rig.hub.tick()
        self.assertEqual(sb.source_states(rig.world.engine)["catch_up"], {"state": "done", "pending": []})
        source, engine, log = self.orders_source(5)
        source()
        self.assertEqual(sb.source_states(engine)["charters"]["state"], "pending")

    def test_the_parent_read_stops_at_the_budget_and_is_read_later(self):
        health = sb.load_fleet_health()
        reads, spent = [], [True]
        pending = []
        ctx = health.Context(now=self.T0, state_dir=None, cfg=dict(health.DEFAULTS), orchestrators={}, read_parent=lambda repo, number: reads.append(number) or 7,
                             time_up=lambda: spent[0], pending=pending)
        state, problems = {}, []
        budget = health._Budget(ctx, state, self.T0)
        self.assertEqual(health._parent_of(ctx, state, budget, "acme/widget", 3, self.T0, problems), (None, False))
        self.assertEqual((reads, pending), ([], ["parent of acme/widget#3"]))
        spent[0] = False
        self.assertEqual(health._parent_of(ctx, state, budget, "acme/widget", 3, self.T0 + 30, problems), (7, True))
        self.assertEqual(health._parent_of(ctx, state, budget, "acme/widget", 3, self.T0 + 60, problems), (7, True))
        self.assertEqual(reads, [3], "read once, kept")

    # -- a repo that leaves the watched set, or is excluded, loses its cursor (rev-wake on #504)

    def test_a_repo_that_leaves_while_pending_loses_its_cursor_and_is_not_read(self):
        rig = self.catch_up_rig(3)
        rig.hub.catch_up(rig.watch(), rig.world.clock.now())
        self.assertEqual(len(rig.hub.catching_up()), 1)
        rig.hub.config = dict(rig.hub.config, github_repos=[])
        rig.hub.reconcile(rig.world.engine.discover(rig.world.clock.now()))
        self.assertEqual((rig.hub.catching_up(), rig.hub._cursors), ([], {}))
        rig.hub.tick()
        self.assertEqual(sb.source_states(rig.world.engine)["catch_up"], {"state": "done", "pending": []})
        before = len(rig.gh.api_calls)
        rig.hub.tick()
        self.assertEqual(len(rig.gh.api_calls), before, "0 reads of a repo that is not watched")

    def test_a_repo_that_rejoins_starts_a_fresh_window(self):
        rig = self.catch_up_rig(3)
        rig.hub.catch_up(rig.watch(), rig.world.clock.now())
        stale = rig.hub._cursors[GH_REPO]["since_epoch"]
        rig.hub.config = dict(rig.hub.config, github_repos=[])
        rig.hub.reconcile(rig.world.engine.discover(rig.world.clock.now()))
        rig.world.clock.t += 600
        rig.hub.config = dict(rig.hub.config, github_repos=[GH_REPO])
        rig.hub.reconcile(rig.world.engine.discover(rig.world.clock.now()))
        self.assertNotIn(GH_REPO, rig.hub._cursors)
        rig.hub.catch_up(rig.watch(), rig.world.clock.now())
        self.assertGreater(rig.hub._cursors.get(GH_REPO, {"since_epoch": 0})["since_epoch"], stale - 1, "a new window, not the old one")
        self.assertEqual(rig.hub._cursors[GH_REPO]["done"] and len(rig.hub._cursors[GH_REPO]["done"]) <= 2, True, "it began again from its first steps")

    def test_an_excluded_repo_with_a_stale_cursor_is_not_read(self):
        rig = self.catch_up_rig(3)
        rig.hub.catch_up(rig.watch(), rig.world.clock.now())
        self.assertIn(GH_REPO, rig.hub._cursors)
        rig.hub.config = dict(rig.hub.config, excluded_repos=[GH_REPO])
        before = len(rig.gh.api_calls)
        rig.hub.catch_up(rig.watch(), rig.world.clock.now())
        self.assertEqual((len(rig.gh.api_calls), rig.hub.catching_up()), (before, []), "0 reads of an excluded repo and no 'catching up' for it")

    def test_s8_the_budgeted_reads_add_no_thread_and_no_process(self):
        with mock.patch.object(threading.Thread, "start", side_effect=AssertionError("a thread was started")), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("a process was started")):
            rig = self.catch_up_rig(3)
            self.run_catch_up(rig)
            source, engine, log = self.orders_source(5)
            source()
            source()


class TestPaneExit(Base):
    """Why a pane ended (#1030): herdr's log is read read-only and bounded, and each exit becomes ONE `fleetpane.exit` audit line."""

    NOW = 1_800_000_000.0

    def setUp(self):
        super().setUp()
        self.world = World(self, agents=("platform",))
        self.world.add_agent("cos", fleet={"role": "chief-of-staff"})
        self.engine = self.world.engine
        self.engine.state_dir = self.world.state
        self.engine.config = dict(self.engine.config, herdr_log=str(self.home / "herdr-server.log"))
        self.log = self.home / "herdr-server.log"
        self.jobs = self.home / "jobs"
        self.jobs.mkdir(mode=0o700)
        patcher = mock.patch.dict(os.environ, {sb.JOBS_DIR_ENV: str(self.jobs)})
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def stamp(offset):
        return datetime.datetime.fromtimestamp(TestPaneExit.NOW + offset, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000000Z")

    def exit_line(self, offset, pane, code, signal="None"):
        return ('%s  INFO herdr::logging: pane child exited event="pane.exit" subsystem="pane" outcome="completed" pane_id=%s '
                'status="ExitStatus { code: %d, signal: %s }"\n' % (self.stamp(offset), pane, code, signal))

    def hangup_line(self, offset, pane):
        return "%s  INFO herdr::pane: pane session terminated pane=%s pid=99 signal=Hangup\n" % (self.stamp(offset), pane)

    def write_log(self, *lines):
        self.log.write_text("".join(lines))

    def run_pass(self, offset=10):
        sb.pane_exit_pass(self.engine, self.NOW + offset)

    def audit(self, event):
        return [e for e in self.world.audit() if e["event"] == event]

    def three_kinds(self):
        self.write_log(self.exit_line(-300, 11, 0), self.exit_line(-200, 12, 130), self.hangup_line(-199.9, 12), self.exit_line(-100, 13, 1), self.hangup_line(-99.5, 13))

    def test_each_exit_is_one_line_with_pane_code_signal_and_herdr_time_once_over_two_passes(self):
        self.three_kinds()
        self.run_pass()
        self.run_pass(20)
        lines = self.audit("fleetpane.exit")
        self.assertEqual(len(lines), 3)
        by_pane = {e["detail"]["pane"]: e["detail"] for e in lines}
        self.assertEqual((by_pane["11"]["code"], by_pane["11"]["signal"]), (0, None))
        self.assertEqual((by_pane["12"]["code"], by_pane["12"]["signal"]), (130, "Hangup"))
        self.assertEqual(by_pane["13"]["signal"], "Hangup")
        self.assertEqual(by_pane["12"]["herdr_time"], self.stamp(-200))
        self.assertEqual(self.audit("fleetpane.exit_burst"), [])

    def test_a_signal_in_the_exit_status_is_kept(self):
        self.write_log(self.exit_line(-5, 14, 0, 'Some("Terminated")'))
        self.run_pass()
        self.assertEqual(self.audit("fleetpane.exit")[0]["detail"]["signal"], "Terminated")

    def test_the_agent_name_is_given_when_the_registry_knows_the_pane(self):
        self.engine.discover(self.world.clock.now())
        sb.pane_health_pass(self.engine, self.world.clock.now())
        pane = self.world.panes["platform"]
        number = pane.split(":p")[-1]
        self.write_log(self.exit_line(-5, number, 130), self.exit_line(-4, "77777", 0))
        self.run_pass()
        agents = {e["detail"]["pane"]: e["detail"]["agent"] for e in self.audit("fleetpane.exit")}
        self.assertEqual(agents, {number: "platform", "77777": None})

    def test_a_pane_closed_by_a_fleet_command_is_marked_asked_with_who_asked_and_another_is_not(self):
        entry = {"ts": self.stamp(-8), "actor": "cos", "event": "fleetpane.closed", "subject": "platform", "detail": {"pane": "w1:p21", "by": "cos"}}
        self.world.audit_path.write_text(json.dumps(entry) + "\n")
        self.write_log(self.exit_line(-5, 21, 0), self.exit_line(-4, 22, 0))
        self.run_pass()
        got = {e["detail"]["pane"]: e["detail"] for e in self.audit("fleetpane.exit")}
        self.assertEqual((got["21"]["asked"], got["21"]["by"]), (True, "cos"))
        self.assertEqual((got["22"]["asked"], got["22"]["by"]), (False, None))

    def make_job(self, name, started, ended=None):
        (self.jobs / name).mkdir(mode=0o700)
        (self.jobs / name / "job.json").write_text(json.dumps({"name": name, "pid": os.getpid(), "started": started}))
        if ended is not None:
            exit_file = self.jobs / name / "exit"
            exit_file.write_text("0\n")
            os.utime(str(exit_file), (ended, ended))

    def test_the_line_lists_the_heavy_runs_and_jobs_active_at_the_exit_second_by_their_start_and_end(self):
        at = self.NOW - 5
        slots = sb.load_heavy_slots()
        held = [{"name": "suite", "since": at - 40}, {"name": "later", "since": at + 50}]
        self.make_job("alive", at - 90)                         # started before, still alive: active
        self.make_job("ended-after", at - 60, at + 2)           # ended after the exit: active at it
        self.make_job("ended-before", at - 90, at - 10)         # ended before the exit: not active
        self.make_job("started-after", at + 3)                  # started after the exit: not active
        self.write_log(self.exit_line(-5, 31, 130))
        with mock.patch.object(slots, "_held_records", return_value=held):
            self.run_pass()
        active = self.audit("fleetpane.exit")[0]["detail"]["active"]
        self.assertEqual(sorted((a["kind"], a["name"], a["age"]) for a in active),
                         [("heavy", "suite", 40), ("job", "alive", 90), ("job", "ended-after", 60)])
        self.assertIn("still holding its slot", self.audit("fleetpane.exit")[0]["detail"]["active_basis"])

    def test_a_burst_of_thirty_panes_writes_the_exit_lines_in_bounded_passes_and_one_summary_and_one_notice(self):
        self.engine.discover(self.world.clock.now())
        self.write_log(*[self.exit_line(-20 + (i // 10), 100 + i, 130) for i in range(30)])
        self.run_pass()
        self.assertEqual(len(self.audit("fleetpane.exit")), sb.PANE_EXIT_MAX_PER_PASS)
        self.run_pass(20)
        self.assertEqual(len(self.audit("fleetpane.exit")), 30)
        self.assertEqual(len({e["detail"]["pane"] for e in self.audit("fleetpane.exit")}), 30)
        self.run_pass(30)
        self.assertEqual(len(self.audit("fleetpane.exit")), 30)
        bursts = self.audit("fleetpane.exit_burst")
        self.assertEqual((len(bursts), len(bursts[0]["detail"]["panes"])), (1, 30))
        source = sb.PaneExitFacts()
        source.bind(self.engine)
        self.assertEqual(len(source()), 1)

    def test_three_panes_ending_within_two_seconds_make_one_summary_and_one_notice_and_two_far_apart_make_none(self):
        self.engine.discover(self.world.clock.now())
        self.assertEqual(self.engine.discovery.problems, [])
        self.write_log(self.exit_line(-20, 41, 130), self.exit_line(-19, 42, 130), self.exit_line(-18, 43, 130), self.exit_line(-300, 44, 0), self.exit_line(-240, 45, 0))
        self.run_pass()
        self.run_pass(30)
        bursts = self.audit("fleetpane.exit_burst")
        self.assertEqual(len(bursts), 1)
        self.assertEqual(bursts[0]["detail"]["panes"], ["41", "42", "43"])
        self.assertEqual(len(self.audit("fleetpane.exit")), 5)
        source = sb.PaneExitFacts()
        source.bind(self.engine)
        facts = source()
        self.assertEqual([(f.recipient, f.kind) for f in facts], [("cos", "pane")])
        self.assertIn("3 panes ended", facts[0].summary)
        self.assertEqual(len({f.key for f in source()}), 1)

    def test_a_missing_or_rotated_or_unreadable_log_gives_one_note_and_the_pass_goes_on(self):
        self.run_pass()
        self.run_pass(20)
        self.assertEqual(len(self.audit("fleetpane.exit_note")), 1)
        self.write_log(self.exit_line(-5, 51, 0), "x" * 2000)
        self.run_pass(30)
        self.write_log(self.exit_line(-4, 52, 0))   # shorter than before: rotated
        self.run_pass(40)
        self.assertEqual([e["detail"]["note"].split(" was ")[-1][:7] for e in self.audit("fleetpane.exit_note")][1:], ["rotated"])
        self.assertEqual(len(self.audit("fleetpane.exit")), 2)
        with mock.patch.object(sb, "pane_exit_read_log", return_value=("", None, None, "herdr log not read: Permission denied")):
            self.run_pass(50)
        self.assertIn("not read", self.audit("fleetpane.exit_note")[-1]["detail"]["note"])

    def test_a_large_log_is_read_only_in_its_tail_and_is_never_changed(self):
        filler = ("%s  INFO herdr::logging: filler\n" % self.stamp(-9000)) * 100000
        self.write_log(filler, self.exit_line(-5, 61, 130))
        before = (self.log.stat().st_size, self.log.stat().st_mtime_ns)
        self.assertGreater(before[0], 2 * sb.PANE_EXIT_TAIL_BYTES)
        reads = []
        real = open

        def spy(path, mode="r", *a, **k):
            handle = real(path, mode, *a, **k)
            if str(path) == str(self.log):
                reads.append(mode)
                inner = handle.read
                handle.read = lambda n=-1: (reads.append(n), inner(n))[1]
            return handle
        with mock.patch("builtins.open", spy):
            self.run_pass()
        self.assertEqual([m for m in reads if isinstance(m, str)], ["rb"])
        self.assertTrue(all(n <= sb.PANE_EXIT_TAIL_BYTES for n in reads if isinstance(n, int)))
        self.assertEqual((self.log.stat().st_size, self.log.stat().st_mtime_ns), before)
        self.assertEqual([e["detail"]["pane"] for e in self.audit("fleetpane.exit")], ["61"])

    def count_state_writes(self, passes):
        """Run the real pass at each offset and count the renames onto pane-exit.json (the only per-pass file pane_exit_pass writes)."""
        wrote, real = [0], os.rename

        def counting(a, b):
            wrote[0] += os.path.basename(str(b)) == sb.PANE_EXIT_FILE
            return real(a, b)
        with mock.patch.object(os, "rename", counting):
            for offset in passes:
                self.run_pass(offset)
        return wrote[0]

    def test_the_state_file_is_written_only_when_it_changed(self):
        self.three_kinds()
        self.assertEqual(self.count_state_writes([10]), 4, "three exits (one write each) and the log as read")
        self.assertEqual(self.count_state_writes(range(11, 51)), 0, "40 idle passes: the same seen set and log, no write")
        with self.log.open("a") as handle:
            handle.write(self.exit_line(-5, 14, 0))
        self.assertEqual(self.count_state_writes([60, 61, 62]), 2, "a new exit and the log growing are written once, not again")

    def append(self, text):
        with self.log.open("a") as handle:
            handle.write(text)

    def test_a_log_that_grows_by_other_events_does_not_rewrite_the_state_file_and_the_mutant_that_stores_the_size_every_pass_does(self):
        self.three_kinds()
        self.run_pass()
        other = "%s  INFO herdr::agent: agent state changed pane=11 state=busy\n" % self.stamp(0)

        def idle_writes(passes):
            writes = 0
            for offset in passes:
                self.append(other)   # herdr's log grows on every event, not only exits
                writes += self.count_state_writes([offset])
            return writes
        self.assertEqual(idle_writes(range(11, 41)), 0, "30 passes with a growing log and no exit: no write")
        import inspect
        source = inspect.getsource(sb.pane_exit_pass)
        guard = "if rotated or not stored_log or"
        self.assertIn(guard, source)
        namespace = dict(sb.__dict__)
        exec(source.replace(guard, "if True or"), namespace)   # the mutant: the size is stored at every pass
        with mock.patch.object(sb, "pane_exit_pass", namespace["pane_exit_pass"]):
            self.assertGreaterEqual(idle_writes(range(41, 51)), 10, "the mutant rewrites the file at each pass: the test sees it")

    def test_the_log_size_is_pinned_in_memory_by_grow_then_truncate_and_a_mutant_each_for_a_stored_size_and_for_no_memory_fails(self):
        """Grow by other events (no write), truncate to a size ABOVE the stored size but BELOW the in-memory size (a rotation seen only against memory:
        one write, the new exit not missed), grow again (no write)."""
        import inspect
        self.three_kinds()
        self.run_pass()
        stored_size = self.log.stat().st_size
        other = "%s  INFO herdr::agent: agent state changed pane=11 state=busy\n" % self.stamp(0)

        def idle_writes(passes):
            writes = 0
            for offset in passes:
                self.append(other)
                writes += self.count_state_writes([offset])
            return writes

        def scenario():
            self.assertEqual(idle_writes(range(11, 31)), 0, "growth by other events: no write")
            grown = self.log.stat().st_size
            new_exit = self.exit_line(-20, 15, 0)
            padding = other * ((stored_size - len(new_exit)) // len(other) + 1)
            self.log.write_text(padding + new_exit)
            truncated = self.log.stat().st_size
            self.assertTrue(stored_size < truncated < grown, "the truncated log is above the stored size and below the in-memory size")
            writes = self.count_state_writes([31])
            exits = [e["detail"]["pane"] for e in self.audit("fleetpane.exit")]
            self.assertEqual(writes, 2, "the rotation: one write for the new exit's mark, one for the log")
            self.assertIn("15", exits, "no exit missed across the truncation")
            self.assertEqual(len([e for e in self.audit("fleetpane.exit_note") if "rotated" in e["detail"]["note"]]), 1, "the truncation is detected against the in-memory size")
            self.assertEqual(idle_writes(range(32, 42)), 0, "growth again: no write")

        source = inspect.getsource(sb.pane_exit_pass)
        mutants = {
            "stored size at every pass": ("if rotated or not stored_log or", "if True or"),
            "no in-memory update": ("    engine.pane_exit_log = {\"size\": size, \"ino\": inode}\n", ""),
        }
        for name, (old, new) in mutants.items():
            self.assertIn(old, source, name)
        scenario()
        for name, (old, new) in mutants.items():
            with self.subTest(mutant=name):
                self.setUp()
                self.three_kinds()
                namespace = dict(sb.__dict__)
                exec(source.replace(old, new), namespace)
                with mock.patch.object(sb, "pane_exit_pass", namespace["pane_exit_pass"]):
                    self.run_pass()
                    with self.assertRaises(AssertionError, msg="the mutant %s passed" % name):
                        scenario()

    def test_each_field_of_the_saved_payload_changes_it_only_for_its_own_reason(self):
        """The payload is {"seen": {key: epoch}, "log": {"size", "ino"}}. seen changes with a new exit or burst, or a key aging out (PANE_EXIT_SEEN_KEEP);
        log.ino with a rotation; log.size with a shrink (rotation) or alongside a change of seen, and never by growth alone."""
        self.three_kinds()
        self.run_pass()
        self.append(self.exit_line(-50, 14, 0))
        self.assertEqual(self.count_state_writes([11]), 2, "seen: a new exit")
        self.log.write_text(self.exit_line(-40, 16, 0))   # shrink
        before = self.count_state_writes([12])
        self.assertGreaterEqual(before, 1, "log.size shrank: a rotation, written")
        self.assertEqual(self.count_state_writes([13, 14]), 0)
        inode = self.log.stat().st_ino
        self.log.unlink()
        self.log.write_text(self.exit_line(-40, 16, 0))   # a new file of the same size: the inode changed
        if self.log.stat().st_ino == inode:
            self.skipTest("the file system reused the inode")
        self.assertEqual(self.count_state_writes([15]), 1, "log.ino: a rotation")
        self.assertEqual(self.count_state_writes([16]), 0)
        stored = sb._read_small(self.world.state, sb.PANE_EXIT_FILE)
        stored["seen"]["old:1"] = self.NOW - sb.PANE_EXIT_SEEN_KEEP - 10   # a key past its keep time
        sb._write_small(self.world.state, sb.PANE_EXIT_FILE, stored)
        self.assertEqual(self.count_state_writes([17]), 1, "seen: a key aged out")
        self.assertEqual(self.count_state_writes([18]), 0)

    def test_the_exits_seen_are_kept_in_the_state_file_so_a_restart_writes_nothing_twice(self):
        self.three_kinds()
        self.run_pass()
        self.assertEqual(len(self.audit("fleetpane.exit")), 3)
        self.assertEqual(len(sb._read_small(self.world.state, sb.PANE_EXIT_FILE)["seen"]), 3)
        self.engine.__dict__.pop("pane_exit_seen", None)   # a restart: nothing in memory, only the file
        self.run_pass(20)
        self.assertEqual(len(self.audit("fleetpane.exit")), 3)

    def test_a_state_file_that_cannot_be_written_does_not_make_the_next_pass_write_the_exits_again(self):
        self.three_kinds()
        with mock.patch.object(sb, "_write_small", side_effect=OSError(28, "No space left")):
            self.run_pass()
            self.run_pass(20)
        self.assertEqual(len(self.audit("fleetpane.exit")), 3)
        self.assertTrue(self.audit("fleetpane.error"))

    def test_an_exit_older_than_an_hour_at_the_first_look_is_not_written(self):
        self.write_log(self.exit_line(-7200, 71, 0))
        self.run_pass()
        self.assertEqual(self.audit("fleetpane.exit"), [])

    def test_the_documentation_names_the_cause_first_the_records_and_where_to_look(self):
        text = (Path(SWITCHBOARD).resolve().parent.parent / "docs" / "switchboard.md").read_text()
        start = text.index("### Why a pane ended")
        section = text[start:text.index("\n### ", start + 5)]
        self.assertLess(section.index("The cause, first"), section.index("Records that existed"))
        self.assertLess(section.index("Records that existed"), section.index("Records that did not exist"))
        existed, missing = section.split("Records that existed")[1].split("Records that did not exist")
        self.assertIn("fleetpane.dead", existed + missing)
        self.assertIn("05:26:07Z", existed)
        self.assertIn("05:26:07Z", missing)
        self.assertIn("fleetpane.exit", section)
        self.assertIn("herdr-server.log", section)
        self.assertIn("slot records", section)
