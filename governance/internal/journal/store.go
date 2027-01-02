package journal

import (
	"context"
	"crypto/sha256"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os/exec"
	"regexp"
	"strconv"
	"strings"
	"time"
)

//go:embed schema.sql
var schema string

var (
	ErrDigestConflict           = errors.New("order or result digest conflict")
	ErrOrderConflict            = errors.New("order identity conflict")
	ErrResultConflict           = errors.New("result identity conflict")
	ErrRevisionConflict         = errors.New("aggregate revision conflict")
	ErrEventConflict            = errors.New("event identity or content conflict")
	ErrOperationFailureConflict = errors.New("operation failure identity conflict")
	ErrApprovalNotFound         = errors.New("saved approval not found")
	ErrClaimNotFound            = errors.New("active claim not found")
	ErrOrderNotFound            = errors.New("order not found")
)

type Store struct{ dsn string }

func Open(ctx context.Context, dsn string) (*Store, error) {
	if dsn == "" {
		return nil, errors.New("database URL is empty")
	}
	s := &Store{dsn: dsn}
	if _, err := s.psql(ctx, schema); err != nil {
		return nil, fmt.Errorf("apply governance schema: %w", err)
	}
	if err := s.upgradeCaretakerRuntimeCustody(ctx); err != nil {
		return nil, fmt.Errorf("upgrade caretaker runtime custody: %w", err)
	}
	return s, nil
}
func (s *Store) Close() error { return nil }

// ItemKeyIdentity is the exact production binding used for claim scope and
// transport idempotency. Callers must populate it from the saved initiative and
// operation records; it is never an item-only key.
type ItemKeyIdentity struct {
	Namespace, InitiativeID, Goal, Commission, InitiativeRevision, PlanDigest string
	GraphRevision                                                             int64
	ItemID, ItemRevision, OperationID, Assignment, Role                       string
	RunningNumber                                                             int64
}

// ItemKey is the one canonical service/journal key function.
func ItemKey(i ItemKeyIdentity) string {
	raw, _ := json.Marshal([]string{i.InitiativeID, i.Goal, i.Commission, i.InitiativeRevision,
		fmt.Sprint(i.GraphRevision), i.PlanDigest, i.ItemID, i.ItemRevision, i.OperationID,
		i.Assignment, i.Role, fmt.Sprint(i.RunningNumber)})
	sum := sha256.Sum256(raw)
	return i.Namespace + "::item::" + hex.EncodeToString(sum[:])
}

const maxDatabaseResultBytes = 256 << 10

type boundedOutput struct {
	b        []byte
	exceeded bool
}

func (b *boundedOutput) Write(p []byte) (int, error) {
	if len(b.b)+len(p) > maxDatabaseResultBytes {
		b.exceeded = true
		return 0, errors.New("database result exceeds production limit")
	}
	b.b = append(b.b, p...)
	return len(p), nil
}

func (s *Store) psql(ctx context.Context, sql string) (string, error) {
	if ctx == nil {
		ctx = context.Background()
	}
	if len(sql) > maxDatabaseResultBytes {
		return "", errors.New("database command exceeds production limit")
	}
	callCtx, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()
	cmd := exec.CommandContext(callCtx, "psql", s.dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-At", "-F", "\t", "-c", sql)
	var stdout, stderr boundedOutput
	cmd.Stdout, cmd.Stderr = &stdout, &stderr
	if err := cmd.Run(); err != nil {
		if stdout.exceeded || stderr.exceeded {
			return "", errors.New("database result exceeds production limit")
		}
		for _, marker := range []string{"governance_revision_conflict", "governance_event_replay", "governance_event_conflict", "governance_operation_failure_conflict", "saved caretaker launch conflict", "saved caretaker registry conflict", "saved caretaker authority conflict", "saved caretaker predecessor conflict", "saved caretaker replacement conflict", "caretaker retirement not exact", "could not serialize access", "c3_control_save_error"} {
			if strings.Contains(string(stderr.b), marker) || strings.Contains(string(stdout.b), marker) {
				return "", fmt.Errorf("psql: %w: %s", err, marker)
			}
		}
		if callCtx.Err() != nil {
			return "", fmt.Errorf("database call bounded: %w", callCtx.Err())
		}
		return "", fmt.Errorf("psql command failed: %w", err)
	}
	return strings.TrimRight(string(stdout.b), "\n"), nil
}
func q(s string) string { return "'" + strings.ReplaceAll(s, "'", "''") + "'" }
func b(v bool) string {
	if v {
		return "true"
	}
	return "false"
}

func eventStreamKey(initiativeID, source string) string {
	return fmt.Sprintf("%d:%s|%s", len(initiativeID), initiativeID, source)
}

// Saved mandate approvals are exact typed inputs, never inferred from a prior tick.
type Approval struct {
	ApprovalKey, PrincipalID, ApproverID, AssessorID, PlanDigest string
	ExpiresEpochS, GrantVersion                                  int64
	Revoked                                                      bool
}

func (s *Store) SaveApproval(ctx context.Context, a Approval) (bool, error) {
	if a.ApprovalKey == "" || a.PrincipalID == "" || a.ApproverID == "" || a.AssessorID == "" || a.PlanDigest == "" || a.GrantVersion < 1 {
		return false, errors.New("saved approval identity is incomplete")
	}
	out, err := s.psql(ctx, fmt.Sprintf(`WITH ins AS (INSERT INTO governance_approvals(approval_key,principal_id,approver_id,assessor_id,plan_digest,expires_epoch_s,grant_version,revoked) VALUES (%s,%s,%s,%s,%s,%d,%d,%s) ON CONFLICT (approval_key) DO UPDATE SET expires_epoch_s=EXCLUDED.expires_epoch_s,grant_version=EXCLUDED.grant_version,revoked=EXCLUDED.revoked WHERE governance_approvals.principal_id=EXCLUDED.principal_id AND governance_approvals.approver_id=EXCLUDED.approver_id AND governance_approvals.assessor_id=EXCLUDED.assessor_id AND governance_approvals.plan_digest=EXCLUDED.plan_digest AND governance_approvals.grant_version<=EXCLUDED.grant_version RETURNING true) SELECT true FROM ins UNION ALL SELECT false WHERE NOT EXISTS (SELECT 1 FROM ins);`, q(a.ApprovalKey), q(a.PrincipalID), q(a.ApproverID), q(a.AssessorID), q(a.PlanDigest), a.ExpiresEpochS, a.GrantVersion, b(a.Revoked)))
	if err != nil {
		return false, err
	}
	got, err := s.ReadApproval(ctx, a.ApprovalKey)
	if err != nil {
		return false, err
	}
	if got != a {
		return false, errors.New("saved approval identity changed")
	}
	return out == "t", nil
}

type HolderState struct {
	Namespace, HolderID, ActiveHolderID  string
	Generation, ActiveGeneration         int64
	LeaseExpiresEpochS, ExpectedRevision int64
	Attested                             bool
}

var ErrHolderStateNotFound = errors.New("saved holder state not found")
var ErrHolderLeaseMissing = errors.New("holder_lease_missing")
var ErrHolderLeaseExpired = errors.New("holder_lease_expired")
var ErrHolderGenerationStale = errors.New("holder_generation_stale")
var ErrHolderUnattested = errors.New("holder_unattested")
var ErrMissingSavedRecord = errors.New("missing_saved_record")
var ErrAckBindingMismatch = errors.New("receipt_binding_mismatch")

// SaveHolderState is the single CAS transition for one namespace lease. The
// supplied ExpectedRevision is the revision observed by the caller; a real
// transition stores its successor revision.
func (s *Store) SaveHolderState(ctx context.Context, h HolderState) (bool, error) {
	if h.Namespace == "" || h.HolderID == "" || h.Generation < 1 || h.ActiveHolderID == "" || h.ActiveGeneration < 1 || h.ExpectedRevision < 0 {
		return false, errors.New("saved holder state identity is incomplete")
	}
	out, err := s.psql(ctx, fmt.Sprintf(`WITH saved AS (INSERT INTO governance_holder_state(namespace,holder_id,generation,attested,lease_expires_epoch_s,active_holder_id,active_generation,expected_revision) VALUES (%s,%s,%d,%s,%d,%s,%d,%d) ON CONFLICT(namespace) DO UPDATE SET holder_id=EXCLUDED.holder_id,generation=EXCLUDED.generation,attested=EXCLUDED.attested,lease_expires_epoch_s=EXCLUDED.lease_expires_epoch_s,active_holder_id=EXCLUDED.active_holder_id,active_generation=EXCLUDED.active_generation,expected_revision=EXCLUDED.expected_revision WHERE governance_holder_state.expected_revision=EXCLUDED.expected_revision-1 AND ((governance_holder_state.generation<EXCLUDED.generation) OR (governance_holder_state.generation=EXCLUDED.generation AND governance_holder_state.holder_id=EXCLUDED.holder_id)) RETURNING true) SELECT true FROM saved UNION ALL SELECT false WHERE NOT EXISTS (SELECT 1 FROM saved);`, q(h.Namespace), q(h.HolderID), h.Generation, b(h.Attested), h.LeaseExpiresEpochS, q(h.ActiveHolderID), h.ActiveGeneration, h.ExpectedRevision+1))
	if err != nil {
		return false, err
	}
	return out == "t", nil
}

func (s *Store) ReadHolderState(ctx context.Context, namespace, _ string) (HolderState, error) {
	out, err := s.psql(ctx, `SELECT namespace,holder_id,generation,attested,lease_expires_epoch_s,active_holder_id,active_generation,expected_revision FROM governance_holder_state WHERE namespace=`+q(namespace))
	if err != nil {
		return HolderState{}, err
	}
	p := strings.Split(out, "\t")
	if len(p) != 8 {
		return HolderState{}, ErrHolderStateNotFound
	}
	generation, e1 := strconv.ParseInt(p[2], 10, 64)
	lease, e2 := strconv.ParseInt(p[4], 10, 64)
	active, e3 := strconv.ParseInt(p[6], 10, 64)
	revision, e4 := strconv.ParseInt(p[7], 10, 64)
	if e1 != nil || e2 != nil || e3 != nil || e4 != nil {
		return HolderState{}, errors.New("saved holder state is malformed")
	}
	return HolderState{Namespace: p[0], HolderID: p[1], Generation: generation, Attested: p[3] == "t", LeaseExpiresEpochS: lease, ActiveHolderID: p[5], ActiveGeneration: active, ExpectedRevision: revision}, nil
}

// Mandate is the immutable grant record. Approval versions are separate records.
type Mandate struct {
	MandateID    string
	GrantVersion int64
	Record       json.RawMessage
}

func (s *Store) SaveMandate(ctx context.Context, m Mandate) (bool, error) {
	if m.MandateID == "" || m.GrantVersion < 1 || len(m.Record) == 0 || !json.Valid(m.Record) {
		return false, errors.New("saved mandate identity is incomplete")
	}
	out, err := s.psql(ctx, fmt.Sprintf(`WITH saved AS (INSERT INTO governance_mandates(mandate_id,grant_version,mandate) VALUES (%s,%d,%s::jsonb) ON CONFLICT(mandate_id) DO UPDATE SET grant_version=EXCLUDED.grant_version,mandate=EXCLUDED.mandate WHERE governance_mandates.grant_version<EXCLUDED.grant_version RETURNING true) SELECT true FROM saved UNION ALL SELECT false WHERE NOT EXISTS (SELECT 1 FROM saved);`, q(m.MandateID), m.GrantVersion, q(string(m.Record))))
	return out == "t", err
}

func (s *Store) ReadMandate(ctx context.Context, mandateID string) (Mandate, error) {
	out, err := s.psql(ctx, `SELECT mandate_id,grant_version,mandate::text FROM governance_mandates WHERE mandate_id=`+q(mandateID))
	if err != nil {
		return Mandate{}, err
	}
	p := strings.SplitN(out, "\t", 3)
	if len(p) != 3 {
		return Mandate{}, ErrMissingMandate
	}
	version, err := strconv.ParseInt(p[1], 10, 64)
	if err != nil {
		return Mandate{}, errors.New("saved mandate is malformed")
	}
	return Mandate{MandateID: p[0], GrantVersion: version, Record: json.RawMessage(p[2])}, nil
}

var ErrMissingMandate = errors.New("saved mandate not found")

func (s *Store) ReadApproval(ctx context.Context, key string) (Approval, error) {
	out, err := s.psql(ctx, `SELECT approval_key,principal_id,approver_id,assessor_id,plan_digest,expires_epoch_s,grant_version,revoked FROM governance_approvals WHERE approval_key=`+q(key))
	if err != nil {
		return Approval{}, err
	}
	p := strings.Split(out, "\t")
	if len(p) != 8 {
		return Approval{}, ErrApprovalNotFound
	}
	expiry, err1 := strconv.ParseInt(p[5], 10, 64)
	version, err2 := strconv.ParseInt(p[6], 10, 64)
	if err1 != nil || err2 != nil {
		return Approval{}, errors.New("saved approval is malformed")
	}
	return Approval{ApprovalKey: p[0], PrincipalID: p[1], ApproverID: p[2], AssessorID: p[3], PlanDigest: p[4], ExpiresEpochS: expiry, GrantVersion: version, Revoked: p[7] == "t"}, nil
}

// Claims.
type Claim struct {
	ItemKey, ItemID, PlanDigest string
	GraphRevision               int64
	HolderID                    string
	HolderGen                   int64
	OperationID, ResolvedBase   string
}
type ClaimResult struct {
	Granted, Takeover                   bool
	ItemKey, ItemID, PlanDigest         string
	GraphRevision                       int64
	HolderID, OperationID, ResolvedBase string
	HolderGen                           int64
	Err                                 error
}

func (s *Store) SaveClaim(ctx context.Context, c Claim) (ClaimResult, error) {
	sql := fmt.Sprintf(`WITH previous AS (SELECT 1 FROM governance_claims WHERE item_key=%s), changed AS (INSERT INTO governance_claims(item_key,item_id,plan_digest,graph_revision,holder_id,holder_gen,operation_id,resolved_base) VALUES (%s,%s,%s,%d,%s,%d,%s,%s) ON CONFLICT (item_key) DO UPDATE SET holder_id=EXCLUDED.holder_id,holder_gen=EXCLUDED.holder_gen,operation_id=EXCLUDED.operation_id,resolved_base=EXCLUDED.resolved_base WHERE governance_claims.holder_gen < EXCLUDED.holder_gen AND governance_claims.operation_id=EXCLUDED.operation_id RETURNING item_key,item_id,plan_digest,graph_revision,holder_id,holder_gen,operation_id,resolved_base) SELECT CASE WHEN EXISTS (SELECT 1 FROM previous) THEN 'takeover' ELSE 'won' END,item_key,item_id,plan_digest,graph_revision,holder_id,holder_gen,operation_id,resolved_base FROM changed UNION ALL SELECT 'existing',item_key,item_id,plan_digest,graph_revision,holder_id,holder_gen,operation_id,resolved_base FROM governance_claims WHERE item_key=%s AND NOT EXISTS (SELECT 1 FROM changed);`, q(c.ItemKey), q(c.ItemKey), q(c.ItemID), q(c.PlanDigest), c.GraphRevision, q(c.HolderID), c.HolderGen, q(c.OperationID), q(c.ResolvedBase), q(c.ItemKey))
	out, err := s.psql(ctx, sql)
	if err != nil {
		return ClaimResult{}, err
	}
	if out == "" {
		// A concurrent unique-key winner can commit after this statement's snapshot.
		// The ON CONFLICT branch then cannot observe it from the UNION. Re-read in a
		// later statement, with a small bound so journal I/O cannot wait forever.
		for attempt := 0; attempt < 3; attempt++ {
			claim, readErr := s.ActiveClaim(ctx, c.ItemKey)
			if readErr == nil {
				return claimResult(false, false, claim), nil
			}
			if attempt != 2 {
				select {
				case <-ctx.Done():
					return ClaimResult{}, ctx.Err()
				case <-time.After(5 * time.Millisecond):
				}
			}
		}
		return ClaimResult{}, fmt.Errorf("claim conflict row not visible for %q", c.ItemKey)
	}
	result, err := parseClaimResult(out)
	if err != nil {
		return ClaimResult{}, err
	}
	return result, nil
}

func claimResult(granted, takeover bool, c Claim) ClaimResult {
	return ClaimResult{Granted: granted, Takeover: takeover, ItemKey: c.ItemKey, ItemID: c.ItemID, PlanDigest: c.PlanDigest, GraphRevision: c.GraphRevision, HolderID: c.HolderID, HolderGen: c.HolderGen, OperationID: c.OperationID, ResolvedBase: c.ResolvedBase}
}

func parseClaimResult(out string) (ClaimResult, error) {
	p := strings.Split(out, "\t")
	if len(p) != 9 {
		return ClaimResult{}, fmt.Errorf("bad claim response %q", out)
	}
	graphRevision, graphErr := strconv.ParseInt(p[4], 10, 64)
	holderGen, holderErr := strconv.ParseInt(p[6], 10, 64)
	if graphErr != nil || holderErr != nil {
		return ClaimResult{}, fmt.Errorf("bad claim response %q", out)
	}
	return ClaimResult{Granted: p[0] == "won" || p[0] == "takeover", Takeover: p[0] == "takeover", ItemKey: p[1], ItemID: p[2], PlanDigest: p[3], GraphRevision: graphRevision, HolderID: p[5], HolderGen: holderGen, OperationID: p[7], ResolvedBase: p[8]}, nil
}
func (s *Store) ActiveClaim(ctx context.Context, key string) (Claim, error) {
	out, err := s.psql(ctx, `SELECT item_key,item_id,plan_digest,graph_revision,holder_id,holder_gen,operation_id,resolved_base FROM governance_claims WHERE item_key=`+q(key))
	if err != nil {
		return Claim{}, err
	}
	p := strings.Split(out, "\t")
	if len(p) < 8 {
		return Claim{}, ErrClaimNotFound
	}
	gr, _ := strconv.ParseInt(p[3], 10, 64)
	hg, _ := strconv.ParseInt(p[5], 10, 64)
	return Claim{ItemKey: p[0], ItemID: p[1], PlanDigest: p[2], GraphRevision: gr, HolderID: p[4], HolderGen: hg, OperationID: p[6], ResolvedBase: p[7]}, nil
}

func (s *Store) Claims(ctx context.Context, itemKeys ...string) ([]Claim, error) {
	where := ""
	if len(itemKeys) != 0 {
		where = " WHERE item_key IN (" + quotedList(itemKeys) + ")"
	}
	out, err := s.psql(ctx, `SELECT item_key FROM governance_claims`+where+` ORDER BY item_key`)
	if err != nil {
		return nil, err
	}
	var claims []Claim
	for _, key := range strings.Fields(out) {
		claim, err := s.ActiveClaim(ctx, key)
		if err != nil {
			return nil, err
		}
		claims = append(claims, claim)
	}
	return claims, nil
}

func (s *Store) ClaimsWithoutOrders(ctx context.Context, itemKeys ...string) ([]Claim, error) {
	where := ""
	if len(itemKeys) != 0 {
		where = " AND c.item_key IN (" + quotedList(itemKeys) + ")"
	}
	out, err := s.psql(ctx, `SELECT c.item_key FROM governance_claims c LEFT JOIN governance_orders o ON o.item_key=c.item_key WHERE o.idempotency_key IS NULL`+where+` ORDER BY c.item_key`)
	if err != nil {
		return nil, err
	}
	var claims []Claim
	for _, key := range strings.Split(out, "\n") {
		if key == "" {
			continue
		}
		claim, err := s.ActiveClaim(ctx, key)
		if err != nil {
			return nil, err
		}
		claims = append(claims, claim)
	}
	return claims, nil
}

// Orders and outbox.
type Order struct {
	OperationID, IdempotencyKey, ItemID, ItemKey, PlanDigest string
	GraphRevision                                            int64
	SpecSHA256, ResolvedBaseDigest, EventID                  string
	ExpectedRev                                              int64
	SubmissionState, WorkID                                  string
}
type OrderResult struct {
	Inserted, Idempotent                 bool
	OperationID, WorkID, SubmissionState string
}

func (s *Store) SaveOrder(ctx context.Context, o Order) (OrderResult, error) {
	out, err := s.psql(ctx, fmt.Sprintf(`WITH ins AS (INSERT INTO governance_orders(operation_id,idempotency_key,item_id,item_key,plan_digest,graph_revision,spec_sha256,resolved_base_digest,event_id,expected_revision) VALUES (%s,%s,%s,%s,%s,%d,%s,%s,%s,%d) ON CONFLICT DO NOTHING RETURNING true inserted,operation_id,submission_state,work_id) SELECT inserted,operation_id,submission_state,work_id FROM ins UNION ALL SELECT false,operation_id,submission_state,work_id FROM governance_orders WHERE idempotency_key=%s AND NOT EXISTS (SELECT 1 FROM ins);`, q(o.OperationID), q(o.IdempotencyKey), q(o.ItemID), q(o.ItemKey), q(o.PlanDigest), o.GraphRevision, q(o.SpecSHA256), q(o.ResolvedBaseDigest), q(o.EventID), o.ExpectedRev, q(o.IdempotencyKey)))
	if err != nil {
		return OrderResult{}, err
	}
	p := strings.Split(out, "\t")
	if len(p) < 4 {
		return OrderResult{}, fmt.Errorf("bad order response %q", out)
	}
	got, err := s.GetOrder(ctx, o.IdempotencyKey)
	if err != nil {
		return OrderResult{}, err
	}
	if got.SpecSHA256 != o.SpecSHA256 {
		return OrderResult{}, ErrDigestConflict
	}
	if got.OperationID != o.OperationID || got.ItemID != o.ItemID || got.ItemKey != o.ItemKey || got.PlanDigest != o.PlanDigest || got.GraphRevision != o.GraphRevision || got.ResolvedBaseDigest != o.ResolvedBaseDigest {
		return OrderResult{}, ErrOrderConflict
	}
	return OrderResult{Inserted: p[0] == "t", Idempotent: p[0] == "f", OperationID: got.OperationID, SubmissionState: got.SubmissionState, WorkID: got.WorkID}, nil
}
func (s *Store) GetOrder(ctx context.Context, key string) (Order, error) {
	out, err := s.psql(ctx, `SELECT operation_id,idempotency_key,item_id,item_key,plan_digest,graph_revision,spec_sha256,resolved_base_digest,event_id,expected_revision,submission_state,work_id FROM governance_orders WHERE idempotency_key=`+q(key))
	if err != nil {
		return Order{}, err
	}
	p := strings.Split(out, "\t")
	if len(p) < 12 {
		return Order{}, ErrOrderNotFound
	}
	gr, _ := strconv.ParseInt(p[5], 10, 64)
	ev, _ := strconv.ParseInt(p[9], 10, 64)
	return Order{OperationID: p[0], IdempotencyKey: p[1], ItemID: p[2], ItemKey: p[3], PlanDigest: p[4], GraphRevision: gr, SpecSHA256: p[6], ResolvedBaseDigest: p[7], EventID: p[8], ExpectedRev: ev, SubmissionState: p[10], WorkID: p[11]}, nil
}
func (s *Store) CountOrdersForItem(ctx context.Context, item string) (int, error) {
	out, err := s.psql(ctx, "SELECT count(*) FROM governance_orders WHERE item_id="+q(item))
	if err != nil {
		return 0, err
	}
	return strconv.Atoi(out)
}

func (s *Store) CountOrders(ctx context.Context, key string) (int, error) {
	out, err := s.psql(ctx, "SELECT count(*) FROM governance_orders WHERE idempotency_key="+q(key)+" OR idempotency_key LIKE '%::"+strings.ReplaceAll(key, "'", "''")+"'")
	if err != nil {
		return 0, err
	}
	return strconv.Atoi(out)
}
func (s *Store) SetOrderState(ctx context.Context, key, state, work string) error {
	_, err := s.psql(ctx, fmt.Sprintf("UPDATE governance_orders SET submission_state=%s,work_id=%s WHERE idempotency_key=%s", q(state), q(work), q(key)))
	return err
}
func (s *Store) PendingOrders(ctx context.Context, itemKeys ...string) ([]Order, error) {
	where := ""
	if len(itemKeys) != 0 {
		where = " AND o.item_key IN (" + quotedList(itemKeys) + ")"
	}
	out, err := s.psql(ctx, `SELECT o.idempotency_key FROM governance_orders o WHERE o.submission_state IN ('saved','transport_queued','admitted') AND NOT EXISTS (SELECT 1 FROM governance_results r WHERE r.operation_id=o.operation_id AND r.item_id=o.item_id AND r.work_id=o.work_id)`+where+` ORDER BY o.created_at,o.idempotency_key`)
	if err != nil {
		return nil, err
	}
	var result []Order
	for _, line := range strings.Split(out, "\n") {
		if line == "" {
			continue
		}
		o, err := s.GetOrder(ctx, line)
		if err != nil {
			return nil, err
		}
		result = append(result, o)
	}
	return result, nil
}
func (s *Store) OrderForItemKey(ctx context.Context, itemKey string) (Order, error) {
	out, err := s.psql(ctx, `SELECT idempotency_key FROM governance_orders WHERE item_key=`+q(itemKey)+` LIMIT 2`)
	if err != nil {
		return Order{}, err
	}
	keys := strings.Fields(out)
	if len(keys) == 0 {
		return Order{}, ErrOrderNotFound
	}
	if len(keys) != 1 {
		return Order{}, ErrOrderConflict
	}
	return s.GetOrder(ctx, keys[0])
}

func (s *Store) OrdersForState(ctx context.Context, state string) ([]Order, error) {
	out, err := s.psql(ctx, `SELECT idempotency_key FROM governance_orders WHERE submission_state=`+q(state)+` ORDER BY idempotency_key`)
	if err != nil {
		return nil, err
	}
	var result []Order
	for _, line := range strings.Split(out, "\n") {
		if line == "" {
			continue
		}
		o, err := s.GetOrder(ctx, line)
		if err != nil {
			return nil, err
		}
		result = append(result, o)
	}
	return result, nil
}

// Results.
type Result struct {
	ReceiptID, OperationID, ItemID, WorkID, ResultID, Digest, EndState, OperationState, EventID string
	ProofSatisfied                                                                              bool
	ExpectedRev                                                                                 int64
}
type ResultRow struct{ Inserted, Idempotent, ProofSatisfied bool }

func (s *Store) SaveResult(ctx context.Context, r Result) (ResultRow, error) {
	out, err := s.psql(ctx, fmt.Sprintf(`WITH ins AS (INSERT INTO governance_results(receipt_id,operation_id,item_id,work_id,result_id,digest,end_state,operation_state,proof_satisfied,event_id,expected_revision) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%d) ON CONFLICT DO NOTHING RETURNING true inserted) SELECT inserted FROM ins UNION ALL SELECT false WHERE NOT EXISTS (SELECT 1 FROM ins);`, q(r.ReceiptID), q(r.OperationID), q(r.ItemID), q(r.WorkID), q(r.ResultID), q(r.Digest), q(r.EndState), q(r.OperationState), b(r.ProofSatisfied), q(r.EventID), r.ExpectedRev))
	if err != nil {
		return ResultRow{}, err
	}
	row, err := s.psql(ctx, `SELECT operation_id,item_id,work_id,result_id,digest,end_state,operation_state,proof_satisfied FROM governance_results WHERE receipt_id=`+q(r.ReceiptID))
	if err != nil {
		return ResultRow{}, err
	}
	p := strings.Split(row, "\t")
	if len(p) < 8 {
		return ResultRow{}, errors.New("result not found")
	}
	if p[0] != r.OperationID || p[1] != r.ItemID || p[2] != r.WorkID || p[3] != r.ResultID || p[4] != r.Digest || p[5] != r.EndState || p[6] != r.OperationState {
		return ResultRow{}, ErrResultConflict
	}
	return ResultRow{Inserted: out == "t", Idempotent: out == "f", ProofSatisfied: p[7] == "t"}, nil
}
func (s *Store) ResultIDsByItem(ctx context.Context, aggregate string) (map[string][]string, error) {
	out, err := s.psql(ctx, `SELECT item_id,result_id FROM governance_results ORDER BY item_id`)
	if err != nil {
		return nil, err
	}
	m := map[string][]string{}
	for _, line := range strings.Split(out, "\n") {
		if line == "" {
			continue
		}
		p := strings.Split(line, "\t")
		if len(p) == 2 {
			m[p[0]] = append(m[p[0]], p[1])
		}
	}
	return m, nil
}
func (s *Store) Results(ctx context.Context, itemKeys ...string) ([]Result, error) {
	var result []Result
	lastItem, lastReceipt := "", ""
	for limit := 64; ; {
		query := `SELECT r.receipt_id,r.operation_id,r.item_id,r.work_id,r.result_id,r.digest,r.end_state,r.operation_state,r.proof_satisfied,r.event_id,r.expected_revision FROM governance_results r`
		conditions := []string{}
		if len(itemKeys) != 0 {
			query += ` JOIN governance_orders o ON o.operation_id=r.operation_id AND o.item_id=r.item_id AND o.work_id=r.work_id`
			conditions = append(conditions, `o.item_key IN (`+quotedList(itemKeys)+`)`)
		}
		if lastReceipt != "" {
			conditions = append(conditions, `(r.item_id,r.receipt_id)>(`+q(lastItem)+`,`+q(lastReceipt)+`)`)
		}
		if len(conditions) != 0 {
			query += ` WHERE ` + strings.Join(conditions, ` AND `)
		}
		query += ` ORDER BY r.item_id,r.receipt_id LIMIT ` + strconv.Itoa(limit)
		out, err := s.psql(ctx, query)
		if err != nil {
			if strings.Contains(err.Error(), "database result exceeds") && limit > 1 {
				limit /= 2
				continue
			}
			return nil, err
		}
		lines := strings.Split(out, "\n")
		count := 0
		for _, line := range lines {
			if line == "" {
				continue
			}
			p := strings.Split(line, "\t")
			if len(p) != 11 {
				return nil, fmt.Errorf("bad saved result %q", line)
			}
			verified, e1 := strconv.ParseBool(p[8])
			rev, e2 := strconv.ParseInt(p[10], 10, 64)
			if e1 != nil || e2 != nil {
				return nil, fmt.Errorf("bad saved result %q", line)
			}
			result = append(result, Result{ReceiptID: p[0], OperationID: p[1], ItemID: p[2], WorkID: p[3], ResultID: p[4], Digest: p[5], EndState: p[6], OperationState: p[7], ProofSatisfied: verified, EventID: p[9], ExpectedRev: rev})
			lastItem, lastReceipt = p[2], p[0]
			count++
		}
		if count < limit {
			return result, nil
		}
		limit = 64
	}
}

func (s *Store) ResultSaveCount(ctx context.Context, aggregate, item string) (int, error) {
	out, err := s.psql(ctx, `SELECT count(*) FROM governance_results WHERE item_id=`+q(item))
	if err != nil {
		return 0, err
	}
	return strconv.Atoi(out)
}
func (s *Store) RecordAck(ctx context.Context, aggregate, item, receipt string) error {
	out, err := s.psql(ctx, `WITH saved AS (SELECT saved_at FROM governance_results WHERE item_id=`+q(item)+` AND receipt_id=`+q(receipt)+`), ins AS (INSERT INTO governance_receipt_acks(aggregate_id,item_id,receipt_id,result_saved_at) SELECT `+q(aggregate)+`,`+q(item)+`,`+q(receipt)+`,saved_at FROM saved ON CONFLICT (aggregate_id,item_id,receipt_id) DO NOTHING RETURNING 1) SELECT EXISTS(SELECT 1 FROM saved)`)
	if err != nil {
		return err
	}
	if out != "t" {
		return ErrResultConflict
	}
	return nil
}

type AckAuthority struct {
	ClaimItemKey, ClaimItemID, ClaimOperationID, ClaimHolderID string
	OrderID, OrderItemKey, OrderItemID, OrderOperationID       string
	OrderSpecSHA256, OrderWorkID, OrderSubmissionState         string
	ResultReceiptID, ResultOperationID, ResultItemID           string
	ResultWorkID, ResultID, ResultDigest, ResultEndState       string
	ClaimHolderGen, LeaseExpiresEpochS                         int64
	ExpectedRevision                                           int64
}

// RecordAckUnderLease atomically compares the kernel-approved facts against the
// locked namespace lease. now is an optional test seam (positive); production
// passes zero and expiry is evaluated with PostgreSQL clock_timestamp after the lock.
func (s *Store) RecordAckUnderLease(ctx context.Context, aggregate, itemKey, item, receipt, namespace, holder string, generation, activeGeneration, now int64, attested bool, approved ...AckAuthority) error {
	if len(approved) != 1 {
		return ErrMissingSavedRecord
	}
	a := approved[0]
	if a.ClaimItemKey != itemKey || a.ClaimItemID != item || a.ClaimOperationID == "" || a.ClaimHolderID == "" || a.ClaimHolderGen < 1 ||
		a.OrderID != itemKey || a.OrderItemKey != itemKey || a.OrderItemID != item || a.OrderOperationID != a.ClaimOperationID ||
		a.OrderSpecSHA256 == "" || a.OrderWorkID == "" || a.OrderSubmissionState != "admitted" || a.ResultReceiptID != receipt ||
		a.ResultOperationID != a.ClaimOperationID || a.ResultItemID != item || a.ResultWorkID == "" || a.ResultID == "" || a.ResultDigest == "" || a.ResultEndState == "" {
		return ErrAckBindingMismatch
	}
	if a.LeaseExpiresEpochS < 1 || a.ExpectedRevision < 1 {
		return ErrMissingSavedRecord
	}
	clock := `floor(extract(epoch FROM clock_timestamp())::numeric)::bigint`
	if now > 0 {
		clock = strconv.FormatInt(now, 10)
	}
	sql := fmt.Sprintf(`WITH locked_holder AS MATERIALIZED (
 SELECT h.namespace,h.holder_id,h.generation,h.attested,h.lease_expires_epoch_s,h.active_holder_id,h.active_generation,h.expected_revision
 FROM governance_holder_state h WHERE h.namespace=%s FOR UPDATE OF h
), holder_status AS (
 SELECT h.*, CASE
   WHEN h.holder_id<>%s OR h.generation<>%d OR h.active_holder_id<>%s OR h.active_generation<>%d OR h.expected_revision<>%d OR h.lease_expires_epoch_s<>%d THEN 'holder_generation_stale'
   WHEN NOT h.attested OR NOT %s THEN 'holder_unattested'
   WHEN h.lease_expires_epoch_s<=%s THEN 'holder_lease_expired'
   ELSE '' END code FROM locked_holder h
), exact_result AS (
 SELECT r.saved_at FROM holder_status h
 JOIN governance_claims c ON c.item_key=%s AND c.item_id=%s AND c.operation_id=%s
   AND c.holder_id=%s AND c.holder_gen=%d
 JOIN governance_orders o ON o.item_key=c.item_key AND o.idempotency_key=c.item_key
   AND o.idempotency_key=%s AND o.item_key=%s AND o.item_id=%s AND o.operation_id=%s AND o.spec_sha256=%s
   AND o.submission_state=%s AND o.work_id=%s
 JOIN governance_results r ON r.operation_id=o.operation_id AND r.item_id=o.item_id AND r.work_id=o.work_id
   AND r.receipt_id=%s AND r.operation_id=%s AND r.item_id=%s AND r.work_id=%s
   AND r.result_id=%s AND r.digest=%s AND r.end_state=%s
 WHERE h.code=''
), saved AS (
 INSERT INTO governance_receipt_acks(aggregate_id,item_id,receipt_id,result_saved_at)
 SELECT %s,%s,%s,saved_at FROM exact_result
 ON CONFLICT (aggregate_id,item_id,receipt_id) DO NOTHING RETURNING 1
), outcome AS (
 SELECT CASE
   WHEN NOT EXISTS (SELECT 1 FROM locked_holder) THEN 'holder_lease_missing'
   WHEN (SELECT code FROM holder_status)<>'' THEN (SELECT code FROM holder_status)
   WHEN NOT EXISTS (SELECT 1 FROM exact_result) THEN 'missing_saved_record'
   ELSE '' END code
)
SELECT code FROM outcome`,
		q(namespace), q(holder), generation, q(holder), activeGeneration, a.ExpectedRevision, a.LeaseExpiresEpochS, b(attested), clock,
		q(itemKey), q(item), q(a.ClaimOperationID), q(a.ClaimHolderID), a.ClaimHolderGen,
		q(a.OrderID), q(itemKey), q(a.OrderItemID), q(a.OrderOperationID), q(a.OrderSpecSHA256), q(a.OrderSubmissionState), q(a.OrderWorkID),
		q(a.ResultReceiptID), q(a.ResultOperationID), q(a.ResultItemID), q(a.ResultWorkID), q(a.ResultID), q(a.ResultDigest), q(a.ResultEndState),
		q(aggregate), q(item), q(receipt))
	out, err := s.psql(ctx, sql)
	if err != nil {
		return err
	}
	switch out {
	case "":
		return nil
	case ErrHolderLeaseMissing.Error():
		return ErrHolderLeaseMissing
	case ErrHolderLeaseExpired.Error():
		return ErrHolderLeaseExpired
	case ErrHolderGenerationStale.Error():
		return ErrHolderGenerationStale
	case ErrHolderUnattested.Error():
		return ErrHolderUnattested
	case ErrMissingSavedRecord.Error():
		return ErrMissingSavedRecord
	default:
		return fmt.Errorf("unknown ACK authority state %q", out)
	}
}
func (s *Store) RecordResultSaveEvent(ctx context.Context, aggregate, item, receipt string) error {
	key := aggregate + "::" + item + "::" + receipt
	_, err := s.psql(ctx, `BEGIN; DO $save$ BEGIN PERFORM pg_advisory_xact_lock(hashtext(`+q(key)+`)); INSERT INTO governance_result_saves(aggregate_id,item_id,receipt_id) SELECT `+q(aggregate)+`,`+q(item)+`,`+q(receipt)+` WHERE NOT EXISTS (SELECT 1 FROM governance_result_saves WHERE aggregate_id=`+q(aggregate)+` AND item_id=`+q(item)+` AND receipt_id=`+q(receipt)+`); END $save$; COMMIT;`)
	return err
}
func (s *Store) AckCommittedAfterResult(ctx context.Context, aggregate, item, receipt string) (bool, error) {
	if receipt == "" {
		return false, errors.New("exact ACK receipt is required")
	}
	where := `a.aggregate_id=` + q(aggregate) + ` AND a.item_id=` + q(item) + ` AND a.receipt_id=` + q(receipt) + ` AND r.receipt_id=` + q(receipt)
	out, err := s.psql(ctx, `SELECT EXISTS(SELECT 1 FROM governance_receipt_acks a JOIN governance_results r ON r.item_id=a.item_id AND r.receipt_id=a.receipt_id WHERE `+where+` AND a.acked_at>=r.saved_at)`)
	return out == "t", err
}

// AckedResults returns exact durable ACK/result/order bindings. Callers use it
// to close recovery duties after a crash between ACK commit and duty close.
func (s *Store) AckedResults(ctx context.Context, aggregate string, itemKeys ...string) ([]UnackedResult, error) {
	conditions := []string{`a.aggregate_id=` + q(aggregate), `a.acked_at>=r.saved_at`}
	if len(itemKeys) != 0 {
		conditions = append(conditions, `o.item_key IN (`+quotedList(itemKeys)+`)`)
	}
	return s.resultOrderPages(ctx, `FROM governance_receipt_acks a JOIN governance_results r ON r.item_id=a.item_id AND r.receipt_id=a.receipt_id JOIN governance_orders o ON o.operation_id=r.operation_id AND o.item_id=r.item_id AND o.work_id=r.work_id`, conditions, "acked")
}

// UnackedResult binds a durable terminal result to the exact saved order whose
// operation, item and work produced it.
type UnackedResult struct {
	Result Result
	Order  Order
}

// UnackedResults returns only exact result/order pairs for which this aggregate
// has not committed the same receipt. A new receipt for an item is independent
// of an older ACK.
func (s *Store) UnackedResults(ctx context.Context, aggregate string, itemKeys ...string) ([]UnackedResult, error) {
	conditions := []string{`NOT EXISTS (SELECT 1 FROM governance_receipt_acks a WHERE a.aggregate_id=` + q(aggregate) + ` AND a.item_id=r.item_id AND a.receipt_id=r.receipt_id AND a.acked_at>=r.saved_at)`}
	if len(itemKeys) != 0 {
		conditions = append(conditions, `o.item_key IN (`+quotedList(itemKeys)+`)`)
	}
	return s.resultOrderPages(ctx, `FROM governance_results r JOIN governance_orders o ON o.operation_id=r.operation_id AND o.item_id=r.item_id AND o.work_id=r.work_id`, conditions, "unacked")
}

func (s *Store) resultOrderPages(ctx context.Context, from string, baseConditions []string, label string) ([]UnackedResult, error) {
	var rows []UnackedResult
	lastItem, lastReceipt := "", ""
	for limit := 32; ; {
		conditions := append([]string(nil), baseConditions...)
		if lastReceipt != "" {
			conditions = append(conditions, `(r.item_id,r.receipt_id)>(`+q(lastItem)+`,`+q(lastReceipt)+`)`)
		}
		query := `SELECT r.receipt_id,r.operation_id,r.item_id,r.work_id,r.result_id,r.digest,r.end_state,r.operation_state,r.proof_satisfied,r.event_id,r.expected_revision,o.idempotency_key,o.item_key,o.plan_digest,o.graph_revision,o.spec_sha256,o.resolved_base_digest,o.event_id,o.expected_revision,o.submission_state ` + from + ` WHERE ` + strings.Join(conditions, ` AND `) + ` ORDER BY r.item_id,r.receipt_id LIMIT ` + strconv.Itoa(limit)
		out, err := s.psql(ctx, query)
		if err != nil {
			if strings.Contains(err.Error(), "database result exceeds") && limit > 1 {
				limit /= 2
				continue
			}
			return nil, err
		}
		count := 0
		for _, line := range strings.Split(out, "\n") {
			if line == "" {
				continue
			}
			p := strings.Split(line, "\t")
			if len(p) != 20 {
				return nil, fmt.Errorf("bad %s result %q", label, line)
			}
			verified, e1 := strconv.ParseBool(p[8])
			rev, e2 := strconv.ParseInt(p[10], 10, 64)
			graph, e3 := strconv.ParseInt(p[14], 10, 64)
			orderRev, e4 := strconv.ParseInt(p[18], 10, 64)
			if e1 != nil || e2 != nil || e3 != nil || e4 != nil {
				return nil, fmt.Errorf("bad %s result %q", label, line)
			}
			rows = append(rows, UnackedResult{
				Result: Result{ReceiptID: p[0], OperationID: p[1], ItemID: p[2], WorkID: p[3], ResultID: p[4], Digest: p[5], EndState: p[6], OperationState: p[7], ProofSatisfied: verified, EventID: p[9], ExpectedRev: rev},
				Order:  Order{OperationID: p[1], ItemID: p[2], WorkID: p[3], IdempotencyKey: p[11], ItemKey: p[12], PlanDigest: p[13], GraphRevision: graph, SpecSHA256: p[15], ResolvedBaseDigest: p[16], EventID: p[17], ExpectedRev: orderRev, SubmissionState: p[19]},
			})
			lastItem, lastReceipt = p[2], p[0]
			count++
		}
		if count < limit {
			return rows, nil
		}
		limit = 32
	}
}

func quotedList(values []string) string {
	quoted := make([]string, 0, len(values))
	for _, value := range values {
		quoted = append(quoted, q(value))
	}
	return strings.Join(quoted, ",")
}

// Atomic projection transitions and duties.
type Duty struct {
	DutyID, OperationID, Kind, Owner, StableKey string
	AvailableAt                                 time.Time
}
type Transition struct {
	EventID, AggregateID, Decision, ContentDigest string
	Sequence, ExpectedRevision                    int64
	FactKey                                       string
	Fact                                          []byte
	NextDuty                                      *Duty
	Waiting                                       bool
}
type TransitionResult struct{ Replay bool }

func (s *Store) ApplyTransition(ctx context.Context, t Transition) (TransitionResult, error) {
	factVal := "NULL"
	if t.FactKey != "" {
		factVal = q(string(t.Fact)) + "::jsonb"
	}
	statements := `BEGIN; SELECT pg_advisory_xact_lock(hashtext(` + q(t.AggregateID) + `)); DO $do$ DECLARE n bigint; BEGIN SELECT revision INTO n FROM governance_aggregate_revisions WHERE aggregate_id=` + q(t.AggregateID) + `; IF COALESCE(n,0) <> ` + strconv.FormatInt(t.ExpectedRevision, 10) + ` THEN RAISE EXCEPTION 'governance_revision_conflict'; END IF; END $do$; INSERT INTO governance_transitions(event_id,aggregate_id,expected_revision,decision,content_digest,sequence,waiting) VALUES (` + q(t.EventID) + `,` + q(t.AggregateID) + `,` + strconv.FormatInt(t.ExpectedRevision, 10) + `,` + q(t.Decision) + `,` + q(t.ContentDigest) + `,` + strconv.FormatInt(t.Sequence, 10) + `,` + b(t.Waiting) + `) ON CONFLICT DO NOTHING;`
	statements += fmt.Sprintf(` INSERT INTO governance_aggregate_revisions(aggregate_id,revision) VALUES (%s,%d) ON CONFLICT (aggregate_id) DO UPDATE SET revision=EXCLUDED.revision WHERE governance_aggregate_revisions.revision=EXCLUDED.revision-1;`, q(t.AggregateID), t.ExpectedRevision+1)
	if t.FactKey != "" {
		statements += fmt.Sprintf(` INSERT INTO governance_facts(aggregate_id,fact_key,fact) VALUES (%s,%s,%s) ON CONFLICT(aggregate_id,fact_key) DO NOTHING;`, q(t.AggregateID), q(t.FactKey), factVal)
	}
	if t.NextDuty != nil {
		statements += fmt.Sprintf(` INSERT INTO governance_duties(duty_id,aggregate_id,operation_id,kind,available_at,owner,stable_key) VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(duty_id) DO NOTHING;`, q(t.NextDuty.DutyID), q(t.AggregateID), q(t.NextDuty.OperationID), q(t.NextDuty.Kind), q(t.NextDuty.AvailableAt.Format(time.RFC3339Nano)), q(t.NextDuty.Owner), q(t.NextDuty.StableKey))
	}
	statements += `COMMIT;`
	// Replays must be accepted before stale revision checks. Read the durable event first.
	out, _ := s.psql(ctx, `SELECT aggregate_id,expected_revision FROM governance_transitions WHERE event_id=`+q(t.EventID))
	if out != "" {
		return TransitionResult{Replay: true}, nil
	}
	if _, err := s.psql(ctx, statements); err != nil {
		if strings.Contains(err.Error(), "governance_revision_conflict") {
			return TransitionResult{}, ErrRevisionConflict
		}
		return TransitionResult{}, err
	}
	return TransitionResult{}, nil
}
func (s *Store) ReadProjection(ctx context.Context, aggregate string) (map[string][]byte, []Duty, error) {
	facts := map[string][]byte{}
	fo, err := s.psql(ctx, `SELECT fact_key,fact::text FROM governance_facts WHERE aggregate_id=`+q(aggregate))
	if err != nil {
		return nil, nil, err
	}
	for _, line := range strings.Split(fo, "\n") {
		if line == "" {
			continue
		}
		p := strings.SplitN(line, "\t", 2)
		facts[p[0]] = []byte(p[1])
	}
	do, err := s.psql(ctx, `SELECT duty_id,operation_id,kind,to_char(available_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"') FROM governance_duties WHERE aggregate_id=`+q(aggregate)+` AND NOT closed ORDER BY duty_id`)
	if err != nil {
		return nil, nil, err
	}
	var ds []Duty
	for _, line := range strings.Split(do, "\n") {
		if line == "" {
			continue
		}
		p := strings.Split(line, "\t")
		if len(p) != 4 {
			return nil, nil, fmt.Errorf("bad saved duty %q", line)
		}
		tm, err := time.Parse(time.RFC3339Nano, p[3])
		if err != nil {
			return nil, nil, fmt.Errorf("bad saved duty available_at %q: %w", p[3], err)
		}
		ds = append(ds, Duty{DutyID: p[0], OperationID: p[1], Kind: p[2], AvailableAt: tm})
	}
	return facts, ds, nil
}
func (s *Store) SaveVisibleDuty(ctx context.Context, aggregate string, d Duty) error {
	_, err := s.psql(ctx, fmt.Sprintf(`INSERT INTO governance_duties(duty_id,aggregate_id,operation_id,kind,available_at,owner,stable_key,closed) VALUES (%s,%s,%s,%s,%s,%s,%s,false) ON CONFLICT(duty_id) DO UPDATE SET aggregate_id=EXCLUDED.aggregate_id,operation_id=EXCLUDED.operation_id,kind=EXCLUDED.kind,available_at=EXCLUDED.available_at,owner=EXCLUDED.owner,stable_key=EXCLUDED.stable_key,closed=false`, q(d.DutyID), q(aggregate), q(d.OperationID), q(d.Kind), q(d.AvailableAt.Format(time.RFC3339Nano)), q(d.Owner), q(d.StableKey)))
	return err
}

func (s *Store) CloseDutyForStableKey(ctx context.Context, aggregate, stableKey string) error {
	_, err := s.psql(ctx, `UPDATE governance_duties SET closed=true WHERE aggregate_id=`+q(aggregate)+` AND stable_key=`+q(stableKey)+` AND NOT closed`)
	return err
}

func (s *Store) CloseDuty(ctx context.Context, id string) error {
	_, err := s.psql(ctx, `UPDATE governance_duties SET closed=true WHERE duty_id=`+q(id))
	return err
}

func (s *Store) RescheduleDuty(ctx context.Context, id string, availableAt time.Time) error {
	_, err := s.psql(ctx, `UPDATE governance_duties SET available_at=`+q(availableAt.Format(time.RFC3339Nano))+`,closed=false WHERE duty_id=`+q(id))
	return err
}

// UpdateDuty atomically makes one open duty represent the exact aggregate.
// The transaction lock is on the aggregate, so changing kind does not require
// guessing an event revision and cannot create multiple open duties.
func (s *Store) UpdateDuty(ctx context.Context, aggregate string, d Duty) (Duty, error) {
	if aggregate == "" || d.DutyID == "" || d.OperationID == "" || d.Kind == "" || d.Owner == "" {
		return Duty{}, errors.New("duty identity is incomplete")
	}
	available := d.AvailableAt.UTC().Format(time.RFC3339Nano)
	statements := `BEGIN; DO $duty$ BEGIN PERFORM pg_advisory_xact_lock(hashtext(` + q(aggregate) + `)); UPDATE governance_duties SET closed=true WHERE aggregate_id=` + q(aggregate) + `; END $duty$; `
	statements += fmt.Sprintf(`INSERT INTO governance_duties(duty_id,aggregate_id,operation_id,kind,available_at,owner,stable_key,closed) VALUES (%s,%s,%s,%s,%s,%s,%s,false) ON CONFLICT(duty_id) DO UPDATE SET aggregate_id=EXCLUDED.aggregate_id,operation_id=EXCLUDED.operation_id,kind=EXCLUDED.kind,available_at=EXCLUDED.available_at,owner=EXCLUDED.owner,stable_key=EXCLUDED.stable_key,closed=false;`, q(d.DutyID), q(aggregate), q(d.OperationID), q(d.Kind), q(available), q(d.Owner), q(d.StableKey))
	statements += ` SELECT duty_id,operation_id,kind,to_char(available_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),owner,stable_key FROM governance_duties WHERE duty_id=` + q(d.DutyID) + `; COMMIT;`
	out, err := s.psql(ctx, statements)
	if err != nil {
		return Duty{}, err
	}
	p := strings.Split(out, "\t")
	if len(p) != 6 {
		return Duty{}, fmt.Errorf("bad updated duty %q", out)
	}
	at, err := time.Parse(time.RFC3339Nano, p[3])
	if err != nil {
		return Duty{}, fmt.Errorf("bad updated duty time %q: %w", p[3], err)
	}
	return Duty{DutyID: p[0], OperationID: p[1], Kind: p[2], AvailableAt: at, Owner: p[4], StableKey: p[5]}, nil
}

// ResultRecoveryDutyKinds is the fixed half of the closed result-recovery
// family. Typed ACK failures use result_ack_<code>.
var resultRecoveryDutyKinds = [...]string{
	"result_source_unknown", "result_source_mismatch", "reconcile_result", "result_event_blocked",
	"result_failed", "result_cancelled", "result_indeterminate",
	// Duties written before the result_ack_<code> namespace are a finite legacy
	// migration set. Do not add wildcard policy kinds here.
	"holder_lease_missing", "holder_lease_expired", "holder_generation_stale", "holder_unattested",
	"missing_saved_record", "receipt_binding_mismatch",
}

var recoveryCodePattern = regexp.MustCompile(`^[a-z][a-z0-9_]{0,62}$`)

func ResultRecoveryDutyKinds() []string {
	out := make([]string, len(resultRecoveryDutyKinds))
	copy(out, resultRecoveryDutyKinds[:])
	return out
}

func ResultAckRecoveryDutyKind(code string) (string, error) {
	if !recoveryCodePattern.MatchString(code) {
		return "", errors.New("ACK recovery code is not a typed identifier")
	}
	return "result_ack_" + code, nil
}

func IsResultRecoveryDutyKind(kind string) bool {
	for _, fixed := range resultRecoveryDutyKinds {
		if kind == fixed {
			return true
		}
	}
	return strings.HasPrefix(kind, "result_ack_") && recoveryCodePattern.MatchString(strings.TrimPrefix(kind, "result_ack_"))
}

func resultRecoveryKindPredicate() string {
	return `(kind IN (` + quotedList(ResultRecoveryDutyKinds()) + `) OR (left(kind,11)='result_ack_' AND substring(kind FROM 12) ~ '^[a-z][a-z0-9_]{0,62}$'))`
}

// OpenResultDuties matches only exact item, receipt, or outcome stable keys for
// this initiative's saved results. It never treats another receipt as collateral.
func (s *Store) OpenResultDuties(ctx context.Context, itemKeys ...string) (bool, error) {
	if len(itemKeys) == 0 {
		return false, nil
	}
	where := `o.item_key IN (` + quotedList(itemKeys) + `)`
	out, err := s.psql(ctx, `WITH exact_saved AS (
 SELECT o.item_key stable_key,o.operation_id operation_id,
        regexp_replace(o.item_key,'::item::[^:]+$','')||'::run-duty::'||o.item_key aggregate_id
 FROM governance_orders o WHERE `+where+`
 UNION ALL
 SELECT o.item_key||'::'||r.receipt_id,o.operation_id,
        regexp_replace(o.item_key,'::item::[^:]+$','')||'::run-duty::'||o.item_key||'::'||r.receipt_id
 FROM governance_results r JOIN governance_orders o ON o.operation_id=r.operation_id AND o.item_id=r.item_id AND o.work_id=r.work_id WHERE `+where+`
 UNION ALL
 SELECT o.item_key||'::'||r.operation_id||'::'||r.end_state||'::'||r.result_id||'::'||r.receipt_id,o.operation_id,
        regexp_replace(o.item_key,'::item::[^:]+$','')||'::run-duty::'||o.item_key||'::'||r.operation_id||'::'||r.end_state||'::'||r.result_id||'::'||r.receipt_id
 FROM governance_results r JOIN governance_orders o ON o.operation_id=r.operation_id AND o.item_id=r.item_id AND o.work_id=r.work_id WHERE `+where+`
) SELECT EXISTS(
 SELECT 1 FROM governance_duties d JOIN exact_saved s
 ON d.operation_id=s.operation_id AND d.stable_key=s.stable_key AND (d.aggregate_id=s.aggregate_id OR (NOT (s.stable_key ~ '::item::[0-9a-f]{64}((::.*)?)$') AND right(d.aggregate_id,length('::run-duty::'||s.stable_key))='::run-duty::'||s.stable_key))
 WHERE NOT d.closed AND `+resultRecoveryKindPredicate()+`)`)
	return out == "t", err
}

// CloseResultRecoveryDuties closes only exact supplied stable keys. It is safe
// to retry after a crash between ACK commit and recovery-duty close.
func (s *Store) CloseResultRecoveryDuties(ctx context.Context, aggregate, stableKey string) error {
	if aggregate == "" || stableKey == "" || !strings.HasSuffix(aggregate, "::run-duty::"+stableKey) {
		return errors.New("exact result duty close identity is incomplete")
	}
	_, err := s.psql(ctx, `WITH exact_saved AS (
 SELECT o.item_key,o.operation_id FROM governance_orders o WHERE (`+q(aggregate)+`=regexp_replace(o.item_key,'::item::[^:]+$','')||'::run-duty::'||o.item_key OR NOT (o.item_key ~ '::item::[0-9a-f]{64}$')) AND o.item_key=`+q(stableKey)+`
 UNION ALL
 SELECT o.item_key,o.operation_id FROM governance_results r JOIN governance_orders o ON o.operation_id=r.operation_id AND o.item_id=r.item_id AND o.work_id=r.work_id
 WHERE (`+q(aggregate)+`=regexp_replace(o.item_key,'::item::[^:]+$','')||'::run-duty::'||o.item_key||'::'||r.receipt_id OR NOT (o.item_key ~ '::item::[0-9a-f]{64}$')) AND o.item_key||'::'||r.receipt_id=`+q(stableKey)+`
 ) UPDATE governance_duties d SET closed=true WHERE d.aggregate_id=`+q(aggregate)+` AND d.stable_key=`+q(stableKey)+` AND NOT d.closed AND `+resultRecoveryKindPredicate()+`
 AND EXISTS (SELECT 1 FROM exact_saved s WHERE d.operation_id=s.operation_id)`)
	return err
}

// Event is the exact typed output crossing from the compiled kernel to the journal.  The
// answer is deliberately opaque: the journal stores the kernel answer but never invents one.
type Event struct {
	EventID, InitiativeID, Source, ContentDigest, Kind, ItemID, Scope, Answer string
	Decision, ErrorCode                                                       string
	MandateID, HolderID, PreviousHolderID                                     string
	GrantVersion, HolderGeneration, PreviousHolderGeneration                  int64
	Sequence, LastApplied, NextSequence                                       int64
}

type EventTransition struct {
	Event                            Event
	ExpectedLastApplied, LastApplied int64
	NextSequence                     int64
	Decision, ErrorCode              string
	AppliedEvents, WaitingEvents     []Event
	NextDuty                         *Duty
}

type EventTransitionResult struct {
	Replay                    bool
	LastApplied, NextSequence int64
	StoredAnswer              string
}

func upsertStreamEvent(key string, event Event, state, decision, errorCode string, lastApplied, nextSequence int64) string {
	return fmt.Sprintf(`INSERT INTO governance_stream_events(stream_key,sequence,event_id,content_digest,kind,item_id,event_scope,mandate_id,grant_version,holder_id,holder_generation,previous_holder_id,previous_holder_generation,stored_answer,state,decision,error_code,last_applied,next_sequence) VALUES (%s,%d,%s,%s,%s,%s,%s,%s,%d,%s,%d,%s,%d,%s,%s,%s,%s,%d,%d) ON CONFLICT(stream_key,sequence) DO UPDATE SET event_id=EXCLUDED.event_id,kind=EXCLUDED.kind,item_id=EXCLUDED.item_id,event_scope=EXCLUDED.event_scope,mandate_id=EXCLUDED.mandate_id,grant_version=EXCLUDED.grant_version,holder_id=EXCLUDED.holder_id,holder_generation=EXCLUDED.holder_generation,previous_holder_id=EXCLUDED.previous_holder_id,previous_holder_generation=EXCLUDED.previous_holder_generation,stored_answer=EXCLUDED.stored_answer,state=EXCLUDED.state,decision=EXCLUDED.decision,error_code=EXCLUDED.error_code,last_applied=EXCLUDED.last_applied,next_sequence=EXCLUDED.next_sequence WHERE governance_stream_events.event_id=EXCLUDED.event_id AND governance_stream_events.content_digest=EXCLUDED.content_digest AND governance_stream_events.kind=EXCLUDED.kind AND governance_stream_events.item_id=EXCLUDED.item_id AND governance_stream_events.event_scope=EXCLUDED.event_scope; IF NOT EXISTS (SELECT 1 FROM governance_stream_events WHERE stream_key=%s AND sequence=%d AND event_id=%s AND content_digest=%s AND kind=%s AND item_id=%s AND event_scope=%s AND mandate_id=%s AND grant_version=%d AND holder_id=%s AND holder_generation=%d AND previous_holder_id=%s AND previous_holder_generation=%d AND stored_answer=%s) THEN RAISE EXCEPTION 'governance_event_conflict'; END IF;`, q(key), event.Sequence, q(event.EventID), q(event.ContentDigest), q(event.Kind), q(event.ItemID), q(event.Scope), q(event.MandateID), event.GrantVersion, q(event.HolderID), event.HolderGeneration, q(event.PreviousHolderID), event.PreviousHolderGeneration, q(event.Answer), q(state), q(decision), q(errorCode), lastApplied, nextSequence, q(key), event.Sequence, q(event.EventID), q(event.ContentDigest), q(event.Kind), q(event.ItemID), q(event.Scope), q(event.MandateID), event.GrantVersion, q(event.HolderID), event.HolderGeneration, q(event.PreviousHolderID), event.PreviousHolderGeneration, q(event.Answer))
}

func parseEventRow(initiativeID, source, out string) (Event, error) {
	parts := strings.Split(out, "\t")
	if len(parts) != 18 {
		return Event{}, fmt.Errorf("bad event row %q", out)
	}
	sequence, e1 := strconv.ParseInt(parts[1], 10, 64)
	grant, e2 := strconv.ParseInt(parts[7], 10, 64)
	holderGen, e3 := strconv.ParseInt(parts[9], 10, 64)
	previousGen, e4 := strconv.ParseInt(parts[11], 10, 64)
	lastApplied, e5 := strconv.ParseInt(parts[16], 10, 64)
	nextSequence, e6 := strconv.ParseInt(parts[17], 10, 64)
	if e1 != nil || e2 != nil || e3 != nil || e4 != nil || e5 != nil || e6 != nil {
		return Event{}, fmt.Errorf("bad event row %q", out)
	}
	return Event{EventID: parts[0], InitiativeID: initiativeID, Source: source, Sequence: sequence,
		ContentDigest: parts[2], Kind: parts[3], ItemID: parts[4], Scope: parts[5], MandateID: parts[6], GrantVersion: grant,
		HolderID: parts[8], HolderGeneration: holderGen, PreviousHolderID: parts[10], PreviousHolderGeneration: previousGen,
		Answer: parts[12], Decision: parts[14], ErrorCode: parts[15], LastApplied: lastApplied, NextSequence: nextSequence}, nil
}

// ErrEventNotFound is intentionally distinct from a journal read failure.
var ErrEventNotFound = errors.New("event not found")

// ReadEvent performs the positive, exact replay read before policy is consulted.
func (s *Store) ReadEvent(ctx context.Context, initiativeID, source, eventID string) (Event, error) {
	if initiativeID == "" || source == "" || eventID == "" {
		return Event{}, errors.New("event replay identity is incomplete")
	}
	out, err := s.psql(ctx, `SELECT event_id,sequence,content_digest,kind,item_id,event_scope,mandate_id,grant_version,holder_id,holder_generation,previous_holder_id,previous_holder_generation,stored_answer,state,decision,error_code,last_applied,next_sequence FROM governance_stream_events WHERE stream_key=`+q(eventStreamKey(initiativeID, source))+` AND event_id=`+q(eventID))
	if err != nil {
		return Event{}, err
	}
	if out == "" {
		return Event{}, ErrEventNotFound
	}
	return parseEventRow(initiativeID, source, out)
}

// ApplyEventTransition atomically stores the per-stream cursor, exact content answer and all
// waiting/applied event rows. ExpectedLastApplied is checked only after a positive replay read.
func (s *Store) ApplyEventTransition(ctx context.Context, t EventTransition) (EventTransitionResult, error) {
	e := t.Event
	if e.EventID == "" || e.InitiativeID == "" || e.Source == "" || e.Sequence < 1 || e.ContentDigest == "" {
		return EventTransitionResult{}, errors.New("event stream identity is incomplete")
	}
	key := eventStreamKey(e.InitiativeID, e.Source)
	stored, err := s.ReadEvent(ctx, e.InitiativeID, e.Source, e.EventID)
	if err == nil {
		if stored.Sequence != e.Sequence || stored.ContentDigest != e.ContentDigest || stored.Kind != e.Kind || stored.ItemID != e.ItemID || stored.Scope != e.Scope || stored.Answer != e.Answer || stored.MandateID != e.MandateID || stored.GrantVersion != e.GrantVersion || stored.HolderID != e.HolderID || stored.HolderGeneration != e.HolderGeneration || stored.PreviousHolderID != e.PreviousHolderID || stored.PreviousHolderGeneration != e.PreviousHolderGeneration {
			return EventTransitionResult{}, ErrEventConflict
		}
		cursor, _, cursorErr := s.ReadEventStream(ctx, e.InitiativeID, e.Source)
		if cursorErr != nil {
			return EventTransitionResult{}, cursorErr
		}
		return EventTransitionResult{Replay: true, LastApplied: cursor, NextSequence: cursor + 1, StoredAnswer: stored.Answer}, nil
	}
	if !errors.Is(err, ErrEventNotFound) {
		return EventTransitionResult{}, err
	}

	statements := fmt.Sprintf(`BEGIN; SELECT pg_advisory_xact_lock(hashtext(%s)); DO $apply$ BEGIN IF EXISTS (SELECT 1 FROM governance_stream_events WHERE stream_key=%s AND event_id=%s) THEN IF NOT EXISTS (SELECT 1 FROM governance_stream_events WHERE stream_key=%s AND event_id=%s AND sequence=%d AND content_digest=%s AND kind=%s AND item_id=%s AND event_scope=%s AND mandate_id=%s AND grant_version=%d AND holder_id=%s AND holder_generation=%d AND previous_holder_id=%s AND previous_holder_generation=%d AND stored_answer=%s) THEN RAISE EXCEPTION 'governance_event_conflict'; END IF; RAISE EXCEPTION 'governance_event_replay'; END IF; INSERT INTO governance_event_streams(stream_key,initiative_id,source,last_applied) VALUES (%s,%s,%s,%d) ON CONFLICT(stream_key) DO NOTHING; IF (SELECT last_applied FROM governance_event_streams WHERE stream_key=%s) <> %d THEN RAISE EXCEPTION 'governance_revision_conflict'; END IF;`,
		q(key), q(key), q(e.EventID), q(key), q(e.EventID), e.Sequence, q(e.ContentDigest), q(e.Kind), q(e.ItemID), q(e.Scope), q(e.MandateID), e.GrantVersion, q(e.HolderID), e.HolderGeneration, q(e.PreviousHolderID), e.PreviousHolderGeneration, q(e.Answer),
		q(key), q(e.InitiativeID), q(e.Source), t.ExpectedLastApplied, q(key), t.ExpectedLastApplied)
	for _, applied := range t.AppliedEvents {
		statements += upsertStreamEvent(key, applied, "applied", "applied", "", t.LastApplied, t.NextSequence)
	}
	for _, waiting := range t.WaitingEvents {
		if waiting.EventID == e.EventID {
			statements += upsertStreamEvent(key, waiting, "waiting", t.Decision, t.ErrorCode, t.LastApplied, t.NextSequence)
		} else {
			statements += upsertStreamEvent(key, waiting, "waiting", "waiting", "event_gap", t.LastApplied, t.NextSequence)
		}
	}
	if t.Decision == "refused" {
		statements += upsertStreamEvent(key, e, "refused", "refused", t.ErrorCode, t.LastApplied, t.NextSequence)
	}
	statements += fmt.Sprintf(`UPDATE governance_event_streams SET last_applied=%d WHERE stream_key=%s;`, t.LastApplied, q(key))
	if t.NextDuty != nil {
		statements += fmt.Sprintf(`INSERT INTO governance_duties(duty_id,aggregate_id,operation_id,kind,available_at,owner,stable_key) VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(duty_id) DO NOTHING;`, q(t.NextDuty.DutyID), q(e.InitiativeID), q(t.NextDuty.OperationID), q(t.NextDuty.Kind), q(t.NextDuty.AvailableAt.Format(time.RFC3339Nano)), q(t.NextDuty.Owner), q(t.NextDuty.StableKey))
	}
	statements += `END $apply$; COMMIT;`
	if _, err := s.psql(ctx, statements); err != nil {
		switch {
		case strings.Contains(err.Error(), "governance_event_replay"):
			stored, readErr := s.ReadEvent(ctx, e.InitiativeID, e.Source, e.EventID)
			if readErr != nil {
				return EventTransitionResult{}, readErr
			}
			cursor, _, cursorErr := s.ReadEventStream(ctx, e.InitiativeID, e.Source)
			if cursorErr != nil {
				return EventTransitionResult{}, cursorErr
			}
			return EventTransitionResult{Replay: true, LastApplied: cursor, NextSequence: cursor + 1, StoredAnswer: stored.Answer}, nil
		case strings.Contains(err.Error(), "governance_revision_conflict"):
			return EventTransitionResult{}, ErrRevisionConflict
		case strings.Contains(err.Error(), "governance_event_conflict"):
			return EventTransitionResult{}, ErrEventConflict
		default:
			return EventTransitionResult{}, err
		}
	}
	return EventTransitionResult{LastApplied: t.LastApplied, NextSequence: t.NextSequence, StoredAnswer: e.Answer}, nil
}

func (s *Store) ReadEventStream(ctx context.Context, initiativeID, source string) (int64, []Event, error) {
	if initiativeID == "" || source == "" {
		return 0, nil, errors.New("event stream identity is incomplete")
	}
	key := eventStreamKey(initiativeID, source)
	cursor, err := s.psql(ctx, `SELECT COALESCE((SELECT last_applied FROM governance_event_streams WHERE stream_key=`+q(key)+`),0)`)
	if err != nil {
		return 0, nil, err
	}
	last, err := strconv.ParseInt(cursor, 10, 64)
	if err != nil {
		return 0, nil, fmt.Errorf("bad event cursor %q", cursor)
	}
	out, err := s.psql(ctx, `SELECT event_id,sequence,content_digest,kind,item_id,event_scope,mandate_id,grant_version,holder_id,holder_generation,previous_holder_id,previous_holder_generation,stored_answer,state,decision,error_code,last_applied,next_sequence FROM governance_stream_events WHERE stream_key=`+q(key)+` AND state='waiting' ORDER BY sequence`)
	if err != nil {
		return 0, nil, err
	}
	var waiting []Event
	for _, line := range strings.Split(out, "\n") {
		if line == "" {
			continue
		}
		event, err := parseEventRow(initiativeID, source, line)
		if err != nil {
			return 0, nil, err
		}
		waiting = append(waiting, event)
	}
	return last, waiting, nil
}

// ReadAppliedEvents returns durable effects in commit order for service restart hydration.
func (s *Store) ReadAppliedEvents(ctx context.Context, initiativeID string) ([]Event, error) {
	if initiativeID == "" {
		return nil, errors.New("initiative identity is incomplete")
	}
	out, err := s.psql(ctx, `SELECT stream.source,event.event_id,event.sequence,event.content_digest,event.kind,event.item_id,event.event_scope,event.mandate_id,event.grant_version,event.holder_id,event.holder_generation,event.previous_holder_id,event.previous_holder_generation,event.stored_answer,event.state,event.decision,event.error_code,event.last_applied,event.next_sequence FROM governance_stream_events event JOIN governance_event_streams stream USING(stream_key) WHERE stream.initiative_id=`+q(initiativeID)+` AND event.state='applied' ORDER BY stream.source,event.sequence,event.event_id`)
	if err != nil {
		return nil, err
	}
	var applied []Event
	for _, line := range strings.Split(out, "\n") {
		if line == "" {
			continue
		}
		parts := strings.SplitN(line, "\t", 2)
		if len(parts) != 2 {
			return nil, fmt.Errorf("bad applied event %q", line)
		}
		event, err := parseEventRow(initiativeID, parts[0], parts[1])
		if err != nil {
			return nil, err
		}
		applied = append(applied, event)
	}
	return applied, nil
}

// OperationFailure is the complete typed operation/failure pair owned by one revision.
type OperationFailure struct {
	EventID, StreamKey, OperationAssignment, OperationItem, ItemRevision, Role string
	RunningNumber, ExpectedRevision                                            int64
	Cause, CheckOrRule, FailingTarget, EvidenceDigest                          string
}

type OperationFailureResult struct{ Replay bool }

func (s *Store) SaveOperationFailure(ctx context.Context, f OperationFailure) (OperationFailureResult, error) {
	if f.EventID == "" || f.StreamKey == "" || f.RunningNumber < 1 {
		return OperationFailureResult{}, errors.New("operation failure identity is incomplete")
	}
	prior, err := s.psql(ctx, `SELECT EXISTS(SELECT 1 FROM governance_operations WHERE event_id=`+q(f.EventID)+`)`)
	if err != nil {
		return OperationFailureResult{}, err
	}
	statements := fmt.Sprintf(`BEGIN; SELECT pg_advisory_xact_lock(hashtext(%s)); DO $save$ DECLARE n bigint; BEGIN IF EXISTS (SELECT 1 FROM governance_operations WHERE event_id=%s) THEN IF NOT EXISTS (SELECT 1 FROM governance_operations o JOIN governance_operation_failures f USING(event_id) WHERE o.event_id=%s AND o.stream_key=%s AND o.expected_revision=%d AND o.operation_assignment=%s AND o.operation_item=%s AND o.item_revision=%s AND o.role=%s AND o.running_number=%d AND f.cause=%s AND f.check_or_rule=%s AND f.failing_target=%s AND f.evidence_digest=%s) THEN RAISE EXCEPTION 'governance_operation_failure_conflict'; END IF; RETURN; END IF; INSERT INTO governance_operation_failure_streams(stream_key,revision) VALUES (%s,0) ON CONFLICT DO NOTHING; SELECT revision INTO n FROM governance_operation_failure_streams WHERE stream_key=%s; IF n <> %d THEN RAISE EXCEPTION 'governance_revision_conflict'; END IF; INSERT INTO governance_operations(event_id,stream_key,expected_revision,operation_assignment,operation_item,item_revision,role,running_number) VALUES (%s,%s,%d,%s,%s,%s,%s,%d); INSERT INTO governance_operation_failures(event_id,cause,check_or_rule,failing_target,evidence_digest) VALUES (%s,%s,%s,%s,%s); UPDATE governance_operation_failure_streams SET revision=revision+1 WHERE stream_key=%s; END $save$; COMMIT;`,
		q(f.StreamKey), q(f.EventID), q(f.EventID), q(f.StreamKey), f.ExpectedRevision,
		q(f.OperationAssignment), q(f.OperationItem), q(f.ItemRevision), q(f.Role), f.RunningNumber,
		q(f.Cause), q(f.CheckOrRule), q(f.FailingTarget), q(f.EvidenceDigest),
		q(f.StreamKey), q(f.StreamKey), f.ExpectedRevision,
		q(f.EventID), q(f.StreamKey), f.ExpectedRevision, q(f.OperationAssignment), q(f.OperationItem), q(f.ItemRevision), q(f.Role), f.RunningNumber,
		q(f.EventID), q(f.Cause), q(f.CheckOrRule), q(f.FailingTarget), q(f.EvidenceDigest), q(f.StreamKey))
	if _, err := s.psql(ctx, statements); err != nil {
		switch {
		case strings.Contains(err.Error(), "governance_revision_conflict"):
			return OperationFailureResult{}, ErrRevisionConflict
		case strings.Contains(err.Error(), "governance_operation_failure_conflict"):
			return OperationFailureResult{}, ErrOperationFailureConflict
		default:
			return OperationFailureResult{}, err
		}
	}
	return OperationFailureResult{Replay: prior == "t"}, nil // Both rows committed or neither did.
}

func (s *Store) OperationFailures(ctx context.Context, assignment, item, revision, role string) ([]OperationFailure, error) {
	out, err := s.psql(ctx, `SELECT o.event_id,o.stream_key,o.expected_revision,o.operation_assignment,o.operation_item,o.item_revision,o.role,o.running_number,f.cause,f.check_or_rule,f.failing_target,f.evidence_digest FROM governance_operations o JOIN governance_operation_failures f USING(event_id) WHERE o.operation_assignment=`+q(assignment)+` AND o.operation_item=`+q(item)+` AND o.item_revision=`+q(revision)+` AND o.role=`+q(role)+` ORDER BY o.expected_revision,o.event_id`)
	if err != nil {
		return nil, err
	}
	var failures []OperationFailure
	for _, line := range strings.Split(out, "\n") {
		if line == "" {
			continue
		}
		p := strings.Split(line, "\t")
		if len(p) != 12 {
			return nil, fmt.Errorf("bad saved operation failure %q", line)
		}
		rev, e1 := strconv.ParseInt(p[2], 10, 64)
		running, e2 := strconv.ParseInt(p[7], 10, 64)
		if e1 != nil || e2 != nil {
			return nil, fmt.Errorf("bad saved operation failure %q", line)
		}
		failures = append(failures, OperationFailure{EventID: p[0], StreamKey: p[1], ExpectedRevision: rev, OperationAssignment: p[3], OperationItem: p[4], ItemRevision: p[5], Role: p[6], RunningNumber: running, Cause: p[8], CheckOrRule: p[9], FailingTarget: p[10], EvidenceDigest: p[11]})
	}
	return failures, nil
}

func (s *Store) LatestEventSequence(ctx context.Context, initiativeID string) (int64, error) {
	if initiativeID == "" {
		return 0, errors.New("initiative identity is incomplete")
	}
	out, err := s.psql(ctx, `SELECT COALESCE(MAX(sequence),0) FROM governance_stream_events event JOIN governance_event_streams stream USING(stream_key) WHERE stream.initiative_id=`+q(initiativeID))
	if err != nil {
		return 0, err
	}
	return strconv.ParseInt(out, 10, 64)
}

func (s *Store) CountOperationFailureRecords(ctx context.Context, stream string) (int, error) {
	out, err := s.psql(ctx, `SELECT (SELECT count(*) FROM governance_operations WHERE stream_key=`+q(stream)+`) + (SELECT count(*) FROM governance_operation_failures f JOIN governance_operations o USING(event_id) WHERE o.stream_key=`+q(stream)+`)`)
	if err != nil {
		return 0, err
	}
	return strconv.Atoi(out)
}
