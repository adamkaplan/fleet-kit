"""fleet_hud_view: the Fleet HUD view-model, composed from the landed HUD modules (no new rules here).

`build_view(rows, caretakers, now, health=None, budget=None)` is pure (no I/O, never raises, an unknown field is None). `rows` are Floor
controller rows or floor-live rows; the Caretaker rows (status_render.is_caretaker) become `caretakers`, the rest are the work tiles and the
velocity. `caretakers` optionally maps a repo to its owning Caretaker name (a Caretaker row of the same repo is the default owner).
`health` is an optional list of (name, reason) pairs from switchboard_health; without it the idle Caretakers are computed here.
`collect` is the I/O half: floor-live.json plus GET /v1/floor/sessions?limit=50 (bin/floor_status.py), merged by session id; a failed fetch
never raises and is named in the view (`sessions_source`, `fetch_error`). `run` is the CLI half: it prints or writes the view; a fault in it is raised, not hidden.
Border of a tile: the Caretaker whose repo equals the session's repo, else the one named like the branch prefix, else neutral."""
import importlib.util
import json
import os
import re
import sys
import threading


def _sibling(name, folder="."):
    spec = importlib.util.spec_from_file_location(name, os.path.join(os.path.dirname(os.path.abspath(__file__)), folder, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_tiles, _velocity, _render, _health = (_sibling(n) for n in ("fleet_hud_tiles", "fleet_hud_velocity", "status_render", "switchboard_health"))
LIMIT, TIMEOUT_S = 50, 5
SWARM_FILE, SWARM_DESC_FILE = "swarm.json", "swarm-description.json"   # both in the state dir; the first is written by the `swarm` CLI
COST_KEYS = ("execution_cost", "coordination_cost", "coordination_share", "cached_tokens", "prompt_tokens", "cache_hit_ratio")
KINDS = ("obs", "ruled_out", "claim", "done")
BOTH, LIVE_ONLY = "floor-controller+floor-live", "floor-live"


def _named(row):
    """The row with `name` filled from session_id, so the Caretaker test (name or session) reads controller rows too."""
    return dict(row, name=row.get("name") or row.get("session_id"))


def _derived_name(sid):
    """`ct-widget-api-p3ok` -> `widget-api`; the raw id when nothing is left."""
    sid = str(sid)
    return re.sub(r"-p[a-z]*\d[0-9a-z]*$", "", sid[3:] if sid.startswith("ct-") else sid) or sid


def _legacy_merge_caretakers(rows):
    """One row per Caretaker, by session id (`session` on floor-live rows, `session_id` on controller rows). The floor-live row wins for
    name/repo/agent, the controller row for state/round_num/rounds/updated_at. A controller-only row is named by its id with the `ct-`
    prefix and the trailing `-p<suffix>` stripped (`ct-widget-api-p3ok` -> `widget-api`, the raw id if that is empty; a suffix is `p`
    plus letters/digits with at least one digit, so `ct-widget-pool` is kept whole), and so also
    merges with a friendly-named row of that name. `rows` are Caretaker rows only (workers are not passed in)."""
    cts, seen = [], {}
    for r in rows:
        sid = r.get("session") or r.get("session_id") or r.get("name")
        ctl = not r.get("session") and bool(r.get("session_id"))
        name = _derived_name(sid) if ctl else r.get("name") or sid
        row = dict(r, name=name)
        old = seen.get((0, sid)) or seen.get((1, name))
        if old is None:
            cts.append(row)
            old = seen[(0, sid)] = seen[(1, name)] = row
            continue
        live, ctrl = (old, row) if r.get("session_id") else (row, old)
        old.update(dict(live, **{k: ctrl[k] for k in ("state", "round_num", "rounds", "updated_at") if ctrl.get(k) is not None}))
        seen[(0, sid)] = seen[(1, name)] = old
    return cts


def _caretaker(row, now, accent, status):
    rounds = row.get("round_num", row.get("rounds"))
    name = row.get("name")
    issue = row.get("issue")
    return {"name": name, "repo": row.get("repo"), "issue": issue if isinstance(issue, int) and not isinstance(issue, bool) else None,
            "state": row.get("state"), "rounds": rounds, "key": _tiles.caretaker_key(name, status), "accent": accent}


def _owner(row, cts_by_repo, names):
    """The Caretaker name owning a session: same repo, else named like the branch prefix, else None."""
    repo = row.get("repo")
    if repo and repo in cts_by_repo:
        return cts_by_repo[repo]
    branch = row.get("branch") or row.get("ref")
    prefix = branch.split("/")[0].lower() if isinstance(branch, str) and "/" in branch else ""
    return next((n for n in names if prefix and n.lower() == prefix), None)


def _tiles_and_status(workers, cts_by_repo, names):
    """(tiles, {caretaker name: [tile statuses of its sessions]}); work_tiles owns the border, given an owner per session id."""
    owner_of = {_tiles._name(w): _owner(w, cts_by_repo, names) for w in workers}
    status = {}
    for w in workers:
        if owner_of[_tiles._name(w)]:
            status.setdefault(owner_of[_tiles._name(w)], []).append(_tiles.tile_status(w))
    return _tiles.work_tiles(workers, {k: v for k, v in owner_of.items() if k and v}), status


def _idle(now, caretakers, workers, owners):
    """Names of Caretakers with open work and no active worker; a Caretaker with no clock is unknown, not idle."""
    cts = [dict(c, updated_at=_tiles._epoch(c.get("updated_at"))) for c in caretakers]
    ws = [dict(w, caretaker=owners.get(w.get("repo"))) for w in workers]
    return [n for n, reason in _health.check_idle_caretakers(now, cts, ws) if "no numeric" not in reason]


def _build(rows, caretakers, now, health, budget, source=LIVE_ONLY, error=None):
    rows = [_named(r) for r in _velocity._rows(rows)]
    cts = merge_caretakers([r for r in rows if _render.is_caretaker(r)])
    workers = [r for r in rows if not _render.is_caretaker(r)]
    owners = {c.get("repo"): c["name"] for c in cts if c.get("repo") and c.get("name")}
    owners.update(caretakers if isinstance(caretakers, dict) else {})
    epoch = _tiles._epoch(now)
    vel = _velocity.velocity(workers, now, budget)
    idle = [n for n, _ in health] if isinstance(health, list) else _idle(epoch, cts, workers, owners) if epoch is not None else []
    tiles, status = _tiles_and_status(workers, owners, [c["name"] for c in cts if c.get("name")])
    return {"generated_at": epoch, "caretakers": [_caretaker(c, now, _tiles.accent_for(c.get("name")), status.get(c.get("name"), [])) for c in cts],
            "tiles": tiles, "velocity": vel, "need_you": vel["need_you"], "idle_caretakers": idle,
            "sessions_source": source, "fetch_error": error, "swarm": None}   # `run` fills swarm: build_view does no I/O


def _read_json(path):
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, ValueError, RecursionError):
        return None


def load_swarm(state_dir):
    """The parsed state/swarm.json, or None when it is missing, corrupt or not the expected shape. Never raises."""
    try:
        data = _read_json(os.path.join(str(state_dir), SWARM_FILE))
        ok = (isinstance(data, dict) and isinstance(data.get("project"), str) and isinstance(data.get("seats"), list)
              and isinstance(data.get("board"), list) and isinstance(data.get("counts"), dict))
        if not ok and os.path.exists(os.path.join(str(state_dir), SWARM_FILE)):
            print("hud: %s is not a swarm file; showing no swarm panel" % SWARM_FILE, file=sys.stderr)
        return data if ok else None
    except Exception as err:
        print("hud: swarm file unreadable (%s); showing no swarm panel" % type(err).__name__, file=sys.stderr)
        return None


def _cost(state_dir):
    """The six cost totals of the swarm description in state/swarm-description.json (the same shape `status --swarm FILE` reads), or None."""
    try:
        desc = _read_json(os.path.join(str(state_dir), SWARM_DESC_FILE))
        if not isinstance(desc, dict):
            return None
        totals = _sibling("swarm_graph", "../bin").build_graph(desc)["totals"]
        return {k: totals.get(k) for k in COST_KEYS}
    except Exception as err:
        print("hud: swarm cost unavailable (%s); omitting the cost lines" % type(err).__name__, file=sys.stderr)
        return None


def _num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def _legacy_swarm_view(swarm, now, cost=None):
    """The `swarm` key of the view: None without a swarm, else the panel data (at most 8 newest board entries, text clipped to 80). Never raises."""
    try:
        if not isinstance(swarm, dict):
            return None
        seats = [{"id": str(x.get("id")), "role": x.get("role") if isinstance(x.get("role"), str) else None,
                  "task": x.get("task") if isinstance(x.get("task"), str) else None}
                 for x in swarm.get("seats") or [] if isinstance(x, dict) and x.get("id") is not None]
        board = [{"kind": str(e.get("kind")), "text": " ".join(str(e.get("text") or "").split())[:80],
                  "author": e.get("author") if isinstance(e.get("author"), str) else None}
                 for e in (swarm.get("board") or [])[:8] if isinstance(e, dict)]
        counts = swarm.get("counts") if isinstance(swarm.get("counts"), dict) else {}
        fetched = _num(swarm.get("fetched_at"))
        epoch = _tiles._epoch(now)
        return {"project": swarm.get("project"), "fetched_at": fetched,
                "age_s": max(0, round(epoch - fetched)) if fetched is not None and epoch is not None else None,
                "seats": seats, "board": board, "counts": {k: _num(counts.get(k)) or 0 for k in KINDS}, "cost": cost}
    except Exception as err:
        print("hud: swarm data unusable (%s); showing no swarm panel" % type(err).__name__, file=sys.stderr)
        return None


def _legacy_build_view(rows, caretakers, now, health=None, budget=None, source=LIVE_ONLY, error=None):
    try:
        return _build(rows, caretakers, now, health, budget, source, error)
    except Exception:   # never raises: an unreadable input is an empty view
        return {"generated_at": None, "caretakers": [], "tiles": [], "velocity": _velocity.velocity([], None, budget),
                "need_you": None, "idle_caretakers": [], "sessions_source": source, "fetch_error": error, "swarm": None}


def _scrub(err):
    """One short line of an error message: no URL, no key=value text, nothing after a body-looking bracket."""
    text = re.sub(r"\w+://\S*", "", " ".join(str(err).split()))
    return re.sub(r"[{\[<].*", "", re.sub(r"\S*=\S*", "", text)).strip()[:80]


def _fetch(get):
    """Controller rows through floor_status.fetch_session_rows; never raises, gives up after TIMEOUT_S. Returns (rows, error text or None)."""
    box = {}

    def work():
        try:
            box["rows"] = _sibling("floor_status", "../bin").fetch_session_rows(get, limit=LIMIT)
        except BaseException as err:   # noqa: BLE001 - any failure is a named partial view
            box["error"] = "%s: %s" % (type(err).__name__, _scrub(err))
    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(TIMEOUT_S)
    if "rows" in box:
        return box["rows"], None
    return [], box.get("error") or "TimeoutError: no answer in %ds" % TIMEOUT_S


def _id(row):
    return row.get("session_id") or row.get("name") or row.get("id") if isinstance(row, dict) else None


def _legacy_merge(live, controller):
    """Worker sessions by id, once each: floor-live rows win for name/agent, controller rows for state/round_num/landed_sha/updated_at. Caretaker rows pass through for `merge_caretakers`, the one place that joins them."""
    out, cts = {}, []
    for row in _velocity._rows(live):
        if _render.is_caretaker(_named(row)):
            cts.append(dict(row))
            continue
        out[_id(row) or id(row)] = dict(row)
    for row in _velocity._rows(controller):
        if _render.is_caretaker(_named(row)):
            cts.append(dict(row))
            continue
        key = _id(row) or id(row)
        base = out.get(key, {})
        merged = dict(base, **{k: v for k, v in row.items() if v is not None})
        merged.update({k: base[k] for k in ("name", "agent") if base.get(k) is not None})
        out[key] = merged
    return list(out.values()) + cts


_FLEETKIT_HUD_VIEW = []   # S6f-2b: [module or None] once resolved (docs/fleetkit-cutover.md); tests reset it by slice assignment


def _fleetkit_hud_view():
    """fleetkit.hud.view, or None when it does not import. Resolved once, never raises (the fsm4 hook's idiom)."""
    if _FLEETKIT_HUD_VIEW:
        return _FLEETKIT_HUD_VIEW[0]
    found = None
    try:
        for attempt in (1, 2):
            try:
                found = __import__("fleetkit.hud.view", fromlist=["merge"])
                break
            except ImportError:
                root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                if attempt == 2 or root in sys.path:
                    raise
                sys.path.insert(0, root)
    except Exception as err:   # an absent package is the documented legacy case; any other import failure is said once
        found = None
        if not (isinstance(err, ModuleNotFoundError) and str(getattr(err, "name", "")).startswith("fleetkit")):
            sys.stderr.write("fleetkit.hud.view did not import (%s: %s); the legacy bodies answer\n" % (type(err).__name__, err))
    _FLEETKIT_HUD_VIEW.append(found)
    return found


def _stderr_line(text):
    print(text, file=sys.stderr)


def _via_fleetkit(name, legacy, args, kwargs=None):
    """The fleetkit function when there is one, else the legacy body; every unexpected fleetkit failure is noted on stderr, then the legacy body answers."""
    mod = _fleetkit_hud_view()
    if mod is None:
        return legacy(*args)
    try:
        return getattr(mod, name)(*args, **(kwargs or {}))
    except Exception as err:
        sys.stderr.write("fleetkit %s failed (%s: %s); the legacy body answered\n" % (name, type(err).__name__, err))
        return legacy(*args)


def merge_caretakers(rows):
    """One row per Caretaker, by session id (delegates to fleetkit when it imports)."""
    return _via_fleetkit("merge_caretakers", _legacy_merge_caretakers, (rows,))


def swarm_view(swarm, now, cost=None):
    """The `swarm` key of the view (delegates to fleetkit when it imports; its note goes to stderr as the legacy body does). Never raises."""
    return _via_fleetkit("swarm_view", _legacy_swarm_view, (swarm, now, cost), {"note": _stderr_line})


def merge(live, controller):
    """Worker sessions by id, once each (delegates to fleetkit when it imports)."""
    return _via_fleetkit("merge", _legacy_merge, (live, controller))


def build_view(rows, caretakers, now, health=None, budget=None, source=LIVE_ONLY, error=None):
    """The view-model (delegates to fleetkit when it imports, given the sibling `velocity` and `check_idle_caretakers`; its fault note goes to stderr). Never raises."""
    return _via_fleetkit("build_view", _legacy_build_view, (rows, caretakers, now, health, budget, source, error),
                         {"velocity": _velocity.velocity, "idle": _health.check_idle_caretakers, "note": _stderr_line})


def collect(state_dir, get):
    """(rows, source, error): floor-live.json merged with the controller's sessions; without `get` or on a failed fetch, floor-live only."""
    live = _render.collect_files(state_dir)[0]
    if get is None:
        return live, LIVE_ONLY, None
    fetched, error = _fetch(get)
    if error:
        print("hud: floor sessions not fetched (%s); showing floor-live only" % error.split(":")[0], file=sys.stderr)
        return live, LIVE_ONLY, error
    return merge(live, fetched), BOTH, None


def run(state_dir, now, as_json, write, write_private, get=None):
    """Collect, build and print or write the view ('' after --write, which writes hud.json through `write_private`)."""
    rows, source, error = collect(state_dir, get)
    view = _build(rows, {}, now, None, None, source, error)   # not build_view: a fault here is raised to the command, never published as an empty HUD
    swarm = load_swarm(state_dir)
    view["swarm"] = swarm_view(swarm, now, _cost(state_dir) if swarm else None)
    text = json.dumps(view, indent=2, sort_keys=True)
    if write:
        write_private(os.path.join(str(state_dir), "hud.json"), text + "\n")
        return ""
    if as_json:
        return text
    return "%s\ntiles: %d  caretakers: %d" % (_velocity.render_ascii(view["velocity"]), len(view["tiles"]), len(view["caretakers"]))
