"""Cloud switchboard HTTP server: POST /v1/call/<op>, GET /v1/events (SSE), GET /healthz.

Reused: the SqliteStateStore (state_store.py, loaded lazily by main) for the append log behind /v1/events. Nothing else
in fleetkit or bin serves this contract (bin/cloud_channel_server.py is a different, single-route listener in bin/ that
the layer rule keeps out of fleetkit). New: the routing, the bearer gate, the generic 500 and the SSE framing.
Tokens are never logged or echoed; `authenticate` (headers -> principal or None) owns every token decision.
"""
import argparse
import hashlib
import hmac
import json
import os
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

EVENT_LIMIT = 1000


def _send(h, code, body, ctype="application/json"):
    data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
    h.send_response(code)
    h.send_header("Content-Type", ctype)
    h.send_header("Content-Length", str(len(data)))
    h.end_headers()
    h.wfile.write(data)


def _sse_frame(seq, rec):
    return ("id: %d\ndata: %s\n\n" % (seq, json.dumps(rec))).encode("utf-8")


def _content_length(h):
    """The declared body length, or None when the header is not a plain non-negative integer."""
    raw = (h.headers.get("Content-Length") or "0").strip()
    return int(raw) if raw.isdigit() else None


def _read_body(h, n):
    raw = h.rfile.read(n) if n > 0 else b"{}"
    try:
        return json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None


def _make_handler(handlers, authenticate, store):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _principal(self):
            principal = authenticate(self.headers)
            if principal is None:
                _send(self, 401, {"error": "unauthorized"})
            return principal

        def do_GET(self):
            url = urlparse(self.path)
            if url.path == "/healthz":
                return _send(self, 200, {"ok": True})
            if url.path != "/v1/events":
                return _send(self, 404, {"error": "not found"})
            if self._principal() is None:
                return None
            self._events(parse_qs(url.query))

        def _events(self, query):
            try:
                since = int((query.get("since") or ["0"])[0])
            except ValueError:
                return _send(self, 400, {"error": "bad since"})
            try:
                frames = b"".join(_sse_frame(s, r) for s, r in store.read_from("events", since, EVENT_LIMIT))
            except Exception:
                return self._failed()
            _send(self, 200, frames, "text/event-stream")

        def _failed(self):
            """Record the failure on stderr (operator side only), answer a generic 500."""
            traceback.print_exc(file=sys.stderr)
            _send(self, 500, {"error": "internal error"})

        def do_POST(self):
            prefix = "/v1/call/"
            path = urlparse(self.path).path
            if not path.startswith(prefix):
                return _send(self, 404, {"error": "not found"})
            principal = self._principal()
            if principal is None:
                return None
            handler = handlers.get(path[len(prefix):])
            if handler is None:
                return _send(self, 404, {"error": "unknown operation"})
            length = _content_length(self)
            if length is None:
                return _send(self, 400, {"error": "bad Content-Length"})
            body = _read_body(self, length)
            if body is None:
                return _send(self, 400, {"error": "invalid JSON"})
            self._call(handler, principal, body)

        def _call(self, handler, principal, body):
            try:
                result = handler(principal, body)
            except Exception:
                return self._failed()
            _send(self, 200, result)

    return Handler


class _Server(ThreadingHTTPServer):
    daemon_threads = True


def make_server(host, port, handlers, authenticate, store):
    """A ready server (not yet serving); the bound port is server.server_address[1]."""
    return _Server((host, port), _make_handler(handlers, authenticate, store))


def env_authenticator(environ):
    """headers -> "token" when the bearer token hashes (SHA-256) to FLEET_CLOUD_SB_TOKEN_SHA256, else None."""
    want = (environ.get("FLEET_CLOUD_SB_TOKEN_SHA256") or "").strip().lower()

    def authenticate(headers):
        value = headers.get("Authorization") or ""
        if not want or not value.startswith("Bearer "):
            return None
        got = hashlib.sha256(value[7:].strip().encode("utf-8")).hexdigest()
        return "token" if hmac.compare_digest(got, want) else None
    return authenticate


def main(argv=None):
    from fleetkit.switchboard import state_store
    ap = argparse.ArgumentParser(prog="remote_server")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--db", required=True)
    a = ap.parse_args(argv)
    store = state_store.SqliteStateStore(a.db)
    handlers = {"ping": lambda principal, body: {"pong": True}}
    server = make_server(a.host, a.port, handlers, env_authenticator(os.environ), store)
    try:
        server.serve_forever()
    finally:
        server.server_close()
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
