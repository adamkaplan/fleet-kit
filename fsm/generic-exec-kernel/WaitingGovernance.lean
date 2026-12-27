namespace WaitingGovernance

/-!
Shared waiting state — Governance side (FleetKit).
Decides ONLY governance questions (split per CoS 14:35Z + 14:44Z):
  1. Recipient routing (`owner` for `hold` or exhausted resumptions; `requester` -> `successor` ->
     `principal_inbox` for operational causes — never `cos` fallback unless a mandate names it).
  2. Promotion packet completeness (`question`, `options`, `evidence`, `recommendation`).
  3. Answer authorization (`person` for `hold`/owner/principal_inbox; `person`/`requester` for operational).
  4. Non-settling (`clarify`, `dated_not_now`) vs. first-settling-wins (`retry`, `cancel`, `accept`, `edit`, `reject`).
  5. Only Floor raises `epoch` (when applying `dated_not_now` and emitting a new `workspec.wait.v1`);
     `clarify` leaves `epoch` unchanged so epochs never drift apart.
  6. `cancel` never fails because of an outdated candidate; `simulated=true` is refused outside staging.
-/

inductive WaitCause where
  | hold
  | trunkContention
  | reviewerUnavailable
  | undecidedGroup
  | repeatedNoopRepair
  | checkpoint
  | limitReached
  | unknownFailure
  deriving Repr, DecidableEq

inductive WaitStatus where
  | openAuto
  | openPromoted
  | settled
  | cancelled
  deriving Repr, DecidableEq

inductive WaitEventKind where
  | openWait
  | submitAnswer
  | exhausted
  deriving Repr, DecidableEq

inductive WaitDisposition where
  | none
  | retry
  | cancel
  | accept
  | edit
  | reject
  | clarify
  | datedNotNow
  deriving Repr, DecidableEq

inductive WaitCarrier where
  | none
  | person
  | requester
  | other
  deriving Repr, DecidableEq

structure WaitGovernanceInput where
  event                : WaitEventKind
  cause                : WaitCause
  status               : WaitStatus
  epoch                : Nat
  answerEpoch          : Nat
  wakeAt               : Nat
  newWakeAt            : Nat
  candidateExpiresAt   : Nat
  resumptionsUsed      : Nat
  maxResumptions       : Nat
  requesterAlive       : Bool
  hasSuccessor         : Bool
  hasQuestion          : Bool
  hasOptions           : Bool
  hasEvidence          : Bool
  hasRecommendation    : Bool
  disposition          : WaitDisposition
  carrier              : WaitCarrier
  optionInAllowed      : Bool
  withinMandate        : Bool
  candidateMatches     : Bool
  targetBranchMatches  : Bool
  isProduction         : Bool
  realPersonApproval   : Bool
  simulated            : Bool
  deriving Repr, DecidableEq

structure WaitGovernanceDecision where
  accepted       : Bool
  settled        : Bool
  nextStatus     : String
  nextEpoch      : Nat
  recipient      : String
  emitNotice     : Bool
  forwardToFloor : Bool
  errorCode      : String
  deriving Repr, DecidableEq

def statusStr : WaitStatus -> String
  | .openAuto     => "open_auto"
  | .openPromoted => "open_promoted"
  | .settled      => "settled"
  | .cancelled    => "cancelled"

def resolveRecipient (cause : WaitCause) (requesterAlive hasSuccessor : Bool) (exhausted : Bool := false) : String :=
  if exhausted then
    "owner"
  else
    match cause with
    | .hold | .limitReached | .unknownFailure => "owner"
    | _ =>
        if requesterAlive then "requester"
        else if hasSuccessor then "successor"
        else "principal_inbox"

def rejectDec (inp : WaitGovernanceInput) (rcpt code : String) : WaitGovernanceDecision :=
  { accepted := false
  , settled := (inp.status == .settled || inp.status == .cancelled)
  , nextStatus := statusStr inp.status
  , nextEpoch := inp.epoch
  , recipient := rcpt
  , emitNotice := false
  , forwardToFloor := false
  , errorCode := code
  }

def decideWaitGovernance (inp : WaitGovernanceInput) : WaitGovernanceDecision :=
  let isExhausted := inp.resumptionsUsed >= inp.maxResumptions
  let rcpt := resolveRecipient inp.cause inp.requesterAlive inp.hasSuccessor isExhausted
  match inp.event with
  | .openWait =>
      if inp.epoch == 0 then
        rejectDec inp rcpt "invalid_epoch"
      else if !(inp.wakeAt < inp.candidateExpiresAt) then
        rejectDec inp rcpt "invalid_wake_window"
      else if (inp.status == .openPromoted || isExhausted) &&
              !(inp.hasQuestion && inp.hasOptions && inp.hasEvidence && inp.hasRecommendation) then
        rejectDec inp rcpt "incomplete_promotion_packet"
      else
        { accepted := true
        , settled := false
        , nextStatus := if (inp.status == .openPromoted || isExhausted) then "open_promoted" else "open_auto"
        , nextEpoch := inp.epoch
        , recipient := rcpt
        , emitNotice := true
        , forwardToFloor := false
        , errorCode := ""
        }
  | .exhausted =>
      if inp.status == .settled || inp.status == .cancelled then
        rejectDec inp rcpt "already_settled"
      else
        { accepted := true
        , settled := false
        , nextStatus := "open_promoted"
        , nextEpoch := inp.epoch
        , recipient := "owner"
        , emitNotice := true
        , forwardToFloor := false
        , errorCode := ""
        }
  | .submitAnswer =>
      if inp.status == .settled || inp.status == .cancelled then
        rejectDec inp rcpt "already_settled"
      else if inp.simulated && inp.isProduction then
        rejectDec inp rcpt "simulated_not_allowed_in_production"
      else if inp.answerEpoch != inp.epoch then
        rejectDec inp rcpt "stale_epoch"
      else if !inp.optionInAllowed then
        rejectDec inp rcpt "invalid_option"
      else if inp.disposition == .retry && (inp.cause == .limitReached || inp.cause == .unknownFailure) then
        rejectDec inp rcpt "retry_forbidden_for_cause"
      else if inp.disposition == .retry && !(inp.resumptionsUsed < inp.maxResumptions) then
        rejectDec inp rcpt "resumptions_exhausted"
      else
        let personOnly := (inp.cause == .hold) || (inp.cause == .limitReached) || (inp.cause == .unknownFailure) || (rcpt == "owner") || (rcpt == "principal_inbox")
        let carrierOk :=
          if personOnly then inp.carrier == .person
          else inp.carrier == .person || inp.carrier == .requester
        if !carrierOk then
          rejectDec inp rcpt "unauthorized_carrier"
        else
          match inp.disposition with
          | .none => rejectDec inp rcpt "invalid_disposition"
          | .clarify =>
              -- clarify leaves epoch unchanged (only Floor raises epoch on dated_not_now) and never starts repair
              { accepted := true
              , settled := false
              , nextStatus := "open_promoted"
              , nextEpoch := inp.epoch
              , recipient := rcpt
              , emitNotice := true
              , forwardToFloor := false
              , errorCode := ""
              }
          | .datedNotNow =>
              if !(inp.newWakeAt < inp.candidateExpiresAt) then
                rejectDec inp rcpt "invalid_wake_window"
              else
                { accepted := true
                , settled := false
                , nextStatus := "open_auto"
                , nextEpoch := inp.epoch
                , recipient := rcpt
                , emitNotice := true
                , forwardToFloor := true
                , errorCode := ""
                }
          | .retry =>
              if !(inp.resumptionsUsed < inp.maxResumptions) then
                rejectDec inp rcpt "resumptions_exhausted"
              else
                { accepted := true
                , settled := true
                , nextStatus := "settled"
                , nextEpoch := inp.epoch
                , recipient := rcpt
                , emitNotice := false
                , forwardToFloor := true
                , errorCode := ""
                }
          | .cancel =>
              -- Stopping never fails because of an outdated candidate
              { accepted := true
              , settled := true
              , nextStatus := "cancelled"
              , nextEpoch := inp.epoch
              , recipient := rcpt
              , emitNotice := false
              , forwardToFloor := true
              , errorCode := ""
              }
          | .reject =>
              { accepted := true
              , settled := true
              , nextStatus := "settled"
              , nextEpoch := inp.epoch
              , recipient := rcpt
              , emitNotice := false
              , forwardToFloor := true
              , errorCode := ""
              }
          | .edit =>
              if !inp.withinMandate then
                rejectDec inp rcpt "mandate_exceeded"
              else
                { accepted := true
                , settled := true
                , nextStatus := "settled"
                , nextEpoch := inp.epoch
                , recipient := rcpt
                , emitNotice := false
                , forwardToFloor := true
                , errorCode := ""
                }
          | .accept =>
              if !(inp.candidateMatches && inp.targetBranchMatches) then
                rejectDec inp rcpt "candidate_mismatch"
              else if inp.cause == .hold && inp.isProduction && !inp.realPersonApproval then
                rejectDec inp rcpt "protected_path_refused"
              else if inp.cause == .hold && !inp.isProduction && !inp.realPersonApproval && !inp.simulated then
                rejectDec inp rcpt "staging_simulation_unlabelled"
              else
                { accepted := true
                , settled := true
                , nextStatus := "settled"
                , nextEpoch := inp.epoch
                , recipient := rcpt
                , emitNotice := false
                , forwardToFloor := true
                , errorCode := ""
                }

-- Machine-checked invariants (zero sorry)

theorem dead_requester_without_successor_never_routes_to_cos :
    resolveRecipient .trunkContention false false false = "principal_inbox" := rfl

theorem dead_requester_with_successor_routes_to_successor :
    resolveRecipient .trunkContention false true false = "successor" := rfl

theorem hold_always_routes_to_owner (a s e : Bool) :
    resolveRecipient .hold a s e = "owner" := by
  cases e <;> rfl

theorem exhausted_always_routes_to_owner (c : WaitCause) (a s : Bool) :
    resolveRecipient c a s true = "owner" := rfl

theorem clarify_never_settles_forwards_or_bumps_epoch
    (inp : WaitGovernanceInput)
    (hEv : inp.event = .submitAnswer)
    (hSt : inp.status = .openPromoted)
    (hSim : inp.simulated = false)
    (hEp : inp.answerEpoch = inp.epoch)
    (hOpt : inp.optionInAllowed = true)
    (hDisp : inp.disposition = .clarify)
    (hCar : inp.carrier = .person) :
    (decideWaitGovernance inp).settled = false ∧
    (decideWaitGovernance inp).forwardToFloor = false ∧
    (decideWaitGovernance inp).nextEpoch = inp.epoch := by
  simp [decideWaitGovernance, hEv, hSt, hSim, hEp, hOpt, hDisp, hCar]

theorem cancel_succeeds_even_with_outdated_candidate
    (inp : WaitGovernanceInput)
    (hEv : inp.event = .submitAnswer)
    (hSt : inp.status = .openPromoted)
    (hSim : inp.simulated = false)
    (hEp : inp.answerEpoch = inp.epoch)
    (hOpt : inp.optionInAllowed = true)
    (hDisp : inp.disposition = .cancel)
    (hCar : inp.carrier = .person)
    (_hCand : inp.candidateMatches = false) :
    (decideWaitGovernance inp).accepted = true ∧
    (decideWaitGovernance inp).settled = true ∧
    (decideWaitGovernance inp).nextStatus = "cancelled" := by
  simp [decideWaitGovernance, hEv, hSt, hSim, hEp, hOpt, hDisp, hCar]

theorem simulated_outside_staging_always_refused
    (inp : WaitGovernanceInput)
    (hEv : inp.event = .submitAnswer)
    (hSt : inp.status = .openPromoted)
    (hSim : inp.simulated = true)
    (hProd : inp.isProduction = true) :
    (decideWaitGovernance inp).accepted = false ∧
    (decideWaitGovernance inp).errorCode = "simulated_not_allowed_in_production" := by
  simp [decideWaitGovernance, rejectDec, hEv, hSt, hSim, hProd]

theorem second_answer_after_settled_rejected
    (inp : WaitGovernanceInput)
    (hEv : inp.event = .submitAnswer)
    (hSt : inp.status = .settled) :
    (decideWaitGovernance inp).accepted = false ∧
    (decideWaitGovernance inp).errorCode = "already_settled" := by
  simp [decideWaitGovernance, rejectDec, hEv, hSt]

theorem limit_reached_always_routes_to_owner (a s e : Bool) :
    resolveRecipient .limitReached a s e = "owner" := by
  cases e <;> rfl

theorem unknown_failure_always_routes_to_owner (a s e : Bool) :
    resolveRecipient .unknownFailure a s e = "owner" := by
  cases e <;> rfl

theorem retry_forbidden_on_unknown_failure
    (inp : WaitGovernanceInput)
    (hEv : inp.event = .submitAnswer)
    (hSt : inp.status = .openPromoted)
    (hSim : inp.simulated = false)
    (hEp : inp.answerEpoch = inp.epoch)
    (hOpt : inp.optionInAllowed = true)
    (hCause : inp.cause = .unknownFailure)
    (hDisp : inp.disposition = .retry) :
    (decideWaitGovernance inp).accepted = false ∧
    (decideWaitGovernance inp).errorCode = "retry_forbidden_for_cause" := by
  simp [decideWaitGovernance, rejectDec, hEv, hSt, hSim, hEp, hOpt, hCause, hDisp]

end WaitingGovernance
