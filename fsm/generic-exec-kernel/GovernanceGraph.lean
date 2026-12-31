import GenericExecKernel

/-!
# GovernanceGraph — Acyclic Dependency Graph, Verified Landing Readiness & Choice

Reviewed extraction of DAG acyclicity, readiness, and deterministic priority selection
(inspired by LungSpec `PlanState`/`Backlog`, Lean 4.37.0, without adopting any steward
or external JSON/SortCore dependencies).

Owns:
  1. `validateGraph`: refuses empty digest/ids/keys, duplicate ids or `(goal, commission, revision)`
     tuples, invalid refs/revisions, unknown edge endpoints, self-edges, edge ref/dest mismatches,
     and dependency cycles (fuel-bounded topological peeling).
  2. `evidenceSatisfiesEdge`: requires verified `landed_commit` terminal `"done"` evidence matching
     the edge's required landing destination, base ref, and base revision (a mere worker "done"
     without verification or a queued answer never satisfies an edge).
  3. `isItemReady` / `readyItems`: an item is ready iff the graph is valid, the item is neither
     terminal nor already claimed, and every predecessor landing edge is satisfied.
  4. `chooseNextItem`: deterministic choice of the best ready & permitted item by `(priority, id)`,
     with zero worker-count caps and zero pricing assumptions.
-/

namespace GovernanceGraph

open GenericExecKernel

structure ItemKey where
  goal : String
  commission : String
  revision : String
  deriving DecidableEq, Repr

structure GovItem where
  id : String
  key : ItemKey
  priority : Nat
  repo : String
  requiredBaseRef : String
  requiredBaseRev : String
  landingDest : String
  specSha256 : String
  deriving DecidableEq, Repr

structure LandingEdge where
  dependent : String
  predecessor : String
  requiredLandingDest : String
  requiredBaseRef : String
  requiredBaseRev : String
  deriving DecidableEq, Repr

structure LandingEvidence where
  itemId : String
  verified : Bool
  terminalState : String
  proofRequirement : ProofRequirement
  landedDest : String
  landedRev : String
  baseRef : String
  deriving DecidableEq, Repr

structure PlanGraph where
  graphRevision : Nat
  planDigest : String
  items : List GovItem
  edges : List LandingEdge
  deriving DecidableEq, Repr

inductive GraphError where
  | emptyPlanDigest
  | emptyItemId
  | duplicateItemId (id : String)
  | emptyItemKey (id : String)
  | duplicateItemKey (id : String)
  | invalidRefOrRevision (id : String)
  | unknownEndpoint (dependent predecessor : String)
  | selfDependency (id : String)
  | edgeRefMismatch (dependent predecessor : String)
  | cycleDetected (id : String)
  deriving DecidableEq, Repr

def GraphError.code : GraphError → String
  | .emptyPlanDigest => "empty_plan_digest"
  | .emptyItemId => "empty_item_id"
  | .duplicateItemId _ => "duplicate_item_id"
  | .emptyItemKey _ => "empty_item_key"
  | .duplicateItemKey _ => "duplicate_item_key"
  | .invalidRefOrRevision _ => "invalid_ref_or_revision"
  | .unknownEndpoint _ _ => "unknown_endpoint"
  | .selfDependency _ => "self_dependency"
  | .edgeRefMismatch _ _ => "edge_ref_mismatch"
  | .cycleDetected _ => "cycle_detected"

def findItem (items : List GovItem) (id : String) : Option GovItem :=
  items.find? (fun it => it.id == id)

def checkItemsGo (seenIds : List String) (seenKeys : List ItemKey) : List GovItem → Option GraphError
  | [] => none
  | it :: rest =>
      if it.id.isEmpty then
        some .emptyItemId
      else if seenIds.contains it.id then
        some (.duplicateItemId it.id)
      else if it.key.goal.isEmpty || it.key.commission.isEmpty || it.key.revision.isEmpty then
        some (.emptyItemKey it.id)
      else if seenKeys.contains it.key then
        some (.duplicateItemKey it.id)
      else if it.repo.isEmpty || it.requiredBaseRef.isEmpty || it.requiredBaseRev.isEmpty || it.landingDest.isEmpty then
        some (.invalidRefOrRevision it.id)
      else
        checkItemsGo (it.id :: seenIds) (it.key :: seenKeys) rest

def checkEdges (items : List GovItem) : List LandingEdge → Option GraphError
  | [] => none
  | e :: rest =>
      if e.dependent == e.predecessor then
        some (.selfDependency e.dependent)
      else
        match findItem items e.dependent, findItem items e.predecessor with
        | some depItem, some predItem =>
            if e.requiredLandingDest.isEmpty || e.requiredBaseRef.isEmpty ||
               e.requiredBaseRev.isEmpty ||
               e.requiredLandingDest != predItem.landingDest ||
               e.requiredBaseRef != depItem.requiredBaseRef ||
               e.requiredBaseRev != depItem.requiredBaseRev then
              some (.edgeRefMismatch e.dependent e.predecessor)
            else
              checkEdges items rest
        | _, _ =>
            some (.unknownEndpoint e.dependent e.predecessor)

def predsOf (edges : List LandingEdge) (id : String) : List String :=
  (edges.filter (fun e => e.dependent == id)).map (·.predecessor)

def addable (items : List GovItem) (edges : List LandingEdge) (resolved : List String) : List GovItem :=
  items.filter (fun it =>
    !(resolved.contains it.id) &&
    (predsOf edges it.id).all (fun p => resolved.contains p))

def resolveLoop : Nat → List GovItem → List LandingEdge → List String → List String
  | 0, _, _, resolved => resolved
  | fuel + 1, items, edges, resolved =>
      let newly := (addable items edges resolved).map (·.id)
      if newly.isEmpty then resolved
      else resolveLoop fuel items edges (resolved ++ newly)

def cycleId (items : List GovItem) (edges : List LandingEdge) : Option String :=
  let resolved := resolveLoop items.length items edges []
  match items.find? (fun it => !(resolved.contains it.id)) with
  | some it => some it.id
  | none => none

def validateGraph (g : PlanGraph) : Except GraphError Unit :=
  if g.planDigest.isEmpty then
    .error .emptyPlanDigest
  else
    match checkItemsGo [] [] g.items with
    | some err => .error err
    | none =>
        match checkEdges g.items g.edges with
        | some err => .error err
        | none =>
            match cycleId g.items g.edges with
            | some cid => .error (.cycleDetected cid)
            | none => .ok ()

def graphValid (g : PlanGraph) : Bool :=
  match validateGraph g with
  | .ok () => true
  | .error _ => false

/-- Landing evidence satisfies an explicit landing edge ONLY when:
    - itemId matches edge.predecessor,
    - verified = true (a mere worker "done" is false),
    - terminalState = "done" (a queued / in-progress / failed answer is false),
    - proofRequirement = .landedCommit,
    - landedRev is non-empty,
    - landedDest matches edge.requiredLandingDest,
    - baseRef matches edge.requiredBaseRef,
    - edge.requiredBaseRev is non-empty and landedRev matches it. -/
def evidenceSatisfiesEdge (e : LandingEdge) (ev : LandingEvidence) : Bool :=
  ev.itemId == e.predecessor &&
  ev.verified &&
  ev.terminalState == "done" &&
  ev.proofRequirement == .landedCommit &&
  !ev.landedRev.isEmpty &&
  ev.landedDest == e.requiredLandingDest &&
  ev.baseRef == e.requiredBaseRef &&
  !e.requiredBaseRev.isEmpty && ev.landedRev == e.requiredBaseRev

def edgeSatisfied (evidences : List LandingEvidence) (e : LandingEdge) : Bool :=
  evidences.any (evidenceSatisfiesEdge e)

def edgesFor (edges : List LandingEdge) (itemId : String) : List LandingEdge :=
  edges.filter (fun e => e.dependent == itemId)

def allPredecessorsSatisfied (edges : List LandingEdge) (evidences : List LandingEvidence) (itemId : String) : Bool :=
  (edgesFor edges itemId).all (edgeSatisfied evidences)

def isItemReady (g : PlanGraph) (evidences : List LandingEvidence)
    (terminalIds claimedIds : List String) (it : GovItem) : Bool :=
  graphValid g &&
  g.items.contains it &&
  !(terminalIds.contains it.id) &&
  !(claimedIds.contains it.id) &&
  allPredecessorsSatisfied g.edges evidences it.id

def readyItems (g : PlanGraph) (evidences : List LandingEvidence)
    (terminalIds claimedIds : List String) : List GovItem :=
  if graphValid g then
    g.items.filter (fun it =>
      !(terminalIds.contains it.id) &&
      !(claimedIds.contains it.id) &&
      allPredecessorsSatisfied g.edges evidences it.id)
  else
    []

/-- Total deterministic preference order on items: lower priority number first, tie-break by id. -/
def itemBefore (a b : GovItem) : Bool :=
  a.priority < b.priority || (a.priority == b.priority && a.id <= b.id)

def pickBest : List GovItem → Option GovItem
  | [] => none
  | x :: xs =>
      some (xs.foldl (fun best cur => if itemBefore cur best then cur else best) x)

/-- Deterministically select the next ready & explicitly permitted item.
    No worker-count cap and no pricing assumption. -/
def chooseNextItem (g : PlanGraph) (evidences : List LandingEvidence)
    (terminalIds claimedIds permittedIds : List String) : Option GovItem :=
  let candidates := (readyItems g evidences terminalIds claimedIds).filter (fun it => permittedIds.contains it.id)
  pickBest candidates

end GovernanceGraph
