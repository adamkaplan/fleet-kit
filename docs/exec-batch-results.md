# FleetKit exact join-repair results

## Start and scope

- Required start head and actual start head: `e490c5b1bce20c4609f8456dc25ea92632df79f9` (tree `b7c24db20190282e5500a3dac107455616346002`).
- The branch was clean and named `main` at start.
- Required ancestors were already present: `59491983e147bd8eac18bcedd619cf4af3fbddba`, `dd5f79382ffa57ee9ac936703ef2249902826a6d`, `ff33d7671506ac54d749d4372e242231bd147462`, `87419c3da40e2b6bc467b7d9454313c13ff74d36`, and `9f730544ca64cf453925a0848756be0c85f0a29a`; predecessor `0bbbcecfc18c752d96458e80cc7e55260f176832` is also an ancestor.
- No push, pull request, merge, rebase, deployment, install, or unrelated rollout file was used.

The `90755` fake-only result is superseded. `tests/fixtures/fake_generic_exec_kernel.py` is restored byte-for-byte to the `59491983` joined-start file, removing the 290-line handwritten policy port. Production continues to require and call the compiled Lean client.

## Exact 492 / ch3ws equal-rank cancellation repair

- Required start and actual start: `492bee02a9bf74103ea7827622426e4926f323e0`, sole parent `e490c5b1bce20c4609f8456dc25ea92632df79f9`, tree `46395417395c8b852fe8f70dcfa7f5fc04479c14`.
- Exact ACR archive supplied for this row: SHA-256 `5662b6b201b3ffc40eef0abee245c84b9686d276c86dc34adff1e41acb5ba040`, run `ch3ws`.
- Supplied `ch3ws` RED row: compiled Lean replay `161/161` passed; real union `165` started, `164` passed, `1` failed, `0` errored, `0` skipped. The sole failed method was `test_s6b_mandate_reconcile_uses_engine_intents_env_for_repo_with_queue_unset`: the second reconciliation changed record bytes after an equal-rank cancellation result.
- Old behavior: `_monotonic_exec_cancel_fields` replaced `cancelling` with `cancel_unknown` (or the reverse) at rank 1, so a no-progress compiled decision rotated the record generation token and changed the file. That behavior neither advanced cancellation nor preserved byte identity.
- New behavior: the cancel-owned merge emits no state field for an equal-rank alternate. A genuinely new withdrawal reason/proof field remains independently persistable; a higher-rank result advances; a lower-rank result preserves the current state and records the exact stale result; a real advance deletes an obsolete stale marker. Consequently `_merge_cloud_record` receives `{}` for the no-op and returns `unchanged`, so it does not call `save_record` and the CAS token is byte-stable.
- The adjacent rank matrix covers all 25 pairs of `active`, `cancelling`, `cancel_unknown`, `cancelled`, and `terminal_preserved`, plus new/existing reason fields, stale-marker deletion, terminal retention, and repeat-downgrade writer deduplication. The S6b control patches the former equal-rank replacement on an isolated copy and requires the exact byte assertion to fail with `test_s6b_mandate_reconcile_uses_engine_intents_env_for_repo_with_queue_unset: second reconciliation changed record bytes`; the unpatched control must pass that assertion.

Focused XS command completed with exit 0:

```text
python3 -m unittest -v tests.switchboard.test_exec_commissioning_fixture.TestExecCommissioningFixture.test_monotonic_exec_cancel_fields_rank_reason_and_stale_matrix
Ran 1 test in 0.025s
OK
```

Source hashes before this ledger entry was written are `bin/cloud_floor.py` `fe4c326297269c71473d253ef252a81971a315a06b1f9c121b16e221fe5154e0` and `tests/switchboard/test_exec_commissioning_fixture.py` `909e1a4b63a2e001e35737f432a9aa38d5ae9cf6cf4faf7458f7f899506f3c27`.

The mandatory exact compiled command remains:

```text
export ELAN_NO_SYNC=1 LEAN_NUM_THREADS=1
cd fsm/generic-exec-kernel
lake build
KERNEL="$PWD/.lake/build/bin/fleet-generic-exec-kernel"
KERNEL_SHA="$(sha256sum "$KERNEL" | awk '{print $1}')"
"$KERNEL" --replay vectors.json
cd ../..
FLEET_EXEC_KERNEL_BIN="$KERNEL" FLEET_EXEC_KERNEL_SHA256="$KERNEL_SHA" \
  FLEET_EXEC_KERNEL_REQUIRE_PIN=1 HOME="$(mktemp -d)" FLEET_HEAVY=off \
  FLEET_SWITCHBOARD_UNDER_TEST=1 CW_SWITCHBOARD_URL= CW_SWITCHBOARD_AUTH_FILE= \
  CW_SWITCHBOARD_AUTHORITY=local TEST_SWITCHBOARD_WORKERS=1 python3 bin/test-switchboard \
  TestExecLifecycleReview TestGenericExecClient TestBriefFromIssueAndLaunchCheck \
  TestExecCommissioningFixture TestExecChildCeiling TestExecClientWiring \
  TestCaretakerDirectToOwner TestQueueBlobEntraAuthAndHealth \
  TestThinQueueBlobTransportWithSupervisorLoop TestExecMultiArtifact
```

This XS repair cannot claim its exit or a real-kernel count because the compiled binary is absent and the sandbox permits only light commands. The acceptance handoff still requires Lean `161/161`, the real union's `165` methods with `0` failed/error/skipped, exactly one lookup and one Queue cancel for the S6b second tick, and green writer/CAS controls and mutants. Fake policy remains removed; the compiled binary and its SHA-256 pin are authoritative. No commit or bundle hash is self-embedded here.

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

## e490 real-ACR repair ledger

At `e490`, all 13 multi-artifact rows errored on the incomplete seam (`KeyError: valid_name` or the same missing record-writer dependency), while the 11 linked-objective subcases failed because private record fixtures could not be replaced by the real CAS writer. The parent `90755aa5` assertions are unchanged, and the observed 13 behavioral regressions came from the `0bbbcec` one-writer conversion.

Old writer behavior: the converted fixtures supplied only a partial `D` table, and several record fixtures were created with mode 0644 although `save_record` correctly accepts only private records. The ACK/close paths therefore silently missed their custody commit. Mandate reconciliation also reached an admitted point read while the durable submission row remained `transport_queued`, so the strict binder could not persist the exact work ID.

New writer behavior: `_record_test_dependencies` now installs the real `valid_name`, `record_lock`, `save_record`, `remove_record`, `RECORD_MAX`, and `CloudError` table, with private 0600 fixtures. A call-graph completeness control covers future omissions. Mandate point-read recovery passes the exact idempotency key, work ID and spec digest into the Lean-backed submission transition, then uses the same `_merge_cloud_record -> record_lock -> save_record` CAS writer. Close/ACK writes retain observed landed SHA independently of proof satisfaction, including prior-notice retries.

Focused commands completed in this XS candidate (exit 0, final line `OK`):

```text
python3 -m unittest -v tests.switchboard.test_exec_multi_artifact.TestExecMultiArtifact.test_0_record_writer_test_dependencies_cover_production_call_graph
python3 -m unittest -v [the eight named TestExecMultiArtifact methods containing the 13 exact rows]
FLEET_EXEC_KERNEL_BIN=/workspace/repo/tests/fixtures/fake_generic_exec_kernel.py python3 -m unittest -v tests.switchboard.test_exec_commissioning_fixture.TestExecCommissioningFixture.test_global_polling_off_keeps_linked_objective_until_ack_after_restart
FLEET_EXEC_KERNEL_BIN=/workspace/repo/tests/fixtures/fake_generic_exec_kernel.py python3 -m unittest -v tests.switchboard.test_exec_commissioning_fixture.TestExecCommissioningFixture.test_per_launch_cli_optin_legacy_untouched_and_empty_store_cursor3_crash_restart
```

These are controls only. The fake-specific process above was explicitly bound to its own fixture path/hash and is **not** evidence for the mandatory compiled gate. The 13 exact multi-artifact rows (including the seven subcases) and the two unchanged work-ID/objective methods pass under their focused fixture controls; no expectation was changed.

Required compiled commands remain unrun in this XS worker because the pinned binary is absent and the sandbox permits light commands only. Consequently this candidate does **not** claim `Lean 161/161`, `real 26/26`, the ten-class union, zero skips, or a verified real bundle. The heavy executor must run the exact build/replay and the one-process pin command from the task, preserving the specified fake pin separation. A nonzero, skipped, or fake-only row is not reported as a pass.

Main/parent comparison: the same assertions for the legacy opt-in and mandate reconciliation tests exist in `dd5f7938`/`90755aa5`; the linked terminal objective assertions passed before `0bbbcec` and remain unchanged here. The repair changes only writer dependency fixtures, private fixture mode, exact admitted work-ID recovery, and record closure/ACK custody.

Candidate source SHA-256 at this ledger point: `bin/cloud_floor.py` `4a29c830f69a00ea597a9ad0c30e1ad11bd6496b32f34e71bc6ca9fd97f71a81`, `tests/switchboard/test_exec_multi_artifact.py` `c7bb241f24cfb9cfdf20e0aaeccfe42588722ada2cdcd7582b865aa77b1caab3`, and `tests/switchboard/test_exec_commissioning_fixture.py` `92dd0d90a699718e53438d2b7b6f7066fc7b04d7b565010bec63ba6b105dbebc`. The separately used narrow fake fixture hashes to `f36da8e294fcc92813d0488c65b488e10406d48bdd3f2ac0f1e0ddef3153580b`; it is not pinned as the real kernel. The start tree is `b7c24db20190282e5500a3dac107455616346002`.

Writer controls already present in the suite cover lock bypass, size-cap bypass, stale-token save, replaced identity, no-op/reconciliation token behavior, recovery binding, ACK-before-custody, and stale restore. Their exact real-kernel mutants/controls and hashes remain a required heavy-executor item; this ledger does not substitute a generic nonzero exit for the named assertion.

## Invariants preserved

- `save_record` inserts and counts `_local_record_token` before enforcing 8192 bytes; an over-limit attempt leaves the old file byte-for-byte unchanged.
- Stale, foreign, removed, and replaced record generations are not resurrected.
- A bound work ID is accepted only if it was already exact or the response proved the exact idempotency key and the empty-to-bound transition.
- Ordinary production defaults and authority/credential/egress/role/schema/config/WorkSpec/result behavior are unchanged.
- The result-size and source-binding rules were not raised or relaxed.

## Final object and gaps

`git diff --check`, Python compilation, the focused controls above, and the public-name command are the locally available checks. The exact final commit, tree, and bundle hashes cannot be self-embedded in the commit that defines them; the handoff must verify `git rev-parse HEAD`, `git rev-parse HEAD^{tree}`, `sha256sum` on the bundle, ancestry, and clean-tree state after commit.

Not run in XS: `fleet-switchboard heavy --changed --list`, the heavy-listed suites, `tools/guard-set --run`, the exact real compiled Lean 4.37 ACR, the 161-vector replay, and full unrelated suites. Bundle creation is a handoff responsibility because this checkout has not been authorized to push or invoke landing tooling.
