import GenericExecKernel

/-!
# GovernanceGraph — Landing DAG, Resolved-Base Readiness & Deterministic Choice

Reviewed extraction of the acyclicity and readiness laws from the pinned plan/backlog
sources, without their steward, JSON decoder, queue capacity, or sort dependency.

A landing edge does not predict a future commit.  It requires verified evidence for the
predecessor's actual landed commit and a verified ancestry fact from that commit to the
dependent's resolved base tip.  The resolved base is therefore part of the order binding.
-/

namespace GovernanceGraph

open GenericExecKernel

structure ItemKey where
  goal : String
  commission : String
  revision : String
  deriving DecidableEq, Repr

/-- One stable governance work identity. -/
structure GovItem where
  id : String
  key : ItemKey
  priority : Nat
  repo : String
  requiredBaseRef : String
  landingDest : String
  operationId : String
  specSha256 : String
  deriving DecidableEq, Repr

/-- Explicit landing relation.  No `requiredBaseRev`: the predecessor's commit is not
    knowable until it lands. -/
structure LandingEdge where
  dependent : String
  predecessor : String
  requiredRepo : String
  requiredLandingDest : String
  requiredBaseRef : String
  deriving DecidableEq, Repr

/-- Verified landed result, bound to the exact predecessor task and operation. -/
structure LandingEvidence where
  itemId : String
  itemKey : ItemKey
  operationId : String
  specSha256 : String
  repo : String
  verified : Bool
  terminalState : String
  proofRequirement : ProofRequirement
  proofSatisfied : Bool
  landedDest : String
  landedRev : String
  baseRef : String
  deriving DecidableEq, Repr

/-- Independent ancestry attestation: `landedCommit` is contained in `baseTip`. -/
structure AncestryFact where
  repo : String
  destination : String
  landedCommit : String
  baseTip : String
  verified : Bool
  deriving DecidableEq, Repr

/-- The exact base resolved for an order.  Permission/tree/holder are bound separately. -/
structure ResolvedBase where
  itemId : String
  itemKey : ItemKey
  operationId : String
  specSha256 : String
  repo : String
  baseRef : String
  tip : String
  ancestry : List AncestryFact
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
  | duplicateOperationId (id : String)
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
  | .duplicateOperationId _ => "duplicate_operation_id"
  | .invalidRefOrRevision _ => "invalid_ref_or_revision"
  | .unknownEndpoint _ _ => "unknown_endpoint"
  | .selfDependency _ => "self_dependency"
  | .edgeRefMismatch _ _ => "edge_ref_mismatch"
  | .cycleDetected _ => "cycle_detected"

def findItem (items : List GovItem) (id : String) : Option GovItem :=
  items.find? (fun it => it.id == id)

def checkItemsGo (seenIds : List String) (seenKeys : List ItemKey) (seenOperations : List String) :
    List GovItem → Option GraphError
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
      else if seenOperations.contains it.operationId then
        some (.duplicateOperationId it.operationId)
      else if it.repo.isEmpty || it.requiredBaseRef.isEmpty || it.landingDest.isEmpty ||
          it.operationId.isEmpty || !isValidSha256 it.specSha256 then
        some (.invalidRefOrRevision it.id)
      else
        checkItemsGo (it.id :: seenIds) (it.key :: seenKeys) (it.operationId :: seenOperations) rest

def checkEdges (items : List GovItem) : List LandingEdge → Option GraphError
  | [] => none
  | e :: rest =>
      if e.dependent == e.predecessor then
        some (.selfDependency e.dependent)
      else
        match findItem items e.dependent, findItem items e.predecessor with
        | some depItem, some predItem =>
            if e.requiredRepo.isEmpty || e.requiredLandingDest.isEmpty || e.requiredBaseRef.isEmpty ||
               e.requiredRepo != depItem.repo ||
               e.requiredRepo != predItem.repo ||
               e.requiredLandingDest != predItem.landingDest ||
               e.requiredBaseRef != depItem.requiredBaseRef then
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

def unresolved (items : List GovItem) (resolved : List String) : List GovItem :=
  items.filter (fun it => !(resolved.contains it.id))

def resolveStep (items : List GovItem) (edges : List LandingEdge) (resolved : List String) : List String :=
  resolved ++ (addable items edges resolved).map (·.id)

def resolveLoop : Nat → List GovItem → List LandingEdge → List String → List String
  | 0, _, _, resolved => resolved
  | fuel + 1, items, edges, resolved =>
      resolveLoop fuel items edges (resolveStep items edges resolved)

def cycleId (items : List GovItem) (edges : List LandingEdge) : Option String :=
  match unresolved items (resolveLoop items.length items edges []) with
  | it :: _ => some it.id
  | [] => none

def validateGraph (g : PlanGraph) : Except GraphError Unit :=
  if g.planDigest.isEmpty then
    .error .emptyPlanDigest
  else
    match checkItemsGo [] [] [] g.items with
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

/-- Stuck set: non-empty, and every member depends on another member. -/
def Stuck (items : List GovItem) (edges : List LandingEdge) (s : List String) : Prop :=
  (∃ it ∈ items, it.id ∈ s) ∧
  ∀ it ∈ items, it.id ∈ s → ∃ dep ∈ predsOf edges it.id, dep ∈ s

def evidenceSatisfiesItem (it : GovItem) (ev : LandingEvidence) : Bool :=
  ev.itemId == it.id &&
  ev.itemKey == it.key &&
  ev.operationId == it.operationId &&
  ev.specSha256 == it.specSha256 &&
  ev.repo == it.repo &&
  ev.baseRef == it.requiredBaseRef

/-- A verified actual predecessor landing, bound to the exact predecessor task. -/
def evidenceSatisfiesEdge (e : LandingEdge) (pred : GovItem) (ev : LandingEvidence) : Bool :=
  evidenceSatisfiesItem pred ev &&
  ev.verified &&
  ev.terminalState == "done" &&
  ev.proofRequirement == .landedCommit &&
  ev.proofSatisfied &&
  !ev.landedRev.isEmpty &&
  ev.landedDest == e.requiredLandingDest &&
  ev.repo == e.requiredRepo

/-- A verified ancestry fact binds the actual landed commit to the dependent's resolved tip. -/
def baseSatisfiesEdge (e : LandingEdge) (dep pred : GovItem) (ev : LandingEvidence)
    (base : ResolvedBase) : Bool :=
  base.itemId == dep.id &&
  base.itemKey == dep.key &&
  base.operationId == dep.operationId &&
  base.specSha256 == dep.specSha256 &&
  base.repo == dep.repo &&
  base.baseRef == e.requiredBaseRef &&
  !base.tip.isEmpty &&
  evidenceSatisfiesEdge e pred ev &&
  base.ancestry.any (fun a =>
    a.verified &&
    a.repo == e.requiredRepo &&
    a.destination == e.requiredLandingDest &&
    a.landedCommit == ev.landedRev &&
    a.baseTip == base.tip)

def edgeSatisfied (g : PlanGraph) (evidences : List LandingEvidence)
    (bases : List ResolvedBase) (e : LandingEdge) : Bool :=
  match findItem g.items e.dependent, findItem g.items e.predecessor with
  | some dep, some pred =>
      evidences.any (fun ev =>
        bases.any (fun base => baseSatisfiesEdge e dep pred ev base))
  | _, _ => false

def edgesFor (edges : List LandingEdge) (itemId : String) : List LandingEdge :=
  edges.filter (fun e => e.dependent == itemId)

def allPredecessorsSatisfied (g : PlanGraph) (evidences : List LandingEvidence)
    (bases : List ResolvedBase) (itemId : String) : Bool :=
  (edgesFor g.edges itemId).all (edgeSatisfied g evidences bases)

/-- Bind an order base to the exact task, independent of predecessor ancestry. -/
def baseMatchesItem (it : GovItem) (base : ResolvedBase) : Bool :=
  base.itemId == it.id &&
  base.itemKey == it.key &&
  base.operationId == it.operationId &&
  base.specSha256 == it.specSha256 &&
  base.repo == it.repo &&
  base.baseRef == it.requiredBaseRef &&
  !base.tip.isEmpty

def isItemReady (g : PlanGraph) (evidences : List LandingEvidence)
    (bases : List ResolvedBase) (terminalIds claimedIds : List String) (it : GovItem) : Bool :=
  graphValid g &&
  g.items.contains it &&
  !(terminalIds.contains it.id) &&
  !(claimedIds.contains it.id) &&
  allPredecessorsSatisfied g evidences bases it.id

def readyItems (g : PlanGraph) (evidences : List LandingEvidence)
    (bases : List ResolvedBase) (terminalIds claimedIds : List String) : List GovItem :=
  if graphValid g then
    g.items.filter (fun it =>
      !(terminalIds.contains it.id) &&
      !(claimedIds.contains it.id) &&
      allPredecessorsSatisfied g evidences bases it.id)
  else
    []

def itemBefore (a b : GovItem) : Bool :=
  a.priority < b.priority || (a.priority == b.priority && a.id <= b.id)

def pickBest : List GovItem → Option GovItem
  | [] => none
  | x :: xs =>
      some (xs.foldl (fun best cur => if itemBefore cur best then cur else best) x)

/-- No worker-count or price assumption: the caller supplies only an explicit permission set. -/
def chooseNextItem (g : PlanGraph) (evidences : List LandingEvidence)
    (bases : List ResolvedBase) (terminalIds claimedIds permittedIds : List String) : Option GovItem :=
  let candidates := (readyItems g evidences bases terminalIds claimedIds).filter
    (fun it => permittedIds.contains it.id)
  pickBest candidates

/-! ## Computed-cycle gate

The operational rule accepted by the kernel is `cycleId = none`.  The following proves
that every accepted graph passes that detector.  The model also contains concrete cycle
and acyclic witnesses; a separate structural completeness theorem for the detector is
called out as unproved in the step-1 handoff rather than implied by this definition. -/

theorem validateGraph_no_cycle_detected (g : PlanGraph) (h : validateGraph g = .ok ()) :
    cycleId g.items g.edges = none := by
  unfold validateGraph at h
  split at h
  · simp at h
  · cases hi : checkItemsGo [] [] [] g.items with
    | some err => simp [hi] at h
    | none =>
        cases he : checkEdges g.items g.edges with
        | some err => simp [hi, he] at h
        | none =>
            cases hc : cycleId g.items g.edges with
            | none => rfl
            | some cid => simp [hi, he, hc] at h

end GovernanceGraph
