"""fleetkit.switchboard.plan_ledger: parity with the real functions in bin/plan_ledger.py (parsed with ast, never imported)."""
from __future__ import annotations

import ast
import itertools
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import plan_ledger as plmine  # noqa: E402

PL_ROOT = Path(__file__).resolve().parents[2]
PL_CONSTS = ("EVIDENCE_KINDS", "EVALUATOR_ALIASES", "JUDGED_FIELDS", "STALE_PASS_REASON", "CI_RECORDER", "REVIEWERS_NOW")
PL_FUNCS = ("record_identity", "stale_pass", "already_recorded", "proof_of", "evaluator_of", "claim_of", "authors_of", "as_current",
            "ask_head", "known_writers", "may_record_verdict", "review_blocks", "review_records_at")


def pl_namespace():
    text = (PL_ROOT / "bin" / "plan_ledger.py").read_text()
    found = {}
    for node in ast.parse(text).body:
        name = node.name if isinstance(node, ast.FunctionDef) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name in PL_CONSTS + PL_FUNCS:
            found[name] = ast.get_source_segment(text, node)
    ns = {}
    for name in PL_CONSTS + PL_FUNCS:
        assert name in found, name
        exec(compile(found[name], name, "exec"), ns)
    return ns


def pl_outcome(fn, *args):
    try:
        return ("ok", fn(*args))
    except Exception as e:  # noqa: BLE001
        return ("raise", type(e).__name__, str(e))


def pl_entries():
    rows = []
    for kind, result, head, by, ph in itertools.product(("proof", "verdict", "review_record", "round"), ("pass", "fail", None), ("h1", "h2"), ("a", "switchboard"), ("sha256:" + "a" * 40, "sha256:" + "b" * 40)):
        rows.append({"kind": kind, "pr": 7, "head": head, "scenario": "S1", "evaluator": "tester", "reviewer": "code", "by": by,
                     "result": result, "plan_hash": ph, "verdict": "request-changes", "uncited": result == "fail"})
    return rows


PL_SCENARIOS = ({}, {"proof": "  a   b "}, {"evaluator": " adam "}, {"evaluator": "tester", "proof": "measure"},
                {"evaluator": "tester", "proof": "measure", "claim": "pr"}, {"claim": "  epic  "}, {"evaluator": "ci", "claim": None}, {"proof": 3})


class PlParity(unittest.TestCase):
    def setUp(self):
        self.ns = pl_namespace()

    def test_constants_equal_the_real_ones(self):
        for name in PL_CONSTS:
            self.assertEqual(self.ns[name], getattr(plmine, name), name)

    def test_source_is_the_real_source(self):
        text = (PL_ROOT / "fleetkit" / "switchboard" / "plan_ledger.py").read_text()
        real = (PL_ROOT / "bin" / "plan_ledger.py").read_text()
        for node in ast.parse(real).body:
            if isinstance(node, ast.FunctionDef) and node.name in PL_FUNCS:
                self.assertIn(ast.get_source_segment(real, node), text, node.name)

    def test_scenario_readers_equal_real(self):
        for name in ("proof_of", "evaluator_of", "claim_of"):
            for s in PL_SCENARIOS:
                self.assertEqual(pl_outcome(self.ns[name], s), pl_outcome(getattr(plmine, name), s), (name, s))

    def test_record_fold_equals_real(self):
        rows = pl_entries()
        for e in rows[::7]:
            self.assertEqual(pl_outcome(self.ns["record_identity"], e), pl_outcome(plmine.record_identity, e))
            for upto in (0, 5, 40, 90):
                sub = rows[:upto]
                self.assertEqual(pl_outcome(self.ns["stale_pass"], sub, e), pl_outcome(plmine.stale_pass, sub, e))
                self.assertEqual(pl_outcome(self.ns["already_recorded"], sub, e), pl_outcome(plmine.already_recorded, sub, e))
            self.assertEqual(pl_outcome(self.ns["review_blocks"], e), pl_outcome(plmine.review_blocks, e))

    def test_a_newer_fail_makes_a_pass_stale(self):
        base = {"kind": "proof", "pr": 1, "head": "h", "scenario": "S", "evaluator": "tester", "plan_hash": "p"}
        log = [dict(base, result="pass"), dict(base, result="fail")]
        self.assertTrue(plmine.stale_pass(log, dict(base, result="pass")))
        self.assertFalse(plmine.stale_pass(log[:1], dict(base, result="pass")))
        self.assertFalse(plmine.stale_pass(log, dict(base, result="fail")))

    def test_review_records_equal_real(self):
        rows = pl_entries()
        for pr, head, expected in itertools.product((7, 8), ("h1", "h2"), (None, ("code",), ("code", "test"), ())):
            args = (rows, pr, head) + (() if expected is None else (expected,))
            self.assertEqual(pl_outcome(self.ns["review_records_at"], *args), pl_outcome(plmine.review_records_at, *args), args)

    def test_authors_and_writers_equal_real(self):
        rows = pl_entries()
        for pr, senders, gh in itertools.product((7, 9), ((), ("n1",)), (None, "g")):
            for name in ("authors_of",):
                self.assertEqual(pl_outcome(self.ns[name], rows, pr, senders, gh), pl_outcome(getattr(plmine, name), rows, pr, senders, gh))
            self.assertEqual(pl_outcome(self.ns["known_writers"], rows, pr, senders), pl_outcome(plmine.known_writers, rows, pr, senders))
        self.assertEqual(pl_outcome(self.ns["authors_of"], rows, 7, 5), pl_outcome(plmine.authors_of, rows, 7, 5))   # a failure is the same failure

    def test_as_current_and_ask_head_equal_real(self):
        rows = pl_entries()
        old, new = "sha256:" + "a" * 40, "sha256:" + "b" * 40
        for hashes in (None, [], [new], [new, old], [new, new], (new, old, "sha256:c")):
            self.assertEqual(pl_outcome(self.ns["as_current"], rows, hashes), pl_outcome(plmine.as_current, rows, hashes))
        for value in ("sha256:" + "f" * 64, "abc", "", None, 5):
            self.assertEqual(pl_outcome(self.ns["ask_head"], value), pl_outcome(plmine.ask_head, value))

    def test_verdict_permission_equals_real(self):
        allowed_sets = (None, {}, {"tester": []}, {"tester": ["t1", "t2"]})
        for ev, caller, allowed, authors in itertools.product(("tester", "ci"), ("t1", "t3", "switchboard"), allowed_sets, (set(), {"t1"})):
            args = (ev, caller, allowed, authors)
            self.assertEqual(pl_outcome(self.ns["may_record_verdict"], *args), pl_outcome(plmine.may_record_verdict, *args), args)


class PlHygiene(unittest.TestCase):
    def test_no_io_or_clock_in_the_module(self):
        text = (PL_ROOT / "fleetkit" / "switchboard" / "plan_ledger.py").read_text()
        for bad in ("import os", "import subprocess", "import time", "import json", "open(", "import socket", ".now(", "environ"):
            self.assertNotIn(bad, text)


if __name__ == "__main__":
    unittest.main()
