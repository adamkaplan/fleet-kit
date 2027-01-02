package kernel

import (
	"context"
	"encoding/json"
	"errors"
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
	var object map[string]json.RawMessage
	if err := json.Unmarshal(raw, &object); err != nil {
		return got, err
	}
	if len(object) != len(keys) {
		return got, errors.New("kernel result shape is not exact")
	}
	for _, key := range keys {
		if _, ok := object[key]; !ok {
			return got, errors.New("kernel result field is missing")
		}
	}
	dec := json.NewDecoder(bytesReader(raw))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&got); err != nil {
		return got, err
	}
	var extra any
	if err := dec.Decode(&extra); err != io.EOF {
		if err == nil {
			return got, errors.New("trailing kernel result")
		}
		return got, err
	}
	return got, nil
}

type rawReader struct {
	b []byte
	i int
}

func bytesReader(b []byte) *rawReader { return &rawReader{b: b} }
func (r *rawReader) Read(p []byte) (int, error) {
	if r.i >= len(r.b) {
		return 0, io.EOF
	}
	n := copy(p, r.b[r.i:])
	r.i += n
	return n, nil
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
