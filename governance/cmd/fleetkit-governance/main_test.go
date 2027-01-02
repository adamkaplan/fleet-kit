package main

import (
	"context"
	"encoding/json"
	"os"
	"os/exec"
	"reflect"
	"strings"
	"testing"
	"time"

	"example.com/acme-org/fleet-kit/governance/internal/service"
)

func TestCaretakerActorContextRequiresPrivateExactFile(t *testing.T) {
	path := t.TempDir() + "/actor.json"
	raw := `{"operation_id":"operation","namespace":"namespace","identity":{"tenant":"widget-team","environment":"staging","repo":"acme-org/widget-service"},"holder_id":"holder","holder_generation":2}`
	if err := os.WriteFile(path, []byte(raw), 0o644); err != nil {
		t.Fatal(err)
	}
	if _, err := readCaretakerActorContext(path); err == nil || !strings.Contains(err.Error(), "owner-only") {
		t.Fatalf("accepted public actor context: %v", err)
	}
	if err := os.Chmod(path, 0o600); err != nil {
		t.Fatal(err)
	}
	if got, err := readCaretakerActorContext(path); err != nil || got.OperationID != "operation" || got.HolderGeneration != 2 {
		t.Fatalf("actor=%+v err=%v", got, err)
	}
	if err := os.WriteFile(path, []byte(strings.TrimSuffix(raw, "}")+`,"actor_operation_id":"forged"}`), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := readCaretakerActorContext(path); err == nil {
		t.Fatal("accepted unknown actor-context member")
	}
}

func TestStrictProductionJSONRejectsExcessBeforeDecode(t *testing.T) {
	path := t.TempDir() + "/request.json"
	if err := os.WriteFile(path, []byte(strings.Repeat("x", (1<<20)+1)), 0o600); err != nil {
		t.Fatal(err)
	}
	var got map[string]any
	if err := readStrictJSON(path, &got); err == nil || !strings.Contains(err.Error(), "exceeds 1 MiB") {
		t.Fatalf("bounded reader accepted excess: %v", err)
	}
	if err := os.WriteFile(path, []byte(`{"role":"caretaker","role":"other"}`), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := readStrictJSON(path, &got); err == nil || !strings.Contains(err.Error(), "duplicate JSON member") {
		t.Fatalf("strict reader accepted duplicate: %v", err)
	}
}

func TestStrictProductionJSONRejectsMissingAndNullMembers(t *testing.T) {
	path := t.TempDir() + "/request.json"
	valid := `{"role":"repo","identity":{"tenant":"acme","environment":"production","repo":"widget"},"key":"key","initiative_id":"initiative","item_key":"item","plan_digest":"plan","operation_id":"operation","graph_revision":1,"approved_areas":[],"charter":{"objective":"objective","key_results":[],"readable":true},"permission_id":"permission","grant_version":1,"service_id":"service","request_key":"request"}`
	if err := os.WriteFile(path, []byte(valid), 0o600); err != nil {
		t.Fatal(err)
	}
	var got service.LaunchRequest
	if err := readStrictJSON(path, &got); err != nil {
		t.Fatal(err)
	}
	for _, raw := range []string{
		strings.Replace(valid, `,"grant_version":1`, "", 1),
		strings.Replace(valid, `"approved_areas":[]`, `"approved_areas":null`, 1),
		strings.Replace(valid, `"identity":{"tenant":"acme","environment":"production","repo":"widget"}`, `"identity":null`, 1),
		strings.TrimSuffix(valid, "}") + `,"unexpected":true}`,
		valid + ` {}`,
	} {
		if err := os.WriteFile(path, []byte(raw), 0o600); err != nil {
			t.Fatal(err)
		}
		if err := readStrictJSON(path, &got); err == nil {
			t.Fatalf("accepted invalid production shape %s", raw)
		}
	}
}

func TestProductionAndTestCommandsShareServiceRun(t *testing.T) {
	for _, path := range []string{"main.go", "../fleetkit-governance-test/main.go"} {
		raw, err := os.ReadFile(path)
		if err != nil {
			t.Fatalf("read %s: %v", path, err)
		}
		if !strings.Contains(string(raw), "service.Run(") {
			t.Fatalf("%s bypasses the shared service run loop", path)
		}
	}
}

func TestProductionMissingConfigurationIsSpecific(t *testing.T) {
	binary := os.Getenv("GOVERNANCE_PRODUCTION_BINARY")
	if binary == "" {
		t.Fatal("GOVERNANCE_PRODUCTION_BINARY is required")
	}
	cmd := exec.Command(binary, "run")
	cmd.Env = []string{}
	out, err := cmd.CombinedOutput()
	if err == nil {
		t.Fatalf("production run unexpectedly succeeded: %s", out)
	}
	text := string(out)
	if !strings.Contains(text, "GOVERNANCE_STATE_FILE") || strings.Contains(text, "not configured") {
		t.Fatalf("production missing configuration error is not specific: %s", text)
	}
}

func TestProductionOptionsCannotSeedAuthority(t *testing.T) {
	var saved savedRunConfig
	raw := []byte(`{"options":{"initialize_fixture_state":true,"initialize_fixture_approval":true},"initiative":{}}`)
	if err := json.Unmarshal(raw, &saved); err != nil {
		t.Fatal(err)
	}
	typeOf := reflect.TypeOf(saved.Options)
	for _, forbidden := range []string{"InitializeFixtureState", "InitializeFixtureApproval"} {
		if _, ok := typeOf.FieldByName(forbidden); ok {
			t.Fatalf("production options still expose %s", forbidden)
		}
	}
}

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
		for _, forbidden := range []string{"run-test-scenario", "GOVERNANCE_TEST_CRASH_POINT", "GOVERNANCE_TEST_CRASH_MARKER", "InitializeFixtureState", "InitializeFixtureApproval", "initialize_fixture_state", "initialize_fixture_approval"} {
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
