# Commissioning recipe: worker pitfalls

Notes for anyone landing a change in this repository, taken from problems that recurred in earlier refactor waves.
This page owns no rule and no command: each point names the place that does. The commands live in `.spire/land.json`
and `docs/guard-set.json` (the guard set); the rules live in the tests and documents named below.

## Run the checks the way the land step does

- Start every `bin/test-switchboard` command with `export FLEET_HEAVY=off &&`, as the land step does. Without it a
  heavy test behaves differently on a small machine.
- Run test classes one at a time and cap the output (`| tail -30`). Never run the bare full suite on a small machine.
  If a combined run fails, rerun its classes singly to name the failing test and its message.
- Before committing and after the last change, run the guard set exactly as `docs/guard-set.json` lists it, plus the
  size-ceiling and public-name checks as `.spire/land.json` defines them.

## Moved names (TestSupportRebinding)

A module-level name in a new test file carries a unique prefix and is never a name a support module defines (for
example `_load`). Rebinding a support name shadows it for every importer.

## Class registration (TestEveryTestClassIsolates)

Register every new test class in `bin/test-switchboard` in the same commit, as a class that builds no World unless it
derives from the world base. Do it inside an existing line: the file must not gain a line.

## Architecture rows (TestArchitectureDocument)

Size rows are ceilings, not targets; exact-count rows (such as the one a dynamic import in a part needs) must match
what the test computes. `docs/architecture.md` states the rules. Mechanical impact-matrix names are derived, never
hand-written: `tools/derive-closure --check` reports a mismatch.

## Precheck

`tools/fleetkit-precheck` is a quick first run before `tools/guard-set --run`; the land step stays the authority. Its docstring describes it.

## Hot files

Many changes touch the architecture rows, the registration lines, the parts list and the CI test file list. Make a
minimal edit (add your rows, never reformat or reorder). On a rebase conflict keep both sides' additions, rerun the
guard set once, and land again.

## Public names

Nothing private belongs in a tracked file, commit message or PR text; use neutral names. `AGENTS.md` describes the
check.
