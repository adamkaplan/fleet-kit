package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/signal"
	"path/filepath"
	"syscall"
	"time"

	"example.com/acme-org/fleet-kit/governance/internal/delivery"
	"example.com/acme-org/fleet-kit/governance/internal/journal"
	"example.com/acme-org/fleet-kit/governance/internal/service"
)

type savedRunConfig struct {
	Options       service.Options    `json:"options"`
	Initiative    service.Initiative `json:"initiative"`
	DutyAggregate string             `json:"duty_aggregate"`
	MaxTicks      int                `json:"max_ticks"`
	PollSeconds   int                `json:"poll_seconds"`
}

type fileResults struct{ records []service.ResultRecord }

func (f fileResults) Result(_ context.Context, order journal.Order) (service.ResultRecord, error) {
	for _, record := range f.records {
		if record.Result.OperationID == order.OperationID && record.Result.ItemID == order.ItemID && (order.WorkID == "" || record.Result.WorkID == order.WorkID) {
			return record, nil
		}
	}
	return service.ResultRecord{}, fmt.Errorf("no saved terminal result for %s", order.ItemID)
}
func (f fileResults) Rehydrate(_ context.Context, saved journal.Result) (service.ResultRecord, error) {
	for _, record := range f.records {
		if record.Result == saved {
			return record, nil
		}
	}
	return service.ResultRecord{}, fmt.Errorf("saved result %s is unavailable", saved.ReceiptID)
}

func main() {
	if len(os.Args) != 2 || os.Args[1] != "run" {
		fmt.Fprintln(os.Stderr, "unknown command or subcommand")
		os.Exit(2)
	}
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}

func run() error {
	statePath := os.Getenv("GOVERNANCE_STATE_FILE")
	resultsPath := os.Getenv("GOVERNANCE_RESULTS_FILE")
	kernelPath := os.Getenv("GOVERNANCE_KERNEL")
	databaseURL := os.Getenv("GOVERNANCE_DATABASE_URL")
	recipientSocket := os.Getenv("GOVERNANCE_RECIPIENT_SOCKET")
	if statePath == "" || resultsPath == "" || kernelPath == "" || databaseURL == "" || recipientSocket == "" {
		return errors.New("production run requires GOVERNANCE_STATE_FILE, GOVERNANCE_RESULTS_FILE, GOVERNANCE_KERNEL, GOVERNANCE_DATABASE_URL and GOVERNANCE_RECIPIENT_SOCKET")
	}
	var saved savedRunConfig
	if err := readJSON(statePath, &saved); err != nil {
		return fmt.Errorf("read saved state: %w", err)
	}
	saved.Options.KernelPath = kernelPath
	saved.Options.DatabaseURL = databaseURL
	saved.Options.RecipientSocket = recipientSocket
	if saved.Options.HolderID == "" || saved.Options.ActiveHolderID == "" {
		return errors.New("saved state is missing exact holder records")
	}
	var records []service.ResultRecord
	if err := readJSON(resultsPath, &records); err != nil {
		return fmt.Errorf("read saved results: %w", err)
	}
	if saved.DutyAggregate == "" {
		return errors.New("saved state is missing duty aggregate")
	}
	if saved.MaxTicks < 1 || saved.PollSeconds < 0 {
		return errors.New("saved state has invalid run bounds")
	}
	outbox := &delivery.Outbox{Timeout: 10 * time.Second, Namespace: saved.Options.Namespace, DutyOwner: "governance-service", RecipientSocket: recipientSocket}
	// The journal owned by Run is also required for the outbox. It is supplied
	// through an adapter after the shared loop opens its exact store.
	recipient := &configuredRecipient{outbox: outbox, socket: recipientSocket}
	ctx, cancel := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer cancel()
	return service.Run(ctx, service.Config{Options: saved.Options, Initiative: saved.Initiative, MaxTicks: saved.MaxTicks, PollInterval: time.Duration(saved.PollSeconds) * time.Second, DutyAggregate: saved.DutyAggregate}, service.Sources{Recipient: recipient, Results: fileResults{records: records}})
}

type configuredRecipient struct {
	outbox *delivery.Outbox
	socket string
}

func (r *configuredRecipient) SetJournal(store *journal.Store) { r.outbox.Store = store }
func (r *configuredRecipient) SetRecheck(check func(context.Context, journal.Order, string) error) {
	r.outbox.Recheck = check
}
func (r *configuredRecipient) Deliver(ctx context.Context, order journal.Order) (string, error) {
	if r.outbox.Store == nil {
		return "", errors.New("recipient journal is not attached")
	}
	return r.outbox.Deliver(ctx, order)
}

func readJSON(path string, value any) error {
	clean, err := filepath.Abs(path)
	if err != nil {
		return err
	}
	raw, err := os.ReadFile(clean)
	if err != nil {
		return err
	}
	return json.Unmarshal(raw, value)
}
