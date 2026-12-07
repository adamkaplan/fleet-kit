"""fleet_hud_velocity: the Velocity panel of the Fleet HUD, as pure functions (no I/O).

The model lives in `fleetkit/hud/velocity.py` (see its docstring for the row fields, the landing rule and the keys of the panel's numbers);
the public names here delegate to it directly. The legacy bodies were deleted (Phase 3, docs/fleetkit-cutover.md): without the
`fleetkit/` directory next to `tools/` an import fails loudly, and a fleetkit failure at call time propagates unchanged."""
import sys
from pathlib import Path

_FLEETKIT_HUD_VELOCITY = []   # [module] once resolved (docs/fleetkit-cutover.md); tests reset it by slice assignment


def _fleetkit_hud_velocity():
    """fleetkit.hud.velocity; ImportError naming the missing fleetkit/ directory when it does not import. Resolved once."""
    if _FLEETKIT_HUD_VELOCITY:
        return _FLEETKIT_HUD_VELOCITY[0]
    root = str(Path(__file__).resolve().parent.parent)
    for attempt in (1, 2):
        try:
            found = __import__("fleetkit.hud.velocity", fromlist=["velocity"])
            break
        except ImportError as err:
            if attempt == 2 or root in sys.path:
                raise ImportError("fleetkit.hud.velocity is required and did not import (%s: %s); the fleetkit/ directory must sit next to tools/ (%s/fleetkit)"
                                  % (type(err).__name__, err, root)) from err
            sys.path.insert(0, root)
    _FLEETKIT_HUD_VELOCITY.append(found)
    return found


def is_landing(row):
    """The one definition of a landing for the HUD modules: `landed_sha` is a non-empty string."""
    return _fleetkit_hud_velocity().is_landing(row)


def velocity(rows, now, budget=None):
    """The panel's numbers (see fleetkit.hud.velocity.velocity for the keys)."""
    return _fleetkit_hud_velocity().velocity(rows, now, budget)


def sparkline_text(counts):
    """One block character per count, scaled to the largest."""
    return _fleetkit_hud_velocity().sparkline_text(counts)


def need_you_badge(n):
    """'[N NEED YOU]' for a positive count, else ''."""
    return _fleetkit_hud_velocity().need_you_badge(n)


def render_ascii(view):
    """A compact multi-line preview of a `velocity` result; an unknown field shows '-'."""
    return _fleetkit_hud_velocity().render_ascii(view)


def _rows(rows):
    """The dict rows of a list or tuple (used by tools/fleet_hud_view.py)."""
    return _fleetkit_hud_velocity()._rows(rows)
