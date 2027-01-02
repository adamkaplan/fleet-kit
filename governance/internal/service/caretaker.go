package service

import (
	"bytes"
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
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
	if err := validateBoundedLaunch(req); err != nil {
		return kernel.CaretakerLaunchResult{}, err
	}
	req.Identity.Namespace = s.namespace
	permission, err := s.store.ReadCaretakerPermission(ctx, s.namespace, req.PermissionID)
	if errors.Is(err, journal.ErrCaretakerFactMissing) {
		return kernel.CaretakerLaunchResult{}, s.openNamedDuty(ctx, "", "", "caretaker_actor_unauthorized", req.RequestKey)
	} else if err != nil {
		return kernel.CaretakerLaunchResult{}, s.dutyError(ctx, "", "", "permission_fact_unreadable", req.RequestKey, err)
	}
	service, err := s.store.ReadCaretakerService(ctx, s.namespace, req.ServiceID)
	if err != nil {
		return kernel.CaretakerLaunchResult{}, s.dutyError(ctx, permission.OperationID, permission.OperationID, "service_fact_unreadable", req.RequestKey, err)
	}
	lease, err := s.store.ReadCaretakerLease(ctx, req.Identity)
	if err != nil {
		return kernel.CaretakerLaunchResult{}, s.dutyError(ctx, permission.OperationID, permission.OperationID, "lease_unreadable", req.RequestKey, err)
	}
	claim, err := s.store.ActiveClaim(ctx, req.ItemKey)
	if err != nil {
		return kernel.CaretakerLaunchResult{}, s.dutyError(ctx, permission.OperationID, permission.OperationID, "caretaker_actor_unauthorized", req.RequestKey, err)
	}
	if err := s.bindExactActor(req.ActorOperationID, req.OperationID, permission, req.Identity, req.ItemKey, req.PlanDigest, req.GraphRevision, claim, service, lease); err != nil {
		return kernel.CaretakerLaunchResult{}, s.dutyError(ctx, permission.OperationID, permission.OperationID, "caretaker_actor_unauthorized", req.RequestKey, err)
	}
	registry, err := s.store.CaretakerRegistryForNamespace(ctx, s.namespace)
	if err != nil {
		return kernel.CaretakerLaunchResult{}, s.dutyError(ctx, permission.OperationID, req.OperationID, "registry_unreadable", req.RequestKey, err)
	}
	registryRevision, err := s.store.CaretakerRegistryRevisionForNamespace(ctx, s.namespace)
	if err != nil {
		return kernel.CaretakerLaunchResult{}, s.dutyError(ctx, permission.OperationID, req.OperationID, "registry_unreadable", req.RequestKey, err)
	}
	requestDigest, err := requestContentDigest(req)
	if err != nil {
		return kernel.CaretakerLaunchResult{}, err
	}
	registration, err := s.store.ReadCaretakerRuntime(ctx, req.RequestKey, requestDigest, req.Identity)
	if errors.Is(err, journal.ErrCaretakerFactMissing) {
		history, historyErr := s.store.CaretakerRegistrationHistory(ctx)
		if historyErr != nil {
			return kernel.CaretakerLaunchResult{}, s.dutyError(ctx, permission.OperationID, req.OperationID, "runtime_registration_unreadable", req.RequestKey, historyErr)
		}
		registration, err = s.newFreshRuntimeID(service.RegistrationID, history)
	}
	if err != nil {
		return kernel.CaretakerLaunchResult{}, s.dutyError(ctx, permission.OperationID, req.OperationID, "runtime_registration_unreadable", req.RequestKey, err)
	}
	params := kernel.CaretakerLaunchParams{
		Role: req.Role, Identity: req.Identity, GrantIdentity: permission.Identity, Key: req.Key,
		InitiativeID: req.InitiativeID, ItemKey: req.ItemKey, PlanDigest: req.PlanDigest,
		OperationID: req.OperationID, GraphRevision: req.GraphRevision, ApprovedAreas: req.ApprovedAreas,
		Charter: req.Charter, FactsReadable: true, Registry: registry,
		ExpectedPermissionID: req.PermissionID, ExpectedGrantVersion: req.GrantVersion,
		SavedPermission: permission, SavedLease: lease, Service: service,
		CaretakerRegistrationID: registration, RequestKey: req.RequestKey, NowEpochS: s.now().Unix(),
	}
	out, err := s.kernel.CaretakerLaunch(ctx, params)
	if err != nil {
		return kernel.CaretakerLaunchResult{}, s.dutyError(ctx, permission.OperationID, req.OperationID, "kernel_unavailable", req.RequestKey, err)
	}
	if out.ErrorCode != "" || out.Decision == "refused" {
		return out, s.openNamedDuty(ctx, permission.OperationID, req.OperationID, out.ErrorCode, req.RequestKey)
	}
	if out.Decision == "replayed" {
		if err := s.closeExactDuty(ctx, req.RequestKey); err != nil {
			return kernel.CaretakerLaunchResult{}, err
		}
		return out, nil
	}
	if out.Decision != "launched" {
		return kernel.CaretakerLaunchResult{}, s.openNamedDuty(ctx, permission.OperationID, req.OperationID, "kernel_result_unknown", req.RequestKey)
	}
	live := journal.LiveCaretaker{Role: req.Role, Identity: req.Identity, InitiativeID: req.InitiativeID, ItemKey: req.ItemKey, PlanDigest: req.PlanDigest, OperationID: permission.OperationID, GraphRevision: req.GraphRevision, ApprovedAreas: req.ApprovedAreas, Charter: req.Charter, PermissionID: req.PermissionID, GrantVersion: req.GrantVersion, ServiceID: service.ServiceID, ServiceRegistrationID: service.RegistrationID, HolderID: service.HolderID, Endpoint: service.Endpoint, Repository: service.Repository, LandingDestination: service.LandingDestination, QueueName: service.QueueName, BlobNamespace: service.BlobNamespace, SupervisorID: service.SupervisorID, CharterID: service.CharterID, EpicID: service.EpicID, ChildLanding: service.ChildLanding, RegistrationID: out.RegistrationID, Generation: out.Generation, Status: out.Status, RequestKey: req.RequestKey}
	lock := requestScopeLock(s.namespace, req.Identity, req.InitiativeID, req.GraphRevision)
	if err := s.store.SaveCaretakerLaunchEffect(ctx, live, requestDigest, lock, registryRevision, permission, lease, service); err != nil {
		return kernel.CaretakerLaunchResult{}, s.dutyError(ctx, permission.OperationID, req.OperationID, "launch_save_unreadable", req.RequestKey, err)
	}
	if err := s.closeExactDuty(ctx, req.RequestKey); err != nil {
		return kernel.CaretakerLaunchResult{}, err
	}
	return out, nil
}

// ReplacementRequest names saved current coordinates; the registry row,
// authority, lease, histories and successor are all fetched from storage.
type ReplacementRequest struct {
	CurrentRegistrationID string `json:"current_registration_id"`
	ActorOperationID      string `json:"-"`
}

func (s *CaretakerService) Replacement(ctx context.Context, req ReplacementRequest) (kernel.CaretakerReplacementResult, error) {
	registry, err := s.store.CaretakerRegistryForNamespace(ctx, s.namespace)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, "", "", "replacement_facts_unreadable", req.CurrentRegistrationID, err)
	}
	registryRevision, err := s.store.CaretakerRegistryRevisionForNamespace(ctx, s.namespace)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, "", "", "replacement_facts_unreadable", req.CurrentRegistrationID, err)
	}
	current := findCaretaker(registry, req.CurrentRegistrationID)
	if current == nil {
		return kernel.CaretakerReplacementResult{}, s.openNamedDuty(ctx, "", "", "stale_caretaker_generation", req.CurrentRegistrationID)
	}
	if current.Status != "live" && current.Status != "retired" {
		return kernel.CaretakerReplacementResult{}, s.openNamedDuty(ctx, current.OperationID, current.OperationID, "stale_caretaker_generation", req.CurrentRegistrationID)
	}
	if req.ActorOperationID != current.OperationID {
		return kernel.CaretakerReplacementResult{}, s.openNamedDuty(ctx, current.OperationID, current.OperationID, "caretaker_actor_unauthorized", req.CurrentRegistrationID)
	}
	event, err := s.store.ReadCaretakerReplacementEvent(ctx, current.Identity, current.RegistrationID)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, current.OperationID, current.OperationID, "replacement_facts_unreadable", req.CurrentRegistrationID, err)
	}
	if event.Identity != current.Identity || event.Generation != current.Generation || event.RegistrationID != current.RegistrationID {
		return kernel.CaretakerReplacementResult{}, s.openNamedDuty(ctx, current.OperationID, current.OperationID, "stale_caretaker_generation", req.CurrentRegistrationID)
	}
	permission, err := s.store.ReadCaretakerPermission(ctx, s.namespace, current.PermissionID)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, current.OperationID, current.OperationID, "replacement_not_granted", event.RequestKey, err)
	}
	service, err := s.store.ReadCaretakerService(ctx, s.namespace, current.ServiceID)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, current.OperationID, current.OperationID, "service_fact_unreadable", event.RequestKey, err)
	}
	lease, err := s.store.ReadCaretakerLease(ctx, current.Identity)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, current.OperationID, current.OperationID, "lease_unreadable", event.RequestKey, err)
	}
	claim, err := s.store.ActiveClaim(ctx, current.ItemKey)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, current.OperationID, current.OperationID, "caretaker_actor_unauthorized", event.RequestKey, err)
	}
	if err := s.bindExactActor(req.ActorOperationID, current.OperationID, permission, current.Identity, current.ItemKey, current.PlanDigest, current.GraphRevision, claim, service, lease); err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, current.OperationID, current.OperationID, "caretaker_actor_unauthorized", event.RequestKey, err)
	}
	replacementCount, err := s.store.CaretakerReplacementCount(ctx, current.Identity, current.InitiativeID, current.ItemKey, current.GraphRevision)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, current.OperationID, current.OperationID, "replacement_facts_unreadable", event.RequestKey, err)
	}
	successor, err := s.store.CaretakerReplacement(ctx, event.RequestKey, current.Identity, current.InitiativeID, current.ItemKey, current.GraphRevision, current.Generation)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, current.OperationID, current.OperationID, "replacement_facts_unreadable", event.RequestKey, err)
	}
	if successor != nil {
		successor.Identity.Namespace = s.namespace
		if findCaretaker(registry, successor.RegistrationID) == nil {
			return kernel.CaretakerReplacementResult{}, s.openNamedDuty(ctx, current.OperationID, current.OperationID, "stale_caretaker_generation", event.RequestKey)
		}
	}
	replaced, err := s.store.CaretakerReplacedRegistrations(ctx)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, current.OperationID, current.OperationID, "replacement_facts_unreadable", event.RequestKey, err)
	}
	history, err := s.store.CaretakerRegistrationHistory(ctx)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, current.OperationID, current.OperationID, "replacement_facts_unreadable", event.RequestKey, err)
	}
	digest, err := requestContentDigest(event)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, err
	}
	runtimeID, err := s.store.ReadCaretakerRuntime(ctx, event.RequestKey, digest, current.Identity)
	if errors.Is(err, journal.ErrCaretakerFactMissing) {
		runtimeID, err = s.newFreshRuntimeID(service.RegistrationID, history)
	}
	if err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, current.OperationID, current.OperationID, "runtime_registration_unreadable", event.RequestKey, err)
	}
	params := kernel.CaretakerReplacementParams{Enabled: event.Enabled, ReplacementCount: replacementCount, CurrentGeneration: current.Generation, ObservedGeneration: event.Generation, Live: current.Status == "live", Successor: successor, HealthAction: event.HealthAction, ReplacementTrigger: event.ReplacementTrigger, FactsReadable: true, Reconciled: event.Reconciled, Identity: current.Identity, ExpectedPermissionID: current.PermissionID, ExpectedGrantVersion: current.GrantVersion, SavedPermission: permission, SavedLease: lease, RecordIdentity: current.Identity, RequestedIdentity: event.Identity, InitiativeID: current.InitiativeID, ItemKey: current.ItemKey, PlanDigest: current.PlanDigest, OperationID: current.OperationID, GraphRevision: current.GraphRevision, ApprovedAreas: current.ApprovedAreas, CharterKey: current.CharterID, RequestKey: event.RequestKey, SourceEvent: event.SourceEvent, RuntimeIdentity: runtimeID, CurrentRegistrationID: current.RegistrationID, ReplacedRegistrationIDs: replaced, CaretakerRegistrationHistory: history, Service: service, NowEpochS: s.now().Unix()}
	out, err := s.kernel.CaretakerReplacement(ctx, params)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, current.OperationID, current.OperationID, "kernel_unavailable", event.RequestKey, err)
	}
	if out.Decision == "refused" {
		return out, s.openNamedDuty(ctx, current.OperationID, current.OperationID, out.ErrorCode, event.RequestKey)
	}
	if out.Decision == "replayed" {
		if err := s.closeExactDuty(ctx, event.RequestKey); err != nil {
			return kernel.CaretakerReplacementResult{}, err
		}
		return out, nil
	}
	if out.Decision != "spawn" {
		return kernel.CaretakerReplacementResult{}, s.openNamedDuty(ctx, current.OperationID, current.OperationID, "kernel_result_unknown", event.RequestKey)
	}
	if service.Identity != current.Identity || service.ServiceID != current.ServiceID {
		return kernel.CaretakerReplacementResult{}, s.openNamedDuty(ctx, current.OperationID, current.OperationID, "caretaker_actor_unauthorized", event.RequestKey)
	}
	next := journal.CaretakerReplacementRecord{RequestKey: event.RequestKey, SourceEvent: out.SourceEvent, CurrentGeneration: current.Generation, SuccessorGeneration: out.Generation, Identity: current.Identity, InitiativeID: current.InitiativeID, ItemKey: current.ItemKey, PlanDigest: current.PlanDigest, OperationID: current.OperationID, GraphRevision: current.GraphRevision, CharterKey: out.CharterKey, ApprovedAreas: current.ApprovedAreas, PermissionID: current.PermissionID, GrantVersion: current.GrantVersion, ServiceID: service.ServiceID, ServiceRegistrationID: service.RegistrationID, HolderID: service.HolderID, Endpoint: service.Endpoint, Repository: service.Repository, LandingDestination: service.LandingDestination, QueueName: service.QueueName, BlobNamespace: service.BlobNamespace, SupervisorID: service.SupervisorID, CharterID: service.CharterID, EpicID: service.EpicID, ChildLanding: service.ChildLanding, RegistrationID: out.RegistrationID, ReplacementCount: out.Count}
	successorLive := *current
	successorLive.RegistrationID = out.RegistrationID
	successorLive.Generation = out.Generation
	successorLive.Status = "live"
	successorLive.RequestKey = event.RequestKey
	successorLive.OperationID = current.OperationID
	successorLive.ServiceID = service.ServiceID
	successorLive.ServiceRegistrationID = service.RegistrationID
	successorLive.HolderID = service.HolderID
	successorLive.Endpoint = service.Endpoint
	successorLive.Repository = service.Repository
	successorLive.LandingDestination = service.LandingDestination
	successorLive.QueueName = service.QueueName
	successorLive.BlobNamespace = service.BlobNamespace
	successorLive.SupervisorID = service.SupervisorID
	successorLive.CharterID = service.CharterID
	successorLive.EpicID = service.EpicID
	successorLive.ChildLanding = service.ChildLanding
	lock := requestScopeLock(s.namespace, current.Identity, current.InitiativeID, current.GraphRevision)
	if err := s.store.SaveCaretakerReplacementEffectExact(ctx, next, current.RegistrationID, digest, lock, registryRevision, successorLive, permission, lease, service, event); err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, current.OperationID, current.OperationID, "replacement_save_unreadable", event.RequestKey, err)
	}
	if err := s.closeExactDuty(ctx, event.RequestKey); err != nil {
		return kernel.CaretakerReplacementResult{}, err
	}
	return out, nil
}

// Narrow authenticated selectors below intentionally do not expose arbitrary
// policy fact wrappers. Authority must be reconstructed from durable storage.
type LifecycleRequest struct {
	RegistrationID   string `json:"registration_id"`
	ActorOperationID string `json:"-"`
}

func (s *CaretakerService) ApplyLifecycle(ctx context.Context, req LifecycleRequest) (kernel.CaretakerLifecycleResult, error) {
	registry, err := s.store.CaretakerRegistryForNamespace(ctx, s.namespace)
	if err != nil {
		return kernel.CaretakerLifecycleResult{}, s.dutyError(ctx, "", "", "lifecycle_facts_unreadable", req.RegistrationID, err)
	}
	saved := findCaretaker(registry, req.RegistrationID)
	if saved == nil {
		return kernel.CaretakerLifecycleResult{}, s.openNamedDuty(ctx, "", "", "stale_caretaker_generation", req.RegistrationID)
	}
	if req.ActorOperationID != saved.OperationID {
		return kernel.CaretakerLifecycleResult{}, s.openNamedDuty(ctx, saved.OperationID, saved.OperationID, "caretaker_actor_unauthorized", req.RegistrationID)
	}
	if saved.Status == "retired" {
		if err := s.closeExactDuty(ctx, req.RegistrationID); err != nil {
			return kernel.CaretakerLifecycleResult{}, err
		}
		return kernel.CaretakerLifecycleResult{Decision: "replayed"}, nil
	}
	if saved.Status != "live" {
		return kernel.CaretakerLifecycleResult{}, s.openNamedDuty(ctx, saved.OperationID, saved.OperationID, "stale_caretaker_generation", req.RegistrationID)
	}
	permission, service, lease, claim, err := s.readLiveAuthority(ctx, *saved)
	if err != nil {
		return kernel.CaretakerLifecycleResult{}, s.dutyError(ctx, saved.OperationID, saved.OperationID, "lifecycle_facts_unreadable", req.RegistrationID, err)
	}
	if err := s.bindExactActor(req.ActorOperationID, saved.OperationID, permission, saved.Identity, saved.ItemKey, saved.PlanDigest, saved.GraphRevision, claim, service, lease); err != nil || service.RegistrationID != saved.ServiceRegistrationID || service.HolderID != saved.HolderID || service.ServiceID != saved.ServiceID {
		if err == nil {
			err = errors.New("saved caretaker holder changed")
		}
		return kernel.CaretakerLifecycleResult{}, s.dutyError(ctx, saved.OperationID, saved.OperationID, "caretaker_actor_unauthorized", req.RegistrationID, err)
	}
	out, err := s.kernel.CaretakerLifecycle(ctx, kernel.CaretakerLifecycleParams{Role: saved.Role, KeyResults: saved.Charter.KeyResults})
	if err != nil {
		return kernel.CaretakerLifecycleResult{}, s.dutyError(ctx, saved.OperationID, saved.OperationID, "kernel_unavailable", req.RegistrationID, err)
	}
	if err := s.store.ApplyCaretakerLifecycle(ctx, *saved, out.Decision); err != nil {
		return kernel.CaretakerLifecycleResult{}, s.dutyError(ctx, saved.OperationID, saved.OperationID, "lifecycle_save_unreadable", req.RegistrationID, err)
	}
	if err := s.closeExactDuty(ctx, req.RegistrationID); err != nil {
		return kernel.CaretakerLifecycleResult{}, err
	}
	return out, nil
}

// InitiativeProgressRequest carries a fresh candidate transition. It is only
// a proposal: the exact actor, namespace and live registration are recovered
// from durable authority before the candidate is evaluated or persisted.
type InitiativeProgressRequest struct {
	Identity         journal.CaretakerIdentity      `json:"identity"`
	RequestKey       string                         `json:"request_key"`
	ActorOperationID string                         `json:"-"`
	Candidate        journal.SavedCaretakerProgress `json:"candidate"`
}

func (s *CaretakerService) ApplyInitiativeProgress(ctx context.Context, req InitiativeProgressRequest) (kernel.CaretakerProgressResult, error) {
	req.Identity.Namespace = s.namespace
	candidate := req.Candidate
	candidate.Identity.Namespace = s.namespace
	saved, err := s.readProgressSnapshot(ctx, req.Identity, req.RequestKey)
	if err != nil {
		return kernel.CaretakerProgressResult{}, err
	}
	if saved != nil {
		saved.Identity.Namespace = s.namespace
		if emptyProgress(candidate) {
			candidate = *saved
		}
	}
	if emptyProgress(candidate) {
		return kernel.CaretakerProgressResult{}, codeError("saved_progress_missing")
	}
	if candidate.Identity.Tenant != req.Identity.Tenant || candidate.Identity.Environment != req.Identity.Environment || candidate.Identity.Repo != req.Identity.Repo || candidate.RequestKey != req.RequestKey {
		return kernel.CaretakerProgressResult{}, codeError("saved_progress_identity_mismatch")
	}
	registry, err := s.store.CaretakerRegistryForNamespace(ctx, s.namespace)
	if err != nil {
		return kernel.CaretakerProgressResult{}, err
	}
	live := findCaretakerActor(registry, req.Identity, candidate.OperationID)
	if live == nil || live.Status != "live" || req.ActorOperationID != live.OperationID {
		return kernel.CaretakerProgressResult{}, codeError("caretaker_actor_unauthorized")
	}
	permission, service, lease, claim, err := s.readLiveAuthority(ctx, *live)
	if err != nil {
		return kernel.CaretakerProgressResult{}, err
	}
	if err := s.bindExactActor(req.ActorOperationID, live.OperationID, permission, live.Identity, live.ItemKey, live.PlanDigest, live.GraphRevision, claim, service, lease); err != nil {
		return kernel.CaretakerProgressResult{}, codeError("caretaker_actor_unauthorized")
	}
	var savedParam *journal.SavedCaretakerProgress
	if saved != nil {
		savedParam = saved
	}
	params := kernel.CaretakerProgressParams{FactsReadable: true, Identity: candidate.Identity, SavedIdentity: candidate.Identity, InitiativeID: candidate.InitiativeID, RequiredItemKeys: candidate.RequiredItemKeys, OwnedItemResults: candidate.OwnedItemResults, PlanDigest: candidate.PlanDigest, RequestedPlanDigest: candidate.PlanDigest, OperationID: candidate.OperationID, WorkID: candidate.WorkID, SavedProgress: savedParam, RequestKey: candidate.RequestKey}
	if saved != nil {
		params.SavedIdentity = saved.Identity
	}
	out, err := s.kernel.CaretakerProgress(ctx, params)
	if err != nil {
		return kernel.CaretakerProgressResult{}, err
	}
	if out.Decision != "advance" {
		return out, nil
	}
	if err := s.persistProgressAdvance(ctx, req.Identity, req.RequestKey, candidate, out.Decision); err != nil {
		return kernel.CaretakerProgressResult{}, err
	}
	return out, nil
}

func (s *CaretakerService) bindExactActor(actor, operation string, permission journal.SavedCaretakerPermission, identity journal.CaretakerIdentity, itemKey, plan string, graph int64, claim journal.Claim, service journal.CaretakerServiceIsolation, lease journal.SavedCaretakerLease) error {
	if actor == "" || actor != operation || permission.OperationID != operation || !permission.Present || permission.Identity != identity ||
		service.Identity != identity || service.HolderID == "" || service.HolderGeneration < 1 || service.ServiceID == "" || service.RegistrationID == "" ||
		!lease.Present || lease.Identity != identity || lease.HolderID != service.HolderID || lease.HolderGeneration != service.HolderGeneration || lease.ServiceRegistrationID != service.RegistrationID ||
		claim.ItemKey != itemKey || claim.PlanDigest != plan || claim.GraphRevision != graph || claim.OperationID != operation || claim.HolderID != service.HolderID || claim.HolderGen != service.HolderGeneration {
		return errors.New("authenticated caretaker actor does not bind exact saved authority")
	}
	return nil
}

func (s *CaretakerService) readLiveAuthority(ctx context.Context, live journal.LiveCaretaker) (journal.SavedCaretakerPermission, journal.CaretakerServiceIsolation, journal.SavedCaretakerLease, journal.Claim, error) {
	permission, err := s.store.ReadCaretakerPermission(ctx, s.namespace, live.PermissionID)
	if err != nil {
		return permission, journal.CaretakerServiceIsolation{}, journal.SavedCaretakerLease{}, journal.Claim{}, err
	}
	service, err := s.store.ReadCaretakerService(ctx, s.namespace, live.ServiceID)
	if err != nil {
		return permission, service, journal.SavedCaretakerLease{}, journal.Claim{}, err
	}
	lease, err := s.store.ReadCaretakerLease(ctx, live.Identity)
	if err != nil {
		return permission, service, lease, journal.Claim{}, err
	}
	claim, err := s.store.ActiveClaim(ctx, live.ItemKey)
	return permission, service, lease, claim, err
}

func findCaretaker(registry []journal.LiveCaretaker, registration string) *journal.LiveCaretaker {
	for i := range registry {
		if registry[i].RegistrationID == registration {
			return &registry[i]
		}
	}
	return nil
}

func findCaretakerActor(registry []journal.LiveCaretaker, identity journal.CaretakerIdentity, operation string) *journal.LiveCaretaker {
	var found *journal.LiveCaretaker
	for i := range registry {
		row := &registry[i]
		if row.Identity == identity && row.OperationID == operation && row.Status == "live" {
			if found != nil {
				return nil
			}
			found = row
		}
	}
	return found
}

type persistedCaretakerProgress struct {
	Decision string                         `json:"decision"`
	Progress journal.SavedCaretakerProgress `json:"progress"`
}

func (s *CaretakerService) progressAggregate(identity journal.CaretakerIdentity, requestKey string) string {
	return s.namespace + "::caretaker-progress::" + requestScopeLock(s.namespace, identity, requestKey, 0)
}

func (s *CaretakerService) readProgressSnapshot(ctx context.Context, identity journal.CaretakerIdentity, requestKey string) (*journal.SavedCaretakerProgress, error) {
	saved, err := s.store.ReadCaretakerProgress(ctx, identity, requestKey)
	if err != nil {
		return nil, err
	}
	facts, _, err := s.store.ReadProjection(ctx, s.progressAggregate(identity, requestKey))
	if err != nil {
		return nil, err
	}
	if raw := facts["caretaker-progress"]; len(raw) != 0 {
		var persisted persistedCaretakerProgress
		dec := json.NewDecoder(bytes.NewReader(raw))
		dec.DisallowUnknownFields()
		if err := dec.Decode(&persisted); err != nil {
			return nil, fmt.Errorf("saved caretaker progress answer: %w", err)
		}
		persisted.Progress.Identity.Namespace = s.namespace
		if saved != nil {
			saved.Identity.Namespace = s.namespace
			if !sameProgress(*saved, persisted.Progress) || persisted.Decision != "advance" {
				return nil, errors.New("saved caretaker progress sources conflict")
			}
		}
		copy := persisted.Progress
		return &copy, nil
	}
	if saved != nil {
		saved.Identity.Namespace = s.namespace
		if saved.Identity != identity || saved.RequestKey != requestKey {
			return nil, codeError("saved_progress_identity_mismatch")
		}
	}
	return saved, nil
}

func emptyProgress(p journal.SavedCaretakerProgress) bool {
	return p.RequestKey == "" && p.Identity.Tenant == "" && p.Identity.Environment == "" && p.Identity.Repo == "" && p.InitiativeID == "" && p.PlanDigest == "" && p.OperationID == "" && p.WorkID == "" && len(p.RequiredItemKeys) == 0 && len(p.OwnedItemResults) == 0
}

func (s *CaretakerService) persistProgressAdvance(ctx context.Context, identity journal.CaretakerIdentity, requestKey string, progress journal.SavedCaretakerProgress, decision string) error {
	progress.Identity.Namespace = ""
	payload, err := json.Marshal(persistedCaretakerProgress{Decision: decision, Progress: progress})
	if err != nil {
		return err
	}
	identity.Namespace = s.namespace
	digest, err := requestContentDigest(payload)
	if err != nil {
		return err
	}
	aggregate := s.progressAggregate(identity, requestKey)
	transition := journal.Transition{EventID: aggregate + "::" + digest, AggregateID: aggregate, ExpectedRevision: 0, FactKey: "caretaker-progress", Fact: payload, Decision: decision, ContentDigest: digest}
	_, err = s.store.ApplyTransition(ctx, transition)
	if errors.Is(err, journal.ErrRevisionConflict) {
		return codeError("saved_progress_identity_mismatch")
	}
	if err != nil {
		return err
	}
	facts, _, err := s.store.ReadProjection(ctx, aggregate)
	if err != nil {
		return err
	}
	raw := facts["caretaker-progress"]
	if len(raw) == 0 || !json.Valid(raw) {
		return errors.New("caretaker progress answer did not commit")
	}
	var persisted persistedCaretakerProgress
	if err := json.Unmarshal(raw, &persisted); err != nil || persisted.Decision != decision || !sameProgress(persisted.Progress, progress) {
		return errors.New("caretaker progress answer changed after commit")
	}
	return nil
}

func sameProgress(a, b journal.SavedCaretakerProgress) bool {
	return a.RequestKey == b.RequestKey && a.Identity.Tenant == b.Identity.Tenant && a.Identity.Environment == b.Identity.Environment && a.Identity.Repo == b.Identity.Repo && a.InitiativeID == b.InitiativeID && a.PlanDigest == b.PlanDigest && a.OperationID == b.OperationID && a.WorkID == b.WorkID && stringJSON(a.RequiredItemKeys) == stringJSON(b.RequiredItemKeys) && stringJSON(a.OwnedItemResults) == stringJSON(b.OwnedItemResults)
}

func stringJSON(v any) string { b, _ := json.Marshal(v); return string(b) }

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
func validateBoundedLaunch(req LaunchRequest) error {
	const maxString = 4096
	const maxMembers = 128
	strings := []string{req.Role, req.Identity.Tenant, req.Identity.Environment, req.Identity.Repo, req.Key, req.InitiativeID, req.ItemKey, req.PlanDigest, req.OperationID, req.Charter.Objective, req.PermissionID, req.ServiceID, req.RequestKey, req.ActorOperationID}
	for _, value := range strings {
		if len(value) > maxString {
			return errors.New("caretaker request field exceeds production limit")
		}
	}
	lists := [][]string{req.ApprovedAreas, req.Charter.KeyResults}
	for _, values := range lists {
		if len(values) > maxMembers {
			return errors.New("caretaker request list exceeds production limit")
		}
		for _, value := range values {
			if len(value) > maxString {
				return errors.New("caretaker request list member exceeds production limit")
			}
		}
	}
	return nil
}

func requestScopeLock(namespace string, identity journal.CaretakerIdentity, initiative string, graph int64) string {
	raw, _ := json.Marshal([]any{namespace, identity, initiative, graph})
	sum := sha256.Sum256(raw)
	return "caretaker-launch:" + hex.EncodeToString(sum[:])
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
	return codeError(kind)
}
func (s *CaretakerService) closeExactDuty(ctx context.Context, stable string) error {
	return s.store.CloseDutyForStableKey(ctx, s.namespace+"::caretaker-duty::"+stable, stable)
}
