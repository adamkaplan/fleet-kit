// Command fleetkit-governance-test is a test-only process harness. Production
// binaries do not import it and expose none of its crash controls.
package main

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"os/signal"
	"strconv"
	"syscall"
	"time"

	"example.com/acme-org/fleet-kit/governance/internal/delivery"
	"example.com/acme-org/fleet-kit/governance/internal/journal"
	"example.com/acme-org/fleet-kit/governance/internal/service"
)

func main() {
	if len(os.Args) != 3 || os.Args[1] != "run-test-scenario" || os.Args[2] != "synthetic-abc" {
		fmt.Fprintln(os.Stderr, "unknown command")
		os.Exit(2)
	}
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}

func run() error {
	dsn := os.Getenv("GOVERNANCE_TEST_DATABASE_URL")
	kernelPath := os.Getenv("GOVERNANCE_TEST_KERNEL")
	recipient := os.Getenv("GOVERNANCE_TEST_RECIPIENT_SOCKET")
	namespace := os.Getenv("GOVERNANCE_TEST_NAMESPACE")
	eventsPath := os.Getenv("GOVERNANCE_TEST_EVENTS_FILE")
	if dsn == "" || kernelPath == "" || recipient == "" || namespace == "" || eventsPath == "" {
		return fmt.Errorf("test service inputs and GOVERNANCE_TEST_EVENTS_FILE are required")
	}
	if _, err := (testEventSource{path: eventsPath}).read(); err != nil {
		return fmt.Errorf("read test event source: %w", err)
	}
	opts := service.Options{KernelPath: kernelPath, DatabaseURL: dsn, Namespace: namespace, ApprovalPlanDigest: "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd", MandateID: "mandate-1", GrantVersion: 1, GraphRevision: 1, AuthorityID: "authority-1", KnownAuthorities: []string{"authority-1"}, ApproverID: "approver-1", AssessorID: "assessor-1", PermissionExpiry: 2000, NowEpochS: 1000, RecipientSocket: recipient, PermissionWithdrawn: os.Getenv("GOVERNANCE_TEST_PERMISSION_WITHDRAWN") == "1", HolderID: "holder-8", HolderGeneration: 8, ActiveHolderID: "holder-8", ActiveHolderGeneration: 8, HolderAttested: true, HolderLeaseExpiresEpochS: 2000,
		InitialBases: map[string]service.ResolvedBase{
			"A": {Tip: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", Repository: "acme-org/widget-service", BaseRef: "refs/heads/main", OperationID: "operation-A", SpecSHA256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
			"C": {Tip: "cccccccccccccccccccccccccccccccccccccccc", Repository: "acme-org/widget-service", BaseRef: "refs/heads/main", OperationID: "operation-C", SpecSHA256: "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"},
		}}
	if raw := os.Getenv("GOVERNANCE_TEST_HOLDER_ID"); raw != "" {
		opts.HolderID = raw
	}
	ini := service.Initiative{InitiativeID: "initiative-synthetic", Goal: "goal-1", Commission: "commission-1", Revision: "revision-1", PlanDigest: opts.ApprovalPlanDigest, GraphRevision: 1, Items: []service.Item{{ID: "A", OperationID: "operation-A", SpecSHA256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}, {ID: "B", OperationID: "operation-B", SpecSHA256: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", RequiresLanding: "A"}, {ID: "C", OperationID: "operation-C", SpecSHA256: "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"}}}
	outbox := &delivery.Outbox{RecipientSocket: recipient, Timeout: time.Second, Namespace: opts.Namespace, DutyOwner: "governance-service"}
	if raw := os.Getenv("GOVERNANCE_TEST_LOOKUP_DEADLINE_UNIX"); raw != "" {
		deadline, err := strconv.ParseInt(raw, 10, 64)
		if err != nil {
			return fmt.Errorf("invalid lookup deadline: %w", err)
		}
		outbox.LookupDeadline = time.Unix(deadline, 0)
	}
	hook := crashHook{point: os.Getenv("GOVERNANCE_TEST_CRASH_POINT"), marker: os.Getenv("GOVERNANCE_TEST_CRASH_MARKER")}
	recipientFixture := &testRecipient{outbox: service.OutboxRecipient{Outbox: outbox}, hook: hook}
	ctx := context.Background()
	return service.Run(ctx, service.Config{Options: opts, Initiative: ini, MaxTicks: 60, PollInterval: 20 * time.Millisecond, DutyAggregate: "initiative-synthetic"}, service.Sources{Recipient: recipientFixture, Results: testResults{namespace: opts.Namespace, initiative: ini}, Events: testEventSource{path: eventsPath}, CrashHook: hook})
}

type testRecipient struct {
	outbox service.OutboxRecipient
	hook   crashHook
}

func (r *testRecipient) SetRecheck(check func(context.Context, journal.Order, string) error) {
	r.outbox.SetRecheck(check)
}
func (r *testRecipient) SetJournal(store *journal.Store) { r.outbox.SetJournal(store) }
func (r *testRecipient) Deliver(ctx context.Context, order journal.Order) (string, error) {
	if order.SubmissionState == "saved" {
		r.hook.Reach("after_order_saved_before_recipient_contact", nil)
		if r.hook.point == "after_transport_queued_before_recipient_send" {
			if err := r.outbox.Outbox.Store.SetOrderState(ctx, order.IdempotencyKey, "transport_queued", ""); err != nil {
				return "", err
			}
			r.hook.Reach("after_transport_queued_before_recipient_send", nil)
		}
	}
	return r.outbox.Deliver(ctx, order)
}

type testEventSource struct{ path string }

func (s testEventSource) read() ([]service.DecisionEvent, error) {
	raw, err := os.ReadFile(s.path)
	if err != nil {
		return nil, err
	}
	var events []service.DecisionEvent
	if err := json.Unmarshal(raw, &events); err != nil {
		return nil, err
	}
	return events, nil
}
func (s testEventSource) Events(_ context.Context, _ service.Initiative) ([]service.DecisionEvent, error) {
	return s.read()
}

type testResults struct {
	namespace  string
	initiative service.Initiative
}

func (s testResults) Result(_ context.Context, order journal.Order) (service.ResultRecord, error) {
	if path := os.Getenv("GOVERNANCE_TEST_RESULTS_FILE"); path != "" {
		raw, err := os.ReadFile(path)
		if err != nil {
			return service.ResultRecord{}, err
		}
		var records []service.ResultRecord
		if err := json.Unmarshal(raw, &records); err != nil {
			return service.ResultRecord{}, err
		}
		for i := range records {
			record := records[i]
			if (record.State == service.ResultStateResult || record.State == "") && record.Result.OperationID == order.OperationID && record.Result.ItemID == order.ItemID && record.Result.WorkID == order.WorkID {
				return record, nil
			}
		}
		for _, record := range records {
			if record.Result.OperationID != "" && record.Result.ItemID == order.ItemID && (record.Result.OperationID != order.OperationID || record.Result.WorkID != order.WorkID) && (record.State == service.ResultStateResult || record.State == "") {
				return service.ResultRecord{}, fmt.Errorf("result_source_mismatch: saved terminal for item %s does not match operation/work", order.ItemID)
			}
		}
		for i := range records {
			record := records[i]
			if record.State == service.ResultStateRunning && record.Result.OperationID == order.OperationID && record.Result.ItemID == order.ItemID && record.Result.WorkID == order.WorkID {
				return record, nil
			}
		}
		return service.ResultRecord{State: service.ResultStateRunning, ItemID: order.ItemID}, nil
	}
	item := ""
	for _, candidate := range s.initiative.Items {
		if candidate.ID == order.ItemID {
			item = candidate.ID
		}
	}
	if item == "" {
		return service.ResultRecord{}, fmt.Errorf("unknown item %s", order.ItemID)
	}
	work := order.WorkID
	if work == "" {
		work = "work-" + item
	}
	result := journal.Result{ReceiptID: s.namespace + "::receipt-" + item, OperationID: order.OperationID, ItemID: item, WorkID: work, ResultID: "result-" + item, Digest: "digest-" + item, EndState: "done", ProofSatisfied: true, EventID: s.namespace + "::result-event-" + item}
	record := service.ResultRecord{Result: result, ItemID: item, Evidence: evidenceFor(item, s.initiative, order, result)}
	if item == "A" {
		base := service.ResolvedBase{Tip: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", Repository: "acme-org/widget-service", BaseRef: "refs/heads/main", AncestryProof: "1111111111111111111111111111111111111111", OperationID: "operation-B", SpecSHA256: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}
		record.Base, record.BaseItemID = &base, "B"
	}
	return record, nil
}
func (s testResults) Rehydrate(ctx context.Context, saved journal.Result) (service.ResultRecord, error) {
	if path := os.Getenv("GOVERNANCE_TEST_RESULTS_FILE"); path != "" {
		raw, err := os.ReadFile(path)
		if err != nil {
			return service.ResultRecord{}, err
		}
		var records []service.ResultRecord
		if err := json.Unmarshal(raw, &records); err != nil {
			return service.ResultRecord{}, err
		}
		for _, record := range records {
			if record.Result == saved {
				return record, nil
			}
		}
		return service.ResultRecord{}, fmt.Errorf("saved result %s is unavailable", saved.ReceiptID)
	}
	for _, item := range s.initiative.Items {
		if item.ID == saved.ItemID {
			order := journal.Order{OperationID: saved.OperationID, ItemID: item.ID, WorkID: saved.WorkID, SpecSHA256: item.SpecSHA256}
			record := service.ResultRecord{Result: saved, ItemID: item.ID, Evidence: evidenceFor(item.ID, s.initiative, order, saved)}
			if item.ID == "A" {
				base := service.ResolvedBase{Tip: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", Repository: "acme-org/widget-service", BaseRef: "refs/heads/main", AncestryProof: "1111111111111111111111111111111111111111", OperationID: "operation-B", SpecSHA256: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}
				record.Base, record.BaseItemID = &base, "B"
			}
			return record, nil
		}
	}
	return service.ResultRecord{}, fmt.Errorf("rehydrated item %s is unavailable", saved.ItemID)
}
func evidenceFor(id string, ini service.Initiative, order journal.Order, result journal.Result) service.LandingEvidence {
	var item service.Item
	for _, candidate := range ini.Items {
		if candidate.ID == id {
			item = candidate
		}
	}
	return service.LandingEvidence{Verified: result.ProofSatisfied, Destination: "refs/heads/main", Revision: "1111111111111111111111111111111111111111", OperationID: order.OperationID, SpecSHA256: item.SpecSHA256, Goal: ini.Goal, Commission: ini.Commission, ItemRevision: ini.Revision}
}

type crashHook struct{ point, marker string }

func (h crashHook) Reach(point string, _ *service.Loop) {
	if h.point != point {
		return
	}
	if h.marker != "" {
		_ = os.WriteFile(h.marker, []byte("reached\n"), 0o600)
	}
	ch := make(chan os.Signal, 1)
	signal.Notify(ch, os.Interrupt, syscall.SIGTERM)
	<-ch
}
