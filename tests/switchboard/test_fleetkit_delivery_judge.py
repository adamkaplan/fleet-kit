"""fleetkit.switchboard.delivery_judge: the answers match the golden digests taken from the legacy bodies before they were deleted
(golden/reminders_part2.json), and the daemon's wrappers delegate directly (a missing fleetkit/ fails loudly)."""
from __future__ import annotations

import ast
import hashlib
import io
import json
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import delivery_judge as djp_mine  # noqa: E402

DJP_ROOT = Path(__file__).resolve().parents[2]
DJP_SRC = (DJP_ROOT / "bin" / "switchboard" / "reminders.py").read_text()
DJP_NAMES = ("is_digest", "alert_subject", "alert_stale", "pass_subject", "pass_stale", "digest_replaced", "judge_delivery")
DJP_GOLDEN = json.loads((DJP_ROOT / "tests" / "switchboard" / "golden" / "reminders_part2.json").read_text())["judge"]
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


def djp_canon(value):
    if isinstance(value, dict):
        return sorted(([djp_canon(k), djp_canon(v)] for k, v in value.items()), key=json.dumps)
    return [djp_canon(v) for v in value] if isinstance(value, (list, tuple)) else value


def djp_digest(value):
    return hashlib.sha256(json.dumps(djp_canon(value), default=repr).encode()).hexdigest()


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
        for name in DJP_CONSTANTS:
            got = getattr(djp_mine, name)
            self.assertEqual(djp_digest(getattr(got, "pattern", got)), DJP_GOLDEN["constants"][name], name)

    def test_subject_functions_over_the_fact_table(self):
        for i, fact in enumerate(djp_facts()):
            got = [djp_mine.is_digest(fact), djp_mine.alert_subject(fact), djp_mine.pass_subject(fact)]
            self.assertEqual(djp_digest(got), DJP_GOLDEN["subj:%d" % i], fact.key)

    def test_stale_functions_over_subjects_and_records(self):
        got = []
        for standing in (lambda body, created: None, lambda body, created: 1):
            for fact in djp_facts():
                for record in djp_records():
                    subject = djp_mine.alert_subject(fact)
                    if subject:
                        got.append(djp_mine.alert_stale(subject, record, fact, standing))
                    subject = djp_mine.pass_subject(fact)
                    if subject:
                        got.append(djp_mine.pass_stale(subject, record))
        self.assertEqual(djp_digest(got), DJP_GOLDEN["stale"])

    def test_digest_replaced(self):
        facts = djp_facts()
        for delivered in (0, 5000, 30000, 10 ** 6):
            self.assertEqual(djp_digest({k: v.shape() for k, v in djp_mine.digest_replaced(facts, delivered).items()}), DJP_GOLDEN["replaced:%d" % delivered])
        self.assertEqual(djp_mine.digest_replaced([], 1), {})

    def test_judge_delivery_over_readers_and_faults(self):
        facts = djp_facts()
        readers = [None, lambda s: None, lambda s: "text", lambda s: (_ for _ in ()).throw(RuntimeError("down"))] + [
            (lambda rec: lambda s: rec)(r) for r in djp_records()]
        for fi, faults in enumerate(((), ("keep-old-digest",), ("deliver-stale-alert",), ("keep-old-digest", "deliver-stale-alert"))):
            for ri, read in enumerate(readers):
                for delivered in (2000.0, 10 ** 6):
                    got = djp_mine.judge_delivery(facts, delivered, read, lambda body, created: None, fault=lambda n: n in faults, unverified=djp_unverified)
                    shaped = ([f.shape() for f in got[0]], [(f.shape(), k, w) for f, k, w in got[1]])
                    self.assertEqual(djp_digest(shaped), DJP_GOLDEN["judge:%d:%d:%d" % (fi, ri, delivered)], (faults, ri, delivered))

    def test_defaults_mark_unverified_without_a_daemon(self):
        fact = DjpFact("alert-standing:acme/api#4:x", "w1", "alert", "hello", 1.0)
        kept, dropped = djp_mine.judge_delivery([fact], 5.0, lambda s: None, None)
        self.assertEqual((len(kept), dropped, kept[0].summary), (1, [], djp_mine.UNVERIFIED_MARK + "hello"))
        self.assertEqual(fact.summary, "hello")


class DjpCutover(unittest.TestCase):
    def namespace(self, mod):
        ns = {"_FLEETKIT_DELIVERY_JUDGE": [], "_fleetkit_import": lambda cache, modname, probe: mod, "Fact": DjpFact, "fault": lambda name: False}
        wanted = DJP_NAMES + ("_fleetkit_judge", "_fleetkit_required")
        for node in ast.parse(DJP_SRC).body:
            if isinstance(node, ast.FunctionDef) and node.name in wanted:
                exec(compile(ast.get_source_segment(DJP_SRC, node), node.name, "exec"), ns)
        return ns

    def test_delegates_to_fleetkit(self):
        ns = self.namespace(djp_mine)
        facts = djp_facts()
        want = djp_mine.judge_delivery(facts, 2000.0, lambda s: None, None, fault=lambda n: False, unverified=djp_unverified)
        got = ns["judge_delivery"](facts, 2000.0, lambda s: None, None)
        self.assertEqual([f.shape() for f in got[0]], [f.shape() for f in want[0]])
        self.assertEqual([ns["pass_subject"](f) for f in facts], [djp_mine.pass_subject(f) for f in facts])

    def test_a_missing_fleetkit_fails_loudly_naming_the_directory(self):
        ns = self.namespace(None)
        facts = djp_facts()
        calls = {"is_digest": (facts[0],), "alert_subject": (facts[0],), "pass_subject": (facts[0],), "pass_stale": (("plan", "", 0, "x"), {}),
                 "alert_stale": (("pull", "r", 1, None), {}, facts[0], None), "digest_replaced": (facts, 1), "judge_delivery": (facts, 1, None, None)}
        for name, args in calls.items():
            with self.assertRaises(ImportError, msg=name) as ctx:
                ns[name](*args)
            self.assertIn("fleetkit/", str(ctx.exception), name)

    def test_a_call_time_failure_propagates_with_its_message_and_no_fallback(self):
        class Broken:
            pass
        for name in DJP_NAMES:
            setattr(Broken, name, staticmethod(lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))))
        ns = self.namespace(Broken)
        facts = djp_facts()
        calls = {"is_digest": (facts[0],), "alert_subject": (facts[14],), "pass_subject": (facts[6],), "pass_stale": (("plan", "", 0, "x"), {"hash": "y"}),
                 "alert_stale": (("pull", "r", 1, None), {"state": "closed"}, facts[0], None), "digest_replaced": (facts, 10 ** 6),
                 "judge_delivery": (facts, 10 ** 6, None, None)}
        for name, args in calls.items():
            err = io.StringIO()
            with redirect_stderr(err), self.assertRaises(RuntimeError, msg=name) as ctx:
                ns[name](*args)
            self.assertEqual(str(ctx.exception), "boom", name)
            self.assertEqual(err.getvalue(), "", name)

    def test_the_legacy_bodies_are_gone(self):
        names = {n.name for n in ast.parse(DJP_SRC).body if isinstance(n, ast.FunctionDef)}
        for name in DJP_NAMES:
            self.assertNotIn("_legacy_" + name, names)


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
