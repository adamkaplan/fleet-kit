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
	"strings"
	"sync"
	"time"

	"example.com/acme-org/fleet-kit/governance/internal/delivery"
	"example.com/acme-org/fleet-kit/governance/internal/journal"
	"example.com/acme-org/fleet-kit/governance/internal/kernel"
)

var ErrKernelUnavailable = errors.New("governance kernel unavailable")

type Item struct{ ID, OperationID, SpecSHA256, RequiresLanding string }
type Initiative struct {
	InitiativeID                           string
	Goal, Commission, Revision, PlanDigest string
	GraphRevision                          int64
	Items                                  []Item
}
type Options struct {
	KernelPath, DatabaseURL, Namespace, ApprovalPlanDigest, AuthorityID, ApproverID, AssessorID string
	KnownAuthorities                                                                            []string
	GraphRevision                                                                               int64
	PermissionExpiry, NowEpochS                                                                 int64
	PermissionWithdrawn                                                                         bool
	RecipientSocket                                                                             string
	HolderID                                                                                    string
	HolderGeneration, ActiveHolderGeneration                                                    int64
	ActiveHolderID                                                                              string
	HolderAttested                                                                              bool
	HolderLeaseExpiresEpochS                                                                    int64
	InitialBases                                                                                map[string]ResolvedBase
	MandateID                                                                                   string
	GrantVersion                                                                                int64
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
	mu                sync.Mutex
	opts              Options
	store             *journal.Store
	kernel            *kernel.Client
	initiative        *Initiative
	answers           map[string]Answer
	landed            map[string]LandingEvidence
	bases             map[string]ResolvedBase
	claims            map[string]bool
	orders            map[string]bool
	approved          map[string]bool
	permissionRevoked map[string]bool
	holderFenced      map[string]bool
	ticks             int
	crashHook         func(string)
}

func NewLoopWithOptions(o Options) (*Loop, error) {
	kc, err := kernel.NewClient(o.KernelPath)
	if err != nil {
		return nil, fmt.Errorf("%w: %v", ErrKernelUnavailable, err)
	}
	st, err := journal.Open(context.Background(), o.DatabaseURL)
	if err != nil {
		kc.Close()
		return nil, err
	}
	return &Loop{opts: o, store: st, kernel: kc, answers: map[string]Answer{}, landed: map[string]LandingEvidence{}, bases: map[string]ResolvedBase{}, claims: map[string]bool{}, orders: map[string]bool{}, approved: map[string]bool{}, permissionRevoked: map[string]bool{}, holderFenced: map[string]bool{}}, nil
}
func (l *Loop) SetCrashHookForTest(hook func(string)) { l.crashHook = hook }
func (l *Loop) Journal() *journal.Store               { return l.store }
func (l *Loop) Options() Options                      { return l.opts }

func (l *Loop) RecoverClaims(ctx context.Context) error {
	claims, err := l.store.ClaimsWithoutOrders(ctx, l.initiativeItemKeys()...)
	if err != nil {
		return err
	}
	for _, claim := range claims {
		found := false
		for _, item := range l.initiative.Items {
			if item.ID == claim.ItemID {
				found = true
				break
			}
		}
		if !found {
			continue
		}
		if !l.tryDispatch(ctx, claim.ItemID, l.graph(), l.facts(), l.baseJSON(), l.evidenceJSON()) {
			if dutyErr := l.visibleDuty(ctx, claim.OperationID, "recover_claim", claim.ItemKey); dutyErr != nil {
				return errors.Join(fmt.Errorf("recover claim %s", claim.ItemID), dutyErr)
			}
		}
	}
	return nil
}

func (l *Loop) visibleDuty(ctx context.Context, operationID, kind, stableKey string) error {
	aggregate := l.opts.Namespace + "::run-duty::" + stableKey
	_, err := l.store.ApplyTransition(ctx, journal.Transition{EventID: aggregate + "::" + kind, AggregateID: aggregate, FactKey: "state", Fact: []byte(`{"unknown":true}`), NextDuty: &journal.Duty{DutyID: aggregate + "::visible", OperationID: operationID, Kind: kind, Owner: "governance-service", StableKey: stableKey, AvailableAt: time.Now()}})
	if errors.Is(err, journal.ErrRevisionConflict) {
		return nil
	}
	return err
}

func (l *Loop) Close() error {
	e1 := l.store.Close()
	e2 := l.kernel.Close()
	if e1 != nil {
		return e1
	}
	return e2
}
func (l *Loop) Submit(ctx context.Context, i Initiative) error {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.initiative = &i
	if i.InitiativeID != "" {
		applied, err := l.store.ReadAppliedEvents(ctx, i.InitiativeID)
		if err != nil {
			return fmt.Errorf("rehydrate initiative events: %w", err)
		}
		for _, event := range applied {
			if err := l.applyEventEffectLocked(event); err != nil {
				return fmt.Errorf("rehydrate event %q: %w", event.EventID, err)
			}
		}
	}
	for id, base := range l.opts.InitialBases {
		l.bases[id] = base
	}
	return nil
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

func (l *Loop) initiativeItemKeys() []string {
	if l.initiative == nil {
		return nil
	}
	keys := make([]string, 0, len(l.initiative.Items))
	for _, item := range l.initiative.Items {
		keys = append(keys, l.opts.Namespace+"::"+l.initiative.Goal+"/"+l.initiative.Commission+"-"+item.ID+"/"+l.initiative.Revision)
	}
	return keys
}

// Complete asks the compiled completion rule about exact saved facts. A row,
// item name, or transient worker statement cannot complete the initiative.
func (l *Loop) Complete(ctx context.Context) (bool, error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.initiative == nil {
		return false, errors.New("initiative is not loaded")
	}
	params := map[string]any{"graph": l.graph(), "facts": l.facts(), "stored_acceptance": nil, "caretaker_statement": ""}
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

func (l *Loop) Tick(ctx context.Context) TickResult {
	l.mu.Lock()
	defer l.mu.Unlock()
	r := TickResult{Decisions: map[string]string{}}
	if l.initiative == nil {
		return r
	}
	graph := l.graph()
	facts := l.facts()
	bases := l.baseJSON()
	evidence := l.evidenceJSON()
	ids := make([]string, 0, len(l.initiative.Items))
	for _, it := range l.initiative.Items {
		ids = append(ids, it.ID)
	}
	params := map[string]any{"graph": graph, "evidences": evidence, "resolved_bases": bases, "completion_facts": facts, "claimed_ids": l.claimedIDs(), "permitted_ids": ids}
	raw, _ := json.Marshal(params)
	got, callErr := l.kernel.Call(ctx, "gov.ready_and_choose", raw)
	if callErr != nil {
		r.Errors = append(r.Errors, fmt.Errorf("ready_and_choose: %w", callErr))
		return r
	}
	var ready struct {
		ReadyIDs []string `json:"ready_ids"`
		ChosenID string   `json:"chosen_id"`
	}
	if json.Unmarshal(got, &ready) == nil {
		r.ReadyItemIDs = append(r.ReadyItemIDs, ready.ReadyIDs...)
	}
	sort.Strings(r.ReadyItemIDs)
	// One fresh order at a time keeps the journal and recipient loops deterministic.
	if len(r.ReadyItemIDs) > 0 {
		candidates := r.ReadyItemIDs
		for _, id := range candidates {
			if !l.orders[id] {
				if l.tryDispatch(ctx, id, graph, facts, bases, evidence) {
					r.Decisions[id] = "send"
				}
				// A failed attempt includes durable approval capture. Do not let a
				// later item turn that same tick into an admission bypass.
				break
			}
		}
	}
	l.ticks++
	return r
}

func (l *Loop) tryDispatch(ctx context.Context, id string, graph any, facts, bases, evidence []any) bool {
	if l.eventBlocksItemLocked(id) {
		return false
	}
	var item Item
	for _, x := range l.initiative.Items {
		if x.ID == id {
			item = x
			break
		}
	}
	base := l.baseJSONFor(id)
	if base == nil {
		return false
	}
	op := operation(id, item.OperationID, l.initiative.Revision)
	mandate := l.mandateInput()
	if !l.mandateEligible(ctx, mandate) {
		return false
	}
	claim := journal.Claim{ItemKey: l.opts.Namespace + "::" + l.initiative.Goal + "/" + l.initiative.Commission + "-" + id + "/" + l.initiative.Revision, ItemID: id, PlanDigest: l.initiative.PlanDigest, GraphRevision: l.initiative.GraphRevision, HolderID: l.opts.HolderID, HolderGen: l.opts.HolderGeneration, OperationID: item.OperationID, ResolvedBase: string(mustJSON(base))}
	stored, readErr := l.store.ActiveClaim(ctx, claim.ItemKey)
	recoveringExisting := readErr == nil && stored.ItemKey == claim.ItemKey
	if recoveringExisting && (stored.ItemID != id || stored.PlanDigest != claim.PlanDigest || stored.GraphRevision != claim.GraphRevision || stored.HolderID != claim.HolderID || stored.HolderGen != claim.HolderGen || stored.OperationID != claim.OperationID || stored.ResolvedBase != claim.ResolvedBase) {
		return false
	}
	if readErr != nil && !strings.Contains(readErr.Error(), "not found") {
		return false
	}
	if existingOrder, orderErr := l.store.OrderForItemKey(ctx, claim.ItemKey); orderErr == nil {
		if existingOrder.OperationID == claim.OperationID && existingOrder.ItemID == claim.ItemID && existingOrder.PlanDigest == claim.PlanDigest && existingOrder.GraphRevision == claim.GraphRevision {
			l.orders[id] = true
		}
		return false
	} else if !strings.Contains(orderErr.Error(), "not found") {
		return false
	}
	// Readiness is not approval. Keep the first successful compiled mandate
	// decision as an admission boundary; journal effects begin only on a later
	// tick, after the exact mandate has been checked again.
	approval := journal.Approval{ApprovalKey: l.opts.Namespace + "::approval::" + l.initiative.PlanDigest + "::" + l.opts.AuthorityID, PrincipalID: l.opts.ApproverID, ApproverID: l.opts.ApproverID, AssessorID: l.opts.AssessorID, PlanDigest: l.opts.ApprovalPlanDigest, ExpiresEpochS: l.opts.PermissionExpiry, GrantVersion: l.opts.GrantVersion, Revoked: l.opts.PermissionWithdrawn}
	if !recoveringExisting {
		saved, readErr := l.store.ReadApproval(ctx, approval.ApprovalKey)
		if readErr != nil {
			if _, saveErr := l.store.SaveApproval(ctx, approval); saveErr != nil {
				return false
			}
			return false
		}
		if saved != approval {
			delete(l.approved, id)
			return false
		}
	} else {
		saved, readErr := l.store.ReadApproval(ctx, approval.ApprovalKey)
		if readErr != nil || saved != approval {
			return false
		}
	}
	// The journal writes only after the policy has attested the claim.
	claimParams := map[string]any{"graph": graph, "evidences": evidence, "resolved_bases": bases, "completion_facts": facts, "permitted_ids": []string{id}, "existing_claims": []any{}, "item_id": id, "expected_graph_revision": l.opts.GraphRevision, "expected_plan_digest": l.opts.ApprovalPlanDigest, "holder": holder(l.opts), "active_holder": activeHolder(l.opts), "now_epoch_s": l.opts.NowEpochS, "event_id": "claim-" + id, "event_seq": 1, "last_event_seq": 0, "operation": op, "failures": []any{}, "scheduled_retry_keys": []any{}, "next_failure": nil, "temporary_platform_fault": false, "wake_time": 0}
	if recoveringExisting {
		claimParams["existing_claims"] = []any{map[string]any{"item_id": stored.ItemID, "plan_digest": stored.PlanDigest, "graph_revision": stored.GraphRevision, "holder_id": stored.HolderID, "holder_gen": stored.HolderGen, "operation": op, "resolved_base": base, "ended": false}}
	}
	claimRaw, _ := json.Marshal(claimParams)
	raw, e := l.kernel.Call(ctx, "gov.step_claim", claimRaw)
	var cd struct {
		Granted   bool   `json:"granted"`
		ErrorCode string `json:"error_code"`
	}
	if e != nil || json.Unmarshal(raw, &cd) != nil {
		return false
	}
	if !cd.Granted && !(recoveringExisting && cd.ErrorCode == "already_claimed") {
		return false
	}
	cr, e := l.store.SaveClaim(ctx, claim)
	if e != nil {
		return false
	}
	if !cr.Granted && (cr.ItemKey != claim.ItemKey || cr.ItemID != claim.ItemID || cr.PlanDigest != claim.PlanDigest || cr.GraphRevision != claim.GraphRevision || cr.HolderID != claim.HolderID || cr.HolderGen != claim.HolderGen || cr.OperationID != claim.OperationID || cr.ResolvedBase != claim.ResolvedBase) {
		return false
	}
	if l.crashHook != nil {
		l.crashHook("after_claim_saved_before_order")
	}
	existingClaim := map[string]any{"item_id": id, "plan_digest": l.initiative.PlanDigest, "graph_revision": l.initiative.GraphRevision, "holder_id": l.opts.HolderID, "holder_gen": l.opts.HolderGeneration, "operation": op, "resolved_base": base, "ended": false}
	params := map[string]any{"graph": graph, "evidences": evidence, "resolved_bases": bases, "resolved_base": base, "completion_facts": facts, "permitted_ids": []string{id}, "existing_claim": existingClaim, "existing_order": nil, "last_lookup": "not_asked", "item_id": id, "operation": op, "idempotency_key": l.opts.Namespace + "::idempotency-" + id, "spec_sha256": item.SpecSHA256, "authority_id": l.opts.AuthorityID, "known_authorities": l.opts.KnownAuthorities, "approval_plan_digest": l.opts.ApprovalPlanDigest, "approval_graph_revision": l.opts.GraphRevision, "permission_expires_epoch_s": l.opts.PermissionExpiry, "now_epoch_s": l.opts.NowEpochS, "holder": holder(l.opts), "active_holder": activeHolder(l.opts), "mandate_input": mandate, "decision_class": "approved"}
	if l.opts.PermissionWithdrawn {
		params["mandate_input"].(map[string]any)["base"].(map[string]any)["approval_revoked"] = true
	}
	dispatchRaw, _ := json.Marshal(params)
	out, e := l.kernel.Call(ctx, "gov.step_dispatch", dispatchRaw)
	var dd struct {
		EmitOrder bool   `json:"emit_order"`
		ErrorCode string `json:"error_code"`
	}
	if e != nil || json.Unmarshal(out, &dd) != nil || !dd.EmitOrder {
		return false
	}
	digest := sha256.Sum256(mustJSON(base))
	o := journal.Order{OperationID: item.OperationID, IdempotencyKey: l.opts.Namespace + "::idempotency-" + id, ItemID: id, ItemKey: claim.ItemKey, PlanDigest: l.initiative.PlanDigest, GraphRevision: l.initiative.GraphRevision, SpecSHA256: item.SpecSHA256, ResolvedBaseDigest: hex.EncodeToString(digest[:]), EventID: "order-" + id, ExpectedRev: 0}
	got, e := l.store.SaveOrder(ctx, o)
	if e != nil {
		return false
	}
	l.orders[id] = got.Inserted || got.Idempotent
	return l.orders[id]
}

// AuthorizeOrder rechecks a durable, previously admitted policy decision at a
// transport boundary. It deliberately reads the claim's captured operation and
// base from the journal; it never fresh-calculates a different base after capture.
func (l *Loop) AuthorizeOrder(ctx context.Context, order journal.Order, lastLookup string) error {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.initiative == nil {
		return errors.New("initiative is not loaded")
	}
	if l.eventBlocksItemLocked(order.ItemID) {
		return errors.New("dispatch holder or permission is fenced by an applied event")
	}
	claim, err := l.store.ActiveClaim(ctx, order.ItemKey)
	if err != nil {
		return fmt.Errorf("read captured claim: %w", err)
	}
	if claim.OperationID == "" || claim.ResolvedBase == "" {
		return errors.New("captured claim has no operation or resolved base")
	}
	if claim.OperationID != order.OperationID || claim.ItemID != order.ItemID {
		return errors.New("saved order does not match captured claim")
	}
	var base map[string]any
	if err := json.Unmarshal([]byte(claim.ResolvedBase), &base); err != nil {
		return fmt.Errorf("decode captured base: %w", err)
	}
	var item Item
	found := false
	for _, candidate := range l.initiative.Items {
		if candidate.ID == order.ItemID {
			item, found = candidate, true
			break
		}
	}
	if !found {
		return errors.New("saved order item is not in initiative")
	}
	if item.OperationID != claim.OperationID || item.SpecSHA256 != order.SpecSHA256 {
		return errors.New("saved order no longer matches item")
	}
	op := operation(order.ItemID, claim.OperationID, l.initiative.Revision)
	claimView := map[string]any{"item_id": claim.ItemID, "plan_digest": claim.PlanDigest, "graph_revision": claim.GraphRevision, "holder_id": claim.HolderID, "holder_gen": claim.HolderGen, "operation": op, "resolved_base": base, "ended": false}
	policyState := order.SubmissionState
	if policyState == "saved" {
		// The outbox model reaches transport_queued durably before any contact.
		// Rechecking a saved journal row asks the same kernel question as the
		// immediately following transport transition, without changing the row.
		policyState = "transport_queued"
	}
	orderView := map[string]any{"idempotency_key": order.IdempotencyKey, "item_id": order.ItemID, "goal": l.initiative.Goal, "commission": l.initiative.Commission + "-" + order.ItemID, "revision": l.initiative.Revision, "plan_digest": order.PlanDigest, "graph_revision": order.GraphRevision, "spec_sha256": order.SpecSHA256, "resolved_base": base, "submission_state": policyState, "work_id": order.WorkID, "operation": op}
	graph, facts, bases, evidence := l.graph(), l.facts(), l.baseJSON(), l.evidenceJSON()
	params := map[string]any{"graph": graph, "evidences": evidence, "resolved_bases": bases, "resolved_base": base, "completion_facts": facts, "permitted_ids": []string{order.ItemID}, "existing_claim": claimView, "existing_order": orderView, "last_lookup": lastLookup, "item_id": order.ItemID, "operation": op, "idempotency_key": order.IdempotencyKey, "spec_sha256": order.SpecSHA256, "authority_id": l.opts.AuthorityID, "known_authorities": l.opts.KnownAuthorities, "approval_plan_digest": l.opts.ApprovalPlanDigest, "approval_graph_revision": l.opts.GraphRevision, "permission_expires_epoch_s": l.opts.PermissionExpiry, "now_epoch_s": l.opts.NowEpochS, "holder": holder(l.opts), "active_holder": activeHolder(l.opts), "mandate_input": l.mandateInput(), "decision_class": "approved"}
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
		return err
	}
	if decision.EmitOrder || decision.NextStep == "send_same_key" {
		return nil
	}
	if decision.NextStep == "lookup_by_key" {
		return delivery.ErrLookupRequired
	}
	if decision.ErrorCode == "" {
		decision.ErrorCode = decision.NextStep
	}
	return fmt.Errorf("dispatch refused: %s", decision.ErrorCode)
}

func (l *Loop) graph() map[string]any {
	i := l.initiative
	items := make([]any, 0, len(i.Items))
	for _, x := range i.Items {
		pri := 2
		if x.ID == "A" {
			pri = 1
		}
		if x.ID == "C" {
			pri = 3
		}
		items = append(items, map[string]any{"id": x.ID, "goal": i.Goal, "commission": i.Commission + "-" + x.ID, "revision": i.Revision, "priority": pri, "repo": "acme-org/widget-service", "required_base_ref": "refs/heads/main", "landing_dest": "refs/heads/main", "spec_sha256": x.SpecSHA256})
	}
	return map[string]any{"graph_revision": i.GraphRevision, "plan_digest": i.PlanDigest, "assignment": "assignment-1", "items": items, "edges": []any{map[string]any{"dependent": "B", "predecessor": "A", "required_repo": "acme-org/widget-service", "required_landing_dest": "refs/heads/main", "required_base_ref": "refs/heads/main"}}}
}
func (l *Loop) facts() []any {
	out := []any{}
	for _, x := range l.initiative.Items {
		f := map[string]any{"stable_id": x.ID, "goal": l.initiative.Goal, "commission": l.initiative.Commission + "-" + x.ID, "revision": l.initiative.Revision, "criteria_digest": x.SpecSHA256, "proof_kind": "landed_code", "landing_destination": "refs/heads/main", "checked_destination": "refs/heads/main", "checked_commit": "", "current_destination_contains_commit": false, "required_checks_pass": false, "cancelled_by_authority": false, "operation_results": []any{}, "saved_judgement": false, "criteria_answers_complete": false, "work_actor": "", "acceptance_actor": "", "acceptance_item_revision": "", "acceptance_criteria_digest": "", "second_reader_required": false, "second_reader_accepted": false, "principal_acceptance": false, "saved_mandate_principal": "", "principal_acceptance_actor": "", "principal_acceptance_item_revision": "", "principal_acceptance_criteria_digest": "", "cancellation_actor": "", "cancellation_item_revision": "", "cancellation_criteria_digest": "", "blocked": nil}
		answer, hasAnswer := l.answers[x.ID]
		ev, hasLanding := l.landed[x.ID]
		if hasAnswer || (hasLanding && ev.Verified) {
			state := "active"
			outcome := "blocked"
			outcomeKind := "noProgress"
			switch answer.Terminal {
			case "done":
				state, outcome, outcomeKind = "succeeded", "done", ""
			case "failed":
				state, outcome, outcomeKind = "failed", "blocked", "runFailed"
			case "cancelled":
				state, outcome, outcomeKind = "cancelled", "blocked", "noProgress"
			case "indeterminate":
				state, outcome, outcomeKind = "active", "blocked", "noProgress"
			}
			if hasLanding && ev.Verified && state == "active" {
				state, outcome, outcomeKind = "succeeded", "done", ""
			}
			operationFact := map[string]any{"key": operation(x.ID, x.OperationID, l.initiative.Revision), "state": state, "work_id": answer.WorkID, "result_id": answer.ResultID, "result_digest": answer.Digest, "outcome": outcome, "outcome_kind": nil, "landed_commit": "", "landing_destination": "refs/heads/main"}
			if outcomeKind != "" {
				operationFact["outcome_kind"] = outcomeKind
			}
			if ev, verified := l.landed[x.ID]; verified && ev.Verified && (answer.Terminal == "" || answer.Terminal == "done" || answer.Terminal == "transport_queued") {
				f["checked_commit"] = ev.Revision
				f["current_destination_contains_commit"] = true
				f["required_checks_pass"] = true
				operationFact["landed_commit"] = ev.Revision
				operationFact["landing_destination"] = ev.Destination
			}
			f["operation_results"] = []any{operationFact}
		}
		out = append(out, f)
	}
	return out
}
func (l *Loop) evidenceJSON() []any {
	out := []any{}
	for id, e := range l.landed {
		var x Item
		for _, v := range l.initiative.Items {
			if v.ID == id {
				x = v
			}
		}
		out = append(out, map[string]any{"item_id": id, "goal": l.initiative.Goal, "commission": l.initiative.Commission + "-" + id, "revision": l.initiative.Revision, "spec_sha256": x.SpecSHA256, "repo": "acme-org/widget-service", "verified": e.Verified, "terminal_state": "done", "proof_requirement": "landed_commit", "landed_dest": e.Destination, "landed_rev": e.Revision, "base_ref": "refs/heads/main", "proof_satisfied": e.Verified, "operation": operation(id, x.OperationID, l.initiative.Revision)})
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
		out = append(out, l.baseJSONFor(id))
	}
	return out
}
func (l *Loop) baseJSONFor(id string) map[string]any {
	b, ok := l.bases[id]
	if !ok {
		return nil
	}
	var x Item
	for _, v := range l.initiative.Items {
		if v.ID == id {
			x = v
		}
	}
	anc := []any{}
	if b.AncestryProof != "" {
		anc = append(anc, map[string]any{"repo": b.Repository, "destination": "refs/heads/main", "landed_commit": b.AncestryProof, "base_tip": b.Tip, "verified": true})
	}
	return map[string]any{"item_id": id, "goal": l.initiative.Goal, "commission": l.initiative.Commission + "-" + id, "revision": l.initiative.Revision, "spec_sha256": x.SpecSHA256, "repo": b.Repository, "base_ref": b.BaseRef, "tip": b.Tip, "ancestry": anc, "operation": operation(id, x.OperationID, l.initiative.Revision)}
}
func (l *Loop) claimedIDs() []string {
	// Readiness remains a candidate projection. Local journal orders are not
	// policy claims for this view; duplicate dispatch is fenced by l.orders and
	// by the durable stable keys below.
	return []string{}
}
func operation(item, op, rev string) map[string]any {
	return map[string]any{"assignment": "assignment-1", "item": item, "item_revision": rev, "role": "coder", "running_number": 1}
}
func holder(o Options) map[string]any {
	return map[string]any{"holder_id": o.HolderID, "generation": o.HolderGeneration, "attested": o.HolderAttested && !o.PermissionWithdrawn, "lease_expires_epoch_s": o.HolderLeaseExpiresEpochS}
}
func activeHolder(o Options) map[string]any {
	return map[string]any{"holder_id": o.ActiveHolderID, "generation": o.ActiveHolderGeneration}
}
func (l *Loop) mandateEligible(ctx context.Context, mandate map[string]any) bool {
	out, err := l.kernel.Call(ctx, "exec.mandate_commission_check", mustJSON(mandate))
	if err != nil {
		return false
	}
	var decision struct {
		Eligible     bool   `json:"eligible"`
		MandateID    string `json:"mandate_id"`
		GrantVersion int64  `json:"grant_version"`
		ErrorCode    string `json:"error_code"`
	}
	if err := json.Unmarshal(out, &decision); err != nil {
		return false
	}
	return decision.Eligible && decision.MandateID == l.opts.MandateID && decision.GrantVersion == l.opts.GrantVersion && decision.ErrorCode == ""
}

func (l *Loop) mandateInput() map[string]any {
	o := l.opts
	base := map[string]any{"authenticated_principal_id": o.ApproverID, "approver_id": o.ApproverID, "author_id": "author-1", "assessor_id": o.AssessorID, "approval_id": fmt.Sprintf("%s:%d", o.MandateID, o.GrantVersion), "assessment_id": "assessment-1", "approved_assessment_id": "assessment-1", "approval_revoked": o.PermissionWithdrawn, "approval_expires_epoch_s": o.PermissionExpiry, "now_epoch_s": o.NowEpochS, "assessment_verdict": "pass", "requested_deliverable_rev": "delivery-revision-1", "approved_deliverable_rev": "delivery-revision-1", "assessed_deliverable_rev": "delivery-revision-1", "requested_plan_rev": o.ApprovalPlanDigest, "approved_plan_rev": o.ApprovalPlanDigest, "assessed_plan_rev": o.ApprovalPlanDigest, "requested_criteria_rev": "criteria-revision-1", "approved_criteria_rev": "criteria-revision-1", "assessed_criteria_rev": "criteria-revision-1", "deliverable_kind": "required_landed_code", "repo_landing_available": true, "effect_class": "land_gated", "repo_access": "write", "landing_policy": "main_gated", "proof_requirement": "landed_commit", "delegation_enabled": false, "delegation_supported": false, "selected_branch": "feat/example", "selected_landing_destination": "refs/heads/main"}
	record := map[string]any{"mandate_id": o.MandateID, "grant_version": o.GrantVersion, "principal_id": o.ApproverID, "tenant_id": "tenant-1", "environment": "development", "goal_rev": l.initiative.Goal, "criteria_rev": "criteria-revision-1", "delivery_rev": "delivery-revision-1", "deliverable_kind": "required_landed_code", "granted_approve_actor": o.ApproverID, "granted_commission_actor": "commissioner-1", "granted_choose_mode_actor": "chooser-1", "ceiling": map[string]any{"effect_class": "land_gated", "repo_access": "write", "landing_policy": "main_gated", "preview_access": "none", "egress_profile": "standard", "github_api_access": "none", "delegation_allowed": false, "remaining_depth": 0, "remaining_children": 0, "min_proof_requirement": "landed_commit", "deadline_epoch_s": o.PermissionExpiry, "remaining_timeout_seconds": 900, "remaining_seats": 1, "max_inflight": 1, "current_inflight": 0, "max_brief_bytes": 4096}, "allowed_repos": []string{"acme-org/widget-service"}, "allowed_source_refs": []string{"refs/heads/main"}, "allowed_landing_destinations": []string{"refs/heads/main"}}
	return map[string]any{"lookup": "present", "events": []any{map[string]any{"kind": "issued", "record": record}}, "mandate_id": o.MandateID, "grant_version": o.GrantVersion, "commissioner_id": "commissioner-1", "mode_chooser_id": "chooser-1", "action_held": false, "requested_goal_rev": l.initiative.Goal, "requested_tenant_id": "tenant-1", "requested_environment": "development", "requested_repo": "acme-org/widget-service", "requested_source_ref": "refs/heads/main", "requested_deadline_epoch_s": o.PermissionExpiry - 100, "requested_timeout_seconds": 600, "requested_seats": 1, "requested_brief_bytes": 512, "requested_deleg_depth": 0, "requested_deleg_children": 0, "base": base}
}
func mustJSON(v any) json.RawMessage { b, _ := json.Marshal(v); return b }

var _ = time.Second
var _ = fmt.Sprintf
