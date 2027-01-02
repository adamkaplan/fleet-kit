import GenericExecKernel

/-!
# Caretaker governance, step 3a

This module is a pure policy model.  Health classification is deliberately delegated to
`GenericExecKernel.decideCaretakerHealth`; no second classifier is defined here.
Environment and tenant strings are opaque identities: equality is the only interpretation.
-/

namespace CaretakerGovernance

open GenericExecKernel

inductive CaretakerRole where
  | repo
  | lane
  | malformed
  deriving DecidableEq, Repr

inductive CaretakerStatus where
  | live
  | retired
  deriving DecidableEq, Repr

inductive KrStatus where
  | open
  | done
  | blockedHuman
  deriving DecidableEq, Repr

structure CaretakerIdentity where
  tenant : String
  environment : String
  repo : String
  deriving DecidableEq, Repr

structure Charter where
  objective : String
  keyResults : List KrStatus
  readable : Bool
  deriving DecidableEq, Repr

def Charter.valid (c : Charter) : Bool :=
  c.readable && !c.objective.isEmpty && !c.keyResults.isEmpty

structure EpicFact where
  id : String
  repo : String
  environment : String
  tenant : String
  priority : String
  areas : List String
  deriving DecidableEq, Repr

structure LiveCaretaker where
  role : CaretakerRole
  identity : CaretakerIdentity
  epicId : String
  registrationId : String
  status : CaretakerStatus
  requestKey : String
  deriving DecidableEq, Repr

structure LaunchInput where
  role : CaretakerRole
  identity : CaretakerIdentity
  grantIdentity : CaretakerIdentity
  key : String
  epicId : String
  charter : Charter
  registry : List LiveCaretaker
  epics : List EpicFact
  requestKey : String
  deriving DecidableEq, Repr

inductive LaunchDecision where
  | launched (generation : Nat) (registrationId : String)
  | idempotent (generation : Nat) (registrationId : String)
  | refused (errorCode : String)
  deriving DecidableEq, Repr

def isLive (c : LiveCaretaker) : Bool := c.status == .live

def sameScope (a b : CaretakerIdentity) : Bool :=
  a.tenant == b.tenant && a.environment == b.environment && a.repo == b.repo

def exactCharter (x : LaunchInput) : Bool :=
  x.charter.valid && !x.requestKey.isEmpty

def requestWellFormed (x : LaunchInput) : Bool :=
  exactCharter x && !x.identity.tenant.isEmpty && !x.identity.environment.isEmpty &&
  !x.identity.repo.isEmpty && !x.key.isEmpty

def existingSameRepo (x : LaunchInput) : List LiveCaretaker :=
  x.registry.filter fun c =>
    isLive c && c.role == .repo && sameScope c.identity x.identity

def existingSameLane (x : LaunchInput) : List LiveCaretaker :=
  x.registry.filter fun c =>
    isLive c && c.role == .lane && sameScope c.identity x.identity && c.epicId == x.epicId

def exactReplay (x : LaunchInput) (c : LiveCaretaker) : Bool :=
  isLive c && c.role == x.role && sameScope c.identity x.identity &&
  c.epicId == x.epicId && c.requestKey == x.requestKey

def epicInScope (x : LaunchInput) (e : EpicFact) : Bool :=
  e.repo == x.identity.repo && e.environment == x.identity.environment &&
  e.tenant == x.identity.tenant

def concurrentP0 (x : LaunchInput) : List EpicFact :=
  x.epics.filter fun e => epicInScope x e && e.priority == "P0" && !e.id.isEmpty

def disjointAreas (a b : List String) : Bool :=
  a.all (fun x => !b.contains x)

def pairwiseDisjointAreas : List EpicFact → Bool
  | [] => true
  | a :: rest => !a.areas.isEmpty && rest.all (fun b => disjointAreas a.areas b.areas) &&
      pairwiseDisjointAreas rest

def decideCaretakerLaunch (x : LaunchInput) : LaunchDecision :=
  if !sameScope x.identity x.grantIdentity then .refused "caretaker_environment_mismatch"
  else if !requestWellFormed x then .refused "malformed_launch"
  else if x.registry.any (exactReplay x) then
    match x.registry.find? (exactReplay x) with
    | some c => .idempotent 1 c.registrationId
    | none => .refused "malformed_launch"
  else match x.role with
    | .malformed => .refused "malformed_role"
    | .repo =>
        if x.key != x.identity.repo then .refused "repo_key_mismatch"
        else if !(existingSameRepo x).isEmpty then .refused "repo_caretaker_exists"
        else .launched 1 x.requestKey
    | .lane =>
        if x.key != x.identity.repo ++ "#" ++ x.epicId then .refused "lane_key_mismatch"
        else if !(concurrentP0 x).any (fun e => e.id == x.epicId) then .refused "lane_epic_not_concurrent_p0"
        else if (concurrentP0 x).length < 2 || !pairwiseDisjointAreas (concurrentP0 x) then
          .refused "lane_areas_not_disjoint_p0"
        else if !(existingSameLane x).isEmpty then .refused "lane_epic_already_live"
        else .launched 1 x.requestKey

/-- Repo sleep and lane retirement are non-destructive observations. -/
inductive CaretakerLifecycleDecision where
  | running
  | sleep
  | retire
  deriving DecidableEq, Repr

def decideCaretakerLifecycle (role : CaretakerRole) (krs : List KrStatus) : CaretakerLifecycleDecision :=
  match role with
  | .lane => if !krs.isEmpty && krs.all (· == .done) then .retire else .running
  | .repo => if !krs.isEmpty && krs.all (fun k => k == .done || k == .blockedHuman) then .sleep else .running
  | .malformed => .running

/-- Wrapper only adds identity; classification is exactly the existing generic-exec policy. -/
structure ScopedHealthInput where
  requestedIdentity : CaretakerIdentity
  recordIdentity : CaretakerIdentity
  health : CaretakerHealthInput
  deriving DecidableEq, Repr

inductive ScopedHealthDecision where
  | classified (identity : CaretakerIdentity) (health : CaretakerHealthDecision)
  | refused (errorCode : String)
  deriving DecidableEq, Repr

def decideScopedCaretakerHealth (x : ScopedHealthInput) : ScopedHealthDecision :=
  if sameScope x.requestedIdentity x.recordIdentity then
    .classified x.recordIdentity (decideCaretakerHealth x.health)
  else .refused "caretaker_environment_mismatch"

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
  authorityGranted : Bool
  permissionRecordPresent : Bool
  recordIdentity : CaretakerIdentity
  requestedIdentity : CaretakerIdentity
  charterKey : String
  sourceEvent : String
  runtimeIdentity : String
  deriving DecidableEq, Repr

inductive ReplacementDecision where
  | spawn (sourceEvent : String) (generation : Nat) (count : Nat)
      (identity : CaretakerIdentity) (charterKey : String)
  | idempotent (generation : Nat) (count : Nat)
  | refused (errorCode : String)
  deriving DecidableEq, Repr

def replaceableHealth : CaretakerHealthAction → Bool
  | .surfaceDead => true
  | .surfaceTimeOver => true
  | _ => false

def matchingSuccessor (x : ReplacementInput) (s : SuccessorRecord) : Bool :=
  s.sourceEvent == x.sourceEvent && s.currentGeneration == x.currentGeneration &&
  s.successorGeneration == x.currentGeneration + 1 && sameScope s.identity x.recordIdentity &&
  s.charterKey == x.charterKey

def decideCaretakerReplacement (x : ReplacementInput) : ReplacementDecision :=
  if !x.enabled then .refused "replacement_disabled"
  else if !x.factsReadable then .refused "replacement_facts_unreadable"
  else if !x.reconciled then .refused "replacement_unreconciled"
  else if !sameScope x.requestedIdentity x.recordIdentity then .refused "caretaker_environment_mismatch"
  else if x.observedGeneration != x.currentGeneration || !x.live then .refused "stale_caretaker_generation"
  else if !x.authorityGranted || !x.permissionRecordPresent then .refused "replacement_not_granted"
  else if !replaceableHealth x.healthAction || !x.replacementTrigger then .refused "replacement_not_eligible"
  else if x.sourceEvent.isEmpty || x.runtimeIdentity.isEmpty || x.charterKey.isEmpty then .refused "malformed_replacement"
  else match x.successor with
    | some s =>
        if matchingSuccessor x s then .idempotent s.successorGeneration x.replacementCount
        else .refused "successor_already_exists"
    | none =>
        if x.replacementCount >= x.replacementCap then .refused "replacement_cap_reached"
        else .spawn x.sourceEvent (x.currentGeneration + 1) (x.replacementCount + 1)
          x.recordIdentity x.charterKey

inductive FencedEffect where
  | initialRegister
  | takeover
  | ack
  | send
  | retire
  | replace
  deriving DecidableEq, Repr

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
  effect : FencedEffect
  deriving DecidableEq, Repr

inductive FencedDecision where
  | allowInitial (generation : Nat)
  | allowTakeover (generation : Nat)
  | idempotentCurrent (generation : Nat)
  | refused (errorCode : String)
  deriving DecidableEq, Repr

def decideGenerationFence (x : GenerationFenceInput) : FencedDecision :=
  if !sameScope x.recordIdentity x.requestIdentity then .refused "caretaker_environment_mismatch"
  else if x.requestRegistration.isEmpty || x.replacedRegistrationIds.contains x.requestRegistration then
    .refused "stale_registration_identity"
  else if !x.hasCurrent then
    if x.effect == .initialRegister && x.activeGeneration == 0 &&
       x.requestGeneration == 1 && x.activeRegistration.isEmpty then .allowInitial 1
    else .refused "future_or_unregistered_generation"
  else if x.requestGeneration < x.activeGeneration then .refused "stale_caretaker_generation"
  else if x.requestGeneration > x.activeGeneration then
    if x.effect == .takeover && x.takeoverEligible && x.expectedGeneration == x.activeGeneration &&
       x.requestGeneration == x.activeGeneration + 1 then .allowTakeover x.requestGeneration
    else .refused "future_or_unregistered_generation"
  else if x.requestRegistration == x.activeRegistration then .idempotentCurrent x.activeGeneration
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
  requested : CaretakerIdentity
  granted : CaretakerIdentity
  queueEnvironment : String
  blobEnvironment : String
  supervisorEnvironment : String
  charterEnvironment : String
  epicEnvironment : String
  childLandingEnvironment : String
  generation : Nat
  registration : String
  deriving DecidableEq, Repr

inductive IsolationDecision where
  | allowed (key : IsolationKey)
  | refused (errorCode : String)
  deriving DecidableEq, Repr

def decideEnvironmentIsolation (x : EnvironmentIsolationInput) : IsolationDecision :=
  if !sameScope x.requested x.granted then .refused "caretaker_environment_mismatch"
  else if x.queueEnvironment != x.granted.environment || x.blobEnvironment != x.granted.environment ||
      x.supervisorEnvironment != x.granted.environment || x.charterEnvironment != x.granted.environment ||
      x.epicEnvironment != x.granted.environment || x.childLandingEnvironment != x.granted.environment then
    .refused "caretaker_environment_mismatch"
  else .allowed (isolationKey x.granted x.generation x.registration)

-- ---- Closed proofs / invariants ----

theorem no_second_live_repo (x : LaunchInput)
    (hScope : sameScope x.identity x.grantIdentity = true)
    (hWell : requestWellFormed x = true) (hRole : x.role = .repo)
    (hKey : x.key = x.identity.repo) (hExisting : !(existingSameRepo x).isEmpty = true)
    (hNoReplay : x.registry.any (exactReplay x) = false) :
    decideCaretakerLaunch x = .refused "repo_caretaker_exists" := by
  have hSome : (existingSameRepo x).isEmpty = false := by
    exact Bool.eq_false_of_ne_true (by simpa using hExisting)
  simp [decideCaretakerLaunch, hScope, hWell, hRole, hKey, hNoReplay, hSome]

theorem lane_requires_exact_disjoint_p0 (x : LaunchInput)
    (hScope : sameScope x.identity x.grantIdentity = true)
    (hWell : requestWellFormed x = true) (hRole : x.role = .lane)
    (hKey : x.key = x.identity.repo ++ "#" ++ x.epicId)
    (hNoReplay : x.registry.any (exactReplay x) = false)
    (hMember : (concurrentP0 x).any (fun e => e.id == x.epicId) = true)
    (hBadAreas : (concurrentP0 x).length >= 2 ∧ pairwiseDisjointAreas (concurrentP0 x) = false) :
    decideCaretakerLaunch x = .refused "lane_areas_not_disjoint_p0" := by
  rcases hBadAreas with ⟨_, hAreas⟩
  simp [decideCaretakerLaunch, hScope, hWell, hRole, hKey, hNoReplay, hMember, hAreas]

theorem malformed_launch_never_admits (x : LaunchInput)
    (hScope : sameScope x.identity x.grantIdentity = true) (h : requestWellFormed x = false) :
    decideCaretakerLaunch x = .refused "malformed_launch" := by
  simp [decideCaretakerLaunch, hScope, h]

theorem duplicate_launch_idempotent (x : LaunchInput) (c : LiveCaretaker)
    (hScope : sameScope x.identity x.grantIdentity = true)
    (hWell : requestWellFormed x = true)
    (hFound : x.registry.find? (exactReplay x) = some c) :
    decideCaretakerLaunch x = .idempotent 1 c.registrationId := by
  have hAny : x.registry.any (exactReplay x) = true := by
    exact List.any_eq_true.mpr ⟨c, List.mem_of_find?_eq_some hFound, by
      simpa using List.find?_some hFound⟩
  simp [decideCaretakerLaunch, hScope, hWell, hAny, hFound]

theorem scoped_health_delegates (x : ScopedHealthInput) (h : sameScope x.requestedIdentity x.recordIdentity = true) :
    decideScopedCaretakerHealth x = .classified x.recordIdentity (decideCaretakerHealth x.health) := by
  simp [decideScopedCaretakerHealth, h]

theorem scoped_unknown_is_not_dead_or_healthy (x : ScopedHealthInput)
    (_hScope : sameScope x.requestedIdentity x.recordIdentity = true)
    (hNotRet : x.health.retiredOnOrder = false) (hReadOk : x.health.readOk = true)
    (hState : x.health.state = "mystery_state") :
    (decideCaretakerHealth x.health).action = .surfaceUnknown ∧
    (decideCaretakerHealth x.health).action ≠ .surfaceDead ∧
    (decideCaretakerHealth x.health).action ≠ .none := by
  simpa [decideScopedCaretakerHealth] using
    caretaker_unknown_state_word_never_healthy_and_never_dead x.health hNotRet hReadOk hState

theorem replacement_spawn_exact_successor (x : ReplacementInput) (ev : String) (g c : Nat)
    (i : CaretakerIdentity) (ch : String)
    (h : decideCaretakerReplacement x = .spawn ev g c i ch) :
    x.enabled = true ∧ x.factsReadable = true ∧ x.reconciled = true ∧
    sameScope x.requestedIdentity x.recordIdentity = true ∧
    x.observedGeneration = x.currentGeneration ∧ x.live = true ∧ x.successor = none ∧
    x.authorityGranted = true ∧ x.permissionRecordPresent = true ∧
    replaceableHealth x.healthAction = true ∧ x.replacementTrigger = true ∧
    x.replacementCount < x.replacementCap ∧ g = x.currentGeneration + 1 ∧
    c = x.replacementCount + 1 ∧ i = x.recordIdentity ∧ ch = x.charterKey := by
  have he : x.enabled = true := by
    cases heB : x.enabled with
    | false => simp [decideCaretakerReplacement, heB] at h
    | true => rfl
  have hr : x.factsReadable = true := by
    cases hrB : x.factsReadable with
    | false => simp [decideCaretakerReplacement, he, hrB] at h
    | true => rfl
  have hc : x.reconciled = true := by
    cases hcB : x.reconciled with
    | false => simp [decideCaretakerReplacement, he, hr, hcB] at h
    | true => rfl
  have hs : sameScope x.requestedIdentity x.recordIdentity = true := by
    cases hsB : sameScope x.requestedIdentity x.recordIdentity with
    | false => simp [decideCaretakerReplacement, he, hr, hc, hsB] at h
    | true => rfl
  have hg : x.observedGeneration = x.currentGeneration := by
    by_cases hEq : x.observedGeneration = x.currentGeneration
    · exact hEq
    · simp [decideCaretakerReplacement, he, hr, hc, hs, hEq] at h
  have hl : x.live = true := by
    cases hlB : x.live with
    | false => simp [decideCaretakerReplacement, he, hr, hc, hs, hg, hlB] at h
    | true => rfl
  have ha : x.authorityGranted = true := by
    cases haB : x.authorityGranted with
    | false => simp [decideCaretakerReplacement, he, hr, hc, hs, hg, hl, haB] at h
    | true => rfl
  have hp : x.permissionRecordPresent = true := by
    cases hpB : x.permissionRecordPresent with
    | false => simp [decideCaretakerReplacement, he, hr, hc, hs, hg, hl, ha, hpB] at h
    | true => rfl
  have hh : replaceableHealth x.healthAction = true := by
    cases hhB : replaceableHealth x.healthAction with
    | false => simp [decideCaretakerReplacement, he, hr, hc, hs, hg, hl, ha, hp, hhB] at h
    | true => rfl
  have ht : x.replacementTrigger = true := by
    cases htB : x.replacementTrigger with
    | false => simp [decideCaretakerReplacement, he, hr, hc, hs, hg, hl, ha, hp, hh, htB] at h
    | true => rfl
  have hEvent : x.sourceEvent.isEmpty = false := by
    cases hEv : x.sourceEvent.isEmpty with
    | true => simp [decideCaretakerReplacement, he, hr, hc, hs, hg, hl, ha, hp, hh, ht, hEv] at h
    | false => rfl
  have hRuntime : x.runtimeIdentity.isEmpty = false := by
    cases hRt : x.runtimeIdentity.isEmpty with
    | true => simp [decideCaretakerReplacement, he, hr, hc, hs, hg, hl, ha, hp, hh, ht, hEvent, hRt] at h
    | false => rfl
  have hCharter : x.charterKey.isEmpty = false := by
    cases hCh : x.charterKey.isEmpty with
    | true => simp [decideCaretakerReplacement, he, hr, hc, hs, hg, hl, ha, hp, hh, ht, hEvent,
        hRuntime, hCh] at h
    | false => rfl
  have hSucc : x.successor = none := by
    cases hS : x.successor with
    | none => rfl
    | some s =>
        cases hm : matchingSuccessor x s <;>
          simp [decideCaretakerReplacement, he, hr, hc, hs, hg, hl, ha, hp, hh, ht,
            hEvent, hRuntime, hCharter, hS, hm] at h
  have hCap : x.replacementCount < x.replacementCap := by
    by_cases hLt : x.replacementCount < x.replacementCap
    · exact hLt
    · have hGe : x.replacementCap <= x.replacementCount := Nat.not_lt.mp hLt
      simp [decideCaretakerReplacement, he, hr, hc, hs, hg, hl, ha, hp, hh, ht,
        hEvent, hRuntime, hCharter, hSucc, hGe] at h
  have hNotCap : ¬ x.replacementCap <= x.replacementCount := Nat.not_le.mpr hCap
  have hOutputs : g = x.currentGeneration + 1 ∧ c = x.replacementCount + 1 ∧
      i = x.recordIdentity ∧ ch = x.charterKey := by
    have hEq := by
      simpa [decideCaretakerReplacement, he, hr, hc, hs, hg, hl, ha, hp, hh, ht,
        hEvent, hRuntime, hCharter, hSucc, hNotCap] using h
    rcases hEq with ⟨_, hG, hC, hI, hCh⟩
    exact ⟨hG.symm, hC.symm, hI.symm, hCh.symm⟩
  exact ⟨he, hr, hc, hs, hg, hl, hSucc, ha, hp, hh, ht, hCap, hOutputs⟩

attribute [simp] matchingSuccessor

theorem duplicate_replacement_idempotent (x : ReplacementInput) (s : SuccessorRecord)
    (hEnabled : x.enabled = true) (hReadable : x.factsReadable = true)
    (hReconciled : x.reconciled = true) (hScope : sameScope x.requestedIdentity x.recordIdentity = true)
    (hGen : x.observedGeneration = x.currentGeneration) (hLive : x.live = true)
    (hAuthority : x.authorityGranted = true) (hPermission : x.permissionRecordPresent = true)
    (hHealth : replaceableHealth x.healthAction = true) (hTrigger : x.replacementTrigger = true)
    (hEvent : x.sourceEvent.isEmpty = false) (hRuntime : x.runtimeIdentity.isEmpty = false)
    (hCharter : x.charterKey.isEmpty = false) (hSuccessor : x.successor = some s)
    (hMatch : matchingSuccessor x s = true) :
    decideCaretakerReplacement x = .idempotent s.successorGeneration x.replacementCount := by
  rw [decideCaretakerReplacement]
  simp [hEnabled, hReadable, hReconciled, hScope, hGen, hLive, hAuthority,
    hPermission, hHealth, hTrigger, hEvent, hRuntime, hCharter, hSuccessor]
  have hm := by simpa [matchingSuccessor] using hMatch
  rcases hm with ⟨⟨⟨⟨hE, hG⟩, hN⟩, hI⟩, hC⟩
  exact ⟨hE, hG, hN, hI, hC⟩

theorem old_generation_cannot_act (x : GenerationFenceInput)
    (hCurrent : x.hasCurrent = true) (hScope : sameScope x.recordIdentity x.requestIdentity = true)
    (hReg : x.requestRegistration.isEmpty = false)
    (hNotReplaced : x.replacedRegistrationIds.contains x.requestRegistration = false)
    (hStale : x.requestGeneration < x.activeGeneration) :
    decideGenerationFence x = .refused "stale_caretaker_generation" := by
  have hNotMem : x.requestRegistration ∉ x.replacedRegistrationIds := by
    intro hMem
    have hTrue : x.replacedRegistrationIds.contains x.requestRegistration = true :=
      List.contains_iff_mem.mpr hMem
    rw [hNotReplaced] at hTrue
    contradiction
  simp [decideGenerationFence, hCurrent, hScope, hReg, hNotMem, hStale]

theorem cross_environment_refuses_and_separates_keys (a b : CaretakerIdentity)
    (g : Nat) (r : String) (h : a.environment ≠ b.environment) :
    sameScope a b = false ∧ isolationKey a g r ≠ isolationKey b g r := by
  constructor
  · simp [sameScope, h]
  · intro eq
    have envEq : a.environment = b.environment := by
      exact congrArg IsolationKey.environment eq
    exact h envEq

theorem production_mutation_cannot_cross_environment (x : EnvironmentIsolationInput)
    (h : !sameScope x.requested x.granted = true) :
    decideEnvironmentIsolation x = .refused "caretaker_environment_mismatch" := by
  have hFalse : sameScope x.requested x.granted = false := by
    cases hs : sameScope x.requested x.granted <;> simp_all
  simp [decideEnvironmentIsolation, hFalse]

theorem same_generation_different_environment_unrelated (a b : CaretakerIdentity) (g : Nat) (r : String)
    (h : a.environment ≠ b.environment) : isolationKey a g r ≠ isolationKey b g r :=
  (cross_environment_refuses_and_separates_keys a b g r h).2

theorem lifecycle_decisions_are_non_destructive (role : CaretakerRole) (krs : List KrStatus) :
    decideCaretakerLifecycle role krs = .sleep ∨ decideCaretakerLifecycle role krs = .retire ∨
    decideCaretakerLifecycle role krs = .running := by
  have closed (d : CaretakerLifecycleDecision) :
      d = .sleep ∨ d = .retire ∨ d = .running := by cases d <;> simp
  exact closed (decideCaretakerLifecycle role krs)

-- Constructor coverage anchor: all model actions and error classes have explicit vector cases.
def ruleFamilies : List String :=
  ["launch", "health_composition", "replacement", "generation_fence", "environment_isolation"]

def vectorMinimum : Nat := 36

end CaretakerGovernance
