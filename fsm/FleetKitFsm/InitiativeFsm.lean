/-!
InitiativeFsm: Lean model of the per-initiative zero-LLM wake decision.
Transcribed from fleetkit/fsm4/initiative.py. Lean has never been run on this file
(no toolchain in the authoring sandbox); the proofs are NOT checked.
See docs/plans/initiative-fsm-interpretation.md for every ASSUMED meaning.
-/
namespace FleetKitFsm.InitiativeFsm

inductive Phase | Active | Waiting | Escalated | Retired deriving DecidableEq, Repr
inductive Channel | Targeted | SelfScheduled | Progress deriving DecidableEq, Repr
inductive Effect
  | Wake (c : Channel) | ScheduleSelfWake | Escalate | Retire | NoOp
  deriving DecidableEq, Repr
inductive Event
  | KrDone (k : Nat) | KrReopened (k : Nat) | DepAdded (d : Nat) | DepResolved (d : Nat)
  | SelfWakeFired | ProgressObserved (madeProgress : Bool) | WindowRolled | PersonReplied
  deriving DecidableEq, Repr

structure Params where
  selfWakeBudget : Nat
  strikeLimit : Nat
  deriving Repr

/-- The owner's strike limit is 2; the budget is a free parameter. -/
def defaultParams : Params := { selfWakeBudget := 3, strikeLimit := 2 }

structure State where
  krs : List (Nat × Bool)
  deps : List Nat
  phase : Phase
  strikes : Nat
  budgetUsed : Nat
  pending : Bool
  deriving Repr

def allDone (s : State) : Bool := !s.krs.isEmpty && s.krs.all (fun p => p.2)

def setKr (krs : List (Nat × Bool)) (k : Nat) (v : Bool) : List (Nat × Bool) :=
  if krs.any (fun p => p.1 == k) then krs.map (fun p => if p.1 == k then (k, v) else p)
  else if v then krs ++ [(k, v)] else krs

def settle (s : State) : State :=
  match s.phase with
  | Phase.Active => { s with phase := if s.deps.isEmpty then Phase.Active else Phase.Waiting }
  | Phase.Waiting => { s with phase := if s.deps.isEmpty then Phase.Active else Phase.Waiting }
  | _ => s

/-- Event body before the retirement and liveness post-processing. -/
def core (p : Params) (s : State) : Event → State × List Effect
  | Event.KrDone k => ({ s with krs := setKr s.krs k true }, [Effect.Wake Channel.Targeted])
  | Event.KrReopened k => ({ s with krs := setKr s.krs k false }, [Effect.Wake Channel.Targeted])
  | Event.DepAdded d =>
    let deps := if s.deps.contains d then s.deps else d :: s.deps
    ({ s with deps := deps, phase := if s.phase = Phase.Active then Phase.Waiting else s.phase },
      [Effect.NoOp])
  | Event.DepResolved d =>
    if s.deps.contains d then
      let deps := s.deps.filter (fun x => x != d)
      match s.phase with
      | Phase.Escalated =>
        ({ s with deps := deps, strikes := 0,
                  phase := if deps.isEmpty then Phase.Active else Phase.Waiting },
          [Effect.Wake Channel.Targeted])
      | _ => ({ s with deps := deps }, [Effect.Wake Channel.Targeted])
    else (s, [Effect.NoOp])
  | Event.SelfWakeFired =>
    if s.phase = Phase.Active then
      if s.budgetUsed < p.selfWakeBudget then
        ({ s with budgetUsed := s.budgetUsed + 1, pending := true },
          [Effect.Wake Channel.SelfScheduled, Effect.ScheduleSelfWake])
      else ({ s with pending := true }, [Effect.Wake Channel.Progress])
    else (s, [Effect.NoOp])
  | Event.ProgressObserved prog =>
    if s.phase = Phase.Active then
      if prog then ({ s with strikes := 0, pending := true }, [Effect.ScheduleSelfWake])
      else if s.strikes + 1 ≥ p.strikeLimit then
        ({ s with strikes := s.strikes + 1, phase := Phase.Escalated, pending := false },
          [Effect.Escalate])
      else ({ s with strikes := s.strikes + 1, pending := true }, [Effect.Wake Channel.Progress])
    else (s, [Effect.NoOp])
  | Event.WindowRolled => ({ s with budgetUsed := 0 }, [Effect.NoOp])
  | Event.PersonReplied =>
    if s.phase = Phase.Escalated then
      ({ s with strikes := 0, phase := if s.deps.isEmpty then Phase.Active else Phase.Waiting },
        [Effect.Wake Channel.Targeted])
    else (s, [Effect.NoOp])

def hasFuture (fx : List Effect) : Bool :=
  fx.any (fun e => match e with
    | Effect.Wake _ => true | Effect.ScheduleSelfWake => true | Effect.Escalate => true | _ => false)

def step (p : Params) (s : State) (e : Event) : State × List Effect :=
  if s.phase = Phase.Retired then (s, [Effect.NoOp])
  else
    let r := core p s e
    let s1 := settle r.1
    if allDone s1 then ({ s1 with phase := Phase.Retired, pending := false }, [Effect.Retire])
    else if s1.phase = Phase.Active && !s1.pending && !hasFuture r.2 then
      ({ s1 with pending := true }, r.2 ++ [Effect.ScheduleSelfWake])
    else if s1.phase = Phase.Waiting || s1.phase = Phase.Escalated then
      ({ s1 with pending := false }, r.2)
    else (s1, r.2)

-- Theorem statements (hypotheses abbreviated as predicates over step).

/-- (1) Active, some KR open, no open dependency: the step leaves a future wake. -/
theorem no_silent_idle_when_unblocked (p : Params) (s : State) (e : Event)
    (hA : s.phase = Phase.Active) (hD : s.deps = []) (hK : allDone s = false) :
    let r := step p s e
    r.1.phase = Phase.Active → (r.1.pending = true ∨ hasFuture r.2 = true) := by
  -- PENDING PROOF: no_silent_idle_when_unblocked -- unfold step; the third branch of step adds ScheduleSelfWake whenever Active, not pending and no future effect
  sorry -- PENDING PROOF

/-- (2) Every KR done and at least one KR: retire. (Retired input already is Retired.) -/
theorem auto_retire_when_all_krs_done (p : Params) (s : State) (e : Event)
    (h : allDone (core p s e).1 = true) (hr : s.phase ≠ Phase.Retired) :
    (step p s e).1.phase = Phase.Retired ∧ (step p s e).2 = [Effect.Retire] := by
  -- PENDING PROOF: auto_retire_when_all_krs_done -- settle keeps krs, so allDone holds and step takes the retire branch
  sorry -- PENDING PROOF

/-- Number of SelfScheduled wakes in an effect list. -/
def selfWakes (fx : List Effect) : Nat := (fx.filter (fun e => e = Effect.Wake Channel.SelfScheduled)).length

/-- (3) A step emits a SelfScheduled wake only if budgetUsed < budget, and then budgetUsed grows by one;
    only WindowRolled lowers it. Hence within a window the count is at most the budget. -/
theorem bounded_self_wake_budget (p : Params) (s : State) (e : Event)
    (h : s.budgetUsed ≤ p.selfWakeBudget) :
    (step p s e).1.budgetUsed ≤ p.selfWakeBudget ∧
    (selfWakes (step p s e).2 = 1 → s.budgetUsed < p.selfWakeBudget) := by
  -- PENDING PROOF: bounded_self_wake_budget -- case on e; only SelfWakeFired increments, guarded by the budget test
  sorry -- PENDING PROOF

/-- (4) The strike that reaches the limit escalates once; an Escalated state emits no self wake
    for SelfWakeFired or ProgressObserved. -/
theorem escalation_terminates_stall_loop (p : Params) (s : State)
    (hA : s.phase = Phase.Active) (hS : s.strikes + 1 ≥ p.strikeLimit) (hK : allDone s = false) :
    (step p s (Event.ProgressObserved false)).1.phase = Phase.Escalated ∧
    (step p s (Event.ProgressObserved false)).2 = [Effect.Escalate] ∧
    (∀ s', s'.phase = Phase.Escalated → s'.krs = s.krs →
      (step p s' Event.SelfWakeFired).2 = [Effect.NoOp] ∧
      (step p s' (Event.ProgressObserved false)).2 = [Effect.NoOp]) := by
  -- PENDING PROOF: escalation_terminates_stall_loop -- unfold step/core; the Escalated branch of core returns NoOp
  sorry -- PENDING PROOF

/-- (5) Resolving the last open dependency of a Waiting initiative activates it with a Targeted wake. -/
theorem dep_event_unblocks_automatically (p : Params) (s : State) (d : Nat)
    (hW : s.phase = Phase.Waiting) (hD : s.deps = [d]) (hK : allDone s = false) :
    (step p s (Event.DepResolved d)).1.phase = Phase.Active ∧
    Effect.Wake Channel.Targeted ∈ (step p s (Event.DepResolved d)).2 := by
  -- PENDING PROOF: dep_event_unblocks_automatically -- deps becomes [], settle gives Active, effects start with the Targeted wake
  sorry -- PENDING PROOF

end FleetKitFsm.InitiativeFsm
