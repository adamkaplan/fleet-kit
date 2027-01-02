# Caretaker step 3a Go wiring results

## Immutable input

- Required immutable base: `557d245ce15a1f8d37132189ab80140df0fbc561`
- Verified base tree: `46a5cb1b61445dc3db1d992ff0f7714828f2ef2d`
- Verified merge parents: `c494837488f9d6d96a4bf3c2dbe1121239306723` and `16db3b48f6ae31ce13b884a710f48985f98d2309`
- Before editing, both parents passed `git merge-base --is-ancestor` at the exact base.
- No fetch, in-pod merge, push or deployment command was used.

## Production boundary

`governance/internal/kernel/caretaker.go` exposes closed, fail-closed wrappers for all accepted Caretaker JSON-RPC methods. Unknown, missing and trailing result shape is rejected. `governance/internal/service/caretaker.go` is an I/O shell: it reads exact PostgreSQL facts, allocates and durably records a non-reused runtime identity, calls the compiled kernel once, persists the returned answer, or opens one named visible duty. It does not reclassify launch, generation, overlap, lifecycle, health, replacement, progress or duty decisions.

`governance/internal/journal/caretaker_store.go` and the adjacent schema additions persist permissions, independent service leases, fixed service/resource identity, full registry and replacement history, runtime allocation, retirements and progress. Permission and lease tables remain independently written; launch request data cannot seed either one. Missing saved authority is represented only as a typed absent fact and cannot create an external effect.

The `fleetkit-governance caretaker-launch` command accepts a strict JSON request and obtains authority and service facts from PostgreSQL. Unknown request keys and trailing JSON fail before a kernel call.

## Crash/durability control

`reconcileUnackedResults` now closes exact result recovery duties for every result whose ACK is already durable, on every tick before processing unacked results. This closes the crash window after ACK insert commit and before `closeResultDuties`, without creating a second ACK row or changing result data. Completion continues to require both zero unacked results and zero open result-recovery duties. A test-only crash point exists immediately after the committed ACK and before duty close; production command wiring does not expose it.

## Verification run in this worker

```text
cd governance
GOTOOLCHAIN=local go test ./internal/kernel -run 'TestCaretaker'
exit 0; ok example.com/acme-org/fleet-kit/governance/internal/kernel

cd governance
GOTOOLCHAIN=local go test -race ./internal/kernel -run 'TestCaretaker'
exit 0; ok internal/kernel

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

The final candidate commit and tree are reported by `git` after commit and by the handoff response; a commit cannot contain its own final SHA.
