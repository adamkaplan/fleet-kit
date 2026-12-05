"""A test double for floor-acp. It implements the ASSUMED contract of docs/swarm.md and nothing more.

Serves GET /v1/board/<project>/read[?limit=N&kind=K], POST /v1/btw and POST /swarm (launch: UNVERIFIED) on 127.0.0.1 from in-memory fixtures and
records each request it received as (method, path, body).
"""
import contextlib
import http.server
import json
import threading
import urllib.parse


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

        def do_GET(self):
            state["requests"].append(("GET", self.path, None))
            url = urllib.parse.urlparse(self.path)
            parts = url.path.strip("/").split("/")
            if len(parts) != 4 or parts[:2] != ["v1", "board"] or parts[3] != "read":
                return self._send(404, {})
            query = urllib.parse.parse_qs(url.query)
            entries = state["board"].get(parts[2], [])
            if "kind" in query:
                entries = [e for e in entries if e.get("kind") == query["kind"][0]]
            if "limit" in query:
                entries = entries[-int(query["limit"][0]):]
            self._send(200, {"entries": entries})

        def do_POST(self):
            body = self._body()
            state["requests"].append(("POST", self.path, body))
            if self.path == "/v1/btw":
                self._send(200, state["btw"])
            elif self.path == "/swarm":
                seats = [dict(s, state="starting") for s in body.get("seats", [])]
                self._send(200, {"swarm_id": "swarm-1", "seats": seats})
            else:
                self._send(404, {})

        def log_message(self, *a):
            pass

    return H


@contextlib.contextmanager
def mock_floor_acp(board=None, btw=None):
    """Run the double; yields an object with .url, .requests, .board (project -> entries) and .btw."""
    state = {"board": board or {}, "btw": btw or {"known": False, "domain_confidence": 0, "answer": "", "citations": []},
             "requests": []}
    srv = http.server.HTTPServer(("127.0.0.1", 0), _handler(state))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    state["url"] = "http://127.0.0.1:%d" % srv.server_port
    try:
        yield type("MockFloorAcp", (), state)
    finally:
        srv.shutdown()
        srv.server_close()
