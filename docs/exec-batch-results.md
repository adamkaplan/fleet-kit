# FleetKit exact join-repair results

## Start and scope

- Exact required base: `492bee02a9bf74103ea7827622426e4926f323e0` (tree `46395417395c8b852fe8f70dcfa7f5fc04479c14`).
- The branch was clean and the start head and tree matched exactly.
- This bundle repairs only the two non-S6b production review blockers: durable observed landed evidence and exact identity before `stored_observation`.
- The active S6b cancel no-op/equal-rank merge work is owned by `wrk_f672b29e5ccb9923e68a2cc7` and is not modified here. `_monotonic_exec_cancel_fields`, cancellation save bytes/no-op behavior, and the S6b equal-rank control are intentionally excluded from this patch.
- No fake/kernel fallback, blind SHA synthesis, copied policy, raw-SHA interpolation, deployment, install, merge, rebase, fetch, push, or landing command is used.

## Review findings and repair

| row | old | new |
| --- | --- | --- |
| observed landed SHA | The first close could store `proof.landed_sha`; the journal could turn an unsatisfied proof into `""`; a prior-notice retry then replaced the exact stored record SHA with that empty value. | `_durable_observed_landed_sha` is the single bounded source for receipt wake, journal, first close, and retry. It accepts only a 7–64 lowercase hexadecimal Git identifier under the 128-byte journal bound. A missing retry value preserves evidence; a different exact identifier, malformed value, or oversized value refuses without erasing. |
| evidence versus proof | Durable SHA and `proof_satisfied` were routed through proof-dependent filtering, making evidence and objective satisfaction easy to conflate. | The SHA is independent of `proof_satisfied`. Closing writes an explicit false proof flag when the receipt is unsatisfied; no code path derives objective proof or a satisfied ACK claim from the SHA alone. |
| close visibility | Delivery ignored `_close_cloud_record_from_result` failure and could ACK after a failed record write. | First close and prior-notice close results are checked. Failed close/conflict is visible as `record_close_failed` and no ACK is returned. Idempotent close with unchanged retry fields does not rotate the record token. A durable spec-only fallback is explicitly distinguished from a persisted cloud record. |
| admission ordering | `_persist_confirmed_exec_work_id_unchecked` could receive `submission_not_admitted`, call `SubmissionStore.step("stored_observation")`, and only then perform a broader preflight. | Record identity, runtime generation, terminal/work-ID state, spec/cache identity, and complete queued store identity are validated under the exact record writer lock before any transition. Missing or foreign owner, worker, supervisor, environment, idempotency key, work ID, spec digest, domain shape, or lookup operation facts return a named refusal with zero store step. |
| transition authority | Python treated a point read as enough to advance a row without first proving the complete stored row. | The compiled `exec.admission_step` remains the sole queued→admitted policy authority. `_observe_pending_exec_admission` returns the validated external point-read evidence without writing `stored_observation`; the exact binder calls `SubmissionStore.step` once, re-reads every bind field, validates the admitted state, then binds cache/store/record in the same record-writer scope. |
| queued-store identity | A queued submission row could be created without owner/worker/supervisor identity and later infer it during bind. | Queue claim atomically records the supplied identity metadata, including environment. The binder accepts no missing field and never backfills foreign or absent identity. |

## Controls and mutants

Focused controls added in `tests/switchboard/test_exec_commissioning_fixture.py`:

1. Unsatisfied `done` receipt with an exact SHA is asserted in journal and record; journal/record `proof_satisfied` remain false and read/wake assertions never claim an objective was met.
2. Missing-SHA close retry is byte-identical with no record token rotation; prior durable evidence remains exact.
3. Different exact SHA, malformed SHA, and oversized SHA refuse and leave the original record bytes unchanged.
4. Instrumented positive queued admission makes exactly one `SubmissionStore.step`; the second exact call performs zero transitions and zero record/store writes.
5. Wrong lookup status, idempotency key, work ID, spec digest, operation source, record identity, owner, worker, supervisor, environment, runtime generation, and submission-row state/identity make zero transition calls. Record, cache/store, and work binding bytes remain unchanged, and each case records a named refusal code.

The controls are mutant-sensitive: restoring the old proof-dependent journal filter fails the unsatisfied-`done` journal SHA row; allowing a SHA to set proof true fails the explicit false controls; an empty prior-journal retry fails byte persistence; and removing one identity assertion reaches the instrumented `SubmissionStore.step` guard instead of remaining at zero calls. No source mutant is retained in the candidate.

## Exact compiled evidence

The Lean kernel was built locally with the pinned toolchain:

```text
export ELAN_NO_SYNC=1 LEAN_NUM_THREADS=1
cd fsm/generic-exec-kernel
lake build
FLEET_EXEC_KERNEL_SHA256=22ad7ef0091c9003840f39d401c052ee68dedecd15c0b2633497b111f0c75992
```

Focused new controls (real compiled kernel) completed with exit 0, `Ran 3 tests ... OK`:

```text
python3 -m unittest -v \
  tests.switchboard.test_exec_commissioning_fixture.TestExecCommissioningFixture.test_linked_followup_receipt_validation_wake_cursor_and_read \
  tests.switchboard.test_exec_commissioning_fixture.TestExecCommissioningFixture.test_unsatisfied_observed_landed_sha_is_durable_and_conflict_fenced \
  tests.switchboard.test_exec_commissioning_fixture.TestExecCommissioningFixture.test_admission_observation_requires_complete_exact_identity_before_store_step
```

The requested three-class command was run with the pinned binary. It completed `84` tests with `83` passing, zero errors, zero skips, and one failure in the separately owned S6b cancel no-op/equal-rank test. All non-S6b rows in the command passed. The failing S6b row adds `exec_cancel_stale_reason=active` on its second tick; this patch intentionally does not change that owned merge control and the final joined ACR must supply the active worker's fix.

Additional real-kernel checks completed with `OK`: the confirmed-work-ID lag control, the new admission identity matrix, and the submission-store/transport admission and lost-reply controls directly affected by identity metadata.

The full 165-row joined gate is not claimed in this bundle; it is the orchestrator's post-join exact ACR. No skipped or fake-only row is reported as compiled evidence.

## Source and gate hashes

Before the final commit, source hashes were:

```text
bin/cloud_floor.py                                      2eb4d34c34a18b6f4cbd6207696f3300e00e19d04f628287d9b540815b310102
fleetkit/exec_client/client.py                          e2df8cb6439050020edfd238b83ba9521ccff3c6e5645c7281e0fc51af9df3a9
fleetkit/exec_client/http_transport.py                  ee94b17b2705fea8e186374eca3208290b1f29d7a8ae011d8e623301f0c26983
tests/switchboard/test_exec_commissioning_fixture.py    49ed8080b65dbf67537b95246588697ff5ec72578211959353b91a7f0e4adbf9
fleet-generic-exec-kernel                                22ad7ef0091c9003840f39d401c052ee68dedecd15c0b2633497b111f0c75992
```

`git diff --check`, Python compilation, ancestry from `492bee02a9bf74103ea7827622426e4926f323e0`, public-name checking, and final clean-tree/bundle verification are required before handoff. The commit and bundle hashes cannot be embedded in the commit that defines them; the handoff verifies them after commit.
