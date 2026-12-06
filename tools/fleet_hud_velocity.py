"""fleet_hud_velocity: the Velocity panel of the Fleet HUD, as pure functions (no I/O, nothing raises).

Rows are the dicts of `floor-live.json` / GET /v1/floor/sessions (field names as `bin/floor_status.py` reads them):
state, rounds, started_at, finished_at, landed_at, landed_sha, busy.

A row is a LANDING when its `landed_sha` is a non-empty string. The landing time is `landed_at`, else `finished_at`, else (floor-controller rows only) `updated_at`;
a landing without any of these is counted in no hour bucket and not in landings_24h. A row is FINISHED when it has a landing
or its state is completed, failed or cancelled. Times are epoch seconds or ISO-8601 text; an unreadable time is unknown.
Floor-controller session rows (session_id, repo, ref, mode, state, round_num, candidate_sha, landed_sha, updated_at) are
also read: round_num replaces rounds.
Every field that cannot be known is None.

The `_legacy_*` bodies and the resolver are removed as docs/fleetkit-cutover.md states."""
import datetime
import sys
from pathlib import Path

_FINISHED = ("completed", "failed", "cancelled")
_ACTIVE = ("running", "working", "active")
_QUEUED = ("queued", "pending", "waiting")
_NEEDS_YOU = ("needs_you", "awaiting_person")
_BLOCKS = "▁▂▃▄▅▆▇█"


def _rows(rows):
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, (list, tuple)) else []


def _epoch(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            return float(value)
        except OverflowError:
            return None
    if isinstance(value, str) and value.strip():
        try:
            when = datetime.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=datetime.timezone.utc)
        return when.timestamp()
    return None


def _landed(row):
    sha = row.get("landed_sha")
    return isinstance(sha, str) and bool(sha.strip())


def _legacy_is_landing(row):
    """The one definition of a landing for the HUD modules: `landed_sha` is a non-empty string."""
    return isinstance(row, dict) and _landed(row)


def _controller(row):
    """A floor-controller session row (carries `round_num`), as opposed to an older floor-live row."""
    return "round_num" in row


def _rounds(row):
    return row.get("round_num") if _controller(row) else row.get("rounds")


def _landing_time(row):
    for key in ("landed_at", "finished_at") + (("updated_at",) if _controller(row) else ()):
        if row.get(key) is not None:
            return row.get(key)
    return None


def _is_active(row):
    if _controller(row):
        return not _landed(row) and row.get("state") not in _FINISHED + _QUEUED + _NEEDS_YOU
    return row.get("state") in _ACTIVE


def _finished(row):
    return _landed(row) or row.get("state") in _FINISHED


def _legacy_velocity(rows, now, budget=None):
    """The panel's numbers. `now` is epoch seconds or ISO text. Keys: landings_24h, sparkline (24 hourly counts, oldest
    first, the last bucket being the hour ending at `now`), capacity_active, queue_depth, repair_rate (share of finished
    rows with rounds, or round_num on controller rows, > 1), cost_today (always None: no row carries cost), budget (as given), need_you (rows in state
    `needs_you`/`awaiting_person`, else None when there are no rows)."""
    rows = _rows(rows)
    end = _epoch(now)
    out = {"landings_24h": None, "sparkline": None, "capacity_active": None, "queue_depth": None, "repair_rate": None,
           "cost_today": None, "budget": budget, "need_you": None}
    if end is not None:
        counts = [0] * 24
        for row in rows:
            at = _epoch(_landing_time(row))
            if _landed(row) and at is not None and end - 86400 < at <= end:
                counts[23 - int((end - at) // 3600)] += 1
        out["sparkline"] = counts
        out["landings_24h"] = sum(counts)
    if rows:
        out["capacity_active"] = sum(1 for r in rows if _is_active(r))
        out["queue_depth"] = sum(1 for r in rows if r.get("state") in _QUEUED)
        out["need_you"] = sum(1 for r in rows if r.get("state") in ("needs_you", "awaiting_person"))
    finished = [r for r in rows if _finished(r)]
    if finished:
        out["repair_rate"] = sum(1 for r in finished if isinstance(_rounds(r), int) and _rounds(r) > 1) / len(finished)
    return out


def _legacy_sparkline_text(counts):
    """One block character per count, scaled to the largest; '' for no counts; a zero is the lowest block."""
    if not isinstance(counts, (list, tuple)):
        return ""
    nums = [c if isinstance(c, (int, float)) and not isinstance(c, bool) and c > 0 else 0 for c in counts]
    top = max(nums, default=0)
    if top == 0:
        return _BLOCKS[0] * len(nums)
    return "".join(_BLOCKS[min(7, int(n / top * 7 + 0.5))] if n else _BLOCKS[0] for n in nums)


def _legacy_need_you_badge(n):
    """'[N NEED YOU]' for a positive count, else ''."""
    return "[%d NEED YOU]" % n if isinstance(n, int) and not isinstance(n, bool) and n > 0 else ""


def _show(value, fmt="%s"):
    return "-" if value is None else fmt % (value,)


def _legacy_render_ascii(view):
    """A compact multi-line preview of a `velocity` result; an unknown field shows '-'."""
    view = view if isinstance(view, dict) else {}
    rate = view.get("repair_rate")
    badge = _legacy_need_you_badge(view.get("need_you"))
    lines = [
        "VELOCITY" + ("  " + badge if badge else ""),
        "landings 24h  %s  %s" % (_show(view.get("landings_24h")), _legacy_sparkline_text(view.get("sparkline"))),
        "active %s  queued %s" % (_show(view.get("capacity_active")), _show(view.get("queue_depth"))),
        "repair rate   %s" % ("-" if rate is None else "%d%%" % round(rate * 100)),
    ]
    if view.get("cost_today") is not None or view.get("budget") is not None:
        lines.append("cost today    %s  budget %s" % (_show(view.get("cost_today")), _show(view.get("budget"))))
    return "\n".join(lines)


_FLEETKIT_HUD_VELOCITY = []   # S6f-2c: [module or None] once resolved (docs/fleetkit-cutover.md); tests reset it by slice assignment


def _fleetkit_hud_velocity():
    """fleetkit.hud.velocity, or None when it does not import. Resolved once, never raises (the fsm4 hook's idiom)."""
    if _FLEETKIT_HUD_VELOCITY:
        return _FLEETKIT_HUD_VELOCITY[0]
    found = None
    try:
        for attempt in (1, 2):
            try:
                found = __import__("fleetkit.hud.velocity", fromlist=["velocity"])
                break
            except ImportError:
                root = str(Path(__file__).resolve().parent.parent)
                if attempt == 2 or root in sys.path:
                    raise
                sys.path.insert(0, root)
    except Exception as err:   # an absent package is the documented legacy case; any other import failure is said once
        found = None
        if not (isinstance(err, ModuleNotFoundError) and str(getattr(err, "name", "")).startswith("fleetkit")):
            sys.stderr.write("fleetkit.hud.velocity did not import (%s: %s); the legacy bodies answer\n" % (type(err).__name__, err))
    _FLEETKIT_HUD_VELOCITY.append(found)
    return found


def _via_fleetkit(name, legacy, *args):
    """The fleetkit function when there is one, else the legacy body; every fleetkit failure is noted on stderr, then the legacy body answers."""
    mod = _fleetkit_hud_velocity()
    fn = getattr(mod, name, None) if mod is not None else None
    if fn is None:
        return legacy(*args)
    try:
        return fn(*args)
    except Exception as err:
        try:
            sys.stderr.write("fleetkit %s failed (%s: %s); the legacy body answered\n" % (name, type(err).__name__, err))
        except Exception:
            pass
        return legacy(*args)


def is_landing(row):
    """The one definition of a landing for the HUD modules: `landed_sha` is a non-empty string."""
    return _via_fleetkit("is_landing", _legacy_is_landing, row)


def velocity(rows, now, budget=None):
    """The panel's numbers (delegates to fleetkit when it imports; see _legacy_velocity for the keys)."""
    return _via_fleetkit("velocity", _legacy_velocity, rows, now, budget)


def sparkline_text(counts):
    """One block character per count, scaled to the largest (delegates to fleetkit when it imports)."""
    return _via_fleetkit("sparkline_text", _legacy_sparkline_text, counts)


def need_you_badge(n):
    """'[N NEED YOU]' for a positive count, else '' (delegates to fleetkit when it imports)."""
    return _via_fleetkit("need_you_badge", _legacy_need_you_badge, n)


def render_ascii(view):
    """A compact multi-line preview of a `velocity` result (delegates to fleetkit when it imports)."""
    return _via_fleetkit("render_ascii", _legacy_render_ascii, view)
