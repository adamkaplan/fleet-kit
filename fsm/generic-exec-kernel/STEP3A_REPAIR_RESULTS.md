# Caretaker step 3a repair results

Start was exactly `b9d6063e5be74f706d21f52c5029454d48dc3e7b` with tree
`6fcb417495e9f53656213d80993c03443b4b6801`, parent
`ede34ef85ca262facfbee2781cc60e5a831bc78f`, and source
`e7204c02a8f84e112437b8537e4616413b4bdda0`. The candidate commit and its
tree hash are reported by the orchestrator after commit; neither is self-hashed here.

All RED controls are compile-time conjunctions: the production decision has the named
refusal while the single-condition-removed control admits. Their GREEN command was
`lake build CaretakerGovernanceTests` (exit 0, `Build completed successfully (11 jobs)`).

| Point | RED vector/control and exact text | GREEN result, old rule to new rule | theorem/vector anchors | outside-call / IO shape |
|---|---|---|---|---|
| 1 | `mutant_duplicate_coordinate_fails`: `refused "initiative_item_revision_live" ∧ mutant .launched`; `mutant_overlap_fails`: `refused "approved_area_overlap" ∧ mutant .launched` | Replaced repo-global/lane-P0 cardinality with exact initiative+item+graph liveness and pairwise approved-area overlap. 96/96 replay, exit 0. | `duplicate_live_coordinate_refuses` line 368; `launch_same_coordinate_live_refused` line 1295, `launch_overlap_area_refused`, positive `launch_multiple_repo_disjoint_allowed` | `exec.caretaker_launch_step`; exact closed JSON fields only |
| 2 | `mutant_permission_fails`: `refused "permission_refused" ∧ mutant .launched`; absent/stale/wrong-holder/generation rows were RED on the old optional-grant shape | Required exact saved permission, initiative/item/plan/operation/graph/grant/holder binding. 96/96 replay. | `allowed_launch_binds_saved_scope` line 354; absent/stale/holder/generation/plan/operation/graph rows | no request-created permission; saved permission is parsed independently with exact nested keys and types |
| 3 | `mutant_unreadable_fails`: `refused "registry_unreadable" ∧ mutant .launched 1`; `launch_unreadable_registry_refused` | `factsReadable=false` is now an error, never `[]`; readable empty still launches only after exact checks. | `decideCaretakerLaunch` line 154; `launch_unreadable_registry_refused`; replacement unreadable control line 96 | one stable `registry_unreadable` / `replacement_facts_unreadable` output for the shell to turn into one duty |
| 4 | `launch_replay_changed_charter_content_refused` and changed-content/retired controls; exact key no longer searches live-only state | Replay scans complete registry, checks all saved content, and returns stored generation/status. Same key changed content conflicts. | `launch_replay_live`, `launch_replay_after_retire`, `launch_replay_changed_charter_content_refused` | replay is a saved answer; no new effect, exact generation and `live`/`retired` returned |
| 5 | `mutant_old_generation_fails`: old generation refused while mutant `allowCurrent`; `mutant_replacement_generation_fails` | `LiveCaretaker.generation` is stored; replacement is `current+1`; replay is distinct from a new action. | `old_generation_cannot_act`; `current_action_is_not_replay` line 142; `generation_old_ack/send/retire/replace_refused`; takeover row | `allow_current` and `idempotent_current` are separate outputs |
| 6 | endpoint/repository/destination/environment controls each show `decideEnvironmentIsolation=refused` and the one-check-removed mutant allowed | Fixed service identity, holder, endpoint, repository and destination bind to exact grant/request; staging cannot use production scope and production remains exact. | `allowed_isolation_binds_every_resource` line 384; controls lines 179-191; `isolation_*_refused`, `isolation_production_exact_allowed` | `exec.caretaker_environment_isolation` returns an isolation key only after all resource-list and service equalities pass |
| 7 | Removed the weak production-mutation and trivial non-destructive theorem names; no retained compatibility claim | Replaced them with `allowed_launch_binds_saved_scope` and `allowed_isolation_binds_every_resource`; generation/lifecycle decisions have exact names. | theorem names and vectors in row 2/6; lifecycle rows `lifecycle_repo_sleeps`, `lifecycle_lane_retires` | proofs inspect policy values; lifecycle RPC remains observation-only |
| 8 | `mutant_unreadable_fails`, duplicate/overlap/permission/scope, replacement unreadable/stale, old generation, and endpoint/repo/destination/environment controls all remove one condition and admit | No constant Boolean mutants; constructor anchors enumerate roles/effects. Denied vectors have unmutated passing controls. | `CaretakerGovernanceTests.lean:58-191`; `roleAnchor`, `effectAnchor`; derived `model_errors` guard | test shell invokes the real native RPC for missing, wrong-type and trailing-shape probes for every new field |

## Required step 2 rules

| Rule | Exact coverage and status | theorem/vector ID and location |
|---|---|---|
| `InitiativeProgressStep` | Implemented here because no exact existing Caretaker progress fold existed. Any owned open result waits; an all-satisfied exact plan advances once; a changed plan refuses. | `initiative_progress_cannot_complete_with_open_result` line 413 and `satisfied_progress_advances_once` line 424; `initiative_progress_open_wait`, `initiative_progress_satisfied_advance` line 4349, changed-plan row |
| `VisibleDutyLifecycle` | Implemented here. Unknown/unreadable/absent all retain visible duty semantics; first occurrence opens one duty, repeat keeps it, exact resolution closes it. Unknown never becomes confirmed absence. | `unreadable_never_confirmed_absent` line 445; `visible_duty_unreadable_opens_once` line 4399, keep/resolution/absent rows |
| Changed plan while running | Exact local machine added and additionally consistent with Step 2 `freshDispatchCheck` plan checks in `GovernanceStep.lean`; a running admitted digest/revision change refuses before mutate or replay. | `changed_plan_running_cannot_mutate_or_replay` line 467; `running_changed_digest_refused` line 4462 and revision row; Step 2 source function `freshDispatchCheck`/`decideOrderDispatch` in `GovernanceStep.lean` |

## Verification

- `lake build`: exit 0, final line `Build completed successfully (50 jobs)`.
- Direct `CaretakerGovernance.lean` and `CaretakerGovernanceTests.lean`: exit 0, no output or warnings.
- Generic replay: `{"failures":[],"passed":115,"total":115}`.
- Expanded Caretaker replay: 96/96, zero failures.
- `python3 test_caretaker_step3a_vectors.py`: `caretaker step3a vector guard: 96 closed rows, all derived families and parser probes present`.
- `git diff --check`: exit 0. Public-name checker ran; no configured list was present, reported skipped.
- Source audit over all changed Lean files: no `sorry`, `admit` tactic, custom `axiom`, `implemented_by`, `unsafe`, or `csimp`. Legacy English words such as “admitted” are unrelated.
- Zero skips and no verification gap in the Lean/model commands above.
- The workflow replay-omission finding is an orchestrator-owned CI integration gap. No `.github/workflows/*` file was changed in this worker.
