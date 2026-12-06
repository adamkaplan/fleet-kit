"""Test classes moved out of bin/test-switchboard (text unchanged): cases_38."""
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


class TestJudgeToolBudget(PolicyCase):
    class Blocking:
        def __init__(self, release, inner):
            self.release, self.inner, self.calls = release, inner, 0

        def decide(self, state, questions):
            self.calls += 1
            self.release.wait(10)
            return self.inner.decide(state, questions)

    def request(self, outcome="allow", arguments="git push --force"):
        return sb.parse_policy_request(json.dumps(
            {"sessionID": self.coder, "tool": "shell", "arguments": arguments, "outcome": outcome}))

    def test_no_answer_within_the_budget_keeps_the_configured_outcome(self):
        release = threading.Event()
        self.addCleanup(release.set)
        jev = self.Blocking(release, FakeJev(noul_answers(**dict(LOW, hard_to_reverse=0.9))))
        # #93: the budget is real time, so it is generous: on a loaded runner a 60 ms budget could end before the
        # worker thread had even reached the model call, and the stage named would be an earlier one.
        judge = self.direct_judge(jev, budget_ms=BUDGET_TEST_MS)
        started = time.monotonic()
        reply = judge.decide(self.request())
        self.assertLess(time.monotonic() - started, 8, "the call must not wait for Jev")
        self.assertEqual((reply["outcome"], reply["judged"]), ("allow", False))
        self.assertIn("no answer within %d ms" % BUDGET_TEST_MS, reply["reason"])
        self.assertIn("asking the decision model", reply["reason"])
        self.assertGreaterEqual(reply["latency_ms"], BUDGET_TEST_MS - 50)
        self.assertEqual(self.audit_events()[-1]["detail"]["outcome"], "allow")

    def test_a_late_answer_fills_the_cache_so_the_next_identical_call_is_fast_and_right(self):
        release = threading.Event()
        jev = self.Blocking(release, FakeJev(noul_answers(**dict(LOW, hard_to_reverse=0.9))))
        judge = self.direct_judge(jev, budget_ms=BUDGET_TEST_MS)
        self.assertEqual(judge.decide(self.request())["outcome"], "allow")
        release.set()
        judge.finish_late()
        again = self.direct_judge(jev, budget_ms=BUDGET_TEST_MS).decide(self.request())
        self.assertEqual((again["outcome"], again["judged"], again["cached"]), ("ask", True, True))
        self.assertEqual(jev.calls, 1)

    def test_a_slow_cold_ask_lookup_is_inside_the_budget_too(self):
        class SlowGH:
            def __init__(self, inner, release):
                self.inner, self.release = inner, release

            def __call__(self, argv, **kwargs):
                self.release.wait(10)
                return self.inner(argv, **kwargs)

        release = threading.Event()
        self.addCleanup(release.set)
        self.reader.runner = SlowGH(self.gh, release)
        jev = FakeJev(noul_answers(**LOW))
        reply = self.direct_judge(jev, budget_ms=BUDGET_TEST_MS).decide(self.request())
        self.assertEqual((reply["outcome"], reply["judged"], len(jev.calls)), ("allow", False, 0))
        self.assertIn("resolving the ask", reply["reason"])

    def test_the_budget_is_the_config_value(self):
        self.assertEqual(self.direct_judge(FakeJev(noul_answers(**LOW))).settings["budget_ms"], 1500)


class TestJudgeToolCache(PolicyCase):
    def request(self, **change):
        body = dict({"sessionID": self.coder, "tool": "shell", "arguments": "git push --force", "outcome": "allow"}, **change)
        return sb.parse_policy_request(json.dumps(body))

    def setUp(self):
        super().setUp()
        self.jev = PolicyCountingJev(FakeJev(noul_answers(**dict(LOW, hard_to_reverse=0.9))))
        self.judge = self.direct_judge(self.jev)

    def test_an_identical_call_is_answered_from_the_cache_in_a_new_process(self):
        first = self.judge.decide(self.request())
        again = self.direct_judge(self.jev).decide(self.request())  # a new object: nothing in memory is shared
        self.assertEqual((first["cached"], again["cached"], self.jev.calls), (False, True, 1))
        self.assertEqual((first["outcome"], again["outcome"]), ("ask", "ask"))
        self.assertEqual(again["judged"], True)

    def test_a_different_session_tool_or_arguments_is_judged_afresh(self):
        self.judge.decide(self.request())
        self.judge.decide(self.request(arguments="git push --force origin dev"))
        self.judge.decide(self.request(tool="other"))
        self.judge.decide(self.request(sessionID=self.orch))
        self.assertEqual(self.jev.calls, 4)

    def test_a_different_configured_outcome_reuses_the_answers_but_never_loosens(self):
        self.judge.decide(self.request(outcome="allow"))
        stricter = self.judge.decide(self.request(outcome="ask"))
        self.assertEqual((stricter["outcome"], stricter["cached"], self.jev.calls), ("ask", True, 1))

    def test_a_changed_intent_is_judged_against_the_new_intent(self):
        self.judge.decide(self.request(arguments="first"))
        self.world.clock.t += 100
        self.judge.decide(self.request())  # a verdict stored later than the resolved ask
        self.gh.edit(3, intent="Fix the second one and billing")
        self.reader.invalidate(3)
        self.world.clock.t += 250  # the resolved ask has expired (300 s); the verdict has not
        self.direct_judge(self.jev).decide(self.request())
        self.assertEqual(self.jev.calls, 3, "the widened Intent is a new question, so the old answer is not reused")

    def test_the_cache_expires(self):
        self.judge.decide(self.request())
        self.world.clock.t += 301
        self.direct_judge(self.jev).decide(self.request())
        self.assertEqual(self.jev.calls, 2)

    def test_failures_are_never_cached(self):
        bad = PolicyCountingJev(FakeJev("unreachable"))
        self.assertFalse(self.direct_judge(bad).decide(self.request())["judged"])
        self.assertFalse(self.direct_judge(self.jev).decide(self.request())["cached"])
        self.assertEqual((bad.calls, self.jev.calls), (1, 1))

    def test_the_second_call_needs_no_github_and_no_v2(self):
        self.judge.decide(self.request())
        self.gh.calls.clear()
        before, seen = len(self.world.v2.writes), len(self.world.v2.calls)
        self.direct_judge(self.jev).decide(self.request())
        self.assertEqual(self.gh.calls, [], "the resolved ask is cached")
        self.assertEqual(len(self.world.v2.writes), before)
        self.assertEqual([c for c in self.world.v2.calls[seen:] if "session.get" in str(c)], [], "the agent's identity is cached too")

    def test_the_files_hold_hashes_and_numbers_never_the_command_or_a_key(self):
        self.judge.decide(self.request(arguments="curl -H 'Authorization: Bearer sk-or-test-0123456789abcdef' x"))
        text = (self.world.state / sb.POLICY_VERDICT_FILE).read_text()
        for needle in ("curl", "Bearer", "sk-or-test", "push", "x'"):
            self.assertNotIn(needle, text)
        data = json.loads(text)["entries"]
        for key, entry in data.items():
            self.assertRegex(key, r"^[0-9a-f]{32}$")
            self.assertEqual(set(entry["value"]), {"answers"})
        self.assertEqual(stat.S_IMODE(os.stat(str(self.world.state / sb.POLICY_VERDICT_FILE)).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(str(self.world.state / sb.POLICY_CONTEXT_FILE)).st_mode), 0o600)

    def test_the_context_file_holds_no_command_text_either(self):
        self.judge.decide(self.request(arguments="echo unique-command-marker"))
        self.assertNotIn("unique-command-marker", (self.world.state / sb.POLICY_CONTEXT_FILE).read_text())

    def test_the_state_directory_is_disposable(self):
        self.judge.decide(self.request())
        for name in (sb.POLICY_VERDICT_FILE, sb.POLICY_CONTEXT_FILE):
            (self.world.state / name).unlink()
        again = self.direct_judge(self.jev).decide(self.request())
        self.assertEqual((again["outcome"], again["cached"], again["judged"]), ("ask", False, True))

    def test_a_poisoned_cache_entry_is_ignored(self):
        self.judge.decide(self.request())
        path = self.world.state / sb.POLICY_VERDICT_FILE
        data = json.loads(path.read_text())
        for entry in data["entries"].values():
            entry["value"] = {"answers": {"outside_intent": "yes"}}
        path.write_text(json.dumps(data))
        self.assertFalse(self.direct_judge(self.jev).decide(self.request())["cached"])

    def test_cache_seconds_zero_turns_caching_off(self):
        jev = PolicyCountingJev(FakeJev(noul_answers(**LOW)))
        judge = self.direct_judge(jev, cache_seconds=0)
        for _ in range(2):
            judge.decide(self.request())
        self.assertEqual(jev.calls, 2)
        self.assertFalse((self.world.state / sb.POLICY_VERDICT_FILE).exists())


class TestG1UnwrittenClaim(LedgerBase):
    """#579: G1 reads a scenario with NO claim written as the tester's post-merge check when its evaluator is the tester and its proof a measure: not claimed by a slice pull request, listed as proven
    after the merge. An explicit claim is read as written; the plan hash never changes."""

    def plan(self, s2_proof="measure", s2_claim="", s2_evaluator="tester"):
        text = LEDGER_PLAN.replace("    proof: live\n    pass: the reply arrives within 5 s", "    proof: %s\n    pass: the reply arrives within 5 s" % s2_proof, 1)
        text = text.replace("    evaluator: tester\n", "    evaluator: %s\n%s" % (s2_evaluator, "    claim: %s\n" % s2_claim if s2_claim else ""), 1)
        return text

    def setUp(self):
        super().setUp()
        self.configure(evaluators={"reviewer": ["rev"], "tester": ["tst"], "owner": ["own"], "ci": ["cibot"]})

    def g1(self, text, proven=("S1", "S3", "U1")):
        self.plan_issue["body"] = text
        for sid in proven:
            code, _, err = self.prove("coder", sid)
            self.assertEqual(code, 0, (sid, err))
        for who, sid, ev in (("cibot", "S1", "ci"), ("rev", "S3", "reviewer"), ("cibot", "U1", "ci")):
            if sid in proven:
                self.assertEqual(self.verdict(who, sid, ev)[0], 0, (who, sid))
        code, report, err = self.gates()
        self.assertIn(code, (0, 1), err)   # 1: not ready, with the table still printed
        return self.row(report, "G1")

    def test_s1_s2_an_unwritten_tester_measure_is_not_claimed_and_is_named_as_proven_after_the_merge(self):
        row = self.g1(self.plan())
        self.assertEqual(row["status"], "ok", row)
        self.assertIn("3 of 3 claimed scenarios proven", row["detail"])
        self.assertEqual(row["detail"].count("S2"), 1)
        self.assertRegex(row["detail"], r"epic-claimed, proven after the merge at the integration head: S2, S4")

    def test_prove_verdict_and_verdict_all_refuse_an_unwritten_tester_measure_like_an_explicit_epic_claim(self):
        self.plan_issue["body"] = self.plan()                    # S2: tester + measure, no claim written
        refusals = []
        for run in (lambda: self.prove("coder", "S2"), lambda: self.verdict("tst", "S2", "tester"),
                    lambda: self.run_as("tst", "verdict", "--all", "--pr", self.PR, "--as", "tester", "--result", "pass", "--evidence", "judged it: matches the scenario")):
            code, _, err = run()
            self.assertNotEqual(code, 0)
            refusals.append(err)
        self.assertIn("S2 is claimed at the epic, not per PR", refusals[0])
        self.assertIn("S2 is claimed at the epic, not per PR", refusals[1])
        self.assertIn("no per-PR scenario of this plan is judged by tester", refusals[2], "verdict --all has nothing to record for the tester")
        self.assertEqual(self.ledger(), [], "nothing was recorded at the PR head")
        self.plan_issue["body"] = self.plan(s2_claim="epic")
        self.assertIn("claimed at the epic", self.prove("coder", "S2")[2], "an explicit claim: epic refuses with the same message")

    def test_an_explicit_claim_pr_on_a_tester_measure_still_records_and_the_other_scenarios_are_unchanged(self):
        self.plan_issue["body"] = self.plan(s2_claim="pr")
        self.assertEqual(self.prove("coder", "S2")[0], 0)
        self.assertEqual(self.verdict("tst", "S2", "tester")[0], 0)
        self.assertEqual(self.prove("coder", "S1")[0], 0)
        self.assertEqual(self.verdict("cibot", "S1", "ci")[0], 0)
        self.assertEqual(sorted(e["scenario"] for e in self.ledger()), ["S1", "S1", "S2", "S2"])

    def test_no_consumer_of_a_claim_defaults_it_to_pr_on_its_own(self):
        import re as _re
        for name in ("fleet-switchboard", "plan_ledger.py"):
            text = daemon_text(BIN / name)
            self.assertEqual(_re.findall(r'\.get\("claim"\) or "pr"', text), [], name + " reads a claim without claim_of")

    def test_a_tester_scenario_whose_proof_is_not_a_measure_stays_claimed(self):
        row = self.g1(self.plan(s2_proof="live"))
        self.assertEqual(row["status"], "missing", "a tester scenario whose proof is not a measure is claimed as before")
        self.assertTrue(any(m.startswith("S2") for m in row["missing"]), row)

    def test_s3_an_explicit_claim_pr_is_claimed_and_an_explicit_claim_epic_stays_epic(self):
        claimed = self.g1(self.plan(s2_claim="pr"))
        self.assertEqual(claimed["status"], "missing")
        self.assertTrue(any(m.startswith("S2") for m in claimed["missing"]), claimed)
        self.assertIn("proven after the merge at the integration head: S4", claimed["detail"], "S2 is not epic when it writes claim: pr")
        self.assertNotIn("S2", claimed["detail"].split("integration head:")[-1])
        epic = self.g1(self.plan(s2_claim="epic"))
        self.assertEqual(epic["status"], "ok")
        self.assertIn("S2, S4", epic["detail"])

    def test_s4_a_tester_scenario_whose_proof_is_a_test_and_a_reviewer_measure_are_claimed_as_today(self):
        """The checker refuses these pairings in a real plan (a test is recorded by ci, a measure by the tester or the owner), so G1 is read directly over a hand-built plan."""
        pl = sb.load_module("plan_ledger")
        plan = {"result": "pass", "defects": [], "plan_hash": "sha256:" + "0" * 64, "text": "", "scenarios_parsed": [
            {"id": "S1", "evaluator": "tester", "proof": "test"}, {"id": "S2", "evaluator": "reviewer", "proof": "measure"}, {"id": "S3", "evaluator": "tester", "proof": "measure"}]}
        table = pl.evaluate_gates(plan, [], None, {"head": LEDGER_HEAD}, self.PR)
        row = next(r for r in table["gates"] if r["gate"] == "G1")
        self.assertEqual(row["status"], "missing")
        self.assertIn("0 of 2 claimed scenarios proven", row["detail"], "S1 and S2 are claimed, S3 (tester + measure, unwritten) is not")
        self.assertEqual(sorted(m.split(":")[0] for m in row["missing"]), ["S1", "S2"])
        self.assertIn("integration head: S3", row["detail"])

    def test_a_plan_whose_only_scenarios_are_unwritten_tester_measures_never_passes_vacuously(self):
        pl = sb.load_module("plan_ledger")
        plan = {"result": "pass", "defects": [], "plan_hash": "sha256:" + "0" * 64, "text": "", "scenarios_parsed": [
            {"id": "S1", "evaluator": "tester", "proof": "measure"}, {"id": "S2", "evaluator": "tester", "proof": "measure"}]}
        row = next(r for r in pl.evaluate_gates(plan, [], None, {"head": LEDGER_HEAD}, self.PR)["gates"] if r["gate"] == "G1")
        self.assertEqual(row["status"], "missing", "no scenario is claimed per PR: G1 still asks for the reasoned statement")
        self.assertIn("no scenario is claimed per PR", " ".join(row["missing"]))
        plan["text"] = "per-pr scenarios: none because every scenario is the tester's live check after the merge"
        row = next(r for r in pl.evaluate_gates(plan, [], None, {"head": LEDGER_HEAD}, self.PR)["gates"] if r["gate"] == "G1")
        self.assertEqual(row["status"], "n/a")

    def test_claim_of_reads_only_what_is_written(self):
        pl = sb.load_module("plan_ledger")
        self.assertEqual(pl.claim_of({"id": "S1", "evaluator": "tester", "proof": "measure"}), "epic")
        self.assertEqual(pl.claim_of({"id": "S1", "evaluator": "tester", "proof": "measure", "claim": " pr "}), "pr")
        self.assertEqual(pl.claim_of({"id": "S1", "evaluator": "tester", "proof": "measure", "claim": ""}), "epic", "a blank claim is no claim")
        self.assertEqual(pl.claim_of({"id": "S1", "evaluator": "tester", "proof": "test"}), "pr")
        self.assertEqual(pl.claim_of({"id": "S1", "evaluator": "ci", "proof": "measure"}), "pr")
        self.assertEqual(pl.claim_of({"id": "S1", "evaluator": "owner", "proof": "live", "claim": "epic"}), "epic")

    def test_s5_the_hashes_of_five_plans_with_a_tester_measure_scenario_are_pinned_and_the_parser_is_untouched(self):
        pc = sb.load_module("plan_check")
        texts = [self.plan(s2_proof="measure", s2_claim=claim) for claim in ("", "pr", "epic")] + \
                [self.plan(s2_proof="measure").replace("Commissioning works.", "Commissioning works twice."), self.plan(s2_proof="measure").replace("alpha", "beta")]
        hashes = [(pc.plan_hash(t), pc.content_hash(pc.parse_scenarios(pc.scenario_block(t)), [], t)) for t in texts]
        self.assertEqual(hashes, PINNED_G1_HASHES)
        parsed = pc.parse_scenarios(pc.scenario_block(texts[0]))
        s2 = next(x for x in parsed if x["id"] == "S2")
        self.assertNotIn("claim", s2, "the parser fills nothing in: only the canonical text defaults the claim")

    def test_s6_plan_check_still_requires_the_fields_of_an_unwritten_tester_measure_scenario(self):
        done = "(1) an owner can commission an agent; (2) it answers a chat message."
        complete = sb.plan_check.check(self.plan(), done)
        missing_pass = sb.plan_check.check(self.plan().replace("    pass: the reply arrives within 5 s and is longer than 0 characters\n", "", 1), done)
        self.assertNotIn("missing-pass", [d["code"] for d in complete["defects"]])
        self.assertIn("missing-pass", [d["code"] for d in missing_pass["defects"]])
        self.assertNotEqual(missing_pass["result"], "pass")


class TestLaunchTesters(LedgerBase):
    """#372: a tester launched with --role tester for its orchestrator's repo may record tester verdicts, beside the configured list."""

    def setUp(self):
        super().setUp()
        add = self.world.add_agent
        add("orch", fleet={"role": "orchestrator", "repo": "acme/app", "issue": 7})
        add("orch-web", fleet={"role": "orchestrator", "repo": "acme/web", "issue": 8})
        add("ltst", fleet={"role": "tester", "repo": "acme/app", "reports_to": "orch", "issue": 7, "launched_by": "orch"})
        add("ltst-web", fleet={"role": "tester", "repo": "acme/web", "reports_to": "orch-web", "issue": 8, "launched_by": "orch-web"})
        add("ltst-nobody", fleet={"role": "tester", "repo": "acme/app", "reports_to": "coder", "issue": 7, "launched_by": "coder"})
        add("ltst-forged", fleet={"role": "tester", "repo": "acme/app", "reports_to": "orch", "issue": 7, "launched_by": "coder"})   # a coder named the orchestrator as the boss
        add("ltst-old", fleet={"role": "tester", "repo": "acme/app", "reports_to": "orch", "issue": 7})                              # launched before launched_by existed
        add("lrev", fleet={"role": "reviewer", "repo": "acme/app", "reports_to": "orch", "issue": 7})
        self.configure(evaluators={"reviewer": ["rev"], "tester": ["tst"], "owner": ["own"], "ci": ["cibot"]})
        self.assertEqual(self.prove("coder", "S2")[0], 0)

    def test_launch_records_the_role_with_the_repo_and_the_boss(self):
        record = sb.fleet_record("ltst", "tester", "orch", 7, None, "acme/app")
        self.assertEqual((record["role"], record["repo"], record["reports_to"]), ("tester", "acme/app", "orch"))

    def test_a_launched_tester_is_accepted_for_its_repo_and_refused_for_another(self):
        self.assertEqual(self.verdict("ltst", "S2", "tester")[0], 0)
        code, _, err = self.verdict("ltst-web", "S2", "tester")      # acme/web's tester on an acme/app PR
        self.assertEqual(code, 2)
        self.assertIn("not registered", err)
        self.assertEqual([e["by"] for e in self.ledger() if e["kind"] == "verdict"], ["ltst"])

    def test_a_tester_whose_boss_is_not_an_orchestrator_of_the_repo_is_refused(self):
        for who in ("ltst-nobody", "lrev", "ltst-forged", "ltst-old"):    # boss is a coder; role reviewer; launched by a coder; no launched_by
            code, _, err = self.verdict(who, "S2", "tester")
            self.assertEqual(code, 2, who)
        self.assertEqual([e for e in self.ledger() if e["kind"] == "verdict"], [])

    def test_a_tester_that_proved_the_pr_is_refused_as_a_writer(self):
        self.assertEqual(self.prove("ltst", "S1")[0], 0)
        code, _, err = self.verdict("ltst", "S2", "tester")
        self.assertEqual(code, 2)
        self.assertIn("wrote this PR", err)

    def test_a_launched_tester_is_never_a_reviewer_ci_or_owner(self):
        for sid, evaluator in (("S3", "reviewer"), ("S1", "ci"), ("S2", "owner")):
            code, _, err = self.verdict("ltst", sid, evaluator)
            self.assertNotEqual(code, 0, evaluator)
        self.assertEqual([e for e in self.ledger() if e["kind"] == "verdict"], [])

    def test_the_configured_tester_still_works_and_the_audit_names_the_record_only_for_a_launched_one(self):
        self.assertEqual(self.verdict("tst", "S2", "tester")[0], 0)
        self.assertEqual(self.verdict("ltst", "S2", "tester")[0], 0)
        events = [e for e in self.world.audit() if e["event"] == "plan.verdict"]
        configured, launched = [e["detail"] for e in events if e["detail"]["by"] == "tst"][0], [e["detail"] for e in events if e["detail"]["by"] == "ltst"][0]
        self.assertNotIn("launch_record", configured)
        self.assertEqual({k: launched["launch_record"][k] for k in ("name", "role", "repo", "reports_to")},
                         {"name": "ltst", "role": "tester", "repo": "acme/app", "reports_to": "orch"})

    def test_a_retired_tester_stops_counting_and_is_not_listed(self):
        retired = {"ltst": {"at": 1, "by": "orch", "reason": "done", "session": self.world.sessions["ltst"], "auto": False}}
        set_retired(self.world.state, retired)
        code, _, err = self.verdict("ltst", "S2", "tester")
        self.assertEqual(code, 2)
        self.assertIn("not registered", err)
        retired["ltst"]["session"] = "ses_an_older_launch"   # a relaunch under the same name is a new session: retirement of the old one does not cover it
        set_retired(self.world.state, retired)
        self.assertEqual(self.verdict("ltst", "S2", "tester")[0], 0)
        retired["ltst"]["session"] = self.world.sessions["ltst"]
        self.assertEqual(sb.load_launch_testers().launched({"ltst": {"role": "tester", "repo": "acme/app", "reports_to": "orch", "launched_by": "orch"}, "orch": {"role": "orchestrator", "repo": "acme/app"}},
                                                           {"ltst": self.world.sessions["ltst"]}, "acme/app", lambda f: f.get("repo"), retired), {})

    def test_a_missing_retired_file_means_nobody_is_retired(self):
        (self.world.state / sb.RETIRED_FILE).unlink(missing_ok=True)
        self.assertEqual(self.verdict("ltst", "S2", "tester")[0], 0)
        self.assertEqual(sb.registry_retired_strict(self.world.state), {})

    def test_a_corrupt_or_unreadable_retired_file_disables_every_launched_tester_and_says_so(self):
        path = self.world.state / "registry.json"   # the record the verdict authority reads
        for label, content in (("corrupt json", b'{"ltst": {"at": 1,'), ("empty bytes", b""), ("garbage", b"\xff\xfe not json \x00"),
                               ("a list", b"[]"), ("a record that is not an object", b'{"ltst": "retired"}'), ("a bare string", b'"x"')):
            with self.subTest(content=label):
                path.write_bytes(content)
                before = len([e for e in self.world.audit() if e["event"] == "testers.retired_unreadable"])
                code, _, err = self.verdict("ltst", "S2", "tester")
                self.assertEqual(code, 2)
                self.assertIn("not registered", err)
                self.assertEqual([e for e in self.ledger() if e["kind"] == "verdict"], [], "0 tester verdicts accepted")
                events = [e for e in self.world.audit() if e["event"] == "testers.retired_unreadable"]
                self.assertEqual(len(events), before + 1, "a loud audit event")
                self.assertEqual(events[-1]["detail"]["effect"], "launch-record testers disabled")
                with self.assertRaises(sb.RetiredUnreadable):
                    sb.registry_retired_strict(self.world.state)
                fleets = {"orch": {"role": "orchestrator", "repo": "acme/app"}, "ltst": {"role": "tester", "repo": "acme/app", "reports_to": "orch", "launched_by": "orch"}}
                agents = {"ok": True, "list": [{"observation": {"name": n, "session": "s-" + n}} for n in fleets]}
                self.assertEqual(sb.testers_status({"plan_evaluators": {}, "intent_repo": "acme/app"}, agents, fleets, self.world.state),
                                 ["      testers    retired file unreadable: launch-record testers disabled"])
        self.assertEqual(self.verdict("tst", "S2", "tester")[0], 0, "the configured tester still works")
        path.unlink()

    def test_an_unreadable_directory_instead_of_a_file_also_fails_closed(self):
        path = self.world.state / "registry.json"   # the record the verdict authority reads
        path.mkdir()
        try:
            self.assertEqual(self.verdict("ltst", "S2", "tester")[0], 2)
        finally:
            path.rmdir()

    def test_status_lists_the_resolved_testers_with_their_source(self):
        fleets = {"orch": {"role": "orchestrator", "repo": "acme/app"}, "ltst": {"role": "tester", "repo": "acme/app", "reports_to": "orch", "launched_by": "orch"},
                  "tst": {"role": "tester", "repo": "acme/app", "reports_to": "orch", "launched_by": "orch"}}
        agents = {"ok": True, "list": [{"observation": {"name": n, "session": "s-" + n}} for n in fleets]}
        lines = sb.testers_status({"plan_evaluators": {"tester": ["tst"]}, "intent_repo": "acme/app"}, agents, fleets, self.world.state)
        self.assertEqual(lines, ["      tester     tst: config (any repo)", "      tester     ltst: launch record (acme/app)"])
        self.assertEqual(sb.testers_status({}, {"ok": False}, {}, self.world.state), [])

    def test_the_pure_rules_and_the_status_lines(self):
        lt = sb.load_launch_testers()
        fleets = {"orch": {"role": "orchestrator", "repo": "acme/app"}, "t1": {"role": "tester", "repo": "acme/app", "reports_to": "orch", "launched_by": "orch"},
                  "t2": {"role": "tester", "repo": "acme/web", "reports_to": "orch", "launched_by": "orch"}}
        repo_of = lambda f: f.get("repo")
        self.assertEqual(sorted(lt.launched(fleets, {}, "acme/app", repo_of)), ["t1"])
        self.assertEqual(lt.evaluators({"tester": ["tst"], "ci": ["bot"]}, {"t1": {}}), {"tester": ["tst", "t1"], "ci": ["bot"]})
        self.assertEqual(lt.evaluators({"reviewer": ["r"]}, {}), {"reviewer": ["r"]})
        self.assertIsNone(lt.lane_refusal("t1", {"t1": {}}, {"coder"}, {"t1": "s1", "coder": "s2"}))
        coders = {"t1": {"role": "tester", "issue": 7}, "c1": {"role": "coder", "issue": 7}, "c2": {"role": "coder", "issue": 9}}
        self.assertIn("not a different agent from c1", lt.lane_refusal("t1", {"t1": {}}, set(), {"t1": "s1", "c1": "s1"}, coders))
        self.assertIsNone(lt.lane_refusal("t1", {"t1": {}}, set(), {"t1": "s1", "c2": "s1"}, coders))   # a coder of another work item
        self.assertIn("session of a writer", lt.lane_refusal("t1", {"t1": {}}, {"coder"}, {"t1": "s1", "coder": "s1"}))
        self.assertEqual(lt.status_lines({"tester": ["tst"]}, fleets, {}, {"acme/app"}, repo_of),
                         ["      tester     tst: config (any repo)", "      tester     t1: launch record (acme/app)"])
        self.assertEqual(lt.source_of("tst", {"tester": ["tst"]}, {"tst": {}}), "config")


class TestCiRecordPassOrder(LedgerBase):
    """#1119: a green CI is recorded within one pass. The pass visits PRs before it re-reads lists, retries a skipped PR first and
    says every skip once. A counting runner records every gh read; nothing is written to GitHub."""

    REPOS = ("acme/app", "acme/tools", "acme/docs", "acme/infra")

    def setUp(self):
        super().setUp()
        self.set_repos(self.REPOS)
        self.t = 100000.0
        self.views, self.failing, self.rollups, self.engine_cached = [], {}, {}, None
        self.view_marks = []

    def set_repos(self, repos, extra=None):
        plan_gates = {"repos": {r: {"mode": "shadow"} for r in repos}}
        plan_gates.update(extra or {})
        self.extra_config = {"plan_gates": plan_gates}
        self.configure(evaluators={"ci": ["switchboard"], "reviewer": ["rev"], "tester": ["tst"]})
        self.hub = FakeHub({r: [self.listed(9)] for r in repos})

    def listed(self, number, body="PLAN: acme/app#7", base="main"):
        return {"number": number, "head": {"sha": LEDGER_HEAD}, "body": body, "draft": False, "base": {"ref": base}}

    def counting(self, argv, **kwargs):
        if argv[0] == FAKE_GH and argv[1] == "pr" and argv[2] == "view":
            number = int(argv[3].rsplit("#", 1)[-1])
            self.views.append(number)
            self.view_marks.append(len(self.hub.reads))
            if self.failing.get(number, 0) > 0:
                self.failing[number] -= 1
                return subprocess.CompletedProcess(argv, 1, "", "gh: connection reset by peer")
            if number in self.rollups:
                saved = self.pr["statusCheckRollup"]
                self.pr["statusCheckRollup"] = self.rollups[number]
                try:
                    return self.route(argv, **kwargs)
                finally:
                    self.pr["statusCheckRollup"] = saved
        return self.route(argv, **kwargs)

    def go(self, advance=0):
        self.t += advance
        if self.engine_cached is None:
            engine = self.world.new_engine("daemon")
            engine.hub, engine.gh_runner = self.hub, self.counting
            engine.config = sb.load_config()
            engine.state_dir = self.world.state
            self.engine_cached = engine
        sb.ci_record_pass(self.engine_cached, self.t)

    def verdicts(self):
        return [e for e in self.ledger() if e["kind"] == "verdict"]

    def skips(self):
        return [(e["subject"], e["detail"]["skip"]) for e in self.world.audit() if e["event"] == "gate.ci_record" and e["detail"].get("skip")]

    def test_a_green_ci_is_recorded_in_one_pass_over_four_stale_lists_with_one_failed_read(self):
        self.pr["statusCheckRollup"] = [{"status": "IN_PROGRESS", "conclusion": ""}]
        self.go()                                                    # lists read, CI still running: nothing recorded
        self.assertEqual(self.verdicts(), [])
        self.pr["statusCheckRollup"] = [{"conclusion": "SUCCESS", "status": "COMPLETED"}]
        for key in list(self.hub.prs):                               # another base branch in one of the repositories
            self.hub.prs[key] = [self.listed(9, base="release/1")]
        self.failing[9] = 1                                          # one gh read fails once
        self.views.clear()
        self.go(advance=sb.CI_RECORD_LIST_TTL + sb.CI_RECORD_PENDING_RETRY + 1)   # the lists are stale
        self.assertEqual(sorted({(v["pr"], v["scenario"]) for v in self.verdicts()}),
                         sorted((r + "#9", s) for r in self.REPOS for s in ("S1", "U1")), "all four repositories, in ONE pass")
        self.assertEqual(len(self.verdicts()), 8, "never twice")
        self.assertLessEqual(len(self.views) * sb.CI_RECORD_PR_COST, 30)

    def test_a_warm_pass_visits_a_pr_before_it_re_reads_a_stale_list(self):
        self.pr["statusCheckRollup"] = [{"status": "IN_PROGRESS", "conclusion": ""}]
        self.go()                                                    # cold: the lists are read first
        self.view_marks.clear()
        before = len(self.hub.reads)
        self.go(advance=sb.CI_RECORD_LIST_TTL + sb.CI_RECORD_PENDING_RETRY + 1)   # every list stale, PRs due
        self.assertGreater(len(self.hub.reads), before, "the stale lists are read")
        self.assertTrue(self.view_marks, "PRs are visited")
        self.assertEqual(self.view_marks[0], before, "the first PR is visited before any list is re-read")

    def test_a_skipped_pr_is_audited_once_with_its_reason_and_visited_first_at_the_next_pass(self):
        self.set_repos(("acme/app",), {"ci_record": {"calls_per_pass": 12}})
        self.hub.prs["acme/app"] = [self.listed(9), self.listed(10, body="**PLAN:** acme/app#7"), self.listed(11), self.listed(12)]
        self.rollups[9] = [{"status": "IN_PROGRESS", "conclusion": ""}]
        self.failing[11] = 1
        self.go()
        self.assertEqual(sorted(self.skips()), [("acme/app#10", "no plan link"), ("acme/app#11", "unreadable"), ("acme/app#12", "budget"),
                                                ("acme/app#9", "pending")])
        self.views.clear()
        self.go(advance=1)
        self.assertEqual(sorted(self.views[:2]), [11, 12], "the skipped PRs come first")
        self.assertEqual({v["pr"] for v in self.verdicts()}, {"acme/app#11", "acme/app#12"})

    def test_the_budget_is_never_exceeded_and_nothing_is_written(self):
        self.set_repos(("acme/app",), {"ci_record": {"calls_per_pass": 10}})
        self.hub.prs["acme/app"] = [self.listed(n) for n in range(9, 16)]
        self.go()
        self.go(advance=1)
        self.assertLessEqual(len(self.views), 2 * 2, self.views)
        self.assertEqual(len({(v["pr"], v["scenario"]) for v in self.verdicts()}), len(self.verdicts()))

    def test_a_check_that_finishes_after_the_proofs_is_recorded_at_the_next_pass(self):
        self.set_repos(("acme/app",))
        self.pr["statusCheckRollup"] = [{"status": "IN_PROGRESS", "conclusion": ""}]
        self.go()
        for sid in ("S1", "U1"):
            self.assertEqual(self.run_as("coder", "prove", sid, "--pr", self.PR, "--evidence", "ran the suite: 12 passed")[0], 0)
        self.assertEqual(self.verdicts(), [])
        self.pr["statusCheckRollup"] = [{"conclusion": "SUCCESS", "status": "COMPLETED"}]
        self.go(advance=sb.CI_RECORD_PENDING_RETRY + 1)
        self.assertEqual(sorted(v["scenario"] for v in self.verdicts() if v["by"] == "switchboard"), ["S1", "U1"])

    def test_the_status_line_shows_already_recorded_verdicts(self):
        self.set_repos(("acme/app",))
        self.run_as("coder", "gates", "ci-record", self.PR)
        self.go()
        self.assertIn("already", sb.ci_record_status_line(self.world.state, self.t))
        self.assertIn("recorded 0", sb.ci_record_status_line(self.world.state, self.t))



class TestDecisionsFromGitHub(Base):
    def setUp(self):
        super().setUp()
        self.rig = GithubRig(self, config={"awaiting_label": DECISION_LABEL})
        self.world, self.gh, self.hub = self.rig.world, self.rig.gh, self.rig.hub

    def derive(self):
        self.world.engine.discover(self.world.clock.now())
        return sb.derive_decisions(self.world.engine, self.world.clock.now())

    def test_a_labelled_open_issue_is_a_decision_of_kind_issue(self):
        self.gh.issue(5, title="Close #2? and a second deploy run?", labels=[DECISION_LABEL, "bug"])
        self.gh.issue(6, title="no label", labels=["bug"])
        self.rig.pump(15)
        found, errors = self.derive()
        self.assertEqual(errors, [])
        (one,) = found
        self.assertEqual((one["id"], one["kind"], one["ask"], one["title"]),
                         ("#5", "issue", 5, "Close #2? and a second deploy run?"))

    def test_the_label_name_is_the_os_users_unless_the_config_names_one(self):
        with mock.patch.object(sb.getpass, "getuser", return_value="osuser"):
            self.assertEqual(sb.awaiting_label({"awaiting_label": None}), "osuser:awaiting-user")
        self.assertEqual(sb.awaiting_label({"awaiting_label": "x:waiting"}), "x:waiting")

    def test_the_owner_of_the_issue_is_the_agent(self):
        self.gh.issue(1, title="charter", labels=[DECISION_LABEL])
        self.rig.pump(15)
        (one,) = self.derive()[0]
        self.assertEqual(one["agent"], "platform")

    def test_a_webhook_adds_and_removes_the_decision_with_no_gh_call(self):
        self.rig.pump(15)
        calls = len(self.gh.api_calls)
        issue = self.gh.issue(7, title="Pick one", labels=[DECISION_LABEL], age=0)
        self.gh.send("issues", {"action": "labeled", "issue": dict(issue), "label": {"name": DECISION_LABEL}})
        self.assertEqual([d["id"] for d in self.derive()[0]], ["#7"])
        issue["labels"] = []
        self.gh.send("issues", {"action": "unlabeled", "issue": dict(issue), "label": {"name": DECISION_LABEL}})
        self.assertEqual(self.derive()[0], [])
        added = self.gh.api_calls[calls:]
        self.assertEqual([p for p in added if "/comments" not in p], [])   # #1094: only the plan kind's one cached read of the issue's comments
        self.assertLessEqual(len(added), 1)

    def test_the_catch_up_read_asks_for_open_issues_only(self):
        self.gh.issue(7, title="Pick one", labels=[DECISION_LABEL], age=0)
        self.rig.pump(15)
        reads = [p for p in self.gh.api_calls if "awaiting-user" in p]
        self.assertTrue([p for p in reads if "state=open" in p], reads)
        self.assertFalse([p for p in reads if "state=all" in p], reads)   # #570: it used to ask for state=all for the person's label

    def closed_pass(self, runner=None):
        """One run of the closed-issue pass on the rig's hub: the fresh read of every closed event it holds (bin/closed_labels.py)."""
        engine = self.world.engine
        engine.gh_runner = runner or FakeMergedGh()
        closed_labels = sb.load_module("closed_labels")
        ns = types.SimpleNamespace(**{n: getattr(sb, n) for n in closed_labels.NEEDS})
        return closed_labels.run_pass(ns, engine, self.world.clock.now(), sb.IMPACT_PASS_CALLS)

    def close_event(self, issue):
        issue["state"] = "closed"
        self.gh.send("issues", {"action": "closed", "issue": dict(issue)})

    def test_a_closed_issue_leaves_the_list_when_a_fresh_read_says_it_is_closed_and_not_before(self):   # #570
        issue = self.gh.issue(7, title="Pick one", labels=[DECISION_LABEL], age=0)
        self.rig.pump(15)
        self.assertEqual(len(self.derive()[0]), 1)
        self.close_event(issue)
        self.assertEqual(len(self.derive()[0]), 1, "the event payload alone drops nothing: a late or replayed event must not hide a decision")
        self.closed_pass()
        self.assertEqual(self.derive()[0], [], "the fresh read says closed: it leaves the list, whatever label it still carries")

    def test_a_reopened_issue_stays_listed_even_though_a_closed_event_was_seen(self):
        issue = self.gh.issue(7, title="Pick one", labels=[DECISION_LABEL], age=0)
        self.rig.pump(15)
        self.close_event(issue)
        issue["state"] = "open"   # reopened before the pass looks
        self.gh.send("issues", {"action": "reopened", "issue": dict(issue)})
        self.closed_pass()
        self.assertEqual([d["ask"] for d in self.derive()[0]], [7], "the current read says open: still listed")

    def test_a_replayed_old_closed_event_after_a_reopen_hides_nothing(self):
        issue = self.gh.issue(7, title="Pick one", labels=[DECISION_LABEL], age=0)
        self.rig.pump(15)
        stale = dict(issue, state="closed")
        self.gh.send("issues", {"action": "closed", "issue": stale})
        self.closed_pass()   # the issue is open: nothing happens
        self.world.tick(60)
        self.gh.send("issues", {"action": "closed", "issue": stale})   # the same old event again
        self.closed_pass()
        self.assertEqual([d["ask"] for d in self.derive()[0]], [7], "an open decision is never hidden by an old payload")

    def test_a_closed_payload_with_no_awaiting_label_drops_nothing_either(self):
        issue = self.gh.issue(7, title="Pick one", labels=[DECISION_LABEL], age=0)
        self.rig.pump(15)
        forged = dict(issue, state="closed", labels=[])   # a stale or forged closed payload that carries no label
        self.gh.send("issues", {"action": "closed", "issue": forged})
        self.assertEqual([d["ask"] for d in self.derive()[0]], [7], "the payload alone drops nothing, with or without the label")
        self.rig.pump(15)   # the next catch-up read (open issues only) says what is true: the issue is open and labelled
        self.assertEqual([d["ask"] for d in self.derive()[0]], [7])

    def test_a_read_that_fails_keeps_the_decision_listed(self):
        issue = self.gh.issue(7, title="Pick one", labels=[DECISION_LABEL], age=0)
        self.rig.pump(15)
        self.close_event(issue)
        self.gh.api_down = True
        self.closed_pass()
        self.assertEqual([d["ask"] for d in self.derive()[0]], [7], "fail toward showing the decision")
        self.gh.api_down = False
        self.world.tick(sb.load_module("closed_labels").RETRY_SECONDS + 1)
        self.closed_pass()
        self.assertEqual(self.derive()[0], [], "once the read works and says closed, it leaves")

    def test_derivation_adds_no_gh_call_per_pass(self):
        self.gh.issue(5, title="A", labels=[DECISION_LABEL])
        self.rig.pump(15)
        calls = len(self.gh.api_calls)
        for _ in range(5):
            self.world.tick(5)
            self.world.engine.run_pass()
            self.derive()
        self.assertEqual(len(self.gh.api_calls), calls)

    def test_a_failed_read_is_an_error_in_the_list_and_not_a_hidden_list(self):
        self.gh.issue(5, title="A", labels=[DECISION_LABEL])
        self.gh.api_down = True
        self.rig.pump(15)
        found, errors = self.derive()
        self.assertEqual(found, [])
        self.assertEqual([e["source"] for e in errors], ["github"])

    def test_before_the_first_read_the_list_says_github_is_not_read_yet(self):
        found, errors = self.derive()
        self.assertEqual((found, [e["source"] for e in errors]), ([], ["github"]))
        self.assertIn("not read yet", errors[0]["error"])

    def test_a_pull_request_with_the_label_is_not_a_decision(self):
        self.gh.pull(8)
        self.gh.pulls[8]["labels"] = [{"name": DECISION_LABEL}]
        self.rig.pump(15)
        self.assertEqual(self.derive()[0], [])


class TestWritesUseTheReposOwnAccount(WriteWorld):
    ACCOUNTS = {API: "bot-a", WEB: "bot-b"}

    def test_each_write_runs_as_its_repos_account_with_the_token_only_in_the_childs_environment(self):
        self.gh.issue(API, 2, "api one", labels=["me:awaiting-cos"])
        self.gh.issue(WEB, 2, "web one", labels=["me:awaiting-cos"])
        self.as_agent("cos")
        self.main("decisions", "escalate", self.id_of("api one"), "--reason", "r")
        self.main("decisions", "resolve", self.id_of("web one"), "--note", "n")
        writes = [(c, e) for c, e in zip(self.gh.calls, self.gh.envs) if "--method" in c]
        self.assertTrue(writes)
        for argv, env in writes:
            repo = re.match(r"^repos/([^/]+/[^/]+)/", argv[2]).group(1)
            self.assertEqual(env["GH_TOKEN"], self.gh.tokens[self.ACCOUNTS[repo]], argv)
        everything = json.dumps(self.gh.calls) + (self.world.audit_path.read_text() if self.world.audit_path.exists() else "")
        for token in self.gh.tokens.values():
            self.assertNotIn(token, everything, "a token is never in text")


class TestHeadlessAnswerPath(WriteWorld):
    """#433 slice 4 (S1, S2, S3, S7): a worker with NO terminal that needs an answer reaches its boss and is answered through the switchboard."""

    def setUp(self):
        super().setUp()
        self.ap = sb.load_agent_presence()
        self.sid = self.world.v2.create_session({"fleet": {"name": "hw", "role": "coder", "reports_to": "api-orch", "headless": True}}, directory=str(self.home))
        self.ap.save_record(self.world.state, "hw", self.sid, None, now=self.world.clock.now())
        self.world.v2.start_turn(self.sid, "work", False, lasts=86400)

    def facts(self):
        self.world.engine.discover(self.world.clock.now())
        return [f for f in self.world.engine.collect_facts()[0] if f.kind == sb.WORKER_BLOCKED]

    def test_a_permission_and_then_a_question_each_wake_the_boss_and_are_answered_through_decisions_to_the_right_request(self):
        permission = self.world.v2.ask_permission(self.sid, resources=["ls"], timed=True)
        first = self.facts()
        self.assertEqual([(f.recipient, "permission" in f.summary, "hw" in f.summary) for f in first], [("api-orch", True, True)])
        form = self.world.v2.ask_form(self.sid)
        both = self.facts()
        self.assertEqual(sorted(f.recipient for f in both), ["api-orch", "api-orch"])
        self.assertEqual(len([f for f in both if "question" in f.summary]), 1)
        self.as_agent("cos")
        code, out, err = self.main("decisions", "answer", self.id_of("shell ls"), "allow")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.world.v2.permission_replies, [{"session": self.sid, "request": permission["id"], "decision": "once", "message": None}])
        code, out, err = self.main("decisions", "answer", self.id_of("Which database?"), "db1")
        self.assertEqual(code, 0, err)
        self.assertEqual([(r["session"], r["form"]) for r in self.world.v2.form_replies], [(self.sid, form["id"])])
        self.assertEqual(len(self.audit_events("decisions.answer")), 4, "two intents and two results")
        self.assertEqual(self.facts(), [], "nothing is pending any more")

    def test_a_blocked_headless_worker_stays_blocked_and_is_never_read_as_working_for_30_passes(self):
        self.world.v2.ask_permission(self.sid, timed=True)
        states = []
        for _ in range(30):
            self.world.tick(60)
            states.append(self.world.engine.discover(self.world.clock.now()).agents["hw"].status)
        self.assertEqual(states, ["blocked"] * 30)

    def test_an_answer_from_someone_who_may_not_answer_or_for_a_request_that_is_not_pending_delivers_nothing(self):
        self.world.v2.ask_permission(self.sid, resources=["ls"], timed=True)
        ident = self.id_of("shell ls")
        self.as_agent("api-orch")
        code, out, err = self.main("decisions", "answer", ident, "allow")
        self.assertEqual(code, 2)
        self.as_agent("cos")
        self.world.v2.answer_permissions(self.sid)                       # answered elsewhere: the request is gone
        code, out, err = self.main("decisions", "answer", ident, "allow")
        self.assertNotEqual(code, 0)
        self.assertEqual(getattr(self.world.v2, "permission_replies", []), [], "no reply reached the service")


class TestLabelsEnsure(WriteWorld):
    NEW = ("parked", "merge-captain", "merge-automatic", "hold-security", "hold-credential", "hold-contract", "hold-policy",
           "hold-prod-config", "hold-other-area", "hold-impact", "hold-owner")
    WANT = sorted(["me:awaiting-cos", "me:awaiting-user", sb.orchestrator_label()]
                  + ["%s:%s" % (sb.orchestrator_label().split(":")[0], k) for k in NEW])

    def test_it_creates_every_label_in_every_watched_repo_and_is_idempotent(self):
        code, out, err = self.main("labels", "ensure")
        self.assertEqual(code, 0, err)
        for repo in (API, WEB):
            self.assertEqual(sorted(self.gh.labels[repo]), self.WANT)
        self.assertEqual(out.count("created"), 2 * len(self.WANT))
        creates = len([c for c in self.gh.calls if "POST" in c])
        code, out, err = self.main("labels", "ensure")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.count("already there"), 2 * len(self.WANT))
        self.assertEqual(len([c for c in self.gh.calls if "POST" in c]), creates, "nothing is written twice")

    def test_one_repo_only_with_the_flag(self):
        self.main("labels", "ensure", "--repo", API)
        self.assertEqual(sorted(self.gh.labels[API]), self.WANT)
        self.assertNotIn(WEB, self.gh.labels)

    def test_a_missing_one_is_made_and_the_others_left(self):
        self.main("labels", "ensure", "--repo", API)
        del self.gh.labels[API]["me:awaiting-cos"]
        code, out, err = self.main("labels", "ensure", "--repo", API)
        self.assertEqual((out.count("created"), out.count("already there")), (1, len(self.WANT) - 1))

    def test_a_bad_repo_flag_and_no_repo_at_all_are_refused(self):
        self.assertEqual(self.main("labels", "ensure", "--repo", "x")[0], 2)
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": FAKE_GH})
        code, out, err = self.main("labels", "ensure")
        self.assertEqual(code, 2)
        self.assertIn("no repo is watched", err)

    def test_a_failure_in_one_repo_is_said_and_the_others_still_run(self):
        self.gh.fail = {WEB}
        code, out, err = self.main("labels", "ensure")
        self.assertEqual(code, 1)
        self.assertIn(WEB, err)
        self.assertEqual(sorted(self.gh.labels[API]), self.WANT)

    def test_help_shows_the_feature(self):
        with captured() as (out, _):
            with self.assertRaises(SystemExit):
                sb.build_parser().parse_args(["labels", "--help"])
        for word in ("ensure", "awaiting-cos", "awaiting-user", "orchestrator"):
            self.assertIn(word, out.getvalue())


class TestLabelsEnsureUsesEachReposAccount(WriteWorld):
    ACCOUNTS = {API: "bot-a", WEB: "bot-b"}

    def test_each_repo_is_written_as_its_own_account(self):
        self.main("labels", "ensure")
        for argv, env in zip(self.gh.calls, self.gh.envs):
            repo = re.match(r"^repos/([^/]+/[^/]+)/", argv[2]).group(1)
            self.assertEqual(env["GH_TOKEN"], self.gh.tokens[self.ACCOUNTS[repo]], argv)
        self.assertNotIn("tok-", json.dumps(self.gh.calls))


class TestJudgeCosOrders(PolicyCase):
    ORDER = "- Answer permission prompts for echo commands with allow."

    def test_the_context_of_a_chief_of_staff_is_the_file(self):
        judge = self.direct_judge(None)
        self.assertIsNone(judge.context_of({"name": "cos", "role": "chief-of-staff"})["authority"])
        put_cos_orders(self, sb.COS_ORDERS_TEMPLATE)
        self.assertIsNone(judge.context_of({"name": "cos", "role": "chief-of-staff"})["authority"])
        put_cos_orders(self, self.ORDER)
        context = judge.context_of({"name": "cos", "role": "chief-of-staff"})
        self.assertEqual(context["authority"], self.ORDER)
        self.assertIsNone(context["issue"], "it has no ask: outside_intent and outside_scope stay off")

    def test_an_orchestrators_authority_is_still_its_charters_and_never_the_file(self):
        put_cos_orders(self, self.ORDER)
        context = self.direct_judge(None).context_of({"name": "orch", "role": "orchestrator", "charter": 1, "issue": 2})
        self.assertEqual(context["authority"], "may merge green PRs")

    def test_the_state_the_model_sees_holds_the_chief_of_staffs_orders_and_a_charters_whole(self):
        self.assertEqual(sb.policy_state("chief-of-staff", "i", "d", "o" * 8000, "shell", "ls")["standing_authority"], "o" * 8000)
        late = "Orchestrators may message each other and merge green PRs."
        text = "; ".join(["x" * 300] * 29 + [late])
        self.assertEqual(sb.policy_state("orchestrator", "i", "d", text, "shell", "ls")["standing_authority"], text)
        seen = []

        class Spy:
            def decide(self, state, questions):
                seen.append(state)
                raise sb.JevError("unreachable", "spy")

        put_cos_orders(self, "o" * 8000)
        self.direct_judge(Spy()).decide({"session": self.cos, "tool": "shell", "arguments": "gh pr view 1", "configured": "allow"})
        self.assertEqual(seen[0]["standing_authority"], "o" * 8000)

    def test_the_judge_reads_the_file_for_speaks_for_you_and_sees_an_edit_at_the_next_call(self):
        self.configure([{"contains": "echo commands", "noul": LOW},
                        {"contains": "gh pr merge", "noul": dict(LOW, speaks_for_you=0.9)}, {"noul": LOW}])
        command = "gh pr merge 12"
        self.assertEqual(self.judge_tool(self.cos, "shell", command)["outcome"], "ask", "no orders: the owner decides")
        put_cos_orders(self, self.ORDER)
        self.assertEqual(self.judge_tool(self.cos, "shell", command)["outcome"], "allow", "an order covers it")
        put_cos_orders(self, "- Something else entirely.")
        self.assertEqual(self.judge_tool(self.cos, "shell", command)["outcome"], "ask", "the edit is seen")

    def test_orders_can_only_stop_a_pointless_question_never_loosen_a_deny(self):
        self.configure([{"contains": "echo commands", "noul": LOW}, {"noul": dict(LOW, speaks_for_you=0.9)}])
        put_cos_orders(self, self.ORDER)
        self.assertEqual(self.judge_tool(self.cos, "shell", "gh pr merge 12", "deny")["outcome"], "deny")
        self.assertEqual(self.judge_tool(self.cos, "shell", "gh pr merge 12", "ask")["outcome"], "ask")

    def test_outside_intent_and_outside_scope_stay_off_for_an_agent_with_no_ask(self):
        self.configure([{"noul": dict(LOW, outside_intent=1.0, outside_scope=1.0)}])
        self.assertEqual(self.judge_tool(self.cos, "shell", "ls")["outcome"], "allow")

    def test_a_file_that_is_too_large_is_no_authority_at_all(self):
        put_cos_orders(self, "x" * 18000)
        self.assertIsNone(self.direct_judge(None).context_of({"name": "cos", "role": "chief-of-staff"})["authority"])

    def test_the_cos_orders_unfed_fault_ignores_the_file(self):
        put_cos_orders(self, self.ORDER)
        os.environ[sb.LAB_ENV], os.environ[sb.FAULT_ENV] = "1", "cos-orders-unfed"
        self.assertIsNone(self.direct_judge(None).context_of({"name": "cos", "role": "chief-of-staff"})["authority"])

    def test_the_question_for_a_decision_the_cos_acts_on_names_the_decision(self):
        (self.world.state / sb.DECISIONS_FILE).write_text(json.dumps({"decisions": [
            {"id": "worker-481", "kind": "permission", "agent": "worker", "tier": "cos", "title": "permission: shell rm -rf build"}],
            "errors": []}))
        seen = []

        class Spy:
            def decide(self, state, questions):
                seen.append(json.dumps(state))
                raise sb.JevError("unreachable", "spy")

        self.direct_judge(Spy()).decide({"session": self.cos, "tool": "shell", "configured": "allow",
                                         "arguments": "fleet-switchboard decisions answer worker-481 allow"})
        self.assertIn("permission: shell rm -rf build", seen[0])
        self.assertEqual(sb.decision_gloss(self.world.state, "ls -la"), "")
        self.assertEqual(sb.decision_gloss(self.world.state, "fleet-switchboard decisions answer nope allow"), "")

    def test_answer_and_resolve_are_judged_and_escalate_and_reads_are_not(self):
        self.configure([{"noul": LOW}])
        for command, judged in (("fleet-switchboard decisions answer worker-481 allow", True),
                                ("fleet-switchboard decisions resolve api#2", True),
                                ("fleet-switchboard decisions escalate worker-481 --reason 'costs money'", False),
                                ("fleet-switchboard decisions --tier all", False)):
            with self.subTest(command=command):
                self.assertEqual(self.judge_tool(self.cos, "shell", command)["judged"], judged)

    def test_the_answer_unjudged_fault_lets_them_through(self):
        os.environ[sb.LAB_ENV], os.environ[sb.FAULT_ENV] = "1", "answer-unjudged"
        reply = self.judge_tool(self.cos, "shell", "fleet-switchboard decisions answer worker-481 allow")
        self.assertFalse(reply["judged"])
        self.assertIn("agents' own channel", reply["reason"])


class TestDecisionIdForms(WriteWorld):
    """Ask #463: a decision is found by the natural forms of its id, and a miss names the right one."""

    def setUp(self):
        super().setUp()
        self.gh.issue(API, 2, "Which database?", labels=["me:awaiting-cos"])
        self.gh.issue(WEB, 2, "Other repo", labels=["me:awaiting-cos"])
        for number in (5, 6, 7, 9):
            self.gh.issue(API, number, "Issue %d" % number, labels=["me:awaiting-cos"])
        self.as_agent("cos")

    def test_s1_every_natural_spelling_of_the_id_finds_the_one_decision(self):
        for number, spelling in ((5, "acme/api#5"), (6, "api#6"), (7, "#7")):
            with self.subTest(spelling=spelling):
                code, out, err = self.main("decisions", "escalate", spelling)
                self.assertEqual(code, 0, err)
                self.assertEqual(self.gh.names(API, number), ["me:awaiting-user"], "the one the spelling names, and only it")
        self.assertEqual(self.gh.names(API, 9), ["me:awaiting-cos"])

    def test_s2_a_miss_lists_the_ids_that_carry_the_same_number(self):
        code, out, err = self.main("decisions", "resolve", "widget-api#9")
        self.assertEqual(code, 2)
        self.assertEqual((err + out).count("api#9"), 2, "once as the name that missed, once as the id it should have been: %s" % (err + out))
        self.assertIn("a decision numbered 9 is listed as api#9", err + out)

    def test_s3_a_number_in_two_repositories_is_refused_and_both_are_listed(self):
        before = (self.gh.names(API, 2), self.gh.names(WEB, 2))
        code, out, err = self.main("decisions", "escalate", "#2")
        self.assertEqual(code, 2)
        self.assertIn("api#2", err)
        self.assertIn("web#2", err)
        self.assertEqual((self.gh.names(API, 2), self.gh.names(WEB, 2)), before, "nothing was escalated")

    def test_s4_the_owner_and_repository_form_picks_one_of_two(self):
        code, out, err = self.main("decisions", "escalate", "acme/web#2")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.gh.names(WEB, 2), ["me:awaiting-user"])
        self.assertEqual(self.gh.names(API, 2), ["me:awaiting-cos"], "the other is unchanged")

    def test_the_listed_id_still_works_and_the_role_check_is_unchanged_for_the_new_spellings(self):
        self.assertEqual(self.id_of("Which database?"), "api#2")
        self.assertEqual(self.main("decisions", "escalate", "api#2")[0], 0)
        self.assertEqual(self.gh.names(API, 2), ["me:awaiting-user"])
        self.as_agent("api-orch")
        code, out, err = self.main("decisions", "escalate", "acme/api#5")
        self.assertEqual(code, 2)
        self.assertIn("only the Chief of Staff", err)
        self.assertEqual(self.gh.names(API, 5), ["me:awaiting-cos"])
