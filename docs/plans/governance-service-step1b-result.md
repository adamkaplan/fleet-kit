# Governance assignment completion step 1b v6 — retry-identity repair result

Base: `f372d8abebd87e06c5492fa8cdfdd9cd8b40c916`. The pre-base v6 head remains
`8b863fcedf7eac52a33f2bac115f859186a0a6cf`. This repair changes only the compiled Lean
governance claim/retry policy, its parser and proofs, governance vectors, and the step-1 plan/result
truth. It adds no Go production implementation and changes no frozen contract or base vector.

## Changed rules

- Retry identity is the logical stream `(assignment, item, itemRevision, role)`; running number is
  attempt evidence and does not reset the scheduled-retry cap.
- Failure identity is `(assignment, item, itemRevision, role, cause, checkOrRule, failingTarget)`;
  running number and evidence digest are not identity fields.
- Claim failures must all belong to the requested stream and have running number strictly below the
  new claim. A foreign stream fails with `failure_operation_mismatch`; a future/current running
  number fails with `failure_operation_order_invalid`.
- If facts contain a failed `n-1`, `next_failure` is mandatory. Explicit `null` returns
  `missing_next_failure`, distinct from parser omission. A supplied record must bind to the same
  typed `n-1` failure; its evidence digest is not identity.
- Progress compares the `n-1` typed identity against failures strictly earlier than `n-1`.
  Therefore X at 1 permits 2, X at 1 and 2 blocks 3, X/Y/X blocks 4, and X/Y permits 3.
- A second scheduled platform retry is refused across changed running numbers for the same stream.
- Dynamic operation keys remain transport-safe full `OperationKey` values. There is no fixed
  `GovItem.operationId` graph rule and no duplicate fixed-operation-ID refusal.

## Six RED-first production examples

Each example is a complete `gov.step_claim` vector in
`governance-step1b-v6-vectors.json`.

| # | Named example | production result |
| ---: | --- | --- |
| 1 | `gov_claim_first_repair_X_coder_2_granted` | grant Coder/2 from X at 1 |
| 2 | `gov_claim_repeated_X_coder_3_blocked_no_progress` | `blocked_no_progress` for X then X |
| 3 | `gov_claim_all_history_X_Y_X_coder_4_blocked` | `blocked_no_progress` for all-history X/Y/X |
| 4 | `gov_claim_different_Y_coder_3_granted` | grant after X then different typed Y |
| 5 | `gov_claim_explicit_null_coder_2_missing_next_failure` | explicit-null `missing_next_failure` |
| 6 | `gov_claim_second_platform_retry_later_number_refused` | `retry_refused` across running-number change |

The six examples are RED when appended to unchanged `f372d8ab`; they are GREEN after this repair.

## Proof and implementation surface

Production `decideClaim` executes `nextAttemptDecision`. The checked laws include
`retry_identity_ignores_running_number`, `failure_identity_ignores_attempt_evidence`,
`repeated_failure_identity_at_any_earlier_running_number_blocks`,
`all_history_x_y_x_blocks_latest_only_fold`,
`explicit_null_cannot_omit_required_next_failure`, and
`scheduled_retry_cap_survives_running_number_change`. The old theorem claiming that retry identity
included running number is deleted.

## Verification

- `lake build` — zero warnings, `Build completed successfully (41 jobs)`.
- `vectors.json` — `115/115`.
- `governance-vectors.json` — `26/26`.
- `governance-completion-vectors-v3.json` — `18/18`.
- `governance-step1b-v6-vectors.json` — `43/43`: all 37 existing rows plus the six repair examples.
- No `sorry`, `admit`, custom axiom, `unsafe`, `implemented_by`, or `csimp` added.
- The five restored Go test contracts and base `vectors.json` remain byte-identical to
  `5311b49c77525ecc210885e5b0659fe375e025c9`.
