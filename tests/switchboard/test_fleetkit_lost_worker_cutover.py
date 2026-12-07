"""bin/lost_worker.py: the functions fk-t59 extracted delegate to fleetkit.switchboard.lost_worker; those still holding a `_legacy_` body fall back to it,
the part-h2 names (LWC_GONE) delegate directly and fail loudly."""
from __future__ import annotations

import copy
import importlib.util
import io
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import lost_worker as lwc_mine  # noqa: E402

LWC_ROOT = Path(__file__).resolve().parents[2]
LWC_PURE = ("_clean", "_name", "_note_slow", "_is_slow_line", "_num", "_valid_record", "_table", "_is_text", "_c_offsets", "_c_new", "_c_slow",
            "_c_outage", "_c_gap", "_c_num", "_c_flag", "_c_never", "_sanitize", "_reaper", "_recent", "_longest_slow", "_ask_of", "_iso",
            "text_of", "stopped_cleanly")
LWC_GONE = ("_c_gap", "_c_num", "_c_flag", "_c_never", "_sanitize", "_reaper", "_recent", "_longest_slow", "_ask_of", "_iso", "text_of", "stopped_cleanly")
LWC_LOSS = {"kind": "local_worker", "name": "widget-api\x00-1", "ask": "#2", "at": 1700000000, "line": "gone\nnow", "lane": "widget-lane"}


def lwc_module():
    spec = importlib.util.spec_from_file_location("lwc_lost_worker_under_test", str(LWC_ROOT / "bin" / "lost_worker.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def lwc_outcome(fn, *args):
    try:
        return ("ok", fn(*args))
    except Exception as exc:
        return ("raise", type(exc).__name__, str(exc))


class LwcBroken:
    """A fleetkit stand-in whose every function fails."""
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)

        def boom(*args):
            raise RuntimeError("planted")
        return boom


class LwcDelegates(unittest.TestCase):
    def setUp(self):
        self.lw = lwc_module()
        self.lw._FLEETKIT_LOST_WORKER[:] = []

    def test_every_extracted_function_has_a_wrapper_and_a_legacy_body(self):
        for name in LWC_PURE:
            self.assertTrue(callable(getattr(self.lw, name)), name)
            self.assertEqual(callable(getattr(self.lw, "_legacy_" + name, None)), name not in LWC_GONE, name)
            self.assertTrue(hasattr(lwc_mine, name), name)

    def test_the_module_resolves_and_answers_like_legacy(self):
        self.assertIs(self.lw._fleetkit_lost_worker(), sys.modules["fleetkit.switchboard.lost_worker"])
        self.assertEqual(self.lw.text_of(LWC_LOSS, 2), lwc_mine.text_of(LWC_LOSS, 2))
        self.assertIn("repeat: 2 earlier lost worker(s) of this ask", self.lw.text_of(LWC_LOSS, 2))
        self.assertEqual(self.lw.text_of(LWC_LOSS, 0), lwc_mine.text_of(LWC_LOSS, 0))
        self.assertEqual(self.lw._clean("a\tb" * 100, 20), self.lw._legacy__clean("a\tb" * 100, 20))
        self.assertEqual(self.lw._iso(1700000000), "2023-11-14T22:13:20Z")

    def test_every_wrapper_reaches_fleetkit(self):
        seen = []

        class Spy:
            def __getattr__(self, name):
                def call(*args):
                    seen.append(name)
                    return "spy"
                return call
        self.lw._FLEETKIT_LOST_WORKER[:] = [Spy()]
        for name in LWC_PURE:
            argc = getattr(lwc_mine, name).__code__.co_argcount
            self.assertEqual(getattr(self.lw, name)(*([{}] * argc)), "spy", name)
        self.assertEqual(sorted(seen), sorted(LWC_PURE))

    def test_the_wrapper_calls_fleetkit(self):
        calls = []

        class Fake:
            @staticmethod
            def stopped_cleanly(state, loss):
                calls.append((state, loss))
                return "fake"
        self.lw._FLEETKIT_LOST_WORKER[:] = [Fake]
        self.assertEqual(self.lw.stopped_cleanly({}, LWC_LOSS), "fake")
        self.assertEqual(len(calls), 1)

    def test_a_state_changing_function_changes_the_callers_dict(self):
        item = {"runtime_id": "reaper", "action": "slow-reap-pass", "reason": "the pass took 90 seconds (limit 60)"}
        mine, theirs = {}, {}
        self.lw._note_slow(mine, item, 1700000000)
        self.lw._legacy__note_slow(theirs, item, 1700000000)
        self.assertEqual(mine, theirs)
        self.assertTrue(mine["slow"])


class LwcFallsBack(unittest.TestCase):
    def setUp(self):
        self.lw = lwc_module()

    def test_absent_fleetkit_answers_from_legacy_silently(self):
        self.lw._FLEETKIT_LOST_WORKER[:] = [None]
        err = io.StringIO()
        with redirect_stderr(err):
            got = self.lw._clean("a\tb", 20)
        self.assertEqual(got, self.lw._legacy__clean("a\tb", 20))
        self.assertEqual(err.getvalue(), "")

    def test_every_fleetkit_failure_is_said_and_legacy_answers(self):
        self.lw._FLEETKIT_LOST_WORKER[:] = [LwcBroken()]
        err = io.StringIO()
        with redirect_stderr(err):
            first = self.lw._clean("a\tb", 20)
            second = self.lw._clean("a\tb", 20)
        self.assertEqual(first, self.lw._legacy__clean("a\tb", 20))
        self.assertEqual(second, first)
        self.assertEqual(err.getvalue().count("fleetkit _clean failed"), 2)

    def test_a_missing_fleetkit_function_falls_back(self):
        self.lw._FLEETKIT_LOST_WORKER[:] = [type("Empty", (), {})]
        self.assertEqual(self.lw._clean("a\tb", 20), "a b")

    def test_a_failed_state_change_leaves_the_legacy_a_clean_state(self):
        class Partial:
            @staticmethod
            def _note_slow(state, item, ts):
                state.clear()
                state["half"] = True
                raise RuntimeError("planted")
        self.lw._FLEETKIT_LOST_WORKER[:] = [Partial]
        state = {"slow_bad": 5, "junk": 1}
        with redirect_stderr(io.StringIO()):
            self.lw._note_slow(state, {"runtime_id": "reaper", "action": "slow-reap-pass", "reason": "odd"}, 9)
        self.assertEqual(state, {"slow_bad": 9, "junk": 1})


    # The part-h2 names have no legacy body: a missing fleetkit fails loudly, a failure keeps the exception type in the message.
    def test_no_legacy_body_is_left(self):
        for name in LWC_GONE:
            self.assertFalse(hasattr(self.lw, "_legacy_" + name), name)

    def test_absent_fleetkit_fails_loudly(self):
        self.lw._FLEETKIT_LOST_WORKER[:] = [None]
        for name in LWC_GONE:
            argc = getattr(lwc_mine, name).__code__.co_argcount
            with self.assertRaises(RuntimeError, msg=name) as ctx:
                getattr(self.lw, name)(*([{}] * argc))
            self.assertIn("not importable", str(ctx.exception))

    def test_a_call_time_failure_keeps_the_exception_type(self):
        self.lw._FLEETKIT_LOST_WORKER[:] = [lwc_mine]
        with self.assertRaises(RuntimeError) as ctx:
            self.lw.text_of({}, 0)
        self.assertIn("KeyError", str(ctx.exception))
        self.assertIn("text_of", str(ctx.exception))

    def test_a_failing_fleetkit_is_not_answered_from_anywhere_else(self):
        self.lw._FLEETKIT_LOST_WORKER[:] = [LwcBroken()]
        with self.assertRaises(RuntimeError) as ctx:
            self.lw._reaper({}, 5)
        self.assertIn("planted", str(ctx.exception))

    def test_an_import_failure_other_than_absence_is_said(self):
        self.lw._FLEETKIT_LOST_WORKER[:] = []
        real = __builtins__["__import__"] if isinstance(__builtins__, dict) else __builtins__.__import__

        def refuse(name, *a, **k):
            if name.startswith("fleetkit.switchboard.lost_worker"):
                raise ImportError("planted")
            return real(name, *a, **k)
        err = io.StringIO()
        import builtins
        builtins.__import__ = refuse
        try:
            with redirect_stderr(err):
                self.assertIsNone(self.lw._fleetkit_lost_worker())
        finally:
            builtins.__import__ = real
        self.assertIn("did not import", err.getvalue())


if __name__ == "__main__":
    unittest.main()
