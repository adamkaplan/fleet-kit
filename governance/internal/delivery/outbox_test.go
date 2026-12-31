package delivery

import (
	"bufio"
	"context"
	"encoding/json"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"example.com/acme-org/fleet-kit/governance/internal/journal"
)

type recipientCall struct {
	OperationID    string `json:"operation_id"`
	IdempotencyKey string `json:"idempotency_key"`
	ItemID         string `json:"item_id"`
}

type countingRecipient struct {
	t      *testing.T
	ln     net.Listener
	ack    atomic.Bool
	first  chan recipientCall
	mu     sync.Mutex
	calls  []recipientCall
	doneCh chan struct{}
}

func newCountingRecipient(t *testing.T) *countingRecipient {
	t.Helper()
	path := filepath.Join(t.TempDir(), "recipient.sock")
	ln, err := net.Listen("unix", path)
	if err != nil {
		t.Fatalf("listen recipient: %v", err)
	}
	r := &countingRecipient{
		t: t, ln: ln, first: make(chan recipientCall, 1), doneCh: make(chan struct{}),
	}
	go r.serve()
	t.Cleanup(func() {
		close(r.doneCh)
		_ = ln.Close()
	})
	return r
}

func (r *countingRecipient) path() string { return r.ln.Addr().String() }

func (r *countingRecipient) serve() {
	for {
		conn, err := r.ln.Accept()
		if err != nil {
			select {
			case <-r.doneCh:
				return
			default:
				r.t.Errorf("accept recipient: %v", err)
				return
			}
		}
		go r.handle(conn)
	}
}

func (r *countingRecipient) handle(conn net.Conn) {
	defer conn.Close()
	var call recipientCall
	if err := json.NewDecoder(bufio.NewReader(conn)).Decode(&call); err != nil {
		r.t.Errorf("decode recipient call: %v", err)
		return
	}
	r.mu.Lock()
	r.calls = append(r.calls, call)
	r.mu.Unlock()
	select {
	case r.first <- call:
	default:
	}
	if r.ack.Load() {
		_, _ = conn.Write([]byte(`{"received":true}` + "\n"))
	}
}

func (r *countingRecipient) allowReplies() { r.ack.Store(true) }

func (r *countingRecipient) distinctKeys() map[string]int {
	r.mu.Lock()
	defer r.mu.Unlock()
	got := make(map[string]int)
	for _, call := range r.calls {
		got[call.IdempotencyKey]++
	}
	return got
}

func requiredEnv(t *testing.T, name string) string {
	t.Helper()
	value := os.Getenv(name)
	if value == "" {
		t.Fatalf("%s is required for real-process crash tests", name)
	}
	return value
}

func startSyntheticProcess(t *testing.T, recipientPath, crashPoint string) *exec.Cmd {
	t.Helper()
	binary := requiredEnv(t, "GOVERNANCE_TEST_SERVICE_BINARY")
	cmd := exec.Command(binary, "run-test-scenario", "synthetic-abc")
	cmd.Env = append(os.Environ(),
		"GOVERNANCE_TEST_DATABASE_URL="+requiredEnv(t, "GOVERNANCE_TEST_DATABASE_URL"),
		"GOVERNANCE_TEST_KERNEL="+requiredEnv(t, "GOVERNANCE_TEST_KERNEL"),
		"GOVERNANCE_TEST_RECIPIENT_SOCKET="+recipientPath,
		"GOVERNANCE_TEST_CRASH_POINT="+crashPoint,
	)
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	if err := cmd.Start(); err != nil {
		t.Fatalf("start service: %v", err)
	}
	return cmd
}

func waitForCall(t *testing.T, calls <-chan recipientCall) recipientCall {
	t.Helper()
	select {
	case call := <-calls:
		return call
	case <-time.After(20 * time.Second):
		t.Fatal("recipient received no order")
		return recipientCall{}
	}
}

func waitForExit(t *testing.T, cmd *exec.Cmd) error {
	t.Helper()
	done := make(chan error, 1)
	go func() { done <- cmd.Wait() }()
	select {
	case err := <-done:
		return err
	case <-time.After(30 * time.Second):
		_ = cmd.Process.Kill()
		t.Fatal("service did not finish")
		return nil
	}
}

// The test owns a real OS process, a real disposable PostgreSQL, the compiled
// kernel and a local stand-in recipient. It kills after the order is durably
// saved and before any reply, then starts the service again on the same stores.
func TestCrashAfterOrderSaveBeforeReplyUsesSameStableKey(t *testing.T) {
	recipient := newCountingRecipient(t)
	first := startSyntheticProcess(t, recipient.path(), "after_order_saved_before_recipient_reply")
	call := waitForCall(t, recipient.first)
	if call.IdempotencyKey == "" || call.OperationID == "" {
		t.Fatalf("unstable recipient key: %+v", call)
	}
	if err := first.Process.Kill(); err != nil {
		t.Fatalf("kill first process: %v", err)
	}
	_ = first.Wait()

	recipient.allowReplies()
	restarted := startSyntheticProcess(t, recipient.path(), "")
	if err := waitForExit(t, restarted); err != nil {
		t.Fatalf("restarted service: %v", err)
	}

	keys := recipient.distinctKeys()
	if keys[call.IdempotencyKey] == 0 {
		t.Fatal("restarted service did not reconcile the same idempotency key")
	}
	store, err := journal.Open(context.Background(), requiredEnv(t, "GOVERNANCE_TEST_DATABASE_URL"))
	if err != nil {
		t.Fatalf("open journal: %v", err)
	}
	defer store.Close()
	count, err := store.CountOrders(context.Background(), call.IdempotencyKey)
	if err != nil {
		t.Fatalf("count logical orders: %v", err)
	}
	if count != 1 {
		t.Fatalf("logical orders after process restart = %d, want 1", count)
	}
}
