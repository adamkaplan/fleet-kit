package journal

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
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

func exactCaretakerJSON(v any) (string, error) { b, err := json.Marshal(v); return string(b), err }
func caretakerScopeKey(i CaretakerIdentity) string {
	return fmt.Sprintf("%d:%s%d:%s%d:%s", len(i.Tenant), i.Tenant, len(i.Environment), i.Environment, len(i.Repo), i.Repo)
}
func caretakerTenantRequestKey(tenant, requestKey string) string {
	return fmt.Sprintf("%d:%s%d:%s", len(tenant), tenant, len(requestKey), requestKey)
}

func (s *Store) SaveCaretakerPermission(ctx context.Context, p SavedCaretakerPermission) error {
	if p.PermissionID == "" {
		return errors.New("caretaker permission ID is required")
	}
	raw, err := exactCaretakerJSON(p)
	if err != nil {
		return err
	}
	out, err := s.psql(ctx, fmt.Sprintf(`WITH ins AS (INSERT INTO governance_caretaker_permissions(permission_id,record) VALUES (%s,%s::jsonb) ON CONFLICT(permission_id) DO NOTHING RETURNING true) SELECT COALESCE((SELECT true FROM ins), (record=%s::jsonb)) FROM governance_caretaker_permissions WHERE permission_id=%s`, q(p.PermissionID), q(raw), q(raw), q(p.PermissionID)))
	if err != nil {
		return err
	}
	if out != "t" {
		return ErrCaretakerFactConflict
	}
	return nil
}
func (s *Store) ReadCaretakerPermission(ctx context.Context, permissionID string) (SavedCaretakerPermission, error) {
	out, err := s.psql(ctx, `SELECT record::text FROM governance_caretaker_permissions WHERE permission_id=`+q(permissionID))
	if err != nil {
		return SavedCaretakerPermission{}, err
	}
	return decodeCaretaker[SavedCaretakerPermission](out)
}
func (s *Store) SaveCaretakerLease(ctx context.Context, l SavedCaretakerLease) error {
	raw, err := exactCaretakerJSON(l)
	if err != nil {
		return err
	}
	key := caretakerScopeKey(l.Identity)
	out, err := s.psql(ctx, fmt.Sprintf(`WITH ins AS (INSERT INTO governance_caretaker_leases(scope_key,record) VALUES (%s,%s::jsonb) ON CONFLICT(scope_key) DO UPDATE SET record=EXCLUDED.record RETURNING true) SELECT true FROM ins`, q(key), q(raw)))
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
	return decodeCaretaker[SavedCaretakerLease](out)
}
func (s *Store) SaveCaretakerService(ctx context.Context, service CaretakerServiceIsolation) error {
	raw, err := exactCaretakerJSON(service)
	if err != nil {
		return err
	}
	out, err := s.psql(ctx, fmt.Sprintf(`INSERT INTO governance_caretaker_services(service_id,record) VALUES (%s,%s::jsonb) ON CONFLICT(service_id) DO UPDATE SET record=EXCLUDED.record RETURNING true`, q(service.ServiceID), q(raw)))
	if err != nil {
		return err
	}
	if out != "t" {
		return ErrCaretakerFactConflict
	}
	return nil
}
func (s *Store) ReadCaretakerService(ctx context.Context, serviceID string) (CaretakerServiceIsolation, error) {
	out, err := s.psql(ctx, `SELECT record::text FROM governance_caretaker_services WHERE service_id=`+q(serviceID))
	if err != nil {
		return CaretakerServiceIsolation{}, err
	}
	return decodeCaretaker[CaretakerServiceIsolation](out)
}

func (s *Store) SaveCaretakerRuntime(ctx context.Context, registrationID, requestKey, contentDigest string, identity CaretakerIdentity) (string, error) {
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
	out, err := s.psql(ctx, `SELECT record::text FROM governance_caretaker_registry ORDER BY saved_at,request_key`)
	if err != nil {
		return nil, err
	}
	var rows []LiveCaretaker
	for _, raw := range splitPSQLRows(out) {
		v, err := decodeCaretaker[LiveCaretaker](raw)
		if err != nil {
			return nil, err
		}
		rows = append(rows, v)
	}
	return rows, nil
}
func (s *Store) SaveCaretakerLaunch(ctx context.Context, v LiveCaretaker) error {
	raw, err := exactCaretakerJSON(v)
	if err != nil {
		return err
	}
	key := caretakerTenantRequestKey(v.Identity.Tenant, v.RequestKey)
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
	out, err := s.psql(ctx, `SELECT record::text FROM governance_caretaker_replacements WHERE registry_key=`+q(caretakerTenantRequestKey(identity.Tenant, requestKey))+` OR (record->'identity'->>'tenant'=`+q(identity.Tenant)+` AND record->'identity'->>'environment'=`+q(identity.Environment)+` AND record->'identity'->>'repo'=`+q(identity.Repo)+` AND record->>'initiative_id'=`+q(initiativeID)+` AND record->>'item_key'=`+q(itemKey)+` AND (record->>'graph_revision')::bigint=`+strconv.FormatInt(graphRevision, 10)+` AND (record->>'current_generation')::bigint=`+strconv.FormatInt(currentGeneration, 10)+`) ORDER BY registry_key`)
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
func (s *Store) SaveCaretakerReplacement(ctx context.Context, v CaretakerReplacementRecord) error {
	raw, err := exactCaretakerJSON(v)
	if err != nil {
		return err
	}
	key := caretakerTenantRequestKey(v.Identity.Tenant, v.RequestKey)
	out, err := s.psql(ctx, fmt.Sprintf(`WITH ins AS (INSERT INTO governance_caretaker_replacements(registry_key,request_key,registration_id,record) VALUES (%s,%s,%s,%s::jsonb) ON CONFLICT(registry_key) DO NOTHING RETURNING true) SELECT COALESCE((SELECT true FROM ins), (registration_id=%s AND record=%s::jsonb)) FROM governance_caretaker_replacements WHERE registry_key=%s`, q(key), q(v.RequestKey), q(v.RegistrationID), q(raw), q(v.RegistrationID), q(raw), q(key)))
	if err != nil {
		return err
	}
	if out != "t" {
		return ErrCaretakerFactConflict
	}
	return nil
}
func (s *Store) CaretakerReplacementCount(ctx context.Context, identity CaretakerIdentity, initiativeID, itemKey string, graphRevision int64) (int64, error) {
	out, err := s.psql(ctx, `SELECT count(*) FROM governance_caretaker_replacements WHERE record->'identity'->>'tenant'=`+q(identity.Tenant)+` AND record->'identity'->>'environment'=`+q(identity.Environment)+` AND record->'identity'->>'repo'=`+q(identity.Repo)+` AND record->>'initiative_id'=`+q(initiativeID)+` AND record->>'item_key'=`+q(itemKey)+` AND (record->>'graph_revision')::bigint=`+strconv.FormatInt(graphRevision, 10))
	if err != nil {
		return 0, err
	}
	return strconv.ParseInt(out, 10, 64)
}

func (s *Store) SaveCaretakerReplacementEffect(ctx context.Context, replacement CaretakerReplacementRecord, predecessorRegistration string, successor LiveCaretaker) error {
	rawReplacement, err := exactCaretakerJSON(replacement)
	if err != nil {
		return err
	}
	rawSuccessor, err := exactCaretakerJSON(successor)
	if err != nil {
		return err
	}
	replacementKey := caretakerTenantRequestKey(replacement.Identity.Tenant, replacement.RequestKey)
	successorKey := caretakerTenantRequestKey(successor.Identity.Tenant, successor.RequestKey)
	statements := fmt.Sprintf(`BEGIN;
INSERT INTO governance_caretaker_replacements(registry_key,request_key,registration_id,record) VALUES (%s,%s,%s,%s::jsonb) ON CONFLICT(registry_key) DO NOTHING;
UPDATE governance_caretaker_registry SET record=jsonb_set(record,'{status}',%s::jsonb) WHERE registration_id=%s;
INSERT INTO governance_caretaker_registry(registry_key,request_key,registration_id,record) VALUES (%s,%s,%s,%s::jsonb) ON CONFLICT(registry_key) DO NOTHING;
INSERT INTO governance_caretaker_retirements(registration_id) VALUES (%s) ON CONFLICT DO NOTHING;
DO $check$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM governance_caretaker_replacements WHERE registry_key=%s AND registration_id=%s AND record=%s::jsonb)
    OR NOT EXISTS (SELECT 1 FROM governance_caretaker_registry WHERE registration_id=%s AND record->>'status'='retired')
    OR NOT EXISTS (SELECT 1 FROM governance_caretaker_registry WHERE registry_key=%s AND registration_id=%s AND record=%s::jsonb)
    OR NOT EXISTS (SELECT 1 FROM governance_caretaker_retirements WHERE registration_id=%s) THEN
   RAISE EXCEPTION 'saved caretaker replacement conflict';
 END IF;
END $check$;
COMMIT;`, q(replacementKey), q(replacement.RequestKey), q(replacement.RegistrationID), q(rawReplacement), q(`"retired"`), q(predecessorRegistration), q(successorKey), q(successor.RequestKey), q(successor.RegistrationID), q(rawSuccessor), q(predecessorRegistration), q(replacementKey), q(replacement.RegistrationID), q(rawReplacement), q(predecessorRegistration), q(successorKey), q(successor.RegistrationID), q(rawSuccessor), q(predecessorRegistration))
	_, err = s.psql(ctx, statements)
	return err
}
func (s *Store) CaretakerReplacedRegistrations(ctx context.Context) ([]string, error) {
	out, err := s.psql(ctx, `SELECT registration_id FROM governance_caretaker_retirements ORDER BY registration_id`)
	if err != nil {
		return nil, err
	}
	return splitPSQLRows(out), nil
}
func (s *Store) RetireCaretakerRegistration(ctx context.Context, registrationID string) error {
	_, err := s.psql(ctx, `BEGIN; UPDATE governance_caretaker_registry SET record=jsonb_set(record,'{status}',`+q(`"retired"`)+`::jsonb) WHERE registration_id=`+q(registrationID)+`; INSERT INTO governance_caretaker_retirements(registration_id) VALUES (`+q(registrationID)+`) ON CONFLICT DO NOTHING; DO $retire$ BEGIN IF NOT EXISTS (SELECT 1 FROM governance_caretaker_registry WHERE registration_id=`+q(registrationID)+` AND record->>'status'='retired') OR NOT EXISTS (SELECT 1 FROM governance_caretaker_retirements WHERE registration_id=`+q(registrationID)+`) THEN RAISE EXCEPTION 'caretaker retirement not exact'; END IF; END $retire$; COMMIT;`)
	return err
}
func (s *Store) CaretakerRegistrationHistory(ctx context.Context) ([]string, error) {
	out, err := s.psql(ctx, `SELECT registration_id FROM governance_caretaker_runtimes ORDER BY registration_id`)
	if err != nil {
		return nil, err
	}
	return splitPSQLRows(out), nil
}
func (s *Store) SaveCaretakerProgress(ctx context.Context, p SavedCaretakerProgress) error {
	raw, err := exactCaretakerJSON(p)
	if err != nil {
		return err
	}
	key := caretakerTenantRequestKey(p.Identity.Tenant, p.RequestKey)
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
	out, err := s.psql(ctx, `SELECT record::text FROM governance_caretaker_progress WHERE progress_key=`+q(caretakerTenantRequestKey(identity.Tenant, requestKey)))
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
