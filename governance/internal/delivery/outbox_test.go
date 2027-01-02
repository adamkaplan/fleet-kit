package delivery

import (
	"bufio"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"net"
	"net/url"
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
	Kind           string `json:"kind"`
	OperationID    string `json:"operation_id"`
	IdempotencyKey string `json:"idempotency_key"`
	ItemID         string `json:"item_id"`
}

type recipientReply struct {
	Known       bool   `json:"known"`
	Received    bool   `json:"received,omitempty"`
	WorkID      string `json:"work_id,omitempty"`
	LookupState string `json:"lookup_state,omitempty"`
}

type countingRecipient struct {
	t                *testing.T
	ln               net.Listener
	ack              atomic.Bool
	unknown          atomic.Bool
	emptyLookup      atomic.Bool
	missingKnownWork atomic.Bool
	missingReceived  atomic.Bool
	dropSendAck      atomic.Bool
	first            chan recipientCall
	mu               sync.Mutex
	calls            []recipientCall
	known            map[string]string
	admissions       map[string]int
	lookupCount      map[string]int
	doneCh           chan struct{}
}

func newCountingRecipient(t *testing.T) *countingRecipient {
	t.Helper()
	path := filepath.Join(t.TempDir(), "recipient.sock")
	ln, err := net.Listen("unix", path)
	if err != nil {
		t.Fatalf("listen recipient: %v", err)
	}
	r := &countingRecipient{
		t: t, ln: ln, first: make(chan recipientCall, 1),
		known: make(map[string]string), admissions: make(map[string]int), lookupCount: make(map[string]int),
		doneCh: make(chan struct{}),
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
	if call.Kind == "" {
		r.t.Error("recipient call omitted send/lookup kind")
		return
	}
	var reply recipientReply
	r.mu.Lock()
	r.calls = append(r.calls, call)
	switch call.Kind {
	case "send":
		if _, exists := r.known[call.IdempotencyKey]; !exists {
			workID := "work-" + call.ItemID
			r.known[call.IdempotencyKey] = workID
			r.admissions[call.IdempotencyKey]++
		}
		reply.Known = true
		reply.WorkID = r.known[call.IdempotencyKey]
	case "lookup":
		r.lookupCount[call.IdempotencyKey]++
		reply.WorkID, reply.Known = r.known[call.IdempotencyKey]
		if r.emptyLookup.Load() {
			break
		}
		if !reply.Known {
			reply.LookupState = "confirmed_absent"
			if r.unknown.Load() {
				reply.LookupState = "unknown"
			}
		}
	default:
		r.t.Errorf("unknown recipient call kind %q", call.Kind)
	}
	if call.Kind == "lookup" && r.missingKnownWork.Load() {
		reply.Known = true
		reply.WorkID = ""
	}
	if r.missingReceived.Load() {
		reply.Known = false
		reply.Received = true
		reply.LookupState = "admitted"
		reply.WorkID = ""
	}
	r.mu.Unlock()
	select {
	case r.first <- call:
	default:
	}
	if r.ack.Load() && !(r.dropSendAck.Load() && call.Kind == "send") {
		if err := json.NewEncoder(conn).Encode(reply); err != nil {
			r.t.Errorf("write recipient reply: %v", err)
		}
	}
}

func (r *countingRecipient) allowReplies()           { r.ack.Store(true) }
func (r *countingRecipient) keepLookupUnknown()      { r.unknown.Store(true); r.ack.Store(true) }
func (r *countingRecipient) dropAdmissionReplies()   { r.ack.Store(true); r.dropSendAck.Store(true) }
func (r *countingRecipient) resumeAdmissionReplies() { r.dropSendAck.Store(false) }
func (r *countingRecipient) callCount() int {
	r.mu.Lock()
	defer r.mu.Unlock()
	return len(r.calls)
}

func (r *countingRecipient) distinctKeys() map[string]int {
	r.mu.Lock()
	defer r.mu.Unlock()
	got := make(map[string]int)
	for _, call := range r.calls {
		got[call.IdempotencyKey]++
	}
	return got
}

func (r *countingRecipient) admittedCount(key string) int {
	r.mu.Lock()
	defer r.mu.Unlock()
	return r.admissions[key]
}

func (r *countingRecipient) lookups(key string) int {
	r.mu.Lock()
	defer r.mu.Unlock()
	return r.lookupCount[key]
}

func (r *countingRecipient) sends(key string) int {
	r.mu.Lock()
	defer r.mu.Unlock()
	count := 0
	for _, call := range r.calls {
		if call.Kind == "send" && call.IdempotencyKey == key {
			count++
		}
	}
	return count
}

func requiredEnv(t *testing.T, name string) string {
	t.Helper()
	value := os.Getenv(name)
	if value == "" {
		t.Fatalf("%s is required for real-process crash tests", name)
	}
	if name != "GOVERNANCE_TEST_DATABASE_URL" {
		return value
	}
	u, err := url.Parse(value)
	if err != nil {
		t.Fatalf("parse database URL: %v", err)
	}
	if u.Query().Get("options") != "" {
		return value
	}
	h := sha256.Sum256([]byte(t.Name()))
	schema := "govtest_" + hex.EncodeToString(h[:8])
	cmd := exec.Command("psql", value, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-c", `CREATE SCHEMA IF NOT EXISTS "`+schema+`"`)
	if out, err := cmd.CombinedOutput(); err != nil {
		t.Fatalf("create isolated schema %s: %v: %s", schema, err, out)
	}
	query := u.Query()
	query.Set("options", "-csearch_path="+schema)
	u.RawQuery = query.Encode()
	isolated := u.String()
	t.Setenv(name, isolated)
	return isolated
}

func startSyntheticProcess(t *testing.T, recipientPath, crashPoint string) *exec.Cmd {
	t.Helper()
	binary := requiredEnv(t, "GOVERNANCE_TEST_SERVICE_BINARY")
	eventsPath := filepath.Join(t.TempDir(), "events.json")
	if err := os.WriteFile(eventsPath, []byte(`[]`), 0o600); err != nil {
		t.Fatal(err)
	}
	cmd := exec.Command(binary, "run-test-scenario", "synthetic-abc")
	cmd.Env = append(os.Environ(),
		"GOVERNANCE_TEST_DATABASE_URL="+requiredEnv(t, "GOVERNANCE_TEST_DATABASE_URL"),
		"GOVERNANCE_TEST_KERNEL="+requiredEnv(t, "GOVERNANCE_TEST_KERNEL"),
		"GOVERNANCE_TEST_NAMESPACE="+t.Name(),
		"GOVERNANCE_TEST_RECIPIENT_SOCKET="+recipientPath,
		"GOVERNANCE_TEST_EVENTS_FILE="+eventsPath,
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
	if got := recipient.admittedCount(call.IdempotencyKey); got != 1 {
		t.Fatalf("recipient admissions for %s = %d, want 1", call.IdempotencyKey, got)
	}
	if got := recipient.sends(call.IdempotencyKey); got != 1 {
		t.Fatalf("send calls for %s = %d, want 1", call.IdempotencyKey, got)
	}
	if got := recipient.lookups(call.IdempotencyKey); got == 0 {
		t.Fatalf("recipient lookup count for %s = 0, want reconciliation lookup", call.IdempotencyKey)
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
