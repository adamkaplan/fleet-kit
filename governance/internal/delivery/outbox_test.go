package delivery

import (
	"context"
	"sync/atomic"
	"testing"
)

type crashHarness struct {
	calls    atomic.Int32
	crashAt  CrashPoint
	crashed  atomic.Bool
	outboxID string
}

func (h *crashHarness) Deliver(ctx context.Context, id string, payload []byte) error {
	h.calls.Add(1)
	if h.crashAt == CrashAfterSaveBeforeReply && !h.crashed.Swap(true) {
		panic(CrashSignal{})
	}
	return nil
}

func TestCrashAfterOrderSaveBeforeReplyUsesSameStableKey(t *testing.T) {
	ctx := context.Background()
	transport := &crashHarness{crashAt: CrashAfterSaveBeforeReply, outboxID: "outbox-A"}
	worker := NewOutbox(transport)

	func() {
		defer func() {
			if recover() == nil {
				t.Fatal("test did not hit the requested crash point")
			}
		}()
		_ = worker.Drain(ctx)
	}()

	// A new worker instance models process restart. It reconciles the stable
	// operation/receipt key instead of manufacturing a second logical order.
	restarted := NewOutbox(transport)
	if err := restarted.Drain(ctx); err != nil {
		t.Fatalf("restart drain: %v", err)
	}
	if got := restarted.LogicalOrderCount(ctx, "operation-A"); got != 1 {
		t.Fatalf("logical orders after restart = %d, want 1", got)
	}
}

func TestResultSavedBeforeAckAndCursorConfirmed(t *testing.T) {
	ctx := context.Background()
	outbox := NewOutbox(&crashHarness{})
	steps := outbox.CrashPlan("operation-result-A")
	want := []CrashPoint{
		CrashBeforeResultSave,
		CrashAfterResultSaveBeforeAck,
		CrashAfterAckBeforeCursorConfirm,
	}
	for i, step := range want {
		if steps[i] != step {
			t.Fatalf("step %d = %v, want %v", i, steps[i], step)
		}
	}
	if err := outbox.SaveResultThenAck(ctx, "operation-result-A", "receipt-A", []byte(`{"terminal_state":"done"}`)); err != nil {
		t.Fatalf("save result then ack: %v", err)
	}
	if !outbox.ResultSaved("operation-result-A") || !outbox.CursorConfirmed("receipt-A") {
		t.Fatal("result/cursor confirmation missing after durable ACK")
	}
}
