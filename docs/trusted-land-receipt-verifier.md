# Normalized trusted-Land receipt verification

`fleetkit.exec_client.trusted_land` is a pure, local verifier for a normalized
trusted-Land receipt. It has **no outside call**: it consumes only a bounded
candidate identity derived from a durable accepted result plus its already
verified `candidate.bundle` manifest, and one normalized receipt. It never
accepts a bundle path, bundle body, URL, artifact payload, or transport handle.
Transport wiring is pending one confirmed Floor receiver. No external Floor
contract is guessed, no credential is present, and this helper is not called by
a transport or landing command.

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

## Outside-call table

| Outside call | Verifier behavior | Focused test | Run-by-hand mutant |
| --- | --- | --- | --- |
| None | No network, disk, git, artifact, credential, queue, command, or URL operation occurs | `test_trusted_land_0_uses_only_saved_manifest_identity_and_never_fetches_body` | replace a fake fetch with one that raises; verification must still succeed |

All unknown top-level or status keys are refused, normalized inputs are bounded,
and failures use fixed typed codes with bounded summaries. Two calls on the same
exact terminal receipt produce byte-equal verified objects without mutating
either input. Missing, pending, and unknown replies remain retryable and never
produce a verified success object.
