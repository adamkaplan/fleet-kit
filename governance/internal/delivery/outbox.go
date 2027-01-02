// Package delivery implements stable-key transport reconciliation. Policy remains in the kernel.
package delivery

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"sync"
	"time"

	"example.com/acme-org/fleet-kit/governance/internal/journal"
)

type Outbox struct {
	Store           *journal.Store
	RecipientSocket string
	Timeout         time.Duration
	Namespace       string
	DutyOwner       string
	LookupDeadline  time.Time
	Now             func() time.Time
	nextMu          sync.Mutex
	backoff         map[string]time.Duration
	nextDuties      map[string]time.Time
	// Recheck is called with the saved order and the exact lookup result before
	// every contact that is not already an exact-key reconciliation. Policy is
	// deliberately supplied by the service/kernel boundary, never copied here.
	Recheck func(context.Context, journal.Order, string) error
}
type RecipientCall struct {
	Kind, OperationID, IdempotencyKey, ItemID string `json:"-"`
}
type recipientWire struct {
	Kind           string `json:"kind"`
	OperationID    string `json:"operation_id"`
	IdempotencyKey string `json:"idempotency_key"`
	ItemID         string `json:"item_id"`
}
type outboxReply struct {
	Known       bool   `json:"known"`
	WorkID      string `json:"work_id"`
	Received    bool   `json:"received"`
	LookupState string `json:"lookup_state"`
}

var ErrLookupUnknown = errors.New("recipient lookup is unknown")
var ErrLookupRequired = errors.New("recipient exact-key lookup is required")
var ErrPermission = errors.New("saved order is no longer permitted")
var ErrPolicyUnknown = errors.New("saved order policy is unknown")

// Deliver reconciles at most one durable outbox row. transport_queued is committed
// before the send call; a restart therefore begins with lookup, never a blind send.
func (o *Outbox) Deliver(ctx context.Context, order journal.Order) (string, error) {
	if order.SubmissionState == "admitted" {
		return order.WorkID, nil
	}

	lookupState := "not_asked"
	kind := "send"
	if order.SubmissionState == "transport_queued" {
		_, future, err := o.recoveryDuty(ctx, order)
		if err != nil {
			return "", o.unknownDuty(ctx, order, err)
		}
		if future {
			return "", ErrLookupUnknown
		}
		kind = "lookup"
	}
	if kind == "send" {
		if err := o.permission(ctx, order, lookupState); err != nil {
			if !errors.Is(err, ErrLookupRequired) {
				return "", err
			}
			kind = "lookup"
		}
		if err := o.Store.SetOrderState(ctx, order.IdempotencyKey, "transport_queued", ""); err != nil {
			return "", err
		}
	}

	reply, err := o.call(ctx, recipientWire{Kind: kind, OperationID: order.OperationID, IdempotencyKey: order.IdempotencyKey, ItemID: order.ItemID})
	if err != nil {
		return "", o.unknownDuty(ctx, order, err)
	}
	if kind == "lookup" {
		if reply.Known {
			work, err := o.admit(ctx, order, reply)
			if err != nil {
				return "", o.unknownDuty(ctx, order, err)
			}
			if err := o.closeRecoveryDuty(ctx, order); err != nil {
				return "", errors.Join(ErrLookupUnknown, err)
			}
			return work, nil
		}
		lookupState = reply.LookupState
		if lookupState == "" {
			return "", o.unknownDuty(ctx, order, ErrLookupUnknown)
		}
		if lookupState != "confirmed_absent" {
			return "", o.unknownDuty(ctx, order, ErrLookupUnknown)
		}
		retried, err := o.retryAlreadyCommitted(ctx, order)
		if err != nil {
			return "", o.unknownDuty(ctx, order, err)
		}
		if err := o.permission(ctx, order, lookupState); err != nil {
			return "", err
		}
		if !retried {
			if err := o.commitRetry(ctx, order); err != nil {
				return "", err
			}
		}
		if err := o.closeRecoveryDuty(ctx, order); err != nil {
			return "", errors.Join(ErrLookupUnknown, err)
		}
		reply, err = o.call(ctx, recipientWire{Kind: "send", OperationID: order.OperationID, IdempotencyKey: order.IdempotencyKey, ItemID: order.ItemID})
		if err != nil {
			return "", o.unknownDuty(ctx, order, err)
		}
	}
	if !reply.Known && !reply.Received {
		return "", o.unknownDuty(ctx, order, errors.New("recipient did not admit order"))
	}
	return o.admit(ctx, order, reply)
}

func (o *Outbox) permission(ctx context.Context, order journal.Order, lookup string) error {
	if o.Recheck == nil {
		return nil
	}
	if err := o.Recheck(ctx, order, lookup); err != nil {
		if errors.Is(err, ErrLookupRequired) {
			return err
		}
		if errors.Is(err, ErrPolicyUnknown) {
			return o.unknownDuty(ctx, order, err)
		}
		if dutyErr := o.refusedDuty(ctx, order, err); dutyErr != nil {
			return errors.Join(ErrPermission, err, dutyErr)
		}
		return errors.Join(ErrPermission, err)
	}
	return nil
}

func (o *Outbox) admit(ctx context.Context, order journal.Order, reply outboxReply) (string, error) {
	if reply.WorkID == "" && (reply.Known || reply.Received) {
		return "", o.unknownDuty(ctx, order, errors.New("admission omitted work id"))
	}
	if err := o.Store.SetOrderState(ctx, order.IdempotencyKey, "admitted", reply.WorkID); err != nil {
		return "", err
	}
	return reply.WorkID, nil
}

func (o *Outbox) recoveryAggregate(order journal.Order) string {
	return o.Namespace + "::recovery::" + order.IdempotencyKey
}

func (o *Outbox) retryAggregate(order journal.Order) string {
	return o.Namespace + "::retry::" + order.IdempotencyKey
}

func (o *Outbox) now() time.Time {
	if o.Now != nil {
		return o.Now()
	}
	return time.Now()
}

func (o *Outbox) dutyAvailable(key string) time.Time {
	now := o.now()
	o.nextMu.Lock()
	defer o.nextMu.Unlock()
	if o.backoff == nil {
		o.backoff = map[string]time.Duration{}
	}
	if o.nextDuties == nil {
		o.nextDuties = map[string]time.Time{}
	}
	if !o.LookupDeadline.IsZero() {
		if o.LookupDeadline.After(now) {
			o.nextDuties[key] = o.LookupDeadline
		} else {
			o.nextDuties[key] = now
		}
		return o.nextDuties[key]
	}
	delay := o.backoff[key]
	if delay <= 0 {
		delay = time.Second
	} else if delay < time.Minute {
		delay *= 2
		if delay > time.Minute {
			delay = time.Minute
		}
	}
	o.backoff[key] = delay
	o.nextDuties[key] = now.Add(delay)
	return o.nextDuties[key]
}

func (o *Outbox) recoveryDuty(ctx context.Context, order journal.Order) (due, future bool, err error) {
	if o.Store == nil {
		return false, false, errors.New("outbox store is required")
	}
	key := o.recoveryAggregate(order)
	o.nextMu.Lock()
	next := o.nextDuties[key]
	o.nextMu.Unlock()
	if !next.IsZero() {
		if next.After(o.now()) {
			return false, true, nil
		}
		return true, false, nil
	}
	_, duties, err := o.Store.ReadProjection(ctx, key)
	if err != nil {
		return false, false, err
	}
	for _, duty := range duties {
		if duty.StableKey == order.IdempotencyKey || duty.DutyID == o.recoveryAggregate(order)+"::duty" || duty.DutyID == o.recoveryAggregate(order)+"::duty::"+duty.Kind {
			if duty.AvailableAt.After(o.now()) {
				return false, true, nil
			}
			return true, false, nil
		}
	}
	return false, false, nil
}

func (o *Outbox) closeRecoveryDuty(ctx context.Context, order journal.Order) error {
	defer func() {
		o.nextMu.Lock()
		delete(o.nextDuties, o.recoveryAggregate(order))
		o.nextMu.Unlock()
	}()
	if o.Store == nil {
		return errors.New("outbox store is required")
	}
	_, duties, err := o.Store.ReadProjection(ctx, o.recoveryAggregate(order))
	if err != nil {
		return err
	}
	for _, duty := range duties {
		if duty.StableKey == order.IdempotencyKey || duty.DutyID == o.recoveryAggregate(order)+"::duty" {
			if err := o.Store.CloseDuty(ctx, duty.DutyID); err != nil {
				return err
			}
		}
	}
	return nil
}

func (o *Outbox) retryAlreadyCommitted(ctx context.Context, order journal.Order) (bool, error) {
	if o.Store == nil {
		return false, errors.New("outbox store is required")
	}
	facts, _, err := o.Store.ReadProjection(ctx, o.retryAggregate(order))
	if err != nil {
		return false, err
	}
	if facts["committed"] == nil {
		return false, nil
	}
	return true, o.verifyRetryFact(order, facts["committed"])
}

func (o *Outbox) verifyRetryFact(order journal.Order, raw []byte) error {
	var fact struct {
		IdempotencyKey     string `json:"idempotency_key"`
		ResolvedBaseDigest string `json:"resolved_base_digest"`
	}
	if err := json.Unmarshal(raw, &fact); err != nil || fact.IdempotencyKey != order.IdempotencyKey || fact.ResolvedBaseDigest != order.ResolvedBaseDigest {
		return errors.New("retry fence identity or digest changed")
	}
	return nil
}

func (o *Outbox) commitRetry(ctx context.Context, order journal.Order) error {
	fact, _ := json.Marshal(struct {
		IdempotencyKey     string `json:"idempotency_key"`
		ResolvedBaseDigest string `json:"resolved_base_digest"`
	}{order.IdempotencyKey, order.ResolvedBaseDigest})
	result, err := o.Store.ApplyTransition(ctx, journal.Transition{
		EventID: o.retryAggregate(order) + "::committed", AggregateID: o.retryAggregate(order),
		FactKey: "committed", Fact: fact,
	})
	if err != nil {
		if errors.Is(err, journal.ErrRevisionConflict) {
			return errors.Join(ErrLookupUnknown, err)
		}
		return err
	}
	if result.Replay {
		facts, _, readErr := o.Store.ReadProjection(ctx, o.retryAggregate(order))
		if readErr != nil {
			return errors.Join(ErrLookupUnknown, readErr)
		}
		if err := o.verifyRetryFact(order, facts["committed"]); err != nil {
			return errors.Join(ErrLookupUnknown, err)
		}
	}
	return nil
}

func (o *Outbox) refusedDuty(ctx context.Context, order journal.Order, cause error) error {
	return o.saveDuty(ctx, order, "permission_refused", cause)
}

func (o *Outbox) unknownDuty(ctx context.Context, order journal.Order, cause error) error {
	if err := o.saveDuty(ctx, order, "reconcile_order", cause); err != nil {
		return errors.Join(ErrLookupUnknown, cause, err)
	}
	return errors.Join(ErrLookupUnknown, cause)
}

func (o *Outbox) saveDuty(ctx context.Context, order journal.Order, kind string, cause error) error {
	if o.Store == nil {
		return errors.New("outbox store is required")
	}
	owner := o.DutyOwner
	if owner == "" {
		owner = "governance-recovery"
	}
	aggregate := o.recoveryAggregate(order)
	available := o.dutyAvailable(aggregate)
	dutyID := aggregate + "::duty"
	_, existing, readErr := o.Store.ReadProjection(ctx, aggregate)
	if readErr != nil {
		return readErr
	}
	changed := false
	for _, duty := range existing {
		if duty.Kind != kind {
			changed = true
		}
		if duty.Kind == kind {
			dutyID = duty.DutyID
		}
	}
	result, err := o.Store.ApplyTransition(ctx, journal.Transition{
		EventID: aggregate + "::" + kind, AggregateID: aggregate,
		FactKey: "state", Fact: []byte(fmt.Sprintf(`{"reason":%q}`, cause.Error())),
		NextDuty: &journal.Duty{DutyID: dutyID, OperationID: order.OperationID,
			Kind: kind, AvailableAt: available, Owner: owner, StableKey: order.IdempotencyKey},
	})
	if errors.Is(err, journal.ErrRevisionConflict) && changed {
		newID := aggregate + "::duty::" + kind
		var transitionErr error
		for revision := int64(1); revision <= 128; revision++ {
			_, transitionErr = o.Store.ApplyTransition(ctx, journal.Transition{
				ExpectedRevision: revision, EventID: aggregate + "::kind::" + kind, AggregateID: aggregate,
				FactKey: "state", Fact: []byte(fmt.Sprintf(`{"reason":%q}`, cause.Error())),
				NextDuty: &journal.Duty{DutyID: newID, OperationID: order.OperationID, Kind: kind,
					AvailableAt: available, Owner: owner, StableKey: order.IdempotencyKey},
			})
			if transitionErr == nil {
				for _, duty := range existing {
					if duty.DutyID != newID {
						if closeErr := o.Store.CloseDuty(ctx, duty.DutyID); closeErr != nil {
							return closeErr
						}
					}
				}
				return nil
			}
			if !errors.Is(transitionErr, journal.ErrRevisionConflict) {
				return transitionErr
			}
		}
		return errors.Join(journal.ErrRevisionConflict, transitionErr)
	}
	if errors.Is(err, journal.ErrRevisionConflict) && !changed {
		for _, duty := range existing {
			if duty.Kind == kind {
				return o.Store.RescheduleDuty(ctx, duty.DutyID, available)
			}
		}
		return err
	}
	if err != nil {
		return err
	}
	if result.Replay {
		if err := o.Store.RescheduleDuty(ctx, dutyID, available); err != nil {
			return err
		}
	}
	return nil
}

func (o *Outbox) call(ctx context.Context, call recipientWire) (outboxReply, error) {
	d := net.Dialer{Timeout: o.Timeout}
	if d.Timeout == 0 {
		d.Timeout = 5 * time.Second
	}
	conn, err := d.DialContext(ctx, "unix", o.RecipientSocket)
	if err != nil {
		return outboxReply{}, err
	}
	defer conn.Close()
	deadline := time.Now().Add(o.Timeout)
	if o.Timeout == 0 {
		deadline = time.Now().Add(10 * time.Second)
	}
	_ = conn.SetDeadline(deadline)
	if err = json.NewEncoder(conn).Encode(call); err != nil {
		return outboxReply{}, err
	}
	var r outboxReply
	err = json.NewDecoder(bufio.NewReader(conn)).Decode(&r)
	return r, err
}
