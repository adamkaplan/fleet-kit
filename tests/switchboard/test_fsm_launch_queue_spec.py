"""Static cross-checks of fsm/FleetKitFsm/LaunchQueue.lean against fleetkit/switchboard/launch_queue.py (no Lean needed)."""
import inspect
import re
import sys
import unittest
from pathlib import Path

flq_REPO = Path(__file__).resolve().parents[2]
if str(flq_REPO) not in sys.path:
    sys.path.insert(0, str(flq_REPO))
from fleetkit.switchboard import launch_queue as flq_py  # noqa: E402

flq_TEXT = (flq_REPO / "fsm" / "FleetKitFsm" / "LaunchQueue.lean").read_text(encoding="utf-8")


def flq_camel(name):
    head, *tail = name.lower().split("_")
    return head + "".join(w.capitalize() for w in tail)


def flq_ctors(typ):
    m = re.search(r"^inductive %s where\n((?:  \| .*\n)+)" % typ, flq_TEXT, re.M)
    assert m, typ
    return [re.match(r"  \| (\S+)", line).group(1) for line in m.group(1).splitlines()]


def flq_list(name):
    m = re.search(r"^def %s : List \w+ :=\n\s*\[(.*?)\]" % name, flq_TEXT, re.M | re.S)
    assert m, name
    return [x.strip().lstrip(".") for x in m.group(1).split(",") if x.strip()]


def flq_body(name):
    m = re.search(r"^def %s\b.*?(?=\n(?:/--|def |end ))" % name, flq_TEXT, re.M | re.S)
    assert m, name
    return m.group(0)


class flq_TestLaunchQueueSpec(unittest.TestCase):
    def test_phases_are_the_python_states(self):
        self.assertEqual(flq_ctors("Phase"), [flq_camel(s) for s in flq_py.QUEUE_STATES])
        self.assertEqual(flq_list("allPhases"), flq_ctors("Phase"))

    def test_gone_phases_are_the_python_gone(self):
        body = flq_body("isGone")
        for state in flq_py.QUEUE_STATES:
            want = "true" if state in flq_py.QUEUE_GONE else "false"
            self.assertIn("| .%s => %s\n" % (flq_camel(state), want), body + "\n")

    def test_enumerations(self):
        events = flq_ctors("Event")
        want = ["entry", "cancel", "priority"] + ["note" + s[0].upper() + s[1:] for s in map(flq_camel, flq_py.QUEUE_STATES)]
        self.assertEqual(sorted(events), sorted(want))
        self.assertEqual(sorted(flq_list("allEvents")), sorted(events))
        outputs = flq_ctors("Output")
        self.assertEqual(sorted(flq_list("allOutputs")), sorted(outputs))
        self.assertEqual(len(outputs), len(set(outputs)))
        for name in ("listed", "skipped", "hidden", "rejected"):
            self.assertIn(name, outputs)
        block = flq_body("allStates")
        self.assertIn("cancelled := true", block)
        self.assertIn("skipped := true", block)

    def test_step_has_one_arm_per_event(self):
        m = re.search(r"^def step [^\n]*\n  match e with\n((?:  \| .*\n)+)", flq_TEXT, re.M)
        self.assertTrue(m)
        arms = re.findall(r"  \| \.(\S+) =>", m.group(1))
        self.assertEqual(sorted(arms), sorted(flq_ctors("Event")))
        self.assertEqual(len(arms), len(set(arms)))
        body = flq_body("step")
        for state in flq_py.QUEUE_STATES:
            skip = "true" if state == "refused" else "false"
            self.assertIn("| .note%s => noteRule s .%s %s\n" % (flq_camel(state).capitalize(), flq_camel(state), skip), body + "\n")

    def test_last_line_wins_and_ops_reject_as_values(self):
        self.assertIn("phase := p", flq_body("noteRule"))
        head = flq_TEXT.split("-/")[0]
        self.assertIn("ASSUMPTION", head)
        self.assertIn("last.rev >= entry.line", head)
        self.assertRegex(inspect.getsource(flq_py.queue_view), r"last\.get\(\"rev\", 0\) >= entry\[\"line\"\]")
        self.assertIn("cancelled := false, skipped := false", flq_body("entryRule"))
        self.assertIn("cancelled := true", flq_body("cancelRule"))
        for name in ("cancelRule", "priorityRule"):
            self.assertIn("| true => (s, .rejected)", flq_body(name))

    def test_machine_is_total(self):
        self.assertIn("some (step s e)", flq_body("machine"))

    def test_hygiene(self):
        self.assertTrue(flq_TEXT.isascii())
        self.assertTrue(flq_TEXT.startswith("import FleetKitFsm.Core\n"))
        head = flq_TEXT.split("-/")[0]
        self.assertIn("abstraction:", head)
        self.assertIn("CHECKED MIRROR", head)
        for name in ("queue_fold", "queue_view", "queue_add", "queue_note", "queue_change", "QUEUE_STATES", "QUEUE_GONE"):
            self.assertIn(name, head)
        code = re.sub(r"/-.*?-/", "", flq_TEXT, flags=re.S)
        for word in ("sorry", "native_decide", "axiom", "theorem", "lemma", "example", "by"):
            self.assertIsNone(re.search(r"\b%s\b" % word, code), word)
        self.assertEqual(flq_TEXT.count("deriving DecidableEq, Repr"),
                         flq_TEXT.count("\ninductive ") + flq_TEXT.count("\nstructure "))

    def test_root_imports_it(self):
        root = (flq_REPO / "fsm" / "FleetKitFsm.lean").read_text()
        self.assertIn("import FleetKitFsm.LaunchQueue", root)


if __name__ == "__main__":
    unittest.main()
