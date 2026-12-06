"""Test classes moved out of bin/test-switchboard (text unchanged): cases_41."""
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


class TestReviewProof(LedgerBase):
    """#1121: `review` is a reviewer's read of text: accepted by the plan check (evaluator reviewer), a verdict counts only with a quote or a link,
    and a scenario about code behaviour is refused (use test). The mutants must fail the checks."""

    REVIEW_PLAN = LEDGER_PLAN.replace("    proof: screenshot\n    pass: the header shows the word \"Ready\" after the reply",
                                      "    proof: review\n    pass: the verdict quotes \"Ready\" from the text it read", 1)

    def setUp(self):
        super().setUp()
        self.configure(evaluators={"reviewer": ["rev"], "tester": ["tst"], "owner": ["own"], "ci": ["cibot"]})
        self.plan_issue["body"] = self.REVIEW_PLAN
        self.assertIn("proof: review", self.REVIEW_PLAN)

    def rv(self, evidence):
        return self.run_as("rev", "verdict", "S3", "--pr", self.PR, "--as", "reviewer", "--result", "pass", "--evidence", evidence)

    def checks(self):
        """Every assertion of the clause; raises AssertionError when the code under test is wrong."""
        code, _, err = self.prove("coder", "S3")
        self.assertEqual(code, 0, err)
        codes = lambda text: [d["code"] for d in sb.plan_check.check(text, "(1) a (2) b")["defects"]]
        self.assertNotIn("bad-proof", codes(self.REVIEW_PLAN))
        self.assertNotIn("evaluator-mismatch", codes(self.REVIEW_PLAN))
        for other in ("ci", "tester", "owner"):
            self.assertIn("evaluator-mismatch", codes(self.REVIEW_PLAN.replace("evaluator: reviewer", "evaluator: %s" % other, 1)))
        code_plan = self.REVIEW_PLAN.replace("the header shows the agent state", "the command returns exit status 0", 1)
        got = sb.plan_check.check(code_plan, "(1) a (2) b")
        self.assertIn("review-for-code", [d["code"] for d in got["defects"]])
        self.assertIn("use test", json.dumps(got))
        code, out, err = self.run_as("rev", "verdict", "S3", "--pr", self.PR, "--as", "reviewer", "--result", "pass", "--evidence", "looked fine")
        self.assertEqual(code, 2)
        self.assertIn("no quote and no link", err)
        self.assertEqual([e["kind"] for e in self.ledger()], ["proof"])
        self.assertEqual(self.rv('read: "the header shows Ready"')[0], 0)
        self.assertEqual(self.rv("read https://example.com/acme/doc#L3")[0], 0)
        scen = {"text": "Given the chat window, when the reply arrives, then the header shows the agent state", "pass": "the verdict quotes Ready from the text it read"}
        problem = sb.load_plan_ledger().review_evidence_problem
        for bad in ('"a"', '"ab"', '"abc"', '"okay fine"', "`ok`", "\u201cok\u201d", "http://x", "https://a", "https://example.com", "https://localhost/x",
                    '"' + "junk " * 1000 + '"', '"Given the chat window, when the reply arrives, then the header shows the agent state"', '\u201cGiven the  chat window, when the reply arrives, then the header shows the AGENT state\u201d',
                    "`the verdict quotes Ready from the text it read`", "`The verdict quotes ready from the text it read`", '"12345 67890 !!!???"', '"\u2014\u2014\u2014\u2014\u2014\u2014\u2014\u2014\u2014\u2014\u2014\u2014\u2014\u2014\u2014\u2014"',
                    "", "looked fine", "https://" + "a" * 500 + ".com/x"):
            self.assertIsNotNone(problem(bad, scen), bad[:40])
        for good in ('"the header shows Ready"', '"Ready to go now"', "`the header says Ready`", "see https://example.com/a", "https://example.org#L3"):
            self.assertIsNone(problem(good, scen), good)
        self.assertEqual(self.rv('"ab"')[0], 2)
        self.assertEqual(self.rv('"Given the chat window, when the reply arrives, then the header shows the agent state"')[0], 2)
        self.assertEqual(self.rv("https://a")[0], 2)
        for prose in ("the daemon refuses X", "the command prints Y", "no secret is logged", "the CLI exits non-zero", "the hook blocks the push",
                      "the output contains Y", "the daemon rejects it", "the shim allows Z", "the file is written with mode 0600"):
            got = sb.plan_check.check(self.REVIEW_PLAN.replace("the header shows the agent state", prose, 1), "(1) a (2) b")
            self.assertIn("review-for-code", [d["code"] for d in got["defects"]], prose)
        for prose in ("the daemon accepts the request", "the shim sends X", "a message is queued", "the audit line names Y", "the label is removed",
                      "the daemon denies the request", "the hook deletes the file", "the daemon emits an event", "the worker creates a PR",
                      "the worker posts a comment", "the gate fails closed", "the daemon stops", "the worker never pushes to main",
                      "the token is not echoed", "the hook aborts"):
            got = sb.plan_check.check(self.REVIEW_PLAN.replace("the header shows the agent state", prose, 1), "(1) a (2) b")
            self.assertIn("review-for-code", [d["code"] for d in got["defects"]], prose)
        # the trade-off: the net is keyword-based, so a prose scenario using one of these verbs is a false positive (it only pushes toward `test`); the plan reviewer guards what slips through
        got = sb.plan_check.check(self.REVIEW_PLAN.replace("the header shows the agent state", "the skill explains why the plan has one canonical comment", 1), "(1) a (2) b")
        self.assertNotIn("review-for-code", [d["code"] for d in got["defects"]])
        got = sb.plan_check.check(self.REVIEW_PLAN.replace("the header shows the agent state", "the skill states that it prints a table", 1), "(1) a (2) b")
        self.assertIn("review-for-code", [d["code"] for d in got["defects"]])   # a known false positive: it only pushes toward `test`

    def test_the_real_code_passes_every_check(self):
        self.checks()

    def test_a_mutant_that_accepts_an_empty_review_fails(self):
        with mock.patch.object(sb.load_plan_ledger(), "review_evidence_problem", lambda evidence, scenario=None: None):
            with self.assertRaises(AssertionError):
                self.checks()

    def test_a_mutant_with_no_minimum_fails(self):
        with mock.patch.object(sb.load_plan_ledger(), "REVIEW_QUOTE_MIN_WORDS", 1), mock.patch.object(sb.load_plan_ledger(), "REVIEW_QUOTE_MIN_CHARS", 1):
            with self.assertRaises(AssertionError):
                self.checks()

    def test_a_mutant_that_accepts_the_scenarios_own_text_fails(self):
        real = sb.load_plan_ledger().review_evidence_problem
        with mock.patch.object(sb.load_plan_ledger(), "review_evidence_problem", lambda evidence, scenario=None: real(evidence)):
            with self.assertRaises(AssertionError):
                self.checks()

    def test_a_mutant_that_accepts_any_host_fails(self):
        with mock.patch.object(sb.load_plan_ledger(), "_review_link_ok", lambda url: True):
            with self.assertRaises(AssertionError):
                self.checks()

    def test_a_mutant_that_accepts_review_for_a_code_scenario_fails(self):
        with mock.patch.object(sb.load_plan_check(), "REVIEW_CODE_RE", re.compile(r"(?!x)x")):
            with self.assertRaises(AssertionError):
                self.checks()

    def test_a_mutant_that_drops_the_type_from_the_check_fails(self):
        with mock.patch.object(sb.load_plan_check(), "PROOFS", tuple(p for p in sb.load_plan_check().PROOFS if p != "review")):
            with self.assertRaises(AssertionError):
                self.checks()

    def test_the_four_old_types_keep_their_evaluators_and_both_docs_list_review(self):
        self.assertEqual({k: sb.plan_check.PROOF_EVALUATORS[k] for k in ("test", "live", "measure", "screenshot")},
                         {"test": ("ci",), "live": ("tester", "owner"), "measure": ("tester", "owner"), "screenshot": ("reviewer", "owner")})
        for doc in ("skills/fleet-planning/SKILL.md", "docs/plan-template.md"):
            text = (Path(__file__).resolve().parent.parent / doc).read_text()
            self.assertIn("review", text)
            self.assertIn("screenshot", text)


class TestGateFloorFresh(LedgerBase):
    """#488: gate G6 reads the impact floor itself at the exact head, so a PR that touches a floor path is held from the moment it is
    ready, before the daemon has labelled it. Synthetic names; the route counts every `pr view`."""

    def setUp(self):
        super().setUp()
        self.extra_config = dict(FLOOR_CONFIG, plan_gates={"repos": {"acme/app": {"mode": "shadow"}}})
        self.configure()
        self.reads = 0
        self.pr.update({"changedFiles": 1, "files": [{"path": "shims/gh"}]})   # a top tier path of the matrix file: the owner-hold rule holds it

    def route(self, argv, **kwargs):
        if argv[0] == FAKE_GH and argv[1:3] == ["pr", "view"]:
            self.reads += 1
        return super().route(argv, **kwargs)

    def g6(self):
        code, report, err = self.gates()
        self.assertIsNotNone(report, err)
        return self.row(report, "G6")

    def clear(self, head):
        sb.write_impact_state(self.world.state, {"clears": {self.PR: {"head": head, "reason": "a false hold", "by": "own", "at": 1}}, "applied": {}})

    def test_a_floor_path_waits_with_no_label_and_names_the_path(self):                                      # S1
        self.assertEqual(self.pr["labels"], [])
        row = self.g6()
        self.assertEqual(row["status"], "waiting")
        self.assertIn("shims/gh", " ".join(row["missing"]))

    def test_the_owners_clear_passes_for_that_head_only(self):                                              # S2
        self.clear(LEDGER_HEAD)
        self.assertEqual(self.g6()["status"], "ok")
        self.pr["headRefOid"] = LEDGER_NEW_HEAD
        self.assertEqual(self.g6()["status"], "waiting")

    def test_an_unreadable_floor_does_not_pass(self):                                                      # S3
        self.pr["files"] = "not a list"
        self.pr["changedFiles"] = "many"
        with mock.patch.object(sb, "pr_floor_report", side_effect=sb.NoticeError("gh: network unreachable")):
            row = self.g6()
        self.assertEqual(row["status"], "waiting")
        self.assertEqual(" ".join(row["missing"]).count("could not be read"), 1)

    def test_a_matrix_error_does_not_pass(self):                                                           # S3b
        with mock.patch.object(sb.impact_floor, "load_matrix", side_effect=ValueError("matrix is broken")):
            row = self.g6()
        self.assertEqual(row["status"], "waiting")
        self.assertIn("could not be read", " ".join(row["missing"]))

    def test_a_corrupt_impact_state_does_not_pass(self):
        (self.world.state / "impact-hold.json").write_text("{not json")
        self.assertEqual(self.g6()["status"], "waiting")

    def test_a_head_that_moved_during_the_read_does_not_pass(self):
        real = sb.pr_floor_report
        with mock.patch.object(sb, "pr_floor_report", lambda *a, **k: dict(real(*a, **k), head=LEDGER_NEW_HEAD)):
            self.assertIn("could not be read", " ".join(self.g6()["missing"]))

    def test_the_gate_and_the_daemon_decide_alike_for_six_fixtures(self):                                  # S4
        fixtures = [["shims/gh"], ["docs/a.md"], ["src/a.py"], ["bin/plan_ledger.py", "docs/b.md"], ["plugins/fleet-hooks/a.js"], ["docs/c.md", "src/d.py"]]
        for paths in fixtures:
            with self.subTest(paths=paths):
                self.pr.update({"changedFiles": len(paths), "files": [{"path": p} for p in paths]})
                engine = self.world.new_engine("cli")
                engine.config, engine.state_dir, engine.gh_runner = sb.load_config(), self.world.state, self.route
                daemon = sb.pr_floor_report(engine, "acme/app", 9)["owner_decision"]   # the decision the daemon's labels follow
                fact = sb.gate_floor_fact(engine, self.world.state, "acme/app", 9, LEDGER_HEAD)
                self.assertEqual(fact["decision"], daemon)
                self.assertEqual(self.g6()["status"], "waiting" if daemon == "hold" else "ok")
        import re as _re
        code = (Path(__file__).resolve().parent / "plan_ledger.py").read_text()
        self.assertGreater(len(code), 1000)
        self.assertEqual(len(_re.findall(r"migrations|api/routes|shims/", code)), 0)

    def test_a_hold_label_still_waits_when_the_floor_would_not_hold(self):                                 # S5
        self.pr.update({"changedFiles": 1, "files": [{"path": "src/a.py"}], "labels": [{"name": "tester:merge-captain"}]})
        self.assertEqual(self.g6()["status"], "waiting")

    def test_a_docs_only_pr_passes_with_one_read_for_the_floor(self):                                      # S6
        self.pr.update({"changedFiles": 1, "files": [{"path": "docs/a.md"}]})
        code, report, err = self.gates()
        self.assertEqual(self.row(report, "G6")["status"], "ok")
        floor_reads = self.reads
        self.reads = 0
        self.gates()
        self.assertEqual(self.reads, floor_reads)
        self.assertEqual(self.reads - 1, 1, "one read for the picture, one for the floor")

    def test_a_waiver_cannot_lift_it(self):
        self.assertIn("G6", sb.plan_ledger.NEVER_WAIVABLE)


class TestRegistryEndpoint(unittest.TestCase):
    """#1074 (slice 3 of #1059): an agent without a pane has an endpoint, a liveness rule and a route function (not yet used by send); the row projections come from one tuple."""

    LOCAL = {"session": "ses_l", "pane": "p_1", "role": "coder", "repo": "o/r", "workspace": "w", "cwd": "/x"}
    CLOUD = {"session": "ses_c", "role": "orchestrator", "kind": "orchestrator", "endpoint": "https://pod.example/agent"}

    def setUp(self):
        self.reg = sb.load_module("registry")
        self.mod = sb.load_module("agent_reconcile")
        self.dir = Path(tempfile.mkdtemp(prefix="ep"))
        self.addCleanup(shutil.rmtree, self.dir, True)

    def audit(self):
        path = self.dir / "registry-audit.jsonl"
        return [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []

    def both(self):
        self.reg.upsert(self.dir, "local", self.LOCAL)
        self.reg.upsert(self.dir, "pod", self.CLOUD)

    def test_s2_a_registry_with_both_reads_whole(self):
        self.both()
        read = self.reg.read(self.dir)
        self.assertEqual((read["whole"], read["version"], sorted(read["agents"])), (True, 1, ["local", "pod"]))
        self.assertEqual(read["agents"]["pod"]["endpoint"], self.CLOUD["endpoint"])

    def test_s3_the_endpoint_reaches_every_projection_and_survives_retire_and_undo(self):
        self.both()
        row = self.reg.read(self.dir)["agents"]["pod"]
        self.assertIn("endpoint", self.reg.AGENT_FIELDS)
        self.assertIn("endpoint", self.reg.CHANGE_FIELDS)
        changed = dict(row, endpoint="https://pod2.example/agent")
        self.assertTrue(self.reg.upsert(self.dir, "pod", changed)["changed"])   # written when only the endpoint changes
        self.reg.retire(self.dir, "pod", "boss", "done")
        self.assertEqual(self.reg.read(self.dir)["retired"]["pod"]["record"]["endpoint"], "https://pod2.example/agent")
        self.reg.unretire(self.dir, "pod")
        self.assertEqual(self.reg.read(self.dir)["agents"]["pod"]["endpoint"], "https://pod2.example/agent")

    def test_s4_every_row_field_is_in_all_three_projections_or_exempt(self):
        names = {"discovery": self.reg.AGENT_FIELDS, "change": self.reg.CHANGE_FIELDS, "record": self.reg.RECORD_FIELDS}
        for field in self.reg.ROW_FIELDS:
            for projection, fields in names.items():
                self.assertTrue((field in fields) != ((field, projection) in self.reg.EXEMPT), "%s / %s" % (field, projection))
        for (field, projection), why in self.reg.EXEMPT.items():
            self.assertIn(field, self.reg.ROW_FIELDS)
            self.assertIn(projection, self.reg.PROJECTIONS)
            self.assertTrue(why)
        self.assertEqual(set(sb.RETIRED_RECORD_FIELDS), set(self.reg.RECORD_FIELDS) - set(self.reg.OPTIONAL_FIELDS))
        saved = self.reg.ROW_FIELDS
        self.addCleanup(setattr, self.reg, "ROW_FIELDS", saved)
        self.reg.ROW_FIELDS = saved + ("added",)   # a field added to the row and to no table is in all three (derivation) unless exempt: derive again
        self.assertIn("added", self.reg.fields_of("record"))

    def test_s5_u5_a_no_pane_row_is_removed_only_on_a_dead_verdict_of_a_whole_read(self):
        self.both()
        def run(check, whole=True):
            read = self.reg.read(self.dir)
            read["whole"] = whole
            return self.mod.reconcile_on_read(self.dir, read, lambda n, a: {"pane": True, "process": True}, self.reg, check)
        self.assertEqual(run(None), [])                                   # default: unknown
        self.assertEqual(run(lambda n, a: "unknown"), [])
        self.assertEqual(run(lambda n, a: "unreachable"), [])
        self.assertEqual(run(lambda n, a: 1 / 0), [])                     # a failed check
        self.assertEqual(run(lambda n, a: "dead", whole=False), [])       # a partial read
        self.assertEqual([l for l in self.audit() if l.get("event") == "reconcile_remove"], [])
        self.assertEqual(run(lambda n, a: "dead"), ["pod"])
        self.assertEqual(len([l for l in self.audit() if l.get("event") == "reconcile_remove"]), 1)
        self.assertEqual(sorted(self.reg.read(self.dir)["agents"]), ["local"])

    def test_s6_route_function(self):
        self.both()
        agents = self.reg.read(self.dir)["agents"]
        self.assertEqual(self.reg.route_for(agents["pod"]), {"via": "endpoint", "to": self.CLOUD["endpoint"]})
        self.assertEqual(self.reg.route_for(agents["local"]), {"via": "pane", "to": "p_1"})

    def test_s6_registry_route_function_and_local_baseline(self):
        self.both()
        self.assertEqual(sb.registry_route(self.dir, "pod"), {"via": "endpoint", "to": self.CLOUD["endpoint"]})
        self.assertEqual(sb.registry_route(self.dir, "local"), {"via": "pane", "to": self.LOCAL["pane"]})   # the stored baseline: byte for byte
        self.assertEqual(json.dumps(sb.registry_route(self.dir, "local"), sort_keys=True), '{"to": "%s", "via": "pane"}' % self.LOCAL["pane"])
        self.assertIsNone(sb.registry_route(self.dir, "nobody"))

    def test_u1_local_agents_only_keep_the_baseline(self):
        self.reg.upsert(self.dir, "local", self.LOCAL)
        row = self.reg.read(self.dir)["agents"]["local"]
        self.assertFalse(self.reg.upsert(self.dir, "local", row)["changed"])   # change detection: no churn
        self.reg.retire(self.dir, "local", "boss", "done")
        record = self.reg.read(self.dir)["retired"]["local"]["record"]
        self.assertNotIn("endpoint", record)
        self.reg.unretire(self.dir, "local")
        back = self.reg.read(self.dir)["agents"]["local"]
        self.assertNotIn("endpoint", back)
        self.assertEqual(sb.registry_route(self.dir, "local"), {"via": "pane", "to": self.LOCAL["pane"]})

    def _gaps(self, change_fields):
        """The (field, projection) pairs where a field is neither in the projection nor exempt (the completeness rule)."""
        names = {"discovery": self.reg.AGENT_FIELDS, "change": change_fields, "record": self.reg.RECORD_FIELDS}
        return [(f, p) for f in self.reg.ROW_FIELDS for p, fs in names.items() if f not in fs and (f, p) not in self.reg.EXEMPT]

    def test_s7_mutants_each_fail(self):
        import unittest.mock as mock
        self.both()
        self.assertEqual(self._gaps(self.reg.CHANGE_FIELDS), [])
        # mutant 1: a projection (the change test) left out of the tuple's derivation drops the endpoint
        left_out = tuple(f for f in self.reg.CHANGE_FIELDS if f != "endpoint")
        self.assertEqual(self._gaps(left_out), [("endpoint", "change")])
        # mutant 2: a no-pane row read as dead is removed with no evidence: the real code keeps it
        self.assertEqual(self.mod.reconcile_on_read(self.dir, self.reg.read(self.dir), lambda n, a: {"pane": True, "process": True}, self.reg, None), [])
        # mutant 3: a route ignoring the endpoint returns None for the endpoint row: the route test names the endpoint
        with mock.patch.object(self.reg, "route_for", lambda row: {"via": "pane", "to": row.get("pane")} if row.get("pane") else None):
            self.assertNotEqual(sb.registry_route(self.dir, "pod"), {"via": "endpoint", "to": self.CLOUD["endpoint"]})
        with mock.patch.object(self.mod, "unknown_endpoint_check", lambda n, a: "dead"):   # the mutant removes the row the real default keeps
            self.assertEqual(self.mod.reconcile_on_read(self.dir, self.reg.read(self.dir), lambda n, a: {"pane": True, "process": True}, self.reg, None), ["pod"])

    def test_s8_the_docs_state_the_endpoint_the_liveness_rule_and_the_route_rule(self):
        text = (Path(__file__).resolve().parent.parent / "docs" / "agent-registry.md").read_text()
        self.assertEqual(text.count("## Additive note (#1074)"), 1)
        for item in ("**Endpoint field.**", "**Liveness rule.**", "**Route rule.**"):
            self.assertIn(item, text)

    def test_u2_a_credential_shaped_endpoint_is_refused(self):
        for bad in ("https://user:pw@pod.example/a", "https://pod.example/a?token=abc"):
            got = self.reg.upsert(self.dir, "pod", dict(self.CLOUD, endpoint=bad))
            self.assertTrue(got["problem"], bad)
        self.assertEqual(self.reg.read(self.dir)["agents"], {})

    def test_u3_a_row_without_an_endpoint_gains_no_key(self):
        self.reg.upsert(self.dir, "local", self.LOCAL)
        self.assertNotIn("endpoint", self.reg.read(self.dir)["agents"]["local"])
        self.assertEqual(self.reg.read(self.dir)["version"], 1)

    def test_u7_no_pane_is_bound_to_an_endpoint_row(self):
        self.both()
        got = self.reg.upsert(self.dir, "pod", dict(self.CLOUD, pane="p_9"))
        self.assertTrue(got["problem"])
        self.assertIsNone(self.reg.read(self.dir)["agents"]["pod"]["pane"])


class TestClaimUnionAtLastMerge(LedgerBase):
    """#976: the last merge of an ask is refused while the merged claims leave a per-PR scenario of the plan uncovered. Neutral plan: LEDGER_PLAN (per PR: S1, S2, S3, U1)."""

    THREE = [{"id": "S1", "proof": "test", "evaluator": "ci"}, {"id": "S2", "proof": "test", "evaluator": "ci"}, {"id": "S3", "proof": "test", "evaluator": "ci"}]

    def setUp(self):
        super().setUp()
        self.world.add_agent("cos", fleet={"role": "chief-of-staff"})
        self.configure(evaluators={"reviewer": ["rev"], "tester": ["tst"], "owner": ["own"], "ci": ["cibot"]})
        self.peers = []

    def waive(self, who="cos", gates="CU"):
        return self.run_as(who, "waive", self.PR, "--gates", gates, "--reason", "the owner decided to ship without the third pull request")

    def body(self, claims):
        self.pr["body"] = "PLAN: acme/app#7\n%scanon: updated the docs" % ("CLAIMS: %s\n" % claims if claims is not None else "")

    def record(self, number, claim):
        """The claim line the merge gate wrote for sibling #number when it was merged (the union reads this, never the merged body)."""
        sb.plan_ledger.append_checked(self.world.state, self.world.clock.now(), lambda have, seq: {"kind": "claim", "pr": "acme/app#%d" % number, "head": "a" * 40, "claim_text": claim})

    def merged_iso(self, after=1000):
        return _dt.datetime.fromtimestamp(int(self.world.clock.now()) + after, _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def refusal(self, peers=None, record=True, pages=None, edit=None, failing=False, base=100, merged_after=1000, seen=None):
        listed = [dict(number=base + n, state=state, merged_at=self.merged_iso(merged_after) if state == "merged" else None, body="PLAN: acme/app#7\n" + (("CLAIMS: %s" % c) if c else ""))
                  for n, (state, c) in enumerate(self.peers if peers is None else peers)]
        for one in listed:
            if record and one["state"] == "merged":
                self.record(one["number"], (one["body"].split("CLAIMS: ")[1] if "CLAIMS: " in one["body"] else None))
            one["state"] = "closed" if one["state"] == "merged" else one["state"]
            if edit and one["number"] in edit:
                one["body"] = "PLAN: acme/app#7\nCLAIMS: %s" % edit[one["number"]]   # the merged body edited AFTER the merge
        listed = listed + (pages or [])
        route = self.route
        def pulls(argv):
            if seen is not None:
                seen.append(" ".join(argv))
            if failing:
                return subprocess.CompletedProcess(argv, 1, "", "boom")
            page = int(re.search(r"&page=(\d+)", " ".join(argv)).group(1))
            items = [dict(one, pull_request={"merged_at": one.get("merged_at")}) for one in listed[(page - 1) * 100:page * 100]]
            return subprocess.CompletedProcess(argv, 0, json.dumps({"total_count": len(listed), "items": items}), "")
        route2 = lambda argv, **kw: (pulls(argv) if "search/issues" in " ".join(argv) else route(argv, **kw))
        args = types.SimpleNamespace(pr=self.PR)
        saved, self.route = self.route, route2
        try:
            return sb.claim_union_refusal(args, route2, self.world.clock.now)
        finally:
            self.route = saved

    def test_the_plan_link_search_sends_the_quoted_link_with_the_hash_percent_encoded(self):
        self.body("S1")
        seen = []
        self.refusal([("open", "S2 U1 S3")], seen=seen)
        url = [u for u in seen if "search/issues" in u][0]
        query = re.search(r"search/issues\?q=([^&\s]*)", url).group(1)
        self.assertEqual(query, 'repo%3Aacme%2Fapp+is%3Apr+%22acme%2Fapp%237%22+in%3Abody')   # `"acme/app#7"` quoted; the `#` is %23, never a raw fragment
        self.assertNotIn("#", query)
        self.assertEqual(urllib.parse.unquote_plus(query), 'repo:acme/app is:pr "acme/app#7" in:body')

    def test_s2_two_prs_claiming_s1_and_s2_of_three_leave_s3_and_the_union_is_pure(self):
        applies, uncovered, last = sb.plan_ledger.claim_union(self.THREE, "PLAN: x#1\nCLAIMS: S2", [("merged", "PLAN: x#1\nCLAIMS: S1")])
        self.assertEqual((applies, uncovered, last), (True, ["S3"], True))

    def test_s3_the_last_merge_is_refused_naming_the_uncovered_scenario_and_a_third_claiming_it_allows(self):
        self.body("S1")
        why = self.refusal([("merged", "S2 U1")])
        self.assertIsNotNone(why)
        self.assertIn("S3", why)
        self.assertNotIn("S2", why.split("do not cover")[1].split(";")[0])
        self.assertIsNone(self.refusal([("merged", "S2 U1"), ("merged", "S3")]))       # a third claims S3: allowed

    def test_a_merge_that_is_not_the_asks_last_is_not_refused(self):
        self.body("S1")
        self.assertIsNone(self.refusal([("merged", "S2 U1"), ("open", "S3")]))

    def test_s4_a_logged_cu_waiver_passes_the_last_merge(self):
        self.body("S1")
        self.assertIsNotNone(self.refusal([("merged", "S2 U1")]))
        self.assertEqual(self.waive("cos", "CU")[0], 0)
        self.assertIsNone(self.refusal([("merged", "S2 U1")]))

    def test_s4_a_plan_with_no_claim_lines_is_unchanged(self):
        self.body(None)
        self.assertIsNone(self.refusal([("merged", None), ("open", None)]))
        self.assertIsNone(self.refusal([]))
        self.assertEqual(sb.plan_ledger.claim_union(self.THREE, "PLAN: x#1", []), (False, [], True))

    def test_u1_a_plan_without_claim_lines_and_a_non_last_merge_give_no_refusal(self):
        self.body(None)
        self.assertIsNone(self.refusal([("open", None)]))
        self.body("S1")
        self.assertIsNone(self.refusal([("open", "S2 S3 U1")]))

    def test_m1_a_merged_siblings_body_edited_after_the_merge_does_not_cover_the_scenario(self):
        self.body("S1")
        why = self.refusal([("merged", "S2 U1")], edit={100: "S2 U1 S3"})
        self.assertIsNotNone(why)
        self.assertIn("S3", why)
        self.assertIsNone(self.refusal([("merged", "S2 U1 S3")], base=200))     # a claim that was recorded (first line of its own) does cover it

    def test_m1_a_merged_sibling_with_no_recorded_claim_is_refused_as_unknown(self):
        self.body("S1")
        why = self.refusal([("merged", "S2 U1 S3")], record=False)
        self.assertIn("could not be read", why)
        self.assertIn("no recorded claim", why)

    def test_m1_a_mutant_that_reads_the_current_body_of_a_merged_sibling_fails_the_edit_test(self):
        def clause():
            self.test_m1_a_merged_siblings_body_edited_after_the_merge_does_not_cover_the_scenario()
        clause()
        real = sb.plan_ledger.recorded_claim
        def mutant(entries, pr):
            return True, "S2 U1 S3"      # the edited current body
        with mock.patch.object(sb.plan_ledger, "recorded_claim", mutant):
            with self.assertRaises(AssertionError):
                clause()

    def test_m1_the_claim_is_recorded_once_by_the_merge_gate(self):
        self.body("S1")
        self.refusal([])
        self.refusal([])
        self.assertEqual([e["claim_text"] for e in self.ledger() if e["kind"] == "claim" and e["pr"] == self.PR], ["S1"])

    def test_m2_gates_says_when_a_sibling_was_closed_without_a_merge(self):
        self.body("S1 S2")
        others = [{"number": 12, "state": "closed", "merged_at": None, "body": "PLAN: acme/app#7\nCLAIMS: S3"}]
        route = self.route
        self.route = lambda argv, **kw: (subprocess.CompletedProcess(argv, 0, json.dumps({"total_count": len(others), "items": [dict(o, pull_request={"merged_at": o["merged_at"]}) for o in others]}), "") if "search/issues" in " ".join(argv) else route(argv, **kw))
        report = self.gates()[1]
        self.assertIn("the ask's scenarios left unclaimed: S3: its claimant #12 was closed without a merge", self.row(report, "G1")["detail"])
        others[0]["state"] = "open"
        self.assertNotIn("closed without a merge", self.row(self.gates()[1], "G1")["detail"])

    def test_m2_the_last_merge_is_refused_when_the_only_claimant_of_s3_was_closed_without_a_merge(self):
        self.body("S1 S2")
        why = self.refusal([("closed", "S3")])
        self.assertIsNotNone(why)
        self.assertIn("S3", why.split("do not cover")[1].split(";")[0])      # the closed sibling covers nothing

    def test_m2_a_mutant_that_counts_a_closed_unmerged_sibling_as_merged_when_closed_is_none_fails_the_refusal_path(self):
        real = sb.plan_peers
        applied = []
        def mutant(ctx, runner, now, closed=None):
            if closed is not None:
                return real(ctx, runner, now, closed)
            seen = []
            peers = real(ctx, runner, now, seen)
            applied.append(len(seen))
            return peers + [("merged", body) for _, body in seen]      # the closed-unmerged claimant covers its scenarios
        with mock.patch.object(sb, "plan_peers", mutant):
            with self.assertRaises(AssertionError):
                self.test_m2_the_last_merge_is_refused_when_the_only_claimant_of_s3_was_closed_without_a_merge()
        self.assertEqual(applied, [1])      # the mutation was applied

    def test_m2_a_mutant_that_never_says_it_fails(self):
        real = sb.claim_union_note
        self.test_m2_gates_says_when_a_sibling_was_closed_without_a_merge()
        def mutant(report, ctx, runner, now):
            real(report, ctx, runner, now)
            for row in report["gates"]:
                row["detail"] = (row.get("detail") or "").replace("closed without a merge", "")
        with mock.patch.object(sb, "claim_union_note", mutant):
            with self.assertRaises(AssertionError):
                self.test_m2_gates_says_when_a_sibling_was_closed_without_a_merge()

    def test_m3_plan_peers_reads_every_page_up_to_the_bound_and_refuses_beyond_it(self):
        self.body("S1 S2 S3 U1")
        filler = [dict(number=1000 + n, state="open", merged_at=None, body="no plan") for n in range(100 * 2)]
        self.assertIsNone(self.refusal([("open", "S1")], pages=filler))      # 201 pull requests: all pages read
        # the peer on page 2 is read: it is open, so this is not the ask's last merge
        first = [dict(number=1000 + n, state="open", merged_at=None, body="no plan") for n in range(100)]
        self.body("S1")
        self.assertIsNone(self.refusal([], pages=first[:99] + [dict(number=2000, state="open", merged_at=None, body="PLAN: acme/app#7\nCLAIMS: S2")]))
        many = [dict(number=3000 + n, state="open", merged_at=None, body="no plan") for n in range(100 * sb.PEER_PAGES)]
        why = self.refusal([], pages=many)
        self.assertIn("too many pull requests to judge", why)

    def test_m3_a_mutant_that_reads_the_first_page_only_fails(self):
        def clause():
            self.body("S1")
            self.assertIsNone(self.refusal([], pages=[dict(number=2000 + n, state="open", merged_at=None, body="no plan") for n in range(99)]
                                           + [dict(number=2999, state="open", merged_at=None, body="PLAN: acme/app#7\nCLAIMS: S2")]))
            self.assertIn("too many pull requests to judge", self.refusal([], pages=[dict(number=4000 + n, state="open", merged_at=None, body="no plan") for n in range(100 * sb.PEER_PAGES)]))
        clause()
        real = sb.PEER_PAGES
        with mock.patch.object(sb, "PEER_PAGES", 1):
            with self.assertRaises(AssertionError):
                clause()

    def unjudged(self, how, claims):
        """claim_union_refusal when the context cannot be read (how=raise) or its plan is not `pass` (how=fail)."""
        self.body(claims)
        real = sb._ledger_context
        def ctx(*a, **k):
            if how == "raise":
                raise RuntimeError("boom")
            got = real(*a, **k)
            got.plan = dict(got.plan, result="fail")
            return got
        with mock.patch.object(sb, "_ledger_context", ctx):
            return sb.claim_union_refusal(types.SimpleNamespace(pr=self.PR), self.route, self.world.clock.now)

    def test_m2_an_unreadable_or_not_pass_plan_refuses_a_claiming_pull_request_and_passes_one_without(self):
        for how, why in (("raise", "the plan could not be read"), ("fail", "the plan check is not pass")):
            got = self.unjudged(how, "S1")
            self.assertIn("claim union could not be judged: " + why, got or "", how)
            self.assertIsNone(self.unjudged(how, None), how)

    def test_m2_a_mutant_that_passes_a_claiming_pull_request_on_those_paths_fails(self):
        with mock.patch.object(sb, "_unjudged", lambda *a, **k: None):
            with self.assertRaises(AssertionError):
                self.test_m2_an_unreadable_or_not_pass_plan_refuses_a_claiming_pull_request_and_passes_one_without()

    def test_m4_a_list_error_refuses_a_pull_request_with_a_claim_line_and_passes_one_without(self):
        self.body("S1")
        why = self.refusal([], failing=True)
        self.assertIn("claim union could not be read", why)
        self.body(None)
        self.assertIsNone(self.refusal([], failing=True))   # no claim line: it claims every per-PR scenario, so the union is covered (docs/switchboard.md)

    def waived_paths(self):
        """(name, callable returning the refusal) for each path that refuses a claiming last PR before the union is judged."""
        many = [dict(number=4000 + n, state="open", merged_at=None, body="no plan") for n in range(100 * sb.PEER_PAGES)]
        return [("unknown sibling", lambda: self.refusal([("merged", "S2 U1 S3")], record=False), "no recorded claim"),
                ("list error", lambda: self.refusal([], failing=True), "could not be read"),
                ("too many pull requests", lambda: self.refusal([], pages=many), "too many pull requests to judge"),
                ("record failure", lambda: self.record_failing(), "could not be recorded")]

    def record_failing(self):
        with mock.patch.object(sb, "record_claim", mock.Mock(side_effect=OSError("disk full"))):
            return self.refusal([])

    def waiver_clause(self):
        for name, call, text in self.waived_paths():
            self.body("S1")
            why = call()
            self.assertIn(text, why or "", name)
            self.assertIn("waive %s --gates CU" % self.PR, why, name)       # the refusal names the waiver
        self.assertEqual(self.waive("cos", "CU")[0], 0)
        for name, call, text in self.waived_paths():
            self.body("S1")
            self.assertIsNone(call(), name)                                  # a head-bound waiver lets it through
        audit = (self.world.state / "audit.jsonl").read_text() if (self.world.state / "audit.jsonl").exists() else ""
        for what in ("unknown sibling", "list error", "too many pull requests", "the claim could not be recorded"):
            self.assertIn(what, audit)

    def test_h1_every_refusal_of_a_claiming_pull_request_names_the_waiver_and_a_head_bound_waiver_passes_it(self):
        self.waiver_clause()

    def test_h1_a_waiver_for_another_head_passes_none_of_them(self):
        self.waive("cos", "CU")
        self.pr["headRefOid"] = "f" * 40
        for name, call, text in self.waived_paths():
            self.body("S1")
            self.assertIn(text, call() or "", name)

    def test_h1_a_mutant_that_consults_the_waiver_after_the_refusal_fails(self):
        self.waiver_clause()
        with mock.patch.object(sb, "_cu_waived", lambda *a, **k: False):
            with self.assertRaises(AssertionError):
                self.waiver_clause()

    def test_h2_rerunning_the_gate_on_a_merged_pull_request_after_a_body_edit_moves_nothing(self):
        self.body("S1")
        self.refusal([])                                   # recorded while open
        self.body("S1 S2 S3 U1")
        self.pr["state"] = "MERGED"
        self.refusal([])
        self.assertEqual([e["claim_text"] for e in self.ledger() if e["kind"] == "claim" and e["pr"] == self.PR], ["S1"])

    def test_h2_a_closed_or_merged_pull_request_with_no_claim_line_is_not_recorded(self):
        for state in ("CLOSED", "MERGED"):
            self.body("S1")
            self.pr["state"] = state
            why = self.refusal([])
            self.assertIn("not open", why or "", state)
            self.assertEqual([e for e in self.ledger() if e["kind"] == "claim" and e["pr"] == self.PR], [], state)

    def record_at(self, number, claim, offset):
        """A claim line for sibling #number stamped `offset` seconds from now (the sibling's merge is 1000 seconds from now)."""
        sb.plan_ledger.append_checked(self.world.state, self.world.clock.now() + offset, lambda have, seq: {"kind": "claim", "pr": "acme/app#%d" % number, "head": "a" * 40, "claim_text": claim})

    def test_h2_a_merged_sibling_reads_the_claim_in_force_at_its_merge_not_a_later_line(self):
        entries = [{"kind": "claim", "pr": "a#1", "claim_text": "S1", "ts": 10}, {"kind": "claim", "pr": "a#1", "claim_text": "S1 S2", "ts": 20}]
        self.assertEqual(sb.plan_ledger.recorded_claim(entries, "a#1", at=15), (True, "S1"))
        self.assertEqual(sb.plan_ledger.recorded_claim(entries, "a#1", at=20), (True, "S1 S2"))
        self.assertEqual(sb.plan_ledger.recorded_claim(entries, "a#1", at=5), (False, None))
        self.assertEqual(sb.plan_ledger.recorded_claim(entries[:1] + [{"kind": "claim", "pr": "a#1", "claim_text": "S1"}], "a#1", at=15), (False, None))   # no usable timestamp
        self.body("S1")
        self.record_at(100, "S2 U1 S3", 500)               # in force at the merge
        self.record_at(100, "S2 U1", 2000)                 # a later NARROWER line, after the merge: the union does not narrow
        self.assertIsNone(self.refusal([("merged", "S2 U1")], record=False))

    def test_h2_a_broad_line_recorded_while_open_then_narrowed_before_the_merge_refuses(self):
        self.body("S2 U1")
        self.record_at(100, None, 100)                     # recorded by an early gate run: no claim line, it claims every scenario
        self.record_at(100, "S1", 200)                     # narrowed, then merged: its own proof gate counted only S1
        why = self.refusal([("merged", "S1")], record=False)
        self.assertIn("S3", why or "")

    def test_h2_a_later_broader_line_after_the_merge_does_not_move_the_union(self):
        self.body("S2 U1")
        self.record_at(100, "S1", 500)
        self.record_at(100, "S1 S2 S3 U1", 2000)           # a broader edit recorded after the merge
        self.assertIn("S3", self.refusal([("merged", "S1")], record=False) or "")

    def test_h2_a_merged_sibling_with_no_usable_timestamp_or_merge_time_is_refused_as_unknown(self):
        self.body("S1")
        self.record_at(100, "S2 U1 S3", 500)
        self.assertIsNone(self.refusal([("merged", "S2 U1")], record=False))
        self.assertIn("no recorded claim", self.refusal([("merged", "S2 U1")], record=False, merged_after=-100) or "")   # every line is after the merge

    def test_h2_a_mutant_where_the_first_or_the_newest_line_wins_fails(self):
        real = sb.plan_ledger.recorded_claim
        def clause():
            self.test_h2_a_merged_sibling_reads_the_claim_in_force_at_its_merge_not_a_later_line()
            self.test_h2_a_broad_line_recorded_while_open_then_narrowed_before_the_merge_refuses()
            self.test_h2_a_later_broader_line_after_the_merge_does_not_move_the_union()
        clause()
        first = lambda e, p, first=False, at=None: real(e, p, first=True)
        newest = lambda e, p, first=False, at=None: real(e, p)
        for name, mutant in (("first line wins", first), ("newest line wins regardless of merged_at", newest)):
            with mock.patch.object(sb.plan_ledger, "recorded_claim", mutant):
                with self.assertRaises(AssertionError, msg=name):
                    clause()

    def test_h2_a_mutant_that_records_a_merged_pull_request_fails(self):
        self.test_h2_a_closed_or_merged_pull_request_with_no_claim_line_is_not_recorded()
        real = sb.record_claim
        def mutant(ctx, now):
            ctx.facts = dict(ctx.facts, state="open")
            return real(ctx, now)
        with mock.patch.object(sb, "record_claim", mutant):
            with self.assertRaises(AssertionError):
                self.test_h2_a_closed_or_merged_pull_request_with_no_claim_line_is_not_recorded()

    def test_mb_an_unjudged_claiming_pull_request_is_refused_naming_the_waiver_and_a_waiver_passes_it(self):
        for how in ("raise", "fail"):
            self.assertIn("waive %s --gates CU" % self.PR, self.unjudged(how, "S1") or "", how)
        self.assertEqual(self.waive("cos", "CU")[0], 0)
        for how in ("raise", "fail"):
            self.assertIsNone(self.unjudged(how, "S1"), how)
            self.assertIsNone(self.unjudged(how, None), how)

    def test_l2_a_huge_claims_line_is_stored_clipped_and_a_mutant_that_stores_it_whole_fails(self):
        def clause():
            line = sb.load_plan_ledger().claim_line(self.PR, "a" * 40, "PLAN: acme/app#7\nCLAIMS: " + "S1 " * 100000)
            self.assertLessEqual(len(line["claim_text"]), 1000)
            self.assertEqual(sb.plan_ledger.claim_line(self.PR, "a" * 40, "PLAN: acme/app#7\nCLAIMS: S1 S2")["claim_text"], "S1 S2")
        clause()
        with mock.patch.object(sb.load_plan_ledger(), "CLAIM_TEXT_LIMIT", 10 ** 9):
            with self.assertRaises(AssertionError):
                clause()

    def test_s5_a_mutant_that_ignores_the_union_fails_the_clause_tests(self):
        ledger = sb.load_plan_ledger()
        real = ledger.claim_union
        def clause():
            self.test_s3_the_last_merge_is_refused_naming_the_uncovered_scenario_and_a_third_claiming_it_allows()
            self.test_s2_two_prs_claiming_s1_and_s2_of_three_leave_s3_and_the_union_is_pure()
        clause()
        mutant = lambda scenarios, this_body, others: (True, [], True)
        with mock.patch.object(ledger, "claim_union", mutant):
            with self.assertRaises(AssertionError):
                clause()
        self.assertIs(ledger.claim_union, real)

    def test_s6_the_planning_skill_and_the_plan_template_say_every_scenario_must_be_claimed(self):
        sentence = "every per-pull-request scenario must be claimed by some pull request"
        docs = [REPO / "skills" / "fleet-planning" / "SKILL.md", REPO / "docs" / "plan-template.md"]
        self.assertEqual(sum(sentence in " ".join(d.read_text().split()) for d in docs), 2)


class TestCiRecordCarry(LedgerBase):
    """#1217: the CI-verdict recording step (`gates ci-record`, and the daemon pass through the same `ci_record_core`) carries the proofs the #1213 rule allows, one `carried` line each.
    Fakes only: GitHub's compare, commit and default-branch reads are served here."""

    NEW = LEDGER_NEW_HEAD
    API = "repos/acme/app"

    def setUp(self):
        super().setUp()
        self.changed = ["bin/other.py"]
        self.status = "ahead"
        self.parents = ["p" * 40, "q" * 40]
        self.reads = []
        self.pr["headRefOid"] = LEDGER_HEAD

    def route(self, argv, **kwargs):
        if argv[0] == FAKE_GH and argv[1] == "api" and (argv[2].endswith("/merge") or re.search(r"/(pulls/\d+|branches/main)$", argv[2])):
            return super().route(argv, **kwargs)   # the freshness read of the merge ref (#2091) is not one of the reads these tests count
        if argv[0] == FAKE_GH and argv[1] == "api" and argv[2].startswith(self.API) and not argv[2].endswith("/issues/7") and "/comments" not in argv[2]:
            path = argv[2]
            self.reads.append(path)
            if "/compare/%s...%s" % ("a" * 40, self.NEW) in path:
                body = {"status": self.status, "files": [{"filename": f} for f in self.changed]}
            elif path.endswith("/commits/%s" % self.NEW):
                body = {"parents": [{"sha": x} for x in self.parents]}
            elif path.endswith("/check-runs"):
                body = {"check_runs": [{"status": "completed", "conclusion": "success"}]}
            elif path == self.API:
                body = {"default_branch": "main"}
            elif "/compare/main..." in path:
                body = {"status": "behind"}
            elif "/actions/runs" in path:
                body = {"workflow_runs": [{"id": 1, "head_sha": self.pr["headRefOid"], "status": "completed", "conclusion": "success",
                                           "pull_requests": [{"number": n, "base": {"sha": self.run_base}} for n in (9, 11)]}]}
            elif "/git/ref/heads/" in path:
                body = {"object": {"sha": "t" * 40}}
            elif path.endswith("..." + "t" * 40):
                body = {"ahead_by": 3}
            else:
                return subprocess.CompletedProcess(argv, 1, "", "gh: Not Found (HTTP 404)")
            return subprocess.CompletedProcess(argv, 0, json.dumps(body), "")
        return super().route(argv, **kwargs)

    def proofs(self, files=("src/widget.py",)):
        more = [x for f in files for x in ("--file", f)]
        self.assertEqual(self.prove("coder", "S2", *more)[0], 0)
        self.assertEqual(self.prove("coder", "S3", *more)[0], 0)
        self.assertEqual(self.verdict("tst", "S2", "tester", "pass", *more)[0], 0)

    def step(self, green=True):
        self.pr["headRefOid"] = self.NEW
        self.pr["statusCheckRollup"] = [{"conclusion": "SUCCESS" if green else "FAILURE", "status": "COMPLETED"}]
        return self.run_as(None, "gates", "ci-record", self.PR)

    def carried(self):
        return [e for e in self.ledger() if e["kind"] == "carried"]

    def ledger_bytes(self):
        return (self.world.state / "plan-ledger.jsonl").read_text()

    def test_S1_a_merge_of_main_carries_one_line_per_proof_through_the_real_step(self):
        self.proofs()
        code, out, err = self.step()
        self.assertEqual(code, 0, err)
        lines = self.carried()
        self.assertEqual(len(lines), 3)
        self.assertEqual({(c["old_head"], c["new_head"]) for c in lines}, {(LEDGER_HEAD, self.NEW)})
        self.assertEqual(sorted(c["scenario"] for c in lines), ["S2", "S2", "S3"])
        self.assertEqual(out.count("carried proof #"), 3)

    def test_a_stale_run_carries_nothing_and_prints_the_stale_line(self):   # #1755; the control is test_S1 above (the default run_base is the tip: one carried line per proof)
        self.run_base = "s" * 40
        self.proofs()
        before = self.ledger_bytes()
        code, out, err = self.step()
        self.assertEqual(code, 2, "a stale run carries no proof: exit code: " + err)   # the step records nothing for a stale run and exits 2
        self.assertEqual(self.carried(), [], "a stale run carries no proof: carried lines")
        self.assertIn("commits behind", out + err, "the stale line is printed: the count")
        self.assertIn("close and reopen the pull request for a fresh run", out + err, "the stale line is printed: the way to a fresh run")
        self.assertEqual(self.ledger_bytes(), before, "the ledger bytes are unchanged")

    def test_S2_a_tests_and_documentation_only_head_carries(self):
        self.proofs(files=("src/widget.py",))
        self.parents = ["p" * 40]
        self.changed = ["docs/a.md", "bin/test-widget"]
        self.assertEqual(self.step()[0], 0)
        self.assertEqual(len(self.carried()), 3)
        self.assertEqual({c["facts"]["difference"] for c in self.carried()}, {"tests and documentation only"})

    def refused_case(self, name):
        if name == "touched":
            self.proofs()
            self.changed = ["src/widget.py"]
        elif name == "ci":
            self.proofs()
        elif name == "code":
            self.proofs()
            self.parents = ["p" * 40]
        else:
            self.proofs(files=())
        return self.step(green=(name != "ci"))

    def test_S3_each_refusal_carries_nothing_and_prints_one_reason_line_per_proof(self):
        for name, reason in (("touched", "touches a file the proof names"), ("ci", "CI is not green"), ("code", "code outside a merge"), ("nofile", "names no file")):
            with self.subTest(case=name):
                self.tearDown()
                self.setUp()
                code, out, err = self.refused_case(name)
                self.assertEqual(self.carried(), [])
                text = out + err
                self.assertEqual([l for l in text.splitlines() if l.startswith("not carried")].count(None), 0)
                reasons = [l for l in text.splitlines() if l.startswith("not carried") and reason in l]
                self.assertEqual(len(reasons), 3, text)

    def test_S4_and_U2_a_second_run_writes_nothing_and_the_ledger_bytes_are_unchanged(self):
        self.proofs()
        self.step()
        first = self.ledger_bytes()
        self.assertEqual(len(self.carried()), 3)
        self.assertEqual(self.step()[0], 0)
        self.assertEqual(self.ledger_bytes(), first)
        self.assertEqual(len(self.carried()), 3)

    def test_S5_original_proof_rows_and_ci_verdicts_equal_the_baseline_apart_from_carried_lines(self):
        self.proofs()
        before = [l for l in self.ledger_bytes().splitlines()]
        self.step()
        rest = [json.loads(l) for l in self.ledger_bytes().splitlines() if '"kind": "carried"' not in l]
        self.assertEqual([l for l in self.ledger_bytes().splitlines() if '"kind": "carried"' not in l][:len(before)], before)
        ci = [(e["kind"], e["scenario"], e["head"], e["by"]) for e in rest[len(before):]]
        for kind in ("proof", "verdict"):
            for scenario in ("S1", "U1"):
                self.assertIn((kind, scenario, self.NEW, sb.plan_ledger.CI_RECORDER), ci)   # each required entry present, no more asked of the set
        self.assertTrue(all(e[3] == sb.plan_ledger.CI_RECORDER and e[2] == self.NEW for e in ci), ci)

    def test_U1_the_step_decides_as_the_rule_does_on_six_combinations(self):
        combos = [(["src/widget.py"], True, True), (["bin/o.py"], False, True), (["bin/o.py"], True, False),
                  (["bin/o.py"], True, True), (["docs/a.md"], False, True), (["docs/a.md"], False, False)]
        for files, merge, ci in combos:
            with self.subTest(files=files, merge=merge, ci=ci):
                self.tearDown()
                self.setUp()
                self.proofs()
                self.changed = files
                self.parents = ["p" * 40, "q" * 40] if merge else ["p" * 40]
                self.step(green=ci)
                row = {"files": ["src/widget.py"]}
                wanted = sb.plan_ledger.carry_decision(row, "tester", files, merge, ci)[0] == "carry"
                self.assertEqual(len(self.carried()), 3 if wanted else 0)

    def test_the_carry_line_of_another_plan_hash_is_no_evidence(self):
        self.proofs()
        self.step()
        entries, _ = sb.plan_ledger.read_ledger(self.world.state)
        self.assertEqual(len(sb.plan_ledger.carried_seqs(entries, self.PR, self.NEW, sb.plan_check.plan_hash(LEDGER_PLAN))), 3)
        self.assertEqual(sb.plan_ledger.carried_seqs(entries, self.PR, self.NEW, "sha256:" + "0" * 64), {})
        code, report, err = self.gates()
        s2 = next(s for s in report["scenarios"] if s["id"] == "S2")
        self.assertTrue(s2["carried"])

    def test_mutant_that_drops_the_plan_hash_check_of_a_carried_row_fails(self):
        self.proofs()
        self.step()
        real = sb.plan_ledger.carried_seqs
        with mock.patch.object(sb.plan_ledger, "carried_seqs", lambda e, pr, head, plan_hash=None: real(e, pr, head)):
            with self.assertRaises(AssertionError):
                self.test_the_carry_line_of_another_plan_hash_is_no_evidence()

    def no_state_core(self, quiet=True):
        import types
        facts = sb.pr_facts_from({"state": "OPEN", "headRefOid": "a" * 40, "statusCheckRollup": [{"conclusion": "SUCCESS", "status": "COMPLETED"}]})
        ctx = types.SimpleNamespace(unreadable=None, facts=facts, plan={"result": "pass", "scenarios_parsed": [], "plan_hash": "h"}, plan_problem=None, engine=None, pr=1, config={}, repo="o/r")
        return sb.ci_record_core(ctx, lambda: 0, quiet=quiet)

    def test_1217_ci_record_core_with_a_ctx_lacking_state_does_not_raise_and_carries_nothing(self):
        got = self.no_state_core()
        self.assertEqual([d["reason"] for d in got["carry"]], ["no ledger state: nothing to carry"])
        self.assertTrue(all(d["proof"] is None for d in got["carry"]))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), mock.patch.object(sb, "_gates_audit", lambda *a, **k: None):
            self.no_state_core(quiet=False)
        self.assertIn("no ledger state: nothing to carry", buf.getvalue())
        audits = []
        ns = __import__('types').SimpleNamespace(facts={}, plan={}, pr=1, engine=object())
        with mock.patch.object(sb, "_gates_audit", lambda *a, **k: audits.append(a)):
            self.assertEqual(sb.carry_at_green(ns, lambda: 0)[0]["reason"], "no ledger state: nothing to carry")
        self.assertEqual(len(audits), 1)

    def test_1217_mutant_the_no_state_guard_removed_fails_the_no_state_test(self):
        real = sb.carry_at_green
        src = inspect.getsource(real).replace('getattr(ctx, "state", None) is None', "False")
        ns = dict(vars(sb))
        exec(src, ns)
        with mock.patch.object(sb, "carry_at_green", ns["carry_at_green"]):
            with self.assertRaises((AssertionError, AttributeError)):
                self.test_1217_ci_record_core_with_a_ctx_lacking_state_does_not_raise_and_carries_nothing()

    def test_1217_mutant_the_silent_empty_guard_fails_the_no_state_test(self):
        real = sb.carry_at_green
        src = inspect.getsource(real).replace("return [{\"proof\": None, \"scenario\": None, \"verdict\": \"refuse\", \"reason\": NO_STATE_REASON, \"noted\": True}]", "return []")
        self.assertNotEqual(src, inspect.getsource(real))
        ns = dict(vars(sb))
        exec(src, ns)
        with mock.patch.object(sb, "carry_at_green", ns["carry_at_green"]):
            with self.assertRaises((AssertionError, KeyError)):
                self.test_1217_ci_record_core_with_a_ctx_lacking_state_does_not_raise_and_carries_nothing()

    def test_S6_mutant_that_skips_the_ci_check_fails_a_test(self):
        real = sb.plan_ledger.carry_decision
        with mock.patch.object(sb.plan_ledger, "carry_decision", lambda row, ev, files, merge, ci: real(row, ev, files, merge, True)):
            with self.assertRaises(AssertionError):
                self.refused_case("ci")
                self.assertEqual(self.carried(), [])

    def test_S6_mutant_that_carries_twice_fails_a_test(self):
        real = sb.plan_ledger.append_checked

        def twice(state, now, build):   # the carry is now written through append_checked (#1217 M1)
            first = real(state, now, build)
            if first.get("kind") == "carried":
                real(state, now, lambda have, seq: dict(first))
            return first
        with mock.patch.object(sb.plan_ledger, "append_checked", twice):
            with self.assertRaises(AssertionError):
                self.test_S4_and_U2_a_second_run_writes_nothing_and_the_ledger_bytes_are_unchanged()

    def test_M1_two_writers_racing_between_the_read_and_the_append_leave_one_carried_line(self):
        self.proofs()
        real = sb.plan_ledger.append_checked
        state = {"raced": False}

        def racing(st, now, build):   # a second writer gets in first, once, as it could between a read and an append
            if not state["raced"]:
                state["raced"] = True
                self.step()
            return real(st, now, build)
        with mock.patch.object(sb.plan_ledger, "append_checked", racing):
            self.step()
        self.assertEqual(len(self.carried()), 3)
        self.assertEqual(len({(c["proof"], c["old_head"], c["new_head"]) for c in self.carried()}), 3)

    def test_M1_mutant_that_appends_outside_the_lock_fails(self):
        real_checked, real_entry = sb.plan_ledger.append_checked, sb.plan_ledger.append_entry

        def outside(st, now, build):   # the decision is not re-made under the lock
            return real_entry(st, build([], 0), now)
        with mock.patch.object(sb.plan_ledger, "append_checked", outside):
            with self.assertRaises(AssertionError):
                self.test_M1_two_writers_racing_between_the_read_and_the_append_leave_one_carried_line()

    def no_ci_scenario(self):
        plan = LEDGER_PLAN
        return plan

    def test_M2_a_plan_with_proofs_and_no_ci_scenario_carries_at_a_green_head(self):
        self.proofs()
        real = sb.ci_record_core

        def no_ci(ctx, now, quiet=False):
            ctx.plan = dict(ctx.plan, scenarios_parsed=[x for x in ctx.plan["scenarios_parsed"] if x.get("evaluator") != "ci"])
            return real(ctx, now, quiet)
        with mock.patch.object(sb, "ci_record_core", no_ci):
            code, out, err = self.step()
        self.assertEqual(code, 0, err)
        self.assertIn("no per-PR scenario that names `ci`", out)
        self.assertEqual(len(self.carried()), 3)
        self.assertEqual(out.count("carried proof #"), 3)

    def test_M2_mutant_that_carries_after_the_early_return_fails(self):
        real = sb.carry_at_green

        def late(ctx, now, get=None, green=True):
            if not [x for x in ctx.plan["scenarios_parsed"] if x.get("evaluator") == "ci"]:
                return []
            return real(ctx, now, get, green)
        with mock.patch.object(sb, "carry_at_green", late):
            with self.assertRaises(AssertionError):
                self.test_M2_a_plan_with_proofs_and_no_ci_scenario_carries_at_a_green_head()

    def refusal_text(self, out, err):
        return [l for l in (out + err).splitlines() if l.startswith("not carried")]

    def test_M3_a_compare_of_300_files_is_refused_as_too_large(self):
        self.proofs()
        self.changed = ["f%d.py" % n for n in range(300)]
        code, out, err = self.step()
        self.assertEqual(self.carried(), [])
        self.assertIn(sb.CARRY_TOO_LARGE, "\n".join(self.refusal_text(out, err)))

    def test_M3_a_compare_flagged_truncated_is_refused_too(self):
        self.proofs()
        with self.assertRaises(sb.CarryRefused):
            sb.carry_head_facts(lambda path: {"status": "ahead", "files": [], "truncated": True}, "acme/app", "a" * 40, self.NEW)

    def not_a_descendant(self, status):
        self.proofs()
        self.status = status
        code, out, err = self.step()
        self.assertEqual(self.carried(), [])
        self.assertIn(sb.CARRY_NOT_DESCENDANT % status, "\n".join(self.refusal_text(out, err)))

    def test_M3_a_head_that_is_not_a_descendant_is_refused(self):
        for status in ("diverged", "behind"):
            with self.subTest(status=status):
                self.tearDown()
                self.setUp()
                self.not_a_descendant(status)

    def test_M3_ahead_with_few_files_carries_and_identical_too(self):
        for status in ("ahead", "identical"):
            self.tearDown()
            self.setUp()
            self.proofs()
            self.status = status
            self.assertEqual(self.step()[0], 0)
            self.assertEqual(len(self.carried()), 3)

    def test_M3_mutant_without_the_cap_guard_fails(self):
        real = sb.CARRY_COMPARE_FILE_CAP
        with mock.patch.object(sb, "CARRY_COMPARE_FILE_CAP", 10 ** 9):
            with self.assertRaises(AssertionError):
                self.test_M3_a_compare_of_300_files_is_refused_as_too_large()
        self.assertEqual(sb.CARRY_COMPARE_FILE_CAP, real)

    def test_M3_mutant_without_the_descendant_guard_fails(self):
        real = sb.carry_head_facts

        def lax(get, repo, old, new):
            return real(lambda path: dict(get(path), status="ahead") if "/compare/%s...%s" % (old, new) in path else get(path), repo, old, new)
        with mock.patch.object(sb, "carry_head_facts", lax):
            with self.assertRaises(AssertionError):
                self.not_a_descendant("diverged")

    def test_M4_a_failed_read_writes_an_audit_line_naming_the_heads_and_the_read(self):
        self.proofs()
        self.parents = None
        calls = []
        real = sb._gates_audit
        with mock.patch.object(sb, "_gates_audit", lambda eng, ev, subj, det: (calls.append((ev, subj, det)), real(eng, ev, subj, det))[1]):
            orig = self.route
            self.route = lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "", "gh: boom") if argv[2:3] and "/commits/" in argv[2] else orig(argv, **kw)
            code, out, err = self.step()
        self.assertEqual(self.carried(), [])
        got = [c for c in calls if c[0] == "gate.ci_record_carry"]
        self.assertEqual(len(got), 1, calls)
        self.assertEqual((got[0][1], got[0][2]["old_head"], got[0][2]["new_head"]), (self.PR, LEDGER_HEAD, self.NEW))
        self.assertIn("commits", got[0][2]["read"])

    def test_the_daemon_recording_and_the_command_share_the_one_call(self):
        text = SWITCHBOARD.read_text(encoding="utf-8")
        self.assertEqual(text.count("carry_at_green(ctx, now)"), 1)
        self.assertEqual(text.count("got = ci_record_core("), 2)   # the command and the daemon pass: the only two writers of the `ci` verdicts at a head

    def test_S7_the_documentation_names_the_step_and_the_line(self):
        text = (REPO / "docs" / "switchboard.md").read_text()
        start = text.index("## A proof carries to a new head")
        section = text[start:text.index("\n## ", start + 5)]
        self.assertEqual(section.count("`gates ci-record`"), 1)
        self.assertIn("one line each", section)
        self.assertIn("`carried`", section)


class TestAskIssueSubject(unittest.TestCase):
    """#1130: `prove`, `verdict` and `gates` accept an ASK ISSUE as the subject, bound to the hash of the plan comment on it. Fakes only."""

    REPO, ASK, PR = "acme-org/widget-service", "acme-org/widget-service#1130", "acme-org/widget-service#9"
    HEAD = "d" * 40
    SCEN = [{"id": "S1", "evaluator": "reviewer", "proof": "test", "claim": "pr"}, {"id": "S2", "evaluator": "reviewer", "proof": "test", "claim": "pr"},
            {"id": "S3", "evaluator": "reviewer", "proof": "test", "claim": "pr"}]

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.state = Path(self.dir)
        self.hash = "sha256:" + "1" * 64
        self.has_plan = True
        self.pr_readable = False
        self.caller = "coder1"
        self.pages = {"repos/%s/issues/1130/comments?per_page=100&page=1" % self.REPO: [{"id": 5, "created_at": "2026-01-01", "body": "## Plan (scenarios): x\n"}]}
        self.issue = {"user": {"login": "human"}, "body": "## Intent\nreport it\nDone when: reported\n", "state": "open", "parent_issue_url": "https://api.github.com/repos/acme-org/widget-service/issues/1000",
                      "labels": []}
        self.reviewers = ["rev1"]

    def api(self, path, repo=None):
        if path == "repos/%s/issues/1130" % self.REPO:
            return self.issue
        if path.startswith("repos/other-org/gadget/issues/7"):
            return dict(self.issue) if "/comments" not in path else []
        if path == "repos/%s/issues/9" % self.REPO:
            return {"pull_request": {"url": "x"}, "user": {"login": "a"}}
        if "/comments" in path and not self.has_plan:
            return []
        if path in self.pages:
            return self.pages[path]
        raise sb.IntentError("not_found", path)

    def plan(self):
        return {"result": "pass", "defects": [], "scenarios_parsed": self.SCEN, "plan_hash": getattr(self, "stale_hash", None) or self.hash, "text": "", "source": "comment 5"}

    def now(self):
        return 1_000_000

    def entries(self):
        return sb.plan_ledger.read_ledger(self.state)[0]

    def run_cmd(self, command, subject=None, **kw):
        """(exit or None, refusal text or None, stdout, stderr)."""
        args = types.SimpleNamespace(pr=subject or self.ASK, plan=None, ask=None, head=None, scenario=["S1"], all_scenarios=False, evaluator="reviewer",
                                     result="pass", evidence="ran it", command=None, json=False, rest=[], all_gates=False)
        for k, v in kw.items():
            setattr(args, k, v)
        engine = types.SimpleNamespace(intents=types.SimpleNamespace(_api=self.api), audit=None, actor="t", herdr=None, v2=None,
                                       discover=lambda now: types.SimpleNamespace(agents={}), now=lambda: 1.0)
        config = {"intent_repo": self.REPO, "plan_evaluators": {"reviewer": self.reviewers}}
        picture = ({"head": self.HEAD, "ci": "green"}, "PLAN: %s" % self.ASK, [], None) if self.pr_readable and subject == self.PR else (None, "", [], "no pull request found")
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sb, "build_engine", lambda *a, **k: (engine, self.state, config)), mock.patch.object(sb, "pr_picture", lambda *a: picture), \
                mock.patch.object(sb, "identify_caller", lambda *a: self.caller), mock.patch.object(sb, "checked_plan", lambda *a, **k: self.plan()), \
                mock.patch.object(sb, "launched_testers_for", lambda c, role="tester": ({}, {}, {})), mock.patch.object(sb, "read_open_overlap", lambda *a: None), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = getattr(sb, command)(args, None, self.now)
            except sb.LedgerCommandError as exc:
                return None, str(exc), out.getvalue(), err.getvalue()
        text = err.getvalue()
        if code == 2 and ("not recorded:" in text or "refused:" in text) and command != "cmd_gates_ask_close":
            # the wrapper turns a refusal into a final line on stderr and exit 2: same refusal, same shape as a raised one
            return None, text.strip(), out.getvalue(), text
        return code, None, out.getvalue(), err.getvalue()

    def prove(self, sid, **kw):
        self.caller = "coder1"
        return self.run_cmd("cmd_prove", scenario=[sid], **kw)

    def judge(self, sid, **kw):
        self.caller = "rev1"
        return self.run_cmd("cmd_verdict", scenario=sid, **kw)

    def record_all(self, ids=("S1", "S2", "S3")):
        for sid in ids:
            self.assertEqual(self.prove(sid)[0], sb.EXIT_OK)
            self.assertEqual(self.judge(sid)[0], sb.EXIT_OK, self.judge(sid))

    def test_s2_a_proof_and_a_verdict_on_an_issue_name_the_issue_and_the_plan_hash(self):
        self.assertEqual(self.prove("S1")[0], sb.EXIT_OK)
        self.assertEqual(self.judge("S1")[0], sb.EXIT_OK)
        rows = self.entries()
        self.assertEqual([(e["kind"], e["pr"], e["plan_hash"], e["head"]) for e in rows],
                         [("proof", self.ASK, self.hash, "1" * 40), ("verdict", self.ASK, self.hash, "1" * 40)])

    def test_s3_an_issue_with_no_plan_comment_is_refused_by_name_and_a_revised_plan_voids_the_record(self):
        self.has_plan = False
        for command in ("prove", "judge"):
            code, why, _, _ = getattr(self, command)("S1")
            self.assertIsNone(code)
            self.assertIn("has no plan comment", why)
        self.assertEqual(self.entries(), [])
        self.has_plan = True
        self.record_all(("S1",))
        self.hash = "sha256:" + "2" * 64
        out = self.run_cmd("cmd_gates")[2]
        self.assertIn("proof #1 void: plan changed", out)

    def test_s4_gates_on_the_issue_shows_the_scenarios_proven_and_judged(self):
        self.record_all()
        out = self.run_cmd("cmd_gates", json=True)[2]
        g1 = next(g for g in json.loads(out)["gates"] if g["gate"] == "G1")
        self.assertEqual(g1["status"], "ok")
        self.assertIn("3 of 3 claimed scenarios proven and judged", g1["detail"])

    def test_s5_the_closing_command_names_what_was_recorded_or_refuses_naming_the_unjudged_scenario(self):
        self.enterContext(mock.patch.object(sb, "unclaimed_verdict", lambda *a, **k: None))
        self.record_all(("S1", "S2"))
        self.assertEqual(self.prove("S3")[0], sb.EXIT_OK)
        code, why, out, err = self.run_cmd("cmd_gates_ask_close")
        self.assertEqual(code, sb.EXIT_ERROR)
        self.assertIn("not judged: S3", err)
        self.assertEqual(out, "")
        self.assertEqual(self.judge("S3")[0], sb.EXIT_OK)
        code, why, out, err = self.run_cmd("cmd_gates_ask_close")
        self.assertEqual(code, sb.EXIT_OK)
        self.assertIn("S1, S2, S3", out)

    def test_s6_mutant_that_records_on_a_pull_request_subject_only_fails(self):
        with mock.patch.object(sb, "ask_subject", lambda *a, **k: None):
            self.assertIsNone(self.prove("S1")[0])
        self.assertEqual(self.entries(), [])
        self.assertEqual(self.prove("S1")[0], sb.EXIT_OK)    # the real build records

    def test_s6_mutant_that_ignores_the_hash_keeps_a_record_valid_after_a_revised_plan(self):
        self.record_all(("S1",))
        self.hash = "sha256:" + "2" * 64        # the plan was revised; the mutant keeps binding to the hash it first read
        self.stale_hash = "sha256:" + "1" * 64
        out = self.run_cmd("cmd_gates")[2]
        self.assertNotIn("void", out)       # the mutant leaves the old proof valid: the void test above fails on it

    def test_s6_mutant_that_accepts_an_issue_with_no_plan_records_one(self):
        self.has_plan = False
        with mock.patch.object(sb, "ask_plan_comment", lambda *a: "x"):
            self.assertEqual(self.prove("S1")[0], sb.EXIT_OK)
        self.assertEqual(len(self.entries()), 1)    # the refusal test above fails on it

    def test_a_second_plan_looking_comment_refuses_prove_and_verdict_naming_both(self):
        self.pages = {"repos/%s/issues/1130/comments?per_page=100&page=1" % self.REPO: [
            {"id": 5, "created_at": "2026-01-01", "body": "## Plan (scenarios): x\n"}, {"id": 8, "created_at": "2026-01-02", "body": "## Plan (scenarios): y\n"}]}
        for command in ("prove", "judge"):
            code, why, _, _ = getattr(self, command)("S1")
            self.assertIsNone(code)
            self.assertIn("comment 8", why)
            self.assertIn("comment 5", why)
        self.assertEqual(self.entries(), [])

    def test_s6_mutant_ask_path_that_skips_the_second_plan_rule_records(self):
        self.pages = {"repos/%s/issues/1130/comments?per_page=100&page=1" % self.REPO: [
            {"id": 5, "created_at": "2026-01-01", "body": "## Plan (scenarios): x\n"}, {"id": 8, "created_at": "2026-01-02", "body": "## Plan (scenarios): y\n"}]}
        with mock.patch.object(sb, "second_plan_defects", lambda d: []):
            self.assertEqual(self.prove("S1")[0], sb.EXIT_OK)    # the refusal test above fails on it

    def refused_everywhere(self, needle):
        for command in ("prove", "judge"):
            code, why, _, _ = getattr(self, command)("S1")
            self.assertIsNone(code)
            self.assertIn(needle, why)
        code, why, _, _ = self.run_cmd("cmd_gates_ask_close")
        self.assertIsNone(code)
        self.assertIn(needle, why)
        self.assertEqual(self.entries(), [])

    def test_m1_a_closed_issue_is_refused(self):
        self.issue["state"] = "closed"
        self.refused_everywhere("is closed")

    def test_m1_an_issue_with_no_done_when_is_refused(self):
        self.issue["body"] = "## Intent\nreport it\n"
        self.refused_everywhere("no `## Intent`")
        self.issue["body"] = "just text"
        self.refused_everywhere("no `## Intent`")

    def test_m1_a_charter_is_refused_by_label_and_by_having_no_parent(self):
        self.issue["labels"] = [{"name": "someone:orchestrator"}]
        self.refused_everywhere("a charter (it carries")
        self.issue["labels"] = []
        del self.issue["parent_issue_url"]
        self.refused_everywhere("no parent issue")

    def test_m1_mutants_that_accept_each_case_record_one(self):
        for change, key in (({"state": "closed"}, "state"), ({"body": "## Intent\nx\n"}, "body"), ({"labels": [{"name": "u:orchestrator"}]}, "labels")):
            self.issue.update(change)
            with mock.patch.object(sb, "ask_refusal", lambda *a: None):
                self.assertEqual(self.prove("S1")[0], sb.EXIT_OK, key)
            self.assertEqual(len(self.entries()), 1)    # the refusal tests above fail on it
            self.setUp()

    def test_m2_the_author_of_the_ask_may_not_record_the_verdict_but_may_prove(self):
        self.reviewers = ["rev1", "human"]
        self.caller = "human"
        self.assertEqual(self.run_cmd("cmd_prove", scenario=["S1"])[0], sb.EXIT_OK)       # the author's step
        self.caller = "human"
        code, why, _, _ = self.run_cmd("cmd_verdict", scenario="S1")
        self.assertIsNone(code)
        self.assertIn("author of the ask", why)
        self.assertEqual([e["kind"] for e in self.entries()], ["proof"])

    def test_m2_the_author_alone_is_a_known_writer_so_another_agent_may_judge(self):
        self.assertEqual(self.judge("S1")[0], sb.EXIT_OK)    # no proof recorded yet: the ask's author is the known writer

    def test_m2_mutants_that_drop_the_author_fail_these_tests(self):
        real = sb.plan_ledger.known_writers
        with mock.patch.object(sb.plan_ledger, "known_writers", lambda entries, pr, senders=(): bool(real(entries, pr, ()))):
            code, why, _, _ = self.judge("S1")
        self.assertIsNone(code)          # the mutant refuses: "the author alone is a known writer" fails on it
        self.assertIn("no writer", why)
        self.reviewers = ["rev1", "human"]
        self.prove("S1")
        orig = sb.item_issue
        def no_author(*a):
            got = orig(*a)
            return dict(got, author=None)
        self.caller = "human"
        with mock.patch.object(sb, "item_issue", no_author):
            code, why = self.run_cmd("cmd_verdict", scenario="S1")[:2]
        self.assertEqual(code, sb.EXIT_OK, why)   # the mutant lets the author judge: the refusal test above fails on it

    def test_p1_every_subject_form_resolves_to_the_issue_or_is_refused_by_name(self):
        for form in ("acme-org/widget-service#1130",):
            self.assertEqual(self.prove("S1", subject=form)[0], sb.EXIT_OK)
        for form in ("1130", "#1130", "https://github.com/acme-org/widget-service/issues/1130"):
            for command in ("prove", "judge"):
                code, why, _, _ = getattr(self, command)("S1", subject=form)
                self.assertIsNone(code, form)
                self.assertTrue(why, form)
        self.assertEqual({e["pr"] for e in self.entries()}, {self.ASK})
        code, why, _, _ = self.prove("S1", subject="https://github.com/acme-org/widget-service/pull/9")
        self.assertNotIn("ask", (why or "").split("refused")[0])    # a pull request URL stays a pull request subject

    def test_p2_another_repositorys_issue_is_resolved_or_refused_by_name(self):
        code, why, _, _ = self.prove("S1", subject="other-org/gadget#7")
        self.assertTrue(code == sb.EXIT_OK or why)
        self.assertTrue(all(e["pr"] == "other-org/gadget#7" for e in self.entries()))

    def test_s7_the_docs_state_the_issue_subject_the_hash_binding_and_the_closing_rule(self):
        text = (Path(__file__).resolve().parent.parent / "docs" / "switchboard.md").read_text()
        section = text.split("## Ask issue as the subject", 1)[1].split("\n## ", 1)[0]
        for needle in ("plan comment", "plan hash", "gates ask-close"):
            self.assertIn(needle, section)

    def test_u1_a_pull_request_subject_behaves_as_before(self):
        self.pr_readable = True
        self.hash = "sha256:" + "1" * 64
        results = []
        self.caller = "coder1"
        results.append(self.run_cmd("cmd_prove", subject=self.PR)[:2])
        self.caller = "rev1"
        results.append(self.run_cmd("cmd_verdict", subject=self.PR, scenario="S1")[:2])      # a verdict on a PR with a known writer
        self.caller = "coder1"
        results.append(self.run_cmd("cmd_verdict", subject=self.PR, scenario="S1")[:2])       # the writer judging its own work
        results.append(self.run_cmd("cmd_prove", subject=self.PR, scenario=["S9"])[:2])      # an unknown scenario
        self.assertEqual(results[0][0], sb.EXIT_OK)
        self.assertEqual(results[1][0], sb.EXIT_OK)
        self.assertIn("refused", results[2][1])
        self.assertEqual(results[3][0], sb.EXIT_PARTIAL)
        self.assertEqual({e["head"] for e in self.entries()}, {self.HEAD})      # a pull request's record still names the head

    def test_u2_a_revised_plan_voids_the_old_record_and_a_new_record_counts(self):
        self.record_all(("S1",))
        self.hash = "sha256:" + "2" * 64
        self.assertEqual(self.prove("S1")[0], sb.EXIT_OK)
        report = json.loads(self.run_cmd("cmd_gates", json=True)[2])
        s1 = next(g for g in report["gates"] if g["gate"] == "G1")
        self.assertIn("S1", " ".join(s1["missing"]))
        proofs = [e for e in self.entries() if e["kind"] == "proof"]
        self.assertEqual([e["plan_hash"] for e in proofs], ["sha256:" + "1" * 64, "sha256:" + "2" * 64])

    def test_u3_no_refusal_writes_a_row(self):
        self.has_plan = False
        self.prove("S1"), self.judge("S1")
        self.has_plan = True
        self.prove("S9")                                   # an unknown scenario
        self.run_cmd("cmd_prove", scenario=["S1"], plan="acme-org/widget-service#5")   # another plan
        self.assertEqual(self.entries(), [])

    def same_number(self, as_pull_request):
        """Issue 9 and pull request 9 of one repository are ONE number: the read of `issues/9` answers as the issue or as the pull request (as GitHub does)."""
        plain = self.api
        self.nine = {"user": {"login": "human"}, "body": "## Intent\nreport it\nDone when: reported\n", "state": "open", "labels": [],
                     "parent_issue_url": "https://api.github.com/repos/acme-org/widget-service/issues/1000"}
        self.pages["repos/%s/issues/9/comments?per_page=100&page=1" % self.REPO] = [{"id": 6, "created_at": "2026-01-01", "body": "## Plan (scenarios): x\n"}]

        def api(path, repo=None):
            if path == "repos/%s/issues/9" % self.REPO:
                return dict(self.nine, pull_request={"url": "x"}) if as_pull_request[0] else self.nine
            return plain(path, repo)
        self.api = api

    def test_x1_a_pull_request_of_the_number_of_an_issue_is_refused_by_name_and_writes_nothing(self):
        self.same_number([True])
        code, why, out, err = self.prove("S1", subject=self.PR)          # as an ask: it is no ask, so no record binds to the plan comment of the number
        self.assertIsNone(code)
        self.assertNotIn("recorded #", out + err)
        self.assertEqual(self.entries(), [])
        code, why, out, err = self.run_cmd("cmd_item_prove", item=self.PR)    # as a work item: refused by name
        self.assertIsNone(code)
        self.assertEqual((why or "").count("is a pull request"), 1, why)
        self.assertEqual(self.entries(), [])

    def test_x2_a_verdict_on_issue_9_is_not_seen_by_pull_request_9(self):
        mode = [False]
        self.same_number(mode)
        self.assertEqual(self.prove("S1", subject=self.PR)[0], sb.EXIT_OK)
        self.assertEqual(self.judge("S1", subject=self.PR)[0], sb.EXIT_OK)
        self.assertEqual(len([e for e in self.entries() if e["kind"] == "verdict"]), 1)    # the issue sees 1
        mode[0] = True
        self.pr_readable = True
        report = json.loads(self.run_cmd("cmd_gates", subject=self.PR, json=True)[2])
        self.assertEqual(report["head"] if "head" in report else self.HEAD, self.HEAD)
        seen = [e for e in self.entries() if e["kind"] == "verdict" and e["head"] == self.HEAD]
        self.assertEqual(len(seen), 0)                                                       # the pull request sees 0
        g1 = next(g for g in report["gates"] if g["gate"] == "G1")
        self.assertIn("S1", " ".join(g1["missing"]))

    def test_x3_mutant_that_removes_the_pull_request_refusal_records_on_it(self):
        self.same_number([True])
        real = sb.item_issue

        def mutant(engine, repo, number):
            data = engine.intents._api("repos/%s/issues/%d" % (repo, number), repo)
            return real(types.SimpleNamespace(intents=types.SimpleNamespace(_api=lambda *a: {k: v for k, v in data.items() if k != "pull_request"})), repo, number)
        with mock.patch.object(sb, "item_issue", mutant):
            self.assertEqual(self.prove("S1", subject=self.PR)[0], sb.EXIT_OK)
        self.assertEqual(len(self.entries()), 1)       # test_x1 fails on it: it wants a refusal and 0 rows

    def test_x3_mutant_that_reads_an_issues_record_as_the_pull_requests_sees_one(self):
        mode = [False]
        self.same_number(mode)
        self.prove("S1", subject=self.PR), self.judge("S1", subject=self.PR)
        mode[0] = True
        self.pr_readable = True
        self.HEAD = sb.plan_ledger.ask_head(self.hash)     # the mutant: the pull request's head IS the issue's plan head, so the issue's record is read as its own
        report = json.loads(self.run_cmd("cmd_gates", subject=self.PR, json=True)[2])
        g1 = next(g for g in report["gates"] if g["gate"] == "G1")
        self.assertNotIn("S1", " ".join(g1["missing"]))   # test_x2 fails on it: it wants S1 missing


class TestClosedUnmergedFamily(LedgerBase):
    """#1347: the ask-close refusal, the bound and the waiver are members of ONE family with the merge refusal (`unclaimed_verdict`). Merge side through `claim_union_refusal`."""

    body = TestClaimUnionAtLastMerge.body
    record = TestClaimUnionAtLastMerge.record
    merged_iso = TestClaimUnionAtLastMerge.merged_iso
    refusal = TestClaimUnionAtLastMerge.refusal
    waive = TestClaimUnionAtLastMerge.waive

    def setUp(self):
        LedgerBase.setUp(self)
        self.world.add_agent("cos", fleet={"role": "chief-of-staff"})
        self.configure(evaluators={"reviewer": ["rev"], "tester": ["tst"], "owner": ["own"], "ci": ["cibot"]})
        self.peers = []

    def flag_every_closed(self):
        real = sb.unclaimed_verdict
        def mutant(args, ctx, runner, now, body=None):
            got = real(args, ctx, runner, now, body)
            closed = []
            if got is None:
                sb.plan_peers(ctx, runner, now, closed)
                if closed:
                    return ("uncovered scenarios: S3", None, ["S3"], [n for n, _ in closed])
            return got
        return mock.patch.object(sb, "unclaimed_verdict", mutant)

    def baseline(self):
        self.body(None)
        self.assertIsNone(self.refusal([("merged", None), ("closed", None)]))
        self.assertIsNone(self.refusal([("merged", None)], base=300))
        self.body("S1")
        self.assertIsNone(self.refusal([("merged", "S2 U1 S3"), ("closed", "S3")], base=400))
        self.assertIsNone(self.refusal([("merged", "S2 U1 S3")], base=500))

    def test_s6_u4_the_merge_gate_gives_the_baseline_for_no_claim_lines_and_full_coverage(self):
        self.baseline()

    def test_s6_u4_a_mutant_that_flags_every_ask_with_a_closed_pull_request_fails(self):
        with self.flag_every_closed():
            with self.assertRaises(AssertionError):
                self.baseline()

    def test_the_merge_refusal_names_the_unclaimed_scenario_and_the_closed_pull_request(self):
        self.body("S1")
        why = self.refusal([("merged", "S2 U1"), ("closed", "S3")])
        self.assertIn("S3", why or "")
        self.assertIn("#101", why or "")

    def test_the_merge_refusal_member_a_mutant_without_the_rule_fails(self):
        with mock.patch.object(sb, "unclaimed_verdict", lambda *a, **k: None):
            with self.assertRaises(AssertionError):
                self.test_the_merge_refusal_names_the_unclaimed_scenario_and_the_closed_pull_request()

    def second_read_fails(self):
        self.body("S1")
        real = sb.plan_peers
        def flaky(ctx, runner, now, closed=None):
            if closed is not None:
                raise RuntimeError("the second read failed")
            return real(ctx, runner, now, closed)
        with mock.patch.object(sb, "plan_peers", flaky):
            why = self.refusal([("merged", "S2 U1"), ("closed", "S3")])
        self.assertIn("S3", why or "")
        self.assertIn("the closed pull requests could not be read", why or "")

    def test_s11_a_failed_second_read_still_refuses_and_says_the_closed_pull_requests_could_not_be_read(self):
        self.second_read_fails()

    def test_s11_a_mutant_that_swallows_the_second_read_silently_is_caught(self):
        real = sb.plan_ledger.union_refusal
        with mock.patch.object(sb.plan_ledger, "union_refusal", lambda ref, unc, closed=(): real(ref, unc, closed or ())):
            with self.assertRaises(AssertionError):
                self.second_read_fails()

    def test_the_bound_refuses_naming_the_waiver_and_a_head_bound_waiver_passes_only_for_that_head(self):
        self.body("S1")
        many = [dict(number=3000 + n, state="open", merged_at=None, body="no plan") for n in range(100 * sb.PEER_PAGES)]
        why = self.refusal([], pages=many)
        self.assertIn("too many pull requests to judge", why or "")
        self.assertIn("--gates CU", why or "")
        sb.plan_ledger.append_checked(self.world.state, self.world.clock.now(), lambda have, seq: {"kind": "waiver", "pr": self.PR, "head": "e" * 40, "gates": ["CU"],
                                                                                                    "expires": self.world.clock.now() + 86400, "by": "cos", "result": "pass", "reason": "other head"})
        self.assertIn("too many pull requests to judge", self.refusal([], pages=many) or "")     # another head's waiver does not pass
        self.assertEqual(self.waive()[0], 0)
        self.assertIsNone(self.refusal([], pages=many))

    def test_the_bound_and_waiver_members_have_mutants_that_fail(self):
        with mock.patch.object(sb, "_cu_waived", lambda *a, **k: False):    # the waiver ignored
            with self.assertRaises(AssertionError):
                self.test_the_bound_refuses_naming_the_waiver_and_a_head_bound_waiver_passes_only_for_that_head()
        real = sb.plan_peers
        def unbounded(ctx, runner, now, closed=None):
            try:
                return real(ctx, runner, now, closed)
            except ValueError:
                return []
        with mock.patch.object(sb, "plan_peers", unbounded):    # the bound swallowed
            with self.assertRaises(AssertionError):
                self.test_the_bound_refuses_naming_the_waiver_and_a_head_bound_waiver_passes_only_for_that_head()


class TestClosedUnmergedAskClose(unittest.TestCase):
    """#1347: `gates ask-close` through the real command with fakes: the refusal, the baseline, the bound and the waiver. Borrows the fakes of TestAskIssueSubject (its own tests are not repeated)."""

    REPO, ASK, PR, HEAD, SCEN = (TestAskIssueSubject.REPO, TestAskIssueSubject.ASK, TestAskIssueSubject.PR, TestAskIssueSubject.HEAD, TestAskIssueSubject.SCEN)
    api, plan, now, entries, run_cmd, prove, judge, record_all = (TestAskIssueSubject.api, TestAskIssueSubject.plan, TestAskIssueSubject.now, TestAskIssueSubject.entries,
                                                                  TestAskIssueSubject.run_cmd, TestAskIssueSubject.prove, TestAskIssueSubject.judge, TestAskIssueSubject.record_all)

    def setUp(self):
        TestAskIssueSubject.setUp(self)
        self.found = []
        self.too_many = False
        self.broken = None
        self.seen_pages = []

    def merged(self, number, claim):
        sb.plan_ledger.append_checked(self.state, self.now(), lambda have, seq: {"kind": "claim", "pr": "acme-org/widget-service#%d" % number, "head": "a" * 40, "claim_text": claim})
        return dict(number=number, state="closed", merged_at="1970-01-12T14:06:40Z" if False else _dt.datetime.fromtimestamp(self.now() + 1000, _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    body="PLAN: %s\nCLAIMS: %s" % (self.ASK, claim), pull_request={"merged_at": _dt.datetime.fromtimestamp(self.now() + 1000, _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})

    def closed(self, number, claim):
        return dict(number=number, state="closed", merged_at=None, body="PLAN: %s\nCLAIMS: %s" % (self.ASK, claim), pull_request={"merged_at": None})

    def ask_close(self):
        test = self
        class Reader:
            def __init__(self, *a, **k):
                pass
            def _api(self, path, repo=None):
                page = int(re.search(r"&page=(\d+)", path).group(1))
                test.seen_pages.append(page)
                if test.broken == "list error":
                    raise RuntimeError("the search failed")
                if test.broken == "bad shape":
                    return {"items": "not a list"}
                items = [dict(number=3000 + n, state="open", body="no plan", pull_request={"merged_at": None}) for n in range(300)] if test.too_many else test.found
                return {"total_count": len(items), "items": items[(page - 1) * 100:page * 100]}
        real = sb._ledger_context
        def ctx(*a, **k):
            got = real(*a, **k)
            got.config = dict(got.config, gh="gh", call_timeout_seconds=5)
            return got
        with mock.patch.object(sb, "IntentReader", Reader), mock.patch.object(sb, "GhAccounts", lambda *a, **k: None), mock.patch.object(sb, "_ledger_context", ctx):
            return self.run_cmd("cmd_gates_ask_close")

    def waiver(self, head):
        sb.plan_ledger.append_checked(self.state, self.now(), lambda have, seq: {"kind": "waiver", "pr": self.ASK, "head": head, "gates": ["CU"], "expires": self.now() + 86400, "by": "cos", "result": "pass", "reason": "ship"})

    def test_s5_the_refusal_names_the_unclaimed_scenarios_and_the_closed_pull_request(self):
        self.record_all()
        self.found = [self.merged(11, "S1"), self.closed(12, "S2 S3")]
        code, why, out, err = self.ask_close()
        self.assertEqual(code, sb.EXIT_ERROR)
        self.assertIn("S2, S3 unclaimed by any merged pull request", err)
        self.assertIn("#12", err)
        self.assertEqual(out, "")

    def test_s5_a_mutant_without_the_refusal_is_caught(self):
        with mock.patch.object(sb, "unclaimed_verdict", lambda *a, **k: None):
            with self.assertRaises(AssertionError):
                self.test_s5_the_refusal_names_the_unclaimed_scenarios_and_the_closed_pull_request()

    def baseline(self):
        for claims in (None, "S1 S2 S3"):
            self.found = [self.merged(21, claims or ""), self.merged(22, "S2 S3")] if claims else []
            plain = self.ask_close()
            self.found = self.found + [self.closed(23, "S1")] if claims else [self.closed(23, "")]
            self.assertEqual(self.ask_close(), plain)      # the closed pull request changes nothing
            self.assertNotIn("unclaimed by any merged", plain[3])
            self.assertEqual(plain[0], sb.EXIT_OK)

    def test_s6_u4_ask_close_behaves_as_before_for_no_claim_lines_and_full_coverage(self):
        self.record_all()
        self.baseline()

    def test_s6_u4_a_mutant_that_flags_every_ask_with_a_closed_pull_request_is_caught(self):
        real = sb.unclaimed_verdict
        def mutant(args, ctx, runner, now, body=None):
            got = real(args, ctx, runner, now, body)
            closed = []
            if got is None:
                sb.plan_peers(ctx, runner, now, closed)
                if closed:
                    return ("uncovered scenarios: S3", None, ["S3"], [n for n, _ in closed])
            return got
        with mock.patch.object(sb, "unclaimed_verdict", mutant):
            with self.assertRaises(AssertionError):
                self.test_s6_u4_ask_close_behaves_as_before_for_no_claim_lines_and_full_coverage()

    def bound_and_waiver(self):
        self.record_all()
        self.too_many = True
        code, why, out, err = self.ask_close()
        self.assertEqual(code, sb.EXIT_ERROR)
        self.assertIn("too many pull requests to judge", err)
        self.assertIn("--gates CU", err)
        self.assertLessEqual(max(self.seen_pages), sb.PEER_PAGES)
        self.waiver("e" * 40)       # another head
        self.assertEqual(self.ask_close()[0], sb.EXIT_ERROR)
        self.waiver(sb.plan_ledger.ask_head(self.hash))
        code, why, out, err = self.ask_close()
        self.assertEqual(code, sb.EXIT_OK, err)

    def test_the_bound_refuses_and_only_a_waiver_for_the_head_passes(self):
        self.bound_and_waiver()

    def test_the_bound_and_waiver_mutants_are_caught(self):
        with mock.patch.object(sb, "_cu_waived", lambda *a, **k: False):
            with self.assertRaises(AssertionError):
                self.bound_and_waiver()

    def failed_read(self, kind):
        self.record_all()
        if kind == "too many pull requests":
            self.too_many = True
        elif kind == "unknown sibling":   # merged, and no claim line was ever recorded for it
            self.found = [dict(number=31, state="closed", merged_at="2026-11-12T00:00:00Z", body="PLAN: %s\nCLAIMS: S1" % self.ASK, pull_request={"merged_at": "2026-11-12T00:00:00Z"})]   # no recorded claim and no readable body as merged (#2465): unknown
        else:
            self.broken = kind

    KINDS = ("too many pull requests", "list error", "unknown sibling", "bad shape")

    def every_failed_read_refuses_and_the_waiver_passes(self):
        for kind in self.KINDS:
            self.setUp()
            self.failed_read(kind)
            code, why, out, err = self.ask_close()
            self.assertEqual(code, sb.EXIT_ERROR, (kind, err))
            self.assertIn("list error" if kind == "bad shape" else kind, err)   # a bad shape is a list error of the one rule
            self.assertIn("--gates CU", err)
            self.assertEqual(out, "")
            self.waiver("e" * 40)      # another head: still refused
            self.assertEqual(self.ask_close()[0], sb.EXIT_ERROR, kind)
            self.waiver(sb.plan_ledger.ask_head(self.hash))
            self.assertEqual(self.ask_close()[0], sb.EXIT_OK, (kind, self.ask_close()[3]))

    def test_s10_a_failed_read_of_each_kind_refuses_the_close_and_only_the_head_bound_waiver_passes(self):
        self.every_failed_read_refuses_and_the_waiver_passes()

    def test_s10_a_mutant_that_fails_open_on_a_failed_read_is_caught(self):
        real = sb.unclaimed_verdict
        def open_again(args, ctx, runner, now, body=None):
            got = real(args, ctx, runner, now, body)
            return got if got is None or got[2] or got[0] == "too many pull requests" else None   # the old behaviour: only the bound refused
        with mock.patch.object(sb, "unclaimed_verdict", open_again):
            with self.assertRaises(AssertionError):
                self.every_failed_read_refuses_and_the_waiver_passes()

    def test_a_plain_pull_request_and_a_non_ask_issue_never_raise(self):
        self.pr_readable = True
        for command in ("cmd_gates", "cmd_gates_ask_close"):
            for subject in (self.PR, None):
                self.run_cmd(command, subject=subject)
        self.issue["body"] = "just text"
        for command in ("cmd_gates", "cmd_gates_ask_close"):
            self.assertTrue(self.run_cmd(command) is not None)
        self.assertIn("not an ask issue", self.run_cmd("cmd_gates_ask_close", subject=self.PR)[1] or "")


class TestAskWaive(unittest.TestCase):
    """#1347 S14, S15: `waive` for an ASK issue through the real `cmd_waive`; the waiver is bound to the plan hash and clears the refusal of `gates ask-close`."""

    T = TestClosedUnmergedAskClose
    REPO, ASK, PR = T.REPO, T.ASK, T.PR
    api, plan, now, entries, run_cmd, prove, judge, record_all = (TestAskIssueSubject.api, TestAskIssueSubject.plan, TestAskIssueSubject.now, TestAskIssueSubject.entries,
                                                                  TestAskIssueSubject.run_cmd, TestAskIssueSubject.prove, TestAskIssueSubject.judge, TestAskIssueSubject.record_all)
    SCEN, HEAD = TestAskIssueSubject.SCEN, TestAskIssueSubject.HEAD
    ask_close = T.ask_close
    failed_read = T.failed_read
    REASON = "the pull requests of the ask cannot be read: reviewed by hand"

    def setUp(self):
        TestAskIssueSubject.setUp(self)
        self.found, self.too_many, self.broken, self.seen_pages = [], False, None, []
        self.kind = ("agent", "cos", "chief-of-staff")

    def waive(self, subject=None, gates="CU", reason=None):
        test = self
        class Reader:
            def __init__(self, *a, **k):
                pass
            def _api(self, path, repo=None):
                if test.broken:
                    raise RuntimeError("the search failed")
                return {"total_count": 0, "items": []}
        real = sb._ledger_context
        def ctx(*a, **k):
            got = real(*a, **k)
            got.config = dict(got.config, gh="gh", call_timeout_seconds=5)
            return got
        with mock.patch.object(sb, "gates_caller_kind", lambda *a: self.kind), mock.patch.object(sb, "IntentReader", Reader), mock.patch.object(sb, "GhAccounts", lambda *a, **k: None), \
                mock.patch.object(sb, "_ledger_context", ctx):
            return self.run_cmd("cmd_waive", subject=subject, gates=gates, reason=self.REASON if reason is None else reason)

    def waivers(self):
        return [e for e in self.entries() if e["kind"] == "waiver"]

    def refused_ask(self):
        self.record_all()
        self.failed_read("list error")
        self.assertEqual(self.ask_close()[0], sb.EXIT_ERROR)

    def happy(self):
        self.refused_ask()
        code, why, out, err = self.waive()
        self.assertEqual(code, sb.EXIT_OK, (why, err))
        (row,) = self.waivers()
        self.assertEqual((row["pr"], row["head"], row["gates"], row["by"]), (self.ASK, sb.plan_ledger.ask_head(self.hash), ["CU"], "cos"))
        self.assertEqual(self.ask_close()[0], sb.EXIT_OK)
        self.hash = "sha256:" + "2" * 64      # the plan is revised: the waiver is void
        self.record_all()                     # every scenario is proven and judged again at the new hash, so only the failed read can refuse
        self.assertEqual(self.ask_close()[0], sb.EXIT_ERROR)

    def test_s14_the_chief_of_staff_waives_the_ask_and_a_revised_plan_voids_it(self):
        self.happy()      # the issue author (a shared login) is not the chief of staff's fleet name: not a writer by accident

    def test_s14_a_writer_of_the_ask_and_a_plain_agent_cannot_waive(self):
        self.refused_ask()
        self.kind = ("agent", "coder1", "chief-of-staff")      # coder1 recorded the proofs of the ask
        self.assertIn("a writer cannot waive", self.waive()[1] or "")
        self.kind = ("agent", "coder2", "coder")
        self.assertIn("may not waive", self.waive()[1])
        self.assertEqual(self.waivers(), [])
        self.assertEqual(self.ask_close()[0], sb.EXIT_ERROR)

    def test_s15_gate_other_than_cu_short_reason_and_work_item_are_refused(self):
        self.refused_ask()
        self.assertIn("only CU", self.waive(gates="G1")[1])
        self.assertIn("at least", self.waive(reason="short")[1])
        with mock.patch.object(sb, "item_entry_refusal", lambda *a, **k: "%s is a work item" % self.ASK):
            self.assertIn("work item", self.waive()[1])
        self.assertEqual(self.waivers(), [])

    def test_s15_an_ask_that_is_not_refused_records_nothing_new(self):
        self.record_all()
        code, why, out, err = self.waive()
        self.assertEqual(code, sb.EXIT_OK)
        self.assertIn("nothing recorded", out)
        self.assertEqual(self.waivers(), [])

    def test_the_mutants_are_caught(self):
        for patch, case in ((mock.patch.object(sb, "ask_subject", lambda *a, **k: None), "happy"),                       # any issue number refused: no waiver recorded
                            (mock.patch.object(sb.plan_ledger, "authors_of", lambda *a, **k: set()), "test_s14_a_writer_of_the_ask_and_a_plain_agent_cannot_waive"),   # no writer check
                            (mock.patch.object(sb.plan_ledger, "ask_head", lambda h: "e" * 40), "happy")):               # head not the plan hash: a revised plan keeps the waiver
            self.setUp()
            with patch:
                with self.assertRaises(AssertionError, msg=case):
                    getattr(self, case)()
