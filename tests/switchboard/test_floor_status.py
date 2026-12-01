"""floor status / floor findings: rows, the --repo filter, an empty list, findings, a bad id, HTTP errors, a 404."""
import importlib.util
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("floor_status", REPO / "bin" / "floor_status.py")
fs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fs)


class HttpFail(Exception):
    def __init__(self, status, text):
        super().__init__(text)
        self.status = status


SESSIONS = {"sessions": [
    {"name": "widget-1", "repo": "acme-org/widget-service", "state": "running", "round": 2, "rc": None, "landed_sha": None, "reason": "waiting\nfor checks"},
    {"name": "widget-2", "repo": "acme-org/other", "state": "done", "round": 1, "rc": 0, "landed_sha": "abc1234", "reason": "landed"}]}


def fake(answer=None, error=None):
    calls = []

    def get(path):
        calls.append(path)
        if error:
            raise error
        return answer
    get.calls = calls
    return get


def run(args, get):
    lines, errors = [], []
    out = lambda text, err=False: (errors if err else lines).append(text)
    code = fs.status(get, args[2] if len(args) > 2 else None, out) if args[0] == "status" else fs.findings(get, args[1], out)
    return code, lines, errors


class TestFloorStatus(unittest.TestCase):
    def test_rows(self):
        get = fake(SESSIONS)
        code, lines, _ = run(["status"], get)
        self.assertEqual((code, get.calls), (0, ["/v1/floor/sessions"]))
        self.assertEqual(len(lines), 2)
        for word in ("widget-1", "running", "round=2", "waiting for checks"):
            self.assertIn(word, lines[0])
        self.assertIn("sha=abc1234", lines[1])

    def test_live_controller_shape(self):
        answer = {"sessions": [
            {"session_id": "ses_example1", "repo": "acme-org/widget-service", "ref": "main", "mode": "author", "state": "running", "round_num": 2,
             "candidate_sha": "cand111", "landed_sha": None, "updated_at": "2025-01-01T00:00:00Z"},
            {"session_id": "ses_example2", "repo": "acme-org/widget-service", "ref": "fix", "mode": "author", "state": "landed", "round_num": 3,
             "candidate_sha": "cand222", "landed_sha": "land222", "updated_at": "2025-01-02T00:00:00Z"}]}
        lines = fs.format_status_rows(answer)
        self.assertEqual(len(lines), 2)
        for line, parts in zip(lines, (("ses_example1", "main", "running", "round=2", "sha=cand111"), ("ses_example2", "fix", "landed", "round=3", "sha=land222"))):
            for part in parts + ("acme-org/widget-service",):
                self.assertIn(part, line)
            for col in line.split("  ")[:5]:
                self.assertNotEqual(col, "-")
        live = fs.live_sessions(lambda path: answer)
        self.assertEqual(sorted(live), ["ses_example1", "ses_example2"])
        one = live["ses_example1"]
        self.assertEqual((one["branch"], one["rounds"], one["repo"], one["mode"], one["state"], one["worker"], one["busy"], one["started_at"]),
                         ("main", 2, "acme-org/widget-service", "author", "running", "ses_example1", True, "2025-01-01T00:00:00Z"))
        self.assertFalse(live["ses_example2"]["busy"])

    def test_repo_filter(self):
        _, lines, _ = run(["status", "--repo", "acme-org/other"], fake(SESSIONS))
        self.assertEqual(len(lines), 1)
        self.assertIn("widget-2", lines[0])

    def test_empty(self):
        code, lines, _ = run(["status"], fake({"sessions": []}))
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["no floor sessions"])

    def test_answer_without_sessions_is_an_error(self):
        code, lines, errors = run(["status"], fake({"error": "nope"}))
        self.assertEqual((code, lines, len(errors)), (1, [], 1))

    def test_findings_quotes_id(self):
        get = fake({"findings": "lint: 2 errors"})
        code, lines, _ = run(["findings", "ses_example 1"], get)
        self.assertEqual((code, lines), (0, ["lint: 2 errors"]))
        self.assertEqual(get.calls, ["/v1/floor/sessions/ses_example%201/findings"])

    def test_console(self):
        get = fake({"console": ["line one", "line two"]})
        out = []
        self.assertEqual(fs.console(get, "ses_example 1", lambda t, e=False: out.append(t)), 0)
        self.assertEqual((out, get.calls), (["line one\nline two"], ["/v1/floor/sessions/ses_example%201/console"]))

    def test_console_404_and_bad_id(self):
        out = []
        o = lambda t, e=False: out.append(t)
        self.assertEqual(fs.console(fake(error=HttpFail(404, "x")), "ses_example", o), 1)
        self.assertIn("not available on this switchboard", out[0])
        get = fake({})
        self.assertEqual(fs.console(get, "a/b", o), 1)
        self.assertEqual(get.calls, [])

    def test_bad_id(self):
        for bad in ("", "a/b"):
            get = fake({})
            code, _, errors = run(["findings", bad], get)
            self.assertEqual((code, get.calls, len(errors)), (1, [], 1))

    def test_http_error_one_line(self):
        code, lines, errors = run(["status"], fake(error=HttpFail(500, "Floor answered HTTP 500")))
        self.assertEqual((code, lines, len(errors)), (1, [], 1))
        self.assertIn("500", errors[0])
        self.assertNotIn("\n", errors[0])

    def test_404(self):
        code, _, errors = run(["findings", "ses_example"], fake(error=HttpFail(404, "x")))
        self.assertEqual(code, 1)
        self.assertIn("not available on this switchboard", errors[0])


class TestFloorCommand(unittest.TestCase):
    """The CLI wiring: the real parser and cmd_floor with a fake transport."""
    @classmethod
    def setUpClass(cls):
        import importlib.machinery
        loader = importlib.machinery.SourceFileLoader("sb_floor_cmd", str(REPO / "bin" / "fleet-switchboard"))
        spec = importlib.util.spec_from_loader("sb_floor_cmd", loader)
        cls.sb = importlib.util.module_from_spec(spec)
        loader.exec_module(cls.sb)

    def call(self, words, get):
        import argparse
        parser = argparse.ArgumentParser()
        self.sb.add_floor_parsers(parser.add_subparsers(dest="action"))
        args = parser.parse_args(words)
        return self.sb.cmd_floor(args, None, None, get=get)

    def test_status_with_repo(self):
        get = fake(SESSIONS)
        self.assertEqual(self.call(["floor", "status", "--repo", "acme-org/other"], get), 0)
        self.assertEqual(get.calls, ["/v1/floor/sessions"])

    def test_findings_path_and_bad_id(self):
        get = fake({"findings": "x"})
        self.assertEqual(self.call(["floor", "findings", "ses_example"], get), 0)
        self.assertEqual(get.calls, ["/v1/floor/sessions/ses_example/findings"])
        self.assertEqual(self.call(["floor", "findings", "a/b"], get), 1)

    def test_console_path_dispatch(self):
        get = fake({"console": "x"})
        self.assertEqual(self.call(["floor", "console", "ses_example"], get), 0)
        self.assertEqual(get.calls, ["/v1/floor/sessions/ses_example/console"])
        self.assertEqual(len(get.calls), 1)


if __name__ == "__main__":
    unittest.main()
