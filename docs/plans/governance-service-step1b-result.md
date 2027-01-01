# Governance assignment completion step 1b v4 — result

Approved base: `5311b49c77525ecc210885e5b0659fe375e025c9`.

The supplied v3 candidate patch was applied first. This repair changes neither `workspec.v1` nor an existing result wire format, adds no second graph/work list, places no completion/retry/readiness policy in Go, and introduces no `sorry`, `admit`, custom axiom, `unsafe`, `implemented_by`, or `csimp`.

## CoS 15-point resolution

| Finding | Resolution / evidence | Exact file(s) |
| --- | --- | --- |
| 1 | `settle` validates the `PlanGraph`: empty plans, missing, duplicate, and foreign records are refused and named; one exact key/revision/criteria record is required. | `GovernanceCompletion.lean` |
| 2 | `SettlementState` contains only a stored accepted decision; refusal is never retained as a repeatable decision. `acceptedOnce` is gone. | `GovernanceCompletion.lean` |
| 3 | `RequiredItemFacts.blocked` stores the complete `BlockFact`; evidenced waits and service `noProgress` carry their backing facts. | `GovernanceCompletion.lean` |
| 4 | `AttemptHistory` compares a new failure with every earlier failure; platform faults permit exactly one keyed, timed scheduled retry. | `GovernanceCompletion.lean` |
| 5 | Judged and principal acceptance require non-empty actors plus item revision and criteria-digest binding. Judged acceptance also names work/acceptor independently. | `GovernanceCompletion.lean`, `Main.lean` |
| 6 | A landed item consumes the successful writing operation's landed commit and its exact plan destination; current containment and checks are still required. | `GovernanceCompletion.lean` |
| 7 | `readyAndChooseOnCommonBase` derives terminal IDs from saved item facts. No caller terminal list enters this route. | `GovernanceCompletion.lean`, `Main.lean` |
| 8 | `allPredecessorsSatisfied` retains `true` for a root with no base; non-roots still require one common base. | `GovernanceGraph.lean` |
| 9 | `GovernanceStep` imports and executes `bindClaim`/`orderUsesClaimBase` and typed `OperationKey`; the former caller-terminal route and legacy readiness functions were removed. Claim/order store and compare the operation key plus item/role/number. | `GovernanceStep.lean`, `GovernanceGraph.lean`, `Main.lean` |
| 10 | The 18-row file contains typed, executable JSON inputs and expected outputs; `gov.completion_probe` is dispatched by the compiled executable and `--replay` uses it. | `Main.lean`, `governance-completion-vectors-v3.json` |
| 11 | Journal/service tests define real-kernel helpers, send each vector over JSON-RPC to the compiled kernel, verify output, then fail only at the explicit step-2 omission. | `completion_v3_support_test.go` in each package |
| 12 | General theorems cover exact terminal records, open/blocked/missing refusal, refusal-then-finished acceptance, caretaker input independence, landed-code evidence, history replay, one active writer, and base/order binding. | `GovernanceCompletion.lean` |
| 13 | `caretakersExecutionMayEnd` is removed; `caretakerEndStep` models execution end while assignment/duties remain open. | `GovernanceCompletion.lean` |
| 14 | `lake build` was run locally on Lean 4.37.0; README and plan-template each receive the one requested local-compilation wording correction. | `README.md`, `docs/plan-template.md` |
| 15 | Builds, all three replay sets, compile-only Go packages, and 36 real-kernel red tests were verified as recorded below. | this result |

## Requirement matrix

| Requirement | Lean rule | Theorem / witness | Vector | Journal red | Service red | Source |
| --- | --- | --- | --- | --- | --- | --- |
| Exact plan completion / caretaker statement inert | `settle`, `disposition` | `accepted_non_repeated_has_exact_terminal_record`; `caretaker_statement_changes_no_disposition` | 01 | Journal 01 | Service 01 | Lung terminal guard; v4 repair |
| Missing item refused | `exactRecordsForPlan` | `open_blocked_or_missing_is_not_accepted` | 02 | Journal 02 | Service 02 | own |
| Repair satisfies failed item | `evidenceSatisfiesProof` | successful-writer witness | 03 | Journal 03 | Service 03 | own |
| Owned wait | `blockIsValid` | block execution vectors | 04–05 | Journal 04–05 | Service 04–05 | vbm `Kind`; own |
| One writer | `startOperation` | `start_operation_preserves_single_writer` | 06 | Journal 06 | Service 06 | v3/v4 multi-operation rule |
| Accepted replay only | `SettlementState`, `settle` | accepted-record theorem | 07 | Journal 07 | Service 07 | Lung shape; v4 |
| Current landing | `evidenceSatisfiesProof` | execution vectors | 08, 11 | Journal 08, 11 | Service 08, 11 | own |
| Judged/principal binding | `evidenceSatisfiesProof` | `judged_or_planning_evidence_never_satisfies_landed_code` | 09–10 | Journal 09–10 | Service 09–10 | own |
| Changed-fact retry / one platform retry | `changedFactPermitsAttempt`, `nextAttemptDecision` | history and timed-retry theorems | 12, 17–18 | Journal 12, 17–18 | Service 12, 17–18 | v3 #670 + v4 |
| One common base | `readyBase` | `ready_choice_has_one_base_for_all_predecessors` | 13 | Journal 13 | Service 13 | v3 #691 |
| Claim/order base | `bindClaim`, `orderUsesClaimBase` | `ready_order_is_accepted_only_on_bound_base` | 14 | Journal 14 | Service 14 | v3 #691 |
| All role results retained | `OperationKey`, `resultAlreadyCounted` | executable operation vectors | 15–16 | Journal 15–16 | Service 15–16 | v3 #693 |
| Caretaker end keeps duties | `caretakerEndStep` | `caretaker_end_keeps_assignment_and_duties` | cross-cutting | tests 01/14 | tests 01/14 | own |

## Changed rules

| Rule | Old | New | Reason |
| --- | --- | --- | --- |
| Settlement input | Facts alone, empty list accepted, caller completion state | Exact `PlanGraph` + saved facts; one bound record per item | Prevents forgotten items and foreign/duplicate facts |
| Repeat state | Refusal or acceptance stored | Only accepted cancelled-name decision stored | A refusal must be reconsidered after facts change |
| Block record | Reconstructed claimant tuple | Entire evidenced `BlockFact` | System waits and service `noProgress` must be representable |
| Retry | Latest failure comparison and unlimited scheduled retry | All-history fact comparison; one timed scheduled platform retry | Prevent A/B/A/B loops and repeated platform retries |
| Proof actors | Empty actor could differ and pass | Named actors and exact revision/digest binding | Independent judgement and principal acceptance |
| Code landing | Independent landing fields | Successful writing result supplies commit; plan supplies destination | Binds operation evidence to the item |
| Readiness | Caller `terminalIds` and split predecessor bases | Saved dispositions and a single common base | Prevent Go from declaring terminal state |
| Operation identity | One item `operationId` route | `(assignment,item,revision,role,runningNumber)` drives claim/order and saved order | Required multi-operation policy |
| Caretaker end | Constant `true` | Explicit step ending execution while retaining assignment duties | Duties are not implicitly closed |

## Verification commands

| Exact command | Exit | Last line / count |
| --- | ---: | --- |
| `cd fsm/generic-exec-kernel && lake build` | 0 | `Build completed successfully (41 jobs).`; zero warnings |
| `.lake/build/bin/fleet-generic-exec-kernel --replay vectors.json` | 0 | `{"failures":[],"passed":115,"total":115}` |
| `.lake/build/bin/fleet-generic-exec-kernel --replay governance-vectors.json` | 0 | `{"failures":[],"passed":26,"total":26}` |
| `.lake/build/bin/fleet-generic-exec-kernel --replay governance-completion-vectors-v3.json` | 0 | `{"failures":[],"passed":18,"total":18}` |
| `cd governance && go test ./... -run '^$'` | 0 | all five packages `ok ... [no tests to run]` |
| `FLEET_GENERIC_EXEC_KERNEL=... go test ./internal/journal -run '^TestCompletionV3' -count=1` | 1 (expected) | 18 tests failed, each at `step-2 journal omission` after the real kernel matched |
| `FLEET_GENERIC_EXEC_KERNEL=... go test ./internal/service -run '^TestCompletionV3' -count=1` | 1 (expected) | 18 tests failed, each at `step-2 service omission` after the real kernel matched |

## Remaining red boundary

| Exact test set | Reason | Candidate bytes proving the real boundary |
| --- | --- | --- |
| `^TestCompletionV3Journal` (18 tests) | Step-2 journal persistence is deliberately not implemented. | `completion_v3_support_test.go` starts the compiled binary, writes JSON-RPC, compares `result`, then emits the named journal-omission failure. |
| `^TestCompletionV3Service` (18 tests) | Step-2 service orchestration is deliberately not implemented. | `completion_v3_support_test.go` performs the same real-kernel call before the named service-omission failure. |

No other red result is in the new completion tests. The pre-existing fixed Go tests compile through the omitted step-2 surface and retain their external database/process requirements.
