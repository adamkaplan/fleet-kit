import FleetKitFsm.Core

/-!
LaunchQueue: a Lean model of the per-id lifecycle of the launch queue.
Definitions only. A CHECKED MIRROR of the python: fleetkit stays the source of truth, and
tests/switchboard/test_fsm_launch_queue_spec.py checks this file against it.
Transcribed from fleetkit/switchboard/launch_queue.py.

abstraction:
* Mirrors `queue_fold` (the last line of an id decides), `queue_view` (which entries are
  listed, skipped or hidden), `queue_add` (the entry line), `queue_note` (the status
  line of the cloud lane) and `queue_change` (the cancel and priority ops), and the
  constants QUEUE_STATES and QUEUE_GONE.
* The machine is the PHASE of one id across its lines, not its data. Ids, lanes, names,
  kinds, timestamps, `rev` and `line` numbers, ages, the stale clock (QUEUE_STALE_SECONDS
  and `until`), priority values, reasons, pods, plan hashes and the launch order stay in
  python. The lane check of `queue_change` and the field checks of `queue_add` are data
  too; an op that python refuses for them never reaches the machine.
* It has NO terminal states. python has none: an entry of any phase is read again, and a
  gone entry can still get a later line. Every event is allowed in every state; an event
  that does not fit is answered as the value `rejected` (the state is unchanged), never
  as a missing result.
* State (a structure): `phase`, `cancelled` and `skipped`. `phase` is the `state` of the
  last status line of the id, one of QUEUE_STATES in lowerCamelCase (`queued` when the id
  has no status line). `cancelled` is the `cancelled` flag the cancel op sets on the
  entry. `skipped` is `queue_view`'s `refused` flag: the last status is `refused` and its
  `rev` is not below the entry's `line`, so a replacement entry line clears it.
  ASSUMPTION: `noteRefused` always carries a `rev` not below the entry's `line` (python
  `queue_view`: `last.rev >= entry.line`). `queue_note` takes `rev` from the lines it has
  seen, so this holds unless the entry line is appended after that read and before the
  status line; such a refused line is listed by python and modelled here as `skipped`.
  The `rev` comparison itself stays in python.
* Event: the entry line (`entry`, a new or replacement line of the id: it clears
  `cancelled` and `skipped`, and the last status line stays), the ops `cancel` and
  `priority`, and the status line of each state (`noteQueued` and so on).
* Output: what `queue_view` makes of the id after the step: `listed`, `skipped` (listed
  but passed over by `queue_next_plan`) or `hidden` (cancelled, or a phase of
  QUEUE_GONE); `rejected` for a cancel or priority op on a cancelled entry (python
  `queue_change`: "no queued entry").
-/

namespace FleetKitFsm
namespace LaunchQueue

inductive Phase where
  | queued
  | waiting
  | launched
  | refused
  | stale
  | superseded
  | finished
  deriving DecidableEq, Repr

structure State where
  phase : Phase
  cancelled : Bool
  skipped : Bool
  deriving DecidableEq, Repr

inductive Event where
  | entry
  | cancel
  | priority
  | noteQueued
  | noteWaiting
  | noteLaunched
  | noteRefused
  | noteStale
  | noteSuperseded
  | noteFinished
  deriving DecidableEq, Repr

inductive Output where
  | listed
  | skipped
  | hidden
  | rejected
  deriving DecidableEq, Repr

def allPhases : List Phase :=
  [.queued, .waiting, .launched, .refused, .stale, .superseded, .finished]

def allStates : List State :=
  allPhases.map (fun p => { phase := p, cancelled := false, skipped := false }) ++
  allPhases.map (fun p => { phase := p, cancelled := false, skipped := true }) ++
  allPhases.map (fun p => { phase := p, cancelled := true, skipped := false }) ++
  allPhases.map (fun p => { phase := p, cancelled := true, skipped := true })

def allEvents : List Event :=
  [.entry, .cancel, .priority, .noteQueued, .noteWaiting, .noteLaunched, .noteRefused,
   .noteStale, .noteSuperseded, .noteFinished]

def allOutputs : List Output :=
  [.listed, .skipped, .hidden, .rejected]

/-- QUEUE_GONE: the phases whose entry `queue_view` leaves out. -/
def isGone (p : Phase) : Bool :=
  match p with
  | .launched => true
  | .finished => true
  | .superseded => true
  | .queued => false
  | .waiting => false
  | .refused => false
  | .stale => false

/-- `queue_view`: cancelled or gone is hidden, a refused entry not replaced is skipped, the rest is listed. -/
def view (s : State) : Output :=
  match s.cancelled with
  | true => .hidden
  | false =>
    match isGone s.phase with
    | true => .hidden
    | false =>
      match s.skipped with
      | true => .skipped
      | false => .listed

/-- `queue_add` and a replacement line of `queue_fold`: the entry is taken afresh, the last status line stays. -/
def entryRule (s : State) : Prod State Output :=
  let n : State := { s with cancelled := false, skipped := false }
  (n, view n)

/-- `queue_change` with op cancel: sets `cancelled`; refused when the entry is already cancelled. -/
def cancelRule (s : State) : Prod State Output :=
  match s.cancelled with
  | true => (s, .rejected)
  | false =>
    let n : State := { s with cancelled := true }
    (n, view n)

/-- `queue_change` with op priority: the phase does not change; refused when the entry is cancelled. -/
def priorityRule (s : State) : Prod State Output :=
  match s.cancelled with
  | true => (s, .rejected)
  | false => (s, view s)

/-- `queue_note` and the status line of `queue_fold`: the last line of the id decides the phase. -/
def noteRule (s : State) (p : Phase) (skip : Bool) : Prod State Output :=
  let n : State := { s with phase := p, skipped := skip }
  (n, view n)

def step (s : State) (e : Event) : Prod State Output :=
  match e with
  | .entry => entryRule s
  | .cancel => cancelRule s
  | .priority => priorityRule s
  | .noteQueued => noteRule s .queued false
  | .noteWaiting => noteRule s .waiting false
  | .noteLaunched => noteRule s .launched false
  | .noteRefused => noteRule s .refused true
  | .noteStale => noteRule s .stale false
  | .noteSuperseded => noteRule s .superseded false
  | .noteFinished => noteRule s .finished false

/-- The machine: every event is allowed in every state. -/
def machine : Machine State Event Output :=
  { step := fun s e => some (step s e) }

end LaunchQueue
end FleetKitFsm
