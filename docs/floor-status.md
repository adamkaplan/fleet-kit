# Floor session status (read-only)

`fleet-switchboard floor status [--repo OWNER/REPO]` prints the active and recent Floor author sessions, one per line: name, state, round, rc, landed sha and a one-line reason. `fleet-switchboard floor findings SESSION_ID` prints a session's findings and check failures exactly as the switchboard returns them (any redaction is the switchboard's).

Both call the cluster switchboard with a GET (`/v1/floor/sessions`, `/v1/floor/sessions/<id>/findings`) using the same URL and auth file as the other relay calls, and write nothing. A switchboard without these routes answers "not available on this switchboard". The logic is in `bin/floor_status.py`.
