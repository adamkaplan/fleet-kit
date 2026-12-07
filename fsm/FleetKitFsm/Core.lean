/-! Core definitions for fleet state machines. Definitions only. -/

namespace FleetKitFsm

/-- A machine over states `S`, events `E` and outputs `O`.
`step s e` is `none` when the event is not allowed in state `s`. -/
structure Machine (S E O : Type) where
  step : S → E → Option (S × O)

/-- A state is terminal when no event is allowed in it. -/
def Terminal {S E O : Type} (m : Machine S E O) (s : S) : Prop :=
  ∀ e, m.step s e = none

/-- States reachable from `s0` by allowed events. -/
inductive Reachable {S E O : Type} (m : Machine S E O) (s0 : S) : S → Prop
  | refl : Reachable m s0 s0
  | step {s s' : S} {o : O} (e : E) :
      Reachable m s0 s → m.step s e = some (s', o) → Reachable m s0 s'

/-- A predicate holding in every state reachable from `s0`. -/
def Invariant {S E O : Type} (m : Machine S E O) (s0 : S) (p : S → Prop) : Prop :=
  ∀ s, Reachable m s0 s → p s

/-- Every reachable state is either terminal or has an allowed event. -/
def DeadlockFree {S E O : Type} (m : Machine S E O) (s0 : S) : Prop :=
  ∀ s, Reachable m s0 s → Terminal m s ∨ ∃ e s' o, m.step s e = some (s', o)

end FleetKitFsm
