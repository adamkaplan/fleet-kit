package delivery

import (
	"context"
	"errors"
	"os/exec"
	"strings"
	"testing"
	"time"

	"example.com/acme-org/fleet-kit/governance/internal/journal"
)

func TestMissingWorkIDStaysTransportQueuedUntilExactLookup(t *testing.T) {
	recipient := newCountingRecipient(t)
	recipient.allowReplies()
	recipient.missingReceived.Store(true)
	store, err := journal.Open(context.Background(), requiredEnv(t, "GOVERNANCE_TEST_DATABASE_URL"))
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	order := journal.Order{OperationID: "operation-missing", IdempotencyKey: t.Name() + "-key", ItemID: "A", ItemKey: t.Name(), PlanDigest: "p", GraphRevision: 1, SpecSHA256: "s", ResolvedBaseDigest: "base", EventID: "event-missing"}
	if _, err := store.SaveOrder(context.Background(), order); err != nil {
		t.Fatal(err)
	}
	now := time.Now().UTC()
	out := Outbox{Store: store, RecipientSocket: recipient.path(), Timeout: time.Second, Namespace: t.Name(), Now: func() time.Time { return now }}
	if _, err := out.Deliver(context.Background(), order); !errors.Is(err, ErrLookupUnknown) {
		t.Fatalf("missing ID err=%v", err)
	}
	state, err := store.GetOrder(context.Background(), order.IdempotencyKey)
	if err != nil {
		t.Fatal(err)
	}
	if state.SubmissionState != "transport_queued" || state.WorkID != "" {
		t.Fatalf("state=%+v", state)
	}
	if _, err := out.Deliver(context.Background(), state); err == nil {
		t.Fatal("future duty did not suppress lookup")
	}
	if recipient.lookups(order.IdempotencyKey) != 0 || recipient.sends(order.IdempotencyKey) != 1 {
		t.Fatalf("before due lookup=%d send=%d", recipient.lookups(order.IdempotencyKey), recipient.sends(order.IdempotencyKey))
	}
	now = now.Add(2 * time.Second)
	recipient.missingReceived.Store(false)
	recipient.mu.Lock()
	recipient.known[order.IdempotencyKey] = "work-A"
	recipient.mu.Unlock()
	work, err := out.Deliver(context.Background(), state)
	if err != nil {
		t.Fatal(err)
	}
	if work != "work-A" || recipient.lookups(order.IdempotencyKey) != 1 {
		t.Fatalf("work=%q lookups=%d", work, recipient.lookups(order.IdempotencyKey))
	}
	bound, err := store.GetOrder(context.Background(), order.IdempotencyKey)
	if err != nil || bound.SubmissionState != "admitted" || bound.WorkID != "work-A" {
		t.Fatalf("bound=%+v err=%v", bound, err)
	}
}

func TestDutyKindRevisionConflictReopensAndReschedules(t *testing.T) {
	dsn := requiredEnv(t, "GOVERNANCE_TEST_DATABASE_URL")
	store, err := journal.Open(context.Background(), dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	order := journal.Order{OperationID: "operation-kind", IdempotencyKey: t.Name() + "-key", ItemID: "A", ItemKey: t.Name(), ResolvedBaseDigest: "base"}
	now := time.Now().UTC()
	out := Outbox{Store: store, Namespace: t.Name(), Now: func() time.Time { return now }}
	if err := out.unknownDuty(context.Background(), order, errors.New("unknown")); err == nil {
		t.Fatal("unknown did not return sentinel")
	}
	now = now.Add(2 * time.Second)
	if err := out.refusedDuty(context.Background(), order, errors.New("refused")); err != nil {
		t.Fatal(err)
	}
	_, duties, err := store.ReadProjection(context.Background(), out.recoveryAggregate(order))
	if err != nil {
		t.Fatal(err)
	}
	if len(duties) != 1 || duties[0].Kind != "permission_refused" {
		t.Fatalf("duties=%+v", duties)
	}
	cmd := exec.Command("psql", dsn, "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-c", `SELECT bool_and(available_at > now()) FROM governance_duties WHERE aggregate_id='`+out.recoveryAggregate(order)+`' AND NOT closed`)
	future, err := cmd.CombinedOutput()
	if err != nil || strings.TrimSpace(string(future)) != "t" {
		t.Fatalf("duty not durably future=%q err=%v", strings.TrimSpace(string(future)), err)
	}
}

func TestRetryReplayRefusesChangedBaseDigest(t *testing.T) {
	recipient := newCountingRecipient(t)
	recipient.allowReplies()
	store, err := journal.Open(context.Background(), requiredEnv(t, "GOVERNANCE_TEST_DATABASE_URL"))
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	order := journal.Order{OperationID: "operation-retry-digest", IdempotencyKey: t.Name() + "-key", ItemID: "A", ItemKey: t.Name(), ResolvedBaseDigest: "base-original"}
	out := Outbox{Store: store, Namespace: t.Name()}
	if err := out.commitRetry(context.Background(), order); err != nil {
		t.Fatal(err)
	}
	if err := out.commitRetry(context.Background(), order); err != nil {
		t.Fatalf("exact replay control: %v", err)
	}
	changed := order
	changed.ResolvedBaseDigest = "base-mutated"
	changed.SubmissionState = "transport_queued"
	if err := out.commitRetry(context.Background(), changed); err == nil {
		t.Fatal("mutated base digest reused retry fence")
	}
	if _, err := store.SaveOrder(context.Background(), changed); err != nil {
		t.Fatal(err)
	}
	if err := store.SetOrderState(context.Background(), changed.IdempotencyKey, "transport_queued", ""); err != nil {
		t.Fatal(err)
	}
	out.RecipientSocket = recipient.path()
	out.Timeout = time.Second
	if _, err := out.Deliver(context.Background(), changed); !errors.Is(err, ErrLookupUnknown) {
		t.Fatalf("changed delivery err=%v", err)
	}
	if recipient.sends(changed.IdempotencyKey) != 0 || recipient.lookups(changed.IdempotencyKey) != 1 {
		t.Fatalf("send=%d lookup=%d", recipient.sends(changed.IdempotencyKey), recipient.lookups(changed.IdempotencyKey))
	}
	_, duties, err := store.ReadProjection(context.Background(), out.recoveryAggregate(changed))
	if err != nil || len(duties) != 1 || duties[0].Kind != "reconcile_order" {
		t.Fatalf("duties=%+v err=%v", duties, err)
	}
}
