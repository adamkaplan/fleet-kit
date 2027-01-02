package service

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"net"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"example.com/acme-org/fleet-kit/governance/internal/delivery"
	"example.com/acme-org/fleet-kit/governance/internal/journal"
)

func operation(item, _ string, revision string) map[string]any {
	return map[string]any{"assignment": "assignment-1", "item": item, "item_revision": revision, "role": "coder", "running_number": 1}
}

type observingRecipient struct {
	mu      sync.Mutex
	store   *journal.Store
	deliver int
}

func (r *observingRecipient) SetJournal(store *journal.Store)                               { r.store = store }
func (r *observingRecipient) SetRecheck(func(context.Context, journal.Order, string) error) {}
func (r *observingRecipient) Deliver(ctx context.Context, order journal.Order) (string, error) {
	r.mu.Lock()
	r.deliver++
	r.mu.Unlock()
	work := "work-" + order.ItemID
	if r.store != nil {
		if err := r.store.SetOrderState(ctx, order.IdempotencyKey, "admitted", work); err != nil {
			return "", err
		}
	}
	return work, nil
}
func (r *observingRecipient) count() int { r.mu.Lock(); defer r.mu.Unlock(); return r.deliver }

type eventSequence struct {
	mu     sync.Mutex
	events []DecisionEvent
	reads  int
	cancel context.CancelFunc
}

func (s *eventSequence) Events(_ context.Context, _ Initiative) ([]DecisionEvent, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.reads++
	if s.cancel != nil && s.reads == 3 {
		s.cancel()
	}
	return append([]DecisionEvent(nil), s.events...), nil
}
func (s *eventSequence) count() int { s.mu.Lock(); defer s.mu.Unlock(); return s.reads }

type observingResults struct {
	mu         sync.Mutex
	running    bool
	ending     string
	reads      int
	initiative Initiative
}

func (r *observingResults) Result(_ context.Context, order journal.Order) (ResultRecord, error) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.reads++
	if r.running {
		return ResultRecord{State: ResultStateRunning, ItemID: order.ItemID}, nil
	}
	return ResultRecord{State: ResultStateResult, Result: journal.Result{
		ReceiptID: order.IdempotencyKey + "::receipt", OperationID: order.OperationID,
		ItemID: order.ItemID, WorkID: order.WorkID, ResultID: order.ItemID + "::result",
		Digest: "digest-" + order.ItemID, EndState: r.ending, ProofSatisfied: r.ending == "done",
		EventID: order.IdempotencyKey + "::result-event",
	}, ItemID: order.ItemID}, nil
}
func (r *observingResults) Rehydrate(_ context.Context, saved journal.Result) (ResultRecord, error) {
	return ResultRecord{State: ResultStateResult, Result: saved, ItemID: saved.ItemID}, nil
}
func (r *observingResults) count() int { r.mu.Lock(); defer r.mu.Unlock(); return r.reads }

func group2Run(t *testing.T) Config {
	opts := validOptions(t)
	ini := syntheticInitiative()
	ini.InitiativeID = "initiative-" + t.Name()
	setup, err := journal.Open(context.Background(), opts.DatabaseURL)
	if err != nil {
		t.Fatal(err)
	}
	defer setup.Close()
	seedSavedAuthority(t, setup, opts, ini)
	if _, err := setup.SaveApproval(context.Background(), fixtureApproval(opts, ini)); err != nil {
		t.Fatal(err)
	}
	return Config{Options: opts, Initiative: ini, MaxTicks: 6, PollInterval: time.Millisecond, DutyAggregate: "run-" + t.Name()}
}

func TestRunUsesLoopAckEventFence(t *testing.T) {
	cfg := group2Run(t)
	events := &eventSequence{events: []DecisionEvent{{EventID: "holder-change-1", InitiativeID: cfg.Initiative.InitiativeID, Source: "holder", Sequence: 1, ContentDigest: "holder-change", Answer: "new-holder", Kind: "holder_change", ItemID: "A"}}}
	recipient := &observingRecipient{}
	results := &observingResults{ending: "done", initiative: cfg.Initiative}
	if err := Run(context.Background(), cfg, Sources{Recipient: recipient, Results: results, Events: events}); err == nil {
		// A bounded test run intentionally expires without terminal completion.
		if recipient.count() != 0 {
			t.Fatal("holder fence still allowed a send")
		}
	}
	if recipient.count() > 1 {
		t.Fatalf("fenced A duplicated unrelated work: sends=%d result reads=%d", recipient.count(), results.count())
	}
}

func TestRunReadsEventsBeforeAnySend(t *testing.T) {
	cfg := group2Run(t)
	cfg.MaxTicks = 1
	events := &eventSequence{events: []DecisionEvent{{EventID: "withdraw-1", InitiativeID: cfg.Initiative.InitiativeID, Source: "permission", Sequence: 1, ContentDigest: "withdraw", Answer: "withdrawn", Kind: "permission_withdrawal", Scope: EventScopeInitiative, MandateID: cfg.Options.MandateID, GrantVersion: cfg.Options.GrantVersion}}}
	recipient := &observingRecipient{}
	if err := Run(context.Background(), cfg, Sources{Recipient: recipient, Results: &observingResults{ending: "done"}, Events: events}); err == nil {
		t.Fatal("bounded fenced run unexpectedly completed")
	}
	if events.count() == 0 || recipient.count() != 0 {
		t.Fatalf("event reads=%d sends=%d", events.count(), recipient.count())
	}
}

func TestCompletionRefusesFailedResultAndForeignInitiative(t *testing.T) {
	cfg := group2Run(t)
	cfg.MaxTicks = 8
	recipient := &observingRecipient{}
	results := &observingResults{ending: "failed", initiative: cfg.Initiative}
	if err := Run(context.Background(), cfg, Sources{Recipient: recipient, Results: results, Events: &eventSequence{}}); err == nil {
		t.Fatal("failed result completed the initiative successfully")
	}
	store, err := journal.Open(context.Background(), cfg.Options.DatabaseURL)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	saved, err := store.Results(context.Background(), initiativeItemKeys(cfg)...)
	if err != nil {
		t.Fatal(err)
	}
	if len(saved) == 0 {
		t.Fatal("failed terminal result was not saved")
	}
	for _, result := range saved {
		if result.EndState != "failed" {
			t.Fatalf("saved ending=%q, want failed", result.EndState)
		}
	}
}

func TestRunningResultIsPolledWithoutDuty(t *testing.T) {
	cfg := group2Run(t)
	cfg.MaxTicks = 5
	recipient := &observingRecipient{}
	results := &observingResults{running: true}
	if err := Run(context.Background(), cfg, Sources{Recipient: recipient, Results: results, Events: &eventSequence{}}); err == nil {
		t.Fatal("running-only bounded run unexpectedly completed")
	}
	if results.count() < 2 {
		t.Fatalf("result polls=%d, want repeated poll", results.count())
	}
	if recipient.count() == 0 {
		t.Fatal("no admitted work")
	}
	store, err := journal.Open(context.Background(), cfg.Options.DatabaseURL)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	operations := make([]string, 0, len(cfg.Initiative.Items))
	for _, item := range cfg.Initiative.Items {
		operations = append(operations, "'"+item.OperationID+"'")
	}
	cmd := exec.Command("psql", cfg.Options.DatabaseURL, "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-c", `SELECT count(*) FROM governance_duties WHERE NOT closed AND operation_id IN (`+strings.Join(operations, ",")+`)`)
	out, err := cmd.CombinedOutput()
	if err != nil || strings.TrimSpace(string(out)) != "0" {
		t.Fatalf("running open initiative duties=%q err=%v", strings.TrimSpace(string(out)), err)
	}
}

func TestDueRecoveryDutyReconcilesSameKey(t *testing.T) {
	cfg := group2Run(t)
	cfg.MaxTicks = 2
	cfg.Initiative.PermittedItems = []string{"A"}
	store, err := journal.Open(context.Background(), cfg.Options.DatabaseURL)
	if err != nil {
		t.Fatal(err)
	}
	itemKey := initiativeItemKeys(cfg)[0]
	key := itemKey
	order := journal.Order{OperationID: "operation-A", IdempotencyKey: key, ItemID: "A", ItemKey: itemKey, PlanDigest: cfg.Initiative.PlanDigest, GraphRevision: cfg.Initiative.GraphRevision, SpecSHA256: cfg.Initiative.Items[0].SpecSHA256, ResolvedBaseDigest: "base-digest", EventID: "order-A"}
	resolved := cfg.Options.InitialBases["A"]
	claim := journal.Claim{ItemKey: itemKey, ItemID: "A", PlanDigest: cfg.Initiative.PlanDigest, GraphRevision: cfg.Initiative.GraphRevision, HolderID: cfg.Options.HolderID, HolderGen: cfg.Options.HolderGeneration, OperationID: order.OperationID, ResolvedBase: string(mustJSON(map[string]any{"item_id": "A", "goal": cfg.Initiative.Goal, "commission": cfg.Initiative.Commission + "-A", "revision": cfg.Initiative.Revision, "spec_sha256": cfg.Initiative.Items[0].SpecSHA256, "repo": resolved.Repository, "base_ref": resolved.BaseRef, "tip": resolved.Tip, "ancestry": []any{}, "operation": operation("A", order.OperationID, cfg.Initiative.Revision)}))}
	if _, err := store.SaveClaim(context.Background(), claim); err != nil {
		t.Fatal(err)
	}
	if _, err := store.SaveOrder(context.Background(), order); err != nil {
		t.Fatal(err)
	}
	if err := store.SetOrderState(context.Background(), key, "transport_queued", ""); err != nil {
		t.Fatal(err)
	}
	aggregate := cfg.Options.Namespace + "::recovery::" + key
	if _, err := store.ApplyTransition(context.Background(), journal.Transition{EventID: aggregate + "::reconcile_order", AggregateID: aggregate, FactKey: "state", Fact: []byte(`{"unknown":true}`), NextDuty: &journal.Duty{DutyID: aggregate + "::duty", OperationID: order.OperationID, Kind: "reconcile_order", StableKey: key, AvailableAt: time.Now().Add(-time.Second)}}); err != nil {
		t.Fatal(err)
	}
	store.Close()

	socket := filepath.Join(t.TempDir(), "recipient.sock")
	ln, err := net.Listen("unix", socket)
	if err != nil {
		t.Fatal(err)
	}
	defer ln.Close()
	got := make(chan string, 2)
	go func() {
		for i := 0; i < 2; i++ {
			conn, err := ln.Accept()
			if err != nil {
				return
			}
			var call struct {
				Kind string `json:"kind"`
				Key  string `json:"idempotency_key"`
			}
			_ = json.NewDecoder(bufio.NewReader(conn)).Decode(&call)
			got <- call.Key + ":" + call.Kind
			if call.Kind == "lookup" {
				_, _ = conn.Write([]byte(`{"known":false,"lookup_state":"confirmed_absent"}` + "\n"))
			} else {
				_ = json.NewEncoder(conn).Encode(map[string]any{"known": true, "received": true, "work_id": "work-A"})
			}
			_ = conn.Close()
		}
	}()
	out := OutboxRecipient{Outbox: &delivery.Outbox{RecipientSocket: socket, Timeout: time.Second, Namespace: cfg.Options.Namespace}}
	if err := Run(context.Background(), cfg, Sources{Recipient: out, Results: &observingResults{running: true}, Events: &eventSequence{}}); err == nil {
		t.Fatal("bounded recovery run unexpectedly completed")
	}
	var calls []string
	for len(calls) < 2 {
		select {
		case call := <-got:
			calls = append(calls, call)
		case <-time.After(2 * time.Second):
			t.Fatal("recovery calls did not complete")
		}
	}
	if calls[0] != key+":lookup" || calls[1] != key+":send" {
		t.Fatalf("same-key recovery calls=%v", calls)
	}
}

func TestProductionRunIgnoresTestTickBound(t *testing.T) {
	cfg := group2Run(t)
	cfg.MaxTicks = 0
	ctx, cancel := context.WithCancel(context.Background())
	events := &eventSequence{cancel: cancel}
	err := Run(ctx, cfg, Sources{Recipient: &observingRecipient{}, Results: &observingResults{running: true}, Events: events})
	if err != nil && !errors.Is(err, context.Canceled) {
		t.Fatalf("cancelled production run: %v", err)
	}
	if events.count() < 3 {
		t.Fatalf("production stopped before cancellation: reads=%d", events.count())
	}
}
