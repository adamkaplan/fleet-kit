package service

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"strings"

	"example.com/acme-org/fleet-kit/governance/internal/delivery"
	"example.com/acme-org/fleet-kit/governance/internal/journal"
)

var ErrEventConflict = journal.ErrEventConflict
var ErrUnknownEventKind = errors.New("unknown event effect kind")
var ErrMalformedEventDecision = errors.New("malformed gov.step_event output")
var ErrUnknownEventItem = codeError("unknown_event_item")

const EventScopeItem = "item"
const EventScopeInitiative = "initiative"

// DecisionEvent is the exact transport fact presented to the ordered-event kernel step.
type DecisionEvent struct {
	EventID                  string `json:"event_id"`
	InitiativeID             string `json:"initiative_id"`
	Source                   string `json:"source"`
	ContentDigest            string `json:"content_digest"`
	Answer                   string `json:"answer"`
	Sequence                 int64  `json:"sequence"`
	Kind                     string `json:"kind"`
	ItemID                   string `json:"item_id"`
	Scope                    string `json:"scope"`
	MandateID                string `json:"mandate_id"`
	HolderID                 string `json:"holder_id"`
	PreviousHolderID         string `json:"previous_holder_id"`
	GrantVersion             int64  `json:"grant_version"`
	HolderGeneration         int64  `json:"holder_generation"`
	PreviousHolderGeneration int64  `json:"previous_holder_generation"`
}

// EventDecision is the durable answer returned by the service. Result is the kernel's
// opaque stored_answer; it is never synthesized by the Go shell.
type EventDecision struct {
	EventID, InitiativeID, Source, ContentDigest             string
	Kind, ItemID, Scope, Decision, Result, ErrorCode         string
	MandateID, HolderID, PreviousHolderID                    string
	GrantVersion, HolderGeneration, PreviousHolderGeneration int64
	Sequence, LastApplied, NextSequence                      int64
	AppliedEvents, WaitingEvents                             []journal.Event
}

type kernelStreamEvent struct {
	Sequence      *int64  `json:"sequence"`
	ContentDigest *string `json:"content_digest"`
	StoredAnswer  *string `json:"stored_answer"`
}

type kernelEventDecision struct {
	InitiativeID  *string              `json:"initiative_id"`
	Source        *string              `json:"source"`
	Decision      *string              `json:"decision"`
	ErrorCode     *string              `json:"error_code"`
	LastApplied   *int64               `json:"last_applied"`
	NextSequence  *int64               `json:"next_sequence"`
	StoredAnswer  *string              `json:"stored_answer"`
	AppliedEvents *[]kernelStreamEvent `json:"applied_events"`
	WaitingEvents *[]kernelStreamEvent `json:"waiting_events"`
}

func validateEvent(e DecisionEvent) error {
	if e.EventID == "" || e.InitiativeID == "" || e.Source == "" {
		return errors.New("event stream identity is incomplete")
	}
	if e.Sequence < 1 {
		return errors.New("event sequence must be positive")
	}
	if strings.TrimSpace(e.ContentDigest) == "" {
		return errors.New("event content digest is required")
	}
	if strings.TrimSpace(e.Kind) == "" {
		return errors.New("event effect kind is required")
	}
	if e.Scope == "" {
		e.Scope = EventScopeItem // compatibility: exact item remains explicit through item_id
	}
	if e.Scope != EventScopeItem && e.Scope != EventScopeInitiative {
		return codeError("unknown_event_scope")
	}
	if e.Scope == EventScopeItem && strings.TrimSpace(e.ItemID) == "" {
		return errors.New("item event item_id is required")
	}
	if e.Scope == EventScopeInitiative && e.ItemID != "" {
		return errors.New("initiative event cannot name an item")
	}
	effect, err := eventEffect(e.Kind)
	if err != nil {
		return err
	}
	switch effect {
	case "permission_withdrawal":
		if e.MandateID == "" || e.GrantVersion < 1 {
			return errors.New("permission event grant identity is incomplete")
		}
	case "holder_change":
		if e.HolderID == "" || e.HolderGeneration < 1 || e.PreviousHolderGeneration < 1 {
			return errors.New("holder event generation identity is incomplete")
		}
	}
	return nil
}

func eventEffect(kind string) (string, error) {
	switch strings.ToLower(strings.TrimSpace(kind)) {
	case "permission_withdrawal", "permission_withdrawn", "withdraw_permission", "withdrawal", "permission_revoked":
		return "permission_withdrawal", nil
	case "holder_change", "holder_changed", "change_holder":
		return "holder_change", nil
	case "choice", "claim", "order", "none", "no_effect":
		return "none", nil
	default:
		return "", ErrUnknownEventKind
	}
}

func (l *Loop) ApplyEvent(ctx context.Context, incoming DecisionEvent) (EventDecision, error) {
	if err := validateEvent(incoming); err != nil {
		return EventDecision{}, err
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.initiative == nil {
		return EventDecision{}, ErrMissingSavedRecord
	}
	if incoming.Scope == "" {
		incoming.Scope = EventScopeItem
	}
	if incoming.Scope == EventScopeItem && !l.hasItem(incoming.ItemID) {
		dutyKey := incoming.EventID + "::" + incoming.ItemID
		if err := l.visibleDuty(ctx, incoming.ItemID, "unknown_event_item", dutyKey); err != nil {
			return EventDecision{}, errors.Join(ErrUnknownEventItem, err)
		}
		return EventDecision{}, ErrUnknownEventItem
	}

	cursor, waiting, err := l.store.ReadEventStream(ctx, incoming.InitiativeID, incoming.Source)
	if err != nil {
		return EventDecision{}, fmt.Errorf("read event stream: %w", err)
	}
	stored, readErr := l.store.ReadEvent(ctx, incoming.InitiativeID, incoming.Source, incoming.EventID)
	if readErr == nil {
		if !sameIncomingEvent(stored, incoming) {
			return EventDecision{}, ErrEventConflict
		}
		decision := decisionFromStoredEvent(stored)
		if stored.Decision == "applied" {
			if err := l.applyEventEffectLocked(stored); err != nil {
				return EventDecision{}, err
			}
		}
		return decision, nil
	}
	if !errors.Is(readErr, journal.ErrEventNotFound) {
		return EventDecision{}, fmt.Errorf("read durable event: %w", readErr)
	}
	for _, event := range waiting {
		if event.Sequence == incoming.Sequence {
			return EventDecision{}, ErrEventConflict
		}
	}

	appliedFacts, err := l.store.ReadAppliedEvents(ctx, incoming.InitiativeID)
	if err != nil {
		return EventDecision{}, fmt.Errorf("read known event facts: %w", err)
	}
	known := make([]any, 0)
	for _, event := range appliedFacts {
		if event.Source == incoming.Source {
			known = append(known, eventKernelFact(event))
		}
	}
	waitingFacts := make([]any, 0, len(waiting))
	for _, event := range waiting {
		waitingFacts = append(waitingFacts, eventKernelFact(event))
	}
	params := map[string]any{
		"initiative_id":  incoming.InitiativeID,
		"source":         incoming.Source,
		"last_applied":   cursor,
		"sequence":       incoming.Sequence,
		"content_digest": incoming.ContentDigest,
		"known_events":   known,
		"waiting_events": waitingFacts,
	}
	if incoming.Answer != "" {
		params["incoming_answer"] = incoming.Answer
	}
	out, err := l.kernel.Call(ctx, "gov.step_event", mustJSON(params))
	if err != nil {
		return EventDecision{}, err
	}
	kernelDecision, err := parseKernelEventDecision(out)
	if err != nil {
		return EventDecision{}, err
	}
	transition, applied, held, err := buildEventTransition(incoming, cursor, waiting, kernelDecision)
	if err != nil {
		return EventDecision{}, err
	}
	transition.NextDuty = l.eventGapDutyLocked(incoming, kernelDecision)
	saved, err := l.store.ApplyEventTransition(ctx, transition)
	if err != nil {
		return EventDecision{}, err
	}
	if saved.Replay {
		stored, err := l.store.ReadEvent(ctx, incoming.InitiativeID, incoming.Source, incoming.EventID)
		if err != nil {
			return EventDecision{}, err
		}
		if !sameIncomingEvent(stored, incoming) {
			return EventDecision{}, ErrEventConflict
		}
		if stored.Decision == "applied" {
			if err := l.applyEventEffectLocked(stored); err != nil {
				return EventDecision{}, err
			}
		}
		return decisionFromStoredEvent(stored), nil
	}

	// Save is the side-effect boundary. Only the exact kernel-applied effects below
	// are exposed to dispatch, send and ACK after the atomic journal commit.
	for _, event := range applied {
		if err := l.applyEventEffectLocked(event); err != nil {
			return EventDecision{}, err
		}
	}
	if len(applied) == 0 {
		applied = nil
	}
	if len(held) == 0 {
		held = nil
	}
	return EventDecision{
		EventID: incoming.EventID, InitiativeID: incoming.InitiativeID, Source: incoming.Source,
		ContentDigest: incoming.ContentDigest, Kind: incoming.Kind, ItemID: incoming.ItemID, Scope: incoming.Scope,
		MandateID: incoming.MandateID, GrantVersion: incoming.GrantVersion, HolderID: incoming.HolderID,
		HolderGeneration: incoming.HolderGeneration, PreviousHolderID: incoming.PreviousHolderID,
		PreviousHolderGeneration: incoming.PreviousHolderGeneration,
		Decision:                 *kernelDecision.Decision, Result: *kernelDecision.StoredAnswer,
		ErrorCode: *kernelDecision.ErrorCode, Sequence: incoming.Sequence,
		LastApplied: *kernelDecision.LastApplied, NextSequence: *kernelDecision.NextSequence,
		AppliedEvents: applied, WaitingEvents: held,
	}, nil
}

func parseKernelEventDecision(raw []byte) (*kernelEventDecision, error) {
	var decision kernelEventDecision
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&decision); err != nil {
		return nil, fmt.Errorf("%w: %v", ErrMalformedEventDecision, err)
	}
	var trailing any
	if err := decoder.Decode(&trailing); err != io.EOF {
		if err == nil {
			return nil, fmt.Errorf("%w: trailing value", ErrMalformedEventDecision)
		}
		return nil, fmt.Errorf("%w: trailing value: %v", ErrMalformedEventDecision, err)
	}
	if decision.InitiativeID == nil || decision.Source == nil || decision.Decision == nil || decision.ErrorCode == nil ||
		decision.LastApplied == nil || decision.NextSequence == nil || decision.StoredAnswer == nil ||
		decision.AppliedEvents == nil || decision.WaitingEvents == nil ||
		*decision.InitiativeID == "" || *decision.Source == "" {
		return nil, fmt.Errorf("%w: incomplete output", ErrMalformedEventDecision)
	}
	if *decision.LastApplied < 0 || *decision.NextSequence < 1 || *decision.NextSequence != *decision.LastApplied+1 {
		return nil, fmt.Errorf("%w: invalid cursor", ErrMalformedEventDecision)
	}
	switch *decision.Decision {
	case "applied", "stored_answer", "waiting", "refused":
	default:
		return nil, fmt.Errorf("%w: unknown decision %q", ErrMalformedEventDecision, *decision.Decision)
	}
	for _, events := range []*[]kernelStreamEvent{decision.AppliedEvents, decision.WaitingEvents} {
		for _, event := range *events {
			if event.Sequence == nil || *event.Sequence < 1 || event.ContentDigest == nil || *event.ContentDigest == "" || event.StoredAnswer == nil {
				return nil, fmt.Errorf("%w: incomplete stream event", ErrMalformedEventDecision)
			}
		}
	}
	return &decision, nil
}

func buildEventTransition(incoming DecisionEvent, cursor int64, waiting []journal.Event, out *kernelEventDecision) (journal.EventTransition, []journal.Event, []journal.Event, error) {
	if *out.InitiativeID != incoming.InitiativeID || *out.Source != incoming.Source {
		return journal.EventTransition{}, nil, nil, fmt.Errorf("%w: initiative/source echo mismatch", ErrMalformedEventDecision)
	}
	known := append([]journal.Event(nil), waiting...)
	materialize := func(raw kernelStreamEvent) (journal.Event, error) {
		if *raw.Sequence == incoming.Sequence && *raw.ContentDigest == incoming.ContentDigest {
			if *raw.StoredAnswer != *out.StoredAnswer {
				return journal.Event{}, fmt.Errorf("%w: incoming answer mismatch", ErrMalformedEventDecision)
			}
			return eventFromIncoming(incoming, *raw.StoredAnswer), nil
		}
		for _, event := range known {
			if event.Sequence == *raw.Sequence && event.ContentDigest == *raw.ContentDigest {
				if event.Answer != *raw.StoredAnswer {
					return journal.Event{}, fmt.Errorf("%w: waiting answer mismatch", ErrMalformedEventDecision)
				}
				return event, nil
			}
		}
		return journal.Event{}, fmt.Errorf("%w: event output was not an input fact", ErrMalformedEventDecision)
	}
	applied := make([]journal.Event, 0, len(*out.AppliedEvents))
	for _, raw := range *out.AppliedEvents {
		event, err := materialize(raw)
		if err != nil {
			return journal.EventTransition{}, nil, nil, err
		}
		applied = append(applied, event)
	}
	held := make([]journal.Event, 0, len(*out.WaitingEvents))
	for _, raw := range *out.WaitingEvents {
		event, err := materialize(raw)
		if err != nil {
			return journal.EventTransition{}, nil, nil, err
		}
		held = append(held, event)
	}

	switch *out.Decision {
	case "applied":
		if len(applied) == 0 || *out.LastApplied != cursor+int64(len(applied)) || *out.StoredAnswer != incoming.Answer {
			return journal.EventTransition{}, nil, nil, fmt.Errorf("%w: invalid applied transition", ErrMalformedEventDecision)
		}
		found := false
		for i, event := range applied {
			if event.Sequence != cursor+int64(i)+1 {
				return journal.EventTransition{}, nil, nil, fmt.Errorf("%w: applied events are not contiguous", ErrMalformedEventDecision)
			}
			found = found || event.EventID == incoming.EventID
		}
		if !found {
			return journal.EventTransition{}, nil, nil, fmt.Errorf("%w: applied transition omitted incoming event", ErrMalformedEventDecision)
		}
		if *out.ErrorCode != "" {
			return journal.EventTransition{}, nil, nil, fmt.Errorf("%w: applied transition has error", ErrMalformedEventDecision)
		}
	case "waiting":
		if len(applied) != 0 || *out.LastApplied != cursor || *out.StoredAnswer != incoming.Answer {
			return journal.EventTransition{}, nil, nil, fmt.Errorf("%w: invalid waiting transition", ErrMalformedEventDecision)
		}
		found := false
		for _, event := range held {
			found = found || event.EventID == incoming.EventID
		}
		if !found || *out.ErrorCode != "event_gap" {
			return journal.EventTransition{}, nil, nil, fmt.Errorf("%w: waiting transition omitted event or gap", ErrMalformedEventDecision)
		}
	case "refused":
		if len(applied) != 0 || *out.LastApplied != cursor || *out.ErrorCode == "" {
			return journal.EventTransition{}, nil, nil, fmt.Errorf("%w: invalid refused transition", ErrMalformedEventDecision)
		}
	case "stored_answer":
		// A positive read should make this unreachable, but accept it only when the
		// journal race inserted the exact event between reads; never apply an effect.
		if len(applied) != 0 || *out.LastApplied != cursor {
			return journal.EventTransition{}, nil, nil, fmt.Errorf("%w: invalid stored answer transition", ErrMalformedEventDecision)
		}
	}

	transitionEvent := eventFromIncoming(incoming, *out.StoredAnswer)
	transitionEvent.Decision = *out.Decision
	transitionEvent.ErrorCode = *out.ErrorCode
	transitionEvent.LastApplied = *out.LastApplied
	transitionEvent.NextSequence = *out.NextSequence
	return journal.EventTransition{
		Event: transitionEvent, ExpectedLastApplied: cursor,
		LastApplied: *out.LastApplied, NextSequence: *out.NextSequence,
		Decision: *out.Decision, ErrorCode: *out.ErrorCode,
		AppliedEvents: applied, WaitingEvents: held,
	}, applied, held, nil
}

func (l *Loop) eventGapDutyLocked(event DecisionEvent, out *kernelEventDecision) *journal.Duty {
	if *out.Decision != "waiting" || *out.ErrorCode != "event_gap" {
		return nil
	}
	operationID := event.ItemID
	if l.initiative != nil {
		for _, item := range l.initiative.Items {
			if item.ID == event.ItemID && item.OperationID != "" {
				operationID = item.OperationID
				break
			}
		}
	}
	stable := event.InitiativeID + "::" + event.Source + "::" + fmt.Sprint(*out.NextSequence)
	return &journal.Duty{
		DutyID: "event-gap::" + stable, OperationID: operationID, Kind: "reconcile_event_order",
		AvailableAt: l.now(), Owner: "governance-service", StableKey: stable,
	}
}

func eventKernelFact(event journal.Event) any {
	return map[string]any{"sequence": event.Sequence, "content_digest": event.ContentDigest, "stored_answer": event.Answer}
}

func eventFromIncoming(event DecisionEvent, answer string) journal.Event {
	return journal.Event{EventID: event.EventID, InitiativeID: event.InitiativeID, Source: event.Source,
		Sequence: event.Sequence, ContentDigest: event.ContentDigest, Kind: event.Kind, ItemID: event.ItemID, Scope: event.Scope,
		MandateID: event.MandateID, GrantVersion: event.GrantVersion, HolderID: event.HolderID,
		HolderGeneration: event.HolderGeneration, PreviousHolderID: event.PreviousHolderID,
		PreviousHolderGeneration: event.PreviousHolderGeneration, Answer: answer}
}

func sameIncomingEvent(stored journal.Event, incoming DecisionEvent) bool {
	return stored.EventID == incoming.EventID && stored.InitiativeID == incoming.InitiativeID && stored.Source == incoming.Source &&
		stored.Sequence == incoming.Sequence && stored.ContentDigest == incoming.ContentDigest &&
		stored.Kind == incoming.Kind && stored.ItemID == incoming.ItemID && stored.Scope == incoming.Scope && stored.Answer == incoming.Answer &&
		stored.MandateID == incoming.MandateID && stored.GrantVersion == incoming.GrantVersion &&
		stored.HolderID == incoming.HolderID && stored.HolderGeneration == incoming.HolderGeneration &&
		stored.PreviousHolderID == incoming.PreviousHolderID && stored.PreviousHolderGeneration == incoming.PreviousHolderGeneration
}

func decisionFromStoredEvent(event journal.Event) EventDecision {
	fact := journal.Event{EventID: event.EventID, InitiativeID: event.InitiativeID, Source: event.Source,
		Sequence: event.Sequence, ContentDigest: event.ContentDigest, Kind: event.Kind, ItemID: event.ItemID, Scope: event.Scope,
		MandateID: event.MandateID, GrantVersion: event.GrantVersion, HolderID: event.HolderID,
		HolderGeneration: event.HolderGeneration, PreviousHolderID: event.PreviousHolderID,
		PreviousHolderGeneration: event.PreviousHolderGeneration, Answer: event.Answer}
	decision := EventDecision{EventID: event.EventID, InitiativeID: event.InitiativeID, Source: event.Source,
		ContentDigest: event.ContentDigest, Kind: event.Kind, ItemID: event.ItemID, Scope: event.Scope,
		MandateID: event.MandateID, GrantVersion: event.GrantVersion, HolderID: event.HolderID,
		HolderGeneration: event.HolderGeneration, PreviousHolderID: event.PreviousHolderID,
		PreviousHolderGeneration: event.PreviousHolderGeneration,
		Decision:                 event.Decision, Result: event.Answer, ErrorCode: event.ErrorCode, Sequence: event.Sequence,
		LastApplied: event.LastApplied, NextSequence: event.NextSequence}
	if event.Decision == "applied" {
		decision.AppliedEvents = []journal.Event{fact}
	} else if event.Decision == "waiting" {
		decision.WaitingEvents = []journal.Event{fact}
	}
	return decision
}

func (l *Loop) applyEventEffectLocked(event journal.Event) error {
	if event.Scope == "" {
		event.Scope = EventScopeItem
	}
	effect, err := eventEffect(event.Kind)
	if err != nil {
		return err
	}
	switch effect {
	case "permission_withdrawal":
		if event.MandateID == "" || event.GrantVersion < 1 {
			return errors.New("applied permission event grant identity is incomplete")
		}
		key := event.ItemID
		if event.Scope == EventScopeInitiative {
			key = EventScopeInitiative
		}
		l.permissionEvents[key] = appendEventIdentity(l.permissionEvents[key], event)
	case "holder_change":
		if event.HolderID == "" || event.HolderGeneration < 1 || event.PreviousHolderGeneration < 1 {
			return errors.New("applied holder event generation identity is incomplete")
		}
		key := event.ItemID
		if event.Scope == EventScopeInitiative {
			key = EventScopeInitiative
		}
		l.holderEvents[key] = appendEventIdentity(l.holderEvents[key], event)
	}
	return nil
}

func appendEventIdentity(events []journal.Event, incoming journal.Event) []journal.Event {
	for _, event := range events {
		if event.EventID == incoming.EventID && event.InitiativeID == incoming.InitiativeID && event.Source == incoming.Source {
			return events
		}
	}
	return append(events, incoming)
}
func eventItems(events map[string][]journal.Event, itemID string) []journal.Event {
	out := append([]journal.Event(nil), events[EventScopeInitiative]...)
	return append(out, events[itemID]...)
}
func (l *Loop) eventBlockReasonLocked(itemID string, grantVersion int64, holder journal.HolderState) string {
	for _, event := range eventItems(l.permissionEvents, itemID) {
		if event.MandateID == l.opts.MandateID && event.GrantVersion >= grantVersion {
			return "permission_withdrawn"
		}
	}
	for _, event := range eventItems(l.holderEvents, itemID) {
		if holder.Generation < event.HolderGeneration {
			return ErrHolderGenerationStale.Error()
		}
		if holder.Generation == event.HolderGeneration && event.HolderID != "" && holder.HolderID != event.HolderID {
			return "holder_identity_fenced"
		}
		if event.PreviousHolderGeneration > 0 && holder.Generation == event.PreviousHolderGeneration &&
			(event.PreviousHolderID == "" || holder.HolderID == event.PreviousHolderID) {
			return "holder_change_fenced"
		}
	}
	return ""
}
func (l *Loop) eventBlocksItemLocked(itemID string, grantVersion int64, holder journal.HolderState) bool {
	return l.eventBlockReasonLocked(itemID, grantVersion, holder) != ""
}

type kernelAckAuthorityDecision struct {
	AllowAck  bool   `json:"allow_ack"`
	ErrorCode string `json:"error_code"`
}

func decodeKernelAckAuthority(raw []byte) (kernelAckAuthorityDecision, error) {
	var fields map[string]json.RawMessage
	if err := json.Unmarshal(raw, &fields); err != nil {
		return kernelAckAuthorityDecision{}, err
	}
	allowRaw, hasAllow := fields["allow_ack"]
	codeRaw, hasCode := fields["error_code"]
	if !hasAllow || !hasCode {
		return kernelAckAuthorityDecision{}, errors.New("ACK decision is missing required fields")
	}
	var decision kernelAckAuthorityDecision
	if err := json.Unmarshal(allowRaw, &decision.AllowAck); err != nil {
		return kernelAckAuthorityDecision{}, err
	}
	if err := json.Unmarshal(codeRaw, &decision.ErrorCode); err != nil {
		return kernelAckAuthorityDecision{}, err
	}
	if decision.AllowAck == (decision.ErrorCode != "") {
		return kernelAckAuthorityDecision{}, errors.New("ACK decision fields contradict")
	}
	return decision, nil
}

// RecordAck is the service ACK boundary. It observes the same durable event effects as dispatch
// and outbox recheck, preventing an old holder from recording an ACK after holder change.
func (l *Loop) RecordAck(ctx context.Context, aggregate, itemID, receipt string) error {
	l.mu.Lock()
	defer l.mu.Unlock()
	holder, err := l.readHolderState(ctx)
	if err != nil {
		return err
	}
	if code := l.eventBlockReasonLocked(itemID, l.opts.GrantVersion, holder); code != "" {
		return codeError(code)
	}
	approval, err := l.readApproval(ctx)
	if err != nil {
		return err
	}
	if code := l.eventBlockReasonLocked(itemID, approval.GrantVersion, holder); code != "" {
		return codeError(code)
	}
	item, ok := l.item(itemID)
	if !ok {
		return ErrUnknownEventItem
	}
	claim, err := l.store.ActiveClaim(ctx, l.itemKey(item))
	if err != nil {
		if errors.Is(err, journal.ErrClaimNotFound) {
			return fmt.Errorf("%w: ACK claim", ErrMissingSavedRecord)
		}
		return fmt.Errorf("read ACK claim: %w", err)
	}
	order, err := l.store.OrderForItemKey(ctx, claim.ItemKey)
	if err != nil {
		return fmt.Errorf("read ACK order: %w", err)
	}
	results, err := l.store.Results(ctx, claim.ItemKey)
	if err != nil {
		return fmt.Errorf("read ACK result: %w", err)
	}
	var result journal.Result
	for _, candidate := range results {
		if candidate.ReceiptID == receipt {
			result = candidate
			break
		}
	}
	if result.ReceiptID == "" {
		return ErrMissingSavedRecord
	}
	params := map[string]any{
		"holder": holderView(holder), "active_holder": activeHolderView(holder), "now_epoch_s": l.nowEpoch(),
		"operation_id": item.OperationID, "item_id": itemID, "spec_sha256": item.SpecSHA256,
		"expected_item_key": l.itemKey(item), "expected_receipt_id": receipt,
		"claim": map[string]any{"item_key": claim.ItemKey, "item_id": claim.ItemID,
			"operation_id": claim.OperationID, "holder_id": claim.HolderID, "holder_gen": claim.HolderGen},
		"order": map[string]any{"idempotency_key": order.IdempotencyKey, "item_key": order.ItemKey,
			"item_id": order.ItemID, "operation_id": order.OperationID, "spec_sha256": order.SpecSHA256,
			"work_id": order.WorkID, "submission_state": order.SubmissionState},
		"result": map[string]any{"receipt_id": result.ReceiptID, "operation_id": result.OperationID,
			"item_id": result.ItemID, "work_id": result.WorkID, "result_id": result.ResultID,
			"result_digest": result.Digest, "end_state": result.EndState},
	}
	out, err := l.kernel.Call(ctx, "gov.step_ack_authority", mustJSON(params))
	if err != nil {
		return fmt.Errorf("%w: step_ack_authority: %v", delivery.ErrPolicyUnknown, err)
	}
	decision, decodeErr := decodeKernelAckAuthority(out)
	if decodeErr != nil {
		return delivery.PolicyUnknown("ack_decision_decode_failed", decodeErr)
	}
	if !decision.AllowAck {
		return codeError(decision.ErrorCode)
	}
	if err := l.store.RecordAckUnderLease(ctx, aggregate, claim.ItemKey, itemID, receipt, l.opts.Namespace, holder.HolderID, holder.Generation, holder.ActiveGeneration, l.ackClockEpochForSQL(), holder.Attested,
		journal.AckAuthority{
			ClaimItemKey: claim.ItemKey, ClaimItemID: claim.ItemID, ClaimOperationID: claim.OperationID,
			ClaimHolderID: claim.HolderID, ClaimHolderGen: claim.HolderGen,
			OrderID: order.IdempotencyKey, OrderItemKey: order.ItemKey, OrderItemID: order.ItemID,
			OrderOperationID: order.OperationID, OrderSpecSHA256: order.SpecSHA256,
			OrderWorkID: order.WorkID, OrderSubmissionState: order.SubmissionState,
			ResultReceiptID: result.ReceiptID, ResultOperationID: result.OperationID, ResultItemID: result.ItemID,
			ResultWorkID: result.WorkID, ResultID: result.ResultID, ResultDigest: result.Digest, ResultEndState: result.EndState,
			LeaseExpiresEpochS: holder.LeaseExpiresEpochS, ExpectedRevision: holder.ExpectedRevision,
		}); err != nil {
		switch {
		case errors.Is(err, journal.ErrHolderLeaseExpired):
			return ErrHolderLeaseExpired
		case errors.Is(err, journal.ErrHolderLeaseMissing):
			return ErrHolderLeaseMissing
		case errors.Is(err, journal.ErrHolderGenerationStale):
			return ErrHolderGenerationStale
		case errors.Is(err, journal.ErrHolderUnattested):
			return ErrHolderUnattested
		case errors.Is(err, journal.ErrMissingSavedRecord):
			return ErrMissingSavedRecord
		case errors.Is(err, journal.ErrAckBindingMismatch):
			return codeError("receipt_binding_mismatch")
		}
		return fmt.Errorf("%w: record exact ACK: %v", delivery.ErrPolicyUnknown, err)
	}
	return nil
}
