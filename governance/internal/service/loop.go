// Package service is the I/O shell around the compiled governance decisions.
package service

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"sort"
	"sync"
	"time"

	"example.com/acme-org/fleet-kit/governance/internal/delivery"
	"example.com/acme-org/fleet-kit/governance/internal/journal"
	"example.com/acme-org/fleet-kit/governance/internal/kernel"
)

var ErrKernelUnavailable = errors.New("governance kernel unavailable")
var ErrApprovalRequired = codeError("approval_required")
var ErrMissingSavedRecord = codeError("missing_saved_record")
var ErrHolderLeaseMissing = codeError("holder_lease_missing")
var ErrHolderLeaseExpired = codeError("holder_lease_expired")
var ErrHolderGenerationStale = codeError("holder_generation_stale")
var ErrHolderUnattested = codeError("holder_unattested")

// CodedError keeps policy/kernel error names exact and machine-checkable.
type CodedError struct{ Code string }

func (e *CodedError) Error() string     { return e.Code }
func (e *CodedError) CodeValue() string { return e.Code }
func (e *CodedError) Is(target error) bool {
	t, ok := target.(*CodedError)
	return ok && t.Code == e.Code
}
func codeError(code string) error { return &CodedError{Code: code} }

type OperationRecord struct {
	Assignment, Item, ItemRevision, Role string
	RunningNumber                        int64
}
type Item struct {
	ID, OperationID, SpecSHA256, RequiresLanding                                                       string
	Commission, Revision, Repository, RequiredBaseRef, LandingDestination, ProofKind, ProofRequirement string
	Priority                                                                                           int
	Operation                                                                                          OperationRecord
}
type GraphEdge struct {
	Dependent, Predecessor, RequiredRepo, RequiredLandingDestination, RequiredBaseRef string
}
type Initiative struct {
	InitiativeID                           string
	Goal, Commission, Revision, PlanDigest string
	GraphRevision                          int64
	Assignment                             string
	Items                                  []Item
	Edges                                  []GraphEdge
	PermittedItems                         []string
}
type Options struct {
	KernelPath, DatabaseURL, Namespace, ApprovalPlanDigest, AuthorityID, ApproverID, AssessorID string
	ApprovalKey                                                                                 string
	KnownAuthorities                                                                            []string
	GraphRevision                                                                               int64
	PermissionExpiry                                                                            int64
	PermissionWithdrawn                                                                         bool
	NowEpochS                                                                                   int64 // deprecated fixture compatibility; production ignores it
	Clock                                                                                       func() time.Time
	RecipientSocket                                                                             string
	HolderID                                                                                    string
	HolderGeneration, ActiveHolderGeneration                                                    int64
	ActiveHolderID                                                                              string
	HolderAttested                                                                              bool
	HolderLeaseExpiresEpochS                                                                    int64
	InitialBases                                                                                map[string]ResolvedBase
	MandateID                                                                                   string
	GrantVersion                                                                                int64
	MandateInput                                                                                json.RawMessage
}
type Answer struct {
	Terminal, WorkID, ResultID, Digest string
	Verified                           bool
}
type LandingEvidence struct {
	Verified                                                                       bool
	Destination, Revision, OperationID, SpecSHA256, Goal, Commission, ItemRevision string
}
type ResolvedBase struct{ Tip, Repository, BaseRef, AncestryProof, OperationID, SpecSHA256 string }
type TickResult struct {
	ReadyItemIDs []string
	Decisions    map[string]string
	Errors       []error
}
type Loop struct {
	mu               sync.Mutex
	opts             Options
	store            *journal.Store
	kernel           *kernel.Client
	initiative       *Initiative
	answers          map[string]Answer
	landed           map[string]LandingEvidence
	bases            map[string]ResolvedBase
	orders           map[string]bool
	permissionEvents map[string][]journal.Event
	holderEvents     map[string][]journal.Event
	ticks            int
	crashHook        func(string)
	injectedClock    bool
}

// NewLoopWithOptions accepts the legacy Options-only form and the context-first
// production form. Startup cancellation is carried through both owned children.
func NewLoopWithOptions(first any, rest ...Options) (*Loop, error) {
	var ctx context.Context
	var o Options
	switch typed := first.(type) {
	case Options:
		if len(rest) != 0 {
			return nil, errors.New("invalid loop startup arguments")
		}
		ctx, o = context.Background(), typed
	case context.Context:
		if len(rest) != 1 {
			return nil, errors.New("context-first loop startup requires options")
		}
		ctx, o = typed, rest[0]
	default:
		return nil, errors.New("invalid loop startup arguments")
	}
	return newLoopWithOptionsContext(ctx, o)
}

func NewLoopWithOptionsContext(ctx context.Context, o Options) (*Loop, error) {
	return newLoopWithOptionsContext(ctx, o)
}

func newLoopWithOptionsContext(ctx context.Context, o Options) (*Loop, error) {
	if ctx == nil {
		ctx = context.Background()
	}
	startup, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()
	kc, err := kernel.NewClientContext(startup, o.KernelPath)
	if err != nil {
		return nil, fmt.Errorf("%w: %v", ErrKernelUnavailable, err)
	}
	st, err := journal.Open(startup, o.DatabaseURL)
	if err != nil {
		_ = kc.Close()
		return nil, err
	}
	injectedClock := o.Clock != nil
	if o.Clock == nil {
		o.Clock = time.Now
	}
	return &Loop{opts: o, store: st, kernel: kc, answers: map[string]Answer{}, landed: map[string]LandingEvidence{}, bases: map[string]ResolvedBase{}, orders: map[string]bool{}, permissionEvents: map[string][]journal.Event{}, holderEvents: map[string][]journal.Event{}, injectedClock: injectedClock}, nil
}
func (l *Loop) SetCrashHookForTest(hook func(string)) { l.crashHook = hook }
func (l *Loop) Journal() *journal.Store               { return l.store }
func (l *Loop) Options() Options                      { return l.opts }
func (l *Loop) now() time.Time                        { return l.opts.Clock() }
func (l *Loop) nowEpoch() int64                       { return l.now().Unix() }
func (l *Loop) ackClockEpochForSQL() int64 {
	if l.injectedClock {
		return l.nowEpoch()
	}
	return 0
}

func validateSavedInitiative(i Initiative) error {
	if i.InitiativeID == "" || i.Goal == "" || i.Commission == "" || i.Revision == "" || i.PlanDigest == "" || i.GraphRevision < 1 || i.Assignment == "" || len(i.Items) == 0 || len(i.PermittedItems) == 0 {
		return errors.New("initiative saved identity and graph are incomplete")
	}
	for _, item := range i.Items {
		if item.ID == "" || item.OperationID == "" || item.SpecSHA256 == "" || item.Commission == "" || item.Revision == "" || item.Repository == "" || item.RequiredBaseRef == "" || item.LandingDestination == "" || item.Priority < 1 || item.ProofKind == "" || item.ProofRequirement == "" || item.Operation.Assignment == "" || item.Operation.Item != item.ID || item.Operation.ItemRevision != item.Revision || item.Operation.Role == "" || item.Operation.RunningNumber < 1 {
			return fmt.Errorf("item %q saved graph or operation is incomplete", item.ID)
		}
	}
	return nil
}

func (l *Loop) Submit(ctx context.Context, i Initiative) error {
	l.mu.Lock()
	defer l.mu.Unlock()
	if err := validateSavedInitiative(i); err != nil {
		return err
	}
	l.initiative = &i
	applied, err := l.store.ReadAppliedEvents(ctx, i.InitiativeID)
	if err != nil {
		return fmt.Errorf("rehydrate initiative events: %w", err)
	}
	for _, event := range applied {
		if err := l.applyEventEffectLocked(event); err != nil {
			return fmt.Errorf("rehydrate event %q: %w", event.EventID, err)
		}
	}
	for id, base := range l.opts.InitialBases {
		if !validBase(i, id, base) {
			return fmt.Errorf("saved base %q is incomplete or does not match the initiative", id)
		}
		l.bases[id] = base
	}
	return nil
}
func validBase(i Initiative, id string, b ResolvedBase) bool {
	for _, item := range i.Items {
		if item.ID == id {
			return b.Tip != "" && b.Repository == item.Repository && b.BaseRef == item.RequiredBaseRef && b.OperationID == item.OperationID && b.SpecSHA256 == item.SpecSHA256
		}
	}
	return false
}
func (l *Loop) Close() error {
	e1 := l.store.Close()
	e2 := l.kernel.Close()
	if e1 != nil {
		return e1
	}
	return e2
}
func (l *Loop) AcceptWorkerAnswer(id string, a Answer) {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.answers[id] = a
}
func (l *Loop) AcceptLandedEvidence(id string, e LandingEvidence) {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.landed[id] = e
}
func (l *Loop) ResolveBase(id string, b ResolvedBase) {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.bases[id] = b
}
func (l *Loop) OrderCount() int { l.mu.Lock(); defer l.mu.Unlock(); return len(l.orders) }

func (l *Loop) initiativeItemKeysLocked() []string {
	if l.initiative == nil {
		return nil
	}
	keys := make([]string, 0, len(l.initiative.Items))
	for _, item := range l.initiative.Items {
		keys = append(keys, l.itemKey(item))
	}
	return keys
}
func (l *Loop) ItemKeys() []string {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.initiativeItemKeysLocked()
}

// initiativeItemKeys is retained for adjacent package tests already holding
// the service lock convention; ItemKeys is the lock-safe production API.
func (l *Loop) initiativeItemKeys() []string { return l.initiativeItemKeysLocked() }
func (l *Loop) permittedItem(id string) bool {
	for _, candidate := range l.initiative.PermittedItems {
		if candidate == id {
			return true
		}
	}
	return false
}

// Complete asks the compiled completion rule about exact saved facts. A row,
// item name, or transient worker statement cannot complete the initiative.
func (l *Loop) Complete(ctx context.Context) (bool, error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.initiative == nil {
		return false, errors.New("initiative is not loaded")
	}
	facts, err := l.facts(ctx)
	if err != nil {
		return false, err
	}
	params := map[string]any{"graph": l.graph(), "facts": facts, "stored_acceptance": nil, "caretaker_statement": ""}
	out, err := l.kernel.Call(ctx, "gov.step_settle", mustJSON(params))
	if err != nil {
		return false, fmt.Errorf("evaluate exact completion: %w", err)
	}
	var decision struct {
		Accepted bool `json:"accepted"`
	}
	if err := json.Unmarshal(out, &decision); err != nil {
		return false, fmt.Errorf("decode exact completion: %w", err)
	}
	return decision.Accepted, nil
}

func (l *Loop) RecoverClaims(ctx context.Context) error { return l.RecoverClaimsBlocked(ctx, nil) }
func (l *Loop) RecoverClaimsBlocked(ctx context.Context, blocked BlockedScope) error {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.initiative == nil {
		return ErrMissingSavedRecord
	}
	claims, err := l.store.Claims(ctx, l.initiativeItemKeys()...)
	if err != nil {
		return err
	}
	for _, claim := range claims {
		terminal, err := l.kernelHasTerminalResult(ctx, claim.ItemKey)
		if err != nil {
			return fmt.Errorf("classify recovered result: %w", err)
		}
		if !l.hasItem(claim.ItemID) || blocked.Blocks(claim.ItemID) || terminal {
			continue
		}
		graph, facts, bases, evidence, inputErr := l.inputs(ctx)
		if inputErr == nil {
			_, inputErr = l.tryDispatch(ctx, claim.ItemID, graph, facts, bases, evidence)
		}
		if inputErr != nil {
			code := dispatchErrorCode(inputErr)
			if dutyErr := l.visibleDuty(ctx, claim.OperationID, code, claim.ItemKey); dutyErr != nil {
				return errors.Join(inputErr, dutyErr)
			}
			continue
		}
		if dutyErr := l.closeVisibleDuty(ctx, claim.ItemKey); dutyErr != nil {
			return dutyErr
		}
	}
	return nil
}
func (l *Loop) visibleDuty(ctx context.Context, operationID, kind, stableKey string) error {
	if kind == "" {
		kind = "governance_unknown"
	}
	aggregate := l.opts.Namespace + "::run-duty::" + stableKey
	return l.store.SaveVisibleDuty(ctx, aggregate, journal.Duty{DutyID: aggregate + "::visible", OperationID: operationID, Kind: kind, Owner: "governance-service", StableKey: stableKey, AvailableAt: l.now()})
}
func (l *Loop) closeVisibleDuty(ctx context.Context, stableKey string) error {
	return l.store.CloseDutyForStableKey(ctx, l.opts.Namespace+"::run-duty::"+stableKey, stableKey)
}
func dispatchErrorCode(err error) string {
	if err == nil {
		return ""
	}
	for target, code := range map[error]string{
		ErrHolderLeaseMissing: "holder_lease_missing", ErrHolderLeaseExpired: "holder_lease_expired",
		ErrHolderGenerationStale: "holder_generation_stale", ErrHolderUnattested: "holder_unattested", ErrApprovalRequired: "approval_required",
		ErrMissingSavedRecord: "missing_saved_record", delivery.ErrLookupRequired: "recipient_lookup_required",
	} {
		if errors.Is(err, target) {
			return code
		}
	}
	var coded interface{ CodeValue() string }
	if errors.As(err, &coded) {
		return coded.CodeValue()
	}
	var ce *CodedError
	if errors.As(err, &ce) {
		return ce.Code
	}
	return "governance_unknown"
}

func (l *Loop) Tick(ctx context.Context) TickResult { return l.TickBlocked(ctx, nil) }
func (l *Loop) TickBlocked(ctx context.Context, blocked BlockedScope) TickResult {
	l.mu.Lock()
	defer l.mu.Unlock()
	r := TickResult{Decisions: map[string]string{}}
	if l.initiative == nil {
		r.Errors = append(r.Errors, ErrMissingSavedRecord)
		return r
	}
	graph, facts, bases, evidence, err := l.inputs(ctx)
	if err != nil {
		r.Errors = append(r.Errors, err)
		return r
	}
	ids := make([]string, 0, len(l.initiative.PermittedItems))
	for _, id := range l.initiative.PermittedItems {
		if !blocked.Blocks(id) {
			ids = append(ids, id)
		}
	}
	claims, err := l.store.Claims(ctx, l.initiativeItemKeys()...)
	if err != nil {
		r.Errors = append(r.Errors, fmt.Errorf("read existing claims: %w", err))
		return r
	}
	params := map[string]any{"graph": graph, "evidences": evidence, "resolved_bases": bases, "completion_facts": facts, "claimed_ids": claimIDs(claims), "permitted_ids": ids}
	raw, err := json.Marshal(params)
	if err != nil {
		r.Errors = append(r.Errors, fmt.Errorf("encode readiness: %w", err))
		return r
	}
	got, callErr := l.kernel.Call(ctx, "gov.ready_and_choose", raw)
	if callErr != nil {
		r.Errors = append(r.Errors, fmt.Errorf("ready_and_choose: %w", callErr))
		return r
	}
	var ready struct {
		ReadyIDs []string `json:"ready_ids"`
		ChosenID string   `json:"chosen_id"`
	}
	if err := json.Unmarshal(got, &ready); err != nil {
		r.Errors = append(r.Errors, fmt.Errorf("decode ready_and_choose: %w", err))
		return r
	}
	r.ReadyItemIDs = append(r.ReadyItemIDs, ready.ReadyIDs...)
	seenReady := map[string]bool{}
	for _, id := range r.ReadyItemIDs {
		seenReady[id] = true
	}
	for _, claim := range claims {
		takeover := claim.HolderID != l.opts.HolderID || claim.HolderGen != l.opts.HolderGeneration
		_, orderErr := l.store.OrderForItemKey(ctx, claim.ItemKey)
		recoverable := errors.Is(orderErr, journal.ErrOrderNotFound)
		if orderErr != nil && !recoverable {
			r.Errors = append(r.Errors, fmt.Errorf("read claimed order: %w", orderErr))
			continue
		}
		terminal, terminalErr := l.kernelHasTerminalResult(ctx, claim.ItemKey)
		if terminalErr != nil {
			r.Errors = append(r.Errors, fmt.Errorf("classify claimed result: %w", terminalErr))
			continue
		}
		if !seenReady[claim.ItemID] && !blocked.Blocks(claim.ItemID) && !terminal && l.permittedItem(claim.ItemID) && (takeover || recoverable) {
			r.ReadyItemIDs = append(r.ReadyItemIDs, claim.ItemID)
			seenReady[claim.ItemID] = true
		}
	}
	sort.Strings(r.ReadyItemIDs)
	for _, item := range l.initiative.Items {
		if blocked.Blocks(item.ID) || l.permittedItem(item.ID) {
			continue
		}
		if dutyErr := l.visibleDuty(ctx, item.OperationID, "choice_not_permitted", l.itemKey(item)); dutyErr != nil {
			r.Errors = append(r.Errors, dutyErr)
		}
	}
	for _, id := range r.ReadyItemIDs {
		if blocked.Blocks(id) || l.orders[id] {
			continue
		}
		dispatched, dispatchErr := l.tryDispatch(ctx, id, graph, facts, bases, evidence)
		if dispatchErr != nil {
			r.Errors = append(r.Errors, dispatchErr)
			item, _ := l.item(id)
			if dutyErr := l.visibleDuty(ctx, item.OperationID, dispatchErrorCode(dispatchErr), l.itemKey(item)); dutyErr != nil {
				r.Errors = append(r.Errors, dutyErr)
			}
			continue
		}
		if dispatched {
			r.Decisions[id] = "send"
			item, _ := l.item(id)
			if dutyErr := l.closeVisibleDuty(ctx, l.itemKey(item)); dutyErr != nil {
				r.Errors = append(r.Errors, dutyErr)
			}
		}
	}
	l.ticks++
	return r
}
func claimIDs(claims []journal.Claim) []string {
	ids := make([]string, 0, len(claims))
	for _, claim := range claims {
		ids = append(ids, claim.ItemID)
	}
	return ids
}
func (l *Loop) hasItem(id string) bool { _, ok := l.item(id); return ok }
func (l *Loop) item(id string) (Item, bool) {
	for _, item := range l.initiative.Items {
		if item.ID == id {
			return item, true
		}
	}
	return Item{}, false
}

func (l *Loop) tryDispatch(ctx context.Context, id string, graph any, facts, bases, evidence []any) (bool, error) {
	item, ok := l.item(id)
	if !ok {
		return false, fmt.Errorf("%w: item %s", ErrMissingSavedRecord, id)
	}
	if !l.permittedItem(id) {
		return false, codeError("choice_not_permitted")
	}
	base := l.baseJSONFor(id)
	if base == nil {
		return false, fmt.Errorf("%w: base for %s", ErrMissingSavedRecord, id)
	}
	now := l.nowEpoch()
	approval, err := l.readApproval(ctx)
	if err != nil {
		return false, fmt.Errorf("approval_required: %w", err)
	}
	holderState, err := l.readHolderState(ctx)
	if err != nil {
		return false, err
	}
	if code := l.eventBlockReasonLocked(id, approval.GrantVersion, holderState); code != "" {
		return false, codeError(code)
	}
	mandate, err := l.mandateInput(ctx, approval, now)
	if err != nil {
		return false, err
	}
	eligible, err := l.mandateEligible(ctx, mandate, approval.GrantVersion)
	if err != nil {
		return false, err
	}
	if !eligible {
		return false, codeError("permission_refused")
	}

	claim := journal.Claim{ItemKey: l.itemKey(item), ItemID: id, PlanDigest: l.initiative.PlanDigest, GraphRevision: l.initiative.GraphRevision, HolderID: holderState.HolderID, HolderGen: holderState.Generation, OperationID: item.OperationID, ResolvedBase: string(mustJSON(base))}
	stored, readErr := l.store.ActiveClaim(ctx, claim.ItemKey)
	recoveringExisting := readErr == nil
	if readErr != nil && !errors.Is(readErr, journal.ErrClaimNotFound) {
		return false, fmt.Errorf("read active claim: %w", readErr)
	}
	if recoveringExisting && (stored.ItemKey != claim.ItemKey || stored.ItemID != claim.ItemID || stored.PlanDigest != claim.PlanDigest || stored.GraphRevision != claim.GraphRevision || stored.OperationID != claim.OperationID || stored.ResolvedBase != claim.ResolvedBase) {
		return false, codeError("saved_claim_conflict")
	}
	claims, err := l.store.Claims(ctx, l.initiativeItemKeys()...)
	if err != nil {
		return false, fmt.Errorf("read existing claims: %w", err)
	}
	failures, err := l.store.OperationFailures(ctx, item.Operation.Assignment, item.Operation.Item, item.Operation.ItemRevision, item.Operation.Role)
	if err != nil {
		return false, fmt.Errorf("read operation failures: %w", err)
	}
	lastSequence, err := l.store.LatestEventSequence(ctx, l.initiative.InitiativeID)
	if err != nil {
		return false, fmt.Errorf("read event cursor: %w", err)
	}
	op := operationView(item)
	claimFacts := make([]any, 0, len(claims))
	for _, existing := range claims {
		claimFacts = append(claimFacts, claimView(existing))
	}
	claimParams := map[string]any{"graph": graph, "evidences": evidence, "resolved_bases": bases, "completion_facts": facts, "permitted_ids": []string{id}, "existing_claims": claimFacts, "item_id": id, "expected_graph_revision": l.initiative.GraphRevision, "expected_plan_digest": l.initiative.PlanDigest, "holder": holderView(holderState), "active_holder": activeHolderView(holderState), "now_epoch_s": now, "event_id": l.itemKey(item), "event_seq": lastSequence + 1, "last_event_seq": lastSequence, "operation": op, "failures": failureViews(failures), "scheduled_retry_keys": []any{}, "next_failure": nil, "temporary_platform_fault": false, "wake_time": 0}
	out, callErr := l.kernel.Call(ctx, "gov.step_claim", mustJSON(claimParams))
	if callErr != nil {
		return false, fmt.Errorf("step_claim: %w", callErr)
	}
	var cd struct {
		Granted   bool   `json:"granted"`
		ErrorCode string `json:"error_code"`
	}
	if err := json.Unmarshal(out, &cd); err != nil {
		return false, fmt.Errorf("decode step_claim: %w", err)
	}
	sameSavedHolder := recoveringExisting && stored.HolderID == claim.HolderID && stored.HolderGen == claim.HolderGen
	if !cd.Granted {
		if cd.ErrorCode == "already_terminal" {
			return false, nil
		}
		if !(sameSavedHolder && cd.ErrorCode == "already_claimed") {
			if cd.ErrorCode == "" {
				cd.ErrorCode = "claim_refused"
			}
			return false, codeError(cd.ErrorCode)
		}
	}
	cr, err := l.store.SaveClaim(ctx, claim)
	if err != nil {
		return false, fmt.Errorf("save claim: %w", err)
	}
	if cr.ItemKey != claim.ItemKey || cr.ItemID != claim.ItemID || cr.PlanDigest != claim.PlanDigest || cr.GraphRevision != claim.GraphRevision || cr.OperationID != claim.OperationID || cr.ResolvedBase != claim.ResolvedBase {
		return false, codeError("saved_claim_conflict")
	}
	if !cr.Granted && (cr.HolderID != claim.HolderID || cr.HolderGen != claim.HolderGen) {
		return false, codeError("saved_claim_conflict")
	}
	claim.HolderID, claim.HolderGen = cr.HolderID, cr.HolderGen
	if existingOrder, orderErr := l.store.OrderForItemKey(ctx, claim.ItemKey); orderErr == nil {
		if existingOrder.OperationID != claim.OperationID || existingOrder.ItemID != claim.ItemID || existingOrder.PlanDigest != claim.PlanDigest || existingOrder.GraphRevision != claim.GraphRevision || existingOrder.IdempotencyKey != claim.ItemKey {
			return false, codeError("saved_claim_conflict")
		}
		l.orders[id] = true
		return false, nil
	} else if !errors.Is(orderErr, journal.ErrOrderNotFound) {
		return false, fmt.Errorf("read existing order: %w", orderErr)
	}
	if l.crashHook != nil {
		l.crashHook("after_claim_saved_before_order")
	}
	key := l.itemKey(item)
	params := map[string]any{"graph": graph, "evidences": evidence, "resolved_bases": bases, "resolved_base": base, "completion_facts": facts, "permitted_ids": []string{id}, "existing_claim": claimViewWithOperation(claim, op), "existing_order": nil, "last_lookup": "not_asked", "item_id": id, "operation": op, "idempotency_key": key, "spec_sha256": item.SpecSHA256, "authority_id": l.opts.AuthorityID, "known_authorities": l.opts.KnownAuthorities, "approval_plan_digest": approval.PlanDigest, "approval_graph_revision": l.initiative.GraphRevision, "permission_expires_epoch_s": approval.ExpiresEpochS, "now_epoch_s": now, "holder": holderView(holderState), "active_holder": activeHolderView(holderState), "mandate_input": mandate, "decision_class": "approved"}
	out, callErr = l.kernel.Call(ctx, "gov.step_dispatch", mustJSON(params))
	if callErr != nil {
		return false, fmt.Errorf("step_dispatch: %w", callErr)
	}
	var dd struct {
		EmitOrder bool   `json:"emit_order"`
		ErrorCode string `json:"error_code"`
	}
	if err := json.Unmarshal(out, &dd); err != nil {
		return false, fmt.Errorf("decode step_dispatch: %w", err)
	}
	if !dd.EmitOrder {
		if dd.ErrorCode == "already_terminal" {
			return false, nil
		}
		if dd.ErrorCode == "" {
			dd.ErrorCode = "dispatch_refused"
		}
		return false, codeError(dd.ErrorCode)
	}
	digest := sha256.Sum256(mustJSON(base))
	order := journal.Order{OperationID: item.OperationID, IdempotencyKey: key, ItemID: id, ItemKey: claim.ItemKey, PlanDigest: l.initiative.PlanDigest, GraphRevision: l.initiative.GraphRevision, SpecSHA256: item.SpecSHA256, ResolvedBaseDigest: hex.EncodeToString(digest[:]), EventID: key + "::order", ExpectedRev: lastSequence}
	gotOrder, err := l.store.SaveOrder(ctx, order)
	if err != nil {
		return false, fmt.Errorf("save order: %w", err)
	}
	l.orders[id] = gotOrder.Inserted || gotOrder.Idempotent
	return l.orders[id], nil
}

func (l *Loop) readApproval(ctx context.Context) (journal.Approval, error) {
	key := l.opts.ApprovalKey
	if key == "" {
		key = l.opts.Namespace + "::approval::" + l.initiative.PlanDigest + "::" + l.opts.AuthorityID
	}
	got, err := l.store.ReadApproval(ctx, key)
	if err != nil {
		if errors.Is(err, journal.ErrApprovalNotFound) {
			return journal.Approval{}, ErrApprovalRequired
		}
		return journal.Approval{}, delivery.PolicyUnknown("approval_read_failed", err)
	}
	if got.ApprovalKey != key || got.PrincipalID != l.opts.ApproverID || got.ApproverID != l.opts.ApproverID || got.AssessorID != l.opts.AssessorID || got.PlanDigest != l.initiative.PlanDigest {
		return journal.Approval{}, ErrApprovalRequired
	}
	return got, nil
}
func (l *Loop) itemKey(item Item) string {
	return journal.ItemKey(journal.ItemKeyIdentity{
		Namespace: l.opts.Namespace, InitiativeID: l.initiative.InitiativeID,
		Goal: l.initiative.Goal, Commission: l.initiative.Commission,
		InitiativeRevision: l.initiative.Revision, PlanDigest: l.initiative.PlanDigest,
		GraphRevision: l.initiative.GraphRevision, ItemID: item.ID, ItemRevision: item.Revision,
		OperationID: item.OperationID, Assignment: item.Operation.Assignment, Role: item.Operation.Role,
		RunningNumber: item.Operation.RunningNumber,
	})
}

// idempotencyKey remains a compatibility name for adjacent callers; production
// has one key source of truth.
func (l *Loop) idempotencyKey(item Item) string { return l.itemKey(item) }

// AuthorizeOrder is the durable transport-boundary recheck.
func (l *Loop) AuthorizeOrder(ctx context.Context, order journal.Order, lastLookup string) error {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.initiative == nil {
		return ErrMissingSavedRecord
	}
	holderState, err := l.readHolderState(ctx)
	if err != nil {
		if errors.Is(err, ErrHolderLeaseMissing) || errors.Is(err, ErrHolderLeaseExpired) || errors.Is(err, ErrHolderGenerationStale) || errors.Is(err, ErrHolderUnattested) {
			return err
		}
		return fmt.Errorf("%w: read holder lease: %v", delivery.ErrPolicyUnknown, err)
	}
	if code := l.eventBlockReasonLocked(order.ItemID, l.opts.GrantVersion, holderState); code != "" {
		return codeError(code)
	}
	approval, err := l.readApproval(ctx)
	if err != nil {
		if errors.Is(err, ErrApprovalRequired) {
			return err
		}
		return fmt.Errorf("%w: %v", delivery.ErrPolicyUnknown, err)
	}
	if code := l.eventBlockReasonLocked(order.ItemID, approval.GrantVersion, holderState); code != "" {
		return codeError(code)
	}
	claim, err := l.store.ActiveClaim(ctx, order.ItemKey)
	if err != nil {
		if errors.Is(err, journal.ErrClaimNotFound) {
			return ErrMissingSavedRecord
		}
		return delivery.PolicyUnknown("claim_read_failed", err)
	}
	if claim.OperationID == "" || claim.ResolvedBase == "" {
		return ErrMissingSavedRecord
	}
	var base map[string]any
	if err := json.Unmarshal([]byte(claim.ResolvedBase), &base); err != nil {
		return delivery.PolicyUnknown("claim_base_decode_failed", err)
	}
	item, found := l.item(order.ItemID)
	if !found || item.OperationID != claim.OperationID || item.SpecSHA256 != order.SpecSHA256 || order.ItemKey != l.itemKey(item) || order.IdempotencyKey != l.itemKey(item) || order.PlanDigest != l.initiative.PlanDigest || order.GraphRevision != l.initiative.GraphRevision {
		return errors.New("saved order no longer matches exact item key")
	}
	storedOperation, ok := base["operation"]
	if !ok || string(mustJSON(storedOperation)) != string(mustJSON(operationView(item))) {
		return errors.New("saved claim operation changed")
	}
	mandate, err := l.mandateInput(ctx, approval, l.nowEpoch())
	if err != nil {
		return err
	}
	graph, facts, bases, evidence, err := l.inputs(ctx)
	if err != nil {
		return fmt.Errorf("%w: %v", delivery.ErrPolicyUnknown, err)
	}
	state := order.SubmissionState
	if state == "saved" {
		state = "transport_queued"
	}
	orderView := map[string]any{"idempotency_key": order.IdempotencyKey, "item_id": order.ItemID, "goal": l.initiative.Goal, "commission": item.Commission, "revision": item.Revision, "plan_digest": order.PlanDigest, "graph_revision": order.GraphRevision, "spec_sha256": order.SpecSHA256, "resolved_base": base, "submission_state": state, "work_id": order.WorkID, "operation": operationView(item)}
	params := map[string]any{"graph": graph, "evidences": evidence, "resolved_bases": bases, "resolved_base": base, "completion_facts": facts, "permitted_ids": []string{order.ItemID}, "existing_claim": claimView(claim), "existing_order": orderView, "last_lookup": lastLookup, "item_id": order.ItemID, "operation": operationView(item), "idempotency_key": order.IdempotencyKey, "spec_sha256": order.SpecSHA256, "authority_id": l.opts.AuthorityID, "known_authorities": l.opts.KnownAuthorities, "approval_plan_digest": approval.PlanDigest, "approval_graph_revision": l.initiative.GraphRevision, "permission_expires_epoch_s": approval.ExpiresEpochS, "now_epoch_s": l.nowEpoch(), "holder": holderView(holderState), "active_holder": activeHolderView(holderState), "mandate_input": mandate, "decision_class": "approved"}
	out, err := l.kernel.Call(ctx, "gov.step_dispatch", mustJSON(params))
	if err != nil {
		return fmt.Errorf("%w: %w: %v", delivery.ErrPolicyUnknown, ErrKernelUnavailable, err)
	}
	var decision struct {
		EmitOrder bool   `json:"emit_order"`
		NextStep  string `json:"next_step"`
		ErrorCode string `json:"error_code"`
	}
	if err := json.Unmarshal(out, &decision); err != nil {
		return fmt.Errorf("%w: %v", delivery.ErrPolicyUnknown, err)
	}
	if decision.ErrorCode == "already_terminal" {
		return delivery.ErrAlreadyTerminal
	}
	if decision.EmitOrder || decision.NextStep == "send_same_key" {
		return nil
	}
	if decision.NextStep == "lookup_by_key" {
		if decision.ErrorCode == "" || decision.ErrorCode == "lookup_required" {
			return delivery.ErrLookupRequired
		}
		return codeError(decision.ErrorCode)
	}
	if decision.ErrorCode == "" {
		decision.ErrorCode = decision.NextStep
	}
	return codeError(decision.ErrorCode)
}

func (l *Loop) graph() map[string]any {
	i := l.initiative
	items := make([]any, 0, len(i.Items))
	permitted := append([]string(nil), i.PermittedItems...)
	for _, x := range i.Items {
		items = append(items, map[string]any{"id": x.ID, "goal": i.Goal, "commission": x.Commission, "revision": x.Revision, "priority": x.Priority, "repo": x.Repository, "required_base_ref": x.RequiredBaseRef, "landing_dest": x.LandingDestination, "spec_sha256": x.SpecSHA256})
	}
	edges := make([]any, 0, len(i.Edges))
	for _, e := range i.Edges {
		edges = append(edges, map[string]any{"dependent": e.Dependent, "predecessor": e.Predecessor, "required_repo": e.RequiredRepo, "required_landing_dest": e.RequiredLandingDestination, "required_base_ref": e.RequiredBaseRef})
	}
	return map[string]any{"graph_revision": i.GraphRevision, "plan_digest": i.PlanDigest, "assignment": i.Assignment, "items": items, "edges": edges, "permitted_items": permitted}
}
func (l *Loop) inputs(ctx context.Context) (map[string]any, []any, []any, []any, error) {
	facts, err := l.facts(ctx)
	if err != nil {
		return nil, nil, nil, nil, err
	}
	return l.graph(), facts, l.baseJSON(), l.evidenceJSON(), nil
}
func (l *Loop) facts(ctx context.Context) ([]any, error) {
	results, err := l.store.Results(ctx, l.initiativeItemKeys()...)
	if err != nil {
		return nil, fmt.Errorf("read saved results: %w", err)
	}
	byItem := map[string][]journal.Result{}
	for _, r := range results {
		byItem[r.ItemID] = append(byItem[r.ItemID], r)
	}
	out := make([]any, 0, len(l.initiative.Items))
	for _, x := range l.initiative.Items {
		operationResults := []any{}
		localBlock := ""
		for _, r := range byItem[x.ID] {
			if r.OperationID != x.OperationID || r.ItemID != x.ID || r.WorkID == "" || r.ResultID == "" || r.Digest == "" {
				localBlock = "result_not_valid_and_bound"
			} else if r.OperationState == "" {
				localBlock = "operation_state_unknown"
			} else {
				operationResults = append(operationResults, map[string]any{"key": operationView(x), "state": r.OperationState, "end_state": r.EndState, "work_id": r.WorkID, "result_id": r.ResultID, "result_digest": r.Digest, "landed_commit": l.evidenceRevision(x.ID), "landing_destination": l.evidenceDestination(x.ID)})
			}
		}
		if localBlock != "" {
			if err := l.visibleDuty(ctx, x.OperationID, localBlock, l.itemKey(x)); err != nil {
				return nil, err
			}
		} else if len(byItem[x.ID]) > 0 {
			if err := l.closeVisibleDuty(ctx, l.itemKey(x)); err != nil {
				return nil, err
			}
		}
		e, hasEvidence := l.landed[x.ID]
		verified := hasEvidence && e.Verified && e.Goal == l.initiative.Goal && e.Commission == x.Commission && e.ItemRevision == x.Revision && e.OperationID == x.OperationID && e.SpecSHA256 == x.SpecSHA256 && e.Destination != "" && e.Revision != ""
		checkedDestination, checkedCommit := "", ""
		if verified {
			checkedDestination, checkedCommit = e.Destination, e.Revision
		}
		var blockedFact any
		out = append(out, map[string]any{"stable_id": x.ID, "goal": l.initiative.Goal, "commission": x.Commission, "revision": x.Revision, "criteria_digest": x.SpecSHA256, "proof_kind": x.ProofKind, "landing_destination": x.LandingDestination, "checked_destination": checkedDestination, "checked_commit": checkedCommit, "current_destination_contains_commit": verified, "required_checks_pass": verified, "cancelled_by_authority": false, "operation_results": operationResults, "saved_judgement": false, "criteria_answers_complete": verified, "work_actor": "", "acceptance_actor": "", "acceptance_item_revision": "", "acceptance_criteria_digest": "", "second_reader_required": false, "second_reader_accepted": false, "principal_acceptance": false, "saved_mandate_principal": "", "principal_acceptance_actor": "", "principal_acceptance_item_revision": "", "principal_acceptance_criteria_digest": "", "cancellation_actor": "", "cancellation_item_revision": "", "cancellation_criteria_digest": "", "blocked": blockedFact})
	}
	return out, nil
}
func (l *Loop) invalidResult(ctx context.Context, item Item, code string) error {
	dutyErr := l.visibleDuty(ctx, item.OperationID, code, l.itemKey(item))
	if dutyErr != nil {
		return errors.Join(codeError(code), dutyErr)
	}
	return codeError(code)
}
func decodeKernelTerminalResult(raw []byte) (bool, string, error) {
	var fields map[string]json.RawMessage
	if err := json.Unmarshal(raw, &fields); err != nil {
		return false, "", fmt.Errorf("decode terminal decision: %w", err)
	}
	terminalRaw, hasTerminal := fields["terminal"]
	stateRaw, hasState := fields["terminal_state"]
	if !hasTerminal || !hasState {
		return false, "", errors.New("terminal decision is missing required fields")
	}
	var terminal bool
	if err := json.Unmarshal(terminalRaw, &terminal); err != nil {
		return false, "", fmt.Errorf("decode terminal flag: %w", err)
	}
	var state string
	if err := json.Unmarshal(stateRaw, &state); err != nil {
		return false, "", fmt.Errorf("decode terminal state: %w", err)
	}
	switch state {
	case "done", "failed", "cancelled", "indeterminate":
		if !terminal {
			return false, "", fmt.Errorf("contradictory terminal decision %q", state)
		}
	case "unknown":
		if terminal {
			return false, "", errors.New("contradictory terminal decision unknown=true")
		}
	default:
		return false, "", fmt.Errorf("unknown terminal state %q", state)
	}
	return terminal, state, nil
}

func (l *Loop) kernelHasTerminalResult(ctx context.Context, itemKey string) (bool, error) {
	results, err := l.store.Results(ctx, itemKey)
	if err != nil {
		return false, err
	}
	for _, result := range results {
		out, err := l.kernel.Call(ctx, "gov.result_terminal", mustJSON(map[string]any{
			"receipt_id": result.ReceiptID, "operation_id": result.OperationID, "item_id": result.ItemID,
			"work_id": result.WorkID, "result_id": result.ResultID, "result_digest": result.Digest,
			"end_state": result.EndState,
		}))
		if err != nil {
			return false, err
		}
		terminal, _, err := decodeKernelTerminalResult(out)
		if err != nil {
			return false, err
		}
		if terminal {
			return true, nil
		}
	}
	return false, nil
}
func (l *Loop) evidenceRevision(id string) string {
	if e, ok := l.landed[id]; ok {
		return e.Revision
	}
	return ""
}
func (l *Loop) evidenceDestination(id string) string {
	if e, ok := l.landed[id]; ok {
		return e.Destination
	}
	return ""
}
func (l *Loop) evidenceJSON() []any {
	out := []any{}
	for id, e := range l.landed {
		item, ok := l.item(id)
		if !ok || !e.Verified || e.OperationID != item.OperationID || e.SpecSHA256 != item.SpecSHA256 || e.Goal != l.initiative.Goal || e.Commission != item.Commission || e.ItemRevision != item.Revision || e.Destination == "" || e.Revision == "" {
			continue
		}
		terminalState := ""
		if answer, ok := l.answers[id]; ok {
			terminalState = answer.Terminal
		}
		out = append(out, map[string]any{"item_id": id, "goal": l.initiative.Goal, "commission": item.Commission, "revision": item.Revision, "spec_sha256": item.SpecSHA256, "repo": item.Repository, "verified": true, "terminal_state": terminalState, "proof_requirement": item.ProofRequirement, "landed_dest": e.Destination, "landed_rev": e.Revision, "base_ref": item.RequiredBaseRef, "proof_satisfied": true, "operation": operationView(item)})
	}
	return out
}
func (l *Loop) baseJSON() []any {
	ids := make([]string, 0, len(l.bases))
	for id := range l.bases {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	out := []any{}
	for _, id := range ids {
		if b := l.baseJSONFor(id); b != nil {
			out = append(out, b)
		}
	}
	return out
}
func (l *Loop) baseJSONFor(id string) map[string]any {
	b, ok := l.bases[id]
	if !ok {
		return nil
	}
	item, ok := l.item(id)
	if !ok {
		return nil
	}
	anc := []any{}
	if b.AncestryProof != "" {
		anc = append(anc, map[string]any{"repo": b.Repository, "destination": item.LandingDestination, "landed_commit": b.AncestryProof, "base_tip": b.Tip, "verified": true})
	}
	return map[string]any{"item_id": id, "goal": l.initiative.Goal, "commission": item.Commission, "revision": item.Revision, "spec_sha256": item.SpecSHA256, "repo": b.Repository, "base_ref": b.BaseRef, "tip": b.Tip, "ancestry": anc, "operation": operationView(item)}
}
func operationView(item Item) map[string]any {
	o := item.Operation
	return map[string]any{"assignment": o.Assignment, "item": o.Item, "item_revision": o.ItemRevision, "role": o.Role, "running_number": o.RunningNumber}
}
func claimViewWithOperation(c journal.Claim, operation map[string]any) map[string]any {
	view := claimView(c)
	view["operation"] = operation
	return view
}
func claimView(c journal.Claim) map[string]any {
	var base map[string]any
	_ = json.Unmarshal([]byte(c.ResolvedBase), &base)
	view := map[string]any{"item_id": c.ItemID, "plan_digest": c.PlanDigest, "graph_revision": c.GraphRevision, "holder_id": c.HolderID, "holder_gen": c.HolderGen, "operation_id": c.OperationID, "resolved_base": base, "ended": false}
	if operation, ok := base["operation"]; ok {
		view["operation"] = operation
	}
	return view
}
func failureViews(rows []journal.OperationFailure) []any {
	out := make([]any, 0, len(rows))
	for _, f := range rows {
		out = append(out, map[string]any{"event_id": f.EventID, "stream_key": f.StreamKey, "expected_revision": f.ExpectedRevision, "operation": map[string]any{"assignment": f.OperationAssignment, "item": f.OperationItem, "item_revision": f.ItemRevision, "role": f.Role, "running_number": f.RunningNumber}, "cause": f.Cause, "check_or_rule": f.CheckOrRule, "failing_target": f.FailingTarget, "evidence_digest": f.EvidenceDigest})
	}
	return out
}
func (l *Loop) readHolderState(ctx context.Context) (journal.HolderState, error) {
	got, err := l.store.ReadHolderState(ctx, l.opts.Namespace, l.initiative.InitiativeID)
	if errors.Is(err, journal.ErrHolderStateNotFound) {
		return journal.HolderState{}, ErrHolderLeaseMissing
	}
	if err != nil {
		return journal.HolderState{}, err
	}
	if got.Namespace != l.opts.Namespace {
		return journal.HolderState{}, ErrHolderLeaseMissing
	}
	if got.Generation > l.opts.HolderGeneration {
		return journal.HolderState{}, ErrHolderGenerationStale
	}
	if got.HolderID != l.opts.HolderID || got.Generation != l.opts.HolderGeneration || got.ActiveHolderID != l.opts.HolderID || got.ActiveGeneration != l.opts.HolderGeneration {
		return journal.HolderState{}, ErrHolderGenerationStale
	}
	if !got.Attested {
		return journal.HolderState{}, ErrHolderUnattested
	}
	if got.LeaseExpiresEpochS <= l.nowEpoch() {
		return journal.HolderState{}, ErrHolderLeaseExpired
	}
	return got, nil
}
func holderView(h journal.HolderState) map[string]any {
	return map[string]any{"holder_id": h.HolderID, "generation": h.Generation, "attested": h.Attested, "lease_expires_epoch_s": h.LeaseExpiresEpochS}
}
func activeHolderView(h journal.HolderState) map[string]any {
	return map[string]any{"holder_id": h.ActiveHolderID, "generation": h.ActiveGeneration}
}

func (l *Loop) mandateEligible(ctx context.Context, mandate map[string]any, grantVersion int64) (bool, error) {
	out, err := l.kernel.Call(ctx, "exec.mandate_commission_check", mustJSON(mandate))
	if err != nil {
		return false, fmt.Errorf("mandate_commission_check: %w", err)
	}
	var d struct {
		Eligible     bool   `json:"eligible"`
		MandateID    string `json:"mandate_id"`
		GrantVersion int64  `json:"grant_version"`
		ErrorCode    string `json:"error_code"`
	}
	if err := json.Unmarshal(out, &d); err != nil {
		return false, fmt.Errorf("decode mandate decision: %w", err)
	}
	if !d.Eligible || d.MandateID != l.opts.MandateID || d.GrantVersion != grantVersion {
		if d.ErrorCode == "" {
			d.ErrorCode = "permission_refused"
		}
		return false, codeError(d.ErrorCode)
	}
	if d.ErrorCode != "" {
		return false, codeError(d.ErrorCode)
	}
	return true, nil
}
func (l *Loop) mandateInput(ctx context.Context, approval journal.Approval, now int64) (map[string]any, error) {
	saved, err := l.store.ReadMandate(ctx, l.opts.MandateID)
	if err != nil {
		if errors.Is(err, journal.ErrMissingMandate) {
			return nil, fmt.Errorf("%w: read mandate", ErrMissingSavedRecord)
		}
		return nil, fmt.Errorf("%w: read mandate: %v", delivery.ErrPolicyUnknown, err)
	}
	var input map[string]any
	if saved.MandateID != l.opts.MandateID || saved.GrantVersion < 1 || json.Unmarshal(append(json.RawMessage(nil), saved.Record...), &input) != nil {
		return nil, fmt.Errorf("%w: exact mandate input", ErrMissingSavedRecord)
	}
	base, ok := input["base"].(map[string]any)
	if !ok {
		return nil, fmt.Errorf("%w: mandate base", ErrMissingSavedRecord)
	}
	if saved.GrantVersion != approval.GrantVersion {
		return nil, codeError("permission_refused")
	}
	base["approval_id"] = fmt.Sprintf("%s:%d", l.opts.MandateID, approval.GrantVersion)
	base["authenticated_principal_id"] = approval.PrincipalID
	base["approver_id"] = approval.ApproverID
	base["assessor_id"] = approval.AssessorID
	base["approval_revoked"] = approval.Revoked
	base["approval_expires_epoch_s"] = approval.ExpiresEpochS
	base["now_epoch_s"] = now
	base["requested_plan_rev"] = l.initiative.PlanDigest
	base["approved_plan_rev"] = approval.PlanDigest
	base["assessed_plan_rev"] = approval.PlanDigest
	return input, nil
}
func mustJSON(v any) json.RawMessage { b, _ := json.Marshal(v); return b }
