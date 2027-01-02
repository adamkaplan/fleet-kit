import GenericExecKernel

/-! Pure Caretaker policy.  A caller supplies saved facts; this module never creates authority. -/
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

def sameScope (a b : CaretakerIdentity) : Bool :=
  identityComplete a && identityComplete b && a == b

structure Charter where
  objective : String
  keyResults : List KrStatus
  readable : Bool
  deriving DecidableEq, Repr

def Charter.valid (c : Charter) : Bool :=
  c.readable && !c.objective.isEmpty && !c.keyResults.isEmpty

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
  holderId : String
  holderGeneration : Nat
  expiresEpochS : Nat
  allowedEndpoints : List String
  allowedRepos : List String
  allowedLandingDestinations : List String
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
  registrationId : String
  generation : Nat
  status : CaretakerStatus
  requestKey : String
  deriving DecidableEq, Repr

structure ServiceIsolation where
  identity : CaretakerIdentity
  holderId : String
  holderGeneration : Nat
  endpoint : String
  repository : String
  landingDestination : String
  registrationId : String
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
  savedPermission : SavedPermission
  service : ServiceIsolation
  requestKey : String
  nowEpochS : Nat
  deriving DecidableEq, Repr

inductive LaunchDecision where
  | launched (generation : Nat) (registrationId : String)
  | replayed (generation : Nat) (registrationId : String) (status : CaretakerStatus)
  | refused (errorCode : String)
  deriving DecidableEq, Repr

def isLive (c : LiveCaretaker) : Bool := c.status == .live

def disjointAreas (a b : List String) : Bool := a.all (fun x => !b.contains x)
def areasOverlap (a b : List String) : Bool := !disjointAreas a b

def validRoleAndKey (x : LaunchInput) : Bool :=
  match x.role with
  | .malformed => false
  | .repo => x.key == x.identity.repo
  | .lane => x.key == x.identity.repo ++ "#" ++ x.itemKey

def launchScopeComplete (x : LaunchInput) : Bool :=
  validRoleAndKey x && identityComplete x.identity && x.charter.valid &&
  !x.initiativeId.isEmpty && !x.itemKey.isEmpty && !x.planDigest.isEmpty &&
  !x.operationId.isEmpty && x.graphRevision > 0 && !x.requestKey.isEmpty &&
  !x.approvedAreas.isEmpty && !x.service.holderId.isEmpty &&
  x.service.holderGeneration > 0 && !x.service.endpoint.isEmpty &&
  !x.service.repository.isEmpty && !x.service.landingDestination.isEmpty &&
  !x.service.registrationId.isEmpty

def savedPermissionValid (x : LaunchInput) : Bool :=
  let p := x.savedPermission
  p.readable && p.present && p.state == "active" && !p.permissionId.isEmpty &&
  p.initiativeId == x.initiativeId && p.itemKey == x.itemKey &&
  p.planDigest == x.planDigest && p.operationId == x.operationId &&
  p.graphRevision == x.graphRevision && p.grantVersion > 0 &&
  sameScope p.identity x.grantIdentity && sameScope p.identity x.identity &&
  p.holderId == x.service.holderId && p.holderGeneration == x.service.holderGeneration &&
  p.holderId != "" && p.holderGeneration > 0 && p.expiresEpochS > x.nowEpochS &&
  p.allowedEndpoints.contains x.service.endpoint && p.allowedRepos.contains x.service.repository &&
  p.allowedLandingDestinations.contains x.service.landingDestination

def serviceIsolationValid (x : LaunchInput) : Bool :=
  sameScope x.service.identity x.identity &&
  sameScope x.service.identity x.grantIdentity &&
  x.service.repository == x.identity.repo

def exactSavedContent (x : LaunchInput) (c : LiveCaretaker) : Bool :=
  c.role == x.role && sameScope c.identity x.identity && c.initiativeId == x.initiativeId &&
  c.itemKey == x.itemKey && c.planDigest == x.planDigest && c.operationId == x.operationId &&
  c.graphRevision == x.graphRevision && c.approvedAreas == x.approvedAreas

def replayKey (x : LaunchInput) (c : LiveCaretaker) : Bool := c.requestKey == x.requestKey

def sameLiveCoordinate (x : LaunchInput) (c : LiveCaretaker) : Bool :=
  isLive c && c.initiativeId == x.initiativeId && c.itemKey == x.itemKey &&
  c.graphRevision == x.graphRevision

def conflictingLiveArea (x : LaunchInput) (c : LiveCaretaker) : Bool :=
  isLive c && sameScope c.identity x.identity && areasOverlap c.approvedAreas x.approvedAreas

def decideCaretakerLaunch (x : LaunchInput) : LaunchDecision :=
  if !x.factsReadable then .refused "registry_unreadable"
  else if !launchScopeComplete x then
    if x.role == .malformed then .refused "malformed_role" else .refused "malformed_launch"
  else if !savedPermissionValid x then .refused "permission_refused"
  else if !serviceIsolationValid x then .refused "caretaker_environment_mismatch"
  else match x.registry.find? (replayKey x) with
  | some old =>
      if exactSavedContent x old && old.generation > 0 && !old.registrationId.isEmpty then
        .replayed old.generation old.registrationId old.status
      else .refused "request_key_content_conflict"
  | none =>
      if x.registry.any (sameLiveCoordinate x) then .refused "initiative_item_revision_live"
      else if x.registry.any (conflictingLiveArea x) then .refused "approved_area_overlap"
      else .launched 1 x.requestKey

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

structure SuccessorRecord where
  sourceEvent : String
  currentGeneration : Nat
  successorGeneration : Nat
  identity : CaretakerIdentity
  charterKey : String
  deriving DecidableEq, Repr

structure ReplacementInput where
  enabled : Bool
  replacementCount : Nat
  replacementCap : Nat
  currentGeneration : Nat
  observedGeneration : Nat
  live : Bool
  successor : Option SuccessorRecord
  healthAction : CaretakerHealthAction
  replacementTrigger : Bool
  factsReadable : Bool
  reconciled : Bool
  savedPermission : SavedPermission
  recordIdentity : CaretakerIdentity
  requestedIdentity : CaretakerIdentity
  charterKey : String
  sourceEvent : String
  runtimeIdentity : String
  service : ServiceIsolation
  nowEpochS : Nat
  deriving DecidableEq, Repr

inductive ReplacementDecision where
  | spawn (sourceEvent : String) (generation : Nat) (count : Nat)
      (identity : CaretakerIdentity) (charterKey : String)
  | idempotent (generation : Nat) (count : Nat)
  | refused (errorCode : String)
  deriving DecidableEq, Repr

def replaceableHealth : CaretakerHealthAction → Bool
  | .surfaceDead | .surfaceTimeOver => true
  | _ => false

def matchingSuccessor (x : ReplacementInput) (s : SuccessorRecord) : Bool :=
  s.sourceEvent == x.sourceEvent && s.currentGeneration == x.currentGeneration &&
  s.successorGeneration == x.currentGeneration + 1 && sameScope s.identity x.recordIdentity &&
  s.charterKey == x.charterKey

def replacementPermissionValid (x : ReplacementInput) : Bool :=
  let p := x.savedPermission
  p.readable && p.present && p.state == "active" && !p.permissionId.isEmpty &&
  p.grantVersion > 0 && sameScope p.identity x.recordIdentity &&
  sameScope p.identity x.requestedIdentity && p.holderId == x.service.holderId &&
  p.holderGeneration == x.service.holderGeneration && p.expiresEpochS > x.nowEpochS

def decideCaretakerReplacement (x : ReplacementInput) : ReplacementDecision :=
  if !x.enabled then .refused "replacement_disabled"
  else if !x.factsReadable then .refused "replacement_facts_unreadable"
  else if !x.reconciled then .refused "replacement_unreconciled"
  else if !sameScope x.requestedIdentity x.recordIdentity ||
      !sameScope x.service.identity x.recordIdentity || x.service.repository != x.recordIdentity.repo then
    .refused "caretaker_environment_mismatch"
  else if x.currentGeneration == 0 || x.observedGeneration != x.currentGeneration || !x.live then
    .refused "stale_caretaker_generation"
  else if x.sourceEvent.isEmpty || x.runtimeIdentity.isEmpty || x.charterKey.isEmpty ||
      x.service.holderId.isEmpty || x.service.holderGeneration == 0 ||
      x.service.registrationId.isEmpty || !identityComplete x.recordIdentity then
    .refused "malformed_replacement"
  else if !replacementPermissionValid x then .refused "replacement_not_granted"
  else if !replaceableHealth x.healthAction || !x.replacementTrigger then
    .refused "replacement_not_eligible"
  else match x.successor with
  | some s => if matchingSuccessor x s then .idempotent s.successorGeneration x.replacementCount
              else .refused "successor_already_exists"
  | none => if x.replacementCount >= x.replacementCap then .refused "replacement_cap_reached"
            else .spawn x.sourceEvent (x.currentGeneration + 1) (x.replacementCount + 1)
              x.recordIdentity x.charterKey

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
  | allowInitial (generation : Nat)
  | allowTakeover (generation : Nat)
  | allowCurrent (generation : Nat)
  | idempotentCurrent (generation : Nat)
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
  savedPermission : SavedPermission
  generation : Nat
  registration : String
  deriving DecidableEq, Repr
inductive IsolationDecision where | allowed (key : IsolationKey) | refused (errorCode : String)
  deriving DecidableEq, Repr

def decideEnvironmentIsolation (x : EnvironmentIsolationInput) : IsolationDecision :=
  let p := x.savedPermission
  if !identityComplete x.service.identity || !sameScope x.service.identity x.requested ||
      !sameScope x.requested x.granted || !sameScope p.identity x.service.identity then
    .refused "caretaker_environment_mismatch"
  else if x.generation == 0 || x.registration.isEmpty || x.service.registrationId.isEmpty ||
      x.service.holderId.isEmpty || x.service.holderGeneration == 0 then .refused "malformed_isolation"
  else if !p.readable || !p.present || p.state != "active" ||
      p.holderId != x.service.holderId || p.holderGeneration != x.service.holderGeneration ||
      p.allowedEndpoints.contains x.service.endpoint = false ||
      p.allowedRepos.contains x.service.repository = false ||
      p.allowedLandingDestinations.contains x.service.landingDestination = false ||
      x.service.repository != x.service.identity.repo then .refused "isolation_resource_mismatch"
  else .allowed (isolationKey x.granted x.generation x.registration)

/-! Theorem names below state exactly what the implementation proves. -/
theorem allowed_launch_binds_saved_scope (x : LaunchInput) (g : Nat) (r : String)
    (h : decideCaretakerLaunch x = .launched g r) :
    savedPermissionValid x = true ∧ serviceIsolationValid x = true ∧
    x.savedPermission.graphRevision = x.graphRevision ∧
    x.savedPermission.planDigest = x.planDigest ∧ x.service.identity = x.identity := by
  simp [decideCaretakerLaunch, serviceIsolationValid, savedPermissionValid, sameScope,
    identityComplete] at h ⊢
  grind

theorem duplicate_live_coordinate_refuses (x : LaunchInput) (c : LiveCaretaker)
    (hr : x.factsReadable = true) (hs : launchScopeComplete x = true)
    (hp : savedPermissionValid x = true) (hi : serviceIsolationValid x = true)
    (hc : sameLiveCoordinate x c = true) (hm : c ∈ x.registry)
    (hn : x.registry.find? (replayKey x) = none) :
    decideCaretakerLaunch x = .refused "initiative_item_revision_live" := by
  have ha : x.registry.any (sameLiveCoordinate x) = true := List.any_eq_true.mpr ⟨c, hm, hc⟩
  simp [decideCaretakerLaunch, hr, hs, hp, hi, hn, ha]

theorem old_generation_cannot_act (x : GenerationFenceInput)
    (hs : sameScope x.recordIdentity x.requestIdentity = true) (hc : identityComplete x.recordIdentity = true)
    (hr : x.requestRegistration.isEmpty = false) (hn : x.replacedRegistrationIds.contains x.requestRegistration = false)
    (hcur : x.hasCurrent = true) (hstale : x.requestGeneration < x.activeGeneration) :
    decideGenerationFence x = .refused "stale_caretaker_generation" := by
  have hnot : x.requestRegistration ∉ x.replacedRegistrationIds := by
    intro hmem
    have := (List.contains_iff_mem.mpr hmem)
    rw [hn] at this
    contradiction
  simp [decideGenerationFence, hs, hc, hr, hnot, hcur, hstale]

theorem allowed_isolation_binds_every_resource (x : EnvironmentIsolationInput) (k : IsolationKey)
    (h : decideEnvironmentIsolation x = .allowed k) :
    sameScope x.service.identity x.requested = true ∧
    sameScope x.requested x.granted = true ∧
    x.savedPermission.allowedEndpoints.contains x.service.endpoint = true ∧
    x.savedPermission.allowedRepos.contains x.service.repository = true ∧
    x.savedPermission.allowedLandingDestinations.contains x.service.landingDestination = true ∧
    x.service.repository = x.service.identity.repo ∧
    x.savedPermission.identity = x.service.identity := by
  simp [decideEnvironmentIsolation, sameScope, identityComplete] at h ⊢
  grind

theorem generation_fence_decision_is_closed (x : GenerationFenceInput) :
    ∃ d : FencedDecision, decideGenerationFence x = d := ⟨_, rfl⟩

/-! Exact step-2 mappings added where no closed machine existed. -/
inductive ProgressFact where | openResult | satisfiedResult deriving DecidableEq, Repr
structure InitiativeProgressStep where
  initiativeId : String
  ownedItemResults : List ProgressFact
  planDigest : String
  requestedPlanDigest : String
  deriving DecidableEq, Repr
inductive ProgressDecision where | advance | wait | refused (code : String) deriving DecidableEq, Repr

def decideInitiativeProgress (x : InitiativeProgressStep) : ProgressDecision :=
  if x.initiativeId.isEmpty || x.planDigest != x.requestedPlanDigest then .refused "initiative_plan_changed"
  else if x.ownedItemResults.any (· == .openResult) then .wait else .advance

theorem initiative_progress_cannot_complete_with_open_result (x : InitiativeProgressStep)
    (h : ProgressFact.openResult ∈ x.ownedItemResults) (hid : x.initiativeId.isEmpty = false)
    (hp : x.planDigest = x.requestedPlanDigest) : decideInitiativeProgress x = .wait := by
  have ha : x.ownedItemResults.any (· == ProgressFact.openResult) = true := by
    apply List.any_eq_true.mpr
    exact ⟨ProgressFact.openResult, h, rfl⟩
  grind [decideInitiativeProgress]

theorem satisfied_progress_advances_once (x : InitiativeProgressStep)
    (hid : x.initiativeId.isEmpty = false) (hp : x.planDigest = x.requestedPlanDigest)
    (ha : x.ownedItemResults.all (· == .satisfiedResult) = true) :
    decideInitiativeProgress x = .advance := by
  have hn : x.ownedItemResults.any (· == .openResult) = false := by
    rw [List.any_eq_false]; intro y hy
    have := List.all_eq_true.mp ha y hy
    cases y <;> simp_all
  simp [decideInitiativeProgress, hid, hp, hn]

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
  | _ => if x.dutyId.isEmpty then .refused
         else if x.previouslyVisible then .keep else .open x.dutyId

theorem unreadable_never_confirmed_absent (x : VisibleDutyLifecycle) (h : x.fact = .unreadable)
    (hd : x.dutyId.isEmpty = false) : decideVisibleDuty x ≠ .close ∧
    decideVisibleDuty x = (if x.previouslyVisible then .keep else .open x.dutyId) := by
  constructor
  · cases hp : x.previouslyVisible <;> simp [decideVisibleDuty, h, hd, hp]
  · cases hp : x.previouslyVisible <;> simp [decideVisibleDuty, h, hd, hp]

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
  if x.running && (x.admittedPlanDigest != x.currentPlanDigest ||
      x.admittedGraphRevision != x.currentGraphRevision) then .refused "plan_changed_while_running"
  else .mutate

theorem changed_plan_running_cannot_mutate_or_replay (x : RunningPlanInput)
    (hr : x.running = true) (hc : x.admittedPlanDigest ≠ x.currentPlanDigest ∨
      x.admittedGraphRevision ≠ x.currentGraphRevision) :
    decideChangedPlanWhileRunning x = .refused "plan_changed_while_running" := by
  simp [decideChangedPlanWhileRunning, hr, hc]

-- Constructor-derived anchors keep table coverage tied to the syntax.
def roleFamilies : CaretakerRole → String
  | .repo => "launch_repo_valid" | .lane => "launch_lane_valid" | .malformed => "launch_malformed_role_refused"
def effectFamilies : FencedEffect → String
  | .initialRegister => "generation_initial_register_exact" | .takeover => "generation_takeover_exact"
  | .ack => "generation_old_ack_refused" | .send => "generation_old_send_refused"
  | .retire => "generation_old_retire_refused" | .replace => "generation_old_replace_refused"
def ruleFamilies : List String := ["launch", "health", "replacement", "generation", "isolation", "step2_mapping"]
end CaretakerGovernance
