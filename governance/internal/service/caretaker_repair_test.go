package service

import (
	"context"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"example.com/acme-org/fleet-kit/governance/internal/journal"
	"example.com/acme-org/fleet-kit/governance/internal/kernel"
)

func TestCaretakerServiceBindsActorCommitsThenReplaysAndAdvancesProgress(t *testing.T) {
	ctx := context.Background()
	dsn := processEnv(t, "GOVERNANCE_TEST_DATABASE_URL")
	kernelPath := processEnv(t, "GOVERNANCE_TEST_KERNEL")
	store, err := journal.Open(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	client, err := kernel.NewClient(kernelPath)
	if err != nil {
		t.Fatal(err)
	}
	defer client.Close()

	namespace := fmt.Sprintf("step3a-%s-%d", strings.ToLower(strings.ReplaceAll(t.Name(), "/", "-")), time.Now().UnixNano())
	identity := journal.CaretakerIdentity{Tenant: "widget-team", Environment: "staging", Repo: "acme-org/widget-service", Namespace: namespace}
	operation := "operation-" + namespace
	permissionID := "permission-" + namespace
	serviceID := "service-" + namespace
	requestKey := "request-" + namespace
	itemKey := "item-" + namespace
	claim := journal.Claim{ItemKey: itemKey, ItemID: "A", PlanDigest: "plan-1", GraphRevision: 4, HolderID: "holder-2", HolderGen: 2, OperationID: operation, ResolvedBase: `{}`}
	if _, err := store.SaveClaim(ctx, claim); err != nil {
		t.Fatal(err)
	}
	permission := journal.SavedCaretakerPermission{Readable: true, Present: true, PermissionID: permissionID, State: "active", InitiativeID: "initiative-1", ItemKey: itemKey, PlanDigest: "plan-1", OperationID: operation, GraphRevision: 4, GrantVersion: 2, Identity: identity, ExpiresEpochS: 4102444800, ApprovedAreas: []string{"api"}, MaxReplacements: int64Ptr(3), AllowedEndpoints: []string{"staging-api", "staging-api-v2"}, AllowedRepos: []string{"acme-org/widget-service"}, AllowedLandingDestinations: []string{"refs/heads/staging", "refs/heads/staging-v2"}, AllowedQueues: []string{"queue-1", "queue-2"}, AllowedBlobs: []string{"blob-1", "blob-2"}, AllowedSupervisors: []string{"supervisor-1", "supervisor-2"}, AllowedCharters: []string{"charter-1", "charter-2"}, AllowedEpics: []string{"epic-1", "epic-2"}, AllowedChildLandings: []string{"refs/heads/child", "refs/heads/child-v2"}}
	service := journal.CaretakerServiceIsolation{Identity: identity, ServiceID: serviceID, HolderID: "holder-2", HolderGeneration: 2, Endpoint: "staging-api", Repository: "acme-org/widget-service", LandingDestination: "refs/heads/staging", QueueName: "queue-1", BlobNamespace: "blob-1", SupervisorID: "supervisor-1", CharterID: "charter-1", EpicID: "epic-1", ChildLanding: "refs/heads/child", RegistrationID: "service-runtime-2"}
	lease := journal.SavedCaretakerLease{Readable: true, Present: true, Identity: identity, HolderID: "holder-2", HolderGeneration: 2, ExpiresEpochS: 4102444800, ServiceRegistrationID: service.RegistrationID}
	seedCaretakerRows(t, dsn, namespace, permission, service, lease)

	svc, err := NewCaretakerService(client, store, namespace)
	if err != nil {
		t.Fatal(err)
	}
	svc.SetClockForTest(func() time.Time { return time.Unix(100, 0) })
	actor := CaretakerActorContext{OperationID: operation, Namespace: namespace, Identity: identity, HolderID: service.HolderID, HolderGeneration: service.HolderGeneration}
	wrongActor := actor
	wrongActor.OperationID += "-foreign"
	req := LaunchRequest{Role: "repo", Identity: identity, Key: "acme-org/widget-service", InitiativeID: "initiative-1", ItemKey: itemKey, PlanDigest: "plan-1", OperationID: operation, GraphRevision: 4, ApprovedAreas: []string{"api"}, Charter: journal.CaretakerCharter{Objective: "ship", KeyResults: []string{"open"}, Readable: true}, PermissionID: permissionID, GrantVersion: 2, ServiceID: serviceID, RequestKey: requestKey, ActorContext: wrongActor}

	if out, err := svc.Launch(ctx, req); err == nil || out != (kernel.CaretakerLaunchResult{}) {
		t.Fatalf("wrong actor out=%+v err=%v", out, err)
	}
	assertCaretakerRegistryCount(t, ctx, svc, 0)
	_, duties, err := store.ReadProjection(ctx, namespace+"::caretaker-duty::"+requestKey)
	if err != nil || len(duties) != 1 || duties[0].OperationID != operation {
		t.Fatalf("actor duty duties=%+v err=%v", duties, err)
	}

	req.ActorContext = actor
	_, overlapRevision, err := store.CaretakerRegistrySnapshotForNamespace(ctx, namespace)
	if err != nil {
		t.Fatal(err)
	}
	overlap := journal.LiveCaretaker{Role: req.Role, Identity: identity, InitiativeID: req.InitiativeID, ItemKey: req.ItemKey, PlanDigest: req.PlanDigest, OperationID: req.OperationID, GraphRevision: req.GraphRevision, ApprovedAreas: req.ApprovedAreas, Charter: req.Charter, PermissionID: req.PermissionID, GrantVersion: req.GrantVersion, ServiceID: service.ServiceID, ServiceRegistrationID: service.RegistrationID, HolderID: service.HolderID, Endpoint: service.Endpoint, Repository: service.Repository, LandingDestination: service.LandingDestination, QueueName: service.QueueName, BlobNamespace: service.BlobNamespace, SupervisorID: service.SupervisorID, CharterID: service.CharterID, EpicID: service.EpicID, ChildLanding: service.ChildLanding, RegistrationID: "overlap-runtime", Generation: 1, Status: "live", RequestKey: "overlap-request"}
	svc.afterRegistrySnapshot = func() {
		if saveErr := store.SaveCaretakerLaunchEffect(ctx, overlap, "overlap-digest", "overlap-lock", overlapRevision, permission, lease, service, claim); saveErr != nil {
			t.Errorf("commit overlap: %v", saveErr)
		}
	}
	if out, err := svc.Launch(ctx, req); err == nil || out != (kernel.CaretakerLaunchResult{}) {
		t.Fatalf("stale registry launch out=%+v err=%v", out, err)
	}
	svc.afterRegistrySnapshot = nil
	rows, err := store.CaretakerRegistryForNamespace(ctx, namespace)
	if err != nil || len(rows) != 1 || rows[0].RegistrationID != overlap.RegistrationID {
		t.Fatalf("overlap registry=%+v err=%v", rows, err)
	}
	if out, err := exec.Command("psql", dsn, "-v", "ON_ERROR_STOP=1", "-At", "-c", fmt.Sprintf("DELETE FROM governance_caretaker_registry WHERE request_key=%s; DELETE FROM governance_caretaker_runtimes WHERE request_key=%s", sqlLiteral(overlap.RequestKey), sqlLiteral(overlap.RequestKey))).CombinedOutput(); err != nil {
		t.Fatalf("remove overlap fixture: %v: %s", err, out)
	}
	launched, err := svc.Launch(ctx, req)
	if err != nil || launched.Decision != "launched" {
		t.Fatalf("launch out=%+v err=%v", launched, err)
	}
	assertCaretakerRegistryCount(t, ctx, svc, 1)
	_, duties, err = store.ReadProjection(ctx, namespace+"::caretaker-duty::"+requestKey)
	if err != nil || len(duties) != 0 {
		t.Fatalf("success left duty duties=%+v err=%v", duties, err)
	}

	replayed, err := svc.Launch(ctx, req)
	if err != nil || replayed.Decision != "replayed" || replayed.RegistrationID != launched.RegistrationID {
		t.Fatalf("replay out=%+v err=%v launched=%+v", replayed, err, launched)
	}
	assertCaretakerRegistryCount(t, ctx, svc, 1)

	if out, err := svc.ApplyLifecycle(ctx, LifecycleRequest{RegistrationID: launched.RegistrationID, ActorContext: wrongActor}); err == nil || out != (kernel.CaretakerLifecycleResult{}) {
		t.Fatalf("wrong lifecycle actor out=%+v err=%v", out, err)
	}
	lifecycle, err := svc.ApplyLifecycle(ctx, LifecycleRequest{RegistrationID: launched.RegistrationID, ActorContext: actor})
	if err != nil || lifecycle.Decision != "running" {
		t.Fatalf("lifecycle out=%+v err=%v", lifecycle, err)
	}

	rotated := service
	rotated.HolderID = "holder-3"
	rotated.HolderGeneration = 3
	rotated.RegistrationID = "service-runtime-3"
	rotated.Endpoint = "staging-api-v2"
	rotated.LandingDestination = "refs/heads/staging-v2"
	rotated.QueueName = "queue-2"
	rotated.BlobNamespace = "blob-2"
	rotated.SupervisorID = "supervisor-2"
	rotated.CharterID = "charter-2"
	rotated.EpicID = "epic-2"
	rotated.ChildLanding = "refs/heads/child-v2"
	rotatedLease := journal.SavedCaretakerLease{Readable: true, Present: true, Identity: identity, HolderID: rotated.HolderID, HolderGeneration: rotated.HolderGeneration, ExpiresEpochS: 4102444800, ServiceRegistrationID: rotated.RegistrationID}
	claim.HolderID, claim.HolderGen = rotated.HolderID, rotated.HolderGeneration
	if _, err := store.SaveClaim(ctx, claim); err != nil {
		t.Fatal(err)
	}
	seedCaretakerRows(t, dsn, namespace, permission, rotated, rotatedLease)
	event := journal.SavedCaretakerReplacementEvent{Identity: identity, RegistrationID: launched.RegistrationID, Generation: launched.Generation, Enabled: true, HealthAction: "surface_dead", ReplacementTrigger: true, Reconciled: true, RequestKey: "replace-" + namespace, SourceEvent: "event-" + namespace}
	seedReplacementEvent(t, dsn, namespace, event)

	rotatedActor := actor
	rotatedActor.HolderID = rotated.HolderID
	rotatedActor.HolderGeneration = rotated.HolderGeneration
	replacement, err := svc.Replacement(ctx, ReplacementRequest{CurrentRegistrationID: launched.RegistrationID, ActorContext: rotatedActor})
	if err != nil || replacement.Decision != "spawn" {
		t.Fatalf("replacement out=%+v err=%v", replacement, err)
	}
	rows, err = store.CaretakerRegistryForNamespace(ctx, namespace)
	if err != nil || len(rows) != 2 {
		t.Fatalf("replacement registry rows=%+v err=%v", rows, err)
	}
	var successor *journal.LiveCaretaker
	for i := range rows {
		if rows[i].RegistrationID == replacement.RegistrationID {
			successor = &rows[i]
		}
	}
	if successor == nil || successor.Endpoint != rotated.Endpoint || successor.Repository != rotated.Repository || successor.QueueName != rotated.QueueName || successor.BlobNamespace != rotated.BlobNamespace || successor.SupervisorID != rotated.SupervisorID || successor.CharterID != rotated.CharterID || successor.EpicID != rotated.EpicID || successor.ChildLanding != rotated.ChildLanding || successor.HolderID != rotated.HolderID || successor.ServiceRegistrationID != rotated.RegistrationID {
		t.Fatalf("successor kept mixed resources: %+v", successor)
	}
	replacementReplay, err := svc.Replacement(ctx, ReplacementRequest{CurrentRegistrationID: launched.RegistrationID, ActorContext: rotatedActor})
	if err != nil || replacementReplay.Decision != "replayed" || replacementReplay.RegistrationID != replacement.RegistrationID {
		t.Fatalf("replacement replay out=%+v err=%v", replacementReplay, err)
	}
	assertCaretakerRegistryCount(t, ctx, svc, 2)
	terminalReplay, err := svc.ApplyLifecycle(ctx, LifecycleRequest{RegistrationID: launched.RegistrationID, ActorContext: rotatedActor})
	if err != nil || terminalReplay.Decision != "replayed" {
		t.Fatalf("terminal lifecycle replay out=%+v err=%v", terminalReplay, err)
	}
	assertCaretakerRegistryCount(t, ctx, svc, 2)

	progress := journal.SavedCaretakerProgress{RequestKey: "progress-" + namespace, Identity: identity, InitiativeID: "initiative-1", PlanDigest: "plan-1", OperationID: operation, WorkID: "work-1", RequiredItemKeys: []string{"forged"}, OwnedItemResults: []journal.CaretakerProgressItem{{ItemKey: "forged", Fact: "satisfied"}}}
	order := journal.Order{OperationID: operation, IdempotencyKey: "order-" + namespace, ItemID: "A", ItemKey: itemKey, PlanDigest: "plan-1", GraphRevision: 4, SubmissionState: "admitted", WorkID: progress.WorkID}
	if _, err := store.SaveOrder(ctx, order); err != nil {
		t.Fatal(err)
	}
	if err := store.SetOrderState(ctx, order.IdempotencyKey, "admitted", order.WorkID); err != nil {
		t.Fatal(err)
	}
	if _, err := store.SaveResult(ctx, journal.Result{ReceiptID: "receipt-" + namespace, OperationID: operation, ItemID: order.ItemID, WorkID: order.WorkID, ResultID: "result-" + namespace, Digest: "digest", EndState: "complete", OperationState: "complete", ProofSatisfied: true, ExpectedRev: 1}); err != nil {
		t.Fatal(err)
	}
	progressReq := InitiativeProgressRequest{Identity: identity, RequestKey: progress.RequestKey, ActorContext: rotatedActor, Candidate: progress}
	advanced, err := svc.ApplyInitiativeProgress(ctx, progressReq)
	if err != nil || advanced.Decision != "advance" {
		t.Fatalf("advance out=%+v err=%v", advanced, err)
	}
	progressReq.Candidate = journal.SavedCaretakerProgress{}
	progressReplay, err := svc.ApplyInitiativeProgress(ctx, progressReq)
	if err != nil || progressReplay.Decision != "replayed" {
		t.Fatalf("progress replay out=%+v err=%v", progressReplay, err)
	}
}

func TestCaretakerRuntimeCollisionRetriesOnlyInsideTrustedNamespace(t *testing.T) {
	ctx := context.Background()
	dsn := processEnv(t, "GOVERNANCE_TEST_DATABASE_URL")
	store, err := journal.Open(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	kernelPath := processEnv(t, "GOVERNANCE_TEST_KERNEL")
	client, err := kernel.NewClient(kernelPath)
	if err != nil {
		t.Fatal(err)
	}
	defer client.Close()
	suffix := fmt.Sprint(time.Now().UnixNano())
	namespaceA, namespaceB := "runtime-allocation-a-"+suffix, "runtime-allocation-b-"+suffix
	svc, err := NewCaretakerService(client, store, namespaceA)
	if err != nil {
		t.Fatal(err)
	}
	candidate := func(fill byte) string {
		value := make([]byte, 16)
		for i := range value {
			value[i] = fill
		}
		return "caretaker-" + hex.EncodeToString(value)
	}
	seedRuntime := func(namespace, registration string) {
		identity := journal.CaretakerIdentity{Tenant: "tenant", Environment: "production", Repo: "repo", Namespace: namespace}
		request := "request-" + namespace
		key := caretakerSeedNamespaceKey(namespace, registration)
		scope := caretakerSeedScope(namespace, identity)
		live := journal.LiveCaretaker{Role: "caretaker", Identity: identity, InitiativeID: "initiative", ItemKey: "item", PlanDigest: "plan", OperationID: "operation", GraphRevision: 1, ApprovedAreas: []string{"area"}, Charter: journal.CaretakerCharter{Objective: "objective", KeyResults: []string{"result"}, Readable: true}, PermissionID: "permission", GrantVersion: 1, ServiceID: "service", ServiceRegistrationID: "service-runtime", HolderID: "holder", Endpoint: "endpoint", Repository: "repo", LandingDestination: "landing", QueueName: "queue", BlobNamespace: "blob", SupervisorID: "supervisor", CharterID: "charter", EpicID: "epic", ChildLanding: "child", RegistrationID: registration, Generation: 1, Status: "live", RequestKey: request}
		raw, err := json.Marshal(live)
		if err != nil {
			t.Fatal(err)
		}
		registryKey := scope + fmt.Sprintf("%d:%s", len(request), request)
		stmt := fmt.Sprintf("INSERT INTO governance_caretaker_runtimes(registration_id,request_key,scope_key,content_digest) VALUES (%s,%s,%s,%s); INSERT INTO governance_caretaker_registry(registry_key,request_key,registration_id,record) VALUES (%s,%s,%s,%s::jsonb)", sqlLiteral(key), sqlLiteral(request), sqlLiteral(scope), sqlLiteral("digest-"+namespace), sqlLiteral(registryKey), sqlLiteral(request), sqlLiteral(key), sqlLiteral(string(raw)))
		if out, err := exec.Command("psql", dsn, "-v", "ON_ERROR_STOP=1", "-At", "-c", stmt).CombinedOutput(); err != nil {
			t.Fatalf("seed runtime: %v: %s", err, out)
		}
	}
	seedRuntime(namespaceA, candidate(1))
	seedRuntime(namespaceB, candidate(2))
	fills := []byte{1, 2, 3}
	svc.random = func(dst []byte) (int, error) {
		if len(fills) == 0 {
			t.Fatal("allocator repeated collided candidates without progress")
		}
		for i := range dst {
			dst[i] = fills[0]
		}
		fills = fills[1:]
		return len(dst), nil
	}
	got, err := svc.newFreshRuntimeID(ctx, "not-a-runtime")
	if err != nil || got != candidate(2) || len(fills) != 1 {
		t.Fatalf("allocated=%q remaining=%d err=%v", got, len(fills), err)
	}
}

func TestCaretakerReplacementKernelBoundaryRejectsEffectOnReplayAndRefusal(t *testing.T) {
	invalid := []string{
		`{"decision":"replayed","source_event":"","generation":2,"count":1,"tenant":"acme","environment":"","repo":"","charter_key":"","registration_id":"successor","error_code":""}`,
		`{"decision":"refused","source_event":"","generation":0,"count":0,"tenant":"","environment":"","repo":"","charter_key":"private-resource","registration_id":"","error_code":"denied"}`,
	}
	for i, result := range invalid {
		t.Run(fmt.Sprintf("case-%d", i), func(t *testing.T) {
			dir := t.TempDir()
			binary := filepath.Join(dir, "kernel")
			script := fmt.Sprintf("#!/usr/bin/env python3\nimport json,sys\nresult=%q\nfor line in sys.stdin:\n req=json.loads(line)\n if req.get('method')=='kernel.shutdown': break\n out={\"ok\":True} if req.get('method')=='kernel.hello' else json.loads(result)\n print(json.dumps({\"jsonrpc\":\"2.0\",\"id\":req['id'],\"result\":out}),flush=True)\n", result)
			if err := os.WriteFile(binary, []byte(script), 0o700); err != nil {
				t.Fatal(err)
			}
			client, err := kernel.NewClient(binary)
			if err != nil {
				t.Fatal(err)
			}
			defer client.Close()
			if _, err := client.CaretakerReplacement(context.Background(), kernel.CaretakerReplacementParams{}); err == nil {
				t.Fatal("accepted invalid replacement result")
			}
		})
	}
}

func assertCaretakerRegistryCount(t *testing.T, ctx context.Context, svc *CaretakerService, want int) {
	t.Helper()
	rows, err := svc.store.CaretakerRegistryForNamespace(ctx, svc.namespace)
	if err != nil || len(rows) != want {
		t.Fatalf("registry=%d want=%d err=%v", len(rows), want, err)
	}
}

func seedCaretakerRows(t *testing.T, dsn, namespace string, permission journal.SavedCaretakerPermission, service journal.CaretakerServiceIsolation, lease journal.SavedCaretakerLease) {
	t.Helper()
	permissionKey := caretakerSeedNamespaceKey(namespace, permission.PermissionID)
	serviceKey := caretakerSeedNamespaceKey(namespace, service.ServiceID)
	scopeKey := caretakerSeedScope(namespace, permission.Identity)
	insertJSON := func(table, column, key string, value any) {
		raw, err := json.Marshal(value)
		if err != nil {
			t.Fatal(err)
		}
		stmt := fmt.Sprintf("INSERT INTO %s(%s,record) VALUES (%s,%s::jsonb) ON CONFLICT(%s) DO UPDATE SET record=EXCLUDED.record", table, column, sqlLiteral(key), sqlLiteral(string(raw)), column)
		cmd := exec.Command("psql", dsn, "-v", "ON_ERROR_STOP=1", "-At", "-c", stmt)
		if out, err := cmd.CombinedOutput(); err != nil {
			t.Fatalf("seed %s: %v: %s", table, err, out)
		}
	}
	insertJSON("governance_caretaker_permissions", "permission_id", permissionKey, permission)
	insertJSON("governance_caretaker_services", "service_id", serviceKey, service)
	insertJSON("governance_caretaker_leases", "scope_key", scopeKey, lease)
}

func caretakerSeedNamespaceKey(namespace, value string) string {
	return fmt.Sprintf("%d:%s%d:%s", len(namespace), namespace, len(value), value)
}
func caretakerSeedScope(namespace string, identity journal.CaretakerIdentity) string {
	return fmt.Sprintf("%d:%s%d:%s%d:%s%d:%s", len(namespace), namespace, len(identity.Tenant), identity.Tenant, len(identity.Environment), identity.Environment, len(identity.Repo), identity.Repo)
}
func seedReplacementEvent(t *testing.T, dsn, namespace string, event journal.SavedCaretakerReplacementEvent) {
	t.Helper()
	raw, err := json.Marshal(event)
	if err != nil {
		t.Fatal(err)
	}
	key := caretakerSeedNamespaceKey(namespace, event.RegistrationID)
	stmt := fmt.Sprintf("INSERT INTO governance_caretaker_replacement_events(registration_id,record) VALUES (%s,%s::jsonb) ON CONFLICT(registration_id) DO UPDATE SET record=EXCLUDED.record", sqlLiteral(key), sqlLiteral(string(raw)))
	if out, err := exec.Command("psql", dsn, "-v", "ON_ERROR_STOP=1", "-At", "-c", stmt).CombinedOutput(); err != nil {
		t.Fatalf("seed replacement event: %v: %s", err, out)
	}
}
func sqlLiteral(s string) string { return "'" + strings.ReplaceAll(s, "'", "''") + "'" }
func int64Ptr(v int64) *int64    { return &v }
