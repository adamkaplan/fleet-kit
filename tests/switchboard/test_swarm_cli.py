"""swarm_cli: board, btw and launch against the mock floor-acp over real localhost HTTP, the state file, and failures."""
import contextlib
import http.server
import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests" / "switchboard"))
from mock_floor_acp import mock_floor_acp  # noqa: E402

_spec = importlib.util.spec_from_file_location("swarm_cli", REPO / "tools" / "swarm_cli.py")
cli = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cli)

BOARD = {"widget-api": [
    {"id": "1", "kind": "obs", "text": "cache is cold", "author": "seat-1"},
    {"id": "2", "kind": "claim", "text": "fix the cache", "author": "seat-2"},
    {"id": "3", "kind": "done", "text": "cache warmed", "author": "seat-2"}]}
BTW = {"known": True, "domain_confidence": 0.8, "answer": "Yes, it is cached.",
       "citations": [{"source": "board", "ref": "1", "quote": "cache is cold"}]}
TOKEN = "tok-secret-value-123"


@contextlib.contextmanager
def raw_server(handler):
    """A server whose handler class is given; yields (url, seen) where seen collects (path, headers)."""
    seen = []
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, dict(self.headers)))
            handler(self)
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            seen.append((self.path, dict(self.headers)))
            handler(self)
        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield "http://127.0.0.1:%d" % srv.server_port, seen
    finally:
        srv.shutdown()
        srv.server_close()


def reply(code, body=b"{}"):
    def handler(h):
        h.send_response(code)
        h.end_headers()
        h.wfile.write(body)
    return handler


class TestSwarmCliClient(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.state = Path(self._tmp.name) / "state"
        self.lines, self.errs = [], []

    def run_cli(self, argv, url, token=None, opener=urllib.request.urlopen, state_dir="default"):
        env = {k: v for k, v in (("FLOOR_ACP_URL", url), ("FLOOR_ACP_TOKEN", token)) if v is not None}
        def out(text, err=False):
            (self.errs if err else self.lines).append(text)
        sd = self.state if state_dir == "default" else state_dir
        return cli.main(argv, env, out, opener=opener, now=lambda: 1000.0, state_dir=sd)

    def saved(self):
        return json.loads((self.state / "swarm.json").read_text())

    def test_board_default_writes_state(self):
        with mock_floor_acp(board=BOARD) as mock:
            self.assertEqual(self.run_cli(["board", "widget-api"], mock.url), 0)
            self.assertEqual(mock.requests[0][:2], ("GET", "/v1/board/widget-api/read"))
        self.assertEqual(self.lines[0], "obs=1 ruled_out=0 claim=1 done=1")
        self.assertIn("cache warmed", self.lines[1])
        doc = self.saved()
        self.assertEqual((doc["project"], doc["fetched_at"], doc["seats"]), ("widget-api", 1000.0, []))
        self.assertEqual([e["id"] for e in doc["board"]], ["3", "2", "1"])
        self.assertEqual(doc["counts"], {"obs": 1, "ruled_out": 0, "claim": 1, "done": 1})
        self.assertEqual(stat.S_IMODE(os.stat(self.state / "swarm.json").st_mode), 0o600)

    def test_board_limit_and_kind_are_sent(self):
        with mock_floor_acp(board=BOARD) as mock:
            self.assertEqual(self.run_cli(["board", "widget-api", "--limit", "1", "--kind", "done"], mock.url), 0)
            self.assertIn("limit=1", mock.requests[0][1])
            self.assertIn("kind=done", mock.requests[0][1])
        self.assertEqual(len(self.lines), 2)
        self.assertEqual([e["id"] for e in self.saved()["board"]], ["3"])

    def test_exact_paths_and_old_route_is_404(self):
        with mock_floor_acp(board=BOARD, btw=BTW) as mock:
            self.assertEqual(self.run_cli(["board", "widget-api", "--limit", "5", "--kind", "claim"], mock.url), 0)
            self.assertEqual(mock.requests[0][:2], ("GET", "/v1/board/widget-api/read?limit=5&kind=claim"))
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(mock.url + "/board/widget-api")

    def test_bad_project_is_refused_before_any_request(self):
        for project in ("a/b", "a b", "..", "x" * 65):
            for cmd in (["board", project], ["btw", project, "q"], ["launch", "--seats", "1", "--project", project]):
                with mock_floor_acp() as mock:
                    self.assertEqual(self.run_cli(cmd, mock.url, opener=self.fail), 2, project)
                    self.assertEqual(mock.requests, [])

    def test_btw_prints_answer_and_sends_exact_body(self):
        with mock_floor_acp(btw=BTW) as mock:
            self.assertEqual(self.run_cli(["btw", "widget-api", "is it cached?"], mock.url), 0)
            self.assertEqual(mock.requests[0], ("POST", "/v1/btw", {"project": "widget-api", "question": "is it cached?"}))
        text = "\n".join(self.lines)
        self.assertIn("known: yes", text)
        self.assertIn("confidence: 80%", text)
        self.assertIn("cache is cold", text)

    def test_btw_unknown(self):
        with mock_floor_acp() as mock:
            self.assertEqual(self.run_cli(["btw", "widget-api", "q"], mock.url), 0)
        self.assertEqual(self.lines[0], "known: no")

    def test_launch_three_seats(self):
        with mock_floor_acp() as mock:
            argv = ["launch", "--seats", "3", "--project", "widget-api", "--role", "scout"]
            self.assertEqual(self.run_cli(argv, mock.url), 0)
            method, path, body = mock.requests[0]
        self.assertEqual((method, path, body["project"], [s["id"] for s in body["seats"]]), ("POST", "/swarm", "widget-api", ["seat-1", "seat-2", "seat-3"]))
        self.assertEqual(body["seats"][0]["role"], "scout")
        self.assertEqual(self.lines[0], "swarm_id: swarm-1")
        self.assertEqual(self.lines[1:], ["seat: seat-1", "seat: seat-2", "seat: seat-3"])
        doc = self.saved()
        self.assertEqual([s["id"] for s in doc["seats"]], ["seat-1", "seat-2", "seat-3"])
        self.assertEqual(doc["seats"][0]["role"], "scout")
        self.assertEqual(doc["project"], "widget-api")

    def test_launch_keeps_the_board_of_the_same_project(self):
        with mock_floor_acp(board=BOARD) as mock:
            self.run_cli(["board", "widget-api"], mock.url)
            self.run_cli(["launch", "--seats", "1", "--project", "widget-api"], mock.url)
        doc = self.saved()
        self.assertEqual(len(doc["board"]), 3)
        self.assertEqual(doc["counts"]["done"], 1)

    def test_invalid_launch_is_one_line(self):
        with mock_floor_acp() as mock:
            self.assertEqual(self.run_cli(["launch", "--seats", "0"], mock.url), 1)
            self.assertEqual(mock.requests, [])
        self.assertEqual(len(self.lines), 1)

    def test_missing_url_exits_2_with_one_line(self):
        self.assertEqual(self.run_cli(["board", "widget-api"], None), 2)
        self.assertEqual(self.lines, ["swarm: FLOOR_ACP_URL is not set (see docs/swarm.md, open questions)"])

    def test_bad_urls_are_refused_without_a_request(self):
        for url in ("ftp://127.0.0.1:1", "file:///etc/passwd", "http://user:pw@127.0.0.1:1", "http://127.0.0.1:1/?a=b", "http://127.0.0.1:1/#x", "127.0.0.1:1"):
            self.lines.clear()
            self.assertEqual(self.run_cli(["board", "widget-api"], url, opener=self.fail), 2, url)
            self.assertEqual(len(self.lines), 1, url)
            self.assertNotIn("pw", self.lines[0])

    def test_trailing_slash_is_stripped(self):
        with mock_floor_acp(board=BOARD) as mock:
            self.assertEqual(self.run_cli(["board", "widget-api"], mock.url + "/"), 0)
            self.assertEqual(mock.requests[0][1], "/v1/board/widget-api/read")

    def test_token_is_sent_as_bearer_and_never_printed(self):
        with raw_server(reply(200, b'{"entries": []}')) as (url, seen):
            self.assertEqual(self.run_cli(["board", "widget-api"], url, token=TOKEN), 0)
            self.assertEqual(seen[0][1].get("Authorization"), "Bearer " + TOKEN)
        with raw_server(reply(500)) as (url, seen):
            self.assertEqual(self.run_cli(["board", "widget-api"], url, token=TOKEN), 1)
        self.assertEqual(self.run_cli(["board", "widget-api"], "http://127.0.0.1:1", token=TOKEN), 1)
        self.assertEqual(self.run_cli(["board", "widget-api"], "ftp://x", token=TOKEN), 2)
        self.assertNotIn(TOKEN, json.dumps([self.lines, self.errs]))
        self.assertNotIn(TOKEN, (self.state / "swarm.json").read_text())

    def test_no_token_sends_no_authorization(self):
        with raw_server(reply(200, b"[]")) as (url, seen):
            self.run_cli(["board", "widget-api"], url)
            self.assertNotIn("Authorization", seen[0][1])

    def test_http_errors_are_one_line_exit_1(self):
        for code, body, text in ((404, b"{}", "swarm: not available on this floor-acp (GET /v1/board/widget-api/read)"), (500, b"{}", "(HTTP 500)")):
            self.lines.clear()
            with raw_server(reply(code, body)) as (url, _):
                self.assertEqual(self.run_cli(["board", "widget-api"], url), 1)
            self.assertEqual(len(self.lines), 1)
            self.assertIn(text, self.lines[0])

    def test_non_json_and_wrong_shape_are_one_line_exit_1(self):
        for body in (b"<html>", b'{"error": "x"}'):
            self.lines.clear()
            with raw_server(reply(200, body)) as (url, _):
                self.assertEqual(self.run_cli(["board", "widget-api"], url), 1)
            self.assertEqual(len(self.lines), 1)
            self.assertTrue(self.lines[0].startswith("swarm: "))

    def test_unreachable_is_one_line_exit_1(self):
        self.assertEqual(self.run_cli(["board", "widget-api"], "http://127.0.0.1:1"), 1)
        self.assertEqual(len(self.lines), 1)

    def test_timeout_is_one_line_exit_1(self):
        def slow(h):
            time.sleep(2)
        short = lambda req, timeout: urllib.request.urlopen(req, timeout=1)
        with raw_server(slow) as (url, _):
            self.assertEqual(self.run_cli(["board", "widget-api"], url, opener=short), 1)
        self.assertEqual(len(self.lines), 1)
        self.assertTrue(self.lines[0].startswith("swarm: "))

    def test_huge_body_is_cut_at_the_cap(self):
        read = []
        def spy(req, timeout):
            resp = urllib.request.urlopen(req, timeout=timeout)
            real = resp.read
            resp.read = lambda n=-1: read.append(n) or real(n)
            return resp
        with raw_server(reply(200, b"[" + b" " * (cli.CAP_BYTES * 2) + b"]")) as (url, _):
            self.assertEqual(self.run_cli(["board", "widget-api"], url, opener=spy), 1)
        self.assertEqual(len(self.lines), 1)
        self.assertLessEqual(read[0], cli.CAP_BYTES + 1)

    def test_corrupt_state_dir_does_not_fail_the_command(self):
        blocker = Path(self._tmp.name) / "file"
        blocker.write_text("x")
        with mock_floor_acp(board=BOARD) as mock:
            self.assertEqual(self.run_cli(["board", "widget-api"], mock.url, state_dir=blocker / "state"), 0)
        self.assertEqual(len(self.errs), 1)
        self.assertTrue(self.errs[0].startswith("swarm: warning"))
        self.assertEqual(len(self.lines), 4)

    def test_corrupt_state_file_is_replaced(self):
        self.state.mkdir()
        (self.state / "swarm.json").write_text("{not json")
        with mock_floor_acp(board=BOARD) as mock:
            self.assertEqual(self.run_cli(["board", "widget-api"], mock.url), 0)
        self.assertEqual(self.saved()["project"], "widget-api")
        self.assertTrue(any("unreadable" in e for e in self.errs))

    def test_limit_below_one_is_a_usage_error(self):
        for bad in ("0", "-1", "x"):
            self.assertEqual(self.run_cli(["board", "widget-api", "--limit", bad], "http://127.0.0.1:1", opener=self.fail), 2)


class TestSwarmCliWiring(unittest.TestCase):
    def test_the_entry_runs_swarm_and_reports_a_missing_url(self):
        with tempfile.TemporaryDirectory() as home:
            out = subprocess.run([sys.executable, str(REPO / "bin" / "fleet-switchboard"), "swarm", "board", "widget-api"],
                                 capture_output=True, text=True, timeout=120, env={"PATH": "/usr/bin:/bin", "HOME": home})
        self.assertEqual(out.returncode, 2)
        self.assertEqual(out.stdout.strip(), "swarm: FLOOR_ACP_URL is not set (see docs/swarm.md, open questions)")

    def test_the_entry_talks_to_the_mock_and_writes_the_state_file(self):
        with tempfile.TemporaryDirectory() as home, mock_floor_acp(board=BOARD) as mock:
            env = {"PATH": "/usr/bin:/bin", "HOME": home, "FLOOR_ACP_URL": mock.url}
            out = subprocess.run([sys.executable, str(REPO / "bin" / "fleet-switchboard"), "swarm", "board", "widget-api", "--limit", "2"],
                                 capture_output=True, text=True, timeout=120, env=env)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn("cache warmed", out.stdout)
            found = [p for p in Path(home).rglob("swarm.json")]
            self.assertEqual(len(found), 1)


if __name__ == "__main__":
    unittest.main()
