# Governance service, slice 1a — step 1 review boundary

## Status

This document is the stop point for step 1. It defines the Lean rules, proof obligations,
wire vectors, and red Go/PostgreSQL crash tests. It does **not** start the Go service,
journal implementation, external delivery, or deployment. The next implementation starts
only after an explicit review `READ`.

## Version check

The existing `fsm/generic-exec-kernel/lean-toolchain` and FleetKit pin were Lean 4.36.0.
The reviewed source versions of `PlanState` and `Backlog` at the requested upstream pin use
Lean 4.36.0, while the newer upstream commit uses Lean 4.37.0. The repository already had a
read-only preparation branch that moved all four FleetKit pins and required tactic edits to
Lean 4.37.0. This slice applies that narrowly in its own commit, then proves the complete old
kernel still builds with warnings-as-errors in ACR. The resulting pin is:

- `leanprover/lean4:v4.37.0`
- generic execution kernel: 115/115 existing vectors passed
- receiver kernel: 17/17 existing vectors passed
- receiver continuity: compiled with warnings-as-errors
- theorem axiom inspection reported only Lean core axioms (`propext`, `Classical.choice`,
  `Quot.sound`), with no custom axiom

The preparation branch used exact source-pin compatibility rather than adopting its owner or
role model. `PlanState` and `Backlog` were reviewed, but not copied. `GovernanceGraph` is a
small extraction of the DAG/readiness laws, with no steward, JSON decoder, queue policy, or
scheduling/person dependency. There remains one rule kernel: `fleet-generic-exec-kernel`.

## Laws in the Lean kernel

`item = (goal, commission, revision)` is one stable item key. The graph additionally binds a
graph revision and plan digest. Every landing edge names the dependent, predecessor,
required landing destination, required base ref, and required base revision.

### Graph and readiness

1. Refuse an empty plan digest, empty or duplicate item id, incomplete or duplicate item key,
   missing repository/ref/revision/destination, unknown edge endpoint, self-dependency, wrong
   edge binding, and cycles.
2. A dependent is ready only when the graph is valid, the dependent is not terminal or
   claimed, and every explicit landing edge is satisfied.
3. Landing evidence is sufficient only when it names the predecessor, is independently
   verified, is terminal `done`, carries `landed_commit` proof, and exactly matches the edge's
   landing destination, base ref, and required base revision.
4. A worker's mere `done`, a transport-queued answer, wrong destination, wrong revision, or
   missing verification cannot unlock a dependent.
5. In the synthetic graph, A and C are initially ready while B is blocked. C remains runnable
   when A is claimed. Verified landing evidence for A makes B possible.
6. Choice orders ready permitted items by lower numeric priority and then item id. It has no
   worker-count cap and no pricing input.

### Claim, holder, event, and operation

7. A holder must have a non-empty id and generation, an attestation, and an unexpired lease; the
   active holder and generation must match exactly. A stale holder has no effect.
8. A claim is bound to the exact graph revision and plan digest. Event ids are ordered; a stale
   event id is refused. A second claim for the same item is refused.
9. A logical operation and idempotency key remain stable across restarts. An already saved
   operation replays without emitting another order. A changed specification digest conflicts.
10. Reserved answer words are refused rather than treated as valid choice or result values.

### Permission, choice, approval, and dispatch

11. A dispatch requires a current attested holder, exact active claim, known authority, a
    non-expired fixed permission, graph digest/revision match, valid graph, exact item digest,
    and the satisfied predecessor set.
12. Approval is bound to the exact plan. The order step reuses mandate and commissioning
    decisions from `MandateGovernance`, including separation of author, assessor, approver,
    commissioner, and chooser roles. A self-check cannot emit an order.
13. Withdrawal, expiry, unknown authority, changed plan, stale holder, missing claim, reserved
    answer, or missing kernel fail closed with zero orders.
14. The permission, graph/tree, and holder are separately bound values; no one digest combines
    or substitutes for another.

### Result, ACK, and open duties

15. Completion is evaluated through the existing compiled completion rule. `exit 0` alone is
    not proof. A verified `landed_commit` result is saved before ACK is considered.
16. No ACK is allowed before the result is durably saved and verified. ACK uses the existing
    generation-fenced, contiguous delivery rule and may be idempotently replayed.
17. Open dispatch, reconciliation, result-save, and ACK duties survive a crash/restart until
    their operation is durably closed.
18. These rules prove one logical admission/order and one saved result per operation. They do
    **not** promise unconditional exactly-once external delivery; an external transport may be
    uncertain and must be reconciled by stable key.

## Delegation and child-count trace

`GenericExecKernel.lean:315-321` receives `ceiling.remainingChildren`; it does not derive that
value. `fleetkit/exec_client/client.py` maps it from the authenticated grant ceiling's
`delegation.remaining_children` (or, in the local delegated-child precheck fallback,
`max_children`). The request's own total is mapped from `workspec.v1`'s
`authority.delegation.max_children`. These are authenticated platform/grant inputs, not a
worker-count policy created here.

For this governance slice, `GovernanceGraph` and `GovernanceStep` do not count workers,
consume a per-permission child total, infer price, or mint another ceiling. They reuse the
existing mandate/commissioning decision for permission validity, role separation, scope,
concurrency, and execution bounds. The existing `remainingChildren` decision is left unchanged
before review. Step 1 records this boundary explicitly so a later implementation cannot turn
it into a governance scheduling or worker-count cap. Permission to delegate, scope, and
concurrency remain separate from the plan graph's readiness and selection.

## Inputs, outside calls, and adversarial checks

| Input or outside call | Enforced law | Go/PostgreSQL red test | Run-by-hand mutant |
| --- | --- | --- | --- |
| Item key `(goal, commission, revision)` | duplicate and empty key refused | graph/vector service tests | change one key field on replay and expect conflict |
| Graph revision and plan digest | exact match on claim and approval | service changed-plan test | mutate only digest while retaining item ids |
| Landing edge and evidence | every predecessor, exact dest/base/revision | initial A/C/B vectors | remove `verified=true` and B must remain blocked |
| Holder id/generation/attestation/lease | active fenced holder only | stale-holder vector/service test | decrement holder generation |
| Ordered event id and expected revision | stale event/revision refuses | journal revision test | replay with old expected revision |
| Operation, idempotency, and spec digest | one logical order; changed digest conflict | journal replay/race test | reuse key with a new digest |
| Permission/authority/roles | expiry, withdrawal, authority, self-check fail closed | service table test and Lean counterexamples | make assessor equal approver |
| Completion proof | saved verified result before ACK | result vectors/outbox crash test | set `landed_verified=false` and require zero ACK |
| Compiled kernel process | missing/unreadable kernel emits zero orders | Go caller missing-kernel test | rename binary before starting service |
| PostgreSQL transaction | atomic event/facts/next duty and unique keys | journal crash/race tests | abort after insert but before commit |
| Receipt/outbox cursor | stable ids, save-result-before-ACK, reconcile by key | delivery crash-plan tests | crash after save and before reply, then restart |

## Checks for the reviewer

- ACR Lean build uses warning-as-error and Lean 4.37.0.
- `GovernanceGraph.lean`, `GovernanceStep.lean`, and `GovernanceProofs.lean` are registered in
  the generic kernel's Lake targets and imported by `Main.lean`.
- `GovernanceProofs.lean` has no `sorry`, `admit`, placeholder, custom axiom, or suppressed warning.
- Golden replay for `fsm/generic-exec-kernel/governance-vectors.json` covers graph, readiness,
  claim, replay, digest conflict, result/ACK, and open-duty survival.
- The binary exposes `gov.validate_graph`, `gov.ready_and_choose`, `gov.step_claim`,
  `gov.step_dispatch`, `gov.step_result_ack`, and `gov.step_duties` through JSON-RPC.
- `workspec.v1` remains byte-for-byte unchanged; this slice does not alter its schema or codec.
- No Go policy/state fold is permitted. Go only starts the kernel, marshals input/output, and
  performs atomic PostgreSQL I/O.
- ACR runs `go test ./...` and expects the current step-1 red state: undefined client, store,
  service, and outbox contracts, not a policy failure hidden by skipped tests.

## Red tests at the review boundary

The tracked red tests are under `governance/`:

- `internal/kernel/client_test.go`: all checked-in governance vectors through the real Go JSON-RPC
  caller, plus missing-kernel fail-closed startup.
- `internal/journal/store_test.go`: two simultaneous claims, stable operation replay, digest
  conflict, event revision, journal facts and next duty in one transaction.
- `internal/delivery/outbox_test.go`: crash after order save/before reply, save result before ACK,
  and ACK/cursor crash points.
- `internal/service/loop_test.go`: A/C/B readiness, unverified/queued answers, every fail-closed
  authority input, and one saved result per A/B/C after process restart.

The race and durability tests require disposable PostgreSQL. No test asserts a fixed worker
count, fixed vector count, fixed file count, or price. Exactly-once wording is limited to one
logical journal/order/result identity; external delivery remains reconcile-by-key.

## Step 2 handoff for a cloud worker

A cloud worker starts from the reviewed branch head and this document only. Implement, in order:

1. `governance/internal/kernel/client.go` to start the compiled kernel, perform bounded
   newline-delimited JSON-RPC, verify hello/version, and fail closed if unavailable.
2. `governance/internal/journal/schema.sql` and `store.go` for one transaction over event id,
   expected aggregate revision, journal facts, and next duty; unique claim and outbox keys;
   reconcile same key and reject changed digest.
3. `governance/internal/service/loop.go` as a thin request/state projection loop. Every policy
   decision must call one of the six `gov.*` RPC methods; never reimplement readiness, role,
   claim, replay, completion, or ACK rules in Go.
4. `governance/internal/delivery/outbox.go` and `receipts.go` using stable operation, receipt,
   and result ids. Save the verified result before ACK, then confirm the receipt cursor.
5. `governance/cmd/fleetkit-governance/main.go` as one local process only: no HTTP, login,
   Venue adapter, live agent, production access, or deployment.
6. Preserve `workspec.v1` byte-for-byte. Keep permission, graph/tree, and holder bindings
   separate in PostgreSQL.
7. Run all builds/tests in ACR with disposable PostgreSQL. Required evidence: vector parity via
   the Go caller, red-to-green tests, race, crash-before/after save and ACK, restart, and exactly
   one saved result for A, B, and C with no duplicate admission.

Do not widen the scope to a worker-count limit, paid calls, pricing policy, Azure resources,
production, HTTP, or a second rule kernel. Stop and report at the first review decision that
changes semantics.
