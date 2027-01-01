# Governance assignment completion step 1b v6 — result

Base for this repair: `8b863fcedf7eac52a33f2bac115f859186a0a6cf` (exact required base). The original v6 base was `6756d669b94b280157c8389e82c984771ebf56f6`.

This Lean-only closing step adds the authoritative 16-row production-route acceptance and keeps the five approved step-2 Go contracts waiting. It adds no Go production implementation and changes no WorkSpec, result schema, authority, credential, egress, model, resource, or configuration policy.

## Changed rules

- A claim answer and saved `ExistingClaim` carry the one chosen resolved base; dispatch refuses ended claims and bases different from that saved base or operation.
- One operation is active per item across every role. The writer-only `startOperation`, `canStartOperation`, and `gov.step_writer` surface is removed; a grant admits no other active operation.
- The next running number is calculated from all operation facts for the assignment, item, revision, and role.
- Claim applies the retry rule. Failure identity is assignment, item, revision, role, running number, cause, rule and target; `evidence_digest` is stored evidence, not identity.
- A successful landed-code operation must belong to the graph assignment.
- Readiness uses saved facts. For landed code, the exact predecessor operation that proves satisfaction must carry the nonempty checked commit and checked destination; the one base must contain that commit at that repo/destination and tip. A later unchecked operation cannot close the edge. Satisfied judged or principal-accepted predecessors need no landing.
- Claim retry inputs are closed: `failures` and `scheduled_retry_keys` must be present, and `next_failure` is present as a fact or explicit `null`. Failure and retry identities include assignment, item, item revision, role and running number. A mismatched fact returns `failure_operation_mismatch`; matching cause/check-or-rule/target with different evidence remains `blocked_no_progress`.
- `operationId` length-prefixes every field.
- Required JSON fields fail with the field name; explicit `null` is accepted for optional wait, block and next-failure values.
- The service supplies the principal from the saved mandate together with that mandate's digest. The old evidence-list readiness route is deleted.

## Authoritative production examples: RED then GREEN

All examples use only `gov.step_claim`, `gov.step_dispatch`, `gov.step_settle`, `gov.step_retry`, or `gov.ready_and_choose` and are checked in `governance-step1b-v6-vectors.json`.

| # | Named RED-first examples | Unchanged-base RED / final GREEN |
| ---: | --- | --- |
| 1 | `v6_01_claim_returns_and_saves_ready_base` | RED missing base in answer / GREEN |
| 2 | `v6_02_dispatch_refuses_saved_claim_base_mismatch` | RED / GREEN |
| 3 | `v6_03_dispatch_accepts_saved_claim_base_twin` | RED only on old operation-id encoding / GREEN |
| 4 | `v6_04_dispatch_refuses_ended_claim` | RED / GREEN |
| 5 | `v6_05_dispatch_refuses_base_for_other_operation` | RED / GREEN |
| 6 | `v6_06_claim_coder_after_failed_and_assessor_refused`, `...accepted_twin` | both RED (rule or answer shape) / GREEN |
| 7 | `v6_07_first_claim_number_refused`, `...accepted_twin` | both RED (rule or answer shape) / GREEN |
| 8 | `v6_08_one_active_operation_refused`, `...takeover_twin` | both RED for the expected v6 reason/shape / GREEN |
| 9 | `v6_09_settle_refuses_success_from_other_assignment` | RED / GREEN |
| 10 | `v6_10_ready_checked_commit_refused`, `...ready_twin`, `v6_10_later_unchecked_commit_refused`, `...exact_twin` | old one-operation pair already GREEN; two-operation refusal RED and exact twin GREEN |
| 11 | `v6_11_ready_judged_without_landing_judged_ready`, `...not_satisfied_twin` | satisfied case RED, unsatisfied twin GREEN / both GREEN |
| 12 | `v6_12_collision_free_operation_id_1`, `_2` | RED (colliding separator encoding) / GREEN with distinct texts |
| 13 | `v6_13_missing_assignment`, `_role`, `_running_number`, `_completion_facts`, `_evidenced_wait`, `_principal`, `_checked_commit`, `_failures`, `_scheduled_retry_keys`, `_next_failure`; explicit-null evidenced-wait twin | retry omissions RED and name the omitted field; all GREEN |
| 14 | `v6_14_retry_new_evidence_digest_no_progress` | RED / GREEN |
| 15 | `v6_15_claim_asks_retry_rule`, `...explicit_null_next_failure_twin`, `...foreign_failure_mismatch`, `...same_identity_new_evidence_no_progress_twin` | omission cases and foreign binding RED at `8b863fce`; null and exact no-progress twin already GREEN / all GREEN |
| 16 | `v6_16_principal_acceptance_requires_saved_actor` | already GREEN / GREEN |

The original production replay against unchanged `6756d669` was `passed:6,total:29` and listed 23 failures. Rows 10 and 16 and the two already-explicit parser cases were correctly identified as already green, not rewritten into false regressions.

The repair replay against unchanged `8b863fce` after adding the discriminating vectors and before changing production rules was `{"failures":[...],"passed":32,"total":37}`. The five failures were the row-10 later unchecked commit, the three row-13 retry-field omissions, and the row-15 foreign-operation mismatch. The exact checked-commit twin, explicit-null twin and same-identity/no-progress twin were already green on that head.

| v6 row | named RED example | production route | fix theorem/vector | final GREEN | command / last line |
| ---: | --- | --- | --- | --- | --- |
| 10 | `v6_10_later_unchecked_commit_refused` | `gov.ready_and_choose` | `accepted_landed_edge_uses_checked_commit_in_base` plus exact-C1 twin | yes | `--replay governance-step1b-v6-vectors.json` / `passed:37,total:37` |
| 13 | `v6_13_missing_failures`, `...missing_scheduled_retry_keys`, `...missing_next_failure` | `gov.step_claim` | required-field parser vectors name each omitted field | yes | same / `passed:37,total:37` |
| 15 | `v6_15_claim_foreign_failure_mismatch`, `...same_identity_new_evidence_no_progress_twin` | `gov.step_claim` | `foreign_failure_cannot_grant_claim`, `same_failure_identity_with_new_evidence_blocks_claim_retry` and explicit-null twin | yes | same / `passed:37,total:37` |

## Restored step-2 contracts

These are byte-identical to `5311b49c77525ecc210885e5b0659fe375e025c9`:

- `governance/internal/journal/store_test.go` — `7f83fa18aa623a178b8ca01a02536e9525776c1a3adefc199bbe318f154a9f88`
- `governance/internal/kernel/client_test.go` — `402a6796762d1d7f7008da67ce7b5a4938c50232f4c4f9a4aa14ce25421d8c75`
- `governance/internal/service/loop_test.go` — `00485be0e47b06b1a5a7422ee81806c934f49a88dfa585986b285b6d23abd3fc`
- `governance/internal/delivery/outbox_test.go` — `cb6b65a93100ade1a86b5bc1fb4b4d45fbdf89974d5d11b9cc683f63c0b0c1be`
- `governance/cmd/fleetkit-governance/main_test.go` — `4f3c6290353236c1e40437b8a3b4220f8227c4982961de1d8a2856051af5cc7f`

They do not compile until step 2 because the approved production client, journal, loop, outbox, and command are intentionally absent.

## Verification

- `cd fsm/generic-exec-kernel && lake build` — exit 0, `Build completed successfully (41 jobs).`, zero warnings.
- `.lake/build/bin/fleet-generic-exec-kernel --replay vectors.json` — `{"failures":[],"passed":115,"total":115}`.
- `.lake/build/bin/fleet-generic-exec-kernel --replay governance-vectors.json` — `{"failures":[],"passed":26,"total":26}`.
- `.lake/build/bin/fleet-generic-exec-kernel --replay governance-completion-vectors-v3.json` — `{"failures":[],"passed":18,"total":18}`.
- `.lake/build/bin/fleet-generic-exec-kernel --replay governance-step1b-v6-vectors.json` — `{"failures":[],"passed":37,"total":37}`. The original 29 examples remain present; eight discriminating examples were added for the row-10 and row-13/15 deltas.
- Source audit: no `sorry`, `admit`, custom axiom, `unsafe`, `implemented_by`, or `csimp`; no missing acceptance item.
- Six restored blob SHA-256 checks are unchanged from `5311b49c77525ecc210885e5b0659fe375e025c9`: `vectors.json` `fe74e8a0f15677c97b2efb2ec6903a252dfb9919bb11898481d872ae227caecc`; `store_test.go` `7f83fa18aa623a178b8ca01a02536e9525776c1a3adefc199bbe318f154a9f88`; `client_test.go` `402a6796762d1d7f7008da67ce7b5a4938c50232f4c4f9a4aa14ce25421d8c75`; `loop_test.go` `00485be0e47b06b1a5a7422ee81806c934f49a88dfa585986b285b6d23abd3fc`; `outbox_test.go` `cb6b65a93100ade1a86b5bc1fb4b4d45fbdf89974d5d11b9cc683f63c0b0c1be`; `main_test.go` `4f3c6290353236c1e40437b8a3b4220f8227c4982961de1d8a2856051af5cc7f`.
