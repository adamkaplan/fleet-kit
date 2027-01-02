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

func splitCaretakerNamespaceKey(key string) (string, string, error) {
	read := func(s string) (string, string, error) {
		colon := strings.IndexByte(s, ':')
		if colon < 1 {
			return "", "", errors.New("caretaker namespaced key is malformed")
		}
		n, err := strconv.Atoi(s[:colon])
		if err != nil || n < 0 || colon+1+n > len(s) {
			return "", "", errors.New("caretaker namespaced key is malformed")
		}
		return s[colon+1 : colon+1+n], s[colon+1+n:], nil
	}
	namespace, rest, err := read(key)
	if err != nil {
		return "", "", err
	}
	value, trailing, err := read(rest)
	if err != nil || trailing != "" || namespace == "" || value == "" {
		return "", "", errors.New("caretaker namespaced key is malformed")
	}
	return namespace, value, nil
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
	lock := "caretaker-permission:" + key
	out, err := s.psql(ctx, fmt.Sprintf(`BEGIN; DO $lock$ BEGIN PERFORM pg_advisory_xact_lock(hashtextextended(%s,0)); END $lock$; WITH ins AS (INSERT INTO governance_caretaker_permissions(permission_id,record) VALUES (%s,%s::jsonb) ON CONFLICT(permission_id) DO NOTHING RETURNING true) SELECT true FROM ins UNION ALL SELECT record=%s::jsonb FROM governance_caretaker_permissions WHERE permission_id=%s AND NOT EXISTS (SELECT 1 FROM ins); COMMIT;`, q(lock), q(key), q(raw), q(raw), q(key)))
	if err != nil {
		return err
	}
	if out != "t" {
		return fmt.Errorf("%w: permission save result %q", ErrCaretakerFactConflict, out)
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
	v.Identity.Namespace = namespace
	if v.PermissionID != permissionID || v.Identity.Namespace != namespace {
		return SavedCaretakerPermission{}, ErrCaretakerFactConflict
	}
	return v, nil
}
func (s *Store) saveCaretakerLease(ctx context.Context, l SavedCaretakerLease) error {
	if l.Identity.Namespace == "" {
		return errors.New("caretaker lease namespace is required")
	}
	raw, err := exactCaretakerJSON(l)
	if err != nil {
		return err
	}
	key := caretakerScopeKey(l.Identity)
	lock := "caretaker-scope:" + key
	out, err := s.psql(ctx, fmt.Sprintf(`BEGIN; DO $lock$ BEGIN PERFORM pg_advisory_xact_lock(hashtextextended(%s,0)); END $lock$; WITH ins AS (INSERT INTO governance_caretaker_leases(scope_key,record) VALUES (%s,%s::jsonb) ON CONFLICT(scope_key) DO UPDATE SET record=EXCLUDED.record WHERE governance_caretaker_leases.record->'identity' = EXCLUDED.record->'identity' AND governance_caretaker_leases.record->>'service_registration_id'=EXCLUDED.record->>'service_registration_id' AND ((governance_caretaker_leases.record->>'holder_generation')::bigint < (EXCLUDED.record->>'holder_generation')::bigint OR governance_caretaker_leases.record=EXCLUDED.record) RETURNING true) SELECT true FROM ins UNION ALL SELECT true FROM governance_caretaker_leases WHERE scope_key=%s AND record=%s::jsonb AND NOT EXISTS (SELECT 1 FROM ins); COMMIT;`, q(lock), q(key), q(raw), q(key), q(raw)))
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
	lock := "caretaker-service:" + key
	out, err := s.psql(ctx, fmt.Sprintf(`BEGIN; DO $lock$ BEGIN PERFORM pg_advisory_xact_lock(hashtextextended(%s,0)); END $lock$; WITH ins AS (INSERT INTO governance_caretaker_services(service_id,record) VALUES (%s,%s::jsonb) ON CONFLICT(service_id) DO UPDATE SET record=EXCLUDED.record WHERE governance_caretaker_services.record->'identity'=EXCLUDED.record->'identity' AND governance_caretaker_services.record->>'registration_id'=EXCLUDED.record->>'registration_id' AND ((governance_caretaker_services.record->>'holder_generation')::bigint < (EXCLUDED.record->>'holder_generation')::bigint OR governance_caretaker_services.record=EXCLUDED.record) RETURNING true) SELECT true FROM ins UNION ALL SELECT true FROM governance_caretaker_services WHERE service_id=%s AND record=%s::jsonb AND NOT EXISTS (SELECT 1 FROM ins); COMMIT;`, q(lock), q(key), q(raw), q(key), q(raw)))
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
	v.Identity.Namespace = namespace
	if v.ServiceID != serviceID || v.Identity.Namespace != namespace || v.RegistrationID == "" {
		return CaretakerServiceIsolation{}, ErrCaretakerFactConflict
	}
	return v, nil
}

func (s *Store) saveCaretakerRuntime(ctx context.Context, registrationID, requestKey, contentDigest string, identity CaretakerIdentity) (string, error) {
	if registrationID == "" || requestKey == "" || contentDigest == "" || identity.Namespace == "" {
		return "", errors.New("caretaker runtime registration is incomplete")
	}
	databaseID, err := caretakerNamespaceKey(identity.Namespace, registrationID)
	if err != nil {
		return "", err
	}
	scope := caretakerScopeKey(identity)
	out, err := s.psql(ctx, fmt.Sprintf(`BEGIN; DO $lock$ BEGIN PERFORM pg_advisory_xact_lock(hashtextextended(%s,0)); END $lock$; WITH ins AS (INSERT INTO governance_caretaker_runtimes(registration_id,request_key,scope_key,content_digest) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING registration_id) SELECT registration_id FROM ins UNION ALL SELECT registration_id FROM governance_caretaker_runtimes WHERE request_key=%s AND scope_key=%s AND content_digest=%s AND NOT EXISTS (SELECT 1 FROM ins); COMMIT;`, q("caretaker-scope:"+scope), q(databaseID), q(requestKey), q(scope), q(contentDigest), q(requestKey), q(scope), q(contentDigest)))
	if err != nil {
		return "", err
	}
	if out != databaseID {
		return "", ErrCaretakerFactConflict
	}
	return registrationID, nil
}
func (s *Store) ReadCaretakerRuntime(ctx context.Context, requestKey, contentDigest string, identity CaretakerIdentity) (string, error) {
	if identity.Namespace == "" {
		return "", errors.New("caretaker runtime namespace is required")
	}
	out, err := s.psql(ctx, `SELECT registration_id FROM governance_caretaker_runtimes WHERE request_key=`+q(requestKey)+` AND scope_key=`+q(caretakerScopeKey(identity))+` AND content_digest=`+q(contentDigest))
	if err != nil {
		return "", err
	}
	if out == "" {
		return "", ErrCaretakerFactMissing
	}
	decodedNamespace, registrationID, err := splitCaretakerNamespaceKey(out)
	if err != nil || decodedNamespace != identity.Namespace {
		return "", ErrCaretakerFactConflict
	}
	return registrationID, nil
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
	rows, _, err := s.caretakerRegistrySnapshot(ctx, namespace)
	return rows, err
}

// CaretakerRegistrySnapshotForNamespace reads the registry and its exact
// revision from one PostgreSQL statement snapshot. The pair must be carried to
// the kernel and the CAS save together.
func (s *Store) CaretakerRegistrySnapshotForNamespace(ctx context.Context, namespace string) ([]LiveCaretaker, string, error) {
	if namespace == "" {
		return nil, "", errors.New("caretaker namespace is required")
	}
	return s.caretakerRegistrySnapshot(ctx, namespace)
}

func (s *Store) caretakerRegistrySnapshot(ctx context.Context, namespace string) ([]LiveCaretaker, string, error) {
	where := ""
	prefix := fmt.Sprintf("%d:%s", len(namespace), namespace)
	if namespace != "" {
		where = ` WHERE left(registry_key,length(` + q(prefix) + `))=` + q(prefix)
	}
	out, err := s.psql(ctx, `WITH ordered AS (SELECT registry_key,record::text AS record_text FROM governance_caretaker_registry`+where+` ORDER BY saved_at,registry_key LIMIT 1025) SELECT COALESCE(jsonb_agg(jsonb_build_array(registry_key,record_text)),'[]'::jsonb)::text,md5(COALESCE(string_agg(record_text,E'\n' ORDER BY registry_key),'')) FROM ordered`)
	if err != nil {
		return nil, "", err
	}
	parts := strings.SplitN(out, "\t", 2)
	if len(parts) != 2 || parts[1] == "" {
		return nil, "", ErrCaretakerFactConflict
	}
	var encodedRows [][]string
	if err := json.Unmarshal([]byte(parts[0]), &encodedRows); err != nil {
		return nil, "", ErrCaretakerFactConflict
	}
	if len(encodedRows) > 1024 {
		return nil, "", errors.New("caretaker registry exceeds production record limit")
	}
	rows := make([]LiveCaretaker, 0, len(encodedRows))
	for _, encoded := range encodedRows {
		if len(encoded) != 2 {
			return nil, "", ErrCaretakerFactConflict
		}
		v, err := decodeCaretaker[LiveCaretaker](encoded[1])
		if err != nil {
			return nil, "", err
		}
		rowNamespace := namespace
		if rowNamespace == "" {
			// Registry keys begin with the length-prefixed namespace. Decode it
			// by removing the exact identity/request suffix from the key.
			colon := strings.IndexByte(encoded[0], ':')
			if colon < 1 {
				return nil, "", ErrCaretakerFactConflict
			}
			n, err := strconv.Atoi(encoded[0][:colon])
			if err != nil || n < 1 || colon+1+n > len(encoded[0]) {
				return nil, "", ErrCaretakerFactConflict
			}
			rowNamespace = encoded[0][colon+1 : colon+1+n]
		}
		v.Identity.Namespace = rowNamespace
		if encoded[0] != caretakerTenantRequestKey(v.Identity, v.RequestKey) || v.RegistrationID == "" {
			return nil, "", ErrCaretakerFactConflict
		}
		rows = append(rows, v)
	}
	return rows, parts[1], nil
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
func (s *Store) SaveCaretakerLaunchEffect(ctx context.Context, v LiveCaretaker, contentDigest, scopeLock, registryRevision string, permission SavedCaretakerPermission, lease SavedCaretakerLease, service CaretakerServiceIsolation, claim Claim) error {
	if v.RegistrationID == "" || v.RequestKey == "" || contentDigest == "" || scopeLock == "" || registryRevision == "" || v.Identity.Namespace == "" {
		return errors.New("caretaker launch effect is incomplete")
	}
	if claim.ItemKey != v.ItemKey || claim.PlanDigest != v.PlanDigest || claim.GraphRevision != v.GraphRevision || claim.OperationID != v.OperationID || claim.HolderID != service.HolderID || claim.HolderGen != service.HolderGeneration || permission.Identity != v.Identity || lease.Identity != v.Identity || service.Identity != v.Identity || v.PermissionID != permission.PermissionID || v.GrantVersion != permission.GrantVersion || v.ServiceID != service.ServiceID || v.ServiceRegistrationID != service.RegistrationID || v.HolderID != service.HolderID || v.Endpoint != service.Endpoint || v.Repository != service.Repository || v.LandingDestination != service.LandingDestination || v.QueueName != service.QueueName || v.BlobNamespace != service.BlobNamespace || v.SupervisorID != service.SupervisorID || v.CharterID != service.CharterID || v.EpicID != service.EpicID || v.ChildLanding != service.ChildLanding || lease.Present && (lease.HolderID != service.HolderID || lease.HolderGeneration != service.HolderGeneration || lease.ServiceRegistrationID != service.RegistrationID) {
		return ErrCaretakerFactConflict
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
	permissionExpiry := `true`
	if permission.Present {
		permissionSnapshot = `EXISTS (SELECT 1 FROM governance_caretaker_permissions WHERE permission_id=` + q(permissionKey) + ` AND record=` + q(permissionRaw) + `::jsonb)`
		permissionExpiry = q(strconv.FormatInt(permission.ExpiresEpochS, 10)) + `::bigint > extract(epoch from clock_timestamp())::bigint`
	}
	scope := caretakerScopeKey(v.Identity)
	leaseSnapshot := `NOT EXISTS (SELECT 1 FROM governance_caretaker_leases WHERE scope_key=` + q(scope) + `)`
	leaseExpiry := `true`
	if lease.Present {
		leaseSnapshot = `EXISTS (SELECT 1 FROM governance_caretaker_leases WHERE scope_key=` + q(scope) + ` AND record=` + q(leaseRaw) + `::jsonb)`
		leaseExpiry = q(strconv.FormatInt(lease.ExpiresEpochS, 10)) + `::bigint > extract(epoch from clock_timestamp())::bigint`
	}
	serviceSnapshot := `EXISTS (SELECT 1 FROM governance_caretaker_services WHERE service_id=` + q(serviceKey) + ` AND record=` + q(serviceRaw) + `::jsonb)`
	claimSnapshot := `EXISTS (SELECT 1 FROM governance_claims WHERE item_key=` + q(claim.ItemKey) + ` AND item_id=` + q(claim.ItemID) + ` AND plan_digest=` + q(claim.PlanDigest) + ` AND graph_revision=` + strconv.FormatInt(claim.GraphRevision, 10) + ` AND holder_id=` + q(claim.HolderID) + ` AND holder_gen=` + strconv.FormatInt(claim.HolderGen, 10) + ` AND operation_id=` + q(claim.OperationID) + ` AND resolved_base=` + q(claim.ResolvedBase) + `)`
	key := caretakerTenantRequestKey(v.Identity, v.RequestKey)
	prefix := fmt.Sprintf("%d:%s", len(v.Identity.Namespace), v.Identity.Namespace)
	databaseID, err := caretakerNamespaceKey(v.Identity.Namespace, v.RegistrationID)
	if err != nil {
		return err
	}
	statements := fmt.Sprintf(`BEGIN ISOLATION LEVEL SERIALIZABLE;
SELECT pg_advisory_xact_lock(hashtextextended(%s,0));
SELECT pg_advisory_xact_lock(hashtextextended(%s,0));
SELECT pg_advisory_xact_lock(hashtextextended(%s,0));
SELECT pg_advisory_xact_lock(hashtextextended(%s,0));
SELECT pg_advisory_xact_lock(hashtextextended(%s,0));
DO $snapshot$ BEGIN
 PERFORM 1 FROM governance_caretaker_registry WHERE left(registry_key,length(%s))=%s FOR UPDATE;
 PERFORM 1 FROM governance_caretaker_permissions WHERE permission_id=%s FOR UPDATE;
 PERFORM 1 FROM governance_caretaker_leases WHERE scope_key=%s FOR UPDATE;
 PERFORM 1 FROM governance_caretaker_services WHERE service_id=%s FOR UPDATE;
 PERFORM 1 FROM governance_claims WHERE item_key=%s FOR UPDATE;
 IF (SELECT md5(COALESCE(string_agg(record::text,E'\n' ORDER BY registry_key),'')) FROM governance_caretaker_registry WHERE left(registry_key,length(%s))=%s) <> %s OR NOT (%s) OR NOT (%s) OR NOT (%s) OR NOT (%s) OR NOT (%s) OR NOT (%s) THEN RAISE EXCEPTION 'saved caretaker registry conflict'; END IF;
END $snapshot$;
INSERT INTO governance_caretaker_runtimes(registration_id,request_key,scope_key,content_digest) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING;
INSERT INTO governance_caretaker_registry(registry_key,request_key,registration_id,record) VALUES (%s,%s,%s,%s::jsonb) ON CONFLICT DO NOTHING;
DO $check$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM governance_caretaker_runtimes WHERE registration_id=%s AND request_key=%s AND scope_key=%s AND content_digest=%s)
    OR NOT EXISTS (SELECT 1 FROM governance_caretaker_registry WHERE registry_key=%s AND registration_id=%s AND record=%s::jsonb) THEN RAISE EXCEPTION 'saved caretaker launch conflict'; END IF;
END $check$;
COMMIT;`, q("caretaker-scope:"+scope), q("caretaker-permission:"+permissionKey), q("caretaker-service:"+serviceKey), q(scopeLock), q("caretaker-claim:"+claim.ItemKey), q(prefix), q(prefix), q(permissionKey), q(scope), q(serviceKey), q(claim.ItemKey), q(prefix), q(prefix), q(registryRevision), permissionSnapshot, leaseSnapshot, serviceSnapshot, permissionExpiry, leaseExpiry, claimSnapshot, q(databaseID), q(v.RequestKey), q(scope), q(contentDigest), q(key), q(v.RequestKey), q(databaseID), q(raw), q(databaseID), q(v.RequestKey), q(scope), q(contentDigest), q(key), q(databaseID), q(raw))
	_, err = s.psql(ctx, statements)
	if err != nil {
		if strings.Contains(err.Error(), "saved caretaker launch conflict") || strings.Contains(err.Error(), "saved caretaker registry conflict") || strings.Contains(err.Error(), "could not serialize") {
			return fmt.Errorf("%w: %s", ErrCaretakerFactConflict, err)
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
	databaseID, err := caretakerNamespaceKey(v.Identity.Namespace, v.RegistrationID)
	if err != nil {
		return err
	}
	out, err := s.psql(ctx, fmt.Sprintf(`WITH ins AS (INSERT INTO governance_caretaker_registry(registry_key,request_key,registration_id,record) VALUES (%s,%s,%s,%s::jsonb) ON CONFLICT(registry_key) DO NOTHING RETURNING true) SELECT true FROM ins UNION ALL SELECT registration_id=%s AND record=%s::jsonb FROM governance_caretaker_registry WHERE registry_key=%s AND NOT EXISTS (SELECT 1 FROM ins)`, q(key), q(v.RequestKey), q(databaseID), q(raw), q(databaseID), q(raw), q(key)))
	if err != nil {
		return err
	}
	if out != "t" {
		return ErrCaretakerFactConflict
	}
	return nil
}

func (s *Store) CaretakerReplacement(ctx context.Context, requestKey string, identity CaretakerIdentity, initiativeID, itemKey string, graphRevision, currentGeneration int64) (*CaretakerReplacementRecord, error) {
	if identity.Namespace == "" {
		return nil, errors.New("caretaker replacement namespace is required")
	}
	prefix := fmt.Sprintf("%d:%s", len(identity.Namespace), identity.Namespace)
	out, err := s.psql(ctx, `SELECT registry_key,record::text FROM governance_caretaker_replacements WHERE left(registry_key,length(`+q(prefix)+`))=`+q(prefix)+` AND (registry_key=`+q(caretakerTenantRequestKey(identity, requestKey))+` OR (record->'identity'->>'tenant'=`+q(identity.Tenant)+` AND record->'identity'->>'environment'=`+q(identity.Environment)+` AND record->'identity'->>'repo'=`+q(identity.Repo)+` AND record->>'initiative_id'=`+q(initiativeID)+` AND record->>'item_key'=`+q(itemKey)+` AND (record->>'graph_revision')::bigint=`+strconv.FormatInt(graphRevision, 10)+` AND (record->>'current_generation')::bigint=`+strconv.FormatInt(currentGeneration, 10)+`)) ORDER BY registry_key LIMIT 2`)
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
	parts := strings.SplitN(raws[0], "\t", 2)
	if len(parts) != 2 {
		return nil, ErrCaretakerFactConflict
	}
	v, err := decodeCaretaker[CaretakerReplacementRecord](parts[1])
	if err != nil {
		return nil, err
	}
	v.Identity.Namespace = identity.Namespace
	if parts[0] != caretakerTenantRequestKey(v.Identity, v.RequestKey) || v.Identity != identity || v.InitiativeID != initiativeID || v.ItemKey != itemKey || v.GraphRevision != graphRevision || v.CurrentGeneration != currentGeneration || v.RequestKey == "" {
		return nil, ErrCaretakerFactConflict
	}
	return &v, nil
}
func (s *Store) saveCaretakerReplacement(ctx context.Context, v CaretakerReplacementRecord) error {
	raw, err := exactCaretakerJSON(v)
	if err != nil {
		return err
	}
	key := caretakerTenantRequestKey(v.Identity, v.RequestKey)
	databaseID, err := caretakerNamespaceKey(v.Identity.Namespace, v.RegistrationID)
	if err != nil {
		return err
	}
	out, err := s.psql(ctx, fmt.Sprintf(`WITH ins AS (INSERT INTO governance_caretaker_replacements(registry_key,request_key,registration_id,record) VALUES (%s,%s,%s,%s::jsonb) ON CONFLICT(registry_key) DO NOTHING RETURNING true) SELECT true FROM ins UNION ALL SELECT registration_id=%s AND record=%s::jsonb FROM governance_caretaker_replacements WHERE registry_key=%s AND NOT EXISTS (SELECT 1 FROM ins)`, q(key), q(v.RequestKey), q(databaseID), q(raw), q(databaseID), q(raw), q(key)))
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
	lock := "caretaker-replacement-event:" + key
	out, err := s.psql(ctx, fmt.Sprintf(`BEGIN; DO $lock$ BEGIN PERFORM pg_advisory_xact_lock(hashtextextended(%s,0)); END $lock$; WITH ins AS (INSERT INTO governance_caretaker_replacement_events(registration_id,record) VALUES (%s,%s::jsonb) ON CONFLICT(registration_id) DO UPDATE SET record=EXCLUDED.record WHERE governance_caretaker_replacement_events.record->'identity'=EXCLUDED.record->'identity' AND governance_caretaker_replacement_events.record->>'registration_id'=EXCLUDED.record->>'registration_id' AND governance_caretaker_replacement_events.record->>'request_key'=EXCLUDED.record->>'request_key' AND governance_caretaker_replacement_events.record->>'source_event'=EXCLUDED.record->>'source_event' AND (governance_caretaker_replacement_events.record->>'generation')::bigint < (EXCLUDED.record->>'generation')::bigint RETURNING true) SELECT true FROM ins UNION ALL SELECT true FROM governance_caretaker_replacement_events WHERE registration_id=%s AND record=%s::jsonb AND NOT EXISTS (SELECT 1 FROM ins); COMMIT;`, q(lock), q(key), q(raw), q(key), q(raw)))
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
	if identity.Namespace == "" {
		return 0, errors.New("caretaker replacement namespace is required")
	}
	prefix := fmt.Sprintf("%d:%s", len(identity.Namespace), identity.Namespace)
	out, err := s.psql(ctx, `SELECT count(*) FROM governance_caretaker_replacements WHERE left(registry_key,length(`+q(prefix)+`))=`+q(prefix)+` AND record->'identity'->>'tenant'=`+q(identity.Tenant)+` AND record->'identity'->>'environment'=`+q(identity.Environment)+` AND record->'identity'->>'repo'=`+q(identity.Repo)+` AND record->>'initiative_id'=`+q(initiativeID)+` AND record->>'item_key'=`+q(itemKey)+` AND (record->>'graph_revision')::bigint=`+strconv.FormatInt(graphRevision, 10))
	if err != nil {
		return 0, err
	}
	return strconv.ParseInt(out, 10, 64)
}

func (s *Store) SaveCaretakerReplacementEffectExact(ctx context.Context, replacement CaretakerReplacementRecord, predecessor LiveCaretaker, runtimeDigest, scopeLock, registryRevision string, successor LiveCaretaker, permission SavedCaretakerPermission, lease SavedCaretakerLease, service CaretakerServiceIsolation, event SavedCaretakerReplacementEvent, claim Claim) error {
	predecessorRegistration := predecessor.RegistrationID
	if predecessorRegistration == "" || scopeLock == "" || runtimeDigest == "" || registryRevision == "" || replacement.Identity.Namespace == "" {
		return errors.New("caretaker replacement effect is incomplete")
	}
	if predecessor.Identity != replacement.Identity || predecessor.Generation != replacement.CurrentGeneration || predecessor.Status != "live" || predecessor.InitiativeID != replacement.InitiativeID || predecessor.ItemKey != replacement.ItemKey || predecessor.PlanDigest != replacement.PlanDigest || predecessor.OperationID != replacement.OperationID || predecessor.GraphRevision != replacement.GraphRevision || !reflect.DeepEqual(predecessor.ApprovedAreas, replacement.ApprovedAreas) || predecessor.PermissionID != replacement.PermissionID || predecessor.GrantVersion != replacement.GrantVersion || replacement.CurrentGeneration < 1 || replacement.SuccessorGeneration != replacement.CurrentGeneration+1 || predecessorRegistration == replacement.RegistrationID {
		return fmt.Errorf("%w: exact predecessor generation", ErrCaretakerFactConflict)
	}
	if claim.ItemKey != replacement.ItemKey || claim.PlanDigest != replacement.PlanDigest || claim.GraphRevision != replacement.GraphRevision || claim.OperationID != replacement.OperationID || claim.HolderID != service.HolderID || claim.HolderGen != service.HolderGeneration {
		return fmt.Errorf("%w: exact replacement claim", ErrCaretakerFactConflict)
	}
	if successor.Generation != replacement.SuccessorGeneration || successor.RegistrationID != replacement.RegistrationID || successor.Identity != replacement.Identity || successor.RequestKey != replacement.RequestKey || successor.Status != "live" || successor.InitiativeID != replacement.InitiativeID || successor.ItemKey != replacement.ItemKey || successor.PlanDigest != replacement.PlanDigest || successor.OperationID != replacement.OperationID || successor.GraphRevision != replacement.GraphRevision || !reflect.DeepEqual(successor.ApprovedAreas, replacement.ApprovedAreas) || successor.PermissionID != replacement.PermissionID || successor.GrantVersion != replacement.GrantVersion || replacement.CharterKey != replacement.CharterID || successor.CharterID != replacement.CharterID || successor.ServiceID != replacement.ServiceID || successor.ServiceRegistrationID != replacement.ServiceRegistrationID || successor.HolderID != replacement.HolderID || successor.Endpoint != replacement.Endpoint || successor.Repository != replacement.Repository || successor.LandingDestination != replacement.LandingDestination || successor.QueueName != replacement.QueueName || successor.BlobNamespace != replacement.BlobNamespace || successor.SupervisorID != replacement.SupervisorID || successor.EpicID != replacement.EpicID || successor.ChildLanding != replacement.ChildLanding {
		return fmt.Errorf("%w: exact successor", ErrCaretakerFactConflict)
	}
	if permission.Identity != replacement.Identity || permission.PermissionID != replacement.PermissionID || permission.GrantVersion != replacement.GrantVersion || lease.Identity != replacement.Identity || service.Identity != replacement.Identity || event.Identity != replacement.Identity || event.RegistrationID != predecessorRegistration || event.Generation != replacement.CurrentGeneration || event.RequestKey != replacement.RequestKey || event.SourceEvent != replacement.SourceEvent || service.ServiceID != replacement.ServiceID || service.RegistrationID != replacement.ServiceRegistrationID || service.HolderID != replacement.HolderID || service.Endpoint != replacement.Endpoint || service.Repository != replacement.Repository || service.LandingDestination != replacement.LandingDestination || service.QueueName != replacement.QueueName || service.BlobNamespace != replacement.BlobNamespace || service.SupervisorID != replacement.SupervisorID || service.CharterID != replacement.CharterID || service.EpicID != replacement.EpicID || service.ChildLanding != replacement.ChildLanding || lease.Present && (lease.HolderID != service.HolderID || lease.HolderGeneration != service.HolderGeneration || lease.ServiceRegistrationID != service.RegistrationID) {
		return fmt.Errorf("%w: exact successor authority", ErrCaretakerFactConflict)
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
	scope := caretakerScopeKey(replacement.Identity)
	leaseSnapshot := `NOT EXISTS (SELECT 1 FROM governance_caretaker_leases WHERE scope_key=` + q(scope) + `)`
	leaseExpiry := `true`
	if lease.Present {
		leaseSnapshot = `EXISTS (SELECT 1 FROM governance_caretaker_leases WHERE scope_key=` + q(scope) + ` AND record=` + q(leaseRaw) + `::jsonb)`
		leaseExpiry = q(strconv.FormatInt(lease.ExpiresEpochS, 10)) + `::bigint > extract(epoch from clock_timestamp())::bigint`
	}
	permissionExpiry := q(strconv.FormatInt(permission.ExpiresEpochS, 10)) + `::bigint > extract(epoch from clock_timestamp())::bigint`
	claimSnapshot := `EXISTS (SELECT 1 FROM governance_claims WHERE item_key=` + q(claim.ItemKey) + ` AND item_id=` + q(claim.ItemID) + ` AND plan_digest=` + q(claim.PlanDigest) + ` AND graph_revision=` + strconv.FormatInt(claim.GraphRevision, 10) + ` AND holder_id=` + q(claim.HolderID) + ` AND holder_gen=` + strconv.FormatInt(claim.HolderGen, 10) + ` AND operation_id=` + q(claim.OperationID) + ` AND resolved_base=` + q(claim.ResolvedBase) + `)`
	prefix := fmt.Sprintf("%d:%s", len(replacement.Identity.Namespace), replacement.Identity.Namespace)
	successorDatabaseID, err := caretakerNamespaceKey(replacement.Identity.Namespace, successor.RegistrationID)
	if err != nil {
		return err
	}
	predecessorDatabaseID, err := caretakerNamespaceKey(replacement.Identity.Namespace, predecessorRegistration)
	if err != nil {
		return err
	}
	predecessorRaw, err := exactCaretakerJSON(predecessor)
	if err != nil {
		return err
	}
	retiredPredecessor := predecessor
	retiredPredecessor.Status = "retired"
	retiredPredecessorRaw, err := exactCaretakerJSON(retiredPredecessor)
	if err != nil {
		return err
	}
	committedExact := `EXISTS (SELECT 1 FROM governance_caretaker_replacements WHERE registry_key=` + q(replacementKey) + ` AND registration_id=` + q(successorDatabaseID) + ` AND record=` + q(rawReplacement) + `::jsonb)`
	predecessorExact := `registration_id=` + q(predecessorDatabaseID) + ` AND record=` + q(predecessorRaw) + `::jsonb`
	predecessorRetiredExact := `registration_id=` + q(predecessorDatabaseID) + ` AND record=` + q(retiredPredecessorRaw) + `::jsonb`
	// Record whether this call observed an exact replay before entering the
	// serialized commit. A caller that observed no replacement must insert it;
	// seeing an exact row only after waiting for the winner is a CAS conflict.
	preexisting, err := s.psql(ctx, `SELECT `+committedExact)
	if err != nil {
		return err
	}
	if preexisting != "t" && preexisting != "f" {
		return fmt.Errorf("%w: replacement pre-read result %q", ErrCaretakerFactConflict, preexisting)
	}
	wasCommitted := preexisting == "t"
	statements := fmt.Sprintf(`BEGIN ISOLATION LEVEL SERIALIZABLE;
SELECT pg_advisory_xact_lock(hashtextextended(%s,0));
SELECT pg_advisory_xact_lock(hashtextextended(%s,0));
SELECT pg_advisory_xact_lock(hashtextextended(%s,0));
SELECT pg_advisory_xact_lock(hashtextextended(%s,0));
SELECT pg_advisory_xact_lock(hashtextextended(%s,0));
SELECT pg_advisory_xact_lock(hashtextextended(%s,0));
DO $authority$ BEGIN
 PERFORM 1 FROM governance_caretaker_registry WHERE left(registry_key,length(%s))=%s FOR UPDATE;
 PERFORM 1 FROM governance_caretaker_permissions WHERE permission_id=%s FOR UPDATE;
 PERFORM 1 FROM governance_caretaker_leases WHERE scope_key=%s FOR UPDATE;
 PERFORM 1 FROM governance_caretaker_services WHERE service_id=%s FOR UPDATE;
 PERFORM 1 FROM governance_caretaker_replacement_events WHERE registration_id=%s FOR UPDATE;
 PERFORM 1 FROM governance_claims WHERE item_key=%s FOR UPDATE;
 IF ((SELECT md5(COALESCE(string_agg(record::text,E'\n' ORDER BY registry_key),'')) FROM governance_caretaker_registry WHERE left(registry_key,length(%s))=%s) <> %s AND NOT (%s))
    OR NOT EXISTS (SELECT 1 FROM governance_caretaker_permissions WHERE permission_id=%s AND record=%s::jsonb)
    OR NOT (%s) OR NOT (%s) OR NOT (%s) OR NOT (%s)
    OR NOT EXISTS (SELECT 1 FROM governance_caretaker_services WHERE service_id=%s AND record=%s::jsonb)
    OR NOT EXISTS (SELECT 1 FROM governance_caretaker_replacement_events WHERE registration_id=%s AND record=%s::jsonb) THEN RAISE EXCEPTION 'saved caretaker authority conflict'; END IF;
END $authority$;
DO $predecessor$ BEGIN
 IF NOT ((SELECT EXISTS (SELECT 1 FROM governance_caretaker_registry WHERE %s)) OR (SELECT EXISTS (SELECT 1 FROM governance_caretaker_replacements WHERE registry_key=%s AND registration_id=%s AND record=%s::jsonb)) AND (SELECT EXISTS (SELECT 1 FROM governance_caretaker_registry WHERE %s))) THEN RAISE EXCEPTION 'saved caretaker predecessor conflict'; END IF;
END $predecessor$;
INSERT INTO governance_caretaker_runtimes(registration_id,request_key,scope_key,content_digest) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING;
WITH ins AS (INSERT INTO governance_caretaker_replacements(registry_key,request_key,registration_id,record) VALUES (%s,%s,%s,%s::jsonb) ON CONFLICT DO NOTHING RETURNING true) SELECT CASE WHEN EXISTS (SELECT 1 FROM ins) THEN 'inserted' ELSE 'replayed' END;
UPDATE governance_caretaker_registry SET record=jsonb_set(record,'{status}',%s::jsonb) WHERE %s;
INSERT INTO governance_caretaker_registry(registry_key,request_key,registration_id,record) VALUES (%s,%s,%s,%s::jsonb) ON CONFLICT DO NOTHING;
INSERT INTO governance_caretaker_retirements(registration_id) VALUES (%s) ON CONFLICT DO NOTHING;
DO $check$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM governance_caretaker_runtimes WHERE registration_id=%s AND request_key=%s AND scope_key=%s AND content_digest=%s)
    OR NOT EXISTS (SELECT 1 FROM governance_caretaker_replacements WHERE registry_key=%s AND registration_id=%s AND record=%s::jsonb)
    OR NOT EXISTS (SELECT 1 FROM governance_caretaker_registry WHERE %s)
    OR NOT EXISTS (SELECT 1 FROM governance_caretaker_registry WHERE registry_key=%s AND registration_id=%s AND record=%s::jsonb)
    OR NOT EXISTS (SELECT 1 FROM governance_caretaker_retirements WHERE registration_id=%s)
    OR (SELECT count(*) FROM governance_caretaker_replacements WHERE left(registry_key,length(%s))=%s AND record->'identity'->>'tenant'=%s AND record->'identity'->>'environment'=%s AND record->'identity'->>'repo'=%s AND record->>'initiative_id'=%s AND record->>'item_key'=%s AND (record->>'graph_revision')::bigint=%d) <> %d THEN RAISE EXCEPTION 'saved caretaker replacement conflict'; END IF;
END $check$;
COMMIT;`, q("caretaker-scope:"+scope), q("caretaker-permission:"+permissionKey), q("caretaker-service:"+serviceKey), q("caretaker-replacement-event:"+eventKey), q(scopeLock), q("caretaker-claim:"+claim.ItemKey), q(prefix), q(prefix), q(permissionKey), q(scope), q(serviceKey), q(eventKey), q(claim.ItemKey), q(prefix), q(prefix), q(registryRevision), committedExact, q(permissionKey), q(permissionRaw), leaseSnapshot, permissionExpiry, leaseExpiry, claimSnapshot, q(serviceKey), q(serviceRaw), q(eventKey), q(eventRaw), predecessorExact, q(replacementKey), q(successorDatabaseID), q(rawReplacement), predecessorRetiredExact, q(successorDatabaseID), q(replacement.RequestKey), q(scope), q(runtimeDigest), q(replacementKey), q(replacement.RequestKey), q(successorDatabaseID), q(rawReplacement), q(`"retired"`), predecessorExact, q(successorKey), q(successor.RequestKey), q(successorDatabaseID), q(rawSuccessor), q(predecessorDatabaseID), q(successorDatabaseID), q(replacement.RequestKey), q(scope), q(runtimeDigest), q(replacementKey), q(successorDatabaseID), q(rawReplacement), predecessorRetiredExact, q(successorKey), q(successorDatabaseID), q(rawSuccessor), q(predecessorDatabaseID), q(prefix), q(prefix), q(replacement.Identity.Tenant), q(replacement.Identity.Environment), q(replacement.Identity.Repo), q(replacement.InitiativeID), q(replacement.ItemKey), replacement.GraphRevision, replacement.ReplacementCount)
	out, err := s.psql(ctx, statements)
	if err != nil && (strings.Contains(err.Error(), "saved caretaker") || strings.Contains(err.Error(), "could not serialize")) {
		return fmt.Errorf("%w: %s", ErrCaretakerFactConflict, err)
	}
	if err != nil {
		return err
	}
	markers := strings.Fields(out)
	if len(markers) != 1 || (!wasCommitted && markers[0] != "inserted") || (wasCommitted && markers[0] != "replayed") {
		return fmt.Errorf("%w: replacement transaction marker %q", ErrCaretakerFactConflict, out)
	}
	return nil
}

// SaveCaretakerReplacementEffect is retained as an adapter for journal
// migration fixtures. Production uses the exact method so a new runtime cannot
// be claimed before the replacement transaction commits.
func (s *Store) saveCaretakerReplacementEffect(ctx context.Context, replacement CaretakerReplacementRecord, predecessorRegistration string, successor LiveCaretaker) error {
	databaseID, err := caretakerNamespaceKey(replacement.Identity.Namespace, successor.RegistrationID)
	if err != nil {
		return err
	}
	parts, err := s.psql(ctx, `SELECT request_key,scope_key,content_digest FROM governance_caretaker_runtimes WHERE registration_id=`+q(databaseID))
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
	registry, err := s.CaretakerRegistryForNamespace(ctx, replacement.Identity.Namespace)
	if err != nil {
		return err
	}
	predecessor := LiveCaretaker{}
	for _, row := range registry {
		if row.RegistrationID == predecessorRegistration {
			predecessor = row
			break
		}
	}
	if predecessor.RegistrationID == "" {
		return ErrCaretakerFactConflict
	}
	claim, err := s.ActiveClaim(ctx, replacement.ItemKey)
	if err != nil {
		return err
	}
	revision, err := s.CaretakerRegistryRevisionForNamespace(ctx, replacement.Identity.Namespace)
	if err != nil {
		return err
	}
	return s.SaveCaretakerReplacementEffectExact(ctx, replacement, predecessor, p[2], replacement.RequestKey, revision, successor, permission, lease, service, event, claim)
}
func (s *Store) CaretakerReplacedRegistrations(ctx context.Context, namespace string) ([]string, error) {
	if namespace == "" {
		return nil, errors.New("caretaker retirement namespace is required")
	}
	wanted := namespace
	prefix := fmt.Sprintf("%d:%s", len(wanted), wanted)
	where := ` WHERE left(registration_id,length(` + q(prefix) + `))=` + q(prefix)
	out, err := s.psql(ctx, `SELECT registration_id FROM governance_caretaker_retirements`+where+` ORDER BY registration_id LIMIT 1025`)
	if err != nil {
		return nil, err
	}
	encoded := splitPSQLRows(out)
	if len(encoded) > 1024 {
		return nil, errors.New("caretaker retirement history exceeds production record limit")
	}
	rows := make([]string, 0, len(encoded))
	for _, key := range encoded {
		namespace, registration, err := splitCaretakerNamespaceKey(key)
		if err != nil || wanted != "" && namespace != wanted {
			return nil, ErrCaretakerFactConflict
		}
		rows = append(rows, registration)
	}
	return rows, nil
}

// ApplyCaretakerLifecycle commits only an exact Lean decision for the saved
// registration. A string-only mutator cannot retire a stale or replaced row.
func (s *Store) ApplyCaretakerLifecycle(ctx context.Context, saved LiveCaretaker, decision string) error {
	if saved.RegistrationID == "" || saved.Generation < 1 || saved.Identity.Namespace == "" {
		return errors.New("caretaker lifecycle identity is incomplete")
	}
	raw, err := exactCaretakerJSON(saved)
	if err != nil {
		return err
	}
	key := caretakerTenantRequestKey(saved.Identity, saved.RequestKey)
	scope := caretakerScopeKey(saved.Identity)
	databaseID, err := caretakerNamespaceKey(saved.Identity.Namespace, saved.RegistrationID)
	if err != nil {
		return err
	}
	switch decision {
	case "sleep", "running":
		out, err := s.psql(ctx, `SELECT EXISTS(SELECT 1 FROM governance_caretaker_registry WHERE registry_key=`+q(key)+` AND registration_id=`+q(databaseID)+` AND record=`+q(raw)+`::jsonb AND record->>'status'='live')`)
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
		_, err = s.psql(ctx, `BEGIN ISOLATION LEVEL SERIALIZABLE; SELECT pg_advisory_xact_lock(hashtextextended(`+q("caretaker-scope:"+scope)+`,0)); DO $retire_pre$ BEGIN PERFORM 1 FROM governance_caretaker_registry WHERE registry_key=`+q(key)+` FOR UPDATE; IF NOT EXISTS (SELECT 1 FROM governance_caretaker_registry WHERE registry_key=`+q(key)+` AND registration_id=`+q(databaseID)+` AND record=`+q(raw)+`::jsonb AND record->>'status'='live') THEN RAISE EXCEPTION 'caretaker retirement not exact'; END IF; END $retire_pre$; UPDATE governance_caretaker_registry SET record=`+q(retiredRaw)+`::jsonb WHERE registry_key=`+q(key)+` AND registration_id=`+q(databaseID)+` AND record=`+q(raw)+`::jsonb AND record->>'status'='live'; INSERT INTO governance_caretaker_retirements(registration_id) VALUES (`+q(databaseID)+`) ON CONFLICT DO NOTHING; DO $retire$ BEGIN IF NOT EXISTS (SELECT 1 FROM governance_caretaker_registry WHERE registry_key=`+q(key)+` AND registration_id=`+q(databaseID)+` AND record=`+q(retiredRaw)+`::jsonb) OR NOT EXISTS (SELECT 1 FROM governance_caretaker_retirements WHERE registration_id=`+q(databaseID)+`) THEN RAISE EXCEPTION 'caretaker retirement not exact'; END IF; END $retire$; COMMIT;`)
		if err != nil && strings.Contains(err.Error(), "caretaker retirement not exact") {
			return ErrCaretakerFactConflict
		}
		return err
	default:
		return errors.New("kernel lifecycle decision is unknown")
	}
}
func (s *Store) CaretakerRegistrationHistory(ctx context.Context, namespace string) ([]string, error) {
	if namespace == "" {
		return nil, errors.New("caretaker registration namespace is required")
	}
	wanted := namespace
	prefix := fmt.Sprintf("%d:%s", len(wanted), wanted)
	where := ` WHERE left(registration_id,length(` + q(prefix) + `))=` + q(prefix)
	out, err := s.psql(ctx, `SELECT registration_id FROM governance_caretaker_runtimes`+where+` ORDER BY registration_id LIMIT 1025`)
	if err != nil {
		return nil, err
	}
	encoded := splitPSQLRows(out)
	if len(encoded) > 1024 {
		return nil, errors.New("caretaker registration history exceeds production record limit")
	}
	rows := make([]string, 0, len(encoded))
	for _, key := range encoded {
		namespace, registration, err := splitCaretakerNamespaceKey(key)
		if err != nil || wanted != "" && namespace != wanted {
			return nil, ErrCaretakerFactConflict
		}
		rows = append(rows, registration)
	}
	return rows, nil
}

// CaretakerRuntimeRegistrationAvailable performs the bounded one-key lookup
// needed to allocate a runtime. Callers retry a different candidate on false;
// they must not enumerate global history to establish uniqueness.
func (s *Store) CaretakerRuntimeRegistrationAvailable(ctx context.Context, namespace, registrationID string) (bool, error) {
	key, err := caretakerNamespaceKey(namespace, registrationID)
	if err != nil {
		return false, err
	}
	out, err := s.psql(ctx, `SELECT NOT EXISTS (SELECT 1 FROM governance_caretaker_runtimes WHERE registration_id=`+q(key)+`)`)
	if err != nil {
		return false, err
	}
	return out == "t", nil
}
func (s *Store) saveCaretakerProgress(ctx context.Context, p SavedCaretakerProgress) error {
	if p.Identity.Namespace == "" {
		return errors.New("caretaker progress namespace is required")
	}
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
	if err != nil {
		return nil, err
	}
	v.Identity.Namespace = identity.Namespace
	if v.Identity != identity || v.RequestKey != requestKey {
		return nil, ErrCaretakerFactConflict
	}
	return &v, nil
}

const caretakerRuntimeCustodyUpgrade = `BEGIN ISOLATION LEVEL SERIALIZABLE;
SELECT pg_advisory_xact_lock(hashtextextended('governance-caretaker-runtime-custody-upgrade',0));
CREATE TEMP TABLE caretaker_upgrade_state(skip boolean NOT NULL) ON COMMIT DROP;
INSERT INTO caretaker_upgrade_state(skip) SELECT EXISTS (SELECT 1 FROM governance_schema_migrations WHERE version='caretaker-runtime-namespace-v1');
CREATE OR REPLACE FUNCTION pg_temp.caretaker_parts(key text) RETURNS text[] LANGUAGE plpgsql AS $parts$
DECLARE rest text:=key; piece text; ntext text; n integer; colon integer; out text[]:=ARRAY[]::text[];
BEGIN
 WHILE rest<>'' LOOP
  colon:=strpos(rest,':');
  IF colon<2 THEN RAISE EXCEPTION 'malformed encoded caretaker key'; END IF;
  ntext:=left(rest,colon-1);
  IF ntext !~ '^[0-9]+$' THEN RAISE EXCEPTION 'malformed encoded caretaker length'; END IF;
  n:=ntext::integer;
  piece:=substr(rest,colon+1,n);
  IF n<1 OR length(piece)<>n THEN RAISE EXCEPTION 'malformed encoded caretaker component'; END IF;
  out:=array_append(out,piece);
  rest:=substr(rest,colon+1+n);
 END LOOP;
 RETURN out;
END $parts$;
CREATE TEMP TABLE caretaker_runtime_upgrade(old_id text PRIMARY KEY,new_id text NOT NULL UNIQUE,namespace text NOT NULL) ON COMMIT DROP;
DO $validate$
DECLARE r record; scope_parts text[]; registry_parts text[]; raw_id text; encoded_id text;
BEGIN
 IF (SELECT skip FROM caretaker_upgrade_state) THEN RETURN; END IF;
 FOR r IN SELECT rt.registration_id,rt.request_key,rt.scope_key,g.registry_key,g.request_key AS registry_request,g.record AS registry_record
          FROM governance_caretaker_runtimes rt
          LEFT JOIN governance_caretaker_registry g ON g.registration_id=rt.registration_id LOOP
  scope_parts:=pg_temp.caretaker_parts(r.scope_key);
  IF array_length(scope_parts,1)<>4 THEN RAISE EXCEPTION 'caretaker runtime scope is not exact'; END IF;
  IF r.registry_key IS NULL THEN RAISE EXCEPTION 'caretaker runtime has no exact registry owner'; END IF;
  registry_parts:=pg_temp.caretaker_parts(r.registry_key);
  IF array_length(registry_parts,1)<>5 OR registry_parts[1]<>scope_parts[1] OR registry_parts[2]<>scope_parts[2] OR registry_parts[3]<>scope_parts[3] OR registry_parts[4]<>scope_parts[4] OR registry_parts[5]<>r.registry_request OR r.registry_request<>r.request_key THEN
   RAISE EXCEPTION 'caretaker runtime registry scope conflicts';
  END IF;
  raw_id:=r.registry_record->>'registration_id';
  IF raw_id IS NULL OR raw_id='' OR r.registry_record->>'request_key'<>r.request_key OR r.registry_record->'identity'->>'tenant'<>scope_parts[2] OR r.registry_record->'identity'->>'environment'<>scope_parts[3] OR r.registry_record->'identity'->>'repo'<>scope_parts[4] THEN
   RAISE EXCEPTION 'caretaker runtime registry record conflicts';
  END IF;
  encoded_id:=length(scope_parts[1])||':'||scope_parts[1]||length(raw_id)||':'||raw_id;
  IF r.registration_id<>raw_id AND r.registration_id<>encoded_id THEN RAISE EXCEPTION 'caretaker runtime ownership is ambiguous'; END IF;
  INSERT INTO caretaker_runtime_upgrade(old_id,new_id,namespace) VALUES(r.registration_id,encoded_id,scope_parts[1]);
 END LOOP;
 IF EXISTS (SELECT 1 FROM (SELECT rt.request_key,rt.scope_key,count(*) n FROM governance_caretaker_runtimes rt GROUP BY 1,2) x WHERE n>1) THEN RAISE EXCEPTION 'caretaker runtime replay target is ambiguous'; END IF;
 FOR r IN SELECT registry_key,registration_id,request_key,record FROM governance_caretaker_replacements LOOP
  scope_parts:=pg_temp.caretaker_parts(r.registry_key);
  IF array_length(scope_parts,1)<>5 OR scope_parts[5]<>r.request_key OR r.record->>'request_key'<>r.request_key THEN RAISE EXCEPTION 'caretaker replacement key conflicts'; END IF;
  IF NOT EXISTS (SELECT 1 FROM caretaker_runtime_upgrade m JOIN governance_caretaker_runtimes rt ON rt.registration_id=m.old_id WHERE m.old_id=r.registration_id AND rt.scope_key=length(scope_parts[1])||':'||scope_parts[1]||length(scope_parts[2])||':'||scope_parts[2]||length(scope_parts[3])||':'||scope_parts[3]||length(scope_parts[4])||':'||scope_parts[4] AND m.new_id=length(scope_parts[1])||':'||scope_parts[1]||length(r.record->>'registration_id')||':'||(r.record->>'registration_id') AND r.record->'identity'->>'tenant'=scope_parts[2] AND r.record->'identity'->>'environment'=scope_parts[3] AND r.record->'identity'->>'repo'=scope_parts[4]) THEN
   RAISE EXCEPTION 'caretaker replacement target conflicts';
  END IF;
 END LOOP;
 FOR r IN SELECT permission_id,record FROM governance_caretaker_permissions LOOP
  scope_parts:=pg_temp.caretaker_parts(r.permission_id); IF array_length(scope_parts,1)<>2 OR scope_parts[2]<>r.record->>'permission_id' THEN RAISE EXCEPTION 'caretaker permission key conflicts'; END IF;
 END LOOP;
 FOR r IN SELECT service_id,record FROM governance_caretaker_services LOOP
  scope_parts:=pg_temp.caretaker_parts(r.service_id); IF array_length(scope_parts,1)<>2 OR scope_parts[2]<>r.record->>'service_id' THEN RAISE EXCEPTION 'caretaker service key conflicts'; END IF;
 END LOOP;
 FOR r IN SELECT scope_key,record FROM governance_caretaker_leases LOOP
  scope_parts:=pg_temp.caretaker_parts(r.scope_key); IF array_length(scope_parts,1)<>4 OR scope_parts[2]<>r.record->'identity'->>'tenant' OR scope_parts[3]<>r.record->'identity'->>'environment' OR scope_parts[4]<>r.record->'identity'->>'repo' THEN RAISE EXCEPTION 'caretaker lease key conflicts'; END IF;
 END LOOP;
 FOR r IN SELECT registration_id,record FROM governance_caretaker_replacement_events LOOP
  scope_parts:=pg_temp.caretaker_parts(r.registration_id); IF array_length(scope_parts,1)<>2 OR scope_parts[2]<>r.record->>'registration_id' THEN RAISE EXCEPTION 'caretaker event key conflicts'; END IF;
 END LOOP;
 FOR r IN SELECT progress_key,request_key,record FROM governance_caretaker_progress LOOP
  scope_parts:=pg_temp.caretaker_parts(r.progress_key); IF array_length(scope_parts,1)<>5 OR scope_parts[5]<>r.request_key OR r.record->>'request_key'<>r.request_key THEN RAISE EXCEPTION 'caretaker progress key conflicts'; END IF;
 END LOOP;
END $validate$;
DO $migrate$ BEGIN
 IF (SELECT skip FROM caretaker_upgrade_state) THEN RETURN; END IF;
 ALTER TABLE governance_caretaker_registry DROP CONSTRAINT IF EXISTS governance_caretaker_registry_registration_id_fkey;
 ALTER TABLE governance_caretaker_replacements DROP CONSTRAINT IF EXISTS governance_caretaker_replacements_registration_id_fkey;
 ALTER TABLE governance_caretaker_retirements DROP CONSTRAINT IF EXISTS governance_caretaker_retirements_registration_id_fkey;
 UPDATE governance_caretaker_registry g SET registration_id=m.new_id FROM caretaker_runtime_upgrade m WHERE g.registration_id=m.old_id AND m.old_id<>m.new_id;
 UPDATE governance_caretaker_replacements g SET registration_id=m.new_id FROM caretaker_runtime_upgrade m WHERE g.registration_id=m.old_id AND m.old_id<>m.new_id;
 UPDATE governance_caretaker_retirements g SET registration_id=m.new_id FROM caretaker_runtime_upgrade m WHERE g.registration_id=m.old_id AND m.old_id<>m.new_id;
 UPDATE governance_caretaker_runtimes r SET registration_id=m.new_id FROM caretaker_runtime_upgrade m WHERE r.registration_id=m.old_id AND m.old_id<>m.new_id;
 ALTER TABLE governance_caretaker_registry ADD CONSTRAINT governance_caretaker_registry_registration_id_fkey FOREIGN KEY(registration_id) REFERENCES governance_caretaker_runtimes(registration_id);
 ALTER TABLE governance_caretaker_replacements ADD CONSTRAINT governance_caretaker_replacements_registration_id_fkey FOREIGN KEY(registration_id) REFERENCES governance_caretaker_runtimes(registration_id);
 ALTER TABLE governance_caretaker_retirements ADD CONSTRAINT governance_caretaker_retirements_registration_id_fkey FOREIGN KEY(registration_id) REFERENCES governance_caretaker_runtimes(registration_id);
 INSERT INTO governance_schema_migrations(version) VALUES('caretaker-runtime-namespace-v1');
END $migrate$;
COMMIT;`

func (s *Store) upgradeCaretakerRuntimeCustody(ctx context.Context) error {
	_, err := s.psql(ctx, caretakerRuntimeCustodyUpgrade)
	return err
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
