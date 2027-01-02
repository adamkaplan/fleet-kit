BEGIN;
CREATE TABLE IF NOT EXISTS governance_approvals (
  approval_key text PRIMARY KEY, principal_id text NOT NULL, approver_id text NOT NULL,
  assessor_id text NOT NULL, plan_digest text NOT NULL, expires_epoch_s bigint NOT NULL,
  grant_version bigint NOT NULL, revoked boolean NOT NULL
);
CREATE TABLE IF NOT EXISTS governance_holder_state (
  namespace text PRIMARY KEY,
  holder_id text NOT NULL, generation bigint NOT NULL,
  attested boolean NOT NULL, lease_expires_epoch_s bigint NOT NULL,
  active_holder_id text NOT NULL, active_generation bigint NOT NULL,
  expected_revision bigint NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS governance_mandates (
  mandate_id text PRIMARY KEY, grant_version bigint NOT NULL, mandate jsonb NOT NULL,
  saved_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS governance_claims (
  item_key text PRIMARY KEY, item_id text NOT NULL, plan_digest text NOT NULL,
  graph_revision bigint NOT NULL, holder_id text NOT NULL, holder_gen bigint NOT NULL,
  operation_id text NOT NULL, resolved_base text NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS governance_orders (
  idempotency_key text PRIMARY KEY, operation_id text NOT NULL, item_id text NOT NULL,
  item_key text NOT NULL, plan_digest text NOT NULL, graph_revision bigint NOT NULL,
  spec_sha256 text NOT NULL, resolved_base_digest text NOT NULL, event_id text NOT NULL,
  expected_revision bigint NOT NULL, submission_state text NOT NULL DEFAULT 'saved',
  work_id text NOT NULL DEFAULT '', created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS governance_results (
  receipt_id text PRIMARY KEY, operation_id text NOT NULL, item_id text NOT NULL,
  work_id text NOT NULL, result_id text NOT NULL, digest text NOT NULL,
  end_state text NOT NULL, operation_state text NOT NULL DEFAULT '', proof_satisfied boolean NOT NULL, event_id text NOT NULL,
  expected_revision bigint NOT NULL, save_count bigint NOT NULL DEFAULT 1,
  saved_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE governance_results ADD COLUMN IF NOT EXISTS operation_state text NOT NULL DEFAULT '';
CREATE TABLE IF NOT EXISTS governance_aggregate_revisions (
  aggregate_id text PRIMARY KEY, revision bigint NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS governance_transitions (
  event_id text PRIMARY KEY, aggregate_id text NOT NULL,
  expected_revision bigint NOT NULL, decision text NOT NULL DEFAULT '',
  content_digest text NOT NULL DEFAULT '', sequence bigint NOT NULL DEFAULT 0,
  waiting boolean NOT NULL DEFAULT false, committed_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS governance_facts (
  aggregate_id text NOT NULL, fact_key text NOT NULL, fact jsonb NOT NULL,
  PRIMARY KEY (aggregate_id, fact_key)
);
CREATE TABLE IF NOT EXISTS governance_duties (
  duty_id text PRIMARY KEY, aggregate_id text NOT NULL, operation_id text NOT NULL,
  kind text NOT NULL, available_at timestamptz NOT NULL, owner text NOT NULL DEFAULT '',
  stable_key text NOT NULL DEFAULT '', wake_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  closed boolean NOT NULL DEFAULT false
);
CREATE TABLE IF NOT EXISTS governance_receipt_acks (
  aggregate_id text NOT NULL, item_id text NOT NULL, receipt_id text NOT NULL,
  result_saved_at timestamptz NOT NULL, acked_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (aggregate_id, item_id, receipt_id)
);
CREATE TABLE IF NOT EXISTS governance_result_saves (
  id bigserial PRIMARY KEY, aggregate_id text NOT NULL, item_id text NOT NULL,
  receipt_id text NOT NULL, saved_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

-- Caretaker state is written by the trusted ingestion/supervisor paths and
-- consumed as exact JSON facts. The Lean kernel remains the only policy owner.
CREATE TABLE IF NOT EXISTS governance_caretaker_permissions (
  permission_id text PRIMARY KEY, record jsonb NOT NULL,
  saved_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS governance_caretaker_leases (
  scope_key text PRIMARY KEY, record jsonb NOT NULL,
  saved_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS governance_caretaker_services (
  service_id text PRIMARY KEY, record jsonb NOT NULL,
  saved_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS governance_caretaker_runtimes (
  registration_id text PRIMARY KEY, request_key text NOT NULL, scope_key text NOT NULL,
  content_digest text NOT NULL, saved_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (request_key, scope_key, content_digest)
);
CREATE TABLE IF NOT EXISTS governance_caretaker_registry (
  registry_key text PRIMARY KEY, request_key text NOT NULL, registration_id text NOT NULL UNIQUE REFERENCES governance_caretaker_runtimes(registration_id),
  record jsonb NOT NULL, saved_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS governance_caretaker_replacements (
  registry_key text PRIMARY KEY, request_key text NOT NULL, registration_id text NOT NULL UNIQUE REFERENCES governance_caretaker_runtimes(registration_id),
  record jsonb NOT NULL, saved_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS governance_caretaker_retirements (
  registration_id text PRIMARY KEY REFERENCES governance_caretaker_runtimes(registration_id),
  saved_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS governance_caretaker_progress (
  progress_key text PRIMARY KEY, request_key text NOT NULL, record jsonb NOT NULL,
  saved_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

-- Step-2 Rule B.  The stream key is deliberately the exact initiative plus source, so one
-- stopped stream cannot freeze unrelated event sources in the same initiative.
CREATE TABLE IF NOT EXISTS governance_event_streams (
  stream_key text PRIMARY KEY,
  initiative_id text NOT NULL,
  source text NOT NULL,
  last_applied bigint NOT NULL DEFAULT 0,
  UNIQUE (initiative_id, source)
);
CREATE TABLE IF NOT EXISTS governance_stream_events (
  stream_key text NOT NULL,
  sequence bigint NOT NULL,
  event_id text NOT NULL,
  content_digest text NOT NULL,
  kind text NOT NULL DEFAULT '',
  item_id text NOT NULL DEFAULT '',
  event_scope text NOT NULL DEFAULT '',
  mandate_id text NOT NULL DEFAULT '',
  grant_version bigint NOT NULL DEFAULT 0,
  holder_id text NOT NULL DEFAULT '',
  holder_generation bigint NOT NULL DEFAULT 0,
  previous_holder_id text NOT NULL DEFAULT '',
  previous_holder_generation bigint NOT NULL DEFAULT 0,
  stored_answer text NOT NULL,
  state text NOT NULL CHECK (state IN ('applied', 'waiting', 'refused')),
  decision text NOT NULL DEFAULT '',
  error_code text NOT NULL DEFAULT '',
  last_applied bigint NOT NULL DEFAULT 0,
  next_sequence bigint NOT NULL DEFAULT 1,
  committed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (stream_key, sequence)
);
ALTER TABLE governance_stream_events ADD COLUMN IF NOT EXISTS kind text NOT NULL DEFAULT '';
ALTER TABLE governance_stream_events ADD COLUMN IF NOT EXISTS item_id text NOT NULL DEFAULT '';
ALTER TABLE governance_stream_events ADD COLUMN IF NOT EXISTS event_scope text NOT NULL DEFAULT '';
ALTER TABLE governance_stream_events ADD COLUMN IF NOT EXISTS mandate_id text NOT NULL DEFAULT '';
ALTER TABLE governance_stream_events ADD COLUMN IF NOT EXISTS grant_version bigint NOT NULL DEFAULT 0;
ALTER TABLE governance_stream_events ADD COLUMN IF NOT EXISTS holder_id text NOT NULL DEFAULT '';
ALTER TABLE governance_stream_events ADD COLUMN IF NOT EXISTS holder_generation bigint NOT NULL DEFAULT 0;
ALTER TABLE governance_stream_events ADD COLUMN IF NOT EXISTS previous_holder_id text NOT NULL DEFAULT '';
ALTER TABLE governance_stream_events ADD COLUMN IF NOT EXISTS previous_holder_generation bigint NOT NULL DEFAULT 0;
ALTER TABLE governance_stream_events ADD COLUMN IF NOT EXISTS decision text NOT NULL DEFAULT '';
ALTER TABLE governance_stream_events ADD COLUMN IF NOT EXISTS error_code text NOT NULL DEFAULT '';
ALTER TABLE governance_stream_events ADD COLUMN IF NOT EXISTS last_applied bigint NOT NULL DEFAULT 0;
ALTER TABLE governance_stream_events ADD COLUMN IF NOT EXISTS next_sequence bigint NOT NULL DEFAULT 1;
ALTER TABLE governance_stream_events DROP CONSTRAINT IF EXISTS governance_stream_events_event_id_key;
ALTER TABLE governance_stream_events DROP CONSTRAINT IF EXISTS governance_stream_events_state_check;
ALTER TABLE governance_stream_events ADD CONSTRAINT governance_stream_events_state_check
  CHECK (state IN ('applied', 'waiting', 'refused'));
CREATE UNIQUE INDEX IF NOT EXISTS governance_stream_events_stream_event_id
  ON governance_stream_events(stream_key, event_id);

-- Step-2 Rule C.  The operation and the failure are one durability boundary, not two calls.
CREATE TABLE IF NOT EXISTS governance_operations (
  event_id text PRIMARY KEY,
  stream_key text NOT NULL,
  expected_revision bigint NOT NULL,
  operation_assignment text NOT NULL,
  operation_item text NOT NULL,
  item_revision text NOT NULL,
  role text NOT NULL,
  running_number bigint NOT NULL,
  committed_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS governance_operation_failures (
  event_id text PRIMARY KEY REFERENCES governance_operations(event_id),
  cause text NOT NULL,
  check_or_rule text NOT NULL,
  failing_target text NOT NULL,
  evidence_digest text NOT NULL,
  committed_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS governance_operation_failure_streams (
  stream_key text PRIMARY KEY,
  revision bigint NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS governance_stream_events_pending
  ON governance_stream_events(stream_key, sequence) WHERE state = 'waiting';
CREATE INDEX IF NOT EXISTS governance_operations_identity
  ON governance_operations(stream_key, operation_assignment, operation_item, item_revision,
                           role, running_number);

-- Governance has no deployed lease/receipt schema to migrate.  Existing
-- authority tables must already be byte-for-byte compatible with this fresh
-- shape.  Every check is in the schema transaction, so a mismatch also rolls
-- back any earlier fresh-table DDL from this Open invocation.
DO $shape$
DECLARE
  holder_columns text[];
  ack_columns text[];
  holder_pk text;
  ack_pk text;
BEGIN
  SELECT array_agg(a.attname || ':' || pg_catalog.format_type(a.atttypid, a.atttypmod) || ':' || (NOT a.attnotnull)::text || ':' || COALESCE(pg_get_expr(d.adbin,d.adrelid),'') ORDER BY a.attnum)
    INTO holder_columns
    FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum
    WHERE a.attrelid='governance_holder_state'::regclass AND a.attnum > 0 AND NOT a.attisdropped;
  SELECT array_agg(a.attname || ':' || pg_catalog.format_type(a.atttypid, a.atttypmod) || ':' || (NOT a.attnotnull)::text || ':' || COALESCE(pg_get_expr(d.adbin,d.adrelid),'') ORDER BY a.attnum)
    INTO ack_columns
    FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum
    WHERE a.attrelid='governance_receipt_acks'::regclass AND a.attnum > 0 AND NOT a.attisdropped;
  SELECT pg_get_constraintdef(oid) INTO holder_pk FROM pg_constraint
    WHERE conrelid='governance_holder_state'::regclass AND contype='p';
  SELECT pg_get_constraintdef(oid) INTO ack_pk FROM pg_constraint
    WHERE conrelid='governance_receipt_acks'::regclass AND contype='p';
  IF holder_columns <> ARRAY['namespace:text:false:','holder_id:text:false:','generation:bigint:false:','attested:boolean:false:','lease_expires_epoch_s:bigint:false:','active_holder_id:text:false:','active_generation:bigint:false:','expected_revision:bigint:false:0']
      OR holder_pk <> 'PRIMARY KEY (namespace)'
      OR ack_columns <> ARRAY['aggregate_id:text:false:','item_id:text:false:','receipt_id:text:false:','result_saved_at:timestamp with time zone:false:','acked_at:timestamp with time zone:false:clock_timestamp()']
      OR ack_pk <> 'PRIMARY KEY (aggregate_id, item_id, receipt_id)' THEN
    RAISE EXCEPTION 'governance_schema_shape_mismatch' USING ERRCODE='P0001';
  END IF;
END
$shape$;
COMMIT;
