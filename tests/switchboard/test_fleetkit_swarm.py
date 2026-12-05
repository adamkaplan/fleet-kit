"""fleetkit.swarm: the contract parsers (incl. append and inspect) and the client against the mock over real localhost HTTP."""
import http.server
import json
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fleetkit.core.clock import FakeClock  # noqa: E402
from fleetkit.core.config import Settings  # noqa: E402
from fleetkit.swarm import client as swarm_client, contract  # noqa: E402
from mock_floor_acp import MOCK_TOKEN, mock_floor_acp  # noqa: E402

BOARD = {"widget-api": [{"id": "1", "kind": "obs", "text": "cold"}, {"id": "2", "kind": "claim", "text": "fix"},
                        {"id": "3", "kind": "done", "text": "ok"}]}
BTW = {"known": True, "domain_confidence": 0.5, "answer": "yes", "citations": []}


def make(url, token=MOCK_TOKEN, opener=urllib.request.urlopen, timeout=5.0):
    return swarm_client.SwarmClient(Settings(state_dir=Path("/tmp"), floor_acp_url=url, floor_acp_token=token, timeout_s=timeout),
                                    opener=opener, clock=FakeClock())


class _Raw:
    """A server answering every request with (code, body); records (method, path)."""
    def __init__(self, code, body=b"{}", delay=0):
        seen = self.seen = []
        class H(http.server.BaseHTTPRequestHandler):
            def _go(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                seen.append((self.command, self.path))
                time.sleep(delay)
                self.send_response(code)
                self.end_headers()
                try:
                    self.wfile.write(body)
                except OSError:
                    pass
            do_GET = do_POST = _go
            def log_message(self, *a):
                pass
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d" % self.srv.server_port

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.srv.shutdown()
        self.srv.server_close()


class TestFleetkitSwarmContract(unittest.TestCase):
    def test_pin_is_stated(self):
        self.assertEqual(contract.FLOOR_ACP_PIN, "0.1.4")
        self.assertIs(swarm_client.FLOOR_ACP_PIN, contract.FLOOR_ACP_PIN)
        self.assertEqual(sys.modules["fleetkit.swarm"].FLOOR_ACP_PIN, "0.1.4")

    def test_parse_append(self):
        self.assertEqual(contract.parse_append({"id": "e-1", "ok": True}), {"id": "e-1", "ok": True})
        self.assertEqual(contract.parse_append({})["id"], None)
        for junk in (None, [], "x", 3):
            with self.assertRaises(ValueError):
                contract.parse_append(junk)

    def test_parse_inspect(self):
        got = contract.parse_inspect({"total": 3, "counts": {"obs": 1, "done": 2, "x": 9, "claim": -1}, "latest_at": "t"})
        self.assertEqual(got["total"], 3)
        self.assertEqual(got["counts"], {"obs": 1, "ruled_out": 0, "claim": 0, "done": 2})
        self.assertEqual(contract.parse_inspect({})["total"], None)
        for junk in (None, [], "x"):
            with self.assertRaises(ValueError):
                contract.parse_inspect(junk)


class TestFleetkitSwarmClient(unittest.TestCase):
    def test_board_route_query_and_header(self):
        with mock_floor_acp(board=BOARD) as mock:
            got = make(mock.url).board("widget-api", limit=2, kind="claim")
            self.assertEqual([e["id"] for e in got], ["2"])
            self.assertEqual(mock.requests, [("GET", "/v1/board/widget-api/read?limit=2&kind=claim", None)])
            self.assertEqual(mock.auth, [MOCK_TOKEN])
            self.assertEqual(len(make(mock.url).board("widget-api")), 3)
            self.assertEqual(mock.requests[1][1], "/v1/board/widget-api/read")

    def test_append_route_and_body(self):
        with mock_floor_acp(board={"widget-api": []}) as mock:
            ack = make(mock.url).append("widget-api", "obs", "seen", author="seat-1", refs=["a#1"])
            self.assertEqual(ack, {"id": "e-1", "ok": True})
            self.assertEqual(mock.requests, [("POST", "/v1/board/widget-api/append",
                                              {"kind": "obs", "text": "seen", "author": "seat-1", "refs": ["a#1"]})])
            make(mock.url).append("widget-api", "done", "x")
            self.assertEqual(mock.requests[1][2], {"kind": "done", "text": "x"})

    def test_append_kind_is_validated_before_any_request(self):
        with mock_floor_acp() as mock:
            for bad in ("note", "", None, "OBS"):
                with self.assertRaises(swarm_client.SwarmError):
                    make(mock.url).append("widget-api", bad, "t")
            with self.assertRaises(swarm_client.SwarmError):
                make(mock.url).append("widget-api", "obs", "  ")
            with self.assertRaises(swarm_client.SwarmError):
                make(mock.url).append("widget-api", "obs", "t", refs="x")
            self.assertEqual(mock.requests, [])
        for kind in ("obs", "ruled_out", "claim", "done"):
            self.assertEqual(swarm_client.build_entry(kind, "t")["kind"], kind)

    def test_inspect_route(self):
        with mock_floor_acp(board=BOARD) as mock:
            got = make(mock.url).inspect("widget-api")
            self.assertEqual(mock.requests, [("GET", "/v1/board/widget-api/inspect", None)])
            self.assertEqual((got["total"], got["counts"]["claim"]), (3, 1))

    def test_btw_uses_the_first_candidate(self):
        with mock_floor_acp(btw=BTW) as mock:
            self.assertEqual(make(mock.url).btw("widget-api", "why?")["answer"], "yes")
            self.assertEqual(mock.requests, [("POST", "/btw", {"project": "widget-api", "question": "why?"})])

    def test_btw_falls_back_on_404_only(self):
        self.assertEqual(swarm_client.BTW_PATHS, ("/btw", "/v1/btw"))
        with mock_floor_acp(btw=BTW, btw_paths=("/v1/btw",)) as mock:
            self.assertEqual(make(mock.url).btw("widget-api", "why?")["answer"], "yes")
            self.assertEqual([r[:2] for r in mock.requests], [("POST", "/btw"), ("POST", "/v1/btw")])
        for code in (500, 401, 403):
            with _Raw(code) as raw:
                with self.assertRaises(swarm_client.SwarmError):
                    make(raw.url).btw("widget-api", "q")
                self.assertEqual(raw.seen, [("POST", "/btw")], code)

    def test_btw_404_on_both_names_the_last_attempt(self):
        with _Raw(404) as raw:
            with self.assertRaises(swarm_client.SwarmError) as ctx:
                make(raw.url).btw("widget-api", "q")
        self.assertEqual(str(ctx.exception), "swarm: not available on this floor-acp (POST /v1/btw)")
        self.assertEqual([p for _, p in raw.seen], ["/btw", "/v1/btw"])

    def test_missing_or_wrong_token_is_401_one_line_without_the_token(self):
        with mock_floor_acp(board=BOARD) as mock:
            for token in (None, "wrong-token-abc"):
                with self.assertRaises(swarm_client.SwarmError) as ctx:
                    make(mock.url, token=token).board("widget-api")
                self.assertEqual(ctx.exception.status, 401)
                self.assertIn("HTTP 401", str(ctx.exception))
                self.assertNotIn("wrong-token-abc", str(ctx.exception))
            self.assertEqual(mock.auth, [None, "wrong-token-abc"])

    def test_the_token_is_only_in_the_header(self):
        with _Raw(500) as raw:
            with self.assertRaises(swarm_client.SwarmError) as ctx:
                make(raw.url).board("widget-api")
        text = str(ctx.exception)
        self.assertNotIn(MOCK_TOKEN, text)
        self.assertNotIn("127.0.0.1", text)
        self.assertNotIn(MOCK_TOKEN, repr(make(raw.url).settings))

    def test_failures_are_one_line(self):
        cases = ((500, b"{}", "(HTTP 500)"), (200, b"<html>", "(JSONDecodeError)"), (200, b'{"error": 1}', "(ValueError)"),
                 (404, b"{}", "(GET /v1/board/widget-api/read)"))
        for code, body, tail in cases:
            with _Raw(code, body) as raw:
                with self.assertRaises(swarm_client.SwarmError) as ctx:
                    make(raw.url).board("widget-api")
            text = str(ctx.exception)
            self.assertTrue(text.startswith("swarm: "), text)
            self.assertIn(tail, text)
            self.assertNotIn("\n", text)

    def test_unreachable_and_timeout_are_one_line(self):
        with self.assertRaises(swarm_client.SwarmError) as ctx:
            make("http://127.0.0.1:1").board("widget-api")
        self.assertTrue(str(ctx.exception).startswith("swarm: cannot reach"))
        with _Raw(200, b"[]", delay=2) as raw:
            with self.assertRaises(swarm_client.SwarmError) as ctx:
                make(raw.url, timeout=0.5).board("widget-api")
        self.assertTrue(str(ctx.exception).startswith("swarm: "))
        self.assertNotIn("\n", str(ctx.exception))

    def test_the_timeout_comes_from_settings_and_the_body_is_capped(self):
        seen = []
        def spy(req, timeout):
            seen.append(timeout)
            resp = urllib.request.urlopen(req, timeout=timeout)
            real = resp.read
            resp.read = lambda n=-1: seen.append(("read", n)) or real(n)
            return resp
        with _Raw(200, b"[" + b" " * (swarm_client.CAP_BYTES * 2) + b"]") as raw:
            with self.assertRaises(swarm_client.SwarmError) as ctx:
                make(raw.url, opener=spy, timeout=7.0).board("widget-api")
        self.assertIn("too large", str(ctx.exception))
        self.assertEqual(seen[0], 7.0)
        self.assertLessEqual(seen[1][1], swarm_client.CAP_BYTES + 1)

    def test_projects_are_validated_and_quoted(self):
        for bad in ("a/b", "..", "", "x" * 65, "a b", None):
            with self.assertRaises(swarm_client.SwarmError):
                make("http://127.0.0.1:1", opener=lambda *a, **k: self.fail("request sent")).board(bad)
        with mock_floor_acp(board={"a.b-c_d": []}) as mock:
            make(mock.url).board("a.b-c_d")
            self.assertEqual(mock.requests[0][1], "/v1/board/a.b-c_d/read")

    def test_no_url_is_one_line(self):
        with self.assertRaises(swarm_client.SwarmError) as ctx:
            make(None).board("widget-api")
        self.assertIn("FLOOR_ACP_URL is not set", str(ctx.exception))

    def test_launch_is_removed(self):
        self.assertFalse(hasattr(swarm_client.SwarmClient, "launch"))
        self.assertNotIn("launch", swarm_client.ROUTES)
        with mock_floor_acp() as mock:
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                req = urllib.request.Request(mock.url + "/swarm", data=b"{}", headers={"X-Switchboard-Auth": MOCK_TOKEN})
                urllib.request.urlopen(req, timeout=5)
            self.assertEqual(ctx.exception.code, 404)


if __name__ == "__main__":
    unittest.main()
