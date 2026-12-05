# Hygiene audit

Each row is a cleanup candidate, the decision, and the evidence that supports it. Re-run the command to check a row.

| Item | Decision | Evidence |
|---|---|---|
| Tracked `__pycache__` / `*.pyc` | already clean | `git ls-files \| grep -E '__pycache__\|[.]pyc$' \| head` prints nothing; `.gitignore` already holds `__pycache__/` and `*.pyc`. |
| `cloud/launcher/cloud-worker` | already clean | `git ls-files -s cloud/launcher/cloud-worker` shows mode 120000 (a symlink); `git cat-file -p :cloud/launcher/cloud-worker` prints `cloud_worker.py`. |
| `cloud/worker/bin/{cloud_channel,cloud_channel_server,cloud_cli,cloud_client,cloud_hub,cloud_relay}.py` | kept: needed by `cloud/worker/Dockerfile` (a `COPY` line) | `cmp bin/$f.py cloud/worker/bin/$f.py` reports identical for all six. The image build context is `cloud/`, so `bin/` is outside it and the files are copied in. Listed in `cloud/worker/copies.tsv`; byte-identity is pinned by `cloud/launcher/tests/test_worker_copies.py` and `bin/test-cloud-hub`. |
| `bin/path_walk.py` = `cloud/launcher/path_walk.py` | kept: needed by `cloud/worker/Dockerfile` (a `COPY` line) | `cmp` reports identical. `cloud/worker/tests/test_dockerfile_pg_bundle.py` (`BIN_COPIES`) pins the copy, and `cloud/launcher/cloud_worker.py` names both in `CODE_IDENTITY_FILES`. |
| `bin/plan_check.py` = `cloud/worker/plan_check.py` | kept: needed by `cloud/worker/Dockerfile` (a `COPY` line) | `cmp` reports identical. Listed in `cloud/worker/copies.tsv` and checked by `cloud/launcher/tests/test_worker_copies.py`. |
| `bin/switchboard/import_v1.py` and its row | kept: referenced by `bin/fleet-switchboard.parts` | The assembler manifest lists the part; `docs/architecture.md`, `tests/switchboard/test_closure.py` and `docs/review-laws/impact-matrix.json` name it; the `import-v1` command is served from it (`bin/switchboard/import_v1.py`: `V1_MOVE_COMMANDS`). |
| `infra/modules/legacy-vm-monitoring.bicep` | kept: referenced by `infra/main.bicep` | `module legacyVmMonitoring 'modules/legacy-vm-monitoring.bicep'` is a live `module` statement. |
