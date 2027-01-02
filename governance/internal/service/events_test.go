package service

import (
	"bufio"
	"context"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"reflect"
	"strings"
	"syscall"
	"testing"

	"example.com/acme-org/fleet-kit/governance/internal/journal"
)

func eventLoop(t *testing.T, initiativeID string) *Loop {
	t.Helper()
	loop, err := NewLoopWithOptions(validOptions(t))
	if err != nil {
		t.Fatal(err)
	}
	initiative := syntheticInitiative()
	initiative.InitiativeID = initiativeID
	if err := loop.Submit(context.Background(), initiative); err != nil {
		loop.Close()
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = loop.Close() })
	return loop
}

func applyPrefix(t *testing.T, loop *Loop, initiativeID, source string) {
	t.Helper()
	for sequence := int64(1); sequence <= 3; sequence++ {
		_, err := loop.ApplyEvent(context.Background(), DecisionEvent{
			EventID: fmt.Sprintf("%s-%s-%d", initiativeID, source, sequence), InitiativeID: initiativeID,
			Source: source, Sequence: sequence, ContentDigest: fmt.Sprintf("content-%d", sequence),
			Answer: fmt.Sprintf("answer-%d", sequence), Kind: "none", ItemID: "A",
		})
		if err != nil {
			t.Fatalf("apply prefix %d: %v", sequence, err)
		}
	}
}

func TestB1ServiceWaitsThenAppliesWithdrawalAndChoiceInOrder(t *testing.T) {
	loop := eventLoop(t, "initiative-service-b1")
	ctx := context.Background()
	applyPrefix(t, loop, "initiative-service-b1", "permission")
	choice := DecisionEvent{EventID: "event-service-b1-5", InitiativeID: "initiative-service-b1", Source: "permission",
		Sequence: 5, ContentDigest: "choice-5", Answer: "answer-5", Kind: "choice", ItemID: "A"}
	waited, err := loop.ApplyEvent(ctx, choice)
	if err != nil || waited.Decision != "waiting" || waited.LastApplied != 3 {
		t.Fatalf("B1 wait = %+v, %v", waited, err)
	}
	if loop.OrderCount() != 0 {
		t.Fatal("waiting B1 event emitted an order")
	}
	withdraw := DecisionEvent{EventID: "event-service-b1-4", InitiativeID: choice.InitiativeID, Source: choice.Source,
		Sequence: 4, ContentDigest: "withdraw-4", Answer: "no_order", Kind: "permission_withdrawal", ItemID: "A"}
	released, err := loop.ApplyEvent(ctx, withdraw)
	if err != nil {
		t.Fatal(err)
	}
	if released.Decision != "applied" || released.LastApplied != 5 || len(released.AppliedEvents) != 2 ||
		released.AppliedEvents[0].EventID != withdraw.EventID || released.AppliedEvents[1].EventID != choice.EventID {
		t.Fatalf("B1 release order = %+v", released)
	}
	_ = loop.Tick(ctx)
	_ = loop.Tick(ctx)
	if loop.OrderCount() != 0 {
		t.Fatal("applied withdrawal did not fence dispatch")
	}
}

func TestB2OldHolderCannotDispatchSendOrAck(t *testing.T) {
	loop := eventLoop(t, "initiative-service-b2")
	ctx := context.Background()
	applyPrefix(t, loop, "initiative-service-b2", "holder")
	waiting := DecisionEvent{EventID: "event-service-b2-5", InitiativeID: "initiative-service-b2", Source: "holder",
		Sequence: 5, ContentDigest: "choice-5", Answer: "answer-5", Kind: "choice", ItemID: "A"}
	if got, err := loop.ApplyEvent(ctx, waiting); err != nil || got.Decision != "waiting" {
		t.Fatalf("B2 waiting choice = %+v, %v", got, err)
	}
	change := DecisionEvent{EventID: "event-service-b2-4", InitiativeID: waiting.InitiativeID, Source: waiting.Source,
		Sequence: 4, ContentDigest: "holder-4", Answer: "no_order", Kind: "holder_change", ItemID: "A"}
	if got, err := loop.ApplyEvent(ctx, change); err != nil || len(got.AppliedEvents) != 2 {
		t.Fatalf("B2 holder release = %+v, %v", got, err)
	}
	_ = loop.Tick(ctx)
	if loop.OrderCount() != 0 {
		t.Fatal("old holder authorized dispatch after generation fence")
	}
	order := journal.Order{ItemID: "A", ItemKey: "old-holder-item", OperationID: "operation-A", SpecSHA256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}
	if err := loop.AuthorizeOrder(ctx, order, "confirmed_absent"); err == nil || !strings.Contains(err.Error(), "fenced") {
		t.Fatalf("old holder send authorization = %v, want generation fence", err)
	}
	if err := loop.RecordAck(ctx, "initiative-service-b2", "A", "old-receipt"); err == nil || !strings.Contains(err.Error(), "fenced") {
		t.Fatalf("old holder ACK = %v, want generation fence", err)
	}
}

func TestServiceEventProcessHelper(t *testing.T) {
	mode := os.Getenv("GOVERNANCE_SERVICE_EVENT_CRASH_MODE")
	if mode == "" {
		return
	}
	loop, err := NewLoopWithOptions(Options{
		KernelPath: os.Getenv("GOVERNANCE_TEST_KERNEL"), DatabaseURL: os.Getenv("GOVERNANCE_TEST_DATABASE_URL"),
		Namespace: mode, ApprovalPlanDigest: "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
		GraphRevision: 1, AuthorityID: "authority-1", KnownAuthorities: []string{"authority-1"}, ApproverID: "approver-1",
		AssessorID: "assessor-1", PermissionExpiry: 2000, NowEpochS: 1000,
	})
	if err != nil {
		panic(err)
	}
	initiative := syntheticInitiative()
	initiative.InitiativeID = "initiative-service-b3"
	if err := loop.Submit(context.Background(), initiative); err != nil {
		panic(err)
	}
	applyPrefix(t, loop, initiative.InitiativeID, "choice")
	_, err = loop.ApplyEvent(context.Background(), DecisionEvent{EventID: "event-service-b3-5", InitiativeID: initiative.InitiativeID,
		Source: "choice", Sequence: 5, ContentDigest: "choice-5", Answer: "answer-5", Kind: "choice", ItemID: "A"})
	if err != nil {
		panic(err)
	}
	fmt.Println("SERVICE_B3_WAITING_COMMITTED")
	select {}
}

func TestB3ServiceKillRestartRetainsAndReleasesWaitingEvent(t *testing.T) {
	opts := validOptions(t)
	cmd := exec.Command(os.Args[0], "-test.run=^TestServiceEventProcessHelper$")
	cmd.Env = append(os.Environ(), "GOVERNANCE_SERVICE_EVENT_CRASH_MODE=B3")
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	out, err := cmd.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	cmd.Stderr = os.Stderr
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	line, err := bufio.NewReader(out).ReadString('\n')
	if err != nil || strings.TrimSpace(line) != "SERVICE_B3_WAITING_COMMITTED" {
		_ = syscall.Kill(-cmd.Process.Pid, syscall.SIGKILL)
		_ = cmd.Wait()
		t.Fatalf("B3 service checkpoint %q: %v", line, err)
	}
	if err := syscall.Kill(-cmd.Process.Pid, syscall.SIGKILL); err != nil {
		t.Fatal(err)
	}
	_ = cmd.Wait()

	restarted, err := NewLoopWithOptions(opts)
	if err != nil {
		t.Fatal(err)
	}
	defer restarted.Close()
	initiative := syntheticInitiative()
	initiative.InitiativeID = "initiative-service-b3"
	if err := restarted.Submit(context.Background(), initiative); err != nil {
		t.Fatal(err)
	}
	cursor, waiting, err := restarted.store.ReadEventStream(context.Background(), initiative.InitiativeID, "choice")
	if err != nil || cursor != 3 || len(waiting) != 1 || waiting[0].EventID != "event-service-b3-5" {
		t.Fatalf("B3 restart cursor=%d waiting=%+v err=%v", cursor, waiting, err)
	}
	got, err := restarted.ApplyEvent(context.Background(), DecisionEvent{EventID: "event-service-b3-4",
		InitiativeID: initiative.InitiativeID, Source: "choice", Sequence: 4, ContentDigest: "predecessor-4",
		Answer: "answer-4", Kind: "choice", ItemID: "A"})
	if err != nil || got.LastApplied != 5 || len(got.AppliedEvents) != 2 {
		t.Fatalf("B3 restart release = %+v, %v", got, err)
	}
	_, waiting, err = restarted.store.ReadEventStream(context.Background(), initiative.InitiativeID, "choice")
	if err != nil || len(waiting) != 0 {
		t.Fatalf("B3 release left waiting=%+v err=%v", waiting, err)
	}
}

func TestB4SameScopedEventReplaysAndOtherScopeDoesNot(t *testing.T) {
	loop := eventLoop(t, "initiative-service-b4")
	event := DecisionEvent{EventID: "event-service-b4-shared", InitiativeID: "initiative-service-b4", Source: "one",
		Sequence: 1, ContentDigest: "content-1", Answer: "answer-1", Kind: "choice", ItemID: "A"}
	first, err := loop.ApplyEvent(context.Background(), event)
	if err != nil {
		t.Fatal(err)
	}
	second, err := loop.ApplyEvent(context.Background(), event)
	if err != nil || !reflect.DeepEqual(first, second) {
		t.Fatalf("exact replay first=%+v second=%+v err=%v", first, second, err)
	}
	other := event
	other.InitiativeID = "initiative-service-b4-other"
	other.Source = "two"
	other.ContentDigest = "other-content"
	if got, err := loop.ApplyEvent(context.Background(), other); err != nil || got.EventID != event.EventID {
		t.Fatalf("same ID in another stream = %+v, %v", got, err)
	}
}

func TestB5MissingPredecessorCreatesOneDutyAndOtherStreamContinues(t *testing.T) {
	loop := eventLoop(t, "initiative-service-b5")
	applyPrefix(t, loop, "initiative-service-b5", "permission")
	waiting := DecisionEvent{EventID: "event-service-b5-5", InitiativeID: "initiative-service-b5", Source: "permission",
		Sequence: 5, ContentDigest: "choice-5", Answer: "answer-5", Kind: "choice", ItemID: "A"}
	if got, err := loop.ApplyEvent(context.Background(), waiting); err != nil || got.Decision != "waiting" {
		t.Fatalf("B5 wait = %+v, %v", got, err)
	}
	other := DecisionEvent{EventID: "event-service-b5-other", InitiativeID: waiting.InitiativeID, Source: "holder",
		Sequence: 1, ContentDigest: "other-1", Answer: "answer-other", Kind: "none", ItemID: "C"}
	if got, err := loop.ApplyEvent(context.Background(), other); err != nil || got.Decision != "applied" {
		t.Fatalf("B5 other stream = %+v, %v", got, err)
	}
	_, duties, err := loop.store.ReadProjection(context.Background(), waiting.InitiativeID)
	if err != nil || len(duties) != 1 {
		t.Fatalf("B5 duties=%+v err=%v", duties, err)
	}
	cursor, held, err := loop.store.ReadEventStream(context.Background(), waiting.InitiativeID, waiting.Source)
	if err != nil || cursor != 3 || len(held) != 1 {
		t.Fatalf("B5 stopped stream cursor=%d waiting=%+v err=%v", cursor, held, err)
	}
}

func TestEventOutputParserRejectsIncompleteUnknownAndTrailingShape(t *testing.T) {
	cases := []string{
		`{"initiative_id":"i","source":"s"}`,
		`{"initiative_id":"i","source":"s","decision":"applied","error_code":"","last_applied":1,"next_sequence":2,"stored_answer":"a","applied_events":[],"waiting_events":[],"unknown":true}`,
		`{} {}`,
	}
	for _, raw := range cases {
		if _, err := parseKernelEventDecision([]byte(raw)); !errors.Is(err, ErrMalformedEventDecision) {
			t.Fatalf("malformed output %s = %v", raw, err)
		}
	}
	valid, err := parseKernelEventDecision([]byte(`{"initiative_id":"i","source":"s","decision":"applied","error_code":"","last_applied":1,"next_sequence":2,"stored_answer":"a","applied_events":[{"sequence":1,"content_digest":"d","stored_answer":"a"}],"waiting_events":[]}`))
	if err != nil || valid == nil {
		t.Fatalf("valid parser shape = %+v, %v", valid, err)
	}
}
