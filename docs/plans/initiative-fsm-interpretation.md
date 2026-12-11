# InitiativeFsm: interpretation (slice 1 of 3)

The owner's design file was not available. Only the one-paragraph order was. Every meaning the order does not
state is an ASSUMED line below, not the owner's rule. Open questions are at the end.

Files: `fsm/FleetKitFsm/InitiativeFsm.lean`, `fleetkit/fsm4/initiative.py` (the executable reference),
`fsm/FleetKitFsm/vectors/InitiativeFsm.json` (written by `tools/fsm_vectors_initiative.py`),
`tests/switchboard/test_fleetkit_initiative_fsm.py`.

## State, events, effects

| State field | Meaning |
|---|---|
| `krs` | key result name -> done flag |
| `deps` | sorted open dependencies |
| `phase` | Active, Waiting, Escalated, Retired |
| `strikes` | consecutive no-progress observations |
| `budget_used` | self wakes used in the current window |
| `pending` | a future wake is already scheduled |

Events: KrDone(k), KrReopened(k), DepAdded(d), DepResolved(d), SelfWakeFired, ProgressObserved(bool), WindowRolled,
PersonReplied. Effects: Wake(Targeted | SelfScheduled | Progress), ScheduleSelfWake, Escalate(reason), Retire, NoOp.
Parameters (one dict `PARAMS`): SELF_WAKE_BUDGET (3), STRIKE_LIMIT (2, the owner's number). The window length is not a
parameter: time never enters `step`, the daemon sends WindowRolled.

## The five properties

1. no_silent_idle_when_unblocked: Active, a KR open, no dependency: a wake is produced or already pending.
2. auto_retire_when_all_krs_done: all KRs done (at least one): Retired with effect Retire, whatever the other fields.
3. bounded_self_wake_budget: SelfScheduled wakes never exceed SELF_WAKE_BUDGET inside a window.
4. escalation_terminates_stall_loop: the second strike escalates once; no self wake follows until PersonReplied or a DepResolved that releases it.
5. dep_event_unblocks_automatically: resolving the last dependency makes Waiting Active with a Targeted wake.

## Assumptions

ASSUMED: Retired is absorbing, KrReopened included (reason: the order says auto-retire; reopening is a new initiative).
ASSUMED: SELF_WAKE_BUDGET is 3 per window (reason: the order gives no number; it is a named parameter).
ASSUMED: with the budget spent, SelfWakeFired falls back to a Progress wake (reason: a wake must not vanish silently, property 1).
ASSUMED: a KrDone for an unknown KR adds it as done (reason: the KR list is open-ended).
ASSUMED: a KrReopened for an unknown KR is ignored, still a Targeted wake (reason: nothing to reopen).
ASSUMED: a Targeted event while Escalated wakes but does not leave Escalated, except DepResolved which resets strikes and releases (reason: only a person or a dependency change should end a stall).
ASSUMED: ProgressObserved(true) resets strikes and schedules the next self wake (reason: progress restarts the loop).
ASSUMED: WindowRolled only resets budget_used (reason: it is the window reset of the order).
ASSUMED: events other than the above are NoOp in a phase where they make no sense, e.g. SelfWakeFired while Waiting (reason: no wake while blocked).
ASSUMED: all KRs done retires from any non-Retired phase, Escalated and Waiting included (reason: property 2 says "regardless of other fields").
ASSUMED: Escalate carries the reason "stalled" (reason: the only escalation cause in the order is the strike loop).
ASSUMED: PersonReplied clears Escalated to Active, or Waiting if dependencies remain (reason: "clears Escalated").

## Next slices

- Rust port into crates/fleet-command-core mirroring the vectors.
- The law validators: LawCaretakerIsPerEpic, LawNoUncharteredCaretaker (structured OKR block), LawAutoRetireWhenDone.
- Wiring of the wake decision into the daemon (the clock, window rolls and strike counting live there).

## NOT verified

Lean was never run: the file may not compile and every proof is a `-- PENDING PROOF` stub. Python is the only
executable reference; the tests check the properties by bounded search (sequences up to 6 events), not by proof.

## Open questions for the owner

- Open questions: the real budget and window? May a reopened KR un-retire? Does a Progress wake count against the budget?
- Does a Targeted event during Escalated end the stall?
- Which layer should hold the Python reference (fsm4 is used here)?
