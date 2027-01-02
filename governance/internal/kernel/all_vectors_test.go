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

func TestAdditionalGovernanceVectorsThroughGoCaller(t *testing.T) {
	binary := os.Getenv("FLEET_GENERIC_EXEC_KERNEL")
	if binary == "" {
		t.Fatal("FLEET_GENERIC_EXEC_KERNEL is required")
	}
	client, err := NewClient(binary)
	if err != nil {
		t.Fatal(err)
	}
	defer client.Close()
	for _, name := range []string{"governance-completion-vectors-v3.json", "governance-step1b-v6-vectors.json", "governance-ack-vectors.json"} {
		raw, err := os.ReadFile(filepath.Join("..", "..", "..", "fsm", "generic-exec-kernel", name))
		if err != nil {
			t.Fatal(err)
		}
		var doc vectorFile
		if err := json.Unmarshal(raw, &doc); err != nil {
			t.Fatal(err)
		}
		for _, tc := range doc.Vectors {
			t.Run(name+"/"+tc.ID, func(t *testing.T) {
				gotRaw, err := client.Call(context.Background(), tc.Method, tc.Params)
				if tc.ExpectedError != "" {
					if err == nil || !strings.Contains(err.Error(), tc.ExpectedError) {
						t.Fatalf("error=%v, want %q", err, tc.ExpectedError)
					}
					return
				}
				if err != nil {
					t.Fatal(err)
				}
				var got, want any
				if json.Unmarshal(gotRaw, &got) != nil || json.Unmarshal(tc.Expected, &want) != nil || !reflect.DeepEqual(got, want) {
					t.Fatalf("got %s want %s", gotRaw, tc.Expected)
				}
			})
		}
	}
}
