package service

import (
	"context"
	"testing"
	"time"

	"example.com/acme-org/fleet-kit/governance/internal/journal"
)

func joinItem(t *testing.T, loop *Loop, id string) Item {
	t.Helper()
	item, ok := loop.item(id)
	if !ok {
		t.Fatalf("missing item %s", id)
	}
	return item
}

func saveJoinApproval(t *testing.T, loop *Loop, opts Options) journal.Approval {
	t.Helper()
	a := fixtureApproval(opts, syntheticInitiative())
	if _, err := loop.Journal().SaveApproval(context.Background(), a); err != nil {
		t.Fatal(err)
	}
	return a
}

func TestNewHolderSameNamespaceTakesOverClaimAndOrder(t *testing.T) {
	ctx := context.Background()
	opts := validOptions(t)
	old := submittedLoop(t, opts)
	item := joinItem(t, old, "A")
	claim := journal.Claim{ItemKey: old.itemKey(item), ItemID: item.ID, PlanDigest: old.initiative.PlanDigest, GraphRevision: old.initiative.GraphRevision, HolderID: opts.HolderID, HolderGen: opts.HolderGeneration, OperationID: item.OperationID, ResolvedBase: string(mustJSON(old.baseJSONFor(item.ID)))}
	if _, err := old.Journal().SaveClaim(ctx, claim); err != nil {
		t.Fatal(err)
	}
	saveJoinApproval(t, old, opts)

	newOpts := opts
	newOpts.HolderID = "holder-takeover"
	newOpts.HolderGeneration++
	newOpts.ActiveHolderID = newOpts.HolderID
	newOpts.ActiveHolderGeneration = newOpts.HolderGeneration
	newLoop := submittedLoop(t, newOpts)
	result := newLoop.Tick(ctx)
	if result.Decisions[item.ID] != "send" {
		t.Fatalf("takeover did not emit one order: decisions=%v errors=%v", result.Decisions, result.Errors)
	}
	order, err := newLoop.Journal().OrderForItemKey(ctx, newLoop.itemKey(item))
	if err != nil {
		t.Fatal(err)
	}
	if err := old.AuthorizeOrder(ctx, order, "confirmed_absent"); err == nil {
		t.Fatal("stale holder authorized taken-over order")
	}
	if n, err := newLoop.Journal().CountOrders(ctx, newLoop.itemKey(item)); err != nil || n != 1 {
		t.Fatalf("orders=%d err=%v", n, err)
	}
}

func TestFactsRequireSavedLandingEvidence(t *testing.T) {
	loop := submittedLoop(t, validOptions(t))
	loop.AcceptWorkerAnswer("A", Answer{Terminal: "done", Verified: true})
	facts, err := loop.facts(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	first := facts[0].(map[string]any)
	if first["current_destination_contains_commit"] != false || first["required_checks_pass"] != false || first["criteria_answers_complete"] != false {
		t.Fatalf("worker result became landing evidence: %+v", first)
	}
	item := joinItem(t, loop, "A")
	loop.AcceptLandedEvidence(item.ID, LandingEvidence{Verified: true, Destination: item.LandingDestination, Revision: "landed-commit-A", OperationID: item.OperationID, SpecSHA256: item.SpecSHA256, Goal: loop.initiative.Goal, Commission: item.Commission, ItemRevision: item.Revision})
	facts, err = loop.facts(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	first = facts[0].(map[string]any)
	if first["current_destination_contains_commit"] != true || first["required_checks_pass"] != true || first["criteria_answers_complete"] != true {
		t.Fatalf("exact landing evidence was not projected: %+v", first)
	}
}

func TestRefusalCodesCreateAndCloseExactDuty(t *testing.T) {
	opts := validOptions(t)
	loop := submittedLoop(t, opts)
	result := loop.Tick(context.Background())
	if len(result.Errors) == 0 {
		t.Fatal("missing approval was not refused")
	}
	item := joinItem(t, loop, "A")
	if len(dutiesFor(t, loop, item)) != 1 {
		t.Fatal("refusal did not leave exactly one visible duty")
	}
	saveJoinApproval(t, loop, opts)
	if result := loop.Tick(context.Background()); result.Decisions[item.ID] != "send" {
		t.Fatalf("repaired state did not dispatch: errors=%v", result.Errors)
	}
	if len(dutiesFor(t, loop, item)) != 0 {
		t.Fatal("repair did not close the exact refusal duty")
	}
}

func TestOtherInitiativesDoNotCountClaimsResults(t *testing.T) {
	ctx := context.Background()
	loop := submittedLoop(t, validOptions(t))
	own := joinItem(t, loop, "A")
	foreign := loop.itemKey(own)
	foreign = foreign[:len(foreign)-1] + "f"
	for _, claim := range []journal.Claim{
		{ItemKey: loop.itemKey(own), ItemID: "A", PlanDigest: loop.initiative.PlanDigest, GraphRevision: loop.initiative.GraphRevision, HolderID: loop.opts.HolderID, HolderGen: loop.opts.HolderGeneration, OperationID: own.OperationID},
		{ItemKey: foreign, ItemID: "A", PlanDigest: "foreign-plan", GraphRevision: 9, HolderID: "foreign-holder", HolderGen: 9, OperationID: "foreign-operation"},
	} {
		if _, err := loop.Journal().SaveClaim(ctx, claim); err != nil {
			t.Fatal(err)
		}
	}
	claims, err := loop.Journal().Claims(ctx, loop.initiativeItemKeys()...)
	if err != nil || len(claims) != 1 || claims[0].ItemKey != loop.itemKey(own) {
		t.Fatalf("scoped claims=%+v err=%v", claims, err)
	}
}

func TestRenewedApprovalAndHolderStateWithoutRestart(t *testing.T) {
	ctx := context.Background()
	now := time.Unix(1990, 0)
	opts := validOptions(t)
	opts.Clock = func() time.Time { return now }
	loop := submittedLoop(t, opts)
	approval := saveJoinApproval(t, loop, opts)
	lease, err := loop.Journal().ReadHolderState(ctx, opts.Namespace, loop.initiative.InitiativeID)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := loop.Journal().SaveHolderState(ctx, journal.HolderState{Namespace: opts.Namespace, HolderID: opts.HolderID, Generation: opts.HolderGeneration, Attested: true, LeaseExpiresEpochS: 1989, ActiveHolderID: opts.HolderID, ActiveGeneration: opts.HolderGeneration, ExpectedRevision: lease.ExpectedRevision}); err != nil {
		t.Fatal(err)
	}
	if result := loop.Tick(ctx); len(result.Errors) == 0 {
		t.Fatal("expired saved holder lease did not fence")
	}
	approval.ExpiresEpochS = 2100
	if _, err := loop.Journal().SaveApproval(ctx, approval); err != nil {
		t.Fatal(err)
	}
	lease, err = loop.Journal().ReadHolderState(ctx, opts.Namespace, loop.initiative.InitiativeID)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := loop.Journal().SaveHolderState(ctx, journal.HolderState{Namespace: opts.Namespace, HolderID: opts.HolderID, Generation: opts.HolderGeneration, Attested: true, LeaseExpiresEpochS: 2100, ActiveHolderID: opts.HolderID, ActiveGeneration: opts.HolderGeneration, ExpectedRevision: lease.ExpectedRevision}); err != nil {
		t.Fatal(err)
	}
	if result := loop.Tick(ctx); result.Decisions["A"] != "send" {
		t.Fatalf("renewal did not resume: %+v", result.Errors)
	}
}

func TestNewerGrantWithdrawalFencesOlderHolder(t *testing.T) {
	ctx := context.Background()
	opts := validOptions(t)
	loop := submittedLoop(t, opts)
	if _, err := loop.ApplyEvent(ctx, DecisionEvent{EventID: "withdraw-2", InitiativeID: loop.initiative.InitiativeID, Source: "permission", Sequence: 1, ContentDigest: "withdraw-2", Answer: "withdrawn", Kind: "permission_withdrawal", ItemID: "A", MandateID: opts.MandateID, GrantVersion: 2}); err != nil {
		t.Fatal(err)
	}
	saveJoinApproval(t, loop, opts)
	if result := loop.Tick(ctx); loop.OrderCount() > 1 && result.Decisions["A"] != "" {
		t.Fatal("withdrawal of newer grant did not fence older grant")
	}
	loop.mu.Lock()
	loop.opts.MandateInput = mandateWithGrant(3)
	loop.mu.Unlock()
	renewed := fixtureApproval(opts, syntheticInitiative())
	renewed.GrantVersion = 3
	if _, err := loop.Journal().SaveApproval(ctx, renewed); err != nil {
		t.Fatal(err)
	}
	if _, err := loop.Journal().SaveMandate(ctx, journal.Mandate{MandateID: opts.MandateID, GrantVersion: 3, Record: mandateWithGrant(3)}); err != nil {
		t.Fatal(err)
	}
	if result := loop.Tick(ctx); result.Decisions["A"] != "send" {
		t.Fatalf("grant 3 did not re-enable exact item: %+v", result.Errors)
	}
}

func TestRequestedPlanComesFromInitiative(t *testing.T) {
	loop := submittedLoop(t, validOptions(t))
	approval := fixtureApproval(loop.opts, syntheticInitiative())
	loop.initiative.PlanDigest = "initiative-requested-plan"
	input, err := loop.mandateInput(context.Background(), approval, loop.nowEpoch())
	if err != nil {
		t.Fatal(err)
	}
	base := input["base"].(map[string]any)
	if base["requested_plan_rev"] != loop.initiative.PlanDigest || base["approved_plan_rev"] != approval.PlanDigest {
		t.Fatalf("plan binding=%+v", base)
	}
}

func TestUnpermittedItemDoesNotStopInitiative(t *testing.T) {
	opts := validOptions(t)
	initiative := syntheticInitiative()
	initiative.PermittedItems = []string{"C"}
	loop, err := NewLoopWithOptions(opts)
	if err != nil {
		t.Fatal(err)
	}
	defer loop.Close()
	if err := loop.Submit(context.Background(), initiative); err != nil {
		t.Fatal(err)
	}
	seedSavedAuthority(t, loop.Journal(), opts, initiative)
	saveJoinApproval(t, loop, opts)
	result := loop.Tick(context.Background())
	if result.Decisions["C"] != "send" || result.Decisions["A"] != "" {
		t.Fatalf("local permit result=%+v errors=%v", result.Decisions, result.Errors)
	}
	if len(dutiesFor(t, loop, initiative.Items[0])) != 1 {
		t.Fatal("unpermitted A did not leave one exact duty")
	}
}

func TestTickStartsEveryReadyItem(t *testing.T) {
	opts := validOptions(t)
	loop := submittedLoop(t, opts)
	saveJoinApproval(t, loop, opts)
	result := loop.Tick(context.Background())
	if result.Decisions["A"] != "send" || result.Decisions["C"] != "send" {
		t.Fatalf("ready items were not all started: %+v errors=%v", result.Decisions, result.Errors)
	}
	if loop.OrderCount() != 2 {
		t.Fatalf("orders=%d, want 2", loop.OrderCount())
	}
}

func TestResultEndingsAndEmptyOperationState(t *testing.T) {
	loop := submittedLoop(t, validOptions(t))
	for ending := range map[string]bool{"failed": true, "cancelled": true, "indeterminate": true, "done": true} {
		outcome, kind := resultEnding("succeeded", ending)
		if ending == "done" && (outcome != "done" || kind != nil) {
			t.Fatalf("done ending=%v kind=%v", outcome, kind)
		}
		if ending == "indeterminate" && outcome != "unclear" {
			t.Fatalf("indeterminate became %v", outcome)
		}
	}
	item := joinItem(t, loop, "A")
	order := journal.Order{OperationID: item.OperationID, IdempotencyKey: loop.itemKey(item), ItemID: item.ID, ItemKey: loop.itemKey(item), PlanDigest: loop.initiative.PlanDigest, GraphRevision: loop.initiative.GraphRevision, SpecSHA256: item.SpecSHA256, ResolvedBaseDigest: "base-A", EventID: "join-order-A", WorkID: "work-A", SubmissionState: "admitted"}
	if _, err := loop.Journal().SaveOrder(context.Background(), order); err != nil {
		t.Fatal(err)
	}
	if err := loop.Journal().SetOrderState(context.Background(), order.IdempotencyKey, "admitted", "work-A"); err != nil {
		t.Fatal(err)
	}
	bad := journal.Result{ReceiptID: "join-result-A", OperationID: item.OperationID, ItemID: item.ID, WorkID: "work-A", ResultID: "result-A", Digest: "digest-A", EndState: "indeterminate", OperationState: "", EventID: "join-result-event-A"}
	if _, err := loop.Journal().SaveResult(context.Background(), bad); err != nil {
		t.Fatal(err)
	}
	facts, err := loop.facts(context.Background())
	if err != nil || len(facts) != len(loop.initiative.Items) || len(dutiesFor(t, loop, item)) != 1 {
		t.Fatalf("empty operation state became initiative failure or lost duty: err=%v facts=%d duties=%d", err, len(facts), len(dutiesFor(t, loop, item)))
	}
}
