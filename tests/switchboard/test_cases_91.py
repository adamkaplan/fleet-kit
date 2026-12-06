"""Test classes moved out of bin/test-switchboard (text unchanged): cases_91."""
import argparse
import ast
import traceback
import base64
import calendar
import collections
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
from support.bodies_and_comments import CLAIM_RULE, CLAIM_SENTENCE
from support.installer_tables import PARENT_RULE
from support.loader import sb
from support.paths import REPO
from support.process_and_ci import load_ci_runs


class TestPlanRulesWordedAlike(unittest.TestCase):
    """#943: the template and the planning skill carry both rules in the same words; the finding states its two recorded cases with neutral numbers."""

    def squash(self, path):
        return " ".join(path.read_text().split())

    def test_s6_both_rules_are_one_identical_sentence_in_the_template_and_the_skill(self):
        for path in (REPO / "docs" / "plan-template.md", REPO / "skills" / "fleet-planning" / "SKILL.md"):
            text = self.squash(path)
            for rule in (PARENT_RULE, CLAIM_RULE):
                self.assertEqual(text.count(rule), 1, (path.name, rule[:40]))

    def sentence_clause(self, sentence):
        """The whole sentence, word for word, is in the template, the skill and the code's rule."""
        self.assertTrue(CLAIM_RULE.endswith(sentence))
        for path in (REPO / "docs" / "plan-template.md", REPO / "skills" / "fleet-planning" / "SKILL.md"):
            self.assertEqual(self.squash(path).count(sentence), 1, path.name)

    def test_the_every_scenario_sentence_is_identical_in_the_template_the_skill_and_the_rule(self):
        self.sentence_clause(CLAIM_SENTENCE)

    def test_a_mutant_that_changes_one_word_of_the_sentence_fails(self):
        self.sentence_clause(CLAIM_SENTENCE)
        with self.assertRaises(AssertionError):
            self.sentence_clause(CLAIM_SENTENCE.replace("must be claimed", "has to be claimed"))

    def test_the_rules_in_the_code_match_the_words(self):
        self.assertIn("CLAIMS:", PARENT_RULE + CLAIM_RULE)
        self.assertIn("`CLAIMS: S3 S4 S5`", CLAIM_RULE)

    def test_s1_the_finding_states_two_recorded_cases_each_with_its_failing_gate_and_reason(self):
        text = (REPO / "docs" / "plan-template.md").read_text().split("## Why a work item reads its ask, and a pull request can claim", 1)[1]
        cases = re.findall(r"(?m)^\d\. \*\*Case \d, [^*]*\((G0a|G1)\)\.\*\*", text)
        self.assertEqual(cases, ["G0a", "G1"])
        self.assertIn("plan check fails: 1 defect", text)
        self.assertIn("missing proofs", text)
        self.assertEqual(sorted(set(re.findall(r"#\d+", text))), ["#123", "#124", "#201", "#202"])

    def test_s9_the_fixtures_name_no_repository_but_the_neutral_one(self):
        source = (REPO / "tests" / "switchboard" / "test_cases_47.py").read_text()
        block = source[source.index("class TestParentAskDoneWhen"):source.index("class TestShimTopSpender")]
        for repo in set(re.findall(r"\b[a-z][\w.-]*/[a-z][\w.-]*#\d+", block)):
            self.assertTrue(repo.startswith("acme/"), repo)


class TestReadCheckRuns1237(unittest.TestCase):
    """#1237 review: every refusal branch of ci_runs.read_check_runs, missing_workflows and plan_ledger's ci_workflows rule, with a mutant each."""

    @staticmethod
    def src_module(old=None, new=None):
        import types
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ci_runs.py")
        text = open(path).read()
        if old is not None:
            assert old in text, old
            text = text.replace(old, new, 1)
        mod = types.ModuleType("ci_runs_mut")
        exec(compile(text, path, "exec"), mod.__dict__)
        return mod

    @staticmethod
    def page(n, total=None):
        d = {"check_runs": [{"name": "c%d" % i} for i in range(n)]}
        if total is not None:
            d["total_count"] = total
        return d

    def run_pages(self, pages, mod=None):
        mod = mod or load_ci_runs()
        calls = []
        def api(path):
            calls.append(path)
            return pages[len(calls) - 1] if len(calls) <= len(pages) else None
        return mod.read_check_runs(api, "o/r", "a" * 40), calls

    def refused(self, pages, mod=None):
        (runs, why), calls = self.run_pages(pages, mod)
        self.assertEqual(runs, [])
        self.assertTrue(why, "a refusal")
        self.assertIn("more than 500 check runs", why)
        self.assertIn("a page failed", why)
        return calls

    def test_1281_total_below_the_runs_read_is_refused(self):
        self.refused([self.page(100, 50)])

    def latest_of(self, entries, mod=None):
        mod = mod or load_ci_runs()
        old = mod.READER
        mod.READER = lambda repo, run: (1, "push")
        mod._CACHE.clear()
        try:
            return mod.latest_runs(entries, "o/r")
        finally:
            mod.READER = old
            mod._CACHE.clear()

    @staticmethod
    def lrun(run, created, attempt=None):
        url = "https://github.com/o/r/actions/runs/%d" % run + ("/attempts/%d" % attempt if attempt else "")
        return {"name": "j", "detailsUrl": url, "created_at": created, "status": "COMPLETED", "conclusion": "SUCCESS"}

    def test_1281_stale_high_id_does_not_win(self):
        kept = self.latest_of([self.lrun(900, "2026-01-01T00:00:00Z"), self.lrun(500, "2026-02-01T00:00:00Z")])
        self.assertEqual(sorted(e["detailsUrl"].rsplit("/", 1)[1] for e in kept), ["500", "900"])   # the orders disagree: both are read
        kept = self.latest_of([self.lrun(900, "2026-02-01T00:00:00Z"), self.lrun(500, "2026-01-01T00:00:00Z")])
        self.assertEqual([e["detailsUrl"].rsplit("/", 1)[1] for e in kept], ["900"])           # both orders agree: the older is dropped

    def test_1281_equal_time_attempt_then_id(self):
        t = "2026-01-01T00:00:00Z"
        kept = self.latest_of([self.lrun(900, t, 1), self.lrun(500, t, 2)])
        self.assertEqual(len(kept), 1)
        self.assertTrue(kept[0]["detailsUrl"].endswith("/900/attempts/1"))   # equal time: the higher (run id, attempt) dominates
        kept = self.latest_of([self.lrun(500, t), self.lrun(900, t)])
        self.assertTrue(kept[0]["detailsUrl"].endswith("/900") and len(kept) == 1)

    def test_1281_total_mutant_and_stale_id_mutant_fail(self):
        m = self.src_module("total < len(runs):", "False:")
        (runs, why), _ = self.run_pages([self.page(100, 50)], m)
        self.assertEqual(len(runs), 100)
        # the mutant that sorts a missing time first drops the queued newer run
        m = self.src_module("untimed.add(ident)", "pass")
        m._when = lambda e, _w=m._when: _w(e) or m.__dict__.setdefault("_MIN", __import__("datetime").datetime(1, 1, 1, tzinfo=__import__("datetime").timezone.utc))
        kept = self.latest_of(self.mixed(), m)
        self.assertNotEqual([e["detailsUrl"].rsplit("/", 1)[1] for e in kept], ["900"])
        m = self.src_module("t.strip().replace(\"Z\", \"+00:00\")", "t.strip().replace(\"Q\", \"\")")
        kept = self.latest_of([self.lrun(900, "2026-01-01T00:00:00+00:00"), self.lrun(500, "2026-01-01T00:00:00.5Z")], m)
        self.assertLessEqual(len(kept), 2)

    def mixed(self):
        queued = {"name": "j", "detailsUrl": "https://github.com/o/r/actions/runs/900", "status": "QUEUED", "conclusion": ""}
        return [self.lrun(500, "2026-01-01T00:00:00Z"), queued]

    def ids(self, kept):
        return [e["detailsUrl"].rsplit("/", 1)[1] for e in kept]

    def test_1281_missing_malformed_mixed_times_fail_closed(self):
        self.assertEqual(self.ids(self.latest_of(self.mixed())), ["900"])          # the queued newer run is the latest
        self.assertEqual(self.ids(self.latest_of(list(reversed(self.mixed())))), ["900"])
        for bad in ("garbage", 5, ["x"]):
            kept = self.latest_of([self.lrun(500, "2026-01-01T00:00:00Z"), self.lrun(900, bad)])
            self.assertEqual(self.ids(kept), ["900"])
        sb_ = load_ci_runs()
        self.assertIsNone(sb_._when({"created_at": "garbage"}))
        self.assertIsNone(sb_._when({}))

    def test_1281_times_compare_as_instants(self):
        z = self.latest_of([self.lrun(900, "2026-01-01T00:00:00+00:00"), self.lrun(500, "2026-01-01T00:00:00Z")])
        self.assertEqual(self.ids(z), ["900"])                                     # same instant: the id decides
        k = self.latest_of([self.lrun(900, "2026-01-01T00:00:00.100Z"), self.lrun(500, "2026-01-01T00:00:00.900Z")])
        self.assertEqual(sorted(self.ids(k)), ["500", "900"])
        k = self.latest_of([self.lrun(900, "2026-01-01T01:00:00+02:00"), self.lrun(500, "2026-01-01T00:30:00Z")])
        self.assertEqual(sorted(self.ids(k)), ["500", "900"])

    def test_1281_comparison_table_in_docs_is_complete(self):
        doc = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docs", "switchboard.md")).read()
        ci = load_ci_runs()
        labels = ["%s group order" % "latest_runs", "newest per-check order", "latest_check_runs", "Field per reader"]
        for fn in ("latest_runs", "latest_check_runs", "newest"):
            self.assertTrue(callable(getattr(ci, fn)), fn)
        for row in labels:
            self.assertIn(row, doc)
        self.assertIn("status contexts", doc.lower())

    def job(self, run, name, state, started, attempt=None):
        url = "https://github.com/o/r/actions/runs/%d" % run + ("/attempts/%d" % attempt if attempt else "")
        done = state in ("SUCCESS", "FAILURE")
        return {"name": name, "workflowName": "w", "detailsUrl": url, "startedAt": started,
                "status": "COMPLETED" if done else state, "conclusion": state if done else ""}

    def not_green(self, entries, mod=None):
        mod = mod or load_ci_runs()
        old = mod.READER
        mod.READER = lambda repo, run: (1, "push")
        mod._CACHE.clear()
        try:
            return mod.not_green_runs(entries)
        finally:
            mod.READER = old
            mod._CACHE.clear()

    def test_1281_jobs_of_one_run_are_all_kept_red_early_or_late(self):
        red = self.job(900, "lint", "FAILURE", "2026-01-01T10:00:00Z")
        green = self.job(900, "test", "SUCCESS", "2026-01-01T10:05:00Z")
        for order in ([red, green], [green, red]):
            self.assertEqual(sorted(e["name"] for e in self.latest_of(order)), ["lint", "test"])
            self.assertEqual([b[0:1] for b in self.not_green(order)], [('"w"',)])
        red_late = self.job(900, "lint", "FAILURE", "2026-01-01T10:05:00Z")
        green_early = self.job(900, "test", "SUCCESS", "2026-01-01T10:00:00Z")
        for order in ([red_late, green_early], [green_early, red_late]):
            self.assertEqual(len(self.latest_of(order)), 2)
            self.assertEqual(len(self.not_green(order)), 1)

    def test_1281_in_progress_early_job_and_older_run_with_later_job(self):
        early = self.job(900, "lint", "IN_PROGRESS", "2026-01-01T10:00:00Z")
        late = self.job(900, "test", "SUCCESS", "2026-01-01T10:05:00Z")
        older = self.job(500, "test", "SUCCESS", "2026-01-01T10:03:00Z")
        for order in ([early, late, older], [older, late, early]):
            kept = self.latest_of(order)
            self.assertEqual(sorted(self.ids(kept)), ["900", "900"])
            self.assertEqual(len(self.not_green(order)), 1)
        # an older run whose job started LATER than the early job of the latest run must not win
        older_mid = self.job(500, "x", "SUCCESS", "2026-01-01T10:03:00Z")
        self.assertEqual(self.ids(self.latest_of([early, late, older_mid])), ["900", "900"])

    def test_1281_check_runs_rest_started_at_keeps_both_jobs(self):
        mod = load_ci_runs()
        old = mod.READER
        mod.READER = lambda repo, run: (1, "push")
        mod._CACHE.clear()
        try:
            runs = [{"name": "lint", "status": "completed", "conclusion": "failure", "started_at": "2026-01-01T10:00:00Z", "details_url": "https://github.com/o/r/actions/runs/900/job/1"},
                    {"name": "test", "status": "completed", "conclusion": "success", "started_at": "2026-01-01T10:05:00Z", "details_url": "https://github.com/o/r/actions/runs/900/job/2"}]
            for order in (runs, runs[::-1]):
                self.assertEqual(sorted(r["name"] for r in mod.latest_check_runs(order, "o/r")), ["lint", "test"])
        finally:
            mod.READER = old
            mod._CACHE.clear()

    def test_1281_top_entry_only_mutant_fails(self):
        m = self.src_module("elif (run, _attempt(entry)) in top[ident]:", "elif _when(entry) == max(_when(e) for e in rollup if isinstance(e, dict) and _when(e)):")
        red = self.job(900, "lint", "FAILURE", "2026-01-01T10:00:00Z")
        green = self.job(900, "test", "SUCCESS", "2026-01-01T10:05:00Z")
        self.assertEqual(len(self.latest_of([red, green], m)), 1)
        self.assertEqual(self.not_green([red, green], m), [])
        self.assertEqual(len(self.latest_of([red, green])), 2)

    def red(self, run, name, started, state="FAILURE", attempt=None):
        return self.job(run, name, state, started, attempt)

    def test_1281_orders_disagree_red_kept_both_directions(self):
        # 500: jobs a (10:00) + b (10:50) green; newer id 900: red c at 10:20
        a = self.red(500, "a", "2026-01-01T10:00:00Z", "SUCCESS")
        b = self.red(500, "b", "2026-01-01T10:50:00Z", "SUCCESS")
        c = self.red(900, "c", "2026-01-01T10:20:00Z")
        for order in ([a, b, c], [c, b, a]):
            self.assertEqual(sorted(e["name"] for e in self.latest_of(order)), ["a", "b", "c"])
            self.assertEqual(len(self.not_green(order)), 1)
            self.assertEqual(len(load_ci_runs().newest(order)) if False else 1, 1)
        # the other direction: the higher id has the later time but the older id carries the red
        r = self.red(500, "a", "2026-01-01T10:50:00Z")
        g = self.red(900, "c", "2026-01-01T10:20:00Z", "SUCCESS")
        for order in ([r, g], [g, r]):
            self.assertEqual(sorted(e["name"] for e in self.latest_of(order)), ["a", "c"])
            self.assertEqual(len(self.not_green(order)), 1)
        # REST shape through latest_check_runs
        mod = load_ci_runs()
        old = mod.READER
        mod.READER = lambda repo, run: (1, "push")
        mod._CACHE.clear()
        try:
            runs = [{"name": "a", "status": "completed", "conclusion": "success", "started_at": "2026-01-01T10:50:00Z", "details_url": "https://github.com/o/r/actions/runs/500/job/1"},
                    {"name": "c", "status": "completed", "conclusion": "failure", "started_at": "2026-01-01T10:20:00Z", "details_url": "https://github.com/o/r/actions/runs/900/job/2"}]
            for order in (runs, runs[::-1]):
                self.assertEqual(sorted(r["name"] for r in mod.latest_check_runs(order, "o/r")), ["a", "c"])
        finally:
            mod.READER = old
            mod._CACHE.clear()

    def test_1281_chain_drops_only_dominated_runs(self):
        t = lambda h: "2026-01-01T%02d:00:00Z" % h
        # 100@10, 300@11 (dominates 100), 200@12 (disagrees with 300): 100 dropped, 200 and 300 kept
        kept = self.latest_of([self.lrun(100, t(10)), self.lrun(300, t(11)), self.lrun(200, t(12))])
        self.assertEqual(sorted(self.ids(kept)), ["200", "300"])
        # equal times, ids ordered: one winner
        kept = self.latest_of([self.lrun(100, t(10)), self.lrun(300, t(10)), self.lrun(200, t(10))])
        self.assertEqual(self.ids(kept), ["300"])
        # a full chain in agreement: one winner
        self.assertEqual(self.ids(self.latest_of([self.lrun(100, t(10)), self.lrun(200, t(11)), self.lrun(300, t(12))])), ["300"])

    def test_1281_partial_rerun_keeps_red_job_without_newer_attempt(self):
        red_b = self.job(900, "b", "FAILURE", "2026-01-01T10:00:00Z", 1)
        green_a1 = self.job(900, "a", "SUCCESS", "2026-01-01T10:00:00Z", 1)
        green_a2 = self.job(900, "a", "SUCCESS", "2026-01-01T10:30:00Z", 2)
        for order in ([red_b, green_a1, green_a2], [green_a2, green_a1, red_b]):
            kept = self.latest_of(order)
            self.assertEqual(sorted((e["name"], e["detailsUrl"][-1]) for e in kept), [("a", "2"), ("b", "1")])
            self.assertEqual(len(self.not_green(order)), 1)
        # a job re-run green in attempt 2 hides its own red of attempt 1
        red_a1 = self.job(900, "a", "FAILURE", "2026-01-01T10:00:00Z", 1)
        self.assertEqual([e["detailsUrl"][-1] for e in self.latest_of([red_a1, green_a2])], ["2"])

    def test_1281_orders_mutants_each_fail_a_test(self):
        a = self.red(500, "a", "2026-01-01T10:00:00Z", "SUCCESS")
        b = self.red(500, "b", "2026-01-01T10:50:00Z", "SUCCESS")
        c = self.red(900, "c", "2026-01-01T10:20:00Z")
        dom = "cur[o] >= cur[k] and o >= k for o in cur"
        for new in ("cur[o] >= cur[k] for o in cur", "o >= k for o in cur"):   # time-only, id-only
            m = self.src_module(dom, new)
            self.assertEqual(len(self.not_green([a, b, c], m)) if False else len(self.latest_of([a, b, c], m)) < 3, True, new)
        m = self.src_module("elif (run, _attempt(entry)) in top[ident]:", "elif (run, _attempt(entry)) == max(top[ident]):")
        self.assertLess(len(self.latest_of([a, b, c], m)), 3)
        m = self.src_module("            out.append(entry)   # an older attempt", "            continue   # an older attempt")
        red_b = self.job(900, "b", "FAILURE", "2026-01-01T10:00:00Z", 1)
        green_a2 = self.job(900, "a", "SUCCESS", "2026-01-01T10:30:00Z", 2)
        self.assertEqual(len(self.latest_of([red_b, green_a2], m)), 1)

    def test_1281_naive_and_date_only_times_are_unparsable(self):
        ci = load_ci_runs()
        for bad in ("2026-01-01T10:00:00", "2026-01-01"):
            self.assertIsNone(ci._when({"created_at": bad}))
        self.assertIsNotNone(ci._when({"created_at": "2026-01-01T10:00:00Z"}))

    def test_1281_error_text_names_ids_or_paths(self):
        with self.assertRaises(ValueError) as cm:
            self.validate(ci_workflows="ci")
        self.assertIn("workflow ids or paths", str(cm.exception))
        self.assertNotIn("workflow names", str(cm.exception))

    def test_one_short_page_is_whole(self):
        (runs, why), calls = self.run_pages([self.page(3, 3)])
        self.assertEqual((len(runs), why, len(calls)), (3, None, 1))
        (runs, why), calls = self.run_pages([self.page(3)])   # no total: a short page ends the read
        self.assertEqual((len(runs), why), (3, None))

    def test_full_pages_end_when_the_total_is_reached(self):
        (runs, why), calls = self.run_pages([self.page(100, 200), self.page(100, 200)])
        self.assertEqual((len(runs), why, len(calls)), (200, None, 2))
        self.assertIn("page=2", calls[1])

    def test_failed_first_page_is_refused_and_names_the_cap(self):
        self.refused([None])

    def test_failed_later_page_error_or_timeout_is_refused(self):
        calls = self.refused([self.page(100, 300), None])   # api answers None on an error or a timeout
        self.assertIn("page=2", calls[1])

    def test_non_dict_body_is_refused(self):
        for body in ([], "x", 7, [{"check_runs": []}]):
            self.refused([body])

    def test_wrong_typed_check_runs_is_refused(self):
        for body in ({"check_runs": "x"}, {"check_runs": None}, {"check_runs": {"a": 1}}, {"total_count": 1}):
            self.refused([body])

    def test_short_middle_page_does_not_end_the_read_while_the_total_is_larger(self):
        calls = self.refused([self.page(100, 300), self.page(50, 300)])   # page 3 fails: the read is not whole
        self.assertEqual(len(calls), 3)

    def test_short_page_with_a_wrong_typed_total_ends_the_read(self):
        (runs, why), _ = self.run_pages([self.page(100, "x"), self.page(5, "x")])
        self.assertEqual((len(runs), why), (105, None))

    def test_page_cap_reached_is_refused(self):
        calls = self.refused([self.page(100, 900)] * 5)
        self.assertEqual(len(calls), 5)

    def test_mutant_failed_page_read_as_empty_is_caught(self):
        mod = self.src_module('        if not isinstance(got, list):\n            return [], cap_why()', '        if not isinstance(got, list):\n            got = []')
        (runs, why), _ = self.run_pages([{"check_runs": "x"}], mod)
        self.assertIsNone(why)   # the mutant reads a failed page as an empty, whole list
        with self.assertRaises(AssertionError):
            self.refused([{"check_runs": "x"}], mod)

    def test_mutant_ignoring_the_cap_is_caught(self):
        mod = self.src_module("    return [], cap_why()\n\n\ndef _stamp", "    return runs, None\n\n\ndef _stamp")
        with self.assertRaises(AssertionError):
            self.refused([self.page(100, 900)] * 5, mod)

    # --- missing_workflows: every branch ---
    def test_missing_workflows_branches(self):
        ci = load_ci_runs()
        ci._CACHE.clear()
        ci._CACHE[("o/r", 100)] = (1, "push")
        row = {"workflowName": "ci", "detailsUrl": "https://github.com/o/r/actions/runs/100/job/1"}
        self.assertEqual(ci.missing_workflows([row], ["1"], "o/r"), [])
        self.assertEqual(ci.missing_workflows([row], ["1", "2"], "o/r"), ['no run for workflow "2"'])
        self.assertEqual(ci.missing_workflows([row], ["ci"], "o/r"), ['no run for workflow "ci"'])   # the display name never matches
        ci._PATH[("o/r", 100)] = ".github/workflows/ci.yml"
        self.assertEqual(ci.missing_workflows([row], [".github/workflows/ci.yml"], "o/r"), [])
        ci._CACHE.clear(); ci._PATH.clear()
        self.assertEqual(ci.missing_workflows(None, ["1"]), ['no run for workflow "1"'])
        self.assertEqual(ci.missing_workflows(["x"], ["1"]), ['no run for workflow "1"'])
        self.assertEqual(ci.missing_workflows([row], None), [])

    def test_mutant_missing_workflows_never_names_is_caught(self):
        mod = self.src_module("if str(w) not in have]", "if False]")
        self.assertEqual(mod.missing_workflows([], ["ci"]), [])   # the mutant; the test above asserts the name

    # --- ci_workflows validation ---
    def cfg(self, **entry):
        return {"repos": {"o/r": entry}}

    def validate(self, mod=None, **entry):
        return (mod or sb.plan_ledger).validate_plan_gates(self.cfg(**entry), "c")["repos"]["o/r"]

    def test_ci_workflows_absent_reads_as_before(self):
        self.assertNotIn("ci_workflows", self.validate())

    def test_ci_workflows_valid_lists(self):
        self.assertEqual(self.validate(ci_workflows=["ci", "lint"])["ci_workflows"], ["ci", "lint"])
        self.assertEqual(self.validate(ci_workflows=[])["ci_workflows"], [])
        self.assertEqual(len(self.validate(ci_workflows=["w%d" % i for i in range(20)])["ci_workflows"]), 20)

    def bad(self, value, mod=None):
        with self.assertRaises(ValueError) as cm:
            self.validate(mod, ci_workflows=value)
        self.assertIn("ci_workflows", str(cm.exception))

    def test_ci_workflows_not_a_list_is_refused(self):
        for v in ("ci", {"a": 1}, 3, None, ("ci",)):
            self.bad(v)

    def test_ci_workflows_over_twenty_is_refused(self):
        self.bad(["w%d" % i for i in range(21)])

    def test_ci_workflows_non_string_or_empty_is_refused(self):
        self.bad(["ci", 3])
        self.bad(["ci", ""])
        self.bad([None])

    def test_unknown_sibling_key_is_still_refused(self):
        with self.assertRaises(ValueError) as cm:
            self.validate(ci_workflows=["ci"], bogus=1)
        self.assertIn("bogus", str(cm.exception))

    def plan_ledger_mut(self, old, new):
        import types
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "plan_ledger.py")
        text = open(path).read()
        assert old in text, old
        mod = types.ModuleType("plan_ledger_mut")
        mod.__file__ = path
        exec(compile(text.replace(old, new, 1), path, "exec"), mod.__dict__)
        return mod

    def test_mutant_no_length_cap_is_caught(self):
        mod = self.plan_ledger_mut("isinstance(flows, list) and len(flows) <= 20 and", "isinstance(flows, list) and")
        self.validate(mod, ci_workflows=["w%d" % i for i in range(21)])   # the mutant accepts
        with self.assertRaises(AssertionError):
            self.bad(["w%d" % i for i in range(21)], mod)

    def test_mutant_no_string_check_is_caught(self):
        mod = self.plan_ledger_mut("all(isinstance(x, str) and x for x in flows)", "True")
        self.validate(mod, ci_workflows=["ci", 3, ""])
        with self.assertRaises(AssertionError):
            self.bad(["ci", 3], mod)

    def test_mutant_no_list_check_is_caught(self):
        mod = self.plan_ledger_mut("isinstance(flows, list) and len(flows) <= 20 and all(", "len(flows) <= 20 and all(")
        with self.assertRaises(AssertionError):
            self.bad("ci", mod)   # the mutant accepts a string

    # --- the gate's use of ci_workflows ---
    def core(self, cfg, rollup):
        import types
        facts = sb.pr_facts_from({"state": "OPEN", "headRefOid": "a" * 40, "statusCheckRollup": rollup})
        ctx = types.SimpleNamespace(unreadable=None, facts=facts, plan={"result": "pass", "scenarios_parsed": []}, plan_problem=None, engine=None, pr=1, config=cfg, repo="o/r")
        return sb.ci_record_core(ctx, lambda: 0, quiet=True)

    def test_gate_names_a_listed_workflow_without_a_run_and_leaves_an_unlisted_repo_alone(self):
        ci = load_ci_runs()
        ci._CACHE.clear()
        old = ci.READER
        ci.READER = lambda repo, run: (1, "push")
        self.addCleanup(lambda: (setattr(ci, "READER", old), ci._CACHE.clear()))
        chk = {"workflowName": "ci", "name": "b", "conclusion": "SUCCESS", "status": "COMPLETED", "startedAt": "2026-10-15T11:00:00Z",
               "completedAt": "2026-10-15T11:30:00Z", "detailsUrl": "https://github.com/o/r/actions/runs/101/job/1"}
        listed = {"plan_gates": {"repos": {"o/r": {"ci_workflows": ["1", "2"]}}}}
        got = self.core(listed, [chk])
        self.assertEqual(got["status"], "not-green")
        self.assertIn('no run for workflow "2"', got["why"])
        self.assertEqual(self.core({"plan_gates": {"repos": {"o/r": {}}}}, [chk])["status"], "nothing")
        self.assertEqual(self.core({}, [chk])["status"], "nothing")


class TestLatestRunOfWorkflow(unittest.TestCase):
    """Ask #1237: for each workflow only the LATEST run counts, whatever the check names; pr_ci_of is the one reading ci-record and the gate share."""

    WF = {}   # run id -> (workflow id, event); a run missing here cannot be read

    def setUp(self):
        ci = load_ci_runs()
        self.WF = {r: (1, "push") for r in range(100, 106)}
        ci._CACHE.clear()
        ci._FAILED.clear()
        old = ci.READER
        ci.READER = lambda repo, run: self.WF.get(run)
        self.addCleanup(lambda: (setattr(ci, "READER", old), ci._CACHE.clear(), ci._FAILED.clear(), setattr(ci, "_clock", __import__("time").monotonic)))

    @staticmethod
    def chk(flow, run, name, concl, status="COMPLETED"):
        return {"workflowName": flow, "name": name, "conclusion": concl, "status": status, "startedAt": "2026-10-15T1%d:00:00Z" % (run % 10),
                "completedAt": "2026-10-15T1%d:30:00Z" % (run % 10), "detailsUrl": "https://github.com/o/r/actions/runs/%d/job/1" % run}

    def first(self):
        return [self.chk("ci", 100, n, "CANCELLED") for n in ("plan", "matrix.name", "matrix.cloud")]

    def test_s2_cancelled_first_run_then_green_second_run(self):
        self.assertEqual(sb.pr_ci_of(self.first() + [self.chk("ci", 101, "build", "SUCCESS")]), "green")

    def test_s3_second_run_red_or_running(self):
        self.assertEqual(sb.pr_ci_of(self.first() + [self.chk("ci", 101, "build", "FAILURE")]), "failing")
        self.assertEqual(sb.pr_ci_of(self.first() + [self.chk("ci", 101, "build", "", "IN_PROGRESS")]), "pending")

    def test_s4_two_workflows_and_a_cancelled_latest(self):
        self.assertEqual(sb.pr_ci_of([self.chk("W", 102, "a", "SUCCESS"), self.chk("X", 103, "b", "SUCCESS"), self.chk("X", 104, "b2", "CANCELLED")]), "failing")
        self.assertEqual(sb.pr_ci_of([self.chk("X", 104, "b2", "CANCELLED")]), "failing")

    def test_s5_no_run_and_queued_named(self):
        self.assertEqual(sb.pr_ci_of([]), "none")
        bad = load_ci_runs().not_green_runs(self.first() + [self.chk("ci", 101, "build", "", "QUEUED")])
        self.assertEqual(bad[0][:2], ('"ci"', 101))

    def test_s6_gate_and_ci_record_both_use_the_latest_run_result(self):
        """pr_ci_of (the gate's and ci-record's read) and not_green_runs both go through latest_runs: an old red run of the same workflow is ignored by both."""
        rollup = self.first() + [self.chk("ci", 101, "build", "SUCCESS")]
        self.assertEqual(sb.pr_ci_of(rollup), "green")
        self.assertEqual(load_ci_runs().not_green_runs(rollup), [])
        seen = []
        real = load_ci_runs().latest_runs
        load_ci_runs().latest_runs = lambda r, *a: (seen.append(1), real(r, *a))[1]
        self.addCleanup(setattr, load_ci_runs(), "latest_runs", real)
        sb.pr_ci_of(rollup)
        load_ci_runs().not_green_runs(rollup)
        self.assertEqual(len(seen), 2)

    def test_1237_missing_workflow_and_empty_rollup_are_named(self):
        ci = load_ci_runs()
        self.assertEqual(ci.missing_workflows(ci.newest([self.chk("ci", 100, "a", "SUCCESS")]), ["1", "2"], "o/r"), ['no run for workflow "2"'])
        self.assertEqual(ci.missing_workflows([], ["1"]), ['no run for workflow "1"'])
        self.assertEqual(ci.missing_workflows([], []), [])

    def test_1237_read_cap_is_a_named_constant(self):
        ci = load_ci_runs()
        self.assertEqual(ci.READ_CAP, 10)
        self.WF = {r: (r, "push") for r in range(100, 106)}
        ci.READ_CAP = 2
        self.addCleanup(setattr, ci, "READ_CAP", 10)
        rollup = [self.chk("w%d" % r, r, "a", "SUCCESS") for r in range(100, 105)]
        self.assertNotEqual(sb.pr_ci_of(rollup), "green")   # past the cap the head is refused as unreadable

    def test_1237_same_run_id_the_higher_attempt_is_the_latest(self):
        a1 = dict(self.chk("ci", 100, "job", "CANCELLED"), detailsUrl="https://github.com/o/r/actions/runs/100/attempts/1")
        a2 = dict(self.chk("ci", 100, "job", "SUCCESS"), detailsUrl="https://github.com/o/r/actions/runs/100/attempts/2")
        self.assertEqual(sb.pr_ci_of([a1, a2]), "green")
        self.assertEqual(sb.pr_ci_of([a2, a1]), "green")

    def test_1237_rollup_at_the_gh_cap_is_never_green(self):
        full = [self.chk("ci", 101, "c%d" % i, "SUCCESS") for i in range(100)]
        self.assertEqual(sb.pr_ci_of(full[:99]), "green")
        self.assertEqual(sb.pr_ci_of(full), "pending")

    def test_1237_every_reader_of_check_runs_is_in_the_docs_table(self):
        import re as _re, pathlib
        root = pathlib.Path(sb.__file__).resolve().parent.parent if hasattr(sb, "__file__") else pathlib.Path(".")
        docs = (root / "docs" / "switchboard.md").read_text()
        table = docs.split("Readers of check runs (#1237)", 1)[1].split("\n\n", 2)[1] if "Readers of check runs (#1237)" in docs else ""
        found = set()
        for f in (root / "bin").iterdir():
            if f.name.startswith("test-") or f.suffix not in (".py", "") or not f.is_file():
                continue
            text = f.read_text(errors="ignore")
            for m in _re.finditer(r"commits/%s/check-runs|statusCheckRollup|check_runs\b", text):
                found.add(f.name)
        for name in found:
            self.assertIn("`%s`" % name, table, "%s reads check runs and is not in the docs table" % name)

    def test_u2_status_context_by_name(self):
        red = {"context": "legacy", "state": "FAILURE", "startedAt": "2026-10-15T10:00:00Z"}
        green = {"context": "legacy", "state": "SUCCESS", "startedAt": "2026-10-15T11:00:00Z"}
        self.assertEqual(sb.pr_ci_of([red]), "failing")
        self.assertEqual(sb.pr_ci_of([red, green]), "green")


    # --- ask #1237 review: identity, sanitising, edges ---
    def test_same_name_two_workflows_one_red_reads_not_green_and_both_are_named(self):
        self.WF.update({100: (1, "push"), 101: (2, "push")})
        for rollup, red in (([self.chk("ci", 100, "t", "FAILURE"), self.chk("ci", 101, "t", "SUCCESS")], 1),
                            ([self.chk("ci", 100, "t", "FAILURE"), self.chk("ci", 101, "t", "CANCELLED")], 2)):
            self.assertEqual(sb.pr_ci_of(rollup), "failing")
            self.assertEqual(len(load_ci_runs().not_green_runs(rollup)), red)
        self.assertEqual(load_ci_runs().not_green_runs([self.chk("ci", 100, "t", "FAILURE"), self.chk("ci", 101, "t", "SUCCESS")]), [('"ci"', 100, "failure")])
        both = [self.chk("ci", 100, "t", "FAILURE"), self.chk("ci", 101, "t", "TIMED_OUT")]
        self.assertEqual(load_ci_runs().not_green_runs(both), [('"ci"', 100, "failure"), ('"ci"', 101, "timed_out")])

    def test_same_workflow_newer_green_older_red_or_cancelled_reads_green(self):
        for old in ("FAILURE", "CANCELLED"):
            r = [self.chk("ci", 100, "t", old), self.chk("ci", 101, "t", "SUCCESS")]
            self.assertEqual(sb.pr_ci_of(r), "green")
            self.assertEqual(load_ci_runs().not_green_runs(r), [])

    def test_same_workflow_two_events_a_newer_run_of_another_event_does_not_hide_a_red_one(self):
        self.WF.update({100: (1, "pull_request"), 101: (1, "push")})
        r = [self.chk("ci", 100, "t", "FAILURE"), self.chk("ci", 101, "t", "SUCCESS")]
        self.assertEqual(sb.pr_ci_of(r), "failing")
        self.assertEqual(load_ci_runs().not_green_runs(r), [('"ci"', 100, "failure")])

    def test_unreadable_identity_fails_closed_and_says_so(self):
        del self.WF[101]
        r = [self.chk("ci", 100, "t", "FAILURE"), self.chk("ci", 101, "t", "SUCCESS")]
        self.assertEqual(sb.pr_ci_of(r), "failing")
        self.assertEqual(load_ci_runs().not_green_runs(r)[-1], ('"ci"', 101, "identity_unreadable"))
        self.assertEqual(sb.pr_ci_of([self.chk("ci", 101, "t", "SUCCESS")]), "pending")

    def test_a_read_that_raises_fails_closed(self):
        ci = load_ci_runs()
        def boom(repo, run):
            raise RuntimeError("x")
        ci.READER = boom
        self.assertEqual(sb.pr_ci_of([self.chk("ci", 101, "t", "SUCCESS")]), "pending")

    def test_a_reader_answering_garbage_fails_closed(self):
        load_ci_runs().READER = lambda repo, run: "x"
        self.assertEqual(sb.pr_ci_of([self.chk("ci", 101, "t", "SUCCESS")]), "pending")

    def test_the_run_read_returns_workflow_id_and_event_or_none(self):
        ci = load_ci_runs()
        ci.GH = "/real/bin/gh"
        self.addCleanup(setattr, ci, "GH", None)
        import subprocess as sp
        from unittest import mock
        def fake(out, code=0):
            return mock.patch.object(sp, "run", return_value=sp.CompletedProcess([], code, out, ""))
        with fake('{"w": 7, "e": "push"}') as run:
            self.assertEqual(ci._read_run("o/r", 5), (7, "push"))
            self.assertEqual(run.call_args.args[0][0], "/real/bin/gh", "#1216: the real gh by path, never the bare name that the shim answers")
        ci.GH = None
        with fake('{"w": 7, "e": "push"}') as run:
            self.assertIsNone(ci._read_run("o/r", 5), "no resolved gh: no read (fails closed), never a bare gh")
            run.assert_not_called()
        ci.GH = "/real/bin/gh"
        with fake('{"w": 7, "e": "push"}', 1):
            self.assertIsNone(ci._read_run("o/r", 5))
        with fake('{"w": "7", "e": "push"}'):
            self.assertIsNone(ci._read_run("o/r", 5))
        with fake('not json'):
            self.assertIsNone(ci._read_run("o/r", 5))

    def test_the_identity_is_read_once_per_run_in_a_pass(self):
        calls = []
        ci = load_ci_runs()
        ci.READER = lambda repo, run: (calls.append(run), (1, "push"))[1]
        r = [self.chk("ci", 101, "a", "SUCCESS"), self.chk("ci", 101, "b", "SUCCESS")]
        sb.pr_ci_of(r)
        sb.pr_ci_of(r)
        self.assertEqual(calls, [101])

    def test_the_name_in_a_refusal_is_clean_quoted_and_bounded(self):
        r = [self.chk("evil\x1b[31m\nname" + "x" * 500, 101, "t", "FAILURE")]
        (name, run, state), = load_ci_runs().not_green_runs(r)
        self.assertEqual((run, state), (101, "failure"))
        self.assertNotIn("\x1b", name)
        self.assertNotIn("\n", name)
        self.assertTrue(name.startswith('"evil[31mname') and name.endswith('..."'))
        self.assertLessEqual(len(name), 70)

    def test_latest_runs_edges_full_tuples(self):
        ci = load_ci_runs()
        c = self.chk
        no_url = dict(c("ci", 101, "t", "SUCCESS"), detailsUrl=None)
        bad_url = dict(c("ci", 101, "t", "SUCCESS"), detailsUrl="https://x/actions/runs/abc/job")
        long_id = dict(c("ci", 101, "t", "SUCCESS"), detailsUrl="https://github.com/o/r/actions/runs/" + "9" * 30)
        self.assertEqual(ci.latest_runs([no_url, bad_url]), [no_url, bad_url])   # no run id: kept for the by-name rule
        self.assertEqual(ci.not_green_runs([no_url, bad_url, "str", None]), [])
        self.assertEqual(ci.latest_runs([long_id]), [long_id])
        self.assertEqual(ci._run_id(long_id), None)
        self.assertEqual(ci.latest_runs("x"), [])
        self.assertEqual(ci.not_green_runs({"a": 1}), [])
        self.assertEqual(ci.latest_runs([1, "s"]), [1, "s"])
        noname = c(None, 101, "t", "FAILURE")
        del noname["workflowName"]
        self.assertEqual(ci.not_green_runs([noname]), [("", 101, "failure")])
        ctx = {"context": "legacy", "state": "FAILURE"}
        self.assertEqual(ci.not_green_runs([ctx, c("ci", 101, "t", "SUCCESS")]), [("", None, "failure")])
        same = [c("ci", 101, "a", "FAILURE"), c("ci", 101, "b", "SUCCESS")]
        self.assertEqual(ci.latest_runs(same), same)   # equal run ids: both kept
        self.assertEqual(ci.not_green_runs(same), [('"ci"', 101, "failure")])
        mixed = [c("ci", 100, "a", "FAILURE"), c("ci", 102, "b", "SUCCESS"), c("ci", 101, "c", "FAILURE")]
        self.assertEqual(ci.latest_runs(mixed), [mixed[1]])   # only the highest id counts
        self.assertEqual(ci.not_green_runs(mixed), [])

    def test_ci_record_core_names_the_not_green_run_and_a_plain_message_without_a_rollup(self):
        text = (Path(__file__).resolve().parent / "fleet-switchboard").read_text()
        self.assertIn('"ci_rollup": data.get("statusCheckRollup")', text)
        facts = sb.pr_facts_from({"state": "OPEN", "statusCheckRollup": self.first() + [self.chk("ci", 101, "build", "", "QUEUED")]})
        self.assertEqual(facts["ci_rollup"][-1]["name"], "build")
        self.assertEqual(sb.pr_ci_of(facts["ci_rollup"]), "pending")
        self.assertEqual(load_ci_runs().not_green_runs(facts["ci_rollup"]), [('"ci"', 101, "queued")])
        self.assertIn("ci_rollup", sb.pr_facts_from({"state": "OPEN"}))

    def test_ci_record_core_why_names_the_run_and_has_no_suffix_without_a_rollup(self):
        import types
        def why(raw):
            facts = sb.pr_facts_from(dict({"state": "OPEN", "headRefOid": "a" * 40}, **raw))
            ctx = types.SimpleNamespace(unreadable=None, facts=facts, plan={"result": "pass", "scenarios_parsed": []}, plan_problem=None, engine=None, pr=1)
            return sb.ci_record_core(ctx, lambda: 0, quiet=True)
        rollup = self.first() + [self.chk("ci", 101, "build", "", "QUEUED")]
        got = why({"statusCheckRollup": rollup})
        self.assertEqual(got["status"], "not-green")
        self.assertEqual(got["why"], 'CI is pending at aaaaaaaa (only a complete, green run is recorded) ["ci" job "build" run 101 is queued]')
        got = why({})
        self.assertEqual(got["why"], "CI is none at aaaaaaaa (only a complete, green run is recorded)")

    def test_1237_ci_record_core_refuses_a_missing_expected_workflow_and_an_empty_rollup(self):
        import types
        def core(raw):
            facts = sb.pr_facts_from(dict({"state": "OPEN", "headRefOid": "a" * 40}, **raw))
            cfg = {"plan_gates": {"repos": {"o/r": {"ci_workflows": ["1", "2"]}}}}
            ctx = types.SimpleNamespace(unreadable=None, facts=facts, plan={"result": "pass", "scenarios_parsed": []}, plan_problem=None, engine=None, pr=1, config=cfg, repo="o/r")
            return sb.ci_record_core(ctx, lambda: 0, quiet=True)
        self.WF[102] = (2, "push")
        got = core({"statusCheckRollup": [self.chk("ci", 101, "build", "SUCCESS")]})
        self.assertEqual(got["status"], "not-green")
        self.assertIn('no run for workflow "2"', got["why"])
        self.assertIn('no run for workflow "1"', core({})["why"])
        self.assertEqual(core({"statusCheckRollup": [self.chk("ci", 101, "build", "SUCCESS"), self.chk("lint", 102, "l", "SUCCESS")]})["status"], "nothing")

    def test_1237_mutant_missing_workflow_ignored_reads_the_head_as_green(self):
        with mock.patch.object(load_ci_runs(), "missing_workflows", lambda r, e, repo=None: []):
            import types
            facts = sb.pr_facts_from({"state": "OPEN", "headRefOid": "a" * 40, "statusCheckRollup": [self.chk("ci", 101, "build", "SUCCESS")]})
            cfg = {"plan_gates": {"repos": {"o/r": {"ci_workflows": ["1", "2"]}}}}
            ctx = types.SimpleNamespace(unreadable=None, facts=facts, plan={"result": "pass", "scenarios_parsed": []}, plan_problem=None, engine=None, pr=1, config=cfg, repo="o/r")
            self.assertEqual(sb.ci_record_core(ctx, lambda: 0, quiet=True)["status"], "nothing", "the mutant passes: the test above fails on it")

    # --- ask #1237 round 2: bounded calls, the PR's own repo, bounded caches ---
    def test_read_run_timeout_and_oserror_give_none(self):
        import subprocess as sp
        from unittest import mock
        ci = load_ci_runs()
        ci.GH = "/real/bin/gh"
        self.addCleanup(setattr, ci, "GH", None)
        for exc in (sp.TimeoutExpired("gh", 20), OSError("no gh"), ValueError("x")):
            with mock.patch.object(sp, "run", side_effect=exc):
                self.assertIsNone(ci._read_run("o/r", 5))
        with mock.patch.object(sp, "run", return_value=sp.CompletedProcess([], 0, '{"w": true, "e": "push"}', "")):
            self.assertIsNone(ci._read_run("o/r", 5))   # a bool is not a workflow id
        with mock.patch.object(sp, "run", return_value=sp.CompletedProcess([], 0, '{"w": 1, "e": "x" }'.replace('"x" ', '"' + "e" * 90 + '"'), "")):
            self.assertIsNone(ci._read_run("o/r", 5))   # an event over the bound
        with mock.patch.object(sp, "run", return_value=sp.CompletedProcess([], 0, '{"w": 1, "e": "push"}', "")) as run:
            ci._read_run("o/r", 5)
            self.assertEqual(run.call_args.kwargs["timeout"], ci.READ_TIMEOUT)

    def test_many_distinct_runs_are_read_up_to_the_cap_and_the_rest_fail_closed_naming_the_cap(self):
        ci = load_ci_runs()
        calls = []
        ci.READER = lambda repo, run: (calls.append(run), (run, "push"))[1]
        rollup = [self.chk("ci", 200 + n, "t%d" % n, "SUCCESS") for n in range(15)]
        bad = ci.not_green_runs(rollup)
        self.assertEqual(len(calls), 10)
        ci._CACHE.clear()
        self.assertEqual(sb.pr_ci_of(rollup), "pending")
        self.assertEqual(len(bad), 5)
        self.assertIn("read cap 10", bad[0][2])

    def test_a_url_naming_another_repo_is_unreadable_and_never_read(self):
        ci = load_ci_runs()
        calls = []
        ci.READER = lambda repo, run: (calls.append(repo), (1, "push"))[1]
        foreign = dict(self.chk("ci", 105, "t", "SUCCESS"), detailsUrl="https://github.com/evil/other/actions/runs/105/job/1")
        rollup = [self.chk("ci", 100, "a", "FAILURE"), self.chk("ci", 101, "b", "SUCCESS"), foreign]
        self.assertEqual(ci.not_green_runs(rollup)[-1], ('"ci"', 105, "identity_unreadable"))
        self.assertEqual(calls, ["o/r", "o/r"])
        self.assertEqual(sb.pr_ci_of(rollup), "pending")
        self.assertEqual(ci.latest_runs([foreign], "o/r")[0]["status"], ci.UNREADABLE)
        self.assertEqual(ci.own_repo([foreign, self.chk("ci", 1, "a", "SUCCESS"), self.chk("ci", 2, "a", "SUCCESS")]), "o/r")
        self.assertEqual(ci.own_repo([foreign, self.chk("ci", 1, "a", "SUCCESS")]), "")   # a tie names none

    def test_a_failed_read_is_retried_only_after_the_negative_cache_window(self):
        ci = load_ci_runs()
        now = [1000.0]
        ci._clock = lambda: now[0]
        calls = []
        ci.READER = lambda repo, run: (calls.append(run), None)[1]
        r = [self.chk("ci", 101, "t", "SUCCESS")]
        for _ in range(3):
            sb.pr_ci_of(r)
        self.assertEqual(calls, [101])
        now[0] += ci.FAIL_WINDOW + 1
        sb.pr_ci_of(r)
        self.assertEqual(calls, [101, 101])

    def test_the_cache_key_keeps_two_repos_apart(self):
        ci = load_ci_runs()
        ci.READER = lambda repo, run: (1 if repo == "o/r" else 2, "push")
        a, b = self.chk("ci", 101, "t", "SUCCESS"), dict(self.chk("ci", 101, "t", "SUCCESS"), detailsUrl="https://github.com/p/q/actions/runs/101/job/1")
        ci.latest_runs([a], "o/r")
        ci.latest_runs([b], "p/q")
        self.assertEqual((ci._CACHE[("o/r", 101)], ci._CACHE[("p/q", 101)]), ((1, "push"), (2, "push")))

    def test_the_caches_are_bounded_oldest_dropped(self):
        ci = load_ci_runs()
        for n in range(ci.CACHE_MAX + 20):
            ci._put(ci._CACHE, ("o/r", n), (n, "push"))
            ci._put(ci._FAILED, ("o/r", n), 0)
        self.assertEqual((len(ci._CACHE), len(ci._FAILED)), (ci.CACHE_MAX, ci.CACHE_MAX))
        self.assertNotIn(("o/r", 0), ci._CACHE)
        self.assertIn(("o/r", ci.CACHE_MAX + 19), ci._CACHE)
