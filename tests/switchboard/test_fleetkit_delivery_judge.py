"""fleetkit.switchboard.delivery_judge: parity with the legacy bodies in bin/switchboard/reminders.py (parsed with ast, never
imported), and the daemon's cutover wrappers."""
from __future__ import annotations

import ast
import io
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import delivery_judge as djp_mine  # noqa: E402

DJP_ROOT = Path(__file__).resolve().parents[2]
DJP_SRC = (DJP_ROOT / "bin" / "switchboard" / "reminders.py").read_text()
DJP_NAMES = ("is_digest", "alert_subject", "alert_stale", "pass_subject", "pass_stale", "digest_replaced", "judge_delivery")
DJP_CONSTANTS = ("DIGEST_REPLACE_AFTER", "MAX_PRESENT_READS", "DIGEST_KEY_RE", "PULL_ALERT_RE", "ISSUE_ALERT_RE", "STANDING_ALERT_RE",
                 "UNVERIFIED_MARK", "SUBJECT_ENDPOINT", "PASS_SUBJECTS", "SWEEP_KEY_RE", "PLAN_KEY_RE")


class DjpFact:
    def __init__(self, key, recipient, kind, summary, created, issue=None, batch=True, sender=None, rider=None, repo=None):
        self.key, self.recipient, self.kind, self.summary, self.created = key, recipient, kind, summary, created
        self.issue, self.batch, self.sender, self.rider, self.repo = issue, batch, sender, rider, repo

    def shape(self):
        return tuple(sorted(vars(self).items()))


def djp_unverified(f, summary):
    return DjpFact(f.key, f.recipient, f.kind, summary, f.created, issue=f.issue, batch=f.batch, sender=f.sender, rider=f.rider, repo=f.repo)


def djp_namespace(faults=()):
    ns = {"re": __import__("re"), "Fact": DjpFact, "fault": lambda name: name in faults}
    tree = ast.parse(DJP_SRC)
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") in DJP_CONSTANTS for t in node.targets):
            exec(compile(ast.Module([node], []), "const", "exec"), ns)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name.startswith("_legacy_") and node.name[len("_legacy_"):] in DJP_NAMES:
            exec(compile(ast.get_source_segment(DJP_SRC, node), node.name, "exec"), ns)
            ns[node.name[len("_legacy_"):]] = ns[node.name]
    return ns


def djp_facts():
    sha = "a" * 10
    keys = [("triage", "triage:%s:1" % sha), ("triage", "triage:%s:2" % sha), ("triage", "triage:zz:1"), ("sweep", "sweep:%s:3" % sha),
            ("sweep", "sweep:bad"), ("plan", "plan:acme/api#2:abc123:x"), ("plan", "plan:bad"), ("alert", "red-ci:pr:acme/api#2:%s:ci" % sha),
            ("alert", "red-ci:pr-unowned:acme/api#3::x"), ("alert", "alert-standing:acme/api#4:x"), ("alert", "alert:acme/api#5 label bug:k"),
            ("alert", "alert:acme/api#5 nolabel:k"), ("alert", "alert:acme/api#6 label bug:k"), ("alert", "other"), ("reminder", "r1")]
    out = []
    for i, (kind, key) in enumerate(keys):
        for recipient in ("w1", "w2"):
            out.append(DjpFact(key, recipient, kind, "s%d" % i, 1000.0 + i * 7000 + (recipient == "w2"), issue=5 if "#5" in key else None))
    return out


def djp_records():
    return [{}, {"state": "open"}, {"state": "closed"}, {"state": "open", "merged": True}, {"merged_at": "x"},
            {"state": "open", "head": {"sha": "a" * 10}}, {"state": "open", "head": {"sha": "B" * 40}}, {"state": "open", "head": "x"},
            {"state": "open", "labels": ["bug"]}, {"state": "open", "labels": [{"name": "label"}]}, {"state": "open", "labels": []},
            {"body": "x"}, {"hash": "abc123"}, {"hash": "zzzzzzzzzzzzzzzz"}, {"hash": 5},
            {"pairs": [[1, 2]], "present": [[1, 2]]}, {"pairs": [[1, 2], [3, 4]], "present": []}, {"pairs": [[1, 2]], "present": [], "hidden": True},
            {"pairs": [], "present": []}, {"pairs": "x", "present": []}]


class DjpParity(unittest.TestCase):
    def test_constants_match(self):
        ns = djp_namespace()
        for name in DJP_CONSTANTS:
            want, got = ns[name], getattr(djp_mine, name)
            self.assertEqual(getattr(want, "pattern", want), getattr(got, "pattern", got), name)

    def test_subject_functions_over_the_fact_table(self):
        ns = djp_namespace()
        for fact in djp_facts():
            self.assertEqual(djp_mine.is_digest(fact), ns["is_digest"](fact), fact.key)
            self.assertEqual(djp_mine.alert_subject(fact), ns["alert_subject"](fact), fact.key)
            self.assertEqual(djp_mine.pass_subject(fact), ns["pass_subject"](fact), fact.key)

    def test_stale_functions_over_subjects_and_records(self):
        ns = djp_namespace()
        for standing in (lambda body, created: None, lambda body, created: 1):
            for fact in djp_facts():
                for record in djp_records():
                    subject = ns["alert_subject"](fact)
                    if subject:
                        self.assertEqual(djp_mine.alert_stale(subject, record, fact, standing), ns["alert_stale"](subject, record, fact, standing), (fact.key, record))
                    subject = ns["pass_subject"](fact)
                    if subject:
                        self.assertEqual(djp_mine.pass_stale(subject, record), ns["pass_stale"](subject, record), (fact.key, record))

    def test_digest_replaced(self):
        ns = djp_namespace()
        facts = djp_facts()
        for delivered in (0, 5000, 30000, 10 ** 6):
            self.assertEqual({k: v.shape() for k, v in djp_mine.digest_replaced(facts, delivered).items()},
                             {k: v.shape() for k, v in ns["digest_replaced"](facts, delivered).items()})
        self.assertEqual(djp_mine.digest_replaced([], 1), {})

    def test_judge_delivery_over_readers_and_faults(self):
        facts = djp_facts()
        readers = [None, lambda s: None, lambda s: "text", lambda s: (_ for _ in ()).throw(RuntimeError("down"))] + [
            (lambda rec: lambda s: rec)(r) for r in djp_records()]
        for faults in ((), ("keep-old-digest",), ("deliver-stale-alert",), ("keep-old-digest", "deliver-stale-alert")):
            for read in readers:
                for delivered in (2000.0, 10 ** 6):
                    want = djp_namespace(faults)["judge_delivery"](facts, delivered, read, lambda body, created: None)
                    got = djp_mine.judge_delivery(facts, delivered, read, lambda body, created: None, fault=lambda n: n in faults, unverified=djp_unverified)
                    self.assertEqual(([f.shape() for f in got[0]], [(f.shape(), k, w) for f, k, w in got[1]]),
                                     ([f.shape() for f in want[0]], [(f.shape(), k, w) for f, k, w in want[1]]), (faults, delivered))

    def test_defaults_mark_unverified_without_a_daemon(self):
        fact = DjpFact("alert-standing:acme/api#4:x", "w1", "alert", "hello", 1.0)
        kept, dropped = djp_mine.judge_delivery([fact], 5.0, lambda s: None, None)
        self.assertEqual((len(kept), dropped, kept[0].summary), (1, [], djp_mine.UNVERIFIED_MARK + "hello"))
        self.assertEqual(fact.summary, "hello")


class DjpCutover(unittest.TestCase):
    def namespace(self, mod):
        ns = djp_namespace()
        ns.update({"_FLEETKIT_DELIVERY_JUDGE": [], "_fleetkit_note": lambda n, e: sys.stderr.write("note %s %s\n" % (n, e)),
                   "_fleetkit_import": lambda cache, modname, probe: mod})
        wanted = DJP_NAMES + ("_via_fleetkit_judge",)
        for node in ast.parse(DJP_SRC).body:
            if isinstance(node, ast.FunctionDef) and node.name in wanted:
                exec(compile(ast.get_source_segment(DJP_SRC, node), node.name, "exec"), ns)
        return ns

    def test_delegates_when_fleetkit_answers(self):
        ns = self.namespace(djp_mine)
        facts = djp_facts()
        want = djp_mine.judge_delivery(facts, 2000.0, lambda s: None, None, fault=lambda n: False, unverified=djp_unverified)
        got = ns["judge_delivery"](facts, 2000.0, lambda s: None, None)
        self.assertEqual([f.shape() for f in got[0]], [f.shape() for f in want[0]])
        self.assertEqual([ns["pass_subject"](f) for f in facts], [djp_mine.pass_subject(f) for f in facts])

    def test_absent_fleetkit_uses_the_legacy_body(self):
        ns = self.namespace(None)
        for fact in djp_facts():
            self.assertEqual(ns["is_digest"](fact), djp_mine.is_digest(fact))
        self.assertEqual(len(ns["judge_delivery"](djp_facts(), 2000.0, None, None)[0]), len(djp_facts()))

    def test_a_fleetkit_failure_writes_one_line_and_the_legacy_body_answers(self):
        class Broken:
            @staticmethod
            def is_digest(*a, **k):
                raise RuntimeError("boom")
        ns = self.namespace(Broken)
        err = io.StringIO()
        fact = DjpFact("triage:%s:1" % ("a" * 10), "w", "triage", "x", 1.0)
        with redirect_stderr(err):
            self.assertTrue(ns["is_digest"](fact))
        self.assertEqual(err.getvalue().count("\n"), 1)
        self.assertIn("boom", err.getvalue())

    def test_every_wrapper_falls_back_when_fleetkit_raises(self):
        class Broken:
            pass
        for name in DJP_NAMES:
            setattr(Broken, name, staticmethod(lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))))
        ns = self.namespace(Broken)
        facts = djp_facts()
        fact = facts[0]
        calls = {
            "is_digest": (fact,), "alert_subject": (facts[14],), "pass_subject": (facts[6],), "pass_stale": (("plan", "", 0, "x"), {"hash": "y"}),
            "alert_stale": (("pull", "r", 1, None), {"state": "closed"}, fact, None), "digest_replaced": (facts, 10 ** 6),
            "judge_delivery": (facts, 10 ** 6, None, None)}
        for name, args in calls.items():
            err = io.StringIO()
            with redirect_stderr(err):
                got = ns[name](*args)
            want = getattr(djp_mine, name)(*args)
            if name == "judge_delivery":
                got, want = [f.shape() for f in got[0]], [f.shape() for f in want[0]]
            elif name == "digest_replaced":
                got, want = sorted(got), sorted(want)
            self.assertEqual(got, want, name)
            self.assertIn("boom", err.getvalue(), name)

    def test_a_fleetkit_failure_part_way_never_repeats_a_read(self):
        class Partway:
            @staticmethod
            def judge_delivery(facts, delivered, read, standing, **kw):
                for f in facts:
                    subject = djp_mine.pass_subject(f) or djp_mine.alert_subject(f)
                    if subject:
                        read(subject)
                raise RuntimeError("late")
        ns = self.namespace(Partway)
        counts = {}

        def read(subject):
            counts[subject] = counts.get(subject, 0) + 1
            if subject[0] == "plan":
                raise OSError("down")
            return {"state": "open"}
        with redirect_stderr(io.StringIO()):
            ns["judge_delivery"](djp_facts(), 2000.0, read, lambda body, created: None)
        self.assertTrue(counts)
        self.assertEqual(set(counts.values()), {1})

    def test_each_real_wrapper_routes_through_the_fleetkit_wrapper_under_its_own_name(self):
        funcs = {n.name: n for n in ast.parse(DJP_SRC).body if isinstance(n, ast.FunctionDef)}
        for name in DJP_NAMES:
            calls = [c for c in ast.walk(funcs[name]) if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "_via_fleetkit_judge"]
            self.assertEqual(len(calls), 1, name)
            self.assertEqual((calls[0].args[0].value, calls[0].args[1].id), (name, "_legacy_" + name))


class DjpHygiene(unittest.TestCase):
    def test_imports_stay_in_the_allowed_layers(self):
        text = (DJP_ROOT / "fleetkit" / "switchboard" / "delivery_judge.py").read_text()
        for node in ast.walk(ast.parse(text)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else (
                [node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
            for name in names:
                self.assertIn(name.split(".")[0], ("__future__", "re", "copy"), name)
        for word in ("environ", "logging", "subprocess", "time.time", "open("):
            self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
