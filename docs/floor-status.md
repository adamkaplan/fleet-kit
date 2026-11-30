# Floor session status (read-only)

`fleet-switchboard floor status [--repo OWNER/REPO]` prints the active and recent Floor author sessions, one per line: name, state, round, rc, landed sha and a one-line reason. `fleet-switchboard floor findings SESSION_ID` prints a session's findings and check failures exactly as the switchboard returns them (any redaction is the switchboard's).

Both call the cluster switchboard with a GET (`/v1/floor/sessions`, `/v1/floor/sessions/<id>/findings`) using the same URL and auth file as the other relay calls, and write nothing. A switchboard without these routes answers "not available on this switchboard". The logic is in `bin/floor_status.py`.

The in-cluster switchboard serves exactly these two GET routes as a read-only proxy to the Floor controller (`FLOOR_HTTP_URL`): it checks the usual `X-Switchboard-Auth`, then forwards only those two path shapes (an id outside the allowed pattern is a 404; other methods on these routes are a 405) with the service auth header and, on the sessions route, only the `repo` query parameter. A non-JSON, oversize or unreachable upstream gives a one-line 502, logged with its cause. Nothing is writable. The limits (id pattern, body cap, timeout) live in `floor_proxy` in `tools/in-cluster-switchboard-server`.
