package service

import (
	"context"
	"os"
	"testing"
	"time"

	"example.com/acme-org/fleet-kit/governance/internal/journal"
)

func TestConfirmedAbsentRefusalCreatesOneVisibleDuty(t *testing.T) {
	dsn := os.Getenv("GOVERNANCE_TEST_DATABASE_URL")
	if dsn == "" {
		t.Fatal("GOVERNANCE_TEST_DATABASE_URL is required")
	}
	store, err := journal.Open(context.Background(), dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	duty := journal.Transition{EventID: "duty-confirmed-absent-refused", AggregateID: t.Name(), ExpectedRevision: 0, FactKey: "recovery", Fact: []byte(`{"reason":"confirmed_absent_refusal"}`), NextDuty: &journal.Duty{DutyID: "visible-confirmed-absent-duty", OperationID: "operation-refused", Kind: "reconcile_order", AvailableAt: time.Now()}}
	if _, err := store.ApplyTransition(context.Background(), duty); err != nil {
		t.Fatal(err)
	}
	if _, err := store.ApplyTransition(context.Background(), duty); err != nil {
		t.Fatal(err)
	}
	_, duties, err := store.ReadProjection(context.Background(), t.Name())
	if err != nil {
		t.Fatal(err)
	}
	if len(duties) != 1 {
		t.Fatalf("visible duties = %d, want one", len(duties))
	}
}
