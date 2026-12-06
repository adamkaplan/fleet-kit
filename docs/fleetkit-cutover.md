# fleetkit cutover (strangler, S6f)

The daemon (`bin/fleet-switchboard` plus the parts under `bin/switchboard/`) is being moved, a few functions at a time, onto
the parity-proven `fleetkit/` package. This file is the state of that move.

## Cut over so far

- S6f-1a: `parse_ttl` and `ttl_text` in `bin/switchboard/reminders.py` (the other grammar functions follow later).
- S6f-1c: `parse_when`, `grid_when`, `parse_every`, `next_tick`, `delayed_text` and `queue_age` in `bin/switchboard/reminders.py` delegate to `fleetkit.switchboard.reminders` through the same resolver and wrapper as S6f-1a (`_via_fleetkit` now takes any arguments); a fleetkit `ReminderError` becomes the daemon's with the identical message, any other failure writes one stderr line and the legacy body answers. `rearm_item` is not cut over.
- S6f-1b: `read_reminders` and `write_reminders` delegate to `fleetkit.switchboard.reminders_store` (resolved by `_fleetkit_reminders_store`, cached in `_FLEETKIT_REMINDERS_STORE`). The read passes the daemon's own `parse_bounded`, so the bound is identical. A failed write has not replaced the file (one `os.replace`, last), so the legacy retry is safe.
- S6f-2a: `tile_status`, `accent_for`, `caretaker_key` and `work_key` in `tools/fleet_hud_tiles.py` delegate to `fleetkit.hud.tiles` (resolved by `_fleetkit_hud_tiles`, cached in `_FLEETKIT_HUD_TILES`; every fleetkit failure writes one stderr line before the legacy body answers). The other functions of the file (`_tile`, `work_tiles`, `group_attempts`) are untouched and call the public names, which return the same values.
- S6f-3a: `format_ago`, `last_accepted_ts`, `compute_pane_health` and `backoff_delay` in `bin/fleet-heartbeat` delegate to `fleetkit.floor.health` (resolved by `_fleetkit_health`, cached in `_FLEETKIT_HEALTH`; every fleetkit failure writes one stderr line before the legacy body answers, and the wrapper never raises). The legacy bodies keep their names with a `_legacy_` prefix, unchanged. The wake helpers, the composer detectors, the Herdr class and the loop are untouched (S6f-3b).
- S6f-3b: `build_wake_message`, `opencode_empty_composer` and `pi_empty_composer` in `bin/fleet-heartbeat` delegate to `fleetkit.floor.wake` (resolved by `_fleetkit_wake`, cached in `_FLEETKIT_WAKE`; same fallback, one stderr line per fleetkit failure, never raises). `build_wake_message` resolves its default `command or ack_command()` in the script before delegating, because fleetkit's takes `command` explicitly. The Herdr class, the loop and everything that does I/O or reads the clock are untouched.

**The wake constants (S6f-3b).** fleetkit's functions take no constants as parameters: `fleetkit/floor/wake.py` reads its own `NON_ACK_ESCALATION_THRESHOLD` and `PI_FOOTER_MAX_LINES`, and the legacy bodies keep reading those of `bin/fleet-heartbeat` (which stay where they are, with the message text and `WAKEABLE_KINDS`, which names the public wrappers). `test_the_constants_the_legacy_bodies_read_match_fleetkit` holds them in step. Removal condition and deployment: see "The heartbeat's constants (S6f-3a)" below, the single owner of both. A failed stderr write is kept in `_WAKE_NOTES` (the last 20) and written by the next note that goes through; it never raises.
- S6f-4a: the launch-queue read side `queue_lines`, `queue_epoch`, `queue_fold` and `queue_view` in `bin/switchboard/launch_queue.py` delegate to `fleetkit.switchboard.launch_queue` (resolved by `_fleetkit_launch_queue`, cached in `_FLEETKIT_LAUNCH_QUEUE`; `queue_lines` passes the daemon's own `parse_bounded`; a `QueueError` becomes the daemon's `FactError` with the same message; every other fleetkit failure writes one stderr line before the legacy body answers). The write side follows in S6f-4b.
- S6f-4b: the write primitive `queue_append` and the pure `queue_hash` in `bin/switchboard/launch_queue.py` delegate to `fleetkit.switchboard.launch_queue` through the same resolver. A fleetkit `QueueError` becomes the daemon's `FactError` with the same message. `queue_append` falls back to its legacy body only when fleetkit is absent; any fleetkit failure is noted on standard error and re-raised as `FactError`, never retried, so a line is never appended twice. `queue_hash` writes one standard-error line per unexpected failure and answers from the legacy body. The composites (`queue_note`, `queue_add`, `queue_change`) keep calling the module-level name.
- S6f-2b: `merge_caretakers`, `swarm_view` and `merge` in `tools/fleet_hud_view.py` delegate to `fleetkit.hud.view` (resolved by `_fleetkit_hud_view`, cached in `_FLEETKIT_HUD_VIEW`; every fleetkit failure, a missing attribute included, writes one stderr line before the legacy body answers). `swarm_view` passes fleetkit's `note` hook a stderr writer, so its fault line is the one the legacy body prints. `build_view` is left out on purpose: it takes the sibling modules' `velocity` and `idle` as parameters, which the tool loads at import time; `_build`, `collect` and `run` call the public names, which return the same values.
- S6f-2c: `is_landing`, `velocity`, `sparkline_text`, `need_you_badge` and `render_ascii` in `tools/fleet_hud_velocity.py` delegate to `fleetkit.hud.velocity` (resolved by `_fleetkit_hud_velocity`, cached in `_FLEETKIT_HUD_VELOCITY`; every fleetkit failure writes one stderr line before the legacy body answers; the wrapper never raises). The legacy bodies keep their names with a `_legacy_` prefix, unchanged.

## The fallback design

Each function keeps its old body, renamed `_legacy_<name>` and unchanged. The public name is a thin wrapper that calls
`fleetkit.switchboard.reminders` when it imports. The import is resolved once at first use with the guarded idiom of
`bin/switchboard/fsm4_shadow_hook.py` (a plain import, then once more after adding the repository root to `sys.path`), is cached
in `_FLEETKIT_REMINDERS` and never raises. If the import fails, the attribute is missing, or the fleetkit function raises
anything unexpected, the wrapper returns the legacy result. A fleetkit `ReminderError` (a `ValueError`) is re-raised as the
daemon's `ReminderError` with the same message. Behaviour is byte for byte what it was.

This does not shrink the file yet. Follow-up: delete the `_legacy_` bodies once an install is shown to ship `fleetkit/`.

## Deployment finding

- Mac / checkout install: INSTALL.md runs the daemon from the cloned repository (`./bin/fleet-switchboard`, skills by
  symlink), so `fleetkit/` sits next to `bin/` and the idiom's root lookup finds it.
- Worker image: `cloud/worker/Dockerfile` copies single files (`COPY launcher/end_hook.py ...`) and has no `fleetkit` line, so
  `fleetkit/` is not copied into the image; a daemon there would take the legacy path.
- Nothing in the docs or the installer states that `fleetkit/` is shipped, which is why the legacy bodies stay for now.

Removal condition: the `_legacy_` bodies in `bin/switchboard/reminders.py` and `bin/switchboard/launch_queue.py` go in the first
slice after the worker image and the installer ship `fleetkit/`; until then the parity tests (`test_fleetkit_reminders.py`) keep
the two copies from drifting. An unexpected fleetkit failure is written to standard error every time before the fallback.

An import of fleetkit that fails for any reason other than the package being absent is written once to standard error before the legacy bodies answer.

Removal condition for `fleetkit/switchboard/agents_verify.py`: the copy ends in the slice that points `bin/switchboard/agents_verify.py` at it (as above, after the image and the installer ship `fleetkit/`) and deletes the bin copies of the extracted names; until then `test_fleetkit_agents_verify.py` keeps the two from drifting.

Every fleetkit failure (not only the first) of `read_reminders`, `write_reminders`, `parse_ttl` and `ttl_text` writes one line to standard error before the legacy fallback; only the import failure is noted once.
The record-json reader table in `TestRecordJsonReaders` (a security guard) now names `_legacy_read_reminders`: that body is the function that reads and calls `parse_bounded`; the public `read_reminders` only passes it on.

The store module `fleetkit/switchboard/reminders_store.py` still carries its own `parse_bounded` and store copies (S6b); the daemon passes its own parser, and the parity test `test_fleetkit_reminders_store.py` is the only thing holding the copies in step. No third copy is added; the copies go with the `_legacy_` bodies.

`tools/` ships with the repository checkout, next to `fleetkit/`, so the root lookup (the parent of `tools/`; the same for S6f-2a and S6f-2b) finds the package. The HUD is a consumer of `tools/fleet_hud_view.py` output: `herdr/layouts/fleet-hud` is JS and JSON and names no Python file (`grep -rn fleet_hud herdr/layouts` finds only the README's own prose), so the layout does not launch `fleet_hud_tiles.py` itself; the tool runs from the checkout wherever the view is run.

Deliberate exception (S6f-2b, and the same for the other cutovers): an unexpected fleetkit failure does not stop the HUD; the legacy body answers and one stderr line names the function and the error, so the failure is never silent. The legacy bodies of `tools/fleet_hud_tiles.py` and `tools/fleet_hud_view.py` (`_legacy_merge_caretakers`, `_legacy_swarm_view`, `_legacy_merge`) are the same strangler as the reminders ones and leave under the same removal condition. The guarded resolver (`_fleetkit_hud_tiles`, `_fleetkit_hud_view`) and `_via_fleetkit` exist once per tool, as the tools load by file path and share no module; they go with the legacy bodies, so a fix to the idiom is made in each until then.

**The heartbeat's constants (S6f-3a).** The fleetkit functions take no thresholds as parameters: they read their own module constants (`BACKOFF_STEPS`, `CHRONIC_*`, `NOT_WAKEABLE_STATUSES` in `fleetkit/floor/health.py`), so the wrappers pass only the legacy arguments. The legacy bodies keep reading the constants of `bin/fleet-heartbeat`, which stay where they are (`ATTEMPT_HISTORY` is not read by any of the four). The two sets have the same values; `test_the_constants_the_legacy_bodies_read_match_fleetkit` holds them in step, so a change to one must change the other until the legacy bodies go. Removal: the `_legacy_` bodies and the heartbeat's copy of these constants go in the slice that follows S6f-3b, once the heartbeat install is shown to ship `fleetkit/` (the condition in the paragraphs above); `fleetkit/floor/health.py` and `fleetkit/floor/wake.py` are then the only owners (S6f-3b's `_legacy_` bodies and constant copies go in the same slice) and the constant-equality tests go with them.

The heartbeat runs from the checkout: the plist template `templates/com.fleet-kit.heartbeat.plist` (LABEL `com.fleet-kit.heartbeat`) points at `bin/fleet-heartbeat`, so the root lookup (the parent of `bin/`, from the script's real path, following symlinks) finds `fleetkit/`. If an install ever copies the script alone, the import fails as an absent package, silently, and the legacy bodies answer; the result is the same. The wrapper costs one list test and one call beyond the legacy cost, and the import is tried once, not per tick.

The merge gate (fk-t57): the pure gate predicates of `bin/merge_gate.py` are intentionally duplicated in `fleetkit/switchboard/merge_gate.py` (the list is `MGK_FUNCS` and `MGK_CONSTS` in `tests/switchboard/test_fleetkit_merge_gate.py`, which pins each to the legacy source text). The end condition: the fk-t57 cutover task points `bin/merge_gate.py` at the fleetkit module and deletes the legacy copies; the copy exists now so the predicates are proven equal before any wiring touches the live merge path.
