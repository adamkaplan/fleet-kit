import GovernanceGraph
import Outcome

/-!
# Governance assignment completion, step 1b (v4)

Source shape: `completeInitiative` from lung commit `43964b74` (refuse unless every child is
terminal); outcome vocabulary from vbm commit `ae2ee815`. FleetKit-specific rules bind that
shape to the `PlanGraph` and to saved facts. Policy lives here; Go is only the IO shell.
-/

namespace GovernanceCompletion

open GovernanceGraph VbmWork

inductive ProofKind where
  | landedCode
  | judged
  | principalAccepted
  deriving DecidableEq, Repr

inductive OperationRole where
  | proposer
  | assessor
  | coder
  | repair
  deriving DecidableEq, Repr

def OperationRole.writes : OperationRole → Bool
  | .coder | .repair => true
  | .proposer | .assessor => false

structure OperationKey where
  assignment : String
  item : String
  itemRevision : String
  role : OperationRole
  runningNumber : Nat
  deriving DecidableEq, Repr

inductive OperationState where
  | active
  | succeeded
  | failed
  | cancelled
  deriving DecidableEq, Repr

structure OperationFact where
  key : OperationKey
  state : OperationState
  workId : String
  resultId : String
  resultDigest : String
  outcome : Outcome
  landedCommit : String
  landingDestination : String
  deriving DecidableEq, Repr

inductive WaitKind where
  | upstreamItem
  | principalDecision
  deriving DecidableEq, Repr

structure BlockFact where
  kind : Kind
  reason : String
  owner : String
  wakeEvent : String
  evidencedWait : Option WaitKind
  claimingActorIsModel : Bool
  backingFactRecorded : Bool
  principalDecisionOpen : Bool
  upstreamItemFinished : Bool
  serviceFailureHistoryRecorded : Bool
  deriving DecidableEq, Repr

structure RequiredItemFacts where
  key : ItemKey
  stableId : String
  criteriaDigest : String
  proofKind : ProofKind
  operationResult : Option OperationFact
  landingDestination : String
  currentDestinationContainsCommit : Bool
  requiredChecksPass : Bool
  savedJudgement : Bool
  criteriaAnswersComplete : Bool
  workActor : String
  acceptanceActor : String
  acceptanceItemRevision : String
  acceptanceCriteriaDigest : String
  secondReaderRequired : Bool
  secondReaderAccepted : Bool
  principalAcceptance : Bool
  principalAcceptanceActor : String
  principalAcceptanceItemRevision : String
  principalAcceptanceCriteriaDigest : String
  cancelledByAuthority : Bool
  blocked : Option BlockFact
  deriving DecidableEq, Repr

/-- The full block record is saved with the item, never reconstructed from claimant words. -/
def commonBaseWait (ownerId wakeEvent : String) : BlockFact := {
  kind := .missingInput, reason := "predecessors have no common verified base",
  owner := ownerId, wakeEvent := wakeEvent, evidencedWait := some .upstreamItem,
  claimingActorIsModel := false, backingFactRecorded := true,
  principalDecisionOpen := false, upstreamItemFinished := false,
  serviceFailureHistoryRecorded := false
}

def blockIsValid (b : BlockFact) : Bool :=
  !b.owner.isEmpty && !b.wakeEvent.isEmpty && !b.reason.isEmpty &&
  (if b.claimingActorIsModel then b.kind.byModel && b.kind != .noProgress
   else b.kind != .noProgress || b.serviceFailureHistoryRecorded) &&
  match b.evidencedWait with
  | none => true
  | some .upstreamItem => b.backingFactRecorded && !b.upstreamItemFinished
  | some .principalDecision => b.backingFactRecorded && b.principalDecisionOpen

inductive ItemDisposition where
  | satisfied
  | open
  | blocked (fact : BlockFact)
  | cancelled
  deriving DecidableEq, Repr

def ItemDisposition.terminal : ItemDisposition → Bool
  | .satisfied | .cancelled => true
  | .open | .blocked _ => false

def successfulWritingResult (f : RequiredItemFacts) : Bool :=
  match f.operationResult with
  | none => false
  | some op => op.state == .succeeded && op.key.item == f.stableId &&
      op.key.itemRevision == f.key.revision && op.key.role.writes &&
      match op.outcome with
      | .done _ | .doneWithAssumptions _ _ => true
      | .blocked _ _ _ | .needsClarification _ _ _ => false

def evidenceSatisfiesProof (f : RequiredItemFacts) : Bool :=
  match f.proofKind with
  | .landedCode =>
      successfulWritingResult f &&
      match f.operationResult with
      | none => false
      | some op => !op.landedCommit.isEmpty &&
          op.landingDestination == f.landingDestination &&
          f.currentDestinationContainsCommit && f.requiredChecksPass
  | .judged =>
      f.savedJudgement && f.criteriaAnswersComplete && !f.workActor.isEmpty &&
      !f.acceptanceActor.isEmpty && f.workActor != f.acceptanceActor &&
      f.acceptanceItemRevision == f.key.revision &&
      f.acceptanceCriteriaDigest == f.criteriaDigest &&
      (!f.secondReaderRequired || f.secondReaderAccepted)
  | .principalAccepted =>
      f.principalAcceptance && !f.principalAcceptanceActor.isEmpty &&
      f.principalAcceptanceItemRevision == f.key.revision &&
      f.principalAcceptanceCriteriaDigest == f.criteriaDigest

def disposition (f : RequiredItemFacts) : ItemDisposition :=
  if f.cancelledByAuthority then .cancelled
  else if evidenceSatisfiesProof f then .satisfied
  else match f.blocked with
    | some b => if blockIsValid b then .blocked b else .open
    | none => .open

def factMatchesItem (it : GovItem) (f : RequiredItemFacts) : Bool :=
  f.stableId == it.id && f.key == it.key && f.criteriaDigest == it.specSha256 &&
  f.landingDestination == it.landingDest

def matchingFacts (it : GovItem) (facts : List RequiredItemFacts) : List RequiredItemFacts :=
  facts.filter (factMatchesItem it)

def factSetIsBound (g : PlanGraph) (facts : List RequiredItemFacts) : Bool :=
  facts.all fun f => g.items.any (fun it => factMatchesItem it f)

def exactRecordsForPlan (g : PlanGraph) (facts : List RequiredItemFacts) : Bool :=
  factSetIsBound g facts && g.items.all (fun it => (matchingFacts it facts).length == 1)

def allRequiredRecordsTerminal (g : PlanGraph) (facts : List RequiredItemFacts) : Bool :=
  exactRecordsForPlan g facts &&
  g.items.all fun it =>
    match matchingFacts it facts with
    | [f] => (disposition f).terminal
    | _ => false

def missingItemNames (g : PlanGraph) (facts : List RequiredItemFacts) : List String :=
  (g.items.filter fun it => (matchingFacts it facts).isEmpty).map (·.id)

def duplicateItemNames (g : PlanGraph) (facts : List RequiredItemFacts) : List String :=
  (g.items.filter fun it => 1 < (matchingFacts it facts).length).map (·.id)

def foreignItemNames (g : PlanGraph) (facts : List RequiredItemFacts) : List String :=
  (facts.filter fun f => !(g.items.any fun it => factMatchesItem it f)).map (·.stableId)

structure SettlementState where
  storedAcceptance : Option (List String)
  deriving DecidableEq, Repr

structure SettlementRequest where
  facts : List RequiredItemFacts
  caretakerStatement : String
  deriving DecidableEq, Repr

structure SettlementDecision where
  accepted : Bool
  repeated : Bool
  refusedItems : List String
  cancelledItems : List String
  errorCode : String
  deriving DecidableEq, Repr

private def stoppedItemNames (g : PlanGraph) (facts : List RequiredItemFacts) : List String :=
  (g.items.filter fun it =>
    match matchingFacts it facts with
    | [f] => !(disposition f).terminal
    | _ => false).map (·.id)

private def cancelledItemNames (g : PlanGraph) (facts : List RequiredItemFacts) : List String :=
  (g.items.filter fun it =>
    match matchingFacts it facts with
    | [f] => disposition f == .cancelled
    | _ => false).map (·.id)

def settle (g : PlanGraph) (state : SettlementState) (request : SettlementRequest) : SettlementDecision :=
  match state.storedAcceptance with
  | some cancelled =>
      { accepted := true, repeated := true, refusedItems := [], cancelledItems := cancelled,
        errorCode := "" }
  | none =>
      if g.items.isEmpty then
        { accepted := false, repeated := false, refusedItems := [], cancelledItems := [],
          errorCode := "assignment_has_no_items" }
      else if !exactRecordsForPlan g request.facts then
        let refused := missingItemNames g request.facts ++ duplicateItemNames g request.facts ++
          foreignItemNames g request.facts
        { accepted := false, repeated := false, refusedItems := refused, cancelledItems := [],
          errorCode := "item_fact_set_invalid" }
      else
        let refused := stoppedItemNames g request.facts
        { accepted := allRequiredRecordsTerminal g request.facts, repeated := false, refusedItems := refused,
          cancelledItems := cancelledItemNames g request.facts,
          errorCode := if refused.isEmpty then "" else "assignment_not_terminal" }

inductive RetryDecision where
  | nextAttempt
  | scheduledRetry
  | failure
  | blockedNoProgress
  deriving DecidableEq, Repr

def RetryDecision.word : RetryDecision → String
  | .nextAttempt => "next_attempt"
  | .scheduledRetry => "scheduled_retry"
  | .failure => "failure"
  | .blockedNoProgress => "blocked_no_progress"

inductive TypedCause where
  | executionFailure
  | checkFailure
  | reviewFailure
  | accessFailure
  | baseMissing
  deriving DecidableEq, Repr

structure FailureFact where
  operationItem : String
  itemRevision : String
  role : OperationRole
  cause : TypedCause
  evidenceDigest : String
  deriving DecidableEq, Repr

structure AttemptHistory where
  failures : List FailureFact
  scheduledRetryKeys : List OperationKey
  deriving DecidableEq, Repr

def changedFactPermitsAttempt (h : AttemptHistory) (next : FailureFact) : Bool :=
  !h.failures.contains next

def nextAttemptDecision (h : AttemptHistory) (key : OperationKey) (next : FailureFact)
    (temporaryPlatformFault : Bool) (wakeTime : Nat) : RetryDecision :=
  if temporaryPlatformFault then
    if h.scheduledRetryKeys.contains key then .failure
    else if wakeTime == 0 then .failure
    else .scheduledRetry
  else if changedFactPermitsAttempt h next then .nextAttempt
  else .blockedNoProgress

def activeWritersFor (ops : List OperationFact) (item : String) : List OperationFact :=
  ops.filter fun op => op.key.item == item && op.state == .active && op.key.role.writes

def atMostOneActiveWriter (ops : List OperationFact) : Bool :=
  ops.all fun op => decide ((activeWritersFor ops op.key.item).length ≤ 1)

def startOperation (ops : List OperationFact) (op : OperationFact) : List OperationFact :=
  if ops.any (fun x => x.key == op.key) ||
      (op.key.role.writes && !(activeWritersFor ops op.key.item).isEmpty) then ops
  else ops ++ [op]

def canStartOperation (ops : List OperationFact) (key : OperationKey) : Bool :=
  !ops.any (fun op => op.key == key) &&
  (!key.role.writes || (activeWritersFor ops key.item).isEmpty)

def resultAlreadyCounted (ops : List OperationFact) (key : OperationKey) (resultId : String) : Bool :=
  ops.any fun op => op.key == key && op.resultId == resultId

/-- Exactly one attested base must contain all predecessor landings. -/
def commonBaseMatchesItem (g : PlanGraph) (evidences : List LandingEvidence)
    (it : GovItem) (base : ResolvedBase) : Bool :=
  baseMatchesItem it base &&
  (edgesFor g.edges it.id).all (edgeSatisfied g evidences [base])

def readyBase (g : PlanGraph) (evidences : List LandingEvidence)
    (bases : List ResolvedBase) (it : GovItem) : Option ResolvedBase :=
  if graphValid g then bases.find? (commonBaseMatchesItem g evidences it) else none

def terminalIdsFromFacts (g : PlanGraph) (facts : List RequiredItemFacts) : List String :=
  (g.items.filter fun it =>
    match matchingFacts it facts with
    | [f] => (disposition f).terminal
    | _ => false).map (·.id)

def readyAndChooseOnCommonBase (g : PlanGraph) (evidences : List LandingEvidence)
    (bases : List ResolvedBase) (facts : List RequiredItemFacts)
    (claimedIds permittedIds : List String) : Option (GovItem × ResolvedBase) :=
  let terminalIds := terminalIdsFromFacts g facts
  let candidates := g.items.filter fun it =>
    !(terminalIds.contains it.id) && !(claimedIds.contains it.id) && permittedIds.contains it.id &&
    (readyBase g evidences bases it).isSome
  (pickBest candidates).bind fun it => (readyBase g evidences bases it).map fun base => (it, base)

structure BoundClaim where
  itemId : String
  operation : OperationKey
  planDigest : String
  graphRevision : Nat
  holderId : String
  holderGeneration : Nat
  resolvedBase : ResolvedBase
  deriving DecidableEq, Repr

def bindClaim (g : PlanGraph) (evidences : List LandingEvidence)
    (bases : List ResolvedBase) (facts : List RequiredItemFacts) (it : GovItem)
    (operation : OperationKey) (holderId : String) (holderGeneration : Nat) : Option BoundClaim :=
  if ((terminalIdsFromFacts g facts).contains it.id || operation.assignment.isEmpty ||
      operation.item != it.id || operation.itemRevision != it.key.revision || !operation.role.writes) then none
  else (readyBase g evidences bases it).map fun base => {
    itemId := it.id, operation := operation, planDigest := g.planDigest,
    graphRevision := g.graphRevision, holderId := holderId,
    holderGeneration := holderGeneration, resolvedBase := base
  }

def orderUsesClaimBase (claim : BoundClaim) (orderBase : ResolvedBase)
    (currentPlanDigest : String) (currentGraphRevision : Nat) : Bool :=
  claim.resolvedBase == orderBase && claim.planDigest == currentPlanDigest &&
  claim.graphRevision == currentGraphRevision

structure CaretakerEndStep where
  executionEnded : Bool
  assignmentOpen : Bool
  survivingDuties : List String
  deriving DecidableEq, Repr

def caretakerEndStep (g : PlanGraph) (facts : List RequiredItemFacts)
    (openDutyIds : List String) : CaretakerEndStep := {
  executionEnded := true
  assignmentOpen := !(allRequiredRecordsTerminal g facts)
  survivingDuties := openDutyIds
}

/-! ## General laws required by step 1b. -/

theorem accepted_non_repeated_has_exact_terminal_record
    (g : PlanGraph) (state : SettlementState) (request : SettlementRequest)
    (hacc : (settle g state request).accepted = true)
    (hrep : (settle g state request).repeated = false) :
    allRequiredRecordsTerminal g request.facts = true := by
  unfold settle at hacc hrep
  cases hs : state.storedAcceptance with
  | some xs => simp [hs] at hrep
  | none =>
      simp only [hs] at hacc hrep
      split at hacc <;> try contradiction
      split at hacc <;> try contradiction
      exact hacc

theorem accepted_non_repeated_names_every_plan_record
    (g : PlanGraph) (state : SettlementState) (request : SettlementRequest)
    (hacc : (settle g state request).accepted = true)
    (hrep : (settle g state request).repeated = false) :
    ∀ it ∈ g.items, ∃ f ∈ request.facts,
      factMatchesItem it f = true ∧ (disposition f).terminal = true := by
  have hall := accepted_non_repeated_has_exact_terminal_record g state request hacc hrep
  intro it hit
  unfold allRequiredRecordsTerminal at hall
  have htail := (Bool.and_eq_true_iff.mp hall).2
  have hone := List.all_eq_true.mp htail it hit
  cases hm : matchingFacts it request.facts with
  | nil => simp [hm] at hone
  | cons f rest =>
      cases rest with
      | nil =>
          have hfmatch : f ∈ matchingFacts it request.facts := by simp [hm]
          have hf := List.mem_filter.mp hfmatch
          exact ⟨f, hf.1, by simpa [matchingFacts] using hf.2, by simpa [hm] using hone⟩
      | cons x xs => simp [hm] at hone

theorem open_blocked_or_missing_is_not_accepted
    (g : PlanGraph) (request : SettlementRequest) (it : GovItem)
    (hit : it ∈ g.items)
    (hbad : matchingFacts it request.facts = [] ∨
      ∃ f ∈ matchingFacts it request.facts, (disposition f).terminal = false) :
    (settle g { storedAcceptance := none } request).accepted = false := by
  have hnot : allRequiredRecordsTerminal g request.facts = false := by
    unfold allRequiredRecordsTerminal
    by_cases hexact : exactRecordsForPlan g request.facts
    · rw [hexact, Bool.true_and]
      apply List.all_eq_false.mpr
      rcases hbad with hmissing | hopen
      · have hlen : (matchingFacts it request.facts).length == 1 := by
          exact List.all_eq_true.mp (Bool.and_eq_true_iff.mp hexact).2 it hit
        simp [hmissing] at hlen
      · obtain ⟨f, hf, hterm⟩ := hopen
        have hlen : (matchingFacts it request.facts).length == 1 := by
          exact List.all_eq_true.mp (Bool.and_eq_true_iff.mp hexact).2 it hit
        cases hm : matchingFacts it request.facts with
        | nil => simp [hm] at hf
        | cons x tail =>
            have htail : tail = [] := by simpa [hm] using hlen
            subst tail
            have hfx : f = x := by simpa [hm] using hf
            subst x
            exact ⟨it, hit, by simp [hm, hterm]⟩
    · simp [hexact]
  by_cases he : g.items = []
  · simp [settle, he]
  · by_cases hexact : exactRecordsForPlan g request.facts = true
    · simp [settle, he, hexact, hnot]
    · simp [settle, he, hexact]

theorem refused_request_then_finished_facts_accepts
    (g : PlanGraph) (openRequest finishedRequest : SettlementRequest)
    (_hrefused : (settle g { storedAcceptance := none } openRequest).accepted = false)
    (hvalid : exactRecordsForPlan g finishedRequest.facts = true)
    (hitems : g.items ≠ [])
    (hterminal : ∀ it ∈ g.items, ∀ f ∈ matchingFacts it finishedRequest.facts,
      (disposition f).terminal = true) :
    (settle g { storedAcceptance := none } finishedRequest).accepted = true := by
  have hcomplete : allRequiredRecordsTerminal g finishedRequest.facts = true := by
    unfold allRequiredRecordsTerminal
    rw [hvalid, Bool.true_and]
    apply List.all_eq_true.mpr
    intro it hit
    have hlen := List.all_eq_true.mp (Bool.and_eq_true_iff.mp hvalid).2 it hit
    cases hm : matchingFacts it finishedRequest.facts with
    | nil => simp [hm] at hlen
    | cons f rest =>
        have htail : rest = [] := by simpa [hm] using hlen
        subst rest
        exact hterminal it hit f (by simp [hm])
  unfold settle
  simp [hitems, hvalid, hcomplete]

theorem caretaker_statement_changes_no_disposition
    (g : PlanGraph) (state : SettlementState) (facts : List RequiredItemFacts) (a b : String) :
    settle g state { facts := facts, caretakerStatement := a } =
      settle g state { facts := facts, caretakerStatement := b } := by
  rfl

theorem judged_or_planning_evidence_never_satisfies_landed_code
    (f : RequiredItemFacts) (hkind : f.proofKind = .landedCode)
    (hjudgedOrPlanning : f.operationResult = none ∨
      ∃ op, f.operationResult = some op ∧
        (op.key.role = .proposer ∨ op.key.role = .assessor)) :
    evidenceSatisfiesProof f = false := by
  rcases hjudgedOrPlanning with hop | ⟨op, hop, hrole⟩
  · simp [evidenceSatisfiesProof, hkind, successfulWritingResult, hop]
  · rcases hrole with hp | hp
    · have hw : op.key.role.writes = false := by simp [OperationRole.writes, hp]
      simp [evidenceSatisfiesProof, hkind, successfulWritingResult, hop, hw]
    · have hw : op.key.role.writes = false := by simp [OperationRole.writes, hp]
      simp [evidenceSatisfiesProof, hkind, successfulWritingResult, hop, hw]

theorem old_fact_in_history_never_allows_attempt (h : AttemptHistory) (f : FailureFact)
    (hseen : f ∈ h.failures) : changedFactPermitsAttempt h f = false := by
  simp [changedFactPermitsAttempt, hseen]

theorem temporary_platform_fault_has_one_timed_scheduled_retry
    (h : AttemptHistory) (key : OperationKey) (f : FailureFact) (wake : Nat)
    (hfirst : key ∉ h.scheduledRetryKeys) (hwake : 0 < wake) :
    nextAttemptDecision h key f true wake = .scheduledRetry ∧
    nextAttemptDecision { h with scheduledRetryKeys := key :: h.scheduledRetryKeys }
      key f true wake = .failure := by
  have hw : (wake == 0) = false := by
    exact beq_eq_false_iff_ne.mpr (Nat.ne_of_gt hwake)
  simp [nextAttemptDecision, hfirst, hw]

theorem start_operation_preserves_single_writer (ops : List OperationFact) (op : OperationFact)
    (hops : atMostOneActiveWriter ops = true)
    (hnoActive : (activeWritersFor ops op.key.item).isEmpty = true) :
    atMostOneActiveWriter (startOperation ops op) = true := by
  by_cases hkey : ops.any (fun x => x.key == op.key) = true
  · simpa [startOperation, hkey] using hops
  have hnone : activeWritersFor ops op.key.item = [] := by
    cases hl : activeWritersFor ops op.key.item with
    | nil => rfl
    | cons y ys => simp [hl] at hnoActive
  have happend : startOperation ops op = ops ++ [op] := by
    simp [startOperation, hkey, hnone]
  rw [happend]
  unfold atMostOneActiveWriter
  apply List.all_eq_true.mpr
  intro x hx
  rw [decide_eq_true_eq]
  unfold activeWritersFor
  rw [List.filter_append]
  cases List.mem_append.mp hx with
  | inl hxold =>
      have hold := of_decide_eq_true (List.all_eq_true.mp hops x hxold)
      by_cases same : x.key.item = op.key.item
      · rw [show (ops.filter fun y =>
            y.key.item == x.key.item && y.state == .active && y.key.role.writes) = [] by
              simpa [activeWritersFor, same] using hnone]
        by_cases hnewWriter : op.state = .active ∧ op.key.role.writes = true
        · simp [hnewWriter, same]
        · simp [hnewWriter, same]
      · have hopItem : (op.key.item == x.key.item) = false := by
          simp only [beq_eq_false_iff_ne, ne_eq]
          exact fun h => same h.symm
        rw [show ([op].filter fun y =>
            y.key.item == x.key.item && y.state == .active && y.key.role.writes) = [] by
              simp [hopItem]]
        simpa [activeWritersFor] using hold
  | inr hxnew =>
      have hxop : x = op := by simpa using hxnew
      subst x
      rw [show (ops.filter fun y =>
          y.key.item == op.key.item && y.state == .active && y.key.role.writes) = [] by
            simpa [activeWritersFor] using hnone]
      by_cases hnewWriter : op.state = .active ∧ op.key.role.writes = true
      · simp [hnewWriter]
      · simp [hnewWriter]

theorem ready_choice_has_one_base_for_all_predecessors
    (g : PlanGraph) (evidences : List LandingEvidence) (bases : List ResolvedBase)
    (facts : List RequiredItemFacts) (claimed permitted : List String)
    (it : GovItem) (base : ResolvedBase)
    (h : readyAndChooseOnCommonBase g evidences bases facts claimed permitted = some (it, base)) :
    readyBase g evidences bases it = some base ∧
    (edgesFor g.edges it.id).all (edgeSatisfied g evidences [base]) = true := by
  unfold readyAndChooseOnCommonBase at h
  simp only [Option.bind_eq_some_iff, Option.map_eq_some_iff] at h
  obtain ⟨chosen, hpick, base', hready, hid⟩ := h
  have : chosen = it ∧ base' = base := by simpa using hid
  rcases this with ⟨rfl, rfl⟩
  exact ⟨hready, by
    unfold readyBase at hready
    split at hready <;> try contradiction
    have hfound := List.find?_some hready
    exact (Bool.and_eq_true_iff.mp hfound).2⟩

theorem ready_order_is_accepted_only_on_bound_base
    (g : PlanGraph) (evidences : List LandingEvidence) (bases : List ResolvedBase)
    (facts : List RequiredItemFacts) (it : GovItem) (op : OperationKey)
    (holder : String) (generation : Nat) (claim : BoundClaim)
    (hclaim : bindClaim g evidences bases facts it op holder generation = some claim) :
    orderUsesClaimBase claim claim.resolvedBase g.planDigest g.graphRevision = true := by
  unfold bindClaim at hclaim
  split at hclaim <;> try contradiction
  simp only [Option.map_eq_some_iff] at hclaim
  obtain ⟨base, _, hclaim⟩ := hclaim
  subst claim
  simp [orderUsesClaimBase]

theorem caretaker_end_keeps_assignment_and_duties
    (g : PlanGraph) (facts : List RequiredItemFacts) (duties : List String)
    (hopen : allRequiredRecordsTerminal g facts = false) :
    let step := caretakerEndStep g facts duties
    step.executionEnded = true ∧ step.assignmentOpen = true ∧ step.survivingDuties = duties := by
  simp [caretakerEndStep, hopen]

end GovernanceCompletion
