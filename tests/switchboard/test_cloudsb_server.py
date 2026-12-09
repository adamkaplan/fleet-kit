"""Tests of fleetkit/switchboard/remote_server.py: a real server on port 0 over tiny fakes."""
import contextlib
import hashlib
import io
import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from fleetkit.switchboard import remote_server as cbv_mod  # noqa: E402

cbv_TOKEN = "good-token-for-tests"


class cbv_FakeStore(object):
    def __init__(self):
        self.rows = [(1, {"n": 1}), (2, {"n": 2}), (3, {"n": 3})]

    def append(self, ns, record):
        self.rows.append((len(self.rows) + 1, record))

    def read_from(self, ns, seq, limit):
        return [r for r in self.rows if r[0] >= seq][:limit]


class cbv_RemoteServer(unittest.TestCase):
    def setUp(self):
        self.calls = []

        def ping(principal, body):
            self.calls.append((principal, body))
            return {"pong": body.get("x")}

        def boom(principal, body):
            raise RuntimeError("secret detail /tmp/x")

        def auth(headers):
            return "alice" if headers.get("Authorization") == "Bearer " + cbv_TOKEN else None

        self.store = cbv_FakeStore()
        self.srv = cbv_mod.make_server("127.0.0.1", 0, {"ping": ping, "boom": boom}, auth, self.store)
        self.port = self.srv.server_address[1]
        t = threading.Thread(target=self.srv.serve_forever)
        t.daemon = True
        t.start()
        self.addCleanup(t.join, 5)
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def req(self, method, path, data=None, token=cbv_TOKEN):
        headers = {"Authorization": "Bearer " + token} if token else {}
        r = urllib.request.Request("http://127.0.0.1:%d%s" % (self.port, path), data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(r, timeout=5) as resp:
                return resp.status, resp.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8")

    def post(self, op, body=b'{"x": 7}', token=cbv_TOKEN):
        return self.req("POST", "/v1/call/" + op, body, token)

    def test_bound_port_is_exposed(self):
        self.assertGreater(self.port, 0)

    def test_healthz_needs_no_auth(self):
        self.assertEqual(self.req("GET", "/healthz", token=None)[0], 200)

    def test_ping_with_token(self):
        code, body = self.post("ping")
        self.assertEqual((code, json.loads(body)), (200, {"pong": 7}))
        self.assertEqual(self.calls, [("alice", {"x": 7})])

    def test_bad_or_missing_token_is_401_and_handler_not_called(self):
        self.assertEqual(self.post("ping", token=None)[0], 401)
        self.assertEqual(self.post("ping", token="wrong")[0], 401)
        self.assertEqual(self.calls, [])

    def test_unknown_op_404(self):
        self.assertEqual(self.post("nope")[0], 404)

    def test_invalid_json_400(self):
        self.assertEqual(self.post("ping", b"{not json")[0], 400)
        self.assertEqual(self.calls, [])

    def test_bad_content_length_is_its_own_400(self):
        import http.client
        for value in ("abc", "-5"):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
            c.putrequest("POST", "/v1/call/ping")
            c.putheader("Authorization", "Bearer " + cbv_TOKEN)
            c.putheader("Content-Length", value)
            c.endheaders()
            r = c.getresponse()
            self.assertEqual((r.status, json.loads(r.read())["error"]), (400, "bad Content-Length"))
            c.close()
        self.assertEqual(self.calls, [])

    def test_raising_handler_is_generic_500_and_recorded_on_stderr(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code, body = self.post("boom")
        self.assertIn("RuntimeError", err.getvalue())
        self.assertNotIn(cbv_TOKEN, err.getvalue())
        self.assertEqual(code, 500)
        self.assertNotIn("secret", body)
        self.assertNotIn("Traceback", body)

    def test_events_stream_and_since(self):
        code, body = self.req("GET", "/v1/events?since=0")
        self.assertEqual(code, 200)
        self.assertIn("id: 1\ndata: " + json.dumps({"n": 1}) + "\n\n", body)
        self.assertEqual(body.count("id: "), 3)
        code, body = self.req("GET", "/v1/events?since=3")
        self.assertEqual((body.count("id: "), "id: 3" in body), (1, True))

    def test_bad_since_is_400(self):
        self.assertEqual(self.req("GET", "/v1/events?since=abc")[0], 400)

    def test_store_failure_in_events_is_generic_500(self):
        def fail(ns, seq, limit):
            raise RuntimeError("disk detail")
        self.store.read_from = fail
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code, body = self.req("GET", "/v1/events?since=0")
        self.assertEqual(code, 500)
        self.assertNotIn("disk", body)
        self.assertIn("RuntimeError", err.getvalue())

    def test_env_authenticator_checks_the_hash(self):
        want = hashlib.sha256(cbv_TOKEN.encode("utf-8")).hexdigest()
        auth = cbv_mod.env_authenticator({"FLEET_CLOUD_SB_TOKEN_SHA256": want})
        self.assertIsNotNone(auth({"Authorization": "Bearer " + cbv_TOKEN}))
        self.assertIsNone(auth({"Authorization": "Bearer other"}))
        self.assertIsNone(auth({"Authorization": cbv_TOKEN}))
        self.assertIsNone(auth({}))
        self.assertIsNone(cbv_mod.env_authenticator({})({"Authorization": "Bearer " + cbv_TOKEN}))

    def test_events_need_auth(self):
        self.assertEqual(self.req("GET", "/v1/events?since=0", token=None)[0], 401)


if __name__ == "__main__":
    unittest.main()
