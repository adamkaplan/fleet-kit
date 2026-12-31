# Governance service, slice 1a — step 1 review boundary

## Status and scope

This is the corrected step-1 stop point. It defines the Lean governance model, parser contract,
proof witnesses, JSON vectors, and red Go/PostgreSQL crash tests. It does not implement the Go
service, journal, outbox, recipient, or deployment, and it does not change `workspec.v1`.

The implementation starts only after an explicit `READ` of this correction round.

## Version and extraction check

The repository remains on its existing `leanprover/lean4:v4.36.0` pins. The unnecessary move of
all live kernels and the cloud image to Lean 4.37.0 is reverted in this branch. The governance
model compiles under 4.36.0 together with the existing generic kernel.

The pinned `PlanState` and `Backlog` sources were reviewed as examples for graph checking and
readiness. The governance model extracts only the acyclic dependency/readiness shape; it does
not import a steward, scheduler, JSON decoder, queue capacity, pricing rule, or holder authority.
There is one rule kernel: `fleet-generic-exec-kernel`.

## Stable identities and laws

The work item key remains `(goal, commission, revision)`. Each item also has an operation id and
spec digest. Each graph has a revision and digest. Permission, resolved base/tree, holder, and
plan are separate bindings; no combined digest substitutes for one of them.

### 1. Actual landing and resolved base ancestry

A predecessor's landed commit is not predicted before work starts. A landing edge therefore:

1. Requires verified `done` landing evidence for the predecessor's exact item key, repository,
   operation id, and spec digest.
2. Requires a verified ancestry fact from that actual landed commit to the dependent's resolved
   base tip, at the same repository, destination, and base ref.
3. Stores that exact resolved base with the logical order.

Only `done` with `landed_commit` proof can satisfy a landing edge. A worker `done`, queued
answer, stale task evidence, different destination, or an uncontained landed commit does not
unlock the dependent.

### 2. Cycles, readiness, and selection

The graph refuses empty or duplicate item identities, invalid repository/ref/digest fields,
unknown endpoints, self edges, incorrect edge bindings, and a non-empty unresolved cycle set as
detected by fuel-bounded topological peeling.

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
and explicitly permitted choice set. Two current claims do not both win. An attested newer active
holder generation may atomically take an existing claim over only with the same operation id and
an unchanged plan item. The old generation is fenced by `checkHolder` and cannot dispatch.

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

- `send_same_key` for a fresh logical order or a saved, not-yet-submitted exact key while still permitted
- `lookup_by_key` for an uncertain saved exact key, including after permission expiry
- `none` for an already admitted idempotent replay or a forbidden new effect

An expired permission cannot create a new effect, but exact-key reconciliation remains available.
This prevents a saved-before-send order from becoming permanently indeterminate.

### 6. Results, ACK, and open duties

A result is bound to receipt id, operation, item, work id, result id, result digest, saved order,
and receipt binding. A same receipt/operation key with different result content conflicts.

Every valid, bound `done`, `failed`, `cancelled`, or `indeterminate` result is saved with its true
typed state. `proofSatisfied` gates only successful `done`; it is not the predicate for whether a
failed or uncertain result may be saved. A first call saves and never ACKs. A later persisted call
may ACK through the existing generation-fenced contiguous ACK rule. Only a saved verified `done`
with landing proof can unlock a dependent.

Open duties close by `dutyId`. Closing `dispatch_order` does not close `save_result` or `ack_receipt`
for the same operation.

The laws prove one logical journal/order/result identity. They do not promise unconditional
exactly-once external delivery; an uncertain recipient remains reconcile-by-stable-key.

## JSON parser fail-closed rules

The governance JSON-RPC methods require explicit policy arrays and option fields:

- `edges` must be present, with `[]` meaning no edges
- `existing_claims` must be present
- `existing_claim` and `existing_order` must be present as an object or explicit `null`
- `duties` and `closed_duty_ids` must be present
- `evidences`, `resolved_bases`, permitted/claimed/terminal id arrays, result/order bindings,
  and receipt bindings must be present

Omission is an invalid-params error; absence is never converted into permission. Unknown decision
or result-state words are parsed into typed unknown constructors and refused by policy.

Replay vectors support either `expected` or an exact `expected_error`, so a parser refusal is a
checked vector rather than a silent success.

## One red counterexample and vector per review finding

| Finding | Lean counterexample | Vector |
| --- | --- | --- |
| Actual landing ancestry | `counterexample_issue_01_actual_landing_ancestry_is_required` | `finding_01_actual_landing_must_be_in_resolved_base` |
| Exact evidence task binding | `counterexample_issue_02_evidence_is_bound_to_exact_task` | `finding_02_old_task_evidence_does_not_unlock_B` |
| Holder takeover | `counterexample_issue_03_new_generation_takes_over_same_operation` | `finding_03_new_holder_takes_claim_over_same_operation` |
| Save failed/uncertain result | `counterexample_issue_04_failed_result_is_saved_without_proof_success` | `finding_04_bound_failed_result_saves_before_ack` |
| Duty close key | `counterexample_issue_05_open_duty_survives_same_operation_close` | `finding_05_duty_close_uses_duty_id` |
| Permission/task/clock binding | `counterexample_issue_06_mandate_must_bind_task_and_clock` | `finding_06_permission_must_bind_exact_task` |
| Replay/result identity | `counterexample_issue_07_replay_binds_operation_and_content` and result receipt witness | `finding_07_replay_operation_content_conflicts`, `finding_07_saved_result_content_conflicts` |
| Expiry reconciliation | `counterexample_issue_08_expired_uncertain_order_returns_lookup` | `finding_08_expired_uncertain_order_looks_up_same_key` |
| Missing fields | Go kernel caller requires the parser refusal vector | `finding_09_missing_existing_order_refused` |
| Typed decision and permitted claim | `counterexample_issue_10_*` witnesses | `finding_10_unknown_decision_class_refused`, `finding_10_claim_must_be_permitted` |

## Inputs, outside calls, and adversarial checks

| Input or outside call | Enforced law | Red test | Run-by-hand mutant |
| --- | --- | --- | --- |
| Item key and evidence identity | exact key/repo/op/spec binding | graph and Go vector tests | keep item id but change one revision field |
| Resolved base and ancestry | actual landed commit in exact base tip | readiness vectors | remove one ancestry fact |
| Holder and claim | newer attested generation takeover, old fenced | claim/journal race tests | decrement holder generation |
| Event id and sequence | string id plus monotonic sequence | journal transaction test | retry same text id with stale sequence |
| Permission/authority/role | exact task, expiry, clock, and existing mandate rules | zero-order table and vectors | make assessor equal approver |
| Saved order | exact stable-key content or explicit conflict/lookup | journal replay and process kill test | reuse key with a new operation id |
| Result/receipt/ACK | save every bound result then ACK the exact ids | result vectors and process restart | change result digest after save |
| Duty cursor | close by duty id | duty vector | close one sibling duty for an operation |
| Kernel process | missing kernel is a construction failure | Go caller test | rename binary before start |
| PostgreSQL | one transaction and unique claim/outbox keys | race, revision, and atomic projection tests | abort after event insert before commit |
| Local recipient | key-aware stand-in counts retries | real process kill/restart test | kill after save and before reply |

## Checks and red boundary

The exact head must pass these in ACR:

- Lean 4.36.0 `lake build` with warnings-as-errors
- existing generic-kernel replay
- governance vector replay, including exact parser-error vectors
- theorem axiom audit
- source placeholder and custom-axiom scan
- Go formatting
- intentionally red `go test ./...` on missing client, store, loop, and outbox implementations

The process-level red tests require a disposable PostgreSQL and:

- `GOVERNANCE_TEST_SERVICE_BINARY`
- `GOVERNANCE_TEST_KERNEL`
- `GOVERNANCE_TEST_DATABASE_URL`

They start a real service process, a real compiled kernel, a key-aware local Unix-socket recipient,
and the same PostgreSQL across a hard process kill. One test kills after order save and before a
reply. Another kills at a marker after a result save and before ACK. Restart must reconcile by key,
produce no duplicate logical admission, and leave exactly one saved result for A, B, and C.

The tests contain no production recipient, HTTP server, paid call, or deployment.

## Step 2 implementation order

1. Implement the bounded compiled-kernel JSON-RPC client and fail closed at startup when absent.
2. Implement PostgreSQL schema/store with one transaction over stable text event id, expected
   revision, journal facts, and next duty; add unique claim/outbox/result/receipt keys.
3. Add claim takeover as an atomic compare-and-update with the same operation id and newer holder
   generation.
4. Implement the service loop as thin IO: every readiness, claim, dispatch, result, and ACK
   decision calls the six `gov.*` methods. Do not copy these decisions into Go.
5. Store the resolved base, ancestry facts, and permission/tree/holder bindings separately.
6. Implement stable-key outbox and receipts: save the result before ACK, then confirm the cursor.
7. Add only the local process command required by the red process tests; no HTTP, login, Venue
   adapter, live agent, production access, or deployment.
8. Preserve `workspec.v1` byte-for-byte.
9. Run the real process, real compiled Lean, and disposable PostgreSQL evidence in ACR before
   offering step 2.

Stop and report at a semantic review decision rather than widening into worker-count, price,
production, HTTP, or a second rule kernel.
