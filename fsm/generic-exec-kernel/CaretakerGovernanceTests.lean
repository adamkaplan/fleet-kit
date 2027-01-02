import CaretakerGovernance
namespace CaretakerGovernanceTests
open CaretakerGovernance GenericExecKernel

private def ident : CaretakerIdentity := { tenant := "acme", environment := "staging", repo := "acme-org/widget-service" }
private def service : ServiceIsolation := {
  identity := ident, holderId := "holder-2", holderGeneration := 2,
  endpoint := "staging-api", repository := ident.repo,
  landingDestination := "refs/heads/staging", registrationId := "runtime-2" }
private def permission : SavedPermission := {
  readable := true, present := true, permissionId := "permission-1", state := "active",
  initiativeId := "initiative-1", itemKey := "item-A", planDigest := "plan-1",
  operationId := "operation-1", graphRevision := 4, grantVersion := 2,
  identity := ident, holderId := service.holderId, holderGeneration := 2, expiresEpochS := 100,
  allowedEndpoints := [service.endpoint], allowedRepos := [ident.repo],
  allowedLandingDestinations := [service.landingDestination] }
private def charter : Charter := { objective := "ship", keyResults := [.open], readable := true }
private def launch : LaunchInput := {
  role := .repo, identity := ident, grantIdentity := ident, key := ident.repo,
  initiativeId := permission.initiativeId, itemKey := permission.itemKey,
  planDigest := permission.planDigest, operationId := permission.operationId,
  graphRevision := permission.graphRevision, approvedAreas := ["api"], charter,
  factsReadable := true, registry := [], savedPermission := permission, service,
  requestKey := "request-1", nowEpochS := 10 }
private def oldLive : LiveCaretaker := {
  role := .repo, identity := ident, initiativeId := launch.initiativeId, itemKey := launch.itemKey,
  planDigest := launch.planDigest, operationId := launch.operationId,
  graphRevision := launch.graphRevision, approvedAreas := launch.approvedAreas,
  registrationId := "registration-1", generation := 1, status := .live,
  requestKey := "request-1" }

/-- Total tables are compile-time constructor guards, and executable vectors use the names. -/
def roleAnchor : CaretakerRole → String
  | .repo => "launch_repo_valid" | .lane => "launch_lane_valid"
  | .malformed => "launch_malformed_role_refused"
def effectAnchor : FencedEffect → String
  | .initialRegister => "generation_initial_register_exact" | .takeover => "generation_takeover_exact"
  | .ack => "generation_old_ack_refused" | .send => "generation_old_send_refused"
  | .retire => "generation_old_retire_refused" | .replace => "generation_old_replace_refused"

private def withoutUnreadable (x : LaunchInput) : LaunchDecision :=
  if !launchScopeComplete x then .refused "malformed_launch"
  else if !savedPermissionValid x then .refused "permission_refused"
  else if !serviceIsolationValid x then .refused "caretaker_environment_mismatch"
  else .launched 1 x.requestKey
private def withoutOverlap (x : LaunchInput) : LaunchDecision :=
  if !x.factsReadable then .refused "registry_unreadable"
  else if !launchScopeComplete x || !savedPermissionValid x || !serviceIsolationValid x then
    .refused "permission_refused"
  else .launched 1 x.requestKey
private def withoutSavedPermission (x : LaunchInput) : LaunchDecision :=
  if !x.factsReadable || !launchScopeComplete x || !serviceIsolationValid x then .refused "malformed_launch"
  else .launched 1 x.requestKey
private def withoutServiceIsolation (x : LaunchInput) : LaunchDecision :=
  if !x.factsReadable || !launchScopeComplete x || !savedPermissionValid x then .refused "malformed_launch"
  else .launched 1 x.requestKey

theorem mutant_unreadable_fails :
    decideCaretakerLaunch { launch with factsReadable := false } = .refused "registry_unreadable" ∧
    withoutUnreadable { launch with factsReadable := false } = .launched 1 "request-1" := by decide

theorem mutant_duplicate_coordinate_fails :
    decideCaretakerLaunch { launch with requestKey := "new", registry := [oldLive] } =
      .refused "initiative_item_revision_live" ∧
    withoutOverlap { launch with requestKey := "new", registry := [oldLive] } =
      .launched 1 "new" := by decide

theorem mutant_overlap_fails :
    let other := { oldLive with initiativeId := "initiative-2", itemKey := "item-B", requestKey := "other" }
    decideCaretakerLaunch { launch with registry := [other] } = .refused "approved_area_overlap" ∧
    withoutOverlap { launch with registry := [other] } = .launched 1 "request-1" := by decide

theorem mutant_permission_fails :
    decideCaretakerLaunch { launch with savedPermission := { permission with state := "withdrawn" } } =
      .refused "permission_refused" ∧
    withoutSavedPermission { launch with savedPermission := { permission with state := "withdrawn" } } =
      .launched 1 "request-1" := by decide

theorem mutant_service_scope_fails :
    let bad := { launch with service := { service with identity := { ident with environment := "production" } } }
    decideCaretakerLaunch bad = .refused "caretaker_environment_mismatch" ∧
    withoutServiceIsolation bad = .launched 1 "request-1" := by decide

private def replacement : ReplacementInput := {
  enabled := true, replacementCount := 1, replacementCap := 3, currentGeneration := 2,
  observedGeneration := 2, live := true, successor := none, healthAction := .surfaceDead,
  replacementTrigger := true, factsReadable := true, reconciled := true,
  savedPermission := permission, recordIdentity := ident, requestedIdentity := ident,
  charterKey := "charter-1", sourceEvent := "event-1", runtimeIdentity := "runtime-2",
  service := service, nowEpochS := 10 }
private def withoutReplacementRead (x : ReplacementInput) : ReplacementDecision :=
  .spawn x.sourceEvent (x.currentGeneration + 1) (x.replacementCount + 1) x.recordIdentity x.charterKey
private def withoutGenerationFence (x : ReplacementInput) : ReplacementDecision :=
  .spawn x.sourceEvent (x.currentGeneration + 1) (x.replacementCount + 1) x.recordIdentity x.charterKey

theorem mutant_replacement_unreadable_fails :
    decideCaretakerReplacement { replacement with factsReadable := false } =
      .refused "replacement_facts_unreadable" ∧
    withoutReplacementRead { replacement with factsReadable := false } =
      .spawn "event-1" 3 2 ident "charter-1" := by decide

theorem mutant_replacement_generation_fails :
    decideCaretakerReplacement { replacement with observedGeneration := 1 } =
      .refused "stale_caretaker_generation" ∧
    withoutGenerationFence { replacement with observedGeneration := 1 } =
      .spawn "event-1" 3 2 ident "charter-1" := by decide

private def fence : GenerationFenceInput := {
  hasCurrent := true, activeGeneration := 2, requestGeneration := 1,
  activeRegistration := "rid-2", requestRegistration := "rid-1",
  recordIdentity := ident, requestIdentity := ident, takeoverEligible := false,
  expectedGeneration := 2, replacedRegistrationIds := [], idempotentReplay := false, effect := .send }
private def withoutStaleFence (x : GenerationFenceInput) : FencedDecision := .allowCurrent x.requestGeneration

theorem mutant_old_generation_fails :
    decideGenerationFence fence = .refused "stale_caretaker_generation" ∧
    withoutStaleFence fence = .allowCurrent 1 := by decide

private def healthInput : CaretakerHealthInput := {
  retiredOnOrder := false, readOk := true, readFailedSince := 0, state := "running",
  errorCode := "", now := 1, grantDeadline := 10, backoffSince := 0,
  readGraceSeconds := 10, backoffGraceSeconds := 30 }
theorem scoped_health_identity_mismatch :
    decideScopedCaretakerHealth ({
      requestedIdentity := ident
      recordIdentity := { ident with tenant := "other" }
      holderId := "h"
      recordHolderId := "h"
      health := healthInput
    } : ScopedHealthInput) = .refused "health_identity_mismatch" := by decide

private def newActionFence : GenerationFenceInput := {
  hasCurrent := true, activeGeneration := 2, requestGeneration := 2,
  activeRegistration := "rid-2", requestRegistration := "rid-2",
  recordIdentity := ident, requestIdentity := ident, takeoverEligible := false,
  expectedGeneration := 2, replacedRegistrationIds := [], idempotentReplay := false, effect := .ack }
private def replayFence : GenerationFenceInput := {
  hasCurrent := true, activeGeneration := 2, requestGeneration := 2,
  activeRegistration := "rid-2", requestRegistration := "rid-2",
  recordIdentity := ident, requestIdentity := ident, takeoverEligible := false,
  expectedGeneration := 2, replacedRegistrationIds := [], idempotentReplay := true, effect := .ack }
theorem current_action_is_not_replay :
    decideGenerationFence newActionFence = .allowCurrent 2 ∧
    decideGenerationFence replayFence = .idempotentCurrent 2 := by decide

private def isolation : EnvironmentIsolationInput := {
  service := service, requested := ident, granted := ident,
  savedPermission := permission, generation := 2, registration := "rid-2" }

/-- Each control is the production isolation rule with exactly one check deleted. -/
private def withoutEndpointIsolation (x : EnvironmentIsolationInput) : IsolationDecision :=
  decideEnvironmentIsolation { x with savedPermission :=
    { x.savedPermission with allowedEndpoints := x.service.endpoint :: x.savedPermission.allowedEndpoints } }
private def withoutRepoIsolation (x : EnvironmentIsolationInput) : IsolationDecision :=
  decideEnvironmentIsolation { x with savedPermission :=
    { x.savedPermission with allowedRepos := x.service.repository :: x.savedPermission.allowedRepos } }
private def withoutDestinationIsolation (x : EnvironmentIsolationInput) : IsolationDecision :=
  decideEnvironmentIsolation { x with savedPermission :=
    { x.savedPermission with allowedLandingDestinations :=
        x.service.landingDestination :: x.savedPermission.allowedLandingDestinations } }
private def withoutScopeIsolation (x : EnvironmentIsolationInput) : IsolationDecision :=
  let p := x.savedPermission
  if x.generation == 0 || x.registration.isEmpty || x.service.registrationId.isEmpty ||
      x.service.holderId.isEmpty || x.service.holderGeneration == 0 then .refused "malformed_isolation"
  else if !p.readable || !p.present || p.state != "active" || p.holderId != x.service.holderId ||
      p.holderGeneration != x.service.holderGeneration ||
      !(p.allowedEndpoints.contains x.service.endpoint) ||
      !(p.allowedRepos.contains x.service.repository) ||
      !(p.allowedLandingDestinations.contains x.service.landingDestination) ||
      x.service.repository != x.service.identity.repo then .refused "isolation_resource_mismatch"
  else .allowed (isolationKey x.granted x.generation x.registration)

private def badEndpoint := { isolation with service := { service with endpoint := "other" } }
private def badRepo := { isolation with savedPermission :=
  { permission with allowedRepos := ["acme-org/other"] } }
private def badDestination := { isolation with service := { service with landingDestination := "other" } }
private def badEnvironment := { isolation with granted := { ident with environment := "production" } }

theorem mutant_endpoint_condition_fails :
    decideEnvironmentIsolation badEndpoint = .refused "isolation_resource_mismatch" ∧
    withoutEndpointIsolation badEndpoint = .allowed (isolationKey ident 2 "rid-2") := by decide
theorem mutant_repository_condition_fails :
    decideEnvironmentIsolation badRepo = .refused "isolation_resource_mismatch" ∧
    withoutRepoIsolation badRepo = .allowed (isolationKey ident 2 "rid-2") := by decide
theorem mutant_destination_condition_fails :
    decideEnvironmentIsolation badDestination = .refused "isolation_resource_mismatch" ∧
    withoutDestinationIsolation badDestination = .allowed (isolationKey ident 2 "rid-2") := by decide
theorem mutant_environment_equality_condition_fails :
    decideEnvironmentIsolation badEnvironment = .refused "caretaker_environment_mismatch" ∧
    withoutScopeIsolation badEnvironment =
      .allowed (isolationKey { ident with environment := "production" } 2 "rid-2") := by decide
end CaretakerGovernanceTests
