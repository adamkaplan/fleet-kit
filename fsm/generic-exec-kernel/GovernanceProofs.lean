import GenericExecKernel
import MandateGovernance
import GovernanceGraph
import GovernanceCompletion
import GovernanceStep

/-!
# GovernanceProofs — Governance Laws, Witnesses & Red-on-Previous-Head Cases

The `counterexample_issue_N_*` witnesses are intentionally absent or false on the original
step-1 head.  Each has a matching JSON vector in `governance-vectors.json` (except field
absence, whose counterexample necessarily lives in the JSON parser and Go caller tests).

No `sorry`, `admit`, custom `axiom`, or warning suppression is used.
-/

namespace GovernanceProofs

open GenericExecKernel
open MandateGovernance
open GovernanceGraph
open GovernanceCompletion
open GovernanceStep

/-! ## Synthetic initiative and exact task identities -/

def itemA : GovItem := {
  id := "A"
  key := { goal := "goal-revision-1", commission := "commission-A", revision := "revision-1" }
  priority := 1
  repo := "acme-org/widget-service"
  requiredBaseRef := "refs/heads/main"
  landingDest := "refs/heads/main"
  specSha256 := "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
}

def itemB : GovItem := {
  id := "B"
  key := { goal := "goal-revision-1", commission := "commission-B", revision := "revision-1" }
  priority := 2
  repo := "acme-org/widget-service"
  requiredBaseRef := "refs/heads/main"
  landingDest := "refs/heads/main"
  specSha256 := "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
}

def itemC : GovItem := {
  id := "C"
  key := { goal := "goal-revision-1", commission := "commission-C", revision := "revision-1" }
  priority := 3
  repo := "acme-org/widget-service"
  requiredBaseRef := "refs/heads/main"
  landingDest := "refs/heads/main"
  specSha256 := "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
}

def opA : OperationKey := {
  assignment := "assignment-1", item := "A", itemRevision := itemA.key.revision,
  role := .coder, runningNumber := 1
}
def opB : OperationKey := { opA with item := "B", itemRevision := itemB.key.revision }
def opC : OperationKey := { opA with item := "C", itemRevision := itemC.key.revision }

def edgeBA : LandingEdge := {
  dependent := "B"
  predecessor := "A"
  requiredRepo := "acme-org/widget-service"
  requiredLandingDest := "refs/heads/main"
  requiredBaseRef := "refs/heads/main"
}

def graphABC : PlanGraph := {
  graphRevision := 1
  assignment := "assignment-1"
  planDigest := "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
  items := [itemA, itemB, itemC]
  edges := [edgeBA]
}

def openFact (it : GovItem) : RequiredItemFacts := {
  key := it.key, stableId := it.id, criteriaDigest := it.specSha256,
  proofKind := .landedCode, operationResults := [], landingDestination := it.landingDest,
  checkedDestination := it.landingDest, checkedCommit := "", currentDestinationContainsCommit := false,
  requiredChecksPass := false, savedJudgement := false, criteriaAnswersComplete := false,
  workActor := "", acceptanceActor := "", acceptanceItemRevision := "",
  acceptanceCriteriaDigest := "", secondReaderRequired := false, secondReaderAccepted := false,
  principalAcceptance := false, savedMandatePrincipal := "", principalAcceptanceActor := "",
  principalAcceptanceItemRevision := "", principalAcceptanceCriteriaDigest := "",
  cancelledByAuthority := false, cancellationActor := "", cancellationItemRevision := "",
  cancellationCriteriaDigest := "", blocked := none
}
def openFacts : List RequiredItemFacts := graphABC.items.map openFact

def landedA : LandingEvidence := {
  itemId := "A"
  itemKey := itemA.key
  operation := opA
  specSha256 := itemA.specSha256
  repo := itemA.repo
  verified := true
  terminalState := "done"
  proofRequirement := .landedCommit
  proofSatisfied := true
  landedDest := "refs/heads/main"
  landedRev := "1111111111111111111111111111111111111111"
  baseRef := "refs/heads/main"
}

def unverifiedDoneA : LandingEvidence :=
  { landedA with verified := false, proofSatisfied := false }
def queuedA : LandingEvidence := { landedA with terminalState := "transport_queued" }

def baseA : ResolvedBase := {
  itemId := "A"
  itemKey := itemA.key
  operation := opA
  specSha256 := itemA.specSha256
  repo := itemA.repo
  baseRef := "refs/heads/main"
  tip := "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
  ancestry := []
}

def baseBWithoutA : ResolvedBase := {
  itemId := "B"
  itemKey := itemB.key
  operation := opB
  specSha256 := itemB.specSha256
  repo := itemB.repo
  baseRef := "refs/heads/main"
  tip := "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
  ancestry := []
}

def baseBWithA : ResolvedBase :=
  { baseBWithoutA with ancestry := [{
      repo := itemA.repo
      destination := landedA.landedDest
      landedCommit := landedA.landedRev
      baseTip := baseBWithoutA.tip
      verified := true
    }] }

def baseC : ResolvedBase := {
  itemId := "C"
  itemKey := itemC.key
  operation := opC
  specSha256 := itemC.specSha256
  repo := itemC.repo
  baseRef := "refs/heads/main"
  tip := "cccccccccccccccccccccccccccccccccccccccc"
  ancestry := []
}

def landedFactA : RequiredItemFacts := {
  openFact itemA with
  operationResults := [{
    key := opA, state := .succeeded, workId := "work-A", resultId := "result-A",
    resultDigest := "digest-A", outcome := .done [], landedCommit := landedA.landedRev,
    landingDestination := landedA.landedDest
  }]
  checkedDestination := landedA.landedDest
  checkedCommit := landedA.landedRev
  currentDestinationContainsCommit := true
  requiredChecksPass := true
}

def landedFacts : List RequiredItemFacts := [landedFactA, openFact itemB, openFact itemC]

theorem graph_abc_valid : graphValid graphABC = true := rfl

theorem initial_A_and_C_are_ready :
    (graphABC.items.filter fun it => (readyBaseFromFacts graphABC openFacts [baseA, baseC] it).isSome).map (·.id) =
      ["A", "C"] ∧
    (readyAndChooseOnCommonBase graphABC [] [baseA, baseC] openFacts ["A"] ["A", "B", "C"]).map (·.1.id) =
      some "C" :=
  ⟨rfl, rfl⟩

/-- B needs A's actual successful fact and an ancestry proof to B's one resolved base. -/
theorem counterexample_issue_01_actual_landing_ancestry_is_required :
    readyBaseFromFacts graphABC landedFacts [baseBWithoutA] itemB = none ∧
    readyBaseFromFacts graphABC landedFacts [baseBWithA] itemB = some baseBWithA ∧
    readyBaseFromFacts graphABC
      [{ landedFactA with checkedCommit := "2222222222222222222222222222222222222222" },
        openFact itemB, openFact itemC] [baseBWithA] itemB = none :=
  ⟨rfl, rfl, rfl⟩

/-- A fact for the same short item id but an old key, operation, or digest cannot unlock B. -/
theorem counterexample_issue_02_evidence_is_bound_to_exact_task :
    let oldFact := { landedFactA with key := { landedFactA.key with revision := "revision-old" } }
    readyBaseFromFacts graphABC [oldFact, openFact itemB, openFact itemC] [baseBWithA] itemB = none ∧
    readyBaseFromFacts graphABC
      [{ landedFactA with operationResults := landedFactA.operationResults.map fun op =>
          { op with key := { op.key with item := "B" } } }, openFact itemB, openFact itemC]
      [baseBWithA] itemB = none ∧
    readyBaseFromFacts graphABC
      [{ landedFactA with criteriaDigest :=
          "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee" },
        openFact itemB, openFact itemC] [baseBWithA] itemB = none :=
  ⟨rfl, rfl, rfl⟩

/-- Concrete cycle is refused. -/
theorem concrete_cycle_refused :
    graphValid { graphABC with
      edges := [edgeBA, { dependent := "A", predecessor := "B",
                          requiredRepo := itemA.repo,
                          requiredLandingDest := itemA.landingDest,
                          requiredBaseRef := itemA.requiredBaseRef }] } = false := rfl

theorem duplicate_item_key_refused :
    validateGraph { graphABC with items := [itemA, { itemB with key := itemA.key }, itemC] } =
      .error (.duplicateItemKey "B") := rfl

/-- The accepted graph witness is acyclic according to the kernel's computed cycle gate. -/
theorem accepted_graph_passes_cycle_gate :
    validateGraph graphABC = .ok () ∧ cycleId graphABC.items graphABC.edges = none :=
  ⟨rfl, rfl⟩

/-! ## Holder/claim, mandate and order fixtures -/

def holder7 : HolderState := {
  holderId := "holder-7"
  generation := 7
  attested := true
  leaseExpiresEpochS := 2000
}

def holder8 : HolderState := {
  holderId := "holder-8"
  generation := 8
  attested := true
  leaseExpiresEpochS := 2000
}

def active7 : ActiveHolder := { holderId := "holder-7", generation := 7 }
def active8 : ActiveHolder := { holderId := "holder-8", generation := 8 }

def claimA7 : ExistingClaim := {
  itemId := "A"
  planDigest := graphABC.planDigest
  graphRevision := graphABC.graphRevision
  holderId := holder7.holderId
  holderGen := holder7.generation
  operation := opA
  resolvedBase := baseA
  ended := false
}

def claimInputA8 : ClaimInput := {
  graph := graphABC
  evidences := []
  resolvedBases := [baseA]
  completionFacts := openFacts
  permittedIds := ["A", "C"]
  existingClaims := [claimA7]
  itemId := "A"
  expectedGraphRevision := graphABC.graphRevision
  expectedPlanDigest := graphABC.planDigest
  holder := holder8
  activeHolder := active8
  nowEpochS := 1000
  eventId := "event-claim-A-2"
  eventSeq := 2
  lastEventSeq := 1
  operation := claimA7.operation
  failures := []
  scheduledRetryKeys := []
  nextFailure := none
  temporaryPlatformFault := false
  wakeTime := 0
}

/-- Review point 3: newer active attested generation takes over atomically, same operation id. -/
theorem counterexample_issue_03_new_generation_takes_over_same_operation :
    let d := decideClaim claimInputA8
    d.granted = true ∧ d.takeoverApplied = true ∧ d.operationId = operationId opA :=
  ⟨rfl, rfl, rfl⟩

theorem old_generation_cannot_claim_after_takeover :
    (decideClaim { claimInputA8 with holder := holder7, activeHolder := active8 }).granted = false := rfl

def oldFailureA : FailureFact := {
  operationAssignment := opA.assignment
  operationItem := opA.item
  itemRevision := opA.itemRevision
  role := opA.role
  runningNumber := opA.runningNumber
  cause := .checkFailure
  checkOrRule := "checks"
  failingTarget := "A"
  evidenceDigest := "old-evidence"
}

def nextFailureA : FailureFact :=
  { oldFailureA with evidenceDigest := "new-evidence" }

def foreignFailureA : FailureFact :=
  { nextFailureA with operationItem := "C", failingTarget := "C" }

def failedOperationA (n : Nat) : OperationFact := {
  key := { opA with runningNumber := n }, state := .failed,
  workId := s!"work-A-{n}", resultId := s!"result-A-{n}", resultDigest := s!"digest-A-{n}",
  outcome := .blocked .runFailed "failed" [], landedCommit := "", landingDestination := ""
}

def failureXA (n : Nat) : FailureFact :=
  { oldFailureA with runningNumber := n, evidenceDigest := s!"failure-X-{n}" }

def failureYA (n : Nat) : FailureFact :=
  { failureXA n with cause := .reviewFailure, checkOrRule := "review", failingTarget := "A-review" }

def retryClaimInput (n : Nat) (completed : List Nat) (failures : List FailureFact)
    (next : Option FailureFact) : ClaimInput :=
  { claimInputA8 with
      existingClaims := []
      operation := { opA with runningNumber := n }
      resolvedBases := [{ baseA with operation := { opA with runningNumber := n } }]
      completionFacts :=
        [{ openFact itemA with operationResults := completed.map failedOperationA },
          openFact itemB, openFact itemC]
      failures := failures
      nextFailure := next
  }

theorem failure_identity_ignores_attempt_evidence
    (n m : Nat) (digestX digestY : String) :
    failureIdentity { failureXA n with evidenceDigest := digestX } =
      failureIdentity { failureXA m with evidenceDigest := digestY } := rfl

theorem failure_identity_retains_typed_failure_fields :
    failureIdentity (failureXA 1) ≠ failureIdentity (failureYA 2) := by decide

theorem claim_next_running_number_allows_first_repair :
    (decideClaim (retryClaimInput 2 [1] [failureXA 1] (some (failureXA 1)))).granted = true := rfl

theorem repeated_failure_identity_at_any_earlier_running_number_blocks :
    (decideClaim (retryClaimInput 3 [1, 2] [failureXA 1, failureXA 2]
      (some (failureXA 2)))).errorCode = "blocked_no_progress" := rfl

theorem all_history_x_y_x_blocks_latest_only_fold :
    (decideClaim (retryClaimInput 4 [1, 2, 3]
      [failureXA 1, failureYA 2, failureXA 3] (some (failureXA 3)))).errorCode =
      "blocked_no_progress" := rfl

theorem different_typed_previous_failure_allows_next_repair :
    (decideClaim (retryClaimInput 3 [1, 2] [failureXA 1, failureYA 2]
      (some (failureYA 2)))).granted = true := rfl

theorem earlier_failed_fact_cannot_be_omitted_from_history :
    let d := decideClaim (retryClaimInput 3 [1, 2] [failureYA 2] (some (failureYA 2)))
    d.errorCode = "missing_failure_fact" ∧ d.missingFailureRunningNumber = 1 :=
  ⟨rfl, rfl⟩

theorem missing_failure_check_covers_every_earlier_operation :
    (missingFailureRunningNumber (retryClaimInput 4 [1, 2, 3]
      [failureXA 1, failureYA 2, failureXA 3] (some (failureXA 3)))) = none ∧
    (missingFailureRunningNumber (retryClaimInput 4 [1, 2, 3]
      [failureXA 1, failureXA 3] (some (failureXA 3)))) = some 2 :=
  ⟨rfl, rfl⟩

example : (decideClaim (retryClaimInput 3 [1, 2] [failureXA 1, failureYA 2]
    (some (failureYA 2)))).granted = true := by rfl

example : (decideClaim (retryClaimInput 2 [1] [failureXA 1]
    (some (failureXA 1)))).granted = true := by rfl

theorem explicit_null_cannot_omit_required_next_failure :
    (decideClaim (retryClaimInput 2 [1] [failureXA 1] none)).errorCode =
      "missing_next_failure" := rfl

theorem claim_reuses_logical_stream_for_platform_retry_cap :
    (decideClaim { (retryClaimInput 3 [1, 2] [failureXA 1, failureYA 2]
      (some (failureYA 2))) with
        scheduledRetryKeys := [opA]
        temporaryPlatformFault := true
        wakeTime := 10 }).errorCode = "retry_refused" := rfl

theorem foreign_failure_cannot_grant_claim :
    (decideClaim { claimInputA8 with failures := [foreignFailureA], nextFailure := some foreignFailureA }).granted = false ∧
    (decideClaim { claimInputA8 with failures := [foreignFailureA], nextFailure := some foreignFailureA }).errorCode =
      "failure_operation_mismatch" :=
  ⟨rfl, rfl⟩

theorem current_operation_failure_history_is_not_next_attempt_evidence :
    (decideClaim { claimInputA8 with failures := [oldFailureA], nextFailure := some nextFailureA }).granted = false ∧
    (decideClaim { claimInputA8 with failures := [oldFailureA], nextFailure := some nextFailureA }).errorCode =
      "failure_operation_order_invalid" :=
  ⟨rfl, rfl⟩

theorem counterexample_issue_10_unpermitted_choice_cannot_claim :
    (decideClaim { claimInputA8 with existingClaims := [], permittedIds := ["C"] }).granted = false := rfl

def ceiling : GrantCeiling := {
  effectClass := .landGated
  repoAccess := .write
  landingPolicy := .mainGated
  previewAccess := .none
  egressProfile := .standard
  githubApiAccess := .none
  delegationAllowed := false
  remainingDepth := 0
  remainingChildren := 0
  minProofRequirement := .landedCommit
  deadlineEpochS := 2000
  remainingTimeoutSeconds := 900
  remainingSeats := 1
  maxInflight := 1
  currentInflight := 0
  maxBriefBytes := 4096
}

def mandateRecord : MandateRecord := {
  mandateId := "mandate-1"
  grantVersion := 1
  principalId := "approver-1"
  tenantId := "tenant-1"
  environment := "development"
  goalRev := itemA.key.goal
  planRev := graphABC.planDigest
  criteriaRev := "criteria-revision-1"
  deliveryRev := "delivery-revision-1"
  mandateRepo := "acme-org/project-repo"
  mandateIssue := 42
  sourceBodySha256 := "body-sha-1"
  snapshotSha256 := ""
  deliverableKind := .requiredLandedCode
  grantedApproveActor := "approver-1"
  grantedCommissionActor := "commissioner-1"
  grantedChooseModeActor := "chooser-1"
  ceiling := ceiling
  allowedRepos := [itemA.repo]
  allowedSourceRefs := [itemA.requiredBaseRef]
  allowedLandingDestinations := [itemA.landingDest]
}

def commissionBase : CommissionCheckInput := {
  authenticatedPrincipalId := "approver-1"
  approverId := "approver-1"
  authorId := "author-1"
  assessorId := "assessor-1"
  approvalId := "mandate-1:1"
  assessmentId := "assessment-1"
  approvedAssessmentId := "assessment-1"
  approvalRevoked := false
  approvalExpiresEpochS := 2000
  nowEpochS := 1000
  assessmentVerdict := .pass
  requestedDeliverableRev := "delivery-revision-1"
  approvedDeliverableRev := "delivery-revision-1"
  assessedDeliverableRev := "delivery-revision-1"
  requestedPlanRev := graphABC.planDigest
  approvedPlanRev := graphABC.planDigest
  assessedPlanRev := graphABC.planDigest
  requestedCriteriaRev := "criteria-revision-1"
  approvedCriteriaRev := "criteria-revision-1"
  assessedCriteriaRev := "criteria-revision-1"
  deliverableKind := .requiredLandedCode
  repoLandingAvailable := true
  effectClass := .landGated
  repoAccess := .write
  landingPolicy := .mainGated
  proofRequirement := .landedCommit
  delegationEnabled := false
  delegationSupported := false
  selectedBranch := "feat/example"
  selectedLandingDestination := itemA.landingDest
}

def mandateInput : MandateCommissionInput := {
  lookup := .present
  events := [.issued mandateRecord]
  mandateId := mandateRecord.mandateId
  grantVersion := mandateRecord.grantVersion
  commissionerId := "commissioner-1"
  modeChooserId := "chooser-1"
  actionHeld := false
  requestedGoalRev := itemA.key.goal
  requestedSourceRepo := "acme-org/project-repo"
  requestedSourceIssue := 42
  requestedSourceBodySha256 := "body-sha-1"
  requestedSnapshotSha256 := ""
  requestedTenantId := "tenant-1"
  requestedEnvironment := "development"
  requestedRepo := itemA.repo
  requestedSourceRef := itemA.requiredBaseRef
  requestedPreviewAccess := .none
  requestedEgressProfile := .standard
  requestedGithubApiAccess := .none
  requestedDeadlineEpochS := 1900
  requestedTimeoutSeconds := 600
  requestedSeats := 1
  requestedBriefBytes := 512
  requestedDelegDepth := 0
  requestedDelegChildren := 0
  base := commissionBase
}

def claimA8 : ExistingClaim := {
  claimA7 with holderId := holder8.holderId, holderGen := holder8.generation
}

def dispatchA : DispatchInput := {
  graph := graphABC
  evidences := []
  resolvedBases := [baseA]
  resolvedBase := baseA
  completionFacts := openFacts
  permittedIds := ["A", "B", "C"]
  existingClaim := some claimA8
  existingOrder := none
  lastLookup := .notAsked
  itemId := "A"
  operation := claimA7.operation
  idempotencyKey := "idempotency-A"
  specSha256 := itemA.specSha256
  authorityId := "authority-1"
  knownAuthorities := ["authority-1"]
  approvalPlanDigest := graphABC.planDigest
  approvalGraphRevision := graphABC.graphRevision
  permissionExpiresEpochS := 2000
  nowEpochS := 1000
  holder := holder8
  activeHolder := active8
  mandateInput := mandateInput
  decisionClass := .approved
}

def savedOrderA : SavedOrder := {
  operation := claimA7.operation
  idempotencyKey := "idempotency-A"
  itemId := "A"
  itemKey := itemA.key
  planDigest := graphABC.planDigest
  graphRevision := graphABC.graphRevision
  specSha256 := itemA.specSha256
  resolvedBase := baseA
  submissionState := .admitted
  workId := "work-A"
}

theorem approved_new_order_possible :
    let d := decideOrderDispatch dispatchA
    d.emitOrder = true ∧ d.nextStep = .sendSameKey :=
  ⟨rfl, rfl⟩

def claimB8 : ExistingClaim := {
  itemId := "B"
  planDigest := graphABC.planDigest
  graphRevision := graphABC.graphRevision
  holderId := holder8.holderId
  holderGen := holder8.generation
  operation := opB
  resolvedBase := baseBWithA
  ended := false
}

def dispatchBOnOldBase : DispatchInput := {
  dispatchA with
  evidences := [landedA]
  resolvedBases := [baseBWithoutA, baseBWithA]
  resolvedBase := baseBWithoutA
  completionFacts := []
  permittedIds := ["B"]
  existingClaim := some claimB8
  itemId := "B"
  operation := claimB8.operation
  idempotencyKey := "idempotency-B"
  specSha256 := itemB.specSha256
}

/-- Review A: the base belonging to the order, not another attested base, must contain A. -/
theorem counterexample_A_order_base_must_contain_predecessor :
    let d := decideOrderDispatch dispatchBOnOldBase
    d.emitOrder = false ∧ d.nextStep = .none ∧ d.errorCode = "claim_base_mismatch" :=
  ⟨rfl, rfl, rfl⟩

/-- Review point 6: fixed permission and one clock must bind to the exact task. -/
theorem counterexample_issue_06_mandate_must_bind_task_and_clock :
    (decideOrderDispatch { dispatchA with
      mandateInput := { mandateInput with requestedRepo := "acme-org/other-service" } }).emitOrder = false ∧
    (decideOrderDispatch { dispatchA with
      mandateInput := { mandateInput with base := { commissionBase with nowEpochS := 999 } } }).emitOrder = false ∧
    (decideOrderDispatch { dispatchA with
      mandateInput := { mandateInput with base := { commissionBase with approvalExpiresEpochS := 1900 } } }).emitOrder = false :=
  ⟨rfl, rfl, rfl⟩

/-- Review point 7: same key with another operation/item/content conflicts. -/
theorem counterexample_issue_07_replay_binds_operation_and_content :
    let wrong := { savedOrderA with operation := { opA with runningNumber := 2 } }
    (decideOrderDispatch { dispatchA with existingOrder := some wrong }).errorCode = "operation_content_conflict" ∧
    (decideOrderDispatch { dispatchA with existingOrder := some { savedOrderA with itemKey := itemB.key } }).errorCode =
      "operation_content_conflict" :=
  ⟨rfl, rfl⟩

/-- Review C: crash after send but before state write leaves `notSubmitted`; expiry retains lookup. -/
theorem counterexample_C_expired_not_submitted_order_returns_lookup :
    let notYetMarked := { savedOrderA with submissionState := .notSubmitted }
    let inp : DispatchInput := { dispatchA with
      existingOrder := some notYetMarked
      permissionExpiresEpochS := 1000
      lastLookup := .notAsked
    }
    let d := decideOrderDispatch inp
    d.emitOrder = false ∧ d.nextStep = .lookupByKey ∧ d.errorCode = "permission_expired" :=
  ⟨rfl, rfl, rfl⟩

/-- Review D: only confirmed absence plus all fresh checks permits a same-key resend. -/
theorem counterexample_D_confirmed_absent_retries_same_key_only_when_allowed :
    let uncertain := { savedOrderA with submissionState := .transportQueued }
    let unknownInput : DispatchInput := { dispatchA with
      existingOrder := some uncertain
      lastLookup := .unknown
    }
    let resendInput : DispatchInput := { dispatchA with
      existingOrder := some uncertain
      lastLookup := .confirmedAbsent
    }
    let unknown := decideOrderDispatch unknownInput
    let resend := decideOrderDispatch resendInput
    unknown.nextStep = .lookupByKey ∧ unknown.emitOrder = false ∧
      resend.nextStep = .sendSameKey ∧ resend.operationId = operationId savedOrderA.operation :=
  ⟨rfl, rfl, rfl, rfl⟩

theorem crashed_admitted_order_is_idempotent :
    let d := decideOrderDispatch { dispatchA with existingOrder := some savedOrderA }
    d.emitOrder = false ∧ d.nextStep = .none ∧ d.idempotentReplay = true :=
  ⟨rfl, rfl, rfl⟩

theorem rejected_order_requires_visible_duty :
    let rejected := { savedOrderA with submissionState := .rejected }
    (decideOrderDispatch { dispatchA with existingOrder := some rejected }).nextStep = .surfaceRejectedOrder := rfl

/-- Review point 10: an unknown or reserved decision class never emits an order. -/
theorem counterexample_issue_10_unknown_decision_class_refused :
    (decideOrderDispatch { dispatchA with decisionClass := .reserved }).emitOrder = false ∧
    (decideOrderDispatch { dispatchA with decisionClass := .unknown }).emitOrder = false :=
  ⟨rfl, rfl⟩

/-! ## Result, ACK and duty fixtures -/

def verifiedCompletion : CompletionInput := {
  proofRequirement := .landedCommit
  requireTaskOutput := true
  classification := .consumedWithOutput
  exitCode := 0
  bindingValid := true
  evidenceSha256Valid := true
  freshArtifactCount := 1
  noopReasonNonEmpty := false
  verdictVerified := true
  landedVerified := true
  landingDestExact := true
  resolvedRevNonEmpty := true
  workCancellingOrCancelled := false
}

def failedCompletion : CompletionInput := {
  verifiedCompletion with
  classification := .failedExecution
  exitCode := 1
  freshArtifactCount := 0
  verdictVerified := false
  landedVerified := false
  landingDestExact := false
  resolvedRevNonEmpty := false
}

def ackInput : DeliveryAckInput := {
  receiptSupervisor := "supervisor-1"
  receiptSupervisorGen := 3
  activeSupervisorGen := 3
  receiptSeq := 1
  receiptResultId := "result-A"
  receiptWorkId := "work-A"
  lastAckedSeq := 0
  committedResultId := "result-A"
  committedWorkId := "work-A"
  committedDisposition := "accepted"
  event := .supervisorAck "supervisor-1" 3 1 "result-A" "work-A" "accepted"
}

def receiptA : ReceiptBinding := {
  receiptId := "receipt-A"
  operation := opA
  itemId := itemA.id
  workId := "work-A"
  resultId := "result-A"
}

def savedResultA : SavedResult := {
  receiptId := "receipt-A"
  operation := opA
  itemId := itemA.id
  workId := "work-A"
  resultId := "result-A"
  resultDigest := "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"
  endState := .done
  proofSatisfied := true
}

def resultA : ResultAckInput := {
  holder := holder8
  activeHolder := active8
  nowEpochS := 1000
  operation := opA
  receiptId := "receipt-A"
  itemId := "A"
  workId := "work-A"
  resultId := "result-A"
  resultDigest := savedResultA.resultDigest
  specSha256 := itemA.specSha256
  endState := .done
  savedOrder := savedOrderA
  receipt := receiptA
  existingResult := none
  completionInput := verifiedCompletion
  ackInput := ackInput
  claimHolderId := holder8.holderId
  claimHolderGen := holder8.generation
}

/-- Review B: the reported state and independent proof fact are saved even when they disagree. -/
theorem counterexample_B_reported_result_and_own_proof_are_both_saved :
    let reportedDoneInput : ResultAckInput :=
      { resultA with completionInput := failedCompletion }
    let reportedFailedInput : ResultAckInput := { resultA with
      endState := .failed
      completionInput := verifiedCompletion
    }
    let cancelledCompletion : CompletionInput :=
      { failedCompletion with workCancellingOrCancelled := true }
    let cancelledInput : ResultAckInput := { resultA with
      endState := .cancelled
      completionInput := cancelledCompletion
    }
    let indeterminateCompletion : CompletionInput :=
      { failedCompletion with classification := .unknownOutcome }
    let indeterminateInput : ResultAckInput := { resultA with
      endState := .indeterminate
      completionInput := indeterminateCompletion
    }
    let reportedDone := decideResultAndAck reportedDoneInput
    let reportedFailed := decideResultAndAck reportedFailedInput
    let cancelled := decideResultAndAck cancelledInput
    let indeterminate := decideResultAndAck indeterminateInput
    reportedDone.saveResult = true ∧ reportedDone.terminalState = "done" ∧
      reportedDone.proofSatisfied = false ∧ reportedFailed.saveResult = true ∧
      reportedFailed.terminalState = "failed" ∧ reportedFailed.proofSatisfied = true ∧
      cancelled.terminalState = "cancelled" ∧ indeterminate.terminalState = "indeterminate" :=
  ⟨rfl, rfl, rfl, rfl, rfl, rfl, rfl, rfl⟩

def ackAuthorityA : AckAuthorityInput := {
  holder := holder8
  activeHolder := active8
  nowEpochS := 1000
  expectedOperationId := "operation-A"
  expectedItemId := "A"
  expectedSpecSha256 := itemA.specSha256
  expectedItemKey := "item-A"
  expectedReceiptId := "receipt-A"
  claimItemKey := "item-A"
  claimItemId := "A"
  claimOperationId := "operation-A"
  claimHolderId := holder8.holderId
  claimHolderGen := holder8.generation
  orderIdempotencyKey := "item-A"
  orderItemKey := "item-A"
  orderItemId := "A"
  orderOperationId := "operation-A"
  orderSpecSha256 := itemA.specSha256
  orderWorkId := "work-A"
  orderSubmissionState := .admitted
  receiptId := "receipt-A"
  resultOperationId := "operation-A"
  resultItemId := "A"
  resultWorkId := "work-A"
  resultId := "result-A"
  resultDigest := savedResultA.resultDigest
  endState := .done
}

theorem ack_authority_uses_only_exact_saved_facts :
    let exact := decideAckAuthority ackAuthorityA
    let takeover := decideAckAuthority { ackAuthorityA with
      holder := { holder8 with holderId := "holder-9", generation := 9 }
      activeHolder := { active8 with holderId := "holder-9", generation := 9 }
    }
    let foreign := decideAckAuthority { ackAuthorityA with claimHolderId := "holder-other" }
    let future := decideAckAuthority { ackAuthorityA with claimHolderGen := 9 }
    let missing := decideAckAuthority { ackAuthorityA with receiptId := "" }
    let mismatch := decideAckAuthority { ackAuthorityA with orderWorkId := "work-other" }
    let unknown := decideAckAuthority { ackAuthorityA with endState := .unknown }
    let foreignIdempotency := decideAckAuthority { ackAuthorityA with orderIdempotencyKey := "item-other" }
    let foreignOrder := decideAckAuthority { ackAuthorityA with orderItemKey := "item-other" }
    let foreignReceipt := decideAckAuthority { ackAuthorityA with receiptId := "receipt-other" }
    exact.allowAck = true ∧ takeover.allowAck = true ∧
      foreign.errorCode = "holder_generation_stale" ∧ future.errorCode = "holder_generation_stale" ∧
      missing.errorCode = "missing_saved_record" ∧ mismatch.errorCode = "receipt_binding_mismatch" ∧
      unknown.errorCode = "result_end_state_unknown" ∧
      foreignIdempotency.errorCode = "receipt_binding_mismatch" ∧
      foreignOrder.errorCode = "receipt_binding_mismatch" ∧
      foreignReceipt.errorCode = "receipt_binding_mismatch" :=
  ⟨rfl, rfl, rfl, rfl, rfl, rfl, rfl, rfl, rfl, rfl⟩

theorem result_terminal_vocabulary_is_closed :
    resultEndIsTerminal .done = true ∧ resultEndIsTerminal .failed = true ∧
    resultEndIsTerminal .cancelled = true ∧ resultEndIsTerminal .indeterminate = true ∧
    resultEndIsTerminal .unknown = false :=
  ⟨rfl, rfl, rfl, rfl, rfl⟩

theorem done_result_requires_save_then_ack :
    let first := decideResultAndAck resultA
    let second := decideResultAndAck { resultA with existingResult := some savedResultA }
    first.saveResult = true ∧ first.allowAck = false ∧ first.proofSatisfied = true ∧
      second.saveResult = false ∧ second.allowAck = true ∧ second.proofSatisfied = true :=
  ⟨rfl, rfl, rfl, rfl, rfl, rfl⟩

/-- Review E: recovery uses the proof fact stored with the result, not a new external observation. -/
theorem ack_claim_holder_policy_allows_only_exact_or_older_generation :
    let holder9 : HolderState := {
      holder8 with holderId := "holder-9", generation := 9
    }
    let active9 : ActiveHolder := {
      active8 with holderId := "holder-9", generation := 9
    }
    let takeover := decideResultAndAck { resultA with
      holder := holder9, activeHolder := active9,
      existingResult := some savedResultA,
      claimHolderId := holder8.holderId, claimHolderGen := holder8.generation
    }
    let foreign := decideResultAndAck { resultA with
      existingResult := some savedResultA,
      claimHolderId := "foreign-holder", claimHolderGen := holder8.generation
    }
    let future := decideResultAndAck { resultA with
      existingResult := some savedResultA,
      claimHolderId := holder8.holderId, claimHolderGen := 9
    }
    takeover.allowAck = true ∧ foreign.errorCode = "holder_generation_stale" ∧
      future.errorCode = "holder_generation_stale" :=
  ⟨rfl, rfl, rfl⟩

theorem recovery_acks_with_stored_proof_fact_when_new_check_is_unavailable :
    let degradedRecovery : ResultAckInput := { resultA with
      completionInput := failedCompletion
      existingResult := some savedResultA
    }
    let d := decideResultAndAck degradedRecovery
    d.saveResult = false ∧ d.allowAck = true ∧ d.errorCode = "" ∧ d.proofSatisfied = true :=
  ⟨rfl, rfl, rfl, rfl⟩

/-- Review point 7: receipt/result key bindings cannot be substituted. -/
theorem counterexample_issue_07_result_and_receipt_must_match_operation_work_and_result :
    (decideResultAndAck { resultA with receipt := { receiptA with operation := { opA with runningNumber := 2 } } }).errorCode =
      "receipt_binding_mismatch" ∧
    (decideResultAndAck { resultA with existingResult := some { savedResultA with resultDigest := "0" } }).errorCode =
      "result_content_conflict" :=
  ⟨rfl, rfl⟩

def openDispatchDuty : Duty := {
  dutyId := "duty-dispatch-A"
  kind := .dispatchOrder
  itemId := "A"
  operation := opA
  status := .openDuty
}

def openAckDuty : Duty := {
  openDispatchDuty with dutyId := "duty-ack-A", kind := .ackReceipt
}

/-- Review point 5: close by duty id; sibling duties for the same operation survive. -/
theorem counterexample_issue_05_open_duty_survives_same_operation_close :
    survivingOpenDuties [openDispatchDuty, openAckDuty] [openDispatchDuty.dutyId] = [openAckDuty] := rfl

/-! ## Per-stream event ordering: the production transition never invents a gap event. -/

def waitingChoice : AppliedStreamEvent :=
  { sequence := 5, contentDigest := "choice-5", storedAnswer := "answer-5" }

theorem B_gap_then_release_preserves_exact_answers :
    let waiting := decideOrderedEvent 3 5 "choice-5" [] [] "answer-5"
    let released := decideOrderedEvent 3 4 "withdraw-4" [] waiting.waitingEvents "answer-4"
    waiting.decision = .waiting ∧ released.decision = .applied ∧ released.lastApplied = 5 ∧
      released.appliedEvents = [
        { sequence := 4, contentDigest := "withdraw-4", storedAnswer := "answer-4" }, waitingChoice] :=
  ⟨rfl, rfl, rfl, rfl⟩

theorem B_replay_and_conflict_are_exact :
    let known := [{ sequence := 4, contentDigest := "withdraw-4", storedAnswer := "answer-4" }]
    (decideOrderedEvent 4 4 "withdraw-4" known).storedAnswer = "answer-4" ∧
      (decideOrderedEvent 4 4 "withdraw-4" known).decision = .storedAnswer ∧
      (decideOrderedEvent 4 4 "other" known).errorCode = "event_conflict" :=
  ⟨rfl, rfl, rfl⟩

theorem B_stream_stays_stopped_at_permanent_gap :
    let d := decideOrderedEvent 3 5 "choice-5" [] [] "answer-5"
    d.decision = .waiting ∧ d.lastApplied = 3 ∧ d.nextSequence = 4 ∧
      d.waitingEvents = [waitingChoice] := ⟨rfl, rfl, rfl, rfl⟩

end GovernanceProofs
