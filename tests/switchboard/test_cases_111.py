"""Test classes moved out of bin/test-switchboard (text unchanged): cases_111."""
import contextlib
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock
from support.bodies_and_comments import hex_id
from support.core import Base
from support.fake_hubs import LEDGER_HEAD, LEDGER_PLAN
from support.herdr_world import World
from support.loader import captured, sb
from support.orders_and_adapters import FakePruneDocker
from support.paths import REPO
from support.policy_and_doc_tables import STRUCTURAL_RULE, structural_rule_homes, structural_rule_problems
from support.scenario_roles import FAKE_GH
from support.wire_fakes import FAKE_HERDR, FAKE_OPENCODE
from test_cases_02 import TestAgentsVerify
from test_cases_28 import LedgerBase
from test_cases_40 import TestBlockTable


class TestCarriesLine(LedgerBase):
    """#1196: a body line `CARRIES: #N` makes the gates read two plans and reuse the dependency's proofs for the commits identical to its head (by commit, never by name)."""

    PR = "acme/app#9"
    DEP = "acme/app#10"
    DEP_HEAD = "d" * 40
    HEAD = "e" * 40

    def setUp(self):
        super().setUp()
        self.dep = {"title": "Dep", "state": "OPEN", "headRefOid": self.DEP_HEAD, "reviewDecision": "", "author": {"login": "shared"},
                    "body": "PLAN: acme/app#8\ncanon: updated the docs", "labels": [], "reviews": [], "comments": [],
                    "statusCheckRollup": [{"conclusion": "SUCCESS", "status": "COMPLETED"}]}
        self.pr.update(headRefOid=self.HEAD, body="PLAN: acme/app#7\nCARRIES: #10\ncanon: updated the docs")
        self.plan8 = dict(self.plan_issue, number=8)
        self.compare_status = "ahead"

    def route(self, argv, **kwargs):
        if argv[0] == FAKE_GH and argv[1] == "pr" and argv[2] == "view" and argv[3] == "10":
            return subprocess.CompletedProcess(argv, 0, json.dumps(self.dep), "")
        if argv[0] == FAKE_GH and argv[1] == "api" and "/compare/" in argv[2]:
            return subprocess.CompletedProcess(argv, 0, json.dumps({"status": self.compare_status}), "")
        if argv[0] == FAKE_GH and argv[1] == "api" and re.search(r"/issues/8$", argv[2]):
            return subprocess.CompletedProcess(argv, 0, json.dumps(self.plan8), "")
        if argv[0] == FAKE_GH and argv[1] == "api" and re.search(r"/issues/8/comments", argv[2]):
            return subprocess.CompletedProcess(argv, 0, "[]", "")
        if argv[0] == FAKE_GH and argv[1] == "api" and "/compare/" not in argv[2] and "--method" in argv and "/issues/7" not in argv[2] and "/comments" not in argv[2]:
            return subprocess.CompletedProcess(argv, 1, "", "gh: Not Found (HTTP 404)")
        saved = list(argv)
        if "--method" in saved:
            saved = saved[:saved.index("--method")]
        return super().route(saved, **kwargs)

    def plan_hash(self):
        return sb.plan_check.plan_hash(LEDGER_PLAN)

    def record(self, pr, head, who="coder", plan_ref=None):
        """Every scenario of the plan proven and judged for `pr` at `head`."""
        h, now = self.plan_hash(), self.world.clock.now()
        for sid, ev, by in (("S1", "ci", "cibot"), ("S2", "tester", "tst"), ("S3", "reviewer", "rev"), ("U1", "ci", "cibot")):
            sb.plan_ledger.append_entry(self.world.state, {"kind": "proof", "pr": pr, "scenario": sid, "plan_ref": plan_ref, "plan_hash": h, "head": head, "result": "pass", "by": who}, now)
            sb.plan_ledger.append_entry(self.world.state, {"kind": "verdict", "pr": pr, "scenario": sid, "plan_ref": plan_ref, "plan_hash": h, "head": head, "result": "pass", "by": by, "evaluator": ev}, now)

    def g1(self):
        code, report, err = self.gates()
        return code, report, err

    def test_S2_both_plans_proven_at_the_identical_commits_pass_and_both_plans_are_read(self):
        self.record(self.PR, self.HEAD, plan_ref="acme/app#7")
        self.record(self.DEP, self.DEP_HEAD, plan_ref="acme/app#8")
        code, report, err = self.gates()
        self.assertIn(code, (0, 1), err)
        self.assertEqual(self.row(report, "G0a")["status"], "ok")
        self.assertIn("carried plan %s" % self.DEP, self.row(report, "G0a")["detail"])
        g1 = self.row(report, "G1")
        self.assertEqual(g1["status"], "ok", g1)
        self.assertEqual(len([r for r in report["scenarios"] if r.get("carried_from") == self.DEP]), 4, "the dependency's scenarios are read")
        self.assertEqual(len(report["scenarios"]), 8, "two plans: 4 + 4 scenarios, no fresh proof was recorded for the dependency's")
        self.assertEqual(report["carries"]["pr"], self.DEP)
        self.assertEqual(sum(1 for e in self.ledger() if e["pr"] == self.DEP and e["head"] == self.HEAD), 0)

    def test_the_own_commits_still_need_fresh_proofs(self):
        self.record(self.DEP, self.DEP_HEAD, plan_ref="acme/app#8")
        code, report, err = self.gates()
        g1 = self.row(report, "G1")
        self.assertEqual(g1["status"], "missing")
        self.assertEqual(len(g1["missing"]), 4, "the four own scenarios are asked for; none of the dependency's")
        self.assertFalse(any(m.startswith(self.DEP) for m in g1["missing"]))

    def test_S3_a_dependency_proof_for_other_commits_is_not_reused(self):
        self.record(self.PR, self.HEAD, plan_ref="acme/app#7")
        self.record(self.DEP, "c" * 40, plan_ref="acme/app#8")   # proven at a head that is not the commits the dependency holds now
        code, report, err = self.gates()
        self.assertEqual(code, 1, err)
        g1 = self.row(report, "G1")
        self.assertEqual(g1["status"], "missing")
        self.assertEqual(len([m for m in g1["missing"] if m.startswith(self.DEP)]), 4)
        self.assertTrue(all(r["status"] == "missing" for r in report["scenarios"] if r.get("carried_from")))

    def test_S5_a_commit_not_in_the_branch_is_refused_with_the_reason(self):
        self.compare_status = "diverged"
        code, out, err = self.run_as("coder", "gates", self.PR)
        self.assertEqual(code, 2, err)
        self.assertIn("not in this branch", err)

    def test_S5_a_closed_unmerged_dependency_is_refused_with_the_reason(self):
        self.dep["state"] = "CLOSED"
        code, out, err = self.run_as("coder", "gates", self.PR)
        self.assertEqual(code, 2, err)
        self.assertIn("closed unmerged", err)

    def test_S5_a_merged_dependency_needs_no_carries_line_and_the_pull_request_reads_as_ordinary(self):
        self.dep["state"] = "MERGED"
        self.record(self.PR, self.HEAD, plan_ref="acme/app#7")
        code, report, err = self.gates()
        self.assertIsNone(report["carries"])
        self.assertEqual(len(report["scenarios"]), 4)
        self.assertEqual(self.row(report, "G1")["status"], "ok")

    def test_U1_a_pull_request_with_no_carries_line_is_read_as_before(self):
        self.pr["body"] = "PLAN: acme/app#7\ncanon: updated the docs"
        self.record(self.PR, self.HEAD, plan_ref="acme/app#7")
        code, report, err = self.gates()
        self.assertIsNone(report["carries"])
        self.assertEqual(len(report["scenarios"]), 4)
        self.assertEqual(self.row(report, "G1")["status"], "ok")

    # -- the clear (S4): pure reads of the floor fact and the gate row

    def clear_state(self, head, names=True):
        record = {"head": head, "reason": "ok", "by": "owner", "at": 1}
        if names:
            record["names"] = [self.PR, self.DEP]
        (self.world.state / "impact-hold.json").write_text(json.dumps({"clears": {self.PR: record}, "applied": {}}))

    def g6(self, head, floor_fn=None):
        pl = sb.plan_ledger
        floor = {"decision": "hold", "reasons": ["gates"], "cleared": False, "unreadable": None, "rehold": "held again"}
        floor = (floor_fn or sb.floor_for_carries)(floor, self.world.state, self.PR, self.DEP)
        carries = {"pr": self.DEP, "head": self.DEP_HEAD, "plan": None, "refusal": None}
        report = pl.evaluate_gates(None, [], None, {"head": head, "carries": carries, "floor": floor}, self.PR)
        return next(r for r in report["gates"] if r["gate"] == "G6")

    def test_S4_the_clear_records_both_names_and_does_not_carry_to_a_later_head(self):
        self.clear_state(self.HEAD)
        record = json.loads((self.world.state / "impact-hold.json").read_text())["clears"][self.PR]
        self.assertEqual(len(record["names"]), 2)
        self.assertTrue(sb.plan_ledger.clear_names_both(record, self.PR, self.DEP))
        self.assertFalse(sb.plan_ledger.clear_names_both({"names": [self.PR]}, self.PR, self.DEP))
        later = self.g6("f" * 40)
        self.assertEqual(later["status"], "waiting")
        self.assertIn("clear is for another head", " ".join(later["missing"]))

    def test_S4_the_clear_state_machinery_never_carries_a_clear_that_names_two_pull_requests(self):
        self.clear_state(self.HEAD)
        state, problem = sb.read_impact_state(self.world.state)
        state["carried"] = {self.PR: {"head": "f" * 40, "from": self.HEAD}}
        engine = types.SimpleNamespace(config={"impact_hold": {"carry_clear": True}}, state_dir=None)
        self.assertIsInstance(sb.rehold_reason(engine, state, "acme/app", self.PR, "f" * 40), str)

    # -- (#1196 fix round) each guard has a test that fails when the guard is removed

    def carry_engine(self):
        return types.SimpleNamespace(config={"gh": FAKE_GH, "impact_hold": {"enabled": True, "carry_clear": True}}, state_dir=self.world.state, gh_runner=self.route,
                                     _note=lambda *a, **k: None, audit=None, now=lambda: 1)

    def carried_state(self, names):
        self.clear_state(self.HEAD, names=names)
        state, _ = sb.read_impact_state(self.world.state)
        state["carried"] = {self.PR: {"head": "f" * 40, "from": self.HEAD}}
        return state

    def test_G_rehold_reason_carries_a_clear_without_names_but_never_one_that_names_two(self):
        engine = self.carry_engine()
        self.assertIsNone(sb.rehold_reason(engine, self.carried_state(False), "acme/app", self.PR, "f" * 40), "control: an ordinary clear carries")
        self.assertIsInstance(sb.rehold_reason(engine, self.carried_state(True), "acme/app", self.PR, "f" * 40), str)

    def test_G_the_carry_decision_is_never_tried_for_a_clear_that_names_two(self):
        engine = self.carry_engine()
        cc = sb.load_module("clear_carry")
        for names, expect_called in ((False, True), (True, False)):
            self.clear_state(self.HEAD, names=names)
            with mock.patch.object(cc, "decide", return_value={"carried": True}) as decide:
                sb.impact_carry_decision(engine, "acme/app", 9, "f" * 40)
            self.assertEqual(decide.called, expect_called, "names=%s" % names)

    def test_G_a_clear_never_carries_to_a_later_head_directly(self):
        self.clear_state(self.HEAD)
        engine = self.carry_engine()
        self.assertIsNone(sb.impact_carry_decision(engine, "acme/app", 9, "f" * 40))
        state, _ = sb.read_impact_state(self.world.state)
        self.assertNotEqual(state["clears"][self.PR]["head"], "f" * 40)
        self.assertFalse(state.get("carried"))
        row = self.g6("f" * 40)
        self.assertEqual(row["status"], "waiting")
        self.assertIn("clear is for another head", " ".join(row["missing"]))

    def run_clear(self, body):
        engine = self.world.new_engine("daemon")
        engine.config.setdefault("impact_hold", {})["enabled"] = True
        engine.config["gh"] = FAKE_GH
        engine.gh_runner, engine.state_dir = self.route, self.world.state
        self.pr["body"] = body
        sb.impact_clear_core(engine, self.route, "acme/app", 9, "owner", "a false hold: it is a fixture")
        return json.loads((self.world.state / "impact-hold.json").read_text())["clears"][self.PR]

    def test_G_the_clear_of_a_carrying_pull_request_records_both_names_and_an_ordinary_one_none(self):
        record = self.run_clear("PLAN: acme/app#7\nCARRIES: #10\n")
        self.assertEqual(record.get("names"), [self.PR, self.DEP])
        self.assertTrue(sb.plan_ledger.clear_names_both(record, self.PR, self.DEP))
        self.assertNotIn("names", self.run_clear("PLAN: acme/app#7\n"))

    def test_G6_a_clear_that_does_not_name_both_is_not_enough(self):
        self.clear_state(self.HEAD, names=False)
        row = self.g6(self.HEAD, floor_fn=lambda floor, *a: dict(floor, cleared=True, clear_head=self.HEAD, names_both=False, rehold=None))
        self.assertEqual(row["status"], "waiting")
        self.assertIn("does not name both", " ".join(row["missing"]))
        row = self.g6(self.HEAD, floor_fn=lambda floor, *a: dict(floor, cleared=True, clear_head=self.HEAD, names_both=True, rehold=None))
        self.assertNotIn("does not name both", " ".join(row.get("missing") or []))

    def test_G0a_a_missing_or_failing_plan_of_the_dependency_makes_the_carrier_not_ready(self):
        plan = {"result": "pass", "defects": [], "plan_hash": self.plan_hash(), "text": "", "scenarios_parsed": []}
        pl = sb.plan_ledger
        def g0a(dep):
            carries = {"pr": self.DEP, "head": self.DEP_HEAD, "plan": dep, "refusal": None}
            report = pl.evaluate_gates(plan, [], None, {"head": self.HEAD, "carries": carries}, self.PR)
            return next(r for r in report["gates"] if r["gate"] == "G0a"), report
        for dep in (None, dict(plan, result="fail")):
            row, report = g0a(dep)
            self.assertEqual(row["status"], "missing")
            self.assertIn("plan is missing or fails", " ".join(row["missing"]))
            self.assertFalse(report["ready"])
        self.assertEqual(g0a(dict(plan))[0]["status"], "ok")

    def test_the_dependencys_own_clear_is_never_reused_for_the_carrier(self):
        (self.world.state / "impact-hold.json").write_text(json.dumps({"clears": {self.DEP: {"head": self.HEAD, "reason": "ok", "by": "owner", "at": 1, "names": [self.PR, self.DEP]}}, "applied": {}}))
        floor = sb.floor_for_carries({"decision": "hold", "reasons": ["gates"], "cleared": False, "unreadable": None, "rehold": "held again"}, self.world.state, self.PR, self.DEP)
        self.assertIsNone(floor["clear_head"])
        self.assertFalse(floor["names_both"])
        self.assertFalse(floor["cleared"])

    # -- the line itself: one `CARRIES: #N`, outside fenced code, never its own number

    def refused(self, body):
        self.pr["body"] = body
        code, out, err = self.run_as("coder", "gates", self.PR)
        self.assertEqual(code, 2, err)
        return err

    def test_M2_several_or_foreign_or_trailing_carries_lines_are_refused(self):
        for body in ("CARRIES: #10\nCARRIES: #10", "CARRIES: #10, #11", "CARRIES: #10 and #11", "CARRIES: other/repo#10", "CARRIES: #12abc"):
            err = self.refused("PLAN: acme/app#7\n%s\n" % body)
            self.assertRegex(err, "more than one CARRIES line|not exactly", body)

    def test_M2_the_parse(self):
        pl = sb.plan_ledger
        self.assertEqual(pl.carries_parse("CARRIES: #10\n")[0], 10)
        self.assertEqual(pl.carries_parse("x\n  CARRIES:   #10  \n")[0], 10)
        self.assertIsNone(pl.carries_parse("none")[0])
        self.assertIsNone(pl.carries_parse("none")[1])
        for body in ("CARRIES: #5\nCARRIES: #5", "CARRIES: #5, #6", "CARRIES: #5 and #6", "CARRIES: other/repo#5", "CARRIES: #12abc"):
            self.assertEqual(pl.carries_parse(body)[0], None, body)
            self.assertTrue(pl.carries_parse(body)[1], body)

    def test_M3_a_pull_request_that_carries_itself_is_refused(self):
        self.assertIn("cannot carry itself", self.refused("PLAN: acme/app#7\nCARRIES: #9\n"))

    def test_M4_a_carries_line_inside_a_fenced_block_is_ignored(self):
        pl = sb.plan_ledger
        self.assertIsNone(pl.carries_parse("```\nCARRIES: #10\n```\n")[0])
        self.assertIsNone(pl.carries_parse("~~~\nCARRIES: #10, #11\n~~~\n")[1])
        self.assertEqual(pl.carries_parse("```\nCARRIES: #3\n```\nCARRIES: #10\n")[0], 10)
        self.pr["body"] = "PLAN: acme/app#7\n```\nCARRIES: #10\n```\ncanon: updated the docs"
        self.record(self.PR, self.HEAD, plan_ref="acme/app#7")
        code, report, err = self.gates()
        self.assertIsNone(report["carries"])

    def mutate(self, module_name, function, old, new):
        """A wrong build: `function` of the module compiled again with the text `old` replaced by `new` (which must exist). Returns (patch target, mutant)."""
        mod = sb.load_module(module_name)
        src = Path(mod.__file__).read_text()
        assert old in src, "the guard text is not in %s: %r" % (module_name, old)
        ns = dict(mod.__dict__)
        exec(compile(src.replace(old, new, 1), mod.__file__, "exec"), ns)
        if module_name == "impact_hold":   # its functions run in the daemon's globals (bind): the mutant too, and it replaces the daemon's name
            original = ns[function]
            guards = getattr(original, "guard", None)
            if guards:   # a guarded effect: the mutant is the effect itself, guarded by the daemon's own latch like `bind` builds it (the module's copy refuses always)
                inner = types.FunctionType(original.__wrapped__.__code__, vars(sb), original.__name__, original.__wrapped__.__defaults__, original.__wrapped__.__closure__)
                inner.__kwdefaults__ = original.__wrapped__.__kwdefaults__
                return sb, sb.effect_guard(guards[0], vars(sb)[guards[1].__name__])(inner)
            return sb, types.FunctionType(original.__code__, vars(sb), original.__name__, original.__defaults__, original.__closure__)
        return mod, ns[function]

    def fails_with(self, module_name, function, old, new, test, also_sb=False):
        mod, mutant = self.mutate(module_name, function, old, new)
        with mock.patch.object(mod, function, mutant), self.assertRaises((AssertionError, TypeError)):   # a mutant that crashes is caught too
            test()

    def test_S6_a_mutant_per_guard_fails_the_guards_test(self):
        guard = "    if cleared.get(\"names\"):   # (#1196) the clear of a carrying pull request never carries to a later head\n        carried = {}\n"
        self.fails_with("impact_hold", "rehold_reason", guard, "", self.test_G_rehold_reason_carries_a_clear_without_names_but_never_one_that_names_two, True)
        guard = "        if cleared.get(\"names\"):   # (#1196) a clear that names two pull requests is for its own head only\n            return None\n"
        self.fails_with("impact_hold", "impact_carry_decision", guard, "", self.test_G_the_carry_decision_is_never_tried_for_a_clear_that_names_two, True)
        self.fails_with("impact_hold", "impact_clear_core", 'state["clears"][pr]["names"] =', 'state["clears"][pr]["renamed"] =',
                        self.test_G_the_clear_of_a_carrying_pull_request_records_both_names_and_an_ordinary_one_none, True)
        self.fails_with("plan_ledger", "evaluate_gates", 'floor.get("cleared") and not floor.get("names_both"):', "False:",
                        self.test_G6_a_clear_that_does_not_name_both_is_not_enough)
        for cond in ('dep is None', 'dep is not None and dep.get("result") != "pass"'):   # a missing plan not caught / a failing plan not caught
            self.fails_with("plan_ledger", "evaluate_gates", 'elif dep is None or dep.get("result") != "pass":', "elif %s:" % cond,
                            self.test_G0a_a_missing_or_failing_plan_of_the_dependency_makes_the_carrier_not_ready)
        self.fails_with("plan_ledger", "evaluate_gates", 'floor.get("clear_head") != head and not floor.get("cleared")', "False",
                        self.test_G_a_clear_never_carries_to_a_later_head_directly)

    def test_S6_a_mutant_per_line_rule_fails_the_rules_test(self):
        pl = sb.plan_ledger
        real = pl.carries_parse
        def first_only(body):
            found = re.search(r"(?m)^\s*CARRIES:\s*#(\d+)", body or "")
            return (int(found.group(1)), None) if found else (None, None)
        with mock.patch.object(pl, "carries_parse", first_only), self.assertRaises(AssertionError):
            self.test_M2_the_parse()
        unfenced = lambda body: real("\n".join(l for l in (body or "").splitlines() if not l.startswith(("```", "~~~"))))
        with mock.patch.object(pl, "carries_parse", unfenced), self.assertRaises(AssertionError):
            self.test_M4_a_carries_line_inside_a_fenced_block_is_ignored()
        # self-carry: remove the guard of the switchboard and the test fails
        real_ctx = sb.carries_context
        def no_self_guard(engine, config, repo, number, *a):
            return real_ctx(engine, config, repo, number + 1000, *a)
        with mock.patch.object(sb, "carries_context", no_self_guard), self.assertRaises(AssertionError):
            self.test_M3_a_pull_request_that_carries_itself_is_refused()

    # -- S6: the mutants. Each is a wrong build; the clause's checks must fail it and pass the real code.

    def checks(self):
        """The three behaviours every mutant must break. Raises AssertionError when one fails."""
        pl = sb.plan_ledger
        plan = {"result": "pass", "defects": [], "plan_hash": self.plan_hash(), "text": "", "scenarios_parsed": [{"id": "S1", "evaluator": "ci", "proof": "test"}]}
        dep_plan = dict(plan, plan_hash="sha256:" + "1" * 64)
        now = self.world.clock.now()
        entries = []
        for pr, head, h in ((self.PR, self.HEAD, plan["plan_hash"]), (self.DEP, "c" * 40, dep_plan["plan_hash"])):   # the dependency is proven at OTHER commits
            entries.append({"seq": len(entries) + 1, "kind": "proof", "pr": pr, "scenario": "S1", "plan_hash": h, "head": head, "result": "pass", "by": "coder"})
            entries.append({"seq": len(entries) + 1, "kind": "verdict", "pr": pr, "scenario": "S1", "plan_hash": h, "head": head, "result": "pass", "by": "cibot", "evaluator": "ci"})
        carries = {"pr": self.DEP, "head": self.DEP_HEAD, "plan": dep_plan, "refusal": None}
        g1 = lambda c: next(r for r in pl.evaluate_gates(plan, entries, None, {"head": self.HEAD, "carries": c}, self.PR)["gates"] if r["gate"] == "G1")
        assert g1(carries)["status"] == "missing", "a proof for different commits was reused"
        assert any(m.startswith(self.DEP) for m in g1(carries)["missing"]), "the dependency's scenario is not listed as missing"
        own_only = [e for e in entries if e["pr"] == self.PR] + [dict(e, pr=self.DEP, head=self.DEP_HEAD, seq=e["seq"] + 10, plan_hash=dep_plan["plan_hash"]) for e in entries if e["pr"] == self.PR]
        ok = pl.evaluate_gates(plan, own_only, None, {"head": self.HEAD, "carries": carries}, self.PR)
        assert next(r for r in ok["gates"] if r["gate"] == "G1")["status"] == "ok", "identical commits must pass"
        assert len(ok["scenarios"]) == 2, "the second plan was ignored"
        self.clear_state(self.HEAD)
        later = self.g6("f" * 40)
        assert later["status"] == "waiting" and "clear is for another head" in " ".join(later["missing"]), "a clear carried to a later head"

    def test_S6_the_real_code_passes_the_checks(self):
        self.checks()

    def test_S6_a_mutant_that_reuses_proofs_for_different_commits_fails(self):
        real = sb.load_module("plan_ledger").carried_rows

        def mutant(carries, entries, facts):
            newest = [e["head"] for e in entries if e.get("pr") == carries["pr"] and e.get("kind") == "proof"]
            return real(dict(carries, head=newest[-1] if newest else carries["head"]), entries, facts)
        with mock.patch.object(sb.load_module("plan_ledger"), "carried_rows", mutant), self.assertRaises(AssertionError):
            self.checks()

    def test_S6_a_mutant_that_ignores_the_second_plan_fails(self):
        with mock.patch.object(sb.load_module("plan_ledger"), "carried_rows", lambda carries, entries, facts: ([], None)), self.assertRaises(AssertionError):
            self.checks()

    def test_S6_a_mutant_that_lets_a_clear_carry_to_a_later_head_fails(self):
        mutant = lambda floor, state, pr, dep_pr: dict(floor, cleared=True, clear_head=None, names_both=True, rehold=None)
        with mock.patch.object(sb, "floor_for_carries", mutant), self.assertRaises(AssertionError):
            self.checks()


class TestAgentBlockCounts(TestBlockTable):
    """#901: an impact rating counts by score only when it carries the verdict block the agent returned. Every shape is driven through the real `review record`, then scored by the real `judge`."""

    SCORED = "impact-severity: Marginal\nimpact-probability: Remote\nimpact-reason: why\n"
    # shape -> (record command arguments builder, recorded, counts by score)
    SHAPES = {
        "block present": ("block", True, True),
        "block for another head": ("other-head", False, False),
        "malformed block": ("malformed", False, False),
        "flags only": ("flags", True, False),
        "block disagreeing with the flags": ("disagree", True, False),
        "block with no score lines": ("no-score", True, False),
        "old record (no block keys)": ("old", True, False),
    }

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(sb, "gates_caller_kind", return_value=("agent", "rev", "reviewer"))   # the recorded role of the session that records: the independent reviewer
        patcher.start()
        self.addCleanup(patcher.stop)

    def make(self, shape):
        base = ("review", "record", self.PR, "--reviewer", "impact")
        if shape == "block":
            return self.record(extra=self.SCORED)
        if shape == "other-head":
            path = self.world.state / "other.txt"
            path.write_text("verdict: approve\nhead: %s\nimpact-action: none\n%sfiles-read:\n- docs/a.md | 5 | 5\nfindings:\n" % ("b" * 40, self.SCORED))
            return self.run_as("coder", *base, "--block", str(path))
        if shape == "malformed":
            path = self.world.state / "bad.txt"
            path.write_text("nothing like a verdict block\n")
            return self.run_as("coder", *base, "--block", str(path))
        if shape == "flags":
            return self.run_as("coder", *base, "--verdict", "approve", "--impact-action", "none", "--impact-severity", "Marginal", "--impact-probability", "Remote")
        if shape == "disagree":
            return self.record("--impact-severity", "Critical", "--impact-probability", "Remote", extra=self.SCORED)
        if shape == "no-score":
            return self.record()
        if shape == "old":
            code = self.run_as("coder", *base, "--verdict", "approve", "--impact-action", "none", "--impact-severity", "Marginal", "--impact-probability", "Remote")
            return code

    def score(self, last=1):
        mod = sb.load_module("delegated_clear")
        entries = [e for e in self.ledger() if e["kind"] == "review_record"][-last:]
        return mod.judge(mod.score_block(), sb.impact_floor.load_matrix()["cells"], entries, {"pr": self.PR, "head": LEDGER_HEAD}, "Serious")

    def test_every_shape_records_as_the_table_says_and_counts_only_with_the_agents_block(self):
        for name, (shape, recorded, counts) in self.SHAPES.items():
            with self.subTest(shape=name):
                before = len([e for e in self.ledger() if e["kind"] == "review_record"])
                code, out, err = self.make(shape)
                self.assertEqual(code == 0, recorded, err)
                entries = [e for e in self.ledger() if e["kind"] == "review_record"]
                self.assertEqual(len(entries), before + (1 if recorded else 0))
                if not recorded:
                    continue
                if shape == "old":   # strip the block keys as an old record has none
                    entry = dict(entries[-1])
                    for key in [k for k in entry if k.startswith("block_")]:
                        del entry[key]
                    scored = sb.load_module("delegated_clear").judge(sb.load_module("delegated_clear").score_block(), sb.impact_floor.load_matrix()["cells"], [dict(entry, by_role="reviewer")], {"pr": self.PR, "head": LEDGER_HEAD}, "Serious")
                else:
                    scored = self.score()
                if counts:
                    self.assertEqual(scored["reasons"], [])
                    self.assertEqual(scored["level"], sb.impact_floor.load_matrix()["cells"]["Marginal"]["Remote"]["level"])
                else:
                    self.assertIsNone(scored["level"])
                    self.assertEqual(scored["reasons"], [sb.load_module("delegated_clear").NO_AGENT_BLOCK])

    # ---- #1126: the floor prints the exact mismatch; a rating is recorded from the verbatim block
    def block_file(self, sev="Marginal", prob="Remote", action="none", klass=""):
        path = self.world.state / "verbatim.txt"
        path.write_text("verdict: approve\nhead: %s\nimpact-action: %s\n%simpact-severity: %s\nimpact-probability: %s\nimpact-reason: why\nfiles-read:\n- docs/a.md | 5 | 5\nfindings:\n" % (
            LEDGER_HEAD, action, ("impact-class: %s\n" % klass) if klass else "", sev, prob))
        return str(path)

    def record_file(self, **kw):
        return self.run_as("coder", "review", "record", self.PR, "--reviewer", "impact", "--block-file", self.block_file(**kw))

    def floor_out(self):
        code, out, err = self.run_as("coder", "impact", "floor", self.PR)
        self.assertEqual(code, 0, err)
        return [l.strip() for l in out.splitlines() if "rating considered:" in l], out

    def test_the_block_file_records_the_blocks_four_values(self):
        code, out, err = self.record_file(sev="Critical", prob="Remote", action="hold", klass="data")
        self.assertEqual(code, 0, err)
        entry = self.records()[-1]
        self.assertEqual([entry[k] for k in ("impact_severity", "impact_probability", "impact_action", "impact_class")], ["Critical", "Remote", "hold", "data"])
        self.assertEqual(entry["record_form"], "block-file")
        lines, out = self.floor_out()
        self.assertEqual(len(lines), 1, out)
        self.assertIn("agrees", lines[0])
        self.assertNotIn("retyped-field", out)

    def refusals(self):
        good = self.block_file()
        bad = self.world.state / "bad1126.txt"
        bad.write_text("nothing like a verdict block\n")
        base = ("review", "record", self.PR, "--reviewer", "impact")
        return [("restated flag", base + ("--block-file", good, "--impact-severity", "Marginal")),
                ("unparseable", base + ("--block-file", str(bad))),
                ("file and flags", base + ("--block-file", good, "--verdict", "approve", "--impact-action", "none")),
                ("file and block", base + ("--block-file", good, "--block", good))]

    def check_refusals(self):
        for name, argv in self.refusals():
            before = self.ledger()
            code, out, err = self.run_as("coder", *argv)
            self.assertNotEqual(code, 0, name)
            self.assertEqual(self.ledger(), before, name)

    def test_each_refusal_records_nothing(self):
        self.check_refusals()

    def two_block_refusal(self):
        one = Path(self.block_file())
        two = self.world.state / "two1126.txt"
        two.write_text(one.read_text() + one.read_text().replace("Marginal", "Critical"))
        before = self.ledger()
        code, out, err = self.run_as("coder", "review", "record", self.PR, "--reviewer", "impact", "--block-file", str(two))
        self.assertNotEqual(code, 0)
        self.assertIn("the file holds 2 blocks: a block file is ONE block, the rater's own", out + err)
        self.assertEqual(self.ledger(), before)   # no row, no audit line

    def test_a_block_file_with_two_blocks_is_refused_and_one_block_records(self):
        self.two_block_refusal()
        code, out, err = self.record_file()
        self.assertEqual(code, 0, err)

    def test_the_mutant_that_accepts_a_two_block_file_fails(self):
        real = sb.parse_review_block
        def mutant(text):
            fields, why = real(text)
            if fields is not None:
                fields = dict(fields, block_count=0)
            return fields, why
        with mock.patch.object(sb, "parse_review_block", mutant):
            with self.assertRaises(AssertionError):
                self.two_block_refusal()

    ROW = dict(kind="review_record", reviewer="impact", pr="acme/app#7", head="a" * 40, impact_severity="Marginal", impact_probability="Remote", impact_action="none",
               block_sha256="f" * 64, block_impact_severity="Marginal", block_impact_probability="Remote", block_impact_action="none")

    def lines_for(self, row, head="a" * 40, func=None):
        with mock.patch.object(sb.plan_ledger, "read_ledger", return_value=([row], None)):
            return (func or sb.rating_mismatch_lines)("/nowhere", "acme/app#7", head)

    def check_mismatches(self, func=None):
        self.assertIn("agrees", self.lines_for(dict(self.ROW), func=func)[0])
        for field, change, head in (("severity", {"impact_severity": "Critical"}, "a" * 40), ("probability", {"impact_probability": "Frequent"}, "a" * 40),
                                    ("action", {"impact_action": "hold"}, "a" * 40), ("head", {}, "b" * 40)):
            (line,) = self.lines_for(dict(self.ROW, **change), head, func)   # no subTest: a mutant's failure must raise
            self.assertIn("differs first at %s" % field, line)
            self.assertNotIn("agrees", line)
            if field == "head":
                self.assertIn("is not the current head", line)
            else:
                self.assertIn("block Marginal", line)
        (line,) = self.lines_for({k: v for k, v in self.ROW.items() if not k.startswith("block_")}, func=func)
        self.assertIn(sb.RETYPED_FORM_TEXT, line)
        self.assertIn("no block to compare", line)
        self.assertNotIn("agrees", line)
        (line,) = self.lines_for(dict(self.ROW, impact_action="hold", block_impact_action=None), func=func)
        self.assertIn("differs first at action", line)
        self.assertNotIn("agrees", line)
        self.assertIn("agrees", self.lines_for(dict(self.ROW, block_impact_action=None), func=func)[0])
        self.assertNotIn(sb.RETYPED_FORM_TEXT, self.lines_for(dict(self.ROW), func=func)[0])

    def test_the_floor_names_the_first_differing_field_and_the_old_form(self):
        self.check_mismatches()

    def test_the_old_form_is_said_in_the_floor_output_and_a_block_file_record_is_not(self):
        self.assertEqual(self.run_as("coder", "review", "record", self.PR, "--reviewer", "impact", "--verdict", "approve", "--impact-action", "none",
                                     "--impact-severity", "Marginal", "--impact-probability", "Remote")[0], 0)
        lines, out = self.floor_out()
        self.assertEqual(out.count("retyped-field form"), 1, out)
        self.assertEqual(self.record_file()[0], 0)
        lines, out = self.floor_out()
        self.assertEqual(len(lines), 2)
        self.assertEqual(out.count("retyped-field form"), 1, out)

    def test_the_definition_the_skill_and_the_docs_name_the_block_file_form_and_the_mismatch_line(self):
        for path in ("agents/reviewers/reviewer-impact.md", "skills/fleet-review/SKILL.md"):
            self.assertIn("--block-file", (REPO / path).read_text(), path)
        docs = (REPO / "docs" / "switchboard.md").read_text()
        self.assertEqual(docs.count("rating considered: impact 1a2b3c4d: recorded Critical/Remote/hold; block Marginal/Remote/none; differs first at severity"), 1)

    def test_mutants_are_caught(self):
        real = sb.rating_mismatch_lines
        agrees_always = lambda *a: [l.split("; differs")[0] + "; agrees" if "differs" in l else l for l in real(*a)]
        ignores_head = lambda state, pr, head: real(state, pr, None)
        no_block_agrees = lambda *a: [l.replace("no block to compare", "agrees") for l in real(*a)]
        missing_action_agrees = lambda *a: [l.replace("differs first at action", "agrees").split(" (recorded hold, block none)")[0] if "block none/" not in l and "hold, block none)" in l else l for l in real(*a)]
        for name, mutant in (("agrees with a differing field", agrees_always), ("ignores the head", ignores_head),
                             ("no block agrees", no_block_agrees), ("missing block action agrees with hold", missing_action_agrees)):
            with self.subTest(mutant=name):
                with self.assertRaises(AssertionError):
                    self.check_mismatches(mutant)
        original = sb.rating_inputs
        def drops_flags(argv):
            got = original(argv)
            return {"block_file": got["block_file"]} if "block_file" in got else got
        with mock.patch.object(sb, "rating_inputs", drops_flags):
            with self.assertRaises(AssertionError):
                self.check_refusals()

    def verdict_lines(self, out):
        return [l for l in out.splitlines() if "rating considered:" not in l]

    def test_u1_agreeing_ratings_keep_the_floor_verdict(self):
        # the verdict part of the output is the same for a block-file record and for the same rating recorded with --block (the older, unchanged path)
        self.assertEqual(self.record_file()[0], 0)
        code, out1, err = self.run_as("coder", "impact", "floor", self.PR)
        self.assertEqual(code, 0, err)
        self.assertIn("agrees", "".join(l for l in out1.splitlines() if "rating considered:" in l))
        self.assertEqual(self.verdict_lines(out1), self.verdict_lines(self.run_as("coder", "impact", "floor", self.PR)[1]))
        self.assertEqual([l for l in self.verdict_lines(out1) if "differs first" in l], [])

    def test_u2_the_old_form_still_records(self):
        before = len(self.records())
        code, out, err = self.run_as("coder", "review", "record", self.PR, "--reviewer", "impact", "--verdict", "approve", "--impact-action", "none",
                                     "--impact-severity", "Marginal", "--impact-probability", "Remote")
        self.assertEqual(code, 0, err)
        entry = self.records()[-1]
        self.assertEqual(len(self.records()), before + 1)
        self.assertEqual([entry[k] for k in ("impact_severity", "impact_probability", "impact_action")], ["Marginal", "Remote", "none"])
        self.assertEqual(entry["block_sha256"], "none")

    def test_u3_a_refusal_writes_no_row_and_no_audit_line(self):
        before = self.ledger()
        for name, argv in self.refusals():
            code, out, err = self.run_as("coder", *argv)
            self.assertNotEqual(code, 0, name)
        self.assertEqual(self.ledger(), before)

    def test_the_shapes_table_covers_the_record_shapes_of_the_code(self):
        self.assertEqual(sorted(shape for shape, _, _ in self.SHAPES.values()), sorted(["block", "other-head", "malformed", "flags", "disagree", "no-score", "old"]))
        self.assertEqual(len(self.SHAPES), 7)

    def test_the_record_keeps_the_blocks_hash_and_size_and_marks_a_flags_only_record(self):
        path = self.world.state / "block.txt"
        self.assertEqual(self.record(extra=self.SCORED)[0], 0)
        entry = self.records()[-1]
        raw = path.read_bytes()
        self.assertEqual((entry["block_sha256"], entry["block_size"]), (hashlib.sha256(raw).hexdigest(), len(raw)))
        self.assertEqual((entry["block_impact_severity"], entry["block_impact_probability"]), ("Marginal", "Remote"))
        self.run_as("coder", "review", "record", self.PR, "--reviewer", "impact", "--verdict", "approve")
        self.assertEqual(self.records()[-1]["block_sha256"], "none")
        self.assertNotIn("block_size", self.records()[-1])
        self.run_as("coder", "review", "record", self.PR, "--reviewer", "code", "--verdict", "approve")
        self.assertNotIn("block_sha256", self.records()[-1])

    def test_a_malformed_hash_counts_for_nothing(self):
        mod = sb.load_module("delegated_clear")
        good = dict(kind="review_record", pr=self.PR, head=LEDGER_HEAD, reviewer="impact", by_role="reviewer", impact_severity="Marginal", impact_probability="Remote",
                    block_impact_severity="Marginal", block_impact_probability="Remote")
        self.assertTrue(mod.counts_by_block(dict(good, block_sha256="a" * 64)))
        for bad in ("", "a" * 63, 12345, None, "A" * 64, "none"):
            self.assertFalse(mod.counts_by_block(dict(good, block_sha256=bad)), bad)

    def test_floor_gates_and_the_clear_name_the_missing_block_in_the_same_words(self):
        line = sb.load_module("delegated_clear").NO_AGENT_BLOCK
        self.make("flags")
        code, out, err = self.run_as("coder", "impact", "floor", self.PR)
        self.assertEqual(out.count(line), 1, out)
        code, out, err = self.run_as("coder", "gates", self.PR)
        self.assertEqual(out.count(line), 1, out)
        self.assertIn(line, self.score()["reasons"])
        self.make("block")   # the newest record carries the agent's block: the line is gone
        code, out, err = self.run_as("coder", "impact", "floor", self.PR)
        self.assertNotIn("no agent block", out)
        code, out, err = self.run_as("coder", "gates", self.PR)
        self.assertNotIn("no agent block", out)

    VERDICT_BLOCKS = {"approve": "", "comment": "", "request-changes": "- R-CODE-1 | block | bin/x:1 | why | fix\n", "incomplete": ""}

    def test_only_an_incomplete_verdict_fails_to_count_and_says_so_in_its_own_line(self):
        mod = sb.load_module("delegated_clear")
        for verdict, finding in self.VERDICT_BLOCKS.items():
            with self.subTest(verdict=verdict):
                path = self.world.state / "v.txt"
                path.write_text("verdict: %s\nhead: %s\nimpact-action: none\n%sfiles-read:\n- docs/a.md | 5 | 5\nfindings:\n%s" % (verdict, LEDGER_HEAD, self.SCORED, finding))
                code, out, err = self.run_as("coder", "review", "record", self.PR, "--reviewer", "impact", "--block", str(path))
                self.assertEqual(code, 0, err)
                scored = self.score()
                if verdict == "incomplete":
                    self.assertIsNone(scored["level"])
                    self.assertEqual(scored["reasons"], [mod.INCOMPLETE_VERDICT])
                    self.assertNotEqual(mod.INCOMPLETE_VERDICT, mod.NO_AGENT_BLOCK)
                else:
                    self.assertEqual(scored["reasons"], [])
                    self.assertEqual(scored["level"], sb.impact_floor.load_matrix()["cells"]["Marginal"]["Remote"]["level"])
        self.assertEqual(sorted(self.VERDICT_BLOCKS), sorted(sb.plan_ledger.REVIEW_VERDICTS))   # derived: a new verdict word must be added here

    def test_floor_and_gates_say_the_incomplete_line_not_the_missing_block_line(self):
        mod = sb.load_module("delegated_clear")
        path = self.world.state / "v.txt"
        path.write_text("verdict: incomplete\nhead: %s\nimpact-action: none\n%sfindings:\n" % (LEDGER_HEAD, self.SCORED))
        self.assertEqual(self.run_as("coder", "review", "record", self.PR, "--reviewer", "impact", "--block", str(path))[0], 0)
        for argv in (("impact", "floor", self.PR), ("gates", self.PR)):
            out = self.run_as("coder", *argv)[1]
            self.assertEqual(out.count(mod.INCOMPLETE_VERDICT), 1, argv)
            self.assertEqual(out.count(mod.NO_AGENT_BLOCK), 0, argv)

    def test_the_definition_says_read_every_hunk_return_incomplete_and_where_the_matrix_words_come_from(self):
        text = (REPO / "agents" / "reviewers" / "reviewer-impact.md").read_text()
        for phrase in ("every line of the diff", "verdict: incomplete", "never prose", "impact matrix --for-rater"):
            self.assertIn(phrase, text.replace("EVERY", "every"))

    def state_files(self):
        return {str(p.relative_to(self.world.state)): p.read_bytes() for p in sorted(self.world.state.rglob("*")) if p.is_file()}

    def test_impact_matrix_prints_the_files_words_cell_by_cell_and_writes_nothing(self):
        before = self.state_files()
        code, out, err = self.run_as("coder", "impact", "matrix", "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.state_files(), before)
        printed = json.loads(out)
        file = sb.load_impact_floor().load_matrix(REPO / "docs" / "review-laws" / "impact-matrix.json")
        for severity, row in file["cells"].items():
            for probability, cell in row.items():
                self.assertEqual(printed["cells"][severity][probability], cell, (severity, probability))
        self.assertEqual(sum(len(r) for r in printed["cells"].values()), sum(len(r) for r in file["cells"].values()))
        rules = file["owner_hold"]["delegated_clear"]["score"]["floor"]["rules"]
        self.assertEqual(printed["floor_rules"], rules)
        self.assertEqual((printed["severities"], printed["probabilities"]), (file["severities"], file["probabilities"]))
        text = self.run_as("coder", "impact", "matrix")[1]
        for severity, row in file["cells"].items():
            for probability, cell in row.items():
                self.assertIn("cell %s / %s: level %s, action %s" % (severity, probability, cell["level"], cell["action"]), text)
        for rule_id, cls in rules.items():
            self.assertIn("floor rule %s: class %s" % (rule_id, cls), text)

    def test_impact_matrix_for_rater_prints_the_floor_reports_rule_ids_and_paths(self):
        paths = ["shims/gh", "docs/a.md"]
        self.pr = dict(self.pr, changedFiles=len(paths), files=[{"path": p, "additions": 1, "deletions": 0} for p in paths])
        before = self.state_files()
        code, out, err = self.run_as("coder", "impact", "matrix", "--for-rater", self.PR, "--json")
        self.assertEqual(code, 0, err)
        printed = json.loads(out)["for_rater"]
        report = json.loads(self.run_as("coder", "impact", "floor", self.PR, "--json")[1])
        rules = sb.load_impact_floor().load_matrix(REPO / "docs" / "review-laws" / "impact-matrix.json")["owner_hold"]["delegated_clear"]["score"]["floor"]["rules"]
        expected = {rule_id: sorted(report["top_tier_hits"][cls]) for rule_id, cls in rules.items() if report["top_tier_hits"].get(cls)}
        self.assertTrue(expected, "the fixture changes a floor path")
        self.assertEqual(printed["floor_hits"], expected)
        self.assertEqual(self.state_files(), before)
        text = self.run_as("coder", "impact", "matrix", "--for-rater", self.PR)[1]
        for rule_id, paths in expected.items():
            self.assertIn("floor hit %s: %s" % (rule_id, ", ".join(paths)), text)

    def test_an_incomplete_record_beside_a_complete_block_does_not_stop_the_complete_one_counting(self):
        mod = sb.load_module("delegated_clear")
        for verdict in ("incomplete", "approve"):
            path = self.world.state / "v.txt"
            path.write_text("verdict: %s\nhead: %s\nimpact-action: none\n%sfiles-read:\n- docs/a.md | 5 | 5\nfindings:\n" % (verdict, LEDGER_HEAD, self.SCORED))
            self.assertEqual(self.run_as("coder", "review", "record", self.PR, "--reviewer", "impact", "--block", str(path))[0], 0)
        scored = self.score(last=2)
        self.assertEqual(scored["reasons"], [])
        self.assertEqual(scored["level"], sb.impact_floor.load_matrix()["cells"]["Marginal"]["Remote"]["level"])

    def test_for_rater_with_no_floor_hit_says_none_and_an_unreadable_matrix_is_refused_in_a_line(self):
        out = self.run_as("coder", "impact", "matrix", "--for-rater", self.PR)[1]
        self.assertIn("floor hit: none", out)
        with mock.patch.object(sb.impact_floor, "load_matrix", side_effect=sb.impact_floor.MatrixError("unreadable")):
            code, out, err = self.run_as("coder", "impact", "matrix")
        self.assertEqual(code, 2)
        self.assertIn("impact matrix:", err)

    def test_a_file_name_with_control_characters_is_printed_safely_and_capped(self):
        self.assertEqual(sb._printable_path("shims/gh\x1b[2J\x07"), "shims/gh?[2J?")
        self.assertEqual(len(sb._printable_path("a" * 1000)), sb.IMPACT_MATRIX_PATH_LEN)
        paths = ["shims/gh"] + ["docs/%d.md" % n for n in range(3)]
        self.pr = dict(self.pr, changedFiles=len(paths), files=[{"path": p, "additions": 1, "deletions": 0} for p in paths])
        hits = json.loads(self.run_as("coder", "impact", "matrix", "--for-rater", self.PR, "--json")[1])["for_rater"]["floor_hits"]
        self.assertTrue(all(len(v) <= sb.IMPACT_MATRIX_PATHS_MAX and all(p.isprintable() for p in v) for v in hits.values()))

    def test_a_failure_to_make_the_rating_note_says_so(self):
        with mock.patch.object(sb, "load_module", side_effect=RuntimeError("x")):
            self.assertIn("no rating note", sb.rating_block_note([{"kind": "review_record"}], self.PR, LEDGER_HEAD))

    def test_an_uncounted_rating_that_is_higher_than_the_counted_one_refuses_and_a_lower_one_is_ignored(self):
        mod = sb.load_module("delegated_clear")
        cells = sb.impact_floor.load_matrix()["cells"]
        low = ("Negligible", "Improbable")
        high = ("Critical", "Frequent")
        base = dict(kind="review_record", pr=self.PR, head=LEDGER_HEAD, reviewer="impact", by_role="reviewer", verdict="approve")
        counted = dict(base, impact_severity=low[0], impact_probability=low[1], block_sha256="a" * 64, block_impact_severity=low[0], block_impact_probability=low[1])
        flags_high = dict(base, impact_severity=high[0], impact_probability=high[1], block_sha256="none")
        flags_low = dict(base, impact_severity=low[0], impact_probability=low[1], block_sha256="none")
        incomplete_high = dict(base, impact_severity=high[0], impact_probability=high[1], block_sha256="b" * 64, block_impact_severity=high[0], block_impact_probability=high[1], verdict="incomplete")
        report = {"pr": self.PR, "head": LEDGER_HEAD}
        judge = lambda entries: mod.judge(mod.score_block(), cells, entries, report, "Serious")
        # a record whose BLOCK says high but whose typed flags say low (a flag wins over the block's line, so it does not count): the block's own higher score is what refuses
        block_high_typed_low = dict(base, impact_severity=low[0], impact_probability=low[1], block_sha256="c" * 64, block_impact_severity=high[0], block_impact_probability=high[1])
        shapes = {"flags only, higher": flags_high, "incomplete, higher": incomplete_high, "block high, typed low": block_high_typed_low}
        self.assertEqual(sorted(shapes), sorted(["flags only, higher", "incomplete, higher", "block high, typed low"]))
        self.assertEqual(judge([counted])["reasons"], [])
        for label, others in ((l, [e]) for l, e in shapes.items()):
            for order in (lambda e: [counted] + e, lambda e: e + [counted]):
                with self.subTest(label=label):
                    self.assertEqual(judge(order(others))["reasons"], [mod.HIGHER_UNCOUNTED])
        self.assertEqual(judge([counted, flags_low])["reasons"], [])   # a lower or equal uncounted rating is ignored
        self.assertEqual(judge([counted, dict(flags_high, impact_probability=None)])["reasons"], [])   # a record with no readable score is ignored

    def test_the_rater_honesty_sentence_is_in_the_definition_and_in_the_docs(self):
        sentence = "Never adjust a rating to fit the floor: a rating below the floor is reported as it is and goes to the owner."
        for path in ("agents/reviewers/reviewer-impact.md", "docs/switchboard.md"):
            self.assertEqual((REPO / path).read_text().count(sentence), 1, path)

    def test_the_limit_is_said_in_the_docs_and_the_definition(self):
        for path in ("docs/switchboard.md", "agents/reviewers/reviewer-impact.md"):
            text = (REPO / path).read_text()
            self.assertIn("not that the agent produced it", text, path)
            self.assertIn("mistake-guard", text)

    def test_only_the_scorer_reads_the_score_fields(self):
        for name in ("impact_hold.py", "impact_floor.py", "plan_ledger.py"):   # the readers of a rating outside the scorer (the record's own warning is a writer)
            text = (REPO / "bin" / name).read_text().replace("block_impact", "")
            self.assertEqual(len(re.findall(r'get\("impact_(?:severity|probability)"\)', text)), 0, name)


class FakeDocker:
    """A scripted docker: objects with labels, a record of every argv, and the removals. Filters are NOT applied (the reaper must not rely on them): every
    object is listed, and `inspect` tells the labels. Rows are (name, running, expires, owner); an empty expires means no label."""

    def __init__(self, containers=(), networks=(), volumes=(), running_mounts=()):
        self.containers, self.networks, self.volumes, self.running_mounts = list(containers), list(networks), list(volumes), set(running_mounts)
        self.calls, self.fail = [], set()
        self.labels_override = {}

    def _labels(self, row):
        labels = {}
        if row[2] != "":
            labels["fleet.expires"] = str(row[2])
        if row[3] != "":
            labels["fleet.owner"] = row[3]
        return self.labels_override.get(row[0], labels)

    def __call__(self, argv, **kwargs):
        a = list(argv[1:])
        self.calls.append(a)
        out = lambda text, code=0, err="": subprocess.CompletedProcess(argv, code, text, err)
        if a[:1] == ["ps"] and "status=running" in a:
            return out("\n".join(hex_id(r[0]) for r in self.containers if r[1] == "running"))
        if a[:1] == ["ps"]:
            return out("\n".join(hex_id(r[0]) for r in self.containers))
        if a[:2] == ["network", "ls"]:
            return out("\n".join(hex_id(r[0]) for r in self.networks))
        if a[:2] == ["volume", "ls"]:
            return out("\n".join(r[0] for r in self.volumes))
        if a[:1] == ["inspect"]:
            kind, ids = a[2], a[a.index("--") + 1:]
            records = []
            for row in {"container": self.containers, "network": self.networks, "volume": self.volumes}[kind]:
                ident = row[0] if kind == "volume" else hex_id(row[0])
                if ident not in ids:
                    continue
                if kind == "container":
                    mounts = [{"Type": "volume", "Name": v} for v in self.running_mounts] if row[1] == "running" else []
                    records.append({"Id": ident, "Config": {"Labels": self._labels(row)}, "Mounts": mounts})
                elif kind == "network":
                    records.append({"Id": ident, "Labels": self._labels(row)})
                else:
                    records.append({"Name": ident, "Labels": self._labels(row)})
            return out(json.dumps(records))
        if "rm" in a and "--" in a:
            if a[-1] in self.fail or any(hex_id(n) == a[-1] and n in self.fail for n in [r[0] for r in self.containers + self.networks]):
                return out("", 1, "in use")
            return out(a[-1])
        raise AssertionError("unexpected docker call %r" % a)

    def removals(self):
        return [c for c in self.calls if "rm" in c and "--" in c]


class TestDockerReaper(Base):
    """The docker reaper (ask #321): only EXPIRED objects carrying both labels, dry run by default, one audit line per removal, no sudo."""

    NOW = 1_800_000_000

    def setUp(self):
        super().setUp()
        self.world = World(self, agents=("coder",), config={})
        self.docker_path = self.home / "docker"
        self.docker_path.write_text("#!/bin/sh\nexit 0\n")
        os.chmod(str(self.docker_path), 0o755)

    def world_docker(self):
        old, live = self.NOW - 100, self.NOW + 100
        return FakeDocker(
            containers=[("c_old", "exited", old, "agent-a"), ("c_live", "running", live, "agent-a"), ("c_none", "running", "", "")],
            networks=[("n_old", "", old, "agent-a"), ("n_live", "", live, "agent-b"), ("n_nolabel", "", "", "")],
            volumes=[("v_old", "", old, "agent-a"), ("v_mounted", "", old, "agent-a"), ("v_none", "", "", "")],
            running_mounts=["v_mounted"])

    def run_cli(self, docker, *argv):
        with captured() as (out, err):
            code = sb.main(["disk", "reap-docker", "--docker", str(self.docker_path), *argv], runner=docker, now=lambda: self.NOW)
        return code, out.getvalue(), err.getvalue()

    def audits(self):
        return [e for e in self.world.audit() if e["event"] == "docker.reaped"]

    def test_s4_only_the_expired_labelled_objects_are_removed(self):
        docker = self.world_docker()
        code, out, err = self.run_cli(docker, "--apply")
        self.assertEqual(code, 0, err)
        self.assertEqual(docker.removals(), [["rm", "-f", "--", hex_id("c_old")], ["network", "rm", "--", hex_id("n_old")], ["volume", "rm", "--", "v_old"]])
        self.assertIn("kept volume v_mounted: a running container mounts it", out)
        for argv in docker.removals():
            self.assertNotIn("-v", argv)
            self.assertNotIn("prune", argv)

    def test_s11_a_dry_run_removes_nothing_and_an_applied_run_audits_each_removal(self):
        docker = self.world_docker()
        code, out, err = self.run_cli(docker)
        self.assertEqual((code, docker.removals(), self.audits()), (0, [], []))
        self.assertIn("dry run", out)
        self.assertIn("container " + hex_id("c_old"), out)
        self.run_cli(docker, "--apply")
        entries = self.audits()
        self.assertEqual([(e["detail"]["kind"], e["subject"]) for e in entries], [("container", hex_id("c_old")), ("network", hex_id("n_old")), ("volume", "v_old")])
        self.assertEqual(entries[0]["detail"]["owner"], "agent-a")

    def test_s11_the_kill_switch_removes_nothing_even_with_apply(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "docker_reaper": False})
        docker = self.world_docker()
        code, out, err = self.run_cli(docker, "--apply")
        self.assertEqual((code, docker.calls), (sb.EXIT_USAGE, []))
        self.assertIn("docker_reaper is false", err)

    def test_s12_no_sudo_in_any_command(self):
        docker = self.world_docker()
        self.run_cli(docker, "--apply")
        self.run_cli(docker)
        self.assertEqual([c for c in docker.calls if any("sudo" in part for part in c)], [])

    def test_u1_a_machine_with_nothing_eligible_loses_nothing(self):
        docker = FakeDocker()
        code, out, err = self.run_cli(docker, "--apply")
        self.assertEqual((code, docker.removals()), (0, []))
        self.assertIn("removed: 0", out)

    def test_a_label_that_is_not_an_epoch_and_an_unlabelled_object_are_never_removed(self):
        docker = FakeDocker(containers=[("c1", "exited", "soon", "agent-a"), ("c2", "exited", "-5", "agent-a"), ("c3", "exited", self.NOW - 1, ""),
                                        ("c4", "exited", "1" * 20, "agent-a"), ("c5", "exited", "5", "agent-a")])   # c5: an expiry before 2001 is no plan
        self.run_cli(docker, "--apply")
        self.assertEqual(docker.removals(), [])

    def test_a_failed_listing_ends_the_run_before_anything_is_removed(self):
        docker = self.world_docker()
        real = docker.__call__

        def runner(argv, **kwargs):
            if argv[1:3] == ["volume", "ls"]:
                return subprocess.CompletedProcess(argv, 1, "", "daemon not running")   # the third listing fails: the first two were fine
            return real(argv, **kwargs)
        code, out, err = self.run_cli(runner, "--apply")
        self.assertEqual(code, sb.EXIT_ERROR)
        self.assertEqual(docker.removals(), [])
        self.assertIn("daemon not running", out)

    def test_a_removal_that_fails_is_said_and_not_audited_and_the_rest_go_on(self):
        docker = self.world_docker()
        docker.fail.add("c_old")
        code, out, err = self.run_cli(docker, "--apply")
        self.assertEqual(code, sb.EXIT_ERROR)
        self.assertEqual([e["subject"] for e in self.audits()], [hex_id("n_old"), "v_old"])
        self.assertIn("in use", out)

    def test_an_audit_that_fails_after_a_removal_is_an_error_and_the_rest_go_on(self):
        docker = self.world_docker()

        class Broken:
            def append(self, *a, **k):
                raise ValueError("audit full")
        result = sb.docker_reap("docker", docker, self.NOW, True, Broken())
        self.assertEqual(len(result["removed"]), 3, "all three were removed and counted")
        self.assertEqual(len(result["errors"]), 3)
        self.assertIn("audit of", result["errors"][0])

    def test_a_missing_docker_is_tried_again_in_an_hour_by_the_daemon(self):
        docker = self.world_docker()
        engine, source = self.daily(docker)
        engine.now = lambda: self.NOW
        with mock.patch.object(sb, "_docker_executable", lambda name: None):
            source()
            source.thread.join(10)
        self.assertEqual(docker.calls, [])
        stamp = json.loads((self.world.state / sb.DOCKER_REAP_FILE).read_text())["at"]
        self.assertEqual(stamp + sb.DOCKER_REAP_INTERVAL, self.NOW + sb.DOCKER_REAP_RETRY)

    def test_the_docker_option_runs_only_a_docker_binary_it_can_trust_in_every_disk_command(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        os.chmod(str(self.home), 0o755)
        for target in ("/bin/sh", "/bin/ls", "/usr/bin/env"):
            for argv in (["disk", "prune", "--dry-run", "--docker", target], ["disk", "reap-docker", "--docker", target], ["disk", "report", "--docker", target],
                         ["disk", "prune", "--dry-run", "--docker=" + target], ["disk", "--docker", target, "report"]):
                with self.subTest(argv=argv):
                    err, calls = io.StringIO(), []
                    with mock.patch.object(sys, "stderr", err), mock.patch.object(sys, "stdout", io.StringIO()) as out, \
                            mock.patch.object(subprocess, "run", side_effect=AssertionError("ran an executable that is not docker")):
                        code = sb.main(argv, runner=lambda a, **k: calls.append(a) or subprocess.CompletedProcess(a, 0, "", ""), now=self.world.clock.now)
                    self.assertIn("refused", err.getvalue() + out.getvalue())
                    self.assertFalse([c for c in calls if c and os.path.basename(str(c[0])) in ("sh", "ls", "env")], "nothing was run")
                    if argv[1] != "report" and argv[1] != "--docker":
                        self.assertEqual(code, sb.EXIT_USAGE)
        for abbreviated in ("--dock", "--doc", "--do"):                                          # an abbreviation of the option is not accepted
            err = io.StringIO()
            try:
                with mock.patch.object(sys, "stderr", err), mock.patch.object(sys, "stdout", io.StringIO()), \
                        mock.patch.object(subprocess, "run", side_effect=AssertionError("ran an executable")):
                    code = sb.main(["disk", "prune", abbreviated, "/bin/sh"], runner=FakePruneDocker(), now=self.world.clock.now)
            except SystemExit as stop:
                code = stop.code
            self.assertNotEqual(code, 0, abbreviated)
            self.assertIn("unrecognized arguments", err.getvalue(), abbreviated)
        good = self.home / "docker"
        good.write_text("#!/bin/sh\nexit 0\n")
        os.chmod(str(good), 0o755)
        good = str(good)
        self.assertEqual(sb._docker_problem(good), (os.path.realpath(good), None))
        dest = self.home / "real"
        dest.mkdir()
        (dest / "docker").write_text("#!/bin/sh\nexit 0\n")
        os.chmod(str(dest / "docker"), 0o755)
        sub = self.home / "viaLink"
        sub.mkdir()
        os.symlink(str(dest / "docker"), str(sub / "docker"))
        self.assertEqual(sb._docker_problem(str(sub / "docker")), (os.path.realpath(str(dest / "docker")), None), "a link named docker to a file named docker is fine")
        other = self.home / "tool"
        other.write_text("#!/bin/sh\nexit 0\n")
        os.chmod(str(other), 0o755)
        bad = self.home / "sub" / "docker"
        bad.parent.mkdir()
        os.symlink(str(other), str(bad))
        self.assertIn("not a docker binary", sb._docker_problem(str(bad))[1])        # a link named docker that points at another tool
        loose = self.home / "loose" / "docker"
        loose.parent.mkdir()
        loose.write_text("#!/bin/sh\nexit 0\n")
        os.chmod(str(loose), 0o775)
        self.assertIn("writable by group or other", sb._docker_problem(str(loose))[1])
        open_dir = self.home / "open" / "docker"
        open_dir.parent.mkdir()
        open_dir.write_text("#!/bin/sh\nexit 0\n")
        os.chmod(str(open_dir), 0o755)
        os.chmod(str(open_dir.parent), 0o777)
        self.assertIn("others can change", sb._docker_problem(str(open_dir))[1])
        os.chmod(str(open_dir.parent), 0o1777)
        self.assertEqual(sb._docker_problem(str(open_dir))[1], None, "a sticky directory is fine")
        # a standard install sits under a root-owned, group-writable ancestor (/Applications): fine; a group-writable ancestor of another owner is not
        real_stat, ancestor = os.stat, os.path.realpath(str(self.home.parent))

        def fake_stat(path, *a, **k):
            info = real_stat(path, *a, **k)
            if os.path.realpath(str(path)) == ancestor:
                return types.SimpleNamespace(st_mode=0o40775, st_uid=owner[0])
            return info

        owner = [0]
        with mock.patch.object(sb.os, "stat", fake_stat):
            self.assertEqual(sb._docker_problem(good)[1], None, "a root-owned group-writable ancestor is the operating system's own")
            owner[0] = os.getuid() + 1
            self.assertIn("others can change", sb._docker_problem(good)[1])
        plain = self.home / "plain" / "docker"
        plain.parent.mkdir()
        plain.write_text("#!/bin/sh\nexit 0\n")
        os.chmod(str(plain), 0o644)
        self.assertIn("not an executable file", sb._docker_problem(str(plain))[1])
        self.assertIn("not installed", sb._docker_problem("/nonexistent/docker")[1])
        self.assertIn("not a usable", sb._docker_problem("--help")[1])
        self.assertIn("not a docker binary", sb._docker_problem("/bin/sh")[1])
        for p in (str(self.home / "open"), str(self.home / "loose")):
            os.chmod(p, 0o755)

    def test_without_docker_it_refuses_and_runs_nothing(self):
        docker = self.world_docker()
        with captured() as (out, err):
            code = sb.main(["disk", "reap-docker", "--docker", "/nonexistent/docker", "--apply"], runner=docker, now=lambda: self.NOW)
        self.assertEqual((code, docker.calls), (sb.EXIT_USAGE, []))

    def test_a_hostile_owner_label_reaches_the_terminal_as_plain_text(self):
        docker = FakeDocker(containers=[("c1", "exited", self.NOW - 1, "\x1b[2Jevil\x9b31m")])
        code, out, err = self.run_cli(docker)
        self.assertEqual([c for c in out if (ord(c) < 32 and c != "\n") or 0x7f <= ord(c) <= 0x9f], [])
        self.assertIn("evil", out)

    def test_a_label_that_forges_a_listing_line_removes_nothing_it_does_not_own(self):
        victim = FakeDocker(containers=[("c_forger", "exited", self.NOW - 1, "x\n%s|exited|1|a" % hex_id("c_victim")), ("c_victim", "running", "", "")])
        self.run_cli(victim, "--apply")
        self.assertEqual([hex_id("c_victim") in c for c in victim.removals()], [False], "only the forger itself, which carries both labels")
        option = FakeDocker(volumes=[("-rf", "", self.NOW - 1, "agent-a"), ("ok", "", self.NOW - 1, "agent-a")])
        self.run_cli(option, "--apply")
        self.assertEqual(option.removals(), [["volume", "rm", "--", "ok"]], "a name that looks like an option is never passed")

    def test_the_labels_are_read_from_inspect_at_removal_time_not_from_the_listing(self):
        docker = FakeDocker(containers=[("c1", "exited", self.NOW - 1, "agent-a")])
        docker.labels_override["c1"] = {"fleet.owner": "agent-a", "fleet.expires": str(self.NOW + 500)}   # relabelled live
        self.run_cli(docker, "--apply")
        self.assertEqual(docker.removals(), [])

    def test_the_config_key_must_be_a_boolean(self):
        for bad in ("yes", None, 1, {}):
            with self.subTest(bad=bad):
                with self.assertRaises(sb.ConfigError):
                    sb.validate_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "docker_reaper": bad})

    # -- the daemon's daily run

    def daily(self, runner, config=None):
        engine = self.world.engine
        engine.config = dict(engine.config, **(config or {}))
        engine.docker_reap_runner = runner
        source = [src for src in engine.sources if getattr(src, "__name__", "") == "docker_reap_facts"][0]
        return engine, source

    def test_the_daemon_reaps_once_a_day_on_a_thread_and_a_restart_does_not_repeat_it(self):
        docker = self.world_docker()
        engine, source = self.daily(docker)
        engine.now = lambda: self.NOW
        with mock.patch.object(sb, "_docker_executable", lambda name: "docker"):
            self.assertEqual(source(), [])
            source.thread.join(10)
            self.assertEqual(len(docker.removals()), 3)
            self.assertEqual(len(self.audits()), 3)
            source(), (source.thread.join(10) if source.thread else None)
            self.assertEqual(len(docker.removals()), 3, "not again within a day")
            again = self.world.new_engine("daemon")
            again.docker_reap_runner = docker
            again.now = lambda: self.NOW + 60
            fresh = [src for src in again.sources if getattr(src, "__name__", "") == "docker_reap_facts"][0]
            fresh()
            self.assertIsNone(fresh.thread, "a restarted daemon reads docker-reap.json and does not run again")
            engine.now = lambda: self.NOW + sb.DOCKER_REAP_INTERVAL + 1
            source()
            source.thread.join(10)
            self.assertGreater(len(docker.calls), 9, "a day later it lists again")

    def test_a_failed_run_is_tried_again_in_an_hour_and_a_damaged_stamp_means_run(self):
        docker = self.world_docker()
        real = docker.__call__
        broken = [True]

        def runner(argv, **kwargs):
            if broken[0]:
                return subprocess.CompletedProcess(argv, 1, "", "daemon not running")
            return real(argv, **kwargs)
        engine, source = self.daily(runner)
        engine.now = lambda: self.NOW
        with mock.patch.object(sb, "_docker_executable", lambda name: "docker"):
            source()
            source.thread.join(10)
            self.assertEqual(docker.removals(), [])
            broken[0] = False
            engine.now = lambda: self.NOW + 1800
            source()
            source.thread.join(10)
            self.assertEqual(docker.removals(), [], "half an hour later: not yet")
            engine.now = lambda: self.NOW + sb.DOCKER_REAP_RETRY + 5
            source()
            source.thread.join(10)
            self.assertIn(["volume", "rm", "--", "v_old"], docker.removals(), "an hour later it ran (and by then the 100-second objects had expired too)")
            (self.world.state / sb.DOCKER_REAP_FILE).write_text("{garbage")
            self.assertIsNone(source._last(self.world.state))

    def test_an_engine_that_is_not_the_daemon_and_the_kill_switch_never_reap(self):
        docker = self.world_docker()
        engine, source = self.daily(None)
        engine.now = lambda: self.NOW
        source()
        self.assertEqual(docker.calls, [])
        engine, source = self.daily(docker, {"docker_reaper": False})
        with mock.patch.object(sb, "_docker_executable", lambda name: "docker"):
            source()
        self.assertEqual(docker.calls, [])
        self.assertIsNone(source.thread)


class TestStructuralRuleInReviewing(unittest.TestCase):
    """The rule "when a function decides from text, ask for the class in round one" is one sentence in every reviewer definition, the review skill and the laws, and
    `agents verify` says when an installed definition is out of date."""

    def tree(self, root):
        for path in structural_rule_homes(REPO):
            target = Path(root) / path.relative_to(REPO)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(path.read_text())

    def test_the_sentence_is_in_every_definition_found_in_the_directory_and_in_the_skill_and_the_laws_once(self):
        homes = structural_rule_homes(REPO)
        self.assertGreaterEqual(len([h for h in homes if h.parent.name == "reviewers"]), 1)
        self.assertEqual(structural_rule_problems(REPO), [])

    def test_removing_the_sentence_from_any_one_file_fails_and_names_that_file(self):
        for victim in structural_rule_homes(REPO):
            with self.subTest(mutant=victim.name), tempfile.TemporaryDirectory() as root:
                self.tree(root)
                target = Path(root) / victim.relative_to(REPO)
                target.write_text(target.read_text().replace(STRUCTURAL_RULE, ""))
                self.assertEqual([name for name, _ in structural_rule_problems(root)], [victim.name])

    def test_a_definition_added_to_the_directory_without_the_sentence_fails_with_no_edit_to_the_test(self):
        with tempfile.TemporaryDirectory() as root:
            self.tree(root)
            (Path(root) / "agents" / "reviewers" / "reviewer-zz.md").write_text("---\nname: reviewer-zz\n---\nbody\n")
            self.assertEqual([name for name, _ in structural_rule_problems(root)], ["reviewer-zz.md"])

    def test_a_second_wording_in_one_file_is_caught_too(self):
        for victim in structural_rule_homes(REPO):
            with self.subTest(mutant=victim.name), tempfile.TemporaryDirectory() as root:
                self.tree(root)
                target = Path(root) / victim.relative_to(REPO)
                target.write_text(target.read_text() + "\n" + STRUCTURAL_RULE.replace("an allow-list", "a list of allowed values") + "\n")
                self.assertEqual([name for name, _ in structural_rule_problems(root)], [victim.name])

    def test_the_rule_page_carries_one_example_with_neutral_names(self):
        text = (REPO / "docs" / "review-laws" / "structural-rule.md").read_text()
        example = text.split("Example (neutral names).", 1)[1].split("\n\n", 1)[0]
        self.assertEqual(text.count("Example (neutral names)."), 1)
        for word in ("acme/", "`list`", "table of the allowed commands", "one mutant per row"):
            self.assertIn(word, example)

    FRONT_MATTER_SHA256 = {   # the front matter (permissions, mode, steps, model) of each definition, as a literal: this change moved none of it
        "reviewer-architecture.md": "6ba86e43d65158f32f23a484ef5ecc37dd931c5c64838a4408914b8a64cdada9",
        "reviewer-code.md": "780c9e18932f04f922a0a87d25bf31a2e1c7ea1f702bcee8406744d76219e913",
        "reviewer-impact.md": "f94f58e5ae55912c10ed936118320e90d280a73f00657113df0ab7439192fa79",
        "reviewer-security.md": "f10e5a595f25d6690bb7f92f7b5006ed39f3b1ce2a70967880151680e0d3c477",
        "reviewer-test.md": "c1ef1b6c4bbd3dc43026d77cef875f32ac9d706a5ffa862b0c22b325433e932d",
    }

    def test_the_rule_is_in_the_body_never_in_the_front_matter_of_a_definition(self):
        paths = sorted((REPO / "agents" / "reviewers").glob("*.md"))
        self.assertEqual([p.name for p in paths], sorted(self.FRONT_MATTER_SHA256), "a definition added or removed: pin its front matter here")
        for path in paths:
            with self.subTest(definition=path.name):
                front, body = path.read_text().split("\n---\n", 1)
                self.assertNotIn("decides from text", front)
                self.assertIn(STRUCTURAL_RULE, " ".join(body.split()))
                self.assertEqual(hashlib.sha256(front.encode()).hexdigest(), self.FRONT_MATTER_SHA256[path.name], "the front matter changed")

    def test_the_default_installed_folder_is_none_under_the_suite_and_the_install_folder_outside_it(self):
        self.assertEqual(os.environ.get(sb.UNDER_TEST_ENV), "1")
        self.assertIsNone(sb.default_installed_agents_dir())
        with tempfile.TemporaryDirectory() as data, unittest.mock.patch.dict(os.environ, {"XDG_DATA_HOME": data}):
            os.environ.pop(sb.UNDER_TEST_ENV, None)
            self.assertEqual(sb.default_installed_agents_dir(), Path(data) / sb.PROG / "profile" / "config" / "opencode" / "agents")

    def test_verify_with_no_folder_named_reads_no_installed_file_under_the_suite(self):
        listing = TestAgentsVerify("listing").listing()
        with tempfile.TemporaryDirectory() as xdg, unittest.mock.patch.dict(os.environ, {"XDG_STATE_HOME": xdg, "XDG_CONFIG_HOME": xdg}), \
                unittest.mock.patch.object(sb, "stale_installed_agents", wraps=sb.stale_installed_agents) as spy, \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            sb.main(["agents", "verify"], runner=lambda argv, **kw: subprocess.CompletedProcess(argv, 0, listing, ""))
        self.assertEqual(spy.call_args.args[0], None)

    def verify(self, installed_dir):
        listing = TestAgentsVerify("listing").listing()
        out, err = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as xdg, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), unittest.mock.patch.dict(os.environ, {"XDG_STATE_HOME": xdg, "XDG_CONFIG_HOME": xdg}):   # the installed-tree check (#1380) reads the state dir: keep it off the real one
            code = sb.main(["agents", "verify", "--installed-dir", str(installed_dir)],
                           runner=lambda argv, **kw: subprocess.CompletedProcess(argv, 0, listing, ""))
        return code, out.getvalue()

    def test_a_stale_installed_body_is_out_of_date_by_name_and_install_makes_verify_pass(self):
        for name in sb.EXPECTED_AGENTS:
            with self.subTest(agent=name), tempfile.TemporaryDirectory() as root:
                sb.install_agents(root)
                installed = Path(root) / "agents" / (name + ".md")
                installed.write_text(installed.read_text().replace(STRUCTURAL_RULE, "", 1) if STRUCTURAL_RULE in installed.read_text() else installed.read_text() + "\nold wording\n")
                code, out = self.verify(Path(root) / "agents")
                self.assertEqual(code, 1)
                lines = [l for l in out.splitlines() if "out of date" in l]
                self.assertEqual(len(lines), 1, out)
                self.assertTrue(lines[0].startswith("FAIL  %s: out of date" % name), lines[0])
                self.assertIn("fleet-switchboard install", lines[0])
                sb.install_agents(root)
                code, out = self.verify(Path(root) / "agents")
                self.assertEqual(code, 0, out)
                self.assertIn("agents: PASS", out)

    def test_an_installed_copy_that_differs_only_in_its_model_line_passes(self):
        with tempfile.TemporaryDirectory() as root:
            sb.install_agents(root, model="acme-llm/other-model")
            code, out = self.verify(Path(root) / "agents")
            self.assertEqual(code, 0, out)

    def test_an_installed_file_that_cannot_be_read_is_said_not_passed_over(self):
        with tempfile.TemporaryDirectory() as root:
            sb.install_agents(root)
            installed = Path(root) / "agents" / "coder.md"
            installed.unlink()
            installed.mkdir()   # there, but not a file that can be read
            code, out = self.verify(Path(root) / "agents")
            self.assertEqual(code, 1)
            self.assertIn("FAIL  coder: out of date", out)

    def test_an_agent_with_no_installed_file_is_not_called_out_of_date(self):
        with tempfile.TemporaryDirectory() as root:
            code, out = self.verify(root)
            self.assertEqual(code, 0, out)
