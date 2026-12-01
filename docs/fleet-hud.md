# Fleet HUD

## Velocity

`tools/fleet_hud_velocity.py` holds the pure functions behind the Velocity panel (`velocity`, `sparkline_text`, `need_you_badge`, `render_ascii`). Its module docstring is the one definition of the row fields, what marks a landing and how the numbers are derived; a number that cannot be known is `None`.

## Idle Caretakers

`python3 tools/switchboard_health.py STATE_DIR --json` reports the Caretakers it names in `idle_caretakers`, for the HUD to ring crimson once its panel reads them (not built yet). The docstring of `tools/switchboard_health.py` owns the rule, the bound, the output shape and the exit code.

## Tiles and keys

`tools/fleet_hud_tiles.py` holds the pure functions behind the Work Tile Grid and the Caretaker strip. Its module docstring is the one definition of the status mapping; a landing is defined by `tools/fleet_hud_velocity.py`. A caretaker key is a shape, a pulse flag and a colour, with no text.

## Inspector

`tools/fleet_hud_inspector.py` is the pure data behind the Work Inspector; its module docstring owns the shape, the stage timeline and the clip rule.

## Herdr layout

`herdr/layouts/fleet-hud/` is the herdr layout and mod that draw the HUD (install steps in its README). Data flow: `fleet-switchboard hud --write` writes `state/hud.json` from `tools/fleet_hud_view.py`, and the mod reads that one file every few seconds. A missing file shows an empty HUD; an unreadable one shows an error line. `fleet-switchboard hud [--json] [--write]` reads `state/floor-live.json`, builds the view with `tools/fleet_hud_view.py` (`build_view`), and prints an ASCII preview, the JSON, or (`--write`) writes `state/hud.json` atomically with mode 0600. The layout and mod have not been run under herdr (`herdr-app check` is still to do on the Mac), and the Work Inspector reads per-tile data from `hud.json` only when it carries `inspectors[tile_id]` (a follow-up). The layout JSON is the root node itself; the mod is `mods/fleet-hud/mod.json` (`{"place": "none", "size": 160}`, replacing `manifest.json`) plus a single `main.js`.
