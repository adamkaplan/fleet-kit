import GenericExecKernel
import MandateGovernance
import GovernanceGraph
import GovernanceStep

/-!
# GovernanceProofs — Governance Laws, Non-Vacuity & Counterexamples

Machine-checked alongside `GovernanceGraph` and `GovernanceStep` in the single
`fleet-generic-exec-kernel`. Zero `sorry`, zero `admit`, zero `native_decide`,
zero custom `axiom`, zero warnings.
-/

namespace GovernanceProofs

open GenericExecKernel
open MandateGovernance
open GovernanceGraph
open GovernanceStep

private theorem ite_proj_false {α : Type} {c : Prop} [Decidable c] {a b : α} (f : α → Bool)
    (ha : f a = false) (hb : f b = false) : f (if c then a else b) = false := by
  by_cases h : c <;> simp [h, ha, hb]

private theorem checkHolder_stale_err (req : HolderState) (active : ActiveHolder) (nowEpochS : Nat)
    (hstale : req.holderId ≠ active.holderId ∨ req.generation ≠ active.generation ∨ req.attested = false) :
    ∃ e, checkHolder req active nowEpochS = .error e := by
  unfold checkHolder
  by_cases h1 : (req.holderId.isEmpty || active.holderId.isEmpty) = true
  · exact ⟨"missing_holder", by simp [h1]⟩
  · by_cases h2 : (!req.attested) = true
    · exact ⟨"unattested_holder", by simp [h1, h2]⟩
    · have hat : req.attested = true := by
        cases h : req.attested with
        | true => rfl
        | false => simp [h] at h2
      have h3 : (req.holderId != active.holderId || req.generation != active.generation) = true := by
        rcases hstale with hne | hgen | hfa
        · simp [bne_iff_ne, hne]
        · simp [bne_iff_ne, hgen]
        · rw [hat] at hfa; contradiction
      exact ⟨"stale_holder", by simp [h1, h2, h3]⟩

/-! ## 1. Universal Laws -/

/-- Every incoming edge is necessary: if any predecessor edge is unsatisfied, the dependent cannot be ready. -/
theorem every_predecessor_is_necessary
    (g : PlanGraph) (evidences : List LandingEvidence)
    (terminalIds claimedIds : List String) (it : GovItem) (e : LandingEdge)
    (he : e ∈ g.edges) (hdep : e.dependent = it.id)
    (hunsat : edgeSatisfied evidences e = false) :
    isItemReady g evidences terminalIds claimedIds it = false := by
  unfold isItemReady allPredecessorsSatisfied edgesFor
  have hmem : e ∈ g.edges.filter (fun x => x.dependent == it.id) := by
    rw [List.mem_filter]
    exact ⟨he, by simp [hdep]⟩
  have hall : (g.edges.filter (fun x => x.dependent == it.id)).all (edgeSatisfied evidences) = false := by
    apply List.all_eq_false.mpr
    exact ⟨e, hmem, by simp [hunsat]⟩
  simp [hall]

/-- Worker `done` without independent verification is never landing evidence. -/
theorem unverified_done_never_satisfies
    (e : LandingEdge) (ev : LandingEvidence) (h : ev.verified = false) :
    evidenceSatisfiesEdge e ev = false := by
  simp [evidenceSatisfiesEdge, h]

/-- Queued or otherwise non-terminal evidence never satisfies a landing edge. -/
theorem queued_answer_never_satisfies
    (e : LandingEdge) (ev : LandingEvidence) (h : ev.terminalState ≠ "done") :
    evidenceSatisfiesEdge e ev = false := by
  have hEq : (ev.terminalState == "done") = false := by
    cases q : (ev.terminalState == "done") with
    | false => rfl
    | true => exact False.elim (h (beq_iff_eq.mp q))
  simp [evidenceSatisfiesEdge, hEq]

/-- One claim per item: a second claim while an existing claim for the same item exists is always refused. -/
theorem claim_unique_per_item (inp : ClaimInput) (c : ExistingClaim)
    (hc : c ∈ inp.existingClaims) (hid : c.itemId = inp.itemId) :
    (decideClaim inp).granted = false := by
  unfold decideClaim
  apply ite_proj_false ClaimDecision.granted rfl
  apply ite_proj_false ClaimDecision.granted rfl
  cases checkHolder inp.holder inp.activeHolder inp.nowEpochS with
  | error _ => rfl
  | ok _ =>
      apply ite_proj_false ClaimDecision.granted rfl
      apply ite_proj_false ClaimDecision.granted rfl
      cases validateGraph inp.graph with
      | error _ => rfl
      | ok _ =>
          have hany : inp.existingClaims.any (fun x => x.itemId == inp.itemId) = true := by
            rw [List.any_eq_true]
            exact ⟨c, hc, by simp [hid]⟩
          simp [hany, refuseClaim]

/-- Stale or unattested holder never acquires a claim. -/
theorem stale_holder_never_claims (inp : ClaimInput)
    (hstale : inp.holder.holderId ≠ inp.activeHolder.holderId ∨
              inp.holder.generation ≠ inp.activeHolder.generation ∨
              inp.holder.attested = false) :
    (decideClaim inp).granted = false := by
  rcases checkHolder_stale_err inp.holder inp.activeHolder inp.nowEpochS hstale with ⟨e, he⟩
  unfold decideClaim
  apply ite_proj_false ClaimDecision.granted rfl
  apply ite_proj_false ClaimDecision.granted rfl
  simp [he, refuseClaim]

/-- Stale graph revision never acquires a claim. -/
theorem stale_revision_never_claims (inp : ClaimInput)
    (hne : inp.expectedGraphRevision ≠ inp.graph.graphRevision) :
    (decideClaim inp).granted = false := by
  unfold decideClaim
  apply ite_proj_false ClaimDecision.granted rfl
  apply ite_proj_false ClaimDecision.granted rfl
  cases checkHolder inp.holder inp.activeHolder inp.nowEpochS with
  | error _ => rfl
  | ok _ =>
      have hcond : (inp.expectedGraphRevision != inp.graph.graphRevision) = true := by
        simp [bne_iff_ne, hne]
      simp [hcond, refuseClaim]

/-- One logical order per operation across restarts: an already-saved order never emits a second order. -/
theorem one_logical_order_per_operation (inp : DispatchInput) (ord : SavedOrder)
    (hex : inp.existingOrder = some ord) :
    (decideOrderDispatch inp).emitOrder = false := by
  unfold decideOrderDispatch
  apply ite_proj_false DispatchDecision.emitOrder rfl
  apply ite_proj_false DispatchDecision.emitOrder rfl
  cases checkHolder inp.holder inp.activeHolder inp.nowEpochS with
  | error _ => rfl
  | ok _ =>
      apply ite_proj_false DispatchDecision.emitOrder rfl
      apply ite_proj_false DispatchDecision.emitOrder rfl
      apply ite_proj_false DispatchDecision.emitOrder rfl
      apply ite_proj_false DispatchDecision.emitOrder rfl
      rw [hex]; dsimp
      apply ite_proj_false DispatchDecision.emitOrder rfl
      apply ite_proj_false DispatchDecision.emitOrder rfl rfl

/-- Changed digest on replay always conflicts (neither emits a new order nor replays idempotently). -/
theorem changed_digest_always_conflicts (inp : DispatchInput) (ord : SavedOrder)
    (hex : inp.existingOrder = some ord) (hdiff : ord.specSha256 ≠ inp.specSha256) :
    (decideOrderDispatch inp).emitOrder = false ∧
    (decideOrderDispatch inp).idempotentReplay = false := by
  constructor
  · exact one_logical_order_per_operation inp ord hex
  · unfold decideOrderDispatch
    apply ite_proj_false DispatchDecision.idempotentReplay rfl
    apply ite_proj_false DispatchDecision.idempotentReplay rfl
    cases checkHolder inp.holder inp.activeHolder inp.nowEpochS with
    | error _ => rfl
    | ok _ =>
        apply ite_proj_false DispatchDecision.idempotentReplay rfl
        apply ite_proj_false DispatchDecision.idempotentReplay rfl
        apply ite_proj_false DispatchDecision.idempotentReplay rfl
        apply ite_proj_false DispatchDecision.idempotentReplay rfl
        rw [hex]; dsimp
        have hcond : (ord.specSha256 != inp.specSha256) = true := by
          simp [bne_iff_ne, hdiff]
        simp [hcond, refuseDispatch]

/-- Stale or unattested holder never dispatches an order. -/
theorem stale_holder_never_dispatches (inp : DispatchInput)
    (hstale : inp.holder.holderId ≠ inp.activeHolder.holderId ∨
              inp.holder.generation ≠ inp.activeHolder.generation ∨
              inp.holder.attested = false) :
    (decideOrderDispatch inp).emitOrder = false := by
  rcases checkHolder_stale_err inp.holder inp.activeHolder inp.nowEpochS hstale with ⟨e, he⟩
  unfold decideOrderDispatch
  apply ite_proj_false DispatchDecision.emitOrder rfl
  apply ite_proj_false DispatchDecision.emitOrder rfl
  simp [he, refuseDispatch]

/-- Changed plan digest emits zero orders. -/
theorem changed_plan_zero_orders (inp : DispatchInput)
    (hne : inp.approvalPlanDigest ≠ inp.graph.planDigest) :
    (decideOrderDispatch inp).emitOrder = false := by
  unfold decideOrderDispatch
  apply ite_proj_false DispatchDecision.emitOrder rfl
  apply ite_proj_false DispatchDecision.emitOrder rfl
  cases checkHolder inp.holder inp.activeHolder inp.nowEpochS with
  | error _ => rfl
  | ok _ =>
      apply ite_proj_false DispatchDecision.emitOrder rfl
      apply ite_proj_false DispatchDecision.emitOrder rfl
      have hcond : (inp.approvalPlanDigest != inp.graph.planDigest) = true := by
        simp [bne_iff_ne, hne]
      simp [hcond, refuseDispatch]

/-- Expired permission emits zero orders. -/
theorem expired_permission_zero_orders (inp : DispatchInput)
    (hexp : inp.permissionExpiresEpochS ≤ inp.nowEpochS) :
    (decideOrderDispatch inp).emitOrder = false := by
  unfold decideOrderDispatch
  apply ite_proj_false DispatchDecision.emitOrder rfl
  apply ite_proj_false DispatchDecision.emitOrder rfl
  cases checkHolder inp.holder inp.activeHolder inp.nowEpochS with
  | error _ => rfl
  | ok _ =>
      apply ite_proj_false DispatchDecision.emitOrder rfl
      have hcond : (inp.permissionExpiresEpochS ≤ inp.nowEpochS) := hexp
      simp [hcond, refuseDispatch]

/-- Ineligible mandate (withdrawn, superseded, self-check, etc.) emits zero orders. -/
theorem ineligible_mandate_zero_orders (inp : DispatchInput)
    (hinel : (decideMandateCommission inp.mandateInput).eligible = false) :
    (decideOrderDispatch inp).emitOrder = false := by
  unfold decideOrderDispatch
  apply ite_proj_false DispatchDecision.emitOrder rfl
  apply ite_proj_false DispatchDecision.emitOrder rfl
  cases checkHolder inp.holder inp.activeHolder inp.nowEpochS with
  | error _ => rfl
  | ok _ =>
      apply ite_proj_false DispatchDecision.emitOrder rfl
      apply ite_proj_false DispatchDecision.emitOrder rfl
      apply ite_proj_false DispatchDecision.emitOrder rfl
      apply ite_proj_false DispatchDecision.emitOrder rfl
      cases inp.existingOrder with
      | some ord =>
          dsimp
          apply ite_proj_false DispatchDecision.emitOrder rfl
          apply ite_proj_false DispatchDecision.emitOrder rfl rfl
      | none =>
          dsimp
          cases validateGraph inp.graph with
          | error _ => rfl
          | ok _ =>
              cases inp.existingClaim with
              | none => rfl
              | some cl =>
                  dsimp
                  apply ite_proj_false DispatchDecision.emitOrder rfl
                  simp [hinel, refuseDispatch]

/-- No ACK is ever allowed before the verified result is durably saved. -/
theorem no_ack_before_saved_verified_result (inp : ResultAckInput)
    (hnot : inp.resultSaved = false ∨ inp.resultVerified = false) :
    (decideResultAndAck inp).allowAck = false := by
  unfold decideResultAndAck
  apply ite_proj_false ResultAckDecision.allowAck rfl
  apply ite_proj_false ResultAckDecision.allowAck rfl
  cases checkHolder inp.holder inp.activeHolder inp.nowEpochS with
  | error _ => rfl
  | ok _ =>
      dsimp
      rcases hnot with hns | hnv
      · simp [hns]
        apply ite_proj_false ResultAckDecision.allowAck rfl rfl
      · apply ite_proj_false ResultAckDecision.allowAck
        · apply ite_proj_false ResultAckDecision.allowAck rfl rfl
        · simp [hnv, refuseResultAck]

/-- Open duties whose operation has not been durably closed survive restart. -/
theorem open_duties_survive_restart (duties : List Duty) (closedOps : List String) (d : Duty)
    (hmem : d ∈ duties) (hopen : d.status = .openDuty)
    (hnotClosed : closedOps.contains d.operationId = false) :
    d ∈ survivingOpenDuties duties closedOps := by
  unfold survivingOpenDuties
  rw [List.mem_filter]
  exact ⟨hmem, by rw [hopen, hnotClosed]; rfl⟩

/-! ## 2. Synthetic Initiative Witnesses & Counterexamples (Zero-Axiom `rfl`) -/

def itemA : GovItem := {
  id := "A"
  key := { goal := "goal-1", commission := "commission-1", revision := "revision-1" }
  priority := 1
  repo := "acme-org/widget-service"
  requiredBaseRef := "refs/heads/main"
  requiredBaseRev := "1111111111111111111111111111111111111111"
  landingDest := "refs/heads/main"
  specSha256 := "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
}

def itemB : GovItem := {
  id := "B"
  key := { goal := "goal-1", commission := "commission-2", revision := "revision-1" }
  priority := 2
  repo := "acme-org/widget-service"
  requiredBaseRef := "refs/heads/main"
  requiredBaseRev := "1111111111111111111111111111111111111111"
  landingDest := "refs/heads/main"
  specSha256 := "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
}

def itemC : GovItem := {
  id := "C"
  key := { goal := "goal-1", commission := "commission-3", revision := "revision-1" }
  priority := 3
  repo := "acme-org/widget-service"
  requiredBaseRef := "refs/heads/main"
  requiredBaseRev := "1111111111111111111111111111111111111111"
  landingDest := "refs/heads/main"
  specSha256 := "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
}

def edgeBA : LandingEdge := {
  dependent := "B"
  predecessor := "A"
  requiredLandingDest := "refs/heads/main"
  requiredBaseRef := "refs/heads/main"
  requiredBaseRev := itemA.requiredBaseRev
}

def graphABC : PlanGraph := {
  graphRevision := 1
  planDigest := "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
  items := [itemA, itemB, itemC]
  edges := [edgeBA]
}

def unverifiedDoneA : LandingEvidence := {
  itemId := "A"
  verified := false
  terminalState := "done"
  proofRequirement := .landedCommit
  landedDest := "refs/heads/main"
  landedRev := itemA.requiredBaseRev
  baseRef := "refs/heads/main"
}

def queuedA : LandingEvidence := {
  itemId := "A"
  verified := true
  terminalState := "transport_queued"
  proofRequirement := .landedCommit
  landedDest := "refs/heads/main"
  landedRev := itemA.requiredBaseRev
  baseRef := "refs/heads/main"
}

def verifiedLandedA : LandingEvidence := {
  itemId := "A"
  verified := true
  terminalState := "done"
  proofRequirement := .landedCommit
  landedDest := "refs/heads/main"
  landedRev := itemA.requiredBaseRev
  baseRef := "refs/heads/main"
}

theorem graph_abc_valid : graphValid graphABC = true := rfl

theorem initial_readiness_A_C_then_B :
    (readyItems graphABC [] [] []).map (·.id) = ["A", "C"] ∧
    (chooseNextItem graphABC [] [] [] ["A", "B", "C"]).map (·.id) = some "A" ∧
    (chooseNextItem graphABC [] [] ["A"] ["A", "B", "C"]).map (·.id) = some "C" :=
  ⟨rfl, rfl, rfl⟩

theorem worker_done_and_queued_answer_do_not_unlock_B :
    isItemReady graphABC [unverifiedDoneA] [] [] itemB = false ∧
    isItemReady graphABC [queuedA] [] [] itemB = false ∧
    isItemReady graphABC [unverifiedDoneA] [] [] itemC = true :=
  ⟨rfl, rfl, rfl⟩

theorem verified_A_unlocks_B :
    isItemReady graphABC [verifiedLandedA] ["A"] [] itemB = true ∧
    (chooseNextItem graphABC [verifiedLandedA] ["A", "C"] [] ["A", "B", "C"]).map (·.id) = some "B" :=
  ⟨rfl, rfl⟩

theorem wrong_landing_destination_does_not_unlock_B :
    isItemReady graphABC [{ verifiedLandedA with landedDest := "refs/heads/other" }] [] [] itemB = false := rfl

theorem wrong_base_revision_does_not_unlock_B :
    isItemReady graphABC [{ verifiedLandedA with landedRev := "3333333333333333333333333333333333333333" }] [] [] itemB = false := rfl

theorem cycle_refused :
    graphValid { graphABC with
      edges := [edgeBA, { dependent := "A", predecessor := "B",
                          requiredLandingDest := "refs/heads/main",
                          requiredBaseRef := "refs/heads/main",
                          requiredBaseRev := itemA.requiredBaseRev }] } = false := rfl

theorem wrong_edge_ref_revision_refused :
    validateGraph { graphABC with edges := [{ edgeBA with requiredBaseRev := "9999999999999999999999999999999999999999" }] } =
      .error (.edgeRefMismatch "B" "A") := rfl

def holder : HolderState := {
  holderId := "holder-1"
  generation := 7
  attested := true
  leaseExpiresEpochS := 2000
}

def activeHolder : ActiveHolder := { holderId := "holder-1", generation := 7 }

def claimA : ExistingClaim := {
  itemId := "A"
  planDigest := graphABC.planDigest
  graphRevision := graphABC.graphRevision
  holderId := holder.holderId
  holderGen := holder.generation
  operationId := "operation-A"
}

def claimInputA : ClaimInput := {
  graph := graphABC
  evidences := []
  terminalIds := []
  existingClaims := []
  itemId := "A"
  expectedGraphRevision := graphABC.graphRevision
  expectedPlanDigest := graphABC.planDigest
  holder := holder
  activeHolder := activeHolder
  nowEpochS := 1000
  eventId := 2
  lastEventId := 1
  operationId := "operation-A"
}

theorem first_claim_possible : (decideClaim claimInputA).granted = true := rfl

theorem concurrent_second_claim_refused :
    (decideClaim { claimInputA with existingClaims := [claimA], eventId := 3, lastEventId := 2 }).granted = false ∧
    (decideClaim { claimInputA with existingClaims := [claimA], eventId := 3, lastEventId := 2 }).errorCode = "already_claimed" :=
  ⟨rfl, rfl⟩

theorem stale_holder_claim_refused :
    (decideClaim { claimInputA with holder := { holder with generation := 6 } }).granted = false := rfl

theorem changed_graph_revision_claim_refused :
    (decideClaim { claimInputA with expectedGraphRevision := 2 }).granted = false := rfl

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
  goalRev := "goal-revision-1"
  criteriaRev := "criteria-revision-1"
  deliveryRev := "delivery-revision-1"
  deliverableKind := .requiredLandedCode
  grantedApproveActor := "approver-1"
  grantedCommissionActor := "commissioner-1"
  grantedChooseModeActor := "chooser-1"
  ceiling := ceiling
  allowedRepos := ["acme-org/widget-service"]
  allowedSourceRefs := ["refs/heads/main"]
  allowedLandingDestinations := ["refs/heads/main"]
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
  selectedLandingDestination := "refs/heads/main"
}

def mandateInput : MandateCommissionInput := {
  lookup := .present
  events := [.issued mandateRecord]
  mandateId := mandateRecord.mandateId
  grantVersion := mandateRecord.grantVersion
  commissionerId := "commissioner-1"
  modeChooserId := "chooser-1"
  actionHeld := false
  requestedGoalRev := "goal-revision-1"
  requestedTenantId := "tenant-1"
  requestedEnvironment := "development"
  requestedRepo := "acme-org/widget-service"
  requestedSourceRef := "refs/heads/main"
  requestedDeadlineEpochS := 1900
  requestedTimeoutSeconds := 600
  requestedSeats := 1
  requestedBriefBytes := 512
  requestedDelegDepth := 0
  requestedDelegChildren := 0
  base := commissionBase
}

def savedOrderA : SavedOrder := {
  operationId := "operation-A"
  idempotencyKey := "idempotency-A"
  itemId := "A"
  specSha256 := itemA.specSha256
  submissionState := .admitted
  workId := "work-A"
}

def dispatchA : DispatchInput := {
  graph := graphABC
  evidences := []
  terminalIds := []
  existingClaim := some claimA
  existingOrder := none
  itemId := "A"
  operationId := "operation-A"
  idempotencyKey := "idempotency-A"
  specSha256 := itemA.specSha256
  authorityId := "authority-1"
  knownAuthorities := ["authority-1"]
  approvalPlanDigest := graphABC.planDigest
  approvalGraphRevision := graphABC.graphRevision
  permissionExpiresEpochS := 2000
  nowEpochS := 1000
  holder := holder
  activeHolder := activeHolder
  mandateInput := mandateInput
  answerWord := ""
}

theorem approved_order_possible_once : (decideOrderDispatch dispatchA).emitOrder = true := rfl

theorem crash_after_saved_order_replays_without_second_order :
    let d := decideOrderDispatch { dispatchA with existingOrder := some savedOrderA }
    d.emitOrder = false ∧ d.idempotentReplay = true ∧ d.workId = "work-A" :=
  ⟨rfl, rfl, rfl⟩

theorem changed_digest_conflicts_without_replay :
    let d := decideOrderDispatch { dispatchA with existingOrder := some savedOrderA,
                                                    specSha256 := "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee" }
    d.emitOrder = false ∧ d.idempotentReplay = false ∧ d.errorCode = "spec_digest_mismatch" :=
  ⟨rfl, rfl, rfl⟩

theorem counterexample_changed_plan_zero_orders :
    (decideOrderDispatch { dispatchA with approvalPlanDigest := "changed-plan" }).emitOrder = false := rfl

theorem counterexample_self_check_zero_orders :
    (decideOrderDispatch { dispatchA with
      mandateInput := { mandateInput with base := { commissionBase with assessorId := "approver-1" } } }).emitOrder = false := rfl

theorem counterexample_withdrawn_permission_zero_orders :
    (decideOrderDispatch { dispatchA with
      mandateInput := { mandateInput with events := [.issued mandateRecord, .withdrawn mandateRecord.mandateId mandateRecord.grantVersion] } }).emitOrder = false := rfl

theorem counterexample_expired_permission_zero_orders :
    (decideOrderDispatch { dispatchA with permissionExpiresEpochS := 1000 }).emitOrder = false := rfl

theorem counterexample_stale_holder_zero_orders :
    (decideOrderDispatch { dispatchA with holder := { holder with generation := 6 } }).emitOrder = false := rfl

theorem counterexample_unknown_authority_zero_orders :
    (decideOrderDispatch { dispatchA with authorityId := "authority-unknown" }).emitOrder = false := rfl

theorem counterexample_reserved_answer_zero_orders :
    (decideOrderDispatch { dispatchA with answerWord := "reserved" }).emitOrder = false := rfl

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

def resultInput : ResultAckInput := {
  holder := holder
  activeHolder := activeHolder
  nowEpochS := 1000
  operationId := "operation-A"
  receiptId := "receipt-A"
  answerWord := "accepted"
  resultSaved := false
  resultVerified := false
  completionInput := verifiedCompletion
  ackInput := ackInput
}

theorem crash_before_result_save_saves_without_ack :
    let d := decideResultAndAck resultInput
    d.saveResult = true ∧ d.allowAck = false :=
  ⟨rfl, rfl⟩

theorem crash_after_result_save_ack_now_allowed :
    let d := decideResultAndAck { resultInput with resultSaved := true, resultVerified := true }
    d.saveResult = false ∧ d.allowAck = true ∧ d.newLastAckedSeq = 1 :=
  ⟨rfl, rfl, rfl⟩

theorem unverified_result_zero_ack :
    (decideResultAndAck { resultInput with resultSaved := true, resultVerified := false }).allowAck = false := rfl

theorem reserved_result_zero_save_zero_ack :
    let d := decideResultAndAck { resultInput with answerWord := "reserved" }
    d.saveResult = false ∧ d.allowAck = false :=
  ⟨rfl, rfl⟩

def openDispatchDuty : Duty := {
  dutyId := "duty-dispatch-A"
  kind := .dispatchOrder
  itemId := "A"
  operationId := "operation-A"
  status := .openDuty
}

theorem open_duty_survives_restart_witness :
    survivingOpenDuties [openDispatchDuty] [] = [openDispatchDuty] := rfl

theorem durably_closed_operation_removes_duty_witness :
    survivingOpenDuties [openDispatchDuty] ["operation-A"] = [] := rfl

end GovernanceProofs
