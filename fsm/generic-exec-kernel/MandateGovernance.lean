import GenericExecKernel

/-!
# MandateGovernance — FleetKit Governance-Layer Mandate Policy

Sits alongside `GenericExecKernel` and reuses its types directly
(`EffectClass`, `RepoAccess`, `LandingPolicy`, `ProofRequirement`,
`DeliverableKind`, `AssessmentVerdict`, `GrantCeiling`, `CommissionCheckInput`,
`CommissionCheckDecision`, `decideCommissionCheck`).

Architectural boundary:
- The governance app (FleetKit) owns mandate/approval storage, order-independent
  event folding (`latestIssuedVersion`), full ceiling validation (including job
  deadline <= approval expiry so Floor stops by itself on expiry), separation of
  rights, hold checks, and translating withdrawal / expiry / supersession /
  absent approval into a Floor cancel request (retried by FleetKit's cancel loop
  until Floor confirms).
- Floor never reads approvals or mandate stores; Floor (`workspec.v1`) owns
  caller auth, job bounds, child <= parent bounds, idempotent replay, opaque
  `client_label` carry-through, hard cancel + child cascade, and pre-push Lander
  re-check.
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
  tenantId : String
  environment : String
  goalRev : String
  planRev : String := ""
  criteriaRev : String
  deliveryRev : String
  mandateRepo : String := ""
  mandateIssue : Nat := 0
  sourceBodySha256 : String := ""
  snapshotSha256 : String := ""
  hasChildCeiling : Bool := false
  childCeiling : ChildCeiling := defaultChildCeiling
  deliverableKind : DeliverableKind
  grantedApproveActor : String
  grantedCommissionActor : String
  grantedChooseModeActor : String
  ceiling : GrantCeiling
  allowedRepos : List String
  allowedSourceRefs : List String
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

/-- Order-independent maximum issued `grantVersion` for `mid` across the entire event list. -/
def latestIssuedVersion (events : List MandateEvent) (mid : String) : Nat :=
  events.foldl (fun acc ev =>
    match ev with
    | .issued rec => if rec.mandateId == mid then max acc rec.grantVersion else acc
    | .withdrawn _ _ => acc) 0

def hasWithdrawnEvent (events : List MandateEvent) (mid : String) (ver : Nat) : Bool :=
  events.any (fun ev =>
    match ev with
    | .withdrawn m v => m == mid && v == ver
    | .issued _ => false)

def findIssuedRecord (events : List MandateEvent) (mid : String) (ver : Nat) : Option MandateRecord :=
  match events with
  | [] => none
  | .issued rec :: tl =>
      if rec.mandateId == mid && rec.grantVersion == ver then some rec
      else findIssuedRecord tl mid ver
  | .withdrawn _ _ :: tl =>
      findIssuedRecord tl mid ver

/-- Order-independent fold:
    - Any `withdrawn(mid, ver)` makes `(mid, ver)` permanently `.withdrawn`.
    - Any `issued` for `mid` with `grantVersion > ver` (regardless of list order)
      makes `(mid, ver)` `.superseded`.
    - Otherwise `.active rec` if issued, else `.absent`. -/
def foldMandate (events : List MandateEvent) (mid : String) (ver : Nat) : FoldedMandate :=
  if hasWithdrawnEvent events mid ver then
    .withdrawn
  else
    match findIssuedRecord events mid ver with
    | none => .absent
    | some rec =>
        if latestIssuedVersion events mid > ver then
          .superseded
        else
          .active rec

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
  requestedGoalRev : String
  requestedSourceRepo : String
  requestedSourceIssue : Nat
  requestedSourceBodySha256 : String
  requestedSnapshotSha256 : String
  requestedTenantId : String
  requestedEnvironment : String
  requestedRepo : String
  requestedSourceRef : String
  requestedPreviewAccess : PreviewAccess
  requestedEgressProfile : EgressProfile
  requestedGithubApiAccess : GithubApiAccess
  requestedDeadlineEpochS : Nat
  requestedTimeoutSeconds : Nat
  requestedSeats : Nat
  requestedBriefBytes : Nat
  requestedDelegDepth : Nat
  requestedDelegChildren : Nat
  hasChildCeiling : Bool := false
  childCeiling : ChildCeiling := defaultChildCeiling
  base : CommissionCheckInput
  deriving DecidableEq, Repr

structure MandateCommissionDecision where
  eligible : Bool
  mandateId : String
  grantVersion : Nat
  errorCode : String
  deriving DecidableEq, Repr

def expectedApprovalId (mid : String) (ver : Nat) : String :=
  s!"{mid}:{ver}"

def ceilingPermitsRequest (rec : MandateRecord) (inp : MandateCommissionInput) : Bool :=
  inp.requestedTenantId == rec.tenantId &&
  inp.requestedEnvironment == rec.environment &&
  inp.base.effectClass.rank <= rec.ceiling.effectClass.rank &&
  inp.base.repoAccess.rank <= rec.ceiling.repoAccess.rank &&
  inp.base.landingPolicy.rank <= rec.ceiling.landingPolicy.rank &&
  inp.requestedPreviewAccess.rank <= rec.ceiling.previewAccess.rank &&
  inp.requestedEgressProfile.rank <= rec.ceiling.egressProfile.rank &&
  inp.requestedGithubApiAccess.rank <= rec.ceiling.githubApiAccess.rank &&
  rec.ceiling.minProofRequirement.rank <= inp.base.proofRequirement.rank &&
  rec.allowedRepos.contains inp.requestedRepo &&
  rec.allowedSourceRefs.contains inp.requestedSourceRef &&
  (inp.base.landingPolicy == .none || rec.allowedLandingDestinations.contains inp.base.selectedLandingDestination) &&
  inp.requestedDeadlineEpochS <= rec.ceiling.deadlineEpochS &&
  inp.requestedTimeoutSeconds <= rec.ceiling.remainingTimeoutSeconds &&
  inp.requestedSeats <= rec.ceiling.remainingSeats &&
  inp.requestedBriefBytes <= rec.ceiling.maxBriefBytes &&
  (!inp.base.delegationEnabled ||
    (rec.ceiling.delegationAllowed &&
     inp.requestedDelegDepth <= rec.ceiling.remainingDepth &&
     inp.requestedDelegChildren <= rec.ceiling.remainingChildren &&
     inp.hasChildCeiling == rec.hasChildCeiling &&
     childCeilingFits inp.childCeiling rec.childCeiling &&
     allIn inp.childCeiling.landingDestinations rec.allowedLandingDestinations))

def childCeilingRefusal (rec : MandateRecord) (inp : MandateCommissionInput) : Option String :=
  if !rec.hasChildCeiling then some "child_ceiling_missing"
  else if !inp.hasChildCeiling then some "child_ceiling_request_missing"
  else if inp.childCeiling.effectClass.rank > rec.childCeiling.effectClass.rank then some "child_ceiling_effect_exceeded"
  else if inp.childCeiling.repoAccess.rank > rec.childCeiling.repoAccess.rank then some "child_ceiling_repo_exceeded"
  else if inp.childCeiling.landingPolicy.rank > rec.childCeiling.landingPolicy.rank then some "child_ceiling_landing_exceeded"
  else if !allIn inp.childCeiling.landingDestinations rec.childCeiling.landingDestinations then some "child_ceiling_destination_exceeded"
  else if inp.childCeiling.previewAccess.rank > rec.childCeiling.previewAccess.rank then some "child_ceiling_preview_exceeded"
  else if inp.childCeiling.egressProfile.rank > rec.childCeiling.egressProfile.rank then some "child_ceiling_egress_exceeded"
  else if inp.childCeiling.githubApiAccess.rank > rec.childCeiling.githubApiAccess.rank then some "child_ceiling_github_exceeded"
  else none

def sourceBindingPermits (rec : MandateRecord) (inp : MandateCommissionInput) : Bool :=
  (inp.requestedSourceRepo.isEmpty && inp.requestedSourceIssue == 0 && inp.requestedSourceBodySha256.isEmpty) ||
  (!rec.mandateRepo.isEmpty && rec.mandateIssue > 0 && !rec.sourceBodySha256.isEmpty &&
  inp.requestedSourceRepo == rec.mandateRepo &&
  inp.requestedSourceIssue == rec.mandateIssue &&
  !inp.requestedSourceBodySha256.isEmpty && inp.requestedSourceBodySha256 == rec.sourceBodySha256 &&
  (inp.requestedSnapshotSha256.isEmpty ||
    (!rec.snapshotSha256.isEmpty && inp.requestedSnapshotSha256 == rec.snapshotSha256)))

def ceilingRefusal (rec : MandateRecord) (inp : MandateCommissionInput) : Option String :=
  if inp.base.delegationEnabled then
    match childCeilingRefusal rec inp with
    | some code => some code
    | none => if ceilingPermitsRequest rec inp then none else some "mandate_ceiling_exceeded"
  else if ceilingPermitsRequest rec inp then none else some "mandate_ceiling_exceeded"

theorem ceiling_refusal_none_implies_within (rec : MandateRecord) (inp : MandateCommissionInput)
    (h : ceilingRefusal rec inp = none) : ceilingPermitsRequest rec inp = true := by
  unfold ceilingRefusal at h
  by_cases hd : inp.base.delegationEnabled = true
  · simp only [hd, ite_true] at h
    cases hcc : childCeilingRefusal rec inp with
    | some code => simp [hcc] at h
    | none =>
        simp only [hcc] at h
        by_cases hc : ceilingPermitsRequest rec inp = true
        · exact hc
        · simp [hc] at h
  · simp [hd] at h
    by_cases hc : ceilingPermitsRequest rec inp = true
    · exact hc
    · simp [hc] at h

def refuseMandate (code : String) : MandateCommissionDecision :=
  { eligible := false, mandateId := "", grantVersion := 0, errorCode := code }

def decideMandateCommission (inp : MandateCommissionInput) : MandateCommissionDecision :=
  match checkMandateActive inp.lookup inp.events inp.mandateId inp.grantVersion inp.base.nowEpochS with
  | .error code => refuseMandate code
  | .ok rec =>
      if inp.actionHeld then
        refuseMandate "action_held"
      else if inp.base.approverId.isEmpty || inp.commissionerId.isEmpty || inp.modeChooserId.isEmpty then
        refuseMandate "missing_actor_id"
      else if inp.base.approverId != rec.grantedApproveActor then
        refuseMandate "unauthorized_approver"
      else if inp.commissionerId != rec.grantedCommissionActor then
        refuseMandate "unauthorized_commissioner"
      else if inp.modeChooserId != rec.grantedChooseModeActor then
        refuseMandate "unauthorized_mode_chooser"
      else if inp.base.approvalId != expectedApprovalId rec.mandateId rec.grantVersion then
        refuseMandate "approval_id_mismatch"
      else if inp.requestedGoalRev.isEmpty || inp.requestedGoalRev != rec.goalRev then
        refuseMandate "goal_revision_mismatch"
      else if !sourceBindingPermits rec inp then
        refuseMandate "mandate_source_binding_mismatch"
      else if inp.base.deliverableKind != rec.deliverableKind then
        refuseMandate "deliverable_kind_mismatch"
      else if inp.base.approvedPlanRev != rec.planRev ||
              inp.base.approvedCriteriaRev != rec.criteriaRev ||
              inp.base.approvedDeliverableRev != rec.deliveryRev then
        refuseMandate "mandate_revision_mismatch"
      else if inp.base.deliverableKind == .requiredLandedCode &&
              inp.base.landingPolicy != rec.ceiling.landingPolicy then
        refuseMandate "landing_policy_mismatch"
      else if (ceilingRefusal rec inp).isSome then
        refuseMandate ((ceilingRefusal rec inp).getD "mandate_ceiling_exceeded")
      else
        let baseDec := decideCommissionCheck inp.base
        if baseDec.eligible then
          { eligible := true, mandateId := rec.mandateId, grantVersion := rec.grantVersion, errorCode := "" }
        else
          refuseMandate baseDec.errorCode

structure RunningActionDecision where
  issueCancel : Bool
  allowNewChildren : Bool
  allowLanding : Bool
  deriving DecidableEq, Repr

/-- Choice A for running work:
    - Absent, withdrawn, expired, or superseded mandate => issue Floor cancel (`issueCancel = true`)
      and block new children / landing (preserves old R7a absent-cancels behaviour).
    - Unreadable approval store (R7b Option A) => NOT a withdrawal: nothing new starts or spawns
      (`allowNewChildren = false`), no Floor cancel is issued (`issueCancel = false`), and an
      already-running job may finish and land (`allowLanding = true`, honestly reflecting that
      Floor has no separate non-cancel do-not-land signal). -/
def decideRunningAction (lookup : MandateLookupState) (events : List MandateEvent)
    (mid : String) (ver : Nat) (nowEpochS : Nat) : RunningActionDecision :=
  match lookup with
  | .unreadable => { issueCancel := false, allowNewChildren := false, allowLanding := true }
  | .absent => { issueCancel := true, allowNewChildren := false, allowLanding := false }
  | .present =>
      match foldMandate events mid ver with
      | .active rec =>
          if rec.ceiling.deadlineEpochS <= nowEpochS then
            { issueCancel := true, allowNewChildren := false, allowLanding := false }
          else
            { issueCancel := false, allowNewChildren := true, allowLanding := true }
      | .withdrawn => { issueCancel := true, allowNewChildren := false, allowLanding := false }
      | .superseded => { issueCancel := true, allowNewChildren := false, allowLanding := false }
      | .absent => { issueCancel := true, allowNewChildren := false, allowLanding := false }

/-! ### Helper Lemmas -/

private theorem ite_refuse_true {c : Prop} [Decidable c] {e : String} {b : MandateCommissionDecision}
    (h : (if c then refuseMandate e else b).eligible = true) :
    ¬ c ∧ b.eligible = true := by
  by_cases hc : c
  · simp [hc, refuseMandate] at h
  · simp [hc] at h; exact ⟨hc, h⟩

private theorem ite_base_true {c : Prop} [Decidable c] {e : String} {b : CommissionCheckDecision}
    (h : (if c then { eligible := false, errorCode := e } else b).eligible = true) :
    ¬ c ∧ b.eligible = true := by
  by_cases hc : c
  · simp [hc] at h
  · simp [hc] at h; exact ⟨hc, h⟩

private theorem foldl_max_ge_init (events : List MandateEvent) (mid : String) (init : Nat) :
    init <= events.foldl (fun acc ev =>
      match ev with
      | .issued rec => if rec.mandateId == mid then max acc rec.grantVersion else acc
      | .withdrawn _ _ => acc) init := by
  induction events generalizing init with
  | nil => exact Nat.le_refl init
  | cons ev tl ih =>
      cases ev with
      | withdrawn _ _ => exact ih init
      | issued rec =>
          simp only [List.foldl_cons]
          by_cases h : (rec.mandateId == mid) = true
          · simp only [h, ite_true]
            exact Nat.le_trans (Nat.le_max_left init rec.grantVersion) (ih (max init rec.grantVersion))
          · simp only [h, Bool.false_eq_true, ite_false]
            exact ih init

private theorem latestIssuedVersion_ge_of_mem (events : List MandateEvent) (mid : String)
    (rec : MandateRecord) (hMem : MandateEvent.issued rec ∈ events) (hId : rec.mandateId = mid) :
    rec.grantVersion <= latestIssuedVersion events mid := by
  unfold latestIssuedVersion
  suffices ∀ init, rec.grantVersion <= events.foldl (fun acc ev =>
      match ev with
      | .issued r => if r.mandateId == mid then max acc r.grantVersion else acc
      | .withdrawn _ _ => acc) init from this 0
  induction events with
  | nil => cases hMem
  | cons ev tl ih =>
      intro init
      simp only [List.foldl_cons]
      cases hMem with
      | head =>
          simp only [hId, beq_self_eq_true, ite_true]
          exact Nat.le_trans (Nat.le_max_right init rec.grantVersion) (foldl_max_ge_init tl mid (max init rec.grantVersion))
      | tail _ hTl =>
          exact ih hTl _

private theorem findIssuedRecord_matches_id_ver (events : List MandateEvent) (mid : String)
    (ver : Nat) (rec : MandateRecord)
    (hFind : findIssuedRecord events mid ver = some rec) :
    rec.mandateId = mid ∧ rec.grantVersion = ver := by
  induction events with
  | nil => cases hFind
  | cons ev tl ih =>
      cases ev with
      | withdrawn _ _ => exact ih hFind
      | issued r0 =>
          unfold findIssuedRecord at hFind
          by_cases hc : (r0.mandateId == mid && r0.grantVersion == ver) = true
          · simp only [hc, ite_true, Option.some.injEq] at hFind
            subst hFind
            simp only [Bool.and_eq_true, beq_iff_eq] at hc
            exact hc
          · simp only [hc, Bool.false_eq_true, ite_false] at hFind
            exact ih hFind

private theorem checkMandateActive_ok_matches_id_ver (lookup : MandateLookupState)
    (events : List MandateEvent) (mid : String) (ver nowEpochS : Nat) (rec : MandateRecord)
    (hOk : checkMandateActive lookup events mid ver nowEpochS = .ok rec) :
    rec.mandateId = mid ∧ rec.grantVersion = ver := by
  unfold checkMandateActive at hOk
  cases lookup with
  | unreadable => cases hOk
  | absent => cases hOk
  | present =>
      unfold foldMandate at hOk
      by_cases hW : hasWithdrawnEvent events mid ver = true
      · simp [hW] at hOk
      · simp only [hW, Bool.false_eq_true, ite_false] at hOk
        cases hF : findIssuedRecord events mid ver with
        | none => simp [hF] at hOk
        | some r =>
            simp only [hF] at hOk
            by_cases hSup : latestIssuedVersion events mid > ver
            · simp [hSup] at hOk
            · simp only [hSup, ite_false] at hOk
              by_cases hExp : r.ceiling.deadlineEpochS <= nowEpochS
              · simp [hExp] at hOk
              · simp only [hExp, ite_false, Except.ok.injEq] at hOk
                subst hOk
                exact findIssuedRecord_matches_id_ver events mid ver r hF

/-! ### Core Theorems -/

/-- Rule 1 / 4a / 6: Any unusable mandate (absent, unreadable, withdrawn, superseded, or expired)
    never passes governance commission eligibility. -/
theorem mandate_unusable_never_commissions (inp : MandateCommissionInput) (err : String)
    (hErr : checkMandateActive inp.lookup inp.events inp.mandateId inp.grantVersion inp.base.nowEpochS = .error err) :
    (decideMandateCommission inp).eligible = false := by
  unfold decideMandateCommission
  simp [hErr, refuseMandate]

/-- Rule 4a: Withdrawal is permanently sticky for `(mandateId, grantVersion)` in any order. -/
theorem mandate_withdrawal_sticky_for_version (events : List MandateEvent)
    (mid : String) (ver : Nat)
    (hW : MandateEvent.withdrawn mid ver ∈ events) :
    foldMandate events mid ver = .withdrawn := by
  unfold foldMandate hasWithdrawnEvent
  have hAny : events.any (fun ev => match ev with | .withdrawn m v => m == mid && v == ver | .issued _ => false) = true := by
    rw [List.any_eq_true]
    exact ⟨.withdrawn mid ver, hW, by simp⟩
  simp [hAny]

/-- Rule 6 (order-independent): If any issued event for `mid` has `grantVersion > ver`,
    then `ver` is never active in ANY event order (returns `.superseded` unless `.withdrawn`). -/
theorem mandate_superseded_any_order (events : List MandateEvent)
    (mid : String) (ver : Nat) (newer : MandateRecord)
    (hMem : MandateEvent.issued newer ∈ events)
    (hId : newer.mandateId = mid)
    (hGt : newer.grantVersion > ver)
    (hNotW : hasWithdrawnEvent events mid ver = false)
    (hFound : (findIssuedRecord events mid ver).isSome = true) :
    foldMandate events mid ver = .superseded := by
  unfold foldMandate
  simp only [hNotW, Bool.false_eq_true, ite_false]
  cases hF : findIssuedRecord events mid ver with
  | none => simp [hF] at hFound
  | some _ =>
      have hGe : newer.grantVersion <= latestIssuedVersion events mid :=
        latestIssuedVersion_ge_of_mem events mid newer hMem hId
      have hLatestGt : latestIssuedVersion events mid > ver := Nat.lt_of_lt_of_le hGt hGe
      simp [hLatestGt]

theorem mandate_superseded_version_never_commissions (inp : MandateCommissionInput)
    (newer : MandateRecord)
    (hMem : MandateEvent.issued newer ∈ inp.events)
    (hId : newer.mandateId = inp.mandateId)
    (hGt : newer.grantVersion > inp.grantVersion) :
    (decideMandateCommission inp).eligible = false := by
  unfold decideMandateCommission checkMandateActive
  cases inp.lookup with
  | unreadable => rfl
  | absent => rfl
  | present =>
      unfold foldMandate
      by_cases hW : hasWithdrawnEvent inp.events inp.mandateId inp.grantVersion = true
      · simp [hW, refuseMandate]
      · simp only [hW, Bool.false_eq_true, ite_false]
        cases hF : findIssuedRecord inp.events inp.mandateId inp.grantVersion with
        | none => simp [refuseMandate]
        | some _ =>
            have hGe : newer.grantVersion <= latestIssuedVersion inp.events inp.mandateId :=
              latestIssuedVersion_ge_of_mem inp.events inp.mandateId newer hMem hId
            have hLatestGt : latestIssuedVersion inp.events inp.mandateId > inp.grantVersion :=
              Nat.lt_of_lt_of_le hGt hGe
            simp [hLatestGt, refuseMandate]

/-- Held actions are always refused. -/
theorem mandate_action_held_never_commissions (inp : MandateCommissionInput)
    (hHeld : inp.actionHeld = true) :
    (decideMandateCommission inp).eligible = false := by
  unfold decideMandateCommission
  cases h : checkMandateActive inp.lookup inp.events inp.mandateId inp.grantVersion inp.base.nowEpochS with
  | error _ => rfl
  | ok _ => simp [hHeld, refuseMandate]

/-- Empty approver, commissioner, or mode chooser is always refused. -/
theorem mandate_empty_actors_refused (inp : MandateCommissionInput)
    (hEmpty : inp.base.approverId.isEmpty = true ∨ inp.commissionerId.isEmpty = true ∨ inp.modeChooserId.isEmpty = true) :
    (decideMandateCommission inp).eligible = false := by
  unfold decideMandateCommission
  cases h : checkMandateActive inp.lookup inp.events inp.mandateId inp.grantVersion inp.base.nowEpochS with
  | error _ => rfl
  | ok _ =>
      by_cases hHeld : inp.actionHeld = true
      · simp [hHeld, refuseMandate]
      · rcases hEmpty with hE | hE | hE <;> simp [hHeld, hE, refuseMandate]

/-- Rule 2 (old `floor_2`): Eligible commissioning implies the job request fits completely
    within the active mandate's `GrantCeiling`, including repo, source ref, landing destination,
    job deadline <= approval expiry, timeout, seats, brief size, and delegation bounds. -/
theorem mandate_eligible_implies_within_ceiling (inp : MandateCommissionInput) (rec : MandateRecord)
    (hOk : checkMandateActive inp.lookup inp.events inp.mandateId inp.grantVersion inp.base.nowEpochS = .ok rec)
    (hElig : (decideMandateCommission inp).eligible = true) :
    ceilingPermitsRequest rec inp = true := by
  unfold decideMandateCommission at hElig
  rw [hOk] at hElig
  have ⟨_, h1⟩ := ite_refuse_true hElig
  have ⟨_, h2⟩ := ite_refuse_true h1
  have ⟨_, h3⟩ := ite_refuse_true h2
  have ⟨_, h4⟩ := ite_refuse_true h3
  have ⟨_, h5⟩ := ite_refuse_true h4
  have ⟨_, h6⟩ := ite_refuse_true h5
  have ⟨_, h7⟩ := ite_refuse_true h6
  have ⟨_, h8⟩ := ite_refuse_true h7
  have ⟨_, h9⟩ := ite_refuse_true h8
  have ⟨_, h10⟩ := ite_refuse_true h9
  have ⟨_, h11⟩ := ite_refuse_true h10
  have ⟨hCeil, _⟩ := ite_refuse_true h11
  have hNone : ceilingRefusal rec inp = none := by
    cases hc : ceilingRefusal rec inp with
    | none => rfl
    | some code => simp [hc] at hCeil
  exact ceiling_refusal_none_implies_within rec inp hNone

/-- Old `fleetkit_eligible_binds_same_mandate`: Eligible decision returns the exact active
    `mandateId` and `grantVersion`, binds `base.approvalId` to `s!"{mandateId}:{grantVersion}"`,
    and binds `requestedGoalRev` to `rec.goalRev`. -/
theorem mandate_eligible_binds_same_mandate (inp : MandateCommissionInput) (rec : MandateRecord)
    (hOk : checkMandateActive inp.lookup inp.events inp.mandateId inp.grantVersion inp.base.nowEpochS = .ok rec)
    (hElig : (decideMandateCommission inp).eligible = true) :
    (decideMandateCommission inp).mandateId = inp.mandateId ∧
    (decideMandateCommission inp).grantVersion = inp.grantVersion ∧
    inp.base.approvalId = expectedApprovalId inp.mandateId inp.grantVersion ∧
    inp.requestedGoalRev = rec.goalRev := by
  have ⟨hRecId, hRecVer⟩ := checkMandateActive_ok_matches_id_ver _ _ _ _ _ _ hOk
  unfold decideMandateCommission at hElig ⊢
  rw [hOk] at hElig ⊢
  have ⟨hHeld, h1⟩ := ite_refuse_true hElig
  have ⟨hEmpty, h2⟩ := ite_refuse_true h1
  have ⟨hApp, h3⟩ := ite_refuse_true h2
  have ⟨hCom, h4⟩ := ite_refuse_true h3
  have ⟨hMode, h5⟩ := ite_refuse_true h4
  have ⟨hAppId, h6⟩ := ite_refuse_true h5
  have ⟨hGoal, h7⟩ := ite_refuse_true h6
  have ⟨hSource, h8⟩ := ite_refuse_true h7
  have ⟨hKind, h9⟩ := ite_refuse_true h8
  have ⟨hRevs, h10⟩ := ite_refuse_true h9
  have ⟨hLand, h11⟩ := ite_refuse_true h10
  have ⟨hCeil, hBase⟩ := ite_refuse_true h11
  simp only [hHeld, hEmpty, hApp, hCom, hMode, hAppId, hGoal, hSource, hKind, hRevs, hLand, hCeil]
  cases hbd : (decideCommissionCheck inp.base).eligible with
  | false => simp [hbd, refuseMandate] at hBase
  | true =>
      simp only [ite_true]
      simp only [bne_iff_ne, ne_eq, Decidable.not_not, Bool.or_eq_true, not_or] at hAppId hGoal
      refine ⟨hRecId, hRecVer, ?_, hGoal.2⟩
      rw [hAppId, hRecId, hRecVer]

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
  have ⟨hHeld, h1⟩ := ite_refuse_true hElig
  have ⟨_, h2⟩ := ite_refuse_true h1
  have ⟨hApp, h3⟩ := ite_refuse_true h2
  have ⟨hCom, h4⟩ := ite_refuse_true h3
  have ⟨hMode, _⟩ := ite_refuse_true h4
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
  | error _ => simp [hAct, refuseMandate] at hElig
  | ok rec =>
      rw [hAct] at hElig
      have ⟨_, h1⟩ := ite_refuse_true hElig
      have ⟨_, h2⟩ := ite_refuse_true h1
      have ⟨_, h3⟩ := ite_refuse_true h2
      have ⟨_, h4⟩ := ite_refuse_true h3
      have ⟨_, h5⟩ := ite_refuse_true h4
      have ⟨_, h6⟩ := ite_refuse_true h5
      have ⟨_, h7⟩ := ite_refuse_true h6
      have ⟨_, h8⟩ := ite_refuse_true h7
      have ⟨_, h9⟩ := ite_refuse_true h8
      have ⟨_, h10⟩ := ite_refuse_true h9
      have ⟨_, h11⟩ := ite_refuse_true h10
      have ⟨_, h12⟩ := ite_refuse_true h11
      have hBase : (decideCommissionCheck inp.base).eligible = true := by
        cases hbd : (decideCommissionCheck inp.base).eligible with
        | true => rfl
        | false => simp [hbd, refuseMandate] at h12
      unfold decideCommissionCheck at hBase
      have ⟨_, hb1⟩ := ite_base_true hBase
      have ⟨_, hb2⟩ := ite_base_true hb1
      have ⟨hAuAp, hb3⟩ := ite_base_true hb2
      have ⟨hAs, _⟩ := ite_base_true hb3
      simp only [beq_iff_eq, Bool.or_eq_true, not_or] at hAuAp hAs
      exact ⟨hAuAp, hAs.1, hAs.2⟩

/-- Coding anti-downgrade: a `.requiredLandedCode` mandate requires `.landGated`, `.write`,
    exact equality with the approved `landingPolicy`, and `.landedCommit`. -/
theorem mandate_coding_anti_downgrade (inp : MandateCommissionInput) (rec : MandateRecord)
    (hOk : checkMandateActive inp.lookup inp.events inp.mandateId inp.grantVersion inp.base.nowEpochS = .ok rec)
    (hKind : inp.base.deliverableKind = .requiredLandedCode)
    (hElig : (decideMandateCommission inp).eligible = true) :
    inp.base.effectClass = .landGated ∧
    inp.base.repoAccess = .write ∧
    inp.base.landingPolicy = rec.ceiling.landingPolicy ∧
    inp.base.proofRequirement = .landedCommit := by
  unfold decideMandateCommission at hElig
  rw [hOk] at hElig
  have ⟨_, h1⟩ := ite_refuse_true hElig
  have ⟨_, h2⟩ := ite_refuse_true h1
  have ⟨_, h3⟩ := ite_refuse_true h2
  have ⟨_, h4⟩ := ite_refuse_true h3
  have ⟨_, h5⟩ := ite_refuse_true h4
  have ⟨_, h6⟩ := ite_refuse_true h5
  have ⟨_, h7⟩ := ite_refuse_true h6
  have ⟨_, h8⟩ := ite_refuse_true h7
  have ⟨_, h9⟩ := ite_refuse_true h8
  have ⟨_, h10⟩ := ite_refuse_true h9
  have ⟨hLand, h11⟩ := ite_refuse_true h10
  have ⟨_, h12⟩ := ite_refuse_true h11
  simp only [hKind, beq_self_eq_true, Bool.true_and, bne_iff_ne, ne_eq, Decidable.not_not] at hLand
  have hBase : (decideCommissionCheck inp.base).eligible = true := by
    cases hbd : (decideCommissionCheck inp.base).eligible with
    | true => rfl
    | false => simp [hbd, refuseMandate] at h12
  unfold decideCommissionCheck at hBase
  have ⟨_, hb1⟩ := ite_base_true hBase
  have ⟨_, hb2⟩ := ite_base_true hb1
  have ⟨_, hb3⟩ := ite_base_true hb2
  have ⟨_, hb4⟩ := ite_base_true hb3
  have ⟨_, hb5⟩ := ite_base_true hb4
  have ⟨_, hb6⟩ := ite_base_true hb5
  have ⟨_, hb7⟩ := ite_base_true hb6
  have ⟨_, hb8⟩ := ite_base_true hb7
  have ⟨_, hb9⟩ := ite_base_true hb8
  have ⟨_, hb10⟩ := ite_base_true hb9
  have ⟨_, hb11⟩ := ite_base_true hb10
  have ⟨_, hb12⟩ := ite_base_true hb11
  have ⟨_, hb13⟩ := ite_base_true hb12
  have ⟨_, hb14⟩ := ite_base_true hb13
  have ⟨_, hb15⟩ := ite_base_true hb14
  rw [hKind] at hb15
  simp only at hb15
  have ⟨_, hc1⟩ := ite_base_true hb15
  have ⟨hc2, _⟩ := ite_base_true hc1
  simp only [Bool.or_eq_true, bne_iff_ne, ne_eq, not_or, Decidable.not_not] at hc2
  exact ⟨hc2.1.1.1.1.1, hc2.1.1.1.1.2, hLand, hc2.2⟩

/-- Report mandates refuse repository writes and require `.read`, `.none`, and `.turnEvidence`. -/
theorem mandate_report_refuses_write (inp : MandateCommissionInput)
    (hKind : inp.base.deliverableKind = .report)
    (hElig : (decideMandateCommission inp).eligible = true) :
    inp.base.repoAccess = .read ∧
    inp.base.landingPolicy = .none ∧
    inp.base.proofRequirement = .turnEvidence := by
  unfold decideMandateCommission at hElig
  cases hAct : checkMandateActive inp.lookup inp.events inp.mandateId inp.grantVersion inp.base.nowEpochS with
  | error _ => simp [hAct, refuseMandate] at hElig
  | ok rec =>
      rw [hAct] at hElig
      have ⟨_, h1⟩ := ite_refuse_true hElig
      have ⟨_, h2⟩ := ite_refuse_true h1
      have ⟨_, h3⟩ := ite_refuse_true h2
      have ⟨_, h4⟩ := ite_refuse_true h3
      have ⟨_, h5⟩ := ite_refuse_true h4
      have ⟨_, h6⟩ := ite_refuse_true h5
      have ⟨_, h7⟩ := ite_refuse_true h6
      have ⟨_, h8⟩ := ite_refuse_true h7
      have ⟨_, h9⟩ := ite_refuse_true h8
      have ⟨_, h10⟩ := ite_refuse_true h9
      have ⟨_, h11⟩ := ite_refuse_true h10
      have ⟨_, h12⟩ := ite_refuse_true h11
      have hBase : (decideCommissionCheck inp.base).eligible = true := by
        cases hbd : (decideCommissionCheck inp.base).eligible with
        | true => rfl
        | false => simp [hbd, refuseMandate] at h12
      unfold decideCommissionCheck at hBase
      have ⟨_, hb1⟩ := ite_base_true hBase
      have ⟨_, hb2⟩ := ite_base_true hb1
      have ⟨_, hb3⟩ := ite_base_true hb2
      have ⟨_, hb4⟩ := ite_base_true hb3
      have ⟨_, hb5⟩ := ite_base_true hb4
      have ⟨_, hb6⟩ := ite_base_true hb5
      have ⟨_, hb7⟩ := ite_base_true hb6
      have ⟨_, hb8⟩ := ite_base_true hb7
      have ⟨_, hb9⟩ := ite_base_true hb8
      have ⟨_, hb10⟩ := ite_base_true hb9
      have ⟨_, hb11⟩ := ite_base_true hb10
      have ⟨_, hb12⟩ := ite_base_true hb11
      have ⟨_, hb13⟩ := ite_base_true hb12
      have ⟨_, hb14⟩ := ite_base_true hb13
      have ⟨_, hb15⟩ := ite_base_true hb14
      rw [hKind] at hb15
      simp only at hb15
      have ⟨hc, _⟩ := ite_base_true hb15
      simp only [Bool.or_eq_true, bne_iff_ne, ne_eq, not_or, Decidable.not_not] at hc
      exact ⟨hc.1.1.1.1.2, hc.1.1.1.2, hc.2⟩

/-- Rule 7a (Choice A): Absent, withdrawn, expired, or superseded mandates trigger Floor cancel. -/
theorem running_absent_lookup_issues_cancel (events : List MandateEvent) (mid : String) (ver nowEpochS : Nat) :
    decideRunningAction .absent events mid ver nowEpochS =
      { issueCancel := true, allowNewChildren := false, allowLanding := false } := rfl

theorem running_absent_fold_issues_cancel (events : List MandateEvent) (mid : String) (ver nowEpochS : Nat)
    (hA : foldMandate events mid ver = .absent) :
    decideRunningAction .present events mid ver nowEpochS =
      { issueCancel := true, allowNewChildren := false, allowLanding := false } := by
  unfold decideRunningAction; simp [hA]

theorem running_withdrawn_issues_cancel (events : List MandateEvent) (mid : String) (ver nowEpochS : Nat)
    (hW : foldMandate events mid ver = .withdrawn) :
    decideRunningAction .present events mid ver nowEpochS =
      { issueCancel := true, allowNewChildren := false, allowLanding := false } := by
  unfold decideRunningAction; simp [hW]

theorem running_superseded_issues_cancel (events : List MandateEvent) (mid : String) (ver nowEpochS : Nat)
    (hS : foldMandate events mid ver = .superseded) :
    decideRunningAction .present events mid ver nowEpochS =
      { issueCancel := true, allowNewChildren := false, allowLanding := false } := by
  unfold decideRunningAction; simp [hS]

theorem running_expired_issues_cancel (events : List MandateEvent) (mid : String) (ver nowEpochS : Nat)
    (rec : MandateRecord)
    (hAct : foldMandate events mid ver = .active rec)
    (hExp : rec.ceiling.deadlineEpochS <= nowEpochS) :
    decideRunningAction .present events mid ver nowEpochS =
      { issueCancel := true, allowNewChildren := false, allowLanding := false } := by
  unfold decideRunningAction; simp [hAct, hExp]

/-- Rule 7b (Option A): Unreadable approval state blocks new starts and new children without
    issuing a Floor cancel, and honestly allows an already-running job to finish and land. -/
theorem running_unreadable_blocks_without_cancel (events : List MandateEvent) (mid : String) (ver nowEpochS : Nat) :
    decideRunningAction .unreadable events mid ver nowEpochS =
      { issueCancel := false, allowNewChildren := false, allowLanding := true } := rfl

/-! ### Non-Vacuity Witness & Counterexample Tests (Items 1 to 6) -/

private def sampleCeiling : GrantCeiling := {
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

private def sampleRecord (ver : Nat) : MandateRecord := {
  mandateId := "mnd-example-1"
  grantVersion := ver
  principalId := "owner-1"
  tenantId := "tenant-1"
  environment := "staging"
  goalRev := "goal-r1"
  planRev := "plan-r1"
  criteriaRev := "crit-r1"
  deliveryRev := "deliv-r1"
  mandateRepo := "acme-org/project-repo"
  mandateIssue := 42
  sourceBodySha256 := "body-sha-1"
  snapshotSha256 := ""
  deliverableKind := .requiredLandedCode
  grantedApproveActor := "owner-1"
  grantedCommissionActor := "owner-1"
  grantedChooseModeActor := "owner-1"
  ceiling := sampleCeiling
  allowedRepos := ["acme-org/widget-service"]
  allowedSourceRefs := ["refs/heads/main"]
  allowedLandingDestinations := ["refs/heads/main"]
}

private def sampleBase : CommissionCheckInput := {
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
  landingPolicy := .mainGated
  proofRequirement := .landedCommit
  delegationEnabled := false
  delegationSupported := false
  selectedBranch := "feat/example"
  selectedLandingDestination := "refs/heads/main"
}

private def sampleInput : MandateCommissionInput := {
  lookup := .present
  events := [.issued (sampleRecord 1)]
  mandateId := "mnd-example-1"
  grantVersion := 1
  commissionerId := "owner-1"
  modeChooserId := "owner-1"
  actionHeld := false
  requestedGoalRev := "goal-r1"
  requestedSourceRepo := "acme-org/project-repo"
  requestedSourceIssue := 42
  requestedSourceBodySha256 := "body-sha-1"
  requestedSnapshotSha256 := ""
  requestedTenantId := "tenant-1"
  requestedEnvironment := "staging"
  requestedRepo := "acme-org/widget-service"
  requestedSourceRef := "refs/heads/main"
  requestedPreviewAccess := .none
  requestedEgressProfile := .standard
  requestedGithubApiAccess := .none
  requestedDeadlineEpochS := 1900
  requestedTimeoutSeconds := 600
  requestedSeats := 1
  requestedBriefBytes := 512
  requestedDelegDepth := 0
  requestedDelegChildren := 0
  base := sampleBase
}

/-- Non-vacuity witness: direct owner approval is eligible and returns `("mnd-example-1", 1)`. -/
theorem mandate_direct_owner_approval_permitted :
    decideMandateCommission sampleInput =
      { eligible := true, mandateId := "mnd-example-1", grantVersion := 1, errorCode := "" } := rfl

/-- Counterexample 1: Out-of-order `[issued v2, issued v1]` refuses `v1` as `mandate_superseded`. -/
theorem counterexample_1_out_of_order_superseded :
    decideMandateCommission { sampleInput with events := [.issued (sampleRecord 2), .issued (sampleRecord 1)] } =
      refuseMandate "mandate_superseded" := rfl

/-- Counterexample 2: Job deadline exceeding approval expiry (2001 > 2000) is refused. -/
theorem counterexample_2_ceiling_deadline_exceeded :
    decideMandateCommission { sampleInput with requestedDeadlineEpochS := 2001 } =
      refuseMandate "mandate_ceiling_exceeded" := rfl

/-- Counterexample 3: Mismatched `goalRev` is refused. -/
theorem counterexample_3_goal_rev_mismatch :
    decideMandateCommission { sampleInput with requestedGoalRev := "goal-r2" } =
      refuseMandate "goal_revision_mismatch" := rfl

/-- Counterexample 4: `approvalId` not bound to `mandateId:grantVersion` is refused. -/
theorem counterexample_4_approval_id_unbound :
    decideMandateCommission { sampleInput with base := { sampleBase with approvalId := "other-mandate:1" } } =
      refuseMandate "approval_id_mismatch" := rfl

/-- Counterexample 5: Coding landing policy mismatch (`branchGated` vs approved `mainGated`) is refused. -/
theorem counterexample_5_coding_landing_policy_mismatch :
    decideMandateCommission { sampleInput with base := { sampleBase with landingPolicy := .branchGated } } =
      refuseMandate "landing_policy_mismatch" := rfl

/-- Counterexample 6: Empty commissioner is refused even if the mandate record has an empty granted actor. -/
theorem counterexample_6_empty_actor_refused :
    let badRec := { sampleRecord 1 with grantedCommissionActor := "" }
    decideMandateCommission { sampleInput with events := [.issued badRec], commissionerId := "" } =
      refuseMandate "missing_actor_id" := rfl

/-- Counterexample 7a: A staging approval must never start production work. -/
theorem counterexample_7a_staging_approval_refuses_production :
    decideMandateCommission { sampleInput with requestedEnvironment := "production" } =
      refuseMandate "mandate_ceiling_exceeded" := rfl

/-- Counterexample 7b: A wrong tenant is refused. -/
theorem counterexample_7b_wrong_tenant_refused :
    decideMandateCommission { sampleInput with requestedTenantId := "tenant-other" } =
      refuseMandate "mandate_ceiling_exceeded" := rfl

/-- Changing `planRev` (even with matching approved and assessed revisions) cannot
    replace the plan revision in the issued mandate. -/
theorem counterexample_8_plan_rev_change_refused_by_approved_order :
    decideMandateCommission {
      sampleInput with
      base := { sampleBase with requestedPlanRev := "plan-r2", approvedPlanRev := "plan-r2", assessedPlanRev := "plan-r2" }
    } = refuseMandate "mandate_revision_mismatch" := rfl

end MandateGovernance
