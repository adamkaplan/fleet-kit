"""Test classes moved out of bin/test-switchboard (text unchanged): cases_28."""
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


class LedgerBase(Base):
    """#107: the evidence ledger (`prove`, `verdict`) and the read-only gates view. Synthetic names; nothing enforces."""

    NAMES = ("coder", "rev", "tst", "own", "cibot", "other")

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(sb, "PANE_SETTLE_SECONDS", 0))   # the two looks before a close are instant in tests
        self.world = World(self, agents=self.NAMES)
        self.plan_issue = {"number": 7, "state": "open", "title": "plan", "body": LEDGER_PLAN, "updated_at": "2026-01-01T00:00:00Z"}
        self.comments = []
        self.pr = {"title": "Add it", "state": "OPEN", "headRefOid": LEDGER_HEAD, "reviewDecision": "", "author": {"login": "shared"},
                   "body": "PLAN: acme/app#7\ncanon: updated the docs", "labels": [], "reviews": [], "comments": [],
                   "baseRefName": "main",
                   "statusCheckRollup": [{"conclusion": "SUCCESS", "status": "COMPLETED"}]}
        self.gh_down = False
        self.configure()

    extra_config = None

    def configure(self, evaluators=None):
        raw = {"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": FAKE_GH, "intent_repo": "acme/app"}
        raw.update(self.extra_config or {})
        raw["plan_evaluators"] = evaluators if evaluators is not None else {
            "reviewer": ["rev"], "tester": ["tst"], "owner": ["own"], "ci": ["cibot"]}
        self.write_config(raw)

    run_base = "t" * 40   # #1755: the base the fake's run list records; a test sets another to make the run stale

    def route(self, argv, **kwargs):
        if argv[0] != FAKE_GH:
            return self.world.route(argv, **kwargs)
        if "--method" in argv or "-X" in argv:
            raise AssertionError("the ledger commands must only read GitHub: %r" % (argv,))
        if self.gh_down:
            return subprocess.CompletedProcess(argv, 1, "", "gh: network unreachable")
        if argv[1] == "pr" and argv[2] == "view":
            return subprocess.CompletedProcess(argv, 0, json.dumps(self.pr), "")
        path = argv[2]
        if "/comments" in path:
            return subprocess.CompletedProcess(argv, 0, json.dumps(self.comments if "&page=1" in path else []), "")
        if re.search(r"/issues/7$", path):
            return subprocess.CompletedProcess(argv, 0, json.dumps(self.plan_issue), "")
        if "/actions/runs" in path:
            run = {"id": 1, "head_sha": self.pr["headRefOid"], "status": "completed", "conclusion": "success",
                   "pull_requests": [{"number": n, "base": {"sha": self.run_base}} for n in (9, 11, 12)]}
            return subprocess.CompletedProcess(argv, 0, json.dumps({"workflow_runs": [run]}), "")
        if "/git/ref/heads/" in path:
            return subprocess.CompletedProcess(argv, 0, json.dumps({"object": {"sha": "t" * 40}}), "")
        if "/compare/" in path and path.endswith("..." + "t" * 40):
            return subprocess.CompletedProcess(argv, 0, json.dumps({"ahead_by": 3}), "")
        if path.endswith("/merge") and "/commits/refs/pull/" in path:   # a fresh merge ref: its first parent is the base's head (#2091)
            return subprocess.CompletedProcess(argv, 0, json.dumps([{"sha": "b" * 40}, {"sha": self.pr["headRefOid"]}]), "")
        if re.search(r"/pulls/\d+$", path):
            return subprocess.CompletedProcess(argv, 0, "main\n", "")
        if re.search(r"/branches/main$", path):
            return subprocess.CompletedProcess(argv, 0, "b" * 40 + "\n", "")
        return subprocess.CompletedProcess(argv, 1, "", "gh: Not Found (HTTP 404)")

    terminal_problem = None   # what the owner-terminal check says in these tests (None: it is the owner's terminal)

    def run_as(self, who, *argv):
        if who is None:
            os.environ.pop("HERDR_PANE_ID", None)
        else:
            os.environ["HERDR_PANE_ID"] = self.world.panes[who]
        with captured() as (out, err), mock.patch.object(sb, "owner_terminal_problem", lambda *a, **k: self.terminal_problem):
            code = sb.main(list(argv), runner=self.route, now=self.world.clock.now,
                           wait=lambda sock, seconds: False, socket_call=self.world.herdr.socket)
        return code, out.getvalue(), err.getvalue()

    PR = "acme/app#9"

    def prove(self, who, sid, *more, result="pass"):
        return self.run_as(who, "prove", sid, "--pr", self.PR, "--evidence", "ran the suite: 12 passed", "--result", result, *more)

    def verdict(self, who, sid, evaluator, result="pass", *more):
        return self.run_as(who, "verdict", sid, "--pr", self.PR, "--as", evaluator, "--result", result,
                           "--evidence", "judged it: matches the scenario", *more)

    def gates(self, *more):
        code, out, err = self.run_as("coder", "gates", self.PR, "--json", *more)
        return code, (json.loads(out) if out.strip().startswith("{") else None), err

    def ledger(self):
        path = self.world.state / "plan-ledger.jsonl"
        return [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []

    def row(self, report, gate):
        return next(r for r in report["gates"] if r["gate"] == gate)

    def all_proven(self):
        for sid in ("S1", "S2", "S3", "U1"):
            self.assertEqual(self.prove("coder", sid)[0], 0)
        for who, sid, ev in (("cibot", "S1", "ci"), ("tst", "S2", "tester"), ("rev", "S3", "reviewer"), ("cibot", "U1", "ci")):
            self.assertEqual(self.verdict(who, sid, ev)[0], 0, (who, sid))


class TestGatesMissingWording(LedgerBase):
    """#1545: each `missing` line of G1 names the record (the proof or the verdict) and who may record it; the two records stay two records, and which PR reads ready does not change."""

    EVALUATORS = ("ci", "tester", "reviewer", "owner")

    def scen(self, sid, evaluator):
        return {"id": sid, "evaluator": evaluator, "proof": "test", "claim": "pr"}

    def state(self, evaluator, entries=(), authors=()):
        return sb.plan_ledger.scenario_state(self.scen("S1", evaluator), list(entries), "acme/app#9", "sha256:p", "h1", set(authors))

    def entry(self, kind, evaluator="tester", result="pass", plan="sha256:p", head="h1", by="coder", seq=1):
        return {"kind": kind, "pr": "acme/app#9", "scenario": "S1", "plan_hash": plan, "head": head, "result": result, "by": by, "seq": seq,
                **({"evaluator": evaluator} if kind == "verdict" else {})}

    def test_S2_each_missing_line_names_its_record_and_its_own_evaluator(self):
        for ev in self.EVALUATORS:
            proof_line, verdict_line = self.state(ev)["missing"]
            self.assertTrue(proof_line.startswith("proof (`prove S1`"), proof_line)
            self.assertIn("the %s judges it, a prover records it" % ev, proof_line)
            self.assertTrue(verdict_line.startswith("%s verdict (`verdict S1 --as %s`" % (ev, ev)), verdict_line)
            self.assertIn("only the %s may record it" % ev, verdict_line)
            for other in set(self.EVALUATORS) - {ev}:
                self.assertNotIn(other, proof_line + verdict_line)

    def test_S3_the_other_cases_still_name_their_record_and_evaluator(self):
        ev = "reviewer"
        lines = [
            self.state(ev, [self.entry("proof", result="fail"), self.entry("verdict", ev)])["missing"][0],
            self.state(ev, [self.entry("proof", seq=1), self.entry("verdict", ev, result="fail", seq=2)])["missing"][0],
            self.state(ev, [self.entry("proof", seq=1), self.entry("verdict", ev, by="coder", seq=2)], authors=("coder",))["missing"][0]]
        self.assertEqual([(("proof" in l) or ("verdict" in l), "reviewer" in l) for l in lines], [(True, True), (True, True), (True, True)], lines)
        self.assertIn("verdict says fail", lines[1])
        self.assertIn("by an author", lines[2])
        plan_voided = self.state(ev, [self.entry("proof", plan="sha256:old", seq=1), self.entry("verdict", ev, plan="sha256:old", seq=2)])
        head_voided = self.state(ev, [self.entry("proof", head="h0", seq=1), self.entry("verdict", ev, head="h0", seq=2)])
        self.assertEqual(plan_voided["void"], ["proof #1 void: plan changed", "reviewer verdict #2 void: plan changed"])
        self.assertEqual(head_voided["void"], ["proof #1 void: head moved", "reviewer verdict #2 void: head moved"])

    def test_S7_U2_twelve_ledgers_give_the_same_entries_and_status_as_before(self):
        # the count of missing entries, the status and the ready result (status ok) before this change, computed on its base as data: (proof, verdict) -> (entries, status)
        # the corpus is a hard-coded table (count and status per ledger), not computed from the old function, and the check does not depend on its order
        before = {("absent", "absent"): (2, "missing"), ("absent", "pass"): (1, "missing"), ("absent", "fail"): (2, "missing"), ("absent", "author"): (2, "missing"),
                  ("pass", "absent"): (1, "missing"), ("pass", "pass"): (0, "ok"), ("pass", "fail"): (1, "missing"), ("pass", "author"): (1, "missing"),
                  ("fail", "absent"): (2, "missing"), ("fail", "pass"): (1, "missing"), ("fail", "fail"): (2, "missing"), ("fail", "author"): (2, "missing")}
        got = {}
        for pr_kind, v_kind in before:
            entries = []
            if pr_kind != "absent":
                entries.append(self.entry("proof", result=pr_kind, seq=1))
            if v_kind != "absent":
                entries.append(self.entry("verdict", "tester", result="fail" if v_kind == "fail" else "pass", by="coder" if v_kind == "author" else "tst", seq=2))
            state = self.state("tester", entries, authors=("coder",))
            got[(pr_kind, v_kind)] = (len(state["missing"]), state["status"])
        self.assertEqual(got, before)
        self.assertEqual(len(got), 12)

    def kinds(self, argv_who, *argv):
        code, out, err = self.run_as(argv_who, *argv)
        self.assertEqual(code, 0, (out, err))
        return [e["kind"] for e in self.ledger() if e["kind"] in ("proof", "verdict")]

    def test_S4_a_proof_writes_no_verdict_and_a_verdict_writes_no_proof(self):
        self.assertEqual(self.kinds("coder", "prove", "S2", "--pr", self.PR, "--evidence", "ran it", "--result", "pass"), ["proof"])
        self.assertEqual(self.kinds("tst", "verdict", "S2", "--pr", self.PR, "--as", "tester", "--result", "pass", "--evidence", "judged"), ["proof", "verdict"])
        self.assertEqual(self.kinds("rev", "verdict", "--all", "--head", LEDGER_HEAD, "--pr", self.PR, "--as", "reviewer", "--result", "pass", "--evidence", "judged"), ["proof", "verdict", "verdict"])

    def test_S4_the_item_and_ci_writers_each_write_one_kind_derived_from_the_code(self):
        writers = {"cmd_prove": {"proof"}, "cmd_verdict": {"verdict"}, "cmd_item_prove": {"proof"}, "cmd_item_verdict": {"verdict"},
                   "cmd_item_ci_record": {"verdict"}, "ci_record_core": {"proof", "verdict"}}
        for name, want in writers.items():
            found = set()
            for node in ast.walk(ast.parse(textwrap.dedent(inspect.getsource(getattr(sb, name))))):
                if isinstance(node, ast.Dict):
                    for k, v in zip(node.keys, node.values):
                        if isinstance(k, ast.Constant) and k.value == "kind" and isinstance(v, ast.Constant) and v.value in ("proof", "verdict"):
                            found.add(v.value)
            self.assertEqual(found, want, name)
        relay = ast.parse((Path(sb.__file__).resolve().parent / "cloud_relay_daemon.py").read_text())   # the relay's `_write` names its kind as a keyword: dict(base, kind="proof")
        relay_kinds = {kw.value.value for fn in ast.walk(relay) if isinstance(fn, ast.FunctionDef) and fn.name == "_write" for call in ast.walk(fn)
                       if isinstance(call, ast.Call) for kw in call.keywords if kw.arg == "kind" and isinstance(kw.value, ast.Constant)}
        self.assertEqual(relay_kinds, {"proof", "verdict"}, "cloud_relay_daemon._write writes a proof for prove and a verdict for verdict, one each")

    def test_S5_S6_a_verdict_that_also_writes_a_proof_is_caught(self):
        real = sb.plan_ledger.append_once

        def both(state, entries, now):
            return real(state, list(entries) + [dict(e, kind="proof") for e in entries if e.get("kind") == "verdict"], now)
        self.assertEqual(self.prove("coder", "S2")[0], 0)
        with mock.patch.object(sb.plan_ledger, "append_once", both):
            code, out, err = self.run_as("tst", "verdict", "S2", "--pr", self.PR, "--as", "tester", "--result", "pass", "--evidence", "judged")
        self.assertEqual(code, 0, (out, err))
        self.assertEqual([e["kind"] for e in self.ledger()], ["proof", "verdict", "proof"], "the S4 check sees the proof the mutant writes")

    def test_S6_a_build_naming_the_tester_on_every_verdict_line_is_caught(self):
        real = sb.plan_ledger.scenario_state

        def always_tester(scenario, *rest):
            out = real(scenario, *rest)
            out["missing"] = [m.replace("%s verdict" % out["evaluator"], "tester verdict") for m in out["missing"]]
            return out
        with mock.patch.object(sb.plan_ledger, "scenario_state", always_tester):
            wrong = [self.state(ev)["missing"][1] for ev in self.EVALUATORS]
        self.assertEqual(sum(1 for ev, line in zip(self.EVALUATORS, wrong) if not line.startswith("%s verdict" % ev)), 3)


class TestWaive(LedgerBase):
    """`waive`: the chief of staff's logged override of G0 to G5 for one PR at its head. Never G6, G7, G8, never a writer, never
    an unknown session; it expires; a waived gate reads `waived`, not passed. Neutral names."""

    REASON = "hotfix for a broken release: the plan follows within a day"

    def setUp(self):
        super().setUp()
        self.world.add_agent("cos", fleet={"role": "chief-of-staff"})
        self.extra_config = {"plan_gates": {"repos": {"acme/app": {"mode": "enforce"}}}}
        self.configure()

    def waive(self, who="cos", gates="G1", reason=None, *more):
        return self.run_as(who, "waive", self.PR, "--gates", gates, "--reason", self.REASON if reason is None else reason, *more)

    def check(self, kind="merge"):
        code, out, err = self.run_as("coder", "gates-check", self.PR, "--for", kind, "--json")
        return code, json.loads(out), err

    def events(self, name):
        return [e for e in self.world.audit() if e["event"] == name]

    def test_without_a_waiver_the_missing_proof_refuses_and_the_chief_of_staffs_waiver_lets_it_through_for_that_head(self):
        code, payload, _ = self.check()
        self.assertEqual((code, payload["verdict"], [f["gate"] for f in payload["failed"]]), (10, "refuse", ["G1"]))
        code, out, err = self.waive()
        self.assertEqual(code, 0, err)
        self.assertIn("waived, not passed", out)
        code, payload, _ = self.check()
        self.assertEqual((code, payload["verdict"]), (0, "allow"))
        report = self.gates()[1]
        row = self.row(report, "G1")
        self.assertEqual(row["status"], "waived")                                  # not "ok": it did not pass
        self.assertIn("waived (by cos, %s, due " % self.REASON, row["detail"])
        self.assertEqual(report["waived"], ["G1"])
        self.assertTrue(report["ready"])
        text = "\n".join(sb.plan_ledger.render_gates(report, self.PR))
        self.assertIn("WAIVED (not passed): G1", text)

    def test_the_entry_is_hash_chained_with_who_why_pr_head_and_expiry_and_audited(self):
        self.waive(gates="G1,G4")
        (entry,) = self.ledger()
        self.assertEqual((entry["kind"], entry["pr"], entry["head"], entry["gates"], entry["by"], entry["reason"]),
                         ("waiver", self.PR, LEDGER_HEAD, ["G1", "G4"], "cos", self.REASON))
        self.assertEqual(entry["expires"] - entry["ts"], sb.plan_ledger.WAIVER_SECONDS)
        entries, problem = sb.plan_ledger.read_ledger(self.world.state)
        self.assertIsNone(problem)                                                  # the chain verifies with the waiver in it
        (event,) = self.events("plan.waiver")
        self.assertEqual((event["detail"]["by"], event["detail"]["head"], event["detail"]["gates"]), ("cos", LEDGER_HEAD, ["G1", "G4"]))
        self.assertEqual(event["detail"]["chain"], entry["hash"])

    def test_a_push_after_the_waiver_or_its_expiry_or_another_pr_does_nothing(self):
        self.waive()
        self.assertEqual(self.check()[0], 0)
        self.pr["headRefOid"] = LEDGER_NEW_HEAD                                     # a push: the waiver covered the old head only
        self.assertEqual(self.check()[0], 10)
        self.assertEqual(self.row(self.gates()[1], "G1")["status"], "missing")
        self.pr["headRefOid"] = LEDGER_HEAD
        self.assertEqual(self.check()[0], 0)
        self.world.clock.t += sb.plan_ledger.WAIVER_SECONDS + 1                     # past the due date
        self.assertEqual(self.check()[0], 10)
        self.world.clock.t -= sb.plan_ledger.WAIVER_SECONDS + 1
        entries, _ = sb.plan_ledger.read_ledger(self.world.state)
        self.assertEqual(sb.plan_ledger.valid_waivers(entries, "acme/app#10", LEDGER_HEAD, self.world.clock.now()), {})   # another PR

    def test_g6_g7_g8_and_unknown_gates_are_never_waived_and_nothing_is_recorded(self):
        for gates, fragment in (("G6", "never waived"), ("G8", "never waived"), ("G7", "never waived"), ("G1,G6", "never waived"),
                                ("G9", "not a gate that can be waived"), ("", "name the gates"), ("nonsense", "not a gate")):
            with self.subTest(gates=gates):
                code, out, err = self.waive(gates=gates)
                self.assertEqual(code, 2)
                self.assertIn(fragment, err)
        self.assertEqual(self.ledger(), [])
        self.assertEqual(len(self.events("gate.waiver.refused")), 7)

    def test_a_forged_ledger_entry_cannot_waive_g6_either(self):
        self.pr["body"] = "PLAN: acme/app#7\ncanon: updated the docs"
        self.pr["labels"] = [{"name": "tester:merge-captain"}]
        forged = {"kind": "waiver", "pr": self.PR, "head": LEDGER_HEAD, "gates": ["G6", "G1"], "reason": "x" * 30, "by": "cos",
                  "result": "pass", "expires": self.world.clock.now() + 3600}
        sb.plan_ledger.append_entry(self.world.state, forged, self.world.clock.now())
        report = self.gates()[1]
        self.assertEqual(self.row(report, "G6")["status"], "waiting")               # held by its label: never waived into a pass
        self.assertEqual(self.row(report, "G1")["status"], "waived")
        code, payload, _ = self.check()
        self.assertEqual([f["gate"] for f in payload["failed"]], ["G6", "G6b"])   # still held, never waived; the held PR's body is still checked
        self.assertEqual(self.run_as("coder", "gates-check", self.PR, "--for", "merge")[0], 0)   # G6 is not in this repo's enforced list

    def test_a_short_reason_is_refused(self):
        code, out, err = self.waive(reason="too short")
        self.assertEqual(code, 2)
        self.assertIn("at least %d characters" % sb.plan_ledger.WAIVER_REASON_MIN, err)
        self.assertEqual(self.ledger(), [])

    def test_only_the_chief_of_staff_or_a_person_and_an_unknown_session_is_refused(self):
        for who in ("coder", "rev", "own"):
            code, out, err = self.waive(who=who)
            self.assertEqual(code, 2)
            self.assertIn("may not waive gates", err)
        self.assertEqual(self.ledger(), [])
        os.environ["OPENCODE_SESSION_ID"] = "ses_nosuchsession"
        try:
            code, out, err = self.run_as(None, "waive", self.PR, "--gates", "G1", "--reason", self.REASON)
        finally:
            os.environ.pop("OPENCODE_SESSION_ID", None)
        self.assertEqual(code, 2)
        self.assertIn("uncertain identity is refused", err)
        self.assertEqual(self.ledger(), [])
        code, out, err = self.waive(who=None)                                       # a person at a shell
        self.assertEqual(code, 0, err)
        self.assertEqual(self.ledger()[0]["by"], "a person at a shell")

    def test_an_agent_that_unsets_its_session_variables_on_a_pipe_is_not_a_person_and_cannot_waive(self):
        # `env -u OPENCODE_SESSION_ID -u HERDR_PANE_ID fleet-switchboard waive ...` from an agent's tool shell: no session, no pane,
        # but standard input and output are pipes (and an agent process is an ancestor): the shared check refuses
        for problem in ("standard input and output are not a terminal (an agent's tool shell runs on pipes)",
                        "an agent process is an ancestor of this command (opencode)",
                        "the process chain cannot be read (process 1234): refused, not guessed"):
            with self.subTest(problem=problem):
                self.terminal_problem = problem
                code, out, err = self.waive(who=None)
                self.assertEqual(code, 2)
                self.assertIn("not established as the owner's own terminal", err)
                self.assertEqual(self.ledger(), [])
        self.assertEqual(len(self.events("gate.waiver.refused")), 3)
        self.terminal_problem = "not a terminal"
        self.assertEqual(self.waive(who="cos")[0], 0)                                # the chief of staff is a session, not this path
        self.terminal_problem = None
        self.assertEqual(self.waive(who=None)[0], 0)                                 # the owner's own terminal still may

    def test_waive_asks_the_one_shared_terminal_check_and_has_no_copy_of_it(self):
        text = switchboard_source()
        body = text[text.index("def cmd_waive"):text.index("def cmd_gates(args")]
        self.assertIn("gates_caller_kind(", body)
        self.assertNotIn("isatty", body)
        self.assertNotIn("owner_terminal_problem(", body)
        self.assertEqual(text.count("owner_terminal_problem()"), 1, "the check is called from exactly one place")

    def test_a_writer_of_the_pr_cannot_waive_its_own_gates(self):
        sb.record_pr_notice(self.world.state, "acme/app", 9, "cos", "", self.world.clock.now())
        code, out, err = self.waive()
        self.assertEqual(code, 2)
        self.assertIn("a writer cannot waive its own gates", err)
        self.assertEqual(self.ledger(), [])

    def test_a_broken_ledger_takes_no_waiver_and_honours_none(self):
        self.waive()
        path = self.world.state / "plan-ledger.jsonl"
        path.write_text(path.read_text().replace('"G1"', '"G4"'))                    # edited by hand
        code, out, err = self.waive(gates="G4")
        self.assertEqual(code, 2)
        self.assertIn("not trustworthy", err)
        self.assertEqual(self.row(self.gates()[1], "G1")["status"], "missing")      # no waiver is honoured from a broken ledger

    def test_the_head_must_be_the_prs_and_the_gate_g1_missing_only_becomes_waived(self):
        code, out, err = self.waive("cos", "G1", self.REASON, "--head", "c" * 40)
        self.assertEqual(code, 2)
        self.assertIn("is not the PR's head", err)
        self.waive(gates="G1,G5")
        report = self.gates()[1]
        self.assertEqual(self.row(report, "G5")["status"], "ok")                    # a gate that passes stays ok, not waived
        self.assertEqual(report["waived"], ["G1"])

    def test_help_and_docs_name_the_command(self):
        with captured() as (out, _):
            with self.assertRaises(SystemExit):
                sb.build_parser().parse_args(["waive", "--help"])
        flat = " ".join(out.getvalue().split())
        for word in ("--gates", "--reason", "never G6, G7 or G8"):
            self.assertIn(word, flat)


class TestPrSharesFiles(LedgerBase):
    """#818: `gates` may print `shares <file> with #N`, and `decisions` a merge order among held pull requests that share files. Information only. Synthetic data."""

    def setUp(self):
        super().setUp()
        self.open_prs = []
        self.list_calls = []
        self.list_fails = False
        base = self.route

        def route(argv, **kw):
            if argv[0] == FAKE_GH and argv[1:3] == ["pr", "list"]:
                self.list_calls.append(list(argv))
                if self.list_fails:
                    return subprocess.CompletedProcess(argv, 1, "", "gh: boom")
                return subprocess.CompletedProcess(argv, 0, json.dumps(self.open_prs), "")
            return base(argv, **kw)
        self.route = route

    @staticmethod
    def pr_of(number, *paths, total=None):
        return {"number": number, "files": [{"path": p} for p in paths], "changedFiles": len(paths) if total is None else total}

    def gates_text(self):
        code, out, err = self.run_as("coder", "gates", self.PR)
        return code, out

    def shares(self, out):
        return [l for l in out.splitlines() if l.startswith("shares ")]

    def test_S1_an_overlap_prints_one_line_naming_the_files_and_the_pull_request(self):
        self.open_prs = [self.pr_of(9, "bin/x", "bin/y", "bin/own"), self.pr_of(12, "bin/x", "bin/y", "z")]
        base_code, _ = self.gates_text()
        self.assertEqual(self.shares(self.gates_text()[1]), ["shares bin/x, bin/y with #12"])
        self.open_prs = []
        self.assertEqual(self.gates_text()[0], base_code, "the exit status does not depend on the line")

    def test_S2_no_common_file_prints_no_line(self):
        self.open_prs = [self.pr_of(9, "bin/x"), self.pr_of(12, "bin/xy"), self.pr_of(13, "docs/x")]
        code, out = self.gates_text()
        self.assertEqual(self.shares(out), [])

    def test_S3_three_files_five_pull_requests_ascending_and_one_capped_read(self):
        files = ["f%d" % i for i in range(5)]
        self.open_prs = [self.pr_of(n, *files) for n in (9, 31, 20, 22, 21, 40, 8, 25)]   # 7 others share 5 files
        line = self.shares(self.gates_text()[1])
        self.assertEqual(line, ["shares f0, f1, f2 with #8, #20, #21, #22, #25"])
        self.assertEqual(len(self.list_calls), 1)
        argv = self.list_calls[0]
        self.assertEqual(argv[argv.index("--limit") + 1], str(sb.OVERLAP_LIST_CAP))
        self.assertEqual(argv[argv.index("--state") + 1], "open")

    def test_S4_held_pull_requests_get_a_merge_order_by_waiting_time(self):
        self.open_prs = [self.pr_of(1, "a"), self.pr_of(2, "a", "b"), self.pr_of(3, "zzz")]
        t = 1_000_000
        held = lambda n, since: {"kind": "captain", "repo": "acme/app", "number": n, "since": sb.iso(since)}
        decisions = [held(1, t + 500), held(2, t), held(3, t - 900)]   # #3 waited longest but shares nothing; #2 waited longer than #1
        hints = sb.held_merge_order_hints(decisions, self.route, self.world.clock.now)
        self.assertEqual(hints, ["merge order: #2, then #1 (shared files)"])
        self.assertNotIn("#3", " ".join(hints))
        self.assertEqual(len(self.list_calls), 1)

    def test_S4_one_held_pull_request_makes_no_read_and_no_hint(self):
        decisions = [{"kind": "captain", "repo": "acme/app", "number": 1, "since": sb.iso(5)}, {"kind": "notice", "repo": "acme/app", "number": 2, "since": sb.iso(1)}]
        self.assertEqual(sb.held_merge_order_hints(decisions, self.route, self.world.clock.now), [])
        self.assertEqual(self.list_calls, [])

    def test_S5_the_words_are_shares_never_conflicts_and_the_exit_status_is_unchanged(self):
        self.all_proven()
        self.open_prs = []
        quiet = self.run_as("coder", "gates", self.PR)
        self.open_prs = [self.pr_of(9, "a"), self.pr_of(12, "a")]
        loud = self.run_as("coder", "gates", self.PR)
        self.assertEqual(self.shares(loud[1]), ["shares a with #12"])
        self.assertEqual(loud[0], quiet[0])
        self.assertNotIn("conflict", loud[1].lower())
        self.assertNotIn("conflict", "".join(inspect.getsource(f) for f in (sb.overlap_shares_line, sb.overlap_waiting_order)).lower())
        hints = sb.held_merge_order_hints([{"kind": "captain", "repo": "acme/app", "number": n, "since": sb.iso(n)} for n in (9, 12)], self.route, self.world.clock.now)
        self.assertTrue(hints and "conflict" not in hints[0].lower())

    def test_S6_unreadable_and_truncated_pull_requests_are_left_out_the_readable_one_is_named(self):
        self.open_prs = [self.pr_of(9, "a", "b"), self.pr_of(12, "a"), self.pr_of(13, "a", "b", total=5),   # truncated
                         {"number": 14, "files": None, "changedFiles": 1}, {"number": 15, "changedFiles": 1},          # unreadable
                         self.pr_of(16, *["p%d" % i for i in range(101)], "a")]                                          # over the 100-file cap
        code, out = self.gates_text()
        self.assertEqual(self.shares(out), ["shares a with #12"])

    def test_a_path_with_a_control_character_or_over_300_characters_leaves_that_pull_request_out(self):
        self.open_prs = [self.pr_of(9, "a"), self.pr_of(12, "a", "b\x1b[2Jc"), self.pr_of(13, "a", "x" * 301), self.pr_of(14, "a")]
        self.assertEqual(self.shares(self.gates_text()[1]), ["shares a with #14"])

    def test_S6_a_failed_or_garbled_read_gives_no_line_and_the_same_exit_status(self):
        self.open_prs = [self.pr_of(9, "a"), self.pr_of(12, "a")]
        want = self.gates_text()[0]
        self.list_fails = True
        code, out = self.gates_text()
        self.assertEqual((code, self.shares(out)), (want, []))
        self.list_fails = False
        self.open_prs = "not a list"
        self.assertEqual(self.shares(self.gates_text()[1]), [])

    def test_S7_the_daemon_passes_make_no_read_for_this(self):
        self.open_prs = [self.pr_of(1, "a"), self.pr_of(2, "a")]
        self.world.engine.discover(self.world.clock.now())
        self.world.engine.collect_facts()
        sb.derive_decisions(self.world.engine, self.world.clock.now())
        self.assertEqual(self.list_calls, [])

    def test_gates_json_carries_the_shares_line_only_when_there_is_one(self):
        self.open_prs = [self.pr_of(9, "a"), self.pr_of(12, "a")]
        self.assertEqual(self.gates()[1]["shares"], "shares a with #12")
        self.open_prs = []
        self.assertNotIn("shares", self.gates()[1])

    def held_report(self, stale=False):
        t = 1_000_000
        held = lambda n, since: {"id": "pr:app#%d" % n, "title": "t%d" % n, "kind": "captain", "tier": "human", "repo": "acme/app", "number": n, "since": sb.iso(since), "agent": None}
        return {"stale": stale, "message": "stale" if stale else None, "age_seconds": 0, "written_at": sb.iso(t), "generation": None, "errors": [],
                "decisions": [held(1, t + 500), held(2, t), held(3, t - 900)]}

    def decisions_cli(self, *more, stale=False):
        os.environ["HERDR_PANE_ID"] = self.world.panes["own"]
        with captured() as (out, err), mock.patch.object(sb, "decisions_report", lambda *a, **k: self.held_report(stale)):
            code = sb.main(["decisions", *more], runner=self.route, now=self.world.clock.now, wait=lambda sock, seconds: False, socket_call=self.world.herdr.socket)
        return code, out.getvalue(), err.getvalue()

    def test_the_decisions_command_prints_the_merge_order_and_json_carries_it(self):
        self.open_prs = [self.pr_of(1, "a"), self.pr_of(2, "a"), self.pr_of(3, "z")]
        code, out, err = self.decisions_cli()
        self.assertIn("merge order: #2, then #1 (shared files)", out.splitlines())
        code, out, err = self.decisions_cli("--json")
        self.assertEqual(json.loads(out)["merge_order"], ["merge order: #2, then #1 (shared files)"])
        self.open_prs = [self.pr_of(1, "a"), self.pr_of(2, "b")]
        self.assertNotIn("merge_order", json.loads(self.decisions_cli("--json")[1]))

    def test_a_stale_decisions_report_makes_no_read_and_no_hint(self):
        self.open_prs = [self.pr_of(1, "a"), self.pr_of(2, "a")]
        code, out, err = self.decisions_cli(stale=True)
        self.assertNotIn("merge order", out)
        self.assertEqual(self.list_calls, [])

    def test_merge_order_groups_transitively_caps_and_breaks_ties_by_number(self):
        chain = {1: ["a"], 2: ["a", "b"], 3: ["b"], 7: ["x"], 8: ["x"], 9: ["q"]}   # 1-2-3 linked through 2; 7-8 another group; 9 alone
        hints = sb.overlap_waiting_order(chain, [(1, 50), (2, 40), (3, 30), (7, 10), (8, 10), (9, 1)])
        self.assertEqual(hints, ["merge order: #3, then #2, then #1 (shared files)", "merge order: #7, then #8 (shared files)"])
        many = {n: ["s"] for n in range(1, 9)}
        (hint,) = sb.overlap_waiting_order(many, [(n, 100 - n) for n in many])
        self.assertEqual(hint.count("#"), 5)

    def test_two_repos_prefix_each_hint_and_a_failed_read_gives_none(self):
        held = lambda repo, n, s: {"kind": "captain", "repo": repo, "number": n, "since": sb.iso(s)}
        ds = [held("acme/app", 1, 5), held("acme/app", 2, 6), held("acme/b", 3, 5)]
        self.open_prs = [self.pr_of(1, "a"), self.pr_of(2, "a")]
        self.assertEqual(sb.held_merge_order_hints(ds, self.route, self.world.clock.now), ["acme/app: merge order: #1, then #2 (shared files)"])
        self.list_fails = True
        self.assertEqual(sb.held_merge_order_hints(ds, self.route, self.world.clock.now), [])

    def test_S8_an_unreadable_own_list_gives_no_line(self):
        self.open_prs = [{"number": 9, "files": None, "changedFiles": 2}, self.pr_of(12, "a")]
        before = self.gates_text()
        self.assertEqual(self.shares(before[1]), [])
        self.open_prs = [self.pr_of(12, "a")]   # this pull request is not in the listing at all
        self.assertEqual(self.shares(self.gates_text()[1]), [])
        self.assertEqual(before[0], self.gates_text()[0])


class TestLaunchGate(LedgerBase):
    """Slice 3c (E4): `launch` checks the brief's PLAN: link for a consensus record at the plan's current hash. SHADOW ONLY."""

    def setUp(self):
        super().setUp()
        self.work = self.home / "work"
        self.work.mkdir()
        self.extra_config = {"plan_gates": {"repos": {"acme/app": {"mode": "shadow"}}}}
        self.configure()

    def launch(self, brief="Do the thing.\nPLAN: acme/app#7\n", name="newcoder", *more):
        os.environ["HERDR_WORKSPACE_ID"] = "w1"
        os.environ.pop("HERDR_PANE_ID", None)
        argv = ["launch", name, "--agent", "coder", "--dir", str(self.work), "--role", "coder", "--reports-to", "own",
                "--issue", "7", "--brief-file", "-", "--terminal", *more]
        with captured() as (out, err), mock.patch.object(sys, "stdin", io.StringIO(brief)):
            code = sb.main(argv, runner=self.route, now=self.world.clock.now, socket_call=self.world.herdr.socket)
        return code, out.getvalue(), err.getvalue()

    def events(self, name):
        return [e for e in self.world.audit() if e["event"] == name]

    def plan_hash(self):
        ns = types.SimpleNamespace(source="acme/app#7", file=None, ask=None, done_when=None)
        with mock.patch.object(sb, "load_config", return_value=sb.load_config()):
            return sb.load_plan(ns, self.route, self.world.clock.now)[2]["plan_hash"]

    def record_consensus(self, plan_hash):
        sb.plan_ledger.append_entry(self.world.state, {"kind": "consensus", "result": "pass", "pr": "-", "scenario": "-",
                                                       "plan_hash": plan_hash, "by": "reviewer-engine"}, 5)

    def test_a_launch_without_consensus_is_recorded_as_would_refuse_and_still_launches(self):
        code, out, err = self.launch()
        self.assertEqual(code, 0, err)
        self.assertEqual(sorted(json.loads(out)), ["name", "pane", "session", "tab"], "the launch went ahead")
        (event,) = self.events("gate.would_refuse")
        self.assertEqual((event["subject"], event["detail"]["for"], event["detail"]["failed"]), ("launch:newcoder", "launch", ["G0b"]))
        self.assertIn("no consensus record", event["detail"]["reason"])
        self.assertIn("would be refused (shadow", err)

    def test_a_consensus_record_at_the_current_hash_makes_it_quiet(self):
        self.record_consensus(self.plan_hash())
        code, out, err = self.launch()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.events("gate.would_refuse"), [])
        self.assertNotIn("would be refused", err)

    def test_editing_the_plan_voids_the_consensus(self):
        self.record_consensus(self.plan_hash())
        self.plan_issue["body"] = LEDGER_PLAN.replace("Commissioning works.", "Commissioning works, with a new constraint.")
        code, out, err = self.launch()
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.events("gate.would_refuse")), 1)

    def test_a_brief_with_no_plan_link_is_recorded_and_launches(self):
        code, out, err = self.launch(brief="Just do it, no plan\n")
        self.assertEqual(code, 0, err)
        (event,) = self.events("gate.would_refuse")
        self.assertIn("no `PLAN:` link", event["detail"]["reason"])

    def test_a_plan_that_fails_the_check_or_cannot_be_read_is_recorded(self):
        self.plan_issue["body"] = LEDGER_PLAN.replace('pass: the list call returns status 200 and exactly 1 agent named "alpha"', "pass: works")
        self.assertEqual(self.launch(name="c1")[0], 0)
        self.assertIn("fails `plan check`", self.events("gate.would_refuse")[-1]["detail"]["reason"])
        self.assertEqual(self.launch(brief="PLAN: acme/app#99\n", name="c2")[0], 0)
        self.assertIn("could not be read", self.events("gate.would_refuse")[-1]["detail"]["reason"])

    def test_it_never_refuses_even_in_enforce(self):
        self.extra_config = {"plan_gates": {"repos": {"acme/app": {"mode": "enforce"}}}}
        self.configure()
        code, out, err = self.launch()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.events("gate.would_refuse")[0]["detail"]["mode"], "enforce")
        self.assertEqual(self.events("gate.refused"), [])

    def test_not_opted_in_disabled_and_the_kill_file_each_stay_quiet(self):
        for n, repos in enumerate(({}, {"acme/other": {"mode": "shadow"}}, {"acme/app": {"mode": "shadow", "enabled": False}})):
            with self.subTest(repos=repos):
                self.extra_config = {"plan_gates": {"repos": repos}} if repos else {}
                self.configure()
                self.assertEqual(self.launch(name="q%d" % n)[0], 0)
                self.assertEqual(self.events("gate.would_refuse"), [])
        self.extra_config = {"plan_gates": {"repos": {"acme/app": {"mode": "shadow"}}}}
        self.configure()
        (self.world.state / "plan-gates.off").write_text("")
        self.assertEqual(self.launch(name="c9")[0], 0)
        self.assertEqual(self.events("gate.would_refuse"), [])
        self.assertEqual(len(self.events("gate.killed")), 1)

    def test_trouble_is_a_fail_open_and_the_launch_goes_on(self):
        with mock.patch.object(sb.plan_ledger, "launch_findings", side_effect=ValueError("boom")):
            code, out, err = self.launch()
        self.assertEqual(code, 0, err)
        (event,) = self.events("gate.fail_open")
        self.assertEqual((event["detail"]["for"], event["detail"]["first_today"]), ("launch", True))
        self.assertIn("boom", event["detail"]["reason"])

    def test_a_check_that_outruns_its_budget_fails_open_and_does_not_hold_the_launch(self):
        self.extra_config = {"plan_gates": {"repos": {"acme/app": {"mode": "shadow", "budget_ms": 500}}}}
        self.configure()
        base = self.route

        def slow(argv, **kw):
            if argv[0] == FAKE_GH:
                time.sleep(1.5)
            return base(argv, **kw)
        self.route = slow
        started = time.time()
        code, out, err = self.launch()
        self.assertEqual(code, 0, err)
        self.assertIn("no answer within 500 ms", self.events("gate.fail_open")[0]["detail"]["reason"])
        self.assertLess(time.time() - started, 3.5)

    def test_a_resume_is_not_checked(self):
        session = self.world.sessions["coder"]
        os.environ["HERDR_WORKSPACE_ID"] = "w1"
        with captured() as (out, err):
            sb.main(["launch", "coder9", "--resume", session], runner=self.route, now=self.world.clock.now,
                    socket_call=self.world.herdr.socket)
        self.assertEqual(self.events("gate.would_refuse"), [])

    def test_a_consensus_entry_is_a_ledger_kind_and_counts_only_for_its_hash(self):
        self.record_consensus("sha256:" + "a" * 64)
        entries, problem = sb.plan_ledger.read_ledger(self.world.state)
        self.assertIsNone(problem)
        self.assertIsNotNone(sb.plan_ledger.consensus_at(entries, "sha256:" + "a" * 64))
        self.assertIsNone(sb.plan_ledger.consensus_at(entries, "sha256:" + "b" * 64))


class TestCiRecorder(LedgerBase):
    """The built-in `ci` recorder: `gates ci-record <pr>`, and the preflight that refuses the reserved name until it has worked."""

    def setUp(self):
        super().setUp()
        self.set_default_gates()

    def set_default_gates(self):
        self.extra_config = {"plan_gates": {"repos": {"acme/app": {"mode": "shadow"}}}}
        self.configure(evaluators={"ci": ["switchboard"], "reviewer": ["rev"], "tester": ["tst"]})

    def record(self, *more):
        return self.run_as(None, "gates", "ci-record", self.PR, *more)

    def events(self, name):
        return [e for e in self.world.audit() if e["event"] == name]

    def verdicts(self):
        return [(e["scenario"], e["by"], e["head"]) for e in self.ledger() if e["kind"] == "verdict"]

    def test_green_ci_records_a_ci_verdict_for_each_scenario_that_names_ci_at_the_head_and_plan_hash(self):
        code, out, err = self.record()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.verdicts(), [("S1", "switchboard", LEDGER_HEAD), ("U1", "switchboard", LEDGER_HEAD)])
        entry = self.ledger()[0]
        self.assertEqual((entry["evaluator"], entry["result"]), ("ci", "pass"))
        self.assertRegex(entry["plan_hash"], r"^sha256:[0-9a-f]{64}$")
        (event,) = self.events("gate.ci_record")
        self.assertEqual((event["detail"]["ok"], event["detail"]["recorded"]), (True, ["S1", "U1"]))

    def test_it_records_nothing_for_a_failing_pending_or_missing_run(self):
        for rollup, word in (([{"conclusion": "FAILURE", "status": "COMPLETED"}], "failing"),
                             ([{"status": "IN_PROGRESS", "conclusion": ""}], "pending"), ([], "none")):
            with self.subTest(ci=word):
                self.pr["statusCheckRollup"] = rollup
                code, out, err = self.record()
                self.assertEqual(code, 2)
                self.assertIn("CI is %s" % word, err)
        self.assertEqual(self.verdicts(), [])
        self.assertTrue(all(e["detail"]["ok"] is False for e in self.events("gate.ci_record")))

    def test_it_is_bound_to_the_exact_head_and_a_push_voids_it(self):
        self.record()
        self.assertEqual(self.record()[0], 0)
        self.assertEqual(len(self.verdicts()), 2, "a second run records nothing twice")
        self.pr["headRefOid"] = LEDGER_NEW_HEAD
        self.assertEqual(self.record()[0], 0)
        self.assertEqual([v[2] for v in self.verdicts()], [LEDGER_HEAD] * 2 + [LEDGER_NEW_HEAD] * 2)

    def test_it_is_bound_to_the_plan_hash(self):
        self.record()
        self.plan_issue["body"] = LEDGER_PLAN.replace("exactly 1 agent named", "exactly 2 agents named")
        self.assertEqual(self.record()[0], 0)
        self.assertEqual(len({e["plan_hash"] for e in self.ledger()}), 2)

    def test_a_plan_with_no_ci_scenario_or_a_failing_plan_records_nothing(self):
        self.plan_issue["body"] = LEDGER_PLAN.replace("proof: test", "proof: live").replace("evaluator: ci", "evaluator: tester")
        code, out, err = self.record()
        self.assertEqual(code, 0)
        self.assertIn("nothing to record", out)
        self.assertEqual(self.verdicts(), [])
        self.plan_issue["body"] = LEDGER_PLAN.replace('pass: the list call returns status 200 and exactly 1 agent named "alpha"', "pass: works")
        self.assertEqual(self.record()[0], 2)

    def test_the_recorded_verdict_satisfies_g1_for_those_scenarios_and_no_agent_can_use_the_recorders_name(self):
        self.assertEqual(self.record()[0], 0)
        code, report, _ = self.gates_json()
        g1 = next(r for r in report["gates"] if r["gate"] == "G1")
        self.assertFalse(any("S1: ci verdict" in m or "U1: ci verdict" in m for m in g1["missing"]), g1["missing"])
        self.assertTrue(any(m.startswith("S2:") for m in g1["missing"]), "the tester and reviewer scenarios still need theirs")
        ok, why = sb.plan_ledger.may_record_verdict("ci", "switchboard", {"ci": ["switchboard"]}, set())
        self.assertFalse(ok)
        self.assertIn("built-in recorder's name", why)

    def gates_json(self):
        code, out, err = self.run_as("coder", "gates", self.PR, "--json")
        return code, json.loads(out), err

    # -- the preflight

    def test_the_reserved_name_is_refused_until_the_recorder_has_recorded(self):
        code, out, err = self.run_as(None, "gates", "mode", "acme/app", "enforce")
        self.assertEqual(code, 2)
        self.assertIn("has not recorded recently", err)
        self.assertIn("BLOCKED", self.run_as(None, "gates", "preflight", "acme/app")[1])
        self.assertEqual(self.record()[0], 0)
        code, out, err = self.run_as(None, "gates", "mode", "acme/app", "enforce")
        self.assertEqual(code, 0, err)

    def test_a_failed_record_does_not_prove_the_recorder(self):
        self.pr["statusCheckRollup"] = [{"conclusion": "FAILURE", "status": "COMPLETED"}]
        self.record()
        self.assertEqual(self.run_as(None, "gates", "mode", "acme/app", "enforce")[0], 2)

    def test_a_stale_record_does_not_prove_it(self):
        self.record()
        self.world.clock.t += sb.plan_ledger.CI_RECORD_FRESH_SECONDS + 3600
        self.assertEqual(self.run_as(None, "gates", "mode", "acme/app", "enforce")[0], 2)

    def test_a_hand_edited_enforce_runs_as_shadow_until_the_recorder_is_proven(self):
        self.extra_config = {"plan_gates": {"repos": {"acme/app": {"mode": "enforce"}}}}
        self.configure(evaluators={"ci": ["switchboard"]})
        code, out, err = self.run_as("coder", "gates-check", self.PR, "--for", "ready", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["mode"], "shadow")
        self.assertIn("has not recorded recently", json.loads(out)["downgraded"])
        self.record()
        code, out, err = self.run_as("coder", "gates-check", self.PR, "--for", "ready", "--json")
        self.assertEqual((code, json.loads(out)["mode"]), (10, "enforce"))

    def test_an_agent_registered_for_ci_still_passes_the_preflight_and_none_does_not(self):
        self.configure(evaluators={"ci": ["cibot"]})
        self.assertEqual(self.run_as(None, "gates", "mode", "acme/app", "enforce")[0], 0)
        self.configure(evaluators={})
        self.assertEqual(self.run_as(None, "gates", "mode", "acme/app", "shadow")[0], 0)
        code, out, err = self.run_as(None, "gates", "mode", "acme/app", "enforce")
        self.assertEqual(code, 2)
        self.assertIn("no `ci` recorder is registered", err)

    def test_preflight_says_owner_verdicts_come_only_from_the_owners_terminal(self):
        self.assertIn("only from the owner's own terminal", self.run_as(None, "gates", "preflight", "acme/app")[1])


class TestOwnerTerminal(LedgerBase):
    """The owner's own terminal is established, not assumed: a controlling TTY and no agent process among the ancestors."""

    class Tty:
        def __init__(self, tty):
            self.tty = tty

        def isatty(self):
            return self.tty

    def chain(self, table):
        """A fake `ps`: {pid: (ppid, command)}; None for a pid it does not know."""
        return lambda pid: table.get(pid)

    def problem(self, table, start=100, tty=True, **kw):
        return sb.owner_terminal_problem(self.Tty(tty), self.Tty(tty), self.chain(table), start, **kw)

    def test_a_terminal_with_no_agent_ancestor_is_the_owners(self):
        table = {100: (90, "-zsh"), 90: (80, "/Applications/Term.app/Contents/MacOS/Term"), 80: (1, "/sbin/launchd")}
        self.assertIsNone(self.problem(table))

    def test_pipes_are_not_a_terminal(self):
        table = {100: (1, "-zsh")}
        for stdin, stdout in ((False, True), (True, False), (False, False)):
            with self.subTest(stdin=stdin, stdout=stdout):
                got = sb.owner_terminal_problem(self.Tty(stdin), self.Tty(stdout), self.chain(table), 100)
                self.assertIn("not a terminal", got)

    def test_an_agent_ancestor_anywhere_in_the_chain_refuses(self):
        for command in ("/home/u/.local/bin/opencode --agent coder", "/opt/bin/fleet-opencode -s ses_1", "node /opt/lib/opencode/cli.js run",
                        "/usr/local/bin/copilot --agent x"):
            with self.subTest(command=command):
                table = {100: (90, "-zsh"), 90: (80, "sh -c run"), 80: (70, command), 70: (1, "/sbin/launchd")}
                self.assertIn("an agent process is an ancestor", self.problem(table))

    def test_a_chain_that_cannot_be_read_or_does_not_end_refuses(self):
        self.assertIn("cannot be read", self.problem({100: (90, "-zsh")}))          # 90 is unknown
        loop = {n: (n + 1, "-zsh") for n in range(100, 140)}
        self.assertIn("deeper than 5", self.problem(loop, depth=5))
        self.assertIn("cannot be established", sb.owner_terminal_problem(object(), object(), self.chain({}), 100))

    def test_a_fake_ps_earlier_on_path_is_never_run(self):
        fake_dir = self.home / "fakebin"
        fake_dir.mkdir()
        marker = self.home / "fake-ps-ran"
        fake = fake_dir / "ps"
        fake.write_text("#!/bin/sh\ntouch %s\necho '1 -zsh'\n" % marker)
        fake.chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": "%s:/usr/bin:/bin" % fake_dir}):
            got = sb._ps_line(os.getpid())
        self.assertFalse(marker.exists(), "a ps found on PATH decided nothing")
        self.assertIsNotNone(got, "the fixed-path ps answered")

    def test_a_ps_that_is_not_the_expected_binary_is_refused(self):
        mine = self.home / "ps"
        mine.write_text("#!/bin/sh\necho '1 -zsh'\n")
        mine.chmod(0o755)   # owned by the test user, not root
        with mock.patch.object(sb, "PS_CANDIDATES", (str(mine), str(self.home / "nope"))):
            self.assertIsNone(sb._trusted_ps())
            self.assertIsNone(sb._ps_line(os.getpid()), "no trusted ps: the chain cannot be read, so the caller refuses")
            self.assertIn("cannot be read", sb.owner_terminal_problem(self.Tty(True), self.Tty(True), None, os.getpid()))

    def test_the_child_runs_with_a_scrubbed_environment(self):
        self.assertEqual(sb.PS_ENV["PATH"], "/usr/bin:/bin")
        self.assertNotIn("HOME", sb.PS_ENV)
        seen = {}
        real = subprocess.run

        def spy(argv, **kw):
            seen.update(argv=argv, env=kw.get("env"))
            return real(argv, **kw)
        with mock.patch.object(sb.subprocess, "run", spy):
            sb._ps_line(os.getpid())
        self.assertEqual(seen["env"], dict(sb.PS_ENV))
        self.assertIn(seen["argv"][0], sb.PS_CANDIDATES)

    def test_a_real_ps_unreadable_pid_is_refused_not_guessed(self):
        self.assertIsNone(sb._ps_line(2 ** 22 + 12345), "no such process: None, which the caller turns into a refusal")

    def test_an_agent_without_its_session_variables_is_refused_for_the_owner_verdict_and_the_reason_is_logged(self):
        self.plan_issue["body"] = LEDGER_PLAN.replace("    evaluator: reviewer", "    evaluator: owner")
        self.terminal_problem = "an agent process is an ancestor of this command (opencode)"
        code, out, err = self.run_as(None, "verdict", "S3", "--pr", self.PR, "--as", "owner", "--result", "pass", "--evidence", "x")
        self.assertEqual(code, 2)
        self.assertIn("not established as the owner's own terminal", err)
        self.assertIn("an agent process is an ancestor", err)
        (event,) = [e for e in self.world.audit() if e["event"] == "plan.verdict.refused"]
        self.assertIn("an agent process is an ancestor", event["detail"]["why"])
        self.assertEqual([e for e in self.ledger() if e["kind"] == "verdict"], [])

    def test_the_same_check_guards_mode_changes_and_the_kill_file(self):
        self.terminal_problem = "standard input and output are not a terminal (an agent's tool shell runs on pipes)"
        before = self.config_file.read_text()
        self.assertEqual(self.run_as(None, "gates", "off")[0], 2)
        self.assertEqual(self.run_as(None, "gates", "mode", "acme/app", "off")[0], 2)
        self.assertEqual(self.config_file.read_text(), before)
        self.terminal_problem = None
        self.assertEqual(self.run_as(None, "gates", "off")[0], 0)

    def test_the_terminal_check_is_one_function_used_by_every_owner_only_command(self):
        text = switchboard_source()
        self.assertEqual(text.count("owner_terminal_problem()"), 1, "the check is called from exactly one place")
        for name in ("gates_caller_may_switch", "cmd_verdict"):
            self.assertIn("gates_caller_kind(", inspect.getsource(getattr(sb, name)), name)
        self.assertIn("THE ONE human-terminal check", inspect.getsource(sb.gates_caller_kind))

    def test_the_chief_of_staff_session_does_not_need_a_terminal(self):
        self.world.add_agent("cos", fleet={"role": "chief-of-staff"})
        self.terminal_problem = "not a terminal"
        self.assertEqual(self.run_as("cos", "gates", "off")[0], 0)


class TestImpactFloorOwnerDecision(LedgerBase):
    """#553: `impact floor` says what the daemon decides under the owner-hold rule (read from the same report), so a pull request the daemon holds never reads NONE. The REAL matrix file."""

    def setUp(self):
        super().setUp()
        self.extra_config = dict(FLOOR_CONFIG, plan_gates={"repos": {"acme/app": {"mode": "shadow"}}})
        self.configure()

    def files(self, *paths):
        self.pr.update({"changedFiles": len(paths), "files": [{"path": p, "additions": 1, "deletions": 0} for p in paths]})

    def floor(self, *extra):
        code, out, err = self.run_as("coder", "impact", "floor", self.PR, *extra)
        self.assertEqual(code, 0, err)
        return out

    def test_s1_a_credential_module_outside_the_old_globs_reads_hold_and_names_the_path_and_its_class(self):
        self.files("shims/gh")
        out = self.floor()
        self.assertEqual(out.count("HOLD for the owner"), 1, out)
        self.assertIn("top tier path (credentials): shims/gh", out)
        self.assertIn("path floor (older advisory, not the owner's rule): NONE", out, "the old decision is still shown, labelled")

    def test_s2_an_agent_definition_prose_edit_says_not_held_and_gives_the_reason(self):
        self.files("agents/opencode/coder.md")
        with mock.patch.object(sb, "agent_block_states", return_value={"agents/opencode/coder.md": "unchanged"}):
            out = self.floor()
        self.assertEqual(out.count("not held for the owner"), 1, out)
        self.assertIn("because: definition change without a permission block change", out)
        self.assertNotIn("HOLD for the owner", out)
        self.files("docs/switchboard.md")
        out = self.floor()
        self.assertIn("not held", out)
        self.assertIn("because: no changed path is a top tier path", out)

    def test_s3_the_json_equals_what_the_daemon_decides_for_five_fixtures(self):
        fixtures = (["shims/gh"], [".github/workflows/ci.yml"], ["api/routes/users.py"], ["agents/opencode/coder.md"], ["docs/switchboard.md"])
        for paths in fixtures:
            self.files(*paths)
            with mock.patch.object(sb, "agent_block_states", return_value={p: "unchanged" for p in paths}):
                shown = json.loads(self.floor("--json"))
                engine = self.world.new_engine("daemon")
                engine.gh_runner = self.route
                engine.config, engine.state_dir = sb.load_config(), self.world.state
                report = sb.pr_floor_report(engine, "acme/app", 9)
                what, _ = sb.impact_plan(engine, report, [], sb.read_impact_state(self.world.state)[0], {}, None)
            self.assertEqual((shown["owner_decision"], shown["owner_reasons"]), (report["owner_decision"], report["owner_reasons"]), paths)
            self.assertEqual(what in ("add", "held", "cleared"), shown["owner_decision"] == "hold", "the daemon's plan %s agrees with the command's %s for %s" % (what, shown["owner_decision"], paths))
            self.assertEqual(shown["owner_decision"], {"shims/gh": "hold", ".github/workflows/ci.yml": "hold", "api/routes/users.py": "second-review", "agents/opencode/coder.md": "second-review"}.get(paths[0], "none"), paths)

    def cut(self, *paths, total=3000):
        self.pr.update({"changedFiles": total, "files": [{"path": p, "additions": 1, "deletions": 0} for p in paths]})

    def test_a_complete_list_says_how_many_files_were_read_in_the_headline(self):
        self.files("docs/switchboard.md", "docs/plan-template.md")
        out = self.floor()
        self.assertIn("not held, 2 files read (advisory: nothing is written)", out)
        self.assertNotIn("CANNOT TELL", out)

    def test_a_cut_list_in_a_repo_with_no_floor_globs_never_reads_as_not_held(self):
        self.extra_config = {"plan_gates": {"repos": {"acme/app": {"mode": "shadow"}}}}   # no impact_floor globs for the repo
        self.configure()
        self.cut(*["docs/f%d.md" % n for n in range(100)])
        out = self.floor()
        self.assertIn("CANNOT TELL: only 100 of 3000 files were read", out)
        self.assertIn("(the daemon's decision for the files it read: not held)", out, "the daemon's own answer, printed as it is")
        self.assertIn("this is not a verdict of \"not held\"", out)
        self.assertNotIn("not held, ", out.split("\n")[0])
        shown = json.loads(self.floor("--json"))
        self.assertEqual((shown["owner_decision"], shown["complete"], shown["files_read"], shown["files_total"]), ("none", False, 100, 3000))

    def test_a_cut_list_with_a_top_tier_path_among_the_files_read_is_a_hold(self):
        self.cut("shims/gh", *["docs/f%d.md" % n for n in range(99)])
        out = self.floor()
        self.assertIn("HOLD for the owner, 100 files read", out.split("\n")[0])
        self.assertNotIn("CANNOT TELL", out)

    def test_a_cut_list_in_a_repo_with_floor_globs_is_held_on_purpose_as_the_daemon_holds_it(self):
        self.cut(*["docs/f%d.md" % n for n in range(100)])   # the repo of this class has floor globs
        out = self.floor()
        self.assertIn("HOLD for the owner, 100 files read", out.split("\n")[0])
        self.assertIn("floor unknown: GitHub listed 100 of 3000", out)

    def test_the_cut_list_fixtures_equal_what_the_daemon_decides_too(self):
        for globs in (True, False):
            self.extra_config = dict(FLOOR_CONFIG, plan_gates={"repos": {"acme/app": {"mode": "shadow"}}}) if globs else {"plan_gates": {"repos": {"acme/app": {"mode": "shadow"}}}}
            self.configure()
            self.cut("docs/a.md", *["docs/f%d.md" % n for n in range(99)])
            shown = json.loads(self.floor("--json"))
            engine = self.world.new_engine("daemon")
            engine.gh_runner = self.route
            engine.config, engine.state_dir = sb.load_config(), self.world.state
            report = sb.pr_floor_report(engine, "acme/app", 9)
            what, _ = sb.impact_plan(engine, report, [], sb.read_impact_state(self.world.state)[0], {}, None)
            self.assertEqual((shown["owner_decision"], shown["owner_reasons"]), (report["owner_decision"], report["owner_reasons"]), globs)
            self.assertEqual(what in ("add", "held", "cleared"), shown["owner_decision"] == "hold", (globs, what))

    def renamed(self, source=None):
        item = {"path": "docs/neutral.md", "additions": 0, "deletions": 0, "changeType": "RENAMED"}
        if source:
            item["previous_filename"] = source
        self.pr.update({"changedFiles": 1, "files": [item]})

    def daemon_agrees(self, shown):
        engine = self.world.new_engine("daemon")
        engine.gh_runner = self.route
        engine.config, engine.state_dir = sb.load_config(), self.world.state
        report = sb.pr_floor_report(engine, "acme/app", 9)
        what, _ = sb.impact_plan(engine, report, [], sb.read_impact_state(self.world.state)[0], {}, None)
        self.assertEqual((shown["owner_decision"], shown["owner_reasons"]), (report["owner_decision"], report["owner_reasons"]))
        self.assertEqual(what in ("add", "held", "cleared"), shown["owner_decision"] == "hold")

    def test_a_rename_out_of_a_top_tier_path_with_its_source_known_is_a_hold_naming_the_source_and_its_class(self):
        for globs in (True, False):
            self.extra_config = dict(FLOOR_CONFIG, plan_gates={"repos": {"acme/app": {"mode": "shadow"}}}) if globs else {"plan_gates": {"repos": {"acme/app": {"mode": "shadow"}}}}
            self.configure()
            self.renamed(source="shims/gh")
            out = self.floor()
            self.assertIn("HOLD for the owner, 1 file read", out.split("\n")[0], globs)
            self.assertIn("top tier path (credentials): shims/gh", out)
            self.daemon_agrees(json.loads(self.floor("--json")))

    def test_a_rename_whose_source_path_is_not_listed_never_reads_as_not_held_in_a_repo_with_no_floor_globs(self):
        self.extra_config = {"plan_gates": {"repos": {"acme/app": {"mode": "shadow"}}}}
        self.configure()
        self.renamed()
        out = self.floor()
        self.assertIn("CANNOT TELL: 1 renamed or copied file(s) with no source path (the daemon's decision for the paths it saw: not held)", out)
        self.assertIn("this is not a verdict of \"not held\"", out)
        self.assertNotIn("not held, ", out.split("\n")[0])
        shown = json.loads(self.floor("--json"))
        self.assertEqual((shown["owner_decision"], shown["renamed_no_source"]), ("none", ["docs/neutral.md"]), "the daemon reads it as none: said, not changed here")
        self.daemon_agrees(shown)

    def test_a_rename_whose_source_path_is_not_listed_is_held_in_a_repo_with_floor_globs_as_the_daemon_holds_it(self):
        self.renamed()   # the repo of this class has floor globs
        out = self.floor()
        self.assertIn("HOLD for the owner, 1 file read", out.split("\n")[0])
        self.assertIn("renamed or copied file(s) with no known source path", out)
        self.daemon_agrees(json.loads(self.floor("--json")))

    def test_s4_a_rule_file_that_cannot_be_read_is_held_on_purpose_with_the_reason_and_nothing_is_written(self):
        self.files("docs/switchboard.md")

        def broken(path=None):
            raise sb.impact_floor.MatrixError("the matrix file is not valid JSON")
        with mock.patch.object(sb.impact_floor, "load_matrix", broken):
            out = self.floor()
            shown = json.loads(self.floor("--json"))
        self.assertEqual(out.count("held on purpose"), 1, out)
        self.assertIn("not valid JSON", out)
        self.assertEqual((shown["owner_decision"], shown["decision"]), ("hold", "hold"))
        self.assertIn("held on purpose", shown["owner_reasons"][0])
        self.assertEqual(self.ledger(), [])
        self.assertEqual([e for e in self.world.audit() if e["event"].startswith(("gate.", "plan.", "impact."))], [])

    def test_s5_the_old_json_fields_are_still_there_next_to_the_owner_decision(self):
        self.files("shims/gh")
        shown = json.loads(self.floor("--json"))
        for field in ("decision", "reasons", "floor_paths", "globs"):
            self.assertIn(field, shown)
        for field in ("owner_decision", "owner_reasons"):
            self.assertIn(field, shown)

    def test_s6_the_command_reads_the_reports_owner_decision_and_holds_no_path_or_class_of_the_rule(self):
        import inspect
        source = inspect.getsource(sb.cmd_impact_floor)
        block = sb.impact_floor.load_matrix()["owner_hold"]
        literals = list(block["top_tier_classes"]) + [g for globs in block["top_tier_paths"].values() for g in globs]
        self.assertEqual([x for x in literals if '"%s"' % x in source or "'%s'" % x in source], [], "a path or class of the rule is written in the command")
        self.assertIn('report.get("owner_decision")', source)
        self.assertNotIn("owner_decide(", source, "no second copy of the rule")


class TestImpactFloorCommandAndPass(LedgerBase):
    """`impact floor <pr>` and the daemon's advisory `gate.would_hold`: both read, neither writes a label, comment or ledger entry."""

    def setUp(self):
        super().setUp()
        top_tier_migrations(self)
        self.extra_config = dict(FLOOR_CONFIG, plan_gates={"repos": {"acme/app": {"mode": "shadow"}}})
        self.configure()
        self.pr.update({"changedFiles": 2, "files": [{"path": "migrations/0002.sql", "additions": 1, "deletions": 0},
                                                       {"path": "tests/test_a.py", "additions": 50000, "deletions": 90000}]})

    def test_a_pr_that_touches_a_floor_path_would_hold_and_the_command_writes_nothing(self):
        code, out, err = self.run_as("coder", "impact", "floor", self.PR, "--json")
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertEqual((report["decision"], report["floor_paths"], report["complete"]), ("hold", ["migrations/0002.sql"], True))
        self.assertEqual(self.ledger(), [])
        self.assertEqual([e for e in self.world.audit() if e["event"].startswith(("gate.", "plan."))], [])
        code, out, err = self.run_as("coder", "impact", "floor", self.PR)
        self.assertIn("HOLD for the owner, 2 files read (advisory: nothing is written)", out)   # #553: the headline is the owner decision and the files read (was "HOLD (advisory...")

    def test_a_huge_change_outside_the_floor_does_not_hold_and_a_rating_can_add_one(self):
        self.pr.update({"changedFiles": 1, "files": [{"path": "src/app.py", "additions": 100000, "deletions": 100000}]})
        self.assertEqual(json.loads(self.run_as("coder", "impact", "floor", self.PR, "--json")[1])["decision"], "none")
        got = json.loads(self.run_as("coder", "impact", "floor", self.PR, "--rating", "critical/remote", "--rating", "negligible/eliminated", "--json")[1])
        self.assertEqual((got["decision"], len(got["rated"])), ("hold", 1))

    def test_a_huge_diff_with_a_truncated_file_list_holds_as_unknown_and_the_daemon_records_it(self):
        self.pr.update({"changedFiles": 3000, "files": [{"path": "src/f%d.py" % n} for n in range(100)]})
        report = json.loads(self.run_as("coder", "impact", "floor", self.PR, "--json")[1])
        self.assertEqual((report["decision"], report["complete"], report["floor_paths"]), ("hold", False, []))
        self.assertIn("GitHub listed 100 of 3000", report["unknown"])
        self.assertIn("unknown floor, held on purpose", self.run_as("coder", "impact", "floor", self.PR)[1])
        hub = FakeHub({"acme/app": [{"number": 9, "head": {"sha": LEDGER_HEAD}, "body": "PLAN: acme/app#7", "draft": False}]})
        engine = self.world.new_engine("daemon")
        engine.hub, engine.gh_runner = hub, self.route
        engine.config, engine.state_dir = sb.load_config(), self.world.state
        sb.ci_record_pass(engine, 100000.0)
        sb.impact_would_hold_pass(engine, 100000.0)
        (event,) = [e for e in self.world.audit() if e["event"] == "gate.would_hold"]
        self.assertIn("GitHub listed 100 of 3000", event["detail"]["unknown"])

    def test_a_rename_out_of_a_floor_path_still_holds_with_or_without_the_old_path(self):
        self.pr.update({"changedFiles": 1, "files": [{"path": "elsewhere/0002.sql", "previous_filename": "migrations/0002.sql", "changeType": "RENAMED"}]})
        report = json.loads(self.run_as("coder", "impact", "floor", self.PR, "--json")[1])
        self.assertEqual((report["decision"], report["floor_paths"]), ("hold", ["migrations/0002.sql"]))
        self.pr["files"] = [{"path": "elsewhere/0002.sql", "changeType": "RENAMED"}]          # gh gave no source path
        report = json.loads(self.run_as("coder", "impact", "floor", self.PR, "--json")[1])
        self.assertEqual(report["decision"], "hold")
        self.assertIn("renamed or copied", report["unknown"])
        self.pr["files"] = [{"path": "elsewhere/a.py", "changeType": "MODIFIED"}]             # an ordinary change outside: still no hold
        self.assertEqual(json.loads(self.run_as("coder", "impact", "floor", self.PR, "--json")[1])["decision"], "none")

    def test_a_malformed_rating_names_the_valid_cells(self):
        code, out, err = self.run_as("coder", "impact", "floor", self.PR, "--rating", "huge/often")
        self.assertEqual(code, 2)
        self.assertIn("Catastrophic", err)
        self.assertIn("Improbable", err)

    def test_the_daemon_pass_audits_would_hold_once_per_head_and_writes_no_label(self):
        hub = FakeHub({"acme/app": [{"number": 9, "head": {"sha": LEDGER_HEAD}, "body": "PLAN: acme/app#7", "draft": False}]})
        engine = self.world.new_engine("daemon")
        engine.hub, engine.gh_runner = hub, self.route          # route raises on any write
        engine.config, engine.state_dir = sb.load_config(), self.world.state
        t = 100000.0
        sb.ci_record_pass(engine, t)
        sb.impact_would_hold_pass(engine, t)
        sb.impact_would_hold_pass(engine, t + 10)
        events = [e for e in self.world.audit() if e["event"] == "gate.would_hold"]
        self.assertEqual(len(events), 1)
        self.assertEqual((events[0]["subject"], events[0]["detail"]["floor_paths"], events[0]["detail"]["advisory"]),
                         ("acme/app#9", ["migrations/0002.sql"], True))
        self.pr["headRefOid"] = LEDGER_NEW_HEAD
        hub.prs["acme/app"] = [{"number": 9, "head": {"sha": LEDGER_NEW_HEAD}, "body": "PLAN: acme/app#7", "draft": False}]
        sb.ci_record_pass(engine, t + 400)
        sb.impact_would_hold_pass(engine, t + 400)
        self.assertEqual(len([e for e in self.world.audit() if e["event"] == "gate.would_hold"]), 2, "a new head is judged again")

    def test_an_unreadable_matrix_file_is_said_loudly_by_the_pass_and_the_command_never_read_as_no_floor(self):
        mod = sb.load_module("impact_floor")
        broken = mock.patch.object(mod, "floor_for", side_effect=mod.MatrixError("the impact matrix file cannot be read (OSError: gone)"))
        hub = FakeHub({"acme/app": [{"number": 9, "head": {"sha": LEDGER_HEAD}, "body": "PLAN: acme/app#7", "draft": False}]})
        engine = self.world.new_engine("daemon")
        engine.hub, engine.gh_runner = hub, self.route
        engine.config, engine.state_dir = sb.load_config(), self.world.state
        sb.ci_record_pass(engine, 100000.0)
        with broken:
            sb.impact_would_hold_pass(engine, 100000.0)
            code, out, err = self.run_as("coder", "impact", "hold", "--dry-run")
        self.assertEqual([e for e in self.world.audit() if e["event"] == "gate.would_hold"], [], "no judgement is made")
        errors = [e for e in self.world.audit() if e["event"] == "impact.error"]
        self.assertEqual([e["detail"].get("floor") for e in errors], ["unreadable"], "the pass says so, loudly")
        self.assertEqual(code, sb.EXIT_ERROR)
        self.assertEqual(len([line for line in err.splitlines() if line.strip()]), 1, err)
        self.assertIn("cannot be read", err)

    def test_the_floor_report_carries_the_owner_hold_tier_as_advisory_information(self):
        self.top_tier_patcher.stop()   # this test is about the REAL matrix: a floor path that is not a top tier path asks for a second review
        report = json.loads(self.run_as("coder", "impact", "floor", self.PR, "--json")[1])
        self.assertEqual(report["decision"], "hold", "the labels still follow the old decision")
        self.assertEqual(report["owner_decision"], "second-review", "a floor path outside the top tier: no owner clear")
        self.pr.update({"changedFiles": 1, "files": [{"path": "shims/gh", "additions": 1, "deletions": 0}]})
        report = json.loads(self.run_as("coder", "impact", "floor", self.PR, "--json")[1])
        self.assertEqual(report["owner_decision"], "hold")
        self.assertTrue(any("shims/gh" in reason for reason in report["owner_reasons"]), report["owner_reasons"])

    def test_the_pass_is_off_when_disabled_or_killed_and_unlisted_repos_are_not_read(self):
        for edit in ("disabled", "killed"):
            with self.subTest(edit=edit):
                hub = FakeHub({"acme/app": [{"number": 9, "head": {"sha": LEDGER_HEAD}, "body": "PLAN: acme/app#7", "draft": False}]})
                engine = self.world.new_engine("daemon")
                engine.hub, engine.gh_runner = hub, self.route
                engine.config, engine.state_dir = sb.load_config(), self.world.state
                if edit == "disabled":
                    engine.config = dict(engine.config, impact_floor=dict(engine.config["impact_floor"], enabled=False))
                else:
                    (self.world.state / "plan-gates.off").write_text("")
                sb.ci_record_pass(engine, 100000.0)
                sb.impact_would_hold_pass(engine, 100000.0)
                self.assertEqual([e for e in self.world.audit() if e["event"] == "gate.would_hold"], [])
        (self.world.state / "plan-gates.off").unlink(missing_ok=True)


class TestPrClaimLine(LedgerBase):
    """#943: `CLAIMS:` directly under `PLAN:`; the neutral plan is LEDGER_PLAN (per-PR S1, S2 (epic by default: tester measure? no, live: pr), S3, U1; S4 epic)."""

    def setUp(self):
        super().setUp()
        self.configure(evaluators={"reviewer": ["rev"], "tester": ["tst"], "owner": ["own"], "ci": ["cibot"]})
        self.scenarios = sb.plan_check.parse_scenarios(sb.plan_check.scenario_block(LEDGER_PLAN))

    def body(self, claims):
        self.pr["body"] = "PLAN: acme/app#7\n%scanon: updated the docs" % ("CLAIMS: %s\n" % claims if claims is not None else "")

    def g1(self):
        code, report, err = self.gates()
        self.assertIn(code, (0, 1), err)
        return self.row(report, "G1")

    def assert_counts_only_the_claim(self):
        self.body("S1 S3 U1")
        for sid in ("S1", "S3", "U1"):
            self.assertEqual(self.prove("coder", sid)[0], 0)
        for who, sid, ev in (("cibot", "S1", "ci"), ("rev", "S3", "reviewer"), ("cibot", "U1", "ci")):
            self.assertEqual(self.verdict(who, sid, ev)[0], 0)
        row = self.g1()
        self.assertEqual(row["status"], "ok", row)
        self.assertIn("3 of 3 claimed scenarios proven", row["detail"])
        self.assertIn("left to the epic's other pull requests by the CLAIMS line: S2", row["detail"])
        code, _, err = self.prove("coder", "S2")
        self.assertNotEqual(code, 0)
        self.assertIn("not on this pull request's `CLAIMS:` line", err)

    def test_s3_the_gate_counts_exactly_the_claimed_scenarios_and_leaves_the_rest_to_the_epic(self):
        self.assert_counts_only_the_claim()

    def test_s5_a_mutant_that_counts_unclaimed_scenarios_fails_the_claim_test(self):
        every = lambda scenarios, body: ([s for s in scenarios if sb.plan_ledger.claim_of(s) == "pr"], [], None)
        with mock.patch.object(sb.load_plan_ledger(), "pr_scenarios", every):
            with self.assertRaises(AssertionError):
                self.assert_counts_only_the_claim()

    def test_s8_a_claim_naming_an_undeclared_scenario_or_an_epic_one_is_refused_and_all_declared_count(self):
        for bad in ("S1 S9", "S4"):
            with self.subTest(claims=bad):
                self.body(bad)
                row = self.g1()
                self.assertEqual(row["status"], "missing", row)
                self.assertTrue(any(m.startswith("refused:") for m in row["missing"]), row)
                code, _, err = self.prove("coder", "S1")
                self.assertNotEqual(code, 0)
                self.assertIn("refused", err)
        self.assertEqual(self.ledger(), [])
        self.body("S1 S2 S3 U1")
        ids, error = sb.plan_ledger.pr_claim(self.pr["body"], self.scenarios)
        self.assertEqual((ids, error), (["S1", "S2", "S3", "U1"], None))
        self.assertEqual([s["id"] for s in sb.plan_ledger.pr_scenarios(self.scenarios, self.pr["body"])[0]], ["S1", "S2", "S3", "U1"])
        self.body("")
        self.assertIn("names no scenario", sb.plan_ledger.pr_claim("PLAN: x\nCLAIMS:\n", self.scenarios)[1])

    def test_s4_a_pull_request_without_a_claim_line_behaves_exactly_as_before(self):
        baseline = ["S1", "S2", "S3", "U1"]
        for body in (None, "", "PLAN: acme/app#7", "PLAN: acme/app#7\ncanon: n/a docs",
                     "Notes\nPLAN: acme/app#7 and CLAIMS: S1", "PLAN: acme/app#7\n    CLAIMS"):
            with self.subTest(body=body):
                claimed, left, error = sb.plan_ledger.pr_scenarios(self.scenarios, body)
                self.assertEqual(([s["id"] for s in claimed], left, error), (baseline, [], None))
        self.body(None)
        for sid in ("S1", "S2", "S3", "U1"):
            self.assertEqual(self.prove("coder", sid)[0], 0, sid)
        row = self.g1()
        self.assertIn("of 4 claimed scenarios", row["detail"])
        self.assertNotIn("CLAIMS", row["detail"])

    def test_a_claim_line_hidden_in_a_code_fence_or_an_html_comment_narrows_nothing(self):
        for body in ("PLAN: real#1\ncanon: x\n\n```\nPLAN: fake#9\nCLAIMS: S1\n```", "PLAN: real#1\n<!--\nPLAN: x\nCLAIMS: S1\n-->",
                     "<!-- PLAN: x\nCLAIMS: S1 -->\nPLAN: real#1", "~~~\nPLAN: x\nCLAIMS: S1\n~~~\nPLAN: real#1\n",
                     "<!--\nPLAN: x\nCLAIMS: S1\n-->\nPLAN: real#1", "<!--\nPLAN: x\nCLAIMS: S1", "<!-- one line\nPLAN: x\nCLAIMS: S1\nmore -->\nPLAN: real#1\ncanon: x",
                     "<!--PLAN: x-->\n<!--\nPLAN: y\nCLAIMS: S2\n-->PLAN: real#1", "PLAN: real#1\n```\nCLAIMS: S1\n```"):
            with self.subTest(body=body):
                claimed, left, error = sb.plan_ledger.pr_scenarios(self.scenarios, body)
                hidden = next(n for n, text in enumerate(body.split("\n"), 1) if text.startswith("CLAIMS:")); self.assertEqual(claimed, []); self.assertIn("line %d" % hidden, error); self.assertIn("must stand directly under the `PLAN:` line", error)
        claimed = sb.plan_ledger.pr_scenarios(self.scenarios, "```\nignored\n```\nPLAN: real#1\nCLAIMS: S1")[0]
        self.assertEqual([s["id"] for s in claimed], ["S1"])

    FENCED = "```\nPLAN: acme/other-service#9\n```\nPLAN: acme/app#7\nCLAIMS: S1\n"

    def fenced_plan_read(self, reader):
        return reader([], 1, self.FENCED)[0]

    def test_a_fenced_plan_line_before_the_real_one_is_read_by_no_gate_and_no_claim(self):
        self.assertEqual(self.fenced_plan_read(sb.authoritative_plan), "acme/app#7")
        self.assertEqual(sb.authoritative_plan([], 1, "<!--\nPLAN: acme/other-service#9\n-->\nPLAN: acme/app#7")[0], "acme/app#7")
        self.assertEqual(sb.plan_ledger.claim_text(self.FENCED), "S1")
        self.assertEqual(sb.authoritative_plan([], 1, "```\nPLAN: acme/other-service#9\n```\n"), (None, None))

    def test_mutant_authoritative_plan_on_the_raw_body_fails_the_fenced_line_test(self):
        def mutant(entries, pr, body):
            found = sb.PLAN_LINE_RE.search(body or "")
            return (found.group(1).strip("<>.,"), "raw") if found else (None, None)
        with self.assertRaises(AssertionError):
            self.assertEqual(self.fenced_plan_read(mutant), "acme/app#7")

    READERS = {"G1": "evaluate_gates", "prove": "_scenario_of", "verdict S": "_scenario_of", "verdict --all": "cmd_verdict", "ci recorder": "ci_record_core"}

    def drive_readers(self):
        """One PR claims S1 only (of S1, S2, S3, U1); each reader must see only S1."""
        self.body("S1")
        row = self.g1()
        self.assertIn("claimed scenarios proven", row["detail"])
        self.assertTrue(row["detail"].startswith("0 of 1 claimed"), row["detail"])                 # G1
        self.assertNotEqual(self.prove("coder", "S3")[0], 0)                                         # prove
        self.assertNotEqual(self.verdict("rev", "S3", "reviewer")[0], 0)                             # verdict S
        self.assertEqual(self.prove("coder", "S1")[0], 0)
        code, _, err = self.run_as("cibot", "verdict", "--all", "--pr", self.PR, "--as", "ci", "--result", "pass", "--head", LEDGER_HEAD, "--evidence", "judged it: matches the scenario")
        self.assertEqual(code, 0, err)
        self.assertEqual([e["scenario"] for e in self.ledger() if e["kind"] == "verdict"], ["S1"])    # verdict --all
        ctx = sb._ledger_context(types.SimpleNamespace(pr=self.PR, plan=None, ask=None, head=None), self.route, self.world.clock.now, False)
        self.assertEqual(sb.ci_record_core(ctx, self.world.clock.now, quiet=True)["scenarios"], ["S1"])   # ci recorder

    def test_each_reader_of_the_claim_sees_only_the_claimed_scenario_and_a_mutant_per_reader_fails(self):
        self.drive_readers()
        module = sb.load_plan_ledger()
        real = module.pr_scenarios
        for reader, caller in self.READERS.items():
            with self.subTest(mutant=reader):
                def every(scenarios, body, caller=caller):
                    if sys._getframe(1).f_code.co_name == caller:
                        return [s for s in scenarios if module.claim_of(s) == "pr"], [], None
                    return real(scenarios, body)
                self.setUp()
                with mock.patch.object(module, "pr_scenarios", every):
                    with self.assertRaises(AssertionError):
                        self.drive_readers()

    def test_s10_gates_lists_the_scenarios_no_other_open_or_merged_pull_request_of_the_plan_claims(self):
        self.body("S1 S2")
        others = [
            {"number": 11, "state": "open", "merged_at": None, "body": "PLAN: acme/app#7\nCLAIMS: S2"},
            {"number": 12, "state": "closed", "merged_at": None, "body": "PLAN: acme/app#7\nCLAIMS: S3"},          # closed unmerged: proves nothing
            {"number": 13, "state": "closed", "merged_at": "2026-01-01T00:00:00Z", "body": "PLAN: acme/app#8\nCLAIMS: S3"},   # another plan
            {"number": 9, "state": "open", "merged_at": None, "body": "PLAN: acme/app#7\nCLAIMS: S3"},                    # this PR itself
        ]
        route = self.route
        self.route = lambda argv, **kw: (subprocess.CompletedProcess(argv, 0, json.dumps({"total_count": len(others), "items": [dict(o, pull_request={"merged_at": o["merged_at"]}) for o in others]}), "") if "search/issues" in " ".join(argv) else route(argv, **kw))
        code, report, err = self.gates()
        self.assertEqual(sorted(report["unclaimed"]), ["S3", "U1"])
        self.assertIn("claimed by no other pull request (open or merged, same plan) yet: S3, U1", self.row(report, "G1")["detail"])
        others[0]["body"] = "PLAN: acme/app#7\nCLAIMS: S3 U1"            # another PR now claims the rest: nothing is unclaimed
        self.assertEqual(self.gates()[1]["unclaimed"], [])

    def test_every_reader_of_a_prs_claimed_scenarios_goes_through_pr_scenarios(self):
        """The family: plan check does not read a claim; G1 (evaluate_gates), prove/verdict (`_scenario_of`, `verdict --all`) and the ci recorder (`ci_record_core`) each call `pr_scenarios`;
        the item commands have no pull request body and read `slice:` instead."""
        text = (BIN / "fleet-switchboard").read_text()
        self.assertEqual(text.count("plan_ledger.pr_scenarios("), 5)   # prove/verdict S, verdict --all, the ci recorder, and the two reads of the union note
        self.assertEqual((BIN / "plan_ledger.py").read_text().count("pr_scenarios("), 3)   # its definition, the G1 call and the claim union


class TestProofCarry(LedgerBase):
    """#1129: a tester's, live check's or reviewer's proof CARRIES to a new head when the difference touches none of the files it names, the new head is a merge of the default
    branch or a tests-and-documentation difference, and CI is green there. Fakes only; the carry decision takes the facts GitHub gave."""

    NEW = LEDGER_NEW_HEAD
    FILES = ["src/widget.py"]

    def setUp(self):
        super().setUp()
        self.fake_comments_clear()

    def fake_comments_clear(self):
        self.comments = []

    def prove_named(self, sid="S2", files=None):
        extra = []
        for name in (self.FILES if files is None else files):
            extra += ["--file", name]
        self.assertEqual(self.prove("coder", sid, *extra)[0], 0)

    def carry(self, files_changed, merge=False, ci=True):
        entries, _ = sb.plan_ledger.read_ledger(self.world.state)
        plan = {"plan_hash": sb.plan_check.plan_hash(LEDGER_PLAN),
                "scenarios_parsed": [{"id": "S1", "evaluator": "ci"}, {"id": "S2", "evaluator": "tester"}, {"id": "S3", "evaluator": "reviewer"}]}
        return sb.carry_proofs(self.world.state, self.PR, plan, LEDGER_HEAD, self.NEW,
                               {"files": files_changed, "merge_of_default": merge, "ci_green": ci}, 1000)

    def carried_lines(self):
        return [e for e in self.ledger() if e["kind"] == "carried"]

    def bytes_of_ledger_rows(self):
        return [l for l in (self.world.state / "plan-ledger.jsonl").read_text().splitlines() if '"kind": "proof"' in l]

    def hold_all(self):
        """Every scenario of the carry plan, as one check a mutant must fail."""
        self.assertEqual(self.carried_lines(), [])
        self.assertEqual([d["verdict"] for d in self.carry(["bin/other.py"], merge=True)], ["carry"])
        self.assertEqual(len(self.carried_lines()), 1)

    def refusals(self):
        """Each refusal, one case at a time: nothing is carried (a fresh state each time is not needed: a refusal writes nothing)."""
        got = self.carry(["src/widget.py"], merge=True)
        self.assertEqual([d["verdict"] for d in got], ["void"])
        self.assertIn("src/widget.py", got[0]["reason"])
        got = self.carry(["bin/other.py"], merge=True, ci=False)
        self.assertEqual([d["verdict"] for d in got], ["refuse"])
        self.assertIn("CI is not green", got[0]["reason"])
        got = self.carry(["bin/other.py"], merge=False)
        self.assertEqual([d["verdict"] for d in got], ["refuse"])
        self.assertIn("code outside a merge", got[0]["reason"])
        self.assertEqual(self.carried_lines(), [])

    def test_S2_a_proof_carries_on_a_merge_of_the_default_branch_and_the_gate_shows_its_original_head(self):
        self.prove_named()
        self.pr["headRefOid"] = self.NEW
        self.assertEqual([d["verdict"] for d in self.carry(["bin/other.py"], merge=True)], ["carry"])
        self.assertEqual(len(self.carried_lines()), 1)
        code, report, err = self.gates()
        s2 = next(s for s in report["scenarios"] if s["id"] == "S2")
        self.assertEqual(s2["carried"][0]["original_head"], LEDGER_HEAD)
        self.assertEqual(s2["carried"][0]["new_head"], self.NEW)
        self.assertEqual(s2["void"], [])
        self.assertEqual(s2["proof"]["result"], "pass")
        self.assertIn("carried: row #", "\n".join(sb.plan_ledger.render_gates(report, self.PR)))

    def test_S3_a_proof_carries_on_a_tests_and_documentation_only_difference(self):
        self.prove_named()
        self.assertEqual([d["verdict"] for d in self.carry(["bin/test-widget", "docs/widget.md"], merge=False)], ["carry"])
        self.assertEqual(len(self.carried_lines()), 1)
        self.assertEqual(self.carried_lines()[0]["facts"]["difference"], "tests and documentation only")

    def test_S4_the_carried_line_names_five_fields_and_the_original_row_is_byte_identical(self):
        self.prove_named()
        before = self.bytes_of_ledger_rows()
        self.carry(["bin/other.py"], merge=True)
        line = self.carried_lines()[0]
        for field in sb.plan_ledger.CARRY_FIELDS:
            self.assertIn(field, line)
        self.assertEqual(len(sb.plan_ledger.CARRY_FIELDS), 5)
        self.assertEqual((line["old_head"], line["new_head"]), (LEDGER_HEAD, self.NEW))
        self.assertEqual(sorted(line["facts"]), ["ci", "difference", "named_files_untouched"])
        self.assertEqual(self.bytes_of_ledger_rows(), before)

    def test_S5_each_refusal_carries_nothing_and_names_its_reason_and_a_touched_file_voids(self):
        self.prove_named()
        self.refusals()
        self.assertEqual(self.carried_lines(), [])
        # a proof that names no file
        self.prove_named("S3", files=[])
        got = self.carry(["bin/other.py"], merge=True)
        self.assertIn("names no file", [d["reason"] for d in got if d["scenario"] == "S3"][0])
        self.assertEqual([d["scenario"] for d in got if d["verdict"] == "carry"], ["S2"])
        self.assertEqual([c["scenario"] for c in self.carried_lines()], ["S2"])

    def test_S6_and_U4_a_ci_proven_id_is_never_carried_and_the_daemon_records_it_as_before(self):
        self.prove_named("S1")
        self.prove_named("U1")
        got = self.carry(["bin/other.py"], merge=True)
        self.assertEqual(got, [d for d in got if d["verdict"] == "refuse"])
        self.assertEqual(self.carried_lines(), [])
        self.pr["headRefOid"] = self.NEW
        self.assertEqual(self.run_as(None, "gates", "ci-record", self.PR)[0], 0)
        recorded = [(e["scenario"], e["head"], e["by"], e["kind"]) for e in self.ledger() if e["kind"] == "verdict"]
        self.assertEqual(sorted(recorded), [("S1", self.NEW, sb.plan_ledger.CI_RECORDER, "verdict"), ("U1", self.NEW, sb.plan_ledger.CI_RECORDER, "verdict")])

    def test_U1_two_of_the_three_conditions_never_carry(self):
        self.prove_named()
        cases = [(["src/widget.py"], True, True), (["bin/other.py"], False, True), (["bin/other.py"], True, False)]
        for files, merge, ci in cases:
            self.assertNotEqual([d["verdict"] for d in self.carry(files, merge=merge, ci=ci)], ["carry"])
        self.assertEqual(self.carried_lines(), [])

    def test_U2_a_proof_naming_no_file_is_never_carried_whatever_the_head(self):
        self.prove_named(files=[])
        for files, merge in ((["bin/other.py"], True), (["docs/a.md"], False), ([], True)):
            self.assertEqual([d["verdict"] for d in self.carry(files, merge=merge)], ["refuse"])
        self.assertEqual(self.carried_lines(), [])

    def mutant(self, **override):
        real = sb.plan_ledger.carry_decision

        def mutated(row, evaluator, files_changed, merge, ci):
            return real(row, evaluator, override.get("files", files_changed), override.get("merge", merge), override.get("ci", ci))
        return mock.patch.object(sb.plan_ledger, "carry_decision", mutated)

    def test_S7_mutant_that_carries_a_touched_named_file_fails(self):
        self.prove_named()
        with self.mutant(files=[]), self.assertRaises(AssertionError):
            self.refusals()

    def test_S7_mutant_that_skips_the_ci_check_fails(self):
        self.prove_named()
        with self.mutant(ci=True), self.assertRaises(AssertionError):
            self.refusals()

    def test_S7_mutant_that_carries_a_code_difference_fails(self):
        self.prove_named()
        with self.mutant(merge=True), self.assertRaises(AssertionError):
            self.refusals()

    def test_S8_the_documentation_states_the_three_conditions_and_the_carried_line(self):
        text = (REPO / "docs" / "switchboard.md").read_text()
        start = text.index("## A proof carries to a new head")
        section = text[start:text.index("\n## ", start + 5)]
        for item in ("touches none of the files", "merge of the default branch", "CI is green", "`carried`"):
            self.assertIn(item, section)


class TestProofNamesFilesByDefault(LedgerBase):
    """#1405: `prove` names the existing files its command and evidence name; `gates` says per scenario proven, carried or void by a named file."""

    OLD, NEW = LEDGER_HEAD, LEDGER_NEW_HEAD

    def prove_with(self, sid, command=None, evidence="ran the suite: 12 passed", *more):
        argv = ["prove", sid, "--pr", self.PR, "--evidence", evidence] + (["--command", command] if command else []) + list(more)
        return self.run_as("coder", *argv)

    def test_S2_prove_names_the_existing_files_of_the_command_and_the_evidence(self):
        code, out, err = self.prove_with("S2", "bin/test-switchboard tools/derive-closure", "read `docs/switchboard.md` and `docs/no-such-file.md`")
        self.assertEqual(code, 0, err)
        row = [e for e in self.ledger() if e["kind"] == "proof"][-1]
        self.assertEqual(row["files"], ["bin/test-switchboard", "docs/switchboard.md", "tools/derive-closure"])
        self.assertIn("S2 names 3 file(s): bin/test-switchboard, docs/switchboard.md, tools/derive-closure", err)
        self.assertNotIn("no-such-file", json.dumps(row["files"]))

    def test_S3_and_U3_prove_with_no_existing_file_still_records_and_says_it_will_not_carry(self):
        code, out, err = self.prove("coder", "S2")
        self.assertEqual(code, 0, err)
        rows = [e for e in self.ledger() if e["kind"] == "proof"]
        self.assertEqual(len(rows), 1)
        self.assertNotIn("files", rows[0])
        self.assertEqual(err.count("names"), 0)   # its output stays as it was (pinned by TestPlanLedger); `gates` says it names no file
        self.assertTrue(out.splitlines()[-1].startswith("recorded #"))   # the last line stays the final line of #1049

    def test_U3_an_explicit_file_is_recorded_as_before_and_nothing_new_is_refused(self):
        code, out, err = self.prove("coder", "S2", "--file", "src/widget.py")
        self.assertEqual(code, 0, err)
        self.assertEqual([e for e in self.ledger() if e["kind"] == "proof"][0]["files"], ["src/widget.py"])
        self.assertNotIn("names no file", out + err)
        self.assertEqual(self.prove("coder", "NOPE")[0], sb.EXIT_PARTIAL)

    def test_a_path_outside_the_tree_or_a_directory_is_never_named(self):
        exists = sb.tree_file_exists()
        for path in ("../etc/passwd", "/etc/passwd", "bin", "bin/"):
            self.assertEqual(sb.plan_ledger.proof_files(path, path, exists), [], path)

    # ---- gates: one line per scenario
    def entries(self):
        def proof(seq, sid, head, files):
            return {"seq": seq, "kind": "proof", "pr": self.PR, "scenario": sid, "plan_hash": "h", "head": head, "result": "pass", **({"files": files} if files else {})}
        old = "1" * 40
        return [proof(1, "A", self.NEW, ["a.py"]), proof(2, "B", old, ["b.py"]), proof(3, "C", old, ["c.py", "d.py"]), proof(4, "D", old, None), proof(5, "E", "2" * 40, ["e.py"]),
                {"seq": 6, "kind": "carried", "pr": self.PR, "proof": 2, "scenario": "B", "plan_hash": "h", "old_head": old, "new_head": self.NEW}]

    def views(self):
        def between(old):
            return None if old == "2" * 40 else ["d.py", "docs/x.md"]
        entries = self.entries()
        return {sid: sb.plan_ledger.head_view(sid, "tester", entries, self.PR, "h", self.NEW, between) for sid in "ABCDE"}

    def check_views(self, got):
        self.assertIn("A: proven at this head", got["A"])
        self.assertIn("B: carried", got["B"])
        self.assertIn("C: void: d.py changed", got["C"])
        self.assertIn("D: void: the proof names no file", got["D"])
        self.assertIn("E: unknown", got["E"])

    def test_S4_gates_says_per_scenario_proven_carried_void_by_a_file_names_no_file_or_unknown(self):
        got = self.views()
        self.check_views(got)
        self.assertEqual(len(got), 5)

    def test_S4_the_real_gates_lines_come_from_the_plan_and_one_compare_per_old_head(self):
        self.prove("coder", "S2", "--file", "src/widget.py")
        ctx = types.SimpleNamespace(facts={"head": self.NEW}, plan=None, unreadable=None)
        self.assertEqual(sb.gates_head_lines(ctx, {}), [])   # no plan: no line, never a guess
        entries = [e for e in self.ledger()]
        plan = {"result": "pass", "plan_hash": entries[0]["plan_hash"], "scenarios_parsed": [{"id": "S2", "evaluator": "tester"}]}
        reads = []

        def get(path):
            reads.append(path)
            if "/compare/" in path:
                return {"status": "ahead", "files": [{"filename": "src/widget.py"}]}
            return {"parents": [], "check_runs": []}
        ctx = types.SimpleNamespace(facts={"head": self.NEW}, plan=plan, unreadable=None, entries=entries, pr=self.PR, repo="acme/app")
        lines = sb.gates_head_lines(ctx, {}, get=get)
        self.assertEqual(lines, ["S2: void: src/widget.py changed since %s" % self.OLD[:8]])

    def test_U2_a_compare_that_cannot_be_read_is_unknown_and_never_carried(self):
        for name, get in (("fails", lambda p: (_ for _ in ()).throw(sb.GitHubUnavailable("down"))),
                          ("300 files", lambda p: {"status": "ahead", "files": [{"filename": "f%d" % n} for n in range(300)]}),
                          ("not a descendant", lambda p: {"status": "diverged", "files": []})):
            with self.subTest(name):
                entries = self.entries()
                ctx = types.SimpleNamespace(facts={"head": self.NEW}, plan={"result": "pass", "plan_hash": "h", "scenarios_parsed": [{"id": "C", "evaluator": "tester"}]},
                                            unreadable=None, entries=entries, pr=self.PR, repo="acme/app")
                self.assertTrue(sb.gates_head_lines(ctx, {}, get=get)[0].startswith("C: unknown"))

    # ---- the carry rule
    def decide(self, named, changed, merge=True):
        return sb.plan_ledger.carry_decision({"files": named}, "tester", changed, merge, True)[0]

    def check_rule(self):
        got = [self.decide(["a.py", "b.py"], ["b.py"]), self.decide(["a.py", "b.py"], ["docs/x.md"], merge=False), self.decide(["a.py", "b.py"], ["z.py"], merge=True)]
        self.assertEqual(got, ["void", "carry", "carry"])
        self.assertEqual(self.decide(["a.py"], ["bin/other.py"], merge=False), "refuse")   # S6: code outside a merge
        self.assertEqual(self.decide([], ["z.py"]), "refuse")                              # a proof naming no file never carries

    def test_S5_S6_and_U4_one_changed_named_file_voids_and_the_rest_carry(self):
        self.check_rule()
        self.assertIn("code outside a merge", sb.plan_ledger.carry_decision({"files": ["a.py"]}, "tester", ["bin/other.py"], False, True)[1])

    def test_a_merge_of_the_integration_branch_carries(self):
        def get(path):
            if path.endswith("/compare/old...new"):
                return {"status": "ahead", "files": [{"filename": "x.py"}]}
            if "/commits/new/check-runs" in path:
                return {"check_runs": [{"status": "completed", "conclusion": "success"}]}
            if "/commits/new" in path:
                return {"parents": [{"sha": "p1"}, {"sha": "p2"}]}
            if path == "repos/acme/app":
                return {"default_branch": "main"}
            if path.endswith("/compare/main...p2"):
                return {"status": "diverged"}
            if path.endswith("/compare/integration...p2"):
                return {"status": "behind"}
            raise AssertionError(path)
        self.assertFalse(sb.carry_head_facts(get, "acme/app", "old", "new")["merge_of_default"])
        self.assertTrue(sb.carry_head_facts(get, "acme/app", "old", "new", "integration")["merge_of_default"])

    # ---- mutants: each applied, asserted applied, caught
    def mutate(self, **override):
        real = sb.plan_ledger.carry_decision
        applied = []

        def mutated(row, evaluator, files_changed, merge, ci):
            applied.append(1)
            row = dict(row, files=override.get("files", row.get("files")))
            return real(row, evaluator, override.get("changed", files_changed), merge, ci)
        return mock.patch.object(sb.plan_ledger, "carry_decision", mutated), applied

    def test_S7_the_three_mutants_each_fail_the_rule_check(self):
        for name, override in (("a changed named file does not void", {"changed": []}), ("an unchanged file voids", {"changed": ["a.py", "b.py", "z.py"]}),
                               ("a proof naming no file carries", {"files": ["z.py"]})):
            with self.subTest(name):
                patch, applied = self.mutate(**override)
                with patch:
                    # the rule check goes through the module attribute, as the mutant is applied there
                    with self.assertRaises(AssertionError):
                        self.mutated_check()
                self.assertTrue(applied, name)

    def mutated_check(self):
        decide = lambda named, changed, merge=True: sb.plan_ledger.carry_decision({"files": named}, "tester", changed, merge, True)[0]
        self.assertEqual(decide(["a.py", "b.py"], ["b.py"]), "void")
        self.assertEqual(decide(["a.py", "b.py"], ["z.py"]), "carry")
        self.assertEqual(decide([], ["z.py"]), "refuse")

    def test_S7_the_head_view_mutant_that_reads_no_change_fails_the_gates_check(self):
        real = sb.plan_ledger.head_view

        def blind(scenario_id, evaluator, entries, pr, plan_hash, head, files_between):
            return real(scenario_id, evaluator, entries, pr, plan_hash, head, lambda old: [])
        with mock.patch.object(sb.plan_ledger, "head_view", blind), self.assertRaises(AssertionError):
            self.check_views(self.views())

    def test_S4_a_failed_proof_is_never_read_as_proven_or_carried(self):
        failed = [{"seq": 1, "kind": "proof", "pr": self.PR, "scenario": "A", "plan_hash": "h", "head": self.NEW, "result": "fail", "files": ["a.py"]},
                  {"seq": 2, "kind": "proof", "pr": self.PR, "scenario": "B", "plan_hash": "h", "head": "1" * 40, "result": "fail", "files": ["b.py"]},
                  {"seq": 3, "kind": "carried", "pr": self.PR, "proof": 2, "scenario": "B", "plan_hash": "h", "old_head": "1" * 40, "new_head": self.NEW}]
        for sid in "AB":
            line = sb.plan_ledger.head_view(sid, "tester", failed, self.PR, "h", self.NEW, lambda old: ["z.py"])
            self.assertIn("says fail", line)
            self.assertNotIn("proven", line)
            self.assertNotIn("carried (", line)
        self.assertIn("A: proven at this head", self.views()["A"])

    def test_S4_the_result_blind_head_view_mutant_is_caught(self):
        real = sb.plan_ledger.head_view

        def blind(scenario_id, evaluator, entries, pr, plan_hash, head, files_between):
            return real(scenario_id, evaluator, [dict(e, result="pass") if e.get("kind") == "proof" else e for e in entries], pr, plan_hash, head, files_between)
        failed = [{"seq": 1, "kind": "proof", "pr": self.PR, "scenario": "A", "plan_hash": "h", "head": self.NEW, "result": "fail", "files": ["a.py"]}]
        with mock.patch.object(sb.plan_ledger, "head_view", blind), self.assertRaises(AssertionError):
            self.assertIn("says fail", sb.plan_ledger.head_view("A", "tester", failed, self.PR, "h", self.NEW, lambda old: []))

    def test_S8_the_documentation_says_a_named_file_is_not_the_full_dependency_set(self):
        text = (REPO / "docs" / "switchboard.md").read_text()
        start = text.index("## A proof names its files by default")
        section = text[start:text.index("\n## ", start + 5)]
        self.assertIn("a named file is not the proof's full dependency set: a proof carries when the files it names are unchanged, not when everything it depends on is", section)
        self.assertIn("working tree the command runs in", section)
        self.assertIn("a symlink is named under its own name", section)
        self.assertIn("a quoted docs file in the evidence makes the proof depend on it", section)

    def test_S8_the_documentation_names_the_three_statements(self):
        text = (REPO / "docs" / "switchboard.md").read_text()
        start = text.index("## A proof names its files by default")
        section = text[start:text.index("\n## ", start + 5)]
        for item in ("`prove` names the existing files it finds", "`gates` shows, per scenario", "The conditions of the carry rule stay"):
            self.assertIn(item, section)
