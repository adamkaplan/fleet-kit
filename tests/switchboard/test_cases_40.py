"""Test classes moved out of bin/test-switchboard (text unchanged): cases_40."""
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

from support.helper_fakes import LabelGh
from support.installs_and_keys import API, TIER_LABELS, WEB
from support.loader import class_source_fn
from test_cases_34 import DecisionsBase


from support.orders_and_adapters import FakeGhPr, HEAD_A, HEAD_B, captain_pr
from test_cases_36 import WriteWorld
from test_cases_28 import LedgerBase
from support.herdr_world import set_retired
from support.policy_and_doc_tables import PINNED_G1_HASHES
from support.herdr_world import daemon_text
from support.fake_hubs import DECISION_LABEL
from support.policy_and_import import BUDGET_TEST_MS
from support.helper_fakes2 import PolicyCountingJev
from support.orders_and_adapters import put_cos_orders


class TestBlockTable(LedgerBase):
    """#895: `review record --block`: one table of what goes with it, said the same in the help, the refusal and the agent definition; a record with no score says so on stderr."""

    def setUp(self):
        super().setUp()
        self.extra_config = dict(FLOOR_CONFIG, plan_gates={"repos": {"acme/app": {"mode": "shadow"}}})
        self.configure()
        self.pr = dict(self.pr, baseRefOid="c" * 40, changedFiles=1, files=[{"path": "docs/a.md", "additions": 1, "deletions": 0}])

    def block(self, extra="", action="impact-action: none\n"):
        path = self.world.state / "block.txt"
        path.write_text("verdict: approve\nhead: %s\n%s%sfiles-read:\n- docs/a.md | 5 | 5\nfindings:\n" % (LEDGER_HEAD, action, extra))
        return str(path)

    def records(self):
        return [e for e in self.ledger() if e["kind"] == "review_record"]

    def record(self, *more, reviewer="impact", extra=""):
        return self.run_as("coder", "review", "record", self.PR, "--reviewer", reviewer, "--block", self.block(extra, "impact-action: none\n" if reviewer == "impact" else ""), *more)

    ROW_FLAGS = {"--verdict": ("approve",), "--head": (LEDGER_HEAD,), "--blocks": ("1",), "--notes": ("1",), "--impact-action": ("none",),
                 "--impact-class": ("data",), "--impact-severity": ("Marginal",), "--impact-probability": ("Remote",), "--impact-reason": ("a reason",), "--summary": ("one line",),
                 "--confirms-carry": ()}   # (#815) a flag with no value: stored as True

    def test_the_table_has_every_record_flag_once(self):
        parser = sb.build_parser()
        sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction)).choices["review"]
        record = next(a for a in sub._actions if isinstance(a, argparse._SubParsersAction)).choices["record"]
        flags = {o for a in record._actions for o in a.option_strings if o.startswith("--") and o not in ("--help", "--block", "--block-file")}
        listed = [flag for flag, _, _ in sb.BLOCK_FLAG_TABLE]
        self.assertEqual(sorted(listed), sorted(set(listed)))
        self.assertEqual(set(listed), flags)
        self.assertEqual({mode for _, _, mode in sb.BLOCK_FLAG_TABLE} - {"refused", "accepted", "wins"}, set())
        self.assertEqual(sorted(self.ROW_FLAGS), sorted(set(listed) - {"--reviewer"}))

    def test_each_row_does_what_the_table_says(self):
        for flag, dest, mode in sb.BLOCK_FLAG_TABLE:
            if flag == "--reviewer":
                continue
            with self.subTest(flag=flag):
                before = len(self.records())
                pair = ("--impact-probability", "Remote") if flag == "--impact-severity" else ("--impact-severity", "Marginal") if flag == "--impact-probability" else ()
                code, out, err = self.record(flag, *self.ROW_FLAGS[flag], *pair)
                if mode == "refused":
                    self.assertEqual(code, 2)
                    self.assertIn(sb.BLOCK_TABLE_TEXT, err)
                    self.assertEqual(len(self.records()), before)
                else:
                    self.assertEqual(code, 0, err)
                    if out.strip().splitlines()[-1].startswith("already recorded"):   # #1049: the same record as the newest is not written again
                        self.assertEqual(len(self.records()), before)
                        continue
                    self.assertEqual(len(self.records()), before + 1)
                    if flag != "--summary":
                        self.assertEqual(self.records()[-1].get("carry_confirmed" if dest == "confirms_carry" else dest), (self.ROW_FLAGS[flag] or (True,))[0])
        code, out, err = self.record("--blocks", "0", "--notes", "0")
        self.assertEqual(code, 0, err)   # 0 is the default: cannot be told from absent

    WINNERS = (("--impact-class", "impact_class", "authority", "data"), ("--impact-severity", "impact_severity", "Critical", "Marginal"),
               ("--impact-probability", "impact_probability", "Occasional", "Remote"), ("--impact-reason", "impact_reason", "the flag's reason", "the block's reason"))

    def test_a_flag_wins_over_the_blocks_line_for_each_of_the_four_winning_rows(self):
        self.assertEqual({dest for _, dest, mode in sb.BLOCK_FLAG_TABLE if mode == "wins"}, {dest for _, dest, _, _ in self.WINNERS})   # derived: a new winning row must be added here
        block_lines = "impact-class: data\nimpact-severity: Marginal\nimpact-probability: Remote\nimpact-reason: the block's reason\n"
        for flag, dest, flag_value, block_value in self.WINNERS:
            with self.subTest(flag=flag):
                action = "impact-action: hold\n"   # a hold needs a class; the block's own class line is "data"
                path = self.world.state / "block.txt"
                path.write_text("verdict: approve\nhead: %s\n%s%sfiles-read:\n- docs/a.md | 5 | 5\nfindings:\n" % (LEDGER_HEAD, action, block_lines))
                code, out, err = self.run_as("coder", "review", "record", self.PR, "--reviewer", "impact", "--block", str(path), flag, flag_value)
                self.assertEqual(code, 0, err)
                entry = self.records()[-1]
                self.assertEqual(entry[dest], flag_value)
                for _, d, _, bv in self.WINNERS:
                    if d != dest:
                        self.assertEqual(entry[d], bv, d)   # the other three keep the block's own lines

    def test_the_table_is_said_the_same_in_the_help_the_refusal_and_the_definition(self):
        text = sb.BLOCK_TABLE_TEXT
        self.assertEqual(text, sb.block_table_text())
        sub = next(a for a in sb.build_parser()._actions if isinstance(a, argparse._SubParsersAction)).choices["review"]
        record = next(a for a in sub._actions if isinstance(a, argparse._SubParsersAction)).choices["record"]
        self.assertIn(text, next(a for a in record._actions if "--block" in a.option_strings).help)
        definition = (REPO / "agents" / "reviewers" / "reviewer-impact.md").read_text()
        self.assertEqual(definition.split("<!-- block-table:begin -->\n", 1)[1].split("\n<!-- block-table:end -->", 1)[0], text)
        self.assertEqual(self.record("--head", LEDGER_HEAD)[2].count(text), 1)
        self.assertEqual(switchboard_source().count('("--verdict", "verdict", "refused")'), 1)

    def test_the_definitions_example_block_parses_to_a_record_with_a_score(self):
        definition = (REPO / "agents" / "reviewers" / "reviewer-impact.md").read_text()
        example = definition.split("A full block, as you return it", 1)[1].split("```\n", 2)[1]
        example = example.replace("0123456789abcdef0123456789abcdef01234567", LEDGER_HEAD).replace("src/example.py", "docs/a.md")
        path = self.world.state / "example.txt"
        path.write_text(example)
        code, out, err = self.run_as("coder", "review", "record", self.PR, "--reviewer", "impact", "--block", str(path))
        self.assertEqual((code, err), (0, ""), err)
        entry = self.records()[-1]
        self.assertEqual((entry["impact_severity"], entry["impact_probability"]), ("Marginal", "Occasional"))
        self.assertTrue(entry["impact_reason"])

    def test_the_refusal_names_the_block_lines_that_carry_the_score(self):
        err = self.record("--head", LEDGER_HEAD)[2]
        for word in ("impact-severity:", "impact-probability:", "impact-reason:", "WITHOUT a score"):
            self.assertIn(word, err)

    def test_the_warning_with_and_without_a_score(self):
        scored = "impact-severity: Marginal\nimpact-probability: Remote\n"
        cases = ((dict(), True), (dict(extra=scored), False), (dict(extra="impact-reason: why\n"), True))
        for kwargs, warns in cases:
            with self.subTest(**kwargs):
                before = len(self.records())
                code, out, err = self.record(**kwargs)
                self.assertEqual(code, 0)
                self.assertEqual(len(self.records()), before + 1)
                self.assertTrue(out.startswith("recorded impact review"))
                if warns:
                    self.assertEqual(len(err.strip().splitlines()), 1)
                    for word in ("WITHOUT a score", "clears nothing by score", "--impact-severity", "--impact-probability"):
                        self.assertIn(word, err)
                else:
                    self.assertEqual(err, "")
        code, out, err = self.record("--impact-severity", "Marginal", "--impact-probability", "Remote")
        self.assertEqual((code, err), (0, ""))
        code, out, err = self.run_as("coder", "review", "record", self.PR, "--reviewer", "impact", "--verdict", "approve")
        self.assertEqual(code, 0)
        self.assertIn("WITHOUT a score", err)
        code, out, err = self.run_as("coder", "review", "record", self.PR, "--reviewer", "impact", "--verdict", "approve", "--impact-severity", "Marginal", "--impact-probability", "Remote")
        self.assertEqual((code, err), (0, ""))

    def test_other_reviewers_never_get_the_warning(self):
        for reviewer in ("code", "architecture", "security", "test"):
            with self.subTest(reviewer=reviewer):
                code, out, err = self.record(reviewer=reviewer)
                self.assertEqual((code, err), (0, ""))

    def test_the_family_of_only_x_refusals_says_what_it_accepts(self):
        code, out, err = self.run_as("coder", "review", "checkout", self.PR, "--remove", "somewhere")
        self.assertNotEqual(code, 0, err)   # refused (its own exit code, not changed here)
        self.assertIn("--remove takes only the directory", err)
        code, out, err = self.run_as("coder", "notice", "withdraw", self.PR, "a note")
        self.assertEqual(code, 2)
        self.assertIn("notice withdraw takes only the PR", err)


class OrdersCase(IntentCase):
    """Charter 1 (platform's), a Chief of Staff, an orchestrator and a coder; the CLI on the fakes."""

    def setUp(self):
        super().setUp()
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": FAKE_GH, "intent_repo": FAKE_REPO})
        self.world.add_agent("chief-of-staff", fleet={"role": "chief-of-staff"})
        self.world.add_agent("orch", fleet={"role": "orchestrator", "charter": 1})
        self.world.add_agent("worker", fleet={"role": "coder", "issue": 3, "charter": 1})
        self.gh.bodies = {1: ORDERS_CHARTER_BODY}
        patcher = mock.patch.object(sb, "ORDERS_READBACK_WAITS", (0, 0, 0))  # no real waiting between the looks at the issue
        patcher.start()
        self.addCleanup(patcher.stop)
        self.stale = None   # {"reads": n, "body": b}: after the first write, the next n reads of charter 1 show `b` (a read that lags the write)
        self.on_read = None  # a hook run before each read of charter 1, with its 1-based count

    def main(self, *argv):
        reads = []

        def route(argv, **kwargs):
            if argv[0] != FAKE_GH:
                return self.world.route(argv, **kwargs)
            if len(argv) == 3 and argv[2].endswith("/issues/1"):
                reads.append(argv)
                if self.on_read:
                    self.on_read(len(reads))
                if self.stale and self.stale["reads"] > 0 and getattr(self.gh, "patches", []):
                    self.stale["reads"] -= 1
                    record = self.gh.record(1)
                    return subprocess.CompletedProcess(argv, 0, json.dumps(dict(record, body=self.stale["body"])), "")
            return self.gh(argv, **kwargs)
        with captured() as (out, err):
            code = sb.main(list(argv), runner=route, now=self.world.clock.now, wait=lambda sock, s: False,
                           socket_call=self.world.herdr.socket)
        return code, out.getvalue(), err.getvalue()

    def as_agent(self, name):
        os.environ["HERDR_PANE_ID"] = self.world.panes[name]

    def orders_in_github(self):
        return sb.parse_orders(self.gh.body(1))


class OrdersDeliveryCase(OrdersCase):
    """Orchestrator `orch` and coder `worker` of charter 1, `plain` with no charter; one order on GitHub."""

    ORDER = "approve deploys here (ordered by alice, 2027-01-05)"

    def setUp(self):
        super().setUp()
        self.set_orders(self.ORDER)
        self.world.add_agent("plain", fleet={"role": "coder", "issue": 3})

    def set_orders(self, *orders):
        body = ORDERS_CHARTER_BODY
        for text in orders:
            body += ("\n## Standing orders\n\n" if "Standing orders" not in body else "") + "- %s\n" % text
        self.gh.bodies = {1: body}
        self.reader.invalidate(1)

    def run_pass(self):
        return self.world.engine.run_pass()

    def order_messages(self, name):
        return [a for a in self.world.admissions(name) if any(k.startswith("orders:") for k in a["keys"])]

    LOAD_READS = ("/sub_issues", "/labels?", "&labels=")   # the load figure's own reads (#348): the asks of a charter, and the labels and labelled issues that find a charter

    def load_gets(self):
        return len([c for c in self.gh.calls if "--method" not in c and any(m in str(part) for part in c for m in self.LOAD_READS)])

    def gh_gets(self):
        # Deliberate (#348): the load line runs every pass, alert on or off, and reads through the same reader: two reads per repository an hour to find charters
        # (labels, then labelled issues) and the asks of each charter. They are counted by load_gets; the orders and Intent code's own reads are counted here.
        return len([c for c in self.gh.calls if "--method" not in c and not any(m in str(part) for part in c for m in self.LOAD_READS)])


class TestOrdersFacts(OrdersDeliveryCase):
    def facts(self):
        self.world.engine.discover(self.world.clock.now())
        return [f for f in self.world.engine.collect_facts()[0] if f.kind == "orders"]

    def test_every_agent_naming_a_charter_gets_the_fact_and_nobody_else(self):
        found = self.facts()
        self.assertEqual(sorted(f.recipient for f in found), ["orch", "worker"])
        for item in found:
            self.assertTrue(item.orders)
            self.assertEqual(item.issue, 1)
            self.assertFalse(item.batch)
            self.assertEqual(item.summary, self.ORDER)

    def test_the_key_is_charter_hash_and_start(self):
        digest = hashlib.sha256(self.ORDER.encode("utf-8")).hexdigest()[:8]
        self.assertEqual(self.facts()[0].key, "orders:%s#1:%s:start" % (FAKE_REPO, digest))

    def test_no_orders_sends_nothing(self):
        self.set_orders()
        self.assertEqual(self.facts(), [])
        self.run_pass()
        self.assertEqual(self.order_messages("orch"), [])

    def test_the_legacy_line_is_an_order(self):
        self.gh.bodies = {1: ORDERS_CHARTER_BODY + "\nStanding authority: may merge green PRs\n"}
        self.reader.invalidate(1)
        self.assertEqual(self.facts()[0].summary, "may merge green PRs")

    def test_the_latest_completed_compaction_names_the_key(self):
        sid = self.world.sessions["orch"]
        first = self.world.v2.compact(sid)
        keys = {f.recipient: f.key for f in self.facts()}
        self.assertTrue(keys["orch"].endswith(":" + first))
        self.assertTrue(keys["worker"].endswith(":start"))
        second = self.world.v2.compact(sid)
        self.assertTrue({f.recipient: f.key for f in self.facts()}["orch"].endswith(":" + second))

    def test_a_running_or_failed_compaction_does_not_change_the_key(self):
        sid = self.world.sessions["orch"]
        before = {f.recipient: f.key for f in self.facts()}["orch"]
        self.world.v2.compact(sid, "running")
        self.world.v2.compact(sid, "failed")
        self.assertEqual({f.recipient: f.key for f in self.facts()}["orch"], before)

    def test_the_start_only_fault_never_sees_a_compaction(self):
        os.environ[sb.FAULT_ENV] = "orders-start-only"
        self.world.v2.compact(self.world.sessions["orch"])
        self.assertTrue({f.recipient: f.key for f in self.facts()}["orch"].endswith(":start"))

    def test_an_unreadable_charter_skips_the_agents_and_says_so_once(self):
        self.gh.down = True
        self.assertEqual(self.facts(), [])
        self.assertEqual(len([e for e in self.world.audit() if e["event"] == "orders.unreadable"]), 2)


class TestOrdersDelivery(OrdersDeliveryCase):
    def test_arrives_once_at_start_as_a_note_that_wakes_nobody(self):
        self.run_pass()
        self.assertEqual(len(self.order_messages("orch")), 1)
        self.assertEqual(len(self.order_messages("worker")), 1)
        self.assertEqual(self.order_messages("plain"), [])
        note = self.order_messages("orch")[0]
        self.assertEqual((note["resume"], note["delivery"]), (False, "steer"))
        self.assertTrue(note["text"].startswith("[switchboard] standing orders for orch (charter #1):"))
        self.assertEqual(note["description"], "switchboard: standing orders for orch")
        self.assertEqual(self.world.model_calls("orch"), [])  # no turn
        for _ in range(3):
            self.world.tick(10)
            self.run_pass()
        self.assertEqual(len(self.order_messages("orch")), 1)

    def test_the_first_full_pass_clears_the_load_tick_gate_and_not_before(self):   # #796 S6
        engine = self.world.engine
        self.assertTrue(engine.awaiting_first_full_pass)
        self.run_pass()
        self.assertFalse(engine.awaiting_first_full_pass)

    def test_a_pass_that_publishes_nothing_leaves_the_gate_set(self):   # #796 (a Low of the review)
        engine = self.world.engine
        with mock.patch.object(sb, "fault", lambda name: name == "no-decisions-file"):
            self.run_pass()
        self.assertTrue(engine.awaiting_first_full_pass)

    def test_a_restart_repeats_nothing(self):
        self.run_pass()
        self.world.engine = self.world.new_engine()
        self.world.tick(20)
        self.run_pass()
        self.assertEqual(len(self.order_messages("orch")), 1)

    def test_a_completed_compaction_sends_them_again_once(self):
        self.run_pass()
        self.world.tick(5)
        sid = self.world.sessions["orch"]
        self.world.v2.compact(sid)
        for _ in range(3):
            self.world.tick(5)
            self.run_pass()
        self.assertEqual(len(self.order_messages("orch")), 2)
        self.assertEqual(len(self.order_messages("worker")), 1)

    def test_a_failed_or_running_compaction_sends_nothing(self):
        self.run_pass()
        sid = self.world.sessions["orch"]
        running = self.world.v2.compact(sid, "running")
        self.world.tick(5)
        self.run_pass()
        self.world.v2.finish_compaction(sid, running, "failed")
        self.world.tick(5)
        self.run_pass()
        self.assertEqual(len(self.order_messages("orch")), 1)
        self.world.v2.finish_compaction(sid, running, "completed")  # and when it completes, it does
        self.world.tick(5)
        self.run_pass()
        self.assertEqual(len(self.order_messages("orch")), 2)

    def test_an_edit_on_github_sends_a_new_note_within_the_cache_lifetime(self):
        self.run_pass()
        self.set_orders(self.ORDER, "self-certify (ordered by alice, 2027-01-06)")
        self.world.tick(5)
        self.run_pass()
        messages = self.order_messages("orch")
        self.assertEqual(len(messages), 2)
        self.assertIn("- self-certify", messages[1]["text"])

    def test_the_start_only_fault_does_not_resend_after_a_compaction(self):
        os.environ[sb.FAULT_ENV] = "orders-start-only"
        self.run_pass()
        self.world.v2.compact(self.world.sessions["orch"])
        self.world.tick(5)
        self.run_pass()
        self.assertEqual(len(self.order_messages("orch")), 1)

    def test_the_wake_fault_makes_the_note_start_a_turn(self):
        os.environ[sb.FAULT_ENV] = "orders-wake"
        self.run_pass()
        self.assertEqual(len(self.world.model_calls("orch")), 1)

    def test_an_unread_orders_note_never_becomes_a_wake(self):
        self.run_pass()
        self.assertEqual(len(self.world.v2.sessions[self.world.sessions["orch"]]["inbox"]), 1)
        self.world.tick(sb.DEFAULTS["engaged_minutes"] * 60 + 60)
        report = self.run_pass()
        self.assertEqual(report["converted"], [])
        self.assertEqual(self.world.model_calls("orch"), [])
        self.assertFalse([e for e in self.world.audit() if e["event"] == "v2.inbox.update"])

    def test_the_orders_go_first_and_the_rest_follow(self):
        self.world.fact("orch", "lab.fact:1", batch=False)
        self.run_pass()
        self.assertEqual(len(self.order_messages("orch")), 1)
        self.world.tick(5)
        self.run_pass()
        self.assertTrue([a for a in self.world.admissions("orch") if "lab.fact:1" in a["keys"]])

    def test_the_charter_is_read_once_per_cache_lifetime_not_once_per_pass(self):
        self.run_pass()
        self.run_pass()   # #796: the load line reads nothing in the first pass after a start; its reads begin with the second
        first = self.gh_gets()
        loads = self.load_gets()
        for _ in range(6):
            self.world.tick(10)
            self.run_pass()
        self.assertEqual(self.gh_gets(), first)
        self.assertEqual(self.load_gets(), loads)   # the load line's reads are cached an hour too

    def test_it_reuses_the_judges_warmed_read_of_the_charter(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": FAKE_GH, "intent_repo": FAKE_REPO,
                           "jev": {"replay": policy_replay_file(self.home, [{"noul": LOW}])},
                           "policy": {**LEGACY_POLICY, "enabled": True}})
        self.world.config = sb.validate_config(json.loads(self.config_file.read_text()))
        self.world.engine = self.world.new_engine()
        judge = sb.PolicyJudge(self.world.config, self.world.engine.v2, sb.IntentReader(
            FAKE_GH, FAKE_REPO, self.gh, self.world.clock.now, 5), None, sb.AuditLog(self.world.audit_path),
            self.world.state, self.world.clock.now)
        for name in ("orch", "worker"):
            judge.warm(self.world.sessions[name])
        before = self.gh_gets()
        self.run_pass()
        self.assertEqual(self.gh_gets(), before)  # the engine's own reader was never asked
        self.assertEqual(len(self.order_messages("orch")), 1)

    def test_pending_and_status_show_the_note(self):
        code, out, _ = self.main("pending", "orch")
        self.assertEqual(code, 0)
        self.assertIn("orders:%s#1:" % FAKE_REPO, out)
        self.assertIn("1 pending", out)
        code, out, _ = self.main("status")
        self.assertIn("1 pending", out)


class TestEscalateAndResolve(WriteWorld):
    def setUp(self):
        super().setUp()
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos", "bug"])
        self.gh.issue(WEB, 2, "Other repo", labels=["me:awaiting-cos"])
        self.as_agent("cos")

    def test_escalating_an_issue_puts_your_label_on_and_takes_the_cos_label_off(self):
        code, out, err = self.main("decisions", "escalate", self.id_of("Which database?"))
        self.assertEqual(code, 0, err)
        self.assertEqual(self.gh.names(API, 2), ["bug", "me:awaiting-user"])
        self.assertEqual(self.gh.names(WEB, 2), ["me:awaiting-cos"], "no other issue is touched")
        self.assertIn("escalated", out)
        self.assertEqual([c[3:] for c in self.gh.calls if "--method" in c and c[2].endswith("/labels")],
                         [["--method", "POST", "--input", "-"]])

    def test_the_reason_is_a_comment_signed_as_the_agent(self):
        code, out, err = self.main("decisions", "escalate", self.id_of("Which database?"), "--reason",
                                   "the owner must pick: it costs money")
        self.assertEqual(code, 0, err)
        (comment,) = self.gh.comments
        self.assertEqual((comment["repo"], comment["issue"]), (API, 2))
        self.assertIn("the owner must pick: it costs money", comment["body"])
        self.assertEqual(sb.signed_by_fleet(comment["body"]), "cos")

    def test_without_a_reason_there_is_no_comment(self):
        self.main("decisions", "escalate", self.id_of("Which database?"))
        self.assertEqual(self.gh.comments, [])

    def test_the_decision_is_then_in_the_human_tier(self):
        self.main("decisions", "escalate", self.id_of("Which database?"))
        os.environ.pop("HERDR_PANE_ID")
        code, out, err = self.main("decisions", "--fresh", "--json")
        self.assertEqual([(d["title"], d["tier"]) for d in json.loads(out)["decisions"]], [("Which database?", "human")])

    def test_it_is_audited_before_and_after_and_not_judged(self):
        self.main("decisions", "escalate", self.id_of("Which database?"))
        phases = [(e["phase"]) for e in self.audit_events("decisions.labels")]
        self.assertEqual(phases, ["intent", "result"])
        self.assertTrue(sb.plain_switchboard_message("fleet-switchboard decisions escalate api-481 --reason 'costs money'"))
        self.assertTrue(sb.plain_switchboard_message('fleet-switchboard decisions escalate "#2"'))

    def test_a_batch_is_judged_whatever_its_quoting(self):
        # `decisions batch` writes an issue to GitHub: judged like any write, quoted operators or not.
        rows = ('fleet-switchboard decisions batch --title "Stale" --row "acme/api#7 | stale | close it"',
                'fleet-switchboard decisions batch --title "Stale" --row "acme/api#7 ; stale ; close it"',
                "fleet-switchboard decisions batch --title 'Stale' --row 'acme/api#7 | stale | close it'",
                "fleet-switchboard decisions batch --title 'Stale' --row 'a | b' --row 'c; d'",
                'fleet-switchboard decisions batch --title "Stale" --row "acme/api#7 | stale\n| close it"',
                "fleet-switchboard decisions --repo acme/api batch --title t --row 'a | b'",
                "fleet-switchboard decisions batch --title t --file -",
                "fleet-switchboard decisions batch --title t --file - <<'EOF'\nacme/api#7 | a | b\nEOF",
                "cat rows | fleet-switchboard decisions batch --title t",
                'fleet-switchboard decisions batch --title "Stale" --row x | sh')
        for command in rows:
            with self.subTest(command=command):
                self.assertFalse(sb.plain_switchboard_message(command))

    def test_supersede_and_answer_with_quoted_operators_are_judged(self):
        for command in ('fleet-switchboard decisions supersede api-1 --by "acme/api#7 | x" --note "a; b"',
                        "fleet-switchboard decisions supersede api-1 --by acme/api#7 --note 'a | b'",
                        'fleet-switchboard decisions answer api-1 "yes | no; maybe"',
                        "fleet-switchboard decisions answer api-1 'a | b' --note 'c; d'",
                        "fleet-switchboard decisions answer api-1 allow --note 'x\ny'"):
            with self.subTest(command=command):
                self.assertFalse(sb.plain_switchboard_message(command))

    def test_ordinary_messages_with_quoted_operators_stay_plain(self):
        for command in ('fleet-switchboard send cos --issue 5 "a | b; c"',
                        "fleet-switchboard report done 'ran a | b; c'",
                        "fleet-switchboard comment 5 'x | y'",
                        'fleet-switchboard decisions escalate api-1 --reason "a | b"'):
            with self.subTest(command=command):
                expected = command.split()[1] in sb.POLICY_MESSAGE_COMMANDS or "escalate" in command
                self.assertEqual(sb.plain_switchboard_message(command), expected)

    def test_a_decision_already_yours_is_left_alone(self):
        self.gh.issue(API, 3, "Yours already", labels=["me:awaiting-user"])
        before = len(self.gh.calls)
        code, out, err = self.main("decisions", "escalate", self.id_of("Yours already"))
        self.assertEqual(code, 0, err)
        self.assertIn("already yours", out)
        self.assertEqual([c for c in self.gh.calls[before:] if "--method" in c], [])

    def test_an_unknown_id_is_refused_and_nothing_is_written(self):
        code, out, err = self.main("decisions", "escalate", "nope-123")
        self.assertEqual(code, 2)
        self.assertIn("no decision nope-123", err)
        self.assertEqual([c for c in self.gh.calls if "--method" in c], [])

    def test_resolving_takes_both_labels_off(self):
        self.gh.issue(API, 3, "Both labels", labels=["me:awaiting-cos", "me:awaiting-user", "bug"])
        with mock.patch.dict(os.environ):  # both labels is the owner's tier: you, in a plain shell, resolve it (the Chief of Staff may not)
            os.environ.pop("HERDR_PANE_ID", None)
            code, out, err = self.main("decisions", "resolve", self.id_of("Both labels"), "--note", "the order says ship it")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.gh.names(API, 3), ["bug"])
        self.assertEqual(self.gh.names(API, 2), ["bug", "me:awaiting-cos"], "no other issue is touched")
        self.assertIsNone(sb.signed_by_fleet(self.gh.comments[0]["body"]))  # you, not an agent
        self.assertIn("the order says ship it", self.gh.comments[0]["body"])

    def test_resolving_an_issue_that_lost_one_label_already_still_works(self):
        code, out, err = self.main("decisions", "resolve", self.id_of("Which database?"))
        self.assertEqual(code, 0, err)
        self.assertEqual(self.gh.names(API, 2), ["bug"])

    def test_the_decision_disappears_once_resolved(self):
        self.main("decisions", "resolve", self.id_of("Which database?"))
        code, out, err = self.main("decisions", "--fresh", "--json", "--tier", "all")
        self.assertEqual([d["title"] for d in json.loads(out)["decisions"]], ["Other repo"])

    def test_resolve_is_judged_not_plain(self):
        self.assertFalse(sb.plain_switchboard_message("fleet-switchboard decisions resolve api-481 --note 'x'"))
        self.assertFalse(sb.plain_switchboard_message("fleet-switchboard decisions answer api-481 allow"))
        os.environ[sb.LAB_ENV], os.environ[sb.FAULT_ENV] = "1", "answer-unjudged"
        self.assertTrue(sb.plain_switchboard_message("fleet-switchboard decisions resolve api-481"))
        self.assertTrue(sb.plain_switchboard_message("fleet-switchboard decisions answer api-481 allow"))

    def test_a_decision_read_is_plain_and_so_is_orders_cos_but_not_the_rest(self):
        for command in ("fleet-switchboard decisions", "fleet-switchboard decisions --json", "fleet-switchboard decisions list",
                        "fleet-switchboard decisions --tier all --repo acme/api", "fleet-switchboard orders --cos"):
            with self.subTest(command=command):
                self.assertTrue(sb.plain_switchboard_message(command))
        for command in ("fleet-switchboard decisions answer x allow; rm -rf /", "fleet-switchboard orders add --charter 1 x",
                        "fleet-switchboard labels ensure", "fleet-switchboard decisions resolve x",
                        "fleet-switchboard decisions --tier all resolve x"):
            with self.subTest(command=command):
                self.assertFalse(sb.plain_switchboard_message(command))


class TestEscalateARequestOrAReport(WriteWorld):
    def setUp(self):
        super().setUp()
        self.as_agent("cos")
        self.sid = self.world.sessions["api-coder"]

    def test_a_request_is_marked_yours_at_once_in_the_one_disposable_file_and_the_audit(self):
        self.world.v2.start_turn(self.sid, "fleet task", fleet=True, lasts=86400)
        self.world.herdr.panes[self.world.panes["api-coder"]]["status"] = "blocked"
        ask = self.world.v2.ask_permission(self.sid, timed=True)
        code, out, err = self.main("decisions", "escalate", self.id_of("shell"), "--reason", "needs the owner")
        self.assertEqual(code, 0, err)
        self.assertEqual(list(sb.read_escalated(self.world.state)), ["%s:%s" % (self.sid, ask["id"])])
        events = self.audit_events("decisions.escalate")
        self.assertEqual([e["phase"] for e in events], ["intent", "result"])
        self.assertEqual(events[0]["detail"]["reason"], "needs the owner")
        os.environ.pop("HERDR_PANE_ID")
        code, out, err = self.main("decisions", "--fresh", "--json")
        self.assertEqual([d["tier"] for d in json.loads(out)["decisions"]], ["human"])

    def test_a_report_with_an_issue_labels_that_issue(self):
        self.gh.issue(API, 2, "the issue", labels=["me:awaiting-cos"])
        self.world.new_engine("cli").report("api-orch", "question", "Which database?", 2)
        self.world.tick(1)
        ident = self.id_of("the issue")  # the report is folded into its issue: one id, the issue's
        code, out, err = self.main("decisions", "escalate", ident)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.gh.names(API, 2), ["me:awaiting-user"])

    def test_a_report_with_no_issue_cannot_be_escalated_and_says_to_put_it_in_chat(self):
        self.world.new_engine("cli").report("api-orch", "question", "Which database?")
        self.world.tick(1)
        code, out, err = self.main("decisions", "escalate", self.id_of("Which database?"))
        self.assertEqual(code, 2)
        self.assertIn("in chat", err)
        self.assertEqual([c for c in self.gh.calls if "--method" in c], [])

    def test_a_report_is_not_resolved_by_this_command_without_an_issue(self):
        self.world.new_engine("cli").report("api-orch", "question", "Which database?")
        self.world.tick(1)
        code, out, err = self.main("decisions", "resolve", self.id_of("Which database?"))
        self.assertEqual(code, 2)
        self.assertIn("send", err)


class TestCosOrdersFact(OrdersDeliveryCase):
    """The Chief of Staff's own orders reach it as a note that never wakes."""

    ORDERS = "- Answer permission prompts for read-only commands.\n- Anything about money goes to the owner.\n"

    def setUp(self):
        super().setUp()
        self.cos = "chief-of-staff"  # OrdersCase made it: a Chief of Staff with no charter

    def facts(self):
        self.world.engine.discover(self.world.clock.now())
        return [f for f in self.world.engine.collect_facts()[0] if f.kind == "orders" and f.key.startswith("orders:cos:")]

    def messages(self):
        return self.order_messages(self.cos)

    def test_it_is_found_by_role_and_the_chief_of_staff_has_no_charter(self):
        put_cos_orders(self, self.ORDERS)
        (found,) = self.facts()
        self.assertEqual((found.recipient, found.issue, found.repo, found.orders, found.batch),
                         (self.cos, None, None, True, False))
        self.assertEqual(found.summary, self.ORDERS.strip())
        digest = hashlib.sha256(self.ORDERS.strip().encode("utf-8")).hexdigest()[:8]
        self.assertEqual(found.key, "orders:cos:%s:start" % digest)

    def test_nobody_else_gets_it_and_the_charter_orders_are_as_they_were(self):
        put_cos_orders(self, self.ORDERS)
        self.run_pass()
        self.assertEqual(len(self.order_messages("orch")), 1)
        self.assertIn("approve deploys here", self.order_messages("orch")[0]["text"])
        self.assertNotIn("read-only", self.order_messages("orch")[0]["text"])
        self.assertEqual(self.order_messages("worker")[0]["keys"][0].split(":")[1], FAKE_REPO + "#1")

    def test_no_file_a_template_or_a_file_too_large_gives_no_note(self):
        self.assertEqual(self.facts(), [])
        put_cos_orders(self, sb.COS_ORDERS_TEMPLATE)
        self.assertEqual(self.facts(), [])
        put_cos_orders(self, "x" * 18000)
        self.assertEqual(self.facts(), [])
        loud = [f for f in self.world.engine.collect_facts()[0] if f.key.startswith("orders.unreadable:cos:")]
        self.assertTrue(len(loud) == 1 and "18000 bytes" in loud[0].summary)
        self.assertEqual([d["id"] for d in sb.derive_decisions(self.world.engine, self.world.clock.now())[0] if d["id"] == "order:cos-unreadable"], ["order:cos-unreadable"])
        self.run_pass()
        self.assertEqual(self.messages(), [])
        self.assertTrue([e for e in self.world.audit() if e["event"] == "orders.unreadable" and e["detail"].get("cos")])

    def test_it_arrives_once_at_start_as_a_note_with_the_owners_wording_and_wakes_nobody(self):
        put_cos_orders(self, self.ORDERS)
        self.run_pass()
        (note,) = self.messages()
        self.assertEqual((note["resume"], note["delivery"]), (False, "steer"))
        self.assertEqual(note["text"].splitlines(), [
            "[switchboard] standing orders for chief-of-staff (the owner's, to you):",
            "- Answer permission prompts for read-only commands.", "- Anything about money goes to the owner.",
            "These are the owner's standing orders to you. Answer for the owner only within their words; anything "
            "they do not name goes to the owner."])
        self.assertEqual(note["description"], "switchboard: standing orders for chief-of-staff")
        self.assertEqual(self.world.model_calls(self.cos), [])
        for _ in range(3):
            self.world.tick(10)
            self.run_pass()
        self.assertEqual(len(self.messages()), 1)

    def test_a_restart_repeats_nothing(self):
        put_cos_orders(self, self.ORDERS)
        self.run_pass()
        self.world.engine = self.world.new_engine()
        self.world.tick(20)
        self.run_pass()
        self.assertEqual(len(self.messages()), 1)

    def test_a_completed_compaction_sends_them_again_once(self):
        put_cos_orders(self, self.ORDERS)
        self.run_pass()
        self.world.v2.compact(self.world.sessions[self.cos])
        for _ in range(3):
            self.world.tick(5)
            self.run_pass()
        self.assertEqual(len(self.messages()), 2)

    def test_an_edit_of_the_file_sends_the_new_text_once_and_only_when_it_changed(self):
        put_cos_orders(self, self.ORDERS, mtime=1000)
        self.run_pass()
        put_cos_orders(self, self.ORDERS + "- Never merge in acme/web.\n", mtime=2000)
        self.world.tick(5)
        self.run_pass()
        self.world.tick(5)
        self.run_pass()
        messages = self.messages()
        self.assertEqual(len(messages), 2)
        self.assertIn("- Never merge in acme/web.", messages[1]["text"])
        put_cos_orders(self, self.ORDERS + "- Never merge in acme/web.\n", mtime=3000)  # touched, not changed
        self.world.tick(5)
        self.run_pass()
        self.assertEqual(len(self.messages()), 2, "the key is the text's hash, not the mtime")

    def test_the_start_only_fault_does_not_resend_after_a_compaction(self):
        os.environ[sb.FAULT_ENV] = "orders-start-only"
        put_cos_orders(self, self.ORDERS)
        self.run_pass()
        self.world.v2.compact(self.world.sessions[self.cos])
        self.world.tick(5)
        self.run_pass()
        self.assertEqual(len(self.messages()), 1)

    def test_the_orders_note_never_becomes_a_wake_when_unread(self):
        put_cos_orders(self, self.ORDERS)
        self.run_pass()
        self.world.tick(sb.DEFAULTS["engaged_minutes"] * 60 + 60)
        self.assertEqual(self.run_pass()["converted"], [])
        self.assertEqual(self.world.model_calls(self.cos), [])

    def test_there_is_one_delivery_path_for_both_kinds_of_orders(self):
        self.assertIn("orders_note", class_source_fn("compose"))
        self.assertEqual(len(re.findall(r"def orders_note", switchboard_source())), 1)


class TestHeldTop(DecisionsBase):
    """#604: a PR held for the owner opens with why, what changes (a Before | After table), an example and its questions; one check (held_defects)
    serves pr-explain --check and gate G6b. A Mermaid block in the top part fails; below it, nothing is judged."""
    OPEN = "MERGE: captain\nPLAN: https://example.test/acme/api/issues/9\nRationale: The order of 23 October says the owner decides only what might matter.\n\n"
    WHY = "## Why this needs you\n\nIt changes a credential path. The owner decides if it ships.\n\n"
    TABLE = ("## What changes for you\n\n| Before | After |\n|---|---|\n| You get two cards. | You get one card. |\n"
             "| You open a list. | The list opens itself. |\n| You retry by hand. | It retries once. |\n\n")
    EXAMPLE = "## Example\n\nToday a failed job sends two cards and a pointer.\nAfter, one card reads: job 4 failed, retried once.\n\n"
    QS = "## Questions for you\n\n1. Ship it now? Recommendation: yes.\n2. Keep the flag? Recommendation: no.\n\n"
    MERMAID = "```mermaid\nflowchart LR\n  A[\"Change\"] --> B[\"Owner\"]\n```\n\n"
    TOP = WHY + TABLE + EXAMPLE + QS
    GOOD = TOP + "## For reviewers (technical)\n\n" + MERMAID + "| a | b | c |\n|---|---|---|\n" + "| 1 | 2 | 3 |\n" * 6

    def defects(self, body):
        return sb.held_defects(body)

    def named(self, found, word):
        return sum(word in d for d in found)

    def test_a_complete_top_is_ok(self):                                                                    # S1
        self.assertEqual(self.defects(self.OPEN + self.TOP), [])

    def test_the_why_section_is_one_to_three_sentences_and_no_placeholder(self):                           # S2
        for why in ("", "## Why this needs you\n\nOne. Two. Three. Four. Five.\n\n", "## Why this needs you\n\n<one to three sentences: the hold reason>\n\n"):
            with self.subTest(why=why[:30]):
                found = self.defects(self.OPEN + why + self.TABLE + self.EXAMPLE + self.QS)
                self.assertEqual(self.named(found, "Why this needs you"), 1, found)
                self.assertEqual(len(found), 1, found)

    def test_the_table_needs_both_columns_and_two_to_four_rows(self):                                       # S3
        row = "| A sentence. | Another. |\n"
        for table in ("", "## What changes for you\n\n| Before | After |\n|---|---|\n" + row + "\n",
                      "## What changes for you\n\n| Before | After |\n|---|---|\n" + row * 6 + "\n",
                      "## What changes for you\n\n| Before | Later |\n|---|---|\n" + row * 3 + "\n"):
            with self.subTest(table=table[:60]):
                found = self.defects(self.OPEN + self.WHY + table + self.EXAMPLE + self.QS)
                self.assertEqual((self.named(found, "table"), len(found)), (1, 1), found)

    def test_the_table_is_read_by_header_name_and_each_defect_is_named(self):                               # 1082
        def run(lines):
            return self.defects(self.OPEN + self.WHY + "## What changes for you\n\n" + "\n".join(lines) + "\n\n" + self.EXAMPLE + self.QS)
        a, b, c, d = "The first old thing.", "The first new thing.", "The second old thing.", "The second new thing."
        ok3 = ["| What | Before | After |", "|---|---|---|", "| Some topic here | %s | %s |" % (a, b), "| Other topic here | %s | %s |" % (c, d)]
        self.assertEqual(run(ok3), [])
        ok4 = ["| After | Note | BEFORE | What |", "|---|---|---|---|", "| %s | n/a | %s | x |" % (b, a), "| %s | n/a | %s | y |" % (d, c)]
        self.assertEqual(run(ok4), [])
        two = ["| Before | After |", "|---|---|", "| %s | %s |" % (a, b), "| %s | %s |" % (c, d)]
        cases = [
            (["| What | After |", "|---|---|", "| x | %s |" % b] * 1 + ["| y | %s |" % d], "no Before column"),
            (["| What | Before |", "|---|---|", "| x | %s |" % a, "| y | %s |" % c], "no After column"),
            ([two[0], two[2], two[3]], "no separator row"),
            (two[:2], "no data row"),
            (["| What | Before | After | Before |", "|---|---|---|---|", "| x | %s | %s | %s |" % (a, b, a), "| y | %s | %s | %s |" % (c, d, c)], "duplicate Before column"),
            (["| What | Before | After | After |", "|---|---|---|---|", "| x | %s | %s | %s |" % (a, b, b), "| y | %s | %s | %s |" % (c, d, d)], "duplicate After column"),
            (ok3[:3] + ["| only | %s |" % c], "every table cell"),
            (["| What | Before | After |", "|---|---|", ok3[2], ok3[3]], "separator row has 2 columns, the header has 3"),
            (["| Before | After |", "|---|---|---|", two[2], two[3]], "separator row has 3 columns, the header has 2"),
            (ok3[:2] + ["| | | |", ok3[3]], "every table cell"),
            (["```"] + ok3 + ["```"], "inside a code fence"),
        ]
        for lines, text in cases:
            with self.subTest(text=text):
                found = run(lines)
                self.assertEqual(len(found), 1, found)
                self.assertIn(text, found[0])

    def test_before_equal_to_after_is_accepted_and_a_dropped_length_check_is_caught(self):                  # 1082
        # The ask only requires the two named columns and plain sentences; it does not forbid a row whose Before and After match.
        same = "The same plain sentence."
        rows = ["| Before | After |", "|---|---|", "| %s | %s |" % (same, same), "| %s | %s |" % (same, same)]
        body = self.OPEN + self.WHY + "## What changes for you\n\n" + "\n".join(rows) + "\n\n" + self.EXAMPLE + self.QS
        self.assertEqual(self.defects(body), [])
        import inspect
        src = inspect.getsource(sb._held_defects)
        mutant_src = src.replace("has_sep = sep_cells and len(rows[1]) == len(head)", "has_sep = sep_cells")
        self.assertNotEqual(src, mutant_src)
        ns = dict(vars(sb))
        exec(mutant_src, ns)
        bad = self.OPEN + self.WHY + "## What changes for you\n\n| What | Before | After |\n|---|---|\n| x | %s | %s |\n| y | %s | %s |\n\n" % (same, same, same, same) + self.EXAMPLE + self.QS
        self.assertTrue(any("separator row has 2" in d for d in self.defects(bad)))
        self.assertFalse(any("separator row has 2" in d for d in ns["_held_defects"](bad)))

    def test_the_example_must_be_there_and_not_empty(self):                                                 # S4
        for example in ("", "## Example\n\n"):
            found = self.defects(self.OPEN + self.WHY + self.TABLE + example + self.QS)
            self.assertEqual((self.named(found, "Example"), len(found)), (1, 1), found)

    def test_a_mermaid_block_fails_in_the_top_and_is_not_judged_below(self):                                # S5, U2
        top = self.OPEN + self.WHY + self.TABLE + self.EXAMPLE + self.MERMAID + self.QS
        found = self.defects(top)
        self.assertEqual((self.named(found, "diagram"), len(found)), (1, 1), found)
        self.assertEqual(self.defects(self.OPEN + self.GOOD), [])

    def test_questions_numbered_none_or_missing(self):                                                      # S6
        qs = "## Questions for you\n\n1. A? Recommendation: yes.\n2. B?\n3. C? Recommendation: no.\n"
        self.assertEqual(self.defects(self.OPEN + self.WHY + self.TABLE + self.EXAMPLE + qs), ["question 2 has no `Recommendation:`"])
        for none in ("Questions: none (clear to merge on your word).", "Questions: none", "Questions: none (clear to merge on your word, after #12)"):
            self.assertEqual(self.defects(self.OPEN + self.WHY + self.TABLE + self.EXAMPLE + "## Questions for you\n\n" + none + "\n"), [], none)
        found = self.defects(self.OPEN + self.WHY + self.TABLE + self.EXAMPLE)
        self.assertEqual(self.named(found, "Questions for you"), 1, found)

    def test_the_order_and_an_image_in_the_top(self):                                                       # S7
        found = self.defects(self.OPEN + self.QS + self.EXAMPLE + self.TABLE + self.WHY)
        self.assertEqual((self.named(found, "order"), len(found)), (1, 1), found)
        image = "![the real card, after](https://example.test/card.png)\n\n"
        self.assertEqual(self.defects(self.OPEN + self.WHY + self.TABLE + self.EXAMPLE + image + self.QS), [])

    def test_a_pr_that_is_not_held_is_not_read_by_the_gate(self):                                           # S8
        reads = []
        report = sb.plan_ledger.evaluate_gates(None, [], None, {"head": "a" * 40, "captain": False, "held_check": lambda: reads.append(1) or ["x"]}, "acme/api#1")
        row = next(r for r in report["gates"] if r["gate"] == "G6b")
        self.assertEqual((row["status"], reads), ("n/a", []))
        held = sb.plan_ledger.evaluate_gates(None, [], None, {"head": "a" * 40, "captain": True, "held_check": lambda: ["no table"]}, "acme/api#1")
        self.assertEqual(next(r for r in held["gates"] if r["gate"] == "G6b")["missing"], ["no table"])

    def test_a_hold_label_alone_or_a_floor_hold_makes_the_gate_judge_and_a_missing_check_fails_closed(self):
        facts = {"head": "a" * 40, "captain": False, "holds": ["security"], "held_check": lambda: ["no table"]}
        row = lambda f: next(r for r in sb.plan_ledger.evaluate_gates(None, [], None, f, "acme/api#1")["gates"] if r["gate"] == "G6b")
        self.assertEqual(row(facts)["status"], "missing")
        floor = {"head": "a" * 40, "captain": False, "floor": {"decision": "hold", "cleared": False, "reasons": []}, "held_check": lambda: []}
        self.assertEqual(row(floor)["status"], "ok")
        self.assertEqual(row({"head": "a" * 40, "captain": True})["status"], "missing")

    def test_headings_inside_a_code_fence_or_comment_do_not_count(self):
        fenced = self.OPEN + "```text\n" + self.TOP + "```\n"
        found = self.defects(fenced)
        for part in ("Why this needs you", "What changes for you", "Example", "Questions for you"):
            self.assertTrue(any(part in d for d in found), (part, found))
        found = self.defects(self.OPEN + "~~~~\n" + self.TOP)   # an unclosed fence runs to the end
        self.assertGreaterEqual(len(found), 4, found)
        found = self.defects(self.OPEN + "<!--\n" + self.TOP + "-->\n")
        self.assertGreaterEqual(len(found), 4, found)

    def test_every_spelling_of_a_mermaid_fence_in_the_top_fails_and_below_it_does_not(self):
        graph = "flowchart LR\n  A[\"x\"] --> B[\"y\"]\n"
        for opener, closer in (("```mermaid", "```"), ("```Mermaid", "```"), ("```  MERMAID", "```"), ("```mermaid title=\"flow\"", "```"),
                               ("````mermaid", "````"), ("~~~mermaid", "~~~"), ("   ```mermaid", "   ```")):
            with self.subTest(opener=opener):
                body = self.OPEN + self.WHY + self.TABLE + self.EXAMPLE + opener + "\n" + graph + closer + "\n\n" + self.QS
                found = self.defects(body)
                self.assertEqual((self.named(found, "diagram"), len(found)), (1, 1), found)
                below = self.OPEN + self.TOP + "## For reviewers\n\n" + opener + "\n" + graph + closer + "\n"
                self.assertEqual(self.defects(below), [])
        pre = self.OPEN + self.WHY + self.TABLE + self.EXAMPLE + '<pre class="mermaid">\nflowchart LR\n</pre>\n\n' + self.QS
        self.assertEqual(self.named(self.defects(pre), "diagram"), 1)

    def test_placeholder_cells_and_a_thin_example_fail(self):
        for cell in ("...", "---", "", "<before>", "a b"):
            table = ("## What changes for you\n\n| Before | After |\n|---|---|\n| %s | You get one card. |\n| You open a list. | It opens itself. |\n\n" % cell)
            found = self.defects(self.OPEN + self.WHY + table + self.EXAMPLE + self.QS)
            self.assertEqual((self.named(found, "table"), len(found)), (1, 1), (cell, found))
        found = self.defects(self.OPEN + self.WHY + self.TABLE + "## Example\n\nIt works.\n\n" + self.QS)
        self.assertEqual((self.named(found, "Example"), len(found)), (1, 1), found)

    def test_a_pathological_64kb_body_is_judged_quickly_and_a_longer_one_is_not_read(self):
        for unit in ("<", "<pre ", "```", "<pre class=", "`", "<!--"):
            body = self.OPEN + unit * (64000 // len(unit))
            started = time.monotonic()
            found = self.defects(body)
            self.assertLess(time.monotonic() - started, 2.0, "64 KB of %r" % unit)   # a generous bound: it takes milliseconds
            self.assertTrue(found)
        self.assertIn("longer than", self.defects(self.OPEN + self.TOP + "x" * 70001)[0])

    def test_a_pre_mermaid_tag_fails_in_the_top_however_long_its_attributes_or_spelled(self):
        def top_with(tag):
            return self.OPEN + self.WHY + self.TABLE + self.EXAMPLE + self.QS + tag + "\n"   # in the top part, after the questions
        for n in (250, 1000, 60000):
            tag = '<pre data-x="%s" class=mermaid>' % ("a" * n)
            found = self.defects(top_with(tag))
            self.assertEqual((self.named(found, "diagram"), len(found)), (1, 1), (n, found))
        for tag in ('<pre data-x=">" class=mermaid>', "<pre title='a > b' class='mermaid'>"):
            self.assertEqual(self.named(self.defects(top_with(tag)), "diagram"), 1, tag)
        for tag in ("<pre class='a mermaid b'>", '<PRE CLASS="MERMAID">', "<pre  class = mermaid >"):
            self.assertEqual(self.named(self.defects(top_with(tag)), "diagram"), 1, tag)
        for tag in ('<pre class="code">', "<pre>", "<preview class=mermaid>"):
            self.assertEqual(self.defects(top_with(tag)), [], tag)
        started = time.monotonic()
        found = self.defects(top_with("<pre " + "x" * 60000))   # never closed: it cannot be judged, so it fails
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertEqual(self.named(found, "diagram"), 1)

    def within(self, seconds, fn, *args):
        """Run fn(*args) with a hard alarm: a hang fails the test instead of hanging the suite."""
        def boom(signum, frame):
            raise AssertionError("did not finish in %d s (a hang)" % seconds)
        old = signal.signal(signal.SIGALRM, boom)
        signal.alarm(seconds)
        try:
            return fn(*args)
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, old)

    def test_unicode_case_folding_cannot_hang_or_hide_a_mermaid_pre(self):
        dotted = "\u0130"
        for n in (1, 2, 50, 2000):
            body = self.OPEN + self.WHY + self.TABLE + self.EXAMPLE + self.QS + (dotted * n + "<PRE class=mermaid>") + "\n"
            found = self.within(5, self.defects, body)
            self.assertEqual(self.named(found, "diagram"), 1, (n, found))   # still found: folding is ASCII-only, the length never changes
        self.assertTrue(self.within(5, self.defects, self.OPEN + dotted * 5000))   # a body of only U+0130 is judged (and fails)
        # ASCII-only folding: the Kelvin sign and the long s are NOT k or s, and a dotless i is not i, so these are not Mermaid
        for tag in ('<pre class="mermaid\u0131">', '<pre class="\u017fermaid">', '<pre class="code" data-k="\u212a">'):
            self.assertEqual(self.within(5, self.defects, self.OPEN + self.TOP + tag + "\n"), [], tag)
        # the real spellings still are
        self.assertEqual(self.named(self.within(5, self.defects, self.OPEN + self.TOP + "<PrE ClAsS='MeRmAiD'>\n"), "diagram"), 1)
        self.assertEqual(self.named(self.within(5, self.defects, self.OPEN + self.TOP + "```MERMAID\nx\n```\n"), "diagram"), 1)

    def test_a_fuzz_of_random_unicode_bodies_never_hangs_or_crashes(self):
        import random
        rng = random.Random(604)
        alphabet = ["\u0130", "\u212a", "\u017f", "\u0131", "<", ">", "pre", "PRE", "class=", "mermaid", "'", '"', "`", "```", "~~~", "|", "\n", " ", "#", "## ", "<!--", "-->", "I", "i", "K", "s", "\u00e9", "\U0001f600", "1.", "Recommendation:"]
        def run():
            for _ in range(20000):
                body = self.OPEN + "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 60)))
                self.assertIsInstance(sb.held_defects(body), list)
        self.within(60, run)

    def test_none_line_variants_and_hostile_runs_are_judged_quickly(self):
        for line, ok in (("Questions: none", True), ("Questions: none.", True), ("Questions: none (clear to merge on your word).", True),
                         ("Questions: none (a) (b)", True), ("Questions: none (open", False), ("Questions: nonexistent", False), ("Questions: none x", False)):
            body = self.OPEN + self.WHY + self.TABLE + self.EXAMPLE + "## Questions for you\n\n" + line + "\n"
            self.assertEqual(self.defects(body) == [], ok, line)
        for hostile in ("Questions: none" + " " * 60000 + "x", "Questions: none (" * 4000, "Questions: none" + "\t" * 60000 + "x", "<!--" * 17000, "<!---->" * 9000):
            started = time.monotonic()
            self.assertTrue(self.within(5, self.defects, self.OPEN + hostile))
            self.assertLess(time.monotonic() - started, 2.0, hostile[:20])   # a wide margin: it takes milliseconds; the alarm above catches a hang

    def test_an_exhausted_step_budget_makes_the_body_unreadable(self):
        with mock.patch.object(sb, "_held_steps", return_value=[0]):
            found = sb.held_defects(self.OPEN + self.TOP + "<!-- a -->\n")
        self.assertEqual((len(found), "unreadable" in found[0]), (1, True))

    def test_html_whitespace_around_the_class_attribute_is_all_five_characters(self):
        def top_with(tag):
            return self.OPEN + self.TOP + tag + "\n"
        for tag in ("<pre class\f=mermaid>", "<pre class\r=mermaid>", "<pre class=\fmermaid>", '<pre class = "mermaid">', "<pre class\t\n=mermaid>",
                    '<pre class="x\fmermaid\ry">', "<pre\fclass=mermaid>", "<pre\rclass='mermaid'>"):
            found = self.within(5, self.defects, top_with(tag))
            self.assertEqual(self.named(found, "diagram"), 1, repr(tag))
        # NOT HTML whitespace: a vertical tab and a no-break space make another attribute name or token, so these are not Mermaid
        for tag in ("<pre class\x0b=mermaid>", "<pre class\u00a0=mermaid>", '<pre class="x\u00a0mermaid">', '<pre class="\x0bmermaid">'):
            self.assertEqual(self.within(5, self.defects, top_with(tag)), [], repr(tag))

    def test_underscore_only_cells_fail(self):
        table = ("## What changes for you\n\n| Before | After |\n|---|---|\n| ___ | You get one card. |\n| You open a list. | It opens itself. |\n\n")
        found = self.defects(self.OPEN + self.WHY + table + self.EXAMPLE + self.QS)
        self.assertEqual((self.named(found, "table"), len(found)), (1, 1), found)

    def test_a_body_the_check_cannot_read_fails(self):
        with mock.patch.object(sb, "_held_defects", side_effect=RuntimeError("boom")):
            found = sb.held_defects(self.OPEN + self.TOP)
        self.assertEqual((len(found), "unreadable" in found[0]), (1, True))

    def test_a_hash_line_inside_a_fence_does_not_end_the_top(self):
        example = "## Example\n\nA command:\n\n```text\n# a comment line\n```\n\nIt prints one card.\n\n"
        self.assertEqual(self.defects(self.OPEN + self.WHY + self.TABLE + example + self.QS), [])

    def test_the_three_files_name_the_parts_in_order_and_put_mermaid_below(self):                           # S9
        for rel in ("skills/fleet-explainer/SKILL.md", ".github/pull_request_template.md", "skills/fleet-coordination/SKILL.md"):
            text = (REPO / rel).read_text()
            why = text.index("Why this needs you")
            at = [why] + [text.index(n, why) for n in ("What changes for you", "Example", "Questions for you")]
            self.assertEqual(at, sorted(at), rel)
            self.assertIn("optional", text[why:].lower(), rel)
            self.assertRegex(text[why:], r"Mermaid[^\n]*below|below[^\n]*Mermaid", rel)

    def test_the_block_sits_after_the_opening_lines_for_both_readers(self):                                 # S10
        body = self.OPEN + self.GOOD
        self.assertEqual(sb.pr_marker(body), "captain")
        self.assertEqual(sb.plan_ledger.PLAN_LINK_RE.search(body).group(1), "https://example.test/acme/api/issues/9")

    def test_a_top_v2_with_the_explainer_block_and_mermaid_below_passes_both_checks(self):
        block = sb.explainer_block("old", "new")
        body = sb.explainer_insert(self.OPEN + self.TOP + "## For reviewers (technical)\n\ntext\n", block) + "\n## How it flows\n\n```mermaid\nflowchart LR\n  A[\"Request\"] --> B[\"Gate\"]\n```\n"
        self.assertEqual(self.defects(body), [])
        self.assertEqual(sb.explainer_defects(body), [])
        self.assertLess(body.index("## Questions for you"), body.index(sb.EXPLAINER_BEGIN))


class TestHeldSummaryFlowchart(unittest.TestCase):
    """#687: a held PR body that holds the generated summary flowchart (a Mermaid fence whose boxes are Changes:, Touches:, Irreversible:, Risk:) ANYWHERE is refused
    by the held-body check (gate G6b and `pr-explain --check`), naming it; a data-flow diagram below the top passes. The detector is one pass under a step budget."""
    SUMMARY = ('```mermaid\nflowchart LR\n  A["Changes: Add the parser"] --> B["Touches: bin 2, docs 1 (4 files)"]\n  B --> C["Irreversible: nothing"]\n'
               '  C --> D["Risk: not rated yet"]\n```\n')
    DATAFLOW = '```mermaid\nflowchart LR\n  A["Request"] --> B["Gate"]\n  B --> C["Ledger"]\n```\n'
    TECH = "## For reviewers (technical)\n\n"

    def defects(self, body):
        return sb.held_defects(body)

    def flow(self, found):
        return [d for d in found if "generated summary flowchart" in d]

    def test_s3_the_summary_flowchart_is_refused_in_the_top_below_it_and_inside_the_explainer_markers_naming_it(self):
        top = self.SUMMARY.replace("```mermaid", "~~~mermaid").replace("```", "~~~")
        block = sb.explainer_block("old", "new")
        cases = (("top", TestHeldTop.OPEN + self.SUMMARY + TestHeldTop.TOP),
                 ("below the top", TestHeldTop.OPEN + TestHeldTop.TOP + self.TECH + self.SUMMARY),
                 ("inside the explainer markers", sb.explainer_insert(TestHeldTop.OPEN + TestHeldTop.TOP + self.TECH + "text\n", block.replace(sb.EXPLAINER_END, self.SUMMARY + sb.EXPLAINER_END))),
                 ("a tilde fence", TestHeldTop.OPEN + TestHeldTop.TOP + self.TECH + top),
                 ("a four backtick fence", TestHeldTop.OPEN + TestHeldTop.TOP + self.TECH + self.SUMMARY.replace("```", "````")),
                 ("an indented fence", TestHeldTop.OPEN + TestHeldTop.TOP + self.TECH + self.SUMMARY.replace("```mermaid", "   ```mermaid")),
                 ("a fence in a blockquote", TestHeldTop.OPEN + TestHeldTop.TOP + self.TECH + "".join("> " + l + "\n" for l in self.SUMMARY.splitlines())),
                 ("a fence in a list item", TestHeldTop.OPEN + TestHeldTop.TOP + self.TECH + "- an item\n" + "".join("  " + l + "\n" for l in self.SUMMARY.splitlines())),
                 ("a fence opened on the bullet line", TestHeldTop.OPEN + TestHeldTop.TOP + self.TECH + "- " + self.SUMMARY),
                 ("a fence opened on a numbered line", TestHeldTop.OPEN + TestHeldTop.TOP + self.TECH + "1. " + self.SUMMARY),
                 ("nested markers", TestHeldTop.OPEN + TestHeldTop.TOP + self.TECH + "- > " + self.SUMMARY),
                 ("behind a decoy fence", TestHeldTop.OPEN + TestHeldTop.TOP + self.TECH + "    ````\n" + self.SUMMARY),
                 ("CR-only line breaks", TestHeldTop.OPEN + TestHeldTop.TOP + self.TECH.replace("\n", "\r") + self.SUMMARY.replace("\n", "\r")),
                 ("an unclosed fence", TestHeldTop.OPEN + TestHeldTop.TOP + self.TECH + self.SUMMARY.rsplit("```", 1)[0]))
        for name, body in cases:
            with self.subTest(case=name):
                found = self.defects(body)
                self.assertEqual(len(self.flow(found)), 1, found)
                self.assertIn("Changes:", self.flow(found)[0])
        self.assertEqual(self.defects(TestHeldTop.OPEN + TestHeldTop.TOP + self.TECH + "text\n"), [], "the same body without it is clean")

    def test_s4_a_data_flow_diagram_below_the_top_passes_and_so_does_a_body_that_only_names_the_labels_in_prose(self):
        body = TestHeldTop.OPEN + TestHeldTop.TOP + self.TECH + self.DATAFLOW
        self.assertEqual(self.defects(body), [])
        prose = TestHeldTop.OPEN + TestHeldTop.TOP + self.TECH + "The old box read Changes: x, Touches: y, Irreversible: z, Risk: w.\n"
        self.assertEqual(self.defects(prose), [])
        split = self.SUMMARY.replace("  C --> D", "```\n\n```mermaid\n  C --> D")   # the four labels across two fences are not one flowchart
        self.assertEqual(self.flow(self.defects(TestHeldTop.OPEN + TestHeldTop.TOP + self.TECH + split)), [])
        self.assertEqual(self.flow(self.defects(TestHeldTop.OPEN + TestHeldTop.TOP + self.TECH + self.SUMMARY.replace("Risk", "Danger"))), [])

    def test_the_detector_reads_each_fence_form_and_ignores_the_rest(self):
        found = sb.summary_flowchart_found
        self.assertTrue(found(self.SUMMARY))
        self.assertTrue(found(self.SUMMARY.replace("Changes", "CHANGES")))
        self.assertFalse(found(self.DATAFLOW))
        self.assertFalse(found(self.SUMMARY.replace("```mermaid", "```text")))
        self.assertFalse(found(self.SUMMARY.replace("```mermaid", "```python")))
        self.assertFalse(found(self.SUMMARY.replace("```mermaid", "```mermaid `x`")), "a backtick opener whose info string has a backtick is not a fence")
        self.assertTrue(found(self.SUMMARY.replace("```", "````")), "a four backtick fence closed by four")
        self.assertTrue(found(self.SUMMARY.replace("```mermaid", "````mermaid", 1)), "closed by a shorter fence: it stays open to the end, and an open fence counts")
        self.assertTrue(found(self.SUMMARY.replace("```mermaid", "~~~mermaid", 1)), "closed by another character: it stays open to the end, and an open fence counts")
        self.assertTrue(found(self.SUMMARY.replace("\n```\n", "\n``` text\n")), "a closing line carrying text does not close it: open to the end counts")
        self.assertFalse(found(""))
        self.assertFalse(found(None))

    def test_s5_a_64_kb_body_of_repeated_labels_and_fences_is_judged_in_well_under_half_a_second_and_by_a_step_budget(self):
        unit = '```mermaid\n["Changes: ["Touches: ["Irreversible: ' + "\u0130\u212a" * 20 + '\n'
        body = (unit * 400 + "[" * 20000 + ("```\n" + '"Risk:' * 5) * 2000)[:65536]
        self.assertEqual(len(body), 65536)
        def best(call):   # the plan's bound (S5: under 0.5 s) on the best of three runs, so a loaded runner's one slow run is not a failure
            took = []
            for _ in range(3):
                begun = time.time()
                call()
                took.append(time.time() - begun)
            return min(took)
        self.assertTrue(any("generated summary flowchart" in d for d in self.defects(TestHeldTop.OPEN + body[:65000])), "the scan ran and found it")
        self.assertLess(best(lambda: self.defects(TestHeldTop.OPEN + body[:65000])), 0.5, "plan S5: a quadratic scan takes seconds on this body")
        self.assertTrue(sb.summary_flowchart_found(self.SUMMARY * 400))   # 64 KB of the real thing
        self.assertLess(best(lambda: sb.summary_flowchart_found(self.SUMMARY * 400)), 0.5)
        # by construction: the detector spends one step per line from a budget, so it cannot run on
        with mock.patch.object(sb, "_held_steps", return_value=[3]):
            with self.assertRaises(ValueError):
                sb.summary_flowchart_found("x\n" * 100)
            self.assertIn("could not be scanned", sb.explainer_defects("x\n" * 100)[-1], "a scan that cannot finish is a defect, never a raise")
        self.assertEqual(self.defects(TestHeldTop.OPEN + "x\n" * 40000)[0][:30], "the held PR's top is unreadabl")   # over the held cap: unreadable, never ok
        # a label past the 400 character cut of its line is not read; a body past 1 MB is cut
        padded = self.SUMMARY.replace('B["Touches', 'B["' + " " * sb._SUMMARY_LINE_MAX + 'Touches')
        self.assertFalse(sb.summary_flowchart_found(padded))
        self.assertFalse(sb.summary_flowchart_found("x" * sb._SUMMARY_BODY_MAX + "\n" + self.SUMMARY))

    def test_pr_explain_check_on_a_held_body_names_the_flowchart_on_one_line(self):
        """The combined path: the explainer check and the held check both see the flowchart, and the command prints it once."""
        pr = {"title": "t", "state": "OPEN", "labels": [{"name": "me:merge-captain"}], "files": [], "additions": 1, "deletions": 0, "changedFiles": 1,
              "body": TestHeldTop.OPEN + TestHeldTop.TOP + self.TECH + self.SUMMARY}
        with tempfile.TemporaryDirectory() as state, mock.patch.dict(os.environ, {"XDG_STATE_HOME": state}), \
                mock.patch.object(sb, "read_pr_json", return_value=pr), mock.patch.object(sb, "build_engine", return_value=(mock.Mock(), None, None)):
            with captured() as (out, err):
                code = sb.main(["pr-explain", "acme/api#7", "--check"])
        self.assertEqual(code, 1, out.getvalue() + err.getvalue())
        self.assertEqual(out.getvalue().count("generated summary flowchart"), 1, out.getvalue())

    def test_the_explainer_check_names_the_flowchart_once_with_or_without_a_block(self):
        self.assertEqual(sum("generated summary flowchart" in d for d in sb.explainer_defects(self.SUMMARY)), 1)
        block = sb.explainer_block("old", "new")
        self.assertEqual(sum("generated summary flowchart" in d for d in sb.explainer_defects(sb.explainer_insert(self.SUMMARY, block))), 1)


class TestPrExplainer(DecisionsBase):
    """#179 slice L6: the explainer block (a before and after why part on every PR, never a diagram: #687), printed by a read-only
    command and put in a description ONCE. `--check` fails a body that holds the generated summary flowchart."""
    FILES = [{"path": "bin/fleet-switchboard"}, {"path": "bin/test-switchboard"}, {"path": "docs/switchboard.md"}, {"path": "README.md"}]

    def setUp(self):
        super().setUp()
        self.calls = []
        self.pr = {"title": "Add the parser", "body": "PLAN: https://example.test/acme/api/issues/9\n\ncanon: n/a text only\n\nWhat it does.\n", "files": self.FILES, "labels": []}

    def cli(self, *argv):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})

        def route(args, **kw):
            if args[0] == FAKE_GH or args[0].endswith("gh"):
                self.calls.append(list(args))
                assert args[1:3] == ["pr", "view"], "pr-explain only reads: %r" % (args,)   # the read-only guarantee: a GET of the PR and nothing else
                return subprocess.CompletedProcess(args, 0, json.dumps(dict(self.pr, state="OPEN", additions=3, deletions=1, changedFiles=4)), "")
            return self.world.route(args, **kw)
        with captured() as (out, err):
            code = sb.main(list(argv), runner=route, now=self.world.clock.now)
        return code, out.getvalue(), err.getvalue()

    def captain(self):
        self.pr["labels"] = [{"name": "me:merge-captain"}]

    def test_an_ordinary_pr_gets_the_why_block_only_and_one_read_of_the_pr(self):
        code, out, err = self.cli("pr-explain", "acme/api#7", "--before", "a list showed nothing", "--after", "a list shows one agent")
        self.assertEqual(code, 0, err)
        self.assertNotIn("mermaid", out)
        self.assertIn("before: a list showed nothing", out)
        self.assertIn("after:  a list shows one agent", out)
        self.assertEqual(len(self.calls), 1, "one GET of the PR, nothing else")

    SUMMARY = ('```mermaid\nflowchart LR\n  A["Changes: Add the parser"] --> B["Touches: bin 2, docs 1 (4 files)"]\n  B --> C["Irreversible: nothing"]\n'
               '  C --> D["Risk: not rated yet"]\n```\n')
    DATAFLOW = '```mermaid\nflowchart LR\n  A["Request"] --> B["Gate"]\n  B --> C["Ledger"]\n```\n'

    def test_a_captain_pr_gets_the_same_block_and_never_a_diagram(self):
        self.captain()
        code, out, err = self.cli("pr-explain", "acme/api#7", "--before", "b", "--after", "a")
        self.assertEqual(code, 0, err)
        self.assertNotIn("mermaid", out.lower())
        self.assertNotIn("flowchart", out)
        self.assertIn("before: b", out)
        self.assertIn("after:  a", out)

    def test_the_diagram_arguments_are_gone(self):
        for flag in ("--irreversible", "--severity", "--probability", "--eliminated", "--captain"):
            with self.subTest(flag=flag):
                self.assertEqual(self.cli("pr-explain", "acme/api#7", flag, "x")[0], 2)

    def test_text_that_would_end_or_split_the_block_cannot_break_check(self):
        nasty = "ends <!-- pr-explainer:end --> early --> and ``` fences <!-- pr-explainer:begin --> here"
        block = sb.explainer_block(nasty, nasty)
        body = sb.explainer_insert("PLAN: https://example.test/1\n\ntext", block)
        self.assertEqual((body.count(sb.EXPLAINER_BEGIN), body.count(sb.EXPLAINER_END)), (1, 1))
        self.assertEqual(sb.explainer_defects(body), [])
        self.pr["body"] = body
        self.assertEqual(self.cli("pr-explain", "acme/api#7", "--check")[0], 0)
        code, out, err = self.cli("pr-explain", "acme/api#7", "--before", nasty, "--after", nasty)
        self.assertEqual((out.count(sb.EXPLAINER_BEGIN), out.count(sb.EXPLAINER_END)), (1, 1))

    def test_a_body_gets_at_most_one_block_however_often_it_is_inserted(self):
        block = sb.explainer_block("old", "new")
        body = self.pr["body"]
        once = sb.explainer_insert(body, block)
        twice = sb.explainer_insert(once, sb.explainer_block("old2", "new2"))
        thrice = sb.explainer_insert(twice, block)
        for text in (once, twice, thrice):
            self.assertEqual((text.count(sb.EXPLAINER_BEGIN), text.count(sb.EXPLAINER_END)), (1, 1))
        self.assertEqual(thrice, once, "inserting the same block again replaces it")
        self.assertIn("after:  new2", twice)
        self.assertNotIn("old2", thrice)
        # a body that somehow carries two blocks is repaired to one
        doubled = once + "\n" + once
        self.assertEqual(sb.explainer_insert(doubled, block).count(sb.EXPLAINER_BEGIN), 1)

    def test_the_block_goes_after_the_lines_a_body_opens_with_so_a_gate_still_reads_the_first_line(self):
        block = sb.explainer_block("b", "a")
        for body in (self.pr["body"], "MERGE: captain\n\nPLAN: https://example.test/1\n\ntext", "just text", ""):
            with self.subTest(body=body[:20]):
                new = sb.explainer_insert(body, block)
                self.assertIn("text" if "text" in body else "", new)
                if body.startswith(("PLAN:", "MERGE:")):   # a body that opens with a gate line keeps it first, the block right after the header lines
                    self.assertEqual(new.split("\n")[0], body.split("\n")[0])
                    self.assertLess(new.index(body.split("\n")[0]), new.index(sb.EXPLAINER_BEGIN))
                else:   # no header lines: the block opens the body
                    self.assertEqual(new.split("\n")[0], sb.EXPLAINER_BEGIN)

    def test_body_file_prints_the_whole_new_body_with_the_block_in_once(self):
        path = self.world.state.parent / "body.md"
        path.write_text(self.pr["body"])
        for _ in range(2):   # running it on its own output changes nothing more
            code, out, err = self.cli("pr-explain", "acme/api#7", "--before", "b", "--after", "a", "--body-file", str(path))
            self.assertEqual(code, 0, err)
            self.assertEqual(out.count(sb.EXPLAINER_BEGIN), 1)
            self.assertTrue(out.startswith("PLAN: https://example.test/acme/api/issues/9"))
            path.write_text(out)
        self.assertEqual(self.calls[0], self.calls[1])

    def test_check_judges_the_description_the_pr_has(self):
        block = sb.explainer_block("old", "new")
        self.pr["body"] = sb.explainer_insert(self.pr["body"], block)
        code, out, err = self.cli("pr-explain", "acme/api#7", "--check")
        self.assertEqual((code, out.strip()), (0, "explainer: PASS"))
        for body, want in ((self.PR_NONE, "0 explainer blocks"), (self.PR_TWO, "2 explainer blocks"),
                           (sb.explainer_insert("x", sb.explainer_block("old", "<what happens after>")), "placeholder"),
                           ("x\n" + sb.EXPLAINER_BEGIN + "\n```text\nbefore: only a before\n```\n" + sb.EXPLAINER_END, "`after:` line")):
            with self.subTest(want=want):
                self.pr["body"] = body
                code, out, err = self.cli("pr-explain", "acme/api#7", "--check")
                self.assertEqual(code, 1)
                self.assertIn(want, out)
        self.captain()   # a captain PR needs no diagram either: the same body passes
        self.pr["body"] = sb.explainer_insert("x", block)
        code, out, err = self.cli("pr-explain", "acme/api#7", "--check")
        self.assertEqual(code, 1, out)   # a held (captain) PR also needs why, its table, an example and its questions (TestHeldTop)
        self.pr["body"] = sb.explainer_insert("Rationale: The order of 23 October says the owner decides only what might matter.\n\n" + TestHeldTop.TOP + "## For reviewers\n", block)
        self.assertEqual(self.cli("pr-explain", "acme/api#7", "--check")[0], 0)
        self.pr["body"] = sb.explainer_insert("Rationale: The order of 23 October says the owner decides only what might matter.\n\n" + TestHeldTop.TOP + "## For reviewers\n", block) + "\n" + self.DATAFLOW
        self.assertEqual(self.cli("pr-explain", "acme/api#7", "--check")[0], 0, "a data-flow diagram below the top is allowed")

    def test_check_accepts_a_body_without_a_diagram_and_one_with_a_data_flow_diagram_and_fails_the_summary_flowchart_anywhere(self):
        block = sb.explainer_block("old", "new")
        plain = sb.explainer_insert(self.pr["body"], block)
        cases = ((plain, 0, ""), (plain + "\n## How it flows\n\n" + self.DATAFLOW, 0, ""),
                 (self.SUMMARY + plain, 1, "generated summary flowchart"),   # at the top
                 (plain + "\n" + self.SUMMARY, 1, "generated summary flowchart"),   # below the top
                 (sb.explainer_insert(self.pr["body"], block.replace(sb.EXPLAINER_END, self.SUMMARY + sb.EXPLAINER_END)), 1, "generated summary flowchart"))   # inside the markers
        for body, want_code, want in cases:
            with self.subTest(want=want, head=body[:30]):
                self.pr["body"] = body
                code, out, err = self.cli("pr-explain", "acme/api#7", "--check")
                self.assertEqual(code, want_code, out)
                self.assertIn(want, out)
                if want_code:
                    self.assertIn("Changes:", out)

    def test_the_summary_flowchart_detector_reads_a_mermaid_fence_with_the_four_labels_only(self):
        self.assertTrue(sb.summary_flowchart_found(self.SUMMARY))
        self.assertTrue(sb.summary_flowchart_found(self.SUMMARY.replace("```\n", "")))   # an unclosed fence still counts
        self.assertTrue(sb.summary_flowchart_found(self.SUMMARY.replace("Changes", "CHANGES")))
        self.assertFalse(sb.summary_flowchart_found(self.DATAFLOW))
        self.assertFalse(sb.summary_flowchart_found("Changes: a, Touches: b, Irreversible: c, Risk: d in prose"))
        self.assertFalse(sb.summary_flowchart_found(self.SUMMARY.replace("```mermaid", "```text")))
        self.assertFalse(sb.summary_flowchart_found(self.SUMMARY.replace("Risk", "Danger")))
        self.assertFalse(sb.summary_flowchart_found(""))
        self.assertFalse(sb.summary_flowchart_found(None))

    def test_the_summary_flowchart_detector_is_bounded_by_its_cuts_not_by_a_clock(self):
        """Bounded and linear by construction: one pass over the lines, the body cut at 1 MB and each line at 400 characters. Shown by what is NOT seen past a cut."""
        fence = self.SUMMARY
        self.assertTrue(sb.summary_flowchart_found(fence * 400), "a 64 KB body made of the summary flowchart repeated is found")
        self.assertFalse(sb.summary_flowchart_found("x" * sb._SUMMARY_BODY_MAX + "\n" + fence), "past the 1 MB cut nothing is read")
        padded = fence.replace('B["Touches', 'B["' + " " * sb._SUMMARY_LINE_MAX + 'Touches')
        self.assertFalse(sb.summary_flowchart_found(padded), "past the 400 character cut of a line nothing is read")
        two = '```mermaid\nflowchart LR\n  A["Changes: a"] --> B["Touches: b"]\n```\n```mermaid\nflowchart LR\n  C["Irreversible: c"] --> D["Risk: d"]\n```\n'
        self.assertFalse(sb.summary_flowchart_found(two), "the four labels are read inside ONE fence")
        hostile = ('```mermaid\n["Changes: ["Touches: ["Irreversible: ' + "\u0130\u212a" * 20 + "\n") * 400 + "[" * 20000
        self.assertFalse(sb.summary_flowchart_found(hostile[:65536]))

    PR_NONE = "text only"
    PR_TWO = sb.EXPLAINER_BEGIN + "\n```text\nbefore: a\nafter:  b\n```\n" + sb.EXPLAINER_END + "\n" + sb.EXPLAINER_BEGIN + "\n```text\nbefore: a\nafter:  b\n```\n" + sb.EXPLAINER_END

    def test_the_skill_the_template_and_the_coordination_skill_each_say_a_diagram_is_for_data_flow_or_design_and_never_the_top(self):
        rule = "only where it shows data flow, system design or component design, never at the top of a body"
        for path in ("skills/fleet-explainer/SKILL.md", ".github/pull_request_template.md", "skills/fleet-coordination/SKILL.md"):
            with self.subTest(path=path):
                text = " ".join((REPO / path).read_text().split())
                self.assertEqual(text.count(rule), 1)
                self.assertNotRegex(text.lower(), r"infographic|captain prs only|flowchart of four")
        skill = (REPO / "skills" / "fleet-explainer" / "SKILL.md").read_text()
        self.assertNotIn("first in the block", skill)

    def test_a_pr_that_cannot_be_read_is_an_error_and_a_bad_reference_is_usage(self):
        self.assertEqual(self.cli("pr-explain", "not-a-pr")[0], 2)

    def test_the_skill_says_what_the_explainer_is_and_is_not(self):
        text = (REPO / "skills" / "fleet-explainer" / "SKILL.md").read_text()
        flat = " ".join(text.split())
        self.assertTrue(text.startswith("---\nname: fleet-explainer\ndescription: "))
        self.assertLessEqual(len(text.split()), 600, "the skill must be cheap to load")
        for phrase in ("is **not a reviewer**", "**read-only**", "**50-turn limit**", "fleet-switchboard pr-explain", "exactly two lines", "once", "No advice"):
            self.assertIn(phrase, flat)
        self.assertIn("fleet-explainer", sb.kit_skill_names(REPO))
        self.assertIn('ln -s "$PWD/skills/fleet-explainer"', (REPO / "INSTALL.md").read_text())


class TestMergeGateCommand(LedgerBase):
    """The command itself: read-only by default, `--check` for the shim, the owner's terminal and the chief of staff's logged waiver (`waive --gates MG`)."""

    def setUp(self):
        super().setUp()
        self.fake = FakeMergeGitHub(number=9, repo="acme/app")
        self.world.add_agent("cos", fleet={"role": "chief-of-staff"})
        self.extra_config = {"merge_gate": {"repos": {"acme/app": {}}}, "plan_gates": {"repos": {"acme/app": {"mode": "enforce"}}}}
        self.configure()
        self.pr.update(headRefOid=MG_HEAD)

    def route(self, argv, **kwargs):
        if argv[0] != FAKE_GH:
            return self.world.route(argv, **kwargs)
        if argv[1:3] == ["pr", "view"] and "headRefOid,baseRefName,state,isDraft,labels" not in argv and "reviews,headRefOid,reviewDecision" not in argv:
            return subprocess.CompletedProcess(argv, 0, json.dumps(self.pr), "")
        code, out, err = self.fake(argv[1:])
        return subprocess.CompletedProcess(argv, code, out, err)

    def test_the_default_form_prints_one_block_and_writes_nothing(self):
        before = sorted(p.name for p in self.world.state.rglob("*"))
        code, out, err = self.run_as("coder", "merge-gate", self.PR)
        self.assertEqual(code, 0, err)
        self.assertEqual(sum(1 for l in out.splitlines() if l.startswith("merge-gate ")), 1)
        self.assertIn("merge allowed now:        yes", out)
        self.assertEqual((self.fake.writes, sorted(p.name for p in self.world.state.rglob("*"))), ([], before))

    def test_the_shim_question_refuses_an_agent_without_a_pass_and_passes_the_owners_terminal_and_a_waiver(self):
        code, out, err = self.run_as("coder", "merge-gate", self.PR, "--check", "--json")
        self.assertEqual(code, 10)
        self.assertFalse(json.loads(out)["allowed"])
        code, out, err = self.run_as(None, "merge-gate", self.PR, "--check", "--json")
        self.assertEqual((code, json.loads(out)["reason"]), (0, "the owner's own terminal"))
        self.assertEqual(self.run_as("cos", "waive", self.PR, "--gates", "MG", "--reason", "the merge that fixes the red branch on main")[0], 0)
        code, out, err = self.run_as("coder", "merge-gate", self.PR, "--check", "--json")
        self.assertEqual((code, json.loads(out)["allowed"]), (0, True))
        self.fake.head = "c" * 40
        self.pr.update(headRefOid="c" * 40)
        self.assertEqual(self.run_as("coder", "merge-gate", self.PR, "--check", "--json")[0], 10, "a waiver is for the head it was logged at")

    def test_pass_takes_the_lock_for_the_caller_and_the_check_then_allows_and_release_frees_it(self):
        code, out, err = self.run_as("coder", "merge-gate", self.PR, "--pass")
        self.assertEqual(code, 0, err)
        code, out, err = self.run_as("coder", "merge-gate", self.PR, "--check", "--json")
        payload = json.loads(out)
        self.assertEqual((code, payload["allowed"], payload["locked"], payload["head"]), (0, True, True, MG_HEAD))
        self.assertEqual(self.run_as("other", "merge-gate", self.PR, "--check", "--json")[0], 10)
        self.assertEqual(self.run_as("coder", "merge-gate", self.PR, "--release")[0], 0)
        self.assertEqual(self.run_as("coder", "merge-gate", self.PR, "--check", "--json")[0], 10)

    def audit_lines(self, event):
        return [e for e in self.world.audit() if e["event"] == event]

    def test_pass_merge_does_the_pass_the_reread_and_one_squash_merge_in_this_process(self):
        code, out, err = self.run_as("coder", "merge-gate", self.PR, "--pass", "--merge")
        self.assertEqual(code, 0, err + out)
        self.assertEqual(self.fake.merges, [["pr", "merge", "9", "-R", "acme/app", "--squash", "--match-head-commit", MG_HEAD]])
        (line,) = self.audit_lines("merge_gate.pass_merge")
        self.assertEqual((line["subject"], line["detail"]["head"], line["detail"]["outcome"], line["detail"]["pass"]), (self.PR, MG_HEAD, "merged", "ok"))
        self.assertEqual(sorted(line["detail"]["reread"]), ["branch", "gates", "head", "labels", "reviews"])
        self.assertEqual(self.audit_lines("merge_gate.pass"), [])
        self.assertEqual(self.run_as("coder", "merge-gate", self.PR, "--check", "--json")[0], 10, "the lock is released")

    def test_a_blocking_review_refuses_the_merge_exit_10_releases_the_lock_and_audits_once(self):
        self.fake.blocking_review = True
        code, out, err = self.run_as("coder", "merge-gate", self.PR, "--pass", "--merge")
        self.assertEqual(code, 10, err + out)
        self.assertEqual(self.fake.merges, [])
        self.assertIn("reviewer-x", out)
        (line,) = self.audit_lines("merge_gate.pass_merge")
        self.assertEqual(line["detail"]["outcome"], "refused: blocking review")
        self.assertEqual(self.run_as("other", "merge-gate", self.PR, "--pass")[0], 0, "nobody holds the lock any more")

    def test_pass_without_merge_never_merges_and_audits_as_before(self):
        code, out, err = self.run_as("coder", "merge-gate", self.PR, "--pass")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.fake.merges, [])
        self.assertEqual((len(self.audit_lines("merge_gate.pass")), self.audit_lines("merge_gate.pass_merge")), (1, []))
        self.assertIn("gate passed for", out)

    def test_merge_without_pass_is_a_usage_error(self):
        self.assertNotEqual(self.run_as("coder", "merge-gate", self.PR, "--check", "--merge")[0], 0)
        self.assertEqual(self.fake.merges, [])

    def test_a_waiver_for_the_merge_gate_is_a_gate_the_waive_command_knows_and_gates_other_than_it_still_work(self):
        self.assertEqual(self.run_as("cos", "waive", self.PR, "--gates", "mg,G1", "--reason", "the merge that fixes the red branch on main")[0], 0)
        (entry,) = self.ledger()
        self.assertEqual(entry["gates"], ["MG", "G1"])
