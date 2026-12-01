"""fleet_hud_view: the Fleet HUD view-model, composed from the landed HUD modules (no new rules here).

`build_view(rows, caretakers, now, health=None, budget=None)` is pure (no I/O, never raises, an unknown field is None). `rows` are Floor
controller rows or floor-live rows; the Caretaker rows (status_render.is_caretaker) become `caretakers`, the rest are the work tiles and the
velocity. `caretakers` optionally maps a repo to its owning Caretaker name (a Caretaker row of the same repo is the default owner).
`health` is an optional list of (name, reason) pairs from switchboard_health; without it the idle Caretakers are computed here.
`run` is the CLI half: it reads floor-live.json and prints or writes the view; a fault in it is raised, not hidden."""
import importlib.util
import json
import os


def _sibling(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(os.path.dirname(os.path.abspath(__file__)), name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_tiles, _velocity, _render, _health = (_sibling(n) for n in ("fleet_hud_tiles", "fleet_hud_velocity", "status_render", "switchboard_health"))


def _named(row):
    """The row with `name` filled from session_id, so the Caretaker test (name or session) reads controller rows too."""
    return dict(row, name=row.get("name") or row.get("session_id"))


def _caretaker(row, now):
    rounds = row.get("round_num", row.get("rounds"))
    name = row.get("name")
    return {"name": name, "repo": row.get("repo"), "state": row.get("state"), "rounds": rounds,
            "key": _tiles.caretaker_key(row, now), "accent": _tiles.accent_for(name)}


def _idle(now, caretakers, workers, owners):
    """Names of Caretakers with open work and no active worker; a Caretaker with no clock is unknown, not idle."""
    cts = [dict(c, updated_at=_tiles._epoch(c.get("updated_at"))) for c in caretakers]
    ws = [dict(w, caretaker=owners.get(w.get("repo"))) for w in workers]
    return [n for n, reason in _health.check_idle_caretakers(now, cts, ws) if "no numeric" not in reason]


def _build(rows, caretakers, now, health, budget):
    rows = [_named(r) for r in _velocity._rows(rows)]
    cts = [r for r in rows if _render.is_caretaker(r)]
    workers = [r for r in rows if not _render.is_caretaker(r)]
    owners = {c.get("repo"): c["name"] for c in cts if c.get("repo") and c.get("name")}
    owners.update(caretakers if isinstance(caretakers, dict) else {})
    epoch = _tiles._epoch(now)
    vel = _velocity.velocity(workers, now, budget)
    idle = [n for n, _ in health] if isinstance(health, list) else _idle(epoch, cts, workers, owners) if epoch is not None else []
    return {"generated_at": epoch, "caretakers": [_caretaker(c, now) for c in cts], "tiles": _tiles.work_tiles(workers, owners),
            "velocity": vel, "need_you": vel["need_you"], "idle_caretakers": idle}


def build_view(rows, caretakers, now, health=None, budget=None):
    try:
        return _build(rows, caretakers, now, health, budget)
    except Exception:   # never raises: an unreadable input is an empty view
        return {"generated_at": None, "caretakers": [], "tiles": [], "velocity": _velocity.velocity([], None, budget),
                "need_you": None, "idle_caretakers": []}


def run(state_dir, now, as_json, write, write_private):
    """Read floor-live.json under `state_dir`; return the text to print ('' after --write, which writes hud.json through `write_private`)."""
    view = _build(_render.collect_files(state_dir)[0], {}, now, None, None)   # not build_view: a fault here is raised to the command, never published as an empty HUD
    text = json.dumps(view, indent=2, sort_keys=True)
    if write:
        write_private(os.path.join(str(state_dir), "hud.json"), text + "\n")
        return ""
    if as_json:
        return text
    return "%s\ntiles: %d  caretakers: %d" % (_velocity.render_ascii(view["velocity"]), len(view["tiles"]), len(view["caretakers"]))
