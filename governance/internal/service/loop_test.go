package service

import (
	"context"
	"testing"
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
	loop.AcceptLandedEvidence("A", LandingEvidence{Verified: true, Destination: "refs/heads/main", Revision: "1111111111111111111111111111111111111111"})
	if got := loop.Tick(context.Background()).ReadyItemIDs; len(got) == 0 || got[0] != "B" {
		t.Fatalf("verified A landing did not make B first ready: %v", got)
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

func TestRestartPersistsExactlyOneResultPerItem(t *testing.T) {
	opts := validOptions()
	loop1, err := NewLoopWithOptions(opts)
	if err != nil {
		t.Fatalf("new loop: %v", err)
	}
	ini := syntheticInitiative()
	if err := loop1.Submit(context.Background(), ini); err != nil {
		t.Fatalf("submit: %v", err)
	}
	loop1.Complete("A", ValidResult("A"))
	loop1.AcceptLandedEvidence("A", LandingEvidence{Verified: true, Destination: "refs/heads/main", Revision: "1111111111111111111111111111111111111111"})
	loop1.Complete("C", ValidResult("C"))
	loop1.Complete("B", ValidResult("B"))
	loop1.SimulateCrashAfterResultBeforeReply()

	loop2, err := NewLoopWithOptions(opts)
	if err != nil {
		t.Fatalf("restart loop: %v", err)
	}
	_ = loop2.Recover(context.Background())
	got := loop2.ResultIDsByItem()
	for _, id := range []string{"A", "B", "C"} {
		if len(got[id]) != 1 {
			t.Fatalf("results for %s = %v, want exactly one", id, got[id])
		}
	}
	if loop2.OrderCountFor("C") != 1 || loop2.OrderCountFor("A") != 1 || loop2.OrderCountFor("B") != 1 {
		t.Fatal("restart admitted a duplicate logical order")
	}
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
