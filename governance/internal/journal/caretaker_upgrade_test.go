package journal

import (
	"context"
	"fmt"
	"reflect"
	"strings"
	"testing"
)

func TestCaretakerOpenMigratesOldRawRuntimeKeysAtomicallyAndIdempotently(t *testing.T) {
	store := postgresStore(t)
	f := newCaretakerFixture(t, store, "namespace-upgrade", "upgrade")
	predecessor := saveCaretakerLaunchFixture(t, store, f, "old-launch", "old-predecessor")
	event := SavedCaretakerReplacementEvent{Identity: f.identity, RegistrationID: predecessor.RegistrationID, Generation: 1, Enabled: true, HealthAction: "surface_dead", ReplacementTrigger: true, Reconciled: true, RequestKey: "old-replacement", SourceEvent: "old-source"}
	if err := store.saveCaretakerReplacementEvent(context.Background(), event); err != nil {
		t.Fatal(err)
	}
	_, revision, err := store.CaretakerRegistrySnapshotForNamespace(context.Background(), f.identity.Namespace)
	if err != nil {
		t.Fatal(err)
	}
	replacement := CaretakerReplacementRecord{RequestKey: event.RequestKey, SourceEvent: event.SourceEvent, CurrentGeneration: 1, SuccessorGeneration: 2, Identity: f.identity, InitiativeID: predecessor.InitiativeID, ItemKey: predecessor.ItemKey, PlanDigest: predecessor.PlanDigest, OperationID: predecessor.OperationID, GraphRevision: predecessor.GraphRevision, CharterKey: predecessor.CharterID, ApprovedAreas: predecessor.ApprovedAreas, PermissionID: predecessor.PermissionID, GrantVersion: predecessor.GrantVersion, ServiceID: predecessor.ServiceID, ServiceRegistrationID: predecessor.ServiceRegistrationID, HolderID: predecessor.HolderID, Endpoint: predecessor.Endpoint, Repository: predecessor.Repository, LandingDestination: predecessor.LandingDestination, QueueName: predecessor.QueueName, BlobNamespace: predecessor.BlobNamespace, SupervisorID: predecessor.SupervisorID, CharterID: predecessor.CharterID, EpicID: predecessor.EpicID, ChildLanding: predecessor.ChildLanding, RegistrationID: "old-successor", ReplacementCount: 1}
	successor := predecessor
	successor.RegistrationID = replacement.RegistrationID
	successor.Generation = replacement.SuccessorGeneration
	successor.RequestKey = replacement.RequestKey
	if err := store.SaveCaretakerReplacementEffectExact(context.Background(), replacement, predecessor, "replacement-digest", "upgrade-lock", revision, successor, f.permission, f.lease, f.service, event, f.claim); err != nil {
		t.Fatal(err)
	}
	makeCaretakerRowsOldShape(t, store, f.identity.Namespace)
	upgraded, err := Open(context.Background(), store.dsn)
	if err != nil {
		t.Fatalf("upgrade Open: %v", err)
	}
	if got, err := upgraded.ReadCaretakerRuntime(context.Background(), "old-launch", "digest-old-launch", f.identity); err != nil || got != predecessor.RegistrationID {
		t.Fatalf("launch runtime=%q err=%v", got, err)
	}
	if got, err := upgraded.ReadCaretakerRuntime(context.Background(), replacement.RequestKey, "replacement-digest", f.identity); err != nil || got != replacement.RegistrationID {
		t.Fatalf("replacement runtime=%q err=%v", got, err)
	}
	registry, _, err := upgraded.CaretakerRegistrySnapshotForNamespace(context.Background(), f.identity.Namespace)
	if err != nil || len(registry) != 2 {
		t.Fatalf("registry=%+v err=%v", registry, err)
	}
	found, err := upgraded.CaretakerReplacement(context.Background(), replacement.RequestKey, f.identity, replacement.InitiativeID, replacement.ItemKey, replacement.GraphRevision, replacement.CurrentGeneration)
	if err != nil || found == nil || !reflect.DeepEqual(*found, replacement) {
		t.Fatalf("replacement=%+v err=%v", found, err)
	}
	retired, err := upgraded.CaretakerReplacedRegistrations(context.Background(), f.identity.Namespace)
	if err != nil || len(retired) != 1 || retired[0] != predecessor.RegistrationID {
		t.Fatalf("retired=%v err=%v", retired, err)
	}
	before := caretakerUpgradeRows(t, upgraded)
	if _, err := Open(context.Background(), store.dsn); err != nil {
		t.Fatalf("second Open: %v", err)
	}
	if after := caretakerUpgradeRows(t, upgraded); after != before {
		t.Fatalf("second Open changed caretaker rows")
	}
}

func TestCaretakerOpenRefusesAmbiguousUpgradeWithoutPartialWrites(t *testing.T) {
	store := postgresStore(t)
	f := newCaretakerFixture(t, store, "namespace-upgrade-conflict", "upgrade-conflict")
	live := saveCaretakerLaunchFixture(t, store, f, "ambiguous-request", "ambiguous-runtime")
	makeCaretakerRowsOldShape(t, store, f.identity.Namespace)
	encoded, _ := caretakerNamespaceKey(f.identity.Namespace, live.RegistrationID)
	collision := live
	collision.RequestKey = "collision-request"
	collisionRaw, _ := exactCaretakerJSON(collision)
	if _, err := store.psql(context.Background(), `INSERT INTO governance_caretaker_runtimes(registration_id,request_key,scope_key,content_digest) VALUES (`+q(encoded)+`,`+q(collision.RequestKey)+`,`+q(caretakerScopeKey(f.identity))+`,'collision-digest'); INSERT INTO governance_caretaker_registry(registry_key,request_key,registration_id,record) VALUES (`+q(caretakerTenantRequestKey(f.identity, collision.RequestKey))+`,`+q(collision.RequestKey)+`,`+q(encoded)+`,`+q(collisionRaw)+`::jsonb)`); err != nil {
		t.Fatal(err)
	}
	before := caretakerUpgradeRows(t, store)
	if _, err := Open(context.Background(), store.dsn); err == nil {
		t.Fatal("ambiguous upgrade succeeded")
	}
	if after := caretakerUpgradeRows(t, store); after != before {
		t.Fatal("ambiguous upgrade partially migrated rows")
	}
}

func makeCaretakerRowsOldShape(t *testing.T, store *Store, namespace string) {
	t.Helper()
	prefix := lenString(namespace)
	if _, err := store.psql(context.Background(), `BEGIN;
ALTER TABLE governance_caretaker_registry DROP CONSTRAINT governance_caretaker_registry_registration_id_fkey;
ALTER TABLE governance_caretaker_replacements DROP CONSTRAINT governance_caretaker_replacements_registration_id_fkey;
ALTER TABLE governance_caretaker_retirements DROP CONSTRAINT governance_caretaker_retirements_registration_id_fkey;
UPDATE governance_caretaker_runtimes r SET registration_id=(SELECT record->>'registration_id' FROM governance_caretaker_registry g WHERE g.registration_id=r.registration_id) WHERE left(registration_id,length(`+q(prefix)+`))=`+q(prefix)+`;
UPDATE governance_caretaker_registry SET registration_id=record->>'registration_id' WHERE left(registration_id,length(`+q(prefix)+`))=`+q(prefix)+`;
UPDATE governance_caretaker_replacements SET registration_id=record->>'registration_id' WHERE left(registration_id,length(`+q(prefix)+`))=`+q(prefix)+`;
UPDATE governance_caretaker_retirements SET registration_id=regexp_replace(substring(registration_id FROM length(`+q(prefix)+`)+1),'^[0-9]+:','') WHERE left(registration_id,length(`+q(prefix)+`))=`+q(prefix)+`;
ALTER TABLE governance_caretaker_registry ADD CONSTRAINT governance_caretaker_registry_registration_id_fkey FOREIGN KEY(registration_id) REFERENCES governance_caretaker_runtimes(registration_id);
ALTER TABLE governance_caretaker_replacements ADD CONSTRAINT governance_caretaker_replacements_registration_id_fkey FOREIGN KEY(registration_id) REFERENCES governance_caretaker_runtimes(registration_id);
ALTER TABLE governance_caretaker_retirements ADD CONSTRAINT governance_caretaker_retirements_registration_id_fkey FOREIGN KEY(registration_id) REFERENCES governance_caretaker_runtimes(registration_id);
DELETE FROM governance_schema_migrations WHERE version='caretaker-runtime-namespace-v1';
COMMIT;`); err != nil {
		t.Fatal(err)
	}
}

func caretakerUpgradeRows(t *testing.T, store *Store) string {
	t.Helper()
	out, err := store.psql(context.Background(), `SELECT jsonb_agg(to_jsonb(x) ORDER BY table_name,registration_id,registry_key)::text FROM (
 SELECT 'runtimes' table_name,registration_id,null registry_key,request_key,scope_key,content_digest,saved_at::text saved_at,null record FROM governance_caretaker_runtimes
 UNION ALL SELECT 'registry',registration_id,registry_key,request_key,null,null,saved_at::text,record::text FROM governance_caretaker_registry
 UNION ALL SELECT 'replacements',registration_id,registry_key,request_key,null,null,saved_at::text,record::text FROM governance_caretaker_replacements
 UNION ALL SELECT 'retirements',registration_id,null,null,null,null,saved_at::text,null FROM governance_caretaker_retirements
) x`)
	if err != nil {
		t.Fatal(err)
	}
	return strings.TrimSpace(out)
}

func lenString(s string) string { return fmt.Sprintf("%d:%s", len(s), s) }
