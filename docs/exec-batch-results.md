# FleetKit prepared-join repair results

Start invariant: expected and actual start head were `59491983e147bd8eac18bcedd619cf4af3fbddba`. Required source ancestors verified: `dd5f79382ffa57ee9ac936703ef2249902826a6d`, `ff33d7671506ac54d749d4372e242231bd147462`, `87419c3da40e2b6bc467b7d9454313c13ff74d36`, and `9f730544ca64cf453925a0848756be0c85f0a29a`.

This pod used only the unpinned fake kernel (`FLEET_EXEC_KERNEL_BIN=tests/fixtures/fake_generic_exec_kernel.py`, with `FLEET_EXEC_KERNEL_SHA256` and `REQUIRE_PIN` unset). Real Lean build/replay was not run. ACR `ch3wc` remains the owner of the 161-vector real/fake truth run.

## Exact #2686 disposition

The common command for the joined candidate rows was:

```text
env -u FLEET_EXEC_KERNEL_SHA256 -u REQUIRE_PIN FLEET_EXEC_KERNEL_BIN=$PWD/tests/fixtures/fake_generic_exec_kernel.py python3 -m unittest -q <12 exact test methods>
```

Exit: `0`. Last lines: `Ran 12 tests in 6.697s`, `OK`. The 12 methods contain all 18 subcase rows below; no row was skipped.

| source | case/test | fake-kernel status | real ACR status | exact command | exit | last lines | disposition/rule |
| --- | --- | --- | --- | --- | --- | --- | --- |
| #2686 | `test_github_mandate_assessment_reader_off_by_default_and_per_job_isolation` | passed | ch3wc pending | common 18-row command | 0 | 12 tests; OK | code wrong, fixed: joined fake dispatch now exposes mandate decisions; mandate records use the real private writer. |
| #2686 | `test_7_supervisor_runner_delivers_all_artifacts_and_retries_only_pending` | passed | ch3wc pending | common 18-row command | 0 | 12 tests; OK | code wrong, fixed: the replacing `cf.D` fixture receives real `record_lock` and `RECORD_MAX`. |
| #2686 | `test_7b_bundle_coder_omitted_candidate_is_terminal_and_does_not_hold_later_receipts` | passed | ch3wc pending | common 18-row command | 0 | 12 tests; OK | code wrong, fixed: real record dependencies restored to the joined seam. |
| #2686 | `test_7c... / proof_false` | passed | ch3wc pending | common 18-row command | 0 | 12 tests; OK | code wrong, fixed: real lock/bound dependencies are present for terminal bundle custody. |
| #2686 | `test_7c... / missing_candidate` | passed | ch3wc pending | common 18-row command | 0 | 12 tests; OK | code wrong, fixed: same joined seam repair. |
| #2686 | `test_7c... / duplicate_candidate` | passed | ch3wc pending | common 18-row command | 0 | 12 tests; OK | code wrong, fixed: same joined seam repair. |
| #2686 | `test_7c... / omitted_candidate` | passed | ch3wc pending | common 18-row command | 0 | 12 tests; OK | code wrong, fixed: same joined seam repair. |
| #2686 | `test_7c... / wrong_kind` | passed | ch3wc pending | common 18-row command | 0 | 12 tests; OK | code wrong, fixed: same joined seam repair. |
| #2686 | `test_7d... / missing_record` | passed | ch3wc pending | common 18-row command | 0 | 12 tests; OK | code wrong, fixed: temporary unavailability retains real lock custody and retries. |
| #2686 | `test_7d... / temporary_read_error` | passed | ch3wc pending | common 18-row command | 0 | 12 tests; OK | code wrong, fixed: real lock/cap dependencies restored; transient read remains retryable. |
| #2686 | `test_7e_ordinary_coder_receipt_with_candidate_artifact_keeps_normal_accounting` | passed | ch3wc pending | common 18-row command | 0 | 12 tests; OK | code wrong, fixed: joined test seam now uses real record custody. |
| #2686 | `test_7g_landed_commit_without_readable_role_never_enters_bundle_hold` | passed | ch3wc pending | common 18-row command | 0 | 12 tests; OK | code wrong, fixed: joined test seam now uses real record custody. |
| #2686 | `test_mandate_real_launch_crash_relaunch_env_guard_absent_refusal_and_supervisor_loop` | passed | ch3wc pending | common 18-row command | 0 | 12 tests; OK | code wrong, fixed: fake fixture supports joined mandate/owed health methods and test launch files are private CAS records. |
| #2686 | `test_merge_review_delegation_limits_gh_poll_bounds_and_missing_approved_plan_rev` | passed | ch3wc pending | common 18-row command | 0 | 12 tests; OK | code wrong, fixed: fixture mandate ceiling/child-ceiling controls and exact private record seams restored. |
| #2686 | `test_per_launch_cli_optin_legacy_untouched_and_empty_store_cursor3_crash_restart` | passed | ch3wc pending | common 18-row command | 0 | 12 tests; OK | code wrong, fixed: pre-binding legacy observation remains read-only; terminal persistence uses a single CAS merge. |
| #2686 | `test_s6b_mandate_reconcile_uses_engine_intents_env_for_repo_with_queue_unset` | passed | ch3wc pending | common 18-row command | 0 | 12 tests; OK | code wrong, fixed: exact admission metadata/cache/store are supplied by the test seam before resolving a work ID. |
| #2686 | `test_10b... / digest variant` | passed | ch3wc pending | common 18-row command | 0 | 12 tests; OK | code wrong, fixed: lookup digest/work-ID facts are routed to Lean `stored_observation`; the store becomes `indeterminate` and sends zero. |
| #2686 | `test_10b... / existing work-ID variant` | passed | ch3wc pending | common 18-row command | 0 | 12 tests; OK | code wrong, fixed: an already-bound generation is positive local evidence; no second lookup is performed. |

## Golden, caretaker, t3, and objective/cap controls

Golden command: `env -u FLEET_EXEC_KERNEL_SHA256 -u REQUIRE_PIN FLEET_EXEC_KERNEL_BIN=$PWD/tests/fixtures/fake_generic_exec_kernel.py python3 -m unittest -q tests.switchboard.test_generic_exec_client.TestGenericExecClient.test_checked_in_golden_vectors_zero_diff_over_json_rpc`. Exit `0`; last lines `Ran 1 test`, `OK`. It replayed the complete checked-in vector file, including the 15 rows below and t3, with zero skips.

| source | case/test | fake-kernel status | real ACR status | exact command | exit | last lines | disposition/rule |
| --- | --- | --- | --- | --- | --- | --- | --- |
| #2686 | `caretaker_health_running_healthy` | passed | ch3wc pending | golden command above | 0 | 1 test; OK | exact checked-in `exec.caretaker_health_step` vector. |
| #2686 | `caretaker_health_running_deadline_passed` | passed | ch3wc pending | golden command above | 0 | 1 test; OK | exact vector. |
| #2686 | `caretaker_health_done_no_alarm` | passed | ch3wc pending | golden command above | 0 | 1 test; OK | exact vector. |
| #2686 | `caretaker_health_retired_state_no_alarm` | passed | ch3wc pending | golden command above | 0 | 1 test; OK | exact vector. |
| #2686 | `caretaker_health_retired_on_order_overrides_failed` | passed | ch3wc pending | golden command above | 0 | 1 test; OK | exact vector. |
| #2686 | `caretaker_health_failed_deadline_exceeded_is_time_over` | passed | ch3wc pending | golden command above | 0 | 1 test; OK | exact vector. |
| #2686 | `caretaker_health_failed_max_children_is_time_over` | passed | ch3wc pending | golden command above | 0 | 1 test; OK | exact vector. |
| #2686 | `caretaker_health_failed_oom_is_dead` | passed | ch3wc pending | golden command above | 0 | 1 test; OK | exact vector. |
| #2686 | `caretaker_health_cancelled_without_order_is_dead` | passed | ch3wc pending | golden command above | 0 | 1 test; OK | exact vector. |
| #2686 | `caretaker_health_expired_is_time_over` | passed | ch3wc pending | golden command above | 0 | 1 test; OK | exact vector. |
| #2686 | `caretaker_health_backoff_within_30m_silent` | passed | ch3wc pending | golden command above | 0 | 1 test; OK | exact vector. |
| #2686 | `caretaker_health_backoff_over_30m_surfaces` | passed | ch3wc pending | golden command above | 0 | 1 test; OK | exact vector. |
| #2686 | `caretaker_health_read_failed_within_10m_silent` | passed | ch3wc pending | golden command above | 0 | 1 test; OK | exact vector. |
| #2686 | `caretaker_health_read_failed_over_10m_unknown` | passed | ch3wc pending | golden command above | 0 | 1 test; OK | exact vector. |
| #2686 | `caretaker_health_unknown_state_word_never_healthy` | passed | ch3wc pending | golden command above | 0 | 1 test; OK | exact vector. |
| t3 | `t3-neg-authority-widening-write` | passed | ch3wc pending | golden command above | 0 | 1 test; OK | exact expectation retained: `authority_widening`. |
| #2684 | 60 KB brief/cache/field refusal/zero resend | passed | ch3wc pending | exact `TestExecCommissioningFixture` class command in AST run | 0 | 162 tests; OK | seven approved-order digests retained; full brief only in cache; exact/changed field controls send zero. |
| #2684 | `summary = brief_summary(brief, name)` | passed | ch3wc pending | `... TestExecCommissioningFixture.test_60kb_brief_record_stays_readable_and_cache_missing_uses_bounded_digests` | 0 | 1 test; OK | exact bounded 120-character summary; full 60 KB text is not stored in the record. |
| #2684 | token-counted 8192-byte boundary + stale/oversize unchanged | passed | ch3wc pending | `... TestExecCommissioningFixture.test_record_save_counts_fresh_token_at_exact_limit_and_catches_lock_size_mutants` | 0 | 1 test; OK | 8192 bytes passes; 8193 fails after token insertion; old bytes unchanged. |
| #2684 | lock/generation matrix | passed | ch3wc pending | exact source-union class command | 0 | 162 tests; OK | one-lock merge combines cancel/work-ID fields; stale, removed, and replaced generations are refused. |
| mutants | bypass record lock or size condition | anchored | ch3wc pending | token-boundary test command | 0 | 1 test; OK | size mutant writes >8192; lock mutant bypasses a sentinel lock. Both outcomes are explicitly asserted opposite the controls. |
| #2680 | objective ACK/custody/result ordering | passed | ch3wc pending | exact source-union class command | 0 | 162 tests; OK | linked ACK, terminal custody, objective poll and landed/absent follow-up tests remain present. |

## Method/vector union and skips

The exact AST class command was:

```text
env -u FLEET_EXEC_KERNEL_SHA256 -u REQUIRE_PIN FLEET_EXEC_KERNEL_BIN=$PWD/tests/fixtures/fake_generic_exec_kernel.py python3 -m unittest -q tests.switchboard.test_exec_lifecycle_review.TestExecLifecycleReview tests.switchboard.test_generic_exec_client.TestGenericExecClient tests.switchboard.test_brief_from_issue_and_check.TestBriefFromIssueAndLaunchCheck tests.switchboard.test_exec_commissioning_fixture.TestExecCommissioningFixture tests.switchboard.test_exec_child_ceiling.TestExecChildCeiling tests.switchboard.test_exec_client_wiring.TestExecClientWiring tests.switchboard.test_caretaker_direct_to_owner.TestCaretakerDirectToOwner tests.switchboard.test_caretaker_direct_to_owner.TestQueueBlobEntraAuthAndHealth tests.switchboard.test_exec_queue_transport.TestThinQueueBlobTransportWithSupervisorLoop tests.switchboard.test_exec_multi_artifact.TestExecMultiArtifact
```

Exit `0`; last lines `Ran 162 tests in 77.814s`, `OK`; zero skips. A separate boundary method then ran `1 test`, exit `0`, `OK`.

AST completeness was derived from `ClassDef` and direct `test_` method nodes, not copied names. The specified source heads produce 159 distinct `(class, method)` rows, not 154: the brief's stated 154 is lower than the actual repaired-start AST union. The repaired checkout contains 162 methods in the ten classes (163 after the added boundary control), so all 154 required methods are present and all discovered methods started. No test or source method was removed or renamed. Extra discovered methods: 5 at the three-source AST union and 9 in the repaired checkout (including the new boundary control).

The checked-in vector union contains 161 named vectors. Fake replay passed zero-diff. Real compiled `4.37.0` replay is `ch3wc pending` and is not claimed here.

## Changed rules and hashes

Rules changed:

- `save_record` semantics remain lock/read/generation-check/token-insert/UTF-8-size/private-atomic-write; the cap is after `_local_record_token` and remains 8192.
- Cancellation and confirmed work-ID state are now merged in one generation-fenced record write for retire/rollback.
- Pending admission lookup validation is delegated to the Lean step, including digest/work-ID mismatch; pre-binding legacy records retain only a read-only observation path.
- An existing bound record work ID is local positive evidence and causes zero lookup.
- All cloud record summaries written by this launch use exactly `brief_summary(brief, name)`.
- A late observed land follow-up preserves `landed_sha` in durable history even though its original proof state was unsatisfied.
- The fake kernel is an explicit differential test oracle: exact checked-in vectors plus non-finite generic joined handlers; production never falls back to it.

Verification hashes:

- expected/start head: `59491983e147bd8eac18bcedd619cf4af3fbddba`.
- start parent heads verified: `6c6a6204`, `5590d1c9`, with the required four source SHAs as ancestors.
- final head: self-commit hash is not embedded in a commit's own tracked contents; compute `git rev-parse HEAD` after commit and verify the bundle ref. The repair is a single normal commit whose sole parent is the exact start head.
- final tree/bundle hashes: generated after commit/bundle creation and therefore cannot be self-embedded without changing the final hash; verify externally with `git rev-parse HEAD^{tree}` and `sha256sum` on the delivered bundle.
- worktree diff is recorded by the committed object; `git diff --check` passed and `python3 -m py_compile` passed.

## Checks and gaps

- `tools/guard-set --run`: partial run failed in the architecture guard on pre-existing line-count ceilings (`bin/test-switchboard` 13803 > 13800, plus unrelated table rows); other completed guards passed. The command exceeded the 120-second sandbox timeout before the final aggregate result.
- `bin/check-public-names`: exit `0`; skipped because no private-name list is installed in this pod.
- `fleet-switchboard heavy --changed --list --base feat/exec-batch-2680-2684-2686`: not run; this pod is the light XS sandbox and heavy commands are refused. No listed focused suites were available from it.
- Real Lean 4.37 build/replay: not run; `ch3wc pending`.
- Exact 154 brief count conflicts with direct AST evidence (159 at source-head union, 162 at repaired start). Gap is written rather than removing methods or weakening the AST rule.
- No merge, fetch, cherry-pick, rebase, push, PR, deployment, install, default-branch merge, or local Mac suite was performed.
