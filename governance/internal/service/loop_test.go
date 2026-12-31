package service

import (
	"bufio"
	"context"
	"encoding/json"
	"net"
	"os"
	"os/exec"
	"path/filepath"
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
			{ID: "A", SpecSHA256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
			{ID: "B", SpecSHA256: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", RequiresLanding: "A"},
			{ID: "C", SpecSHA256: "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"},
		},
	}
}

func TestOnlyVerifiedLandedAUnlocksBWhileCCanRun(t *testing.T) {
	loop := NewLoop()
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

func TestFailClosedInputsEmitZeroOrders(t *testing.T) {
	cases := []struct {
		name   string
		mutate func(*Options)
	}{
		{"changed-plan", func(o *Options) { o.ApprovalPlanDigest = "changed" }},
		{"self-check", func(o *Options) { o.AssessorID = o.ApproverID }},
		{"withdrawn-permission", func(o *Options) { o.PermissionWithdrawn = true }},
		{"expired-permission", func(o *Options) { o.PermissionExpiry = 1; o.NowEpochS = 2 }},
		{"unknown-authority", func(o *Options) { o.AuthorityID = "unknown"; o.KnownAuthorities = nil }},
		{"missing-kernel", func(o *Options) { o.KernelPath = "" }},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			opts := validOptions()
			tc.mutate(&opts)
			loop, err := NewLoopWithOptions(opts)
			if err != nil {
				if tc.name == "missing-kernel" {
					return
				}
				t.Fatalf("construct loop: %v", err)
			}
			if err := loop.Submit(context.Background(), syntheticInitiative()); err != nil {
				t.Fatalf("submit: %v", err)
			}
			_ = loop.Tick(context.Background())
			if got := loop.OrderCount(); got != 0 {
				t.Fatalf("orders = %d, want 0", got)
			}
		})
	}
}

func TestRealProcessRestartPersistsExactlyOneResultPerItem(t *testing.T) {
	binary := processEnv(t, "GOVERNANCE_TEST_SERVICE_BINARY")
	dsn := processEnv(t, "GOVERNANCE_TEST_DATABASE_URL")
	kernel := processEnv(t, "GOVERNANCE_TEST_KERNEL")
	recipient := startAckingRecipient(t)
	marker := filepath.Join(t.TempDir(), "after-result-saved")

	first := exec.Command(binary, "run-test-scenario", "synthetic-abc")
	first.Env = append(os.Environ(),
		"GOVERNANCE_TEST_DATABASE_URL="+dsn,
		"GOVERNANCE_TEST_KERNEL="+kernel,
		"GOVERNANCE_TEST_RECIPIENT_SOCKET="+recipient,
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
		"GOVERNANCE_TEST_RECIPIENT_SOCKET="+recipient,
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
	}
}

func processEnv(t *testing.T, name string) string {
	t.Helper()
	got := os.Getenv(name)
	if got == "" {
		t.Fatalf("%s is required for real-process restart tests", name)
	}
	return got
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
				var value any
				if err := json.NewDecoder(bufio.NewReader(conn)).Decode(&value); err != nil {
					return
				}
				_, _ = conn.Write([]byte(`{"received":true}` + "\n"))
			}()
		}
	}()
	t.Cleanup(func() { _ = ln.Close() })
	return path
}

func validOptions() Options {
	return Options{
		KernelPath:         "kernel-binary",
		ApprovalPlanDigest: "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
		GraphRevision:      1,
		AuthorityID:        "authority-1",
		KnownAuthorities:   []string{"authority-1"},
		ApproverID:         "approver-1",
		AssessorID:         "assessor-1",
		PermissionExpiry:   2000,
		NowEpochS:          1000,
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
