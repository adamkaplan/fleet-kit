import Lean.Data.Json
import GenericExecKernel
import MandateGovernance
import GovernanceGraph
import GovernanceCompletion
import GovernanceStep
import GovernanceProofs
import CaretakerGovernance

/-! Native newline-delimited JSON-RPC 2.0 server for `fleet-generic-exec-kernel`.
    Protocol-compatible with `fleetkit/core/kernel_client.py` (`KernelClient`):
      - `kernel.hello`
      - `kernel.shutdown`
      - `exec.admit`
      - `exec.admission_step`
      - `exec.evaluate_completion`
      - `exec.delivery_ack`
    Also supports `--version` and `--replay <vectors.json>`. -/

open Lean GenericExecKernel MandateGovernance GovernanceGraph GovernanceCompletion GovernanceStep VbmWork CaretakerGovernance

private def okResp (id : Json) (r : Json) : Json :=
  Json.mkObj [("jsonrpc", Json.str "2.0"), ("id", id), ("result", r)]

private def errResp (id : Json) (code : Int) (msg : String) (data : Option String := none) : Json :=
  let base : List (String × Json) := [("code", Json.num code), ("message", Json.str msg)]
  let e := match data with
    | some d => Json.mkObj (base ++ [("data", Json.str d)])
    | none => Json.mkObj base
  Json.mkObj [("jsonrpc", Json.str "2.0"), ("id", id), ("error", e)]

private def helloJson : Json :=
  Json.mkObj [
    ("kernel", Json.str "fleet-generic-exec-kernel"),
    ("version", Json.str "0.1.0"),
    ("lean", Json.str Lean.versionString),
    ("methods", Json.arr #[
      Json.str "exec.admit",
      Json.str "exec.admission_step",
      Json.str "exec.evaluate_completion",
      Json.str "exec.delivery_ack",
      Json.str "exec.supervisor_register",
      Json.str "exec.cancel_step",
      Json.str "exec.cancel_merge",
      Json.str "exec.observe_state",
      Json.str "exec.poll_obligation",
      Json.str "exec.artifact_read_auth",
      Json.str "exec.format_summary",
      Json.str "exec.commission_check",
      Json.str "exec.mandate_commission_check",
      Json.str "exec.mandate_running_action",
      Json.str "exec.owed_duty_step",
      Json.str "exec.bounded_wait_step",
      Json.str "exec.caretaker_health_step",
      Json.str "exec.caretaker_scoped_health_step",
      Json.str "exec.caretaker_launch_step",
      Json.str "exec.caretaker_lifecycle_step",
      Json.str "exec.caretaker_replacement_step",
      Json.str "exec.caretaker_generation_fence",
      Json.str "exec.caretaker_environment_isolation",
      Json.str "exec.initiative_progress_step",
      Json.str "exec.visible_duty_step",
      Json.str "exec.running_plan_step",
      Json.str "gov.validate_graph",
      Json.str "gov.ready_and_choose",
      Json.str "gov.step_claim",
      Json.str "gov.step_dispatch",
      Json.str "gov.result_terminal",
      Json.str "gov.step_result_ack",
      Json.str "gov.step_duties",
      Json.str "gov.step_event",
      Json.str "gov.step_settle",
      Json.str "gov.step_retry",
      Json.str "gov.step_disposition",
      Json.str "gov.step_block",
      Json.str "gov.step_ready",
      Json.str "gov.step_results",
      Json.str "gov.step_order_base"
    ])
  ]

private def parseOrigin : String -> Except String Origin
  | "direct" => pure .direct
  | "delegated" => pure .delegated
  | other => throw s!"invalid origin: {other}"

private def parseEffectClass : String -> Except String EffectClass
  | "read_only" => pure .readOnly
  | "artifact_only" => pure .artifactOnly
  | "workspace_write" => pure .workspaceWrite
  | "land_gated" => pure .landGated
  | other => throw s!"invalid effect_class: {other}"

private def parseRepoAccess : String -> Except String RepoAccess
  | "read" => pure .read
  | "write" => pure .write
  | other => throw s!"invalid repo_access: {other}"

private def parseLandingPolicy : String -> Except String LandingPolicy
  | "none" => pure .none
  | "verify_only" => pure .verifyOnly
  | "branch_gated" => pure .branchGated
  | "main_gated" => pure .mainGated
  | other => throw s!"invalid landing_policy: {other}"

private def parsePreviewAccess : String -> Except String PreviewAccess
  | "none" => pure .none
  | "read" => pure .read
  | other => throw s!"invalid preview_access: {other}"

private def parseEgressProfile : String -> Except String EgressProfile
  | "read_only" => pure .readOnly
  | "standard" => pure .standard
  | other => throw s!"invalid egress_profile: {other}"

private def parseGithubApiAccess : String -> Except String GithubApiAccess
  | "none" => pure .none
  | "read" => pure .read
  | "write" => pure .write
  | other => throw s!"invalid github_api_access: {other}"

private def parseOptionalGithubApiAccess (j : Json) (field : String) : Except String GithubApiAccess := do
  match j.getObjVal? field with
  | .error _ => pure .none
  | .ok val =>
      let s ← val.getStr?
      parseGithubApiAccess s

private def parseProofRequirement : String -> Except String ProofRequirement
  | "turn_evidence" => pure .turnEvidence
  | "verify_verdict" => pure .verifyVerdict
  | "landed_commit" => pure .landedCommit
  | other => throw s!"invalid proof_requirement: {other}"

private def parseParentState : String -> Except String ParentState
  | "admitted" => pure .admitted
  | "running" => pure .running
  | "cancelling" => pure .cancelling
  | "indeterminate" => pure .indeterminate
  | "done" => pure .done
  | "failed" => pure .failed
  | "cancelled" => pure .cancelled
  | other => throw s!"invalid parent_state: {other}"

private def parseSubmissionState : String -> Except String SubmissionState
  | "not_submitted" => pure .notSubmitted
  | "transport_queued" => pure .transportQueued
  | "admitted" => pure .admitted
  | "indeterminate" => pure .indeterminate
  | "rejected" => pure .rejected
  | other => throw s!"invalid submission_state: {other}"

private def submissionStateStr : SubmissionState -> String
  | .notSubmitted => "not_submitted"
  | .transportQueued => "transport_queued"
  | .admitted => "admitted"
  | .indeterminate => "indeterminate"
  | .rejected => "rejected"

private def parseTurnClassification : String -> Except String TurnClassification
  | "consumed_with_output" => pure .consumedWithOutput
  | "consumed_valid_noop" => pure .consumedValidNoop
  | "failed_after_consumption" => pure .failedAfterConsumption
  | "failed_execution" => pure .failedExecution
  | "unknown_outcome" => pure .unknownOutcome
  | other => throw s!"invalid classification: {other}"

private def parseStrList (j : Json) (field : String) : Except String (List String) := do
  match j.getObjVal? field with
  | .ok (.arr xs) =>
      xs.toList.mapM (fun x => x.getStr?)
  | .error _ => pure []
  | _ => throw s!"{field} must be a string array"

private def parseChildCeilingValue (cc : Json) : Except String ChildCeiling := do
  let ldests ← parseStrList cc "allowed_landing_destinations"
  pure {
    effectClass := ← parseEffectClass (← cc.getObjValAs? String "effect_class")
    repoAccess := ← parseRepoAccess (← cc.getObjValAs? String "repo_access")
    landingPolicy := ← parseLandingPolicy (← cc.getObjValAs? String "landing_policy")
    landingDestinations := ldests
    previewAccess := ← parsePreviewAccess (← cc.getObjValAs? String "preview_access")
    egressProfile := ← parseEgressProfile (← cc.getObjValAs? String "egress_profile")
    githubApiAccess := ← parseOptionalGithubApiAccess cc "github_api_access"
  }

private def handleAdmit (p : Json) : Except String Json := do
  let schema ← p.getObjValAs? String "schema"
  let hasUnknownOrOriginField := (p.getObjValAs? Bool "has_unknown_or_origin_field").toOption.getD false
  let operationId ← p.getObjValAs? String "operation_id"
  let idempotencyKey ← p.getObjValAs? String "idempotency_key"
  let clientLabel := (p.getObjValAs? String "client_label").toOption.getD ""
  let repo ← p.getObjValAs? String "repo"
  let ref ← p.getObjValAs? String "ref"
  let branch := (p.getObjValAs? String "branch").toOption.getD ""
  let landingDestination := (p.getObjValAs? String "landing_destination").toOption.getD ""
  let briefSha256 ← p.getObjValAs? String "brief_sha256"
  let briefBytes ← p.getObjValAs? Nat "brief_bytes"
  let briefDigestMatches ← p.getObjValAs? Bool "brief_digest_matches"
  let effectClass ← parseEffectClass (← p.getObjValAs? String "effect_class")
  let repoAccess ← parseRepoAccess (← p.getObjValAs? String "repo_access")
  let landingPolicy ← parseLandingPolicy (← p.getObjValAs? String "landing_policy")
  let previewAccess ← parsePreviewAccess (← p.getObjValAs? String "preview_access")
  let egressProfile ← parseEgressProfile (← p.getObjValAs? String "egress_profile")
  let githubApiAccess ← parseOptionalGithubApiAccess p "github_api_access"
  let delegationAllowed ← p.getObjValAs? Bool "delegation_allowed"
  let delegationMaxDepth ← p.getObjValAs? Nat "delegation_max_depth"
  let delegationMaxChildren ← p.getObjValAs? Nat "delegation_max_children"
  let hasChildCeiling ← match p.getObjVal? "has_child_ceiling" with
    | .error _ =>
        match p.getObjVal? "child_ceiling" with
        | .ok _ => throw "child_ceiling present without has_child_ceiling=true"
        | .error _ => pure false
    | .ok (.bool b) =>
        if !b then
          match p.getObjVal? "child_ceiling" with
          | .ok _ => throw "child_ceiling present with has_child_ceiling=false"
          | .error _ => pure false
        else
          pure true
    | .ok _ => throw "has_child_ceiling must be a boolean"
  let childCeiling : ChildCeiling ←
    if !hasChildCeiling then
      pure defaultChildCeiling
    else
      parseChildCeilingValue (← p.getObjVal? "child_ceiling")
  let deadlineEpochS ← p.getObjValAs? Nat "deadline_epoch_s"
  let timeoutSeconds ← p.getObjValAs? Nat "timeout_seconds"
  let maxSeats ← p.getObjValAs? Nat "max_seats"
  let maxBriefBytes ← p.getObjValAs? Nat "max_brief_bytes"
  let proofRequirement ← parseProofRequirement (← p.getObjValAs? String "proof_requirement")
  let supervisorHintTarget := (p.getObjValAs? String "supervisor_hint_target").toOption.getD ""
  let origin ← parseOrigin (← p.getObjValAs? String "origin")
  let callerId := (p.getObjValAs? String "caller_id").toOption.getD ""
  let owner ← p.getObjValAs? String "owner"
  let parentWorkId := (p.getObjValAs? String "parent_work_id").toOption.getD ""
  let parentState ← parseParentState ((p.getObjValAs? String "parent_state").toOption.getD "running")
  let allowedSupervisors ← parseStrList p "allowed_supervisors"
  let allowedRepos ← parseStrList p "allowed_repos"
  let allowedLandingDestinations ← parseStrList p "allowed_landing_destinations"
  let c ← p.getObjVal? "ceiling"
  let ceiling : GrantCeiling := {
    effectClass := ← parseEffectClass (← c.getObjValAs? String "effect_class")
    repoAccess := ← parseRepoAccess (← c.getObjValAs? String "repo_access")
    landingPolicy := ← parseLandingPolicy (← c.getObjValAs? String "landing_policy")
    previewAccess := ← parsePreviewAccess (← c.getObjValAs? String "preview_access")
    egressProfile := ← parseEgressProfile (← c.getObjValAs? String "egress_profile")
    githubApiAccess := ← parseOptionalGithubApiAccess c "github_api_access"
    delegationAllowed := ← c.getObjValAs? Bool "delegation_allowed"
    remainingDepth := ← c.getObjValAs? Nat "remaining_depth"
    remainingChildren := ← c.getObjValAs? Nat "remaining_children"
    minProofRequirement := ← parseProofRequirement (← c.getObjValAs? String "min_proof_requirement")
    deadlineEpochS := ← c.getObjValAs? Nat "deadline_epoch_s"
    remainingTimeoutSeconds := ← c.getObjValAs? Nat "remaining_timeout_seconds"
    remainingSeats := ← c.getObjValAs? Nat "remaining_seats"
    maxInflight := ← c.getObjValAs? Nat "max_inflight"
    currentInflight := ← c.getObjValAs? Nat "current_inflight"
    maxBriefBytes := ← c.getObjValAs? Nat "max_brief_bytes"
  }
  let nowEpochS ← p.getObjValAs? Nat "now_epoch_s"
  let dec := decideAdmit {
    schema, hasUnknownOrOriginField, operationId, idempotencyKey, clientLabel,
    repo, ref, branch, landingDestination, briefSha256, briefBytes, briefDigestMatches,
    effectClass, repoAccess, landingPolicy, previewAccess, egressProfile, githubApiAccess,
    delegationAllowed, delegationMaxDepth, delegationMaxChildren,
    hasChildCeiling, childCeiling,
    deadlineEpochS, timeoutSeconds, maxSeats, maxBriefBytes,
    proofRequirement, supervisorHintTarget,
    origin, callerId, owner, parentWorkId, parentState,
    allowedSupervisors, allowedRepos, allowedLandingDestinations, ceiling, nowEpochS
  }
  match dec with
  | .admit dk =>
      pure (Json.mkObj [("decision", Json.str "admit"), ("domain_key", Json.str dk), ("error_code", Json.str "")])
  | .reject code =>
      pure (Json.mkObj [("decision", Json.str "reject"), ("domain_key", Json.str ""), ("error_code", Json.str code)])

private def handleAdmissionStep (p : Json) : Except String Json := do
  let state ← parseSubmissionState (← p.getObjValAs? String "state")
  let storedSpecSha256 := (p.getObjValAs? String "stored_spec_sha256").toOption.getD ""
  let storedWorkId := (p.getObjValAs? String "stored_work_id").toOption.getD ""
  let evName ← p.getObjValAs? String "event"
  let event : AdmissionEvent ← match evName with
    | "queue_enqueued" => pure .queueEnqueued
    | "durable_admitted" => pure (.durableAdmitted (← p.getObjValAs? String "work_id"))
    | "durable_rejected" => pure (.durableRejected ((p.getObjValAs? String "error_code").toOption.getD ""))
    | "local_pre_send_rejected" => pure (.localPreSendRejected ((p.getObjValAs? String "error_code").toOption.getD ""))
    | "retryable_rejected" => pure (.retryableRejected ((p.getObjValAs? String "error_code").toOption.getD ""))
    | "reply_lost" => pure .replyLost
    | "submit_retry" => pure (.submitRetry (← p.getObjValAs? String "incoming_spec_sha256"))
    | "lookup_confirmed" =>
        pure (.lookupConfirmed (← p.getObjValAs? String "work_id") (← p.getObjValAs? String "found_spec_sha256"))
    | "lookup_absent_or_unknown" => pure .lookupAbsentOrUnknown
    | "stored_observation" =>
        pure (.storedObservation
          (← p.getObjValAs? String "expected_idempotency_key")
          ((p.getObjValAs? String "stored_error_code").toOption.getD "")
          ((p.getObjValAs? String "lookup_status").toOption.getD "not_requested")
          ((p.getObjValAs? String "lookup_idempotency_key").toOption.getD "")
          ((p.getObjValAs? String "work_id").toOption.getD "")
          ((p.getObjValAs? String "found_spec_sha256").toOption.getD "")
          ((p.getObjValAs? String "lookup_error_code").toOption.getD ""))
    | other => throw s!"invalid event: {other}"
  let dec := decideAdmissionStep { state, storedSpecSha256, storedWorkId, event }
  pure (Json.mkObj [
    ("next_state", Json.str (submissionStateStr dec.nextState)),
    ("action", Json.str dec.action),
    ("error_code", Json.str dec.errorCode),
    ("work_id", Json.str dec.workId),
    ("allow_new_execution", Json.bool dec.allowNewExecution)
  ])

private def handleCompletion (p : Json) : Except String Json := do
  let proofRequirement ← parseProofRequirement (← p.getObjValAs? String "proof_requirement")
  let requireTaskOutput := (p.getObjValAs? Bool "require_task_output").toOption.getD true
  let classification ← parseTurnClassification (← p.getObjValAs? String "classification")
  let exitCode ← p.getObjValAs? Nat "exit_code"
  let bindingValid ← p.getObjValAs? Bool "binding_valid"
  let evidenceSha256Valid ← p.getObjValAs? Bool "evidence_sha256_valid"
  let freshArtifactCount ← p.getObjValAs? Nat "fresh_artifact_count"
  let noopReasonNonEmpty := (p.getObjValAs? Bool "noop_reason_non_empty").toOption.getD false
  let verdictVerified := (p.getObjValAs? Bool "verdict_verified").toOption.getD false
  let landedVerified := (p.getObjValAs? Bool "landed_verified").toOption.getD false
  let landingDestExact := (p.getObjValAs? Bool "landing_dest_exact").toOption.getD false
  let resolvedRevNonEmpty := (p.getObjValAs? Bool "resolved_rev_non_empty").toOption.getD false
  let workCancellingOrCancelled := (p.getObjValAs? Bool "work_cancelling_or_cancelled").toOption.getD false
  let dec := decideCompletion {
    proofRequirement, requireTaskOutput, classification, exitCode,
    bindingValid, evidenceSha256Valid, freshArtifactCount, noopReasonNonEmpty,
    verdictVerified, landedVerified, landingDestExact, resolvedRevNonEmpty,
    workCancellingOrCancelled
  }
  pure (Json.mkObj [
    ("terminal_state", Json.str dec.terminalState),
    ("proof_satisfied", Json.bool dec.proofSatisfied),
    ("consumed", Json.bool dec.consumed),
    ("publish_artifacts", Json.bool dec.publishArtifacts),
    ("error_code", Json.str dec.errorCode)
  ])

private def handleDeliveryAck (p : Json) : Except String Json := do
  let receiptSupervisor ← p.getObjValAs? String "receipt_supervisor"
  let receiptSupervisorGen ← p.getObjValAs? Nat "receipt_supervisor_gen"
  let activeSupervisorGen ← p.getObjValAs? Nat "active_supervisor_gen"
  let receiptSeq ← p.getObjValAs? Nat "receipt_seq"
  let receiptResultId := (p.getObjValAs? String "receipt_result_id").toOption.getD ""
  let receiptWorkId := (p.getObjValAs? String "receipt_work_id").toOption.getD ""
  let lastAckedSeq ← p.getObjValAs? Nat "last_acked_seq"
  let committedResultId := (p.getObjValAs? String "committed_result_id").toOption.getD ""
  let committedWorkId := (p.getObjValAs? String "committed_work_id").toOption.getD ""
  let committedDisposition := (p.getObjValAs? String "committed_disposition").toOption.getD ""
  let evName ← p.getObjValAs? String "event"
  let event : AckEvent ← match evName with
    | "transport_wake" => pure .transportWake
    | "supervisor_ack" =>
        pure (.supervisorAck
          (← p.getObjValAs? String "ack_supervisor")
          (← p.getObjValAs? Nat "ack_gen")
          (← p.getObjValAs? Nat "ack_seq")
          (← p.getObjValAs? String "ack_result_id")
          (← p.getObjValAs? String "ack_work_id")
          (← p.getObjValAs? String "disposition"))
    | other => throw s!"invalid event: {other}"
  let dec := decideDeliveryAck {
    receiptSupervisor, receiptSupervisorGen, activeSupervisorGen,
    receiptSeq, receiptResultId, receiptWorkId, lastAckedSeq,
    committedResultId, committedWorkId, committedDisposition, event
  }
  pure (Json.mkObj [
    ("acked", Json.bool dec.acked),
    ("idempotent", Json.bool dec.idempotent),
    ("new_last_acked_seq", Json.num dec.newLastAckedSeq),
    ("error_code", Json.str dec.errorCode)
  ])

private def handleSupervisorRegister (p : Json) : Except String Json := do
  let requesterAuthorized ← p.getObjValAs? Bool "requester_authorized"
  let hasExisting ← p.getObjValAs? Bool "has_existing"
  let currentGen ← p.getObjValAs? Nat "current_gen"
  let currentRegistrationId := (p.getObjValAs? String "current_registration_id").toOption.getD ""
  let requestRegistrationId ← p.getObjValAs? String "request_registration_id"
  let isReplacedRegistrationId := (p.getObjValAs? Bool "is_replaced_registration_id").toOption.getD false
  let takeover := (p.getObjValAs? Bool "takeover").toOption.getD false
  let (hasExpectedGen, expectedGen) ← match p.getObjVal? "expected_generation" with
    | .error _ => pure (false, 0)
    | .ok .null => pure (false, 0)
    | .ok val =>
        let n ← val.getNat?
        pure (true, n)
  let dec := decideSupervisorRegister {
    requesterAuthorized, hasExisting, currentGen, currentRegistrationId,
    requestRegistrationId, isReplacedRegistrationId, takeover, hasExpectedGen, expectedGen
  }
  pure (Json.mkObj [
    ("decision", Json.str dec.decision),
    ("active_generation", Json.num dec.activeGeneration),
    ("new_registration_id", Json.str dec.newRegistrationId),
    ("error_code", Json.str dec.errorCode),
    ("takeover_applied", Json.bool dec.takeoverApplied)
  ])

private def parseCancelState : String -> Except String CancelState
  | "active" => pure .active
  | "cancelling" => pure .cancelling
  | "cancel_unknown" => pure .cancelUnknown
  | "cancelled" => pure .cancelled
  | "terminal_preserved" => pure .terminalPreserved
  | other => throw s!"invalid cancel_state: {other}"

private def cancelStateStr : CancelState -> String
  | .active => "active"
  | .cancelling => "cancelling"
  | .cancelUnknown => "cancel_unknown"
  | .cancelled => "cancelled"
  | .terminalPreserved => "terminal_preserved"

private def handleCancelMerge (p : Json) : Except String Json := do
  let current ← parseCancelState (← p.getObjValAs? String "current_state")
  let observed ← parseCancelState (← p.getObjValAs? String "observed_state")
  let staleMarker := (p.getObjValAs? String "stale_marker").toOption.getD ""
  let dec := decideCancelMerge { current, observed, staleMarker }
  pure (Json.mkObj [
    ("next_state", Json.str (cancelStateStr dec.nextState)),
    ("write_state", Json.bool dec.writeState),
    ("stale_marker", Json.str dec.staleMarker),
    ("write_stale_marker", Json.bool dec.writeStaleMarker),
    ("terminal", Json.bool dec.terminal)
  ])

private def handleCancelStep (p : Json) : Except String Json := do
  let state ← parseCancelState ((p.getObjValAs? String "state").toOption.getD "active")
  let evName ← p.getObjValAs? String "event"
  let event : CancelEvent ← match evName with
    | "cancel_reply_lost" => pure .cancelReplyLost
    | "cancel_rejected" => pure (.cancelRejected ((p.getObjValAs? String "error_code").toOption.getD ""))
    | "cancel_confirmed" =>
        pure (.cancelConfirmed
          (← p.getObjValAs? String "platform_state")
          ((p.getObjValAs? Bool "terminal_preserved").toOption.getD false))
    | "lookup_observed" =>
        pure (.lookupObserved
          (← p.getObjValAs? String "lookup_status")
          ((p.getObjValAs? String "platform_state").toOption.getD ""))
    | other => throw s!"invalid cancel event: {other}"
  let dec := decideCancelStep { state, event }
  pure (Json.mkObj [
    ("next_state", Json.str (cancelStateStr dec.nextState)),
    ("mark_record_cancelled", Json.bool dec.markRecordCancelled),
    ("allow_remove_record", Json.bool dec.allowRemoveRecord),
    ("label", Json.str dec.label),
    ("error_code", Json.str dec.errorCode)
  ])

private def handleObserveState (p : Json) : Except String Json := do
  let lookupStatus := (p.getObjValAs? String "lookup_status").toOption.getD "pending_or_unknown"
  let platformState := (p.getObjValAs? String "platform_state").toOption.getD ""
  let hasReceipt := (p.getObjValAs? Bool "has_receipt").toOption.getD false
  let receiptTerminalState := (p.getObjValAs? String "receipt_terminal_state").toOption.getD ""
  let receiptProofSatisfied := (p.getObjValAs? Bool "receipt_proof_satisfied").toOption.getD false
  let dec := decideObserveState {
    lookupStatus, platformState, hasReceipt, receiptTerminalState, receiptProofSatisfied
  }
  pure (Json.mkObj [
    ("status_word", Json.str dec.statusWord),
    ("is_terminal", Json.bool dec.isTerminal)
  ])

private def handlePollObligation (p : Json) : Except String Json := do
  let objectiveRegistered ← p.getObjValAs? Bool "objective_registered"
  let codingResultAcked ← p.getObjValAs? Bool "coding_result_acked"
  let objectiveResultAcked ← p.getObjValAs? Bool "objective_result_acked"
  let objectiveResultLinked ← p.getObjValAs? Bool "objective_result_linked"
  let objectiveOutcomeRaw ← p.getObjValAs? String "objective_outcome"
  let objectiveOutcome ← match objectiveOutcomeRaw with
    | "" => pure PollObjectiveOutcome.unknown
    | "met" => pure PollObjectiveOutcome.met
    | "missed" => pure PollObjectiveOutcome.missed
    | "could_not_run" => pure PollObjectiveOutcome.couldNotRun
    | "not_needed" => pure PollObjectiveOutcome.notNeeded
    | _ => throw "invalid objective_outcome"
  let expectedLandedSha ← p.getObjValAs? String "expected_landed_sha"
  let observedLandedSha ← p.getObjValAs? String "observed_landed_sha"
  let parentDidNotLand ← p.getObjValAs? Bool "parent_did_not_land"
  let admissionRejected ← p.getObjValAs? Bool "admission_rejected"
  let codingCancelled ← p.getObjValAs? Bool "coding_cancelled"
  let dec := decidePollObligation {
    objectiveRegistered, codingResultAcked, objectiveResultAcked,
    objectiveResultLinked, objectiveOutcome, expectedLandedSha,
    observedLandedSha, parentDidNotLand, admissionRejected, codingCancelled
  }
  pure (Json.mkObj [
    ("keep_polling", Json.bool dec.keepPolling),
    ("disposition", Json.str dec.disposition)
  ])

private def handleArtifactReadAuth (p : Json) : Except String Json := do
  let workExists ← p.getObjValAs? Bool "work_exists"
  let artifactListed ← p.getObjValAs? Bool "artifact_listed"
  let ownerMatch ← p.getObjValAs? Bool "owner_match"
  let isSubmitter := (p.getObjValAs? Bool "is_submitter").toOption.getD false
  let isAncestorSubmitter := (p.getObjValAs? Bool "is_ancestor_submitter").toOption.getD false
  let isBoundSupervisor := (p.getObjValAs? Bool "is_bound_supervisor").toOption.getD false
  let dec := decideArtifactReadAuth {
    workExists, artifactListed, ownerMatch, isSubmitter, isAncestorSubmitter, isBoundSupervisor
  }
  pure (Json.mkObj [
    ("allowed", Json.bool dec.allowed),
    ("error_code", Json.str dec.errorCode)
  ])

private def handleFormatSummary (p : Json) : Except String Json := do
  let hasAnswer := (p.getObjValAs? Bool "has_answer").toOption.getD false
  let verified := (p.getObjValAs? Bool "verified").toOption.getD false
  let rawSummary := (p.getObjValAs? String "raw_summary").toOption.getD ""
  let maxChars := (p.getObjValAs? Nat "max_chars").toOption.getD 1000
  let dec := decideSummary { hasAnswer, verified, rawSummary, maxChars }
  pure (Json.mkObj [
    ("summary", Json.str dec.summary),
    ("truncated", Json.bool dec.truncated)
  ])

private def parseDeliverableKind : String -> Except String DeliverableKind
  | "report" => pure .report
  | "required_landed_code" => pure .requiredLandedCode
  | other => throw s!"invalid deliverable_kind: {other}"

private def parseAssessmentVerdict : String -> Except String AssessmentVerdict
  | "pass" => pure .pass
  | "fail" => pure .fail
  | other => throw s!"invalid assessment_verdict: {other}"

private def handleCommissionCheck (p : Json) : Except String Json := do
  let authenticatedPrincipalId ← p.getObjValAs? String "authenticated_principal_id"
  let approverId ← p.getObjValAs? String "approver_id"
  let authorId ← p.getObjValAs? String "author_id"
  let assessorId ← p.getObjValAs? String "assessor_id"
  let approvalId ← p.getObjValAs? String "approval_id"
  let assessmentId ← p.getObjValAs? String "assessment_id"
  let approvedAssessmentId ← p.getObjValAs? String "approved_assessment_id"
  let approvalRevoked ← p.getObjValAs? Bool "approval_revoked"
  let approvalExpiresEpochS ← p.getObjValAs? Nat "approval_expires_epoch_s"
  let nowEpochS ← p.getObjValAs? Nat "now_epoch_s"
  let assessmentVerdict ← parseAssessmentVerdict (← p.getObjValAs? String "assessment_verdict")
  let requestedDeliverableRev ← p.getObjValAs? String "requested_deliverable_rev"
  let approvedDeliverableRev ← p.getObjValAs? String "approved_deliverable_rev"
  let assessedDeliverableRev ← p.getObjValAs? String "assessed_deliverable_rev"
  let requestedPlanRev ← p.getObjValAs? String "requested_plan_rev"
  let approvedPlanRev ← p.getObjValAs? String "approved_plan_rev"
  let assessedPlanRev ← p.getObjValAs? String "assessed_plan_rev"
  let requestedCriteriaRev ← p.getObjValAs? String "requested_criteria_rev"
  let approvedCriteriaRev ← p.getObjValAs? String "approved_criteria_rev"
  let assessedCriteriaRev ← p.getObjValAs? String "assessed_criteria_rev"
  let deliverableKind ← parseDeliverableKind (← p.getObjValAs? String "deliverable_kind")
  let repoLandingAvailable ← p.getObjValAs? Bool "repo_landing_available"
  let effectClass ← parseEffectClass (← p.getObjValAs? String "effect_class")
  let repoAccess ← parseRepoAccess (← p.getObjValAs? String "repo_access")
  let landingPolicy ← parseLandingPolicy (← p.getObjValAs? String "landing_policy")
  let proofRequirement ← parseProofRequirement (← p.getObjValAs? String "proof_requirement")
  let delegationEnabled ← p.getObjValAs? Bool "delegation_enabled"
  let delegationSupported ← p.getObjValAs? Bool "delegation_supported"
  let selectedBranch := (p.getObjValAs? String "selected_branch").toOption.getD ""
  let selectedLandingDestination := (p.getObjValAs? String "selected_landing_destination").toOption.getD ""
  let dec := decideCommissionCheck {
    authenticatedPrincipalId, approverId, authorId, assessorId,
    approvalId, assessmentId, approvedAssessmentId,
    approvalRevoked, approvalExpiresEpochS, nowEpochS, assessmentVerdict,
    requestedDeliverableRev, approvedDeliverableRev, assessedDeliverableRev,
    requestedPlanRev, approvedPlanRev, assessedPlanRev,
    requestedCriteriaRev, approvedCriteriaRev, assessedCriteriaRev,
    deliverableKind, repoLandingAvailable,
    effectClass, repoAccess, landingPolicy, proofRequirement,
    delegationEnabled, delegationSupported,
    selectedBranch, selectedLandingDestination
  }
  pure (Json.mkObj [
    ("eligible", Json.bool dec.eligible),
    ("error_code", Json.str dec.errorCode)
  ])

private def parseMandateLookupState : String -> Except String MandateLookupState
  | "absent" => pure .absent
  | "unreadable" => pure .unreadable
  | "present" => pure .present
  | other => throw s!"invalid mandate_lookup: {other}"

private def parseMandateGrantCeiling (j : Json) : Except String GrantCeiling := do
  let effectClass ← parseEffectClass (← j.getObjValAs? String "effect_class")
  let repoAccess ← parseRepoAccess (← j.getObjValAs? String "repo_access")
  let landingPolicy ← parseLandingPolicy (← j.getObjValAs? String "landing_policy")
  let previewAccess := (j.getObjValAs? String "preview_access").toOption.bind (fun s => (parsePreviewAccess s).toOption) |>.getD .none
  let egressProfile := (j.getObjValAs? String "egress_profile").toOption.bind (fun s => (parseEgressProfile s).toOption) |>.getD .standard
  let githubApiAccess ← parseOptionalGithubApiAccess j "github_api_access"
  let delegationAllowed ← j.getObjValAs? Bool "delegation_allowed"
  let remainingDepth ← j.getObjValAs? Nat "remaining_depth"
  let remainingChildren ← j.getObjValAs? Nat "remaining_children"
  let minProofRequirement ← parseProofRequirement (← j.getObjValAs? String "min_proof_requirement")
  let deadlineEpochS ← j.getObjValAs? Nat "deadline_epoch_s"
  let remainingTimeoutSeconds ← j.getObjValAs? Nat "remaining_timeout_seconds"
  let remainingSeats ← j.getObjValAs? Nat "remaining_seats"
  let maxInflight := (j.getObjValAs? Nat "max_inflight").toOption.getD 1
  let currentInflight := (j.getObjValAs? Nat "current_inflight").toOption.getD 0
  let maxBriefBytes ← j.getObjValAs? Nat "max_brief_bytes"
  pure {
    effectClass, repoAccess, landingPolicy, previewAccess, egressProfile, githubApiAccess,
    delegationAllowed, remainingDepth, remainingChildren, minProofRequirement,
    deadlineEpochS, remainingTimeoutSeconds, remainingSeats, maxInflight, currentInflight, maxBriefBytes
  }

private def parseMandateRecord (j : Json) : Except String MandateRecord := do
  let mandateId ← j.getObjValAs? String "mandate_id"
  let grantVersion ← j.getObjValAs? Nat "grant_version"
  let principalId ← j.getObjValAs? String "principal_id"
  let tenantId ← j.getObjValAs? String "tenant_id"
  let environment ← j.getObjValAs? String "environment"
  let goalRev ← j.getObjValAs? String "goal_rev"
  let planRev := (j.getObjValAs? String "plan_rev").toOption.getD ""
  let criteriaRev ← j.getObjValAs? String "criteria_rev"
  let deliveryRev ← j.getObjValAs? String "delivery_rev"
  let mandateRepo := (j.getObjValAs? String "mandate_repo").toOption.getD ""
  let mandateIssue := (j.getObjValAs? Nat "mandate_issue").toOption.getD 0
  let sourceBodySha256 := (j.getObjValAs? String "source_body_sha256").toOption.getD ""
  let snapshotSha256 := (j.getObjValAs? String "snapshot_sha256").toOption.getD ""
  let childCeilingOpt := (j.getObjVal? "child_ceiling").toOption
  let hasChildCeiling := childCeilingOpt.isSome
  let childCeiling ←
    match childCeilingOpt with
    | some cc => parseChildCeilingValue cc
    | none => pure defaultChildCeiling
  let deliverableKind ← parseDeliverableKind (← j.getObjValAs? String "deliverable_kind")
  let grantedApproveActor ← j.getObjValAs? String "granted_approve_actor"
  let grantedCommissionActor ← j.getObjValAs? String "granted_commission_actor"
  let grantedChooseModeActor ← j.getObjValAs? String "granted_choose_mode_actor"
  let ceiling ← parseMandateGrantCeiling (← j.getObjVal? "ceiling")
  let allowedRepos ← parseStrList j "allowed_repos"
  let allowedSourceRefs ← parseStrList j "allowed_source_refs"
  let allowedLandingDestinations ← parseStrList j "allowed_landing_destinations"
  pure {
    mandateId, grantVersion, principalId, tenantId, environment,
    goalRev, planRev, criteriaRev, deliveryRev,
    mandateRepo, mandateIssue, sourceBodySha256, snapshotSha256,
    hasChildCeiling, childCeiling, deliverableKind,
    grantedApproveActor, grantedCommissionActor, grantedChooseModeActor,
    ceiling, allowedRepos, allowedSourceRefs, allowedLandingDestinations
  }

private def parseMandateEvent (j : Json) : Except String MandateEvent := do
  let kind ← j.getObjValAs? String "kind"
  match kind with
  | "issued" =>
      let rec ← parseMandateRecord (← j.getObjVal? "record")
      pure (.issued rec)
  | "withdrawn" =>
      let mid ← j.getObjValAs? String "mandate_id"
      let ver ← j.getObjValAs? Nat "grant_version"
      pure (.withdrawn mid ver)
  | other => throw s!"invalid mandate event kind: {other}"

private def parseMandateEvents (p : Json) : Except String (List MandateEvent) := do
  match p.getObjVal? "events" with
  | .ok (.arr xs) => xs.toList.mapM parseMandateEvent
  | .error _ => pure []
  | _ => throw "events must be an array"

private def parseCommissionCheckInput (p : Json) : Except String CommissionCheckInput := do
  let authenticatedPrincipalId ← p.getObjValAs? String "authenticated_principal_id"
  let approverId ← p.getObjValAs? String "approver_id"
  let authorId ← p.getObjValAs? String "author_id"
  let assessorId ← p.getObjValAs? String "assessor_id"
  let approvalId ← p.getObjValAs? String "approval_id"
  let assessmentId ← p.getObjValAs? String "assessment_id"
  let approvedAssessmentId ← p.getObjValAs? String "approved_assessment_id"
  let approvalRevoked ← p.getObjValAs? Bool "approval_revoked"
  let approvalExpiresEpochS ← p.getObjValAs? Nat "approval_expires_epoch_s"
  let nowEpochS ← p.getObjValAs? Nat "now_epoch_s"
  let assessmentVerdict ← parseAssessmentVerdict (← p.getObjValAs? String "assessment_verdict")
  let requestedDeliverableRev ← p.getObjValAs? String "requested_deliverable_rev"
  let approvedDeliverableRev ← p.getObjValAs? String "approved_deliverable_rev"
  let assessedDeliverableRev ← p.getObjValAs? String "assessed_deliverable_rev"
  let requestedPlanRev ← p.getObjValAs? String "requested_plan_rev"
  let approvedPlanRev ← p.getObjValAs? String "approved_plan_rev"
  let assessedPlanRev ← p.getObjValAs? String "assessed_plan_rev"
  let requestedCriteriaRev ← p.getObjValAs? String "requested_criteria_rev"
  let approvedCriteriaRev ← p.getObjValAs? String "approved_criteria_rev"
  let assessedCriteriaRev ← p.getObjValAs? String "assessed_criteria_rev"
  let deliverableKind ← parseDeliverableKind (← p.getObjValAs? String "deliverable_kind")
  let repoLandingAvailable ← p.getObjValAs? Bool "repo_landing_available"
  let effectClass ← parseEffectClass (← p.getObjValAs? String "effect_class")
  let repoAccess ← parseRepoAccess (← p.getObjValAs? String "repo_access")
  let landingPolicy ← parseLandingPolicy (← p.getObjValAs? String "landing_policy")
  let proofRequirement ← parseProofRequirement (← p.getObjValAs? String "proof_requirement")
  let delegationEnabled ← p.getObjValAs? Bool "delegation_enabled"
  let delegationSupported ← p.getObjValAs? Bool "delegation_supported"
  let selectedBranch := (p.getObjValAs? String "selected_branch").toOption.getD ""
  let selectedLandingDestination := (p.getObjValAs? String "selected_landing_destination").toOption.getD ""
  pure {
    authenticatedPrincipalId, approverId, authorId, assessorId,
    approvalId, assessmentId, approvedAssessmentId,
    approvalRevoked, approvalExpiresEpochS, nowEpochS, assessmentVerdict,
    requestedDeliverableRev, approvedDeliverableRev, assessedDeliverableRev,
    requestedPlanRev, approvedPlanRev, assessedPlanRev,
    requestedCriteriaRev, approvedCriteriaRev, assessedCriteriaRev,
    deliverableKind, repoLandingAvailable,
    effectClass, repoAccess, landingPolicy, proofRequirement,
    delegationEnabled, delegationSupported,
    selectedBranch, selectedLandingDestination
  }

private def handleMandateCommissionCheck (p : Json) : Except String Json := do
  let lookup ← parseMandateLookupState (← p.getObjValAs? String "lookup")
  let events ← parseMandateEvents p
  let mandateId ← p.getObjValAs? String "mandate_id"
  let grantVersion ← p.getObjValAs? Nat "grant_version"
  let commissionerId ← p.getObjValAs? String "commissioner_id"
  let modeChooserId ← p.getObjValAs? String "mode_chooser_id"
  let actionHeld ← p.getObjValAs? Bool "action_held"
  let requestedGoalRev ← p.getObjValAs? String "requested_goal_rev"
  let requestedSourceRepo := (p.getObjValAs? String "requested_source_repo").toOption.getD ""
  let requestedSourceIssue := (p.getObjValAs? Nat "requested_source_issue").toOption.getD 0
  let requestedSourceBodySha256 := (p.getObjValAs? String "requested_source_body_sha256").toOption.getD ""
  let requestedSnapshotSha256 := (p.getObjValAs? String "requested_snapshot_sha256").toOption.getD ""
  let requestedTenantId ← p.getObjValAs? String "requested_tenant_id"
  let requestedEnvironment ← p.getObjValAs? String "requested_environment"
  let requestedRepo ← p.getObjValAs? String "requested_repo"
  let requestedSourceRef ← p.getObjValAs? String "requested_source_ref"
  let requestedPreviewAccess ← match (p.getObjValAs? String "requested_preview_access").toOption with
    | some s => parsePreviewAccess s
    | none => pure .none
  let requestedEgressProfile ← match (p.getObjValAs? String "requested_egress_profile").toOption with
    | some s => parseEgressProfile s
    | none => pure .standard
  let requestedGithubApiAccess ← match (p.getObjValAs? String "requested_github_api_access").toOption with
    | some s => parseGithubApiAccess s
    | none => pure .none
  let requestedDeadlineEpochS ← p.getObjValAs? Nat "requested_deadline_epoch_s"
  let requestedTimeoutSeconds ← p.getObjValAs? Nat "requested_timeout_seconds"
  let requestedSeats ← p.getObjValAs? Nat "requested_seats"
  let requestedBriefBytes ← p.getObjValAs? Nat "requested_brief_bytes"
  let requestedDelegDepth ← p.getObjValAs? Nat "requested_deleg_depth"
  let requestedDelegChildren ← p.getObjValAs? Nat "requested_deleg_children"
  let childCeilingOpt := (p.getObjVal? "child_ceiling").toOption
  let hasChildCeiling := childCeilingOpt.isSome
  let childCeiling ←
    match childCeilingOpt with
    | some cc => parseChildCeilingValue cc
    | none => pure defaultChildCeiling
  let base ← parseCommissionCheckInput (← p.getObjVal? "base")
  let dec := decideMandateCommission {
    lookup, events, mandateId, grantVersion, commissionerId, modeChooserId, actionHeld,
    requestedGoalRev,
    requestedSourceRepo, requestedSourceIssue, requestedSourceBodySha256, requestedSnapshotSha256,
    requestedTenantId, requestedEnvironment, requestedRepo, requestedSourceRef,
    requestedPreviewAccess, requestedEgressProfile, requestedGithubApiAccess,
    requestedDeadlineEpochS, requestedTimeoutSeconds, requestedSeats, requestedBriefBytes,
    requestedDelegDepth, requestedDelegChildren, hasChildCeiling, childCeiling, base
  }
  pure (Json.mkObj [
    ("eligible", Json.bool dec.eligible),
    ("mandate_id", Json.str dec.mandateId),
    ("grant_version", Json.num dec.grantVersion),
    ("error_code", Json.str dec.errorCode)
  ])

private def handleMandateRunningAction (p : Json) : Except String Json := do
  let lookup ← parseMandateLookupState (← p.getObjValAs? String "lookup")
  let events ← parseMandateEvents p
  let mandateId ← p.getObjValAs? String "mandate_id"
  let grantVersion ← p.getObjValAs? Nat "grant_version"
  let nowEpochS ← p.getObjValAs? Nat "now_epoch_s"
  let dec := decideRunningAction lookup events mandateId grantVersion nowEpochS
  pure (Json.mkObj [
    ("issue_cancel", Json.bool dec.issueCancel),
    ("allow_new_children", Json.bool dec.allowNewChildren),
    ("allow_landing", Json.bool dec.allowLanding)
  ])

private def owedDutyActionStr : OwedDutyAction → String
  | .none => "none"
  | .wait => "wait"
  | .surfaceHuman => "surface_human"

private def handleOwedDutyStep (p : Json) : Except String Json := do
  let registered ← p.getObjValAs? Bool "registered"
  let retired ← p.getObjValAs? Bool "retired"
  let hasOwedItem ← p.getObjValAs? Bool "has_owed_item"
  let issueClosed ← p.getObjValAs? Bool "issue_closed"
  let firstFailedAt ← p.getObjValAs? Nat "first_failed_at"
  let now ← p.getObjValAs? Nat "now"
  let graceSeconds ← p.getObjValAs? Nat "grace_seconds"
  let dec := decideOwedDuty {
    registered := registered
    retired := retired
    hasOwedItem := hasOwedItem
    issueClosed := issueClosed
    firstFailedAt := firstFailedAt
    now := now
    graceSeconds := graceSeconds
  }
  pure (Json.mkObj [
    ("action", Json.str (owedDutyActionStr dec.action)),
    ("reason", Json.str dec.reason),
    ("since", Json.num dec.since)
  ])

private def boundedWaitActionStr : BoundedWaitAction → String
  | .silent => "silent"
  | .emitPeriodicCheck => "emit_periodic_check"

private def handleBoundedWaitStep (p : Json) : Except String Json := do
  let subscribedAt ← p.getObjValAs? Nat "subscribed_at"
  let lastCheckWakeAt ← p.getObjValAs? Nat "last_check_wake_at"
  let periodSeconds ← p.getObjValAs? Nat "period_seconds"
  let now ← p.getObjValAs? Nat "now"
  let dec := decideBoundedWait {
    subscribedAt := subscribedAt
    lastCheckWakeAt := lastCheckWakeAt
    periodSeconds := periodSeconds
    now := now
  }
  pure (Json.mkObj [
    ("action", Json.str (boundedWaitActionStr dec.action)),
    ("next_check_at", Json.num dec.nextCheckAt)
  ])

private def caretakerHealthActionStr : CaretakerHealthAction → String
  | .none            => "none"
  | .surfaceDead     => "surface_dead"
  | .surfaceTimeOver => "surface_time_over"
  | .surfaceBackoff  => "surface_backoff"
  | .surfaceUnknown  => "surface_unknown"

private def handleCaretakerHealthStep (p : Json) : Except String Json := do
  let retiredOnOrder ← p.getObjValAs? Bool "retired_on_order"
  let readOk ← p.getObjValAs? Bool "read_ok"
  let readFailedSince ← p.getObjValAs? Nat "read_failed_since"
  let state ← p.getObjValAs? String "state"
  let errorCode ← p.getObjValAs? String "error_code"
  let now ← p.getObjValAs? Nat "now"
  let grantDeadline ← p.getObjValAs? Nat "grant_deadline"
  let backoffSince ← p.getObjValAs? Nat "backoff_since"
  let readGraceSeconds ← p.getObjValAs? Nat "read_grace_seconds"
  let backoffGraceSeconds ← p.getObjValAs? Nat "backoff_grace_seconds"
  let dec := decideCaretakerHealth {
    retiredOnOrder := retiredOnOrder
    readOk := readOk
    readFailedSince := readFailedSince
    state := state
    errorCode := errorCode
    now := now
    grantDeadline := grantDeadline
    backoffSince := backoffSince
    readGraceSeconds := readGraceSeconds
    backoffGraceSeconds := backoffGraceSeconds
  }
  pure (Json.mkObj [
    ("action", Json.str (caretakerHealthActionStr dec.action)),
    ("reason", Json.str dec.reason)
  ])

private def requireExactKeys (j : Json) (expected : List String) : Except String Unit := do
  let obj ← j.getObj?
  let got := obj.keys
  if got.length != expected.length || got.any (fun k => !expected.contains k) then
    throw s!"params keys must be exactly {expected}"
  pure ()

private def parseCaretakerIdentity (j : Json) : Except String CaretakerIdentity := do
  requireExactKeys j ["tenant", "environment", "repo"]
  pure { tenant := ← j.getObjValAs? String "tenant"
       , environment := ← j.getObjValAs? String "environment"
       , repo := ← j.getObjValAs? String "repo" }

private def parseCaretakerRole : String → Except String CaretakerRole
  | "repo" => pure .repo
  | "lane" => pure .lane
  | "malformed" => pure .malformed
  | other => throw s!"invalid caretaker role: {other}"

private def parseCaretakerStatus : String → Except String CaretakerStatus
  | "live" => pure .live
  | "retired" => pure .retired
  | other => throw s!"invalid caretaker status: {other}"

private def parseKrStatus : String → Except String KrStatus
  | "open" => pure .open
  | "done" => pure .done
  | "blocked_human" => pure .blockedHuman
  | other => throw s!"invalid key-result status: {other}"

private def parseCharter (j : Json) : Except String Charter := do
  requireExactKeys j ["objective", "key_results", "readable"]
  let raw ← j.getObjValAs? (List String) "key_results"
  pure { objective := ← j.getObjValAs? String "objective"
       , keyResults := ← raw.mapM parseKrStatus
       , readable := ← j.getObjValAs? Bool "readable" }

private def parseSavedPermission (j : Json) : Except String SavedPermission := do
  requireExactKeys j ["readable", "present", "permission_id", "state", "initiative_id",
    "item_key", "plan_digest", "operation_id", "graph_revision", "grant_version",
    "identity", "expires_epoch_s", "approved_areas", "max_replacements", "allowed_endpoints",
    "allowed_repos", "allowed_landing_destinations", "allowed_queues", "allowed_blobs",
    "allowed_supervisors", "allowed_charters", "allowed_epics", "allowed_child_landings"]
  let cap ← match j.getObjVal? "max_replacements" with
    | .ok .null => pure none
    | .ok v => some <$> v.getNat?
    | .error e => throw e
  pure {
    readable := ← j.getObjValAs? Bool "readable"
    present := ← j.getObjValAs? Bool "present"
    permissionId := ← j.getObjValAs? String "permission_id"
    state := ← j.getObjValAs? String "state"
    initiativeId := ← j.getObjValAs? String "initiative_id"
    itemKey := ← j.getObjValAs? String "item_key"
    planDigest := ← j.getObjValAs? String "plan_digest"
    operationId := ← j.getObjValAs? String "operation_id"
    graphRevision := ← j.getObjValAs? Nat "graph_revision"
    grantVersion := ← j.getObjValAs? Nat "grant_version"
    identity := ← parseCaretakerIdentity (← j.getObjVal? "identity")
    expiresEpochS := ← j.getObjValAs? Nat "expires_epoch_s"
    approvedAreas := ← j.getObjValAs? (List String) "approved_areas"
    maxReplacements := cap
    allowedEndpoints := ← j.getObjValAs? (List String) "allowed_endpoints"
    allowedRepos := ← j.getObjValAs? (List String) "allowed_repos"
    allowedLandingDestinations := ← j.getObjValAs? (List String) "allowed_landing_destinations"
    allowedQueues := ← j.getObjValAs? (List String) "allowed_queues"
    allowedBlobs := ← j.getObjValAs? (List String) "allowed_blobs"
    allowedSupervisors := ← j.getObjValAs? (List String) "allowed_supervisors"
    allowedCharters := ← j.getObjValAs? (List String) "allowed_charters"
    allowedEpics := ← j.getObjValAs? (List String) "allowed_epics"
    allowedChildLandings := ← j.getObjValAs? (List String) "allowed_child_landings"
  }

private def parseSavedLease (j : Json) : Except String SavedLease := do
  requireExactKeys j ["readable", "present", "identity", "holder_id", "holder_generation",
    "expires_epoch_s", "service_registration_id"]
  pure {
    readable := ← j.getObjValAs? Bool "readable"
    present := ← j.getObjValAs? Bool "present"
    identity := ← parseCaretakerIdentity (← j.getObjVal? "identity")
    holderId := ← j.getObjValAs? String "holder_id"
    holderGeneration := ← j.getObjValAs? Nat "holder_generation"
    expiresEpochS := ← j.getObjValAs? Nat "expires_epoch_s"
    serviceRegistrationId := ← j.getObjValAs? String "service_registration_id"
  }

private def parseServiceIsolation (j : Json) : Except String ServiceIsolation := do
  requireExactKeys j ["identity", "service_id", "holder_id", "holder_generation", "endpoint", "repository",
    "landing_destination", "queue_name", "blob_namespace", "supervisor_id", "charter_id",
    "epic_id", "child_landing", "registration_id"]
  pure {
    identity := ← parseCaretakerIdentity (← j.getObjVal? "identity")
    serviceId := ← j.getObjValAs? String "service_id"
    holderId := ← j.getObjValAs? String "holder_id"
    holderGeneration := ← j.getObjValAs? Nat "holder_generation"
    endpoint := ← j.getObjValAs? String "endpoint"
    repository := ← j.getObjValAs? String "repository"
    landingDestination := ← j.getObjValAs? String "landing_destination"
    queueName := ← j.getObjValAs? String "queue_name"
    blobNamespace := ← j.getObjValAs? String "blob_namespace"
    supervisorId := ← j.getObjValAs? String "supervisor_id"
    charterId := ← j.getObjValAs? String "charter_id"
    epicId := ← j.getObjValAs? String "epic_id"
    childLanding := ← j.getObjValAs? String "child_landing"
    registrationId := ← j.getObjValAs? String "registration_id"
  }

private def parseLiveCaretaker (j : Json) : Except String LiveCaretaker := do
  requireExactKeys j ["role", "identity", "initiative_id", "item_key", "plan_digest",
    "operation_id", "graph_revision", "approved_areas", "charter", "permission_id",
    "grant_version", "service_id", "service_registration_id", "holder_id", "endpoint", "repository",
    "landing_destination", "queue_name", "blob_namespace", "supervisor_id", "charter_id",
    "epic_id", "child_landing", "registration_id", "generation", "status", "request_key"]
  pure {
    role := ← parseCaretakerRole (← j.getObjValAs? String "role")
    identity := ← parseCaretakerIdentity (← j.getObjVal? "identity")
    initiativeId := ← j.getObjValAs? String "initiative_id"
    itemKey := ← j.getObjValAs? String "item_key"
    planDigest := ← j.getObjValAs? String "plan_digest"
    operationId := ← j.getObjValAs? String "operation_id"
    graphRevision := ← j.getObjValAs? Nat "graph_revision"
    approvedAreas := ← j.getObjValAs? (List String) "approved_areas"
    charter := ← parseCharter (← j.getObjVal? "charter")
    permissionId := ← j.getObjValAs? String "permission_id"
    grantVersion := ← j.getObjValAs? Nat "grant_version"
    serviceId := ← j.getObjValAs? String "service_id"
    serviceRegistrationId := ← j.getObjValAs? String "service_registration_id"
    holderId := ← j.getObjValAs? String "holder_id"
    endpoint := ← j.getObjValAs? String "endpoint"
    repository := ← j.getObjValAs? String "repository"
    landingDestination := ← j.getObjValAs? String "landing_destination"
    queueName := ← j.getObjValAs? String "queue_name"
    blobNamespace := ← j.getObjValAs? String "blob_namespace"
    supervisorId := ← j.getObjValAs? String "supervisor_id"
    charterId := ← j.getObjValAs? String "charter_id"
    epicId := ← j.getObjValAs? String "epic_id"
    childLanding := ← j.getObjValAs? String "child_landing"
    registrationId := ← j.getObjValAs? String "registration_id"
    generation := ← j.getObjValAs? Nat "generation"
    status := ← parseCaretakerStatus (← j.getObjValAs? String "status")
    requestKey := ← j.getObjValAs? String "request_key"
  }

private def handleCaretakerLaunchStep (p : Json) : Except String Json := do
  requireExactKeys p ["role", "identity", "grant_identity", "key", "initiative_id", "item_key",
    "plan_digest", "operation_id", "graph_revision", "approved_areas", "charter",
    "facts_readable", "registry", "expected_permission_id", "expected_grant_version",
    "saved_permission", "saved_lease", "service", "caretaker_registration_id", "request_key", "now_epoch_s"]
  let registryRaw ← p.getObjValAs? (List Json) "registry"
  let registry ← registryRaw.mapM parseLiveCaretaker
  let dec := decideCaretakerLaunch {
    role := ← parseCaretakerRole (← p.getObjValAs? String "role")
    identity := ← parseCaretakerIdentity (← p.getObjVal? "identity")
    grantIdentity := ← parseCaretakerIdentity (← p.getObjVal? "grant_identity")
    key := ← p.getObjValAs? String "key"
    initiativeId := ← p.getObjValAs? String "initiative_id"
    itemKey := ← p.getObjValAs? String "item_key"
    planDigest := ← p.getObjValAs? String "plan_digest"
    operationId := ← p.getObjValAs? String "operation_id"
    graphRevision := ← p.getObjValAs? Nat "graph_revision"
    approvedAreas := ← p.getObjValAs? (List String) "approved_areas"
    charter := ← parseCharter (← p.getObjVal? "charter")
    factsReadable := ← p.getObjValAs? Bool "facts_readable"
    registry
    expectedPermissionId := ← p.getObjValAs? String "expected_permission_id"
    expectedGrantVersion := ← p.getObjValAs? Nat "expected_grant_version"
    savedPermission := ← parseSavedPermission (← p.getObjVal? "saved_permission")
    savedLease := ← parseSavedLease (← p.getObjVal? "saved_lease")
    service := ← parseServiceIsolation (← p.getObjVal? "service")
    caretakerRegistrationId := ← p.getObjValAs? String "caretaker_registration_id"
    requestKey := ← p.getObjValAs? String "request_key"
    nowEpochS := ← p.getObjValAs? Nat "now_epoch_s"
  }
  pure (match dec with
    | .launched g rid => Json.mkObj [("decision", Json.str "launched"), ("generation", Json.num g),
        ("registration_id", Json.str rid), ("status", Json.str "live"), ("error_code", Json.str "")]
    | .replayed g rid st => Json.mkObj [("decision", Json.str "replayed"), ("generation", Json.num g),
        ("registration_id", Json.str rid), ("status", Json.str (match st with | .live => "live" | .retired => "retired")),
        ("error_code", Json.str "")]
    | .refused code => Json.mkObj [("decision", Json.str "refused"), ("generation", Json.num 0),
        ("registration_id", Json.str ""), ("status", Json.str ""), ("error_code", Json.str code)])

private def handleCaretakerLifecycleStep (p : Json) : Except String Json := do
  requireExactKeys p ["role", "key_results"]
  let raw ← p.getObjValAs? (List String) "key_results"
  let role ← parseCaretakerRole (← p.getObjValAs? String "role")
  let word := match decideCaretakerLifecycle role (← raw.mapM parseKrStatus) with
    | .running => "running" | .sleep => "sleep" | .retire => "retire"
  pure (Json.mkObj [("decision", Json.str word)])

private def handleCaretakerScopedHealthStep (p : Json) : Except String Json := do
  requireExactKeys p ["requested_identity", "record_identity", "holder_id", "record_holder_id", "health"]
  let h ← p.getObjVal? "health"
  requireExactKeys h ["retired_on_order", "read_ok", "read_failed_since", "state", "error_code", "now",
    "grant_deadline", "backoff_since", "read_grace_seconds", "backoff_grace_seconds"]
  let health : CaretakerHealthInput := {
    retiredOnOrder := ← h.getObjValAs? Bool "retired_on_order"
    readOk := ← h.getObjValAs? Bool "read_ok"
    readFailedSince := ← h.getObjValAs? Nat "read_failed_since"
    state := ← h.getObjValAs? String "state"
    errorCode := ← h.getObjValAs? String "error_code"
    now := ← h.getObjValAs? Nat "now"
    grantDeadline := ← h.getObjValAs? Nat "grant_deadline"
    backoffSince := ← h.getObjValAs? Nat "backoff_since"
    readGraceSeconds := ← h.getObjValAs? Nat "read_grace_seconds"
    backoffGraceSeconds := ← h.getObjValAs? Nat "backoff_grace_seconds"
  }
  let dec := decideScopedCaretakerHealth {
    requestedIdentity := ← parseCaretakerIdentity (← p.getObjVal? "requested_identity")
    recordIdentity := ← parseCaretakerIdentity (← p.getObjVal? "record_identity")
    holderId := ← p.getObjValAs? String "holder_id"
    recordHolderId := ← p.getObjValAs? String "record_holder_id"
    health
  }
  pure (match dec with
    | .classified ident h => Json.mkObj [("decision", Json.str "classified"),
        ("tenant", Json.str ident.tenant), ("environment", Json.str ident.environment),
        ("action", Json.str (caretakerHealthActionStr h.action)), ("error_code", Json.str "")]
    | .refused code => Json.mkObj [("decision", Json.str "refused"), ("tenant", Json.str ""),
        ("environment", Json.str ""), ("action", Json.str ""), ("error_code", Json.str code)])

private def parseCaretakerHealthAction : String → Except String CaretakerHealthAction
  | "none" => pure .none | "surface_dead" => pure .surfaceDead
  | "surface_time_over" => pure .surfaceTimeOver | "surface_backoff" => pure .surfaceBackoff
  | "surface_unknown" => pure .surfaceUnknown | other => throw s!"invalid caretaker health action: {other}"

private def parseSuccessorRecord (j : Json) : Except String ReplacementRecord := do
  requireExactKeys j ["request_key", "source_event", "current_generation", "successor_generation",
    "identity", "initiative_id", "item_key", "plan_digest", "operation_id", "graph_revision",
    "charter_key", "approved_areas", "permission_id", "grant_version", "service_id", "service_registration_id",
    "holder_id", "endpoint", "repository", "landing_destination", "queue_name", "blob_namespace",
    "supervisor_id", "charter_id", "epic_id", "child_landing", "registration_id", "replacement_count"]
  pure { requestKey := ← j.getObjValAs? String "request_key"
       , sourceEvent := ← j.getObjValAs? String "source_event"
       , currentGeneration := ← j.getObjValAs? Nat "current_generation"
       , successorGeneration := ← j.getObjValAs? Nat "successor_generation"
       , identity := ← parseCaretakerIdentity (← j.getObjVal? "identity")
       , initiativeId := ← j.getObjValAs? String "initiative_id"
       , itemKey := ← j.getObjValAs? String "item_key"
       , planDigest := ← j.getObjValAs? String "plan_digest"
       , operationId := ← j.getObjValAs? String "operation_id"
       , graphRevision := ← j.getObjValAs? Nat "graph_revision"
       , charterKey := ← j.getObjValAs? String "charter_key"
       , approvedAreas := ← j.getObjValAs? (List String) "approved_areas"
       , permissionId := ← j.getObjValAs? String "permission_id"
       , grantVersion := ← j.getObjValAs? Nat "grant_version"
       , serviceId := ← j.getObjValAs? String "service_id"
       , serviceRegistrationId := ← j.getObjValAs? String "service_registration_id"
       , holderId := ← j.getObjValAs? String "holder_id"
       , endpoint := ← j.getObjValAs? String "endpoint"
       , repository := ← j.getObjValAs? String "repository"
       , landingDestination := ← j.getObjValAs? String "landing_destination"
       , queueName := ← j.getObjValAs? String "queue_name"
       , blobNamespace := ← j.getObjValAs? String "blob_namespace"
       , supervisorId := ← j.getObjValAs? String "supervisor_id"
       , charterId := ← j.getObjValAs? String "charter_id"
       , epicId := ← j.getObjValAs? String "epic_id"
       , childLanding := ← j.getObjValAs? String "child_landing"
       , registrationId := ← j.getObjValAs? String "registration_id"
       , replacementCount := ← j.getObjValAs? Nat "replacement_count" }

private def handleCaretakerReplacementStep (p : Json) : Except String Json := do
  requireExactKeys p ["enabled", "replacement_count", "current_generation", "observed_generation",
    "live", "successor", "health_action", "replacement_trigger", "facts_readable", "reconciled",
    "identity", "expected_permission_id", "expected_grant_version", "saved_permission", "saved_lease",
    "record_identity", "requested_identity", "initiative_id", "item_key", "plan_digest", "operation_id",
    "graph_revision", "approved_areas", "charter_key", "request_key", "source_event", "runtime_identity",
    "current_registration_id", "replaced_registration_ids", "caretaker_registration_history",
    "service", "now_epoch_s"]
  let successorJson ← p.getObjVal? "successor"
  let successor ← match successorJson with | Json.null => pure none | other => some <$> parseSuccessorRecord other
  let dec := decideCaretakerReplacement {
    enabled := ← p.getObjValAs? Bool "enabled"
    replacementCount := ← p.getObjValAs? Nat "replacement_count"
    currentGeneration := ← p.getObjValAs? Nat "current_generation"
    observedGeneration := ← p.getObjValAs? Nat "observed_generation"
    live := ← p.getObjValAs? Bool "live", successor
    healthAction := ← parseCaretakerHealthAction (← p.getObjValAs? String "health_action")
    replacementTrigger := ← p.getObjValAs? Bool "replacement_trigger"
    factsReadable := ← p.getObjValAs? Bool "facts_readable"
    reconciled := ← p.getObjValAs? Bool "reconciled"
    identity := ← parseCaretakerIdentity (← p.getObjVal? "identity")
    expectedPermissionId := ← p.getObjValAs? String "expected_permission_id"
    expectedGrantVersion := ← p.getObjValAs? Nat "expected_grant_version"
    savedPermission := ← parseSavedPermission (← p.getObjVal? "saved_permission")
    savedLease := ← parseSavedLease (← p.getObjVal? "saved_lease")
    recordIdentity := ← parseCaretakerIdentity (← p.getObjVal? "record_identity")
    requestedIdentity := ← parseCaretakerIdentity (← p.getObjVal? "requested_identity")
    initiativeId := ← p.getObjValAs? String "initiative_id"
    itemKey := ← p.getObjValAs? String "item_key"
    planDigest := ← p.getObjValAs? String "plan_digest"
    operationId := ← p.getObjValAs? String "operation_id"
    graphRevision := ← p.getObjValAs? Nat "graph_revision"
    approvedAreas := ← p.getObjValAs? (List String) "approved_areas"
    charterKey := ← p.getObjValAs? String "charter_key"
    requestKey := ← p.getObjValAs? String "request_key"
    sourceEvent := ← p.getObjValAs? String "source_event"
    runtimeIdentity := ← p.getObjValAs? String "runtime_identity"
    currentRegistrationId := ← p.getObjValAs? String "current_registration_id"
    replacedRegistrationIds := ← p.getObjValAs? (List String) "replaced_registration_ids"
    caretakerRegistrationHistory := ← p.getObjValAs? (List String) "caretaker_registration_history"
    service := ← parseServiceIsolation (← p.getObjVal? "service")
    nowEpochS := ← p.getObjValAs? Nat "now_epoch_s"
  }
  pure (match dec with
    | .spawn ev gen count ident charter registration => Json.mkObj [("decision", Json.str "spawn"),
        ("source_event", Json.str ev), ("generation", Json.num gen), ("count", Json.num count),
        ("tenant", Json.str ident.tenant), ("environment", Json.str ident.environment),
        ("repo", Json.str ident.repo), ("charter_key", Json.str charter),
        ("registration_id", Json.str registration), ("error_code", Json.str "")]
    | .replayed gen count registration => Json.mkObj [("decision", Json.str "replayed"),
        ("source_event", Json.str ""), ("generation", Json.num gen), ("count", Json.num count),
        ("tenant", Json.str ""), ("environment", Json.str ""), ("repo", Json.str ""),
        ("charter_key", Json.str ""), ("registration_id", Json.str registration), ("error_code", Json.str "")]
    | .refused code => Json.mkObj [("decision", Json.str "refused"),
        ("source_event", Json.str ""), ("generation", Json.num 0), ("count", Json.num 0),
        ("tenant", Json.str ""), ("environment", Json.str ""), ("repo", Json.str ""),
        ("charter_key", Json.str ""), ("registration_id", Json.str ""), ("error_code", Json.str code)])

private def parseFencedEffect : String → Except String FencedEffect
  | "initial_register" => pure .initialRegister | "takeover" => pure .takeover
  | "ack" => pure .ack | "send" => pure .send | "retire" => pure .retire
  | "replace" => pure .replace | other => throw s!"invalid fenced effect: {other}"

private def handleCaretakerGenerationFence (p : Json) : Except String Json := do
  requireExactKeys p ["has_current", "active_generation", "request_generation", "active_registration",
    "request_registration", "record_identity", "request_identity", "takeover_eligible",
    "expected_generation", "replaced_registration_ids", "idempotent_replay", "effect"]
  let dec := decideGenerationFence {
    hasCurrent := ← p.getObjValAs? Bool "has_current"
    activeGeneration := ← p.getObjValAs? Nat "active_generation"
    requestGeneration := ← p.getObjValAs? Nat "request_generation"
    activeRegistration := ← p.getObjValAs? String "active_registration"
    requestRegistration := ← p.getObjValAs? String "request_registration"
    recordIdentity := ← parseCaretakerIdentity (← p.getObjVal? "record_identity")
    requestIdentity := ← parseCaretakerIdentity (← p.getObjVal? "request_identity")
    takeoverEligible := ← p.getObjValAs? Bool "takeover_eligible"
    expectedGeneration := ← p.getObjValAs? Nat "expected_generation"
    replacedRegistrationIds := ← p.getObjValAs? (List String) "replaced_registration_ids"
    idempotentReplay := ← p.getObjValAs? Bool "idempotent_replay"
    effect := ← parseFencedEffect (← p.getObjValAs? String "effect")
  }
  pure (match dec with
    | .allowInitial g => Json.mkObj [("decision", Json.str "allow_initial"), ("generation", Json.num g), ("error_code", Json.str "")]
    | .allowTakeover g => Json.mkObj [("decision", Json.str "allow_takeover"), ("generation", Json.num g), ("error_code", Json.str "")]
    | .allowCurrent g => Json.mkObj [("decision", Json.str "allow_current"), ("generation", Json.num g), ("error_code", Json.str "")]
    | .idempotentCurrent g => Json.mkObj [("decision", Json.str "idempotent_current"), ("generation", Json.num g), ("error_code", Json.str "")]
    | .refused code => Json.mkObj [("decision", Json.str "refused"), ("generation", Json.num 0), ("error_code", Json.str code)])

private def handleCaretakerEnvironmentIsolation (p : Json) : Except String Json := do
  requireExactKeys p ["service", "requested", "granted", "expected_permission_id",
    "expected_grant_version", "saved_permission", "saved_lease", "initiative_id", "item_key",
    "plan_digest", "operation_id", "graph_revision", "approved_areas",
    "saved_caretaker_generation", "saved_caretaker_registration", "generation",
    "registration", "now_epoch_s"]
  let dec := decideEnvironmentIsolation {
    service := ← parseServiceIsolation (← p.getObjVal? "service")
    requested := ← parseCaretakerIdentity (← p.getObjVal? "requested")
    granted := ← parseCaretakerIdentity (← p.getObjVal? "granted")
    expectedPermissionId := ← p.getObjValAs? String "expected_permission_id"
    expectedGrantVersion := ← p.getObjValAs? Nat "expected_grant_version"
    savedPermission := ← parseSavedPermission (← p.getObjVal? "saved_permission")
    savedLease := ← parseSavedLease (← p.getObjVal? "saved_lease")
    initiativeId := ← p.getObjValAs? String "initiative_id"
    itemKey := ← p.getObjValAs? String "item_key"
    planDigest := ← p.getObjValAs? String "plan_digest"
    operationId := ← p.getObjValAs? String "operation_id"
    graphRevision := ← p.getObjValAs? Nat "graph_revision"
    approvedAreas := ← p.getObjValAs? (List String) "approved_areas"
    savedCaretakerGeneration := ← p.getObjValAs? Nat "saved_caretaker_generation"
    savedCaretakerRegistration := ← p.getObjValAs? String "saved_caretaker_registration"
    generation := ← p.getObjValAs? Nat "generation"
    registration := ← p.getObjValAs? String "registration"
    nowEpochS := ← p.getObjValAs? Nat "now_epoch_s"
  }
  pure (match dec with
    | .allowed key => Json.mkObj [("decision", Json.str "allowed"), ("key", Json.str key.render), ("error_code", Json.str "")]
    | .refused code => Json.mkObj [("decision", Json.str "refused"), ("key", Json.str ""), ("error_code", Json.str code)])

private def parseProgressItemResult (j : Json) : Except String ProgressItemResult := do
  requireExactKeys j ["item_key", "fact"]
  let fact ← match ← j.getObjValAs? String "fact" with
    | "satisfied" => pure ProgressFact.satisfiedResult | "open" => pure .openResult
    | "missing" => pure .missing | "unreadable" => pure .unreadable
    | "failed" => pure .failed | "cancelled" => pure .cancelled
    | _ => throw "invalid progress fact"
  pure { itemKey := ← j.getObjValAs? String "item_key", fact }

private def parseSavedProgress (j : Json) : Except String SavedProgressRecord := do
  requireExactKeys j ["request_key", "identity", "initiative_id", "plan_digest", "operation_id",
    "work_id", "required_item_keys", "owned_item_results"]
  let raw ← j.getObjValAs? (List Json) "owned_item_results"
  pure {
    requestKey := ← j.getObjValAs? String "request_key"
    identity := ← parseCaretakerIdentity (← j.getObjVal? "identity")
    initiativeId := ← j.getObjValAs? String "initiative_id"
    planDigest := ← j.getObjValAs? String "plan_digest"
    operationId := ← j.getObjValAs? String "operation_id"
    workId := ← j.getObjValAs? String "work_id"
    requiredItemKeys := ← j.getObjValAs? (List String) "required_item_keys"
    ownedItemResults := ← raw.mapM parseProgressItemResult }

private def handleInitiativeProgressStep (p : Json) : Except String Json := do
  requireExactKeys p ["facts_readable", "identity", "saved_identity", "initiative_id",
    "required_item_keys", "owned_item_results", "plan_digest", "requested_plan_digest",
    "operation_id", "work_id", "saved_progress", "request_key"]
  let raw ← p.getObjValAs? (List Json) "owned_item_results"
  let facts ← raw.mapM parseProgressItemResult
  let saved ← match ← p.getObjVal? "saved_progress" with
    | Json.null => pure none
    | other => some <$> parseSavedProgress other
  let dec := decideInitiativeProgress {
    factsReadable := ← p.getObjValAs? Bool "facts_readable"
    identity := ← parseCaretakerIdentity (← p.getObjVal? "identity")
    savedIdentity := ← parseCaretakerIdentity (← p.getObjVal? "saved_identity")
    initiativeId := ← p.getObjValAs? String "initiative_id"
    requiredItemKeys := ← p.getObjValAs? (List String) "required_item_keys"
    ownedItemResults := facts
    planDigest := ← p.getObjValAs? String "plan_digest"
    requestedPlanDigest := ← p.getObjValAs? String "requested_plan_digest"
    operationId := ← p.getObjValAs? String "operation_id"
    workId := ← p.getObjValAs? String "work_id"
    savedProgress := saved
    requestKey := ← p.getObjValAs? String "request_key" }
  pure (match dec with
    | .advance => Json.mkObj [("decision", Json.str "advance"), ("error_code", Json.str "")]
    | .replayed => Json.mkObj [("decision", Json.str "replayed"), ("error_code", Json.str "")]
    | .wait => Json.mkObj [("decision", Json.str "wait"), ("error_code", Json.str "")]
    | .refused code => Json.mkObj [("decision", Json.str "refused"), ("error_code", Json.str code)])

private def handleVisibleDutyStep (p : Json) : Except String Json := do
  requireExactKeys p ["fact", "duty_id", "previously_visible"]
  let fact ← match ← p.getObjValAs? String "fact" with
    | "absent" => pure VisibilityFact.absent | "unreadable" => pure VisibilityFact.unreadable
    | "unknown" => pure VisibilityFact.unknown | "resolved" => pure VisibilityFact.resolved
    | _ => throw "invalid visibility fact"
  let dec := decideVisibleDuty {
    fact, dutyId := ← p.getObjValAs? String "duty_id",
    previouslyVisible := ← p.getObjValAs? Bool "previously_visible" }
  pure (Json.mkObj [("decision", Json.str (match dec with
    | .open _ => "open" | .keep => "keep" | .close => "close" | .refused => "refused"))])

private def handleRunningPlanStep (p : Json) : Except String Json := do
  requireExactKeys p ["running", "admitted_plan_digest", "current_plan_digest",
    "admitted_graph_revision", "current_graph_revision", "request"]
  let dec := decideChangedPlanWhileRunning {
    running := ← p.getObjValAs? Bool "running"
    admittedPlanDigest := ← p.getObjValAs? String "admitted_plan_digest"
    currentPlanDigest := ← p.getObjValAs? String "current_plan_digest"
    admittedGraphRevision := ← p.getObjValAs? Nat "admitted_graph_revision"
    currentGraphRevision := ← p.getObjValAs? Nat "current_graph_revision"
    request := ← p.getObjValAs? String "request" }
  pure (match dec with
    | .continue => Json.mkObj [("decision", Json.str "continue")]
    | .mutate => Json.mkObj [("decision", Json.str "mutate")]
    | .refused code => Json.mkObj [("decision", Json.str "refused"), ("error_code", Json.str code)])

private def parseGovItem (j : Json) : Except String GovItem := do
  let id ← j.getObjValAs? String "id"
  let goal ← j.getObjValAs? String "goal"
  let commission ← j.getObjValAs? String "commission"
  let revision ← j.getObjValAs? String "revision"
  let priority ← j.getObjValAs? Nat "priority"
  let repo ← j.getObjValAs? String "repo"
  let requiredBaseRef ← j.getObjValAs? String "required_base_ref"
  let landingDest ← j.getObjValAs? String "landing_dest"
  let specSha256 ← j.getObjValAs? String "spec_sha256"
  pure {
    id, key := { goal, commission, revision }, priority, repo,
    requiredBaseRef, landingDest, specSha256
  }

private def parseLandingEdge (j : Json) : Except String LandingEdge := do
  pure {
    dependent := ← j.getObjValAs? String "dependent"
    predecessor := ← j.getObjValAs? String "predecessor"
    requiredRepo := ← j.getObjValAs? String "required_repo"
    requiredLandingDest := ← j.getObjValAs? String "required_landing_dest"
    requiredBaseRef := ← j.getObjValAs? String "required_base_ref"
  }

private def parseOperationRole : String → Except String OperationRole
  | "proposer" => pure .proposer
  | "assessor" => pure .assessor
  | "coder" => pure .coder
  | "repair" => pure .repair
  | other => throw s!"invalid operation role: {other}"

private def parseRequiredString (j : Json) (field : String) : Except String String :=
  match j.getObjValAs? String field with
  | .ok value => .ok value
  | .error _ => .error s!"missing required field {field}"

private def parseRequiredNat (j : Json) (field : String) : Except String Nat :=
  match j.getObjValAs? Nat field with
  | .ok value => .ok value
  | .error _ => .error s!"missing required field {field}"

private def parseOperationKey (j : Json) : Except String OperationKey := do
  pure {
    assignment := ← parseRequiredString j "assignment"
    item := ← parseRequiredString j "item"
    itemRevision := ← parseRequiredString j "item_revision"
    role := ← parseOperationRole (← parseRequiredString j "role")
    runningNumber := ← parseRequiredNat j "running_number"
  }

private def parseLandingEvidence (j : Json) : Except String LandingEvidence := do
  pure {
    itemId := ← j.getObjValAs? String "item_id"
    itemKey := {
      goal := ← j.getObjValAs? String "goal"
      commission := ← j.getObjValAs? String "commission"
      revision := ← j.getObjValAs? String "revision"
    }
    operation := ← parseOperationKey (← j.getObjVal? "operation")
    specSha256 := ← j.getObjValAs? String "spec_sha256"
    repo := ← j.getObjValAs? String "repo"
    verified := ← j.getObjValAs? Bool "verified"
    terminalState := ← j.getObjValAs? String "terminal_state"
    proofRequirement := ← parseProofRequirement (← j.getObjValAs? String "proof_requirement")
    proofSatisfied := ← j.getObjValAs? Bool "proof_satisfied"
    landedDest := ← j.getObjValAs? String "landed_dest"
    landedRev := ← j.getObjValAs? String "landed_rev"
    baseRef := ← j.getObjValAs? String "base_ref"
  }

private def parseAncestryFact (j : Json) : Except String AncestryFact := do
  pure {
    repo := ← j.getObjValAs? String "repo"
    destination := ← j.getObjValAs? String "destination"
    landedCommit := ← j.getObjValAs? String "landed_commit"
    baseTip := ← j.getObjValAs? String "base_tip"
    verified := ← j.getObjValAs? Bool "verified"
  }

private def parseResolvedBase (j : Json) : Except String ResolvedBase := do
  let ancestry ← match j.getObjVal? "ancestry" with
    | .ok (.arr xs) => xs.toList.mapM parseAncestryFact
    | .error _ => throw "missing ancestry"
    | _ => throw "ancestry must be an array"
  pure {
    itemId := ← j.getObjValAs? String "item_id"
    itemKey := {
      goal := ← j.getObjValAs? String "goal"
      commission := ← j.getObjValAs? String "commission"
      revision := ← j.getObjValAs? String "revision"
    }
    operation := ← parseOperationKey (← j.getObjVal? "operation")
    specSha256 := ← j.getObjValAs? String "spec_sha256"
    repo := ← j.getObjValAs? String "repo"
    baseRef := ← j.getObjValAs? String "base_ref"
    tip := ← j.getObjValAs? String "tip"
    ancestry := ancestry
  }

private def parseRequiredStrList (j : Json) (field : String) : Except String (List String) := do
  match j.getObjVal? field with
  | .ok (.arr xs) => xs.toList.mapM (fun x => x.getStr?)
  | .error _ => throw s!"missing required field {field}"
  | _ => throw s!"{field} must be a string array"

private def parsePlanGraph (j : Json) : Except String PlanGraph := do
  let graphRevision ← j.getObjValAs? Nat "graph_revision"
  let assignment ← j.getObjValAs? String "assignment"
  let planDigest ← j.getObjValAs? String "plan_digest"
  let items ← match j.getObjVal? "items" with
    | .ok (.arr xs) => xs.toList.mapM parseGovItem
    | .error _ => throw "missing items"
    | _ => throw "items must be an array"
  let edges ← match j.getObjVal? "edges" with
    | .ok (.arr xs) => xs.toList.mapM parseLandingEdge
    | .error _ => throw "missing edges"
    | _ => throw "edges must be an array"
  pure { graphRevision, assignment, planDigest, items, edges }

private def parseLandingEvidences (p : Json) : Except String (List LandingEvidence) := do
  match p.getObjVal? "evidences" with
  | .ok (.arr xs) => xs.toList.mapM parseLandingEvidence
  | .error _ => throw "missing evidences"
  | _ => throw "evidences must be an array"

private def parseResolvedBases (p : Json) : Except String (List ResolvedBase) := do
  match p.getObjVal? "resolved_bases" with
  | .ok (.arr xs) => xs.toList.mapM parseResolvedBase
  | .error _ => throw "missing resolved_bases"
  | _ => throw "resolved_bases must be an array"

private def parseProofKind : String → Except String ProofKind
  | "landed_code" => pure .landedCode
  | "judged" => pure .judged
  | "principal_accepted" => pure .principalAccepted
  | other => throw s!"invalid proof kind: {other}"

private def parseOperationFact (j : Json) : Except String OperationFact := do
  let hasEnd := (j.getObjVal? "end_state").isOk
  let reportedEnd ← if hasEnd then j.getObjValAs? String "end_state" else pure ""
  let state ← if hasEnd then
    match reportedEnd with
    | "done" => pure OperationState.succeeded
    | "failed" | "indeterminate" => pure OperationState.failed
    | "cancelled" => pure OperationState.cancelled
    | "" => throw "result ending is missing"
    | other => throw s!"unknown result ending: {other}"
  else match ← j.getObjValAs? String "state" with
    | "active" => pure OperationState.active
    | "succeeded" => pure OperationState.succeeded
    | "failed" => pure OperationState.failed
    | "cancelled" => pure OperationState.cancelled
    | other => throw s!"invalid operation state: {other}"
  let outcome ← if reportedEnd == "failed" || reportedEnd == "indeterminate" then
      pure (Outcome.blocked .runFailed "recorded terminal result" [])
    else if reportedEnd == "cancelled" then
      pure (Outcome.needsClarification "cancelled" "recorded terminal result" [])
    else if reportedEnd == "done" then
      pure (Outcome.done [])
    else match ← j.getObjValAs? String "outcome" with
    | "done" => pure (Outcome.done [])
    | "done_with_assumptions" => pure (Outcome.doneWithAssumptions ["recorded"] [])
    | "blocked" =>
        let kind ← match ← j.getObjValAs? String "outcome_kind" with
          | "noAccess" => pure Kind.noAccess
          | "budget" => pure Kind.budget
          | "runFailed" => pure Kind.runFailed
          | "missingInput" => pure Kind.missingInput
          | "noProgress" => pure Kind.noProgress
          | other => throw s!"invalid outcome kind: {other}"
        pure (Outcome.blocked kind "recorded reason" [])
    | "needs_clarification" => pure (Outcome.needsClarification "question" "default" [])
    | other => throw s!"invalid outcome: {other}"
  pure {
    key := ← parseOperationKey (← j.getObjVal? "key")
    state
    workId := ← j.getObjValAs? String "work_id"
    resultId := ← j.getObjValAs? String "result_id"
    resultDigest := ← j.getObjValAs? String "result_digest"
    outcome
    landedCommit := ← j.getObjValAs? String "landed_commit"
    landingDestination := ← j.getObjValAs? String "landing_destination"
  }

private def parseBlockFact (j : Json) : Except String BlockFact := do
  let kind ← match ← j.getObjValAs? String "kind" with
    | "noAccess" => pure Kind.noAccess
    | "budget" => pure Kind.budget
    | "missingInput" => pure Kind.missingInput
    | "noProgress" => pure Kind.noProgress
    | "runFailed" => pure Kind.runFailed
    | other => throw s!"invalid block kind: {other}"
  let evidencedWait ← match j.getObjVal? "evidenced_wait" with
    | .error _ => throw "missing required field evidenced_wait"
    | .ok .null => pure none
    | .ok value => match ← value.getStr? with
      | "upstream_item" => pure (some WaitKind.upstreamItem)
      | "principal_decision" => pure (some WaitKind.principalDecision)
      | other => throw s!"invalid evidenced wait: {other}"
  pure {
    kind
    reason := ← j.getObjValAs? String "reason"
    owner := ← j.getObjValAs? String "owner"
    wakeEvent := ← j.getObjValAs? String "wake_event"
    evidencedWait
    claimingActorIsModel := ← j.getObjValAs? Bool "claiming_actor_is_model"
    backingFactRecorded := ← j.getObjValAs? Bool "backing_fact_recorded"
    principalDecisionOpen := ← j.getObjValAs? Bool "principal_decision_open"
    upstreamItemFinished := ← j.getObjValAs? Bool "upstream_item_finished"
    serviceFailureHistoryRecorded := ← j.getObjValAs? Bool "service_failure_history_recorded"
  }

private def parseRequiredItemFacts (j : Json) : Except String RequiredItemFacts := do
  let operationResults ← match j.getObjVal? "operation_results" with
    | .ok (.arr xs) => xs.toList.mapM parseOperationFact
    | .error _ => throw "missing operation_results"
    | _ => throw "operation_results must be an array"
  let blocked ← match j.getObjVal? "blocked" with
    | .ok .null => pure none
    | .ok b => pure (some (← parseBlockFact b))
    | .error _ => throw "missing blocked"
  pure {
    key := {
      goal := ← j.getObjValAs? String "goal"
      commission := ← j.getObjValAs? String "commission"
      revision := ← j.getObjValAs? String "revision"
    }
    stableId := ← j.getObjValAs? String "stable_id"
    criteriaDigest := ← j.getObjValAs? String "criteria_digest"
    proofKind := ← parseProofKind (← j.getObjValAs? String "proof_kind")
    operationResults
    landingDestination := ← j.getObjValAs? String "landing_destination"
    checkedDestination := ← j.getObjValAs? String "checked_destination"
    checkedCommit := ← parseRequiredString j "checked_commit"
    currentDestinationContainsCommit := ← j.getObjValAs? Bool "current_destination_contains_commit"
    requiredChecksPass := ← j.getObjValAs? Bool "required_checks_pass"
    savedJudgement := ← j.getObjValAs? Bool "saved_judgement"
    criteriaAnswersComplete := ← j.getObjValAs? Bool "criteria_answers_complete"
    workActor := ← j.getObjValAs? String "work_actor"
    acceptanceActor := ← j.getObjValAs? String "acceptance_actor"
    acceptanceItemRevision := ← j.getObjValAs? String "acceptance_item_revision"
    acceptanceCriteriaDigest := ← j.getObjValAs? String "acceptance_criteria_digest"
    secondReaderRequired := ← j.getObjValAs? Bool "second_reader_required"
    secondReaderAccepted := ← j.getObjValAs? Bool "second_reader_accepted"
    principalAcceptance := ← j.getObjValAs? Bool "principal_acceptance"
    savedMandatePrincipal := ← parseRequiredString j "saved_mandate_principal"
    principalAcceptanceActor := ← j.getObjValAs? String "principal_acceptance_actor"
    principalAcceptanceItemRevision := ← j.getObjValAs? String "principal_acceptance_item_revision"
    principalAcceptanceCriteriaDigest := ← j.getObjValAs? String "principal_acceptance_criteria_digest"
    cancelledByAuthority := ← j.getObjValAs? Bool "cancelled_by_authority"
    cancellationActor := ← j.getObjValAs? String "cancellation_actor"
    cancellationItemRevision := ← j.getObjValAs? String "cancellation_item_revision"
    cancellationCriteriaDigest := ← j.getObjValAs? String "cancellation_criteria_digest"
    blocked := blocked
  }

private def parseRequiredItemFactsList (j : Json) (field : String) : Except String (List RequiredItemFacts) := do
  match j.getObjVal? field with
  | .ok (.arr xs) => xs.toList.mapM parseRequiredItemFacts
  | .error _ => throw s!"missing {field}"
  | _ => throw s!"{field} must be an array"

private def parseOperationFactsList (j : Json) (field : String) : Except String (List OperationFact) := do
  match j.getObjVal? field with
  | .ok (.arr xs) => xs.toList.mapM parseOperationFact
  | .error _ => throw s!"missing {field}"
  | _ => throw s!"{field} must be an array"

private def dispositionWord : ItemDisposition → String
  | .satisfied => "satisfied"
  | .open => "open"
  | .blocked _ => "blocked"
  | .cancelled => "cancelled"

private def parseFailureFact (j : Json) (key : OperationKey) (requireIdentity : Bool) : Except String FailureFact := do
  let operationAssignment ← if requireIdentity then
    parseRequiredString j "operation_assignment"
  else
    pure ((j.getObjValAs? String "operation_assignment").toOption.getD key.assignment)
  let runningNumber ← if requireIdentity then
    parseRequiredNat j "running_number"
  else
    pure ((j.getObjValAs? Nat "running_number").toOption.getD key.runningNumber)
  let cause ← match ← j.getObjValAs? String "cause" with
    | "execution_failure" => pure TypedCause.executionFailure
    | "check_failure" => pure TypedCause.checkFailure
    | "review_failure" => pure TypedCause.reviewFailure
    | "access_failure" => pure TypedCause.accessFailure
    | "base_missing" => pure TypedCause.baseMissing
    | other => throw s!"invalid typed cause: {other}"
  pure {
    operationAssignment
    operationItem := ← j.getObjValAs? String "operation_item"
    itemRevision := ← j.getObjValAs? String "item_revision"
    role := ← parseOperationRole (← j.getObjValAs? String "role")
    runningNumber
    cause
    checkOrRule := ← j.getObjValAs? String "check_or_rule"
    failingTarget := ← j.getObjValAs? String "failing_target"
    evidenceDigest := ← j.getObjValAs? String "evidence_digest"
  }

private def parseHolderState (j : Json) : Except String HolderState := do
  pure {
    holderId := ← j.getObjValAs? String "holder_id"
    generation := ← j.getObjValAs? Nat "generation"
    attested := ← j.getObjValAs? Bool "attested"
    leaseExpiresEpochS := ← j.getObjValAs? Nat "lease_expires_epoch_s"
  }

private def parseActiveHolder (j : Json) : Except String ActiveHolder := do
  pure {
    holderId := ← j.getObjValAs? String "holder_id"
    generation := ← j.getObjValAs? Nat "generation"
  }

private def parseExistingClaim (j : Json) (g : PlanGraph) : Except String ExistingClaim := do
  let itemId ← j.getObjValAs? String "item_id"
  let _item ← match findItem g.items itemId with
    | some it => pure it
    | none => throw "unknown claim item"
  let operation ← parseOperationKey (← j.getObjVal? "operation")
  pure {
    itemId := itemId
    planDigest := ← j.getObjValAs? String "plan_digest"
    graphRevision := ← j.getObjValAs? Nat "graph_revision"
    holderId := ← j.getObjValAs? String "holder_id"
    holderGen := ← j.getObjValAs? Nat "holder_gen"
    operation := operation
    resolvedBase := ← parseResolvedBase (← j.getObjVal? "resolved_base")
    ended := ← j.getObjValAs? Bool "ended"
  }

private def parseChoiceDecisionClass (s : String) : ChoiceDecisionClass :=
  match s with
  | "approved" => .approved
  | "reserved" => .reserved
  | _ => .unknown

private def parseResultEndState (s : String) : ResultEndState :=
  match s with
  | "done" => .done
  | "failed" => .failed
  | "cancelled" => .cancelled
  | "indeterminate" => .indeterminate
  | _ => .unknown

private def parseLastLookup (s : String) : LastLookup :=
  match s with
  | "not_asked" => .notAsked
  | "confirmed_absent" => .confirmedAbsent
  | _ => .unknown

private def parseSavedOrder (j : Json) : Except String SavedOrder := do
  let itemKey : ItemKey := {
    goal := ← j.getObjValAs? String "goal"
    commission := ← j.getObjValAs? String "commission"
    revision := ← j.getObjValAs? String "revision"
  }
  let operation ← parseOperationKey (← j.getObjVal? "operation")
  pure {
    operation := operation
    idempotencyKey := ← j.getObjValAs? String "idempotency_key"
    itemId := ← j.getObjValAs? String "item_id"
    itemKey := itemKey
    planDigest := ← j.getObjValAs? String "plan_digest"
    graphRevision := ← j.getObjValAs? Nat "graph_revision"
    specSha256 := ← j.getObjValAs? String "spec_sha256"
    resolvedBase := ← parseResolvedBase (← j.getObjVal? "resolved_base")
    submissionState := ← parseSubmissionState (← j.getObjValAs? String "submission_state")
    workId := ← j.getObjValAs? String "work_id"
  }

private def handleGovValidateGraph (p : Json) : Except String Json := do
  let g ← parsePlanGraph (← p.getObjVal? "graph")
  match validateGraph g with
  | .ok () => pure (Json.mkObj [("valid", Json.bool true), ("error_code", Json.str "")])
  | .error e => pure (Json.mkObj [("valid", Json.bool false), ("error_code", Json.str e.code)])

private def operationKeyJson (key : OperationKey) : Json :=
  Json.mkObj [
    ("assignment", Json.str key.assignment), ("item", Json.str key.item),
    ("item_revision", Json.str key.itemRevision), ("role", Json.str key.role.word),
    ("running_number", Json.num key.runningNumber)]

private def ancestryJson (fact : AncestryFact) : Json :=
  Json.mkObj [
    ("repo", Json.str fact.repo), ("destination", Json.str fact.destination),
    ("landed_commit", Json.str fact.landedCommit), ("base_tip", Json.str fact.baseTip),
    ("verified", Json.bool fact.verified)]

private def resolvedBaseJson (base : ResolvedBase) : Json :=
  Json.mkObj [
    ("item_id", Json.str base.itemId), ("goal", Json.str base.itemKey.goal),
    ("commission", Json.str base.itemKey.commission), ("revision", Json.str base.itemKey.revision),
    ("operation", operationKeyJson base.operation), ("spec_sha256", Json.str base.specSha256),
    ("repo", Json.str base.repo), ("base_ref", Json.str base.baseRef), ("tip", Json.str base.tip),
    ("ancestry", Json.arr (base.ancestry.map ancestryJson).toArray)]

private def handleGovReadyAndChoose (p : Json) : Except String Json := do
  let g ← parsePlanGraph (← p.getObjVal? "graph")
  let evs ← parseLandingEvidences p
  let bases ← parseResolvedBases p
  let facts ← parseRequiredItemFactsList p "completion_facts"
  let claimedIds ← parseRequiredStrList p "claimed_ids"
  let permittedIds ← parseRequiredStrList p "permitted_ids"
  let valid := graphValid g
  let terminalIds := terminalIdsFromFacts g facts
  let ready := (g.items.filter fun it =>
    !(terminalIds.contains it.id) && !(claimedIds.contains it.id) &&
    (readyBaseFromFacts g facts bases it).isSome).map (fun it => Json.str it.id)
  let chosen := match readyAndChooseOnCommonBase g evs bases facts claimedIds permittedIds with
    | some (it, _) => it.id
    | none => ""
  pure (Json.mkObj [
    ("valid", Json.bool valid),
    ("ready_ids", Json.arr ready.toArray),
    ("chosen_id", Json.str chosen)
  ])

private def handleGovStepClaim (p : Json) : Except String Json := do
  let g ← parsePlanGraph (← p.getObjVal? "graph")
  let itemId ← p.getObjValAs? String "item_id"
  let operation ← parseOperationKey (← p.getObjVal? "operation")
  let evs ← parseLandingEvidences p
  let bases ← parseResolvedBases p
  let facts ← parseRequiredItemFactsList p "completion_facts"
  let permittedIds ← parseRequiredStrList p "permitted_ids"
  let existingClaims ← match p.getObjVal? "existing_claims" with
    | .ok (.arr xs) => xs.toList.mapM (parseExistingClaim · g)
    | .error _ => throw "missing existing_claims"
    | _ => throw "existing_claims must be an array"
  let failures ← match p.getObjVal? "failures" with
    | .ok (.arr xs) => xs.toList.mapM (parseFailureFact · operation true)
    | .error _ => throw "missing failures"
    | _ => throw "failures must be an array"
  let scheduledRetryKeys ← match p.getObjVal? "scheduled_retry_keys" with
    | .ok (.arr xs) => xs.toList.mapM parseOperationKey
    | .error _ => throw "missing scheduled_retry_keys"
    | _ => throw "scheduled_retry_keys must be an array"
  let nextFailure ← match p.getObjVal? "next_failure" with
    | .ok .null => pure none
    | .ok raw => pure (some (← parseFailureFact raw operation true))
    | .error _ => throw "missing next_failure"
  let dec := decideClaim {
    graph := g
    evidences := evs
    resolvedBases := bases
    completionFacts := facts
    permittedIds := permittedIds
    existingClaims := existingClaims
    itemId := itemId
    expectedGraphRevision := ← p.getObjValAs? Nat "expected_graph_revision"
    expectedPlanDigest := ← p.getObjValAs? String "expected_plan_digest"
    holder := ← parseHolderState (← p.getObjVal? "holder")
    activeHolder := ← parseActiveHolder (← p.getObjVal? "active_holder")
    nowEpochS := ← p.getObjValAs? Nat "now_epoch_s"
    eventId := ← p.getObjValAs? String "event_id"
    eventSeq := ← p.getObjValAs? Nat "event_seq"
    lastEventSeq := ← p.getObjValAs? Nat "last_event_seq"
    operation := operation
    failures := failures
    scheduledRetryKeys := scheduledRetryKeys
    nextFailure := nextFailure
    temporaryPlatformFault := (p.getObjValAs? Bool "temporary_platform_fault").toOption.getD false
    wakeTime := (p.getObjValAs? Nat "wake_time").toOption.getD 0
  }
  let missingField := if dec.errorCode == "missing_failure_fact" then
    [("missing_failure_running_number", Json.num dec.missingFailureRunningNumber)] else []
  pure (Json.mkObj ([
    ("granted", Json.bool dec.granted),
    ("takeover_applied", Json.bool dec.takeoverApplied),
    ("error_code", Json.str dec.errorCode),
    ("item_id", Json.str dec.itemId),
    ("operation_id", Json.str dec.operationId),
    ("graph_revision", Json.num dec.graphRevision),
    ("event_id", Json.str dec.eventId),
    ("resolved_base", dec.resolvedBase.map resolvedBaseJson |>.getD Json.null)
  ] ++ missingField))

private def parseMandateCommissionInput (p : Json) : Except String MandateCommissionInput := do
  let lookup ← parseMandateLookupState (← p.getObjValAs? String "lookup")
  let events ← parseMandateEvents p
  let mandateId ← p.getObjValAs? String "mandate_id"
  let grantVersion ← p.getObjValAs? Nat "grant_version"
  let commissionerId ← p.getObjValAs? String "commissioner_id"
  let modeChooserId ← p.getObjValAs? String "mode_chooser_id"
  let actionHeld ← p.getObjValAs? Bool "action_held"
  let requestedGoalRev ← p.getObjValAs? String "requested_goal_rev"
  let requestedSourceRepo := (p.getObjValAs? String "requested_source_repo").toOption.getD ""
  let requestedSourceIssue := (p.getObjValAs? Nat "requested_source_issue").toOption.getD 0
  let requestedSourceBodySha256 := (p.getObjValAs? String "requested_source_body_sha256").toOption.getD ""
  let requestedSnapshotSha256 := (p.getObjValAs? String "requested_snapshot_sha256").toOption.getD ""
  let requestedTenantId ← p.getObjValAs? String "requested_tenant_id"
  let requestedEnvironment ← p.getObjValAs? String "requested_environment"
  let requestedRepo ← p.getObjValAs? String "requested_repo"
  let requestedSourceRef ← p.getObjValAs? String "requested_source_ref"
  let requestedPreviewAccess ← match (p.getObjValAs? String "requested_preview_access").toOption with
    | some s => parsePreviewAccess s
    | none => pure .none
  let requestedEgressProfile ← match (p.getObjValAs? String "requested_egress_profile").toOption with
    | some s => parseEgressProfile s
    | none => pure .standard
  let requestedGithubApiAccess ← match (p.getObjValAs? String "requested_github_api_access").toOption with
    | some s => parseGithubApiAccess s
    | none => pure .none
  let requestedDeadlineEpochS ← p.getObjValAs? Nat "requested_deadline_epoch_s"
  let requestedTimeoutSeconds ← p.getObjValAs? Nat "requested_timeout_seconds"
  let requestedSeats ← p.getObjValAs? Nat "requested_seats"
  let requestedBriefBytes ← p.getObjValAs? Nat "requested_brief_bytes"
  let requestedDelegDepth ← p.getObjValAs? Nat "requested_deleg_depth"
  let requestedDelegChildren ← p.getObjValAs? Nat "requested_deleg_children"
  let childCeilingOpt := (p.getObjVal? "child_ceiling").toOption
  let hasChildCeiling := childCeilingOpt.isSome
  let childCeiling ←
    match childCeilingOpt with
    | some cc => parseChildCeilingValue cc
    | none => pure defaultChildCeiling
  let base ← parseCommissionCheckInput (← p.getObjVal? "base")
  pure {
    lookup, events, mandateId, grantVersion, commissionerId, modeChooserId, actionHeld,
    requestedGoalRev,
    requestedSourceRepo, requestedSourceIssue, requestedSourceBodySha256, requestedSnapshotSha256,
    requestedTenantId, requestedEnvironment, requestedRepo, requestedSourceRef,
    requestedPreviewAccess, requestedEgressProfile, requestedGithubApiAccess,
    requestedDeadlineEpochS, requestedTimeoutSeconds, requestedSeats, requestedBriefBytes,
    requestedDelegDepth, requestedDelegChildren, hasChildCeiling, childCeiling, base
  }

private def dispatchNextStepWord : DispatchNextStep → String
  | .none => "none"
  | .sendSameKey => "send_same_key"
  | .lookupByKey => "lookup_by_key"
  | .surfaceRejectedOrder => "surface_rejected_order"

private def handleGovStepDispatch (p : Json) : Except String Json := do
  let g ← parsePlanGraph (← p.getObjVal? "graph")
  let dispatchItemId ← p.getObjValAs? String "item_id"
  let operation ← parseOperationKey (← p.getObjVal? "operation")
  let evs ← parseLandingEvidences p
  let bases ← parseResolvedBases p
  let resolvedBase ← parseResolvedBase (← p.getObjVal? "resolved_base")
  let facts ← parseRequiredItemFactsList p "completion_facts"
  let permittedIds ← parseRequiredStrList p "permitted_ids"
  let existingClaim ← match p.getObjVal? "existing_claim" with
    | .ok .null => pure none
    | .ok j => pure (some (← parseExistingClaim j g))
    | .error _ => throw "missing existing_claim"
  let existingOrder ← match p.getObjVal? "existing_order" with
    | .ok .null => pure none
    | .ok j => pure (some (← parseSavedOrder j))
    | .error _ => throw "missing existing_order"
  let decisionClass := parseChoiceDecisionClass (← p.getObjValAs? String "decision_class")
  let dec := decideOrderDispatch {
    graph := g
    evidences := evs
    resolvedBases := bases
    resolvedBase := resolvedBase
    completionFacts := facts
    permittedIds := permittedIds
    existingClaim := existingClaim
    existingOrder := existingOrder
    lastLookup := parseLastLookup (← p.getObjValAs? String "last_lookup")
    itemId := dispatchItemId
    operation := operation
    idempotencyKey := ← p.getObjValAs? String "idempotency_key"
    specSha256 := ← p.getObjValAs? String "spec_sha256"
    authorityId := ← p.getObjValAs? String "authority_id"
    knownAuthorities := ← parseRequiredStrList p "known_authorities"
    approvalPlanDigest := ← p.getObjValAs? String "approval_plan_digest"
    approvalGraphRevision := ← p.getObjValAs? Nat "approval_graph_revision"
    permissionExpiresEpochS := ← p.getObjValAs? Nat "permission_expires_epoch_s"
    nowEpochS := ← p.getObjValAs? Nat "now_epoch_s"
    holder := ← parseHolderState (← p.getObjVal? "holder")
    activeHolder := ← parseActiveHolder (← p.getObjVal? "active_holder")
    mandateInput := ← parseMandateCommissionInput (← p.getObjVal? "mandate_input")
    decisionClass := decisionClass
  }
  pure (Json.mkObj [
    ("emit_order", Json.bool dec.emitOrder),
    ("idempotent_replay", Json.bool dec.idempotentReplay),
    ("next_step", Json.str (dispatchNextStepWord dec.nextStep)),
    ("error_code", Json.str dec.errorCode),
    ("operation_id", Json.str dec.operationId),
    ("work_id", Json.str dec.workId)
  ])

private def parseCompletionInput (p : Json) : Except String CompletionInput := do
  pure {
    proofRequirement := ← parseProofRequirement (← p.getObjValAs? String "proof_requirement")
    requireTaskOutput := (p.getObjValAs? Bool "require_task_output").toOption.getD true
    classification := ← parseTurnClassification (← p.getObjValAs? String "classification")
    exitCode := ← p.getObjValAs? Nat "exit_code"
    bindingValid := ← p.getObjValAs? Bool "binding_valid"
    evidenceSha256Valid := ← p.getObjValAs? Bool "evidence_sha256_valid"
    freshArtifactCount := ← p.getObjValAs? Nat "fresh_artifact_count"
    noopReasonNonEmpty := (p.getObjValAs? Bool "noop_reason_non_empty").toOption.getD false
    verdictVerified := (p.getObjValAs? Bool "verdict_verified").toOption.getD false
    landedVerified := (p.getObjValAs? Bool "landed_verified").toOption.getD false
    landingDestExact := (p.getObjValAs? Bool "landing_dest_exact").toOption.getD false
    resolvedRevNonEmpty := (p.getObjValAs? Bool "resolved_rev_non_empty").toOption.getD false
    workCancellingOrCancelled := (p.getObjValAs? Bool "work_cancelling_or_cancelled").toOption.getD false
  }

private def parseDeliveryAckInput (p : Json) : Except String DeliveryAckInput := do
  let evName ← p.getObjValAs? String "event"
  let event : AckEvent ← match evName with
    | "transport_wake" => pure .transportWake
    | "supervisor_ack" =>
        pure (.supervisorAck
          (← p.getObjValAs? String "ack_supervisor")
          (← p.getObjValAs? Nat "ack_gen")
          (← p.getObjValAs? Nat "ack_seq")
          (← p.getObjValAs? String "ack_result_id")
          (← p.getObjValAs? String "ack_work_id")
          (← p.getObjValAs? String "disposition"))
    | other => throw s!"invalid event: {other}"
  pure {
    receiptSupervisor := ← p.getObjValAs? String "receipt_supervisor"
    receiptSupervisorGen := ← p.getObjValAs? Nat "receipt_supervisor_gen"
    activeSupervisorGen := ← p.getObjValAs? Nat "active_supervisor_gen"
    receiptSeq := ← p.getObjValAs? Nat "receipt_seq"
    receiptResultId := ← p.getObjValAs? String "receipt_result_id"
    receiptWorkId := ← p.getObjValAs? String "receipt_work_id"
    lastAckedSeq := ← p.getObjValAs? Nat "last_acked_seq"
    committedResultId := ← p.getObjValAs? String "committed_result_id"
    committedWorkId := ← p.getObjValAs? String "committed_work_id"
    committedDisposition := ← p.getObjValAs? String "committed_disposition"
    event := event
  }

private def parseReceiptBinding (j : Json) : Except String ReceiptBinding := do
  pure {
    receiptId := ← j.getObjValAs? String "receipt_id"
    operation := ← parseOperationKey (← j.getObjVal? "operation")
    itemId := ← j.getObjValAs? String "item_id"
    workId := ← j.getObjValAs? String "work_id"
    resultId := ← j.getObjValAs? String "result_id"
  }

private def parseSavedResult (j : Json) : Except String SavedResult := do
  pure {
    receiptId := ← j.getObjValAs? String "receipt_id"
    operation := ← parseOperationKey (← j.getObjVal? "operation")
    itemId := ← j.getObjValAs? String "item_id"
    workId := ← j.getObjValAs? String "work_id"
    resultId := ← j.getObjValAs? String "result_id"
    resultDigest := ← j.getObjValAs? String "result_digest"
    endState := parseResultEndState (← j.getObjValAs? String "end_state")
    proofSatisfied := ← j.getObjValAs? Bool "proof_satisfied"
  }

private def handleGovResultTerminal (p : Json) : Except String Json := do
  let receiptId ← p.getObjValAs? String "receipt_id"
  let operationId ← p.getObjValAs? String "operation_id"
  let itemId ← p.getObjValAs? String "item_id"
  let workId ← p.getObjValAs? String "work_id"
  let resultId ← p.getObjValAs? String "result_id"
  let digest ← p.getObjValAs? String "result_digest"
  let ending := parseResultEndState (← p.getObjValAs? String "end_state")
  let exact := !receiptId.isEmpty && !operationId.isEmpty && !itemId.isEmpty &&
    !workId.isEmpty && !resultId.isEmpty && !digest.isEmpty
  pure (Json.mkObj [
    ("terminal", Json.bool (exact && resultEndIsTerminal ending)),
    ("terminal_state", Json.str ending.word)
  ])

private def handleGovStepResultAck (p : Json) : Except String Json := do
  let existingResult ← match p.getObjVal? "existing_result" with
    | .ok .null => pure none
    | .ok j => pure (some (← parseSavedResult j))
    | .error _ => throw "missing existing_result"
  let holder ← parseHolderState (← p.getObjVal? "holder")
  let claimHolderId ← p.getObjValAs? String "claim_holder_id"
  let claimHolderGen ← p.getObjValAs? Nat "claim_holder_gen"
  let dec := decideResultAndAck {
    holder := holder
    activeHolder := ← parseActiveHolder (← p.getObjVal? "active_holder")
    nowEpochS := ← p.getObjValAs? Nat "now_epoch_s"
    operation := ← parseOperationKey (← p.getObjVal? "operation")
    receiptId := ← p.getObjValAs? String "receipt_id"
    itemId := ← p.getObjValAs? String "item_id"
    workId := ← p.getObjValAs? String "work_id"
    resultId := ← p.getObjValAs? String "result_id"
    resultDigest := ← p.getObjValAs? String "result_digest"
    specSha256 := ← p.getObjValAs? String "spec_sha256"
    endState := parseResultEndState (← p.getObjValAs? String "end_state")
    savedOrder := ← parseSavedOrder (← p.getObjVal? "saved_order")
    receipt := ← parseReceiptBinding (← p.getObjVal? "receipt")
    existingResult := existingResult
    completionInput := ← parseCompletionInput (← p.getObjVal? "completion_input")
    ackInput := ← parseDeliveryAckInput (← p.getObjVal? "ack_input")
    claimHolderId := claimHolderId
    claimHolderGen := claimHolderGen
  }
  pure (Json.mkObj [
    ("save_result", Json.bool dec.saveResult),
    ("allow_ack", Json.bool dec.allowAck),
    ("idempotent_ack", Json.bool dec.idempotentAck),
    ("new_last_acked_seq", Json.num dec.newLastAckedSeq),
    ("terminal_state", Json.str dec.terminalState),
    ("proof_satisfied", Json.bool dec.proofSatisfied),
    ("error_code", Json.str dec.errorCode)
  ])

private def handleGovStepAckAuthority (p : Json) : Except String Json := do
  let claim ← p.getObjVal? "claim"
  let order ← p.getObjVal? "order"
  let result ← p.getObjVal? "result"
  let dec := decideAckAuthority {
    holder := ← parseHolderState (← p.getObjVal? "holder")
    activeHolder := ← parseActiveHolder (← p.getObjVal? "active_holder")
    nowEpochS := ← p.getObjValAs? Nat "now_epoch_s"
    expectedOperationId := ← p.getObjValAs? String "operation_id"
    expectedItemId := ← p.getObjValAs? String "item_id"
    expectedSpecSha256 := ← p.getObjValAs? String "spec_sha256"
    expectedItemKey := ← p.getObjValAs? String "expected_item_key"
    expectedReceiptId := ← p.getObjValAs? String "expected_receipt_id"
    claimItemKey := ← claim.getObjValAs? String "item_key"
    claimItemId := ← claim.getObjValAs? String "item_id"
    claimOperationId := ← claim.getObjValAs? String "operation_id"
    claimHolderId := ← claim.getObjValAs? String "holder_id"
    claimHolderGen := ← claim.getObjValAs? Nat "holder_gen"
    orderIdempotencyKey := ← order.getObjValAs? String "idempotency_key"
    orderItemKey := ← order.getObjValAs? String "item_key"
    orderItemId := ← order.getObjValAs? String "item_id"
    orderOperationId := ← order.getObjValAs? String "operation_id"
    orderSpecSha256 := ← order.getObjValAs? String "spec_sha256"
    orderWorkId := ← order.getObjValAs? String "work_id"
    orderSubmissionState := ← parseSubmissionState (← order.getObjValAs? String "submission_state")
    receiptId := ← result.getObjValAs? String "receipt_id"
    resultOperationId := ← result.getObjValAs? String "operation_id"
    resultItemId := ← result.getObjValAs? String "item_id"
    resultWorkId := ← result.getObjValAs? String "work_id"
    resultId := ← result.getObjValAs? String "result_id"
    resultDigest := ← result.getObjValAs? String "result_digest"
    endState := parseResultEndState (← result.getObjValAs? String "end_state")
  }
  pure (Json.mkObj [
    ("allow_ack", Json.bool dec.allowAck),
    ("error_code", Json.str dec.errorCode)
  ])

private def handleGovCompletionStep (operation : String) (p : Json) : Except String Json := do
  match operation with
  | "settle" =>
      let g ← parsePlanGraph (← p.getObjVal? "graph")
      let facts ← parseRequiredItemFactsList p "facts"
      let stored ← match p.getObjVal? "stored_acceptance" with
        | .ok .null => pure none
        | .ok raw => do
            let ids ← match raw.getObjVal? "item_digests" with
              | .ok (.arr xs) => xs.toList.mapM fun x => do
                  pure (← x.getObjValAs? String "item",
                    ← x.getObjValAs? String "revision",
                    ← x.getObjValAs? String "digest")
              | _ => throw "stored_acceptance.item_digests must be an array"
            pure (some {
              assignment := ← raw.getObjValAs? String "assignment"
              planDigest := ← raw.getObjValAs? String "plan_digest"
              graphRevision := ← raw.getObjValAs? Nat "graph_revision"
              itemDigests := ids
              cancelledItems := ← parseRequiredStrList raw "cancelled_items"
            })
        | .error _ => throw "missing stored_acceptance"
      let dec := settle g { storedAcceptance := stored } {
        facts := facts
        caretakerStatement := (p.getObjValAs? String "caretaker_statement").toOption.getD ""
      }
      pure (Json.mkObj [
        ("accepted", Json.bool dec.accepted), ("repeated", Json.bool dec.repeated),
        ("refused_items", Json.arr (dec.refusedItems.map Json.str).toArray),
        ("cancelled_items", Json.arr (dec.cancelledItems.map Json.str).toArray),
        ("error_code", Json.str dec.errorCode)
      ])
  | "disposition" =>
      let f ← parseRequiredItemFacts (← p.getObjVal? "fact")
      pure (Json.mkObj [("disposition", Json.str (dispositionWord (disposition f)))])
  | "block" =>
      let b ← parseBlockFact (← p.getObjVal? "block")
      pure (Json.mkObj [("valid", Json.bool (blockIsValid b))])
  | "retry" =>
      let key ← parseOperationKey (← p.getObjVal? "key")
      let failuresJson ← match p.getObjVal? "failures" with
        | .ok (.arr xs) => xs.toList.mapM (parseFailureFact · key false)
        | _ => throw "failures must be an array"
      let scheduled ← match p.getObjVal? "scheduled_retry_keys" with
        | .ok (.arr xs) => (xs.toList.mapM parseOperationKey).map (fun ks => ks.map retryIdentity)
        | .error _ => throw "missing scheduled_retry_keys"
        | _ => throw "scheduled_retry_keys must be an array"
      let next ← parseFailureFact (← p.getObjVal? "next_failure") key false
      let dec := nextAttemptDecision { failures := failuresJson, scheduledRetryAssignments := scheduled }
        key next (← p.getObjValAs? Bool "temporary_platform_fault")
        ((p.getObjValAs? Nat "wake_time").toOption.getD 0)
      pure (Json.mkObj [("decision", Json.str dec.word)])
  | "ready" =>
      let g ← parsePlanGraph (← p.getObjVal? "graph")
      let evs ← parseLandingEvidences p
      let bases ← parseResolvedBases p
      let facts ← parseRequiredItemFactsList p "facts"
      let claimed ← parseStrList p "claimed_ids"
      let permitted ← parseStrList p "permitted_ids"
      let selected := readyAndChooseOnCommonBase g evs bases facts claimed permitted
      match selected with
      | none => pure (Json.mkObj [("chosen_id", Json.str ""), ("base_tip", Json.str "")])
      | some (it, base) => pure (Json.mkObj [
          ("chosen_id", Json.str it.id), ("base_tip", Json.str base.tip)])
  | "results" =>
      let ops ← parseOperationFactsList p "operations"
      let key ← parseOperationKey (← p.getObjVal? "key")
      let resultId ← p.getObjValAs? String "result_id"
      let facts ← parseRequiredItemFacts (← p.getObjVal? "fact")
      pure (Json.mkObj [
        ("results_kept", Json.num ops.length),
        ("result_counted", Json.bool (resultAlreadyCounted ops key resultId)),
        ("delivery_satisfied", Json.bool (successfulWritingResult facts))
      ])
  | "order_base" =>
      let base ← parseResolvedBase (← p.getObjVal? "base")
      let claim : BoundClaim := {
        itemId := ← p.getObjValAs? String "item_id"
        operation := ← parseOperationKey (← p.getObjVal? "operation_key")
        planDigest := ← p.getObjValAs? String "plan_digest"
        graphRevision := ← p.getObjValAs? Nat "graph_revision"
        holderId := ← p.getObjValAs? String "holder_id"
        holderGeneration := ← p.getObjValAs? Nat "holder_generation"
        resolvedBase := ← parseResolvedBase (← p.getObjVal? "claim_base")
      }
      pure (Json.mkObj [("accepted", Json.bool (orderUsesClaimBase claim base
        (← p.getObjValAs? String "current_plan_digest")
        (← p.getObjValAs? Nat "current_graph_revision")))])
  | other => throw s!"invalid completion operation: {other}"

private def parseDutyKind : String → Except String DutyKind
  | "dispatch_order" => pure .dispatchOrder
  | "reconcile_order" => pure .reconcileOrder
  | "save_result" => pure .saveResult
  | "ack_receipt" => pure .ackReceipt
  | other => throw s!"invalid duty kind: {other}"

private def parseDutyStatus : String → Except String DutyStatus
  | "open" => pure .openDuty
  | "closed" => pure .closedDuty
  | other => throw s!"invalid duty status: {other}"

private def parseDuty (j : Json) : Except String Duty := do
  pure {
    dutyId := ← j.getObjValAs? String "duty_id"
    kind := ← parseDutyKind (← j.getObjValAs? String "kind")
    itemId := ← j.getObjValAs? String "item_id"
    operation := ← parseOperationKey (← j.getObjVal? "operation")
    status := ← parseDutyStatus (← j.getObjValAs? String "status")
  }

private def handleGovStepDuties (p : Json) : Except String Json := do
  let duties ← match p.getObjVal? "duties" with
    | .ok (.arr xs) => xs.toList.mapM parseDuty
    | .error _ => throw "missing duties"
    | _ => throw "duties must be an array"
  let closedDutyIds ← parseRequiredStrList p "closed_duty_ids"
  let surviving := (survivingOpenDuties duties closedDutyIds).map (fun d => Json.str d.dutyId)
  pure (Json.mkObj [("surviving_duty_ids", Json.arr surviving.toArray)])

private def parseAppliedEvent (e : Json) : Except String AppliedStreamEvent := do
  pure {
    sequence := ← e.getObjValAs? Nat "sequence"
    contentDigest := ← e.getObjValAs? String "content_digest"
    storedAnswer := ← e.getObjValAs? String "stored_answer"
  }

private def appliedEventJson (e : AppliedStreamEvent) : Json :=
  Json.mkObj [("sequence", Json.num e.sequence), ("content_digest", Json.str e.contentDigest),
    ("stored_answer", Json.str e.storedAnswer)]

private def handleGovStepEvent (p : Json) : Except String Json := do
  let initiativeId ← p.getObjValAs? String "initiative_id"
  let source ← p.getObjValAs? String "source"
  if initiativeId.isEmpty || source.isEmpty then
    throw "initiative_id and source are required for an event stream"
  let knownRaw ← match p.getObjVal? "known_events" with
    | .ok (.arr xs) => pure xs
    | _ => throw "known_events must be an array"
  let waitingRaw ← match p.getObjVal? "waiting_events" with
    | .ok (.arr xs) => pure xs
    | .error _ => pure #[]
    | _ => throw "waiting_events must be an array"
  let known ← knownRaw.toList.mapM parseAppliedEvent
  let waiting ← waitingRaw.toList.mapM parseAppliedEvent
  let dec := decideOrderedEvent
    (← p.getObjValAs? Nat "last_applied")
    (← p.getObjValAs? Nat "sequence")
    (← p.getObjValAs? String "content_digest") known waiting
    ((p.getObjValAs? String "incoming_answer").toOption.getD "")
  let word := match dec.decision with
    | .applied => "applied"
    | .storedAnswer => "stored_answer"
    | .waiting => "waiting"
    | .refused => "refused"
  pure (Json.mkObj [("initiative_id", Json.str initiativeId), ("source", Json.str source),
    ("decision", Json.str word), ("error_code", Json.str dec.errorCode),
    ("last_applied", Json.num dec.lastApplied), ("next_sequence", Json.num dec.nextSequence),
    ("stored_answer", Json.str dec.storedAnswer),
    ("applied_events", Json.arr (dec.appliedEvents.map appliedEventJson).toArray),
    ("waiting_events", Json.arr (dec.waitingEvents.map appliedEventJson).toArray)])

private def dispatchMethod (method : String) (params : Json) : Except String Json :=
  if method == "exec.admit" then handleAdmit params
  else if method == "exec.admission_step" then handleAdmissionStep params
  else if method == "exec.evaluate_completion" then handleCompletion params
  else if method == "exec.delivery_ack" then handleDeliveryAck params
  else if method == "exec.supervisor_register" then handleSupervisorRegister params
  else if method == "exec.cancel_step" then handleCancelStep params
  else if method == "exec.cancel_merge" then handleCancelMerge params
  else if method == "exec.observe_state" then handleObserveState params
  else if method == "exec.poll_obligation" then handlePollObligation params
  else if method == "exec.artifact_read_auth" then handleArtifactReadAuth params
  else if method == "exec.format_summary" then handleFormatSummary params
  else if method == "exec.commission_check" then handleCommissionCheck params
  else if method == "exec.mandate_commission_check" then handleMandateCommissionCheck params
  else if method == "exec.mandate_running_action" then handleMandateRunningAction params
  else if method == "exec.owed_duty_step" then handleOwedDutyStep params
  else if method == "exec.bounded_wait_step" then handleBoundedWaitStep params
  else if method == "exec.caretaker_health_step" then handleCaretakerHealthStep params
  else if method == "exec.caretaker_scoped_health_step" then handleCaretakerScopedHealthStep params
  else if method == "exec.caretaker_launch_step" then handleCaretakerLaunchStep params
  else if method == "exec.caretaker_lifecycle_step" then handleCaretakerLifecycleStep params
  else if method == "exec.caretaker_replacement_step" then handleCaretakerReplacementStep params
  else if method == "exec.caretaker_generation_fence" then handleCaretakerGenerationFence params
  else if method == "exec.caretaker_environment_isolation" then handleCaretakerEnvironmentIsolation params
  else if method == "exec.initiative_progress_step" then handleInitiativeProgressStep params
  else if method == "exec.visible_duty_step" then handleVisibleDutyStep params
  else if method == "exec.running_plan_step" then handleRunningPlanStep params
  else if method == "gov.validate_graph" then handleGovValidateGraph params
  else if method == "gov.ready_and_choose" then handleGovReadyAndChoose params
  else if method == "gov.step_claim" then handleGovStepClaim params
  else if method == "gov.step_dispatch" then handleGovStepDispatch params
  else if method == "gov.result_terminal" then handleGovResultTerminal params
  else if method == "gov.step_result_ack" then handleGovStepResultAck params
  else if method == "gov.step_ack_authority" then handleGovStepAckAuthority params
  else if method == "gov.step_duties" then handleGovStepDuties params
  else if method == "gov.step_event" then handleGovStepEvent params
  else if method == "gov.step_settle" then handleGovCompletionStep "settle" params
  else if method == "gov.step_retry" then handleGovCompletionStep "retry" params
  else if method == "gov.step_disposition" then handleGovCompletionStep "disposition" params
  else if method == "gov.step_block" then handleGovCompletionStep "block" params
  else if method == "gov.step_ready" then handleGovCompletionStep "ready" params
  else if method == "gov.step_results" then handleGovCompletionStep "results" params
  else if method == "gov.step_order_base" then handleGovCompletionStep "order_base" params
  else throw s!"unknown method: {method}"

private def handleLine (line : String) : Json × Bool :=
  match Json.parse line with
  | .error _ => (errResp Json.null (-32700) "Parse error", false)
  | .ok req =>
      let id := (req.getObjVal? "id").toOption.getD Json.null
      let ver := (req.getObjVal? "jsonrpc").toOption.bind (fun j => j.getStr?.toOption)
      let meth := (req.getObjVal? "method").toOption.bind (fun j => j.getStr?.toOption)
      match ver, meth with
      | some "2.0", some method =>
          let params := (req.getObjVal? "params").toOption.getD (Json.mkObj [])
          if method == "kernel.hello" then (okResp id helloJson, false)
          else if method == "kernel.shutdown" then (okResp id Json.null, true)
          else if method == "exec.admit" || method == "exec.admission_step" ||
                  method == "exec.evaluate_completion" || method == "exec.delivery_ack" ||
                  method == "exec.supervisor_register" || method == "exec.cancel_step" ||
                  method == "exec.cancel_merge" || method == "exec.observe_state" || method == "exec.poll_obligation" ||
                  method == "exec.artifact_read_auth" ||
                  method == "exec.format_summary" || method == "exec.commission_check" ||
                  method == "exec.mandate_commission_check" || method == "exec.mandate_running_action" ||
                  method == "exec.owed_duty_step" || method == "exec.bounded_wait_step" ||
                  method == "exec.caretaker_health_step" || method == "exec.caretaker_scoped_health_step" ||
                  method == "exec.caretaker_launch_step" || method == "exec.caretaker_lifecycle_step" ||
                  method == "exec.caretaker_replacement_step" ||
                  method == "exec.caretaker_generation_fence" || method == "exec.caretaker_environment_isolation" ||
                  method == "exec.initiative_progress_step" || method == "exec.visible_duty_step" ||
                  method == "exec.running_plan_step" || method == "gov.validate_graph" || method == "gov.ready_and_choose" ||
                  method == "gov.step_claim" || method == "gov.step_dispatch" ||
                  method == "gov.result_terminal" || method == "gov.step_result_ack" ||
                  method == "gov.step_ack_authority" || method == "gov.step_duties" ||
                  method == "gov.step_event" ||
                  method == "gov.step_settle" || method == "gov.step_retry" ||
                  method == "gov.step_disposition" || method == "gov.step_block" ||
                  method == "gov.step_ready" ||
                  method == "gov.step_results" || method == "gov.step_order_base" then
            match dispatchMethod method params with
            | .ok r => (okResp id r, false)
            | .error e => (errResp id (-32602) "Invalid params" (some e), false)
          else (errResp id (-32601) "Method not found" (some method), false)
      | _, _ => (errResp id (-32600) "Invalid Request", false)

private def replayFile (path : String) : IO UInt32 := do
  let raw ← IO.FS.readFile path
  match Json.parse raw with
  | .error e => IO.eprintln s!"parse error: {e}"; return 2
  | .ok doc =>
      match doc.getObjVal? "vectors" with
      | .ok (.arr vs) =>
          let mut passed : Nat := 0
          let mut failures : Array Json := #[]
          for v in vs do
            let id := (v.getObjValAs? String "id").toOption.getD "unknown"
            let method := (v.getObjValAs? String "method").toOption.getD ""
            let params := (v.getObjVal? "params").toOption.getD (Json.mkObj [])
            let expected := (v.getObjVal? "expected").toOption.getD Json.null
            let expectedError := (v.getObjValAs? String "expected_error").toOption
            match dispatchMethod method params with
            | .ok got =>
                match expectedError with
                | some wantError =>
                    failures := failures.push (Json.mkObj [
                      ("id", Json.str id), ("got", got), ("expected_error", Json.str wantError)])
                | none =>
                    if got.compress == expected.compress then
                      passed := passed + 1
                    else
                      failures := failures.push (Json.mkObj [
                        ("id", Json.str id), ("got", got), ("expected", expected)])
            | .error e =>
                match expectedError with
                | some wantError =>
                    if e == wantError then
                      passed := passed + 1
                    else
                      failures := failures.push (Json.mkObj [
                        ("id", Json.str id), ("error", Json.str e),
                        ("expected_error", Json.str wantError)])
                | none =>
                    failures := failures.push (Json.mkObj [("id", Json.str id), ("error", Json.str e)])
          let summary := Json.mkObj [
            ("total", Json.num vs.size),
            ("passed", Json.num passed),
            ("failures", Json.arr failures)
          ]
          IO.println summary.compress
          return (if failures.size == 0 then 0 else 1)
      | _ => IO.eprintln "vectors must be an array"; return 2

partial def serve (stdin : IO.FS.Stream) (stdout : IO.FS.Stream) : IO Unit := do
  let line ← stdin.getLine
  if line.isEmpty then return
  let t := line.trimAscii.toString
  if t.isEmpty then
    serve stdin stdout
  else
    let (resp, stop) := handleLine t
    stdout.putStrLn resp.compress
    stdout.flush
    if stop then return
    serve stdin stdout

def main (args : List String) : IO UInt32 := do
  match args with
  | ["--version"] => IO.println helloJson.compress; return 0
  | ["--replay", path] => replayFile path
  | [] => serve (← IO.getStdin) (← IO.getStdout); return 0
  | _ => IO.eprintln "usage: fleet-generic-exec-kernel [--version | --replay <vectors.json>]"; return 2
