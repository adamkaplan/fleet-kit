# Fleet HUD

## Velocity

`tools/fleet_hud_velocity.py` holds the pure functions behind the Velocity panel (`velocity`, `sparkline_text`, `need_you_badge`, `render_ascii`). Its module docstring is the one definition of the row fields, what marks a landing and how the numbers are derived; a number that cannot be known is `None`.

## Idle Caretakers

`python3 tools/switchboard_health.py STATE_DIR --json` reports the Caretakers it names in `idle_caretakers`, for the HUD to ring crimson once its panel reads them (not built yet). The docstring of `tools/switchboard_health.py` owns the rule, the bound, the output shape and the exit code.

## Tiles and keys

`tools/fleet_hud_tiles.py` holds the pure functions behind the Work Tile Grid and the Caretaker strip. Its module docstring is the one definition of the status mapping; a landing is defined by `tools/fleet_hud_velocity.py`. A caretaker key is a shape, a pulse flag and a colour, with no text.
