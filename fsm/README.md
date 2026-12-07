# fsm: Lean 4 definitions for fleet state machines

This directory holds the Lean 4 side of the fleet's finite-state-machine work.
It is a small scaffold: definitions only, no proofs yet.

Standing rule: Lean covers stateful lifecycles/contracts/invariants, not
stateless UI/docs/refactors.

## Layout

- `lean-toolchain`: the pinned Lean version.
- `lakefile.toml`: package `fleetkit-fsm`, library `FleetKitFsm`, executable
  `fsm-export`. No external packages.
- `FleetKitFsm/Core.lean`: `Machine`, `Terminal`, `Reachable`, `Invariant`,
  `DeadlockFree`.
- `Main.lean`: the `fsm-export` entry point (a stub that prints usage, exits 1).

## Build

    cd fsm && lake build

Tables are exported with `lake exe fsm-export` (not implemented yet). The
Python engine in `fleetkit/fsm/` reads tables from `fleetkit/fsm/tables/`.

Lean runs at build/CI time only. Nothing at runtime needs it.
