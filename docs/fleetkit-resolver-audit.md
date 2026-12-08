# Fleetkit resolver roots

A guarded fleetkit resolver imports `fleetkit` from the repository root (where `fleetkit/` sits). A root one level off
makes every call fall back silently to the legacy body.

A part in `bin/switchboard/` runs in two places: standalone (its own `__file__`, three levels below the root) and exec'd
inside the daemon entry `bin/fleet-switchboard` (its `__file__`, two levels below). Its resolver therefore tries both
depths and takes the one that holds `fleetkit/`. Flat `bin/*.py`, `tools/*.py` and `bin/fleet-heartbeat` use two levels.

`tests/switchboard/test_fleetkit_resolver_roots.py` finds every resolver by `ast`, evaluates it under each real
`__file__` and imports `fleetkit` with only `bin/` on `sys.path`. It also pins that the two-dirname and three-dirname
idioms are each wrong in one of the two contexts. That test is the list of files; this page does not repeat it.

The daemon entry is installed as a symlink, and `os.path.abspath(__file__)` does not follow it, so a part looked for `fleetkit/`
next to the link. Parts in `bin/switchboard/` take their root from `os.path.realpath(__file__)`;
`tests/switchboard/test_symlink_roots_parts.py` pins it.
The same holds for the entry scripts in `bin/` and the tools in `tools/`: they use `os.path.realpath(__file__)`, and
`tests/switchboard/test_symlink_roots_entries.py` pins it (the daemon's own re-run of itself by `abspath` is the one listed exception).
