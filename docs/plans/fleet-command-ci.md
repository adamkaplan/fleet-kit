# Fleet Command CI workflow

The workflow text is `docs/plans/fleet-command-ci.workflow.yml.txt`. It is a `.txt` because the Floor app token cannot
push `.github/workflows`.

## What it runs

The jobs `rust-workspace`, `lean-fsm` and `gui-check` are defined in the workflow file, which is the only place that
lists their steps. `gui-check` runs by `workflow_dispatch` only and is expected to need iteration. Until the
exporter lands there is no vector regeneration step, so the vectors are not checked against Lean here.

## Install

The owner runs, with a token that has the workflow scope:

```
cp docs/plans/fleet-command-ci.workflow.yml.txt .github/workflows/fleet-command-ci.yml
```

then commits the file.

## The first red run

Expect red. Likely failures, in this order:

1. Rust compile errors in the 8 ports written blind.
2. The vector tests (a port disagrees with a hand-derived vector).
3. Lean proofs with `PENDING PROOF` lines.

Fix one class at a time and re-run.

## Not enough alone

This file does not meet the Phase 0 exit criteria: a green `lake build` with zero warnings, an empty vector
regeneration diff, an empty PENDING list and the exporter `lean-t06b`.

Until it is installed the `.txt` is the only copy; delete it when the owner installs the workflow.
