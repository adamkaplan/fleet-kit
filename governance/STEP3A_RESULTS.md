# Caretaker governance step 3a results

Start invariant: branch `main`, exact HEAD `ede34ef85ca262facfbee2781cc60e5a831bc78f`. All three required ancestors were verified with `git merge-base --is-ancestor` (exit 0). The model is pure Lean and reuses `GenericExecKernel.decideCaretakerHealth`; there is no Azure, deployment, Go or Python policy wiring.

## Rule evidence

| rule family | exact input/output table | proof/theorem | vector IDs | outside call | control/mutant | command | exit | last lines |
|---|---|---|---|---|---|---|---|---|
| Launch | exact role/identity/key/charter/registry/P0 areas -> launched, idempotent, or a named refusal; malformed and cross-environment facts fail closed | `no_second_live_repo`, `lane_requires_exact_disjoint_p0`, `malformed_launch_never_admits`, `duplicate_launch_idempotent` | `launch_repo_valid`, `launch_duplicate_repo_live_refused`, `launch_staging_grant_cross_environment_refused`, `launch_lane_*`, `launch_malformed_role_refused` | none | `mutant_duplicate_repo_fails_anchor`; `mutant_remove_charter_fails_anchor`; `mutant_allow_overlap_fails_anchor` | `lake build` | 0 | `Build completed successfully (50 jobs).` |
| Health composition | the existing raw `CaretakerHealthInput` -> exactly `decideCaretakerHealth`; wrapper rejects identity mismatch | `scoped_health_delegates`, `scoped_unknown_is_not_dead_or_healthy`, existing `caretaker_*` theorems | all 15 `health_*` rows replay the existing classifier and its expected action/reason | none | `mutant_independent_health_fails_anchor` | kernel `--replay vectors.json` | 0 | `{"failures":[],"passed":115,"total":115}` |
| Replacement | enabled/readable/reconciled/current/exact-grant/dead-or-time-over/below-cap/no successor -> successor at current+1; otherwise named refusal/idempotent | `replacement_spawn_exact_successor`, `duplicate_replacement_idempotent` | `replacement_healthy_refused`, `replacement_unknown_unreadable_refused`, `replacement_*spawns_next_generation`, `replacement_successor_exists_idempotent`, `replacement_cap_reached_refused`, `replacement_stale_generation_refused`, cross identity rows | none | `mutant_unreadable_spawn_fails_anchor`; `mutant_stale_spawn_fails_anchor` | kernel `--replay caretaker-step3a-vectors.json` | 0 | `{"failures":[],"passed":49,"total":49}` |
| Generation fence | generation 0 initial-register only; exact registration replay; larger exact eligible takeover; stale/future/replaced registration refuse all effects | `old_generation_cannot_act` (effect-independent), `effectAnchor` exhaustive table | `generation_initial_register_exact`, `generation_stale_action_refused`, `generation_larger_takeover_exact`, `generation_future_unregistered_refused`, `generation_old_{ack,send,replace}_after_successor_refused`, `generation_retire_scope` | none | `mutant_old_generation_fails_anchor` | `lake build CaretakerGovernanceTests` | 0 | `Build completed successfully (11 jobs).` |
| Staging isolation/lifecycle | exact opaque tenant/repo/environment for every resource; repo all-closed -> sleep, lane all-done -> retire, both non-destructive | `cross_environment_refuses_and_separates_keys`, `production_mutation_cannot_cross_environment`, `same_generation_different_environment_unrelated`, `lifecycle_decisions_are_non_destructive` | `environment_exact_staging_launch_allowed`, production same-generation key, cross environment/resource/tenant refusals; `lifecycle_repo_sleeps_non_destructively`, `lifecycle_lane_retires_non_destructively` | none | `mutant_environment_equality_fails_anchor` | vector guard | 0 | `caretaker step3a vector guard: 49 closed rows, all anchors present` |

The `roleAnchor` and `effectAnchor` total matches are constructor guards: adding a constructor without a new model/anchor case makes the Lean build fail. `test_caretaker_step3a_vectors.py` rejects open top-level/row keys, duplicate IDs, and missing Lean anchors. RPC handlers additionally call `requireExactKeys` for every new method and nested identity/record object; an extra-key probe returned exit 0 with JSON-RPC `-32602` and `Invalid params`.

## Proof and vector inventory

- Proof/model: `fsm/generic-exec-kernel/CaretakerGovernance.lean`
- Mutation/control anchors: `fsm/generic-exec-kernel/CaretakerGovernanceTests.lean`
- Parser/coverage guard: `fsm/generic-exec-kernel/test_caretaker_step3a_vectors.py`
- RPC registration/parsers: `fsm/generic-exec-kernel/Main.lean`
- Replay vectors: `fsm/generic-exec-kernel/caretaker-step3a-vectors.json`
- New vector count: 49. It includes all 15 existing caretaker-health rows with unchanged inputs and expectations.
- The source scan for `sorry`, `admit`, `custom axiom`, `unsafe`, `implemented_by`, and `csimp` found no prohibited occurrence (the ordinary word `admits` in a theorem name is not a tactic or hole).

## Exact commands and exits

```text
cd fsm/generic-exec-kernel && lake build
exit 0; last line: Build completed successfully (50 jobs).

cd fsm/generic-exec-kernel && lake env lean CaretakerGovernance.lean
exit 0; no output (the separately checked module emitted no warning).

cd fsm/generic-exec-kernel && .lake/build/bin/fleet-generic-exec-kernel --replay caretaker-step3a-vectors.json
exit 0; last line: {"failures":[],"passed":49,"total":49}

cd fsm/generic-exec-kernel && .lake/build/bin/fleet-generic-exec-kernel --replay vectors.json
exit 0; last line: {"failures":[],"passed":115,"total":115}

python3 fsm/generic-exec-kernel/test_caretaker_step3a_vectors.py
exit 0; last line: caretaker step3a vector guard: 49 closed rows, all anchors present

git diff --check
exit 0; no output.

bin/check-public-names
exit 0; last line: check-public-names: skipped: no private-names list (set FLEET_PRIVATE_NAMES_FILE, or FLEET_PRIVATE_NAMES)
```

Unavailable in the light XS worker: `fleet-switchboard heavy --changed --list`, listed full suites, `tools/guard-set --run`, local Mac suite, and deployment checks. Per the brief these are heavy-executor/handoff checks, not silently claimed as passing. No `git push` or `spire land` was run.

## Change ledger

| item | old | new/reason |
|---|---|---|
| Caretaker launch policy | only Python stateless oracle at start | typed Lean launch model with exact identity, charter, P0/disjoint-area and idempotency rules |
| Caretaker health | existing generic-exec classifier | unchanged classifier, wrapped only with exact scope identity |
| Replacement/generation | unspecified in this Lean module | closed replacement and effect fence with exact next generation and successor identity |
| Staging boundary | absent from this model | opaque exact environment/tenant/repo key; cross-scope refusal |
| Replay | 115 generic rows | existing 115 remain green plus 49 checked-in step-3a rows |
| Runtime wiring | none | Lean JSON-RPC parser/replay methods only; no Go/Python production policy |

## Hashes

- Start commit: `ede34ef85ca262facfbee2781cc60e5a831bc78f`
- Staged payload diff SHA-256 before this evidence file: `62a16a893756f3a4534b72d3e7363a772ff60fe307c14ac74b13023f0a8a101d`
- Git tree before this evidence file: `f01820d78421b756fe0a9bd7fb61b21956acc57e`
- `CaretakerGovernance.lean` SHA-256 at verification: `85c8edc7b43b7a3e6542fece7ab7900d50910f90ebe7ae2f19aa11e7ab436dfb`
- `CaretakerGovernanceTests.lean` SHA-256 at verification: `f6fea745639d3e5e3bdc018caa1db4505242c22ded4d4d318c2a5cd2101780f4`
- `caretaker-step3a-vectors.json` SHA-256 at verification: `34efc1dc28486d7db4782062f0dd8bc49072942372cac35b9f2bc614769da528`
- Final commit/tree/diff are reported by `git` after this self-describing evidence file is committed. A bundle SHA-256 is necessarily produced after commit; the handoff command must be `git bundle create caretaker-step3a.bundle ede34ef85ca262facfbee2781cc60e5a831bc78f..HEAD` followed by `sha256sum caretaker-step3a.bundle`. Claiming a pre-commit value would be false.
