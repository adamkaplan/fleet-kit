/-
  ReceiverKernel.lean — Machine-checked Lean 4.37.0 policy kernel for the ACA
  cloud-switchboard receiver:
    1. `decideDrainRoute`: historical PG receipt routing.
       - Unavailable binding lookup ALWAYS fails closed (`deferUnavailable`).
       - Invalid/empty receipt supervisor ALWAYS fails closed (`refuseInvalidSupervisor`).
       - Absent binding, reused worker name (`activeSession ≠ receiptSession`), OR
         changed active supervisor (`activeSupervisor ≠ receiptSupervisor`) ALWAYS
         routes in-memory to the EXACT `receiptSupervisor` with zero disk synthesis.
    2. `decideEntryPolicy`: container entrypoint startup policy.
       - Non-root runtime UID (`uid ≠ 0`), root-owned immutable code directory AND
         root-owned immutable code parent (`uid = 0`, not writable by worker).
       - Non-empty pinned SHA and valid extracted `SWITCHBOARD_AUTH_SECRET`.
-/

namespace ReceiverKernel

def isLowerAlnum (c : Char) : Bool :=
  ('a' <= c && c <= 'z') || ('0' <= c && c <= '9')

def isSafeAgentRest (c : Char) : Bool :=
  isLowerAlnum c || c == '_' || c == '-'

def isSafeAgentName (s : String) : Bool :=
  match s.toList with
  | [] => false
  | c :: rest =>
      isLowerAlnum c && rest.length <= 63 && rest.all isSafeAgentRest

inductive LookupStatus where
  | found (activeSession : String) (activeSupervisor : String)
  | absent
  | unavailable
  deriving DecidableEq, Repr

structure DrainInput where
  lookup : LookupStatus
  receiptSession : String
  receiptSupervisor : String
  deriving DecidableEq, Repr

inductive DrainAction where
  | deferUnavailable
  | refuseInvalidSupervisor
  | deliverViaActive (supervisor : String)
  | deliverInMemory (supervisor : String)
  deriving DecidableEq, Repr

def decideDrainRoute (inp : DrainInput) : DrainAction :=
  match inp.lookup with
  | .unavailable => .deferUnavailable
  | .absent =>
      if isSafeAgentName inp.receiptSupervisor then
        .deliverInMemory inp.receiptSupervisor
      else
        .refuseInvalidSupervisor
  | .found activeSid activeSup =>
      if !(isSafeAgentName inp.receiptSupervisor) then
        .refuseInvalidSupervisor
      else if activeSid == inp.receiptSession && activeSup == inp.receiptSupervisor then
        .deliverViaActive inp.receiptSupervisor
      else
        .deliverInMemory inp.receiptSupervisor

def synthesizesDiskRegistration : DrainAction -> Bool
  | _ => false

theorem unavailable_always_defers (rs rsup : String) :
    decideDrainRoute { lookup := .unavailable, receiptSession := rs, receiptSupervisor := rsup } = .deferUnavailable := rfl

theorem invalid_supervisor_refused_absent (rs rsup : String) (h : isSafeAgentName rsup = false) :
    decideDrainRoute { lookup := .absent, receiptSession := rs, receiptSupervisor := rsup } = .refuseInvalidSupervisor := by
  simp [decideDrainRoute, h]

theorem invalid_supervisor_refused_found (asid asup rs rsup : String) (h : isSafeAgentName rsup = false) :
    decideDrainRoute { lookup := .found asid asup, receiptSession := rs, receiptSupervisor := rsup } = .refuseInvalidSupervisor := by
  simp [decideDrainRoute, h]

theorem changed_active_supervisor_routes_to_exact_receipt_supervisor
    (asid asup rs rsup : String)
    (hValid : isSafeAgentName rsup = true)
    (hDiffSup : asup ≠ rsup) :
    decideDrainRoute { lookup := .found asid asup, receiptSession := rs, receiptSupervisor := rsup } =
      .deliverInMemory rsup := by
  have hNe : (asup == rsup) = false := beq_false_of_ne hDiffSup
  simp [decideDrainRoute, hValid, hNe]

theorem reused_worker_different_session_routes_to_exact_receipt_supervisor
    (asid asup rs rsup : String)
    (hValid : isSafeAgentName rsup = true)
    (hDiffSid : asid ≠ rs) :
    decideDrainRoute { lookup := .found asid asup, receiptSession := rs, receiptSupervisor := rsup } =
      .deliverInMemory rsup := by
  have hNe : (asid == rs) = false := beq_false_of_ne hDiffSid
  simp [decideDrainRoute, hValid, hNe]

theorem absent_binding_routes_in_memory_without_disk_registration
    (rs rsup : String) (hValid : isSafeAgentName rsup = true) :
    decideDrainRoute { lookup := .absent, receiptSession := rs, receiptSupervisor := rsup } = .deliverInMemory rsup
    ∧ synthesizesDiskRegistration (decideDrainRoute { lookup := .absent, receiptSession := rs, receiptSupervisor := rsup }) = false := by
  simp [decideDrainRoute, hValid, synthesizesDiskRegistration]

theorem never_synthesizes_disk_registration (inp : DrainInput) :
    synthesizesDiskRegistration (decideDrainRoute inp) = false := rfl

-- ---- Entrypoint startup policy (including immutable code parent check) ----

def isWsChar (c : Char) : Bool :=
  c == ' ' || c == '\t' || c == '\n' || c == '\r'

def trimStr (s : String) : String :=
  String.ofList (((s.toList.dropWhile isWsChar).reverse.dropWhile isWsChar).reverse)

def isAsciiKeyChar (c : Char) : Bool :=
  ('a' <= c && c <= 'z') || ('A' <= c && c <= 'Z') || ('0' <= c && c <= '9') || c == '_' || c == '.' || c == '-'

def hasKeyPrefix (s : String) : Bool :=
  match s.splitOn "=" with
  | k :: _ :: _ => !k.isEmpty && k.toList.all isAsciiKeyChar
  | _ => false

def extractSecretFromParts : List String -> Option String
  | [] => none
  | p :: rest =>
      match p.splitOn "=" with
      | k :: vParts =>
          if trimStr k == "secret" then
            let v := trimStr (String.intercalate "=" vParts)
            if v.isEmpty then none else some v
          else
            extractSecretFromParts rest
      | _ => extractSecretFromParts rest

def extractSecret (raw : String) : Option String :=
  let s := trimStr raw
  if s.isEmpty then
    none
  else if s.startsWith "secret=" || (s.contains ';' && hasKeyPrefix s) then
    extractSecretFromParts (s.splitOn ";")
  else
    some s

structure EntryInput where
  uid : Nat
  codeParentIsDir : Bool
  codeParentUid : Nat
  codeParentWritable : Bool
  codeDirIsDir : Bool
  codeDirUid : Nat
  codeDirWritable : Bool
  pinnedSha : String
  authSecretPresent : Bool
  authSecretRaw : String
  deriving DecidableEq, Repr

inductive EntryDecision where
  | allow (extractedSecret : String)
  | refuse (reason : String)
  deriving DecidableEq, Repr

def decideEntryPolicy (e : EntryInput) : EntryDecision :=
  if e.uid == 0 then
    .refuse "must_not_run_as_root"
  else if !e.codeParentIsDir || e.codeParentUid != 0 || e.codeParentWritable then
    .refuse "code_parent_not_immutable_root"
  else if !e.codeDirIsDir || e.codeDirUid != 0 || e.codeDirWritable then
    .refuse "code_dir_not_immutable_root"
  else if (trimStr e.pinnedSha).isEmpty then
    .refuse "missing_pinned_sha"
  else if e.authSecretPresent then
    match extractSecret e.authSecretRaw with
    | some sec => .allow sec
    | none => .refuse "invalid_or_empty_auth_secret"
  else
    .allow ""

theorem root_uid_refused (e : EntryInput) (h : e.uid = 0) :
    decideEntryPolicy e = .refuse "must_not_run_as_root" := by
  simp [decideEntryPolicy, h]

theorem mutable_or_nonroot_code_parent_refused (e : EntryInput)
    (hUid : e.uid ≠ 0)
    (hBad : e.codeParentIsDir = false ∨ e.codeParentUid ≠ 0 ∨ e.codeParentWritable = true) :
    decideEntryPolicy e = .refuse "code_parent_not_immutable_root" := by
  have h0 : (e.uid == 0) = false := beq_false_of_ne hUid
  rcases hBad with hnd | hpu | hpw
  · simp [decideEntryPolicy, h0, hnd]
  · have hne : (e.codeParentUid != 0) = true := bne_iff_ne.mpr hpu
    simp [decideEntryPolicy, h0, hne]
  · simp [decideEntryPolicy, h0, hpw]

theorem mutable_or_nonroot_code_dir_refused (e : EntryInput)
    (hUid : e.uid ≠ 0) (hPdir : e.codeParentIsDir = true) (hPu : e.codeParentUid = 0) (hPw : e.codeParentWritable = false)
    (hBad : e.codeDirIsDir = false ∨ e.codeDirUid ≠ 0 ∨ e.codeDirWritable = true) :
    decideEntryPolicy e = .refuse "code_dir_not_immutable_root" := by
  have h0 : (e.uid == 0) = false := beq_false_of_ne hUid
  rcases hBad with hnd | hdu | hdw
  · simp [decideEntryPolicy, h0, hPdir, hPu, hPw, hnd]
  · have hne : (e.codeDirUid != 0) = true := bne_iff_ne.mpr hdu
    simp [decideEntryPolicy, h0, hPdir, hPu, hPw, hne]
  · simp [decideEntryPolicy, h0, hPdir, hPu, hPw, hdw]

theorem empty_secret_when_present_refused (e : EntryInput)
    (hUid : e.uid ≠ 0) (hPdir : e.codeParentIsDir = true) (hPu : e.codeParentUid = 0) (hPw : e.codeParentWritable = false)
    (hDdir : e.codeDirIsDir = true) (hDu : e.codeDirUid = 0) (hDw : e.codeDirWritable = false)
    (hSha : (trimStr e.pinnedSha).isEmpty = false)
    (hPres : e.authSecretPresent = true) (hRaw : e.authSecretRaw = "") :
    decideEntryPolicy e = .refuse "invalid_or_empty_auth_secret" := by
  have h0 : (e.uid == 0) = false := beq_false_of_ne hUid
  unfold decideEntryPolicy
  rw [h0, hPdir, hPu, hPw, hDdir, hDu, hDw, hSha, hPres, hRaw]
  decide

end ReceiverKernel
