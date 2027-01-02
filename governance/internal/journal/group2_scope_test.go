package journal

import (
	"context"
	"testing"
)

func TestPendingOrdersClaimsAndResultsScopedToInitiative(t *testing.T) {
	store := postgresStore(t)
	ctx := context.Background()
	ownKey := "namespace::goal/commission-A/revision"
	foreignKey := "namespace::other/commission-A/revision"
	claims := []Claim{
		{ItemKey: ownKey + "::claim", ItemID: "A", PlanDigest: "p", GraphRevision: 1, HolderID: "h", HolderGen: 1, OperationID: "operation-own-claim"},
		{ItemKey: foreignKey + "::claim", ItemID: "A", PlanDigest: "p", GraphRevision: 1, HolderID: "h", HolderGen: 1, OperationID: "operation-foreign-claim"},
	}
	for _, claim := range claims {
		if _, err := store.SaveClaim(ctx, claim); err != nil {
			t.Fatal(err)
		}
	}
	orders := []Order{
		{OperationID: "operation-own", IdempotencyKey: "key-own", ItemID: "A", ItemKey: ownKey, PlanDigest: "p", GraphRevision: 1, SpecSHA256: "spec", ResolvedBaseDigest: "base", EventID: "order-own", SubmissionState: "saved"},
		{OperationID: "operation-foreign", IdempotencyKey: "key-foreign", ItemID: "A", ItemKey: foreignKey, PlanDigest: "p", GraphRevision: 1, SpecSHA256: "spec", ResolvedBaseDigest: "base", EventID: "order-foreign", SubmissionState: "saved"},
	}
	for i := range orders {
		if _, err := store.SaveOrder(ctx, orders[i]); err != nil {
			t.Fatal(err)
		}
	}
	ownResult := Result{ReceiptID: "receipt-own", OperationID: "operation-own", ItemID: "A", WorkID: "work-own", ResultID: "result-own", Digest: "digest-own", EndState: "done", EventID: "event-own"}
	foreignResult := Result{ReceiptID: "receipt-foreign", OperationID: "operation-foreign", ItemID: "A", WorkID: "work-foreign", ResultID: "result-foreign", Digest: "digest-foreign", EndState: "done", EventID: "event-foreign"}
	for _, result := range []Result{ownResult, foreignResult} {
		if _, err := store.SaveResult(ctx, result); err != nil {
			t.Fatal(err)
		}
	}
	if err := store.SetOrderState(ctx, "key-own", "admitted", "work-own"); err != nil {
		t.Fatal(err)
	}
	if err := store.SetOrderState(ctx, "key-foreign", "admitted", "work-foreign"); err != nil {
		t.Fatal(err)
	}

	pending, err := store.PendingOrders(ctx, ownKey)
	if err != nil {
		t.Fatal(err)
	}
	if len(pending) != 0 {
		t.Fatalf("saved results left scoped pending orders: %+v", pending)
	}
	unclaimed, err := store.ClaimsWithoutOrders(ctx, ownKey+"::claim")
	if err != nil {
		t.Fatal(err)
	}
	if len(unclaimed) != 1 || unclaimed[0].ItemKey != ownKey+"::claim" {
		t.Fatalf("scoped claims=%+v", unclaimed)
	}
	results, err := store.Results(ctx, ownKey)
	if err != nil {
		t.Fatal(err)
	}
	if len(results) != 1 || results[0] != ownResult {
		t.Fatalf("scoped results=%+v", results)
	}
}
