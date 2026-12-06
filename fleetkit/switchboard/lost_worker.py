"""The pure functions of bin/lost_worker.py, the lost-worker classification (strangler copy; parity tests in tests/switchboard/test_fleetkit_lost_worker.py).

Text cleaning, the memory-record checks (`_sanitize` and its cleaners), the reaper settling (`_reaper`, `_note_slow`), the slow-pass window,
the ask of a record, the message text and the clean-stop test. `now` is always a parameter; no file, process or clock is touched. The bodies are
the legacy ones, byte for byte.
Status: this copy is temporary; it ends with the cutover task fk-t90, which points `bin/lost_worker.py` at this module and deletes the legacy bodies.
cutover: fk-t90 (docs/swarm/fk-triage-manifest.json revision 2)
Not here: launcher_audit_path (reads the process settings and the home directory), _load, _save, _read_new, _fold, _losses, run_pass,
_deliver, engine_retired (files, audits, the engine).
"""
from __future__ import annotations

import datetime
import re

KINDS = ("pod_no_stop", "local_worker", "refused_launch", "reaper_missed")
RECENT_SECONDS = 3600
NAME_MAX = 80
EVIDENCE_MAX = 200
REAPER_ID = "reaper"
SLOW_WINDOW = 7200
SLOW_MAX = 50
SLOW_RE = re.compile(r"the pass took (\d{1,7}) seconds \(limit (\d{1,7})\)")


def _clean(text, limit=EVIDENCE_MAX):
    return re.sub(r"[\x00-\x1f\x7f-\x9f]+", " ", str(text)).strip()[:limit]


def _name(text):
    """A worker name for a message: control characters (NUL included) removed, at most NAME_MAX characters."""
    return re.sub(r"[\x00-\x1f\x7f-\x9f]+", "", str(text))[:NAME_MAX]


def _note_slow(state, item, ts):
    """A `slow-reap-pass` line of the launcher audit: [ts, N seconds] in `slow`; one that does not read as the slow-pass form marks `slow_bad`."""
    if item.get("runtime_id") != REAPER_ID or item.get("action") != "slow-reap-pass":
        return
    m = SLOW_RE.fullmatch(item["reason"]) if isinstance(item.get("reason"), str) else None
    if not m:
        state["slow_bad"] = max(ts, state.get("slow_bad", 0))
        return
    slow = [e for e in state.get("slow", []) if isinstance(e, list)] + [[ts, int(m.group(1))]]
    newest = max(e[0] for e in slow)
    state["slow"] = sorted((e for e in slow if e[0] >= newest - SLOW_WINDOW), key=lambda e: e[0])[-SLOW_MAX:]


def _is_slow_line(item):
    """A `slow-reap-pass` line in the slow-pass form is a slow pass, not a failed reaper line (#2101)."""
    return item.get("action") == "slow-reap-pass" and isinstance(item.get("reason"), str) and SLOW_RE.fullmatch(item["reason"]) is not None


EPOCH_MAX = 4102444800
COUNT_MAX = 1000000


def _num(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value and 0 <= value <= EPOCH_MAX


def _valid_record(rec, outage):
    """The cleaned `reaper_outage` / `reaper_gap` record, or None when it is malformed (the one place the record's fields are checked)."""
    if not isinstance(rec, dict) or not _num(rec.get("first")) or not _num(rec.get("latest")):
        return None
    count = rec.get("count")
    if not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= COUNT_MAX or not isinstance(rec.get("reason"), str):
        return None
    out = {"first": rec["first"], "latest": rec["latest"], "count": count, "reason": _clean(rec["reason"], 120)}
    if outage:
        if not isinstance(rec.get("sent"), bool):
            return None
        out["sent"] = rec["sent"]
        out["closed_by"] = rec.get("closed_by") if _num(rec.get("closed_by")) else None
    return out


def _table(valid):
    """A cleaner for a table: every entry whose key is a string and whose value `valid` accepts is kept, the rest dropped; a non-table is dropped whole."""
    def clean(value):
        if not isinstance(value, dict):
            return None
        return {k: v for k, v in value.items() if isinstance(k, str) and valid(v)}
    return clean


def _is_text(value, limit=100000):
    return isinstance(value, str) and len(value) <= limit


def _c_offsets(value):
    if not isinstance(value, dict):
        return None
    return {k: v for k, v in value.items() if k in ("switchboard", "launcher") and isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 1 << 62}


def _c_new(value):
    if not isinstance(value, list):
        return None
    return [e for e in value if isinstance(e, list) and len(e) == 3 and _num(e[0]) and isinstance(e[1], bool) and _is_text(e[2])] or None


def _c_slow(value):
    if not isinstance(value, list):
        return None
    return [e for e in value if isinstance(e, list) and len(e) == 2 and _num(e[0]) and _num(e[1])][-SLOW_MAX:] or None


def _c_outage(value):
    return _valid_record(value, True)


def _c_gap(value):
    return _valid_record(value, False)


def _c_num(value):
    return value if _num(value) else None


def _c_flag(value):
    return value if isinstance(value, bool) else None


def _c_never(value):
    return None


_CLEANERS = {
    "offsets": _c_offsets,
    "alerted": _table(lambda v: isinstance(v, dict) and _num(v.get("at")) and _is_text(v.get("ask"))),
    "created": _table(lambda v: isinstance(v, dict) and _num(v.get("at")) and (v.get("deadline") is None or _num(v.get("deadline"))) and _is_text(v.get("line"))),
    "stop": _table(_num),
    "report": _table(_num),
    "active": _table(_num),
    "refused": _table(lambda v: isinstance(v, dict) and _is_text(v.get("name")) and _num(v.get("at")) and _is_text(v.get("line"))),
    "seen": _table(lambda v: isinstance(v, dict) and _num(v.get("at")) and _is_text(v.get("ask")) and (v.get("lane") is None or _is_text(v.get("lane")))),
    "gone": _table(_num),
    "reaper": _c_never,
    "reaper_ok": _c_num,
    "reaper_outage": _c_outage,
    "reaper_gap": _c_gap,
    "reaper_new": _c_new,
    "catchup": _c_flag,
    "slow": _c_slow,
    "slow_bad": _c_num,
}


def _sanitize(state):
    """Malformed memory fails closed: every key is cleaned by its cleaner (a wrong type is dropped, a table is cleaned entry by entry) and the pass goes
    on (it never raises, so the detector is never wedged by one file). An unknown key is dropped."""
    for key in list(state):
        if key == "_gap_ready":
            continue
        cleaner = _CLEANERS.get(key)
        value = cleaner(state[key]) if cleaner else None
        if value is None:
            state.pop(key)
        else:
            state[key] = value


def _reaper(state, now):
    """Settle the reaper lines read this pass (closed rule: a failed line younger than RECENT_SECONDS joins the outage; an older one joins the gap
    summary and is never an alert of its own; an ok line closes the outage). Limits: a late line older than the window is summed, not alerted. A malformed
    record is dropped (fails closed: no alert from it)."""
    _sanitize(state)
    events = sorted((e for e in state.pop("reaper_new", []) if isinstance(e, list) and len(e) == 3 and _num(e[0])), key=lambda e: e[0])
    for ts, ok, reason in events:
        outage = state.get("reaper_outage")
        if ok:
            state["reaper_ok"] = max(ts, state.get("reaper_ok", 0))
            if isinstance(outage, dict) and outage.get("closed_by") is None and ts >= outage.get("latest", 0):
                outage["closed_by"] = ts
        elif ts < now - RECENT_SECONDS:
            gap = state.get("reaper_gap")
            if not isinstance(gap, dict):
                gap = state["reaper_gap"] = {"count": 0, "first": ts, "latest": ts, "reason": reason}
            gap["count"] += 1
            gap["first"] = min(gap["first"], ts)
            if ts >= gap["latest"]:
                gap["latest"], gap["reason"] = ts, reason
        elif isinstance(outage, dict) and (outage.get("closed_by") is None or ts <= outage["closed_by"]):
            outage["count"] += 1
            outage["first"] = min(outage["first"], ts)
            if ts >= outage["latest"]:
                outage["latest"], outage["reason"] = ts, reason
        else:
            state["reaper_outage"] = {"first": ts, "latest": ts, "count": 1, "reason": reason, "sent": False, "closed_by": None}


def _recent(stamp, now):
    return _num(stamp) and stamp >= now - SLOW_WINDOW


def _longest_slow(state, now):
    """The longest slow reaper pass of the window, or 0 when there is none or something was unreadable."""
    if _recent(state.get("slow_bad"), now):
        return 0
    return max([e[1] for e in state.get("slow", []) if e[0] >= now - SLOW_WINDOW] or [0])


def _ask_of(name, record):
    issue = record.get("issue")
    if isinstance(issue, (int, str)) and not isinstance(issue, bool) and re.fullmatch(r"[1-9][0-9]{0,9}", str(issue)):
        return "#" + str(issue)   # the issue the launch named, when the record keeps it
    for field in ("branch", "ask"):
        if isinstance(record.get(field), str) and record[field]:
            return _clean(record[field], 80)
    return name


def _iso(epoch):
    return datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def text_of(loss, earlier):
    repeat = ("repeat: %d earlier lost worker(s) of this ask" % earlier) if earlier else "first loss of this ask"
    kind = loss["kind"] + (" (possibly lost: absent from discovery, not known to be dead)" if loss["kind"] == "local_worker" else "")
    lane = (" lane=%s," % loss["lane"]) if loss["kind"] == "refused_launch" and loss.get("lane") else ""
    return "[lost worker] %s (ask %s) kind=%s,%s last event %s. Evidence: %s. %s." % (
        _name(loss["name"]), loss["ask"], kind, lane, _iso(loss["at"]), _clean(loss["line"]), repeat)


def stopped_cleanly(state, loss):
    """#2202: True when the launcher audit or run record (folded into `stop`) shows an ok stop at or after the loss's last event."""
    if loss.get("kind") == "reaper_missed" or not isinstance(loss.get("lane"), str) or not loss["lane"]:
        return False
    name = loss.get("name")
    return any(isinstance(t.get(name), (int, float)) and t[name] >= loss["at"] for t in (state.get("stop", {}),))
