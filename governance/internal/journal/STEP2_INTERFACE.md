# JOB 1 journal interface

The service/delivery layer must call these journal methods only after the compiled `gov.step_event` or `gov.step_claim` response has made the policy decision.

## Ordered events

```go
ApplyEventTransition(ctx, EventTransition) (EventTransitionResult, error)
ReadEventStream(ctx, initiativeID, source string) (lastApplied int64, waiting []Event, err error)
```

`Event` carries `EventID`, exact `InitiativeID`, exact `Source`, `Sequence`, `ContentDigest`, and the kernel's opaque `Answer`. `EventTransition` carries that event, `ExpectedLastApplied`, kernel `LastApplied` and `NextSequence`, `Decision`, the kernel-returned `AppliedEvents` and `WaitingEvents`, and an optional exact `NextDuty`. Preserve `ErrEventConflict` and `ErrRevisionConflict`; a replay returns the durable answer and current cursor. Never synthesize an answer or permission/holder fact while `next_sequence` is unavailable.

The stream key is the exact initiative plus source, not a global initiative cursor. A waiting event is neither applied nor ACKed. Feed returned waiting events back through `gov.step_event` only when their predecessor decision is available; do not independently sort policy events in the Go layer.

## Operation and failure

```go
SaveOperationFailure(ctx, OperationFailure) (OperationFailureResult, error)
CountOperationFailureRecords(ctx, streamKey string) (int, error)
```

`OperationFailure` carries the transition `EventID`, logical `StreamKey`, `ExpectedRevision`, exact operation assignment/item/revision/role/running number, and the typed failure cause, rule/check, target, and evidence digest. The method commits the operation and its failure as one two-row transaction and rejects stale revision with `ErrRevisionConflict` or changed replay identity with `ErrOperationFailureConflict`.

`gov.step_claim` refusals with `error_code == "missing_failure_fact"` additionally return `missing_failure_running_number`; callers must surface that exact running number and must not write a partial operation record.
