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
	opts := service.Options{KernelPath: kernelPath, DatabaseURL: dsn, Namespace: namespace, ApprovalPlanDigest: "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd", MandateID: "mandate-1", GrantVersion: 1, GraphRevision: 1, AuthorityID: "authority-1", KnownAuthorities: []string{"authority-1"}, ApproverID: "approver-1", AssessorID: "assessor-1", PermissionExpiry: 2000, Clock: func() time.Time { return time.Unix(1000, 0) }, RecipientSocket: recipient, PermissionWithdrawn: os.Getenv("GOVERNANCE_TEST_PERMISSION_WITHDRAWN") == "1", HolderID: "holder-8", HolderGeneration: 8, ActiveHolderID: "holder-8", ActiveHolderGeneration: 8, HolderAttested: true, HolderLeaseExpiresEpochS: 2000,
		InitialBases: map[string]service.ResolvedBase{
			"A": {Tip: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", Repository: "acme-org/widget-service", BaseRef: "refs/heads/main", OperationID: "operation-A", SpecSHA256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
			"C": {Tip: "cccccccccccccccccccccccccccccccccccccccc", Repository: "acme-org/widget-service", BaseRef: "refs/heads/main", OperationID: "operation-C", SpecSHA256: "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"},
		}}
	if raw := os.Getenv("GOVERNANCE_TEST_HOLDER_ID"); raw != "" {
		opts.HolderID = raw
		opts.ActiveHolderID = raw
	}
	if raw := os.Getenv("GOVERNANCE_TEST_HOLDER_GENERATION"); raw != "" {
		generation, err := strconv.ParseInt(raw, 10, 64)
		if err != nil {
			return fmt.Errorf("invalid holder generation: %w", err)
		}
		opts.HolderGeneration, opts.ActiveHolderGeneration = generation, generation
	}
	ini := completeTestInitiative(opts)
	store, err := journal.Open(context.Background(), dsn)
	if err != nil {
		return err
	}
	state := journal.HolderState{Namespace: namespace, HolderID: opts.HolderID, Generation: opts.HolderGeneration, Attested: opts.HolderAttested, LeaseExpiresEpochS: opts.HolderLeaseExpiresEpochS, ActiveHolderID: opts.ActiveHolderID, ActiveGeneration: opts.ActiveHolderGeneration}
	if existing, readErr := store.ReadHolderState(context.Background(), namespace, ini.InitiativeID); readErr == nil {
		state.ExpectedRevision = existing.ExpectedRevision
	}
	if won, err := store.SaveHolderState(context.Background(), state); err != nil || !won {
		return fmt.Errorf("save exact test lease: won=%v err=%w", won, err)
	}
	approval := journal.Approval{ApprovalKey: namespace + "::approval::" + ini.PlanDigest + "::" + opts.AuthorityID, PrincipalID: opts.ApproverID, ApproverID: opts.ApproverID, AssessorID: opts.AssessorID, PlanDigest: ini.PlanDigest, ExpiresEpochS: opts.PermissionExpiry, GrantVersion: opts.GrantVersion, Revoked: opts.PermissionWithdrawn}
	if _, err := store.SaveApproval(context.Background(), approval); err != nil {
		return err
	}
	if _, err := store.SaveMandate(context.Background(), journal.Mandate{MandateID: opts.MandateID, GrantVersion: opts.GrantVersion, Record: testMandate()}); err != nil {
		return err
	}
	_ = store.Close()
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
	return service.Run(ctx, service.Config{Options: opts, Initiative: ini, MaxTicks: 8, PollInterval: 20 * time.Millisecond, DutyAggregate: "initiative-synthetic"}, service.Sources{Recipient: recipientFixture, Results: testResults{namespace: opts.Namespace, initiative: ini}, Events: testEventSource{path: eventsPath}, CrashHook: hook})
}

func completeTestInitiative(opts service.Options) service.Initiative {
	item := func(id, sha string) service.Item {
		return service.Item{ID: id, OperationID: "operation-" + id, SpecSHA256: sha, Commission: "commission-1", Revision: "revision-" + id, Repository: "acme-org/widget-service", RequiredBaseRef: "refs/heads/main", LandingDestination: "refs/heads/main", ProofKind: "landed_code", ProofRequirement: "landed_commit", Priority: 1, Operation: service.OperationRecord{Assignment: "assignment-1", Item: id, ItemRevision: "revision-" + id, Role: "coder", RunningNumber: 1}}
	}
	a := item("A", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
	b := item("B", "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb")
	b.RequiresLanding = "A"
	c := item("C", "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc")
	return service.Initiative{InitiativeID: "initiative-synthetic", Goal: "goal-1", Commission: "commission-1", Revision: "revision-1", PlanDigest: opts.ApprovalPlanDigest, GraphRevision: opts.GraphRevision, Assignment: "assignment-1", Items: []service.Item{a, b, c}, Edges: []service.GraphEdge{{Dependent: "B", Predecessor: "A", RequiredRepo: a.Repository, RequiredLandingDestination: a.LandingDestination, RequiredBaseRef: a.RequiredBaseRef}}, PermittedItems: []string{"A", "B", "C"}}
}

func testMandate() json.RawMessage {
	mandateRepo := "acme-org/project-repo"
	mandateIssue := 42
	sourceBodySHA256 := "body-sha-1"
	snapshotSHA256 := ""
	planRev := "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
	previewAccess := "none"
	egressProfile := "standard"
	githubAPIAccess := "none"
	base := map[string]any{"author_id": "author-1", "assessment_id": "assessment-1", "approved_assessment_id": "assessment-1", "assessment_verdict": "pass", "requested_deliverable_rev": "delivery-revision-1", "approved_deliverable_rev": "delivery-revision-1", "assessed_deliverable_rev": "delivery-revision-1", "requested_criteria_rev": "criteria-revision-1", "approved_criteria_rev": "criteria-revision-1", "assessed_criteria_rev": "criteria-revision-1", "deliverable_kind": "required_landed_code", "repo_landing_available": true, "effect_class": "land_gated", "repo_access": "write", "landing_policy": "main_gated", "proof_requirement": "landed_commit", "delegation_enabled": false, "delegation_supported": false, "selected_branch": "feat/example", "selected_landing_destination": "refs/heads/main"}
	record := map[string]any{"mandate_id": "mandate-1", "grant_version": 1, "principal_id": "approver-1", "tenant_id": "tenant-1", "environment": "development", "goal_rev": "goal-1", "plan_rev": planRev, "criteria_rev": "criteria-revision-1", "delivery_rev": "delivery-revision-1", "deliverable_kind": "required_landed_code", "granted_approve_actor": "approver-1", "granted_commission_actor": "commissioner-1", "granted_choose_mode_actor": "chooser-1", "mandate_repo": mandateRepo, "mandate_issue": mandateIssue, "source_body_sha256": sourceBodySHA256, "snapshot_sha256": snapshotSHA256, "ceiling": map[string]any{"effect_class": "land_gated", "repo_access": "write", "landing_policy": "main_gated", "preview_access": previewAccess, "egress_profile": egressProfile, "github_api_access": githubAPIAccess, "delegation_allowed": false, "remaining_depth": 0, "remaining_children": 0, "min_proof_requirement": "landed_commit", "deadline_epoch_s": 2000, "remaining_timeout_seconds": 900, "remaining_seats": 1, "max_inflight": 3, "current_inflight": 0, "max_brief_bytes": 4096}, "allowed_repos": []string{"acme-org/widget-service"}, "allowed_source_refs": []string{"refs/heads/main"}, "allowed_landing_destinations": []string{"refs/heads/main"}}
	return mustTestJSON(map[string]any{"lookup": "present", "events": []any{map[string]any{"kind": "issued", "record": record}}, "mandate_id": "mandate-1", "grant_version": 1, "commissioner_id": "commissioner-1", "mode_chooser_id": "chooser-1", "action_held": false, "requested_goal_rev": "goal-1", "requested_tenant_id": "tenant-1", "requested_environment": "development", "requested_source_repo": mandateRepo, "requested_source_issue": mandateIssue, "requested_source_body_sha256": sourceBodySHA256, "requested_snapshot_sha256": snapshotSHA256, "requested_preview_access": previewAccess, "requested_egress_profile": egressProfile, "requested_github_api_access": githubAPIAccess, "requested_repo": "acme-org/widget-service", "requested_source_ref": "refs/heads/main", "requested_deadline_epoch_s": 1900, "requested_timeout_seconds": 600, "requested_seats": 1, "requested_brief_bytes": 512, "requested_deleg_depth": 0, "requested_deleg_children": 0, "base": base})
}

func mustTestJSON(v any) json.RawMessage { b, _ := json.Marshal(v); return b }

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
			if record.Result.OperationID == order.OperationID && record.Result.ItemID == order.ItemID && record.Result.WorkID != order.WorkID && (record.State == service.ResultStateResult || record.State == "") {
				return service.ResultRecord{}, fmt.Errorf("result_source_mismatch: saved terminal for item %s does not match work", order.ItemID)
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
	result := journal.Result{ReceiptID: s.namespace + "::receipt-" + item, OperationID: order.OperationID, ItemID: item, WorkID: work, ResultID: "result-" + item, Digest: "digest-" + item, EndState: "done", OperationState: "succeeded", ProofSatisfied: true, EventID: s.namespace + "::result-event-" + item}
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
	return service.LandingEvidence{Verified: result.ProofSatisfied, Destination: item.LandingDestination, Revision: "1111111111111111111111111111111111111111", OperationID: order.OperationID, SpecSHA256: item.SpecSHA256, Goal: ini.Goal, Commission: item.Commission, ItemRevision: item.Revision}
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
