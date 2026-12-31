"""status_render: the concise default output of `fleet-switchboard status`: four column-aligned sections from data the status command already gathered.

Pure functions (no network, no clock, no file reads) except `collect_files`, which reads two small state files. `fleet-switchboard status --verbose`
prints the long legacy report instead."""
import datetime
import importlib.util
import json
import os
import time

RECENT_CAP = 5
SYNC_MAX = 200
ACTIVE_STATES = ("running", "queued", "pending", "starting", "active")
DONE_STATES = ("completed", "failed", "done", "error")
ENDED_CLOUD_STATES = ("completed", "failed", "done", "error", "retired", "rejected", "cancelled")


def _health():
    spec = importlib.util.spec_from_file_location("switchboard_health", os.path.join(os.path.dirname(os.path.realpath(__file__)), "switchboard_health.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _cell(value, limit=60):
    text = " ".join(str(value if value is not None else "").split())
    return text[:limit]


def table(rows, indent="  "):
    """Left-aligned columns, each as wide as its longest cell; the last column is not padded."""
    rows = [[_cell(c) or "-" for c in row] for row in rows]
    if not rows:
        return []
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    return [(indent + "  ".join(c.ljust(widths[i]) for i, c in enumerate(r))).rstrip() for r in rows]


def _section(title, lines):
    return [title] + lines


def is_caretaker(row):
    """True for a floor-live or cloud record row that is a cloud Caretaker (an orchestrator), not an author or swarm worker. The one definition for floor rows; agent observations use fleet.role."""
    if not isinstance(row, dict):
        return False
    return (
        row.get("mode") == "orchestrator"
        or row.get("agent") in ("caretaker", "orchestrator")
        or row.get("role") in ("caretaker", "orchestrator")
        or str(row.get("session") or row.get("name") or row.get("worker") or "").startswith("ct-")
    )


def _unknown_line(reason):
    text = _cell(reason, 120)
    return "  unknown (%s)" % text if text else "  unknown"


def caretakers_section(agents, floor_rows=(), unknown_reason=None):
    """`agents`: observation dicts ({"name", "status", "fleet": {...}}) whose role is caretaker; `floor_rows`: floor-live/cloud rows where is_caretaker holds."""
    rows = []
    named = {str(a.get("name")) for a in agents if isinstance(a, dict) and (a.get("fleet") or {}).get("role") == "caretaker"}
    seen_floor = set()
    for r in sorted((r for r in floor_rows if is_caretaker(r)), key=lambda r: str(r.get("name") or r.get("worker") or r.get("session"))):
        label = str(r.get("name") or r.get("worker") or r.get("session") or "")
        sess = str(r.get("session") or "")
        if label in named or label in seen_floor or (sess and sess in seen_floor):
            continue
        seen_floor.add(label)
        if sess:
            seen_floor.add(sess)
        rows.append([label, r.get("repo"), _state(r) or r.get("status") or "running", r.get("rounds", r.get("round"))])
    for seen in sorted((a for a in agents if isinstance(a, dict) and (a.get("fleet") or {}).get("role") == "caretaker"), key=lambda a: str(a.get("name"))):
        fleet = seen.get("fleet") or {}
        rows.append([seen.get("name"), fleet.get("repo"), seen.get("status"), fleet.get("rounds", fleet.get("round"))])
    if not rows:
        return _section("Caretakers", [_unknown_line(unknown_reason) if unknown_reason else "  none"])
    return _section("Caretakers", table([["NAME", "REPO", "STATE", "ROUNDS"]] + rows))


def _state(row):
    return str(row.get("state") or ("running" if row.get("busy") else "")).lower()


def _order(row):
    t = row.get("finished_at") or row.get("ended_at") or row.get("started_at")
    return t if isinstance(t, (int, float)) and not isinstance(t, bool) else 0


def workers_section(rows, cap=RECENT_CAP, unknown_reason=None):
    """`rows`: the floor-live.json + active cloud session rows. Running/queued first, then the last `cap` completed or failed ones."""
    total = len(rows)
    rows = [r for r in rows if isinstance(r, dict) and not is_caretaker(r)]
    active = [r for r in rows if _state(r) in ACTIVE_STATES]
    done = sorted((r for r in rows if _state(r) in DONE_STATES), key=_order)[-cap:] if cap else []
    if not active and not done:
        return _section("Active Cloud Workers", [_unknown_line(unknown_reason) if unknown_reason else "  none"])
    body = [[r.get("name") or r.get("worker"), r.get("repo"), _state(r), r.get("rounds", r.get("round")), "", ""] for r in active]
    body += [[r.get("name") or r.get("worker"), r.get("repo"), _state(r), r.get("rounds", r.get("round")), "rc=" + _cell(r.get("rc"), 10), "sha=" + _cell(r.get("landed_sha"), 12)]
             for r in done]
    running = sum(1 for r in active if _state(r) in ("running", "active"))
    queued = sum(1 for r in active if _state(r) == "queued")
    other = len(active) - running - queued
    title = "Active Cloud Workers (%d running, %d queued%s)" % (running, queued, ", %d starting" % other if other else "")
    lines = _section(title, table([["NAME", "REPO", "STATE", "ROUNDS", "RC", "LANDED"]] + body))
    if total >= SYNC_MAX:
        lines.insert(1, "  (the Floor sync holds its maximum of %d sessions: older ones may be missing)" % SYNC_MAX)
    return lines


def _age(seconds):
    seconds = int(seconds)
    return "%ds" % seconds if seconds < 120 else "%dm" % (seconds // 60) if seconds < 7200 else "%dh" % (seconds // 3600)


def health_section(now, mtimes, local_operators=0, relay=None):
    """`relay`: {"ok", "source", "age_s"} probed by the caller, or None to judge by the relay mtime alone. One line for the cluster relay, one for floor-live (both through switchboard_health.check_freshness), and a local-operators line when there are any."""
    bad = dict(_health().check_freshness(now, mtimes))
    lines = []
    for label, key in (("cluster relay", "relay"), ("floor-live", "floor-live")):
        if key == "relay" and relay is not None:
            age = relay.get("age_s")
            if not relay.get("ok"):
                state = "missing"
            elif age is not None and age > _health().STALL_BOUND_S:
                state = "stale: %s old (via %s)" % (_age(age), relay.get("source"))
            else:
                state = "ok via %s%s" % (relay.get("source"), " (%s old)" % _age(age) if age is not None else "")
        elif key in bad:
            state = bad[key]
        else:
            state = "fresh (%s old)" % _age(now - mtimes[key])
        lines.append(label + "  " + state)
    width = max(len(x.split("  ")[0]) for x in lines + (["local operators"] if local_operators else []))
    out = ["  " + x.split("  ", 1)[0].ljust(width) + "  " + x.split("  ", 1)[1] for x in lines]
    if local_operators:
        out.append("  " + "local operators".ljust(width) + "  %d" % local_operators)
    return _section("Relay & Local Health", out)


def decisions_section(decisions):
    """One compact count line; zero counts and empty parts are left out."""
    d = decisions or {}
    if d.get("stale"):
        return _section("Decisions / Waiting", ["  " + _cell(d.get("message") or "decisions file is stale", 120)])
    tiers = d.get("by_tier") or {}
    parts = [("%d waiting on you" % (tiers.get("human", 0) if tiers else d.get("count", 0)), tiers.get("human", 0) if tiers else d.get("count", 0))]
    parts.append(("%d with the Chief of Staff" % tiers.get("cos", 0), tiers.get("cos", 0)))
    parts += [("%d with an orchestrator" % n, n) for t, n in sorted(tiers.items()) if t not in ("human", "cos")]
    parts.append(("%d unreadable source(s)" % d.get("errors", 0), d.get("errors", 0)))
    shown = [text for text, n in parts if n]
    return _section("Decisions / Waiting", ["  " + (", ".join(shown) if shown else "nothing waiting")])


def _parse_iso_epoch(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.datetime.fromisoformat(value.strip().replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _merge_floor_and_cloud(floor_rows, cloud_rows, now):
    """Merge floor-live rows with active local cloud records (e.g. queue-transport Caretakers not yet mirrored into floor-live.json)."""
    merged = list(floor_rows or ())
    seen_keys = set()
    for r in merged:
        if not isinstance(r, dict):
            continue
        for k in ("session", "name", "worker", "work_id"):
            v = r.get(k)
            if v:
                seen_keys.add(str(v))
    for rec in cloud_rows or ():
        if not isinstance(rec, dict):
            continue
        if rec.get("ended_at") or rec.get("finished_at"):
            continue
        st = str(rec.get("state") or rec.get("status") or "").lower()
        if st in ENDED_CLOUD_STATES:
            continue
        dl = _parse_iso_epoch(rec.get("hard_deadline"))
        if dl is not None and now and dl <= now:
            continue
        name = str(rec.get("name") or rec.get("worker") or rec.get("session") or "")
        sess = str(rec.get("session") or "")
        wid = str(rec.get("work_id") or "")
        if not name and not sess:
            continue
        if (name and name in seen_keys) or (sess and sess in seen_keys) or (wid and wid in seen_keys):
            continue
        row = dict(rec)
        if not row.get("name"):
            row["name"] = name or sess
        if st in ("", "exec_http_unsupported"):
            ts = _parse_iso_epoch(rec.get("started_at")) or _parse_iso_epoch(rec.get("_record_mtime"))
            age_part = ", %s old" % _age(max(0, now - ts)) if (now and ts is not None) else ""
            row["state"] = "unknown (local record%s)" % age_part
            row["_unconfirmed_local"] = True
        merged.append(row)
        for v in (name, sess, wid):
            if v:
                seen_keys.add(v)
    return merged


def _floor_unknown_reason(data):
    """Non-empty reason string when live Floor/source status is unreadable or incomplete (never claim 'none' when sources cannot be read)."""
    problems = [str(p) for p in (data.get("floor_problems") or ()) if p]
    if problems:
        return problems[0]
    now = data.get("now") or 0
    mtimes = data.get("mtimes") or {}
    if now and mtimes is not None:
        bad = dict(_health().check_freshness(now, mtimes))
        if "floor-live" in bad and mtimes:
            return "floor-live %s" % bad["floor-live"]
    decisions = data.get("decisions") or {}
    if decisions.get("stale"):
        return decisions.get("message") or "decisions file is stale"
    errs = int(decisions.get("errors") or 0)
    if errs > 0:
        return "%d unreadable source(s)" % errs
    return None


def render_status(data):
    """`data`: {"agents": [observation dicts], "floor_rows": [...], "cloud_rows": [...], "floor_problems": [...], "now": epoch, "mtimes": {"relay", "floor-live"}, "local_operators": int, "decisions": {...}}."""
    now = data.get("now") or 0
    combined_rows = _merge_floor_and_cloud(data.get("floor_rows") or [], data.get("cloud_rows") or [], now)
    unknown_reason = _floor_unknown_reason(data)
    worker_unknown = unknown_reason
    if not worker_unknown and any(is_caretaker(r) and r.get("_unconfirmed_local") for r in combined_rows):
        worker_unknown = "cloud caretaker present in local records; floor-live has no rows"
    blocks = [caretakers_section(data.get("agents") or [], combined_rows, unknown_reason=unknown_reason),
              workers_section(combined_rows, unknown_reason=worker_unknown),
              health_section(now, data.get("mtimes") or {}, data.get("local_operators") or 0, data.get("relay")),
              decisions_section(data.get("decisions"))]
    return "\n\n".join("\n".join(b) for b in blocks)


def collect_cloud_records(state_dir):
    """Read local cloud worker/caretaker records from `<state_dir>/cloud/*.json` (local reads only, never raises)."""
    cloud_dir = os.path.join(str(state_dir), "cloud")
    if not os.path.isdir(cloud_dir):
        return [], []
    rows, problems = [], []
    try:
        names = sorted(os.listdir(cloud_dir))
    except OSError as err:
        return [], ["cloud records dir unreadable (%s)" % type(err).__name__]
    for fn in names:
        if not fn.endswith(".json"):
            continue
        path = os.path.join(cloud_dir, fn)
        try:
            st = os.stat(path)
            with open(path, encoding="utf-8") as fh:
                doc = json.load(fh)
        except (OSError, ValueError) as err:
            problems.append("cloud record %s unreadable (%s)" % (fn, type(err).__name__))
            continue
        if isinstance(doc, dict):
            if not doc.get("name"):
                doc["name"] = fn[:-5]
            doc.setdefault("_record_mtime", st.st_mtime)
            rows.append(doc)
    return rows, problems


def collect_status_state(state_dir):
    """(floor rows, mtimes, floor_problems, cloud_rows) from the state directory. Local reads only."""
    health = _health()
    rows, problems = health._sessions(str(state_dir))
    mtimes = {}
    for name in health.NAMES:
        try:
            m = health._mtime(str(state_dir), name)
        except OSError:
            m = None
        if m is not None:
            mtimes[name] = m
    cloud_rows, cloud_problems = collect_cloud_records(state_dir)
    return rows, mtimes, list(problems) + list(cloud_problems), cloud_rows


def collect_files(state_dir):
    """(floor rows, mtimes) from the state directory: floor-live.json and the mtimes of relay and floor-live. Local reads only."""
    rows, mtimes, _problems, _cloud = collect_status_state(state_dir)
    return rows, mtimes
