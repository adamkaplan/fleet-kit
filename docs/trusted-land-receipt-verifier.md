# Normalized trusted-Land receipt verification

`fleetkit.exec_client.trusted_land` contains the pure local verifier plus a
narrow, operation-neutral adapter for a provisional stored-result Land receiver.
The adapter is inactive in production: no command, supervisor, or transport
calls it, and it has no URL, transport token, HTTP library, subprocess, or
credential configuration. Its only outside-call seam is an injected callable
receiving a closed `TrustedLandRequest` made from durable accepted-result state,
the saved verified `candidate.bundle` manifest, and a computed candidate tree.

The live Floor operation spelling, authentication, state enums, and receipt
spellings remain pending. The provisional mapping is closed so only that future
external mapping must change. This task makes no `workspec.v1`, role catalog,
configuration, rights, credential, workflow, or protected-path change.

## Inputs and controls

The production `CANDIDATE_IDENTITY_FIELDS` table is authoritative; focused tests
mutate every receipt member from that table rather than copying a test list.

| Input | Exact purpose | Focused test | Run-by-hand mutant |
| --- | --- | --- | --- |
| `work_id` | bind the saved work | `test_trusted_land_3_every_production_identity_member_has_one_exact_mutant` | suffix the receipt work id |
| `result_id` | bind the saved accepted result | same identity-table test | suffix the receipt result id |
| `repo` | bind repository identity | same identity-table test | use a different neutral repository |
| `base_sha` | bind the ordered base commit | same identity-table test | replace the 40-hex base |
| `head_sha` / `candidate_head_sha` | bind the exact candidate commit | same identity-table test | replace the 40-hex candidate head |
| `candidate_tree_sha` | bind the candidate tree | same identity-table test and `_5_exact_trees_are_required...` | replace the candidate tree while copying the text elsewhere |
| `bundle_sha256` | bind the saved verified manifest checksum | same identity-table test | replace the 64-hex checksum |
| `bundle_bytes` | bind the saved verified manifest size | same identity-table test | add one byte to the receipt count |
| `destination` | require exactly `refs/heads/main` | same identity-table test | use another ref |
| `state` | accept only terminal `landed`; pending/unknown retry | `_1_missing_pending_and_unknown...` and `_4_terminal_and_land_status...` | omit the reply, then use `pending`, `unknown`, or `done` |
| `landed_sha` | identify the landed commit | `_4_terminal_and_land_status...` | use the candidate SHA or another 40-hex SHA |
| `landed_tree_sha` | require equality with the exact candidate tree | `_5_exact_trees_are_required...` | keep SHA equal but change tree |
| `land_checks_receipt` | require exactly one successful `land/checks` receipt bound to landed SHA/tree and a `tree=` prefix | `_4_terminal_and_land_status...` | change context/state/SHA/tree/description, duplicate it, or remove it |
| `land_council_receipt` | require exactly one successful `land/council` receipt bound to landed SHA/tree | `_4_terminal_and_land_status...` | change context/state/SHA/tree, duplicate it, or remove it |

## Adapter inputs and outside calls

Every adapter request is derived from one accepted saved result whose proof is
satisfied `landed_commit` and whose original grant is exactly `land_gated`,
`repo_access=write`, `landing_policy=main_gated`, and `refs/heads/main` in the
same repository. Bundle-coder `workspace_write` / `turn_evidence` is refused.
The result journal's single saved `candidate.bundle` manifest must equal the
already verified manifest passed to the adapter. The request contains no path,
body, signed URL, receipt body, transport, token, or endpoint. Its deterministic
idempotency key binds the exact durable replay resource (work, result, repo,
and destination), so a lost reply is replayed with the same create-once key.
A changed candidate under that result ID therefore cannot obtain a new key. A
missing result is retryable pending, never
landed. Every terminal reply is normalized and sent through
`verify_trusted_land_receipt`; the adapter cannot synthesize status or bypass
checks/council verification.

| Input or outside call | Enforced behavior | Focused test | Run-by-hand mutant |
| --- | --- | --- | --- |
| saved accepted `landed_commit` result | only satisfied accepted `done` result can proceed | `test_trusted_land_adapter_1_bundle_coder_workspace_write_and_turn_evidence_call_zero` | remove the accepted/proof guard |
| original main-gated grant | exact grant, repo, and destination are present | `test_trusted_land_adapter_2_every_source_guard_mutant_calls_zero` | remove the grant check or change the landing policy |
| saved candidate manifest | exactly one `candidate.bundle` equals the verified manifest; one result ID keeps one replay key | `test_trusted_land_adapter_5_same_result_with_different_candidate_refuses_or_replays_mismatch` | accept a changed checksum or issue a second key for the same result |
| computed candidate tree | a missing/invalid exact tree fails before the call | `test_trusted_land_adapter_2_every_source_guard_mutant_calls_zero` | accept an empty tree |
| closed adapter input | raw path, bytes, or signed URL are unknown keys | `test_trusted_land_adapter_6_raw_path_bytes_and_url_are_closed_input_refusals` | resend raw bundle bytes |
| injected receiver callable | receives one closed `TrustedLandRequest`, only identity and idempotency key | `test_trusted_land_adapter_0_eligible_original_main_grant_calls_once_with_closed_request` | add a path/body/token field to the request |
| lost receiver reply | `None` is pending; replay uses the same identity and key | `test_trusted_land_adapter_4_lost_reply_replays_same_create_once_key_and_exact_output` | drop or randomize the idempotency key |
| provisional reply identity | every echoed identity field is exact before normalized verification | `test_trusted_land_adapter_3_every_reply_identity_mutant_reaches_only_verifier` | accept one mismatched echoed receipt field |
| terminal refusal | exact bounded refusal reason remains a refusal | `test_trusted_land_adapter_7_terminal_refusal_and_normalized_verifier_cannot_bypass_checks` | convert refusal state into verified success |
| terminal landed reply | existing exact checks/council/tree verifier is mandatory | `test_trusted_land_adapter_7_terminal_refusal_and_normalized_verifier_cannot_bypass_checks` | skip `verify_trusted_land_receipt` or accept a mismatched receipt |
| production module | no network, endpoint, disk, command, queue, URL, or status writer import/use exists | `test_trusted_land_adapter_8_production_module_has_no_transport_io_or_status_writer` | add a direct status write; the anchored source test must fail |

All unknown top-level, adapter, reply, or status keys are refused, normalized inputs are bounded,
and failures use fixed typed codes with bounded summaries. Two calls on the same
exact terminal receipt produce byte-equal verified objects without mutating
either input. Missing, pending, and unknown replies remain retryable and never
produce a verified success object.
