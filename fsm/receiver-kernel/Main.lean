import Lean.Data.Json
import ReceiverKernel

/-! Native newline-delimited JSON-RPC 2.0 server for `fleet-receiver-kernel`.
    Protocol-compatible with `fleetkit/core/kernel_client.py` (`KernelClient`):
      - `kernel.hello`
      - `kernel.shutdown`
      - `receiver.drain_route`
      - `receiver.entry_policy`
    Also supports `--version` and `--replay <vectors.json>`. -/

open Lean ReceiverKernel

private def okResp (id : Json) (r : Json) : Json :=
  Json.mkObj [("jsonrpc", Json.str "2.0"), ("id", id), ("result", r)]

private def errResp (id : Json) (code : Int) (msg : String) (data : Option String := none) : Json :=
  let base : List (String × Json) := [("code", Json.num code), ("message", Json.str msg)]
  let e := match data with
    | some d => Json.mkObj (base ++ [("data", Json.str d)])
    | none => Json.mkObj base
  Json.mkObj [("jsonrpc", Json.str "2.0"), ("id", id), ("error", e)]

private def helloJson : Json :=
  Json.mkObj [
    ("kernel", Json.str "fleet-receiver-kernel"),
    ("version", Json.str "0.1.0"),
    ("lean", Json.str Lean.versionString),
    ("methods", Json.arr #[Json.str "receiver.drain_route", Json.str "receiver.entry_policy"])
  ]

private def handleDrainRoute (p : Json) : Except String Json := do
  let status ← p.getObjValAs? String "lookup_status"
  let activeSid := (p.getObjValAs? String "active_session").toOption.getD ""
  let activeSup := (p.getObjValAs? String "active_supervisor").toOption.getD ""
  let receiptSid ← p.getObjValAs? String "receipt_session"
  let receiptSup ← p.getObjValAs? String "receipt_supervisor"
  let lookup : LookupStatus ← match status with
    | "found" => pure (.found activeSid activeSup)
    | "absent" => pure .absent
    | "unavailable" => pure .unavailable
    | other => throw s!"invalid lookup_status: {other}"
  let act := decideDrainRoute { lookup, receiptSession := receiptSid, receiptSupervisor := receiptSup }
  let (actStr, supStr) := match act with
    | .deferUnavailable => ("defer_unavailable", "")
    | .refuseInvalidSupervisor => ("refuse_invalid_supervisor", "")
    | .deliverViaActive s => ("deliver_via_active", s)
    | .deliverInMemory s => ("deliver_in_memory", s)
  pure (Json.mkObj [
    ("action", Json.str actStr),
    ("supervisor", Json.str supStr),
    ("synthesize_disk_registration", Json.bool (synthesizesDiskRegistration act))
  ])

private def handleEntryPolicy (p : Json) : Except String Json := do
  let uid ← p.getObjValAs? Nat "uid"
  let codeParentIsDir ← p.getObjValAs? Bool "code_parent_is_dir"
  let codeParentUid ← p.getObjValAs? Nat "code_parent_uid"
  let codeParentWritable ← p.getObjValAs? Bool "code_parent_writable"
  let codeDirIsDir ← p.getObjValAs? Bool "code_dir_is_dir"
  let codeDirUid ← p.getObjValAs? Nat "code_dir_uid"
  let codeDirWritable ← p.getObjValAs? Bool "code_dir_writable"
  let pinnedSha ← p.getObjValAs? String "pinned_sha"
  let authSecretPresent ← p.getObjValAs? Bool "auth_secret_present"
  let authSecretRaw := (p.getObjValAs? String "auth_secret_raw").toOption.getD ""
  let dec := decideEntryPolicy {
    uid, codeParentIsDir, codeParentUid, codeParentWritable,
    codeDirIsDir, codeDirUid, codeDirWritable,
    pinnedSha, authSecretPresent, authSecretRaw
  }
  match dec with
  | .allow sec =>
      pure (Json.mkObj [("allow", Json.bool true), ("secret", Json.str sec), ("reason", Json.str "")])
  | .refuse why =>
      pure (Json.mkObj [("allow", Json.bool false), ("secret", Json.str ""), ("reason", Json.str why)])

private def dispatchMethod (method : String) (params : Json) : Except String Json :=
  if method == "receiver.drain_route" then handleDrainRoute params
  else if method == "receiver.entry_policy" then handleEntryPolicy params
  else throw s!"unknown method: {method}"

private def handleLine (line : String) : Json × Bool :=
  match Json.parse line with
  | .error _ => (errResp Json.null (-32700) "Parse error", false)
  | .ok req =>
      let id := (req.getObjVal? "id").toOption.getD Json.null
      let ver := (req.getObjVal? "jsonrpc").toOption.bind (fun j => j.getStr?.toOption)
      let meth := (req.getObjVal? "method").toOption.bind (fun j => j.getStr?.toOption)
      match ver, meth with
      | some "2.0", some method =>
          let params := (req.getObjVal? "params").toOption.getD (Json.mkObj [])
          if method == "kernel.hello" then (okResp id helloJson, false)
          else if method == "kernel.shutdown" then (okResp id Json.null, true)
          else if method == "receiver.drain_route" then
            match handleDrainRoute params with
            | .ok r => (okResp id r, false)
            | .error e => (errResp id (-32602) "Invalid params" (some e), false)
          else if method == "receiver.entry_policy" then
            match handleEntryPolicy params with
            | .ok r => (okResp id r, false)
            | .error e => (errResp id (-32602) "Invalid params" (some e), false)
          else (errResp id (-32601) "Method not found" (some method), false)
      | _, _ => (errResp id (-32600) "Invalid Request", false)

private def replayFile (path : String) : IO UInt32 := do
  let raw ← IO.FS.readFile path
  match Json.parse raw with
  | .error e => IO.eprintln s!"parse error: {e}"; return 2
  | .ok doc =>
      match doc.getObjVal? "vectors" with
      | .ok (.arr vs) =>
          let mut passed : Nat := 0
          let mut failures : Array Json := #[]
          for v in vs do
            let id := (v.getObjValAs? String "id").toOption.getD "unknown"
            let method := (v.getObjValAs? String "method").toOption.getD ""
            let params := (v.getObjVal? "params").toOption.getD (Json.mkObj [])
            let expected := (v.getObjVal? "expected").toOption.getD Json.null
            match dispatchMethod method params with
            | .ok got =>
                if got.compress == expected.compress then
                  passed := passed + 1
                else
                  failures := failures.push (Json.mkObj [("id", Json.str id), ("got", got), ("expected", expected)])
            | .error e =>
                failures := failures.push (Json.mkObj [("id", Json.str id), ("error", Json.str e)])
          let summary := Json.mkObj [
            ("total", Json.num vs.size),
            ("passed", Json.num passed),
            ("failures", Json.arr failures)
          ]
          IO.println summary.compress
          return (if failures.size == 0 then 0 else 1)
      | _ => IO.eprintln "vectors must be an array"; return 2

partial def serve (stdin : IO.FS.Stream) (stdout : IO.FS.Stream) : IO Unit := do
  let line ← stdin.getLine
  if line.isEmpty then return
  let t := line.trimAscii.toString
  if t.isEmpty then
    serve stdin stdout
  else
    let (resp, stop) := handleLine t
    stdout.putStrLn resp.compress
    stdout.flush
    if stop then return
    serve stdin stdout

def main (args : List String) : IO UInt32 := do
  match args with
  | ["--version"] => IO.println helloJson.compress; return 0
  | ["--replay", path] => replayFile path
  | [] => serve (← IO.getStdin) (← IO.getStdout); return 0
  | _ => IO.eprintln "usage: fleet-receiver-kernel [--version | --replay <vectors.json>]"; return 2
