# fleetkit cutover (strangler, S6f)

The daemon (`bin/fleet-switchboard` plus the parts under `bin/switchboard/`) is being moved, a few functions at a time, onto
the parity-proven `fleetkit/` package. This file is the state of that move.

## Cut over so far

- S6f-1a: `parse_ttl` and `ttl_text` in `bin/switchboard/reminders.py` (the other grammar functions follow in S6f-1b).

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

Removal condition: the `_legacy_` bodies and the size row of `switchboard/reminders.py` in docs/architecture.md go in the first
slice after the worker image and the installer ship `fleetkit/`; until then the parity tests (`test_fleetkit_reminders.py`) keep
the two copies from drifting. An unexpected fleetkit failure is written once per function to standard error before the fallback.
An import of fleetkit that fails for any reason other than the package being absent is written once to standard error before the legacy bodies answer.
