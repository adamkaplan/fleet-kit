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


def _name(row):
    for key in ("session_id", "name", "id"):
        if _str(row.get(key)):
            return _str(row.get(key))
    return ""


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


def tile_status(row):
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


def accent_for(name):
    """A stable colour of the 12-colour palette for a name (zlib.crc32, never Python's hash())."""
    text = name if isinstance(name, str) else ""
    return PALETTE[zlib.crc32(text.encode("utf-8", "replace")) % len(PALETTE)]


def caretaker_key(name, statuses):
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


def work_tiles(rows, caretakers):
    """Tiles {id, status, fill, border, tooltip, title, round, repo, owner, branch, sha} (the tooltip is display text only; the rest are the data), sorted stably by id then input order.
    `caretakers` maps a repo (or session id) to the owning caretaker name; border is that caretaker's accent, neutral (MUTED) when no caretaker owns the row."""
    owners = caretakers if isinstance(caretakers, dict) else {}
    out = []
    for row in _rows(rows):
        ident, status = _name(row), tile_status(row)
        repo = _str(row.get("repo"))
        owner = owners.get(ident, owners.get(repo))
        owner = owner if isinstance(owner, str) and owner else None
        rnd = _round(row)
        tip = "%s | %s | round %s | %s" % (ident or "?", _state(row) or "unknown", rnd if rnd is not None else "?", repo or "?")
        out.append({"id": ident, "status": status, "fill": FILL[status], "border": accent_for(owner) if owner else MUTED, "tooltip": tip,
                    "title": ident, "round": rnd, "repo": repo, "owner": owner,
                    "branch": _str(row.get("ref")), "sha": _str(row.get("landed_sha")) or _str(row.get("candidate_sha")),
                    "exit_reason": _str(row.get("exit_reason"))})
    return sorted(out, key=lambda t: t["id"])
