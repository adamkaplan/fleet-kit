package service

import (
	"context"
	"encoding/json"
	"errors"
	"os/exec"
	"strings"
	"sync"
	"testing"
	"time"

	"example.com/acme-org/fleet-kit/governance/internal/journal"
)

func submittedLoop(t *testing.T, opts Options) *Loop {
	t.Helper()
	loop, err := NewLoopWithOptions(opts)
	if err != nil {
		t.Fatal(err)
	}
	if err := loop.Submit(context.Background(), syntheticInitiative()); err != nil {
		t.Fatal(err)
	}
	seedSavedAuthority(t, loop.Journal(), opts, syntheticInitiative())
	t.Cleanup(func() { _ = loop.Close() })
	return loop
}
func seedSavedAuthority(t *testing.T, store *journal.Store, opts Options, initiative Initiative) {
	t.Helper()
	state := journal.HolderState{Namespace: opts.Namespace, HolderID: opts.HolderID, Generation: opts.HolderGeneration, Attested: opts.HolderAttested, LeaseExpiresEpochS: opts.HolderLeaseExpiresEpochS, ActiveHolderID: opts.ActiveHolderID, ActiveGeneration: opts.ActiveHolderGeneration}
	if existing, err := store.ReadHolderState(context.Background(), opts.Namespace, initiative.InitiativeID); err == nil {
		state.ExpectedRevision = existing.ExpectedRevision
	}
	if _, err := store.SaveHolderState(context.Background(), state); err != nil {
		t.Fatal(err)
	}
	if _, err := store.SaveMandate(context.Background(), journal.Mandate{MandateID: opts.MandateID, GrantVersion: opts.GrantVersion, Record: opts.MandateInput}); err != nil {
		t.Fatal(err)
	}
}
func saveApproval(t *testing.T, loop *Loop, opts Options) journal.Approval {
	t.Helper()
	a := fixtureApproval(opts, syntheticInitiative())
	if _, err := loop.Journal().SaveApproval(context.Background(), a); err != nil {
		t.Fatal(err)
	}
	return a
}
func dutiesFor(t *testing.T, loop *Loop, item Item) []journal.Duty {
	t.Helper()
	aggregate := loop.opts.Namespace + "::run-duty::" + loop.idempotencyKey(item)
	_, duties, err := loop.Journal().ReadProjection(context.Background(), aggregate)
	if err != nil {
		t.Fatal(err)
	}
	return duties
}

func TestSelfApprovalCannotCreateOrder(t *testing.T) {
	opts := validOptions(t)
	loop := submittedLoop(t, opts)
	for i := 0; i < 3; i++ {
		result := loop.Tick(context.Background())
		if result.Decisions["A"] != "" {
			t.Fatal("missing approval emitted an order")
		}
		if len(result.Errors) == 0 {
			t.Fatal("missing approval was not visible as an error")
		}
	}
	if got := loop.OrderCount(); got != 0 {
		t.Fatalf("orders=%d", got)
	}
	item, _ := loop.item("A")
	if len(dutiesFor(t, loop, item)) != 1 {
		t.Fatal("missing approval did not create exactly one visible duty")
	}
	if _, err := loop.Journal().ReadApproval(context.Background(), fixtureApproval(opts, syntheticInitiative()).ApprovalKey); !errors.Is(err, journal.ErrApprovalNotFound) {
		t.Fatalf("dispatch saved an approval: %v", err)
	}
}
func TestApprovalReadErrorCreatesDutyNoOrder(t *testing.T) {
	opts := validOptions(t)
	loop := submittedLoop(t, opts)
	if err := execPSQL(t, opts.DatabaseURL, `DROP TABLE governance_approvals`); err != nil {
		t.Fatal(err)
	}
	result := loop.Tick(context.Background())
	if loop.OrderCount() != 0 {
		t.Fatal("approval DB error emitted an order")
	}
	if len(result.Errors) == 0 {
		t.Fatal("approval DB error was swallowed")
	}
	item, _ := loop.item("A")
	if got := len(dutiesFor(t, loop, item)); got != 1 {
		t.Fatalf("duties=%d", got)
	}
}
func TestApprovalSavedByTrustedSourceDispatchesOnce(t *testing.T) {
	opts := validOptions(t)
	loop := submittedLoop(t, opts)
	saveApproval(t, loop, opts)
	_ = loop.Tick(context.Background())
	_ = loop.Tick(context.Background())
	item, _ := loop.item("A")
	got, err := loop.Journal().CountOrders(context.Background(), loop.idempotencyKey(item))
	if err != nil {
		t.Fatal(err)
	}
	if got != 1 {
		t.Fatalf("durable A orders=%d", got)
	}
}

func TestClockExpiryStopsDispatch(t *testing.T) {
	now := time.Unix(1990, 0)
	opts := validOptions(t)
	opts.Clock = func() time.Time { return now }
	loop := submittedLoop(t, opts)
	saveApproval(t, loop, opts)
	if result := loop.Tick(context.Background()); result.Errors != nil {
		t.Fatal(result.Errors)
	}
	before := loop.OrderCount()
	now = time.Unix(2001, 0)
	result := loop.Tick(context.Background())
	if before < 1 || loop.OrderCount() != before {
		t.Fatalf("orders before=%d after=%d errors=%v", before, loop.OrderCount(), result.Errors)
	}
}

func TestHolderChangeFencesOnlyOldGenerationAndRestartRehydrates(t *testing.T) {
	opts := validOptions(t)
	old := submittedLoop(t, opts)
	saveApproval(t, old, opts)
	event := DecisionEvent{EventID: "holder-change-9", InitiativeID: old.initiative.InitiativeID, Source: "holder", Sequence: 1, ContentDigest: "holder-9", Answer: "held", Kind: "holder_change", ItemID: "A", HolderID: "holder-next", HolderGeneration: 9, PreviousHolderID: opts.HolderID, PreviousHolderGeneration: opts.HolderGeneration}
	if _, err := old.ApplyEvent(context.Background(), event); err != nil {
		t.Fatal(err)
	}
	_ = old.Tick(context.Background())
	if got, err := old.Journal().CountOrdersForItem(context.Background(), "A"); err != nil || got != 0 {
		t.Fatalf("old holder dispatched A: orders=%d err=%v", got, err)
	}
	opts.HolderID = "holder-next"
	opts.HolderGeneration = 9
	opts.ActiveHolderID = "holder-next"
	opts.ActiveHolderGeneration = 9
	opts.Namespace += "-new-holder"
	newer := submittedLoop(t, opts)
	saveApproval(t, newer, opts)
	if result := newer.Tick(context.Background()); len(result.Errors) > 0 {
		t.Fatalf("new holder errors=%v", result.Errors)
	}
	if n, err := newer.Journal().CountOrdersForItem(context.Background(), "A"); err != nil || n != 1 {
		t.Fatalf("new holder A orders=%d err=%v", n, err)
	}
}
func TestNewGrantReenablesItemWithoutGlobalUnfence(t *testing.T) {
	opts := validOptions(t)
	loop := submittedLoop(t, opts)
	event := DecisionEvent{EventID: "withdraw-grant-1", InitiativeID: loop.initiative.InitiativeID, Source: "permission", Sequence: 1, ContentDigest: "grant-1", Answer: "held", Kind: "permission_withdrawal", ItemID: "A", MandateID: opts.MandateID, GrantVersion: 1}
	if _, err := loop.ApplyEvent(context.Background(), event); err != nil {
		t.Fatal(err)
	}
	loop.mu.Lock()
	loop.opts.GrantVersion = 2
	loop.opts.MandateInput = mandateWithGrant(2)
	loop.mu.Unlock()
	approval := fixtureApproval(opts, syntheticInitiative())
	approval.GrantVersion = 2
	approval.ApprovalKey = opts.Namespace + "::approval::2"
	if _, err := loop.Journal().SaveApproval(context.Background(), approval); err != nil {
		t.Fatal(err)
	}
	if _, err := loop.Journal().SaveMandate(context.Background(), journal.Mandate{MandateID: loop.opts.MandateID, GrantVersion: 2, Record: mandateWithGrant(2)}); err != nil {
		t.Fatal(err)
	}
	loop.mu.Lock()
	loop.opts.ApprovalKey = approval.ApprovalKey
	loop.mu.Unlock()
	result := loop.Tick(context.Background())
	item, _ := loop.item("A")
	count, err := loop.Journal().CountOrders(context.Background(), loop.idempotencyKey(item))
	if err != nil || count != 1 || len(result.Errors) > 0 {
		t.Fatalf("new grant A orders=%d errors=%v", count, append(result.Errors, err))
	}
}

func TestMissingInitiativeIDRefusesEventAndRun(t *testing.T) {
	opts := validOptions(t)
	loop, err := NewLoopWithOptions(opts)
	if err != nil {
		t.Fatal(err)
	}
	defer loop.Close()
	i := syntheticInitiative()
	i.InitiativeID = ""
	if err := loop.Submit(context.Background(), i); err == nil {
		t.Fatal("Submit accepted empty initiative id")
	}
	if err := Run(context.Background(), Config{Options: opts, Initiative: i, MaxTicks: 1}, Sources{}); err == nil || !strings.Contains(err.Error(), "initiative") {
		t.Fatalf("Run error=%v", err)
	}
	if _, err := loop.ApplyEvent(context.Background(), DecisionEvent{}); err == nil {
		t.Fatal("event with no initiative accepted")
	}
}

func TestGraphFactsClaimsFailuresBasesComeFromSavedRecords(t *testing.T) {
	opts := validOptions(t)
	i := syntheticInitiative()
	i.Items[0].Priority = 17
	i.Edges = nil
	opts.InitialBases["A"] = ResolvedBase{Tip: "tip-from-record", Repository: i.Items[0].Repository, BaseRef: i.Items[0].RequiredBaseRef, OperationID: i.Items[0].OperationID, SpecSHA256: i.Items[0].SpecSHA256}
	loop, err := NewLoopWithOptions(opts)
	if err != nil {
		t.Fatal(err)
	}
	if err := loop.Submit(context.Background(), i); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = loop.Close() })
	graph := loop.graph()
	items := graph["items"].([]any)
	first := items[0].(map[string]any)
	if first["priority"] != 17 || len(graph["edges"].([]any)) != 0 {
		t.Fatal("graph used a constant instead of the saved graph")
	}
	result := journal.Result{ReceiptID: t.Name(), OperationID: "operation-A", ItemID: "A", WorkID: "saved-work-A", ResultID: "saved-result-A", Digest: "saved-digest-A", EndState: "done", OperationState: "succeeded", ProofSatisfied: true, EventID: t.Name() + "-event"}
	order := journal.Order{OperationID: result.OperationID, IdempotencyKey: loop.itemKey(i.Items[0]), ItemID: result.ItemID, ItemKey: loop.itemKey(i.Items[0]), PlanDigest: i.PlanDigest, GraphRevision: i.GraphRevision, SpecSHA256: i.Items[0].SpecSHA256, ResolvedBaseDigest: "saved-base", EventID: "saved-order"}
	if _, err := loop.Journal().SaveOrder(context.Background(), order); err != nil {
		t.Fatal(err)
	}
	if err := loop.Journal().SetOrderState(context.Background(), order.IdempotencyKey, "admitted", result.WorkID); err != nil {
		t.Fatal(err)
	}
	if _, err := loop.Journal().SaveResult(context.Background(), result); err != nil {
		t.Fatal(err)
	}
	facts, err := loop.facts(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	saved, ok := facts[0].(map[string]any)["operation_results"].([]any)[0].(map[string]any)
	if !ok || saved["work_id"] != "saved-work-A" || saved["result_id"] != "saved-result-A" {
		t.Fatalf("facts=%v", saved)
	}
	claim := journal.Claim{ItemKey: loop.itemKey(i.Items[0]), ItemID: "A", PlanDigest: i.PlanDigest, GraphRevision: i.GraphRevision, HolderID: opts.HolderID, HolderGen: opts.HolderGeneration, OperationID: "operation-A", ResolvedBase: string(mustJSON(loop.baseJSONFor("A")))}
	if _, err := loop.Journal().SaveClaim(context.Background(), claim); err != nil {
		t.Fatal(err)
	}
	claims, err := loop.Journal().Claims(context.Background())
	if err != nil || len(claims) != 1 || claims[0] != claim {
		t.Fatalf("claims=%+v err=%v", claims, err)
	}
	failure := journal.OperationFailure{EventID: t.Name() + "-failure", StreamKey: t.Name() + "-operation", OperationAssignment: i.Items[0].Operation.Assignment, OperationItem: "A", ItemRevision: i.Items[0].Revision, Role: i.Items[0].Operation.Role, RunningNumber: 1, Cause: "saved-cause", CheckOrRule: "saved-rule", FailingTarget: "saved-target", EvidenceDigest: "saved-evidence"}
	if _, err := loop.Journal().SaveOperationFailure(context.Background(), failure); err != nil {
		t.Fatal(err)
	}
	failures, err := loop.Journal().OperationFailures(context.Background(), failure.OperationAssignment, failure.OperationItem, failure.ItemRevision, failure.Role)
	if err != nil || len(failures) != 1 || failures[0].EvidenceDigest != "saved-evidence" {
		t.Fatalf("failures=%+v err=%v", failures, err)
	}
	if loop.baseJSONFor("A")["tip"] != "tip-from-record" {
		t.Fatal("base was replaced by a constant")
	}
}
func TestIdempotencyKeyChangesOnlyWhenRevisionChanges(t *testing.T) {
	opts := validOptions(t)
	loop := submittedLoop(t, opts)
	item := loop.initiative.Items[0]
	same := loop.idempotencyKey(item)
	changed := item
	changed.Revision = "revision-2"
	if same == loop.idempotencyKey(changed) {
		t.Fatal("new item revision reused an idempotency key")
	}
	if loop.idempotencyKey(item) != same {
		t.Fatal("same exact work changed key")
	}
}

func TestTickPropagatesKernelDatabaseErrorsAndRecoverClaimsIsSerialized(t *testing.T) {
	opts := validOptions(t)
	loop := submittedLoop(t, opts)
	if err := loop.kernel.Close(); err != nil {
		t.Fatal(err)
	}
	if result := loop.Tick(context.Background()); len(result.Errors) == 0 {
		t.Fatal("kernel error did not reach TickResult.Errors")
	}
	opts2 := validOptions(t)
	loop2 := submittedLoop(t, opts2)
	saveApproval(t, loop2, opts2)
	item, _ := loop2.item("A")
	claim := journal.Claim{ItemKey: loop2.itemKey(item), ItemID: item.ID, PlanDigest: loop2.initiative.PlanDigest, GraphRevision: loop2.initiative.GraphRevision, HolderID: opts2.HolderID, HolderGen: opts2.HolderGeneration, OperationID: item.OperationID, ResolvedBase: string(mustJSON(loop2.baseJSONFor(item.ID)))}
	if _, err := loop2.Journal().SaveClaim(context.Background(), claim); err != nil {
		t.Fatal(err)
	}
	var wg sync.WaitGroup
	start := make(chan struct{})
	for i := 0; i < 4; i++ {
		for _, fn := range []func(){func() { _ = loop2.Tick(context.Background()) }, func() { _ = loop2.RecoverClaims(context.Background()) }} {
			wg.Add(1)
			go func(f func()) { defer wg.Done(); <-start; f() }(fn)
		}
	}
	close(start)
	wg.Wait()
	count, err := loop2.Journal().CountOrders(context.Background(), loop2.idempotencyKey(item))
	if err != nil || count > 1 {
		t.Fatalf("concurrent count=%d err=%v", count, err)
	}
}

func execPSQL(t *testing.T, dsn, sql string) error {
	t.Helper()
	cmd := exec.Command("psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-c", sql)
	out, err := cmd.CombinedOutput()
	if err != nil {
		return errors.New(string(out) + ": " + err.Error())
	}
	return nil
}

func mandateWithGrant(grant int64) json.RawMessage {
	var v map[string]any
	_ = json.Unmarshal(mandateFixture(), &v)
	v["grant_version"] = grant
	for _, raw := range v["events"].([]any) {
		record := raw.(map[string]any)["record"].(map[string]any)
		record["grant_version"] = grant
	}
	return mustJSON(v)
}
