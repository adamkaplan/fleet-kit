//! One newline-delimited JSON-RPC session. All transition decisions stay in Lean.
use fleet_command_core::json::Json;
use std::io::{BufRead, BufReader, Read, Write};
use std::process::{Child, Command, Stdio};
use std::sync::mpsc::{self, Receiver, Sender};
use std::time::Duration;

pub struct KernelClient {
    child: Child,
    requests: Sender<String>,
    replies: Receiver<Result<String, String>>,
    id: i64,
}

impl KernelClient {
    pub fn start(binary: &std::path::Path) -> Result<Self, String> {
        let mut child = Command::new(binary)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .map_err(|e| format!("{}: {e}", binary.display()))?;
        let mut input = child.stdin.take().expect("piped stdin");
        let mut output = BufReader::new(child.stdout.take().expect("piped stdout"));
        let (requests, rx) = mpsc::channel::<String>();
        let (tx, replies) = mpsc::channel();
        // Keep both pipe operations under the caller's deadline, including large writes.
        std::thread::spawn(move || {
            for line in rx {
                let mut exchange = || -> std::io::Result<String> {
                    writeln!(input, "{line}")?;
                    input.flush()?;
                    let mut reply = String::new();
                    output
                        .by_ref()
                        .take(16 * 1024 * 1024)
                        .read_line(&mut reply)?;
                    if !reply.ends_with('\n') {
                        return Err(std::io::Error::new(
                            std::io::ErrorKind::InvalidData,
                            "incomplete or oversized kernel reply",
                        ));
                    }
                    Ok(reply)
                };
                let result = exchange().map_err(|e| e.to_string());
                let failed = result.is_err();
                if tx.send(result).is_err() || failed {
                    break;
                }
            }
        });
        Ok(Self {
            child,
            requests,
            replies,
            id: 0,
        })
    }

    pub fn call(&mut self, method: &str, params: Json) -> Result<Json, String> {
        self.id += 1;
        let request = Json::obj(vec![
            ("jsonrpc", Json::str("2.0")),
            ("id", Json::Int(self.id)),
            ("method", Json::str(method)),
            ("params", params),
        ]);
        // The existing pretty printer escapes newlines inside string values.
        let line = request.to_string_sorted().replace('\n', "");
        self.requests.send(line).map_err(|_| "kernel pipe closed")?;
        let reply = self
            .replies
            .recv_timeout(Duration::from_secs(30))
            .map_err(|e| {
                let _ = self.child.kill();
                format!("{method}: {e}")
            })??;
        decode_reply(&reply, self.id)
    }

    pub fn step(&mut self, machine: &str, state: Json, action: Json) -> Result<Json, String> {
        self.call(
            "kernel.step",
            Json::obj(vec![
                ("machine", Json::str(machine)),
                ("state", state),
                ("action", action),
            ]),
        )
    }
}

impl Drop for KernelClient {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

fn decode_reply(line: &str, id: i64) -> Result<Json, String> {
    let reply = Json::parse(line)?;
    let fields = reply.as_obj().ok_or("expected kernel response object")?;
    for key in ["jsonrpc", "id", "result", "error"] {
        if fields.iter().filter(|(name, _)| name == key).count() > 1 {
            return Err(format!("duplicate response field: {key}"));
        }
    }
    if reply.get("jsonrpc").and_then(Json::as_str) != Some("2.0")
        || reply.get("id").and_then(Json::as_i64) != Some(id)
    {
        return Err("unexpected kernel response version or id".into());
    }
    match (reply.get("result"), reply.get("error")) {
        (Some(result), None) => Ok(result.clone()),
        (None, Some(error)) => Err(format!("kernel error: {}", error.to_string_sorted())),
        _ => Err("expected exactly one of result or error".into()),
    }
}

pub fn replay_file(path: &str) -> Result<Json, String> {
    let text = std::fs::read_to_string(path).map_err(|e| format!("{path}: {e}"))?;
    let doc = Json::parse(&text)?;
    let machine = doc
        .get("module")
        .and_then(Json::as_str)
        .ok_or("missing module")?;
    let vectors = doc
        .get("vectors")
        .and_then(Json::as_arr)
        .ok_or("missing vectors")?;
    let first = vectors.first().ok_or("empty vector set")?;
    let binary =
        std::env::var_os("FLEET_KERNEL_BIN").ok_or("set FLEET_KERNEL_BIN to fleet-kernel")?;
    let mut client = KernelClient::start(std::path::Path::new(&binary))?;
    let hello = client.call("kernel.hello", Json::obj(vec![]))?;
    if hello.get("kernel").and_then(Json::as_str) != Some("fleet-kernel")
        || !hello
            .get("machines")
            .and_then(Json::as_arr)
            .is_some_and(|names| names.contains(&Json::str(machine)))
    {
        return Err(format!("kernel does not advertise {machine}"));
    }
    let step = client.step(
        machine,
        first.get("initial").ok_or("missing initial")?.clone(),
        first.get("action").ok_or("missing action")?.clone(),
    )?;
    let expected = first.get("expected").ok_or("missing expected")?;
    if step.to_string_sorted() != expected.to_string_sorted() {
        return Err(format!(
            "{machine}: first step differs: {}",
            step.to_string_sorted()
        ));
    }
    let report = client.call(
        "kernel.replay",
        Json::obj(vec![
            ("machine", Json::str(machine)),
            ("vectors", Json::Arr(vectors.clone())),
        ]),
    )?;
    if client.call("kernel.shutdown", Json::obj(vec![]))? != Json::Null {
        return Err("unexpected shutdown response".into());
    }
    let count = Some(vectors.len() as i64);
    if report.get("total").and_then(Json::as_i64) != count
        || report.get("passed").and_then(Json::as_i64) != count
        || !report
            .get("failures")
            .and_then(Json::as_arr)
            .is_some_and(Vec::is_empty)
    {
        return Err(format!(
            "{machine}: replay failed: {}",
            report.to_string_sorted()
        ));
    }
    Ok(Json::obj(vec![
        ("hello", hello),
        ("machine", Json::str(machine)),
        ("step", step),
        ("replay", report),
    ]))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rejects_stale_and_ambiguous_responses() {
        let line = r#"{"jsonrpc":"2.0","id":1,"result":null}"#;
        assert_eq!(decode_reply(line, 1).unwrap(), Json::Null);
        assert!(decode_reply(line, 2).is_err());
        assert!(decode_reply(r#"{"jsonrpc":"2.0","id":1,"id":2,"result":null}"#, 1).is_err());
        assert!(decode_reply(r#"{"jsonrpc":"2.0","id":1,"result":null,"error":{}}"#, 1).is_err());
    }

    #[test]
    #[ignore = "requires FLEET_KERNEL_BIN built in the cloud"]
    fn native_dispatch_queue_parity() {
        replay_file(concat!(
            env!("CARGO_MANIFEST_DIR"),
            "/../../fsm/FleetCommandFsm/vectors/DispatchQueue.json"
        ))
        .unwrap();
    }
}
