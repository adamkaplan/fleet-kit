package service

import (
	"context"
	"errors"
	"os/exec"
	"strings"
	"sync"
	"testing"

	"example.com/acme-org/fleet-kit/governance/internal/journal"
)

type afterSaveEvent struct {
	event DecisionEvent
	mu    sync.Mutex
	err   error
	n     int
}

func (h *afterSaveEvent) Reach(point string, loop *Loop) {
	if point != "after_result_saved_before_ack" {
		return
	}
	h.mu.Lock()
	defer h.mu.Unlock()
	h.n++
	_, h.err = loop.ApplyEvent(context.Background(), h.event)
}

func TestSavedUnackedResultRetriesSameProcess(t *testing.T) {
	cfg := group2Run(t)
	loop, err := NewLoopWithOptions(cfg.Options)
	if err != nil {
		t.Fatal(err)
	}
	defer loop.Close()
	if err := loop.Submit(context.Background(), cfg.Initiative); err != nil {
		t.Fatal(err)
	}
	key := cfg.Options.Namespace + "::idempotency-A"
	order := journal.Order{OperationID: "operation-A", IdempotencyKey: key, ItemID: "A", ItemKey: initiativeItemKeys(cfg)[0], PlanDigest: cfg.Initiative.PlanDigest, GraphRevision: cfg.Initiative.GraphRevision, SpecSHA256: cfg.Initiative.Items[0].SpecSHA256, ResolvedBaseDigest: "base", EventID: "order-A", SubmissionState: "admitted", WorkID: "work-A"}
	if _, err := loop.Journal().SaveClaim(context.Background(), journal.Claim{ItemKey: order.ItemKey, ItemID: order.ItemID, PlanDigest: order.PlanDigest, GraphRevision: order.GraphRevision, HolderID: cfg.Options.HolderID, HolderGen: cfg.Options.HolderGeneration, OperationID: order.OperationID, ResolvedBase: string(mustJSON(loop.baseJSONFor("A")))}); err != nil {
		t.Fatal(err)
	}
	if _, err := loop.Journal().SaveOrder(context.Background(), order); err != nil {
		t.Fatal(err)
	}
	if err := loop.Journal().SetOrderState(context.Background(), order.IdempotencyKey, "admitted", order.WorkID); err != nil {
		t.Fatal(err)
	}
	result := journal.Result{ReceiptID: key + "::receipt", OperationID: order.OperationID, ItemID: "A", WorkID: order.WorkID, ResultID: "result-A", Digest: "digest", EndState: "done", EventID: "event-A"}
	if _, err := loop.Journal().SaveResult(context.Background(), result); err != nil {
		t.Fatal(err)
	}
	source := &endingResults{ending: map[string]string{"A": "done"}}
	blocked := BlockedScope{"A": true}
	if err := reconcileUnackedResults(context.Background(), cfg, loop, loop.Journal(), source, blocked); err != nil {
		t.Fatal(err)
	}
	if ack, err := loop.Journal().AckCommittedAfterResult(context.Background(), cfg.DutyAggregate, "A", result.ReceiptID); err != nil || ack {
		t.Fatalf("blocked ACK=%v err=%v", ack, err)
	}
	if err := reconcileUnackedResults(context.Background(), cfg, loop, loop.Journal(), source, nil); err != nil {
		t.Fatal(err)
	}
	if ack, err := loop.Journal().AckCommittedAfterResult(context.Background(), cfg.DutyAggregate, "A", result.ReceiptID); err != nil || !ack {
		t.Fatalf("released ACK=%v err=%v", ack, err)
	}
}

func TestRestartContinuesPastFencedResult(t *testing.T) {
	cfg := group2Run(t)
	loop, err := NewLoopWithOptions(cfg.Options)
	if err != nil {
		t.Fatal(err)
	}
	defer loop.Close()
	if err := loop.Submit(context.Background(), cfg.Initiative); err != nil {
		t.Fatal(err)
	}
	for n, item := range []string{"A", "C"} {
		i := n
		if item == "C" {
			i = 2
		}
		key := cfg.Options.Namespace + "::idempotency-" + item
		order := journal.Order{OperationID: "operation-" + item, IdempotencyKey: key, ItemID: item, ItemKey: initiativeItemKeys(cfg)[i], PlanDigest: cfg.Initiative.PlanDigest, GraphRevision: cfg.Initiative.GraphRevision, SpecSHA256: cfg.Initiative.Items[i].SpecSHA256, ResolvedBaseDigest: "base", EventID: "order-" + item, SubmissionState: "admitted", WorkID: "work-" + item}
		if _, err := loop.Journal().SaveClaim(context.Background(), journal.Claim{ItemKey: order.ItemKey, ItemID: order.ItemID, PlanDigest: order.PlanDigest, GraphRevision: order.GraphRevision, HolderID: cfg.Options.HolderID, HolderGen: cfg.Options.HolderGeneration, OperationID: order.OperationID, ResolvedBase: string(mustJSON(loop.baseJSONFor(item)))}); err != nil {
			t.Fatal(err)
		}
		if _, err := loop.Journal().SaveOrder(context.Background(), order); err != nil {
			t.Fatal(err)
		}
		if err := loop.Journal().SetOrderState(context.Background(), order.IdempotencyKey, "admitted", order.WorkID); err != nil {
			t.Fatal(err)
		}
		if _, err := loop.Journal().SaveResult(context.Background(), journal.Result{ReceiptID: key + "::receipt", OperationID: order.OperationID, ItemID: item, WorkID: order.WorkID, ResultID: "result-" + item, Digest: "digest", EndState: "done", EventID: "event-" + item}); err != nil {
			t.Fatal(err)
		}
	}
	trigger := `CREATE FUNCTION fail_ack_a() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.item_id='A' THEN RAISE EXCEPTION 'injected A ACK fence'; END IF; RETURN NEW; END $$; CREATE TRIGGER fail_ack_a BEFORE INSERT ON governance_receipt_acks FOR EACH ROW EXECUTE FUNCTION fail_ack_a();`
	cmd := exec.Command("psql", cfg.Options.DatabaseURL, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-c", trigger)
	if out, err := cmd.CombinedOutput(); err != nil {
		t.Fatalf("trigger: %v: %s", err, out)
	}
	defer func() {
		_ = exec.Command("psql", cfg.Options.DatabaseURL, "-X", "-q", "-c", `DROP TRIGGER IF EXISTS fail_ack_a ON governance_receipt_acks; DROP FUNCTION IF EXISTS fail_ack_a();`).Run()
	}()
	if err := rehydrateResults(context.Background(), loop, loop.Journal(), &endingResults{ending: map[string]string{"A": "done", "C": "done"}}); err != nil {
		t.Fatal(err)
	}
	if err := reconcileUnackedResults(context.Background(), cfg, loop, loop.Journal(), &endingResults{ending: map[string]string{"A": "done", "C": "done"}}, nil); err == nil {
		t.Fatal("A ACK failure was not returned")
	}
	if ack, err := loop.Journal().AckCommittedAfterResult(context.Background(), cfg.DutyAggregate, "C", cfg.Options.Namespace+"::idempotency-C::receipt"); err != nil || !ack {
		t.Fatalf("C continued ACK=%v err=%v", ack, err)
	}
}

func TestWholeInitiativeAndKnownEventBlocking(t *testing.T) {
	cfg := group2Run(t)
	loop, err := NewLoopWithOptions(cfg.Options)
	if err != nil {
		t.Fatal(err)
	}
	defer loop.Close()
	if err := loop.Submit(context.Background(), cfg.Initiative); err != nil {
		t.Fatal(err)
	}
	whole := eventSequence{events: []DecisionEvent{{EventID: "whole", InitiativeID: cfg.Initiative.InitiativeID, Source: "permission", Sequence: 1, ContentDigest: "whole", Kind: "permission_withdrawal", Scope: EventScopeInitiative, MandateID: cfg.Options.MandateID, GrantVersion: cfg.Options.GrantVersion, Answer: "withdrawn"}}}
	blocked, err := readEvents(context.Background(), cfg, loop, &whole)
	if err != nil || !blocked.Blocks("A") || !blocked.Blocks("C") {
		t.Fatalf("whole blocked=%v err=%v", blocked, err)
	}

	cfgKnown := group2Run(t)
	cfgKnown.Initiative.InitiativeID += "-known"
	loopKnown, err := NewLoopWithOptions(cfgKnown.Options)
	if err != nil {
		t.Fatal(err)
	}
	defer loopKnown.Close()
	if err := loopKnown.Submit(context.Background(), cfgKnown.Initiative); err != nil {
		t.Fatal(err)
	}
	known := eventSequence{events: []DecisionEvent{{EventID: "known-b", InitiativeID: cfgKnown.Initiative.InitiativeID, Source: "permission", Sequence: 1, ContentDigest: "known-b", Kind: "permission_withdrawal", Scope: EventScopeItem, ItemID: "B", MandateID: cfgKnown.Options.MandateID, GrantVersion: cfgKnown.Options.GrantVersion, Answer: "withdrawn"}}}
	blocked, err = readEvents(context.Background(), cfgKnown, loopKnown, &known)
	if err != nil || !blocked.Blocks("B") || blocked.Blocks("A") || blocked.Blocks("C") {
		t.Fatalf("known blocked=%v err=%v", blocked, err)
	}
}

func TestReadEventsProcessesAllErrors(t *testing.T) {
	cfg := group2Run(t)
	loop, err := NewLoopWithOptions(cfg.Options)
	if err != nil {
		t.Fatal(err)
	}
	defer loop.Close()
	if err := loop.Submit(context.Background(), cfg.Initiative); err != nil {
		t.Fatal(err)
	}
	source := eventSequence{events: []DecisionEvent{
		{EventID: "foreign", InitiativeID: cfg.Initiative.InitiativeID + "-foreign", Source: "permission", Sequence: 1, ContentDigest: "foreign", Kind: "permission_withdrawal", ItemID: "A"},
		{EventID: "withdraw-c", InitiativeID: cfg.Initiative.InitiativeID, Source: "permission", Sequence: 1, ContentDigest: "withdraw-c", Kind: "permission_withdrawal", ItemID: "C", Answer: "withdrawn"},
	}}
	blocked, err := readEvents(context.Background(), cfg, loop, &source)
	if err == nil || !strings.Contains(err.Error(), "belongs to initiative") {
		t.Fatalf("error=%v", err)
	}
	if !blocked.Blocks("A") || !blocked.Blocks("C") {
		t.Fatalf("later C was not applied, blocked=%v", blocked)
	}
}

func TestRunHolderEventAfterResultSaveBlocksAck(t *testing.T) {
	cfg := group2Run(t)
	cfg.MaxTicks = 2
	event := DecisionEvent{EventID: "holder-after-save", InitiativeID: cfg.Initiative.InitiativeID, Source: "holder", Sequence: 1, ContentDigest: "holder-after-save", Answer: "holder-new", Kind: "holder_change", ItemID: "A", HolderID: "holder-next", HolderGeneration: cfg.Options.HolderGeneration + 1, PreviousHolderID: cfg.Options.HolderID, PreviousHolderGeneration: cfg.Options.HolderGeneration}
	hook := &afterSaveEvent{event: event}
	results := &observingResults{ending: "done"}
	if err := Run(context.Background(), cfg, Sources{Recipient: &observingRecipient{}, Results: results, Events: &eventSequence{}, CrashHook: hook}); err == nil {
		t.Fatal("fenced ACK unexpectedly completed")
	}
	if hook.err != nil {
		t.Fatalf("apply after-save event: %v", hook.err)
	}
	store, err := journal.Open(context.Background(), cfg.Options.DatabaseURL)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	acked, err := store.AckCommittedAfterResult(context.Background(), cfg.DutyAggregate, "A", cfg.Options.Namespace+"::idempotency-A::receipt")
	if err != nil {
		t.Fatal(err)
	}
	if acked {
		t.Fatal("old holder ACK was committed")
	}
	count, err := store.ResultSaveCount(context.Background(), cfg.DutyAggregate, "A")
	if err != nil || count != 1 {
		t.Fatalf("saved A=%d err=%v", count, err)
	}
	// The ACK boundary creates one visible duty under the exact order/receipt key.
	workKey := initiativeItemKeys(cfg)[0]
	_, duties, err := store.ReadProjection(context.Background(), cfg.Options.Namespace+"::run-duty::"+workKey+"::"+workKey+"::receipt")
	if err != nil {
		t.Fatal(err)
	}
	if len(duties) != 1 {
		t.Fatalf("visible ACK duties=%d", len(duties))
	}
}

func TestFailedAndCancelledResultsOpenExactDutiesAndContinue(t *testing.T) {
	cfg := group2Run(t)
	cfg.MaxTicks = 4
	results := &endingResults{ending: map[string]string{"A": "failed", "C": "cancelled"}}
	if err := Run(context.Background(), cfg, Sources{Recipient: &observingRecipient{}, Results: results, Events: &eventSequence{}}); err == nil {
		t.Fatal("failed/cancelled initiative completed")
	}
	store, err := journal.Open(context.Background(), cfg.Options.DatabaseURL)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	for _, tc := range []struct{ id, state string }{{"A", "failed"}, {"C", "cancelled"}} {
		keys := initiativeItemKeys(cfg)
		key := keys[0]
		if tc.id == "C" {
			key = keys[2]
		}
		stable := key + "::operation-" + tc.id + "::" + tc.state + "::" + tc.id + "::result::" + key + "::receipt"
		_, duties, err := store.ReadProjection(context.Background(), cfg.Options.Namespace+"::run-duty::"+stable)
		if err != nil || len(duties) != 1 {
			t.Fatalf("%s duties=%v err=%v stable=%s", tc.id, duties, err, stable)
		}
		if duties[0].OperationID != "operation-"+tc.id || duties[0].Kind != "result_"+tc.state {
			t.Fatalf("%s duty=%+v", tc.id, duties[0])
		}
	}
	if results.count() < 2 {
		t.Fatalf("terminal items did not continue: reads=%d", results.count())
	}
}

type endingResults struct {
	mu     sync.Mutex
	ending map[string]string
	reads  int
}

func (r *endingResults) Result(_ context.Context, order journal.Order) (ResultRecord, error) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.reads++
	end := r.ending[order.ItemID]
	if end == "" {
		end = "done"
	}
	result := journal.Result{ReceiptID: order.IdempotencyKey + "::receipt", OperationID: order.OperationID, ItemID: order.ItemID, WorkID: order.WorkID, ResultID: order.ItemID + "::result", Digest: "digest", EndState: end, ProofSatisfied: end == "done", EventID: order.IdempotencyKey + "::result-event"}
	return ResultRecord{State: ResultStateResult, Result: result, ItemID: order.ItemID}, nil
}
func (r *endingResults) Rehydrate(_ context.Context, saved journal.Result) (ResultRecord, error) {
	return ResultRecord{Result: saved, ItemID: saved.ItemID}, nil
}
func (r *endingResults) count() int { r.mu.Lock(); defer r.mu.Unlock(); return r.reads }

func TestFileRunningResultIsNormalPoll(t *testing.T) {
	cfg := group2Run(t)
	cfg.MaxTicks = 4
	results := &observingResults{running: true}
	if err := Run(context.Background(), cfg, Sources{Recipient: &observingRecipient{}, Results: results, Events: &eventSequence{}}); err == nil {
		t.Fatal("running-only bounded run unexpectedly completed")
	}
	if results.count() == 0 {
		t.Fatal("readable running source was not polled")
	}
}

func TestRunRequiresEventSource(t *testing.T) {
	cfg := group2Run(t)
	err := Run(context.Background(), cfg, Sources{Recipient: &observingRecipient{}, Results: &observingResults{}})
	if err == nil || !strings.Contains(err.Error(), "event source is required") {
		t.Fatalf("err=%v", err)
	}
}

func TestRunReportsErrorsWithoutGrowing(t *testing.T) {
	cfg := group2Run(t)
	cfg.MaxTicks = 3
	var reports int
	cfg.ErrorReporter = func(error) { reports++ }
	lastErr := errors.New("stable source failure")
	err := Run(context.Background(), cfg, Sources{Recipient: &observingRecipient{}, Results: &observingResults{}, Events: errorEvents{err: lastErr}})
	if err == nil {
		t.Fatal("missing bounded error")
	}
	if reports != 1 {
		t.Fatalf("same error reports=%d, want one bounded report", reports)
	}
}

type errorEvents struct{ err error }

func (e errorEvents) Events(context.Context, Initiative) ([]DecisionEvent, error) { return nil, e.err }

func TestRunRejectsNonPositiveProductionPoll(t *testing.T) {
	cfg := group2Run(t)
	cfg.MaxTicks = 0
	cfg.PollInterval = 0
	if err := Run(context.Background(), cfg, Sources{Recipient: &observingRecipient{}, Results: &observingResults{}, Events: &eventSequence{}}); err == nil || !strings.Contains(err.Error(), "positive poll") {
		t.Fatalf("err=%v", err)
	}
}

type delayedEventAndResults struct {
	mu    sync.Mutex
	calls int
}

func (s *delayedEventAndResults) Result(_ context.Context, o journal.Order) (ResultRecord, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.calls++
	if s.calls == 1 {
		return ResultRecord{State: ResultStateRunning, ItemID: o.ItemID}, nil
	}
	result := journal.Result{ReceiptID: o.IdempotencyKey + "::receipt", OperationID: o.OperationID, ItemID: o.ItemID, WorkID: o.WorkID, ResultID: o.ItemID + "::result", Digest: "digest", EndState: "done", ProofSatisfied: true, EventID: o.IdempotencyKey + "::result-event"}
	return ResultRecord{Result: result, ItemID: o.ItemID}, nil
}
func (s *delayedEventAndResults) Rehydrate(_ context.Context, r journal.Result) (ResultRecord, error) {
	return ResultRecord{Result: r, ItemID: r.ItemID}, nil
}

type secondReadWaiting struct {
	reads int
	event DecisionEvent
}

func (s *secondReadWaiting) Events(context.Context, Initiative) ([]DecisionEvent, error) {
	s.reads++
	if s.reads >= 2 {
		return []DecisionEvent{s.event}, nil
	}
	return nil, nil
}

func TestWaitingEventDoesNotBlockResultSave(t *testing.T) {
	cfg := group2Run(t)
	cfg.MaxTicks = 3
	events := &secondReadWaiting{event: DecisionEvent{EventID: "gap-2", InitiativeID: cfg.Initiative.InitiativeID, Source: "permission", Sequence: 2, ContentDigest: "gap-2", Answer: "held", Kind: "permission_withdrawal", ItemID: "A", MandateID: cfg.Options.MandateID, GrantVersion: cfg.Options.GrantVersion}}
	results := &delayedEventAndResults{}
	if err := Run(context.Background(), cfg, Sources{Recipient: &observingRecipient{}, Results: results, Events: events}); err == nil {
		t.Fatal("waiting run completed")
	} else {
		t.Logf("bounded run: %v event_reads=%d result_calls=%d", err, events.reads, results.calls)
	}
	store, err := journal.Open(context.Background(), cfg.Options.DatabaseURL)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	count, err := store.ResultSaveCount(context.Background(), cfg.DutyAggregate, "A")
	if err != nil || count != 1 {
		t.Fatalf("A saves=%d err=%v", count, err)
	}
	if ack, err := store.AckCommittedAfterResult(context.Background(), cfg.DutyAggregate, "A", cfg.Options.Namespace+"::idempotency-A::receipt"); err != nil || ack {
		t.Fatalf("A ack=%v err=%v", ack, err)
	}
}

func TestRunDutyAndSaveEventErrorsPropagate(t *testing.T) {
	cfg := group2Run(t)
	loop, err := NewLoopWithOptions(cfg.Options)
	if err != nil {
		t.Fatal(err)
	}
	defer loop.Close()
	loop.store = &journal.Store{}
	if _, err := readEvents(context.Background(), cfg, loop, errorEvents{err: errors.New("event read failed")}); err == nil {
		t.Fatal("visible-duty write failure was swallowed")
	}

	cfg2 := group2Run(t)
	loop2, err := NewLoopWithOptions(cfg2.Options)
	if err != nil {
		t.Fatal(err)
	}
	defer loop2.Close()
	if err := loop2.Submit(context.Background(), cfg2.Initiative); err != nil {
		t.Fatal(err)
	}
	cmd := exec.Command("psql", cfg2.Options.DatabaseURL, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-c", `CREATE FUNCTION fail_result_save_event() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.item_id='A' THEN RAISE EXCEPTION 'injected result save event failure'; END IF; RETURN NEW; END $$; CREATE TRIGGER fail_result_save_event BEFORE INSERT ON governance_result_saves FOR EACH ROW EXECUTE FUNCTION fail_result_save_event();`)
	if out, err := cmd.CombinedOutput(); err != nil {
		t.Fatalf("install fault: %v: %s", err, out)
	}
	defer func() {
		_ = exec.Command("psql", cfg2.Options.DatabaseURL, "-X", "-q", "-c", `DROP TRIGGER IF EXISTS fail_result_save_event ON governance_result_saves; DROP FUNCTION IF EXISTS fail_result_save_event();`).Run()
	}()
	key := initiativeItemKeys(cfg2)[0]
	order := journal.Order{OperationID: "operation-A", IdempotencyKey: key, ItemID: "A", ItemKey: key, WorkID: "work-A"}
	results := &endingResults{ending: map[string]string{"A": "done"}}
	err = readAndSaveResult(context.Background(), cfg2, loop2, loop2.Journal(), Sources{Results: results}, order, order.WorkID, true)
	if err == nil || !strings.Contains(err.Error(), "record result save event") {
		t.Fatalf("save-event error=%v", err)
	}
	if ack, ackErr := loop2.Journal().AckCommittedAfterResult(context.Background(), cfg2.DutyAggregate, "A", cfg2.Options.Namespace+"::idempotency-A::receipt"); ackErr != nil || ack {
		t.Fatalf("ack=%v err=%v", ack, ackErr)
	}
}
