# Fleet Command GUI window (phase 2, slice A2)

## What it shows
A calm dark window: a tab strip (one tab per panel of `fleet_command_app::panels`, keys 1 to 6) and the
selected panel's lines, each coloured by its tone (calm grey, info blue, warn amber,
alert red, done green). The key bindings are defined by `key_to_command` in `src/model.rs`; `handle_key` in `src/main.rs` applies them (unverified GPUI hookup).

## Model/shell split
- `src/model.rs` is pure and std-only (plus the views crate): selection with wrap-around,
  tab labels, tone classes, key mapping. It carries the unit tests.
- `src/main.rs` is the only file that imports `gpui`; it is thin glue around the model.

The crate declares its own empty `[workspace]` and is not a member of the root workspace:
an optional dependency would still be resolved into `Cargo.lock`, which would break every
offline `cargo test` of the workspace.

## Build
`cargo run --manifest-path crates/fleet-command-gui/Cargo.toml` (needs network and a
GPU-capable desktop). It depends on the `fleet-command-app` crate for the demo snapshot.

## Not verified
- Never compiled: no Rust compiler and no network were available when it was written.
- Nobody could fetch GPUI: the version (`0.2`) and every API call are guesses.
- Every `UNVERIFIED-GPUI` marker in `src/main.rs` is the repair list.
- The colours are a first pick, not the V2 design.

## Snapshot
The window opens a real snapshot the way the text app does:
`cargo run --manifest-path crates/fleet-command-gui/Cargo.toml -- --snapshot <path> [--panel <id>]`.
- No `--snapshot`: the demo snapshot is shown.
- `--snapshot <path>`: the file is read in `main.rs`; an unreadable file prints
  `cannot read <path>: <err>` to stderr and exits 2.
- `--panel <id>` picks the start panel; an unknown id is shown as an error in the window.
- A bad snapshot never crashes: the error text is shown in the window body in the Alert colour.
- The pure parts (`parse_args`, `load_panels`) live in `src/model.rs` with unit tests.
- Rust not compiled in this sandbox (no cargo).
