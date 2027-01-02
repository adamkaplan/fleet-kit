package journal

import (
	"bufio"
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"net/url"
	"os"
	"os/exec"
	"strings"
	"sync"
	"syscall"
	"testing"
	"time"
)

func postgresStore(t *testing.T) *Store {
	t.Helper()
	dsn := os.Getenv("GOVERNANCE_TEST_DATABASE_URL")
	if dsn == "" {
		t.Fatal("GOVERNANCE_TEST_DATABASE_URL is required; use a disposable PostgreSQL in ACR")
	}
	parsed, err := url.Parse(dsn)
	if err != nil || parsed.Scheme == "" {
		t.Fatalf("GOVERNANCE_TEST_DATABASE_URL must be a database URL: %v", err)
	}
	sum := fmt.Sprintf("%x", sha256.Sum256([]byte(fmt.Sprintf("%d:%d:%s", os.Getpid(), time.Now().UnixNano(), t.Name()))))
	namespace := "govtest_" + strings.ToLower(sum[:16])
	admin := &Store{dsn: dsn}
	if _, err := admin.psql(context.Background(), "CREATE SCHEMA "+namespace); err != nil {
		t.Fatalf("create isolated journal schema: %v", err)
	}
	values := parsed.Query()
	values.Set("options", "-csearch_path="+namespace)
	parsed.RawQuery = values.Encode()
	store, err := Open(context.Background(), parsed.String())
	if err != nil {
		t.Fatalf("open store: %v", err)
	}
	t.Cleanup(func() { _ = store.Close() })
	return store
}

func TestOpenRejectsLegacyHolderShapeWithoutMutation(t *testing.T) {
	store := postgresStore(t)
	ctx := context.Background()
	if _, err := store.psql(ctx, `DROP TABLE governance_holder_state;
CREATE TABLE governance_holder_state (
  namespace text NOT NULL, initiative_id text NOT NULL, plan_digest text NOT NULL, graph_revision bigint NOT NULL,
  holder_id text NOT NULL, generation bigint NOT NULL, attested boolean NOT NULL, lease_expires_epoch_s bigint NOT NULL,
  active_holder_id text NOT NULL, active_generation bigint NOT NULL, expected_revision bigint NOT NULL,
  PRIMARY KEY(namespace,initiative_id)
);
INSERT INTO governance_holder_state VALUES
 ('namespace-1','initiative-A','plan-A',1,'holder-1',8,true,2000,'active-1',8,5),
 ('namespace-1','initiative-B','plan-B',2,'holder-2',9,true,3000,'active-2',9,7);`); err != nil {
		t.Fatal(err)
	}
	before := legacyShapeSnapshot(t, store, "governance_holder_state", `namespace,initiative_id,holder_id,generation,expected_revision`)
	if _, err := Open(ctx, store.dsn); !errors.Is(err, ErrSchemaShapeMismatch) {
		t.Fatalf("shape error=%v", err)
	}
	after := legacyShapeSnapshot(t, store, "governance_holder_state", `namespace,initiative_id,holder_id,generation,expected_revision`)
	if after != before {
		t.Fatalf("legacy holder shape mutated\nbefore=%s\nafter=%s", before, after)
	}
}

func TestOpenRejectsLegacyReceiptAckShapeWithoutMutation(t *testing.T) {
	store := postgresStore(t)
	ctx := context.Background()
	if _, err := store.psql(ctx, `DROP TABLE governance_receipt_acks;
CREATE TABLE governance_receipt_acks (
  aggregate_id text NOT NULL, item_id text NOT NULL, receipt_id text NOT NULL,
  result_saved_at timestamptz NOT NULL, acked_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY(aggregate_id, item_id)
);
INSERT INTO governance_receipt_acks(aggregate_id,item_id,receipt_id,result_saved_at) VALUES ('aggregate','item','receipt','2020-01-01Z');`); err != nil {
		t.Fatal(err)
	}
	before := legacyShapeSnapshot(t, store, "governance_receipt_acks", `aggregate_id,item_id,receipt_id,result_saved_at::text`)
	if _, err := Open(ctx, store.dsn); !errors.Is(err, ErrSchemaShapeMismatch) {
		t.Fatalf("shape error=%v", err)
	}
	after := legacyShapeSnapshot(t, store, "governance_receipt_acks", `aggregate_id,item_id,receipt_id,result_saved_at::text`)
	if after != before {
		t.Fatalf("legacy ACK shape mutated\nbefore=%s\nafter=%s", before, after)
	}
}

func TestOpenFinalShapeCanRepeat(t *testing.T) {
	store := postgresStore(t)
	if _, err := Open(context.Background(), store.dsn); err != nil {
		t.Fatalf("repeat Open on final shape: %v", err)
	}
}

func legacyShapeSnapshot(t *testing.T, store *Store, table, rowOrder string) string {
	t.Helper()
	ctx := context.Background()
	columns, err := store.psql(ctx, `SELECT string_agg(attname||':'||format_type(atttypid,atttypmod)||':'||(NOT attnotnull)::text,',' ORDER BY attnum) FROM pg_attribute WHERE attrelid='`+table+`'::regclass AND attnum>0 AND NOT attisdropped`)
	if err != nil {
		t.Fatal(err)
	}
	pk, err := store.psql(ctx, `SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='`+table+`'::regclass AND contype='p'`)
	if err != nil {
		t.Fatal(err)
	}
	rows, err := store.psql(ctx, `SELECT `+rowOrder+` FROM `+table+` ORDER BY 1,2`)
	if err != nil {
		t.Fatal(err)
	}
	return columns + "\n" + pk + "\n" + rows
}

func TestAckLeaseExpiryIsEvaluatedAfterRowLock(t *testing.T) {
	t.Run("expires while waiting", func(t *testing.T) {
		acked := runLockedAckControl(t, 5, 6)
		if acked {
			t.Fatal("expired lease ACK committed")
		}
	})
	t.Run("released before expiry", func(t *testing.T) {
		acked := runLockedAckControl(t, 30, 1)
		if !acked {
			t.Fatal("live lease ACK did not commit")
		}
	})
}

func runLockedAckControl(t *testing.T, leaseSeconds, lockSeconds int64) bool {
	t.Helper()
	store := postgresStore(t)
	ctx := context.Background()
	h := HolderState{Namespace: "lease-race", HolderID: "holder-1", Generation: 1, Attested: true, LeaseExpiresEpochS: time.Now().Unix() + leaseSeconds, ActiveHolderID: "holder-1", ActiveGeneration: 1}
	if won, err := store.SaveHolderState(ctx, h); err != nil || !won {
		t.Fatalf("save lease won=%v err=%v", won, err)
	}
	h, err := store.ReadHolderState(ctx, h.Namespace, "")
	if err != nil {
		t.Fatal(err)
	}
	claim := Claim{ItemKey: "item-race", ItemID: "A", PlanDigest: "plan", GraphRevision: 1, HolderID: h.HolderID, HolderGen: h.Generation, OperationID: "operation-A", ResolvedBase: "{}"}
	if _, err := store.SaveClaim(ctx, claim); err != nil {
		t.Fatal(err)
	}
	order := Order{OperationID: claim.OperationID, IdempotencyKey: claim.ItemKey, ItemID: claim.ItemID, ItemKey: claim.ItemKey, PlanDigest: claim.PlanDigest, GraphRevision: claim.GraphRevision, SpecSHA256: "spec", ResolvedBaseDigest: "base", EventID: "event", WorkID: "work"}
	if _, err := store.SaveOrder(ctx, order); err != nil {
		t.Fatal(err)
	}
	if err := store.SetOrderState(ctx, order.IdempotencyKey, "admitted", order.WorkID); err != nil {
		t.Fatal(err)
	}
	result := Result{ReceiptID: "receipt", OperationID: claim.OperationID, ItemID: claim.ItemID, WorkID: order.WorkID, ResultID: "result", Digest: "digest", EndState: "done", EventID: "result-event"}
	if _, err := store.SaveResult(ctx, result); err != nil {
		t.Fatal(err)
	}
	lock := exec.Command("psql", store.dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-At", "-c", fmt.Sprintf(`BEGIN; SELECT namespace FROM governance_holder_state WHERE namespace='lease-race' FOR UPDATE; SELECT pg_sleep(%d); COMMIT;`, lockSeconds))
	if err := lock.Start(); err != nil {
		t.Fatal(err)
	}
	waitForLock := func(sql, failure string) {
		t.Helper()
		deadline := time.Now().Add(2 * time.Second)
		for {
			out, err := store.psql(ctx, sql)
			if err != nil {
				t.Fatal(err)
			}
			if out == "t" {
				return
			}
			if time.Now().After(deadline) {
				t.Fatal(failure)
			}
			time.Sleep(5 * time.Millisecond)
		}
	}
	waitForLock(`SELECT EXISTS(SELECT 1 FROM pg_locks WHERE relation='governance_holder_state'::regclass AND mode='RowShareLock' AND granted)`, "holder row locker did not acquire the holder row")
	ackDone := make(chan error, 1)
	go func() {
		ackDone <- store.RecordAckUnderLease(ctx, "aggregate", claim.ItemKey, claim.ItemID, result.ReceiptID, h.Namespace, h.HolderID, h.Generation, h.ActiveGeneration, 0, h.Attested,
			AckAuthority{ClaimItemKey: claim.ItemKey, ClaimItemID: claim.ItemID, ClaimOperationID: claim.OperationID, ClaimHolderID: claim.HolderID, ClaimHolderGen: claim.HolderGen,
				OrderID: order.IdempotencyKey, OrderItemKey: order.ItemKey, OrderItemID: order.ItemID, OrderOperationID: order.OperationID, OrderSpecSHA256: order.SpecSHA256, OrderWorkID: order.WorkID, OrderSubmissionState: "admitted",
				ResultReceiptID: result.ReceiptID, ResultOperationID: result.OperationID, ResultItemID: result.ItemID, ResultWorkID: result.WorkID, ResultID: result.ResultID, ResultDigest: result.Digest, ResultEndState: result.EndState,
				LeaseExpiresEpochS: h.LeaseExpiresEpochS, ExpectedRevision: h.ExpectedRevision})
	}()
	waitForLock(`SELECT EXISTS(SELECT 1 FROM pg_locks w JOIN pg_stat_activity a ON a.pid=w.pid WHERE NOT w.granted AND EXISTS (SELECT 1 FROM pg_locks r WHERE r.pid=w.pid AND r.relation='governance_holder_state'::regclass AND r.granted))`, "ACK did not wait on the exact holder row lock")
	if err := lock.Wait(); err != nil {
		t.Fatal(err)
	}
	ackErr := <-ackDone
	if time.Now().Unix() < h.LeaseExpiresEpochS && ackErr != nil {
		t.Fatalf("live ACK refused: %v", ackErr)
	}
	if time.Now().Unix() >= h.LeaseExpiresEpochS && !errors.Is(ackErr, ErrHolderStateNotFound) {
		t.Fatalf("expired ACK error=%v", ackErr)
	}
	acked, err := store.AckCommittedAfterResult(ctx, "aggregate", claim.ItemID, result.ReceiptID)
	if err != nil {
		t.Fatal(err)
	}
	return acked
}

func TestTwoClaimsAtOnceYieldOneWinner(t *testing.T) {
	store := postgresStore(t)
	ctx := context.Background()
	claim := Claim{
		ItemKey:       "goal-1/commission-1/revision-1",
		ItemID:        "A",
		PlanDigest:    "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
		GraphRevision: 1,
		HolderID:      "holder-1",
		HolderGen:     7,
		OperationID:   "operation-race",
	}

	start := make(chan struct{})
	out := make(chan ClaimResult, 2)
	var wg sync.WaitGroup
	for i := 0; i < 2; i++ {
		wg.Add(1)
		go func(holder string) {
			defer wg.Done()
			<-start
			claim := claim
			claim.HolderID = holder
			got, err := store.SaveClaim(ctx, claim)
			if err != nil {
				out <- ClaimResult{Err: err}
				return
			}
			out <- got
		}("holder-race-" + string(rune('A'+i)))
	}
	close(start)
	wg.Wait()
	close(out)

	granted := 0
	for got := range out {
		if got.Err != nil {
			t.Fatalf("claim race: %v", got.Err)
		}
		if got.ItemKey != claim.ItemKey || got.ItemID != claim.ItemID || got.PlanDigest != claim.PlanDigest || got.GraphRevision != claim.GraphRevision || got.HolderGen != claim.HolderGen || got.OperationID != claim.OperationID || got.ResolvedBase != claim.ResolvedBase {
			t.Fatalf("incomplete claim race response: %+v", got)
		}
		if got.Granted {
			granted++
		}
	}
	if granted != 1 {
		t.Fatalf("granted claims = %d, want 1", granted)
	}
	active, err := store.ActiveClaim(ctx, claim.ItemKey)
	if err != nil {
		t.Fatal(err)
	}
	if active.HolderID != "holder-race-A" && active.HolderID != "holder-race-B" {
		t.Fatalf("active holder = %q, want one exact contender", active.HolderID)
	}
}

func TestNewGenerationTakesClaimOverAtomicallyWithSameOperation(t *testing.T) {
	store := postgresStore(t)
	ctx := context.Background()
	claim := Claim{
		ItemKey:       "goal-1/commission-takeover/revision-1",
		ItemID:        "A",
		PlanDigest:    "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
		GraphRevision: 1,
		HolderID:      "holder-old",
		HolderGen:     7,
		OperationID:   "operation-takeover",
	}
	first, err := store.SaveClaim(ctx, claim)
	if err != nil || !first.Granted {
		t.Fatalf("save initial claim: %+v, %v", first, err)
	}
	claim.HolderID = "holder-new"
	claim.HolderGen = 8
	taken, err := store.SaveClaim(ctx, claim)
	if err != nil {
		t.Fatalf("take over claim: %v", err)
	}
	if !taken.Granted || !taken.Takeover {
		t.Fatalf("takeover result = %+v, want one atomic takeover", taken)
	}
	if got, err := store.ActiveClaim(ctx, claim.ItemKey); err != nil || got.HolderGen != 8 {
		t.Fatalf("active claim after takeover = %+v, %v", got, err)
	}
}

func TestOrderReplayAndDigestConflict(t *testing.T) {
	store := postgresStore(t)
	ctx := context.Background()
	order := Order{
		OperationID:        "operation-order-crash",
		IdempotencyKey:     "idempotency-order-crash",
		ItemID:             "A",
		ItemKey:            "goal-1/commission-1/revision-1",
		PlanDigest:         "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
		GraphRevision:      1,
		SpecSHA256:         "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
		ResolvedBaseDigest: "1111111111111111111111111111111111111111111111111111111111111111",
		EventID:            "event-order-1",
		ExpectedRev:        0,
	}

	first, err := store.SaveOrder(ctx, order)
	if err != nil {
		t.Fatalf("save first order: %v", err)
	}
	second, err := store.SaveOrder(ctx, order)
	if err != nil {
		t.Fatalf("replay order: %v", err)
	}
	if !first.Inserted || !second.Idempotent || first.OperationID != second.OperationID {
		t.Fatalf("unexpected replay result: first=%+v second=%+v", first, second)
	}

	changed := order
	changed.SpecSHA256 = "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee"
	_, err = store.SaveOrder(ctx, changed)
	if !errors.Is(err, ErrDigestConflict) {
		t.Fatalf("changed digest error = %v, want ErrDigestConflict", err)
	}
	changed = order
	changed.OperationID = "operation-other"
	_, err = store.SaveOrder(ctx, changed)
	if !errors.Is(err, ErrOrderConflict) {
		t.Fatalf("changed operation error = %v, want ErrOrderConflict", err)
	}
	changed = order
	changed.ResolvedBaseDigest = "2222222222222222222222222222222222222222222222222222222222222222"
	_, err = store.SaveOrder(ctx, changed)
	if !errors.Is(err, ErrOrderConflict) {
		t.Fatalf("changed resolved base error = %v, want ErrOrderConflict", err)
	}
	count, err := store.CountOrders(ctx, order.IdempotencyKey)
	if err != nil {
		t.Fatalf("count orders: %v", err)
	}
	if count != 1 {
		t.Fatalf("logical orders = %d, want 1", count)
	}
}

func TestSavedResultUsesStableReceiptKeyAndKeepsStoredProofFact(t *testing.T) {
	store := postgresStore(t)
	ctx := context.Background()
	result := Result{
		ReceiptID:      "receipt-result-A",
		OperationID:    "operation-result-A",
		ItemID:         "A",
		WorkID:         "work-result-A",
		ResultID:       "result-A",
		Digest:         "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff",
		EndState:       "done",
		ProofSatisfied: false,
		EventID:        "event-result-A",
		ExpectedRev:    0,
	}
	originalDigest := result.Digest
	first, err := store.SaveResult(ctx, result)
	if err != nil {
		t.Fatalf("save result: %v", err)
	}
	second, err := store.SaveResult(ctx, result)
	if err != nil {
		t.Fatalf("replay result: %v", err)
	}
	if !first.Inserted || !second.Idempotent {
		t.Fatalf("unexpected result replay: first=%+v second=%+v", first, second)
	}
	result.Digest = "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee"
	_, err = store.SaveResult(ctx, result)
	if !errors.Is(err, ErrResultConflict) {
		t.Fatalf("changed result error = %v, want ErrResultConflict", err)
	}
	result.Digest = originalDigest
	result.ProofSatisfied = true
	stored, err := store.SaveResult(ctx, result)
	if err != nil {
		t.Fatalf("same identity with improved proof fact should reconcile: %v", err)
	}
	if !stored.Idempotent || stored.ProofSatisfied != first.ProofSatisfied {
		t.Fatalf("same identity rewrote proof fact: first=%+v replay=%+v", first, stored)
	}
}

func TestB1B4OrderedEventGapReplayConflictAndReleaseAreDurable(t *testing.T) {
	store := postgresStore(t)
	ctx := context.Background()
	choice := Event{EventID: "event-b1-5", InitiativeID: "initiative-b1", Source: "permission", Sequence: 5,
		ContentDigest: "choice-5", Answer: "answer-5"}
	missingDuty := &Duty{DutyID: "duty-b5-missing-4", OperationID: "operation-b1", Kind: "reconcile_order",
		AvailableAt: time.Unix(1000, 0), StableKey: "initiative-b1:permission:4"}
	if _, err := store.ApplyEventTransition(ctx, EventTransition{Event: choice, ExpectedLastApplied: 3,
		LastApplied: 3, NextSequence: 4, Decision: "waiting", WaitingEvents: []Event{choice}, NextDuty: missingDuty}); err != nil {
		t.Fatalf("save waiting event: %v", err)
	}
	if cursor, waiting, err := store.ReadEventStream(ctx, choice.InitiativeID, choice.Source); err != nil || cursor != 3 || len(waiting) != 1 {
		t.Fatalf("waiting stream cursor=%d waiting=%d err=%v", cursor, len(waiting), err)
	}
	if _, duties, err := store.ReadProjection(ctx, choice.InitiativeID); err != nil || len(duties) != 1 || duties[0].DutyID != missingDuty.DutyID {
		t.Fatalf("missing predecessor visible duties=%+v err=%v", duties, err)
	}
	withdraw := Event{EventID: "event-b1-4", InitiativeID: choice.InitiativeID, Source: choice.Source,
		Sequence: 4, ContentDigest: "withdraw-4", Answer: "answer-4"}
	if _, err := store.ApplyEventTransition(ctx, EventTransition{Event: withdraw, ExpectedLastApplied: 3,
		LastApplied: 5, NextSequence: 6, Decision: "applied", AppliedEvents: []Event{withdraw, choice}}); err != nil {
		t.Fatalf("release waiting event: %v", err)
	}
	replay, err := store.ApplyEventTransition(ctx, EventTransition{Event: choice, ExpectedLastApplied: 3,
		LastApplied: 5, NextSequence: 6, Decision: "waiting", WaitingEvents: []Event{choice}})
	if err != nil || !replay.Replay || replay.StoredAnswer != choice.Answer || replay.LastApplied != 5 {
		t.Fatalf("exact replay = %+v, %v", replay, err)
	}
	conflict := choice
	conflict.ContentDigest = "other-5"
	if _, err := store.ApplyEventTransition(ctx, EventTransition{Event: conflict}); !errors.Is(err, ErrEventConflict) {
		t.Fatalf("content conflict = %v, want ErrEventConflict", err)
	}
	successor := Event{EventID: "event-b4-6", InitiativeID: choice.InitiativeID, Source: choice.Source,
		Sequence: 6, ContentDigest: "successor-6", Answer: "answer-6"}
	if _, err := store.ApplyEventTransition(ctx, EventTransition{Event: successor, ExpectedLastApplied: 5,
		LastApplied: 6, NextSequence: 7, Decision: "applied", AppliedEvents: []Event{successor}}); err != nil {
		t.Fatalf("valid successor after duplicate: %v", err)
	}
	for _, event := range []Event{withdraw, successor} {
		got, err := store.ApplyEventTransition(ctx, EventTransition{Event: event})
		if err != nil || !got.Replay || got.StoredAnswer != event.Answer || got.LastApplied != 6 {
			t.Fatalf("B4 replay %+v: got=%+v err=%v", event, got, err)
		}
	}
	rows, err := store.psql(ctx, `SELECT count(*) FROM governance_stream_events WHERE stream_key=`+q(eventStreamKey(choice.InitiativeID, choice.Source)))
	if err != nil || rows != "3" {
		t.Fatalf("B4 stored decisions=%q err=%v, want 3", rows, err)
	}
}

func TestB5MissingPredecessorStopsOnlyItsExactStream(t *testing.T) {
	store := postgresStore(t)
	ctx := context.Background()
	waiting := Event{EventID: "event-b5-5", InitiativeID: "initiative-b5", Source: "permission",
		Sequence: 5, ContentDigest: "choice-5", Answer: "answer-5"}
	duty := &Duty{DutyID: "duty-b5-reconcile-4", OperationID: "operation-b5", Kind: "reconcile_order",
		AvailableAt: time.Unix(1000, 0), StableKey: "initiative-b5:permission:4"}
	if _, err := store.ApplyEventTransition(ctx, EventTransition{Event: waiting, ExpectedLastApplied: 3,
		LastApplied: 3, NextSequence: 4, Decision: "waiting", WaitingEvents: []Event{waiting}, NextDuty: duty}); err != nil {
		t.Fatalf("persist B5 gap: %v", err)
	}
	other := Event{EventID: "event-b5-other-1", InitiativeID: waiting.InitiativeID, Source: "holder",
		Sequence: 1, ContentDigest: "holder-1", Answer: "answer-other-1"}
	if _, err := store.ApplyEventTransition(ctx, EventTransition{Event: other, ExpectedLastApplied: 0,
		LastApplied: 1, NextSequence: 2, Decision: "applied", AppliedEvents: []Event{other}}); err != nil {
		t.Fatalf("other B5 stream did not continue: %v", err)
	}
	cursor, held, err := store.ReadEventStream(ctx, waiting.InitiativeID, waiting.Source)
	if err != nil || cursor != 3 || len(held) != 1 {
		t.Fatalf("stopped B5 stream cursor=%d waiting=%+v err=%v", cursor, held, err)
	}
	otherCursor, otherHeld, err := store.ReadEventStream(ctx, other.InitiativeID, other.Source)
	if err != nil || otherCursor != 1 || len(otherHeld) != 0 {
		t.Fatalf("other B5 stream cursor=%d waiting=%+v err=%v", otherCursor, otherHeld, err)
	}
	_, duties, err := store.ReadProjection(ctx, waiting.InitiativeID)
	if err != nil || len(duties) != 1 || duties[0].DutyID != duty.DutyID {
		t.Fatalf("B5 visible reconcile duties=%+v err=%v", duties, err)
	}
}

func TestOperationFailureSaveIsOneRevisionedTransaction(t *testing.T) {
	store := postgresStore(t)
	failure := OperationFailure{EventID: "event-c1", StreamKey: "assignment-1/A/revision-1/coder",
		ExpectedRevision: 0, OperationAssignment: "assignment-1", OperationItem: "A",
		ItemRevision: "revision-1", Role: "coder", RunningNumber: 1,
		Cause: "check_failure", CheckOrRule: "checks", FailingTarget: "A", EvidenceDigest: "failure-1"}
	first, err := store.SaveOperationFailure(context.Background(), failure)
	if err != nil || first.Replay {
		t.Fatalf("first save = %+v, %v", first, err)
	}
	second, err := store.SaveOperationFailure(context.Background(), failure)
	if err != nil || !second.Replay {
		t.Fatalf("replay save = %+v, %v", second, err)
	}
	stale := failure
	stale.EventID = "event-c2"
	if _, err := store.SaveOperationFailure(context.Background(), stale); !errors.Is(err, ErrRevisionConflict) {
		t.Fatalf("stale save = %v, want ErrRevisionConflict", err)
	}
}

func TestJournalProcessHelper(t *testing.T) {
	mode := os.Getenv("GOVERNANCE_JOURNAL_CRASH_MODE")
	if mode == "" {
		return
	}
	store, err := Open(context.Background(), os.Getenv("GOVERNANCE_TEST_DATABASE_URL"))
	if err != nil {
		panic(err)
	}
	switch mode {
	case "B3":
		event := Event{EventID: "event-b3-5", InitiativeID: "initiative-b3", Source: "choice", Sequence: 5,
			ContentDigest: "choice-5", Answer: "answer-5"}
		if _, err := store.ApplyEventTransition(context.Background(), EventTransition{Event: event,
			ExpectedLastApplied: 3, LastApplied: 3, NextSequence: 4, Decision: "waiting",
			WaitingEvents: []Event{event}}); err != nil {
			panic(err)
		}
		fmt.Println("COMMITTED_B3")
		select {}
	case "C3":
		failure := OperationFailure{EventID: "event-c3", StreamKey: "assignment-1/A/revision-1/coder",
			ExpectedRevision: 0, OperationAssignment: "assignment-1", OperationItem: "A",
			ItemRevision: "revision-1", Role: "coder", RunningNumber: 1,
			Cause: "check_failure", CheckOrRule: "checks", FailingTarget: "A", EvidenceDigest: "failure-1"}
		if _, err := store.SaveOperationFailure(context.Background(), failure); err != nil {
			fmt.Printf("C3_SAVE_OPERATION_FAILURE_ERROR=%v\n", err)
			t.Fatal(err)
		}
		fmt.Println("C3_CHILD_COMMITTED")
	}
}

func childEnv(base []string, replacements map[string]string) []string {
	env := make([]string, 0, len(base)+len(replacements))
	for _, entry := range base {
		key := strings.SplitN(entry, "=", 2)[0]
		if _, replace := replacements[key]; !replace {
			env = append(env, entry)
		}
	}
	for key, value := range replacements {
		env = append(env, key+"="+value)
	}
	return env
}

func crashChild(t *testing.T, store *Store, mode string) *exec.Cmd {
	t.Helper()
	cmd := exec.Command(os.Args[0], "-test.run=^TestJournalProcessHelper$")
	cmd.Env = childEnv(os.Environ(), map[string]string{
		"GOVERNANCE_JOURNAL_CRASH_MODE": mode,
		"GOVERNANCE_TEST_DATABASE_URL":  store.dsn,
	})
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	return cmd
}

func killProcessGroup(t *testing.T, cmd *exec.Cmd) {
	t.Helper()
	if err := syscall.Kill(-cmd.Process.Pid, syscall.SIGKILL); err != nil {
		t.Fatalf("hard kill journal process: %v", err)
	}
	_ = cmd.Wait()
}

func TestB3HardKillRestartRetainsExactlyOneWaitingEvent(t *testing.T) {
	store := postgresStore(t)
	cmd := crashChild(t, store, "B3")
	out, err := cmd.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	line, err := bufio.NewReader(out).ReadString('\n')
	if err != nil || strings.TrimSpace(line) != "COMMITTED_B3" {
		t.Fatalf("wait for durable B3 checkpoint %q: %v", line, err)
	}
	killProcessGroup(t, cmd)
	restarted, err := Open(context.Background(), store.dsn)
	if err != nil {
		t.Fatal(err)
	}
	cursor, waiting, err := restarted.ReadEventStream(context.Background(), "initiative-b3", "choice")
	if err != nil || cursor != 3 || len(waiting) != 1 || waiting[0].Answer != "answer-5" {
		t.Fatalf("restart B3 cursor=%d waiting=%+v err=%v", cursor, waiting, err)
	}
	rows, err := restarted.psql(context.Background(), `SELECT count(*)::int FROM governance_stream_events WHERE stream_key=`+q(eventStreamKey("initiative-b3", "choice")))
	if err != nil || rows != "1" {
		t.Fatalf("restart B3 stored rows=%q err=%v, want 1", rows, err)
	}

	withdraw := Event{EventID: "event-b3-4", InitiativeID: "initiative-b3", Source: "choice", Sequence: 4,
		ContentDigest: "predecessor-4", Answer: "answer-4"}
	if _, err := restarted.ApplyEventTransition(context.Background(), EventTransition{Event: withdraw,
		ExpectedLastApplied: 3, LastApplied: 5, NextSequence: 6, Decision: "applied",
		AppliedEvents: []Event{withdraw, waiting[0]}}); err != nil {
		t.Fatalf("replay B3 predecessor after restart: %v", err)
	}
	cursor, waiting, err = restarted.ReadEventStream(context.Background(), withdraw.InitiativeID, withdraw.Source)
	if err != nil || cursor != 5 || len(waiting) != 0 {
		t.Fatalf("released B3 cursor=%d waiting=%+v err=%v", cursor, waiting, err)
	}
	for _, event := range []Event{withdraw, {
		EventID: "event-b3-5", InitiativeID: withdraw.InitiativeID, Source: withdraw.Source,
		Sequence: 5, ContentDigest: "choice-5", Answer: "answer-5",
	}} {
		got, err := restarted.ApplyEventTransition(context.Background(), EventTransition{Event: event})
		if err != nil || !got.Replay || got.StoredAnswer != event.Answer || got.LastApplied != 5 {
			t.Fatalf("restart B3 replay %+v: got=%+v err=%v", event, got, err)
		}
	}
}

type c3ObservedChild struct {
	cmd     *exec.Cmd
	logPath string
	log     *os.File
	done    chan struct{}
	err     error
}

func startC3ObservedChild(t *testing.T, store *Store) *c3ObservedChild {
	t.Helper()
	log, err := os.CreateTemp(t.TempDir(), "c3-child-*.log")
	if err != nil {
		t.Fatal(err)
	}
	child := &c3ObservedChild{cmd: crashChild(t, store, "C3"), logPath: log.Name(), log: log, done: make(chan struct{})}
	child.cmd.Stdout = log
	child.cmd.Stderr = log
	if err := child.cmd.Start(); err != nil {
		_ = log.Close()
		t.Fatal(err)
	}
	go func() {
		child.err = child.cmd.Wait()
		close(child.done)
	}()
	return child
}

func (c *c3ObservedChild) output(t *testing.T) string {
	t.Helper()
	out, err := os.ReadFile(c.logPath)
	if err != nil {
		t.Fatalf("read C3 child output: %v", err)
	}
	return strings.TrimSpace(string(out))
}

func (c *c3ObservedChild) stop(t *testing.T) {
	t.Helper()
	select {
	case <-c.done:
		_ = c.log.Close()
		return
	default:
	}
	if err := syscall.Kill(-c.cmd.Process.Pid, syscall.SIGKILL); err != nil && !errors.Is(err, syscall.ESRCH) {
		t.Errorf("hard kill C3 journal process group: %v", err)
	}
	select {
	case <-c.done:
		_ = c.log.Close()
	case <-time.After(5 * time.Second):
		t.Errorf("C3 journal process group did not stop; output:\n%s", c.output(t))
	}
}

func waitForC3CrashPoint(t *testing.T, store *Store, child *c3ObservedChild) (string, error) {
	t.Helper()
	deadline := time.Now().Add(10 * time.Second)
	var lastQueryErr error
	for {
		pid, err := store.psql(context.Background(), `SELECT pid::text FROM pg_locks WHERE locktype='advisory' AND classid=0 AND objid=424242 AND granted AND pid<>pg_backend_pid() LIMIT 1`)
		if err == nil && pid != "" {
			fmt.Println("C3_CRASH_POINT_REACHED")
			return pid, nil
		}
		lastQueryErr = err
		select {
		case <-child.done:
			return "", fmt.Errorf("C3 child exited before crash point: %v; child stdout/stderr:\n%s", child.err, child.output(t))
		case <-time.After(20 * time.Millisecond):
		}
		if time.Now().After(deadline) {
			return "", fmt.Errorf("C3 process never reached the transaction crash point (last lock query: %v); child stdout/stderr:\n%s", lastQueryErr, child.output(t))
		}
	}
}

func installC3PauseTrigger(t *testing.T, store *Store) {
	t.Helper()
	if _, err := store.psql(context.Background(), `CREATE FUNCTION crash_c3_before_commit() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN PERFORM pg_advisory_xact_lock(424242); PERFORM pg_sleep(30); RETURN NEW; END $$; CREATE TRIGGER crash_c3_before_commit BEFORE INSERT ON governance_operation_failures FOR EACH ROW WHEN (NEW.event_id = 'event-c3') EXECUTE FUNCTION crash_c3_before_commit();`); err != nil {
		t.Fatalf("install C3 crash trigger: %v", err)
	}
}

func removeC3PauseTrigger(t *testing.T, store *Store) {
	t.Helper()
	if _, err := store.psql(context.Background(), `DROP TRIGGER crash_c3_before_commit ON governance_operation_failures; DROP FUNCTION crash_c3_before_commit();`); err != nil {
		t.Fatalf("remove C3 crash control: %v", err)
	}
}

func TestC3HardKillBetweenWriteAndCommitLeavesNoPartialPair(t *testing.T) {
	store := postgresStore(t)
	ctx := context.Background()
	installC3PauseTrigger(t, store)
	child := startC3ObservedChild(t, store)
	defer child.stop(t)

	backendPID, err := waitForC3CrashPoint(t, store, child)
	if err != nil {
		t.Fatal(err)
	}
	// Terminate the exact PostgreSQL backend as well as the process group. This
	// closes the possibility that a descendant psql can later finish the pair.
	if terminated, err := store.psql(ctx, `SELECT pg_terminate_backend(`+backendPID+`)::text`); err != nil || terminated != "true" {
		t.Fatalf("terminate C3 transaction backend: result=%q err=%v; child stdout/stderr:\n%s", terminated, err, child.output(t))
	}
	child.stop(t)

	partial, err := store.psql(ctx, `SELECT (SELECT count(*) FROM governance_operations WHERE event_id='event-c3') || '/' || (SELECT count(*) FROM governance_operation_failures WHERE event_id='event-c3')`)
	if err != nil || partial != "0/0" {
		t.Fatalf("C3 partial operation/failure rows=%q err=%v, want 0/0; child stdout/stderr:\n%s", partial, err, child.output(t))
	}
	fmt.Printf("C3_PARTIAL_PAIR=%s\n", partial)
	removeC3PauseTrigger(t, store)

	restarted, err := Open(ctx, store.dsn)
	if err != nil {
		t.Fatalf("restart C3 journal: %v", err)
	}
	defer restarted.Close()
	failure := OperationFailure{EventID: "event-c3", StreamKey: "assignment-1/A/revision-1/coder",
		ExpectedRevision: 0, OperationAssignment: "assignment-1", OperationItem: "A",
		ItemRevision: "revision-1", Role: "coder", RunningNumber: 1,
		Cause: "check_failure", CheckOrRule: "checks", FailingTarget: "A", EvidenceDigest: "failure-1"}
	if saved, err := restarted.SaveOperationFailure(ctx, failure); err != nil || saved.Replay {
		t.Fatalf("C3 save after restart=%+v err=%v", saved, err)
	}
	if saved, err := restarted.SaveOperationFailure(ctx, failure); err != nil || !saved.Replay {
		t.Fatalf("C3 replay after restart=%+v err=%v", saved, err)
	}
	pair, err := restarted.psql(ctx, `SELECT (SELECT count(*) FROM governance_operations WHERE event_id='event-c3') || '/' || (SELECT count(*) FROM governance_operation_failures WHERE event_id='event-c3')`)
	if err != nil || pair != "1/1" {
		t.Fatalf("C3 restart operation/failure pair=%q err=%v, want 1/1", pair, err)
	}
	fmt.Printf("C3_RESTART_PAIR=%s\n", pair)
}

func TestC3CrashPointControls(t *testing.T) {
	t.Run("child_save_error_is_propagated", func(t *testing.T) {
		store := postgresStore(t)
		if _, err := store.psql(context.Background(), `CREATE FUNCTION fail_c3_control() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'c3_control_save_error'; END $$; CREATE TRIGGER fail_c3_control BEFORE INSERT ON governance_operation_failures FOR EACH ROW WHEN (NEW.event_id = 'event-c3') EXECUTE FUNCTION fail_c3_control();`); err != nil {
			t.Fatalf("install C3 child-error control: %v", err)
		}
		child := startC3ObservedChild(t, store)
		defer child.stop(t)
		if _, err := waitForC3CrashPoint(t, store, child); err == nil {
			t.Fatal("C3 child-error control unexpectedly reached crash point")
		} else if out := child.output(t); !strings.Contains(err.Error(), "C3 child exited before crash point") || !strings.Contains(out, "C3_SAVE_OPERATION_FAILURE_ERROR=") || !strings.Contains(out, "c3_control_save_error") {
			t.Fatalf("C3 child-error control did not surface SaveOperationFailure: %v; output:\n%s", err, out)
		}
		fmt.Println("C3_CHILD_ERROR_CONTROL=PASS")
	})

	t.Run("trigger_miss_is_rejected", func(t *testing.T) {
		store := postgresStore(t)
		child := startC3ObservedChild(t, store)
		defer child.stop(t)
		if _, err := waitForC3CrashPoint(t, store, child); err == nil {
			t.Fatal("C3 trigger-miss control unexpectedly reached crash point")
		} else if out := child.output(t); !strings.Contains(err.Error(), "C3 child exited before crash point") || !strings.Contains(out, "C3_CHILD_COMMITTED") {
			t.Fatalf("C3 trigger-miss control did not anchor the missed pause: %v; output:\n%s", err, out)
		}
		pair, err := store.psql(context.Background(), `SELECT (SELECT count(*) FROM governance_operations WHERE event_id='event-c3') || '/' || (SELECT count(*) FROM governance_operation_failures WHERE event_id='event-c3')`)
		if err != nil || pair != "1/1" {
			t.Fatalf("C3 trigger-miss committed pair=%q err=%v, want 1/1", pair, err)
		}
		fmt.Println("C3_TRIGGER_MISS_CONTROL=PASS")
	})
}

func TestEventRevisionAndOpenDutyAreAtomic(t *testing.T) {
	store := postgresStore(t)
	ctx := context.Background()
	transition := Transition{
		EventID:          "event-atomic-1",
		AggregateID:      "initiative-synthetic",
		ExpectedRevision: 0,
		FactKey:          "result/A",
		Fact:             []byte(`{"terminal_state":"done"}`),
		NextDuty: &Duty{
			DutyID:      "duty-ack-A",
			OperationID: "operation-A",
			Kind:        "ack_receipt",
			AvailableAt: time.Unix(1000, 0),
		},
	}
	if _, err := store.ApplyTransition(ctx, transition); err != nil {
		t.Fatalf("apply transition: %v", err)
	}
	if _, err := store.ApplyTransition(ctx, transition); err != nil {
		t.Fatalf("event retry should reconcile: %v", err)
	}
	facts, duties, err := store.ReadProjection(ctx, transition.AggregateID)
	if err != nil {
		t.Fatalf("read projection: %v", err)
	}
	if len(facts) != 1 || len(duties) != 1 {
		t.Fatalf("projection facts=%d duties=%d, want 1/1", len(facts), len(duties))
	}

	stale := transition
	stale.EventID = "event-atomic-stale"
	if _, err := store.ApplyTransition(ctx, stale); !errors.Is(err, ErrRevisionConflict) {
		t.Fatalf("stale revision error = %v, want ErrRevisionConflict", err)
	}
}
