# Caretaker step 3a Go wiring results

## Immutable input

- Required immutable base: `2511143447fa32cb7885382916de95e069b1320e`
- Verified base tree: `8d38d642879b91a93034527a4afd173d42963cc7`
- Verified merge parents: `376a0665687d6314c3040cc118f9474544cd2924` and `13ace6b130d6dc8fc9658d3fff80865cd6421a78`
- Before editing, both parents passed `git merge-base --is-ancestor` at the exact base.
- No fetch, in-pod merge, push or deployment command was used.

## Production boundary

`governance/internal/kernel/caretaker.go` exposes closed, fail-closed wrappers for all accepted Caretaker JSON-RPC methods. Duplicate, unknown, missing, null, trailing and decision-inconsistent result shapes are rejected. `governance/internal/service/caretaker.go` is an I/O shell: it reads exact PostgreSQL facts, allocates a runtime identity in memory, calls the compiled kernel once, and emits a launch or replacement result only after the runtime and registry effect commit together. Refusal and save failure do not claim a runtime. Production methods accepting arbitrary authority, health, progress, generation or duty facts are not exposed.

`governance/internal/journal/caretaker_store.go` and the adjacent schema additions persist permissions, independent service leases, fixed service/resource identity, full registry and replacement history, runtime allocation, retirements and progress. Persisted records require closed, non-null member sets recursively, including nested identities and progress items. Permission and lease tables remain independently written; launch request data cannot seed either one. Launch save checks the exact registry, authority, lease and service snapshots read by Lean. Registry and progress/replacement request keys include the full tenant, environment and repository scope using length-prefixed composition.

The `fleetkit-governance caretaker-launch` command accepts strict, bounded JSON and obtains authority and service facts from PostgreSQL. Excess input is rejected before decoding; duplicate, unknown and trailing JSON fails before a kernel call. Kernel stdout is also bounded.

## Crash/durability control

`reconcileUnackedResults` closes exact result recovery duties for every result whose ACK is already durable, on every tick before processing unacked results. ACK-driven closure is restricted to the closed recovery kinds emitted by result handling; unrelated approval, transport and event duties remain untouched. Completion continues to require zero unacked results and zero open result-recovery duties. A test-only crash point exists immediately after the committed ACK and before duty close; production command wiring does not expose it.

## Verification run in this worker

```text
cd governance
go test -run 'TestStrictProductionJSONRejectsExcessBeforeDecode|^TestCaretakerResult' ./cmd/fleetkit-governance ./internal/kernel
exit 0; command and kernel strict-result controls passed

cd governance
go test -run '^TestCaretakerSavedFactRequiresClosedNonNullShape$' ./internal/journal
exit 0; persisted-fact closed-shape control passed

cd governance
GOTOOLCHAIN=local go test ./... -run '^$'
exit 0; compile-only checks passed for all Go packages

cd governance
GOTOOLCHAIN=local go build ./cmd/fleetkit-governance ./cmd/fleetkit-governance-test
exit 0; production and test commands built

git diff --check
exit 0; no output
```

## Not run in this light worker

The worker has no prebuilt Lean artifacts or disposable PostgreSQL process configured. Pinned Lean 4.37 build/vector replay, PostgreSQL integration, race/crash/process-restart, production-binary and full-repository suites were therefore not claimed as passing. They remain heavy-executor verification items. No skipped result is represented as a pass.

## 2cf join repair

The repair keeps the 230 Caretaker vectors unchanged and makes the Go boundary
strictly typed, with closed production request shapes and bounded JSON depth.
Permission, service, replacement-event and request keys now carry the trusted
namespace in length-prefixed database identities. Replacement commits compare the
same namespace-local registry revision that Lean read, while lifecycle retirement
CASes the complete saved row. Public result-duty recovery kinds are immutable to
callers; ACK reconciliation can close only the exact result recovery family.

Focused checks completed in the light worker:

- `lake build` in `fsm/generic-exec-kernel`
- Caretaker Step 3a vector guard: 230 rows, zero parser probes rejected
- focused Go strict-shape, kernel-result and persisted-fact controls
- Go compile-only checks for all packages
- `git diff --check`
- the requested Step 0a, toolchain-pin, vendored-kernel and carry controls
- switchboard role-file and hygiene controls with zero skips

The real PostgreSQL/race/crash classes were not run because no disposable database
or process harness was configured. Full Go execution similarly lacked the required
production binary, kernel and database environment variables. `tools/guard-set --run`
was attempted but timed out after exposing repository-wide pre-existing failures;
the unrelated scaffold failures were reproduced on the proof-only base. No such
unrun or failing item is represented as a pass.

The final candidate commit and tree are reported by `git` after commit and by the handoff response; a commit cannot contain its own final SHA.
