package service

import (
	"bufio"
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"net"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"strconv"
	"testing"
	"time"

	"example.com/acme-org/fleet-kit/governance/internal/journal"
)

func syntheticInitiative() Initiative {
	return Initiative{
		Goal:          "goal-1",
		Commission:    "commission-1",
		Revision:      "revision-1",
		GraphRevision: 1,
		PlanDigest:    "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
		Items: []Item{
			{ID: "A", OperationID: "operation-A", SpecSHA256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
			{ID: "B", OperationID: "operation-B", SpecSHA256: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", RequiresLanding: "A"},
			{ID: "C", OperationID: "operation-C", SpecSHA256: "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"},
		},
	}
}

func TestOnlyVerifiedLandedAUnlocksBWhileCCanRun(t *testing.T) {
	opts := validOptions(t)
	loop, err := NewLoopWithOptions(opts)
	if err != nil {
		t.Fatalf("construct real loop: %v", err)
	}
	defer loop.Close()
	ini := syntheticInitiative()
	if err := loop.Submit(context.Background(), ini); err != nil {
		t.Fatalf("submit: %v", err)
	}

	first := loop.Tick(context.Background())
	if got := first.ReadyItemIDs; !equalStrings(got, []string{"A", "C"}) {
		t.Fatalf("initial ready = %v, want A,C", got)
	}
	if got := loop.OrderCount(); got != 0 {
		t.Fatalf("initial orders = %d, want 0 before approval", got)
	}

	loop.AcceptWorkerAnswer("A", Answer{Terminal: "done", Verified: false})
	if got := loop.Tick(context.Background()).ReadyItemIDs; !equalStrings(got, []string{"A", "C"}) {
		t.Fatalf("unverified done unlocked B: %v", got)
	}
	loop.AcceptWorkerAnswer("A", Answer{Terminal: "transport_queued", Verified: true})
	if got := loop.Tick(context.Background()).ReadyItemIDs; !equalStrings(got, []string{"A", "C"}) {
		t.Fatalf("queued answer unlocked B: %v", got)
	}
	loop.AcceptLandedEvidence("A", LandingEvidence{
		Verified:     true,
		Destination:  "refs/heads/main",
		Revision:     "1111111111111111111111111111111111111111",
		OperationID:  "operation-A",
		SpecSHA256:   "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
		Goal:         "goal-1",
		Commission:   "commission-1",
		ItemRevision: "revision-1",
	})
	if got := loop.Tick(context.Background()).ReadyItemIDs; len(got) != 1 || got[0] != "C" {
		t.Fatalf("landing without a resolved B ancestry fact unlocked B: %v", got)
	}
	loop.ResolveBase("B", ResolvedBase{
		Tip:           "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
		Repository:    "acme-org/widget-service",
		BaseRef:       "refs/heads/main",
		AncestryProof: "1111111111111111111111111111111111111111",
		OperationID:   "operation-B",
		SpecSHA256:    "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
	})
	if got := loop.Tick(context.Background()).ReadyItemIDs; len(got) == 0 || got[0] != "B" {
		t.Fatalf("verified A landing did not make B first ready after base resolution: %v", got)
	}
}

func TestFailClosedInputsEmitZeroOrdersAndValidCaseEmitsOne(t *testing.T) {
	cases := []struct {
		name             string
		mutate           func(*Options)
		wantOrders       int
		wantKernelAbsent bool
	}{
		{"valid-control", func(*Options) {}, 1, false},
		{"changed-plan", func(o *Options) { o.ApprovalPlanDigest = "changed" }, 0, false},
		{"self-check", func(o *Options) { o.AssessorID = o.ApproverID }, 0, false},
		{"withdrawn-permission", func(o *Options) { o.PermissionWithdrawn = true }, 0, false},
		{"expired-permission", func(o *Options) { o.PermissionExpiry = 1; o.NowEpochS = 2 }, 0, false},
		{"unknown-authority", func(o *Options) { o.AuthorityID = "unknown"; o.KnownAuthorities = nil }, 0, false},
		{"missing-kernel", func(o *Options) { o.KernelPath = "" }, 0, true},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			opts := validOptions(t)
			tc.mutate(&opts)
			loop, err := NewLoopWithOptions(opts)
			if tc.wantKernelAbsent {
				if !errors.Is(err, ErrKernelUnavailable) {
					t.Fatalf("missing-kernel error = %v, want ErrKernelUnavailable", err)
				}
				return
			}
			if err != nil {
				t.Fatalf("construct loop: %v", err)
			}
			defer loop.Close()
			if err := loop.Submit(context.Background(), syntheticInitiative()); err != nil {
				t.Fatalf("submit: %v", err)
			}
			_ = loop.Tick(context.Background())
			if got := loop.OrderCount(); got != 0 {
				t.Fatalf("orders before mandate admission = %d, want 0", got)
			}
			_ = loop.Tick(context.Background())
			if got := loop.OrderCount(); got != tc.wantOrders {
				t.Fatalf("orders = %d, want %d", got, tc.wantOrders)
			}
		})
	}
}

func TestRepeatedEventReturnsStoredDecisionBeforeKernel(t *testing.T) {
	opts := validOptions(t)
	proxy, calls := countingKernelProxy(t, opts.KernelPath)
	opts.KernelPath = proxy
	loop, err := NewLoopWithOptions(opts)
	if err != nil {
		t.Fatalf("construct real loop: %v", err)
	}
	defer loop.Close()
	if err := loop.Submit(context.Background(), syntheticInitiative()); err != nil {
		t.Fatalf("submit initiative: %v", err)
	}

	event := DecisionEvent{
		EventID:       "event-idempotent-claim-A",
		InitiativeID:  "initiative-idempotent",
		Source:        "claim",
		Sequence:      1,
		ContentDigest: "content-claim-A",
		Answer:        "send",
		Kind:          "claim",
		ItemID:        "A",
	}
	first, err := loop.ApplyEvent(context.Background(), event)
	if err != nil {
		t.Fatalf("first event: %v", err)
	}
	before := kernelRequestCount(t, calls)
	second, err := loop.ApplyEvent(context.Background(), event)
	if err != nil {
		t.Fatalf("replayed event: %v", err)
	}
	if after := kernelRequestCount(t, calls); after != before {
		t.Fatalf("kernel calls increased on repeated event: before=%d after=%d", before, after)
	}
	if !reflect.DeepEqual(second, first) {
		t.Fatalf("replayed decision changed: first=%+v second=%+v", first, second)
	}
	changed := event
	changed.ContentDigest = "changed-content-claim-A"
	if _, err := loop.ApplyEvent(context.Background(), changed); !errors.Is(err, ErrEventConflict) {
		t.Fatalf("changed durable event error = %v, want ErrEventConflict", err)
	}
	if after := kernelRequestCount(t, calls); after != before {
		t.Fatalf("kernel calls increased on changed replay: before=%d after=%d", before, after)
	}
}

func countingKernelProxy(t *testing.T, realKernel string) (string, string) {
	t.Helper()
	dir := t.TempDir()
	counter := filepath.Join(dir, "calls")
	proxy := filepath.Join(dir, "kernel-proxy")
	script := "#!/bin/sh\nset -eu\n" +
		"real=" + strconv.Quote(realKernel) + "\n" +
		"counter=" + strconv.Quote(counter) + "\n" +
		"fifo=" + strconv.Quote(filepath.Join(dir, "requests")) + "\n" +
		"mkfifo \"$fifo\"\n" +
		"\"$real\" <\"$fifo\" &\n" +
		"child=$!\n" +
		"exec 3>\"$fifo\"\n" +
		"trap 'exec 3>&-; wait \"$child\"' EXIT INT TERM\n" +
		"while IFS= read -r line; do\n" +
		"  printf 'x\\n' >>\"$counter\"\n" +
		"  printf '%s\\n' \"$line\" >&3\n" +
		"done\n"
	if err := os.WriteFile(proxy, []byte(script), 0o700); err != nil {
		t.Fatalf("write kernel proxy: %v", err)
	}
	return proxy, counter
}

func kernelRequestCount(t *testing.T, path string) int {
	t.Helper()
	raw, err := os.ReadFile(path)
	if os.IsNotExist(err) {
		return 0
	}
	if err != nil {
		t.Fatalf("read kernel request count: %v", err)
	}
	return bytes.Count(raw, []byte("\n"))
}

func TestRealProcessRestartPersistsExactlyOneResultPerItem(t *testing.T) {
	binary := processEnv(t, "GOVERNANCE_TEST_SERVICE_BINARY")
	dsn := processEnv(t, "GOVERNANCE_TEST_DATABASE_URL")
	kernel := processEnv(t, "GOVERNANCE_TEST_KERNEL")
	recipient := startAckingRecipient(t)
	marker := filepath.Join(t.TempDir(), "after-result-saved")
	eventsPath := filepath.Join(t.TempDir(), "events.json")
	if err := os.WriteFile(eventsPath, []byte(`[]`), 0o600); err != nil {
		t.Fatal(err)
	}

	first := exec.Command(binary, "run-test-scenario", "synthetic-abc")
	first.Env = append(os.Environ(),
		"GOVERNANCE_TEST_DATABASE_URL="+dsn,
		"GOVERNANCE_TEST_KERNEL="+kernel,
		"GOVERNANCE_TEST_NAMESPACE="+t.Name(),
		"GOVERNANCE_TEST_RECIPIENT_SOCKET="+recipient,
		"GOVERNANCE_TEST_EVENTS_FILE="+eventsPath,
		"GOVERNANCE_TEST_CRASH_POINT=after_result_saved_before_ack",
		"GOVERNANCE_TEST_CRASH_MARKER="+marker,
	)
	first.Stdout = os.Stdout
	first.Stderr = os.Stderr
	if err := first.Start(); err != nil {
		t.Fatalf("start first process: %v", err)
	}
	waitForMarker(t, marker)
	if err := first.Process.Kill(); err != nil {
		t.Fatalf("kill first process: %v", err)
	}
	_ = first.Wait()

	runCtx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	second := exec.CommandContext(runCtx, binary, "run-test-scenario", "synthetic-abc")
	second.Env = append(os.Environ(),
		"GOVERNANCE_TEST_DATABASE_URL="+dsn,
		"GOVERNANCE_TEST_KERNEL="+kernel,
		"GOVERNANCE_TEST_NAMESPACE="+t.Name(),
		"GOVERNANCE_TEST_RECIPIENT_SOCKET="+recipient,
		"GOVERNANCE_TEST_EVENTS_FILE="+eventsPath,
	)
	second.Stdout = os.Stdout
	second.Stderr = os.Stderr
	if err := second.Run(); err != nil {
		t.Fatalf("restarted process: %v", err)
	}

	store, err := journal.Open(context.Background(), dsn)
	if err != nil {
		t.Fatalf("open journal: %v", err)
	}
	defer store.Close()
	got, err := store.ResultIDsByItem(context.Background(), "initiative-synthetic")
	if err != nil {
		t.Fatalf("read result ids: %v", err)
	}
	for _, id := range []string{"A", "B", "C"} {
		if len(got[id]) != 1 {
			t.Fatalf("results for %s = %v, want exactly one", id, got[id])
		}
		count, err := store.CountOrders(context.Background(), "idempotency-"+id)
		if err != nil {
			t.Fatalf("count %s orders: %v", id, err)
		}
		if count != 1 {
			t.Fatalf("logical orders for %s = %d, want 1", id, count)
		}
		saves, err := store.ResultSaveCount(context.Background(), "initiative-synthetic", id)
		if err != nil {
			t.Fatalf("count %s result saves: %v", id, err)
		}
		if saves != 1 {
			t.Fatalf("result saves for %s = %d, want 1", id, saves)
		}
		ackedAfterSave, err := store.AckCommittedAfterResult(context.Background(), "initiative-synthetic", id, t.Name()+"::receipt-"+id)
		if err != nil {
			t.Fatalf("read %s ACK ordering: %v", id, err)
		}
		if !ackedAfterSave {
			t.Fatalf("ACK for %s was not committed after its saved result", id)
		}
	}
}

func processEnv(t *testing.T, name string) string {
	t.Helper()
	got := os.Getenv(name)
	if got == "" {
		t.Fatalf("%s is required for real-process restart tests", name)
	}
	if name != "GOVERNANCE_TEST_DATABASE_URL" {
		return got
	}
	u, err := url.Parse(got)
	if err != nil {
		t.Fatalf("parse database URL: %v", err)
	}
	if u.Query().Get("options") != "" {
		return got
	}
	h := sha256.Sum256([]byte(t.Name()))
	schema := "govtest_" + hex.EncodeToString(h[:8])
	cmd := exec.Command("psql", got, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-c", `CREATE SCHEMA IF NOT EXISTS "`+schema+`"`)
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

func waitForMarker(t *testing.T, path string) {
	t.Helper()
	deadline := time.Now().Add(30 * time.Second)
	for time.Now().Before(deadline) {
		if _, err := os.Stat(path); err == nil {
			return
		}
		time.Sleep(20 * time.Millisecond)
	}
	t.Fatalf("process did not reach crash marker %s", path)
}

func startAckingRecipient(t *testing.T) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), "recipient.sock")
	ln, err := net.Listen("unix", path)
	if err != nil {
		t.Fatalf("listen recipient: %v", err)
	}
	go func() {
		for {
			conn, err := ln.Accept()
			if err != nil {
				return
			}
			go func() {
				defer conn.Close()
				var call struct {
					Kind   string `json:"kind"`
					ItemID string `json:"item_id"`
				}
				if err := json.NewDecoder(bufio.NewReader(conn)).Decode(&call); err != nil {
					return
				}
				if call.Kind == "lookup" {
					_, _ = conn.Write([]byte(`{"known":false,"lookup_state":"confirmed_absent"}` + "\n"))
					return
				}
				_ = json.NewEncoder(conn).Encode(map[string]any{"known": true, "received": true, "work_id": "work-" + call.ItemID})
			}()
		}
	}()
	t.Cleanup(func() { _ = ln.Close() })
	return path
}

func validOptions(t *testing.T) Options {
	t.Helper()
	return Options{
		KernelPath:               processEnv(t, "GOVERNANCE_TEST_KERNEL"),
		DatabaseURL:              processEnv(t, "GOVERNANCE_TEST_DATABASE_URL"),
		Namespace:                t.Name(),
		ApprovalPlanDigest:       "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
		MandateID:                "mandate-1",
		GrantVersion:             1,
		GraphRevision:            1,
		AuthorityID:              "authority-1",
		KnownAuthorities:         []string{"authority-1"},
		ApproverID:               "approver-1",
		AssessorID:               "assessor-1",
		PermissionExpiry:         2000,
		NowEpochS:                1000,
		HolderID:                 "holder-test",
		HolderGeneration:         8,
		ActiveHolderID:           "holder-test",
		ActiveHolderGeneration:   8,
		HolderAttested:           true,
		HolderLeaseExpiresEpochS: 2000,
		InitialBases: map[string]ResolvedBase{
			"A": {Tip: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", Repository: "acme-org/widget-service", BaseRef: "refs/heads/main", OperationID: "operation-A", SpecSHA256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
			"C": {Tip: "cccccccccccccccccccccccccccccccccccccccc", Repository: "acme-org/widget-service", BaseRef: "refs/heads/main", OperationID: "operation-C", SpecSHA256: "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"},
		},
	}
}

func equalStrings(a, b []string) bool {
	if len(a) != len(b) {
		return false
	}
	for i := range a {
		if a[i] != b[i] {
			return false
		}
	}
	return true
}
