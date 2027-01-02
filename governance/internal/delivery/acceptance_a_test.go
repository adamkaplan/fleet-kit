package delivery

import (
	"context"
	"os"
	"os/exec"
	"strconv"
	"testing"
	"time"

	"example.com/acme-org/fleet-kit/governance/internal/journal"
)

func startAcceptanceProcess(t *testing.T, recipient, namespace, crashPoint string, withdrawn bool) *exec.Cmd {
	t.Helper()
	eventsPath := t.TempDir() + "/events.json"
	if err := os.WriteFile(eventsPath, []byte(`[]`), 0o600); err != nil {
		t.Fatal(err)
	}
	cmd := exec.Command(requiredEnv(t, "GOVERNANCE_TEST_SERVICE_BINARY"), "run-test-scenario", "synthetic-abc")
	cmd.Env = append(os.Environ(),
		"GOVERNANCE_TEST_DATABASE_URL="+requiredEnv(t, "GOVERNANCE_TEST_DATABASE_URL"),
		"GOVERNANCE_TEST_KERNEL="+requiredEnv(t, "GOVERNANCE_TEST_KERNEL"),
		"GOVERNANCE_TEST_NAMESPACE="+namespace,
		"GOVERNANCE_TEST_RECIPIENT_SOCKET="+recipient,
		"GOVERNANCE_TEST_EVENTS_FILE="+eventsPath,
		"GOVERNANCE_TEST_CRASH_POINT="+crashPoint,
	)
	if withdrawn {
		cmd.Env = append(cmd.Env, "GOVERNANCE_TEST_PERMISSION_WITHDRAWN=1")
	}
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	if err := cmd.Start(); err != nil {
		t.Fatalf("start service: %v", err)
	}
	return cmd
}

func waitForOrderState(t *testing.T, store *journal.Store, key, state string) journal.Order {
	t.Helper()
	deadline := time.Now().Add(20 * time.Second)
	for time.Now().Before(deadline) {
		order, err := store.GetOrder(context.Background(), key)
		if err == nil && order.SubmissionState == state {
			return order
		}
		time.Sleep(20 * time.Millisecond)
	}
	t.Fatalf("order %s did not reach state %s", key, state)
	return journal.Order{}
}

func waitForCalls(t *testing.T, recipient *countingRecipient, n int) {
	t.Helper()
	deadline := time.Now().Add(20 * time.Second)
	for time.Now().Before(deadline) {
		if recipient.callCount() >= n {
			return
		}
		time.Sleep(10 * time.Millisecond)
	}
	t.Fatalf("recipient call count = %d, want at least %d", recipient.callCount(), n)
}

func acceptanceStore(t *testing.T) *journal.Store {
	t.Helper()
	store, err := journal.Open(context.Background(), requiredEnv(t, "GOVERNANCE_TEST_DATABASE_URL"))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = store.Close() })
	return store
}

func acceptanceItemKey(namespace string) string {
	return journal.ItemKey(journal.ItemKeyIdentity{Namespace: namespace, InitiativeID: "initiative-synthetic", Goal: "goal-1", Commission: "commission-1", InitiativeRevision: "revision-1", PlanDigest: "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd", GraphRevision: 1, ItemID: "A", ItemRevision: "revision-A", OperationID: "operation-A", Assignment: "assignment-1", Role: "coder", RunningNumber: 1})
}

func assertOneAdmission(t *testing.T, store *journal.Store, recipient *countingRecipient, key string) {
	t.Helper()
	if got := recipient.admittedCount(key); got != 1 {
		t.Fatalf("admissions for %s = %d, want 1", key, got)
	}
	if got := recipient.sends(key); got != 1 {
		t.Fatalf("sends for %s = %d, want 1", key, got)
	}
	if got := recipient.lookups(key); got < 1 {
		t.Fatalf("lookups for %s = %d, want at least 1", key, got)
	}
	count, err := store.CountOrders(context.Background(), key)
	if err != nil || count != 1 {
		t.Fatalf("orders for %s = %d, %v; want 1", key, count, err)
	}
	order, err := store.GetOrder(context.Background(), key)
	if err != nil || order.SubmissionState != "admitted" || order.WorkID == "" {
		t.Fatalf("order for %s = %+v, %v", key, order, err)
	}
}

func TestA1AfterOrderCommitBeforeContactRechecksSameKey(t *testing.T) {
	recipient := newCountingRecipient(t)
	store := acceptanceStore(t)
	namespace := t.Name()
	key := acceptanceItemKey(namespace)
	first := startAcceptanceProcess(t, recipient.path(), namespace, "after_order_saved_before_recipient_contact", false)
	waitForOrderState(t, store, key, "saved")
	if recipient.callCount() != 0 {
		t.Fatalf("recipient was contacted before A1 kill: %d", recipient.callCount())
	}
	_ = first.Process.Kill()
	_ = first.Wait()
	recipient.allowReplies()
	second := startAcceptanceProcess(t, recipient.path(), namespace, "", false)
	if err := waitForExit(t, second); err != nil {
		t.Fatalf("restart: %v", err)
	}
	assertOneAdmission(t, store, recipient, key)
}

func TestA2AfterTransportQueuedBeforeContactUsesExactLookupThenOneSend(t *testing.T) {
	recipient := newCountingRecipient(t)
	store := acceptanceStore(t)
	namespace := t.Name()
	key := acceptanceItemKey(namespace)
	first := startAcceptanceProcess(t, recipient.path(), namespace, "after_transport_queued_before_recipient_send", false)
	waitForOrderState(t, store, key, "transport_queued")
	if recipient.callCount() != 0 {
		t.Fatalf("recipient was contacted before A2 kill: %d", recipient.callCount())
	}
	_ = first.Process.Kill()
	_ = first.Wait()
	recipient.allowReplies()
	second := startAcceptanceProcess(t, recipient.path(), namespace, "", false)
	if err := waitForExit(t, second); err != nil {
		t.Fatalf("restart: %v", err)
	}
	assertOneAdmission(t, store, recipient, key)
}

func TestA3AdmittedBeforeReplyRestartsToSameWorkWithoutSecondSend(t *testing.T) {
	recipient := newCountingRecipient(t)
	store := acceptanceStore(t)
	key := acceptanceItemKey(t.Name())
	recipient.dropAdmissionReplies()
	first := startAcceptanceProcess(t, recipient.path(), t.Name(), "", false)
	waitForCalls(t, recipient, 2) // exact-key lookup, then the one admission send
	if got := recipient.admittedCount(key); got != 1 {
		t.Fatalf("admissions before A3 kill = %d, want 1", got)
	}
	_ = first.Process.Kill()
	_ = first.Wait()
	recipient.resumeAdmissionReplies()
	second := startAcceptanceProcess(t, recipient.path(), t.Name(), "", false)
	if err := waitForExit(t, second); err != nil {
		t.Fatalf("restart: %v", err)
	}
	assertOneAdmission(t, store, recipient, key)
}

func TestA4UnknownLookupCreatesOneVisibleDutyWithoutReplayPoll(t *testing.T) {
	recipient := newCountingRecipient(t)
	recipient.keepLookupUnknown()
	store := acceptanceStore(t)
	deadline := time.Now().Add(100 * time.Millisecond)
	t.Setenv("GOVERNANCE_TEST_LOOKUP_DEADLINE_UNIX", strconv.FormatInt(deadline.Unix(), 10))
	key := acceptanceItemKey(t.Name())
	first := startAcceptanceProcess(t, recipient.path(), t.Name(), "", false)
	if err := waitForExit(t, first); err == nil {
		t.Fatal("unknown lookup process unexpectedly succeeded")
	}
	calls := recipient.callCount()
	second := startAcceptanceProcess(t, recipient.path(), t.Name(), "", false)
	if err := waitForExit(t, second); err == nil {
		t.Fatal("replayed unknown lookup unexpectedly succeeded")
	}
	if got := recipient.callCount(); got <= calls {
		t.Fatalf("due recovery made no same-key lookup: calls=%d prior=%d", got, calls)
	}
	_, duties, err := store.ReadProjection(context.Background(), t.Name()+"::recovery::"+key)
	if err != nil || len(duties) != 1 {
		t.Fatalf("visible duties = %+v, %v; want one recovery duty", duties, err)
	}
	if recipient.sends(key) != 0 || recipient.admittedCount(key) != 0 {
		t.Fatal("unknown lookup caused a send or admission")
	}
	recipient.unknown.Store(false)
	controlNamespace := t.Name() + "-valid-control"
	control := startAcceptanceProcess(t, recipient.path(), controlNamespace, "", false)
	if err := waitForExit(t, control); err != nil {
		t.Fatalf("valid control: %v", err)
	}
	assertOneAdmission(t, store, recipient, acceptanceItemKey(controlNamespace))
}

func TestA5PermissionWithdrawnDuringDowntimeCreatesDutyWithoutSend(t *testing.T) {
	recipient := newCountingRecipient(t)
	store := acceptanceStore(t)
	key := acceptanceItemKey(t.Name())
	first := startAcceptanceProcess(t, recipient.path(), t.Name(), "after_order_saved_before_recipient_contact", false)
	waitForOrderState(t, store, key, "saved")
	_ = first.Process.Kill()
	_ = first.Wait()
	recipient.allowReplies()
	second := startAcceptanceProcess(t, recipient.path(), t.Name(), "", true)
	if err := waitForExit(t, second); err == nil {
		t.Fatal("withdrawn-permission process unexpectedly succeeded")
	}
	if recipient.sends(key) != 0 || recipient.admittedCount(key) != 0 {
		t.Fatal("withdrawn permission sent or admitted work")
	}
	_, duties, err := store.ReadProjection(context.Background(), t.Name()+"::recovery::"+key)
	if err != nil || len(duties) != 1 {
		t.Fatalf("visible duties = %d, %v; want 1", len(duties), err)
	}
	controlNamespace := t.Name() + "-valid-control"
	control := startAcceptanceProcess(t, recipient.path(), controlNamespace, "", false)
	if err := waitForExit(t, control); err != nil {
		t.Fatalf("valid control: %v", err)
	}
	assertOneAdmission(t, store, recipient, acceptanceItemKey(controlNamespace))
}
