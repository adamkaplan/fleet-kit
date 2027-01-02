# Caretaker step 3a joint repair results

- Start: `fc9b48db539179d214c1cd2df175c7787cee9d0f`.
- Base parent/tree retained unchanged at the start: `525a10be2f07c4c9be6007b7ea275afe27aded81` /
  `3df696aed2b12cb6245b2227fcfbceb9238bccd2`.
- Final candidate commit and tree are reported with the local bundle. This file is not self-hashed.

All RED controls below are native-decide mutations or exact negative vectors; all GREEN controls pass. The repair keeps
all ten previously repaired behaviors and does not add a second policy implementation.

| # | Old production defect / exact RED | Lean repair / GREEN evidence | Closed reviewer-CoS row |
|---|---|---|---|
| 1 | Launch and replacement returned `service.registrationId` as the Caretaker ID; `runtimeIdentity == service.registrationId` was accepted. The identity theorem makes the service-ID-as-Caretaker case refuse, and reused/history cases are red vectors. | `LaunchInput.caretakerRegistrationId`, `ReplacementInput.runtimeIdentity`, registry/history uniqueness, retired registration uniqueness, fresh successor output, and separate service registration. `service_and_caretaker_identity_are_separate`, reused launch/replacement vectors, and fresh spawn/replay RPC rows pass. | Service/Caretaker identity, A/C independence, old-action refusal, fresh replacement identity, registry-history reuse. |
| 2 | `SavedLease` carried permission ID/version and validated grant renewal as lease authority. The renewed-grant control would fail if lease validity consulted the permission. | Lease contains only readable/present, exact scope, holder/generation, expiry, and service registration. `leaseValid` is permission-independent; `permissionValid` independently validates item, operation, graph, grant, areas and six resources. `lease_survives_independent_grant_renewal` and renewed lease/permission vectors pass. | Permission-independent Step 2 service lease and independently renewed per-item grant. |
| 3 | `normalizePath` silently removed malformed segments, accepting traversal aliases and trailing/absolute forms. The exact native-decide and RPC controls now refuse. | `pathCanonical` rejects empty components, `.`, every `..`, absolute, repeated/trailing separator forms. It is used for requested areas and saved permission areas in launch/replacement before replay and for permission/isolation validation; component prefix still allows `cmd` ↔ `cmd/floor-controller` and excludes `cmdline`. | All path/content traversal and scope ambiguity. |
| 4 | Epic identity could be empty or loose. The empty epic case would have launched. | `launchScopeComplete`, permission binding, replacement and isolation require a nonempty exact epic and validate it against `allowed_epics`. `canonical_paths_and_epic_are_required` and empty/changed epic vectors pass. | Required nonempty epic identity. |
| 5 | Replay compared only a partial saved record and omitted six resources. Resource-mutant RED vector changes queue/epic and must conflict. | Exact request-key namespace lookup precedes permission expiry, then compares role, full scope/work graph/content, areas, authority, service identity, endpoint/destination and queue/blob/supervisor/charter/epic/child landing. `replay_binds_all_resources` and foreign-first/changed-content/replay-before-expiry vectors pass. | Exact content-scoped replay and six-resource persistence. |
| 6 | Existing successor lookup filtered by request key, allowing another successor at the same coordinate. Different-key successor is now a RED row. | A same-coordinate/generation successor closes the coordinate regardless of request key; exact content replays, changed content conflicts, unrelated initiative scope is independent. Successor matching includes the full graph and fresh runtime ID. | One successor per coordinate/generation; exact replay; independent scoped initiative. |
| 7 | Isolation accepted any nonzero generation and compared Caretaker registration with the service registration. Future/stale generation and wrong/missing saved Caretaker registration are RED rows. | `EnvironmentIsolationInput` carries saved active Caretaker generation/registration. Exact generation and Caretaker ID must match; the Caretaker ID must differ from the service registration; lease still binds service registration/scope/expiry. `isolation_binds_saved_caretaker_generation_and_registration` passes. | Saved Caretaker generation/registration, stale/future action refusal, scoped lease binding. |
| 8 | Replacement replay returned caller count and progress replay used an unscoped boolean; duplicate required keys could falsely complete. | Successor replay returns `ReplacementRecord.replacementCount`. Progress replay uses an exact `SavedProgressRecord` keyed by request, scope, initiative, operation, work, digest, required keys and results. Caller count is not policy state. Duplicate required keys refuse; missing/open/unknown remain non-advance. `one_successor_and_saved_count_are_exact` and progress exactness theorems/vectors pass. | Saved count/progress exactness and no false completion. |

## Retained prior behavior

Unreadable-registry refusal, exact scoped coordinate overlap, foreign-row replay lookup, expired-permission replay, replacement read/generation fences, six permission ceilings, generation history, scoped health, visible-duty behavior, and exact running-plan handling remain covered by their original RED mutation theorems and passing controls.

## Outside-call / IO shape and Go handoff

The JSON-RPC shell only parses exact shapes and calls these pure Lean decisions. It persists/returns the fresh Caretaker ID, never the service registration, for launch and replacement. `Main.lean` has closed parser fields for `caretaker_registration_id`, the separate `service_registration_id` lease, registration history, saved active Caretaker generation/registration, six successor resources, and `saved_progress` records. The parser guard probes missing, wrong-type and trailing fields, including the new runtime Caretaker ID and scope/lease fields.

Future Step 3a Go inputs are explicitly: service registration; fresh Caretaker runtime ID; separate namespace lease; saved per-item permission/grant areas and max replacements; saved active Caretaker generation/registration; six fixed resources (queue, blob, supervisor, charter, epic, child landing); and full progress/duty records. Go must allocate and persist a fresh Caretaker ID before start, never reuse it, and use one Step 2 lease across A/C.

## Verification

With pinned Lean 4.37.0 and `ELAN_NO_SYNC=1 LEAN_NUM_THREADS=1`:

- `lake build`: `Build completed successfully (50 jobs)`, zero warnings.
- Direct Lean checks for `CaretakerGovernance.lean` and `CaretakerGovernanceTests.lean`: zero output/warnings/holes.
- `vectors.json`: `115/115`.
- `caretaker-step3a-vectors.json`: `197/197` expanded rows.
- vector guard: `197 closed rows, all derived families and parser probes present`.
- `git diff --check`: clean.
- Production and test Lean sources contain no `sorry`, `admit` tactic, custom axiom, `unsafe`, `implemented_by`, `csimp`, or skip.

## Deferred items (not product blockers in this repair)

1. Workflow ACR omission in `.github/workflows/*` is orchestrator-owned CI wiring and was not changed.
2. General completeness-guard cleanup and legacy documentation drift remain documentation/test follow-up work.
3. External ACR/delta review and bundle verification occur at the orchestrator handoff.
