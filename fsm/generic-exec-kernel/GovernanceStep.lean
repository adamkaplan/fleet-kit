import GenericExecKernel
import MandateGovernance
import GovernanceGraph

/-!
# GovernanceStep — Governance Service State Transitions

Single rule kernel extension inside `fsm/generic-exec-kernel` (no second rule kernel).
Reuses `GenericExecKernel` (`decideAdmit`, `decideAdmissionStep`, `decideCompletion`,
`decideDeliveryAck`, `decideCommissionCheck`) and `MandateGovernance`
(`decideMandateCommission`, `decideRunningAction`).

Owns all governance-service stateful decisions:
  1. Attested holder fencing (`holderActive`): stale holder, unattested holder, or expired lease refused.
  2. Reserved answer refusal (`isReservedAnswer`): reserved status/answer words are always refused.
  3. Claim step (`decideClaim`): one claim per item/plan slot, bound to exact `graphRevision` and `planDigest`.
  4. Approved order dispatch (`decideOrderDispatch`): checks attested holder, known authority,
     fixed permission with expiry (`decideMandateCommission`), separation of roles (no self-check),
     exact plan binding (`approvalPlanDigest == graph.planDigest`, `approvalGraphRevision == graph.graphRevision`),
     valid claim, readiness, and idempotency/conflict (`decideAdmissionStep`) across restarts.
  5. Result saving & ACK gating (`decideResultAndAck`): verifies completion proof (`decideCompletion`),
     refuses reserved answers, enforces result saved before ACK, and gates ACK through `decideDeliveryAck`.
  6. Open duties survival (`survivingOpenDuties`): open duties survive crashes/restarts until their
     verified terminal result is durably saved.
-/

namespace GovernanceStep

open GenericExecKernel
open MandateGovernance
open GovernanceGraph

/-- Reserved answer words that are never accepted as valid results or dispositions. -/
def reservedAnswers : List String :=
  ["reserved", "pending_reserved", "synthetic_ok", "unverified_ok", "skip_verify", "override_ok"]

def isReservedAnswer (s : String) : Bool :=
  s.isEmpty || reservedAnswers.contains s

structure HolderState where
  holderId : String
  generation : Nat
  attested : Bool
  leaseExpiresEpochS : Nat
  deriving DecidableEq, Repr

structure ActiveHolder where
  holderId : String
  generation : Nat
  deriving DecidableEq, Repr

def checkHolder (req : HolderState) (active : ActiveHolder) (nowEpochS : Nat) : Except String Unit :=
  if req.holderId.isEmpty || active.holderId.isEmpty then
    .error "missing_holder"
  else if !req.attested then
    .error "unattested_holder"
  else if req.holderId != active.holderId || req.generation != active.generation then
    .error "stale_holder"
  else if req.leaseExpiresEpochS <= nowEpochS then
    .error "holder_lease_expired"
  else
    .ok ()

-- ---- 1. Plan Claim ----

structure ExistingClaim where
  itemId : String
  planDigest : String
  graphRevision : Nat
  holderId : String
  holderGen : Nat
  operationId : String
  deriving DecidableEq, Repr

structure ClaimInput where
  graph : PlanGraph
  evidences : List LandingEvidence
  terminalIds : List String
  existingClaims : List ExistingClaim
  itemId : String
  expectedGraphRevision : Nat
  expectedPlanDigest : String
  holder : HolderState
  activeHolder : ActiveHolder
  nowEpochS : Nat
  eventId : Nat
  lastEventId : Nat
  operationId : String
  deriving DecidableEq, Repr

structure ClaimDecision where
  granted : Bool
  errorCode : String
  itemId : String
  operationId : String
  graphRevision : Nat
  deriving DecidableEq, Repr

def refuseClaim (code : String) : ClaimDecision :=
  { granted := false, errorCode := code, itemId := "", operationId := "", graphRevision := 0 }

def decideClaim (inp : ClaimInput) : ClaimDecision :=
  if inp.eventId <= inp.lastEventId then
    refuseClaim "non_monotonic_event_id"
  else if inp.operationId.isEmpty then
    refuseClaim "missing_operation_id"
  else
    match checkHolder inp.holder inp.activeHolder inp.nowEpochS with
    | .error code => refuseClaim code
    | .ok () =>
        if inp.expectedGraphRevision != inp.graph.graphRevision then
          refuseClaim "graph_revision_mismatch"
        else if inp.expectedPlanDigest != inp.graph.planDigest then
          refuseClaim "plan_digest_mismatch"
        else
          match validateGraph inp.graph with
          | .error gerr => refuseClaim gerr.code
          | .ok () =>
              if inp.existingClaims.any (fun c => c.itemId == inp.itemId) then
                refuseClaim "already_claimed"
              else
                match findItem inp.graph.items inp.itemId with
                | none => refuseClaim "unknown_item"
                | some it =>
                    let claimedIds := inp.existingClaims.map (·.itemId)
                    if !isItemReady inp.graph inp.evidences inp.terminalIds claimedIds it then
                      refuseClaim "item_not_ready"
                    else
                      { granted := true
                      , errorCode := ""
                      , itemId := it.id
                      , operationId := inp.operationId
                      , graphRevision := inp.graph.graphRevision
                      }

-- ---- 2. Approved Order Dispatch & Crash-Safe Idempotent Replay ----

structure SavedOrder where
  operationId : String
  idempotencyKey : String
  itemId : String
  specSha256 : String
  submissionState : SubmissionState
  workId : String
  deriving DecidableEq, Repr

structure DispatchInput where
  graph : PlanGraph
  evidences : List LandingEvidence
  terminalIds : List String
  existingClaim : Option ExistingClaim
  existingOrder : Option SavedOrder
  itemId : String
  operationId : String
  idempotencyKey : String
  specSha256 : String
  authorityId : String
  knownAuthorities : List String
  approvalPlanDigest : String
  approvalGraphRevision : Nat
  permissionExpiresEpochS : Nat
  nowEpochS : Nat
  holder : HolderState
  activeHolder : ActiveHolder
  mandateInput : MandateCommissionInput
  answerWord : String
  deriving DecidableEq, Repr

structure DispatchDecision where
  emitOrder : Bool
  idempotentReplay : Bool
  errorCode : String
  operationId : String
  workId : String
  deriving DecidableEq, Repr

def refuseDispatch (code : String) : DispatchDecision :=
  { emitOrder := false, idempotentReplay := false, errorCode := code, operationId := "", workId := "" }

def decideOrderDispatch (inp : DispatchInput) : DispatchDecision :=
  if inp.operationId.isEmpty || inp.idempotencyKey.isEmpty || inp.specSha256.isEmpty then
    refuseDispatch "missing_operation_fields"
  else if !inp.answerWord.isEmpty && isReservedAnswer inp.answerWord then
    refuseDispatch "reserved_answer_refused"
  else
    match checkHolder inp.holder inp.activeHolder inp.nowEpochS with
    | .error code => refuseDispatch code
    | .ok () =>
        if inp.authorityId.isEmpty || !inp.knownAuthorities.contains inp.authorityId then
          refuseDispatch "unknown_authority"
        else if inp.permissionExpiresEpochS <= inp.nowEpochS then
          refuseDispatch "permission_expired"
        else if inp.approvalPlanDigest != inp.graph.planDigest then
          refuseDispatch "plan_digest_mismatch"
        else if inp.approvalGraphRevision != inp.graph.graphRevision then
          refuseDispatch "plan_revision_mismatch"
        else
          -- Check existing saved order for same operation/key (crash recovery & conflict)
          match inp.existingOrder with
          | some ord =>
              let stepDec := decideAdmissionStep {
                state := ord.submissionState
                storedSpecSha256 := ord.specSha256
                storedWorkId := ord.workId
                event := .submitRetry inp.specSha256
              }
              if ord.specSha256 != inp.specSha256 then
                refuseDispatch "spec_digest_mismatch"
              else if stepDec.action == "conflict" then
                refuseDispatch stepDec.errorCode
              else
                -- Same key + same digest after durable save: NEVER emit a second logical order.
                { emitOrder := false
                , idempotentReplay := true
                , errorCode := ""
                , operationId := ord.operationId
                , workId := ord.workId
                }
          | none =>
              match validateGraph inp.graph with
              | .error gerr => refuseDispatch gerr.code
              | .ok () =>
                  -- Require active matching claim on exact plan & holder
                  match inp.existingClaim with
                  | none => refuseDispatch "missing_claim"
                  | some cl =>
                      if cl.itemId != inp.itemId ||
                         cl.planDigest != inp.graph.planDigest ||
                         cl.graphRevision != inp.graph.graphRevision ||
                         cl.holderId != inp.holder.holderId ||
                         cl.holderGen != inp.holder.generation ||
                         cl.operationId != inp.operationId then
                        refuseDispatch "claim_mismatch"
                      else
                        -- Reuse MandateGovernance (which itself enforces separation of roles via decideCommissionCheck)
                        let mDec := decideMandateCommission inp.mandateInput
                        if !mDec.eligible then
                          refuseDispatch mDec.errorCode
                        else
                          match findItem inp.graph.items inp.itemId with
                          | none => refuseDispatch "unknown_item"
                          | some it =>
                              if it.specSha256 != inp.specSha256 then
                                refuseDispatch "spec_digest_mismatch"
                              else if !allPredecessorsSatisfied inp.graph.edges inp.evidences it.id then
                                refuseDispatch "predecessor_not_landed"
                              else if inp.terminalIds.contains it.id then
                                refuseDispatch "already_terminal"
                              else
                                { emitOrder := true
                                , idempotentReplay := false
                                , errorCode := ""
                                , operationId := inp.operationId
                                , workId := ""
                                }

-- ---- 3. Result Verification, Saving & ACK Gating ----

structure ResultAckInput where
  holder : HolderState
  activeHolder : ActiveHolder
  nowEpochS : Nat
  operationId : String
  receiptId : String
  answerWord : String
  resultSaved : Bool
  resultVerified : Bool
  completionInput : CompletionInput
  ackInput : DeliveryAckInput
  deriving DecidableEq, Repr

structure ResultAckDecision where
  saveResult : Bool
  allowAck : Bool
  idempotentAck : Bool
  newLastAckedSeq : Nat
  terminalState : String
  errorCode : String
  deriving DecidableEq, Repr

def refuseResultAck (code : String) (lastSeq : Nat) : ResultAckDecision :=
  { saveResult := false
  , allowAck := false
  , idempotentAck := false
  , newLastAckedSeq := lastSeq
  , terminalState := ""
  , errorCode := code
  }

def decideResultAndAck (inp : ResultAckInput) : ResultAckDecision :=
  if inp.operationId.isEmpty || inp.receiptId.isEmpty then
    refuseResultAck "missing_result_or_receipt_id" inp.ackInput.lastAckedSeq
  else if isReservedAnswer inp.answerWord then
    refuseResultAck "reserved_answer_refused" inp.ackInput.lastAckedSeq
  else
    match checkHolder inp.holder inp.activeHolder inp.nowEpochS with
    | .error code => refuseResultAck code inp.ackInput.lastAckedSeq
    | .ok () =>
        let comp := decideCompletion inp.completionInput
        if !inp.resultSaved then
          -- Result is not yet durably saved: NEVER allow ACK yet!
          if comp.proofSatisfied then
            { saveResult := true
            , allowAck := false
            , idempotentAck := false
            , newLastAckedSeq := inp.ackInput.lastAckedSeq
            , terminalState := comp.terminalState
            , errorCode := ""
            }
          else
            refuseResultAck (if comp.errorCode.isEmpty then "unverified_result" else comp.errorCode) inp.ackInput.lastAckedSeq
        else if !inp.resultVerified || !comp.proofSatisfied then
          refuseResultAck "result_not_verified" inp.ackInput.lastAckedSeq
        else
          -- Result is durably saved AND verified: gate ACK via GenericExecKernel.decideDeliveryAck
          let ackDec := decideDeliveryAck inp.ackInput
          if ackDec.acked then
            { saveResult := false
            , allowAck := true
            , idempotentAck := ackDec.idempotent
            , newLastAckedSeq := ackDec.newLastAckedSeq
            , terminalState := comp.terminalState
            , errorCode := ""
            }
          else
            refuseResultAck ackDec.errorCode inp.ackInput.lastAckedSeq

-- ---- 4. Open Duties Survival Across Restarts ----

inductive DutyKind where
  | dispatchOrder
  | reconcileOrder
  | saveResult
  | ackReceipt
  deriving DecidableEq, Repr

inductive DutyStatus where
  | openDuty
  | closedDuty
  deriving DecidableEq, Repr

structure Duty where
  dutyId : String
  kind : DutyKind
  itemId : String
  operationId : String
  status : DutyStatus
  deriving DecidableEq, Repr

/-- After a crash/restart, every open duty whose operation has not been durably closed
    in `closedOperationIds` survives in the open duty queue. -/
def survivingOpenDuties (duties : List Duty) (closedOperationIds : List String) : List Duty :=
  duties.filter (fun d => d.status == .openDuty && !(closedOperationIds.contains d.operationId))

end GovernanceStep
