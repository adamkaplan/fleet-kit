package service

import (
	"context"
	"errors"
	"fmt"
	"os"
	"sync"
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
type CrashHook interface{ Reach(string, *Loop) }

type Config struct {
	Options       Options
	Initiative    Initiative
	MaxTicks      int // test-only bound; zero means production lifetime
	PollInterval  time.Duration
	DutyAggregate string
	ErrorReporter func(error)
}

type Sources struct {
	Recipient Recipient
	Results   ResultSource
	Events    EventSource
	CrashHook CrashHook
}

// BlockedScope is the closed transport view of exact event fences. The wildcard
// entry represents one exact whole-initiative event; all other entries identify
// one saved item. It lets the policy loop skip only the affected item without
// weakening event identity.
type BlockedScope map[string]bool

func (b BlockedScope) Blocks(itemID string) bool { return b[itemID] || b["*"] }

func (b BlockedScope) blockAll() { b["*"] = true }

func (b BlockedScope) blockEventScope(cfg Config, itemID, scope string) {
	if scope == EventScopeInitiative {
		b.blockAll()
		return
	}
	for _, item := range cfg.Initiative.Items {
		if item.ID == itemID {
			b[itemID] = true
			return
		}
	}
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
	if src.Events == nil {
		return errors.New("event source is required")
	}
	loop, err := NewLoopWithOptionsContext(ctx, cfg.Options)
	if err != nil {
		return err
	}
	defer loop.Close()
	if src.CrashHook != nil {
		loop.SetCrashHookForTest(func(point string) { src.CrashHook.Reach(point, loop) })
	}
	if err := loop.Submit(ctx, cfg.Initiative); err != nil {
		return err
	}
	if configurable, ok := src.Recipient.(recipientConfigurer); ok {
		configurable.SetRecheck(loop.AuthorizeOrder)
		configurable.SetJournal(loop.Journal())
	}
	store := loop.Journal()
	var last error
	var tickFailed bool
	report := newErrorReporter(cfg.ErrorReporter)
	observe := func(err error) {
		if err == nil {
			return
		}
		last = err
		tickFailed = true
		report(err)
	}
	// Reconciliation, not startup, owns result rehydration. Each tick retries
	// both ACKed and unacked receipts so a transient source cannot erase exact
	// evidence or leave a terminal indeterminate result looking complete.
	for step := 0; cfg.MaxTicks <= 0 || step < cfg.MaxTicks; step++ {
		// A prior tick's repaired error is not a permanent fence. Any error in
		// this tick, however, always blocks a success return for that tick.
		if step > 0 {
			tickFailed = false
		}
		if ctx.Err() != nil {
			return ctx.Err()
		}
		blocked, eventErr := readEvents(ctx, cfg, loop, src.Events)
		if ctx.Err() != nil {
			return ctx.Err()
		}
		observe(eventErr)
		observe(reconcileUnackedResultsWithHook(ctx, cfg, loop, store, src.Results, blocked, src.CrashHook))
		if err := loop.RecoverClaimsBlocked(ctx, blocked); err != nil {
			observe(fmt.Errorf("claim recovery: %w", err))

		}
		observe(deliverPending(ctx, cfg, loop, store, src, false, blocked))
		tick := loop.TickBlocked(ctx, blocked)
		for _, err := range tick.Errors {
			observe(err)
		}
		observe(deliverPending(ctx, cfg, loop, store, src, false, blocked))
		complete, err := loop.Complete(ctx)
		if err != nil {
			return err
		}
		unacked, ackErr := store.UnackedResults(ctx, cfg.DutyAggregate, loop.ItemKeys()...)
		if ackErr != nil {
			return fmt.Errorf("read completion ACK state: %w", ackErr)
		}
		pending, dutyErr := store.OpenResultDuties(ctx, loop.ItemKeys()...)
		if dutyErr != nil {
			return fmt.Errorf("read completion result duties: %w", dutyErr)
		}
		if complete && len(unacked) == 0 && !pending && !tickFailed {
			return nil
		}
		if err := waitTick(ctx, cfg.PollInterval); err != nil {
			return err
		}
	}
	if last != nil {
		return fmt.Errorf("governance run did not complete: %w", last)
	}
	return errors.New("governance run did not complete")
}

func newErrorReporter(custom func(error)) func(error) {
	if custom == nil {
		custom = func(err error) { _, _ = fmt.Fprintln(os.Stderr, err) }
	}
	var mu sync.Mutex
	seen := map[string]int64{}
	return func(err error) {
		bucket := time.Now().Unix() / 60
		key := err.Error()
		mu.Lock()
		if seen[key] == bucket {
			mu.Unlock()
			return
		}
		// Keep a fixed-size sink even if a broken source emits changing signatures.
		if len(seen) >= 64 {
			for k := range seen {
				delete(seen, k)
				break
			}
		}
		seen[key] = bucket
		// Retain only the current and previous bucket to keep this sink bounded.
		for k, b := range seen {
			if b < bucket-1 {
				delete(seen, k)
			}
		}
		mu.Unlock()
		custom(err)
	}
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

func readEvents(ctx context.Context, cfg Config, loop *Loop, source EventSource) (BlockedScope, error) {
	if source == nil {
		return nil, errors.New("event source is required")
	}
	events, err := source.Events(ctx, cfg.Initiative)
	if err != nil {
		var failures []error
		for _, item := range cfg.Initiative.Items {
			if dutyErr := loop.visibleDuty(ctx, item.OperationID, "event_source_unknown", initiativeIdentity(cfg.Initiative)+"::"+item.ID); dutyErr != nil {
				failures = append(failures, dutyErr)
			}
		}
		blocked := BlockedScope{}
		for _, item := range cfg.Initiative.Items {
			blocked[item.ID] = true
		}
		return blocked, errors.Join(fmt.Errorf("read events: %w", err), errors.Join(failures...))
	}
	blocked := BlockedScope{}
	var failures []error
	for _, event := range events {
		if event.Scope == "" {
			event.Scope = EventScopeItem
		}
		operationID := event.ItemID
		knownItem := false
		for _, item := range cfg.Initiative.Items {
			if item.ID == event.ItemID {
				operationID = item.OperationID
				knownItem = true
				break
			}
		}
		if event.InitiativeID != initiativeIdentity(cfg.Initiative) {
			mismatch := fmt.Errorf("event %s belongs to initiative %q, want %q", event.EventID, event.InitiativeID, initiativeIdentity(cfg.Initiative))
			if knownItem {
				blocked[event.ItemID] = true
			}
			failures = append(failures, errors.Join(mismatch, loop.visibleDuty(ctx, operationID, "event_source_unknown", event.EventID)))
			continue
		}
		if event.Scope == EventScopeItem && !knownItem {
			failures = append(failures, errors.Join(ErrUnknownEventItem, loop.visibleDuty(ctx, operationID, "unknown_event_item", event.EventID)))
			continue
		}
		decision, err := loop.ApplyEvent(ctx, event)
		if err != nil {
			if event.Scope == EventScopeInitiative || event.ItemID == "" {
				blocked.blockAll()
			} else {
				blocked[event.ItemID] = true
			}
			failures = append(failures, errors.Join(err, loop.visibleDuty(ctx, operationID, "event_source_unknown", event.EventID)))
			continue
		}
		effect, effectErr := eventEffect(decision.Kind)
		if effectErr != nil {
			blocked.blockEventScope(cfg, event.ItemID, event.Scope)
			failures = append(failures, errors.Join(effectErr, loop.visibleDuty(ctx, operationID, "event_source_unknown", event.EventID)))
			continue
		}
		if effect != "none" || (decision.Decision != "applied" && decision.Decision != "stored_answer") {
			blocked.blockEventScope(cfg, event.ItemID, event.Scope)
		}
	}
	return blocked, errors.Join(failures...)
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
	if cfg.MaxTicks == 0 && cfg.PollInterval <= 0 {
		return errors.New("production run requires a positive poll interval")
	}
	return nil
}

// initiativeItemKeys is a package-local compatibility adapter for adjacent
// fixtures. Production reads keys only from the submitted Loop.
func initiativeItemKeys(cfg Config) []string {
	keys := make([]string, 0, len(cfg.Initiative.Items))
	for _, item := range cfg.Initiative.Items {
		keys = append(keys, journal.ItemKey(journal.ItemKeyIdentity{Namespace: cfg.Options.Namespace, InitiativeID: cfg.Initiative.InitiativeID, Goal: cfg.Initiative.Goal, Commission: cfg.Initiative.Commission, InitiativeRevision: cfg.Initiative.Revision, PlanDigest: cfg.Initiative.PlanDigest, GraphRevision: cfg.Initiative.GraphRevision, ItemID: item.ID, ItemRevision: item.Revision, OperationID: item.OperationID, Assignment: item.Operation.Assignment, Role: item.Operation.Role, RunningNumber: item.Operation.RunningNumber}))
	}
	return keys
}

func deliverPending(ctx context.Context, cfg Config, loop *Loop, store *journal.Store, src Sources, resultsOnly bool, blocked BlockedScope) error {
	orders, err := store.PendingOrders(ctx, loop.ItemKeys()...)
	if err != nil {
		return fmt.Errorf("read pending orders: %w", err)
	}
	var failures []error
	for _, order := range orders {
		if resultsOnly && order.SubmissionState != "admitted" {
			continue
		}
		work := order.WorkID
		if order.SubmissionState != "admitted" {
			if resultsOnly || blocked.Blocks(order.ItemID) {
				continue
			}
			work, err = src.Recipient.Deliver(ctx, order)
			if err != nil {
				if errors.Is(err, delivery.ErrAlreadyTerminal) {
					continue
				}
				failures = append(failures, fmt.Errorf("deliver %s: %w", order.ItemID, err))
				continue
			}
			if work == "" {
				dutyErr := visibleResultDuty(ctx, loop, order.OperationID, "reconcile_result", order.IdempotencyKey)
				failures = append(failures, errors.Join(errors.New("admission omitted work id"), dutyErr))
				continue
			}
		}
		if err := readAndSaveResult(ctx, cfg, loop, store, src, order, work, !blocked.Blocks(order.ItemID)); err != nil {
			failures = append(failures, err)
		}
	}
	return errors.Join(failures...)
}

func readAndSaveResult(ctx context.Context, cfg Config, loop *Loop, store *journal.Store, src Sources, order journal.Order, work string, ack bool) error {
	order.WorkID = work
	record, err := src.Results.Result(ctx, order)
	if err != nil {
		dutyErr := visibleResultDuty(ctx, loop, order.OperationID, "result_source_unknown", order.IdempotencyKey)
		return errors.Join(fmt.Errorf("result %s: %w", order.ItemID, err), dutyErr)
	}
	if record.State == ResultStateRunning {
		return nil
	}
	if record.State != "" && record.State != ResultStateResult {
		dutyErr := visibleResultDuty(ctx, loop, order.OperationID, "result_source_unknown", order.IdempotencyKey)
		return errors.Join(fmt.Errorf("result %s has unknown state %q", order.ItemID, record.State), dutyErr)
	}
	if record.Result.OperationID != order.OperationID || record.Result.ItemID != order.ItemID || record.Result.WorkID == "" || record.Result.WorkID != work {
		dutyErr := visibleResultDuty(ctx, loop, order.OperationID, "result_source_mismatch", order.IdempotencyKey)
		return errors.Join(fmt.Errorf("result %s identity mismatch", order.ItemID), dutyErr)
	}
	out, classifyErr := loop.kernel.Call(ctx, "gov.result_terminal", mustJSON(map[string]any{
		"receipt_id": record.Result.ReceiptID, "operation_id": record.Result.OperationID,
		"item_id": record.Result.ItemID, "work_id": record.Result.WorkID,
		"result_id": record.Result.ResultID, "result_digest": record.Result.Digest,
		"end_state": record.Result.EndState,
	}))
	if classifyErr != nil {
		return errors.Join(fmt.Errorf("classify received result %s: %w", order.ItemID, classifyErr), visibleResultDuty(ctx, loop, order.OperationID, "reconcile_result", order.IdempotencyKey))
	}
	terminal, terminalState, decodeErr := decodeKernelTerminalResult(out)
	if decodeErr != nil {
		dutyErr := visibleResultDuty(ctx, loop, order.OperationID, "result_source_mismatch", order.IdempotencyKey)
		return errors.Join(fmt.Errorf("classify result %s: %w", order.ItemID, decodeErr), dutyErr)
	}
	if !terminal {
		dutyErr := visibleResultDuty(ctx, loop, order.OperationID, "result_source_mismatch", order.IdempotencyKey)
		return errors.Join(fmt.Errorf("result %s is not terminal", order.ItemID), dutyErr)
	}
	record.Result.EndState = terminalState
	if srcIsNotExactInitiative(loop, order) {
		return errors.Join(fmt.Errorf("result %s order is outside the saved initiative", order.ItemID), visibleResultDuty(ctx, loop, order.OperationID, "result_source_mismatch", order.IdempotencyKey))
	}
	if src.CrashHook != nil {
		src.CrashHook.Reach("before_result_saved", loop)
	}
	if _, err := store.SaveResult(ctx, record.Result); err != nil {
		return errors.Join(err, visibleResultDuty(ctx, loop, order.OperationID, "reconcile_result", order.IdempotencyKey+"::"+record.Result.ReceiptID))
	}
	// Readiness consumes the exact durable result even when the following event
	// marker or ACK is fenced. This is the recovery input for later ticks.
	applyResult(loop, record)
	if err := store.RecordResultSaveEvent(ctx, cfg.DutyAggregate, order.ItemID, record.Result.ReceiptID); err != nil {
		dutyErr := visibleResultDuty(ctx, loop, order.OperationID, "reconcile_result", order.IdempotencyKey+"::"+record.Result.ReceiptID)
		return errors.Join(fmt.Errorf("record result save event %s: %w", order.ItemID, err), dutyErr)
	}
	if src.CrashHook != nil {
		src.CrashHook.Reach("after_result_saved_before_ack", loop)
	}
	if record.Result.EndState == "failed" || record.Result.EndState == "cancelled" || record.Result.EndState == "indeterminate" {
		stable := order.IdempotencyKey + "::" + order.OperationID + "::" + record.Result.EndState + "::" + record.Result.ResultID + "::" + record.Result.ReceiptID
		if err := visibleResultDuty(ctx, loop, order.OperationID, resultOutcomeDutyKind(record.Result.EndState), stable); err != nil {
			return fmt.Errorf("record %s visible duty: %w", record.Result.EndState, err)
		}
	}
	if ack {
		if err := loop.RecordAck(ctx, cfg.DutyAggregate, order.ItemID, record.Result.ReceiptID); err != nil {
			dutyErr := visibleAckRecoveryDuty(ctx, loop, order.OperationID, err, order.IdempotencyKey+"::"+record.Result.ReceiptID)
			return errors.Join(fmt.Errorf("record ack %s: %w", order.ItemID, err), dutyErr)
		}
		if src.CrashHook != nil {
			src.CrashHook.Reach("after_ack_committed_before_result_duties_closed", loop)
		}
		if err := closeResultDuties(ctx, cfg, loop, order, record.Result.ReceiptID); err != nil {
			return err
		}
	} else {
		if err := visibleResultDuty(ctx, loop, order.OperationID, "result_event_blocked", order.IdempotencyKey+"::"+record.Result.ReceiptID); err != nil {
			return fmt.Errorf("record event-blocked duty %s: %w", order.ItemID, err)
		}
	}
	return nil
}

func srcIsNotExactInitiative(loop *Loop, order journal.Order) bool {
	for _, key := range loop.ItemKeys() {
		if order.ItemKey == key {
			return false
		}
	}
	return true
}

func ensureResultOutcomeDuty(ctx context.Context, loop *Loop, order journal.Order, result journal.Result) error {
	if result.EndState != "failed" && result.EndState != "cancelled" && result.EndState != "indeterminate" {
		return nil
	}
	stable := order.IdempotencyKey + "::" + result.OperationID + "::" + result.EndState + "::" + result.ResultID + "::" + result.ReceiptID
	return visibleResultDuty(ctx, loop, result.OperationID, resultOutcomeDutyKind(result.EndState), stable)
}

func resultOutcomeDutyKind(state string) string {
	switch state {
	case "failed":
		return "result_failed"
	case "cancelled":
		return "result_cancelled"
	case "indeterminate":
		return "result_indeterminate"
	default:
		return "result_source_mismatch"
	}
}

func visibleResultDuty(ctx context.Context, loop *Loop, operationID, kind, stable string) error {
	if !journal.IsResultRecoveryDutyKind(kind) {
		return fmt.Errorf("result recovery duty kind is not in the closed family: %q", kind)
	}
	return loop.visibleDuty(ctx, operationID, kind, stable)
}

func visibleAckRecoveryDuty(ctx context.Context, loop *Loop, operationID string, cause error, stable string) error {
	var policyUnknown *delivery.PolicyUnknownError
	code := ""
	if errors.As(cause, &policyUnknown) && policyUnknown.Kind != "" {
		code = policyUnknown.Kind
	}
	if code == "" {
		code = dispatchErrorCode(cause)
	}
	if code == "governance_unknown" {
		switch {
		case errors.Is(cause, context.DeadlineExceeded):
			code = "command_deadline_exceeded"
		case errors.Is(cause, delivery.ErrPolicyUnknown):
			code = "policy_unknown"
		default:
			code = "ack_io_unknown"
		}
	}
	kind, err := journal.ResultAckRecoveryDutyKind(code)
	if err != nil {
		kind, _ = journal.ResultAckRecoveryDutyKind("governance_unknown")
	}
	return errors.Join(loop.visibleDuty(ctx, operationID, kind, stable), err)
}

func closeResultDuties(ctx context.Context, cfg Config, loop *Loop, order journal.Order, receipt string) error {
	// Stable aggregates and stable keys are exact. No aggregate, event, approval
	// or transport duty is consumed outside these receipt recovery identities.
	for _, stable := range []string{order.IdempotencyKey, order.IdempotencyKey + "::" + receipt} {
		if err := loop.Journal().CloseResultRecoveryDuties(ctx, cfg.Options.Namespace+"::run-duty::"+stable, stable); err != nil {
			return fmt.Errorf("close result recovery duties %s: %w", order.ItemID, err)
		}
	}
	return nil
}

func reconcileUnackedResults(ctx context.Context, cfg Config, loop *Loop, store *journal.Store, source ResultSource, blocked BlockedScope) error {
	return reconcileUnackedResultsWithHook(ctx, cfg, loop, store, source, blocked, nil)
}

func reconcileUnackedResultsWithHook(ctx context.Context, cfg Config, loop *Loop, store *journal.Store, source ResultSource, blocked BlockedScope, hook CrashHook) error {
	acked, err := store.AckedResults(ctx, cfg.DutyAggregate, loop.ItemKeys()...)
	if err != nil {
		return fmt.Errorf("read committed ACKs: %w", err)
	}
	var failures []error
	for _, row := range acked {
		record, rehydrateErr := source.Rehydrate(ctx, row.Result)
		if rehydrateErr != nil {
			failures = append(failures, errors.Join(fmt.Errorf("rehydrate ACKed result %s: %w", row.Result.ReceiptID, rehydrateErr), visibleResultDuty(ctx, loop, row.Order.OperationID, "reconcile_result", row.Order.IdempotencyKey+"::"+row.Result.ReceiptID)))
			continue
		}
		if record.Result != row.Result {
			failures = append(failures, errors.Join(fmt.Errorf("rehydrated ACKed result %s changed", row.Result.ReceiptID), visibleResultDuty(ctx, loop, row.Order.OperationID, "result_source_mismatch", row.Order.IdempotencyKey+"::"+row.Result.ReceiptID)))
			continue
		}
		applyResult(loop, record)
		if outcomeErr := ensureResultOutcomeDuty(ctx, loop, row.Order, row.Result); outcomeErr != nil {
			failures = append(failures, fmt.Errorf("restore result outcome duty %s: %w", row.Result.ReceiptID, outcomeErr))
			continue
		}
		if closeErr := closeResultDuties(ctx, cfg, loop, row.Order, row.Result.ReceiptID); closeErr != nil {
			failures = append(failures, closeErr)
		}
	}
	rows, err := store.UnackedResults(ctx, cfg.DutyAggregate, loop.ItemKeys()...)
	if err != nil {
		failures = append(failures, fmt.Errorf("read unacked results: %w", err))
		return errors.Join(failures...)
	}
	for _, row := range rows {
		record, rehydrateErr := source.Rehydrate(ctx, row.Result)
		if rehydrateErr != nil {
			failures = append(failures, errors.Join(fmt.Errorf("rehydrate result %s: %w", row.Result.ReceiptID, rehydrateErr), visibleResultDuty(ctx, loop, row.Order.OperationID, "reconcile_result", row.Order.IdempotencyKey+"::"+row.Result.ReceiptID)))
			continue
		}
		if record.Result != row.Result {
			failures = append(failures, errors.Join(fmt.Errorf("rehydrated result %s changed", row.Result.ReceiptID), visibleResultDuty(ctx, loop, row.Order.OperationID, "result_source_mismatch", row.Order.IdempotencyKey+"::"+row.Result.ReceiptID)))
			continue
		}
		applyResult(loop, record)
		if outcomeErr := ensureResultOutcomeDuty(ctx, loop, row.Order, row.Result); outcomeErr != nil {
			failures = append(failures, fmt.Errorf("restore result outcome duty %s: %w", row.Result.ReceiptID, outcomeErr))
			continue
		}
		if saveErr := store.RecordResultSaveEvent(ctx, cfg.DutyAggregate, row.Result.ItemID, row.Result.ReceiptID); saveErr != nil {
			failures = append(failures, errors.Join(fmt.Errorf("record result save event %s: %w", row.Result.ItemID, saveErr), visibleResultDuty(ctx, loop, row.Order.OperationID, "reconcile_result", row.Order.IdempotencyKey+"::"+row.Result.ReceiptID)))
			continue
		}
		if blocked.Blocks(row.Result.ItemID) {
			if dutyErr := visibleResultDuty(ctx, loop, row.Order.OperationID, "result_event_blocked", row.Order.IdempotencyKey+"::"+row.Result.ReceiptID); dutyErr != nil {
				failures = append(failures, dutyErr)
			}
			continue
		}
		if ackErr := loop.RecordAck(ctx, cfg.DutyAggregate, row.Result.ItemID, row.Result.ReceiptID); ackErr != nil {
			failures = append(failures, errors.Join(fmt.Errorf("record ack %s: %w", row.Result.ItemID, ackErr), visibleAckRecoveryDuty(ctx, loop, row.Order.OperationID, ackErr, row.Order.IdempotencyKey+"::"+row.Result.ReceiptID)))
			continue
		}
		if hook != nil {
			hook.Reach("after_unacked_ack_committed_before_result_duties_closed", loop)
		}
		if closeErr := closeResultDuties(ctx, cfg, loop, row.Order, row.Result.ReceiptID); closeErr != nil {
			failures = append(failures, closeErr)
		}
	}
	return errors.Join(failures...)
}

func rehydrateResults(ctx context.Context, loop *Loop, store *journal.Store, source ResultSource) error {
	results, err := store.Results(ctx, loop.ItemKeys()...)
	if err != nil {
		return err
	}
	var failures []error
	for _, saved := range results {
		record, err := source.Rehydrate(ctx, saved)
		if err != nil {
			failures = append(failures, fmt.Errorf("rehydrate result %s: %w", saved.ReceiptID, err))
			continue
		}
		if record.Result != saved {
			failures = append(failures, fmt.Errorf("rehydrated result %s changed", saved.ReceiptID))
			continue
		}
		applyResult(loop, record)
	}
	// Rehydration applies durable readiness only. Event scope and the exact ACK
	// lease are reconciled by each normal tick after event ingestion.
	return errors.Join(failures...)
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
