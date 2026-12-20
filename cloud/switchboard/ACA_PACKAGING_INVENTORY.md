# ACA Switchboard Receiver Packaging Inventory

Minimal reproducible packaging for running `tools/in-cluster-switchboard-server` in Azure Container Apps (non-root, stdlib-only, build-time `CODE_SHA` and provenance).

## Added Files

| Path | Purpose |
|---|---|
| `cloud/switchboard/Dockerfile.aca` | Reproducible non-root (`USER 10001:10001`) `python:3.12-slim` image copying tracked `bin/`, `tools/`, `fleetkit/`, `cloud/`, `docs/`, `shims/` into `/run/home/app/`, enforcing `ARG GIT_COMMIT`, baking `/run/home/app/CODE_SHA` (`compute_code_tree_hash`) and `/run/home/app/provenance.json`, exposing `:8080` with `/healthz` `HEALTHCHECK`. |
| `cloud/switchboard/aca_switchboard_entry.py` | Stdlib-only entrypoint implementing `SWITCHBOARD_AUTH_SECRET` `secret=` extraction, lowercase HTTP/2 header canonicalization (`X-Switchboard-Auth`, `X-Switchboard-Report-Id`, `X-Switchboard-Report-Digest`), `0700` state dir enforcement, `0600` non-clobbering `config.json` bootstrap from `OPENCODE_EXECUTABLE`, and `/run/home/app/CODE_SHA` fallback before launching `tools/in-cluster-switchboard-server`. |
| `fsm/aca-receiver-entry/AcaReceiverEntry.lean` | Lean 4.36.0 `module` contract with complete proofs (no unproven placeholders or custom postulates) and `decide` non-vacuity witnesses for secret extraction, header canonicalization, non-clobbering config merge, and fail-closed build gate. |
| `fsm/aca-receiver-entry/lakefile.toml` | Lake library manifest for `AcaReceiverEntry`. |
| `fsm/aca-receiver-entry/lean-toolchain` | Pinned Lean toolchain (`leanprover/lean4:v4.36.0`). |
| `tests/test_aca_receiver_packaging.py` | Synthetic stdlib-only unit tests for entrypoint helpers and static Dockerfile invariants. |
| `cloud/switchboard/ACA_PACKAGING_INVENTORY.md` | This inventory. |

## Runtime Environment Contract (Names Only)

- **Required at build time:** `GIT_COMMIT` (`--build-arg GIT_COMMIT=<40-char git sha>`).
- **Default image env (overridden per deployment):** `HOME=/run/home`, `TMPDIR=/tmp`, `PYTHONPATH=/run/home/app`, `FLEET_KERNEL_BIN=/usr/local/bin/fleet-kernel`, `SWITCHBOARD_MODE=active`, `CW_CLOUD_NAMESPACE=cw`.
- **Injected by ACA app config (never baked into image):** `CW_FLOOR_URL`, `FLOOR_HTTP_URL`, `FLEET_SWITCHBOARD_TOKENS` (secretRef), `SWITCHBOARD_AUTH_SECRET` (secretRef), `OPENCODE_EXECUTABLE`.

## Verification Commands

```sh
# 1. Lean 4.36.0 startup model
(cd fsm/aca-receiver-entry && lake build)

# 2. Synthetic unit tests
python3 -B -m unittest -v tests/test_aca_receiver_packaging.py

# 3. Offline local container build (from repo root)
docker build --build-arg GIT_COMMIT="$(git rev-parse HEAD)" -f cloud/switchboard/Dockerfile.aca -t aca-switchboard:local .
```
