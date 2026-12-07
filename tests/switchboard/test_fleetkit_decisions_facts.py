"""fleetkit.decisions.facts: the daemon's public decision functions (bin/switchboard/decision.py, parsed with ast, never imported) against
golden fixtures made from the legacy bodies before their deletion (Phase 3), and the loud failure of the resolver."""
from __future__ import annotations

import ast
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.decisions import facts as dfx_mine  # noqa: E402

DFX_ROOT = Path(__file__).resolve().parents[2]
DFX_CONSTS = ("DELAYED_AFTER", "OWN_LATE_MARK_KINDS")
DFX_FUNCS = ("superseded_by", "sent_at", "in_late_scope", "delayed_since", "compose_order", "fact_tier")
DFX_WRAP = ("_FLEETKIT_DECISION_FACTS", "_fleetkit_decision_facts") + DFX_FUNCS
DFX_GOLDEN = json.loads((DFX_ROOT / "tests" / "switchboard" / "golden" / "decision_facts.json").read_text())


def dfx_pick(names):
    path = DFX_ROOT / "bin" / "switchboard" / "decision.py"
    text = path.read_text()
    found = {}
    for node in ast.parse(text).body:
        name = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name in names and name not in found:
            found[name] = ast.get_source_segment(text, node)
    return found


def dfx_namespace(names):
    ns = {"__file__": str(DFX_ROOT / "bin" / "fleet-switchboard")}
    sources = dfx_pick(names)
    for name in names:
        assert name in sources, name
        exec(compile(sources[name], name, "exec"), ns)
    return ns


def dfx_outcome(fn, *args):
    try:
        got = fn(*args)
        return ["ok", list(got) if isinstance(got, tuple) else got]
    except Exception as exc:
        return ["raise", type(exc).__name__]


class DfxFact:
    def __init__(self, key, kind="send", recipient="r", sender="s", repo="acme/api", issue=2, created=100, **extra):
        self.key, self.kind, self.recipient, self.sender, self.repo, self.issue, self.created = key, kind, recipient, sender, repo, issue, created
        self.batch, self.rider = extra.pop("batch", True), extra.pop("rider", False)
        self.__dict__.update(extra)


def dfx_table():
    return [
        [],
        [DfxFact("a"), DfxFact("b", created=200), DfxFact("c", created=200)],
        [DfxFact("a", created=5), DfxFact("b", created=5)],
        [DfxFact("a"), DfxFact("b", sender="t", created=300), DfxFact("c", issue=3, created=400), DfxFact("d", repo="acme/web", created=500)],
        [DfxFact("a", issue=None), DfxFact("b", issue=None, created=9), DfxFact("c", sender="", created=8), DfxFact("d", kind="report", created=7)],
        [DfxFact("a", recipient="x", created=1), DfxFact("b", recipient="y", created=2)],
    ]


def dfx_facts_for_late():
    return [
        DfxFact("p", kind="reminder"), DfxFact("q", kind="reminder", members=[1]), DfxFact("r", kind="reminder", wake_class="w"),
        DfxFact("s", kind="triage"), DfxFact("t", kind="sweep", sent_min=10), DfxFact("u", kind="send", sent_min=3, bucket_target=50),
        DfxFact("v", kind="report", created=4000), DfxFact("w", kind="alert", created=0, members=[]),
    ]


class DfxParity(unittest.TestCase):
    """The public functions of the daemon, with fleetkit resolved by the daemon's own resolver, equal the golden answers."""

    def setUp(self):
        self.ns = dfx_namespace(DFX_CONSTS + DFX_WRAP)

    def test_constants_equal_the_golden_and_fleetkit(self):
        for name in DFX_CONSTS:
            self.assertEqual(list(DFX_GOLDEN["constants"][name]) if isinstance(DFX_GOLDEN["constants"][name], list) else DFX_GOLDEN["constants"][name],
                             list(getattr(dfx_mine, name)) if isinstance(getattr(dfx_mine, name), tuple) else getattr(dfx_mine, name), name)
            self.assertEqual(self.ns[name], getattr(dfx_mine, name), name)

    def test_superseded_by_equals_golden(self):
        for facts, want in zip(dfx_table(), DFX_GOLDEN["superseded_by"]):
            self.assertEqual({k: v.key for k, v in self.ns["superseded_by"](facts).items()}, want)
        self.assertEqual(dfx_outcome(self.ns["superseded_by"], None), DFX_GOLDEN["superseded_by_none"])
        self.assertEqual(dfx_outcome(self.ns["superseded_by"], 5)[0], "raise")

    def test_per_fact_readers_equal_golden(self):
        for n, table in DFX_GOLDEN["per_fact"].items():
            for fact in dfx_facts_for_late():
                self.assertEqual(dfx_outcome(self.ns[n], fact), table[fact.key], (n, fact.key))
        tier = (DfxFact("a", batch=False), DfxFact("b", rider=True), DfxFact("c", kind="send"), DfxFact("d", tier=2), DfxFact("e"))
        for fact in tier:
            self.assertEqual(dfx_outcome(self.ns["fact_tier"], fact), DFX_GOLDEN["fact_tier_cases"][fact.key], fact.key)

    def test_delayed_since_equals_golden(self):
        facts = dfx_facts_for_late()
        for delivered in (0, 100, 1900, 2000, 5000, 10 ** 6):
            self.assertEqual(dfx_outcome(self.ns["delayed_since"], facts, delivered), DFX_GOLDEN["delayed_since"][str(delivered)], delivered)
            self.assertEqual(dfx_outcome(self.ns["delayed_since"], [], delivered), DFX_GOLDEN["delayed_since_empty"][str(delivered)])
        self.assertEqual(dfx_outcome(self.ns["delayed_since"], facts, None), DFX_GOLDEN["delayed_since_none"])

    def test_a_missing_attribute_fails_the_same_way(self):
        for n, want in DFX_GOLDEN["bare_object"].items():
            self.assertEqual(dfx_outcome(self.ns[n], object()), want, n)

    def test_fleetkit_itself_equals_golden(self):
        for facts, want in zip(dfx_table(), DFX_GOLDEN["superseded_by"]):
            self.assertEqual({k: v.key for k, v in dfx_mine.superseded_by(facts).items()}, want)

    def test_no_io_or_clock_in_the_module(self):
        text = (DFX_ROOT / "fleetkit" / "decisions" / "facts.py").read_text()
        for bad in ("import os", "import subprocess", "import time", "open(", "import socket"):
            self.assertNotIn(bad, text)


class DfxCutover(unittest.TestCase):
    def setUp(self):
        self.ns = dfx_namespace(DFX_CONSTS + DFX_WRAP)

    def test_resolves_fleetkit(self):
        self.assertEqual(self.ns["_fleetkit_decision_facts"]().__name__, "fleetkit.decisions.facts")

    def test_the_wrapper_calls_fleetkit(self):
        seen = []

        class Fake:
            @staticmethod
            def sent_at(*args):
                seen.append(args)
                return "from fleetkit"
        self.ns["_FLEETKIT_DECISION_FACTS"][:] = [Fake]
        fact = DfxFact("a")
        self.assertEqual(self.ns["sent_at"](fact), "from fleetkit")
        self.assertEqual(seen, [(fact,)])

    def test_a_fleetkit_failure_propagates_with_its_message(self):
        class Broken:
            @staticmethod
            def sent_at(*args):
                raise RuntimeError("boom")
        self.ns["_FLEETKIT_DECISION_FACTS"][:] = [Broken]
        with self.assertRaises(RuntimeError) as ctx:
            self.ns["sent_at"](DfxFact("a", created=7))
        self.assertEqual(str(ctx.exception), "boom")

    def test_a_missing_fleetkit_fails_loudly_and_names_the_directory(self):
        saved = {k: v for k, v in sys.modules.items() if k == "fleetkit" or k.startswith("fleetkit.")}
        sys.modules["fleetkit.decisions.facts"] = None   # an import of a None entry raises ImportError
        self.ns["_FLEETKIT_DECISION_FACTS"][:] = []
        try:
            with self.assertRaises(ImportError) as ctx:
                self.ns["sent_at"](DfxFact("a"))
        finally:
            sys.modules.pop("fleetkit.decisions.facts", None)
            sys.modules.update(saved)
        self.assertIn("fleetkit/", str(ctx.exception))

    def test_the_real_part_has_no_legacy_body_and_no_fallback(self):
        text = (DFX_ROOT / "bin" / "switchboard" / "decision.py").read_text()
        for name in DFX_FUNCS:
            self.assertRegex(text, r"(?m)^def %s\(" % name)
        self.assertNotIn("_legacy_", text)
        self.assertNotIn("stderr", text)
        self.assertIn("fleetkit.decisions.facts", text)


if __name__ == "__main__":
    unittest.main()
