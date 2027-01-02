package kernel

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"testing"
	"time"
)

func TestCaretakerResultRejectsUnknownMissingAndTrailingShape(t *testing.T) {
	keys := []string{"decision", "generation", "registration_id", "status", "error_code"}
	valid := `{"decision":"launched","generation":1,"registration_id":"r","status":"live","error_code":""}`
	if _, err := strictResult[CaretakerLaunchResult]([]byte(valid), keys); err != nil {
		t.Fatal(err)
	}
	for _, raw := range []string{
		`{"decision":"launched","generation":1,"registration_id":"r","status":"live"}`,
		`{"decision":"launched","generation":1,"registration_id":"r","status":"live","error_code":"","extra":true}`,
		`{"decision":"launched","decision":"launched","generation":1,"registration_id":"r","status":"live","error_code":""}`,
		`{"decision":null,"generation":1,"registration_id":"r","status":"live","error_code":""}`,
		`{"decision":"launched","generation":"1","registration_id":"r","status":"live","error_code":""}`,
		`{"decision":"launched","generation":0,"registration_id":"r","status":"live","error_code":""}`,
		valid + `{}`,
	} {
		if _, err := strictResult[CaretakerLaunchResult]([]byte(raw), keys); err == nil {
			t.Fatalf("accepted invalid result %s", raw)
		}
	}
}

func TestCaretakerRunningPlanHasClosedSuccessAndRefusalShapes(t *testing.T) {
	for _, raw := range []string{`{"decision":"continue"}`, `{"decision":"mutate"}`} {
		if _, err := strictRunningPlanResult([]byte(raw)); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := strictRunningPlanResult([]byte(`{"decision":"refused","error_code":"plan_changed_while_running"}`)); err != nil {
		t.Fatal(err)
	}
	for _, raw := range []string{`{"decision":"continue","error_code":""}`, `{"decision":"refused"}`} {
		if _, err := strictRunningPlanResult([]byte(raw)); err == nil {
			t.Fatalf("accepted invalid shape %s", raw)
		}
	}
}

const caretakerStep3AVectorCount = 230

var caretakerPolicyErrorPattern = regexp.MustCompile(`"((?:registry|caretaker|permission|request|initiative|approved|malformed|replacement|stale|successor|health|isolation|future|registration|lease|running|plan)[a-zA-Z0-9_]*)"`)

var caretakerConstructorAnchorPattern = regexp.MustCompile(`\| \.[A-Za-z0-9_]+ => "([^"]+)"`)

type caretakerStep3AVector struct {
	ID       string
	Method   string
	Params   map[string]any
	Expected map[string]any
}

type boundedCommandOutput struct {
	buf      bytes.Buffer
	limit    int
	overflow bool
}

func (b *boundedCommandOutput) Write(p []byte) (int, error) {
	remaining := b.limit - b.buf.Len()
	if remaining < len(p) {
		if remaining > 0 {
			_, _ = b.buf.Write(p[:remaining])
		}
		b.overflow = true
		return len(p), nil
	}
	return b.buf.Write(p)
}

func TestCaretakerStep3AClosedVectorsAndParserGuards(t *testing.T) {
	kernel := os.Getenv("GOVERNANCE_TEST_KERNEL")
	if kernel == "" {
		kernel = os.Getenv("FLEET_GENERIC_EXEC_KERNEL")
	}
	if kernel == "" {
		t.Fatal("GOVERNANCE_TEST_KERNEL (or FLEET_GENERIC_EXEC_KERNEL) is required")
	}

	root := filepath.Join("..", "..", "..", "fsm", "generic-exec-kernel")
	vectorPath := filepath.Join(root, "caretaker-step3a-vectors.json")
	vectors := readCaretakerStep3AVectors(t, vectorPath)
	assertCaretakerLeanAnchors(t, filepath.Join(root, "CaretakerGovernanceTests.lean"), vectors)
	assertCaretakerModelErrors(t, filepath.Join(root, "CaretakerGovernance.lean"), vectors)

	replay := runCaretakerKernel(t, kernel, nil, "--replay", vectorPath)
	replayObject := decodeCaretakerJSONObject(t, replay)
	expectJSONKeys(t, replayObject, "total", "passed", "failures", "replay summary")
	total := requireJSONInteger(t, replayObject["total"], "replay total")
	passed := requireJSONInteger(t, replayObject["passed"], "replay passed")
	failures, ok := replayObject["failures"].([]any)
	if !ok {
		t.Fatalf("replay failures has type %T, want array", replayObject["failures"])
	}
	if len(failures) != 0 {
		t.Fatalf("replay failures = %v", failures)
	}
	if total != len(vectors) || passed != total {
		t.Fatalf("replay counts passed/total/vectors = %d/%d/%d", passed, total, len(vectors))
	}
	if len(vectors) != caretakerStep3AVectorCount {
		t.Fatalf("closed Caretaker step3a vector count = %d, want %d", len(vectors), caretakerStep3AVectorCount)
	}

	launch := findCaretakerVector(t, vectors, "launch_repo_valid")
	assertCaretakerTopLevelRefuses(t, kernel, launch.Method, launch.Params, sortedMapKeys(launch.Params))

	permissionFields := nestedMapKeys(t, launch.Params, "saved_permission")
	leaseFields := nestedMapKeys(t, launch.Params, "saved_lease")
	serviceFields := nestedMapKeys(t, launch.Params, "service")
	assertCaretakerNestedRefuses(t, kernel, launch.Method, launch.Params, []any{"saved_permission"}, permissionFields)
	assertCaretakerNestedRefuses(t, kernel, launch.Method, launch.Params, []any{"saved_lease"}, leaseFields)
	assertCaretakerNestedRefuses(t, kernel, launch.Method, launch.Params, []any{"service"}, serviceFields)
	assertCaretakerEmptyEpicLaunches(t, kernel, launch)
	permissionIdentityFields := sortedMapKeys(caretakerNestedMap(t, launch.Params, []any{"saved_permission", "identity"}))
	leaseIdentityFields := sortedMapKeys(caretakerNestedMap(t, launch.Params, []any{"saved_lease", "identity"}))
	assertCaretakerNestedRefuses(t, kernel, launch.Method, launch.Params, []any{"saved_permission", "identity"}, permissionIdentityFields)
	assertCaretakerNestedRefuses(t, kernel, launch.Method, launch.Params, []any{"saved_lease", "identity"}, leaseIdentityFields)

	replayLaunch := findCaretakerVector(t, vectors, "launch_replay_live")
	registryFields := mapKeys(t, replayLaunch.Params, "registry", 0)
	assertCaretakerNestedRefuses(t, kernel, replayLaunch.Method, replayLaunch.Params, []any{"registry", 0}, registryFields)

	replacement := findCaretakerVector(t, vectors, "replacement_dead_spawns_next_generation")
	assertCaretakerTopLevelRefuses(t, kernel, replacement.Method, replacement.Params, sortedMapKeys(replacement.Params))
	assertCaretakerNestedRefuses(t, kernel, replacement.Method, replacement.Params, []any{"saved_permission"}, permissionFields)
	assertCaretakerNestedRefuses(t, kernel, replacement.Method, replacement.Params, []any{"saved_lease"}, leaseFields)
	assertCaretakerNestedRefuses(t, kernel, replacement.Method, replacement.Params, []any{"service"}, serviceFields)

	replayReplacement := findCaretakerVector(t, vectors, "replacement_successor_idempotent")
	successorFields := nestedMapKeys(t, replayReplacement.Params, "successor")
	assertCaretakerNestedRefuses(t, kernel, replayReplacement.Method, replayReplacement.Params, []any{"successor"}, successorFields)

	isolation := findCaretakerVector(t, vectors, "isolation_exact_allowed")
	assertCaretakerTopLevelRefuses(t, kernel, isolation.Method, isolation.Params, sortedMapKeys(isolation.Params))
	progress := findCaretakerVector(t, vectors, "initiative_progress_satisfied_advance")
	assertCaretakerTopLevelRefuses(t, kernel, progress.Method, progress.Params, sortedMapKeys(progress.Params))
	savedProgress := findCaretakerVector(t, vectors, "initiative_progress_saved_advance_replay")
	savedProgressFields := nestedMapKeys(t, savedProgress.Params, "saved_progress")
	assertCaretakerNestedRefuses(t, kernel, savedProgress.Method, savedProgress.Params, []any{"saved_progress"}, savedProgressFields)
	health := findCaretakerVector(t, vectors, "health_scoped_exact")
	healthFields := nestedMapKeys(t, health.Params, "health")
	assertCaretakerNestedRefuses(t, kernel, health.Method, health.Params, []any{"health"}, healthFields)

	fmt.Printf("CARETAKER_STEP3A_REPLAY %d/%d\n", caretakerStep3AVectorCount, caretakerStep3AVectorCount)
}

func readCaretakerStep3AVectors(t *testing.T, path string) []caretakerStep3AVector {
	t.Helper()
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("read Caretaker vectors: %v", err)
	}
	doc := decodeCaretakerJSONObject(t, raw)
	expectJSONKeys(t, doc, "schema", "vectors", "vector document")
	if _, ok := doc["schema"].(string); !ok {
		t.Fatalf("vector schema has type %T, want string", doc["schema"])
	}
	rows, ok := doc["vectors"].([]any)
	if !ok {
		t.Fatalf("vectors has type %T, want array", doc["vectors"])
	}
	vectors := make([]caretakerStep3AVector, 0, len(rows))
	ids := make(map[string]bool, len(rows))
	for i, rawRow := range rows {
		row, ok := rawRow.(map[string]any)
		if !ok {
			t.Fatalf("vector row %d has type %T, want object", i, rawRow)
		}
		expectJSONKeys(t, row, "id", "method", "params", "expected", fmt.Sprintf("vector row %d", i))
		id, ok := row["id"].(string)
		if !ok || id == "" {
			t.Fatalf("vector row %d has invalid id %v", i, row["id"])
		}
		if ids[id] {
			t.Fatalf("duplicate vector id %q", id)
		}
		ids[id] = true
		method, ok := row["method"].(string)
		if !ok || method == "" {
			t.Fatalf("vector %q has invalid method %v", id, row["method"])
		}
		params, ok := row["params"].(map[string]any)
		if !ok {
			t.Fatalf("vector %q params has type %T, want object", id, row["params"])
		}
		expected, ok := row["expected"].(map[string]any)
		if !ok {
			t.Fatalf("vector %q expected has type %T, want object", id, row["expected"])
		}
		vectors = append(vectors, caretakerStep3AVector{ID: id, Method: method, Params: params, Expected: expected})
	}
	return vectors
}

func decodeCaretakerJSONObject(t *testing.T, raw []byte) map[string]any {
	t.Helper()
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	var value any
	if err := dec.Decode(&value); err != nil {
		t.Fatalf("decode JSON: %v; output %q", err, raw)
	}
	var trailing any
	if err := dec.Decode(&trailing); !errors.Is(err, io.EOF) {
		t.Fatalf("JSON has trailing output %q (decode: %v)", raw, err)
	}
	object, ok := value.(map[string]any)
	if !ok {
		t.Fatalf("JSON has type %T, want object", value)
	}
	return object
}

func expectJSONKeys(t *testing.T, object map[string]any, expected string, rest ...string) {
	t.Helper()
	arguments := rest
	name := "JSON object"
	if len(arguments) > 0 {
		name = arguments[len(arguments)-1]
		arguments = arguments[:len(arguments)-1]
	}
	keys := append([]string{expected}, arguments...)
	if len(object) != len(keys) {
		t.Fatalf("%s keys = %v, want %v", name, sortedMapKeys(object), keys)
	}
	for _, key := range keys {
		if _, ok := object[key]; !ok {
			t.Fatalf("%s missing key %q (got %v)", name, key, sortedMapKeys(object))
		}
	}
}

func requireJSONInteger(t *testing.T, value any, name string) int {
	t.Helper()
	number, ok := value.(json.Number)
	if !ok {
		t.Fatalf("%s has type %T, want integer", name, value)
	}
	integer, err := strconv.ParseInt(number.String(), 10, 64)
	if err != nil || integer < 0 || int64(int(integer)) != integer {
		t.Fatalf("%s is not a nonnegative integer: %v", name, value)
	}
	return int(integer)
}

func assertCaretakerLeanAnchors(t *testing.T, path string, vectors []caretakerStep3AVector) {
	t.Helper()
	source, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("read Caretaker Lean tests: %v", err)
	}
	ids := caretakerVectorIDSet(vectors)
	matches := caretakerConstructorAnchorPattern.FindAllStringSubmatch(string(source), -1)
	if len(matches) == 0 {
		t.Fatal("no Caretaker constructor/vector anchors derived from Lean source")
	}
	for _, match := range matches {
		if !ids[match[1]] {
			t.Fatalf("Lean constructor anchor %q missing vector", match[1])
		}
	}
}

func assertCaretakerModelErrors(t *testing.T, path string, vectors []caretakerStep3AVector) {
	t.Helper()
	source, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("read Caretaker model: %v", err)
	}
	names := []string{
		"decideCaretakerLaunch", "decideCaretakerReplacement", "decideGenerationFence",
		"decideEnvironmentIsolation", "decideScopedCaretakerHealth", "decideInitiativeProgress",
		"decideVisibleDuty", "decideChangedPlanWhileRunning",
	}
	emitted := map[string]bool{}
	text := string(source)
	for _, name := range names {
		start := strings.Index(text, "def "+name)
		if start < 0 {
			t.Fatalf("Caretaker decision %q missing from model", name)
		}
		end := len(text)
		for _, marker := range []string{"\n/-", "\ndef "} {
			if found := strings.Index(text[start+1:], marker); found >= 0 && start+1+found < end {
				end = start + 1 + found
			}
		}
		for _, match := range caretakerPolicyErrorPattern.FindAllStringSubmatch(text[start:end], -1) {
			emitted[match[1]] = true
		}
	}
	vectorErrors := map[string]bool{}
	for _, vector := range vectors {
		if code, ok := vector.Expected["error_code"].(string); ok {
			vectorErrors[code] = true
		}
	}
	var missing []string
	for code := range emitted {
		if !vectorErrors[code] {
			missing = append(missing, code)
		}
	}
	if len(missing) != 0 {
		sort.Strings(missing)
		t.Fatalf("model error classes missing vectors: %v", missing)
	}
}

func caretakerVectorIDSet(vectors []caretakerStep3AVector) map[string]bool {
	ids := make(map[string]bool, len(vectors))
	for _, vector := range vectors {
		ids[vector.ID] = true
	}
	return ids
}

func findCaretakerVector(t *testing.T, vectors []caretakerStep3AVector, id string) caretakerStep3AVector {
	t.Helper()
	for _, vector := range vectors {
		if vector.ID == id {
			return vector
		}
	}
	t.Fatalf("required parser-probe vector %q missing", id)
	return caretakerStep3AVector{}
}

func assertCaretakerTopLevelRefuses(t *testing.T, kernel, method string, base map[string]any, fields []string) {
	t.Helper()
	for _, field := range fields {
		for _, kind := range []string{"missing", "type", "trailing"} {
			params := cloneCaretakerParams(t, base)
			switch kind {
			case "missing":
				delete(params, field)
			case "type":
				params[field] = map[string]any{"wrong": "type"}
			case "trailing":
				params["unknown_probe"] = true
			}
			assertCaretakerInvalidParams(t, kernel, method, params, fmt.Sprintf("%s %s probe for %s", method, kind, field))
		}
	}
}

func assertCaretakerNestedRefuses(t *testing.T, kernel, method string, base map[string]any, path []any, fields []string) {
	t.Helper()
	for _, field := range fields {
		for _, kind := range []string{"missing", "type", "trailing"} {
			params := cloneCaretakerParams(t, base)
			target := caretakerNestedMap(t, params, path)
			switch kind {
			case "missing":
				delete(target, field)
			case "type":
				target[field] = map[string]any{"wrong": "type"}
			case "trailing":
				target["unknown_probe"] = true
			}
			assertCaretakerInvalidParams(t, kernel, method, params, fmt.Sprintf("%s nested %s probe for %v.%s", method, kind, path, field))
		}
	}
}

func assertCaretakerInvalidParams(t *testing.T, kernel, method string, params map[string]any, probe string) {
	t.Helper()
	request := map[string]any{"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
	response := decodeCaretakerJSONObject(t, runCaretakerKernel(t, kernel, mustMarshalCaretaker(t, request), ""))
	expectJSONKeys(t, response, "jsonrpc", "id", "error", probe+" response")
	errorObject, ok := response["error"].(map[string]any)
	if !ok {
		t.Fatalf("%s accepted malformed params; error has type %T", probe, response["error"])
	}
	code, ok := errorObject["code"]
	if !ok {
		t.Fatalf("%s error missing code", probe)
	}
	if got := requireJSONIntegerOrNegative(t, code, probe+" error code"); got != -32602 {
		t.Fatalf("%s error code = %d, want -32602", probe, got)
	}
}

func assertCaretakerEmptyEpicLaunches(t *testing.T, kernel string, launch caretakerStep3AVector) {
	t.Helper()
	params := cloneCaretakerParams(t, launch.Params)
	service := caretakerNestedMap(t, params, []any{"service"})
	service["epic_id"] = ""
	request := map[string]any{"jsonrpc": "2.0", "id": 1, "method": launch.Method, "params": params}
	response := decodeCaretakerJSONObject(t, runCaretakerKernel(t, kernel, mustMarshalCaretaker(t, request), ""))
	expectJSONKeys(t, response, "jsonrpc", "id", "result", "empty epic response")
	result, ok := response["result"].(map[string]any)
	if !ok {
		t.Fatalf("empty epic result has type %T", response["result"])
	}
	if result["decision"] != "launched" {
		t.Fatalf("empty epic decision = %v, want launched", result["decision"])
	}
}

func requireJSONIntegerOrNegative(t *testing.T, value any, name string) int64 {
	t.Helper()
	number, ok := value.(json.Number)
	if !ok {
		t.Fatalf("%s has type %T, want integer", name, value)
	}
	integer, err := strconv.ParseInt(number.String(), 10, 64)
	if err != nil {
		t.Fatalf("%s is not an integer: %v", name, value)
	}
	return integer
}

func runCaretakerKernel(t *testing.T, kernel string, stdin []byte, args ...string) []byte {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	commandArgs := args
	if len(commandArgs) == 1 && commandArgs[0] == "" {
		commandArgs = nil
	}
	cmd := exec.CommandContext(ctx, kernel, commandArgs...)
	cmd.Stdin = bytes.NewReader(stdin)
	stdout := &boundedCommandOutput{limit: 4 << 20}
	stderr := &boundedCommandOutput{limit: 1 << 20}
	cmd.Stdout = stdout
	cmd.Stderr = stderr
	err := cmd.Run()
	if ctx.Err() != nil {
		t.Fatalf("kernel timed out after 15s (%s %v)", kernel, commandArgs)
	}
	if stdout.overflow || stderr.overflow {
		t.Fatalf("kernel output exceeded bound (%s %v)", kernel, commandArgs)
	}
	if err != nil {
		t.Fatalf("kernel command %s %v: %v; stderr %q", kernel, commandArgs, err, stderr.buf.String())
	}
	if stderr.buf.Len() != 0 {
		t.Fatalf("kernel wrote unexpected stderr %q (%s %v)", stderr.buf.String(), kernel, commandArgs)
	}
	return append([]byte(nil), stdout.buf.Bytes()...)
}

func mustMarshalCaretaker(t *testing.T, value any) []byte {
	t.Helper()
	raw, err := json.Marshal(value)
	if err != nil {
		t.Fatalf("marshal JSON: %v", err)
	}
	return append(raw, '\n')
}

func cloneCaretakerParams(t *testing.T, base map[string]any) map[string]any {
	t.Helper()
	raw, err := json.Marshal(base)
	if err != nil {
		t.Fatalf("clone params: %v", err)
	}
	var clone map[string]any
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	if err := dec.Decode(&clone); err != nil {
		t.Fatalf("decode cloned params: %v", err)
	}
	return clone
}

func caretakerNestedMap(t *testing.T, root map[string]any, path []any) map[string]any {
	t.Helper()
	var current any = root
	for _, component := range path {
		switch key := component.(type) {
		case string:
			object, ok := current.(map[string]any)
			if !ok {
				t.Fatalf("path %v component %q in %T, want object", path, key, current)
			}
			current, ok = object[key]
			if !ok {
				t.Fatalf("path %v missing component %q", path, key)
			}
		case int:
			array, ok := current.([]any)
			if !ok || key < 0 || key >= len(array) {
				t.Fatalf("path %v component %d in %T, want array index", path, key, current)
			}
			current = array[key]
		default:
			t.Fatalf("path %v has unsupported component %T", path, component)
		}
	}
	object, ok := current.(map[string]any)
	if !ok {
		t.Fatalf("path %v has type %T, want object", path, current)
	}
	return object
}

func sortedMapKeys(object map[string]any) []string {
	keys := make([]string, 0, len(object))
	for key := range object {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	return keys
}

func mapKeys(t *testing.T, object map[string]any, field string, index int) []string {
	t.Helper()
	array, ok := object[field].([]any)
	if !ok || index < 0 || index >= len(array) {
		t.Fatalf("%q has type %T or invalid index %d", field, object[field], index)
	}
	child, ok := array[index].(map[string]any)
	if !ok {
		t.Fatalf("%q[%d] has type %T, want object", field, index, array[index])
	}
	keys := sortedMapKeys(child)
	if len(keys) == 0 {
		t.Fatalf("%q[%d] has no parser fields", field, index)
	}
	return keys
}

func nestedMapKeys(t *testing.T, object map[string]any, field string) []string {
	t.Helper()
	child, ok := object[field].(map[string]any)
	if !ok {
		t.Fatalf("%q has type %T, want object", field, object[field])
	}
	keys := sortedMapKeys(child)
	if len(keys) == 0 {
		t.Fatalf("%q has no parser fields", field)
	}
	return keys
}
