"""fleetkit.decisions.facts: parity with bin/switchboard/decision.py (parsed with ast, never imported), and the cutover wrappers."""
from __future__ import annotations

import ast
import io
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.decisions import facts as dfx_mine  # noqa: E402

DFX_ROOT = Path(__file__).resolve().parents[2]
DFX_CONSTS = ("DELAYED_AFTER", "OWN_LATE_MARK_KINDS")
DFX_FUNCS = ("superseded_by", "sent_at", "in_late_scope", "delayed_since", "compose_order", "fact_tier")
DFX_WRAP = ("_FLEETKIT_DECISION_FACTS", "_fleetkit_decision_facts", "_via_fleetkit_decision_facts") + DFX_FUNCS + tuple("_legacy_" + n for n in DFX_FUNCS)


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
        return ("ok", fn(*args))
    except Exception as exc:
        return ("raise", type(exc).__name__, str(exc))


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
    def setUp(self):
        self.ns = dfx_namespace(DFX_CONSTS + tuple("_legacy_" + n for n in DFX_FUNCS))
        for n in DFX_FUNCS:   # the legacy bodies call each other by public name
            self.ns.setdefault(n, self.ns["_legacy_" + n])

    def test_constants_equal_the_daemons(self):
        for name in DFX_CONSTS:
            self.assertEqual(self.ns[name], getattr(dfx_mine, name), name)

    def test_superseded_by_equals_legacy(self):
        for facts in dfx_table():
            self.assertEqual(self.ns["_legacy_superseded_by"](facts), dfx_mine.superseded_by(facts))
        self.assertEqual(sorted(dfx_mine.superseded_by(dfx_table()[1])), ["a", "b"])

    def test_superseded_by_failure_is_the_same(self):
        self.assertEqual(dfx_outcome(self.ns["_legacy_superseded_by"], None), dfx_outcome(dfx_mine.superseded_by, None))
        self.assertEqual(dfx_outcome(dfx_mine.superseded_by, 5)[0], "raise")

    def test_per_fact_readers_equal_legacy(self):
        for fact in dfx_facts_for_late():
            for n in ("sent_at", "in_late_scope", "compose_order", "fact_tier"):
                self.assertEqual(dfx_outcome(self.ns["_legacy_" + n], fact), dfx_outcome(getattr(dfx_mine, n), fact), (n, fact.key))
        for fact in (DfxFact("a", batch=False), DfxFact("b", rider=True), DfxFact("c", kind="send"), DfxFact("d", tier=2), DfxFact("e")):
            self.assertEqual(self.ns["_legacy_fact_tier"](fact), dfx_mine.fact_tier(fact), fact.key)

    def test_delayed_since_equals_legacy(self):
        facts = dfx_facts_for_late()
        for delivered in (0, 100, 1900, 2000, 5000, 10 ** 6):
            self.assertEqual(self.ns["_legacy_delayed_since"](facts, delivered), dfx_mine.delayed_since(facts, delivered), delivered)
            self.assertEqual(self.ns["_legacy_delayed_since"]([], delivered), dfx_mine.delayed_since([], delivered))
        self.assertEqual(dfx_outcome(self.ns["_legacy_delayed_since"], facts, None), dfx_outcome(dfx_mine.delayed_since, facts, None))

    def test_a_missing_attribute_fails_the_same_way(self):
        for n in ("sent_at", "compose_order", "fact_tier"):
            self.assertEqual(dfx_outcome(self.ns["_legacy_" + n], object()), dfx_outcome(getattr(dfx_mine, n), object()), n)

    def test_no_io_or_clock_in_the_module(self):
        text = (DFX_ROOT / "fleetkit" / "decisions" / "facts.py").read_text()
        for bad in ("import os", "import subprocess", "import time", "open(", "import socket"):
            self.assertNotIn(bad, text)


class DfxCutover(unittest.TestCase):
    def setUp(self):
        self.ns = dfx_namespace(DFX_CONSTS + DFX_WRAP)

    def test_delegates_and_equals_legacy_when_fleetkit_imports(self):
        self.assertEqual(self.ns["_fleetkit_decision_facts"]().__name__, "fleetkit.decisions.facts")
        for facts in dfx_table():
            self.assertEqual(self.ns["_legacy_superseded_by"](facts), self.ns["superseded_by"](facts))
        late = dfx_facts_for_late()
        self.assertEqual(self.ns["_legacy_delayed_since"](late, 5000), self.ns["delayed_since"](late, 5000))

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

    def test_absent_fleetkit_answers_from_legacy_silently(self):
        self.ns["_FLEETKIT_DECISION_FACTS"][:] = [None]
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(self.ns["sent_at"](DfxFact("a", created=7)), 7)
            self.assertEqual(self.ns["fact_tier"](DfxFact("a", kind="send")), 0)
        self.assertEqual(err.getvalue(), "")

    def test_every_fleetkit_failure_is_said_and_legacy_answers(self):
        class Broken:
            @staticmethod
            def sent_at(*args):
                raise RuntimeError("boom")
        self.ns["_FLEETKIT_DECISION_FACTS"][:] = [Broken]
        err = io.StringIO()
        with redirect_stderr(err):
            for _ in range(3):
                self.assertEqual(self.ns["sent_at"](DfxFact("a", created=7)), 7)
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn("sent_at failed", lines[0])
        self.assertNotIn("boom", lines[0])   # the error text is never written, only its type
        self.assertIn("RuntimeError", lines[0])

    def test_a_missing_attribute_answers_from_legacy_silently(self):
        self.ns["_FLEETKIT_DECISION_FACTS"][:] = [object()]
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(self.ns["sent_at"](DfxFact("a", created=7)), 7)
        self.assertEqual(err.getvalue(), "")

    def test_a_bad_argument_raises_what_the_legacy_raises(self):
        err = io.StringIO()
        with redirect_stderr(err):
            got = dfx_outcome(self.ns["superseded_by"], None)
        self.assertEqual(err.getvalue(), "")   # a caller's error is not blamed on fleetkit
        self.assertEqual(got, dfx_outcome(self.ns["_legacy_superseded_by"], None))
        self.assertEqual(got[0], "raise")

    def test_the_real_part_keeps_the_legacy_bodies_and_the_wrappers(self):
        text = (DFX_ROOT / "bin" / "switchboard" / "decision.py").read_text()
        for name in DFX_FUNCS:
            self.assertRegex(text, r"(?m)^def %s\(" % name)
            self.assertRegex(text, r"(?m)^def _legacy_%s\(" % name)
        self.assertIn("fleetkit.decisions.facts", text)


if __name__ == "__main__":
    unittest.main()
