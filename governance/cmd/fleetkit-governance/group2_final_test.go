package main

import (
	"context"
	"os"
	"path/filepath"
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
