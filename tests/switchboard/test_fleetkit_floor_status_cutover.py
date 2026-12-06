"""bin/floor_status.py: the pure functions delegate to fleetkit.floor.status and fall back to their `_legacy_` bodies."""
from __future__ import annotations

import importlib.util
import io
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

FSC_ROOT = Path(__file__).resolve().parents[2]
FSC_PURE = ("session_rows", "format_status_rows", "format_findings", "format_console", "session_path")
FSC_ANSWER = {"sessions": [{"session_id": "ses_example1", "repo": "acme-org/widget-service", "ref": "swarm/x", "state": "landed", "rounds": 2,
                            "landed_sha": "a" * 40, "reason": "ok\nfine"}, "junk"]}


def fsc_module():
    spec = importlib.util.spec_from_file_location("fsc_floor_status_under_test", str(FSC_ROOT / "bin" / "floor_status.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def fsc_outcome(fn, *args):
    try:
        return ("ok", fn(*args))
    except Exception as exc:
        return ("raise", type(exc).__name__, str(exc))


class FscBroken:
    """A fleetkit stand-in whose every function fails."""
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)

        def boom(*args):
            raise RuntimeError("planted")
        return boom


class FscDelegates(unittest.TestCase):
    def setUp(self):
        self.fs = fsc_module()
        self.fs._FLEETKIT_FLOOR_STATUS[:] = []

    def test_every_function_has_a_wrapper_and_a_legacy_body(self):
        for name in FSC_PURE:
            self.assertTrue(callable(getattr(self.fs, name)), name)
            self.assertTrue(callable(getattr(self.fs, "_legacy_" + name)), name)

    def test_the_module_resolves_once_and_answers_like_legacy(self):
        self.assertIs(self.fs._fleetkit_floor_status(), sys.modules["fleetkit.floor.status"])
        for name, args in (("session_rows", (FSC_ANSWER, "acme-org/widget-service")), ("format_status_rows", (FSC_ANSWER,)),
                           ("format_findings", ({"findings": ["a", "b"]},)), ("format_console", ({"text": "x"},)),
                           ("session_path", ("ses_example1", "/findings"))):
            self.assertEqual(getattr(self.fs, name)(*args), getattr(self.fs, "_legacy_" + name)(*args), name)

    def test_the_daemons_error_class_and_message_are_kept(self):
        for fn, args in ((self.fs.session_rows, ({},)), (self.fs.session_path, ("a/b",)), (self.fs.session_path, ("",))):
            got = fsc_outcome(fn, *args)
            self.assertEqual(got[:2], ("raise", "FloorStatusError"))
            with self.assertRaises(self.fs.FloorStatusError):
                fn(*args)


class FscFallsBack(unittest.TestCase):
    def setUp(self):
        self.fs = fsc_module()

    def test_an_absent_module_gives_the_legacy_answer_silently(self):
        self.fs._FLEETKIT_FLOOR_STATUS[:] = [None]
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(self.fs.format_findings({"findings": "x"}), "x")
        self.assertEqual(err.getvalue(), "")

    def test_a_failing_fleetkit_writes_one_line_per_call_and_legacy_answers(self):
        self.fs._FLEETKIT_FLOOR_STATUS[:] = [FscBroken()]
        for name, args in (("session_rows", (FSC_ANSWER,)), ("format_status_rows", (FSC_ANSWER,)), ("format_console", ({"console": "c"},)),
                           ("session_path", ("ses_example1",))):
            err = io.StringIO()
            with redirect_stderr(err):
                got = getattr(self.fs, name)(*args)
            self.assertEqual(got, getattr(self.fs, "_legacy_" + name)(*args), name)
            self.assertEqual(len(err.getvalue().splitlines()), 1, name)
            self.assertIn(name, err.getvalue())

    def test_a_failure_with_a_broken_stderr_never_raises(self):
        self.fs._FLEETKIT_FLOOR_STATUS[:] = [FscBroken()]
        old = sys.stderr
        sys.stderr = None
        try:
            self.assertEqual(self.fs.format_findings({}), "no findings")
        finally:
            sys.stderr = old

    def test_a_missing_attribute_falls_back(self):
        self.fs._FLEETKIT_FLOOR_STATUS[:] = [object()]
        self.assertEqual(self.fs.session_path("ses_example1"), self.fs._legacy_session_path("ses_example1"))

    def test_the_legacy_bodies_do_not_call_the_wrappers(self):
        self.fs._FLEETKIT_FLOOR_STATUS[:] = [FscBroken()]
        err = io.StringIO()
        with redirect_stderr(err):
            self.fs._legacy_format_status_rows(FSC_ANSWER)
        self.assertEqual(err.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
