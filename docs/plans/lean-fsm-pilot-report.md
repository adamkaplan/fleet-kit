# Lean FSM pilot report (lean-t10)

Pilot machine: the FSM-4 decision / escalation machine (`fleetkit/fsm4/step.py`). Plan: `docs/plans/lean-fsm-adoption.md`.
This report states what is in the repository, not what was planned.

## 1. What the pilot delivered

Landed files:

- Engine: `fleetkit/fsm/__init__.py`, `fleetkit/fsm/table.py` (immutable table), `fleetkit/fsm/engine.py`; test `tests/switchboard/test_fleetkit_fsm_engine.py`.
- Lean scaffold: `fsm/lean-toolchain`, `fsm/lakefile.toml`, `fsm/FleetKitFsm.lean`, `fsm/FleetKitFsm/Core.lean` (Machine, Terminal, Reachable, Invariant, DeadlockFree), `fsm/README.md`; test `tests/switchboard/test_fsm_scaffold.py`.
- Lean model: `fsm/FleetKitFsm/Decisions.lean`, definitions only; static test `tests/switchboard/test_fsm_decisions_spec.py`.
- Generated table: `tools/fsm_table_decisions.py` (`--write`, `--check`) and the committed `fleetkit/fsm/tables/decisions.py` (header carries `SPEC_SHA256`); test `tests/switchboard/test_fsm_decisions_table.py` (three-way parity: Lean names, table, `fleetkit.fsm4.step`, over the recorded vectors); `tests/switchboard/test_fsm_names_coverage.py`.
- Negative and mutation tests over the table: `tests/switchboard/test_fsm_decisions_negative.py`.
- CI workflow text: `docs/plans/fsm-proofs.workflow.yml.txt` (not installed, see 3).

Missing:

- The Lean exporter. `fsm/Main.lean` is a stub that prints usage and exits 1; there is no `fsm/FleetKitFsm/Export.lean`. The committed table is produced by the Python generator, not by Lean; until the exporter lands, the workflow's drift check runs that generator's `--check`.
- Any proof. `Decisions.lean` has definitions and no theorems.
- `fsm/specs.sha256` and the trace-conformance replay tool (plan sections on the land gate and shadow traces).
- `.github/workflows/fsm-proofs.yml`.

## 2. Findings

1. The python decision machine has no terminal states. A closed state still answers every command with `refused.closedAsk` (and records a decision); nothing is absorbing in the sense `Terminal` expects. Any "closed stays closed" theorem must be stated over the state flag, not as deadlock freedom or terminality. Not a bug fix: the owner decides whether closed should be terminal.
2. Two copies of the rules. `Decisions.lean` restates the rules of `fleetkit/fsm4/step.py`. `fleetkit/fsm4` stays the source of truth; the Lean spec is a checked mirror. Drift is meant to be caught by the CI diff of the exporter output against the committed table. That diff cannot run until the exporter exists and CI is installed; until then drift is caught only by the offline parity tests.
3. A model transcribed from the Python can repeat a mistake twice; the recorded vectors are the independent oracle.

## 3. Limits

- Floor workers cannot compile Lean. NOTHING Lean has been compiled: not the scaffold, not `Decisions.lean`. Its static tests only read the text.
- The owner must install the workflow (`docs/plans/fsm-proofs.workflow.yml.txt` to `.github/workflows/fsm-proofs.yml`; the app token cannot push workflow files) and it must run green.
- Proofs (lean-t05) wait for that first green run. Until then every Lean statement here is unchecked.

## 4. Corrections to the plan text

- The plan said the CI job is continue-on-error until its first green run. Final decision: NO continue-on-error (council P10/P11); the job gates only once the owner installs the workflow (section 3). This section is the one place the decision is stated.
- The plan layout showed `FleetKit/Fsm/...` and `lakefile.lean` (now corrected). The specs live under `fsm/` (library `FleetKitFsm`, `lakefile.toml`), not under `lean/`.
- `fsm4` does not import `fsm` yet; the layer is used by tests only.

## 5. Owner decisions

1. Install the workflow (copy the text file; a normal commit, not a Floor land).
2. Lean in the worker image, or CI-only (today: CI-only by necessity).
3. Enforce modes for the engine need the fallback-rule decision: stderr line plus legacy answers, the owner decision cited from the docker_reaper (fk-t82) paragraph of `docs/fleetkit-cutover.md`.
4. Whether a closed decision machine should become terminal (finding 1).

## 6. Next machines

| Task | Machine | Status |
|---|---|---|
| lean-t11 | Launch queue lifecycle | not started |
| lean-t12 | Reminder delivery lifecycle | not started |
| lean-t13 | Heartbeat pane supervision tick | not started |

All three depend on this report and on the first green CI run for proofs; their specs may start earlier, as definitions only.
