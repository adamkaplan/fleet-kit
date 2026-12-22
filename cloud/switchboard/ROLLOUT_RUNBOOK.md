# Cloud Switchboard Rollout Runbook (`ca-cloud-switchboard`)

Operator runbook for rolling out a new `cloud-switchboard` image (`tools/in-cluster-switchboard-server` packaged by `cloud/switchboard/Dockerfile.aca`) to staging and then production (`ca-cloud-switchboard`).

- **Current baseline:** production `ca-cloud-switchboard` at revision `--0000006`; staging at revision `--0000004`.
- **Policy:** build only from merged `main`, verify every caller kind on staging first, execute **one** production update with zero message loss during the switch, and repair **forward-only**.

## Placeholders

Replace these with your environment values before running any command:

| Variable | Meaning |
|---|---|
| `$RG` | Azure resource group containing the Container Apps |
| `$ACR` | Azure Container Registry name (without `.azurecr.io`) |
| `$STAGING_APP` | Staging Container App name (currently at `--0000004`) |
| `$PROD_APP` | Production Container App name (`ca-cloud-switchboard`, currently at `--0000006`) |
| `$STAGING_URL` | HTTPS base URL of `$STAGING_APP` |
| `$PROD_URL` | HTTPS base URL of `$PROD_APP` |
| `$MAIN_SHA` | Exact 40-char commit SHA of merged `origin/main` |
| `$IMAGE_REF` | Immutable digest reference (`$ACR.azurecr.io/cloud-switchboard@sha256:...`) |
| `$SECRET` | Shared `SWITCHBOARD_AUTH_SECRET` for the target environment (loaded from your secret store, never committed or echoed to logs) |

---

## 1. Build from merged `main`

1. Start from a clean checkout of the merged `main` commit and record `$MAIN_SHA`:

   ```sh
   git fetch origin main
   MAIN_SHA="$(git rev-parse origin/main)"
   git worktree add --detach /tmp/sb-release "$MAIN_SHA"
   cd /tmp/sb-release
   ```

2. Verify `SWITCHBOARD_PINNED_SHA` in `cloud/k8s/switchboard.yaml` matches `compute_code_tree_hash(".")` at `$MAIN_SHA`:

   ```sh
   python3 -c '
   import importlib.machinery, importlib.util
   from pathlib import Path
   repo = Path(".")
   spec = importlib.util.spec_from_loader("ics", importlib.machinery.SourceFileLoader("ics", str(repo / "tools/in-cluster-switchboard-server")))
   mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
   print("code_tree_sha:", mod.compute_code_tree_hash(repo))
   '
   grep -A1 SWITCHBOARD_PINNED_SHA cloud/k8s/switchboard.yaml
   ```

   Stop if the two hashes do not match.

3. Build and push the reproducible `linux/amd64` ACA image using `cloud/switchboard/Dockerfile.aca` (which compiles the Lean 4.36.0 `fleet-receiver-kernel`, replays all 17 golden vectors, and bakes `/run/home/app/CODE_SHA` and `/run/home/app/provenance.json`):

   ```sh
   docker build --platform=linux/amd64 \
     --build-arg GIT_COMMIT="$MAIN_SHA" \
     -f cloud/switchboard/Dockerfile.aca \
     -t "$ACR.azurecr.io/cloud-switchboard:$MAIN_SHA" .
   docker push "$ACR.azurecr.io/cloud-switchboard:$MAIN_SHA"
   ```

4. Resolve and pin the **immutable digest** (`$IMAGE_REF`) and inspect the baked provenance before touching any environment:

   ```sh
   IMAGE_REF="$(docker inspect --format='{{index .RepoDigests 0}}' "$ACR.azurecr.io/cloud-switchboard:$MAIN_SHA")"
   echo "IMAGE_REF=$IMAGE_REF"
   docker run --rm --entrypoint /bin/sh "$IMAGE_REF" -c \
     '/usr/local/bin/fleet-kernel --version && cat /run/home/app/CODE_SHA && cat /run/home/app/provenance.json'
   ```

   Confirm `git_sha == "$MAIN_SHA"` and `code_tree_sha` matches step 2. Never deploy by mutable tag.

5. Record the current active revisions and digests for both staging and production:

   ```sh
   az containerapp revision list -g "$RG" -n "$STAGING_APP" -o table
   az containerapp revision list -g "$RG" -n "$PROD_APP" -o table
   ```

---

## 2. Deploy to staging first

1. Update `$STAGING_APP` to `$IMAGE_REF`:

   ```sh
   az containerapp update \
     --resource-group "$RG" \
     --name "$STAGING_APP" \
     --image "$IMAGE_REF"
   ```

2. Wait for the new staging revision (after `--0000004`) to report `Running` and `Healthy`, then verify `/healthz` and startup logs:

   ```sh
   az containerapp revision list -g "$RG" -n "$STAGING_APP" -o table
   curl -fsS "$STAGING_URL/healthz"
   az containerapp logs show -g "$RG" -n "$STAGING_APP" --tail 80
   ```

   Confirm startup logs show `server_started` and zero `fleet-receiver-kernel` startup refusals or `CODE_SHA` mismatches.

---

## 3. Exact caller checks (run all on staging before touching production)

Define a helper for authenticated requests (replace `$BASE_URL` with `$STAGING_URL` here, and `$PROD_URL` for non-destructive post-cutover checks):

```sh
req() {
  local method="$1" path="$2" auth="$3" body="${4:-}"
  if [ -n "$body" ]; then
    curl -sS -w '\nHTTP %{http_code}\n' -X "$method" \
      -H "Accept: application/json" -H "Content-Type: application/json" \
      ${auth:+-H "X-Switchboard-Auth: $auth"} \
      --data "$body" "$BASE_URL$path"
  else
    curl -sS -w '\nHTTP %{http_code}\n' -X "$method" \
      -H "Accept: application/json" \
      ${auth:+-H "X-Switchboard-Auth: $auth"} \
      "$BASE_URL$path"
  fi
}
```

### 3.1 Unauthenticated and malformed-header callers

| Check | Command | Expected |
|---|---|---|
| Health probe | `req GET /healthz ""` | `200` with `{"ok": true, ...}` |
| Missing auth on `/v1/mode` | `req GET /v1/mode ""` | `401` |
| Missing auth on `/v1/shadow-status` | `req GET /v1/shadow-status ""` | `401` |
| Missing auth on unknown route | `req GET /v1/does-not-exist ""` | `401` |
| Duplicate-spaced header key | `req POST /v1/send "agent=worker-smoke; agent=cos;session=ses_0123456789abcdef;secret=$SECRET" '{"to":"cos","text":"x"}'` | `401` |

### 3.2 Laptop relay (`agent=pane-relay`)

Set `RELAY_AUTH="agent=pane-relay;session=ses_0123456789abcdef;secret=$SECRET"`.

| Check | Command | Expected |
|---|---|---|
| Read mode | `req GET /v1/mode "$RELAY_AUTH"` | `200 {"mode": "..."}` |
| Full shadow-status | `req GET /v1/shadow-status "$RELAY_AUTH"` | `200` containing `v1_state`, `held_sends_disk`, `blocked_alert_disk` |
| Mirror-only cloud sync | `req POST /v1/cloud-sync "$RELAY_AUTH" '{"mirror_only":true}'` | `200 {"synced": 0, ...}` |
| Cloud record upsert + delete | `req POST /v1/cloud-record "$RELAY_AUTH" '{"worker":"rollout-smoke","record":{"worker":"rollout-smoke"}}'` then `'{"worker":"rollout-smoke","delete":true,"reason":"smoke"}'` | `200 {"recorded": true}` then `200 {"deleted": true}` |
| Push pane state | `req POST /v1/pane-state "$RELAY_AUTH" '{"agents":{},"at":1}'` | `200 {"commands": [...], "updated": 0}` |
| Canary send -> outbox -> ack | `req POST /v1/send "$RELAY_AUTH" '{"to":"pane-relay","text":"canary:rollout-check","canary":true}'`, `req GET /v1/pane-outbox "$RELAY_AUTH"`, `req POST /v1/pane-ack "$RELAY_AUTH" '{"ids":[<id>]}'` | `200` at each step; canary returned and acked |
| Standing orders read & plain-terminal write | `req POST /v1/orders "$RELAY_AUTH" '{"action":"list"}'`, `req POST /v1/orders "$RELAY_AUTH" '{"action":null}'` | `200` |
| Floor sessions proxy | `req GET '/v1/floor/sessions?limit=5' "$RELAY_AUTH"` | `200` |
| Legacy relay body sender | `req POST /v1/send "$RELAY_AUTH" '{"sender":"service-ops","to":"pane-relay","text":"canary:legacy","canary":true}'` | `200` (outbox entry has `"from": "service-ops"`) |

### 3.3 Chief of Staff (`agent=cos` and `agent=chief-of-staff`)

Set `COS_AUTH="agent=cos;session=ses_0123456789abcdef;secret=$SECRET"` and `CHIEF_AUTH="agent=chief-of-staff;session=ses_0123456789abcdef;secret=$SECRET"`.

| Check | Command | Expected |
|---|---|---|
| Read mode | `req GET /v1/mode "$COS_AUTH"` and `"$CHIEF_AUTH"` | `200` |
| Full shadow-status | `req GET /v1/shadow-status "$COS_AUTH"` | `200` containing `v1_state` |
| Standing orders list | `req POST /v1/orders "$COS_AUTH" '{"action":"list"}'` | `200` |
| Decisions list | `req GET /v1/decisions "$COS_AUTH"` | `200` |
| Intent list | `req GET /v1/intent "$COS_AUTH"` | `200` |
| Look-alike refusal | `req GET /v1/mode "agent=chief-of-testing;session=ses_0123456789abcdef;secret=$SECRET"` | `403` |

### 3.4 Caretaker (`session=ct-<slug>`)

Set `CT_AUTH="agent=rollout-ct;session=ct-rollout-smoke;secret=$SECRET"`.

| Check | Command | Expected |
|---|---|---|
| Promote own decision | `req POST /v1/decisions "$CT_AUTH" '{"action":"promote","id":"smoke-ct-1","title":"smoke"}'` | `200` (`"from": "rollout-ct"`) |
| Promote for another caller refused | `req POST /v1/decisions "$CT_AUTH" '{"action":"promote","id":"smoke-ct-2","title":"smoke","from":"other-ct"}'` | `403` (zero disk mutation) |
| Operator route refused | `req GET /v1/mode "$CT_AUTH"` | `403` |
| Counts-only shadow-status | `req GET /v1/shadow-status "$CT_AUTH"` | `200` with `v1_counts` only (no `v1_state`) |

### 3.5 Regular cloud agent (`agent=wrk_smoke` or `agent=worker-smoke`)

Set `AGENT_AUTH="agent=wrk_smoke;session=ses_0123456789abcdef;secret=$SECRET"`.

| Check | Command | Expected |
|---|---|---|
| Own outbox | `req GET /v1/pane-outbox "$AGENT_AUTH"` | `200` (only messages addressed to `wrk_smoke`) |
| Own ack | `req POST /v1/pane-ack "$AGENT_AUTH" '{"ids":[]}'` | `200` |
| Reads (`intent`, `decisions`, `orders` read, `floor/sessions`) | `req GET /v1/intent "$AGENT_AUTH"`, `req GET /v1/decisions "$AGENT_AUTH"`, `req POST /v1/orders "$AGENT_AUTH" '{"action":"list"}'`, `req POST /v1/orders "$AGENT_AUTH" '{"action":null}'`, `req GET '/v1/floor/sessions?limit=5' "$AGENT_AUTH"` | `200` |
| Counts-only shadow-status | `req GET /v1/shadow-status "$AGENT_AUTH"` | `200` with `v1_counts` only (no `v1_state`, no `held_sends_disk`, no contents) |
| Operator routes refused | `GET/POST /v1/mode`, `POST /v1/cloud-sync`, `POST /v1/cloud-record`, `POST /v1/pane-state`, `POST /v1/pane-command` | `403` on every route (zero state/disk mutation) |
| Standing orders write refused | `req POST /v1/orders "$AGENT_AUTH" '{"action":"add","charter":"acme/api#1","text":"x"}'` | `403` |
| Decision promote refused | `req POST /v1/decisions "$AGENT_AUTH" '{"action":"promote","id":"smoke-w","title":"x"}'` | `403` |
| Retire stranger refused | `req POST /v1/retire "$AGENT_AUTH" '{"worker":"other-agent","reason":"x"}'` | `403` (zero registry mutation) |
| Unknown route / unsupported method / dot-segment | `req GET /v1/does-not-exist "$AGENT_AUTH"`, `req PUT /v1/mode "$AGENT_AUTH"`, `req GET /v1/floor/sessions/../findings "$AGENT_AUTH"` | `404`, `405`, `404` |

### 3.6 Floor controller / platform callbacks (`session=floor-controller`)

Set `FLOOR_AUTH="agent=floor-controller;session=floor-controller;secret=$SECRET"`.

| Check | Command | Expected |
|---|---|---|
| Waiting-on event route reachable | `req POST /v1/waiting-on/event "$FLOOR_AUTH" '{}'` | `400` (reached handler, never `401`/`403`) |
| Operator route refused | `req GET /v1/mode "$FLOOR_AUTH"` | `403` |

### 3.7 Staging log check

```sh
az containerapp logs show -g "$RG" -n "$STAGING_APP" --tail 100
```

Verify:
- Every refused request logged a `v1_route_refused` JSON line with `method`, `route`, `caller`, `caller_kind`, and `status` only — **never** request body contents or secret values.
- Zero unhandled tracebacks or `fleet-receiver-kernel` errors.

Do not proceed to production until every staging check passes.

---

## 4. Production switch (`ca-cloud-switchboard`, one change, no message loss)

### 4.1 Pre-switch drain (prevent ephemeral message loss)

Durable `/v1/report` requests are protected across restarts by write-ahead receipts in Floor PG (`ReceiverContinuity.lean`): the receiver commits to Floor PG before queuing into `pane_outbox`, acks Floor PG only after `pane-relay` confirms delivery via `/v1/pane-ack`, and drains unacked Floor PG receipts on startup.

To prevent loss of **ephemeral** in-memory `pane_outbox` items (such as non-receipt `/v1/send` or `/v1/pane-command` entries) during the revision switch:

1. Verify `ca-cloud-switchboard` is healthy and confirm current `pane_outbox_len` as `pane-relay`:

   ```sh
   curl -fsS "$PROD_URL/healthz"
   req GET /v1/shadow-status "$PROD_RELAY_AUTH" | python3 -c '
   import json, sys; d = json.load(sys.stdin)
   print("mode:", d.get("mode"), "pane_outbox_len:", d.get("v1_state", {}).get("pane_outbox_len"), "pane_commands_len:", d.get("v1_state", {}).get("pane_commands_len"))
   '
   ```

2. Wait for the laptop `pane-relay` daemon to finish a clean pass so `pane_outbox_len == 0` and `pane_commands_len == 0`.
3. Do not dispatch new `/v1/pane-command` calls during the ~30–60 second revision switch window.

### 4.2 Execute the ONE production change

Apply **one** atomic image update to `ca-cloud-switchboard` using the exact digest verified on staging (no separate env/config edits):

```sh
az containerapp update \
  --resource-group "$RG" \
  --name ca-cloud-switchboard \
  --image "$IMAGE_REF"
```

### 4.3 Verify the new production revision

1. Wait for the new revision (after `ca-cloud-switchboard--0000006`) to reach `Running`, `Healthy`, and `100%` traffic:

   ```sh
   az containerapp revision list -g "$RG" -n ca-cloud-switchboard -o table
   curl -fsS "$PROD_URL/healthz"
   ```

2. Confirm startup logs show `server_started`, `fleet-receiver-kernel` startup check passed, Floor session recovery completed, and zero errors:

   ```sh
   az containerapp logs show -g "$RG" -n ca-cloud-switchboard --tail 80
   ```

3. Run non-destructive production caller verification (`BASE_URL="$PROD_URL"`):
   - `GET /healthz` -> `200 {"ok": true, "mode": "active", ...}`
   - `GET /v1/mode` as `pane-relay` and `cos` -> `200 {"mode": "active"}`
   - `GET /v1/shadow-status` as `pane-relay` -> `200` (full `v1_state`); as `wrk_smoke` -> `200` (`v1_counts` only, no `v1_state`)
   - `GET /v1/mode` as `wrk_smoke` and `chief-of-testing` -> `403` (logged as `v1_route_refused` without body contents)
   - `GET /v1/floor/sessions?limit=5` as `pane-relay` -> `200`
   - Confirm the live laptop `pane-relay` daemon completes **two consecutive clean passes** (mode check, `cloud-sync`, `pane-state`, `pane-outbox` drain, canary ack) with zero errors and Floor PG pending receipts at `0`.

4. Clean up the temporary release worktree:

   ```sh
   git worktree remove /tmp/sb-release
   ```

---

## 5. Forward-only repair

Default posture is **forward-only**: do **not** roll traffic back to `ca-cloud-switchboard--0000006` for a single caller or route regression, because `--0000006` lacks the `/v1` route limits and caller checks.

### Standard forward repair (preferred)

1. Identify the exact failing call from `ca-cloud-switchboard` logs (`v1_route_refused` shows `method`, `route`, `caller`, `caller_kind`, `status`).
2. Add a failing-first real-server test reproducing the legitimate caller in `tests/switchboard/test_cloudsb_route_authz.py` or `tests/switchboard/test_cloudsb_v1_checks.py`.
3. Fix the policy or handler on a new PR to `main`, update `SWITCHBOARD_PINNED_SHA` in `cloud/k8s/switchboard.yaml`, run focused tests + `bin/check-public-names`, and merge to `main`.
4. Repeat Sections 1 → 2 → 3 → 4 to roll forward to the next production revision (e.g. `--0000008`).

### Emergency availability break-glass (total outage only)

Only if the new revision fails `/healthz`, fails startup, or prevents `pane-relay` from draining live traffic and a forward fix cannot land immediately:

1. Obtain explicit owner approval before shifting traffic.
2. Shift traffic back to `ca-cloud-switchboard--0000006` strictly as a temporary stabilization step (`az containerapp ingress traffic set -g "$RG" -n ca-cloud-switchboard --revision-weight ca-cloud-switchboard--0000006=100`), verify `/healthz` and `pane-relay` drain, and verify Floor PG unacked receipts drain to `0`.
3. Immediately land the forward fix on `main`, validate on staging, and roll forward to a new revision.
