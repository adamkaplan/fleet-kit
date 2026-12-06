"""fleet_hud_tiles: the Work Tile Grid and Caretaker key of the Fleet HUD, as pure functions (no I/O, nothing raises).

Rows are Floor session rows, either shape: {session_id, repo, ref, mode, state, round_num, candidate_sha, landed_sha,
updated_at} or the older floor-live rows {name, state, repo, branch, rounds, busy}.

tile_status maps a row to one of queued, working, validating, revising, landed, stuck:
  landed_sha set (fleet_hud_velocity.is_landing), or state landed/completed/merged/done  -> landed
  state failed/cancelled/stuck/blocked/error/timeout     -> stuck (a failed, error or stopped session is the HUD's `stuck`)
  state queued/pending/waiting                           -> queued
  state validating/verifying/checking/reviewing          -> validating
  round > 1 and not terminal (landed or stuck)           -> revising (also state revising/repairing)
  state running/working/active/authoring, or any unknown -> working
The round is round_num, else rounds, else round. Times are epoch seconds or ISO-8601 text; an unreadable time is unknown.
The caretaker key carries no text: shape, pulse and colour only (see caretaker_key)."""
import datetime
import importlib.util
import re
import zlib
from pathlib import Path

_spec = importlib.util.spec_from_file_location("fleet_hud_velocity", Path(__file__).with_name("fleet_hud_velocity.py"))
_velocity = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_velocity)

PALETTE = ("#ffd8b1", "#3cb44b", "#4363d8", "#f58231", "#911eb4", "#42d4f4",
           "#f032e6", "#bfef45", "#469990", "#9a6324", "#808000", "#000075")
CRIMSON = "#dc143c"
MUTED = "#6b7280"
FILL = {"queued": "#374151", "working": "#2563eb", "validating": "#d97706",
        "revising": "#9333ea", "landed": "#16a34a", "stuck": "#dc143c"}

_LANDED = ("landed", "completed", "merged", "done")
_STUCK = ("failed", "cancelled", "stuck", "blocked", "error", "timeout")
_QUEUED = ("queued", "pending", "waiting")
_VALIDATING = ("validating", "verifying", "checking", "reviewing")
_REVISING = ("revising", "repairing")


def _rows(rows):
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, (list, tuple)) else []


def _str(value):
    return value.strip() if isinstance(value, str) else ""


def _state(row):
    return _str(row.get("state")).lower()


def _round(row):
    for key in ("round_num", "rounds", "round"):
        v = row.get(key)
        if isinstance(v, int) and not isinstance(v, bool):
            return v
    return None


def _pick(row, keys):
    """The first non-empty text among `keys`: the one selector that names a row."""
    for key in keys:
        if _str(row.get(key)):
            return _str(row.get(key))
    return ""


def _name(row):
    """The tile id: the session id first."""
    return _pick(row, ("session_id", "name", "id"))


def _epoch(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            number = float(value)
        except OverflowError:
            return None
        return number if number == number and abs(number) != float("inf") else None
    if isinstance(value, str) and value.strip():
        try:
            d = datetime.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        if d.tzinfo is None:
            d = d.replace(tzinfo=datetime.timezone.utc)
        return d.timestamp()
    return None


def _legacy_tile_status(row):
    """One of queued, working, validating, revising, landed, stuck (mapping in the module docstring)."""
    if not isinstance(row, dict):
        return "working"
    state = _state(row)
    if _velocity.is_landing(row) or state in _LANDED:
        return "landed"
    if state in _STUCK:
        return "stuck"
    if state in _QUEUED:
        return "queued"
    if state in _VALIDATING:
        return "validating"
    rnd = _round(row)
    if state in _REVISING or (rnd is not None and rnd > 1):
        return "revising"
    return "working"


def _legacy_accent_for(name):
    """A stable colour of the 12-colour palette for a name (zlib.crc32, never Python's hash())."""
    text = name if isinstance(name, str) else ""
    return PALETTE[zlib.crc32(text.encode("utf-8", "replace")) % len(PALETTE)]


def _legacy_caretaker_key(name, statuses):
    """The one definition of a Caretaker's key, no text: colour is always accent_for(name); `statuses` are the tile statuses of its sessions.
    Behaviour change on purpose: the key follows the Caretaker's work (its sessions' statuses), not how long ago it last updated, so a silent Caretaker with running work stays solid.
    stuck work -> ring (+ ring_colour crimson, border = accent); queued/working/validating/revising -> solid + pulse; else hollow (border = accent)."""
    accent = accent_for(name)
    statuses = [x for x in statuses if isinstance(x, str)] if isinstance(statuses, (list, tuple)) else []
    if "stuck" in statuses:
        return {"shape": "ring", "pulse": False, "colour": accent, "border": accent, "ring_colour": CRIMSON}
    if any(x in ("queued", "working", "validating", "revising") for x in statuses):
        return {"shape": "solid", "pulse": True, "colour": accent}
    return {"shape": "hollow", "pulse": False, "colour": accent, "border": accent}


_TS_TAIL = re.compile(r"_\d{10,}(_\d+)?$")
_RETRY = re.compile(r"(r|v)(\d+)$")


def _session_name(row):
    """The task name for grouping: the human name or branch first, so retries that get new session ids still group."""
    return _pick(row, ("name", "branch", "ref", "session_id", "session"))


def _normalised(row):
    """(normalised name, trailing retry number or None) of a row."""
    name = _TS_TAIL.sub("", _session_name(row).lower())
    if name.startswith("ses_"):
        name = name[4:]
    name = _TS_TAIL.sub("", name)
    name = re.sub(r"[^a-z0-9]", "", name)
    retry = None
    while True:
        m = _RETRY.search(name)
        if not m or m.start() == 0:
            break
        retry = int(m.group(2)) if retry is None else retry
        name = name[:m.start()]
    return name, retry


def _legacy_work_key(row):
    """The identity of a task across retries: `<repo>|<normalised name>` (name lowercased, `ses_` and trailing timestamp blocks removed, non-alphanumerics removed, trailing r<N>/v<N> retry suffixes stripped). "" for a row with no name."""
    if not isinstance(row, dict):
        return ""
    name, _ = _normalised(row)
    return "%s|%s" % (_str(row.get("repo")), name) if name else ""


def _legacy_group_attempts(rows):
    """Groups [{key, attempts}] with the attempts of one task newest-first. Newest = greatest updated_at/started_at, else highest retry suffix, else later input position. Stable and deterministic; a row with no name is its own group."""
    groups, order = {}, []
    for pos, row in enumerate(_rows(rows)):
        key = _legacy_work_key(row) or "\0%d" % pos
        if key not in groups:
            groups[key] = []
            order.append(key)
        t = None
        for f in ("updated_at", "started_at"):
            t = _epoch(row.get(f))
            if t is not None:
                break
        retry = _normalised(row)[1]
        groups[key].append(((t if t is not None else float("-inf"), retry if retry is not None else 0, pos), row))
    return [{"key": k if not k.startswith("\0") else "", "attempts": [r for _, r in sorted(groups[k], key=lambda x: x[0], reverse=True)]}
            for k in order]


def _legacy_tile(row, owners):
    ident, status = _name(row), _legacy_tile_status(row)
    repo = _str(row.get("repo"))
    owner = owners.get(ident, owners.get(repo))
    owner = owner if isinstance(owner, str) and owner else None
    rnd = _round(row)
    tip = "%s | %s | round %s | %s" % (ident or "?", _state(row) or "unknown", rnd if rnd is not None else "?", repo or "?")
    return {"id": ident, "status": status, "fill": FILL[status], "border": _legacy_accent_for(owner) if owner else MUTED, "tooltip": tip,
            "title": ident, "round": rnd, "repo": repo, "owner": owner,
            "branch": _str(row.get("ref")), "sha": _str(row.get("landed_sha")) or _str(row.get("candidate_sha")),
            "exit_reason": _str(row.get("exit_reason"))}


def _legacy_work_tiles(rows, caretakers):
    """ONE primary tile per task (group_attempts), sorted stably by id then input order: {id, status, fill, border, tooltip, title, round, repo, owner, branch, sha, exit_reason, attempt, prior_attempts}.
    The tile is the latest attempt's; `attempt` is the number of attempts and `prior_attempts` the older ones newest-first as {id, status, tooltip, updated_at} ([] when single). The tooltip is display text only.
    `caretakers` maps a repo (or session id) to the owning caretaker name; border is that caretaker's accent, neutral (MUTED) when no caretaker owns the row.
    Grouping is display-only: fleet_hud_velocity is given the raw rows."""
    owners = caretakers if isinstance(caretakers, dict) else {}
    out = []
    for g in _legacy_group_attempts(rows):
        latest, *older = g["attempts"]
        tile = _legacy_tile(latest, owners)
        tile["attempt"] = len(g["attempts"])
        tile["prior_attempts"] = []
        for r in older:
            p = _legacy_tile(r, owners)
            tile["prior_attempts"].append({"id": p["id"], "status": p["status"], "tooltip": p["tooltip"], "updated_at": r.get("updated_at")})
        out.append(tile)
    return sorted(out, key=lambda t: t["id"])


_FLEETKIT_HUD_TILES = []   # S6f-2a: [module or None] once resolved (docs/fleetkit-cutover.md); tests reset it by slice assignment


def _fleetkit_hud_tiles():
    """fleetkit.hud.tiles, or None when it does not import. Resolved once, never raises (the fsm4 hook's idiom)."""
    if _FLEETKIT_HUD_TILES:
        return _FLEETKIT_HUD_TILES[0]
    import sys as _s
    found = None
    try:
        for attempt in (1, 2):
            try:
                found = __import__("fleetkit.hud.tiles", fromlist=["tile_status"])
                break
            except ImportError:
                root = str(Path(__file__).resolve().parent.parent)
                if attempt == 2 or root in _s.path:
                    raise
                _s.path.insert(0, root)
    except Exception as err:   # an absent package is the documented legacy case; any other import failure is said once
        found = None
        if not (isinstance(err, ModuleNotFoundError) and str(getattr(err, "name", "")).startswith("fleetkit")):
            _s.stderr.write("fleetkit.hud.tiles did not import (%s: %s); the legacy bodies answer\n" % (type(err).__name__, err))
    _FLEETKIT_HUD_TILES.append(found)
    return found


def _via_fleetkit(name, legacy, *args):
    """The fleetkit function when there is one, else the legacy body; every fleetkit failure is noted on stderr, then the legacy body answers."""
    mod = _fleetkit_hud_tiles()
    fn = getattr(mod, name, None) if mod is not None else None
    if fn is None:
        return legacy(*args)
    try:
        return fn(*args)
    except Exception as err:
        import sys as _s
        _s.stderr.write("fleetkit %s failed (%s: %s); the legacy body answered\n" % (name, type(err).__name__, err))
        return legacy(*args)


def tile_status(row):
    """One of queued, working, validating, revising, landed, stuck (delegates to fleetkit when it imports)."""
    return _via_fleetkit("tile_status", _legacy_tile_status, row)


def accent_for(name):
    """A stable colour of the 12-colour palette for a name (delegates to fleetkit when it imports)."""
    return _via_fleetkit("accent_for", _legacy_accent_for, name)


def caretaker_key(name, statuses):
    """The one definition of a Caretaker's key (delegates to fleetkit when it imports)."""
    return _via_fleetkit("caretaker_key", _legacy_caretaker_key, name, statuses)


def work_key(row):
    """The identity of a task across retries (delegates to fleetkit when it imports)."""
    return _via_fleetkit("work_key", _legacy_work_key, row)


def group_attempts(rows):
    """Groups [{key, attempts}] with the attempts of one task newest-first (delegates to fleetkit when it imports)."""
    return _via_fleetkit("group_attempts", _legacy_group_attempts, rows)


def _tile(row, owners):
    """One tile of a row (delegates to fleetkit when it imports)."""
    return _via_fleetkit("_tile", _legacy_tile, row, owners)


def work_tiles(rows, caretakers):
    """ONE primary tile per task, sorted stably by id (delegates to fleetkit when it imports; the full contract is in `_legacy_work_tiles`)."""
    return _via_fleetkit("work_tiles", _legacy_work_tiles, rows, caretakers)
