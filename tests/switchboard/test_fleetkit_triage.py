"""fleetkit.switchboard.triage: the answers equal tests/switchboard/golden/triage.json (generated from the legacy bodies before they were
deleted in Phase 3: `tools/golden-triage`, at commit 29065717), and the daemon's public names delegate to fleetkit and fail loudly."""
from __future__ import annotations

import ast
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import triage as tr_mine  # noqa: E402

TR_ROOT = Path(__file__).resolve().parents[2]
TR_GOLDEN = json.loads((TR_ROOT / "tests" / "switchboard" / "golden" / "triage.json").read_text())
TR_FUNCS = ("parked_line_count", "parked_until", "triage_says_reviewed", "triage_names_owner", "triage_owner_name", "triage_digest_text")
TR_WRAP = ("_FLEETKIT_TRIAGE", "_fleetkit_triage", "_via_fleetkit_triage") + TR_FUNCS


def tr_pick(path, names):
    text = path.read_text()
    found = {}
    for node in ast.parse(text).body:
        name = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name in names and name not in found:
            found[name] = ast.get_source_segment(text, node)
    return found


def tr_namespace(names, fake_path=None):
    ns = {"__file__": fake_path or str(TR_ROOT / "bin" / "switchboard" / "triage.py")}
    sources = tr_pick(TR_ROOT / "bin" / "switchboard" / "triage.py", names)
    for name in names:
        assert name in sources, name
        exec(compile(sources[name], name, "exec"), ns)
    return ns


def tr_outcome(fn, *args):
    try:
        return ["ok", fn(*args)]
    except Exception as exc:
        return ["raise", type(exc).__name__, str(exc)]


class TrState:
    def __init__(self, reasons):
        self.reasons = reasons


def tr_digest_args(row):
    reasons = {tuple(k): v for k, v in row["reasons"]}
    return (TrState(reasons), row["total"], [tuple(x) for x in row["shown"]], tuple(row["kinds"]), row["other"], tuple(row["invalid"]))


class TrGolden(unittest.TestCase):
    """The fleetkit functions answer what the legacy bodies answered."""

    def check(self, fn, row, *args):
        self.assertEqual(json.loads(json.dumps(tr_outcome(fn, *args))), row["answer"], (fn.__name__, args))

    def test_parked_functions_equal_golden(self):
        for row in TR_GOLDEN["parked"]:
            self.check(getattr(tr_mine, row["fn"]), row, row["body"], row["labels"])

    def test_owner_functions_equal_golden(self):
        for row in TR_GOLDEN["owner"]:
            self.check(getattr(tr_mine, row["fn"]), row, row["body"])

    def test_reviewed_equals_golden(self):
        for row in TR_GOLDEN["reviewed"]:
            self.check(tr_mine.triage_says_reviewed, row, row["text"])

    def test_digest_text_equals_golden(self):
        for row in TR_GOLDEN["digest"]:
            self.check(tr_mine.triage_digest_text, row, *tr_digest_args(row))

    def test_golden_is_not_empty_and_has_failures_and_answers(self):
        self.assertTrue(all(TR_GOLDEN[k] for k in ("parked", "owner", "reviewed", "digest")))
        kinds = {row["answer"][0] for row in TR_GOLDEN["digest"]}
        self.assertEqual(kinds, {"ok", "raise"})

    def test_parked_until_reads_a_day_through_its_end(self):
        self.assertEqual(tr_mine.parked_until("Parked until: 1970-01-02", ["a:parked"]), 2 * 86400.0)
        self.assertIsNone(tr_mine.parked_until("Parked until: 1970-01-02", []))

    def test_owner_answers(self):
        self.assertEqual(tr_mine.triage_owner_name("Owner: bob smith"), "bob")
        self.assertIsNone(tr_mine.triage_owner_name("Owner: TBD"))
        self.assertTrue(tr_mine.triage_names_owner("owned by alice"))
        self.assertFalse(tr_mine.triage_names_owner("`Owner: alice`"))
        self.assertFalse(tr_mine.triage_says_reviewed("not approved"))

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
        self.ns = tr_namespace(TR_WRAP)

    def test_the_public_names_equal_golden(self):
        self.assertEqual(self.ns["_fleetkit_triage"]().__name__, "fleetkit.switchboard.triage")
        for row in TR_GOLDEN["owner"]:
            self.assertEqual(json.loads(json.dumps(tr_outcome(self.ns[row["fn"]], row["body"]))), row["answer"])
        for row in TR_GOLDEN["parked"]:
            self.assertEqual(json.loads(json.dumps(tr_outcome(self.ns[row["fn"]], row["body"], row["labels"]))), row["answer"])
        for row in TR_GOLDEN["reviewed"]:
            self.assertEqual(json.loads(json.dumps(tr_outcome(self.ns["triage_says_reviewed"], row["text"]))), row["answer"])
        for row in TR_GOLDEN["digest"]:
            self.assertEqual(json.loads(json.dumps(tr_outcome(self.ns["triage_digest_text"], *tr_digest_args(row)))), row["answer"])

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

    def test_a_fleetkit_failure_propagates_unchanged(self):
        class Broken:
            @staticmethod
            def triage_owner_name(body):
                raise RuntimeError("boom")
        self.ns["_FLEETKIT_TRIAGE"][:] = [Broken]
        with self.assertRaises(RuntimeError) as cm:
            self.ns["triage_owner_name"]("Owner: bob")
        self.assertEqual(str(cm.exception), "boom")

    def test_a_bad_argument_raises_what_the_legacy_raised(self):
        got = tr_outcome(self.ns["triage_digest_text"], TrState({}), 1, [("T3", "r#1")], ("T99",), 0, ())
        self.assertEqual(got[:2], ["raise", "KeyError"])

    def test_a_missing_fleetkit_directory_fails_loudly_and_says_so(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "bin" / "switchboard").mkdir(parents=True)
            ns = tr_namespace(TR_WRAP, str(Path(tmp) / "bin" / "switchboard" / "triage.py"))
            saved = {k: v for k, v in sys.modules.items() if k == "fleetkit" or k.startswith("fleetkit.")}
            for k in saved:
                del sys.modules[k]
            saved_path = list(sys.path)
            sys.path[:] = [p for p in sys.path if not (Path(p) / "fleetkit").is_dir()]
            try:
                with self.assertRaises(ImportError) as cm:
                    ns["triage_says_reviewed"]("approved")
            finally:
                sys.path[:] = saved_path
                sys.modules.update(saved)
        self.assertIn("fleetkit/ directory is missing", str(cm.exception))
        self.assertIn("ModuleNotFoundError", str(cm.exception))

    def test_another_import_failure_is_not_called_a_missing_directory(self):
        import builtins
        real = builtins.__import__

        def broken(name, *a, **k):
            if name == "fleetkit.switchboard.triage":
                raise SyntaxError("bad syntax in a fleetkit module")
            return real(name, *a, **k)
        builtins.__import__ = broken
        try:
            with self.assertRaises(ImportError) as cm:
                tr_namespace(TR_WRAP)["triage_says_reviewed"]("approved")
        finally:
            builtins.__import__ = real
        self.assertIn("SyntaxError: bad syntax in a fleetkit module", str(cm.exception))
        self.assertNotIn("directory is missing", str(cm.exception))

    def test_the_real_part_has_no_legacy_bodies(self):
        text = (TR_ROOT / "bin" / "switchboard" / "triage.py").read_text()
        self.assertNotIn("_legacy_", text)
        for name in TR_FUNCS:
            self.assertRegex(text, r"(?m)^def %s\(" % name)
        self.assertIn("fleetkit.switchboard.triage", text)


if __name__ == "__main__":
    unittest.main()
