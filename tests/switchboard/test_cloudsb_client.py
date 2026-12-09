"""The cloud switchboard remote client: fake opener and sleep, no socket, no real sleeping."""
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from fleetkit.switchboard import remote_client as cbc_rc  # noqa: E402

cbc_TOKEN = "tok-secret-123"


class cbc_Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class cbc_Opener:
    """Plays a script: each item is an exception to raise, or bytes/list-of-lines to answer."""

    def __init__(self, script):
        self.script, self.requests = list(script), []

    def __call__(self, req, timeout=None):
        self.requests.append(req)
        step = self.script.pop(0)
        if isinstance(step, BaseException):
            raise step
        if isinstance(step, list):
            return cbc_Lines(step)
        return cbc_Resp(step)


class cbc_Lines:
    def __init__(self, lines):
        self.lines = lines

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __iter__(self):
        for l in self.lines:
            if isinstance(l, BaseException):
                raise l
            yield l


def cbc_http(code):
    return urllib.error.HTTPError("http://x", code, "m", {}, None)


class cbc_RemoteClient(unittest.TestCase):
    def make(self, script, **kw):
        self.sleeps = []
        self.opener = cbc_Opener(script)
        return cbc_rc.RemoteClient("http://sb.example/", cbc_TOKEN, opener=self.opener, sleep=self.sleeps.append, **kw)

    def test_call_sends_bearer_and_json(self):
        c = self.make([b'{"ok": 1}'])
        self.assertEqual(c.call("ping", {"a": 1}), {"ok": 1})
        req = self.opener.requests[0]
        self.assertEqual(req.full_url, "http://sb.example/v1/call/ping")
        self.assertEqual(req.get_header("Authorization"), "Bearer " + cbc_TOKEN)
        self.assertEqual(json.loads(req.data), {"a": 1})

    def test_connection_error_retried_then_succeeds(self):
        c = self.make([urllib.error.URLError("down"), urllib.error.URLError("down"), b"{}"])
        self.assertEqual(c.call("x", {}), {})
        self.assertEqual(self.sleeps, [0.5, 1])

    def test_gives_up_after_four_attempts(self):
        c = self.make([urllib.error.URLError("down")] * 4)
        with self.assertRaises(cbc_rc.RemoteError):
            c.call("x", {})
        self.assertEqual(len(self.opener.requests), 4)
        self.assertEqual(self.sleeps, [0.5, 1, 2])

    def test_5xx_retried_4xx_not(self):
        c = self.make([cbc_http(503), b"{}"])
        self.assertEqual(c.call("x", {}), {})
        c = self.make([cbc_http(404), b"{}"])
        with self.assertRaises(cbc_rc.RemoteError) as cm:
            c.call("x", {})
        self.assertEqual(cm.exception.status, 404)
        self.assertEqual(len(self.opener.requests), 1)
        self.assertEqual(self.sleeps, [])

    def test_token_never_in_text(self):
        c = self.make([cbc_http(401)])
        with self.assertRaises(cbc_rc.RemoteError) as cm:
            c.call("x", {})
        self.assertNotIn(cbc_TOKEN, str(cm.exception) + repr(cm.exception) + repr(c))

    def test_offline_queue_appends_and_flushes_in_order(self):
        with tempfile.TemporaryDirectory() as d:
            q = os.path.join(d, "q.jsonl")
            c = self.make([b"{}", cbc_http(400)], queue_path=q)
            for n in (1, 2, 3):
                c.enqueue_offline("op", {"n": n})
            self.assertEqual([json.loads(l)["body"]["n"] for l in Path(q).read_text().splitlines()], [1, 2, 3])
            with self.assertRaises(cbc_rc.RemoteError) as cm:
                c.flush()
            self.assertEqual((cm.exception.status, cm.exception.delivered), (400, 1))
            self.assertEqual([json.loads(l)["body"]["n"] for l in Path(q).read_text().splitlines()], [2, 3])
            self.assertEqual([json.loads(r.data)["n"] for r in self.opener.requests], [1, 2])

    def test_flush_all_delivered_empties_queue(self):
        with tempfile.TemporaryDirectory() as d:
            q = os.path.join(d, "q.jsonl")
            c = self.make([b"{}", b"{}"], queue_path=q)
            c.enqueue_offline("a", {})
            c.enqueue_offline("b", {})
            self.assertEqual(c.flush(), 2)
            self.assertEqual(Path(q).read_text(), "")

    def test_events_parse_and_resume_without_duplicates(self):
        first = [b"id: 1\n", b'data: {"k": "a"}\n', b"\n", b"id: 2\n", b'data: {"k": "b"}\n', OSError("drop")]
        second = [b"id: 2\n", b'data: {"k": "b"}\n', b"id: 3\n", b'data: {"k": "c"}\n']
        c = self.make([first, second])
        got = list(c.events(0))
        self.assertEqual(got, [(1, {"k": "a"}), (2, {"k": "b"}), (3, {"k": "c"})])
        self.assertTrue(self.opener.requests[1].full_url.endswith("/v1/events?since=2"))

    def test_flush_keeps_a_line_enqueued_during_the_replay(self):
        with tempfile.TemporaryDirectory() as d:
            q = os.path.join(d, "q.jsonl")
            c = self.make([b"{}"], queue_path=q)
            c.enqueue_offline("a", {})
            real = c._opener

            def opener(req, timeout=None):
                c.enqueue_offline("late", {})
                return real(req, timeout=timeout)
            c._opener = opener
            self.assertEqual(c.flush(), 1)
            self.assertEqual([json.loads(l)["op"] for l in Path(q).read_text().splitlines()], ["late"])

    def test_client_from_env_with_only_one_variable_names_the_missing_one(self):
        with self.assertRaises(cbc_rc.RemoteError) as cm:
            cbc_rc.client_from_env({"FLEET_SWITCHBOARD_URL": "http://h"})
        self.assertIn("FLEET_SWITCHBOARD_TOKEN", str(cm.exception))
        with self.assertRaises(cbc_rc.RemoteError) as cm:
            cbc_rc.client_from_env({"FLEET_SWITCHBOARD_TOKEN": "t"})
        self.assertIn("FLEET_SWITCHBOARD_URL", str(cm.exception))

    def test_events_http_refusal_keeps_the_status_and_is_not_retried(self):
        c = self.make([cbc_http(401)])
        with self.assertRaises(cbc_rc.RemoteError) as cm:
            list(c.events(0))
        self.assertEqual(cm.exception.status, 401)
        self.assertEqual((len(self.opener.requests), self.sleeps), (1, []))

    def test_events_5xx_is_retried_like_a_dropped_connection(self):
        c = self.make([cbc_http(503), [b"id: 1\n", b'data: {"k": 1}\n']])
        self.assertEqual(list(c.events(0)), [(1, {"k": 1})])
        self.assertEqual(self.sleeps, [0.5])

    def test_client_from_env(self):
        self.assertIsNone(cbc_rc.client_from_env({}))
        self.assertIsInstance(cbc_rc.client_from_env({"FLEET_SWITCHBOARD_URL": "http://h", "FLEET_SWITCHBOARD_TOKEN": "t"}),
                              cbc_rc.RemoteClient)
