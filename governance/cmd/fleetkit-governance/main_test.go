package main

import (
	"context"
	"os"
	"os/exec"
	"strings"
	"testing"
	"time"
)

func TestProductionBinaryHasNoScenarioOrCrashHooks(t *testing.T) {
	entries, err := os.ReadDir(".")
	if err != nil {
		t.Fatalf("read production command directory: %v", err)
	}
	for _, entry := range entries {
		if entry.IsDir() || !strings.HasSuffix(entry.Name(), ".go") || strings.HasSuffix(entry.Name(), "_test.go") {
			continue
		}
		raw, err := os.ReadFile(entry.Name())
		if err != nil {
			t.Fatalf("read %s: %v", entry.Name(), err)
		}
		for _, forbidden := range []string{"run-test-scenario", "GOVERNANCE_TEST_CRASH_POINT", "GOVERNANCE_TEST_CRASH_MARKER"} {
			if strings.Contains(string(raw), forbidden) {
				t.Fatalf("production source %s contains test hook %q", entry.Name(), forbidden)
			}
		}
	}

	binary := os.Getenv("GOVERNANCE_PRODUCTION_BINARY")
	if binary == "" {
		t.Fatal("GOVERNANCE_PRODUCTION_BINARY is required")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, binary, "run-test-scenario", "synthetic-abc")
	out, err := cmd.CombinedOutput()
	if err == nil {
		t.Fatalf("production binary accepted a test-only command: %s", out)
	}
	text := strings.ToLower(string(out))
	if !strings.Contains(text, "unknown command") && !strings.Contains(text, "unknown subcommand") {
		t.Fatalf("production binary did not reject test command as unknown: %s", out)
	}
	for _, hook := range []string{"governance_test_crash_point", "governance_test_crash_marker"} {
		if strings.Contains(text, hook) {
			t.Fatalf("production binary exposes %s: %s", hook, out)
		}
	}
}
