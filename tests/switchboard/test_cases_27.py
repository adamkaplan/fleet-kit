"""Test classes moved out of bin/test-switchboard (text unchanged): cases_27."""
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


class PR4Base(Base):
    def setUp(self):
        super().setUp()
        self.world = self.make_world()
        self.coder = self.world.sessions["coder"]

    def make_world(self, **kwargs):
        world = World(self, agents=("platform",), **kwargs)
        world.add_agent("coder", fleet={"role": "coder", "reports_to": "platform", "issue": 2})
        return world

    def source(self, kind=None):
        return next(s for s in self.world.engine.sources if isinstance(s, kind or sb.WorkerFacts))

    def derive(self, world=None):
        world = world or self.world
        world.engine.discover(world.clock.now())
        return next(s for s in world.engine.sources if isinstance(s, sb.WorkerFacts))()

    def finish_turn(self, name="coder", lasts=0):
        self.world.v2.start_turn(self.world.sessions[name], "fleet task", fleet=True, lasts=lasts)

    def block(self, name="coder", **kwargs):
        self.world.v2.start_turn(self.world.sessions[name], "fleet task", fleet=True, lasts=86400)
        self.world.herdr.panes[self.world.panes[name]]["status"] = "blocked"
        return self.world.v2.ask_permission(self.world.sessions[name], **kwargs)

    def toasts(self):
        return _toasts(self.world)


class TestWorkerIdleFacts(PR4Base):
    def test_a_finished_worker_is_a_fact_for_the_one_it_reports_to(self):
        self.finish_turn()
        (found,) = self.derive()
        # PR 13: with no report and no decision model the stop fails open into one fact for the boss
        self.assertEqual(found.key, "worker.stopped:%s:%d" % (self.coder, EPOCH * 1000))
        self.assertEqual((found.recipient, found.kind, found.issue, found.sender), ("platform", "worker.stopped", 2, "coder"))
        self.assertEqual(found.created, EPOCH)
        self.assertIn("coder stopped without reporting (success): reply", found.summary)

    def test_deriving_again_gives_the_same_facts_and_writes_nothing(self):
        self.finish_turn()
        first = [f.to_json() for f in self.derive()]
        self.world.tick(30)
        self.assertEqual([f.to_json() for f in self.derive()], first)
        self.assertEqual(self.world.v2.writes, [])
        # the one thing written is the triage of the stop, once (PR 13); deriving again asks nothing more
        self.assertEqual([e["event"] for e in self.world.audit()], ["report.triage"])

    def test_each_turn_has_its_own_key(self):
        self.finish_turn()
        (one,) = self.derive()
        self.world.tick(60)
        self.finish_turn()
        (two,) = self.derive()
        self.assertNotEqual(one.key, two.key)

    def test_a_completion_older_than_the_look_back_is_not_news(self):
        self.finish_turn()
        self.world.clock.t += 25 * 3600
        self.assertEqual(self.derive(), [])

    def test_the_look_back_is_configurable(self):
        world = self.make_world(config={"worker_lookback_hours": 48})
        world.v2.start_turn(world.sessions["coder"], "fleet task", fleet=True)
        world.clock.t += 25 * 3600
        self.assertEqual(len(self.derive(world)), 1)
        world.clock.t += 24 * 3600
        self.assertEqual(self.derive(world), [])

    def test_the_look_back_must_be_a_positive_number(self):
        with self.assertRaises(sb.ConfigError):
            sb.validate_config({"worker_lookback_hours": 0})

    def test_a_worker_that_is_working_or_blocked_is_not_idle(self):
        self.finish_turn()
        self.world.tick(5)
        self.finish_turn(lasts=100)
        self.assertEqual(self.derive(), [])
        self.world.herdr.panes[self.world.panes["coder"]]["status"] = "blocked"
        self.assertEqual(self.derive(), [])

    def test_only_agents_with_a_reports_to_are_workers(self):
        self.finish_turn("platform")
        self.assertEqual(self.derive(), [])
        world = World(self, agents=(), state=self.home / "other-state")
        world.add_agent("loner", fleet={"reports_to": "loner"})
        world.v2.start_turn(world.sessions["loner"], "fleet task", fleet=True)
        self.assertEqual(self.derive(world), [])

    def test_an_ambiguous_worker_is_skipped(self):
        self.finish_turn()
        twin = self.world.add_agent("twin", fleet={"reports_to": "platform"})
        self.world.v2.sessions[twin]["metadata"]["fleet"]["name"] = "coder"
        self.world.v2.start_turn(twin, "fleet task", fleet=True)
        self.assertEqual(self.derive(), [])

    def test_the_summary_is_the_last_reply_cut_short_and_read_once_per_turn(self):
        self.finish_turn()
        self.world.v2.sessions[self.coder]["messages"][-1]["text"] = "word " * 400
        (found,) = self.derive()
        self.assertLessEqual(len(found.summary), len("coder stopped without reporting (success): ") + sb.SUMMARY_CAP)
        self.assertTrue(found.summary.endswith("\u2026"))
        self.derive()
        reads = [c for c in self.world.v2.calls if "type=assistant" in c and "sessionID=" + self.coder in c]
        self.assertEqual(len(reads), 1)

    def test_a_reply_in_content_parts_is_read_too(self):
        self.finish_turn()
        message = self.world.v2.sessions[self.coder]["messages"][-1]
        message.pop("text")
        message["content"] = [{"type": "text", "text": "PONG"}, {"type": "tool"}]
        (found,) = self.derive()
        self.assertTrue(found.summary.endswith(": PONG"))

    def test_one_workers_trouble_never_hides_another(self):
        self.finish_turn()
        other = self.world.add_agent("coder2", fleet={"reports_to": "platform"})
        self.world.v2.start_turn(other, "fleet task", fleet=True)
        real = self.world.engine.v2.message_list

        def flaky(session_id, **kwargs):
            if session_id == self.coder and kwargs.get("type") == "assistant":
                raise sb.V2Error("timeout", None, "slow")
            return real(session_id, **kwargs)

        with mock.patch.object(self.world.engine.v2, "message_list", flaky):
            facts = self.derive()
        self.assertEqual([f.sender for f in facts], ["coder2"])
        self.assertIn("source.error", [e["event"] for e in self.world.audit()])

    def test_the_worker_source_is_the_one_a_fault_removes(self):
        self.finish_turn()
        os.environ[sb.FAULT_ENV] = "no-worker-source"
        self.assertEqual(self.derive(), [])
        os.environ.pop(sb.FAULT_ENV)
        self.assertEqual(len(self.derive()), 1)

    def test_the_lab_can_ignore_what_happened_before_a_play(self):
        self.finish_turn()
        os.environ[sb.LAB_WORKER_SINCE_ENV] = str(EPOCH + 10)
        self.assertEqual(self.derive(), [])
        os.environ[sb.LAB_WORKER_SINCE_ENV] = str(EPOCH - 10)
        self.assertEqual(len(self.derive()), 1)
        os.environ[sb.LAB_WORKER_SINCE_ENV] = "soon"
        with self.assertRaises(sb.FactError):
            self.derive()

    def test_outside_the_lab_the_since_variable_is_ignored(self):
        self.finish_turn()
        os.environ.pop(sb.LAB_ENV)
        os.environ[sb.LAB_WORKER_SINCE_ENV] = str(EPOCH + 10)
        self.assertEqual(len(self.derive()), 1)

    def test_a_read_only_engine_derives_without_writing(self):
        self.finish_turn()
        engine = self.world.new_engine(writable=False)
        engine.discover(self.world.clock.now())
        self.assertEqual(len(engine.collect_facts()[0]), 1)
        self.assertEqual(self.world.v2.writes, [])


class TestWorkerDelivery(PR4Base):
    def test_a_worker_finishing_is_delivered_once_as_a_wake_with_its_issue(self):
        self.finish_turn()
        self.world.tick(90)
        report = self.world.engine.run_pass()
        self.assertEqual([s["action"] for s in report["sent"]], ["wake"])
        (message,) = self.world.admissions("platform")
        self.assertEqual(message["keys"], ["worker.stopped:%s:%d" % (self.coder, EPOCH * 1000)])
        self.assertIn("(issue #2)", message["text"])
        self.assertIn("worker.stopped from coder", message["text"])
        for _ in range(3):
            self.world.tick(5)
            self.assertEqual(self.world.engine.run_pass()["sent"], [])
        self.assertEqual(len(self.world.admissions("platform")), 1)

    def test_a_restarted_daemon_does_not_resend_what_the_transcript_holds(self):
        self.finish_turn()
        self.world.tick(90)
        self.world.engine.run_pass()
        self.world.engine = self.world.new_engine()
        self.world.tick(30)
        self.assertEqual(self.world.engine.run_pass()["sent"], [])
        self.assertEqual(len(self.world.admissions("platform")), 1)

    def worker_keys_sent(self):
        return [k for a in self.world.admissions("platform") for k in a["keys"] if k.startswith("worker.stopped")]

    def deliver_then_a_later_fact(self, fault=None):
        self.finish_turn()
        self.world.tick(90)
        self.world.engine.run_pass()
        self.world.fact("platform", "lab.fact:later")
        self.world.tick(90)
        if fault:
            os.environ[sb.FAULT_ENV] = fault
        self.world.engine.run_pass()

    def test_a_key_in_the_transcript_is_never_sent_again_in_a_later_message(self):
        self.deliver_then_a_later_fact()
        self.assertEqual(len(self.worker_keys_sent()), 1)

    def test_without_that_check_the_later_message_carries_it_again(self):
        self.deliver_then_a_later_fact("no-dedupe")
        self.assertEqual(len(self.worker_keys_sent()), 2)

    def test_an_orchestrator_that_is_gone_holds_the_item(self):
        self.finish_turn()
        del self.world.herdr.panes[self.world.panes["platform"]]
        self.world.tick(90)
        report = self.world.engine.run_pass()
        self.assertEqual(report["sent"], [])
        self.assertEqual(report["held"][0]["recipient"], "platform")

    def test_engaged_with_the_orchestrator_the_item_is_a_note(self):
        self.world.you("platform")
        self.finish_turn()
        self.world.tick(90)
        self.assertEqual([s["action"] for s in self.world.engine.run_pass()["sent"]], ["note"])
        self.assertEqual(self.world.model_calls("platform", "turn_start")[-1]["inputs"][0]["type"], "user")

    def test_a_long_transcript_does_not_hide_an_old_delivery(self):
        # Only synthetic messages are read for keys, so chatter cannot push a delivery out of the read.
        self.finish_turn()
        self.world.tick(90)
        self.world.engine.run_pass()
        for n in range(sb.SYNTHETIC_PAGE + 20):
            self.world.v2._message(self.world.v2.sessions[self.world.sessions["platform"]], "assistant", "chat", None,
                                   self.world.clock.now())
        self.world.tick(5)
        self.assertEqual(self.world.engine.run_pass()["sent"], [])
        self.assertEqual(self.world.engine.run_pass()["held"], [])
        reads = [c for c in self.world.v2.calls if "type=synthetic" in c]
        self.assertTrue(reads)


class TestWorkerBlockedFacts(PR4Base):
    def test_a_pending_permission_request_is_a_blocked_fact(self):
        ask = self.block()
        (found,) = self.derive()
        self.assertEqual(found.key, "worker.blocked:%s:%s" % (self.coder, ask["id"]))
        self.assertEqual((found.recipient, found.kind, found.issue, found.sender, found.batch),
                         ("platform", "worker.blocked", 2, "coder", False))
        self.assertIn("shell echo hi", found.summary)

    def test_a_request_with_its_time_is_batched_from_that_time(self):
        self.block(timed=True)
        (found,) = self.derive()
        self.assertTrue(found.batch)
        self.assertEqual(found.created, EPOCH)

    def test_only_a_blocked_worker_is_asked(self):
        self.world.v2.ask_permission(self.coder)  # herdr says idle: nothing is read
        self.assertEqual(self.derive(), [])
        self.assertFalse([c for c in self.world.v2.calls if "session.permission.list" in c])

    def test_when_you_answer_the_fact_is_gone(self):
        self.block()
        self.assertEqual(len(self.derive()), 1)
        self.world.herdr.panes[self.world.panes["coder"]]["status"] = None
        self.world.v2.answer_permissions(self.coder)
        kinds = [f.kind for f in self.derive()]
        self.assertEqual(kinds, ["worker.stopped"])  # PR 13: it stopped, and never reported

    def test_the_blocked_fact_reaches_the_orchestrator_at_once_and_the_human_gets_one_toast(self):
        self.block()
        self.world.engine.run_pass()
        self.assertEqual(len(self.world.admissions("platform")), 1)
        (toast,) = self.toasts()
        self.assertIn("coder", toast["title"])
        self.assertIn("shell echo hi", toast["body"])
        self.assertIn("issue #2", toast["body"])
        for _ in range(3):
            self.world.tick(5)
            self.world.engine.run_pass()
        self.assertEqual(len(self.toasts()), 1, "once per request, not once per pass")
        self.assertEqual(len(self.world.admissions("platform")), 1)
        events = [(e["event"], e["phase"]) for e in self.world.audit() if e["event"] == "herdr.notification"]
        self.assertEqual(events, [("herdr.notification", "intent"), ("herdr.notification", "result")])

    def test_a_new_request_after_the_answer_is_a_new_toast(self):
        self.block()
        self.world.engine.run_pass()
        self.world.herdr.panes[self.world.panes["coder"]]["status"] = None
        self.world.v2.answer_permissions(self.coder)
        self.world.tick(5)
        self.world.engine.run_pass()
        self.block()
        self.world.tick(5)
        self.world.engine.run_pass()
        self.assertEqual(len(self.toasts()), 2)

    def test_a_toast_that_failed_is_tried_again_next_pass(self):
        self.block()
        failing = mock.patch.object(self.world.engine.herdr, "notification_show",
                                    side_effect=[sb.HerdrError("exit", "no ui"), {"shown": True, "reason": None}])
        with failing as shown:
            self.world.engine.run_pass()
            self.world.tick(5)
            self.world.engine.run_pass()
            self.world.tick(5)
            self.world.engine.run_pass()
        self.assertEqual(shown.call_count, 2)
        results = [e["ok"] for e in self.world.audit() if e["event"] == "herdr.notification" and e["phase"] == "result"]
        self.assertEqual(results, [False, True])

    def test_a_read_only_engine_never_toasts(self):
        self.block()
        engine = self.world.new_engine(writable=False)
        engine.run_pass()
        self.assertEqual(self.toasts(), [])

    def test_there_is_one_toast_path_the_render_step(self):
        """PR 3's render owns every toast; a second mechanism would be a second way to do it."""
        source = switchboard_source()
        self.assertNotIn("ToastBoard", source)
        calls = [n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Call)
                 and isinstance(n.func, ast.Attribute) and n.func.attr == "notification_show"]
        self.assertEqual(len(calls), 1, "only render_toast asks herdr for a toast")

    def test_a_reason_toasts_once_and_toasts_again_after_it_lapses(self):
        ask = self.block()
        self.world.engine.run_pass()
        self.world.tick(5)
        self.world.engine.run_pass()
        self.assertEqual(len(self.toasts()), 1, "a steady reason is toasted once")
        self.world.v2.answer_permissions(self.world.sessions["coder"])
        self.world.herdr.panes[self.world.panes["coder"]]["status"] = None
        self.world.tick(5)
        self.world.engine.run_pass()
        self.world.tick(5)
        self.block()
        self.world.engine.run_pass()
        self.assertEqual(len(self.toasts()), 2, "the reason came back after it lapsed")

    def test_questions_are_blocked_facts_too(self):
        self.block()
        self.world.v2.__dict__.setdefault("forms", {})[self.coder] = [{"id": "frm_1", "title": "Which database?"}]
        found = self.derive()
        self.assertEqual(len(found), 2)
        question = next(f for f in found if f.key.endswith(":frm_1"))
        self.assertIn("question", question.summary)
        self.assertIn("Which database?", question.summary)

    def test_a_v2_without_the_form_operation_is_asked_once(self):
        self.block()
        with mock.patch.object(FakeV2, "op_session_form_list", None):
            self.assertEqual(len(self.derive()), 1)
            self.derive()
            self.derive()
        self.assertTrue(self.source()._no_forms)
        self.assertEqual(len([c for c in self.world.v2.calls if "session.form.list" in c]), 1)

    def test_one_workers_permission_failure_never_hides_another(self):
        self.block()
        other = self.world.add_agent("coder2", fleet={"reports_to": "platform"})
        self.world.v2.start_turn(other, "fleet task", fleet=True)
        real = self.world.engine.v2.permission_list

        def failing(session_id):
            raise sb.V2Error("timeout", None, "slow")

        with mock.patch.object(self.world.engine.v2, "permission_list", failing):
            facts = self.derive()
        self.assertEqual([f.sender for f in facts], ["coder2"])
        self.assertEqual(self.source().toasts(), [])


class TestReminders(PR4Base):
    def remind(self, to="platform", delay=600, text="look at the build", **kwargs):
        return sb.add_reminder(self.world.state, to, self.world.clock.now() + delay, self.world.clock.now(),
                               text, **kwargs)

    def reminder_facts(self):
        return self.source(sb.ReminderFacts)()

    def keyed(self, sender="a", key="k", **kw):
        return self.remind(sender=sender, key=key, **kw)

    def test_key_replaces_pending_of_same_owner_and_key_only(self):
        self.keyed("b")
        self.keyed("a", key="j")
        self.keyed("a")
        self.keyed("a")
        items = sb.read_reminders(self.world.state)
        count = lambda o, k: len([i for i in items if i.get("from") == o and i.get("key") == k])
        self.assertEqual((count("a", "k"), count("b", "k"), count("a", "j")), (1, 1, 1))

    def test_without_key_both_stay_and_have_no_key_field(self):
        self.remind(sender="a")
        self.remind(sender="a")
        items = sb.read_reminders(self.world.state)
        self.assertEqual(len(items), 2)
        self.assertTrue(all("key" not in i for i in items))

    def test_superseded_fired_reminder_is_dropped_with_one_audit_line(self):
        old = self.keyed(delay=10)
        new = self.keyed(delay=20)
        sb.write_reminders(self.world.state, [old, new])   # both pending, as after a race
        self.world.tick(30)
        facts = self.reminder_facts()
        self.assertEqual([f.key for f in facts], ["reminder:" + new["id"]])
        drops = [e for e in self.world.audit() if e["event"] == "reminder.drop_superseded"]
        self.assertEqual(len(drops), 1)
        self.assertIn(old["id"], json.dumps(drops[0]))
        self.assertIn(new["id"], json.dumps(drops[0]))

    def test_other_owner_or_key_is_not_dropped_at_delivery(self):
        self.keyed("a", delay=10)
        self.keyed("b", delay=11)
        self.keyed("a", key="j", delay=12)
        self.world.tick(30)
        self.assertEqual(len(self.reminder_facts()), 3)
        self.assertEqual([e for e in self.world.audit() if e["event"] == "reminder.drop_superseded"], [])

    def test_late_delivery_says_so(self):
        self.remind(delay=10)
        self.world.tick(10 + 7 * 60)
        (late,) = self.reminder_facts()
        self.assertIn("late by 7 min", late.summary)

    def test_slightly_late_delivery_has_no_note(self):
        self.remind(delay=10)
        self.world.tick(10 + 2 * 60)
        (fact,) = self.reminder_facts()
        self.assertNotIn("late by", fact.summary)

    def test_long_text_warns_at_arming(self):
        for n, expect in ((4003, True), (4000, False)):
            with self.subTest(n=n):
                import argparse, io
                args = argparse.Namespace(name="platform", when="10m", text=["x" * n], issue=None, until_closed=None,
                                          until_merged=None, keep_if_closed=True, key=None, sender="a",
                                          list_mine=False, cancel=None)
                err = io.StringIO()
                with mock.patch.object(sb, "build_engine", return_value=(self.world.engine, self.world.state, None)), \
                        mock.patch.dict(os.environ, {sb.LAB_ENV: "1"}), \
                        mock.patch.object(sb, "resolve_for_sender", return_value=(None, None)), \
                        mock.patch.object(sys, "stderr", err), mock.patch.object(sys, "stdout", io.StringIO()):
                    sb.cmd_remind(args, None, self.world.clock.now)
                warn = [l for l in err.getvalue().splitlines() if "4000" in l and "over" in l]
                self.assertEqual(len(warn), 1 if expect else 0)
                if expect:
                    self.assertIn("4003 characters, over the 4000", warn[0])

    def test_every_remind_flag_is_tested_and_documented(self):
        import argparse
        parser = sb.build_parser()
        sub = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)][0]
        flags = {o for act in sub.choices["remind"]._actions for o in act.option_strings if o.startswith("--") and o != "--help"}
        self.assertIn("--key", flags)
        here = os.path.dirname(os.path.abspath(__file__))
        docs = open(os.path.join(here, "..", "..", "docs", "switchboard.md")).read()
        me = open(os.path.abspath(__file__)).read()
        me += open(os.path.join(here, "..", "..", "bin", "test-switchboard")).read()
        for flag in sorted(flags):
            with self.subTest(flag=flag):
                self.assertIn(flag, docs)
                self.assertGreater(me.count('"%s"' % flag) + me.count("'%s'" % flag) + me.count("%s " % flag), 0)

    def test_text_cap_is_the_message_cap(self):
        self.assertEqual(sb.TEXT_CAP, sb.MESSAGE_CAP)

    def test_older_fired_is_delivered_when_newer_is_in_the_future(self):
        old = self.keyed(delay=10)
        new = self.keyed(delay=6 * 3600)
        sb.write_reminders(self.world.state, [old, new])
        self.world.tick(30)
        self.assertEqual([f.key for f in self.reminder_facts()], ["reminder:" + old["id"]])
        self.assertEqual([e for e in self.world.audit() if e["event"] == "reminder.drop_superseded"], [])

    def test_arming_keeps_a_fired_undelivered_one(self):
        old = self.keyed(delay=10)
        self.world.tick(30)
        self.keyed(delay=600)
        self.assertIn(old["id"], [i["id"] for i in sb.read_reminders(self.world.state)])

    def test_keyed_without_a_string_sender_replaces_nothing(self):
        for sender in (None, ""):
            with self.subTest(sender=sender):
                self.keyed(sender)
                self.keyed(sender)
                self.assertGreaterEqual(len([i for i in sb.read_reminders(self.world.state) if i.get("from") == sender]), 2)
                sb.write_reminders(self.world.state, [])

    def test_keyed_arming_without_sender_is_refused(self):
        import argparse, io
        args = argparse.Namespace(name="platform", when="10m", text=["x"], issue=None, until_closed=None, until_merged=None,
                                  keep_if_closed=True, key="k", sender=None, list_mine=False, cancel=None)
        with mock.patch.object(sb, "build_engine", return_value=(self.world.engine, self.world.state, None)), \
                mock.patch.object(sb, "identify_caller", return_value=None), \
                mock.patch.object(sb, "resolve_for_sender", return_value=(None, None)), \
                mock.patch.object(sys, "stderr", io.StringIO()), mock.patch.object(sys, "stdout", io.StringIO()):
            code = sb.cmd_remind(args, None, self.world.clock.now)
        self.assertEqual(code, sb.EXIT_USAGE)
        self.assertEqual(sb.read_reminders(self.world.state), [])

    def test_late_note_is_kept_when_the_text_is_cut(self):
        self.remind(delay=10, text="y" * 3995)
        self.world.tick(10 + 7 * 60)
        (fact,) = self.reminder_facts()
        self.assertEqual(fact.summary, "y" * 3995 + " (late by 7 min)")   # #1355: never cut here; compose carries it in parts
        self.assertTrue(fact.summary.endswith(" (late by 7 min)"))

    def test_late_note_text_is_exact(self):
        self.remind(delay=10, text="look")
        self.world.tick(10 + 7 * 60)
        (fact,) = self.reminder_facts()
        self.assertEqual(fact.summary, "look (late by 7 min)")

    def test_drop_with_failing_remove_keeps_item_and_writes_no_audit(self):
        old = self.keyed(delay=10)
        new = self.keyed(delay=20)
        sb.write_reminders(self.world.state, [old, new])
        self.world.tick(30)
        with mock.patch.object(sb, "drop_superseded_item", return_value=False):
            self.reminder_facts()
        self.assertEqual([e for e in self.world.audit() if e["event"] == "reminder.drop_superseded"], [])
        self.assertIn(old["id"], [i["id"] for i in sb.read_reminders(self.world.state)])

    def test_key_is_cut_at_80_characters(self):
        import argparse, io
        args = argparse.Namespace(name="platform", when="15m", text=["x"], issue=None, until_closed=None, until_merged=None,
                                  keep_if_closed=True, key="k" * 90, sender="a", list_mine=False, cancel=None)
        with mock.patch.object(sb, "build_engine", return_value=(self.world.engine, self.world.state, None)), \
                mock.patch.dict(os.environ, {sb.LAB_ENV: "1"}), mock.patch.object(sb, "resolve_for_sender", return_value=(None, None)), \
                mock.patch.object(sys, "stderr", io.StringIO()), mock.patch.object(sys, "stdout", io.StringIO()):
            sb.cmd_remind(args, None, self.world.clock.now)
        self.assertEqual(sb.read_reminders(self.world.state)[0]["key"], "k" * 79 + "…")

    def _gated_newer(self, verdict):
        old = self.keyed(delay=10)
        new = self.keyed(delay=20, condition={"until_closed": "acme/api#1"})
        sb.write_reminders(self.world.state, [old, new])
        self.world.tick(30)
        src = self.source(sb.ReminderFacts)
        src.verdict = lambda item: verdict
        return old, new, src()

    def test_older_is_delivered_when_newer_is_gated_by_a_met_condition(self):
        old, new, facts = self._gated_newer("acme/api#1 is closed")
        self.assertEqual([f.key for f in facts], ["reminder:" + old["id"]])
        self.assertEqual([e for e in self.world.audit() if e["event"] == "reminder.drop_superseded"], [])

    def test_older_is_dropped_when_newer_verdict_is_unresolved_because_the_newer_is_delivered(self):
        old, new, facts = self._gated_newer(None)
        self.assertEqual([f.key for f in facts], ["reminder:" + new["id"]], "#2243 (#2292): an unreadable condition delivers, so the newer replaces the older")

    def test_older_is_dropped_when_newer_will_be_delivered(self):
        old, new, facts = self._gated_newer("deliver")
        self.assertEqual([f.key for f in facts], ["reminder:" + new["id"]])

    def test_cancel_between_read_and_drop_keeps_the_older(self):
        old = self.keyed(delay=10)
        new = self.keyed(delay=20)
        sb.write_reminders(self.world.state, [old, new])
        self.world.tick(30)
        rm = sb
        old_hook = rm.DROP_HOOK
        rm.DROP_HOOK = lambda: sb.remove_reminders(self.world.state, {new["id"]})
        try:
            facts = self.reminder_facts()
        finally:
            rm.DROP_HOOK = old_hook
        self.assertEqual([i["id"] for i in sb.read_reminders(self.world.state)], [old["id"]])
        self.assertEqual([e for e in self.world.audit() if e["event"] == "reminder.drop_superseded"], [])

    def test_cut_body_shows_an_ellipsis_before_the_note(self):
        for n in (4000, 4003):
            sb.write_reminders(self.world.state, [])
            self.remind(delay=10, text="y" * n)
            self.world.tick(10 + 7 * 60)
            (fact,) = self.reminder_facts()
            self.assertEqual(fact.summary, "y" * n + " (late by 7 min)")   # #1355: the body is never cut by the note; compose carries an over-cap text in parts
            sb.write_reminders(self.world.state, [])

    # ---- #1401: cancel a chain by owner and key; a copy on its way is re-checked at the delivery step

    def audit_events(self, event):
        return [e for e in self.world.audit() if e["event"] == event]

    def run_cli(self, *argv):
        with captured() as (out, err):
            code = sb.main(list(argv), self.world.route, self.world.clock.now, lambda s: None)
        return code, out.getvalue(), err.getvalue()

    def test_a_delivered_copy_is_not_recalled_and_a_second_cancel_writes_no_second_line(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        sent = self.keyed(delay=10)
        self.world.tick(10)
        self.assertEqual(len(self.world.engine.run_pass()["sent"]), 1)   # delivered and pruned
        self.keyed(delay=600)
        code, _, err = self.run_cli("remind", "--cancel-key", "k", "--from", "a")
        self.assertEqual(code, 0, err)
        code, _, _ = self.run_cli("remind", "--cancel-key", "k", "--from", "a")
        self.assertEqual(code, 2)
        self.assertEqual(len(self.audit_events("reminder.cancelled")), 1)
        self.assertEqual(len(self.world.admissions("platform")), 1, "no retraction is sent")
        self.assertEqual(self.world.admissions("platform")[0]["keys"], ["reminder:" + sent["id"]])

    def test_every_path_that_removes_or_skips_a_reminder_is_in_the_docs_table(self):
        here = os.path.dirname(os.path.abspath(__file__))
        src = open(os.path.join(here, "..", "..", "bin", "switchboard", "reminders.py")).read()
        docs = open(os.path.join(here, "..", "..", "docs", "switchboard.md")).read()
        table = docs[docs.index("Where a reminder is dropped"):]
        for place in sorted({"remove_reminders", "drop_superseded_item", "superseded", "verdict", "until_closed", "prune_delivered_reminders"} & {w for w in re.findall(r"[A-Za-z_]+", src)}):
            with self.subTest(place=place):
                self.assertIn(place, table)

    def test_every_drop_replace_delay_place_is_in_the_docs_table(self):
        here = os.path.dirname(os.path.abspath(__file__))
        src = open(os.path.join(here, "..", "..", "bin", "switchboard", "reminders.py")).read()
        docs = open(os.path.join(here, "..", "..", "docs", "switchboard.md")).read()
        table = docs[docs.index("Where a reminder is dropped"):]
        places = set(re.findall(r'"(reminder\.drop[a-z_]*)"', src)) | {"late by", "TEXT_CAP", "reminders_lock", "--cancel"}
        for place in sorted(places):
            with self.subTest(place=place):
                self.assertIn(place, table)

    def test_when_is_a_delay_or_a_zoned_time(self):
        self.assertEqual(sb.parse_when("30m", 100), 100 + 1800)
        self.assertEqual(sb.parse_when("+2h", 0), 7200)
        self.assertEqual(sb.parse_when("1d", 0), 86400)
        self.assertEqual(sb.parse_when("45s", 5), 50)
        self.assertEqual(sb.parse_when("2030-01-02T09:00:00Z", 0), 1893574800.0)
        self.assertEqual(sb.parse_when("2030-01-02T10:00:00+01:00", 0), 1893574800.0)
        for bad in ("soon", "30", "30x", "2030-01-02T09:00:00", "-5m", ""):
            with self.subTest(bad=bad), self.assertRaises(sb.ReminderError):
                sb.parse_when(bad, 0)

    def test_the_file_is_private_and_written_whole(self):
        self.remind()
        path = self.world.state / sb.REMINDERS
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(len(json.loads(path.read_text())["reminders"]), 1)
        self.assertEqual([p.name for p in self.world.state.iterdir() if p.name.endswith(".tmp")], [])

    def test_a_write_that_fails_leaves_the_old_file_and_no_temporary(self):
        self.remind(text="first")
        path = self.world.state / sb.REMINDERS
        before = path.read_text()
        with mock.patch.object(sb.json, "dump", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.remind(text="second")
        self.assertEqual(path.read_text(), before)
        self.assertEqual([p.name for p in self.world.state.iterdir() if ".tmp" in p.name], [])

    def test_a_reminder_is_a_fact_only_once_it_is_due(self):
        self.remind(delay=600, issue=2, sender="coder")
        self.assertEqual(self.reminder_facts(), [])
        self.world.tick(600)
        (found,) = self.reminder_facts()
        self.assertTrue(found.key.startswith("reminder:"))
        self.assertEqual((found.recipient, found.kind, found.issue, found.sender, found.batch, found.created),
                         ("platform", "reminder", 2, "coder", False, EPOCH + 600))
        self.assertEqual(found.summary, "look at the build")

    # ---- #1468: a late reminder copy is marked, copies of one reminder are one line

    def copies(self, count, sender="coder", to="platform", text="look at the build", step=60):
        now = self.world.clock.now()
        for n in range(count):
            sb.add_reminder(self.world.state, to, now + 1 + n * step, now, text, sender=sender, key=("k%d-%s-%s-%s" % (n, sender, to, text) if n % 2 else None))

    def test_s2_a_copy_fired_45_minutes_before_delivery_starts_with_the_delayed_mark(self):
        self.remind(delay=10)
        self.world.tick(10 + 45 * 60)
        (found,) = self.reminder_facts()
        sent = time.strftime("%H:%MZ", time.gmtime(EPOCH + 10))
        self.assertEqual(found.summary.splitlines()[0], "delayed: sent " + sent)
        self.assertEqual(found.summary.splitlines()[1:], ["look at the build"])

    def test_s3_a_copy_fired_10_minutes_before_delivery_is_unchanged(self):
        self.remind(delay=10)
        self.world.tick(10 + 600)
        (found,) = self.reminder_facts()
        self.assertEqual(found.summary, "look at the build (late by 10 min)")
        self.assertNotIn("delayed:", found.summary)

    def deliveries(self):
        self.world.engine.run_pass()
        return self.world.admissions("platform")

    def test_s4_s5_thirty_fired_copies_are_one_delivery_all_acknowledged_none_again(self):
        self.copies(30)
        self.world.tick(30 * 60 + 40 * 60)
        sent = self.deliveries()
        self.assertEqual(len(sent), 1, sent)
        self.assertIn("30 copies", sent[0]["text"])
        newest = time.strftime("%H:%MZ", time.gmtime(EPOCH + 1 + 29 * 60))
        self.assertIn("newest sent " + newest, sent[0]["text"])
        self.assertIn("delayed: sent " + newest, sent[0]["text"])
        self.assertEqual(len(sent[0]["keys"]), 30)
        self.world.tick(10)
        self.assertEqual(len(self.deliveries()), 1, "none delivered again")

    def test_s6_another_sender_recipient_or_text_is_never_merged(self):
        self.copies(2)
        self.copies(2, sender="other")
        self.copies(2, text="another text")
        self.world.tick(3 * 60)
        facts = sb.merge_reminder_copies(self.reminder_facts())
        self.assertEqual(len(facts), 3, [f.summary for f in facts])
        self.assertEqual(sorted(len(getattr(f, "members", [])) for f in facts), [2, 2, 2])
        self.copies(2, to="coder")
        self.world.tick(3 * 60)
        other = [f for f in self.reminder_facts() if f.recipient == "coder"]
        self.assertEqual(len(sb.merge_reminder_copies(self.reminder_facts())), 4)
        self.assertEqual(len(other), 2)

    def test_a_due_reminder_is_delivered_and_leaves_the_store_in_the_pass_and_is_sent_once(self):
        item = self.remind(delay=10)
        self.world.tick(10)
        self.assertEqual(len(self.world.engine.run_pass()["sent"]), 1)
        (message,) = self.world.admissions("platform")
        self.assertEqual(message["keys"], ["reminder:" + item["id"]])
        self.assertEqual(sb.read_reminders(self.world.state), [], "pruned in the pass that saw it delivered")
        self.world.tick(5)
        self.assertEqual(self.world.engine.run_pass()["sent"], [])

    def test_a_reminder_stays_until_it_is_delivered(self):
        self.remind(delay=10)
        del self.world.herdr.panes[self.world.panes["platform"]]
        self.world.tick(10)
        self.world.engine.run_pass()
        self.assertEqual(len(sb.read_reminders(self.world.state)), 1)

    def test_pruning_removes_only_the_delivered_ones(self):
        one, two = self.remind(delay=10), self.remind(to="coder", delay=10)
        self.world.tick(10)
        del self.world.herdr.panes[self.world.panes["coder"]]
        self.world.engine.run_pass()
        self.assertEqual([r["id"] for r in sb.read_reminders(self.world.state)], [two["id"]])

    def test_a_crash_between_delivery_and_pruning_sends_nothing_twice(self):
        item = self.remind(delay=10)
        self.world.tick(10)
        with mock.patch.object(sb, "remove_reminders", side_effect=RuntimeError("killed")):   # #2243 (#2292): the release removes what it delivered; a crash there leaves it in the store
            self.world.engine.run_pass()
        self.assertEqual(len(sb.read_reminders(self.world.state)), 1)
        self.world.engine = self.world.new_engine()
        self.world.tick(5)
        self.assertEqual(self.world.engine.run_pass()["sent"], [])
        self.assertEqual(sb.read_reminders(self.world.state), [])
        self.assertEqual(len(self.world.admissions("platform")), 1)

    def test_a_corrupt_file_is_reported_and_never_overwritten(self):
        path = self.world.state / sb.REMINDERS
        path.write_text("{not json")
        report = self.world.engine.run_pass()   # #2243 (#2292): the reminders are released by the pass, not read as a fact source
        self.assertTrue(("reminders", "release") in [(e["subject"], e["step"]) for e in report["errors"]] and all("ReminderError" in e["error"] for e in report["errors"]) and "error" in [e["event"] for e in self.world.audit()], report["errors"])
        with self.assertRaises(sb.ReminderError):
            self.remind()
        self.assertEqual(path.read_text(), "{not json")

    def test_a_reminder_needs_a_recipient_and_text(self):
        for to, text in (("", "x"), ("platform", "  ")):
            with self.assertRaises(sb.ReminderError):
                sb.add_reminder(self.world.state, to, 1, 0, text)

    def test_deleting_the_state_directory_loses_the_audit_and_reminders_not_yet_due_and_nothing_else(self):
        self.finish_turn()
        self.remind(delay=3600)
        self.world.tick(60)
        self.world.engine.run_pass()      # nothing is due yet
        self.world.engine.audit.append("daemon", "note", None, {"n": 1})
        self.assertTrue(self.world.audit())
        shutil.rmtree(str(self.world.state))
        sb.ensure_state_dir(self.world.state)
        self.world.engine = self.world.new_engine()
        self.world.tick(60)
        report = self.world.engine.run_pass()
        self.assertEqual(len(report["sent"]), 1, "the worker's finished turn is still delivered")
        self.world.tick(5)
        self.assertEqual(self.world.engine.run_pass()["sent"], [])
        self.assertEqual(len(self.world.admissions("platform")), 1)
        self.assertEqual(sb.read_reminders(self.world.state), [], "the reminder is the loss")
        self.world.tick(3600)
        self.assertEqual(self.world.engine.run_pass()["sent"], [])


class TestReminderTtl(PR4Base):
    def setUp(self):
        super().setUp()
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
    def arm(self, *argv):
        with captured() as (out, err):
            code = sb.main(["remind"] + list(argv), self.world.route, self.world.clock.now, lambda s: None)
        return code, err.getvalue()
    def test_s8_a_re_arm_stores_its_own_ttl(self):
        self.assertEqual(self.arm("platform", "1h", "--key", "k", "--ttl", "30m", "--from", "coder", "x")[0], 0)
        self.assertEqual(self.arm("platform", "1h", "--key", "k", "--ttl", "2h", "--from", "coder", "x")[0], 0)
        (item,) = sb.read_reminders(self.world.state)
        self.assertEqual(item["ttl"], 7200)


class TestRemindCLI(PR4Base):
    def setUp(self):
        super().setUp()
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        self.state_dir = self.world.state

    def main(self, *argv):
        with captured() as (out, err):
            code = sb.main(list(argv), self.world.route, self.world.clock.now, lambda s: None)
        return code, out.getvalue(), err.getvalue()

    def test_remind_stores_one_reminder_and_audits_it(self):
        code, out, err = self.main("remind", "platform", "30m", "--issue", "2", "--from", "coder", "check", "the", "build")
        self.assertEqual(code, 0, err)
        (item,) = sb.read_reminders(self.world.state)
        self.assertEqual((item["to"], item["text"], item["issue"], item["from"], item["at"]),
                         ("platform", "check the build", 2, "coder", EPOCH + 1800))
        self.assertEqual(out.strip(), item["id"])
        self.assertIn("reminder.add", [e["event"] for e in self.world.audit()])

    # ---- #1355: a text over the message cap is refused, or carried in full from a file, in parts
    def text_file(self, text):
        path = os.path.join(tempfile.mkdtemp(prefix="remind-file-"), "text.txt")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        self.addCleanup(shutil.rmtree, os.path.dirname(path), True)
        return path

    def arm_from_file(self, text, *extra):
        code, out, err = self.main("remind", "platform", "1m", "--from", "coder", "--text-file", self.text_file(text), *extra)
        self.assertEqual(code, 0, err)
        return out.strip()

    def deliver_all(self, leave=None):
        """Run passes until the reminder is delivered: the texts of every message, in order, with the events (send / acknowledgement) between them."""
        events, texts = [], []
        real_send, real_ack = self.world.engine.v2.synthetic, sb.Switchboard._acknowledge
        def send(session_id, text, *args, **kwargs):
            texts.append(text)
            events.append("send")
            return real_send(session_id, text, *args, **kwargs)
        def ack(engine, keys):
            mine = [k for k in keys if re.fullmatch(r"reminder:[0-9a-f]+", k)]   # a part has its own id (`#partN`): not the key
            if mine:
                events.append(("ack", mine))
            return real_ack(engine, keys)
        with mock.patch.object(self.world.engine.v2, "synthetic", send), mock.patch.object(sb.Switchboard, "_acknowledge", ack):
            self.world.tick(61)   # due, and not late enough for the note
            for _ in range(40):
                self.world.engine.run_pass()
                self.world.tick(5)
                if leave is not None and len(texts) >= leave:
                    break
        return texts, events

    @staticmethod
    def body_of(texts):
        """The reminder text re-joined from the delivered messages, exactly: the header and the `(part i of n)` label are removed, an indented line loses its indent, and a line split over parts
        (`(line continues)` at the end of one piece and the start of the next) is joined back with nothing between."""
        pieces = []
        for text in texts:
            found = re.search(r"\n- reminder from \w+: (?:\(part \d+ of \d+\)\n)?", text)
            body = text[found.end():] if found else re.sub(r"^\[switchboard\] .*?\): ", "", text, count=1, flags=re.S)
            pieces.append("\n".join(l[2:] if l.startswith("  ") else l for l in body.split("\n")))
        out = pieces[0]
        for piece in pieces[1:]:
            if out.endswith(" " + sb.LINE_CONTINUES) and piece.startswith(sb.LINE_CONTINUES + " "):
                out = out[:-len(" " + sb.LINE_CONTINUES)] + piece[len(sb.LINE_CONTINUES + " "):]
            else:
                out += "\n" + piece
        return out

    def test_1355_s2_a_text_over_the_cap_with_no_file_is_refused_and_nothing_is_armed(self):
        for size in (4001, 4100, 12000):
            code, out, err = self.main("remind", "platform", "1m", "--from", "coder", "w" * size)
            self.assertNotEqual(code, 0, size)
            self.assertIn("--text-file", err)
            self.assertIn(str(size), err)
            self.assertEqual(out, "")
            self.assertEqual(sb.read_reminders(self.world.state), [])
            self.assertNotIn("reminder.add", [e["event"] for e in self.world.audit()])   # U2: no audit line for a refused text

    def test_1355_u1_texts_up_to_the_cap_are_armed_as_before(self):
        for size in (3900, 4000):
            code, out, err = self.main("remind", "platform", "1m", "--from", "coder", "w" * size)
            self.assertEqual(code, 0, err)
            self.assertEqual(sb.read_reminders(self.world.state)[-1]["text"], "w" * size)
            self.assertNotIn("delivered in parts", err)

    def test_1355_s3_a_file_of_12000_characters_is_armed_whole_and_delivered_in_parts_under_the_cap(self):
        lines = ["line %04d %s" % (n, "k" * 60) for n in range(160)]
        text = "\n".join(lines)
        self.assertGreater(len(text), 11000)
        self.arm_from_file(text)
        (item,) = sb.read_reminders(self.world.state)
        self.assertEqual(item["text"], text)   # armed by value, in full
        self.assertEqual([e["event"] for e in self.world.audit()].count("reminder.add"), 1)
        texts, events = self.deliver_all()
        self.assertGreaterEqual(len(texts), 3)
        for part in texts:
            self.assertLess(len(part), 4000)
            self.assertNotIn("[cut at", part)
        self.assertEqual(self.body_of(texts), text)   # every line once, in order, byte for byte

    def test_1355_s4_the_key_is_acknowledged_after_the_last_part_only(self):
        self.arm_from_file("\n".join("line %04d %s" % (n, "k" * 60) for n in range(160)))
        (item,) = sb.read_reminders(self.world.state)
        texts, events = self.deliver_all()
        self.assertGreaterEqual(len(texts), 3)
        acks = [i for i, e in enumerate(events) if e != "send" and "reminder:" + item["id"] in e[1]]
        self.assertEqual(len(acks), 1)
        self.assertEqual(events[:acks[0]].count("send"), len(texts))   # every part sent before the one acknowledgement
        self.assertEqual(events[acks[0] + 1:], [])

    def test_1355_s4_after_part_one_and_part_two_nothing_is_acknowledged(self):
        self.arm_from_file("\n".join("line %04d %s" % (n, "k" * 60) for n in range(160)))
        for stop in (1, 2):
            texts, events = self.deliver_all(leave=1)
            self.assertEqual(len(texts), 1)
            self.assertIn("(part %d of" % stop, texts[0])
            self.assertEqual([e for e in events if e != "send"], [], "part %d" % stop)   # no key acknowledged yet
        texts, events = self.deliver_all()
        self.assertIn("(part 3 of", texts[0])
        self.assertEqual(len([e for e in events if e != "send"]), 1)   # the key, after the last part

    def test_1355_s5_a_restart_between_part_one_and_two_resumes_with_part_two(self):
        self.arm_from_file("\n".join("line %04d %s" % (n, "k" * 60) for n in range(160)))
        first, _ = self.deliver_all(leave=1)
        self.assertEqual(len(first), 1)
        self.assertIn("(part 1 of", first[0])
        self.world.engine = self.world.new_engine()   # a restart: only the files on disk survive
        rest, _ = self.deliver_all()
        self.assertIn("(part 2 of", rest[0])
        self.assertEqual(sum("(part 1 of" in t for t in first + rest), 1)

    def test_1355_s6_sizes_and_multibyte_reproduce_the_text_exactly(self):
        def words(n, tail):
            return "\n".join("%04d %s" % (i, tail * 40) for i in range(n))
        cases = (("3500", "a" * 3500, 1), ("3900", "a" * 3900, 1), ("4001", "b" * 4001, 2), ("12000", "c" * 12000, 3),
                 ("multibyte", words(80, "\u00e9\u4e2d\U0001f600"), 2))
        for label, text, least in cases:
            with self.subTest(label=label):
                self.world.engine = self.world.new_engine()
                sb.write_reminders(self.world.state, [])
                self.arm_from_file(text)
                texts, events = self.deliver_all()
                if label == "3500":
                    self.assertEqual(len(texts), 1)   # a text that fits with its header is one ordinary message
                elif label == "3900":
                    self.assertLessEqual(len(texts), 2)   # the cap counts the message with its header: 3,900 characters and the header do not fit in one
                elif label == "4001":
                    self.assertEqual(len(texts), 2, label)
                else:
                    self.assertGreaterEqual(len(texts), least)
                for part in texts:
                    self.assertLess(len(part), 4000)
                    self.assertNotIn("[cut at", part)
                self.assertEqual(self.body_of(texts), text)

    def test_1355_s7_the_two_mutants_each_fail_a_test(self):
        real = sb.finding_part
        def acknowledges_first(*args, **kwargs):
            result = real(*args, **kwargs)
            if result is not None:
                for carried in result[1]:
                    carried.partial = None   # the key is acknowledged with part 1
            return result
        mutants = {"cut silently": (lambda *a, **k: None, self.test_1355_s3_a_file_of_12000_characters_is_armed_whole_and_delivered_in_parts_under_the_cap),
                   "acknowledged before the last part": (acknowledges_first, self.test_1355_s4_the_key_is_acknowledged_after_the_last_part_only)}
        for label, (mutant, test) in mutants.items():
            with self.subTest(mutant=label):
                with mock.patch.dict(sb.compose.__globals__, {"finding_part": mutant}):
                    with self.assertRaises(AssertionError):
                        test()

    def test_1355_a_file_that_cannot_be_used_is_refused_and_nothing_is_armed(self):
        folder = tempfile.mkdtemp(prefix="remind-file-")
        self.addCleanup(shutil.rmtree, folder, True)
        binary = os.path.join(folder, "b.bin")
        with open(binary, "wb") as handle:
            handle.write(b"\xff\xfe\x00 not utf-8")
        for why, path in (("missing", os.path.join(folder, "none.txt")), ("empty", self.text_file("  \n")), ("not utf-8", binary),
                          ("a directory", folder), ("too long", self.text_file("x" * (sb.TEXT_FILE_MAX + 1)))):
            with self.subTest(why=why):
                code, out, err = self.main("remind", "platform", "1m", "--from", "coder", "--text-file", path)
                self.assertNotEqual(code, 0)
                self.assertIn("nothing armed", err)
                self.assertEqual(sb.read_reminders(self.world.state), [])
        code, _, err = self.main("remind", "platform", "1m", "--from", "coder", "--text-file", self.text_file("a"), "also words")
        self.assertEqual(code, 2)
        self.assertEqual(sb.read_reminders(self.world.state), [])

    def test_1355_a_late_long_reminder_is_not_cut_by_its_note(self):
        text = "\n".join("line %04d %s" % (n, "k" * 60) for n in range(80))
        self.arm_from_file(text)
        self.world.tick(60 + 7 * 60)
        (fact,) = self.source(sb.ReminderFacts)()
        self.assertTrue(fact.summary.startswith(text))
        self.assertTrue(fact.summary.endswith(" (late by 7 min)"))

    def test_remind_identifies_the_caller_by_its_pane(self):
        os.environ["HERDR_PANE_ID"] = self.world.panes["coder"]
        code, _, err = self.main("remind", "platform", "1h", "later")
        self.assertEqual(code, 0, err)
        self.assertEqual(sb.read_reminders(self.world.state)[0]["from"], "coder")

    def test_from_is_only_for_the_lab(self):
        os.environ.pop(sb.LAB_ENV)
        code, _, err = self.main("remind", "platform", "1h", "--from", "coder", "later")
        self.assertEqual(code, 2)
        self.assertIn("only for the Lab", err)
        self.assertEqual(sb.read_reminders(self.world.state), [])

    def test_a_bad_when_is_one_line_and_stores_nothing(self):
        code, _, err = self.main("remind", "platform", "tomorrow-ish", "--from", "coder", "later")
        self.assertEqual(code, 1)
        self.assertIn("when must be", err)
        self.assertNotIn("Traceback", err)
        self.assertEqual(sb.read_reminders(self.world.state), [])

    def test_list_shows_only_the_callers_own_reminders_oldest_first_and_cancel_removes_only_those(self):
        self.main("remind", "coder", "2h", "--from", "coder", "mine, later")
        self.main("remind", "coder", "30m", "--from", "platform", "for me, sooner")
        self.main("remind", "platform", "1h", "--from", "platform", "not mine")
        code, out, err = self.main("remind", "--list", "--from", "coder")
        self.assertEqual(code, 0, err)
        lines = out.strip().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("for me, sooner", lines[0])
        self.assertIn("mine, later", lines[1])
        self.assertNotIn("not mine", out)
        mine = lines[0].split()[0]
        other = next(i["id"] for i in sb.read_reminders(self.world.state) if i["text"] == "not mine")
        for bad in (other, "nosuchid"):
            with self.subTest(bad=bad):
                code, _, err = self.main("remind", "--cancel", bad, "--from", "coder")
                self.assertEqual(code, 2)
                self.assertIn("no pending reminder", err)
        self.assertEqual(len(sb.read_reminders(self.world.state)), 3)
        code, out, err = self.main("remind", "--cancel", mine, "--from", "coder")
        self.assertEqual((code, out.strip()), (0, "cancelled " + mine), err)
        self.assertEqual(sorted(i["text"] for i in sb.read_reminders(self.world.state)), ["mine, later", "not mine"])
        self.assertIn("reminder.cancel", [e["event"] for e in self.world.audit()])

    def test_list_and_cancel_take_no_recipient_and_not_both_and_a_plain_remind_needs_its_three_parts(self):
        for argv in (("remind", "--list", "platform"), ("remind", "--list", "--cancel", "x"), ("remind", "platform", "1h"), ("remind",)):
            with self.subTest(argv=argv):
                code, _, err = self.main(*argv, "--from", "coder")
                self.assertEqual(code, 2, err)
                self.assertIn("remind", err)
        self.assertEqual(sb.read_reminders(self.world.state), [])

    def test_a_reminder_about_an_issue_is_dropped_when_it_closes_unless_kept(self):
        self.main("remind", "platform", "1h", "--issue", "acme/api#41", "--from", "coder", "about it")
        self.main("remind", "platform", "1h", "--issue", "acme/api#41", "--keep-if-closed", "--from", "coder", "even so")
        self.main("remind", "platform", "1h", "--from", "coder", "no issue")
        by = {i["text"]: i for i in sb.read_reminders(self.world.state)}
        self.assertEqual(by["about it"]["condition"], {"until_closed": "acme/api#41"})
        self.assertNotIn("condition", by["even so"])
        self.assertNotIn("condition", by["no issue"])

    def test_remind_issue_warns_at_creation_that_it_is_dropped_if_it_closes(self):
        with unittest.mock.patch.object(sb, "read_ref_state", return_value="open"):
            code, out, err = self.main("remind", "platform", "1h", "--issue", "acme/api#41", "--from", "coder", "about it")
        self.assertEqual(code, 0, err)
        self.assertIn("dropped if it closes", err)
        self.assertIn("--keep-if-closed", err)

    def test_remind_issue_with_the_option_does_not_warn(self):
        with unittest.mock.patch.object(sb, "read_ref_state", return_value="open"):
            code, out, err = self.main("remind", "platform", "1h", "--issue", "acme/api#41", "--keep-if-closed", "--from", "coder", "x")
        self.assertEqual(code, 0, err)
        self.assertNotIn("dropped if it closes", err)

    def test_remind_without_issue_is_unchanged(self):
        code, out, err = self.main("remind", "platform", "1h", "--from", "coder", "plain")
        self.assertEqual(code, 0, err)
        self.assertNotIn("dropped if it closes", err)

    def test_an_already_closed_issue_is_refused_unless_kept(self):
        with unittest.mock.patch.object(sb, "read_ref_state", return_value="closed"):
            code, _, err = self.main("remind", "platform", "1h", "--issue", "acme/api#41", "--from", "coder", "x")
            self.assertEqual(code, 2)
            self.assertIn("already closed", err)
            self.assertIn("--keep-if-closed", err)
            self.assertEqual(sb.read_reminders(self.world.state), [])
            code, _, err = self.main("remind", "platform", "1h", "--issue", "acme/api#41", "--keep-if-closed", "--from", "coder", "x")
            self.assertEqual(code, 0, err)

    def test_list_is_capped_says_how_many_more_and_says_so_when_there_are_none(self):
        code, out, err = self.main("remind", "--list", "--from", "coder")
        self.assertEqual((code, out), (0, ""))
        self.assertIn("no pending reminders for coder", err)
        for n in range(sb.REMIND_LIST_MAX + 3):
            sb.add_reminder(self.world.state, "coder", EPOCH + 60 + n, EPOCH, "r%d" % n, None, "coder")
        code, out, err = self.main("remind", "--list", "--from", "coder")
        lines = out.strip().splitlines()
        self.assertEqual((len(lines), lines[-1]), (sb.REMIND_LIST_MAX + 1, "(3 more not shown)"))

    def test_an_explicit_condition_replaces_the_default_and_a_mistyped_option_is_refused_not_sent_as_text(self):
        self.main("remind", "platform", "1h", "--issue", "acme/api#41", "--until-merged", "acme/api#42", "--from", "coder", "explicit")
        (item,) = sb.read_reminders(self.world.state)
        self.assertEqual(item["condition"], {"until_merged": "acme/api#42"})
        for argv in (("remind", "platform", "1h", "--utnil-closed", "acme/api#1", "--from", "coder", "text"), ("remind", "--list", "--bogus", "--from", "coder")):
            with self.subTest(argv=argv):
                code, _, err = self.main(*argv)
                self.assertEqual(code, 2)
                self.assertIn("unrecognized arguments", err)
        self.assertEqual(len(sb.read_reminders(self.world.state)), 1)

    def test_words_after_an_option_are_part_of_the_text(self):
        self.main("remind", "platform", "1h", "--issue", "acme/api#41", "--from", "coder", "the", "text", "here")
        self.assertEqual(sb.read_reminders(self.world.state)[0]["text"], "the text here")

    def test_cancel_names_the_id_and_the_actor_in_the_audit_and_a_reminder_gone_meanwhile_is_not_reported_cancelled(self):
        item = sb.add_reminder(self.world.state, "coder", EPOCH + 60, EPOCH, "x", None, "coder")
        with mock.patch.object(sb, "remove_reminders", return_value=[]):
            code, out, err = self.main("remind", "--cancel", item["id"], "--from", "coder")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("already gone", err)
        code, out, err = self.main("remind", "--cancel", item["id"], "--from", "coder")
        self.assertEqual(code, 0, err)
        (event,) = [e for e in self.world.audit() if e["event"] == "reminder.cancel"]
        self.assertEqual((event["actor"], event["subject"], event["detail"]["id"]), ("cli", "coder", item["id"]))

    def test_a_reminder_armed_before_a_restart_fires_after_it(self):
        # a regression guard: the persistence was already there, nothing had pinned it
        code, _, err = self.main("remind", "platform", "10m", "--from", "coder", "still here")
        self.assertEqual(code, 0, err)
        restarted = self.world.new_engine()   # a new process: nothing but the state directory is shared
        self.world.tick(600)
        restarted.discover(self.world.clock.now())
        facts = next(src for src in restarted.sources if isinstance(src, sb.ReminderFacts))()
        self.assertEqual([f.summary for f in facts], ["still here"])

    def test_without_a_pane_it_says_so(self):
        code, _, err = self.main("remind", "platform", "1h", "later")
        self.assertEqual(code, 1)
        self.assertIn("HERDR_PANE_ID", err)


class SelfWakeBase(PR4Base):
    def set_reminders(self, checkpoint="30m", overdue="60m", brief=None, name="coder", boss="platform"):
        engine = self.world.engine
        return sb.set_checkpoint_reminders(engine, self.world.state, name, boss, 2, None, brief, checkpoint, overdue,
                                           self.world.clock.now(), self.world.clock.now())

    def texts(self, name):
        return [a["text"] for a in self.world.admissions(name)]

    def wait(self, seconds):
        self.world.tick(seconds)
        return self.world.engine.run_pass()

    def events(self, name):
        return [e for e in self.world.audit() if e["event"] == name]


class TestReminderCancelConditions(SelfWakeBase):
    """`remind --until-closed OWNER/REPO#N` / `--until-merged`: dropped, audited, when it holds."""

    def setUp(self):
        super().setUp()
        self.states = {}
        self.calls = []

        def gh(argv, **kwargs):
            self.calls.append(argv)
            number = int(argv[3])
            state = self.states[number]
            if isinstance(state, Exception):
                raise state
            if argv[1] == "pr":
                return subprocess.CompletedProcess(argv, 0, pr_view_json(state=state), "")
            return subprocess.CompletedProcess(argv, 0, json.dumps({"state": state}), "")
        self.world.engine.gh_runner = gh

    def remind(self, **condition):
        sb.add_reminder(self.world.state, "platform", EPOCH + 60, EPOCH, "look at the PR", 2, "coder", None,
                        condition=condition)

    def test_a_closed_issue_drops_the_reminder_unsent_and_audited(self):
        self.states[41] = "CLOSED"
        self.remind(until_closed="acme/api#41")
        self.wait(120)
        self.assertEqual(self.texts("platform"), [])
        self.assertEqual([r["to"] for r in sb.read_reminders(self.world.state)], ["coder"])   # only the notice to the setter
        (drop,) = self.events("reminder.drop")
        self.assertIn("acme/api#41 is closed", drop["detail"]["why"])

    def test_a_drop_sends_the_setter_one_notice_naming_text_and_reason_audited_once(self):
        self.states[41] = "CLOSED"
        self.remind(until_closed="acme/api#41")
        self.wait(120)
        self.wait(120)   # a second sweep: no second notice
        notices = [t for t in self.texts("coder") if "look at the PR" in t]
        self.assertEqual(len(notices), 1, notices)
        self.assertIn("the issue closed", notices[0])
        self.assertIn("dropped", notices[0])
        self.assertEqual(len(self.events("reminder.drop_notice")), 1)
        self.assertEqual(len(self.events("reminder.drop")), 1)

    def test_a_merged_pull_request_notice_gives_the_merge_as_the_reason(self):
        self.states[43] = "MERGED"
        self.remind(until_merged="acme/api#43")
        self.wait(120)
        self.wait(120)
        notices = [t for t in self.texts("coder") if "look at the PR" in t]
        self.assertEqual(len(notices), 1, notices)
        self.assertIn("the pull request merged", notices[0])

    def test_a_kept_reminder_fires_after_the_close_and_sends_no_notice(self):
        self.states[41] = "CLOSED"
        self.remind()   # --keep-if-closed stores no condition
        self.wait(120)
        self.assertEqual(len([t for t in self.texts("platform") if "look at the PR" in t]), 1)
        self.assertEqual(self.events("reminder.drop_notice"), [])

    def test_a_reminder_without_a_drop_sends_no_notice(self):
        self.states[42] = "OPEN"
        self.remind(until_closed="acme/api#42")
        self.wait(120)
        self.assertEqual(len(self.texts("platform")), 1)
        self.assertEqual(self.events("reminder.drop_notice"), [])


    def test_a_merged_pr_drops_until_merged_but_a_merely_open_one_delivers(self):
        self.states[42] = "OPEN"
        self.remind(until_merged="acme/api#42")
        self.wait(120)
        self.assertEqual(len(self.texts("platform")), 1)
        self.states[43] = "MERGED"
        self.remind(until_merged="acme/api#43")
        self.wait(120)
        self.assertEqual(len(self.texts("platform")), 1)
        self.assertEqual(len(self.events("reminder.drop")), 1)

    def test_an_unreadable_state_keeps_the_reminder_and_a_bad_ref_is_ignored(self):
        self.states[44] = OSError("no network")
        self.remind(until_closed="acme/api#44")
        self.remind(until_closed="not a ref")
        self.wait(120)
        self.assertEqual(sum(len(a["keys"]) for a in self.world.admissions("platform")), 2)

    def test_the_command_takes_the_flags_and_refuses_a_bad_ref(self):
        args = sb.build_parser().parse_args(["remind", "platform", "1h", "x", "--until-closed", "a/b#3",
                                             "--until-merged", "a/b#4"])
        self.assertEqual((args.until_closed, args.until_merged), ("a/b#3", "a/b#4"))


class TestCheckpointReminders(SelfWakeBase):
    def test_flags_set_both_reminders(self):
        note = self.set_reminders()
        items = {r["to"]: r for r in sb.read_reminders(self.world.state)}
        self.assertEqual(set(items), {"coder", "platform"})
        worker, boss = items["coder"], items["platform"]
        self.assertEqual((worker["text"], worker["at"], worker["condition"]),
                         ("checkpoint due: report now, one line", EPOCH + 1800, {"while_running": "coder"}))
        self.assertEqual((boss["text"], boss["at"], boss["issue"]),
                         ("coder has not reported since launch: overdue checkpoint", EPOCH + 3600, 2))
        self.assertEqual(boss["condition"], {"unless_report_from": "coder", "since": EPOCH})
        self.assertIn("checkpoint reminders", note)
        self.assertEqual(len(self.events("reminder.add")), 2)

    def test_the_brief_is_parsed_when_no_flag_is_given(self):
        self.set_reminders(None, None, BRIEF_30_60)
        self.assertEqual(sorted((r["to"], r["at"] - EPOCH) for r in sb.read_reminders(self.world.state)),
                         [("coder", 1800), ("platform", 3600)])

    def test_an_unparseable_brief_makes_no_reminder_and_one_note(self):
        note = self.set_reminders(None, None, "CHECKPOINT: when it is done")
        self.assertEqual(sb.read_reminders(self.world.state), [])
        self.assertIn("no checkpoint reminders", note)
        self.assertNotIn("\n", note)

    def test_a_flag_wins_over_the_brief_and_a_bad_flag_is_a_note(self):
        self.set_reminders("5m", "10m", BRIEF_30_60)
        self.assertEqual(sorted(r["at"] - EPOCH for r in sb.read_reminders(self.world.state)), [300, 600])
        note = self.set_reminders("soon", "10m")
        self.assertIn("no checkpoint reminders", note)

    def test_absurd_checkpoints_are_one_note_and_never_an_error(self):
        huge = "CHECKPOINT: at " + "9" * 4300 + " minutes, overdue at " + "9" * 4301 + " minutes"
        cases = [(None, None, huge),
                 (None, None, "CHECKPOINT: at 99999999999999m overdue 999999999999999m"),
                 (None, None, "CHECKPOINT: at 30m overdue 99999m"),
                 ("99999999999m", "60m", None), ("30m", "99999999999m", None),
                 ("9" * 4300 + "m", "60m", None), ("30m", "9" * 4300 + "s", None),
                 ("30m", "9999-12-31T00:00:00Z", None)]
        for checkpoint, overdue, brief in cases:
            with self.subTest(checkpoint=str(checkpoint)[:20], overdue=str(overdue)[:20], brief=str(brief)[:30]):
                note = self.set_reminders(checkpoint, overdue, brief)
                self.assertIn("no checkpoint reminders", note)
                self.assertNotIn("\n", note)
                self.assertEqual(sb.read_reminders(self.world.state), [])

    def test_a_forged_since_is_no_condition_and_audited(self):
        sb.add_reminder(self.world.state, "platform", EPOCH + 10, EPOCH, "overdue", 2, "coder", None,
                        condition={"unless_report_from": "coder", "since": "yesterday"})
        self.wait(20)
        self.assertEqual(len(self.texts("platform")), 1)
        self.assertEqual(len(self.events("reminder.condition_unusable")), 1)

    def test_the_worker_is_reminded_at_its_time_and_not_before(self):
        self.set_reminders()
        self.assertEqual(self.wait(1790)["sent"], [])
        self.assertEqual(self.texts("coder"), [])
        self.assertEqual(len(self.wait(10)["sent"]), 1)
        self.assertEqual(len(self.texts("coder")), 1)
        self.assertIn("checkpoint due: report now, one line", self.texts("coder")[0])
        self.assertEqual(self.texts("platform"), [])

    def test_the_overdue_reminder_wakes_the_orchestrator_when_no_report_came(self):
        self.set_reminders()
        self.wait(3590)
        self.assertEqual(self.texts("platform"), [])
        self.wait(10)
        (text,) = self.texts("platform")
        self.assertIn("coder has not reported since launch: overdue checkpoint", text)

    def test_a_report_after_the_launch_drops_the_overdue_reminder(self):
        for state in ("question", "working"):  # an attention report, and a rider
            with self.subTest(state=state):
                self.tearDown()
                self.setUp()
                self.set_reminders()
                self.world.tick(60)
                self.world.new_engine("cli").report("coder", state, "on it")
                self.world.engine.run_pass()
                self.wait(3600)
                self.assertFalse([t for t in self.texts("platform") if "overdue checkpoint" in t])
                self.assertEqual([r["to"] for r in sb.read_reminders(self.world.state)], [])
                (drop,) = self.events("reminder.drop")
                self.assertIn("reported", drop["detail"]["why"])

    # -- the false "has not reported since launch" wakes: the durable record of every report (last-reports.json) is what is read

    def overdue(self):
        return [t for t in self.texts("platform") if "overdue checkpoint" in t]

    def test_a_report_made_under_v2_light_cancels_it_the_boss_transcript_is_never_read_there(self):
        self.set_reminders()
        self.world.tick(60)
        self.world.new_engine("cli").report("coder", "question", "which one?")
        self.world.engine.light = True   # the live machine's setting: no read of any transcript
        self.wait(3600)
        self.assertEqual(self.overdue(), [])
        self.assertIn("reported", self.events("reminder.drop")[0]["detail"]["why"])

    def test_a_rider_already_delivered_and_forgotten_still_counts_as_a_report(self):
        self.set_reminders()
        self.world.tick(60)
        self.world.new_engine("cli").report("coder", "working", "half way")
        self.assertTrue(sb.read_report_riders(self.world.state), "the rider is waiting")
        (self.world.state / sb.REPORT_RIDERS).write_text(json.dumps({"riders": []}))   # delivered with a later message and pruned: the rider record is gone
        self.wait(3600)
        self.assertEqual(self.overdue(), [])

    def test_a_report_to_another_boss_than_the_launch_names_still_counts(self):
        self.world.add_agent("other")
        self.world.engine.discover(self.world.clock.now())
        self.set_reminders(boss="other")
        self.world.tick(60)
        self.world.new_engine("cli").report("coder", "question", "for my own boss")   # goes to the agent's own reports_to, not to "other"
        self.wait(3600)
        self.assertEqual([t for t in self.texts("other") if "overdue checkpoint" in t], [])

    def test_a_plain_send_to_the_boss_counts_even_where_no_transcript_is_read(self):
        self.set_reminders()
        self.world.tick(60)
        self.world.new_engine("cli").send("coder", "platform", "quick question", None, None)
        self.world.engine.light = True
        self.wait(3600)
        self.assertEqual(self.overdue(), [])

    def test_a_send_to_a_peer_does_not_silence_the_wake_to_the_boss(self):
        self.world.add_agent("peer")
        self.world.engine.discover(self.world.clock.now())
        self.set_reminders()
        self.world.tick(60)
        self.world.new_engine("cli").send("coder", "peer", "hello", None, None)
        self.wait(3600)
        self.assertEqual(len(self.overdue()), 1, "a message to a peer is not a report to the boss: %s" % [e["detail"] for e in self.events("reminder.drop")])

    def test_a_time_in_the_future_in_the_record_silences_nothing(self):
        self.set_reminders()
        (self.world.state / sb.LAST_REPORT_FILE).write_text(json.dumps({"coder": {"state": "working", "at": EPOCH + 10 ** 9}}))
        self.wait(3600)
        self.assertEqual(len(self.overdue()), 1)

    def test_the_wake_says_the_last_report_when_it_came_after_the_launch_but_cannot_cancel(self):
        self.set_reminders()
        self.world.tick(60)
        sb.record_last_send(self.world.state, "coder", "somebody-else", self.world.clock.now())
        self.wait(3600)
        (text,) = self.overdue()
        self.assertIn("(no report from coder since launch)", text)

    def test_a_send_never_changes_the_last_reports_state_and_a_report_keeps_the_send(self):
        self.world.new_engine("cli").report("coder", "done", "finished")
        before = json.loads((self.world.state / sb.LAST_REPORT_FILE).read_text())["coder"]
        self.world.tick(30)
        self.world.new_engine("cli").send("coder", "platform", "one more thing", None, None)
        mid = json.loads((self.world.state / sb.LAST_REPORT_FILE).read_text())["coder"]
        self.assertEqual((mid["state"], mid["at"]), (before["state"], before["at"]), "the final done still reads as done")
        self.assertGreater(mid["send_to"]["platform"], before["at"])
        self.world.tick(30)
        self.world.new_engine("cli").report("coder", "working", "again")
        after = json.loads((self.world.state / sb.LAST_REPORT_FILE).read_text())["coder"]
        self.assertEqual((after["state"], after["send_to"]), ("working", mid["send_to"]))

    def test_the_wake_says_when_the_worker_last_reported_or_that_it_never_did(self):
        self.set_reminders()
        self.wait(3600)
        (text,) = self.overdue()
        self.assertIn("(no report from coder since launch)", text)

    def test_the_wake_names_a_report_from_before_the_launch_as_such(self):
        self.world.new_engine("cli").report("coder", "done", "an older task")
        self.world.tick(120)
        self.set_reminders()
        self.wait(3600)
        (text,) = self.overdue()
        self.assertRegex(text, r"\(last report from coder \d+m ago \(before this launch\)\)")

    def test_a_damaged_report_record_is_no_report_and_the_old_checks_still_run(self):
        self.set_reminders()
        self.world.tick(60)
        self.world.new_engine("cli").report("coder", "question", "x")
        (self.world.state / sb.LAST_REPORT_FILE).write_text("{not json")
        self.wait(3600)
        self.assertEqual(self.overdue(), [], "the report is still in the boss's transcript: found there")

    def test_a_send_after_the_launch_also_cancels_it(self):
        self.set_reminders()
        self.world.tick(60)
        self.world.new_engine("cli").send("coder", "platform", "quick question", None, None)
        self.wait(3600)
        self.assertFalse([t for t in self.texts("platform") if "overdue checkpoint" in t])
        self.assertEqual(len(self.events("reminder.drop")), 1)

    def test_a_report_from_before_the_launch_does_not_cancel_it(self):
        self.world.new_engine("cli").report("coder", "done", "an older task")
        self.world.tick(120)
        self.set_reminders()
        self.wait(3600)
        self.assertTrue([t for t in self.texts("platform") if "overdue checkpoint" in t])

    def test_a_gone_worker_drops_the_reminder_audited(self):
        self.set_reminders()
        del self.world.herdr.panes[self.world.panes["coder"]]
        self.wait(3600)
        self.assertEqual(sb.read_reminders(self.world.state), [])
        self.assertEqual(self.texts("platform"), [])
        self.assertEqual(sorted(e["detail"]["id"] for e in self.events("reminder.drop")),
                         sorted(e["detail"]["id"] for e in self.events("reminder.add")))
        self.assertIn("gone", self.events("reminder.drop")[0]["detail"]["why"])

    def test_an_unconditional_reminder_is_what_it_was(self):
        sb.add_reminder(self.world.state, "platform", EPOCH + 10, EPOCH, "plain")
        self.assertNotIn("condition", sb.read_reminders(self.world.state)[0])
        self.wait(10)
        self.assertEqual(len(self.texts("platform")), 1)
