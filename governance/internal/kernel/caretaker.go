package kernel

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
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
			if v.Generation < 1 || v.Count < 1 || v.RegistrationID == "" || v.ErrorCode != "" {
				return errors.New("invalid caretaker replacement replay")
			}
		} else if v.Decision != "refused" || v.Generation != 0 || v.Count != 0 || v.RegistrationID != "" || v.ErrorCode == "" {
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

func (c *Client) caretakerCall(ctx context.Context, method string, params any) (json.RawMessage, error) {
	b, err := json.Marshal(params)
	if err != nil {
		return nil, err
	}
	return c.Call(ctx, method, b)
}
func (c *Client) CaretakerLaunch(ctx context.Context, params any) (CaretakerLaunchResult, error) {
	r, err := c.caretakerCall(ctx, "exec.caretaker_launch_step", params)
	if err != nil {
		return CaretakerLaunchResult{}, err
	}
	return strictResult[CaretakerLaunchResult](r, []string{"decision", "generation", "registration_id", "status", "error_code"})
}
func (c *Client) CaretakerLifecycle(ctx context.Context, params any) (CaretakerLifecycleResult, error) {
	r, err := c.caretakerCall(ctx, "exec.caretaker_lifecycle_step", params)
	if err != nil {
		return CaretakerLifecycleResult{}, err
	}
	return strictResult[CaretakerLifecycleResult](r, []string{"decision"})
}
func (c *Client) CaretakerHealth(ctx context.Context, params any) (CaretakerHealthResult, error) {
	r, err := c.caretakerCall(ctx, "exec.caretaker_health_step", params)
	if err != nil {
		return CaretakerHealthResult{}, err
	}
	return strictResult[CaretakerHealthResult](r, []string{"action", "reason"})
}
func (c *Client) CaretakerScopedHealth(ctx context.Context, params any) (CaretakerScopedHealthResult, error) {
	r, err := c.caretakerCall(ctx, "exec.caretaker_scoped_health_step", params)
	if err != nil {
		return CaretakerScopedHealthResult{}, err
	}
	return strictResult[CaretakerScopedHealthResult](r, []string{"decision", "tenant", "environment", "action", "error_code"})
}
func (c *Client) CaretakerReplacement(ctx context.Context, params any) (CaretakerReplacementResult, error) {
	r, err := c.caretakerCall(ctx, "exec.caretaker_replacement_step", params)
	if err != nil {
		return CaretakerReplacementResult{}, err
	}
	return strictResult[CaretakerReplacementResult](r, []string{"decision", "source_event", "generation", "count", "tenant", "environment", "repo", "charter_key", "registration_id", "error_code"})
}
func (c *Client) CaretakerFence(ctx context.Context, params any) (CaretakerFenceResult, error) {
	r, err := c.caretakerCall(ctx, "exec.caretaker_generation_fence", params)
	if err != nil {
		return CaretakerFenceResult{}, err
	}
	return strictResult[CaretakerFenceResult](r, []string{"decision", "generation", "error_code"})
}
func (c *Client) CaretakerIsolation(ctx context.Context, params any) (CaretakerIsolationResult, error) {
	r, err := c.caretakerCall(ctx, "exec.caretaker_environment_isolation", params)
	if err != nil {
		return CaretakerIsolationResult{}, err
	}
	return strictResult[CaretakerIsolationResult](r, []string{"decision", "key", "error_code"})
}
func (c *Client) CaretakerProgress(ctx context.Context, params any) (CaretakerProgressResult, error) {
	r, err := c.caretakerCall(ctx, "exec.initiative_progress_step", params)
	if err != nil {
		return CaretakerProgressResult{}, err
	}
	return strictResult[CaretakerProgressResult](r, []string{"decision", "error_code"})
}
func (c *Client) CaretakerVisibleDuty(ctx context.Context, params any) (CaretakerDutyResult, error) {
	r, err := c.caretakerCall(ctx, "exec.visible_duty_step", params)
	if err != nil {
		return CaretakerDutyResult{}, err
	}
	return strictResult[CaretakerDutyResult](r, []string{"decision"})
}
func (c *Client) CaretakerRunningPlan(ctx context.Context, params any) (CaretakerRunningPlanResult, error) {
	r, err := c.caretakerCall(ctx, "exec.running_plan_step", params)
	if err != nil {
		return CaretakerRunningPlanResult{}, err
	}
	return strictRunningPlanResult(r)
}
