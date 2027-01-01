package service

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"testing"
)

type completionVectorFile struct {
	Vectors []completionVector `json:"vectors"`
}
type completionVector struct {
	ID       string          `json:"id"`
	Method   string          `json:"method"`
	Params   json.RawMessage `json:"params"`
	Expected json.RawMessage `json:"expected"`
}
type completionRPC struct {
	JSONRPC string          `json:"jsonrpc"`
	ID      int             `json:"id"`
	Result  json.RawMessage `json:"result"`
	Error   *struct {
		Message string `json:"message"`
		Data    string `json:"data"`
	} `json:"error"`
}

func assertServiceCompletionVector(t *testing.T, id string) {
	t.Helper()
	assertCompletionKernelVector(t, id)
	t.Fatalf("step-2 service omission: completion vector %s reached the real kernel but service orchestration is not implemented", id)
}

func assertCompletionKernelVector(t *testing.T, id string) {
	t.Helper()
	binary := os.Getenv("FLEET_GENERIC_EXEC_KERNEL")
	if binary == "" {
		t.Fatal("FLEET_GENERIC_EXEC_KERNEL is required for real-kernel completion tests")
	}
	path := filepath.Join("..", "..", "..", "fsm", "generic-exec-kernel", "governance-completion-vectors-v3.json")
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("read completion vectors: %v", err)
	}
	var file completionVectorFile
	if err := json.Unmarshal(raw, &file); err != nil {
		t.Fatalf("decode completion vectors: %v", err)
	}
	var selected *completionVector
	for i := range file.Vectors {
		if file.Vectors[i].ID == id {
			selected = &file.Vectors[i]
			break
		}
	}
	if selected == nil {
		t.Fatalf("completion vector %q not found", id)
	}
	cmd := exec.Command(binary)
	stdin, err := cmd.StdinPipe()
	if err != nil {
		t.Fatal(err)
	}
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	if err := cmd.Start(); err != nil {
		t.Fatalf("start real kernel: %v", err)
	}
	request, _ := json.Marshal(map[string]any{"jsonrpc": "2.0", "id": 1, "method": selected.Method, "params": json.RawMessage(selected.Params)})
	_, _ = stdin.Write(append(request, '\n'))
	_ = stdin.Close()
	line, err := bufio.NewReader(stdout).ReadBytes('\n')
	if err != nil {
		t.Fatalf("read real kernel response: %v", err)
	}
	if err := cmd.Wait(); err != nil {
		t.Fatalf("real kernel failed: %v", err)
	}
	var response completionRPC
	if err := json.Unmarshal(line, &response); err != nil {
		t.Fatalf("decode kernel response: %v", err)
	}
	if response.Error != nil {
		t.Fatalf("kernel rejected vector: %s: %s", response.Error.Message, response.Error.Data)
	}
	var got, want any
	if err := json.Unmarshal(response.Result, &got); err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(selected.Expected, &want); err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("kernel mismatch for %s: got %s want %s", id, response.Result, selected.Expected)
	}
}

// Compile-only step-2 service shell. Existing service behavior remains intentionally
// omitted; tests that enter it fail with this explicit boundary after compiling.
var ErrKernelUnavailable = errors.New("step-2 service omitted: kernel unavailable")

type Item struct{ ID, OperationID, SpecSHA256, RequiresLanding string }
type Initiative struct {
	Goal, Commission, Revision, PlanDigest string
	GraphRevision                          int
	Items                                  []Item
}
type Options struct {
	KernelPath, DatabaseURL, Namespace, ApprovalPlanDigest, AuthorityID, ApproverID, AssessorID string
	KnownAuthorities                                                                            []string
	GraphRevision, PermissionExpiry, NowEpochS                                                  int
	PermissionWithdrawn                                                                         bool
}
type Loop struct{}
type TickDecision struct{ ReadyItemIDs []string }
type Answer struct {
	Terminal string
	Verified bool
}
type LandingEvidence struct {
	Verified                                                                       bool
	Destination, Revision, OperationID, SpecSHA256, Goal, Commission, ItemRevision string
}
type ResolvedBase struct{ Tip, Repository, BaseRef, AncestryProof, OperationID, SpecSHA256 string }
type DecisionEvent struct {
	EventID      string
	Sequence     int
	Kind, ItemID string
}
type DecisionResult struct{}

func NewLoopWithOptions(Options) (*Loop, error)            { return nil, ErrKernelUnavailable }
func (*Loop) Close() error                                 { return nil }
func (*Loop) Submit(context.Context, Initiative) error     { return errors.New("step-2 service omitted") }
func (*Loop) Tick(context.Context) TickDecision            { return TickDecision{} }
func (*Loop) OrderCount() int                              { return 0 }
func (*Loop) AcceptWorkerAnswer(string, Answer)            {}
func (*Loop) AcceptLandedEvidence(string, LandingEvidence) {}
func (*Loop) ResolveBase(string, ResolvedBase)             {}
func (*Loop) ApplyEvent(context.Context, DecisionEvent) (DecisionResult, error) {
	return DecisionResult{}, errors.New("step-2 service omitted")
}
