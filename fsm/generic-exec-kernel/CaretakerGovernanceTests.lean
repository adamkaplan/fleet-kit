import CaretakerGovernance
namespace CaretakerGovernanceTests
open CaretakerGovernance GenericExecKernel

private def ident : CaretakerIdentity := { tenant := "acme", environment := "staging", repo := "acme-org/widget-service" }
private def service : ServiceIsolation := {
  identity := ident, serviceId := "caretaker-service", holderId := "holder-9", holderGeneration := 9,
  endpoint := "staging-api", repository := ident.repo, landingDestination := "refs/heads/staging",
  queueName := "queue-1", blobNamespace := "blob-1", supervisorId := "supervisor-1",
  charterId := "charter-1", epicId := "epic-1", childLanding := "refs/heads/child",
  registrationId := "runtime-9" }
private def permission : SavedPermission := {
  readable := true, present := true, permissionId := "permission-1", state := "active",
  initiativeId := "initiative-1", itemKey := "item-A", planDigest := "plan-1",
  operationId := "operation-1", graphRevision := 4, grantVersion := 2, identity := ident,
  expiresEpochS := 100, approvedAreas := ["cmd"], maxReplacements := some 3,
  allowedEndpoints := [service.endpoint], allowedRepos := [ident.repo],
  allowedLandingDestinations := [service.landingDestination], allowedQueues := [service.queueName],
  allowedBlobs := [service.blobNamespace], allowedSupervisors := [service.supervisorId],
  allowedCharters := [service.charterId], allowedEpics := [service.epicId],
  allowedChildLandings := [service.childLanding] }
private def lease : SavedLease := {
  readable := true, present := true, permissionId := permission.permissionId,
  grantVersion := permission.grantVersion, identity := ident, holderId := service.holderId,
  holderGeneration := service.holderGeneration, expiresEpochS := 80, registrationId := service.registrationId }
private def charter : Charter := { objective := "ship", keyResults := [.open], readable := true }
private def launch : LaunchInput := {
  role := .repo, identity := ident, grantIdentity := ident, key := ident.repo,
  initiativeId := permission.initiativeId, itemKey := permission.itemKey,
  planDigest := permission.planDigest, operationId := permission.operationId,
  graphRevision := permission.graphRevision, approvedAreas := ["cmd/floor-controller"], charter,
  factsReadable := true, registry := [], expectedPermissionId := permission.permissionId,
  expectedGrantVersion := permission.grantVersion, savedPermission := permission,
  savedLease := lease, service, requestKey := "request-1", nowEpochS := 10 }
private def oldLive : LiveCaretaker := {
  role := .repo, identity := ident, initiativeId := launch.initiativeId, itemKey := launch.itemKey,
  planDigest := launch.planDigest, operationId := launch.operationId,
  graphRevision := launch.graphRevision, approvedAreas := launch.approvedAreas, charter,
  permissionId := permission.permissionId, grantVersion := permission.grantVersion,
  serviceId := service.serviceId, holderId := service.holderId, endpoint := service.endpoint,
  repository := service.repository, landingDestination := service.landingDestination,
  registrationId := "registration-1", generation := 1, status := .live,
  requestKey := "request-1" }

-- Authoritative constructor/error anchors. Each identifier is backed by a vector.
def roleAnchor : CaretakerRole → String
  | .repo => "launch_repo_valid" | .lane => "launch_lane_valid"
  | .malformed => "launch_malformed_role_refused"
def effectAnchor : FencedEffect → String
  | .initialRegister => "generation_initial_register_exact" | .takeover => "generation_takeover_exact"
  | .ack => "generation_old_ack_refused" | .send => "generation_old_send_refused"
  | .retire => "generation_old_retire_refused" | .replace => "generation_old_replace_refused"
def lifecycleAnchor : CaretakerLifecycleDecision → String
  | .running => "lifecycle_running" | .sleep => "lifecycle_repo_sleeps" | .retire => "lifecycle_lane_retires"
def visibilityAnchor : VisibilityFact → String
  | .absent => "visible_duty_absent_not_absence" | .unreadable => "visible_duty_unreadable_opens_once"
  | .unknown => "visible_duty_unknown_opens" | .resolved => "visible_duty_resolution_closes"

private def withoutUnreadable (x : LaunchInput) : LaunchDecision :=
  if !launchScopeComplete x then
    if x.role == .malformed then .refused "malformed_role" else .refused "malformed_launch"
  else match x.registry.find? (replayScope x) with
  | some old => if exactSavedContent x old then .replayed old.generation old.registrationId old.status
                else .refused "request_key_content_conflict"
  | none => if !serviceIsolationValid x then .refused "caretaker_environment_mismatch"
            else if !savedPermissionValid x then .refused "permission_refused"
            else if !x.savedLease.readable then .refused "lease_unreadable"
            else if !launchLeaseValid x then .refused "lease_refused"
            else if x.registry.any (sameLiveCoordinate x) then .refused "initiative_item_revision_live"
            else if x.registry.any (conflictingLiveArea x) then .refused "approved_area_overlap"
            else .launched (scopedHistoryMax x + 1) x.service.registrationId

private def withoutOverlap (x : LaunchInput) : LaunchDecision :=
  if !x.factsReadable then .refused "registry_unreadable"
  else if !launchScopeComplete x then
    if x.role == .malformed then .refused "malformed_role" else .refused "malformed_launch"
  else match x.registry.find? (replayScope x) with
  | some old => if exactSavedContent x old then .replayed old.generation old.registrationId old.status
                else .refused "request_key_content_conflict"
  | none => if !serviceIsolationValid x then .refused "caretaker_environment_mismatch"
            else if !savedPermissionValid x then .refused "permission_refused"
            else if !x.savedLease.readable then .refused "lease_unreadable"
            else if !launchLeaseValid x then .refused "lease_refused"
            else if x.registry.any (sameLiveCoordinate x) then .refused "initiative_item_revision_live"
            else .launched (scopedHistoryMax x + 1) x.service.registrationId

private theorem mutant_unreadable_fails :
    decideCaretakerLaunch { launch with factsReadable := false } = .refused "registry_unreadable" ∧
    withoutUnreadable { launch with factsReadable := false } = .launched 1 service.registrationId := by
  native_decide
private theorem mutant_overlap_fails :
    let other := { oldLive with initiativeId := "initiative-2", itemKey := "item-B", requestKey := "other" }
    decideCaretakerLaunch { launch with registry := [other] } = .refused "approved_area_overlap" ∧
    withoutOverlap { launch with registry := [other] } = .launched 1 service.registrationId := by
  native_decide
private theorem mutant_overlap_control : withoutOverlap launch = .launched 1 service.registrationId := by native_decide

private def replacement : ReplacementInput := {
  enabled := true, replacementCount := 1, currentGeneration := 2, observedGeneration := 2,
  live := true, successor := none, healthAction := .surfaceDead, replacementTrigger := true,
  factsReadable := true, reconciled := true, identity := ident,
  expectedPermissionId := permission.permissionId, expectedGrantVersion := permission.grantVersion,
  savedPermission := permission, savedLease := lease, recordIdentity := ident, requestedIdentity := ident,
  initiativeId := permission.initiativeId, itemKey := permission.itemKey,
  planDigest := permission.planDigest, operationId := permission.operationId,
  graphRevision := permission.graphRevision, approvedAreas := launch.approvedAreas,
  charterKey := "charter-1", requestKey := "replace-1", sourceEvent := "event-1",
  runtimeIdentity := "runtime-9", service, nowEpochS := 10 }

private def withoutReplacementRead (x : ReplacementInput) : ReplacementDecision :=
  if !x.enabled then .refused "replacement_disabled"
  else if !x.reconciled then .refused "replacement_unreconciled"
  else if !replacementScopeComplete x then .refused "malformed_replacement"
  else match x.successor.filter (replacementReplayKey x) with
  | some old => if matchingReplacementReplay x old then .replayed old.successorGeneration x.replacementCount old.registrationId
                else .refused "replacement_replay_conflict"
  | none => if !sameScope x.service.identity x.recordIdentity || x.service.repository != x.recordIdentity.repo ||
                x.runtimeIdentity != x.service.registrationId then .refused "caretaker_environment_mismatch"
            else if x.currentGeneration == 0 || x.observedGeneration != x.currentGeneration || !x.live then .refused "stale_caretaker_generation"
            else if !replacementPermissionValid x then .refused "replacement_not_granted"
            else if !x.savedLease.readable then .refused "lease_unreadable"
            else if !replacementLeaseValid x then .refused "lease_refused"
            else if !replaceableHealth x.healthAction || !x.replacementTrigger then .refused "replacement_not_eligible"
            else if x.replacementCount >= x.savedPermission.maxReplacements.getD 0 then .refused "replacement_cap_reached"
            else .spawn x.sourceEvent (x.currentGeneration + 1) (x.replacementCount + 1) x.recordIdentity x.charterKey x.service.registrationId

private def withoutGenerationFence (x : ReplacementInput) : ReplacementDecision :=
  if !x.enabled then .refused "replacement_disabled"
  else if !x.factsReadable then .refused "replacement_facts_unreadable"
  else if !x.reconciled then .refused "replacement_unreconciled"
  else if !replacementScopeComplete x then .refused "malformed_replacement"
  else match x.successor.filter (replacementReplayKey x) with
  | some old => if matchingReplacementReplay x old then .replayed old.successorGeneration x.replacementCount old.registrationId
                else .refused "replacement_replay_conflict"
  | none => if !sameScope x.service.identity x.recordIdentity || x.service.repository != x.recordIdentity.repo ||
                x.runtimeIdentity != x.service.registrationId then .refused "caretaker_environment_mismatch"
            else if !replacementPermissionValid x then .refused "replacement_not_granted"
            else if !x.savedLease.readable then .refused "lease_unreadable"
            else if !replacementLeaseValid x then .refused "lease_refused"
            else if !replaceableHealth x.healthAction || !x.replacementTrigger then .refused "replacement_not_eligible"
            else if x.replacementCount >= x.savedPermission.maxReplacements.getD 0 then .refused "replacement_cap_reached"
            else .spawn x.sourceEvent (x.currentGeneration + 1) (x.replacementCount + 1) x.recordIdentity x.charterKey x.service.registrationId

private theorem mutant_replacement_unreadable_fails :
    decideCaretakerReplacement { replacement with factsReadable := false } = .refused "replacement_facts_unreadable" ∧
    withoutReplacementRead { replacement with factsReadable := false } =
      .spawn "event-1" 3 2 ident "charter-1" service.registrationId := by native_decide
private theorem mutant_replacement_generation_fails :
    decideCaretakerReplacement { replacement with observedGeneration := 1 } = .refused "stale_caretaker_generation" ∧
    withoutGenerationFence { replacement with observedGeneration := 1 } =
      .spawn "event-1" 3 2 ident "charter-1" service.registrationId := by native_decide
private theorem replacement_read_and_generation_controls :
    withoutReplacementRead replacement = .spawn "event-1" 3 2 ident "charter-1" service.registrationId ∧
    withoutGenerationFence replacement = .spawn "event-1" 3 2 ident "charter-1" service.registrationId := by native_decide

private def fence : GenerationFenceInput := {
  hasCurrent := true, activeGeneration := 2, requestGeneration := 1,
  activeRegistration := "rid-2", requestRegistration := "rid-2", recordIdentity := ident,
  requestIdentity := ident, takeoverEligible := false, expectedGeneration := 2,
  replacedRegistrationIds := [], idempotentReplay := false, effect := .send }
private def withoutStaleFence (x : GenerationFenceInput) : FencedDecision :=
  if !sameScope x.recordIdentity x.requestIdentity || x.requestRegistration.isEmpty || !identityComplete x.recordIdentity then .refused "stale_registration_identity"
  else if x.replacedRegistrationIds.contains x.requestRegistration then .refused "stale_registration_identity"
  else if !x.hasCurrent then if x.effect == .initialRegister && x.activeGeneration == 0 && x.activeRegistration.isEmpty && x.requestGeneration == 1 then .allowInitial 1 else .refused "future_or_unregistered_generation"
  else if x.activeGeneration == 0 then .refused "stale_caretaker_generation"
  else if x.requestGeneration > x.activeGeneration then if x.effect == .takeover && x.takeoverEligible && x.expectedGeneration == x.activeGeneration && x.requestGeneration == x.activeGeneration + 1 then .allowTakeover x.requestGeneration else .refused "future_or_unregistered_generation"
  else if x.requestRegistration == x.activeRegistration then if x.idempotentReplay then .idempotentCurrent x.activeGeneration else .allowCurrent x.activeGeneration
  else if x.effect == .takeover && x.takeoverEligible && x.expectedGeneration == x.activeGeneration then .allowTakeover (x.activeGeneration + 1)
  else .refused "registration_identity_mismatch"
private theorem mutant_old_generation_fails :
    decideGenerationFence fence = .refused "stale_caretaker_generation" ∧
    withoutStaleFence fence = .allowCurrent 2 := by native_decide

private def isolation : EnvironmentIsolationInput := {
  service, requested := ident, granted := ident, expectedPermissionId := permission.permissionId,
  expectedGrantVersion := permission.grantVersion, savedPermission := permission, savedLease := lease,
  initiativeId := permission.initiativeId, itemKey := permission.itemKey, planDigest := permission.planDigest,
  operationId := permission.operationId, graphRevision := permission.graphRevision,
  approvedAreas := launch.approvedAreas, generation := 2, registration := service.registrationId, nowEpochS := 10 }

private def permissionWithoutEndpoint (p : SavedPermission) (b : PermissionBinding) : Bool :=
  p.readable && p.present && p.state == "active" && !p.permissionId.isEmpty &&
  p.permissionId == b.expectedPermissionId && p.grantVersion > 0 &&
  p.grantVersion == b.expectedGrantVersion && p.initiativeId == b.initiativeId &&
  p.itemKey == b.itemKey && p.planDigest == b.planDigest && p.operationId == b.operationId &&
  p.graphRevision == b.graphRevision && sameScope p.identity b.identity && p.expiresEpochS > b.nowEpochS &&
  areasSubset b.approvedAreas p.approvedAreas && p.allowedRepos.contains b.repository &&
  p.allowedLandingDestinations.contains b.landingDestination && p.allowedQueues.contains b.queueName &&
  p.allowedBlobs.contains b.blobNamespace && p.allowedSupervisors.contains b.supervisorId &&
  p.allowedCharters.contains b.charterId && p.allowedEpics.contains b.epicId &&
  p.allowedChildLandings.contains b.childLanding
private def permissionWithoutRepo (p : SavedPermission) (b : PermissionBinding) : Bool :=
  p.readable && p.present && p.state == "active" && !p.permissionId.isEmpty &&
  p.permissionId == b.expectedPermissionId && p.grantVersion > 0 && p.grantVersion == b.expectedGrantVersion &&
  p.initiativeId == b.initiativeId && p.itemKey == b.itemKey && p.planDigest == b.planDigest &&
  p.operationId == b.operationId && p.graphRevision == b.graphRevision && sameScope p.identity b.identity &&
  p.expiresEpochS > b.nowEpochS && areasSubset b.approvedAreas p.approvedAreas &&
  p.allowedEndpoints.contains b.endpoint && p.allowedLandingDestinations.contains b.landingDestination &&
  p.allowedQueues.contains b.queueName && p.allowedBlobs.contains b.blobNamespace &&
  p.allowedSupervisors.contains b.supervisorId && p.allowedCharters.contains b.charterId &&
  p.allowedEpics.contains b.epicId && p.allowedChildLandings.contains b.childLanding
private def permissionWithoutDestination (p : SavedPermission) (b : PermissionBinding) : Bool :=
  p.readable && p.present && p.state == "active" && !p.permissionId.isEmpty &&
  p.permissionId == b.expectedPermissionId && p.grantVersion > 0 && p.grantVersion == b.expectedGrantVersion &&
  p.initiativeId == b.initiativeId && p.itemKey == b.itemKey && p.planDigest == b.planDigest &&
  p.operationId == b.operationId && p.graphRevision == b.graphRevision && sameScope p.identity b.identity &&
  p.expiresEpochS > b.nowEpochS && areasSubset b.approvedAreas p.approvedAreas &&
  p.allowedEndpoints.contains b.endpoint && p.allowedRepos.contains b.repository &&
  p.allowedQueues.contains b.queueName && p.allowedBlobs.contains b.blobNamespace &&
  p.allowedSupervisors.contains b.supervisorId && p.allowedCharters.contains b.charterId &&
  p.allowedEpics.contains b.epicId && p.allowedChildLandings.contains b.childLanding

private def isolateWithPermission (valid : SavedPermission → PermissionBinding → Bool)
    (x : EnvironmentIsolationInput) : IsolationDecision :=
  if !identityComplete x.service.identity || !sameScope x.service.identity x.requested ||
      !sameScope x.requested x.granted || x.service.repository != x.service.identity.repo then .refused "caretaker_environment_mismatch"
  else if x.generation == 0 || x.registration.isEmpty || x.registration != x.service.registrationId then .refused "malformed_isolation"
  else if !valid x.savedPermission (isolationBinding x) then .refused "permission_refused"
  else if !x.savedLease.readable then .refused "lease_unreadable"
  else if !leaseValid x.savedLease x.savedPermission x.service x.requested x.nowEpochS then .refused "lease_refused"
  else .allowed (isolationKey x.granted x.generation x.registration)

private def withoutScopeIsolation (x : EnvironmentIsolationInput) : IsolationDecision :=
  if x.generation == 0 || x.registration.isEmpty || x.registration != x.service.registrationId then .refused "malformed_isolation"
  else if !permissionValid x.savedPermission (isolationBinding x) then .refused "permission_refused"
  else if !x.savedLease.readable then .refused "lease_unreadable"
  else if !leaseValid x.savedLease x.savedPermission x.service x.requested x.nowEpochS then .refused "lease_refused"
  else .allowed (isolationKey x.granted x.generation x.registration)

private def badEndpoint := { isolation with service := { service with endpoint := "other" } }
private def badRepo := { isolation with savedPermission := { permission with allowedRepos := [] } }
private def badDestination := { isolation with service := { service with landingDestination := "other" } }
private def badEnvironment := { isolation with granted := { ident with environment := "production" } }
private theorem resource_and_scope_mutants_are_anchored :
    decideEnvironmentIsolation badEndpoint = .refused "permission_refused" ∧
    isolateWithPermission permissionWithoutEndpoint badEndpoint = .allowed (isolationKey ident 2 service.registrationId) ∧
    decideEnvironmentIsolation badRepo = .refused "permission_refused" ∧
    isolateWithPermission permissionWithoutRepo badRepo = .allowed (isolationKey ident 2 service.registrationId) ∧
    decideEnvironmentIsolation badDestination = .refused "permission_refused" ∧
    isolateWithPermission permissionWithoutDestination badDestination = .allowed (isolationKey ident 2 service.registrationId) ∧
    decideEnvironmentIsolation badEnvironment = .refused "caretaker_environment_mismatch" ∧
    withoutScopeIsolation badEnvironment = .allowed (isolationKey { ident with environment := "production" } 2 service.registrationId) := by native_decide
private theorem resource_controls_pass :
    isolateWithPermission permissionWithoutEndpoint isolation = .allowed (isolationKey ident 2 service.registrationId) ∧
    isolateWithPermission permissionWithoutRepo isolation = .allowed (isolationKey ident 2 service.registrationId) ∧
    isolateWithPermission permissionWithoutDestination isolation = .allowed (isolationKey ident 2 service.registrationId) ∧
    withoutScopeIsolation isolation = .allowed (isolationKey ident 2 service.registrationId) := by native_decide

private theorem path_overlap_is_component_aware :
    areaOverlaps "cmd" "cmd/floor-controller" = true ∧
    areaOverlaps "cmd/floor-controller" "cmd" = true ∧
    areaOverlaps "cmd" "cmd" = true ∧
    areaOverlaps "cmd" "cmdline" = false ∧
    areaOverlaps "cmd/a" "cmd/b" = false := by native_decide

private theorem stale_fence_new_action_table :
    decideGenerationFence fence = .refused "stale_caretaker_generation" ∧
    decideGenerationFence { fence with requestGeneration := 2, requestRegistration := "rid-2", effect := .ack } = .allowCurrent 2 ∧
    decideGenerationFence { fence with requestGeneration := 2, requestRegistration := "rid-2", effect := .ack, idempotentReplay := true } = .idempotentCurrent 2 := by native_decide

end CaretakerGovernanceTests
