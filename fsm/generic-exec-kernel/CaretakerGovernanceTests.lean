import CaretakerGovernance

/-! Mutation anchors for step 3a.  These intentionally broken one-line policies are tests only. -/
namespace CaretakerGovernanceTests

open CaretakerGovernance GenericExecKernel

private def acme : CaretakerIdentity :=
  { tenant := "acme", environment := "staging", repo := "acme-org/widget-service" }

private def charter : Charter :=
  { objective := "Ship widget", keyResults := [.open], readable := true }

private def liveRepo : LiveCaretaker :=
  { role := .repo, identity := acme, epicId := "", registrationId := "rid-1",
    status := .live, requestKey := "existing" }

private def validLaunch : LaunchInput :=
  { role := .repo, identity := acme, grantIdentity := acme, key := acme.repo,
    epicId := "", charter := charter, registry := [], epics := [], requestKey := "new" }

/-- Every role must be represented explicitly; adding a constructor breaks this total table. -/
def roleAnchor : CaretakerRole → String
  | .repo => "launch_repo_valid"
  | .lane => "launch_lane_valid_disjoint_p0"
  | .malformed => "launch_malformed_role_refused"

/-- Every fenced effect must be represented explicitly; adding one breaks compilation here. -/
def effectAnchor : FencedEffect → String
  | .initialRegister => "generation_initial_register_exact"
  | .takeover => "generation_larger_takeover_exact"
  | .ack => "generation_old_ack_after_successor_refused"
  | .send => "generation_old_send_after_successor_refused"
  | .retire => "generation_retire_scope"
  | .replace => "generation_old_replace_after_successor_refused"

private def duplicateRepoMutant (x : LaunchInput) : LaunchDecision :=
  if !requestWellFormed x then .refused "malformed_launch" else .launched 1 x.requestKey
private def noCharterMutant (x : LaunchInput) : LaunchDecision :=
  if !x.requestKey.isEmpty then .launched 1 x.requestKey else .refused "malformed_launch"
private def overlapAreaMutant : Bool := true
private def unreadableReplacementMutant (x : ReplacementInput) : ReplacementDecision :=
  .spawn x.sourceEvent (x.currentGeneration + 1) (x.replacementCount + 1) x.recordIdentity x.charterKey
private def staleGenerationReplacementMutant (x : ReplacementInput) : ReplacementDecision :=
  .spawn x.sourceEvent (x.currentGeneration + 1) (x.replacementCount + 1) x.recordIdentity x.charterKey
private def oldGenerationMutant (x : GenerationFenceInput) : FencedDecision :=
  .idempotentCurrent x.requestGeneration
private def environmentEqualityMutant : Bool := true
private def independentHealthMutant (_x : CaretakerHealthInput) : CaretakerHealthDecision :=
  { action := .surfaceDead, reason := "independent_mutant" }

private def duplicateInput := { validLaunch with registry := [liveRepo] }
theorem mutant_duplicate_repo_fails_anchor :
    decideCaretakerLaunch duplicateInput = .refused "repo_caretaker_exists" ∧
    duplicateRepoMutant duplicateInput = .launched 1 "new" := by decide

theorem mutant_remove_charter_fails_anchor :
    decideCaretakerLaunch { validLaunch with charter := { charter with readable := false } } =
      .refused "malformed_launch" ∧
    noCharterMutant { validLaunch with charter := { charter with readable := false } } =
      .launched 1 "new" := by decide

private def overlapEpics : List EpicFact := [
  { id := "a", repo := acme.repo, environment := acme.environment, tenant := acme.tenant,
    priority := "P0", areas := ["api"] },
  { id := "b", repo := acme.repo, environment := acme.environment, tenant := acme.tenant,
    priority := "P0", areas := ["api"] } ]
private def laneOverlapInput : LaunchInput :=
  { validLaunch with role := .lane, key := (acme.repo ++ "#a"), epicId := "a", epics := overlapEpics }
theorem mutant_allow_overlap_fails_anchor :
    decideCaretakerLaunch laneOverlapInput = .refused "lane_areas_not_disjoint_p0" ∧
    overlapAreaMutant = true := by decide

private def replacement : ReplacementInput := {
  enabled := true, replacementCount := 0, replacementCap := 2,
  currentGeneration := 1, observedGeneration := 1, live := true, successor := none,
  healthAction := .surfaceDead, replacementTrigger := true, factsReadable := true,
  reconciled := true, authorityGranted := true, permissionRecordPresent := true,
  recordIdentity := acme, requestedIdentity := acme, charterKey := "charter-1",
  sourceEvent := "event-1", runtimeIdentity := "runtime-1"
}

theorem mutant_unreadable_spawn_fails_anchor :
    decideCaretakerReplacement { replacement with factsReadable := false } =
      .refused "replacement_facts_unreadable" ∧
    unreadableReplacementMutant { replacement with factsReadable := false } =
      .spawn "event-1" 2 1 acme "charter-1" := by decide

theorem mutant_stale_spawn_fails_anchor :
    decideCaretakerReplacement { replacement with observedGeneration := 0 } =
      .refused "stale_caretaker_generation" ∧
    staleGenerationReplacementMutant { replacement with observedGeneration := 0 } =
      .spawn "event-1" 2 1 acme "charter-1" := by decide

private def oldFence : GenerationFenceInput := {
  hasCurrent := true, activeGeneration := 2, requestGeneration := 1,
  activeRegistration := "rid-2", requestRegistration := "rid-1",
  recordIdentity := acme, requestIdentity := acme, takeoverEligible := false,
  expectedGeneration := 2, replacedRegistrationIds := [], effect := .send
}
theorem mutant_old_generation_fails_anchor :
    decideGenerationFence oldFence = .refused "stale_caretaker_generation" ∧
    oldGenerationMutant oldFence = .idempotentCurrent 1 := by decide

private def prod : CaretakerIdentity := { acme with environment := "production" }
theorem mutant_environment_equality_fails_anchor :
    sameScope acme prod = false ∧ isolationKey acme 2 "rid-2" ≠ isolationKey prod 2 "rid-2" ∧
    environmentEqualityMutant = true := by decide

private def healthy : CaretakerHealthInput := {
  retiredOnOrder := false, readOk := true, readFailedSince := 0, state := "running",
  errorCode := "", now := 1, grantDeadline := 10, backoffSince := 0,
  readGraceSeconds := 10, backoffGraceSeconds := 30
}
theorem mutant_independent_health_fails_anchor :
    decideCaretakerHealth healthy = { action := .none, reason := "caretaker_active" } ∧
    (independentHealthMutant healthy).action = .surfaceDead := by decide

end CaretakerGovernanceTests
