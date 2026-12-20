# ACA Switchboard Receiver Packaging Inventory

Minimal reproducible packaging for running `tools/in-cluster-switchboard-server` in Azure Container Apps (non-root, stdlib-only, compiled Lean 4.36.0 policy kernel, build-time `CODE_SHA` and provenance).

## Added Files

| Path | Purpose |
|---|---|
| `cloud/switchboard/Dockerfile.aca` | Reproducible non-root (`USER 10001:10001`) multi-stage image: digest-pinned `ubuntu:24.04` builder downloads and SHA256-verifies Lean 4.36.0 to compile `fleet-receiver-kernel`; digest-pinned `python:3.12-slim` runtime stage verifies `/usr/local/bin/fleet-kernel --version` and `--replay` on all 17 golden vectors, enforces immutable root-owned `/run/home` and `/run/home/app`, bakes `/run/home/app/CODE_SHA` and `/run/home/app/provenance.json`, and exposes `:8080` with `/healthz` `HEALTHCHECK`. |
| `cloud/switchboard/aca_switchboard_entry.py` | Thin stdlib-only entrypoint delegating startup policy (non-root UID, immutable root-owned real directories for `/run/home` and `/run/home/app`, pinned `CODE_SHA`, and `SWITCHBOARD_AUTH_SECRET` extraction) to `fleetkit/core/receiver_kernel.py`, canonicalizing HTTP/2 lowercase headers, enforcing `0700` state dir and `0600` non-clobbering `config.json` bootstrap (failing closed on `OSError`), and launching `tools/in-cluster-switchboard-server`. |
| `fleetkit/core/receiver_kernel.py` | Thin stdlib JSON-RPC 2.0 adapter serializing shared `KernelClient` calls under a per-client lock and failing closed on absent, non-executable, crashed, or malformed/mismatched kernel responses. |
| `fsm/receiver-kernel/ReceiverKernel.lean` | Single source of truth Lean 4.36.0 policy model with complete proofs (0 `sorry`, 0 warnings) for historical Floor PG receipt drain routing (`decideDrainRoute`) and ACA container startup policy (`decideEntryPolicy`). |
| `fsm/receiver-kernel/Main.lean` | Native newline-delimited JSON-RPC 2.0 server (`fleet-receiver-kernel`) supporting `kernel.hello`, `kernel.shutdown`, `receiver.drain_route`, `receiver.entry_policy`, `--version`, and `--replay`. |
| `fsm/receiver-kernel/vectors.json` | 17 checked-in golden vectors (`D1..D7`, `E1..E10`) verified by native `--replay` and JSON-RPC parity tests. |
| `fsm/receiver-kernel/lakefile.toml`, `lean-toolchain` | Pinned Lean 4.36.0 Lake manifest (`leanprover/lean4:v4.36.0`). |
| `tests/switchboard/test_receiver_kernel.py` | Offline regression, golden-parity, concurrency, malformed-reply, and historical-drain deferral/rejection tests wired into `bin/test-switchboard`. |
| `tests/switchboard/test_aca_receiver_packaging.py` | Synthetic stdlib-only unit tests for entrypoint `main()`, helpers, and Dockerfile invariants wired into `bin/test-switchboard`. |
| `tests/switchboard/test_historical_drain.py` | Offline regression tests for unavailable, absent, and reused-worker in-memory PG receipt drain wired into `bin/test-switchboard`. |
| `tests/fixtures/fake_receiver_kernel.py` | Offline stdlib JSON-RPC 2.0 test fixture used when no compiled Lean binary is present on a clean checkout/CI runner. |
| `cloud/switchboard/ACA_PACKAGING_INVENTORY.md` | This inventory. |

## Runtime Environment Contract (Names Only)

- **Required at build time:** `GIT_COMMIT` (`--build-arg GIT_COMMIT=<40-char git sha>`).
- **Default image env (overridden per deployment):** `HOME=/run/home`, `TMPDIR=/tmp`, `PYTHONPATH=/run/home/app`, `FLEET_KERNEL_BIN=/usr/local/bin/fleet-kernel`, `SWITCHBOARD_MODE=active`, `CW_CLOUD_NAMESPACE=cw`.
- **Injected by ACA app config (never baked into image):** `CW_FLOOR_URL`, `FLOOR_HTTP_URL`, `FLEET_SWITCHBOARD_TOKENS` (secretRef), `SWITCHBOARD_AUTH_SECRET` (secretRef), `OPENCODE_EXECUTABLE`.

## Verification Commands

```sh
# 1. Lean 4.36.0 receiver policy kernel + 17/17 golden replay
(cd fsm/receiver-kernel && lake build -KleanOptions='[{"name":"warningAsError","value":true}]' && .lake/build/bin/fleet-receiver-kernel --replay vectors.json)

# 2. Wired switchboard unit suites
./bin/test-switchboard -k TestReceiverKernel TestReceiverContinuity TestHistoricalDrain TestAcaReceiverPackaging

# 3. Clean-context local container build (from repo root)
docker build --platform=linux/amd64 --build-arg GIT_COMMIT="$(git rev-parse HEAD)" -f cloud/switchboard/Dockerfile.aca -t aca-switchboard:local .
```
