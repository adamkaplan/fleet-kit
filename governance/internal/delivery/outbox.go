// Package delivery implements stable-key transport reconciliation. Policy remains in the kernel.
package delivery

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"net"
	"time"

	"example.com/acme-org/fleet-kit/governance/internal/journal"
)

type Outbox struct {
	Store           *journal.Store
	RecipientSocket string
	Timeout         time.Duration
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
	Known    bool   `json:"known"`
	WorkID   string `json:"work_id"`
	Received bool   `json:"received"`
}

// Deliver reconciles at most one durable outbox row. transport_queued is committed
// before the send call; a restart therefore begins with lookup, never a blind send.
func (o *Outbox) Deliver(ctx context.Context, order journal.Order) (string, error) {
	if order.SubmissionState == "admitted" {
		return order.WorkID, nil
	}
	kind := "send"
	if order.SubmissionState == "transport_queued" {
		kind = "lookup"
	}
	if kind == "send" {
		if err := o.Store.SetOrderState(ctx, order.IdempotencyKey, "transport_queued", ""); err != nil {
			return "", err
		}
	}
	reply, err := o.call(ctx, recipientWire{Kind: kind, OperationID: order.OperationID, IdempotencyKey: order.IdempotencyKey, ItemID: order.ItemID})
	if err != nil {
		if errors.Is(err, context.DeadlineExceeded) {
			return "", err
		}
		return "", err
	}
	if kind == "lookup" && !reply.Known {
		return "", errors.New("recipient lookup unknown or absent")
	}
	if !reply.Known && !reply.Received {
		return "", errors.New("recipient did not admit order")
	}
	if err := o.Store.SetOrderState(ctx, order.IdempotencyKey, "admitted", reply.WorkID); err != nil {
		return "", err
	}
	return reply.WorkID, nil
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
