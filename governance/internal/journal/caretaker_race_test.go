package journal

import (
	"context"
	"errors"
	"fmt"
	"sync"
	"testing"
	"time"
)

type caretakerFixture struct {
	identity   CaretakerIdentity
	permission SavedCaretakerPermission
	lease      SavedCaretakerLease
	service    CaretakerServiceIsolation
	claim      Claim
}

func newCaretakerFixture(t *testing.T, store *Store, namespace, suffix string) caretakerFixture {
	t.Helper()
	identity := CaretakerIdentity{Namespace: namespace, Tenant: "tenant", Environment: "production", Repo: "repo"}
	future := time.Now().Add(time.Hour).Unix()
	f := caretakerFixture{
		identity:   identity,
		permission: SavedCaretakerPermission{Readable: true, Present: true, PermissionID: "permission-" + suffix, State: "active", InitiativeID: "initiative-" + suffix, ItemKey: "item-" + suffix, PlanDigest: "plan", OperationID: "operation", GraphRevision: 1, GrantVersion: 1, Identity: identity, ExpiresEpochS: future, ApprovedAreas: []string{"area"}, AllowedEndpoints: []string{"endpoint"}, AllowedRepos: []string{"repo"}, AllowedLandingDestinations: []string{"landing"}, AllowedQueues: []string{"queue"}, AllowedBlobs: []string{"blob"}, AllowedSupervisors: []string{"supervisor"}, AllowedCharters: []string{"charter"}, AllowedEpics: []string{"epic"}, AllowedChildLandings: []string{"child"}},
		lease:      SavedCaretakerLease{Readable: true, Present: true, Identity: identity, HolderID: "holder-" + suffix, HolderGeneration: 1, ExpiresEpochS: future, ServiceRegistrationID: "service-registration-" + suffix},
		service:    CaretakerServiceIsolation{Identity: identity, ServiceID: "service-" + suffix, HolderID: "holder-" + suffix, HolderGeneration: 1, Endpoint: "endpoint", Repository: "repo", LandingDestination: "landing", QueueName: "queue", BlobNamespace: "blob", SupervisorID: "supervisor", CharterID: "charter", EpicID: "epic", ChildLanding: "child", RegistrationID: "service-registration-" + suffix},
		claim:      Claim{ItemKey: "item-" + suffix, ItemID: "item-id", PlanDigest: "plan", GraphRevision: 1, HolderID: "holder-" + suffix, HolderGen: 1, OperationID: "operation", ResolvedBase: `{}`},
	}
	ctx := context.Background()
	if err := store.saveCaretakerPermission(ctx, f.permission); err != nil {
		t.Fatalf("save permission: %v", err)
	}
	if err := store.saveCaretakerLease(ctx, f.lease); err != nil {
		t.Fatalf("save lease: %v", err)
	}
	if err := store.saveCaretakerService(ctx, f.service); err != nil {
		t.Fatalf("save service: %v", err)
	}
	if _, err := store.SaveClaim(ctx, f.claim); err != nil {
		t.Fatalf("save claim: %v", err)
	}
	return f
}

func (f caretakerFixture) live(request, registration string) LiveCaretaker {
	return LiveCaretaker{Role: "caretaker", Identity: f.identity, InitiativeID: f.permission.InitiativeID, ItemKey: f.permission.ItemKey, PlanDigest: "plan", OperationID: "operation", GraphRevision: 1, ApprovedAreas: []string{"area"}, Charter: CaretakerCharter{Objective: "objective", KeyResults: []string{"result"}, Readable: true}, PermissionID: f.permission.PermissionID, GrantVersion: 1, ServiceID: f.service.ServiceID, ServiceRegistrationID: f.service.RegistrationID, HolderID: f.service.HolderID, Endpoint: f.service.Endpoint, Repository: f.service.Repository, LandingDestination: f.service.LandingDestination, QueueName: f.service.QueueName, BlobNamespace: f.service.BlobNamespace, SupervisorID: f.service.SupervisorID, CharterID: f.service.CharterID, EpicID: f.service.EpicID, ChildLanding: f.service.ChildLanding, RegistrationID: registration, Generation: 1, Status: "live", RequestKey: request}
}

func saveCaretakerLaunchFixture(t *testing.T, store *Store, f caretakerFixture, request, registration string) LiveCaretaker {
	t.Helper()
	_, revision, err := store.CaretakerRegistrySnapshotForNamespace(context.Background(), f.identity.Namespace)
	if err != nil {
		t.Fatal(err)
	}
	live := f.live(request, registration)
	if err := store.SaveCaretakerLaunchEffect(context.Background(), live, "digest-"+request, "narrow-lock-"+request, revision, f.permission, f.lease, f.service, f.claim); err != nil {
		t.Fatal(err)
	}
	return live
}

func TestCaretakerNamespaceCustodyAndSnapshot(t *testing.T) {
	store := postgresStore(t)
	a := newCaretakerFixture(t, store, "namespace-a", "same")
	b := newCaretakerFixture(t, store, "namespace-b", "same")
	// The exact same coordinates and runtime candidate remain independent.
	saveCaretakerLaunchFixture(t, store, a, "same-request", "same-registration")
	saveCaretakerLaunchFixture(t, store, b, "same-request", "same-registration")
	for _, ns := range []string{"namespace-a", "namespace-b"} {
		registry, revision, err := store.CaretakerRegistrySnapshotForNamespace(context.Background(), ns)
		if err != nil {
			t.Fatal(err)
		}
		if len(registry) != 1 || registry[0].Identity.Namespace != ns || revision == "" {
			t.Fatalf("namespace %s registry=%+v revision=%q", ns, registry, revision)
		}
		history, err := store.CaretakerRegistrationHistory(context.Background(), ns)
		if err != nil || len(history) != 1 || history[0] != "same-registration" {
			t.Fatalf("namespace %s history=%v err=%v", ns, history, err)
		}
	}
	for _, f := range []caretakerFixture{a, b} {
		live, err := store.CaretakerRegistryForNamespace(context.Background(), f.identity.Namespace)
		if err != nil || len(live) != 1 {
			t.Fatalf("namespace %s live=%v err=%v", f.identity.Namespace, live, err)
		}
		replacement := CaretakerReplacementRecord{RequestKey: "same-replacement", SourceEvent: "source", CurrentGeneration: 1, SuccessorGeneration: 2, Identity: f.identity, InitiativeID: live[0].InitiativeID, ItemKey: live[0].ItemKey, PlanDigest: live[0].PlanDigest, OperationID: live[0].OperationID, GraphRevision: 1, CharterKey: live[0].CharterID, ApprovedAreas: live[0].ApprovedAreas, PermissionID: live[0].PermissionID, GrantVersion: 1, ServiceID: live[0].ServiceID, ServiceRegistrationID: live[0].ServiceRegistrationID, HolderID: live[0].HolderID, Endpoint: live[0].Endpoint, Repository: live[0].Repository, LandingDestination: live[0].LandingDestination, QueueName: live[0].QueueName, BlobNamespace: live[0].BlobNamespace, SupervisorID: live[0].SupervisorID, CharterID: live[0].CharterID, EpicID: live[0].EpicID, ChildLanding: live[0].ChildLanding, RegistrationID: "same-registration", ReplacementCount: 1}
		if err := store.saveCaretakerReplacement(context.Background(), replacement); err != nil {
			t.Fatalf("namespace %s replacement: %v", f.identity.Namespace, err)
		}
		if count, err := store.CaretakerReplacementCount(context.Background(), f.identity, live[0].InitiativeID, live[0].ItemKey, 1); err != nil || count != 1 {
			t.Fatalf("namespace %s count=%d err=%v", f.identity.Namespace, count, err)
		}
		if found, err := store.CaretakerReplacement(context.Background(), "same-replacement", f.identity, live[0].InitiativeID, live[0].ItemKey, 1, 1); err != nil || found == nil || found.Identity.Namespace != f.identity.Namespace {
			t.Fatalf("namespace %s found=%+v err=%v", f.identity.Namespace, found, err)
		}
		if err := store.ApplyCaretakerLifecycle(context.Background(), live[0], "retire"); err != nil {
			t.Fatal(err)
		}
		retired, err := store.CaretakerReplacedRegistrations(context.Background(), f.identity.Namespace)
		if err != nil || len(retired) != 1 || retired[0] != "same-registration" {
			t.Fatalf("namespace %s retired=%v err=%v", f.identity.Namespace, retired, err)
		}
	}
	got, err := store.ReadCaretakerRuntime(context.Background(), "same-request", "digest-same-request", a.identity)
	if err != nil || got != "same-registration" {
		t.Fatalf("runtime read=%q err=%v", got, err)
	}
}

func TestCaretakerIdentityWideCASSerializesDisjointRequestKeys(t *testing.T) {
	store := postgresStore(t)
	f := newCaretakerFixture(t, store, "namespace-race", "race")
	_, revision, err := store.CaretakerRegistrySnapshotForNamespace(context.Background(), f.identity.Namespace)
	if err != nil {
		t.Fatal(err)
	}
	start := make(chan struct{})
	results := make(chan error, 2)
	var wg sync.WaitGroup
	for i := 0; i < 2; i++ {
		wg.Add(1)
		go func(i int) {
			defer wg.Done()
			<-start
			request := fmt.Sprintf("request-%d", i)
			live := f.live(request, fmt.Sprintf("registration-%d", i))
			results <- store.SaveCaretakerLaunchEffect(context.Background(), live, "digest-"+request, "different-supplied-lock-"+request, revision, f.permission, f.lease, f.service, f.claim)
		}(i)
	}
	close(start)
	wg.Wait()
	close(results)
	commits, conflicts := 0, 0
	for err := range results {
		if err == nil {
			commits++
		} else if errors.Is(err, ErrCaretakerFactConflict) {
			conflicts++
		} else {
			t.Fatal(err)
		}
	}
	if commits != 1 || conflicts != 1 {
		t.Fatalf("commits=%d conflicts=%d", commits, conflicts)
	}
	registry, freshRevision, err := store.CaretakerRegistrySnapshotForNamespace(context.Background(), f.identity.Namespace)
	if err != nil || len(registry) != 1 {
		t.Fatalf("registry=%+v err=%v", registry, err)
	}
	fresh := f.live("fresh-disjoint", "fresh-registration")
	fresh.InitiativeID = "different-initiative"
	fresh.ItemKey = "different-item"
	fresh.OperationID = "different-operation"
	freshClaim := f.claim
	freshClaim.ItemKey = fresh.ItemKey
	freshClaim.OperationID = fresh.OperationID
	if _, err := store.SaveClaim(context.Background(), freshClaim); err != nil {
		t.Fatal(err)
	}
	if err := store.SaveCaretakerLaunchEffect(context.Background(), fresh, "fresh-digest", "different-lock", freshRevision, f.permission, f.lease, f.service, freshClaim); err != nil {
		t.Fatalf("fresh retry: %v", err)
	}
}

func TestCaretakerCommitCASRejectsChangedAuthority(t *testing.T) {
	for _, changed := range []string{"permission", "lease", "service", "claim"} {
		t.Run(changed, func(t *testing.T) {
			store := postgresStore(t)
			f := newCaretakerFixture(t, store, "namespace-"+changed, changed)
			_, revision, err := store.CaretakerRegistrySnapshotForNamespace(context.Background(), f.identity.Namespace)
			if err != nil {
				t.Fatal(err)
			}
			live := f.live("request", "registration")
			switch changed {
			case "permission":
				key, _ := caretakerNamespaceKey(f.identity.Namespace, f.permission.PermissionID)
				if _, err := store.psql(context.Background(), `UPDATE governance_caretaker_permissions SET record=jsonb_set(record,'{state}',to_jsonb('revoked'::text)) WHERE permission_id=`+q(key)); err != nil {
					t.Fatal(err)
				}
			case "lease":
				next := f.lease
				next.HolderGeneration++
				if err := store.saveCaretakerLease(context.Background(), next); err != nil {
					t.Fatal(err)
				}
			case "service":
				next := f.service
				next.HolderGeneration++
				if err := store.saveCaretakerService(context.Background(), next); err != nil {
					t.Fatal(err)
				}
			case "claim":
				next := f.claim
				next.HolderID = "replacement-holder"
				next.HolderGen++
				if _, err := store.SaveClaim(context.Background(), next); err != nil {
					t.Fatal(err)
				}
			}
			if err := store.SaveCaretakerLaunchEffect(context.Background(), live, "digest", "lock", revision, f.permission, f.lease, f.service, f.claim); !errors.Is(err, ErrCaretakerFactConflict) {
				t.Fatalf("stale %s save error=%v", changed, err)
			}
			registry, _, err := store.CaretakerRegistrySnapshotForNamespace(context.Background(), f.identity.Namespace)
			if err != nil || len(registry) != 0 {
				t.Fatalf("stale save wrote registry=%v err=%v", registry, err)
			}
		})
	}
}

func TestCaretakerLifecycleRejectsStaleForeignAndActorDrift(t *testing.T) {
	store := postgresStore(t)
	f := newCaretakerFixture(t, store, "namespace-lifecycle", "lifecycle")
	live := saveCaretakerLaunchFixture(t, store, f, "lifecycle-request", "lifecycle-registration")
	variants := []LiveCaretaker{live, live, live}
	variants[0].Generation++
	variants[1].Identity.Namespace = "foreign-namespace"
	variants[2].HolderID = "wrong-actor"
	for i, stale := range variants {
		if err := store.ApplyCaretakerLifecycle(context.Background(), stale, "retire"); !errors.Is(err, ErrCaretakerFactConflict) {
			t.Fatalf("variant %d error=%v", i, err)
		}
	}
	registry, _, err := store.CaretakerRegistrySnapshotForNamespace(context.Background(), f.identity.Namespace)
	if err != nil || len(registry) != 1 || registry[0].Status != "live" {
		t.Fatalf("registry=%+v err=%v", registry, err)
	}
}

func TestCaretakerCommitUsesDatabaseExpiryFence(t *testing.T) {
	for _, authority := range []string{"permission", "lease"} {
		t.Run(authority, func(t *testing.T) {
			store := postgresStore(t)
			f := newCaretakerFixture(t, store, "namespace-expiry-"+authority, authority)
			live := f.live("expiry-request", "expiry-registration")
			_, revision, err := store.CaretakerRegistrySnapshotForNamespace(context.Background(), f.identity.Namespace)
			if err != nil {
				t.Fatal(err)
			}
			switch authority {
			case "permission":
				f.permission.ExpiresEpochS = time.Now().Unix() - 1
				raw, _ := exactCaretakerJSON(f.permission)
				key, _ := caretakerNamespaceKey(f.identity.Namespace, f.permission.PermissionID)
				if _, err := store.psql(context.Background(), `UPDATE governance_caretaker_permissions SET record=`+q(raw)+`::jsonb WHERE permission_id=`+q(key)); err != nil {
					t.Fatal(err)
				}
			case "lease":
				f.lease.ExpiresEpochS = time.Now().Unix() - 1
				raw, _ := exactCaretakerJSON(f.lease)
				if _, err := store.psql(context.Background(), `UPDATE governance_caretaker_leases SET record=`+q(raw)+`::jsonb WHERE scope_key=`+q(caretakerScopeKey(f.identity))); err != nil {
					t.Fatal(err)
				}
			}
			if err := store.SaveCaretakerLaunchEffect(context.Background(), live, "expiry-digest", "expiry-lock", revision, f.permission, f.lease, f.service, f.claim); !errors.Is(err, ErrCaretakerFactConflict) {
				t.Fatalf("expired %s error=%v", authority, err)
			}
			registry, _, err := store.CaretakerRegistrySnapshotForNamespace(context.Background(), f.identity.Namespace)
			if err != nil || len(registry) != 0 {
				t.Fatalf("expired save registry=%v err=%v", registry, err)
			}
		})
	}
}

func TestCaretakerReplacementGenerationAndClaimCASAreExact(t *testing.T) {
	store := postgresStore(t)
	f := newCaretakerFixture(t, store, "namespace-generation-claim", "generation-claim")
	predecessor := saveCaretakerLaunchFixture(t, store, f, "generation-launch", "generation-predecessor")
	event := SavedCaretakerReplacementEvent{Identity: f.identity, RegistrationID: predecessor.RegistrationID, Generation: 1, Enabled: true, HealthAction: "surface_dead", ReplacementTrigger: true, Reconciled: true, RequestKey: "generation-replacement", SourceEvent: "generation-source"}
	if err := store.saveCaretakerReplacementEvent(context.Background(), event); err != nil {
		t.Fatal(err)
	}
	_, revision, err := store.CaretakerRegistrySnapshotForNamespace(context.Background(), f.identity.Namespace)
	if err != nil {
		t.Fatal(err)
	}
	base := CaretakerReplacementRecord{RequestKey: event.RequestKey, SourceEvent: event.SourceEvent, CurrentGeneration: 1, SuccessorGeneration: 2, Identity: f.identity, InitiativeID: predecessor.InitiativeID, ItemKey: predecessor.ItemKey, PlanDigest: predecessor.PlanDigest, OperationID: predecessor.OperationID, GraphRevision: predecessor.GraphRevision, CharterKey: predecessor.CharterID, ApprovedAreas: predecessor.ApprovedAreas, PermissionID: predecessor.PermissionID, GrantVersion: predecessor.GrantVersion, ServiceID: predecessor.ServiceID, ServiceRegistrationID: predecessor.ServiceRegistrationID, HolderID: predecessor.HolderID, Endpoint: predecessor.Endpoint, Repository: predecessor.Repository, LandingDestination: predecessor.LandingDestination, QueueName: predecessor.QueueName, BlobNamespace: predecessor.BlobNamespace, SupervisorID: predecessor.SupervisorID, CharterID: predecessor.CharterID, EpicID: predecessor.EpicID, ChildLanding: predecessor.ChildLanding, RegistrationID: "generation-successor", ReplacementCount: 1}
	successor := predecessor
	successor.RegistrationID = base.RegistrationID
	successor.Generation = base.SuccessorGeneration
	successor.RequestKey = base.RequestKey
	wrongRegistration := predecessor
	wrongRegistration.RegistrationID = base.RegistrationID
	variants := []struct {
		modifyReplacement func(*CaretakerReplacementRecord)
		modifySuccessor   func(*LiveCaretaker)
		predecessor       LiveCaretaker
	}{
		{func(v *CaretakerReplacementRecord) { v.SuccessorGeneration = 3 }, func(v *LiveCaretaker) { v.Generation = 3 }, predecessor},
		{func(v *CaretakerReplacementRecord) { v.CurrentGeneration = 0; v.SuccessorGeneration = 1 }, func(v *LiveCaretaker) { v.Generation = 1 }, predecessor},
		{func(*CaretakerReplacementRecord) {}, func(*LiveCaretaker) {}, wrongRegistration},
	}
	for i, variant := range variants {
		replacement, live := base, successor
		variant.modifyReplacement(&replacement)
		variant.modifySuccessor(&live)
		if err := store.SaveCaretakerReplacementEffectExact(context.Background(), replacement, variant.predecessor, "generation-digest", "generation-lock", revision, live, f.permission, f.lease, f.service, event, f.claim); !errors.Is(err, ErrCaretakerFactConflict) {
			t.Fatalf("variant %d error=%v", i, err)
		}
	}
	changedClaim := f.claim
	changedClaim.HolderID = "holder-taken"
	changedClaim.HolderGen++
	if _, err := store.SaveClaim(context.Background(), changedClaim); err != nil {
		t.Fatal(err)
	}
	if err := store.SaveCaretakerReplacementEffectExact(context.Background(), base, predecessor, "generation-digest", "generation-lock", revision, successor, f.permission, f.lease, f.service, event, f.claim); !errors.Is(err, ErrCaretakerFactConflict) {
		t.Fatalf("stale claim error=%v", err)
	}
	registry, _, err := store.CaretakerRegistrySnapshotForNamespace(context.Background(), f.identity.Namespace)
	if err != nil || len(registry) != 1 || registry[0].RegistrationID != predecessor.RegistrationID {
		t.Fatalf("stale replacement wrote registry=%+v err=%v", registry, err)
	}
}

func TestCaretakerReplacementExactReplayIsIdempotent(t *testing.T) {
	store := postgresStore(t)
	f := newCaretakerFixture(t, store, "namespace-replay-replacement", "replay-replacement")
	predecessor := saveCaretakerLaunchFixture(t, store, f, "replay-launch", "replay-predecessor")
	event := SavedCaretakerReplacementEvent{Identity: f.identity, RegistrationID: predecessor.RegistrationID, Generation: 1, Enabled: true, HealthAction: "surface_dead", ReplacementTrigger: true, Reconciled: true, RequestKey: "replay-replacement", SourceEvent: "replay-source"}
	if err := store.saveCaretakerReplacementEvent(context.Background(), event); err != nil {
		t.Fatal(err)
	}
	_, revision, err := store.CaretakerRegistrySnapshotForNamespace(context.Background(), f.identity.Namespace)
	if err != nil {
		t.Fatal(err)
	}
	replacement := CaretakerReplacementRecord{RequestKey: event.RequestKey, SourceEvent: event.SourceEvent, CurrentGeneration: 1, SuccessorGeneration: 2, Identity: f.identity, InitiativeID: predecessor.InitiativeID, ItemKey: predecessor.ItemKey, PlanDigest: predecessor.PlanDigest, OperationID: predecessor.OperationID, GraphRevision: predecessor.GraphRevision, CharterKey: predecessor.CharterID, ApprovedAreas: predecessor.ApprovedAreas, PermissionID: predecessor.PermissionID, GrantVersion: predecessor.GrantVersion, ServiceID: predecessor.ServiceID, ServiceRegistrationID: predecessor.ServiceRegistrationID, HolderID: predecessor.HolderID, Endpoint: predecessor.Endpoint, Repository: predecessor.Repository, LandingDestination: predecessor.LandingDestination, QueueName: predecessor.QueueName, BlobNamespace: predecessor.BlobNamespace, SupervisorID: predecessor.SupervisorID, CharterID: predecessor.CharterID, EpicID: predecessor.EpicID, ChildLanding: predecessor.ChildLanding, RegistrationID: "replay-successor", ReplacementCount: 1}
	successor := predecessor
	successor.RegistrationID, successor.Generation, successor.RequestKey = replacement.RegistrationID, 2, event.RequestKey
	for i := 0; i < 2; i++ {
		if err := store.SaveCaretakerReplacementEffectExact(context.Background(), replacement, predecessor, "replay-digest", "replay-lock", revision, successor, f.permission, f.lease, f.service, event, f.claim); err != nil {
			t.Fatalf("save %d: %v", i, err)
		}
	}
	registry, _, err := store.CaretakerRegistrySnapshotForNamespace(context.Background(), f.identity.Namespace)
	if err != nil || len(registry) != 2 {
		t.Fatalf("registry=%+v err=%v", registry, err)
	}
}

func TestCaretakerReplacementDoubleCommitHasOneSuccessorAndRetirement(t *testing.T) {
	store := postgresStore(t)
	f := newCaretakerFixture(t, store, "namespace-replacement", "replacement")
	predecessor := saveCaretakerLaunchFixture(t, store, f, "launch-request", "predecessor")
	event := SavedCaretakerReplacementEvent{Identity: f.identity, RegistrationID: predecessor.RegistrationID, Generation: 1, Enabled: true, HealthAction: "surface_dead", ReplacementTrigger: true, Reconciled: true, RequestKey: "replacement-request", SourceEvent: "source-event"}
	if err := store.saveCaretakerReplacementEvent(context.Background(), event); err != nil {
		t.Fatal(err)
	}
	_, revision, err := store.CaretakerRegistrySnapshotForNamespace(context.Background(), f.identity.Namespace)
	if err != nil {
		t.Fatal(err)
	}
	replacement := CaretakerReplacementRecord{RequestKey: event.RequestKey, SourceEvent: event.SourceEvent, CurrentGeneration: 1, SuccessorGeneration: 2, Identity: f.identity, InitiativeID: predecessor.InitiativeID, ItemKey: predecessor.ItemKey, PlanDigest: predecessor.PlanDigest, OperationID: predecessor.OperationID, GraphRevision: predecessor.GraphRevision, CharterKey: predecessor.CharterID, ApprovedAreas: predecessor.ApprovedAreas, PermissionID: predecessor.PermissionID, GrantVersion: predecessor.GrantVersion, ServiceID: predecessor.ServiceID, ServiceRegistrationID: predecessor.ServiceRegistrationID, HolderID: predecessor.HolderID, Endpoint: predecessor.Endpoint, Repository: predecessor.Repository, LandingDestination: predecessor.LandingDestination, QueueName: predecessor.QueueName, BlobNamespace: predecessor.BlobNamespace, SupervisorID: predecessor.SupervisorID, CharterID: predecessor.CharterID, EpicID: predecessor.EpicID, ChildLanding: predecessor.ChildLanding, RegistrationID: "successor", ReplacementCount: 1}
	successor := predecessor
	successor.RegistrationID = replacement.RegistrationID
	successor.Generation = 2
	successor.RequestKey = event.RequestKey
	start := make(chan struct{})
	results := make(chan error, 2)
	for i := 0; i < 2; i++ {
		go func() {
			<-start
			results <- store.SaveCaretakerReplacementEffectExact(context.Background(), replacement, predecessor, "replacement-digest", "supplied-lock", revision, successor, f.permission, f.lease, f.service, event, f.claim)
		}()
	}
	close(start)
	first, second := <-results, <-results
	if !((first == nil && errors.Is(second, ErrCaretakerFactConflict)) || (second == nil && errors.Is(first, ErrCaretakerFactConflict))) {
		t.Fatalf("replacement outcomes first=%v second=%v", first, second)
	}
	count, err := store.CaretakerReplacementCount(context.Background(), f.identity, predecessor.InitiativeID, predecessor.ItemKey, predecessor.GraphRevision)
	if err != nil || count != 1 {
		t.Fatalf("replacement count=%d err=%v", count, err)
	}
	registry, _, err := store.CaretakerRegistrySnapshotForNamespace(context.Background(), f.identity.Namespace)
	if err != nil || len(registry) != 2 {
		t.Fatalf("registry=%+v err=%v", registry, err)
	}
	retired, err := store.CaretakerReplacedRegistrations(context.Background(), f.identity.Namespace)
	if err != nil || len(retired) != 1 || retired[0] != predecessor.RegistrationID {
		t.Fatalf("retired=%v err=%v", retired, err)
	}
}
