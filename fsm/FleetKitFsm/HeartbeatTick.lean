import FleetKitFsm.Core

/-!
HeartbeatTick: a Lean model of the heartbeat pane supervision machine.
Definitions only. Transcribed from fleetkit/floor/tick.py and fleetkit/floor/health.py.

abstraction:
* Mirrors `gate`, `claim_slot`, `status_of_unavailable`, `run_transport`,
  `finish_attempt` and `settle_pane` of fleetkit/floor/tick.py, and
  `compute_pane_health`, `_reason` and `backoff_delay` of fleetkit/floor/health.py.
  fleetkit/floor/wake.py (the wake message and the composer checks) only feeds the
  `ready` answer of the transport and is not modelled.
* The machine is the PHASE of one pane across its ticks, not its data. Ids, timestamps,
  `next_due`, the attempt list, the counters (`consecutive_defers`,
  `consecutive_errors`, `unacked_wakes`), the interval, the observed pid and the
  wake text stay in python. The numeric thresholds of `_reason` are not decided
  here: the health judgement arrives as an input event (`chronic` or `healthy`).
* It has NO terminal states. A pane that is paused, not due, chronic or not
  wakeable is still ticked again; every event is allowed in every state, and an
  event that does not fit the phase is refused as the value `refused`
  (the state is unchanged), never as a missing result.
* State (a structure): `phase` and `backoff`. The phases are `idle` (no attempt in
  flight), `attempting` (the slot is claimed, python status `attempting`),
  `chronicFailure` and `notWakeable` (the verdict kept on the pane). `backoff` is
  the step of `backoff_delay` the pane stands on, from BACKOFF_STEPS (30, 60 and
  120 seconds): `noBackoff` when `consecutive_defers` is 0, then `step30`,
  `step60` and `step120` (also for every count above three). The cap at the pane's
  own interval is data and stays in python.
* Event: the gate answers `due`, `notDue` and `paused` (python `gate` returns
  None, "not_due" or "paused"), the transport statuses of `run_transport` (the
  names of TRANSIENT_STATUSES, STRUCTURAL_STATUSES and NOT_WAKEABLE_STATUSES, plus
  `accepted`; `paused` again when the pause is seen after `ready`), and the health
  verdict `chronic` or `healthy`. The `ready` answer of the inspection is not an
  event: it only leads to the send, whose status is the event.
* Output: what python does or logs for the step: `attempting` (slot claimed),
  `notDue`, `paused`, `accepted`, `deferred` (transient status, back off),
  `errored` (structural status), `notWakeable`, `chronicFailure`, `healthy`.
-/

namespace FleetKitFsm
namespace HeartbeatTick

inductive Phase where
  | idle
  | attempting
  | chronicFailure
  | notWakeable
  deriving DecidableEq, Repr

inductive Backoff where
  | noBackoff
  | step30
  | step60
  | step120
  deriving DecidableEq, Repr

structure State where
  phase : Phase
  backoff : Backoff
  deriving DecidableEq, Repr

inductive Event where
  | due
  | notDue
  | paused
  | accepted
  | busyOrBlockedOrUnknown
  | draftOrUnknown
  | cliTimeout
  | socketUnavailable
  | cliError
  | cliUnavailable
  | inspectionError
  | unavailable
  | wrongAgentKind
  | chronic
  | healthy
  deriving DecidableEq, Repr

inductive Output where
  | attempting
  | notDue
  | paused
  | accepted
  | deferred
  | errored
  | notWakeable
  | chronicFailure
  | healthy
  | refused
  deriving DecidableEq, Repr

def allPhases : List Phase :=
  [.idle, .attempting, .chronicFailure, .notWakeable]

def allBackoffs : List Backoff :=
  [.noBackoff, .step30, .step60, .step120]

def allStates : List State :=
  allBackoffs.map (fun b => { phase := .idle, backoff := b }) ++
  allBackoffs.map (fun b => { phase := .attempting, backoff := b }) ++
  allBackoffs.map (fun b => { phase := .chronicFailure, backoff := b }) ++
  allBackoffs.map (fun b => { phase := .notWakeable, backoff := b })

def allEvents : List Event :=
  [.due, .notDue, .paused, .accepted, .busyOrBlockedOrUnknown, .draftOrUnknown,
   .cliTimeout, .socketUnavailable, .cliError, .cliUnavailable, .inspectionError,
   .unavailable, .wrongAgentKind, .chronic, .healthy]

def allOutputs : List Output :=
  [.attempting, .notDue, .paused, .accepted, .deferred, .errored, .notWakeable,
   .chronicFailure, .healthy, .refused]

/-- The state after a transient status: python `consecutive_defers + 1`, read through `backoff_delay`. -/
def deferStep (b : Backoff) : Backoff :=
  match b with
  | .noBackoff => .step30
  | .step30 => .step60
  | .step60 => .step120
  | .step120 => .step120

/-- The state of a pane with no attempt in flight and no defers: counters reset. -/
def cleared : State :=
  { phase := .idle, backoff := .noBackoff }

/-- `claim_slot`: the slot is spent before any I/O; not allowed while an attempt is in flight. -/
def claimRule (s : State) : Prod State Output :=
  match s.phase with
  | .attempting => (s, .refused)
  | _ => ({ s with phase := .attempting }, .attempting)

/-- `gate`: a pane that is not ticked keeps its state; refused while an attempt is in flight. -/
def gateRule (s : State) (o : Output) : Prod State Output :=
  match s.phase with
  | .attempting => (s, .refused)
  | _ => (s, o)

/-- `run_transport` sees the pause after `ready`: the attempt ends as `paused` (the else branch of `settle_pane`). -/
def pausedRule (s : State) : Prod State Output :=
  match s.phase with
  | .attempting => (cleared, .paused)
  | _ => (s, .paused)

/-- `finish_attempt` and `settle_pane`: the outcome of the attempt in flight; refused when none is. -/
def settleRule (s : State) (next : State) (o : Output) : Prod State Output :=
  match s.phase with
  | .attempting => (next, o)
  | _ => (s, .refused)

/-- `compute_pane_health`: the verdict is only taken while no attempt is in flight and the pane is not wakeable-blocked. -/
def verdictRule (s : State) (p : Phase) (o : Output) : Prod State Output :=
  match s.phase with
  | .idle => ({ s with phase := p }, o)
  | .chronicFailure => ({ s with phase := p }, o)
  | .attempting => (s, .refused)
  | .notWakeable => (s, .refused)

def step (s : State) (e : Event) : Prod State Output :=
  match e with
  | .due => claimRule s
  | .notDue => gateRule s .notDue
  | .paused => pausedRule s
  | .accepted => settleRule s cleared .accepted
  | .busyOrBlockedOrUnknown => settleRule s { s with phase := .idle, backoff := deferStep s.backoff } .deferred
  | .draftOrUnknown => settleRule s { s with phase := .idle, backoff := deferStep s.backoff } .deferred
  | .cliTimeout => settleRule s { s with phase := .idle, backoff := deferStep s.backoff } .deferred
  | .socketUnavailable => settleRule s cleared .errored
  | .cliError => settleRule s cleared .errored
  | .cliUnavailable => settleRule s cleared .errored
  | .inspectionError => settleRule s cleared .errored
  | .unavailable => settleRule s cleared .errored
  | .wrongAgentKind => settleRule s { phase := .notWakeable, backoff := .noBackoff } .notWakeable
  | .chronic => verdictRule s .chronicFailure .chronicFailure
  | .healthy => verdictRule s .idle .healthy

/-- The machine: every event is allowed in every state. -/
def machine : Machine State Event Output :=
  { step := fun s e => some (step s e) }

end HeartbeatTick
end FleetKitFsm
