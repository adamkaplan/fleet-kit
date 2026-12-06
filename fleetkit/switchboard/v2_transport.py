"""The pure request/response shaping of bin/switchboard/v2_transport.py (strangler copy; parity tests in tests/switchboard/test_fleetkit_v2_transport.py).

Here: V2Error (the error a v2 call raises, with its message), `without` (the stable part of a status body as sorted JSON) and
`valid_description` (the one-line rule for a synthetic message). No network, file or clock is touched, and no process setting is read.
Differences from the real code: `_without` is public as `without`.
Status: temporary strangler copy; see docs/fleetkit-cutover.md (v2_transport).
Not here: _one_line (needs decision_core), state_write, refuse_real_opencode_under_test, v2_service_file (reads the process setting), V2Http, V2Breaker and V2Client (network, processes, clock).
"""
from __future__ import annotations

import json

DESCRIPTION_MAX = 200  # characters of the one line v2's TUI shows for a synthetic message


class V2Error(Exception):
    """A v2 call that did not return usable JSON (reason, status, detail)."""

    def __init__(self, reason, status=None, detail=None):
        self.reason = reason
        self.status = status
        self.detail = detail
        text = reason if status is None else "%s %s" % (reason, status)
        super().__init__("%s: %s" % (text, detail) if detail else text)


def without(body, *names):
    """`body` (a dict) as sorted JSON without the top-level `names`."""
    return json.dumps({k: v for k, v in body.items() if k not in names}, sort_keys=True)


def valid_description(text):
    return isinstance(text, str) and bool(text.strip()) and len(text) <= DESCRIPTION_MAX \
        and "\n" not in text and "\r" not in text
