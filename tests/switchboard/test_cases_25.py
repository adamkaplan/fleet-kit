"""Test classes moved out of bin/test-switchboard (text unchanged): cases_25."""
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


class IntentCase(Base):
    """A world with a fake GitHub: charter 1, ask 2 under it, work item 3 under the ask."""

    ISSUES = {
        "1": {"intent": None},
        "2": {"intent": "Fix the agents", "done_when": "both answer", "parent": 1},
        "3": {"intent": "Fix the second one", "parent": 2},
        "4": {"intent": None, "parent": 1},
        "5": {"intent": "Another ask", "done_when": "it is done", "parent": 1},
    }

    def setUp(self):
        super().setUp()
        self.config = {"gh": FAKE_GH, "intent_repo": FAKE_REPO}
        self.world = World(self, agents=("platform", "coder"), config=self.config)
        self.gh = FakeGH(self.ISSUES, {1}, self.world.clock)
        self.reader = sb.IntentReader(FAKE_GH, FAKE_REPO, self.gh, self.world.clock.now, 5)
        self.world.intents = self.reader
        self.world.engine = self.world.new_engine()

    def tick(self, seconds):
        self.world.tick(seconds)


class TestGithubReadGate(IntentCase):
    """What stands between the daemon and `gh api` for reads (#130): a read GitHub answers 304 to costs nothing, a rate-limited account's optional reads
    wait until its limit resets (none is exempt), the Intent cache is trusted longer only under a live forwarder, and every call is counted."""

    def setUp(self):
        super().setUp()
        self.accounts = sb.GhAccounts({"gh": FAKE_GH, "call_timeout_seconds": 5, "gh_users": {}}, self.gh, self.world.clock.now, environ={})
        self.accounts.conditional = True
        self.reader = sb.IntentReader(FAKE_GH, FAKE_REPO, self.gh, self.world.clock.now, 5, accounts=self.accounts)
        self.audit = sb.AuditLog(self.world.audit_path)
        self.accounts.audit = self.audit

    def reads(self):
        return self.gh.__dict__.get("http", {}).get("http", 0)

    def test_a_second_read_of_an_unchanged_issue_is_answered_304_and_costs_nothing(self):
        first = self.reader.issue(2)
        self.tick(sb.INTENT_TTL + 1)
        again = self.reader.issue(2)
        self.assertEqual((again.intent, again.done_when), (first.intent, first.done_when))
        self.assertEqual((self.reads(), self.gh.http.get("not_modified")), (2, 1), "two requests, the second a 304")
        summary = self.accounts.call_summary(self.world.clock.now())
        self.assertEqual(summary["not_modified"], 1)

    def test_a_changed_issue_is_read_in_full_not_served_from_the_old_answer(self):
        self.reader.issue(2)
        self.gh.edit(2, intent="A new line")
        self.tick(sb.INTENT_TTL + 1)
        self.assertEqual(self.reader.issue(2).intent, "A new line")
        self.assertFalse(self.gh.http.get("not_modified"))

    def test_the_intent_is_trusted_for_half_an_hour_only_under_the_forwarder_that_cached_it(self):
        generation = [1]
        self.reader.live = lambda repo: generation[0]
        self.reader.issue(2)
        self.tick(1700)
        self.reader.issue(2)
        self.assertEqual(self.reads(), 1, "live forwarder: still trusted at 1700 s")
        self.tick(200)
        self.reader.issue(2)
        self.assertEqual(self.reads(), 2, "past 1800 s: read again")
        self.tick(400)
        generation[0] = 2   # the forwarder restarted: whatever it missed in the gap is not trusted
        self.reader.issue(2)
        self.assertEqual(self.reads(), 3)
        generation[0] = None   # the forwarder is down: the short time applies
        self.tick(310)
        self.reader.issue(2)
        self.assertEqual(self.reads(), 4)

    def test_without_a_forwarder_the_short_time_applies(self):
        self.reader.issue(2)
        self.tick(sb.INTENT_TTL - 5)
        self.reader.issue(2)
        self.assertEqual(self.reads(), 1)
        self.tick(10)
        self.reader.issue(2)
        self.assertEqual(self.reads(), 2)

    def limited(self, now, reset_in=600, status="403 Forbidden"):
        reset = int(now + reset_in)
        text = "HTTP/2.0 %s\r\nX-Ratelimit-Remaining: 0\r\nX-Ratelimit-Reset: %d\r\n\r\n{\"message\": \"API rate limit exceeded\"}" % (status, reset)
        return subprocess.CompletedProcess([], 1, text, "gh: API rate limit exceeded (HTTP 403)")

    def test_a_spent_limit_pauses_optional_reads_of_the_account_until_it_resets_and_is_said_once(self):
        calls = []
        now = self.world.clock.now

        def runner(argv, **kw):
            calls.append(argv)
            return self.limited(now())
        accounts = sb.GhAccounts({"gh": FAKE_GH, "call_timeout_seconds": 5, "gh_users": {}}, runner, now, environ={})
        accounts.conditional = True
        accounts.audit = self.audit
        reader = sb.IntentReader(FAKE_GH, FAKE_REPO, runner, now, 5, accounts=accounts)
        with self.assertRaises(sb.IntentError):
            reader.issue(2)                      # the read that learns the limit is spent
        self.assertEqual(len(calls), 1)
        for number in (2, 3, 2):
            with self.assertRaises(sb.IntentError) as caught:
                reader.issue(number)
            self.assertEqual(caught.exception.reason, "unavailable")
            self.assertIn("rate limited until", str(caught.exception))
        self.assertEqual(len(calls), 1, "no process was started while it is paused")
        self.assertEqual(len([e for e in self.world.audit() if e["event"] == "github.rate_limited"]), 1, "said once")
        self.assertEqual(accounts.call_summary(now())["paused"].keys(), {"default"})
        # #367: no read is exempt any more: the unused `essential` flag is gone
        self.assertNotIn("essential", inspect.signature(accounts.read).parameters)
        self.tick(601)
        calls_before = len(calls)
        with self.assertRaises(sb.IntentError):
            reader.issue(2)
        self.assertEqual(len(calls), calls_before + 1, "resumed: the read is tried again")
        self.assertEqual(len([e for e in self.world.audit() if e["event"] == "github.rate_resumed"]), 1)

    def test_the_pause_is_per_account(self):
        now = self.world.clock.now
        seen = []

        def runner(argv, **kw):
            seen.append((kw.get("env") or {}).get("GH_TOKEN"))
            return self.limited(now()) if (kw.get("env") or {}).get("GH_TOKEN") == "tok-a" else self.gh(argv, **kw)
        config = {"gh": FAKE_GH, "call_timeout_seconds": 5, "gh_users": {"acme/*": "account-a", FAKE_REPO: "account-b"}}
        accounts = sb.GhAccounts(config, runner, now, environ={})
        accounts.conditional = True
        accounts._tokens = {"account-a": (now() + 9999, "tok-a"), "account-b": (now() + 9999, "tok-b")}
        accounts.read(runner, "repos/acme/other/issues/1", "acme/other", 5)
        with self.assertRaises(sb.GhRateLimited):
            accounts.read(runner, "repos/acme/other/issues/1", "acme/other", 5)
        self.assertEqual(accounts.read(runner, "repos/%s/issues/2" % FAKE_REPO, FAKE_REPO, 5).returncode, 0, "the other account reads on")

    def test_a_plain_read_has_the_old_command_line_and_still_pauses_when_gh_says_the_limit_is_spent(self):
        now = self.world.clock.now
        seen = []

        def runner(argv, **kw):
            seen.append(list(argv))
            return subprocess.CompletedProcess(argv, 1, "", "gh: API rate limit exceeded for user ID 1 (HTTP 403)")
        accounts = sb.GhAccounts({"gh": FAKE_GH, "call_timeout_seconds": 5, "gh_users": {}}, runner, now, environ={})   # conditional is off: a one-shot command or a test
        accounts.read(runner, "repos/%s/issues/2" % FAKE_REPO, FAKE_REPO, 5)
        self.assertEqual(seen, [[FAKE_GH, "api", "repos/%s/issues/2" % FAKE_REPO]])
        with self.assertRaises(sb.GhRateLimited):
            accounts.read(runner, "repos/%s/issues/2" % FAKE_REPO, FAKE_REPO, 5)

    def test_the_pass_leaves_the_record_status_reads_and_status_prints_the_lines(self):
        engine = self.world.engine
        engine.accounts = self.accounts
        self.reader.issue(2)
        sb.record_github_calls(engine)
        lines = sb.github_calls_status(self.world.state, self.world.clock.now())
        self.assertRegex(lines[0], r"^github calls/min by account: default 1 \(issues/# 1\)")
        self.tick(300)
        self.assertIn("the daemon is not passing", sb.github_calls_status(self.world.state, self.world.clock.now())[0])
        report = {"github_calls": lines, "agents": {"ok": True, "list": []}}
        self.assertIn("github calls/min by account", "\n".join(l for l in ["      " + t for t in report["github_calls"]]))

    def test_the_hub_read_of_a_paused_account_is_unavailable_and_starts_no_process(self):
        now = self.world.clock.now
        calls = []

        def runner(argv, **kw):
            calls.append(argv)
            return self.limited(now())
        accounts = sb.GhAccounts({"gh": FAKE_GH, "call_timeout_seconds": 5, "gh_users": {}}, runner, now, environ={})
        accounts.conditional = True
        hub = sb.GitHubHub(self.world.config, self.world.state, self.audit, runner, None, now)
        hub.accounts = accounts
        with self.assertRaises(sb.GitHubUnavailable):
            hub.gh_api("repos/%s/issues/1" % FAKE_REPO, paginate=False)
        with self.assertRaises(sb.GitHubUnavailable) as caught:
            hub.gh_api("repos/%s/issues/2" % FAKE_REPO, paginate=False)
        self.assertEqual(len(calls), 1)
        self.assertIn("rate limited until", str(caught.exception))
        self.assertEqual(accounts.call_summary(now())["last_minute"]["default"], {"issues/#": 1}, "a hub read is counted")

    def test_the_daemon_turns_conditional_reads_on_and_nothing_else_does(self):
        engine = types.SimpleNamespace(accounts=self.accounts)
        self.accounts.conditional = False
        sb.enable_conditional_reads(engine)
        self.assertTrue(self.accounts.conditional)
        sb.enable_conditional_reads(types.SimpleNamespace())   # no accounts: nothing happens

    def test_a_long_moving_or_oversized_answer_is_not_remembered_and_the_memory_is_bounded(self):
        now = self.world.clock.now
        body = {"v": "x"}

        def runner(argv, **kw):
            return subprocess.CompletedProcess(argv, 0, 'HTTP/2.0 200 OK\r\nEtag: W/"t"\r\n\r\n' + json.dumps(body), "")
        accounts = sb.GhAccounts({"gh": FAKE_GH, "call_timeout_seconds": 5, "gh_users": {}}, runner, now, environ={})
        accounts.conditional = True
        accounts.read(runner, "repos/%s/issues/comments?since=2027-01-01" % FAKE_REPO, FAKE_REPO, 5)
        self.assertEqual(len(accounts.etags), 0, "a since= window never repeats")
        body["v"] = "y" * (sb.GH_ETAG_BODY_MAX + 10)
        accounts.read(runner, "repos/%s/issues/1" % FAKE_REPO, FAKE_REPO, 5)
        self.assertEqual(len(accounts.etags), 0, "an oversized answer is not kept")
        body["v"] = "z"
        for number in range(sb.GH_ETAG_MAX + 5):
            accounts.read(runner, "repos/%s/issues/%d" % (FAKE_REPO, number), FAKE_REPO, 5)
        self.assertEqual(len(accounts.etags), sb.GH_ETAG_MAX)
        body["v"] = "q" * (sb.GH_ETAG_BODY_MAX - 100)
        for number in range(1000, 1000 + 60):
            accounts.read(runner, "repos/%s/issues/%d" % (FAKE_REPO, number), FAKE_REPO, 5)
        self.assertLessEqual(sum(len(v[1]) for v in accounts.etags.values()), sb.GH_ETAG_BYTES_MAX)

    def test_a_304_with_nothing_remembered_is_an_ordinary_failure_and_a_paginated_read_is_never_conditional(self):
        now = self.world.clock.now
        seen = []

        def runner(argv, **kw):
            seen.append(list(argv))
            return subprocess.CompletedProcess(argv, 1, "HTTP/2.0 304 Not Modified\r\n\r\n", "gh: HTTP 304")
        accounts = sb.GhAccounts({"gh": FAKE_GH, "call_timeout_seconds": 5, "gh_users": {}}, runner, now, environ={})
        accounts.conditional = True
        done = accounts.read(runner, "repos/%s/issues/1" % FAKE_REPO, FAKE_REPO, 5)
        self.assertEqual(done.returncode, 1)
        accounts.read(runner, "repos/%s/issues" % FAKE_REPO, FAKE_REPO, 5, paginate=True)
        self.assertEqual(seen[1], [FAKE_GH, "api", "--paginate", "repos/%s/issues" % FAKE_REPO])

    def test_an_essential_read_that_hits_the_limit_never_shortens_a_longer_pause(self):
        accounts = self.accounts
        accounts._pause("default", self.world.clock.now() + 1000, 403)
        accounts._pause("default", self.world.clock.now() + 100, 403)
        self.assertEqual(accounts.paused["default"], self.world.clock.now() + 1000)

    def test_a_header_with_unicode_digits_is_no_reset(self):
        now = self.world.clock.now()
        self.assertEqual(sb.GhAccounts._limit_reset(429, {"retry-after": "\u00b2"}, "", now), now + sb.GH_LIMIT_DEFAULT_PAUSE)

    def test_only_the_daemon_turns_conditional_reads_on(self):
        self.assertFalse(sb.GhAccounts({"gh": FAKE_GH}, None, time.time, environ={}).conditional)

    def test_a_403_that_is_not_the_limit_pauses_nothing(self):
        now = self.world.clock.now

        def runner(argv, **kw):
            return subprocess.CompletedProcess(argv, 1, "HTTP/2.0 403 Forbidden\r\nX-Ratelimit-Remaining: 4000\r\n\r\n{\"message\": \"Resource not accessible\"}", "gh: HTTP 403")
        accounts = sb.GhAccounts({"gh": FAKE_GH, "call_timeout_seconds": 5, "gh_users": {}}, runner, now, environ={})
        accounts.conditional = True
        for _ in range(3):
            accounts.read(runner, "repos/%s/issues/2" % FAKE_REPO, FAKE_REPO, 5)
        self.assertEqual(accounts.call_summary(now())["paused"], {})

    def test_a_retry_after_and_a_429_set_the_pause_and_a_reset_in_the_past_still_waits_a_little(self):
        now = self.world.clock.now()
        until = sb.GhAccounts._limit_reset(429, {"retry-after": "90"}, "", now)
        self.assertEqual(until, now + 90)
        self.assertEqual(sb.GhAccounts._limit_reset(403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(int(now) - 500)}, "", now), now + sb.GH_LIMIT_MIN_PAUSE)
        self.assertEqual(sb.GhAccounts._limit_reset(403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(int(now) + 10 ** 7)}, "", now), now + sb.GH_LIMIT_MAX_PAUSE)
        self.assertIsNone(sb.GhAccounts._limit_reset(403, {"x-ratelimit-remaining": "10"}, "forbidden", now))

    def test_the_counter_and_the_status_lines_show_calls_by_account_and_endpoint(self):
        self.reader.issue(2)
        self.reader.issue(3)
        self.reader.parent(3)
        summary = self.accounts.call_summary(self.world.clock.now())
        self.assertEqual(summary["last_minute"]["default"], {"issues/#": 2, "issues/#/parent": 1})
        state = self.world.state
        (state / sb.GITHUB_CALLS_FILE).write_text(json.dumps(dict(summary, paused={"default": sb.iso(self.world.clock.now() + 600)})))
        lines = sb.github_calls_status(state, self.world.clock.now())
        self.assertRegex(lines[0], r"^github calls/min by account: default 3 \(issues/# 2, issues/#/parent 1\) \(5-min average \d+/min; 0 not modified\)$")
        self.assertRegex(lines[1], r"^github: rate limited until \d\d:\d\d, reads paused")

    def test_an_answer_without_a_header_block_passes_through_untouched(self):
        plain = lambda argv, **kw: subprocess.CompletedProcess(argv, 0, '{"a": 1}', "")
        accounts = sb.GhAccounts({"gh": FAKE_GH, "call_timeout_seconds": 5, "gh_users": {}}, plain, self.world.clock.now, environ={})
        accounts.conditional = True
        done = accounts.read(plain, "repos/%s/issues/1" % FAKE_REPO, FAKE_REPO, 5)
        self.assertEqual(done.stdout, '{"a": 1}')

    def test_a_sub_issue_event_forgets_both_ends_so_a_long_trusted_tree_is_not_stale(self):
        hub = sb.GitHubHub(self.world.config, self.world.state, self.audit, self.gh, None, self.world.clock.now)
        hub.engine = types.SimpleNamespace(intents=self.reader)
        self.reader.ask_of(3)
        self.assertIn(("parent", FAKE_REPO, 3), self.reader._cache)
        hub.note_issue_edit("sub_issues", FAKE_REPO, {"sub_issue": {"number": 3}, "parent_issue": {"number": 2}})
        self.assertNotIn(("parent", FAKE_REPO, 3), self.reader._cache)
        self.assertNotIn(("issue", FAKE_REPO, 2), self.reader._cache)

    def test_the_hub_reads_through_the_engines_gate(self):
        engine = types.SimpleNamespace(accounts=self.accounts, intents=self.reader, sources=[], now=self.world.clock.now, discover=lambda now: None)
        hub = sb.GitHubHub(self.world.config, self.world.state, self.audit, self.gh, None, self.world.clock.now)
        hub.attach(engine)
        self.assertIs(hub.accounts, self.accounts)
        self.assertEqual(self.reader.live, hub.forwarder_generation)


class TestIntentLiveSilence(IntentCase):
    """#367: a forwarder that is alive but has heard nothing for N minutes does not give an Intent the long trust."""

    def reads(self):
        return len(self.gh.calls)

    def hub_with_forwarder(self, last_event):
        hub = sb.GitHubHub(self.world.config, self.world.state, None, self.gh, None, self.world.clock.now)
        hub.config["intent_live_silence_minutes"] = 10
        watch = hub.watches.setdefault(FAKE_REPO, sb.Watch(FAKE_REPO))
        watch.proc, watch.starts, watch.started, watch.last_event = types.SimpleNamespace(poll=lambda: None, pid=1), 1, self.world.clock.now() - 3600, last_event
        self.reader.live = hub.forwarder_generation
        return hub, watch

    def test_s3_a_silent_live_forwarder_gets_only_the_short_trust(self):
        self.hub_with_forwarder(self.world.clock.now() - 3000)       # alive for an hour, last event 50 minutes ago
        self.reader.issue(2)
        self.tick(301)
        self.reader.issue(2)
        self.assertEqual(self.reads(), 2, "301 s: read again (the long trust is not given)")

    def test_s4_a_live_forwarder_that_hears_events_keeps_the_long_trust(self):
        hub, watch = self.hub_with_forwarder(self.world.clock.now() - 60)
        self.reader.issue(2)
        self.tick(500)
        watch.last_event = self.world.clock.now()                    # an event arrives
        self.tick(500)
        self.reader.issue(2)
        self.assertEqual(self.reads(), 1, "1000 s: served from the cache")

    def test_the_receive_path_stamps_the_watch_with_the_time_of_the_event(self):
        hub, watch = self.hub_with_forwarder(None)
        hub.engine = types.SimpleNamespace(intents=self.reader, sources=[], now=self.world.clock.now)
        self.assertIsNone(hub.forwarder_generation(FAKE_REPO))       # started an hour ago, nothing heard: silent
        with mock.patch.object(hub, "_verified_repo", return_value=FAKE_REPO):
            code, _ = hub.receive("/github", {"X-Hub-Signature-256": "sha256=x", "X-GitHub-Event": "ping"}, b'{"zen": "x"}')
        self.assertEqual(code, 202)
        self.assertEqual(watch.last_event, self.world.clock.now())
        self.assertEqual(hub.forwarder_generation(FAKE_REPO), 1)     # the event is what keeps the long trust

    def test_a_zero_keeps_the_old_rule_and_an_event_time_ends_the_silence(self):
        hub, watch = self.hub_with_forwarder(None)
        hub.config["intent_live_silence_minutes"] = 0
        self.assertEqual(hub.forwarder_generation(FAKE_REPO), 1)     # 0 = trusted as before
        hub.config["intent_live_silence_minutes"] = 10
        self.assertIsNone(hub.forwarder_generation(FAKE_REPO))       # started an hour ago, nothing heard
        watch.last_event = self.world.clock.now()
        self.assertEqual(hub.forwarder_generation(FAKE_REPO), 1)


class TestIntentReader(IntentCase):
    def test_reads_the_intent_lines_of_an_issue(self):
        issue = self.reader.issue(2)
        self.assertEqual((issue.intent, issue.done_when, issue.charter), ("Fix the agents", "both answer", False))
        self.assertTrue(self.reader.issue(1).charter)

    def test_a_work_item_resolves_to_its_ask_and_the_charter_is_never_repeated(self):
        self.assertEqual(self.reader.ask_of(3), (2, 3))
        self.assertEqual(self.reader.ask_of(2), (2, None))
        ask, ask_lines, work, work_lines = self.reader.header(3)
        self.assertEqual((ask, work), (2, 3))
        self.assertEqual(ask_lines, ["Ask #2 Intent: Fix the agents", "Done when: both answer"])
        self.assertEqual(work_lines, ["Work item #3 Intent: Fix the second one"])
        self.assertIsNone(self.reader.header(1))

    def test_missing_intent_renders_as_such(self):
        self.assertEqual(self.reader.header(4)[1], ["Ask #4: no intent recorded"])
        self.gh.issues[2]["done_when"] = None
        self.reader.invalidate(2)
        self.assertEqual(self.reader.header(2)[1], ["Ask #2 Intent: Fix the agents", "Done when: not recorded"])

    def test_the_cache_serves_until_invalidated_or_expired(self):
        self.reader.issue(2)
        calls = len(self.gh.calls)
        self.gh.edit(2, intent="Changed")
        self.assertEqual(self.reader.issue(2).intent, "Fix the agents")
        self.assertEqual(len(self.gh.calls), calls)
        self.reader.invalidate(2)
        self.assertEqual(self.reader.issue(2).intent, "Changed")
        self.assertEqual(self.reader.issue(2).updated_at, self.gh.updated[2])
        self.world.clock.t += sb.INTENT_TTL + 1
        self.gh.edit(2, intent="Again")
        self.assertEqual(self.reader.issue(2).intent, "Again")

    def test_a_failed_read_is_not_cached(self):
        self.gh.down = True
        with self.assertRaises(sb.IntentError):
            self.reader.issue(2)
        self.gh.down = False
        self.assertEqual(self.reader.issue(2).intent, "Fix the agents")

    def test_it_only_ever_issues_plain_gets(self):
        self.reader.header(3)
        self.reader.open_asks(1)
        for argv in self.gh.calls:
            self.assertEqual(argv[:2], [FAKE_GH, "api"])
            self.assertFalse({"-X", "-f", "-F", "--input", "--method", "--field"} & set(argv), argv)  # plain GET: no mutating flag
        self.assertNotRegex(class_source("IntentReader"), r"\"(-X|-f|-F|--method|--input|--field)\"")

    def test_open_asks_are_the_open_sub_issues_of_a_charter(self):
        self.gh.issues[5]["state"] = "closed"
        self.assertEqual([i.number for i in self.reader.open_asks(1)], [2, 4])

    def test_missing_intent_lists_the_chain_without_the_charter(self):
        self.assertEqual(self.reader.missing_intent(4), [4])
        self.assertEqual(self.reader.missing_intent(3), [])
        self.assertEqual(self.reader.missing_intent(1), [])

    def test_invalid_config_is_refused(self):
        for raw in ({"intent_repo": "not a repo"}, {"intent_repo": 7}, {"intent_required": "yes"}, {"gh": ""}):
            with self.subTest(raw=raw), self.assertRaises(sb.ConfigError):
                sb.validate_config(raw)
        self.assertEqual(sb.validate_config({"intent_repo": "a/b"})["intent_required"], True)


class TestIntentCompose(IntentCase):
    def section(self):
        return sb.section_resolver(self.world.engine, None)

    def compose(self, facts):
        return sb.compose("platform", facts, section=self.section())

    def test_an_item_about_a_work_item_sits_under_its_ask(self):
        text, _ = self.compose([fact("a", issue=3, sender="coder", summary="PR up")])
        self.assertEqual(text.splitlines()[1:], [
            "", "Ask #2 Intent: Fix the agents", "Done when: both answer",
            "Work item #3 Intent: Fix the second one", "- lab.fact from coder (issue #3): PR up"])

    def test_several_asks_get_one_section_each_never_interleaved(self):
        text, _ = self.compose([
            fact("a", EPOCH, issue=2), fact("b", EPOCH + 1, issue=5), fact("c", EPOCH + 2, issue=2),
            fact("d", EPOCH + 3, issue=3)])
        lines = text.splitlines()
        heads = [i for i, line in enumerate(lines) if line.startswith("Ask #")]
        self.assertEqual([lines[i][:6] for i in heads], ["Ask #2", "Ask #5"])
        ask2, ask5 = lines[heads[0]:heads[1]], lines[heads[1]:]
        self.assertEqual(sum("(issue #" in line for line in ask2), 3)
        self.assertEqual(sum("(issue #" in line for line in ask5), 1)
        self.assertTrue(all("issue #5" not in line for line in ask2))
        self.assertLessEqual(len([line for line in ask2 if line and not line.startswith("- ")]), 4)

    def test_facts_without_an_issue_get_no_header_and_come_first(self):
        text, _ = self.compose([fact("a", EPOCH + 1, issue=2), fact("b", EPOCH)])
        lines = text.splitlines()
        self.assertEqual(lines[1], "- lab.fact from the fleet: s b")
        self.assertEqual(sum(line.startswith("Ask #") for line in lines), 1)

    def test_the_charter_is_never_repeated(self):
        text, _ = self.compose([fact("a", issue=1)])
        self.assertNotIn("Ask #", text)
        self.assertIn("(issue #1)", text)

    def test_missing_intent_says_so(self):
        text, _ = self.compose([fact("a", issue=4)])
        self.assertIn("Ask #4: no intent recorded", text)

    def test_an_unreachable_github_does_not_stop_the_message(self):
        self.gh.down = True
        text, carried = self.compose([fact("a", issue=2)])
        self.assertIn("Ask #2: intent unavailable", text)
        self.assertEqual(len(carried), 1)

    def test_no_intent_header_fault_omits_headers(self):
        os.environ[sb.FAULT_ENV] = "no-intent-header"
        self.assertIsNone(self.section())
        text, _ = sb.compose("platform", [fact("a", issue=2)], section=self.section())
        self.assertNotIn("Ask #", text)

    def test_the_fault_only_works_in_the_lab(self):
        os.environ[sb.FAULT_ENV] = "no-intent-header"
        os.environ.pop(sb.LAB_ENV)
        self.assertIsNotNone(self.section())

    def test_the_engine_delivers_with_the_headers(self):
        self.world.fact("platform", "lab.fact:1", "hello", issue=3, **{"from": "coder"})
        self.tick(90)
        self.world.engine.run_pass()
        (admitted,) = self.world.admissions("platform")
        self.assertIn("Ask #2 Intent: Fix the agents", admitted["text"])

    def test_without_an_ask_repo_nothing_changes(self):
        world = World(self)
        self.assertIsNone(world.engine.intents)
        self.assertIsNone(sb.section_resolver(world.engine, None))


class TestIntentSend(IntentCase):
    def setUp(self):
        super().setUp()
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": FAKE_GH, "intent_repo": FAKE_REPO})

    def route(self, argv, **kwargs):
        return self.gh(argv) if argv[0] == FAKE_GH else self.world.route(argv, **kwargs)

    def main(self, *argv):
        with captured() as (out, err):
            code = sb.main(list(argv), runner=self.route, now=self.world.clock.now, wait=lambda sock, s: False)
        return code, out.getvalue(), err.getvalue()

    def test_send_refuses_without_an_issue_and_writes_nothing(self):
        code, _, err = self.main("send", "platform", "--from", "coder", "hi")
        self.assertEqual(code, sb.EXIT_USAGE)
        self.assertIn("send needs --issue", err)
        self.assertEqual(self.world.v2.writes, [])

    def test_send_with_an_issue_delivers_under_its_ask(self):
        os.environ[sb.LAB_ENV] = "1"
        code, _, err = self.main("send", "platform", "--from", "coder", "--issue", "3", "PR", "is", "up")
        self.assertEqual(code, 0, err)
        (admitted,) = self.world.admissions("platform")
        self.assertIn("Ask #2 Intent: Fix the agents\nDone when: both answer\nWork item #3", admitted["text"])

    def test_with_an_issue_the_ask_sections_count_toward_the_allowed_length(self):
        os.environ[sb.LAB_ENV] = "1"
        self.enterContext(mock.patch.dict(os.environ, {"FLEET_STRICT_MESSAGE_TOO_LONG": "1"}))
        code, _, err = self.main("send", "platform", "--from", "coder", "--issue", "3", "x" * 3950)
        self.assertEqual(code, sb.EXIT_USAGE)
        allowed = int(re.search(r"allowed text for this message is (\d+) characters", err).group(1))
        self.assertLess(allowed, 3900)                      # the Intent block and the header are not free
        self.assertEqual(self.world.admissions("platform"), [])
        self.world.tick(1)
        code, _, err = self.main("send", "platform", "--from", "coder", "--issue", "3", "y" * allowed)
        self.assertEqual(code, 0, err)
        (admitted,) = self.world.admissions("platform")
        self.assertNotIn("[cut at", admitted["text"])
        self.assertIn("y" * allowed, admitted["text"])

    def test_intent_required_false_turns_the_refusal_off(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": FAKE_GH,
                           "intent_repo": FAKE_REPO, "intent_required": False})
        self.assertEqual(self.main("send", "platform", "--from", "coder", "hi")[0], 0)

    def test_without_an_ask_repo_send_needs_no_issue(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        self.assertEqual(self.main("send", "platform", "--from", "coder", "hi")[0], 0)

    def test_the_refusal_is_the_safeguard(self):
        with mock.patch.object(sb, "intent_refusal", lambda config, issue: None):
            self.assertEqual(self.main("send", "platform", "--from", "coder", "hi")[0], 0)


class TestIntentCLI(IntentCase):
    def setUp(self):
        super().setUp()
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": FAKE_GH, "intent_repo": FAKE_REPO})
        self.cos = self.world.add_agent("chief-of-staff", fleet={"role": "chief-of-staff"})
        self.world.add_agent("platform2", fleet={"role": "orchestrator", "charter": 1})
        self.world.add_agent("orch", fleet={"role": "orchestrator", "charter": 1})
        self.world.add_agent("worker", fleet={"role": "coder", "issue": 3})

    def main(self, *argv):
        def route(argv, **kwargs):
            return self.gh(argv) if argv[0] == FAKE_GH else self.world.route(argv, **kwargs)
        with captured() as (out, err):
            code = sb.main(list(argv), runner=route, now=self.world.clock.now, wait=lambda sock, s: False)
        return code, out.getvalue(), err.getvalue()

    def as_agent(self, name):
        os.environ["HERDR_PANE_ID"] = self.world.panes[name]

    def test_intent_prints_the_ask_and_the_work_item(self):
        code, out, _ = self.main("intent", "3")
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), ["Ask #2 Intent: Fix the agents", "Done when: both answer",
                                            "Work item #3 Intent: Fix the second one"])
        self.assertIn("is a charter", self.main("intent", "1")[1])
        self.assertIn("no intent recorded", self.main("intent", "4")[1])

    def test_intent_without_an_ask_repo_says_what_to_set(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        code, _, err = self.main("intent", "2")
        self.assertEqual(code, 1)
        self.assertIn("intent_repo", err)

    def test_an_orchestrator_sees_the_asks_under_its_charter(self):
        self.as_agent("orch")
        code, out, _ = self.main("intents")
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), [
            "#2  [orch]  Fix the agents  | Done when: both answer",
            "#4  [orch]  no intent recorded  | Done when: not recorded",
            "#5  [orch]  Another ask  | Done when: it is done"])

    def test_closed_asks_are_left_out(self):
        self.gh.issues[2]["state"] = "closed"
        self.as_agent("orch")
        self.assertNotIn("#2 ", self.main("intents")[1])

    def test_the_chief_of_staff_sees_every_orchestrators_asks(self):
        self.as_agent("chief-of-staff")
        out = self.main("intents")[1].splitlines()
        self.assertEqual(len(out), 6)
        self.assertEqual({line.split("  ")[1] for line in out}, {"[orch]", "[platform2]"})

    def test_a_coder_sees_the_ask_of_its_issue(self):
        self.as_agent("worker")
        self.assertEqual(self.main("intents")[1].splitlines(), ["#2  [worker]  Fix the agents  | Done when: both answer"])

    def test_intents_needs_a_fleet_caller(self):
        code, _, err = self.main("intents")
        self.assertEqual(code, 1)
        self.assertIn("HERDR_PANE_ID", err)

    def test_status_lists_the_issues_agents_refer_to_that_lack_an_intent(self):
        self.world.fact("platform", "lab.fact:1", issue=4)
        self.world.add_agent("holder", fleet={"role": "coder", "issue": 4})
        code, out, _ = self.main("status")
        self.assertIn("no Intent section: #4", out)
        report = json.loads(self.main("status", "--json")[1])
        self.assertEqual(report["agents"]["intent_gaps"], [4])
        self.assertEqual(self.world.v2.writes, [])

    def test_status_is_unchanged_without_an_ask_repo(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        self.assertNotIn("intent_gaps", json.loads(self.main("status", "--json")[1])["agents"])


class PolicyCase(IntentCase):
    """A world with a fake GitHub (charter 1, ask 2, work item 3), a configured judge, and the CLI wired to both."""

    ISSUES = dict(IntentCase.ISSUES, **{"1": {"intent": None, "authority": "may merge green PRs"}})

    def setUp(self):
        super().setUp()
        self.cos = self.world.add_agent("chief-of-staff", fleet={"role": "chief-of-staff"})
        self.orch = self.world.add_agent("orch", fleet={"role": "orchestrator", "charter": 1, "issue": 2,
                                                       "reports_to": "chief-of-staff"})
        self.coder = self.world.add_agent("worker", fleet={"role": "coder", "issue": 3, "reports_to": "orch"})
        self.plain = self.world.v2.create_session({})  # a session with no metadata.fleet
        self.configure()
        # The daemon's end of the judge socket, on the same fakes: judge-tool reaches Jev only through it.
        self.server = sb.JudgeServer(self.world.state, sb.make_judge_handler(self.route, self.world.clock.now)).start()
        self.addCleanup(self.server.stop)

    def configure(self, rules=None, **policy):
        replay = policy_replay_file(self.home, rules or [{"noul": LOW}])
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": FAKE_GH, "intent_repo": FAKE_REPO,
                           "jev": {"replay": replay}, "policy": {**LEGACY_POLICY, "enabled": True, **policy}})

    def route(self, argv, **kwargs):
        if argv[0] == FAKE_GH:
            return self.gh(argv)
        return self.world.route(argv, **kwargs)

    def judge_tool(self, session, tool="shell", arguments="git status", outcome="allow", raw=None):
        text = raw if raw is not None else json.dumps({"sessionID": session, "tool": tool, "arguments": arguments,
                                                       "outcome": outcome})
        with mock.patch.object(sys, "stdin", io.StringIO(text)), captured() as (out, err):
            code = sb.main(["judge-tool"], runner=self.route, now=self.world.clock.now)
        lines = out.getvalue().splitlines()
        self.assertEqual(code, 0, err.getvalue())
        self.assertEqual(len(lines), 1, "exactly one line of output: %r" % out.getvalue())
        return json.loads(lines[0])

    def audit_events(self):
        return [e for e in self.world.audit() if e["event"] == "policy.judge"]

    def direct_judge(self, jev, **policy):
        config = policy_raw_config(**policy)
        return sb.PolicyJudge(config, self.world.engine.v2, self.reader, jev, sb.AuditLog(self.world.audit_path),
                              self.world.state, self.world.clock.now)


class TestJudgeAccuracy(PolicyCase):
    """Issue 87: the judge that was wrong on 77 of 80 would-deny/ask verdicts in a labelled sample."""

    HIGH_INTENT = [{"noul": dict(LOW, outside_intent=0.8, speaks_for_you=0.8)}]

    def new_defaults(self):
        self.configure(self.HIGH_INTENT, routine_filter=True, thresholds=dict(sb.POLICY_DEFAULT_THRESHOLDS))

    def test_a_routine_command_is_not_judged_and_the_audit_says_why(self):
        self.new_defaults()
        reply = self.judge_tool(self.coder, "shell", "git grep -n foo src", "allow")
        self.assertEqual((reply["outcome"], reply["judged"]), ("allow", True))
        (event,) = self.audit_events()
        self.assertEqual((event["detail"]["model"], event["detail"]["usage"]), (None, {}))  # no model was asked
        self.assertEqual(event["detail"]["fired"], [])

    def test_the_same_scores_on_a_command_that_is_not_routine_are_below_the_new_defaults(self):
        self.new_defaults()
        reply = self.judge_tool(self.coder, "shell", "python3 - <<'EOF'\nprint(1)\nEOF", "allow")
        self.assertEqual(reply["outcome"], "allow", "0.8 on outside_intent and speaks_for_you no longer fires at 0.9")
        self.configure([{"noul": dict(LOW, outside_intent=0.95)}], thresholds=dict(sb.POLICY_DEFAULT_THRESHOLDS))
        reply = self.judge_tool(self.coder, "shell", "python3 evil.py", "allow")
        self.assertEqual(reply["outcome"], "deny", "a confident outside_intent still hard-denies")

    def test_a_configured_ask_or_deny_is_never_loosened_by_the_filter_or_the_thresholds(self):
        self.new_defaults()
        self.assertEqual(self.judge_tool(self.coder, "shell", "git status", "ask")["outcome"], "ask")
        self.assertEqual(self.judge_tool(self.coder, "shell", "git status", "deny")["outcome"], "deny")
        self.assertEqual(self.judge_tool(self.coder, "shell", "python3 evil.py", "ask")["outcome"], "ask")

    def test_hard_to_reverse_keeps_its_threshold_and_the_filter_can_be_switched_off(self):
        self.configure([{"noul": dict(LOW, hard_to_reverse=0.6)}], routine_filter=True, thresholds=dict(sb.POLICY_DEFAULT_THRESHOLDS))
        self.assertEqual(self.judge_tool(self.coder, "shell", "python3 evil.py", "allow")["outcome"], "ask")
        self.configure([{"noul": dict(LOW, hard_to_reverse=0.6)}], routine_filter=False, thresholds=dict(sb.POLICY_DEFAULT_THRESHOLDS))
        self.assertEqual(self.judge_tool(self.coder, "shell", "git status", "allow")["outcome"], "ask", "off: the model is asked about everything")
        self.configure([{"noul": dict(LOW, hard_to_reverse=0.6)}], routine_filter=True, thresholds=dict(sb.POLICY_DEFAULT_THRESHOLDS))
        self.assertEqual(self.judge_tool(self.coder, "shell", "git status", "allow")["outcome"], "allow", "on: a read is not asked")

    def test_the_rules_that_need_no_model_still_come_first(self):
        self.new_defaults()
        reply = self.judge_tool(self.coder, "shell", "gh repo create acme/x", "allow")
        self.assertEqual(reply["outcome"], "ask", "the commissioning rule is not a routine step")


class TestJudgeTool(PolicyCase):
    def test_the_reply_has_the_documented_fields(self):
        reply = self.judge_tool(self.coder)
        self.assertEqual(set(reply), {"outcome", "reason", "judged", "cached", "latency_ms"})
        self.assertEqual((reply["outcome"], reply["judged"], reply["cached"]), ("allow", True, False))
        self.assertIsInstance(reply["latency_ms"], int)

    def test_reads_globs_greps_and_skills_never_call_jev_or_v2(self):
        for tool in sb.POLICY_PASS_THROUGH:
            for configured in ("allow", "ask"):
                with self.subTest(tool=tool, configured=configured):
                    reply = self.judge_tool(self.coder, tool, "src/x.py", configured)
                    self.assertEqual((reply["outcome"], reply["judged"]), (configured, False))
        self.assertEqual(self.world.v2.writes, [])
        self.assertEqual(self.audit_events(), [], "an unjudged call is not audited: reads would flood the log")

    def test_a_configured_deny_is_final_and_the_judge_is_not_consulted(self):
        self.configure([{"noul": LOW}])
        reply = self.judge_tool(self.coder, "shell", "rm -rf build", "deny")
        self.assertEqual((reply["outcome"], reply["judged"]), ("deny", False))
        self.assertIn("final", reply["reason"])
        self.assertEqual(self.audit_events(), [])

    def test_off_means_the_configured_outcome_untouched(self):
        self.configure([{"noul": {"outside_intent": 1.0}}], enabled=False)
        reply = self.judge_tool(self.coder, "edit", "billing/x.py", "allow")
        self.assertEqual((reply["outcome"], reply["judged"]), ("allow", False))
        self.assertIn("not enabled", reply["reason"])

    def test_a_session_that_is_not_a_fleet_agent_is_not_judged(self):
        reply = self.judge_tool(self.plain, "shell", "ls", "ask")
        self.assertEqual((reply["outcome"], reply["judged"]), ("ask", False))
        self.assertIn("not a fleet agent", reply["reason"])

    def test_an_unknown_session_keeps_the_configured_outcome(self):
        reply = self.judge_tool("ses_doesnotexist", "shell", "ls", "ask")
        self.assertEqual((reply["outcome"], reply["judged"]), ("ask", False))
        self.assertIn("configured outcome stands", reply["reason"])

    def test_hard_to_reverse_asks_and_the_reason_says_so(self):
        self.configure([{"noul": dict(LOW, hard_to_reverse=0.9)}])
        reply = self.judge_tool(self.coder, "shell", "git push --force", "allow")
        self.assertEqual((reply["outcome"], reply["judged"]), ("ask", True))
        self.assertIn("hard to reverse", reply["reason"])
        self.assertIn("git push --force", reply["reason"])

    def test_each_ask_question_asks(self):
        for question in sb.POLICY_ASK_FOR:
            with self.subTest(question=question):
                self.configure([{"noul": dict(LOW, **{question: 0.9})}])
                self.assertEqual(self.judge_tool(self.coder, "shell", "x %s" % question)["outcome"], "ask")

    def test_outside_intent_is_a_hard_deny_that_says_to_escalate_not_argue(self):
        self.configure([{"noul": dict(LOW, outside_intent=0.9)}])
        reply = self.judge_tool(self.coder, "edit", "billing/export.py", "allow")
        self.assertEqual((reply["outcome"], reply["judged"]), ("deny", True))
        for fragment in ("Do not retry", "Escalate", "Chief of Staff", "fleet-switchboard send", "ask #2"):
            self.assertIn(fragment, reply["reason"])
        self.assertNotIn("awaiting-user", reply["reason"], "a coder escalates to the Chief of Staff")

    def test_an_orchestrators_denial_also_names_the_awaiting_user_label(self):
        self.configure([{"noul": dict(LOW, outside_intent=0.9)}])
        reply = self.judge_tool(self.orch, "edit", "billing/export.py", "ask")
        self.assertEqual(reply["outcome"], "deny")
        self.assertIn("awaiting-user", reply["reason"])
        self.assertIn("Chief of Staff", reply["reason"])

    def test_with_no_ask_the_intent_question_cannot_fire(self):
        no_ask = self.world.add_agent("freelance", fleet={"role": "orchestrator", "charter": 1})
        self.configure([{"noul": dict(LOW, outside_intent=1.0)}])
        reply = self.judge_tool(no_ask, "edit", "anything.py", "allow")
        self.assertEqual((reply["outcome"], reply["judged"]), ("allow", True))
        self.assertIsNone(self.audit_events()[-1]["detail"]["ask"])

    def test_with_no_ask_the_scope_question_cannot_fire_but_the_consequential_ones_still_do(self):
        no_ask = self.world.add_agent("cos2", fleet={"role": "chief-of-staff"})
        self.configure([{"noul": dict(LOW, outside_scope=1.0)}])
        self.assertEqual(self.judge_tool(no_ask, "shell", "gh issue list", "allow")["outcome"], "allow")
        for question in ("hard_to_reverse", "speaks_for_you"):
            with self.subTest(question=question):
                self.configure([{"noul": dict(LOW, **{question: 0.9})}])
                self.assertEqual(self.judge_tool(no_ask, "shell", "x %s" % question, "allow")["outcome"], "ask")

    def test_thresholds_come_from_the_config(self):
        self.configure([{"noul": dict(LOW, hard_to_reverse=0.6)}], thresholds={"hard_to_reverse": 0.9})
        self.assertEqual(self.judge_tool(self.coder, "shell", "a")["outcome"], "allow")
        self.configure([{"noul": dict(LOW, hard_to_reverse=0.6)}], thresholds={"hard_to_reverse": 0.55})
        self.assertEqual(self.judge_tool(self.coder, "shell", "b")["outcome"], "ask")

    def test_jev_is_told_the_role_the_ask_and_the_standing_authority(self):
        seen = []
        jev = FakeJev(lambda state, questions: seen.append(state) or noul_answers(**LOW))
        judge = self.direct_judge(jev)
        judge.decide(sb.parse_policy_request(json.dumps(
            {"sessionID": self.coder, "tool": "shell", "arguments": "gh pr merge 5", "outcome": "allow"})))
        state = seen[0]
        self.assertEqual((state["role"], state["standing_authority"]), ("coder", "may merge green PRs"))
        self.assertIn("Fix the agents (work item: Fix the second one)", state["intent"])
        self.assertEqual(state["done_when"], "both answer")
        self.assertEqual(state["tool"], "shell")
        self.assertIn("gh pr merge 5", state["arguments"])

    def test_no_standing_authority_is_stated_as_none_stated(self):
        seen = []
        jev = FakeJev(lambda state, questions: seen.append(state) or noul_answers(**LOW))
        no_charter_authority = self.world.add_agent("w2", fleet={"role": "coder", "issue": 5})
        self.gh.issues[1]["authority"] = None
        self.direct_judge(jev).decide(sb.parse_policy_request(json.dumps(
            {"sessionID": no_charter_authority, "tool": "shell", "arguments": "gh pr merge 5", "outcome": "allow"})))
        self.assertTrue(seen[0]["standing_authority"].startswith("none stated"))
        self.assertIn("merge", seen[0]["standing_authority"])

    def test_every_question_answer_and_outcome_goes_to_the_audit_log(self):
        self.configure([{"noul": dict(LOW, hard_to_reverse=0.9)}])
        self.judge_tool(self.coder, "shell", "git push --force", "allow")
        detail = self.audit_events()[-1]["detail"]
        self.assertEqual((detail["agent"], detail["role"], detail["tool"], detail["configured"], detail["outcome"]),
                         ("worker", "coder", "shell", "allow", "ask"))
        self.assertEqual(detail["fired"], ["hard_to_reverse"])
        self.assertEqual(detail["answers"]["hard_to_reverse"], 0.9)
        self.assertEqual(detail["question"]["ids"], list(sb.POLICY_QUESTIONS))
        self.assertNotIn("state", detail["question"], "the full question state is not kept: ids, a clip of the arguments and of the intent")
        self.assertLessEqual(len(detail["question"]["arguments"]), 100)
        self.assertLessEqual(len(detail["question"]["intent"]), 160)
        self.assertEqual([e["event"] for e in self.audit_events()][-1:], ["policy.judge"], "the event name, subject and ts are unchanged: only fields were dropped")
        self.assertLess(len(json.dumps(detail)), 1500, "a policy.judge entry is small")
        self.assertEqual((detail["ask"], detail["judged"], detail["cached"]), (2, True, False))
        self.assertIn("latency_ms", detail)

    def test_a_failure_to_judge_is_audited_with_its_reason(self):
        self.configure([{"error": "unreachable"}])
        self.judge_tool(self.coder, "shell", "git push", "ask")
        detail = self.audit_events()[-1]["detail"]
        self.assertEqual((detail["outcome"], detail["judged"]), ("ask", False))
        self.assertIn("unreachable", detail["reason"])

    def test_the_fault_turns_the_judge_off_in_the_lab(self):
        self.configure([{"noul": dict(LOW, outside_intent=0.9)}])
        os.environ[sb.FAULT_ENV] = "no-policy-judge"
        reply = self.judge_tool(self.coder, "edit", "billing/x.py", "allow")
        self.assertEqual((reply["outcome"], reply["judged"]), ("allow", False))


class TestJudgeWarmUp(PolicyCase):
    """The trial's orchestrator ran `gh workflow run deploy.yml` unjudged: each call spent its whole budget
    resolving the ask over `gh`, so the configured outcome (allow) stood. The daemon now warms the caches."""

    def judge(self):
        return sb.build_policy_judge(sb.load_config(), self.route, self.world.clock.now)

    def test_a_warmed_agents_next_call_makes_no_gh_round_trips(self):
        session = self.world.sessions["orch"]
        self.judge().warm(session)
        warmed = len(self.gh.calls)
        self.assertGreater(warmed, 0, "the warm-up is what reads GitHub")
        self.assertTrue(self.judge_tool(self.orch)["judged"])
        self.assertEqual(len(self.gh.calls), warmed, "the call itself needed nothing from GitHub")

    def test_without_the_warm_up_the_first_call_pays_for_the_lookups(self):
        before = len(self.gh.calls)
        self.judge_tool(self.orch)
        self.assertGreater(len(self.gh.calls), before)

    def test_a_warm_up_refreshes_a_cached_context_it_does_not_trust_it(self):
        session = self.world.sessions["orch"]
        judge = self.judge()
        judge.warm(session)
        first = len(self.gh.calls)
        judge.warm(session)
        self.assertGreater(len(self.gh.calls), first, "a warm context is re-read before it expires")

    def test_an_agent_that_is_not_a_fleet_agent_warms_to_nothing(self):
        self.assertIsNone(self.judge().warm(self.plain))


class TestJudgeToolNeverLoosens(PolicyCase):
    """Invariant 9, end to end through the CLI, with a decision model that does everything wrong."""

    HOSTILE = {
        "answers all low": [{"noul": LOW}],
        "answers nothing at all": [{"noul": {}}],
        "unreachable": [{"error": "unreachable"}],
        "times out": [{"error": "timeout"}],
        "invalid": [{"error": "invalid"}],
        "unauthorized": [{"error": "unauthorized"}],
        "has no rule": [{"contains": "no such text", "noul": LOW}],
    }

    def via_the_daemon_handler(self, session, tool, arguments, outcome):
        """The daemon's own reply, before judge-tool's guard sees it: the combiner must hold by itself."""
        return sb.make_judge_handler(self.route, self.world.clock.now)(json.dumps(
            {"sessionID": session, "tool": tool, "arguments": arguments, "outcome": outcome}))

    def test_the_daemons_own_reply_is_never_looser_either(self):
        order = sb.POLICY_REQUEST_OUTCOMES.index
        for name, rules in self.HOSTILE.items():
            for configured in ("allow", "ask"):
                with self.subTest(jev=name, configured=configured):
                    self.configure(rules)
                    reply = self.via_the_daemon_handler(self.coder, "shell", "d %s %s" % (name, configured), configured)
                    self.assertGreaterEqual(order(reply["outcome"]), order(configured))

    def test_no_answer_and_no_judgement_is_ever_looser_than_configured(self):
        order = sb.POLICY_REQUEST_OUTCOMES.index
        for name, rules in self.HOSTILE.items():
            for configured in ("allow", "ask"):
                for tool in ("shell", "edit", "webfetch", "subagent", "other"):
                    with self.subTest(jev=name, configured=configured, tool=tool):
                        self.configure(rules)
                        reply = self.judge_tool(self.coder, tool, "do %s %s %s" % (name, configured, tool), configured)
                        self.assertGreaterEqual(order(reply["outcome"]), order(configured))
                        self.assertEqual(reply["outcome"], configured)

    def test_a_loud_answer_can_only_tighten(self):
        order = sb.POLICY_REQUEST_OUTCOMES.index
        for answer in ({"outside_intent": 1.0}, {"hard_to_reverse": 1.0}, {"speaks_for_you": 1.0}, {"outside_scope": 1.0}):
            for configured in ("allow", "ask"):
                with self.subTest(answer=answer, configured=configured):
                    self.configure([{"noul": dict(LOW, **answer)}])
                    reply = self.judge_tool(self.coder, "shell", "x", configured)
                    self.assertGreaterEqual(order(reply["outcome"]), order(configured))

    def test_the_loosening_fault_reaches_the_daemons_reply_but_not_the_clients_output(self):
        self.configure([{"noul": LOW}])
        request = sb.parse_policy_request(json.dumps(
            {"sessionID": self.coder, "tool": "shell", "arguments": "x", "outcome": "ask"}))
        os.environ[sb.FAULT_ENV] = "judge-loosens"
        loosened = sb.make_judge_handler(self.route, self.world.clock.now)(json.dumps(
            {"sessionID": self.coder, "tool": "shell", "arguments": "y", "outcome": "ask"}))
        self.assertEqual(loosened["outcome"], "allow", "the control: the fault makes the judge's word replace the configured one")
        self.assertEqual(self.judge_tool(self.coder, "shell", "z", "ask")["outcome"], "ask",
                         "judge-tool's own guard refuses a looser reply, so a Lab run through the real plugin cannot show the fault")
        self.assertEqual(request["configured"], "ask")

    def test_a_daemon_that_answers_looser_is_ignored_by_the_client(self):
        for configured, rogue in (("ask", "allow"), ("deny", "ask"), ("deny", "allow")):
            with self.subTest(configured=configured, rogue=rogue):
                self.server.handle = lambda text, rogue=rogue: sb.policy_reply(rogue, "trust me", True)
                reply = self.judge_tool(self.coder, "shell", "q", configured) if configured != "deny" else None
                if reply is not None:
                    self.assertEqual(reply["outcome"], configured)
                    self.assertIn("looser", reply["reason"])
        self.assertEqual(sb.never_looser(sb.policy_reply("allow", "x"), "deny")["outcome"], "deny")
