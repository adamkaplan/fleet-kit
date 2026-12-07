"""Static cross-checks of fsm/FleetKitFsm/Decisions.lean against fleetkit/fsm4 (no Lean needed)."""
import re
import sys
import unittest
from pathlib import Path

fds_REPO = Path(__file__).resolve().parents[2]
if str(fds_REPO) not in sys.path:
    sys.path.insert(0, str(fds_REPO))
from fleetkit.fsm4 import model as fds_model  # noqa: E402
from fleetkit.fsm4 import step as fds_pystep  # noqa: E402

fds_TEXT = (fds_REPO / "fsm" / "FleetKitFsm" / "Decisions.lean").read_text(encoding="utf-8")


def fds_camel(name):
    head, *tail = name.lower().split("_")
    return head + "".join(w.capitalize() for w in tail)


def fds_ctors(typ):
    m = re.search(r"^inductive %s where\n((?:  \| .*\n)+)" % typ, fds_TEXT, re.M)
    assert m, typ
    return [re.match(r"  \| (\S+)", line).group(1) for line in m.group(1).splitlines()]


def fds_list(name):
    m = re.search(r"^def %s : List \w+ :=\n\s*\[(.*?)\]\n\n" % name, fds_TEXT, re.M | re.S)
    assert m, name
    return [x.strip().lstrip(".") for x in m.group(1).split(",") if x.strip()]


FDS_KIND_NAMES = {"ORACLE_FAILED_KIND": "oracleFailed", "OUT_OF_SCOPE_KIND": "outOfScope"}


def fds_kinds():
    names = ["NO_GO", "CLOSED_ASK", "BUDGET_EXHAUSTED", "ORACLE_FAILED_KIND", "OUT_OF_SCOPE_KIND",
             "TIER_VIOLATION", "UNKNOWN_DECISION", "UNKNOWN_FAILURE"]
    return [FDS_KIND_NAMES.get(n) or fds_camel(n) for n in names]


class fds_TestDecisionsSpec(unittest.TestCase):
    def test_enumerations_match_python(self):
        self.assertEqual(fds_ctors("Tier"), ["cos", "human"])
        self.assertEqual(fds_ctors("Actor"), ["caretaker", "executive", "human"])
        self.assertEqual(fds_ctors("Status"), ["pending", "resolved", "superseded"])
        self.assertEqual(fds_ctors("Kind"), fds_kinds())

    def test_python_values_agree_with_the_names_used(self):
        self.assertEqual(fds_model.TIER_HUMAN, 1)
        self.assertEqual(fds_model.ACTOR_EXECUTIVE, 1)
        self.assertEqual(fds_model.NO_GO, 0)
        self.assertEqual(fds_model.UNKNOWN_FAILURE, 7)

    def test_events_match_commands_and_arguments(self):
        kinds = fds_kinds()
        want = ["dispatch", "extend", "oracleFailed", "outOfScope",
                "grantGo.cos", "grantGo.human", "resolve.cos", "resolve.human",
                "escalate.caretaker", "escalate.executive", "escalate.human"]
        want += ["supersede." + k for k in kinds] + ["cancel", "unknownUnhealed"]
        self.assertEqual(sorted(fds_ctors("Event")), sorted(want))
        names = {fds_model.GRANT_GO: "grantGo", fds_model.RESOLVE: "resolve",
                 fds_model.ESCALATE: "escalate", fds_model.SUPERSEDE: "supersede"}
        for cmd, n in fds_pystep._ARG_LIMITS.items():
            self.assertEqual(sum(1 for e in want if e.split(".")[0] == names[cmd]), n)
        self.assertEqual(len(want), 21)

    def test_outputs_match_results(self):
        kinds = fds_kinds()
        want = ["accepted", "ignored"]
        want += ["refused." + k for k in ("closedAsk", "outOfScope", "tierViolation", "unknownDecision")]
        want += ["blocked." + k for k in ("noGo", "budgetExhausted", "oracleFailed", "unknownFailure")]
        want += ["superseded." + k for k in kinds]
        self.assertEqual(fds_ctors("Output"), want)

    def test_lists_name_every_value(self):
        self.assertEqual(sorted(fds_list("allEvents")), sorted(fds_ctors("Event")))
        self.assertEqual(sorted(fds_list("allOutputs")), sorted(fds_ctors("Output")))
        self.assertEqual(fds_TEXT.count("allLedgers.map"), 8)
        for closed in ("false", "true"):
            for go in ("false", "true"):
                for bud in ("false", "true"):
                    self.assertIn("closed := %s, go := %s, budgetLeft := %s" % (closed, go, bud), fds_TEXT)
        block = re.search(r"def allLedgers.*?\n\ndef", fds_TEXT, re.S).group(0)
        self.assertEqual(block.count("{ kind :="), len(fds_model._LEDGERS) - 1)

    def test_step_has_one_arm_per_event(self):
        m = re.search(r"^def step [^\n]*\n  match e with\n((?:  \| .*\n)+)", fds_TEXT, re.M)
        self.assertTrue(m)
        arms = re.findall(r"  \| \.(\S+) =>", m.group(1))
        self.assertEqual(sorted(arms), sorted(fds_ctors("Event")))
        self.assertEqual(len(arms), len(set(arms)))

    def fds_body(self, name):
        m = re.search(r"^def %s\b.*?(?=\n(?:/--|def |end ))" % name, fds_TEXT, re.M | re.S)
        self.assertTrue(m, name)
        return m.group(0)

    def test_rules_follow_step_py(self):
        # each rule body carries the python branches, in the python order
        order = {
            "dispatchRule": ["s.closed", "closedAsk", "isDispatch && !s.go", "noGo", "!s.budgetLeft",
                             "budgetExhausted", "budgetLeft := false", ".accepted"],
            "onDecision0": ["unknownDecision", ".pending => f d0 rest", ".resolved => (s, .ignored)",
                            ".superseded => (s, .ignored)"],
            "supersedeRule": [".superseded", "ownerOfKind k", "supersedeOutput k"],
            "resolveRule": ["d0.owner = t", ".resolved", ".accepted", "tierViolation"],
            "escalateRule": ["a != .executive", "outOfScope", "d0.owner = .human", "tierViolation",
                             "owner := .human", ".accepted"],
            "grantGoRule": ["t = .human", "go := true", ".accepted", "tierViolation"],
        }
        for name, tokens in order.items():
            body, pos = self.fds_body(name), 0
            for tok in tokens:
                at = body.find(tok, pos)
                self.assertGreaterEqual(at, 0, "%s: %s" % (name, tok))
                pos = at + len(tok)
        # every step arm routes to the rule python step.py uses for that command
        arms = {"dispatch": "dispatchRule s true", "extend": "dispatchRule s false",
                "oracleFailed": "append s .oracleFailed .blocked.oracleFailed",
                "outOfScope": "append s .outOfScope .refused.outOfScope",
                "cancel": "closed := true", "unknownUnhealed": "append s .unknownFailure .blocked.unknownFailure"}
        body = self.fds_body("step")
        for ev, rhs in arms.items():
            self.assertRegex(body, r"\| \.%s =>[^\n]*%s" % (ev, re.escape(rhs)))
        for ev in fds_ctors("Event"):
            if "." in ev:
                cmd, arg = ev.split(".")
                rule = {"grantGo": "grantGoRule", "resolve": "resolveRule", "escalate": "escalateRule",
                        "supersede": "supersedeRule"}[cmd]
                self.assertRegex(body, r"\| \.%s\.%s => %s s \.%s\n" % (cmd, arg, rule, arg))
        # python's owner table and supersede output table
        owner = self.fds_body("ownerOfKind")
        for kind in fds_kinds():
            want = "human" if fds_model.owner_of_kind(
                fds_kinds().index(kind)) == fds_model.OWNER_HUMAN else "cos"
            self.assertRegex(owner, r"\| \.%s => \.%s\n" % (kind, want))
            self.assertIn("| .%s => .superseded.%s" % (kind, kind), self.fds_body("supersedeOutput"))

    def test_hygiene(self):
        self.assertTrue(fds_TEXT.isascii())
        self.assertTrue(fds_TEXT.startswith("import FleetKitFsm.Core\n"))
        self.assertIn("abstraction:", fds_TEXT)
        for word in ("sorry", "native_decide", "axiom", "theorem", "lemma", "example", "by"):
            self.assertIsNone(re.search(r"\b%s\b" % word, re.sub(r"/-.*?-/", "", fds_TEXT, flags=re.S)), word)
        self.assertEqual(fds_TEXT.count("deriving DecidableEq, Repr"), fds_TEXT.count("\ninductive ")
                         + fds_TEXT.count("\nstructure "))

    def test_root_imports_both(self):
        root = (fds_REPO / "fsm" / "FleetKitFsm.lean").read_text()
        self.assertIn("import FleetKitFsm.Core", root)
        self.assertIn("import FleetKitFsm.Decisions", root)


if __name__ == "__main__":
    unittest.main()
