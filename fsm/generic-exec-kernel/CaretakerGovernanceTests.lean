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
  readable := true, present := true, identity := ident, holderId := service.holderId,
  holderGeneration := service.holderGeneration, expiresEpochS := 80,
  serviceRegistrationId := service.registrationId }
private def charter : Charter := { objective := "ship", keyResults := [.open], readable := true }
private def launch : LaunchInput := {
  role := .repo, identity := ident, grantIdentity := ident, key := ident.repo,
  initiativeId := permission.initiativeId, itemKey := permission.itemKey,
  planDigest := permission.planDigest, operationId := permission.operationId,
  graphRevision := permission.graphRevision, approvedAreas := ["cmd/floor-controller"], charter,
  factsReadable := true, registry := [], expectedPermissionId := permission.permissionId,
  expectedGrantVersion := permission.grantVersion, savedPermission := permission,
  savedLease := lease, service, caretakerRegistrationId := "caretaker-1",
  requestKey := "request-1", nowEpochS := 10 }
private def oldLive : LiveCaretaker := {
  role := .repo, identity := ident, initiativeId := launch.initiativeId, itemKey := launch.itemKey,
  planDigest := launch.planDigest, operationId := launch.operationId,
  graphRevision := launch.graphRevision, approvedAreas := launch.approvedAreas, charter,
  permissionId := permission.permissionId, grantVersion := permission.grantVersion,
  serviceId := service.serviceId, serviceRegistrationId := service.registrationId,
  holderId := service.holderId, endpoint := service.endpoint,
  repository := service.repository, landingDestination := service.landingDestination,
  queueName := service.queueName, blobNamespace := service.blobNamespace,
  supervisorId := service.supervisorId, charterId := service.charterId,
  epicId := service.epicId, childLanding := service.childLanding,
  registrationId := "caretaker-1", generation := 1, status := .live,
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
            else .launched (scopedHistoryMax x + 1) x.caretakerRegistrationId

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
            else .launched (scopedHistoryMax x + 1) x.caretakerRegistrationId

private theorem mutant_unreadable_fails :
    decideCaretakerLaunch { launch with factsReadable := false } = .refused "registry_unreadable" ∧
    withoutUnreadable { launch with factsReadable := false } = .launched 1 launch.caretakerRegistrationId := by
  native_decide
private theorem mutant_overlap_fails :
    let other := { oldLive with initiativeId := "initiative-2", itemKey := "item-B", requestKey := "other" }
    decideCaretakerLaunch { launch with registry := [other] } = .refused "approved_area_overlap" ∧
    withoutOverlap { launch with registry := [other] } = .launched 1 launch.caretakerRegistrationId := by
  native_decide
private theorem mutant_overlap_control : withoutOverlap launch = .launched 1 launch.caretakerRegistrationId := by native_decide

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
  runtimeIdentity := "caretaker-3", currentRegistrationId := "caretaker-2",
  replacedRegistrationIds := [], caretakerRegistrationHistory := ["caretaker-2"],
  service, nowEpochS := 10 }

private def withoutReplacementRead (x : ReplacementInput) : ReplacementDecision :=
  if !x.enabled then .refused "replacement_disabled"
  else if !x.reconciled then .refused "replacement_unreconciled"
  else if !replacementScopeComplete x then .refused "malformed_replacement"
  else match x.successor.filter (replacementReplayKey x) with
  | some old => if matchingReplacementReplay x old then .replayed old.successorGeneration old.replacementCount old.registrationId
                else .refused "replacement_replay_conflict"
  | none => if !sameScope x.service.identity x.recordIdentity || x.service.repository != x.recordIdentity.repo then .refused "caretaker_environment_mismatch"
            else if x.currentGeneration == 0 || x.observedGeneration != x.currentGeneration || !x.live then .refused "stale_caretaker_generation"
            else if !replacementPermissionValid x then .refused "replacement_not_granted"
            else if !x.savedLease.readable then .refused "lease_unreadable"
            else if !replacementLeaseValid x then .refused "lease_refused"
            else if !replaceableHealth x.healthAction || !x.replacementTrigger then .refused "replacement_not_eligible"
            else if x.replacementCount >= x.savedPermission.maxReplacements.getD 0 then .refused "replacement_cap_reached"
            else .spawn x.sourceEvent (x.currentGeneration + 1) (x.replacementCount + 1) x.recordIdentity x.charterKey x.runtimeIdentity

private def withoutGenerationFence (x : ReplacementInput) : ReplacementDecision :=
  if !x.enabled then .refused "replacement_disabled"
  else if !x.factsReadable then .refused "replacement_facts_unreadable"
  else if !x.reconciled then .refused "replacement_unreconciled"
  else if !replacementScopeComplete x then .refused "malformed_replacement"
  else match x.successor.filter (replacementReplayKey x) with
  | some old => if matchingReplacementReplay x old then .replayed old.successorGeneration old.replacementCount old.registrationId
                else .refused "replacement_replay_conflict"
  | none => if !sameScope x.service.identity x.recordIdentity || x.service.repository != x.recordIdentity.repo then .refused "caretaker_environment_mismatch"
            else if !replacementPermissionValid x then .refused "replacement_not_granted"
            else if !x.savedLease.readable then .refused "lease_unreadable"
            else if !replacementLeaseValid x then .refused "lease_refused"
            else if !replaceableHealth x.healthAction || !x.replacementTrigger then .refused "replacement_not_eligible"
            else if x.replacementCount >= x.savedPermission.maxReplacements.getD 0 then .refused "replacement_cap_reached"
            else .spawn x.sourceEvent (x.currentGeneration + 1) (x.replacementCount + 1) x.recordIdentity x.charterKey x.runtimeIdentity

private theorem mutant_replacement_unreadable_fails :
    decideCaretakerReplacement { replacement with factsReadable := false } = .refused "replacement_facts_unreadable" ∧
    withoutReplacementRead { replacement with factsReadable := false } =
      .spawn "event-1" 3 2 ident "charter-1" replacement.runtimeIdentity := by native_decide
private theorem mutant_replacement_generation_fails :
    decideCaretakerReplacement { replacement with observedGeneration := 1 } = .refused "stale_caretaker_generation" ∧
    withoutGenerationFence { replacement with observedGeneration := 1 } =
      .spawn "event-1" 3 2 ident "charter-1" replacement.runtimeIdentity := by native_decide
private theorem replacement_read_and_generation_controls :
    withoutReplacementRead replacement = .spawn "event-1" 3 2 ident "charter-1" replacement.runtimeIdentity ∧
    withoutGenerationFence replacement = .spawn "event-1" 3 2 ident "charter-1" replacement.runtimeIdentity := by native_decide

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
  approvedAreas := launch.approvedAreas, savedCaretakerGeneration := 2,
  savedCaretakerRegistration := "caretaker-2", generation := 2, registration := "caretaker-2", nowEpochS := 10 }

private def permissionWithoutEndpoint (p : SavedPermission) (b : PermissionBinding) : Bool :=
  p.readable && p.present && p.state == "active" && !p.permissionId.isEmpty &&
  p.permissionId == b.expectedPermissionId && p.grantVersion > 0 &&
  p.grantVersion == b.expectedGrantVersion && p.initiativeId == b.initiativeId &&
  p.itemKey == b.itemKey && p.planDigest == b.planDigest && p.operationId == b.operationId &&
  p.graphRevision == b.graphRevision && sameScope p.identity b.identity && p.expiresEpochS > b.nowEpochS &&
  areasSubset b.approvedAreas p.approvedAreas && p.allowedRepos.contains b.repository &&
  p.allowedLandingDestinations.contains b.landingDestination && p.allowedQueues.contains b.queueName &&
  p.allowedBlobs.contains b.blobNamespace && p.allowedSupervisors.contains b.supervisorId &&
  p.allowedCharters.contains b.charterId && (b.epicId.isEmpty || p.allowedEpics.contains b.epicId) &&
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
  (b.epicId.isEmpty || p.allowedEpics.contains b.epicId) && p.allowedChildLandings.contains b.childLanding
private def permissionWithoutDestination (p : SavedPermission) (b : PermissionBinding) : Bool :=
  p.readable && p.present && p.state == "active" && !p.permissionId.isEmpty &&
  p.permissionId == b.expectedPermissionId && p.grantVersion > 0 && p.grantVersion == b.expectedGrantVersion &&
  p.initiativeId == b.initiativeId && p.itemKey == b.itemKey && p.planDigest == b.planDigest &&
  p.operationId == b.operationId && p.graphRevision == b.graphRevision && sameScope p.identity b.identity &&
  p.expiresEpochS > b.nowEpochS && areasSubset b.approvedAreas p.approvedAreas &&
  p.allowedEndpoints.contains b.endpoint && p.allowedRepos.contains b.repository &&
  p.allowedQueues.contains b.queueName && p.allowedBlobs.contains b.blobNamespace &&
  p.allowedSupervisors.contains b.supervisorId && p.allowedCharters.contains b.charterId &&
  (b.epicId.isEmpty || p.allowedEpics.contains b.epicId) && p.allowedChildLandings.contains b.childLanding

private def isolateWithPermission (valid : SavedPermission → PermissionBinding → Bool)
    (x : EnvironmentIsolationInput) : IsolationDecision :=
  if !identityComplete x.service.identity || !sameScope x.service.identity x.requested ||
      !sameScope x.requested x.granted || x.service.repository != x.service.identity.repo then .refused "caretaker_environment_mismatch"
  else if x.generation == 0 || x.registration.isEmpty || x.savedCaretakerGeneration != x.generation ||
      x.savedCaretakerRegistration != x.registration || x.registration == x.service.registrationId then
    .refused "caretaker_generation_identity_mismatch"
  else if !valid x.savedPermission (isolationBinding x) then .refused "permission_refused"
  else if !x.savedLease.readable then .refused "lease_unreadable"
  else if !leaseValid x.savedLease x.service x.requested x.nowEpochS then .refused "lease_refused"
  else .allowed (isolationKey x.granted x.generation x.registration)

private def withoutScopeIsolation (x : EnvironmentIsolationInput) : IsolationDecision :=
  if x.generation == 0 || x.registration.isEmpty || x.savedCaretakerGeneration != x.generation ||
      x.savedCaretakerRegistration != x.registration || x.registration == x.service.registrationId then
    .refused "caretaker_generation_identity_mismatch"
  else if !permissionValid x.savedPermission (isolationBinding x) then .refused "permission_refused"
  else if !x.savedLease.readable then .refused "lease_unreadable"
  else if !leaseValid x.savedLease x.service x.requested x.nowEpochS then .refused "lease_refused"
  else .allowed (isolationKey x.granted x.generation x.registration)

private def badEndpoint := { isolation with service := { service with endpoint := "other" } }
private def badRepo := { isolation with savedPermission := { permission with allowedRepos := [] } }
private def badDestination := { isolation with service := { service with landingDestination := "other" } }
private def badEnvironment := { isolation with granted := { ident with environment := "production" } }
private theorem resource_and_scope_mutants_are_anchored :
    decideEnvironmentIsolation badEndpoint = .refused "permission_refused" ∧
    isolateWithPermission permissionWithoutEndpoint badEndpoint = .allowed (isolationKey ident 2 "caretaker-2") ∧
    decideEnvironmentIsolation badRepo = .refused "permission_refused" ∧
    isolateWithPermission permissionWithoutRepo badRepo = .allowed (isolationKey ident 2 "caretaker-2") ∧
    decideEnvironmentIsolation badDestination = .refused "permission_refused" ∧
    isolateWithPermission permissionWithoutDestination badDestination = .allowed (isolationKey ident 2 "caretaker-2") ∧
    decideEnvironmentIsolation badEnvironment = .refused "caretaker_environment_mismatch" ∧
    withoutScopeIsolation badEnvironment = .allowed (isolationKey { ident with environment := "production" } 2 "caretaker-2") := by native_decide
private theorem resource_controls_pass :
    isolateWithPermission permissionWithoutEndpoint isolation = .allowed (isolationKey ident 2 "caretaker-2") ∧
    isolateWithPermission permissionWithoutRepo isolation = .allowed (isolationKey ident 2 "caretaker-2") ∧
    isolateWithPermission permissionWithoutDestination isolation = .allowed (isolationKey ident 2 "caretaker-2") ∧
    withoutScopeIsolation isolation = .allowed (isolationKey ident 2 "caretaker-2") := by native_decide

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

private theorem service_and_caretaker_identity_are_separate :
    decideCaretakerLaunch launch = .launched 1 "caretaker-1" ∧
    decideCaretakerLaunch { launch with caretakerRegistrationId := "caretaker-2" } = .launched 1 "caretaker-2" ∧
    decideCaretakerLaunch { launch with caretakerRegistrationId := service.registrationId } =
      .refused "malformed_launch" := by native_decide

private def renewedLaunch := { launch with
  expectedGrantVersion := 3
  savedPermission := { permission with grantVersion := 3 } }
private theorem lease_survives_independent_grant_renewal :
    decideCaretakerLaunch renewedLaunch = .launched 1 "caretaker-1" := by native_decide

private theorem canonical_paths_are_required_and_epic_is_optional :
    pathCanonical "cmd/floor-controller" = true ∧ pathPrefix "cmd" "cmdline" = false ∧
    pathCanonical "cmd/../internal" = false ∧ pathCanonical "../cmd" = false ∧
    pathCanonical "cmd/.." = false ∧ pathCanonical "/cmd" = false ∧
    decideCaretakerLaunch { launch with service := { service with epicId := "" } } =
      .launched 1 launch.caretakerRegistrationId ∧
    decideCaretakerLaunch { launch with service := { service with epicId := "epic-other" } } =
      .refused "permission_refused" := by native_decide

private theorem replay_binds_all_resources :
    let changed := { oldLive with queueName := "queue-other" }
    decideCaretakerLaunch { launch with registry := [changed] } =
      .refused "request_key_content_conflict" := by native_decide

private def successor : ReplacementRecord := {
  requestKey := replacement.requestKey, sourceEvent := replacement.sourceEvent,
  currentGeneration := replacement.currentGeneration, successorGeneration := 3,
  identity := ident, initiativeId := replacement.initiativeId, itemKey := replacement.itemKey,
  planDigest := replacement.planDigest, operationId := replacement.operationId,
  graphRevision := replacement.graphRevision, charterKey := replacement.charterKey,
  approvedAreas := replacement.approvedAreas, permissionId := permission.permissionId,
  grantVersion := permission.grantVersion, serviceId := service.serviceId,
  serviceRegistrationId := service.registrationId, holderId := service.holderId,
  endpoint := service.endpoint, repository := service.repository,
  landingDestination := service.landingDestination, queueName := service.queueName,
  blobNamespace := service.blobNamespace, supervisorId := service.supervisorId,
  charterId := service.charterId, epicId := service.epicId, childLanding := service.childLanding,
  registrationId := replacement.runtimeIdentity, replacementCount := 7 }

private def successorDifferentKey := { replacement with
  successor := some successor
  replacementCount := 9
  requestKey := "different-key" }
private def successorExact := { replacement with successor := some successor, replacementCount := 9 }
private theorem one_successor_and_saved_count_are_exact :
    decideCaretakerReplacement successorDifferentKey = .refused "successor_already_exists" ∧
    decideCaretakerReplacement successorExact = .replayed 3 7 replacement.runtimeIdentity := by native_decide

private theorem B1_empty_epic_launch_and_replacement_are_valid :
    decideCaretakerLaunch { launch with service := { service with epicId := "" } } =
      .launched 1 "caretaker-1" ∧
    decideCaretakerReplacement { replacement with service := { service with epicId := "" } } =
      .spawn "event-1" 3 2 ident "charter-1" "caretaker-3" := by native_decide

private theorem B2_generation_slot_ignores_revision_content :
    let changedPlan := { successorExact with planDigest := "plan-2" }
    let changedOperation := { successorExact with operationId := "operation-2" }
    let changedRevision := { successorExact with graphRevision := 5 }
    decideCaretakerReplacement changedPlan = .refused "successor_already_exists" ∧
    decideCaretakerReplacement changedOperation = .refused "successor_already_exists" ∧
    decideCaretakerReplacement changedRevision = .refused "successor_already_exists" := by native_decide

private theorem B3_holder_takeover_preserves_exact_launch_and_replacement_replay :
    let takeoverService := { service with holderId := "holder-10", holderGeneration := 10, registrationId := "runtime-10" }
    let takeoverLease := { lease with holderId := "holder-10", holderGeneration := 10, serviceRegistrationId := "runtime-10" }
    decideCaretakerLaunch { launch with registry := [oldLive], service := takeoverService, savedLease := takeoverLease } =
      .replayed 1 "caretaker-1" .live ∧
    decideCaretakerReplacement { successorExact with service := takeoverService, savedLease := takeoverLease } =
      .replayed 3 7 "caretaker-3" ∧
    decideCaretakerLaunch { launch with registry := [oldLive], service := { service with serviceId := "other" } } =
      .refused "request_key_content_conflict" := by native_decide

private theorem B4_launch_request_key_matrix_conflicts_before_new_action :
    let saved := [oldLive]
    decideCaretakerLaunch { launch with registry := saved, role := .lane, key := ident.repo ++ "#" ++ launch.itemKey } =
      .refused "request_key_content_conflict" ∧
    decideCaretakerLaunch { launch with registry := saved, initiativeId := "initiative-2" } =
      .refused "request_key_content_conflict" ∧
    decideCaretakerLaunch { launch with registry := saved, itemKey := "item-B" } =
      .refused "request_key_content_conflict" ∧
    decideCaretakerLaunch { launch with registry := saved, graphRevision := 5 } =
      .refused "request_key_content_conflict" ∧
    decideCaretakerLaunch { launch with registry := saved, planDigest := "plan-2" } =
      .refused "request_key_content_conflict" ∧
    decideCaretakerLaunch { launch with registry := saved, operationId := "operation-2" } =
      .refused "request_key_content_conflict" ∧
    decideCaretakerLaunch { launch with registry := saved, expectedPermissionId := "permission-2" } =
      .refused "request_key_content_conflict" ∧
    decideCaretakerLaunch { launch with registry := saved, grantIdentity := { ident with repo := "acme-org/other" } } =
      .refused "request_key_content_conflict" := by native_decide

private theorem B5_replaced_current_replays_but_cannot_spawn :
    let replay := { successorExact with replacedRegistrationIds := [replacement.currentRegistrationId] }
    let fresh := { replacement with replacedRegistrationIds := [replacement.currentRegistrationId] }
    decideCaretakerReplacement replay = .replayed 3 7 replacement.runtimeIdentity ∧
    decideCaretakerReplacement fresh = .refused "malformed_replacement" := by native_decide

private theorem B6_live_malformed_saved_areas_fail_closed :
    let empty := { oldLive with approvedAreas := [], requestKey := "other" }
    let trailing := { oldLive with approvedAreas := ["cmd/"], requestKey := "other" }
    let traversal := { oldLive with approvedAreas := ["cmd/../secret"], requestKey := "other" }
    decideCaretakerLaunch { launch with requestKey := "new", registry := [empty] } =
      .refused "registry_integrity_failure" ∧
    decideCaretakerLaunch { launch with requestKey := "new", registry := [trailing] } =
      .refused "registry_integrity_failure" ∧
    decideCaretakerLaunch { launch with requestKey := "new", registry := [traversal] } =
      .refused "registry_integrity_failure" := by native_decide

private theorem B7_exact_replay_precedes_current_permission_area_shape :
    let malformedPermission := { permission with approvedAreas := ["cmd/"] }
    decideCaretakerLaunch { launch with registry := [oldLive], savedPermission := malformedPermission } =
      .replayed 1 "caretaker-1" .live ∧
    decideCaretakerLaunch { launch with savedPermission := malformedPermission } =
      .refused "malformed_launch" ∧
    decideCaretakerReplacement { successorExact with savedPermission := malformedPermission } =
      .replayed 3 7 "caretaker-3" ∧
    decideCaretakerReplacement { replacement with savedPermission := malformedPermission } =
      .refused "malformed_replacement" := by native_decide

private theorem isolation_binds_saved_caretaker_generation_and_registration :
    decideEnvironmentIsolation { isolation with savedCaretakerGeneration := 3 } =
      .refused "caretaker_generation_identity_mismatch" ∧
    decideEnvironmentIsolation { isolation with savedCaretakerRegistration := "other" } =
      .refused "caretaker_generation_identity_mismatch" ∧
    decideEnvironmentIsolation isolation = .allowed (isolationKey ident 2 "caretaker-2") := by
  native_decide

private def progressResult : ProgressItemResult := { itemKey := "item-A", fact := .satisfiedResult }
private def progress : InitiativeProgressStep := {
  factsReadable := true, identity := ident, savedIdentity := ident, initiativeId := "initiative-1",
  requiredItemKeys := ["item-A"], ownedItemResults := [progressResult], planDigest := "plan-1",
  requestedPlanDigest := "plan-1", operationId := "operation-1", workId := "work-1",
  savedProgress := none, requestKey := "progress-1" }
private def savedProgress : SavedProgressRecord := {
  requestKey := progress.requestKey, identity := ident, initiativeId := progress.initiativeId,
  planDigest := progress.planDigest, operationId := progress.operationId, workId := progress.workId,
  requiredItemKeys := progress.requiredItemKeys, ownedItemResults := progress.ownedItemResults }

private theorem progress_replay_is_exact_and_required_items_unique :
    decideInitiativeProgress { progress with requiredItemKeys := ["item-A", "item-A"] } =
      .refused "initiative_progress_required_items_invalid" ∧
    decideInitiativeProgress { progress with savedProgress := some savedProgress } = .replayed ∧
    decideInitiativeProgress { progress with savedProgress := some { savedProgress with workId := "other" } } =
      .refused "initiative_progress_replay_conflict" := by native_decide

end CaretakerGovernanceTests
