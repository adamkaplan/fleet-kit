// Command fleetkit-governance-test is a test-only process harness. Production
// binaries do not import it and expose none of its crash controls.
package main

import (
	"context"
	"fmt"
	"os"
	"os/signal"
	"strconv"
	"strings"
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
	if dsn == "" || kernelPath == "" || recipient == "" {
		return fmt.Errorf("test service inputs are required")
	}
	opts := service.Options{KernelPath: kernelPath, DatabaseURL: dsn, Namespace: os.Getenv("GOVERNANCE_TEST_NAMESPACE"), ApprovalPlanDigest: "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd", GraphRevision: 1, AuthorityID: "authority-1", KnownAuthorities: []string{"authority-1"}, ApproverID: "approver-1", AssessorID: "assessor-1", PermissionExpiry: 2000, NowEpochS: 1000, RecipientSocket: recipient, PermissionWithdrawn: os.Getenv("GOVERNANCE_TEST_PERMISSION_WITHDRAWN") == "1"}
	loop, err := service.NewLoopWithOptions(opts)
	if err != nil {
		return err
	}
	defer loop.Close()
	ini := service.Initiative{Goal: "goal-1", Commission: "commission-1", Revision: "revision-1", PlanDigest: opts.ApprovalPlanDigest, GraphRevision: 1, Items: []service.Item{{ID: "A", OperationID: "operation-A", SpecSHA256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}, {ID: "B", OperationID: "operation-B", SpecSHA256: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", RequiresLanding: "A"}, {ID: "C", OperationID: "operation-C", SpecSHA256: "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"}}}
	if err = loop.Submit(context.Background(), ini); err != nil {
		return err
	}
	store, err := journal.Open(context.Background(), dsn)
	if err != nil {
		return err
	}
	defer store.Close()
	out := delivery.Outbox{Store: store, RecipientSocket: recipient, Timeout: time.Second, Namespace: opts.Namespace, DutyOwner: "governance-service", Recheck: loop.AuthorizeOrder}
	if raw := os.Getenv("GOVERNANCE_TEST_LOOKUP_DEADLINE_UNIX"); raw != "" {
		deadline, parseErr := strconv.ParseInt(raw, 10, 64)
		if parseErr != nil {
			return fmt.Errorf("invalid lookup deadline: %w", parseErr)
		}
		out.LookupDeadline = time.Unix(deadline, 0)
	}
	ctx := context.Background()
	// Rehydrate the durable evidence before deciding readiness after a restart.
	admitted, err := store.OrdersForState(ctx, "admitted")
	if err != nil {
		return err
	}
	for _, order := range admitted {
		if !strings.HasPrefix(order.IdempotencyKey, opts.Namespace+"::") {
			continue
		}
		// A durable result may have survived a kill immediately before ACK.
		_ = store.RecordAck(ctx, "initiative-synthetic", order.ItemID, opts.Namespace+"::receipt-"+order.ItemID)
		loop.AcceptWorkerAnswer(order.ItemID, service.Answer{Terminal: "done", Verified: true})
		if order.ItemID == "A" {
			loop.AcceptLandedEvidence("A", service.LandingEvidence{Verified: true, Destination: "refs/heads/main", Revision: "1111111111111111111111111111111111111111", OperationID: order.OperationID, SpecSHA256: order.SpecSHA256, Goal: ini.Goal, Commission: ini.Commission, ItemRevision: ini.Revision})
			loop.ResolveBase("B", service.ResolvedBase{Tip: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", Repository: "acme-org/widget-service", BaseRef: "refs/heads/main", AncestryProof: "1111111111111111111111111111111111111111", OperationID: "operation-B", SpecSHA256: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"})
		}
	}
	crash := os.Getenv("GOVERNANCE_TEST_CRASH_POINT")
	marker := os.Getenv("GOVERNANCE_TEST_CRASH_MARKER")
	// Reconstruct normal progress after any interruption. A saved outbox row is
	// reconciled by stable key before a new action is considered.
	for step := 0; step < 12; step++ {
		loop.Tick(ctx)
		pending, err := store.PendingOrders(ctx)
		if err != nil {
			return err
		}
		for _, order := range pending {
			if !strings.HasPrefix(order.IdempotencyKey, opts.Namespace+"::") {
				continue
			}
			if crash == "after_order_saved_before_recipient_contact" && order.SubmissionState == "saved" {
				mark(marker)
				waitForKill()
			}
			if crash == "after_transport_queued_before_recipient_send" && order.SubmissionState == "saved" {
				if err = store.SetOrderState(ctx, order.IdempotencyKey, "transport_queued", ""); err != nil {
					return err
				}
				mark(marker)
				waitForKill()
			}
			work, sendErr := out.Deliver(ctx, order)
			if crash == "after_order_saved_before_recipient_reply" {
				waitForKill()
			}
			if sendErr != nil {
				return sendErr
			}
			if work == "" {
				work = "work-" + order.ItemID
			}
			res := journal.Result{ReceiptID: opts.Namespace + "::receipt-" + order.ItemID, OperationID: order.OperationID, ItemID: order.ItemID, WorkID: work, ResultID: "result-" + order.ItemID, Digest: "digest-" + order.ItemID, EndState: "done", ProofSatisfied: true, EventID: opts.Namespace + "::result-event-" + order.ItemID}
			if _, err = store.SaveResult(ctx, res); err != nil {
				return err
			}
			_ = store.RecordResultSaveEvent(ctx, "initiative-synthetic", order.ItemID, res.ReceiptID)
			if crash == "after_result_saved_before_ack" {
				mark(marker)
				waitForKill()
			}
			if err = store.RecordAck(ctx, "initiative-synthetic", order.ItemID, res.ReceiptID); err != nil {
				return err
			}
			loop.AcceptWorkerAnswer(order.ItemID, service.Answer{Terminal: "done", Verified: true})
			if order.ItemID == "A" {
				loop.AcceptLandedEvidence("A", service.LandingEvidence{Verified: true, Destination: "refs/heads/main", Revision: "1111111111111111111111111111111111111111", OperationID: order.OperationID, SpecSHA256: order.SpecSHA256, Goal: ini.Goal, Commission: ini.Commission, ItemRevision: ini.Revision})
				loop.ResolveBase("B", service.ResolvedBase{Tip: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", Repository: "acme-org/widget-service", BaseRef: "refs/heads/main", AncestryProof: "1111111111111111111111111111111111111111", OperationID: "operation-B", SpecSHA256: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"})
			}
		}
		ids, err := store.ResultIDsByItem(ctx, "initiative-synthetic")
		if err != nil {
			return err
		}
		if len(ids["A"]) > 0 && len(ids["B"]) > 0 && len(ids["C"]) > 0 {
			return nil
		}
		time.Sleep(20 * time.Millisecond)
	}
	return fmt.Errorf("synthetic initiative did not complete")
}
func mark(path string) {
	if path != "" {
		_ = os.WriteFile(path, []byte("reached\n"), 0o600)
	}
}
func waitForKill() {
	ch := make(chan os.Signal, 1)
	signal.Notify(ch, os.Interrupt, syscall.SIGTERM)
	<-ch
}
