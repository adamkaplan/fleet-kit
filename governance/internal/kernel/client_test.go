package kernel

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
)

type vectorFile struct {
	Vectors []vector `json:"vectors"`
}

type vector struct {
	ID            string          `json:"id"`
	Method        string          `json:"method"`
	Params        json.RawMessage `json:"params"`
	Expected      json.RawMessage `json:"expected"`
	ExpectedError string          `json:"expected_error"`
}

// TestGovernanceVectorsThroughGoCaller is deliberately red until client.go starts
// the compiled kernel and sends each JSON-RPC decision through the real Go caller.
// It must not copy the Lean decisions into Go.
func TestGovernanceVectorsThroughGoCaller(t *testing.T) {
	binary := os.Getenv("FLEET_GENERIC_EXEC_KERNEL")
	if binary == "" {
		t.Fatal("FLEET_GENERIC_EXEC_KERNEL is required; build the compiled Lean binary in ACR")
	}

	path := filepath.Join("..", "..", "..", "fsm", "generic-exec-kernel", "governance-vectors.json")
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("read governance vectors: %v", err)
	}
	var doc vectorFile
	if err := json.Unmarshal(raw, &doc); err != nil {
		t.Fatalf("decode governance vectors: %v", err)
	}

	client, err := NewClient(binary)
	if err != nil {
		t.Fatalf("start compiled Lean kernel: %v", err)
	}
	defer client.Close()

	ctx := context.Background()
	for _, tc := range doc.Vectors {
		t.Run(tc.ID, func(t *testing.T) {
			gotRaw, err := client.Call(ctx, tc.Method, tc.Params)
			if tc.ExpectedError != "" {
				if err == nil {
					t.Fatalf("%s unexpectedly succeeded: %s", tc.ID, gotRaw)
				}
				if !strings.Contains(err.Error(), tc.ExpectedError) {
					t.Fatalf("%s error = %q, want %q", tc.ID, err, tc.ExpectedError)
				}
				return
			}
			if err != nil {
				t.Fatalf("call %s: %v", tc.Method, err)
			}
			var got, want any
			if err := json.Unmarshal(gotRaw, &got); err != nil {
				t.Fatalf("decode got %s: %v", tc.ID, err)
			}
			if err := json.Unmarshal(tc.Expected, &want); err != nil {
				t.Fatalf("decode expected %s: %v", tc.ID, err)
			}
			if !reflect.DeepEqual(got, want) {
				t.Fatalf("decision mismatch\ngot:  %s\nwant: %s", gotRaw, tc.Expected)
			}
		})
	}
}

func TestMissingKernelFailsClosed(t *testing.T) {
	client, err := NewClient(filepath.Join(t.TempDir(), "missing-kernel"))
	if err == nil {
		client.Close()
		t.Fatal("missing kernel unexpectedly started")
	}
}
