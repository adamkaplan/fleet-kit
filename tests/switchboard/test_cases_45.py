"""Test classes moved out of bin/test-switchboard (text unchanged): cases_45."""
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


class TestExternalDecisionSync(ExternalWorld):
    def test_off_means_no_call_and_no_file(self):
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos"])
        self.say("api-orch", "question", "Which table?")
        self.run_pass()
        self.run_pass()
        self.assertEqual(self.fake.calls, [])
        self.assertEqual(sorted(p.name for p in self.world.state.iterdir() if p.name.startswith("external")), [])
        self.assertEqual([e for e in self.file_body()["errors"] if e["source"] == "external"], [])
        self.assertNotIn("external", self.cmd("you", "status")["out"])

    def test_enabled_but_a_repo_not_listed_is_not_sent(self):
        self.turn_on(repos=[WEB])
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos"])
        self.run_pass()
        self.assertEqual(self.fake.calls, [])

    def test_raise_revise_tier_change_and_withdraw(self):
        self.turn_on()
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos"])
        self.gh.issue(WEB, 4, "Pick the cache layer", labels=["me:awaiting-user"])           # a repo not switched on
        self.ask_permission("api-coder")                                                         # a permission: local only
        self.prs[7] = pr_view_json()
        self.cmd("api-coder", "notice", "pr", "acme/api#7", "look")                              # a notice: local only
        self.say("api-orch", "question", "Which table should hold the totals?", 6)
        self.run_pass()
        self.assertEqual(sorted(i["decision"]["kind"] for i in self.fake.items.values()), ["issue", "report"])
        self.assertEqual(sorted((i["decision"]["kind"], i["floor"]) for i in self.fake.items.values()),
                         [("issue", "floor-b"), ("report", "floor-b")])
        self.assertTrue(all(c[0] == "raise" for c in self.fake.calls))
        self.assertEqual(len(self.fake.calls), 2, "the permission, the notice and the other repo stayed local")
        # the same pass again: nothing more to say
        self.run_pass()
        self.assertEqual(len(self.fake.calls), 2)
        # a re-asked question is a revise of the same item, not a second one
        before = self.ext_of("report")
        self.say("api-orch", "question", "Which table, really? The first answer is moot.", 6)
        self.run_pass()
        self.run_pass()
        self.assertEqual(self.ext_of("report"), before)
        self.assertEqual(len(self.fake.items), 2)
        self.assertEqual(self.fake.items[before]["revisions"], [1, 2])
        self.assertIn("really", self.fake.items[before]["decision"]["title"])
        # escalating is a tier change
        self.assertEqual(self.cmd("cos", "decisions", "escalate", "api#2")["code"], 0)
        self.run_pass()
        self.assertEqual(self.fake.items[self.ext_of("issue")]["floor"], "floor-c")
        # resolving withdraws it
        self.assertEqual(self.cmd("you", "decisions", "resolve", "api#2")["code"], 0)  # escalated: the owner's tier, so you resolve it
        self.run_pass()
        self.assertEqual(self.fake.items[self.ext_of("issue")]["state"], "withdrawn")

    @mock.patch.object(sb, "adoption_pass", new=lambda *a, **k: None)   # #838: a boss that is gone is replaced by an adoption within a pass; this test is about the pass that sees it unreadable first (adoption is TestAdoption's)
    def test_an_unreadable_boss_does_not_stop_an_answered_report_of_another_boss_leaving(self):
        """#80: web-orch is gone (its reports cannot be read); api-coder's answered question still leaves."""
        self.turn_on(repos=[API, WEB])
        self.say("api-coder", "question", "Which table should hold the totals?", 6)
        self.say("web-coder", "question", "Which cache layer?", 4)
        self.run_pass()
        self.assertEqual(len(self.fake.open_items()), 2)
        self.world.herdr.panes.pop(self.world.panes["web-orch"])
        self.send("api-orch", "api-coder", "use the totals table", 6)
        self.run_pass()
        self.run_pass()
        self.assertTrue([e for e in self.fresh()["errors"] if e["source"] == "reports"], "web-orch is unreadable")
        open_titles = sorted(i["decision"]["title"] for i in self.fake.open_items().values())
        self.assertEqual(len(open_titles), 1, open_titles)
        self.assertIn("cache", open_titles[0], "only the unreadable boss's report is kept")

    def test_the_stale_role_name_boss_does_not_freeze_withdrawals(self):
        """#80: a worker that reports to the role name `chief-of-staff` while the agent is `cos` raises no error."""
        self.turn_on()
        self.add_worker("alias-coder", boss="chief-of-staff")
        self.say("api-coder", "question", "Which table should hold the totals?", 6)
        self.run_pass()
        self.assertEqual([e for e in self.fresh()["errors"] if e["source"] == "reports"], [])
        self.send("api-orch", "api-coder", "use the totals table", 6)
        self.run_pass()
        self.run_pass()
        self.assertEqual(self.fake.open_items(), {})

    def test_the_outbox_retries_and_a_lost_answer_does_not_make_a_second_item(self):
        self.turn_on()
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos"])
        self.fake.lose_ack = True
        self.run_pass()
        self.assertEqual(len(self.fake.items), 1, "the write landed; its answer was lost")
        self.assertEqual(len(json.loads((self.world.state / "external-outbox.json").read_text())["ops"]), 1)
        self.run_pass(1)   # inside the backoff: no new try
        self.assertEqual(len(self.fake.calls), 1)
        self.run_pass(10)
        self.assertEqual(len(self.fake.items), 1, "the retry carried the same idempotency key")
        self.assertEqual(len(set(c[2] for c in self.fake.calls)), 1)
        self.assertEqual(json.loads((self.world.state / "external-outbox.json").read_text())["ops"], [])

    def test_a_down_adapter_is_a_visible_error_and_hides_nothing_locally(self):
        self.turn_on()
        self.fake.up = False
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos"])
        self.say("api-orch", "question", "Which table?")
        self.run_pass()
        body = self.file_body()
        self.assertEqual(sorted(d["kind"] for d in body["decisions"]), ["issue", "report"])
        self.assertEqual([e["error"] for e in body["errors"] if e["source"] == "external"],
                         ["external decision system is down: the fake is down"])
        self.assertIn("external  down: the fake is down; outbox 2", self.cmd("you", "status")["out"])
        self.assertEqual(self.fake.calls, [])
        # local answering still works while it is down
        self.assertEqual(self.cmd("you", "decisions", "resolve", "api#2")["code"], 0)
        self.fake.up = True
        self.run_pass()
        self.run_pass()
        self.assertEqual([i["decision"]["kind"] for i in self.fake.open_items().values()], ["report"])
        self.assertIn("external  ok; outbox 0", self.cmd("you", "status")["out"])

    def test_a_failing_read_of_a_source_is_not_an_answer_and_withdraws_nothing(self):
        self.turn_on()
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos"])
        self.run_pass()
        self.assertEqual(len(self.fake.open_items()), 1)
        with baseline_failing_source("github"):
            self.run_pass()
            self.run_pass()
        self.assertEqual(len(self.fake.open_items()), 1)

    def test_reconcile_rebuilds_the_link_table_from_the_adapter(self):
        self.turn_on()
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos"])
        self.run_pass()
        (self.world.state / "external-links.json").unlink()
        self.world.engine.external_sync = None
        self.run_pass()
        self.run_pass()
        self.assertEqual(len(self.fake.items), 1)
        links = json.loads((self.world.state / "external-links.json").read_text())["links"]
        self.assertEqual([l["external_id"] for l in links.values()], ["ext-1"])
        self.assertEqual([e["event"] for e in self.audit_events("external.linked")], ["external.linked"])

    def test_an_answer_is_applied_once_for_a_report_an_issue_and_a_batch(self):
        self.turn_on()
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-user"])                  # human tier
        self.say("api-coder", "question", "Which table should hold the totals?", 6)           # orchestrator tier
        self.assertEqual(self.raise_batch()["code"], 0)                                        # a batch, cos tier
        self.run_pass()
        self.assertEqual(len(self.fake.items), 3)
        report, batch = self.ext_of("report"), [e for e, i in self.fake.items.items() if i["decision"].get("batch")][0]
        issue = [e for e, i in self.fake.items.items() if i["decision"]["kind"] == "issue" and not i["decision"].get("batch")][0]
        first = self.event(report, by="project agent", text="use the totals table")
        self.event(report, by="project agent", eid=first)                                      # the same event again
        self.event(issue, by="human", text="postgres")
        self.event(batch, by="owner's agent", option_id="as_recommended", text="fine")
        before = self.mark()
        self.run_pass()
        sent = [t for t in self.notes_to("api-coder") if "Answered outside by the project agent" in t]
        self.assertEqual(len(sent), 1, "applied once, the duplicate ignored")
        self.assertFalse([t for t in self.notes_to("api-coder") if "answer changed" in t], "the duplicate is not a reversal")
        self.assertEqual(self.audit_events("external.reversed"), [])
        self.assertIn("use the totals table", sent[0])
        self.assertEqual(self.labels()["acme/api#2"], [], "the issue's labels are off")
        comments = [c["body"] for c in self.gh.comments[before["comments"]:]]
        self.assertTrue(any("Answered outside by the human: postgres" in c for c in comments), comments)
        self.assertTrue(any("Answer to this batch" in c for c in comments), comments)
        self.run_pass()
        self.assertEqual([d["id"] for d in self.file_body()["decisions"]], [])
        self.assertEqual(sorted(i["state"] for i in self.fake.items.values()), ["open", "open", "open"],
                         "answered outside: nothing is withdrawn outside")
        answered = self.audit_events("external.answered")
        self.assertEqual(sorted(e["detail"]["role"] for e in answered), ["human", "owner_agent", "project_agent"])

    def test_a_role_below_the_decisions_tier_is_not_applied(self):
        self.turn_on()
        self.gh.issue(API, 2, "A cos issue", labels=["me:awaiting-cos"])
        self.gh.issue(API, 3, "A human issue", labels=["me:awaiting-user"])
        self.run_pass()
        cos_item = [e for e, i in self.fake.items.items() if i["decision"]["display_id"] == "api#2"][0]
        human_item = [e for e, i in self.fake.items.items() if i["decision"]["display_id"] == "api#3"][0]
        self.event(cos_item, by="project agent")
        self.event(human_item, by="owner's agent")
        self.event(human_item, by="somebody else")
        before = self.mark()
        self.run_pass()
        self.assertEqual(self.labels()["acme/api#2"], ["me:awaiting-cos"])
        self.assertEqual(self.labels()["acme/api#3"], ["me:awaiting-user"])
        self.assertEqual(len(self.gh.comments), before["comments"])
        refused = self.audit_events("external.refused")
        self.assertEqual(len(refused), 3)
        self.run_pass()
        self.assertTrue(any("not applied" in n for n in self.fake.items[cos_item]["notes"]), "pushed back as a note")
        self.assertEqual(sorted(d["id"] for d in self.file_body()["decisions"]), ["api#2", "api#3"], "both stay")
        # equal or higher is applied
        self.event(cos_item, by="owner's agent")
        self.event(human_item, by="human")
        self.run_pass()
        self.assertEqual(self.labels()["acme/api#2"], [])
        self.assertEqual(self.labels()["acme/api#3"], [])

    def test_clarify_goes_to_the_agent_and_is_not_an_answer(self):
        self.turn_on()
        self.say("api-orch", "question", "Which table?", 6)
        self.run_pass()
        ext = self.ext_of("report")
        self.event(ext, kind="clarify", by="owner's agent", text="which environment is this for?")
        self.run_pass()
        self.assertTrue(any("which environment is this for?" in t for t in self.notes_to("api-orch")))
        self.assertEqual([d["kind"] for d in self.file_body()["decisions"]], ["report"], "still open")
        self.assertEqual(self.audit_events("external.answered"), [])
        # the agent's next question is a revise of the same item
        self.say("api-orch", "question", "Which table, for production?", 6)
        self.run_pass()
        self.run_pass()
        self.assertEqual(self.fake.items[ext]["revisions"], [1, 2])
        self.assertEqual(len(self.fake.items), 1)

    def test_a_reversal_tells_the_agent_and_undoes_nothing(self):
        self.turn_on()
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-user"])
        self.say("api-coder", "question", "Which table?", 6)
        self.run_pass()
        report = self.ext_of("report")
        self.event(report, by="human", text="use totals")
        self.run_pass()
        self.run_pass()
        sends = len(self.notes_to("api-coder"))
        self.event(report, kind="reversed", by="human", text="actually use the daily table")
        self.run_pass()
        later = self.notes_to("api-coder")[sends:]
        self.assertEqual(len(later), 1)
        self.assertIn("answer changed: actually use the daily table", later[0])
        self.assertEqual(len(self.audit_events("external.reversed")), 1)

    def test_an_answer_for_an_unknown_or_closed_decision_is_an_orphan_and_delivers_nothing(self):
        self.turn_on()
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-user"])
        self.run_pass()
        ext = self.ext_of("issue")
        self.event("ext-nope", by="human")
        before = self.mark()
        self.run_pass()
        self.assertEqual([e["event"] for e in self.audit_events("external.orphan")], ["external.orphan"])
        self.assertEqual(len(self.gh.comments), before["comments"])
        # answered here first: a later outside answer finds it closed
        self.assertEqual(self.cmd("you", "decisions", "resolve", "api#2")["code"], 0)
        self.run_pass()
        self.event(ext, by="human")
        count = len(self.gh.comments)
        self.run_pass()
        self.assertEqual(len(self.gh.comments), count)
        self.assertEqual([e["event"] for e in self.audit_events("external.closed")], ["external.closed"])

    def test_a_decision_with_no_floor_tier_for_its_tier_is_left_alone_and_status_says_off_when_off(self):
        self.turn_on()
        self.run_pass()
        line = self.cmd("you", "status")["out"]
        self.assertIn("external  ok; outbox 0; last pull", line)
        self.set_config()
        self.assertNotIn("external", self.cmd("you", "status")["out"])


class TestExternalInboundJudge(ExternalWorld):
    """An answer by the owner's agent is applied only when the owner's standing orders, consulted by the same
    judge the Chief of Staff's own answers go through, allow it. Fails safe. The model is always a replay."""

    def cos_issue(self):
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos"])
        self.run_pass()
        return self.ext_of("issue")

    def answer(self, ext, **more):
        eid = self.event(ext, by="owner's agent", text="use postgres", **more)
        self.run_pass()
        return eid

    def applied(self):
        return self.labels()["acme/api#2"] == []

    def test_within_the_orders_the_answer_is_applied(self):
        self.turn_on()
        ext = self.cos_issue()
        self.answer(ext)
        self.assertTrue(self.applied())
        self.assertEqual([e["detail"]["role"] for e in self.audit_events("external.answered")], ["owner_agent"])

    def test_outside_the_orders_it_is_not_applied_the_decision_stays_and_the_reason_is_pushed_back(self):
        self.turn_on()
        ext = self.cos_issue()
        self.set_judge(noul={"hard_to_reverse": 0.9})
        self.answer(ext)
        self.assertFalse(self.applied())
        (denied,) = self.audit_events("external.judged")
        self.assertIn("outside the owner's standing orders", denied["detail"]["reason"])
        self.assertIn("hard to reverse", denied["detail"]["reason"])
        self.run_pass()
        self.assertTrue(any("not applied: outside the owner's standing orders" in n for n in self.fake.items[ext]["notes"]))
        self.assertEqual([d["id"] for d in self.file_body()["decisions"]], ["api#2"], "it stays open at its tier")
        self.run_pass(30)   # settled: not tried again
        self.assertEqual(len(self.audit_events("external.judged")), 1)

    def test_a_judge_that_cannot_answer_leaves_it_open_and_a_later_allow_applies_it_once(self):
        self.turn_on()
        ext = self.cos_issue()
        self.set_judge(error="timeout")
        eid = self.answer(ext)
        self.assertFalse(self.applied())
        self.assertEqual(len(self.audit_events("external.judge_unavailable")), 1)
        self.assertEqual(self.audit_events("external.answered"), [])
        self.run_pass(1)   # inside the backoff: not asked again
        self.assertEqual(len(self.audit_events("external.judge_unavailable")), 1)
        self.set_judge()   # the model is back
        self.run_pass(10)
        self.assertTrue(self.applied())
        self.assertEqual(len(self.audit_events("external.answered")), 1)
        self.event(ext, by="owner's agent", eid=eid)   # the same event again
        self.run_pass()
        self.assertEqual(len(self.audit_events("external.answered")), 1)
        self.assertEqual(self.audit_events("external.reversed"), [])

    def test_a_dead_judge_does_not_spin_it_is_asked_a_bounded_number_of_times_and_then_not_applied(self):
        self.turn_on()
        ext = self.cos_issue()
        self.set_judge(error="timeout")
        self.answer(ext)
        for _ in range(12):
            self.run_pass(120)
        tries = self.audit_events("external.judge_unavailable")
        self.assertEqual(len(tries), 5)
        (denied,) = self.audit_events("external.judged")
        self.assertIn("could not be asked after 5 tries", denied["detail"]["reason"])
        self.assertFalse(self.applied())
        self.run_pass(120)
        self.assertEqual(len(self.audit_events("external.judge_unavailable")), 5)

    def test_a_duplicate_of_an_answer_waiting_for_the_judge_is_not_a_second_try(self):
        self.turn_on()
        ext = self.cos_issue()
        self.set_judge(error="timeout")
        eid = self.answer(ext)
        self.event(ext, by="owner's agent", eid=eid, text="use postgres")   # the same event, delivered again
        self.run_pass(1)
        self.assertEqual(len(self.audit_events("external.judge_unavailable")), 1)

    def test_a_dead_judge_does_not_hold_up_other_answers(self):
        self.turn_on()
        self.gh.issue(API, 2, "A cos issue", labels=["me:awaiting-cos"])
        self.gh.issue(API, 3, "A human issue", labels=["me:awaiting-user"])
        self.run_pass()
        cos_item = [e for e, i in self.fake.items.items() if i["decision"]["display_id"] == "api#2"][0]
        human_item = [e for e, i in self.fake.items.items() if i["decision"]["display_id"] == "api#3"][0]
        self.set_judge(error="timeout")
        self.event(cos_item, by="owner's agent")
        self.event(human_item, by="human")
        self.run_pass()
        self.assertEqual(self.labels()["acme/api#3"], [], "the human's answer was applied past the parked one")
        self.assertEqual(self.labels()["acme/api#2"], ["me:awaiting-cos"])

    def test_no_orders_file_means_none_stated_and_the_answer_goes_to_the_owner(self):
        self.orders_text = None
        self.turn_on()
        ext = self.cos_issue()
        self.answer(ext)
        self.assertFalse(self.applied())
        (denied,) = self.audit_events("external.judged")
        self.assertIn("no standing orders are stated", denied["detail"]["reason"])
        self.orders_text = "<!-- only a comment -->"
        self.owner_orders(self.world.config["external_decisions"])
        self.answer(ext, eid="other")
        self.assertFalse(self.applied(), "a file with only the template's comment states nothing")

    def test_a_judge_that_is_not_on_is_not_a_yes(self):
        self.judge_off = True
        self.turn_on()
        ext = self.cos_issue()
        self.answer(ext)
        self.assertFalse(self.applied())
        (denied,) = self.audit_events("external.judged")
        self.assertIn("policy judge is not on", denied["detail"]["reason"])

    def test_the_judge_only_tightens_it_never_lets_through_what_role_authority_refuses(self):
        self.turn_on()
        ext = self.cos_issue()
        eid = self.event(ext, by="project agent", text="go")       # below the cos tier; the judge would allow
        self.run_pass()
        self.assertFalse(self.applied())
        self.assertEqual(len(self.audit_events("external.refused")), 1)
        self.assertEqual(self.audit_events("external.judged"), [])

    def test_the_project_agent_and_the_human_are_not_judged(self):
        self.turn_on()
        self.gh.issue(API, 3, "A human issue", labels=["me:awaiting-user"])
        self.say("api-coder", "question", "Which table?", 6)
        self.run_pass()
        human_item, report = self.ext_of("issue"), self.ext_of("report")
        self.set_judge(noul={"hard_to_reverse": 0.99, "speaks_for_you": 0.99})   # a judge that would deny everything
        self.event(human_item, by="human", text="yes")
        self.event(report, by="project agent", text="use totals")
        self.run_pass()
        self.assertEqual(self.labels()["acme/api#3"], [])
        self.assertTrue([t for t in self.notes_to("api-coder") if "use totals" in t])
        self.assertEqual(self.audit_events("external.judged"), [])

    def test_the_audit_names_the_reason_and_holds_no_credential(self):
        self.turn_on()
        ext = self.cos_issue()
        self.set_judge(noul={"speaks_for_you": 0.9})
        self.event(ext, by="owner's agent", text="deploy it with Bearer abcdef123456 and sk-abcdefghij1234")
        self.run_pass()
        raw = (self.world.state / "audit.jsonl").read_text()
        self.assertNotIn("abcdef123456", raw)
        self.assertNotIn("sk-abcdefghij1234", raw)
        (denied,) = self.audit_events("external.judged")
        self.assertIn("speaks for you", denied["detail"]["reason"])


class TestExternalWiring(ExternalWorld):
    TIERS = {"orchestrator": "low", "cos": "high", "human": "reserved"}

    def setUp(self):
        super().setUp()
        self.door = FakeDoorServer()
        self.addCleanup(self.door.close)
        self.runs = self.home / "key-runs"
        self.key_command = [sys.executable, "-c", "import sys; open(%r, 'a').write('x'); print(%r)"
                            % (str(self.runs), FakeDoorServer.KEY)]
        self.write_mapping()

    def write_mapping(self, **over):
        over.setdefault("key_source", {"command": self.key_command, "timeout": 5})
        data = fake_mapping(self.door.url, "tool", **over)
        self.mapping.write_text(json.dumps(data))

    def wire(self, **extra):
        self.turn_on(adapter="mapping", **extra)

    def key_runs(self):
        return len(self.runs.read_text()) if self.runs.exists() else 0

    def everything(self):
        """Every text the daemon leaves behind or shows: state files, the audit, status, the decision list."""
        found = [self.cmd("you", "status")["out"], self.cmd("you", "decisions", "--fresh")["out"]]
        for path in self.world.state.rglob("*"):
            if path.is_file():
                found.append(path.read_text(errors="replace"))
        return "\n".join(found)

    def test_on_builds_the_adapter_once_and_runs_the_key_command_once(self):
        self.wire()
        self.say("api-orch", "question", "Which table should hold the totals?", 6)
        self.run_pass()
        self.run_pass()
        self.run_pass()
        self.assertEqual(len(self.door.items), 1)
        item = list(self.door.items.values())[0]
        self.assertEqual(item["floor"], "major")  # the engine's floor name (high: an orchestrator's report is the cos's) in the adapter's words
        self.assertEqual(self.key_runs(), 1)
        self.assertIn("external  ok; outbox 0", self.cmd("you", "status")["out"])
        self.assertEqual([e["event"] for e in self.audit_events("external.started")], ["external.started"])
        self.assertEqual(self.door.count("raise"), 1)

    def test_a_new_engine_in_the_same_process_builds_its_own_adapter(self):
        self.wire()
        self.say("api-orch", "question", "Which table?", 6)
        self.run_pass()
        self.assertEqual(self.key_runs(), 1)
        self.world.engine = self.world.new_engine()   # a daemon restart: the key source runs again, and only once
        self.run_pass()
        self.run_pass()
        self.assertEqual(self.key_runs(), 2)
        self.assertEqual(len(self.door.items), 1, "the restart raised nothing twice")

    def test_off_loads_nothing_and_imports_nothing(self):
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos"])
        with mock.patch.dict(sys.modules):
            sys.modules.pop("external_adapter", None)
            self.run_pass()                                       # no external_decisions at all
            self.assertNotIn("external_adapter", sys.modules)
            self.wire(enabled=False)                               # named, but off
            self.run_pass()
            self.run_pass()
            self.assertNotIn("external_adapter", sys.modules)
        self.assertEqual(self.key_runs(), 0)
        self.assertEqual(self.door.log, [])
        self.assertEqual(sorted(p.name for p in self.world.state.iterdir() if p.name.startswith("external")), [])
        self.assertNotIn("external", self.cmd("you", "status")["out"])

    def test_another_adapter_name_never_loads_this_one(self):
        self.turn_on()   # the fake
        self.say("api-orch", "question", "Which table?", 6)
        with mock.patch.dict(sys.modules):
            sys.modules.pop("external_adapter", None)
            self.run_pass()
            self.assertNotIn("external_adapter", sys.modules)

    def failure(self, name, setup, reason):
        """A failure mode: a pass never raises, the status says down and why, the local list is whole, the audit
        records it, the key command did not spin, and the key is nowhere."""
        setup()
        self.say("api-orch", "question", "Which table (%s)?" % name, 6)
        self.run_pass()
        body = self.file_body()
        self.assertEqual([d["kind"] for d in body["decisions"]], ["report"], name)
        ours = [e["error"] for e in body["errors"] if e["source"] == "external"]
        self.assertEqual(len(ours), 1, (name, ours))
        self.assertIn("external decision system is down", ours[0])
        self.assertIn(reason, ours[0], name)
        self.assertIn("external  down: ", self.cmd("you", "status")["out"])
        self.assertIn(reason, self.cmd("you", "status")["out"])
        self.assertEqual(len(self.audit_events("external.down")), 1, name)
        self.assertEqual(self.door.log, [], name)
        self.assertNotIn(FakeDoorServer.KEY, self.everything(), name)
        return body

    def test_every_failure_mode_is_a_down_status_and_leaves_the_local_list_alone(self):
        def missing():
            self.wire()
            self.mapping.unlink()

        def not_json():
            self.wire()
            self.mapping.write_text("{nope")

        def invalid():
            self.wire()
            data = json.loads(self.mapping.read_text())
            data["surprise"] = 1
            self.mapping.write_text(json.dumps(data))

        def command_fails():
            self.key_command = [sys.executable, "-c", "import sys; print('%s'); sys.exit(3)" % FakeDoorServer.KEY]
            self.write_mapping()
            self.wire()

        def command_hangs():
            self.key_command = [sys.executable, "-c", "import time; time.sleep(1.5)"]
            self.write_mapping()
            data = json.loads(self.mapping.read_text())
            data["key_source"]["timeout"] = 0.15
            self.mapping.write_text(json.dumps(data))
            self.wire()

        def env_missing():
            self.write_mapping(key_source="env:SURELY_NOT_SET_ANYWHERE_123")
            self.wire()

        def file_loose():
            path = self.home / "loose-key"
            path.write_text(FakeDoorServer.KEY)
            os.chmod(path, 0o644)
            self.write_mapping(key_source="file:%s" % path)
            self.wire()

        def unknown_adapter():
            self.turn_on(adapter="nobody-by-this-name")

        cases = (("mapping file missing", missing, "mapping file cannot be read"),
                 ("mapping not json", not_json, "mapping file cannot be read"),
                 ("mapping invalid", invalid, "mapping invalid"),
                 ("key command fails", command_fails, "exit 3"),
                 ("key command hangs", command_hangs, "did not answer"),
                 ("key env missing", env_missing, "not set"),
                 ("key file mode", file_loose, "0600"),
                 ("adapter not registered", unknown_adapter, "no adapter named"))
        for name, setup, reason in cases:
            with self.subTest(name):
                self.setUp()
                try:
                    self.failure(name, setup, reason)
                finally:
                    self.door.close()

    def test_a_failed_start_is_retried_only_after_a_backoff_and_then_recovers(self):
        self.key_command = [sys.executable, "-c", "import sys; open(%r, 'a').write('x'); sys.exit(1)" % str(self.runs)]
        self.write_mapping()
        self.wire()
        self.say("api-orch", "question", "Which table?", 6)
        self.run_pass(1)
        self.run_pass(1)
        self.run_pass(1)
        self.assertEqual(self.key_runs(), 1, "inside the backoff the key command is not run again")
        self.assertEqual(len(self.audit_events("external.down")), 1)
        self.key_command = [sys.executable, "-c", "import sys; open(%r, 'a').write('x'); print(%r)"
                            % (str(self.runs), FakeDoorServer.KEY)]
        self.write_mapping()   # the operator fixed it
        self.run_pass(10)
        self.assertEqual(self.key_runs(), 2)
        self.run_pass(1)
        self.assertIn("external  ok", self.cmd("you", "status")["out"])
        self.assertEqual(len(self.door.items), 1)
        self.assertEqual(len(self.audit_events("external.started")), 1)

    def test_down_later_grows_the_outbox_and_up_again_drains_it_without_duplicates(self):
        self.wire()
        self.say("api-orch", "question", "Which table?", 6)
        self.run_pass()
        self.assertEqual(len(self.door.items), 1)
        self.door.down = True
        self.say("api-orch", "question", "Which other table?", 7)
        self.run_pass()
        self.assertIn("external  down", self.cmd("you", "status")["out"])
        self.assertEqual(len(self.file_body()["decisions"]), 2)
        self.door.down = False
        self.run_pass(70)
        self.run_pass(70)
        self.assertEqual(len(self.door.items), 2, "no duplicates")
        self.assertIn("external  ok; outbox 0", self.cmd("you", "status")["out"])

    def test_the_key_is_nowhere_even_when_the_other_side_echoes_it(self):
        self.wire()
        self.door.fail_next("raise", 401, {"code": "cred", "message": "refused Key %s" % FakeDoorServer.KEY}, count=9)
        self.say("api-orch", "question", "Which table?", 6)
        self.run_pass()
        self.run_pass(10)
        text = self.everything()
        self.assertNotIn(FakeDoorServer.KEY, text)
        self.assertIn("refused", text)

    def test_work_items_flow_through_the_adapters_work_client(self):
        self.write_mapping()
        self.wire(work_items=True)
        self.add_worker("api-w1", issue=5)
        self.say("api-orch", "question", "Which table?", 6)
        self.run_pass()
        self.run_pass()
        tasks = list(self.door.tasks.values())
        self.assertGreaterEqual(len(tasks), 1, self.door.log)   # one per assignment the world holds
        self.assertEqual(len(tasks), self.door.count("work_put", "http"))
        for task in tasks:
            self.assertIn(task["state"], ("going", "paused", "stuck", "waiting"))
            self.assertNotIn("serves", task, "a field the mapping does not name is not sent")
            self.assertTrue(task["kind"])
        self.run_pass()
        self.run_pass()
        self.assertEqual(len(self.door.tasks), len(tasks), "idempotent: nothing is created twice")
        self.assertEqual(self.door.count("work_put", "http"), len(tasks))
        self.assertNotIn(FakeDoorServer.KEY, self.everything())
        adapter = self.world.engine.external_sync.adapter
        self.assertTrue({"title", "kind", "state", "progress"} <= adapter.work.fields)
        self.assertNotIn("progress_text", adapter.work.fields)

    def test_a_failing_work_sink_never_blocks_the_decision_sync(self):
        self.wire(work_items=True)
        self.add_worker("api-w1", issue=5)
        self.say("api-orch", "question", "Which table?", 6)
        self.door.fail_next("work_put", 400, {"code": "bad", "message": "no"}, count=50)
        self.run_pass()
        self.run_pass()
        self.assertEqual(len(self.door.items), 1, "the decision still went out")
        self.assertEqual(len(self.file_body()["decisions"]), 1)

    def test_loading_the_script_imports_nothing_of_the_adapter(self):
        code = ("import importlib.machinery as m, importlib.util as u, sys\n"
                "l = m.SourceFileLoader('x_sb', %r); s = u.spec_from_loader('x_sb', l); mod = u.module_from_spec(s)\n"
                "l.exec_module(mod)\n"
                "print('external_adapter' in sys.modules, 'mapping' in mod.EXTERNAL_ADAPTERS)\n" % str(SWITCHBOARD))
        done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip(), "False True", "registered by name, loaded by nobody")

    def test_the_loader_is_the_one_the_core_uses(self):
        text = switchboard_source()
        self.assertIs(sb.load_external_adapter(), sb.load_module("external_adapter"))   # #437: the loaders are generated from HELPER_MODULES, not written as a def each
        self.assertEqual(sb.HELPER_MODULES["load_external_adapter"], "external_adapter")
        self.assertNotIn("\nimport external_adapter", text)
        self.assertNotIn("\nfrom external_adapter", text)


class TestWorkItemsThroughTheDaemon(ExternalWorld):
    def setUp(self):
        super().setUp()
        self.sink = FakeWorkSink()
        self.fake.work = self.sink

    def test_off_means_the_sink_is_never_touched(self):
        self.turn_on()
        self.run_pass()
        self.run_pass()
        self.assertEqual(self.sink.calls, [])
        self.assertNotIn("work items", self.cmd("you", "status")["out"])

    def test_on_a_worker_assignment_becomes_one_item_linked_to_its_ask_and_status_says_so(self):
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos"])
        self.turn_on(work_items=True)
        self.run_pass()
        self.run_pass()
        puts = [c for c in self.sink.calls if c[0] == "put"]
        self.assertEqual(len(puts), 3, [c[1] for c in puts])   # the three coders of the world, each holding an issue
        mine = [c for c in puts if c[3]["serves"] == "ext-1"]
        self.assertEqual(len(mine), 1, "the item of the api worker on issue 2 serves the outside item of the decision on it")
        self.assertEqual(sorted(c[3]["serves"] for c in puts if c[3]["serves"] != "ext-1"), ["acme/web#2", "acme/web#3"])
        self.assertIn("work items  3 open, last write", self.cmd("you", "status")["out"])

    def test_without_a_work_sink_it_is_a_no_op(self):
        del self.fake.work
        self.turn_on(work_items=True)
        self.run_pass()
        self.assertEqual(self.sink.calls, [])


class TestSyncSentBack(ExternalWorld):
    """An item the outside system sent back for clarification stays open outside while the agent revises."""

    def setUp(self):
        super().setUp()
        self.fake = PickyExternal()

    def links(self):
        return json.loads((self.world.state / "external-links.json").read_text())["links"]

    def worker_question(self):
        self.turn_on()
        self.say("api-coder", "question", "Which table should hold the totals?", 6)
        self.run_pass()
        return self.ext_of("report")

    def orchestrator_question(self):
        self.turn_on()
        self.say("api-orch", "question", "Which table should hold the totals?", 6)
        self.run_pass()
        return self.ext_of("report")

    def clarify(self, ext, eid=None, by="owner's agent"):
        self.event(ext, kind="clarify", by=by, text="which environment is this for?", eid=eid)

    def check_kept_open(self, ext, agent):
        self.run_pass()
        self.run_pass()
        self.assertTrue([t for t in self.notes_to(agent) if "which environment is this for?" in t])
        self.assertEqual([d["kind"] for d in self.file_body()["decisions"]], [], "the note answered it here")
        self.assertEqual(self.fake.items[ext]["state"], "open", "and the outside item stays open")
        (link,) = self.links().values()
        self.assertIn("sent_back_at", link)
        self.assertEqual(link["clarification"], "which environment is this for?")
        self.assertNotIn("withdraw", [c[0] for c in self.fake.calls])

    def test_a_workers_report_clarified_is_kept_open_outside_and_a_revision_revises_it(self):
        ext = self.worker_question()
        self.clarify(ext)
        self.check_kept_open(ext, "api-coder")
        self.say("api-coder", "question", "Which table, for production?", 6)
        self.run_pass()
        self.run_pass()
        self.assertEqual(self.fake.items[ext]["revisions"], [1, 2])
        self.assertEqual(len(self.fake.items), 1)
        (link,) = self.links().values()
        self.assertNotIn("sent_back_at", link)
        self.assertEqual(self.fake.items[ext]["state"], "open")

    def test_an_orchestrators_report_clarified_is_kept_open_the_same_way(self):
        ext = self.orchestrator_question()
        self.clarify(ext)
        self.check_kept_open(ext, "api-orch")
        self.say("api-orch", "question", "Which table, for production?", 6)
        self.run_pass()
        self.run_pass()
        self.assertEqual(self.fake.items[ext]["revisions"], [1, 2])

    def test_no_revision_within_the_bound_withdraws_it_with_a_reason_never_silently(self):
        ext = self.worker_question()
        self.clarify(ext)
        self.check_kept_open(ext, "api-coder")
        self.run_pass(sb.decision_core.SENT_BACK_TIMEOUT - 3600)    # not yet
        self.assertEqual(self.fake.items[ext]["state"], "open")
        self.run_pass(7200)
        self.run_pass()
        self.assertEqual(self.fake.items[ext]["state"], "withdrawn")
        (withdraw,) = [o for o in self.fake.seen if o["op"] == "withdraw"]
        self.assertEqual(withdraw["note"], "no revision after clarification")
        self.assertEqual(len(self.audit_events("external.sent_back_expired")), 1)

    def test_a_duplicate_clarify_event_is_not_a_second_note(self):
        ext = self.worker_question()
        eid = self.event(ext, kind="clarify", by="owner's agent", text="which environment is this for?")
        self.run_pass()
        self.event(ext, kind="clarify", by="owner's agent", text="which environment is this for?", eid=eid)
        self.run_pass()
        self.run_pass()
        self.assertEqual(len([t for t in self.notes_to("api-coder") if "which environment is this for?" in t]), 1)
        self.assertEqual(len(self.audit_events("external.clarify")), 1)

    def test_the_sent_back_state_survives_a_restart(self):
        ext = self.worker_question()
        self.clarify(ext)
        self.check_kept_open(ext, "api-coder")
        self.world.engine.external_sync = None            # the daemon restarted: the link table is read again
        self.run_pass()
        self.run_pass()
        self.assertEqual(self.fake.items[ext]["state"], "open")
        (link,) = self.links().values()
        self.assertIn("sent_back_at", link)
        self.say("api-coder", "question", "Which table, for production?", 6)
        self.run_pass()
        self.run_pass()
        self.assertEqual(self.fake.items[ext]["revisions"], [1, 2])


class TestPermanentRefusals(ExternalWorld):
    def setUp(self):
        super().setUp()
        self.fake = PickyExternal()

    def raised(self):
        return [c for c in self.fake.calls if c[0] == "raise"]

    def test_a_permanent_refusal_is_tried_once_audited_once_and_shown_and_withdraws_nothing(self):
        self.turn_on()
        self.fake.refuse["raise"] = PermanentRefusal("422: the body is invalid")
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos"])
        for _ in range(4):
            self.run_pass(120)
        self.assertEqual(len(self.raised()), 1)
        self.assertEqual(json.loads((self.world.state / "external-outbox.json").read_text())["ops"], [])
        (event,) = self.audit_events("external.permanent_failure")
        self.assertIn("the body is invalid", event["detail"]["error"])
        self.assertIn("1 permanent failure(s)", self.cmd("you", "status")["out"])
        self.assertEqual([d["id"] for d in self.file_body()["decisions"]], ["api#2"], "the local decision stays")
        self.assertEqual(self.fake.items, {})

    def test_an_ordinary_error_and_a_rate_limit_are_retried_with_backoff(self):
        self.turn_on()
        self.fake.refuse["raise"] = ConnectionError("unreachable")
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos"])
        self.run_pass()
        self.run_pass(1)
        self.assertEqual(len(self.raised()), 1, "inside the backoff")
        self.run_pass(10)
        self.run_pass(30)
        self.assertGreaterEqual(len(self.raised()), 3)
        self.assertEqual(self.audit_events("external.permanent_failure"), [])
        before = len(self.raised())
        self.fake.refuse["raise"] = Unavailable("429: slow down")
        for _ in range(4):
            self.run_pass(120)
        self.assertGreater(len(self.raised()), before)
        self.assertEqual(self.audit_events("external.permanent_failure"), [])
        self.fake.refuse.clear()
        self.run_pass(200)
        self.assertEqual(len(self.fake.items), 1, "and it lands once the other side is back")

    def test_a_later_change_of_the_decision_enqueues_a_fresh_operation(self):
        self.turn_on()
        self.fake.refuse["raise"] = PermanentRefusal("422: invalid")
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos"])
        for _ in range(3):
            self.run_pass(120)
        self.assertEqual(len(self.raised()), 1)
        self.fake.refuse.clear()
        self.run_pass(120)
        self.assertEqual(len(self.raised()), 1, "nothing changed: still not tried again")
        self.gh.issues[(API, 2)]["title"] = "Which database should it use?"
        self.run_pass(120)
        self.assertEqual(len(self.fake.items), 1)
        self.assertEqual(len(self.raised()), 2)
        self.assertEqual(self.audit_events("external.permanent_failure")[0]["event"], "external.permanent_failure")

    def test_a_refused_withdraw_is_not_looped_and_leaves_it_to_the_inbound_answer(self):
        self.turn_on()
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos"])
        self.run_pass()
        self.fake.refuse["withdraw"] = PermanentRefusal("409: already decided")
        self.assertEqual(self.cmd("you", "decisions", "resolve", "api#2")["code"], 0)
        for _ in range(4):
            self.run_pass(120)
        self.assertEqual(len([c for c in self.fake.calls if c[0] == "withdraw"]), 1)
        self.assertEqual(len(self.audit_events("external.permanent_failure")), 1)
        self.assertEqual(self.fake.items[self.ext_of("issue")]["state"], "open")


class TestSettledOutside(ExternalWorld):
    """Ask #53: an "already decided (or closed)" reply to a revise or withdraw is the other side's answer, not a failure."""

    def setUp(self):
        super().setUp()
        self.fake = PickyExternal()
        self.pulls = 0
        real = self.fake.pull_changes

        def counting(cursor):
            self.pulls += 1
            return real(cursor)
        self.fake.pull_changes = counting

    def links(self):
        return json.loads((self.world.state / "external-links.json").read_text())["links"]

    def count_line(self):
        return self.cmd("you", "status")["out"]

    def open_decision(self):
        self.turn_on()
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos"])
        self.run_pass()
        return self.ext_of("issue")

    def test_s1_a_withdraw_answered_already_decided_is_settled_outside_and_counts_for_nothing(self):
        self.open_decision()
        self.fake.refuse["withdraw"] = AlreadyDecidedRefusal("409: already decided")
        self.assertEqual(self.cmd("you", "decisions", "resolve", "api#2")["code"], 0)
        for _ in range(3):
            self.run_pass(120)
        self.assertEqual(len([c for c in self.fake.calls if c[0] == "withdraw"]), 1, "not tried again")
        self.assertEqual(len(self.audit_events("external.settled_outside")), 1)
        self.assertEqual(self.audit_events("external.permanent_failure"), [])
        self.assertNotIn("permanent failure", self.count_line())

    def test_s2_a_revise_answered_already_decided_or_closed_is_the_same(self):
        ext = self.open_decision()
        self.fake.refuse["revise"] = AlreadyDecidedRefusal("409: already decided or closed")
        self.gh.issues[(API, 2)]["title"] = "Which database should it use?"
        for _ in range(3):
            self.run_pass(120)
        (event,) = self.audit_events("external.settled_outside")
        self.assertEqual((event["detail"]["op"], event["detail"]["dropped_ops"]), ("revise", 1))
        self.assertEqual(self.audit_events("external.permanent_failure"), [])
        self.assertNotIn("permanent failure", self.count_line())
        (link,) = self.links().values()
        self.assertTrue(link["decided_outside"])
        self.assertNotIn("last_error", link)

    def test_s3_nothing_more_is_queued_for_a_settled_link_and_the_answer_is_pulled_and_applied(self):
        ext = self.open_decision()
        self.fake.refuse["revise"] = AlreadyDecidedRefusal("409: already decided")
        self.gh.issues[(API, 2)]["title"] = "Which database should it use?"
        self.run_pass(120)
        revises = len([c for c in self.fake.calls if c[0] == "revise"])
        self.assertEqual(revises, 1)
        pulls = self.pulls
        self.gh.issues[(API, 2)]["title"] = "Which database should the service use?"   # changes again: still no operation for it
        self.fake.refuse.clear()
        for _ in range(3):
            self.run_pass(120)
        self.assertEqual(len([c for c in self.fake.calls if c[0] in ("revise", "withdraw", "status")]), revises)
        self.assertEqual(json.loads((self.world.state / "external-outbox.json").read_text())["ops"], [])
        self.assertGreater(self.pulls, pulls, "the answer is looked for")
        self.event(ext, kind="answered", by="human")
        self.run_pass(120)
        self.assertEqual(len(self.audit_events("external.answered")), 1, "the answer that was decided outside is applied here")

    def test_s3_the_settle_pulls_on_the_same_cycle(self):
        self.turn_on(poll_seconds=600)   # a long poll: only the settle itself can make the pull happen now
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos"])
        self.run_pass()
        ext = self.ext_of("issue")
        self.fake.refuse["revise"] = AlreadyDecidedRefusal("409: already decided")
        self.event(ext, kind="answered", by="human")
        self.gh.issues[(API, 2)]["title"] = "Which database should it use?"
        self.run_pass(1)   # one cycle: the flush settles, and the pull of that same cycle takes the answer
        self.assertEqual(len(self.audit_events("external.settled_outside")), 1)
        self.assertEqual(len(self.audit_events("external.answered")), 1)

    def test_s4_a_real_permanent_error_still_counts(self):
        self.turn_on()
        self.fake.refuse["raise"] = PermanentRefusal("400: invalid request")
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos"])
        for _ in range(3):
            self.run_pass(120)
        self.assertEqual(len(self.audit_events("external.permanent_failure")), 1)
        self.assertEqual(self.audit_events("external.settled_outside"), [])
        self.assertIn("1 permanent failure(s)", self.count_line())

    def test_s6_other_permanent_refusals_are_counted_and_none_is_settled(self):
        for name in ("invalid request", "unknown item", "refused credential"):
            with self.subTest(name=name):
                self.setUp()
                self.turn_on()
                self.fake.refuse["raise"] = PermanentRefusal("4xx: %s" % name)
                self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos"])
                self.run_pass(120)
                self.assertEqual((len(self.audit_events("external.permanent_failure")), len(self.audit_events("external.settled_outside"))), (1, 0))

    def test_s5_a_failure_is_cleared_when_its_link_closes_and_a_failed_raise_with_no_link_stays(self):
        ext = self.open_decision()
        self.fake.refuse["revise"] = PermanentRefusal("400: invalid request")
        self.gh.issues[(API, 2)]["title"] = "Which database should it use?"
        self.run_pass(120)
        self.assertIn("1 permanent failure(s)", self.count_line())
        self.fake.refuse.clear()
        self.event(ext, kind="answered", by="human")
        self.run_pass(120)
        self.assertNotIn("permanent failure", self.count_line(), "its link closed: the old failure is not a failure to show")
        self.fake.refuse["raise"] = PermanentRefusal("400: invalid request")
        self.gh.issue(API, 3, "Another one?", labels=["me:awaiting-cos"])
        self.run_pass(120)
        self.run_pass(120)
        self.assertIn("1 permanent failure(s)", self.count_line(), "a failed raise has no link and still counts")

    def test_s5_a_settled_failure_entry_of_the_same_decision_is_cleared(self):
        ext = self.open_decision()
        self.fake.refuse["revise"] = PermanentRefusal("400: invalid request")
        self.gh.issues[(API, 2)]["title"] = "Which database should it use?"
        self.run_pass(120)
        self.assertIn("1 permanent failure(s)", self.count_line())
        self.fake.refuse["withdraw"] = AlreadyDecidedRefusal("409: already decided")
        self.fake.refuse.pop("revise")
        self.assertEqual(self.cmd("you", "decisions", "resolve", "api#2")["code"], 0)
        self.run_pass(120)
        self.run_pass(120)
        self.assertNotIn("permanent failure", self.count_line())

    def test_the_settled_flag_lives_in_the_link_file_and_survives_a_restart(self):
        ext = self.open_decision()
        self.fake.refuse["revise"] = AlreadyDecidedRefusal("409: already decided")
        self.gh.issues[(API, 2)]["title"] = "Which database should it use?"
        self.run_pass(120)
        (link,) = self.links().values()
        self.assertTrue(link["decided_outside"], "written to external-links.json")
        self.world.engine.external_sync = None            # the daemon restarted: the link table is read again
        revises = len([c for c in self.fake.calls if c[0] == "revise"])
        self.fake.refuse.clear()
        self.gh.issues[(API, 2)]["title"] = "Which database should the service use?"
        for _ in range(3):
            self.run_pass(120)
        self.assertEqual(len([c for c in self.fake.calls if c[0] == "revise"]), revises, "still settled after the restart: nothing is revised")
        self.event(ext, kind="answered", by="human")
        self.run_pass(120)
        self.assertEqual(len(self.audit_events("external.answered")), 1)

    def test_an_old_link_file_without_the_flag_keeps_todays_behaviour_and_a_corrupt_one_is_rebuilt(self):
        ext = self.open_decision()
        path = self.world.state / "external-links.json"
        body = json.loads(path.read_text())
        for link in body["links"].values():
            link.pop("decided_outside", None)
        path.write_text(json.dumps(body))
        self.world.engine.external_sync = None
        self.gh.issues[(API, 2)]["title"] = "Which database should it use?"
        self.run_pass(120)
        self.run_pass(120)
        self.assertEqual(self.fake.items[ext]["revisions"], [1, 2], "no flag: the revise goes as it always did")
        path.write_text("{not json")
        self.world.engine.external_sync = None
        self.run_pass(120)
        self.run_pass(120)
        self.assertEqual(len(self.fake.items), 1, "a corrupt file is rebuilt by lookup, never trusted")

    def test_the_settle_sends_nothing_new_and_pulls_once_per_cycle(self):
        self.turn_on(poll_seconds=600)
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos"])
        self.run_pass()
        self.fake.refuse["revise"] = AlreadyDecidedRefusal("409: already decided")
        self.gh.issues[(API, 2)]["title"] = "Which database should it use?"
        sent = len(self.fake.calls)
        pulls = self.pulls
        self.run_pass(1)
        self.assertEqual(len(self.fake.calls) - sent, 1, "only the revise that was refused: the settle itself sends nothing")
        self.assertEqual(self.pulls - pulls, 1, "one pull on that cycle, not a loop")
        self.run_pass(1)
        self.assertEqual(self.pulls - pulls, 1, "and the long poll applies again after it")

    def test_a_damaged_flag_value_is_never_a_settle_only_the_boolean_true_is(self):
        ext = self.open_decision()
        path = self.world.state / "external-links.json"
        for bad in ("false", "no", 0, 1, [], [1], {}, "true", "yes", None):
            with self.subTest(bad=bad):
                body = json.loads(path.read_text())
                for link in body["links"].values():
                    link["decided_outside"] = bad
                    link["decided_outside_at"] = 5
                path.write_text(json.dumps(body))
                self.world.engine.external_sync = None
                revises = len([c for c in self.fake.calls if c[0] == "revise"])
                self.gh.issues[(API, 2)]["title"] = "Which database should it use %s?" % json.dumps(bad)
                self.run_pass(120)
                self.run_pass(120)
                self.assertGreater(len([c for c in self.fake.calls if c[0] == "revise"]), revises, "not settled: its revise went out")
                (link,) = self.links().values()
                self.assertNotIn("decided_outside", link, "normalised away when the file is loaded")
                self.assertNotIn("settled outside", self.count_line())

    def test_a_settled_link_waiting_for_its_answer_stays_visible_in_status_with_its_age(self):
        ext = self.open_decision()
        self.fake.refuse["revise"] = AlreadyDecidedRefusal("409: already decided")
        self.gh.issues[(API, 2)]["title"] = "Which database should it use?"
        self.run_pass(120)
        self.run_pass(300)
        self.assertRegex(self.count_line(), r"settled outside, waiting for its answer: 1 \(oldest \d+[ms]\)")
        self.assertNotIn("permanent failure", self.count_line())
        self.fake.refuse.clear()
        self.event(ext, kind="answered", by="human")
        self.run_pass(120)
        self.assertNotIn("settled outside", self.count_line(), "the answer was applied: nothing is waiting")

    def test_a_settled_link_that_closes_by_withdrawal_stops_being_counted(self):
        self.open_decision()
        self.fake.refuse["revise"] = AlreadyDecidedRefusal("409: already decided")
        self.gh.issues[(API, 2)]["title"] = "Which database should it use?"
        self.run_pass(120)
        self.assertIn("settled outside, waiting for its answer: 1", self.count_line())
        self.assertEqual(self.cmd("you", "decisions", "resolve", "api#2")["code"], 0)
        self.run_pass(120)
        self.run_pass(120)
        self.assertNotIn("waiting for its answer", self.count_line(), "it closed here: not waiting any more")

    def test_s7_what_is_pushed_for_other_decisions_is_unchanged_after_a_settle(self):
        self.open_decision()
        self.fake.refuse["revise"] = AlreadyDecidedRefusal("409: already decided")
        self.gh.issues[(API, 2)]["title"] = "Which database should it use?"
        self.run_pass(120)
        self.fake.refuse.clear()
        self.gh.issue(API, 3, "Another decision?", labels=["me:awaiting-cos"])
        self.run_pass(120)
        self.assertEqual(len([c for c in self.fake.calls if c[0] == "raise"]), 2, "the new decision is raised once, as before")

    def test_an_already_decided_reply_to_a_raise_has_no_link_to_settle_so_it_stays_a_permanent_refusal_tried_once(self):
        self.turn_on()
        self.fake.refuse["raise"] = AlreadyDecidedRefusal("409: already decided: Bearer abc123secret")
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos"])
        for _ in range(3):
            self.run_pass(120)
        self.assertEqual(len([c for c in self.fake.calls if c[0] == "raise"]), 1, "not looped")
        self.assertEqual(self.audit_events("external.settled_outside"), [])
        (event,) = self.audit_events("external.permanent_failure")
        self.assertNotIn("abc123secret", json.dumps(event), "outside text is redacted")

    def test_the_settled_audit_reason_is_redacted(self):
        ext = self.open_decision()
        self.fake.refuse["revise"] = AlreadyDecidedRefusal("409: already decided: Bearer abc123secret")
        self.gh.issues[(API, 2)]["title"] = "Which database should it use?"
        self.run_pass(120)
        (event,) = self.audit_events("external.settled_outside")
        self.assertNotIn("abc123secret", json.dumps(event))

    def test_the_real_adapter_error_says_it_is_settled_outside_and_only_that_one(self):
        self.assertTrue(EA.AlreadyDecided.settled_outside)
        self.assertFalse(EA.AdapterError.settled_outside)
        for cls in (EA.Conflict, EA.InvalidRequest, EA.NotFound, EA.CredentialError, EA.DisabledError, EA.Unsupported, EA.MappingError):
            self.assertFalse(getattr(cls, "settled_outside", False), cls.__name__)


class TestDiskReport(Base):
    """`disk report` (ask #321, slice 1): five sections, read only, docker asked only by the report, worktrees per agent with their git state."""

    GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
               "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}
    PS = "  101 1 01:02:03 python3 /tmp/leaky/WT/test.py\n  102 7 00:01 python3 /tmp/leaky/WT/test.py\n  103 1 00:09 /usr/bin/other\n"

    def setUp(self):
        super().setUp()
        self.world = World(self, agents=("coder",), config={})
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        self.docker_path = self.home / "docker"
        self.docker_path.write_text("#!/bin/sh\nexit 0\n")
        os.chmod(str(self.docker_path), 0o755)
        self.calls = []
        self.temp = self.home / "tmpdir"
        self.temp.mkdir()
        (self.temp / "old.bin").write_bytes(b"x" * 3000)
        patcher = mock.patch.object(sb, "disk_temp_dir", lambda: self.temp)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.ps_text = self.PS

    def git(self, cwd, *args):
        with mock.patch.dict(os.environ, self.GIT_ENV):
            done = subprocess.run(["git", "-C", str(cwd)] + list(args), capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, "git %s: %s" % (args, done.stderr))

    def make_repo(self):
        root = Path(os.path.realpath(str(self.home))) / "repos"
        root.mkdir()
        remote, main = root / "remote.git", root / "main"
        subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
        subprocess.run(["git", "init", "-q", "-b", "main", str(main)], check=True)
        (main / "a.txt").write_text("a\n")
        self.git(main, "add", ".")
        self.git(main, "commit", "-qm", "first")
        self.git(main, "remote", "add", "origin", str(remote))
        self.git(main, "push", "-q", "origin", "main")
        self.main = main

    def add_worktree(self, name, agent, dirty=False, unpushed=False):
        path = self.main.parent / name
        self.git(self.main, "worktree", "add", "-q", "-b", name, str(path))
        self.git(path, "push", "-q", "origin", name)
        if unpushed:
            (path / "n.txt").write_text("x\n")
            self.git(path, "add", ".")
            self.git(path, "commit", "-qm", "local only")
        if dirty:
            (path / "scratch.txt").write_text("edit\n")
        self.assertTrue(sb.register_worktree(self.world.state, str(path), agent, None, name, 1))
        return path

    def runner(self, docker_text="TYPE TOTAL SIZE\nImages 3 1.2GB\n", docker_code=0):
        def run(argv, **kwargs):
            if argv[0] == str(self.docker_path) or os.path.basename(argv[0]) == "docker":   # ANY docker, by name or by path
                self.calls.append(list(argv[1:]))
                return subprocess.CompletedProcess(argv, docker_code, docker_text, "daemon down" if docker_code else "")
            if argv[0] == "ps":
                return subprocess.CompletedProcess(argv, 0, self.ps_text, "")
            return self.world.route(argv, **kwargs)
        return run

    def report(self, *argv, runner=None, docker=None):
        with captured() as (out, err):
            code = sb.main(["disk", *argv, "--docker", docker or str(self.docker_path)], runner=runner or self.runner(), now=self.world.clock.now)
        return code, out.getvalue(), err.getvalue()

    def listing(self):
        return sorted((str(p.relative_to(self.world.state)), p.stat().st_size, p.stat().st_mtime_ns) for p in self.world.state.rglob("*"))

    def test_s1_five_sections_and_nothing_is_written_or_removed(self):
        self.make_repo()
        self.add_worktree("w-one", "coder")
        before = self.listing()
        code, out, err = self.report("report")
        self.assertEqual(code, 0, err)
        self.assertEqual([l for l in out.splitlines() if not l.startswith(" ")], ["free", "docker", "worktrees", "caches", "orphans"])
        self.assertIn("state volume: ", out)
        self.assertIn("temp dir: 3.0 KB", out)
        self.assertEqual(self.listing(), before, "the report wrote into the state directory")
        self.assertFalse(self.audit_exists())

    def audit_exists(self):
        return bool(self.world.audit())

    def test_s2_docker_is_asked_once_by_the_report_and_never_by_the_status_pass(self):
        code, out, err = self.report("report")
        self.assertEqual(self.calls.count(["system", "df"]), 1, "one docker system df")
        self.assertEqual([c for c in self.calls if "prune" in c or "rm" in c], [], "the report only asks")
        self.assertIn("Images 3 1.2GB", out)
        self.calls.clear()
        with captured():
            sb.main(["status"], runner=self.runner(), now=self.world.clock.now)
        self.assertEqual(self.calls, [], "the status pass asked docker")
        self.runner()(["docker", "ps"])   # the guard can fail: a call by bare name is recorded
        self.assertEqual(self.calls, [["ps"]])

    def test_s1_the_report_counts_unmounted_anonymous_volumes_with_their_size(self):
        fake = FakePruneDocker(volumes=TestDiskGuard.VOLUMES, version="29.7.2")
        base = self.runner()
        code, out, err = self.report("report", runner=lambda argv, **kw: fake(argv, **kw) if argv[0] == str(self.docker_path) else base(argv, **kw))
        self.assertIn("  unmounted anonymous volumes: 2 (3.0 MB)", out)
        self.assertNotIn("named", out)
        self.assertNotIn("\x1b", out)
        self.assertEqual(fake.prune_calls, [])

    def test_s1_an_unreadable_docker_volume_list_is_said_in_the_line(self):
        def run(argv, **kw):
            if argv[:1] == [str(self.docker_path)] and argv[1:3] == ["volume", "ls"]:
                return subprocess.CompletedProcess(argv, 1, "", "daemon down")
            return self.runner()(argv, **kw)
        code, out, err = self.report("report", runner=run)
        self.assertIn("unmounted anonymous volumes: not readable (docker volume ls: exit 1: daemon down)", out)

    def test_s2_a_missing_docker_is_said_and_the_other_sections_still_print(self):
        code, out, err = self.report("report", docker="/nonexistent/docker")
        self.assertEqual(code, 0, err)
        self.assertIn("docker: not installed", out)
        self.assertEqual([l for l in out.splitlines() if not l.startswith(" ")], ["free", "docker", "worktrees", "caches", "orphans"])

    def test_s2_a_docker_that_fails_is_said_in_its_section(self):
        code, out, err = self.report("report", runner=self.runner(docker_code=1))
        self.assertEqual(code, 0)
        self.assertIn("docker: error: daemon down", out)

    def test_s3_worktrees_are_listed_per_agent_with_their_state_and_none_is_removed(self):
        self.make_repo()
        paths = [self.add_worktree("w-clean", "alpha"), self.add_worktree("w-dirty", "beta", dirty=True), self.add_worktree("w-ahead", "beta", unpushed=True)]
        code, out, err = self.report("report")
        self.assertRegex(out, r"alpha  \S+w-clean  \S+ \w+  clean, pushed")
        self.assertRegex(out, r"beta  \S+w-dirty  \S+ \w+  dirty, pushed")
        self.assertRegex(out, r"beta  \S+w-ahead  \S+ \w+  clean, unpushed")
        self.assertTrue(all(p.exists() for p in paths))
        self.assertEqual(len(sb.read_worktrees(self.world.state)), 3)

    def test_s3_past_the_cap_the_rest_are_counted_and_a_missing_directory_is_said(self):
        self.make_repo()
        one, two, three = (self.add_worktree("w-%d" % i, "alpha") for i in range(3))
        shutil.rmtree(str(three))
        with mock.patch.object(sb, "DISK_REPORT_WORKTREES", 2):
            code, out, err = self.report("report")
        self.assertIn("1 more not read (cap 2)", out)
        code, out, err = self.report("report")
        self.assertIn("gone (registered, directory missing)", out)

    def test_orphan_candidates_are_init_children_that_name_a_registered_worktree_or_the_temp_dir(self):
        self.make_repo()
        wt = self.add_worktree("WT", "alpha")
        self.ps_text = "  101 1 01:02:03 python3 %s/test.py\n  102 7 00:01 python3 %s/test.py\n  103 1 00:09 /usr/bin/other\n  104 1 5 sleep %s/x\n" % (wt, wt, self.temp)
        code, out, err = self.report("report")
        self.assertIn("candidates: 2 ", out)
        self.assertIn("101  up 01:02:03", out)
        self.assertNotIn("102  up", out)
        self.assertIn("nothing is killed", out)

    def test_orphan_lines_show_the_program_only_and_are_capped_at_ten(self):
        self.ps_text = "".join("  %d 1 00:0%d python3 --token=SECRET %s/x\n" % (200 + i, i % 10, self.temp) for i in range(11))
        code, out, err = self.report("report")
        self.assertIn("candidates: 11 ", out)
        self.assertEqual(len([l for l in out.splitlines() if l.startswith("    2")]), 10)
        self.assertNotIn("SECRET", out)

    def test_a_walk_past_its_time_budget_is_a_lower_bound_and_the_report_marks_it(self):
        ticks = iter(range(0, 1000, 10))
        size, complete = sb.tree_size(self.temp, seconds=5, clock=lambda: next(ticks))
        self.assertFalse(complete)
        with mock.patch.object(sb, "tree_size", lambda path: (1234, False)):
            code, out, err = self.report("report")
        self.assertIn("temp dir: >=1.2 KB", out)

    def test_a_registered_directory_that_is_not_a_git_repository_is_said_not_cleaned(self):
        plain = self.home / "not-git"
        plain.mkdir()
        (plain / "f").write_text("x")
        self.assertTrue(sb.register_worktree(self.world.state, str(plain), "alpha", None, "x", 1))
        code, out, err = self.report("report")
        self.assertRegex(out, r"alpha  \S+not-git  .*git cannot read it")
        self.assertTrue(plain.exists())

    def test_a_docker_option_before_the_action_is_honoured(self):
        code, out, err = self.report("report", docker="/nonexistent/docker")
        self.assertIn("docker: not installed", out)
        with captured() as (out, err):
            code = sb.main(["disk", "--docker", "/nonexistent/docker", "report"], runner=self.runner(), now=self.world.clock.now)
        self.assertIn("docker: not installed", out.getvalue())

    def test_orphans_say_so_when_ps_fails(self):
        def run(argv, **kwargs):
            if argv[0] == "ps":
                return subprocess.CompletedProcess(argv, 1, "", "no")
            return self.runner()(argv, **kwargs)
        code, out, err = self.report("report", runner=run)
        self.assertIn("candidates: not readable", out)

    def test_s5_a_bare_disk_runs_the_report_and_the_other_commands_are_unchanged(self):
        code, out, err = self.report()
        self.assertEqual(code, 0, err)
        self.assertIn("orphans", out)
        with captured() as (out, err):
            code = sb.main(["disk", "prune", "--dry-run", "--docker", str(self.docker_path)], runner=FakePruneDocker(), now=self.world.clock.now)
        self.assertEqual(code, 0)
        self.assertIn("builder prune", out.getvalue())
        self.assertIn("image prune", out.getvalue())

    def test_the_size_walk_stops_at_its_budget_and_says_it_is_a_lower_bound(self):
        for i in range(5):
            (self.temp / ("f%d" % i)).write_bytes(b"x" * 10)
        size, complete = sb.tree_size(self.temp, entries=3)
        self.assertFalse(complete)
        self.assertEqual(sb.tree_size(self.temp)[1], True)
        self.assertEqual(sb.tree_size(self.temp)[0], 3050)

    def test_s4_the_docs_say_what_the_reap_docker_dry_run_prints_and_ignores(self):
        text = (REPO / "docs" / "switchboard.md").read_text()
        section = text[text.index("### Docker: label convention"):]
        section = section[:section.index("\n### ", 10)] if "\n### " in section[10:] else section
        for phrase in ("ignored silently", "expired", "kept", "error:"):
            self.assertIn(phrase, section.lower())


class TestTempJanitor(Base):
    """The temp-directory janitor (ask #321): old AND unnamed entries only, a dry run by default, links never followed, each removal audited."""

    def setUp(self):
        super().setUp()
        self.world = World(self, agents=("coder",), config={})
        self.jan = sb.load_disk_janitor()
        self.temp = self.home / "jtmp"
        self.temp.mkdir()
        self.outside = self.home / "outside"
        self.outside.mkdir()
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "temp_janitor": {"dir": str(self.temp), "keep": ["keepme-*"]}})
        self.shift(10)   # the janitor's clock: ten days after the files these tests create (a change time cannot be set back, so the clock moves forward)
        (self.world.state / "state-marker.json").write_text("{}")   # a state directory with no record at all is refused
        self.lsof = "p1\nfcwd\nn/\n"
        self.lsof_code = 0
        self.world.add_agent("cos", fleet={"role": "chief-of-staff"})
        self.as_cos()

    def shift(self, days):
        self.world.clock.t = time.time() + days * 86400
        self.now = self.world.clock.now()

    def routed(self, argv, **kwargs):
        if argv[0] == "lsof":
            return subprocess.CompletedProcess(argv, self.lsof_code, self.lsof, "")
        return self.world.route(argv, **kwargs)

    def as_cos(self):
        os.environ["HERDR_PANE_ID"] = self.world.panes["cos"]

    def old(self, name, days=10, body="x", directory=False):
        path = self.temp / name
        if directory:
            path.mkdir()
            (path / "inner.txt").write_text(body)
        else:
            path.write_text(body)
        stamp = self.now - days * 86400
        for p in ([path / "inner.txt"] if directory else []) + [path]:
            os.utime(str(p), (stamp, stamp))
        return path

    def fingerprint_of(self, runner):
        with captured() as (out, err):
            sb.main(["disk", "janitor"], runner=runner, now=self.world.clock.now, socket_call=self.world.herdr.socket)
        return re.findall(r"preview fingerprint: ([0-9a-f]{16})", out.getvalue())[-1]

    def run_cli(self, *argv):
        def once(args):
            with captured() as (out, err):
                code = sb.main(["disk", "janitor", *args], runner=self.routed, now=self.world.clock.now, socket_call=self.world.herdr.socket)
            return code, out.getvalue(), err.getvalue()
        return once(reviewed_janitor_argv(argv, lambda a: once(a)[1]))

    def audits(self):
        return [e for e in self.world.audit() if e["event"] == "temp.removed"]

    def test_s1_only_the_old_unnamed_entry_goes_and_a_dry_run_removes_nothing(self):
        gone = self.old("scratch-old-unnamed.log")
        by_path = self.old("named-by-path.txt")
        by_name = self.old("named-by-basename-dir", directory=True)
        glob = self.old("keepme-notes.txt")
        marked = self.old("marked-dir", directory=True)
        (marked / ".fleet-keep").write_text("")
        young = [self.old("young-file.txt", days=1), self.old("young-dir", days=2, directory=True)]
        (self.world.state / "reminders.json").write_text(json.dumps({"r1": {"text": "read %s later" % by_path}}))
        (self.world.state / "other.json").write_text(json.dumps({"brief": "see named-by-basename-dir for the log"}))
        code, out, err = self.run_cli()
        self.assertEqual(code, 0, err)
        self.assertEqual(out.count("would remove"), 1)
        self.assertIn("would remove scratch-old-unnamed.log", out)
        self.assertTrue(gone.exists())
        code, out, err = self.run_cli("--apply")
        self.assertEqual(code, 0, err)
        self.assertFalse(gone.exists())
        for kept in [by_path, by_name, glob, marked] + young:
            self.assertTrue(kept.exists(), kept.name)
        self.assertIn("kept named-by-path.txt: named by the fleet's records", out)
        self.assertIn("kept keepme-notes.txt: matches a keep glob", out)
        self.assertIn("holds a .fleet-keep marker", out)
        self.assertTrue(self.temp.exists())

    def test_s2_a_link_is_removed_as_a_link_a_foreign_and_an_oversized_entry_are_kept(self):
        target = self.outside / "precious"
        target.mkdir()
        for i in range(5):
            (target / ("f%d" % i)).write_text("keep me")
        link = self.temp / "link-to-outside"
        os.symlink(str(target), str(link))
        os.utime(str(link), (self.now - 10 * 86400,) * 2, follow_symlinks=False)
        big = self.old("big-dir", directory=True)
        for i in range(6):
            (big / ("g%d" % i)).write_text("x")
            os.utime(str(big / ("g%d" % i)), (self.now - 10 * 86400,) * 2)
        with mock.patch.object(self.jan, "WALK_ENTRIES", 3):
            code, out, err = self.run_cli("--apply")
        self.assertEqual(code, 0, err)
        self.assertFalse(link.is_symlink() or link.exists())
        self.assertEqual(len(list(target.iterdir())), 5, "the link's target is untouched")
        self.assertTrue(big.exists())
        self.assertIn("kept big-dir: too many files", out)
        rows = self.jan.scan(self.temp, self.world.state, self.now, self.jan.settings({}), uid=os.getuid() + 1)
        self.assertTrue(rows and all(r["action"] == "keep" and r["why"] == "owned by another user" for r in rows))

    def test_the_temp_directory_must_be_a_plain_directory_the_user_owns_and_not_close_to_the_root(self):
        link = self.home / "linked-tmp"
        os.symlink(str(self.temp), str(link))
        self.assertFalse(self.jan.safe_dir(link)[0])
        self.assertFalse(self.jan.safe_dir(Path("/"))[0])
        self.assertFalse(self.jan.safe_dir(Path(os.path.expanduser("~")))[0])
        self.assertTrue(self.jan.safe_dir(self.temp)[0])

    def test_s3_each_removal_is_one_audit_line_and_the_kill_switch_removes_nothing(self):
        self.old("a-old-one.txt")
        self.old("b-old-two.txt")
        code, out, err = self.run_cli("--apply")
        self.assertEqual(code, 0, err)
        self.assertEqual([(e["subject"], e["detail"]["bytes"]) for e in self.audits()], [("a-old-one.txt", 1), ("b-old-two.txt", 1)])
        self.old("c-old-three.txt")
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "temp_janitor": {"dir": str(self.temp), "enabled": False}})
        code, out, err = self.run_cli("--apply")
        self.assertEqual(code, 1)
        self.assertIn("switched off", err)
        self.assertTrue((self.temp / "c-old-three.txt").exists())

    def test_s4_an_ordinary_agent_may_not_apply_and_anyone_may_look(self):
        victim = self.old("old-file.txt")
        os.environ["HERDR_PANE_ID"] = self.world.panes["coder"]
        code, out, err = self.run_cli("--apply")
        self.assertEqual(code, 1)
        self.assertIn("only the operator or the Chief of Staff", err)
        self.as_cos()
        self.assertTrue(victim.exists())
        code, out, err = self.run_cli()
        self.assertEqual(code, 0, err)
        self.assertIn("would remove old-file.txt", out)

    def raw_cli(self, *argv):
        with captured() as (out, err):
            code = sb.main(["disk", "janitor", *argv], runner=self.routed, now=self.world.clock.now, socket_call=self.world.herdr.socket)
        return code, out.getvalue(), err.getvalue()

    def test_958_a_hand_run_apply_needs_the_reviewed_fingerprint_of_the_current_preview(self):
        victim = self.old("old-unnamed.log")
        code, out, err = self.raw_cli("--apply")
        self.assertNotEqual(code, 0)
        self.assertIn("--i-reviewed", err)
        self.assertTrue(victim.exists(), "no flag: nothing removed")
        code, out, err = self.raw_cli("--apply", "--i-reviewed", "0" * 16)   # a stale fingerprint
        self.assertNotEqual(code, 0)
        self.assertIn("is not this preview's fingerprint", err)
        self.assertTrue(victim.exists(), "a stale fingerprint: nothing removed")
        code, out, err = self.raw_cli("--i-reviewed", "0" * 16)   # the flag without --apply
        self.assertNotEqual(code, 0)
        code, dry, err = self.raw_cli()
        self.assertEqual(code, 0, err)
        fingerprint = re.findall(r"preview fingerprint: ([0-9a-f]{16})", dry)[-1]
        self.assertTrue(victim.exists(), "a dry run removes nothing")
        # the list changes after it was read: the fingerprint no longer matches
        other = self.old("old-second.log")
        code, out, err = self.raw_cli("--apply", "--i-reviewed", fingerprint)
        self.assertNotEqual(code, 0)
        self.assertTrue(victim.exists() and other.exists())
        code, dry, err = self.raw_cli()
        fingerprint = re.findall(r"preview fingerprint: ([0-9a-f]{16})", dry)[-1]
        code, out, err = self.raw_cli("--apply", "--i-reviewed", fingerprint)
        self.assertEqual(code, 0, err)
        self.assertFalse(victim.exists() or other.exists())

    def test_958_the_fingerprint_is_the_janitors_own_function_of_the_rule_and_the_listed_names(self):
        self.old("old-a.log")
        self.old("old-b.log")
        code, dry, err = self.raw_cli()
        cfg = self.jan.settings(sb.load_config().get("temp_janitor"))
        expected = self.jan.preview_fingerprint(self.jan.rule_fingerprint(cfg), ["old-a.log", "old-b.log"])
        self.assertIn("preview fingerprint: %s" % expected, dry)

    def test_958_an_entry_that_qualifies_between_the_preview_and_the_apply_is_kept(self):
        victim = self.old("old-reviewed.log")
        real = self.jan.scan
        calls = [0]

        def scan_then_add(*a, **k):
            calls[0] += 1
            if calls[0] == 2:   # the command's own preview is the first scan, the apply's the second
                self.old("old-new-arrival.log")
            return real(*a, **k)
        fingerprint = self.fingerprint()
        calls[0] = 0
        with mock.patch.object(self.jan, "scan", scan_then_add):
            code, out, err = self.raw_cli("--apply", "--i-reviewed", fingerprint)
        self.assertEqual(code, 0, err)
        self.assertFalse(victim.exists())
        self.assertTrue((self.temp / "old-new-arrival.log").exists())
        self.assertIn("kept old-new-arrival.log: it was not in the preview you reviewed", out)

    def fingerprint(self, *argv):
        code, dry, err = self.raw_cli(*argv)
        self.assertEqual(code, 0, err)
        return re.findall(r"preview fingerprint: ([0-9a-f]{16})", dry)[-1]

    def test_958_s8_a_scripted_run_with_no_terminal_is_refused_and_a_typed_current_fingerprint_applies(self):
        victim = self.old("old-unnamed.log")
        fingerprint = self.fingerprint()
        person = os.environ.get("HERDR_PANE_ID")
        os.environ["HERDR_PANE_ID"] = "p_unknown_pane"   # a script or an agent: not established as the owner's terminal
        code, out, err = self.raw_cli("--apply", "--i-reviewed", fingerprint)
        self.assertEqual(code, 1)
        self.assertIn("only the operator or the Chief of Staff may --apply", err)
        self.assertTrue(victim.exists())
        if person is None:
            os.environ.pop("HERDR_PANE_ID", None)
        else:
            os.environ["HERDR_PANE_ID"] = person
        code, out, err = self.raw_cli("--apply", "--i-reviewed", fingerprint)
        self.assertEqual(code, 0, err)
        self.assertFalse(victim.exists())

    def test_958_s10_five_kinds_of_wrong_fingerprint_are_each_refused(self):
        victim = self.old("old-unnamed.log")
        good = self.fingerprint()
        cases = {"stale after a name change": None, "stale after a rule change": None, "empty": ("--i-reviewed", ""), "malformed": ("--i-reviewed", "not-a-hash"),
                 "with --weekly": ("--apply", "--weekly", "--i-reviewed", good)}
        refused = 0
        for name in cases:
            if name == "stale after a name change":
                extra = self.old("old-extra.log")
                argv = ("--apply", "--i-reviewed", good)
            elif name == "stale after a rule change":
                self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "temp_janitor": {"dir": str(self.temp), "days": 3}})
                argv = ("--apply", "--i-reviewed", good)
            elif name == "with --weekly":
                argv = cases[name]
            else:
                argv = ("--apply",) + cases[name]
            code, out, err = self.raw_cli(*argv)
            self.assertNotEqual(code, 0, name)
            self.assertTrue(victim.exists(), name)
            refused += 1
        self.assertEqual(refused, 5)
        self.assertTrue(extra.exists())

    def test_the_cap_per_call_and_a_failed_removal_are_said_and_a_failed_removal_is_not_audited(self):
        for i in range(3):
            self.old("capped-%d.txt" % i)
        with mock.patch.object(self.jan, "REMOVE_MAX", 2):
            code, out, err = self.run_cli("--apply")
        self.assertIn("only 2 entries handled per call", out)
        self.assertEqual(len(self.audits()), 2)
        self.assertEqual(len(list(self.temp.iterdir())), 1)
        with mock.patch.object(self.jan, "remove_entry", side_effect=OSError("busy")):
            code, out, err = self.run_cli("--apply")
        self.assertIn("could not remove capped-2.txt: busy", out)
        self.assertEqual(len(self.audits()), 2, "a failed removal writes no audit line")
        self.assertTrue((self.temp / "capped-2.txt").exists())

    def test_a_short_name_is_never_a_naming_a_jsonl_record_and_a_json_escaped_path_are(self):
        short = self.old("a.txt")
        long_ = self.old("escaped-\u00e9-name.txt")
        by_jsonl = self.old("named-in-jsonl-file.txt")
        (self.world.state / "short.json").write_text(json.dumps({"x": "a.txt is mentioned"}))
        (self.world.state / "events.jsonl").write_text(json.dumps({"note": "see named-in-jsonl-file.txt"}) + "\n")
        (self.world.state / "esc.json").write_text(json.dumps({"p": str(long_)}))
        (self.world.state / "archive.jsonl.gz").write_text("named-in-jsonl-file.txt")   # a compressed archive is never read
        code, out, err = self.run_cli("--apply")
        self.assertFalse(short.exists(), "a name under 6 characters names nothing")
        self.assertTrue(long_.exists(), "the JSON-escaped form of the path is found")
        self.assertTrue(by_jsonl.exists())
        (self.world.state / "events.jsonl").unlink()
        (self.world.state / "esc.json").unlink()
        code, out, err = self.run_cli("--apply")
        self.assertFalse(by_jsonl.exists(), "a .gz archive does not protect it")

    def test_records_that_cannot_be_read_in_full_mean_nothing_is_judged(self):
        victim = self.old("old-victim-file.txt")
        if os.getuid() != 0:   # root can read a file with mode 0
            (self.world.state / "reminders.json").write_text("{}")
            os.chmod(str(self.world.state / "reminders.json"), 0)
            try:
                code, out, err = self.run_cli("--apply")
            finally:
                os.chmod(str(self.world.state / "reminders.json"), 0o600)
            self.assertTrue(victim.exists())
            self.assertIn("could not be read in full", out)
        with mock.patch.object(self.jan, "STATE_TOTAL_BYTES", 5):
            (self.world.state / "reminders.json").write_text("x" * 50)
            code, out, err = self.run_cli("--apply")
        self.assertTrue(victim.exists())
        self.assertIn("could not be read in full", out)

    def test_an_entry_that_changes_after_the_scan_is_kept(self):
        victim = self.old("touched-after-scan.txt")
        real = self.jan.scan

        calls = [0]

        def scan_then_touch(*a, **k):
            rows = real(*a, **k)
            calls[0] += 1
            if calls[0] == 3:   # the person's dry run, the command's own preview, then the apply's scan
                os.utime(str(victim), (self.now, self.now))   # an agent writes to it between the scan and the removal
            return rows
        with mock.patch.object(self.jan, "scan", scan_then_touch):
            code, out, err = self.run_cli("--apply")
        self.assertTrue(victim.exists())
        self.assertIn("kept touched-after-scan.txt: it changed since the scan", out)
        self.assertEqual(self.audits(), [])

    def test_an_audit_line_that_cannot_be_written_stops_the_removing(self):
        self.old("a-first.txt")
        self.old("b-second.txt")
        def failing(name, detail):
            raise OSError("disk full")
        lines, removed, kept = self.jan.run(self.temp, self.world.state, self.now, self.jan.settings({}), True, failing)
        self.assertIn("STOPPED: a-first.txt was removed but its audit line could not be written (disk full)", " ".join(lines))
        self.assertEqual(removed, 1)
        self.assertTrue((self.temp / "b-second.txt").exists())

    def test_a_directory_outside_the_system_temp_directory_is_refused(self):
        outside = REPO / "scenarios"   # a real directory the user owns, outside the system temp directory and not the home directory
        ok, why = self.jan.safe_dir(outside)
        self.assertFalse(ok)
        self.assertIn("not under the system temp directory", why)
        systmp = self.home / "systmp"
        (systmp / "opencode").mkdir(parents=True)
        with mock.patch.object(tempfile, "gettempdir", lambda: str(systmp)):   # a system temp directory the test owns: the reasons do not depend on who owns /tmp
            ok, why = self.jan.safe_dir(systmp)
            self.assertFalse(ok)
            self.assertIn("is the system temp directory itself", why)
            self.assertTrue(self.jan.safe_dir(systmp / "opencode")[0])
            self.assertIn("not under the system temp directory", self.jan.safe_dir(self.temp)[1])
        lines, removed, kept = self.jan.run(outside, self.world.state, self.now, self.jan.settings({}), True, lambda *a: None)
        self.assertEqual((removed, lines[0][:8]), (0, "refused:"))

    def test_an_entry_on_another_device_than_the_temp_directory_is_kept(self):
        victim = self.old("mount-like.txt")
        real_lstat = os.lstat

        def lstat(path, *a, **k):
            info = real_lstat(path, *a, **k)
            if str(path) == str(victim):
                return os.stat_result((info.st_mode, info.st_ino, info.st_dev + 1, info.st_nlink, info.st_uid, info.st_gid, info.st_size, info.st_atime, info.st_mtime, info.st_ctime))
            return info
        with mock.patch.object(self.jan.os, "lstat", lstat):
            row = self.jan.judge(str(victim), "", self.now, self.jan.settings({}))
        self.assertEqual((row["action"], row["why"][:11]), ("keep", "is on anoth"))

    def test_a_bad_temp_janitor_key_is_refused_by_the_config_loader_and_is_not_an_unknown_key(self):
        bad = {"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "temp_janitor": {"days": 0}}
        with self.assertRaises(sb.ConfigError):
            sb.validate_config(bad, "test")
        good = dict(bad, temp_janitor={"days": 3})
        self.assertEqual(sb.validate_config(good, "test")["temp_janitor"], {"days": 3})

    def test_an_entry_a_live_process_has_as_its_working_directory_is_kept(self):
        victim = self.old("old-work-dir", directory=True)
        other = self.old("old-idle-dir", directory=True)
        self.lsof = "p41\nfcwd\nn%s/inner\np42\nfcwd\nn/\n" % victim
        code, out, err = self.run_cli("--apply")
        self.assertTrue(victim.exists())
        self.assertFalse(other.exists())
        self.assertIn("kept old-work-dir: a live process has it as its working directory", out)

    def test_when_the_process_list_cannot_be_read_every_candidate_is_kept(self):
        victim = self.old("old-victim.txt")
        for code_, text in ((2, ""), (1, "")):
            self.lsof_code, self.lsof = code_, text
            code, out, err = self.run_cli("--apply")
            self.assertTrue(victim.exists(), code_)
            self.assertIn("cannot say whether anything is using it", out)
        for failure in (OSError("no lsof"), subprocess.TimeoutExpired(["lsof"], 30)):
            def boom(argv, **kwargs):
                if argv[0] == "lsof":
                    raise failure
                return self.world.route(argv, **kwargs)
            with captured() as (out, err):
                sb.main(["disk", "janitor", "--apply", "--i-reviewed", self.fingerprint_of(boom)], runner=boom, now=self.world.clock.now, socket_call=self.world.herdr.socket)
            self.assertTrue(victim.exists())
            self.assertIn("lsof did not run", out.getvalue())

    def test_a_process_list_past_its_cap_keeps_every_candidate(self):
        victim = self.old("old-victim.txt")
        self.lsof = "p1\nfcwd\nn/\n" * 70000
        code, out, err = self.run_cli("--apply")
        self.assertTrue(victim.exists())
        self.assertIn("lsof listed more than 200000 lines", out)

    def test_an_old_modification_time_with_a_recent_change_time_is_kept(self):
        restored = self.old("restored-from-tar", days=30, directory=True)
        for p in (restored / "inner.txt", restored):
            os.utime(str(p), (time.time() - 30 * 86400,) * 2)   # a tar or cp -a restore: old mtimes, a change time of just now
        self.shift(1)
        code, out, err = self.run_cli("--apply")
        self.assertTrue(restored.exists())
        self.shift(10)
        code, out, err = self.run_cli("--apply")
        self.assertFalse(restored.exists(), "the same tree is removed once its change time is old too")

    def test_a_state_directory_with_no_record_at_all_keeps_everything(self):
        victim = self.old("old-victim.txt")
        (self.world.state / "state-marker.json").unlink()
        for leftover in self.world.state.glob("*.json*"):
            leftover.unlink()
        code, out, err = self.run_cli("--apply")
        self.assertTrue(victim.exists())
        self.assertIn("could not be read in full", out)
        lines, removed, kept = self.jan.run(self.temp, self.world.state, self.now, self.jan.settings({}), True, lambda *a: None)   # and directly: an empty state directory judges nothing
        self.assertEqual(removed, 0)
        self.assertTrue(victim.exists())

    def test_a_scan_that_spends_its_time_budget_keeps_the_rest_and_judges_those_before_it(self):
        self.old("a-old.txt")
        self.old("b-old.txt")
        t = [0]
        real = self.jan.judge

        def judge_then_pass_the_budget(*a, **k):
            row = real(*a, **k)
            t[0] += 1000   # the first entry's judging takes longer than the whole budget
            return row
        with mock.patch.object(self.jan, "judge", judge_then_pass_the_budget):
            rows = self.jan.scan(self.temp, self.world.state, self.now, self.jan.settings({}), clock=lambda: t[0])
        self.assertEqual(rows[0]["action"], "remove", "the entry reached before the budget ran out is judged")
        self.assertIn("time budget was spent", rows[1]["why"])
        self.assertEqual(rows[1]["action"], "keep")

    def test_a_hostile_name_is_printed_as_plain_text(self):
        self.old("bad\x1b[2Jname.txt")
        code, out, err = self.run_cli()
        self.assertIn("would remove bad", out)
        self.assertEqual([c for c in out if (ord(c) < 32 and c != "\n") or 0x7f <= ord(c) <= 0x9f], [])

    def test_a_bad_config_is_refused_with_its_reason(self):
        for bad in ({"days": 0}, {"days": "7"}, {"keep": "x"}, {"enabled": "yes"}, {"dir": "relative"}, {"other": 1}):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    self.jan.validate(bad)
        self.jan.validate({"days": 30, "keep": ["a*"], "dir": "/tmp/x", "enabled": True})

    def test_s5_the_docs_say_what_counts_as_named_and_the_other_disk_subcommands_stay(self):
        text = (REPO / "docs" / "switchboard.md").read_text()
        for phrase in ("fleet-keep", "GitHub issue", "temp_janitor"):
            self.assertIn(phrase, text)
