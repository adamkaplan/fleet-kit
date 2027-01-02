package delivery

import (
	"context"
	"errors"
	"fmt"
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

func TestAckKeyIncludesReceipt(t *testing.T) {
	store, err := journal.Open(context.Background(), requiredEnv(t, "GOVERNANCE_TEST_DATABASE_URL"))
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	for i, receipt := range []string{t.Name() + "-old", t.Name() + "-new"} {
		result := journal.Result{ReceiptID: receipt, OperationID: t.Name() + "-operation", ItemID: "A", WorkID: t.Name() + "-work", ResultID: fmt.Sprintf("result-%d", i), Digest: receipt, EndState: "done", EventID: fmt.Sprintf("event-%d", i)}
		if _, err := store.SaveResult(context.Background(), result); err != nil {
			t.Fatal(err)
		}
		if err := store.RecordAck(context.Background(), t.Name(), "A", receipt); err != nil {
			t.Fatal(err)
		}
		if err := store.RecordAck(context.Background(), t.Name(), "A", receipt); err != nil {
			t.Fatalf("duplicate %d: %v", i, err)
		}
		acked, err := store.AckCommittedAfterResult(context.Background(), t.Name(), "A", receipt)
		if err != nil || !acked {
			t.Fatalf("receipt %d ACK=%v err=%v", i, acked, err)
		}
	}
}

func TestAtomicDutyKindUpdateOverTwoHundredChanges(t *testing.T) {
	store, err := journal.Open(context.Background(), requiredEnv(t, "GOVERNANCE_TEST_DATABASE_URL"))
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	order := journal.Order{OperationID: "operation-many-revisions", IdempotencyKey: t.Name() + "-key", ItemID: "A", ItemKey: t.Name(), ResolvedBaseDigest: "base"}
	now := time.Now().UTC().Truncate(time.Microsecond)
	out := Outbox{Store: store, Namespace: t.Name(), Now: func() time.Time { return now }}
	for i := 0; i < 205; i++ {
		kind := []string{"reconcile_order", "permission_refused"}[i%2]
		err := out.saveDuty(context.Background(), order, kind, errors.New("state transition"))
		if err != nil {
			t.Fatalf("transition %d: %v", i, err)
		}
	}
	_, duties, err := store.ReadProjection(context.Background(), out.recoveryAggregate(order))
	if err != nil || len(duties) != 1 || duties[0].Kind != "reconcile_order" || !duties[0].AvailableAt.Equal(now.Add(time.Minute)) {
		t.Fatalf("duties=%+v err=%v want kind reconcile_order at %s", duties, err, now.Add(time.Minute))
	}
	cmd := exec.Command("psql", requiredEnv(t, "GOVERNANCE_TEST_DATABASE_URL"), "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-c", `SELECT count(*) FROM governance_duties WHERE aggregate_id='`+out.recoveryAggregate(order)+`'`)
	outText, err := cmd.CombinedOutput()
	if err != nil || strings.TrimSpace(string(outText)) != "1" {
		t.Fatalf("rows=%q err=%v", strings.TrimSpace(string(outText)), err)
	}
}

func TestDutyAvailableAtSurvivesFreshOutbox(t *testing.T) {
	store, err := journal.Open(context.Background(), requiredEnv(t, "GOVERNANCE_TEST_DATABASE_URL"))
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	order := journal.Order{OperationID: "operation-durable-time", IdempotencyKey: t.Name() + "-key", ItemID: "A", SubmissionState: "transport_queued"}
	future := time.Now().UTC().Add(10 * time.Minute).Truncate(time.Microsecond)
	first := Outbox{Store: store, Namespace: t.Name(), LookupDeadline: future, Now: func() time.Time { return future.Add(-time.Minute) }}
	if err := first.saveDuty(context.Background(), order, "reconcile_order", errors.New("unknown")); err != nil {
		t.Fatal(err)
	}
	fresh := Outbox{Store: store, Namespace: t.Name(), Now: func() time.Time { return future.Add(-time.Second) }}
	if due, blocked, err := fresh.recoveryDuty(context.Background(), order); err != nil || due || !blocked {
		t.Fatalf("fresh recovery due=%v future=%v err=%v", due, blocked, err)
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
