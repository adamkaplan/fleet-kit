# Cloud Switchboard Rollout Runbook (`ca-cloud-switchboard`)

Operator runbook for rolling out a new `cloud-switchboard` image (`tools/in-cluster-switchboard-server` packaged by `cloud/switchboard/Dockerfile.aca`) to staging and then production (`ca-cloud-switchboard`).

- **Current baseline:** production `ca-cloud-switchboard` at revision `--0000006`; staging at revision `--0000004`.
- **Policy:** build only from merged `main`, never place the shared auth secret on a laptop or in shell arguments, verify staging isolation and every caller kind inside the staging container first, execute **one** production update, preserve historical Floor PG pending receipts, and repair **forward-only**.

## Placeholders

Replace these with your environment values before running any command:

| Variable | Meaning |
|---|---|
| `$RG` | Resource group containing the Container Apps |
| `$ACR` | Container Registry name (without `.azurecr.io`) |
| `$STAGING_APP` | Staging Container App name (currently at `--0000004`) |
| `$PROD_APP` | Production Container App name (`ca-cloud-switchboard`, currently at `--0000006`) |
| `$MAIN_SHA` | Exact 40-char commit SHA of merged `origin/main` |
| `$IMAGE_REF` | Immutable digest reference (`$ACR.azurecr.io/cloud-switchboard@sha256:...`) |

> **Secret handling rule:** Staging and production share the same `SWITCHBOARD_AUTH_SECRET`. **Never** copy that secret onto a laptop, export it into a laptop shell variable, or pass it on a command line (`curl -H ...`). All authenticated caller checks run **inside** the target container via `az containerapp exec` using a short Python script that reads the container's own mounted secret / env in-process and prints **only** check names and HTTP status codes.

---

## 1. Build from merged `main`

1. Start from a clean checkout of the merged `main` commit and record `$MAIN_SHA`:

   ```sh
   git fetch origin main
   MAIN_SHA="$(git rev-parse origin/main)"
   REL_DIR="$(mktemp -d)"
   git worktree add --detach "$REL_DIR" "$MAIN_SHA"
   cd "$REL_DIR"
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

3. Build and push the reproducible `linux/amd64` ACA image using `cloud/switchboard/Dockerfile.aca` (compiles the Lean 4.37.0 `fleet-receiver-kernel`, replays all 17 golden vectors, and bakes `/run/home/app/CODE_SHA` and `/run/home/app/provenance.json`):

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

## 2. Confirm staging isolation before deploying or testing

Before running any check on `$STAGING_APP`, confirm whether staging is isolated from production so no check message can reach a real agent, a laptop `pane-relay`, or the owner:

```sh
az containerapp show -g "$RG" -n "$STAGING_APP" \
  --query '{env: properties.template.containers[0].env[?name==`CW_FLOOR_URL` || name==`FLOOR_HTTP_URL` || name==`SWITCHBOARD_MODE` || name==`CW_CLOUD_NAMESPACE`].{name:name, value:value}, volumes: properties.template.volumes}' -o json
az containerapp show -g "$RG" -n "$PROD_APP" \
  --query '{env: properties.template.containers[0].env[?name==`CW_FLOOR_URL` || name==`FLOOR_HTTP_URL` || name==`SWITCHBOARD_MODE` || name==`CW_CLOUD_NAMESPACE`].{name:name, value:value}, volumes: properties.template.volumes}' -o json
```

Verify all three isolation invariants:

1. **Separate Floor controller / database:** staging `CW_FLOOR_URL` and `FLOOR_HTTP_URL` point to a staging Floor instance with its own PostgreSQL database (not production's Floor URL).
2. **Separate storage / state directory:** staging does not mount production's state volume or blob storage.
3. **Separate relay target:** no live laptop `pane-relay` daemon points `CW_SWITCHBOARD_URL` at `$STAGING_APP`, and staging does not deliver to real agent panes or the owner.

**If any of (1), (2), or (3) is NOT isolated:**
- **Omit all mutating checks** in Section 3 (`POST /v1/send`, `POST /v1/report`, `POST /v1/remind` add/cancel, `POST /v1/decisions` promote, `POST /v1/orders` write, `POST /v1/retire`, `POST /v1/cloud-record`, `POST /v1/pane-state`, `POST /v1/cloud-sync`).
- Run **only** the read-only checks and refusal checks (`MUTATE=0`, the default in the script below: `/healthz`, `GET /v1/mode`, `GET /v1/shadow-status`, `GET /v1/pane-outbox`, `GET /v1/intent`, `GET /v1/decisions`, `POST /v1/orders` `list`/`None`, `GET /v1/floor/sessions?limit=5`, and all `401`/`403`/`404`/`405` refusal checks, which refuse before any state or disk mutation).

---

## 3. Deploy to staging and run in-container caller checks

1. Update `$STAGING_APP` to `$IMAGE_REF`:

   ```sh
   az containerapp update \
     --resource-group "$RG" \
     --name "$STAGING_APP" \
     --image "$IMAGE_REF"
   ```

2. Wait for the new staging revision (after `--0000004`) to report `Running` and `Healthy`, then inspect startup logs:

   ```sh
   az containerapp revision list -g "$RG" -n "$STAGING_APP" -o table
   az containerapp logs show -g "$RG" -n "$STAGING_APP" --tail 80
   ```

   Confirm `server_started` and zero `fleet-receiver-kernel` startup refusals or `CODE_SHA` mismatches.

3. Run the self-contained caller-matrix check **inside** the staging container (`az containerapp exec`). It reads `SWITCHBOARD_AUTH_SECRET` from the container's own environment (or `/etc/switchboard-auth/secret`) in memory, sends requests only to `127.0.0.1:8080`, and prints **only** check names, HTTP status codes, and PASS/FAIL (no secrets, no headers, no payload contents):

   - Set `MUTATE=1` **only** if Section 2 confirmed full staging isolation; otherwise keep `MUTATE=0` (read-only + refusal checks only).

   ```sh
   az containerapp exec -g "$RG" -n "$STAGING_APP" --command "python3 -c '
   import http.client, json, os, sys
   from pathlib import Path

   MUTATE = os.environ.get(\"MUTATE\", \"0\") == \"1\"
   secret = (os.environ.get(\"SWITCHBOARD_AUTH_SECRET\") or \"\").strip()
   if not secret and Path(\"/etc/switchboard-auth/secret\").is_file():
       secret = Path(\"/etc/switchboard-auth/secret\").read_text(encoding=\"utf-8\").strip()
   assert secret, \"missing container secret\"

   def hdr(agent, session=\"ses_0123456789abcdef\"):
       return f\"agent={agent};session={session};secret={secret}\"

   def req(method, path, auth=None, body=None):
       c = http.client.HTTPConnection(\"127.0.0.1\", 8080, timeout=10)
       h = {\"Accept\": \"application/json\"}
       if auth is not None:
           h[\"X-Switchboard-Auth\"] = auth
       raw = b\"\"
       if body is not None:
           raw = json.dumps(body).encode(\"utf-8\")
           h[\"Content-Type\"] = \"application/json\"
       c.request(method, path, body=raw if method == \"POST\" else None, headers=h)
       r = c.getresponse()
       txt = r.read().decode(\"utf-8\", errors=\"replace\")
       st = r.status
       c.close()
       try:
           data = json.loads(txt) if txt.strip() else {}
       except ValueError:
           data = {}
       return st, data

   failed = 0
   def check(name, got_status, want_status, extra_ok=True):
       global failed
       ok = (got_status == want_status) and bool(extra_ok)
       print(f\"{\\\"PASS\\\" if ok else \\\"FAIL\\\"} {name}: status={got_status} (want {want_status})\")
       if not ok:
           failed += 1

   # 1. Unauthenticated & malformed headers
   st, d = req(\"GET\", \"/healthz\"); check(\"healthz\", st, 200, d.get(\"ok\") is True)
   check(\"unauth_mode\", req(\"GET\", \"/v1/mode\")[0], 401)
   check(\"unauth_shadow\", req(\"GET\", \"/v1/shadow-status\")[0], 401)
   check(\"unauth_unknown\", req(\"GET\", \"/v1/does-not-exist\")[0], 401)
   check(\"dup_spaced_header\", req(\"POST\", \"/v1/send\", f\"agent=wrk_smoke; agent=cos;session=ses_0123456789abcdef;secret={secret}\", {\"to\":\"cos\",\"text\":\"x\"})[0], 401)

   # 2. Laptop relay (pane-relay)
   relay = hdr(\"pane-relay\")
   check(\"relay_mode_get\", req(\"GET\", \"/v1/mode\", relay)[0], 200)
   st, d = req(\"GET\", \"/v1/shadow-status\", relay); check(\"relay_shadow_full\", st, 200, \"v1_state\" in d)
   check(\"relay_orders_list\", req(\"POST\", \"/v1/orders\", relay, {\"action\":\"list\"})[0], 200)
   check(\"relay_orders_cos_read\", req(\"POST\", \"/v1/orders\", relay, {\"action\":None})[0], 200)
   check(\"relay_floor_sessions\", req(\"GET\", \"/v1/floor/sessions?limit=5\", relay)[0], 200)

   # 3. Chief of Staff (cos, chief-of-staff) + look-alike refusal
   cos = hdr(\"cos\")
   chief = hdr(\"chief-of-staff\")
   lookalike = hdr(\"chief-of-testing\")
   check(\"cos_mode_get\", req(\"GET\", \"/v1/mode\", cos)[0], 200)
   check(\"chief_mode_get\", req(\"GET\", \"/v1/mode\", chief)[0], 200)
   st, d = req(\"GET\", \"/v1/shadow-status\", cos); check(\"cos_shadow_full\", st, 200, \"v1_state\" in d)
   check(\"lookalike_mode_refused\", req(\"GET\", \"/v1/mode\", lookalike)[0], 403)
   st, d = req(\"GET\", \"/v1/shadow-status\", lookalike); check(\"lookalike_shadow_counts_only\", st, 200, \"v1_counts\" in d and \"v1_state\" not in d)

   # 4. Floor wrk_ session proof (24-hex wrk_ ID: previously 401 before wrk_ session support, now 200 on agent routes & 403 on operator routes)
   wrk_sess = hdr(\"wrk_smoke\", session=\"wrk_0123456789abcdef01234567\")
   check(\"wrk_session_outbox_200\", req(\"GET\", \"/v1/pane-outbox\", wrk_sess)[0], 200)
   st, d = req(\"GET\", \"/v1/shadow-status\", wrk_sess); check(\"wrk_session_shadow_counts_only\", st, 200, \"v1_counts\" in d and \"v1_state\" not in d)
   check(\"wrk_session_intent_get\", req(\"GET\", \"/v1/intent\", wrk_sess)[0], 200)
   check(\"wrk_session_decisions_get\", req(\"GET\", \"/v1/decisions\", wrk_sess)[0], 200)
   check(\"wrk_session_orders_list\", req(\"POST\", \"/v1/orders\", wrk_sess, {\"action\":\"list\"})[0], 200)
   check(\"wrk_session_orders_cos_read\", req(\"POST\", \"/v1/orders\", wrk_sess, {\"action\":None})[0], 200)
   check(\"wrk_session_floor_sessions\", req(\"GET\", \"/v1/floor/sessions?limit=5\", wrk_sess)[0], 200)
   for m, p, b in (
       (\"GET\", \"/v1/mode\", None),
       (\"POST\", \"/v1/mode\", {\"mode\":\"active\"}),
       (\"POST\", \"/v1/cloud-sync\", {\"mirror_only\":True}),
       (\"POST\", \"/v1/cloud-record\", {\"worker\":\"w-no\",\"record\":{\"a\":1}}),
       (\"POST\", \"/v1/pane-state\", {\"agents\":{},\"at\":1}),
       (\"POST\", \"/v1/pane-command\", {\"action\":\"resume\",\"agent\":\"wrk_smoke\",\"reason\":\"x\"}),
       (\"POST\", \"/v1/orders\", {\"action\":\"add\",\"charter\":\"acme/api#1\",\"text\":\"x\"}),
       (\"POST\", \"/v1/decisions\", {\"action\":\"promote\",\"id\":\"d-no\",\"title\":\"x\"}),
       (\"POST\", \"/v1/retire\", {\"worker\":\"other-agent\",\"reason\":\"x\"}),
   ):
       check(f\"wrk_refused_{m}_{p}\", req(m, p, wrk_sess, b)[0], 403)

   # 5. Caretaker (ct-* session) refusals
   ct = hdr(\"rollout-ct\", session=\"ct-rollout-smoke\")
   check(\"ct_mode_refused\", req(\"GET\", \"/v1/mode\", ct)[0], 403)
   check(\"ct_promote_other_refused\", req(\"POST\", \"/v1/decisions\", ct, {\"action\":\"promote\",\"id\":\"d-no\",\"title\":\"x\",\"from\":\"other-ct\"})[0], 403)

   # 6. Floor controller callback identity + unknown route / method / dot-segment
   fl = hdr(\"floor-controller\", session=\"floor-controller\")
   check(\"floor_waiting_on_reachable\", req(\"POST\", \"/v1/waiting-on/event\", fl, {})[0], 400)
   check(\"floor_mode_refused\", req(\"GET\", \"/v1/mode\", fl)[0], 403)
   check(\"unknown_route_404\", req(\"GET\", \"/v1/does-not-exist\", relay)[0], 404)
   check(\"unsupported_method_405\", req(\"PUT\", \"/v1/mode\", relay)[0], 405)
   check(\"dot_segment_404\", req(\"GET\", \"/v1/floor/sessions/../findings\", relay)[0], 404)

   # 7. Mutating checks (ONLY when staging is confirmed isolated: MUTATE=1)
   if MUTATE:
       check(\"relay_cloud_sync\", req(\"POST\", \"/v1/cloud-sync\", relay, {\"mirror_only\":True})[0], 200)
       check(\"relay_cloud_record_add\", req(\"POST\", \"/v1/cloud-record\", relay, {\"worker\":\"rollout-smoke\",\"record\":{\"worker\":\"rollout-smoke\"}})[0], 200)
       check(\"relay_cloud_record_del\", req(\"POST\", \"/v1/cloud-record\", relay, {\"worker\":\"rollout-smoke\",\"delete\":True,\"reason\":\"smoke\"})[0], 200)
       check(\"relay_pane_state\", req(\"POST\", \"/v1/pane-state\", relay, {\"agents\":{},\"at\":1})[0], 200)
       check(\"relay_canary_send\", req(\"POST\", \"/v1/send\", relay, {\"to\":\"pane-relay\",\"text\":\"canary:rollout-check\",\"canary\":True})[0], 200)
       st, out = req(\"GET\", \"/v1/pane-outbox\", relay)
       cids = [m[\"id\"] for m in (out.get(\"messages\") or []) if m.get(\"text\") == \"canary:rollout-check\" and \"id\" in m]
       check(\"relay_canary_outbox\", st, 200, bool(cids))
       check(\"relay_canary_ack\", req(\"POST\", \"/v1/pane-ack\", relay, {\"ids\":cids})[0], 200)
       check(\"ct_promote_own\", req(\"POST\", \"/v1/decisions\", ct, {\"action\":\"promote\",\"id\":\"smoke-ct-1\",\"title\":\"smoke\"})[0], 200)
       dfile = Path(\"/run/home/.local/state/fleet-switchboard/decisions.json\")
       if dfile.is_file():
           doc = json.loads(dfile.read_text(encoding=\"utf-8\"))
           if isinstance(doc, dict) and isinstance(doc.get(\"decisions\"), list):
               doc[\"decisions\"] = [x for x in doc[\"decisions\"] if not (isinstance(x, dict) and x.get(\"id\") == \"smoke-ct-1\")]
               dfile.write_text(json.dumps(doc, indent=2, sort_keys=True) + \"\\n\", encoding=\"utf-8\")
       check(\"wrk_ack_empty\", req(\"POST\", \"/v1/pane-ack\", wrk_sess, {\"ids\":[]})[0], 200)

   sys.exit(1 if failed else 0)
   '"
   ```

4. **End-to-end staging `wrk_` Floor session proof:** if a live staging Floor session with a `wrk_` session ID is running (or launched in staging), verify that its real `/v1/send` or `/v1/report` call through staging's egress proxy returns HTTP `200` (where it returned `401` before `wrk_` session support).
5. **Staging log check:**

   ```sh
   az containerapp logs show -g "$RG" -n "$STAGING_APP" --tail 100
   ```

   Verify every refused request logged a `v1_route_refused` JSON line with `method`, `route`, `caller`, `caller_kind`, and `status` only — **never** request body contents or secret values — and zero startup/kernel errors.

Do not proceed to production until every staging check passes.

---

## 4. Production switch (`ca-cloud-switchboard`, one change)

### 4.1 What happens to agents during the switch

| Caller | Window | Behavior during switch |
|---|---|---|
| **ACA revision switchover** | ~30–60 s | ACA starts the new revision, waits for `/healthz` (`200`), shifts traffic, and drains the old revision. |
| **Laptop `pane-relay` daemon** | Next pass (~15 s) | `call_switchboard_v1` retries transient connection/5xx errors automatically (1.5 s, 3.0 s) and the daemon retries on its next poll pass. No manual intervention required. |
| **Laptop CLI (`send`/`report`/`remind`/etc.)** | Up to ~4.5 s retry | `call_switchboard_v1` retries transient connection/5xx errors twice (1.5 s, 3.0 s). If the switch exceeds that window, the CLI exits non-zero loudly so the caller retries; nothing is silently dropped. |
| **Cloud agents (`POST /v1/report`)** | Durable across restart | Write-ahead receipts commit to Floor PG before delivery (`ReceiverContinuity.lean`). Reports committed before the switch are recovered and drained by the new revision on startup; caller retries with the same `X-Switchboard-Report-Id` are idempotent. |
| **Ephemeral `pane_outbox` items** | Only during drain/switch window | Non-receipt in-memory items (`POST /v1/send`, `POST /v1/talk`, `POST /v1/pane-command`) sitting un-drained in the old container's memory when it exits are lost. Draining `pane_outbox_len == 0` and `pane_commands_len == 0` in Step 4.2 minimizes exposure, and Step 4.4 audits the old revision's logs for any `/v1/send`, `/v1/talk`, or `/v1/pane-command` that arrived during the ~30–60 s switch window so any un-delivered message can be re-sent. |
| **Ephemeral container state (`reminders.json`, `waiting-on.json`, `oversize-sends/`)** | Across revision replacement (#2618) | ACA container filesystem state under `/run/home/.local/state/fleet-switchboard/` is ephemeral across revision replacements. **No further production switchboard switch may run** until the pre-switch save and post-switch restore of `reminders.json`, `waiting-on.json`, and `oversize-sends/` is completed (or durable backing is in place, see #2618). Post-switch `"0 lost"` verification **must include `reminders`** (matching saved pre-switch reminder IDs/count on the new revision). |

### 4.2 Pre-switch baseline and drain (inside production container, read-only)

Production intentionally keeps ~33 historical unacked Floor PG receipt records that **must not** be acknowledged or deleted. Record both the historical pending receipt baseline and the current `pane_outbox` counts **before** the switch:

```sh
az containerapp exec -g "$RG" -n ca-cloud-switchboard --command "python3 -c '
import http.client, json, os, urllib.request
from pathlib import Path

secret = (os.environ.get(\"SWITCHBOARD_AUTH_SECRET\") or \"\").strip()
if not secret and Path(\"/etc/switchboard-auth/secret\").is_file():
    secret = Path(\"/etc/switchboard-auth/secret\").read_text(encoding=\"utf-8\").strip()
relay = f\"agent=pane-relay;session=ses_0123456789abcdef;secret={secret}\"

c = http.client.HTTPConnection(\"127.0.0.1\", 8080, timeout=10)
c.request(\"GET\", \"/v1/shadow-status\", headers={\"Accept\":\"application/json\",\"X-Switchboard-Auth\":relay})
d = json.loads(c.getresponse().read().decode(\"utf-8\"))
c.close()
v1 = d.get(\"v1_state\") or {}
print(\"mode:\", d.get(\"mode\"), \"pane_outbox_len:\", v1.get(\"pane_outbox_len\"), \"pane_commands_len:\", v1.get(\"pane_commands_len\"))

floor_url = (os.environ.get(\"FLOOR_HTTP_URL\") or os.environ.get(\"CW_FLOOR_URL\") or \"\").rstrip(\"/\")
req = urllib.request.Request(floor_url + \"/v1/floor/report-receipts/pending\", headers={\"X-Switchboard-Auth\": relay})
with urllib.request.urlopen(req, timeout=10) as resp:
    facts = (json.loads(resp.read().decode(\"utf-8\")).get(\"facts\") or [])
ids = sorted(str(f.get(\"receipt_id\") or f.get(\"id\") or \"\") for f in facts)
print(\"baseline_pending_count:\", len(ids))
print(\"baseline_pending_ids:\", json.dumps(ids))
'"
```

1. Save `baseline_pending_count` and `baseline_pending_ids` in your rollout notes.
2. Wait for the laptop `pane-relay` daemon to finish a clean pass so `pane_outbox_len == 0` and `pane_commands_len == 0`.
3. Do not issue new `/v1/pane-command` calls during the switch window.

### 4.3 Execute the ONE production change

Apply **one** atomic image update to `ca-cloud-switchboard` using the exact digest verified on staging (no separate env/config edits):

```sh
az containerapp update \
  --resource-group "$RG" \
  --name ca-cloud-switchboard \
  --image "$IMAGE_REF"
```

### 4.4 Post-switch production verification (read-only inside container)

1. Wait for the new revision (after `ca-cloud-switchboard--0000006`) to reach `Running`, `Healthy`, and `100%` traffic:

   ```sh
   az containerapp revision list -g "$RG" -n ca-cloud-switchboard -o table
   az containerapp logs show -g "$RG" -n ca-cloud-switchboard --tail 80
   ```

   Confirm `server_started`, `fleet-receiver-kernel` startup check passed, Floor session recovery completed, and zero errors.

2. Run the read-only + refusal checks **inside** `ca-cloud-switchboard` (`MUTATE=0`, no secret on the laptop) and verify the historical pending receipt baseline is **unchanged** while new receipts drain:

   ```sh
   az containerapp exec -g "$RG" -n ca-cloud-switchboard --command "python3 -c '
   import http.client, json, os, sys, urllib.request
   from pathlib import Path

   secret = (os.environ.get(\"SWITCHBOARD_AUTH_SECRET\") or \"\").strip()
   if not secret and Path(\"/etc/switchboard-auth/secret\").is_file():
       secret = Path(\"/etc/switchboard-auth/secret\").read_text(encoding=\"utf-8\").strip()
   hdr = lambda a, s=\"ses_0123456789abcdef\": f\"agent={a};session={s};secret={secret}\"
   def req(m, p, auth=None):
       c = http.client.HTTPConnection(\"127.0.0.1\", 8080, timeout=10)
       h = {\"Accept\":\"application/json\"}
       if auth: h[\"X-Switchboard-Auth\"] = auth
       c.request(m, p, headers=h)
       r = c.getresponse(); txt = r.read().decode(\"utf-8\", errors=\"replace\"); st = r.status; c.close()
       return st, (json.loads(txt) if txt.strip() else {})

   relay = hdr(\"pane-relay\")
   cos = hdr(\"cos\")
   wrk = hdr(\"wrk_smoke\", \"wrk_0123456789abcdef01234567\")
   checks = [
       (\"healthz\", req(\"GET\", \"/healthz\")[0], 200),
       (\"relay_mode\", req(\"GET\", \"/v1/mode\", relay)[0], 200),
       (\"cos_mode\", req(\"GET\", \"/v1/mode\", cos)[0], 200),
       (\"relay_shadow_full\", req(\"GET\", \"/v1/shadow-status\", relay)[0], 200),
       (\"wrk_outbox\", req(\"GET\", \"/v1/pane-outbox\", wrk)[0], 200),
       (\"wrk_mode_refused\", req(\"GET\", \"/v1/mode\", wrk)[0], 403),
       (\"lookalike_mode_refused\", req(\"GET\", \"/v1/mode\", hdr(\"chief-of-testing\"))[0], 403),
       (\"relay_floor_sessions\", req(\"GET\", \"/v1/floor/sessions?limit=5\", relay)[0], 200),
   ]
   st_ws, d_ws = req(\"GET\", \"/v1/shadow-status\", wrk)
   checks.append((\"wrk_shadow_counts_only\", st_ws if (\"v1_counts\" in d_ws and \"v1_state\" not in d_ws) else 500, 200))
   bad = 0
   for name, got, want in checks:
       ok = got == want
       print(f\"{\\\"PASS\\\" if ok else \\\"FAIL\\\"} {name}: status={got} (want {want})\")
       if not ok: bad += 1

   floor_url = (os.environ.get(\"FLOOR_HTTP_URL\") or os.environ.get(\"CW_FLOOR_URL\") or \"\").rstrip(\"/\")
   rq = urllib.request.Request(floor_url + \"/v1/floor/report-receipts/pending\", headers={\"X-Switchboard-Auth\": relay})
   with urllib.request.urlopen(rq, timeout=10) as resp:
       facts = (json.loads(resp.read().decode(\"utf-8\")).get(\"facts\") or [])
   ids = sorted(str(f.get(\"receipt_id\") or f.get(\"id\") or \"\") for f in facts)
   print(\"post_pending_count:\", len(ids))
   print(\"post_pending_ids:\", json.dumps(ids))
   sys.exit(1 if bad else 0)
   '"
   ```

3. Compare `post_pending_ids` against `baseline_pending_ids` from Step 4.2:
   - Every historical baseline ID is still present and untouched (none deleted or acked).
   - Any newly created post-switch receipt drains and is acknowledged cleanly after `pane-relay` delivers it.
4. Audit the old revision (`ca-cloud-switchboard--0000006`) logs for any ephemeral `POST /v1/send`, `POST /v1/talk`, or `POST /v1/pane-command` requests that arrived during the ~30–60 s switch window after Step 4.2's drain check:

   ```sh
   az containerapp logs show -g "$RG" -n ca-cloud-switchboard --revision ca-cloud-switchboard--0000006 --tail 200 \
     | grep -E '"path": "/v1/(send|talk|pane-command)"' || true
   ```

   If any ephemeral call landed on `--0000006` after Step 4.2's drain and before `--0000006` exited, confirm whether `pane-relay` delivered it and re-send if not.
5. Confirm the live laptop `pane-relay` daemon completes **two consecutive clean passes** with zero errors.
6. Clean up the temporary release worktree:

   ```sh
   git worktree remove "$REL_DIR" && rmdir "$REL_DIR" 2>/dev/null || true
   ```

---

## 5. Forward-only repair

Default posture is **forward-only**: do **not** roll traffic back to `ca-cloud-switchboard--0000006` for a single caller or route regression, because `--0000006` lacks the `/v1` route limits and caller checks.

### Standard forward repair (preferred)

1. Identify the exact failing call from `ca-cloud-switchboard` logs (`v1_route_refused` logs `method`, `route`, `caller`, `caller_kind`, and `status` without payload contents).
2. Add a failing-first real-server test reproducing the legitimate caller in `tests/switchboard/test_cloudsb_route_authz.py` or `tests/switchboard/test_cloudsb_v1_checks.py`.
3. Fix the policy or handler on a new PR to `main`, update `SWITCHBOARD_PINNED_SHA` in `cloud/k8s/switchboard.yaml`, run focused tests + `bin/check-public-names`, and merge to `main`.
4. Repeat Sections 1 → 3 → 4 to roll forward to the next production revision (e.g. `--0000008`).

### Emergency availability break-glass (total outage only)

Only if the new revision fails `/healthz`, fails startup, or prevents `pane-relay` from draining live traffic and a forward fix cannot land immediately:

1. Obtain explicit owner approval before shifting traffic.
2. Shift traffic back to `ca-cloud-switchboard--0000006` strictly as a temporary stabilization step (`az containerapp ingress traffic set -g "$RG" -n ca-cloud-switchboard --revision-weight ca-cloud-switchboard--0000006=100`), verify `/healthz` and `pane-relay` drain, and verify historical pending receipts are untouched while new receipts drain.
3. Immediately land the forward fix on `main`, validate on staging, and roll forward to a new revision.
