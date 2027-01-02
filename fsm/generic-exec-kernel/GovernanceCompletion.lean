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
  operationResults : List OperationFact
  landingDestination : String
  checkedDestination : String
  checkedCommit : String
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
  /-- The service passes this principal from the saved mandate together with that mandate's digest. -/
  savedMandatePrincipal : String
  principalAcceptanceActor : String
  principalAcceptanceItemRevision : String
  principalAcceptanceCriteriaDigest : String
  cancelledByAuthority : Bool
  cancellationActor : String
  cancellationItemRevision : String
  cancellationCriteriaDigest : String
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

def successfulWritingOperation (f : RequiredItemFacts) (op : OperationFact) : Bool :=
  op.state == .succeeded && op.key.item == f.stableId &&
  op.key.itemRevision == f.key.revision && op.key.role.writes &&
  match op.outcome with
  | .done _ | .doneWithAssumptions _ _ => true
  | .blocked _ _ _ | .needsClarification _ _ _ => false

def successfulWritingResult (f : RequiredItemFacts) : Bool :=
  f.operationResults.any (successfulWritingOperation f)

def itemHasActiveOperation (f : RequiredItemFacts) : Bool :=
  f.operationResults.any fun op => op.key.item == f.stableId && op.state == .active

def evidenceSatisfiesProof (f : RequiredItemFacts) : Bool :=
  match f.proofKind with
  | .landedCode =>
      f.operationResults.any fun op => successfulWritingOperation f op &&
        !op.landedCommit.isEmpty && op.landedCommit == f.checkedCommit &&
        op.landingDestination == f.landingDestination &&
        f.checkedDestination == f.landingDestination && f.currentDestinationContainsCommit &&
        f.requiredChecksPass
  | .judged =>
      f.savedJudgement && f.criteriaAnswersComplete && !f.workActor.isEmpty &&
      !f.acceptanceActor.isEmpty && f.workActor != f.acceptanceActor &&
      f.acceptanceItemRevision == f.key.revision &&
      f.acceptanceCriteriaDigest == f.criteriaDigest &&
      (!f.secondReaderRequired || f.secondReaderAccepted)
  | .principalAccepted =>
      f.principalAcceptance && !f.savedMandatePrincipal.isEmpty &&
      f.principalAcceptanceActor == f.savedMandatePrincipal &&
      f.principalAcceptanceItemRevision == f.key.revision &&
      f.principalAcceptanceCriteriaDigest == f.criteriaDigest

def evidenceSatisfiesProofFor (assignment : String) (f : RequiredItemFacts) : Bool :=
  match f.proofKind with
  | .landedCode =>
      f.operationResults.any fun op => op.key.assignment == assignment &&
        successfulWritingOperation f op && !op.landedCommit.isEmpty &&
        op.landedCommit == f.checkedCommit && op.landingDestination == f.landingDestination &&
        f.checkedDestination == f.landingDestination && f.currentDestinationContainsCommit &&
        f.requiredChecksPass
  | .judged => evidenceSatisfiesProof f
  | .principalAccepted => evidenceSatisfiesProof f

def cancellationValid (f : RequiredItemFacts) : Bool :=
  f.cancelledByAuthority && !f.savedMandatePrincipal.isEmpty &&
    f.cancellationActor == f.savedMandatePrincipal &&
    f.cancellationItemRevision == f.key.revision &&
    f.cancellationCriteriaDigest == f.criteriaDigest

def disposition (f : RequiredItemFacts) : ItemDisposition :=
  if itemHasActiveOperation f then .open
  else if cancellationValid f then .cancelled
  else if evidenceSatisfiesProof f then .satisfied
  else match f.blocked with
    | some b => if blockIsValid b then .blocked b else .open
    | none => .open

def dispositionFor (assignment : String) (f : RequiredItemFacts) : ItemDisposition :=
  if itemHasActiveOperation f then .open
  else if cancellationValid f then .cancelled
  else if evidenceSatisfiesProofFor assignment f then .satisfied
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
    | [f] => (dispositionFor g.assignment f).terminal
    | _ => false

def missingItemNames (g : PlanGraph) (facts : List RequiredItemFacts) : List String :=
  (g.items.filter fun it => (matchingFacts it facts).isEmpty).map (·.id)

def duplicateItemNames (g : PlanGraph) (facts : List RequiredItemFacts) : List String :=
  (g.items.filter fun it => 1 < (matchingFacts it facts).length).map (·.id)

def foreignItemNames (g : PlanGraph) (facts : List RequiredItemFacts) : List String :=
  (facts.filter fun f => !(g.items.any fun it => factMatchesItem it f)).map (·.stableId)

structure StoredAcceptance where
  assignment : String
  planDigest : String
  graphRevision : Nat
  itemDigests : List (String × String × String)
  cancelledItems : List String
  deriving DecidableEq, Repr

structure SettlementState where
  storedAcceptance : Option StoredAcceptance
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
    | [f] => !(dispositionFor g.assignment f).terminal
    | _ => false).map (·.id)

private def cancelledItemNames (g : PlanGraph) (facts : List RequiredItemFacts) : List String :=
  (g.items.filter fun it =>
    match matchingFacts it facts with
    | [f] => dispositionFor g.assignment f == .cancelled
    | _ => false).map (·.id)

def itemDigestSet (g : PlanGraph) : List (String × String × String) :=
  g.items.map fun it => (it.id, it.key.revision, it.specSha256)

def acceptanceMatchesPlan (g : PlanGraph) (a : StoredAcceptance) : Bool :=
  a.assignment == g.assignment && a.planDigest == g.planDigest &&
  a.graphRevision == g.graphRevision && a.itemDigests == itemDigestSet g

private def settleFresh (g : PlanGraph) (request : SettlementRequest) : SettlementDecision :=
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

def settle (g : PlanGraph) (state : SettlementState) (request : SettlementRequest) : SettlementDecision :=
  match state.storedAcceptance with
  | some acceptance =>
      if acceptanceMatchesPlan g acceptance then
        { accepted := true, repeated := true, refusedItems := [], cancelledItems := acceptance.cancelledItems,
          errorCode := "" }
      else settleFresh g request
  | none => settleFresh g request

inductive RetryDecision where
  | nextAttempt
  | scheduledRetry
  | failure
  | blockedNoProgress
  | operationMismatch
  | operationOrderInvalid
  deriving DecidableEq, Repr

def RetryDecision.word : RetryDecision → String
  | .nextAttempt => "next_attempt"
  | .scheduledRetry => "scheduled_retry"
  | .failure => "failure"
  | .blockedNoProgress => "blocked_no_progress"
  | .operationMismatch => "operation_mismatch"
  | .operationOrderInvalid => "failure_operation_order_invalid"

inductive TypedCause where
  | executionFailure
  | checkFailure
  | reviewFailure
  | accessFailure
  | baseMissing
  deriving DecidableEq, Repr

structure FailureFact where
  operationAssignment : String
  operationItem : String
  itemRevision : String
  role : OperationRole
  runningNumber : Nat
  cause : TypedCause
  checkOrRule : String
  failingTarget : String
  evidenceDigest : String
  deriving DecidableEq, Repr

structure AttemptHistory where
  failures : List FailureFact
  scheduledRetryAssignments : List (String × String × String × OperationRole)
  deriving DecidableEq, Repr

/-- Logical failure identity. Running number and evidence digest are attempt evidence, not identity. -/
def failureIdentity (f : FailureFact) :
    String × String × String × OperationRole × TypedCause × String × String :=
  (f.operationAssignment, f.operationItem, f.itemRevision, f.role,
    f.cause, f.checkOrRule, f.failingTarget)

def changedFactPermitsAttempt (h : AttemptHistory) (next : FailureFact) : Bool :=
  !h.failures.any (fun old => failureIdentity old == failureIdentity next)

def retryIdentity (key : OperationKey) : String × String × String × OperationRole :=
  (key.assignment, key.item, key.itemRevision, key.role)

def failureMatchesOperation (key : OperationKey) (f : FailureFact) : Bool :=
  f.operationAssignment == key.assignment && f.operationItem == key.item &&
    f.itemRevision == key.itemRevision && f.role == key.role

def failurePrecedesOperation (key : OperationKey) (f : FailureFact) : Bool :=
  f.runningNumber <= key.runningNumber

def nextAttemptDecision (h : AttemptHistory) (key : OperationKey) (next : FailureFact)
    (temporaryPlatformFault : Bool) (wakeTime : Nat) : RetryDecision :=
  if !failureMatchesOperation key next then .operationMismatch
  else if !failurePrecedesOperation key next then .operationOrderInvalid
  else if temporaryPlatformFault then
    if h.scheduledRetryAssignments.contains (retryIdentity key) then .failure
    else if wakeTime == 0 then .failure
    else .scheduledRetry
  else if changedFactPermitsAttempt h next then .nextAttempt
  else .blockedNoProgress

def matchingOperationNumbers (facts : List RequiredItemFacts) (key : OperationKey) : List Nat :=
  (facts.flatMap (·.operationResults)).filterMap fun op =>
    if op.key.assignment == key.assignment && op.key.item == key.item &&
        op.key.itemRevision == key.itemRevision && op.key.role == key.role then
      some op.key.runningNumber
    else none

def nextRunningNumber (facts : List RequiredItemFacts) (key : OperationKey) : Nat :=
  (matchingOperationNumbers facts key).foldl max 0 + 1

def resultAlreadyCounted (ops : List OperationFact) (key : OperationKey) (resultId : String) : Bool :=
  ops.any fun op => op.key == key && op.resultId == resultId

/-- A predecessor fact closes an edge only while its own successful writing result is
    still satisfied, and only for the exact commit contained in this common base. -/
def factSatisfiesEdge (g : PlanGraph) (facts : List RequiredItemFacts)
    (base : ResolvedBase) (e : LandingEdge) : Bool :=
  match findItem g.items e.predecessor with
  | none => false
  | some pred => match matchingFacts pred facts with
    | [f] => dispositionFor g.assignment f == .satisfied &&
        match f.proofKind with
        | .landedCode => f.operationResults.any fun op =>
            op.key.assignment == g.assignment && successfulWritingOperation f op &&
            !op.landedCommit.isEmpty && op.landedCommit == f.checkedCommit &&
            op.landingDestination == f.landingDestination &&
            f.checkedDestination == f.landingDestination &&
            f.landingDestination == e.requiredLandingDest &&
            f.currentDestinationContainsCommit && f.requiredChecksPass &&
            base.ancestry.any fun a => a.verified && a.repo == e.requiredRepo &&
              a.destination == op.landingDestination &&
              a.destination == e.requiredLandingDest && a.landedCommit == f.checkedCommit &&
              a.baseTip == base.tip
        | .judged | .principalAccepted => true
    | _ => false

def commonBaseMatchesFacts (g : PlanGraph) (facts : List RequiredItemFacts)
    (it : GovItem) (base : ResolvedBase) : Bool :=
  baseMatchesItem it base && (edgesFor g.edges it.id).all (factSatisfiesEdge g facts base)

/-- Exactly one fact-backed base must contain all predecessor terminal proofs. -/
def readyBaseFromFacts (g : PlanGraph) (facts : List RequiredItemFacts)
    (bases : List ResolvedBase) (it : GovItem) : Option ResolvedBase :=
  if graphValid g && exactRecordsForPlan g facts then
    bases.find? (commonBaseMatchesFacts g facts it)
  else none

def terminalIdsFromFacts (g : PlanGraph) (facts : List RequiredItemFacts) : List String :=
  (g.items.filter fun it =>
    match matchingFacts it facts with
    | [f] => (dispositionFor g.assignment f).terminal
    | _ => false).map (·.id)

def readyAndChooseOnCommonBase (g : PlanGraph) (_evidences : List LandingEvidence)
    (bases : List ResolvedBase) (facts : List RequiredItemFacts)
    (claimedIds permittedIds : List String) : Option (GovItem × ResolvedBase) :=
  if !exactRecordsForPlan g facts then none
  else
  let terminalIds := terminalIdsFromFacts g facts
  let candidates := g.items.filter fun it =>
    !(terminalIds.contains it.id) && !(claimedIds.contains it.id) && permittedIds.contains it.id &&
    (readyBaseFromFacts g facts bases it).isSome
  (pickBest candidates).bind fun it => (readyBaseFromFacts g facts bases it).map fun base => (it, base)

structure BoundClaim where
  itemId : String
  operation : OperationKey
  planDigest : String
  graphRevision : Nat
  holderId : String
  holderGeneration : Nat
  resolvedBase : ResolvedBase
  deriving DecidableEq, Repr

def bindClaim (g : PlanGraph) (_evidences : List LandingEvidence)
    (bases : List ResolvedBase) (facts : List RequiredItemFacts) (it : GovItem)
    (operation : OperationKey) (holderId : String) (holderGeneration : Nat) : Option BoundClaim :=
  if (!exactRecordsForPlan g facts || (terminalIdsFromFacts g facts).contains it.id || operation.assignment != g.assignment ||
      operation.item != it.id || operation.itemRevision != it.key.revision) then none
  else
    (readyBaseFromFacts g facts (bases.filter fun base => base.operation == operation) it).map fun base => {
      itemId := it.id, operation := operation, planDigest := g.planDigest,
      graphRevision := g.graphRevision, holderId := holderId,
      holderGeneration := holderGeneration, resolvedBase := base
    }

def orderUsesClaimBase (claim : BoundClaim) (orderBase : ResolvedBase)
    (currentPlanDigest : String) (currentGraphRevision : Nat) : Bool :=
  claim.resolvedBase == orderBase && claim.planDigest == currentPlanDigest &&
  claim.graphRevision == currentGraphRevision

/-! ## General laws required by step 1b. -/

theorem accepted_non_repeated_has_exact_terminal_record
    (g : PlanGraph) (state : SettlementState) (request : SettlementRequest)
    (hacc : (settle g state request).accepted = true)
    (hrep : (settle g state request).repeated = false) :
    allRequiredRecordsTerminal g request.facts = true := by
  unfold settle at hacc hrep
  cases hs : state.storedAcceptance with
  | some acceptance =>
      simp only [hs] at hacc hrep
      split at hrep <;> try contradiction
      unfold settleFresh at hacc
      split at hacc <;> try contradiction
      split at hacc <;> try contradiction
      split at hacc <;> try contradiction
      exact hacc
  | none =>
      simp only [hs] at hacc hrep
      unfold settleFresh at hacc
      split at hacc <;> try contradiction
      split at hacc <;> try contradiction
      exact hacc

theorem accepted_non_repeated_names_every_plan_record
    (g : PlanGraph) (state : SettlementState) (request : SettlementRequest)
    (hacc : (settle g state request).accepted = true)
    (hrep : (settle g state request).repeated = false) :
    ∀ it ∈ g.items, ∃ f ∈ request.facts,
      factMatchesItem it f = true ∧ (dispositionFor g.assignment f).terminal = true := by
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
      ∃ f ∈ matchingFacts it request.facts, (dispositionFor g.assignment f).terminal = false) :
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
  · simp [settle, settleFresh, he]
  · by_cases hexact : exactRecordsForPlan g request.facts = true
    · simp [settle, settleFresh, he, hexact, hnot]
    · simp [settle, settleFresh, he, hexact]

theorem refused_request_then_finished_facts_accepts
    (g : PlanGraph) (openRequest finishedRequest : SettlementRequest)
    (_hrefused : (settle g { storedAcceptance := none } openRequest).accepted = false)
    (hvalid : exactRecordsForPlan g finishedRequest.facts = true)
    (hitems : g.items ≠ [])
    (hterminal : ∀ it ∈ g.items, ∀ f ∈ matchingFacts it finishedRequest.facts,
      (dispositionFor g.assignment f).terminal = true) :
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
  simp [settleFresh, hitems, hvalid, hcomplete]

theorem caretaker_statement_changes_no_disposition
    (g : PlanGraph) (state : SettlementState) (facts : List RequiredItemFacts) (a b : String) :
    settle g state { facts := facts, caretakerStatement := a } =
      settle g state { facts := facts, caretakerStatement := b } := by
  rfl

theorem judged_or_planning_evidence_never_satisfies_landed_code
    (f : RequiredItemFacts) (hkind : f.proofKind = .landedCode)
    (hroles : ∀ op ∈ f.operationResults,
      op.key.role = .proposer ∨ op.key.role = .assessor) :
    evidenceSatisfiesProof f = false := by
  unfold evidenceSatisfiesProof
  rw [hkind]
  apply List.any_eq_false.mpr
  intro op hop
  have hr := hroles op hop
  have hw : op.key.role.writes = false := by
    rcases hr with hr | hr <;> simp [OperationRole.writes, hr]
  simp [successfulWritingOperation, hw]

theorem old_fact_in_history_never_allows_attempt (h : AttemptHistory) (f : FailureFact)
    (hseen : f ∈ h.failures) : changedFactPermitsAttempt h f = false := by
  simp [changedFactPermitsAttempt]
  exact ⟨f, hseen, rfl⟩

theorem same_identity_in_history_blocks_next_attempt
    (h : AttemptHistory) (key : OperationKey) (next old : FailureFact)
    (hseen : old ∈ h.failures) (hsame : failureIdentity old = failureIdentity next)
    (hbound : failureMatchesOperation key next = true)
    (horder : failurePrecedesOperation key next = true) :
    nextAttemptDecision h key next false 0 = .blockedNoProgress := by
  have hchanged : changedFactPermitsAttempt h next = false := by
    simp [changedFactPermitsAttempt]
    exact ⟨old, hseen, hsame⟩
  simp [nextAttemptDecision, hbound, horder, hchanged]

theorem temporary_platform_fault_has_one_timed_scheduled_retry
    (h : AttemptHistory) (key : OperationKey) (f : FailureFact) (wake : Nat)
    (hbound : failureMatchesOperation key f = true)
    (horder : failurePrecedesOperation key f = true)
    (hfirst : retryIdentity key ∉ h.scheduledRetryAssignments) (hwake : 0 < wake) :
    nextAttemptDecision h key f true wake = .scheduledRetry ∧
    nextAttemptDecision { h with scheduledRetryAssignments := retryIdentity key :: h.scheduledRetryAssignments }
      key f true wake = .failure := by
  have hw : (wake == 0) = false := by
    exact beq_eq_false_iff_ne.mpr (Nat.ne_of_gt hwake)
  simp [nextAttemptDecision, hbound, horder, hfirst, hw]

theorem retry_identity_ignores_running_number
    (a b : OperationKey)
    (ha : a.assignment = b.assignment) (hi : a.item = b.item)
    (hr : a.itemRevision = b.itemRevision) (hrole : a.role = b.role) :
    retryIdentity a = retryIdentity b := by
  simp [retryIdentity, ha, hi, hr, hrole]

theorem scheduled_retry_cap_survives_running_number_change
    (h : AttemptHistory) (a b : OperationKey) (f : FailureFact) (wake : Nat)
    (hs : retryIdentity a = retryIdentity b)
    (hbound : failureMatchesOperation b f = true)
    (horder : failurePrecedesOperation b f = true) :
    nextAttemptDecision { h with scheduledRetryAssignments := retryIdentity a :: h.scheduledRetryAssignments }
      b f true wake = .failure := by
  simp [nextAttemptDecision, hbound, horder, hs]

theorem stored_acceptance_different_assignment_does_not_match (g : PlanGraph)
    (a : StoredAcceptance) (hdiff : a.assignment ≠ g.assignment) :
    acceptanceMatchesPlan g a = false := by
  simp [acceptanceMatchesPlan, hdiff]

theorem reopened_predecessor_does_not_satisfy_edge
    (g : PlanGraph) (facts : List RequiredItemFacts) (base : ResolvedBase)
    (e : LandingEdge) (pred : GovItem) (f : RequiredItemFacts)
    (hpred : findItem g.items e.predecessor = some pred)
    (hm : matchingFacts pred facts = [f]) (hopen : dispositionFor g.assignment f = .open) :
    factSatisfiesEdge g facts base e = false := by
  simp [factSatisfiesEdge, hpred, hm, hopen]

theorem accepted_landed_edge_uses_checked_commit_in_base
    (g : PlanGraph) (facts : List RequiredItemFacts) (base : ResolvedBase)
    (e : LandingEdge) (pred : GovItem) (f : RequiredItemFacts)
    (hpred : findItem g.items e.predecessor = some pred)
    (hm : matchingFacts pred facts = [f]) (hkind : f.proofKind = .landedCode)
    (haccepted : factSatisfiesEdge g facts base e = true) :
    ∃ op ∈ f.operationResults, op.landedCommit = f.checkedCommit ∧
      op.landingDestination = e.requiredLandingDest ∧
      ∃ a ∈ base.ancestry, a.repo = e.requiredRepo ∧
        a.destination = e.requiredLandingDest ∧ a.landedCommit = f.checkedCommit ∧
        a.baseTip = base.tip := by
  simp [factSatisfiesEdge, hpred, hm, hkind, List.any_eq_true,
    Bool.and_eq_true, beq_iff_eq] at haccepted
  rcases haccepted with ⟨_, op, hop, hoperation⟩
  rcases hoperation with ⟨hprefix9, hancestry⟩
  rcases hprefix9 with ⟨hprefix8, _⟩
  rcases hprefix8 with ⟨hprefix7, _⟩
  rcases hprefix7 with ⟨hprefix6, hdestEdge⟩
  rcases hprefix6 with ⟨hprefix5, _⟩
  rcases hprefix5 with ⟨hprefix4, hopDestFact⟩
  rcases hprefix4 with ⟨_, hopChecked⟩
  rcases hancestry with ⟨a, ha, hancestryFact⟩
  rcases hancestryFact with ⟨hancestry5, habaseTip⟩
  rcases hancestry5 with ⟨hancestry4, hacommit⟩
  rcases hancestry4 with ⟨hancestry3, hadestEdge⟩
  rcases hancestry3 with ⟨hancestry2, _⟩
  rcases hancestry2 with ⟨_, harepo⟩
  exact ⟨op, hop, hopChecked, hopDestFact.trans hdestEdge,
    a, ha, harepo, hadestEdge, hacommit, habaseTip⟩

theorem no_saved_principal_record_refuses_principal_acceptance_and_cancellation
    (f : RequiredItemFacts) (hp : f.proofKind = .principalAccepted)
    (hsaved : f.savedMandatePrincipal = "") :
    evidenceSatisfiesProof f = false ∧ disposition f ≠ .cancelled := by
  constructor
  · simp [evidenceSatisfiesProof, hp, hsaved]
  · have hc : cancellationValid f = false := by simp [cancellationValid, hsaved]
    by_cases ha : itemHasActiveOperation f = true
    · simp [disposition, ha]
    · by_cases he : evidenceSatisfiesProof f = true
      · simp [disposition, hc, ha, he]
      · cases hb : f.blocked with
        | none => simp [disposition, hc, ha, he, hb]
        | some b =>
            by_cases hv : blockIsValid b = true <;>
              simp [disposition, hc, ha, he, hb, hv]

theorem order_base_accepted_equals_saved_claim_base
    (claim : BoundClaim) (orderBase : ResolvedBase) (plan : String) (revision : Nat)
    (h : orderUsesClaimBase claim orderBase plan revision = true) :
    orderBase = claim.resolvedBase := by
  have h12 := (Bool.and_eq_true_iff.mp h).1
  have h1 := (Bool.and_eq_true_iff.mp h12).1
  exact Eq.symm (beq_iff_eq.mp h1)

theorem ready_choice_has_one_base_for_all_predecessors
    (g : PlanGraph) (evidences : List LandingEvidence) (bases : List ResolvedBase)
    (facts : List RequiredItemFacts) (claimed permitted : List String)
    (it : GovItem) (base : ResolvedBase)
    (h : readyAndChooseOnCommonBase g evidences bases facts claimed permitted = some (it, base)) :
    readyBaseFromFacts g facts bases it = some base ∧
    (edgesFor g.edges it.id).all (factSatisfiesEdge g facts base) = true := by
  unfold readyAndChooseOnCommonBase at h
  split at h <;> try contradiction
  simp only [Option.bind_eq_some_iff, Option.map_eq_some_iff] at h
  obtain ⟨chosen, hpick, base', hready, hid⟩ := h
  have : chosen = it ∧ base' = base := by simpa using hid
  rcases this with ⟨rfl, rfl⟩
  exact ⟨hready, by
    unfold readyBaseFromFacts at hready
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

end GovernanceCompletion
