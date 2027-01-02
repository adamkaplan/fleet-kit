package service

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"time"

	"example.com/acme-org/fleet-kit/governance/internal/journal"
	"example.com/acme-org/fleet-kit/governance/internal/kernel"
)

// CaretakerService is the I/O shell for Caretaker decisions. Every admission,
// refusal, classification and generation transition is returned by Lean.
type CaretakerService struct {
	store     *journal.Store
	kernel    *kernel.Client
	now       func() time.Time
	namespace string
	random    func([]byte) (int, error)
}

func NewCaretakerService(kernelClient *kernel.Client, store *journal.Store, namespace string) (*CaretakerService, error) {
	if kernelClient == nil || store == nil || namespace == "" {
		return nil, errors.New("caretaker service requires kernel, store and namespace")
	}
	return &CaretakerService{store: store, kernel: kernelClient, namespace: namespace, now: time.Now, random: rand.Read}, nil
}
func (s *CaretakerService) SetClockForTest(f func() time.Time) { s.now = f }

// LaunchRequest is untrusted transport content. Permission, lease, service,
// registry and runtime identity are read from durable storage, never seeded here.
type LaunchRequest struct {
	Role             string                    `json:"role"`
	Identity         journal.CaretakerIdentity `json:"identity"`
	Key              string                    `json:"key"`
	InitiativeID     string                    `json:"initiative_id"`
	ItemKey          string                    `json:"item_key"`
	PlanDigest       string                    `json:"plan_digest"`
	OperationID      string                    `json:"operation_id"`
	GraphRevision    int64                     `json:"graph_revision"`
	ApprovedAreas    []string                  `json:"approved_areas"`
	Charter          journal.CaretakerCharter  `json:"charter"`
	PermissionID     string                    `json:"permission_id"`
	GrantVersion     int64                     `json:"grant_version"`
	ServiceID        string                    `json:"service_id"`
	RequestKey       string                    `json:"request_key"`
	ActorOperationID string                    `json:"-"`
}

func (s *CaretakerService) Launch(ctx context.Context, req LaunchRequest) (kernel.CaretakerLaunchResult, error) {
	permission, err := s.store.ReadCaretakerPermission(ctx, req.PermissionID)
	if errors.Is(err, journal.ErrCaretakerFactMissing) {
		permission = journal.SavedCaretakerPermission{Readable: true, Present: false, PermissionID: req.PermissionID}
	} else if err != nil {
		return kernel.CaretakerLaunchResult{}, s.dutyError(ctx, req.ActorOperationID, req.OperationID, "permission_fact_unreadable", req.RequestKey, err)
	}
	service, err := s.store.ReadCaretakerService(ctx, req.ServiceID)
	if errors.Is(err, journal.ErrCaretakerFactMissing) || err != nil {
		return kernel.CaretakerLaunchResult{}, s.dutyError(ctx, req.ActorOperationID, req.OperationID, "service_fact_unreadable", req.RequestKey, err)
	}
	lease, err := s.store.ReadCaretakerLease(ctx, req.Identity)
	if errors.Is(err, journal.ErrCaretakerFactMissing) {
		lease = journal.SavedCaretakerLease{Readable: true, Present: false, Identity: req.Identity}
	} else if err != nil {
		return kernel.CaretakerLaunchResult{}, s.dutyError(ctx, req.ActorOperationID, req.OperationID, "lease_unreadable", req.RequestKey, err)
	}
	registry, err := s.store.CaretakerRegistry(ctx)
	if err != nil {
		return kernel.CaretakerLaunchResult{}, s.dutyError(ctx, req.ActorOperationID, req.OperationID, "registry_unreadable", req.RequestKey, err)
	}
	requestDigest, err := requestContentDigest(req)
	if err != nil {
		return kernel.CaretakerLaunchResult{}, err
	}
	registration, err := s.store.ReadCaretakerRuntime(ctx, req.RequestKey, requestDigest, req.Identity)
	if errors.Is(err, journal.ErrCaretakerFactMissing) {
		history, historyErr := s.store.CaretakerRegistrationHistory(ctx)
		if historyErr != nil {
			return kernel.CaretakerLaunchResult{}, s.dutyError(ctx, req.ActorOperationID, req.OperationID, "runtime_registration_unreadable", req.RequestKey, historyErr)
		}
		candidate, allocateErr := s.newFreshRuntimeID(service.RegistrationID, history)
		if allocateErr == nil {
			registration, err = s.store.SaveCaretakerRuntime(ctx, candidate, req.RequestKey, requestDigest, req.Identity)
		} else {
			err = allocateErr
		}
	}
	if err != nil {
		return kernel.CaretakerLaunchResult{}, s.dutyError(ctx, req.ActorOperationID, req.OperationID, "runtime_registration_unreadable", req.RequestKey, err)
	}
	params := map[string]any{
		"role": req.Role, "identity": req.Identity, "grant_identity": permission.Identity, "key": req.Key,
		"initiative_id": req.InitiativeID, "item_key": req.ItemKey, "plan_digest": req.PlanDigest,
		"operation_id": req.OperationID, "graph_revision": req.GraphRevision, "approved_areas": req.ApprovedAreas,
		"charter": req.Charter, "facts_readable": true, "registry": registry,
		"expected_permission_id": req.PermissionID, "expected_grant_version": req.GrantVersion,
		"saved_permission": permission, "saved_lease": lease, "service": service,
		"caretaker_registration_id": registration, "request_key": req.RequestKey, "now_epoch_s": s.now().Unix(),
	}
	out, err := s.kernel.CaretakerLaunch(ctx, params)
	if err != nil {
		return out, s.dutyError(ctx, req.ActorOperationID, req.OperationID, "kernel_unavailable", req.RequestKey, err)
	}
	if out.ErrorCode != "" || out.Decision == "refused" {
		return out, s.openNamedDuty(ctx, req.ActorOperationID, req.OperationID, out.ErrorCode, req.RequestKey)
	}
	if out.Decision == "replayed" {
		return out, nil
	}
	if out.Decision != "launched" {
		return out, s.openNamedDuty(ctx, req.ActorOperationID, req.OperationID, "kernel_result_unknown", req.RequestKey)
	}
	live := journal.LiveCaretaker{Role: req.Role, Identity: req.Identity, InitiativeID: req.InitiativeID, ItemKey: req.ItemKey, PlanDigest: req.PlanDigest, OperationID: req.OperationID, GraphRevision: req.GraphRevision, ApprovedAreas: req.ApprovedAreas, Charter: req.Charter, PermissionID: req.PermissionID, GrantVersion: req.GrantVersion, ServiceID: service.ServiceID, ServiceRegistrationID: service.RegistrationID, HolderID: service.HolderID, Endpoint: service.Endpoint, Repository: service.Repository, LandingDestination: service.LandingDestination, QueueName: service.QueueName, BlobNamespace: service.BlobNamespace, SupervisorID: service.SupervisorID, CharterID: service.CharterID, EpicID: service.EpicID, ChildLanding: service.ChildLanding, RegistrationID: out.RegistrationID, Generation: out.Generation, Status: out.Status, RequestKey: req.RequestKey}
	if err := s.store.SaveCaretakerLaunch(ctx, live); err != nil {
		return out, s.dutyError(ctx, req.ActorOperationID, req.OperationID, "launch_save_unreadable", req.RequestKey, err)
	}
	return out, nil
}

// ReplacementRequest names saved current coordinates; the registry row,
// authority, lease, histories and successor are all fetched from storage.
type ReplacementRequest struct {
	Enabled               bool                      `json:"enabled"`
	CurrentRegistrationID string                    `json:"current_registration_id"`
	HealthAction          string                    `json:"health_action"`
	ReplacementTrigger    bool                      `json:"replacement_trigger"`
	Reconciled            bool                      `json:"reconciled"`
	RequestIdentity       journal.CaretakerIdentity `json:"request_identity"`
	RequestKey            string                    `json:"request_key"`
	SourceEvent           string                    `json:"source_event"`
	ActorOperationID      string                    `json:"-"`
}

func (s *CaretakerService) Replacement(ctx context.Context, req ReplacementRequest) (kernel.CaretakerReplacementResult, error) {
	registry, err := s.store.CaretakerRegistry(ctx)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, req.ActorOperationID, "", "replacement_facts_unreadable", req.RequestKey, err)
	}
	var current *journal.LiveCaretaker
	for i := range registry {
		if registry[i].RegistrationID == req.CurrentRegistrationID {
			current = &registry[i]
			break
		}
	}
	if current == nil {
		return kernel.CaretakerReplacementResult{}, s.openNamedDuty(ctx, req.ActorOperationID, "", "stale_caretaker_generation", req.RequestKey)
	}
	permission, err := s.store.ReadCaretakerPermission(ctx, current.PermissionID)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, req.ActorOperationID, current.OperationID, "replacement_not_granted", req.RequestKey, err)
	}
	service, err := s.store.ReadCaretakerService(ctx, current.ServiceID)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, req.ActorOperationID, current.OperationID, "service_fact_unreadable", req.RequestKey, err)
	}
	lease, err := s.store.ReadCaretakerLease(ctx, current.Identity)
	if errors.Is(err, journal.ErrCaretakerFactMissing) {
		lease = journal.SavedCaretakerLease{Readable: true, Present: false, Identity: current.Identity}
	} else if err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, req.ActorOperationID, current.OperationID, "lease_unreadable", req.RequestKey, err)
	}
	replacementCount, err := s.store.CaretakerReplacementCount(ctx, current.Identity, current.InitiativeID, current.ItemKey, current.GraphRevision)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, req.ActorOperationID, current.OperationID, "replacement_facts_unreadable", req.RequestKey, err)
	}
	successor, err := s.store.CaretakerReplacement(ctx, req.RequestKey, current.Identity, current.InitiativeID, current.ItemKey, current.GraphRevision, current.Generation)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, req.ActorOperationID, current.OperationID, "replacement_facts_unreadable", req.RequestKey, err)
	}
	replaced, err := s.store.CaretakerReplacedRegistrations(ctx)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, err
	}
	history, err := s.store.CaretakerRegistrationHistory(ctx)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, err
	}
	digest, err := requestContentDigest(req)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, err
	}
	runtimeID, err := s.store.ReadCaretakerRuntime(ctx, req.RequestKey, digest, current.Identity)
	if errors.Is(err, journal.ErrCaretakerFactMissing) {
		runtimeID, err = s.newFreshRuntimeID(service.RegistrationID, history)
		if err == nil {
			runtimeID, err = s.store.SaveCaretakerRuntime(ctx, runtimeID, req.RequestKey, digest, current.Identity)
		}
	}
	if err != nil {
		return kernel.CaretakerReplacementResult{}, err
	}
	params := map[string]any{"enabled": req.Enabled, "replacement_count": replacementCount, "current_generation": current.Generation, "observed_generation": current.Generation, "live": current.Status == "live", "successor": successor, "health_action": req.HealthAction, "replacement_trigger": req.ReplacementTrigger, "facts_readable": true, "reconciled": req.Reconciled, "identity": current.Identity, "expected_permission_id": current.PermissionID, "expected_grant_version": current.GrantVersion, "saved_permission": permission, "saved_lease": lease, "record_identity": current.Identity, "requested_identity": req.RequestIdentity, "initiative_id": current.InitiativeID, "item_key": current.ItemKey, "plan_digest": current.PlanDigest, "operation_id": current.OperationID, "graph_revision": current.GraphRevision, "approved_areas": current.ApprovedAreas, "charter_key": current.CharterID, "request_key": req.RequestKey, "source_event": req.SourceEvent, "runtime_identity": runtimeID, "current_registration_id": current.RegistrationID, "replaced_registration_ids": replaced, "caretaker_registration_history": history, "service": service, "now_epoch_s": s.now().Unix()}
	out, err := s.kernel.CaretakerReplacement(ctx, params)
	if err != nil {
		return out, err
	}
	if out.Decision == "refused" {
		return out, s.openNamedDuty(ctx, req.ActorOperationID, current.OperationID, out.ErrorCode, req.RequestKey)
	}
	if out.Decision == "replayed" {
		return out, nil
	}
	if out.Decision != "spawn" {
		return out, s.openNamedDuty(ctx, req.ActorOperationID, current.OperationID, "kernel_result_unknown", req.RequestKey)
	}
	next := journal.CaretakerReplacementRecord{RequestKey: req.RequestKey, SourceEvent: out.SourceEvent, CurrentGeneration: current.Generation, SuccessorGeneration: out.Generation, Identity: current.Identity, InitiativeID: current.InitiativeID, ItemKey: current.ItemKey, PlanDigest: current.PlanDigest, OperationID: current.OperationID, GraphRevision: current.GraphRevision, CharterKey: out.CharterKey, ApprovedAreas: current.ApprovedAreas, PermissionID: current.PermissionID, GrantVersion: current.GrantVersion, ServiceID: current.ServiceID, ServiceRegistrationID: current.ServiceRegistrationID, HolderID: service.HolderID, Endpoint: current.Endpoint, Repository: current.Repository, LandingDestination: current.LandingDestination, QueueName: current.QueueName, BlobNamespace: current.BlobNamespace, SupervisorID: current.SupervisorID, CharterID: current.CharterID, EpicID: current.EpicID, ChildLanding: current.ChildLanding, RegistrationID: out.RegistrationID, ReplacementCount: out.Count}
	successorLive := *current
	successorLive.RegistrationID = out.RegistrationID
	successorLive.Generation = out.Generation
	successorLive.Status = "live"
	successorLive.RequestKey = req.RequestKey
	successorLive.ServiceRegistrationID = service.RegistrationID
	successorLive.HolderID = service.HolderID
	successorLive.CharterID = out.CharterKey
	if err := s.store.SaveCaretakerReplacementEffect(ctx, next, current.RegistrationID, successorLive); err != nil {
		return out, err
	}
	return out, nil
}

// The remaining wrappers intentionally accept exact method params and add no
// classification in Go.
func (s *CaretakerService) Lifecycle(ctx context.Context, p any) (kernel.CaretakerLifecycleResult, error) {
	return s.kernel.CaretakerLifecycle(ctx, p)
}
func (s *CaretakerService) Health(ctx context.Context, p any) (kernel.CaretakerHealthResult, error) {
	return s.kernel.CaretakerHealth(ctx, p)
}
func (s *CaretakerService) ScopedHealth(ctx context.Context, p any) (kernel.CaretakerScopedHealthResult, error) {
	return s.kernel.CaretakerScopedHealth(ctx, p)
}
func (s *CaretakerService) Fence(ctx context.Context, p any) (kernel.CaretakerFenceResult, error) {
	return s.kernel.CaretakerFence(ctx, p)
}
func (s *CaretakerService) Isolation(ctx context.Context, p any) (kernel.CaretakerIsolationResult, error) {
	return s.kernel.CaretakerIsolation(ctx, p)
}
func (s *CaretakerService) Progress(ctx context.Context, p any) (kernel.CaretakerProgressResult, error) {
	return s.kernel.CaretakerProgress(ctx, p)
}

type InitiativeProgressRequest struct {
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
	RequestKey          string                          `json:"request_key"`
}

func (s *CaretakerService) ApplyInitiativeProgress(ctx context.Context, req InitiativeProgressRequest) (kernel.CaretakerProgressResult, error) {
	saved, err := s.store.ReadCaretakerProgress(ctx, req.Identity, req.RequestKey)
	if err != nil {
		return kernel.CaretakerProgressResult{}, err
	}
	params := map[string]any{"facts_readable": req.FactsReadable, "identity": req.Identity, "saved_identity": req.SavedIdentity, "initiative_id": req.InitiativeID, "required_item_keys": req.RequiredItemKeys, "owned_item_results": req.OwnedItemResults, "plan_digest": req.PlanDigest, "requested_plan_digest": req.RequestedPlanDigest, "operation_id": req.OperationID, "work_id": req.WorkID, "saved_progress": saved, "request_key": req.RequestKey}
	out, err := s.kernel.CaretakerProgress(ctx, params)
	if err != nil {
		return out, err
	}
	if out.Decision == "advance" {
		record := journal.SavedCaretakerProgress{RequestKey: req.RequestKey, Identity: req.Identity, InitiativeID: req.InitiativeID, PlanDigest: req.PlanDigest, OperationID: req.OperationID, WorkID: req.WorkID, RequiredItemKeys: req.RequiredItemKeys, OwnedItemResults: req.OwnedItemResults}
		if err := s.store.SaveCaretakerProgress(ctx, record); err != nil {
			return out, err
		}
	}
	return out, nil
}
func (s *CaretakerService) VisibleDuty(ctx context.Context, p any) (kernel.CaretakerDutyResult, error) {
	return s.kernel.CaretakerVisibleDuty(ctx, p)
}

type VisibleDutyRequest struct {
	Fact              string `json:"fact"`
	DutyID            string `json:"duty_id"`
	PreviouslyVisible bool   `json:"previously_visible"`
	AggregateID       string `json:"aggregate_id"`
	OperationID       string `json:"operation_id"`
	Kind              string `json:"kind"`
	StableKey         string `json:"stable_key"`
}

func (s *CaretakerService) ApplyVisibleDuty(ctx context.Context, req VisibleDutyRequest) (kernel.CaretakerDutyResult, error) {
	out, err := s.kernel.CaretakerVisibleDuty(ctx, map[string]any{"fact": req.Fact, "duty_id": req.DutyID, "previously_visible": req.PreviouslyVisible})
	if err != nil {
		return out, err
	}
	switch out.Decision {
	case "open":
		return out, s.store.SaveVisibleDuty(ctx, req.AggregateID, journal.Duty{DutyID: req.DutyID, OperationID: req.OperationID, Kind: req.Kind, Owner: "governance-service", StableKey: req.StableKey, AvailableAt: s.now()})
	case "keep":
		return out, nil
	case "close":
		return out, s.store.CloseDuty(ctx, req.DutyID)
	default:
		return out, codeError("visible_duty_refused")
	}
}
func (s *CaretakerService) RunningPlan(ctx context.Context, p any) (kernel.CaretakerRunningPlanResult, error) {
	return s.kernel.CaretakerRunningPlan(ctx, p)
}

func (s *CaretakerService) newFreshRuntimeID(serviceRegistration string, history []string) (string, error) {
	used := make(map[string]bool, len(history)+1)
	used[serviceRegistration] = true
	for _, registration := range history {
		used[registration] = true
	}
	for attempt := 0; attempt < 32; attempt++ {
		var b [16]byte
		if _, err := s.random(b[:]); err != nil {
			return "", err
		}
		registration := "caretaker-" + hex.EncodeToString(b[:])
		if !used[registration] {
			return registration, nil
		}
	}
	return "", errors.New("fresh caretaker runtime ID allocation exhausted")
}
func requestContentDigest(v any) (string, error) {
	raw, err := json.Marshal(v)
	if err != nil {
		return "", err
	}
	sum := sha256.Sum256(raw)
	return hex.EncodeToString(sum[:]), nil
}
func (s *CaretakerService) dutyError(ctx context.Context, operationID, fallback, kind, stable string, cause error) error {
	if operationID == "" {
		operationID = fallback
	}
	if stable == "" {
		stable = kind
	}
	return errors.Join(cause, s.openNamedDuty(ctx, operationID, fallback, kind, stable))
}
func (s *CaretakerService) openNamedDuty(ctx context.Context, operationID, fallback, kind, stable string) error {
	if operationID == "" {
		operationID = fallback
	}
	if stable == "" {
		stable = kind
	}
	if kind == "" {
		kind = "governance_unknown"
	}
	aggregate := s.namespace + "::caretaker-duty::" + stable
	d := journal.Duty{DutyID: aggregate + "::visible", OperationID: operationID, Kind: kind, Owner: "governance-service", StableKey: stable, AvailableAt: s.now()}
	if err := s.store.SaveVisibleDuty(ctx, aggregate, d); err != nil {
		return err
	}
	if operationID == "" {
		return codeError(kind)
	}
	return codeError(kind)
}
