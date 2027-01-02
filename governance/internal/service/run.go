package service

import (
	"context"
	"errors"
	"fmt"
	"time"

	"example.com/acme-org/fleet-kit/governance/internal/delivery"
	"example.com/acme-org/fleet-kit/governance/internal/journal"
)

// Recipient owns recipient I/O. Policy remains in Loop.AuthorizeOrder.
type Recipient interface {
	Deliver(context.Context, journal.Order) (string, error)
}
type recipientConfigurer interface {
	SetRecheck(func(context.Context, journal.Order, string) error)
	SetJournal(*journal.Store)
}

// ResultRecord is an exact terminal result plus the saved evidence needed to
// rehydrate readiness. Implementations may only return durably sourced facts.
type ResultRecord struct {
	Result     journal.Result
	Evidence   LandingEvidence
	Base       *ResolvedBase
	BaseItemID string
	ItemID     string
}

// ResultSource supplies one exact result for an admitted order. It is not
// permitted to synthesize a successful result for a failed or unclear lookup.
type ResultSource interface {
	Result(context.Context, journal.Order) (ResultRecord, error)
	Rehydrate(context.Context, journal.Result) (ResultRecord, error)
}

// CrashHook is test-only. Production commands never construct or expose one.
type CrashHook interface{ Reach(string) }

type Config struct {
	Options       Options
	Initiative    Initiative
	MaxTicks      int
	PollInterval  time.Duration
	DutyAggregate string
}

type Sources struct {
	Recipient Recipient
	Results   ResultSource
	CrashHook CrashHook
}

type OutboxRecipient struct{ Outbox *delivery.Outbox }

func (r OutboxRecipient) SetRecheck(check func(context.Context, journal.Order, string) error) {
	if r.Outbox != nil {
		r.Outbox.Recheck = check
	}
}
func (r OutboxRecipient) SetJournal(store *journal.Store) {
	if r.Outbox != nil {
		r.Outbox.Store = store
	}
}
func (r OutboxRecipient) Deliver(ctx context.Context, order journal.Order) (string, error) {
	if r.Outbox == nil {
		return "", errors.New("recipient is required")
	}
	return r.Outbox.Deliver(ctx, order)
}

// Run is the single bounded service loop used by production and the test process.
// It starts by recovering durable claims and pending orders before considering a
// new item, and records result custody before ACK.
func Run(ctx context.Context, cfg Config, src Sources) error {
	if err := validateRunConfig(cfg); err != nil {
		return err
	}
	if src.Recipient == nil {
		return errors.New("recipient is required")
	}
	if src.Results == nil {
		return errors.New("result source is required")
	}
	loop, err := NewLoopWithOptions(cfg.Options)
	if err != nil {
		return err
	}
	defer loop.Close()
	if src.CrashHook != nil {
		loop.SetCrashHookForTest(func(point string) { src.CrashHook.Reach(point) })
	}
	if err := loop.Submit(ctx, cfg.Initiative); err != nil {
		return err
	}
	if configurable, ok := src.Recipient.(recipientConfigurer); ok {
		configurable.SetRecheck(loop.AuthorizeOrder)
		configurable.SetJournal(loop.Journal())
	}
	store := loop.Journal()
	if err := rehydrateResults(ctx, cfg.DutyAggregate, loop, store, src.Results); err != nil {
		return err
	}
	var last error
	limit := cfg.MaxTicks
	if limit == 0 {
		limit = 100
	}
	for step := 0; step < limit; step++ {
		if err := loop.RecoverClaims(ctx); err != nil {
			last = errors.Join(last, fmt.Errorf("claim recovery: %w", err))
		}
		if err := deliverPending(ctx, cfg, loop, store, src); err != nil {
			last = errors.Join(last, err)
		}
		tick := loop.Tick(ctx)
		if len(tick.Errors) != 0 {
			last = errors.Join(last, errors.Join(tick.Errors...))
		}
		if err := deliverPending(ctx, cfg, loop, store, src); err != nil {
			last = errors.Join(last, err)
		}
		complete, err := completeRun(ctx, store, cfg.Initiative)
		if err != nil {
			return err
		}
		if complete {
			return nil
		}
		if cfg.PollInterval > 0 {
			select {
			case <-ctx.Done():
				return ctx.Err()
			case <-time.After(cfg.PollInterval):
			}
		}
	}
	if last != nil {
		return fmt.Errorf("governance run did not complete: %w", last)
	}
	return errors.New("governance run did not complete")
}

func validateRunConfig(cfg Config) error {
	if cfg.Options.KernelPath == "" || cfg.Options.DatabaseURL == "" || cfg.Options.Namespace == "" {
		return errors.New("run configuration requires kernel path, database URL and namespace")
	}
	if cfg.Options.HolderID == "" || cfg.Options.HolderGeneration < 1 || cfg.Options.ActiveHolderID == "" || cfg.Options.ActiveHolderGeneration < 1 {
		return errors.New("run configuration requires exact holder and active-holder records")
	}
	if cfg.Options.ApprovalPlanDigest == "" || cfg.Options.AuthorityID == "" || cfg.Options.ApproverID == "" || cfg.Options.AssessorID == "" || cfg.Options.MandateID == "" || cfg.Options.GrantVersion < 1 {
		return errors.New("run configuration requires exact saved approval records")
	}
	if cfg.Initiative.InitiativeID == "" || cfg.Initiative.Goal == "" || cfg.Initiative.Commission == "" || cfg.Initiative.Revision == "" || len(cfg.Initiative.Items) == 0 {
		return errors.New("run configuration requires an exact saved initiative")
	}
	return nil
}

func deliverPending(ctx context.Context, cfg Config, loop *Loop, store *journal.Store, src Sources) error {
	orders, err := store.PendingOrders(ctx)
	if err != nil {
		return fmt.Errorf("read pending orders: %w", err)
	}
	var failures []error
	for _, order := range orders {
		work, err := src.Recipient.Deliver(ctx, order)
		if err != nil {
			failures = append(failures, fmt.Errorf("deliver %s: %w", order.ItemID, err))
			continue
		}
		if work == "" {
			failure := errors.New("admission omitted work id")
			_ = loop.visibleDuty(ctx, order.OperationID, "reconcile_result", order.IdempotencyKey)
			failures = append(failures, failure)
			continue
		}
		record, err := src.Results.Result(ctx, order)
		if err != nil {
			_ = loop.visibleDuty(ctx, order.OperationID, "result_source_unknown", order.IdempotencyKey)
			failures = append(failures, fmt.Errorf("result %s: %w", order.ItemID, err))
			continue
		}
		if record.Result.OperationID != order.OperationID || record.Result.ItemID != order.ItemID || record.Result.WorkID == "" || record.Result.WorkID != work {
			_ = loop.visibleDuty(ctx, order.OperationID, "result_source_mismatch", order.IdempotencyKey)
			failures = append(failures, fmt.Errorf("result %s identity mismatch", order.ItemID))
			continue
		}
		if src.CrashHook != nil {
			src.CrashHook.Reach("before_result_saved")
		}
		if _, err := store.SaveResult(ctx, record.Result); err != nil {
			failures = append(failures, err)
			continue
		}
		_ = store.RecordResultSaveEvent(ctx, cfg.DutyAggregate, order.ItemID, record.Result.ReceiptID)
		if src.CrashHook != nil {
			src.CrashHook.Reach("after_result_saved_before_ack")
		}
		if err := store.RecordAck(ctx, cfg.DutyAggregate, order.ItemID, record.Result.ReceiptID); err != nil {
			failures = append(failures, err)
			continue
		}
		applyResult(loop, record)
	}
	return errors.Join(failures...)
}

func rehydrateResults(ctx context.Context, aggregate string, loop *Loop, store *journal.Store, source ResultSource) error {
	results, err := store.Results(ctx)
	if err != nil {
		return err
	}
	for _, saved := range results {
		record, err := source.Rehydrate(ctx, saved)
		if err != nil {
			return fmt.Errorf("rehydrate result %s: %w", saved.ReceiptID, err)
		}
		if record.Result != saved {
			return fmt.Errorf("rehydrated result %s changed", saved.ReceiptID)
		}
		applyResult(loop, record)
		if err := store.RecordAck(ctx, aggregate, saved.ItemID, saved.ReceiptID); err != nil {
			return err
		}
	}
	return nil
}

func applyResult(loop *Loop, record ResultRecord) {
	if record.ItemID == "" {
		record.ItemID = record.Result.ItemID
	}
	loop.AcceptWorkerAnswer(record.ItemID, Answer{Terminal: record.Result.EndState, Verified: record.Result.ProofSatisfied})
	if record.Evidence.Verified {
		loop.AcceptLandedEvidence(record.ItemID, record.Evidence)
	}
	if record.Base != nil {
		baseID := record.BaseItemID
		if baseID == "" {
			baseID = record.ItemID
		}
		loop.ResolveBase(baseID, *record.Base)
	}
}

func completeRun(ctx context.Context, store *journal.Store, initiative Initiative) (bool, error) {
	results, err := store.Results(ctx)
	if err != nil {
		return false, err
	}
	seen := map[string]bool{}
	for _, result := range results {
		seen[result.ItemID] = true
	}
	for _, item := range initiative.Items {
		if !seen[item.ID] {
			return false, nil
		}
	}
	return true, nil
}
