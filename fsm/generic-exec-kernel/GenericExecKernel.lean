/-
  GenericExecKernel.lean — Machine-checked Lean 4.37.0 policy kernel for the
  FleetKit generic execution client (`workspec.v1` / `turn_evidence.v1` / `workspec.result.v1`).

  Owns all stateful and security-critical client decisions:
    1. `decideAdmit`: role-agnostic capability admission & total monotonic narrowing
       against authenticated server/parent ceilings, with disjoint direct/delegated
       domain keys and zero branching on `clientLabel`.
    2. `decideAdmissionStep`: separates transport queue receipt from durable admission,
       enforces idempotent replay vs `spec_digest_mismatch`, and keeps lost replies
       `indeterminate` (never auto-replaying; resolving only via authenticated matching lookup).
    3. `decideCompletion`: requires bound task proof (`turn_evidence`, `verify_verdict`,
       `landed_commit`) rather than agent exit code 0, preserves `consumed` across
       `failed_after_consumption`, and rejects `consumed_valid_noop` where output/verdict/landing
       is required.
    4. `decideDeliveryAck`: ensures transport wakes never acknowledge receipts, enforces
       current-generation supervisor fencing (never trusting `receiptSupervisorGen` alone),
       contiguous sequence acks, and idempotent duplicate acks across supervisor replacement.
-/

namespace GenericExecKernel

inductive Origin where
  | direct
  | delegated
  deriving DecidableEq, Repr

inductive EffectClass where
  | readOnly
  | artifactOnly
  | workspaceWrite
  | landGated
  deriving DecidableEq, Repr

def EffectClass.rank : EffectClass -> Nat
  | .readOnly => 0
  | .artifactOnly => 1
  | .workspaceWrite => 2
  | .landGated => 3

inductive RepoAccess where
  | read
  | write
  deriving DecidableEq, Repr

def RepoAccess.rank : RepoAccess -> Nat
  | .read => 0
  | .write => 1

inductive LandingPolicy where
  | none
  | verifyOnly
  | branchGated
  | mainGated
  deriving DecidableEq, Repr

def LandingPolicy.rank : LandingPolicy -> Nat
  | .none => 0
  | .verifyOnly => 1
  | .branchGated => 2
  | .mainGated => 3

inductive PreviewAccess where
  | none
  | read
  deriving DecidableEq, Repr

def PreviewAccess.rank : PreviewAccess -> Nat
  | .none => 0
  | .read => 1

inductive EgressProfile where
  | readOnly
  | standard
  deriving DecidableEq, Repr

def EgressProfile.rank : EgressProfile -> Nat
  | .readOnly => 0
  | .standard => 1

inductive GithubApiAccess where
  | none
  | read
  | write
  deriving DecidableEq, Repr

def GithubApiAccess.rank : GithubApiAccess -> Nat
  | .none => 0
  | .read => 1
  | .write => 2

inductive ProofRequirement where
  | turnEvidence
  | verifyVerdict
  | landedCommit
  deriving DecidableEq, Repr

def ProofRequirement.rank : ProofRequirement -> Nat
  | .turnEvidence => 0
  | .verifyVerdict => 1
  | .landedCommit => 2

inductive ParentState where
  | admitted
  | running
  | cancelling
  | indeterminate
  | done
  | failed
  | cancelled
  deriving DecidableEq, Repr

def ParentState.isActive : ParentState -> Bool
  | .admitted => true
  | .running => true
  | _ => false

def isHexChar (c : Char) : Bool :=
  ('0' <= c && c <= '9') || ('a' <= c && c <= 'f')

def isValidSha256 (s : String) : Bool :=
  s.length == 64 && s.toList.all isHexChar

def lenPrefixed (s : String) : String :=
  s!"{s.length}:{s}"

def domainKey (origin : Origin) (owner : String) (scopeKey : String) (idempotencyKey : String) : String :=
  let pfx := match origin with
    | .direct => "direct"
    | .delegated => "delegated"
  pfx ++ ":" ++ lenPrefixed owner ++ ":" ++ lenPrefixed scopeKey ++ ":" ++ lenPrefixed idempotencyKey

structure ChildCeiling where
  effectClass : EffectClass
  repoAccess : RepoAccess
  landingPolicy : LandingPolicy
  landingDestinations : List String := []
  previewAccess : PreviewAccess
  egressProfile : EgressProfile
  githubApiAccess : GithubApiAccess := .none
  deriving DecidableEq, Repr

def defaultChildCeiling : ChildCeiling := {
  effectClass := .readOnly
  repoAccess := .read
  landingPolicy := .none
  landingDestinations := []
  previewAccess := .none
  egressProfile := .readOnly
  githubApiAccess := .none
}

def allIn (xs : List String) (allowed : List String) : Bool :=
  xs.all (fun x => allowed.contains x)

def childCeilingFits (req : ChildCeiling) (cap : ChildCeiling) : Bool :=
  req.effectClass.rank <= cap.effectClass.rank &&
  req.repoAccess.rank <= cap.repoAccess.rank &&
  req.landingPolicy.rank <= cap.landingPolicy.rank &&
  allIn req.landingDestinations cap.landingDestinations &&
  req.previewAccess.rank <= cap.previewAccess.rank &&
  req.egressProfile.rank <= cap.egressProfile.rank &&
  req.githubApiAccess.rank <= cap.githubApiAccess.rank

def effectiveChildCeiling (hasChildCeiling : Bool) (cc : ChildCeiling) (ownGrant : ChildCeiling) : ChildCeiling :=
  if hasChildCeiling then cc else ownGrant

structure GrantCeiling where
  effectClass : EffectClass
  repoAccess : RepoAccess
  landingPolicy : LandingPolicy
  previewAccess : PreviewAccess
  egressProfile : EgressProfile
  githubApiAccess : GithubApiAccess := .none
  delegationAllowed : Bool
  remainingDepth : Nat
  remainingChildren : Nat
  minProofRequirement : ProofRequirement
  deadlineEpochS : Nat
  remainingTimeoutSeconds : Nat
  remainingSeats : Nat
  maxInflight : Nat
  currentInflight : Nat
  maxBriefBytes : Nat
  deriving DecidableEq, Repr

structure AdmitInput where
  schema : String
  hasUnknownOrOriginField : Bool
  operationId : String
  idempotencyKey : String
  clientLabel : String
  repo : String
  ref : String
  branch : String
  landingDestination : String
  briefSha256 : String
  briefBytes : Nat
  briefDigestMatches : Bool
  effectClass : EffectClass
  repoAccess : RepoAccess
  landingPolicy : LandingPolicy
  previewAccess : PreviewAccess
  egressProfile : EgressProfile
  githubApiAccess : GithubApiAccess := .none
  delegationAllowed : Bool
  delegationMaxDepth : Nat
  delegationMaxChildren : Nat
  hasChildCeiling : Bool := false
  childCeiling : ChildCeiling := defaultChildCeiling
  deadlineEpochS : Nat
  timeoutSeconds : Nat
  maxSeats : Nat
  maxBriefBytes : Nat
  proofRequirement : ProofRequirement
  supervisorHintTarget : String
  -- Authenticated origin (server/parent supplied, never client-asserted)
  origin : Origin
  callerId : String
  owner : String
  parentWorkId : String
  parentState : ParentState
  allowedSupervisors : List String
  allowedRepos : List String
  allowedLandingDestinations : List String
  ceiling : GrantCeiling
  nowEpochS : Nat
  deriving DecidableEq, Repr

inductive AdmitDecision where
  | admit (domainKey : String)
  | reject (errorCode : String)
  deriving DecidableEq, Repr

structure HolderRuntimeGrant where
  effectClass : EffectClass
  repoAccess : RepoAccess
  landingPolicy : LandingPolicy
  landingDestination : String
  previewAccess : PreviewAccess
  egressProfile : EgressProfile
  githubApiAccess : GithubApiAccess
  deriving DecidableEq, Repr

/-- The holder's own runtime authority projection: depends strictly on its own grant, never on `childCeiling`. -/
def holderRuntimeGrant (inp : AdmitInput) : HolderRuntimeGrant := {
  effectClass := inp.effectClass
  repoAccess := inp.repoAccess
  landingPolicy := inp.landingPolicy
  landingDestination := inp.landingDestination
  previewAccess := inp.previewAccess
  egressProfile := inp.egressProfile
  githubApiAccess := inp.githubApiAccess
}

def ceilingAsChildCeiling (inp : AdmitInput) : ChildCeiling := {
  effectClass := inp.ceiling.effectClass
  repoAccess := inp.ceiling.repoAccess
  landingPolicy := inp.ceiling.landingPolicy
  landingDestinations := inp.allowedLandingDestinations
  previewAccess := inp.ceiling.previewAccess
  egressProfile := inp.ceiling.egressProfile
  githubApiAccess := inp.ceiling.githubApiAccess
}

def isGatedLanding (lp : LandingPolicy) : Bool :=
  lp == .branchGated || lp == .mainGated

def isReadLikeEffect (ec : EffectClass) : Bool :=
  ec == .readOnly || ec == .artifactOnly

def decideAdmit (inp : AdmitInput) : AdmitDecision :=
  if inp.schema != "workspec.v1" then
    .reject "invalid_schema_version"
  else if inp.hasUnknownOrOriginField then
    .reject "unknown_field"
  else if inp.operationId.isEmpty || inp.idempotencyKey.isEmpty || inp.repo.isEmpty || inp.ref.isEmpty || inp.owner.isEmpty then
    .reject "missing_required_field"
  else if inp.origin == .direct && inp.callerId.isEmpty then
    .reject "unauthorized_origin"
  else if inp.origin == .delegated && inp.parentWorkId.isEmpty then
    .reject "unauthorized_origin"
  else if !isValidSha256 inp.briefSha256 || !inp.briefDigestMatches then
    .reject "invalid_brief_digest"
  else if inp.origin == .delegated && !inp.parentState.isActive then
    .reject "parent_not_active"
  else if inp.origin == .direct && !inp.supervisorHintTarget.isEmpty && !inp.allowedSupervisors.contains inp.supervisorHintTarget then
    .reject "unauthorized_origin"
  else if !inp.allowedRepos.contains inp.repo then
    .reject "unauthorized_origin"
  else if inp.effectClass.rank > inp.ceiling.effectClass.rank then
    .reject "authority_widening"
  else if inp.repoAccess.rank > inp.ceiling.repoAccess.rank then
    .reject "authority_widening"
  else if isReadLikeEffect inp.effectClass && (inp.repoAccess != .read || !inp.branch.isEmpty || isGatedLanding inp.landingPolicy) then
    .reject "authority_widening"
  else if inp.landingPolicy.rank > inp.ceiling.landingPolicy.rank then
    .reject "authority_widening"
  else if isGatedLanding inp.landingPolicy && (inp.repoAccess != .write || inp.effectClass != .landGated) then
    .reject "landing_gate_bypass_forbidden"
  else if isGatedLanding inp.landingPolicy && (inp.landingDestination.isEmpty || !inp.allowedLandingDestinations.contains inp.landingDestination) then
    .reject "landing_gate_bypass_forbidden"
  else if !isGatedLanding inp.landingPolicy && !inp.landingDestination.isEmpty then
    .reject "landing_gate_bypass_forbidden"
  else if inp.previewAccess.rank > inp.ceiling.previewAccess.rank then
    .reject "authority_widening"
  else if inp.egressProfile.rank > inp.ceiling.egressProfile.rank then
    .reject "authority_widening"
  else if inp.githubApiAccess.rank > inp.ceiling.githubApiAccess.rank then
    .reject "authority_widening"
  else if !inp.delegationAllowed && (inp.delegationMaxDepth != 0 || inp.delegationMaxChildren != 0) then
    .reject "delegation_forbidden"
  else if inp.origin == .delegated && (!inp.ceiling.delegationAllowed || inp.ceiling.remainingDepth == 0) then
    .reject "delegation_forbidden"
  else if inp.origin == .delegated && inp.ceiling.remainingChildren == 0 then
    .reject "quota_exceeded"
  else if inp.delegationAllowed && !inp.ceiling.delegationAllowed then
    .reject "delegation_forbidden"
  else if inp.delegationAllowed && inp.origin == .direct && (inp.delegationMaxDepth > inp.ceiling.remainingDepth || inp.delegationMaxChildren > inp.ceiling.remainingChildren) then
    .reject "delegation_forbidden"
  else if inp.delegationAllowed && inp.origin == .delegated && (inp.delegationMaxDepth >= inp.ceiling.remainingDepth || inp.delegationMaxChildren > inp.ceiling.remainingChildren) then
    .reject "delegation_forbidden"
  else if inp.proofRequirement.rank < inp.ceiling.minProofRequirement.rank then
    .reject "proof_downgrade_forbidden"
  else if inp.landingPolicy == .verifyOnly && inp.proofRequirement.rank < ProofRequirement.verifyVerdict.rank then
    .reject "proof_downgrade_forbidden"
  else if isGatedLanding inp.landingPolicy && inp.proofRequirement != .landedCommit then
    .reject "proof_downgrade_forbidden"
  else if inp.deadlineEpochS <= inp.nowEpochS || inp.deadlineEpochS > inp.ceiling.deadlineEpochS then
    .reject "deadline_widening"
  else if inp.timeoutSeconds == 0 || inp.timeoutSeconds > inp.ceiling.remainingTimeoutSeconds || inp.timeoutSeconds > (inp.deadlineEpochS - inp.nowEpochS) then
    .reject "deadline_widening"
  else if inp.maxSeats == 0 || inp.maxSeats > inp.ceiling.remainingSeats || inp.ceiling.currentInflight + inp.maxSeats > inp.ceiling.maxInflight then
    .reject "quota_exceeded"
  else if inp.maxBriefBytes == 0 || inp.maxBriefBytes > inp.ceiling.maxBriefBytes || inp.briefBytes > inp.maxBriefBytes then
    .reject "quota_exceeded"
  else if inp.hasChildCeiling && !inp.delegationAllowed then
    .reject "delegation_forbidden"
  else if inp.hasChildCeiling && isReadLikeEffect inp.childCeiling.effectClass && (inp.childCeiling.repoAccess != .read || isGatedLanding inp.childCeiling.landingPolicy) then
    .reject "authority_widening"
  else if inp.hasChildCeiling && isGatedLanding inp.childCeiling.landingPolicy && (inp.childCeiling.repoAccess != .write || inp.childCeiling.effectClass != .landGated || inp.childCeiling.landingDestinations.isEmpty) then
    .reject "landing_gate_bypass_forbidden"
  else if inp.hasChildCeiling && !isGatedLanding inp.childCeiling.landingPolicy && !inp.childCeiling.landingDestinations.isEmpty then
    .reject "landing_gate_bypass_forbidden"
  else if inp.hasChildCeiling && !allIn inp.childCeiling.landingDestinations inp.allowedLandingDestinations then
    .reject "landing_gate_bypass_forbidden"
  else if inp.hasChildCeiling && !childCeilingFits inp.childCeiling (ceilingAsChildCeiling inp) then
    .reject "authority_widening"
  else
    let scopeKey := match inp.origin with
      | .direct => inp.callerId
      | .delegated => inp.parentWorkId
    .admit (domainKey inp.origin inp.owner scopeKey inp.idempotencyKey)

-- ---- 2. Admission lifecycle, lost-reply indeterminate & replay/conflict ----

inductive SubmissionState where
  | notSubmitted
  | transportQueued
  | admitted
  | indeterminate
  | rejected
  deriving DecidableEq, Repr

inductive AdmissionEvent where
  | queueEnqueued
  | durableAdmitted (workId : String)
  | durableRejected (errorCode : String)
  | localPreSendRejected (errorCode : String)
  | retryableRejected (errorCode : String)
  | replyLost
  | submitRetry (incomingSpecSha256 : String)
  | lookupConfirmed (workId : String) (foundSpecSha256 : String)
  | lookupAbsentOrUnknown
  | storedObservation (expectedIdempotencyKey : String) (storedErrorCode : String)
      (lookupStatus : String) (lookupIdempotencyKey : String) (workId : String)
      (foundSpecSha256 : String) (lookupErrorCode : String)
  deriving DecidableEq, Repr

structure AdmissionStepInput where
  state : SubmissionState
  storedSpecSha256 : String
  storedWorkId : String
  event : AdmissionEvent
  deriving DecidableEq, Repr

structure AdmissionStepDecision where
  nextState : SubmissionState
  action : String
  errorCode : String
  workId : String
  allowNewExecution : Bool
  deriving DecidableEq, Repr

def decideAdmissionStep (inp : AdmissionStepInput) : AdmissionStepDecision :=
  match inp.event with
  | .queueEnqueued =>
      match inp.state with
      | .notSubmitted =>
          { nextState := .transportQueued, action := "queued_not_admitted", errorCode := "", workId := "", allowNewExecution := false }
      | .transportQueued =>
          { nextState := .transportQueued, action := "queued_not_admitted", errorCode := "", workId := "", allowNewExecution := false }
      | other =>
          { nextState := other, action := "reject", errorCode := "invalid_state_transition", workId := inp.storedWorkId, allowNewExecution := false }
  | .durableAdmitted wid =>
      if wid.isEmpty then
        { nextState := .indeterminate, action := "indeterminate", errorCode := "missing_required_field", workId := "", allowNewExecution := false }
      else
        match inp.state with
        | .notSubmitted | .transportQueued =>
            { nextState := .admitted, action := "admit", errorCode := "", workId := wid, allowNewExecution := true }
        | .admitted =>
            if wid == inp.storedWorkId then
              { nextState := .admitted, action := "idempotent_replay", errorCode := "", workId := wid, allowNewExecution := false }
            else
              { nextState := .admitted, action := "reject", errorCode := "invalid_state_transition", workId := inp.storedWorkId, allowNewExecution := false }
        | other =>
            { nextState := other, action := "reject", errorCode := "invalid_state_transition", workId := inp.storedWorkId, allowNewExecution := false }
  | .durableRejected errCode =>
      let code := if errCode.isEmpty then "unknown_field" else errCode
      match inp.state with
      | .notSubmitted | .transportQueued | .indeterminate =>
          { nextState := .rejected, action := "reject", errorCode := code, workId := "", allowNewExecution := false }
      | other =>
          { nextState := other, action := "reject", errorCode := "invalid_state_transition", workId := inp.storedWorkId, allowNewExecution := false }
  | .localPreSendRejected errCode =>
      let code := if errCode.isEmpty then "commissioning_refused" else errCode
      match inp.state with
      | .notSubmitted =>
          { nextState := .rejected, action := "reject", errorCode := code, workId := "", allowNewExecution := false }
      | other =>
          { nextState := other, action := "reject", errorCode := "invalid_state_transition", workId := inp.storedWorkId, allowNewExecution := false }
  | .retryableRejected errCode =>
      let code := if errCode.isEmpty then "quota_exceeded" else errCode
      match inp.state with
      | .notSubmitted | .transportQueued =>
          { nextState := .notSubmitted, action := "retryable_reject", errorCode := code, workId := "", allowNewExecution := false }
      | other =>
          { nextState := other, action := "reject", errorCode := "invalid_state_transition", workId := inp.storedWorkId, allowNewExecution := false }
  | .replyLost =>
      match inp.state with
      | .notSubmitted | .transportQueued =>
          { nextState := .indeterminate, action := "indeterminate", errorCode := "ambiguous_dispatch_no_replay", workId := "", allowNewExecution := false }
      | other =>
          { nextState := other, action := "unchanged", errorCode := "", workId := inp.storedWorkId, allowNewExecution := false }
  | .submitRetry incomingSha =>
      match inp.state with
      | .notSubmitted =>
          { nextState := .notSubmitted, action := "allow_initial_submit", errorCode := "", workId := "", allowNewExecution := true }
      | .transportQueued =>
          { nextState := .indeterminate, action := "reject", errorCode := "ambiguous_dispatch_no_replay", workId := "", allowNewExecution := false }
      | .indeterminate =>
          { nextState := .indeterminate, action := "reject", errorCode := "ambiguous_dispatch_no_replay", workId := "", allowNewExecution := false }
      | .admitted =>
          if incomingSha == inp.storedSpecSha256 then
            { nextState := .admitted, action := "idempotent_replay", errorCode := "", workId := inp.storedWorkId, allowNewExecution := false }
          else
            { nextState := .admitted, action := "reject", errorCode := "spec_digest_mismatch", workId := inp.storedWorkId, allowNewExecution := false }
      | .rejected =>
          { nextState := .rejected, action := "reject", errorCode := "invalid_state_transition", workId := "", allowNewExecution := false }
  | .lookupConfirmed wid foundSha =>
      match inp.state with
      | .indeterminate | .transportQueued =>
          if !wid.isEmpty && foundSha == inp.storedSpecSha256 then
            { nextState := .admitted, action := "recovered_admitted", errorCode := "", workId := wid, allowNewExecution := false }
          else if !wid.isEmpty && foundSha != inp.storedSpecSha256 then
            { nextState := .indeterminate, action := "reject", errorCode := "spec_digest_mismatch", workId := "", allowNewExecution := false }
          else
            { nextState := .indeterminate, action := "remain_indeterminate", errorCode := "ambiguous_dispatch_no_replay", workId := "", allowNewExecution := false }
      | other =>
          { nextState := other, action := "unchanged", errorCode := "", workId := inp.storedWorkId, allowNewExecution := false }
  | .lookupAbsentOrUnknown =>
      match inp.state with
      | .indeterminate | .transportQueued =>
          { nextState := .indeterminate, action := "remain_indeterminate", errorCode := "ambiguous_dispatch_no_replay", workId := "", allowNewExecution := false }
      | other =>
          { nextState := other, action := "unchanged", errorCode := "", workId := inp.storedWorkId, allowNewExecution := false }
  | .storedObservation expectedIdem storedError lookupStatus lookupIdem wid foundSha lookupError =>
      match inp.state with
      | .rejected =>
          let code := if storedError.isEmpty then "rejected" else storedError
          { nextState := .rejected, action := "stored_rejected", errorCode := code, workId := "", allowNewExecution := false }
      | .admitted =>
          if inp.storedWorkId.isEmpty then
            { nextState := .admitted, action := "reject", errorCode := "missing_work_id", workId := "", allowNewExecution := false }
          else
            { nextState := .admitted, action := "stored_admitted", errorCode := "", workId := inp.storedWorkId, allowNewExecution := false }
      | .notSubmitted =>
          { nextState := .notSubmitted, action := "remain_not_submitted", errorCode := "", workId := "", allowNewExecution := false }
      | .transportQueued | .indeterminate =>
          if lookupStatus == "not_requested" then
            { nextState := inp.state, action := "lookup_required", errorCode := "", workId := "", allowNewExecution := false }
          else if !expectedIdem.isEmpty && lookupIdem != expectedIdem then
            { nextState := .indeterminate, action := "reject", errorCode := "idempotency_key_mismatch", workId := "", allowNewExecution := false }
          else if lookupStatus == "admitted" then
            if wid.isEmpty then
              { nextState := .indeterminate, action := "reject", errorCode := "missing_work_id", workId := "", allowNewExecution := false }
            else if foundSha != inp.storedSpecSha256 then
              { nextState := .indeterminate, action := "reject", errorCode := "spec_digest_mismatch", workId := "", allowNewExecution := false }
            else
              { nextState := .admitted, action := "recovered_admitted", errorCode := "", workId := wid, allowNewExecution := false }
          else if lookupStatus == "rejected" then
            let code := if lookupError.isEmpty then "rejected" else lookupError
            { nextState := .rejected, action := "stored_lookup_rejected", errorCode := code, workId := "", allowNewExecution := false }
          else
            { nextState := .indeterminate, action := "remain_indeterminate", errorCode := "ambiguous_dispatch_no_replay", workId := "", allowNewExecution := false }

-- ---- 3. Completion & task-proof evaluation (never exit-0 alone) ----

inductive TurnClassification where
  | consumedWithOutput
  | consumedValidNoop
  | failedAfterConsumption
  | failedExecution
  | unknownOutcome
  deriving DecidableEq, Repr

structure CompletionInput where
  proofRequirement : ProofRequirement
  requireTaskOutput : Bool
  classification : TurnClassification
  exitCode : Nat
  bindingValid : Bool
  evidenceSha256Valid : Bool
  freshArtifactCount : Nat
  noopReasonNonEmpty : Bool
  verdictVerified : Bool
  landedVerified : Bool
  landingDestExact : Bool
  resolvedRevNonEmpty : Bool
  workCancellingOrCancelled : Bool
  deriving DecidableEq, Repr

structure CompletionDecision where
  terminalState : String
  proofSatisfied : Bool
  consumed : Bool
  publishArtifacts : Bool
  errorCode : String
  deriving DecidableEq, Repr

def decideCompletion (inp : CompletionInput) : CompletionDecision :=
  if !inp.bindingValid || !inp.evidenceSha256Valid then
    { terminalState := "failed", proofSatisfied := false, consumed := false, publishArtifacts := false, errorCode := "proof_missing_or_invalid" }
  else
    match inp.classification with
    | .unknownOutcome =>
        { terminalState := "indeterminate", proofSatisfied := false, consumed := false, publishArtifacts := false, errorCode := "proof_missing_or_invalid" }
    | .failedAfterConsumption =>
        { terminalState := "failed", proofSatisfied := false, consumed := true, publishArtifacts := false, errorCode := "failed_after_consumption" }
    | .failedExecution =>
        { terminalState := "failed", proofSatisfied := false, consumed := false, publishArtifacts := false, errorCode := "failed_execution" }
    | .consumedValidNoop =>
        if !inp.noopReasonNonEmpty then
          { terminalState := "failed", proofSatisfied := false, consumed := true, publishArtifacts := false, errorCode := "proof_missing_or_invalid" }
        else if inp.proofRequirement != .turnEvidence || inp.requireTaskOutput then
          { terminalState := "failed", proofSatisfied := false, consumed := true, publishArtifacts := false, errorCode := "proof_missing_or_invalid" }
        else
          { terminalState := "done", proofSatisfied := true, consumed := true, publishArtifacts := false, errorCode := "" }
    | .consumedWithOutput =>
        if inp.exitCode != 0 || inp.freshArtifactCount == 0 then
          { terminalState := "failed", proofSatisfied := false, consumed := true, publishArtifacts := false, errorCode := "proof_missing_or_invalid" }
        else
          match inp.proofRequirement with
          | .turnEvidence =>
              { terminalState := "done", proofSatisfied := true, consumed := true, publishArtifacts := true, errorCode := "" }
          | .verifyVerdict =>
              if inp.verdictVerified && inp.resolvedRevNonEmpty then
                { terminalState := "done", proofSatisfied := true, consumed := true, publishArtifacts := true, errorCode := "" }
              else
                { terminalState := "failed", proofSatisfied := false, consumed := true, publishArtifacts := false, errorCode := "proof_missing_or_invalid" }
          | .landedCommit =>
              if !inp.workCancellingOrCancelled && inp.landedVerified && inp.landingDestExact && inp.resolvedRevNonEmpty then
                { terminalState := "done", proofSatisfied := true, consumed := true, publishArtifacts := true, errorCode := "" }
              else
                { terminalState := "failed", proofSatisfied := false, consumed := true, publishArtifacts := false, errorCode := "proof_missing_or_invalid" }

-- ---- 4. Durable automatic delivery & generation-fenced contiguous supervisor ack ----

inductive AckEvent where
  | transportWake
  | supervisorAck (ackSupervisor : String) (ackGen : Nat) (ackSeq : Nat) (ackResultId : String) (ackWorkId : String) (disposition : String)
  deriving DecidableEq, Repr

structure DeliveryAckInput where
  receiptSupervisor : String
  receiptSupervisorGen : Nat
  activeSupervisorGen : Nat
  receiptSeq : Nat
  receiptResultId : String
  receiptWorkId : String
  lastAckedSeq : Nat
  committedResultId : String
  committedWorkId : String
  committedDisposition : String
  event : AckEvent
  deriving DecidableEq, Repr

structure DeliveryAckDecision where
  acked : Bool
  idempotent : Bool
  newLastAckedSeq : Nat
  errorCode : String
  deriving DecidableEq, Repr

def isValidDisposition (d : String) : Bool :=
  d == "accepted" || d == "relaunch_requested" || d == "escalated" || d == "retired"

def decideDeliveryAck (inp : DeliveryAckInput) : DeliveryAckDecision :=
  match inp.event with
  | .transportWake =>
      { acked := false, idempotent := false, newLastAckedSeq := inp.lastAckedSeq, errorCode := "" }
  | .supervisorAck ackSup ackGen ackSeq ackRid ackWid disp =>
      if inp.receiptSupervisor.isEmpty || ackSup != inp.receiptSupervisor then
        { acked := false, idempotent := false, newLastAckedSeq := inp.lastAckedSeq, errorCode := "unauthorized_origin" }
      else if !isValidDisposition disp then
        { acked := false, idempotent := false, newLastAckedSeq := inp.lastAckedSeq, errorCode := "invalid_ack_sequence" }
      else if inp.activeSupervisorGen < inp.receiptSupervisorGen || ackGen != inp.activeSupervisorGen then
        { acked := false, idempotent := false, newLastAckedSeq := inp.lastAckedSeq, errorCode := "stale_supervisor_generation" }
      else if ackSeq == 0 || ackSeq > inp.receiptSeq then
        { acked := false, idempotent := false, newLastAckedSeq := inp.lastAckedSeq, errorCode := "invalid_ack_sequence" }
      else if ackSeq <= inp.lastAckedSeq then
        if ackRid == inp.committedResultId && ackWid == inp.committedWorkId && disp == inp.committedDisposition then
          { acked := true, idempotent := true, newLastAckedSeq := inp.lastAckedSeq, errorCode := "" }
        else
          { acked := false, idempotent := false, newLastAckedSeq := inp.lastAckedSeq, errorCode := "ack_conflict" }
      else if ackSeq == inp.lastAckedSeq + 1 then
        if ackRid == inp.receiptResultId && ackWid == inp.receiptWorkId && !ackRid.isEmpty && !ackWid.isEmpty then
          { acked := true, idempotent := false, newLastAckedSeq := ackSeq, errorCode := "" }
        else
          { acked := false, idempotent := false, newLastAckedSeq := inp.lastAckedSeq, errorCode := "ack_conflict" }
      else
        { acked := false, idempotent := false, newLastAckedSeq := inp.lastAckedSeq, errorCode := "invalid_ack_sequence" }

-- ---- 5. Supervisor registration & explicit CAS takeover (Rules 1-6) ----

structure SupervisorRegisterInput where
  requesterAuthorized : Bool
  hasExisting : Bool
  currentGen : Nat
  currentRegistrationId : String
  requestRegistrationId : String
  isReplacedRegistrationId : Bool := false
  takeover : Bool
  hasExpectedGen : Bool
  expectedGen : Nat
  deriving DecidableEq, Repr

structure SupervisorRegisterDecision where
  decision : String
  activeGeneration : Nat
  newRegistrationId : String
  errorCode : String
  takeoverApplied : Bool
  deriving DecidableEq, Repr

def decideSupervisorRegister (inp : SupervisorRegisterInput) : SupervisorRegisterDecision :=
  if !inp.requesterAuthorized then
    { decision := "reject", activeGeneration := inp.currentGen, newRegistrationId := inp.currentRegistrationId, errorCode := "unauthorized_origin", takeoverApplied := false }
  else if inp.requestRegistrationId.isEmpty then
    { decision := "reject", activeGeneration := inp.currentGen, newRegistrationId := inp.currentRegistrationId, errorCode := "missing_required_field", takeoverApplied := false }
  else if inp.isReplacedRegistrationId then
    { decision := "reject", activeGeneration := inp.currentGen, newRegistrationId := inp.currentRegistrationId, errorCode := "stale_supervisor_generation", takeoverApplied := false }
  else if !inp.hasExisting then
    if inp.takeover then
      { decision := "reject", activeGeneration := 0, newRegistrationId := "", errorCode := "stale_supervisor_generation", takeoverApplied := false }
    else
      { decision := "registered", activeGeneration := 1, newRegistrationId := inp.requestRegistrationId, errorCode := "", takeoverApplied := false }
  else if inp.requestRegistrationId == inp.currentRegistrationId then
    { decision := "idempotent_registered", activeGeneration := inp.currentGen, newRegistrationId := inp.currentRegistrationId, errorCode := "", takeoverApplied := false }
  else if !inp.takeover then
    { decision := "reject", activeGeneration := inp.currentGen, newRegistrationId := inp.currentRegistrationId, errorCode := "supervisor_already_registered", takeoverApplied := false }
  else if inp.hasExpectedGen && inp.expectedGen == inp.currentGen then
    { decision := "registered", activeGeneration := inp.currentGen + 1, newRegistrationId := inp.requestRegistrationId, errorCode := "", takeoverApplied := true }
  else
    { decision := "reject", activeGeneration := inp.currentGen, newRegistrationId := inp.currentRegistrationId, errorCode := "stale_supervisor_generation", takeoverApplied := false }

-- ---- 6. Cancel/retire lifecycle (lost reply -> unknown, never assumed cancelled) ----

inductive CancelState where
  | active
  | cancelling
  | cancelUnknown
  | cancelled
  | terminalPreserved
  deriving DecidableEq, Repr

inductive CancelEvent where
  | cancelConfirmed (platformState : String) (terminalPreserved : Bool)
  | cancelReplyLost
  | cancelRejected (errorCode : String)
  | lookupObserved (lookupStatus : String) (platformState : String)
  deriving DecidableEq, Repr

structure CancelStepInput where
  state : CancelState
  event : CancelEvent
  deriving DecidableEq, Repr

structure CancelStepDecision where
  nextState : CancelState
  markRecordCancelled : Bool
  allowRemoveRecord : Bool
  label : String
  errorCode : String
  deriving DecidableEq, Repr

def cancelRank : CancelState -> Nat
  | .active => 0
  | .cancelling => 1
  | .cancelUnknown => 1
  | .cancelled => 2
  | .terminalPreserved => 2

def cancelStateName : CancelState -> String
  | .active => "active"
  | .cancelling => "cancelling"
  | .cancelUnknown => "cancel_unknown"
  | .cancelled => "cancelled"
  | .terminalPreserved => "terminal_preserved"

structure CancelMergeInput where
  current : CancelState
  observed : CancelState
  staleMarker : String
  deriving DecidableEq, Repr

structure CancelMergeDecision where
  nextState : CancelState
  writeState : Bool
  staleMarker : String
  writeStaleMarker : Bool
  terminal : Bool
  deriving DecidableEq, Repr

/-- The single authority for merging an exact observed cancel decision into durable state. -/
def decideCancelMerge (inp : CancelMergeInput) : CancelMergeDecision :=
  if cancelRank inp.current > cancelRank inp.observed then
    { nextState := inp.current, writeState := false, staleMarker := cancelStateName inp.observed,
      writeStaleMarker := inp.staleMarker != cancelStateName inp.observed,
      terminal := cancelRank inp.current == 2 }
  else if cancelRank inp.observed > cancelRank inp.current then
    { nextState := inp.observed, writeState := true, staleMarker := "", writeStaleMarker := !inp.staleMarker.isEmpty,
      terminal := cancelRank inp.observed == 2 }
  else
    { nextState := inp.current, writeState := false, staleMarker := inp.staleMarker, writeStaleMarker := false,
      terminal := cancelRank inp.current == 2 }

def decideCancelStep (inp : CancelStepInput) : CancelStepDecision :=
  match inp.state with
  | .cancelled =>
      { nextState := .cancelled, markRecordCancelled := true, allowRemoveRecord := true, label := "cancelled", errorCode := "" }
  | .terminalPreserved =>
      { nextState := .terminalPreserved, markRecordCancelled := false, allowRemoveRecord := true, label := "finished", errorCode := "" }
  | _ =>
      match inp.event with
      | .cancelReplyLost =>
          { nextState := .cancelUnknown, markRecordCancelled := false, allowRemoveRecord := false, label := "unknown", errorCode := "cancel_outcome_unknown" }
      | .cancelRejected err =>
          let code := if err.isEmpty then "unauthorized_origin" else err
          { nextState := inp.state, markRecordCancelled := false, allowRemoveRecord := false, label := "unknown", errorCode := code }
      | .cancelConfirmed pstate termPres =>
          if pstate == "cancelled" then
            { nextState := .cancelled, markRecordCancelled := true, allowRemoveRecord := true, label := "cancelled", errorCode := "" }
          else if termPres && pstate == "done" then
            { nextState := .terminalPreserved, markRecordCancelled := false, allowRemoveRecord := true, label := "finished", errorCode := "" }
          else if termPres && pstate == "failed" then
            { nextState := .terminalPreserved, markRecordCancelled := false, allowRemoveRecord := true, label := "failed", errorCode := "" }
          else if pstate == "cancelling" then
            { nextState := .cancelling, markRecordCancelled := false, allowRemoveRecord := false, label := "cancelling", errorCode := "" }
          else
            { nextState := .cancelUnknown, markRecordCancelled := false, allowRemoveRecord := false, label := "unknown", errorCode := "invalid_state_transition" }
      | .lookupObserved lstatus pstate =>
          if lstatus != "admitted" then
            { nextState := .cancelUnknown, markRecordCancelled := false, allowRemoveRecord := false, label := "unknown", errorCode := "cancel_outcome_unknown" }
          else if pstate == "cancelled" then
            { nextState := .cancelled, markRecordCancelled := true, allowRemoveRecord := true, label := "cancelled", errorCode := "" }
          else if pstate == "done" then
            { nextState := .terminalPreserved, markRecordCancelled := false, allowRemoveRecord := true, label := "finished", errorCode := "" }
          else if pstate == "failed" then
            { nextState := .terminalPreserved, markRecordCancelled := false, allowRemoveRecord := true, label := "failed", errorCode := "" }
          else if pstate == "cancelling" then
            { nextState := .cancelling, markRecordCancelled := false, allowRemoveRecord := false, label := "cancelling", errorCode := "" }
          else if pstate == "admitted" || pstate == "running" then
            { nextState := .active, markRecordCancelled := false, allowRemoveRecord := false, label := "running", errorCode := "" }
          else
            { nextState := .cancelUnknown, markRecordCancelled := false, allowRemoveRecord := false, label := "unknown", errorCode := "cancel_outcome_unknown" }

-- ---- 7. Observe/read status words (running | finished | failed | cancelled | unknown) ----

structure ObserveInput where
  lookupStatus : String
  platformState : String
  hasReceipt : Bool
  receiptTerminalState : String
  receiptProofSatisfied : Bool
  deriving DecidableEq, Repr

structure ObserveDecision where
  statusWord : String
  isTerminal : Bool
  deriving DecidableEq, Repr

def decideObserveState (inp : ObserveInput) : ObserveDecision :=
  if inp.hasReceipt then
    if inp.receiptTerminalState == "done" then
      if inp.receiptProofSatisfied then
        { statusWord := "finished", isTerminal := true }
      else
        { statusWord := "failed", isTerminal := true }
    else if inp.receiptTerminalState == "failed" then
      { statusWord := "failed", isTerminal := true }
    else if inp.receiptTerminalState == "cancelled" then
      { statusWord := "cancelled", isTerminal := true }
    else
      { statusWord := "unknown", isTerminal := false }
  else if inp.lookupStatus == "rejected" then
    { statusWord := "rejected", isTerminal := true }
  else if inp.lookupStatus != "admitted" then
    { statusWord := "unknown", isTerminal := false }
  else if inp.platformState == "admitted" || inp.platformState == "running" || inp.platformState == "cancelling" then
    { statusWord := "running", isTerminal := false }
  else if inp.platformState == "done" then
    { statusWord := "finished", isTerminal := true }
  else if inp.platformState == "failed" then
    { statusWord := "failed", isTerminal := true }
  else if inp.platformState == "cancelled" then
    { statusWord := "cancelled", isTerminal := true }
  else
    { statusWord := "unknown", isTerminal := false }

/-- A Floor-rejected admission lookup without a receipt is terminal `"rejected"`. -/
theorem observe_rejected_without_receipt_is_terminal (ps rts : String) (rp : Bool) :
    decideObserveState { lookupStatus := "rejected", platformState := ps, hasReceipt := false,
                         receiptTerminalState := rts, receiptProofSatisfied := rp } =
      { statusWord := "rejected", isTerminal := true } := rfl

/-- When a durable receipt exists, the receipt always wins over `lookupStatus = "rejected"`. -/
theorem observe_receipt_wins_over_rejected_lookup (ps : String) :
    decideObserveState { lookupStatus := "rejected", platformState := ps, hasReceipt := true,
                         receiptTerminalState := "done", receiptProofSatisfied := true } =
      { statusWord := "finished", isTerminal := true } := rfl

-- A registered objective remains a durable requester polling obligation until its own linked
-- answer is ACK-confirmed in requester custody.  A coding-receipt ACK alone cannot discharge it.
inductive PollObjectiveOutcome where
  | met
  | missed
  | couldNotRun
  | notNeeded
  | unknown
  deriving DecidableEq, Repr

structure PollObligationInput where
  objectiveRegistered : Bool
  codingResultAcked : Bool
  objectiveResultAcked : Bool
  objectiveResultLinked : Bool
  objectiveOutcome : PollObjectiveOutcome
  expectedLandedSha : String
  observedLandedSha : String
  parentDidNotLand : Bool
  admissionRejected : Bool
  codingCancelled : Bool
  deriving DecidableEq, Repr

structure PollObligationDecision where
  keepPolling : Bool
  disposition : String
  deriving DecidableEq, Repr

def decidePollObligation (inp : PollObligationInput) : PollObligationDecision :=
  if !inp.objectiveRegistered then
    { keepPolling := !inp.codingResultAcked, disposition := "coding" }
  else if inp.admissionRejected then
    { keepPolling := false, disposition := "admission_rejected" }
  else if inp.codingCancelled then
    { keepPolling := false, disposition := "coding_cancelled" }
  else if !(inp.objectiveResultAcked && inp.objectiveResultLinked) then
    { keepPolling := true, disposition := "objective_waiting" }
  else match inp.objectiveOutcome with
  | .met =>
      let exact := inp.expectedLandedSha != "" && inp.observedLandedSha == inp.expectedLandedSha
      { keepPolling := !exact, disposition := if exact then "objective_answer" else "objective_waiting" }
  | .missed | .couldNotRun =>
      -- These typed terminal answers intentionally carry no fabricated revision.
      let terminal := inp.observedLandedSha == ""
      { keepPolling := !terminal, disposition := if terminal then "objective_answer" else "objective_waiting" }
  | .notNeeded =>
      let terminal := inp.expectedLandedSha == "" && inp.parentDidNotLand
      { keepPolling := !terminal, disposition := if terminal then "objective_not_needed" else "objective_waiting" }
  | .unknown =>
      { keepPolling := true, disposition := "objective_waiting" }

theorem registered_objective_survives_coding_ack (linked : Bool) (sha : String) :
    decidePollObligation { objectiveRegistered := true, codingResultAcked := true,
                           objectiveResultAcked := false, objectiveResultLinked := linked,
                           objectiveOutcome := .met, expectedLandedSha := sha,
                           observedLandedSha := sha, parentDidNotLand := false,
                           admissionRejected := false, codingCancelled := false } =
      { keepPolling := true, disposition := "objective_waiting" } := rfl

theorem linked_acked_exact_objective_ends_polling (sha : String) (h : sha ≠ "") :
    decidePollObligation { objectiveRegistered := true, codingResultAcked := true,
                           objectiveResultAcked := true, objectiveResultLinked := true,
                           objectiveOutcome := .met, expectedLandedSha := sha,
                           observedLandedSha := sha, parentDidNotLand := false,
                           admissionRejected := false, codingCancelled := false } =
      { keepPolling := false, disposition := "objective_answer" } := by
  simp [decidePollObligation, h]

theorem linked_negative_without_sha_ends_polling (outcome : PollObjectiveOutcome)
    (h : outcome = .missed ∨ outcome = .couldNotRun) :
    decidePollObligation { objectiveRegistered := true, codingResultAcked := true,
                           objectiveResultAcked := true, objectiveResultLinked := true,
                           objectiveOutcome := outcome, expectedLandedSha := "",
                           observedLandedSha := "", parentDidNotLand := true,
                           admissionRejected := false, codingCancelled := false } =
      { keepPolling := false, disposition := "objective_answer" } := by
  rcases h with rfl | rfl <;> rfl

theorem linked_not_needed_requires_a_nonlanding_parent :
    decidePollObligation { objectiveRegistered := true, codingResultAcked := true,
                           objectiveResultAcked := true, objectiveResultLinked := true,
                           objectiveOutcome := .notNeeded, expectedLandedSha := "",
                           observedLandedSha := "", parentDidNotLand := true,
                           admissionRejected := false, codingCancelled := false } =
      { keepPolling := false, disposition := "objective_not_needed" } := rfl

theorem terminal_parent_rejection_discards_only_objective_wait :
    decidePollObligation { objectiveRegistered := true, codingResultAcked := false,
                           objectiveResultAcked := false, objectiveResultLinked := false,
                           objectiveOutcome := .unknown, expectedLandedSha := "",
                           observedLandedSha := "", parentDidNotLand := false,
                           admissionRejected := true, codingCancelled := false } =
      { keepPolling := false, disposition := "admission_rejected" } := rfl

-- ---- 8. Artifact read permission & summary formatting (fullresult Rules 2, 4, 8) ----

structure ArtifactReadAuthInput where
  workExists : Bool
  artifactListed : Bool
  ownerMatch : Bool
  isSubmitter : Bool
  isAncestorSubmitter : Bool
  isBoundSupervisor : Bool
  deriving DecidableEq, Repr

structure ArtifactReadAuthDecision where
  allowed : Bool
  errorCode : String
  deriving DecidableEq, Repr

def decideArtifactReadAuth (inp : ArtifactReadAuthInput) : ArtifactReadAuthDecision :=
  if inp.workExists && inp.artifactListed && inp.ownerMatch &&
     (inp.isSubmitter || inp.isAncestorSubmitter || inp.isBoundSupervisor) then
    { allowed := true, errorCode := "" }
  else
    { allowed := false, errorCode := "not_found" }

structure SummaryInput where
  hasAnswer : Bool
  verified : Bool
  rawSummary : String
  maxChars : Nat := 1000
  deriving DecidableEq, Repr

structure SummaryDecision where
  summary : String
  truncated : Bool
  deriving DecidableEq, Repr

def decideSummary (inp : SummaryInput) : SummaryDecision :=
  if !inp.verified then
    { summary := "unverified result (no verified answer)", truncated := false }
  else if !inp.hasAnswer || inp.rawSummary.trimAscii.toString.isEmpty then
    { summary := "no answer provided", truncated := false }
  else
    let lim := if inp.maxChars == 0 || inp.maxChars > 1000 then 1000 else inp.maxChars
    if inp.rawSummary.length <= lim then
      { summary := inp.rawSummary, truncated := false }
    else
      { summary := String.ofList (inp.rawSummary.toList.take (lim - 1)) ++ "…", truncated := true }

-- ---- Machine-checked Invariants (zero sorry, zero admit, zero custom axiom) ----

/-- Changing `clientLabel` never alters admission or authority decisions. -/
theorem role_label_irrelevant (inp : AdmitInput) (lbl : String) :
    decideAdmit { inp with clientLabel := lbl } = decideAdmit inp := rfl

private theorem ite_reject_eq_admit {c : Prop} [Decidable c] {e dk : String} {rest : AdmitDecision}
    (h : (if c then AdmitDecision.reject e else rest) = AdmitDecision.admit dk) :
    ¬ c ∧ rest = AdmitDecision.admit dk := by
  by_cases hc : c
  · simp [hc] at h
  · simp [hc] at h; exact ⟨hc, h⟩

/-- Total monotonic narrowing soundness: any admitted request satisfies every authority,
    proof-floor, deadline, timeout, quota, and active-parent invariant against `inp.ceiling`. -/
theorem total_narrowing_sound (inp : AdmitInput) (dk : String)
    (h : decideAdmit inp = .admit dk) :
    inp.schema = "workspec.v1"
    ∧ inp.hasUnknownOrOriginField = false
    ∧ inp.effectClass.rank <= inp.ceiling.effectClass.rank
    ∧ inp.repoAccess.rank <= inp.ceiling.repoAccess.rank
    ∧ inp.landingPolicy.rank <= inp.ceiling.landingPolicy.rank
    ∧ inp.previewAccess.rank <= inp.ceiling.previewAccess.rank
    ∧ inp.egressProfile.rank <= inp.ceiling.egressProfile.rank
    ∧ inp.githubApiAccess.rank <= inp.ceiling.githubApiAccess.rank
    ∧ inp.proofRequirement.rank >= inp.ceiling.minProofRequirement.rank
    ∧ inp.nowEpochS < inp.deadlineEpochS
    ∧ inp.deadlineEpochS <= inp.ceiling.deadlineEpochS
    ∧ 0 < inp.timeoutSeconds
    ∧ inp.timeoutSeconds <= inp.ceiling.remainingTimeoutSeconds
    ∧ 0 < inp.maxSeats
    ∧ inp.maxSeats <= inp.ceiling.remainingSeats
    ∧ inp.ceiling.currentInflight + inp.maxSeats <= inp.ceiling.maxInflight
    ∧ inp.briefBytes <= inp.maxBriefBytes
    ∧ inp.maxBriefBytes <= inp.ceiling.maxBriefBytes
    ∧ (inp.origin = .delegated -> inp.parentState.isActive = true) := by
  unfold decideAdmit at h
  have ⟨h1, h⟩ := ite_reject_eq_admit h
  have ⟨h2, h⟩ := ite_reject_eq_admit h
  have ⟨_, h⟩ := ite_reject_eq_admit h
  have ⟨_, h⟩ := ite_reject_eq_admit h
  have ⟨_, h⟩ := ite_reject_eq_admit h
  have ⟨_, h⟩ := ite_reject_eq_admit h
  have ⟨h7, h⟩ := ite_reject_eq_admit h
  have ⟨_, h⟩ := ite_reject_eq_admit h
  have ⟨_, h⟩ := ite_reject_eq_admit h
  have ⟨h10, h⟩ := ite_reject_eq_admit h
  have ⟨h11, h⟩ := ite_reject_eq_admit h
  have ⟨_, h⟩ := ite_reject_eq_admit h
  have ⟨h13, h⟩ := ite_reject_eq_admit h
  have ⟨_, h⟩ := ite_reject_eq_admit h
  have ⟨_, h⟩ := ite_reject_eq_admit h
  have ⟨_, h⟩ := ite_reject_eq_admit h
  have ⟨h17, h⟩ := ite_reject_eq_admit h
  have ⟨h18, h⟩ := ite_reject_eq_admit h
  have ⟨h19, h⟩ := ite_reject_eq_admit h
  have ⟨_, h⟩ := ite_reject_eq_admit h
  have ⟨_, h⟩ := ite_reject_eq_admit h
  have ⟨_, h⟩ := ite_reject_eq_admit h
  have ⟨_, h⟩ := ite_reject_eq_admit h
  have ⟨_, h⟩ := ite_reject_eq_admit h
  have ⟨_, h⟩ := ite_reject_eq_admit h
  have ⟨h25, h⟩ := ite_reject_eq_admit h
  have ⟨_, h⟩ := ite_reject_eq_admit h
  have ⟨_, h⟩ := ite_reject_eq_admit h
  have ⟨h28, h⟩ := ite_reject_eq_admit h
  have ⟨h29, h⟩ := ite_reject_eq_admit h
  have ⟨h30, h⟩ := ite_reject_eq_admit h
  have ⟨h31, _⟩ := ite_reject_eq_admit h
  simp only [bne_iff_ne, beq_iff_eq, Bool.or_eq_true, Bool.and_eq_true, Bool.not_eq_true',
             decide_eq_true_eq, not_or, Classical.not_not] at h1 h2 h7 h10 h11 h13 h17 h18 h19 h25 h28 h29 h30 h31
  refine ⟨h1, Bool.eq_false_iff.mpr h2, by omega, by omega, by omega, by omega, by omega, by omega, by omega,
          by omega, by omega, by omega, by omega, by omega, by omega, by omega,
          by omega, by omega, ?_⟩
  intro hDel
  cases hps : inp.parentState.isActive with
  | true => rfl
  | false => exact False.elim (h7 ⟨hDel, hps⟩)

/-- Direct and delegated domain keys are always disjoint. -/
theorem direct_and_delegated_domains_disjoint (o1 s1 k1 o2 s2 k2 : String) :
    domainKey .direct o1 s1 k1 ≠ domainKey .delegated o2 s2 k2 := by
  intro h
  have hL : (domainKey .direct o1 s1 k1).toList = (domainKey .delegated o2 s2 k2).toList :=
    congrArg String.toList h
  simp [domainKey] at hL

/-- Transport queue receipt is never durable admission. -/
theorem transport_queued_not_admitted (sha wid : String) :
    (decideAdmissionStep { state := .notSubmitted, storedSpecSha256 := sha, storedWorkId := wid, event := .queueEnqueued }).nextState = .transportQueued
    ∧ (decideAdmissionStep { state := .notSubmitted, storedSpecSha256 := sha, storedWorkId := wid, event := .queueEnqueued }).allowNewExecution = false := by
  simp [decideAdmissionStep]

/-- Indeterminate state ALWAYS refuses blind replay with zero new executions. -/
theorem indeterminate_never_replays (sha wid incoming : String) :
    decideAdmissionStep { state := .indeterminate, storedSpecSha256 := sha, storedWorkId := wid, event := .submitRetry incoming } =
      { nextState := .indeterminate, action := "reject", errorCode := "ambiguous_dispatch_no_replay", workId := "", allowNewExecution := false } := rfl

/-- Reusing an idempotency key with a different spec_sha256 always returns spec_digest_mismatch. -/
theorem digest_conflict_always_refused (sha wid incoming : String) (hDiff : incoming ≠ sha) :
    decideAdmissionStep { state := .admitted, storedSpecSha256 := sha, storedWorkId := wid, event := .submitRetry incoming } =
      { nextState := .admitted, action := "reject", errorCode := "spec_digest_mismatch", workId := wid, allowNewExecution := false } := by
  have hNe : (incoming == sha) = false := beq_false_of_ne hDiff
  simp [decideAdmissionStep, hNe]

/-- Absent/unknown lookup on indeterminate never clears indeterminate or authorizes replay. -/
theorem lookup_absent_keeps_indeterminate (sha wid : String) :
    (decideAdmissionStep { state := .indeterminate, storedSpecSha256 := sha, storedWorkId := wid, event := .lookupAbsentOrUnknown }).nextState = .indeterminate
    ∧ (decideAdmissionStep { state := .indeterminate, storedSpecSha256 := sha, storedWorkId := wid, event := .lookupAbsentOrUnknown }).allowNewExecution = false := by
  simp [decideAdmissionStep]

/-- Definitive server rejection transitions `notSubmitted` to `rejected` with zero new executions. -/
theorem durable_rejected_no_execution (sha wid err : String) :
    (decideAdmissionStep { state := .notSubmitted, storedSpecSha256 := sha, storedWorkId := wid, event := .durableRejected err }).nextState = .rejected
    ∧ (decideAdmissionStep { state := .notSubmitted, storedSpecSha256 := sha, storedWorkId := wid, event := .durableRejected err }).allowNewExecution = false := by
  simp [decideAdmissionStep]

theorem indeterminate_durable_rejected_is_terminal (sha err : String) :
    decideAdmissionStep { state := .indeterminate, storedSpecSha256 := sha, storedWorkId := "", event := .durableRejected err } =
      { nextState := .rejected, action := "reject",
        errorCode := if err.isEmpty then "unknown_field" else err,
        workId := "", allowNewExecution := false } := by
  rfl

/-- Retryable server rejection (e.g. quota_exceeded) returns to `notSubmitted` with zero new executions. -/
theorem retryable_rejected_keeps_not_submitted (sha wid err : String) :
    (decideAdmissionStep { state := .transportQueued, storedSpecSha256 := sha, storedWorkId := wid, event := .retryableRejected err }).nextState = .notSubmitted
    ∧ (decideAdmissionStep { state := .transportQueued, storedSpecSha256 := sha, storedWorkId := wid, event := .retryableRejected err }).allowNewExecution = false := by
  simp [decideAdmissionStep]

/-- In-flight (`transportQueued`) state ALWAYS refuses blind replay with zero new executions. -/
theorem transport_queued_never_blind_replays (sha wid incoming : String) :
    decideAdmissionStep { state := .transportQueued, storedSpecSha256 := sha, storedWorkId := wid, event := .submitRetry incoming } =
      { nextState := .indeterminate, action := "reject", errorCode := "ambiguous_dispatch_no_replay", workId := "", allowNewExecution := false } := rfl

/-- Rule 1 & 6: repeating registration with the same `registration_id` returns the same active generation with no advance. -/
theorem register_same_id_idempotent (gen : Nat) (rid : String) (takeover hasExp : Bool) (expGen : Nat)
    (hNonEmpty : rid.isEmpty = false) :
    decideSupervisorRegister {
      requesterAuthorized := true, hasExisting := true, currentGen := gen,
      currentRegistrationId := rid, requestRegistrationId := rid,
      takeover := takeover, hasExpectedGen := hasExp, expectedGen := expGen
    } = { decision := "idempotent_registered", activeGeneration := gen, newRegistrationId := rid, errorCode := "", takeoverApplied := false } := by
  simp [decideSupervisorRegister, hNonEmpty]

/-- Rule 2: when no registration exists yet and `takeover = false`, initial registration binds generation 1. -/
theorem register_initial_is_gen_one (rid : String) (hasExp : Bool) (expGen : Nat)
    (hNonEmpty : rid.isEmpty = false) :
    decideSupervisorRegister {
      requesterAuthorized := true, hasExisting := false, currentGen := 0,
      currentRegistrationId := "", requestRegistrationId := rid,
      takeover := false, hasExpectedGen := hasExp, expectedGen := expGen
    } = { decision := "registered", activeGeneration := 1, newRegistrationId := rid, errorCode := "", takeoverApplied := false } := by
  simp [decideSupervisorRegister, hNonEmpty]

/-- Rule 3 & 6: a different `registration_id` with `takeover = false` is ALWAYS refused with `supervisor_already_registered`, even if `expectedGen == currentGen`. -/
theorem register_different_id_without_takeover_always_refused (gen expGen : Nat) (curRid reqRid : String) (hasExp : Bool)
    (hNonEmpty : reqRid.isEmpty = false) (hDiff : reqRid ≠ curRid) :
    decideSupervisorRegister {
      requesterAuthorized := true, hasExisting := true, currentGen := gen,
      currentRegistrationId := curRid, requestRegistrationId := reqRid,
      takeover := false, hasExpectedGen := hasExp, expectedGen := expGen
    } = { decision := "reject", activeGeneration := gen, newRegistrationId := curRid, errorCode := "supervisor_already_registered", takeoverApplied := false } := by
  have hNe : (reqRid == curRid) = false := beq_false_of_ne hDiff
  simp [decideSupervisorRegister, hNonEmpty, hNe]

/-- Rule 4 (success): explicit `takeover = true` with matching `expectedGen == currentGen` advances by exactly 1. -/
theorem takeover_matching_expected_gen_advances_by_one (gen : Nat) (curRid reqRid : String)
    (hNonEmpty : reqRid.isEmpty = false) (hDiff : reqRid ≠ curRid) :
    decideSupervisorRegister {
      requesterAuthorized := true, hasExisting := true, currentGen := gen,
      currentRegistrationId := curRid, requestRegistrationId := reqRid,
      takeover := true, hasExpectedGen := true, expectedGen := gen
    } = { decision := "registered", activeGeneration := gen + 1, newRegistrationId := reqRid, errorCode := "", takeoverApplied := true } := by
  have hNe : (reqRid == curRid) = false := beq_false_of_ne hDiff
  simp [decideSupervisorRegister, hNonEmpty, hNe]

/-- Rule 4 (mismatch): explicit `takeover = true` with missing or mismatched `expectedGen` is refused with `stale_supervisor_generation`. -/
theorem takeover_mismatched_expected_gen_refused (gen expGen : Nat) (curRid reqRid : String) (hasExp : Bool)
    (hNonEmpty : reqRid.isEmpty = false) (hDiff : reqRid ≠ curRid)
    (hBad : hasExp = false ∨ expGen ≠ gen) :
    decideSupervisorRegister {
      requesterAuthorized := true, hasExisting := true, currentGen := gen,
      currentRegistrationId := curRid, requestRegistrationId := reqRid,
      takeover := true, hasExpectedGen := hasExp, expectedGen := expGen
    } = { decision := "reject", activeGeneration := gen, newRegistrationId := curRid, errorCode := "stale_supervisor_generation", takeoverApplied := false } := by
  have hNe : (reqRid == curRid) = false := beq_false_of_ne hDiff
  rcases hBad with hf | hne
  · simp [decideSupervisorRegister, hNonEmpty, hNe, hf]
  · have hGenNe : (expGen == gen) = false := beq_false_of_ne hne
    simp [decideSupervisorRegister, hNonEmpty, hNe, hGenNe]

/-- Agent exit code 0 with invalid binding or 0 fresh artifacts never satisfies proof. -/
theorem exit_zero_without_proof_refused (inp : CompletionInput)
    (hZero : inp.exitCode = 0)
    (hBad : inp.bindingValid = false ∨ inp.evidenceSha256Valid = false ∨ (inp.classification = .consumedWithOutput ∧ inp.freshArtifactCount = 0)) :
    (decideCompletion inp).proofSatisfied = false := by
  rcases hBad with hb | he | ⟨hc, hf⟩
  · simp [decideCompletion, hb]
  · simp [decideCompletion, he]
  · by_cases h1 : inp.bindingValid = true
    · by_cases h2 : inp.evidenceSha256Valid = true
      · simp [decideCompletion, h1, h2, hc, hZero, hf]
      · simp [decideCompletion, h2]
    · simp [decideCompletion, h1]

/-- `consumed_valid_noop` never satisfies `verifyVerdict` or `landedCommit`. -/
theorem noop_never_satisfies_verdict_or_landed (inp : CompletionInput)
    (hClass : inp.classification = .consumedValidNoop)
    (hReq : inp.proofRequirement = .verifyVerdict ∨ inp.proofRequirement = .landedCommit) :
    (decideCompletion inp).proofSatisfied = false := by
  by_cases h1 : inp.bindingValid = true
  · by_cases h2 : inp.evidenceSha256Valid = true
    · rcases hReq with hr | hr
      · by_cases hn : inp.noopReasonNonEmpty = true
        · simp [decideCompletion, h1, h2, hClass, hr, hn]
        · simp [decideCompletion, h1, h2, hClass, hn]
      · by_cases hn : inp.noopReasonNonEmpty = true
        · simp [decideCompletion, h1, h2, hClass, hr, hn]
        · simp [decideCompletion, h1, h2, hClass, hn]
    · simp [decideCompletion, h2]
  · simp [decideCompletion, h1]

/-- `failed_after_consumption` fails the work while preserving `consumed = true` and publishing 0 artifacts. -/
theorem failed_after_consumption_preserves_consumed (inp : CompletionInput)
    (hBind : inp.bindingValid = true) (hSha : inp.evidenceSha256Valid = true)
    (hClass : inp.classification = .failedAfterConsumption) :
    decideCompletion inp =
      { terminalState := "failed", proofSatisfied := false, consumed := true, publishArtifacts := false, errorCode := "failed_after_consumption" } := by
  simp [decideCompletion, hBind, hSha, hClass]

/-- Transport wake NEVER acknowledges a receipt. -/
theorem wake_never_acks (sup rid wid crid cwid cdisp : String) (rgen cgen rseq lseq : Nat) :
    (decideDeliveryAck {
      receiptSupervisor := sup, receiptSupervisorGen := rgen, activeSupervisorGen := cgen,
      receiptSeq := rseq, receiptResultId := rid, receiptWorkId := wid,
      lastAckedSeq := lseq, committedResultId := crid, committedWorkId := cwid, committedDisposition := cdisp,
      event := .transportWake
    }).acked = false := rfl

/-- Stale supervisor generation is ALWAYS refused, even when `ackGen == receiptSupervisorGen`. -/
theorem stale_supervisor_generation_refused (sup rid wid crid cwid cdisp disp : String) (rgen cgen rseq lseq aseq : Nat)
    (hStale : rgen < cgen) :
    (decideDeliveryAck {
      receiptSupervisor := sup, receiptSupervisorGen := rgen, activeSupervisorGen := cgen,
      receiptSeq := rseq, receiptResultId := rid, receiptWorkId := wid,
      lastAckedSeq := lseq, committedResultId := crid, committedWorkId := cwid, committedDisposition := cdisp,
      event := .supervisorAck sup rgen aseq rid wid disp
    }).acked = false := by
  have hNe : (rgen != cgen) = true := bne_iff_ne.mpr (Nat.ne_of_lt hStale)
  have hNotLt : !(cgen < rgen) = true := by
    have : ¬ (cgen < rgen) := Nat.not_lt.mpr (Nat.le_of_lt hStale)
    simp [this]
  by_cases hs : sup.isEmpty = true
  · simp [decideDeliveryAck, hs]
  · by_cases hd : isValidDisposition disp = true
    · simp [decideDeliveryAck, hs, hd, hNe]
    · simp [decideDeliveryAck, hs, hd]

/-- Rule 6 (replaced id): a previously replaced `registration_id` is ALWAYS refused with
    `stale_supervisor_generation`, checked before anything else, even with `takeover = true`. -/
theorem replaced_registration_id_always_refused (hasEx takeover hasExp : Bool) (gen expGen : Nat) (curRid reqRid : String)
    (hNonEmpty : reqRid.isEmpty = false) :
    decideSupervisorRegister {
      requesterAuthorized := true, hasExisting := hasEx, currentGen := gen,
      currentRegistrationId := curRid, requestRegistrationId := reqRid,
      isReplacedRegistrationId := true, takeover := takeover, hasExpectedGen := hasExp, expectedGen := expGen
    } = { decision := "reject", activeGeneration := gen, newRegistrationId := curRid, errorCode := "stale_supervisor_generation", takeoverApplied := false } := by
  simp [decideSupervisorRegister, hNonEmpty]

/-- Lost cancel reply on non-terminal state ALWAYS stays unknown and NEVER marks the local record cancelled or removable. -/
theorem cancel_lost_reply_never_marks_cancelled (st : CancelState)
    (hNonTerm : st ≠ .cancelled ∧ st ≠ .terminalPreserved) :
    decideCancelStep { state := st, event := .cancelReplyLost } =
      { nextState := .cancelUnknown, markRecordCancelled := false, allowRemoveRecord := false, label := "unknown", errorCode := "cancel_outcome_unknown" } := by
  cases st with
  | active => rfl
  | cancelling => rfl
  | cancelUnknown => rfl
  | cancelled => exact False.elim (hNonTerm.1 rfl)
  | terminalPreserved => exact False.elim (hNonTerm.2 rfl)

/-- Terminal cancel states (`cancelled` / `terminalPreserved`) are preserved against re-entry. -/
theorem cancel_terminal_preserved_against_reentry (ev : CancelEvent) :
    (decideCancelStep { state := .cancelled, event := ev }).nextState = .cancelled
    ∧ (decideCancelStep { state := .terminalPreserved, event := ev }).nextState = .terminalPreserved := by
  exact ⟨rfl, rfl⟩

/-- Local record is marked cancelled ONLY when already `cancelled` or when the platform explicitly confirmed `"cancelled"`. -/
theorem cancel_only_platform_cancelled_marks_cancelled (inp : CancelStepInput)
    (h : (decideCancelStep inp).markRecordCancelled = true) :
    inp.state = .cancelled ∨ (∃ tp, inp.event = .cancelConfirmed "cancelled" tp) ∨ inp.event = .lookupObserved "admitted" "cancelled" := by
  cases hst : inp.state with
  | cancelled => left; rfl
  | terminalPreserved => simp [decideCancelStep, hst] at h
  | active | cancelling | cancelUnknown =>
      right
      cases he : inp.event with
      | cancelReplyLost => simp [decideCancelStep, hst, he] at h
      | cancelRejected e => simp [decideCancelStep, hst, he] at h
      | cancelConfirmed ps tp =>
          by_cases hps : ps == "cancelled"
          · left; exact ⟨tp, by rw [beq_iff_eq.mp hps]⟩
          · simp [decideCancelStep, hst, he, hps] at h
            split at h
            · simp at h
            · split at h
              · simp at h
              · split at h <;> simp at h
      | lookupObserved ls ps =>
          by_cases hls : ls == "admitted"
          · have hls_eq : ls = "admitted" := beq_iff_eq.mp hls
            by_cases hps : ps == "cancelled"
            · right; rw [hls_eq, beq_iff_eq.mp hps]
            · simp [decideCancelStep, hst, he, hls_eq, hps] at h
              split at h
              · simp at h
              · split at h
                · simp at h
                · split at h
                  · simp at h
                  · split at h <;> simp at h
          · have hne : (ls != "admitted") = true := by simp [bne, hls]
            simp [decideCancelStep, hst, he, hne] at h

/-- Absent/unavailable/unknown lookup (neither `"admitted"` nor `"rejected"`) without a receipt
ALWAYS yields statusWord `"unknown"` and `isTerminal = false`. -/
theorem observe_non_admitted_without_receipt_is_unknown (ls ps rts : String) (rps : Bool)
    (hNe : ls ≠ "admitted") (hNotRej : ls ≠ "rejected") :
    decideObserveState { lookupStatus := ls, platformState := ps, hasReceipt := false, receiptTerminalState := rts, receiptProofSatisfied := rps } =
      { statusWord := "unknown", isTerminal := false } := by
  have hBne : (ls != "admitted") = true := bne_iff_ne.mpr hNe
  simp [decideObserveState, hBne, hNotRej]

/-- A `"done"` receipt with `receiptProofSatisfied = false` NEVER yields `"finished"`. -/
theorem observe_done_without_proof_is_failed (ls ps : String) :
    decideObserveState { lookupStatus := ls, platformState := ps, hasReceipt := true, receiptTerminalState := "done", receiptProofSatisfied := false } =
      { statusWord := "failed", isTerminal := true } := rfl

/-- Helper: subset containment over string lists is transitive. -/
theorem allIn_trans (a b c : List String)
    (hab : allIn a b = true) (hbc : allIn b c = true) :
    allIn a c = true := by
  simp only [allIn, List.all_eq_true] at hab hbc ⊢
  intro x hx
  have hxb : b.contains x = true := hab x hx
  have hxb_mem : x ∈ b := List.contains_iff_mem.mp hxb
  exact hbc x hxb_mem

/-- Monotonicity across any delegation chain: if `a` fits in `b` and `b` fits in `c`, then `a` fits in `c`.
    Therefore a child never exceeds the caller's ceiling at the top through any chain. -/
theorem child_ceiling_fits_trans (a b c : ChildCeiling)
    (hab : childCeilingFits a b = true) (hbc : childCeilingFits b c = true) :
    childCeilingFits a c = true := by
  simp only [childCeilingFits, Bool.and_eq_true, decide_eq_true_eq] at hab hbc ⊢
  obtain ⟨⟨⟨⟨⟨⟨ha1, ha2⟩, ha3⟩, ha4⟩, ha5⟩, ha6⟩, ha7⟩ := hab
  obtain ⟨⟨⟨⟨⟨⟨hb1, hb2⟩, hb3⟩, hb4⟩, hb5⟩, hb6⟩, hb7⟩ := hbc
  exact ⟨⟨⟨⟨⟨⟨Nat.le_trans ha1 hb1, Nat.le_trans ha2 hb2⟩, Nat.le_trans ha3 hb3⟩,
    allIn_trans _ _ _ ha4 hb4⟩, Nat.le_trans ha5 hb5⟩, Nat.le_trans ha6 hb6⟩, Nat.le_trans ha7 hb7⟩

/-- A `childCeiling` NEVER changes the holder's own runtime authority projection. -/
theorem child_ceiling_never_changes_holder_runtime (inp : AdmitInput)
    (h1 h2 : Bool) (c1 c2 : ChildCeiling) :
    holderRuntimeGrant { inp with hasChildCeiling := h1, childCeiling := c1 } =
    holderRuntimeGrant { inp with hasChildCeiling := h2, childCeiling := c2 } := rfl

/-- Missing `childCeiling` (`hasChildCeiling = false`) equals today's rule: children are bounded by the parent's own grant. -/
theorem missing_child_ceiling_equals_legacy (cc own : ChildCeiling) :
    effectiveChildCeiling false cc own = own := rfl

/-- Presenting `childCeiling` when `delegationAllowed = false` is ALWAYS refused. -/
theorem child_ceiling_without_delegation_refused (inp : AdmitInput)
    (hHas : inp.hasChildCeiling = true) (hNoDeleg : inp.delegationAllowed = false) :
    ∀ dk, decideAdmit inp ≠ .admit dk := by
  intro dk h
  unfold decideAdmit at h
  simp only [hHas, hNoDeleg, Bool.not_false, Bool.and_true, ite_true] at h
  repeat (have ⟨_, h⟩ := ite_reject_eq_admit h)
  cases h

/-- Presenting a `childCeiling` that widens the caller/parent ceiling on ANY field is ALWAYS refused. -/
theorem child_ceiling_widening_refused (inp : AdmitInput)
    (hHas : inp.hasChildCeiling = true)
    (hWiden : childCeilingFits inp.childCeiling (ceilingAsChildCeiling inp) = false) :
    ∀ dk, decideAdmit inp ≠ .admit dk := by
  intro dk h
  unfold decideAdmit at h
  simp only [hHas, hWiden, Bool.not_false, Bool.and_true, ite_true] at h
  repeat (have ⟨_, h⟩ := ite_reject_eq_admit h)
  cases h

/-- Artifact read is allowed iff work exists, artifact is listed, owner matches, and caller is submitter/ancestor/bound supervisor. -/
theorem artifact_read_requires_listed_and_authorized (inp : ArtifactReadAuthInput)
    (h : (decideArtifactReadAuth inp).allowed = true) :
    inp.workExists = true ∧ inp.artifactListed = true ∧ inp.ownerMatch = true ∧
    (inp.isSubmitter = true ∨ inp.isAncestorSubmitter = true ∨ inp.isBoundSupervisor = true) := by
  unfold decideArtifactReadAuth at h
  split at h
  · rename_i hc
    simp only [Bool.and_eq_true, Bool.or_eq_true] at hc
    rcases hc with ⟨⟨⟨hw, hl⟩, ho⟩, hrole⟩
    rcases hrole with (hs | ha) | hb
    · exact ⟨hw, hl, ho, Or.inl hs⟩
    · exact ⟨hw, hl, ho, Or.inr (Or.inl ha)⟩
    · exact ⟨hw, hl, ho, Or.inr (Or.inr hb)⟩
  · simp at h

/-- Every denied artifact read returns the exact same opaque `"not_found"` error as unknown work (no existence oracle). -/
theorem artifact_read_denied_same_as_unknown (inp : ArtifactReadAuthInput)
    (h : (decideArtifactReadAuth inp).allowed = false) :
    decideArtifactReadAuth inp = { allowed := false, errorCode := "not_found" } := by
  unfold decideArtifactReadAuth at h ⊢
  split at h
  · simp at h
  · rename_i hc
    simp [hc]

/-- Unverified results never leak raw worker summary text. -/
theorem summary_unverified_never_leaks (hasAns : Bool) (raw : String) (mc : Nat) :
    decideSummary { hasAnswer := hasAns, verified := false, rawSummary := raw, maxChars := mc } =
      { summary := "unverified result (no verified answer)", truncated := false } := rfl

inductive DeliverableKind where
  | report
  | requiredLandedCode
  deriving DecidableEq, Repr

inductive AssessmentVerdict where
  | pass
  | fail
  deriving DecidableEq, Repr

structure CommissionCheckInput where
  authenticatedPrincipalId : String
  approverId : String
  authorId : String
  assessorId : String
  approvalId : String
  assessmentId : String
  approvedAssessmentId : String
  approvalRevoked : Bool
  approvalExpiresEpochS : Nat
  nowEpochS : Nat
  assessmentVerdict : AssessmentVerdict
  requestedDeliverableRev : String
  approvedDeliverableRev : String
  assessedDeliverableRev : String
  requestedPlanRev : String
  approvedPlanRev : String
  assessedPlanRev : String
  requestedCriteriaRev : String
  approvedCriteriaRev : String
  assessedCriteriaRev : String
  deliverableKind : DeliverableKind
  repoLandingAvailable : Bool
  effectClass : EffectClass
  repoAccess : RepoAccess
  landingPolicy : LandingPolicy
  proofRequirement : ProofRequirement
  delegationEnabled : Bool
  delegationSupported : Bool
  selectedBranch : String
  selectedLandingDestination : String
  deriving DecidableEq, Repr

structure CommissionCheckDecision where
  eligible : Bool
  errorCode : String
  deriving DecidableEq, Repr

def commissionIdsNonEmpty (inp : CommissionCheckInput) : Bool :=
  !inp.authenticatedPrincipalId.isEmpty &&
  !inp.approverId.isEmpty &&
  !inp.authorId.isEmpty &&
  !inp.assessorId.isEmpty &&
  !inp.approvalId.isEmpty &&
  !inp.assessmentId.isEmpty &&
  !inp.approvedAssessmentId.isEmpty &&
  !inp.requestedDeliverableRev.isEmpty &&
  !inp.approvedDeliverableRev.isEmpty &&
  !inp.assessedDeliverableRev.isEmpty &&
  !inp.requestedPlanRev.isEmpty &&
  !inp.approvedPlanRev.isEmpty &&
  !inp.assessedPlanRev.isEmpty &&
  !inp.requestedCriteriaRev.isEmpty &&
  !inp.approvedCriteriaRev.isEmpty &&
  !inp.assessedCriteriaRev.isEmpty

def commissionWritesRepo (inp : CommissionCheckInput) : Bool :=
  inp.repoAccess == .write || inp.effectClass == .workspaceWrite || inp.effectClass == .landGated

def commissionGatedLanding (inp : CommissionCheckInput) : Bool :=
  inp.landingPolicy == .mainGated || inp.landingPolicy == .branchGated

def decideCommissionCheck (inp : CommissionCheckInput) : CommissionCheckDecision :=
  let writesRepo := commissionWritesRepo inp
  let gatedLanding := commissionGatedLanding inp
  if !commissionIdsNonEmpty inp then
    { eligible := false, errorCode := "missing_required_field" }
  else if inp.approverId != inp.authenticatedPrincipalId then
    { eligible := false, errorCode := "approver_principal_mismatch" }
  else if inp.authorId == inp.approverId then
    { eligible := false, errorCode := "author_approver_conflict" }
  else if inp.assessorId == inp.authorId || inp.assessorId == inp.approverId then
    { eligible := false, errorCode := "assessor_not_independent" }
  else if inp.approvalRevoked then
    { eligible := false, errorCode := "approval_revoked" }
  else if inp.approvalExpiresEpochS <= inp.nowEpochS then
    { eligible := false, errorCode := "approval_stale" }
  else if inp.assessmentVerdict != .pass then
    { eligible := false, errorCode := "assessment_not_passed" }
  else if inp.approvedAssessmentId != inp.assessmentId then
    { eligible := false, errorCode := "assessment_binding_mismatch" }
  else if inp.requestedDeliverableRev != inp.approvedDeliverableRev ||
          inp.requestedDeliverableRev != inp.assessedDeliverableRev then
    { eligible := false, errorCode := "deliverable_revision_mismatch" }
  else if inp.requestedPlanRev != inp.approvedPlanRev ||
          inp.requestedPlanRev != inp.assessedPlanRev then
    { eligible := false, errorCode := "plan_revision_mismatch" }
  else if inp.requestedCriteriaRev != inp.approvedCriteriaRev ||
          inp.requestedCriteriaRev != inp.assessedCriteriaRev then
    { eligible := false, errorCode := "criteria_revision_mismatch" }
  else if inp.delegationEnabled && !inp.delegationSupported then
    { eligible := false, errorCode := "unsupported_delegation" }
  else if writesRepo && !gatedLanding then
    { eligible := false, errorCode := "workspace_only_coding_refused" }
  else if gatedLanding && inp.selectedLandingDestination.isEmpty then
    { eligible := false, errorCode := "missing_landing_destination" }
  else if writesRepo && inp.selectedBranch.isEmpty then
    { eligible := false, errorCode := "missing_branch" }
  else
    match inp.deliverableKind with
    | .report =>
        let readLike := inp.effectClass == .readOnly || inp.effectClass == .artifactOnly
        if !readLike || inp.repoAccess != .read || inp.landingPolicy != .none ||
           !inp.selectedBranch.isEmpty || !inp.selectedLandingDestination.isEmpty ||
           inp.proofRequirement != .turnEvidence then
          { eligible := false, errorCode := "contradictory_proof" }
        else
          { eligible := true, errorCode := "" }
    | .requiredLandedCode =>
        if !inp.repoLandingAvailable then
          { eligible := false, errorCode := "required_landed_code_unavailable" }
        else if inp.effectClass != .landGated || inp.repoAccess != .write ||
                !gatedLanding || inp.selectedBranch.isEmpty ||
                inp.selectedLandingDestination.isEmpty || inp.proofRequirement != .landedCommit then
          { eligible := false, errorCode := "contradictory_proof" }
        else
          { eligible := true, errorCode := "" }

private theorem ite_commission_refuse {c : Prop} [Decidable c] {e : String} {b : CommissionCheckDecision}
    (h : (if c then { eligible := false, errorCode := e } else b).eligible = true) :
    ¬ c ∧ b.eligible = true := by
  by_cases hc : c
  · simp [hc] at h
  · simp [hc] at h; exact ⟨hc, h⟩

/-- `localPreSendRejected` NEVER overwrites any non-`notSubmitted` state and NEVER allows new execution. -/
theorem local_pre_send_rejected_only_from_not_submitted (inp : AdmissionStepInput) (code : String)
    (hEv : inp.event = .localPreSendRejected code) (hNe : inp.state ≠ .notSubmitted) :
    (decideAdmissionStep inp).nextState = inp.state ∧
    (decideAdmissionStep inp).allowNewExecution = false := by
  cases inp with
  | mk st sha wid ev =>
      simp only at hEv hNe
      subst hEv
      cases st <;> simp [decideAdmissionStep] at hNe ⊢

/-- A revoked principal approval is ALWAYS refused by `decideCommissionCheck`. -/
theorem commission_revoked_always_refused (inp : CommissionCheckInput)
    (hRev : inp.approvalRevoked = true) :
    (decideCommissionCheck inp).eligible = false := by
  cases h : (decideCommissionCheck inp).eligible with
  | false => rfl
  | true =>
      unfold decideCommissionCheck at h
      simp only [hRev, ite_true] at h
      repeat (have ⟨_, h⟩ := ite_commission_refuse h)
      cases h

/-- An expired/stale principal approval is ALWAYS refused by `decideCommissionCheck`. -/
theorem commission_stale_always_refused (inp : CommissionCheckInput)
    (hStale : inp.approvalExpiresEpochS <= inp.nowEpochS) :
    (decideCommissionCheck inp).eligible = false := by
  cases h : (decideCommissionCheck inp).eligible with
  | false => rfl
  | true =>
      unfold decideCommissionCheck at h
      simp only [hStale, ite_true] at h
      repeat (have ⟨_, h⟩ := ite_commission_refuse h)
      cases h

/-- Workspace-only coding (writing repo without gated landing) is ALWAYS refused. -/
theorem commission_workspace_only_coding_refused (inp : CommissionCheckInput)
    (hW : commissionWritesRepo inp = true) (hNoG : commissionGatedLanding inp = false) :
    (decideCommissionCheck inp).eligible = false := by
  cases h : (decideCommissionCheck inp).eligible with
  | false => rfl
  | true =>
      unfold decideCommissionCheck at h
      simp only [hW, hNoG, Bool.not_false, Bool.and_true, ite_true] at h
      repeat (have ⟨_, h⟩ := ite_commission_refuse h)
      cases h

/-- Unsupported delegation is ALWAYS refused. -/
theorem commission_unsupported_delegation_refused (inp : CommissionCheckInput)
    (hEn : inp.delegationEnabled = true) (hUnsup : inp.delegationSupported = false) :
    (decideCommissionCheck inp).eligible = false := by
  cases h : (decideCommissionCheck inp).eligible with
  | false => rfl
  | true =>
      unfold decideCommissionCheck at h
      simp only [hEn, hUnsup, Bool.not_false, Bool.and_true, ite_true] at h
      repeat (have ⟨_, h⟩ := ite_commission_refuse h)
      cases h

/-- Required landed code on a repository without landing is ALWAYS refused. -/
theorem commission_required_landed_code_unavailable_refused (inp : CommissionCheckInput)
    (hKind : inp.deliverableKind = .requiredLandedCode) (hNoLand : inp.repoLandingAvailable = false) :
    (decideCommissionCheck inp).eligible = false := by
  cases h : (decideCommissionCheck inp).eligible with
  | false => rfl
  | true =>
      unfold decideCommissionCheck at h
      simp only [hKind, hNoLand, Bool.not_false, ite_true] at h
      repeat (have ⟨_, h⟩ := ite_commission_refuse h)
      cases h

/-- Any eligible `.report` deliverable MUST satisfy exact read-like, read-only, landing=none, empty branch/dest, and turnEvidence proof. -/
theorem commission_report_requires_exact_contract (inp : CommissionCheckInput)
    (hKind : inp.deliverableKind = .report)
    (hElig : (decideCommissionCheck inp).eligible = true) :
    (inp.effectClass = .readOnly ∨ inp.effectClass = .artifactOnly) ∧
    inp.repoAccess = .read ∧
    inp.landingPolicy = .none ∧
    inp.selectedBranch.isEmpty = true ∧
    inp.selectedLandingDestination.isEmpty = true ∧
    inp.proofRequirement = .turnEvidence := by
  unfold decideCommissionCheck at hElig
  repeat (have ⟨_, hElig⟩ := ite_commission_refuse hElig)
  simp only [hKind] at hElig
  have ⟨hNotBad, _⟩ := ite_commission_refuse hElig
  by_cases h1 : (inp.effectClass == .readOnly || inp.effectClass == .artifactOnly) = true
  · by_cases h2 : inp.repoAccess = .read
    · by_cases h3 : inp.landingPolicy = .none
      · by_cases h4 : inp.selectedBranch.isEmpty = true
        · by_cases h5 : inp.selectedLandingDestination.isEmpty = true
          · by_cases h6 : inp.proofRequirement = .turnEvidence
            · simp only [Bool.or_eq_true, beq_iff_eq] at h1
              exact ⟨h1, h2, h3, h4, h5, h6⟩
            · exfalso; apply hNotBad; simp [h1, h2, h3, h4, h5, h6]
          · exfalso; apply hNotBad; simp [h1, h2, h3, h4, h5]
        · exfalso; apply hNotBad; simp [h1, h2, h3, h4]
      · exfalso; apply hNotBad; simp [h1, h2, h3]
    · exfalso; apply hNotBad; simp [h1, h2]
  · exfalso; apply hNotBad; simp [h1]

/-- Any eligible `.requiredLandedCode` deliverable MUST satisfy repoLandingAvailable, landGated, write, gatedLanding, non-empty branch/dest, and landedCommit proof. -/
theorem commission_landed_code_requires_exact_contract (inp : CommissionCheckInput)
    (hKind : inp.deliverableKind = .requiredLandedCode)
    (hElig : (decideCommissionCheck inp).eligible = true) :
    inp.repoLandingAvailable = true ∧
    inp.effectClass = .landGated ∧
    inp.repoAccess = .write ∧
    (inp.landingPolicy = .mainGated ∨ inp.landingPolicy = .branchGated) ∧
    inp.selectedBranch.isEmpty = false ∧
    inp.selectedLandingDestination.isEmpty = false ∧
    inp.proofRequirement = .landedCommit := by
  unfold decideCommissionCheck at hElig
  repeat (have ⟨_, hElig⟩ := ite_commission_refuse hElig)
  simp only [hKind] at hElig
  have ⟨hLandAvail, hElig⟩ := ite_commission_refuse hElig
  have ⟨hNotBad, _⟩ := ite_commission_refuse hElig
  have hAvail : inp.repoLandingAvailable = true := by
    cases h : inp.repoLandingAvailable with
    | true => rfl
    | false => exfalso; apply hLandAvail; simp [h]
  by_cases h1 : inp.effectClass = .landGated
  · by_cases h2 : inp.repoAccess = .write
    · by_cases h3 : commissionGatedLanding inp = true
      · by_cases h4 : inp.selectedBranch.isEmpty = false
        · by_cases h5 : inp.selectedLandingDestination.isEmpty = false
          · by_cases h6 : inp.proofRequirement = .landedCommit
            · unfold commissionGatedLanding at h3
              simp only [Bool.or_eq_true, beq_iff_eq] at h3
              exact ⟨hAvail, h1, h2, h3, h4, h5, h6⟩
            · exfalso; apply hNotBad; simp [h1, h2, h3, h4, h5, h6]
          · exfalso; apply hNotBad; simp [h1, h2, h3, h4, h5]
        · exfalso; apply hNotBad; simp [h1, h2, h3, h4]
      · exfalso; apply hNotBad; simp [h1, h2, h3]
    · exfalso; apply hNotBad; simp [h1, h2]
  · exfalso; apply hNotBad; simp [h1]

/-! ## Owed-item duty surfacing (Action A + #2648 waiter-missing rule) & Bounded Wait (02 Law 2a) -/

inductive OwedDutyAction where
  | none
  | wait
  | surfaceHuman
  deriving DecidableEq, Repr

structure OwedDutyInput where
  registered : Bool
  retired : Bool
  hasOwedItem : Bool
  issueClosed : Bool
  firstFailedAt : Nat
  now : Nat
  graceSeconds : Nat
  deriving DecidableEq, Repr

structure OwedDutyDecision where
  action : OwedDutyAction
  reason : String
  since : Nat
  deriving DecidableEq, Repr

def decideOwedDuty (inp : OwedDutyInput) : OwedDutyDecision :=
  if inp.hasOwedItem || inp.issueClosed then
    if inp.now >= inp.firstFailedAt + inp.graceSeconds then
      { action := .surfaceHuman, reason := "owed_item_undeliverable", since := inp.firstFailedAt }
    else
      { action := .wait, reason := "grace_period", since := inp.firstFailedAt }
  else if inp.registered && !inp.retired then
    { action := .none, reason := "quiet_post_open_wait", since := 0 }
  else if inp.now >= inp.firstFailedAt + inp.graceSeconds then
    { action := .surfaceHuman, reason := "retired_or_unregistered_waiter", since := inp.firstFailedAt }
  else
    { action := .wait, reason := "grace_period", since := inp.firstFailedAt }

/-- Witness: any owed item (even for a retired or unregistered post) surfaces to the person once graceSeconds elapses, keeping stable `since`. -/
theorem owed_item_surfaces_after_grace (inp : OwedDutyInput)
    (hOwed : inp.hasOwedItem = true)
    (hElapsed : inp.now >= inp.firstFailedAt + inp.graceSeconds) :
    decideOwedDuty inp = { action := .surfaceHuman, reason := "owed_item_undeliverable", since := inp.firstFailedAt } := by
  unfold decideOwedDuty
  simp [hOwed, hElapsed]

/-- Counterexample / safety: before graceSeconds elapses (e.g. successor starts at minute 20), an owed item waits and does NOT alarm prematurely. -/
theorem owed_item_waits_before_grace (inp : OwedDutyInput)
    (hOwed : inp.hasOwedItem = true)
    (hEarly : inp.now < inp.firstFailedAt + inp.graceSeconds) :
    (decideOwedDuty inp).action = .wait := by
  unfold decideOwedDuty
  have hNot : ¬ (inp.now >= inp.firstFailedAt + inp.graceSeconds) := by omega
  simp [hOwed, hNot]

/-- Witness: a registered, non-retired quiet post waiting on an open issue with no owed item never alarms (even after 24h+). -/
theorem quiet_registered_post_open_wait_never_surfaces (inp : OwedDutyInput)
    (hReg : inp.registered = true)
    (hNotRet : inp.retired = false)
    (hNoOwed : inp.hasOwedItem = false)
    (hOpen : inp.issueClosed = false) :
    (decideOwedDuty inp).action = .none := by
  unfold decideOwedDuty
  simp [hReg, hNotRet, hNoOwed, hOpen]

inductive BoundedWaitAction where
  | silent
  | emitPeriodicCheck
  deriving DecidableEq, Repr

structure BoundedWaitInput where
  subscribedAt : Nat
  lastCheckWakeAt : Nat
  periodSeconds : Nat
  now : Nat
  deriving DecidableEq, Repr

structure BoundedWaitDecision where
  action : BoundedWaitAction
  nextCheckAt : Nat
  deriving DecidableEq, Repr

def decideBoundedWait (inp : BoundedWaitInput) : BoundedWaitDecision :=
  let anchor := if inp.lastCheckWakeAt > 0 then inp.lastCheckWakeAt else inp.subscribedAt
  if inp.periodSeconds > 0 && inp.now >= anchor + inp.periodSeconds then
    { action := .emitPeriodicCheck, nextCheckAt := inp.now + inp.periodSeconds }
  else
    { action := .silent, nextCheckAt := anchor + inp.periodSeconds }

/-- Witness (02 Law 2a): once `periodSeconds > 0` elapses since subscription/last wake, emit one periodic check wake. -/
theorem bounded_wait_emits_after_period (inp : BoundedWaitInput)
    (hPos : inp.periodSeconds > 0)
    (hElapsed : inp.now >= (if inp.lastCheckWakeAt > 0 then inp.lastCheckWakeAt else inp.subscribedAt) + inp.periodSeconds) :
    (decideBoundedWait inp).action = .emitPeriodicCheck := by
  unfold decideBoundedWait
  simp [hPos, hElapsed]

/-- Counterexample / anti-spam: before a full period elapses after a wake, `decideBoundedWait` stays silent (at most once per period). -/
theorem bounded_wait_at_most_once_per_period (inp : BoundedWaitInput)
    (hWoken : inp.lastCheckWakeAt > 0)
    (hEarly : inp.now < inp.lastCheckWakeAt + inp.periodSeconds) :
    (decideBoundedWait inp).action = .silent := by
  unfold decideBoundedWait
  have hNot : ¬ (inp.now >= inp.lastCheckWakeAt + inp.periodSeconds) := by omega
  simp [hWoken, hNot]

/-- Owner-facing decision for a cloud Caretaker's health (decided directly from raw Floor values). -/
inductive CaretakerHealthAction where
  | none              -- healthy, done, retired on order, or within read/backoff grace: no alarm
  | surfaceDead       -- failed (non-limit) or cancelled/stopped/lost without order: "Caretaker is dead"
  | surfaceTimeOver   -- deadline_exceeded, limit used up, expired, or grant deadline passed: "its time is over, renew?"
  | surfaceBackoff    -- backoff lasting longer than backoffGraceSeconds (30m): "Caretaker in backoff >30m"
  | surfaceUnknown    -- unknown state word, or failed read past readGraceSeconds (10m): "cannot tell" (never "dead", never healthy)
  deriving DecidableEq, Repr

structure CaretakerHealthInput where
  retiredOnOrder      : Bool
  readOk              : Bool
  readFailedSince     : Nat     -- epoch s when consecutive read failures started (0 if readOk)
  state               : String  -- raw state string as Floor reports it
  errorCode           : String  -- raw error_code as Floor reports it
  now                 : Nat     -- current epoch s
  grantDeadline       : Nat     -- grant deadline epoch s (0 if unset)
  backoffSince        : Nat     -- epoch s when backoff started (0 if not in backoff)
  readGraceSeconds    : Nat     -- grace window for failed reads (default 600 = 10m)
  backoffGraceSeconds : Nat     -- grace window for backoff (default 1800 = 30m)
  deriving DecidableEq, Repr

structure CaretakerHealthDecision where
  action : CaretakerHealthAction
  reason : String
  deriving DecidableEq, Repr

def isCaretakerTimeOrLimitCode (code : String) : Bool :=
  code == "deadline_exceeded" ||
  code == "work_deadline_exceeded" ||
  code == "grant_expired" ||
  code == "grant_exhausted" ||
  code == "budget_exhausted" ||
  code == "max_children_exceeded" ||
  code == "max_children" ||
  code == "time_over"

def isCaretakerActiveState (st : String) : Bool :=
  st == "running" || st == "sleeping" || st == "queued" ||
  st == "starting" || st == "waiting" || st == "active" ||
  st == "idle" || st == "blocked"

def decideCaretakerHealth (inp : CaretakerHealthInput) : CaretakerHealthDecision :=
  if inp.retiredOnOrder then
    { action := .none, reason := "retired_on_order" }
  else if !inp.readOk then
    if inp.readFailedSince > 0 && inp.now >= inp.readFailedSince + inp.readGraceSeconds then
      { action := .surfaceUnknown, reason := "read_failed_past_grace" }
    else
      { action := .none, reason := "read_failed_within_grace" }
  else
    let deadlinePassed := inp.grantDeadline > 0 && inp.now >= inp.grantDeadline
    let timeOrLimit := isCaretakerTimeOrLimitCode inp.errorCode || deadlinePassed
    if inp.state == "done" then
      { action := .none, reason := "caretaker_done" }
    else if inp.state == "retired" then
      { action := .none, reason := "retired_on_order" }
    else if inp.state == "expired" then
      { action := .surfaceTimeOver, reason := "caretaker_expired" }
    else if inp.state == "failed" then
      if timeOrLimit then
        { action := .surfaceTimeOver, reason := "caretaker_time_or_limit_over" }
      else
        { action := .surfaceDead, reason := "caretaker_dead" }
    else if inp.state == "cancelled" || inp.state == "stopped" || inp.state == "lost" then
      if timeOrLimit then
        { action := .surfaceTimeOver, reason := "caretaker_time_or_limit_over" }
      else
        { action := .surfaceDead, reason := "caretaker_dead" }
    else if inp.state == "backoff" then
      if deadlinePassed then
        { action := .surfaceTimeOver, reason := "caretaker_deadline_passed" }
      else if inp.backoffSince > 0 && inp.now >= inp.backoffSince + inp.backoffGraceSeconds then
        { action := .surfaceBackoff, reason := "caretaker_backoff_past_grace" }
      else
        { action := .none, reason := "caretaker_backoff_within_grace" }
    else if isCaretakerActiveState inp.state then
      if deadlinePassed then
        { action := .surfaceTimeOver, reason := "caretaker_deadline_passed" }
      else
        { action := .none, reason := "caretaker_active" }
    else
      { action := .surfaceUnknown, reason := "caretaker_unknown_state" }

theorem caretaker_retired_never_alarms (inp : CaretakerHealthInput)
    (hRet : inp.retiredOnOrder = true) :
    (decideCaretakerHealth inp).action = .none := by
  unfold decideCaretakerHealth
  simp [hRet]

theorem caretaker_failed_read_silent_within_grace (inp : CaretakerHealthInput)
    (hNotRet : inp.retiredOnOrder = false)
    (hReadFail : inp.readOk = false)
    (hEarly : inp.now < inp.readFailedSince + inp.readGraceSeconds) :
    (decideCaretakerHealth inp).action = .none := by
  unfold decideCaretakerHealth
  have hNot : ¬ (inp.now >= inp.readFailedSince + inp.readGraceSeconds) := by omega
  simp [hNotRet, hReadFail, hNot]

theorem caretaker_failed_read_surfaces_unknown_after_grace (inp : CaretakerHealthInput)
    (hNotRet : inp.retiredOnOrder = false)
    (hReadFail : inp.readOk = false)
    (hSince : inp.readFailedSince > 0)
    (hElapsed : inp.now >= inp.readFailedSince + inp.readGraceSeconds) :
    (decideCaretakerHealth inp).action = .surfaceUnknown ∧
    (decideCaretakerHealth inp).action ≠ .surfaceDead := by
  unfold decideCaretakerHealth
  simp [hNotRet, hReadFail, hSince, hElapsed]

theorem caretaker_failed_deadline_exceeded_surfaces_time_over_never_dead (inp : CaretakerHealthInput)
    (hNotRet : inp.retiredOnOrder = false)
    (hReadOk : inp.readOk = true)
    (hState : inp.state = "failed")
    (hErr : inp.errorCode = "deadline_exceeded") :
    (decideCaretakerHealth inp).action = .surfaceTimeOver ∧
    (decideCaretakerHealth inp).action ≠ .surfaceDead := by
  unfold decideCaretakerHealth isCaretakerTimeOrLimitCode
  simp [hNotRet, hReadOk, hState, hErr]

theorem caretaker_failed_other_reason_surfaces_dead (inp : CaretakerHealthInput)
    (hNotRet : inp.retiredOnOrder = false)
    (hReadOk : inp.readOk = true)
    (hState : inp.state = "failed")
    (hErr : inp.errorCode = "oom_killed")
    (hNoDl : inp.grantDeadline = 0) :
    (decideCaretakerHealth inp).action = .surfaceDead := by
  unfold decideCaretakerHealth isCaretakerTimeOrLimitCode
  simp [hNotRet, hReadOk, hState, hErr, hNoDl]

theorem caretaker_done_never_alarms (inp : CaretakerHealthInput)
    (hNotRet : inp.retiredOnOrder = false)
    (hReadOk : inp.readOk = true)
    (hState : inp.state = "done") :
    (decideCaretakerHealth inp).action = .none := by
  unfold decideCaretakerHealth
  simp [hNotRet, hReadOk, hState]

theorem caretaker_backoff_surfaces_after_grace_never_dead (inp : CaretakerHealthInput)
    (hNotRet : inp.retiredOnOrder = false)
    (hReadOk : inp.readOk = true)
    (hState : inp.state = "backoff")
    (hNoDl : inp.grantDeadline = 0)
    (hSince : inp.backoffSince > 0)
    (hElapsed : inp.now >= inp.backoffSince + inp.backoffGraceSeconds) :
    (decideCaretakerHealth inp).action = .surfaceBackoff ∧
    (decideCaretakerHealth inp).action ≠ .surfaceDead := by
  unfold decideCaretakerHealth
  simp [hNotRet, hReadOk, hState, hNoDl, hSince, hElapsed]

theorem caretaker_unknown_state_word_never_healthy_and_never_dead (inp : CaretakerHealthInput)
    (hNotRet : inp.retiredOnOrder = false)
    (hReadOk : inp.readOk = true)
    (hState : inp.state = "mystery_state") :
    (decideCaretakerHealth inp).action = .surfaceUnknown ∧
    (decideCaretakerHealth inp).action ≠ .surfaceDead ∧
    (decideCaretakerHealth inp).action ≠ .none := by
  unfold decideCaretakerHealth isCaretakerActiveState
  simp [hNotRet, hReadOk, hState]

end GenericExecKernel
