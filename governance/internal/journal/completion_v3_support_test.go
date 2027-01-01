package journal

import (
	"bufio"
	"encoding/json"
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

func assertJournalCompletionVector(t *testing.T, id string) {
	t.Helper()
	assertCompletionKernelVector(t, id)
	t.Fatalf("step-2 journal omission: completion vector %s reached the real kernel but journal persistence is not implemented", id)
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
