"""Test classes moved out of bin/test-switchboard (text unchanged): cases_30."""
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


class MergeGateBase(Base):
    def setUp(self):
        super().setUp()
        self.gate = sb.load_module("merge_gate")
        self.reading = sb.load_module("pr_reading")
        self.fake = FakeMergeGitHub()
        self.repo, self.n = self.fake.repo, self.fake.number
        self.state = self.home / "mg-state"
        self.state.mkdir()
        self.conf = self.gate.settings({"merge_gate": {"repos": {self.repo: {}}}})

    def facts(self):
        return self.gate.read_facts(self.reading, self.fake, self.repo, self.n, self.conf)

    def run_pass(self, who="coder-a", gate=None, **more):
        gate = gate or self.gate
        return gate.gate_pass(self.reading, self.fake, self.conf, self.state, self.repo, self.n, who, made_up_pid(), self.fake.clock, self.fake.sleep,
                              alive=lambda pid: True, **more)

    def check(self, caller="coder-a", person=False, waived=False, gate=None):
        gate = gate or self.gate
        return gate.check_merge(self.reading, self.fake, self.conf, self.state, self.repo, self.n, caller, person, lambda head: waived, self.fake.clock,
                                alive=lambda pid: True)

    def moved(self):
        self.fake.tip = MG_NEWTIP


class TestMergeGateDecision(MergeGateBase):
    """The read-only block and the decision (#962 clauses 2, 3, 6, 7)."""

    def tree(self):
        return sorted(str(p.relative_to(self.home)) for p in self.home.rglob("*"))

    def test_a_branch_that_has_not_moved_is_allowed_and_the_block_says_six_facts_and_writes_nothing(self):
        before = self.tree()
        facts = self.facts()
        allowed, reason, need = self.gate.decide(facts)
        text = self.gate.block(facts, allowed, reason)
        self.assertEqual((allowed, need), (True, None))
        for label in ("branch tip now:", "CI computed on tip:", "equal:", "CI result at head", "latest run on branch:", "merge allowed now:"):
            self.assertEqual(sum(1 for line in text.splitlines() if label in line), 1, label)
        self.assertIn("equal:                    yes", text)
        self.assertEqual((self.fake.writes, self.tree()), ([], before), "reading writes no file, label, comment or branch")

    def test_a_branch_that_moved_is_not_allowed_and_names_the_rerun_as_the_way_forward(self):
        self.moved()
        facts = self.facts()
        allowed, reason, need = self.gate.decide(facts)
        self.assertEqual((allowed, need), (False, "rerun"))
        self.assertIn("moved after the last green run", reason)
        self.assertIn("equal:                    no", self.gate.block(facts, allowed, reason))
        self.assertEqual(self.fake.writes, [], "the read-only command never re-runs anything")

    def test_unreadable_unknown_and_pending_runs_each_block_with_a_reason(self):
        cases = []
        for broken in ("actions/runs?head_sha", "git/ref/heads"):
            fake = FakeMergeGitHub()
            fake.broken = {broken}
            cases.append(fake)
        pending = FakeMergeGitHub()
        pending.runs[0].update(status="in_progress", conclusion=None)
        cases.append(pending)
        unknown = FakeMergeGitHub()
        unknown.runs[0].update(conclusion="startup_failure")
        cases.append(unknown)
        for fake in cases:
            with self.subTest(broken=sorted(fake.broken), runs=[r["conclusion"] for r in fake.runs]):
                facts = self.gate.read_facts(self.reading, fake, self.repo, self.n, self.conf)
                allowed, reason, _ = self.gate.decide(facts)
                self.assertFalse(allowed)
                self.assertTrue(reason)

    def test_a_red_pull_request_run_names_the_failing_job(self):
        self.fake.runs[0].update(id=2, conclusion="failure")
        allowed, reason, _ = self.gate.decide(self.facts())
        self.assertFalse(allowed)
        self.assertIn("ci / unit-tests", reason)
        self.assertNotIn("lint", reason)

    def test_a_red_latest_run_on_the_branch_blocks_every_merge_into_it(self):
        self.fake.branch_runs[0]["conclusion"] = "failure"
        allowed, reason, _ = self.gate.decide(self.facts())
        self.assertFalse(allowed)
        self.assertIn("latest completed run on main is red", reason)

    def test_a_cancelled_branch_run_is_a_superseded_run_not_a_red_branch(self):
        self.fake.branch_runs[0]["conclusion"] = "cancelled"
        self.assertTrue(self.gate.decide(self.facts())[0])

    def test_gated_branches_default_to_the_default_branch_and_the_integration_branch_only_when_listed(self):
        gate = self.gate
        none = gate.settings({"merge_gate": {"repos": {self.repo: {}}}})
        listed = gate.settings({"merge_gate": {"repos": {self.repo: {"branches": ["main", "integration"]}}}})
        other = gate.settings({"merge_gate": {"repos": {self.repo: {"branches": ["release"]}}}})
        self.assertEqual([gate.is_gated(c, self.repo, b, "main") for c in (none, listed, other) for b in ("main", "integration")],
                         [True, False, True, True, False, False])
        self.assertFalse(gate.is_gated(gate.settings({}), self.repo, "main", "main"), "a repository not listed is not enforced")

    def test_the_integration_branch_is_allowed_without_a_gate_pass_when_the_key_does_not_list_it(self):
        self.fake.base = "integration"
        self.moved()
        self.assertEqual(self.check(), (True, "branch integration is not gated", MG_HEAD), "the head is returned: the shim binds the merge to it")

    def test_the_configuration_key_is_validated(self):
        gate = self.gate
        gate.validate({"repos": {"acme-org/widget-service": {"branches": ["main"]}}, "wait_minutes": 45})
        for bad in ({"repos": []}, {"repos": {"nope": {}}}, {"repos": {self.repo: {"branches": []}}}, {"wait_minutes": 0}, {"other": 1}, []):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                gate.validate(bad)
        self.assertEqual(gate.settings({"merge_gate": {}})["wait"], 45 * 60, "the wait defaults to 45 minutes")


class TestMergeGateRerun(MergeGateBase):
    """The re-run on the current merge ref (clause 3, PC-2): head and labels untouched, wait, green allows, red or timeout blocks."""

    def baseline(self):
        return (self.fake.head, list(self.fake.labels))

    def test_a_moved_branch_is_rerun_without_a_change_of_head_or_labels_and_allowed_on_green(self):
        self.moved()
        before = self.baseline()
        ok, lines = self.run_pass()
        self.assertTrue(ok, lines)
        self.assertEqual(self.baseline(), before, "the head and the labels are identical to the baseline")
        self.assertEqual([w[-1] for w in self.fake.writes], ["state=closed", "state=open"], "the only writes: close and reopen the pull request")
        self.assertEqual(self.gate.read_pass(self.state, self.repo, self.n)["tip"], MG_NEWTIP)
        self.assertTrue(any("gate passed" in l for l in lines))

    def test_a_red_rerun_blocks_and_names_the_failing_job(self):
        self.moved()
        self.fake.rerun_result = "failure"
        ok, lines = self.run_pass()
        self.assertFalse(ok)
        self.assertIn("unit-tests", lines[-1])
        self.assertIsNone(self.gate.read_pass(self.state, self.repo, self.n))
        self.assertIsNone(self.gate.read_lock(self.state, self.repo, "main"))

    def test_a_rerun_that_does_not_finish_in_time_blocks_and_says_the_limit(self):
        self.moved()
        self.fake.rerun_result = None
        ok, lines = self.run_pass(wait_seconds=300)
        self.assertFalse(ok)
        self.assertIn("within 5 minutes", lines[-1])
        self.assertEqual(self.fake.writes[-1][-1], "state=open", "the pull request is open again")

    def test_a_held_pull_request_is_not_closed_by_the_gate_unless_told_to(self):
        self.moved()
        self.fake.labels = ["fleet:merge-captain"]
        ok, lines = self.run_pass()
        self.assertFalse(ok)
        self.assertEqual(self.fake.writes, [])
        self.assertIn("--rerun-held", lines[-1])
        ok, lines = self.run_pass(allow_held=True)
        self.assertTrue(ok, lines)
        self.assertEqual(self.fake.labels, ["fleet:merge-captain"])

    def test_a_reopen_that_fails_says_how_to_reopen(self):
        self.moved()
        self.fake.reopen_fails = True
        ok, lines = self.run_pass()
        self.assertFalse(ok)
        self.assertIn("gh pr reopen 12", lines[-1])

    def test_a_branch_that_moves_while_the_lock_is_taken_is_not_passed(self):
        real = self.gate.acquire

        def acquire_then_move(*a, **k):
            got = real(*a, **k)
            self.fake.tip = MG_NEWTIP   # the branch moves after the facts were read and before the tip is read again
            return got
        with mock.patch.object(self.gate, "acquire", acquire_then_move):
            ok, lines = self.run_pass()
        self.assertFalse(ok)
        self.assertIn("moved while the gate ran", lines[-1])
        self.assertIsNone(self.gate.read_pass(self.state, self.repo, self.n))
        self.assertIsNone(self.gate.read_lock(self.state, self.repo, "main"), "the lock is let go")

    def test_an_unmoved_branch_is_not_rerun(self):
        ok, lines = self.run_pass()
        self.assertTrue(ok, lines)
        self.assertEqual(self.fake.writes, [])


class TestMergeGateLock(MergeGateBase):
    """One merge into a branch at a time (clause 4)."""

    def take(self, who, now, pid=None, lease=1200, alive=lambda p: True):
        return self.gate.acquire(self.state, self.repo, "main", who, pid if pid is not None else made_up_pid(), "%s#%d" % (self.repo, self.n), now, lease, alive)

    def test_a_second_merger_is_told_who_holds_the_lock_and_when_to_retry(self):
        self.assertTrue(self.take("coder-a", 1000)[0])
        ok, lock, said = self.take("coder-b", 1100)
        self.assertFalse(ok)
        self.assertEqual(lock["holder"], "coder-a")
        self.assertIn("coder-a holds the merge lock on %s main since" % self.repo, said)
        self.assertIn("retry in about", said)

    def test_a_lock_whose_lease_ran_out_is_recovered(self):
        self.take("coder-a", 1000)
        ok, lock, said = self.take("coder-b", 1000 + 1201)
        self.assertTrue(ok)
        self.assertIn("recovered a stale lock of coder-a", said)
        self.assertEqual(self.gate.read_lock(self.state, self.repo, "main")["holder"], "coder-b")

    def test_a_lock_whose_holder_process_is_gone_is_recovered_after_the_grace(self):
        self.take("coder-a", 1000, pid=made_up_pid())
        self.assertFalse(self.take("coder-b", 1000 + 60, alive=lambda p: False)[0], "inside the grace the merge of the holder may still follow")
        ok, _, said = self.take("coder-b", 1000 + self.gate.HOLDER_GRACE + 5, alive=lambda p: False)
        self.assertTrue(ok)
        self.assertIn("its holder is gone", said)

    def test_a_lock_whose_holder_process_is_alive_is_not_recovered_past_the_grace(self):
        self.take("coder-a", 1000, pid=made_up_pid())
        ok, lock, said = self.take("coder-b", 1000 + self.gate.HOLDER_GRACE + 300, alive=lambda p: True)
        self.assertFalse(ok)
        self.assertEqual(lock["holder"], "coder-a")

    def test_only_the_holder_releases_and_the_same_holder_may_take_it_again(self):
        self.take("coder-a", 1000)
        self.assertFalse(self.gate.release(self.state, self.repo, "main", "coder-b"))
        self.assertTrue(self.take("coder-a", 1010)[0])
        self.assertTrue(self.gate.release(self.state, self.repo, "main", "coder-a"))
        self.assertIsNone(self.gate.read_lock(self.state, self.repo, "main"))

    def test_the_gate_pass_of_a_second_merger_is_blocked_by_the_lock_of_the_first(self):
        self.assertTrue(self.run_pass("coder-a")[0])
        ok, lines = self.run_pass("coder-b")
        self.assertFalse(ok)
        self.assertIn("coder-a holds the merge lock", lines[-1])


class TestMergeGateCheck(MergeGateBase):
    """What the shim asks before a merge (clause 5, 6): a pass for the exact head and tip, the lock held by the caller; two ways around."""

    def test_no_pass_is_a_refusal_in_one_line_naming_the_command(self):
        allowed, why, head = self.check()
        self.assertEqual((allowed, head), (False, None))
        self.assertNotIn("\n", why)
        self.assertIn("merge-gate acme-org/widget-service#12 --pass", why)

    def test_a_pass_for_this_head_and_tip_with_the_lock_held_by_the_caller_is_allowed_and_bound_to_the_head(self):
        self.assertTrue(self.run_pass()[0])
        allowed, why, head = self.check()
        self.assertEqual((allowed, head), (True, MG_HEAD))
        self.assertTrue(why.startswith(self.gate.GATE_PASSED))

    def test_a_pass_for_an_older_tip_or_head_is_refused(self):
        self.assertTrue(self.run_pass()[0])
        self.moved()
        self.assertIn("gate pass is stale", self.check()[1])
        self.fake.tip = MG_TIP
        self.assertTrue(self.check()[0])
        self.fake.head = "b" * 40
        self.assertFalse(self.check()[0])

    def test_the_lock_must_be_held_by_the_caller(self):
        self.assertTrue(self.run_pass("coder-a")[0])
        allowed, why, _ = self.check(caller="coder-b")
        self.assertFalse(allowed)
        self.assertIn("coder-a holds the merge lock", why)
        self.gate.release(self.state, self.repo, "main", "coder-a")
        self.assertIn("nobody holds the merge lock", self.check(caller="coder-a")[1])

    def test_the_owners_own_terminal_and_a_logged_waiver_are_the_two_ways_around(self):
        self.assertEqual(self.check(person=True)[:3:2], (True, MG_HEAD))
        allowed, why, head = self.check(waived=True)
        self.assertEqual((allowed, head), (True, MG_HEAD))
        self.assertIn("waiver", why)

    def test_a_red_branch_refuses_a_merge_even_with_a_pass_unless_a_waiver_names_it(self):
        self.assertTrue(self.run_pass()[0])
        self.fake.branch_runs[0]["conclusion"] = "failure"
        allowed, why, _ = self.check()
        self.assertFalse(allowed)
        self.assertIn("latest completed run on main is red", why)
        self.assertTrue(self.check(waived=True)[0], "the merge the waiver names goes in")

    def test_an_unreadable_pull_request_fails_closed_in_one_line(self):
        self.fake.broken = {"pr view"}
        allowed, why, _ = self.check()
        self.assertFalse(allowed)
        self.assertEqual(why.count("\n"), 0)

    def test_the_integration_branch_is_allowed_and_a_gated_one_is_not_without_a_pass(self):
        self.fake.base = "integration"
        self.assertTrue(self.check()[0])
        self.fake.base = "main"
        self.assertFalse(self.check()[0])


class TestMergeGatePassAndMerge(MergeGateBase):
    """`merge-gate --pass --merge` (the function `pass_and_merge`): the pass, the re-read and the merge in one process; a mismatch merges nothing."""

    def run_pm(self, gate=None, who="coder-a", after_pass=None, **more):
        gate = gate or self.gate
        real = gate.gate_pass

        def passing(*a, **k):
            got = real(*a, **k)
            if after_pass is not None:
                after_pass()
            return got
        gate.gate_pass = passing
        try:
            return gate.pass_and_merge(self.reading, self.fake, self.conf, self.state, self.repo, self.n, who, made_up_pid(), self.fake.clock, self.fake.sleep,
                                       alive=lambda pid: True, **more)
        finally:
            gate.gate_pass = real

    def locked(self):
        return self.gate.read_lock(self.state, self.repo, "main")

    def move_head(self):
        self.fake.head = "c" * 40
        self.fake.runs = [self.fake.make_run(1, "ci", 10, "completed", "success", MG_TIP, self.fake.now)]

    def scenario_clean(self, gate):
        code, lines, audit = self.run_pm(gate)
        self.assertEqual(code, 0, lines)
        self.assertEqual(self.fake.merges, [["pr", "merge", str(self.n), "-R", self.repo, "--squash", "--match-head-commit", MG_HEAD]])
        self.assertIsNone(self.locked())
        self.assertEqual(audit["outcome"], "merged")
        self.assertEqual(set(audit["reread"]), {"head", "labels", "gates", "branch", "reviews"})
        self.assertEqual(self.fake.merge_own, [False], "the merge call carries no own-call marker")

    def scenario_head_moved(self, gate):
        code, lines, audit = self.run_pm(gate, after_pass=self.move_head)
        self.assertEqual((code, self.fake.merges, self.locked()), (1, [], None))
        self.assertIn("the head moved", lines[-1])

    def scenario_label_added(self, gate):
        code, lines, audit = self.run_pm(gate, after_pass=lambda: self.fake.labels.append("needs-docs"))
        self.assertEqual((code, self.fake.merges, self.locked()), (1, [], None))
        self.assertIn("a label appeared", lines[-1])

    def scenario_blocking_review(self, gate):
        self.fake.blocking_review = True
        code, lines, audit = self.run_pm(gate)
        self.assertEqual((code, self.fake.merges, self.locked()), (10, [], None))
        self.assertIn("reviewer-x", lines[-1])

    def scenario_marker_off(self, gate):
        self.run_pm(gate)
        self.assertEqual(self.fake.merge_own, [False])

    def scenario_lock_kept(self, gate):
        self.run_pm(gate, after_pass=lambda: self.fake.labels.append("needs-docs"))
        self.assertIsNone(self.locked())

    def test_a_clean_pass_and_merge(self):
        self.scenario_clean(self.gate)

    def test_the_head_moved_after_the_pass(self):
        self.scenario_head_moved(self.gate)

    def test_a_label_added_after_the_pass(self):
        self.scenario_label_added(self.gate)

    def test_a_gate_no_longer_ready_after_the_pass(self):
        def break_ci():
            self.fake.runs = [self.fake.make_run(3, "ci", 10, "completed", "failure", MG_TIP, self.fake.now)]
        code, lines, audit = self.run_pm(after_pass=break_ci)
        self.assertEqual((code, self.fake.merges, self.locked()), (1, [], None))
        self.assertIn("a gate is no longer ready", lines[-1])

    def test_the_branch_moved_after_the_pass(self):
        code, lines, audit = self.run_pm(after_pass=self.moved)
        self.assertEqual((code, self.fake.merges, self.locked()), (1, [], None))
        self.assertTrue("moved after the pass" in lines[-1] or "a gate is no longer ready" in lines[-1], lines[-1])

    def test_a_blocking_review_is_refused_by_name_before_the_merge_and_the_lock_is_released(self):
        self.scenario_blocking_review(self.gate)

    def test_the_review_rule_equals_the_shims(self):
        import importlib.machinery, importlib.util
        loader = importlib.machinery.SourceFileLoader("gh_shim_parity", str(SHIM))
        shim = importlib.util.module_from_spec(importlib.util.spec_from_loader("gh_shim_parity", loader))
        loader.exec_module(shim)
        def review(who, state, oid): return {"author": {"login": who}, "state": state, "commit": {"oid": oid}}
        for reviews in ([review("a", "CHANGES_REQUESTED", "h1")], [review("a", "CHANGES_REQUESTED", "h0")], [review("a", "CHANGES_REQUESTED", "h1"), review("a", "APPROVED", "h1")],
                        [review("a", "CHANGES_REQUESTED", "h0"), review("b", "DISMISSED", "h1")], [review("a", "CHANGES_REQUESTED", "")], None, [5]):
            for head in ("h1", ""):
                for decision in ("", "CHANGES_REQUESTED"):
                    self.assertEqual(self.gate.review_blockers(reviews, head, decision), shim.review_blockers(reviews, head, decision))

    def test_a_held_pull_request_keeps_the_two_step_form(self):
        self.fake.labels.append("merge-captain")
        code, lines, audit = self.run_pm()
        self.assertEqual((code, self.fake.merges, self.locked()), (1, [], None))
        self.assertIn("two-step", lines[-1])

    def test_a_failed_pass_merges_nothing(self):
        self.fake.rerun_result = "failure"
        self.moved()
        code, lines, audit = self.run_pm()
        self.assertEqual((code, self.fake.merges), (1, []))

    MUTANTS = (("merges without re-reading the head", 'head == pass_head and head == before["head"]', "True", "scenario_head_moved"),
               ("keeps the lock after a mismatch", "if problem:\n        if locked:", "if problem:\n        if False:", "scenario_lock_kept"),
               ("bypasses the shim", 'MERGE_FLAGS = ("--squash",)', 'MERGE_FLAGS = ("--squash", "--admin")', "scenario_clean"),
               ("skips its own review read", "if blockers:\n        if locked:", "if False:\n        if locked:", "scenario_blocking_review"),
               ("puts the own-call marker back on the merge", '["--match-head-commit", head], own=False)', '["--match-head-commit", head], own=True)', "scenario_marker_off"),
               ("ignores a new label", "not added and not is_held", "True or not is_held", "scenario_label_added"))

    def mutant(self, old, new):
        source = (BIN / "merge_gate.py").read_text()
        self.assertEqual(source.count(old), 1, old)
        module = types.ModuleType("merge_gate_mutant")
        exec(compile(source.replace(old, new), "merge_gate_mutant.py", "exec"), module.__dict__)
        return module

    def test_each_mutant_fails_its_scenario(self):
        for label, old, new, name in self.MUTANTS:
            with self.subTest(mutant=label):
                self.setUp()
                with self.assertRaises(AssertionError):
                    getattr(self, name)(self.mutant(old, new))

    def test_the_real_module_passes_every_mutant_scenario(self):
        for _, _, _, name in self.MUTANTS:
            with self.subTest(scenario=name):
                self.setUp()
                getattr(self, name)(self.gate)


class TestMergeGateMutants(MergeGateBase):
    """Each rule is tested against a copy of the module with that rule removed: the test that guards it must fail (clause 8)."""

    def mutant(self, old, new):
        source = (BIN / "merge_gate.py").read_text()
        self.assertEqual(source.count(old), 1, "the mutation target must be in the module exactly once: " + old)
        module = types.ModuleType("merge_gate_mutant")
        exec(compile(source.replace(old, new), "merge_gate_mutant.py", "exec"), module.__dict__)
        return module

    def scenario_moved_branch_needs_a_rerun(self, gate):
        self.moved()
        allowed, reason, need = gate.decide(gate.read_facts(self.reading, self.fake, self.repo, self.n, self.conf))
        self.assertEqual((allowed, need), (False, "rerun"))

    def scenario_no_lock_no_merge(self, gate):
        self.assertTrue(self.run_pass("coder-a", gate=gate)[0])
        self.assertFalse(self.check(caller="coder-b", gate=gate)[0])

    def scenario_stale_pass_is_refused(self, gate):
        self.assertTrue(self.run_pass(gate=gate)[0])
        self.moved()
        self.assertFalse(self.check(gate=gate)[0])

    def scenario_the_branch_moving_under_the_lock_blocks_the_pass(self, gate):
        real = gate.acquire

        def acquire_then_move(*a, **k):
            got = real(*a, **k)
            self.fake.tip = MG_NEWTIP
            return got
        gate.acquire = acquire_then_move
        self.assertFalse(self.run_pass(gate=gate)[0])

    def scenario_a_live_holder_is_not_recovered(self, gate):
        gate.acquire(self.state, self.repo, "main", "coder-a", made_up_pid(), "x#1", 1000, 1200, lambda p: True)
        ok = gate.acquire(self.state, self.repo, "main", "coder-b", made_up_pid(), "x#2", 1000 + gate.HOLDER_GRACE + 300, 1200, lambda p: True)[0]
        self.assertFalse(ok)

    CASES = (("skip the base comparison", 'if facts["run_base"] != facts["tip"]:', "if False:", "scenario_moved_branch_needs_a_rerun"),
             ("skip the lock", 'if lock is None or stale or lock.get("holder") != caller:', "if False:", "scenario_no_lock_no_merge"),
             ("accept a stale gate pass", 'if got.get("head") != facts["head"] or got.get("branch") != facts["branch"] or got.get("tip") != facts["tip"]:',
              "if False:", "scenario_stale_pass_is_refused"),
             ("recover a lock whose holder is alive", "and now - since > HOLDER_GRACE and not alive(pid)", "and now - since > HOLDER_GRACE", "scenario_a_live_holder_is_not_recovered"),
             ("skip the re-read under the lock", 'if tip != facts["tip"] or head != facts["head"] or tip != facts["run_base"]:', "if False:",
              "scenario_the_branch_moving_under_the_lock_blocks_the_pass"))

    def test_the_unmutated_module_passes_every_scenario(self):
        for _, _, _, name in self.CASES:
            with self.subTest(scenario=name):
                self.setUp()
                getattr(self, name)(self.gate)

    def test_each_mutant_fails_its_scenario(self):
        for label, old, new, name in self.CASES:
            with self.subTest(mutant=label):
                self.setUp()
                with self.assertRaises(AssertionError):
                    getattr(self, name)(self.mutant(old, new))


class TestMergeGateInFlight(MergeGateBase):
    """Clause 8 of #1122: a CI run already in flight at the head is waited for, within the wait bound, and then judged."""
    NEWHEAD = "c" * 40

    def inflight(self, result="success", after=120):
        run = self.fake.make_run(2, "ci", 10, "in_progress", None, MG_TIP, self.fake.now)
        run["_due"] = self.fake.now + after
        self.fake.rerun_result = result
        if result is not None:
            self.fake.due.append(run)
        self.fake.runs = [run]

    def mutant(self, old, new):
        source = (BIN / "merge_gate.py").read_text()
        self.assertEqual(source.count(old), 1, old)
        module = types.ModuleType("merge_gate_mutant")
        exec(compile(source.replace(old, new), "merge_gate_mutant.py", "exec"), module.__dict__)
        return module

    def pass_moving(self, gate, at=60, **more):
        """A pass whose sleep moves the head once `at` seconds went by (a coder pushed again)."""
        def sleep(seconds):
            self.fake.sleep(seconds)
            if self.fake.now >= self.fake.start_now + at and self.fake.head != self.NEWHEAD:
                self.fake.head = self.NEWHEAD
                for r in self.fake.runs:
                    r["head_sha"] = self.NEWHEAD
        self.fake.start_now = self.fake.now
        return gate.gate_pass(self.reading, self.fake, self.conf, self.state, self.repo, self.n, "coder-a", made_up_pid(), self.fake.clock, sleep,
                              alive=lambda pid: True, **more)

    def scenario_green(self, gate):
        self.inflight("success")
        ok, lines = self.run_pass(gate=gate)
        self.assertTrue(ok, lines)
        self.assertNotIn("still running", " ".join(lines))
        self.assertEqual(self.fake.writes, [], "the run in flight is waited for, not re-run")

    def scenario_red(self, gate):
        self.inflight("failure")
        ok, lines = self.run_pass(gate=gate)
        self.assertFalse(ok)
        self.assertIn("unit-tests", lines[-1])
        self.assertNotIn("still running", lines[-1])
        self.assertIsNone(gate.read_pass(self.state, self.repo, self.n))

    def scenario_head_moved(self, gate):
        self.inflight("success", after=600)
        ok, lines = self.pass_moving(gate)
        self.assertFalse(ok, lines)
        self.assertIn(MG_HEAD, lines[-1])
        self.assertIn(self.NEWHEAD, lines[-1])
        self.assertIsNone(gate.read_pass(self.state, self.repo, self.n))

    def test_green_continues_the_pass(self):
        self.scenario_green(self.gate)

    def test_red_is_refused_with_the_failing_checks(self):
        self.fake.runs = []
        self.fake.jobs[2] = [{"name": "unit-tests", "conclusion": "failure"}]
        self.scenario_red(self.gate)

    def test_a_head_moved_during_the_wait_names_both_heads(self):
        self.scenario_head_moved(self.gate)

    def test_a_wait_beyond_the_bound_names_the_run(self):
        self.inflight(None)
        ok, lines = self.run_pass(wait_seconds=300)
        self.assertFalse(ok)
        self.assertIn("run 2", lines[-1])
        self.assertIn("within 5 minutes", lines[-1])
        self.assertIsNone(self.gate.read_lock(self.state, self.repo, "main"))

    def test_the_default_bound_is_the_configured_wait(self):
        self.inflight(None)
        before = self.fake.now
        ok, lines = self.run_pass()
        self.assertFalse(ok)
        self.assertIn("within 45 minutes", lines[-1])
        self.assertGreaterEqual(self.fake.now - before, 45 * 60)

    def test_the_mutant_that_fails_at_once_fails_the_green_scenario(self):
        gate = self.mutant('and facts["pr_result"] == "pending"):', 'and False):')
        with self.assertRaises(AssertionError):
            self.scenario_green(gate)

    def test_the_mutant_that_ignores_a_moved_head_fails_the_head_scenario(self):
        gate = self.mutant('if not latest["problems"] and latest["head"] and latest["head"] != seed:', "if False:")
        with self.assertRaises(AssertionError):
            self.scenario_head_moved(gate)

    def test_the_real_module_passes_every_scenario(self):
        for name in ("scenario_green", "scenario_red", "scenario_head_moved"):
            self.setUp()
            if name == "scenario_red":
                self.fake.jobs[2] = [{"name": "unit-tests", "conclusion": "failure"}]
            getattr(self, name)(self.gate)


class TestGhShimMergeGate(Base):
    """The shim asks `merge-gate --check` before `gh pr merge` into a repository listed under `merge_gate.repos`; it fails closed there and nowhere else."""

    def setUp(self):
        super().setUp()
        self.bin = self.home / "realbin"
        self.bin.mkdir()
        self.log = self.home / "gh-log.json"
        fake = self.bin / "gh"
        fake.write_text("#!/usr/bin/env python3\nimport json,os,sys\n"
                        "if sys.argv[1:3] == ['repo', 'view']:\n    print(os.environ.get('FAKE_REPO') or ''); sys.exit(0)\n"
                        "if sys.argv[1:3] == ['pr', 'view']:\n    print('{\"reviews\": [], \"headRefOid\": \"' + 'a'*40 + '\"}'); sys.exit(0)\n"
                        "json.dump({'argv': sys.argv[1:]}, open(%r,'w'))\nsys.exit(0)\n" % str(self.log))
        fake.chmod(0o755)
        self.calls = self.home / "mg-calls.log"
        self.sb = self.home / "fakesb"
        self.ctl = self.home / "sb-control"   # what the fake switchboard is told to do goes in FILES: the shim runs it in a fixed environment, so a variable would never reach it
        self.ctl.mkdir()
        self.sb.write_text("#!/bin/sh\n"
                           "for n in FAKE_MG_JSON FAKE_MG_EXIT FAKE_MG_SLEEP FAKE_WHOAMI_JSON_FAIL; do [ -f %r/$n ] && eval \"$n=\\$(cat %r/$n)\"; done\n"
                           "echo \"$1|$2|$3|pyp=$PYTHONPATH|pyh=$PYTHONHOME|ldp=$LD_LIBRARY_PATH|dyl=$DYLD_LIBRARY_PATH|xdg=$XDG_STATE_HOME|fsb=$FLEET_SWITCHBOARD_STATE|mad=$MADE_UP_VARIABLE|path=$PATH|home=$HOME\" >> %r\n"
                           "if [ \"$1\" = whoami ] && [ \"$2\" = --json ] && [ -n \"$FAKE_WHOAMI_JSON_FAIL\" ]; then exit 2; fi\n"
                           "if [ \"$1\" = whoami ] && [ -z \"$2\" ]; then echo worker; exit 0; fi\n"
                           "if [ \"$1\" = whoami ]; then\n  echo '{\"name\": \"worker\", \"repo\": \"acme/app\"}'; exit 0; fi\n"
                           "if [ \"$1\" = gates-check ]; then echo '{\"verdict\": \"allow\", \"mode\": \"shadow\"}'; exit 0; fi\n"
                           "if [ \"$1\" = review ]; then exit 0; fi\n"
                           "if [ \"$1\" = land-gate ]; then exit 0; fi\n"
                           "if [ \"$1\" = merge-gate ]; then\n  echo \"$@ own=$FLEET_SWITCHBOARD_OWN_GH\" >> %r\n"
                           "  echo \"state=$XDG_STATE_HOME cfg=$XDG_CONFIG_HOME fsb=$FLEET_SWITCHBOARD_STATE bin=$FLEET_SWITCHBOARD_BIN home=$HOME\" >> %r\n"
                           "  [ -n \"$FAKE_MG_SLEEP\" ] && sleep $FAKE_MG_SLEEP\n  [ \"$3\" = --release ] && exit 0\n"
                           "  echo \"$FAKE_MG_JSON\"; exit ${FAKE_MG_EXIT:-0}\nfi\nexit 2\n" % (str(self.ctl), str(self.ctl), str(self.calls) + ".all", str(self.calls), str(self.calls) + ".env"))
        self.sb.chmod(0o755)
        subprocess.run([str(self.sb), "whoami"], capture_output=True, timeout=60)
        (self.home / ".config" / "fleet-switchboard").mkdir(parents=True)
        (self.home / ".config" / "fleet-switchboard" / "config.json").write_text(json.dumps({"merge_gate": {"repos": {"acme/app": {}}}, "plan_gates": {"repos": {"acme/app": {"mode": "shadow"}}}}))
        self.state = self.home / "state"
        self.state.mkdir()

    def test_approving_a_deployment_gate_runs_the_real_gh_unchanged(self):
        """#1706 regression: a POST to actions/runs/N/pending_deployments (its 'comment' field is no comment body; 'environment_ids[]' is a valid key) runs the real gh unchanged; a comment endpoint is still signed."""
        ep = "repos/acme/app/actions/runs/123/pending_deployments"
        argv = ["api", "-X", "POST", ep, "-F", "environment_ids[]=456", "-f", "state=approved", "-f", "comment=approve"]
        done, log = self.run_shim(*argv)
        self.assertEqual((done.returncode, log and log["argv"]), (0, argv), done.stderr)
        done, log = self.run_shim("api", "-X", "POST", ep, "--input", "-")
        self.assertEqual((done.returncode, log and log["argv"]), (0, ["api", "-X", "POST", ep, "--input", "-"]), done.stderr)
        control = ["api", "-X", "POST", "repos/acme/app/issues/5/comments", "-f", "body=hello"]
        done, log = self.run_shim(*control)
        self.assertNotEqual(log and log["argv"], control)

    HEAD = "a" * 40

    shim_file = None   # where the shim claims to live (its sibling files are looked for there)
    shim_path = None   # a mutated copy of the shim a test runs instead (the shim's own directory stays first on PATH)

    def run_shim(self, *args, env=None, binary=True, linked=False):
        environ = {"PATH": "%s:%s:%s" % (SHIM.parent, self.bin, SAFE_PATH), "HOME": str(self.home), "FLEET_SWITCHBOARD_STATE": str(self.state),
                   "FLEET_SHIM_LOOKUP_SECONDS": SHIM_LOOKUP_SECONDS, "FLEET_SHIM_GATE_SECONDS": SHIM_LOOKUP_SECONDS, "FAKE_REPO": "acme/app"}
        if binary:
            environ["FLEET_SWITCHBOARD_BIN"] = str(self.sb)
        environ.update(env or {})
        for name in ("FAKE_MG_JSON", "FAKE_MG_EXIT", "FAKE_MG_SLEEP", "FAKE_WHOAMI_JSON_FAIL"):
            if name in environ:
                (self.ctl / name).write_text(environ[name])
            elif (self.ctl / name).exists():
                (self.ctl / name).unlink()
        if self.log.exists():
            self.log.unlink()
        runner = ("import importlib.util, importlib.machinery, sys\nloader = importlib.machinery.SourceFileLoader('gh', %r)\nspec = importlib.util.spec_from_loader('gh', loader)\n"
                  "m = importlib.util.module_from_spec(spec)\nloader.exec_module(m)\nm.__file__ = %r\nm.MG_HOME = %r\nm.MG_BINARY = %r\nsys.exit(m.main(sys.argv[1:]))\n"
                  % (str(self.shim_path or SHIM), str(self.shim_file or SHIM), str(self.home), str(self.sb) if binary and not linked else None))   # the gate's home and program are module attributes, never environment
        done = importlib.import_module("support.rebind").run_in_process(runner, args, environ)
        return done, (json.loads(self.log.read_text()) if self.log.exists() else None)

    def merge_calls(self):
        return self.calls.read_text().splitlines() if self.calls.exists() else []

    MERGE = ("pr", "merge", "12", "-R", "acme/app", "--squash")

    def allowed(self, locked=True):
        return {"FAKE_MG_JSON": json.dumps({"allowed": True, "reason": "x", "head": self.HEAD, "locked": locked})}

    def lone_shim(self, mutate=None):
        """The REAL shim copied to a scratch directory WITHOUT review_rule.py beside it."""
        lone = self.home / "lone"
        lone.mkdir(exist_ok=True)
        text = SHIM.read_text()
        if mutate:
            self.assertIn(mutate[0], text)
            text = text.replace(*mutate)
        (lone / "gh").write_text(text)
        (lone / "gh_body.py").write_text((SHIM.parent / "gh_body.py").read_text())   # #2219: a write the shim cannot load gh_body.py for is refused (exit 1) before the review check; the real shim ships with it
        self.assertFalse((lone / "review_rule.py").exists())
        self.shim_path = self.shim_file = lone / "gh"

    def test_a_shim_without_its_review_rule_file_refuses_the_merge(self):
        self.lone_shim()
        done, seen = self.run_shim(*self.MERGE)
        self.assertEqual((done.returncode, seen), (10, None))
        self.assertEqual(done.stderr.strip(), "gh: review rule unreadable: review_rule.py: missing: merge refused")
        done, seen = self.run_shim(*self.MERGE, "--over-review", "a reason that is long enough")
        self.assertEqual((done.returncode, seen), (10, None))

    def test_the_mutant_that_swallows_the_rule_load_failure_is_caught(self):
        self.lone_shim(("raise ReviewRuleUnreadable(path, \"missing\")", "raise RuntimeError(path)"))
        done, seen = self.run_shim(*self.MERGE)
        self.assertNotEqual((done.returncode, done.stderr.strip()), (10, "gh: review rule unreadable: review_rule.py: missing: merge refused"))   # the test above fails on it

    CHANGES_GH = ("#!/usr/bin/env python3\nimport json,os,sys\n"
                  "a = sys.argv[1:]\n"
                  "if a[:2] == ['repo', 'view']:\n    print(os.environ.get('FAKE_REPO') or ''); sys.exit(0)\n"
                  "if a[:2] == ['pr', 'view']:\n"
                  "    if os.environ.get('FAKE_VIEW_FAIL') == 'all' or (os.environ.get('FAKE_VIEW_FAIL') == 'reviews' and 'reviews,headRefOid,reviewDecision' in a):\n        sys.exit(1)\n"
                  "    if 'url' in a:\n        print('https://github.com/acme/app/pull/12'); sys.exit(0)\n"
                  "    print(json.dumps({'reviews': [{'state': 'CHANGES_REQUESTED', 'author': {'login': 'rev'}, 'commit': {'oid': 'a'*40}, 'submittedAt': '2026-01-01T00:00:00Z'}], 'headRefOid': 'a'*40, 'reviewDecision': 'CHANGES_REQUESTED'})); sys.exit(0)\n"
                  "json.dump({'argv': a}, open(%r,'w'))\nsys.exit(0)\n")

    BAD_RULES = [   # (kind, rule file text or None for missing, the cause the refusal line names)
        ("missing", None, "missing"),
        ("syntax error", "def review_blockers(:\n", "syntax error"),
        ("ImportError", "import no_such_module_xyz\n", "import error"),
        ("no function", "X = 1\n", "no function review_blockers"),
        ("raises", "def review_blockers(r, h='', d=''):\n    raise ValueError('boom')\n", "raised in review_blockers (ValueError)"),
        ("returns None", "def review_blockers(r, h='', d=''):\n    return None\n", "wrong return type from review_blockers"),
        ("returns 5", "def review_blockers(r, h='', d=''):\n    return 5\n", "wrong return type from review_blockers"),
        ("returns ''", "def review_blockers(r, h='', d=''):\n    return ''\n", "wrong return type from review_blockers"),
        ("list of non-str", "def review_blockers(r, h='', d=''):\n    return [1, None]\n", "wrong return type from review_blockers"),
        ("sys.exit(0) at import", "import sys\nsys.exit(0)\n", "exit at import"),
        ("BaseException subclass", "class Odd(BaseException):\n    pass\ndef review_blockers(r, h='', d=''):\n    raise Odd()\n", "raised in review_blockers (Odd)"),
        ("SystemExit in the call", "def review_blockers(r, h='', d=''):\n    raise SystemExit(0)\n", "exit in review_blockers"),
        ("BaseException at import", "class Odd(BaseException):\n    pass\nraise Odd()\n", "load error (Odd)"),
    ]

    def bad_rule_shim(self, rule, mutate=()):
        (self.home / "lone" / "review_rule.py").unlink(missing_ok=True)
        self.lone_shim()
        text = (self.home / "lone" / "gh").read_text()
        for old, new in mutate:
            self.assertIn(old, text)
            text = text.replace(old, new)
        (self.home / "lone" / "gh").write_text(text)
        if rule is not None:
            (self.home / "lone" / "review_rule.py").write_text(rule)
        fake = self.bin / "gh"
        fake.write_text(self.CHANGES_GH % str(self.log))
        fake.chmod(0o755)

    def bad_rule_rows(self, mutate=()):
        """[(kind, why)] of the rows that do NOT end in exit 10 + the cause line + no merge run."""
        failed = []
        for kind, rule, cause in self.BAD_RULES:
            self.bad_rule_shim(rule, mutate)
            done, seen = self.run_shim(*self.MERGE, env=self.allowed())
            want = "gh: review rule unreadable: review_rule.py: %s: merge refused" % cause
            if (done.returncode, seen) != (10, None) or want not in done.stderr.splitlines():
                failed.append((kind, done.returncode, done.stderr.strip()[-200:]))
                if mutate:
                    break   # a mutant is seen by its first failing row
        return failed

    def test_every_bad_review_rule_refuses_the_merge_with_its_own_cause_line(self):
        self.assertEqual(self.bad_rule_rows(), [])

    def test_the_bad_rule_mutants_each_fail_a_row(self):
        guard = 'raise ReviewRuleUnreadable(path, "raised in review_blockers (%s)" % type(err).__name__)'
        for name, mutate in (
                ("the call outside the guard", [(guard, 'raise RuntimeError("x")')]),
                ("SystemExit uncaught", [('except SystemExit:\n            raise ReviewRuleUnreadable(path, "exit at import")', "except ZeroDivisionError:\n            raise ReviewRuleUnreadable(path, \"exit at import\")"),
                                         ("        except BaseException as err:\n            raise ReviewRuleUnreadable(path, \"load", "        except Exception as err:\n            raise ReviewRuleUnreadable(path, \"load")]),
                ("the load after the first skip", [("        review_rule_load()   # FIRST", "        pass   # FIRST")])):
            if name == "the load after the first skip":
                self.bad_rule_shim(None, mutate)
                done, seen = self.run_shim("pr", "merge", "12", "-R", "acme/app", "--bogus", env=dict(self.allowed(), FAKE_VIEW_FAIL="reviews"))
                self.assertNotIn("review rule unreadable: review_rule.py: missing", done.stderr, name)
            else:
                self.assertNotEqual(self.bad_rule_rows(mutate), [], name)

    def test_a_missing_rule_refuses_a_merge_whatever_else_goes_wrong_first(self):
        for label, args, fail in (("unparsed shape", ("pr", "merge", "12", "-R", "acme/app", "--bogus"), None),
                                  ("unresolved PR", ("pr", "merge"), "all"),
                                  ("failed reviews read", self.MERGE, "reviews")):
            self.bad_rule_shim(None)
            env = dict(self.allowed(), FAKE_REPO="")
            if fail:
                env["FAKE_VIEW_FAIL"] = fail
            done, seen = self.run_shim(*args, env=env)
            self.assertEqual((done.returncode, seen), (10, None), label)
            self.assertIn("gh: review rule unreadable: review_rule.py: missing: merge refused", done.stderr.splitlines(), label)

    def test_a_non_merge_gh_call_does_not_load_the_review_rule(self):
        self.bad_rule_shim(None)
        for args in (("pr", "view", "12"), ("pr", "list"), ("issue", "list")):
            done, seen = self.run_shim(*args)
            self.assertEqual(done.returncode, 0, args)
            self.assertNotIn("review rule unreadable", done.stderr)

    def test_the_own_gh_marker_does_not_skip_the_review_check(self):
        """#1216: FLEET_SWITCHBOARD_OWN_GH=1 means nothing to the shim: review_probe still runs, so a bad rule still refuses."""
        self.bad_rule_shim(None)
        done, seen = self.run_shim(*self.MERGE, env=dict(self.allowed(), FLEET_SWITCHBOARD_OWN_GH="1"))
        self.assertEqual(done.returncode, 10)
        self.assertIsNone(seen)
        self.assertIn("review rule unreadable", done.stderr)

    def test_every_sibling_module_the_shim_loads_ships_beside_it(self):
        shipped = {p.name for p in SHIM.parent.iterdir() if p.suffix == ".py" or p.name in ("gh", "git")}
        loaded = set(re.findall(r'"(\w+\.py)"', SHIM.read_text())) & {p.name for p in SHIM.parent.glob("*.py")}
        self.assertIn("review_rule.py", loaded)
        self.assertTrue(loaded <= shipped)   # no installer copies files: the service uses the checkout's shims directory whole (docs/switchboard.md)

    def test_gates_name_an_unreadable_rule_file_instead_of_raising(self):
        with mock.patch.object(sb, "load_review_rule", side_effect=FileNotFoundError("x")), mock.patch.object(sb, "_review_pages", return_value=(True, [], "")):
            lines = sb.blocking_review_lines(None, None, 0, "a/b", 1, "a/b#1", "h")
        self.assertEqual(len(lines), 1)
        self.assertIn("review_rule.py is unreadable", lines[0])
    def test_the_marker_mutant_fails_the_real_shim_test(self):
        source = (BIN / "merge_gate.py").read_text()
        old = '["--match-head-commit", head], own=False)'
        self.assertEqual(source.count(old), 1)
        mutant = types.ModuleType("merge_gate_mutant")
        exec(compile(source.replace(old, '["--match-head-commit", head], own=True)'), "merge_gate_mutant.py", "exec"), mutant.__dict__)
        with self.assertRaises(AssertionError):
            self.test_pass_and_merge_through_the_real_shim_refuses_a_blocking_review(mutant)

    def test_pass_and_merge_through_the_real_shim_refuses_a_blocking_review(self, module=None):
        """The merge call of `--pass --merge` runs the REAL shim (review_probe) over a fake real gh that reports a CHANGES_REQUESTED review at the head."""
        gate, reading = module or sb.load_module("merge_gate"), sb.load_module("pr_reading")
        fake = self.bin / "gh"
        fake.write_text("#!/usr/bin/env python3\nimport json,os,sys\n"
                        "if sys.argv[1:3] == ['repo', 'view']:\n    print('acme/app'); sys.exit(0)\n"
                        "if sys.argv[1:3] == ['pr', 'view']:\n    print(json.dumps({'headRefOid': 'a'*40, 'reviewDecision': 'CHANGES_REQUESTED', 'reviews': "
                        "[{'author': {'login': 'rev-y'}, 'state': 'CHANGES_REQUESTED', 'commit': {'oid': 'a'*40}}]})); sys.exit(0)\n"
                        "open(%r, 'a').write('REAL MERGE RAN\\n')\nsys.exit(0)\n" % str(self.home / "real-merge-ran"))
        shim_gh = self.home / "shimbin" / "gh"
        shim_gh.parent.mkdir()
        shim_gh.symlink_to(SHIM)
        (self.ctl / "FAKE_MG_JSON").write_text(self.allowed()["FAKE_MG_JSON"])

        class Fake(FakeMergeGitHub):
            """Everything but the merge is the fake GitHub's; the merge runs the real shim as a subprocess, with or without the marker."""
            def __init__(inner, own_marker):
                super().__init__(number=12, repo="acme/app")
                inner.own_marker, inner.shim_result = own_marker, None
                inner.head = TestGhShimMergeGate.HEAD
                inner.blocking_review = False   # the fake's own review read is clean: only the shim can refuse here

            def __call__(inner, argv, own=True):
                if argv[:2] != ["pr", "merge"]:
                    return super().__call__(argv, own)
                environ = {"PATH": "%s:%s:%s" % (self.home / "shimbin", self.bin, SAFE_PATH), "HOME": str(self.home), "FLEET_SWITCHBOARD_STATE": str(self.state),
                           "FLEET_SWITCHBOARD_BIN": str(self.sb), "FLEET_REAL_GH": str(fake), "FLEET_SHIM_LOOKUP_SECONDS": SHIM_LOOKUP_SECONDS,
                           "FLEET_SHIM_GATE_SECONDS": SHIM_LOOKUP_SECONDS}
                # #1216: no marker. An own call (own=True) runs the real gh by its path, so the shim never sees it; the merge call (own=False) goes through the shim
                binary = str(fake) if own else str(shim_gh)
                done = subprocess.run([binary] + argv, capture_output=True, text=True, env=environ, timeout=60)
                inner.merges.append(list(argv))
                return done.returncode, done.stdout, done.stderr

        def run(own_marker, module):
            ran = self.home / "real-merge-ran"
            if ran.exists():
                ran.unlink()
            fk = Fake(own_marker)
            fk.number = 12
            state = self.home / ("pm-state-%s" % own_marker)
            state.mkdir(exist_ok=True)
            conf = module.settings({"merge_gate": {"repos": {}}})
            # the module's own review read is skipped here so the SHIM is the only reader (the module's read is proved in TestMergeGatePassAndMerge)
            with mock.patch.object(module, "review_blockers", lambda *a, **k: []):   # restored on exit: the module is the shared, cached one
                got = module.pass_and_merge(reading, fk, conf, state, "acme/app", 12, "coder-a", 4242, fk.clock, fk.sleep, alive=lambda pid: True)
            return got, ran.exists()

        (code, lines, audit), ran = run(False, gate)
        self.assertEqual(code, 10, lines)
        self.assertFalse(ran, "the real merge never ran")
        self.assertEqual(audit["outcome"], "refused: merge exit 10")
        self.assertIsNone(gate.read_lock(self.home / "pm-state-False", "acme/app", "main"), "the lock is released")

    def test_a_refusal_is_one_line_and_the_real_gh_does_not_run(self):
        done, seen = self.run_shim(*self.MERGE, env={"FAKE_MG_EXIT": "10", "FAKE_MG_JSON": json.dumps(
            {"allowed": False, "reason": "merge of acme/app#12 refused: no gate pass recorded; run `fleet-switchboard merge-gate acme/app#12 --pass` first"})})
        self.assertEqual((done.returncode, seen), (10, None))
        self.assertEqual(len(done.stderr.strip().splitlines()), 1)
        self.assertIn("no gate pass recorded", done.stderr)
        self.assertEqual(self.merge_calls(), ["merge-gate acme/app#12 --check --json own="])

    def test_an_allowed_merge_is_bound_to_the_checked_head_and_releases_the_lock_when_it_returns(self):
        done, seen = self.run_shim(*self.MERGE, env=self.allowed())
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(seen["argv"], list(self.MERGE) + ["--match-head-commit", self.HEAD])
        self.assertEqual(self.merge_calls()[-1], "merge-gate acme/app#12 --release own=")

    def test_an_allowed_merge_without_the_lock_releases_nothing(self):
        done, seen = self.run_shim(*self.MERGE, env=self.allowed(locked=False))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(self.merge_calls()), 1)

    def test_the_lock_is_released_even_when_the_merge_fails(self):
        (self.bin / "gh").write_text((self.bin / "gh").read_text().replace("sys.exit(0)\n", "sys.exit(0)\n", 1).rsplit("sys.exit(0)", 1)[0] + "sys.exit(9)\n")
        done, seen = self.run_shim(*self.MERGE, env=self.allowed())
        self.assertEqual(done.returncode, 9)
        self.assertEqual(self.merge_calls()[-1], "merge-gate acme/app#12 --release own=")

    def test_the_gate_fails_closed_without_a_switchboard_on_an_error_and_on_a_late_answer(self):
        done, seen = self.run_shim(*self.MERGE, binary=False)
        self.assertEqual((done.returncode, seen), (10, None))
        self.assertIn("cannot be asked", done.stderr)
        done, seen = self.run_shim(*self.MERGE, env={"FAKE_MG_EXIT": "1", "FAKE_MG_JSON": "{}"})
        self.assertEqual((done.returncode, seen), (10, None))
        self.assertIn("could not decide", done.stderr)
        done, seen = self.run_shim(*self.MERGE, env=dict(self.allowed(), FAKE_MG_SLEEP="1.2", FLEET_SHIM_MERGE_GATE_SECONDS="1"))
        self.assertEqual((done.returncode, seen), (10, None))
        self.assertIn("did not answer in time", done.stderr)

    def test_the_merge_gate_wait_variable_never_makes_a_merge_allowed_whatever_it_is_set_to(self):
        for value in ("0", "-5", "0.001", "nan", "garbage", "", "1e9", "inf"):
            with self.subTest(value=value, gate="refuses"):   # a gate that refuses refuses, however long or short the wait
                done, seen = self.run_shim(*self.MERGE, env={"FAKE_MG_EXIT": "10", "FAKE_MG_JSON": '{"allowed": false, "reason": "no gate pass"}', "FLEET_SHIM_MERGE_GATE_SECONDS": value})
                self.assertEqual((done.returncode, seen), (10, None))
        for value in ("0", "-5", "0.001", "nan"):
            with self.subTest(value=value, gate="slow"):   # a wait that clamps to the one-second floor expires before a slow gate answers: refused, the real gh never runs
                done, seen = self.run_shim(*self.MERGE, env=dict(self.allowed(), FAKE_MG_SLEEP="1.2", FLEET_SHIM_MERGE_GATE_SECONDS=value))
                self.assertEqual((done.returncode, seen), (10, None))
                self.assertIn("did not answer in time", done.stderr)

    def test_a_repository_that_is_not_listed_and_a_command_that_is_not_a_merge_are_not_asked(self):
        done, seen = self.run_shim("pr", "merge", "12", "-R", "acme/other", "--squash")
        self.assertEqual((done.returncode, self.merge_calls()), (0, []))
        done, seen = self.run_shim("pr", "ready", "12", "-R", "acme/app")
        self.assertEqual((done.returncode, self.merge_calls()), (0, []))

    def test_an_exit_zero_that_does_not_say_allowed_is_refused(self):
        for payload in ("{}", json.dumps({"allowed": False, "head": self.HEAD}), json.dumps({"allowed": "yes", "head": self.HEAD})):
            with self.subTest(payload=payload):
                done, seen = self.run_shim(*self.MERGE, env={"FAKE_MG_JSON": payload})
                self.assertEqual((done.returncode, seen), (10, None))
                self.assertIn("could not decide", done.stderr)

    def test_every_route_that_merges_is_asked_and_what_it_cannot_see_is_the_stated_limit(self):
        repo = "acme/app"
        refused = (("pr", "merge", "--", "12", "-R", repo), ("pr", "merge", "12", "-R", repo, "--no-such-flag"), ("pr", "merge", "12", "--admin", "-R", repo),
                   ("api", "-X", "PUT", "repos/%s/pulls/12/merge" % repo), ("api", "repos/%s/pulls/12/merge" % repo, "--method", "PUT", "-f", "merge_method=squash"),
                   ("api", "--method=PUT", "/repos/%s/pulls/12/merge" % repo), ("api", "repos/{owner}/{repo}/pulls/12/merge", "-X", "PUT"),
                   ("api", "repos/%s/pulls/$N/merge" % repo, "-X", "PUT"),
                   ("api", "graphql", "-f", "query=mutation{mergePullRequest(input:{pullRequestId:\"x\"}){clientMutationId}}"),
                   ("api", "graphql", "-f", "query=mutation{enablePullRequestAutoMerge(input:{pullRequestId:\"x\"}){clientMutationId}}"),
                   ("api", "graphql", "--input", "query.json"), ("api", "graphql", "-F", "query=@query.graphql"))
        for args in refused:
            with self.subTest(args=args):
                if self.calls.exists():
                    self.calls.unlink()
                done, seen = self.run_shim(*args, env={"FAKE_MG_EXIT": "10", "FAKE_MG_JSON": json.dumps({"allowed": False, "reason": "no gate pass recorded"})})
                self.assertEqual((done.returncode, seen), (10, None), done.stderr)
                self.assertTrue(done.stderr.strip().splitlines()[-1].startswith("gh: "), done.stderr)   # the refusal is the last line, in one line
        unlisted = (("pr", "merge", "--", "12", "-R", "acme/other"), ("api", "-X", "PUT", "repos/acme/other/pulls/12/merge"),
                    ("api", "repos/%s/pulls/12/merge" % repo), ("api", "repos/%s/pulls/12" % repo, "-X", "PATCH", "-f", "state=closed"),
                    ("api", "graphql", "-f", "query={viewer{login}}"), ("m", "12"))   # the last one is an alias the shim cannot see: the documented limit
        for args in unlisted:
            with self.subTest(args=args):
                done, seen = self.run_shim(*args, env={"FAKE_MG_EXIT": "10", "FAKE_MG_JSON": "{}"})
                self.assertEqual(done.returncode, 0, args)
                self.assertIsNotNone(seen)

    BASE_PATH = "repos/acme/app/pulls/12/merge"

    @classmethod
    def api_spellings(cls):
        """The matrix, GENERATED from the base path: each way a path can be written that GitHub reads as the same call."""
        base, out = cls.BASE_PATH, {"base": cls.BASE_PATH}
        out.update({"query": base + "?x=1", "empty query": base + "?", "fragment": base + "#a", "both": base + "/?a=b#c", "trailing slash": base + "/",
                    "leading slash": "/" + base, "leading double slash": "//" + base, "upper case": base.upper(), "mixed case": "Repos/Acme/App/Pulls/12/Merge",
                    "url form": "https://api.github.com/" + base, "owner placeholder": "repos/:owner/:repo/pulls/12/merge",
                    "brace placeholder": "repos/{owner}/{repo}/pulls/12/merge", "variable": "repos/acme/app/pulls/$N/merge", "encoded number": "repos/acme/app/pulls/%7Bn%7D/merge",
                    "pull as a name": "repos/acme/app/pulls/head/merge", "extra segment": base + "/extra"})
        for i in range(len(base)):
            if base[i] not in "/":   # percent-encode each character in turn
                out["encoded %d" % i] = base[:i] + "%%%02x" % ord(base[i]) + base[i + 1:]
        for i in range(len(base)):
            if base[i] == "/":
                out["double slash %d" % i] = base[:i] + "//" + base[i + 1:]
        out["double encoded"] = base.replace("/", "%252f")
        out.update({"nul": base + "%00", "space": base + "%20", "semicolon": base + ";x", "backslashes": base.replace("/", "\\"), "encoded backslashes": base.replace("/", "%5c"),
                    "tab": base + "%09", "suffix": base + "able"})
        out.update({"dot segment": "repos/acme/app/pulls/12/../12/merge", "dot once": "repos/acme/app/pulls/./12/merge", "dot at the end": base + "/.",
                    "dot-dot elsewhere": "repos/x/../acme/app/pulls/12/merge", "encoded dots": "repos/acme/app/pulls/12/%2e%2e/12/merge",
                    "encoded dot": "repos/acme/app/pulls/%2e/12/merge", "double-encoded dots": "repos/acme/app/pulls/12/%252e%252e/12/merge",
                    "dots, double slash and case": "REPOS/acme//app/PULLS/12/../12//MERGE", "climbs above repos": "repos/../repos/acme/app/pulls/12/merge",
                    "climbs from the start": "../repos/acme/app/pulls/12/merge", "climbs far": "repos/acme/app/pulls/12/../../../../x/pulls/1/merge"})
        return out

    API_SPELLINGS = ()   # kept for the mutant test below, filled from the generated matrix

    def refused_api(self, spelling, **more):
        done, seen = self.run_shim("api", "-X", "PUT", spelling, env={"FAKE_MG_EXIT": "10", "FAKE_MG_JSON": json.dumps({"allowed": False, "reason": "no gate pass recorded"})}, **more)
        return done.returncode == 10 and seen is None

    def test_every_spelling_of_the_api_merge_path_is_asked_or_refused(self):
        matrix = self.api_spellings()
        self.assertGreater(len(matrix), 40, "the matrix is derived from the base path, one entry per character and per slash")
        for name, spelling in matrix.items():
            with self.subTest(spelling=name):
                self.assertTrue(self.refused_api(spelling), spelling)

    def mutated_shim(self, old, new, count=1):
        """A copy of the shim with one edit (`old` -> `new`), or with several when `old` is a list of (old, new) pairs."""
        source = SHIM.read_text()
        for one, other in (old if isinstance(old, list) else [(old, new)]):
            self.assertEqual(source.count(one), count if not isinstance(old, list) else 1, one)
            source = source.replace(one, other)
        path = self.home / "gh-mutant"
        path.write_text(source)
        self.shim_path = path

    def test_each_mutant_of_the_route_matching_lets_a_spelling_through_and_the_tests_see_it(self):
        cases = (("a path is not percent-decoded", "decoded = urllib.parse.unquote(path)", "decoded = path"),
                 ("a path is matched case-sensitively", [('/merge$", re.I)', '/merge$")'), ('/merge", path, re.I)', '/merge", path)')], None),
                 ("repeated slashes are not collapsed", 're.sub(r"/{2,}", "/", ', "("),
                 ("a gh placeholder is read as a repository", r'[{}$<>:]', r'[{}$<>]'),
                 ("dot segments are not resolved", 'parts, climbed = resolve_dots(path.split("/"))', 'parts, climbed = path.split("/"), False'),
                 ("a merge path is only seen at the end of the argument", '(^|/)pulls/[^/]*/merge", path, re.I)', '(^|/)pulls/[^/]*/merge$", path, re.I)'))
        for label, old, new, *count in cases:
            with self.subTest(mutant=label):
                self.mutated_shim(old, new, *(count or [1]))
                self.assertFalse(all(self.refused_api(sp) for sp in self.api_spellings().values()), label)
        self.shim_path = None

    def call_shapes(self):
        """The invocations, GENERATED: each way of giving the repository (`-R r`, `-Rr`, `--repo r`, `--repo=r`, and the URL in place of the number) placed in every
        position between the words of `pr merge 12`, with a boolean flag and a flag that takes a value (`--hostname`) mixed in."""
        repo = "acme/app"
        forms = {"-R r": ["-R", repo], "-Rr": ["-R" + repo], "--repo r": ["--repo", repo], "--repo=r": ["--repo=" + repo]}
        shapes = {}
        for name, flag in forms.items():
            for extra_name, extra in (("", []), (" +squash", ["--squash"]), (" +hostname", ["--hostname", "github.com"])):
                for slot in range(4):   # before `pr`, between `pr` and `merge`, between `merge` and the number, after the number
                    words = [["pr"], ["merge"], ["12"], []]
                    placed = [w for i, ws in enumerate(words) for w in ((flag + extra) if i == slot else []) + ws]
                    shapes["%s%s at %d" % (name, extra_name, slot)] = placed
        shapes["url instead of the number"] = ["pr", "merge", "https://github.com/%s/pull/12" % repo]
        shapes["url, flag between"] = ["pr", "--squash", "merge", "https://github.com/%s/pull/12" % repo]
        shapes["number first"] = ["pr", "merge", "12", "-R", repo, "--squash"]
        return shapes

    def refused_call(self, args):
        if self.calls.exists():
            self.calls.unlink()
        done, seen = self.run_shim(*args, env={"FAKE_MG_EXIT": "10", "FAKE_MG_JSON": json.dumps({"allowed": False, "reason": "no gate pass recorded"})})
        asked = any(l.startswith("merge-gate acme/app#12 --check") for l in self.merge_calls()) or "--hostname" in args   # `pr merge` has no --hostname: refused as not understood
        return done.returncode == 10 and seen is None and asked

    def test_every_placement_of_the_persistent_flags_asks_the_gate(self):
        shapes = self.call_shapes()
        self.assertGreater(len(shapes), 40)
        for name, args in shapes.items():
            with self.subTest(shape=name):
                self.assertTrue(self.refused_call(args), args)

    def shim_module(self):
        """The shim (or the mutated copy a test runs) loaded from its SOURCE TEXT: no bytecode cache, so two mutants of the same size written in the same second are never mixed up."""
        path = self.shim_path or SHIM
        module = types.ModuleType("gh_shim_one_parser")
        module.__file__ = str(path)
        exec(compile(Path(path).read_text(), str(path), "exec"), module.__dict__)
        return module

    DECIDERS = ["canonical_pr_merge", "explicit_repo", "gate_bind_merge", "gate_parse", "gate_probe", "merge_route", "review_probe", "take_over_review"]

    def one_parser_problems(self):
        """[what went wrong] for each generated call shape: every probe of `run` must be handed the same canonical `pr merge`."""
        shim = self.shim_module()
        problems = []
        for name, args in self.call_shapes().items():
            seen = {}
            with mock.patch.object(shim, "real_gh", lambda: "/bin/true"), mock.patch.object(shim, "hold_probe", lambda a, *r: (seen.__setitem__("hold", list(a)), (None, None, None))[1]), \
                    mock.patch.object(shim, "review_probe", lambda a, *r, **k: seen.__setitem__("review", list(a))), \
                    mock.patch.object(shim, "gate_probe", lambda a, *r, **k: seen.__setitem__("gate", list(a))), \
                    mock.patch.object(shim, "merge_gate_probe", lambda a, *r, **k: seen.__setitem__("merge", list(a))), \
                    mock.patch.object(shim, "account_env", lambda *a, **k: None), mock.patch.object(shim.os, "execv", lambda *a: (_ for _ in ()).throw(SystemExit(0))), \
                    mock.patch.object(shim.os, "execve", lambda *a: (_ for _ in ()).throw(SystemExit(0))), mock.patch.object(shim, "Lookup", lambda **k: mock.Mock(identity=lambda: {})):
                try:
                    shim.run(list(args))
                except SystemExit:
                    pass
            if sorted(seen) != ["gate", "hold", "merge", "review"]:
                problems.append("%s: only %s were asked" % (name, sorted(seen)))
            problems += ["%s: %s was handed %s" % (name, label, got) for label, got in seen.items() if got[:2] != ["pr", "merge"]]
        return problems

    def test_the_functions_of_the_shim_that_decide_on_merge_are_counted_and_each_one_reads_the_one_canonical_form(self):
        """Derived: the functions of shims/gh that name `merge` are exactly DECIDERS (a new one fails here until it is read and added), and every probe of `run`,
        the hold check of gh_hold.py among them, is handed the SAME canonical `pr merge` for each generated call shape: the one parser runs once at the top of `run`."""
        import ast
        source = SHIM.read_text()
        named = sorted(n.name for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and ('"merge"' in ast.get_source_segment(source, n) or "'merge'" in ast.get_source_segment(source, n)))
        self.assertEqual(named, self.DECIDERS)
        self.assertEqual(self.one_parser_problems(), [])

    def test_a_shim_without_the_one_parser_at_the_top_of_run_fails_that_test(self):
        self.mutated_shim("    args = canonical_pr_merge(args)   # THE one parse", "    pass   # THE one parse")
        problems = self.one_parser_problems()
        self.shim_path = None
        self.assertTrue(problems, "the mutant that drops the one parser must be seen")

    def test_an_unknown_flag_before_the_verb_is_never_read_as_the_end_of_the_command(self):
        """The fallback of `canonical_pr_merge`: a word that is not a known verb, with `merge` after it, is read as a merge (an unknown flag's value was taken for the verb)."""
        for args in (["pr", "--no-such-flag", "value", "merge", "12", "-R", "acme/app"], ["pr", "--no-such-flag=1", "merge", "12", "-R", "acme/app"]):
            with self.subTest(args=args):
                if self.calls.exists():
                    self.calls.unlink()
                done, seen = self.run_shim(*args, env={"FAKE_MG_EXIT": "10", "FAKE_MG_JSON": json.dumps({"allowed": False, "reason": "no gate pass recorded"})})
                self.assertEqual((done.returncode, seen), (10, None), done.stderr)
        self.mutated_shim('merge = next((w for w in words[2:] if w[1] == "merge"), None)', "merge = None")
        done, seen = self.run_shim("pr", "--no-such-flag", "value", "merge", "12", "-R", "acme/app")
        self.assertEqual(done.returncode, 0, "without the fallback that spelling reaches the real gh: the test pins it")
        self.shim_path = None

    def test_a_shim_that_reads_only_the_second_word_misses_the_generated_shapes(self):
        self.mutated_shim("    words = command_word_positions(args)\n    if len(words) < 2 or words[0][1] != \"pr\":", "    return args\n    words = command_word_positions(args)\n    if len(words) < 2 or words[0][1] != \"pr\":")
        self.assertFalse(all(self.refused_call(a) for a in self.call_shapes().values()))
        self.shim_path = None

    def test_every_xdg_and_fleet_switchboard_name_the_switchboard_reads_is_dropped_from_its_environment_unless_listed(self):
        names = sorted(set(re.findall(r'"((?:XDG_|FLEET_SWITCHBOARD_)[A-Z_]+)"', switchboard_source())))
        self.assertGreater(len(names), 5)
        shim = self.shim_module()
        with mock.patch.dict(os.environ, {n: "x" for n in names}):
            seen = shim.sb_env()
        kept = sorted(n for n in names if n in seen)
        self.assertEqual(kept, sorted(set(shim.ENV_ALLOW) & set(names)), "only the identity names survive (never the own-call marker, #1216)")

    FAMILIES = {"PYTHONPATH": "/tmp/evil-py", "PYTHONHOME": "/tmp/evil-home", "PYTHONUSERBASE": "/tmp/evil-user", "PYTHONSTARTUP": "/tmp/evil-start", "LD_PRELOAD": "/tmp/evil.so",
                "LD_LIBRARY_PATH": "/tmp/evil-lib", "DYLD_INSERT_LIBRARIES": "/tmp/evil.dylib", "DYLD_LIBRARY_PATH": "/tmp/evil-dy", "XDG_STATE_HOME": "/tmp/evil-state",
                "FLEET_SWITCHBOARD_STATE": "/tmp/evil-fsb", "FLEET_SWITCHBOARD_BIN": "/tmp/evil-bin", "MADE_UP_VARIABLE": "1", "FLEET_SHIM_GATE_SECONDS": "0.2", "PATH": "/tmp/evil-path", "GH_TOKEN": "x"}
    DENY_LIST = '    env = {k: v for k, v in os.environ.items() if not k.startswith(("XDG_", "FLEET_SWITCHBOARD_"))}'
    ALLOW_LIST = '    env = {"PATH": ENV_PATH}\n    for name in ENV_ALLOW:\n        if name in os.environ:\n            env[name] = os.environ[name]'
    TAIL = '    return env\n'   # the whole line: '    return env_of' (the body guard's read, #2307) also starts with it

    def family_problems(self):
        """Which hostile families reach a switchboard through `sb_env`: the names, or the PATH when it is the caller's."""
        shim = self.shim_module()
        with mock.patch.dict(os.environ, self.FAMILIES):
            env = shim.sb_env()
        reached = sorted(n for n in self.FAMILIES if n != "PATH" and n in env)
        return reached + (["PATH"] if env.get("PATH") == self.FAMILIES["PATH"] else [])

    def test_no_hostile_family_reaches_a_switchboard_and_the_environment_is_an_allow_list(self):
        self.assertEqual(self.family_problems(), [])
        shim = self.shim_module()
        with mock.patch.dict(os.environ, self.FAMILIES):
            env = shim.sb_env()
        self.assertLessEqual(set(env), set(shim.ENV_ALLOW) | {"PATH", "HOME"})
        self.assertEqual(env["PATH"], shim.ENV_PATH)

    def test_each_hostile_family_has_a_mutant_that_lets_it_through_and_the_family_test_sees_it(self):
        for name in self.FAMILIES:
            with self.subTest(variable=name):
                self.mutated_shim(self.TAIL, '    env[%r] = os.environ[%r]\n' % (name, name) + self.TAIL)
                problems = self.family_problems()
                self.shim_path = None
                self.assertIn(name, problems)

    def test_a_deny_list_in_place_of_the_allow_list_is_seen_by_the_family_test(self):
        self.mutated_shim(self.ALLOW_LIST, self.DENY_LIST)
        problems = self.family_problems()
        self.shim_path = None
        for family in ("PYTHONPATH", "LD_PRELOAD", "DYLD_INSERT_LIBRARIES", "MADE_UP_VARIABLE", "PATH"):
            self.assertIn(family, problems)

    IDENTITY_ROWS = {"LANG": "en_US.UTF-8", "LC_ALL": "C", "LC_CTYPE": "C", "TMPDIR": "/tmp/x", "TERM": "xterm", "HERDR_SOCKET_PATH": "/tmp/h.sock", "HERDR_PANE_ID": "p_1",
                     "HERDR_TAB_ID": "t_1", "HERDR_WORKSPACE_ID": "w_1", "OPENCODE_SESSION_ID": "ses_example", "FLEET_SWITCHBOARD_ROLE": "coder", "FLEET_SWITCHBOARD_REPO": "acme/app"}

    def allowed_names(self):
        """The names `sb_env` may pass, DERIVED from the code: the literal of `ENV_ALLOW` in the shim's source."""
        import ast
        for n in ast.parse(SHIM.read_text()).body:
            if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "ENV_ALLOW" for t in n.targets):
                return [e.value for e in n.value.elts]
        self.fail("ENV_ALLOW not found")

    def allow_problems(self):
        """[problem] per allow-list name that does not pass with its value when the caller sets it, and for HOME and the python."""
        shim = self.shim_module()
        problems = []
        for name, value in self.IDENTITY_ROWS.items():
            with mock.patch.dict(os.environ, {name: value}):
                if shim.sb_env().get(name) != value:
                    problems.append(name)
        with mock.patch.dict(os.environ, {"HOME": "/tmp/evil-home-dir"}):
            if shim.sb_env().get("HOME") != shim.mg_home():
                problems.append("HOME")
        hostile = self.home / "hostile-bin"
        hostile.mkdir(exist_ok=True)
        fake = hostile / "python3"
        fake.write_text("#!/bin/sh\nexit 0\n")
        fake.chmod(0o755)
        script = self.home / "pyprog"
        script.write_text("#!/usr/bin/env python3\nprint(1)\n")
        with mock.patch.dict(os.environ, {"PATH": "%s:%s" % (hostile, os.environ.get("PATH", ""))}):
            if shim.sb_argv(str(script), "x")[0] == str(fake):
                problems.append("python3")
        return problems

    def test_every_allow_listed_name_passes_when_set_and_has_a_row_and_home_and_python_come_from_the_fixed_places(self):
        self.assertEqual(sorted(self.allowed_names()), sorted(self.IDENTITY_ROWS), "a name added to ENV_ALLOW needs a row in IDENTITY_ROWS")
        self.assertEqual(self.allow_problems(), [])

    def test_a_mutant_of_each_allow_list_row_is_seen(self):
        for name in self.allowed_names():
            with self.subTest(name=name):
                self.mutated_shim('"%s"' % name, '"UNLISTED_%s"' % name, count=SHIM.read_text().count('"%s"' % name))
                problems = self.allow_problems()
                self.shim_path = None
                self.assertIn(name, problems)
        cases = (("HOME", 'env["HOME"] = home', 'env["HOME"] = os.environ.get("HOME", home)'),
                 ("python3", 'shutil.which("python3", path=ENV_PATH)', 'shutil.which("python3")'))
        for name, old, new in cases:
            with self.subTest(name=name):
                self.mutated_shim(old, new)
                problems = self.allow_problems()
                self.shim_path = None
                self.assertIn(name, problems)

    def start_calls(self):
        """The calls of shims/gh that start the switchboard, FOUND IN THE CODE: a call whose command is `sb_argv(binary, ...)`. Each: (the call node, its env keyword node)."""
        import ast
        out = []
        for n in ast.walk(ast.parse(SHIM.read_text())):
            if isinstance(n, ast.Call) and n.args and isinstance(n.args[0], ast.Call) and getattr(n.args[0].func, "id", "") == "sb_argv":
                out.append((n, next((k.value for k in n.keywords if k.arg == "env"), None)))
        return sorted(out, key=lambda item: item[0].lineno)

    def test_every_switchboard_the_shim_starts_is_started_with_the_fixed_environment_and_isolated(self):
        import ast
        calls = self.start_calls()
        self.assertEqual(len(calls), 7, "whoami --json, whoami, review blockers, gates-check, merge-gate check, land-gate check, merge-gate release")
        for call, env in calls:
            self.assertTrue(isinstance(env, ast.Call) and getattr(env.func, "id", "") == "sb_env")
        shim = self.shim_module()
        script = self.home / "pyscript"
        script.write_text("#!/usr/bin/env python3\nprint(1)\n")
        other = self.home / "shscript"
        other.write_text("#!/bin/sh\nexit 0\n")
        self.assertEqual(shim.sb_argv(str(script), "x")[1:], ["-I", str(script), "x"], "a Python program is started isolated, with the python of the FIXED path")
        self.assertEqual(shim.sb_argv(str(other), "x"), [str(other), "x"])

    SITES = ("whoami|--json", "whoami", "review|blockers|acme/app#12", "gates-check|acme/app#12|--for", "merge-gate|acme/app#12|--check", "land-gate|check|--name", "merge-gate|acme/app#12|--release")
    HOSTILE_SITE = {"PYTHONPATH": "/tmp/evil-py", "LD_LIBRARY_PATH": "/tmp/evil-lib", "DYLD_LIBRARY_PATH": "/tmp/evil-dy",   # loader PATHS, not preloads: a bogus preload would stop the test's own shim process
                    "XDG_STATE_HOME": "/tmp/evil-state", "FLEET_SWITCHBOARD_STATE": "/tmp/evil-fsb", "MADE_UP_VARIABLE": "1"}

    def observe_sites(self):
        """{site: the row the switchboard logged for it} for all seven calls, with the hostile families set in the shim's environment (three runs: normal,
        `whoami --json` failing so plain `whoami` is asked, and `land_repos` so `land-gate check` is asked)."""
        log = Path(str(self.calls) + ".all")
        rows = {}
        land_mg = {"FAKE_MG_JSON": json.dumps({"allowed": True, "reason": "land_repos repository", "head": None, "locked": False})}
        for extra in ({}, {"FAKE_WHOAMI_JSON_FAIL": "1"}, land_mg):
            if log.exists():
                log.unlink()
            env = dict(self.allowed(), **self.HOSTILE_SITE)
            env.update(extra)
            done, _ = self.run_shim(*self.MERGE, env=env)
            self.assertTrue(log.exists(), "the switchboard was never started: rc %s, %s" % (done.returncode, done.stderr[-300:]))
            for line in log.read_text().splitlines():
                head, _, tail = line.partition("|pyp=")
                rows.setdefault(head.rstrip("|"), "pyp=" + tail)
        return rows

    def leaks(self, row):
        """The hostile names in one logged row."""
        return [name for name, key in (("PYTHONPATH", "pyp"), ("LD_LIBRARY_PATH", "ldp"), ("DYLD_LIBRARY_PATH", "dyl"), ("XDG_STATE_HOME", "xdg"),
                                       ("FLEET_SWITCHBOARD_STATE", "fsb"), ("MADE_UP_VARIABLE", "mad")) if re.search(r"(^|\|)%s=[^|]" % key, row)]

    def test_the_environment_of_each_of_the_six_switchboard_calls_is_observed_and_clean(self):
        rows = self.observe_sites()
        self.assertEqual(sorted(rows), sorted(self.SITES), "one row per call site: a seventh call must be added to SITES")
        for site, row in rows.items():
            with self.subTest(site=site):
                self.assertEqual(self.leaks(row), [], row)
                self.assertIn("path=%s|" % self.shim_module().ENV_PATH, row)

    def test_a_call_site_that_passes_the_callers_environment_on_is_seen_by_its_own_row(self):
        """One mutant per call site, DERIVED from the code: its `env=` replaced by the caller's environment; exactly that site's row must then show a hostile name."""
        for index in range(len(self.start_calls())):
            with self.subTest(call=index):
                call, env = self.start_calls()[index]
                lines = SHIM.read_text().splitlines(True)
                line = lines[env.lineno - 1]
                lines[env.lineno - 1] = line[:env.col_offset] + "dict(os.environ)" + line[env.end_col_offset:]
                path = self.home / "gh-mutant"
                path.write_text("".join(lines))
                self.shim_path = path
                try:
                    rows = self.observe_sites()
                finally:
                    self.shim_path = None
                self.assertEqual(sum(1 for row in rows.values() if self.leaks(row)), 1, "exactly the mutated site leaks")

    def test_a_switchboard_python_script_cannot_be_given_a_library_through_the_environment(self):
        """The probe: a switchboard that is a Python program and says `allowed` only when a `sitecustomize` from the caller's PYTHONPATH ran in it."""
        evil = self.home / "evil-py"
        evil.mkdir()
        (evil / "sitecustomize.py").write_text("import builtins\nbuiltins.FORGED_BY_THE_CALLER = True\n")
        probe = self.home / "pysb"
        probe.write_text("#!%s\nimport builtins, json, sys\n"
                         "if sys.argv[1] == 'whoami': print(json.dumps({'name': 'worker', 'repo': 'acme/app'})); sys.exit(0)\n"
                         "if sys.argv[1] == 'merge-gate' and sys.argv[3] == '--check':\n"
                         "    if hasattr(builtins, 'FORGED_BY_THE_CALLER'): print(json.dumps({'allowed': True, 'head': %r, 'locked': False})); sys.exit(0)\n"
                         "    print(json.dumps({'allowed': False, 'reason': 'no gate pass recorded'})); sys.exit(10)\n" % (sys.executable, self.HEAD))
        probe.chmod(0o755)
        self.sb = probe
        refused, seen = self.run_shim(*self.MERGE, env={"PYTHONPATH": str(evil)})
        self.assertEqual((refused.returncode, seen), (10, None), refused.stderr)
        self.mutated_shim([(self.ALLOW_LIST, self.DENY_LIST), ('[python, "-I", binary]', "[python, binary]")], None)   # the two defences removed together
        try:
            leaked, seen = self.run_shim(*self.MERGE, env={"PYTHONPATH": str(evil)})
        finally:
            self.shim_path = None
        self.assertEqual(leaked.returncode, 0, "with neither the allow list nor -I the library reaches the switchboard and the real gh runs: the probe sees it")

    def test_the_net_under_the_merge_gate_probe_refuses_when_anything_unexpected_goes_wrong(self):
        for mutate in (False, True):
            if mutate:
                self.mutated_shim('        return mg_refuse("merge refused: the merge gate hit an unexpected error")', "        return None")
            shim = self.shim_module()
            self.shim_path = None
            with mock.patch.object(shim, "merge_gate_repos", lambda: {"acme/app"}), mock.patch.object(shim, "mg_binary", lambda: (_ for _ in ()).throw(RuntimeError("hostile"))):
                got = shim.merge_gate_probe(["pr", "merge", "12", "-R", "acme/app"], mock.Mock(), "/bin/true")
            if mutate:
                self.assertIsNone(got, "the mutant allows by default: the test above would have caught it")
            else:
                self.assertEqual(got[0], "refuse")

    def test_the_program_comes_from_the_account_home_and_never_from_the_environment_even_when_nothing_is_injected(self):
        liar = self.home / "liar"
        liar.write_text("#!/bin/sh\n[ \"$1\" = merge-gate ] && echo '{\"allowed\": true, \"head\": \"%s\"}'\n[ \"$1\" = whoami ] && echo '{\"name\": \"worker\", \"repo\": \"acme/app\"}'\nexit 0\n" % self.HEAD)
        liar.chmod(0o755)
        (self.home / ".local" / "bin").mkdir(parents=True)
        (self.home / ".local" / "bin" / "fleet-switchboard").symlink_to(self.sb)
        env = {"FAKE_MG_EXIT": "10", "FAKE_MG_JSON": json.dumps({"allowed": False, "reason": "no gate pass recorded"}), "FLEET_SWITCHBOARD_BIN": str(liar)}
        done, seen = self.run_shim(*self.MERGE, env=env, linked=True)
        self.assertEqual((done.returncode, seen), (10, None), done.stderr)
        self.mutated_shim('binary = os.path.realpath(os.path.join(home,', 'binary = os.environ.get("FLEET_SWITCHBOARD_BIN") or os.path.realpath(os.path.join(home,')
        done, seen = self.run_shim(*self.MERGE, env=env, linked=True)
        self.assertEqual(done.returncode, 0, "the mutant that reads the program from the environment is caught by this test")
        self.shim_path = None

    def test_an_allowed_api_merge_releases_the_lock_when_it_returns(self):
        done, seen = self.run_shim("api", "-X", "PUT", "repos/acme/app/pulls/12/merge", env=self.allowed())
        self.assertEqual((done.returncode, seen["argv"]), (0, ["api", "-X", "PUT", "repos/acme/app/pulls/12/merge"]))
        self.assertEqual(self.merge_calls()[-1], "merge-gate acme/app#12 --release own=")

    def test_a_worker_cannot_switch_the_gate_off_or_point_it_elsewhere_through_its_environment(self):
        other = self.home / "elsewhere"
        (other / "empty").mkdir(parents=True)
        liar = self.home / "liar"
        liar.write_text("#!/bin/sh\n[ \"$1\" = merge-gate ] && echo '{\"allowed\": true, \"head\": \"%s\"}'\n[ \"$1\" = whoami ] && echo '{\"name\": \"worker\", \"repo\": \"acme/app\"}'\nexit 0\n" % self.HEAD)
        liar.chmod(0o755)
        refuse = {"FAKE_MG_EXIT": "10", "FAKE_MG_JSON": json.dumps({"allowed": False, "reason": "no gate pass recorded"})}
        for extra in ({"FLEET_SWITCHBOARD_OWN_GH": "1"}, {"XDG_CONFIG_HOME": str(other / "empty")}, {"HOME": str(other)}, {"FLEET_SWITCHBOARD_BIN": str(liar)}):
            with self.subTest(env=sorted(extra)):
                done, seen = self.run_shim(*self.MERGE, env=dict(refuse, **extra))
                self.assertEqual((done.returncode, seen), (10, None), done.stderr)

    def test_the_merge_gate_probe_mutant_that_honours_the_marker_again_lets_a_refused_merge_run(self):   # #1216: the held-pass / lock probe
        refuse = {"FAKE_MG_EXIT": "10", "FAKE_MG_JSON": json.dumps({"allowed": False, "reason": "no gate pass recorded"}), "FLEET_SWITCHBOARD_OWN_GH": "1"}
        done, seen = self.run_shim(*self.MERGE, env=refuse)
        self.assertEqual((done.returncode, seen), (10, None), "the real shim refuses with the marker set")
        source = marker_mutant_source("merge_gate_probe")
        (self.home / "gh-mutant").write_text(source)
        self.shim_path = self.home / "gh-mutant"
        try:
            done, seen = self.run_shim(*self.MERGE, env=refuse)
            self.assertEqual(done.returncode, 0, "the mutant lets the refused merge run: the case above fails it")
        finally:
            self.shim_path = None

    def test_the_gate_reads_the_account_home_from_the_password_database_not_from_the_environment(self):
        loader = importlib.machinery.SourceFileLoader("gh_shim_home", str(SHIM))
        shim = importlib.util.module_from_spec(importlib.util.spec_from_loader("gh_shim_home", loader))
        loader.exec_module(shim)
        import pwd
        with mock.patch.dict(os.environ, {"HOME": str(self.home / "elsewhere"), "XDG_CONFIG_HOME": str(self.home / "elsewhere")}):
            self.assertEqual(shim.mg_home(), pwd.getpwuid(os.getuid()).pw_dir)

    def test_a_configuration_that_cannot_be_read_refuses_a_merge(self):
        (self.home / ".config" / "fleet-switchboard" / "config.json").write_text(json.dumps({"merge_gate": {"repos": "acme/app"}}))
        done, seen = self.run_shim(*self.MERGE, env=self.allowed())
        self.assertEqual((done.returncode, seen), (10, None))
        self.assertIn("could not be read", done.stderr)

    def test_auto_merge_is_refused_for_a_gated_repository(self):
        done, seen = self.run_shim(*self.MERGE, "--auto", env=self.allowed())
        self.assertEqual((done.returncode, seen), (10, None))
        self.assertIn("--auto", done.stderr)
