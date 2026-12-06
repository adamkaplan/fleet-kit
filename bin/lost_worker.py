"""A lost worker is told to its lane and the Chief of Staff, once, with its cause (ask #1481, plan sha256:9c19b12f...).

One detector in the daemon's pass. It READS records the switchboard already keeps and sends messages; it changes no worker, pod, label or record
(its own small state file `lost-workers.json` apart), and a message that cannot be sent is audited once and never stops the pass.

Division with #1480: the cloud launcher's sender tells for every cloud worker the launcher ends (a stop line). This detector sends for what no stop
line announces. The kinds (`KINDS`):

- `pod_no_stop`: a cloud pod with a `cloud.created` line, its hard deadline passed, and NO stop line in the switchboard audit and none in the launcher
  audit (`cw-cloud/audit.jsonl`, action `stop`, ok), and no final report line (launcher action `report`). A stop of any reason, `done` included, is
  never alerted here (a clean end, or the launcher's own sender).
- `local_worker`: a local worker seen alive (`alive`: name -> lane and ask, built by the daemon through `boss_name`) in an earlier pass that is gone and is not retired in the registry.
- `refused_launch`: a `cloud.create_failed` line of the switchboard audit.
- `reaper_missed`: a failed line of the reaper's own login refresh in the launcher audit (runtime id `reaper`, `ok` false): the reaper could not pass.

Each loss is alerted ONCE (`alerted` in `lost-workers.json`, kept across restarts), to the launching lane (the record's `reports_to`) and to the Chief of
Staff (one message when they are the same agent). The text names the worker, the ask, the kind, the last event time and the evidence line, and says
whether the ask was lost before (`repeat`, with the number of earlier lost workers of the same ask).

The audits are read from a stored byte position (at most READ_BYTES a pass; a file that shrank is read from its start), never in full each pass.
Pure text handling: audit lines are untrusted text, cut to one short line.
"""

import json
import os
import re

STATE_FILE = "lost-workers.json"
KINDS = ("pod_no_stop", "local_worker", "refused_launch", "reaper_missed")
READ_BYTES = 1 << 20          # most one audit file gives a pass
FIRST_BYTES = 4 << 20         # a first pass looks at most this far back
ALERTED_MAX = 2000
PASS_CAP = 10                 # individual alerts a pass sends; the rest are rolled up and alerted on the following passes
RECENT_SECONDS = 3600         # with no usable memory, only workers created in the last hour are alerted
NAME_MAX = 80
SEEN_MAX = 500
EVIDENCE_MAX = 200
REAPER_ID = "reaper"
SLOW_WINDOW = 7200            # the reaper's slow passes of the last two hours say how late a stop may be
SLOW_MAX = 50                 # most slow passes kept
REAPER_PASS = 60              # the reaper's pass interval (the launcher's once-a-minute floor, REAP_FLOOR_SECONDS); a copy: this module does not import the launcher
GRACE = 10 * REAPER_PASS      # 600 s (#2255 plan): ten reaper passes after the hard deadline before a pod with no stop line is lost (room for a slow pass and a stop that lands late); a real loss is told at most this much later
SLOW_RE = re.compile(r"the pass took (\d{1,7}) seconds \(limit (\d{1,7})\)")

_PROC_ALERTED = {}            # per memory path: keys this process already alerted or skipped: survives a memory file that cannot be saved or set aside
_PROC_AUDITED = set()          # memory paths whose memory-only audit line this process already wrote (once per path)

NEEDS = ("parse_iso", "_one_line", "parse_bounded")


_FLEETKIT_LOST_WORKER = []   # fk-t90: [module or None] once resolved (docs/fleetkit-cutover.md); tests reset it by slice assignment
_MUTATES_STATE = ("_note_slow", "_sanitize", "_reaper")   # the functions that change their `state` argument in place


def _fleetkit_lost_worker():
    """fleetkit.switchboard.lost_worker, or None when it does not import. Resolved once, never raises (the reminders idiom)."""
    if _FLEETKIT_LOST_WORKER:
        return _FLEETKIT_LOST_WORKER[0]
    found = None
    import sys as _s
    try:
        for attempt in (1, 2):
            try:
                found = __import__("fleetkit.switchboard.lost_worker", fromlist=["text_of"])
                break
            except ImportError:
                root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                if attempt == 2 or root in _s.path:
                    raise
                _s.path.insert(0, root)
    except Exception as err:   # absent fleetkit is the documented legacy case; any other import failure is said once
        found = None
        if not (isinstance(err, ModuleNotFoundError) and str(getattr(err, "name", "")).startswith("fleetkit")):
            _s.stderr.write("fleetkit.switchboard.lost_worker did not import (%s: %s); the legacy bodies answer\n" % (type(err).__name__, err))
    _FLEETKIT_LOST_WORKER.append(found)
    return found


def _via_fleetkit_lost_worker(name, legacy, *args):
    """The fleetkit function when there is one, else the legacy body. Every fleetkit failure is noted on standard error, then the legacy body answers
    (and raises what it always raised: the module has no error class of its own). A function that changes `state` in place works on a copy first and
    puts the copy back only when fleetkit answered, so the legacy body never meets a half-changed state."""
    mod = _fleetkit_lost_worker()
    fn = getattr(mod, name, None) if mod is not None else None
    if fn is None:
        return legacy(*args)
    mutates = name in _MUTATES_STATE and args and isinstance(args[0], dict)
    work = args
    if mutates:
        import copy as _c
        work = (_c.deepcopy(args[0]),) + tuple(args[1:])
    try:
        answer = fn(*work)
    except Exception as err:
        answer = legacy(*args)   # a caller's bad argument fails here too, with the legacy error and no note: the fault is not fleetkit's
        import sys as _s
        _s.stderr.write("fleetkit %s failed (%s: %s); the legacy body answered\n" % (name, type(err).__name__, err))
        return answer
    if mutates:
        args[0].clear()
        args[0].update(work[0])
    return answer


def _clean(text, limit=EVIDENCE_MAX):
    """_clean (delegates to fleetkit when it imports)."""
    return _via_fleetkit_lost_worker("_clean", _legacy__clean, text, limit)


def _name(text):
    """A worker name for a message: control characters (NUL included) removed, at most NAME_MAX characters (delegates to fleetkit when it imports)."""
    return _via_fleetkit_lost_worker("_name", _legacy__name, text)


def _note_slow(state, item, ts):
    """A `slow-reap-pass` line of the launcher audit: [ts, N seconds] in `slow`; one that does not read as the slow-pass form marks `slow_bad` (delegates to fleetkit when it imports)."""
    return _via_fleetkit_lost_worker("_note_slow", _legacy__note_slow, state, item, ts)


def _is_slow_line(item):
    """A `slow-reap-pass` line in the slow-pass form is a slow pass, not a failed reaper line (#2101) (delegates to fleetkit when it imports)."""
    return _via_fleetkit_lost_worker("_is_slow_line", _legacy__is_slow_line, item)


def _num(value):
    """_num (delegates to fleetkit when it imports)."""
    return _via_fleetkit_lost_worker("_num", _legacy__num, value)


def _valid_record(rec, outage):
    """The cleaned `reaper_outage` / `reaper_gap` record, or None when it is malformed (the one place the record's fields are checked) (delegates to fleetkit when it imports)."""
    return _via_fleetkit_lost_worker("_valid_record", _legacy__valid_record, rec, outage)


def _table(valid):
    """A cleaner for a table: every entry whose key is a string and whose value `valid` accepts is kept, the rest dropped; a non-table is dropped whole (delegates to fleetkit when it imports)."""
    return _via_fleetkit_lost_worker("_table", _legacy__table, valid)


def _is_text(value, limit=100000):
    """_is_text (delegates to fleetkit when it imports)."""
    return _via_fleetkit_lost_worker("_is_text", _legacy__is_text, value, limit)


def _c_offsets(value):
    """_c_offsets (delegates to fleetkit when it imports)."""
    return _via_fleetkit_lost_worker("_c_offsets", _legacy__c_offsets, value)


def _c_new(value):
    """_c_new (delegates to fleetkit when it imports)."""
    return _via_fleetkit_lost_worker("_c_new", _legacy__c_new, value)


def _c_slow(value):
    """_c_slow (delegates to fleetkit when it imports)."""
    return _via_fleetkit_lost_worker("_c_slow", _legacy__c_slow, value)


def _c_outage(value):
    """_c_outage (delegates to fleetkit when it imports)."""
    return _via_fleetkit_lost_worker("_c_outage", _legacy__c_outage, value)


def _c_gap(value):
    """_c_gap (delegates to fleetkit when it imports)."""
    return _via_fleetkit_lost_worker("_c_gap", _legacy__c_gap, value)


def _c_num(value):
    """_c_num (delegates to fleetkit when it imports)."""
    return _via_fleetkit_lost_worker("_c_num", _legacy__c_num, value)


def _c_flag(value):
    """_c_flag (delegates to fleetkit when it imports)."""
    return _via_fleetkit_lost_worker("_c_flag", _legacy__c_flag, value)


def _c_never(value):
    """_c_never (delegates to fleetkit when it imports)."""
    return _via_fleetkit_lost_worker("_c_never", _legacy__c_never, value)


def _sanitize(state):
    """Malformed memory fails closed: every key is cleaned by its cleaner (a wrong type is dropped, a table is cleaned entry by entry) and the pass goes (delegates to fleetkit when it imports)."""
    return _via_fleetkit_lost_worker("_sanitize", _legacy__sanitize, state)


def _reaper(state, now):
    """Settle the reaper lines read this pass (closed rule: a failed line younger than RECENT_SECONDS joins the outage; an older one joins the gap (delegates to fleetkit when it imports)."""
    return _via_fleetkit_lost_worker("_reaper", _legacy__reaper, state, now)


def _recent(stamp, now):
    """_recent (delegates to fleetkit when it imports)."""
    return _via_fleetkit_lost_worker("_recent", _legacy__recent, stamp, now)


def _longest_slow(state, now):
    """The longest slow reaper pass of the window, or 0 when there is none or something was unreadable (delegates to fleetkit when it imports)."""
    return _via_fleetkit_lost_worker("_longest_slow", _legacy__longest_slow, state, now)


def _ask_of(name, record):
    """_ask_of (delegates to fleetkit when it imports)."""
    return _via_fleetkit_lost_worker("_ask_of", _legacy__ask_of, name, record)


def _iso(epoch):
    """_iso (delegates to fleetkit when it imports)."""
    return _via_fleetkit_lost_worker("_iso", _legacy__iso, epoch)


def text_of(loss, earlier):
    """text_of (delegates to fleetkit when it imports)."""
    return _via_fleetkit_lost_worker("text_of", _legacy_text_of, loss, earlier)


def stopped_cleanly(state, loss):
    """#2202: True when the launcher audit or run record (folded into `stop`) shows an ok stop at or after the loss's last event (delegates to fleetkit when it imports)."""
    return _via_fleetkit_lost_worker("stopped_cleanly", _legacy_stopped_cleanly, state, loss)


def launcher_audit_path(env=None):
    env = os.environ if env is None else env
    return env.get("CW_CLOUD_AUDIT") or os.path.join(env.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "cw-cloud", "audit.jsonl")


def _legacy__clean(text, limit=EVIDENCE_MAX):
    return re.sub(r"[\x00-\x1f\x7f-\x9f]+", " ", str(text)).strip()[:limit]


def _legacy__name(text):
    """A worker name for a message: control characters (NUL included) removed, at most NAME_MAX characters."""
    return re.sub(r"[\x00-\x1f\x7f-\x9f]+", "", str(text))[:NAME_MAX]


def _load(sb, path):
    """(state, status): status is `none` (no file: the first pass ever), `corrupt` (a file that cannot be read as a memory) or `ok`."""
    if not os.path.lexists(path):
        return {}, "none"
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = sb.parse_bounded(handle.read(READ_BYTES))
        if isinstance(data, dict):
            data.pop("_gap_ready", None)   # a working flag of one pass, never memory
            return data, "ok"
    except Exception:
        pass
    return {}, "corrupt"


def _save(path, state):
    tmp = "%s.tmp" % path
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(state, handle, sort_keys=True)
        handle.flush()
        os.fsync(handle.fileno())
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def _read_new(sb, path, state, key):
    """The new complete lines of an audit file since the stored position (bounded). Never raises; unreadable gives no lines."""
    offsets = state.setdefault("offsets", {})
    try:
        size = os.stat(path).st_size
        start = offsets.get(key)
        if not isinstance(start, int) or start > size or start < 0:
            start = max(0, size - FIRST_BYTES) if start is None else 0
        with open(path, "rb") as handle:
            handle.seek(start)
            raw = handle.read(READ_BYTES)
    except OSError:
        return []
    end = raw.rfind(b"\n")
    if end < 0:
        if len(raw) < READ_BYTES:
            return []
        end = len(raw) - 1   # one line longer than the bound: skipped whole
    offsets[key] = start + end + 1
    lines = []
    for chunk in raw[:end + 1].split(b"\n"):
        try:
            item = sb.parse_bounded(chunk.decode("utf-8", "replace"))
        except Exception:
            continue
        if isinstance(item, dict):
            lines.append((item, _clean(chunk.decode("utf-8", "replace"))))
    return lines


def _legacy__note_slow(state, item, ts):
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


def _legacy__is_slow_line(item):
    """A `slow-reap-pass` line in the slow-pass form is a slow pass, not a failed reaper line (#2101)."""
    return item.get("action") == "slow-reap-pass" and isinstance(item.get("reason"), str) and SLOW_RE.fullmatch(item["reason"]) is not None


def _fold(state, sb, lines, source):
    """Fold audit lines into the per-worker facts: created, stopped, reported, refused launches, reaper failures."""
    created, stop, report = state.setdefault("created", {}), state.setdefault("stop", {}), state.setdefault("report", {})
    active = state.setdefault("active", {})   # the newest sign of life per pod: a launcher action (not the reaper's) or a push_watch line
    for item, raw in lines:
        ts = sb.parse_iso(item.get("ts")) if isinstance(item.get("ts"), str) else None
        if ts is None:
            continue
        if source == "switchboard":
            name, event, detail = item.get("subject"), item.get("event"), item.get("detail") if isinstance(item.get("detail"), dict) else {}
            if not isinstance(name, str) or not name:
                continue
            if event == "cloud.created":
                created[name] = {"at": ts, "deadline": sb.parse_iso(detail.get("hard_deadline")) if isinstance(detail.get("hard_deadline"), str) else None,
                                 "line": raw}
            elif event == "push_watch.sent":
                active[name] = max(ts, active.get(name, 0))
            elif event == "cloud.stopped":
                stop[name] = max(ts, stop.get(name, 0))
            elif event == "cloud.create_failed":
                state.setdefault("refused", {})["%s@%s" % (name, item["ts"])] = {"name": name, "at": ts, "line": raw, "boss": detail.get("boss") if isinstance(detail.get("boss"), str) and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", detail["boss"], re.ASCII) else None}   # a lane name as agent_presence spells it; any other text is no lane
        else:
            name, action, ok = item.get("worker"), item.get("action"), item.get("ok")
            _note_slow(state, item, ts)
            if isinstance(name, str) and name and item.get("runtime_id") != REAPER_ID:
                active[name] = max(ts, active.get(name, 0))   # any launcher action for the pod: renew, nudge, note, stop
            if item.get("runtime_id") == REAPER_ID and ok in (True, False) and not _is_slow_line(item):
                state.setdefault("reaper_new", []).append([ts, ok, _clean(item.get("reason") or action or "", 120)])   # settled by `_reaper` in this pass
            elif isinstance(name, str) and name and ok is True:
                if action == "stop":
                    stop[name] = max(ts, stop.get(name, 0))
                elif action == "report":
                    report[name] = max(ts, report.get(name, 0))
    while stop and max(len(created), len(stop)) > SEEN_MAX:   # a stopped worker leaves both tables together, before any worker with no stop (#2164)
        gone = min(stop, key=lambda k: stop[k])
        stop.pop(gone)
        created.pop(gone, None)
    for table in ("created", "stop", "report", "refused", "active"):
        data = state.get(table, {})
        while len(data) > SEEN_MAX:
            data.pop(min(data, key=lambda k: data[k]["at"] if isinstance(data[k], dict) else data[k]))


EPOCH_MAX = 4102444800        # a time in a memory record is a finite number of seconds in 0..EPOCH_MAX
COUNT_MAX = 1000000


def _legacy__num(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value and 0 <= value <= EPOCH_MAX


def _legacy__valid_record(rec, outage):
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


def _legacy__table(valid):
    """A cleaner for a table: every entry whose key is a string and whose value `valid` accepts is kept, the rest dropped; a non-table is dropped whole."""
    def clean(value):
        if not isinstance(value, dict):
            return None
        return {k: v for k, v in value.items() if isinstance(k, str) and valid(v)}
    return clean


def _legacy__is_text(value, limit=100000):
    return isinstance(value, str) and len(value) <= limit


def _legacy__c_offsets(value):
    if not isinstance(value, dict):
        return None
    return {k: v for k, v in value.items() if k in ("switchboard", "launcher") and isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 1 << 62}


def _legacy__c_new(value):
    if not isinstance(value, list):
        return None
    return [e for e in value if isinstance(e, list) and len(e) == 3 and _num(e[0]) and isinstance(e[1], bool) and _is_text(e[2])] or None


def _legacy__c_slow(value):
    if not isinstance(value, list):
        return None
    return [e for e in value if isinstance(e, list) and len(e) == 2 and _num(e[0]) and _num(e[1])][-SLOW_MAX:] or None


def _legacy__c_outage(value):
    return _valid_record(value, True)


def _legacy__c_gap(value):
    return _valid_record(value, False)


def _legacy__c_num(value):
    return value if _num(value) else None


def _legacy__c_flag(value):
    return value if isinstance(value, bool) else None


def _legacy__c_never(value):
    return None   # a legacy key (the old per-failure `reaper` table): nothing reads it, so it is dropped


# EVERY key of the memory the code reads or writes has its cleaner here, the one place a loaded memory is checked (a key not listed is dropped).
# The test derives the keys the module reads from the code and fails for one that is not listed.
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


def _legacy__sanitize(state):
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


def _legacy__reaper(state, now):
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


def _at_end(state, path, key):
    if not os.path.lexists(path):
        return True   # a missing file has nothing to read
    try:
        return state.get("offsets", {}).get(key, 0) >= os.stat(path).st_size
    except OSError:
        return False   # a file that exists and cannot be read is not at its end


def _slow_readable(path):
    return not os.path.lexists(path) or (os.path.isfile(path) and os.access(path, os.R_OK))


def _legacy__recent(stamp, now):
    return _num(stamp) and stamp >= now - SLOW_WINDOW


def _legacy__longest_slow(state, now):
    """The longest slow reaper pass of the window, or 0 when there is none or something was unreadable."""
    if _recent(state.get("slow_bad"), now):
        return 0
    return max([e[1] for e in state.get("slow", []) if e[0] >= now - SLOW_WINDOW] or [0])


def _legacy__ask_of(name, record):
    issue = record.get("issue")
    if isinstance(issue, (int, str)) and not isinstance(issue, bool) and re.fullmatch(r"[1-9][0-9]{0,9}", str(issue)):
        return "#" + str(issue)   # the issue the launch named, when the record keeps it
    for field in ("branch", "ask"):
        if isinstance(record.get(field), str) and record[field]:
            return _clean(record[field], 80)
    return name   # the worker's own full name: never stripped, so pods of one prefix are never one ask


def _load_unseen_record(sb, state_dir, name, engine=None):
    if not state_dir or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", str(name or "")):
        return {}
    try:
        with open(os.path.join(state_dir, "cloud", name + ".json"), "r", encoding="utf-8") as handle:
            got = sb.parse_bounded(handle.read(65536))
        return got if isinstance(got, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception as err:
        try:
            engine.audit.append(engine.actor, "lost_worker.record_unreadable", None, {"worker": name, "error": type(err).__name__})
        except Exception:
            pass
        return {}


def _losses(state, sb, engine, alive, now, records, state_dir=None):
    _sanitize(state)
    out = []
    longest = _longest_slow(state, now)
    for name, c in sorted(state.get("created", {}).items()):
        deadline = c.get("deadline")
        if deadline is None or now < deadline:
            continue
        if state.get("stop", {}).get(name, 0) >= c["at"] or state.get("report", {}).get(name, 0) >= c["at"]:
            continue
        if now - deadline <= GRACE:
            continue   # within the grace after the hard deadline: not lost yet (a stop runs a pass or two late)
        last_active = state.get("active", {}).get(name, 0)
        newest = max(c["at"], last_active if last_active <= now else 0)   # a sign of life dated after now (clock skew, damaged memory) is no sign: it cannot hold the notice back
        if now - newest <= GRACE and newest > c["at"]:
            continue   # a launcher action or a push within the grace: the pod still answers
        if engine_retired(engine, sb, name):
            state.setdefault("stop", {})[name] = now
            continue
        record = records.get(name) or _load_unseen_record(sb, state_dir, name, engine)
        if record.get("backend") == "floor" and (record.get("stopped_audited") or getattr(sb, "floor_session_finished", lambda *a: False)(name, record)):
            state.setdefault("stop", {})[name] = now   # Floor says the session ended: it is no lost pod
            continue
        loss = {"key": "pod_no_stop:%s:%s" % (name, c["at"]), "kind": "pod_no_stop", "name": name, "ask": _ask_of(name, record),
                "at": newest, "lane": record.get("reports_to"), "line": c["line"]}
        if now - deadline < longest:
            # late, not lost: a stop can run one reaper pass late. Its own key; ask "-" so it adds nothing to the ask's earlier-lost count.
            loss.update(key="pod_late:%s:%s" % (name, c["at"]), ask="-", text="[lost worker] %s (ask %s) late, not lost: the reaper's last pass took %d seconds; its hard deadline passed %s." % (
                _name(name), loss["ask"], longest, _iso(deadline)))
        out.append(loss)
    for key, r in sorted(state.get("refused", {}).items()):
        record = records.get(r["name"], {})
        out.append({"key": "refused_launch:" + key, "kind": "refused_launch", "name": r["name"], "ask": _ask_of(r["name"], record),
                    "at": r["at"], "lane": r.get("boss") or None, "line": r["line"]})
    outage = state.get("reaper_outage")
    if isinstance(outage, dict) and not outage.get("sent"):
        out.append({"key": "reaper_missed:outage@%s" % outage["first"], "kind": "reaper_missed", "name": REAPER_ID, "ask": "-", "at": outage["latest"],
                    "lane": None, "outage": True,
                    "line": "%d failed reaper line(s), first %s, latest %s, latest reason %s" % (outage["count"], _iso(outage["first"]), _iso(outage["latest"]), outage["reason"])})
    gap = state.get("reaper_gap")
    if isinstance(gap, dict) and gap.get("count") and state.get("_gap_ready"):
        out.append({"key": "reaper_gap:%s:%s:%d" % (gap["first"], gap["latest"], gap["count"]), "kind": "reaper_missed", "name": REAPER_ID, "ask": "-",
                    "at": gap["latest"], "lane": None, "gap": True,
                    "text": "[lost worker] reaper: %d failed reaper line(s) while the detector was down or before this pass, first %s, latest %s, latest reason %s" % (
                        gap["count"], _iso(gap["first"]), _iso(gap["latest"]), gap["reason"])})
    seen = state.setdefault("seen", {})
    if alive is not None:
        for name, info in alive.items():
            if name in records:
                continue
            state.get("gone", {}).pop(name, None)
            seen[name] = {"at": now, "lane": info.get("lane"), "ask": _clean(info.get("ask") or name, 80)}
        for name, s in sorted(seen.items()):
            if name in alive or name in state.get("gone", {}):
                continue
            if name in records:
                state.setdefault("gone", {})[name] = now
                continue
            if engine_retired(engine, sb, name):
                state.setdefault("gone", {})[name] = now
                continue
            out.append({"key": "local_worker:%s:%s" % (name, s["at"]), "kind": "local_worker", "name": name, "ask": s["ask"], "at": s["at"],
                        "lane": s["lane"], "line": "seen alive at %s, absent from discovery and not retired" % _iso(s["at"])})
        while len(seen) > SEEN_MAX:
            seen.pop(min(seen, key=lambda k: seen[k]["at"]))
    return out


def engine_retired(engine, sb, name):
    check = getattr(sb, "retired", None)
    try:
        return bool(check(engine, name)) if check else False
    except Exception:
        return False


def _legacy__iso(epoch):
    import datetime
    return datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _legacy_text_of(loss, earlier):
    repeat = ("repeat: %d earlier lost worker(s) of this ask" % earlier) if earlier else "first loss of this ask"
    kind = loss["kind"] + (" (possibly lost: absent from discovery, not known to be dead)" if loss["kind"] == "local_worker" else "")
    lane = (" lane=%s," % loss["lane"]) if loss["kind"] == "refused_launch" and loss.get("lane") else ""
    return "[lost worker] %s (ask %s) kind=%s,%s last event %s. Evidence: %s. %s." % (
        _name(loss["name"]), loss["ask"], kind, lane, _iso(loss["at"]), _clean(loss["line"]), repeat)


def run_pass(sb, engine, now, alive=None, launcher_audit=None):
    """One pass. Never raises into the caller. Returns the alerts raised this pass (a list of dicts)."""
    if getattr(engine.audit, "path", None) is None:
        return []   # no audit file to read (a stub, or none): nothing to do, nothing created
    state_dir = os.path.dirname(str(engine.audit.path))
    path = os.path.join(state_dir, STATE_FILE)
    state, status = _load(sb, path)
    if status == "corrupt":
        # An unreadable memory: this pass alerts nothing and says so once. The file is set aside, so the NEXT pass finds no memory, reads afresh
        # and writes a new one (offsets at the end of what it read, alerted empty): a corrupt file never silences alerts for ever.
        try:
            if os.path.isdir(path):
                raise OSError("a directory is not set aside")   # S11b: a directory at the memory path is memory-only mode
            os.replace(path, path + ".corrupt")
        except OSError:
            try:
                os.unlink(path)
            except OSError:
                pass
        if os.path.lexists(path):
            # S11b: corrupt AND neither written nor set aside: memory-only mode at once, one audit line per process, alerts as a first pass now.
            if path not in _PROC_AUDITED:
                _PROC_AUDITED.add(path)
                engine.audit.append(engine.actor, "lost_worker.memory_corrupt", None, {"file": STATE_FILE, "action": "cannot be set aside; memory-only mode, alerting as a first pass"})
            status = "memory_only"
        else:
            engine.audit.append(engine.actor, "lost_worker.memory_corrupt", None, {"file": STATE_FILE, "action": "nothing alerted this pass; fresh memory next pass"})
            return []
    before = json.dumps(state, sort_keys=True)   # before the cleaning: a cleaned memory is written back
    raw_keys = set(state)
    _sanitize(state)   # before the first fold: a record of the wrong type never reaches the code that adds to it
    if status == "ok" and ("offsets" not in state or ("alerted" in raw_keys and "alerted" not in state)):
        state, status = {}, "none"   # no usable positions or no usable list of what was alerted: no usable memory (recent losses only, the older marked)
    first = status in ("none", "memory_only")
    catchup = first or state.get("catchup") is True   # a catch-up: no usable memory, and every later pass until both audits are read to their end
    bad_before = state.get("slow_bad")
    _fold(state, sb, _read_new(sb, str(engine.audit.path), state, "switchboard"), "switchboard")
    _fold(state, sb, _read_new(sb, launcher_audit or launcher_audit_path(), state, "launcher"), "launcher")
    _reaper(state, now)
    at_end = _at_end(state, str(engine.audit.path), "switchboard") and _at_end(state, launcher_audit or launcher_audit_path(), "launcher")
    state["catchup"] = (first or state.get("catchup") is True) and not at_end   # set only on a pass with no usable memory; cleared only by a pass that reads both files to their end
    state["_gap_ready"] = at_end
    if state.get("slow_bad") != bad_before and _num(state.get("slow_bad")):
        engine.audit.append(engine.actor, "lost_worker.slow_pass_unreadable", None, {"why": "a slow-reap-pass line could not be read; late stops are told as lost"})
    elif not _slow_readable(launcher_audit or launcher_audit_path()) and not _recent(bad_before, now):
        state["slow_bad"] = now
        engine.audit.append(engine.actor, "lost_worker.slow_pass_unreadable", None, {"why": "the launcher audit cannot be read; late stops are told as lost"})
    records = {}
    for r in (getattr(engine, "cloud_watch", None) or {}).get("records", []):
        if isinstance(r, dict) and isinstance(r.get("worker"), str):
            records[r["worker"]] = r
    alerted = state.setdefault("alerted", {})
    alerted.update({k: v for k, v in _PROC_ALERTED.get(path, {}).items() if k not in alerted})   # what this process already alerted is never skipped or repeated
    losses = [x for x in _losses(state, sb, engine, alive, now, records, state_dir=state_dir) if x["key"] not in alerted]
    alerted = state.setdefault("alerted", {})   # #2017: _losses cleaned the memory and replaced the table: the marks of this pass go in the live one
    losses.sort(key=lambda x: (x["at"], x["key"]))
    state.pop("_gap_ready", None)
    if catchup:
        # A catch-up: only losses of the last hour are alerted; the older ones are marked, never sent (a valid memory outside one alerts every loss since).
        old = [x for x in losses if x["at"] < now - RECENT_SECONDS and x["kind"] != "reaper_missed"]
        for x in old:
            alerted[x["key"]] = {"ask": x["ask"], "at": now, "skipped": True}
        losses = [x for x in losses if x["at"] >= now - RECENT_SECONDS or x["kind"] == "reaper_missed"]
    batch, rest = losses[:PASS_CAP], losses[PASS_CAP:]
    raised = []
    for loss in batch:
        earlier = sum(1 for a in alerted.values() if a.get("ask") == loss["ask"] and loss["ask"] != "-")
        alerted[loss["key"]] = {"ask": loss["ask"], "at": now}   # marked BEFORE the send: a send that fails is not tried again (once per loss)
        text = loss.get("text") or text_of(loss, earlier)
        if loss.get("gap"):
            state.pop("reaper_gap", None)   # summed once per gap: cleared as it is sent
        if loss.get("outage") and isinstance(state.get("reaper_outage"), dict):
            state["reaper_outage"]["sent"] = True
        if loss["kind"] == "refused_launch":
            _deliver(engine, sb, loss, [loss.get("lane") or "chief-of-staff"], text)   # #2303: the launching lane only; no readable lane: the Chief of Staff alone
            raised.append(dict(loss, text=text, earlier=earlier))
            continue
        if stopped_cleanly(state, loss):
            _deliver(engine, sb, loss, [loss.get("lane")], text)   # #2202: the launcher's own records show a clean stop: the lane only
            raised.append(dict(loss, text=text, earlier=earlier))
            continue
        _deliver(engine, sb, loss, [loss.get("lane"), "chief-of-staff"], text)
        raised.append(dict(loss, text=text, earlier=earlier))
    if rest:
        text = "[lost worker] %d more lost worker(s) found; they are alerted on the following passes, %d at a time." % (len(rest), PASS_CAP)
        _deliver(engine, sb, {"name": "roll-up", "kind": "roll_up"}, ["chief-of-staff"], text)
    while len(alerted) > ALERTED_MAX:
        alerted.pop(min(alerted, key=lambda k: alerted[k]["at"]))
    _PROC_ALERTED[path] = dict(alerted)   # the trimmed set (it already holds this process's earlier keys): capped like the persisted memory
    if status == "memory_only":
        return raised   # the memory file is not written in memory-only mode
    if first or json.dumps(state, sort_keys=True) != before:
        try:
            _save(path, state)
        except OSError as err:
            engine.audit.append(engine.actor, "lost_worker.state_not_saved", None, {"why": sb._one_line(str(err), 160)})
    return raised


def _legacy_stopped_cleanly(state, loss):
    """#2202: True when the launcher audit or run record (folded into `stop`) shows an ok stop at or after the loss's last event."""
    if loss.get("kind") == "reaper_missed" or not isinstance(loss.get("lane"), str) or not loss["lane"]:
        return False
    name = loss.get("name")
    return any(isinstance(t.get(name), (int, float)) and t[name] >= loss["at"] for t in (state.get("stop", {}),))


def _deliver(engine, sb, loss, recipients, text):
    for recipient in dict.fromkeys([r for r in recipients if isinstance(r, str) and r]):
        try:
            outcome = engine.send("switchboard", recipient, text)
            if not outcome.get("sent"):
                raise RuntimeError("%s (%s)" % (outcome.get("action"), outcome.get("reason")))
        except Exception as err:
            engine.audit.append(engine.actor, "lost_worker.alert_not_sent", _name(loss["name"]),
                                {"to": recipient, "kind": loss["kind"], "why": sb._one_line(str(err), 160)})
