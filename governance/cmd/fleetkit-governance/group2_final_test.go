package main

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"example.com/acme-org/fleet-kit/governance/internal/journal"
	"example.com/acme-org/fleet-kit/governance/internal/service"
)

func TestFileRunningResultIsNormalPoll(t *testing.T) {
	path := filepath.Join(t.TempDir(), "results.json")
	if err := os.WriteFile(path, []byte(`[]`), 0o600); err != nil {
		t.Fatal(err)
	}
	order := journal.Order{OperationID: "operation-A", ItemID: "A", WorkID: "work-A"}
	record, err := (fileResults{path: path}).Result(context.Background(), order)
	if err != nil {
		t.Fatal(err)
	}
	if record.State != service.ResultStateRunning || record.ItemID != "A" {
		t.Fatalf("record=%+v", record)
	}
	if err := os.WriteFile(path, []byte(`not-json`), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := (fileResults{path: path}).Result(context.Background(), order); err == nil {
		t.Fatal("corrupt source treated as running")
	}
}

func TestFileResultExactTerminalIdentity(t *testing.T) {
	order := journal.Order{OperationID: "operation-A", ItemID: "A", WorkID: "work-current"}
	terminal := service.ResultRecord{State: service.ResultStateResult, Result: journal.Result{ReceiptID: "current", OperationID: order.OperationID, ItemID: "A", WorkID: order.WorkID, ResultID: "result-current"}}
	wrong := service.ResultRecord{State: service.ResultStateResult, Result: journal.Result{ReceiptID: "old", OperationID: order.OperationID, ItemID: "A", WorkID: "work-old", ResultID: "result-old"}}
	running := service.ResultRecord{State: service.ResultStateRunning, Result: journal.Result{OperationID: order.OperationID, ItemID: "A", WorkID: order.WorkID}, ItemID: "A"}
	oldOperation := service.ResultRecord{State: service.ResultStateResult, Result: journal.Result{ReceiptID: "historical", OperationID: "operation-old", ItemID: "A", WorkID: "work-old", ResultID: "historical-result"}}
	write := func(records []service.ResultRecord) fileResults {
		path := filepath.Join(t.TempDir(), "results.json")
		raw, err := json.Marshal(records)
		if err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, raw, 0o600); err != nil {
			t.Fatal(err)
		}
		return fileResults{path: path}
	}
	if got, err := write([]service.ResultRecord{oldOperation}).Result(context.Background(), order); err != nil || got.State != service.ResultStateRunning {
		t.Fatalf("old operation became mismatch: got=%+v err=%v", got, err)
	}
	if got, err := write([]service.ResultRecord{oldOperation, running}).Result(context.Background(), order); err != nil || got.State != service.ResultStateRunning {
		t.Fatalf("exact running was not normal: got=%+v err=%v", got, err)
	}
	got, err := write([]service.ResultRecord{oldOperation, running, wrong, terminal}).Result(context.Background(), order)
	if err != nil || got.Result.ReceiptID != "current" {
		t.Fatalf("terminal-first got=%+v err=%v", got, err)
	}
	if _, err := write([]service.ResultRecord{wrong}).Result(context.Background(), order); err == nil || !strings.Contains(err.Error(), "result_source_mismatch") {
		t.Fatalf("wrong work err=%v", err)
	}
}

func TestProductionRequiresReadableEventSource(t *testing.T) {
	t.Setenv("GOVERNANCE_STATE_FILE", "missing")
	t.Setenv("GOVERNANCE_RESULTS_FILE", "missing")
	t.Setenv("GOVERNANCE_EVENTS_FILE", "")
	t.Setenv("GOVERNANCE_KERNEL", "missing")
	t.Setenv("GOVERNANCE_DATABASE_URL", "missing")
	t.Setenv("GOVERNANCE_RECIPIENT_SOCKET", "missing")
	if err := run(); err == nil || !contains(err.Error(), "GOVERNANCE_EVENTS_FILE") {
		t.Fatalf("err=%v", err)
	}
}
func contains(s, sub string) bool {
	for i := 0; i+len(sub) <= len(s); i++ {
		if s[i:i+len(sub)] == sub {
			return true
		}
	}
	return false
}
