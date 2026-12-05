"""The floor-acp HTTP client, pinned to floor-acp 0.1.4: FLOOR_ACP_PIN = "0.1.4".

urllib only; the opener and the Clock are injected, the settings come from fleetkit.core.config.Settings. Routes:
POST /btw (tried first) then POST /v1/btw (only after an HTTP 404), GET /v1/board/{project}/read,
POST /v1/board/{project}/append, GET /v1/board/{project}/inspect. There is no launch route in the 0.1.4 contract.
Authentication is the header `X-Switchboard-Auth: <token>` (Settings.floor_acp_token); the token is never printed and
never in an error. Every failure is a SwarmError whose message is one line: `swarm: <what failed> (<status or error type>)`.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Optional

from ..core.clock import Clock, SystemClock
from ..core.config import Settings
from . import contract

FLOOR_ACP_PIN = contract.FLOOR_ACP_PIN
CAP_BYTES = 256 * 1024
AUTH_HEADER = "X-Switchboard-Auth"
BTW_PATHS = ("/btw", "/v1/btw")   # tried in order; the next one only after an HTTP 404
ROUTES = {
    "board_read": "/v1/board/{project}/read",
    "board_append": "/v1/board/{project}/append",
    "board_inspect": "/v1/board/{project}/inspect",
}
KINDS = contract._KINDS
PROJECT_RE = contract.PROJECT_RE
NOT_SET = "swarm: FLOOR_ACP_URL is not set (see docs/swarm.md, open questions)"


class SwarmError(Exception):
    """A one-line failure; the message is the whole line. `status` is the HTTP status when there was one."""

    def __init__(self, message: str, status: Optional[int] = None) -> None:
        super().__init__(message)
        self.status = status


def check_project(project: Any) -> str:
    if not isinstance(project, str) or not PROJECT_RE.fullmatch(project) or project in (".", ".."):
        raise SwarmError("swarm: invalid project name (ValueError)")
    return project


def build_entry(kind: Any, text: Any, author: Any = None, refs: Any = None) -> dict:
    """The body of an append: {kind, text, author?, refs?}; SwarmError on a bad kind or field."""
    if kind not in KINDS:
        raise SwarmError("swarm: invalid kind, expected one of %s (ValueError)" % "|".join(KINDS))
    if not isinstance(text, str) or not text.strip():
        raise SwarmError("swarm: entry text must be a non-empty string (ValueError)")
    entry = {"kind": kind, "text": text}
    if author is not None:
        if not isinstance(author, str):
            raise SwarmError("swarm: entry author must be a string (ValueError)")
        entry["author"] = author
    if refs is not None:
        if not isinstance(refs, list) or not all(isinstance(r, str) for r in refs):
            raise SwarmError("swarm: entry refs must be a list of strings (ValueError)")
        entry["refs"] = list(refs)
    return entry


class SwarmClient:
    def __init__(self, settings: Settings, opener: Callable = urllib.request.urlopen, clock: Optional[Clock] = None) -> None:
        self.settings = settings
        self.opener = opener
        self.clock = clock or SystemClock()

    def _base(self) -> str:
        if not self.settings.floor_acp_url:
            raise SwarmError(NOT_SET)
        return self.settings.floor_acp_url.rstrip("/")

    def _request(self, method: str, path: str, body: Any = None, query: Optional[dict] = None):
        data = None if body is None else json.dumps(body).encode()
        url = self._base() + path + ("?" + urllib.parse.urlencode(query) if query else "")
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Accept", "application/json")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if self.settings.floor_acp_token:   # unredirected: a redirect to another host never carries it
            req.add_unredirected_header(AUTH_HEADER, self.settings.floor_acp_token)
        return req

    def _call(self, method: str, path: str, body: Any = None, query: Optional[dict] = None) -> Any:
        """The parsed JSON answer; SwarmError with one line on any HTTP, connection, size or JSON problem."""
        req = self._request(method, path, body, query)
        try:
            with self.opener(req, timeout=self.settings.timeout_s) as resp:
                raw = resp.read(CAP_BYTES + 1)
        except urllib.error.HTTPError as err:
            if err.code == 404:
                raise SwarmError("swarm: not available on this floor-acp (%s %s)" % (method, path), 404) from None
            if err.code == 401:
                raise SwarmError("swarm: floor-acp refused the credentials (HTTP 401)", 401) from None
            raise SwarmError("swarm: floor-acp answered with an error (HTTP %d)" % err.code, err.code) from None
        except urllib.error.URLError as err:
            raise SwarmError("swarm: cannot reach floor-acp (%s)" % type(err.reason).__name__) from None
        except OSError as err:
            raise SwarmError("swarm: request failed (%s)" % type(err).__name__) from None
        if len(raw) > CAP_BYTES:
            raise SwarmError("swarm: response too large (over %d bytes)" % CAP_BYTES)
        try:
            return json.loads(raw)
        except ValueError as err:
            raise SwarmError("swarm: response is not valid JSON (%s)" % type(err).__name__) from None

    @staticmethod
    def _parse(parser: Callable, body: Any) -> Any:
        try:
            return parser(body)
        except ValueError as err:
            raise SwarmError("swarm: unexpected response shape (%s)" % type(err).__name__) from None

    @staticmethod
    def _route(name: str, project: str) -> str:
        return ROUTES[name].format(project=urllib.parse.quote(check_project(project), safe=""))

    def board(self, project: str, limit: Optional[int] = None, kind: Optional[str] = None) -> list:
        query = {k: v for k, v in (("limit", limit), ("kind", kind)) if v is not None}
        return self._parse(contract.parse_board, self._call("GET", self._route("board_read", project), query=query))

    def btw(self, project: str, question: str) -> dict:
        check_project(project)
        body = {"project": project, "question": question}
        for i, path in enumerate(BTW_PATHS):
            try:
                answer = self._call("POST", path, body)
            except SwarmError as err:
                if err.status == 404 and i + 1 < len(BTW_PATHS):
                    continue
                raise
            return self._parse(contract.parse_btw, answer)
        raise SwarmError("swarm: not available on this floor-acp (POST %s)" % BTW_PATHS[-1], 404)   # unreachable

    def append(self, project: str, kind: Any, text: Any, author: Any = None, refs: Any = None) -> dict:
        entry = build_entry(kind, text, author, refs)
        return self._parse(contract.parse_append, self._call("POST", self._route("board_append", project), entry))

    def inspect(self, project: str) -> dict:
        return self._parse(contract.parse_inspect, self._call("GET", self._route("board_inspect", project)))
