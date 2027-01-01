package delivery

import (
	"context"
	"testing"
	"time"

	"example.com/acme-org/fleet-kit/governance/internal/journal"
)

func TestTransportQueuedPersistedBeforeRecipientSend(t *testing.T) {
	recipient := newCountingRecipient(t)
	store, err := journal.Open(context.Background(), requiredEnv(t, "GOVERNANCE_TEST_DATABASE_URL"))
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	order := journal.Order{OperationID: "operation-queued-state", IdempotencyKey: t.Name() + "-queued-state", ItemID: "A", ItemKey: t.Name(), PlanDigest: "p", GraphRevision: 1, SpecSHA256: "s", ResolvedBaseDigest: "b", EventID: "event-queued-state"}
	if _, err := store.SaveOrder(context.Background(), order); err != nil {
		t.Fatal(err)
	}
	out := Outbox{Store: store, RecipientSocket: recipient.path(), Timeout: 2 * time.Second}
	done := make(chan error, 1)
	go func() { _, err := out.Deliver(context.Background(), order); done <- err }()
	call := waitForCall(t, recipient.first)
	persisted, err := store.GetOrder(context.Background(), order.IdempotencyKey)
	if err != nil {
		t.Fatal(err)
	}
	if call.Kind != "send" || persisted.SubmissionState != "transport_queued" {
		t.Fatalf("recipient call state = %s, durable outbox = %s", call.Kind, persisted.SubmissionState)
	}
	select {
	case <-done:
	case <-time.After(3 * time.Second):
		t.Fatal("first uncertain send did not finish")
	}
	recipient.allowReplies()
	if _, err := out.Deliver(context.Background(), persisted); err != nil {
		t.Fatal(err)
	}
	if recipient.lookups(order.IdempotencyKey) != 1 || recipient.sends(order.IdempotencyKey) != 1 {
		t.Fatalf("lookup=%d sends=%d", recipient.lookups(order.IdempotencyKey), recipient.sends(order.IdempotencyKey))
	}
}
