"""A test double for floor-acp 0.1.4 (FLOOR_ACP_PIN = "0.1.4"): the single test double of the swarm contract.

Serves, on 127.0.0.1 from in-memory fixtures: POST /btw (and POST /v1/btw only when `btw_paths` lists it; by default
only /btw answers and /v1/btw is a 404), GET /v1/board/<project>/read[?limit=N&kind=K], POST /v1/board/<project>/append
and GET /v1/board/<project>/inspect. Every request needs the header `X-Switchboard-Auth: MOCK_TOKEN`, else 401.
It records each request as (method, path, body) in .requests and the auth header values in .auth.
"""
import contextlib
import http.server
import json
import threading
import urllib.parse

MOCK_TOKEN = "mock-token-value-xyz"
KINDS = ("obs", "ruled_out", "claim", "done")


def _handler(state):
    class H(http.server.BaseHTTPRequestHandler):
        def _send(self, code, obj):
            raw = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(raw)

        def _body(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            return json.loads(raw) if raw else None

        def _admit(self, method, body):
            state["requests"].append((method, self.path, body))
            state["auth"].append(self.headers.get("X-Switchboard-Auth"))
            if self.headers.get("X-Switchboard-Auth") != state["token"]:
                self._send(401, {"error": "unauthorized"})
                return False
            return True

        def do_GET(self):
            if not self._admit("GET", None):
                return
            url = urllib.parse.urlparse(self.path)
            parts = url.path.strip("/").split("/")
            if len(parts) != 4 or parts[:2] != ["v1", "board"] or parts[3] not in ("read", "inspect"):
                return self._send(404, {})
            entries = state["board"].get(parts[2], [])
            if parts[3] == "inspect":
                counts = {k: sum(1 for e in entries if e.get("kind") == k) for k in KINDS}
                return self._send(200, {"total": len(entries), "counts": counts})
            query = urllib.parse.parse_qs(url.query)
            if "kind" in query:
                entries = [e for e in entries if e.get("kind") == query["kind"][0]]
            if "limit" in query:
                entries = entries[-int(query["limit"][0]):]
            self._send(200, {"entries": entries})

        def do_POST(self):
            body = self._body()
            if not self._admit("POST", body):
                return
            parts = self.path.strip("/").split("/")
            if self.path in state["btw_paths"]:
                self._send(200, state["btw"])
            elif len(parts) == 4 and parts[:2] == ["v1", "board"] and parts[3] == "append":
                if not isinstance(body, dict) or body.get("kind") not in KINDS or not body.get("text"):
                    return self._send(400, {"error": "bad entry"})
                entries = state["board"].setdefault(parts[2], [])
                entries.append(dict(body, id="e-%d" % (len(entries) + 1)))
                self._send(200, {"id": entries[-1]["id"], "ok": True})
            else:
                self._send(404, {})

        def log_message(self, *a):
            pass

    return H


@contextlib.contextmanager
def mock_floor_acp(board=None, btw=None, btw_paths=("/btw",), token=MOCK_TOKEN):
    """Run the double; yields an object with .url, .requests, .auth, .token, .board (project -> entries) and .btw."""
    state = {"board": board or {}, "btw": btw or {"known": False, "domain_confidence": 0, "answer": "", "citations": []},
             "requests": [], "auth": [], "token": token, "btw_paths": tuple(btw_paths)}
    srv = http.server.HTTPServer(("127.0.0.1", 0), _handler(state))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    state["url"] = "http://127.0.0.1:%d" % srv.server_port
    try:
        yield type("MockFloorAcp", (), state)
    finally:
        srv.shutdown()
        srv.server_close()
