import GenericExecKernel

/-!
# MandateGovernance — FleetKit Governance-Layer Mandate Policy

This module sits alongside `GenericExecKernel` and reuses its types directly
(`EffectClass`, `RepoAccess`, `LandingPolicy`, `ProofRequirement`,
`DeliverableKind`, `AssessmentVerdict`, `GrantCeiling`, `CommissionCheckInput`,
`CommissionCheckDecision`, `decideCommissionCheck`).

Architectural boundary:
- The governance app (FleetKit) owns mandate/approval storage, event folding,
  version supersession, separation of rights, hold checks, and translating
  withdrawal / expiry / supersession into a Floor cancel request.
- Floor never reads approvals or mandate stores; Floor owns caller auth,
  job bounds, child <= parent bounds, idempotent replay, opaque `client_label`
  carry-through, and hard cancellation of queued / starting / running / child
  / pre-land work.
-/

namespace MandateGovernance

open GenericExecKernel

inductive MandateLookupState where
  | absent
  | unreadable
  | present
  deriving DecidableEq, Repr

structure MandateRecord where
  mandateId : String
  grantVersion : Nat
  principalId : String
  goalRev : String
  planRev : String
  criteriaRev : String
  deliveryRev : String
  deliverableKind : DeliverableKind
  grantedApproveActor : String
  grantedCommissionActor : String
  grantedChooseModeActor : String
  ceiling : GrantCeiling
  allowedRepos : List String
  allowedLandingDestinations : List String
  deriving DecidableEq, Repr

inductive MandateEvent where
  | issued (rec : MandateRecord)
  | withdrawn (mandateId : String) (grantVersion : Nat)
  deriving DecidableEq, Repr

inductive FoldedMandate where
  | absent
  | active (rec : MandateRecord)
  | withdrawn
  | superseded
  deriving DecidableEq, Repr

def foldMandateStep (mid : String) (ver : Nat) (acc : FoldedMandate) (ev : MandateEvent) : FoldedMandate :=
  match acc with
  | .withdrawn => .withdrawn
  | .superseded =>
      match ev with
      | .withdrawn m v => if m == mid && v == ver then .withdrawn else .superseded
      | .issued _ => .superseded
  | .absent =>
      match ev with
      | .issued rec =>
          if rec.mandateId == mid && rec.grantVersion == ver then .active rec
          else .absent
      | .withdrawn m v =>
          if m == mid && v == ver then .withdrawn else .absent
  | .active rec =>
      match ev with
      | .withdrawn m v =>
          if m == mid && v == ver then .withdrawn else .active rec
      | .issued nextRec =>
          if nextRec.mandateId == mid && nextRec.grantVersion > ver then .superseded
          else .active rec

def foldMandate (events : List MandateEvent) (mid : String) (ver : Nat) : FoldedMandate :=
  events.foldl (foldMandateStep mid ver) .absent

def checkMandateActive (lookup : MandateLookupState) (events : List MandateEvent)
    (mid : String) (ver : Nat) (nowEpochS : Nat) : Except String MandateRecord :=
  match lookup with
  | .unreadable => .error "mandate_unreadable"
  | .absent => .error "mandate_absent"
  | .present =>
      match foldMandate events mid ver with
      | .absent => .error "mandate_absent"
      | .withdrawn => .error "mandate_withdrawn"
      | .superseded => .error "mandate_superseded"
      | .active rec =>
          if rec.ceiling.deadlineEpochS <= nowEpochS then .error "mandate_expired"
          else .ok rec

structure MandateCommissionInput where
  lookup : MandateLookupState
  events : List MandateEvent
  mandateId : String
  grantVersion : Nat
  commissionerId : String
  modeChooserId : String
  actionHeld : Bool
  base : CommissionCheckInput
  deriving DecidableEq, Repr

def ceilingPermitsRequest (rec : MandateRecord) (base : CommissionCheckInput) : Bool :=
  base.effectClass.rank <= rec.ceiling.effectClass.rank &&
  base.repoAccess.rank <= rec.ceiling.repoAccess.rank &&
  base.landingPolicy.rank <= rec.ceiling.landingPolicy.rank &&
  rec.ceiling.minProofRequirement.rank <= base.proofRequirement.rank

def decideMandateCommission (inp : MandateCommissionInput) : CommissionCheckDecision :=
  match checkMandateActive inp.lookup inp.events inp.mandateId inp.grantVersion inp.base.nowEpochS with
  | .error code => { eligible := false, errorCode := code }
  | .ok rec =>
      if inp.actionHeld then
        { eligible := false, errorCode := "action_held" }
      else if inp.base.approverId != rec.grantedApproveActor then
        { eligible := false, errorCode := "unauthorized_approver" }
      else if inp.commissionerId != rec.grantedCommissionActor then
        { eligible := false, errorCode := "unauthorized_commissioner" }
      else if inp.modeChooserId != rec.grantedChooseModeActor then
        { eligible := false, errorCode := "unauthorized_mode_chooser" }
      else if inp.base.deliverableKind != rec.deliverableKind then
        { eligible := false, errorCode := "deliverable_kind_mismatch" }
      else if inp.base.approvedPlanRev != rec.planRev ||
              inp.base.approvedCriteriaRev != rec.criteriaRev ||
              inp.base.approvedDeliverableRev != rec.deliveryRev then
        { eligible := false, errorCode := "mandate_revision_mismatch" }
      else if !ceilingPermitsRequest rec inp.base then
        { eligible := false, errorCode := "mandate_ceiling_exceeded" }
      else
        decideCommissionCheck inp.base

structure RunningActionDecision where
  issueCancel : Bool
  allowNewChildren : Bool
  allowLanding : Bool
  deriving DecidableEq, Repr

/-- Choice A for the governance app:
    - Withdrawn, expired, or superseded mandate => issue Floor cancel and block new children/landing.
    - Unreadable approval store => NOT a withdrawal; block new children/landing without cancelling running work. -/
def decideRunningAction (lookup : MandateLookupState) (events : List MandateEvent)
    (mid : String) (ver : Nat) (nowEpochS : Nat) : RunningActionDecision :=
  match lookup with
  | .unreadable => { issueCancel := false, allowNewChildren := false, allowLanding := false }
  | .absent => { issueCancel := false, allowNewChildren := false, allowLanding := false }
  | .present =>
      match foldMandate events mid ver with
      | .active rec =>
          if rec.ceiling.deadlineEpochS <= nowEpochS then
            { issueCancel := true, allowNewChildren := false, allowLanding := false }
          else
            { issueCancel := false, allowNewChildren := true, allowLanding := true }
      | .withdrawn => { issueCancel := true, allowNewChildren := false, allowLanding := false }
      | .superseded => { issueCancel := true, allowNewChildren := false, allowLanding := false }
      | .absent => { issueCancel := false, allowNewChildren := false, allowLanding := false }

/-! ### Theorems -/

private theorem foldl_withdrawn_sticky (xs : List MandateEvent) (mid : String) (ver : Nat) :
    xs.foldl (foldMandateStep mid ver) .withdrawn = .withdrawn := by
  induction xs with
  | nil => rfl
  | cons _ tl ih => exact ih

private theorem ite_decision_true {c : Prop} [Decidable c] {e : String} {b : CommissionCheckDecision}
    (h : (if c then { eligible := false, errorCode := e } else b).eligible = true) :
    ¬ c ∧ b.eligible = true := by
  by_cases hc : c
  · simp [hc] at h
  · simp [hc] at h; exact ⟨hc, h⟩

/-- Rule 1 / 4a / 6: Any unusable mandate (absent, unreadable, withdrawn, superseded, or expired)
    never passes governance commission eligibility. -/
theorem mandate_unusable_never_commissions (inp : MandateCommissionInput) (err : String)
    (hErr : checkMandateActive inp.lookup inp.events inp.mandateId inp.grantVersion inp.base.nowEpochS = .error err) :
    (decideMandateCommission inp).eligible = false := by
  unfold decideMandateCommission
  simp [hErr]

/-- Rule 4a: Withdrawal is permanent and sticky for a given `(mandateId, grantVersion)`. -/
theorem mandate_withdrawal_sticky_for_version (prefixEvs suffixEvs : List MandateEvent)
    (mid : String) (ver : Nat)
    (hWithdrawn : foldMandate prefixEvs mid ver = .withdrawn) :
    foldMandate (prefixEvs ++ suffixEvs) mid ver = .withdrawn := by
  unfold foldMandate at hWithdrawn ⊢
  rw [List.foldl_append, hWithdrawn]
  exact foldl_withdrawn_sticky suffixEvs mid ver

/-- Rule 6: A superseded grant version never passes governance commission eligibility. -/
theorem mandate_superseded_version_never_commissions (inp : MandateCommissionInput)
    (hPres : inp.lookup = .present)
    (hSup : foldMandate inp.events inp.mandateId inp.grantVersion = .superseded) :
    (decideMandateCommission inp).eligible = false := by
  apply mandate_unusable_never_commissions inp "mandate_superseded"
  unfold checkMandateActive
  simp [hPres, hSup]

/-- Held actions are always refused by governance commissioning. -/
theorem mandate_action_held_never_commissions (inp : MandateCommissionInput)
    (hHeld : inp.actionHeld = true) :
    (decideMandateCommission inp).eligible = false := by
  unfold decideMandateCommission
  cases h : checkMandateActive inp.lookup inp.events inp.mandateId inp.grantVersion inp.base.nowEpochS with
  | error _ => rfl
  | ok _ => simp [hHeld]

/-- Separated rights (approve, commission, choose mode) are each enforced against the active mandate. -/
theorem mandate_separated_rights_enforced (inp : MandateCommissionInput) (rec : MandateRecord)
    (hOk : checkMandateActive inp.lookup inp.events inp.mandateId inp.grantVersion inp.base.nowEpochS = .ok rec)
    (hElig : (decideMandateCommission inp).eligible = true) :
    inp.base.approverId = rec.grantedApproveActor ∧
    inp.commissionerId = rec.grantedCommissionActor ∧
    inp.modeChooserId = rec.grantedChooseModeActor ∧
    inp.actionHeld = false := by
  unfold decideMandateCommission at hElig
  rw [hOk] at hElig
  have ⟨hHeld, h1⟩ := ite_decision_true hElig
  have ⟨hApp, h2⟩ := ite_decision_true h1
  have ⟨hCom, h3⟩ := ite_decision_true h2
  have ⟨hMode, _⟩ := ite_decision_true h3
  simp only [bne_iff_ne, ne_eq, Decidable.not_not, Bool.not_eq_true] at hHeld hApp hCom hMode
  exact ⟨hApp, hCom, hMode, hHeld⟩

/-- Author and assessor separation from approver is preserved through `decideCommissionCheck`. -/
theorem mandate_author_and_assessor_separate_from_approver (inp : MandateCommissionInput)
    (hElig : (decideMandateCommission inp).eligible = true) :
    inp.base.authorId ≠ inp.base.approverId ∧
    inp.base.assessorId ≠ inp.base.authorId ∧
    inp.base.assessorId ≠ inp.base.approverId := by
  unfold decideMandateCommission at hElig
  cases hAct : checkMandateActive inp.lookup inp.events inp.mandateId inp.grantVersion inp.base.nowEpochS with
  | error _ => simp [hAct] at hElig
  | ok rec =>
      rw [hAct] at hElig
      have ⟨_, h1⟩ := ite_decision_true hElig
      have ⟨_, h2⟩ := ite_decision_true h1
      have ⟨_, h3⟩ := ite_decision_true h2
      have ⟨_, h4⟩ := ite_decision_true h3
      have ⟨_, h5⟩ := ite_decision_true h4
      have ⟨_, h6⟩ := ite_decision_true h5
      have ⟨_, hBase⟩ := ite_decision_true h6
      unfold decideCommissionCheck at hBase
      have ⟨_, hb1⟩ := ite_decision_true hBase
      have ⟨_, hb2⟩ := ite_decision_true hb1
      have ⟨hAuAp, hb3⟩ := ite_decision_true hb2
      have ⟨hAs, _⟩ := ite_decision_true hb3
      simp only [beq_iff_eq, Bool.or_eq_true, not_or] at hAuAp hAs
      exact ⟨hAuAp, hAs.1, hAs.2⟩

/-- Coding anti-downgrade: a `.requiredLandedCode` mandate only admits `.landGated` + `.write` + `.landedCommit`. -/
theorem mandate_coding_anti_downgrade (inp : MandateCommissionInput)
    (hKind : inp.base.deliverableKind = .requiredLandedCode)
    (hElig : (decideMandateCommission inp).eligible = true) :
    inp.base.effectClass = .landGated ∧
    inp.base.repoAccess = .write ∧
    inp.base.proofRequirement = .landedCommit := by
  unfold decideMandateCommission at hElig
  cases hAct : checkMandateActive inp.lookup inp.events inp.mandateId inp.grantVersion inp.base.nowEpochS with
  | error _ => simp [hAct] at hElig
  | ok rec =>
      rw [hAct] at hElig
      have ⟨_, h1⟩ := ite_decision_true hElig
      have ⟨_, h2⟩ := ite_decision_true h1
      have ⟨_, h3⟩ := ite_decision_true h2
      have ⟨_, h4⟩ := ite_decision_true h3
      have ⟨_, h5⟩ := ite_decision_true h4
      have ⟨_, h6⟩ := ite_decision_true h5
      have ⟨_, hBase⟩ := ite_decision_true h6
      unfold decideCommissionCheck at hBase
      have ⟨_, hb1⟩ := ite_decision_true hBase
      have ⟨_, hb2⟩ := ite_decision_true hb1
      have ⟨_, hb3⟩ := ite_decision_true hb2
      have ⟨_, hb4⟩ := ite_decision_true hb3
      have ⟨_, hb5⟩ := ite_decision_true hb4
      have ⟨_, hb6⟩ := ite_decision_true hb5
      have ⟨_, hb7⟩ := ite_decision_true hb6
      have ⟨_, hb8⟩ := ite_decision_true hb7
      have ⟨_, hb9⟩ := ite_decision_true hb8
      have ⟨_, hb10⟩ := ite_decision_true hb9
      have ⟨_, hb11⟩ := ite_decision_true hb10
      have ⟨_, hb12⟩ := ite_decision_true hb11
      have ⟨_, hb13⟩ := ite_decision_true hb12
      have ⟨_, hb14⟩ := ite_decision_true hb13
      have ⟨_, hb15⟩ := ite_decision_true hb14
      rw [hKind] at hb15
      simp only at hb15
      have ⟨_, hc1⟩ := ite_decision_true hb15
      have ⟨hc2, _⟩ := ite_decision_true hc1
      simp only [Bool.or_eq_true, bne_iff_ne, ne_eq, not_or, Decidable.not_not] at hc2
      exact ⟨hc2.1.1.1.1.1, hc2.1.1.1.1.2, hc2.2⟩

/-- Report mandates refuse repository writes and require `.read`, `.none`, and `.turnEvidence`. -/
theorem mandate_report_refuses_write (inp : MandateCommissionInput)
    (hKind : inp.base.deliverableKind = .report)
    (hElig : (decideMandateCommission inp).eligible = true) :
    inp.base.repoAccess = .read ∧
    inp.base.landingPolicy = .none ∧
    inp.base.proofRequirement = .turnEvidence := by
  unfold decideMandateCommission at hElig
  cases hAct : checkMandateActive inp.lookup inp.events inp.mandateId inp.grantVersion inp.base.nowEpochS with
  | error _ => simp [hAct] at hElig
  | ok rec =>
      rw [hAct] at hElig
      have ⟨_, h1⟩ := ite_decision_true hElig
      have ⟨_, h2⟩ := ite_decision_true h1
      have ⟨_, h3⟩ := ite_decision_true h2
      have ⟨_, h4⟩ := ite_decision_true h3
      have ⟨_, h5⟩ := ite_decision_true h4
      have ⟨_, h6⟩ := ite_decision_true h5
      have ⟨_, hBase⟩ := ite_decision_true h6
      unfold decideCommissionCheck at hBase
      have ⟨_, hb1⟩ := ite_decision_true hBase
      have ⟨_, hb2⟩ := ite_decision_true hb1
      have ⟨_, hb3⟩ := ite_decision_true hb2
      have ⟨_, hb4⟩ := ite_decision_true hb3
      have ⟨_, hb5⟩ := ite_decision_true hb4
      have ⟨_, hb6⟩ := ite_decision_true hb5
      have ⟨_, hb7⟩ := ite_decision_true hb6
      have ⟨_, hb8⟩ := ite_decision_true hb7
      have ⟨_, hb9⟩ := ite_decision_true hb8
      have ⟨_, hb10⟩ := ite_decision_true hb9
      have ⟨_, hb11⟩ := ite_decision_true hb10
      have ⟨_, hb12⟩ := ite_decision_true hb11
      have ⟨_, hb13⟩ := ite_decision_true hb12
      have ⟨_, hb14⟩ := ite_decision_true hb13
      have ⟨_, hb15⟩ := ite_decision_true hb14
      rw [hKind] at hb15
      simp only at hb15
      have ⟨hc, _⟩ := ite_decision_true hb15
      simp only [Bool.or_eq_true, bne_iff_ne, ne_eq, not_or, Decidable.not_not] at hc
      exact ⟨hc.1.1.1.1.2, hc.1.1.1.2, hc.2⟩

/-- Rule 7a (Choice A): Withdrawn, expired, or superseded mandates trigger Floor cancellation
    and block new children and landing. -/
theorem running_withdrawn_issues_cancel (events : List MandateEvent)
    (mid : String) (ver nowEpochS : Nat)
    (hW : foldMandate events mid ver = .withdrawn) :
    decideRunningAction .present events mid ver nowEpochS =
      { issueCancel := true, allowNewChildren := false, allowLanding := false } := by
  unfold decideRunningAction
  simp [hW]

theorem running_superseded_issues_cancel (events : List MandateEvent)
    (mid : String) (ver nowEpochS : Nat)
    (hS : foldMandate events mid ver = .superseded) :
    decideRunningAction .present events mid ver nowEpochS =
      { issueCancel := true, allowNewChildren := false, allowLanding := false } := by
  unfold decideRunningAction
  simp [hS]

theorem running_expired_issues_cancel (events : List MandateEvent)
    (mid : String) (ver nowEpochS : Nat) (rec : MandateRecord)
    (hAct : foldMandate events mid ver = .active rec)
    (hExp : rec.ceiling.deadlineEpochS <= nowEpochS) :
    decideRunningAction .present events mid ver nowEpochS =
      { issueCancel := true, allowNewChildren := false, allowLanding := false } := by
  unfold decideRunningAction
  simp [hAct, hExp]

/-- Rule 7b: Unreadable approval state is NOT a withdrawal: it blocks new children and landing
    without issuing a Floor cancel for running work. -/
theorem running_unreadable_blocks_without_cancel (events : List MandateEvent)
    (mid : String) (ver nowEpochS : Nat) :
    decideRunningAction .unreadable events mid ver nowEpochS =
      { issueCancel := false, allowNewChildren := false, allowLanding := false } := rfl

/-- Non-vacuity witness: direct owner approval (`owner-1` is principal, approver, commissioner,
    and mode-chooser while `author-1` and `assessor-1` are distinct) is eligible. -/
theorem mandate_direct_owner_approval_permitted :
    ∃ inp : MandateCommissionInput,
      inp.base.approverId = inp.commissionerId ∧
      inp.commissionerId = inp.modeChooserId ∧
      (decideMandateCommission inp).eligible = true := by
  let ceil : GrantCeiling := {
    effectClass := .landGated
    repoAccess := .write
    landingPolicy := .branchGated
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
  let mrec : MandateRecord := {
    mandateId := "mnd-example-1"
    grantVersion := 1
    principalId := "owner-1"
    goalRev := "goal-r1"
    planRev := "plan-r1"
    criteriaRev := "crit-r1"
    deliveryRev := "deliv-r1"
    deliverableKind := .requiredLandedCode
    grantedApproveActor := "owner-1"
    grantedCommissionActor := "owner-1"
    grantedChooseModeActor := "owner-1"
    ceiling := ceil
    allowedRepos := ["acme-org/widget-service"]
    allowedLandingDestinations := ["refs/heads/candidate/example"]
  }
  let base : CommissionCheckInput := {
    authenticatedPrincipalId := "owner-1"
    approverId := "owner-1"
    authorId := "author-1"
    assessorId := "assessor-1"
    approvalId := "mnd-example-1:1"
    assessmentId := "assess-1"
    approvedAssessmentId := "assess-1"
    approvalRevoked := false
    approvalExpiresEpochS := 2000
    nowEpochS := 1000
    assessmentVerdict := .pass
    requestedDeliverableRev := "deliv-r1"
    approvedDeliverableRev := "deliv-r1"
    assessedDeliverableRev := "deliv-r1"
    requestedPlanRev := "plan-r1"
    approvedPlanRev := "plan-r1"
    assessedPlanRev := "plan-r1"
    requestedCriteriaRev := "crit-r1"
    approvedCriteriaRev := "crit-r1"
    assessedCriteriaRev := "crit-r1"
    deliverableKind := .requiredLandedCode
    repoLandingAvailable := true
    effectClass := .landGated
    repoAccess := .write
    landingPolicy := .branchGated
    proofRequirement := .landedCommit
    delegationEnabled := false
    delegationSupported := false
    selectedBranch := "feat/example"
    selectedLandingDestination := "refs/heads/candidate/example"
  }
  exact ⟨{
    lookup := .present
    events := [.issued mrec]
    mandateId := "mnd-example-1"
    grantVersion := 1
    commissionerId := "owner-1"
    modeChooserId := "owner-1"
    actionHeld := false
    base := base
  }, rfl, rfl, rfl⟩

end MandateGovernance
