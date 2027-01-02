import GenericExecKernel

/-! Pure Caretaker policy.  Saved grants, leases, and records are inputs; this module never creates authority. -/
namespace CaretakerGovernance
open GenericExecKernel

inductive CaretakerRole where | repo | lane | malformed deriving DecidableEq, Repr
inductive CaretakerStatus where | live | retired deriving DecidableEq, Repr
inductive KrStatus where | open | done | blockedHuman deriving DecidableEq, Repr

structure CaretakerIdentity where
  tenant : String
  environment : String
  repo : String
  deriving DecidableEq, Repr

def identityComplete (i : CaretakerIdentity) : Bool :=
  !i.tenant.isEmpty && !i.environment.isEmpty && !i.repo.isEmpty

def sameScope (a b : CaretakerIdentity) : Bool := identityComplete a && identityComplete b && a == b

def normalizePath (s : String) : List String :=
  s.splitOn "/"

def pathCanonical (s : String) : Bool :=
  !s.isEmpty && !s.startsWith "/" && !s.endsWith "/" &&
  let parts := normalizePath s
  !parts.isEmpty && parts.all (fun part => !part.isEmpty && part != "." && part != "..")

def pathPrefix (parent child : String) : Bool :=
  let p := normalizePath parent
  let c := normalizePath child
  pathCanonical parent && pathCanonical child && !p.isEmpty &&
  p.length <= c.length && p == c.take p.length

def areaOverlaps (a b : String) : Bool := pathPrefix a b || pathPrefix b a

def areasSubset (requested allowed : List String) : Bool :=
  !requested.isEmpty && !allowed.isEmpty && requested.all pathCanonical && allowed.all pathCanonical &&
  requested.all (fun a => allowed.any (fun b => pathPrefix b a))
def areasOverlap (a b : List String) : Bool := a.any (fun x => b.any (areaOverlaps x))

structure Charter where
  objective : String
  keyResults : List KrStatus
  readable : Bool
  deriving DecidableEq, Repr

def Charter.valid (c : Charter) : Bool := c.readable && !c.objective.isEmpty && !c.keyResults.isEmpty

/-- Authority is deliberately holder-independent so a lease failover does not re-create the grant. -/
structure SavedPermission where
  readable : Bool
  present : Bool
  permissionId : String
  state : String
  initiativeId : String
  itemKey : String
  planDigest : String
  operationId : String
  graphRevision : Nat
  grantVersion : Nat
  identity : CaretakerIdentity
  expiresEpochS : Nat
  approvedAreas : List String
  maxReplacements : Option Nat
  allowedEndpoints : List String
  allowedRepos : List String
  allowedLandingDestinations : List String
  allowedQueues : List String
  allowedBlobs : List String
  allowedSupervisors : List String
  allowedCharters : List String
  allowedEpics : List String
  allowedChildLandings : List String
  deriving DecidableEq, Repr

/-- Service lease state is independent of any per-item permission or grant version. -/
structure SavedLease where
  readable : Bool
  present : Bool
  identity : CaretakerIdentity
  holderId : String
  holderGeneration : Nat
  expiresEpochS : Nat
  serviceRegistrationId : String
  deriving DecidableEq, Repr

structure ServiceIsolation where
  identity : CaretakerIdentity
  serviceId : String
  holderId : String
  holderGeneration : Nat
  endpoint : String
  repository : String
  landingDestination : String
  queueName : String
  blobNamespace : String
  supervisorId : String
  charterId : String
  epicId : String
  childLanding : String
  registrationId : String
  deriving DecidableEq, Repr

structure LiveCaretaker where
  role : CaretakerRole
  identity : CaretakerIdentity
  initiativeId : String
  itemKey : String
  planDigest : String
  operationId : String
  graphRevision : Nat
  approvedAreas : List String
  charter : Charter
  permissionId : String
  grantVersion : Nat
  serviceId : String
  serviceRegistrationId : String
  holderId : String
  endpoint : String
  repository : String
  landingDestination : String
  queueName : String
  blobNamespace : String
  supervisorId : String
  charterId : String
  epicId : String
  childLanding : String
  registrationId : String
  generation : Nat
  status : CaretakerStatus
  requestKey : String
  deriving DecidableEq, Repr

structure LaunchInput where
  role : CaretakerRole
  identity : CaretakerIdentity
  grantIdentity : CaretakerIdentity
  key : String
  initiativeId : String
  itemKey : String
  planDigest : String
  operationId : String
  graphRevision : Nat
  approvedAreas : List String
  charter : Charter
  factsReadable : Bool
  registry : List LiveCaretaker
  expectedPermissionId : String
  expectedGrantVersion : Nat
  savedPermission : SavedPermission
  savedLease : SavedLease
  service : ServiceIsolation
  caretakerRegistrationId : String
  requestKey : String
  nowEpochS : Nat
  deriving DecidableEq, Repr

inductive LaunchDecision where
  | launched (generation : Nat) (registrationId : String)
  | replayed (generation : Nat) (registrationId : String) (status : CaretakerStatus)
  | refused (errorCode : String)
  deriving DecidableEq, Repr

structure PermissionBinding where
  initiativeId : String
  itemKey : String
  planDigest : String
  operationId : String
  graphRevision : Nat
  approvedAreas : List String
  identity : CaretakerIdentity
  expectedPermissionId : String
  expectedGrantVersion : Nat
  endpoint : String
  repository : String
  landingDestination : String
  queueName : String
  blobNamespace : String
  supervisorId : String
  charterId : String
  epicId : String
  childLanding : String
  nowEpochS : Nat
  deriving DecidableEq, Repr

/-- The one authority validator used by launch, replacement, and isolation. -/
def permissionValid (p : SavedPermission) (b : PermissionBinding) : Bool :=
  p.readable && p.present && p.state == "active" &&
  !p.permissionId.isEmpty && p.permissionId == b.expectedPermissionId &&
  p.grantVersion > 0 && p.grantVersion == b.expectedGrantVersion &&
  p.initiativeId == b.initiativeId && p.itemKey == b.itemKey &&
  p.planDigest == b.planDigest && p.operationId == b.operationId &&
  p.graphRevision == b.graphRevision && sameScope p.identity b.identity &&
  p.expiresEpochS > b.nowEpochS && areasSubset b.approvedAreas p.approvedAreas &&
  !b.endpoint.isEmpty && !b.repository.isEmpty && !b.landingDestination.isEmpty &&
  !b.queueName.isEmpty && !b.blobNamespace.isEmpty && !b.supervisorId.isEmpty &&
  !b.charterId.isEmpty && !b.childLanding.isEmpty &&
  p.allowedEndpoints.contains b.endpoint && p.allowedRepos.contains b.repository &&
  p.allowedLandingDestinations.contains b.landingDestination &&
  p.allowedQueues.contains b.queueName && p.allowedBlobs.contains b.blobNamespace &&
  p.allowedSupervisors.contains b.supervisorId && p.allowedCharters.contains b.charterId &&
  (b.epicId.isEmpty || p.allowedEpics.contains b.epicId) &&
  p.allowedChildLandings.contains b.childLanding

def leaseValid (l : SavedLease) (s : ServiceIsolation)
    (identity : CaretakerIdentity) (now : Nat) : Bool :=
  l.readable && l.present && sameScope l.identity identity && sameScope l.identity s.identity &&
  !l.holderId.isEmpty && l.holderGeneration > 0 && l.holderId == s.holderId &&
  l.holderGeneration == s.holderGeneration && l.expiresEpochS > now &&
  !l.serviceRegistrationId.isEmpty && l.serviceRegistrationId == s.registrationId

def validRoleAndKey (x : LaunchInput) : Bool :=
  match x.role with
  | .malformed => false
  | .repo => x.key == x.identity.repo
  | .lane => x.key == x.identity.repo ++ "#" ++ x.itemKey

def launchScopeComplete (x : LaunchInput) : Bool :=
  validRoleAndKey x && identityComplete x.identity &&
  x.charter.valid && !x.initiativeId.isEmpty && !x.itemKey.isEmpty && !x.planDigest.isEmpty &&
  !x.operationId.isEmpty && x.graphRevision > 0 && !x.requestKey.isEmpty &&
  !x.approvedAreas.isEmpty && !x.service.serviceId.isEmpty && !x.service.holderId.isEmpty && x.service.holderGeneration > 0 &&
  !x.service.endpoint.isEmpty && !x.service.repository.isEmpty && !x.service.landingDestination.isEmpty &&
  !x.service.registrationId.isEmpty &&
  !x.caretakerRegistrationId.isEmpty && x.caretakerRegistrationId != x.service.registrationId &&
  x.approvedAreas.all pathCanonical

def launchBinding (x : LaunchInput) : PermissionBinding := {
  initiativeId := x.initiativeId, itemKey := x.itemKey, planDigest := x.planDigest,
  operationId := x.operationId, graphRevision := x.graphRevision, approvedAreas := x.approvedAreas,
  identity := x.identity, expectedPermissionId := x.expectedPermissionId,
  expectedGrantVersion := x.expectedGrantVersion, endpoint := x.service.endpoint,
  repository := x.service.repository, landingDestination := x.service.landingDestination,
  queueName := x.service.queueName, blobNamespace := x.service.blobNamespace,
  supervisorId := x.service.supervisorId, charterId := x.service.charterId,
  epicId := x.service.epicId, childLanding := x.service.childLanding, nowEpochS := x.nowEpochS }

def savedPermissionValid (x : LaunchInput) : Bool := permissionValid x.savedPermission (launchBinding x)
def launchLeaseValid (x : LaunchInput) : Bool :=
  leaseValid x.savedLease x.service x.identity x.nowEpochS

def serviceIsolationValid (x : LaunchInput) : Bool :=
  sameScope x.service.identity x.identity && x.service.repository == x.identity.repo

def isLive (c : LiveCaretaker) : Bool := c.status == .live

-- Request keys are closed within a tenant so a same-key foreign-tenant row cannot hide the local replay.
def replayScope (x : LaunchInput) (c : LiveCaretaker) : Bool :=
  c.requestKey == x.requestKey && c.identity.tenant == x.identity.tenant

/-- Request content is immutable. Holder/service lease identity is current state, not saved request content. -/
def exactSavedContent (x : LaunchInput) (c : LiveCaretaker) : Bool :=
  replayScope x c && c.role == x.role && sameScope c.identity x.identity &&
  sameScope c.identity x.grantIdentity && c.initiativeId == x.initiativeId &&
  c.itemKey == x.itemKey && c.graphRevision == x.graphRevision &&
  c.planDigest == x.planDigest && c.operationId == x.operationId &&
  c.approvedAreas == x.approvedAreas && c.charter == x.charter &&
  c.permissionId == x.expectedPermissionId && c.grantVersion == x.expectedGrantVersion &&
  c.serviceId == x.service.serviceId && c.endpoint == x.service.endpoint &&
  c.repository == x.service.repository && c.landingDestination == x.service.landingDestination &&
  c.queueName == x.service.queueName && c.blobNamespace == x.service.blobNamespace &&
  c.supervisorId == x.service.supervisorId && c.charterId == x.service.charterId &&
  c.epicId == x.service.epicId && c.childLanding == x.service.childLanding &&
  c.generation > 0 && c.registrationId == x.caretakerRegistrationId &&
  !c.registrationId.isEmpty && !c.holderId.isEmpty && !c.serviceId.isEmpty

def sameLiveCoordinate (x : LaunchInput) (c : LiveCaretaker) : Bool :=
  isLive c && sameScope c.identity x.identity && c.initiativeId == x.initiativeId &&
  c.itemKey == x.itemKey && c.graphRevision == x.graphRevision

def conflictingLiveArea (x : LaunchInput) (c : LiveCaretaker) : Bool :=
  isLive c && sameScope c.identity x.identity && areasOverlap c.approvedAreas x.approvedAreas

def malformedLiveArea (x : LaunchInput) (c : LiveCaretaker) : Bool :=
  isLive c && sameScope c.identity x.identity &&
    (c.approvedAreas.isEmpty || !c.approvedAreas.all pathCanonical)

def scopedHistoryMax (x : LaunchInput) : Nat :=
  x.registry.foldl (fun n c => if sameScope c.identity x.identity && c.initiativeId == x.initiativeId &&
      c.itemKey == x.itemKey && c.graphRevision == x.graphRevision
    then max n c.generation else n) 0

def decideCaretakerLaunch (x : LaunchInput) : LaunchDecision :=
  if !x.factsReadable then .refused "registry_unreadable"
  else if !launchScopeComplete x then
    if x.role == .malformed then .refused "malformed_role" else .refused "malformed_launch"
  else match x.registry.find? (replayScope x) with
  | some old =>
      if exactSavedContent x old then .replayed old.generation old.registrationId old.status
      else .refused "request_key_content_conflict"
  | none =>
      if x.registry.any (malformedLiveArea x) then .refused "registry_integrity_failure"
      else if !sameScope x.grantIdentity x.identity || x.savedPermission.approvedAreas.isEmpty ||
          !x.savedPermission.approvedAreas.all pathCanonical then .refused "malformed_launch"
      else if !serviceIsolationValid x then .refused "caretaker_environment_mismatch"
      else if !savedPermissionValid x then .refused "permission_refused"
      else if !x.savedLease.readable then .refused "lease_unreadable"
      else if !launchLeaseValid x then .refused "lease_refused"
      else if x.registry.any (sameLiveCoordinate x) then .refused "initiative_item_revision_live"
      else if x.registry.any (conflictingLiveArea x) then .refused "approved_area_overlap"
      else if x.registry.any (fun c => c.registrationId == x.caretakerRegistrationId) then
        .refused "caretaker_registration_reused"
      else .launched (scopedHistoryMax x + 1) x.caretakerRegistrationId

inductive CaretakerLifecycleDecision where | running | sleep | retire deriving DecidableEq, Repr

def decideCaretakerLifecycle (role : CaretakerRole) (krs : List KrStatus) : CaretakerLifecycleDecision :=
  match role with
  | .lane => if !krs.isEmpty && krs.all (· == .done) then .retire else .running
  | .repo => if !krs.isEmpty && krs.all (fun k => k == .done || k == .blockedHuman) then .sleep else .running
  | .malformed => .running

structure ScopedHealthInput where
  requestedIdentity : CaretakerIdentity
  recordIdentity : CaretakerIdentity
  holderId : String
  recordHolderId : String
  health : CaretakerHealthInput
  deriving DecidableEq, Repr
inductive ScopedHealthDecision where
  | classified (identity : CaretakerIdentity) (health : CaretakerHealthDecision)
  | refused (errorCode : String)
  deriving DecidableEq, Repr

def decideScopedCaretakerHealth (x : ScopedHealthInput) : ScopedHealthDecision :=
  if !sameScope x.requestedIdentity x.recordIdentity || x.holderId.isEmpty ||
      x.holderId != x.recordHolderId then .refused "health_identity_mismatch"
  else .classified x.recordIdentity (decideCaretakerHealth x.health)

structure ReplacementRecord where
  requestKey : String
  sourceEvent : String
  currentGeneration : Nat
  successorGeneration : Nat
  identity : CaretakerIdentity
  initiativeId : String
  itemKey : String
  planDigest : String
  operationId : String
  graphRevision : Nat
  charterKey : String
  approvedAreas : List String
  permissionId : String
  grantVersion : Nat
  serviceId : String
  serviceRegistrationId : String
  holderId : String
  endpoint : String
  repository : String
  landingDestination : String
  queueName : String
  blobNamespace : String
  supervisorId : String
  charterId : String
  epicId : String
  childLanding : String
  registrationId : String
  replacementCount : Nat
  deriving DecidableEq, Repr

structure ReplacementInput where
  enabled : Bool
  replacementCount : Nat
  currentGeneration : Nat
  observedGeneration : Nat
  live : Bool
  successor : Option ReplacementRecord
  healthAction : CaretakerHealthAction
  replacementTrigger : Bool
  factsReadable : Bool
  reconciled : Bool
  identity : CaretakerIdentity
  expectedPermissionId : String
  expectedGrantVersion : Nat
  savedPermission : SavedPermission
  savedLease : SavedLease
  recordIdentity : CaretakerIdentity
  requestedIdentity : CaretakerIdentity
  initiativeId : String
  itemKey : String
  planDigest : String
  operationId : String
  graphRevision : Nat
  approvedAreas : List String
  charterKey : String
  requestKey : String
  sourceEvent : String
  runtimeIdentity : String
  currentRegistrationId : String
  replacedRegistrationIds : List String
  caretakerRegistrationHistory : List String
  service : ServiceIsolation
  nowEpochS : Nat
  deriving DecidableEq, Repr

inductive ReplacementDecision where
  | spawn (sourceEvent : String) (generation : Nat) (count : Nat)
      (identity : CaretakerIdentity) (charterKey : String) (registrationId : String)
  | replayed (generation : Nat) (count : Nat) (registrationId : String)
  | refused (errorCode : String)
  deriving DecidableEq, Repr

def replaceableHealth : CaretakerHealthAction → Bool
  | .surfaceDead | .surfaceTimeOver => true
  | _ => false

def replacementScopeComplete (x : ReplacementInput) : Bool :=
  identityComplete x.recordIdentity &&
  !x.initiativeId.isEmpty && !x.itemKey.isEmpty && !x.planDigest.isEmpty && !x.operationId.isEmpty &&
  x.graphRevision > 0 && !x.approvedAreas.isEmpty && x.approvedAreas.all pathCanonical &&
  !x.charterKey.isEmpty && !x.requestKey.isEmpty && !x.sourceEvent.isEmpty &&
  !x.runtimeIdentity.isEmpty && x.runtimeIdentity != x.service.registrationId &&
  !x.currentRegistrationId.isEmpty && x.currentRegistrationId != x.service.registrationId

def replacementBinding (x : ReplacementInput) : PermissionBinding := {
  initiativeId := x.initiativeId, itemKey := x.itemKey, planDigest := x.planDigest,
  operationId := x.operationId, graphRevision := x.graphRevision, approvedAreas := x.approvedAreas,
  identity := x.identity, expectedPermissionId := x.expectedPermissionId,
  expectedGrantVersion := x.expectedGrantVersion, endpoint := x.service.endpoint,
  repository := x.service.repository, landingDestination := x.service.landingDestination,
  queueName := x.service.queueName, blobNamespace := x.service.blobNamespace,
  supervisorId := x.service.supervisorId, charterId := x.service.charterId,
  epicId := x.service.epicId, childLanding := x.service.childLanding, nowEpochS := x.nowEpochS }

def replacementPermissionValid (x : ReplacementInput) : Bool :=
  permissionValid x.savedPermission (replacementBinding x)
def replacementLeaseValid (x : ReplacementInput) : Bool :=
  leaseValid x.savedLease x.service x.identity x.nowEpochS

def matchingReplacementReplay (x : ReplacementInput) (s : ReplacementRecord) : Bool :=
  s.requestKey == x.requestKey && sameScope s.identity x.recordIdentity &&
  sameScope s.identity x.identity && sameScope s.identity x.requestedIdentity &&
  s.sourceEvent == x.sourceEvent && s.currentGeneration == x.currentGeneration &&
  s.successorGeneration == x.currentGeneration + 1 && s.initiativeId == x.initiativeId &&
  s.itemKey == x.itemKey && s.planDigest == x.planDigest && s.operationId == x.operationId &&
  s.graphRevision == x.graphRevision && s.charterKey == x.charterKey &&
  s.approvedAreas == x.approvedAreas && s.permissionId == x.expectedPermissionId &&
  s.grantVersion == x.expectedGrantVersion && s.serviceId == x.service.serviceId &&
  s.endpoint == x.service.endpoint && s.repository == x.service.repository &&
  s.landingDestination == x.service.landingDestination &&
  s.queueName == x.service.queueName && s.blobNamespace == x.service.blobNamespace &&
  s.supervisorId == x.service.supervisorId && s.charterId == x.service.charterId &&
  s.epicId == x.service.epicId && s.childLanding == x.service.childLanding &&
  s.registrationId == x.runtimeIdentity &&
  s.successorGeneration > 0 && !s.registrationId.isEmpty && !s.holderId.isEmpty

def sameReplacementCoordinate (x : ReplacementInput) (s : ReplacementRecord) : Bool :=
  sameScope s.identity x.recordIdentity && s.initiativeId == x.initiativeId &&
  s.itemKey == x.itemKey && s.currentGeneration == x.currentGeneration &&
  s.successorGeneration == x.currentGeneration + 1

def replacementReplayKey (x : ReplacementInput) (s : ReplacementRecord) : Bool :=
  sameReplacementCoordinate x s && s.requestKey == x.requestKey

def decideCaretakerReplacement (x : ReplacementInput) : ReplacementDecision :=
  if !x.enabled then .refused "replacement_disabled"
  else if !x.factsReadable then .refused "replacement_facts_unreadable"
  else if !x.reconciled then .refused "replacement_unreconciled"
  else if !identityComplete x.identity || !identityComplete x.recordIdentity ||
      !identityComplete x.requestedIdentity then .refused "caretaker_environment_mismatch"
  else if !replacementScopeComplete x then .refused "malformed_replacement"
  else match x.successor.filter (fun old => sameReplacementCoordinate x old || old.requestKey == x.requestKey) with
  | some old =>
      if sameReplacementCoordinate x old then
        if replacementReplayKey x old && matchingReplacementReplay x old then
          .replayed old.successorGeneration old.replacementCount old.registrationId
        else .refused "successor_already_exists"
      else .refused "replacement_replay_conflict"
  | none =>
      if !sameScope x.identity x.recordIdentity || !sameScope x.requestedIdentity x.recordIdentity ||
          !sameScope x.service.identity x.recordIdentity || x.service.repository != x.recordIdentity.repo then
        .refused "caretaker_environment_mismatch"
      else if x.replacedRegistrationIds.contains x.currentRegistrationId ||
          x.savedPermission.approvedAreas.isEmpty ||
          !x.savedPermission.approvedAreas.all pathCanonical then
        .refused "malformed_replacement"
      else if x.runtimeIdentity == x.currentRegistrationId ||
          x.caretakerRegistrationHistory.contains x.runtimeIdentity ||
          x.replacedRegistrationIds.contains x.runtimeIdentity then
        .refused "caretaker_registration_reused"
      else if x.currentGeneration == 0 || x.observedGeneration != x.currentGeneration || !x.live then
        .refused "stale_caretaker_generation"
      else if !replacementPermissionValid x then .refused "replacement_not_granted"
      else if !x.savedLease.readable then .refused "lease_unreadable"
      else if !replacementLeaseValid x then .refused "lease_refused"
      else if !replaceableHealth x.healthAction || !x.replacementTrigger then .refused "replacement_not_eligible"
      else if x.replacementCount >= x.savedPermission.maxReplacements.getD 0 then
        .refused "replacement_cap_reached"
      else .spawn x.sourceEvent (x.currentGeneration + 1) (x.replacementCount + 1)
        x.recordIdentity x.charterKey x.runtimeIdentity

inductive FencedEffect where | initialRegister | takeover | ack | send | retire | replace deriving DecidableEq, Repr
structure GenerationFenceInput where
  hasCurrent : Bool
  activeGeneration : Nat
  requestGeneration : Nat
  activeRegistration : String
  requestRegistration : String
  recordIdentity : CaretakerIdentity
  requestIdentity : CaretakerIdentity
  takeoverEligible : Bool
  expectedGeneration : Nat
  replacedRegistrationIds : List String
  idempotentReplay : Bool
  effect : FencedEffect
  deriving DecidableEq, Repr
inductive FencedDecision where
  | allowInitial (generation : Nat) | allowTakeover (generation : Nat)
  | allowCurrent (generation : Nat) | idempotentCurrent (generation : Nat)
  | refused (errorCode : String)
  deriving DecidableEq, Repr

def decideGenerationFence (x : GenerationFenceInput) : FencedDecision :=
  if !sameScope x.recordIdentity x.requestIdentity || x.requestRegistration.isEmpty ||
      !identityComplete x.recordIdentity then .refused "stale_registration_identity"
  else if x.replacedRegistrationIds.contains x.requestRegistration then .refused "stale_registration_identity"
  else if !x.hasCurrent then
    if x.effect == .initialRegister && x.activeGeneration == 0 && x.activeRegistration.isEmpty &&
       x.requestGeneration == 1 then .allowInitial 1
    else .refused "future_or_unregistered_generation"
  else if x.activeGeneration == 0 then .refused "stale_caretaker_generation"
  else if x.requestGeneration < x.activeGeneration then .refused "stale_caretaker_generation"
  else if x.requestGeneration > x.activeGeneration then
    if x.effect == .takeover && x.takeoverEligible && x.expectedGeneration == x.activeGeneration &&
       x.requestGeneration == x.activeGeneration + 1 then .allowTakeover x.requestGeneration
    else .refused "future_or_unregistered_generation"
  else if x.requestRegistration == x.activeRegistration then
    if x.idempotentReplay then .idempotentCurrent x.activeGeneration else .allowCurrent x.activeGeneration
  else if x.effect == .takeover && x.takeoverEligible && x.expectedGeneration == x.activeGeneration then
    .allowTakeover (x.activeGeneration + 1)
  else .refused "registration_identity_mismatch"

structure IsolationKey where
  tenant : String
  environment : String
  repo : String
  generation : Nat
  registration : String
  deriving DecidableEq, Repr

def isolationKey (i : CaretakerIdentity) (generation : Nat) (registration : String) : IsolationKey :=
  { tenant := i.tenant, environment := i.environment, repo := i.repo, generation, registration }
def IsolationKey.render (k : IsolationKey) : String :=
  reprStr (k.tenant, k.environment, k.repo, k.generation, k.registration)

structure EnvironmentIsolationInput where
  service : ServiceIsolation
  requested : CaretakerIdentity
  granted : CaretakerIdentity
  expectedPermissionId : String
  expectedGrantVersion : Nat
  savedPermission : SavedPermission
  savedLease : SavedLease
  initiativeId : String
  itemKey : String
  planDigest : String
  operationId : String
  graphRevision : Nat
  approvedAreas : List String
  savedCaretakerGeneration : Nat
  savedCaretakerRegistration : String
  generation : Nat
  registration : String
  nowEpochS : Nat
  deriving DecidableEq, Repr
inductive IsolationDecision where | allowed (key : IsolationKey) | refused (errorCode : String)
  deriving DecidableEq, Repr

def isolationBinding (x : EnvironmentIsolationInput) : PermissionBinding := {
  initiativeId := x.initiativeId, itemKey := x.itemKey, planDigest := x.planDigest,
  operationId := x.operationId, graphRevision := x.graphRevision, approvedAreas := x.approvedAreas,
  identity := x.requested, expectedPermissionId := x.expectedPermissionId,
  expectedGrantVersion := x.expectedGrantVersion, endpoint := x.service.endpoint,
  repository := x.service.repository, landingDestination := x.service.landingDestination,
  queueName := x.service.queueName, blobNamespace := x.service.blobNamespace,
  supervisorId := x.service.supervisorId, charterId := x.service.charterId,
  epicId := x.service.epicId, childLanding := x.service.childLanding, nowEpochS := x.nowEpochS }

def decideEnvironmentIsolation (x : EnvironmentIsolationInput) : IsolationDecision :=
  if !identityComplete x.service.identity || !sameScope x.service.identity x.requested ||
      !sameScope x.requested x.granted || x.service.repository != x.service.identity.repo then
    .refused "caretaker_environment_mismatch"
  else if x.generation == 0 || x.registration.isEmpty || x.savedCaretakerGeneration == 0 ||
      x.savedCaretakerRegistration.isEmpty || x.savedCaretakerGeneration != x.generation ||
      x.savedCaretakerRegistration != x.registration || x.registration == x.service.registrationId then
    .refused "caretaker_generation_identity_mismatch"
  else if !permissionValid x.savedPermission (isolationBinding x) then .refused "permission_refused"
  else if !x.savedLease.readable then .refused "lease_unreadable"
  else if !leaseValid x.savedLease x.service x.requested x.nowEpochS then
    .refused "lease_refused"
  else .allowed (isolationKey x.granted x.generation x.registration)

/-! Closed progress and visibility facts used by the shell. -/
inductive ProgressFact where | satisfiedResult | openResult | missing | unreadable | failed | cancelled deriving DecidableEq, Repr
structure ProgressItemResult where
  itemKey : String
  fact : ProgressFact
  deriving DecidableEq, Repr
structure SavedProgressRecord where
  requestKey : String
  identity : CaretakerIdentity
  initiativeId : String
  planDigest : String
  operationId : String
  workId : String
  requiredItemKeys : List String
  ownedItemResults : List ProgressItemResult
  deriving DecidableEq, Repr

structure InitiativeProgressStep where
  factsReadable : Bool
  identity : CaretakerIdentity
  savedIdentity : CaretakerIdentity
  initiativeId : String
  requiredItemKeys : List String
  ownedItemResults : List ProgressItemResult
  planDigest : String
  requestedPlanDigest : String
  operationId : String
  workId : String
  savedProgress : Option SavedProgressRecord
  requestKey : String
  deriving DecidableEq, Repr
inductive ProgressDecision where | advance | replayed | wait | refused (code : String) deriving DecidableEq, Repr

def resultForItems (items : List ProgressItemResult) (item : String) : Option ProgressFact :=
  match items.filter (fun r => r.itemKey == item) with
  | [r] => some r.fact
  | _ => none

def resultFor (x : InitiativeProgressStep) (item : String) : Option ProgressFact :=
  resultForItems x.ownedItemResults item

def uniqueItemKeys (keys : List String) : Bool :=
  keys.all (fun k => (keys.filter (fun j => j == k)).length == 1)

def exactSavedProgress (x : InitiativeProgressStep) (s : SavedProgressRecord) : Bool :=
  s.requestKey == x.requestKey && sameScope s.identity x.identity && s.initiativeId == x.initiativeId &&
  s.planDigest == x.planDigest && s.operationId == x.operationId && s.workId == x.workId &&
  s.requiredItemKeys == x.requiredItemKeys && s.ownedItemResults == x.ownedItemResults

def decideInitiativeProgress (x : InitiativeProgressStep) : ProgressDecision :=
  if !sameScope x.identity x.savedIdentity then .refused "initiative_progress_scope_changed"
  else if x.initiativeId.isEmpty || x.planDigest.isEmpty || x.operationId.isEmpty ||
      x.workId.isEmpty || x.requestKey.isEmpty then .refused "initiative_progress_malformed"
  else if x.planDigest != x.requestedPlanDigest then .refused "initiative_plan_changed"
  else match x.savedProgress with
  | some s =>
      if exactSavedProgress x s then .replayed else .refused "initiative_progress_replay_conflict"
  | none => if !x.factsReadable then .wait
  else if x.requiredItemKeys.isEmpty || x.requiredItemKeys.any (fun k => k.isEmpty) then .wait
  else if !uniqueItemKeys x.requiredItemKeys then .refused "initiative_progress_required_items_invalid"
  else if x.requiredItemKeys.any (fun k => match resultFor x k with | some .failed => true | some .cancelled => true | _ => false) then
    .refused "initiative_item_failed"
  else if x.requiredItemKeys.any (fun k => match resultFor x k with | some .satisfiedResult => false | _ => true) then .wait
  else if x.ownedItemResults.length != x.requiredItemKeys.length then .wait
  else .advance

inductive VisibilityFact where | absent | unreadable | unknown | resolved deriving DecidableEq, Repr
structure VisibleDutyLifecycle where
  fact : VisibilityFact
  dutyId : String
  previouslyVisible : Bool
  deriving DecidableEq, Repr
inductive VisibleDutyDecision where | open (id : String) | keep | close | refused deriving DecidableEq, Repr

def decideVisibleDuty (x : VisibleDutyLifecycle) : VisibleDutyDecision :=
  match x.fact with
  | .resolved => if x.previouslyVisible && !x.dutyId.isEmpty then .close else .keep
  | .absent | .unreadable | .unknown =>
      if x.dutyId.isEmpty then .refused else if x.previouslyVisible then .keep else .open x.dutyId

structure RunningPlanInput where
  running : Bool
  admittedPlanDigest : String
  currentPlanDigest : String
  admittedGraphRevision : Nat
  currentGraphRevision : Nat
  request : String
  deriving DecidableEq, Repr
inductive RunningPlanDecision where | continue | mutate | refused (code : String) deriving DecidableEq, Repr

def decideChangedPlanWhileRunning (x : RunningPlanInput) : RunningPlanDecision :=
  if x.request.isEmpty then .refused "running_plan_request_malformed"
  else if x.running && (x.admittedPlanDigest != x.currentPlanDigest ||
      x.admittedGraphRevision != x.currentGraphRevision) then .refused "plan_changed_while_running"
  else if x.running then .continue
  else .mutate

/-! Proofs are consequence theorems over production decisions. -/
theorem launch_success_uses_next_scoped_generation_and_registration (x : LaunchInput)
    (hr : x.factsReadable = true) (hs : launchScopeComplete x = true)
    (hn : x.registry.find? (replayScope x) = none) (hi : serviceIsolationValid x = true)
    (hp : savedPermissionValid x = true) (hlr : x.savedLease.readable = true)
    (hl : launchLeaseValid x = true) (hm : x.registry.any (malformedLiveArea x) = false)
    (hpa : x.savedPermission.approvedAreas.isEmpty = false)
    (hpc : x.savedPermission.approvedAreas.all pathCanonical = true)
    (hg : sameScope x.grantIdentity x.identity = true)
    (hc : x.registry.any (sameLiveCoordinate x) = false)
    (ho : x.registry.any (conflictingLiveArea x) = false)
    (hu : x.registry.any (fun c => c.registrationId == x.caretakerRegistrationId) = false) :
    decideCaretakerLaunch x = .launched (scopedHistoryMax x + 1) x.caretakerRegistrationId := by
  simp [decideCaretakerLaunch, hr, hs, hn, hm, hpa, hpc, hg, hi, hp, hlr, hl, hc, ho, hu]

theorem replay_precedes_expired_permission (x : LaunchInput) (c : LiveCaretaker)
    (hr : x.factsReadable = true) (hs : launchScopeComplete x = true)
    (hf : x.registry.find? (replayScope x) = some c) (he : exactSavedContent x c = true)
    (_hp : savedPermissionValid x = false) :
    decideCaretakerLaunch x = .replayed c.generation c.registrationId c.status := by
  simp [decideCaretakerLaunch, hr, hs, hf, he]

theorem duplicate_live_exact_coordinate_refuses (x : LaunchInput) (c : LiveCaretaker)
    (hr : x.factsReadable = true) (hs : launchScopeComplete x = true)
    (hn : x.registry.find? (replayScope x) = none) (hi : serviceIsolationValid x = true)
    (hp : savedPermissionValid x = true) (hlr : x.savedLease.readable = true)
    (hl : launchLeaseValid x = true) (hmal : x.registry.any (malformedLiveArea x) = false)
    (hpa : x.savedPermission.approvedAreas.isEmpty = false)
    (hpc : x.savedPermission.approvedAreas.all pathCanonical = true)
    (hg : sameScope x.grantIdentity x.identity = true)
    (hc : sameLiveCoordinate x c = true) (hm : c ∈ x.registry) :
    decideCaretakerLaunch x = .refused "initiative_item_revision_live" := by
  have ha : x.registry.any (sameLiveCoordinate x) = true := List.any_eq_true.mpr ⟨c, hm, hc⟩
  simp [decideCaretakerLaunch, hr, hs, hn, hmal, hpa, hpc, hg, hi, hp, hlr, hl, ha]

theorem permission_valid_binds_areas_id_and_version (p : SavedPermission) (b : PermissionBinding)
    (h : permissionValid p b = true) :
    p.permissionId = b.expectedPermissionId ∧ p.grantVersion = b.expectedGrantVersion ∧
    areasSubset b.approvedAreas p.approvedAreas = true := by
  simp [permissionValid] at h ⊢
  grind

theorem old_generation_cannot_act (x : GenerationFenceInput)
    (hs : sameScope x.recordIdentity x.requestIdentity = true) (hc : identityComplete x.recordIdentity = true)
    (hr : x.requestRegistration.isEmpty = false) (hn : x.replacedRegistrationIds.contains x.requestRegistration = false)
    (hcur : x.hasCurrent = true) (hstale : x.requestGeneration < x.activeGeneration) :
    decideGenerationFence x = .refused "stale_caretaker_generation" := by
  have hnot : x.requestRegistration ∉ x.replacedRegistrationIds := by
    intro hmem
    have := List.contains_iff_mem.mpr hmem
    rw [hn] at this
    contradiction
  simp [decideGenerationFence, hs, hc, hr, hnot, hcur, hstale]

theorem isolation_exact_resources_use_exact_registration (x : EnvironmentIsolationInput)
    (hsi : identityComplete x.service.identity = true)
    (hs : sameScope x.service.identity x.requested = true)
    (hg : sameScope x.requested x.granted = true) (hr : x.service.repository = x.service.identity.repo)
    (hgen : x.generation ≠ 0) (hreg : x.registration.isEmpty = false)
    (hsg : x.savedCaretakerGeneration = x.generation)
    (hsreg : x.savedCaretakerRegistration = x.registration)
    (hdiff : x.registration ≠ x.service.registrationId)
    (hp : permissionValid x.savedPermission (isolationBinding x) = true)
    (hlr : x.savedLease.readable = true)
    (hl : leaseValid x.savedLease x.service x.requested x.nowEpochS = true) :
    decideEnvironmentIsolation x = .allowed (isolationKey x.granted x.generation x.registration) := by
  simp [decideEnvironmentIsolation, hsi, hs, hg, hr, hgen, hreg, hsg, hsreg, hdiff, hp, hlr, hl]

theorem initiative_progress_cannot_complete_without_satisfied_evidence (x : InitiativeProgressStep)
    (hr : x.factsReadable = true) (hsp : sameScope x.identity x.savedIdentity = true)
    (hid : x.initiativeId.isEmpty = false) (hd : x.planDigest.isEmpty = false)
    (hop : x.operationId.isEmpty = false) (hwork : x.workId.isEmpty = false)
    (hk : x.requestKey.isEmpty = false) (hsave : x.savedProgress = none)
    (hp : x.planDigest = x.requestedPlanDigest)
    (hn : x.requiredItemKeys.isEmpty = false) (hne : x.requiredItemKeys.any (fun k => k.isEmpty) = false)
    (hu : uniqueItemKeys x.requiredItemKeys = true)
    (hf : x.requiredItemKeys.any (fun k => match resultFor x k with | some .failed => true | some .cancelled => true | _ => false) = false)
    (hw : x.requiredItemKeys.any (fun k => match resultFor x k with | some .satisfiedResult => false | _ => true) = true) :
    decideInitiativeProgress x = .wait := by
  have hreq : x.requestedPlanDigest.isEmpty = false := by simpa [hp] using hd
  simp [decideInitiativeProgress, hsp, hid, hreq, hop, hwork, hk, hsave, hp, hr, hn, hne, hu, hf, hw]

theorem all_exact_items_advance (x : InitiativeProgressStep)
    (hr : x.factsReadable = true) (hsp : sameScope x.identity x.savedIdentity = true)
    (hid : x.initiativeId.isEmpty = false) (hd : x.planDigest.isEmpty = false)
    (hop : x.operationId.isEmpty = false) (hwork : x.workId.isEmpty = false)
    (hk : x.requestKey.isEmpty = false) (hsave : x.savedProgress = none)
    (hp : x.planDigest = x.requestedPlanDigest)
    (hn : x.requiredItemKeys.isEmpty = false) (hne : x.requiredItemKeys.any (fun k => k.isEmpty) = false)
    (hu : uniqueItemKeys x.requiredItemKeys = true)
    (hf : x.requiredItemKeys.any (fun k => match resultFor x k with | some .failed => true | some .cancelled => true | _ => false) = false)
    (hw : x.requiredItemKeys.any (fun k => match resultFor x k with | some .satisfiedResult => false | _ => true) = false)
    (hl : x.ownedItemResults.length = x.requiredItemKeys.length) :
    decideInitiativeProgress x = .advance := by
  have hreq : x.requestedPlanDigest.isEmpty = false := by simpa [hp] using hd
  simp [decideInitiativeProgress, hsp, hid, hreq, hop, hwork, hk, hsave, hp, hr, hn, hne, hu, hf, hw, hl]

theorem unreadable_never_confirmed_absent (x : VisibleDutyLifecycle) (h : x.fact = .unreadable)
    (hd : x.dutyId.isEmpty = false) : decideVisibleDuty x ≠ .close ∧
    decideVisibleDuty x = (if x.previouslyVisible then .keep else .open x.dutyId) := by
  constructor
  · cases hp : x.previouslyVisible <;> simp [decideVisibleDuty, h, hd, hp]
  · cases hp : x.previouslyVisible <;> simp [decideVisibleDuty, h, hd, hp]

theorem changed_plan_running_cannot_continue_mutate_or_replay (x : RunningPlanInput)
    (hk : x.request.isEmpty = false) (hr : x.running = true)
    (hc : x.admittedPlanDigest ≠ x.currentPlanDigest ∨ x.admittedGraphRevision ≠ x.currentGraphRevision) :
    decideChangedPlanWhileRunning x = .refused "plan_changed_while_running" := by
  simp [decideChangedPlanWhileRunning, hk, hr, hc]

theorem unchanged_running_order_continues (x : RunningPlanInput)
    (hk : x.request.isEmpty = false) (hr : x.running = true)
    (hd : x.admittedPlanDigest = x.currentPlanDigest) (hg : x.admittedGraphRevision = x.currentGraphRevision) :
    decideChangedPlanWhileRunning x = .continue := by
  simp [decideChangedPlanWhileRunning, hk, hr, hd, hg]

end CaretakerGovernance
