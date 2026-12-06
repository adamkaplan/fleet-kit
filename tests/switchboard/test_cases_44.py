"""Test classes moved out of bin/test-switchboard (text unchanged): cases_44."""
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


class TestTriage(Base):
    COS, USER = "osuser:awaiting-cos", "osuser:awaiting-user"

    def setUp(self):
        super().setUp()
        self.world = World(self, agents=(), config={"github_repos": ["acme/api"]})
        self.world.add_agent("cos", fleet={"role": "chief-of-staff"})
        self.world.add_agent("orch", fleet={"role": "orchestrator", "charter": 1, "repo": "acme/api"})
        self.hub = FakeTriageHub()
        self.engine = self.world.engine
        self.engine.hub = self.hub
        self.prs, self.pr_calls = {}, []       # number -> `gh pr view` JSON for the PRs a test describes
        self.engine.gh_runner = self.pr_runner
        self.engine.config["awaiting_label"], self.engine.config["awaiting_cos_label"] = self.USER, self.COS
        self.engine.config["triage"] = dict(sb.TRIAGE_DEFAULTS, repos=["acme/api"], our_logins=["bot"])
        self.engine.discover(self.world.clock.now())
        self.now = self.world.clock.now()
        self.hub.open["acme/api"] = {}

    def pr_runner(self, argv, **kwargs):
        self.pr_calls.append(argv)
        number = int(argv[3])
        text = self.prs.get(number) or captain_pr(body="plain", head=TRI_HEAD_A, author="bot", comments=(), labels=[],
                                                   commits=[{"committedDate": sb.iso(self.world.clock.now() - 40 * 3600)}])
        return subprocess.CompletedProcess(argv, 0, text, "")

    def describe_pr(self, number, hours_old=7, reviews=(), comments=(), head=TRI_HEAD_A, pushed_hours_ago=None, body="plain", labels=()):
        pushed = self.world.clock.now() - (hours_old if pushed_hours_ago is None else pushed_hours_ago) * 3600
        self.prs[number] = captain_pr(body=body, head=head, reviews=list(reviews), author="bot", comments=list(comments),
                                      labels=[{"name": n} for n in labels], commits=[{"committedDate": sb.iso(pushed)}])

    def add(self, number, **kw):
        self.hub.open["acme/api"][number] = tri_issue(self.world.clock.now(), number, **kw)

    def comment(self, number, body, hours_ago=1.0):
        self.hub.comments.setdefault("acme/api", []).append(tri_comment(self.world.clock.now(), number, body, hours_ago))

    LIVE = "bot:awaiting-live"

    def timeline(self, number, label_days=None, comment_days=None, extra=(), name=None):
        """The timeline of an issue (#576): the label set `label_days` ago, a comment `comment_days` ago; `extra` events come first (older)."""
        now, events = self.world.clock.now(), list(extra)
        if label_days is not None:
            events.append({"id": 900 + number, "event": "labeled", "label": {"name": name or self.LIVE}, "created_at": sb.iso(now - label_days * 86400)})
        if comment_days is not None:
            events.append({"event": "commented", "created_at": sb.iso(now - comment_days * 86400)})
        self.hub.timelines[("acme/api", number)] = events

    def go(self, decisions=(), passes=10, errors=(), **cfg):
        self.engine.config["triage"].update(cfg)
        for _ in range(passes):
            self.world.tick(1)
            sb.decisions_from_notices(self.engine, self.world.clock.now())               # the REAL notice reader marks its input, as in every pass
            sb.triage_pass(self.engine, list(decisions), self.world.clock.now(), errors)

    def found(self):
        rows = [e for e in self.world.audit() if e["event"] == "triage.finding"]
        return sorted({(e["detail"]["rule"], e["detail"]["ref"]) for e in rows})

    def only(self, rule):
        return [ref for r, ref in self.found() if r == rule]

    def charter(self):
        self.add(1, created=30, updated=0.1, labels=["x:orchestrator", "kind"], assignees=["bot"], body="## Decision required\nx")
        self.add(2, created=20, updated=0.1, parent=1, labels=["kind"], body="Next: go")

    def test_t1_and_t11_wait_while_the_fleet_was_not_read_whole_and_come_back_with_a_whole_one(self):
        self.charter()
        self.add(10, created=2, labels=["kind"])                         # no assignee, no chain: T1 once the fleet is known
        with mock.patch.object(self.engine.herdr, "agent_list", side_effect=sb.HerdrError("down")):
            self.engine.discover(self.world.clock.now())                 # the REAL discovery, herdr unreachable
        self.assertFalse(sb.whole(self.engine, "agents")[0])
        self.go(passes=3)
        self.assertEqual(self.only("T1"), [])                            # no owner is no evidence from a partial fleet
        self.assertIn("whole.skipped", [e["event"] for e in self.world.audit()])
        self.engine.discover(self.world.clock.now())
        self.go(passes=3)
        self.assertEqual(self.only("T1"), ["acme/api#10"])               # the genuine finding

    def test_t1_and_t11_records_survive_the_prune_while_the_fleet_is_not_whole_and_go_with_a_whole_pass(self):
        self.charter()
        self.add(10, created=2, labels=["kind"])
        self.engine.discover(self.world.clock.now())
        self.go(passes=3, enabled=True)
        self.assertIn("T1 acme/api#10", self.engine.triage.seen)                     # listed once: the record exists
        with mock.patch.object(self.engine.herdr, "agent_list", side_effect=sb.HerdrError("down")):
            self.engine.discover(self.world.clock.now())
        self.go(passes=3)
        self.assertIn("T1 acme/api#10", self.engine.triage.seen)                     # its candidate was dropped, its record kept
        self.engine.discover(self.world.clock.now())
        self.go(passes=2)
        self.assertIn("T1 acme/api#10", self.engine.triage.seen)                     # whole and still a finding: not new again
        self.add(10, created=2, labels=["kind"], assignees=["bot"])                  # it is owned now
        self.world.tick(sb.TRIAGE_TTL + 1)                                           # the cached list expires
        self.go(passes=2)
        self.assertNotIn("T1 acme/api#10", self.engine.triage.seen)                  # a whole pass without it: pruned

    def test_the_per_repository_marks_follow_the_real_unit_reads_and_the_records_wait_for_all_of_them(self):
        self.charter()
        self.add(10, created=2, labels=["kind"])
        self.engine.discover(self.world.clock.now())
        self.go(passes=3, enabled=True)
        names = ["issues", "comments", "merged", "closed"]
        self.assertEqual([sb.whole(self.engine, "%s:acme/api" % n)[0] for n in names], [True] * 4)
        self.assertIn("T1 acme/api#10", self.engine.triage.seen)
        self.hub.unreadable.add("acme/api")                                          # every read of the repository fails now
        self.world.tick(sb.TRIAGE_TTL + 1)
        self.go(passes=2)
        self.assertEqual([sb.whole(self.engine, "%s:acme/api" % n)[0] for n in names], [False] * 4)
        self.assertIn("T1 acme/api#10", self.engine.triage.seen)                     # kept
        self.hub.unreadable.discard("acme/api")
        self.world.tick(sb.TRIAGE_TTL + 1)
        self.go(passes=3)
        self.assertEqual([sb.whole(self.engine, "%s:acme/api" % n)[0] for n in names], [True] * 4)

    def test_the_once_only_parked_flag_survives_the_prune_while_the_issue_list_is_not_whole_and_goes_with_a_whole_pass(self):
        self.charter()
        self.add(152, created=5, updated=4, labels=["osuser:parked"], body="parked, see later")   # a park with no valid date
        self.engine.discover(self.world.clock.now())
        self.go(passes=3, enabled=True)
        self.assertIn("PARKED acme/api#152", self.engine.triage.seen)                # flagged once: the record exists
        self.hub.unreadable.add("acme/api")
        self.world.tick(sb.TRIAGE_TTL + 1)
        self.go(passes=2)
        self.assertFalse(sb.whole(self.engine, "issues:acme/api")[0])
        self.assertIn("PARKED acme/api#152", self.engine.triage.seen)                # the issue list was not whole: kept
        self.hub.unreadable.discard("acme/api")
        del self.hub.open["acme/api"][152]                                           # it left: a whole pass without it
        self.world.tick(max(sb.TRIAGE_TTL, sb.TRIAGE_UNREADABLE_RETRY) + 1)
        self.go(passes=10)                                                           # every input is read whole again
        self.assertNotIn("PARKED acme/api#152", self.engine.triage.seen)

    def test_each_rules_input_value_is_the_unit_its_candidates_are_read_from(self):
        """A restart whose partial reads miss ONE kind of unit: the records of the rules that read that unit are kept, so the table's
        values cannot drift from the reads (changing one rule's input makes its record be forgotten here)."""
        self.charter()
        self.add(30, created=9, updated=1.5, parent=1, labels=["kind"])                      # T3: an ask, quiet, no next step (reads comments)
        self.add(130, created=60, labels=["kind"])
        self.merged_pr(200, "Part of #130.")                                                 # T12 (reads merged)
        closed = tri_issue(self.now, 100, created=9, labels=[self.USER, "kind"], state="closed")
        self.hub.closed["acme/api"] = {self.USER: [closed]}                                  # T10 (reads closed)
        self.engine.discover(self.world.clock.now())
        self.go(passes=3, enabled=True)
        for key in ("T3 acme/api#30", "T12 acme/api#130", "T10 acme/api#100"):
            self.assertIn(key, self.engine.triage.seen, key)
        cases = [("T3 acme/api#30", "comments", "issues/comments", ["comments"]),
                 ("T12 acme/api#130", "merged", "/pulls?", ["merged"]),
                 ("T10 acme/api#100", "closed", "state=closed&labels", ["closed:" + self.USER, "closed:" + self.COS])]
        for key, name, fragment, units in cases:
            with self.subTest(key=key):
                for unit in units:
                    self.engine.triage.units.pop(("acme/api", unit), None)                    # not yet read in this process
                self.hub.fail = [fragment]
                self.world.tick(sb.TRIAGE_TTL + 1)
                self.go(passes=2)
                self.assertFalse(sb.whole(self.engine, "%s:acme/api" % name)[0])
                self.assertIn(key, self.engine.triage.seen)                                  # kept: its own unit was not read
                self.hub.fail = []
                self.world.tick(max(sb.TRIAGE_TTL, sb.TRIAGE_UNREADABLE_RETRY) + 1)
                self.go(passes=10)
                self.assertTrue(sb.whole(self.engine, "%s:acme/api" % name)[0])

    def test_t1_owner_missing_both_ways_and_the_grace_day(self):
        self.charter()
        self.add(10, created=2, labels=["kind"])                         # no assignee, no chain, ours (bot): T1
        self.add(11, created=2, labels=["kind"], assignees=["bot"])      # assigned
        self.add(12, created=0.5, labels=["kind"])                       # inside the grace day
        self.add(13, created=2, labels=["kind"], parent=2)               # a work item under an ask
        self.go()
        self.assertEqual(self.only("T1"), ["acme/api#10"])

    def test_t2_labels_per_repo_config_only(self):
        self.charter()
        self.add(20, created=2, assignees=["bot"], labels=["bug"])
        self.add(21, created=2, assignees=["bot"], labels=["kind"])
        self.go()
        self.assertEqual(self.only("T2"), [])                            # no required_labels config: nothing is guessed
        self.go(required_labels={"acme/api": ["kind"]})
        self.assertEqual(self.only("T2"), ["acme/api#20"])
        self.go(required_labels={"acme/api": [["kind", "bug"]]})        # alternatives satisfy a group
        self.assertEqual(self.only("T2"), ["acme/api#20"])               # (already audited today; 21 never)
        self.assertNotIn(("T2", "acme/api#21"), self.found())

    def test_t3_an_ask_is_quiet_after_one_day_others_after_three_and_a_next_step_clears_it(self):
        self.charter()
        self.add(30, created=9, updated=1.5, parent=1, labels=["kind"])                   # an ask, quiet 1.5d, no next step
        self.add(37, created=9, updated=0.5, parent=1, labels=["kind"])                   # an ask quiet only 12 hours
        self.add(31, created=9, updated=4, parent=1, labels=["kind"])                     # an ask with a next-step comment
        self.comment(31, "Next: wire the adapter")
        self.add(32, created=20, updated=4, assignees=["bot"], labels=["kind"])           # other issue quiet 4d
        self.add(33, created=20, updated=2, assignees=["bot"], labels=["kind"])           # other issue quiet 2d
        self.add(34, created=20, updated=15, assignees=["bot"], labels=["kind"], body="## Decision required\nx")
        self.add(35, created=20, updated=15, assignees=["bot"], labels=["kind", self.USER], body="x")
        self.add(36, created=20, updated=15, assignees=["bot"], labels=["kind"], body="- [ ] do it")
        self.go()
        self.assertEqual(self.only("T3"), ["acme/api#30", "acme/api#32"])
        self.assertNotIn(("T9", "acme/api#30"), self.found())                              # T3 takes precedence over T9

    def test_t3_a_parked_item_is_exempt_only_with_the_label_and_a_valid_future_date(self):
        self.charter()
        PARKED = "osuser:parked"
        quiet = dict(created=20, updated=15, assignees=["bot"])   # every one of these is a T3 unless parked
        self.add(60, labels=["kind", PARKED], body="Parked until: 2027-01-20", **quiet)          # parked: exempt
        self.add(61, labels=["kind", PARKED], body="Parked until: 2027-01-15", **quiet)          # today: parked through its end
        self.add(62, labels=["kind", PARKED], body="Parked until: 2027-01-14", **quiet)          # past: fires again
        self.add(63, labels=["kind", PARKED], body="no date here", **quiet)                      # no date: not parked
        self.add(64, labels=["kind", PARKED], body="Parked until: 2027-02-31", **quiet)          # impossible date
        self.add(65, labels=["kind", PARKED], body="Parked until: 20-1-2027", **quiet)           # malformed
        self.add(66, labels=["kind"], body="Parked until: 2027-01-20", **quiet)                  # the line without the label
        self.add(67, labels=["kind", PARKED], body="Parked until: 2027-01-20\nParked until: 2027-01-30", **quiet)  # two dates: not read
        self.add(68, labels=["kind", PARKED], body="> Parked until: 2027-01-20", **quiet)        # quoted: not a statement
        self.add(69, labels=["kind", PARKED, self.USER], body="Parked until: 2027-01-20", **quiet)  # owner-wait is never exempted by parking
        self.add(70, labels=["kind", PARKED], body="Parked until: 9999-12-31", **quiet)           # too far ahead: not a park
        self.add(71, labels=["kind", PARKED], body="Parked until: \uff12\uff10\uff12\uff17-\uff10\uff11-\uff12\uff10", **quiet)  # fullwidth digits
        self.add(72, labels=["kind", PARKED], body="intro\r\nParked until: 2027-01-20\r\n", **quiet)   # a CRLF body is read: parked
        self.add(73, labels=["kind", PARKED], body="Parked until: 2028-01-10", **quiet)          # 360 days ahead: parked
        self.go()
        self.assertEqual(self.only("T3"), ["acme/api#62", "acme/api#63", "acme/api#64", "acme/api#65", "acme/api#66", "acme/api#67", "acme/api#68", "acme/api#70", "acme/api#71"]); state = sb.triage_state(self.engine); self.assertEqual(state.reasons.get(("T3", "acme/api#67")), "two Parked until lines: keep one"); self.assertFalse({("T3", "acme/api#%d" % n) for n in (63, 64, 65)} & set(state.reasons)); self.assertIn("acme/api#67 T3 (two Parked until lines: keep one)", sb.triage_digest_text(state, 1, [("T3", "acme/api#67")], ["T3"], 0, []))

    def test_parked_needs_its_own_label_and_is_read_to_the_end_of_the_day(self):
        self.assertIsNone(sb.parked_until("Parked until: 2027-01-20", ["osuser:merge-captain"]))
        self.assertEqual(sb.parked_until("Parked until: 2027-01-20", ["osuser:parked"]), 1800489600.0)  # 2027-01-21T00:00Z: the day is parked through its end

    def test_labels_ensure_creates_the_parked_label(self):
        self.assertIn("parked", [k for k, _, _ in sb.LABEL_SPECS])
        self.assertTrue(sb.label_names({})["parked"].endswith(":parked"))

    def test_t5_and_t6_wait_two_days_and_only_for_a_whole_list(self):
        old = sb.iso(self.now - 3 * 86400)
        decisions = [{"id": "d1", "kind": "issue", "tier": "human", "repo": "acme/api", "ask": 50, "since": old},
                     {"id": "d2", "kind": "captain", "tier": "human", "repo": "acme/api", "number": 51, "since": old},
                     {"id": "d3", "kind": "issue", "tier": "human", "repo": "acme/api", "ask": 52,
                      "since": sb.iso(self.now - 3600)},
                     {"id": "d4", "kind": "issue", "tier": "cos", "repo": "acme/api", "ask": 53, "since": old}]
        self.go(decisions, errors=[{"source": "github", "error": "not read yet"}], passes=3)
        self.assertEqual(self.found(), [])                                                # an incomplete list is not judged
        self.go(decisions, passes=3)
        self.assertEqual((self.only("T5"), self.only("T6")), (["acme/api#50"], ["acme/api#51"]))

    def test_t5_fires_past_a_day_with_the_hours_in_its_evidence(self):
        decisions = [{"id": "d5", "kind": "issue", "tier": "human", "repo": "acme/api", "ask": 54,
                      "since": sb.iso(self.now - 30 * 3600)},
                     {"id": "d6", "kind": "issue", "tier": "human", "repo": "acme/api", "ask": 55,
                      "since": sb.iso(self.now - 20 * 3600)}]                 # 20 hours: not yet (#766)
        self.go(decisions, passes=2)
        self.assertEqual(self.only("T5"), ["acme/api#54"])
        row = [e for e in self.world.audit() if e["event"] == "triage.finding" and e["detail"]["rule"] == "T5"][0]
        self.assertGreaterEqual(row["detail"]["evidence"]["waiting_hours"], 30.0)

    def test_the_default_slas_are_the_approved_ones_and_fractions_validate(self):
        sla = sb.TRIAGE_SLA
        self.assertEqual((sla["t2_days"], sla["t3_ask_days"], sla["t3_other_days"], sla["t5_days"], sla["t11_days"]),
                         (1 / 24, 1, 3, 1, 1))
        self.assertEqual((sla["t1_days"], sla["t6_days"], sla["t7_ours_hours"], sla["t7_other_days"], sla["t8_days"],
                          sla["t9_days"]), (1, 2, 4, 2, 1, 3))                    # the others are unchanged
        base = {"opencode": FAKE_OPENCODE}
        got = sb.validate_config(dict(base, triage={"sla": {"t2_days": 0.5, "t5_days": 1 / 48}}))["triage"]["sla"]
        self.assertEqual((got["t2_days"], got["t5_days"]), (0.5, 1 / 48))
        with self.assertRaises(sb.ConfigError):
            sb.validate_config(dict(base, triage={"sla": {"t5_days": 0}}))

    def test_t7_is_about_our_prs_only_because_formal_reviews_are_not_in_the_data(self):
        self.charter()
        self.add(70, created=0.3, pr=True)                                    # ours, 7h: T7
        self.add(71, created=0.3, pr=True)
        self.comment(71, "Review of aaaaaaa: APPROVE", 2)
        self.add(72, created=0.3, pr=True, draft=True)
        self.add(73, created=0.1, pr=True)                                    # ours, 2.4h: too young
        self.add(74, created=0.3, pr=True, author="stranger")                 # theirs, 7h: not yet
        self.add(75, created=3, pr=True, author="stranger")                   # theirs, 3d: they use formal reviews, unseen
        self.go()
        self.assertEqual(self.only("T7"), ["acme/api#70"])
        self.assertEqual((self.only("OO"), [f for f in self.found() if f[1] == "acme/api#75"]), ([], []))   # not even a flag

    def test_the_t7_record_of_a_captain_pr_survives_while_the_decision_list_is_not_whole(self):
        self.charter()
        self.add(300, created=0.4, pr=True, body="MERGE: captain\nland it")         # ours, past the SLA, not in the decision list: T7
        self.describe_pr(300)
        sb.record_pr_notice(self.world.state, "acme/api", 300, "orch", "", self.now)
        self.engine.discover(self.world.clock.now())
        self.go(passes=3, enabled=True)
        self.assertIn("T7 acme/api#300", self.engine.triage.seen)
        self.go(passes=3, errors=[{"source": "github", "error": "not read yet"}])    # the list is not whole: a captain PR waits (never judged)
        self.assertEqual(self.only("T7"), ["acme/api#300"])                          # (the earlier finding)
        self.assertIn("T7 acme/api#300", self.engine.triage.seen)                    # its record is kept
        self.go(passes=3)                                                            # a whole list that still lacks it: still T7, not new

    def test_t7_shapes_formal_review_signed_comment_old_head_captain_and_plain(self):
        self.charter()
        for n in (200, 201, 202, 203, 204, 205, 206):
            self.add(n, created=0.4, pr=True)                                 # ours, ~9.6h old: all past the 4h SLA
        self.describe_pr(200, reviews=[("reviewer", "APPROVED", TRI_HEAD_A)])                      # formal review at the head
        self.describe_pr(201, comments=[("reviewer", "clean at " + TRI_HEAD_A)])                  # signed comment naming the head
        self.describe_pr(202, reviews=[("reviewer", "APPROVED", TRI_HEAD_B)], pushed_hours_ago=1)  # review at an OLD head, fresh push
        self.describe_pr(203, reviews=[("reviewer", "APPROVED", TRI_HEAD_B)], pushed_hours_ago=9)  # review at an OLD head, old push
        self.describe_pr(204, labels=["tester:merge-captain"])                               # a captain PR already in the list
        self.describe_pr(205)                                                                  # nobody reviewed it: fires
        self.describe_pr(206, body="MERGE: captain\nland it")                                  # the line without the label holds nothing: fires too
        for n in (200, 201, 202, 203, 204, 205, 206):                                               # our flow always notices
            sb.record_pr_notice(self.world.state, "acme/api", n, "orch", "", self.now)
        self.add(204, created=0.4, pr=True, labels=["tester:merge-captain"])
        decisions = [{"id": "pr:api#204", "kind": "captain", "tier": "cos", "repo": "acme/api", "number": 204,
                      "since": sb.iso(self.now)}]
        self.go(decisions)
        self.assertEqual(self.only("T7"), ["acme/api#203", "acme/api#205", "acme/api#206"])
        evidence = {e["detail"]["ref"]: e["detail"]["evidence"] for e in self.world.audit()
                    if e["event"] == "triage.finding" and e["detail"]["rule"] == "T7"}
        self.assertEqual(evidence["acme/api#203"]["review"], "review at an older head")
        self.assertGreaterEqual(evidence["acme/api#203"]["since_push_hours"], 9)
        self.assertNotIn("review", evidence["acme/api#205"])
        self.assertNotIn("notice", evidence["acme/api#205"])

    def test_with_no_notice_on_file_only_a_formal_review_counts_and_the_finding_says_so(self):
        self.charter()
        for n in (230, 231, 232):
            self.add(n, created=0.4, pr=True)
        self.describe_pr(230, comments=[("bot", "clean at " + TRI_HEAD_A)])                     # the author's own signed comment
        self.describe_pr(231, comments=[("reviewer", "clean at " + TRI_HEAD_A)])                # a reviewer's, but no notice
        self.describe_pr(232, reviews=[("reviewer", "APPROVED", TRI_HEAD_A)])                   # a formal review at the head
        self.go()
        self.assertEqual(self.only("T7"), ["acme/api#230", "acme/api#231"])
        evidence = {e["detail"]["ref"]: e["detail"]["evidence"] for e in self.world.audit()
                    if e["event"] == "triage.finding" and e["detail"]["rule"] == "T7"}
        self.assertEqual({e["notice"] for e in evidence.values()}, {"no notice on file"})

    def test_with_a_notice_a_different_signer_makes_it_reviewed_and_the_senders_own_comment_does_not(self):
        self.charter()
        self.add(240, created=0.4, pr=True)
        self.add(241, created=0.4, pr=True)
        self.describe_pr(240, comments=[("reviewer", "clean at " + TRI_HEAD_A)])
        self.describe_pr(241, comments=[("bot", "clean at " + TRI_HEAD_A)])
        for n in (240, 241):
            sb.record_pr_notice(self.world.state, "acme/api", n, "bot", "", self.now)
        self.go()
        self.assertEqual(self.only("T7"), ["acme/api#241"])                                     # 240 reviewed by another agent

    def test_a_signed_comment_from_the_notice_sender_or_the_author_is_not_a_review(self):
        self.charter()
        self.add(210, created=0.4, pr=True)
        self.describe_pr(210, comments=[("bot", "clean at " + TRI_HEAD_A), ("sender", "clean at " + TRI_HEAD_A)])
        sb.record_pr_notice(self.world.state, "acme/api", 210, "sender", "", self.now)
        self.go()
        self.assertEqual(self.only("T7"), ["acme/api#210"])

    def test_a_captain_pr_waits_while_the_decision_list_is_incomplete(self):
        self.charter()
        self.add(220, created=0.4, pr=True, labels=["tester:merge-captain"])
        self.describe_pr(220, labels=["tester:merge-captain"])
        self.go([], errors=[{"source": "github", "error": "not read yet"}], passes=4)
        self.assertEqual(self.only("T7"), [])
        self.go([], passes=4)
        self.assertEqual(self.only("T7"), ["acme/api#220"])        # a captain PR with no decision and no review: fires

    def test_t8_a_blocked_ask_and_t9_a_silent_ask(self):
        self.charter()
        self.add(80, created=9, updated=2, parent=1, labels=["kind", "blocked"], body="Next: x")
        self.add(81, created=9, updated=4, parent=1, labels=["kind"], body="Next: x")
        self.add(82, created=9, updated=0.5, parent=1, labels=["kind", "blocked"], body="Next: x")
        self.go()
        self.assertEqual((self.only("T8"), self.only("T9")), (["acme/api#80"], ["acme/api#81"]))

    def test_awaiting_live_label_silences_t3_t9_and_t12_and_only_that_label(self):
        self.charter()
        self.add(90, created=9, updated=4, parent=1, labels=["kind", "bot:awaiting-live"])    # an ask quiet 4d, waiting on a live event
        self.add(91, created=9, updated=4, parent=1, labels=["kind"])                         # the same ask without the label
        self.add(92, created=20, updated=4, assignees=["bot"], labels=["kind", "bot:awaiting-live"])
        self.add(93, created=20, updated=4, assignees=["bot"], labels=["kind"], body="Next: go")
        self.add(94, created=20, updated=4, assignees=["bot"], labels=["kind", "bot:awaiting-live"], body="Next: go")
        self.merged_pr(250, "Part of #93. Part of #94.")
        for n in (90, 92, 94):
            self.timeline(n, label_days=1)                                          # a fresh label (#576): quiet
        self.go()
        self.assertEqual(self.only("T3"), ["acme/api#91"])                  # T3 skips any awaiting label (pinned)
        self.assertNotIn(("T3", "acme/api#90"), self.found())
        self.assertNotIn(("T3", "acme/api#92"), self.found())
        self.assertEqual(self.only("T9"), [])                               # #90 is skipped; #91 is T3, which takes precedence
        self.assertEqual(self.only("T12"), ["acme/api#93"])                 # #94 waits on a live event

    def test_t9_fires_for_a_silent_ask_with_a_next_step_only_without_the_awaiting_live_label(self):
        self.charter()
        self.add(95, created=9, updated=4, parent=1, labels=["kind", "bot:awaiting-live"], body="Next: x")
        self.add(96, created=9, updated=4, parent=1, labels=["kind"], body="Next: x")
        self.timeline(95, label_days=1)
        self.go()
        self.assertEqual(self.only("T9"), ["acme/api#96"])

    def test_awaiting_live_expiry_a_fresh_label_or_one_with_a_newer_comment_is_quiet_an_old_one_is_t9(self):
        self.charter()
        self.add(110, created=30, updated=3, assignees=["bot"], labels=["kind", self.LIVE], body="Next: go")   # label 14d + 1h old, no comment
        self.add(111, created=30, updated=3, assignees=["bot"], labels=["kind", self.LIVE], body="Next: go")   # label 13d old
        self.add(112, created=30, updated=3, assignees=["bot"], labels=["kind", self.LIVE], body="Next: go")   # label 15d old, a comment after it
        self.timeline(110, label_days=14 + 1 / 24)
        self.timeline(111, label_days=13)
        self.timeline(112, label_days=15, comment_days=2)
        self.go(passes=1)
        self.assertEqual(self.only("T9"), ["acme/api#110"])
        row = [e for e in self.world.audit() if e["event"] == "triage.finding" and e["detail"]["rule"] == "T9"][0]
        self.assertEqual(row["detail"]["evidence"]["reason"], "awaiting-live expired")
        self.assertEqual(self.only("T12"), [])

    def test_awaiting_live_expiry_the_limit_is_the_configured_key_and_a_re_added_label_resets_the_age(self):
        self.charter()
        self.add(113, created=30, updated=3, assignees=["bot"], labels=["kind", self.LIVE], body="Next: go")
        self.add(114, created=30, updated=3, assignees=["bot"], labels=["kind", self.LIVE], body="Next: go")
        old = {"id": 1, "event": "labeled", "label": {"name": self.LIVE}, "created_at": sb.iso(self.now - 20 * 86400)}
        gone = {"id": 2, "event": "unlabeled", "label": {"name": self.LIVE}, "created_at": sb.iso(self.now - 19 * 86400)}
        self.timeline(113, label_days=1, extra=[old, gone])                      # set 20d ago, removed, set again 1d ago: the latest event counts
        self.timeline(114, label_days=5)
        self.engine.config["awaiting_live_days"] = 4                             # the module-declared key
        self.go(passes=1)
        self.assertEqual(self.only("T9"), ["acme/api#114"])

    def test_awaiting_live_expiry_an_unreadable_or_cut_timeline_is_visible_as_age_unknown_never_quiet(self):
        self.charter()
        self.add(115, created=30, updated=3, assignees=["bot"], labels=["kind", self.LIVE], body="Next: go")   # the read fails
        self.add(116, created=30, updated=3, assignees=["bot"], labels=["kind", self.LIVE], body="Next: go")   # the page is not the whole timeline
        self.add(117, created=30, updated=3, assignees=["bot"], labels=["kind", self.LIVE], body="Next: go")   # no label event in it
        self.timeline(116, label_days=30)
        self.hub.cut.add(116)
        self.timeline(117)
        self.go(passes=1)
        self.assertEqual(self.only("T9"), ["acme/api#115", "acme/api#116", "acme/api#117"])
        reasons = {e["detail"]["ref"]: e["detail"]["evidence"]["reason"] for e in self.world.audit() if e["event"] == "triage.finding" and e["detail"]["rule"] == "T9"}
        self.assertEqual(set(reasons.values()), {"awaiting-live age unknown"})
        for e in self.world.audit():
            if e["event"] == "triage.finding" and e["detail"]["rule"] == "T9":
                self.assertNotIn("label_days", e["detail"]["evidence"])             # an unknown age claims no age

    def test_awaiting_live_expiry_edges_an_older_comment_does_not_count_just_inside_the_limit_is_quiet_and_a_failed_read_is_retried(self):
        self.charter()
        self.add(130, created=30, updated=3, assignees=["bot"], labels=["kind", self.LIVE], body="Next: go")   # a comment BEFORE the label: still expires
        self.add(131, created=30, updated=3, assignees=["bot"], labels=["kind", self.LIVE], body="Next: go")   # just inside 14 days: not yet
        self.add(132, created=30, updated=3, assignees=["bot"], labels=["kind", self.LIVE], body="Next: go")   # the read fails now, works later
        self.timeline(130, label_days=15, comment_days=16)
        self.timeline(131, label_days=14 - 0.0005)                                  # a minute inside the limit (the pass ticks the clock)
        self.go(passes=1)
        self.assertEqual(self.only("T9"), ["acme/api#130", "acme/api#132"])     # 132: age unknown
        self.timeline(132, label_days=1)
        self.go(passes=1)
        self.assertEqual(self.only("T9"), ["acme/api#130", "acme/api#132"])     # inside the retry wait: still the unknown finding, no new read
        self.assertEqual(len([c for c in self.hub.calls if "/issues/132/timeline" in c]), 1)
        self.world.tick(sb.TRIAGE_TTL + 5)
        self.go(passes=1)
        self.assertEqual(len([c for c in self.hub.calls if "/issues/132/timeline" in c]), 2)   # read again after the wait
        self.assertIsNotNone(sb.triage_state(self.engine).live[("acme/api", 132)]["info"])      # now read: its age is known and fresh

    def test_awaiting_live_days_falls_back_to_the_default_for_an_unusable_value_and_t12_stays_exempt_for_a_fresh_label(self):
        module = sb.load_module("awaiting_live")
        for bad in (None, 0, -3, True, "x", 4000):
            self.assertEqual(module.days_of({"awaiting_live_days": bad}), 14)
        self.assertEqual(module.days_of({"awaiting_live_days": 2.5}), 2.5)
        self.charter()
        self.add(133, created=60, updated=3, assignees=["bot"], labels=["kind", self.LIVE], body="Next: go")
        self.timeline(133, label_days=1)
        self.merged_pr(260, "Part of #133")
        self.go(passes=1)
        self.assertEqual(self.only("T12"), [])                                  # its PR merged, yet the fresh label keeps T12 quiet
        self.assertEqual(self.only("T9"), [])

    def test_awaiting_live_expiry_an_issue_without_the_label_is_never_read_and_judged_as_before(self):
        self.charter()
        self.add(118, created=30, updated=4, parent=1, labels=["kind"], body="Next: x")
        self.go()
        self.assertEqual(self.only("T9"), ["acme/api#118"])
        self.assertEqual([c for c in self.hub.calls if "/timeline" in c], [])

    def test_awaiting_live_expiry_reads_each_timeline_once_cached_while_the_issue_is_unchanged_and_inside_the_call_limit(self):
        self.charter()
        for n in (120, 121, 122):
            self.add(n, created=30, updated=3, assignees=["bot"], labels=["kind", self.LIVE], body="Next: go")
            self.timeline(n, label_days=1)
        self.go(passes=1)
        reads = lambda: [c for c in self.hub.calls if "/timeline" in c]
        self.assertEqual(len(reads()), 3)
        self.go(passes=3)
        self.assertEqual(len(reads()), 3)                                       # cached: nothing new while the issue is unchanged
        self.hub.open["acme/api"][121] = tri_issue(self.world.clock.now(), 121, created=30, updated=0.1, assignees=["bot"], labels=["kind", self.LIVE], body="Next: go")
        self.world.tick(sb.TRIAGE_TTL + 5)                                      # the list is read again
        self.go(passes=1)
        self.assertEqual(len(reads()), 4)                                       # a new update (a re-added label, a comment) is read again, once
        # the call limit: with a pass budget too small for all of them the rest are shown as unknown, and no pass reads more than it may
        self.hub.calls.clear()
        state = sb.triage_state(self.engine)
        state.live.clear()
        budget = [4]
        sb.triage_read_live(self.engine, state, ["acme/api"], self.world.clock.now(), budget, reserve=2)
        self.assertEqual((len([c for c in self.hub.calls if "/timeline" in c]), budget[0]), (2, 2))

    def test_awaiting_live_days_is_a_module_declared_key_with_default_14_and_a_checked_value(self):
        self.assertIn("awaiting_live_days", sb.config_declarations())
        self.assertEqual(sb.validate_config({})["awaiting_live_days"], 14)
        self.assertEqual(sb.validate_config({"awaiting_live_days": 3.5})["awaiting_live_days"], 3.5)
        for bad in (0, -1, True, "14", 366):
            with self.assertRaises(sb.ConfigError, msg=repr(bad)):
                sb.validate_config({"awaiting_live_days": bad})

    def test_t1_an_explicit_owner_line_in_the_body_is_an_owner(self):
        self.charter()
        for n, body in ((300, "Owner: the platform orchestrator"), (301, "- **Owner:** ops\nmore"), (302, "owned by ops-lead"),
                        (303, "Owner:"), (304, "the owner is unknown"), (305, "> Owner: someone"), (306, "no owner here"),
                        (307, "`Owner: x`")):
            self.add(n, created=2, labels=["kind"], body=body)
        self.go()
        self.assertEqual(self.only("T1"), ["acme/api#303", "acme/api#304", "acme/api#305", "acme/api#306", "acme/api#307"])

    def test_t7_with_no_notice_a_signed_comment_that_says_review_at_the_head_counts_and_the_authors_own_does_not(self):
        self.charter()
        for n in (310, 311, 312, 313):
            self.add(n, created=0.4, pr=True)
        self.describe_pr(310, comments=[("reviewer", "review of %s: clean" % TRI_HEAD_A[:7] + " " + TRI_HEAD_A)])   # an agent's review comment
        self.describe_pr(311, comments=[("bot", "review of %s: clean %s" % (TRI_HEAD_A[:7], TRI_HEAD_A))])           # the author's own
        self.describe_pr(312, comments=[("reviewer", "review of %s: clean" % TRI_HEAD_B[:7] + " " + TRI_HEAD_B)])   # an older head
        self.describe_pr(313, comments=[("reviewer", "pushed " + TRI_HEAD_A)])                                      # names the head, not a review
        self.go()
        self.assertEqual(self.only("T7"), ["acme/api#311", "acme/api#312", "acme/api#313"])

    def test_t1_a_placeholder_owner_is_not_an_owner(self):
        self.charter()
        for n, body in ((320, "Owner: TBD"), (321, "Owner: none"), (322, "owner: n/a"), (323, "Owned by unknown"), (324, "Owner: ?"),
                        (325, "- **Owner:** N/A"), (326, "Owner: ops"), (327, "Owner: none\nOwner: ops")):
            self.add(n, created=2, labels=["kind"], body=body)
        self.go()
        self.assertEqual(self.only("T1"), ["acme/api#320", "acme/api#321", "acme/api#322", "acme/api#323", "acme/api#324", "acme/api#325"])

    def test_t7_a_review_that_is_not_approving_is_not_a_review(self):
        self.charter()
        for n, text in ((330, "not approved"), (331, "changes requested"), (332, "needs changes"), (333, "approved"), (334, "lgtm")):
            self.add(n, created=0.4, pr=True)
            self.describe_pr(n, comments=[("reviewer", "review of %s: %s %s" % (TRI_HEAD_A[:7], text, TRI_HEAD_A))])
        self.go()
        self.assertEqual(self.only("T7"), ["acme/api#330", "acme/api#331", "acme/api#332"])

    def verdict_prs(self, cases, start):
        """One PR of ours per (state, body) case, each with a formal review from the author's own account ("bot")."""
        for n, (state, body) in enumerate(cases, start):
            self.add(n, created=0.4, pr=True)
            self.describe_pr(n, reviews=[("bot", state, TRI_HEAD_A, body)])
        self.go()
        return ["acme/api#%d" % n for n in range(start, start + len(cases))]

    def test_t7_a_verdict_review_from_the_authors_account_counts_approve_or_changes_requested(self):
        self.charter()
        self.verdict_prs([("COMMENTED", "Review of %s: APPROVE" % TRI_HEAD_A), ("COMMENTED", "Review of %s: CHANGES REQUESTED\nx" % TRI_HEAD_A)], 340)
        self.assertEqual(self.only("T7"), [])

    def test_t7_a_review_that_does_not_name_this_head_or_start_with_the_phrase_is_not_counted(self):
        self.charter()
        refs = self.verdict_prs([("COMMENTED", "Review of %s: APPROVE" % TRI_HEAD_B), ("COMMENTED", "looks fine"),
                                 ("COMMENTED", ""), ("COMMENTED", "see: Review of %s: APPROVE" % TRI_HEAD_A),
                                 ("PENDING", "Review of %s: APPROVE" % TRI_HEAD_A), ("DISMISSED", "Review of %s: APPROVE" % TRI_HEAD_A),
                                 ("COMMENTED", "Review of %s: LGTM" % TRI_HEAD_A)], 350)
        self.assertEqual(self.only("T7"), refs)

    def test_t7_the_sha_is_a_whole_token_of_at_least_seven_characters_of_the_head(self):
        self.charter()
        refs = self.verdict_prs([("COMMENTED", "Review of %s: APPROVE" % TRI_HEAD_A[:7]), ("COMMENTED", "Review of %s: APPROVE" % TRI_HEAD_A[:6]),
                                 ("COMMENTED", "Review of %s: APPROVE" % TRI_HEAD_B[:7]), ("COMMENTED", "Review of %sc: APPROVE" % TRI_HEAD_A[:7])], 360)
        self.assertEqual(self.only("T7"), refs[1:])

    def test_a_verdict_review_from_the_authors_account_is_not_a_review_for_the_gates_the_hold_or_the_captain_evidence(self):
        data = captain_pr(head=TRI_HEAD_A, reviews=[("bot", "COMMENTED", TRI_HEAD_A, "Review of %s: APPROVE" % TRI_HEAD_A)], author="bot")
        data = json.loads(data) if isinstance(data, str) else data
        facts = sb.pr_facts_from(data)
        self.assertTrue(facts["verdict_review"])
        self.assertEqual(sb.pr_reviews_at(data["reviews"], TRI_HEAD_A, "bot"), [])
        self.assertEqual(facts["reviews"], [])
        self.assertEqual(sb.captain_evidence(facts, set()), None if facts["signed"] is None else [])

    def test_t10_waits_ten_minutes_after_the_close(self):
        self.charter()
        fresh = dict(tri_issue(self.now, 101, created=9, labels=[self.USER, "kind"], state="closed"), closed_at=sb.iso(self.now - 240))
        stale = dict(tri_issue(self.now, 102, created=9, labels=[self.USER, "kind"], state="closed"), closed_at=sb.iso(self.now - 1200))
        self.hub.closed["acme/api"] = {self.USER: [fresh, stale]}
        self.go(passes=2)
        self.assertEqual(self.only("T10"), ["acme/api#102"])

    def test_t10_a_close_by_one_of_ours_gets_no_grace_and_one_by_another_or_unnamed_keeps_it(self):
        self.charter()
        cases = {103: {"login": "bot"}, 104: {"login": "someone-else"}, 105: None}   # ours, another's, not named
        issues = []
        for n, closer in cases.items():
            record = dict(tri_issue(self.now, n, created=9, labels=[self.USER, "kind"], state="closed"), closed_at=sb.iso(self.now - 240))
            if closer:
                record["closed_by"] = closer
            issues.append(record)
        self.hub.closed["acme/api"] = {self.USER: issues}
        self.go(passes=2)
        self.assertEqual(self.only("T10"), ["acme/api#103"])
        for record in issues[1:]:   # after the grace the others are findings too
            record["closed_at"] = sb.iso(self.now - 1200)
        self.engine.triage.units.clear()
        self.world.tick(sb.TRIAGE_TTL + 5)
        self.go(passes=2)
        self.assertEqual(self.only("T10"), ["acme/api#103", "acme/api#104", "acme/api#105"])

    def test_t10_a_closed_issue_still_labelled_awaiting_is_immediate(self):
        self.charter()
        closed = tri_issue(self.now, 100, created=9, labels=[self.USER, "kind"], state="closed")
        self.hub.closed["acme/api"] = {self.USER: [closed]}
        self.go()
        self.assertEqual(self.only("T10"), ["acme/api#100"])
        self.hub.closed["acme/api"] = {self.USER: [closed]}
        self.hub.live["acme/api"] = {100: dict(closed, labels=[{"name": "kind"}])}   # the label was removed since the list read
        self.engine.triage.confirmed.clear()
        self.engine.triage.logged.clear()
        self.world.tick(sb.TRIAGE_TTL + 5)
        self.go()
        self.assertTrue([e for e in self.world.audit() if e["event"] == "triage.dismissed"])

    def test_t11_an_orphan_is_flag_only_and_never_with_t1(self):
        self.charter()
        self.add(110, created=60, labels=["kind"])                  # unowned and old: T1 only
        self.go()
        self.assertEqual((self.only("T1"), self.only("T11")), (["acme/api#110"], []))
        self.world.add_agent("coder", fleet={"role": "coder", "issue": 111, "repo": "acme/api"})
        self.engine.discover(self.world.clock.now())
        self.world.tick(sb.TRIAGE_TTL + 5)
        self.add(111, created=60, labels=["kind"])                  # an agent works on it (no T1) but nothing else owns it
        self.go()
        self.assertEqual(self.only("T11"), ["acme/api#111"])

    def test_another_persons_issue_is_only_ever_a_flag_never_our_violation(self):
        self.charter()
        self.add(120, created=40, updated=40, author="stranger", labels=[])        # would be T1, T2 and T3 (T11 yields to T1)
        self.go(required_labels={"acme/api": ["kind"]})
        self.assertEqual([f for f in self.found() if f[1] == "acme/api#120"], [("OO", "acme/api#120")])
        row = [e for e in self.world.audit() if e["event"] == "triage.finding" and e["detail"]["rule"] == "OO"][0]
        self.assertEqual(row["detail"]["evidence"]["would_be"], ["T1", "T2", "T3"])

    # #849: `woken` says a wake was queued; a restart does not re-log. Driven through the REAL triage_pass, with the finding
    # source (triage_findings) and its fresh re-read (triage_verify) fixed to one finding of the rule under test, so every
    # member of TRIAGE_KINDS (the table the code loops over) gets the same cases. An OO flag is never a wake of its own.
    def one_rule(self, rule):
        ref = "acme/api#%d" % (50 + sorted(sb.TRIAGE_KINDS).index(rule))
        return ref, mock.patch.multiple(sb, triage_findings=lambda *a, **k: ([(rule, ref, {})], {}, []),
                                        triage_verify=lambda *a, **k: True)

    def tlines(self, ref):
        return [e["detail"] for e in self.world.audit() if e["event"] == "triage.finding" and e["detail"]["ref"] == ref]

    def pass_now(self):
        sb.triage_pass(self.engine, [], self.world.clock.now(), ())

    def aligned(self):
        """Tick to one minute before UTC midnight: a pass now and one two minutes later are on different days, inside the window."""
        self.world.tick(86400 - self.world.clock.now() % 86400 - 60)

    def test_849_the_audit_cases_run_over_every_rule_of_the_table(self):
        self.assertEqual(set(sb.TRIAGE_KINDS), {"T%d" % n for n in (1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 12)} | {"OO"})

    def test_849_a_due_finding_is_woken_and_a_logged_one_not_due_reads_woken_false(self):
        for rule in sorted(sb.TRIAGE_KINDS):
            with self.subTest(rule=rule):
                self.setUp()
                self.engine.config["triage"]["enabled"] = True
                ref, patch = self.one_rule(rule)
                with patch:
                    self.aligned()
                    self.pass_now()
                    self.world.tick(120)                                             # the next day, inside the window
                    self.pass_now()
                    # an OO flag is never woken, so its second line is the first one again (the audit writes a repeat once)
                    self.assertEqual([d["woken"] for d in self.tlines(ref)], [False] if rule == "OO" else [True, False])
                    self.assertEqual(len([k for k in self.engine.triage.facts if k.startswith("triage:")]), 0 if rule == "OO" else 1)

    def test_849_a_finding_listed_before_a_restart_is_not_logged_again(self):
        for rule in sorted(set(sb.TRIAGE_KINDS) - {"OO"}):   # an OO flag is never listed in the memory
            with self.subTest(rule=rule):
                self.setUp()
                self.engine.config["triage"]["enabled"] = True
                ref, patch = self.one_rule(rule)
                with patch:
                    self.aligned()
                    self.pass_now()
                    self.assertEqual([d["woken"] for d in self.tlines(ref)], [True])
                    self.engine.triage, self.engine._last = None, {}                 # the daemon restarts: memory only is gone, the audit's repeat filter too
                    self.world.tick(120)
                    self.pass_now()
                    self.assertEqual(len(self.tlines(ref)), 1)                       # not logged again
                    self.engine.triage, self.engine._last = None, {}
                    self.world.tick(2 * 86400)                                       # past the back-off: due again, logged once more, woken
                    self.pass_now()
                    self.assertEqual([d["woken"] for d in self.tlines(ref)], [True, rule != "T5"])   # a T5 is listed once, then only rolled up

    def test_849_a_finding_changed_since_the_restart_is_due_and_logged_woken(self):
        for rule in sorted(set(sb.TRIAGE_KINDS) - {"OO", "T5"}):
            with self.subTest(rule=rule):
                self.setUp()
                self.engine.config["triage"]["enabled"] = True
                self.engine.config["triage"]["digest_interval_minutes"] = 0
                ref, patch = self.one_rule(rule)
                with patch:
                    self.aligned()
                    self.pass_now()
                    seen = Path(self.world.state) / sb.triage_digest.SEEN_FILE
                    raw = json.loads(seen.read_text())
                    raw["items"]["%s %s" % (rule, ref)]["sig"] = "an older state"   # the item changed while the daemon was down
                    seen.write_text(json.dumps(raw))
                    self.engine.triage, self.engine._last = None, {}
                    self.world.tick(120)
                    self.pass_now()
                    self.assertEqual([d["woken"] for d in self.tlines(ref)], [True, True])

    def test_849_a_wake_queued_later_the_same_day_is_logged_once_more_as_woken(self):
        for rule in sorted(set(sb.TRIAGE_KINDS) - {"OO"}):
            with self.subTest(rule=rule):
                self.setUp()
                ref, patch = self.one_rule(rule)
                with patch:
                    self.pass_now()                                                   # shadow: audited, nobody woken
                    self.engine.config["triage"]["enabled"] = True
                    self.pass_now()
                    self.pass_now()
                    self.assertEqual([d["woken"] for d in self.tlines(ref)], [False, True])

    def test_849_an_overflow_beyond_the_digest_cap_is_not_woken_and_stays_due(self):
        rules, refs = ["T1", "T2"], ["acme/api#%d" % (60 + n) for n in range(2)]
        self.engine.config["triage"].update(enabled=True, max_findings=1, digest_interval_minutes=0)
        with mock.patch.multiple(sb, triage_findings=lambda *a, **k: ([(r, ref, {}) for r, ref in zip(rules, refs)], {}, []),
                                 triage_verify=lambda *a, **k: True):
            self.pass_now()
            (summary, _), = [v for k, v in self.engine.triage.facts.items() if k.startswith("triage:")]
            woken = [ref for ref in refs if self.tlines(ref)[0]["woken"]]
            self.assertEqual(len(woken), 1)
            self.assertIn(woken[0], summary)                                     # the one read woken is the one the digest named
            self.assertEqual(sum(ref in summary for ref in refs), 1)             # the other is not carried at all
            other = [ref for ref in refs if ref != woken[0]][0]
            self.world.tick(120)                                                 # it stays due: the next digest carries it
            self.pass_now()
            self.assertEqual([d["woken"] for d in self.tlines(other)], [False, True])

    def test_849_an_other_owner_flag_riding_along_with_a_wake_reads_woken_and_alone_reads_false(self):
        ref_t, ref_oo = "acme/api#60", "acme/api#61"
        self.engine.config["triage"]["enabled"] = True
        with mock.patch.multiple(sb, triage_findings=lambda *a, **k: ([("OO", ref_oo, {})], {}, []), triage_verify=lambda *a, **k: True):
            self.pass_now()
            self.assertEqual([d["woken"] for d in self.tlines(ref_oo)], [False])   # never a wake of its own
        self.setUp()
        self.engine.config["triage"]["enabled"] = True
        with mock.patch.multiple(sb, triage_findings=lambda *a, **k: ([("T1", ref_t, {}), ("OO", ref_oo, {})], {}, []), triage_verify=lambda *a, **k: True):
            self.pass_now()
            self.assertEqual([d["woken"] for d in self.tlines(ref_oo)], [True])    # counted in the digest's text and remembered
            self.assertEqual([d["woken"] for d in self.tlines(ref_t)], [True])

    def test_849_a_held_due_finding_is_not_suppressed_by_the_seed_and_is_logged_when_its_wake_goes(self):
        for rule in sorted(set(sb.TRIAGE_KINDS) - {"OO", "T5"}):
            with self.subTest(rule=rule):
                self.setUp()
                self.engine.config["triage"]["enabled"] = True                     # the 60 minute digest cadence holds the second digest
                ref, patch = self.one_rule(rule)
                with patch:
                    self.aligned()
                    self.pass_now()
                    seen = Path(self.world.state) / sb.triage_digest.SEEN_FILE
                    raw = json.loads(seen.read_text())
                    raw["items"]["%s %s" % (rule, ref)]["sig"] = "an older state"   # changed while down: due, but the digest is held
                    seen.write_text(json.dumps(raw))
                    self.engine.triage, self.engine._last = None, {}
                    self.world.tick(120)
                    self.pass_now()
                    self.assertEqual([d["woken"] for d in self.tlines(ref)], [True, False])   # due and held: logged, not woken
                    self.world.tick(3600)
                    self.pass_now()
                    self.assertEqual([d["woken"] for d in self.tlines(ref)], [True, False, True])   # the wake goes: logged once more

    def test_849_shadow_mode_logs_woken_false_for_every_rule(self):
        for rule in sorted(sb.TRIAGE_KINDS):
            with self.subTest(rule=rule):
                self.setUp()
                ref, patch = self.one_rule(rule)
                with patch:
                    self.pass_now()
                    self.assertEqual([d["woken"] for d in self.tlines(ref)], [False])
                    self.assertEqual(self.engine.triage.facts, {})

    def merged_pr(self, number, body, hours_ago=2.0, merged=True, author="bot"):
        record = {"number": number, "body": body, "user": {"login": author}, "html_url": "https://evil.example/\x1b[31m%d" % number,
                  "merged_at": sb.iso(self.world.clock.now() - hours_ago * 3600) if merged else None, "state": "closed"}
        self.hub.pulls.setdefault("acme/api", []).append(record)

    MISSING = object()

    def branch_pr(self, number, body, base="main", head="feature-x", default="main", hours_ago=2.0):
        """A merged pull request record with its branches (#921): `base` / `head` are branch names, None, a non-string, or MISSING (the key is absent)."""
        record = {"number": number, "body": body, "user": {"login": "bot"}, "merged_at": sb.iso(self.world.clock.now() - hours_ago * 3600), "state": "closed",
                  "head": {"ref": head}, "base": {"ref": base, "repo": {"default_branch": default}}}
        if base is self.MISSING:
            record["base"] = {"repo": {"default_branch": default}}
        if default is self.MISSING:   # the record carries no base.repo at all: the default cannot be read
            record["base"].pop("repo")
        self.hub.pulls.setdefault("acme/api", []).append(record)

    def waiting(self):
        return self.engine.triage.current["waiting_for_batch"]

    def batch_cases(self):
        """(case, member base, integration setting, extra batch record or None, T12 expected, waiting expected): one table for S1, S3 to S6 and the batch's own base, head, time and readability."""
        batch = dict(number=900, body="Batch.", base="main", head="stage", hours_ago=1.0)   # merged AFTER the member (1 h ago against 2 h)
        old_batch = dict(batch, hours_ago=3.0)                                              # merged BEFORE the member: not its batch
        return [
            ("merged into the integration branch", "stage", "stage", None, 0, 1),
            ("merged into the default branch", "main", "stage", None, 1, 0),
            ("merged into another branch", "topic", "stage", None, 1, 0),
            ("base key missing", self.MISSING, "stage", None, 1, 0),
            ("base null", None, "stage", None, 1, 0),
            ("base not a string", 7, "stage", None, 1, 0),
            ("base empty string", "", "stage", None, 1, 0),
            ("batch reached the default branch", "stage", "stage", batch, 1, 0),
            ("a batch merged before the member does not count", "stage", "stage", old_batch, 0, 1),
            ("a merged PR from the same head into another base is no batch", "stage", "stage", dict(batch, base="topic"), 0, 1),
            ("a base that contains the branch is not the branch", "stage-2", "stage", None, 1, 0),
            ("a base that contains the branch, as a suffix", "upstage", "stage", None, 1, 0),
            ("a base the branch contains", "sta", "stage", None, 1, 0),
            ("a merged PR from another head into the default branch is no batch", "stage", "stage", dict(batch, head="feature-y"), 0, 1),
            ("a batch from a head that contains the branch is no batch", "stage", "stage", dict(batch, head="stage-2"), 0, 1),
            ("a batch at the same second as the member counts (at or after)", "stage", "stage", dict(batch, hours_ago=2.0), 1, 0),
            ("a batch just before the member does not count", "stage", "stage", dict(batch, hours_ago=2.01), 0, 1),
            ("the batch record has no base.repo: it still counts", "stage", "stage", dict(batch, default=self.MISSING), 1, 0),
            ("no base.repo and a base of the integration branch: no batch", "stage", "stage", dict(batch, base="stage", default=self.MISSING), 0, 1),
            ("no base.repo and no base: a doubt, still waiting", "stage", "stage", dict(batch, base=None, default=self.MISSING), 0, 1),
            ("no base.repo and another head: no batch", "stage", "stage", dict(batch, head="feature-y", default=self.MISSING), 0, 1),
            ("a default that differs from the batch base: no batch", "stage", "stage", dict(batch, base="topic", default="main"), 0, 1),
            ("integration not configured", "stage", None, None, 1, 0),
            ("integration name that matches nothing", "stage", "rollup-x", None, 1, 0),
            ("integration set to a non-string", "stage", 7, None, 1, 0),
            ("integration set to an empty string", "stage", "", None, 1, 0),
            ("an unusual name follows the configuration only", "rollup-x", "rollup-x", None, 0, 1),
        ]

    def test_t12_waits_for_the_batch_by_the_configured_integration_branch_over_every_case(self):
        for label, base, integration, batch, t12, waiting in self.batch_cases():
            with self.subTest(case=label):
                self.setUp()
                self.charter()
                self.add(130, created=60, labels=["kind"])
                self.branch_pr(200, "Part of #130.", base=base, head="feature-x")
                if batch:
                    self.branch_pr(**batch)
                self.go(passes=3, integration_branch=integration)
                self.assertEqual(len(self.only("T12")), t12)
                self.assertEqual(self.waiting(), waiting)
                self.assertEqual((self.only("T1"), self.only("T11")), ([], []))   # as before: an issue with a merged PR is never "no owner"

    def test_t12_the_family_of_rules_that_read_merged_all_stay_quiet_for_a_batch_waiting_issue_and_come_back_with_the_batch(self):
        family = sorted(rule for rule, inputs in sb.TRIAGE_RULE_INPUTS.items() if "merged" in inputs)
        self.assertEqual(family, ["T1", "T11", "T12"])                             # completeness: a new rule that reads merged must join this table
        issue = {"T1": 110, "T11": 111, "T12": 112}
        self.assertEqual(sorted(issue), family)
        for rule in family:
            for state in ("control: no merged record", "waiting for the batch", "the batch reached the default branch"):
                with self.subTest(rule=rule, state=state):
                    self.setUp()
                    self.charter()
                    self.world.add_agent("coder", fleet={"role": "coder", "issue": 111, "repo": "acme/api"})
                    self.engine.discover(self.world.clock.now())
                    self.add(issue[rule], created=60, labels=["kind"], assignees=["bot"] if rule == "T12" else [])
                    if state != "control: no merged record":
                        self.branch_pr(200, "Part of #%d." % issue[rule], base="stage")
                    if state == "the batch reached the default branch":
                        self.branch_pr(900, "Batch.", base="main", head="stage", hours_ago=1.0)
                    self.go(passes=3, integration_branch="stage")
                    fired = "acme/api#%d" % issue[rule] in self.only(rule)
                    if state == "waiting for the batch":
                        self.assertEqual([r for r in family if self.only(r)], [])    # none of T1, T11, T12 fires for it
                        self.assertEqual(self.waiting(), 1)
                    elif state == "control: no merged record":
                        self.assertEqual(self.only("T12"), [])                       # no merged record: T12 cannot fire
                        self.assertEqual(fired, rule != "T12")                       # T1 and T11 fire on their own conditions
                    else:
                        self.assertEqual(fired, rule == "T12")                       # the batch merged: T12 fires for its issue and gives T1 and T11 their usual way
                        self.assertEqual(self.only("T12"), ["acme/api#%d" % issue[rule]])
                        self.assertEqual(self.waiting(), 0)

    def test_t12_a_charter_or_an_ask_is_never_waiting_for_the_batch_and_its_t1_t11_are_not_quieted(self):
        # The pass: a charter and its ask whose part merged into the integration branch are never counted as waiting.
        self.add(1, created=30, updated=10, labels=["x:orchestrator", "kind"], body="## Decision required\nx")
        self.add(2, created=20, updated=10, parent=1, labels=["kind"], body="Next: go")
        self.branch_pr(200, "Part of #1.", base="stage")
        self.branch_pr(201, "Part of #2.", base="stage")
        self.go(passes=3, integration_branch="stage")
        self.assertEqual(self.waiting(), 0)
        # The rule itself (the real function): the quieting of T1 and T11 is for a work item only, never a charter or an ask.
        now = self.world.clock.now()
        for kind in ("charters", "asks", None):
            ctx = {"charters": set(), "asks": set(), "chain": set(), "owned": set(), "unresolved": set()}
            if kind:
                ctx[kind] = {5}
            item = sb.triage_norm(tri_issue(now, 5, created=10, updated=10, labels=["kind"]))
            for waiting in (None, {5}):
                with self.subTest(kind=kind, waiting=bool(waiting)):
                    found, _ = sb.triage_rules(item, [], ctx, sb.triage_sla(self.engine.config["triage"], "acme/api"), now, {"bot"}, [], set(), waiting=waiting)
                    quiet = kind is None and waiting
                    self.assertEqual("T1" in found or "T11" in found, not quiet)

    def test_t12_the_integration_branch_setting_is_known_to_the_loader_and_defaults_to_none(self):
        self.assertIsNone(sb.TRIAGE_DEFAULTS["integration_branch"])
        with mock.patch.object(sb, "warn_unknown_config") as warn:
            sb.validate_triage_config({"triage": {"integration_branch": "stage"}}, "cfg")
            sb.validate_triage_config({"triage": {"integration_branch": None}}, "cfg")
            sb.validate_triage_config({"triage": {}}, "cfg")
        warn.assert_not_called()
        for bad in (7, ["stage"], "", True):
            with self.subTest(bad=bad), self.assertRaises(sb.ConfigError):
                sb.validate_triage_config({"triage": {"integration_branch": bad}}, "cfg")

    def test_t12_nothing_is_written_for_a_waiting_issue_and_the_totals_name_it_apart(self):
        self.charter()
        self.add(130, created=60, labels=["kind"])
        self.branch_pr(200, "Part of #130.", base="stage")
        self.go(passes=3, integration_branch="stage")
        self.assertTrue(all(call[1:3] == ["pr", "view"] for call in self.pr_calls))      # the only GitHub calls are reads, and the hub has no write method at all
        self.assertEqual([m for m in dir(self.hub) if m.startswith(("post", "patch", "put", "delete", "write", "add_comment", "close_", "set_label"))], [])
        self.assertEqual(self.engine.triage.current["waiting_for_batch"], 1)
        self.assertEqual(self.engine.triage.current["total"], sum(self.engine.triage.current["counts"].values()))
        self.assertIn("1 plan issue(s) waiting for the batch", "\n".join(sb.triage_status_lines(self.engine.triage.current)))

    def test_t12_an_open_plan_issue_whose_pr_merged_is_that_finding_with_the_pr_link_and_not_no_owner(self):
        self.charter()
        self.add(130, created=60, labels=["kind"])                         # unowned and old: it would be T1
        self.add(131, created=60, labels=["kind"])
        self.merged_pr(200, "Part of #130.")
        self.merged_pr(201, "PLAN: https://github.com/acme/api/issues/131\n\nCloses #999")
        self.go()
        self.assertEqual(self.only("T12"), ["acme/api#130", "acme/api#131"])
        self.assertEqual((self.only("T1"), self.only("T11")), ([], []))
        row = [e for e in self.world.audit() if e["event"] == "triage.finding" and e["detail"]["ref"] == "acme/api#130" and e["detail"]["rule"] == "T12"][0]
        self.assertEqual((row["detail"]["what"], row["detail"]["evidence"]["pr"], row["detail"]["evidence"]["pr_url"]),
                         ("plan issue still open after its PR merged", 200, "https://github.com/acme/api/pull/200"))   # the link is rebuilt, not the record's html_url
        self.assertFalse(row["detail"]["applied"])

    def ledger(self, *rows):
        """Write a real hash-chained plan ledger into the state dir (proof / verdict rows for acme/api#200)."""
        for kind, scenario, result in rows:
            sb.plan_ledger.append_entry(self.world.state, {"kind": kind, "pr": "acme/api#200", "scenario": scenario, "result": result,
                                                           "evaluator": "tester", "plan_hash": "sha256:x", "head": "a" * 40, "by": "someone"}, self.world.clock.now())

    def test_t12_s1_an_open_sub_issue_suppresses_it(self):
        self.charter()
        self.add(300, created=60, labels=["kind"], assignees=["bot"])
        self.hub.open["acme/api"][300]["sub_issues_summary"] = {"total": 2, "completed": 1}
        self.merged_pr(200, "Part of #300.")
        self.go()
        self.assertEqual(self.only("T12"), [])
        self.assertEqual(self.only("T1"), [])                               # still not reported as unowned: its PR merged

    def test_t12_s2_its_own_text_saying_work_is_left_suppresses_it_and_quotes_do_not(self):
        self.charter()
        self.add(301, created=60, labels=["kind"], assignees=["bot"], body="Done when:\n- [x] code\n- [ ] the three day live proof")
        self.add(302, created=60, labels=["kind"], assignees=["bot"], body="The cost figure: pending live proof over three days.")
        self.add(303, created=60, labels=["kind"], assignees=["bot"], body="Notes\n> - [ ] quoted, not ours\n```\n- [ ] in code\n```")
        self.merged_pr(200, "Part of #301. Part of #302. Part of #303.")
        self.go()
        self.assertEqual(self.only("T12"), ["acme/api#303"])               # only the quoted and fenced one: nothing is really left

    def test_t12_s3_a_proof_with_no_passing_verdict_in_the_ledger_suppresses_it_until_the_verdict(self):
        self.charter()
        self.add(304, created=60, labels=["kind"], assignees=["bot"])
        self.merged_pr(200, "Part of #304.")
        self.ledger(("proof", "S9", "pass"))
        self.go(passes=1)
        self.assertEqual(self.only("T12"), [])                              # proved, not judged
        self.ledger(("verdict", "S9", "pass"))
        self.world.tick(sb.TRIAGE_TTL + 5)
        self.go(passes=1)
        self.assertEqual(self.only("T12"), ["acme/api#304"])               # judged: done

    def test_t12_s4_all_merged_and_nothing_pending_fires_with_the_usual_evidence(self):
        self.charter()
        self.add(305, created=60, labels=["kind"], assignees=["bot"], body="Done when:\n- [x] everything")
        self.merged_pr(200, "Part of #305.")
        self.ledger(("proof", "S1", "pass"), ("verdict", "S1", "pass"))
        self.go()
        self.assertEqual(self.only("T12"), ["acme/api#305"])
        row = [e for e in self.world.audit() if e["event"] == "triage.finding" and e["detail"]["rule"] == "T12"][0]
        self.assertEqual((row["detail"]["evidence"]["pr"], row["detail"]["evidence"]["pr_url"]), (200, "https://github.com/acme/api/pull/200"))

    def test_t12_s5_a_tampered_ledger_is_unknown_and_gives_no_finding(self):
        self.charter()
        self.add(306, created=60, labels=["kind"], assignees=["bot"])
        self.merged_pr(200, "Part of #306.")
        self.ledger(("proof", "S1", "pass"), ("verdict", "S1", "pass"))
        path = self.world.state / sb.plan_ledger.LEDGER_FILE
        path.write_text(path.read_text().replace('"pass"', '"fail"', 1))   # an edit breaks the chain
        self.go()
        self.assertEqual(self.only("T12"), [])

    def test_t12_s6_no_extra_github_read_is_made_for_the_pending_check(self):
        self.charter()
        self.add(307, created=60, labels=["kind"], assignees=["bot"], body="- [ ] left")
        self.merged_pr(200, "Part of #307.")
        self.go(passes=1)
        before = len(self.hub.calls)
        self.engine.triage.confirmed.clear()
        self.go(passes=1)
        reads = [c for c in self.hub.calls[before:] if "/issues/307" in c or "sub_issues" in c or "/comments" in c and "since" not in c]
        self.assertEqual(reads, [])

    def test_t12_never_fires_for_a_charter_or_an_ask_named_by_part_of_but_does_for_a_work_item(self):
        self.charter()                                                     # #1 is the charter, #2 an ask under it
        self.add(3, created=20, updated=0.1, parent=2, labels=["kind"], body="Next: go")   # a work item under the ask
        self.merged_pr(240, "Part of #1. Part of #2. Part of #3.")
        self.go()
        self.assertEqual(self.only("T12"), ["acme/api#3"])                 # not the charter, not the ask

    def test_t12_is_ours_through_the_merged_prs_author_and_a_fresh_read_of_a_closed_issue_drops_it(self):
        self.charter()
        self.add(170, created=60, labels=["kind"], author="stranger")          # not assigned to us, not in a chain, opened by someone else
        self.merged_pr(230, "PLAN: acme/api#170", author="bot")                # but the merged PR is ours
        self.go(passes=1)
        self.assertEqual(self.only("T12"), ["acme/api#170"])
        self.assertNotIn(("OO", "acme/api#170"), self.found())
        self.hub.live["acme/api"] = {170: dict(self.hub.open["acme/api"][170], state="closed")}   # a fresh read shows it closed since
        self.world.tick(sb.TRIAGE_TTL + 5)
        state = sb.triage_state(self.engine)
        self.assertFalse(sb.triage_verify(self.engine, state, "T12", "acme/api#170", self.engine.config["triage"], self.world.clock.now(), [10]))

    def test_t12_no_finding_for_a_pr_closed_unmerged_a_closed_issue_or_another_repo(self):
        self.charter()
        self.add(140, created=60, labels=["kind"], assignees=["bot"])
        self.add(141, created=60, labels=["kind"], assignees=["bot"])
        self.merged_pr(210, "Part of #140", merged=False)                  # closed without merging: it implemented nothing
        self.merged_pr(211, "Closes other/repo#141\nPLAN: https://github.com/other/repo/issues/141")
        self.merged_pr(212, "Part of #142")                                # #142 is not open (closed or never listed)
        self.go()
        self.assertEqual(self.only("T12"), [])

    def test_t12_a_pr_of_someone_elses_naming_an_issue_that_is_not_ours_is_only_a_flag(self):
        self.charter()
        self.add(150, created=60, labels=["kind"], author="stranger")
        self.merged_pr(220, "Part of #150", author="stranger")
        self.go()
        self.assertEqual(self.only("T12"), [])
        self.assertIn(("OO", "acme/api#150"), self.found())

    def test_t12_reads_one_page_of_closed_pull_requests_per_repo_and_stays_inside_the_budget(self):
        self.charter()
        self.add(160, created=60, labels=["kind"], assignees=["bot"])
        self.go(passes=1)
        pulls = [c for c in self.hub.calls if "/pulls?" in c]
        self.assertEqual(len(pulls), 1)
        self.assertIn("per_page=%d" % sb.TRIAGE_MERGED_PER_PAGE, pulls[0])
        self.assertIn("state=closed", pulls[0])
        self.hub.calls.clear()
        self.world.tick(sb.TRIAGE_TTL + 5)
        self.go(passes=1, calls_per_pass=5)
        self.assertLessEqual(len(self.hub.calls), 5)                      # the pass's budget of calls_per_pass: reads and fresh checks together

    def test_t12_the_reference_rules(self):
        refs = sb.load_triage_plan_open().references
        self.assertEqual(refs("Closes #5. fixes #6, Resolved #7 and Part of #8", "acme/api"), {5, 6, 7, 8})
        self.assertEqual(refs("PLAN: acme/api#9", "acme/api"), {9})
        self.assertEqual(refs("PLAN: <https://github.com/ACME/api/issues/10>", "acme/api"), {10})
        self.assertEqual(refs("Closes acme/web#11 and see #12 and PLAN: https://github.com/acme/web/issues/13", "acme/api"), set())
        self.assertEqual(refs(None, "acme/api"), set())
        links = sb.load_triage_plan_open().merged_links([{"number": 1, "body": "Part of #5", "merged_at": "2026-01-01T00:00:00Z"},
                                                          {"number": 2, "body": "Part of #5", "merged_at": "2026-02-01T00:00:00Z"},
                                                          {"number": 3, "body": "Part of #5", "merged_at": None}, "junk"], "acme/api")
        self.assertEqual(links[5]["pr"], 2)          # the latest merge wins; an unmerged one is ignored

    def test_the_pr_template_and_both_coder_definitions_name_the_plan_issue_with_closes(self):
        for path in (REPO / ".github" / "pull_request_template.md", REPO / "agents" / "opencode" / "coder.md", REPO / "agents" / "copilot" / "coder.agent.md"):
            with self.subTest(file=path.name):
                self.assertEqual(path.read_text().count("Closes #"), 1)

    def test_an_unreadable_repo_is_reported_once_and_gives_no_findings(self):
        self.engine.config["triage"]["repos"] = ["acme/api", "acme/gone"]
        self.hub.unreadable = {"acme/gone"}
        self.add(130, created=3, labels=["kind"])
        self.go(passes=15)
        self.assertEqual([r for _, r in self.found() if r.startswith("acme/gone")], [])
        unread = [e for e in self.world.audit() if e["event"] == "triage.unreadable"]
        self.assertEqual([e["detail"]["repo"] for e in unread], ["acme/gone"])
        self.assertEqual(sb.triage_summary(self.world.state)["unreadable"], ["acme/gone"])
        self.assertIn("unreadable repo(s)", "\n".join(sb.triage_status_lines(sb.triage_summary(self.world.state))))

    def test_the_call_budget_per_pass_holds_and_every_repo_is_reached(self):
        repos = ["acme/r%d" % i for i in range(5)]
        for repo in repos:
            self.hub.open[repo] = {}
        self.engine.config["triage"]["repos"] = repos
        worst = 0
        for _ in range(30):
            before = len(self.hub.calls)
            self.world.tick(1)
            sb.triage_pass(self.engine, [], self.world.clock.now(), ())
            worst = max(worst, len(self.hub.calls) - before)
        self.assertLessEqual(worst, sb.TRIAGE_CALLS_PER_PASS)
        self.assertEqual({r for r, u in self.engine.triage.units if u == "issues"}, set(repos))
        quiet = len(self.hub.calls)
        sb.triage_pass(self.engine, [], self.world.clock.now(), ())
        self.assertEqual(len(self.hub.calls), quiet)                  # the cache answers

    def test_shadow_wakes_nobody_and_enabled_adds_only_one_batched_fact_with_a_debounce(self):
        self.charter()
        for n in (140, 141, 142):
            self.add(n, created=3, updated=0.2, labels=["kind"])
        self.go()
        self.assertEqual(self.engine.triage.facts, {})                                      # shadow: nobody woken
        self.assertEqual(sb.triage_summary(self.world.state)["enabled"], False)
        self.go(enabled=True)
        ((key, (summary, _)),) = [(k, v) for k, v in self.engine.triage.facts.items() if "summary" not in k]
        self.assertTrue(summary.startswith("triage: 3 findings: "))
        self.assertEqual(summary.count("acme/api#14"), 3)
        self.assertIn("changes nothing on GitHub", summary)
        fact = [f for f in sb.TriageFacts.__call__(self.bound()) if f.kind == "triage" and "summary" not in f.key]
        self.assertEqual((fact[0].recipient, fact[0].sender), ("cos", "switchboard"))
        self.go(passes=3)
        self.assertEqual(len([k for k in self.engine.triage.facts if "summary" not in k]), 1)   # debounced
        self.world.tick(25 * 3600)
        self.engine.triage.confirmed.clear()
        self.engine.triage.units.clear()
        for n in (140, 141, 142):
            self.hub.open["acme/api"][n] = tri_issue(self.world.clock.now(), n, created=4, updated=0.2, labels=["kind"])
        self.go()
        self.assertEqual(len([k for k in self.engine.triage.facts if "summary" not in k]), 2)   # re-alarmed after a day

    def bound(self):
        source = sb.TriageFacts()
        source.bind(self.engine)
        return source

    def test_the_daily_summary_is_audited_once_a_day_and_sent_only_when_enabled(self):
        self.charter()
        self.add(150, created=3, updated=0.2, labels=["kind"])
        self.go()
        summaries = [e for e in self.world.audit() if e["event"] == "triage.summary"]
        self.assertEqual(len(summaries), 1)
        self.assertIn("triage summary: found 1 (T1 1)", summaries[0]["detail"]["text"])
        self.assertEqual([k for k in self.engine.triage.facts if "summary" in k], [])
        self.world.tick(86400 + 5)
        self.go(passes=2, enabled=True)
        self.assertEqual(len([e for e in self.world.audit() if e["event"] == "triage.summary"]), 2)
        self.assertEqual(len([k for k in self.engine.triage.facts if "summary" in k]), 1)

    def test_a_finding_is_raised_only_after_a_fresh_read_bears_it_out(self):
        self.charter()
        self.add(160, created=3, labels=["kind"])                                           # the list copy says unowned
        self.hub.live["acme/api"] = {160: tri_issue(self.now, 160, created=3, labels=["kind"], assignees=["bot"])}
        self.go()
        self.assertEqual(self.only("T1"), [])
        self.assertEqual([e["detail"]["ref"] for e in self.world.audit() if e["event"] == "triage.dismissed"], ["acme/api#160"])

    def test_nothing_in_the_triage_can_write_to_github(self):
        source = switchboard_source() if hasattr(sb, "__file__") else ""
        text = switchboard_source()
        start, end = text.index("# ---- #130: the triage function"), text.index("# ---- the daily friction wake")
        section = text[start:end]
        for forbidden in ("--method", "-X ", "issue edit", "issue comment", "issue close", "add-label", "--add-label",
                          "assignee", "POST", "PATCH", "DELETE", "subprocess", "gh_api("):
            if forbidden == "assignee":
                continue   # the word appears as a field NAME read from a record
            self.assertNotIn(forbidden, section, forbidden)
        self.assertTrue(all(c.split("?")[0].split("/")[-1] in ("issues", "comments") or "/issues/" in c for c in self.hub.calls))

    def test_config_is_validated_off_by_false_and_absent_adds_nothing(self):
        base = {"opencode": FAKE_OPENCODE}
        self.assertNotIn("triage", sb.validate_config(dict(base)))
        self.assertFalse(sb.validate_config(dict(base, triage={}))["triage"]["enabled"])
        self.assertIs(sb.validate_config(dict(base, triage=False))["triage"], False)
        for bad in ({"enabled": "yes"}, {"repos": ["notarepo"]}, {"sla": {"t1_days": 0}}, {"sla": {"nope": 1}},
                    {"required_labels": {"a/b": "kind"}}, {"sla_overrides": {"a/b": {"t1_days": -1}}}):
            with self.assertRaises(sb.ConfigError):
                sb.validate_config(dict(base, triage=bad))
        self.assertEqual(sb.triage_sla({"sla": {"t1_days": 2}, "sla_overrides": {"a/b": {"t1_days": 5}}}, "a/b")["t1_days"], 5)

    def test_other_owner_flags_are_not_our_findings_and_never_wake_cos_alone(self):
        self.charter()
        self.add(180, created=40, updated=40, author="stranger")                  # only an OO flag
        self.go(enabled=True)
        self.assertEqual(self.only("OO"), ["acme/api#180"])                      # audited
        self.assertEqual(sb.triage_summary(self.world.state)["counts"], {})      # not counted as ours
        self.assertEqual(sb.triage_summary(self.world.state)["total"], 0)
        self.assertEqual(sb.triage_summary(self.world.state)["other_owner"], 1)
        self.assertEqual([k for k in self.engine.triage.facts if "summary" not in k], [])   # never a wake on its own
        self.add(181, created=3, labels=["kind"])                                 # a real finding of ours
        self.world.tick(sb.TRIAGE_TTL + 5)
        self.go(enabled=True)
        ((_, (text, _)),) = [(k, v) for k, v in self.engine.triage.facts.items() if "summary" not in k]
        self.assertIn("acme/api#181 T1", text)
        self.assertNotIn("acme/api#180", text)
        self.assertIn("Also 1 other-owner flag(s)", text)                         # a count only, when a wake happens anyway
        self.assertIn("1 other-owner flag(s)", "\n".join(sb.triage_status_lines(sb.triage_summary(self.world.state))))

    def test_the_summary_is_every_24_hours_since_the_last_one_not_per_calendar_day(self):
        self.charter()
        self.add(190, created=3, labels=["kind"])
        self.go(enabled=True)
        count = lambda: len([e for e in self.world.audit() if e["event"] == "triage.summary"])
        self.assertEqual(count(), 1)
        first = self.engine.triage.summarised
        self.world.tick(23 * 3600)
        self.go(passes=2, enabled=True)
        self.assertEqual(count(), 1)                                              # 23 h later: not yet, even across midnight
        self.world.tick(3600 + 5)
        self.go(passes=2, enabled=True)
        self.assertEqual(count(), 2)
        self.assertGreaterEqual(self.engine.triage.summarised - first, 86400)
        self.assertIn("other-owner flags", [e for e in self.world.audit() if e["event"] == "triage.summary"][0]["detail"]["text"])

    def many_unowned(self, count, other=0):
        for n in range(100, 100 + count):
            self.add(n, created=3, labels=["kind"])                 # ours (bot) and unowned: a T1
        for n in range(500, 500 + other):
            self.add(n, created=3, labels=["kind"], author="someone-else")   # not ours: an other-owner flag

    def run_minutes(self, minutes, step=15):
        seen = []
        for _ in range(int(minutes * 60 // step)):
            self.world.tick(step)
            sb.triage_pass(self.engine, [], self.world.clock.now(), ())
            seen.append(sb.triage_summary(self.world.state))
        return seen

    def test_after_a_restart_our_findings_are_confirmed_before_any_other_owner_flag_and_it_drains(self):
        self.charter()
        self.many_unowned(40, other=60)
        real = self.hub._read_one

        def slow(repo, path, now, fresh=False):   # each fresh read takes a second: the pass's 10 s bound, not the call budget, is the limit
            self.world.tick(1)
            return real(repo, path, now, fresh)
        self.hub._read_one = slow
        seen = self.run_minutes(10)
        ours = seen[-1]["total"]   # each unowned issue is a T1 and a T3 (no next step)
        first_all_ours = next(c for c in seen if c["total"] >= ours)
        self.assertGreaterEqual(first_all_ours["unchecked_other_owner"], 50, "ours were done while the flags still waited")
        self.assertEqual(first_all_ours["unchecked"], first_all_ours["unchecked_other_owner"])
        self.assertEqual(seen[-1]["unchecked"], 0, "and the whole list drains within a bounded number of passes")
        unchecked = [c["unchecked"] for c in seen]
        self.assertEqual(unchecked[unchecked.index(0):], [0] * (len(unchecked) - unchecked.index(0)), "and stays drained at the TTL")

    def test_our_findings_are_checked_before_the_other_owner_flags(self):
        self.charter()
        self.many_unowned(10, other=60)
        self.engine.config["triage"]["calls_per_pass"] = 40
        first = None
        for _ in range(4):
            self.world.tick(15)
            sb.triage_pass(self.engine, [], self.world.clock.now(), ())
            first = first or sb.triage_summary(self.world.state)
        self.assertEqual(first["counts"].get("T1"), 10, "all ten of ours checked in the very first pass, ahead of 60 flags")
        self.assertGreater(first["unchecked_other_owner"], 0)
        self.assertEqual(first["unchecked"], first["unchecked_other_owner"])

    def test_every_finding_is_reached_within_a_bounded_number_of_passes_and_the_oldest_age_is_reported(self):
        self.charter()
        self.many_unowned(10, other=80)
        self.engine.config["triage"]["calls_per_pass"] = 10
        seen = self.run_minutes(5)
        self.assertEqual(seen[-1]["unchecked"], 0)
        self.assertTrue(any(c["oldest_unchecked_seconds"] > 0 for c in seen))
        lines = "\n".join(sb.triage_status_lines(dict(seen[0], unchecked=5, unchecked_other_owner=3, oldest_unchecked_seconds=185)))
        self.assertIn("5 finding(s) not checked this pass (call budget or a failed read) (3 of them other-owner flags); oldest unchecked for 3m", lines)

    def seven_repos(self):
        repos = ["acme/r%d" % i for i in range(7)]
        for repo in repos:
            self.hub.open[repo] = {1: tri_issue(self.now, 1, created=3, updated=0.2, labels=["kind"], repo=repo)}   # unowned: a T1
        self.engine.config["triage"]["repos"] = repos
        return repos

    def test_the_default_budget_covers_a_seven_repo_fleet_in_two_passes(self):
        self.assertEqual(sb.TRIAGE_CALLS_PER_PASS, 30)
        repos = self.seven_repos()
        self.world.tick(1)
        sb.triage_pass(self.engine, [], self.world.clock.now(), ())
        first = len(self.hub.calls)
        self.assertLessEqual(first, 30)
        self.world.tick(1)
        sb.triage_pass(self.engine, [], self.world.clock.now(), ())
        read = {r for r, u in self.engine.triage.units if u == "issues"}
        self.assertEqual(read, set(repos))                          # every repo's issues are in after two passes
        self.assertTrue(all((r, u) in self.engine.triage.units for r in repos
                            for u in ("issues", "comments", "closed:osuser:awaiting-user", "closed:osuser:awaiting-cos")))
        self.assertLessEqual(len(self.hub.calls), 60)

    def test_unchecked_reaches_zero_in_steady_state_and_the_cache_keeps_it_cheap(self):
        self.seven_repos()
        for _ in range(8):
            self.world.tick(1)
            sb.triage_pass(self.engine, [], self.world.clock.now(), ())
        current = sb.triage_summary(self.world.state)
        self.assertEqual((current["unchecked"], current["unchecked_units"], current["counts"]), (0, {}, {"T1": 7}))
        calls = len(self.hub.calls)
        for _ in range(5):                                             # inside the 15-minute cache: no gh call at all
            self.world.tick(1)
            sb.triage_pass(self.engine, [], self.world.clock.now(), ())
        self.assertEqual(len(self.hub.calls), calls)

    def test_the_budget_is_configurable_and_the_cap_is_enforced(self):
        self.seven_repos()
        worst = 0
        for _ in range(6):
            before = len(self.hub.calls)
            self.world.tick(1)
            self.go(passes=0)
            self.engine.config["triage"]["calls_per_pass"] = 8
            sb.triage_pass(self.engine, [], self.world.clock.now(), ())
            worst = max(worst, len(self.hub.calls) - before)
        self.assertLessEqual(worst, 8)
        base = {"opencode": FAKE_OPENCODE}
        self.assertEqual(sb.validate_config(dict(base, triage={"calls_per_pass": 100}))["triage"]["calls_per_pass"], 100)
        for bad in ({"calls_per_pass": 101}, {"calls_per_pass": 3}, {"calls_per_pass": "30"}, {"pass_seconds": 0},
                    {"pass_seconds": 61}):
            with self.assertRaises(sb.ConfigError):
                sb.validate_config(dict(base, triage=bad))

    def test_the_precision_sheet_is_local_deduplicated_and_summarised(self):
        import importlib.machinery, importlib.util
        loader = importlib.machinery.SourceFileLoader("triage_sample", str(REPO / "bin" / "triage-sample"))
        spec = importlib.util.spec_from_loader("triage_sample", loader)
        tool = importlib.util.module_from_spec(spec)
        loader.exec_module(tool)
        self.charter()
        self.add(170, created=3, updated=0.2, labels=["kind"])
        self.add(171, created=3, updated=0.2, labels=["kind"])
        self.go()
        self.world.tick(60)
        self.go(passes=1)
        out = Path(self.home) / "sheet.jsonl"
        code = tool.main(["--audit", str(self.world.audit_path), "--out", str(out), "--days", "1"])
        self.assertEqual(code, 0)
        rows = [json.loads(l) for l in out.read_text().splitlines()]
        self.assertEqual(sorted((r["rule"], r["ref"]) for r in rows), [("T1", "acme/api#170"), ("T1", "acme/api#171")])
        self.assertEqual({(r["label"], r["note"]) for r in rows}, {(None, None)})
        self.assertEqual(oct(out.stat().st_mode & 0o777), "0o600")
        rows[0]["label"], rows[1]["label"] = "TP", "fp"
        out.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
        text = tool.format_summary(tool.summarise(str(out)))
        self.assertIn("T1      1    1           0  50%", text)
        self.assertEqual(tool.main(["--audit", str(self.world.audit_path), "--out", str(REPO / "triage-sheet.jsonl")]), 2)
        self.assertFalse((REPO / "triage-sheet.jsonl").exists())     # refused inside a git working tree

    def test_triage_false_turns_it_fully_off(self):
        self.engine.config["triage"] = False
        sb.triage_pass(self.engine, [], self.now, ())
        self.assertEqual((self.hub.calls, getattr(self.engine, "triage", None)), ([], None))


class TestTriageDigest(Base):
    """#349: the stale digest: one per pass, a backoff, changes, parked, 'seen, leave', the cost figure. It reuses the triage
    harness's setup without inheriting (and so re-running) its tests."""
    DAY = 86400
    COS, USER = TestTriage.COS, TestTriage.USER

    def setUp(self):
        Base.setUp(self)
        self.world = World(self, agents=(), config={"github_repos": ["acme/api"]})
        self.world.add_agent("cos", fleet={"role": "chief-of-staff"})
        self.hub = FakeTriageHub()
        self.engine = self.world.engine
        self.engine.hub = self.hub
        self.prs, self.pr_calls = {}, []
        self.engine.gh_runner = self.pr_runner
        self.engine.config["awaiting_label"], self.engine.config["awaiting_cos_label"] = self.USER, self.COS
        self.engine.config["triage"] = dict(sb.TRIAGE_DEFAULTS, repos=["acme/api"], our_logins=["bot"])
        self.engine.discover(self.world.clock.now())
        self.hub.open["acme/api"] = {}

    pr_runner = TestTriage.pr_runner
    add = TestTriage.add
    bound = TestTriage.bound

    def passes(self, days, step=1, **cfg):
        """Run one pass every `step` days for `days` days (a first pass at day 0); return [(day, [(rule, ref)])] of the digests sent."""
        self.engine.config["triage"].update(enabled=True, **cfg)
        sent, real = [], sb.triage_queue_fact
        def spy(state, due, *a, **k):
            sent.append((day, list(due)))
            return real(state, due, *a, **k)
        with mock.patch.object(sb, "triage_queue_fact", spy):
            for day in range(0, days + 1, step):
                if day:
                    self.world.tick(step * self.DAY)
                self.world.tick(1)
                sb.triage_pass(self.engine, [], self.world.clock.now(), ())
        return sent

    def refs(self, digest):
        return sorted({ref for _, ref in digest[1]})

    def test_s1_twelve_items_are_one_digest_and_an_empty_pass_sends_nothing_s8(self):
        for n in range(100, 112):
            self.add(n, created=3, updated=0.2, labels=["kind"])
        sent = self.passes(0)
        self.assertEqual(len(sent), 1)
        self.assertEqual(len(self.refs(sent[0])), 12)
        self.assertEqual(len([k for k in self.engine.triage.facts if "summary" not in k]), 1)
        self.hub.open["acme/api"] = {}
        self.engine.triage.units.clear()
        self.assertEqual(self.passes(0), [])                       # S8: nothing stale, nothing sent

    def test_s2_an_unchanged_item_surfaces_after_1_then_3_then_7_days_then_weekly(self):
        self.add(140, created=30, updated=20, labels=["kind"])   # past every SLA from the first pass, so no new finding appears later
        sent = self.passes(26)
        self.assertEqual([d for d, _ in sent], [0, 1, 4, 11, 18, 25])   # the fixed re-alarm would show 27

    def test_s3_a_changed_item_surfaces_at_once_and_its_backoff_restarts(self):
        self.add(140, created=3, updated=0.2, labels=["kind"])
        self.passes(1)                                             # shown on day 0 and day 1: next step is 3 days
        self.world.tick(3600)
        self.add(140, created=3, updated=0.01, labels=["kind"])     # a new comment: it was updated just now
        self.engine.triage.units.clear()
        self.assertEqual(len(self.passes(0)), 1)                   # surfaced at once
        self.assertEqual([d for d, _ in self.passes(2)], [1])      # and the next step is 1 day, not 3 or 7

    def test_s4_parked_with_a_future_date_is_skipped_a_past_date_and_an_invalid_one_surface_and_the_invalid_is_flagged_once(self):
        now = self.world.clock.now()
        day = lambda d: sb.iso(now + d * self.DAY)[:10]
        self.add(150, created=5, updated=4, labels=["osuser:parked"], body="Parked until: %s" % day(30))
        self.add(151, created=5, updated=4, labels=["osuser:parked"], body="Parked until: %s" % day(-5))
        self.add(152, created=5, updated=4, labels=["osuser:parked"], body="parked, see later")
        sent = self.passes(1)
        self.assertEqual(self.refs(sent[0]), ["acme/api#151", "acme/api#152"])   # the future park never surfaces; a bad date is not a park
        facts = [t for k, (t, _) in self.engine.triage.facts.items() if "summary" not in k]
        flags = [t for t in facts if "without a valid" in t and "api#152" in t]
        self.assertEqual(len(flags), 1)                            # flagged once
        later = [self.refs(d) for d in sent[1:]]
        self.assertNotIn(["acme/api#150"], later)
        audit = [e for e in self.world.audit() if e["event"] == "triage.parked_invalid"]
        self.assertEqual([e["detail"]["ref"] for e in audit], ["acme/api#152"])

    def test_s11_a_bad_parked_date_is_listed_in_the_first_digest_flagged_once_and_a_muted_item_stays_hidden(self):
        self.add(170, created=5, updated=4, labels=["osuser:parked"], body="Parked until: someday")
        self.add(171, created=3, updated=0.2, labels=["kind"])
        sb.triage_digest.mute_command(str(self.world.state), "seen-leave", "acme/api#171", self.world.clock.now())
        sent = self.passes(2)
        self.assertEqual(self.refs(sent[0]), ["acme/api#170"])                 # listed at once, the muted item never
        self.assertNotIn("acme/api#171", [r for d in sent for r in self.refs(d)])
        flags = [t for k, (t, _) in self.engine.triage.facts.items() if "without a valid" in t]
        self.assertEqual(len(flags), 1)                                         # 1 flag line in 3 passes

    def test_s10_nothing_on_day_two_and_the_item_on_day_four(self):
        self.add(140, created=30, updated=20, labels=["kind"])
        sent = self.passes(4)
        self.assertEqual([d for d, _ in sent], [0, 1, 4])                       # day 2 (and 3) are quiet

    def test_s12_the_cost_figure_counts_characters_and_estimates_tokens_at_a_quarter(self):
        now = self.world.clock.now()
        for size in (200, 400, 600):
            sb.triage_digest.cost_record(str(self.world.state), now, "x" * size)
        cost = sb.triage_digest.cost_read(str(self.world.state))
        self.assertEqual(cost["days"][sb.triage_digest.day_of(now)], {"messages": 3, "chars": 1200})
        line = sb.triage_digest.cost_lines(cost, sb.triage_digest.day_of(now))[-1]
        self.assertIn("1200 chars, ~300 tokens", line)

    # -- #406: warm up first, then at most one digest per hour

    def stepped(self, steps, seconds=60, every=None, **cfg):
        """Passes `seconds` apart; returns [(step, [(rule, ref)])] of the digests sent, and the digest state seen at each step."""
        self.engine.config["triage"].update(enabled=True, **cfg)
        sent, states, real = [], [], sb.triage_queue_fact
        def spy(state, due, *a, **k):
            sent.append((step, list(due)))
            return real(state, due, *a, **k)
        with mock.patch.object(sb, "triage_queue_fact", spy):
            for step in range(steps):
                self.world.tick(seconds if step else 1)
                sb.triage_pass(self.engine, [], self.world.clock.now(), ())
                if every:
                    every(step)
                states.append(dict(self.engine.triage.current.get("digest") or {}))
        return sent, states

    def test_s1_nothing_is_delivered_until_every_finding_is_checked_then_one_digest(self):
        for n in range(100, 112):
            self.add(n, created=3, updated=0.2, labels=["kind"])
        sent, states = self.stepped(40, seconds=1, calls_per_pass=4)
        self.assertGreaterEqual(len([s for s in states if s.get("state") == "warming"]), 1)    # it did hold at least one pass
        self.assertEqual(len(sent), 1)
        self.assertEqual(len({ref for _, ref in sent[0][1]}), 12)                                 # 12 of 12 in the one digest
        first = [i for i, s in enumerate(states) if s.get("state") != "warming"][0]
        self.assertEqual(sent[0][0], first)                                                        # and not before the sweep ended

    def test_s2_a_finding_that_qualifies_inside_the_hour_waits_and_goes_in_the_next_digest(self):
        self.add(140, created=3, updated=0.2, labels=["kind"])
        def later(step):
            if step == 10:
                self.add(141, created=3, updated=0.2, labels=["kind"])
                self.engine.triage.units.clear()
        sent, _ = self.stepped(75, every=later)
        self.assertEqual([step for step, _ in sent], [0, 60])
        self.assertEqual({ref for _, ref in sent[0][1]}, {"acme/api#140"})
        self.assertIn("acme/api#141", {ref for _, ref in sent[1][1]})

    def test_s3_held_findings_all_go_out_together_and_the_first_items_backoff_has_not_moved(self):
        self.add(140, created=3, updated=0.2, labels=["kind"])
        def later(step):
            if step == 10:
                for n in (150, 151, 152):
                    self.add(n, created=3, updated=0.2, labels=["kind"])
                self.engine.triage.units.clear()
        sent, _ = self.stepped(75, every=later)
        self.assertEqual({ref for _, ref in sent[1][1]} >= {"acme/api#150", "acme/api#151", "acme/api#152"}, True)
        rec = self.engine.triage.seen["T1 acme/api#140"] if "T1 acme/api#140" in self.engine.triage.seen else [r for k, r in self.engine.triage.seen.items() if k.endswith("#140")][0]
        self.assertEqual(rec["n"], 1)                                                              # not advanced by the held pass

    def test_s4_a_restart_with_the_memory_intact_neither_re_warms_nor_resets_the_hour(self):
        self.add(140, created=3, updated=0.2, labels=["kind"])
        sent, _ = self.stepped(1)
        self.assertEqual(len(sent), 1)
        self.engine.triage = sb.TriageState()                                                      # a restart: memory rebuilt from the files
        self.add(141, created=3, updated=0.2, labels=["kind"])
        sent, states = self.stepped(10)
        self.assertEqual(sent, [])                                                                 # inside the hour: nothing
        self.assertEqual({s.get("state") for s in states}, {"held"})                               # and it is not warming up again

    def test_s5_a_lost_memory_file_warms_up_again_and_delivers_one_digest_after_the_sweep(self):
        for n in range(100, 112):
            self.add(n, created=3, updated=0.2, labels=["kind"])
        sent, _ = self.stepped(40, seconds=1, calls_per_pass=4)
        self.assertEqual(len(sent), 1)
        (self.world.state / sb.triage_digest.SEEN_FILE).write_text("{not json")
        self.engine.triage = sb.TriageState()
        self.engine.triage.units.clear()
        sent, states = self.stepped(40, seconds=1, calls_per_pass=4)
        self.assertGreaterEqual(len([s for s in states if s.get("state") == "warming"]), 1)
        self.assertEqual(len(sent), 1)
        self.assertEqual(len({ref for _, ref in sent[0][1]}), 12)

    def test_the_interval_is_validated_zero_means_every_pass_and_a_legacy_file_does_not_re_warm(self):
        for bad in (-1, "x", True):
            with self.assertRaises(sb.ConfigError):
                sb.validate_triage_config({"triage": {"digest_interval_minutes": bad}}, "cfg")
        sb.validate_triage_config({"triage": {"digest_interval_minutes": 0}}, "cfg")
        self.add(140, created=3, updated=0.2, labels=["kind"])
        sent, _ = self.stepped(3, seconds=1, digest_interval_minutes=0)
        self.assertEqual(len(sent), 1)                                                             # one finding: shown once (its backoff), not per pass
        self.add(141, created=3, updated=0.2, labels=["kind"])
        self.engine.triage.units.clear()
        sent, _ = self.stepped(1, seconds=1, digest_interval_minutes=0)
        self.assertEqual(len(sent), 1)                                                             # a new finding goes out at once: no hourly cap
        # a memory file written before the cadence existed: no `swept`, no `last`: it counts as swept and does not warm up again
        (self.world.state / sb.triage_digest.SEEN_FILE).write_text(json.dumps({"v": 1, "items": {}}))
        self.assertEqual(sb.triage_digest.load_meta(str(self.world.state)), {"known": True, "swept": True, "last": None})

    def test_a_warm_up_that_cannot_finish_ends_after_its_maximum_and_never_silences_the_digest_for_good(self):
        meta = {"known": False, "swept": False, "last": None}
        self.assertEqual(sb.triage_digest.gate(meta, 100, 5, 3600, 100), (False, {"state": "warming", "unchecked": 5}))
        self.assertEqual(sb.triage_digest.gate(meta, 100 + sb.triage_digest.WARMUP_MAX_SECONDS, 5, 3600, 100), (True, {"state": "ready"}))
        self.assertTrue(meta["swept"])

    def test_backoff_false_keeps_the_old_per_pass_behaviour_whole(self):
        self.add(140, created=3, updated=0.2, labels=["kind"])
        sent, states = self.stepped(1, seconds=1, backoff=False)
        self.add(141, created=3, updated=0.2, labels=["kind"])
        self.engine.triage.units.clear()
        more, states2 = self.stepped(3, seconds=1, backoff=False)
        self.assertEqual(len(sent) + len(more), 2)                                                 # a digest on each pass that had something new: no hourly cap
        self.assertEqual(states + states2, [{}, {}, {}, {}])                                       # and no cadence state at all

    def test_s6_status_says_warming_with_the_unchecked_count_and_when_the_next_digest_may_go_out(self):
        now = self.world.clock.now()
        base = {"counts": {}, "total": 0, "repos": 1, "at": sb.iso(now)}
        warming = "\n".join(sb.triage_status_lines(dict(base, digest={"state": "warming", "unchecked": 7})))
        self.assertIn("warming up", warming)
        self.assertIn("7 unchecked", warming)
        held = "\n".join(sb.triage_status_lines(dict(base, digest={"state": "held", "next_at": now + 40 * 60})))
        self.assertIn("next digest", held)
        self.assertIn("40m", held)

    def test_s5_seen_leave_mutes_until_a_change(self):
        self.add(160, created=3, updated=0.2, labels=["kind"])
        self.assertEqual(sb.triage_digest.mute_command(str(self.world.state), "seen-leave", "acme/api#160", self.world.clock.now())[0], 0)
        self.assertEqual(self.passes(14, step=1), [])               # 0 appearances over 14 days
        self.world.tick(60)
        self.add(160, created=3, updated=0.0001, labels=["kind"])    # a change after the mute
        self.engine.triage.units.clear()
        self.assertEqual(len(self.passes(0)), 1)                   # 1 appearance after the change
        self.assertEqual(sb.triage_digest.mute_command(str(self.world.state), "muted", None, 0)[1].count("api#160"), 1)
        self.assertEqual(sb.triage_digest.mute_command(str(self.world.state), "seen-leave", "not a ref", 0)[0], 2)

    def test_s6_status_shows_characters_and_tokens_for_seven_days_and_not_recorded_before_the_first(self):
        now = self.world.clock.now()
        self.add(140, created=3, updated=0.2, labels=["kind"])
        self.passes(0)
        seeded = {"v": 1, "since": sb.triage_digest.day_of(now - 6 * self.DAY),
                  "days": {sb.triage_digest.day_of(now - 3 * self.DAY): {"messages": 1, "chars": 400}}}
        (self.world.state / sb.triage_digest.COST_FILE).write_text(json.dumps(seeded))
        lines = "\n".join(sb.triage_status_lines(sb.triage_summary(self.world.state)))
        cost = [l for l in lines.splitlines() if " cost " in l]
        self.assertEqual(len(cost), 7)
        self.assertTrue(any("400 chars, ~100 tokens (chars/4)" in l for l in cost))
        self.assertTrue(all(("chars" in l) or ("not recorded" in l) for l in cost))
        self.assertEqual(sb.triage_status_lines({"counts": {}, "cost": None})[-1].strip(), "triage     cost per day: not recorded (nothing delivered yet)")

    def test_s7_a_corrupt_memory_file_surfaces_everything_once_and_is_rebuilt(self):
        for n in (140, 141, 142):
            self.add(n, created=3, updated=0.2, labels=["kind"])
        (self.world.state / sb.triage_digest.SEEN_FILE).write_text("{not json")
        sent = self.passes(0)
        self.assertEqual(len(self.refs(sent[0])), 3)
        self.assertEqual(len(json.loads((self.world.state / sb.triage_digest.SEEN_FILE).read_text())["items"]), 3)

    def test_backoff_false_restores_the_fixed_realarm(self):
        self.add(140, created=3, updated=0.2, labels=["kind"])
        self.assertEqual([d for d, _ in self.passes(3, backoff=False)], [0, 1, 2, 3])   # the fixed 24-hour re-alarm is back


class TestTriageAncestors(Base):
    """#396: T1 accepts any charter ancestor (up to TRIAGE_ANCESTOR_DEPTH links) as the owner; the walk reads memory only. It reuses the
    triage harness's setup without inheriting (and so re-running) its tests."""
    COS, USER = TestTriage.COS, TestTriage.USER

    def setUp(self):
        Base.setUp(self)
        self.world = World(self, agents=(), config={"github_repos": ["acme/api"]})
        self.world.add_agent("cos", fleet={"role": "chief-of-staff"})
        self.hub = FakeTriageHub()
        self.engine = self.world.engine
        self.engine.hub = self.hub
        self.prs, self.pr_calls = {}, []
        self.engine.gh_runner = self.pr_runner
        self.engine.config["awaiting_label"], self.engine.config["awaiting_cos_label"] = self.USER, self.COS
        self.engine.config["triage"] = dict(sb.TRIAGE_DEFAULTS, repos=["acme/api"], our_logins=["bot"])
        self.engine.discover(self.world.clock.now())
        self.hub.open["acme/api"] = {}
        self.add(1, created=30, updated=0.1, labels=["x:orchestrator", "kind"], assignees=["bot"], body="## Decision required\nx")

    pr_runner = TestTriage.pr_runner
    add = TestTriage.add
    go = TestTriage.go
    found = TestTriage.found
    only = TestTriage.only

    def child(self, number, parent):
        self.add(number, created=5, updated=0.2, parent=parent, labels=["kind"], body="Next: go")

    def test_s1_a_charter_at_any_depth_up_to_the_bound_is_an_owner(self):
        for number, parent in ((2, 1), (3, 2), (4, 3), (5, 4), (6, 5)):       # parent, grandparent, great-grandparent, and deeper
            self.child(number, parent)
        self.go()
        self.assertEqual(self.only("T1"), [])

    def test_s2_an_issue_with_no_charter_ancestor_still_gets_t1(self):
        self.add(10, created=5, updated=0.2, labels=["kind"], body="Next: go")
        self.child(11, 12)
        self.add(12, created=5, updated=0.2, labels=["kind"], body="Next: go")
        self.go()
        self.assertEqual(self.only("T1"), ["acme/api#10", "acme/api#11", "acme/api#12"])

    def test_s3_a_cycle_and_a_too_deep_chain_end_the_walk_without_reads_or_repeats(self):
        for number, parent in ((20, 22), (21, 20), (22, 21)):                    # a cycle of three
            self.child(number, parent)
        previous = 1
        for number in range(30, 50):                                             # 20 levels, the charter only at the top
            self.child(number, previous)
            previous = number
        self.go(passes=3)
        t1 = self.only("T1")
        self.assertEqual(sorted(t1)[:3], ["acme/api#20", "acme/api#21", "acme/api#22"])
        self.assertEqual(len(t1), len(set(t1)))                                  # each at most once
        self.assertNotIn("acme/api#30", t1)                                      # within the bound: owned
        self.assertIn("acme/api#49", t1)                                         # beyond it: the walk ended
        self.assertFalse([c for c in self.hub.calls if "/parent" in c])          # the walk reads nothing

    def test_s4_a_parent_that_was_not_read_is_unknown_never_a_missing_owner(self):
        self.child(60, 999)
        self.go()
        self.assertEqual(self.only("T1"), [])

    def test_s4b_t11_never_fires_for_an_unresolved_chain_but_still_for_a_fully_read_orphan(self):
        self.world.add_agent("coder", fleet={"role": "coder", "issue": 81, "repo": "acme/api"})   # an agent works on 81 (no T1), as in the T11 test above
        self.engine.discover(self.world.clock.now())
        self.world.tick(sb.TRIAGE_TTL + 5)
        self.add(80, created=5, updated=3, parent=999, labels=["kind"], body="Next: go")      # middle parent 999 was not read (a capped list)
        self.add(81, created=5, updated=3, labels=["kind"], body="Next: go")                  # chain read completely, no charter
        self.add(82, created=5, updated=3, parent=1, labels=["kind"], body="Next: go")        # chain reaches a charter
        self.go()
        self.assertEqual(self.only("T11"), ["acme/api#81"])

    def test_s5_a_muted_item_stays_muted_across_a_restart_of_the_memory(self):
        self.add(70, created=5, updated=0.2, labels=["kind"], body="Next: go")
        self.go(enabled=True)
        self.assertEqual(len([k for k in self.engine.triage.facts if "summary" not in k]), 1)
        self.engine.triage.facts.clear()
        sb.triage_digest.mute_command(str(self.world.state), "seen-leave", "acme/api#70", self.world.clock.now())
        self.engine.triage = sb.TriageState()                                    # a daemon restart: memory rebuilt from the files
        self.world.tick(3 * 86400)
        self.go(enabled=True)
        self.assertEqual([k for k in self.engine.triage.facts if "summary" not in k], [])
        self.world.tick(60)
        self.add(70, created=5, updated=0.001, labels=["kind"], body="Next: go")     # a change after the mute
        self.engine.triage = sb.TriageState()
        self.go(enabled=True)
        self.assertEqual(len([k for k in self.engine.triage.facts if "summary" not in k]), 1)


class TestCaptainTriage(TestTriage):
    def test_t6_shows_the_hold_reasons_and_a_label_held_pr_is_not_t7(self):
        self.charter()
        old = sb.iso(self.now - 3 * 86400)
        decisions = [{"id": "pr:acme/api#60", "kind": "captain", "tier": "human", "repo": "acme/api", "number": 60,
                      "since": old, "holds": ["security"]}]
        self.add(60, created=0.4, pr=True, labels=["tester:merge-captain"])
        self.describe_pr(60)
        self.go(decisions)
        self.assertEqual(self.only("T6"), ["acme/api#60"])
        row = [e for e in self.world.audit() if e["event"] == "triage.finding" and e["detail"]["rule"] == "T6"][0]
        self.assertEqual(row["detail"]["evidence"]["holds"], ["security"])
        self.assertEqual(self.only("T7"), [])                                    # held by its label: T6's, not T7's


class TestRedCi(Base):
    """#1141: a required check failing at a worker-owned open head, and a red or green default branch, are told once. Real catch-up judge, fakes and temp dirs."""
    REPO = "acme-org/widget-service"

    def setUp(self):
        super().setUp()
        self.world = World(self, agents=(), config={"github_repos": [self.REPO]})
        self.world.add_agent("cos", fleet={"role": "chief-of-staff"})
        self.world.add_agent("orch", fleet={"role": "orchestrator", "charter": 1, "repo": self.REPO})
        self.world.add_agent("other", fleet={"role": "orchestrator", "charter": 2, "repo": "acme-org/other-service"})
        self.world.add_agent("worker", fleet={"role": "coder", "issue": 7, "repo": self.REPO, "reports_to": "orch"})
        self.engine = self.world.engine
        self.engine.config["red_ci_required"] = {self.REPO: ["build"]}
        self.engine.discover(self.world.clock.now())
        self.source = sb.RedCiFacts()
        self.source.bind(self.engine)
        self.rid = 100

    def run_rec(self, conclusion, head="h1", name="build", pr=7, branch="main", status="completed", rid=None, attempt=1):
        self.rid = rid or self.rid + 1
        rec = {"id": self.rid, "name": name, "status": status, "conclusion": conclusion, "head_sha": head, "head_branch": branch,
               "html_url": "https://example.test/run/%d" % self.rid, "created_at": "2026-10-24T10:%02d:00Z" % (self.rid % 60), "pull_requests": [{"number": pr}] if pr else [], "run_attempt": attempt}
        return rec

    def feed(self, *runs):
        self.world.tick(1)
        sb.red_ci_runs(self.engine, self.REPO, list(runs), self.world.clock.now(), lambda n: self.prs.get(n))

    prs = {}   # the present record of each pull request; a missing number is an unreadable one

    def present(self, number, head, state="open", merged=False):
        self.prs = {**self.prs, number: {"state": state, "merged": merged, "head": {"sha": head}}}

    def lines(self, name):
        self.engine.sources = [self.source]
        return [f.summary for f in self.engine.collect_facts()[0] if f.recipient == name]

    def test_failure_once_per_head_and_check(self):
        self.feed(self.run_rec("failure", "h1"))
        self.assertEqual(len(self.lines("orch")), 1)
        self.assertIn("h1", self.lines("orch")[0])
        self.assertIn("https://example.test/run/", self.lines("orch")[0])
        self.feed(self.run_rec("failure", "h1", rid=101))
        self.assertEqual(len(self.lines("orch")), 1)    # the same run again: none
        self.feed(self.run_rec("failure", "h2"))
        self.assertEqual(len(self.lines("orch")), 2)    # a new head is a new event
        self.assertEqual(self.lines("cos"), [])
        self.assertEqual(self.lines("other"), [])

    def test_restart_does_not_repeat(self):
        self.feed(self.run_rec("failure", "h1", rid=101))
        self.engine.red_ci = None
        self.feed(self.run_rec("failure", "h1", rid=101))
        self.assertEqual(len(self.lines("orch")), 1)

    def test_nothing_for_quiet_conclusions_or_unrequired_or_unowned(self):
        for conclusion, status in (("cancelled", "completed"), ("skipped", "completed"), ("neutral", "completed"), (None, "in_progress")):
            self.feed(self.run_rec(conclusion, "h9", status=status))
        self.feed(self.run_rec("failure", "h9", name="lint"))       # not required
        self.present(55, "h9")
        self.feed(self.run_rec("failure", "h9", pr=55))             # no worker owns #55: only the Chief of Staff, once
        self.assertEqual(self.lines("orch"), [])
        self.assertEqual(len(self.lines("cos")), 1)
        self.assertIn("no worker owns", self.lines("cos")[0])
        self.feed(self.run_rec("failure", "h9", pr=55, name="build", rid=self.rid))
        self.assertEqual(len(self.lines("cos")), 1)

    def test_rerun_failing_again_at_same_head_is_new(self):
        self.feed(self.run_rec("failure", "h1", rid=101))
        self.feed(self.run_rec("failure", "h1", rid=101, attempt=2))
        self.assertEqual(len(self.lines("orch")), 2)
        self.feed(self.run_rec("failure", "h1", rid=150))
        self.assertEqual(len(self.lines("orch")), 3)

    def unowned(self):
        return [l for l in self.lines("cos") if "no worker owns" in l]

    def test_unowned_once_per_head_and_check_across_restart_and_rerun(self):   # #1378 S2, S3
        self.present(1304, "aaa111")
        self.feed(self.run_rec("failure", "aaa111", pr=1304, rid=500))
        self.engine.red_ci = None
        self.feed(self.run_rec("failure", "aaa111", pr=1304, rid=500))
        self.engine.red_ci = None
        self.feed(self.run_rec("failure", "aaa111", pr=1304, rid=501, attempt=2))
        self.assertEqual(len(self.unowned()), 1)

    def test_unowned_new_head_alerts_once_more(self):   # S7
        self.present(1304, "aaa111")
        self.feed(self.run_rec("failure", "aaa111", pr=1304))
        self.present(1304, "bbb222")
        self.feed(self.run_rec("failure", "bbb222", pr=1304))
        self.feed(self.run_rec("failure", "bbb222", pr=1304, rid=900))
        self.assertEqual(len(self.unowned()), 2)

    def test_unowned_stale_head_is_silent(self):   # S4: the recorded shape of #1304; the read holds no newer run
        self.present(1304, "bbb222")
        self.feed(self.run_rec("failure", "aaa111", pr=1304))
        self.assertEqual(self.unowned(), [])

    def test_unowned_closed_or_merged_is_silent(self):   # S5
        self.present(7, "h1", state="closed")
        self.present(8, "h1", state="closed", merged=True)
        self.feed(self.run_rec("failure", "h1", pr=7), self.run_rec("failure", "h1", pr=8))
        self.assertEqual(self.unowned(), [])

    @contextlib.contextmanager
    def mutant(self, owner, name, old, new):
        """Run with `owner.name` rebuilt from its source with `old` replaced by `new`; the old text must be present (else the mutation did not apply)."""
        source = textwrap.dedent(inspect.getsource(getattr(owner, name)))
        self.assertIn(old, source, "the mutation did not apply to %s" % name)
        original = getattr(owner, name)
        exec(compile(source.replace(old, new, 1), "<mutant %s>" % name, "exec"), vars(owner))
        try:
            yield
        finally:
            setattr(owner, name, original)

    def test_unowned_mutant_key_without_the_head_misses_a_new_head(self):   # #1378: applied by hand too; S7 fails under it
        with self.mutant(sb.load_module("red_ci"), "unowned_key", 'clean(head, 64).replace(":", "_")', '""'):
            self.present(1304, "aaa111")
            self.feed(self.run_rec("failure", "aaa111", pr=1304))
            self.present(1304, "bbb222")
            self.feed(self.run_rec("failure", "bbb222", pr=1304))
            self.assertEqual(len(self.unowned()), 1)   # the real key gives 2 (test_unowned_new_head_alerts_once_more)

    def test_unowned_mutant_without_the_state_check_alerts_a_closed_pr(self):   # #1378: applied by hand too; S5 fails under it
        old = 'pr.get("state") == "open" and not pr.get("merged") and '
        with self.mutant(sb, "red_ci_runs", old, ""):
            self.present(55, "h1", state="closed")
            self.present(56, "h2", state="closed", merged=True)   # #7 is owned by a worker: 55 and 56 are unowned
            self.feed(self.run_rec("failure", "h1", pr=55))
            self.feed(self.run_rec("failure", "h2", pr=56))
            self.assertEqual(len(self.unowned()), 2)   # the real code gives none (test_unowned_closed_or_merged_is_silent)

    def test_unowned_unreadable_present_state_is_silent(self):   # S6
        self.prs = {}
        self.feed(self.run_rec("failure", "h1", pr=7))
        self.assertEqual(self.unowned(), [])

    def test_timed_out_and_startup_failure_are_red_others_silent(self):
        for i, (c, n) in enumerate((("timed_out", 1), ("startup_failure", 1), ("action_required", 0), ("stale", 0))):
            self.feed(self.run_rec(c, "t%d" % i))
        self.assertEqual(len(self.lines("orch")), 2)

    def test_missing_status_is_unknown_and_green_without_red_memory_is_silent(self):
        module = sb.load_module("red_ci")
        self.assertEqual(module.colour({"conclusion": "failure"}), "none")
        self.feed(self.run_rec("success", "m1", pr=None))
        self.assertEqual(self.lines("cos"), [])

    def test_a_failed_send_does_not_record_the_memory(self):
        real = self.engine._note
        calls = []
        def boom(kind, *a, **k):
            if kind == "red_ci.sent" and not calls:
                calls.append(1)
                raise RuntimeError("boom")
            return real(kind, *a, **k)
        with mock.patch.object(self.engine, "_note", boom):
            self.feed(self.run_rec("failure", "h1", rid=101))
        self.assertEqual(self.engine.red_ci.told, {})
        self.feed(self.run_rec("failure", "h1", rid=101))
        self.assertEqual(len(self.lines("orch")), 1)

    def test_hostile_text_is_cleaned(self):
        hostile = "bad\x1b[31m\nname `*[x](y)*` <b>" + "z" * 500
        self.engine.config["red_ci_required"] = {self.REPO: ["*"]}
        self.feed(self.run_rec("failure", "h1", name=hostile))
        text = self.lines("orch")[0]
        self.assertLess(len(text), 600)
        for bad in ("\x1b", "\n", "`", "<b>", "["):
            self.assertNotIn(bad, text)

    def test_an_older_head_of_a_moved_on_pull_request_is_skipped(self):
        self.feed(self.run_rec("failure", "old", rid=101), self.run_rec("success", "new", name="lint", rid=102))
        self.assertEqual(self.lines("orch"), [])

    def test_unset_required_means_every_workflow_and_the_config_is_validated(self):
        self.engine.config.pop("red_ci_required")
        self.feed(self.run_rec("failure", "h1", name="anything"))
        self.assertEqual(len(self.lines("orch")), 1)
        for bad in ("x", {"r": "build"}, {"r": []}, {"r": [3]}):
            with self.assertRaises(sb.ConfigError):
                sb.validate_red_ci_required({"red_ci_required": bad}, "t")

    def test_cap_drops_are_audited_but_branch_alarms_are_never_capped(self):
        for i in range(sb.RED_CI_PER_HOUR + 1):
            self.feed(self.run_rec("failure", "x%d" % i))
        self.assertEqual(len(self.lines("orch")), sb.RED_CI_PER_HOUR)
        self.feed(self.run_rec("failure", "m1", pr=None))
        self.assertEqual(len(self.lines("cos")), 1)

    def test_one_table_row_per_conclusion(self):
        import os
        module = sb.load_module("red_ci")
        expect = {"success": "green", "failure": "red", "timed_out": "red", "startup_failure": "red",
                  "cancelled": "none", "skipped": "none", "neutral": "none", "action_required": "none", "stale": "none"}
        for word, colour in expect.items():
            self.assertEqual(module.colour({"status": "completed", "conclusion": word}), colour, word)
            with mock.patch.dict(module.COLOUR, {word: "none" if colour != "none" else "red"}):
                self.assertNotEqual(module.colour({"status": "completed", "conclusion": word}), colour, word)
        self.assertEqual(module.colour({"status": "in_progress", "conclusion": None}), "none")
        self.assertEqual(set(module.COLOUR), set(expect))
        doc = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docs", "switchboard.md")).read()
        for word in expect:
            self.assertIn("`%s`" % word, doc)
        for field in module.FIELDS:
            self.assertIn("`%s`" % field, doc)

    def test_red_branch_alarm_receivers_and_green(self):
        self.feed(self.run_rec("failure", "m1", pr=None))
        for name in ("orch", "cos"):
            self.assertEqual(len(self.lines(name)), 1, name)
        self.assertEqual(self.lines("other"), [])
        self.assertEqual(self.lines("worker"), [])
        self.feed(self.run_rec("failure", "m1", pr=None))
        self.assertEqual(len(self.lines("orch")), 1)
        self.feed(self.run_rec("success", "m2", pr=None))
        for name in ("orch", "cos"):
            self.assertEqual(len(self.lines(name)), 2, name)
            self.assertTrue(any("green again" in l for l in self.lines(name)))

    def test_cancelled_default_run_alarms_nobody(self):
        self.feed(self.run_rec("cancelled", "m1", pr=None))
        self.assertEqual(self.lines("cos") + self.lines("orch"), [])

    def test_no_orchestrator_remembers_nothing(self):
        self.engine.config["red_ci_required"] = {self.REPO: ["build"]}
        self.engine.discovery.agents.pop("orch")
        self.feed(self.run_rec("failure", "h1"))
        self.assertEqual(self.engine.red_ci.told, {})

    def test_hourly_bound(self):
        for i in range(sb.RED_CI_PER_HOUR + 5):
            self.feed(self.run_rec("failure", "x%d" % i))
        self.assertEqual(len(self.lines("orch")), sb.RED_CI_PER_HOUR)

    def test_mutants_fail(self):
        def scenario():
            self.setUp()
            self.feed(self.run_rec("failure", "h1", rid=101)); self.feed(self.run_rec("failure", "h1", rid=101))
            repeat = len(self.lines("orch"))
            self.feed(self.run_rec("cancelled", "m0", pr=None))
            cancelled = len(self.lines("cos"))
            self.feed(self.run_rec("failure", "m1", pr=None)); self.feed(self.run_rec("success", "m2", pr=None))
            return repeat, cancelled, len(self.lines("cos"))
        self.assertEqual(scenario(), (1, 0, 2))
        module = sb.load_module("red_ci")
        real_tell = sb.red_ci_tell
        def repeating(engine, state, key, repo, text, names, now):
            state.told.pop(key, None)
            repeating.n += 1
            return real_tell(engine, state, key + "#%d" % repeating.n, repo, text, names, now)
        repeating.n = 0
        with mock.patch.object(sb, "red_ci_tell", repeating):
            self.assertNotEqual(scenario()[0], 1)
        with mock.patch.dict(module.COLOUR, {"cancelled": "red"}):
            self.assertNotEqual(scenario()[1], 0)
        with mock.patch.dict(module.COLOUR, {"success": "none"}):
            self.assertNotEqual(scenario()[2], 2)
        # mutant: the key drops the run id and attempt -> a re-run at the same head is lost
        def no_run_key(repo, number, head, check, run_id=0, attempt=1):
            return "pr:%s#%d:%s:%s" % (repo, number, head, check)
        with mock.patch.object(module, "pr_key", no_run_key):
            self.setUp()
            self.feed(self.run_rec("failure", "h1", rid=101)); self.feed(self.run_rec("failure", "h1", rid=101, attempt=2))
            self.assertNotEqual(len(self.lines("orch")), 2)
        # mutant: no cleaning
        with mock.patch.object(module, "clean", lambda t, cap=0: str(t)):
            self.setUp()
            self.engine.config["red_ci_required"] = {self.REPO: ["*"]}
            self.feed(self.run_rec("failure", "h1", name="a\nb"))
            self.assertIn("\n", self.lines("orch")[0])
        # mutant: the cap also drops branch alarms
        real_tell = sb.red_ci_tell
        with mock.patch.object(sb, "red_ci_tell", lambda e, st, k, r, t, n, now, capped=True: real_tell(e, st, k, r, t, n, now, True)):
            self.setUp()
            for i in range(sb.RED_CI_PER_HOUR):
                self.feed(self.run_rec("failure", "y%d" % i))
            self.feed(self.run_rec("failure", "m1", pr=None))
            self.assertEqual(self.lines("cos"), [])

    def test_table_is_complete_and_agrees_with_the_existing_notice(self):
        module = sb.load_module("red_ci")
        known = {"success", "failure", "neutral", "cancelled", "skipped", "timed_out", "action_required", "stale", "startup_failure"}
        self.assertEqual(set(module.COLOUR), known)
        self.assertEqual(module.colour({"status": "in_progress", "conclusion": "failure"}), "none")
        self.assertEqual(module.colour({"conclusion": "unheard-of"}), "none")
        doc = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "switchboard.md")).read()
        for word, action in module.COLOUR.items():   # the docs table and the code table agree row by row
            self.assertRegex(doc, r"`%s`[^\n]*\b%s\b" % (word, {"red": "red", "green": "green", "none": "(silent|none)"}[action]), word)
        self.assertEqual({w for w, a in module.COLOUR.items() if a == "red"}, {"failure", "timed_out", "startup_failure"})

    def test_unowned_note_is_not_new_for_a_rerun(self):   # #1378: the key is (PR, head, check), never the run id or the attempt
        self.present(55, "h9")
        self.feed(self.run_rec("failure", "h9", pr=55, rid=201))
        self.feed(self.run_rec("failure", "h9", pr=55, rid=201, attempt=2))
        self.assertEqual(len(self.lines("cos")), 1)

    def test_config_warns_on_matrix_job_names_and_validates_default_branches(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            sb.validate_config({"github_repos": [self.REPO], "red_ci_required": {self.REPO: ["test (ubuntu-latest)"]}})
        self.assertIn("matrix JOB name", err.getvalue())
        for bad in ({"a/b": ""}, [1], {"a/b": 3}):
            with self.assertRaises(sb.ConfigError):
                sb.validate_config({"github_repos": [self.REPO], "default_branches": bad})
