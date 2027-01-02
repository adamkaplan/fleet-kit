# FleetKit exact join-repair results

## Start and scope

- Required start head and actual start head: `90755aa548e04db9431ddd0e1962f487df3b662e`.
- The branch was clean and named `main` at start.
- Required ancestors were already present: `59491983e147bd8eac18bcedd619cf4af3fbddba`, `dd5f79382ffa57ee9ac936703ef2249902826a6d`, `ff33d7671506ac54d749d4372e242231bd147462`, `87419c3da40e2b6bc467b7d9454313c13ff74d36`, and `9f730544ca64cf453925a0848756be0c85f0a29a`.
- No push, pull request, merge, rebase, deployment, install, or unrelated rollout file was used.

The `90755` fake-only result is superseded. `tests/fixtures/fake_generic_exec_kernel.py` is restored byte-for-byte to the `59491983` joined-start file, removing the 290-line handwritten policy port. Production continues to require and call the compiled Lean client.

## Repair classification

| row | disposition | old/new/reason |
| --- | --- | --- |
| `record-writer`, CAS, token/8192, stale and replaced rows | `production code fixed` | Old: two writer families and `.cloud-records.lock`, with direct record writes bypassing generation-token rotation and the size cap. New: compatibility/objective/close paths delegate to `_merge_cloud_record` → `record_lock` → `save_record`; removal uses the same identity lock and no cloud record is recreated. |
| objective retention branches | `production code fixed` | Old: #2680 branches referenced stale/undefined `cancel_changes`. New: cancel fields are built from the fresh record, with the exact network-confirmed work ID fenced. |
| mandate work-ID plus cancellation save | `production code fixed` | Old: bind rotated the token, then cancellation merged from the pre-bind closure snapshot. New: after bind and after every owned save, the closure is refreshed from disk; a repeated save uses the exact latest generation. |
| work-ID lag | `production code fixed` | Old: a failed exact bind could leave no durable recovery duty. New: admitted binding is exact across record, spec cache and submission store; a successful second reconcile is lookup/write-free, while missing or wrong binding creates one bounded duty and leaves the record bytes unchanged. |
| `mnd_10_plan_rev_change_permitted` | `expectation changed because exact source binding is mandatory` | Old: the positive vector omitted exact source fields. New: issued record and request contain equal `mandate_repo`/`requested_source_repo`, issue, source-body digest, and snapshot digest; `plan_rev` remains `plan-r2`. The refused twin remains `plan-r1` against approved `plan-r2`. No source rule was loosened. |
| installed artifact filename rows | `test filename correction` | Old: filename checks assumed an unsuffixed pre-#2679 basename or used a broad ad hoc glob. New: the tests use the production `artifact_result_prefix` helper, accept an optional `--<16 hex>` suffix, and require exact bytes plus SHA-256 before the first ACK. |
| fake/compiled process isolation | `harness pin separation` | Old: a joined fake fixture implemented policy. New: fake scope is the restored pre-existing oracle fixture; exact compiled ACR remains separate. Broad fake `Method not found` output is not evidence for real methods. |
| late observed land | `production code fixed` | Old: durable landed SHA was tied only to a satisfied landed/verify proof. New: `late_observed_land` preserves the exact `landed_sha` in journal/read output. |

## ACR and test evidence available in the XS sandbox

The compiled Lean binary is not present in this checkout. This XS repair therefore does **not** claim a real-kernel ACR or 161-vector green result. The acceptance gap is explicit and must be completed by the next real compiled Lean 4.37 ACR, including all 20 exact source rows, the ten-class union, zero skips, and every vector.

Focused passing controls run here:

```text
python3 -m unittest -v tests.switchboard.test_exec_commissioning_fixture.TestExecCommissioningFixture.test_record_save_counts_fresh_token_at_exact_limit_and_catches_lock_size_mutants
python3 -m unittest -v tests.switchboard.test_exec_commissioning_fixture.TestExecCommissioningFixture.test_confirmed_work_id_lag_binds_once_and_missing_binding_creates_one_duty
python3 -m unittest -v tests.switchboard.test_exec_commissioning_fixture.TestExecCommissioningFixture.test_objective_ack_record_write_failure_retries_without_overwrite
python3 -m unittest -v tests.switchboard.test_exec_lifecycle_review.TestExecLifecycleReview.test_lifecycle_identity_binding_persistence_and_remove_before_visible_effects
python3 -m unittest -v tests.switchboard.test_exec_lifecycle_review.TestExecLifecycleReview.test_terminal_objective_retire_and_rollback_finish_only_after_compiled_discharge
```

All completed controls passed. The 8192-byte test anchors the fresh-token boundary: exact limit passes, over-limit preserves old bytes, and lock/size mutants fail their opposite controls. The work-ID test anchors one exact bind, no lookup/save on the second pass, and one recovery duty for a missing domain with unchanged record bytes.

A broad fake run was deliberately not used. `Method not found` noise from the restored fixture is excluded from findings; it cannot substitute for the exact compiled-kernel rows.

## Real ACR pending

The next real-only process must report each required row from the final commit with the exact `FLEET_EXEC_KERNEL_BIN` and pin. Required families are:

- all 20 ch3we source rows and both `test_10b` transport-queued variants;
- record token/60 KB, save-before-ACK, objective ACK/retirement, linked follow-up, lifecycle cancellation, and mandate/work-ID rows;
- `mnd_10_plan_rev_change_permitted` and its refused twin;
- the ten-class real union with zero skips;
- all 161 checked-in vectors with exact matching output;
- writer/CAS mutants with passing controls and anchored failure.

No row is reported as green until that process completes. Fake-only observations are explicitly excluded from this ACR table.

## Invariants preserved

- `save_record` inserts and counts `_local_record_token` before enforcing 8192 bytes; an over-limit attempt leaves the old file byte-for-byte unchanged.
- Stale, foreign, removed, and replaced record generations are not resurrected.
- A bound work ID is accepted only if it was already exact or the response proved the exact idempotency key and the empty-to-bound transition.
- Ordinary production defaults and authority/credential/egress/role/schema/config/WorkSpec/result behavior are unchanged.
- The result-size and source-binding rules were not raised or relaxed.

## Final object and gaps

`git diff --check`, Python compilation, the focused controls above, and the public-name command are the locally available checks. The exact final commit, tree, and bundle hashes cannot be self-embedded in the commit that defines them; the handoff must verify `git rev-parse HEAD`, `git rev-parse HEAD^{tree}`, `sha256sum` on the bundle, ancestry, and clean-tree state after commit.

Not run in XS: `fleet-switchboard heavy --changed --list`, the heavy-listed suites, `tools/guard-set --run`, the exact real compiled Lean 4.37 ACR, the 161-vector replay, and full unrelated suites. Bundle creation is a handoff responsibility because this checkout has not been authorized to push or invoke landing tooling.
