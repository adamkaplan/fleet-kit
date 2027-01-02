import GenericExecKernel
import MandateGovernance
import GovernanceGraph
import GovernanceCompletion

/-!
# GovernanceStep — Governance Service Transitions

All stateful policy remains in the existing `fleet-generic-exec-kernel`.  The Go side is
a JSON-RPC and atomic-storage shell; it cannot recreate these decisions.
-/

namespace GovernanceStep

open GenericExecKernel
open MandateGovernance
open GovernanceGraph
open GovernanceCompletion

/-- Closed typed decision class.  The JSON adapter maps every unknown word to `unknown`;
    only `approved` is accepted.  There is no reserved-word allow/deny list. -/
inductive ChoiceDecisionClass where
  | approved
  | reserved
  | unknown
  deriving DecidableEq, Repr

inductive LastLookup where
  | notAsked
  | unknown
  | confirmedAbsent
  deriving DecidableEq, Repr

inductive DispatchNextStep where
  | none
  | sendSameKey
  | lookupByKey
  | surfaceRejectedOrder
  deriving DecidableEq, Repr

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

-- ---- 1. Plan Claim & New-Generation Takeover ----

structure ExistingClaim where
  itemId : String
  planDigest : String
  graphRevision : Nat
  holderId : String
  holderGen : Nat
  operation : OperationKey
  resolvedBase : ResolvedBase
  ended : Bool
  deriving DecidableEq, Repr

structure ClaimInput where
  graph : PlanGraph
  evidences : List LandingEvidence
  resolvedBases : List ResolvedBase
  completionFacts : List RequiredItemFacts
  permittedIds : List String
  existingClaims : List ExistingClaim
  itemId : String
  expectedGraphRevision : Nat
  expectedPlanDigest : String
  holder : HolderState
  activeHolder : ActiveHolder
  nowEpochS : Nat
  eventId : String
  eventSeq : Nat
  lastEventSeq : Nat
  operation : OperationKey
  failures : List FailureFact
  scheduledRetryKeys : List OperationKey
  nextFailure : Option FailureFact
  temporaryPlatformFault : Bool
  wakeTime : Nat
  deriving DecidableEq, Repr

structure ClaimDecision where
  granted : Bool
  takeoverApplied : Bool
  errorCode : String
  missingFailureRunningNumber : Nat
  itemId : String
  operationId : String
  graphRevision : Nat
  eventId : String
  resolvedBase : Option ResolvedBase
  deriving DecidableEq, Repr

def refuseClaim (code : String) : ClaimDecision :=
  { granted := false
  , takeoverApplied := false
  , errorCode := code
  , missingFailureRunningNumber := 0
  , itemId := ""
  , operationId := ""
  , graphRevision := 0
  , eventId := ""
  , resolvedBase := none
  }

def permitClaim (inp : ClaimInput) (bound : BoundClaim) (takeover : Bool) : ClaimDecision :=
  { granted := true
  , takeoverApplied := takeover
  , errorCode := ""
  , missingFailureRunningNumber := 0
  , itemId := inp.itemId
  , operationId := operationId inp.operation
  , graphRevision := inp.graph.graphRevision
  , eventId := inp.eventId
  , resolvedBase := some bound.resolvedBase
  }

def matchingClaims (claims : List ExistingClaim) (itemId : String) : List ExistingClaim :=
  claims.filter (fun c => c.itemId == itemId)

private def failedPreviousOperation (inp : ClaimInput) : Bool :=
  inp.operation.runningNumber > 0 &&
    (inp.completionFacts.any (fun fact => fact.operationResults.any fun op =>
        retryIdentity op.key == retryIdentity inp.operation &&
        op.key.runningNumber == inp.operation.runningNumber - 1 && op.state == .failed) ||
      inp.failures.any fun failure =>
        failureMatchesOperation inp.operation failure &&
        failure.runningNumber == inp.operation.runningNumber - 1)

def missingFailureRunningNumber (inp : ClaimInput) : Option Nat :=
  inp.completionFacts.findSome? fun fact =>
    fact.operationResults.findSome? fun op =>
      if retryIdentity op.key == retryIdentity inp.operation &&
          op.key.runningNumber < inp.operation.runningNumber && op.state == .failed &&
          !(inp.failures.any fun failure => failureMatchesOperation inp.operation failure &&
            failure.runningNumber == op.key.runningNumber) then
        some op.key.runningNumber
      else
        none

private def claimRetryCheck (inp : ClaimInput) : Except String Unit :=
  if !(inp.failures.all (failureMatchesOperation inp.operation)) then
    .error "failure_operation_mismatch"
  else if (missingFailureRunningNumber inp).isSome then
    .error "missing_failure_fact"
  else if !(inp.failures.all fun f => f.runningNumber < inp.operation.runningNumber) then
    .error "failure_operation_order_invalid"
  else if inp.temporaryPlatformFault &&
      (inp.scheduledRetryKeys.map retryIdentity).contains (retryIdentity inp.operation) then
    .error "retry_refused"
  else match inp.nextFailure, failedPreviousOperation inp with
  | none, true => .error "missing_next_failure"
  | none, false => .ok ()
  | some _, false => .error "next_failure_mismatch"
  | some next, true =>
      if next.runningNumber != inp.operation.runningNumber - 1 ||
          !(inp.failures.any fun f =>
            f.runningNumber == next.runningNumber && failureIdentity f == failureIdentity next) then
        .error "next_failure_mismatch"
      else
        let earlier := inp.failures.filter fun f => f.runningNumber < next.runningNumber
        let decision := nextAttemptDecision {
          failures := earlier
          scheduledRetryAssignments := inp.scheduledRetryKeys.map retryIdentity
        } inp.operation next inp.temporaryPlatformFault inp.wakeTime
        if decision == .operationMismatch then .error "failure_operation_mismatch"
        else if decision == .operationOrderInvalid then .error "failure_operation_order_invalid"
        else if decision == .blockedNoProgress then .error "blocked_no_progress"
        else if decision == .failure then .error "retry_refused"
        else .ok ()

def claimHasOtherActiveOperation (inp : ClaimInput) : Bool :=
  inp.completionFacts.any fun f => f.stableId == inp.itemId &&
    f.operationResults.any fun op => op.state == .active && op.key != inp.operation

def decideClaimChecked (inp : ClaimInput) : ClaimDecision :=
  if inp.eventId.isEmpty then
    refuseClaim "missing_event_id"
  else if inp.eventSeq <= inp.lastEventSeq then
    refuseClaim "non_monotonic_event_sequence"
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
              match findItem inp.graph.items inp.itemId with
              | none => refuseClaim "unknown_item"
              | some it =>
                  if inp.operation.assignment != inp.graph.assignment ||
                      inp.operation.item != it.id || inp.operation.itemRevision != it.key.revision then
                    refuseClaim "operation_mismatch"
                  else if !inp.permittedIds.contains it.id then
                    refuseClaim "choice_not_permitted"
                  else match claimRetryCheck inp with
                  | .error code =>
                      if code == "missing_failure_fact" then
                        { refuseClaim code with
                          missingFailureRunningNumber := (missingFailureRunningNumber inp).getD 0 }
                      else
                        refuseClaim code
                  | .ok () =>
                      let same := matchingClaims inp.existingClaims it.id
                      let anyActive := inp.completionFacts.any fun f =>
                        factMatchesItem it f && itemHasActiveOperation f
                      let otherActive := inp.completionFacts.any fun f =>
                        factMatchesItem it f && f.operationResults.any fun op =>
                          op.state == .active && op.key != inp.operation
                      match same with
                      | [] =>
                          if anyActive then
                            refuseClaim "operation_active"
                          else if inp.operation.runningNumber != nextRunningNumber inp.completionFacts inp.operation then
                            refuseClaim "claim_running_number_mismatch"
                          else
                            match bindClaim inp.graph inp.evidences inp.resolvedBases inp.completionFacts it
                              inp.operation inp.holder.holderId inp.holder.generation with
                            | none => refuseClaim "item_not_ready"
                            | some bound => permitClaim inp bound false
                      | old :: rest =>
                          if !rest.isEmpty then
                            refuseClaim "duplicate_claim_state"
                          else if old.planDigest != inp.graph.planDigest || old.graphRevision != inp.graph.graphRevision then
                            refuseClaim "claim_plan_conflict"
                          else if old.operation == inp.operation then
                            if old.ended then
                              refuseClaim "claim_ended"
                            else if otherActive then
                              refuseClaim "operation_active"
                            else if old.holderGen < inp.holder.generation then
                              match bindClaim inp.graph inp.evidences inp.resolvedBases inp.completionFacts it
                                inp.operation inp.holder.holderId inp.holder.generation with
                              | none => refuseClaim "item_not_ready"
                              | some bound => permitClaim inp bound true
                            else
                              refuseClaim "already_claimed"
                          else if !old.ended || anyActive then
                            refuseClaim "operation_active"
                          else if inp.operation.runningNumber != nextRunningNumber inp.completionFacts inp.operation then
                            refuseClaim "claim_running_number_mismatch"
                          else
                            match bindClaim inp.graph inp.evidences inp.resolvedBases inp.completionFacts it
                              inp.operation inp.holder.holderId inp.holder.generation with
                            | none => refuseClaim "item_not_ready"
                            | some bound => permitClaim inp bound false

def decideClaim (inp : ClaimInput) : ClaimDecision :=
  if claimHasOtherActiveOperation inp then refuseClaim "operation_active"
  else decideClaimChecked inp

-- ---- 2. Approved Order Dispatch, Replay & Uncertainty Reconciliation ----

structure SavedOrder where
  operation : OperationKey
  idempotencyKey : String
  itemId : String
  itemKey : ItemKey
  planDigest : String
  graphRevision : Nat
  specSha256 : String
  resolvedBase : ResolvedBase
  submissionState : SubmissionState
  workId : String
  deriving DecidableEq, Repr

structure DispatchInput where
  graph : PlanGraph
  evidences : List LandingEvidence
  resolvedBases : List ResolvedBase
  resolvedBase : ResolvedBase
  completionFacts : List RequiredItemFacts
  permittedIds : List String
  existingClaim : Option ExistingClaim
  existingOrder : Option SavedOrder
  lastLookup : LastLookup
  itemId : String
  operation : OperationKey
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
  decisionClass : ChoiceDecisionClass
  deriving DecidableEq, Repr

structure DispatchDecision where
  emitOrder : Bool
  idempotentReplay : Bool
  nextStep : DispatchNextStep
  errorCode : String
  operationId : String
  workId : String
  resolvedBase : Option ResolvedBase
  deriving DecidableEq, Repr

def refuseDispatch (code : String) : DispatchDecision :=
  { emitOrder := false
  , idempotentReplay := false
  , nextStep := .none
  , errorCode := code
  , operationId := ""
  , workId := ""
  , resolvedBase := none
  }

def orderIdentityMatches (inp : DispatchInput) (it : GovItem) (ord : SavedOrder) : Bool :=
  ord.operation == inp.operation &&
  ord.idempotencyKey == inp.idempotencyKey &&
  ord.itemId == inp.itemId &&
  ord.itemKey == it.key &&
  ord.planDigest == inp.approvalPlanDigest &&
  ord.graphRevision == inp.approvalGraphRevision &&
  ord.specSha256 == inp.specSha256 &&
  ord.resolvedBase == inp.resolvedBase

def mandateBindsItem (inp : DispatchInput) (it : GovItem) : Bool :=
  inp.mandateInput.requestedGoalRev == it.key.goal &&
  inp.mandateInput.requestedRepo == it.repo &&
  inp.mandateInput.requestedSourceRef == it.requiredBaseRef &&
  inp.mandateInput.base.requestedPlanRev == inp.graph.planDigest &&
  inp.mandateInput.base.approvedPlanRev == inp.graph.planDigest &&
  inp.mandateInput.base.assessedPlanRev == inp.graph.planDigest &&
  inp.mandateInput.base.selectedLandingDestination == it.landingDest &&
  inp.mandateInput.base.nowEpochS == inp.nowEpochS &&
  inp.mandateInput.base.approvalExpiresEpochS == inp.permissionExpiresEpochS

def freshDispatchCheck (inp : DispatchInput) (it : GovItem) (cl : ExistingClaim) : Except String Unit :=
  if inp.decisionClass != .approved then
    .error "decision_class_refused"
  else if inp.authorityId.isEmpty || !inp.knownAuthorities.contains inp.authorityId then
    .error "unknown_authority"
  else if inp.permissionExpiresEpochS <= inp.nowEpochS then
    .error "permission_expired"
  else if inp.approvalPlanDigest != inp.graph.planDigest then
    .error "plan_digest_mismatch"
  else if inp.approvalGraphRevision != inp.graph.graphRevision then
    .error "plan_revision_mismatch"
  else if !inp.permittedIds.contains it.id then
    .error "choice_not_permitted"
  else if !mandateBindsItem inp it then
    .error "permission_task_mismatch"
  else if cl.itemId != inp.itemId || cl.planDigest != inp.graph.planDigest ||
      cl.graphRevision != inp.graph.graphRevision ||
      cl.holderId != inp.holder.holderId || cl.holderGen != inp.holder.generation ||
      cl.operation != inp.operation then
    .error "claim_mismatch"
  else if cl.ended then
    .error "claim_ended"
  else if !(baseMatchesItem it inp.resolvedBase) || inp.resolvedBase.operation != inp.operation ||
      !(baseMatchesItem it cl.resolvedBase) || cl.resolvedBase.operation != cl.operation then
    .error "resolved_base_mismatch"
  else if !(inp.resolvedBases.contains inp.resolvedBase) then
    .error "resolved_base_not_attested"
  else if inp.operation.assignment != inp.graph.assignment ||
      inp.operation.item != it.id || inp.operation.itemRevision != it.key.revision ||
      it.specSha256 != inp.specSha256 then
    .error "spec_or_operation_mismatch"
  else if (terminalIdsFromFacts inp.graph inp.completionFacts).contains it.id then
    .error "already_terminal"
  else if cl.resolvedBase != inp.resolvedBase then
    .error "claim_base_mismatch"
  else if !commonBaseMatchesFacts inp.graph inp.completionFacts it cl.resolvedBase then
    .error "predecessor_not_landed"
  else
    match decideMandateCommission inp.mandateInput with
    | dec => if dec.eligible then .ok () else .error dec.errorCode

def lookupExistingOrder (ord : SavedOrder) (code : String := "lookup_required") : DispatchDecision :=
  { emitOrder := false
  , idempotentReplay := false
  , nextStep := .lookupByKey
  , errorCode := code
  , operationId := operationId ord.operation
  , workId := ""
  , resolvedBase := some ord.resolvedBase
  }

def sendExistingOrder (ord : SavedOrder) : DispatchDecision :=
  { emitOrder := false
  , idempotentReplay := false
  , nextStep := .sendSameKey
  , errorCode := ""
  , operationId := operationId ord.operation
  , workId := ""
  , resolvedBase := some ord.resolvedBase
  }

def decideOrderDispatch (inp : DispatchInput) : DispatchDecision :=
  if inp.idempotencyKey.isEmpty || inp.specSha256.isEmpty then
    refuseDispatch "missing_operation_fields"
  else
    match checkHolder inp.holder inp.activeHolder inp.nowEpochS with
    | .error code => refuseDispatch code
    | .ok () =>
        match validateGraph inp.graph with
        | .error err => refuseDispatch err.code
        | .ok () =>
            match findItem inp.graph.items inp.itemId with
            | none => refuseDispatch "unknown_item"
            | some it =>
                match inp.existingOrder with
                | some ord =>
                    if !orderIdentityMatches inp it ord then
                      refuseDispatch "operation_content_conflict"
                    else
                      let admission := decideAdmissionStep {
                        state := ord.submissionState
                        storedSpecSha256 := ord.specSha256
                        storedWorkId := ord.workId
                        event := .submitRetry inp.specSha256
                      }
                      match ord.submissionState with
                      | .admitted =>
                          { emitOrder := false
                          , idempotentReplay := true
                          , nextStep := .none
                          , errorCode := ""
                          , operationId := operationId ord.operation
                          , workId := admission.workId
                          , resolvedBase := some ord.resolvedBase
                          }
                      | .transportQueued | .indeterminate =>
                          match inp.lastLookup with
                          | .notAsked | .unknown => lookupExistingOrder ord
                          | .confirmedAbsent =>
                              match inp.existingClaim with
                              | none => lookupExistingOrder ord "missing_claim"
                              | some cl =>
                                  match freshDispatchCheck inp it cl with
                                  | .error code => lookupExistingOrder ord code
                                  | .ok () => sendExistingOrder ord
                      | .notSubmitted =>
                          -- The journal says the exact key exists before any confirmed send.  If a new
                          -- send is currently forbidden (including expiry), retain the key and reconcile.
                          match inp.existingClaim with
                          | none => lookupExistingOrder ord "missing_claim"
                          | some cl =>
                              match freshDispatchCheck inp it cl with
                              | .error code => lookupExistingOrder ord code
                              | .ok () => sendExistingOrder ord
                      | .rejected =>
                          { emitOrder := false
                          , idempotentReplay := false
                          , nextStep := .surfaceRejectedOrder
                          , errorCode := "invalid_state_transition"
                          , operationId := operationId ord.operation
                          , workId := ord.workId
                          , resolvedBase := some ord.resolvedBase
                          }
                | none =>
                    match inp.existingClaim with
                    | none => refuseDispatch "missing_claim"
                    | some cl =>
                        match freshDispatchCheck inp it cl with
                        | .error code => refuseDispatch code
                        | .ok () =>
                            { emitOrder := true
                            , idempotentReplay := false
                            , nextStep := .sendSameKey
                            , errorCode := ""
                            , operationId := operationId inp.operation
                            , workId := ""
                            , resolvedBase := some inp.resolvedBase
                            }

-- ---- 3. Save Every Valid Bound End State, Then ACK ----

inductive ResultEndState where
  | done
  | failed
  | cancelled
  | indeterminate
  | unknown
  deriving DecidableEq, Repr

def ResultEndState.word : ResultEndState → String
  | .done => "done"
  | .failed => "failed"
  | .cancelled => "cancelled"
  | .indeterminate => "indeterminate"
  | .unknown => "unknown"

structure ReceiptBinding where
  receiptId : String
  operation : OperationKey
  itemId : String
  workId : String
  resultId : String
  deriving DecidableEq, Repr

structure SavedResult where
  receiptId : String
  operation : OperationKey
  itemId : String
  workId : String
  resultId : String
  resultDigest : String
  endState : ResultEndState
  proofSatisfied : Bool
  deriving DecidableEq, Repr

/-- The persisted-input-only ACK authority used by the production journal.
    It intentionally contains no completion proof, receipt supervisor sequence,
    disposition, or ACK event fields: those facts are not persisted by Step 2. -/
structure AckAuthorityInput where
  holder : HolderState
  activeHolder : ActiveHolder
  nowEpochS : Nat
  expectedOperationId : String
  expectedItemId : String
  expectedSpecSha256 : String
  expectedItemKey : String
  expectedReceiptId : String
  claimItemKey : String
  claimItemId : String
  claimOperationId : String
  claimHolderId : String
  claimHolderGen : Nat
  orderIdempotencyKey : String
  orderItemKey : String
  orderItemId : String
  orderOperationId : String
  orderSpecSha256 : String
  orderWorkId : String
  orderSubmissionState : SubmissionState
  receiptId : String
  resultOperationId : String
  resultItemId : String
  resultWorkId : String
  resultId : String
  resultDigest : String
  endState : ResultEndState
  deriving DecidableEq, Repr

structure AckAuthorityDecision where
  allowAck : Bool
  errorCode : String
  deriving DecidableEq, Repr

def decideAckAuthority (inp : AckAuthorityInput) : AckAuthorityDecision :=
  let missing := inp.expectedItemId.isEmpty || inp.expectedSpecSha256.isEmpty ||
    inp.expectedItemKey.isEmpty || inp.expectedReceiptId.isEmpty || inp.claimItemKey.isEmpty || inp.claimItemId.isEmpty || inp.claimHolderId.isEmpty ||
    inp.expectedOperationId.isEmpty || inp.claimOperationId.isEmpty || inp.orderOperationId.isEmpty ||
    inp.resultOperationId.isEmpty || inp.claimHolderGen == 0 || inp.orderIdempotencyKey.isEmpty || inp.orderItemKey.isEmpty ||
    inp.orderItemId.isEmpty || inp.orderSpecSha256.isEmpty || inp.orderWorkId.isEmpty ||
    inp.receiptId.isEmpty || inp.resultItemId.isEmpty || inp.resultWorkId.isEmpty ||
    inp.resultId.isEmpty || inp.resultDigest.isEmpty
  if missing then
    { allowAck := false, errorCode := "missing_saved_record" }
  else
    match checkHolder inp.holder inp.activeHolder inp.nowEpochS with
    | .error "holder_lease_expired" =>
        { allowAck := false, errorCode := "holder_lease_expired" }
    | .error "missing_holder" =>
        { allowAck := false, errorCode := "holder_lease_missing" }
    | .error "unattested_holder" =>
        { allowAck := false, errorCode := "holder_unattested" }
    | .error _ =>
        { allowAck := false, errorCode := "holder_generation_stale" }
    | .ok () =>
        let claimEligible := inp.claimHolderGen <= inp.holder.generation &&
          (inp.claimHolderGen < inp.holder.generation || inp.claimHolderId == inp.holder.holderId)
        if !claimEligible then
          { allowAck := false, errorCode := "holder_generation_stale" }
        else if inp.claimItemKey != inp.expectedItemKey || inp.claimItemId != inp.expectedItemId ||
            inp.claimOperationId != inp.expectedOperationId || inp.orderItemKey != inp.expectedItemKey ||
            inp.orderIdempotencyKey != inp.expectedItemKey || inp.orderItemId != inp.expectedItemId ||
            inp.orderOperationId != inp.expectedOperationId || inp.orderSpecSha256 != inp.expectedSpecSha256 ||
            inp.orderSubmissionState != .admitted || inp.orderWorkId != inp.resultWorkId ||
            inp.resultItemId != inp.expectedItemId || inp.resultOperationId != inp.expectedOperationId ||
            inp.receiptId != inp.expectedReceiptId then
          { allowAck := false, errorCode := "receipt_binding_mismatch" }
        else if inp.endState == .unknown then
          { allowAck := false, errorCode := "result_end_state_unknown" }
        else
          { allowAck := true, errorCode := "" }

structure ResultAckInput where
  holder : HolderState
  activeHolder : ActiveHolder
  nowEpochS : Nat
  operation : OperationKey
  receiptId : String
  itemId : String
  workId : String
  resultId : String
  resultDigest : String
  specSha256 : String
  endState : ResultEndState
  savedOrder : SavedOrder
  receipt : ReceiptBinding
  existingResult : Option SavedResult
  completionInput : CompletionInput
  ackInput : DeliveryAckInput
  claimHolderId : String := ""
  claimHolderGen : Nat := 0
  deriving DecidableEq, Repr

structure ResultAckDecision where
  saveResult : Bool
  allowAck : Bool
  idempotentAck : Bool
  newLastAckedSeq : Nat
  terminalState : String
  proofSatisfied : Bool
  errorCode : String
  deriving DecidableEq, Repr

def refuseResultAck (code : String) (lastSeq : Nat) : ResultAckDecision :=
  { saveResult := false
  , allowAck := false
  , idempotentAck := false
  , newLastAckedSeq := lastSeq
  , terminalState := ""
  , proofSatisfied := false
  , errorCode := code
  }

def completionBindingValid (inp : ResultAckInput) : Bool :=
  inp.completionInput.bindingValid &&
  inp.completionInput.evidenceSha256Valid &&
  inp.endState != .unknown

def resultEndIsTerminal : ResultEndState → Bool
  | .unknown => false
  | _ => true

def resultAckClaimEligible (inp : ResultAckInput) : Bool :=
  !inp.claimHolderId.isEmpty && inp.claimHolderGen <= inp.holder.generation &&
    (inp.claimHolderGen < inp.holder.generation || inp.claimHolderId == inp.holder.holderId)

def resultIdentityMatches (inp : ResultAckInput) (res : SavedResult) : Bool :=
  res.receiptId == inp.receiptId &&
  res.operation == inp.operation &&
  res.itemId == inp.itemId &&
  res.workId == inp.workId &&
  res.resultId == inp.resultId &&
  res.resultDigest == inp.resultDigest &&
  res.endState == inp.endState

def receiptBound (inp : ResultAckInput) : Bool :=
  inp.receipt.receiptId == inp.receiptId &&
  inp.receipt.operation == inp.operation &&
  inp.receipt.itemId == inp.itemId &&
  inp.receipt.workId == inp.workId &&
  inp.receipt.resultId == inp.resultId &&
  inp.ackInput.receiptWorkId == inp.workId &&
  inp.ackInput.receiptResultId == inp.resultId &&
  inp.savedOrder.operation == inp.operation &&
  inp.savedOrder.itemId == inp.itemId &&
  inp.savedOrder.specSha256 == inp.specSha256 &&
  inp.savedOrder.workId == inp.workId &&
  inp.savedOrder.submissionState == .admitted

def decideResultAndAck (inp : ResultAckInput) : ResultAckDecision :=
  if inp.operation.item.isEmpty || inp.operation.assignment.isEmpty ||
      inp.receiptId.isEmpty || inp.itemId.isEmpty ||
      inp.workId.isEmpty || inp.resultId.isEmpty || inp.resultDigest.isEmpty then
    refuseResultAck "missing_result_identity" inp.ackInput.lastAckedSeq
  else
    match checkHolder inp.holder inp.activeHolder inp.nowEpochS with
    | .error code => refuseResultAck code inp.ackInput.lastAckedSeq
    | .ok () =>
        if !resultAckClaimEligible inp then
          refuseResultAck "holder_generation_stale" inp.ackInput.lastAckedSeq
        else if !receiptBound inp then
          refuseResultAck "receipt_binding_mismatch" inp.ackInput.lastAckedSeq
        else if !completionBindingValid inp then
          refuseResultAck "result_not_valid_and_bound" inp.ackInput.lastAckedSeq
        else
          let comp := decideCompletion inp.completionInput
          let ownProofSatisfied := comp.proofSatisfied
          match inp.existingResult with
          | none =>
              -- Save the receipt's reported terminal state with our independent proof fact.
              -- Their disagreement is data, not a reason to stall the return line.
              { saveResult := true
              , allowAck := false
              , idempotentAck := false
              , newLastAckedSeq := inp.ackInput.lastAckedSeq
              , terminalState := inp.endState.word
              , proofSatisfied := ownProofSatisfied
              , errorCode := ""
              }
          | some res =>
              if !resultIdentityMatches inp res then
                refuseResultAck "result_content_conflict" inp.ackInput.lastAckedSeq
              else
                let ackDec := decideDeliveryAck inp.ackInput
                if ackDec.acked then
                  { saveResult := false
                  , allowAck := true
                  , idempotentAck := ackDec.idempotent
                  , newLastAckedSeq := ackDec.newLastAckedSeq
                  , terminalState := inp.endState.word
                  -- Recovery returns the immutable proof fact stored with the result,
                  -- not a newer/transient observation of external systems.
                  , proofSatisfied := res.proofSatisfied
                  , errorCode := ""
                  }
                else
                  refuseResultAck ackDec.errorCode inp.ackInput.lastAckedSeq

/-- A granted claim implies that the item has no active operation other than the granted key. -/
theorem granted_claim_has_no_other_active_operation (inp : ClaimInput)
    (hgrant : (decideClaim inp).granted = true) (f : RequiredItemFacts) (op : OperationFact)
    (hf : f ∈ inp.completionFacts) (hitem : f.stableId = inp.itemId)
    (hop : op ∈ f.operationResults) (hactive : op.state = .active) :
    op.key = inp.operation := by
  unfold decideClaim at hgrant
  by_cases hother : claimHasOtherActiveOperation inp = true
  · simp [hother, refuseClaim] at hgrant
  · have hsafety : ∀ f ∈ inp.completionFacts, f.stableId = inp.itemId →
        ∀ op ∈ f.operationResults, op.state = .active → op.key = inp.operation := by
      simpa [claimHasOtherActiveOperation] using hother
    exact hsafety f hf hitem op hop hactive

-- ---- 4. Ordered source events ----

structure AppliedStreamEvent where
  sequence : Nat
  contentDigest : String
  storedAnswer : String
  deriving DecidableEq, Repr

inductive EventDecisionClass where
  | applied
  | storedAnswer
  | waiting
  | refused
  deriving DecidableEq, Repr

structure EventDecision where
  decision : EventDecisionClass
  errorCode : String
  lastApplied : Nat
  nextSequence : Nat
  storedAnswer : String
  appliedEvents : List AppliedStreamEvent
  waitingEvents : List AppliedStreamEvent
  deriving DecidableEq, Repr

private def readyEvents (next : Nat) (waiting : List AppliedStreamEvent)
    (applied : List AppliedStreamEvent) : Nat → List AppliedStreamEvent × List AppliedStreamEvent
  | 0 => (applied.reverse, waiting)
  | fuel + 1 =>
      match waiting.find? (fun e => e.sequence == next) with
      | none => (applied.reverse, waiting)
      | some e =>
          readyEvents (next + 1) (waiting.filter (fun w => w.sequence != next))
            (e :: applied) fuel

/-- The single ordering rule for one exact initiative/source stream.  Waiting content is
    retained until its predecessor arrives; the kernel never supplies a substitute event or
    answer.  `streamKey` is enforced by the typed journal boundary, not folded across streams. -/
def decideOrderedEvent (lastApplied : Nat) (sequence : Nat) (contentDigest : String)
    (known : List AppliedStreamEvent) (waiting : List AppliedStreamEvent := [])
    (incomingAnswer : String := "") : EventDecision :=
  if sequence <= lastApplied then
    match known.find? (fun e => e.sequence == sequence) with
    | none => { decision := .refused, errorCode := "event_not_found", lastApplied,
                nextSequence := lastApplied + 1, storedAnswer := "", appliedEvents := [],
                waitingEvents := waiting }
    | some e =>
        if e.contentDigest == contentDigest then
          { decision := .storedAnswer, errorCode := "", lastApplied,
            nextSequence := lastApplied + 1, storedAnswer := e.storedAnswer,
            appliedEvents := [], waitingEvents := waiting }
        else
          { decision := .refused, errorCode := "event_conflict", lastApplied,
            nextSequence := lastApplied + 1, storedAnswer := "", appliedEvents := [],
            waitingEvents := waiting }
  else
    match waiting.find? (fun e => e.sequence == sequence) with
    | some e =>
        if e.contentDigest == contentDigest then
          { decision := .waiting, errorCode := "event_gap", lastApplied,
            nextSequence := lastApplied + 1, storedAnswer := e.storedAnswer,
            appliedEvents := [], waitingEvents := waiting }
        else
          { decision := .refused, errorCode := "event_conflict", lastApplied,
            nextSequence := lastApplied + 1, storedAnswer := "", appliedEvents := [],
            waitingEvents := waiting }
    | none =>
        let incoming : AppliedStreamEvent := {
          sequence := sequence, contentDigest := contentDigest, storedAnswer := incomingAnswer
        }
        if sequence == lastApplied + 1 then
          let (applied, remaining) := readyEvents (sequence + 1) waiting [incoming] waiting.length
          let released := applied
          { decision := .applied, errorCode := "", lastApplied := lastApplied + applied.length,
            nextSequence := lastApplied + applied.length + 1, storedAnswer := incomingAnswer,
            appliedEvents := released, waitingEvents := remaining }
        else
          let held := incoming :: waiting
          { decision := .waiting, errorCode := "event_gap", lastApplied,
            nextSequence := lastApplied + 1, storedAnswer := incomingAnswer,
            appliedEvents := [], waitingEvents := held }

/-- The cursor advances by exactly one and a gap cannot be invented. -/
theorem ordered_event_never_skips (last sequence : Nat) (digest : String) (known : List AppliedStreamEvent)
    (h : sequence > last + 1) :
    (decideOrderedEvent last sequence digest known).decision = .waiting ∧
    (decideOrderedEvent last sequence digest known).lastApplied = last ∧
    (decideOrderedEvent last sequence digest known).nextSequence = last + 1 := by
  unfold decideOrderedEvent
  simp [Nat.not_le_of_gt (Nat.lt_trans (Nat.lt_succ_self last) h), Nat.ne_of_gt h]

example : (decideOrderedEvent 3 5 "choice" []).decision = .waiting := by rfl
example : (decideOrderedEvent 4 5 "choice" []).decision = .applied := by rfl
example : (decideOrderedEvent 3 4 "withdraw" []
    [{ sequence := 5, contentDigest := "choice", storedAnswer := "no_order" }] "no_order").lastApplied =
      5 := by rfl
example : (decideOrderedEvent 3 3 "different"
    [{ sequence := 3, contentDigest := "original", storedAnswer := "refused" }]).errorCode =
    "event_conflict" := by rfl

-- ---- 5. Open Duties Close by Duty Id ----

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
  operation : OperationKey
  status : DutyStatus
  deriving DecidableEq, Repr

/-- Closing one duty closes that duty only; the operation id is not custody over sibling duties. -/
def survivingOpenDuties (duties : List Duty) (closedDutyIds : List String) : List Duty :=
  duties.filter (fun d => d.status == .openDuty && !(closedDutyIds.contains d.dutyId))

end GovernanceStep
