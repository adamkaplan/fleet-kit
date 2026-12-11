# Caretaker laws as pure validators (slice 2 of 3)

Lean exemption: pure stateless validators, not wired into any launch path.

Module: `fleetkit/swarm/caretaker_laws.py` (layer `swarm`: stdlib only, imports nothing, so the layer DAG allows it).
Tests: `tests/switchboard/test_fleetkit_caretaker_laws.py`.

## The laws as implemented
Each returns a list of `{law, reason}` (empty = ok); none raises, does IO or reads a clock.
- `law_caretaker_is_per_epic(request, registry)`: violation when `scope` is `repo`, when there is no `epic_id`, when the epic id
  equals a repo name (or contains `/`), or when `registry` already holds a live Caretaker for that epic id. `repos` may list many repos.
- `law_no_unchartered_caretaker(request)`: `request["charter"]` must parse with `parse_okr_block`.
- `law_auto_retire_when_done(caretaker, okr)` and `should_retire(okr)`: all KRs done (and at least one) means the Caretaker must be retired.
- `check_all(request, registry, okr_state)`: concatenation in that order; `okr_state` is `{caretaker, okr}` or None (skips law 3).

Shapes: request `{epic_id, scope, repos, charter}`; registry `{caretakers: [{epic_id, status}]}` or a bare list; status `live` or `retired`
(missing status counts as live); okr `{objective, krs: [{id, text, done}]}`.

## ASSUMED (the owner's design file was not available; only the one-paragraph order)
- ASSUMED: the OKR block is the charter body's `## OKRs` section (also `OKR`, `Key Results`) (reason: charter_cases.json shows this shape).
- ASSUMED: a KR is a numbered or bulleted line; its id is the number, else `KR<n>` (reason: order asks for "an id or a number").
- ASSUMED: done-state is a trailing `[x]` (done) or `[ ]`; no marker means not done (reason: conservative, never retires early).
- ASSUMED: the objective is the first line of a `## Mission` or `## Objective` section, else an `Objective:`/`Mission:` line (reason: existing charters use Mission).
- ASSUMED: an epic id is repo-like when it equals a name in `repos`/`repo` or contains `/` (reason: the order forbids per-repo keys; `owner/name` is a repo form).
- ASSUMED: a retired Caretaker does not block a new one for the same epic (reason: one LIVE Caretaker per epic).
- ASSUMED: a Caretaker whose `status` is missing, null or anything but `retired` is live (reason: fail toward enforcing the law).
- ASSUMED: a malformed request is the single violation `malformed request`; a malformed Caretaker is `malformed caretaker` (reason: order says never raise).
- ASSUMED: law violations only report; nothing retires or blocks yet (reason: not wired).
No numbers are used; the 2-strike rule belongs to the wake model (slice 3).

## Where the wiring would go (not touched; needs the owner's explicit go on those sites)
Found by `grep -rln -i caretaker fleetkit bin cloud docs`: `bin/switchboard/caretaker.py` (`run_caretaker`, `caretaker_main`; it triages
issues and does not create Caretakers per epic), `bin/caretaker_config.py`, `bin/cloud_floor.py` (`AGENT_MODES` / role `caretaker`, the launch path),
`bin/switchboard/pins.py`, `bin/switchboard/checkpoint_reminders.py`, `fleetkit/fsm4/model.py`, `fleetkit/decisions/model.py`.
Likely sites: role selection in `bin/cloud_floor.py` (laws 1 and 2 before launch) and the epic-state refresh (law 3).

## NOT verified
Against the real spec (unavailable); no Rust or Lean is involved in this slice. Guard classes were not run in the sandbox beyond the new test file.

The validators hold no blanket exception handler: every input is type-checked, so a validator bug raises instead of being reported as a violation.
