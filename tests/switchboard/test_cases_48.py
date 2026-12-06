"""Test classes moved out of bin/test-switchboard (text unchanged): cases_48."""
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


class TestChatClearHook(Base):
    """#457 slice 3: the daemon hook that records the offers, reads the owner's NEW messages in the Chief of Staff's session, judges each once and (only when `chat_clear.live`) clears.
    Fixtures only: a fake gh records every call, the decisions are written by hand, and nothing real is touched."""

    PR, REPO, NUMBER = "acme/app#9", "acme/app", 9
    H1, H2 = "a" * 40, "b" * 40

    def setUp(self):
        super().setUp()
        self.writes, self.reads, self.t0 = [], 0, None
        self.live = False
        self.build()

    def build(self, live=None, extra=None):
        chat = {"live": self.live if live is None else live}
        self.writes.clear()
        for stale in Path(sb.ensure_state_dir(None)).glob("chat-clear*"):
            stale.unlink()
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": FAKE_GH, "chat_clear": chat})   # the owner's file: the hook reads it afresh every pass
        impact = Path(sb.ensure_state_dir(None)) / sb.IMPACT_STATE_FILE
        if impact.exists():
            impact.unlink()
        self.world = World(self, agents=("cos", "coder"), config=dict({"gh": FAKE_GH, "jev": {"replay": "/fake/replay.json"}, "chat_clear": chat}, **(extra or {})))
        self.world.v2.sessions[self.world.sessions["cos"]]["metadata"]["fleet"]["role"] = "chief-of-staff"
        self.engine = self.world.new_engine("daemon")
        self.engine.gh_runner, self.engine.state_dir = self.route, self.world.state
        self.names = sb.label_names(self.engine.config)
        self.jev = self.engine.jev = FakeJev(self.picks(self.PR, 0.97))
        self.pr = {"state": "OPEN", "headRefOid": self.H1, "title": "t", "labels": [{"name": self.names["merge-captain"]}, {"name": self.names["hold-impact"]}]}
        self.engine.discover(self.world.clock.now())

    def picks(self, option, top=0.97):
        def answer(state, questions):
            criteria = list(questions["clears"]["criteria"])
            rest = [o for o in criteria if o != option]
            probabilities = {option: top}
            probabilities.update({o: (1 - top) / len(rest) for o in rest})
            return {"clears": {"type": "choice", "choice": option, "probabilities": probabilities}}
        return answer

    def route(self, argv, **kwargs):
        if argv[0] == FAKE_GH and argv[1:3] == ["pr", "view"]:
            self.reads += 1
            return subprocess.CompletedProcess(argv, 0, json.dumps(self.pr), "")
        if argv[0] == FAKE_GH and "--method" in argv:
            method = argv[argv.index("--method") + 1]
            if method == "GET":
                return subprocess.CompletedProcess(argv, 0, "{}", "")
            self.writes.append((method, argv[2], json.loads(kwargs["input"]) if kwargs.get("input") else None))
            return subprocess.CompletedProcess(argv, 0, "{}", "")
        return self.world.route(argv, **kwargs)

    def decisions(self, head=None, holds=("impact",), number=None, repo=None, kind="captain"):
        return [{"kind": kind, "repo": repo or self.REPO, "number": number or self.NUMBER, "head": head or self.H1, "holds": list(holds),
                 "headline": "#9 changes the migrations", "review_evidence": "reviewed at aaaaaaaa by rev"}]

    def hook(self, decisions=None):
        self.engine.discover(self.world.clock.now())
        sb.decisions_from_notices(self.engine, self.world.clock.now())               # the REAL notice reader marks the input, as in every pass
        sb.chat_clear_pass(self.engine, self.decisions() if decisions is None else decisions, self.world.clock.now())

    def test_the_offers_are_kept_while_the_notice_read_is_not_whole_and_dropped_only_by_a_whole_pass(self):
        self.hook()                                                                  # the PR is held: its offer records the head shown
        cc = sb.load_module("chat_clear")
        before = cc.read_offers(self.world.state)
        self.assertEqual(len(before), 1)
        now = self.world.clock.now()
        item = {"repo": "acme/api", "number": 99, "created": now, "note": None, "from": "platform"}
        skipped = {"at": 0, "facts": None, "stale": True, "skipped": True, "confirmed": None, "error": "budget"}
        with mock.patch.object(sb, "read_pr_notices", return_value=[item]), mock.patch.object(sb, "notice_facts", return_value=skipped):
            sb.decisions_from_notices(self.engine, now)                              # the REAL reader: one noticed PR unread
        self.assertFalse(sb.whole(self.engine, "notices")[0])
        sb.chat_clear_pass(self.engine, [], now)                                     # the held PR is absent from this list: no evidence it left
        self.assertEqual(cc.read_offers(self.world.state), before)                   # the head the person was shown is kept
        self.assertIn("whole.skipped", [e["event"] for e in self.world.audit()])
        self.hook(decisions=[])                                                      # a whole pass without the PR: its offer goes
        self.assertEqual(cc.read_offers(self.world.state), {})

    def say(self, text, lasts=0, **kw):
        self.world.tick(5)
        self.world.v2.start_turn(self.world.sessions["cos"], text, fleet=False, lasts=lasts, **kw)

    def shown_then_say(self, text, decisions=None):
        self.hook(decisions)            # the offer is recorded (shown) first
        self.say(text)
        self.hook(decisions)

    def events(self, name):
        return [e for e in self.world.audit() if e["event"] == name]

    def label_deletes(self):
        return sorted(w[1].rsplit("/", 1)[1].replace("%3A", ":") for w in self.writes if w[0] == "DELETE")

    def comments(self):
        return [w for w in self.writes if w[1].endswith("/comments")]

    def cos_texts(self):
        return [a["text"] for a in self.world.admissions("cos") if "chat clear" in a["text"]]

    def test_s1_live_a_confirmed_clear_is_made_at_the_shown_head_and_quotes_his_words_in_the_comment_the_audit_and_the_reply(self):
        self.live = True
        self.build()
        self.shown_then_say("9 is good to go")
        self.assertEqual(self.label_deletes(), sorted([self.names["hold-impact"], self.names["merge-captain"]]))
        self.assertEqual([w for w in self.writes if w[0] == "POST" and w[1].endswith("/labels")], [], "a clear never ADDS a label")
        (comment,) = self.comments()
        self.assertIn("9 is good to go", comment[2]["body"])
        self.assertIn("`%s`" % self.H1[:8], comment[2]["body"])
        (cleared,) = self.events("gate.hold_cleared")
        self.assertEqual((cleared["detail"]["head"], cleared["detail"]["reason"], cleared["detail"]["by"]), (self.H1, "9 is good to go", "owner (chat)"))
        self.assertTrue(cleared["detail"]["via"].startswith("chat:"))
        (verdict,) = [e for e in self.events("chat_clear.verdict") if e["detail"]["action"] == "clear"]
        self.assertEqual((verdict["detail"]["quote"], verdict["detail"]["live"], verdict["detail"]["would_clear"]), ("9 is good to go", True, True))
        self.assertTrue(any("Cleared acme/app#9" in t and "9 is good to go" in t for t in self.cos_texts()), self.cos_texts())
        self.assertEqual(sb.read_impact_state(self.world.state)[0]["clears"][self.PR]["head"], self.H1, "the head-bound state stops the daemon re-adding it")

    def test_s2_the_default_is_shadow_the_verdict_is_logged_with_probabilities_and_nothing_is_written_or_sent(self):
        self.shown_then_say("9 is good to go")
        self.assertEqual(self.writes, [])
        self.assertEqual(self.cos_texts(), [])
        self.assertEqual(self.events("gate.hold_cleared"), [])
        (verdict,) = self.events("chat_clear.verdict")
        detail = verdict["detail"]
        self.assertEqual((detail["live"], detail["would_clear"], detail["action"], detail["quote"]), (False, True, "clear", "9 is good to go"))
        self.assertGreaterEqual(detail["probabilities"][self.PR], 0.9)
        self.assertEqual(sb.chat_clear_config({}), {"enabled": True, "live": False})
        for value in ("yes", 1, None, "true", [True]):
            self.assertEqual(sb.chat_clear_config({"chat_clear": {"live": value}}), {"enabled": True, "live": False}, "only a real true is live: %r" % (value,))
        self.assertEqual(sb.chat_clear_config({"chat_clear": {"live": True}}), {"enabled": True, "live": True})
        self.assertEqual(sb.chat_clear_config({"chat_clear": {"enabled": False, "live": True}}), {"enabled": False, "live": True})
        for bad in ({"live": "true"}, {"live": 1}, {"other": True}, [True], "live"):
            with self.assertRaises(sb.ConfigError, msg=bad):
                sb.validate_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "chat_clear": bad})
        self.assertEqual(sb.validate_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "chat_clear": {"live": True}})["chat_clear"], {"live": True})

    def test_s12_in_shadow_an_unsure_message_is_logged_once_and_nothing_is_sent(self):
        self.jev.rule = self.picks(self.PR, 0.6)
        self.hook()
        self.say("9 is good to go")
        for _ in range(3):
            self.hook()
            self.world.tick(5)
        (verdict,) = self.events("chat_clear.verdict")
        self.assertEqual((verdict["detail"]["action"], verdict["detail"]["live"], verdict["detail"]["why"]), ("ask", False, "jev"))
        self.assertIn("unsure", verdict["detail"]["reason"])
        self.assertEqual((self.writes, self.cos_texts()), ([], []))
        self.assertEqual(len(self.jev.calls), 1)

    def test_s3_the_same_words_from_an_agent_or_with_fleet_metadata_are_never_read_and_cost_no_call(self):
        self.live = True
        self.build()
        self.hook()
        self.world.tick(5)
        self.world.v2.start_turn(self.world.sessions["cos"], "9 is good to go", fleet=True, lasts=0)
        self.hook()
        self.assertEqual((self.jev.calls, self.writes, self.events("chat_clear.verdict")), ([], [], []))
        cc = sb.load_module("chat_clear")
        for message in ({"id": "a1", "type": "assistant", "text": "9 is good to go", "time": {"created": 1}}, {"id": "a2", "type": "user", "content": [{"type": "tool_result", "text": "9 is good to go"}]},
                        {"id": "a3", "type": "synthetic", "text": "9 is good to go"}, {"id": "a4", "role": "assistant", "type": "user", "text": "9 is good to go"}):
            self.assertEqual(cc.person_messages([message], set(), 100, lambda m: 99), [], message)

    def test_s4_unsure_several_hedged_unreachable_and_another_pr_write_nothing_and_ask_once_per_message(self):
        self.live = True
        for text, rule, fragment in (("all impacts cleared", self.picks("several", 0.95), "names no pull request number"), ("9 is good to go once CI passes", self.picks(self.PR, 0.99), "not a plain clearing sentence"),
                                     ("9 is good to go", self.picks(self.PR, 0.6), "could not be sure"), ("9 is good to go", None, "could not be sure"),
                                     ("9 is good to go", self.picks("acme/app#10", 0.99), "could not be sure")):
            with self.subTest(text=text, fragment=fragment):
                self.build()
                verdicts_before = len(self.events("chat_clear.verdict"))
                self.jev.rule = rule
                decisions = self.decisions() + self.decisions(number=10)
                self.shown_then_say(text, decisions)
                self.assertEqual(self.writes, [])
                (asked,) = self.cos_texts()
                self.assertIn(fragment, asked)
                self.assertIn("acme/app#9", asked)
                for _ in range(3):
                    self.world.tick(5)
                    self.hook(decisions)
                self.assertEqual(len(self.cos_texts()), 1, "one question per message, however many passes")
                self.assertEqual(len(self.events("chat_clear.verdict")) - verdicts_before, 1)

    def test_s5_a_push_after_the_offer_clears_nothing_and_the_question_shows_the_new_head(self):
        self.live = True
        self.build()
        self.hook()
        self.say("9 is good to go")
        self.pr["headRefOid"] = self.H2   # the push
        self.hook(self.decisions(head=self.H2))
        self.assertEqual(self.writes, [])
        (asked,) = self.cos_texts()
        self.assertIn("new head since you were shown it", asked)
        self.assertIn(self.H2[:8], asked)
        (verdict,) = self.events("chat_clear.verdict")
        self.assertEqual((verdict["detail"]["action"], verdict["detail"]["why"]), ("ask", "head_changed"))
        self.assertEqual(sb.load_module("chat_clear").read_offers(self.world.state)[self.PR]["head"], self.H2, "the question put the new head in front of him")
        self.say("9 also good to go")
        self.hook(self.decisions(head=self.H2))
        self.assertEqual(self.label_deletes(), sorted([self.names["hold-impact"], self.names["merge-captain"]]), "after he was shown the new head, his next words clear it")
        self.assertEqual(sb.read_impact_state(self.world.state)[0]["clears"][self.PR]["head"], self.H2, "the state is bound to the head he was shown and GitHub confirmed")

    def test_s5b_a_head_that_moves_between_the_decision_and_the_effect_is_refused_at_the_point_of_effect(self):
        self.live = True
        self.build()
        self.hook()
        self.say("9 is good to go")
        self.pr["headRefOid"] = self.H2   # GitHub's head moved after the daemon's picture was made
        self.hook()
        self.assertEqual(self.label_deletes(), [])
        self.assertEqual(len(self.events("chat_clear.failed")), 1)
        (asked,) = self.cos_texts()
        self.assertIn("no longer held for you or its labels changed", asked)
        self.assertEqual(sb.read_impact_state(self.world.state)[0]["clears"], {})

    def test_s6_only_owner_tier_hold_labels_and_the_captain_marker_are_removed_and_another_hold_is_never_offered_or_touched(self):
        self.live = True
        self.build()
        self.pr["labels"] = [{"name": self.names["hold-credential"]}, {"name": self.names["parked"]}, {"name": "bug"}]
        self.shown_then_say("9 is good to go", self.decisions(holds=("credential",)))
        self.assertEqual(self.label_deletes(), [self.names["hold-credential"]], "the credential hold goes; parked, bug and the rest stay")
        self.build()
        self.pr["labels"] = [{"name": self.names["hold-impact"]}, {"name": self.names["hold-security"]}, {"name": self.names["merge-captain"]}]
        self.shown_then_say("9 is good to go", self.decisions(holds=("impact", "security")))
        self.assertEqual(self.writes, [], "a PR that also has another hold label is never offered, so never touched")
        self.assertEqual(self.jev.calls, [], "and with nothing offered nothing is judged")
        self.build()
        self.pr["labels"] = [{"name": self.names["parked"]}]
        self.shown_then_say("9 is good to go", self.decisions(holds=()))   # a row with no owner-tier label
        self.assertEqual(self.writes, [], "his words name it, but at the point of effect it carries no owner-tier label: refused, nothing removed")
        self.assertEqual(len(self.events("chat_clear.failed")), 1)

    def test_s7_nothing_but_the_daemons_publish_calls_the_hook_and_no_command_takes_text_as_the_owners_word(self):
        import ast
        tree = ast.parse(switchboard_source())
        callers = {}
        for fn in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]:
            for call in [c for c in ast.walk(fn) if isinstance(c, ast.Call)]:
                name = call.func.id if isinstance(call.func, ast.Name) else None
                if name in ("chat_clear_pass", "_chat_clear_act", "chat_clear_apply", "_chat_clear_pass"):
                    callers.setdefault(name, set()).add(fn.name)
        self.assertEqual(callers, {"chat_clear_pass": {"publish_decisions"}, "_chat_clear_pass": {"chat_clear_pass"}, "_chat_clear_act": {"_chat_clear_pass"}, "chat_clear_apply": {"_chat_clear_act"}})
        self.assertFalse([n for n in callers if any(f.startswith("cmd_") for f in callers[n])], "no command calls the chat clear")
        self.live = True
        self.build(live=True)
        self.hook()
        self.say("9 is good to go")
        cli = self.world.new_engine("cli")   # a command's engine with everything else the daemon's has: only the actor differs
        cli.gh_runner, cli.jev, cli.state_dir, cli.discovery = self.route, self.jev, self.world.state, self.engine.discovery
        cli.audit = self.engine.audit
        self.assertEqual(cli.actor, "cli")
        sb.chat_clear_pass(cli, self.decisions(), self.world.clock.now())
        self.assertEqual((self.writes, self.jev.calls), ([], []), "only the daemon's engine runs it")
        sb.chat_clear_pass(self.engine, self.decisions(), self.world.clock.now())
        self.assertEqual(len(self.jev.calls), 1, "the same state with the daemon's actor does run")

    def test_s8_the_quote_is_one_line_at_most_300_characters_with_no_control_characters_and_no_secret(self):
        self.live = True
        self.build()
        self.hook()
        self.say("9 is good to go" + " ok" * 200)   # a plain sentence that passes the floor and is far over the quote limit
        self.hook()
        (comment,) = self.comments()
        (cleared,) = self.events("gate.hold_cleared")
        (verdict,) = self.events("chat_clear.verdict")
        self.assertEqual(verdict["detail"]["action"], "clear", "the long plain sentence passed the floor")
        for text in (cleared["detail"]["reason"], verdict["detail"]["quote"]):
            self.assertLessEqual(len(text), 300)
            self.assertTrue(text.startswith("9 is good to go ok ok"))
            self.assertNotIn("\n", text)
        # a message that is refused still has its words quoted, with control characters and secret-like strings taken out, in the log and in the reply
        self.build()
        token = "ghp_" + "A1b2C3d4" * 4
        self.hook()
        self.say("9 is good to go %s \x1b[31m\n\t once CI passes" % token)   # the secret sits inside the first 300 characters
        self.hook()
        self.assertEqual(self.writes, [])
        (refused,) = self.events("chat_clear.verdict")[-1:]
        self.assertEqual(refused["detail"]["action"], "ask")
        self.assertIn("[secret]", refused["detail"]["quote"])
        self.assertNotIn(token, refused["detail"]["quote"])
        for text in (json.dumps(self.events("chat_clear.verdict")), "\n".join(self.cos_texts())):
            self.assertNotIn(token, text)
            self.assertNotIn("\x1b", text)
        self.assertIn("[secret]", "\n".join(self.cos_texts()))
        # an @mention or a code span in his words never renders in the public comment
        self.build()
        self.hook()
        self.say("9 is good to go @someone `x`")
        self.hook()
        self.assertEqual(self.comments(), [], "the floor refuses the @ and the backtick: nothing is cleared or commented")
        cc = sb.load_module("chat_clear")
        self.assertEqual(cc.quote("a @b `c`"), "a @b `c`")
        self.build(live=True)
        self.hook()
        sb.chat_clear_apply(self.engine, cc, self.PR, sb.load_module("chat_clear").read_offers(self.world.state)[self.PR], "ok @someone `x`", "m1", self.world.clock.now())
        (comment,) = self.comments()
        self.assertNotIn("@someone", comment[2]["body"])
        self.assertNotIn("`x`", comment[2]["body"])

    def test_s9_with_nothing_held_nothing_is_read_or_asked_and_each_message_is_judged_once_across_passes_and_restarts(self):
        self.live = True
        self.build()
        self.say("9 is good to go")
        self.hook(decisions=[])
        self.assertEqual((self.jev.calls, self.events("chat_clear.verdict")), ([], []), "no offer: his messages are not even read")
        self.world.v2.sessions[self.world.sessions["cos"]]["messages"].clear()
        self.hook()
        self.say("all impacts cleared")
        for _ in range(4):
            self.hook()
        self.assertEqual(len(self.jev.calls), 1, "ONE Jev call for the one new message, however many passes")
        self.engine = self.world.new_engine("daemon")   # a restart: the handled messages are remembered on disk
        self.engine.gh_runner, self.engine.jev, self.engine.state_dir = self.route, self.jev, self.world.state
        self.hook()
        self.assertEqual(len(self.jev.calls), 1, "and not again after a restart")
        self.assertEqual(len(self.cos_texts()), 1)
        for n in range(5):
            self.say("is 9 good to go %d" % n)
        self.hook()
        self.assertEqual(len(self.jev.calls), 1 + sb.CHAT_CLEAR_NEW_PER_PASS, "exactly the cap of new messages is judged in one pass")

    def test_s10_a_clear_stays_for_its_head_and_the_daemon_judges_a_new_head_again(self):
        self.live = True
        self.build()
        self.shown_then_say("9 is good to go")
        state = sb.read_impact_state(self.world.state)[0]
        self.assertEqual(state["clears"][self.PR]["head"], self.H1)
        report = {"pr": self.PR, "head": self.H1, "reasons": ["x"], "floor_paths": [], "globs": []}
        self.assertEqual(sb.apply_impact_hold(self.engine, self.REPO, 9, report, {"labels": []}), 0, "the same head: the daemon does not re-add the hold")
        self.assertEqual([w for w in self.writes if w[0] == "POST"], [w for w in self.writes if w[1].endswith("/comments")])
        self.pr["headRefOid"] = self.H2   # the pull request really is at the new head (#891: a write is only for the head the pull request has when it is read)
        self.assertGreater(sb.apply_impact_hold(self.engine, self.REPO, 9, dict(report, head=self.H2), {"labels": []}), 0, "a new head is judged and held again")

    def test_s11_the_core_removes_only_owner_tier_labels_and_refuses_anything_else_or_a_moved_head(self):
        self.build(live=True)
        with self.assertRaises(RuntimeError):
            sb.impact_clear_core(self.engine, self.route, self.REPO, 9, "owner (chat)", "x" * 12, remove=[self.names["parked"]])
        with self.assertRaises(RuntimeError):
            sb.impact_clear_core(self.engine, self.route, self.REPO, 9, "owner (chat)", "x" * 12, remove=[self.names["hold-impact"], "bug"])
        with self.assertRaises(RuntimeError):
            sb.impact_clear_core(self.engine, self.route, self.REPO, 9, "owner (chat)", "x" * 12, remove=[])
        with self.assertRaises(sb.NoticeError):
            sb.impact_clear_core(self.engine, self.route, self.REPO, 9, "owner (chat)", "x" * 12, remove=[self.names["hold-impact"]], head=self.H2)
        self.assertEqual(self.writes, [])
        self.assertEqual(sb.read_impact_state(self.world.state)[0]["clears"], {}, "a refused clear leaves no state")
        for label in ("hold-impact", "hold-credential", "hold-policy", "merge-captain"):
            self.writes.clear()
            sb.impact_clear_core(self.engine, self.route, self.REPO, 9, "owner (chat)", "x" * 12, remove=[self.names[label]], head=self.H1)
            self.assertEqual(self.label_deletes(), [self.names[label]])

    def test_a_hold_label_added_or_a_close_between_the_two_reads_is_refused_by_the_core_on_the_read_it_clears_from(self):
        self.live = True
        for change in ({"labels": lambda names: [{"name": names["hold-impact"]}, {"name": names["hold-security"]}]}, {"state": lambda names: "CLOSED"}):
            self.build()
            self.hook()
            self.say("9 is good to go")
            reads = {"n": 0}
            real = self.route

            def second_read_differs(argv, **kwargs):
                if argv[0] == FAKE_GH and argv[1:3] == ["pr", "view"]:
                    reads["n"] += 1
                    if reads["n"] == 2:
                        changed = dict(self.pr, **{k: f(self.names) for k, f in change.items()})
                        return subprocess.CompletedProcess(argv, 0, json.dumps(changed), "")
                return real(argv, **kwargs)

            self.engine.gh_runner = second_read_differs
            self.hook()
            self.assertEqual(self.writes, [], change)
            self.assertEqual(reads["n"], 2, "the pre-read and the core's own read")
            self.assertEqual(sb.read_impact_state(self.world.state)[0]["clears"], {}, "no clear state for a refused clear")
            (failed,) = self.events("chat_clear.failed")[-1:]
            self.assertIn("changed since the owner was shown it" if "labels" in change else "is not open any more", failed["detail"]["error"], change)
            self.assertIn("no longer held for you", "\n".join(self.cos_texts()), change)

    def test_a_failed_point_of_effect_read_refuses_and_the_read_goes_through_the_repos_own_account_for_the_current_head(self):
        self.live = True
        self.build()
        self.hook()
        self.say("9 is good to go")
        real = self.route

        def failing(argv, **kwargs):
            if argv[0] == FAKE_GH and argv[1:3] == ["pr", "view"]:
                return subprocess.CompletedProcess(argv, 1, "", "HTTP 502")
            return real(argv, **kwargs)

        self.engine.gh_runner = failing
        self.hook()
        self.assertEqual(self.writes, [])
        self.assertEqual(sb.read_impact_state(self.world.state)[0]["clears"], {})
        self.assertEqual(len(self.events("chat_clear.failed")), 1, "a read that fails refuses the clear: one question, no write")
        seen = []
        self.build(live=True)
        self.engine.accounts = sb.GhAccounts({"gh": FAKE_GH, "call_timeout_seconds": 5, "gh_users": {"acme/*": "acct-app"}}, lambda argv, **k: subprocess.CompletedProcess(argv, 0, "tok-app\n", ""), self.world.clock.now, environ={})
        real = self.route

        def watching(argv, **kwargs):
            if argv[0] == FAKE_GH and argv[1:3] == ["pr", "view"]:
                seen.append(kwargs.get("env", {}).get("GH_TOKEN"))
            return real(argv, **kwargs)

        self.engine.gh_runner = watching
        self.hook()
        self.say("9 is good to go")
        self.hook()
        self.assertTrue(seen and all(token == "tok-app" for token in seen), "every point-of-effect read runs as the repo's own account: %r" % seen)
        self.assertEqual(len(seen), 2, "one pre-read and the core's own read, nothing from memory")

    def live_verdicts(self):
        return [e["detail"]["live"] for e in self.events("chat_clear.verdict")]

    def test_live_is_confirmed_by_the_current_config_file_every_pass_and_an_invalid_file_or_the_kill_file_means_shadow_at_once(self):
        self.live = True
        valid = {"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": FAKE_GH}
        cases = ((dict(valid, chat_clear={"live": True}), True), (dict(valid, chat_clear={"live": False}), False), (dict(valid), False), (dict(valid, chat_clear={"live": "true"}), False),
                 (dict(valid, chat_clear={"live": 1}), False), (dict(valid, chat_clear=None), False), (dict(valid, chat_clear={"live": True, "enabled": False}), False),
                 ("{not json", False), (dict(valid, chat_clear={"live": True, "other": 1}), False), (dict(valid, github_poll_seconds=-5, chat_clear={"live": True}), False))
        for file, live in cases:
            self.build()                       # this daemon runs on a config that says live
            self.write_config(file)            # ... and the file on disk now says something else
            self.hook()
            self.say("9 is good to go")
            self.hook()
            (verdict,) = self.events("chat_clear.verdict")[-1:]
            self.assertEqual(verdict["detail"]["live"], live, file)
            self.assertEqual(bool(self.label_deletes()), live, "labels are removed only while the current file confirms live: %r" % (file,))
            self.assertEqual(bool(self.cos_texts() or self.writes), live)

    def test_a_config_that_becomes_invalid_while_live_is_shadow_in_the_next_pass_and_says_so_once_and_the_kill_file_is_the_panic_stop(self):
        self.live = True
        self.build()
        self.hook()
        self.assertEqual([e["detail"]["mode"] for e in self.events("chat_clear.mode")], [], "live from the first pass: nothing to announce")
        self.write_config("{broken")
        self.hook()
        self.hook()
        modes = self.events("chat_clear.mode")
        self.assertEqual([m["detail"]["mode"][:23] for m in modes], ["shadow (config invalid: "[:23]], "said ONCE, loudly")
        self.assertIn("config invalid: ", modes[0]["detail"]["mode"])
        self.assertTrue(modes[0]["detail"]["why"].startswith("config invalid: "), "and the reason is said, so the owner knows what to fix")
        self.say("9 is good to go")
        self.hook()
        self.assertEqual((self.writes, self.live_verdicts()), ([], [False]))
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": FAKE_GH, "chat_clear": {"live": True}})
        self.say("9 also good to go")
        self.hook()
        self.assertEqual(self.live_verdicts(), [False, True], "a valid file that says live puts it back")
        self.assertEqual(self.events("chat_clear.mode")[-1]["detail"]["mode"], "live")
        # the kill file
        self.build()
        self.hook()
        (Path(self.world.state) / sb.CHAT_CLEAR_OFF_FILE).write_text("")
        self.say("9 is good to go")
        self.hook()
        self.assertEqual((self.writes, self.live_verdicts()[-1:]), ([], [False]), "the kill file forces shadow")
        self.assertEqual(self.events("chat_clear.mode")[-1]["detail"]["mode"], "shadow (kill file)")
        (Path(self.world.state) / sb.CHAT_CLEAR_OFF_FILE).unlink()
        os.symlink("/nonexistent/chat-clear-target", str(Path(self.world.state) / sb.CHAT_CLEAR_OFF_FILE))   # a DANGLING symlink is still the panic stop
        self.say("9 also good to go")
        self.hook()
        self.assertEqual(self.live_verdicts()[-1:], [False], "a dangling symlink kill file reads as present")
        self.assertEqual(self.events("chat_clear.mode")[-1]["detail"]["mode"], "shadow (kill file)")
        (Path(self.world.state) / sb.CHAT_CLEAR_OFF_FILE).unlink()
        self.say("9 is also good to go")
        self.hook()
        self.assertEqual(self.live_verdicts()[-1:], [True], "removed: back to the config's value")
        self.assertEqual(bool(self.label_deletes()), True)

    def test_a_kill_file_or_a_broken_config_that_appears_between_two_messages_of_one_pass_stops_the_second_one(self):
        self.live = True
        self.build()
        self.hook()
        self.say("all impacts cleared")
        self.world.tick(1)
        self.world.v2.start_turn(self.world.sessions["cos"], "9 is good to go", fleet=False, lasts=0)
        order = []
        real_act = sb._chat_clear_act

        def spy(engine, cc_, cfg, message, verdict, offers, heads, now):
            order.append((message["text"], cfg["live"]))
            if len(order) == 1:
                (Path(self.world.state) / sb.CHAT_CLEAR_OFF_FILE).write_text("")   # the stop is hit after the first message was handled
            return real_act(engine, cc_, cfg, message, verdict, offers, heads, now)

        with mock.patch.object(sb, "_chat_clear_act", spy):
            self.hook()
        self.assertEqual([live for _, live in order], [True, False], "the second message of the same pass is judged shadow: %r" % order)
        self.assertEqual(self.label_deletes(), [], "nothing was cleared by the second message")
        self.build()
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": FAKE_GH, "chat_clear": {"live": True}})
        Path(self.config_file).unlink()
        self.hook()
        self.say("9 is good to go")
        self.hook()
        self.assertEqual((self.writes, self.live_verdicts()[-1:]), ([], [False]), "a config file that is gone is not live")

    def test_the_hook_fails_quietly_and_never_clears_on_trouble(self):
        self.live = True
        self.build()
        self.hook()
        self.say("9 is good to go")
        with mock.patch.object(sb.load_module("chat_clear"), "decide", side_effect=RuntimeError("boom")):
            self.hook()
        self.assertEqual(self.writes, [])
        self.assertEqual(len(self.events("chat_clear.error")), 1, "an exception in the pass is audited and swallowed, never raised")
        self.build(live=True)
        self.hook()
        self.say("9 is good to go")
        with mock.patch.object(self.engine, "send", side_effect=RuntimeError("down")):
            self.hook()
        self.assertEqual(self.label_deletes(), sorted([self.names["hold-impact"], self.names["merge-captain"]]), "the clear is made; a reply that cannot be sent is audited")
        self.assertEqual(len(self.events("chat_clear.reply_failed")), 1)
        self.build(live=True)
        self.hook()
        self.say("9 is good to go")
        cleared_before = len(self.events("gate.hold_cleared"))
        with mock.patch.object(sb, "comment_as", side_effect=RuntimeError("no comment")):
            self.hook()
        self.assertEqual(len(self.events("chat_clear.comment_failed")), 1)
        self.assertEqual(len(self.events("gate.hold_cleared")) - cleared_before, 1, "the clear stands; only the comment failed")

    def test_enabled_false_reads_nothing_and_judges_nothing_and_v2_light_still_reads_once(self):
        self.live = True
        self.build(extra={"chat_clear": {"live": True, "enabled": False}})
        self.hook()
        self.say("9 is good to go")
        self.hook()
        self.assertEqual((self.jev.calls, self.writes, self.events("chat_clear.offers")), ([], [], []))
        self.build(live=False)
        self.hook()
        self.say("9 is good to go")
        self.engine.light = True
        self.hook()
        self.assertEqual((len(self.jev.calls), self.writes), (1, []), "#977: v2_light keeps the chat clear's one read, in shadow: judged once, nothing written")
        self.engine.light = False
        self.hook()
        self.assertEqual(len(self.jev.calls), 1, "judged once: it is not read and judged again when the light mode ends")
        for bad in ({"enabled": "no"}, {"enabled": 0, "live": False}):
            with self.assertRaises(sb.ConfigError, msg=bad):
                sb.validate_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "chat_clear": bad})

    # ---- #977 defect: live=true AND v2_light=true is SHADOW, on every route that could write

    def light_live(self):
        self.live = True
        self.build(live=True, extra={"v2_light": True})
        self.assertTrue(self.engine.light)
        self.assertEqual(sb.chat_clear_live_now(self.engine), (False, "v2_light"))

    def assert_all_shadow(self):
        self.assertEqual(self.writes, [], "no label, no comment")
        self.assertEqual(self.cos_texts(), [], "nothing sent")
        self.assertEqual(self.events("gate.hold_cleared"), [])
        self.assertEqual(self.events("chat_clear.failed"), [])
        verdicts = self.events("chat_clear.verdict")
        self.assertTrue(verdicts)
        self.assertTrue(all(v["detail"]["live"] is False and "v2_light" in (v["detail"]["shadow"] or "") for v in verdicts), verdicts)
        self.assertIn("v2_light", self.events("chat_clear.mode")[-1]["detail"]["why"])

    def test_light_live_route_clear_core_comment_and_confirmation_write_nothing(self):
        self.light_live()
        self.shown_then_say("9 is good to go")
        self.assertEqual(self.events("chat_clear.verdict")[-1]["detail"]["action"], "clear", "the judge would clear: only the switch stops it")
        self.assert_all_shadow()

    def test_light_live_route_the_question_to_the_chief_of_staff_and_the_shown_offer_write_nothing(self):
        self.light_live()
        self.hook()
        offers = sb.load_module("chat_clear").read_offers(self.world.state)
        self.say("9 is good to go")
        self.hook(self.decisions(head=self.H2))   # the head moved: the live answer would be a question
        self.assertEqual(self.events("chat_clear.verdict")[-1]["detail"]["action"], "ask")
        self.assert_all_shadow()
        self.assertEqual(sb.load_module("chat_clear").read_offers(self.world.state)[self.PR]["head"], offers[self.PR]["head"], "nothing was shown to him: the offer's shown head is kept")

    def test_light_live_every_route_that_can_write_is_behind_the_one_live_decision(self):
        import ast
        tree = ast.parse(switchboard_source())
        fns = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
        derived = set()
        for name in ("_chat_clear_act", "chat_clear_apply"):
            for c in ast.walk(fns[name]):
                if isinstance(c, ast.Call) and any(isinstance(x, ast.Name) and x.id in ("engine", "runner") for x in ast.walk(c)):   # every call that is handed the engine or the gh runner: a route to the world
                    derived.add(ast.unparse(c.func))
        cases = {"chat_clear_apply": "test_light_live_route_clear_core_comment_and_confirmation_write_nothing", "impact_clear_core": "test_light_live_route_clear_core_comment_and_confirmation_write_nothing",
                 "comment_as": "test_light_live_route_clear_core_comment_and_confirmation_write_nothing", "engine.send": "test_light_live_route_the_question_to_the_chief_of_staff_and_the_shown_offer_write_nothing",
                 "cc.show": "test_light_live_route_the_question_to_the_chief_of_staff_and_the_shown_offer_write_nothing",
                 "engine.audit.append": "assert_all_shadow (the audit is the shadow's own record)", "read_pr_json": "a read: only reached after the live check", "label_names": "a read of the config", "getattr": "a read of the runner"}
        self.assertEqual(derived, set(cases), "a new call that reaches the world has no case: write its test and add its row here")
        for case in cases.values():
            if case.startswith("test_"):
                self.assertTrue(hasattr(type(self), case), case)

    # ---- #977: the one allowed session read under v2_light

    FIXTURE = Path(__file__).resolve().parent.parent / "scenarios" / "chat-clear" / "owner-prompt-records.json"

    def light(self, **extra):
        self.build(extra=dict({"v2_light": True}, **extra))
        self.assertTrue(self.engine.light)

    def run_pass_only(self, decisions=None):
        """Only the chat clear's own pass (the discovery is done): returns the calls it made."""
        self.engine.discover(self.world.clock.now())
        sb.decisions_from_notices(self.engine, self.world.clock.now())
        mark = len(self.world.v2.calls)
        sb.chat_clear_pass(self.engine, self.decisions() if decisions is None else decisions, self.world.clock.now())
        return [c for c in self.world.v2.calls[mark:] if len(c) > 2 and c[1] == "api"]

    def test_s1_under_v2_light_the_pass_reads_the_chief_of_staffs_session_once_and_judges_both_new_messages(self):
        self.light()
        self.hook()                                  # the offer is recorded
        self.say("9 is good to go")
        self.say("9 is fine, go ahead")
        calls = self.run_pass_only()
        reads = [c for c in calls if c[2] == "session.message.list"]
        self.assertEqual(len(reads), 1, calls)
        self.assertIn("sessionID=" + self.world.sessions["cos"], reads[0])
        self.assertEqual(len(self.events("chat_clear.verdict")), 2)
        read = self.events("chat_clear.read")[-1]   # one line per change: the empty page first, then the two
        self.assertEqual((read["detail"]["records"], read["detail"]["light"]), (2, True), "the cost line the body promises: records and bytes")
        self.assertGreater(read["detail"]["bytes"], 0)

    def test_s2_under_v2_light_no_other_session_and_no_inbox_compaction_or_list_call_is_made(self):
        self.light()
        self.hook()
        self.say("9 is good to go")
        self.world.v2.start_turn(self.world.sessions["coder"], "a prompt in another session", fleet=False)
        calls = self.run_pass_only()
        other = [c for c in calls if c[2] != "session.message.list" or "sessionID=" + self.world.sessions["cos"] not in c]
        self.assertEqual(other, [], "nothing but the one read of the Chief of Staff's session: %s" % other)
        (read,) = calls
        self.assertIn("type=user", read)
        self.assertIn("limit=%d" % sb.CHAT_CLEAR_LIGHT_LIMIT, read)

    def test_s3_only_the_unseen_messages_are_judged_and_without_an_offer_nothing_is_read(self):
        self.light()
        self.say("9 is good to go")
        self.assertEqual(self.run_pass_only(decisions=[]), [], "no offer: no read of his messages")
        self.hook()
        self.say("9 is fine")
        self.hook()
        self.assertEqual(len(self.events("chat_clear.verdict")), 2)
        before = len(self.events("chat_clear.verdict"))
        self.hook()
        self.assertEqual(len(self.events("chat_clear.verdict")), before, "a message already seen is not judged again")

    def test_s4_a_page_over_the_bound_is_read_for_nothing_and_the_audit_says_why(self):
        self.light()
        self.hook()
        self.say("9 is good to go")
        with mock.patch.object(sb, "CHAT_CLEAR_LIGHT_BYTES", 100):
            self.hook()
        self.assertEqual(self.events("chat_clear.verdict"), [])
        (refused,) = self.events("chat_clear.read_refused")
        self.assertIn("over the bound of 100", refused["detail"]["why"])
        self.assertEqual(self.cc_seen(), {}, "nothing was marked seen: the message waits")
        self.hook()
        self.assertEqual(len(self.events("chat_clear.verdict")), 1, "within the bound again: judged")

    def cc_seen(self):
        return sb.load_module("chat_clear").read_seen(self.world.state)

    def test_s4b_a_failed_read_is_audited_and_judges_nothing(self):
        self.light()
        self.hook()
        self.say("9 is good to go")
        with mock.patch.object(self.engine.v2, "message_list", side_effect=sb.V2Error("timeout", None, "slow")):
            self.hook()
            self.hook()   # the same fault again: said once, not once per pass
        self.assertEqual((self.events("chat_clear.verdict"), len(self.events("chat_clear.read_refused"))), ([], 1))
        self.assertIn("the read failed", self.events("chat_clear.read_refused")[0]["detail"]["why"])

        self.assertEqual(self.cc_seen(), {})

    def test_s4c_a_reply_that_is_not_a_list_judges_nothing_and_marks_nothing_seen(self):
        self.light()
        self.hook()
        self.say("9 is good to go")
        with mock.patch.object(self.engine.v2, "message_list", return_value=None):
            self.hook()
        self.assertEqual(self.events("chat_clear.verdict"), [])
        self.assertEqual(self.cc_seen(), {})

    def fixture(self):
        return json.loads(self.FIXTURE.read_text())

    def test_s6_the_real_record_shape_is_still_read_as_the_persons_and_the_fleets_are_not(self):
        data, cc = self.fixture(), sb.load_module("chat_clear")
        self.assertEqual(len(data["person"]), 3)
        for record in data["person"]:
            self.assertEqual(cc.persons_text(record), record["text"], "the extraction no longer matches the recorded shape")
        for record in data["fleet"]:
            self.assertIsNone(cc.persons_text(record))
        self.assertEqual(sorted(data["person"][0]), ["agents", "files", "id", "text", "time", "type"], "the recorded key set")

    def test_s6b_the_recorded_shape_goes_through_the_real_pass_and_is_judged(self):
        self.light()
        self.hook()
        now_ms = self.world.clock.ms(self.world.clock.now())
        for n, record in enumerate(self.fixture()["person"] + self.fixture()["fleet"]):
            record = dict(record, time={"created": now_ms - 1000 * (10 - n)}, sessionID=self.world.sessions["cos"])
            self.world.v2.sessions[self.world.sessions["cos"]]["messages"].append(record)
        kept = sb.chat_clear_prompts(self.engine, self.world.sessions["cos"], self.world.clock.now())
        self.assertEqual(sorted(m["id"] for m in kept), ["msg_fixture01", "msg_fixture02", "msg_fixture03"], "the fleet's own records are dropped at the read itself")
        self.hook()
        ids = sorted(e["detail"]["message_id"] for e in self.events("chat_clear.verdict"))
        self.assertEqual(ids, ["msg_fixture01", "msg_fixture02", "msg_fixture03"], "the three person records, never the two the fleet wrote")

    def test_s7_the_fixture_holds_no_message_text_but_the_filler(self):
        data = self.fixture()
        for record in data["person"] + data["fleet"]:
            body = record["text"].replace("[switchboard] ", "")
            self.assertEqual(body.replace(data["filler"], "").strip(), "", record["id"])

    def test_s8_shadow_with_v2_light_on_a_clear_verdict_is_audited_and_nothing_is_cleared(self):
        self.light()
        self.hook()
        self.say("9 is good to go")
        self.hook()
        (verdict,) = self.events("chat_clear.verdict")
        self.assertEqual((verdict["detail"]["live"], verdict["detail"]["would_clear"], verdict["detail"]["action"]), (False, True, "clear"))
        self.assertEqual((self.writes, self.events("gate.hold_cleared"), self.cos_texts()), ([], [], []))

    def test_s9_the_switches_are_the_owners_and_a_pass_changes_neither(self):
        self.assertIs(sb.DEFAULTS["v2_light"], False)
        self.assertEqual(sb.chat_clear_config({}), {"enabled": True, "live": False})
        self.light()
        config = json.dumps(self.engine.config, sort_keys=True, default=str)
        self.hook()
        self.say("9 is good to go")
        self.hook()
        self.assertTrue(self.engine.light)
        self.assertEqual(json.dumps(self.engine.config, sort_keys=True, default=str), config)
        self.assertFalse(sb.chat_clear_live_now(self.engine)[0])

    def test_u3_the_fake_session_source_is_no_more_generous_than_the_real_one(self):
        self.light()
        cos, coder = self.world.sessions["cos"], self.world.sessions["coder"]
        for n in range(15):
            self.say("message %d" % n)
        self.world.v2.start_turn(coder, "elsewhere", fleet=False)
        page = self.engine.v2.message_list(cos, limit=10, type="user")
        self.assertEqual(len(page), 10, "it honours limit")
        self.assertTrue(all(m["type"] == "user" for m in page), "it honours type")
        self.assertEqual([m["text"] for m in page][:2], ["message 14", "message 13"], "newest first")
        self.assertTrue(all(m["sessionID"] == cos for m in page), "it returns nothing of another session")

    def test_the_seen_file_is_private_bounded_and_empty_when_damaged(self):
        cc = sb.load_module("chat_clear")
        state = self.world.state
        path = Path(state) / cc.SEEN_FILE
        self.assertEqual(cc.read_seen(state), {})
        cc.mark_seen(state, "m1", 100)
        self.assertEqual(oct(path.stat().st_mode & 0o777), "0o600")
        self.assertEqual(cc.read_seen(state), {"m1": 100})
        for body in ("{not json", json.dumps([1]), json.dumps({"seen": 5}), " " * (cc.SEEN_MAX_BYTES + 1)):
            path.write_text(body)
            self.assertEqual(cc.read_seen(state), {}, body[:12])
        path.write_text(json.dumps({"seen": {"ok": 5, "bool": True, "str": "x", "": 1, "x" * 300: 2, "neg": None}}))
        self.assertEqual(cc.read_seen(state), {"ok": 5}, "a bad entry is dropped on its own")
        for n in range(cc.SEEN_MAX + 20):
            cc.mark_seen(state, "id%d" % n, 1000 + n)
        kept = cc.read_seen(state)
        self.assertEqual(len(kept), cc.SEEN_MAX)
        self.assertIn("id%d" % (cc.SEEN_MAX + 19), kept)
        self.assertNotIn("id0", kept, "the oldest go first")
        self.assertEqual(sorted(p.name for p in Path(state).iterdir() if p.name.startswith(cc.SEEN_FILE + ".")), [], "no temporary file is left")

    def test_u1_the_existing_clear_without_the_new_arguments_is_what_it_was(self):
        self.build(live=True)
        lines = sb.impact_clear_core(self.engine, self.route, self.REPO, 9, "the owner", "a false hold: the file is a fixture")
        self.assertEqual(self.label_deletes(), sorted([self.names["hold-impact"], self.names["merge-captain"]]), "#742: no state says the switchboard added merge-captain, but the author's own hold comes off with the clear")
        self.assertIn("cleared the impact hold of acme/app#9", lines[0])
        (cleared,) = self.events("gate.hold_cleared")
        self.assertNotIn("via", cleared["detail"])


class TestOneCharter(CharterRig, Base):
    """#969: an orchestrator's charter is the registry row's `charter`, the one record; the lane lookup reads it and the live session's metadata (written once at launch) is never a second owner. Every test
    drives the REAL lookups (`_lane_of_issue`, `lanes.charter_orchestrators`) over the REAL registry module and the real discovery of the fake service."""

    # the shapes of a lookup: how the registry and the session metadata name charter 1, and what the lookup says. One table, driven row by row.
    def shape_session_issue_only(self):
        self.orchestrator("orch-a", charter=1)
        self.orchestrator("orch-b", charter=2, issue=1, registry=None)   # the real case: its metadata `issue` is orch-a's charter; its registry row has no charter

    def shape_session_charter_only(self):
        self.orchestrator("orch-a", charter=1)
        self.orchestrator("orch-b", charter=1, registry=None)   # its metadata charter says 1 too; the registry row has none

    def shape_registry_two(self):
        self.orchestrator("orch-a", charter=1)
        self.orchestrator("orch-b", charter=1)

    def shape_no_orchestrator(self):
        self.orchestrator("orch-a", charter=2)

    def shape_metadata_only_no_registry_owner(self):
        self.orchestrator("orch-a", charter=1, registry=None)   # the session says 1, the registry gives it to nobody: the lookup is no more generous than the registry

    def shape_one(self):
        self.orchestrator("orch-a", charter=1)
        self.orchestrator("orch-b", charter=2)

    SHAPES = {   # shape name -> expected lookup result (a one-owner result, a many result with both names, or None)
        "session_issue_only": ("one", "orch-a"),
        "session_charter_only": ("one", "orch-a"),
        "registry_two": ("many", ["orch-a", "orch-b"], 1),
        "no_orchestrator": None,
        "metadata_only_no_registry_owner": None,
        "one": ("one", "orch-a"),
    }

    def test_every_shape_of_the_lookup_says_what_the_registry_says(self):
        for name, expected in self.SHAPES.items():
            with self.subTest(shape=name):
                self.setUp()
                getattr(self, "shape_" + name)()
                found = self.lane()
                self.assertEqual(found, expected)

    def test_the_shapes_table_has_every_shape_method(self):
        methods = {n[len("shape_"):] for n in dir(self) if n.startswith("shape_")}
        self.assertEqual(methods, set(self.SHAPES))

    def test_an_unreadable_registry_gives_no_lane(self):
        self.shape_one()
        (Path(self.world.state) / "registry.json").write_text("{not json")
        self.assertIsNone(self.lane())

    def test_the_metadata_of_a_session_is_not_read_for_a_lane_even_when_the_registry_has_no_row(self):
        self.world.add_agent("orch-a", fleet={"role": "orchestrator", "charter": 1, "repo": self.REPO})
        (Path(self.world.state) / "registry.json").unlink()   # no row at all: the metadata must not stand in for it
        self.assertIsNone(self.lane())

    def test_charter_orchestrators_of_move_reads_the_registry_too(self):
        lanes = sb.load_module("lanes")
        namespace = types.SimpleNamespace(engine=self.engine, **{n: getattr(sb, n) for n in lanes.NEEDS})
        for name, expected in (("session_issue_only", ["orch-a"]), ("session_charter_only", ["orch-a"]), ("registry_two", []), ("no_orchestrator", []), ("one", ["orch-a"])):
            with self.subTest(shape=name):
                self.setUp()
                getattr(self, "shape_" + name)()
                namespace.engine = self.engine
                discovery = self.engine.discover(self.world.clock.now())
                self.assertEqual(lanes.charter_orchestrators(namespace, discovery, self.REPO, 1), expected)

    # -- the pass: the registry keeps its charter, a first-seen agent takes the launch value, a disagreement is said once

    def health(self):
        self.engine.discover(self.world.clock.now())
        sb.pane_health_pass(self.engine, self.world.clock.now())

    def test_the_pass_keeps_a_corrected_charter_fills_a_first_seen_agent_and_says_a_disagreement_once(self):
        self.orchestrator("orch-b", charter=1)           # first seen: the launch value is the row's
        self.assertEqual(self.row("orch-b")["charter"], 1)
        self.set_registry("orch-b", 7)                   # corrected through the command
        for _ in range(3):
            self.health()
        self.assertEqual(self.row("orch-b")["charter"], 7, "the pass must not copy the session's metadata over the registry")
        said = [e for e in self.world.audit() if e["event"] == "charter.disagree"]
        self.assertEqual(len(said), 1)
        self.assertEqual((said[0]["subject"], said[0]["detail"]["session_charter"]), ("orch-b", 1))
        self.world.add_agent("orch-new", fleet={"role": "orchestrator", "charter": 9, "repo": self.REPO})
        (Path(self.world.state) / "registry.json").write_text(json.dumps({"version": 1, "agents": {}, "retired": {}}))
        self.health()
        self.assertEqual(self.row("orch-new")["charter"], 9, "a first-seen agent takes its launch value")

    def test_a_disagreement_is_said_once_per_agent_and_value_by_the_helper_itself(self):
        notes = []
        engine = types.SimpleNamespace(state_dir=self.world.state, _note=lambda event, subject, detail: notes.append((event, subject, detail["session_charter"])))
        for value in (4, 4, 4, 5, 5, 4):
            sb.charter_disagreement_once(engine, "orch-b", value)
        self.assertEqual(notes, [("charter.disagree", "orch-b", 4), ("charter.disagree", "orch-b", 5)])

    def test_adoption_and_the_plan_wake_route_name_the_registrys_owner_and_not_the_session_metadata(self):
        self.shape_session_charter_only()     # orch-a owns charter 1 in the registry; orch-b's session metadata says 1 too
        self.world.add_agent("worker", fleet={"role": "coder", "charter": 1, "repo": self.REPO, "issue": 40})
        discovery = self.engine.discover(self.world.clock.now())
        heir, why = sb.adoption_heir(self.engine, discovery, {}, discovery.agents["worker"])
        self.assertEqual((heir, why), ("orch-a", "the charter's orchestrator"))
        items = {5: {"parent": 4}, 4: {"parent": 1}}
        ctx = {"charters": {1}, "asks": {4}}
        route = sb.plan_wake_route(5, items, ctx, discovery, ["cos"], sb.registry_owners(self.engine))
        self.assertEqual(route, (["orch-a"], "work item"))
        self.assertEqual(sb.plan_wake_route(5, items, ctx, discovery, ["cos"]), ([], "work item"), "no registry owners given: nobody is guessed from the metadata")

    def test_the_asks_of_the_chief_of_staff_and_of_an_orchestrator_follow_the_registrys_corrected_charter(self):
        self.orchestrator("orch-b", charter=1)            # launched with charter 1 ...
        self.set_registry("orch-b", 7)                    # ... and corrected through the command
        self.engine.intents = types.SimpleNamespace(open_asks=lambda charter, repo=None: ["ask-under-%s" % charter], repo=self.REPO, header=lambda *a, **k: None)
        now = self.world.clock.now()
        cos = sb.asks_of_caller(self.engine, {"name": "cos", "role": "chief-of-staff", "repo": self.REPO}, now)
        self.assertEqual(cos, [("orch-b", "ask-under-7")])
        orch = sb.asks_of_caller(self.engine, {"name": "orch-b", "role": "orchestrator", "charter": 1, "repo": self.REPO}, now)
        self.assertEqual(orch, [("orch-b", "ask-under-7")])
        self.set_registry("orch-b", None)
        self.assertEqual(sb.asks_of_caller(self.engine, {"name": "cos", "role": "chief-of-staff", "repo": self.REPO}, now), [], "no registry charter: no asks, never the launch value")

    def test_the_load_figures_and_the_tester_gate_follow_a_registry_row_and_use_the_launch_value_only_without_one(self):
        self.orchestrator("orch-b", charter=1)
        self.set_registry("orch-b", 7)
        fleet = {"role": "orchestrator", "charter": 1, "repo": self.REPO}
        self.assertEqual(sb.charter_or_first_seen(self.engine, "orch-b", fleet), 7)               # the row wins over the stale launch value
        self.set_registry("orch-b", None)
        self.assertIsNone(sb.charter_or_first_seen(self.engine, "orch-b", fleet))                  # a row with no charter is an answer
        self.assertEqual(sb.charter_or_first_seen(self.engine, "not-yet-seen", fleet), 1)          # no row yet: the launch value (the pass fills it at first sight)
        self.assertIsNone(sb.charter_or_first_seen(self.engine, "not-yet-seen", {"role": "orchestrator", "charter": True}))

    def test_the_load_tick_asks_the_registrys_charter_not_the_launch_value(self):
        self.orchestrator("orch-b", charter=1)
        self.set_registry("orch-b", 7)
        asked = []
        seen = types.SimpleNamespace(name="orch-b", fleet={"role": "orchestrator", "charter": 1, "repo": self.REPO}, status="idle")
        intents = types.SimpleNamespace(repo=self.REPO, _api=lambda path, repo: ([{"name": "me:orchestrator"}] if "/labels" in path else []), open_asks=lambda charter, repo: asked.append(charter) or [])
        state = self.world.state / "load-state"
        state.mkdir(exist_ok=True, mode=0o700)
        engine = types.SimpleNamespace(state_dir=str(self.world.state), now=lambda: 1_792_000_000, audit=None, actor="daemon", intents=intents, config={"load_alert": sb.load_fleet_health().validate({"enabled": True}, "x")})
        sb.load_tick(engine, types.SimpleNamespace(agents={"orch-b": seen}))
        self.assertEqual(asked, [7], "the registry's corrected charter, never the stale launch value 1")

    def test_the_notice_router_and_the_triage_context_never_take_an_orchestrators_issue_for_a_charter(self):
        """The recorded shape: aaa-orch was launched with ANOTHER charter's number as its issue (charter 2, issue 1); zzz-orch holds charter 1 in the registry. Charter 1's owner is zzz-orch."""
        self.orchestrator("aaa-orch", charter=2, issue=1)
        self.orchestrator("zzz-orch", charter=1)
        agents = self.engine.discover(self.world.clock.now()).agents
        view = sb.registry_charter_view(self.engine)
        self.assertEqual(sb.pick_owner({n: a for n, a in agents.items() if n.endswith("-orch")}, [1], self.REPO, view=view), "zzz-orch")
        self.assertEqual(sb.pick_owner({n: a for n, a in agents.items() if n.endswith("-orch")}, [2], self.REPO, view=view), "aaa-orch")
        self.set_registry("aaa-orch", 9)    # corrected: the launch charter 2 is no longer owned
        view = sb.registry_charter_view(self.engine)
        self.assertIsNone(sb.pick_owner({n: a for n, a in agents.items() if n.endswith("-orch")}, [2], self.REPO, view=view))
        ctx = sb.triage_context(self.engine, self.REPO, {}, types.SimpleNamespace(agents={n: a for n, a in agents.items() if n.endswith("-orch")}))
        self.assertEqual((ctx["charters"], ctx["owned"]), ({1, 9}, {1, 9}), "the metadata issue 1 of aaa-orch and its launch charter 2 are not owned")
        coder = types.SimpleNamespace(name="worker", fleet={"role": "coder", "issue": 40, "repo": self.REPO}, status="idle")
        self.assertEqual(sb.owned_numbers("worker", coder.fleet, view), {40}, "a coder owns its own issue")

    RETIRED_FALLBACK_READERS = {"adoption_heir": "an orphan of a RETIRED boss finds the charter in the boss's retirement record"}   # one row per reader that falls back to registry_retired_owners

    def test_the_readers_that_fall_back_to_a_retired_orchestrators_record_are_derived_from_the_code_and_each_has_its_row(self):
        callers = set()
        for node in ast.walk(ast.parse(switchboard_source())):
            if isinstance(node, ast.FunctionDef) and node.name != "registry_retired_owners":
                if any(isinstance(s, ast.Call) and isinstance(s.func, ast.Name) and s.func.id == "registry_retired_owners" for s in ast.walk(node)):
                    callers.add(node.name)
        self.assertEqual(callers, set(self.RETIRED_FALLBACK_READERS), "a reader that reads a retired orchestrator's kept charter needs a row and a test here")

    def test_adoption_heir_finds_the_live_orchestrator_of_the_charter_a_retired_boss_kept(self):
        self.orchestrator("orch-old", charter=1)
        self.orchestrator("orch-new", charter=1)
        self.world.add_agent("worker", fleet={"role": "coder", "reports_to": "orch-old", "repo": self.REPO})   # no charter of its own: its boss's
        self.assertEqual(self.registry.retire(self.world.state, "orch-old", "test", "retired", session=self.world.sessions["orch-old"], now=self.world.clock.now())["problem"], None)
        discovery = self.engine.discover(self.world.clock.now())
        retired = self.registry.read(self.world.state)["retired"]
        heir, why = sb.adoption_heir(self.engine, discovery, retired, discovery.agents["worker"])
        self.assertEqual((heir, why), ("orch-new", "the charter's orchestrator"))
        self.assertEqual(sb.registry_retired_owners(self.engine), {"orch-old": 1})

    def test_a_workers_charter_through_its_boss_is_the_registrys(self):
        self.orchestrator("orch-b", charter=1)
        self.set_registry("orch-b", 7)
        self.world.add_agent("worker", fleet={"role": "coder", "reports_to": "orch-b", "repo": self.REPO})
        discovery = self.engine.discover(self.world.clock.now())
        owners = sb.registry_owners(self.engine)
        self.assertEqual(sb.worker_charter(discovery, discovery.agents["worker"], owners)[0], 7)
        self.assertIsNone(sb.worker_charter(discovery, discovery.agents["worker"])[0], "without the registry's owners a boss's launch value is never read")

    def test_registry_charter_is_pure_and_total(self):
        cases = (({}, "a", 3, (3, None)), ({"a": {"charter": 5}}, "a", 3, (5, 3)), ({"a": {"charter": 5}}, "a", 5, (5, None)), ({"a": {"charter": None}}, "a", 3, (None, 3)),
                 ({"a": {"charter": 5}}, "a", None, (5, None)), ({"a": {"charter": 5}}, "a", True, (5, None)), ({}, "a", "3", (None, None)))
        for registered, name, session, expected in cases:
            with self.subTest(registered=registered, session=session):
                self.assertEqual(sb.registry_charter(registered, name, session), expected)

    # -- the command

    def test_charter_set_is_audited_refused_for_an_agent_and_for_a_bad_value(self):
        self.orchestrator("orch-b", charter=1)
        self.world.add_agent("worker", fleet={"role": "coder", "reports_to": "orch-b", "repo": self.REPO})
        before = self.row("orch-b")
        code, out, err = self.run_as("worker", "charter", "set", "orch-b", "9")
        self.assertEqual(code, 1, err)
        self.assertEqual(self.row("orch-b"), before)
        code, out, err = self.run_as("cos", "charter", "set", "orch-b", "nine")
        self.assertEqual(code, 2, err)
        self.assertEqual(self.row("orch-b"), before)
        code, out, err = self.run_as("cos", "charter", "set", "worker", "9")
        self.assertEqual(code, 2, err)
        code, out, err = self.run_as("cos", "charter", "set", "orch-b", "9", "--replace")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.row("orch-b")["charter"], 9)
        done = [e for e in self.world.audit() if e["event"] == "charter.set"]
        self.assertEqual([(e["detail"]["old"], e["detail"]["new"]) for e in done], [(1, 9)])
        registry_audit = [json.loads(l) for l in (Path(self.world.state) / "registry-audit.jsonl").read_text().splitlines() if '"charter"' in l]
        self.assertEqual([(e["old"], e["new"]) for e in registry_audit if e.get("event") == "charter"], [(1, 9)])
        code, out, err = self.run_as("cos", "charter", "set", "orch-b", "none", "--replace")
        self.assertEqual((code, self.row("orch-b")["charter"]), (0, None))
        self.assertEqual(len([e for e in self.world.audit() if e["event"] == "charter.refused"]), 3)

    # -- the sweep and the report

    def test_a_charter_two_orchestrators_record_is_a_sweep_finding_naming_both_and_the_report_prints_it(self):
        self.shape_registry_two()
        state = types.SimpleNamespace(repos={}, sources={}, unattributed=0)
        found = sb.sweep_findings(self.engine, state, [], self.REPO, self.world.clock.now(), dict(sb.SWEEP_DEFAULTS), None)
        self.assertIn(("S10", "%s#1" % self.REPO), found)
        self.assertEqual(state.sources[("S10", "%s#1" % self.REPO)]["match"], "recorded by orch-a, orch-b")
        code, out, err = self.run_as(None, "agents", "charters")
        self.assertEqual(code, 0, err)
        self.assertIn("charter #1 of %s is recorded by 2 orchestrators in the registry: orch-a, orch-b" % self.REPO, out)
        self.setUp()
        self.shape_one()
        state = types.SimpleNamespace(repos={}, sources={}, unattributed=0)
        self.assertEqual([f for f in sb.sweep_findings(self.engine, state, [], self.REPO, self.world.clock.now(), dict(sb.SWEEP_DEFAULTS), None) if f[0] == "S10"], [])

    def test_the_report_shows_the_record_that_names_the_charter_for_the_orchestrator_that_does_not_own_it(self):
        self.shape_session_issue_only()
        code, out, err = self.run_as(None, "agents", "charters", "--json")
        self.assertEqual(code, 0, err)
        rows = {r["name"]: r for r in json.loads(out)["orchestrators"]}
        self.assertEqual((rows["orch-b"]["registry_charter"], rows["orch-b"]["meta_charter"], rows["orch-b"]["meta_issue"]), (None, 2, 1))
        self.assertEqual(rows["orch-b"]["metadata_names_other_charter"], [{"charter": 1, "field": "issue", "owner": "orch-a"}])
        self.assertEqual(rows["orch-a"]["metadata_names_other_charter"], [])

    def test_the_registry_writer_refuses_what_it_should(self):
        self.shape_one()
        self.assertIsNotNone(self.registry.set_charter(self.world.state, "ghost", 1, "t")["problem"])
        self.assertIsNotNone(self.registry.set_charter(self.world.state, "orch-a", True, "t")["problem"])
        self.assertIsNotNone(self.registry.set_charter(self.world.state, "orch-a", -2, "t")["problem"])
        self.assertEqual(self.registry.set_charter(self.world.state, "orch-a", 1, "t"), {"changed": False, "problem": None})

    @staticmethod
    def functions_reading_charter():
        """{(file, function): (the function's AST node, whether it enumerates the agents)} for every function that reads a fleet's `charter`, DERIVED from the code."""
        found = {}
        for rel in ["bin/fleet-switchboard", "bin/impact_hold.py", "bin/lanes.py", "bin/fleet_health.py", "bin/registry.py", "bin/reassign.py"] + ["bin/" + str(f.relative_to(BIN)) for f in SWITCHBOARD_SOURCE_FILES if f != SWITCHBOARD]:
            tree = ast.parse((REPO / rel).read_text())
            for node in ast.walk(tree):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                reads, enumerates = False, False
                for sub in ast.walk(node):
                    key = None
                    if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and sub.func.attr == "get" and sub.args and isinstance(sub.args[0], ast.Constant):
                        key = sub.args[0].value
                    elif isinstance(sub, ast.Subscript) and isinstance(sub.slice, ast.Constant):
                        key = sub.slice.value
                    reads = reads or key == "charter"
                    if isinstance(sub, (ast.For, ast.comprehension)) and isinstance(sub.iter, ast.Tuple) and any(isinstance(e, ast.Constant) and e.value in ("charter",) for e in sub.iter.elts):
                        reads = True   # a loop over a tuple of field names that holds "charter" (the key is read as the loop variable)
                    if isinstance(sub, (ast.For, ast.comprehension)) and "agents" in ast.unparse(sub.iter) and re.search(r"\.agents\b|agents\.values|discover\(|\.items\(\)|\.values\(\)", ast.unparse(sub.iter)):
                        enumerates = True
                if reads:
                    found[(rel, node.name)] = (node, enumerates)
        return found

    def test_every_reader_of_an_agents_charter_is_in_the_table_and_its_claim_is_checked_against_the_code(self):
        """The readers of a fleet's `charter` are DERIVED from the code and each must be classified; the classification is CHECKED, not trusted: an `own` reader may not enumerate other agents, a `registry` reader
        must read the registry, a `set` reader is the only kind that may enumerate without naming an owner (listed by name)."""
        found = self.functions_reading_charter()
        self.assertEqual(sorted(set(found) - set(self.READERS)), [], "classify each new reader of a charter in READERS")
        for key in sorted(set(self.READERS) - set(found)):   # a `registry` row names a function that now reads the registry instead of the key: it must really do so
            self.assertEqual(self.READERS[key].split(":", 1)[0], "registry", key)
        for key, (node, enumerates) in found.items():
            kind = self.READERS[key].split(":", 1)[0]
            self.assertIn(kind, ("registry", "writer", "display", "own", "set"), key)
            source = ast.unparse(node)
            if kind == "own":
                self.assertFalse(enumerates, "%s is classified `own` but enumerates the agents" % (key,))
            if kind == "registry":
                self.assertTrue("registry" in source or "owners" in source or "orchestrator_charters" in source, "%s is classified `registry` but never reads the registry" % (key,))
        self.assertEqual(sorted(k for k, (n, e) in found.items() if e and self.READERS[k].startswith("set:")), [("bin/switchboard/handoff.py", "seam_applies")])

    READERS = {   # (file, function) -> "kind: reason". registry: decides who owns a charter and reads the registry's charter (#969); writer / display: writes or shows the registry row; own: reads ONE agent's own launch context and enumerates no other agent
        # (CHECKED against the code below); set: asks only whether a number is a charter, never counts or names an owner
        ("bin/switchboard/work_moves.py", "guard"): "registry: the charter set guard, on the registry lock's own read",
        ("bin/switchboard/reminders.py", "retired_orphans"): "registry: a retired record that carries a charter is never pruned as a worker orphan",
        ("bin/impact_hold.py", "_lane_of_issue"): "registry: the lane lookup", ("bin/lanes.py", "charter_orchestrators"): "registry: move's lookup",
        ("bin/fleet-switchboard", "adoption_heir"): "registry: the heir of an orphan", ("bin/switchboard/plan_notice.py", "plan_wake_route"): "registry: the orchestrator a plan wakes",
        ("bin/fleet-switchboard", "asks_of_caller"): "registry: the asks an agent is accountable for", ("bin/fleet-switchboard", "register_item_tester"): "registry: the launching orchestrator's charter gates a registration",
        ("bin/switchboard/heavy_budget.py", "load_tick"): "registry: an orchestrator's charter in the load figures", ("bin/fleet-switchboard", "worker_charter"): "registry: a worker's boss's charter (the worker's own is its launch context)",
        ("bin/fleet-switchboard", "charter_or_first_seen"): "registry: the row's charter, else the launch value of an agent with no row yet",
        ("bin/fleet-switchboard", "registry_retired_owners"): "registry: the charter a retired orchestrator's record kept",
        ("bin/registry.py", "orchestrator_charters"): "registry: the one reading", ("bin/registry.py", "duplicate_charters"): "registry: duplicates", ("bin/registry.py", "set_charter"): "writer: the audited setter",
        ("bin/registry.py", "change"): "writer: the registry's own writer", ("bin/fleet-switchboard", "registry_charter"): "writer: the pass's rule over the registry row",
        ("bin/fleet-switchboard", "pane_health_pass"): "writer: writes the registry row through registry_charter", ("bin/switchboard/agents_verify.py", "charters_report"): "display: both records, read-only",
        ("bin/switchboard/agents_verify.py", "cmd_agents_charters"): "display: the report", ("bin/switchboard/work_moves.py", "cmd_charter"): "writer: the audited command",
        ("bin/fleet-switchboard", "record_launch_charter"): "writer: a launch writes the registry row (first sight; a relaunch under the name is a new launch)",
        ("bin/impact_hold.py", "clear_lane"): "display: carries the lookup's `charter` into the notice line", ("bin/impact_hold.py", "_notify_clear_body"): "display: words the notice line",
        ("bin/switchboard/handoff.py", "seam_applies"): "set: is this issue number known as a charter",
        ("bin/fleet-switchboard", "owned_numbers"): "registry: the numbers an agent owns (an orchestrator: its row's charter only; others: their own assignment)",
        ("bin/fleet-switchboard", "registry_charter_view"): "registry: every row's charter", ("bin/switchboard/triage.py", "triage_context"): "registry: charters via owned_numbers (an orchestrator's issue is never a charter)",
        ("bin/switchboard/cockpit.py", "cockpit_cards"): "registry: reads every row's charter to find the orchestrator a blocked lane waits on (read-only feed)",
        ("bin/switchboard/judge_request.py", "identify"): "own: copies the caller's own launch fields into its context",
        ("bin/fleet-switchboard", "resume_agent"): "own: one agent's own repo lookup", ("bin/fleet-switchboard", "charter_pane_update"): "own: one agent's own charter for its pane",
        ("bin/fleet-switchboard", "_fleet_repo"): "own: one agent's own repo", ("bin/switchboard/decisions_b.py", "read_order_notices"): "own: the order notices' own records",
        ("bin/switchboard/decisions_b.py", "order_groups"): "own: groups order notices", ("bin/switchboard/decisions_b.py", "decisions_from_order_notices"): "own: words order notices",
        ("bin/switchboard/judge_request.py", "resolve_policy_context"): "own: one agent's own launch context", ("bin/switchboard/caches.py", "_valid_context"): "own: a cached own context",
        ("bin/fleet-switchboard", "charter_orders"): "own: an agent's own charter's orders", ("bin/switchboard/judge_request.py", "charter_guard"): "own: an agent's own charters",
        ("bin/switchboard/judge_request.py", "ask_context_of"): "own: an agent's own ask context", ("bin/fleet-switchboard", "__call__"): "own: an orchestrator's own orders",
        ("bin/fleet_health.py", "figures"): "own: the health figures of one agent from the registry-derived info", ("bin/fleet_health.py", "_resolve_charters"): "own: the registry-derived info",
        ("bin/fleet_health.py", "_refresh_asks"): "own: the registry-derived info", ("bin/switchboard/import_v1.py", "_import_fleet"): "own: the launch/import writer of the session's metadata",
    }


class TestCharterSetRaceAndSanitising(CharterRig, Base):
    """#1143 (panel): the guard's checks and the write are ONE registry lock; the lane, issue and --replace arguments are validated and escaped in every sink."""

    HOSTILE = ("a\nfake.line", "x" * 300, "<b>&bold;`rm`</b>", "9\n9", "-1", "0", "12345678901234")

    def audit_lines(self):
        return [e for e in self.world.audit() if e["event"].startswith("charter.") and e["event"] != "charter.disagree"]

    def run_two(self, outside_the_lock=False):
        """Two callers set DIFFERENT orchestrators to the SAME issue, driven by events, never by sleeps. The hook sits in the registry's critical section (the guard): caller A, once inside it, signals and then waits
        until B has STARTED its call and (for a bounded wait that only the broken code needs to end early) until B's own check has run. B starts only after A is provably inside. With the one lock B's check cannot
        run until A has left, so A's wait ends by its bound and the outcome is the same on any machine; with the check outside the lock B's check runs at once. The parents are read before the lock (nothing slow in it)."""
        import threading
        self.orchestrator("orch-a", registry=None)
        self.orchestrator("orch-b", registry=None)
        os.environ["HERDR_PANE_ID"] = self.world.panes["cos"]   # set once, here, before any thread: the callers share one identity
        a_in, b_started, b_checked, codes = threading.Event(), threading.Event(), threading.Event(), {}
        real = self.registry.set_charter

        def spy_of(name, check):
            def spy(doc, row):
                verdict = check(doc, row)
                if name == "orch-a":
                    a_in.set()
                    b_started.wait(10)
                    b_checked.wait(1.0)
                else:
                    b_checked.set()
                return verdict
            return spy

        def hooked(state_dir, name, charter, by, now=None, check=None):
            if name == "orch-b":
                a_in.wait(10)       # B tries only once A is inside its critical section
                b_started.set()
            if outside_the_lock:    # the mutant: the check on an earlier read, then the write (the old order)
                doc = self.registry.read(state_dir)
                verdict = spy_of(name, check)(doc, doc["agents"][name])
                return {"changed": False, "problem": verdict[1], "why": verdict[0]} if verdict else real(state_dir, name, charter, by, now=now)
            return real(state_dir, name, charter, by, now=now, check=spy_of(name, check))

        def one(name):
            codes[name] = sb.main(["charter", "set", name, "3"], runner=self.world.route, now=self.world.clock.now, wait=lambda sock, seconds: False, socket_call=self.world.herdr.socket)

        with captured() as (out, err), mock.patch.object(self.registry, "set_charter", hooked):   # ONE capture in this thread: no thread swaps the process's stderr
            threads = [threading.Thread(target=one, args=(n,)) for n in ("orch-a", "orch-b")]
            [t.start() for t in threads]
            [t.join(30) for t in threads]
        held = [n for n in ("orch-a", "orch-b") if self.row(n)["charter"] == 3]
        return (codes, err.getvalue()), held

    def test_two_concurrent_sets_of_one_issue_cannot_both_pass(self):
        codes, held = self.run_two()
        self.assertEqual(len(held), 1, (codes, held))
        self.assertEqual(sorted(codes[0].values()), [0, 2])

    def test_mutant_checks_outside_the_lock_lets_both_pass(self):
        codes, held = self.run_two(outside_the_lock=True)
        self.assertEqual(len(held), 2, (codes, held))   # the race the single lock closes: this mutant makes test_two_concurrent_sets_of_one_issue_cannot_both_pass fail, every time

    def test_the_parents_are_read_before_the_lock_and_never_inside_it(self):
        self.orchestrator("orch-b", registry=None)
        seen = []
        real_parent = lambda reader, number, repo=None, **kw: (seen.append(("parent", number)), self.cmd_parents[number])[1]
        real = self.registry.set_charter

        def spy(state_dir, name, charter, by, now=None, check=None):
            def inner(doc, row):
                seen.append(("lock",))
                return check(doc, row)
            return real(state_dir, name, charter, by, now=now, check=inner)
        with mock.patch.object(sb.IntentReader, "parent", real_parent), mock.patch.object(self.registry, "set_charter", spy):
            code, out, err = self.run_as("cos", "charter", "set", "orch-b", "3")
        self.assertEqual(code, 0, err)
        self.assertEqual(seen, [("parent", 3), ("lock",)])   # (the label read is the rig's issue fake, not recorded here)   # the GitHub reads, then the registry's critical section; none inside it

    def test_hostile_values_are_refused_and_escaped_in_every_sink(self):
        self.orchestrator("orch-b", registry=None)
        before = (Path(self.world.state) / "registry.json").read_text()
        for bad in self.HOSTILE:
            for argv in (("orch-b", bad), (bad, "3")):
                code, out, err = self.run_as("cos", "charter", "set", *argv)
                self.assertEqual(code, 2, (argv, err))
                self.assertEqual(err.count("\n"), 1, err)           # one line: no injected line
                self.assertNotIn("<", err + out)
                self.assertNotIn("&", err + out)
                self.assertLess(len(err), 260)
        self.assertEqual((Path(self.world.state) / "registry.json").read_text(), before)
        for e in self.audit_lines():
            self.assertTrue(all("\n" not in str(v) and "<" not in str(v) and len(str(v)) <= 120 for v in e["detail"].values()), e)
        self.assertEqual(len(self.audit_lines()), 2 * len(self.HOSTILE))

    def test_replace_is_a_flag_with_no_value(self):
        self.orchestrator("orch-b", registry=3)
        code, out, err = self.run_as("cos", "charter", "set", "orch-b", "4", "--replace", "split\nreason")
        self.assertNotEqual(code, 0)
        self.assertEqual(self.row("orch-b")["charter"], 3)
        code, out, err = self.run_as("cos", "charter", "set", "orch-b", "4", "--replace")
        self.assertEqual(code, 0, err)
        (done,) = [e for e in self.audit_lines() if e["event"] == "charter.set"]
        self.assertIs(done["detail"]["replace"], True)

    def test_the_stdout_row_escapes_a_hostile_repo(self):
        self.orchestrator("orch-b", registry=None)
        self.registry.upsert(self.world.state, "orch-b", {"session": "s-x", "pane": self.world.panes["orch-b"], "role": "orchestrator", "charter": None, "repo": "acme\n<b>x</b>"})
        code, out, err = self.run_as("cos", "charter", "set", "orch-b", "3")
        self.assertEqual(code, 0, err)
        self.assertNotIn("<", out)
        self.assertEqual(out.count("\n"), 2, out)

    def test_a_mutant_without_the_escape_shows_the_hostile_text(self):
        """One escape for every sink: with it removed the hostile value shows in the audit and on stderr (so the tests above fail for it)."""
        self.orchestrator("orch-b", registry=None)
        with mock.patch.object(sb, "charter_safe", lambda text: str(text)), mock.patch.object(sb, "charter_repo_safe", lambda text: str(text)):
            code, out, err = self.run_as("cos", "charter", "set", "orch-b", "<b>x\ny")
        self.assertIn("<b>", err)
        self.assertIn("<b>", json.dumps([e["detail"] for e in self.audit_lines()]))
        self.registry.upsert(self.world.state, "orch-b", {"session": "s-x", "pane": self.world.panes["orch-b"], "role": "orchestrator", "charter": None, "repo": "acme<b>"})
        with mock.patch.object(sb, "charter_safe", lambda text: str(text)), mock.patch.object(sb, "charter_repo_safe", lambda text: str(text)):
            code, out, err = self.run_as("cos", "charter", "set", "orch-b", "3")
        self.assertIn("<b>", out)


class TestNoticeRace(ActingCase):
    """SF1: your message is consumed at the next step boundary T; the decoration must be in v2's inbox before it."""

    def start(self):
        self.work(lasts=10, steps=2)      # one step boundary, at EPOCH + 5
        self.world.tick(1)
        self.say("Also, the billing export?")
        self.yours = self.world.v2.sessions[self.cos]["inbox"][-1]["id"]

    def calls_with(self, message_id):
        return [c for c in self.world.model_calls("cos") if message_id in [i["id"] for i in c["inputs"]]]

    def test_your_message_is_seen_in_the_inbox_before_any_boundary(self):
        self.start()
        self.assertEqual([m for m in self.world.v2.sessions[self.cos]["messages"] if m["type"] == "user"][-1:][0]["text"],
                         "fleet task", "not yet in the transcript")
        self.world.clock.t = EPOCH + 1.2
        self.world.engine.run_pass()
        self.assertEqual(len(self.jev.calls), 1)
        self.assertEqual(len(self.decorations()), 1)

    def test_a_decoration_sent_0_2_s_before_the_boundary_arrives_with_your_message(self):
        self.start()
        self.world.clock.t = EPOCH + 4.8
        self.world.engine.run_pass()
        self.world.clock.t = EPOCH + 5
        self.world.v2.advance()
        (call,) = self.calls_with(self.yours)
        self.assertEqual(call["phase"], "between_steps")
        self.assertTrue(any(k.startswith("decoration:") for i in call["inputs"] for k in i["keys"]))
        self.assertEqual([e for e in self.world.audit() if e["event"] == "foreground.late"], [])

    def test_a_decoration_sent_after_the_boundary_is_late_and_audited(self):
        self.start()
        self.world.clock.t = EPOCH + 5
        self.world.v2.advance()
        self.world.clock.t = EPOCH + 5.2
        self.world.engine.run_pass()
        (call,) = self.calls_with(self.yours)
        self.assertFalse(any(i["keys"] for i in call["inputs"]), "the model saw the bare message first")
        (late,) = [e for e in self.world.audit() if e["event"] == "foreground.late"]
        self.assertEqual((late["detail"]["decoration"], late["detail"]["agent"]), ("handoff", "cos"))
        self.assertEqual(late["detail"]["message_id"], self.yours)

    def test_a_decoration_is_a_note_not_a_wake_even_while_your_message_waits_in_the_inbox(self):
        self.start()
        self.world.engine.run_pass()
        (note,) = self.decorations()
        self.assertEqual((note["resume"], note["delivery"]), (False, "steer"))

    def test_late_is_not_logged_when_nothing_is_decorated(self):
        self.answer = "current"
        self.start()
        self.world.tick(6)
        self.world.engine.run_pass()
        self.assertEqual([e for e in self.world.audit() if e["event"] == "foreground.late"], [])


class TestBusyPoll(ActingCase):
    def waits(self, passes=2):
        waits = []
        sb.run_daemon(self.world.engine, self.world.state, 5, lambda sock, t: waits.append(t), passes=passes)
        return waits

    def test_the_default_is_one_second_and_must_be_positive(self):
        self.assertEqual(sb.validate_config({})["busy_poll_seconds"], 1)
        for bad in (0, -1, "1", True):
            with self.subTest(bad=bad), self.assertRaises(sb.ConfigError):
                sb.validate_config({"busy_poll_seconds": bad})

    def test_the_daemon_polls_fast_only_while_a_chief_of_staff_works(self):
        self.assertEqual(self.waits(2), [5])  # the pass sees an idle fleet
        self.work()
        self.assertEqual(self.waits(2), [1])  # ... and a working Chief of Staff
        self.world.tick(120)
        self.assertEqual(self.waits(3), [5, 5])

    def test_a_busy_worker_or_orchestrator_does_not_speed_it_up(self):
        self.world.v2.start_turn(self.world.sessions["cos-2"], "fleet task", fleet=True, lasts=60, steps=6)
        self.assertEqual(self.waits(3), [5, 5])

    def test_shadow_mode_never_polls_fast(self):
        self.world.engine.config = dict(self.world.engine.config, classifier_mode="shadow")
        self.work()
        self.assertEqual(self.waits(3), [5, 5])


class TestBootstrapSendsTheBriefOnce(BootstrapCase):
    """The first attempt can die after the session is made and before its brief is: the resume must still send it."""

    def half_made(self):
        """A cos session with no pane and no brief: what a bootstrap that died after session.create leaves."""
        session = self.world.v2.create_session({"fleet": {"name": "cos", "role": "chief-of-staff"}}, "cos",
                                               "chief-of-staff", str(self.work))
        return session

    def briefs(self, session):
        return [m for m in self.world.v2.sessions[session]["messages"]
                if ((m.get("metadata") or {}).get("fleet") or {}).get("brief")]

    def test_a_resume_of_a_session_with_no_brief_sends_it_once(self):
        session = self.half_made()
        code, out, err = self.bootstrap("--dir", str(self.work))
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["action"], "resumed")
        [brief] = self.briefs(session)
        self.assertEqual(brief["text"], sb.COS_BRIEF)

    def test_a_resume_of_a_session_that_holds_the_brief_sends_nothing(self):
        first = json.loads(self.bootstrap("--dir", str(self.work))[1])
        self.assertEqual(len(self.briefs(first["session"])), 1)
        self.world.herdr.panes.clear()
        before = len(self.world.v2.sessions[first["session"]]["messages"])
        again = json.loads(self.bootstrap("--dir", str(self.work))[1])
        self.assertEqual(again["action"], "resumed")
        self.assertEqual(len(self.world.v2.sessions[first["session"]]["messages"]), before)
        self.assertEqual(len(self.briefs(first["session"])), 1)

    def test_a_third_run_after_the_repair_sends_nothing_more(self):
        session = self.half_made()
        self.bootstrap("--dir", str(self.work))
        self.world.herdr.panes.clear()
        self.bootstrap("--dir", str(self.work))
        self.world.herdr.panes.clear()
        self.bootstrap("--dir", str(self.work))
        self.assertEqual(len(self.briefs(session)), 1)

    def test_a_message_that_is_not_the_brief_does_not_count_as_one(self):
        session = self.half_made()
        self.world.v2.start_turn(session, "hello", fleet=False)
        self.bootstrap("--dir", str(self.work))
        self.assertEqual(len(self.briefs(session)), 1)

    def test_a_failed_send_closes_the_pane_it_opened_and_a_new_run_sends_it(self):
        session = self.half_made()
        self.world.v2.op_session_prompt = mock.Mock(side_effect=FakeHTTP(500, "Boom", "no"))
        code, out, err = self.bootstrap("--dir", str(self.work))
        self.assertEqual(code, 1, out)
        self.assertEqual(self.briefs(session), [])
        self.assertEqual(len(self.world.herdr.closed), 1)
        del self.world.v2.op_session_prompt
        self.assertEqual(self.bootstrap("--dir", str(self.work))[0], 0)
        self.assertEqual(len(self.briefs(session)), 1)

    def test_a_listing_too_long_to_read_to_the_end_is_taken_to_hold_the_brief(self):
        class Long:
            def message_list(self, session, limit=None, order=None, type=None, cursor=None):
                return [{"id": "msg_%d" % n, "type": "user"} for n in range(limit)]   # a full page of the oldest user messages and no brief among them

        class Engine:
            v2 = Long()
        self.assertTrue(sb.brief_in_transcript(Engine(), "ses_x"), "more user messages than the read covers: taken to hold the brief")

        class Short:
            def message_list(self, session, limit=None, order=None, type=None, cursor=None):
                return [{"id": "msg_0", "type": "user"}]

        class Engine2:
            v2 = Short()
        self.assertFalse(sb.brief_in_transcript(Engine2(), "ses_x"), "a short listing with no brief: not sent yet")

    def test_launch_and_bootstrap_send_it_by_the_one_function(self):
        self.assertIn("send_brief(", inspect.getsource(sb.launch_agent))
        self.assertIn("resume_brief(", inspect.getsource(sb.bootstrap_cos))
        self.assertIn("send_brief(", inspect.getsource(sb.resume_brief))
        self.assertNotIn("brief", inspect.getsource(sb.resume_agent).replace("no brief is sent", ""))
