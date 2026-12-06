"""Test classes moved out of bin/test-switchboard (text unchanged): cases_43."""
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
from test_cases_36 import WriteWorld


class BaselineWorld(WriteWorld):
    """The Chief of Staff, two orchestrators and their coders (TierWorld), a fake gh with labels, comments and PRs,
    and the fake v2. Every observation goes through the CLI or a file."""

    run_base = "t" * 40   # #1755: the base the fake's run list records; a test sets another to make the run stale

    def setUp(self):
        super().setUp()
        self.prs = {}
        counter = iter(range(1, 10 ** 6))  # message and key ids come from uuid4: a count, so ids repeat from run to run
        patcher = mock.patch.object(uuid, "uuid4", lambda: uuid.UUID(int=next(counter) << 64))
        patcher.start()
        self.addCleanup(patcher.stop)

    def route(self, argv, **kwargs):
        if argv[0] == FAKE_GH and argv[1:3] == ["pr", "view"]:
            if self.prs[int(argv[3])] is None:
                return subprocess.CompletedProcess(argv, 1, "", "HTTP 502 boom")
            return subprocess.CompletedProcess(argv, 0, self.prs[int(argv[3])], "")
        if argv[0] == FAKE_GH and argv[1] == "api" and "/actions/runs" in argv[2]:
            run = {"id": 1, "head_sha": re.search(r"head_sha=(\w+)", argv[2]).group(1), "status": "completed", "conclusion": "success", "pull_requests": [{"number": n, "base": {"sha": self.run_base}} for n in self.prs]}
            return subprocess.CompletedProcess(argv, 0, json.dumps({"workflow_runs": [run]}), "")
        if argv[0] == FAKE_GH and argv[1] == "api" and "/git/ref/heads/" in argv[2]:
            return subprocess.CompletedProcess(argv, 0, json.dumps({"object": {"sha": "t" * 40}}), "")
        if argv[0] == FAKE_GH and argv[1] == "api" and argv[2].endswith("..." + "t" * 40):
            return subprocess.CompletedProcess(argv, 0, json.dumps({"ahead_by": 3}), "")
        return super().route(argv, **kwargs)

    def who(self, name):
        """Run the next command as the fleet agent `name`, or as a person in a plain shell (`you`)."""
        if name == "you":
            os.environ.pop("HERDR_PANE_ID", None)
        else:
            self.as_agent(name)

    def cmd(self, who, *argv):
        self.who(who)
        code, out, err = self.main(*argv)
        return {"code": code, "out": out, "err": err}

    def fresh(self, who="cos", *flags):
        got = self.cmd(who, "decisions", "--fresh", "--json", *(flags or ("--tier", "all")))
        self.assertEqual(got["code"], 0, got["err"])
        body = json.loads(got["out"])
        return {"decisions": body["decisions"], "errors": body["errors"]}

    def add_worker(self, name, boss="api-orch", repo=API, issue=None):
        fleet = {"role": "coder", "reports_to": boss, "repo": repo}
        if issue is not None:
            fleet["issue"] = issue
        self.world.add_agent(name, fleet=fleet)

    def say(self, sender, state, text, issue=None, everything=False):
        self.world.new_engine("cli").report(sender, state, text, issue, everything=everything)
        self.world.tick(1)

    def send(self, boss, worker, text, issue=None):
        outcome = self.world.new_engine("cli").send(boss, worker, text, issue)
        self.world.tick(1)
        return outcome

    def titles(self, found=None):
        found = self.fresh() if found is None else found
        return sorted((d["agent"], d["kind"], d["title"]) for d in found["decisions"])

    def writes(self):
        """What the fake gh was asked to write, in order: `METHOD path`."""
        return ["%s %s" % (c[c.index("--method") + 1], c[2]) for c in self.gh.calls if "--method" in c]

    def labels(self):
        return {"%s#%d" % key: sorted(issue["labels"]) for key, issue in sorted(self.gh.issues.items())}

    def notes_to(self, name):
        """The text of every message admitted to `name`, newest last."""
        return [str(a.get("text") or a.get("prompt") or a) for a in self.world.admissions(name)]

    # -- the world a scenario builds: every helper below only drives the fakes and the CLI

    def set_config(self, **extra):
        """Rewrite the config file (and the engine) with `extra`, as an operator would."""
        raw = dict({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": FAKE_GH, "github_repos": [API, WEB],
                    "jev": {"replay": write_report_replay(self.home)}}, **TIER_LABELS)
        raw.update(extra)
        self.write_config(raw)
        self.world.config = sb.validate_config(json.loads(self.config_file.read_text()))
        self.world.engine = self.world.new_engine()

    def ask_permission(self, name, timed=True):
        return self.block(name, timed=timed)

    def ask_question(self, name):
        sid = self.world.sessions[name]
        self.world.v2.start_turn(sid, "fleet task", fleet=True, lasts=86400)
        self.world.herdr.panes[self.world.panes[name]]["status"] = "blocked"
        return self.world.v2.ask_form(sid)

    def daemon_pass(self, seconds=5, hub=True):
        """One daemon pass with the GitHub picture attached (what the daemon's hub holds), then the file."""
        self.world.tick(seconds)
        if hub:
            baseline_attach_hub(self.world.engine, self.route, self.world.clock.now)
        self.world.engine.run_pass()

    def derived(self):
        """The derivation itself on a daemon-style engine: the list with its notices, and its errors."""
        baseline_attach_hub(self.world.engine, self.route, self.world.clock.now)
        decisions, errors = baseline_derive(self.world.engine, self.world.clock.now)
        return {"decisions": decisions, "errors": errors}

    def file_body(self):
        body = json.loads((self.world.state / sb.DECISIONS_FILE).read_text())
        body["daemon_pid"] = "<pid>"
        return body

    def scrub(self, text):
        return text.replace(str(self.home), "<home>")

    def full_house(self):
        """One decision of every source kind, in every tier, and a notice."""
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos"])
        self.gh.issue(WEB, 4, "Pick the cache layer", labels=["me:awaiting-user"])
        self.gh.issue(API, 9, "Both labels on one issue", labels=["me:awaiting-cos", "me:awaiting-user"])
        self.world.tick(5)
        code = self.raise_batch()["code"]
        self.assertEqual(code, 0)
        self.world.tick(5)
        self.ask_permission("api-coder")
        self.ask_question("web-coder")
        self.world.tick(5)
        self.say("api-coder", "question", "Which table should hold the totals?", 6)
        self.say("api-orch", "blocked", "cannot build until the key is rotated", 7)
        self.say("web-orch", "question", "Which region for the cache?", 8)
        self.prs[7] = pr_view_json()
        self.assertEqual(self.cmd("api-coder", "notice", "pr", "acme/api#7", "please", "look")["code"], 0)
        self.world.tick(5)

    BATCH_ROWS = ("acme/api#31 | stale cache key | close it", "acme/api#32 | duplicate of 31 | close as duplicate of api#31",
                  "acme/api#33 | https://github.com/acme/api/issues/34 is done | label it done")

    def raise_batch(self, who="api-orch", title="Cleanup of stale issues", rows=BATCH_ROWS):
        argv = ["decisions", "batch", "--title", title]
        for row in rows:
            argv += ["--row", row]
        return self.cmd(who, *argv)

    # -- recording what a command did to the outside: the fake gh and the fake v2

    def mark(self):
        v2 = self.world.v2
        return {"gh": len(self.gh.calls), "comments": len(self.gh.comments), "labels": self.labels(),
                "perm": len(getattr(v2, "permission_replies", [])), "form": len(getattr(v2, "form_replies", [])),
                "admitted": {n: len(self.world.admissions(n)) for n in self.world.sessions},
                "escalated": dict(sb.read_escalated(self.world.state))}

    def step(self, who, *argv):
        """Run a command as `who` and say what it printed and what it did to the fakes."""
        before = self.mark()
        got = self.cmd(who, *argv)
        v2 = self.world.v2
        record = {"as": who, "argv": self.scrub(" ".join(argv)), "code": got["code"], "out": self.scrub(got["out"]),
                  "err": self.scrub(got["err"])}
        writes = ["%s %s" % (c[c.index("--method") + 1], c[2]) for c in self.gh.calls[before["gh"]:] if "--method" in c]
        effects = {"gh_writes": writes, "comments": [c["body"] for c in self.gh.comments[before["comments"]:]],
                   "labels_changed": {k: v for k, v in self.labels().items() if before["labels"].get(k) != v},
                   "permission_replies": list(getattr(v2, "permission_replies", []))[before["perm"]:],
                   "form_replies": list(getattr(v2, "form_replies", []))[before["form"]:],
                   "notes": {n: [a["text"] for a in self.world.admissions(n)][before["admitted"][n]:]
                             for n in self.world.sessions
                             if len(self.world.admissions(n)) > before["admitted"][n]},
                   "escalated_requests": sorted(set(sb.read_escalated(self.world.state)) - set(before["escalated"]))}
        record.update({k: v for k, v in effects.items() if v})
        return record

class TestDecisionBaselineSources(BaselineWorld):
    """Every source kind, in every tier: what the derivation lists (the fresh read, as `decisions --fresh` prints it)."""

    def test_every_source_kind_in_every_tier(self):
        self.full_house()
        found = self.derived()
        fresh = self.fresh()
        self.assertEqual([d for d in found["decisions"] if d["kind"] != "notice"], fresh["decisions"],
                         "`decisions --fresh` lists the derivation, less the notices")
        kinds = sorted({(d["kind"], d["tier"]) for d in found["decisions"]})
        baseline_golden(self, "sources", {"derived": found, "kinds_and_tiers": kinds})

    def test_a_pass_publishes_exactly_what_the_fresh_read_derives(self):
        self.full_house()
        self.daemon_pass()
        found = self.derived()
        self.assertEqual(self.file_body()["decisions"], found["decisions"])
        self.assertEqual(self.file_body()["errors"], found["errors"])

    def test_the_tier_rules_and_the_grace_timer(self):
        steps = {}
        tiers = lambda found: sorted((d["id"], d["kind"], d["tier"]) for d in found["decisions"])
        self.gh.issue(API, 2, "your label", labels=["me:awaiting-user"])
        self.gh.issue(API, 3, "the cos label", labels=["me:awaiting-cos"])
        self.gh.issue(API, 4, "both labels", labels=["me:awaiting-cos", "me:awaiting-user"])
        self.gh.issue(API, 5, "another label", labels=["bug"])
        steps["1 issue labels"] = tiers(self.fresh())
        self.say("api-orch", "question", "a report to a boss that has no boss")
        self.add_worker("helper", "api-orch", API)
        self.say("helper", "question", "a report to a boss that is a worker itself")
        self.say("web-orch", "blocked", "a blocked report", 40)
        steps["2 reports"] = tiers(self.fresh())
        ask = self.ask_permission("web-coder")
        steps["3 request pending 0 s"] = tiers(self.fresh())
        self.world.tick(299)
        steps["4 request pending 299 s"] = tiers(self.fresh())
        self.world.tick(1)
        steps["5 request pending 300 s (the grace edge)"] = tiers(self.fresh())
        self.ask_question("coder")
        steps["6 a question, pending 0 s"] = [t for t in tiers(self.fresh()) if t[1] == "question"]
        self.world.tick(300)
        steps["7 the question, pending 300 s"] = [t for t in tiers(self.fresh()) if t[1] == "question"]
        self.ask_permission("api-coder")
        found = self.fresh()
        (fresh_request,) = [d for d in found["decisions"] if d["agent"] == "api-coder" and d["kind"] == "permission"]
        steps["8 a new request, before escalation"] = [(fresh_request["id"], fresh_request["tier"])]
        steps["9 the escalation"] = self.step("cos", "decisions", "escalate", fresh_request["id"], "--reason", "needs the owner")
        steps["10 the new request after it"] = [(d["id"], d["tier"]) for d in self.fresh()["decisions"]
                                                 if d["id"] == fresh_request["id"]]
        self.world.tick(86400)
        steps["11 a day on: nothing is hidden from you for good"] = sorted({d["tier"] for d in self.fresh()["decisions"]
                                                                            if d["kind"] in ("permission", "question")})
        baseline_golden(self, "tiers", steps)

    def test_the_grace_period_is_configurable_and_zero_is_at_once(self):
        steps = {}
        self.set_config(decisions_cos_grace_seconds=0)
        self.ask_permission("web-coder")
        steps["grace 0"] = [(d["kind"], d["tier"]) for d in self.fresh()["decisions"]]
        self.set_config(decisions_cos_grace_seconds=10)
        self.world.v2.answer_permissions(self.world.sessions["web-coder"])
        self.world.herdr.panes[self.world.panes["web-coder"]]["status"] = None
        self.ask_permission("api-coder")
        steps["grace 10, at 0 s"] = [(d["kind"], d["tier"]) for d in self.fresh()["decisions"]]
        self.world.tick(10)
        steps["grace 10, at 10 s"] = [(d["kind"], d["tier"]) for d in self.fresh()["decisions"]]
        baseline_golden(self, "tiers-grace", steps)

    def test_an_answered_request_is_no_longer_a_decision(self):
        self.ask_permission("web-coder")
        self.assertEqual(len(self.fresh()["decisions"]), 1)
        self.world.herdr.panes[self.world.panes["web-coder"]]["status"] = None
        self.world.v2.answer_permissions(self.world.sessions["web-coder"])
        self.assertEqual(self.fresh()["decisions"], [])

    def test_a_report_about_a_cos_issue_follows_the_issue_when_it_is_escalated(self):
        steps = {}
        self.gh.issue(API, 12, "The labelled issue", labels=["me:awaiting-cos"])
        self.say("api-orch", "question", "Which way for 12?", 12)
        steps["cos label"] = self.fresh()["decisions"]
        steps["escalate"] = self.step("cos", "decisions", "escalate", "api#12")
        steps["after the escalation"] = self.fresh()["decisions"]
        baseline_golden(self, "tiers-follow-the-issue", steps)


class TestDecisionBaselineHeadlines(BaselineWorld):
    LONG = ("https://github.com/acme/store-api/issues/9109 " + "needs a decision on the schema " * 8).strip()

    def test_headline_cutting(self):
        cases = [("issue", "Pick the database for https://github.com/acme/web/issues/9", None),
                 ("issue", "two short words", None), ("issue", "x" * 200, None),
                 ("issue", "word " * 60, None),
                 ("report", "Which database should it use?", "Storage choice"),
                 ("report", "Which database should it use?", None),
                 ("report", self.LONG, None), ("report", "gist " * 40, "title " * 30),
                 ("report", "short gist", "title " * 30), ("report", "gist " * 40, "Storage choice"),
                 ("report", "see https://github.com/acme/web/pull/7, then https://docs.example.org/a/b?c=1 ok", "T"),
                 ("permission", "permission: shell " + "x" * 200, None), ("question", "Which database?", "ignored"),
                 ("report", "a" * 70, "b" * 5), ("report", "tiny", "b" * 33)]
        out = [{"kind": k, "title": t, "issue_title": i, "headline": baseline_headline(k, t, i)} for k, t, i in cases]
        baseline_golden(self, "headlines", out)

    def test_headlines_in_the_derived_list(self):
        self.gh.issue(API, 40, "An issue with a long title about https://github.com/acme/web/issues/9 " + "and more " * 30,
                      labels=["me:awaiting-cos"])
        self.say("api-orch", "question", self.LONG)
        self.say("web-orch", "blocked", "blocked on https://github.com/acme/api/pull/77 " + "waiting " * 25)
        self.ask_permission("api-coder")
        found = self.fresh()
        baseline_golden(self, "headlines-derived", [{"kind": d["kind"], "title": d["title"], "headline": d["headline"]}
                                                    for d in found["decisions"]])


class TestDecisionBaselineFolding(BaselineWorld):
    def test_a_report_folds_into_its_issue_and_an_untagged_one_by_text(self):
        self.add_worker("loner", "api-orch", API)
        self.add_worker("loner2", "api-orch", API)
        self.add_worker("other-repo", "api-orch", "acme/other")
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos"])
        self.gh.issue(API, 3, "Second api issue", labels=["me:awaiting-cos"])
        self.gh.issue(WEB, 2, "Same number, other repo", labels=["me:awaiting-user"])
        self.say("api-orch", "question", "tagged on the issue: which engine?", 2)                      # folded into api#2
        self.say("api-coder", "question", "a second reporter on the same issue", 2)                    # folded; reported_by has both
        self.say("web-orch", "question", "tagged with the web repo's same number", 2)                  # folded into web#2 only
        self.say("loner", "question", "blocked on api#3 until you pick")                                # untagged, names one: folded
        self.say("loner2", "question", "see https://github.com/acme/api/issues/3 for the plan")        # a URL names it: folded
        self.say("other-repo", "question", "a third repo, the same number 2", 2)                       # not folded
        for name in ("loner3", "loner4", "loner5"):
            self.add_worker(name, "api-orch", API)
        self.say("loner3", "question", "which of api#2 or api#3?")                                      # names two: stays
        self.say("loner4", "question", "nothing named here, or api#99")                                 # names none: stays
        self.say("loner5", "question", "web#2 is another repo's issue")                                 # other repo: stays
        found = self.fresh()
        baseline_golden(self, "folding", {"derived": found,
                                          "folded_into": {d["id"]: d.get("reported_by") for d in found["decisions"]
                                                          if d["kind"] == "issue"}})

    def test_ids_are_the_ones_the_unfolded_list_would_assign(self):
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos"])
        alone = [d["id"] for d in self.fresh()["decisions"]]
        self.say("api-orch", "question", "tagged on the issue", 2)
        self.assertEqual([d["id"] for d in self.fresh()["decisions"]], alone)


class TestDecisionBaselineAnswered(BaselineWorld):
    """report_answered, case by case: each case has its own worker (reporting to api-orch, which reports to cos),
    so one derivation reads them all. A decision is `open` when the worker's report is still listed."""

    def cases(self):
        Q, W = "question", "withdrawn"
        return [
            ("no send", [("say", Q, "which one?", 11)]),
            ("a tagged send on the ask after the report", [("say", Q, "which one?", 11), ("send", "use a", 11)]),
            ("an untagged send after the report", [("say", Q, "which one?", 11), ("send", "use a", None)]),
            ("a send on another ask", [("say", Q, "which one?", 11), ("send", "use a", 99)]),
            ("a send before the report", [("send", "start on it", 11), ("tick", 2), ("say", Q, "which one?", 11)]),
            ("a send from someone other than the boss",
             [("say", Q, "which one?", 11), ("send_from", "cos", "use a", 11)]),
            ("a boss send queued in the inbox (a person is engaged)",
             [("say", Q, "which one?", 11), ("engage",), ("send", "use a", 11)]),
            ("a boss send queued in the inbox, on another ask",
             [("say", Q, "which one?", 11), ("engage",), ("send", "use a", 99)]),
            ("a boss send queued in the inbox, untagged",
             [("say", Q, "which one?", 11), ("engage",), ("send", "use a", None)]),
            ("a newer question on the same ask replaces it",
             [("say", Q, "which one?", 11), ("say", Q, "and which region?", 11)]),
            ("a newer question on another ask leaves both",
             [("say", Q, "which one?", 11), ("say", Q, "and which region?", 12)]),
            ("a newer done on the ask", [("say", Q, "which one?", 11), ("say", "done", "found it", 11)]),
            ("a newer failed on the ask", [("say", Q, "which one?", 11), ("say", "failed", "gave up", 11)]),
            ("a newer withdrawn on the ask", [("say", Q, "which one?", 11), ("say", W, "superseded", 11)]),
            ("a newer working on the ask", [("say", Q, "which one?", 11), ("say", "working", "still going", 11)]),
            ("a newer paused on the ask", [("say", Q, "which one?", 11), ("say", "paused", "waiting", 11)]),
            ("a newer blocked on the ask: both are listed",
             [("say", Q, "which one?", 11), ("say", "blocked", "waiting on the key", 11)]),
            ("a blocked report with nothing newer", [("say", "blocked", "waiting on the key", 11)]),
            ("a done on another ask", [("say", Q, "which one?", 11), ("say", "done", "the other one", 99)]),
            ("a withdrawn on another ask", [("say", Q, "which one?", 11), ("say", W, "superseded", 99)]),
            ("withdrawn --all clears every open question of the worker, on any ask",
             [("say", Q, "which one?", 11), ("say", "blocked", "stuck", 12), ("say", Q, "untagged one"),
              ("withdraw_all", "all superseded")]),
            ("a question after a withdrawal is listed",
             [("say", Q, "which one?", 11), ("say", W, "superseded", 11), ("say", Q, "and which region?", 11)]),
            ("untagged question, nothing else", [("say", Q, "first thing?")]),
            ("two untagged questions both stay", [("say", Q, "first thing?"), ("say", Q, "second thing?")]),
            ("an untagged question cleared by an untagged done",
             [("say", Q, "first thing?"), ("say", "done", "finished")]),
            ("an untagged question cleared by an untagged failed",
             [("say", Q, "first thing?"), ("say", "failed", "gave up")]),
            ("an untagged question cleared by an untagged withdrawn",
             [("say", Q, "first thing?"), ("say", W, "superseded")]),
            ("an untagged question is not cleared by an untagged working",
             [("say", Q, "first thing?"), ("say", "working", "going")]),
            ("an untagged question is not cleared by a tagged done",
             [("say", Q, "first thing?"), ("say", "done", "another", 5)]),
            ("an untagged question and an untagged blocked: both stay",
             [("say", Q, "first thing?"), ("say", "blocked", "stuck")]),
            ("a withdrawal is a rider: it hides the question before any message carries it",
             [("say", Q, "which one?", 11), ("say", W, "superseded", 11)]),
        ]

    def run_case(self, label, steps):
        for step in steps:
            kind = step[0]
            if kind == "say":
                self.say(label, step[1], step[2], step[3] if len(step) > 3 else None)
            elif kind == "send":
                self.send("api-orch", label, step[1], step[2])
            elif kind == "send_from":
                self.send(step[1], label, step[2], step[3])
            elif kind == "engage":
                self.world.you(label)
            elif kind == "withdraw_all":
                self.say(label, "withdrawn", step[1], everything=True)
            elif kind == "tick":
                self.world.tick(step[1])
            elif kind == "pass":
                self.world.engine.run_pass()

    def test_report_answered_case_by_case(self):
        names = []
        for number, (what, steps) in enumerate(self.cases(), 1):
            label = "w%02d" % number
            self.add_worker(label)
            names.append((label, what))
            self.run_case(label, steps)
        found = self.fresh()
        out = []
        for label, what in names:
            mine = [{"title": d["title"], "ask": d["ask"], "tier": d["tier"], "considered": d.get("considered")}
                    for d in found["decisions"] if d["agent"] == label]
            out.append({"case": "%s: %s" % (label, what), "open": mine})
        baseline_golden(self, "report-answered", {"cases": out, "errors": found["errors"]})

    def test_a_withdrawal_older_than_the_rider_age_still_hides_its_question(self):
        self.add_worker("w")
        self.add_worker("w2")
        self.run_case("w", [("say", "question", "which one?", 11)])
        self.run_case("w2", [("say", "question", "and this one?", 12), ("say", "working", "going", 12)])
        self.run_case("w", [("say", "withdrawn", "superseded", 11)])  # both are riders now: no message has carried them
        out = {"before": self.titles()}
        self.world.tick(sb.validate_config({})["rider_max_age_seconds"] * 2)
        self.world.engine.run_pass()  # the daemon's pass prunes the old progress riders, never a withdrawal
        out["two rider ages later"] = self.titles()
        out["the riders left"] = [r["summary"] for r in self.world.new_engine("cli").pending("api-orch")["riders"]]
        baseline_golden(self, "report-withdrawn-rider-age", out)

    def test_a_worker_that_no_longer_runs_has_nobody_waiting(self):
        self.add_worker("gone")
        self.say("gone", "question", "anyone there?", 11)
        self.assertEqual(len(self.fresh()["decisions"]), 1)
        self.world.herdr.panes.pop(self.world.panes["gone"])
        baseline_golden(self, "report-worker-gone", self.fresh())

    def test_one_workers_unreadable_inbox_is_an_error_entry_and_spares_the_others(self):
        self.add_worker("good")
        self.add_worker("bad")
        self.say("good", "question", "is it fine?", 4)
        self.say("bad", "question", "which one?", 2)
        self.send("api-orch", "good", "yes", 4)
        out = {}
        for failure in ("RuntimeError", "V2Error"):
            with baseline_unreadable_inbox(self.world.sessions["bad"], failure):
                out[failure] = self.fresh()
        baseline_golden(self, "report-unreadable-inbox", out)


class TestCosAnswersOnlyItsOwnTier(BaselineWorld):
    """#105: the native permissions let the Chief of Staff run answer, resolve, escalate and supersede; the CLI is what keeps it to the
    decisions of its own (cos) tier and never the owner's (human) tier. One test per subcommand, each on both tiers."""

    def ident(self, text):
        found = [d["id"] for d in self.fresh()["decisions"] if text in d["title"]]
        self.assertEqual(len(found), 1, "%r in %r" % (text, found))
        return found[0]

    def test_resolve_cos_tier_yes_human_tier_no(self):
        self.gh.issue(API, 2, "mine", labels=["me:awaiting-cos"])
        self.gh.issue(API, 3, "theirs", labels=["me:awaiting-user"])
        self.assertEqual(self.cmd("cos", "decisions", "resolve", "api#2")["code"], 0)
        refused = self.cmd("cos", "decisions", "resolve", "api#3")
        self.assertEqual(refused["code"], 2)
        self.assertIn("owner's", refused["err"])
        self.assertEqual(self.cmd("you", "decisions", "resolve", "api#3")["code"], 0)

    def test_supersede_cos_tier_yes_human_tier_no(self):
        self.gh.issue(API, 2, "mine", labels=["me:awaiting-cos"])
        self.gh.issue(API, 3, "theirs", labels=["me:awaiting-user"])
        self.gh.issue(API, 50, "the superseding issue")
        done = self.cmd("cos", "decisions", "supersede", "api#2", "api#3", "--by", "acme/api#50")
        self.assertEqual(done["code"], 1)
        self.assertIn("api#2: done", done["out"])
        self.assertIn("api#3: refused: api#3 is on the human tier", done["out"])

    def test_answer_a_cos_tier_prompt_yes_an_escalated_one_no(self):
        self.ask_permission("api-coder")
        ident = self.ident("shell")
        self.assertEqual(self.cmd("cos", "decisions", "escalate", ident)["code"], 0)
        refused = self.cmd("cos", "decisions", "answer", ident, "allow")
        self.assertEqual(refused["code"], 2)
        self.assertIn("human tier", refused["err"])
        self.assertEqual(self.cmd("you", "decisions", "answer", ident, "allow")["code"], 0)

    def test_answer_a_cos_tier_prompt(self):
        self.ask_permission("api-coder")
        self.assertEqual(self.cmd("cos", "decisions", "answer", self.ident("shell"), "allow")["code"], 0)

    def test_escalate_is_open_to_cos_and_a_human_tier_one_is_a_no_op(self):
        self.gh.issue(API, 2, "mine", labels=["me:awaiting-cos"])
        self.assertEqual(self.cmd("cos", "decisions", "escalate", "api#2")["code"], 0)
        again = self.cmd("cos", "decisions", "escalate", "api#2")
        self.assertEqual(again["code"], 0)
        self.assertIn("already yours", again["out"])


class TestEscalateANotice(BaselineWorld):
    """#487: `decisions escalate` on a PR notice never says "already yours": it says it is information, reads the pull request now, and escalates a hold
    the decisions file has not seen yet."""

    def setUp(self):
        super().setUp()
        self.hold = {"name": sb.label_names(self.world.config)["merge-captain"]}
        self.prs[7] = pr_view_json(labels=[])
        got = self.cmd("api-coder", "notice", "pr", "acme/api#7", "look")
        self.assertEqual(got["code"], 0, got)
        self.who("cos")
        _, decisions, _ = sb.fresh_engine_decisions(self.route, self.world.clock.now)   # the notice is listed
        (found,) = [d for d in decisions if d.get("number") == 7]
        self.assertEqual(found["kind"], "notice", found)
        self.pid, self.notice = found["id"], found

    def marks(self):
        return sorted(sb.read_escalated(self.world.state))

    def test_s1_a_notice_of_a_pull_request_without_a_hold_is_refused_as_information(self):
        got = self.cmd("cos", "decisions", "escalate", self.pid)
        self.assertEqual(got["code"], 2, got)
        self.assertEqual(got["err"].count("notice"), 1, got["err"])
        self.assertIn("nothing was escalated", got["err"])
        self.assertNotIn("already yours", got["out"] + got["err"])
        self.assertEqual((self.marks(), self.writes()), ([], []))

    def test_s2_a_hold_the_file_has_not_seen_is_escalated_for_the_current_head(self):
        self.prs[7] = pr_view_json(labels=[self.hold], headRefOid=HEAD_A, body="")
        got = self.cmd("cos", "decisions", "escalate", self.pid, "--reason", "the owner decides")
        self.assertEqual(got["code"], 0, got)
        self.assertEqual(self.marks(), ["captain:acme/api#7@%s" % HEAD_A])
        self.assertIn("escalated", got["out"])
        self.assertTrue(self.audit_events("decisions.escalate"), "the escalation is audited")

    def test_s3_a_pull_request_that_cannot_be_read_changes_nothing_and_says_so(self):
        self.prs[7] = None
        got = self.cmd("cos", "decisions", "escalate", self.pid)
        self.assertEqual(got["code"], 1, got)
        self.assertIn("could not be read", got["err"])
        self.assertNotIn("already yours", got["out"] + got["err"])
        self.assertEqual((self.marks(), self.writes()), ([], []))

    def test_s4_what_is_already_the_owners_still_says_so_and_changes_nothing(self):
        self.gh.issue(API, 2, "Yours already", labels=["me:awaiting-user"])
        self.prs[7] = pr_view_json(labels=[self.hold], headRefOid=HEAD_A, body="")
        self.assertEqual(self.cmd("cos", "decisions", "escalate", self.pid)["code"], 0)
        marks, writes = self.marks(), self.writes()
        self.world.tick(sb.PR_FACTS_TTL + 1)
        for ident in ("api#2", self.pid):
            got = self.cmd("cos", "decisions", "escalate", ident)
            self.assertEqual(got["code"], 0, (ident, got))
            self.assertIn("already yours", got["out"], ident)
        self.assertEqual((self.marks(), self.writes()), (marks, writes))

    def test_a_merged_pull_request_and_an_order_notice_are_refused_too(self):
        self.prs[7] = pr_view_json(state="MERGED", labels=[self.hold], headRefOid=HEAD_A)   # (the command's own derivation no longer lists it: the entry is the one it listed before)
        self.world.engine.gh_runner = self.route
        with self.assertRaises(sb.DecisionError) as merged:
            sb.escalate_decision(self.world.engine, self.route, self.notice, None, "cos")
        self.assertIn("nothing to escalate", str(merged.exception))
        order = {"id": "order:1", "kind": "notice", "tier": "human", "repo": "acme/api", "number": 1}
        with self.assertRaises(sb.DecisionError) as caught:
            sb.escalate_decision(self.world.engine, None, order, None, "cos")
        self.assertIn("information only", str(caught.exception))


class TestEscalateALabelsOnlyHeldPullRequest(BaselineWorld):
    """#712: a pull request held on its hold labels alone is listed by the daemon's file but not derived by the command line. The file only says "this pull
    request was listed": the pull request is read NOW. Synthetic names; the state directory is the test's own."""

    PID = "pr:api#7"

    def setUp(self):
        super().setUp()
        self.hold = {"name": sb.label_names(self.world.config)["merge-captain"]}
        self.prs[7] = pr_view_json(labels=[self.hold], headRefOid=HEAD_A, body="")
        self.reads = []
        self.who("cos")

    def route(self, argv, **kwargs):
        if argv[0] == FAKE_GH and argv[1:3] == ["pr", "view"]:
            self.reads.append(argv[3])
        return super().route(argv, **kwargs)

    def row(self, tier="cos", ident=None, kind="captain"):
        return {"id": ident or self.PID, "kind": kind, "tier": tier, "title": "held", "repo": "acme/api", "number": 7, "head": HEAD_A}

    def file(self, *rows, age=0):
        path = self.world.state / sb.DECISIONS_FILE
        path.write_text(json.dumps({"decisions": list(rows), "errors": [], "written_at": sb.iso(time.time()), "generation": 1, "daemon_pid": 1}))
        stamp = self.world.clock.now() - age   # the fake clock the command runs on
        os.utime(path, (stamp, stamp))

    def marks(self):
        return sorted(sb.read_escalated(self.world.state))

    def test_s1_a_row_only_the_file_has_is_escalated_after_a_read_of_the_pull_request_now(self):
        self.file(self.row())
        self.assertEqual([d for d in self.fresh()["decisions"] if d.get("number") == 7], [], "the command line's own derivation misses it")
        for ident in (self.PID, "pr:acme/api#7"):
            self.reads.clear()
            got = self.cmd("cos", "decisions", "escalate", ident, "--reason", "the owner decides")
            self.assertEqual(got["code"], 0, got)
            self.assertIn("escalated", got["out"])
            self.assertEqual(self.marks(), ["captain:acme/api#7@%s" % HEAD_A])
            self.assertEqual(self.reads, ["7"], "exactly one read of the pull request")
        self.assertTrue(self.audit_events("decisions.escalate"))

    def test_s2_a_pull_request_that_no_longer_holds_says_so_and_changes_nothing(self):
        self.file(self.row())
        for what, view, said in (("merged", pr_view_json(state="MERGED", labels=[self.hold], headRefOid=HEAD_A), "nothing to escalate"),
                                 ("closed", pr_view_json(state="CLOSED", labels=[self.hold], headRefOid=HEAD_A), "nothing to escalate"),
                                 ("unlabelled", pr_view_json(headRefOid=HEAD_A, body="", labels=[]), "information only")):
            with self.subTest(what):
                self.prs[7] = view
                got = self.cmd("cos", "decisions", "escalate", self.PID)
                self.assertEqual(got["code"], 2, got)
                self.assertIn(said, got["err"])
                self.assertEqual((self.marks(), self.writes(), self.audit_events("decisions.escalate")), ([], [], []))

    def test_s3_an_id_in_neither_says_no_decision_is_waiting_and_reads_nothing(self):
        self.file(self.row())
        for argv in (("escalate", "pr:api#9"), ("resolve", "pr:api#9"), ("answer", "pr:api#9", "yes"), ("supersede", "pr:api#9", "--by", "acme/api#9")):
            with self.subTest(argv[0]):
                got = self.cmd("cos", "decisions", *argv)
                text = got["out"] + got["err"]
                self.assertIn("no decision pr:api#9 is waiting%s" % sb.decision_miss_hint(self.fresh()["decisions"], "pr:api#9"), text)   # the message and hint of today
        self.assertEqual((self.reads, self.marks()), ([], []))

    def test_s4_resolve_answer_and_supersede_refuse_with_the_reason_the_captain_row_gives(self):
        self.gh.issue(API, 8, "The superseding issue")
        self.file(self.row())
        before = self.labels()
        for argv in (("resolve", self.PID), ("answer", self.PID, "yes")):
            got = self.cmd("cos", "decisions", *argv)
            self.assertEqual(got["code"], 2, got)
            self.assertIn("is a merge-captain PR: merge or close the PR", got["err"])
        got = self.cmd("cos", "decisions", "supersede", self.PID, "--by", "acme/api#8")
        self.assertIn("pr:api#7: refused: pr:api#7 is a merge-captain PR: merge or close the PR", got["out"])
        self.assertEqual((self.marks(), self.writes(), self.labels(), self.reads), ([], [], before, []))

    def test_s5_no_file_an_unreadable_file_and_a_stale_file_are_a_miss(self):
        path = self.world.state / sb.DECISIONS_FILE
        path.unlink(missing_ok=True)
        cases = [("missing", lambda: None),
                 ("unreadable", lambda: path.write_text("{not json")),
                 ("stale", lambda: self.file(self.row(), age=sb.DECISIONS_STALE_SECONDS * 3))]
        for what, make in cases:
            with self.subTest(what):
                make()
                got = self.cmd("cos", "decisions", "escalate", self.PID)
                self.assertIn("no decision pr:api#7 is waiting", got["err"])
                self.assertEqual((self.reads, self.marks()), ([], []))

    def test_s7_the_role_rule_the_tier_rule_and_the_audit_are_the_same_on_this_path(self):
        self.file(self.row(), self.row("human", "pr:api#8"))
        got = self.cmd("api-coder", "decisions", "escalate", self.PID)
        self.assertEqual(got["code"], 2, got)
        self.assertIn("only the Chief of Staff, or you in a plain shell, may escalate", got["err"])
        self.assertEqual(len(self.audit_events("decisions.refused")), 1)
        got = self.cmd("cos", "decisions", "resolve", "pr:api#8")
        self.assertIn("is on the human tier", got["err"])
        self.assertEqual(len(self.audit_events("decisions.refused")), 2)
        self.assertEqual((self.reads, self.marks()), ([], []))

    def test_a_row_the_file_lists_as_already_the_owners_says_so_and_changes_nothing(self):
        self.file(self.row("human"))
        got = self.cmd("cos", "decisions", "escalate", self.PID)
        self.assertEqual(got["code"], 0, got)
        self.assertIn("already yours", got["out"])
        self.assertEqual((self.reads, self.marks(), self.writes(), self.audit_events("decisions.escalate")), ([], [], [], []))

    def test_only_a_captain_or_notice_row_of_the_file_is_taken_for_a_pr_id(self):
        self.file(self.row(kind="issue"))
        got = self.cmd("cos", "decisions", "escalate", self.PID)
        self.assertIn("no decision pr:api#7 is waiting", got["err"])
        self.assertEqual((self.reads, self.marks()), ([], []))

    def test_u2_an_id_the_fresh_derivation_finds_never_reads_the_file(self):
        self.prs[7] = pr_view_json(labels=[])
        self.assertEqual(self.cmd("api-coder", "notice", "pr", "acme/api#7", "look")["code"], 0)
        _, decisions, _ = sb.fresh_engine_decisions(self.route, self.world.clock.now)
        (found,) = [d for d in decisions if d.get("number") == 7]
        self.assertEqual(found["kind"], "notice", "the fresh derivation lists the notice")
        self.prs[7] = pr_view_json(labels=[self.hold], headRefOid=HEAD_A, body="")
        self.who("cos")
        with mock.patch.object(sb, "persisted_pr_decision", side_effect=AssertionError("the file was consulted")):
            got = self.cmd("cos", "decisions", "escalate", found["id"])
        self.assertEqual(got["code"], 0, got)


class TestDecisionBaselineWrites(BaselineWorld):
    """escalate, resolve, answer, supersede and batch: what each prints and what it does to the fake gh and fake v2."""

    def ident(self, text):
        found = [d["id"] for d in self.fresh()["decisions"] if text in d["title"]]
        self.assertEqual(len(found), 1, "%r in %r" % (text, found))
        return found[0]

    def test_escalate_and_resolve(self):
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos", "bug"])
        self.gh.issue(WEB, 2, "Other repo", labels=["me:awaiting-cos"])
        self.gh.issue(WEB, 3, "Yours already", labels=["me:awaiting-user"])
        self.gh.issue(API, 4, "To resolve with a note", labels=["me:awaiting-cos", "keep"])
        self.gh.issue(API, 5, "To resolve silently", labels=["me:awaiting-user"])
        self.say("api-orch", "question", "a report that names no issue")
        self.say("web-orch", "question", "a report on an issue with no label", 60)
        self.ask_permission("api-coder")
        self.prs[7] = pr_view_json()
        self.cmd("api-coder", "notice", "pr", "acme/api#7", "look")
        steps = []
        steps.append(self.step("cos", "decisions", "escalate", self.ident("Which database?"), "--reason", "the owner must pick: it costs money"))
        steps.append(self.step("cos", "decisions", "escalate", "api#2"))
        steps.append(self.step("cos", "decisions", "escalate", "web#3"))
        steps.append(self.step("cos", "decisions", "escalate", "nope-123"))
        steps.append(self.step("cos", "decisions", "escalate", self.ident("a report that names no issue")))
        steps.append(self.step("cos", "decisions", "escalate", self.ident("a report on an issue with no label"), "--reason", "your call"))
        steps.append(self.step("cos", "decisions", "escalate", self.ident("shell"), "--reason", "needs the owner"))
        steps.append(self.step("cos", "decisions", "escalate", "pr:api#7"))
        steps.append(self.step("cos", "decisions", "resolve", "api#4", "--note", "settled by the standing order"))
        steps.append(self.step("cos", "decisions", "resolve", "web#3"))
        steps.append(self.step("you", "decisions", "resolve", "api#5"))
        steps.append(self.step("cos", "decisions", "resolve", self.ident("a report that names no issue")))
        steps.append(self.step("cos", "decisions", "resolve", self.ident("shell")))
        steps.append(self.step("cos", "decisions", "resolve", "pr:api#7"))
        steps.append(self.step("api-orch", "decisions", "escalate", "web#2"))
        steps.append(self.step("api-coder", "decisions", "resolve", "web#2"))
        steps.append({"derived_after": self.fresh()})
        baseline_golden(self, "write-escalate-resolve", steps)

    def test_answer(self):
        sid = self.world.sessions["api-coder"]
        self.world.v2.start_turn(sid, "fleet task", fleet=True, lasts=86400)
        self.world.herdr.panes[self.world.panes["api-coder"]]["status"] = "blocked"
        self.world.v2.ask_permission(sid, timed=True)
        self.world.v2.ask_permission(sid, timed=True)
        field = lambda kind: [{"key": "k", "title": "t", "type": kind}]
        for title, fields in (("text question", field("string")), ("yes or no question", field("boolean")),
                              ("integer question", field("integer")), ("number question", field("number")),
                              ("choice question", field("select")),
                              ("two field question", field("string") + [{"key": "j", "title": "u", "type": "string"}])):
            self.world.v2.ask_form(sid, fields=fields, title=title)
        self.gh.issue(API, 2, "An issue", labels=["me:awaiting-cos"])
        self.say("web-orch", "question", "a report")
        perms = [d["id"] for d in self.fresh()["decisions"] if d["kind"] == "permission"]
        form = lambda title: self.ident(title)
        steps = []
        steps.append(self.step("cos", "decisions", "answer", perms[0], "allow", "--note", "per the standing order"))
        steps.append(self.step("cos", "decisions", "answer", perms[1], "deny"))
        steps.append(self.step("cos", "decisions", "answer", perms[1], "deny"))
        steps.append(self.step("cos", "decisions", "answer", form("text question"), "use postgres"))
        steps.append(self.step("cos", "decisions", "answer", form("yes or no question"), "yes"))
        steps.append(self.step("cos", "decisions", "answer", form("integer question"), "7"))
        steps.append(self.step("cos", "decisions", "answer", form("number question"), "2.5"))
        steps.append(self.step("cos", "decisions", "answer", form("choice question"), "a"))
        steps.append(self.step("cos", "decisions", "answer", form("two field question"), "a"))
        steps.append(self.step("cos", "decisions", "answer", "api#2", "allow"))
        steps.append(self.step("cos", "decisions", "answer", self.ident("a report"), "allow"))
        steps.append(self.step("cos", "decisions", "answer", "nope-123", "allow"))
        steps.append(self.step("api-orch", "decisions", "answer", "api#2", "allow"))
        steps.append({"derived_after": self.fresh()})
        baseline_golden(self, "write-answer", steps)

    def test_answer_refusals_for_a_permission_and_a_form(self):
        sid = self.world.sessions["api-coder"]
        self.world.v2.start_turn(sid, "fleet task", fleet=True, lasts=86400)
        self.world.herdr.panes[self.world.panes["api-coder"]]["status"] = "blocked"
        self.world.v2.ask_permission(sid, timed=True)
        self.world.v2.ask_form(sid, fields=[{"key": "k", "title": "t", "type": "boolean"}], title="yes or no")
        self.world.v2.ask_form(sid, fields=[{"key": "k", "title": "t", "type": "integer"}], title="a number")
        (perm,) = [d["id"] for d in self.fresh()["decisions"] if d["kind"] == "permission"]
        steps = [self.step("cos", "decisions", "answer", perm, "maybe"),
                 self.step("cos", "decisions", "answer", perm),
                 self.step("cos", "decisions", "answer", self.ident("yes or no"), "perhaps"),
                 self.step("cos", "decisions", "answer", self.ident("a number"), "many"),
                 self.step("cos", "decisions", "answer", self.ident("a number"), "--as-recommended")]
        baseline_golden(self, "write-answer-refusals", steps)

    def test_supersede_per_id_results(self):
        self.gh.issue(API, 2, "one api", labels=["me:awaiting-cos", "bug"])
        self.gh.issue(WEB, 2, "one web", labels=["me:awaiting-user"])
        self.gh.issue(API, 50, "the superseding issue")
        self.gh.issue(API, 5, "five", labels=["bug"])
        self.say("api-orch", "question", "merge or wait?", 5)
        self.say("web-orch", "question", "a report with no issue")
        self.ask_permission("api-coder")
        self.prs[7] = pr_view_json()
        self.cmd("api-coder", "notice", "pr", "acme/api#7", "look")
        steps = []
        steps.append(self.step("cos", "decisions", "supersede", "api#2", "web#2", "--by", "acme/api#50", "--note", "folded in"))
        steps.append(self.step("cos", "decisions", "supersede", self.ident("merge or wait?"), "--by", "https://github.com/acme/api/issues/50"))
        steps.append(self.step("cos", "decisions", "supersede", self.ident("a report with no issue"), "--by", "api#50"))
        steps.append(self.step("cos", "decisions", "supersede", self.ident("shell"), "--by", "api#50"))
        steps.append(self.step("cos", "decisions", "supersede", "pr:api#7", "--by", "api#50"))
        steps.append(self.step("cos", "decisions", "supersede", "nope-1", "nope-1", "--by", "api#50"))
        steps.append(self.step("cos", "decisions", "supersede", "anything", "--by", "50"))
        steps.append(self.step("cos", "decisions", "supersede", "anything", "--by", "nowhere#1"))
        steps.append(self.step("api-orch", "decisions", "supersede", "api#2", "--by", "api#50"))
        self.gh.issue(API, 2, "one api again", labels=["me:awaiting-cos"])
        self.gh.issue(WEB, 2, "one web again", labels=["me:awaiting-cos"])
        self.gh.fail_writes = {WEB}
        steps.append(self.step("cos", "decisions", "supersede", "api#2", "nope-2", "web#2", "--by", "api#50"))
        steps.append(self.step("you", "decisions", "supersede", "api#2", "--by", "api#50"))
        steps.append({"derived_after": self.fresh()})
        baseline_golden(self, "write-supersede", steps)

    def test_supersede_a_report_whose_note_cannot_be_delivered_stays_open(self):
        self.say("api-orch", "question", "merge or wait?", 5)
        with baseline_failing_send("held"):
            steps = [self.step("cos", "decisions", "supersede", self.ident("merge or wait?"), "--by", "api#50")]
        steps.append({"derived_after": self.fresh()})
        baseline_golden(self, "write-supersede-send-fails", steps)


class TestDecisionBaselineBatch(BaselineWorld):
    """`decisions batch`: raise, list, escalate and answer a batch."""

    def test_raise_and_refuse(self):
        steps = []
        steps.append(self.step("api-orch", "decisions", "batch", "--title", "Cleanup of stale issues",
                               *sum((["--row", r] for r in self.BATCH_ROWS), [])))
        steps.append({"issue_created": {"%s#%d" % k: {"title": i["title"], "labels": i["labels"], "body": i["body"]}
                                        for k, i in self.gh.issues.items()}})
        steps.append(self.step("web-orch", "decisions", "batch", "--title", "Web cleanup", "--row", "acme/web#7 | one | do it",
                               "--row", "web#8 | two | skip"))
        for who, rows in (("api-orch", ("acme/web#7 | outside | x",)), ("api-orch", ("https://github.com/acme/web/issues/7 | outside | x",)),
                          ("api-orch", ("acme/api#7 | | close it",)), ("api-orch", ("acme/api#7 | finding",)),
                          ("api-orch", ("the web one | finding | close",)), ("api-orch", ("acme/api#7 | ``` | close",)),
                          ("api-orch", ["acme/api#%d | f | r" % n for n in range(1, sb.BATCH_ROWS_MAX + 2)]),
                          ("api-orch", ()), ("cos", ("acme/api#7 | x | y",)), ("api-coder", ("acme/api#7 | x | y",))):
            argv = ["decisions", "batch", "--title", "T"] + sum((["--row", r] for r in rows), [])
            steps.append(self.step(who, *argv))
        steps.append(self.step("api-orch", "decisions", "batch", "--title", "", "--row", "acme/api#7 | x | y"))
        steps.append(self.step("api-orch", "decisions", "batch", "--title", "x" * 121, "--row", "acme/api#7 | x | y"))
        path = self.home / "rows.txt"
        path.write_text("acme/api#7 | one | do it\n\nacme/api#8 | two | skip\n")
        steps.append(self.step("api-orch", "decisions", "batch", "--title", "From a file", "--file", str(path)))
        with mock.patch.object(sb.sys, "stdin", io.StringIO("acme/api#9 | three | do it\n")):
            steps.append(self.step("api-orch", "decisions", "batch", "--title", "From stdin"))
        steps.append({"derived_after": self.fresh()})
        baseline_golden(self, "batch-raise", steps)

    def setup_answerable(self):
        self.gh.issue(API, 31, "stale cache key", labels=["bug"])
        self.gh.issue(API, 32, "dup of 31", labels=["bug", "me:awaiting-cos"])
        self.gh.issue(API, 33, "an api one", labels=["bug"])
        got = self.raise_batch()
        self.assertEqual(got["code"], 0, got["err"])
        return got["out"].strip()

    def test_the_entry_and_escalating_it(self):
        ident = self.setup_answerable()
        steps = [{"raised_as": ident}, {"derived": self.fresh()}]
        steps.append(self.step("cos", "decisions", "escalate", ident, "--reason", "the owner decides"))
        steps.append(self.step("cos", "decisions", "escalate", ident))
        steps.append({"the owner's view": self.fresh("you", "--tier", "human")})
        baseline_golden(self, "batch-entry-escalate", steps)

    def test_answer_as_recommended_and_per_row(self):
        ident = self.setup_answerable()
        steps = [{"raised_as": ident}]
        steps.append(self.step("cos", "decisions", "answer", ident, "--as-recommended"))
        steps.append(self.step("cos", "decisions", "answer", ident, "--as-recommended"))
        steps.append({"derived_after": self.fresh()})
        baseline_golden(self, "batch-answer-as-recommended", steps)

    def test_answer_with_row_changes(self):
        ident = self.setup_answerable()
        steps = [self.step("cos", "decisions", "answer", ident, "--row", "2=keep it open", "--row", "3=as recommended",
                           "--note", "per the order")]
        steps.append({"derived_after": self.fresh()})
        baseline_golden(self, "batch-answer-rows", steps)

    def test_bad_answers_write_nothing(self):
        ident = self.setup_answerable()
        steps = []
        for argv in (("--row", "4=x"), ("--row", "0=x"), ("--row", "1=a", "--row", "1=b"), ("--row", "x"), ("--row", "1="),
                     ("--as-recommended", "--row", "1=a"), (), ("allow",)):
            steps.append(self.step("cos", "decisions", "answer", ident, *argv))
        steps.append(self.step("api-orch", "decisions", "answer", ident, "--as-recommended"))
        self.gh.issue(API, 2, "plain", labels=["me:awaiting-cos"])
        steps.append(self.step("cos", "decisions", "answer", "api#2", "--as-recommended"))
        steps.append(self.step("cos", "decisions", "answer", "api#2", "allow"))
        steps.append(self.step("cos", "decisions", "answer", "api#2"))
        baseline_golden(self, "batch-answer-refusals", steps)

    def test_a_note_that_cannot_be_delivered_keeps_the_batch_with_the_cos_and_the_same_answer_works_once_after(self):
        ident = self.setup_answerable()
        steps = []
        with baseline_failing_send("held"):
            steps.append(self.step("cos", "decisions", "answer", ident, "--as-recommended"))
        with baseline_failing_send(None):
            steps.append(self.step("cos", "decisions", "answer", ident, "--as-recommended"))
        steps.append({"still listed": [d["id"] for d in self.fresh()["decisions"] if d["tier"] == "cos"]})
        steps.append(self.step("cos", "decisions", "answer", ident, "--as-recommended"))
        steps.append(self.step("cos", "decisions", "answer", ident, "--as-recommended"))
        baseline_golden(self, "batch-answer-note-fails", steps)

    def test_from_a_plain_shell_the_comment_is_unsigned_and_nobody_is_told(self):
        ident = self.setup_answerable()
        steps = [self.step("you", "decisions", "answer", ident, "--as-recommended")]
        baseline_golden(self, "batch-answer-from-a-shell", steps)


class TestDecisionBaselineViews(BaselineWorld):
    """The view per role, the text and JSON of the list, and the file the daemon keeps."""

    def build(self):
        self.full_house()
        self.world.tick(11 * 60)
        self.daemon_pass()

    def test_each_role_sees_its_own_view(self):
        self.build()
        out = {}
        for who in ("cos", "api-orch", "web-orch", "api-coder", "you"):
            self.who(who)
            code, text, err = self.main("decisions")
            self.assertEqual(code, 0, err)
            self.who(who)
            code, js, err = self.main("decisions", "--json")
            body = json.loads(js)
            out[who] = {"text": text, "ids": [d["id"] for d in body["decisions"]], "view": body["view"]}
        baseline_golden(self, "views-roles", out)

    def test_flags_override_and_each_leaves_the_other_part_at_the_callers_default(self):
        self.build()
        out = {}
        for who, flags in (("cos", ("--repo", WEB)), ("cos", ("--tier", "orchestrator")), ("cos", ("--tier", "human")),
                           ("api-orch", ("--tier", "cos")), ("api-orch", ("--repo", WEB)), ("you", ("--tier", "all")),
                           ("you", ("--tier", "cos", "--repo", API)), ("you", ("--repo", "api")), ("you", ("--tier", "all", "--repo", WEB))):
            out["%s %s" % (who, " ".join(flags))] = self.cmd(who, "decisions", *flags)
            out["%s %s" % (who, " ".join(flags))]["out"] = self.scrub(out["%s %s" % (who, " ".join(flags))]["out"])
        baseline_golden(self, "views-flags", out)

    def test_fresh_text_and_json_match_the_file(self):
        self.build()
        out = {"fresh text, cos": self.cmd("cos", "decisions", "--fresh"),
               "file text, cos": self.cmd("cos", "decisions"),
               "fresh text, you": self.cmd("you", "decisions", "--fresh"),
               "file text, you": self.cmd("you", "decisions")}
        fresh = json.loads(self.cmd("cos", "decisions", "--fresh", "--json", "--tier", "all")["out"])
        from_file = json.loads(self.cmd("cos", "decisions", "--json", "--tier", "all")["out"])
        self.assertEqual(fresh["decisions"], from_file["decisions"])
        self.assertEqual((fresh["stale"], from_file["stale"]), (False, False))
        baseline_golden(self, "views-fresh-and-file", out)

    def test_an_empty_list_a_stale_file_and_a_missing_one(self):
        out = {"missing": self.cmd("you", "decisions"), "missing, json": self.cmd("you", "decisions", "--json")}
        self.daemon_pass()
        out["empty, you"] = self.cmd("you", "decisions")
        out["empty, cos"] = self.cmd("cos", "decisions")
        self.world.tick(sb.DECISIONS_STALE_SECONDS + 1)
        out["stale"] = self.cmd("you", "decisions")
        out["stale, json"] = self.cmd("you", "decisions", "--json")
        self.world.clock.t -= 1
        out["two minutes is the edge"] = self.cmd("you", "decisions")
        (self.world.state / sb.DECISIONS_FILE).write_text("{not json")
        out["not json"] = self.cmd("you", "decisions")
        for value in out.values():
            for key in ("out", "err"):
                value[key] = self.scrub(value[key])
        for key in ("missing, json", "stale, json"):  # the json carries the temp path in its message
            out[key]["out"] = json.loads(out[key]["out"])
        baseline_golden(self, "views-empty-stale-missing", out)

    def test_columns_line_up_when_ids_differ_in_width(self):
        self.say("api-orch", "question", "first")
        self.ask_permission("api-coder")
        self.gh.issue(API, 2, "an issue", labels=["me:awaiting-cos"])
        self.daemon_pass()
        sb.write_escalated(self.world.state, {})  # a record exists (nothing escalated), so the list prints no missing-record note
        out = self.cmd("cos", "decisions")["out"]
        starts = {line.index("waiting") for line in out.splitlines()[1:]}
        self.assertEqual(len(starts), 1, out)
        baseline_golden(self, "views-columns", out)

    def test_errors_are_printed_under_the_list(self):
        self.say("api-orch", "question", "first")
        self.daemon_pass(hub=False)  # the daemon's own engine has no GitHub picture here: that is an error entry
        out = self.cmd("cos", "decisions")
        out["out"] = self.scrub(out["out"])
        baseline_golden(self, "views-errors", out)


class TestDecisionBaselineStatus(BaselineWorld):
    """The decisions line of `status`: the count that is yours, what else is open, over 1h, sources unread."""

    def line(self):
        got = self.cmd("you", "status")
        self.assertEqual(got["code"], 0, got["err"])
        found = [self.scrub(l) for l in got["out"].splitlines() if l.startswith("      decisions  ")]
        self.assertEqual(len(found), 1, got["out"])
        return found[0]

    def test_the_decisions_line(self):
        out = {"no file": self.line()}
        self.full_house()
        self.daemon_pass()
        out["the full house"] = self.line()
        self.world.engine.run_pass()
        self.world.tick(sb.DECISIONS_STALE_SECONDS + 10)
        out["a file the daemon stopped keeping"] = self.line()
        baseline_golden(self, "status-line", out)

    def test_sources_that_could_not_be_read_are_counted(self):
        self.say("api-orch", "question", "first")
        self.daemon_pass(hub=False)
        baseline_golden(self, "status-line-errors", {"line": self.line()})

    def test_the_cos_tier_over_an_hour_is_longer_than_an_hour_exactly(self):
        self.world.add_agent("x-orch", fleet={"role": "orchestrator", "reports_to": "cos", "repo": "acme/x"})
        first = self.world.clock.now()
        self.say("api-orch", "question", "first, at 0 s")
        self.world.tick(59)
        self.say("web-orch", "question", "second, 60 s later")
        self.world.tick(59)
        self.say("x-orch", "question", "third, 120 s later")
        out = {}
        for age in (3400, 3599, 3600, 3601, 3659, 3660, 3661, 3719, 3720, 3721, 3722):
            self.world.clock.t = first + age - 1
            self.daemon_pass(1, hub=False)
            out["the first is %d s old" % age] = self.line()
        baseline_golden(self, "status-over-an-hour", out)
        self.assertEqual(sb.count_over_an_hour([{"since": sb.iso(EPOCH)}], EPOCH + 3600), 0)
        self.assertEqual(sb.count_over_an_hour([{"since": sb.iso(EPOCH)}, {"since": "junk"}], EPOCH + 3601), 1)


class TestDecisionBaselineProjection(BaselineWorld):
    """decisions.json: its shape, its stability when nothing changed, and what a change does to it."""

    def test_the_file_and_its_life(self):
        steps = {}
        self.daemon_pass()
        steps["1 empty"] = self.file_body()
        self.full_house()
        self.daemon_pass()
        steps["2 the full house"] = self.file_body()
        path = self.world.state / sb.DECISIONS_FILE
        before = path.read_text()
        self.world.tick(30)
        self.daemon_pass(0)
        self.assertEqual(path.read_text(), before, "unchanged: not rewritten")
        self.assertEqual(path.stat().st_mtime, self.world.clock.now(), "unchanged: touched, so its age says the daemon is alive")
        self.say("api-coder", "question", "one more question", 6)
        self.daemon_pass()
        steps["3 a question changed: the generation moves"] = self.file_body()
        path.unlink()
        self.daemon_pass()
        steps["4 the file was deleted: written again, same list"] = self.file_body()
        path.write_text("{not json")
        self.daemon_pass()
        steps["5 the file was not json: replaced"] = self.file_body()
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(sorted(p.name for p in self.world.state.iterdir() if "decisions" in p.name), [sb.DECISIONS_FILE])
        baseline_golden(self, "projection", steps)

    def test_a_source_that_fails_is_an_error_entry_audited_once(self):
        self.say("api-orch", "question", "first")
        self.daemon_pass(hub=False)
        self.daemon_pass(hub=False)
        body = self.file_body()
        errors = [e for e in self.world.audit() if e["event"] == "decisions.error"]
        baseline_golden(self, "projection-errors", {"errors": body["errors"], "decisions": [d["title"] for d in body["decisions"]],
                                                    "audit": [(e["subject"], e["detail"]) for e in errors]})


class TestDecisionBaselineSourceErrors(BaselineWorld):
    """A source that fails is an error entry; the others are still listed; it is audited once per change."""

    def test_a_source_that_raises_is_an_error_entry_and_the_others_still_list(self):
        self.gh.issue(API, 2, "An issue", labels=["me:awaiting-cos"])
        self.say("api-orch", "question", "a report")
        self.ask_permission("api-coder")
        self.prs[7] = pr_view_json()
        self.cmd("api-coder", "notice", "pr", "acme/api#7", "look")
        out = {"none fails": self.derived()}
        for name in ("github", "v2", "reports", "notices"):
            with baseline_failing_source(name):
                out["%s raises" % name] = self.derived()
        baseline_golden(self, "source-raises", out)

    def test_it_is_in_the_file_and_audited_once(self):
        self.say("api-orch", "question", "a report")
        with baseline_failing_source("v2"):
            self.daemon_pass()
            self.daemon_pass()
        body = self.file_body()
        errors = [e for e in self.world.audit() if e["event"] == "decisions.error" and e["detail"]["error"].startswith("RuntimeError")]
        baseline_golden(self, "source-raises-file", {"errors": body["errors"], "titles": [d["title"] for d in body["decisions"]],
                                                    "audited": len(errors)})

    def test_a_pass_that_cannot_derive_still_finishes_and_says_so(self):
        with baseline_failing_derivation():
            report = self.world.engine.run_pass()
        baseline_golden(self, "source-pass-cannot-derive", [(e["step"], "boom" in str(e)) for e in report["errors"]])


class TestDecisionBaselineNotices(BaselineWorld):
    """Notices: kind `notice`, tier human, id pr:<repo>#N, information that is never counted."""

    def test_a_notice_its_facts_and_its_life(self):
        steps = {}
        self.prs[7] = pr_view_json()
        steps["record"] = self.step("api-coder", "notice", "pr", "acme/api#7", "ready", "for", "review")
        steps["resend"] = self.step("api-coder", "notice", "pr", "https://github.com/acme/api/pull/7/files", "again")
        steps["not a pr"] = self.step("api-coder", "notice", "pr", "https://github.com/acme/api/issues/7")
        self.say("api-orch", "question", "Which database?")
        self.daemon_pass()
        notice = [d for d in self.file_body()["decisions"] if d["kind"] == "notice"]
        steps["entry"] = notice
        steps["the cos list holds the question and not the notice"] = self.cmd("cos", "decisions", "--tier", "all")["out"]
        steps["the status line counts the question only"] = [l for l in self.cmd("you", "status")["out"].splitlines()
                                                           if l.startswith("      decisions")]
        self.prs[7] = None  # gh fails: the last facts are kept, marked stale
        self.world.tick(61)
        self.daemon_pass(0)
        steps["stale"] = [d for d in self.file_body()["decisions"] if d["kind"] == "notice"]
        self.prs[7] = pr_view_json(state="MERGED")
        self.world.tick(61)
        self.daemon_pass(0)
        steps["merged: dropped"] = [d for d in self.file_body()["decisions"] if d["kind"] == "notice"]
        steps["merged: its record is forgotten"] = json.loads((self.world.state / "pr-notices.json").read_text())
        steps["status line"] = [self.scrub(l) for l in self.cmd("you", "status")["out"].splitlines() if l.startswith("      decisions")]
        baseline_golden(self, "notices", steps)

    def test_a_stale_run_reads_stale_in_the_notice_facts(self):   # #1755; the control is test_a_notice_its_facts_and_its_life above (the default run_base is the tip: its golden reads "green")
        self.run_base = "s" * 40
        self.prs[7] = pr_view_json()
        self.step("api-coder", "notice", "pr", "acme/api#7", "ready", "for", "review")
        self.daemon_pass()
        (notice,) = [d for d in self.file_body()["decisions"] if d["kind"] == "notice"]
        self.assertEqual(json.dumps(notice).count("stale: 3 behind"), 1, "the panel notice facts read stale: 3 behind")
        self.assertNotIn('"ci": "green"', json.dumps(notice), "the panel notice facts do not read green")

    def test_a_malformed_notices_file_is_an_error_entry_and_the_rest_still_lists(self):
        self.say("api-orch", "question", "Which database?")
        (self.world.state / "pr-notices.json").write_text("{not json")
        found = self.fresh()
        found["errors"] = [dict(e, error=self.scrub(e["error"])) for e in found["errors"]]
        baseline_golden(self, "notices-malformed", found)

    def test_the_hold_window_and_two_repos_with_one_name(self):
        self.set_config(pr_notice_hold_minutes=30)
        self.prs[7] = pr_view_json()
        self.prs[8] = pr_view_json(title="Other", checks=[{"status": "COMPLETED", "conclusion": "FAILURE"}], review="CHANGES_REQUESTED")
        self.cmd("api-coder", "notice", "pr", "acme/api#7")
        self.cmd("web-coder", "notice", "pr", "acme/web#8", "needs", "a", "look")
        self.world.tick(5)
        out = {"entries": [d for d in self.fresh()["decisions"] if d["kind"] == "notice"]}
        baseline_golden(self, "notices-hold", out)


class TestDecisionBaselineSeams(BaselineWorld):
    """Added after step 2: behaviour the first cases did not pin and that now lives in the pure core. Each case was
    recorded against the code before the extraction (main 726caae) and passes unchanged on the extracted code."""

    def decided(self):
        found = self.derived()
        return {"decisions": found["decisions"], "errors": found["errors"]}

    def test_a_report_about_an_escalated_issue_is_not_a_second_decision(self):
        self.gh.issue(API, 2, "Escalated to you", labels=["me:awaiting-user"])
        self.gh.issue(API, 3, "Still with the cos", labels=["me:awaiting-cos"])
        self.gh.issue(API, 4, "Both labels", labels=["me:awaiting-cos", "me:awaiting-user"])
        self.say("api-orch", "question", "which engine, on the escalated issue?", 2)
        self.say("api-coder", "blocked", "waiting on the cos issue", 3)
        self.say("api-orch", "question", "and on the issue with both labels?", 4)
        found = self.decided()
        baseline_golden(self, "seams-report-on-escalated-issue",
                        {"derived": found, "tiers": sorted((d["id"], d["kind"], d["tier"]) for d in found["decisions"])})

    def test_the_hold_window_in_the_derived_notice_entry(self):
        self.set_config(pr_notice_hold_minutes=30)
        self.prs[7] = pr_view_json()
        self.prs[8] = pr_view_json(title="Other")
        self.cmd("api-coder", "notice", "pr", "acme/api#7")
        self.world.tick(5)
        self.cmd("web-coder", "notice", "pr", "acme/web#8", "needs", "a", "look")
        self.world.tick(5)
        found = self.decided()
        baseline_golden(self, "seams-notice-hold", [d for d in found["decisions"] if d["kind"] == "notice"])

    def test_a_reports_headline_uses_the_issue_title_the_daemon_already_holds(self):
        self.say("api-orch", "question", "which engine should the totals use?", 5)
        self.say("web-orch", "question", "which region for the cache?", 6)
        reader = types.SimpleNamespace(_cache={("issue", API, 5): (self.world.clock.now() + 600,
                                                                 types.SimpleNamespace(title="Totals storage choice"))})
        self.world.engine.intents = reader
        found = self.decided()
        baseline_golden(self, "seams-headline-known-issue-title",
                        [{"id": d["id"], "ask": d["ask"], "repo": d["repo"], "headline": d["headline"]}
                         for d in found["decisions"]])

    def test_an_issue_that_says_what_it_waits_for_is_ordered_in_the_derived_list_and_one_that_does_not_is_untouched(self):
        baseline_attach_hub(self.world.engine, self.route, self.world.clock.now)
        hub = self.world.engine.hub
        mine = "me:awaiting-user"
        issue = lambda n, body: {"number": n, "title": "issue %d" % n, "state": "open", "labels": [{"name": mine}], "updated_at": "2027-01-15T07:00:00Z", "body": body}
        hub.note_awaiting_issue(API, issue(30, "## Decision required\nPick one.\nWaits for: #31\n"))
        hub.note_awaiting_issue(API, issue(31, "## Decision required\nPick one.\n"))
        decisions, errors = baseline_derive(self.world.engine, self.world.clock.now)
        by = {d["ask"]: d for d in decisions if d["kind"] == "issue"}
        self.assertEqual(by[30]["waits_for"], ["acme/api#31"])
        self.assertNotIn("waits_for", by[31])
        self.assertEqual((by[31]["depth"], by[31]["mark"], by[30]["depth"], by[30]["blocked_by"]), (0, "next", 1, by[31]["id"]))
        hub.note_awaiting_issue(API, issue(30, "## Decision required\nPick one.\n"))   # the line is edited out
        hub.note_awaiting_issue(API, issue(31, "## Decision required\nPick one.\n"))
        decisions, errors = baseline_derive(self.world.engine, self.world.clock.now)
        self.assertFalse([d for d in decisions if "order" in d or "waits_for" in d], "no line anywhere: the list carries nothing new")

    def test_a_closed_issue_is_never_added_and_one_kept_leaves_only_when_forgotten_by_a_fresh_read(self):   # #570: it used to stay listed, marked closed
        baseline_attach_hub(self.world.engine, self.route, self.world.clock.now)
        hub = self.world.engine.hub
        mine, cos = "me:awaiting-user", "me:awaiting-cos"
        issue = lambda n, state, names: {"number": n, "title": "issue %d" % n, "state": state,
                                         "labels": [{"name": x} for x in names], "updated_at": "2027-01-15T07:00:00Z"}
        hub.note_awaiting_issue(API, issue(20, "closed", [mine]))              # closed, the person's label: never added
        hub.note_awaiting_issue(API, issue(21, "closed", [cos]))               # closed, the Chief of Staff's: never added
        hub.note_awaiting_issue(API, issue(22, "open", [mine]))                # open: as ever
        hub.note_awaiting_issue(API, issue(23, "closed", [mine, cos]))         # both: never added
        got = {r["number"]: (r["tier"], r["closed"]) for r in hub.awaiting_listing()[0]}
        self.assertEqual(got, {22: ("human", False)})
        hub.note_awaiting_issue(API, issue(22, "closed", [mine]))              # a closed PAYLOAD for a kept issue drops nothing
        self.assertEqual([r["number"] for r in hub.awaiting_listing()[0]], [22])
        hub.forget_awaiting(API, 22)                                           # a fresh read said closed
        self.assertEqual(hub.awaiting_listing()[0], [])

    def test_a_mixed_case_repo_is_one_key_for_events_reads_and_the_fresh_read_forget(self):   # #570: the closed ref is folded; the hub must fold the same way
        baseline_attach_hub(self.world.engine, self.route, self.world.clock.now)
        hub = self.world.engine.hub
        issue = {"number": 30, "title": "x", "state": "open", "labels": [{"name": "me:awaiting-user"}], "updated_at": "2027-01-15T07:00:00Z"}
        hub.note_awaiting_issue("Acme-Org/Widget-Service", issue)
        hub.note_awaiting_issue("acme-org/widget-service", issue)              # the lower-cased variant of the same repo: the same issue
        hub.note_awaiting_issue("ACME-ORG/WIDGET-SERVICE", issue)
        self.assertEqual(len(hub.awaiting_listing()[0]), 1, "three spellings, one issue")
        self.assertEqual(hub.awaiting_key("Acme-Org/Widget-Service", 30), hub.awaiting_key("ACME-ORG/widget-service", 30))
        hub.forget_awaiting("acme-org/widget-service", 30)                     # the closed ref carries the folded name
        self.assertEqual(hub.awaiting_listing()[0], [], "it leaves the list whatever case configured or sent")

    def test_a_closed_issue_never_shows_and_the_report_that_named_it_goes_with_it(self):   # #570: it used to show in the human tier marked closed
        entries = sb.decision_core.build_entries(
            [{"kind": "issue", "title": "Won't-do: drop the legacy path", "ask": 7, "agent": None, "since": 100.0, "seed": "issue:acme/api#7",
              "bare": True, "repo": "acme/api", "tier": "human", "closed": True},
             {"kind": "issue", "title": "Open question", "ask": 8, "agent": None, "since": 100.0, "seed": "issue:acme/api#8",
              "bare": True, "repo": "acme/api", "tier": "human"},
             {"kind": "report", "title": "worker: closed it as won't-do", "ask": 7, "agent": "orch", "since": 200.0,
              "seed": "report:1", "bare": False, "repo": "acme/api", "tier": "cos", "repo_known": True}],
            ["d1", "d2", "d3"], "acme/api", lambda repo, number: None)
        by = {e["ask"]: e for e in entries}
        self.assertEqual(sorted(by), [8], "the closed issue is not listed, and neither is the report folded into it")
        self.assertNotIn("closed", by[8])
        self.assertFalse(by[8]["headline"].endswith("(closed)"))
        self.assertEqual(sb.decision_core.build_entries([{"kind": "issue", "title": "x " * 120, "ask": 9, "agent": None, "since": 1.0, "seed": "i", "bare": True,
                                                          "repo": "acme/api", "tier": "human", "closed": True}], ["d9"], "acme/api", lambda r, n: None), [])

    def test_the_tier_of_an_issue_payload_with_both_labels(self):
        """The webhook path hands the hub one payload with every label the issue carries (the catch-up read
        hands it one label at a time): both labels is yours, the cos label alone is the cos's, neither is no decision."""
        baseline_attach_hub(self.world.engine, self.route, self.world.clock.now)
        hub = self.world.engine.hub
        cases = {10: ["me:awaiting-cos", "me:awaiting-user"], 11: ["me:awaiting-user"], 12: ["me:awaiting-cos"],
                 13: ["bug"], 14: ["me:awaiting-user", "me:awaiting-cos"]}
        for number, names in cases.items():
            hub.note_awaiting_issue(API, {"number": number, "title": "issue %d" % number, "state": "open",
                                          "labels": [{"name": n} for n in names], "updated_at": "2027-01-15T07:00:00Z"})
        hub.note_awaiting_issue(API, {"number": 15, "title": "closed", "state": "closed",
                                      "labels": [{"name": "me:awaiting-user"}]})
        records, errors = hub.awaiting_listing()
        baseline_golden(self, "seams-issue-payload-tiers",
                        {"tiers": {r["number"]: r["tier"] for r in records},
                         "errors": [e for e in errors if "not read yet" not in e]})

    def test_an_escalation_is_forgotten_once_the_request_is_gone(self):
        self.ask_permission("api-coder")
        ident = self.fresh()["decisions"][0]["id"]
        steps = {"escalate": self.step("cos", "decisions", "escalate", ident)}
        self.daemon_pass()
        steps["marked while pending"] = len(sb.read_escalated(self.world.state))
        steps["tier while pending"] = [d["tier"] for d in self.file_body()["decisions"]]
        self.world.v2.answer_permissions(self.world.sessions["api-coder"])
        self.daemon_pass()
        steps["marked after the request is gone"] = len(sb.read_escalated(self.world.state))
        baseline_golden(self, "seams-escalation-pruned", steps)

    def test_the_lab_faults_tier_flat_and_bare_issue_number(self):
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos"])
        self.gh.issue(WEB, 4, "Pick the cache layer", labels=["me:awaiting-user"])
        self.say("api-coder", "question", "a worker's question on an issue that is not a decision", 7)
        self.say("api-orch", "blocked", "an orchestrator's block")
        steps = {}
        for name in ("none", "tier-flat", "bare-issue-number"):
            env = {sb.LAB_ENV: "1", sb.FAULT_ENV: name} if name != "none" else {}
            with mock.patch.dict(os.environ, env):
                found = self.decided()
            steps[name] = [{"id": d["id"], "kind": d["kind"], "tier": d["tier"]} for d in found["decisions"]]
        self.assertNotEqual(steps["none"], steps["tier-flat"])
        self.assertNotEqual(steps["none"], steps["bare-issue-number"])
        baseline_golden(self, "seams-lab-faults", steps)


@unittest.skipUnless(NODE, "node is not installed: the decisions plugin baseline needs it (skipped, not passed)")
class TestDecisionBaselinePlugin(BaselineWorld):
    """The node plugin's view of the list the daemon wrote: its pure functions, over the real file content."""

    HARNESS = r"""
import * as d from "%(url)s";
import { readFileSync } from "node:fs";
const input = JSON.parse(readFileSync(process.argv[2], "utf8"));
const snapshot = { status: "ok", decisions: input.decisions, errors: input.errors };
const views = {
  human: d.viewOf({}),
  chief: d.viewOf({ [d.ROLE_ENV]: "chief-of-staff" }),
  api: d.viewOf({ [d.REPO_ENV]: "acme/api" }),
  web: d.viewOf({ [d.REPO_ENV]: "acme/web" }),
};
const out = {};
for (const [name, view] of Object.entries(views)) {
  const built = d.buildView(snapshot, input.nowMs, d.ROW_WIDTH, view);
  out[name] = {
    view,
    title: built.title,
    lines: d.viewLines(built),
    sections: (built.sections || []).map((x) => ({ key: x.key, title: x.title, count: x.count })),
    selected: d.selectFor(input.decisions, view).map((x) => x.id),
    notices: d.noticesFor(input.decisions, view).map((x) => x.id),
  };
}
out.stale = d.buildView({ status: "stale", decisions: [], errors: [] }, input.nowMs);
out.facts = input.decisions.filter(d.isNotice).map((x) => d.factsOf(x));
out.ages = [0, 59, 60, 3599, 3600, 3900, 86400].map((s) => d.formatAge(s));
console.log(JSON.stringify(out));
"""

    def test_the_views_over_the_daemons_file(self):
        self.full_house()
        self.world.tick(65 * 60)
        self.daemon_pass()
        body = self.file_body()
        script = self.home / "plugin-baseline.mjs"
        script.write_text(self.HARNESS % {"url": (DECISIONS_PLUGIN / "decisions.mjs").resolve().as_uri()})
        data = self.home / "decisions-input.json"
        data.write_text(json.dumps({"decisions": body["decisions"], "errors": body["errors"],
                                    "nowMs": int(round(self.world.clock.now() * 1000))}))
        done = subprocess.run([NODE, str(script), str(data)], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        baseline_golden(self, "plugin-views", json.loads(done.stdout.strip().splitlines()[-1]))

    STYLED_HARNESS = r"""
import * as d from "%(url)s";
import { readFileSync } from "node:fs";
const input = JSON.parse(readFileSync(process.argv[2], "utf8"));
const snapshot = { status: "ok", decisions: input.decisions, errors: input.errors };
const views = {
  human: d.viewOf({}),
  chief: d.viewOf({ [d.ROLE_ENV]: "chief-of-staff" }),
  api: d.viewOf({ [d.REPO_ENV]: "acme/api" }),
  web: d.viewOf({ [d.REPO_ENV]: "acme/web" }),
};
const out = {};
for (const [name, view] of Object.entries(views)) {
  const rows = d.styledRows(snapshot, input.nowMs, d.ROW_WIDTH, view);
  out[name] = { text: d.styledText(rows, d.ROW_WIDTH), styles: rows.map((l) => [...l.segs, ...(l.right || [])].map((s) => s[1])), ids: rows.filter((l) => l.id).map((l) => l.id) };
}
out.stale = d.styledText(d.styledRows({ status: "stale", decisions: [], errors: [] }, input.nowMs));
console.log(JSON.stringify(out));
"""

    def test_the_styled_views_over_the_daemons_file(self):
        self.full_house()
        self.world.tick(65 * 60)
        self.daemon_pass()
        body = self.file_body()
        script = self.home / "plugin-styled-baseline.mjs"
        script.write_text(self.STYLED_HARNESS % {"url": (DECISIONS_PLUGIN / "decisions.mjs").resolve().as_uri()})
        data = self.home / "decisions-input.json"
        data.write_text(json.dumps({"decisions": body["decisions"], "errors": body["errors"],
                                    "nowMs": int(round(self.world.clock.now() * 1000))}))
        done = subprocess.run([NODE, str(script), str(data)], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        got = json.loads(done.stdout.strip().splitlines()[-1])
        for name in ("human", "chief", "api", "web"):
            self.assertTrue(all(len(x) <= 34 for x in got[name]["text"]), name)
            self.assertEqual(len(got[name]["text"]), len(got[name]["styles"]))
        baseline_golden(self, "plugin-views-styled", got)






# ---------------------------------------------------------------------------------------------------------------
# The generic external adapter (bin/external_adapter.py): tested against a fake server that speaks a made-up
# protocol shaped like the contract (two channels, idempotent raise, a cursor feed, error injection, 429 with
# Retry-After, down and slow). Generic words only: items, seats, feed. No product name appears here.


# ---------------------------------------------------------------- external decision systems (the sync engine)


class ExternalWorld(BaselineWorld):
    TIERS = {"orchestrator": "floor-a", "cos": "floor-b", "human": "floor-c"}

    def setUp(self):
        super().setUp()
        self.fake = FakeExternal()
        sb.register_external_adapter("fake", lambda settings, mapping, state: self.fake)
        self.addCleanup(sb.EXTERNAL_ADAPTERS.pop, "fake", None)
        self.mapping = self.home / "mapping.json"
        self.mapping.write_text("{}")

    def turn_on(self, **extra):
        section = dict({"enabled": True, "adapter": "fake", "repos": [API], "mapping_file": str(self.mapping),
                        "tier_map": self.TIERS, "tiers": ["orchestrator", "cos", "human"], "poll_seconds": 1, "retry_base_seconds": 5,
                        "retry_max_seconds": 60},
                       **extra)
        self.set_config(external_decisions=section)
        self.owner_orders(section)

    JUDGE_ALLOWS = {"hard_to_reverse": 0.0, "speaks_for_you": 0.0, "outside_scope": 0.0, "outside_intent": 0.0}

    def set_judge(self, noul=None, error=None):
        """What the (replayed, never real) decision model says to the judge's four questions."""
        rule = {"error": error} if error else {"noul": dict(self.JUDGE_ALLOWS, **(noul or {}))}
        (self.home / "judge.json").write_text(json.dumps({"rules": [rule]}))

    def owner_orders(self, section):
        """The owner's standing orders and a judge that allows, so an answer by the owner's agent is applied (the
        inbound judge consults both); a test sets `orders_text` (None: no file) or `judge_off` before turn_on."""
        if getattr(self, "judge_off", False):
            return
        orders = getattr(self, "orders_text", "Decide the repo's routine questions for me. Never merge, deploy or spend.")
        path = self.home / "orders.md"
        if orders is None:
            if path.exists():
                path.unlink()
        else:
            path.write_text(orders)
        self.set_judge()
        self.set_config(external_decisions=section, policy={**LEGACY_POLICY, "enabled": True}, jev={"replay": str(self.home / "judge.json")},
                        cos_orders_file=str(path))

    def run_pass(self, seconds=5):
        self.daemon_pass(seconds)

    def audit_events(self, prefix="external."):
        lines = (self.world.state / "audit.jsonl").read_text().splitlines()
        found = [json.loads(l) for l in lines if l.strip()]
        return [e for e in found if str(e.get("event", "")).startswith(prefix)]

    def event(self, ext, kind="answered", by="human", eid=None, **more):
        eid = eid or "ev-%d" % (len(self.fake.events) + 1)
        self.fake.events.append(dict({"event_id": eid, "external_id": ext, "type": kind, "answered_by": by,
                                      "option_id": "yes", "text": "go ahead"}, **more))
        return eid

    def ext_of(self, kind):
        found = [e for e, i in self.fake.items.items() if i["decision"]["kind"] == kind]
        self.assertEqual(len(found), 1, self.fake.items)
        return found[0]


class TestExternalTiers(ExternalWorld):
    """Issue 82: `external_decisions.tiers` says which fleet tiers are pushed; the default is the human's only."""

    def two(self):
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos"])        # the Chief of Staff's
        self.gh.issue(API, 3, "Pick the cache layer", labels=["me:awaiting-user"])  # yours

    def pushed(self):
        return sorted(i["decision"]["title"] for i in self.fake.items.values() if i["state"] == "open")

    def test_the_default_is_the_human_tier_only(self):
        got = sb.validate_config({"external_decisions": {}})["external_decisions"]
        self.assertEqual(got["tiers"], ["human"])
        self.turn_on(tiers=got["tiers"])
        self.two()
        self.run_pass()
        self.assertEqual(self.pushed(), ["Pick the cache layer"])
        self.assertEqual([c[0] for c in self.fake.calls], ["raise"], "the cos item was never sent")

    def test_cos_turns_back_on_in_one_line_and_an_item_of_an_unpushed_tier_is_withdrawn_once(self):
        self.turn_on(tiers=["cos", "human"])
        self.two()
        self.run_pass()
        self.assertEqual(self.pushed(), ["Pick the cache layer", "Which database?"])
        cos_ext = [e for e, i in self.fake.items.items() if i["decision"]["title"] == "Which database?"][0]
        self.turn_on(tiers=["human"])   # the one line, the other way
        self.run_pass()
        self.run_pass()
        self.assertEqual(self.pushed(), ["Pick the cache layer"])
        self.assertEqual(self.fake.items[cos_ext]["state"], "withdrawn")
        self.assertEqual([c[0] for c in self.fake.calls].count("withdraw"), 1, "withdrawn once, not every pass")
        self.assertEqual(len(self.cmd("you", "decisions")["out"].splitlines()) > 0, True, "it stays a local decision")
        # switching back raises it again
        self.turn_on(tiers=["cos", "human"])
        self.run_pass()
        self.run_pass()
        self.assertEqual(self.pushed(), ["Pick the cache layer", "Which database?"])

    def test_a_late_answer_on_an_item_withdrawn_for_its_tier_is_known_as_closed(self):
        self.turn_on(tiers=["cos", "human"])
        self.two()
        self.run_pass()
        cos_ext = [e for e, i in self.fake.items.items() if i["decision"]["title"] == "Which database?"][0]
        self.turn_on(tiers=["human"])
        self.run_pass()
        comments = len(self.gh.comments)
        self.event(cos_ext, by="human")
        self.run_pass()
        self.assertEqual(len(self.gh.comments), comments, "nothing is delivered")
        self.assertEqual([e["event"] for e in self.audit_events("external.closed")], ["external.closed"])

    def test_an_empty_list_pushes_nothing_and_is_valid(self):
        self.turn_on(tiers=[])
        self.two()
        self.run_pass()
        self.assertEqual(self.fake.calls, [])

    def test_hostile_values_are_refused(self):
        good = {"enabled": True, "adapter": "fake", "repos": [API], "mapping_file": "/tmp/m.json", "tier_map": ExternalWorld.TIERS}
        for bad in ("human", None, ["boss"], ["human", "human"], [1], [["human"]], {"human": True}, ["Human"], [""], True):
            with self.subTest(bad=bad), self.assertRaises(sb.ConfigError):
                sb.validate_config({"external_decisions": dict(good, tiers=bad)})
        for ok in ([], ["human"], ["cos", "human"], ["orchestrator", "cos", "human"]):
            self.assertEqual(sb.validate_config({"external_decisions": dict(good, tiers=ok)})["external_decisions"]["tiers"], ok)


class TestExternalDecisionConfig(unittest.TestCase):
    def check(self, section):
        return sb.validate_config({"external_decisions": section})["external_decisions"]

    def test_off_by_default_and_filled_when_absent(self):
        self.assertNotIn("external_decisions", sb.validate_config({}), "a config that never names it has no such key")
        for raw in ({"external_decisions": None}, {"external_decisions": {}}):
            found = sb.validate_config(raw)["external_decisions"]
            self.assertIs(found["enabled"], False)
            self.assertEqual((found["repos"], found["kinds"]), ([], ["issue", "report"]))

    def test_each_key_is_checked(self):
        good = {"enabled": True, "adapter": "fake", "repos": [API], "mapping_file": "/tmp/m.json",
                "tier_map": ExternalWorld.TIERS}
        self.assertTrue(self.check(good)["enabled"])
        for bad in ({"enabled": "yes"}, {"adapter": "Bad Name"}, {"repos": ["nope"]}, {"repos": "acme/api"},
                    {"kinds": ["permission"]}, {"kinds": []}, {"mapping_file": "relative.json"},
                    {"tier_map": {"cos": "x"}}, {"tier_map": {"orchestrator": "", "cos": "b", "human": "c"}},
                    {"poll_seconds": 0}, {"retry_base_seconds": 10, "retry_max_seconds": 5},
                    {"outbox_alarm_depth": 0}):
            with self.subTest(bad=bad), self.assertRaises(sb.ConfigError):
                self.check(dict(good, **bad))
        with self.assertRaises(sb.ConfigError):
            sb.validate_config({"external_decisions": []})

    def test_enabled_needs_its_adapter_mapping_tiers_and_a_repo(self):
        for missing in ("adapter", "mapping_file", "tier_map", "repos"):
            good = {"enabled": True, "adapter": "fake", "repos": [API], "mapping_file": "/tmp/m.json",
                    "tier_map": ExternalWorld.TIERS}
            good.pop(missing)
            with self.subTest(missing=missing), self.assertRaises(sb.ConfigError):
                self.check(good)
