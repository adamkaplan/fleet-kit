package delivery

import (
	"context"
	"testing"
	"time"

	"example.com/acme-org/fleet-kit/governance/internal/journal"
)

func TestDatabaseErrorIsUnknownAndNoSend(t *testing.T) {
	recipient := newCountingRecipient(t)
	out := Outbox{Store: &journal.Store{}, RecipientSocket: recipient.path(), Timeout: time.Second, Namespace: t.Name()}
	order := journal.Order{OperationID: "operation-db-error", IdempotencyKey: t.Name() + "-key", ItemID: "A", SubmissionState: "transport_queued"}
	if _, err := out.Deliver(context.Background(), order); err == nil {
		t.Fatal("database failure was treated as a clear lookup")
	}
	if recipient.callCount() != 0 {
		t.Fatal("database failure sent to recipient")
	}
}

func TestRetryReplayExactFence(t *testing.T) {
	recipient := newCountingRecipient(t)
	recipient.allowReplies()
	store, err := journal.Open(context.Background(), requiredEnv(t, "GOVERNANCE_TEST_DATABASE_URL"))
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	order := journal.Order{OperationID: "operation-retry", IdempotencyKey: t.Name() + "-key", ItemID: "A", ItemKey: t.Name(), PlanDigest: "p", GraphRevision: 1, SpecSHA256: "s", ResolvedBaseDigest: "base-digest", EventID: "event-retry"}
	if _, err := store.SaveOrder(context.Background(), order); err != nil {
		t.Fatal(err)
	}
	out := Outbox{Store: store, RecipientSocket: recipient.path(), Timeout: time.Second, Namespace: t.Name()}
	if err := out.commitRetry(context.Background(), order); err != nil {
		t.Fatal(err)
	}
	if err := out.commitRetry(context.Background(), order); err != nil {
		t.Fatal(err)
	}
	if _, _, err := store.ReadProjection(context.Background(), out.retryAggregate(order)); err != nil {
		t.Fatal(err)
	}
}

func TestDueDutyLookupSameKeyAndClears(t *testing.T) {
	recipient := newCountingRecipient(t)
	recipient.allowReplies()
	store, err := journal.Open(context.Background(), requiredEnv(t, "GOVERNANCE_TEST_DATABASE_URL"))
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	order := journal.Order{OperationID: "operation-due", IdempotencyKey: t.Name() + "-key", ItemID: "A", ItemKey: t.Name(), PlanDigest: "p", GraphRevision: 1, SpecSHA256: "s", ResolvedBaseDigest: "base-digest", EventID: "event-due"}
	if _, err := store.SaveOrder(context.Background(), order); err != nil {
		t.Fatal(err)
	}
	if err := store.SetOrderState(context.Background(), order.IdempotencyKey, "transport_queued", ""); err != nil {
		t.Fatal(err)
	}
	order, err = store.GetOrder(context.Background(), order.IdempotencyKey)
	if err != nil {
		t.Fatal(err)
	}
	out := Outbox{Store: store, RecipientSocket: recipient.path(), Timeout: time.Second, Namespace: t.Name(), LookupDeadline: time.Now().Add(-time.Second)}
	if err := out.unknownDuty(context.Background(), order, ErrLookupUnknown); err == nil {
		t.Fatal("expected unknown sentinel")
	}
	work, err := out.Deliver(context.Background(), order)
	if err != nil {
		t.Fatal(err)
	}
	if work != "work-A" || recipient.lookups(order.IdempotencyKey) != 1 || recipient.sends(order.IdempotencyKey) != 1 {
		t.Fatalf("work=%q lookups=%d sends=%d", work, recipient.lookups(order.IdempotencyKey), recipient.sends(order.IdempotencyKey))
	}
	_, duties, err := store.ReadProjection(context.Background(), out.recoveryAggregate(order))
	if err != nil || len(duties) != 0 {
		t.Fatalf("due duty did not clear: %+v %v", duties, err)
	}
}

func TestKnownAdmissionMissingWorkIDIsUnknown(t *testing.T) {
	recipient := newCountingRecipient(t)
	recipient.missingKnownWork.Store(true)
	recipient.allowReplies()
	store, err := journal.Open(context.Background(), requiredEnv(t, "GOVERNANCE_TEST_DATABASE_URL"))
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	order := journal.Order{OperationID: "operation-known-missing", IdempotencyKey: t.Name() + "-key", ItemID: "A", ItemKey: t.Name(), PlanDigest: "p", GraphRevision: 1, SpecSHA256: "s", ResolvedBaseDigest: "base", EventID: "event-known-missing", SubmissionState: "transport_queued"}
	if _, err := store.SaveOrder(context.Background(), order); err != nil {
		t.Fatal(err)
	}
	if err := store.SetOrderState(context.Background(), order.IdempotencyKey, "transport_queued", ""); err != nil {
		t.Fatal(err)
	}
	out := Outbox{Store: store, RecipientSocket: recipient.path(), Timeout: time.Second, Namespace: t.Name()}
	if _, err := out.Deliver(context.Background(), order); err == nil {
		t.Fatal("known admission without work id was accepted")
	}
	if recipient.sends(order.IdempotencyKey) != 0 {
		t.Fatal("missing work caused send")
	}
}
