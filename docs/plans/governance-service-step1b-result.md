# Governance assignment completion step 1b v5 — result

Base: `c34b17c3f7de80a5ebb0e2fc3018ccec87dbbdd1` (exact admitted head).

This step changes Lean governance policy, replay inputs, and documentation only. It does not change `workspec.v1` or result schemas, add a second graph/work list, place policy in Go, or add `sorry`, `admit`, custom axioms, `unsafe`, `implemented_by`, or `csimp`.

## Changed rules

| Rule | Old | New | Reason |
| --- | --- | --- | --- |
| Assignment identity | Plan digest reused as assignment | `PlanGraph.assignment` is stable and independent of `planDigest` | Plan changes do not reset attempts |
| Operation identity | Fixed item `operationId` | Full typed `OperationKey`; wire id is `operationId` computed in Lean | Claim, order, result, ACK and lookup use one identity |
| Parser identity and facts | Missing fields received permissive defaults | Required operation, actor, fact, wait and proof fields; `null` is explicit | Missing evidence cannot become success |
| Item completion | One optional result and bare destination booleans | All operation results retained; checked commit/destination record must match a successful writer | Stale or superseded facts cannot close code delivery |
| Dependency readiness | Separate landing-evidence list | The predecessor fact must remain satisfied for the landed commit contained in the one base | Reopened/disappeared landings close dependents again |
| Authority records | Boolean acceptance/cancellation | Principal/criteria/revision binding through the saved mandate principal | Workers and Caretakers cannot impersonate the principal |
| Active writer | Assumption of no active writer in the main law | A production start leaves state unchanged when a writer is active; next running number is checked after end | Every active state is covered |
| Retry cap | Key included running number | Cap keyed by assignment/item/revision/role; typed failure identity ignores job/text/day | One platform retry per logical attempt stream |
| Production route | Completion probe carried settlement, retry and writer policy | `gov.step_settle`, `gov.step_retry` and typed step routes execute production methods | Probe-only policy is removed |
| Toolchain | 4.36.0 narrative | Lean 4.37.0 pin and zero-warning build | Matches the admitted branch and executed environment |

## Frozen v5 resolution table

| Point | File | Rule, theorem, or replay result |
| ---: | --- | --- |
| 1 | `GovernanceGraph.lean` | `PlanGraph.assignment`; no plan-digest fallback |
| 2 | `GovernanceGraph.lean`, `GovernanceStep.lean` | `OperationKey`, `operationId`; fixed `GovItem.operationId` removed |
| 3 | `GovernanceStep.lean` | Claim and dispatch admit all roles; `OperationRole.writes` limits writer exclusivity |
| 4 | `GovernanceStep.lean`, `GovernanceCompletion.lean` | Ended claim permits the next running number; same active key supports takeover |
| 5 | `Main.lean`, governance completion replays | Identity/actor/fact/wait/proof fields required; 26 old examples made explicit |
| 6 | `GovernanceCompletion.lean`, `GovernanceStep.lean` | Ready, claim and dispatch require `exactRecordsForPlan` |
| 7 | `GovernanceCompletion.lean` | Checked commit/destination binds the successful result |
| 8 | `GovernanceCompletion.lean` | `commonBaseMatchesFacts` derives edge satisfaction from predecessor disposition |
| 9 | `GovernanceCompletion.lean` | Revision/criteria/principal-bound cancellation and acceptance records |
| 10 | `GovernanceCompletion.lean` | `operationResults` retains all operations; active writer prevents terminal disposition |
| 11 | `GovernanceCompletion.lean` | `StoredAcceptance` binds assignment, plan, graph revision and item digests |
| 12 | `GovernanceCompletion.lean` | Retry identity excludes `runningNumber` |
| 13 | `GovernanceCompletion.lean`, `Main.lean` | Typed failure records include cause, check/rule and target; extraneous job/text/day are not parsed |
| 14 | `Main.lean`, `GovernanceStep.lean` | Typed `gov.step_*` production methods; no `gov.completion_probe` |
| 15 | `GovernanceCompletion.lean`, `GovernanceStep.lean` | Claim saves base; dispatch compares only that saved base |
| 16 | `GovernanceCompletion.lean` | `caretakerEndStep` removed; settle remains based only on facts |
| 17 | `GovernanceGraph.lean` | Unused `allPredecessorsSatisfied` removed |
| 18 | `GovernanceCompletion.lean` | `active_writer_blocks_new_writer` proves the active case changes nothing |
| 19 | `GovernanceCompletion.lean` | `order_base_accepted_equals_saved_claim_base` |
| 20 | `GovernanceCompletion.lean` | `retry_identity_ignores_running_number`, `reopened_predecessor_does_not_satisfy_edge`, `stored_acceptance_different_assignment_does_not_match`, `no_saved_principal_record_refuses_principal_acceptance_and_cancellation` |
| 21 | `GovernanceCompletion.lean` | No prohibited proof escape; the detector completeness limit remains named in graph documentation |
| 22 | Completion and governance replay files | Discriminating one-field failures and accepted twins; 115/115, 26/26, 18/18 |
| 23 | `governance/internal/{journal,service,kernel}` | Six unconditional-red/shell files removed; no step-2 shell or client remains |
| 24 | `governance-service-step1.md`, this file | Lean 4.37.0 and result/changed-rule tables corrected |

## Verification commands

- `cd fsm/generic-exec-kernel && lake build` — exit 0, `Build completed successfully (41 jobs).`, zero warnings.
- `.lake/build/bin/fleet-generic-exec-kernel --replay vectors.json` — exit 0, `{"failures":[],"passed":115,"total":115}`.
- `.lake/build/bin/fleet-generic-exec-kernel --replay governance-vectors.json` — exit 0, `{"failures":[],"passed":26,"total":26}`.
- `.lake/build/bin/fleet-generic-exec-kernel --replay governance-completion-vectors-v3.json` — exit 0, `{"failures":[],"passed":18,"total":18}`.

## Removed step-2 surface

Removed 36 unconditional-red Go tests and the support omission shells from:

- `governance/internal/journal/completion_v3_test.go`
- `governance/internal/journal/completion_v3_support_test.go`
- `governance/internal/journal/step2_omitted.go`
- `governance/internal/journal/store_test.go`
- `governance/internal/service/completion_v3_test.go`
- `governance/internal/service/completion_v3_support_test.go`
- `governance/internal/service/loop_test.go`
- `governance/internal/delivery/outbox_test.go`
- `governance/internal/kernel/client.go`
- `governance/internal/kernel/client_test.go`
- `governance/cmd/fleetkit-governance/main_test.go`

No production journal or service implementation is delivered in this step.
