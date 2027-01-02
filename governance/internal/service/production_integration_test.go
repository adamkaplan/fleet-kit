package service

import (
	"context"
	"errors"
	"testing"

	"example.com/acme-org/fleet-kit/governance/internal/journal"
)

type exactRunResults struct{}

func (exactRunResults) Result(_ context.Context, order journal.Order) (ResultRecord, error) {
	return ResultRecord{State: ResultStateResult, ItemID: order.ItemID, Result: journal.Result{ReceiptID: order.ItemKey + "::receipt", OperationID: order.OperationID, ItemID: order.ItemID, WorkID: order.WorkID, ResultID: order.ItemID + "::result", Digest: "digest-" + order.ItemID, EndState: "done", OperationState: "succeeded", EventID: order.ItemKey + "::result", ProofSatisfied: true}}, nil
}
func (exactRunResults) Rehydrate(_ context.Context, saved journal.Result) (ResultRecord, error) {
	return ResultRecord{State: ResultStateResult, ItemID: saved.ItemID, Result: saved}, nil
}

func integrationConfig(t *testing.T) Config {
	t.Helper()
	opts := validOptions(t)
	ini := syntheticInitiative()
	ini.InitiativeID = "initiative-" + t.Name()
	ini.PermittedItems = []string{"A"}
	setup, err := journal.Open(context.Background(), opts.DatabaseURL)
	if err != nil {
		t.Fatal(err)
	}
	defer setup.Close()
	seedSavedAuthority(t, setup, opts, ini)
	approval := fixtureApproval(opts, ini)
	if _, err := setup.SaveApproval(context.Background(), approval); err != nil {
		t.Fatal(err)
	}
	return Config{Options: opts, Initiative: ini, MaxTicks: 2, DutyAggregate: "run-" + t.Name()}
}

func TestRunUsesExactProductionItemKeyEndToEnd(t *testing.T) {
	cfg := integrationConfig(t)
	recipient := &observingRecipient{}
	_ = Run(context.Background(), cfg, Sources{Recipient: recipient, Results: exactRunResults{}, Events: &eventSequence{}})
	loop, err := NewLoopWithOptions(cfg.Options)
	if err != nil {
		t.Fatal(err)
	}
	defer loop.Close()
	if err := loop.Submit(context.Background(), cfg.Initiative); err != nil {
		t.Fatal(err)
	}
	key := loop.itemKey(cfg.Initiative.Items[0])
	order, err := loop.Journal().OrderForItemKey(context.Background(), key)
	if err != nil {
		t.Fatal(err)
	}
	if recipient.count() != 1 || order.IdempotencyKey != key || order.ItemKey != key {
		t.Fatalf("delivery=%d order key=%q item key=%q", recipient.count(), order.IdempotencyKey, order.ItemKey)
	}
	results, err := loop.Journal().Results(context.Background(), key)
	if err != nil || len(results) != 1 {
		t.Fatalf("results=%d err=%v", len(results), err)
	}
	acked, err := loop.Journal().AckCommittedAfterResult(context.Background(), cfg.DutyAggregate, "A", results[0].ReceiptID)
	if err != nil || !acked {
		t.Fatalf("exact ACK=%v err=%v", acked, err)
	}
}

func TestNewHolderAfterClaimOrderAndSend(t *testing.T) {
	cfg := integrationConfig(t)
	old := submittedLoop(t, cfg.Options)
	saveApproval(t, old, cfg.Options)
	item := joinItem(t, old, "A")
	claim := journal.Claim{ItemKey: old.itemKey(item), ItemID: "A", PlanDigest: old.initiative.PlanDigest, GraphRevision: old.initiative.GraphRevision, HolderID: cfg.Options.HolderID, HolderGen: cfg.Options.HolderGeneration, OperationID: item.OperationID, ResolvedBase: string(mustJSON(old.baseJSONFor("A")))}
	if _, err := old.store.SaveClaim(context.Background(), claim); err != nil {
		t.Fatal(err)
	}
	graph, facts, bases, evidence, err := old.inputs(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if _, err := old.tryDispatch(context.Background(), "A", graph, facts, bases, evidence); err != nil {
		t.Fatal(err)
	}
	order, err := old.store.OrderForItemKey(context.Background(), claim.ItemKey)
	if err != nil {
		t.Fatal(err)
	}
	if err := old.store.SetOrderState(context.Background(), order.IdempotencyKey, "transport_queued", "work-A"); err != nil {
		t.Fatal(err)
	}
	newOpts := cfg.Options
	newOpts.HolderID = "holder-9"
	newOpts.HolderGeneration = 9
	newOpts.ActiveHolderID = "holder-9"
	newOpts.ActiveHolderGeneration = 9
	newLoop := submittedLoop(t, newOpts)
	if err := newLoop.RecoverClaims(context.Background()); err != nil {
		t.Fatal(err)
	}
	if err := old.AuthorizeOrder(context.Background(), order, "confirmed_received"); !errors.Is(err, ErrHolderGenerationStale) {
		t.Fatalf("old authorization=%v", err)
	}
	count, err := newLoop.store.CountOrders(context.Background(), claim.ItemKey)
	if err != nil || count != 1 {
		t.Fatalf("orders=%d err=%v", count, err)
	}
}

func TestOneNamespaceLeaseCASExactActor(t *testing.T) {
	loop := submittedLoop(t, validOptions(t))
	current, err := loop.store.ReadHolderState(context.Background(), loop.opts.Namespace, loop.initiative.InitiativeID)
	if err != nil {
		t.Fatal(err)
	}
	base := journal.HolderState{Namespace: loop.opts.Namespace, HolderID: "holder-9", Generation: 9, Attested: true, LeaseExpiresEpochS: 2000, ActiveHolderID: "holder-9", ActiveGeneration: 9, ExpectedRevision: current.ExpectedRevision}
	won9, err := loop.store.SaveHolderState(context.Background(), base)
	if err != nil || !won9 {
		t.Fatalf("holder 9 CAS won=%v err=%v", won9, err)
	}
	stale := base
	stale.ExpectedRevision = current.ExpectedRevision
	stale.HolderID = loop.opts.HolderID
	stale.Generation = loop.opts.HolderGeneration
	stale.ActiveHolderID = stale.HolderID
	stale.ActiveGeneration = stale.Generation
	won8, err := loop.store.SaveHolderState(context.Background(), stale)
	if err != nil {
		t.Fatal(err)
	}
	if won8 {
		t.Fatal("stale holder 8 won after generation 9")
	}
	got, err := loop.store.ReadHolderState(context.Background(), base.Namespace, loop.initiative.InitiativeID)
	if err != nil {
		t.Fatal(err)
	}
	if got.Generation != 9 {
		t.Fatalf("lease generation=%d", got.Generation)
	}
}

func TestNewHolderAcksOlderFinalClaimExactlyOnce(t *testing.T) {
	opts := validOptions(t)
	old := submittedLoop(t, opts)
	saveApproval(t, old, opts)
	item := joinItem(t, old, "A")
	key := old.itemKey(item)
	claim := journal.Claim{ItemKey: key, ItemID: item.ID, PlanDigest: old.initiative.PlanDigest, GraphRevision: old.initiative.GraphRevision, HolderID: opts.HolderID, HolderGen: opts.HolderGeneration, OperationID: item.OperationID, ResolvedBase: string(mustJSON(old.baseJSONFor(item.ID)))}
	if _, err := old.Journal().SaveClaim(context.Background(), claim); err != nil {
		t.Fatal(err)
	}
	order := journal.Order{OperationID: item.OperationID, IdempotencyKey: key, ItemID: item.ID, ItemKey: key, PlanDigest: old.initiative.PlanDigest, GraphRevision: old.initiative.GraphRevision, SpecSHA256: item.SpecSHA256, ResolvedBaseDigest: "base-A", EventID: "order-A", SubmissionState: "admitted", WorkID: "work-A"}
	if _, err := old.Journal().SaveOrder(context.Background(), order); err != nil {
		t.Fatal(err)
	}
	if err := old.Journal().SetOrderState(context.Background(), order.IdempotencyKey, "admitted", order.WorkID); err != nil {
		t.Fatal(err)
	}
	result := journal.Result{ReceiptID: key + "::receipt", OperationID: item.OperationID, ItemID: item.ID, WorkID: order.WorkID, ResultID: "result-A", Digest: "digest-A", EndState: "done", OperationState: "succeeded", ProofSatisfied: true, EventID: key + "::result"}
	if _, err := old.Journal().SaveResult(context.Background(), result); err != nil {
		t.Fatal(err)
	}
	newOpts := opts
	newOpts.HolderID, newOpts.ActiveHolderID = "holder-9", "holder-9"
	newOpts.HolderGeneration, newOpts.ActiveHolderGeneration = 9, 9
	newLoop := submittedLoop(t, newOpts)
	for n := 0; n < 2; n++ {
		if err := newLoop.RecordAck(context.Background(), "aggregate-older-final", item.ID, result.ReceiptID); err != nil {
			t.Fatalf("ACK %d: %v", n, err)
		}
	}
	if acked, err := newLoop.Journal().AckCommittedAfterResult(context.Background(), "aggregate-older-final", item.ID, result.ReceiptID); err != nil || !acked {
		t.Fatalf("acked=%v err=%v", acked, err)
	}
}

func TestRecordAckRequiresExactLease(t *testing.T) {
	opts := validOptions(t)
	loop := submittedLoop(t, opts)
	item := joinItem(t, loop, "A")
	claim := journal.Claim{ItemKey: loop.itemKey(item), ItemID: item.ID, PlanDigest: loop.initiative.PlanDigest, GraphRevision: loop.initiative.GraphRevision, HolderID: opts.HolderID, HolderGen: opts.HolderGeneration, OperationID: item.OperationID}
	if _, err := loop.store.SaveClaim(context.Background(), claim); err != nil {
		t.Fatal(err)
	}
	saveApproval(t, loop, opts)
	lease, err := loop.store.ReadHolderState(context.Background(), opts.Namespace, loop.initiative.InitiativeID)
	if err != nil {
		t.Fatal(err)
	}
	state := journal.HolderState{Namespace: opts.Namespace, HolderID: "holder-9", Generation: 9, Attested: true, LeaseExpiresEpochS: 2000, ActiveHolderID: "holder-9", ActiveGeneration: 9, ExpectedRevision: lease.ExpectedRevision}
	if won, err := loop.store.SaveHolderState(context.Background(), state); err != nil || !won {
		t.Fatalf("lease won=%v err=%v", won, err)
	}
	if err := loop.RecordAck(context.Background(), "ack", "A", "receipt"); !errors.Is(err, ErrHolderGenerationStale) {
		t.Fatalf("ACK=%v", err)
	}
}

func TestMandateAndApprovalVersionsRemainDistinct(t *testing.T) {
	loop := submittedLoop(t, validOptions(t))
	approval := fixtureApproval(loop.opts, *loop.initiative)
	approval.GrantVersion = 2
	before := string(loop.opts.MandateInput)
	if _, err := loop.mandateInput(context.Background(), approval, loop.nowEpoch()); !errors.Is(err, &CodedError{Code: "permission_refused"}) {
		t.Fatalf("version mismatch=%v", err)
	}
	if string(loop.opts.MandateInput) != before {
		t.Fatal("mandate JSON mutated")
	}
}

func TestBadResultIsItemLocal(t *testing.T) {
	loop := submittedLoop(t, validOptions(t))
	item := joinItem(t, loop, "A")
	order := journal.Order{OperationID: item.OperationID, IdempotencyKey: loop.itemKey(item), ItemID: "A", ItemKey: loop.itemKey(item), PlanDigest: loop.initiative.PlanDigest, GraphRevision: loop.initiative.GraphRevision, SpecSHA256: item.SpecSHA256, ResolvedBaseDigest: "base-A", EventID: "order-A"}
	if _, err := loop.store.SaveOrder(context.Background(), order); err != nil {
		t.Fatal(err)
	}
	if err := loop.store.SetOrderState(context.Background(), order.IdempotencyKey, "admitted", "work-A"); err != nil {
		t.Fatal(err)
	}
	if _, err := loop.store.SaveResult(context.Background(), journal.Result{ReceiptID: "bad-A", OperationID: item.OperationID, ItemID: "A", WorkID: "work-A", ResultID: "result-A", Digest: "digest-A", EndState: "indeterminate", EventID: "bad"}); err != nil {
		t.Fatal(err)
	}
	facts, err := loop.facts(context.Background())
	if err != nil || len(facts) != len(loop.initiative.Items) {
		t.Fatalf("facts=%d err=%v", len(facts), err)
	}
}

func TestWholeInitiativeEventScopeBlocksAll(t *testing.T) {
	loop := submittedLoop(t, validOptions(t))
	opts := loop.opts
	e := DecisionEvent{EventID: "whole", InitiativeID: loop.initiative.InitiativeID, Source: "permission", Sequence: 1, ContentDigest: "whole", Answer: "withdrawn", Kind: "permission_withdrawal", Scope: EventScopeInitiative, MandateID: opts.MandateID, GrantVersion: opts.GrantVersion}
	if _, err := loop.ApplyEvent(context.Background(), e); err != nil {
		t.Fatal(err)
	}
	saveApproval(t, loop, opts)
	if result := loop.Tick(context.Background()); result.Decisions["A"] != "" || result.Decisions["C"] != "" {
		t.Fatal("whole event did not block all items")
	}
}

func TestTypedLeaseErrorsAndAEventGapCStarts(t *testing.T) {
	cfg := integrationConfig(t)
	cfg.Initiative.PermittedItems = []string{"A", "C"}
	cfg.MaxTicks = 1
	events := &eventSequence{events: []DecisionEvent{{EventID: "gap-A", InitiativeID: cfg.Initiative.InitiativeID, Source: "choice", Sequence: 2, ContentDigest: "gap-A", Answer: "wait", Kind: "choice", ItemID: "A"}}}
	recipient := &observingRecipient{}
	_ = Run(context.Background(), cfg, Sources{Recipient: recipient, Results: &observingResults{running: true}, Events: events})
	loop, err := NewLoopWithOptions(cfg.Options)
	if err != nil {
		t.Fatal(err)
	}
	defer loop.Close()
	if err := loop.Submit(context.Background(), cfg.Initiative); err != nil {
		t.Fatal(err)
	}
	keyC := loop.itemKey(cfg.Initiative.Items[2])
	keyA := loop.itemKey(cfg.Initiative.Items[0])
	if n, _ := loop.store.CountOrders(context.Background(), keyA); n != 0 {
		t.Fatalf("A orders=%d", n)
	}
	if n, _ := loop.store.CountOrders(context.Background(), keyC); n != 1 {
		t.Fatalf("C orders=%d", n)
	}
}
