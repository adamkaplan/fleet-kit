# Normalized trusted-Land receipt verification

`fleetkit.exec_client.trusted_land` contains a pure local receipt verifier and a
narrow, operation-neutral adapter for a provisional stored-result Land receiver.
The adapter is inactive in production: no command, supervisor, transport, or
landing path calls it. It owns no URL, token, HTTP client, subprocess, disk read,
credential, queue, or status writer.

The injected receiver is the only outside-call seam. It receives one closed
`TrustedLandRequest` made from normalized durable identity. It receives neither a
bundle path nor bundle bytes. The live Floor operation spelling, authentication,
state enums, receipt spelling, and authenticated issuer fields remain external
dependencies. This task binds none of them.

No `workspec.v1`, role catalog, configuration, right, credential, workflow, or
protected path changes. Lean exemption: this is stateless validation and test
wiring; it introduces no lifecycle, policy state fold, or transition engine. A
future receiver binding and status-source mapping is separately scoped policy
work.

## Identity and verification inputs

`LAND_IDENTITY_FIELDS` is the one production table for candidate, normalized
receipt, and request/reply identity names. `CANDIDATE_IDENTITY_FIELDS` and the
adapter request pairs are derived from it. Focused tests mutate every member in
that table.

| Input | Exact purpose | Focused test | Run-by-hand mutant |
| --- | --- | --- | --- |
| `work_id` | bind the saved work | `test_trusted_land_3_every_identity_member_and_scalar_type_has_one_mutant` | suffix the echoed work id |
| `result_id` | bind the saved accepted result | same identity-table test | suffix the echoed result id |
| `repo` | bind repository identity | same identity-table test | use a different neutral repository |
| `base_sha` | bind the ordered base commit | same identity-table test | replace the 40-hex base |
| `head_sha` / `candidate_head_sha` | bind the exact candidate commit | same identity-table test | replace the 40-hex candidate head |
| `candidate_tree_sha` / `tree_sha` | bind the tree carried by the verified candidate record | same identity-table test and `_5_exact_trees...` | return another tree while retaining the same head |
| `bundle_sha256` | bind the verified candidate checksum | same identity-table test | replace the 64-hex checksum |
| `bundle_bytes` / `bytes` | bind the verified candidate byte count, within the shared bundle limit | same identity-table test and adapter guard test | add one byte or exceed the shared maximum |
| `destination` | require and echo exactly `refs/heads/main` | verifier and adapter identity-table tests | use another ref or omit the reply echo |
| `state` | accept only terminal `landed`; pending/unknown retry | verifier and adapter pending/state tests | use `done`, a list, or an object |
| `landed_sha` | identify the landed commit | `test_trusted_land_4_terminal_and_land_status...` | use the candidate SHA or another 40-hex SHA |
| `landed_tree_sha` | require equality with the exact verified candidate tree | `_5_exact_trees...` | keep SHA equal but change tree |
| `land_checks_receipt` | require one successful exact `land/checks` receipt bound to the landed SHA/tree with a single matching `tree=` prefix | `_4_terminal_and_land_status...` | change context, state, SHA, tree, description, key set, or cardinality |
| `land_council_receipt` | require one successful exact `land/council` receipt bound to the landed SHA/tree | `_4_terminal_and_land_status...` | change context, state, SHA, tree, key set, or cardinality |

## Adapter inputs and outside calls

The adapter accepts only these normalized inputs:

- one saved result with the five exact `LAND_RESULT_REQUIREMENTS` values;
- one saved original grant with the same `work_id` and `result_id`, the same
  repository and destination, and the four exact `LAND_GRANT_REQUIREMENTS`
  values;
- one exact verified `candidate.bundle` manifest from the saved manifest, with
  no truncation and a byte count within the shared limit;
- one closed `verified_candidate` record whose `head_sha` equals that manifest
  and whose `tree_sha` names the tree to verify.

The input dictionaries are deliberately not proof of durability or
provenance. The future caller must load the result and original grant from the
durable records that own them. It must obtain `verified_candidate` from a
verified bundle inspection that binds `head_sha` to the manifest checksum and
bundle. This module checks the closed relationship between those caller-supplied
records; it does not re-read them from storage or effect-time authority.

No current FleetKit saved-result producer populates the eligible saved-result
plus original-grant shape. Bundle-coder `workspace_write` / `turn_evidence`
results, including the existing negative control, are refused. The adapter must
not be called until an admitted producer and the receiver's effect-time record
checks exist.

The deterministic replay key binds the fields in `LAND_REPLAY_FIELDS`: work,
result, repository, and destination. A changed candidate under the same result
ID keeps the same create-once key, and the old receipt is refused by exact
artifact identity. A lost reply remains pending; replay of the same exact input
produces the same request and output.

Every reply echoes all identity fields, including `destination`, plus the replay
key. `call_trusted_land_receiver` refuses any type or value mismatch, normalizes
the echoed identity, and then calls `verify_trusted_land_receipt`. It never
promotes a refusal or pending reply, invents a status, or bypasses checks/council.
The verifier proves consistency of normalized status objects. It does **not**
prove who issued them; the future normalizer must provide authenticated issuer or
status-source binding before activation.

| Input or outside call | Enforced behavior | Focused test | Run-by-hand mutant |
| --- | --- | --- | --- |
| saved result | every `LAND_RESULT_REQUIREMENTS` member has one single-fault wrong-value case; only `exec_role=coder` and satisfied `landed_commit` proceed | `test_trusted_land_adapter_1_every_saved_result_guard_has_one_single_fault` | mutate one saved-result member |
| original grant | every authority member has one wrong-value case; grant work and result identities must match exactly | `test_trusted_land_adapter_2_every_grant_guard_and_work_binding_has_one_mutant` | pair a valid same-repo grant with another work or result |
| saved candidate manifest | one exact manifest match, shared byte cap, no truncation, path, kind, or key drift | `test_trusted_land_adapter_3_manifest_and_verified_tree_guards_call_zero` | duplicate the candidate or change checksum, path, kind, size, or key set |
| verified candidate record | its closed head identity equals the manifest; invalid or unrelated tree fails before the receiver | same manifest/tree guard test | change the head while leaving the tree |
| injected receiver callable | receives one closed `TrustedLandRequest`; forbidden payload and transport data are absent | `test_trusted_land_adapter_0_eligible_grant_calls_once_with_closed_derived_request` | add a path, bundle body, token, or endpoint field |
| request/reply identity | every production identity member and replay key is echoed with exact type and value | `test_trusted_land_adapter_4_every_request_and_reply_member_is_exactly_echoed` | accept one mismatched or float-valued member |
| lost reply | `None` is pending; same exact input reuses request and replay key | `_5_lost_reply...` and `_6_same_result...` | randomize the key or issue a second key for one result |
| raw payload input | raw path, bytes, and signed URL are unknown top-level keys | `_7_closed_raw_inputs...` | accept bundle bytes or a signed URL |
| terminal refusal | bounded exact refusal remains a refusal | `_8_refusal_and_status...` | convert refusal into verified success |
| terminal Land | existing tree and checks/council verification is mandatory | `_8_refusal_and_status...` | skip one status or alter its exact binding |
| production module | no network, disk, command, queue, status-writer, or endpoint call occurs | `_9_production_module_has_no_transport_io_or_status_writer` | add `from urllib import request` or a direct status write; the AST guard fails |

All unknown top-level, adapter, reply, status, grant, and verified-candidate keys
are refused. Normalized inputs, saved rows, manifests, and replies are bounded by
one fixed JSON size, the shared bundle artifact byte limit, and closed key sets.
Failures use typed codes with bounded summaries. Two calls on the same exact
terminal receipt produce byte-equal verified objects without mutating either
input. Missing, pending, and unknown replies remain retryable and never produce a
verified success object.
