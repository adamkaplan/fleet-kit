package journal

import (
	"context"
	"errors"
	"os"
	"sync"
	"testing"
	"time"
)

func postgresStore(t *testing.T) *Store {
	t.Helper()
	dsn := os.Getenv("GOVERNANCE_TEST_DATABASE_URL")
	if dsn == "" {
		t.Fatal("GOVERNANCE_TEST_DATABASE_URL is required; use a disposable PostgreSQL in ACR")
	}
	store, err := Open(context.Background(), dsn)
	if err != nil {
		t.Fatalf("open store: %v", err)
	}
	t.Cleanup(func() { _ = store.Close() })
	return store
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
		if got.Granted {
			granted++
		}
	}
	if granted != 1 {
		t.Fatalf("granted claims = %d, want 1", granted)
	}
}

func TestOrderReplayAndDigestConflict(t *testing.T) {
	store := postgresStore(t)
	ctx := context.Background()
	order := Order{
		OperationID:    "operation-order-crash",
		IdempotencyKey: "idempotency-order-crash",
		ItemID:         "A",
		SpecSHA256:     "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
		EventID:        "event-order-1",
		ExpectedRev:    0,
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
	count, err := store.CountOrders(ctx, order.IdempotencyKey)
	if err != nil {
		t.Fatalf("count orders: %v", err)
	}
	if count != 1 {
		t.Fatalf("logical orders = %d, want 1", count)
	}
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
