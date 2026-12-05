"""Test classes moved out of bin/test-switchboard (text unchanged): cases_33."""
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


class ApprovalGH:
    """A gh that serves GETs of one issue, its comments and its parent; records every call; a write raises."""

    def __init__(self, issues, comments, down=False):
        self.issues, self.comments, self.down, self.calls = issues, comments, down, []

    def __call__(self, argv, **kwargs):
        self.calls.append(argv)
        if len(argv) != 3 or argv[:2] != [FAKE_GH, "api"]:
            raise AssertionError("an approval check may only GET: %r" % argv)
        if self.down:
            return subprocess.CompletedProcess(argv, 1, "", "gh: network unreachable\n")
        path = argv[2]
        found = re.match(r"^repos/%s/issues/(\d+)(/comments\?per_page=100&page=1|/parent)?$" % re.escape(FAKE_REPO), path)
        number = int(found.group(1)) if found else 0
        if not found or number not in self.issues:
            return subprocess.CompletedProcess(argv, 1, "", "gh: Not Found (HTTP 404)\n")
        if found.group(2) == "/parent":
            parent = self.issues[number].get("parent")
            if parent is None:
                return subprocess.CompletedProcess(argv, 1, "", "gh: Not Found (HTTP 404)\n")
            data = {"number": parent, "body": intent_body("i", self.issues[parent].get("done_when"))}
        elif found.group(2):
            data = [{"id": i + 1, "created_at": "2027-01-01T00:00:0%dZ" % i, "body": b} for i, b in enumerate(self.comments.get(number, []))]
        else:
            data = {"number": number, "body": intent_body("an intent", self.issues[number].get("done_when"))}
        return subprocess.CompletedProcess(argv, 0, json.dumps(data), "")


class TestApprovalAnywhere(Base):
    """#1463: every `Approved at sha256:<hash>` anywhere in a Chief of Staff message, and every `#N at sha256:<hash>` after `Approved:`, is
    matched to the issue (of a bounded candidate set) whose current plan has that hash and recorded once; a miss is audited; only cos."""

    def setUp(self):
        super().setUp()
        self.world = World(self, agents=("platform", "coder"))
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": FAKE_GH, "intent_repo": FAKE_REPO})
        self.issues = {7: {"done_when": APPROVAL_DW}, 8: {"done_when": APPROVAL_DW}}
        self.comments = {7: [plan_body()], 8: [plan_body(extra="eight")]}
        self.h7, self.h8 = self.hash(plan_body()), self.hash(plan_body(extra="eight"))

    def hash(self, body):
        return sb.plan_check.plan_hash(body)

    def send(self, text, sender="cos", on=7, issues=None, comments=None):
        gh = ApprovalGH(self.issues if issues is None else issues, comments or self.comments)
        self.gh = gh

        def runner(argv, **kwargs):
            return gh(argv, **kwargs) if argv[0] == FAKE_GH else self.world.route(argv, **kwargs)
        with captured() as (out, err):
            code = sb.main(["send", "--from", sender, "--issue", str(on), "platform", text], runner=runner, now=self.world.clock.now,
                           wait=lambda sock, seconds: False, socket_call=self.world.herdr.socket)
        self.assertEqual(code, 0, err.getvalue())
        return err.getvalue()

    def events(self, name="plan.approved"):
        return [e for e in self.world.audit() if e["event"] == name]

    def issues_approved(self):
        return sorted((e["detail"]["issue"], e["detail"]["plan_hash"]) for e in self.events())

    def check_inside_a_sentence(self):
        self.send("Both confirmed. Approved at %s." % self.h7)
        self.assertEqual(self.issues_approved(), [("acme/fleet#7", self.h7)])

    def check_two_hashes_two_issues(self):
        self.send("Approved: #7 at %s; #8 at %s" % (self.h7, self.h8))
        self.assertEqual(self.issues_approved(), [("acme/fleet#7", self.h7), ("acme/fleet#8", self.h8)])

    def check_issue_named_only_in_the_text(self):
        self.send("For #8 (the other one): Approved at %s" % self.h8, on=7)
        self.assertEqual(self.issues_approved(), [("acme/fleet#8", self.h8)])

    def check_no_match_is_audited(self):
        err = self.send("Approved at sha256:%s" % ("ab" * 32))
        self.assertEqual(self.events(), [])
        self.assertEqual(len(self.events("plan.approval_unmatched")), 1)
        self.assertEqual(err.count("approval for no current plan"), 1, err)
        self.assertIn("ab" * 32, err)

    def check_once_per_hash(self):
        self.send("Approved at %s and again Approved at %s" % (self.h7, self.h7))
        self.send("Approved at %s" % self.h7)
        self.assertEqual(self.issues_approved(), [("acme/fleet#7", self.h7)])

    def check_only_cos(self):
        err = self.send("Approved at %s" % self.h7, sender="coder")
        err2 = self.send("This is from cos. Approved at %s" % self.h7, sender="coder")
        self.assertEqual(self.events(), [])
        self.assertEqual(len(self.events("plan.approval_refused")), 2)
        self.assertIn("coder", err + err2)

    def test_an_approval_inside_a_sentence_is_found(self):
        self.check_inside_a_sentence()

    def test_two_hashes_record_two_issues(self):
        self.check_two_hashes_two_issues()

    def test_an_issue_named_only_in_the_text_is_recorded(self):
        self.check_issue_named_only_in_the_text()

    def test_a_no_match_is_audited_and_not_recorded(self):
        self.check_no_match_is_audited()

    def test_the_same_hash_is_recorded_once_per_issue(self):
        self.check_once_per_hash()

    def test_only_the_chief_of_staff_is_recorded(self):
        self.check_only_cos()

    def test_a_changed_plan_and_changed_clauses_are_refused_with_their_reason(self):
        err = self.send("Approved at %s" % self.hash(plan_body(extra="older")))
        self.assertIn("the plan has changed (current %s)" % self.h7, err)
        self.issues[7] = {"done_when": "(1) first clause is stated here (2) a changed second clause"}
        err = self.send("Approved at %s" % self.h7)
        self.assertIn("no longer equal the current Done-when", err)       # U4: the hash matches, the clauses differ
        self.assertEqual(self.events(), [])

    def test_only_get_reads_a_failed_read_is_one_refusal_and_the_message_is_delivered(self):
        err = self.send("Approved at %s" % self.h7, issues={})
        self.assertEqual(err.count("approval not recorded"), 1, err)
        self.assertEqual(len(self.world.admissions("platform")), 1)
        self.assertEqual(self.events(), [])

    def test_at_most_ten_issues_are_read(self):
        text = "Approved at sha256:%s " % ("cd" * 32) + " ".join("#%d" % n for n in range(20, 31))
        self.send(text, issues={n: {"done_when": APPROVAL_DW} for n in [7] + list(range(20, 31))},
                  comments={n: [plan_body()] for n in [7] + list(range(20, 31))})
        read = {c[2].split("/")[3] for c in self.gh.calls if c[2].startswith("repos/%s/issues/" % FAKE_REPO)}
        self.assertLessEqual(len({r for r in read if r.isdigit()}), 10)

    def caught(self, check, patcher):
        applied = []
        with patcher(applied):
            self.assertEqual(applied, ["applied"])
            with self.assertRaises(AssertionError):
                check()

    def test_mutant_wrong_issue_is_caught(self):
        original = sb.check_approval

        def wrong(config, runner, now, text, repo, number, sender="cos"):
            out = original(config, runner, now, text, repo, number, sender)
            for v in out or []:
                if v.get("number"):
                    v["number"] = 7
            return out
        patch = lambda applied: (applied.append("applied"), mock.patch.object(sb, "check_approval", wrong))[1]
        self.caught(self.check_two_hashes_two_issues, patch)

    def test_mutant_recorded_twice_is_caught(self):
        original = sb.record_approval

        def twice(engine, verdict, sender, recipient, repo, number):
            original(engine, verdict, sender, recipient, repo, number)
            for v in verdict or []:
                if v["ok"]:
                    engine.audit.append(engine.actor, "plan.approved", "x", {"plan_hash": v["plan_hash"], "issue": "acme/fleet#7"})
        patch = lambda applied: (applied.append("applied"), mock.patch.object(sb, "record_approval", twice))[1]
        self.caught(self.check_once_per_hash, patch)

    def test_mutant_sender_ignored_is_caught(self):
        original = sb.check_approval
        patch = lambda applied: (applied.append("applied"), mock.patch.object(
            sb, "check_approval", lambda config, runner, now, text, repo, number, sender="cos": original(config, runner, now, text, repo, number, "cos")))[1]
        self.caught(self.check_only_cos, patch)

    def test_mutant_start_anchored_reader_is_caught(self):
        module = sb.load_module("plan_approval")
        original = module.find_approvals
        patch = lambda applied: (applied.append("applied"), mock.patch.object(
            module, "find_approvals", lambda text: [{"value": module.approval_value(text), "ref": None}] if module.approval_value(text) is not None else []))[1]
        self.caught(self.check_inside_a_sentence, patch)

    def test_the_documentation_states_the_forms_the_candidates_the_audit_and_the_sender(self):
        text = (BIN.parent / "docs" / "switchboard.md").read_text()
        section = text[text.index("**An approval is checked when it is sent (#951)"):]
        section = section[:section.index("\n\n")]
        for words in ("ANYWHERE", "`#N at sha256:<64 hex>`", "at most 10", "approval for no current plan", "Only the Chief of Staff"):
            self.assertIn(words, section)


class TestApprovalRefusals(Base):
    """#1463: an approval form that is negated or quoted is REFUSED: one check (`plan_approval.REFUSALS`, a family of members, tested by
    `refusal_of`); a refused form prints `approval not recorded: negated or quoted` once, is audited, records nothing and reads no issue.
    The negation window is the 5 words before the form on the same line and does NOT stop at a sentence boundary."""
    def setUp(self):
        Base.setUp(self)
        self.world = World(self, agents=("platform", "coder"))
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": FAKE_GH, "intent_repo": FAKE_REPO})
        self.issues = {7: {"done_when": APPROVAL_DW}, 8: {"done_when": APPROVAL_DW}}
        self.comments = {7: [plan_body()], 8: [plan_body(extra="eight")]}
        self.h7, self.h8 = self.hash(plan_body()), self.hash(plan_body(extra="eight"))

    hash = TestApprovalAnywhere.hash
    send = TestApprovalAnywhere.send
    events = TestApprovalAnywhere.events
    issues_approved = TestApprovalAnywhere.issues_approved
    LINE = "approval not recorded: negated or quoted"
    SAMPLES = {
        "negation: not": "not {A}", "negation: no": "no {A}", "negation: never": "never {A}", "negation: n't": "we haven't, isn't {A}",
        "negation: do not": "do not {A}", "negation: did not": "did not {A}", "negation: have not": "have not {A}",
        "negation: has not": "has not {A}", "negation: cannot": "cannot {A}", "negation: without": "without {A}", "negation: not yet": "not yet {A}",
        "quote: > line": "  > {A}", "quote: code span": "see `{A}` ok", "quote: fenced block": "```\n{A}\n```",
        "quote: straight double quotes": 'she wrote "{A}" once', "quote: curly double quotes": "she wrote \u201c{A}\u201d once"}

    def text(self, member):
        return self.SAMPLES[member].replace("{A}", "Approved at %s" % self.h7)

    def check_member(self, member):
        text = self.text(member)
        module = sb.load_module("plan_approval")
        test = dict(module.REFUSALS)[member]
        self.assertTrue(test(text, text.index("Approved")), member)
        before = len(self.events("plan.approval_negated_or_quoted"))
        err = self.send(text)
        self.assertEqual(self.events(), [], member)
        self.assertEqual(err.count(self.LINE), 1, err)
        self.assertEqual(len(self.events("plan.approval_negated_or_quoted")), before + 1)
        self.assertEqual([c for c in self.gh.calls if "comments" in c[2]], [], member)      # a refused form reads no issue

    def test_the_members_are_derived_from_the_code_and_each_has_a_sample(self):
        module = sb.load_module("plan_approval")
        names = [name for name, _ in module.REFUSALS]
        self.assertEqual(sorted(names), sorted(self.SAMPLES), "a member without a test (or a test without a member)")

    def test_every_member_is_refused_once_and_records_nothing(self):
        for member in [name for name, _ in sb.load_module("plan_approval").REFUSALS]:
            with self.subTest(member=member):
                self.check_member(member)

    def test_every_member_mutant_is_caught(self):
        module = sb.load_module("plan_approval")
        for member, _ in list(module.REFUSALS):
            with self.subTest(member=member):
                mutant = [(n, (lambda text, pos: False) if n == member else t) for n, t in module.REFUSALS]
                with mock.patch.object(module, "REFUSALS", mutant):
                    with self.assertRaises(AssertionError, msg=member):
                        self.check_member(member)

    def test_the_window_does_not_stop_at_a_sentence_and_is_five_words(self):
        err = self.send("No issues found. Approved at %s" % self.h7)       # the documented false refusal
        self.assertEqual(self.events(), [])
        self.assertEqual(err.count(self.LINE), 1, err)
        self.send("not a b c d e Approved at %s" % self.h7)                  # 5 words between the negation and the form: out of the window? it is the 6th word back
        self.assertEqual(len(self.events()), 1)
        err = self.send("not\nApproved at %s" % self.h7)                    # another line: not the same line
        self.assertNotIn(self.LINE, err)

    def test_a_clean_form_in_the_same_message_still_records_whichever_comes_first(self):
        err = self.send("> Approved at %s\nApproved at %s #8" % (self.h8, self.h7))
        self.assertEqual(self.issues_approved(), [("acme/fleet#7", self.h7)])
        self.assertEqual(err.count(self.LINE), 1, err)
        err = self.send("Approved at %s\n> Approved at %s" % (self.h8, self.h7), on=8)     # the clean one first
        self.assertEqual(self.issues_approved(), [("acme/fleet#7", self.h7), ("acme/fleet#8", self.h8)])
        self.assertEqual(err.count(self.LINE), 1, err)

    def test_combinations_are_refused(self):
        for text in ('> not Approved at %s' % self.h7, '"never ' + "Approved at %s\"" % self.h7, "`no` %s" % ("Approved at %s" % self.h7),
                     'he said "ok" and did not Approved at %s' % self.h7, '"x" without Approved at %s' % self.h7):
            err = self.send(text)
            self.assertEqual(err.count(self.LINE), 1, (text, err))
        self.assertEqual(self.events(), [])

    def test_the_documentation_states_the_refusals(self):
        text = (BIN.parent / "docs" / "switchboard.md").read_text()
        section = text[text.index("**An approval is checked when it is sent (#951)"):]
        section = section[:section.index("\n\n")]
        for words in ("approval not recorded: negated or quoted", "5 words", "No issues found. Approved at sha256:", "false refusal", "fenced code block"):
            self.assertIn(words, section)


class TestApprovalCheck(Base):
    """#951: `Approved at sha256:X` is recorded only for the plan's current hash and the issue's current Done-when."""

    def setUp(self):
        super().setUp()
        self.world = World(self, agents=("platform", "coder"))
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": FAKE_GH, "intent_repo": FAKE_REPO})

    def send(self, text, issues=None, comments=None, down=False):
        issues = issues if issues is not None else {7: {"done_when": APPROVAL_DW}}
        gh = ApprovalGH(issues, comments if comments is not None else {7: [plan_body()]}, down)
        self.gh = gh

        def runner(argv, **kwargs):
            return gh(argv, **kwargs) if argv[0] == FAKE_GH else self.world.route(argv, **kwargs)
        with captured() as (out, err):
            code = sb.main(["send", "--from", "cos", "--issue", "7", "platform", text], runner=runner, now=self.world.clock.now,
                           wait=lambda sock, seconds: False, socket_call=self.world.herdr.socket)
        return code, err.getvalue()

    def approved(self):
        return [e for e in self.world.audit() if e["event"] == "plan.approved"]

    def delivered(self):
        return len(self.world.admissions("platform"))

    def current(self, body=None):
        return sb.plan_check.plan_hash(body or plan_body())

    def test_current_hash_and_equal_clauses_is_recorded_with_both_hashes(self):
        code, err = self.send("Approved at %s" % self.current())
        self.assertEqual(code, 0, err)
        self.assertNotIn("approval not recorded", err)
        self.assertEqual(self.delivered(), 1)
        (event,) = self.approved()
        self.assertEqual(event["detail"]["plan_hash"], self.current())
        self.assertRegex(event["detail"]["done_when_hash"], r"^sha256:[0-9a-f]{64}$")
        self.assertNotEqual(event["detail"]["done_when_hash"], event["detail"]["plan_hash"])

    def refused(self, text, **kw):
        code, err = self.send(text, **kw)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.approved(), [])
        self.assertEqual(self.delivered(), 1)
        self.assertEqual(err.count("approval not recorded"), 1, err)
        self.assertEqual([c for c in self.gh.calls if c[2:3] and "--method" in c], [])
        return err

    def test_a_stale_hash_is_refused_with_the_current_hash(self):
        err = self.refused("Approved at %s" % self.current(plan_body(extra="older")))
        self.assertRegex(err, r"the plan has changed \(current sha256:[0-9a-f]{64}\)")

    def test_clauses_that_differ_from_the_done_when_are_refused(self):
        err = self.refused("Approved at %s" % self.current(), issues={7: {"done_when": "(1) first clause is stated here (2) a changed second clause"}})
        self.assertIn("Done-when", err)

    def test_no_done_when_anywhere_is_refused_with_its_own_reason(self):
        err = self.refused("Approved at %s" % self.current(), issues={7: {}})
        self.assertIn("there is no Done-when on the issue or its ask", err)
        self.assertRegex(err, r"\(current sha256:[0-9a-f]{64}\)")

    def test_a_plan_with_no_clauses_block_is_refused_with_its_own_reason(self):
        body = "## Plan (scenarios)\n\nsize: S\n\nno clauses block here\n"
        err = self.refused("Approved at %s" % self.current(body), comments={7: [body]})
        self.assertIn("the plan declares no clauses block", err)
        self.assertNotIn("no longer equal", err)

    def test_an_ask_done_when_is_used_when_the_issue_has_none(self):
        issues = {7: {"parent": 6}, 6: {"done_when": APPROVAL_DW, "parent": 5}, 5: {}}
        gh_issues = dict(issues)
        code, err = self.send("Approved at %s" % self.current(), issues=gh_issues)
        self.assertEqual(len(self.approved()), 1, err)
        self.world.audit_path.unlink()
        self.world.v2.admissions = lambda sid, _o=self.world.v2.admissions: _o(sid)[1:]
        gh_issues[6] = {"done_when": "(1) first clause is stated here (2) changed", "parent": 5}
        self.refused("Approved at %s" % self.current(), issues=gh_issues)

    def test_two_plan_comments_are_refused(self):
        newer = plan_body(extra="newer")
        err = self.refused("Approved at %s" % self.current(newer), comments={7: [plan_body(), newer]})
        self.assertIn("2 plan comments", err)

    def test_an_unreadable_issue_is_not_recorded_and_the_message_is_delivered(self):
        self.refused("Approved at %s" % self.current(), down=True)

    def test_a_prefix_never_approves(self):
        err = self.refused("Approved at sha256:%s" % self.current()[7:15])
        self.assertIn("full 64-character hash", err)

    def test_a_message_without_an_approval_reads_nothing(self):
        for text in ("hello",):
            code, err = self.send(text)
            self.assertEqual(code, 0, err)
            self.assertEqual(err.count("\n"), 1, err)
            self.assertNotIn("approval", err)
            self.assertEqual([c for c in self.gh.calls if "comments" in c[2]], [], text)   # the message path's own intent reads stay; the check adds none
        self.assertEqual(self.approved(), [])

    def test_an_approval_inside_a_sentence_is_recorded(self):
        code, err = self.send("I Approved at %s" % self.current())
        self.assertEqual(code, 0, err)
        (event,) = self.approved()
        self.assertEqual(event["detail"]["plan_hash"], self.current())

    def test_a_sentence_approval_of_no_current_plan_records_nothing_and_says_so_once(self):
        code, err = self.send("I Approved at sha256:%s" % ("a" * 64))
        self.assertEqual(code, 0, err)
        self.assertEqual(self.approved(), [])
        self.assertEqual(err.count("approval for no current plan"), 1, err)

    def test_the_documentation_shows_the_check_and_every_answer(self):
        text = (BIN.parent / "docs" / "switchboard.md").read_text()
        self.assertEqual(text.count("#951"), 1)
        section = text[text.index("#951"):]
        section = section[:section.index("\n\n")] if "\n\n" in section else section
        for answer in ("the plan has changed", "the plan's clauses no longer equal the current Done-when", "plan comments", "full 64-character hash",
                       "could not be read", "approval not recorded"):
            self.assertIn(answer, " ".join(section.split()))


class ActingCase(IntentCase):
    """A Chief of Staff on ask 5 with a background subagent on ask 2, a fake GitHub, and a fake Jev."""

    MODE = "act"

    def setUp(self):
        super().setUp()
        self.config = {"gh": FAKE_GH, "intent_repo": FAKE_REPO, "jev": {"replay": "/fake/replay.json"},
                       "classifier_mode": self.MODE}
        self.world = World(self, agents=(), config=self.config, state=self.home / "acting")
        self.gh = FakeGH(self.ISSUES, {1}, self.world.clock)
        self.reader = sb.IntentReader(FAKE_GH, FAKE_REPO, self.gh, self.world.clock.now, 5)
        self.world.intents = self.reader
        self.cos = self.world.add_agent("cos", fleet={"role": "chief-of-staff", "issue": 5})
        self.world.add_agent("cos-2", fleet={"role": "cos-subagent", "reports_to": "cos", "issue": 2})
        self.answer = "new"
        self.world.engine = self.world.new_engine()
        self.use_jev(self.world.engine)

    def use_jev(self, engine):
        self.jev = engine.jev = FakeJev(lambda state, questions: confident(
            self.answer, 0.95, tuple(questions[sb.CLASSIFY_ID]["criteria"])))

    def restart(self):
        self.world.engine = self.world.new_engine()
        self.use_jev(self.world.engine)

    def work(self, lasts=60, steps=6):
        self.world.v2.start_turn(self.cos, "fleet task", fleet=True, lasts=lasts, steps=steps)

    def say(self, text):
        self.world.v2.start_turn(self.cos, text, fleet=False)

    def passes(self, count=1):
        for _ in range(count):
            self.world.engine.run_pass()
            self.world.tick(5)

    def decorations(self):
        return [a for a in self.world.admissions("cos") if any(k.startswith("decoration:") for k in a["keys"])]

    def decision_entries(self):
        return [e for e in self.world.audit() if e["event"] == "foreground.decision"]


class TestActingClassifier(ActingCase):
    def test_new_while_busy_hands_off_first_as_a_note(self):
        self.work()
        self.say("Also, the billing export?")
        self.passes(3)
        (note,) = self.decorations()
        self.assertEqual((note["resume"], note["delivery"]), (False, "steer"))
        yours = [m for m in self.world.v2.sessions[self.cos]["messages"]
                 if m["type"] == "user" and m["text"] == "Also, the billing export?"]
        self.assertEqual(note["keys"], ["decoration:%s:%s" % (self.cos, yours[0]["id"])])
        self.assertIn("fleet-switchboard handoff --issue 5 --brief-file -", note["text"])
        self.assertIn("Another ask", note["text"])
        self.assertIsNotNone(note["delivered_at"], "a note rides into the running turn at its next step")

    def test_it_is_delivered_once_however_many_passes_follow(self):
        self.work()
        self.say("Also, the billing export?")
        self.passes(8)
        self.assertEqual(len(self.decorations()), 1)
        self.assertEqual(len(self.jev.calls), 1)

    def test_new_while_idle_adds_nothing(self):
        self.world.v2.sessions[self.world.sessions["cos-2"]]["metadata"]["fleet"].pop("issue")
        self.say("Also, the billing export?")
        self.passes(3)
        self.assertEqual(self.jev.calls, [], "idle and no other ask: nothing to choose between")
        self.world.v2.sessions[self.world.sessions["cos-2"]]["metadata"]["fleet"]["issue"] = 2
        self.world.tick(30)
        self.say("And the billing export again?")
        self.passes(3)
        self.assertEqual(len(self.jev.calls), 1)
        self.assertEqual(self.world.admissions("cos"), [])
        self.assertEqual(self.decision_entries()[-1]["detail"]["decoration"], None)

    def test_current_adds_nothing(self):
        self.answer = "current"
        self.work()
        self.say("How is it going?")
        self.passes(3)
        self.assertEqual(self.world.admissions("cos"), [])
        self.assertEqual(self.decision_entries()[0]["detail"]["decoration"], None)

    def test_unsure_and_unreachable_add_nothing(self):
        self.jev.rule = lambda state, questions: {sb.CLASSIFY_ID: choice_answer("new", {"current": 0.3, "2": 0.3, "new": 0.4})}
        self.work()
        self.say("Something vague")
        self.passes(2)
        self.assertEqual(self.world.admissions("cos"), [])
        self.assertEqual(self.decision_entries()[0]["detail"]["choice"], "current")
        self.jev.rule = "unreachable"
        self.world.tick(5)
        self.say("Another vague thing")
        self.passes(2)
        self.assertEqual(self.world.admissions("cos"), [])
        self.assertEqual(len(self.decision_entries()), 2)

    def test_an_ask_with_an_owner_names_the_ask_the_owner_and_the_command(self):
        self.answer = "2"
        self.work()
        self.say("The agents still fail on staging")
        self.passes(3)
        (note,) = self.decorations()
        self.assertIn("This is about ask 2 (Intent: Fix the agents).", note["text"])
        self.assertIn("cos-2 is working on it in the background.", note["text"])
        self.assertIn('fleet-switchboard send cos-2 --issue 2 "..."', note["text"])
        self.assertIn("Then continue with what you were doing.", note["text"])
        self.assertIn("Ask #2 Intent: Fix the agents", note["text"], "grouped under the ask's own Intent lines")
        self.assertIn("Done when: both answer", note["text"])

    def test_an_owned_ask_is_decorated_when_idle_too(self):
        self.answer = "2"
        self.say("The agents still fail on staging")
        self.passes(3)
        self.assertEqual(len(self.decorations()), 1)

    def test_the_doc_s_decoration_wording_is_what_is_sent(self):
        doc = (REPO / "docs" / "switchboard.md").read_text()
        block = doc.split("#### Decorate: work that already has an owner", 1)[1].split("```text\n", 1)[1].split("```", 1)[0]
        wanted = " ".join(block.split())
        ask = {"issue": 615, "owner": "cos-615", "intent": 'fix the project agents that show "Agent unavailable"'}
        self.assertEqual("[switchboard] " + " ".join(sb.owned_ask_text(ask).split()), wanted)

    def test_without_github_the_decoration_still_names_the_owner(self):
        self.answer = "2"
        self.gh.down = True
        self.reader.invalidate(2)
        self.reader.invalidate(5)
        self.say("The agents still fail on staging")
        self.passes(3)
        (note,) = self.decorations()
        self.assertIn("cos-2 is working on it", note["text"])
        self.assertNotIn("(Intent:", note["text"])

    def test_a_decoration_is_never_a_wake_and_nothing_is_typed(self):
        self.work()
        self.say("Also, the billing export?")
        self.passes(3)
        self.assertEqual([c for c in self.world.model_calls("cos") if c["phase"] in ("turn_start", "after_reply")
                          and any(i["keys"] and i["keys"][0].startswith("decoration:") for i in c["inputs"])], [])
        self.assertEqual(self.world.herdr.typing_attempts, [])

    def test_only_a_chief_of_staff_is_decorated(self):
        self.world.v2.sessions[self.cos]["metadata"]["fleet"]["role"] = "orchestrator"
        self.work()
        self.say("Also, the billing export?")
        self.passes(3)
        self.assertEqual((self.jev.calls, self.world.admissions("cos")), ([], []))

    def test_the_decision_is_audited_and_the_classification_is_no_longer_marked_shadow(self):
        self.work()
        self.say("Also, the billing export?")
        self.passes(2)
        (decision,) = self.decision_entries()
        self.assertEqual((decision["detail"]["choice"], decision["detail"]["decoration"]), ("new", "handoff"))
        classify = [e for e in self.world.audit() if e["event"] == "classify"]
        self.assertFalse(classify[0]["detail"]["shadow"])
        options = classify[0]["detail"]["question"]["state"]["open_asks"]
        self.assertEqual([a["intent"] for a in options], ["Fix the agents"], "asks arrive with their Intent")

    def test_acting_does_not_need_shadow_judges(self):
        self.world.engine.config = dict(self.world.engine.config, shadow_judges=False)
        self.work()
        self.say("Also, the billing export?")
        self.passes(3)
        self.assertEqual(len(self.decorations()), 1)

    def test_the_no_classify_fault_switches_it_off_in_the_lab(self):
        os.environ[sb.FAULT_ENV] = "no-classify"
        self.work()
        self.say("Also, the billing export?")
        self.passes(3)
        self.assertEqual((self.jev.calls, self.world.admissions("cos")), ([], []))


class TestShadowModeStillActsOnNothing(ActingCase):
    MODE = "shadow"

    def test_the_same_new_message_adds_nothing_and_is_marked_shadow(self):
        self.work()
        self.say("Also, the billing export?")
        self.passes(4)
        self.assertEqual(len(self.jev.calls), 1)
        self.assertEqual(self.world.admissions("cos"), [])
        self.assertEqual(self.world.v2.writes, [])
        self.assertEqual(self.decision_entries(), [])
        self.assertTrue([e for e in self.world.audit() if e["event"] == "classify"][0]["detail"]["shadow"])

    def test_an_owned_ask_adds_nothing_in_shadow_mode_either(self):
        self.answer = "2"
        self.say("The agents still fail on staging")
        self.passes(3)
        self.assertEqual(self.world.admissions("cos"), [])


class TestDecorationIsAFact(ActingCase):
    def test_a_restart_classifies_once_more_and_the_transcript_stops_a_second_delivery(self):
        self.work()
        self.say("Also, the billing export?")
        self.passes(3)
        self.assertEqual(len(self.decorations()), 1)
        self.restart()
        self.passes(3)
        self.assertEqual(len(self.jev.calls), 1, "the new process classified the newest message once")
        self.assertEqual(len(self.decorations()), 1, "the key is in the transcript: never delivered again")
        self.assertEqual(len(self.world.v2.writes), 1)

    def test_the_same_state_gives_the_same_key_after_a_restart(self):
        self.work()
        self.say("Also, the billing export?")
        self.passes(1)
        first = [f.key for f in self.world.engine.collect_facts()[0]]
        self.restart()
        self.world.engine.discover(self.world.clock.now())
        self.world.engine.run_pass()
        second = [f.key for f in self.world.engine.collect_facts()[0]]
        self.assertEqual(first, second)
        self.assertEqual(len(first), 1)

    def test_the_crash_after_send_fault_does_not_double_deliver(self):
        self.work()
        self.say("Also, the billing export?")
        os.environ[sb.FAULT_ENV] = "crash-after-send"
        with self.assertRaises(sb.SimulatedCrash):
            self.world.engine.run_pass()
        os.environ[sb.FAULT_ENV] = ""
        self.restart()
        self.passes(3)
        self.assertEqual(len(self.decorations()), 1)

    def test_a_newer_message_replaces_a_decoration_nobody_has_received(self):
        self.work()
        self.say("Also, the billing export?")
        engine = self.world.engine
        engine.run_pass()
        source = sb.foreground_source(engine)
        first = [f.key for f in source()]
        self.world.tick(5)
        self.answer = "current"
        self.say("Never mind, how is it going?")
        self.assertEqual(source(), [], "the first message is no longer your newest")
        self.assertEqual(len(first), 1)

    def test_a_handoff_decoration_lapses_when_the_chief_of_staff_has_stopped_working(self):
        self.work(lasts=20, steps=2)
        self.say("Also, the billing export?")
        engine = self.world.engine
        engine.run_pass()
        self.assertEqual(len(sb.foreground_source(engine)()), 1)
        self.world.tick(30)
        engine.discover(self.world.clock.now())
        self.assertEqual(sb.foreground_source(engine)(), [], "idle: nothing is left to hand off")

    def test_a_decoration_lapses_with_the_engagement_window(self):
        self.work(lasts=2000, steps=2)
        self.say("Also, the billing export?")
        engine = self.world.engine
        engine.run_pass()
        self.assertEqual(len(sb.foreground_source(engine)()), 1)
        self.world.tick(11 * 60)
        engine.discover(self.world.clock.now())
        self.assertEqual(sb.foreground_source(engine)(), [])
        self.assertEqual(sb.foreground_source(engine).decisions, {})

    def test_it_is_a_batch_free_fact_for_the_chief_of_staff(self):
        self.work()
        self.say("Also, the billing export?")
        self.world.engine.run_pass()
        (found,) = sb.foreground_source(self.world.engine)()
        self.assertEqual((found.kind, found.recipient, found.batch), (sb.DECORATION, "cos", False))
        self.assertTrue(found.key.startswith("decoration:%s:msg_" % self.cos))

    def test_the_source_is_registered_and_the_engine_has_no_second_way_to_write(self):
        self.assertIsNotNone(sb.foreground_source(self.world.engine))
        source = switchboard_source()
        # the section runs on into the handoff part, where its closing marker now sits (S9: the PR 13 block that followed it moved to workers_report.py; the next marker in the entry is #96)
        section = (SWITCHBOARD.read_text().split("# PR 8: foreground and background", 1)[1].split("# ---- #96: a worker.stopped that would wake", 1)[0]
                   + (BIN / "switchboard" / "handoff.py").read_text().split("# Worker events, reminders", 1)[0])
        for forbidden in ("v2.synthetic(", "v2.prompt(", "herdr.agent_prompt"):
            self.assertNotIn(forbidden, section.split("def launch_agent")[0], forbidden)
        self.assertNotIn(".synthetic(", section)


class HandoffCase(IntentCase):
    BRIEF = ("Done so far: found that the staging config drops the project binding\n"
             "Next steps:\n1. patch the binding\n2. redeploy staging\nWatch out for: production is untouched\n")

    def setUp(self):
        super().setUp()
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": FAKE_GH, "intent_repo": FAKE_REPO})
        self.cos = self.world.add_agent("cos", fleet={"role": "chief-of-staff"})
        self.work = self.home / "work"
        self.work.mkdir()
        self.order = []
        os.environ["HERDR_PANE_ID"] = self.world.panes["cos"]

    def route(self, argv, **kwargs):
        if argv[0] == FAKE_GH:
            self.order.append("gh")
            return self.gh(argv, **kwargs)
        if argv[0] == FAKE_OPENCODE and argv[2:3] == ["session.create"]:
            self.order.append("session.create")
        return self.world.route(argv, **kwargs)

    def main(self, brief=None, *extra, issue="2"):
        path = self.home / "brief.md"
        path.write_text(self.BRIEF if brief is None else brief)
        with captured() as (out, err):
            code = sb.main(["handoff", "--issue", issue, "--brief-file", str(path), "--dir", str(self.work),
                            "--workspace", "w1"] + list(extra), runner=self.route, now=self.world.clock.now,
                           socket_call=self.world.herdr.socket)
        return code, out.getvalue(), err.getvalue()

    def comments(self):
        return self.gh.__dict__.get("comments", [])

    def subagents(self):
        return [s for s in self.world.v2.sessions.values()
                if (s["metadata"].get("fleet") or {}).get("role") == "cos-subagent"]

    def assertNothingWritten(self):
        self.assertEqual(self.comments(), [])
        self.assertEqual(self.subagents(), [])
        self.assertEqual([c for c in self.gh.calls if "--method" in c], [])


class TestSignedComments(HandoffCase):
    """The trial's agents share the user's GitHub account, so an agent's comment came back to it as a wake.
    A comment the switchboard posts is signed, and a signed comment is never an event."""

    def comment(self, body="Status: done", issue="2", *extra):
        path = self.home / "comment.md"
        path.write_text(body)
        with captured() as (out, err):
            code = sb.main(["comment", "--issue", issue, "--body-file", str(path)] + list(extra), runner=self.route,
                           now=self.world.clock.now, socket_call=self.world.herdr.socket)
        return code, out.getvalue(), err.getvalue()

    def test_the_comment_command_posts_as_the_caller_with_its_signature(self):
        code, out, err = self.comment("Status: complete.\nEvidence: curl returned 200.")
        self.assertEqual(code, 0, err)
        (posted,) = self.comments()
        self.assertEqual(posted["body"], "Status: complete.\nEvidence: curl returned 200.\n\n<!-- fleet-switchboard:from=cos -->")
        done = json.loads(out)
        self.assertEqual((done["issue"], done["author"]), (2, "cos"))
        self.assertTrue(done["comment"].startswith("https://"))

    def test_the_signature_is_invisible_html_and_names_the_agent_only(self):
        self.assertEqual(sb.fleet_mark("platform"), "<!-- fleet-switchboard:from=platform -->")
        self.assertEqual(sb.signed_by_fleet("text\n\n<!--fleet-switchboard:from=cos-2 -->"), "cos-2")
        for body in (None, 5, "", "a plain comment", "<!-- fleet-switchboard:from= -->", "<!-- other:from=cos -->",
                     "fleet-switchboard:from=cos"):
            self.assertIsNone(sb.signed_by_fleet(body), body)

    def test_it_needs_the_ask_repo_a_body_and_a_caller_who_is_a_fleet_agent(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": FAKE_GH})
        code, _, err = self.comment()
        self.assertNotEqual(code, 0)
        self.assertIn("intent_repo", err)
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": FAKE_GH, "intent_repo": FAKE_REPO})
        self.assertEqual(self.comments(), [])
        code, _, err = self.comment(body="   \n")
        self.assertNotEqual(code, 0)
        self.assertEqual(self.comments(), [])

    def test_whoami_prints_the_callers_fleet_name_and_fails_quietly_for_anyone_else(self):
        with captured() as (out, err):
            code = sb.main(["whoami"], runner=self.route, now=self.world.clock.now, socket_call=self.world.herdr.socket)
        self.assertEqual((code, out.getvalue().strip()), (0, "cos"))
        os.environ.pop("HERDR_PANE_ID")
        with captured() as (out, err):
            code = sb.main(["whoami"], runner=self.route, now=self.world.clock.now, socket_call=self.world.herdr.socket)
        self.assertNotEqual(code, 0)
        self.assertEqual(out.getvalue(), "")

    def test_a_comment_without_an_author_is_posted_as_it_is(self):
        engine = sb.build_engine(self.route, self.world.clock.now, "cli")[0]
        sb.post_ask_comment(engine, 2, "from a human tool")
        self.assertEqual(self.comments()[-1]["body"], "from a human tool")


class TestSignedCommentsAreNotEvents(Base):
    def setUp(self):
        super().setUp()
        self.rig = GithubRig(self, agents={"platform": {"role": "orchestrator", "charter": 1}})
        self.gh, self.hub = self.rig.gh, self.rig.hub
        self.gh.issue(1)
        self.gh.issue(12, parent=1)
        self.hub.tick()

    def test_a_signed_comment_is_dropped_from_the_webhook_and_an_unsigned_one_is_kept(self):
        self.gh.comment(12, "I finished.\n\n<!-- fleet-switchboard:from=platform -->", 5001)
        self.gh.comment(12, "A human note", 5002)
        self.assertEqual(sorted(f.key for f in self.hub.facts()), ["github.comment:5002"])

    def test_the_catch_up_read_drops_it_too_so_a_restart_does_not_bring_it_back(self):
        self.gh.comment(12, "I finished.\n\n<!-- fleet-switchboard:from=platform -->", 5001, forward=False)
        self.gh.comment(12, "A human note", 5002, forward=False)
        items, errors = self.hub.catch_up_items(GH_REPO, self.rig.world.clock.now())
        self.assertEqual(([i.key for i in items if i.kind == "github.comment"], errors), (["github.comment:5002"], []))

    def test_a_signed_review_is_dropped_as_well(self):
        review = {"id": 77, "state": "commented", "body": "ok\n\n<!-- fleet-switchboard:from=cos -->", "user": {"login": "x"}}
        self.assertIsNone(sb._review_item(GH_REPO, review, {"number": 5}, 0))
        self.assertIsNotNone(sb._review_item(GH_REPO, dict(review, body="ok"), {"number": 5}, 0))


class TestIgnoredAuthors(Base):
    """When the agents run as a bot account rather than as you, the author does say who wrote it."""

    def rig(self, ignore):
        rig = GithubRig(self, agents={"platform": {"role": "orchestrator", "charter": 1}},
                        config={"github_ignore_authors": ignore})
        rig.gh.issue(1)
        rig.gh.issue(12, parent=1)
        rig.hub.tick()
        return rig

    def test_events_by_an_ignored_author_are_not_delivered_and_the_audit_says_so(self):
        rig = self.rig(["Fleet-Bot"])
        rig.gh.comment(12, "from an agent", 5001, login="fleet-bot")
        rig.gh.comment(12, "from the human", 5002, login="you")
        self.assertEqual(sorted(f.key for f in rig.hub.facts()), ["github.comment:5002"])
        ignored = [e for e in rig.world.audit() if e["event"] == "github.ignored"]
        self.assertEqual(ignored[0]["detail"], {"keys": ["github.comment:5001"], "authors": ["fleet-bot"]})

    def test_with_nobody_ignored_every_author_is_delivered(self):
        rig = self.rig([])
        rig.gh.comment(12, "a", 5001, login="fleet-bot")
        self.assertEqual([f.key for f in rig.hub.facts()], ["github.comment:5001"])

    def test_the_setting_is_a_list_of_logins(self):
        base = {"opencode": None, "gh": "gh"}
        self.assertEqual(sb.validate_config(dict(base, github_ignore_authors=["a-b", "bot[bot]"]))["github_ignore_authors"],
                         ["a-b", "bot[bot]"])
        for bad in ("fleet-bot", [1], ["has space"], ["-x"], [""]):
            with self.subTest(value=bad), self.assertRaises(sb.ConfigError):
                sb.validate_config(dict(base, github_ignore_authors=bad))


class TestHandoff(HandoffCase):
    def test_it_posts_the_brief_once_launches_the_subagent_and_prints_one_json_line(self):
        code, out, err = self.main()
        self.assertEqual(code, 0, err)
        (comment,) = self.comments()
        self.assertEqual(comment["issue"], 2)
        self.assertEqual(comment["body"], "## Handoff: ask 2\nGoal: Fix the agents (Done when: both answer)\n"
                         "Done so far: found that the staging config drops the project binding\n"
                         "Next steps: 1. patch the binding\n2. redeploy staging\nWatch out for: production is untouched"
                         "\n\n<!-- fleet-switchboard:from=cos -->")
        (posted,) = [c for c in self.gh.calls if "--method" in c]
        self.assertEqual(posted, [FAKE_GH, "api", "repos/%s/issues/2/comments" % FAKE_REPO,
                                  "--method", "POST", "--input", "-"])
        (line,) = out.splitlines()
        done = json.loads(line)
        self.assertEqual((done["name"], done["role"], done["reports_to"], done["issue"]), ("cos-2", "cos-subagent", "cos", 2))
        self.assertTrue(done["comment"].startswith("https://"))
        self.assertTrue({"session", "pane", "tab"} <= set(done))

    def test_the_subagent_is_a_fleet_agent_for_the_ask_reporting_to_the_caller_in_its_own_tab(self):
        _, out, _ = self.main()
        done = json.loads(out)
        session = self.world.v2.sessions[done["session"]]
        self.assertEqual(session["metadata"], {"fleet": {"name": "cos-2", "role": "cos-subagent",
                                                         "reports_to": "cos", "issue": 2}})
        self.assertEqual((session["agent"], session["directory"]), ("cos-subagent", str(self.work)))
        method, params = self.world.herdr.socket_calls[0]
        self.assertEqual((method, params["workspace_id"]), ("layout.apply", "w1"))
        self.assertEqual(params["root"]["command"], [FAKE_OPENCODE, "-s", done["session"]])
        self.assertNotIn("focus", json.dumps(self.world.herdr.socket_calls).lower())

    def test_the_subagent_is_briefed_with_the_brief_and_told_how_to_report(self):
        _, out, _ = self.main()
        session = self.world.v2.sessions[json.loads(out)["session"]]
        (prompt,) = [m for m in session["messages"] if m["type"] == "user"]
        self.assertEqual(prompt["metadata"], {"fleet": {"from": "switchboard", "brief": True}})
        self.assertIn("## Handoff: ask 2\nGoal: Fix the agents (Done when: both answer)", prompt["text"])
        self.assertIn('fleet-switchboard send cos --issue 2 "..."', prompt["text"])

    def test_the_record_comes_before_the_launch_and_every_write_is_audited(self):
        self.main()
        self.assertLess(self.order.index("gh"), self.order.index("session.create"))
        events = [(e["event"], e["phase"]) for e in self.world.audit() if e["event"].startswith(("github.", "v2.session")) and e["event"] != "github.write"]   # #2260: the helper's own line is proved by TestGithubWriteAudit
        self.assertEqual(events[:2], [("github.comment", "intent"), ("github.comment", "result")])
        comment = [e for e in self.world.audit() if e["event"] == "github.comment"]
        self.assertEqual(comment[0]["detail"]["issue"], 2)
        self.assertNotIn("Next steps", json.dumps(comment), "the audit holds the size, not the brief")

    def test_nothing_is_typed(self):
        self.main()
        self.assertEqual(self.world.herdr.typing_attempts, [])
        for argv in self.world.herdr.calls:
            self.assertIn(argv[1:3], HERDR_ALLOWED)

    def test_the_goal_the_chief_of_staff_wrote_is_replaced_and_it_is_told(self):
        code, out, err = self.main("Goal: something else entirely\n" + self.BRIEF)
        self.assertEqual(code, 0)
        self.assertNotIn("something else entirely", self.comments()[0]["body"])
        self.assertIn("Goal line in your brief was replaced", err)
        self.assertNotIn("replaced_goal", out)

    def test_each_refusal_writes_nothing_at_all(self):
        refusals = [
            ("Next steps: x\n", {}, 2, "Done so far"),
            ("Done so far: x\n", {}, 2, "Next steps"),
            ("hello\n" + HandoffCase.BRIEF, {}, 2, "outside its sections"),
            (None, {"issue": "1"}, 2, "charter"),
            (None, {"issue": "99"}, 1, "not_found"),
            (None, {"extra": ("--name", "Not A Name")}, 2, "name must match"),
        ]
        for brief, kwargs, code, words in refusals:
            with self.subTest(words=words):
                extra = kwargs.get("extra", ())
                got, _, err = self.main(brief, *extra, issue=kwargs.get("issue", "2"))
                self.assertEqual((got, words in err), (code, True), err)
                self.assertNothingWritten()

    def test_a_closed_ask_and_a_name_in_use_are_refused_before_anything_is_written(self):
        self.gh.issues[2]["state"] = "closed"
        self.reader.invalidate(2)
        code, _, err = self.main()
        self.assertEqual((code, "closed" in err), (2, True))
        self.assertNothingWritten()
        self.gh.issues[2]["state"] = "open"
        self.reader.invalidate(2)
        self.world.add_agent("cos-2", fleet={"role": "cos-subagent", "issue": 2})
        before = len(self.world.v2.sessions)
        code, _, err = self.main()
        self.assertEqual((code, "already runs" in err), (2, True))
        self.assertEqual((self.comments(), len(self.world.v2.sessions)), ([], before))

    def test_without_an_ask_repo_it_says_what_to_set(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        code, _, err = self.main()
        self.assertEqual((code, "intent_repo" in err), (2, True))
        self.assertNothingWritten()

    def test_a_github_that_cannot_post_stops_before_any_subagent_exists(self):
        original = self.gh.post_comment
        self.gh.post_comment = lambda argv, kwargs: subprocess.CompletedProcess(argv, 1, "", "gh: boom\n")
        before = len(self.world.v2.sessions)
        code, _, err = self.main()
        self.gh.post_comment = original
        self.assertEqual(code, 1)
        self.assertIn("boom", err)
        self.assertEqual(len(self.world.v2.sessions), before)

    def test_a_launch_that_fails_after_the_comment_says_the_brief_was_posted(self):
        self.world.herdr.launch_mode = "shell"
        engine = self.world.new_engine("cli")
        with self.assertRaises(sb.LaunchError) as caught:
            sb.handoff_ask(engine, "cos", 2, self.BRIEF, directory=str(self.work), workspace="w1", patience=3,
                           sleep=lambda seconds: self.world.tick(seconds))
        self.assertIn("the brief was posted on ask #2", str(caught.exception))
        self.assertEqual(len(self.comments()), 1)
        self.assertEqual(len(self.world.herdr.closed), 1, "the pane it opened is closed again")

    def test_it_needs_a_caller_it_can_identify(self):
        os.environ.pop("HERDR_PANE_ID")
        code, _, err = self.main()
        self.assertEqual((code, "HERDR_PANE_ID" in err), (1, True))
        self.assertNothingWritten()

    def test_the_brief_can_come_from_standard_input(self):
        with mock.patch.object(sys, "stdin", io.StringIO(self.BRIEF)):
            with captured() as (out, err):
                code = sb.main(["handoff", "--issue", "2", "--brief-file", "-", "--dir", str(self.work),
                                "--workspace", "w1"], runner=self.route, now=self.world.clock.now,
                               socket_call=self.world.herdr.socket)
        self.assertEqual(code, 0, err.getvalue())
        self.assertEqual(len(self.comments()), 1)

    def test_an_empty_brief_is_refused(self):
        code, _, err = self.main("   \n")
        self.assertEqual((code, "empty" in err), (1, True))
        self.assertNothingWritten()

    def test_the_handoff_is_the_only_github_write_and_the_reader_stays_read_only(self):
        self.main()
        writes = [c for c in self.gh.calls if len(c) != 3]
        self.assertEqual(len(writes), 1)
        self.assertNotRegex(class_source("IntentReader"), r"\"(-X|-f|-F|--method|--input|--field)\"")
        source = switchboard_source()
        # the handoff comment, (PR 17) `write_issue_body` and (PR 18) `_gh_write`: labels and comments
        # (#1123) plus ONE site in `_review_api`, the shared helper of `review post` and `review dismiss`: their writes (a review, a dismissal) are deliberate and the only ones added;
        # the reader code (IntentReader, checked above, and checkout/measure) stays read-only
        # #2260: no count of write sites is pinned; TestGithubWriteAudit finds each write by its shape and requires it to go through the audit helper
        # the sites are named by where they live, not counted: a new file that writes has to be named here on purpose (`comment --edit`, #1714, is the signed edit of one's own comment: agents_verify.gh_call)
        holders = sorted(p.name for p in SWITCHBOARD_SOURCE_FILES if '"--method"' in p.read_text())
        self.assertEqual(holders, ["agents_verify.py", "fleet-switchboard", "handoff.py"])
        # the exact count was removed: a pinned count, and it never proved auditing; that every write is audited is ask #2260
        self.assertEqual(len(re.findall(r"_review_api\([^)]*\"(?:POST|PUT)\"", source)), 2)   # the post (the verdict and its own-account fallback share one call site, the event is a variable) and the dismissal: each goes through the helper

