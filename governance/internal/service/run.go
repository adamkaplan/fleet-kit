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

// ResultState is the closed transport view of a result source. A running work
// item is a normal poll state, not an unknown duty.
type ResultState string

const (
	ResultStateRunning ResultState = "running"
	ResultStateResult  ResultState = "result"
)

// ResultRecord is an exact terminal result plus the saved evidence needed to
// rehydrate readiness. Implementations may only return durably sourced facts.
type ResultRecord struct {
	State      ResultState `json:"state,omitempty"`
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

// EventSource is polled before every possible dispatch, send or retry. An empty
// exact read is normal; an error is an unknown state and creates a visible duty.
type EventSource interface {
	Events(context.Context, Initiative) ([]DecisionEvent, error)
}

// CrashHook is test-only. Production commands never construct or expose one.
type CrashHook interface{ Reach(string) }

type Config struct {
	Options       Options
	Initiative    Initiative
	MaxTicks      int // test-only bound; zero means production lifetime
	PollInterval  time.Duration
	DutyAggregate string
}

type Sources struct {
	Recipient Recipient
	Results   ResultSource
	Events    EventSource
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

// Run is the single service loop used by production and the test process. A
// zero MaxTicks runs until cancellation or exact compiled completion. Test
// commands provide a positive bound explicitly.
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
	if err := rehydrateResults(ctx, cfg.DutyAggregate, loop, store, src.Results, cfg); err != nil {
		return err
	}
	var last error
	for step := 0; cfg.MaxTicks <= 0 || step < cfg.MaxTicks; step++ {
		if ctx.Err() != nil {
			return nil
		}
		blocked, eventErr := readEvents(ctx, cfg, loop, src.Events)
		if ctx.Err() != nil {
			return nil
		}
		if eventErr != nil {
			last = errors.Join(last, eventErr)
		}
		if blocked {
			if err := waitTick(ctx, cfg.PollInterval); err != nil {
				return nil
			}
			continue
		}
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
		complete, err := loop.Complete(ctx)
		if err != nil {
			return err
		}
		if complete {
			return nil
		}
		if err := waitTick(ctx, cfg.PollInterval); err != nil {
			return nil
		}
	}
	if last != nil {
		return fmt.Errorf("governance run did not complete: %w", last)
	}
	return errors.New("governance run did not complete")
}

func waitTick(ctx context.Context, interval time.Duration) error {
	if interval <= 0 {
		select {
		case <-ctx.Done():
			return ctx.Err()
		default:
			return nil
		}
	}
	timer := time.NewTimer(interval)
	defer timer.Stop()
	select {
	case <-ctx.Done():
		return ctx.Err()
	case <-timer.C:
		return nil
	}
}

func readEvents(ctx context.Context, cfg Config, loop *Loop, source EventSource) (bool, error) {
	if source == nil {
		return false, nil
	}
	events, err := source.Events(ctx, cfg.Initiative)
	if err != nil {
		var failures []error
		for _, item := range cfg.Initiative.Items {
			if dutyErr := loop.visibleDuty(ctx, item.OperationID, "event_source_unknown", initiativeIdentity(cfg.Initiative)+"::"+item.ID); dutyErr != nil {
				failures = append(failures, dutyErr)
			}
		}
		return true, errors.Join(fmt.Errorf("read events: %w", err), errors.Join(failures...))
	}
	blocked := false
	for _, event := range events {
		operationID := event.ItemID
		for _, item := range cfg.Initiative.Items {
			if item.ID == event.ItemID {
				operationID = item.OperationID
				break
			}
		}
		if event.InitiativeID != initiativeIdentity(cfg.Initiative) {
			mismatch := fmt.Errorf("event %s belongs to initiative %q, want %q", event.EventID, event.InitiativeID, initiativeIdentity(cfg.Initiative))
			return true, errors.Join(mismatch, loop.visibleDuty(ctx, operationID, "event_source_unknown", event.EventID))
		}
		decision, err := loop.ApplyEvent(ctx, event)
		if err != nil {
			if dutyErr := loop.visibleDuty(ctx, operationID, "event_source_unknown", event.EventID); dutyErr != nil {
				return true, errors.Join(err, dutyErr)
			}
			return true, err
		}
		if decision.Decision != "applied" && decision.Decision != "stored_answer" {
			blocked = true
		}
	}
	return blocked, nil
}

func initiativeIdentity(i Initiative) string {
	if i.InitiativeID != "" {
		return i.InitiativeID
	}
	return i.Goal + "::" + i.Commission + "::" + i.Revision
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

func initiativeItemKeys(cfg Config) []string {
	keys := make([]string, 0, len(cfg.Initiative.Items))
	for _, item := range cfg.Initiative.Items {
		keys = append(keys, cfg.Options.Namespace+"::"+cfg.Initiative.Goal+"/"+cfg.Initiative.Commission+"-"+item.ID+"/"+cfg.Initiative.Revision)
	}
	return keys
}

func deliverPending(ctx context.Context, cfg Config, loop *Loop, store *journal.Store, src Sources) error {
	orders, err := store.PendingOrders(ctx, initiativeItemKeys(cfg)...)
	if err != nil {
		return fmt.Errorf("read pending orders: %w", err)
	}
	var failures []error
	for _, order := range orders {
		work := order.WorkID
		if order.SubmissionState != "admitted" {
			work, err = src.Recipient.Deliver(ctx, order)
			if err != nil {
				failures = append(failures, fmt.Errorf("deliver %s: %w", order.ItemID, err))
				continue
			}
			if work == "" {
				_ = loop.visibleDuty(ctx, order.OperationID, "reconcile_result", order.IdempotencyKey)
				failures = append(failures, errors.New("admission omitted work id"))
				continue
			}
		}
		if err := readAndSaveResult(ctx, cfg, loop, store, src, order, work); err != nil {
			failures = append(failures, err)
		}
	}
	return errors.Join(failures...)
}

func readAndSaveResult(ctx context.Context, cfg Config, loop *Loop, store *journal.Store, src Sources, order journal.Order, work string) error {
	order.WorkID = work
	record, err := src.Results.Result(ctx, order)
	if err != nil {
		_ = loop.visibleDuty(ctx, order.OperationID, "result_source_unknown", order.IdempotencyKey)
		return fmt.Errorf("result %s: %w", order.ItemID, err)
	}
	if record.State == ResultStateRunning {
		return nil
	}
	if record.State != "" && record.State != ResultStateResult {
		_ = loop.visibleDuty(ctx, order.OperationID, "result_source_unknown", order.IdempotencyKey)
		return fmt.Errorf("result %s has unknown state %q", order.ItemID, record.State)
	}
	if record.Result.OperationID != order.OperationID || record.Result.ItemID != order.ItemID || record.Result.WorkID == "" || record.Result.WorkID != work {
		_ = loop.visibleDuty(ctx, order.OperationID, "result_source_mismatch", order.IdempotencyKey)
		return fmt.Errorf("result %s identity mismatch", order.ItemID)
	}
	switch record.Result.EndState {
	case "done", "failed", "cancelled", "indeterminate":
	default:
		_ = loop.visibleDuty(ctx, order.OperationID, "result_source_mismatch", order.IdempotencyKey)
		return fmt.Errorf("result %s has unknown ending %q", order.ItemID, record.Result.EndState)
	}
	if srcIsNotExactInitiative(cfg, order) {
		return fmt.Errorf("result %s order is outside the saved initiative", order.ItemID)
	}
	if src.CrashHook != nil {
		src.CrashHook.Reach("before_result_saved")
	}
	if _, err := store.SaveResult(ctx, record.Result); err != nil {
		return err
	}
	_ = store.RecordResultSaveEvent(ctx, cfg.DutyAggregate, order.ItemID, record.Result.ReceiptID)
	if src.CrashHook != nil {
		src.CrashHook.Reach("after_result_saved_before_ack")
	}
	if err := loop.RecordAck(ctx, cfg.DutyAggregate, order.ItemID, record.Result.ReceiptID); err != nil {
		return err
	}
	applyResult(loop, record)
	return nil
}

func srcIsNotExactInitiative(cfg Config, order journal.Order) bool {
	for _, key := range initiativeItemKeys(cfg) {
		if order.ItemKey == key {
			return false
		}
	}
	return true
}

func rehydrateResults(ctx context.Context, aggregate string, loop *Loop, store *journal.Store, source ResultSource, cfg Config) error {
	results, err := store.Results(ctx, initiativeItemKeys(cfg)...)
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
		if err := loop.RecordAck(ctx, aggregate, saved.ItemID, saved.ReceiptID); err != nil {
			return err
		}
	}
	return nil
}

func applyResult(loop *Loop, record ResultRecord) {
	if record.ItemID == "" {
		record.ItemID = record.Result.ItemID
	}
	loop.AcceptWorkerAnswer(record.ItemID, Answer{Terminal: record.Result.EndState, Verified: record.Result.ProofSatisfied, WorkID: record.Result.WorkID, ResultID: record.Result.ResultID, Digest: record.Result.Digest})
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
