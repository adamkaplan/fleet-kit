"""#1102: a worker's turns are read as tool turns and errors, not blank lines. Run: python3 -m unittest tests.test_worker_turns"""
import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bin"))
import cloud_retired as wt  # noqa: E402

spec = importlib.util.spec_from_file_location("launcher_worker", ROOT / "cloud" / "launcher" / "cloud_worker.py")
launcher = importlib.util.module_from_spec(spec)
sys.modules["launcher_worker"] = launcher
spec.loader.exec_module(launcher)
SCRUB = launcher.scrub
CANARY = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"


def tool(name, **args):
    return {"type": "tool", "tool": name, "state": {"input": args}}


class TestTurns(unittest.TestCase):
    def test_tool_only_turn_shows_tool_name_and_summary(self):
        out = wt.turn_text({"type": "assistant", "parts": [tool("bash", command="ls -la"), tool("read", path="a.txt")]}, SCRUB)
        self.assertEqual(len(out.splitlines()), 2)
        self.assertIn("tool bash", out)
        self.assertIn("ls -la", out)
        self.assertIn("tool read", out)

    def test_text_turn_shows_its_text(self):
        self.assertEqual(wt.turn_text({"type": "assistant", "text": "hello"}, SCRUB), "hello")

    def test_failed_turn_shows_error_name_and_status(self):
        out = wt.turn_text({"type": "assistant", "error": {"name": "APIError", "data": {"statusCode": 429}}}, SCRUB)
        self.assertIn("APIError", out)
        self.assertIn("429", out)

    def test_mixed_turn_shows_text_only_when_present(self):
        out = wt.turn_text({"type": "assistant", "parts": [{"type": "text", "text": "doing it"}, tool("bash", command="x")]}, SCRUB)
        self.assertIn("doing it", out)

    def test_empty_turn_is_empty(self):
        self.assertEqual(wt.turn_text({"type": "assistant", "parts": []}, SCRUB), "")

    def test_argument_summary_is_bounded(self):
        out = wt.turn_text({"parts": [tool("bash", command="word " * 500)]}, SCRUB)
        self.assertLessEqual(len(out), len("tool bash ") + wt.TURN_SUMMARY_MAX + 1)

    def test_canary_token_in_arguments_is_not_printed(self):
        out = wt.turn_text({"parts": [tool("bash", command="curl -H 'Authorization: Bearer %s' x" % CANARY)]}, SCRUB)
        self.assertNotIn(CANARY, out)
        self.assertNotIn(CANARY[:12], out)

    def test_an_unscrubbed_printer_would_fail_the_canary(self):
        out = wt.turn_text({"parts": [tool("bash", command=CANARY)]}, lambda text, known, limit: text[:limit])   # the mutant: no scrub
        self.assertIn(CANARY, out)

    def test_summary_line(self):
        messages = [{"type": "assistant", "parts": [tool("bash", command="a")], "time": {"created": 2}},
                    {"type": "assistant", "error": {"name": "APIError", "data": {"statusCode": 429}}, "time": {"created": 3}},
                    {"type": "user", "text": "go", "time": {"created": 1}}]
        line = wt.summary_line(messages, SCRUB)
        for part in ("turns=2", "tools=1", "last_tool=bash", "last_error=APIError/429", "last_activity=3"):
            self.assertIn(part, line)


def _failed(**err):
    return {"role": "assistant", "error": dict({"name": "APIError", "statusCode": 200}, **err)}


class TestErrorDetail(unittest.TestCase):
    def test_message(self):
        self.assertEqual(wt.turn_text(_failed(message="model overloaded, retry later"), SCRUB), "error APIError 200: model overloaded, retry later")

    def test_data_message_only(self):
        self.assertEqual(wt.turn_text(_failed(data={"message": "from data"}), SCRUB), "error APIError 200: from data")

    def test_message_wins(self):
        self.assertIn(": top", wt.turn_text(_failed(message="top", data={"message": "deep"}), SCRUB))

    def test_no_detail_is_the_old_line(self):
        self.assertEqual(wt.turn_text(_failed(), SCRUB), "error APIError 200")

    def test_long_detail_is_one_bounded_line(self):
        out = wt.turn_text(_failed(message=("word\n\t" * 100)), SCRUB)
        self.assertEqual(len(out.splitlines()), 1)
        self.assertNotIn("\t", out)
        detail = out.split(": ", 1)[1]
        self.assertLessEqual(len(detail), wt.ERROR_DETAIL_MAX)
        self.assertGreater(len(detail), 100)

    def test_secret_is_scrubbed(self):
        out = wt.turn_text(_failed(message="bad token " + CANARY), SCRUB)
        self.assertNotIn(CANARY, out)

    def test_odd_shapes_never_raise(self):
        for msg in ({"error": {"name": "E", "message": 5}}, {"error": {"message": ["x"], "data": "s"}},
                    {"error": "boom"}, {"error": {"data": {"message": None}}}, {"error": {}}, {}):
            self.assertEqual(wt.error_detail(msg, SCRUB), "")
            self.assertNotIn(":", wt.turn_text(msg, SCRUB))

    def test_response_body_not_read(self):
        out = wt.turn_text(_failed(responseBody="secret body"), SCRUB)
        self.assertNotIn("secret body", out)
        self.assertEqual(out, "error APIError 200")

    def test_summary_line_unchanged_by_detail(self):
        a = wt.summary_line([_failed()], SCRUB)
        b = wt.summary_line([_failed(message="why")], SCRUB)
        self.assertEqual(a, b)
        self.assertIn("last_error=APIError/200", a)

    def test_text_turn_has_no_error_line(self):
        m = _failed(message="why")
        m["text"] = "hello"
        self.assertEqual(wt.turn_text(m, SCRUB), "hello")
