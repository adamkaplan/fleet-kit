# FleetCommandFsm: Lean 4 state machines for Fleet Command

Purpose: the formal model of Fleet Command's stateful behaviour. Library
`FleetCommandFsm` (see `../lakefile.toml`); root module `../FleetCommandFsm.lean`.

When Lean applies: see the standing rule in `../README.md`.

Status: skeleton. The eight Phase 0 modules and the golden vectors land in
later steps.

Phase 0 exit gate:

- zero `sorry`, zero `admit`, zero custom `axiom`;
- a zero-warning `lake build` of all modules;
- deterministic regeneration of the golden vectors, with an empty diff against
  the committed ones.

Lean runs at build/CI time only (Floor workers cannot compile it).
Fast local checks: `tier1.sh` at the repository root.
