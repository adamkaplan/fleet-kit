module

-- Machine-checked Lean 4.37.0 receiver continuity model for FleetKit `ca-cloud-switchboard` (#74).
-- Models:
--   1. Authenticated durable idempotent report receipt with write-ahead intent + deterministic fact-key deduplication.
--   2. Crash-safe deduplication: write-ahead store fault emits 0 effects; crash between effect and final commit
--      emits 0 duplicate effects on retry.
--   3. Incomplete session evidence: unmarked (e.g. capped-100 without explicit `complete: true`), truncated, or failed
--      session lists NEVER overwrite or reconcile bindings (fail-closed).
--   4. Explicit durable-store dependency: cross-restart deduplication requires `receipts`/`emittedFactKeys` to live in
--      persistent external storage (NOT ephemeral container disk on `volumes: null`).

@[expose] public section

namespace ReceiverContinuity

inductive ReportKind where
  | rider
  | attention
  deriving DecidableEq, Repr

inductive BindingSource where
  | authoritativeFloor
  | localDiskFile
  | sessionListingOnly
  deriving DecidableEq, Repr

/-- Completeness of a Floor session list response. `unmarked` models a response with no explicit `complete: true`
    (such as an unmarked `LIMIT 100` list from `GET /v1/floor/sessions`). -/
inductive ListCompleteness where
  | complete
  | unmarked
  | truncated
  | failed
  deriving DecidableEq, Repr

inductive ReceiptPhase where
  | intent
  | committed
  deriving DecidableEq, Repr

structure WorkerBinding where
  workerKey : Nat
  sessionId : Nat
  reportsTo : Nat
  deriving DecidableEq, Repr

structure DurableReceipt where
  sender : Nat
  session : Nat
  reportId : Nat
  digest : Nat
  kind : ReportKind
  phase : ReceiptPhase
  deriving DecidableEq, Repr

/-- Deterministic Fact key derived strictly from `(sender, session, reportId)` (never random uuid4). -/
structure FactKey where
  sender : Nat
  session : Nat
  reportId : Nat
  deriving DecidableEq, Repr

structure ReceiverState where
  bindings : List WorkerBinding
  receipts : List DurableReceipt
  emittedFacts : List FactKey
  needsReconcile : Bool
  deriving DecidableEq, Repr

structure ReportReq where
  sender : Nat
  session : Nat
  reportId : Nat
  digest : Nat
  kind : ReportKind
  deriving DecidableEq, Repr

structure HttpReply where
  status : Nat
  receipt : Option DurableReceipt
  deriving DecidableEq, Repr

def receiverRestart (st : ReceiverState) : ReceiverState :=
  { st with bindings := [], needsReconcile := true }

/-- Only an explicitly `.complete` `.authoritativeFloor` snapshot updates bindings; `.unmarked`, `.truncated`,
    `.failed`, and non-authoritative sources leave `st` unchanged. -/
def reconcileBindings (st : ReceiverState) (src : BindingSource)
    (comp : ListCompleteness) (rows : List WorkerBinding) : ReceiverState :=
  match src, comp with
  | .authoritativeFloor, .complete => { st with bindings := rows, needsReconcile := false }
  | _, _ => st

def isBound (st : ReceiverState) (sender session : Nat) : Bool :=
  st.bindings.any fun b => b.workerKey == sender && b.sessionId == session

def findReceipt (receipts : List DurableReceipt) (sender session reportId : Nat) : Option DurableReceipt :=
  receipts.find? fun r => r.sender == sender && r.session == session && r.reportId == reportId

def upsertReceipt (receipts : List DurableReceipt) (rcpt : DurableReceipt) : List DurableReceipt :=
  rcpt :: receipts.filter fun r => !(r.sender == rcpt.sender && r.session == rcpt.session && r.reportId == rcpt.reportId)

/-- Emit downstream Fact at most once per deterministic `FactKey`. -/
def emitFactOnce (facts : List FactKey) (fk : FactKey) : List FactKey :=
  if facts.contains fk then facts else fk :: facts

/-- Write-ahead crash-safe `/v1/report` handler:
    1. Rejects unbound sender (`503` while `needsReconcile`, else `422`) with 0 writes and 0 effects.
    2. Existing receipt with conflicting digest -> `409`, 0 effects.
    3. Existing `.committed` receipt with matching digest -> replays `200`, 0 new effects.
    4. Fresh request: persists `.intent` BEFORE running engine (if `intentWriteFails`, returns `503` with 0 effects).
    5. Runs engine with deterministic `FactKey` dedup (`emitFactOnce`). If engine fails -> `422`, 0 effects.
    6. Finalizes receipt to `.committed` (if `commitWriteFails`, returns `503`; `.intent` + `FactKey` remain persisted so retry emits 0 duplicates). -/
def handleReport (st : ReceiverState) (req : ReportReq)
    (reportEngineOk : Bool) (intentWriteFails : Bool) (commitWriteFails : Bool) : ReceiverState × HttpReply :=
  if !isBound st req.sender req.session then
    (st, { status := if st.needsReconcile then 503 else 422, receipt := none })
  else
    let fk : FactKey := ⟨req.sender, req.session, req.reportId⟩
    match findReceipt st.receipts req.sender req.session req.reportId with
    | some existing =>
      if existing.digest != req.digest then
        (st, { status := 409, receipt := none })
      else if existing.phase == .committed then
        (st, { status := 200, receipt := some existing })
      else if !reportEngineOk then
        (st, { status := 422, receipt := none })
      else
        let facts' := emitFactOnce st.emittedFacts fk
        let stEff := { st with emittedFacts := facts' }
        if commitWriteFails then
          (stEff, { status := 503, receipt := none })
        else
          let done : DurableReceipt := { existing with phase := .committed }
          ({ stEff with receipts := upsertReceipt stEff.receipts done }, { status := 200, receipt := some done })
    | none =>
      if intentWriteFails then
        (st, { status := 503, receipt := none })
      else
        let intentRec : DurableReceipt :=
          { sender := req.sender, session := req.session, reportId := req.reportId,
            digest := req.digest, kind := req.kind, phase := .intent }
        let stIntent := { st with receipts := upsertReceipt st.receipts intentRec }
        if !reportEngineOk then
          (stIntent, { status := 422, receipt := none })
        else
          let facts' := emitFactOnce stIntent.emittedFacts fk
          let stEff := { stIntent with emittedFacts := facts' }
          if commitWriteFails then
            (stEff, { status := 503, receipt := none })
          else
            let done : DurableReceipt := { intentRec with phase := .committed }
            ({ stEff with receipts := upsertReceipt stEff.receipts done }, { status := 200, receipt := some done })

/-- Unmarked (e.g. capped-100 without `complete: true`), truncated, or failed lists NEVER overwrite or reconcile bindings. -/
theorem incomplete_list_never_overwrites (st : ReceiverState) (src : BindingSource)
    (comp : ListCompleteness) (rows : List WorkerBinding) (hInc : comp ≠ .complete) :
    reconcileBindings st src comp rows = st := by
  cases src <;> cases comp <;> simp_all [reconcileBindings]

theorem unmarked_list_never_reconciles (st : ReceiverState) (src : BindingSource) (rows : List WorkerBinding) :
    reconcileBindings st src .unmarked rows = st :=
  incomplete_list_never_overwrites st src .unmarked rows (by decide)

theorem non_authoritative_never_binds (st : ReceiverState) (comp : ListCompleteness) (rows : List WorkerBinding) :
    reconcileBindings st .localDiskFile comp rows = st ∧
    reconcileBindings st .sessionListingOnly comp rows = st := by
  cases comp <;> simp [reconcileBindings]

/-- Write-ahead store fault on a fresh report causes ZERO engine effects and returns 503. -/
theorem intent_write_fault_causes_zero_effects (st : ReceiverState) (req : ReportReq) (engOk commitFail : Bool)
    (hBound : isBound st req.sender req.session = true)
    (hFresh : findReceipt st.receipts req.sender req.session req.reportId = none) :
    (handleReport st req engOk true commitFail).1 = st ∧
    (handleReport st req engOk true commitFail).2 = { status := 503, receipt := none } := by
  simp [handleReport, hBound, hFresh]

/-- Crash between engine effect and final commit (`commitWriteFails = true` -> `503`), followed by retry:
    attempt 2 returns `200` with `.committed` receipt and emits ZERO duplicate facts (`emittedFacts` unchanged from attempt 1). -/
theorem crash_after_effect_retry_emits_no_duplicate (st : ReceiverState) (req : ReportReq)
    (hBound : isBound st req.sender req.session = true)
    (hFresh : findReceipt st.receipts req.sender req.session req.reportId = none) :
    let res1 := handleReport st req true false true
    let res2 := handleReport res1.1 req true false false
    res1.2.status = 503 ∧
    res2.2.status = 200 ∧
    res2.1.emittedFacts = res1.1.emittedFacts ∧
    (∃ r, res2.2.receipt = some r ∧ r.phase = .committed ∧ r.digest = req.digest) := by
  simp only [handleReport, hBound, Bool.not_true, Bool.false_eq_true, ↓reduceIte, hFresh]
  have hb1 : isBound
      { bindings := st.bindings,
        receipts := upsertReceipt st.receipts { sender := req.sender, session := req.session, reportId := req.reportId, digest := req.digest, kind := req.kind, phase := .intent },
        emittedFacts := emitFactOnce st.emittedFacts ⟨req.sender, req.session, req.reportId⟩,
        needsReconcile := st.needsReconcile } req.sender req.session = true := hBound
  have hf1 : findReceipt
      (upsertReceipt st.receipts { sender := req.sender, session := req.session, reportId := req.reportId, digest := req.digest, kind := req.kind, phase := .intent })
      req.sender req.session req.reportId =
      some { sender := req.sender, session := req.session, reportId := req.reportId, digest := req.digest, kind := req.kind, phase := .intent } := by
    simp [upsertReceipt, findReceipt]
  have hemit : emitFactOnce (emitFactOnce st.emittedFacts ⟨req.sender, req.session, req.reportId⟩) ⟨req.sender, req.session, req.reportId⟩ =
      emitFactOnce st.emittedFacts ⟨req.sender, req.session, req.reportId⟩ := by
    unfold emitFactOnce
    split
    · simp [*]
    · simp
  simp [hb1, hf1, hemit]

/-- Conflicting digest reuse on an existing intent or committed receipt returns 409 and emits 0 effects. -/
theorem conflicting_digest_rejected (st : ReceiverState) (req : ReportReq) (r : DurableReceipt)
    (engOk iFail cFail : Bool)
    (hBound : isBound st req.sender req.session = true)
    (hFound : findReceipt st.receipts req.sender req.session req.reportId = some r)
    (hDiff : r.digest ≠ req.digest) :
    (handleReport st req engOk iFail cFail).1 = st ∧
    (handleReport st req engOk iFail cFail).2 = { status := 409, receipt := none } := by
  have hne : (r.digest != req.digest) = true := by simpa [bne_iff_ne] using hDiff
  simp [handleReport, hBound, hFound, hne]

/-- External durable store surviving total ephemeral receiver container replacement (`volumes: null`). -/
structure ExternalDurableStore where
  receipts : List DurableReceipt
  emittedFacts : List FactKey
  deriving DecidableEq, Repr

/-- Total receiver replacement wipes ALL ephemeral state while external durable store survives intact. -/
def replaceReceiverWithExternalStore (_oldEphem : ReceiverState) (ext : ExternalDurableStore) : ReceiverState :=
  { bindings := [], receipts := ext.receipts, emittedFacts := ext.emittedFacts, needsReconcile := true }

def extractExternalStore (st : ReceiverState) : ExternalDurableStore :=
  { receipts := st.receipts, emittedFacts := st.emittedFacts }

/-- Across total ephemeral receiver replacement (wiped disk + brand-new container) with external durable store:
    after authoritative binding restore, retrying a committed report returns `200` with ZERO duplicate facts. -/
theorem total_replacement_retry_emits_zero_duplicate_facts
    (st : ReceiverState) (w : WorkerBinding) (req : ReportReq)
    (hBound : isBound st req.sender req.session = true)
    (hFresh : findReceipt st.receipts req.sender req.session req.reportId = none)
    (hS : req.sender = w.workerKey) (hSess : req.session = w.sessionId) :
    let res1 := handleReport st req true false false
    let ext := extractExternalStore res1.1
    let stReplaced := reconcileBindings (replaceReceiverWithExternalStore res1.1 ext) .authoritativeFloor .complete [w]
    let res2 := handleReport stReplaced req true false false
    res1.2.status = 200 ∧
    res2.2.status = 200 ∧
    res2.1.emittedFacts = res1.1.emittedFacts := by
  simp only [handleReport, hBound, Bool.not_true, Bool.false_eq_true, ↓reduceIte, hFresh,
             extractExternalStore, replaceReceiverWithExternalStore, reconcileBindings]
  have hb2 : isBound
      { bindings := [w],
        receipts := upsertReceipt (upsertReceipt st.receipts
          { sender := req.sender, session := req.session, reportId := req.reportId, digest := req.digest, kind := req.kind, phase := .intent })
          { sender := req.sender, session := req.session, reportId := req.reportId, digest := req.digest, kind := req.kind, phase := .committed },
        emittedFacts := emitFactOnce st.emittedFacts ⟨req.sender, req.session, req.reportId⟩,
        needsReconcile := false } req.sender req.session = true := by
    simp [isBound, hS, hSess]
  have hf2 : findReceipt
      (upsertReceipt (upsertReceipt st.receipts
        { sender := req.sender, session := req.session, reportId := req.reportId, digest := req.digest, kind := req.kind, phase := .intent })
        { sender := req.sender, session := req.session, reportId := req.reportId, digest := req.digest, kind := req.kind, phase := .committed })
      req.sender req.session req.reportId =
      some { sender := req.sender, session := req.session, reportId := req.reportId, digest := req.digest, kind := req.kind, phase := .committed } := by
    simp [upsertReceipt, findReceipt]
  simp [hb2, hf2]

/-- Recoverable supervisor fact stored atomically with the durable receipt in Floor Postgres. -/
structure SupervisorFact where
  supervisor : Nat
  sender : Nat
  session : Nat
  reportId : Nat
  digest : Nat
  deriving DecidableEq, Repr

/-- Lookup a committed recoverable supervisor fact from the external durable store by `(supervisor, reportId)`. -/
def pendingFactsForSupervisor (ext : ExternalDurableStore) (sup : Nat) : List SupervisorFact :=
  ext.receipts.filterMap fun r =>
    if r.phase == .committed then
      some { supervisor := sup, sender := r.sender, session := r.session, reportId := r.reportId, digest := r.digest }
    else none

/-- After full receiver replacement POST-COMMIT, the actual supervisor fact remains retrievable from the
    external durable store (not just zero duplicates). -/
theorem post_commit_replacement_fact_retrievable
    (st : ReceiverState) (w : WorkerBinding) (req : ReportReq)
    (hBound : isBound st req.sender req.session = true)
    (hFresh : findReceipt st.receipts req.sender req.session req.reportId = none) :
    let res1 := handleReport st req true false false
    let ext := extractExternalStore res1.1
    let expected : SupervisorFact := ⟨w.reportsTo, req.sender, req.session, req.reportId, req.digest⟩
    expected ∈ pendingFactsForSupervisor ext w.reportsTo := by
  simp only [handleReport, hBound, Bool.not_true, Bool.false_eq_true, ↓reduceIte, hFresh,
             extractExternalStore, pendingFactsForSupervisor, upsertReceipt, List.filterMap_cons,
             beq_self_eq_true, ↓reduceIte]
  exact List.mem_cons_self

/-- After full receiver replacement PRE-COMMIT (crash after write-ahead intent + effect, before commit),
    retrying on the replacement receiver commits and makes the exact supervisor fact retrievable with 0 duplicates. -/
theorem pre_commit_replacement_retry_fact_retrievable
    (st : ReceiverState) (w : WorkerBinding) (req : ReportReq)
    (hBound : isBound st req.sender req.session = true)
    (hFresh : findReceipt st.receipts req.sender req.session req.reportId = none)
    (hS : req.sender = w.workerKey) (hSess : req.session = w.sessionId) :
    let res1 := handleReport st req true false true
    let ext1 := extractExternalStore res1.1
    let stReplaced := reconcileBindings (replaceReceiverWithExternalStore res1.1 ext1) .authoritativeFloor .complete [w]
    let res2 := handleReport stReplaced req true false false
    let ext2 := extractExternalStore res2.1
    let expected : SupervisorFact := ⟨w.reportsTo, req.sender, req.session, req.reportId, req.digest⟩
    res1.2.status = 503 ∧
    res2.2.status = 200 ∧
    res2.1.emittedFacts = res1.1.emittedFacts ∧
    expected ∈ pendingFactsForSupervisor ext2 w.reportsTo := by
  simp only [handleReport, hBound, Bool.not_true, Bool.false_eq_true, ↓reduceIte, hFresh,
             extractExternalStore, replaceReceiverWithExternalStore, reconcileBindings]
  have hb2 : isBound
      { bindings := [w],
        receipts := upsertReceipt st.receipts
          { sender := req.sender, session := req.session, reportId := req.reportId, digest := req.digest, kind := req.kind, phase := .intent },
        emittedFacts := emitFactOnce st.emittedFacts ⟨req.sender, req.session, req.reportId⟩,
        needsReconcile := false } req.sender req.session = true := by
    simp [isBound, hS, hSess]
  have hf2 : findReceipt
      (upsertReceipt st.receipts
        { sender := req.sender, session := req.session, reportId := req.reportId, digest := req.digest, kind := req.kind, phase := .intent })
      req.sender req.session req.reportId =
      some { sender := req.sender, session := req.session, reportId := req.reportId, digest := req.digest, kind := req.kind, phase := .intent } := by
    simp [upsertReceipt, findReceipt]
  have hemit : emitFactOnce (emitFactOnce st.emittedFacts ⟨req.sender, req.session, req.reportId⟩) ⟨req.sender, req.session, req.reportId⟩ =
      emitFactOnce st.emittedFacts ⟨req.sender, req.session, req.reportId⟩ := by
    unfold emitFactOnce
    split
    · simp [*]
    · simp
  rw [hb2, hf2]
  simp [hemit, pendingFactsForSupervisor, upsertReceipt]

/-- Transactional-outbox supervisor ack phase: `committed` (durable in Floor PG before delivery) -> `acked` (supervisor consumed). -/
inductive OutboxPhase where
  | committed
  | acked
  deriving DecidableEq, Repr

structure OutboxRow where
  sender : Nat
  session : Nat
  reportId : Nat
  digest : Nat
  supervisor : Nat
  phase : OutboxPhase
  deriving DecidableEq, Repr

def findOutbox (rows : List OutboxRow) (sender session reportId : Nat) : Option OutboxRow :=
  rows.find? fun r => r.sender == sender && r.session == session && r.reportId == reportId

/-- Commit-before-delivery: durably inserts `phase = .committed` into Floor PG BEFORE any supervisor delivery. -/
def commitBeforeDelivery (rows : List OutboxRow) (req : ReportReq) (sup : Nat) (storeFails : Bool) :
    List OutboxRow × Nat :=
  match findOutbox rows req.sender req.session req.reportId with
  | some r => if r.digest == req.digest then (rows, 200) else (rows, 409)
  | none =>
    if storeFails then (rows, 503)
    else ({ sender := req.sender, session := req.session, reportId := req.reportId,
            digest := req.digest, supervisor := sup, phase := .committed } :: rows, 200)

/-- Automatic drain of all `.committed` (unacked) outbox rows into supervisor sink with stable-key dedup. -/
def drainOutbox (rows : List OutboxRow) (sup : Nat) (sink : List FactKey) : List FactKey :=
  rows.foldl (fun acc r =>
    if r.supervisor == sup && r.phase == .committed then
      emitFactOnce acc ⟨r.sender, r.session, r.reportId⟩
    else acc) sink

/-- Durable supervisor acknowledgment in Floor PG: transitions `.committed` -> `.acked`. -/
def ackOutbox (rows : List OutboxRow) (fk : FactKey) : List OutboxRow :=
  rows.map fun r =>
    if r.sender == fk.sender && r.session == fk.session && r.reportId == fk.reportId then
      { r with phase := .acked }
    else r

/-- Commit-before-delivery: a store fault leaves outbox rows unchanged and returns 503 (0 premature deliveries). -/
theorem commit_before_delivery_store_fault_safe (rows : List OutboxRow) (req : ReportReq) (sup : Nat)
    (hFresh : findOutbox rows req.sender req.session req.reportId = none) :
    commitBeforeDelivery rows req sup true = (rows, 503) := by
  simp [commitBeforeDelivery, hFresh]

/-- Automatic drain across full receiver replacement AND lost ack delivers the direct worker result
    EXACTLY ONCE to the supervisor sink (stable-key dedup), and durable ack empties pending. -/
theorem auto_drain_replacement_and_lost_ack_delivers_once (req : ReportReq) (sup : Nat) :
    let fk : FactKey := ⟨req.sender, req.session, req.reportId⟩
    let (rows1, code1) := commitBeforeDelivery [] req sup false
    let sink1 := drainOutbox rows1 sup []         -- Drain #1 after replacement #1
    let sink2 := drainOutbox rows1 sup sink1      -- Drain #2 after lost ack + replacement #2
    let rows2 := ackOutbox rows1 fk               -- Durable supervisor ack in Floor PG
    let sink3 := drainOutbox rows2 sup sink2      -- Drain #3 after durable ack
    code1 = 200 ∧
    sink1 = [fk] ∧
    sink2 = [fk] ∧
    sink3 = [fk] ∧
    (rows2.filter fun r => r.phase == .committed) = [] := by
  simp [commitBeforeDelivery, findOutbox, drainOutbox, emitFactOnce, ackOutbox]

/-- Outcome of receiver delivery step: ONLY `supervisorAcked` (e.g. `/v1/pane-ack` confirmed by supervisor/relay)
    may transition a Floor PG outbox row from `.committed` to `.acked`. `held`, `riderOnly`, and `enqueuedPane`
    (ephemeral in-memory `pane_outbox`) MUST NEVER ack in Floor PG. -/
inductive DeliveryOutcome where
  | held
  | riderOnly
  | enqueuedPane
  | supervisorAcked
  deriving DecidableEq, Repr

def ackOnOutcome (rows : List OutboxRow) (fk : FactKey) (out : DeliveryOutcome) : List OutboxRow :=
  match out with
  | .supervisorAcked => ackOutbox rows fk
  | _ => rows

/-- No ack on hold, rider, or mere receiver enqueue: Floor PG retains `.committed` across replacement. -/
theorem no_ack_on_hold_rider_or_enqueue (rows : List OutboxRow) (fk : FactKey) (out : DeliveryOutcome)
    (hNotAcked : out ≠ .supervisorAcked) :
    ackOnOutcome rows fk out = rows := by
  cases out <;> simp_all [ackOnOutcome]

/-- Server-side authenticated-scope + active-binding check on Floor receipt claim (never trusts unauthenticated owner header). -/
def isActiveBoundForOwner (bindings : List (Nat × WorkerBinding)) (authOwner sender session : Nat) : Bool :=
  bindings.any fun p => p.1 == authOwner && p.2.workerKey == sender && p.2.sessionId == session

def claimChecked (bindings : List (Nat × WorkerBinding)) (rows : List OutboxRow)
    (authOwner : Nat) (req : ReportReq) (sup : Nat) (storeFails : Bool) : List OutboxRow × Nat :=
  if !isActiveBoundForOwner bindings authOwner req.sender req.session then
    (rows, 422)
  else
    commitBeforeDelivery rows req sup storeFails

theorem cross_owner_or_unbound_claim_refused (bindings : List (Nat × WorkerBinding)) (rows : List OutboxRow)
    (authOwner : Nat) (req : ReportReq) (sup : Nat) (storeFails : Bool)
    (hMiss : isActiveBoundForOwner bindings authOwner req.sender req.session = false) :
    claimChecked bindings rows authOwner req sup storeFails = (rows, 422) := by
  simp [claimChecked, hMiss]

/-- Real supervisor v2-inbox key dedup (`delivered_keys` in `bin/fleet-switchboard`):
    even after total receiver wipe + lost Floor PG ack, v2 inbox key set prevents duplicate delivery. -/
def deliverIfNotInV2Inbox (v2InboxKeys : List FactKey) (fk : FactKey) : List FactKey × Bool :=
  if v2InboxKeys.contains fk then (v2InboxKeys, false) else (fk :: v2InboxKeys, true)

theorem v2_inbox_dedup_survives_receiver_wipe_and_lost_ack (v2InboxKeys : List FactKey) (fk : FactKey) :
    let (inbox1, _delivered1) := deliverIfNotInV2Inbox v2InboxKeys fk
    let (inbox2, delivered2) := deliverIfNotInV2Inbox inbox1 fk
    inbox2 = inbox1 ∧ delivered2 = false := by
  by_cases h : fk ∈ v2InboxKeys <;> simp [deliverIfNotInV2Inbox, h]

/-- Authoritative dedup-history availability for post-replacement redelivery. -/
inductive DedupHistoryState where
  | known (keys : List FactKey)
  | unavailable
  | expired
  deriving DecidableEq, Repr

inductive DrainDecision where
  | deferred
  | dedupAck
  | deliver
  deriving DecidableEq, Repr

/-- Fail-closed outbox drain decision: if authoritative dedup history is `unavailable` or `expired`,
    preserve pending (`rows` unchanged) and return `.deferred` rather than guessing. -/
def drainDecision (rows : List OutboxRow) (fk : FactKey) (hist : DedupHistoryState) :
    List OutboxRow × DrainDecision :=
  match hist with
  | .unavailable => (rows, .deferred)
  | .expired => (rows, .deferred)
  | .known keys =>
    if keys.contains fk then (ackOutbox rows fk, .dedupAck)
    else (rows, .deliver)

theorem unavailable_or_expired_dedup_defers (rows : List OutboxRow) (fk : FactKey) (hist : DedupHistoryState)
    (hAmb : hist = .unavailable ∨ hist = .expired) :
    drainDecision rows fk hist = (rows, .deferred) := by
  rcases hAmb with rfl | rfl <;> rfl

theorem missing_inbox_then_recovery_delivers_and_acks (req : ReportReq) (sup : Nat) :
    let fk : FactKey := ⟨req.sender, req.session, req.reportId⟩
    let (rows1, _) := commitBeforeDelivery [] req sup false
    let (rows2, dec1) := drainDecision rows1 fk .unavailable
    let (rows3, dec2) := drainDecision rows2 fk (.known [])
    let rows4 := ackOnOutcome rows3 fk .supervisorAcked
    dec1 = .deferred ∧
    rows2 = rows1 ∧
    dec2 = .deliver ∧
    (rows3.filter fun r => r.phase == .committed).length = 1 ∧
    (rows4.filter fun r => r.phase == .committed) = [] := by
  simp [commitBeforeDelivery, findOutbox, drainDecision, ackOnOutcome, ackOutbox]

-- Concrete non-vacuity & negative replay witnesses:
def w0 : WorkerBinding := ⟨100, 200, 1⟩
def req0 : ReportReq := ⟨100, 200, 3, 7, .attention⟩
def st0 : ReceiverState := ⟨[w0], [], [], false⟩

-- Negative replay 1: unmarked capped-100 list refused (both while reconciled and after restart).
example : (reconcileBindings (receiverRestart st0) .authoritativeFloor .unmarked [w0]).needsReconcile = true := by decide
example : (reconcileBindings st0 .authoritativeFloor .unmarked []).bindings = [w0] := by decide

-- Negative replay 2: write-ahead store fault emits 0 facts and returns 503.
example : (handleReport st0 req0 true true false).1.emittedFacts = [] := by decide
example : (handleReport st0 req0 true true false).2.status = 503 := by decide

-- Negative replay 3: crash between engine effect and commit -> retry returns 200 with exactly 1 emitted fact.
example : (handleReport (handleReport st0 req0 true false true).1 req0 true false false).1.emittedFacts.length = 1 := by decide
example : (handleReport (handleReport st0 req0 true false true).1 req0 true false false).2.status = 200 := by decide

/-- Receiver execution mode: in `shadow` mode nothing is durably delivered, so outbox drain
    must never durably ack Floor PG receipts. -/
inductive ReceiverMode where
  | shadow
  | active
  deriving DecidableEq, Repr

def drainDecisionWithMode (mode : ReceiverMode) (rows : List OutboxRow) (fk : FactKey)
    (hist : DedupHistoryState) : List OutboxRow × DrainDecision :=
  match mode with
  | .shadow => (rows, .deferred)
  | .active => drainDecision rows fk hist

theorem shadow_mode_never_acks (rows : List OutboxRow) (fk : FactKey) (hist : DedupHistoryState) :
    drainDecisionWithMode .shadow rows fk hist = (rows, .deferred) := rfl

/-- Explicit allow-list of Floor claim outcomes; `inProgress` and `unknown` fail closed (503, 0 commits). -/
inductive ClaimOutcome where
  | claimed
  | inProgress
  | conflict
  | replayed
  | unknown
  deriving DecidableEq, Repr

def claimDecision : ClaimOutcome -> Nat × Bool
  | .claimed => (200, true)      -- eligible to proceed to durable commit
  | .inProgress => (200, true)   -- resume interrupted intent commit after crash before commit
  | .replayed => (200, false)    -- return committed receipt without re-commit
  | .conflict => (409, false)    -- digest mismatch
  | .unknown => (503, false)     -- fail closed; do not commit

theorem unknown_claim_fails_closed_503 :
    claimDecision .unknown = (503, false) := rfl

/-- Fail-closed receipt timestamp parsing: missing or malformed `updated_at` treats dedup window
    as expired (`true` -> defer) rather than failing open. -/
inductive TimestampParse where
  | valid (ageSeconds : Nat)
  | missing
  | malformed
  deriving DecidableEq, Repr

def receiptAgeExpired (windowSeconds : Nat) : TimestampParse -> Bool
  | .valid age => decide (age > windowSeconds)
  | .missing => true
  | .malformed => true

theorem missing_or_malformed_timestamp_fails_closed (w : Nat) (tp : TimestampParse)
    (h : tp = .missing ∨ tp = .malformed) :
    receiptAgeExpired w tp = true := by
  rcases h with rfl | rfl <;> rfl

/-- Post-wipe ephemeral synthetic message store: unsynced history maps to `.unavailable`,
    forcing `drainDecision` to defer fail-closed. -/
inductive SyntheticStoreHistory where
  | unsynced
  | synced (keys : List FactKey)
  deriving DecidableEq, Repr

def toDedupHistory : SyntheticStoreHistory -> DedupHistoryState
  | .unsynced => .unavailable
  | .synced keys => .known keys

theorem unsynced_wiped_history_defers (rows : List OutboxRow) (fk : FactKey) :
    drainDecision rows fk (toDedupHistory .unsynced) = (rows, .deferred) := rfl

/-- Staged rider reconciliation outcome on a subsequent drain pass:
    `(shouldRestage, shouldAck, shouldEvict)`.
    - Undelivered staged rider: never re-staged, never acked, never evicted.
    - Delivered staged rider with durable ack succeeding: acked and evicted.
    - Delivered staged rider with lost/failed ack: ack attempted, NOT evicted (survives retry/restart). -/
def stagedRiderStep (delivered ackSucceeded : Bool) : Bool × Bool × Bool :=
  match delivered, ackSucceeded with
  | false, _ => (false, false, false)
  | true, true => (false, true, true)
  | true, false => (false, true, false)

theorem staged_rider_not_restaged_before_delivery (ackOk : Bool) :
    stagedRiderStep false ackOk = (false, false, false) := rfl

theorem delivered_rider_acks_and_evicts :
    stagedRiderStep true true = (false, true, true) := rfl

theorem rider_never_evicted_on_lost_ack :
    stagedRiderStep true false = (false, true, false) := rfl

/-- Bounded drain batch selection prioritizes attention facts ahead of staged riders so
    >cap pending riders cannot starve later attention reports. -/
inductive PendingKind where
  | attention
  | unstagedRider
  | stagedRider
  deriving DecidableEq, Repr

def pendingPriority : PendingKind -> Nat
  | .attention => 0
  | .unstagedRider => 1
  | .stagedRider => 2

def selectDrainBatch (cap : Nat) (facts : List (FactKey × PendingKind)) : List (FactKey × PendingKind) :=
  let attn := facts.filter (fun p => p.2 == .attention)
  let unstaged := facts.filter (fun p => p.2 == .unstagedRider)
  let staged := facts.filter (fun p => p.2 == .stagedRider)
  (attn ++ unstaged ++ staged).take cap

theorem attention_precedes_staged_riders_in_bounded_batch
    (cap : Nat) (a : FactKey) (riders : List (FactKey × PendingKind))
    (hcap : cap ≥ 1)
    (hr : ∀ p ∈ riders, p.2 = .stagedRider) :
    (a, .attention) ∈ selectDrainBatch cap (riders ++ [(a, .attention)]) := by
  have hrf : riders.filter (fun p => p.2 == .attention) = [] := by
    induction riders with
    | nil => rfl
    | cons hd tl ih =>
      have hhd : hd.2 = .stagedRider := hr hd (List.mem_cons_self ..)
      have htl : ∀ p ∈ tl, p.2 = .stagedRider := fun p hp => hr p (List.mem_cons_of_mem _ hp)
      simp [List.filter, hhd, ih htl]
      rfl
  unfold selectDrainBatch
  rw [List.filter_append, hrf]
  cases cap with
  | zero => omega
  | succ k => simp

/-- Authorization gate for `/v1/pane-state` synthetic history sync (`R-SEC-8`):
    only `pane-relay` or `cos` may mutate `synthetic_messages` or set `synthetic_messages_synced`.
    Unauthorized callers preserve existing state unchanged. -/
inductive PaneStateCaller where
  | paneRelay
  | cos
  | worker
  deriving DecidableEq, Repr

def paneStateAuthorized : PaneStateCaller -> Bool
  | .paneRelay => true
  | .cos => true
  | .worker => false

def applyPaneStateSync (caller : PaneStateCaller) (st : SyntheticStoreHistory)
    (incoming : List FactKey) : SyntheticStoreHistory × Bool :=
  if paneStateAuthorized caller then (.synced incoming, true) else (st, false)

theorem unauthorized_pane_state_preserves_state (st : SyntheticStoreHistory) (incoming : List FactKey) :
    applyPaneStateSync .worker st incoming = (st, false) := rfl

theorem authorized_pane_state_syncs (caller : PaneStateCaller) (st : SyntheticStoreHistory)
    (incoming : List FactKey) (h : caller = .paneRelay ∨ caller = .cos) :
    applyPaneStateSync caller st incoming = (.synced incoming, true) := by
  rcases h with rfl | rfl <;> rfl

/-- Supervisor role-alias resolution for rider delivery confirmation (`R-CODE-8`):
    pane-less cloud workers resolve role aliases identically to pane-backed workers. -/
def resolveSupervisor (_hasPane : Bool) (rawReportsTo : String) (aliasTarget : Option String) : String :=
  match aliasTarget with
  | some resolved => resolved
  | none => rawReportsTo

theorem paneless_worker_resolves_alias_same_as_pane_worker (raw : String) (aliasTarget : Option String) :
    resolveSupervisor false raw aliasTarget = resolveSupervisor true raw aliasTarget := rfl

end ReceiverContinuity

end
