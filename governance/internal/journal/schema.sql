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
  end_state text NOT NULL, proof_satisfied boolean NOT NULL, event_id text NOT NULL,
  expected_revision bigint NOT NULL, save_count bigint NOT NULL DEFAULT 1,
  saved_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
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
  PRIMARY KEY (aggregate_id, item_id)
);
CREATE TABLE IF NOT EXISTS governance_result_saves (
  id bigserial PRIMARY KEY, aggregate_id text NOT NULL, item_id text NOT NULL,
  receipt_id text NOT NULL, saved_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
