"""fleetkit.switchboard.triage: parity with bin/switchboard/triage.py (parsed with ast, never imported), and the cutover wrappers."""
from __future__ import annotations

import ast
import io
import re
import sys
import unittest
from contextlib import redirect_stderr
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import triage as tr_mine  # noqa: E402

TR_ROOT = Path(__file__).resolve().parents[2]
TR_CONSTS = ("TRIAGE_OWNER_RE", "TRIAGE_OWNER_PLACEHOLDER_RE", "TRIAGE_NOT_APPROVING_RE", "PARKED_UNTIL_RE", "TRIAGE_REVIEW_RE", "TRIAGE_KINDS")
TR_FUNCS = ("parked_line_count", "parked_until", "triage_says_reviewed", "triage_names_owner", "triage_owner_name", "triage_digest_text")
TR_WRAP = ("_FLEETKIT_TRIAGE", "_fleetkit_triage", "_via_fleetkit_triage") + TR_FUNCS + tuple("_legacy_" + n for n in TR_FUNCS)
TR_BODIES = (None, 5, "", "plain", "Owner: bob", "owner: TBD", "- **Owner**: @alice smith", "owned by none\nOwner: carol", "`Owner: bob`", "> Owner: bob",
             "```\nOwner: bob\n```\nOwned by: ?", "Owner: _x_", "Owner: ...", "Parked until: 2031-05-06", "Parked until: 2031-05-06\r\nx",
             "Parked until: 2031-13-40", "Parked until: 2031-05-06\nParked until: 2031-05-07", "`Parked until: 2031-05-06`", "Parked until: 20310506")
TR_LABELS = (None, (), ["acme:parked"], {"acme:parked", "x"}, ["parked"], [5, "u:parked"], ["acme:parked:no"])
TR_TEXTS = (None, 5, "", "approved", "LGTM", "not approved", "not yet lgtm", "Review of abc1234", "changes requested", "needs changes, otherwise approved", "request changes")


def tr_pick(path, names):
    text = path.read_text()
    found = {}
    for node in ast.parse(text).body:
        name = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name in names and name not in found:
            found[name] = ast.get_source_segment(text, node)
    return found


def tr_namespace(names):
    ns = {"re": re, "datetime": datetime, "timezone": timezone, "__file__": str(TR_ROOT / "bin" / "fleet-switchboard")}
    sources = tr_pick(TR_ROOT / "bin" / "switchboard" / "sweep.py", ("SWEEP_QUOTED_RE",))
    sources.update(tr_pick(TR_ROOT / "bin" / "switchboard" / "triage.py", names))
    exec(compile(sources["SWEEP_QUOTED_RE"], "SWEEP_QUOTED_RE", "exec"), ns)
    for name in names:
        assert name in sources, name
        exec(compile(sources[name], name, "exec"), ns)
    return ns


def tr_outcome(fn, *args):
    try:
        return ("ok", fn(*args))
    except Exception as exc:
        return ("raise", type(exc).__name__, str(exc))


class TrState:
    def __init__(self, reasons):
        self.reasons = reasons


class TrParity(unittest.TestCase):
    def setUp(self):
        self.ns = tr_namespace(TR_CONSTS + tuple("_legacy_" + n for n in TR_FUNCS))

    def test_constants_equal_the_daemons(self):
        for name in TR_CONSTS:
            legacy, mine = self.ns[name], getattr(tr_mine, name)
            if hasattr(legacy, "pattern"):
                self.assertEqual((legacy.pattern, legacy.flags), (mine.pattern, mine.flags), name)
            else:
                self.assertEqual(legacy, mine, name)
        self.assertEqual(self.ns["SWEEP_QUOTED_RE"].pattern, tr_mine.SWEEP_QUOTED_RE.pattern)

    def test_parked_functions_equal_legacy(self):
        for name in ("parked_line_count", "parked_until"):
            for body in TR_BODIES:
                for labels in TR_LABELS:
                    self.assertEqual(tr_outcome(self.ns["_legacy_" + name], body, labels), tr_outcome(getattr(tr_mine, name), body, labels), (name, body, labels))

    def test_parked_until_reads_a_day_through_its_end(self):
        got = tr_mine.parked_until("Parked until: 1970-01-02", ["a:parked"])
        self.assertEqual(got, 2 * 86400.0)
        self.assertIsNone(tr_mine.parked_until("Parked until: 1970-01-02", []))

    def test_owner_and_review_functions_equal_legacy(self):
        for name in ("triage_names_owner", "triage_owner_name"):
            for body in TR_BODIES:
                self.assertEqual(tr_outcome(self.ns["_legacy_" + name], body), tr_outcome(getattr(tr_mine, name), body), (name, body))
        for text in TR_TEXTS:
            self.assertEqual(tr_outcome(self.ns["_legacy_triage_says_reviewed"], text), tr_outcome(tr_mine.triage_says_reviewed, text), text)

    def test_owner_answers(self):
        self.assertEqual(tr_mine.triage_owner_name("Owner: bob smith"), "bob")
        self.assertIsNone(tr_mine.triage_owner_name("Owner: TBD"))
        self.assertTrue(tr_mine.triage_names_owner("owned by alice"))
        self.assertFalse(tr_mine.triage_names_owner("`Owner: alice`"))
        self.assertFalse(tr_mine.triage_says_reviewed("not approved"))

    def test_digest_text_equals_legacy(self):
        reasons = {("T3", "acme/api#2"): "awaiting-live expired"}
        shown_sets = ([], [("T3", "acme/api#2")], [("T3", "acme/api#2"), ("T1", "acme/api#3")], [("T9", "acme/api#4")])
        for shown in shown_sets:
            for total in (0, 1, 2, 7):
                for kinds in ((), ("T3",), ("T1", "T3", "OO")):
                    for other in (0, 2):
                        for invalid in ((), ("acme/api#9",), ("a#1", "b#2")):
                            args = (TrState(reasons), total, shown, kinds, other, invalid)
                            self.assertEqual(tr_outcome(self.ns["_legacy_triage_digest_text"], *args), tr_outcome(tr_mine.triage_digest_text, *args), args)

    def test_digest_text_failures_are_the_same(self):
        args = (TrState({}), 1, [("T3", "r#1")], ("T99",), 0, ())
        got = tr_outcome(tr_mine.triage_digest_text, *args)
        self.assertEqual(got, tr_outcome(self.ns["_legacy_triage_digest_text"], *args))
        self.assertEqual(got[:2], ("raise", "KeyError"))

    def test_digest_text_words(self):
        text = tr_mine.triage_digest_text(TrState({}), 3, [("T3", "acme/api#2")], ("T3",), 1, ())
        self.assertIn("3 findings", text)
        self.assertIn("(+2 more)", text)
        self.assertIn("T3 = no next step", text)
        self.assertIn("1 other-owner flag(s)", text)

    def test_no_io_or_clock_in_the_module(self):
        text = (TR_ROOT / "fleetkit" / "switchboard" / "triage.py").read_text()
        for bad in ("import os", "import subprocess", "import time", "open(", "import socket", ".now(", "environ"):
            self.assertNotIn(bad, text)


class TrCutover(unittest.TestCase):
    def setUp(self):
        self.ns = tr_namespace(TR_CONSTS + TR_WRAP)

    def test_delegates_and_equals_legacy_when_fleetkit_imports(self):
        self.assertEqual(self.ns["_fleetkit_triage"]().__name__, "fleetkit.switchboard.triage")
        for body in TR_BODIES:
            for name in ("triage_names_owner", "triage_owner_name"):
                self.assertEqual(tr_outcome(self.ns["_legacy_" + name], body), tr_outcome(self.ns[name], body), (name, body))
            for labels in TR_LABELS:
                self.assertEqual(tr_outcome(self.ns["_legacy_parked_until"], body, labels), tr_outcome(self.ns["parked_until"], body, labels))
        for text in TR_TEXTS:
            self.assertEqual(tr_outcome(self.ns["_legacy_triage_says_reviewed"], text), tr_outcome(self.ns["triage_says_reviewed"], text))

    def test_the_wrapper_calls_fleetkit(self):
        seen = []

        class Fake:
            @staticmethod
            def triage_says_reviewed(text):
                seen.append(text)
                return "from fleetkit"
        self.ns["_FLEETKIT_TRIAGE"][:] = [Fake]
        self.assertEqual(self.ns["triage_says_reviewed"]("approved"), "from fleetkit")
        self.assertEqual(seen, ["approved"])

    def test_absent_fleetkit_answers_from_legacy_silently(self):
        self.ns["_FLEETKIT_TRIAGE"][:] = [None]
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertTrue(self.ns["triage_says_reviewed"]("approved"))
            self.assertEqual(self.ns["triage_owner_name"]("Owner: bob"), "bob")
        self.assertEqual(err.getvalue(), "")

    def test_each_fleetkit_failure_is_said_and_legacy_answers(self):
        class Broken:
            @staticmethod
            def triage_owner_name(body):
                raise RuntimeError("boom")
        self.ns["_FLEETKIT_TRIAGE"][:] = [Broken]
        err = io.StringIO()
        with redirect_stderr(err):
            for _ in range(3):
                self.assertEqual(self.ns["triage_owner_name"]("Owner: bob"), "bob")
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn("triage_owner_name failed", lines[0])
        self.assertIn("boom", lines[0])

    def test_a_bad_argument_raises_what_the_legacy_raises(self):
        err = io.StringIO()
        with redirect_stderr(err):
            got = tr_outcome(self.ns["triage_digest_text"], TrState({}), 1, [("T3", "r#1")], ("T99",), 0, ())
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(got[:2], ("raise", "KeyError"))

    def test_the_real_part_keeps_the_legacy_bodies_and_the_wrappers(self):
        text = (TR_ROOT / "bin" / "switchboard" / "triage.py").read_text()
        for name in TR_FUNCS:
            self.assertRegex(text, r"(?m)^def _legacy_%s\(" % name)
            self.assertRegex(text, r"(?m)^def %s\(" % name)
        self.assertIn("fleetkit.switchboard.triage", text)


if __name__ == "__main__":
    unittest.main()
