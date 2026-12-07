"""fleet_hud_tiles: the Work Tile Grid and Caretaker key of the Fleet HUD, as pure functions (no I/O).

The model, its status mapping and the caretaker key live in `fleetkit/hud/tiles.py` (see its docstring); the public names here
delegate to it directly. The legacy bodies were deleted (Phase 3, docs/fleetkit-cutover.md): without the `fleetkit/` directory
next to `tools/` an import fails loudly, and a fleetkit failure at call time propagates unchanged."""
import sys
from pathlib import Path

_FLEETKIT_HUD_TILES = []   # [module] once resolved (docs/fleetkit-cutover.md); tests reset it by slice assignment


def _fleetkit_hud_tiles():
    """fleetkit.hud.tiles; ImportError naming the real cause when it does not import. Resolved once."""
    if _FLEETKIT_HUD_TILES:
        return _FLEETKIT_HUD_TILES[0]
    root = str(Path(__file__).resolve().parent.parent)
    for attempt in (1, 2):
        try:
            found = __import__("fleetkit.hud.tiles", fromlist=["tile_status"])
            break
        except ImportError as err:
            if attempt == 2 or root in sys.path:
                if isinstance(err, ModuleNotFoundError) and str(getattr(err, "name", "")).startswith("fleetkit"):
                    where = "the fleetkit/ directory missing: it must sit next to tools/ (%s/fleetkit)" % root
                else:
                    where = "a failure inside fleetkit"
                raise ImportError("fleetkit.hud.tiles is required and did not import (%s: %s); %s" % (type(err).__name__, err, where)) from err
            sys.path.insert(0, root)
    _FLEETKIT_HUD_TILES.append(found)
    return found


_kit = _fleetkit_hud_tiles()
# One definition of the model's constants and two helpers: the fleetkit ones, re-exported for the HUD tools that read them.
PALETTE, CRIMSON, MUTED, FILL = _kit.PALETTE, _kit.CRIMSON, _kit.MUTED, _kit.FILL
_LANDED, _STUCK, _QUEUED = _kit._LANDED, _kit._STUCK, _kit._QUEUED
_name, _epoch = _kit._name, _kit._epoch


def tile_status(row):
    """One of queued, working, validating, revising, landed, stuck (mapping in fleetkit.hud.tiles)."""
    return _fleetkit_hud_tiles().tile_status(row)


def accent_for(name):
    """A stable colour of the 12-colour palette for a name."""
    return _fleetkit_hud_tiles().accent_for(name)


def caretaker_key(name, statuses):
    """The one definition of a Caretaker's key."""
    return _fleetkit_hud_tiles().caretaker_key(name, statuses)


def work_key(row):
    """The identity of a task across retries."""
    return _fleetkit_hud_tiles().work_key(row)


def group_attempts(rows):
    """Groups [{key, attempts}] with the attempts of one task newest-first."""
    return _fleetkit_hud_tiles().group_attempts(rows)


def _tile(row, owners):
    """One tile of a row."""
    return _fleetkit_hud_tiles()._tile(row, owners)


def work_tiles(rows, caretakers):
    """ONE primary tile per task, sorted stably by id (the full contract is in fleetkit.hud.tiles.work_tiles)."""
    return _fleetkit_hud_tiles().work_tiles(rows, caretakers)
