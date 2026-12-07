"""Static cross-checks of fsm/FleetKitFsm/HeartbeatTick.lean against fleetkit/floor/tick.py and health.py (no Lean needed)."""
import re
import sys
import unittest
from pathlib import Path

fhea_REPO = Path(__file__).resolve().parents[2]
if str(fhea_REPO) not in sys.path:
    sys.path.insert(0, str(fhea_REPO))
from fleetkit.floor import health as fhea_health  # noqa: E402
from fleetkit.floor import tick as fhea_tick  # noqa: E402

fhea_TEXT = (fhea_REPO / "fsm" / "FleetKitFsm" / "HeartbeatTick.lean").read_text(encoding="utf-8")
fhea_TICK_SRC = (fhea_REPO / "fleetkit" / "floor" / "tick.py").read_text(encoding="utf-8")


def fhea_camel(name):
    head, *tail = name.lower().split("_")
    return head + "".join(w.capitalize() for w in tail)


def fhea_ctors(typ):
    m = re.search(r"^inductive %s where\n((?:  \| .*\n)+)" % typ, fhea_TEXT, re.M)
    assert m, typ
    return [re.match(r"  \| (\S+)", line).group(1) for line in m.group(1).splitlines()]


def fhea_list(name):
    m = re.search(r"^def %s : List \w+ :=\n\s*\[(.*?)\]" % name, fhea_TEXT, re.M | re.S)
    assert m, name
    return [x.strip().lstrip(".") for x in m.group(1).split(",") if x.strip()]


def fhea_body(name):
    m = re.search(r"^def %s\b.*?(?=\n(?:/--|def |end ))" % name, fhea_TEXT, re.M | re.S)
    assert m, name
    return m.group(0)


def fhea_statuses():
    names = (set(fhea_tick.TRANSIENT_STATUSES) | set(fhea_tick.STRUCTURAL_STATUSES)
             | set(fhea_health.NOT_WAKEABLE_STATUSES))
    return sorted(fhea_camel(n) for n in names)


class fhea_TestHeartbeatTickSpec(unittest.TestCase):
    def test_constants_agree_with_the_names_used(self):
        for literal in ("attempting", "paused", "not_due", "accepted"):
            self.assertIn('"%s"' % literal, fhea_TICK_SRC)
        self.assertEqual(len(fhea_health.BACKOFF_STEPS), 3)
        self.assertEqual(fhea_health.BACKOFF_STEPS, (30.0, 60.0, 120.0))

    def test_enumerations_match_python(self):
        self.assertEqual(fhea_ctors("Phase"), ["idle", "attempting", "chronicFailure", "notWakeable"])
        steps = ["step%d" % int(x) for x in fhea_health.BACKOFF_STEPS]
        self.assertEqual(fhea_ctors("Backoff"), ["noBackoff"] + steps)
        events = fhea_ctors("Event")
        want = fhea_statuses() + ["due", "notDue", "paused", "accepted", "chronic", "healthy"]
        self.assertEqual(sorted(events), sorted(want))
        self.assertEqual(len(events), len(set(events)))
        outputs = fhea_ctors("Output")
        self.assertEqual(len(outputs), len(set(outputs)))
        for name in ("attempting", "notDue", "paused", "accepted", "deferred", "errored",
                     "notWakeable", "chronicFailure", "healthy", "refused"):
            self.assertIn(name, outputs)
        self.assertEqual(len(outputs), 10)

    def test_lists_name_every_constructor(self):
        self.assertEqual(sorted(fhea_list("allPhases")), sorted(fhea_ctors("Phase")))
        self.assertEqual(sorted(fhea_list("allBackoffs")), sorted(fhea_ctors("Backoff")))
        self.assertEqual(sorted(fhea_list("allEvents")), sorted(fhea_ctors("Event")))
        self.assertEqual(sorted(fhea_list("allOutputs")), sorted(fhea_ctors("Output")))
        block = fhea_body("allStates")
        for phase in fhea_ctors("Phase"):
            self.assertIn("phase := .%s, backoff := b" % phase, block)

    def test_step_has_one_arm_per_event(self):
        m = re.search(r"^def step [^\n]*\n  match e with\n((?:  \| .*\n)+)", fhea_TEXT, re.M)
        self.assertTrue(m)
        arms = re.findall(r"  \| \.(\S+) =>", m.group(1))
        self.assertEqual(sorted(arms), sorted(fhea_ctors("Event")))
        self.assertEqual(len(arms), len(set(arms)))

    def test_arms_follow_the_python_branches_of_settle_pane(self):
        body = fhea_body("step")
        for status in fhea_tick.TRANSIENT_STATUSES:
            self.assertRegex(body, r"\| \.%s => settleRule s \{ s with phase := \.idle, backoff := deferStep s\.backoff \} \.deferred\n"
                             % fhea_camel(status))
        for status in fhea_tick.STRUCTURAL_STATUSES:
            self.assertRegex(body, r"\| \.%s => settleRule s cleared \.errored\n" % fhea_camel(status))
        for status in fhea_health.NOT_WAKEABLE_STATUSES:
            self.assertRegex(body, r"\| \.%s => settleRule s \{ phase := \.notWakeable, backoff := \.noBackoff \} \.notWakeable\n"
                             % fhea_camel(status))
        for arm in ("| .due => claimRule s", "| .notDue => gateRule s .notDue", "| .paused => pausedRule s",
                    "| .accepted => settleRule s cleared .accepted",
                    "| .chronic => verdictRule s .chronicFailure .chronicFailure",
                    "| .healthy => verdictRule s .idle .healthy"):
            self.assertIn(arm, body)
        self.assertIn("phase := .idle, backoff := .noBackoff", fhea_body("cleared"))

    def test_rules_refuse_as_values(self):
        for name in ("claimRule", "gateRule", "settleRule", "verdictRule"):
            self.assertIn(".refused", fhea_body(name))
        self.assertIn(".attempting => (s, .refused)", fhea_body("claimRule"))
        self.assertIn(".attempting => (next, o)", fhea_body("settleRule"))
        self.assertIn(".attempting => (cleared, .paused)", fhea_body("pausedRule"))
        defer = fhea_body("deferStep")
        for have, want in (("noBackoff", "step30"), ("step30", "step60"), ("step60", "step120"),
                           ("step120", "step120")):
            self.assertIn("| .%s => .%s\n" % (have, want), defer + "\n")

    def test_machine_is_total(self):
        self.assertIn("some (step s e)", fhea_body("machine"))

    def test_hygiene(self):
        self.assertTrue(fhea_TEXT.isascii())
        self.assertTrue(fhea_TEXT.startswith("import FleetKitFsm.Core\n"))
        self.assertIn("abstraction:", fhea_TEXT)
        for name in ("gate", "claim_slot", "settle_pane", "run_transport", "finish_attempt",
                     "compute_pane_health", "backoff_delay"):
            self.assertIn(name, fhea_TEXT.split("-/")[0])
        code = re.sub(r"/-.*?-/", "", fhea_TEXT, flags=re.S)
        for word in ("sorry", "native_decide", "axiom", "theorem", "lemma", "example", "by"):
            self.assertIsNone(re.search(r"\b%s\b" % word, code), word)
        self.assertEqual(fhea_TEXT.count("deriving DecidableEq, Repr"),
                         fhea_TEXT.count("\ninductive ") + fhea_TEXT.count("\nstructure "))

    def test_root_imports_it(self):
        root = (fhea_REPO / "fsm" / "FleetKitFsm.lean").read_text()
        self.assertIn("import FleetKitFsm.HeartbeatTick", root)


if __name__ == "__main__":
    unittest.main()
