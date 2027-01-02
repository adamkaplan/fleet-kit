package kernel

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"

	"example.com/acme-org/fleet-kit/governance/internal/journal"
)

// Caretaker RPC results are deliberately closed. Unknown, missing or trailing
// result shape fails closed instead of being interpreted by the Go shell.
type CaretakerLaunchResult struct {
	Decision       string `json:"decision"`
	Generation     int64  `json:"generation"`
	RegistrationID string `json:"registration_id"`
	Status         string `json:"status"`
	ErrorCode      string `json:"error_code"`
}
type CaretakerLifecycleResult struct {
	Decision string `json:"decision"`
}
type CaretakerHealthResult struct {
	Action string `json:"action"`
	Reason string `json:"reason"`
}
type CaretakerScopedHealthResult struct {
	Decision    string `json:"decision"`
	Tenant      string `json:"tenant"`
	Environment string `json:"environment"`
	Action      string `json:"action"`
	ErrorCode   string `json:"error_code"`
}
type CaretakerReplacementResult struct {
	Decision       string `json:"decision"`
	SourceEvent    string `json:"source_event"`
	Generation     int64  `json:"generation"`
	Count          int64  `json:"count"`
	Tenant         string `json:"tenant"`
	Environment    string `json:"environment"`
	Repo           string `json:"repo"`
	CharterKey     string `json:"charter_key"`
	RegistrationID string `json:"registration_id"`
	ErrorCode      string `json:"error_code"`
}
type CaretakerFenceResult struct {
	Decision   string `json:"decision"`
	Generation int64  `json:"generation"`
	ErrorCode  string `json:"error_code"`
}
type CaretakerIsolationResult struct {
	Decision  string `json:"decision"`
	Key       string `json:"key"`
	ErrorCode string `json:"error_code"`
}
type CaretakerProgressResult struct {
	Decision  string `json:"decision"`
	ErrorCode string `json:"error_code"`
}
type CaretakerDutyResult struct {
	Decision string `json:"decision"`
}
type CaretakerRunningPlanResult struct {
	Decision  string `json:"decision"`
	ErrorCode string `json:"error_code,omitempty"`
}

func strictResult[T any](raw json.RawMessage, keys []string) (T, error) {
	var got T
	object, err := exactResultObject(raw, keys)
	if err != nil {
		return got, err
	}
	for _, key := range keys {
		if bytes.Equal(bytes.TrimSpace(object[key]), []byte("null")) {
			return got, fmt.Errorf("kernel result field %q is null", key)
		}
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&got); err != nil {
		return got, err
	}
	if err := validateCaretakerResult(got); err != nil {
		return got, err
	}
	return got, nil
}

func validateCaretakerResult(value any) error {
	switch v := value.(type) {
	case CaretakerLaunchResult:
		if v.Decision != "launched" && v.Decision != "replayed" && v.Decision != "refused" {
			return errors.New("invalid caretaker launch decision")
		}
		if v.Decision == "refused" {
			if v.Generation != 0 || v.RegistrationID != "" || v.Status != "" || v.ErrorCode == "" {
				return errors.New("invalid caretaker launch refusal")
			}
		} else if v.Generation < 1 || v.RegistrationID == "" || (v.Status != "live" && !(v.Decision == "replayed" && v.Status == "retired")) || v.ErrorCode != "" {
			return errors.New("invalid caretaker launch success")
		}
	case CaretakerLifecycleResult:
		if v.Decision != "running" && v.Decision != "sleep" && v.Decision != "retire" {
			return errors.New("invalid caretaker lifecycle decision")
		}
	case CaretakerHealthResult:
		switch v.Action {
		case "none", "surface_dead", "surface_time_over", "surface_backoff", "surface_unknown":
		default:
			return errors.New("invalid caretaker health action")
		}
		if v.Reason == "" {
			return errors.New("invalid caretaker health result")
		}
	case CaretakerScopedHealthResult:
		if v.Decision == "classified" {
			if v.Tenant == "" || v.Environment == "" || v.Action == "" || v.ErrorCode != "" {
				return errors.New("invalid caretaker scoped health classification")
			}
		} else if v.Decision != "refused" || v.Tenant != "" || v.Environment != "" || v.Action != "" || v.ErrorCode == "" {
			return errors.New("invalid caretaker scoped health refusal")
		}
	case CaretakerReplacementResult:
		if v.Decision == "spawn" {
			if v.Generation < 1 || v.Count < 1 || v.RegistrationID == "" || v.SourceEvent == "" || v.Tenant == "" || v.Environment == "" || v.Repo == "" || v.CharterKey == "" || v.ErrorCode != "" {
				return errors.New("invalid caretaker replacement spawn")
			}
		} else if v.Decision == "replayed" {
			if v.Generation < 1 || v.Count < 1 || v.RegistrationID == "" || v.SourceEvent != "" || v.Tenant != "" || v.Environment != "" || v.Repo != "" || v.CharterKey != "" || v.ErrorCode != "" {
				return errors.New("invalid caretaker replacement replay")
			}
		} else if v.Decision != "refused" || v.Generation != 0 || v.Count != 0 || v.RegistrationID != "" || v.SourceEvent != "" || v.Tenant != "" || v.Environment != "" || v.Repo != "" || v.CharterKey != "" || v.ErrorCode == "" {
			return errors.New("invalid caretaker replacement refusal")
		}
	case CaretakerFenceResult:
		if v.Decision == "refused" {
			if v.Generation != 0 || v.ErrorCode == "" {
				return errors.New("invalid caretaker fence refusal")
			}
		} else if v.Decision != "allow_initial" && v.Decision != "allow_takeover" && v.Decision != "allow_current" && v.Decision != "idempotent_current" || v.Generation < 1 || v.ErrorCode != "" {
			return errors.New("invalid caretaker fence result")
		}
	case CaretakerIsolationResult:
		if v.Decision == "allowed" {
			if v.Key == "" || v.ErrorCode != "" {
				return errors.New("invalid caretaker isolation allow")
			}
		} else if v.Decision != "refused" || v.Key != "" || v.ErrorCode == "" {
			return errors.New("invalid caretaker isolation refusal")
		}
	case CaretakerProgressResult:
		if v.Decision != "advance" && v.Decision != "replayed" && v.Decision != "wait" && v.Decision != "refused" {
			return errors.New("invalid caretaker progress decision")
		}
		if (v.Decision == "refused") != (v.ErrorCode != "") {
			return errors.New("invalid caretaker progress result")
		}
	case CaretakerDutyResult:
		if v.Decision != "open" && v.Decision != "keep" && v.Decision != "close" && v.Decision != "refused" {
			return errors.New("invalid caretaker duty decision")
		}
	case CaretakerRunningPlanResult:
		if v.Decision == "refused" {
			if v.ErrorCode == "" {
				return errors.New("invalid running plan refusal")
			}
		} else if (v.Decision != "continue" && v.Decision != "mutate") || v.ErrorCode != "" {
			return errors.New("invalid running plan result")
		}
	}
	return nil
}

// exactResultObject retains member identity. Decoding into a map would erase
// duplicate members before they can be rejected.
func exactResultObject(raw json.RawMessage, keys []string) (map[string]json.RawMessage, error) {
	dec := json.NewDecoder(bytes.NewReader(raw))
	start, err := dec.Token()
	if err != nil {
		return nil, err
	}
	if delim, ok := start.(json.Delim); !ok || delim != '{' {
		return nil, errors.New("kernel result is not an object")
	}
	want := make(map[string]bool, len(keys))
	for _, key := range keys {
		want[key] = true
	}
	got := make(map[string]json.RawMessage, len(keys))
	for dec.More() {
		token, err := dec.Token()
		if err != nil {
			return nil, err
		}
		key, ok := token.(string)
		if !ok {
			return nil, errors.New("kernel result member is not a string")
		}
		if _, duplicate := got[key]; duplicate {
			return nil, fmt.Errorf("kernel result field %q is duplicated", key)
		}
		if !want[key] {
			return nil, fmt.Errorf("kernel result field %q is unknown", key)
		}
		var value json.RawMessage
		if err := dec.Decode(&value); err != nil {
			return nil, err
		}
		got[key] = value
	}
	if _, err := dec.Token(); err != nil {
		return nil, err
	}
	var trailing any
	if err := dec.Decode(&trailing); err != io.EOF {
		if err == nil {
			return nil, errors.New("trailing kernel result")
		}
		return nil, err
	}
	if len(got) != len(want) {
		return nil, errors.New("kernel result field is missing")
	}
	return got, nil
}

func strictRunningPlanResult(raw json.RawMessage) (CaretakerRunningPlanResult, error) {
	var head struct {
		Decision string `json:"decision"`
	}
	if err := json.Unmarshal(raw, &head); err != nil {
		return CaretakerRunningPlanResult{}, err
	}
	if head.Decision == "refused" {
		return strictResult[CaretakerRunningPlanResult](raw, []string{"decision", "error_code"})
	}
	return strictResult[CaretakerRunningPlanResult](raw, []string{"decision"})
}

type CaretakerLaunchParams struct {
	Role                    string                            `json:"role"`
	Identity                journal.CaretakerIdentity         `json:"identity"`
	GrantIdentity           journal.CaretakerIdentity         `json:"grant_identity"`
	Key                     string                            `json:"key"`
	InitiativeID            string                            `json:"initiative_id"`
	ItemKey                 string                            `json:"item_key"`
	PlanDigest              string                            `json:"plan_digest"`
	OperationID             string                            `json:"operation_id"`
	GraphRevision           int64                             `json:"graph_revision"`
	ApprovedAreas           []string                          `json:"approved_areas"`
	Charter                 journal.CaretakerCharter          `json:"charter"`
	FactsReadable           bool                              `json:"facts_readable"`
	Registry                []journal.LiveCaretaker           `json:"registry"`
	ExpectedPermissionID    string                            `json:"expected_permission_id"`
	ExpectedGrantVersion    int64                             `json:"expected_grant_version"`
	SavedPermission         journal.SavedCaretakerPermission  `json:"saved_permission"`
	SavedLease              journal.SavedCaretakerLease       `json:"saved_lease"`
	Service                 journal.CaretakerServiceIsolation `json:"service"`
	CaretakerRegistrationID string                            `json:"caretaker_registration_id"`
	RequestKey              string                            `json:"request_key"`
	NowEpochS               int64                             `json:"now_epoch_s"`
}

type CaretakerReplacementParams struct {
	Enabled                      bool                                `json:"enabled"`
	ReplacementCount             int64                               `json:"replacement_count"`
	CurrentGeneration            int64                               `json:"current_generation"`
	ObservedGeneration           int64                               `json:"observed_generation"`
	Live                         bool                                `json:"live"`
	Successor                    *journal.CaretakerReplacementRecord `json:"successor"`
	HealthAction                 string                              `json:"health_action"`
	ReplacementTrigger           bool                                `json:"replacement_trigger"`
	FactsReadable                bool                                `json:"facts_readable"`
	Reconciled                   bool                                `json:"reconciled"`
	Identity                     journal.CaretakerIdentity           `json:"identity"`
	ExpectedPermissionID         string                              `json:"expected_permission_id"`
	ExpectedGrantVersion         int64                               `json:"expected_grant_version"`
	SavedPermission              journal.SavedCaretakerPermission    `json:"saved_permission"`
	SavedLease                   journal.SavedCaretakerLease         `json:"saved_lease"`
	RecordIdentity               journal.CaretakerIdentity           `json:"record_identity"`
	RequestedIdentity            journal.CaretakerIdentity           `json:"requested_identity"`
	InitiativeID                 string                              `json:"initiative_id"`
	ItemKey                      string                              `json:"item_key"`
	PlanDigest                   string                              `json:"plan_digest"`
	OperationID                  string                              `json:"operation_id"`
	GraphRevision                int64                               `json:"graph_revision"`
	ApprovedAreas                []string                            `json:"approved_areas"`
	CharterKey                   string                              `json:"charter_key"`
	RequestKey                   string                              `json:"request_key"`
	SourceEvent                  string                              `json:"source_event"`
	RuntimeIdentity              string                              `json:"runtime_identity"`
	CurrentRegistrationID        string                              `json:"current_registration_id"`
	ReplacedRegistrationIDs      []string                            `json:"replaced_registration_ids"`
	CaretakerRegistrationHistory []string                            `json:"caretaker_registration_history"`
	Service                      journal.CaretakerServiceIsolation   `json:"service"`
	NowEpochS                    int64                               `json:"now_epoch_s"`
}

type CaretakerLifecycleParams struct {
	Role       string   `json:"role"`
	KeyResults []string `json:"key_results"`
}

type CaretakerProgressParams struct {
	FactsReadable       bool                            `json:"facts_readable"`
	Identity            journal.CaretakerIdentity       `json:"identity"`
	SavedIdentity       journal.CaretakerIdentity       `json:"saved_identity"`
	InitiativeID        string                          `json:"initiative_id"`
	RequiredItemKeys    []string                        `json:"required_item_keys"`
	OwnedItemResults    []journal.CaretakerProgressItem `json:"owned_item_results"`
	PlanDigest          string                          `json:"plan_digest"`
	RequestedPlanDigest string                          `json:"requested_plan_digest"`
	OperationID         string                          `json:"operation_id"`
	WorkID              string                          `json:"work_id"`
	SavedProgress       *journal.SavedCaretakerProgress `json:"saved_progress"`
	RequestKey          string                          `json:"request_key"`
}

func (c *Client) caretakerCall(ctx context.Context, method string, params any) (json.RawMessage, error) {
	b, err := json.Marshal(params)
	if err != nil {
		return nil, err
	}
	return c.Call(ctx, method, b)
}
func (c *Client) CaretakerLaunch(ctx context.Context, params CaretakerLaunchParams) (CaretakerLaunchResult, error) {
	r, err := c.caretakerCall(ctx, "exec.caretaker_launch_step", params)
	if err != nil {
		return CaretakerLaunchResult{}, err
	}
	out, err := strictResult[CaretakerLaunchResult](r, []string{"decision", "generation", "registration_id", "status", "error_code"})
	if err != nil {
		return CaretakerLaunchResult{}, err
	}
	var expectedGeneration int64 = 1
	for _, row := range params.Registry {
		if row.Identity == params.Identity && row.InitiativeID == params.InitiativeID && row.ItemKey == params.ItemKey && row.GraphRevision == params.GraphRevision && row.Generation >= expectedGeneration {
			expectedGeneration = row.Generation + 1
		}
	}
	if out.Decision == "launched" && (out.RegistrationID != params.CaretakerRegistrationID || out.Generation != expectedGeneration || out.Status != "live") {
		return CaretakerLaunchResult{}, errors.New("kernel launch echo does not match exact input")
	}
	if out.Decision == "replayed" {
		matched := false
		for _, row := range params.Registry {
			if row.Identity == params.Identity && row.RequestKey == params.RequestKey && row.RegistrationID == out.RegistrationID && row.Generation == out.Generation && row.Status == out.Status {
				matched = true
			}
		}
		if !matched || out.RegistrationID != params.CaretakerRegistrationID {
			return CaretakerLaunchResult{}, errors.New("kernel launch replay does not match exact registry")
		}
	}
	return out, nil
}
func (c *Client) CaretakerLifecycle(ctx context.Context, params CaretakerLifecycleParams) (CaretakerLifecycleResult, error) {
	r, err := c.caretakerCall(ctx, "exec.caretaker_lifecycle_step", params)
	if err != nil {
		return CaretakerLifecycleResult{}, err
	}
	return strictResult[CaretakerLifecycleResult](r, []string{"decision"})
}
func (c *Client) caretakerHealth(ctx context.Context, params any) (CaretakerHealthResult, error) {
	r, err := c.caretakerCall(ctx, "exec.caretaker_health_step", params)
	if err != nil {
		return CaretakerHealthResult{}, err
	}
	return strictResult[CaretakerHealthResult](r, []string{"action", "reason"})
}
func (c *Client) caretakerScopedHealth(ctx context.Context, params any) (CaretakerScopedHealthResult, error) {
	r, err := c.caretakerCall(ctx, "exec.caretaker_scoped_health_step", params)
	if err != nil {
		return CaretakerScopedHealthResult{}, err
	}
	return strictResult[CaretakerScopedHealthResult](r, []string{"decision", "tenant", "environment", "action", "error_code"})
}
func (c *Client) CaretakerReplacement(ctx context.Context, params CaretakerReplacementParams) (CaretakerReplacementResult, error) {
	r, err := c.caretakerCall(ctx, "exec.caretaker_replacement_step", params)
	if err != nil {
		return CaretakerReplacementResult{}, err
	}
	out, err := strictResult[CaretakerReplacementResult](r, []string{"decision", "source_event", "generation", "count", "tenant", "environment", "repo", "charter_key", "registration_id", "error_code"})
	if err != nil {
		return CaretakerReplacementResult{}, err
	}
	if out.Decision == "spawn" && (out.SourceEvent != params.SourceEvent || out.Generation != params.CurrentGeneration+1 || out.Count != params.ReplacementCount+1 || out.Tenant != params.Identity.Tenant || out.Environment != params.Identity.Environment || out.Repo != params.Identity.Repo || out.CharterKey != params.CharterKey || out.RegistrationID != params.RuntimeIdentity) {
		return CaretakerReplacementResult{}, errors.New("kernel replacement echo does not match exact input")
	}
	if out.Decision == "replayed" {
		if params.Successor == nil || out.RegistrationID != params.Successor.RegistrationID || out.Generation != params.Successor.SuccessorGeneration || out.Count != params.Successor.ReplacementCount {
			return CaretakerReplacementResult{}, errors.New("kernel replacement replay does not match exact successor")
		}
	}
	return out, nil
}
func (c *Client) caretakerFence(ctx context.Context, params any) (CaretakerFenceResult, error) {
	r, err := c.caretakerCall(ctx, "exec.caretaker_generation_fence", params)
	if err != nil {
		return CaretakerFenceResult{}, err
	}
	return strictResult[CaretakerFenceResult](r, []string{"decision", "generation", "error_code"})
}
func (c *Client) caretakerIsolation(ctx context.Context, params any) (CaretakerIsolationResult, error) {
	r, err := c.caretakerCall(ctx, "exec.caretaker_environment_isolation", params)
	if err != nil {
		return CaretakerIsolationResult{}, err
	}
	return strictResult[CaretakerIsolationResult](r, []string{"decision", "key", "error_code"})
}
func (c *Client) CaretakerProgress(ctx context.Context, params CaretakerProgressParams) (CaretakerProgressResult, error) {
	r, err := c.caretakerCall(ctx, "exec.initiative_progress_step", params)
	if err != nil {
		return CaretakerProgressResult{}, err
	}
	return strictResult[CaretakerProgressResult](r, []string{"decision", "error_code"})
}
func (c *Client) caretakerVisibleDuty(ctx context.Context, params any) (CaretakerDutyResult, error) {
	r, err := c.caretakerCall(ctx, "exec.visible_duty_step", params)
	if err != nil {
		return CaretakerDutyResult{}, err
	}
	return strictResult[CaretakerDutyResult](r, []string{"decision"})
}
func (c *Client) caretakerRunningPlan(ctx context.Context, params any) (CaretakerRunningPlanResult, error) {
	r, err := c.caretakerCall(ctx, "exec.running_plan_step", params)
	if err != nil {
		return CaretakerRunningPlanResult{}, err
	}
	return strictRunningPlanResult(r)
}
