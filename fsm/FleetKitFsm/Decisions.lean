import FleetKitFsm.Core

/-!
Decisions: a Lean model of the governance decision/escalation machine.
Definitions only. Transcribed from fleetkit/fsm4/model.py and step.py.

abstraction:
* The machine is the pair (ledger state fields the python reads, input) ->
  (next ledger state, decision output). It has NO terminal states: `cancel`
  sets `closed` and a closed state still accepts every command and refuses it
  with a `closedAsk` decision. A refusal is a value, never a missing result.
* State (a structure, python `State`): the fields `closed`, `go`, `budgetLeft`
  (each 0/1 in python, Bool here) and `ledger` (python tuple of `Decision`,
  here a list; each Decision is kind, owner, status). The python input space
  pins 5 ledgers (`allLedgers`, python ledger codes 0..4); a step may append
  decisions, so `step` is total over every ledger list.
* Event: a command plus its argument is ONE event name, the lowerCamelCase
  values joined with `.` in declared order: `dispatch`, `extend`,
  `oracleFailed`, `outOfScope`, `cancel`, `unknownUnhealed`, `grantGo.cos`,
  `resolve.human`, `escalate.executive`, `supersede.noGo` and so on. The
  argument is a tier for grantGo and resolve, an actor for escalate and a
  decision kind for supersede. Together with the 40 pinned states this is the
  840 vector inputs.
* Output: the result code and decision kind of python `Result` are ONE name,
  `<code>.<kind>` (`refused.closedAsk`, `blocked.noGo`, `superseded.noGo`),
  and `accepted` and `ignored` carry no kind. The decision index and the
  fields of the next state are read from the next state itself.
-/

namespace FleetKitFsm
namespace Decisions

inductive Tier where
  | cos
  | human
  deriving DecidableEq, Repr

inductive Actor where
  | caretaker
  | executive
  | human
  deriving DecidableEq, Repr

inductive Kind where
  | noGo
  | closedAsk
  | budgetExhausted
  | oracleFailed
  | outOfScope
  | tierViolation
  | unknownDecision
  | unknownFailure
  deriving DecidableEq, Repr

inductive Status where
  | pending
  | resolved
  | superseded
  deriving DecidableEq, Repr

structure Decision where
  kind : Kind
  owner : Tier
  status : Status
  deriving DecidableEq, Repr

structure State where
  closed : Bool
  go : Bool
  budgetLeft : Bool
  ledger : List Decision
  deriving DecidableEq, Repr

inductive Event where
  | dispatch
  | extend
  | oracleFailed
  | outOfScope
  | grantGo.cos
  | grantGo.human
  | resolve.cos
  | resolve.human
  | escalate.caretaker
  | escalate.executive
  | escalate.human
  | supersede.noGo
  | supersede.closedAsk
  | supersede.budgetExhausted
  | supersede.oracleFailed
  | supersede.outOfScope
  | supersede.tierViolation
  | supersede.unknownDecision
  | supersede.unknownFailure
  | cancel
  | unknownUnhealed
  deriving DecidableEq, Repr

inductive Output where
  | accepted
  | ignored
  | refused.closedAsk
  | refused.outOfScope
  | refused.tierViolation
  | refused.unknownDecision
  | blocked.noGo
  | blocked.budgetExhausted
  | blocked.oracleFailed
  | blocked.unknownFailure
  | superseded.noGo
  | superseded.closedAsk
  | superseded.budgetExhausted
  | superseded.oracleFailed
  | superseded.outOfScope
  | superseded.tierViolation
  | superseded.unknownDecision
  | superseded.unknownFailure
  deriving DecidableEq, Repr

/-- python `owner_of_kind`. -/
def ownerOfKind : Kind -> Tier
  | .outOfScope => .cos
  | .unknownFailure => .cos
  | .noGo => .human
  | .closedAsk => .human
  | .budgetExhausted => .human
  | .oracleFailed => .human
  | .tierViolation => .human
  | .unknownDecision => .human

/-- python `_with_decision`: append a pending decision of kind `k`. -/
def append (s : State) (k : Kind) (o : Output) : Prod State Output :=
  ({ s with ledger := s.ledger ++ [{ kind := k, owner := ownerOfKind k, status := .pending }] }, o)

def allLedgers : List (List Decision) :=
  [ [],
    [{ kind := .outOfScope, owner := .cos, status := .pending }],
    [{ kind := .noGo, owner := .human, status := .pending }],
    [{ kind := .noGo, owner := .human, status := .resolved }],
    [{ kind := .unknownFailure, owner := .cos, status := .pending }] ]

def allStates : List State :=
  (allLedgers.map fun l => { closed := false, go := false, budgetLeft := false, ledger := l }) ++
  (allLedgers.map fun l => { closed := false, go := false, budgetLeft := true, ledger := l }) ++
  (allLedgers.map fun l => { closed := false, go := true, budgetLeft := false, ledger := l }) ++
  (allLedgers.map fun l => { closed := false, go := true, budgetLeft := true, ledger := l }) ++
  (allLedgers.map fun l => { closed := true, go := false, budgetLeft := false, ledger := l }) ++
  (allLedgers.map fun l => { closed := true, go := false, budgetLeft := true, ledger := l }) ++
  (allLedgers.map fun l => { closed := true, go := true, budgetLeft := false, ledger := l }) ++
  (allLedgers.map fun l => { closed := true, go := true, budgetLeft := true, ledger := l })

def allEvents : List Event :=
  [ .dispatch, .extend, .oracleFailed, .outOfScope,
    .grantGo.cos, .grantGo.human, .resolve.cos, .resolve.human,
    .escalate.caretaker, .escalate.executive, .escalate.human,
    .supersede.noGo, .supersede.closedAsk, .supersede.budgetExhausted,
    .supersede.oracleFailed, .supersede.outOfScope, .supersede.tierViolation,
    .supersede.unknownDecision, .supersede.unknownFailure,
    .cancel, .unknownUnhealed ]

def allOutputs : List Output :=
  [ .accepted, .ignored,
    .refused.closedAsk, .refused.outOfScope, .refused.tierViolation, .refused.unknownDecision,
    .blocked.noGo, .blocked.budgetExhausted, .blocked.oracleFailed, .blocked.unknownFailure,
    .superseded.noGo, .superseded.closedAsk, .superseded.budgetExhausted,
    .superseded.oracleFailed, .superseded.outOfScope, .superseded.tierViolation,
    .superseded.unknownDecision, .superseded.unknownFailure ]

/-- python `_dispatch`; `isDispatch` is false for `extend`. -/
def dispatchRule (s : State) (isDispatch : Bool) : Prod State Output :=
  if s.closed then append s .closedAsk .refused.closedAsk
  else if isDispatch && !s.go then append s .noGo .blocked.noGo
  else if !s.budgetLeft then append s .budgetExhausted .blocked.budgetExhausted
  else ({ s with budgetLeft := false }, .accepted)

/-- python `_on_decision0`: no decision is unknown, a settled one is ignored,
a pending first decision goes to `f`. -/
def onDecision0 (s : State) (f : Decision -> List Decision -> Prod State Output) : Prod State Output :=
  match s.ledger with
  | [] => append s .unknownDecision .refused.unknownDecision
  | d0 :: rest =>
    match d0.status with
    | .pending => f d0 rest
    | .resolved => (s, .ignored)
    | .superseded => (s, .ignored)

def supersedeOutput : Kind -> Output
  | .noGo => .superseded.noGo
  | .closedAsk => .superseded.closedAsk
  | .budgetExhausted => .superseded.budgetExhausted
  | .oracleFailed => .superseded.oracleFailed
  | .outOfScope => .superseded.outOfScope
  | .tierViolation => .superseded.tierViolation
  | .unknownDecision => .superseded.unknownDecision
  | .unknownFailure => .superseded.unknownFailure

def supersedeRule (s : State) (k : Kind) : Prod State Output :=
  onDecision0 s fun d0 rest =>
    ({ s with ledger := ({ d0 with status := .superseded } :: rest) ++
        [{ kind := k, owner := ownerOfKind k, status := .pending }] }, supersedeOutput k)

def resolveRule (s : State) (t : Tier) : Prod State Output :=
  onDecision0 s fun d0 rest =>
    if d0.owner = t then
      ({ s with ledger := { d0 with status := .resolved } :: rest }, .accepted)
    else append s .tierViolation .refused.tierViolation

def escalateRule (s : State) (a : Actor) : Prod State Output :=
  onDecision0 s fun d0 rest =>
    if a != .executive then append s .outOfScope .refused.outOfScope
    else if d0.owner = .human then append s .tierViolation .refused.tierViolation
    else ({ s with ledger := { d0 with owner := .human } :: rest }, .accepted)

def grantGoRule (s : State) (t : Tier) : Prod State Output :=
  if t = .human then ({ s with go := true }, .accepted)
  else append s .tierViolation .refused.tierViolation

/-- python `step`, rule by rule. Total: a refusal is an output value. -/
def step (s : State) (e : Event) : Prod State Output :=
  match e with
  | .dispatch => dispatchRule s true
  | .extend => dispatchRule s false
  | .oracleFailed => append s .oracleFailed .blocked.oracleFailed
  | .outOfScope => append s .outOfScope .refused.outOfScope
  | .grantGo.cos => grantGoRule s .cos
  | .grantGo.human => grantGoRule s .human
  | .cancel => ({ s with closed := true }, .accepted)
  | .unknownUnhealed => append s .unknownFailure .blocked.unknownFailure
  | .resolve.cos => resolveRule s .cos
  | .resolve.human => resolveRule s .human
  | .escalate.caretaker => escalateRule s .caretaker
  | .escalate.executive => escalateRule s .executive
  | .escalate.human => escalateRule s .human
  | .supersede.noGo => supersedeRule s .noGo
  | .supersede.closedAsk => supersedeRule s .closedAsk
  | .supersede.budgetExhausted => supersedeRule s .budgetExhausted
  | .supersede.oracleFailed => supersedeRule s .oracleFailed
  | .supersede.outOfScope => supersedeRule s .outOfScope
  | .supersede.tierViolation => supersedeRule s .tierViolation
  | .supersede.unknownDecision => supersedeRule s .unknownDecision
  | .supersede.unknownFailure => supersedeRule s .unknownFailure

/-- The machine: every event is allowed in every state. -/
def machine : Machine State Event Output :=
  { step := fun s e => some (step s e) }

end Decisions
end FleetKitFsm
