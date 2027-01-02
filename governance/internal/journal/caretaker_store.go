package journal

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"reflect"
	"strconv"
	"strings"
)

var ErrCaretakerFactMissing = errors.New("saved caretaker fact not found")
var ErrCaretakerFactConflict = errors.New("saved caretaker fact conflict")

// Caretaker transport records mirror the exact closed Lean JSON shape. These
// types contain saved facts only; they do not contain a copied policy decision.
type CaretakerIdentity struct {
	Tenant      string `json:"tenant"`
	Environment string `json:"environment"`
	Repo        string `json:"repo"`
	Namespace   string `json:"-"`
}

type CaretakerCharter struct {
	Objective  string   `json:"objective"`
	KeyResults []string `json:"key_results"`
	Readable   bool     `json:"readable"`
}

type SavedCaretakerPermission struct {
	Readable                   bool              `json:"readable"`
	Present                    bool              `json:"present"`
	PermissionID               string            `json:"permission_id"`
	State                      string            `json:"state"`
	InitiativeID               string            `json:"initiative_id"`
	ItemKey                    string            `json:"item_key"`
	PlanDigest                 string            `json:"plan_digest"`
	OperationID                string            `json:"operation_id"`
	GraphRevision              int64             `json:"graph_revision"`
	GrantVersion               int64             `json:"grant_version"`
	Identity                   CaretakerIdentity `json:"identity"`
	ExpiresEpochS              int64             `json:"expires_epoch_s"`
	ApprovedAreas              []string          `json:"approved_areas"`
	MaxReplacements            *int64            `json:"max_replacements"`
	AllowedEndpoints           []string          `json:"allowed_endpoints"`
	AllowedRepos               []string          `json:"allowed_repos"`
	AllowedLandingDestinations []string          `json:"allowed_landing_destinations"`
	AllowedQueues              []string          `json:"allowed_queues"`
	AllowedBlobs               []string          `json:"allowed_blobs"`
	AllowedSupervisors         []string          `json:"allowed_supervisors"`
	AllowedCharters            []string          `json:"allowed_charters"`
	AllowedEpics               []string          `json:"allowed_epics"`
	AllowedChildLandings       []string          `json:"allowed_child_landings"`
}

type SavedCaretakerLease struct {
	Readable              bool              `json:"readable"`
	Present               bool              `json:"present"`
	Identity              CaretakerIdentity `json:"identity"`
	HolderID              string            `json:"holder_id"`
	HolderGeneration      int64             `json:"holder_generation"`
	ExpiresEpochS         int64             `json:"expires_epoch_s"`
	ServiceRegistrationID string            `json:"service_registration_id"`
}

type CaretakerServiceIsolation struct {
	Identity           CaretakerIdentity `json:"identity"`
	ServiceID          string            `json:"service_id"`
	HolderID           string            `json:"holder_id"`
	HolderGeneration   int64             `json:"holder_generation"`
	Endpoint           string            `json:"endpoint"`
	Repository         string            `json:"repository"`
	LandingDestination string            `json:"landing_destination"`
	QueueName          string            `json:"queue_name"`
	BlobNamespace      string            `json:"blob_namespace"`
	SupervisorID       string            `json:"supervisor_id"`
	CharterID          string            `json:"charter_id"`
	EpicID             string            `json:"epic_id"`
	ChildLanding       string            `json:"child_landing"`
	RegistrationID     string            `json:"registration_id"`
}

type LiveCaretaker struct {
	Role                  string            `json:"role"`
	Identity              CaretakerIdentity `json:"identity"`
	InitiativeID          string            `json:"initiative_id"`
	ItemKey               string            `json:"item_key"`
	PlanDigest            string            `json:"plan_digest"`
	OperationID           string            `json:"operation_id"`
	GraphRevision         int64             `json:"graph_revision"`
	ApprovedAreas         []string          `json:"approved_areas"`
	Charter               CaretakerCharter  `json:"charter"`
	PermissionID          string            `json:"permission_id"`
	GrantVersion          int64             `json:"grant_version"`
	ServiceID             string            `json:"service_id"`
	ServiceRegistrationID string            `json:"service_registration_id"`
	HolderID              string            `json:"holder_id"`
	Endpoint              string            `json:"endpoint"`
	Repository            string            `json:"repository"`
	LandingDestination    string            `json:"landing_destination"`
	QueueName             string            `json:"queue_name"`
	BlobNamespace         string            `json:"blob_namespace"`
	SupervisorID          string            `json:"supervisor_id"`
	CharterID             string            `json:"charter_id"`
	EpicID                string            `json:"epic_id"`
	ChildLanding          string            `json:"child_landing"`
	RegistrationID        string            `json:"registration_id"`
	Generation            int64             `json:"generation"`
	Status                string            `json:"status"`
	RequestKey            string            `json:"request_key"`
}

type CaretakerReplacementRecord struct {
	RequestKey            string            `json:"request_key"`
	SourceEvent           string            `json:"source_event"`
	CurrentGeneration     int64             `json:"current_generation"`
	SuccessorGeneration   int64             `json:"successor_generation"`
	Identity              CaretakerIdentity `json:"identity"`
	InitiativeID          string            `json:"initiative_id"`
	ItemKey               string            `json:"item_key"`
	PlanDigest            string            `json:"plan_digest"`
	OperationID           string            `json:"operation_id"`
	GraphRevision         int64             `json:"graph_revision"`
	CharterKey            string            `json:"charter_key"`
	ApprovedAreas         []string          `json:"approved_areas"`
	PermissionID          string            `json:"permission_id"`
	GrantVersion          int64             `json:"grant_version"`
	ServiceID             string            `json:"service_id"`
	ServiceRegistrationID string            `json:"service_registration_id"`
	HolderID              string            `json:"holder_id"`
	Endpoint              string            `json:"endpoint"`
	Repository            string            `json:"repository"`
	LandingDestination    string            `json:"landing_destination"`
	QueueName             string            `json:"queue_name"`
	BlobNamespace         string            `json:"blob_namespace"`
	SupervisorID          string            `json:"supervisor_id"`
	CharterID             string            `json:"charter_id"`
	EpicID                string            `json:"epic_id"`
	ChildLanding          string            `json:"child_landing"`
	RegistrationID        string            `json:"registration_id"`
	ReplacementCount      int64             `json:"replacement_count"`
}

type CaretakerProgressItem struct {
	ItemKey string `json:"item_key"`
	Fact    string `json:"fact"`
}

type SavedCaretakerReplacementEvent struct {
	Identity           CaretakerIdentity `json:"identity"`
	RegistrationID     string            `json:"registration_id"`
	Generation         int64             `json:"generation"`
	Enabled            bool              `json:"enabled"`
	HealthAction       string            `json:"health_action"`
	ReplacementTrigger bool              `json:"replacement_trigger"`
	Reconciled         bool              `json:"reconciled"`
	RequestKey         string            `json:"request_key"`
	SourceEvent        string            `json:"source_event"`
}

type SavedCaretakerProgress struct {
	RequestKey       string                  `json:"request_key"`
	Identity         CaretakerIdentity       `json:"identity"`
	InitiativeID     string                  `json:"initiative_id"`
	PlanDigest       string                  `json:"plan_digest"`
	OperationID      string                  `json:"operation_id"`
	WorkID           string                  `json:"work_id"`
	RequiredItemKeys []string                `json:"required_item_keys"`
	OwnedItemResults []CaretakerProgressItem `json:"owned_item_results"`
}

func decodeCaretaker[T any](raw string) (T, error) {
	var v T
	if raw == "" {
		return v, ErrCaretakerFactMissing
	}
	if len(raw) > 1<<20 {
		return v, errors.New("saved caretaker fact exceeds production limit")
	}
	if err := exactCaretakerShape([]byte(raw), reflect.TypeOf(v)); err != nil {
		return v, fmt.Errorf("saved caretaker fact shape: %w", err)
	}
	dec := json.NewDecoder(strings.NewReader(raw))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&v); err != nil {
		return v, err
	}
	var extra any
	if err := dec.Decode(&extra); err != io.EOF {
		if err == nil {
			return v, errors.New("saved caretaker fact has trailing JSON")
		}
		return v, err
	}
	return v, nil
}

// exactCaretakerShape validates persisted JSON before Go zero values can hide a
// missing or null member. The *only* permitted nullable field is a pointer,
// currently the optional replacement cap.
func exactCaretakerShape(raw []byte, typ reflect.Type) error {
	for typ.Kind() == reflect.Pointer {
		typ = typ.Elem()
	}
	if typ.Kind() != reflect.Struct {
		return nil
	}
	dec := json.NewDecoder(strings.NewReader(string(raw)))
	start, err := dec.Token()
	if err != nil {
		return err
	}
	if d, ok := start.(json.Delim); !ok || d != '{' {
		return errors.New("record is not an object")
	}
	members := make(map[string]json.RawMessage, typ.NumField())
	fields := make(map[string]reflect.Type, typ.NumField())
	for i := 0; i < typ.NumField(); i++ {
		f := typ.Field(i)
		name := strings.Split(f.Tag.Get("json"), ",")[0]
		if name == "" || name == "-" {
			continue
		}
		fields[name] = f.Type
	}
	for dec.More() {
		t, err := dec.Token()
		if err != nil {
			return err
		}
		name, ok := t.(string)
		if !ok {
			return errors.New("record member is not a string")
		}
		if _, exists := members[name]; exists {
			return fmt.Errorf("duplicate member %q", name)
		}
		fieldType, known := fields[name]
		if !known {
			return fmt.Errorf("unknown member %q", name)
		}
		var value json.RawMessage
		if err := dec.Decode(&value); err != nil {
			return err
		}
		if strings.TrimSpace(string(value)) == "null" && fieldType.Kind() != reflect.Pointer {
			return fmt.Errorf("member %q is null", name)
		}
		members[name] = value
		base := fieldType
		for base.Kind() == reflect.Pointer {
			base = base.Elem()
		}
		if base.Kind() == reflect.Struct {
			if err := exactCaretakerShape(value, base); err != nil {
				return fmt.Errorf("member %q: %w", name, err)
			}
		}
		if fieldType.Kind() == reflect.Slice {
			var bounded []json.RawMessage
			if err := json.Unmarshal(value, &bounded); err != nil {
				return fmt.Errorf("member %q: %w", name, err)
			}
			if len(bounded) > 128 {
				return fmt.Errorf("member %q exceeds production list limit", name)
			}
			itemType := fieldType.Elem()
			for itemType.Kind() == reflect.Pointer {
				itemType = itemType.Elem()
			}
			if itemType.Kind() == reflect.Struct {
				var items []json.RawMessage
				if err := json.Unmarshal(value, &items); err != nil {
					return fmt.Errorf("member %q: %w", name, err)
				}
				for i, item := range items {
					if err := exactCaretakerShape(item, itemType); err != nil {
						return fmt.Errorf("member %q[%d]: %w", name, i, err)
					}
				}
			}
		}
	}
	if _, err := dec.Token(); err != nil {
		return err
	}
	var trailing any
	if err := dec.Decode(&trailing); err != io.EOF {
		if err == nil {
			return errors.New("trailing JSON")
		}
		return err
	}
	for name := range fields {
		if _, ok := members[name]; !ok {
			return fmt.Errorf("missing member %q", name)
		}
	}
	return nil
}

func exactCaretakerJSON(v any) (string, error) { b, err := json.Marshal(v); return string(b), err }
func caretakerScopeKey(i CaretakerIdentity) string {
	prefix := ""
	if i.Namespace != "" {
		prefix = fmt.Sprintf("%d:%s", len(i.Namespace), i.Namespace)
	}
	return prefix + fmt.Sprintf("%d:%s%d:%s%d:%s", len(i.Tenant), i.Tenant, len(i.Environment), i.Environment, len(i.Repo), i.Repo)
}
func caretakerTenantRequestKey(identity CaretakerIdentity, requestKey string) string {
	return caretakerScopeKey(identity) + fmt.Sprintf("%d:%s", len(requestKey), requestKey)
}

func caretakerNamespaceKey(namespace, value string) (string, error) {
	if namespace == "" || value == "" {
		return "", errors.New("caretaker namespace and value are required")
	}
	return fmt.Sprintf("%d:%s%d:%s", len(namespace), namespace, len(value), value), nil
}

func (s *Store) saveCaretakerPermission(ctx context.Context, p SavedCaretakerPermission) error {
	key, err := caretakerNamespaceKey(p.Identity.Namespace, p.PermissionID)
	if err != nil {
		return err
	}
	raw, err := exactCaretakerJSON(p)
	if err != nil {
		return err
	}
	out, err := s.psql(ctx, fmt.Sprintf(`WITH ins AS (INSERT INTO governance_caretaker_permissions(permission_id,record) VALUES (%s,%s::jsonb) ON CONFLICT(permission_id) DO NOTHING RETURNING true) SELECT COALESCE((SELECT true FROM ins), (record=%s::jsonb)) FROM governance_caretaker_permissions WHERE permission_id=%s`, q(key), q(raw), q(raw), q(key)))
	if err != nil {
		return err
	}
	if out != "t" {
		return ErrCaretakerFactConflict
	}
	return nil
}
func (s *Store) ReadCaretakerPermission(ctx context.Context, namespace, permissionID string) (SavedCaretakerPermission, error) {
	key, err := caretakerNamespaceKey(namespace, permissionID)
	if err != nil {
		return SavedCaretakerPermission{}, err
	}
	out, err := s.psql(ctx, `SELECT record::text FROM governance_caretaker_permissions WHERE permission_id=`+q(key))
	if err != nil {
		return SavedCaretakerPermission{}, err
	}
	v, err := decodeCaretaker[SavedCaretakerPermission](out)
	if err != nil {
		return SavedCaretakerPermission{}, err
	}
	if v.PermissionID != permissionID {
		return SavedCaretakerPermission{}, ErrCaretakerFactConflict
	}
	v.Identity.Namespace = namespace
	return v, nil
}
func (s *Store) saveCaretakerLease(ctx context.Context, l SavedCaretakerLease) error {
	raw, err := exactCaretakerJSON(l)
	if err != nil {
		return err
	}
	key := caretakerScopeKey(l.Identity)
	out, err := s.psql(ctx, fmt.Sprintf(`WITH ins AS (INSERT INTO governance_caretaker_leases(scope_key,record) VALUES (%s,%s::jsonb) ON CONFLICT(scope_key) DO UPDATE SET record=EXCLUDED.record WHERE (governance_caretaker_leases.record->>'holder_generation')::bigint < (EXCLUDED.record->>'holder_generation')::bigint OR (governance_caretaker_leases.record=%s::jsonb) RETURNING true) SELECT true FROM ins UNION ALL SELECT true FROM governance_caretaker_leases WHERE scope_key=%s AND record=%s::jsonb AND NOT EXISTS (SELECT 1 FROM ins)`, q(key), q(raw), q(raw), q(key), q(raw)))
	if err != nil {
		return err
	}
	if out != "t" {
		return ErrCaretakerFactConflict
	}
	return nil
}
func (s *Store) ReadCaretakerLease(ctx context.Context, identity CaretakerIdentity) (SavedCaretakerLease, error) {
	out, err := s.psql(ctx, `SELECT record::text FROM governance_caretaker_leases WHERE scope_key=`+q(caretakerScopeKey(identity)))
	if err != nil {
		return SavedCaretakerLease{}, err
	}
	v, err := decodeCaretaker[SavedCaretakerLease](out)
	if err != nil {
		return SavedCaretakerLease{}, err
	}
	if v.Identity.Tenant != identity.Tenant || v.Identity.Environment != identity.Environment || v.Identity.Repo != identity.Repo {
		return SavedCaretakerLease{}, ErrCaretakerFactConflict
	}
	v.Identity.Namespace = identity.Namespace
	return v, nil
}
func (s *Store) saveCaretakerService(ctx context.Context, service CaretakerServiceIsolation) error {
	key, err := caretakerNamespaceKey(service.Identity.Namespace, service.ServiceID)
	if err != nil {
		return err
	}
	raw, err := exactCaretakerJSON(service)
	if err != nil {
		return err
	}
	out, err := s.psql(ctx, fmt.Sprintf(`WITH ins AS (INSERT INTO governance_caretaker_services(service_id,record) VALUES (%s,%s::jsonb) ON CONFLICT(service_id) DO UPDATE SET record=EXCLUDED.record WHERE (governance_caretaker_services.record->>'holder_generation')::bigint < (EXCLUDED.record->>'holder_generation')::bigint OR governance_caretaker_services.record=EXCLUDED.record RETURNING true) SELECT true FROM ins UNION ALL SELECT true FROM governance_caretaker_services WHERE service_id=%s AND record=%s::jsonb AND NOT EXISTS (SELECT 1 FROM ins)`, q(key), q(raw), q(key), q(raw)))
	if err != nil {
		return err
	}
	if out != "t" {
		return ErrCaretakerFactConflict
	}
	return nil
}
func (s *Store) ReadCaretakerService(ctx context.Context, namespace, serviceID string) (CaretakerServiceIsolation, error) {
	key, err := caretakerNamespaceKey(namespace, serviceID)
	if err != nil {
		return CaretakerServiceIsolation{}, err
	}
	out, err := s.psql(ctx, `SELECT record::text FROM governance_caretaker_services WHERE service_id=`+q(key))
	if err != nil {
		return CaretakerServiceIsolation{}, err
	}
	v, err := decodeCaretaker[CaretakerServiceIsolation](out)
	if err != nil {
		return CaretakerServiceIsolation{}, err
	}
	if v.ServiceID != serviceID {
		return CaretakerServiceIsolation{}, ErrCaretakerFactConflict
	}
	v.Identity.Namespace = namespace
	return v, nil
}

func (s *Store) saveCaretakerRuntime(ctx context.Context, registrationID, requestKey, contentDigest string, identity CaretakerIdentity) (string, error) {
	if registrationID == "" || requestKey == "" || contentDigest == "" {
		return "", errors.New("caretaker runtime registration is incomplete")
	}
	out, err := s.psql(ctx, fmt.Sprintf(`WITH ins AS (INSERT INTO governance_caretaker_runtimes(registration_id,request_key,scope_key,content_digest) VALUES (%s,%s,%s,%s) ON CONFLICT(request_key,scope_key,content_digest) DO NOTHING RETURNING registration_id) SELECT registration_id FROM ins UNION ALL SELECT registration_id FROM governance_caretaker_runtimes WHERE request_key=%s AND scope_key=%s AND content_digest=%s AND NOT EXISTS (SELECT 1 FROM ins)`, q(registrationID), q(requestKey), q(caretakerScopeKey(identity)), q(contentDigest), q(requestKey), q(caretakerScopeKey(identity)), q(contentDigest)))
	if err != nil {
		return "", err
	}
	if out == "" {
		return "", ErrCaretakerFactConflict
	}
	return out, nil
}
func (s *Store) ReadCaretakerRuntime(ctx context.Context, requestKey, contentDigest string, identity CaretakerIdentity) (string, error) {
	out, err := s.psql(ctx, `SELECT registration_id FROM governance_caretaker_runtimes WHERE request_key=`+q(requestKey)+` AND scope_key=`+q(caretakerScopeKey(identity))+` AND content_digest=`+q(contentDigest))
	if err != nil {
		return "", err
	}
	if out == "" {
		return "", ErrCaretakerFactMissing
	}
	return out, nil
}
func (s *Store) CaretakerRegistry(ctx context.Context) ([]LiveCaretaker, error) {
	return s.caretakerRegistry(ctx, "")
}
func (s *Store) CaretakerRegistryForNamespace(ctx context.Context, namespace string) ([]LiveCaretaker, error) {
	if namespace == "" {
		return nil, errors.New("caretaker namespace is required")
	}
	return s.caretakerRegistry(ctx, namespace)
}
func (s *Store) caretakerRegistry(ctx context.Context, namespace string) ([]LiveCaretaker, error) {
	where := ""
	prefix := fmt.Sprintf("%d:%s", len(namespace), namespace)
	if namespace != "" {
		where = ` WHERE left(registry_key,length(` + q(prefix) + `))=` + q(prefix)
	}
	out, err := s.psql(ctx, `SELECT registry_key,record::text FROM governance_caretaker_registry`+where+` ORDER BY saved_at,request_key LIMIT 1025`)
	if err != nil {
		return nil, err
	}
	rows := make([]LiveCaretaker, 0)
	for _, line := range splitPSQLRows(out) {
		parts := strings.SplitN(line, "\t", 2)
		if len(parts) != 2 {
			return nil, ErrCaretakerFactConflict
		}
		v, err := decodeCaretaker[LiveCaretaker](parts[1])
		if err != nil {
			return nil, err
		}
		v.Identity.Namespace = namespace
		key := caretakerTenantRequestKey(v.Identity, v.RequestKey)
		if namespace == "" {
			keyWithoutNamespace := caretakerTenantRequestKey(v.Identity, v.RequestKey)
			if parts[0] != keyWithoutNamespace && !strings.HasSuffix(parts[0], keyWithoutNamespace) {
				return nil, ErrCaretakerFactConflict
			}
		} else if parts[0] != key {
			return nil, ErrCaretakerFactConflict
		}
		rows = append(rows, v)
		if len(rows) > 1024 {
			return nil, errors.New("caretaker registry exceeds production record limit")
		}
	}
	return rows, nil
}
func (s *Store) CaretakerRegistryRevision(ctx context.Context) (string, error) {
	return s.caretakerRegistryRevision(ctx, "")
}

func (s *Store) CaretakerRegistryRevisionForNamespace(ctx context.Context, namespace string) (string, error) {
	if namespace == "" {
		return "", errors.New("caretaker namespace is required")
	}
	return s.caretakerRegistryRevision(ctx, namespace)
}

func (s *Store) caretakerRegistryRevision(ctx context.Context, namespace string) (string, error) {
	where := ""
	if namespace != "" {
		prefix := fmt.Sprintf("%d:%s", len(namespace), namespace)
		where = ` WHERE left(registry_key,length(` + q(prefix) + `))=` + q(prefix)
	}
	out, err := s.psql(ctx, `SELECT md5(COALESCE(string_agg(record::text,E'\n' ORDER BY registry_key),'')) FROM governance_caretaker_registry`+where)
	if err != nil {
		return "", err
	}
	if out == "" {
		return "", errors.New("caretaker registry revision is unreadable")
	}
	return out, nil
}

// SaveCaretakerLaunchEffect commits the allocated runtime and exact allowing
// registry answer in one transaction. It is the only production launch save:
// a failed transaction can never leave an allocated authoritative runtime.
func (s *Store) SaveCaretakerLaunchEffect(ctx context.Context, v LiveCaretaker, contentDigest, scopeLock, registryRevision string, permission SavedCaretakerPermission, lease SavedCaretakerLease, service CaretakerServiceIsolation) error {
	if v.RegistrationID == "" || v.RequestKey == "" || contentDigest == "" || scopeLock == "" || registryRevision == "" {
		return errors.New("caretaker launch effect is incomplete")
	}
	raw, err := exactCaretakerJSON(v)
	if err != nil {
		return err
	}
	permissionRaw, err := exactCaretakerJSON(permission)
	if err != nil {
		return err
	}
	leaseRaw, err := exactCaretakerJSON(lease)
	if err != nil {
		return err
	}
	serviceRaw, err := exactCaretakerJSON(service)
	if err != nil {
		return err
	}
	permissionKey, err := caretakerNamespaceKey(v.Identity.Namespace, permission.PermissionID)
	if err != nil {
		return err
	}
	serviceKey, err := caretakerNamespaceKey(v.Identity.Namespace, service.ServiceID)
	if err != nil {
		return err
	}
	permissionSnapshot := `NOT EXISTS (SELECT 1 FROM governance_caretaker_permissions WHERE permission_id=` + q(permissionKey) + `)`
	if permission.Present {
		permissionSnapshot = `EXISTS (SELECT 1 FROM governance_caretaker_permissions WHERE permission_id=` + q(permissionKey) + ` AND record=` + q(permissionRaw) + `::jsonb)`
	}
	leaseSnapshot := `NOT EXISTS (SELECT 1 FROM governance_caretaker_leases WHERE scope_key=` + q(caretakerScopeKey(v.Identity)) + `)`
	if lease.Present {
		leaseSnapshot = `EXISTS (SELECT 1 FROM governance_caretaker_leases WHERE scope_key=` + q(caretakerScopeKey(v.Identity)) + ` AND record=` + q(leaseRaw) + `::jsonb)`
	}
	serviceSnapshot := `EXISTS (SELECT 1 FROM governance_caretaker_services WHERE service_id=` + q(serviceKey) + ` AND record=` + q(serviceRaw) + `::jsonb)`
	key := caretakerTenantRequestKey(v.Identity, v.RequestKey)
	prefix := fmt.Sprintf("%d:%s", len(v.Identity.Namespace), v.Identity.Namespace)
	statements := fmt.Sprintf(`BEGIN; SELECT pg_advisory_xact_lock(hashtextextended(%s, 0));
DO $snapshot$ BEGIN IF (SELECT md5(COALESCE(string_agg(record::text,E'\n' ORDER BY registry_key),'')) FROM governance_caretaker_registry WHERE left(registry_key,length(%s))=%s) <> %s OR NOT (%s) OR NOT (%s) OR NOT (%s) THEN RAISE EXCEPTION 'saved caretaker registry conflict'; END IF; END $snapshot$;
INSERT INTO governance_caretaker_runtimes(registration_id,request_key,scope_key,content_digest) VALUES (%s,%s,%s,%s) ON CONFLICT(request_key,scope_key,content_digest) DO NOTHING;
INSERT INTO governance_caretaker_registry(registry_key,request_key,registration_id,record) VALUES (%s,%s,%s,%s::jsonb) ON CONFLICT(registry_key) DO NOTHING;
DO $check$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM governance_caretaker_runtimes WHERE registration_id=%s AND request_key=%s AND scope_key=%s AND content_digest=%s)
    OR NOT EXISTS (SELECT 1 FROM governance_caretaker_registry WHERE registry_key=%s AND registration_id=%s AND record=%s::jsonb) THEN
   RAISE EXCEPTION 'saved caretaker launch conflict';
 END IF;
END $check$;
COMMIT;`, q(scopeLock), q(prefix), q(prefix), q(registryRevision), permissionSnapshot, leaseSnapshot, serviceSnapshot, q(v.RegistrationID), q(v.RequestKey), q(caretakerScopeKey(v.Identity)), q(contentDigest), q(key), q(v.RequestKey), q(v.RegistrationID), q(raw), q(v.RegistrationID), q(v.RequestKey), q(caretakerScopeKey(v.Identity)), q(contentDigest), q(key), q(v.RegistrationID), q(raw))
	_, err = s.psql(ctx, statements)
	if err != nil {
		if strings.Contains(err.Error(), "saved caretaker launch conflict") || strings.Contains(err.Error(), "saved caretaker registry conflict") {
			return ErrCaretakerFactConflict
		}
		return err
	}
	return nil
}

func (s *Store) saveCaretakerLaunch(ctx context.Context, v LiveCaretaker) error {
	raw, err := exactCaretakerJSON(v)
	if err != nil {
		return err
	}
	key := caretakerTenantRequestKey(v.Identity, v.RequestKey)
	out, err := s.psql(ctx, fmt.Sprintf(`WITH ins AS (INSERT INTO governance_caretaker_registry(registry_key,request_key,registration_id,record) VALUES (%s,%s,%s,%s::jsonb) ON CONFLICT(registry_key) DO NOTHING RETURNING true) SELECT COALESCE((SELECT true FROM ins), (registration_id=%s AND record=%s::jsonb)) FROM governance_caretaker_registry WHERE registry_key=%s`, q(key), q(v.RequestKey), q(v.RegistrationID), q(raw), q(v.RegistrationID), q(raw), q(key)))
	if err != nil {
		return err
	}
	if out != "t" {
		return ErrCaretakerFactConflict
	}
	return nil
}

func (s *Store) CaretakerReplacement(ctx context.Context, requestKey string, identity CaretakerIdentity, initiativeID, itemKey string, graphRevision, currentGeneration int64) (*CaretakerReplacementRecord, error) {
	out, err := s.psql(ctx, `SELECT record::text FROM governance_caretaker_replacements WHERE registry_key=`+q(caretakerTenantRequestKey(identity, requestKey))+` OR (record->'identity'->>'tenant'=`+q(identity.Tenant)+` AND record->'identity'->>'environment'=`+q(identity.Environment)+` AND record->'identity'->>'repo'=`+q(identity.Repo)+` AND record->>'initiative_id'=`+q(initiativeID)+` AND record->>'item_key'=`+q(itemKey)+` AND (record->>'graph_revision')::bigint=`+strconv.FormatInt(graphRevision, 10)+` AND (record->>'current_generation')::bigint=`+strconv.FormatInt(currentGeneration, 10)+`) ORDER BY registry_key`)
	if err != nil {
		return nil, err
	}
	raws := splitPSQLRows(out)
	if len(raws) == 0 {
		return nil, nil
	}
	if len(raws) > 1 {
		return nil, ErrCaretakerFactConflict
	}
	v, err := decodeCaretaker[CaretakerReplacementRecord](raws[0])
	return &v, err
}
func (s *Store) saveCaretakerReplacement(ctx context.Context, v CaretakerReplacementRecord) error {
	raw, err := exactCaretakerJSON(v)
	if err != nil {
		return err
	}
	key := caretakerTenantRequestKey(v.Identity, v.RequestKey)
	out, err := s.psql(ctx, fmt.Sprintf(`WITH ins AS (INSERT INTO governance_caretaker_replacements(registry_key,request_key,registration_id,record) VALUES (%s,%s,%s,%s::jsonb) ON CONFLICT(registry_key) DO NOTHING RETURNING true) SELECT COALESCE((SELECT true FROM ins), (registration_id=%s AND record=%s::jsonb)) FROM governance_caretaker_replacements WHERE registry_key=%s`, q(key), q(v.RequestKey), q(v.RegistrationID), q(raw), q(v.RegistrationID), q(raw), q(key)))
	if err != nil {
		return err
	}
	if out != "t" {
		return ErrCaretakerFactConflict
	}
	return nil
}
func (s *Store) saveCaretakerReplacementEvent(ctx context.Context, event SavedCaretakerReplacementEvent) error {
	key, err := caretakerNamespaceKey(event.Identity.Namespace, event.RegistrationID)
	if err != nil {
		return err
	}
	raw, err := exactCaretakerJSON(event)
	if err != nil {
		return err
	}
	out, err := s.psql(ctx, fmt.Sprintf(`WITH ins AS (INSERT INTO governance_caretaker_replacement_events(registration_id,record) VALUES (%s,%s::jsonb) ON CONFLICT(registration_id) DO UPDATE SET record=EXCLUDED.record WHERE (governance_caretaker_replacement_events.record->>'generation')::bigint < (EXCLUDED.record->>'generation')::bigint RETURNING true) SELECT true FROM ins UNION ALL SELECT true FROM governance_caretaker_replacement_events WHERE registration_id=%s AND record=%s::jsonb AND NOT EXISTS (SELECT 1 FROM ins)`, q(key), q(raw), q(key), q(raw)))
	if err != nil {
		return err
	}
	if out != "t" {
		return ErrCaretakerFactConflict
	}
	return nil
}
func (s *Store) ReadCaretakerReplacementEvent(ctx context.Context, identity CaretakerIdentity, registrationID string) (SavedCaretakerReplacementEvent, error) {
	key, err := caretakerNamespaceKey(identity.Namespace, registrationID)
	if err != nil {
		return SavedCaretakerReplacementEvent{}, err
	}
	out, err := s.psql(ctx, `SELECT record::text FROM governance_caretaker_replacement_events WHERE registration_id=`+q(key))
	if err != nil {
		return SavedCaretakerReplacementEvent{}, err
	}
	v, err := decodeCaretaker[SavedCaretakerReplacementEvent](out)
	if err != nil {
		return SavedCaretakerReplacementEvent{}, err
	}
	if v.RegistrationID != registrationID || v.Identity.Tenant != identity.Tenant || v.Identity.Environment != identity.Environment || v.Identity.Repo != identity.Repo {
		return SavedCaretakerReplacementEvent{}, ErrCaretakerFactConflict
	}
	v.Identity.Namespace = identity.Namespace
	return v, nil
}

func (s *Store) CaretakerReplacementCount(ctx context.Context, identity CaretakerIdentity, initiativeID, itemKey string, graphRevision int64) (int64, error) {
	out, err := s.psql(ctx, `SELECT count(*) FROM governance_caretaker_replacements WHERE record->'identity'->>'tenant'=`+q(identity.Tenant)+` AND record->'identity'->>'environment'=`+q(identity.Environment)+` AND record->'identity'->>'repo'=`+q(identity.Repo)+` AND record->>'initiative_id'=`+q(initiativeID)+` AND record->>'item_key'=`+q(itemKey)+` AND (record->>'graph_revision')::bigint=`+strconv.FormatInt(graphRevision, 10))
	if err != nil {
		return 0, err
	}
	return strconv.ParseInt(out, 10, 64)
}

func (s *Store) SaveCaretakerReplacementEffectExact(ctx context.Context, replacement CaretakerReplacementRecord, predecessorRegistration, runtimeDigest, scopeLock, registryRevision string, successor LiveCaretaker, permission SavedCaretakerPermission, lease SavedCaretakerLease, service CaretakerServiceIsolation, event SavedCaretakerReplacementEvent) error {
	if scopeLock == "" || runtimeDigest == "" || registryRevision == "" {
		return errors.New("caretaker replacement effect is incomplete")
	}
	rawReplacement, err := exactCaretakerJSON(replacement)
	if err != nil {
		return err
	}
	rawSuccessor, err := exactCaretakerJSON(successor)
	if err != nil {
		return err
	}
	permissionRaw, err := exactCaretakerJSON(permission)
	if err != nil {
		return err
	}
	leaseRaw, err := exactCaretakerJSON(lease)
	if err != nil {
		return err
	}
	serviceRaw, err := exactCaretakerJSON(service)
	if err != nil {
		return err
	}
	eventRaw, err := exactCaretakerJSON(event)
	if err != nil {
		return err
	}
	permissionKey, err := caretakerNamespaceKey(replacement.Identity.Namespace, permission.PermissionID)
	if err != nil {
		return err
	}
	serviceKey, err := caretakerNamespaceKey(replacement.Identity.Namespace, service.ServiceID)
	if err != nil {
		return err
	}
	eventKey, err := caretakerNamespaceKey(replacement.Identity.Namespace, event.RegistrationID)
	if err != nil {
		return err
	}
	replacementKey := caretakerTenantRequestKey(replacement.Identity, replacement.RequestKey)
	successorKey := caretakerTenantRequestKey(successor.Identity, successor.RequestKey)
	leaseSnapshot := `NOT EXISTS (SELECT 1 FROM governance_caretaker_leases WHERE scope_key=` + q(caretakerScopeKey(replacement.Identity)) + `)`
	if lease.Present {
		leaseSnapshot = `EXISTS (SELECT 1 FROM governance_caretaker_leases WHERE scope_key=` + q(caretakerScopeKey(replacement.Identity)) + ` AND record=` + q(leaseRaw) + `::jsonb)`
	}
	prefix := fmt.Sprintf("%d:%s", len(replacement.Identity.Namespace), replacement.Identity.Namespace)
	statements := fmt.Sprintf(`BEGIN; SELECT pg_advisory_xact_lock(hashtextextended(%s, 0));
DO $authority$ BEGIN IF (SELECT md5(COALESCE(string_agg(record::text,E'\n' ORDER BY registry_key),'')) FROM governance_caretaker_registry WHERE left(registry_key,length(%s))=%s) <> %s OR NOT EXISTS (SELECT 1 FROM governance_caretaker_permissions WHERE permission_id=%s AND record=%s::jsonb) OR NOT (%s) OR NOT EXISTS (SELECT 1 FROM governance_caretaker_services WHERE service_id=%s AND record=%s::jsonb) OR NOT EXISTS (SELECT 1 FROM governance_caretaker_replacement_events WHERE registration_id=%s AND record=%s::jsonb) THEN RAISE EXCEPTION 'saved caretaker authority conflict'; END IF; END $authority$;
DO $predecessor$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM governance_caretaker_replacements WHERE registry_key=%s AND registration_id=%s AND record=%s::jsonb)
    AND NOT EXISTS (SELECT 1 FROM governance_caretaker_registry WHERE registration_id=%s AND record->>'status'='live' AND (record->>'generation')::bigint=%d) THEN
   RAISE EXCEPTION 'saved caretaker predecessor conflict';
 END IF;
END $predecessor$;
INSERT INTO governance_caretaker_runtimes(registration_id,request_key,scope_key,content_digest) VALUES (%s,%s,%s,%s) ON CONFLICT(request_key,scope_key,content_digest) DO NOTHING;
INSERT INTO governance_caretaker_replacements(registry_key,request_key,registration_id,record) VALUES (%s,%s,%s,%s::jsonb) ON CONFLICT(registry_key) DO NOTHING;
UPDATE governance_caretaker_registry SET record=jsonb_set(record,'{status}',%s::jsonb) WHERE registration_id=%s AND record->>'status'='live' AND (record->>'generation')::bigint=%d;
INSERT INTO governance_caretaker_registry(registry_key,request_key,registration_id,record) VALUES (%s,%s,%s,%s::jsonb) ON CONFLICT(registry_key) DO NOTHING;
INSERT INTO governance_caretaker_retirements(registration_id) VALUES (%s) ON CONFLICT DO NOTHING;
DO $check$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM governance_caretaker_runtimes WHERE registration_id=%s AND request_key=%s AND scope_key=%s AND content_digest=%s)
    OR NOT EXISTS (SELECT 1 FROM governance_caretaker_replacements WHERE registry_key=%s AND registration_id=%s AND record=%s::jsonb)
    OR NOT EXISTS (SELECT 1 FROM governance_caretaker_registry WHERE registration_id=%s AND record->>'status'='retired')
    OR NOT EXISTS (SELECT 1 FROM governance_caretaker_registry WHERE registry_key=%s AND registration_id=%s AND record=%s::jsonb)
    OR NOT EXISTS (SELECT 1 FROM governance_caretaker_retirements WHERE registration_id=%s) THEN
   RAISE EXCEPTION 'saved caretaker replacement conflict';
 END IF;
END $check$;
COMMIT;`, q(scopeLock), q(prefix), q(prefix), q(registryRevision), q(permissionKey), q(permissionRaw), leaseSnapshot, q(serviceKey), q(serviceRaw), q(eventKey), q(eventRaw), q(replacementKey), q(replacement.RegistrationID), q(rawReplacement), q(predecessorRegistration), replacement.CurrentGeneration, q(replacement.RegistrationID), q(replacement.RequestKey), q(caretakerScopeKey(replacement.Identity)), q(runtimeDigest), q(replacementKey), q(replacement.RequestKey), q(replacement.RegistrationID), q(rawReplacement), q(`"retired"`), q(predecessorRegistration), replacement.CurrentGeneration, q(successorKey), q(successor.RequestKey), q(successor.RegistrationID), q(rawSuccessor), q(predecessorRegistration), q(replacement.RegistrationID), q(replacement.RequestKey), q(caretakerScopeKey(replacement.Identity)), q(runtimeDigest), q(replacementKey), q(replacement.RegistrationID), q(rawReplacement), q(predecessorRegistration), q(successorKey), q(successor.RegistrationID), q(rawSuccessor), q(predecessorRegistration))
	_, err = s.psql(ctx, statements)
	return err
}

// SaveCaretakerReplacementEffect is retained as an adapter for journal
// migration fixtures. Production uses the exact method so a new runtime cannot
// be claimed before the replacement transaction commits.
func (s *Store) saveCaretakerReplacementEffect(ctx context.Context, replacement CaretakerReplacementRecord, predecessorRegistration string, successor LiveCaretaker) error {
	parts, err := s.psql(ctx, `SELECT request_key,scope_key,content_digest FROM governance_caretaker_runtimes WHERE registration_id=`+q(successor.RegistrationID))
	if err != nil {
		return err
	}
	p := strings.Split(parts, "\t")
	if len(p) != 3 || p[0] != replacement.RequestKey || p[1] != caretakerScopeKey(replacement.Identity) {
		return ErrCaretakerFactConflict
	}
	permission, err := s.ReadCaretakerPermission(ctx, replacement.Identity.Namespace, replacement.PermissionID)
	if err != nil {
		return err
	}
	lease, err := s.ReadCaretakerLease(ctx, replacement.Identity)
	if err != nil {
		return err
	}
	service, err := s.ReadCaretakerService(ctx, replacement.Identity.Namespace, replacement.ServiceID)
	if err != nil {
		return err
	}
	event, err := s.ReadCaretakerReplacementEvent(ctx, replacement.Identity, predecessorRegistration)
	if err != nil {
		return err
	}
	revision, err := s.CaretakerRegistryRevisionForNamespace(ctx, replacement.Identity.Namespace)
	if err != nil {
		return err
	}
	return s.SaveCaretakerReplacementEffectExact(ctx, replacement, predecessorRegistration, p[2], replacement.RequestKey, revision, successor, permission, lease, service, event)
}
func (s *Store) CaretakerReplacedRegistrations(ctx context.Context) ([]string, error) {
	out, err := s.psql(ctx, `SELECT registration_id FROM governance_caretaker_retirements ORDER BY registration_id LIMIT 1025`)
	if err != nil {
		return nil, err
	}
	rows := splitPSQLRows(out)
	if len(rows) > 1024 {
		return nil, errors.New("caretaker retirement history exceeds production record limit")
	}
	if rows == nil {
		rows = []string{}
	}
	return rows, nil
}

// ApplyCaretakerLifecycle commits only an exact Lean decision for the saved
// registration. A string-only mutator cannot retire a stale or replaced row.
func (s *Store) ApplyCaretakerLifecycle(ctx context.Context, saved LiveCaretaker, decision string) error {
	if saved.RegistrationID == "" || saved.Generation < 1 {
		return errors.New("caretaker lifecycle identity is incomplete")
	}
	raw, err := exactCaretakerJSON(saved)
	if err != nil {
		return err
	}
	key := caretakerTenantRequestKey(saved.Identity, saved.RequestKey)
	scope := caretakerScopeKey(saved.Identity)
	switch decision {
	case "sleep", "running":
		out, err := s.psql(ctx, `SELECT EXISTS(SELECT 1 FROM governance_caretaker_registry WHERE registry_key=`+q(key)+` AND registration_id=`+q(saved.RegistrationID)+` AND record=`+q(raw)+`::jsonb)`)
		if err != nil {
			return err
		}
		if out != "t" {
			return ErrCaretakerFactConflict
		}
		return nil
	case "retire":
		retired := saved
		retired.Status = "retired"
		retiredRaw, err := exactCaretakerJSON(retired)
		if err != nil {
			return err
		}
		_, err = s.psql(ctx, `BEGIN; SELECT pg_advisory_xact_lock(hashtextextended(`+q(scope+saved.RegistrationID)+`,0)); DO $retire_pre$ BEGIN IF NOT EXISTS (SELECT 1 FROM governance_caretaker_registry WHERE registry_key=`+q(key)+` AND registration_id=`+q(saved.RegistrationID)+` AND record=`+q(raw)+`::jsonb) THEN RAISE EXCEPTION 'caretaker retirement not exact'; END IF; END $retire_pre$; UPDATE governance_caretaker_registry SET record=`+q(retiredRaw)+`::jsonb WHERE registry_key=`+q(key)+` AND registration_id=`+q(saved.RegistrationID)+` AND record=`+q(raw)+`::jsonb; INSERT INTO governance_caretaker_retirements(registration_id) SELECT registration_id FROM governance_caretaker_registry WHERE registry_key=`+q(key)+` AND record=`+q(retiredRaw)+`::jsonb ON CONFLICT DO NOTHING; DO $retire$ BEGIN IF NOT EXISTS (SELECT 1 FROM governance_caretaker_registry WHERE registry_key=`+q(key)+` AND registration_id=`+q(saved.RegistrationID)+` AND record=`+q(retiredRaw)+`::jsonb) OR NOT EXISTS (SELECT 1 FROM governance_caretaker_retirements WHERE registration_id=`+q(saved.RegistrationID)+`) THEN RAISE EXCEPTION 'caretaker retirement not exact'; END IF; END $retire$; COMMIT;`)
		if err != nil && strings.Contains(err.Error(), "caretaker retirement not exact") {
			return ErrCaretakerFactConflict
		}
		return err
	default:
		return errors.New("kernel lifecycle decision is unknown")
	}
}
func (s *Store) CaretakerRegistrationHistory(ctx context.Context) ([]string, error) {
	out, err := s.psql(ctx, `SELECT registration_id FROM governance_caretaker_runtimes ORDER BY registration_id LIMIT 1025`)
	if err != nil {
		return nil, err
	}
	rows := splitPSQLRows(out)
	if len(rows) > 1024 {
		return nil, errors.New("caretaker registration history exceeds production record limit")
	}
	if rows == nil {
		rows = []string{}
	}
	return rows, nil
}
func (s *Store) saveCaretakerProgress(ctx context.Context, p SavedCaretakerProgress) error {
	raw, err := exactCaretakerJSON(p)
	if err != nil {
		return err
	}
	key := caretakerTenantRequestKey(p.Identity, p.RequestKey)
	out, err := s.psql(ctx, fmt.Sprintf(`WITH ins AS (INSERT INTO governance_caretaker_progress(progress_key,request_key,record) VALUES (%s,%s,%s::jsonb) ON CONFLICT(progress_key) DO NOTHING RETURNING true) SELECT COALESCE((SELECT true FROM ins),(record=%s::jsonb)) FROM governance_caretaker_progress WHERE progress_key=%s`, q(key), q(p.RequestKey), q(raw), q(raw), q(key)))
	if err != nil {
		return err
	}
	if out != "t" {
		return ErrCaretakerFactConflict
	}
	return nil
}
func (s *Store) ReadCaretakerProgress(ctx context.Context, identity CaretakerIdentity, requestKey string) (*SavedCaretakerProgress, error) {
	out, err := s.psql(ctx, `SELECT record::text FROM governance_caretaker_progress WHERE progress_key=`+q(caretakerTenantRequestKey(identity, requestKey)))
	if err != nil {
		return nil, err
	}
	if out == "" {
		return nil, nil
	}
	v, err := decodeCaretaker[SavedCaretakerProgress](out)
	return &v, err
}

func splitPSQLRows(out string) []string {
	if out == "" {
		return nil
	}
	var rows []string
	for _, row := range textLines(out) {
		if row != "" {
			rows = append(rows, row)
		}
	}
	return rows
}
func textLines(s string) []string {
	var out []string
	start := 0
	for i, c := range s {
		if c == '\n' {
			out = append(out, s[start:i])
			start = i + 1
		}
	}
	out = append(out, s[start:])
	return out
}
