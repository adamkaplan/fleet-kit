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
	if err := validateBoundedLaunch(req); err != nil {
		return kernel.CaretakerLaunchResult{}, err
	}
	req.Identity.Namespace = s.namespace
	permission, err := s.store.ReadCaretakerPermission(ctx, s.namespace, req.PermissionID)
	if errors.Is(err, journal.ErrCaretakerFactMissing) {
		permission = journal.SavedCaretakerPermission{Readable: true, Present: false, PermissionID: req.PermissionID, Identity: req.Identity, ApprovedAreas: []string{}, AllowedEndpoints: []string{}, AllowedRepos: []string{}, AllowedLandingDestinations: []string{}, AllowedQueues: []string{}, AllowedBlobs: []string{}, AllowedSupervisors: []string{}, AllowedCharters: []string{}, AllowedEpics: []string{}, AllowedChildLandings: []string{}}
	} else if err != nil {
		return kernel.CaretakerLaunchResult{}, s.dutyError(ctx, req.ActorOperationID, req.OperationID, "permission_fact_unreadable", req.RequestKey, err)
	}
	service, err := s.store.ReadCaretakerService(ctx, s.namespace, req.ServiceID)
	if errors.Is(err, journal.ErrCaretakerFactMissing) || err != nil {
		return kernel.CaretakerLaunchResult{}, s.dutyError(ctx, req.ActorOperationID, req.OperationID, "service_fact_unreadable", req.RequestKey, err)
	}
	lease, err := s.store.ReadCaretakerLease(ctx, req.Identity)
	if errors.Is(err, journal.ErrCaretakerFactMissing) {
		lease = journal.SavedCaretakerLease{Readable: true, Present: false, Identity: req.Identity}
	} else if err != nil {
		return kernel.CaretakerLaunchResult{}, s.dutyError(ctx, req.ActorOperationID, req.OperationID, "lease_unreadable", req.RequestKey, err)
	}
	registry, err := s.store.CaretakerRegistryForNamespace(ctx, s.namespace)
	if err != nil {
		return kernel.CaretakerLaunchResult{}, s.dutyError(ctx, req.ActorOperationID, req.OperationID, "registry_unreadable", req.RequestKey, err)
	}
	registryRevision, err := s.store.CaretakerRegistryRevisionForNamespace(ctx, s.namespace)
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
		registration, err = s.newFreshRuntimeID(service.RegistrationID, history)
	}
	if err != nil {
		return kernel.CaretakerLaunchResult{}, s.dutyError(ctx, req.ActorOperationID, req.OperationID, "runtime_registration_unreadable", req.RequestKey, err)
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
	lock := requestScopeLock(s.namespace, req.Identity, req.InitiativeID, req.GraphRevision)
	if err := s.store.SaveCaretakerLaunchEffect(ctx, live, requestDigest, lock, registryRevision, permission, lease, service); err != nil {
		// A kernel allow is not an external decision until the exact registration
		// commits. On CAS or I/O failure, return no launch-shaped output.
		return kernel.CaretakerLaunchResult{}, s.dutyError(ctx, req.ActorOperationID, req.OperationID, "launch_save_unreadable", req.RequestKey, err)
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
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, req.ActorOperationID, "", "replacement_facts_unreadable", req.CurrentRegistrationID, err)
	}
	registryRevision, err := s.store.CaretakerRegistryRevisionForNamespace(ctx, s.namespace)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, req.ActorOperationID, "", "replacement_facts_unreadable", req.CurrentRegistrationID, err)
	}
	var current *journal.LiveCaretaker
	for i := range registry {
		if registry[i].RegistrationID == req.CurrentRegistrationID {
			current = &registry[i]
			break
		}
	}
	if current == nil {
		return kernel.CaretakerReplacementResult{}, s.openNamedDuty(ctx, req.ActorOperationID, "", "stale_caretaker_generation", req.CurrentRegistrationID)
	}
	event, err := s.store.ReadCaretakerReplacementEvent(ctx, current.Identity, current.RegistrationID)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, req.ActorOperationID, current.OperationID, "replacement_facts_unreadable", req.CurrentRegistrationID, err)
	}
	event.Identity.Namespace = s.namespace
	if event.Identity != current.Identity || event.Generation != current.Generation || event.RegistrationID != current.RegistrationID {
		return kernel.CaretakerReplacementResult{}, s.openNamedDuty(ctx, req.ActorOperationID, current.OperationID, "stale_caretaker_generation", req.CurrentRegistrationID)
	}
	permission, err := s.store.ReadCaretakerPermission(ctx, s.namespace, current.PermissionID)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, req.ActorOperationID, current.OperationID, "replacement_not_granted", event.RequestKey, err)
	}
	service, err := s.store.ReadCaretakerService(ctx, s.namespace, current.ServiceID)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, req.ActorOperationID, current.OperationID, "service_fact_unreadable", event.RequestKey, err)
	}
	lease, err := s.store.ReadCaretakerLease(ctx, current.Identity)
	if errors.Is(err, journal.ErrCaretakerFactMissing) {
		lease = journal.SavedCaretakerLease{Readable: true, Present: false, Identity: current.Identity}
	} else if err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, req.ActorOperationID, current.OperationID, "lease_unreadable", event.RequestKey, err)
	}
	replacementCount, err := s.store.CaretakerReplacementCount(ctx, current.Identity, current.InitiativeID, current.ItemKey, current.GraphRevision)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, req.ActorOperationID, current.OperationID, "replacement_facts_unreadable", event.RequestKey, err)
	}
	successor, err := s.store.CaretakerReplacement(ctx, event.RequestKey, current.Identity, current.InitiativeID, current.ItemKey, current.GraphRevision, current.Generation)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, req.ActorOperationID, current.OperationID, "replacement_facts_unreadable", event.RequestKey, err)
	}
	replaced, err := s.store.CaretakerReplacedRegistrations(ctx)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, err
	}
	history, err := s.store.CaretakerRegistrationHistory(ctx)
	if err != nil {
		return kernel.CaretakerReplacementResult{}, err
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
		return kernel.CaretakerReplacementResult{}, err
	}
	params := kernel.CaretakerReplacementParams{Enabled: event.Enabled, ReplacementCount: replacementCount, CurrentGeneration: current.Generation, ObservedGeneration: event.Generation, Live: current.Status == "live", Successor: successor, HealthAction: event.HealthAction, ReplacementTrigger: event.ReplacementTrigger, FactsReadable: true, Reconciled: event.Reconciled, Identity: current.Identity, ExpectedPermissionID: current.PermissionID, ExpectedGrantVersion: current.GrantVersion, SavedPermission: permission, SavedLease: lease, RecordIdentity: current.Identity, RequestedIdentity: event.Identity, InitiativeID: current.InitiativeID, ItemKey: current.ItemKey, PlanDigest: current.PlanDigest, OperationID: current.OperationID, GraphRevision: current.GraphRevision, ApprovedAreas: current.ApprovedAreas, CharterKey: current.CharterID, RequestKey: event.RequestKey, SourceEvent: event.SourceEvent, RuntimeIdentity: runtimeID, CurrentRegistrationID: current.RegistrationID, ReplacedRegistrationIDs: replaced, CaretakerRegistrationHistory: history, Service: service, NowEpochS: s.now().Unix()}
	out, err := s.kernel.CaretakerReplacement(ctx, params)
	if err != nil {
		return out, err
	}
	if out.Decision == "refused" {
		return out, s.openNamedDuty(ctx, req.ActorOperationID, current.OperationID, out.ErrorCode, event.RequestKey)
	}
	if out.Decision == "replayed" {
		return out, nil
	}
	if out.Decision != "spawn" {
		return out, s.openNamedDuty(ctx, req.ActorOperationID, current.OperationID, "kernel_result_unknown", event.RequestKey)
	}
	next := journal.CaretakerReplacementRecord{RequestKey: event.RequestKey, SourceEvent: out.SourceEvent, CurrentGeneration: current.Generation, SuccessorGeneration: out.Generation, Identity: current.Identity, InitiativeID: current.InitiativeID, ItemKey: current.ItemKey, PlanDigest: current.PlanDigest, OperationID: current.OperationID, GraphRevision: current.GraphRevision, CharterKey: out.CharterKey, ApprovedAreas: current.ApprovedAreas, PermissionID: current.PermissionID, GrantVersion: current.GrantVersion, ServiceID: current.ServiceID, ServiceRegistrationID: current.ServiceRegistrationID, HolderID: service.HolderID, Endpoint: current.Endpoint, Repository: current.Repository, LandingDestination: current.LandingDestination, QueueName: current.QueueName, BlobNamespace: current.BlobNamespace, SupervisorID: current.SupervisorID, CharterID: current.CharterID, EpicID: current.EpicID, ChildLanding: current.ChildLanding, RegistrationID: out.RegistrationID, ReplacementCount: out.Count}
	successorLive := *current
	successorLive.RegistrationID = out.RegistrationID
	successorLive.Generation = out.Generation
	successorLive.Status = "live"
	successorLive.RequestKey = event.RequestKey
	successorLive.ServiceRegistrationID = service.RegistrationID
	successorLive.HolderID = service.HolderID
	successorLive.CharterID = out.CharterKey
	lock := requestScopeLock(s.namespace, current.Identity, current.InitiativeID, current.GraphRevision)
	if err := s.store.SaveCaretakerReplacementEffectExact(ctx, next, current.RegistrationID, digest, lock, registryRevision, successorLive, permission, lease, service, event); err != nil {
		return kernel.CaretakerReplacementResult{}, s.dutyError(ctx, req.ActorOperationID, current.OperationID, "replacement_save_unreadable", event.RequestKey, err)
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
		return kernel.CaretakerLifecycleResult{}, s.dutyError(ctx, req.ActorOperationID, "", "lifecycle_facts_unreadable", req.RegistrationID, err)
	}
	var saved *journal.LiveCaretaker
	for i := range registry {
		if registry[i].RegistrationID == req.RegistrationID {
			saved = &registry[i]
			break
		}
	}
	if saved == nil {
		return kernel.CaretakerLifecycleResult{}, s.openNamedDuty(ctx, req.ActorOperationID, "", "stale_caretaker_generation", req.RegistrationID)
	}
	out, err := s.kernel.CaretakerLifecycle(ctx, kernel.CaretakerLifecycleParams{Role: saved.Role, KeyResults: saved.Charter.KeyResults})
	if err != nil {
		return kernel.CaretakerLifecycleResult{}, s.dutyError(ctx, req.ActorOperationID, saved.OperationID, "kernel_unavailable", req.RegistrationID, err)
	}
	if err := s.store.ApplyCaretakerLifecycle(ctx, *saved, out.Decision); err != nil {
		return kernel.CaretakerLifecycleResult{}, s.dutyError(ctx, req.ActorOperationID, saved.OperationID, "lifecycle_save_unreadable", req.RegistrationID, err)
	}
	return out, nil
}

type InitiativeProgressRequest struct {
	Identity   journal.CaretakerIdentity `json:"identity"`
	RequestKey string                    `json:"request_key"`
}

func (s *CaretakerService) ApplyInitiativeProgress(ctx context.Context, req InitiativeProgressRequest) (kernel.CaretakerProgressResult, error) {
	req.Identity.Namespace = s.namespace
	saved, err := s.store.ReadCaretakerProgress(ctx, req.Identity, req.RequestKey)
	if err != nil {
		return kernel.CaretakerProgressResult{}, err
	}
	if saved == nil {
		return kernel.CaretakerProgressResult{}, codeError("saved_progress_missing")
	}
	if saved.Identity != req.Identity || saved.RequestKey != req.RequestKey {
		return kernel.CaretakerProgressResult{}, codeError("saved_progress_identity_mismatch")
	}
	params := kernel.CaretakerProgressParams{FactsReadable: true, Identity: saved.Identity, SavedIdentity: saved.Identity, InitiativeID: saved.InitiativeID, RequiredItemKeys: saved.RequiredItemKeys, OwnedItemResults: saved.OwnedItemResults, PlanDigest: saved.PlanDigest, RequestedPlanDigest: saved.PlanDigest, OperationID: saved.OperationID, WorkID: saved.WorkID, SavedProgress: *saved, RequestKey: saved.RequestKey}
	out, err := s.kernel.CaretakerProgress(ctx, params)
	if err != nil {
		return out, err
	}
	return out, nil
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
