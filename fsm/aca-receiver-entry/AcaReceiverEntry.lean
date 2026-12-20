module

-- Lean 4.36.0 startup contract for the ACA switchboard receiver container entrypoint.
-- Models:
--   1. SWITCHBOARD_AUTH_SECRET extraction (semicolon-delimited `secret=<val>` or bare secret; empty fails closed).
--   2. Lowercase HTTP/2 header canonicalization for X-Switchboard-Auth / Report-Id / Report-Digest.
--   3. Non-clobbering bootstrap of config.json (opencode_executable / opencode) from OPENCODE_EXECUTABLE.
--   4. Fail-closed image build gate (non-empty GIT_COMMIT and non-root UID).

@[expose] public section

namespace AcaReceiverEntry

inductive SecretInput where
  | empty
  | bare (val : Nat)
  | delimited (hasSecret : Bool) (val : Option Nat)
  deriving DecidableEq, Repr

def extractSecret : SecretInput → Option Nat
  | .empty => none
  | .bare v => some v
  | .delimited true (some v) => some v
  | .delimited _ _ => none

inductive HeaderName where
  | authLower | authCanon
  | reportIdLower | reportIdCanon
  | reportDigestLower | reportDigestCanon
  | other (id : Nat)
  deriving DecidableEq, Repr

def canonicalHeader : HeaderName → HeaderName
  | .authLower => .authCanon
  | .reportIdLower => .reportIdCanon
  | .reportDigestLower => .reportDigestCanon
  | h => h

structure Header where
  name : HeaderName
  val : Nat
  deriving DecidableEq, Repr

def canonicalizeHeaders (hs : List Header) : List Header :=
  hs.map fun h => { h with name := canonicalHeader h.name }

def lookupHeader (hs : List Header) (k : HeaderName) : Option Nat :=
  (hs.find? fun h => h.name == k).map (·.val)

structure Config where
  opencodeExecutable : Option Nat
  opencode : Option Nat
  deriving DecidableEq, Repr

def mergeConfig (cfg : Config) (envBin : Option Nat) : Config :=
  match envBin with
  | none => cfg
  | some b =>
      { opencodeExecutable := cfg.opencodeExecutable.or (some b)
      , opencode := cfg.opencode.or (some b) }

def buildGate (gitCommitPresent : Bool) (uid : Nat) : Bool :=
  gitCommitPresent && uid != 0

theorem extract_secret_delimited_eq (v : Nat) :
    extractSecret (.delimited true (some v)) = some v := rfl

theorem extract_secret_bare_eq (v : Nat) :
    extractSecret (.bare v) = some v := rfl

theorem extract_secret_empty_none :
    extractSecret .empty = none := rfl

theorem extract_secret_delimited_missing_none :
    extractSecret (.delimited true none) = none := rfl

theorem canonicalize_lowercase_auth_found (v : Nat) (rest : List Header) :
    lookupHeader (canonicalizeHeaders ({ name := .authLower, val := v } :: rest)) .authCanon = some v := rfl

theorem canonicalize_lowercase_report_id_found (v : Nat) (rest : List Header) :
    lookupHeader (canonicalizeHeaders ({ name := .reportIdLower, val := v } :: rest)) .reportIdCanon = some v := rfl

theorem canonicalize_lowercase_report_digest_found (v : Nat) (rest : List Header) :
    lookupHeader (canonicalizeHeaders ({ name := .reportDigestLower, val := v } :: rest)) .reportDigestCanon = some v := rfl

theorem merge_config_non_clobbering (a b c : Nat) :
    mergeConfig { opencodeExecutable := some a, opencode := some b } (some c) =
      { opencodeExecutable := some a, opencode := some b } := rfl

theorem merge_config_seeds_missing (c : Nat) :
    mergeConfig { opencodeExecutable := none, opencode := none } (some c) =
      { opencodeExecutable := some c, opencode := some c } := rfl

theorem build_gate_rejects_root (commitOk : Bool) :
    buildGate commitOk 0 = false := by
  cases commitOk <;> rfl

theorem build_gate_rejects_missing_commit (uid : Nat) :
    buildGate false uid = false := rfl

-- Non-vacuity witnesses
example : extractSecret (.delimited true (some 42)) = some 42 := by decide
example : lookupHeader (canonicalizeHeaders [{ name := .authLower, val := 7 }]) .authCanon = some 7 := by decide
example : mergeConfig { opencodeExecutable := none, opencode := some 1 } (some 2) =
    { opencodeExecutable := some 2, opencode := some 1 } := by decide
example : buildGate true 10001 = true := by decide

end AcaReceiverEntry
end
