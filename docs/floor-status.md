# Floor session status (read-only)

`fleet-switchboard floor status [--repo OWNER/REPO]` prints the active and recent Floor author sessions, one per line: name, state, round, rc, landed sha and a one-line reason. `fleet-switchboard floor findings SESSION_ID` prints a session's findings and check failures exactly as the switchboard returns them (any redaction is the switchboard's). `fleet-switchboard floor console SESSION_ID` prints a session's console text the same way (`GET /v1/floor/sessions/<id>/console`).

All three call the cluster switchboard with a GET (`/v1/floor/sessions`, `/v1/floor/sessions/<id>/findings`, `/v1/floor/sessions/<id>/console`) using the same URL and auth file as the other relay calls, and write nothing. A switchboard without these routes answers "not available on this switchboard". The logic is in `bin/floor_status.py`.

The in-cluster switchboard serves exactly these three GET routes as a read-only proxy to the Floor controller (`FLOOR_HTTP_URL`): it checks the usual `X-Switchboard-Auth`, then forwards only those three path shapes (an id outside the allowed pattern is a 404; other methods on these routes are a 405) with the caller's `X-Switchboard-Auth` as received (only when none arrives, a service header built from the configured secret) and, on the sessions route, only the `repo` query parameter. A non-JSON, oversize or unreachable upstream gives a one-line 502, logged with its cause. Nothing is writable. The limits (id pattern, body cap, timeout) live in `floor_proxy` in `tools/in-cluster-switchboard-server`.

## `status` output

`fleet-switchboard status` prints four short column-aligned sections (`tools/status_render.py`): caretakers, active cloud workers (running and queued, then the last 5 completed or failed with rc and landed sha, from `floor-live.json`), relay and local health (one line each for the cluster relay and `floor-live` freshness, from `tools/switchboard_health.py`, plus a local-operators line only when there are any) and one compact decisions line. It reads only what `status` already gathers and the two local state files. `status --verbose` prints the full legacy report; `--json` is unchanged.

`fleet-switchboard status --swarm FILE` prints a swarm description (JSON) as a small ASCII graph, or a JSON graph with `--json`. It reads only FILE; the data shape is in the docstring of `bin/swarm_graph.py`. It also shows the optional cost split and prompt-cache hit ratio when the description carries them.
