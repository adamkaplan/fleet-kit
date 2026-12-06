"""The pure functions of bin/switchboard/alert_labels.py (strangler copy; parity tests in tests/switchboard/test_fleetkit_alert_labels.py).

Here: `alert_line`, `k_unowned`, `one_line` (the daemon's `_one_line`, from bin/switchboard/v2_transport.py) and the ALERT_* and RED_CI_* constants.
No file, process, network or clock is touched.
Status: the legacy functions in bin/switchboard/alert_labels.py delegate here with a fallback; see docs/fleetkit-cutover.md (alert_labels).
Not here: the state classes, the passes and the fact classes (files, the engine, the clock).
"""
from __future__ import annotations

import re

ALERT_WAKE_FILE = "alert-wake.json"
ALERT_WAKES_PER_PASS = 5
ALERT_TITLE_CHARS = 100
ALERT_FACT_KEEP = 2 * 86400
ALERT_MEMORY_MAX = 5000
ALERT_KEY_RE = re.compile(r"^[^#\s]+#[0-9]+ \S.*$")
ALERT_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")

RED_CI_FILE = "red-ci.json"
RED_CI_PER_HOUR = 20
RED_CI_KEEP = 2 * 86400


def one_line(text, limit=300):
    """`text` on one line, at most `limit` characters (an ellipsis when it was cut)."""
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit - 1] + "\u2026"


def alert_line(repo, number, title, label):
    """The one line the orchestrator reads. The title is the issue author's text: one line, bounded, quoted, and data (never an instruction)."""
    return "alert issue %s#%d \"%s\" carries label %s" % (repo, number, one_line(ALERT_CONTROL_RE.sub(" ", title), ALERT_TITLE_CHARS).replace('"', "'"), label)


def k_unowned(key):
    return key.startswith("pr-unowned:")
