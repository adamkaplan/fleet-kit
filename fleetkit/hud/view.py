"""fleetkit.hud.view: the pure Fleet HUD view builder (strangler slice S6c-2).

Extracted from tools/fleet_hud_view.py (the tools keep their own copies until the wiring slice); parity is checked in
tests/switchboard/test_fleetkit_hud_view.py. Status: the shim follows later. Pure: no I/O, no clock (`now` is a parameter).
NOT extracted (I/O or process state, left in the tool): _sibling, _read_json, load_swarm, _cost, _fetch, collect, run.
Siblings the real code calls: fleetkit.hud.tiles (used directly), status_render.is_caretaker (small, copied here as
`_is_caretaker`), and two larger ones taken as keyword parameters of `build_view`: `velocity` (fleet_hud_velocity.velocity,
called as velocity(workers, now, budget)) and `idle` (switchboard_health.check_idle_caretakers, called as idle(now, cts, workers)).
swarm_view does not print its stderr note itself: it passes the same line to the optional `note` callable (the caller prints it).
The tools' copies end in the wiring slice S6c-3, which points tools/fleet_hud_view.py and tools/status_render.py users at this module and deletes the duplicates.
"""
from __future__ import annotations

import re

from fleetkit.hud import tiles as _tiles

# Constants below: tools/fleet_hud_view.py, same values.
KINDS = ("obs", "ruled_out", "claim", "done")
BOTH, LIVE_ONLY = "floor-controller+floor-live", "floor-live"


def _is_caretaker(row):
    """Extracted from tools/status_render.py is_caretaker (pure, small)."""
    if not isinstance(row, dict):
        return False
    return row.get("mode") == "orchestrator" or row.get("agent") in ("caretaker", "orchestrator") or str(row.get("session") or row.get("name") or "").startswith("ct-")



def _named(row):
    """The row with `name` filled from session_id, so the Caretaker test (name or session) reads controller rows too."""
    return dict(row, name=row.get("name") or row.get("session_id"))


def _derived_name(sid):
    """`ct-widget-api-p3ok` -> `widget-api`; the raw id when nothing is left."""
    sid = str(sid)
    return re.sub(r"-p[a-z]*\d[0-9a-z]*$", "", sid[3:] if sid.startswith("ct-") else sid) or sid


def merge_caretakers(rows):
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


def _idle(now, caretakers, workers, owners, check):
    """Names of Caretakers with open work and no active worker; a Caretaker with no clock is unknown, not idle."""
    cts = [dict(c, updated_at=_tiles._epoch(c.get("updated_at"))) for c in caretakers]
    ws = [dict(w, caretaker=owners.get(w.get("repo"))) for w in workers]
    return [n for n, reason in check(now, cts, ws) if "no numeric" not in reason]


def _build(rows, caretakers, now, health, budget, source, error, velocity, idle):
    rows = [_named(r) for r in _tiles._rows(rows)]
    cts = merge_caretakers([r for r in rows if _is_caretaker(r)])
    workers = [r for r in rows if not _is_caretaker(r)]
    owners = {c.get("repo"): c["name"] for c in cts if c.get("repo") and c.get("name")}
    owners.update(caretakers if isinstance(caretakers, dict) else {})
    epoch = _tiles._epoch(now)
    vel = velocity(workers, now, budget)
    names = [n for n, _ in health] if isinstance(health, list) else _idle(epoch, cts, workers, owners, idle) if epoch is not None else []
    tiles, status = _tiles_and_status(workers, owners, [c["name"] for c in cts if c.get("name")])
    return {"generated_at": epoch, "caretakers": [_caretaker(c, now, _tiles.accent_for(c.get("name")), status.get(c.get("name"), [])) for c in cts],
            "tiles": tiles, "velocity": vel, "need_you": vel["need_you"], "idle_caretakers": names,
            "sessions_source": source, "fetch_error": error, "swarm": None}   # `run` fills swarm: build_view does no I/O


def _num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def swarm_view(swarm, now, cost=None, note=None):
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
        if note is not None:   # the caller (the tool) owns I/O: it prints this line, as the real code does to stderr
            note("hud: swarm data unusable (%s); showing no swarm panel" % type(err).__name__)
        return None


def build_view(rows, caretakers, now, health=None, budget=None, source=LIVE_ONLY, error=None, *, velocity, idle, note=None):
    try:
        return _build(rows, caretakers, now, health, budget, source, error, velocity, idle)
    except Exception as err:   # never raises: an unreadable input is an empty view, named to `note` when the caller gives one
        if note is not None:
            note("hud: view data unusable (%s); showing an empty view" % type(err).__name__)
        return {"generated_at": None, "caretakers": [], "tiles": [], "velocity": velocity([], None, budget),
                "need_you": None, "idle_caretakers": [], "sessions_source": source, "fetch_error": error, "swarm": None}


def _scrub(err):
    """One short line of an error message: no URL, no key=value text, nothing after a body-looking bracket."""
    text = re.sub(r"\w+://\S*", "", " ".join(str(err).split()))
    return re.sub(r"[{\[<].*", "", re.sub(r"\S*=\S*", "", text)).strip()[:80]


def _id(row):
    return row.get("session_id") or row.get("name") or row.get("id") if isinstance(row, dict) else None


def merge(live, controller):
    """Worker sessions by id, once each: floor-live rows win for name/agent, controller rows for state/round_num/landed_sha/updated_at. Caretaker rows pass through for `merge_caretakers`, the one place that joins them."""
    out, cts = {}, []
    for row in _tiles._rows(live):
        if _is_caretaker(_named(row)):
            cts.append(dict(row))
            continue
        out[_id(row) or id(row)] = dict(row)
    for row in _tiles._rows(controller):
        if _is_caretaker(_named(row)):
            cts.append(dict(row))
            continue
        key = _id(row) or id(row)
        base = out.get(key, {})
        merged = dict(base, **{k: v for k, v in row.items() if v is not None})
        merged.update({k: base[k] for k in ("name", "agent") if base.get(k) is not None})
        out[key] = merged
    return list(out.values()) + cts
