# Governance service, step 1b v6 — closing boundary

## Status and scope

This is the exact step-1b stop point. It contains the Lean governance policy, parser contract,
proof witnesses, the 16-row production-route acceptance with twins, and documents only. It does
not implement the Go service, journal, outbox, recipient, or deployment, and it does not change
`workspec.v1` or a result schema.

Five approved step-2 test contracts are restored byte-for-byte and intentionally wait for the step-2
Go implementation: `store_test.go`, `client_test.go`, `loop_test.go`, `outbox_test.go`, and
`main_test.go`. They do not compile until step 2. The five files are contracts, not production code.

## Version and extraction check

The repository uses the Lean 4.37.0 toolchain consistently for the governance model and the
existing generic kernel. Run `lake build` with this pin; no 4.36.0 coexistence or branch-local
reversion is part of the plan.

The pinned `PlanState` and `Backlog` sources were reviewed as examples for graph checking and
readiness. The governance model extracts only the acyclic dependency/readiness shape; it does
not import a steward, scheduler, JSON decoder, queue capacity, pricing rule, or holder authority.
There is one rule kernel: `fleet-generic-exec-kernel`.

## Stable identities and laws

The work item key remains `(goal, commission, revision)`. Each item has a stable item key and
spec digest. Operations have a dynamic full `OperationKey` `(assignment, item, item revision,
role, running number)`; there is no fixed `GovItem.operationId` field and no graph-level duplicate
operation-id rule. Each graph has a revision and digest. Permission, resolved base/tree, holder,
and plan are separate bindings; no combined digest substitutes for one of them.

### 1. Actual landing and resolved base ancestry

A predecessor's landed commit is not predicted before work starts. A landing edge therefore:

1. Requires verified `done` landing evidence for the predecessor's exact item key, repository,
   operation id, and spec digest.
2. Requires a verified ancestry fact from that actual landed commit to the dependent's exact
   resolved base tip, at the same repository, destination, and base ref.
3. Stores that exact resolved base with the logical order and checks every predecessor edge
   against that one base. Another attested base elsewhere in the list cannot satisfy the order.

Only a currently satisfied predecessor fact can close a landing edge. For landed code the same
successful operation must agree with the graph assignment, the predecessor's checked commit and
destination, the edge destination, and one verified ancestry record. A later successful but
unchecked commit cannot substitute for that operation's checked commit. A judged or
principal-accepted predecessor needs no landing commit once its non-landing proof is satisfied;
an unsatisfied proof cannot unlock the dependent. The former evidence-list readiness proof route
is deleted. The principal in completion facts comes from the saved mandate passed by the service
with that mandate's digest.

### 2. Cycles, readiness, and selection

The graph refuses empty or duplicate item identities, invalid repository/ref/digest fields,
unknown endpoints, self edges, incorrect edge bindings, and a non-empty unresolved cycle set as
detected by fuel-bounded topological peeling. Dynamic operation text IDs length-prefix every full
`OperationKey` field so separators inside field values cannot collide.

A and C start ready in the synthetic initiative; B waits for A. C remains selectable while A is
claimed. Once A's verified landed commit is contained in B's resolved base, B can become ready.
Selection is deterministic by `(priority, id)`, with no worker-count or price input.

`validateGraph_no_cycle_detected` proves every accepted graph passes the computed cycle gate, and
the cycle counterexample is checked. The step explicitly does **not** claim a separate structural
completeness proof for the topological detector; the soundness boundary is the computed gate plus
the concrete acyclic/cyclic witnesses.

### 3. Claim, holder takeover, and ordered events

The kernel uses string `event_id` values for stable identity and separate natural-number
`event_seq` / `last_event_seq` values for ordering. Go tests and the journal contract use string
event ids.

A claim is bound to the exact item, operation, plan digest, graph revision, holder generation,
explicitly permitted choice set, and chosen resolved base. The answer returns that base and the
saved claim carries it. Roles of one item run serially: one active operation is allowed for any role.
An attested newer active holder generation may take over that same operation only; the old
generation is fenced. The next running number is the maximum across all saved operation facts for
the assignment, item, revision and role plus one, not the last claim. Claim also applies the retry
failure identity, which is exactly assignment, item, item revision, role, cause, check-or-rule
and target; running number and `evidence_digest` are evidence, not identity. The claim production
parser requires closed `failures` and `scheduled_retry_keys` arrays and an explicit `next_failure`.
Every supplied failure must belong to the claimed logical stream and have an earlier running
number. When facts contain a failed `n-1` operation, `next_failure` is mandatory and must exactly
identify that `n-1` failure; explicit `null` refuses with a distinct typed code. Progress compares
its identity with failures strictly earlier than `n-1`, while the scheduled platform-retry cap is
stream-wide across running numbers. Omission remains a parser error, distinct from explicit `null`.

### 4. Permission, approval, and dispatch

A fresh send requires:

- current attested holder and active matching claim
- permitted item choice
- known authority
- exact item operation and spec digest
- exact resolved base
- satisfied predecessor landing ancestry
- exact graph revision and plan digest
- mandate binding to the item's goal, repository, source ref, landing destination, and plan revisions
- `permissionExpiresEpochS == approvalExpiresEpochS`
- one `nowEpochS` shared by the fixed permission and commissioning input
- the existing mandate, commissioning, and ACK decisions

A self-check, withdrawal, expiry, unknown authority, changed plan, stale holder, missing claim,
unknown decision, reserved decision, or task/permission mismatch emits zero new logical orders.

`ChoiceDecisionClass` is typed. JSON maps only `approved` to the accepted constructor; `reserved`
and every unknown word map to non-approved constructors and are refused. The claim also checks
its explicit permitted-id set instead of relying only on `chooseNextItem`.

### 5. Saved order replay and uncertainty

A saved order binds operation, idempotency key, item key, plan digest/revision, spec digest,
resolved base, and submission state. Same key plus different content is a conflict.

The decision returns an explicit next step:

- `send_same_key` for a fresh logical order, or an exact saved key whose last lookup is
  `confirmed_absent` and all checks for a new send still pass
- `lookup_by_key` for `not_asked`/`unknown` lookup state, or whenever an exact saved key exists
  but a new send is refused (including `notSubmitted` after permission expiry)
- `none` for an already admitted idempotent replay, a conflict, or a fresh operation forbidden
  before any order was saved
- `surface_rejected_order` for a durably rejected order, which creates one visible duty

An expired permission cannot create a new effect, but exact-key reconciliation remains available.
A timeout or unreadable lookup is `unknown`, never `confirmed_absent`. `confirmed_absent` while a
new send is refused must create one visible recovery duty; it may not silently ask forever for an
order nobody has permission to send. The existing admission state rule is unchanged. The local
journal writes `transport_queued` **before** any recipient send, so the test expects send, crash,
then lookup (not a second send).

Dispatch refuses an ended claim and compares the order base with the exact base saved on the
claim, including its operation key. Saved-order recovery compares identity and plan metadata with
the graph revision stored on that order; graph-advance lifecycle remains outside this step.

### 6. Results, ACK, and open duties

A result is bound to receipt id, operation, item, work id, result id, result digest, saved order,
and receipt binding. A same receipt/operation key with different result content conflicts.

Every result with bound identity, digest, and a known state word is saved with both independent
facts: the terminal state reported by the receipt and `proofSatisfied` from the local completion
check. Those facts may disagree. The receipt saying `done` while the local check yields `failed`
is still saved as `done` plus `proofSatisfied = false`; a reported `failed` with a successful own
check is still saved as `failed` plus `proofSatisfied = true`. A result is not a choice decision,
so the result input has no `decisionClass`. Only broken identity/digest or an unknown state word is
content-refused.

The saved proof fact is immutable recovery data, not result identity. On a matching identity,
recovery ACKs and returns the **stored** proof fact. A newly unavailable external check may not
change that stored fact or block the return line. A later better check is separate landing evidence
and may unlock a dependent, but never rewrites the saved result.

A first call saves and never ACKs. A later persisted call may ACK any saved, bound result through
the existing generation-fenced contiguous ACK rule. Only saved landing evidence whose reported
state is `done` **and** whose independent proof fact is true can unlock a dependent.

Open duties close by `dutyId`. Closing `dispatch_order` does not close `save_result` or `ack_receipt`
for the same operation.

The laws prove one logical journal/order/result identity. They do not promise unconditional
exactly-once external delivery; an uncertain recipient remains reconcile-by-stable-key.

## JSON parser fail-closed rules

The governance JSON-RPC methods require explicit policy arrays and option fields:

- `edges` must be present, with `[]` meaning no edges
- `existing_claims` must be present
- `existing_claim` and `existing_order` must be present as an object or explicit `null`
- `last_lookup` must be explicit as `not_asked`, `unknown`, or `confirmed_absent`
- `duties` and `closed_duty_ids` must be present
- `evidences`, `resolved_bases`, permitted/claimed/terminal id arrays, result/order bindings,
  proof facts, and receipt bindings must be present

Omission is an invalid-params error; absence is never converted into permission. Unknown decision
or result-state words are parsed into typed unknown constructors and refused by policy.

Replay vectors support either `expected` or an exact `expected_error`, so a parser refusal is a
checked vector rather than a silent success.

## One red counterexample and vector per review finding

| Finding | Lean counterexample | Vector |
| --- | --- | --- |
| Actual landing ancestry | `counterexample_issue_01_actual_landing_ancestry_is_required` | `finding_01_actual_landing_must_be_in_resolved_base` |
| A: exact ordered base | `counterexample_A_order_base_must_contain_predecessor` | `finding_A_exact_order_base_must_contain_A` |
| Exact evidence task binding | `counterexample_issue_02_evidence_is_bound_to_exact_task` | `finding_02_old_task_evidence_does_not_unlock_B` |
| Holder takeover | `counterexample_issue_03_new_generation_takes_over_same_operation` | `finding_03_new_holder_takes_claim_over_same_operation` |
| B: reported result and own proof | `counterexample_B_reported_result_and_own_proof_are_both_saved` | `finding_B_reported_done_and_failed_own_check_are_saved` |
| Duty close key | `counterexample_issue_05_open_duty_survives_same_operation_close` | `finding_05_duty_close_uses_duty_id` |
| Permission/task/clock binding | `counterexample_issue_06_mandate_must_bind_task_and_clock` | `finding_06_permission_must_bind_exact_task` |
| Replay/result identity | replay and receipt/proof-content witnesses | `finding_07_replay_operation_content_conflicts`, `finding_07_saved_result_content_conflicts` |
| C: expired `notSubmitted` key | `counterexample_C_expired_not_submitted_order_returns_lookup` | `finding_C_not_submitted_exact_order_looks_up_after_expiry` |
| D: lookup-confirmed absence retry | `counterexample_D_confirmed_absent_retries_same_key_only_when_allowed` | `finding_D_confirmed_absent_resends_same_key` |
| E: immutable stored proof fact | `recovery_acks_with_stored_proof_fact_when_new_check_is_unavailable` | `finding_E_recovery_uses_stored_proof_fact` |
| Missing fields | Go kernel caller requires the parser refusal vector | `finding_09_missing_existing_order_refused` |
| Typed decision and permitted claim | `counterexample_issue_10_*` witnesses | `finding_10_unknown_decision_class_refused`, `finding_10_claim_must_be_permitted` |
| Dynamic operation keys do not create a graph duplicate rule | `accepted_graph_passes_cycle_gate` | `dynamic_operation_keys_validate_without_fixed_id` |
| Rejected order ownership | `rejected_order_requires_visible_duty` | `rejected_order_surfaces_visible_duty` |

## Inputs, outside calls, and adversarial checks

| Input or outside call | Enforced law | Red test | Run-by-hand mutant |
| --- | --- | --- | --- |
| Item key and evidence identity | exact key/repo/op/spec binding | graph and Go vector tests | keep item id but change one revision field |
| Resolved base and ancestry | actual landed commit in exact base tip | readiness vectors | remove one ancestry fact |
| Holder and claim | newer attested generation takeover, old fenced | claim/journal race tests | decrement holder generation |
| Event id and sequence | string id plus monotonic sequence | journal transaction test | retry same text id with stale sequence |
| Permission/authority/role | exact task, expiry, clock, and existing mandate rules | zero-order table and vectors | make assessor equal approver |
| Saved order | exact stable-key content or explicit conflict/lookup | journal replay and process kill test | reuse key with a new operation id |
| Result/receipt/ACK | save every bound result, recover with its stored proof fact, then ACK exact ids | result vectors and process restart | make the fresh proof check worse without changing result identity |
| Duty cursor | close by duty id | duty vector | close one sibling duty for an operation |
| Kernel process | missing kernel is a construction failure | Go caller test | rename binary before start |
| PostgreSQL | one transaction and unique claim/outbox keys | race, revision, and atomic projection tests | abort after event insert before commit |
| Local recipient | key-aware stand-in counts retries | real process kill/restart test | kill after save and before reply |

## Checks and red boundary

The exact head must pass these in ACR:

- Lean 4.37.0 `lake build` with zero warnings
- existing generic-kernel replay
- governance vector replay, including exact parser-error vectors
- theorem axiom audit
- source placeholder and custom-axiom scan
- Go formatting
- the five restored step-2 Go contracts remaining intentionally uncompilable until implementation

The process-level red tests require a disposable PostgreSQL and:

- `GOVERNANCE_TEST_SERVICE_BINARY` — a separate test-only process, not the delivered command
- `GOVERNANCE_TEST_KERNEL`
- `GOVERNANCE_TEST_DATABASE_URL`
- `GOVERNANCE_TEST_NAMESPACE` (set from the isolated test name)
- `GOVERNANCE_PRODUCTION_BINARY` — the delivered command used to prove test hooks are absent

They start the separate test process, a real compiled kernel, a key-aware local Unix-socket
recipient, and the same PostgreSQL across a hard process kill. The recipient distinguishes
`send` from `lookup`, records stable keys, returns the stored work id, and asserts one admission
for the key. One test kills after order save and before a reply; restart must issue a lookup, not a
second send. Another kills after a result save and before ACK; restart must prove the save count
stayed one and the ACK journal cursor followed that save. Both restarts leave exactly one logical
order and saved result for A, B, and C.

The readiness and zero-order service tests use the real kernel and disposable PostgreSQL, not an
in-memory `NewLoop()`. The zero-order table includes a valid control that emits one order and
checks a specific missing-kernel error. Production source and runtime are checked for test-only
scenario commands, crash points, and markers. The tests contain no production recipient, HTTP
server, paid call, or deployment.

## Step 2 implementation order

1. Implement the bounded compiled-kernel JSON-RPC client and fail closed at startup with a
   specific missing-kernel error.
2. Implement PostgreSQL schema/store with one transaction over stable text `event_id`, expected
   aggregate revision, journal facts, and next duty; add unique claim/outbox/result/receipt keys.
   On a repeated `event_id`, return the stored decision **before** asking the kernel; the kernel's
   sequence-stale refusal is not the recovery path.
3. Add claim takeover as an atomic compare-and-update with the same operation id and newer holder
   generation. A rejected saved order creates exactly one visible duty; a claimed item must never
   become ownerless after rejection.
4. Implement the service loop as thin IO: every readiness, claim, dispatch, result, and ACK
   decision calls the six `gov.*` methods. Do not copy these decisions into Go. Feed the exact
   base used by the order into predecessor checking, not a list of alternate bases.
5. Store the resolved base, ancestry facts, and permission/tree/holder bindings separately. Reuse
   the graph revision stored with an existing order for reconciliation. How existing claims are
   migrated or invalidated when a graph advances is **open for slice 1b** and must not be guessed.
6. Implement stable-key outbox and receipts. Distinguish send from lookup at the recipient. Save
   the reported result state plus the independent proof fact before ACK, then confirm the cursor.
   After a crash, lookup an uncertain saved key unless the explicit last lookup is
   `confirmed_absent` and every new-send check passes. If `confirmed_absent` is paired with a
   refused new send, open one visible recovery duty. Persist `transport_queued` before the
   recipient send, never after it.
7. Implement result save idempotently: the repeated crash call returns the stored result and its
   stored proof fact, never rewrites either, and does not save again. A different proof fact on
   the same identity reconciles to the stored row. Journal evidence proves ACK follows the first
   save.
8. Put crash points, markers, synthetic scenarios, and the long-lived test recipient in a separate
   test-only helper/build target. The delivered production command must contain no
   `run-test-scenario`, crash-point, or marker hooks; the red command-level test proves that.
9. Run readiness and zero-order controls through the real compiled kernel and PostgreSQL. The
   valid control emits exactly one order; every listed invalid control emits zero.
10. Preserve `workspec.v1` byte-for-byte.
11. Run the real helper process, real compiled Lean, key-aware stand-in recipient, and disposable
    PostgreSQL evidence in ACR: race, hard kill/restart, no duplicate admission, one result each
    for A/B/C, and ACK-after-save.
12. Use the FleetKit bundle client for the step-2 build as soon as that bundle is installed. No
    test-only route or crash hook may enter the delivered binary.

Stop and report at a semantic review decision rather than widening into worker-count, price,
production, HTTP, or a second rule kernel.
