"""Test classes moved out of bin/test-switchboard (text unchanged): cases_49."""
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

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
__file__ = str(BIN / "test-switchboard")   # the moved text finds the repository through the runner's own path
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
from support.core import COS_ALLOWING, COS_ALLOWING_FULL, COS_GUARDS, cos_rules_text
from support.helper_fakes2 import StubIssueHub
from support.scenario_and_delivery import WORK_ITEM_PLAN
from support.policy_and_doc_tables import per_agent_limits
from support.service_and_merge import write_lane_hours
from support.rebind import rebound
from test_cases_12 import TestAgentShellCalls, TestShimReadCache
from test_cases_24 import GithubRig
from test_cases_28 import LedgerBase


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


from support.bodies_and_comments import APPROVAL_DW, APPROVAL_DW, APPROVAL_DW, intent_body, plan_body, plan_body, plan_body
from support.fake_jev import choice_answer, confident
from support.wire_fakes import HERDR_ALLOWED
from support.fake_hubs import write_report_replay
from support.wire_fakes import observation

from support.helper_fakes import LabelGh
from support.installs_and_keys import API, TIER_LABELS, WEB
from support.loader import class_source_fn
from support.fake_hubs import DECISION_LABEL
from support.offline_fakes import FakeV1
from support.import_fakes import V2_SHAPE
from support.policy_and_import import FAKE_V1, V1_CHILD, V1_CHILD_ID, V1_MAIN, V1_MAIN_ID, convert, v1_export
from support.baseline_adapters import baseline_attach_hub, baseline_derive, baseline_headline, baseline_unreadable_inbox, baseline_failing_derivation
from support.orders_and_adapters import FakeExternal, HEAD_A, baseline_failing_send, baseline_failing_source
from support.bodies_and_comments import TRI_HEAD_A, TRI_HEAD_B, tri_comment
from support.orders_and_adapters import captain_pr
from support.helper_fakes2 import AlreadyDecidedRefusal
from support.helper_fakes2 import Unavailable
from support.orders_and_adapters import EA
from support.orders_and_adapters import FakeDoorServer
from support.orders_and_adapters import FakeWorkSink
from support.orders_and_adapters import PermanentRefusal
from support.orders_and_adapters import PickyExternal
from support.orders_and_adapters import fake_mapping
from support.orders_and_adapters import reviewed_janitor_argv
from test_cases_14 import TestDiskGuard
from test_cases_43 import ExternalWorld
from support.fake_jev import FakeOpener, JEV_SETTINGS, KEY_VALUE, http_error
from support.helper_fakes2 import EjectionHub, FakeOwnerlessHub, FakeQueueGh
from support.installer_tables import REAPER_PLIST_FIELDS, REAPER_UNIT_FIELDS
from support.installs_and_keys import KeyCase, PR16_KEY, PR16_NOTICE
from support.process_and_ci import _zip_with
from support.rigs import _artifact_zip
from support.scenario_roles import JEV_REPLAY
from test_cases_20 import BootstrapCase
from test_cases_29 import CharterRig
from test_cases_33 import ActingCase
from test_cases_34 import ReportBase
from support.fake_hubs import WaitingInputs
from support.helper_fakes2 import OwnedInputs
from support.herdr_world import set_retired


class TestIdleAtASeam(WaitingInputs, ReportBase):
    """#773: idle 20 minutes or more, an OPEN assignment, a last report of `working`: ONE nudge, ONE wake, once per idle stretch."""

    def setUp(self):
        super().setUp()
        self.reading = True
        self.wire_inputs()   # #816: the rule judges only from the daemon's whole inputs

    def derive(self, world=None):
        if getattr(self, "reading", True):   # the daemon's pass re-reads the lists every few minutes: a test that lets time pass sees fresh lists
            self.apply()
        return super().derive(world)

    def seam(self, facts):
        return sorted((f.kind, f.recipient, f.rider) for f in facts if ":seam:" in f.key)

    def idle_after(self, state, seconds=1300):
        self.stop("all quiet")
        self.world.tick(1)
        self.report(state, "migrating the tables")
        self.world.tick(seconds)

    def test_idle_20_minutes_after_a_working_report_nudges_the_worker_and_wakes_the_boss_once(self):
        self.idle_after("working")
        found = self.derive()
        self.assertEqual(self.seam(found), [("nudge", "coder", False), ("worker.idle", "platform", False)])
        nudge = next(f for f in found if f.kind == "nudge")
        wake = next(f for f in found if ":seam:" in f.key and f.kind == "worker.idle")
        self.assertEqual(nudge.summary, "you went idle after reporting working on #2: report done, blocked or question, or continue")
        self.assertEqual(wake.summary, "idle without a closing report: #2 (worker coder, last report: migrating the tables)")
        self.world.tick(30)
        self.assertEqual([f.key for f in self.derive() if ":seam:" in f.key], [f.key for f in found if ":seam:" in f.key], "the same stretch has the same keys on a later pass")

    def test_a_worker_idle_under_20_minutes_triggers_nothing(self):
        self.idle_after("working", seconds=sb.SEAM_IDLE_SECONDS - 60)
        self.assertEqual(self.seam(self.derive()), [])
        self.world.tick(120)
        self.assertEqual(len(self.seam(self.derive())), 2, "the boundary: 20 minutes passed")

    def test_the_stretch_is_delivered_once_over_many_passes(self):
        self.idle_after("working")
        for _ in range(3):
            self.world.engine.run_pass()
            self.world.tick(30)
        keys = [k for name in ("coder", "platform") for a in self.world.admissions(name) for k in a["keys"] if ":seam:" in k]
        self.assertEqual(len(keys), 2, keys)
        self.assertEqual(len(set(keys)), 2)

    def test_the_four_combinations_of_closing_kind_and_open_or_closed_issue(self):
        for state in ("done", "blocked", "question", "failed", "paused"):
            with self.subTest(state=state):
                self.idle_after(state)
                self.assertEqual(self.seam(self.derive()), [], "a last report that is not `working` is not this case")
                self.setUp()
        self.idle_after("working")
        self.apply()
        self.reading = False
        self.world.engine.hub = types.SimpleNamespace(closed_issue_snapshot=lambda: {"%s#2" % self.world.engine.config.get("intent_repo", "acme/widget-service"): {"labels": [], "at": 1}})
        self.world.engine.config["intent_repo"] = self.world.engine.config.get("intent_repo") or "acme/widget-service"
        self.assertEqual(self.seam(self.derive()), [], "a closed assignment")

    def test_the_closed_issue_check_reads_no_gh(self):
        self.idle_after("working")
        self.apply()
        self.reading = False   # the lists were just read (by the pass); the judgement itself reads nothing
        calls = []
        self.world.engine.gh_runner = lambda *a, **k: calls.append(a) or (_ for _ in ()).throw(AssertionError("gh called"))
        self.assertEqual(len(self.seam(self.derive())), 2)
        self.assertEqual(calls, [])

    def idle_worker(self, name, fleet):
        self.world.add_agent(name, fleet=fleet)
        self.stop("all quiet", name=name)
        self.world.tick(1)
        self.report("working", "going on", sender=name)

    def seam_for(self, name):
        self.world.tick(1300)
        return [f for f in self.derive() if ":seam:" in f.key and (f.recipient == name or "worker %s" % name in f.summary)]

    def test_793_roles_other_than_coder_and_tester_get_none_and_tester_is_nudged(self):
        for name, role in (("orch", "orchestrator"), ("cosx", "chief-of-staff"), ("revx", "reviewer-code"), ("tstx", "tester"), ("nox", None), ("badx", 7)):
            self.idle_worker(name, {"reports_to": "platform", "issue": 30, "role": role})
        self.world.tick(1300)
        found = [f for f in self.derive() if ":seam:" in f.key]
        for name, want in (("orch", 0), ("cosx", 0), ("revx", 0), ("tstx", 2), ("nox", 0), ("badx", 0)):
            self.assertEqual(len([f for f in found if f.recipient == name or "worker %s," % name in f.summary]), want, name)

    def test_793_a_worker_on_a_charter_gets_none_by_each_signal(self):
        self.idle_worker("own", {"role": "coder", "reports_to": "platform", "issue": 40, "charter": 40})
        self.idle_worker("orch2", {"role": "coder", "reports_to": "platform", "issue": 41})
        self.idle_worker("lead", {"role": "coder", "reports_to": "platform", "issue": 50, "charter": 41})
        self.idle_worker("lab", {"role": "coder", "reports_to": "platform", "issue": 42})
        self.idle_worker("other", {"role": "coder", "reports_to": "platform", "issue": 43, "repo": "acme/widget-service"})
        self.idle_worker("elsewhere", {"role": "orchestrator", "reports_to": "platform", "issue": 90, "charter": 43, "repo": "acme/other-service"})
        self.idle_worker("one", {"role": "coder", "reports_to": "platform", "issue": 1})
        self.idle_worker("flag", {"role": "orchestrator", "reports_to": "platform", "issue": 91, "charter": True})
        self.world.tick(1300)
        found = [f for f in self.derive() if ":seam:" in f.key]
        for name in ("other", "one"):
            self.assertEqual(len([f for f in found if f.recipient == name]), 1, "another repo's charter number and a boolean charter do not hide " + name)
        self.assertEqual([f for f in found if f.recipient in ("own", "orch2") or any("worker %s," % n in f.summary for n in ("own", "orch2"))], [])
        self.assertEqual(len([f for f in found if f.recipient == "lab"]), 1, "a work item with no charter signal is nudged")

    def test_793_an_orchestrator_idle_after_working_gets_no_nudge_and_no_wake(self):
        self.idle_worker("orch3", {"role": "orchestrator", "reports_to": "platform", "issue": 60, "charter": 60})
        self.assertEqual(self.seam_for("orch3"), [])

    def test_793_an_ask_is_still_nudged_and_woken(self):
        self.idle_worker("askw", {"role": "coder", "reports_to": "platform", "issue": 70, "charter": 5})
        got = self.seam_for("askw")
        self.assertEqual(sorted((f.kind, f.recipient) for f in got), [("nudge", "askw"), ("worker.idle", "platform")])

    def test_a_worker_with_no_report_at_all_is_left_to_the_stop_triage(self):
        self.stop("all quiet")
        self.world.tick(1300)
        self.assertEqual(self.seam(self.derive()), [])

    def test_a_retired_worker_gets_nothing_and_another_name_does_not_silence_it(self):
        self.idle_after("working")
        set_retired(self.world.state, {"other": {"at": 1, "by": "x", "reason": "y", "session": None, "auto": False}})
        self.assertEqual(len(self.seam(self.derive())), 2)
        set_retired(self.world.state, {"coder": {"at": 1, "by": "x", "reason": "y", "session": self.world.sessions["coder"], "auto": False}})
        self.assertEqual(self.seam(self.derive()), [])

    def test_a_worker_that_resumes_and_idles_again_starts_a_new_stretch_with_its_own_clock(self):
        self.idle_after("working")
        first = [f.key for f in self.derive() if ":seam:" in f.key]
        self.stop("again", lasts=5)
        self.world.tick(60)
        self.assertEqual(self.seam(self.derive()), [], "the new stretch is 60 seconds old")
        self.world.tick(1300)
        again = [f.key for f in self.derive() if ":seam:" in f.key]
        self.assertTrue(again and not set(again) & set(first), (first, again))

    def test_a_headless_worker_with_no_pane_is_treated_exactly_like_a_terminal_worker(self):
        self.stop("all quiet")
        self.world.tick(1)
        self.report("working", "migrating the tables")
        self.world.herdr.panes.pop(self.world.panes["coder"])      # no terminal: only the service record shows it
        sb.load_agent_presence().save_record(self.world.state, "coder", self.coder, "http://127.0.0.1:49374", now=self.world.clock.now())
        self.world.tick(1300)
        self.world.engine.discover(self.world.clock.now())
        self.assertTrue(self.world.engine.discovery.agents["coder"].headless)
        self.assertEqual(self.seam(self.derive()), [("nudge", "coder", False), ("worker.idle", "platform", False)])

    def test_three_idle_workers_make_no_gh_call_and_no_new_source(self):
        for n in (2, 3):
            self.world.add_agent("coder%d" % n, fleet={"role": "coder", "reports_to": "platform", "issue": 10 + n})
        for name in ("coder", "coder2", "coder3"):
            self.stop("all quiet", name=name)
            self.world.tick(1)
            self.report("working", "going on", sender=name)
        self.world.tick(1300)
        self.apply()
        self.reading = False
        calls = []
        self.world.engine.gh_runner = lambda *a, **k: calls.append(a) or (_ for _ in ()).throw(AssertionError("gh called"))
        sources = len(self.world.engine.sources)
        self.assertEqual(len([f for f in self.derive() if ":seam:" in f.key]), 6)
        self.assertEqual((calls, len(self.world.engine.sources)), ([], sources))

    def test_a_stop_the_triage_already_answers_is_not_also_an_idle_at_a_seam(self):
        self.idle_after("working", seconds=5)
        self.stop("OWED-ME: new work finished")      # given work again after the report: an unreported stop, nudged by the triage
        self.world.tick(1300)
        found = self.derive()
        self.assertIn("nudge", [f.kind for f in found])
        self.assertEqual(self.seam(found), [], "one nudge, not two")

    def test_a_secret_in_a_report_is_redacted_in_the_stored_file_and_in_the_wake(self):
        secrets = ["ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8", "ghs_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8",
                   "AKIA" + "ABCDEFGHIJKLMNOP", "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcDEFghiJKLmnoPQRstu",
                   "password=" + "hunter2hunter2"]
        for secret in secrets:
            with self.subTest(secret=secret[:6]):
                self.setUp()
                self.stop("all quiet")
                self.world.tick(1)
                self.report("working", "tried %s and went on" % secret)
                self.world.tick(1300)
                stored = (Path(self.world.state) / sb.LAST_REPORT_FILE).read_text()
                wake = next(f for f in self.derive() if ":seam:" in f.key and f.kind == "worker.idle")
                value = secret.split("=")[-1]
                self.assertNotIn(value, stored)
                self.assertNotIn(value, wake.summary)
                self.assertIn("[redacted]", stored)
                self.assertIn("[redacted]", wake.summary)

    def test_the_wake_redacts_a_line_that_an_older_file_holds_raw(self):
        self.idle_after("working")
        data = sb._read_small(self.world.state, sb.LAST_REPORT_FILE)
        data["coder"]["text"] = "tried ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
        sb._write_small(self.world.state, sb.LAST_REPORT_FILE, data)
        wake = next(f for f in self.derive() if ":seam:" in f.key and f.kind == "worker.idle")
        self.assertNotIn("a1B2c3D4", wake.summary)
        self.assertIn("[redacted]", wake.summary)

    def test_the_last_report_line_is_kept_with_the_report(self):
        self.report("working", "on the second step")
        self.assertEqual(sb._read_small(self.world.state, sb.LAST_REPORT_FILE)["coder"]["text"], "on the second step")


class TestStalledWorking(WaitingInputs, ReportBase):
    """#811: a coder whose reports are all `working` for `stalled_working_hours` while nothing it owns moves wakes its boss ONCE. Real path:
    the report record is written by `report`, the open-PR list and its read-whole mark come from `ci_record_pass` over a fake hub."""
    REPO = "acme/widget-service"

    def setUp(self):
        super().setUp()
        self.wire_inputs()
        self.world.tick(1)
        for _ in range(5):
            self.report("working", "migrating the tables")
        self.world.tick(1)

    def stalled(self):
        return [f for f in self.derive() if ":stalled:" in f.key]

    def late(self, hours=2.5):
        """Time passes and the daemon's passes keep reading (so every list is fresh)."""
        self.world.tick(int(hours * 3600) - 60)
        self.apply()
        self.world.tick(60)

    def test_stalled_working_with_no_movement_wakes_the_boss_once(self):
        self.late()
        (wake,) = self.stalled()
        self.assertEqual((wake.recipient, wake.kind), ("platform", "worker.idle"))
        self.assertRegex(wake.summary, r"^no movement for 2\.5h on acme/widget-service#9 \(worker coder, 5 working reports; last: migrating the tables\)$")
        self.assertEqual([f for f in self.derive() if f.recipient == "coder"], [], "the worker is never nagged")
        self.world.tick(30)
        self.assertEqual([f.key for f in self.stalled()], [wake.key], "the same stretch keeps its key")

    def test_the_stretch_is_delivered_once_over_many_passes_and_again_after_a_head_move(self):
        self.late()
        first = [f.key for f in self.stalled()]
        for _ in range(3):
            self.world.engine.run_pass()
            self.world.tick(30)
        keys = [k for a in self.world.admissions("platform") for k in a["keys"] if ":stalled:" in k]
        self.assertEqual(keys, first)
        self.set_lists(head="b" * 40, at=self.world.clock.now())
        self.assertEqual(self.stalled(), [], "a moved head is movement")
        self.late()
        (again,) = self.stalled()
        self.assertNotEqual(again.key, first[0], "a second wake after the stall again, under a new key")

    def test_a_head_that_changes_under_an_old_updated_time_is_movement(self):
        self.stalled()   # the head is first seen
        self.late()
        self.assertEqual(len(self.stalled()), 1)
        self.set_lists(head="c" * 40)
        self.assertEqual(self.stalled(), [])
        self.late()
        self.assertEqual(len(self.stalled()), 1)

    def test_an_issue_touched_after_a_wake_makes_a_new_stretch_when_it_stalls_again(self):
        self.late()
        (first,) = self.stalled()
        self.set_lists(at=self.world.clock.now())
        self.assertEqual(self.stalled(), [])
        self.late()
        (second,) = self.stalled()
        self.assertNotEqual(first.key, second.key)

    def test_a_moved_head_issue_or_too_early_gives_none(self):
        self.late(1.5)
        self.assertEqual(self.stalled(), [])
        self.late(1)
        self.assertEqual(len(self.stalled()), 1)
        self.set_lists(at=self.world.clock.now() - 60)
        self.assertEqual(self.stalled(), [])
        self.set_lists(pr=False, at=self.t0)
        (wake,) = self.stalled()
        self.assertIn("on acme/widget-service#2", wake.summary, "no pull request yet: the issue is the reference and its time the signal")

    def test_each_guard_gives_none(self):
        self.late()
        self.assertEqual(len(self.stalled()), 1, "the same fixture with no guard wakes")
        cfg = self.world.engine.config
        for name, arrange in (
                ("in progress", lambda: self.set_lists(checks=["success", "in_progress"])),
                ("queued", lambda: self.set_lists(checks=["queued"])),
                ("pr awaiting label", lambda: self.set_lists(pr_labels=[sb.awaiting_label(cfg)])),
                ("issue awaiting label", lambda: self.set_lists(issue_labels=[sb.awaiting_cos_label(cfg)])),
                ("reminder", lambda: sb.add_reminder(self.world.state, "coder", self.world.clock.now() + 600, self.world.clock.now(), "look", issue=2)),
                ("question", lambda: self.report("question", "which one?")),
                ("decision", lambda: (self.world.state / sb.DECISIONS_FILE).write_text(json.dumps({"decisions": [
                    {"tier": "human", "kind": "captain", "repo": self.REPO, "number": 9}], "errors": []})))):
            with self.subTest(name):
                self.setUp()
                self.late()
                arrange()
                self.assertEqual(self.stalled(), [])

    def test_a_closing_report_and_a_closed_assignment_get_none(self):
        self.late()
        self.report("done", "finished")
        self.assertEqual(self.stalled(), [])
        self.setUp()
        self.late()
        self.world.engine.hub = types.SimpleNamespace(closed_issue_snapshot=lambda: {"%s#2" % self.REPO: {"labels": [], "at": 1}})
        self.assertEqual(self.stalled(), [])

    def test_a_retired_worker_gets_none(self):
        self.late()
        self.assertEqual(len(self.stalled()), 1)
        set_retired(self.world.state, {"coder": {"at": int(self.world.clock.now()), "by": "x", "reason": "y", "session": self.world.sessions["coder"], "auto": False}})
        self.assertEqual(self.stalled(), [])

    def test_an_idle_worker_is_the_seam_rules_alone(self):
        self.stop("all quiet")
        self.world.tick(1)
        self.late()
        self.assertEqual(self.stalled(), [], "an idle worker is woken by the idle-at-a-seam rule only, never a second time")

    def test_a_not_whole_input_gives_none(self):
        self.late()
        for name in ("issues:" + self.REPO, "decisions", "pulls:" + self.REPO):
            with self.subTest(name):
                held = dict(self.world.engine.read_whole[name])
                sb.read_mark(self.world.engine, name, False, "cut", self.world.clock.now())
                self.assertEqual(self.stalled(), [])
                self.world.engine.read_whole[name] = held
        self.assertEqual(len(self.stalled()), 1)

    def test_the_pulls_mark_comes_from_ci_record_pass_and_is_not_whole_when_the_list_is_cut_or_fails(self):
        engine = self.world.engine
        self.late()
        self.assertEqual(len(self.stalled()), 1, "(a) a clean list is whole and the stall wakes")
        self.hub.fail = True
        self.world.tick(sb.CI_RECORD_LIST_TTL + 1)
        sb.ci_record_pass(engine, self.world.clock.now())
        self.assertEqual(sb.whole(engine, "pulls:" + self.REPO)[0], False)
        self.assertEqual(self.stalled(), [], "(c) a failing read is not whole")
        self.hub.fail = False
        self.world.tick(sb.CI_RECORD_LIST_TTL + 1)
        sb.ci_record_pass(engine, self.world.clock.now())
        self.assertTrue(sb.whole(engine, "pulls:" + self.REPO)[0])
        self.assertEqual(len(self.stalled()), 1, "and a clean read is whole again")
        self.hub.cut = True
        self.world.tick(sb.CI_RECORD_LIST_TTL + 1)
        sb.ci_record_pass(engine, self.world.clock.now())
        self.assertEqual(self.stalled(), [], "(b) a list cut at the page cap is not whole")

    def test_the_pulls_mark_is_not_whole_in_a_process_that_never_ran_the_pass(self):
        self.late()
        self.world.engine.read_whole.pop("pulls:" + self.REPO)
        self.assertFalse(sb.whole(self.world.engine, "pulls:" + self.REPO)[0])
        self.assertEqual(self.stalled(), [])

    def test_a_list_not_re_read_for_20_minutes_is_not_judged(self):
        self.late()
        self.assertEqual(len(self.stalled()), 1)
        self.world.tick(sb.STALLED_LIST_MAX_AGE - 1000)
        self.assertEqual(len(self.stalled()), 1, "the list is still young enough")
        self.world.tick(1100)
        self.assertEqual(self.stalled(), [], "the pass stopped re-reading: no judgement on an old list")

    def test_the_newest_moved_pull_request_is_the_one_judged(self):
        self.late()
        at = sb.iso(self.world.clock.now() - 30)
        self.hub.records.append({"number": 12, "body": "PLAN: https://github.com/%s/issues/2\n" % self.REPO, "updated_at": at, "created_at": sb.iso(self.t0 - 86400), "head": {"sha": "d" * 40}, "labels": []})
        self.world.engine.__dict__.pop("ci_record_state")
        sb.ci_record_pass(self.world.engine, self.world.clock.now())
        self.assertEqual(self.stalled(), [], "the second open pull request moved 30 seconds ago")

    def test_the_rule_reads_no_gh(self):
        self.late()
        calls = []
        self.world.engine.gh_runner = lambda *a, **k: calls.append(a) or (_ for _ in ()).throw(AssertionError("gh called"))
        self.assertEqual(len(self.stalled()), 1)
        self.assertEqual(calls, [])

    def test_the_streak_is_ended_by_another_kind_and_the_threshold_is_config(self):
        self.report("blocked", "x")
        self.report("working", "y")
        self.late(1.5)
        self.assertEqual(self.stalled(), [])
        self.world.engine.config["stalled_working_hours"] = 1
        (wake,) = self.stalled()
        self.assertIn("1 working reports", wake.summary)

    def test_an_unreadable_decision_file_or_reminder_file_and_a_past_reminder(self):
        self.late()
        sb.add_reminder(self.world.state, "coder", self.world.clock.now() - 60, self.world.clock.now() - 120, "look", issue=2)
        self.assertEqual(len(self.stalled()), 1, "a reminder already past does not hide a stall")
        (self.world.state / sb.DECISIONS_FILE).write_text(json.dumps({"decisions": ["junk"], "errors": []}))
        self.assertEqual(len(self.stalled()), 1, "a malformed entry is skipped, not a crash")
        (self.world.state / sb.DECISIONS_FILE).write_text("not json")
        self.assertEqual(self.stalled(), [], "an unreadable decision list is no evidence")
        (self.world.state / sb.DECISIONS_FILE).write_text(json.dumps({"decisions": [], "errors": []}))
        (self.world.state / "reminders.json").write_text("{bad")
        self.assertEqual(self.stalled(), [], "an unreadable reminder file is no evidence")

    def test_a_legacy_report_record_with_no_streak_gives_none(self):
        self.late()
        path = self.world.state / sb.LAST_REPORT_FILE
        data = json.loads(path.read_text())
        for key in ("work_n", "work_since"):
            data["coder"].pop(key)
        path.write_text(json.dumps(data))
        self.assertEqual(self.stalled(), [])

    def test_a_bad_threshold_is_refused(self):
        with self.assertRaises(sb.ConfigError):
            sb.validate_config({"stalled_working_hours": 0})

    def test_the_wake_redacts_a_line_an_older_file_holds_raw(self):
        self.late()
        path = self.world.state / sb.LAST_REPORT_FILE
        data = json.loads(path.read_text())
        data["coder"]["text"] = "using ghp_" + "a" * 36
        path.write_text(json.dumps(data))
        self.assertNotIn("ghp_", self.stalled()[0].summary)

    def test_a_token_in_the_last_report_is_redacted_when_stored(self):
        self.report("working", "using ghp_" + "a" * 36)
        self.late()
        self.assertNotIn("ghp_", self.stalled()[0].summary)
        self.assertNotIn("ghp_", (self.world.state / sb.LAST_REPORT_FILE).read_text())


class TestLegitimateWaiting(WaitingInputs, ReportBase):
    """#816: the one shared predicate `legitimately_waiting`, tested once directly; and each guard alone through the REAL path of both rules
    (the idle-at-a-seam rule and the stalled-working rule): no nudge and no wake while it holds, exactly one once it ends."""

    def setUp(self):
        super().setUp()
        self.wire_inputs()
        self.world.tick(1)
        for _ in range(5):
            self.report("working", "migrating the tables")
        self.world.tick(1)

    def observation(self):
        self.world.engine.discover(self.world.clock.now())
        return self.world.engine.discovery.agents["coder"]

    def predicate(self):
        last = sb._read_small(self.world.state, sb.LAST_REPORT_FILE).get("coder")
        return sb.legitimately_waiting(self.world.engine, self.observation(), 2, self.REPO, last)

    def mode(self, which):
        """Put the worker where one rule judges it: idle past the seam window, or still working past the stalled window."""
        self.which = which
        if which == "idle":
            self.stop("all quiet")
            self.world.tick(sb.SEAM_IDLE_SECONDS + 100)
        else:
            self.world.tick(int(2.5 * 3600) - 60)
        self.apply()
        self.world.tick(60 if which == "stalled" else 0)

    def said(self):
        self.apply()
        found = self.derive()
        return [f for f in found if (":seam:" in f.key if self.which == "idle" else ":stalled:" in f.key)]

    def guards(self):
        cfg, now = self.world.engine.config, self.world.clock.now
        reminder = lambda: sb.add_reminder(self.world.state, "coder", now() + 600, now(), "look", issue=2)
        def decision(on):
            rows = [{"tier": "human", "kind": "captain", "repo": self.REPO, "number": 9}] if on else []
            (self.world.state / sb.DECISIONS_FILE).write_text(json.dumps({"decisions": rows, "errors": []}))
        def drop_reminders():
            self.world.tick(700)
        return {
            "ci in progress": (lambda: self.set_lists(checks=["success", "in_progress"]), lambda: self.set_lists(checks=["success"])),
            "ci queued": (lambda: self.set_lists(checks=["queued"]), lambda: self.set_lists(checks=["success"])),
            "review requested": (lambda: self.set_lists(pr_extra={"requested_reviewers": [{"login": "reviewer-one"}]}), lambda: self.set_lists(pr_extra={})),
            "review requested of a team": (lambda: self.set_lists(pr_extra={"requested_teams": [{"slug": "maintainers"}]}), lambda: self.set_lists(pr_extra={})),
            "younger than the review window": (lambda: self.set_lists(pr_extra={"created_at": sb.iso(now() - 600)}), lambda: self.world.tick(3600)),
            "reminder due later": (reminder, drop_reminders),
            "issue awaiting label": (lambda: self.set_lists(issue_labels=[sb.awaiting_cos_label(cfg)]), lambda: self.set_lists(issue_labels=[])),
            "pull request awaiting label": (lambda: self.set_lists(pr_labels=[sb.awaiting_label(cfg)]), lambda: self.set_lists(pr_labels=[])),
            "human decision": (lambda: decision(True), lambda: decision(False)),
        }

    def test_the_predicate_names_each_guard_and_is_clear_with_none(self):
        self.assertEqual(self.predicate().state, "clear")
        for name, (arrange, release) in self.guards().items():
            with self.subTest(name):
                arrange()
                self.apply()
                got = self.predicate()
                self.assertEqual(got.state, "waiting", name)
                self.assertTrue(got.reason)
                release()
                self.apply()
                self.assertEqual(self.predicate().state, "clear", "released")

    GUARD_CODE = {"ci in progress": "ci", "ci queued": "ci", "review requested": "review-requested", "review requested of a team": "review-requested",
                  "younger than the review window": "review-window", "reminder due later": "reminder", "issue awaiting label": "awaiting-issue",
                  "pull request awaiting label": "awaiting-pr", "human decision": "decision"}

    def test_every_guard_of_the_production_table_is_tested_alone_names_its_code_and_dies_with_its_mutant(self):
        cases = dict(self.GUARD_CODE)
        cases["a blocked or question report"] = "last-report"
        self.assertEqual(set(cases.values()), set(sb.WAITING_GUARDS), "a guard in the production table with no case here (or a case of none)")
        arranged = dict(self.guards(), **{"a blocked or question report": (lambda: self.report("question", "x"), lambda: self.report("working", "y"))})
        self.assertEqual(set(arranged), set(cases))
        for name, (arrange, release) in arranged.items():
            code = cases[name]
            with self.subTest(name):
                arrange()
                self.apply()
                self.assertEqual(self.predicate().codes, [code])
                needs, check = sb.WAITING_GUARDS[code]
                with mock.patch.dict(sb.WAITING_GUARDS, {code: (needs, lambda w: [])}):   # the mutant: this one guard never holds
                    self.assertNotIn(code, self.predicate().codes, "the mutant of %s must change the answer" % code)
                release()
                self.apply()
                self.assertEqual(self.predicate().state, "clear")

    def test_a_launch_checkpoint_reminder_is_not_a_wait_and_a_workers_own_reminder_is(self):
        now = self.world.clock.now
        sb.add_reminder(self.world.state, "coder", now() + 600, now(), "report", issue=2, condition={"while_running": "coder"})
        self.assertEqual((self.predicate().state, self.predicate().codes), ("clear", []), "the boss's checkpoint is not the worker waiting")
        for which in ("idle", "stalled"):
            self.setUp()
            self.mode(which)
            sb.add_reminder(self.world.state, "coder", self.world.clock.now() + 600, self.world.clock.now(), "report", issue=2, condition={"while_running": "coder"})
            self.assertTrue(self.said(), "%s: with only the checkpoint, the rule still speaks" % which)
        self.setUp()
        sb.add_reminder(self.world.state, "coder", now() + 600, now(), "look", issue=2)
        self.assertEqual(self.predicate().codes, ["reminder"])

    def test_a_reminder_whose_time_cannot_be_read_is_unread_toward_silence_in_both_rules(self):
        """It fails toward SAYING NOTHING (state unread), by the read-whole rule: an input that cannot be read is no evidence either way."""
        for which in ("idle", "stalled"):
            for bad in ("soon", None, [1]):
                with self.subTest(which=which, at=bad):
                    self.setUp()
                    self.mode(which)
                    now = self.world.clock.now
                    sb.add_reminder(self.world.state, "coder", now() + 600, now(), "look", issue=2)
                    items = sb.read_reminders(self.world.state)
                    items[0]["at"] = bad
                    sb.write_reminders(self.world.state, items)
                    self.assertEqual(self.predicate().state, "unread")
                    self.assertEqual(self.said(), [])

    def test_the_review_window_boundary_is_judged_at_limit_minus_one_exact_and_plus_one_second(self):
        for minutes in (10, 60):
            limit = minutes * 60
            for age, want in ((limit - 1, "waiting"), (limit, "clear"), (limit + 1, "clear")):
                with self.subTest(minutes=minutes, age=age):
                    self.world.engine.config["review_window_minutes"] = minutes
                    self.set_lists(pr_extra={"created_at": sb.iso(self.world.clock.now() - age)})
                    got = self.predicate()
                    self.assertEqual(got.state, want)
                    self.assertEqual(got.codes, ["review-window"] if want == "waiting" else [])

    def test_two_open_pull_requests_for_one_worker_it_waits_when_any_one_does(self):
        """The stated choice: every pull request that names the issue is judged, and one wait is enough (a worker with two pull requests waits on either)."""
        now = self.world.clock.now
        def second(**extra):
            self.set_lists(pr_extra={})
            self.hub.records.append({"number": 12, "body": "PLAN: https://github.com/%s/issues/2\n" % self.REPO, "updated_at": sb.iso(self.t0),
                                     "created_at": sb.iso(self.t0 - 86400), "head": {"sha": "d" * 40}, "labels": [], **extra})
            self.world.engine.__dict__.pop("ci_record_state")
            sb.ci_record_pass(self.world.engine, now())
        second()
        self.assertEqual(self.predicate().state, "clear", "two old pull requests with nothing pending")
        second(requested_reviewers=[{"login": "r"}])
        self.assertEqual(self.predicate().codes, ["review-requested"], "the second waits: the worker waits")
        second(created_at=sb.iso(now() - 60))
        self.assertEqual(self.predicate().codes, ["review-window"], "the second is young: the worker waits")
        self.set_lists(pr_extra={"requested_reviewers": [{"login": "r"}]})
        self.hub.records.append({"number": 12, "body": "PLAN: https://github.com/%s/issues/2\n" % self.REPO, "updated_at": sb.iso(self.t0), "created_at": sb.iso(self.t0 - 86400),
                                 "head": {"sha": "d" * 40}, "labels": []})
        self.world.engine.__dict__.pop("ci_record_state")
        sb.ci_record_pass(self.world.engine, now())
        self.assertEqual(self.predicate().codes, ["review-requested"], "the first waits, the second is clear: the worker waits")

    def test_a_repository_outside_plan_gates_is_silent_in_both_rules_never_nudged(self):
        """The open-PR list (and its read-whole mark) is read only for a `plan_gates` repository: without it no guard can be judged, so the read-whole rule gives no nudge and no wake."""
        for which in ("idle", "stalled"):
            with self.subTest(which):
                self.setUp()
                self.mode(which)
                self.assertTrue(self.said(), "the same fixture with the repository under plan_gates says it")
                self.world.engine.config["plan_gates"] = {"repos": {"acme/another-service": {"mode": "shadow"}}}
                self.world.engine.__dict__.pop("ci_record_state", None)
                self.world.engine.read_whole.pop("pulls:" + self.REPO, None)
                sb.ci_record_pass(self.world.engine, self.world.clock.now())   # the daemon's own pass: it never reads this repository's list
                self.assertNotIn("pulls:" + self.REPO, self.world.engine.read_whole)
                self.assertFalse(sb.whole(self.world.engine, "pulls:" + self.REPO)[0])
                found = [f for f in self.derive() if ":seam:" in f.key or ":stalled:" in f.key]
                self.assertEqual(found, [])

    def test_a_blocked_or_question_report_is_waiting_without_any_input(self):
        for kind in ("blocked", "question"):
            self.report(kind, "which one?")
            self.world.engine.read_whole.clear()   # not one input read: this guard needs none
            got = self.predicate()
            self.assertEqual((got.state, got.reason), ("waiting", "its last report is %s" % kind))

    def test_a_draft_awaits_no_review_and_an_old_unrequested_pull_request_is_clear(self):
        self.set_lists(pr_extra={"draft": True, "created_at": sb.iso(self.world.clock.now() - 60), "requested_reviewers": [{"login": "r"}]})
        self.assertEqual(self.predicate().state, "clear")
        self.set_lists(pr_extra={})
        self.assertEqual(self.predicate().state, "clear")

    def test_a_not_whole_or_unreadable_input_is_unread(self):
        for name in ("issues:" + self.REPO, "decisions", "pulls:" + self.REPO):
            with self.subTest(name):
                held = dict(self.world.engine.read_whole[name])
                sb.read_mark(self.world.engine, name, False, "cut", self.world.clock.now())
                self.assertEqual(self.predicate().state, "unread")
                self.world.engine.read_whole[name] = held
        self.set_lists(pr_extra={"created_at": "garbage"})
        self.assertEqual(self.predicate().state, "unread", "a pull request whose age cannot be told")
        self.set_lists(pr_extra={})
        (self.world.state / sb.DECISIONS_FILE).write_text("not json")
        self.assertEqual(self.predicate().state, "unread")
        (self.world.state / sb.DECISIONS_FILE).write_text(json.dumps({"decisions": [], "errors": []}))
        (self.world.state / "reminders.json").write_text("{bad")
        self.assertEqual(self.predicate().state, "unread")

    def test_each_guard_alone_gives_no_nudge_and_no_wake_and_its_end_gives_one_in_both_rules(self):
        for which, count in (("idle", 2), ("stalled", 1)):
            for name in self.guards():
                with self.subTest(which=which, guard=name):
                    self.setUp()
                    self.mode(which)
                    self.assertEqual(len(self.said()), count, "the same fixture with no guard says it")
                    self.setUp()
                    self.mode(which)
                    arrange, release = self.guards()[name]   # bound to THIS world, not the one before setUp
                    arrange()
                    self.assertEqual(self.said(), [], "no nudge and no wake while it holds")
                    release()
                    self.assertEqual(len(self.said()), count, "the stretch was not consumed: it is said when the guard ends")

    def test_a_blocked_or_question_report_holds_the_idle_rule_and_the_stalled_rule(self):
        for which in ("idle", "stalled"):
            for kind in ("blocked", "question"):
                with self.subTest(which=which, kind=kind):
                    self.setUp()
                    self.mode(which)
                    self.report(kind, "which one?")
                    self.assertEqual(self.said(), [])

    def test_the_stretch_said_after_a_guard_is_delivered_once_over_many_passes(self):
        self.mode("idle")
        self.set_lists(checks=["in_progress"])
        for _ in range(2):
            self.world.engine.run_pass()
            self.world.tick(30)
        self.assertEqual([k for n in ("coder", "platform") for a in self.world.admissions(n) for k in a["keys"] if ":seam:" in k], [])
        self.set_lists(checks=["success"])
        for _ in range(3):
            self.world.engine.run_pass()
            self.world.tick(30)
        keys = [k for n in ("coder", "platform") for a in self.world.admissions(n) for k in a["keys"] if ":seam:" in k]
        self.assertEqual(len(keys), 2, keys)

    def test_a_not_whole_input_gives_no_nudge_and_no_wake_in_either_rule(self):
        for which in ("idle", "stalled"):
            for name in ("issues:" + self.REPO, "decisions", "pulls:" + self.REPO):
                with self.subTest(which=which, input=name):
                    self.setUp()
                    self.mode(which)
                    self.apply()
                    sb.read_mark(self.world.engine, name, False, "cut", self.world.clock.now())
                    found = [f for f in self.derive() if ":seam:" in f.key or ":stalled:" in f.key]
                    self.assertEqual(found, [])

    def test_a_mark_from_an_earlier_pass_is_not_inherited(self):
        self.mode("idle")
        self.assertEqual(len(self.said()), 2)
        self.world.engine.read_whole.clear()   # a restart: nothing is whole until it is read again
        self.assertEqual([f for f in self.derive() if ":seam:" in f.key], [])

    def test_an_idle_worker_the_seam_rule_covers_is_not_also_stalled(self):
        self.mode("idle")
        self.world.tick(3 * 3600)
        self.apply()
        found = self.derive()
        self.assertEqual(len([f for f in found if ":seam:" in f.key]), 2)
        self.assertEqual([f for f in found if ":stalled:" in f.key], [])

    def test_a_bad_review_window_is_refused(self):
        with self.assertRaises(sb.ConfigError):
            sb.validate_config({"review_window_minutes": 0})


class TestWorkerOwned(OwnedInputs, ReportBase):
    """#874: the ONE function that says what a worker owns (the ask, its work items, every open pull request naming any of them), and its three
    consumers (the stalled-working rule, the idle-at-a-seam rule, the waiting predicate's guards) driven through the real engine pass."""

    def setUp(self):
        super().setUp()
        self.wire_scene()
        self.world.tick(1)
        for _ in range(5):
            self.report("working", "migrating the tables")
        self.world.tick(1)

    # -- the set (S1, S2, S12) --------------------------------------------------------------------------------------------------------------
    def test_S1_the_set_is_the_ask_its_work_items_at_any_depth_and_every_pull_request_naming_any_of_them(self):
        self.set_scene(prs=[
            self.pr(10, self.plan(3)),
            self.pr(11, "Part of #4\n"),
            self.pr(12, self.plan(2), base="integration"),
            self.pr(13, self.plan(5)),
        ])
        self.assertEqual(self.owned_numbers(), ([2, 3, 4], [10, 11, 12]))

    def test_S1_every_kind_of_the_table_is_built_and_each_mutant_changes_the_answer(self):
        self.set_scene(prs=[self.pr(10, self.plan(3)), self.pr(12, self.plan(2), base="integration")])
        self.assertEqual(self.owned_numbers(), ([2, 3, 4], [10, 12]))
        want = {"issue": ([], []), "work item": ([2], [12]), "pull request": ([2, 3, 4], [])}   # what survives when this kind is dropped
        self.assertEqual(set(want), set(sb.OWNED_KINDS), "a kind in the production table with no case here")
        for kind, expected in want.items():
            with self.subTest(kind):
                description, build = sb.OWNED_KINDS[kind]
                self.assertTrue(description)
                with mock.patch.dict(sb.OWNED_KINDS, {kind: (description, lambda ctx: [])}):
                    got = self.owned()
                    self.assertEqual(got if got is None else self.owned_numbers(), None if kind == "issue" else expected)

    def test_S1_a_mutant_that_matches_only_the_assignments_own_number_or_ignores_the_base_branch_is_caught(self):
        self.set_scene(prs=[self.pr(10, self.plan(3)), self.pr(12, self.plan(2), base="integration")])
        real = sb._owned_pulls
        def own_only(ctx):
            return [r for r in real(types.SimpleNamespace(**dict(vars(ctx), numbers={ctx.issue})))]
        def main_only(ctx):
            return [r for r in real(ctx) if (r.get("base") or {}).get("ref") == "main"]
        for mutant, pulls in ((own_only, [12]), (main_only, [10])):
            with self.subTest(mutant.__name__):
                description, _ = sb.OWNED_KINDS["pull request"]
                with mock.patch.dict(sb.OWNED_KINDS, {"pull request": (description, mutant)}):
                    self.assertEqual(self.owned_numbers()[1], pulls)

    def test_S2_a_stray_mention_owns_nothing_and_a_parent_cycle_returns(self):
        self.set_scene(prs=[
            self.pr(10, "Fixes the thing the work item #3 asked about\n"),
            self.pr(11, "Summary\n\nPLAN: https://github.com/%s/issues/3\n" % self.REPO),      # a later line is not the PLAN line
            self.pr(12, "> Closes #3\n"),                                                       # a quoted line
            self.pr(13, "Related to #3\n"),                                                     # not a strict form
            self.pr(14, "Closes acme/other-service#3\n"),                                      # another repository's number
        ])
        self.assertEqual(self.owned_numbers()[1], [])
        self.set_scene(issues={2: {"parent": 4}})   # 2 -> 4 -> 3 -> 2
        self.assertEqual(self.owned_numbers()[0], [2, 3, 4])
        self.set_scene(issues={5: {"parent": 5}, 3: {"parent": 3, "parent_repo": "acme/other-service"}})
        self.assertEqual(self.owned_numbers()[0], [2], "a self-parent and another repository's parent are no work items")

    def test_S2_a_chain_deeper_than_the_bound_ends_the_walk(self):
        for n in range(6, 20):
            self.scene["issues"][n] = {"parent": n - 1 if n > 6 else 2}
        self.apply()
        issues = self.owned_numbers()[0]
        self.assertIn(6 + sb.TRIAGE_ANCESTOR_DEPTH - 1, issues)
        self.assertNotIn(6 + sb.TRIAGE_ANCESTOR_DEPTH, issues, "the walk is bounded")

    def test_S12_a_stray_mention_does_not_move_or_hold_an_idle_assignment_and_the_rule_wakes_once(self):
        self.set_scene(prs=[self.pr(10, "Looks at #3 in prose\n", age=self.RECENT, created=self.OLD)])
        self.assertEqual(self.owned_numbers()[1], [])
        self.late()
        self.assertEqual(len(self.stalled()), 1)

    BAD_TIMES = ("not a time", None, "", 12, [], "2026-13-45T99:00:00Z")

    def readable_scene(self):
        """The ONE setup both the bad scene and its control come from: the ask (#2), two work items (#3, #4) and two owned pull requests (#10, #11)."""
        return dict(prs=[self.pr(10, self.plan(3)), self.pr(11, self.plan(4), head="b" * 40)])

    def break_member(self, member, position, value):
        """Make ONE member unreadable in ONE position (the first or the later item the member covers); returns the scene changes."""
        scene = self.readable_scene()
        if member == "assignment time":
            return dict(scene, issues={2: {"raw_time": value}})
        if member == "work item time":
            return dict(scene, issues={(3, 4)[position]: {"raw_time": value}})
        key = "head" if member == "pull request head" else "age"
        prs = [dict(p) for p in scene["prs"]]
        prs[position][key] = value
        return dict(scene, prs=prs)

    def test_an_owned_item_that_cannot_be_read_is_not_judged_for_every_member_position_and_bad_value(self):
        """Derived from OWNED_READABLE (the guard's own member table): every member, in the first AND the later position of what it covers, with each
        kind of bad value, through BOTH rules; each bad scene is built from the same setup as its control, so only the one input differs."""
        cases = []
        for member in sb.OWNED_READABLE:
            if member == "pull request head":
                values = (self.NO_HEAD, None, 0, 12, "", ["x"])   # a head that is missing, null, a number, empty, or not text
            elif member == "pull request time":
                values = tuple(("raw", v) for v in self.BAD_TIMES)   # the fake hub's marker for a raw updated_at
            else:
                values = self.BAD_TIMES
            for position in ((0,) if member == "assignment time" else (0, 1)):
                cases += [(member, position, value) for value in values]
        self.assertEqual({member for member, _, _ in cases}, set(sb.OWNED_READABLE), "a member of the guard's table with no case here")
        for member, position, value in cases:
            for rule in ("stalled", "seam"):
                with self.subTest(member=member, position=position, value=repr(value), rule=rule):
                    self.setUp()
                    self.set_scene(**self.break_member(member, position, value))
                    self.idle() if rule == "seam" else self.late()
                    self.assertEqual(self.said(rule), [], "not judged")
        for rule in ("stalled", "seam"):
            self.assertEqual(len(self.control(rule)), 2 if rule == "seam" else 1, "the control (same setup, every input readable) speaks")

    def control(self, rule):
        self.setUp()
        self.set_scene(**self.readable_scene())
        self.idle() if rule == "seam" else self.late()
        return self.said(rule)

    def test_every_member_of_the_readable_table_is_needed_a_mutant_that_drops_it_is_caught(self):
        examples = {"assignment time": (0, {"issues": {2: {"raw_time": "not a time"}}}),
                    "work item time": (1, {"issues": {4: {"raw_time": "not a time"}}}),
                    "pull request head": (1, "head"), "pull request time": (1, "age")}
        for member, (position, change) in examples.items():
            with self.subTest(member):
                scene = self.break_member(member, position, 0 if change == "head" else ("raw", "not a time")) if isinstance(change, str) else dict(self.readable_scene(), **change)
                select, check = sb.OWNED_READABLE[member]
                with mock.patch.dict(sb.OWNED_READABLE, {member: (lambda owned: [], check)}):
                    self.setUp()
                    self.set_scene(**scene)
                    self.late()
                    try:
                        silent = self.said("stalled") == []
                    except TypeError:
                        silent = False   # without the time check, max() over an unreadable time breaks the rule outright (the only crash expected)
                    self.assertFalse(silent, "without this member's check the rule no longer stays silent on the bad input: the case above catches the mutant")
        self.assertEqual(set(examples), set(sb.OWNED_READABLE))

    def reminder_answer(self, issue, owned=3):
        """What the waiting predicate answers when the (hand-edited) reminders file holds `issue`, for a worker that owns `owned` (3 is a work item;
        1 is made a work item too, so that a bool, which is equal to 1, can match)."""
        self.setUp()
        self.set_scene(issues={1: {"parent": 2}})
        now = self.world.clock.now
        sb.add_reminder(self.world.state, "coder", now() + 600, now(), "look", issue=owned)
        items = sb.read_reminders(self.world.state)
        items[0]["issue"] = issue
        sb.write_reminders(self.world.state, items)
        try:
            got = self.predicate()
        except TypeError:
            return "raised"
        return got.state

    # every value is built FROM an owned number (3, or 1 for the bool), so each one would match a set test if the type check let it through
    BAD_REMINDER_ISSUES = (("a list", [3], 3), ("a dict", {"n": 3}, 3), ("a string", "3", 3), ("a float equal to an owned number", 3.0, 3),
                           ("a bool equal to an owned number", True, 1), ("null", None, 3))

    def test_a_reminder_whose_issue_is_not_an_int_never_raises_and_holds_nothing(self):
        """A list, a dict, a string, null, a float and a bool in a hand-edited reminders file all answer "clear" (never an exception). A list or dict, a
        string and null answer as the old `==` did. A float equal to an owned number (3.0) and a bool equal to one (True, with 1 owned) used to hold under
        `==`: rejecting them is the deliberate, safer answer (only an int that is not a bool names an issue), and this test pins it."""
        for name, bad, owned in self.BAD_REMINDER_ISSUES:
            with self.subTest(issue=name):
                self.assertEqual(self.reminder_answer(bad, owned), "clear")
        for owned in (3, 4, 1):
            with self.subTest(control=owned):
                self.assertEqual(self.reminder_answer(owned, owned), "waiting", "a real int on an owned issue still waits")

    def test_one_mutant_per_allowed_type_of_the_issue_check_is_caught(self):
        raw = lambda value: True                                                       # no check: a list or dict raises
        any_int = lambda value: isinstance(value, int)                                 # a bool passes
        int_or_float = lambda value: isinstance(value, (int, float)) and not isinstance(value, bool)   # a float passes
        for name, mutant in (("no check", raw), ("a bool is an int", any_int), ("a float is a number", int_or_float)):
            with self.subTest(mutant=name):
                with mock.patch.object(sb, "_is_issue_number", mutant):
                    answers = {label: self.reminder_answer(bad, owned) for label, bad, owned in self.BAD_REMINDER_ISSUES}
                self.assertNotEqual(set(answers.values()), {"clear"}, "this mutant must change the answer of at least one bad value: %s" % answers)

    def said(self, rule):
        self.apply()
        return [f for f in self.derive() if (":seam:" if rule == "seam" else ":stalled:") in f.key]

    # -- the rules (S3, S4, S5) -------------------------------------------------------------------------------------------------------------
    def stalled(self):
        self.apply()
        return [f for f in self.derive() if ":stalled:" in f.key]

    def seam(self):
        self.apply()
        return [f for f in self.derive() if ":seam:" in f.key]

    def late(self, hours=2.5):
        self.world.tick(int(hours * 3600) - 60)
        self.apply()
        self.world.tick(60)

    def test_S3_a_work_item_pull_request_that_moved_is_movement_the_asks_old_time_alone_would_wake(self):
        self.set_scene(prs=[self.pr(10, self.plan(3))])
        self.late()
        self.assertEqual(len(self.stalled()), 1, "everything owned is old: one wake")
        self.set_scene(prs=[self.pr(10, self.plan(3), age=self.RECENT)])
        self.assertEqual(self.stalled(), [])

    def test_S4_movement_of_any_owned_thing_counts_and_the_wake_names_the_ask_when_all_is_old(self):
        self.set_scene(prs=[self.pr(10, self.plan(3)), self.pr(11, self.plan(4), head="b" * 40)])
        self.late()
        self.assertEqual(len(self.stalled()), 1)
        self.set_scene(issues={4: {"age": self.RECENT}})
        self.assertEqual(self.stalled(), [], "a work item updated 10 minutes ago")
        self.set_scene(issues={4: {"age": self.OLD}})
        self.assertEqual(len(self.stalled()), 1)
        self.set_scene(prs=[self.pr(10, self.plan(3)), self.pr(11, self.plan(4), head="c" * 40)])
        self.assertEqual(self.stalled(), [], "the head of the SECOND owned pull request changed, under an old updated time")
        self.late()
        (wake,) = self.stalled()
        self.assertRegex(wake.summary, r"^no movement for 2\.5h on acme/widget-service#1[01] ")

    def test_S4_the_head_of_each_owned_pull_request_is_remembered_on_its_own(self):
        self.set_scene(prs=[self.pr(10, self.plan(3)), self.pr(11, self.plan(4))])
        self.stalled()
        self.late()
        self.assertEqual(len(self.stalled()), 1)
        self.set_scene(prs=[self.pr(10, self.plan(3)), self.pr(11, self.plan(4), head="d" * 40)])
        self.assertEqual(self.stalled(), [])
        self.assertEqual(sorted(self.engine_heads()), [10, 11])

    def engine_heads(self):
        for source in self.world.engine.sources:
            heads = getattr(source, "_heads", None)
            if heads is not None:
                return heads["coder"]
        self.fail("the rule's head memory is not found")

    def idle(self):
        self.stop("all quiet")
        self.world.tick(sb.SEAM_IDLE_SECONDS + 100)

    def test_S5_a_coder_waiting_on_ci_or_review_of_its_work_item_pull_request_is_not_nudged(self):
        self.idle()
        cases = (
            ("ci running", dict(), ["in_progress"]),
            ("review requested", dict(requested_reviewers=[{"login": "reviewer-one"}]), None),
            ("younger than the review window", dict(created=600), None),
        )
        for name, extra, checks in cases:
            with self.subTest(name):
                self.set_scene(prs=[self.pr(10, self.plan(3), **extra)])
                if checks:
                    self.world.engine.ci_record_state.pr_state["%s#10" % self.REPO].update(
                        {"examined_head": "a" * 40, "checks": [{"name": "ci", "conclusion": c} for c in checks]})
                    self.assertEqual(self.derive_seam(), [])
                else:
                    self.assertEqual(self.seam(), [])
        self.set_scene(prs=[self.pr(10, self.plan(3))])
        self.world.engine.ci_record_state.pr_state["%s#10" % self.REPO].update(
            {"examined_head": "a" * 40, "checks": [{"name": "ci", "conclusion": "success"}]})
        self.assertEqual(sorted((f.kind, f.recipient) for f in self.derive_seam()), [("nudge", "coder"), ("worker.idle", "platform")])

    def derive_seam(self):
        return [f for f in self.derive() if ":seam:" in f.key]

    # -- the guards (S6) --------------------------------------------------------------------------------------------------------------------
    def observation(self):
        self.world.engine.discover(self.world.clock.now())
        return self.world.engine.discovery.agents["coder"]

    def predicate(self):
        last = sb._read_small(self.world.state, sb.LAST_REPORT_FILE).get("coder")
        return sb.legitimately_waiting(self.world.engine, self.observation(), 2, self.REPO, last)

    def item_triggers(self):
        """One trigger per guard, each on a WORK ITEM (#3) or on the pull request that names it (#10)."""
        cfg, now = self.world.engine.config, self.world.clock.now
        pr = lambda **extra: self.set_scene(prs=[self.pr(10, self.plan(3), **extra)])
        def ci():
            pr()
            self.world.engine.ci_record_state.pr_state["%s#10" % self.REPO].update(
                {"examined_head": "a" * 40, "checks": [{"name": "ci", "conclusion": "in_progress"}]})
        def decision(number):
            pr()
            (self.world.state / sb.DECISIONS_FILE).write_text(json.dumps({"decisions": [{"tier": "human", "kind": "captain", "repo": self.REPO, "number": number}], "errors": []}))
        return {
            "awaiting-issue": lambda: self.set_scene(issues={3: {"labels": [sb.awaiting_cos_label(cfg)]}}),
            "awaiting-pr": lambda: pr(labels=[sb.awaiting_label(cfg)]),
            "ci": ci,
            "review-requested": lambda: pr(requested_reviewers=[{"login": "reviewer-one"}]),
            "review-window": lambda: pr(created=600),
            "reminder": lambda: (pr(), sb.add_reminder(self.world.state, "coder", now() + 600, now(), "look", issue=3)),
            "decision": lambda: decision(3),
        }

    def test_S6_every_guard_holds_on_an_owned_work_item_or_its_pull_request_and_the_tables_are_complete(self):
        triggers = self.item_triggers()
        self.assertEqual(set(triggers) | {"last-report"}, set(sb.WAITING_GUARDS), "a guard in the production table with no work-item case here")
        self.assertEqual(set(sb.WORKER_OWNED_CONSUMERS), set(sb.WAITING_GUARDS) | {"stalled-working", "idle-at-a-seam"}, "a consumer of the set with no row stating what it takes")
        self.assertEqual(self.predicate().state, "clear")
        for code, arrange in triggers.items():
            with self.subTest(code):
                self.setUp()
                arrange()
                got = self.predicate()
                self.assertEqual((got.state, got.codes), ("waiting", [code]))

    def test_S6_a_decision_on_the_work_items_pull_request_waits_too(self):
        self.set_scene(prs=[self.pr(10, self.plan(3))])
        (self.world.state / sb.DECISIONS_FILE).write_text(json.dumps({"decisions": [{"tier": "human", "kind": "captain", "repo": self.REPO, "number": 10}], "errors": []}))
        self.assertEqual(self.predicate().codes, ["decision"])

    def test_S9_each_guard_that_still_reads_the_old_lookup_is_caught(self):
        """One mutant per guard (the table's own rows): the guard sees only the assignment and the pull requests naming it, so its work-item case no longer holds."""
        triggers = self.item_triggers()
        for code in triggers:
            with self.subTest(code):
                self.setUp()
                triggers[code]()
                needs, check = sb.WAITING_GUARDS[code]
                def old(w, check=check):
                    narrow = types.SimpleNamespace(**dict(vars(w), issues=w.issues[:1], numbers={w.issue}, mine=[r for r in w.mine if any(ref[1] == w.issue for ref in sb.pr_body_refs(r.get("body")))]))
                    return check(narrow)
                with mock.patch.dict(sb.WAITING_GUARDS, {code: (needs, old)}):
                    self.assertNotIn(code, self.predicate().codes, "the mutant of %s must stop holding" % code)
                self.assertEqual(self.predicate().codes, [code])

    # -- the read-whole rule and no new read (S7, S10, S11) --------------------------------------------------------------------------------
    def not_whole(self):
        """The inputs, each made not-whole in turn: (name, break, mend)."""
        now = self.world.clock.now
        def cut(on):
            self.hub.cut = on
            self.apply()
        def fail(on):
            self.hub.fail = on
            self.apply()
        def mark(name, on):
            sb.read_mark(self.world.engine, name, on, "" if on else "cut", now())
        return {
            "pull list cut": (lambda: cut(True), lambda: cut(False)),
            "pull list failed": (lambda: fail(True), lambda: fail(False)),
            "pull list stale": (lambda: self.world.tick(sb.STALLED_LIST_MAX_AGE + 60), self.apply),
            "issue list not whole": (lambda: mark("issues:" + self.REPO, False), self.apply),
            "decision list not whole": (lambda: mark("decisions", False), self.apply),
        }

    def test_S7_S11_a_list_that_is_not_whole_gives_no_wake_and_no_nudge_and_no_call_then_one_when_whole(self):
        for rule in ("stalled", "seam"):
            for name, (do, mend) in self.not_whole().items():
                with self.subTest(rule=rule, input=name):
                    self.setUp()
                    self.set_scene(prs=[self.pr(10, self.plan(3))])
                    if rule == "seam":
                        self.idle()
                    else:
                        self.late()
                    mend()
                    do()
                    self.assertEqual([f for f in self.derive() if (":seam:" if rule == "seam" else ":stalled:") in f.key], [], name)
                    mend()
                    self.apply()
                    want = 2 if rule == "seam" else 1
                    self.assertEqual(len([f for f in self.derive() if (":seam:" if rule == "seam" else ":stalled:") in f.key]), want)

    def test_S10_the_rules_make_no_read_of_their_own(self):
        self.set_scene(prs=[self.pr(10, self.plan(3))])
        paths = list(self.hub.paths)
        self.assertEqual(paths, ["repos/%s/pulls?state=open&per_page=100" % self.REPO] * len(paths))
        self.late()
        before = list(self.hub.paths)
        self.derive()
        self.assertEqual(self.hub.paths, before, "judging a worker reads nothing")   # the gh runner of wire_inputs raises on any call

    # -- ask -> work item -> PR through all three rules (S8) -------------------------------------------------------------------------------
    CASES = {   # case -> (issue changes, the pull requests, does the worker still speak)
        "ask only, the pull request names the ask": (dict(issues={3: {"parent": None}, 4: {"parent": None}}), lambda s: [s.pr(10, s.plan(2))], False),
        "work item, the pull request names the work item": (dict(), lambda s: [s.pr(10, s.plan(3))], False),
        "a pull request into an integration branch": (dict(), lambda s: [s.pr(10, s.plan(3), base="integration")], False),
        "a pull request naming only the ask": (dict(), lambda s: [s.pr(10, s.plan(2))], False),
        "no pull request": (dict(), lambda s: [], True),
        "control: a pull request naming an unrelated issue": (dict(), lambda s: [s.pr(10, s.plan(5))], True),
    }

    def run_case(self, case, rule):
        self.setUp()
        issues, make, _ = self.CASES[case]
        self.set_scene(issues=issues)
        if rule == "stalled":
            self.set_scene(prs=make(self))
            self.late()
            self.set_scene(prs=[dict(p, age=self.RECENT) for p in make(self)])
            return [f for f in self.derive() if ":stalled:" in f.key]
        self.idle()
        self.set_scene(prs=[dict(p, requested_reviewers=[{"login": "reviewer-one"}]) for p in make(self)])
        return [f for f in self.derive() if ":seam:" in f.key]

    def test_S8_every_case_through_the_stalled_rule_the_seam_rule_and_the_waiting_predicate(self):
        for case, (_, make, speaks) in self.CASES.items():
            for rule, count in (("stalled", 1), ("seam", 2)):
                with self.subTest(case=case, rule=rule):
                    self.assertEqual(len(self.run_case(case, rule)), count if speaks else 0)
            with self.subTest(case=case, rule="waiting"):
                self.setUp()
                issues, make, _ = self.CASES[case]
                self.set_scene(issues=issues, prs=[dict(p, requested_reviewers=[{"login": "reviewer-one"}]) for p in make(self)])
                self.assertEqual(self.predicate().state, "clear" if speaks else "waiting")


class TestUnreportedStop(ReportBase):
    def facts(self):
        return self.derive()

    def assigning_id(self):
        return next(m["id"] for m in self.world.v2.sessions[self.coder]["messages"] if m["type"] == "user")

    def test_a_stop_after_a_report_is_only_a_rider_and_jev_is_not_asked(self):
        self.stop("OWED-ME")
        self.world.tick(1)
        self.report()
        self.world.tick(5)
        self.assertEqual(self.kinds(self.facts()), [("worker.idle", "platform", True)])
        self.assertEqual(self.triage_events(), [])

    def test_a_send_to_the_boss_counts_as_telling_it(self):
        self.stop("OWED-ME")
        self.world.tick(1)
        self.world.new_engine("cli").send("coder", "platform", "done, see the PR")
        self.world.tick(5)
        self.assertEqual(self.kinds(self.facts()), [("worker.idle", "platform", True)], "report then stop: no nudge")
        self.assertEqual(self.triage_events(), [])

    def test_a_stop_with_no_report_and_no_send_still_nudges(self):
        self.stop("OWED-ME: the migration is finished")
        self.assertIn("nudge", [f.kind for f in self.facts()])

    def retire_entry(self, **fields):
        entry = {"at": int(self.world.clock.now()), "by": "x", "reason": "y", "session": self.world.sessions["coder"], "auto": False}
        entry.update(fields)
        set_retired(self.world.state, {"coder": entry} if entry is not None else {})
        for source in self.world.engine.sources:                      # a stop is judged once and remembered: forget it so the next look decides afresh
            getattr(source, "_stops", {}).clear()

    def test_a_retired_worker_is_not_nudged_nor_reported_as_stopped_and_the_model_is_not_asked(self):
        self.stop("OWED-ME: the migration is finished")
        self.world.engine.state_dir = self.world.state
        self.retire_entry()
        self.assertEqual(self.kinds(self.facts()), [("worker.idle", "platform", True)])       # only the idle rider: the rest is silenced
        self.assertEqual(self.triage_events(), [], "the decision model is not asked about a retired worker")

    def test_a_retirement_of_another_session_or_another_name_does_not_silence_a_stop_and_one_with_no_session_does(self):
        self.stop("OWED-ME: the migration is finished")
        self.world.engine.state_dir = self.world.state
        self.retire_entry(session="ses_a_session_this_worker_no_longer_has")
        self.assertIn("nudge", [f.kind for f in self.facts()], "a stale retirement of an older session still lets the stop be nudged")
        set_retired(self.world.state, {"someone-else": {"at": 1, "by": "x", "reason": "y", "session": self.world.sessions["coder"], "auto": False}})
        for source in self.world.engine.sources:
            getattr(source, "_stops", {}).clear()
        self.assertIn("nudge", [f.kind for f in self.facts()], "another name's retirement does nothing")
        self.retire_entry(session=None)
        self.assertNotIn("nudge", [f.kind for f in self.facts()], "an entry that names no session retires the name")

    def test_a_stop_with_no_report_and_a_jev_answer_of_owed_nudges_the_worker_once(self):
        self.stop("OWED-ME: the migration is finished")
        found = self.facts()
        self.assertEqual(self.kinds(found), [("nudge", "coder", False), ("worker.idle", "platform", True)])
        nudge = next(f for f in found if f.kind == "nudge")
        self.assertEqual(nudge.key, "nudge:%s:%s" % (self.coder, self.assigning_id()))
        for part in ("You stopped without telling platform", "fleet-switchboard report <state>",
                     "If nothing changed since your last report, say nothing"):
            self.assertIn(part, nudge.summary)
        (event,) = self.triage_events()
        self.assertEqual(event["detail"]["outcome"], "nudge")

    def test_the_nudge_is_delivered_to_the_worker_as_a_wake_and_only_once(self):
        self.stop("OWED-ME")
        self.world.tick(1)
        self.world.engine.run_pass()
        (nudge,) = self.world.admissions("coder")
        self.assertEqual((nudge["resume"], nudge["delivery"]), (True, "queue"))
        self.assertEqual(nudge["keys"], ["nudge:%s:%s" % (self.coder, self.assigning_id())])
        self.assertEqual(self.world.admissions("platform"), [])

    def test_a_second_unreported_stop_after_the_nudge_wakes_the_boss_with_one_fact(self):
        self.stop("OWED-ME")
        self.world.tick(1)
        self.world.engine.run_pass()   # the nudge wakes the worker; its turn ends again at once
        self.world.tick(2)
        self.set_reply("OWED-ME still quiet")
        found = self.facts()
        stopped = [f for f in found if f.kind == "worker.stopped"]
        self.assertEqual(len(stopped), 1)
        self.assertFalse(stopped[0].rider)
        self.assertEqual(stopped[0].recipient, "platform")
        self.assertIn("coder stopped without reporting (success): OWED-ME still quiet", stopped[0].summary)
        self.assertEqual([f.kind for f in found if f.kind == "nudge"], [])
        self.assertEqual([f.kind for f in found if f.kind == "worker.idle"], [])  # the stop is not said twice
        self.assertEqual(self.triage_events()[-1]["detail"]["outcome"], "stopped")
        self.world.tick(100)
        self.world.engine.run_pass()
        self.assertEqual([k for a in self.world.admissions("platform") for k in a["keys"]
                          if k.startswith("worker.stopped:")].__len__(), 1)

    def test_the_idle_that_caused_the_nudge_is_not_a_second_stop(self):
        self.stop("OWED-ME")
        self.world.tick(1)
        self.world.engine.run_pass()
        # herdr may still show the old idle for a moment: the nudge is newer than that idle (a restart: no memory)
        self.world.v2.sessions[self.coder]["idle"] = EPOCH
        self.world.engine = self.world.new_engine()
        found = self.derive()
        self.assertEqual([f.kind for f in found if f.kind in ("worker.stopped", "nudge")], [])

    def test_without_the_once_check_the_worker_is_nudged_at_every_stop(self):
        os.environ[sb.FAULT_ENV] = "no-nudge-once"
        self.stop("OWED-ME")
        self.world.tick(1)
        self.world.engine.run_pass()
        self.world.tick(2)
        self.set_reply("OWED-ME")
        found = self.facts()
        self.assertEqual(sorted(f.kind for f in found), ["nudge", "worker.idle"])
        self.assertEqual([f for f in found if f.kind == "worker.stopped"], [])

    def test_a_low_probability_is_silent_and_the_idle_stays_a_rider(self):
        self.stop("nothing to say")
        self.assertEqual(self.kinds(self.facts()), [("worker.idle", "platform", True)])
        (event,) = self.triage_events()
        self.assertEqual(event["detail"]["outcome"], "silent")
        self.assertEqual(self.world.admissions("platform"), [])

    def test_the_threshold_is_configurable(self):
        world = self.make_world(config={"report_triage": {"owed_threshold": 0.99}})
        world.v2.start_turn(world.sessions["coder"], "fleet task", fleet=True)
        world.v2.sessions[world.sessions["coder"]]["messages"][-1]["text"] = "OWED-ME"
        found = self.derive(world)
        self.assertEqual([f.kind for f in found], ["worker.idle"])
        with self.assertRaises(sb.ConfigError):
            sb.validate_config({"report_triage": {"owed_threshold": 0}})

    def test_jev_failing_fails_open_to_one_stopped_fact(self):
        self.stop("JEV-DOWN: something happened")
        found = self.facts()
        self.assertEqual(self.kinds(found), [("worker.stopped", "platform", False)])
        (event,) = self.triage_events()
        self.assertEqual(event["detail"]["outcome"], "stopped")
        self.assertIn("unreachable", event["detail"]["reason"])

    def test_the_no_fail_open_fault_goes_quiet_when_jev_fails(self):
        os.environ[sb.FAULT_ENV] = "no-fail-open"
        self.stop("JEV-DOWN")
        self.assertEqual(self.kinds(self.facts()), [("worker.idle", "platform", True)])

    def test_no_decision_model_at_all_also_fails_open(self):
        world = World(self, agents=("platform",))
        world.add_agent("coder", fleet={"role": "coder", "reports_to": "platform", "issue": 2})
        world.v2.start_turn(world.sessions["coder"], "fleet task", fleet=True)
        self.assertEqual(self.kinds(self.derive(world)), [("worker.stopped", "platform", False)])

    def test_a_stop_is_asked_about_once_across_passes(self):
        self.stop("OWED-ME")
        self.facts()
        self.facts()
        self.assertEqual(len(self.triage_events()), 1)

    def test_the_audit_records_question_answer_outcome_and_latency_and_no_credential(self):
        os.environ["OPENROUTER_API_KEY"] = "sk-or-secret-value"
        self.stop("OWED-ME")
        self.facts()
        (event,) = self.triage_events()
        detail = event["detail"]
        self.assertEqual(detail["question"]["ids"], ["report_owed"])
        self.assertEqual(detail["question"]["state"]["role"], "coder")
        self.assertEqual(detail["answer"], {"report_owed": 0.95})
        self.assertIn("latency_ms", detail)
        self.assertEqual((detail["worker"], detail["boss"]), ("coder", "platform"))
        self.assertNotIn("sk-or-secret-value", json.dumps(self.world.audit()))

    def test_the_question_carries_the_ask_the_role_and_the_last_reply(self):
        state = sb.report_owed_state("coder", "Add a health check", "GET /health is 200", "the reply", "platform")
        self.assertEqual(state["intent"], "Add a health check")
        self.assertEqual(state["done_when"], "GET /health is 200")
        question = sb.report_owed_questions()["report_owed"]
        self.assertEqual(question["type"], "noul")
        self.assertIn("boss has not been told", question["instructions"])

    def test_only_a_human_prompt_or_the_boss_or_the_brief_assigns_not_a_notice(self):
        self.stop("OWED-ME")
        self.world.tick(1)
        self.report()
        self.world.tick(1)
        self.world.fact("coder", "github:notice:1", "an update", kind="github")
        self.world.fact("coder", "reminder:1", "a reminder", kind="reminder")
        self.world.tick(100)
        self.world.engine.run_pass()
        self.world.tick(2)
        self.set_reply("OWED-ME")
        # the notices are in the worker's transcript, newer than the report, and assign nothing
        kinds = [f.kind for f in self.facts()]
        self.assertNotIn("nudge", kinds)
        self.assertNotIn("worker.stopped", kinds)

    def test_a_new_message_from_the_boss_is_a_new_assignment_and_a_report_before_it_does_not_count(self):
        self.stop("OWED-ME")
        self.world.tick(1)
        self.report()
        self.world.tick(5)
        self.world.new_engine("cli").send("platform", "coder", "now do the second thing")
        self.world.tick(5)
        self.set_reply("OWED-ME")
        self.assertIn("nudge", [f.kind for f in self.facts()])

    def second_stop_after_a_nudge(self, reported_before=True):
        self.stop("OWED-ME")
        self.world.tick(1)
        if reported_before:
            self.report()
        self.world.tick(5)
        self.world.new_engine("cli").send("platform", "coder", "do the second thing")  # a new assignment
        self.world.tick(5)
        self.set_reply("OWED-ME")
        self.world.engine.run_pass()   # the nudge goes to the worker
        self.world.tick(2)
        self.set_reply("OWED-ME nothing reported")
        return self.facts()

    def test_a_report_from_before_the_current_assignment_never_silences_a_second_stop(self):
        found = self.second_stop_after_a_nudge()
        self.assertEqual(len([f for f in found if f.kind == "worker.stopped"]), 1)
        self.assertEqual(self.triage_events()[-1]["detail"]["outcome"], "stopped")

    def test_a_report_after_the_assignment_makes_the_stop_only_a_rider(self):
        self.stop("OWED-ME")
        self.world.tick(1)
        self.world.new_engine("cli").send("platform", "coder", "do the second thing")
        self.world.tick(5)
        self.report()
        self.world.tick(2)
        self.set_reply("OWED-ME")
        self.assertEqual([f.kind for f in self.facts() if f.kind in ("worker.stopped", "nudge")], [])

    def test_a_worker_idle_line_is_folded_only_when_it_ended_cleanly(self):
        def idle(name, clean):
            fact = sb.Fact("worker.idle:%s:1" % name, "platform", "worker.idle", "%s finished" % name, 5,
                           sender=name, rider=True)
            fact.clean = clean
            return fact
        news = sb.Fact("report:coder:a", "platform", "report", "done: shipped", 4, sender="coder")
        text, carried = sb.compose("platform", [idle("calm", True), idle("broken", False), news])
        self.assertEqual(len(carried), 3)
        self.assertIn("1 worker finish with no change (calm)", text)
        self.assertIn("broken finished", text)  # a failed worker's line is shown in full
        for outcome, folded in (("success", True), ("failed", False), ("aborted", False)):
            self.assertEqual(outcome in sb.QUIET_OUTCOMES, folded)

    def test_idle_riders_fold_into_one_quiet_line_next_to_real_news(self):
        idle = [sb.Fact("worker.idle:s%d:1" % i, "platform", "worker.idle", "w%d finished its turn" % i, 5 + i,
                        sender="w%d" % i, rider=True) for i in range(3)]
        for fact in idle:
            fact.clean = True
        news = sb.Fact("report:coder:a", "platform", "report", "done: shipped", 4, sender="coder")
        text, carried = sb.compose("platform", idle + [news])
        self.assertEqual(len(carried), 4)
        self.assertEqual(text.count("- quiet:"), 1)
        self.assertIn("3 worker finishes with no change (w0, w1, w2)", text)
        self.assertNotIn("finished its turn", text)
        self.assertIn("done: shipped", text)
        alone, _ = sb.compose("platform", idle)
        self.assertEqual(alone.count("worker.idle from"), 3)  # no news: nothing to fold under

    def test_a_stop_older_than_the_rider_age_is_not_triaged(self):
        self.stop("OWED-ME")
        self.world.tick(3700)
        self.assertEqual([f.kind for f in self.facts()], ["worker.idle"])  # only the rider, which the engine drops
        self.assertEqual(self.triage_events(), [])

    def test_a_read_only_engine_never_asks_jev(self):
        self.stop("OWED-ME")
        engine = self.world.new_engine(writable=False)
        engine.discover(self.world.clock.now())
        found = engine.collect_facts()[0]
        self.assertEqual([f.kind for f in found], ["worker.idle"])
        self.assertEqual(self.world.audit(), [])

    def test_the_idle_wakes_fault_makes_a_bare_idle_wake_again(self):
        os.environ[sb.FAULT_ENV] = "idle-wakes"
        self.stop("nothing")
        self.world.tick(1)
        self.report()
        self.world.tick(5)
        found = [f for f in self.derive() if f.kind == "worker.idle"]
        self.assertFalse(found[0].rider)

    def test_the_ignore_reports_fault_forgets_that_the_worker_reported(self):
        self.stop("OWED-ME")
        self.world.tick(1)
        self.report()
        self.world.tick(5)
        os.environ[sb.FAULT_ENV] = "ignore-reports"
        self.assertIn("nudge", [f.kind for f in self.derive()])

    def test_the_pass_end_to_end_reported_work_wakes_the_boss_once(self):
        self.stop("OWED-ME", lasts=0)
        self.world.tick(1)
        self.report("done", "PR up")
        self.world.tick(300)
        self.world.engine.run_pass()
        self.assertEqual(len(self.world.admissions("platform")), 1)
        self.assertEqual(self.world.admissions("coder"), [])
