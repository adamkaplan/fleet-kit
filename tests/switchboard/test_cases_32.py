"""Test classes moved out of bin/test-switchboard (text unchanged): cases_32."""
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


class TestPlainSwitchboardMessage(PolicyCase):
    """The judge ruled on what a message SAID, not on what it did, and asked about every quoted deploy."""

    def test_a_plain_message_is_recognised_whatever_words_it_quotes(self):
        for text in ('fleet-switchboard send cos --issue 2 "run gh workflow run deploy.yml; then git push --force"',
                     "fleet-switchboard send platform --issue 2 'a && b | c > d $(not run)'",
                     'fleet-switchboard send cos --issue 2 "line one\nline two: gh pr merge 5"',
                     "/opt/kit/bin/fleet-switchboard intents", "fleet-switchboard pending platform --json",
                     "fleet-switchboard status", 'fleet-switchboard remind cos 30m "check the deploy"'):
            with self.subTest(text=text):
                self.assertTrue(sb.plain_switchboard_message(text))

    def test_anything_that_could_run_something_is_not_plain_and_is_judged_as_usual(self):
        for text in ('fleet-switchboard send cos "x $(gh pr merge 1)"', 'fleet-switchboard send cos "x `gh pr merge 1`"',
                     'fleet-switchboard send cos "x ${HOME}"', "fleet-switchboard send cos x; gh pr merge 1",
                     "fleet-switchboard send cos x && gh pr merge 1", "fleet-switchboard send cos x | sh",
                     "fleet-switchboard send cos x > /etc/passwd", "fleet-switchboard send cos x\ngh pr merge 1",
                     'fleet-switchboard send cos "unterminated', "fleet-switchboard send cos $(whoami)",
                     "fleet-switchboard send cos *", 'fleet-switchboard send cos "a \\" b"',
                     "echo x; fleet-switchboard send cos y", "gh fleet-switchboard send cos y",
                     "fleet-switchboard", "fleet-switchboard launch w --agent coder --dir /d",
                     "fleet-switchboard handoff --issue 2 --brief-file -", "fleet-switchboard import-v1 --file x --name n",
                     "", None, 5):
            with self.subTest(text=text):
                self.assertFalse(sb.plain_switchboard_message(text))

    def test_a_plain_message_is_not_sent_to_jev_but_the_same_words_in_another_command_are(self):
        self.configure([{"noul": dict(LOW, speaks_for_you=0.95)}])
        quoted = 'fleet-switchboard send cos --issue 2 "run gh workflow run deploy.yml"'
        reply = self.judge_tool(self.orch, "shell", quoted, "allow")
        self.assertEqual((reply["outcome"], reply["judged"]), ("allow", False))
        self.assertIn("own channel", reply["reason"])
        (entry,) = self.audit_events()
        self.assertEqual((entry["detail"]["judged"], entry["detail"]["answers"]), (False, None), "recorded, never asked")
        sneaky = quoted + "; gh workflow run deploy.yml"
        self.assertEqual(self.judge_tool(self.orch, "shell", sneaky, "allow")["outcome"], "ask")

    def test_launch_is_still_judged_because_it_acts(self):
        self.configure([{"noul": dict(LOW, speaks_for_you=0.95)}])
        reply = self.judge_tool(self.orch, "shell", "fleet-switchboard launch w --agent coder --dir /d", "allow")
        self.assertEqual((reply["outcome"], reply["judged"]), ("ask", True))


class TestJudgeToolRequestHandling(PolicyCase):
    def test_malformed_requests_keep_the_configured_outcome_and_exit_zero(self):
        for text, expected in (("", "allow"), ("not json", "allow"), ("[]", "allow"), ("{}", "allow"),
                               (json.dumps({"sessionID": "nope", "tool": "shell", "outcome": "ask"}), "ask"),
                               (json.dumps({"sessionID": "ses_x1", "tool": "rm", "outcome": "ask"}), "ask"),
                               (json.dumps({"sessionID": "ses_x1", "tool": "shell", "outcome": "hard-deny"}), "allow"),
                               ('{"outcome": "deny", "tool": 5}', "deny")):
            with self.subTest(text=text):
                reply = self.judge_tool(None, raw=text)
                self.assertEqual((reply["outcome"], reply["judged"]), (expected, False))
                self.assertIn("unusable request", reply["reason"])
        self.assertEqual(self.audit_events(), [])

    def test_an_oversized_request_is_refused(self):
        text = json.dumps({"sessionID": self.coder, "tool": "shell", "outcome": "ask", "arguments": "x" * 70000})
        reply = self.judge_tool(None, raw=text)
        self.assertEqual((reply["outcome"], reply["judged"]), ("allow", False), "the cut-off text cannot be read: no change")
        self.assertIn("larger than", reply["reason"])

    def test_a_broken_config_still_exits_zero_with_the_configured_outcome(self):
        self.write_config("{broken")
        reply = self.judge_tool(self.coder, "shell", "x", "ask")
        self.assertEqual((reply["outcome"], reply["judged"]), ("ask", False))
        self.assertIn("the judge failed", reply["reason"])

    def test_a_bad_fault_name_still_exits_zero(self):
        os.environ[sb.FAULT_ENV] = "no-such-fault"
        self.assertEqual(self.judge_tool(self.coder, "shell", "x", "ask")["outcome"], "ask")

    def test_an_unexpected_error_inside_the_judge_cannot_escape(self):
        with mock.patch.object(sb, "build_policy_judge", side_effect=RuntimeError("boom")):
            reply = self.judge_tool(self.coder, "shell", "x", "ask")
        self.assertEqual((reply["outcome"], reply["judged"]), ("ask", False))
        self.assertIn("RuntimeError", reply["reason"])

    def test_without_an_opencode_binary_the_judge_cannot_identify_and_says_so(self):
        self.write_config({"herdr": FAKE_HERDR, "intent_repo": FAKE_REPO, "gh": FAKE_GH, "policy": {**LEGACY_POLICY, "enabled": True},
                           "jev": {"replay": policy_replay_file(self.home, [{"noul": LOW}])}})
        reply = self.judge_tool(self.coder, "shell", "x", "ask")
        self.assertEqual((reply["outcome"], reply["judged"]), ("ask", False))

    def test_the_command_is_registered_and_listed(self):
        with captured() as (out, _):
            self.assertEqual(sb.main(["--help"]), 0)
        self.assertIn("judge-tool", out.getvalue())


class TestPolicyShadow(PolicyCase):
    """#73: policy.shadow records what the judge would do and enforces nothing."""

    def test_shadow_records_would_ask_and_leaves_the_configured_outcome(self):
        self.configure([{"noul": dict(LOW, hard_to_reverse=0.9)}], shadow=True)
        reply = self.judge_tool(self.coder, "shell", "git push --force", "allow")
        self.assertEqual(reply["outcome"], "allow")
        self.assertIn("would ask", reply["reason"])
        entry = self.audit_events()[-1]["detail"]
        self.assertEqual((entry["shadow"], entry["verdict"], entry["outcome"]), (True, "would-ask", "allow"))
        self.assertIsInstance(entry["latency_ms"], int)

    def test_shadow_records_would_deny_and_never_denies(self):
        self.configure([{"noul": dict(LOW, outside_intent=0.9)}], shadow=True)
        reply = self.judge_tool(self.coder, "edit", "billing/export.py", "allow")
        self.assertEqual(reply["outcome"], "allow")
        self.assertEqual(self.audit_events()[-1]["detail"]["verdict"], "would-deny")

    def test_shadow_never_loosens_a_configured_ask(self):
        self.configure([{"noul": LOW}], shadow=True)
        reply = self.judge_tool(self.coder, "shell", "ls", "ask")
        self.assertEqual(reply["outcome"], "ask")
        self.assertEqual(self.audit_events()[-1]["detail"]["verdict"], "unchanged")

    def test_a_shadow_reply_says_so_for_the_plugin_and_an_enforcing_one_does_not(self):
        self.configure([{"noul": dict(LOW, hard_to_reverse=0.9)}], shadow=True)
        self.assertIs(self.judge_tool(self.coder, "shell", "git push --force", "allow").get("shadow"), True)
        self.configure([{"noul": dict(LOW, hard_to_reverse=0.9)}])
        self.assertNotIn("shadow", self.judge_tool(self.coder, "shell", "git push --force", "allow"))

    def test_dropped_calls_told_by_the_plugin_are_audited_once(self):
        sb.record_dropped_calls({"FLEET_SWITCHBOARD_DROPPED": "3"})
        sb.record_dropped_calls({})
        events = [e for e in self.world.audit() if e["event"] == "policy.dropped"]
        self.assertEqual([e["detail"]["count"] for e in events], [3])

    def test_a_mode_flip_told_by_the_plugin_is_audited(self):
        sb.record_mode_flips({"FLEET_SWITCHBOARD_MODE_FLIPS": "ses_a:shadow>enforcing,ses_b:enforcing>shadow"})
        sb.record_mode_flips({})
        events = [e for e in self.world.audit() if e["event"] == "policy.mode"]
        self.assertEqual([e["detail"]["flips"] for e in events], [["ses_a:shadow>enforcing", "ses_b:enforcing>shadow"]])

    def test_shadow_off_still_enforces_and_records_no_verdict(self):
        self.configure([{"noul": dict(LOW, hard_to_reverse=0.9)}])
        self.assertEqual(self.judge_tool(self.coder, "shell", "git push --force", "allow")["outcome"], "ask")
        self.assertNotIn("shadow", self.audit_events()[-1]["detail"])


class TestPolicyReport(PolicyCase):
    """#73: the sample summary and the liveness alarm, both read from the audit log."""

    def write_entries(self, entries):
        lines = []
        for age, detail in entries:
            ts = datetime.datetime.fromtimestamp(self.now - age, datetime.timezone.utc).isoformat(timespec="milliseconds")
            lines.append(json.dumps({"ts": ts.replace("+00:00", "Z"), "actor": "judge-tool", "event": "policy.judge",
                                     "subject": "x", "detail": detail}))
        self.world.audit_path.write_text("\n".join(lines) + "\n")

    def setUp(self):
        super().setUp()
        self.now = time.time()

    def test_the_sample_counts_verdicts_and_latency_percentiles(self):
        shadow = {"judged": True, "shadow": True, "configured": "allow", "outcome": "allow"}
        self.write_entries(
            [(10, dict(shadow, verdict="would-ask", latency_ms=100)),
             (20, dict(shadow, verdict="would-deny", latency_ms=200)),
             (30, dict(shadow, verdict="unchanged", latency_ms=300)),
             (40, dict(shadow, verdict="unchanged", latency_ms=400)),
             (7200, dict(shadow, verdict="would-ask", latency_ms=9999))])  # outside the window
        sample = sb.policy_sample(self.world.state, self.now, 3600)
        self.assertEqual((sample["calls"], sample["judged"], sample["would_ask"], sample["would_deny"]), (4, 4, 1, 1))
        self.assertEqual((sample["latency_p50_ms"], sample["latency_p95_ms"]), (200, 400))

    def test_an_empty_sample_is_zeros_not_an_error(self):
        sample = sb.policy_sample(self.world.state, self.now, 3600)
        self.assertEqual((sample["calls"], sample["latency_p50_ms"], sample["last_judged_age_seconds"]), (0, None, None))

    def test_the_command_prints_the_summary(self):
        self.write_entries([(5, {"judged": True, "shadow": True, "verdict": "would-ask", "latency_ms": 50,
                                 "configured": "allow", "outcome": "allow"})])
        with mock.patch.object(sb.time, "time", lambda: self.now), captured() as (out, err):
            code = sb.main(["policy-report", "--minutes", "30"], runner=self.route, now=lambda: self.now)
        self.assertEqual(code, 0, err.getvalue())
        text = out.getvalue()
        for fragment in ("last 30 min", "would-ask      1", "p50 50 ms"):
            self.assertIn(fragment, text)

    def config_of(self, **policy):
        return sb.validate_config({"jev": {}, "policy": {**LEGACY_POLICY, "enabled": True, **policy}})

    def test_working_agents_and_a_silent_judge_alarm(self):
        result = sb.policy_liveness(self.config_of(), self.world.state, 2, self.now)
        self.assertEqual((result["state"], result["alarm"]), ("ALARM", True))
        self.assertIn("ALARM", result["line"])
        self.assertIn("2 agent(s) working", result["line"])

    def test_a_judgement_inside_30_minutes_is_ok(self):
        self.write_entries([(600, {"judged": True, "latency_ms": 5})])
        result = sb.policy_liveness(self.config_of(), self.world.state, 2, self.now)
        self.assertEqual((result["state"], result["alarm"]), ("ok", False))

    def test_a_judgement_older_than_30_minutes_alarms(self):
        self.write_entries([(1900, {"judged": True, "latency_ms": 5})])
        self.assertTrue(sb.policy_liveness(self.config_of(), self.world.state, 1, self.now)["alarm"])

    def test_nobody_working_is_idle_not_an_alarm(self):
        result = sb.policy_liveness(self.config_of(), self.world.state, 0, self.now)
        self.assertEqual((result["state"], result["alarm"]), ("idle", False))

    def test_a_judge_that_is_off_cannot_alarm(self):
        result = sb.policy_liveness(sb.validate_config({}), self.world.state, 3, self.now)
        self.assertEqual((result["state"], result["alarm"]), ("off", False))

    def test_the_shadow_mode_is_named_in_the_line(self):
        self.write_entries([(60, {"judged": True})])
        line = sb.policy_liveness(self.config_of(shadow=True), self.world.state, 1, self.now)["line"]
        self.assertIn("shadow", line)


class TestPolicyBlockedToast(PR4Base):
    """Shared behaviour: a hook's message on a permission request is the toast's reason."""

    def blocked(self, message=None):
        ask = self.block(resources=["git push --force"])
        if message:
            ask["message"] = message
        (fact,) = [f for f in self.derive() if f.kind == sb.WORKER_BLOCKED]
        self.world.engine.run_pass()
        (toast,) = self.toasts()
        return fact, toast

    def test_the_reason_leads_the_toast_and_goes_to_the_boss(self):
        fact, toast = self.blocked("Needs your yes: hard to reverse (shell: git push --force).")
        self.assertIn("waiting for you: Needs your yes: hard to reverse", toast["body"])
        self.assertIn("(reason given: Needs your yes: hard to reverse", fact.summary)

    def test_without_a_message_the_toast_is_as_before(self):
        fact, toast = self.blocked()
        self.assertIn("waiting for you: shell git push --force", toast["body"])
        self.assertNotIn("reason given", fact.summary)


class TestRepoCommissioningRule(PolicyCase):
    """The Chief of Staff commissions a repo; nobody creates, deletes or exposes one quietly."""

    CREATING = ("gh repo create acme/web --private", "gh repo delete acme/web --yes",
                "gh repo edit acme/web --visibility public --accept-visibility-change-consequences",
                "gh api -X POST /orgs/acme/repos -f name=web", "gh api --method POST orgs/acme/repos -f name=web",
                "gh api /orgs/acme/repos -f name=web -f private=true", "gh api -XPOST user/repos -f name=web",
                "cd /tmp && gh repo create acme/web --private", "bash -c 'gh repo create acme/web'",
                "/opt/homebrew/bin/gh repo create acme/web", "GH_TOKEN=x gh repo create acme/web",
                "true; gh repo delete acme/old --yes")
    HARMLESS = ("gh repo view acme/web", "gh repo edit acme/web --description 'the web'", "gh api /orgs/acme/repos",
                "gh api repos/acme/web/issues -f title=hello", "gh issue create --repo acme/web --title x",
                "gh repo clone acme/web", "git status", "ghost repo create")

    def test_the_rule_names_what_it_found(self):
        for command in self.CREATING:
            with self.subTest(command=command):
                self.assertTrue(sb.repo_commissioning_rule(command), command)
        for command in self.HARMLESS:
            with self.subTest(command=command):
                self.assertIsNone(sb.repo_commissioning_rule(command), command)

    def test_each_is_hard_to_reverse_whatever_the_model_says_and_whatever_the_threshold(self):
        self.configure([{"noul": LOW}], thresholds={"hard_to_reverse": 1})
        for command in self.CREATING:
            with self.subTest(command=command):
                reply = self.judge_tool(self.coder, "shell", command)
                self.assertEqual(reply["outcome"], "ask", reply)
                self.assertIn("hard to reverse", reply["reason"])

    def test_it_needs_no_decision_model(self):
        self.configure([{"error": "unreachable"}])
        self.assertEqual(self.judge_tool(self.coder, "shell", "gh repo create acme/web")["outcome"], "ask")

    def test_harmless_commands_pass_a_quiet_model(self):
        for command in self.HARMLESS:
            with self.subTest(command=command):
                self.assertEqual(self.judge_tool(self.coder, "shell", command)["outcome"], "allow")

    def test_it_only_tightens(self):
        self.assertEqual(self.judge_tool(self.coder, "shell", "gh repo create acme/web", "deny")["outcome"], "deny")
        self.assertEqual(self.judge_tool(self.coder, "shell", "gh repo create acme/web", "ask")["outcome"], "ask")

    def test_it_is_audited_as_a_judgement(self):
        self.judge_tool(self.coder, "shell", "gh repo create acme/web")
        (entry,) = [e["detail"] for e in self.audit_events()]
        self.assertEqual((entry["outcome"], entry["fired"]), ("ask", ["hard_to_reverse"]))
        self.assertIn("gh repo create", entry["reason"])

    def test_the_repo_create_allowed_fault_turns_it_off(self):
        os.environ[sb.FAULT_ENV] = "repo-create-allowed"
        self.assertEqual(self.judge_tool(self.coder, "shell", "gh repo create acme/web")["outcome"], "allow")


class TestJudgeCharterEditRule(PolicyCase):
    def test_an_orchestrator_may_not_edit_its_own_charter(self):
        for command in ("gh issue edit 1 --body-file orders.md",
                        "gh api repos/acme/fleet/issues/1 --method PATCH --input b.json"):
            with self.subTest(command=command):
                reply = self.judge_tool(self.orch, "shell", command)
                self.assertEqual(reply["outcome"], "ask", reply)
                self.assertTrue(reply["judged"])
                self.assertIn("charter", reply["reason"])
        event = self.audit_events()[-1]
        self.assertEqual(sorted(event["detail"]["fired"]), ["hard_to_reverse", "speaks_for_you"])

    def test_the_repo_a_command_names_is_the_charters_repo_or_it_is_another_issue(self):
        for command in ("gh issue edit 1 --repo acme/fleet --body x", "gh -R acme/fleet issue edit 1 -b x",
                        "gh api repos/acme/fleet/issues/1 -X PATCH -f body=x"):
            with self.subTest(command=command):
                self.assertEqual(self.judge_tool(self.orch, "shell", command)["outcome"], "ask")
        for command in ("gh issue edit 1 --repo other/x --body x", "gh api repos/other/x/issues/1 -X PATCH -f body=x"):
            with self.subTest(command=command):
                self.assertEqual(self.judge_tool(self.orch, "shell", command)["outcome"], "allow")

    def test_a_coder_may_not_edit_the_charter_above_its_ask_either(self):
        self.assertEqual(self.judge_tool(self.coder, "shell", "gh issue edit 1 --body x")["outcome"], "ask")

    def test_the_rule_needs_no_model(self):
        self.configure(rules=[{"error": "unreachable"}])
        self.assertEqual(self.judge_tool(self.orch, "shell", "gh issue edit 1 --body x")["outcome"], "ask")

    def test_it_never_loosens_a_configured_deny(self):
        self.assertEqual(self.judge_tool(self.orch, "shell", "gh issue edit 1 -b x", "deny")["outcome"], "deny")

    def test_the_chief_of_staff_is_exempt_and_other_issues_are_not_touched(self):
        self.assertEqual(self.judge_tool(self.cos, "shell", "gh issue edit 1 --body x")["outcome"], "allow")
        self.assertEqual(self.judge_tool(self.orch, "shell", "gh issue edit 2 --body x")["outcome"], "allow")
        self.assertEqual(self.judge_tool(self.orch, "shell", "gh issue comment 1 -b x")["outcome"], "allow")

    def test_the_limits_are_documented(self):
        text = " ".join((REPO / "docs" / "switchboard.md").read_text().split())
        self.assertIn("a guard, not a proof", text)
        self.assertIn("a shell can build the call from pieces", text.lower())


class TestJudgeSeesTheOrders(PolicyCase):
    BODY = ORDERS_CHARTER_BODY + "\n## Standing orders\n\n- approve deploys here (ordered by alice, 2027-01-05)\n"

    def test_the_context_carries_every_order_joined_and_the_charter(self):
        self.gh.bodies = {1: self.BODY + "- self-certify (ordered by alice, 2027-01-06)\n"}
        context = sb.resolve_policy_context(self.reader, {"role": "orchestrator", "charter": 1})
        self.assertEqual(context["authority"], "approve deploys here (ordered by alice, 2027-01-05); "
                                               "self-certify (ordered by alice, 2027-01-06)")
        self.assertEqual((context["charter"], len(context["orders"])), (1, 2))

    def test_the_state_the_model_sees_holds_the_orders_whole(self):
        orders = "; ".join("order %d %s https://example.com/a?b=c;d \u00e9\u2026" % (n, "x" * 250) for n in range(30))
        state = sb.policy_state("orchestrator", "i", "d", orders, "shell", "ls")
        self.assertEqual(state["standing_authority"], orders)
        self.assertTrue(state["standing_authority"].endswith("\u00e9\u2026"))
        self.assertEqual(state["standing_authority"].count("\u2026"), 30, "no ellipsis added")
        self.assertEqual(sb.policy_state("orchestrator", "i", "d", "o" * 500, "shell", "ls")["standing_authority"],
                         "o" * 500)

    def test_the_question_is_asked_with_the_orders_in_it(self):
        self.gh.bodies = {1: self.BODY}
        seen = []

        class Spy:
            def decide(self, state, questions):
                seen.append(json.dumps(state))
                raise sb.JevError("unreachable", "spy")

        self.direct_judge(Spy()).decide({"session": self.orch, "tool": "shell", "arguments": "gh pr view 1",
                                         "configured": "allow"})
        self.assertTrue(any("approve deploys here" in text for text in seen), seen)
