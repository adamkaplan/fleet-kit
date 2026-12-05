"""Test classes moved out of bin/test-switchboard (text unchanged): cases_26."""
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


class TwoRepoGH:
    """`gh` for two repos with the same issue numbers and different asks, each readable by one account only."""

    ISSUES = {
        ACME_API: {"1": {"intent": None}, "2": {"intent": "API: add the health check", "done_when": "api answers",
                                                "parent": 1}},
        ACME_WEB: {"1": {"intent": None, "workspace": "Acme Web"}, "2": {"intent": "WEB: build the landing page", "done_when": "web renders",
                                                "parent": 1}},
    }

    def __init__(self, clock, accounts):
        self.repos = {repo: FakeGH(issues, {1}, clock, repo, FAKE_TOKENS[accounts[repo]])
                      for repo, issues in self.ISSUES.items()}
        self.ran, self.envs, self.patch_tokens = [], [], []

    def __call__(self, argv, **kwargs):
        argv = list(argv)
        self.ran.append((argv, kwargs.get("input")))
        self.envs.append(kwargs.get("env"))
        if "PATCH" in argv:
            self.patch_tokens.append((argv[2], (kwargs.get("env") or {}).get("GH_TOKEN")))
        if argv[1:3] == ["auth", "token"]:
            token = FAKE_TOKENS.get(argv[4])
            return subprocess.CompletedProcess(argv, 0 if token else 1, (token or "") + "\n", "" if token else "no token\n")
        found = re.match(r"^repos/([^/]+/[^/]+)/", argv[2])
        gh = self.repos.get(found.group(1)) if found else None
        if gh is None:
            return subprocess.CompletedProcess(argv, 1, "", "gh: Not Found (HTTP 404)\n")
        return gh(argv, **kwargs)


class TwoRepoCase(Base):
    ACCOUNTS = {ACME_API: "alice-bot", ACME_WEB: "acme-ci"}

    def setUp(self):
        super().setUp()
        self.raw = {"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": FAKE_GH, "intent_repo": ACME_API,
                    "gh_users": dict(self.ACCOUNTS)}
        self.write_config(self.raw)
        self.world = World(self, agents=(), config={k: v for k, v in self.raw.items()
                                                    if k not in ("opencode", "herdr")})
        self.gh = TwoRepoGH(self.world.clock, self.ACCOUNTS)
        for name, fleet in (("api-orch", {"role": "orchestrator", "charter": 1, "repo": ACME_API}),
                            ("web-orch", {"role": "orchestrator", "charter": 1, "repo": ACME_WEB}),
                            ("web-coder", {"role": "coder", "issue": 2, "repo": ACME_WEB, "reports_to": "web-orch"}),
                            ("cos", {"role": "chief-of-staff"})):
            self.world.add_agent(name, fleet=fleet)
        os.environ[sb.LAB_ENV] = "1"

    def main(self, *argv):
        def route(argv, **kwargs):
            return self.gh(argv, **kwargs) if argv[0] == FAKE_GH else self.world.route(argv, **kwargs)
        with captured() as (out, err):
            code = sb.main(list(argv), runner=route, now=self.world.clock.now, wait=lambda sock, s: False,
                           socket_call=self.world.herdr.socket)
        return code, out.getvalue(), err.getvalue()

    def as_agent(self, name):
        os.environ["HERDR_PANE_ID"] = self.world.panes[name]

    def texts(self, name):
        return [a["text"] for a in self.world.admissions(name)]


class TestRepoQualifiedIssues(TwoRepoCase):
    def test_intent_reads_the_named_repo_with_that_repos_account(self):
        code, out, err = self.main("intent", "acme/web#2")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.splitlines()[0], "Ask web#2 Intent: WEB: build the landing page")
        self.assertIn("Done when: web renders", out)
        self.assertIn("acme-ci", [argv[4] for argv, _ in self.gh.ran if argv[1:3] == ["auth", "token"]])

    def test_a_bare_number_from_a_caller_with_a_repo_is_in_that_repo(self):
        self.as_agent("web-coder")
        self.assertIn("WEB: build the landing page", self.main("intent", "2")[1])
        self.as_agent("api-orch")
        self.assertIn("API: add the health check", self.main("intent", "2")[1])

    def test_a_bare_number_from_a_caller_with_no_repo_is_refused_with_the_choices(self):
        self.as_agent("cos")
        code, out, err = self.main("intent", "2")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("acme/api#2", err)
        self.assertIn("acme/web#2", err)

    def test_the_bare_issue_number_fault_reads_the_wrong_repos_intent(self):
        os.environ[sb.FAULT_ENV] = "bare-issue-number"
        self.as_agent("api-orch")
        out = self.main("intent", "acme/web#2")[1]
        self.assertIn("API: add the health check", out)
        self.assertNotIn("WEB:", out)

    def test_send_to_another_repos_ask_carries_that_asks_intent_and_a_repo_tag(self):
        code, _, err = self.main("send", "web-orch", "--from", "cos", "--issue", "acme/web#2", "landing page is blocked")
        self.assertEqual(code, 0, err)
        (text,) = self.texts("web-orch")
        self.assertIn("Ask web#2 Intent: WEB: build the landing page", text)
        self.assertIn("(issue web#2)", text)
        self.assertNotIn("API:", text)

    def test_a_bare_issue_in_send_from_a_sender_with_no_repo_sends_nothing(self):
        code, _, err = self.main("send", "web-orch", "--from", "cos", "--issue", "2", "hello")
        self.assertEqual(code, 2)
        self.assertIn("acme/web#2", err)
        self.assertEqual(self.world.v2.writes, [])

    def test_a_bare_issue_in_send_from_a_sender_with_a_repo_is_in_its_repo(self):
        code, _, err = self.main("send", "web-orch", "--from", "web-coder", "--issue", "2", "done")
        self.assertEqual(code, 0, err)
        self.assertIn("Ask web#2 Intent: WEB:", self.texts("web-orch")[0])

    def test_two_asks_with_the_same_number_stay_in_their_own_sections(self):
        for repo, to in ((ACME_API, "cos"), (ACME_WEB, "cos")):
            code, _, err = self.main("send", to, "--from", "api-orch", "--issue", "%s#2" % repo, "status %s" % repo)
            self.assertEqual(code, 0, err)
        both = "\n".join(self.texts("cos"))
        self.assertIn("Ask api#2 Intent: API:", both)
        self.assertIn("Ask web#2 Intent: WEB:", both)

    def test_report_remind_and_pending_take_a_qualified_issue(self):
        self.as_agent("web-coder")
        code, _, err = self.main("report", "done", "landed", "--issue", "acme/web#2")
        self.assertEqual(code, 0, err)
        self.assertIn("(issue web#2)", self.texts("web-orch")[0])
        code, _, err = self.main("remind", "web-orch", "1m", "check it", "--issue", "acme/web#2", "--from", "web-coder")
        self.assertEqual(code, 0, err)
        reminders = sb.read_reminders(self.world.state)
        self.assertEqual((reminders[0]["issue"], reminders[0]["repo"]), (2, ACME_WEB))

    def test_a_chief_of_staff_sees_the_asks_of_every_repo_each_with_its_tag(self):
        self.as_agent("cos")
        code, out, err = self.main("intents")
        self.assertEqual(code, 0, err)
        self.assertIn("api#2  [api-orch]  API: add the health check", out)
        self.assertIn("web#2  [web-orch]  WEB: build the landing page", out)

    def test_comment_posts_on_the_named_repo_with_its_account(self):
        self.as_agent("web-coder")
        body = self.home / "body.md"
        body.write_text("a note")
        code, _, err = self.main("comment", "--issue", "acme/web#2", "--body-file", str(body))
        self.assertEqual(code, 0, err)
        self.assertEqual([c["body"].startswith("a note") for c in self.gh.repos[ACME_WEB].__dict__["comments"]], [True])
        self.assertNotIn("comments", self.gh.repos[ACME_API].__dict__)


class TestLaunchDefault(TwoRepoCase):
    """#433, the default switch: a plain `launch` is headless (key `launch_default`), `--terminal` and `--workspace` open a tab, and a refused headless route
    falls back to a terminal only when headless was not asked for by name."""

    def setUp(self):
        super().setUp()
        self.work = self.home / "checkout"
        self.work.mkdir(exist_ok=True)
        os.environ["HERDR_WORKSPACE_ID"] = "w1"

    def launch(self, *extra, name="dflt"):
        return self.main("launch", name, "--agent", "coder", "--dir", str(self.work), "--role", "coder", *extra)

    def tabs(self):
        return [params for method, params in self.world.herdr.socket_calls if method == "layout.apply"]

    def fallback_lines(self, err):
        return [line for line in err.splitlines() if "opened a terminal instead" in line]

    def test_a_plain_launch_is_headless_and_opens_no_tab(self):
        code, out, err = self.launch()
        self.assertEqual(code, 0, err)
        done = json.loads(out)
        self.assertEqual((done["headless"], done["pane"]), (True, None))
        self.assertEqual(self.tabs(), [])
        self.assertIsNotNone(sb.load_agent_presence().load_record(self.world.state, "dflt"))

    def test_terminal_and_workspace_forms_open_one_tab_each_and_the_conflicting_pair_is_refused(self):
        for n, extra in enumerate((("--terminal",), ("--workspace", "w1"), ("--new-workspace", "Lbl"))):
            before = len(self.tabs())
            code, out, err = self.launch(*extra, name="t%d" % n)
            self.assertEqual(code, 0, err)
            self.assertNotIn("headless", json.loads(out))
            self.assertEqual(len(self.tabs()) - before, 1, extra)
        before = len(self.tabs())
        code, out, err = self.launch("--terminal", "--headless", name="both")
        self.assertEqual((code, len(self.tabs()) - before), (1, 0))
        self.assertIn("contradict", err)
        self.assertIsNone(sb.load_agent_presence().load_record(self.world.state, "both"))

    def test_the_key_flips_the_default_back_to_a_terminal_and_a_bad_value_is_a_configuration_error(self):
        self.write_config(dict(self.raw, launch_default="terminal"))
        code, out, err = self.launch()
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.tabs()), 1)
        self.assertNotIn("headless", json.loads(out))
        code, out, err = self.launch("--headless", name="forced")   # an explicit flag beats the key
        self.assertEqual(code, 0, err)
        self.assertTrue(json.loads(out)["headless"])
        self.write_config(dict(self.raw, launch_default="tabs"))
        code, out, err = self.launch(name="bad")
        self.assertEqual(code, 1)
        self.assertIn("launch_default", err)
        self.assertEqual(len(self.tabs()), 1)

    def test_a_refused_headless_route_falls_back_to_a_terminal_with_one_line_and_the_repos_own_account(self):
        sessions_before = set(self.world.v2.sessions)
        code, out, err = self.launch("--repo", ACME_WEB)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.fallback_lines(err)), 1, err)
        self.assertNotIn("headless", json.loads(out))
        (params,) = self.tabs()
        self.assertEqual(params["root"]["env"]["GH_TOKEN"], FAKE_TOKENS["acme-ci"])
        self.assertIsNone(sb.load_agent_presence().load_record(self.world.state, "dflt"), "no headless record is left")
        made = [s for sid, s in self.world.v2.sessions.items() if sid not in sessions_before]
        self.assertEqual(len(made), 1, "only the terminal worker's session exists")
        self.assertTrue([e for e in self.world.audit() if e["event"] == "launch.fallback_terminal"])

    def assert_one_fallback(self, code, out, err, sessions_before):
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.fallback_lines(err)), 1, err)
        self.assertEqual(len(self.tabs()), 1)
        self.assertIsNone(sb.load_agent_presence().load_record(self.world.state, "dflt"), "no headless record is left")
        self.assertEqual(len([sid for sid in self.world.v2.sessions if sid not in sessions_before]), 1, "only the terminal worker's session exists")
        self.assertTrue([e for e in self.world.audit() if e["event"] == "launch.fallback_terminal"])
        self.assertEqual(len([m for sid, s in self.world.v2.sessions.items() if sid not in sessions_before for m in s["messages"] if m["type"] == "user"]), 1,
                         "the brief reached exactly one session")

    def fall_back_with(self, ctx):
        sessions_before = set(self.world.v2.sessions)
        with ctx:
            code, out, err = self.launch("--brief-file", self.brief())
        self.assert_one_fallback(code, out, err, sessions_before)

    def test_an_unreachable_service_falls_back_once_and_leaves_nothing_behind(self):
        real, calls = sb.V2Client.session_create, []

        def once(self_, *a, **k):
            calls.append(1)
            if len(calls) == 1:
                raise sb.V2Error("exit", None, "no answer")
            return real(self_, *a, **k)
        self.fall_back_with(mock.patch.object(sb.V2Client, "session_create", once))

    def test_an_unwritable_record_falls_back_once_and_deletes_the_headless_session(self):
        real, calls = sb.load_agent_presence().save_record, []

        def once(*a, **k):
            calls.append(1)
            if len(calls) == 1:
                raise OSError("disk full")
            return real(*a, **k)
        sessions_before = set(self.world.v2.sessions)
        with mock.patch.object(sb.load_agent_presence(), "save_record", once):
            code, out, err = self.launch("--brief-file", self.brief())
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.fallback_lines(err)), 1, err)
        self.assertEqual(len(self.tabs()), 1)
        self.assertEqual(len([sid for sid in self.world.v2.sessions if sid not in sessions_before]), 1, "the headless session was deleted: only the terminal worker's exists")
        self.assertEqual(len([m for sid, s in self.world.v2.sessions.items() if sid not in sessions_before for m in s["messages"] if m["type"] == "user"]), 1)

    def test_a_failure_after_the_brief_or_a_session_that_cannot_be_deleted_never_starts_a_second_worker(self):
        def refuse(self_, *a, **k):
            raise sb.V2Error("exit", None, "the service refused the prompt")
        with mock.patch.object(sb.V2Client, "prompt", refuse):
            code, out, err = self.launch("--brief-file", self.brief())
        self.assertEqual((code, self.tabs(), self.fallback_lines(err)), (1, [], []), err)

        def remove_fails(self_, *a):
            raise sb.V2Error("exit", None, "cannot delete")
        with mock.patch.object(sb.load_agent_presence(), "save_record", side_effect=OSError("disk full")), \
                mock.patch.object(sb.V2Client, "session_remove", remove_fails):
            code, out, err = self.launch("--brief-file", self.brief(), name="dflt2")
        self.assertEqual((code, self.tabs(), self.fallback_lines(err)), (1, [], []), err)
        self.assertIn("could NOT be deleted", err)

    def brief(self):
        path = self.home / "brief.md"
        path.write_text("Do the thing\n")
        return str(path)

    def test_a_failing_audit_does_not_turn_the_fallback_into_a_failed_launch(self):
        real = sb.AuditLog.append

        def flaky(self_, actor, event, *a, **k):
            if event == "launch.fallback_terminal":
                raise OSError("audit full")
            return real(self_, actor, event, *a, **k)
        with mock.patch.object(sb.AuditLog, "append", flaky):
            code, out, err = self.launch("--repo", ACME_WEB)
        self.assertEqual((code, len(self.tabs())), (0, 1), err)
        self.assertIn("could not be audited", err)

    def test_a_refusal_with_no_terminal_workspace_says_both_reasons(self):
        os.environ.pop("HERDR_WORKSPACE_ID", None)
        with mock.patch.object(sb, "caller_workspace", side_effect=RuntimeError("no workspace")):
            code, out, err = self.launch("--repo", ACME_WEB)
        self.assertEqual((code, self.tabs()), (1, []))
        self.assertIn("no terminal workspace could be found", err)
        self.assertIn("headless refused", err)

    def test_the_launch_default_key_accepts_only_its_two_words(self):
        for good in ("headless", "terminal"):
            self.write_config(dict(self.raw, launch_default=good))
            self.assertEqual(sb.load_config()["launch_default"], good)
        for bad in ("tabs", "", None, 1, ["headless"], "Headless"):
            self.write_config(dict(self.raw, launch_default=bad))
            with self.assertRaises(sb.ConfigError, msg=repr(bad)):
                sb.load_config()

    def test_an_explicit_headless_still_refuses_and_a_name_clash_never_falls_back(self):
        code, out, err = self.launch("--repo", ACME_WEB, "--headless")
        self.assertEqual(code, 1)
        self.assertEqual((self.fallback_lines(err), self.tabs()), ([], []))
        self.assertIsNone(sb.load_agent_presence().load_record(self.world.state, "dflt"))
        code, out, err = self.launch(name="web-coder")   # an existing worker: a plain error, not a route refusal
        self.assertEqual((code, self.fallback_lines(err), self.tabs()), (1, [], []))

    def test_resume_takes_the_resume_path_whatever_the_default(self):
        session = self.world.sessions["web-coder"]
        self.as_agent("cos")
        calls = []
        with mock.patch.object(sb, "launch_headless", lambda *a, **k: calls.append("headless")), \
                mock.patch.object(sb, "reattach_caller_problem", lambda *a, **k: None), \
                mock.patch.object(sb, "resume_agent", lambda *a, **k: calls.append("resume") or {"name": "web-coder"}):
            code, out, err = self.main("launch", "web-coder", "--resume", session)
        self.assertEqual((code, calls), (0, ["resume"]), err)


class TestLaunchIntoARepo(TwoRepoCase):
    def launch(self, *extra, name="web-new"):
        work = self.home / "checkout"
        work.mkdir(exist_ok=True)
        return self.main("launch", name, "--agent", "coder", "--dir", str(work), "--workspace", "w1",
                         "--role", "coder", *extra)

    def opened(self):
        return [params for method, params in self.world.herdr.socket_calls if method == "layout.apply"]

    def test_repo_sets_the_sessions_fleet_repo_and_the_agents_token_is_its_accounts(self):
        code, out, err = self.launch("--repo", ACME_WEB)
        self.assertEqual(code, 0, err)
        session = self.world.v2.sessions[json.loads(out)["session"]]
        self.assertEqual(session["metadata"]["fleet"]["repo"], ACME_WEB)
        (params,) = self.opened()
        self.assertEqual(params["root"]["env"]["GH_TOKEN"], FAKE_TOKENS["acme-ci"])

    def test_a_qualified_issue_names_the_repo_too_and_two_that_disagree_are_refused(self):
        code, out, err = self.launch("--issue", "acme/web#2")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.world.v2.sessions[json.loads(out)["session"]]["metadata"]["fleet"]["repo"], ACME_WEB)
        code, _, err = self.launch("--issue", "acme/web#2", "--repo", ACME_API, name="web-two")
        self.assertEqual(code, 1)
        self.assertIn("acme/web", err)

    def test_an_unmapped_owner_with_no_default_is_refused_naming_the_missing_entry(self):
        before = len(self.world.v2.sessions)
        code, _, err = self.launch("--repo", "other/tool")
        self.assertEqual(code, 1)
        self.assertIn("other/tool", err)
        self.assertIn("other/*", err)
        self.assertIn("gh_users", err)
        self.assertEqual((len(self.world.v2.sessions), self.opened()), (before, []))

    def test_an_unmapped_owner_is_launched_when_a_default_token_is_set_and_gets_no_token_from_us(self):
        os.environ["GH_TOKEN"] = DEFAULT_TOKEN
        code, _, err = self.launch("--repo", "other/tool")
        self.assertEqual(code, 0, err)
        self.assertNotIn("GH_TOKEN", self.opened()[0]["root"]["env"])

    def test_the_audit_names_the_token_variable_never_its_value(self):
        self.launch("--repo", ACME_WEB)
        text = (self.world.state / "audit.jsonl").read_text()
        self.assertIn("GH_TOKEN", text)
        for token in FAKE_TOKENS.values():
            self.assertNotIn(token, text)

    def test_without_gh_users_a_launch_is_what_it_was(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": FAKE_GH, "intent_repo": ACME_API})
        code, _, err = self.launch("--repo", "other/tool")
        self.assertEqual(code, 0, err)
        self.assertNotIn("GH_TOKEN", self.opened()[0]["root"]["env"])


class TestLaunchRepoFromOrigin(TwoRepoCase):
    """#473 slice 1: a launch with no --repo reads the working directory's origin ONCE, in the launcher, and records the repository; nothing else does."""

    SECRET = "ghp_SECRETtoken0123456789"

    def work(self, *urls, init=True, name="checkout"):
        work = self.home / name
        work.mkdir(exist_ok=True)
        if init:
            subprocess.run(["git", "init", "-q", str(work)], check=True, capture_output=True)
            for url in urls:
                subprocess.run(["git", "-C", str(work), "config", "--local", "--add", "remote.origin.url", url], check=True, capture_output=True)
        return work

    def launch(self, work, *extra, name="web-new"):
        return self.main("launch", name, "--agent", "coder", "--dir", str(work), "--workspace", "w1", "--role", "coder", *extra)

    def recorded(self, out):
        return self.world.v2.sessions[json.loads(out)["session"]]["metadata"]["fleet"].get("repo")

    def test_s1_an_origin_on_github_is_recorded_lower_case_and_the_output_names_it_in_every_accepted_form(self):
        for n, url in enumerate(("https://github.com/ACME/Web.git", "https://github.com/acme/web", "git@github.com:Acme/Web.git", "git@github.com:acme/web")):
            with self.subTest(url=url):
                code, out, err = self.launch(self.work(url, name="co%d" % n), name="web-%d" % n)
                self.assertEqual(code, 0, err)
                self.assertEqual(self.recorded(out), ACME_WEB)
                self.assertIn("repository: acme/web (from origin)", err)
                self.assertNotIn("github.com", err, "the url is never printed, only owner/name")
        events = [e for e in self.world.audit() if e["event"] == "launch.repo_from_origin"]
        self.assertEqual([e["detail"] for e in events], [{"repo": ACME_WEB}] * 4)
        first = [p for m, p in self.world.herdr.socket_calls if m == "layout.apply"][0]
        self.assertEqual(first["root"]["env"]["GH_TOKEN"], FAKE_TOKENS["acme-ci"], "the recorded repository is the account the worker is pinned to")

    def test_s2_no_origin_a_path_another_host_and_every_odd_form_record_no_repository_and_say_what_it_means(self):
        bad = {"no origin": None, "a local path": "/srv/git/web.git", "a relative path": "../web.git", "a file url": "file:///srv/git/web.git",
               "another host": "https://gitlab.com/acme/web.git", "a look-alike host": "https://github.com.evil.example/acme/web.git",
               "http": "http://github.com/acme/web.git", "an ssh url": "ssh://git@github.com/acme/web.git", "another ssh user": "other@github.com:acme/web.git",
               "a trailing slash": "https://github.com/acme/web/", "a path below": "https://github.com/acme/web/tree/main", "a query": "https://github.com/acme/web.git?x=1",
               "dot dot": "https://github.com/acme/..", "a double suffix": "https://github.com/acme/web.git.git", "no name": "https://github.com/acme/",
               "an alias": "gh:acme/web", "a space": "https://github.com/acme/we b.git", "a newline in it": "https://github.com/acme/web.git\nx"}
        for n, (label, url) in enumerate(bad.items()):
            with self.subTest(label):
                work = self.work(*( [url] if url else [] ), name="bad%d" % n)
                code, out, err = self.launch(work, name="bad-%d" % n)
                self.assertEqual(code, 0, err)
                self.assertIsNone(self.recorded(out), label)
                self.assertIn("no repository recorded (", err)
                self.assertIn("pushes will be refused; pass --repo", err)
                if url:
                    self.assertNotIn(url.split("\n")[0], err, "the url is never printed")
        work = self.work(init=False, name="notgit")
        code, out, err = self.launch(work, name="not-git")
        self.assertEqual((code, self.recorded(out)), (0, None))
        self.assertIn("no repository recorded (the directory has no origin remote)", err)
        two = self.work("https://github.com/acme/web.git", "https://github.com/acme/api.git", name="two")
        code, out, err = self.launch(two, name="two-urls")
        self.assertIsNone(self.recorded(out))
        self.assertIn("origin names more than one url", err)

    def test_s3_an_origin_with_a_user_or_token_in_it_records_nothing_and_leaks_nowhere(self):
        for n, url in enumerate(("https://%s@github.com/acme/web.git" % self.SECRET, "https://x-access-token:%s@github.com/acme/web.git" % self.SECRET, "https://user:pw@github.com/acme/web.git")):
            work = self.work(url, name="cred%d" % n)
            code, out, err = self.launch(work, name="cred-%d" % n)
            self.assertEqual(code, 0, err)
            self.assertIsNone(self.recorded(out))
            audit = (self.world.state / "audit.jsonl").read_text()
            record = json.dumps(self.world.v2.sessions[json.loads(out)["session"]]["metadata"])
            for secret in (self.SECRET, "pw@"):
                for text in (out, err, audit, record):
                    self.assertNotIn(secret, text)

    def test_s4_an_explicit_repo_wins_and_an_issue_that_names_one_is_never_overridden_and_a_charter_derives_nothing(self):
        work = self.work("https://github.com/acme/api.git")
        code, out, err = self.launch(work, "--repo", ACME_WEB)
        self.assertEqual((code, self.recorded(out)), (0, ACME_WEB), err)
        self.assertNotIn("from origin", err)
        code, out, err = self.launch(work, "--issue", "acme/web#2", name="web-two")
        self.assertEqual((code, self.recorded(out)), (0, ACME_WEB), err)
        self.assertNotIn("from origin", err)
        self.assertEqual([e for e in self.world.audit() if e["event"] == "launch.repo_from_origin"], [])
        reads = []
        real = subprocess.run
        with mock.patch.object(subprocess, "run", lambda argv, *a, **k: (reads.append(list(argv)), real(argv, *a, **k))[1]):
            code, out, err = self.launch(work, "--charter", "1", name="chartered")
        self.assertEqual(code, 0, err)
        self.assertNotIn("from origin", err, "a charter has its own repo: nothing is read from the directory")
        self.assertNotIn("no repository recorded", err)
        self.assertEqual([r for r in reads if "remote.origin.url" in r], [], "no origin read for a charter")

    def test_a_headless_launch_into_a_mapped_origin_is_refused_like_any_mapped_repo(self):
        work = self.work("https://github.com/acme/web.git")
        code, out, err = self.main("launch", "hl", "--agent", "coder", "--dir", str(work), "--role", "coder", "--headless")
        self.assertEqual(code, 1)
        self.assertIn("a headless worker cannot work as the gh account acme-ci", err)
        self.assertIn("repository: acme/web (from origin)", err)

    def test_the_directory_is_read_once_by_the_launcher_with_one_argv_and_no_network(self):
        calls = []
        real = subprocess.run

        def spy(argv, *a, **k):
            if argv and argv[0] == "git":
                calls.append(list(argv))
            return real(argv, *a, **k)

        work = self.work("https://github.com/acme/web.git")
        other = self.work("https://github.com/acme/api.git", name="elsewhere")
        env = {"GIT_DIR": str(other / ".git"), "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "remote.origin.url", "GIT_CONFIG_VALUE_0": "https://github.com/acme/api.git"}
        with mock.patch.object(subprocess, "run", spy), mock.patch.dict(os.environ, env):
            code, out, err = self.launch(work)
        self.assertEqual(self.recorded(out), ACME_WEB, "the launcher's own GIT_DIR and GIT_CONFIG_* never point the read at another repository")
        self.assertEqual(code, 0, err)
        origin_reads = [c for c in calls if "remote.origin.url" in c]
        self.assertEqual(origin_reads, [["git", "-C", str(work), "config", "--local", "--no-includes", "--get-all", "remote.origin.url"]], "one read, argv, local config only, no includes")
        self.assertEqual([c for c in calls if c[3:4] in (["fetch"], ["ls-remote"], ["remote"])], [])


class TestLaunchSetsCheckpointReminders(TwoRepoCase):
    def launch(self, *extra, brief=None):
        work = self.home / "checkout"
        work.mkdir(exist_ok=True)
        argv = ["launch", "web-new", "--agent", "coder", "--dir", str(work), "--workspace", "w1", "--role", "coder",
                "--reports-to", "web-orch", "--issue", "acme/web#2", *extra]
        if brief is not None:
            (self.home / "brief.txt").write_text(brief)
            argv += ["--brief-file", str(self.home / "brief.txt")]
        return self.main(*argv)

    def test_flags_on_the_command_line_set_both(self):
        code, out, err = self.launch("--checkpoint", "30m", "--overdue", "60m")
        self.assertEqual(code, 0, err)
        found = {r["to"]: r for r in sb.read_reminders(self.world.state)}
        self.assertEqual(set(found), {"web-new", "web-orch"})
        self.assertEqual((found["web-orch"]["at"] - EPOCH, found["web-orch"]["repo"], found["web-orch"]["issue"]),
                         (3600, ACME_WEB, 2))
        self.assertEqual(json.loads(out)["name"], "web-new")  # the launch output is what it was
        self.assertIn("checkpoint reminders", err)
        self.assertIn("worker reminder in 30 min, at %s" % sb.iso(EPOCH + 1800), err)
        self.assertIn("overdue reminder in 1 h, at %s" % sb.iso(EPOCH + 3600), err)

    def test_the_brief_is_the_fallback(self):
        code, _, err = self.launch(brief=BRIEF_30_60)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(sb.read_reminders(self.world.state)), 2)

    def test_an_unreadable_checkpoint_is_one_line_in_the_output_not_an_error(self):
        code, _, err = self.launch(brief="CHECKPOINT: when done")
        self.assertEqual(code, 0, err)
        self.assertEqual(sb.read_reminders(self.world.state), [])
        self.assertEqual(len([l for l in err.splitlines() if "no checkpoint reminders" in l]), 1)

    def test_without_reports_to_the_launching_agent_gets_the_overdue_wake(self):
        self.as_agent("web-orch")
        work = self.home / "checkout"
        work.mkdir(exist_ok=True)
        code, _, err = self.main("launch", "web-new", "--agent", "coder", "--dir", str(work), "--workspace", "w1", "--role", "coder",
                                 "--issue", "acme/web#2", "--checkpoint", "30m", "--overdue", "60m")
        self.assertEqual(code, 0, err)
        self.assertEqual({r["to"] for r in sb.read_reminders(self.world.state)}, {"web-new", "web-orch"})

    def test_without_reports_to_from_a_plain_shell_there_is_no_overdue_wake_as_before(self):
        os.environ.pop("HERDR_PANE_ID", None)
        work = self.home / "checkout"
        work.mkdir(exist_ok=True)
        code, _, err = self.main("launch", "web-new", "--agent", "coder", "--dir", str(work), "--workspace", "w1", "--role", "coder",
                                 "--issue", "acme/web#2", "--checkpoint", "30m", "--overdue", "60m")
        self.assertEqual(code, 0, err)
        self.assertEqual({r["to"] for r in sb.read_reminders(self.world.state)}, {"web-new"})
        self.assertIn("no overdue reminder", err)

    def test_no_brief_and_no_flags_is_silent(self):
        code, _, err = self.launch()
        self.assertEqual((code, err, sb.read_reminders(self.world.state)), (0, "", []))


class TestLaunchMemoryGate(TwoRepoCase):
    """#779: a NEW launch runs the lanes' memory test (fake `memory_pressure` and `vm_stat` at the probe paths); nothing else does."""

    def setUp(self):
        super().setUp()
        self.fake = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, str(self.fake), True)
        self.bindir = self.fake / "bin"
        self.bindir.mkdir()
        self.calls = self.fake / "calls"
        self.calls.write_text("")
        (self.fake / "free").write_text("54")
        (self.fake / "swap").write_text("100")
        (self.bindir / "memory_pressure").write_text('#!/bin/sh\necho memory_pressure >> "%s"\n[ -f "%s/broken" ] && exit 1\n'
                                                      'echo "System-wide memory free percentage: $(cat "%s/free")%%"\n' % (self.calls, self.fake, self.fake))
        (self.bindir / "vm_stat").write_text('#!/bin/sh\necho vm_stat >> "%s"\n[ -f "%s/garbage" ] && echo nonsense && exit 0\n'
                                              'v=$(head -n1 "%s/swap"); n=$(wc -l < "%s/swap"); [ "$n" -gt 1 ] && sed -i.bak 1d "%s/swap"\n'
                                              'echo "Swapouts:                    $v."\n' % ((self.calls, self.fake) + (self.fake,) * 3))
        for f in ("memory_pressure", "vm_stat"):
            os.chmod(str(self.bindir / f), 0o755)
        patcher = mock.patch.object(sb, "MEMORY_PROBES", {name: str(self.bindir / name) for name in ("memory_pressure", "vm_stat")})
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("HERDR_PANE_ID", None)
        self.work = self.home / "checkout"
        self.work.mkdir(exist_ok=True)

    def main(self, *argv):
        real = self.world.route

        def route(argv, **kwargs):
            if argv[0] in sb.MEMORY_PROBES.values():
                return subprocess.run(argv, **kwargs)
            return self.gh(argv, **kwargs) if argv[0] == FAKE_GH else real(argv, **kwargs)
        with captured() as (out, err):
            code = sb.main(list(argv), runner=route, now=self.world.clock.now, wait=lambda sock, s: False, socket_call=self.world.herdr.socket)
        return code, out.getvalue(), err.getvalue()

    def launch(self, *extra, name="web-new"):
        return self.main("launch", name, "--agent", "coder", "--dir", str(self.work), "--workspace", "w1", "--role", "coder", "--repo", ACME_WEB, *extra)

    def probes(self):
        return len(self.calls.read_text().split())

    def audit(self, event):
        return [e for e in self.world.audit() if e["event"] == event]

    def sessions(self):
        return len(self.world.v2.sessions)

    def test_s1_a_healthy_machine_launches(self):
        (self.fake / "swap").write_text("100\n100\n")
        before = self.sessions()
        code, _, err = self.launch()
        self.assertEqual((code, self.sessions() - before), (0, 1), err)

    def test_s2_low_free_is_refused_with_the_numbers_and_a_distinct_status(self):
        (self.fake / "free").write_text("31")
        before = self.sessions()
        code, _, err = self.launch()
        self.assertEqual((code, self.sessions() - before), (sb.EXIT_MEMORY, 0))
        self.assertNotIn(sb.EXIT_MEMORY, (0, 1, 2, 3, 4, 70))
        (line,) = [l for l in err.splitlines() if "memory:" in l]
        self.assertIn("free 31%", line)
        self.assertIn("swapouts 100", line)
        self.assertIn("--memory-ok <reason>", line)

    def test_s3_a_moving_swapouts_counter_is_refused_naming_both_values(self):
        (self.fake / "free").write_text("60")
        (self.fake / "swap").write_text("12758267\n12760001\n")
        before = self.sessions()
        code, _, err = self.launch()
        self.assertEqual((code, self.sessions() - before), (sb.EXIT_MEMORY, 0))
        (line,) = [l for l in err.splitlines() if "memory:" in l]
        self.assertIn("12758267 -> 12760001", line)

    def test_s4_the_other_routes_never_run_the_test(self):
        (self.fake / "free").write_text("5")
        code, _, err = self.main("launch", "web-new", "--cloud", "--repo", ACME_WEB)
        self.assertNotEqual(code, sb.EXIT_MEMORY, err)
        code, _, err = self.main("launch", "web-new", "--resume", "ses_example", "--repo", ACME_WEB)
        self.assertNotEqual(code, sb.EXIT_MEMORY, err)
        code, _, err = self.main("reattach", "web-coder")
        self.assertNotEqual(code, sb.EXIT_MEMORY, err)
        self.assertEqual(self.probes(), 0, "no probe was run")

    def test_s5_override_with_a_reason_launches_and_writes_one_audit_line(self):
        (self.fake / "free").write_text("10")
        before = self.sessions()
        code, _, err = self.launch("--memory-ok", "release fix")
        self.assertEqual((code, self.sessions() - before), (0, 1), err)
        (entry,) = self.audit("launch.memory_ok")
        self.assertEqual(entry["subject"], "web-new")
        self.assertEqual(entry["detail"]["reason"], "release fix")
        self.assertIn("free 10%", entry["detail"]["measured"])

    def test_s11_an_empty_reason_is_a_usage_error_and_launches_nothing(self):
        (self.fake / "free").write_text("10")
        for reason in ("", "   "):
            before = self.sessions()
            code, _, err = self.launch("--memory-ok", reason)
            self.assertEqual((code, self.sessions() - before), (2, 0), err)

    def test_s6_a_broken_probe_passes_open_with_a_line_and_an_audit_record(self):
        for how in ("broken", "garbage"):
            (self.fake / how).write_text("")
            before = self.sessions()
            code, _, err = self.launch(name="web-" + how)
            self.assertEqual((code, self.sessions() - before), (0, 1), err)
            self.assertEqual(err.count("memory test not available"), 1)
            (self.fake / how).unlink()
        self.assertEqual(len(self.audit("launch.memory_unavailable")), 2)

    def test_s6b_a_missing_probe_passes_open(self):
        with mock.patch.object(sb, "MEMORY_PROBES", {"memory_pressure": str(self.bindir / "none"), "vm_stat": str(self.bindir / "none2")}):
            code, _, err = self.launch()
        self.assertEqual(code, 0, err)
        self.assertIn("memory test not available", err)

    def test_s7_a_headless_launch_is_refused_like_any_other(self):
        (self.fake / "free").write_text("10")
        before = self.sessions()
        code, _, err = self.main("launch", "web-hl", "--agent", "coder", "--dir", str(self.work), "--headless", "--role", "coder", "--repo", ACME_WEB)
        self.assertEqual((code, self.sessions() - before), (sb.EXIT_MEMORY, 0), err)

    def test_s8_a_fresh_cache_skips_the_wait_and_a_stale_one_reads_twice(self):
        state = self.world.state
        (state / sb.MEMORY_CACHE_FILE).write_text(json.dumps({"at": self.world.clock.now() - 20, "reads": [[55, 100], [55, 100]]}))
        (self.fake / "free").write_text("55")
        (self.fake / "swap").write_text("100")
        code, _, err = self.launch()
        self.assertEqual(code, 0, err)
        self.assertIn("cached", err)
        self.assertEqual(self.calls.read_text().split().count("vm_stat"), 1)
        self.calls.write_text("")
        (state / sb.MEMORY_CACHE_FILE).write_text(json.dumps({"at": self.world.clock.now() - 90, "reads": [[55, 100], [55, 100]]}))
        code, _, err = self.launch(name="web-two")
        self.assertEqual(code, 0, err)
        self.assertNotIn("cached", err)
        self.assertEqual(self.calls.read_text().split().count("vm_stat"), 2)

    def test_s9_the_cache_never_overrides_a_low_free_percentage(self):
        (self.world.state / sb.MEMORY_CACHE_FILE).write_text(json.dumps({"at": self.world.clock.now() - 5, "reads": [[55, 100], [55, 100]]}))
        (self.fake / "free").write_text("30")
        before = self.sessions()
        code, _, _ = self.launch()
        self.assertEqual((code, self.sessions() - before), (sb.EXIT_MEMORY, 0))

    def test_no_environment_variable_changes_the_test(self):
        (self.fake / "free").write_text("60")
        for value in ("0", "1", "abc", "-5"):
            (self.fake / "swap").write_text("100\n200\n")
            with mock.patch.dict(os.environ, {"FLEET_MEMORY_WAIT_SECONDS": value, "FLEET_MEMORY_OK": "1", "FLEET_MEMORY_TEST": "off"}):
                before = self.sessions()
                code, _, err = self.launch(name="web-x")
            self.assertEqual((code, self.sessions() - before), (sb.EXIT_MEMORY, 0), (value, err))
        self.assertEqual(sb.MEMORY_WAIT_SECONDS, 30)

    def test_a_probe_is_never_found_through_path(self):
        with mock.patch.dict(os.environ, {"PATH": str(self.bindir)}):
            self.assertTrue(all(os.path.isabs(path) for path in sb.MEMORY_PROBES.values()))

    def test_a_reason_with_a_control_character_is_refused(self):
        before = self.sessions()
        code, _, err = self.launch("--memory-ok", "ok\n{\"event\":\"forged\"}")
        self.assertEqual((code, self.sessions() - before, self.audit("launch.memory_ok")), (2, 0, []), err)

    def test_a_corrupt_cache_is_ignored_and_a_future_one_is_not_trusted(self):
        cache = self.world.state / sb.MEMORY_CACHE_FILE
        cache.write_text("{not json")
        code, _, err = self.launch()
        self.assertEqual(code, 0, err)
        cache.write_text(json.dumps({"at": self.world.clock.now() + 3600, "reads": [[55, 100], [55, 100]]}))
        self.calls.write_text("")
        code, _, err = self.launch(name="web-two")
        self.assertEqual(code, 0, err)
        self.assertNotIn("cached", err)
        self.assertEqual(self.calls.read_text().split().count("vm_stat"), 2)

    def test_a_cached_pair_that_moved_is_not_flat(self):
        (self.world.state / sb.MEMORY_CACHE_FILE).write_text(json.dumps({"at": self.world.clock.now() - 5, "reads": [[55, 90], [55, 100]]}))
        code, _, err = self.launch()
        self.assertEqual(code, 0, err)
        self.assertNotIn("cached", err)

    def test_s10_the_help_says_it_is_the_lanes_check_and_not_the_owners_rule(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = sb.main(["launch", "--help"])
        self.assertEqual(code, 0)
        text = " ".join(out.getvalue().split())
        self.assertRegex(text, r"lanes' safety check, not the owner's rule.*--memory-ok")


class TestLaunchNewWorkspace(TwoRepoCase):
    def launch(self, label="Acme Web", charter=None, extra=()):
        work = self.home / "checkout"
        work.mkdir(exist_ok=True)
        argv = ["launch", "web-orch2", "--agent", "orchestrator", "--dir", str(work), "--new-workspace", label,
                "--role", "orchestrator", "--repo", ACME_WEB]
        if charter:
            argv += ["--charter", str(charter)]
        return self.main(*argv, *extra)

    def test_it_creates_the_workspace_without_taking_focus_and_launches_into_it(self):
        code, out, err = self.launch()
        self.assertEqual(code, 0, err)
        create = [argv for argv in self.world.herdr.calls if argv[1:3] == ["workspace", "create"]]
        self.assertEqual(len(create), 1)
        self.assertEqual(create[0][3:], ["--cwd", str(self.home / "checkout"), "--label", "Acme Web", "--no-focus"])
        (workspace,) = self.world.herdr.created_workspaces
        self.assertFalse(workspace["focus"])
        (params,) = [p for m, p in self.world.herdr.socket_calls if m == "layout.apply"]
        self.assertEqual(params["workspace_id"], workspace["id"])
        self.assertEqual(json.loads(out)["name"], "web-orch2")

    def test_a_charter_naming_another_workspace_is_refused_before_anything_is_made(self):
        before = len(self.world.v2.sessions)
        code, _, err = self.launch(label="Acme Website", charter=1)
        self.assertEqual(code, 1)
        self.assertIn("Acme Web", err)
        self.assertIn("Acme Website", err)
        self.assertEqual((getattr(self.world.herdr, "created_workspaces", []), len(self.world.v2.sessions)), ([], before))

    def test_the_label_must_match_exactly(self):
        code, _, _ = self.launch(label="acme web", charter=1)
        self.assertEqual(code, 1)

    def test_a_matching_charter_label_is_launched(self):
        code, _, err = self.launch(charter=1)
        self.assertEqual(code, 0, err)

    def test_a_charter_with_no_workspace_line_does_not_stop_it(self):
        work = self.home / "checkout"
        work.mkdir(exist_ok=True)
        code, _, err = self.main("launch", "api-new", "--agent", "orchestrator", "--dir", str(work), "--new-workspace",
                                 "Acme API", "--role", "orchestrator", "--repo", ACME_API, "--charter", "1")
        self.assertEqual(code, 0, err)

    def test_new_workspace_and_workspace_together_are_refused(self):
        code, _, err = self.launch(extra=("--workspace", "w1"))
        self.assertEqual(code, 1)
        self.assertIn("--workspace", err)

    def test_the_fake_herdr_refuses_the_shapes_the_real_one_refuses(self):
        herdr = self.world.herdr
        for argv in (["workspace", "create", "stray"], ["workspace", "create", "--bogus"],
                     ["workspace", "create", "--focus", "--no-focus"], ["workspace", "create", "--label"]):
            with self.subTest(argv=argv):
                self.assertEqual(herdr([FAKE_HERDR] + argv).returncode, 2)


class TestRepoInKeysAndListings(TwoRepoCase):
    def test_an_intent_edit_key_names_the_repo_when_the_payload_does(self):
        payload = {"action": "edited", "issue": {"number": 7, "body": "## Intent\nnew\n", "updated_at": "2027-01-15T08:00:00Z"},
                   "sender": {"login": "alice"}, "changes": {"body": {"from": "## Intent\nold\n"}},
                   "repository": {"full_name": ACME_WEB}}
        change = sb.intent_change_fact(payload)
        self.assertEqual((change.key, change.repo), ("intent.edit:acme/web#7:2027-01-15T08:00:00Z", ACME_WEB))
        other = sb.intent_change_fact(dict(payload, repository={"full_name": ACME_API}))
        self.assertNotEqual(change.key, other.key, "the same number in two repos is two items")

    def test_pending_names_the_repo_of_an_item_when_several_are_in_play(self):
        self.world.fact("web-orch", "lab.fact:1", issue=2, repo=ACME_WEB)
        code, out, err = self.main("pending", "web-orch")
        self.assertEqual(code, 0, err)
        self.assertIn("issue web#2", out)

    def test_the_judges_context_is_the_agents_own_repos_intent_read_with_its_account(self):
        reader = sb.IntentReader(FAKE_GH, ACME_API, self.gh, self.world.clock.now, 5,
                                 accounts=sb.GhAccounts(self.world.config, self.gh, self.world.clock.now))
        web = sb.resolve_policy_context(reader, {"name": "web-coder", "issue": 2, "repo": ACME_WEB})
        api = sb.resolve_policy_context(reader, {"name": "x", "issue": 2, "repo": ACME_API})
        self.assertEqual((web["intent"], api["intent"]), ("WEB: build the landing page", "API: add the health check"))


class TestSecretNeverText(TwoRepoCase):
    """Two accounts at work, a gh that leaks the token into its own errors, and every byte the switchboard
    wrote, said or printed is searched for the fake tokens."""

    def everything(self):
        pieces = [(self.world.state / name).read_text(errors="replace")
                  for name in sorted(p.name for p in self.world.state.glob("*")) if (self.world.state / name).is_file()]
        for session in self.world.v2.sessions.values():
            pieces.extend(m.get("text") or "" for m in session["messages"])
            pieces.append(json.dumps(session["metadata"]))
        pieces.extend(t["title"] + (t["body"] or "") for t in self.world.herdr.toasts)
        pieces.extend(" ".join(argv) for argv in self.world.herdr.calls)
        pieces.extend(" ".join(argv) for argv, _ in self.gh.ran)
        return "\n".join(pieces)

    def test_across_launch_send_intent_comment_and_failures_no_token_is_ever_text(self):
        work = self.home / "checkout"
        work.mkdir()
        os.environ["HERDR_PANE_ID"] = self.world.panes["web-coder"]
        outputs = []
        for argv in (("launch", "web-new", "--agent", "coder", "--dir", str(work), "--workspace", "w1", "--repo", ACME_WEB),
                     ("intent", "acme/web#2"), ("intent", "acme/api#2"),
                     ("send", "web-orch", "--from", "cos", "--issue", "acme/web#2", "hello"),
                     ("orders", "list", "--charter", "acme/web#1"),  # PR 17: the orders read and the orders write
                     ("orders", "add", "--charter", "acme/web#1", "ship on fridays", "--by", "bob", "--from", "cos"),
                     ("orders", "remove", "--charter", "acme/web#1", "1", "--from", "cos"),
                     ("launch", "other-new", "--agent", "coder", "--dir", str(work), "--workspace", "w1", "--repo", "other/x")):
            outputs.append(self.main(*argv))
        for repo in (ACME_API, ACME_WEB):  # now every read is refused, and the refusal echoes the token it saw
            self.gh.repos[repo].token, self.gh.repos[repo].leak = "someone-elses", True
        for argv in (("intent", "acme/web#2"), ("send", "web-orch", "--from", "cos", "--issue", "acme/api#2", "again"),
                     ("orders", "list", "--charter", "acme/api#1"),
                     ("orders", "add", "--charter", "acme/web#1", "again", "--by", "bob", "--from", "cos")):
            outputs.append(self.main(*argv))
        errors = "\n".join(out + err for _, out, err in outputs)
        self.assertEqual(secrets_in(errors), [], "a command's output")
        self.assertEqual(secrets_in(self.everything()), [], "the state, the messages, the argv")
        launched = [p for m, p in self.world.herdr.socket_calls if m == "layout.apply"]
        self.assertEqual(launched[0]["root"]["env"]["GH_TOKEN"], FAKE_TOKENS["acme-ci"], "it is in the child's environment")
        self.assertIn(("repos/acme/web/issues/1", FAKE_TOKENS["acme-ci"]), self.gh.patch_tokens,
                      "the orders write ran, with the repo's own account, in the child's environment")

    def test_a_token_gh_will_not_give_names_the_account_in_the_error(self):
        self.write_config(dict(self.raw, gh_users={ACME_API: "alice-bot", ACME_WEB: "nobody"}))
        code, out, err = self.main("intent", "acme/web#2")
        self.assertNotEqual(code, 0)
        self.assertIn("nobody", err)
        self.assertEqual(secrets_in(out + err + self.everything()), [])

    def test_a_token_is_never_in_a_gh_argv(self):
        self.main("intent", "acme/web#2")
        for argv, _ in self.gh.ran:
            self.assertEqual(secrets_in(" ".join(argv)), [], argv)
            self.assertIn(argv[1], ("api", "auth"))
            if argv[1] == "auth":
                self.assertEqual(argv[2:4], ["token", "--user"])


class TestOrdersManyRepos(TwoRepoCase):
    """PR 17 on PR 15's semantics: two repos, a charter #1 in each with different orders, one gh account each."""

    API_ORDER = "api: approve deploys (ordered by alice, 2027-01-05)"
    WEB_ORDER = "web: never touch billing (ordered by bob, 2027-01-06)"

    def setUp(self):
        super().setUp()
        for repo, order in ((ACME_API, self.API_ORDER), (ACME_WEB, self.WEB_ORDER)):
            self.gh.repos[repo].bodies = {1: ORDERS_CHARTER_BODY + "\n## Standing orders\n\n- %s\n" % order}
        self.world.intents = sb.IntentReader(FAKE_GH, ACME_API, self.gh, self.world.clock.now, 5,
                                             accounts=sb.GhAccounts(self.world.config, self.gh, self.world.clock.now))
        self.world.engine = self.world.new_engine()

    def facts(self):
        self.world.engine.discover(self.world.clock.now())
        return {f.recipient: f for f in self.world.engine.collect_facts()[0] if f.kind == "orders"}

    def test_a_qualified_charter_reads_that_repo_with_that_repos_account(self):
        code, out, err = self.main("orders", "list", "--charter", "acme/web#1")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines(), ["1. " + self.WEB_ORDER])
        code, out, _ = self.main("orders", "list", "--charter", "acme/api#1", "--json")
        self.assertEqual(json.loads(out), {"charter": 1, "repo": ACME_API, "orders": [{"number": 1, "text": self.API_ORDER}]})
        tokens = {env.get("GH_TOKEN") for env in self.gh.envs if env}
        self.assertTrue({FAKE_TOKENS["alice-bot"], FAKE_TOKENS["acme-ci"]} <= tokens)

    def test_a_bare_number_is_the_callers_repo_and_is_refused_for_one_with_none(self):
        self.as_agent("web-orch")
        code, out, _ = self.main("orders", "list", "--charter", "1")
        self.assertEqual(out.splitlines(), ["1. " + self.WEB_ORDER])
        self.as_agent("cos")
        code, out, err = self.main("orders", "list", "--charter", "1")
        self.assertNotEqual(code, 0)
        self.assertIn("acme/api#1", err)
        self.assertIn("acme/web#1", err)
        code, _, err = self.main("orders", "add", "--charter", "1", "x", "--by", "alice")
        self.assertNotEqual(code, 0)
        self.assertEqual(getattr(self.gh.repos[ACME_WEB], "patches", []), [])

    def test_the_chief_of_staff_writes_only_the_named_repo_with_its_account_and_audits_the_repo(self):
        self.as_agent("cos")
        code, out, err = self.main("orders", "add", "--charter", "acme/web#1", "ship on fridays", "--by", "bob")
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(sb.parse_orders(self.gh.repos[ACME_WEB].body(1))[-1], "ship on fridays (ordered by bob, 2027-01-15)")
        self.assertEqual(sb.parse_orders(self.gh.repos[ACME_API].body(1)), [self.API_ORDER])
        self.assertEqual(getattr(self.gh.repos[ACME_API], "patches", []), [])
        events = [e for e in self.world.audit() if e["event"] == "orders.add"]
        self.assertTrue(events)
        self.assertTrue(all(e["subject"] == "charter:acme/web#1" for e in events), events)
        self.assertIn(ACME_WEB, [(e["detail"] or {}).get("repo") for e in events])
        code, out, _ = self.main("orders", "remove", "--charter", "acme/web#1", "2")
        self.assertEqual(code, 0)
        self.assertEqual(sb.parse_orders(self.gh.repos[ACME_WEB].body(1)), [self.WEB_ORDER])

    def test_a_refusal_names_the_repo_in_its_audit_too(self):
        self.as_agent("web-orch")
        code, _, _ = self.main("orders", "add", "--charter", "acme/web#1", "widen it")
        self.assertNotEqual(code, 0)
        refused = [e for e in self.world.audit() if e["event"] == "orders.refused"]
        self.assertEqual([e["subject"] for e in refused], ["charter:acme/web#1"])

    def test_each_orchestrator_gets_only_its_own_repos_orders_under_a_key_naming_the_repo(self):
        found = self.facts()
        self.assertEqual(sorted(found), ["api-orch", "web-orch"])
        self.assertEqual((found["api-orch"].summary, found["web-orch"].summary), (self.API_ORDER, self.WEB_ORDER))
        self.assertEqual((found["api-orch"].repo, found["web-orch"].repo), (ACME_API, ACME_WEB))
        digest = hashlib.sha256(self.WEB_ORDER.encode("utf-8")).hexdigest()[:8]
        self.assertEqual(found["web-orch"].key, "orders:acme/web#1:%s:start" % digest)

    def test_the_note_names_the_charter_with_its_repo_when_several_repos_are_watched(self):
        self.world.engine.run_pass()
        texts = [t for t in self.texts("web-orch") if "standing orders" in t]
        self.assertEqual(len(texts), 1, self.texts("web-orch"))
        self.assertIn("(charter web#1)", texts[0])
        self.assertIn(self.WEB_ORDER, texts[0])
        self.assertNotIn(self.API_ORDER, texts[0])

    def test_one_account_fault_is_the_control(self):
        os.environ[sb.FAULT_ENV] = "one-account"
        self.world.engine.discover(self.world.clock.now())
        facts = self.world.engine.collect_facts()[0]
        self.assertEqual([f for f in facts if f.kind == "orders"], [], "the default token reads neither repo")

    def test_the_judge_recognises_an_edit_of_the_charter_in_its_own_repo_by_every_spelling(self):
        own = {(ACME_WEB, 1)}
        for command in ("gh issue edit 1 --repo acme/web --body x", "gh issue edit 1 -R acme/web -b x",
                        "gh -R acme/web issue edit 1 -b x", "gh issue edit https://github.com/acme/web/issues/1 -b x",
                        "gh issue edit 1 -b x", "gh api repos/acme/web/issues/1 --method PATCH -f body=x"):
            with self.subTest(command=command):
                self.assertEqual(sb.charter_edit_target(command, own), 1)

    def test_an_issue_of_another_repo_with_the_same_number_is_not_that_charter(self):
        own = {(ACME_WEB, 1)}
        for command in ("gh issue edit 1 --repo acme/api --body x", "gh api repos/acme/api/issues/1 --method PATCH -f body=x",
                        "gh -R acme/api issue edit 1 -b x"):
            with self.subTest(command=command):
                self.assertIsNone(sb.charter_edit_target(command, own))
