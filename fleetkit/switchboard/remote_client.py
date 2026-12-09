"""The remote client of the cloud switchboard: bearer-authenticated calls, an offline queue and a resumable event stream.
Reused: the urllib opener convention of fleetkit/swarm/client.py (injected opener, unredirected auth header) and the V2Error-style `.status` error.
New (nothing in the repository does these): retry with backoff 0.5/1/2 s, jsonl replay of undelivered calls, SSE resume from the last seq.
Not imported: swarm/client.py and v2_transport.py have no retry, queue or stream to share, and their errors/headers are floor-acp specific.
"""
from __future__ import annotations

import contextlib
import json
import urllib.error
import urllib.request

try:
    import fcntl
except ImportError:   # not on this platform: appends are then unlocked
    fcntl = None

BACKOFFS = (0.5, 1, 2)   # sleeps between the (at most 4) attempts of one call
ENV_URL, ENV_TOKEN = "FLEET_SWITCHBOARD_URL", "FLEET_SWITCHBOARD_TOKEN"


class RemoteError(Exception):
    """A call the remote refused or could not answer; `.status` is the HTTP status (None for a connection failure)."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status
        self.delivered = 0   # set by flush: queued lines delivered before this error


def _real_sleep(seconds):
    import time
    time.sleep(seconds)


class RemoteClient:
    def __init__(self, base_url, token, opener=None, sleep=None, queue_path=None):
        self._base = base_url.rstrip("/")
        self._token = token
        self._opener = opener or urllib.request.urlopen
        self._sleep = sleep or _real_sleep
        self._queue = queue_path

    def __repr__(self):
        return "RemoteClient(%r)" % self._base

    def _request(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self._base + path, data=data, method=method)
        req.add_unredirected_header("Authorization", "Bearer " + self._token)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        return req

    def _once(self, op, body):
        try:
            with self._opener(self._request("POST", "/v1/call/" + op, body), timeout=30) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as err:
            raise RemoteError("remote answered HTTP %d" % err.code, err.code) from None
        except (urllib.error.URLError, OSError) as err:
            raise RemoteError("cannot reach the remote (%s)" % type(err).__name__) from None
        except ValueError:
            raise RemoteError("remote answer is not valid JSON") from None

    def call(self, op, body):
        """The decoded answer of POST /v1/call/<op>; connection errors and 5xx are retried, 4xx never."""
        for attempt in range(len(BACKOFFS) + 1):
            try:
                return self._once(op, body)
            except RemoteError as err:
                retryable = err.status is None or err.status >= 500
                if not retryable or attempt == len(BACKOFFS):
                    raise
                self._sleep(BACKOFFS[attempt])

    def enqueue_offline(self, op, body):
        with self._locked():
            with open(self._queue, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"op": op, "body": body}) + "\n")

    @contextlib.contextmanager
    def _locked(self):
        """An exclusive lock on the queue (a sibling .lock file), so an append never interleaves with flush's rewrite."""
        with open(self._queue + ".lock", "a") as lock:
            if fcntl is not None:
                fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def _read_queue(self):
        try:
            with open(self._queue, encoding="utf-8") as fh:
                return [l for l in fh.read().splitlines() if l.strip()]
        except FileNotFoundError:
            return []

    def _drop_delivered(self, done):
        """Remove the first `done` lines of the CURRENT file, so lines appended during the replay stay."""
        with self._locked():
            rest = self._read_queue()[done:]
            with open(self._queue, "w", encoding="utf-8") as fh:
                fh.write("".join(l + "\n" for l in rest))

    def flush(self):
        """Replay the queue in order and return the number delivered; delivered lines are dropped, the tail is kept.
        When a call fails the tail is kept and the RemoteError (status, `.delivered` = lines delivered first) propagates."""
        lines = self._read_queue()
        done = 0
        try:
            for line in lines:
                item = json.loads(line)
                self.call(item["op"], item["body"])
                done += 1
        except RemoteError as err:
            err.delivered = done
            raise
        finally:
            self._drop_delivered(done)
        return done

    def _stream(self, since):
        req = self._request("GET", "/v1/events?since=%d" % since)
        req.add_header("Accept", "text/event-stream")
        with self._opener(req, timeout=60) as resp:
            seq = None
            for raw in resp:
                line = raw.decode("utf-8").rstrip("\r\n")
                if line.startswith("id:"):
                    seq = int(line[3:].strip())
                elif line.startswith("data:") and seq is not None:
                    yield seq, json.loads(line[5:].strip())
                    seq = None

    def events(self, since=0, max_reconnects=3):
        """Yield (seq, record); after a dropped stream reconnect from the last seq seen, never repeating one."""
        last, failures = since, 0
        while True:
            try:
                for seq, record in self._stream(last):
                    if seq > last:
                        last, failures = seq, 0
                        yield seq, record
                return
            except (urllib.error.URLError, OSError) as err:
                code = getattr(err, "code", None)
                if code is not None and code < 500:   # a refusal (401, 404...) is never retried; the status is kept
                    raise RemoteError("remote answered HTTP %d" % code, code) from None
                if failures >= max_reconnects:
                    raise RemoteError("event stream lost") from None
                self._sleep(BACKOFFS[min(failures, len(BACKOFFS) - 1)])
                failures += 1


def client_from_env(env):
    """A RemoteClient from FLEET_SWITCHBOARD_URL and _TOKEN; None when both are unset (local mode).
    Exactly one set is a RemoteError that names the missing variable."""
    url, token = env.get(ENV_URL), env.get(ENV_TOKEN)
    if url and token:
        return RemoteClient(url, token)
    if url or token:
        raise RemoteError("%s is set but %s is not" % ((ENV_URL, ENV_TOKEN) if url else (ENV_TOKEN, ENV_URL)))
    return None
