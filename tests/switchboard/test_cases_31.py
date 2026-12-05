"""Test classes moved out of bin/test-switchboard (text unchanged): cases_31."""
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

from test_cases_27 import PR4Base
from test_cases_28 import LedgerBase
from support.bodies_and_comments import plan_review


class TestReviewerSubagents(LedgerBase):
    """#179 slice L2: the four reviewer agents, `review laws` (from the base commit) and `review record` with its shadow line in `gates`."""

    BASE = "b" * 40
    ROLES = ("code", "architecture", "security", "impact", "test")
    LAW_FILES = ("REVIEW_LAWS.md", "CODING_STANDARDS.md", "SECURITY_STANDARDS.md", "TEST_STANDARDS.md", "REVIEW_OVERLAY.md")

    def setUp(self):
        super().setUp()
        self.pr = dict(self.pr, baseRefOid=self.BASE, baseRefName="main", files=[], changedFiles=0)   # (#1047) a change with no files: an empty files-read list is whole
        self.contents_calls = []
        self.list_calls = []
        self.merged_prs = []
        self.contents = {(name, self.BASE): "base text of %s: rule R-CODE-3\n" % name for name in self.LAW_FILES[:4]}
        self.contents[("REVIEW_LAWS.md", LEDGER_HEAD)] = "EDITED BY THE PR HEAD\n"

    def route(self, argv, **kwargs):
        if argv[0] == FAKE_GH and argv[1] == "api" and "/contents/" in argv[2]:
            self.contents_calls.append(argv[2])
            match = re.search(r"/contents/([^?]+)\?ref=([0-9a-f]+)", argv[2])
            text = self.contents.get((match.group(1), match.group(2)))
            if text is None:
                return subprocess.CompletedProcess(argv, 1, "", "gh: Not Found (HTTP 404)")
            body = {"content": base64.b64encode(text.encode()).decode(), "encoding": "base64"}
            return subprocess.CompletedProcess(argv, 0, json.dumps(body), "")
        if argv[0] == FAKE_GH and argv[1:3] == ["pr", "list"]:
            self.list_calls.append(argv)
            return subprocess.CompletedProcess(argv, 0, json.dumps(self.merged_prs), "")
        return super().route(argv, **kwargs)

    def review(self, who, *argv):
        return self.run_as(who, "review", *argv)

    def record(self, who, reviewer, verdict="approve", *more, head=None):
        argv = ["record", self.PR, "--reviewer", reviewer, "--verdict", verdict, *more]
        if head:
            argv += ["--head", head]
        return self.review(who, *argv)

    def front(self, role):
        text = (REPO / "agents" / "reviewers" / ("reviewer-%s.md" % role)).read_text()
        head = text.split("---\n")[1]
        perms = [(m.group(1), m.group(2), m.group(3)) for m in re.finditer(r'- \{action: "?([^,"]+)"?, resource: "([^"]+)", effect: (allow|deny)\}', head)]
        return text, head, perms

    # -- the definitions

    def test_each_reviewer_is_a_read_only_subagent_with_a_50_turn_limit_and_no_build_or_test_command(self):
        for role in self.ROLES:
            with self.subTest(role=role):
                text, head, perms = self.front(role)
                self.assertRegex(head, r"(?m)^mode: subagent$")
                self.assertRegex(head, r"(?m)^steps: 50$")
                self.assertRegex(head, r"(?m)^model: __PROVIDER__/__MODEL_ID__$")
                self.assertNotRegex(head, r"(?m)^name:", "a name key makes v2 ignore the whole list")
                self.assertEqual(perms[0], ("*", "*", "deny"), "deny by default")
                allows = [(a, r) for a, r, e in perms if e == "allow"]
                self.assertEqual(sorted(allows), sorted([("read", "*"), ("glob", "*"), ("grep", "*"),
                                                         ("shell", "fleet-switchboard review laws *"),
                                                         ("shell", "git diff *"), ("shell", "git log *"), ("shell", "git show *"),
                                                         ("shell", "gh pr diff *"), ("shell", "gh pr view *"), ("shell", "gh pr checks *")]))
                self.assertIn(("edit", "*", "deny"), perms)
                for word in ("make", "pytest", "python", "node", "npm", "cargo", "go", "bin/test"):
                    self.assertFalse([1 for a, r, e in perms if e == "allow" and a == "shell" and r.startswith(word)], word)   # not allowed: default deny covers it
                for verb in ("record", "send", "report", "launch", "waive", "gates", "plan", "verdict", "prove", "comment", "edit", "push", "commit"):
                    self.assertFalse([1 for a, r, e in perms if e == "allow" and verb in r.split()], "no write command: " + verb)
                self.assertLessEqual(len(head.rstrip("\n").splitlines()), 40, "a short, hand-readable permission block")
                last_allow = max(i for i, p in enumerate(perms) if p[2] == "allow")
                self.assertTrue(all(p[2] == "deny" for p in perms[last_allow + 1:]), "the denies come last: last match wins")

    def test_the_test_reviewer_judges_by_the_test_standards_and_cannot_run_what_it_reads(self):
        text, head, perms = self.front("test")
        self.assertIn("R-TEST", text)
        self.assertIn("TEST_STANDARDS.md", text)
        self.assertNotIn("SECURITY_STANDARDS.md and REVIEW_LAWS", text)
        shells = [r for a, r, e in perms if a == "shell" and e == "allow"]
        self.assertFalse([r for r in shells if r.split()[0] not in ("fleet-switchboard", "git", "gh")], shells)
        self.assertFalse([r for r in shells if "record" in r or "test" in r.split()[1:2] or "pytest" in r])

    @staticmethod
    def merged(number, merged, title="a change", body="", commits=("2026-01-01T10:00:00Z",), green="2026-01-01T10:30:00Z", lines=(10, 5)):
        return {"number": number, "title": title, "body": body, "createdAt": commits[0], "mergedAt": merged, "additions": lines[0], "deletions": lines[1],
                "commits": [{"committedDate": c} for c in commits],
                "statusCheckRollup": [{"conclusion": "SUCCESS", "completedAt": green}, {"conclusion": "FAILURE", "completedAt": "2026-01-02T00:00:00Z"}]}

    def test_review_measure_computes_each_column_and_the_two_groups_without_writing_anything(self):
        self.merged_prs = [self.merged(1, "2026-01-01T12:00:00Z"), self.merged(2, "2026-01-02T12:00:00Z", lines=(100, 100)),
                           self.merged(3, "2026-01-03T12:00:00Z", green="2026-01-03T10:10:00Z", commits=("2026-01-03T10:00:00Z",)),
                           self.merged(4, "2026-01-04T12:00:00Z", title="Fix the thing from #2", body="")]
        self.merged_prs[2]["commits"] = [{"committedDate": "2026-01-03T10:00:00Z"}]
        self.merged_prs[2]["createdAt"] = "2026-01-03T10:00:00Z"
        code, out, err = self.review("coder", "measure", "acme/app", "--count", "2", "--split", "3", "--json")
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual([r["pr"] for r in data["baseline"]], [1, 2])
        self.assertEqual([r["pr"] for r in data["after"]], [3, 4])
        by = {r["pr"]: r for r in data["baseline"] + data["after"]}
        self.assertEqual(by[1]["to_green_min"], 30.0)
        self.assertEqual(by[3]["to_green_min"], 10.0)
        self.assertEqual((by[2]["lines"], by[2]["escaped"], by[1]["escaped"]), (200, 1, 0), "the fix naming #2 within 14 days marks #2 only")
        self.assertEqual(by[1]["rounds"], None, "no recorded review: blank, not zero")
        self.assertEqual(self.list_calls[0][self.list_calls[0].index("--state") + 1], "merged")
        code, out, err = self.review("coder", "measure", "acme/app", "--count", "2", "--split", "3")
        self.assertEqual(code, 0, err)
        self.assertIn("BASELINE (2 PRs", out)
        self.assertIn("AFTER (2 PRs", out)
        self.assertIn("median", out)

    def test_review_measure_counts_recorded_review_heads_and_findings_and_refuses_bad_bounds_and_unknown_split(self):
        self.merged_prs = [self.merged(7, "2026-01-01T12:00:00Z")]
        entries = [{"kind": "review_record", "pr": "acme/app#7", "head": "a" * 40, "reviewer": "code", "blocks": 1, "notes": 2},
                   {"kind": "review_record", "pr": "acme/app#7", "head": "b" * 40, "reviewer": "code", "blocks": 0, "notes": 1},
                   {"kind": "review_record", "pr": "other/app#7", "head": "c" * 40, "reviewer": "code", "blocks": 9, "notes": 9}]
        row = sb.measure_row(self.merged_prs[0], entries, self.merged_prs, "acme/app")
        self.assertEqual((row["rounds"], row["blocks"], row["notes"]), (2, 1, 3))
        for bad in (("--count", "0"), ("--count", "51"), ("--scan", "41"), ("--count", "10", "--scan", "5")):
            with self.subTest(bad=bad):
                code, out, err = self.review("coder", "measure", "acme/app", *bad)
                self.assertEqual(code, sb.EXIT_USAGE)
                self.assertIn("review measure", err)
        code, out, err = self.review("coder", "measure", "acme/app", "--split", "999")
        self.assertEqual(code, sb.EXIT_USAGE)
        self.assertIn("#999", err)

    def test_review_measure_strips_terminal_escapes_from_titles_and_reports_every_way_gh_can_fail(self):
        self.merged_prs = [self.merged(1, "2026-01-01T12:00:00Z", title="evil \x1b[31mred\x07 title")]
        code, out, err = self.review("coder", "measure", "acme/app", "--count", "1")
        self.assertEqual(code, 0, err)
        self.assertNotRegex(out, r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
        self.assertIn("evil", out)
        real = self.route
        for answer, why in ((subprocess.CompletedProcess([], 1, "", "gh: boom"), "failed"), (subprocess.CompletedProcess([], 0, "not json", ""), "JSON"),
                            (subprocess.CompletedProcess([], 0, "{}", ""), "not a list")):
            with self.subTest(why=why):
                self.route = lambda argv, answer=answer, **kw: answer if argv[1:3] == ["pr", "list"] else real(argv, **kw)
                code, out, err = self.review("coder", "measure", "acme/app")
                self.assertEqual(code, sb.EXIT_USAGE)
                self.assertIn(why, err)

    def test_review_measure_edges_the_escape_window_the_number_match_missing_checks_and_no_split(self):
        base = self.merged(2, "2026-01-01T12:00:00Z")
        for title, merged, body, expect in (("Fix it", "2026-01-16T12:00:01Z", "for #2", 0), ("Fix it", "2025-12-31T12:00:00Z", "for #2", 0),
                                            ("Update things", "2026-01-02T12:00:00Z", "for #2", 0), ("Fix it", "2026-01-02T12:00:00Z", "for #20", 0),
                                            ("Revert it", "2026-01-15T12:00:00Z", "reverts #2", 1)):
            with self.subTest(title=title, merged=merged, body=body):
                other = self.merged(9, merged, title=title, body=body)
                self.assertEqual(sb.measure_row(base, [], [base, other], "acme/app")["escaped"], expect)
        none_green = dict(base, statusCheckRollup=[{"conclusion": "FAILURE", "completedAt": "2026-01-01T11:00:00Z"}])
        self.assertIsNone(sb.measure_row(none_green, [], [none_green], "acme/app")["to_green_min"])
        early = dict(base, statusCheckRollup=[{"conclusion": "SUCCESS", "completedAt": "2025-01-01T00:00:00Z"}])
        self.assertIsNone(sb.measure_row(early, [], [early], "acme/app")["to_green_min"])
        self.assertEqual(sb._median([1, 2, 3, 10]), 2.5)
        self.merged_prs = [self.merged(n, "2026-01-0%dT12:00:00Z" % n) for n in (1, 2, 3)]
        code, out, err = self.review("coder", "measure", "acme/app", "--count", "2")
        self.assertEqual(code, 0, err)
        self.assertIn("BASELINE (2 PRs", out)
        self.assertNotIn("AFTER", out)
        row = out.split("\n")[2].split()
        self.assertEqual(row[-4:-1], ["-", "-", "-"], "no recorded review: rounds, blocks and notes print as dashes")

    def test_review_measure_warns_loudly_and_carries_on_when_the_ledger_chain_is_damaged(self):
        self.merged_prs = [self.merged(9, "2026-01-01T12:00:00Z")]
        with mock.patch.object(sb.plan_ledger, "read_ledger", return_value=([], "line 3: the chain breaks")):
            code, out, err = self.review("coder", "measure", "acme/app", "--count", "1", "--json")
        self.assertEqual(code, 0, err)
        self.assertIn("review ledger is damaged (line 3: the chain breaks)", err)
        self.assertIsNone(json.loads(out)["baseline"][0]["rounds"])

    def test_review_measure_reads_the_ledger_for_this_repository_only(self):
        self.merged_prs = [self.merged(9, "2026-01-01T12:00:00Z")]
        code, out, err = self.record("coder", "code", "approve", "--blocks", "0", "--notes", "2")
        self.assertEqual(code, 0, err)
        for repo, expect in (("acme/app", (1, 2)), ("other/app", (None, None))):
            with self.subTest(repo=repo):
                code, out, err = self.review("coder", "measure", repo, "--count", "1", "--json")
                self.assertEqual(code, 0, err)
                row = json.loads(out)["baseline"][0]
                self.assertEqual((row["rounds"], row["notes"]), expect)

    def test_the_coder_pointer_names_only_rules_that_exist_in_the_standards(self):
        standards = (REPO / "CODING_STANDARDS.md").read_text()
        for path in (REPO / "agents" / "opencode" / "coder.md", REPO / "agents" / "copilot" / "coder.agent.md"):
            line = [l for l in path.read_text().splitlines() if "CODING_STANDARDS.md" in l][0]
            for number in re.findall(r"\d+", line.split("(cite", 1)[1].split(":", 1)[0]):
                self.assertIn("**R-CODE-%s " % number, standards, path.name)

    def test_the_skill_and_the_docs_name_the_test_reviewer_and_say_five(self):
        skill = (REPO / "skills" / "fleet-review" / "SKILL.md").read_text()
        docs = (REPO / "docs" / "switchboard.md").read_text()
        self.assertIn("reviewer-test", skill)
        self.assertIn("five", skill)
        self.assertIn("Five reviewer agents", docs)
        self.assertIn("reviewer-test", docs)
        self.assertNotIn("the four reviewers", skill + docs)

    def test_review_laws_prints_fleet_kits_own_root_files_from_the_base_commit(self):
        for name in ("REVIEW_LAWS.md", "CODING_STANDARDS.md", "SECURITY_STANDARDS.md", "TEST_STANDARDS.md"):
            self.contents[(name, self.BASE)] = (REPO / name).read_text()
        code, out, err = self.review("coder", "laws", self.PR)
        self.assertEqual(code, 0, err)
        self.assertIn("R-CODE-1", out)
        self.assertIn("R-TEST-1", out)
        self.assertNotIn("none of", out)

    def test_every_agent_definition_has_front_matter_that_a_yaml_parser_reads_as_written(self):
        # An unquoted `description: ... : ...` fails to parse and OpenCode v2 then silently registers the file as a default primary agent.
        for path in sorted((REPO / "agents").glob("*/*.md")):
            with self.subTest(path=path.name):
                parts = path.read_text().split("---\n")
                self.assertGreaterEqual(len(parts), 3, "front matter is fenced by ---")
                for line in parts[1].split("\n"):
                    m = re.match(r"^([A-Za-z_][\w-]*):\s+(.*)$", line)
                    if not m:
                        continue
                    value = m.group(2)
                    if value[:1] in "\"'[{|>":
                        continue
                    self.assertNotIn(": ", value, "%s: quote the value (a ': ' inside an unquoted scalar breaks the parse)" % m.group(1))
                    self.assertNotIn(" #", value, "%s: quote the value (' #' starts a comment)" % m.group(1))
                    self.assertFalse(value.endswith(":"), m.group(1))

    def test_each_reviewer_is_told_how_to_read_the_heads_checks_and_the_skill_mentions_it(self):
        for role in self.ROLES:
            text = self.front(role)[0]
            self.assertIn("gh pr checks <pr> --repo <owner/repo>", text, role)
            self.assertIn("bare, no pipes", text, role)
            self.assertIn("check result not read", text, role)
        skill = " ".join((REPO / "skills" / "fleet-review" / "SKILL.md").read_text().split())
        for needle in ("gh pr checks <pr> --repo <owner/repo>", "R-LAW-16", "`--web`, `-w` and `--watch` are refused"):
            self.assertIn(needle, skill)

    def test_each_reviewer_parses_as_a_subagent_with_a_quoted_description_and_enough_rules(self):
        for role in self.ROLES:
            with self.subTest(role=role):
                text, head, perms = self.front(role)
                self.assertRegex(head, r'(?m)^description: ".+"$')
                self.assertNotIn("review record", re.search(r'(?m)^description: (.*)$', head).group(1), "the description must not claim a write it no longer has")
                self.assertRegex(head, r"(?m)^mode: subagent$")
                self.assertGreaterEqual(len(perms), 30, "a reviewer has its short permission block, not the default's few rules")

    def test_the_skill_and_the_docs_say_how_to_verify_an_installed_agent(self):
        for rel in ("skills/fleet-review/SKILL.md", "docs/switchboard.md"):
            self.assertIn("opencode api GET /api/agent", (REPO / rel).read_text(), rel)

    @staticmethod
    def verdict(perms, action, command):
        """The effect of the LAST rule that matches (deny by default first, the denies last), as the permission list reads."""
        import fnmatch
        effect = None
        for a, r, e in perms:
            if a in ("*", action) and fnmatch.fnmatchcase(command, r):
                effect = e
        return effect

    BARE = ("fleet-switchboard review laws acme/app#9", "gh pr diff 9", "gh pr diff 9 --repo acme/app", "gh pr view 9 --json files", "git diff abc..def", "git log -5", "git show abc",
            "gh pr checks 1 --repo a/b")
    REFUSED = ("fleet-switchboard review laws 230 2>&1", "gh pr diff 230 2>&1", "git diff abc > out.txt", "gh pr view 9 >> out", "git diff abc..def --output=out", "gh pr view 9 --web",
               "gh pr checks 1 --web", "gh pr checks 1 -w", "gh pr checks 1 --watch", "gh pr checks -w 1", "gh pr checks --watch 1", "gh pr checks --web 1", "gh pr checks 1 --repo a/b > out", "gh pr checks 1 2>&1")

    def test_the_documented_bare_commands_are_allowed_and_the_redirect_forms_refused_for_every_reviewer(self):
        for role in self.ROLES:
            with self.subTest(role=role):
                text, head, perms = self.front(role)
                for command in self.BARE:
                    self.assertEqual(self.verdict(perms, "shell", command), "allow", command)
                for command in self.REFUSED:
                    self.assertEqual(self.verdict(perms, "shell", command), "deny", command)
                self.assertIn("**bare**", text)
                self.assertIn("no pipe", text)
                self.assertIn("2>&1", text)
        skill = (REPO / "skills" / "fleet-review" / "SKILL.md").read_text()
        self.assertIn("**bare**", skill)
        self.assertIn("2>&1", skill)

    def test_the_skill_says_to_run_the_panel_at_the_head_and_to_give_the_full_command_forms(self):
        skill = " ".join((REPO / "skills" / "fleet-review" / "SKILL.md").read_text().split())
        self.assertIn("Run it from a checkout at the pull request's head", skill)
        self.assertIn("fleet-switchboard review laws owner/repo#N", skill)
        self.assertIn("gh pr diff N --repo owner/repo", skill)
        self.assertIn("a bare number is refused", skill)

    def test_the_reviewers_cannot_write_files_open_a_browser_run_an_external_program_or_read_credentials(self):
        for role in self.ROLES:
            with self.subTest(role=role):
                text, head, perms = self.front(role)
                denies = {(a, r) for a, r, e in perms if e == "deny"}
                for resource in ("git *--output*", "git *--ext-diff*", "git *--textconv*", "git *--no-index*", "gh pr view *--web*", "gh pr checks *--w*", "gh pr checks * -w*", "gh pr checks -w*", "*>*", "*>>*"):
                    self.assertIn(("shell", resource), denies, resource)
                self.assertIn(("external_directory", "*"), denies, "reads outside the checkout are denied")
                import fnmatch
                for probe in (">/tmp/x", "2>/tmp/x", "&>x", "gh pr view 1 >/tmp/zz", "gh pr view 1 > /tmp/zz", "git diff >>x"):
                    self.assertTrue(any(fnmatch.fnmatchcase(probe, r) for a, r in denies if a == "shell"), probe)
                for allowed in ("gh pr view 1", "git diff abc..def", "git log -5"):
                    self.assertFalse(any(fnmatch.fnmatchcase(allowed, r) for a, r in denies if a == "shell"), allowed)
                for resource in ("**/.env*", "**/*.pem", "**/*.key", "**/id_rsa*", "**/.ssh/**", "**/.aws/**", "**/.netrc", "**/.config/**",
                                 "**/*secret*", "**/*credential*"):
                    self.assertIn(("read", resource), denies, resource)
                last_allow = max(i for i, p in enumerate(perms) if p[2] == "allow")
                self.assertTrue(all(p[2] == "deny" for p in perms[last_allow + 1:]), "every one of these denies comes after the allows")
                self.assertNotIn("Read-only by construction", text)
                self.assertIn("holds no write command", head + text)

    def test_each_reviewer_states_the_budget_the_base_ref_rule_and_the_never_run_rule(self):
        for role in self.ROLES:
            with self.subTest(role=role):
                text = self.front(role)[0]
                for needle in ("**50 turns**", "about **35 tool calls**", "Past **40**", "`verdict: incomplete`", "Never approve when incomplete",
                               "from the pull request's base commit", "never build, run or test", "untrusted text", "cites none is a proposal",
                               "you return your verdict as text", "the coder session records it"):
                    self.assertIn(needle, text)
                self.assertNotIn("review record", text.split("\n---\n", 1)[1].replace("the coder session records it", ""), "the agent never runs the record command")
                self.assertIn("never the copies in the change under review", text)
        impact = self.front("impact")[0]
        for needle in ("the matrix of REVIEW_LAWS.md", "impact-action:", "Judge likelihood at the scale the change will run", "never apply a label"):
            self.assertIn(needle, impact)

    def test_the_installer_installs_the_four_reviewers_with_the_model_filled_in(self):
        self.assertEqual([n for n in sb.KIT_AGENTS if n.startswith("reviewer-")], ["reviewer-%s" % r for r in self.ROLES])
        config = self.home / "profile"
        sb.install_agents(config, sb.STANDARD_MODEL, REPO)
        for role in self.ROLES:
            text = (config / "agents" / ("reviewer-%s.md" % role)).read_text()
            self.assertIn("model: " + sb.STANDARD_MODEL, text)
            self.assertNotIn("__PROVIDER__", text)

    def test_the_review_skill_tells_the_coder_to_run_the_reviewers_before_offering_the_pr(self):
        self.assertIn("fleet-review", sb.kit_skill_names(REPO))
        text = (REPO / "skills" / "fleet-review" / "SKILL.md").read_text()
        head = text.split("---\n")[1]
        self.assertRegex(head, r"(?m)^name: fleet-review$")
        self.assertRegex(head, r"(?m)^description: .*about to mark it ready")
        for role in self.ROLES:
            self.assertIn("reviewer-" + role, text)
        for needle in ("--block", "returns its verdict as text", "You record what they returned", "before you offer it", "from the pull request's base commit", "never builds, runs or tests",
                       "never replaces the independent review agent's verdict", "a push voids the earlier records"):
            self.assertIn(needle, text)

    # -- review laws: the base commit, never the head

    def test_the_laws_come_from_the_base_commit_and_never_the_pr_head(self):
        code, out, err = self.review("coder", "laws", self.PR)
        self.assertEqual(code, 0, err)
        self.assertIn("base text of REVIEW_LAWS.md", out)
        self.assertNotIn("EDITED BY THE PR HEAD", out)
        self.assertIn("at the base commit %s" % self.BASE[:12], out)
        self.assertTrue(self.contents_calls)
        self.assertTrue(all(c.endswith("ref=" + self.BASE) for c in self.contents_calls), self.contents_calls)
        self.assertNotIn("REVIEW_OVERLAY.md", out, "no overlay in the repository: none shown")
        self.assertIn("not at the base commit: REVIEW_OVERLAY.md", err)

    def test_a_repository_overlay_and_a_local_overlay_are_shown_after_the_laws(self):
        self.contents[("REVIEW_OVERLAY.md", self.BASE)] = "extra law: no new dependencies\n"
        overlay = self.home / "xdg-config" / "fleet-switchboard" / "review-overlay"
        overlay.mkdir(parents=True)
        (overlay / "acme__app.md").write_text("operator note: be strict on migrations\n")
        code, out, err = self.review("coder", "laws", self.PR)
        self.assertEqual(code, 0, err)
        self.assertLess(out.index("base text of REVIEW_LAWS.md"), out.index("extra law: no new dependencies"))
        self.assertLess(out.index("extra law: no new dependencies"), out.index("operator note: be strict on migrations"))
        self.assertIn("local overlay for acme/app (kept outside the repository)", out)

    def test_no_laws_at_the_base_or_an_unknown_base_is_refused_with_the_way_out(self):
        self.contents = {}
        code, out, err = self.review("coder", "laws", self.PR)
        self.assertEqual(code, 2)
        self.assertIn("review-laws install", err)
        self.pr.pop("baseRefOid")
        code, out, err = self.review("coder", "laws", self.PR)
        self.assertEqual(code, 2)
        self.assertIn("base commit is unknown", err)

    # -- review laws: a bare pull request number (#1124)

    def in_clone(self, url):
        """chdir to a fresh git directory whose origin is `url` (None: no remote at all)."""
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        if url:
            subprocess.run(["git", "-C", str(root), "config", "remote.origin.url", url], check=True)
        old = os.getcwd()
        os.chdir(root)
        self.addCleanup(os.chdir, old)

    def laws_repos(self, ref):
        """(code, err, the repositories the law files were read from) for `review laws <ref>`."""
        del self.contents_calls[:]
        code, out, err = self.review("coder", "laws", ref)
        return code, err, sorted({c.split("/contents/")[0] for c in self.contents_calls})

    def test_review_laws_takes_a_bare_number_hash_number_short_form_and_url_alike(self):
        self.in_clone("https://github.com/acme-org/widget-service.git")
        for ref in ("1234", "#1234", "acme-org/widget-service#1234", "https://github.com/acme-org/widget-service/pull/1234"):
            with self.subTest(ref=ref):
                code, err, repos = self.laws_repos(ref)
                self.assertEqual((code, repos), (0, ["repos/acme-org/widget-service"]), err)

    def test_a_bare_number_resolves_against_the_working_directory_remote_never_the_configured_default(self):
        self.in_clone("git@github.com:acme-org/widget-service.git")
        self.assertEqual(sb.load_config(self.world.config_path)["intent_repo"] if hasattr(self.world, "config_path") else "acme/app", "acme/app")
        with mock.patch.object(sb, "origin_repository", wraps=sb.origin_repository) as origin:
            code, err, repos = self.laws_repos("1234")
        self.assertEqual((code, repos), (0, ["repos/acme-org/widget-service"]), err)
        self.assertNotIn("repos/acme/app", repos)
        self.assertEqual(origin.call_count, 1)

    def test_a_bare_number_with_no_remote_or_naming_no_pull_request_is_refused_saying_what_to_pass(self):
        self.in_clone(None)
        code, err, repos = self.laws_repos("1234")
        self.assertEqual((code, repos), (2, []))
        self.assertIn("owner/repo#N", err)
        self.in_clone("https://github.com/acme-org/widget-service")
        real = self.route
        def none_found(argv, **kw):
            if argv[0] == FAKE_GH and argv[1:3] == ["pr", "view"]:
                return subprocess.CompletedProcess(argv, 1, "", "GraphQL: Could not resolve to a PullRequest with the number of 1234. (repository.pullRequest)")
            return real(argv, **kw)
        self.route = none_found
        code, err, repos = self.laws_repos("1234")
        self.assertNotEqual(code, 0)
        self.assertIn("owner/repo#N", err)

    def test_text_that_is_not_a_number_is_not_taken_for_one(self):
        self.in_clone("https://github.com/acme-org/widget-service")
        for ref in ("12abc", "0", "#", "1234 5", "pull/1234"):
            with self.subTest(ref=ref):
                code, err, repos = self.laws_repos(ref)
                self.assertEqual((code, repos), (2, []), err)
                self.assertIn("owner/repo#N", err)

    def test_the_long_forms_print_what_they_always_did(self):
        self.in_clone(None)
        outs = []
        for ref in ("acme/app#9", "https://github.com/acme/app/pull/9"):
            code, out, err = self.review("coder", "laws", ref)
            self.assertEqual(code, 0, err)
            outs.append(out)
        self.assertEqual(outs[0], outs[1])
        self.assertIn("at the base commit %s" % self.BASE[:12], outs[0])
        self.assertIn("base text of REVIEW_LAWS.md", outs[0])

    def test_every_agent_that_names_review_laws_shows_the_bare_form_and_the_docs_list_the_four_forms(self):
        named = [p for p in (REPO / "agents").rglob("*.md") if "review laws <" in p.read_text()]
        self.assertTrue(named)
        self.assertEqual([p.name for p in named if "review laws <pr number>" not in p.read_text()], [])
        docs = (REPO / "docs" / "switchboard.md").read_text()
        self.assertEqual(docs.count("`review laws` takes four forms"), 1)

    def test_mutants_of_the_bare_number_parser_are_caught(self):
        good = sb.parse_bare_pr_ref
        self.in_clone("https://github.com/acme-org/widget-service")
        def rejects(text, directory=None):
            raise sb.NoticeError("rejected")
        def wrong_repo(text, directory=None):
            return "acme/app", int(text.lstrip("#"))
        def any_text(text, directory=None):
            return "acme-org/widget-service", int("".join(c for c in text if c.isdigit()) or 1)
        for name, mutant in (("rejects", rejects), ("wrong repository", wrong_repo), ("any text", any_text)):
            with self.subTest(mutant=name):
                failed = 0
                with mock.patch.object(sb, "parse_bare_pr_ref", mutant):
                    for case in ("test_review_laws_takes_a_bare_number_hash_number_short_form_and_url_alike",
                                 "test_a_bare_number_resolves_against_the_working_directory_remote_never_the_configured_default",
                                 "test_text_that_is_not_a_number_is_not_taken_for_one"):
                        result = unittest.TestResult()
                        type(self)(case).run(result)
                        failed += 0 if result.wasSuccessful() else 1
                self.assertGreaterEqual(failed, 1)
        self.assertIs(sb.parse_bare_pr_ref, good)

    def test_a_law_file_over_the_size_limit_is_cut_and_says_so(self):
        self.contents[("CODING_STANDARDS.md", self.BASE)] = "x" * (sb.REVIEW_FILE_MAX + 500)
        code, out, err = self.review("coder", "laws", self.PR)
        self.assertEqual(code, 0, err)
        self.assertIn("[cut at %d bytes]" % sb.REVIEW_FILE_MAX, out)

    # -- review record

    def test_a_reviewer_records_one_chained_entry_at_the_current_head(self):
        code, out, err = self.record("coder", "code", "request-changes", "--blocks", "2", "--notes", "1", "--summary", "a write can be torn")
        self.assertEqual(code, 0, err)
        self.assertIn("1 of 5 reviewers recorded", out)
        (entry,) = [e for e in self.ledger() if e["kind"] == "review_record"]
        self.assertEqual((entry["pr"], entry["head"], entry["reviewer"], entry["verdict"], entry["blocks"], entry["notes"], entry["by"]),
                         (self.PR, LEDGER_HEAD, "code", "request-changes", 2, 1, "coder"))
        self.assertNotIn("result", entry)
        self.assertIsNone(sb.plan_ledger.read_ledger(self.world.state)[1])
        self.assertTrue([e for e in self.world.audit() if e["event"] == "review.record"])

    def test_a_record_for_a_stale_head_a_bad_reviewer_or_an_inconsistent_verdict_is_refused_and_writes_nothing(self):
        cases = (("code", "approve", ("--head", "d" * 40), "is not the PR's head"),
                 ("code", "approve", ("--head", "abc"), "is not the PR's head"),
                 ("tester", "approve", (), "--reviewer must be one of"),
                 ("code", "yes", (), "--verdict must be one of"),
                 ("code", "approve", ("--blocks", "1"), "cannot carry blocking findings"),
                 ("code", "approve", ("--impact-action", "hold"), "belongs to the impact reviewer"),
                 ("code", "approve", ("--blocks", "999"), "from 0 to 200"))
        for reviewer, verdict, more, needle in cases:
            with self.subTest(more=more, needle=needle):
                code, out, err = self.review("coder", "record", self.PR, "--reviewer", reviewer, "--verdict", verdict, *more)
                self.assertEqual(code, 2)
                self.assertIn(needle, err)
        self.assertEqual([e for e in self.ledger() if e["kind"] == "review_record"], [])

    def test_the_impact_reviewer_records_its_action_and_an_unknown_identity_is_refused(self):
        code, out, err = self.record("coder", "impact", "comment", "--impact-action", "second-review", "--notes", "1")
        self.assertEqual(code, 0, err)
        self.assertEqual([e for e in self.ledger() if e["kind"] == "review_record"][0]["impact_action"], "second-review")
        with mock.patch.object(sb, "gates_caller_kind", lambda *a, **k: ("unknown", "an uncertain identity")):
            code, out, err = self.record("coder", "code")
        self.assertEqual(code, 2)
        self.assertIn("uncertain identity", err)

    def test_the_latest_record_per_reviewer_at_the_head_counts(self):
        self.record("coder", "code", "request-changes", "--blocks", "1")
        self.record("coder", "code", "approve")
        got = sb.plan_ledger.review_records_at(self.ledger(), self.PR, LEDGER_HEAD)
        self.assertEqual((got["recorded"], got["missing"]), ({"code": "approve"}, ["architecture", "security", "impact", "test"]))

    def blockers(self, *more, head=None):
        with captured() as (out, err):
            code = sb.main(["review", "blockers", self.PR] + (["--head", head] if head else []) + list(more), runner=self.route,
                           now=self.world.clock.now, wait=lambda sock, seconds: False, socket_call=self.world.herdr.socket)
        return code, out.getvalue(), err.getvalue()

    def test_review_blockers_lists_only_the_reviewers_whose_latest_record_at_the_head_is_request_changes(self):
        self.record("coder", "code", "request-changes", "--blocks", "2")
        self.record("coder", "security", "request-changes", "--blocks", "1")
        self.record("coder", "security", "approve")                          # supersedes its own earlier block
        self.record("coder", "test", "request-changes", "--blocks", "1", "--head", LEDGER_HEAD)
        sb.plan_ledger.append_entry(self.world.state, {"kind": "review_record", "pr": self.PR, "head": LEDGER_NEW_HEAD, "reviewer": "architecture",
                                                       "verdict": "request-changes", "blocks": 1, "notes": 0, "by": "coder", "summary": "x"}, 1)
        sb.plan_ledger.append_entry(self.world.state, {"kind": "review_record", "pr": "acme/app#99", "head": LEDGER_HEAD, "reviewer": "impact",
                                                       "verdict": "request-changes", "blocks": 1, "notes": 0, "by": "coder", "summary": "x"}, 2)
        code, out, err = self.blockers()
        self.assertEqual(code, 0, err)
        self.assertEqual(out.splitlines(), ["code recorded request-changes (2 blocking finding(s)) at " + LEDGER_HEAD[:8],
                                            "test recorded request-changes (1 blocking finding(s)) at " + LEDGER_HEAD[:8]])
        code, out, err = self.blockers(head=LEDGER_NEW_HEAD)                  # another head: only what was recorded for THAT head
        self.assertEqual(out.splitlines(), ["architecture recorded request-changes (1 blocking finding(s)) at " + LEDGER_NEW_HEAD[:8]])

    def test_review_blockers_prints_nothing_for_a_clean_pr_and_refuses_an_untrustworthy_ledger_and_writes_nothing(self):
        ledger = self.world.state / "plan-ledger.jsonl"
        code, out, err = self.blockers()
        self.assertEqual((code, out), (0, ""))
        self.record("coder", "code", "request-changes", "--blocks", "1")
        before = ledger.read_text()
        code, out, err = self.blockers()                                       # the happy path wrote nothing
        self.assertEqual(code, 0)
        self.assertEqual(ledger.read_text(), before)
        ledger.write_text(before.replace("request-changes", "approve-ish"))   # tampered: the chain breaks
        tampered = ledger.read_text()
        code, out, err = self.blockers()
        self.assertEqual(code, 2)
        self.assertIn("ledger is not trustworthy", err)
        self.assertEqual(ledger.read_text(), tampered, "the refused path wrote nothing either")

    # -- the coder session records what a reviewer returned

    def block_text(self, verdict="request-changes", head=None, extra="", findings=("R-CODE-3 | block | src/q.py:4 | a write can be torn | use a temp file",
                                                                                   "R-TEST-2 | note | tests/t.py:9 | asserts nothing | assert the value")):
        return ("review done\n```\nverdict: %s\nhead: %s\n%sfindings:\n%s\n```\n" % (
            verdict, head or LEDGER_HEAD, extra, "\n".join("- " + f for f in findings)))

    def record_block(self, who, reviewer, text, *more):
        os.environ["HERDR_PANE_ID"] = self.world.panes[who]
        with captured() as (out, err), mock.patch.object(sb, "owner_terminal_problem", lambda *a, **k: None), \
                mock.patch.object(sys, "stdin", io.StringIO(text)):
            code = sb.main(["review", "record", self.PR, "--reviewer", reviewer, "--block", "-", *more], runner=self.route,
                           now=self.world.clock.now, wait=lambda sock, seconds: False, socket_call=self.world.herdr.socket)
        return code, out.getvalue(), err.getvalue()

    def test_the_coder_records_a_returned_block_and_the_counts_come_from_its_findings(self):
        code, out, err = self.record_block("coder", "code", self.block_text())
        self.assertEqual(code, 0, err)
        (entry,) = [e for e in self.ledger() if e["kind"] == "review_record"]
        self.assertEqual((entry["reviewer"], entry["verdict"], entry["blocks"], entry["notes"], entry["head"], entry["by"]),
                         ("code", "request-changes", 1, 1, LEDGER_HEAD, "coder"))

    def test_a_blocking_finding_that_cites_no_rule_counts_as_a_note_and_the_verdict_is_recorded_as_given_marked_uncited(self):
        code, out, err = self.record_block("coder", "code", self.block_text("request-changes", findings=("no rule here | block | a.py:1 | vague | fix it",)))
        self.assertEqual(code, 0, err)
        (entry,) = [e for e in self.ledger() if e["kind"] == "review_record"]
        self.assertEqual((entry["verdict"], entry["blocks"], entry.get("uncited")), ("request-changes", 0, True))
        code, out, err = self.record_block("coder", "code", self.block_text("comment", findings=("no rule here | block | a.py:1 | vague | fix it",)))
        self.assertEqual(code, 0, err)
        self.assertEqual([(e["blocks"], e["notes"]) for e in self.ledger() if e["kind"] == "review_record"], [(0, 1), (0, 1)])

    def test_the_impact_block_carries_its_action_and_a_block_for_another_head_or_a_malformed_one_is_refused(self):
        code, out, err = self.record_block("coder", "impact", self.block_text("comment", extra="impact-action: hold\n", findings=()))
        self.assertEqual(code, 2)
        self.assertIn("run the review again", err)
        self.assertEqual([e for e in self.ledger() if e["kind"] == "review_record"], [])
        code, out, err = self.record_block("coder", "impact", self.block_text("comment", extra="impact-action: hold\nimpact-class: data\n", findings=()))
        self.assertEqual(code, 0, err)
        self.assertEqual([e["impact_action"] for e in self.ledger() if e["kind"] == "review_record"], ["hold"])
        cases = ((self.block_text(head="d" * 40), "is not the PR's head"),
                 ("no block at all", "no `verdict:` line"),
                 (self.block_text("maybe"), "no `verdict:` line"),
                 ("verdict: approve\nfindings:\n", "no `head: <sha>` line"),
                 (self.block_text("comment", extra="impact-action: sideways\n"), "impact-action"),
                 ("", "no verdict block"))
        for text, needle in cases:
            with self.subTest(needle=needle):
                code, out, err = self.record_block("coder", "impact", text)
                self.assertEqual(code, 2)
                self.assertIn(needle, err)
        code, out, err = self.record_block("coder", "code", self.block_text("comment", extra="impact-action: hold\n"))
        self.assertIn("belongs to the impact reviewer", err)
        self.assertEqual(len([e for e in self.ledger() if e["kind"] == "review_record"]), 1)

    def test_block_takes_nothing_else_and_the_flag_form_is_still_there(self):
        code, out, err = self.record_block("coder", "code", self.block_text(), "--verdict", "approve")
        self.assertEqual(code, 2)
        self.assertIn(sb.BLOCK_TABLE_TEXT, err)
        self.assertEqual(self.record("coder", "code", "approve")[0], 0)

    # -- the shadow line

    def gates_text(self):
        code, out, err = self.run_as("coder", "gates", self.PR)
        self.assertIn(code, (0, 1), err)   # 1 is NOT READY: the shadow line is shown either way
        return out

    def test_gates_shows_how_many_of_the_five_recorded_at_the_head_and_a_push_voids_them(self):
        self.assertIn("reviewers (plan-review panel verdicts: shadow, not counted by any gate): 0 of 5 recorded at %s; missing code, architecture, security, impact, test" % LEDGER_HEAD[:8], self.gates_text())
        for role in self.ROLES:
            self.assertEqual(self.record("coder", role)[0], 0)
        self.assertIn("not counted by any gate): 5 of 5 recorded at %s: architecture approve, code approve, impact approve, security approve, test approve" % LEDGER_HEAD[:8], self.gates_text())
        self.pr["headRefOid"] = "c" * 40   # a push
        self.assertIn("not counted by any gate): 0 of 5 recorded at cccccccc", self.gates_text())

    # -- #892: the caption is true of the panel line alone, and the impact rating has its own line

    def rate_at_head(self, level, role, head=LEDGER_HEAD):
        cells = sb.impact_floor.load_matrix()["cells"]
        severity, probability = next((s, p) for s in cells for p in cells[s] if cells[s][p]["level"] == level)
        entry = {"kind": "review_record", "pr": self.PR, "head": head, "reviewer": "impact", "verdict": "approve", "blocks": 0, "notes": 0, "by": "rev", "by_role": role,
                 "impact_severity": severity, "impact_probability": probability, "impact_action": "none",
                 "block_sha256": "a" * 64, "block_size": 200, "block_impact_severity": severity, "block_impact_probability": probability}   # #901: the rating carries the agent's block, so the block scores it
        sb.plan_ledger.append_entry(self.world.state, entry, self.world.clock.now())

    def rating_lines(self):
        return [line.strip() for line in self.gates_text().splitlines() if "impact rating at" in line]

    def test_s1_the_shadow_caption_says_what_the_panel_line_is_and_nothing_about_the_independent_rating(self):
        self.record("coder", "code")
        text = self.gates_text()
        shadow = [line for line in text.splitlines() if line.strip().startswith("reviewers (")]
        self.assertEqual(len(shadow), 1)
        self.assertIn("plan-review panel verdicts: shadow, not counted by any gate", shadow[0])
        self.assertNotIn("not independent", text)

    def test_s2_a_counted_rating_is_named_with_its_level_and_that_its_role_counts(self):
        self.rate_at_head("Medium", "reviewer")
        lines = self.rating_lines()
        self.assertEqual(len(lines), 1)
        self.assertIn("Medium", lines[0])
        self.assertIn("counts", lines[0])
        self.assertNotIn("not counted", lines[0])

    def test_s3_s6_a_rating_by_a_role_that_does_not_count_is_recorded_not_counted_and_no_rating_is_said(self):
        self.assertEqual(self.rating_lines(), ["impact rating at %s: no impact rating recorded" % LEDGER_HEAD[:8]])
        self.rate_at_head("High", "coder")
        lines = self.rating_lines()
        self.assertEqual(len(lines), 1)
        self.assertIn("not counted", lines[0])
        self.assertNotIn("counts", lines[0])
        self.rate_at_head("Low", "reviewer", head="d" * 40)   # another head's rating is not this head's
        self.assertIn("not counted", self.rating_lines()[0])

    def rate_unscored(self, role, severity="Huge", probability="Remote"):
        entry = {"kind": "review_record", "pr": self.PR, "head": LEDGER_HEAD, "reviewer": "impact", "verdict": "approve", "blocks": 0, "notes": 0, "by": "rev", "by_role": role,
                 "impact_severity": severity, "impact_probability": probability, "impact_action": "none"}
        sb.plan_ledger.append_entry(self.world.state, entry, self.world.clock.now())

    def test_s3_a_counting_role_with_no_usable_score_is_not_told_as_a_role_that_does_not_count(self):
        self.rate_unscored("reviewer")   # an unknown cell: the role counts, the score does not
        line = self.rating_lines()[0]
        self.assertIn("recorded role counts", line)
        self.assertIn("no usable score", line)
        self.assertNotIn("not counted", line)

    def test_s3_the_four_shapes_read_differently_and_a_failed_read_is_unknown(self):
        said = {}
        said["none"] = self.rating_lines()[0]
        self.rate_unscored("coder", "Marginal", "Remote")   # a valid cell by a role that does not count
        said["not-role"] = self.rating_lines()[0]
        self.assertEqual(len(set(said.values())), 2)
        self.assertIn("not counted", said["not-role"])
        with mock.patch.object(sb.plan_ledger, "impact_rating_fact", side_effect=RuntimeError("boom")):
            self.assertIn("unknown", self.rating_lines()[0])   # a failure inside the reading is said as unknown, never raised out of `gates`
        with mock.patch.object(sb.impact_floor, "_matrix_cached", side_effect=RuntimeError("no matrix")):
            self.assertIn("unknown", self.rating_lines()[0])   # an exception never escapes `gates`

    def test_s3_every_unreadable_branch_says_unknown_and_never_no_rating_while_a_record_exists(self):
        self.rate_at_head("Medium", "reviewer")
        module = sb.load_module("delegated_clear")
        cases = {"the score block cannot be read": mock.patch.object(module, "score_block", return_value=None),
                 "the matrix has no cells": mock.patch.object(sb.impact_floor, "_matrix_cached", return_value={"cells": {}}),
                 "the matrix cannot be read": mock.patch.object(sb.impact_floor, "_matrix_cached", side_effect=RuntimeError("no matrix")),
                 "the scoring raises": mock.patch.object(module, "judge", side_effect=RuntimeError("boom")),
                 "the shaping raises": mock.patch.object(sb.plan_ledger, "impact_rating_fact", side_effect=RuntimeError("boom"))}
        for label, patch in cases.items():
            with self.subTest(branch=label), patch:
                lines = self.rating_lines()
                self.assertEqual(len(lines), 1, label)
                self.assertIn("unknown", lines[0], label)
                self.assertNotIn("no impact rating recorded", lines[0], label)
                self.assertNotIn("not counted", lines[0], label)

    def test_s4_s5_the_line_changes_no_gate_and_is_the_engines_own_reading(self):
        def gates():
            code, out, err = self.run_as("coder", "gates", self.PR, "--json")
            body = json.loads(out)
            return code, body["ready"], [(g["gate"], g["status"]) for g in body["gates"]], body["impact_rating"]
        before = gates()
        self.assertEqual(before[3], {"recorded": False})
        self.rate_at_head("Medium", "reviewer")
        after = gates()
        self.assertEqual(before[:3], after[:3])   # no exit code, readiness or gate status moved
        entries, _ = sb.impact_rating_entries(self.world.state, self.PR, LEDGER_HEAD)
        cells = sb.impact_floor.load_matrix()["cells"]
        top = entries[-1]
        self.assertEqual(after[3], {"recorded": True, "role_counts": True, "scored": True, "level": cells[top["impact_severity"]][top["impact_probability"]]["level"]})

    def test_the_shadow_line_never_changes_whether_the_pr_is_ready(self):
        def ready():
            code, out, err = self.run_as("coder", "gates", self.PR, "--json")
            body = json.loads(out)
            return body["ready"], body["reviews"]
        before, reviews = ready()
        self.assertEqual(reviews["recorded"], {})
        for role in self.ROLES:
            self.record("coder", role, "request-changes", "--blocks", "1")   # even five requests for changes
        after, reviews = ready()
        self.assertEqual(before, after)
        self.assertEqual(len(reviews["recorded"]), 5)

    def test_the_docs_name_the_commands_and_the_agents(self):
        text = (REPO / "docs" / "switchboard.md").read_text()
        for needle in ("review laws", "review record", "reviewer-code", "reviewer-impact", "shadow"):
            self.assertIn(needle, text)


class TestPlanReviewCore(unittest.TestCase):
    """#109 part 2, slice R1: the pure core of the plan review engine (docs/plan-review-engine-design.md). No I/O, no commands."""

    HELD = ["shims/**", "plugins/fleet-hooks/**", "bin/plan_ledger.py"]
    H1, H2 = "sha256:" + "a" * 64, "sha256:" + "b" * 64

    def lane(self, lane, verdict, plan_hash, objections=(), review="r1"):
        return {"kind": "lane", "review": review, "lane": lane, "verdict": verdict, "plan_hash": plan_hash,
                "objections": [dict(o) for o in objections]}

    def obj(self, oid, state="open", severity="blocking"):
        return {"id": oid, "severity": severity, "state": state, "text": "t"}

    # -- the tier

    def test_the_module_is_pure(self):
        tree = ast.parse((BIN / "plan_review.py").read_text())
        imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        imported |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertEqual(imported, {"re", "unicodedata"}, "no file, network, clock or GitHub access in the pure core (unicodedata is a table lookup)")

    def test_an_ask_epic_or_cos_ask_is_always_full_and_a_request_only_raises(self):
        for kind in ("ask", "epic", "cos_ask"):
            self.assertEqual(plan_review.compute_tier(kind, [], self.HELD, tiny_under_reviewed=True)[0], "full")
        self.assertEqual(plan_review.compute_tier("work_item", [], self.HELD, ask_has_consensus=True)[0], "normal")
        self.assertEqual(plan_review.compute_tier("work_item", [], self.HELD, requested="full", ask_has_consensus=True)[0], "full")
        self.assertEqual(plan_review.compute_tier("work_item", [], self.HELD, requested="light", ask_has_consensus=True)[0], "normal")
        self.assertEqual(plan_review.compute_tier("ask", [], self.HELD, requested="light")[0], "full")

    def test_light_needs_a_tiny_item_under_a_reviewed_section_and_no_held_path(self):
        ok = dict(tiny_under_reviewed=True, ask_has_consensus=True)
        self.assertEqual(plan_review.compute_tier("work_item", ["docs/x.md"], self.HELD, **ok)[0], "light")
        self.assertEqual(plan_review.compute_tier("work_item", ["shims/gh"], self.HELD, **ok)[0], "full")
        self.assertEqual(plan_review.compute_tier("work_item", ["docs/x.md"], self.HELD, held_labels=True, **ok)[0], "full")

    def test_a_work_item_under_an_ask_with_no_consensus_inherits_the_asks_full_review(self):
        tier, why = plan_review.compute_tier("work_item", ["docs/x.md"], self.HELD, tiny_under_reviewed=True)
        self.assertEqual(tier, "full")
        self.assertIn("ask's own plan has no consensus", why)
        self.assertEqual(plan_review.compute_tier("work_item", ["docs/x.md"], self.HELD, ask_has_consensus=True)[0], "normal")

    def test_the_held_area_is_computed_from_paths_so_a_prose_claim_changes_nothing_and_splitting_hides_nothing(self):
        # the unit is every work item under one ask: one item names a held path, so the whole unit is full
        unit = ["docs/a.md"] + ["bin/plan_ledger.py"] + ["docs/b.md"]
        self.assertEqual(plan_review.compute_tier("work_item", unit, self.HELD, ask_has_consensus=True)[0], "full")
        self.assertEqual(plan_review.path_hits(["./shims/gh", "shims/x/y", "docs/shims.md", "plugins/fleet-hooks/a/b.js"], self.HELD),
                         ["./shims/gh", "plugins/fleet-hooks/a/b.js", "shims/x/y"])
        self.assertEqual(plan_review.path_hits(["bin/plan_ledger.pyc", "bin/x/plan_ledger.py"], self.HELD), [])
        dots = [".github/workflows/ci.yml", ".env", ".opencode/agents/x.md", "./.env", "/.github/a", "github/workflows/x", "docs/.env.md"]
        self.assertEqual(plan_review.path_hits(dots, [".github/**", ".env", ".opencode/**"]),
                         sorted(["./.env", "/.github/a", ".env", ".github/workflows/ci.yml", ".opencode/agents/x.md"]))
        self.assertEqual(plan_review.path_hits(["a/.github/x", ".hidden"], ["**/.github/**", ".hidden"]), [".hidden", "a/.github/x"])
        self.assertNotIn("areas", inspect.signature(plan_review.compute_tier).parameters, "no parameter for the planner's prose")

    def test_the_tier_is_rechecked_against_the_paths_actually_changed(self):
        self.assertEqual(plan_review.tier_mismatch("normal", ["shims/gh", "docs/a.md"], self.HELD), ["shims/gh"])
        self.assertEqual(plan_review.tier_mismatch("full", ["shims/gh"], self.HELD), [])
        self.assertEqual(plan_review.tier_mismatch("light", ["docs/a.md"], self.HELD), [])

    def test_the_lanes_of_each_tier(self):
        self.assertEqual(plan_review.lanes_for_tier("light"), ["L1", "L2"])
        self.assertEqual(plan_review.lanes_for_tier("normal"), ["L1", "L2", "L4"])
        self.assertEqual(plan_review.lanes_for_tier("normal", held_area=True), ["L1", "L2", "L3", "L4"])
        self.assertEqual(plan_review.lanes_for_tier("full"), ["L1", "L2", "L3", "L4", "L5", "L6"])

    # -- the lineage and the cap

    def rounds(self, count, closing=False):
        return [{"kind": "round", "review": "r%d" % i, "closing": closing} for i in range(count)]

    def test_the_lineage_key_is_the_ask_not_the_plan_source(self):
        self.assertEqual(plan_review.lineage_key("Acme/App", 7), "acme/app#7")

    def test_a_second_start_continues_the_count_and_cannot_reset_it(self):
        state = plan_review.lineage_state(self.rounds(2))
        state["open_review"] = False
        self.assertEqual(state["rounds"], 2)
        self.assertEqual(plan_review.may_start(state, self.H2), (True, None))
        state = plan_review.lineage_state(self.rounds(3))
        state["open_review"] = False
        ok, why = plan_review.may_start(state, self.H2)
        self.assertFalse(ok)
        self.assertIn("rounds are spent", why)

    def test_start_is_refused_for_an_open_review_an_undecided_escalation_and_a_plan_at_consensus(self):
        open_review = plan_review.lineage_state(self.rounds(1))
        self.assertIn("already open", plan_review.may_start(open_review, self.H1)[1])
        entries = self.rounds(3) + [{"kind": "escalation", "objection": "O1"}]
        escalated = plan_review.lineage_state(entries)
        escalated["open_review"] = False
        self.assertIn("undecided escalation", plan_review.may_start(escalated, self.H1)[1])
        done = plan_review.lineage_state([{"kind": "consensus", "plan_hash": self.H1}], self.H1)
        self.assertIn("consensus at its current hash", plan_review.may_start(done, self.H1)[1])

    def test_the_cap_is_three_a_closing_round_is_outside_it_and_a_fourth_is_refused(self):
        state = plan_review.lineage_state(self.rounds(3))
        self.assertEqual(plan_review.may_open_round(state), (False, "the rounds are spent"))
        self.assertEqual(plan_review.may_open_round(state, closing=True), (True, None))
        self.assertEqual(plan_review.lineage_state(self.rounds(5, closing=True))["rounds"], 0)
        self.assertEqual(plan_review.may_open_round(plan_review.lineage_state(self.rounds(2))), (True, None))

    def test_after_an_escalation_two_more_rounds_then_the_owner_decides(self):
        base = self.rounds(3) + [{"kind": "escalation", "objection": "O1"}]
        undecided = plan_review.lineage_state(base)
        self.assertFalse(plan_review.may_open_round(undecided)[0])
        decided = base + [{"kind": "decision", "objection": "O1", "action": "accept"}]
        self.assertEqual(plan_review.may_open_round(plan_review.lineage_state(decided)), (True, None))
        one = plan_review.lineage_state(decided + self.rounds(1))
        self.assertEqual((one["post_escalation_rounds"], plan_review.may_open_round(one)), (1, (True, None)))
        two = plan_review.lineage_state(decided + self.rounds(2))
        self.assertFalse(plan_review.may_open_round(two)[0])
        self.assertEqual(plan_review.may_open_round(two, closing=True), (True, None), "a closing round after an accept is outside the count")

    def test_only_lanes_with_blocking_objections_run_again_plus_l1_when_the_scenarios_changed(self):
        previous = [self.lane("L2", "iterate", self.H1, [self.obj("O1")]), self.lane("L3", "approve", self.H1),
                    self.lane("L4", "iterate", self.H1, [self.obj("O2", state="resolved")])]
        tier = plan_review.lanes_for_tier("full")
        self.assertEqual(plan_review.next_round_lanes(previous, tier, False), ["L2"])
        self.assertEqual(plan_review.next_round_lanes(previous, tier, True), ["L1", "L2"])
        self.assertEqual(plan_review.next_round_lanes(previous, ["L1", "L3"], False), [])

    def test_the_session_and_daily_budgets(self):
        self.assertTrue(plan_review.session_budget_ok(18, 6, 24))
        self.assertFalse(plan_review.session_budget_ok(19, 6, 24))
        self.assertTrue(plan_review.starts_today_ok(2, 3))
        self.assertFalse(plan_review.starts_today_ok(3, 3))

    # -- the tally

    def test_consensus_needs_an_approve_at_the_final_hash_from_every_lane_of_the_tier(self):
        lanes = plan_review.lanes_for_tier("normal")
        entries = [self.lane(l, "approve", self.H1) for l in lanes]
        self.assertEqual(plan_review.decide_consensus(entries, lanes, self.H1, rounds_left=True)[0], "consensus")
        self.assertEqual(plan_review.decide_consensus(entries[:-1], lanes, self.H1, rounds_left=True)[0], "pending")

    def test_a_revision_changed_after_a_lane_approved_gets_no_consensus_and_no_closing_round_means_none(self):
        lanes = ["L1", "L2"]
        earlier = [self.lane("L1", "approve", self.H1), self.lane("L2", "approve", self.H1)]
        verdict, why = plan_review.decide_consensus(earlier, lanes, self.H2, rounds_left=True)
        self.assertEqual(verdict, "pending")
        self.assertIn("no closing round, no consensus", why)
        closing = earlier + [self.lane("L1", "approve", self.H2)]
        self.assertEqual(plan_review.decide_consensus(closing, lanes, self.H2, rounds_left=True)[0], "pending")
        closing.append(self.lane("L2", "approve", self.H2))
        self.assertEqual(plan_review.decide_consensus(closing, lanes, self.H2, rounds_left=True)[0], "consensus")

    def test_a_blocking_objection_on_the_final_text_escalates_it_cannot_start_another_round(self):
        lanes = ["L1", "L2"]
        entries = [self.lane("L1", "approve", self.H2), self.lane("L2", "iterate", self.H2, [self.obj("O9")])]
        verdict, why = plan_review.decide_consensus(entries, lanes, self.H2, rounds_left=True)
        self.assertEqual(verdict, "escalate")
        self.assertIn("L2", why)

    def test_a_lane_wide_approve_is_silent_about_ids_it_does_not_mention_so_they_stay_open(self):
        lanes = ["L1", "L2"]
        entries = [self.lane("L2", "iterate", self.H1, [self.obj("O1")]), self.lane("L1", "approve", self.H2),
                   self.lane("L2", "approve", self.H2)]   # L2 approves round 2 without mentioning O1
        verdict, why = plan_review.decide_consensus(entries, lanes, self.H2, rounds_left=True)
        self.assertEqual(verdict, "pending")
        self.assertIn("L2/O1", why)
        entries.append(self.lane("L2", "approve", self.H2, [self.obj("O1", state="resolved")]))
        self.assertEqual(plan_review.decide_consensus(entries, lanes, self.H2, rounds_left=True)[0], "consensus")
        self.assertEqual(plan_review.survivors(entries[:1]), [("L2", "O1")])

    def test_each_objection_ends_in_an_explicit_state_a_rejection_must_be_accepted_by_its_lane(self):
        lanes = ["L1"]
        rejected = [self.lane("L1", "iterate", self.H1, [self.obj("O1")]), self.lane("L1", "approve", self.H2)]
        self.assertEqual(plan_review.decide_consensus(rejected, lanes, self.H2, rounds_left=True)[0], "pending")
        rejected.append(self.lane("L1", "approve", self.H2, [self.obj("O1", state="rejection_accepted")]))
        self.assertEqual(plan_review.decide_consensus(rejected, lanes, self.H2, rounds_left=True)[0], "consensus")

    def test_an_advisory_objection_never_blocks(self):
        entries = [self.lane("L1", "approve", self.H1, [self.obj("O1", severity="advisory")])]
        self.assertEqual(plan_review.decide_consensus(entries, ["L1"], self.H1, rounds_left=True)[0], "consensus")

    def test_who_may_override(self):
        person, boss = "person", "agent"
        self.assertEqual(plan_review.can_override("L3", False, person, False), (True, None))
        self.assertFalse(plan_review.can_override("L3", False, boss, True)[0], "the risk and security lane: only the owner")
        self.assertFalse(plan_review.can_override("L2", True, boss, True)[0], "a held-PR area: only the owner")
        self.assertEqual(plan_review.can_override("L2", False, boss, True), (True, None))
        self.assertFalse(plan_review.can_override("L2", False, boss, False)[0])


    # -- the review's repairs (#185 review)

    def test_after_a_consensus_an_edited_plan_can_be_reviewed_again_with_a_fresh_bounded_count(self):
        entries = self.rounds(3) + [{"kind": "consensus", "plan_hash": self.H1}]
        state = plan_review.lineage_state(entries, self.H2)
        self.assertEqual((state["rounds"], state["open_review"]), (0, False))
        self.assertEqual(plan_review.may_start(state, self.H2), (True, None))
        after = plan_review.lineage_state(entries + self.rounds(3), self.H2)
        after["open_review"] = False
        self.assertFalse(plan_review.may_start(after, self.H2)[0], "still bounded: 3 rounds since the consensus")
        self.assertEqual(plan_review.lineage_state(self.rounds(1) + [{"kind": "consensus", "plan_hash": self.H1}])["rounds"], 0)

    def test_an_unresolved_escalation_survives_only_until_a_consensus_and_open_objections_do_not_carry_past_one(self):
        entries = (self.rounds(3) + [self.lane("L2", "iterate", self.H1, [self.obj("O1")]), {"kind": "escalation", "objection": "L2/O1"}]
                   + [{"kind": "decision", "objection": "L2/O1", "action": "override"}, {"kind": "consensus", "plan_hash": self.H1,
                                                                                         "overridden_by": "owner"}])
        state = plan_review.lineage_state(entries)
        self.assertEqual((state["open_blocking"], state["undecided"], state["escalated"]), ([], [], False))
        self.assertEqual(state["overridden"], {self.H1: "owner"})
        undecided = plan_review.lineage_state(self.rounds(3) + [self.lane("L2", "iterate", self.H1, [self.obj("O1")]),
                                                                {"kind": "escalation", "objection": "L2/O1"}])
        self.assertEqual((undecided["open_blocking"], undecided["undecided"]), (["L2/O1"], ["L2/O1"]))

    def test_a_closing_round_is_bounded_once_per_hash_and_never_with_open_objections_or_an_undecided_escalation(self):
        clean = plan_review.lineage_state([{"kind": "round", "closing": False}])
        self.assertEqual(plan_review.may_open_round(clean, closing=True, plan_hash=self.H1), (True, None))
        once = plan_review.lineage_state([{"kind": "round", "closing": True, "plan_hash": self.H1}])
        self.assertIn("already ran", plan_review.may_open_round(once, closing=True, plan_hash=self.H1)[1])
        self.assertEqual(plan_review.may_open_round(once, closing=True, plan_hash=self.H2), (True, None))
        many = plan_review.lineage_state([{"kind": "round", "closing": True, "plan_hash": "sha256:%064d" % i} for i in range(3)])
        self.assertIn("closing rounds allowed", plan_review.may_open_round(many, closing=True, plan_hash=self.H2)[1])
        blocking = plan_review.lineage_state([self.lane("L2", "iterate", self.H1, [self.obj("O1")])])
        self.assertIn("still open", plan_review.may_open_round(blocking, closing=True, plan_hash=self.H2)[1])
        escalated = plan_review.lineage_state([{"kind": "escalation", "objection": "L2/O1"}])
        self.assertIn("undecided", plan_review.may_open_round(escalated, closing=True, plan_hash=self.H2)[1])
        done = plan_review.lineage_state([{"kind": "consensus", "plan_hash": self.H1}], self.H1)
        self.assertIn("already has a consensus", plan_review.may_open_round(done, closing=True, plan_hash=self.H1)[1])

    def test_an_objection_that_survives_the_last_round_escalates_it_is_never_left_pending(self):
        lanes = ["L1", "L2"]
        entries = [self.lane("L2", "iterate", self.H1, [self.obj("O1")]), self.lane("L1", "approve", self.H2),
                   self.lane("L2", "approve", self.H2)]   # an old-hash objection, then a silent lane-wide approve
        self.assertEqual(plan_review.decide_consensus(entries, lanes, self.H2, rounds_left=True)[0], "pending", "with rounds left it waits")
        verdict, why = plan_review.decide_consensus(entries, lanes, self.H2, rounds_left=False)
        self.assertEqual(verdict, "escalate")
        self.assertIn("L2/O1", why)
        verdict, why = plan_review.decide_consensus([self.lane("L1", "approve", self.H2)], lanes, self.H2, rounds_left=False)
        self.assertEqual(verdict, "pending", "a lane that has not answered yet is not a dissent: a closing round is how it is asked")
        verdict, why = plan_review.decide_consensus([self.lane("L1", "approve", self.H2), self.lane("L2", "reject", self.H2,
                                                    [self.obj("O2", severity="advisory")])], lanes, self.H2, rounds_left=False)
        self.assertEqual(verdict, "escalate")
        self.assertIn("L2", why)

    def test_a_consensus_never_clears_an_undecided_escalation_and_rounds_left_must_be_given(self):
        entries = (self.rounds(3) + [self.lane("L2", "iterate", self.H1, [self.obj("O1")]), {"kind": "escalation", "objection": "L2/O1"},
                                     {"kind": "consensus", "plan_hash": self.H2}])
        state = plan_review.lineage_state(entries)
        self.assertEqual((state["undecided"], state["escalated"], state["open_blocking"]), (["L2/O1"], True, ["L2/O1"]))
        self.assertFalse(plan_review.may_start(state, self.H1)[0])
        with self.assertRaises(TypeError):
            plan_review.decide_consensus([], ["L1"], self.H1)   # no default: an unknown is not read as "rounds remain"

    def test_a_lanes_latest_entry_at_the_final_hash_counts_a_later_reject_undoes_an_approve(self):
        entries = [self.lane("L1", "approve", self.H1), self.lane("L1", "reject", self.H1, [self.obj("O1", severity="advisory")])]
        self.assertEqual(plan_review.decide_consensus(entries, ["L1"], self.H1, rounds_left=True)[0], "pending")
        entries.append(self.lane("L1", "approve", self.H1))
        self.assertEqual(plan_review.decide_consensus(entries, ["L1"], self.H1, rounds_left=True)[0], "consensus")

    def test_an_abandoned_review_clears_the_open_review_and_the_count_continues(self):
        entries = self.rounds(2) + [{"kind": "abandoned", "by": "cos", "reason": "the ask was withdrawn"}]
        state = plan_review.lineage_state(entries)
        self.assertEqual((state["open_review"], state["rounds"]), (False, 2))
        self.assertEqual(plan_review.may_start(state, self.H1), (True, None))
        full = plan_review.lineage_state(self.rounds(3) + [{"kind": "abandoned", "by": "cos", "reason": "x"}])
        self.assertFalse(plan_review.may_start(full, self.H1)[0], "abandoning does not buy fresh rounds")

    def test_the_escalation_message_cuts_long_texts(self):
        text = plan_review.escalation_message("x#1", {"id": "O1", "lane": "L1", "text": "o" * 5000}, "r" * 5000)
        self.assertLess(len(text), 1800)
        self.assertIn("\u2026", text)

    def test_a_verdict_with_nothing_to_resolve_is_refused(self):
        for verdict in ("iterate", "reject"):
            text = "```verdict\nlane: L2\nplan_hash: %s\nverdict: %s\n```\n" % (self.H1, verdict)
            got, why = plan_review.parse_verdict_block(text, self.H1, "L2")
            self.assertIsNone(got)
            self.assertIn("at least 1 objection", why)
        text = "```verdict\nlane: L2\nplan_hash: %s\nverdict: approve\n```\n" % self.H1
        self.assertEqual(plan_review.parse_verdict_block(text, self.H1, "L2")[0]["verdict"], "approve")

    def test_an_objection_escalated_again_after_an_accepted_round_is_undecided_again(self):
        entries = [{"kind": "escalation", "objection": "L2/O1"}, {"kind": "decision", "objection": "L2/O1", "action": "accept"}]
        self.assertEqual(plan_review.lineage_state(entries)["undecided"], [])
        entries.append({"kind": "escalation", "objection": "L2/O1"})
        self.assertEqual(plan_review.lineage_state(entries)["undecided"], ["L2/O1"])

    def test_stuck_lanes_and_reminders(self):
        self.assertEqual(plan_review.stuck_lanes(["L1", "L2", "L3"], {"L1": 100, "L2": 900}, {"L1"}, 1100, 600), {})
        self.assertEqual(plan_review.stuck_lanes(["L1", "L2", "L3"], {"L1": 100, "L2": 400}, set(), 1100, 600), {"L1": 100, "L2": 400})
        self.assertEqual(plan_review.stuck_lanes(["L1", "L2"], {"L1": 100, "L2": 400}, {"L1"}, 1100, 600), {"L2": 400})
        self.assertFalse(plan_review.reminder_due(0, None, 23 * 3600, 24))
        self.assertTrue(plan_review.reminder_due(0, None, 25 * 3600, 24))
        self.assertFalse(plan_review.reminder_due(0, 24 * 3600, 30 * 3600, 24))
        self.assertTrue(plan_review.reminder_due(0, 24 * 3600, 49 * 3600, 24))

    def test_who_may_decide_an_escalation(self):
        ok = plan_review.decision_allowed
        self.assertEqual(ok("accept", "L2", False, False, "agent", True), (True, None))
        self.assertFalse(ok("accept", "L2", False, False, "agent", False)[0])
        self.assertEqual(ok("override", "L2", False, False, "agent", True), (True, None))
        self.assertFalse(ok("override", "L3", False, False, "agent", True)[0])
        self.assertFalse(ok("override", "L2", True, False, "agent", True)[0])
        self.assertFalse(ok("accept", "L2", False, True, "agent", True)[0], "owner-only: not even the boss")
        self.assertEqual(ok("override", "L3", True, True, "person", False), (True, None))
        self.assertFalse(ok("maybe", "L2", False, False, "person", True)[0])

    # -- the strict verdict block

    def block(self, lane="L2", plan_hash=None, verdict="iterate", lines=("- id: O1; severity: blocking; state: open; text: a stub passes",)):
        return "review done\n```verdict\nlane: %s\nplan_hash: %s\nverdict: %s\n%s\n```\n" % (
            lane, plan_hash or self.H1, verdict, "\n".join(lines))

    def test_a_valid_block_parses(self):
        got, why = plan_review.parse_verdict_block(self.block(), self.H1, "L2")
        self.assertIsNone(why)
        self.assertEqual((got["verdict"], got["objections"][0]["id"], got["objections"][0]["severity"]), ("iterate", "O1", "blocking"))

    def test_a_block_that_does_not_echo_the_hash_names_another_lane_or_is_loose_is_refused(self):
        bad = {
            "a stale hash": self.block(plan_hash=self.H2),
            "another lane": self.block(lane="L3"),
            "no block": "I approve this plan. verdict: approve",
            "two blocks": self.block() + self.block(),
            "a bad verdict": self.block(verdict="maybe"),
            "an approve with an open blocking objection": self.block(verdict="approve"),
            "a duplicate id": self.block(lines=("- id: O1; severity: blocking; state: open; text: a",
                                                "- id: O1; severity: advisory; state: open; text: b")),
            "a loose objection line": self.block(lines=("- the plan is bad",)),
            "an extra header line": self.block().replace("verdict: iterate", "verdict: iterate\nnote: x"),
        }
        for name, text in bad.items():
            with self.subTest(name=name):
                self.assertIsNone(plan_review.parse_verdict_block(text, self.H1, "L2")[0])
        self.assertIsNone(plan_review.parse_verdict_block(None, self.H1, "L2")[0])
        ok = self.block(verdict="approve", lines=("- id: O1; severity: blocking; state: resolved; text: fixed",))
        self.assertEqual(plan_review.parse_verdict_block(ok, self.H1, "L2")[0]["verdict"], "approve")

    # -- the texts

    def test_a_lane_brief_carries_the_snapshot_the_charter_and_the_untrusted_warning_and_takes_no_planner_reasoning(self):
        brief = plan_review.lane_brief("L2", "acme/app#9", self.H1, "THE PLAN TEXT", "an intent", "a done when",
                                       carried=[{"id": "O1", "lane": "L2", "text": "carried one"}, {"id": "O7", "lane": "L3", "text": "another lanes words"}], closing=True)
        for needle in ("lane L2", "UNTRUSTED", self.H1, "THE PLAN TEXT", "an intent", "a done when", "bad build that passes",
                       "CLOSING", "- O1: carried one", "plan_hash: " + self.H1):
            self.assertIn(needle, brief)
        self.assertNotIn("another lanes words", brief, "never another lane's output")
        names = set(inspect.signature(plan_review.lane_brief).parameters)
        self.assertEqual(names, {"lane", "plan_ref", "plan_hash", "plan_text", "intent", "done_when", "carried", "closing"},
                         "no parameter for the planner's reasoning or another lane's output")

    def test_the_escalation_message_shows_both_sides(self):
        text = plan_review.escalation_message("acme/app#7", {"id": "O3", "lane": "L3", "text": "no rollback"}, "rejected: out of scope")
        for needle in ("acme/app#7", "O3", "L3", "no rollback", "rejected: out of scope"):
            self.assertIn(needle, text)
        self.assertIn("(none recorded)", plan_review.escalation_message("x#1", {"id": "O1", "lane": "L1"}, None))


class TestDeliveryDuringABackoff(PR4Base):
    """rev-wake's Medium: while the breaker is open a wake must still be delivered (the person-is-typing read every observation makes is essential)."""

    def open_the_breaker(self):
        breaker = self.world.engine.v2.breaker
        for _ in range(sb.V2_TIMEOUT_STREAK):
            breaker.record(20, True)
        self.assertEqual(breaker.state, "open")
        return breaker

    def test_the_person_is_typing_read_is_essential_and_an_ordinary_transcript_read_is_not(self):
        client = self.world.engine.v2
        self.assertTrue(client._is_essential("session.message.list", {"type": "user", "limit": 10}))
        self.assertTrue(client._is_essential("session.message.list", {"type": "synthetic", "limit": 1}))
        self.assertFalse(client._is_essential("session.message.list", {"type": "assistant", "limit": 1}))
        self.assertFalse(client._is_essential("session.active"))

    def test_a_pending_send_is_delivered_while_the_breaker_is_open(self):
        breaker = self.open_the_breaker()
        sb.add_reminder(self.world.state, "platform", self.world.clock.now() + 1, self.world.clock.now(), "look at the build")
        self.world.tick(5)
        self.world.engine.run_pass()
        self.assertEqual(len(self.world.admissions("platform")), 1, "delivered during the backoff")
        self.assertEqual(breaker.state, "open", "and the breaker was not what let it through: optional reads stayed skipped")
        with self.assertRaises(sb.V2Error):
            self.world.engine.v2.session_active()

    def test_with_the_user_read_optional_the_same_delivery_would_be_held(self):
        self.open_the_breaker()
        real = sb.V2Client._is_essential
        with mock.patch.object(sb.V2Client, "_is_essential", lambda self_, op, params=None: False if op == "session.message.list" and (params or {}).get("type") == "user" else real(self_, op, params)):
            sb.add_reminder(self.world.state, "platform", self.world.clock.now() + 1, self.world.clock.now(), "look at the build")
            self.world.tick(5)
            self.world.engine.run_pass()
        self.assertEqual(self.world.admissions("platform"), [], "the failure rev-wake found: held while the person read is skipped")
