# Caretaker step 3a final repair results

- Required start: `ca1f65beada355cb237cafcf189754109fd8e3dc` at tree
  `bc3d391a1686542f69219bd6aef5bb43824651b1`.
- The final candidate commit and tree are reported with the local handoff; this file is not self-hashed.
- The parser still requires the `epic_id` JSON field and accepts the exact empty string.

## Seven repaired blockers

| Blocker | Authoritative Lean repair | One-condition RED and positive controls |
|---|---|---|
| B1 optional epic | Empty epic is valid (`epicId.isEmpty || allowedEpics.contains epicId`); nonempty epic remains an exact allow-list binding. Saved epic content remains part of replay. | Empty launch, replacement, isolation, and exact replay controls; parser missing-field refusal; unapproved and changed-epic conflicts. |
| B2 one successor slot | `sameReplacementCoordinate` closes identity, initiative, item, current generation, and required successor generation only. Plan, operation, graph, request key, and content remain replay comparisons. | Separate plan-only, operation-only, graph-only slot conflicts; exact replay and unrelated-scope controls. |
| B3 takeover-independent replay | Saved service registration remains parsed and retained, but is excluded only from launch/successor exact replay. New actions still validate the current lease/registration. | Holder + holder-generation + service-registration takeover replays for launch/replacement; service-ID-only conflict remains. |
| B4 authoritative request-key lookup | Launch replay lookup is closed by request key plus tenant namespace, then compares every saved request/output field. Tenant-foreign collisions are independently scoped; same-namespace content changes conflict. Replacement slot/request-key lookup similarly prevents a fresh spawn. | Role, initiative, item, graph, scope, grant, plan, operation, areas, charter, endpoint, queue, and epic one-field conflict matrix. |
| B5 replacement replay before replaced-current guard | Exact saved successor replay precedes the replaced-current check. The guard applies only when there is no successor slot. | Already-replaced current ID replays; the same one-condition fresh spawn refuses. |
| B6 live registry integrity | A live scoped saved row with empty or noncanonical approved areas fails closed before overlap/new launch. Requested and permission areas remain canonical. | Empty, trailing-slash, and traversal saved-area RED controls; component-aware sibling/parent-child positives remain green. |
| B7 replay before mutable permission shape | Saved permission area shape is not checked before exact replay. A genuinely new launch/spawn validates it and all existing authority/lease checks. | Launch and replacement exact replays with malformed current permission areas; new-action RED controls. |

## Verification

With pinned Lean 4.37.0 and `ELAN_NO_SYNC=1 LEAN_NUM_THREADS=1`:

- `lake build`: `Build completed successfully (50 jobs)`, zero warnings.
- `python3 fsm/generic-exec-kernel/test_caretaker_step3a_vectors.py`: `230 closed rows, all derived families and parser probes present`.
- Generic replay: `115/115`, zero failures, exit 0.
- Final Caretaker replay: `230/230`, zero failures, exit 0.
- The Lean test target runs all named B1-B7 `native_decide` controls as part of `lake build`.
- `git diff --check`: clean.
- Production and test Lean sources have no proof holes, custom axioms, `unsafe`, `implemented_by`, or warnings.

No Go policy copy, shell wiring, installation, push, PR, merge, rebase, deployment, or unrelated cleanup is included.

## Orchestrator-only follow-up

The isolated ACR, delta review, and any bundle transfer remain outside this candidate.
