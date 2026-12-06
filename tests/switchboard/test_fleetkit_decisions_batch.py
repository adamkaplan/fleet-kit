"""fleetkit.decisions.batch: parity with bin/switchboard/batch_decision.py (parsed with ast, never imported)."""
from __future__ import annotations

import ast
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.decisions import batch as dbq_mine  # noqa: E402

DBQ_ROOT = Path(__file__).resolve().parents[2]
DBQ_FILE = DBQ_ROOT / "bin" / "switchboard" / "batch_decision.py"


def dbq_source(name):
    text = DBQ_FILE.read_text()
    for node in ast.parse(text).body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.get_source_segment(text, node)
    raise AssertionError(name)


class DbqCore:
    """The stand-in for decision_core: the names the legacy bodies read, with the same shapes."""
    @staticmethod
    def batch_row_sections(rows):
        return "SECTIONS(%d)" % len(rows)

    @staticmethod
    def request_tier(now, since, grace, escalated=False):
        return "cos" if (not escalated and now - since < grace) else "human"

    @staticmethod
    def is_escalated(key, escalated):
        return key in escalated

    @staticmethod
    def request_escalation_key(session, request):
        return "%s:%s" % (session, request)


class DbqObs:
    def __init__(self, session_id, name, fleet):
        self.session_id, self.name, self.fleet = session_id, name, fleet


class DbqSource:
    def __init__(self, requests):
        self.requests = requests


class DbqHub:
    def __init__(self, records, problems=()):
        self.records, self.problems = records, list(problems)

    def awaiting_listing(self):
        return self.records, self.problems

    def plan_kinds(self, records, budget):
        return {(r["repo"], r["number"]): "plan%d" % r["number"] for r in records}


class DbqEngine:
    def __init__(self, hub=None, sources=(), state_dir=None, seen=None):
        self.hub, self.sources, self.state_dir = hub, list(sources), state_dir
        self.discovery, self.decision_seen = None, seen or {}
        self.config = {"decisions_cos_grace_seconds": 100}


def dbq_legacy(names, extra):
    ns = {"decision_core": DbqCore, "WorkerFacts": DbqSource, "PLAN_KIND_READS_PER_REFRESH": 3,
          "fleet_mark": lambda name: "MARK:" + name,
          "decision_repos": lambda engine: ["acme/api"] if getattr(engine, "repos", True) else [],
          "GitHubHub": DbqHub, "pick_owner": lambda agents, numbers, repo, view=None: "owner%s%s" % (numbers, repo),
          "registry_charter_view": lambda engine: None, "read_escalated": lambda state_dir: {"s9:r9": 1},
          "_created": lambda r: r.get("created"), "_issue_of": lambda fleet: (fleet or {}).get("issue"),
          "_fleet_repo": lambda fleet, config: (fleet or {}).get("repo", "acme/api")}
    ns.update(extra)
    for name in names:
        exec(compile(dbq_source(name), name, "exec"), ns)
    return ns


def dbq_records():
    return [
        {"number": 2, "title": "", "repo": "acme/api", "since": 5},
        {"number": 3, "title": "T", "repo": "acme/api", "since": 6, "parent": 2, "tier": "cos", "rows": [1],
         "raised_by": "x", "closed": 1, "waits_for": ["a"]},
        {"number": 4, "title": "U", "repo": "acme/web", "since": 7, "tier": None, "rows": None, "waits_for": None},
    ]


def dbq_requests():
    return [
        (DbqObs("s1", "a1", {"issue": 2}), "permission", {"id": "r1", "action": "run", "resources": ["x", 3, "y"], "created": 50}),
        (DbqObs("s2", "a2", None), "question", {"id": "r2", "title": "why"}),
        (DbqObs("s9", "a3", {"issue": 7, "repo": "acme/web"}), "question", {"id": "r9", "resources": None}),
    ]


class TestFleetkitDecisionsBatch(unittest.TestCase):
    def test_batch_body_matches_the_legacy_body(self):
        ns = dbq_legacy(["batch_body"], {})
        for rows in ([], [1], [1, 2, 3]):
            for name in ("orch", "a b"):
                self.assertEqual(ns["batch_body"](name, rows), dbq_mine.batch_body(
                    name, rows, DbqCore.batch_row_sections(rows), "MARK:" + name))

    def test_github_listing_matches_the_legacy_body(self):
        ns = dbq_legacy(["decisions_from_github"], {})
        for repos in (True, False):
            for hub in (None, DbqHub(dbq_records(), ["p"]), DbqHub([])):
                engine = DbqEngine(hub)
                engine.repos = repos
                legacy = ns["decisions_from_github"](engine, 0)
                gate = dbq_mine.github_gate(repos, hub is not None)
                if gate is not None:
                    self.assertEqual(legacy, gate)
                    continue
                records, problems = hub.awaiting_listing()
                kinds = hub.plan_kinds(records, [3])
                items = dbq_mine.github_items(records, kinds, lambda n, r: ns["pick_owner"](None, n, r, view=None))
                self.assertEqual(legacy, (items, problems))

    def test_request_listing_matches_the_legacy_body(self):
        ns = dbq_legacy(["decisions_from_requests"], {})
        for seen in ({}, {("s2", "r2"): 33}):
            for source in (DbqSource(dbq_requests()), None):
                engine = DbqEngine(sources=[source] if source else [], state_dir="/x", seen=dict(seen))
                legacy = ns["decisions_from_requests"](engine, 120)
                if source is None:
                    self.assertEqual(legacy, ([], []))
                    continue
                escalated = {"s9:r9": 1}
                items, kept = dbq_mine.request_items(
                    source.requests, 120, seen, lambda r: r.get("created"), lambda f: (f or {}).get("issue"),
                    lambda f: (f or {}).get("repo", "acme/api"),
                    lambda at, key: DbqCore.request_tier(120, at, 100, DbqCore.is_escalated(
                        DbqCore.request_escalation_key(*key), escalated)))
                self.assertEqual(legacy, (items, []))
                self.assertEqual(engine.decision_seen, kept)

    def test_request_what(self):
        self.assertEqual(dbq_mine.request_what("question", {}), "question")
        self.assertEqual(dbq_mine.request_what("k", {"title": "t", "resources": ["a", 1]}), "t a")


class TestFleetkitDecisionsBatchHygiene(unittest.TestCase):
    def test_imports_only_stdlib_and_no_private_reads(self):
        text = (DBQ_ROOT / "fleetkit" / "decisions" / "batch.py").read_text(encoding="utf-8")
        std = set(getattr(sys, "stdlib_module_names", ())) or {"__future__"}
        for node in ast.walk(ast.parse(text)):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            for mod in mods:
                self.assertIn(mod.split(".")[0], std)
        for bad in ("password", "token", "logging", "open("):
            self.assertIsNone(re.search(r"\b%s" % re.escape(bad), text), bad)


if __name__ == "__main__":
    unittest.main()
