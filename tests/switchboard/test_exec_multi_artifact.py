"""Failing-first tests for Decision B (#2589): multi-artifact receipt fetching, per-artifact checksum
verification, damaged-artifact isolation, omitted too-large candidate bundles, and requester wakes
naming all saved files and the commit SHA.
"""
from __future__ import annotations

import hashlib
import http.server
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import threading
import urllib.parse
from pathlib import Path
from unittest import mock

TESTS_SWITCHBOARD_DIR = Path(__file__).resolve().parent
REPO = TESTS_SWITCHBOARD_DIR.parents[1]
if str(TESTS_SWITCHBOARD_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_SWITCHBOARD_DIR))
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from support.core import Base

from fleetkit.exec_client import (
    ExecQueueBlobTransport,
    compute_result_id,
    validate_result_receipt,
    work_artifact_blob_path,
)
from fleetkit.exec_client.lifecycle import (
    MAX_BUNDLE_ARTIFACT_BYTES,
    fetch_and_save_all_receipt_artifacts,
    format_exec_result_wake,
)

VECTOR_PATH = REPO / "tests" / "fixtures" / "workspec_multi_artifact_vector.json"
FAKE_EXEC_KERNEL = REPO / "tests" / "fixtures" / "fake_generic_exec_kernel.py"
REAL_EXEC_KERNEL = REPO / "fsm" / "generic-exec-kernel" / ".lake" / "build" / "bin" / "fleet-generic-exec-kernel"


def _exec_kernel_bin() -> str:
    env_bin = os.environ.get("FLEET_EXEC_KERNEL_BIN")
    if env_bin and os.path.isfile(env_bin) and os.access(env_bin, os.X_OK):
        return env_bin
    if REAL_EXEC_KERNEL.is_file() and os.access(str(REAL_EXEC_KERNEL), os.X_OK):
        return str(REAL_EXEC_KERNEL)
    return str(FAKE_EXEC_KERNEL)


def _load_cf():
    cf_loader = importlib.machinery.SourceFileLoader("cloud_floor_multi_art_test", str(REPO / "bin/cloud_floor.py"))
    cf = importlib.util.module_from_spec(importlib.util.spec_from_loader("cloud_floor_multi_art_test", cf_loader))
    cf_loader.exec_module(cf)
    return cf


class _MockArtifactBlobServer:
    """Real loopback HTTP server serving Azure Blob artifacts & queue/receipt blobs."""

    def __init__(self):
        self.artifact_blobs: dict[str, bytes] = {}
        self.blobs: dict[str, bytes] = {}
        self.artifact_gets: list[str] = []
        self.fail_path_transient: set[str] = set()

        parent = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                parts = urllib.parse.urlsplit(self.path)
                if parts.path.startswith("/floor-artifacts/"):
                    key = parts.path[len("/floor-artifacts/"):]
                    parent.artifact_gets.append(key)
                    if key in parent.fail_path_transient:
                        self.send_response(503)
                        self.end_headers()
                        return
                    if key not in parent.artifact_blobs:
                        self.send_response(404)
                        self.end_headers()
                        return
                    raw = parent.artifact_blobs[key]
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return
                if parts.path == "/floor-f1-fleet":
                    qs = urllib.parse.parse_qs(parts.query)
                    prefix = (qs.get("prefix") or [""])[0]
                    names = sorted(k for k in parent.blobs if k.startswith(prefix))
                    items = "".join(f"<Blob><Name>{n}</Name></Blob>" for n in names)
                    xml = f'<?xml version="1.0"?><EnumerationResults><Blobs>{items}</Blobs><NextMarker/></EnumerationResults>'.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/xml")
                    self.send_header("Content-Length", str(len(xml)))
                    self.end_headers()
                    self.wfile.write(xml)
                    return
                if parts.path.startswith("/floor-f1-fleet/"):
                    key = parts.path[len("/floor-f1-fleet/"):]
                    if key not in parent.blobs:
                        self.send_response(404)
                        self.end_headers()
                        return
                    raw = parent.blobs[key]
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return
                self.send_response(404)
                self.end_headers()

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0") or "0")
                if length > 0:
                    self.rfile.read(length)
                self.send_response(201)
                self.end_headers()
                self.wfile.write(b"<QueueMessagesList/>")

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def queue_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/q-floor"

    @property
    def blob_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/floor-f1-fleet"

    @property
    def artifacts_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/floor-artifacts"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class TestExecMultiArtifact(Base):
    def setUp(self):
        super().setUp()
        self._env_patch = mock.patch.dict(os.environ, {"FLEET_EXEC_KERNEL_BIN": _exec_kernel_bin()})
        self._env_patch.start()
        self.addCleanup(self._env_patch.stop)
        self.srv = _MockArtifactBlobServer()
        self.addCleanup(self.srv.close)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.vec = json.loads(VECTOR_PATH.read_text(encoding="utf-8"))

    def _transport(self) -> ExecQueueBlobTransport:
        return ExecQueueBlobTransport(
            queue_url=self.srv.queue_url,
            blob_url=self.srv.blob_url,
            artifacts_blob_url=self.srv.artifacts_url,
            azure_token_provider=lambda: "SYNTH_TOKEN",
            max_retries=0,
        )

    def _receipt(self, artifacts: list[dict], *, resolved_rev: str = "") -> dict:
        wid = self.vec["work_id"]
        ev_sha = "a" * 64
        return {
            "schema": "workspec.result.v1",
            "result_id": compute_result_id(wid, 1, "done", ev_sha),
            "work_id": wid,
            "operation_id": "op_multi_1",
            "idempotency_key": "idem_multi_1",
            "origin": "direct",
            "owner": "owner-1",
            "parent_work_id": "",
            "supervisor_id": "sup-laptop-main",
            "supervisor_generation": 1,
            "seq": 1,
            "terminal_state": "done",
            "consumed": True,
            "client_label": "coder",
            "resolved_rev": resolved_rev,
            "proof": {"requirement": "turn_evidence", "satisfied": True, "evidence_sha256": ev_sha, "landed_sha": ""},
            "artifacts": artifacts,
            "error_code": "",
            "summary": "Implemented change and verified tests.",
        }

    @staticmethod
    def _git(repo: Path, *args: str) -> str:
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
        return subprocess.run(
            ["git", "-C", str(repo), *args],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
            env=env,
        ).stdout.strip()

    def _real_bundle_result(self, root: Path, *, two_refs: bool = False, head_ref: bool = False) -> tuple[Path, bytes, dict]:
        source = root / "source"
        source.mkdir()
        self._git(source, "init", "-q", "-b", "main")
        self._git(source, "remote", "add", "origin", "https://github.com/acme-org/widget-service.git")
        (source / "one.txt").write_text("base\n", encoding="utf-8")
        self._git(source, "add", "one.txt")
        self._git(source, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-q", "-m", "base")
        base_sha = self._git(source, "rev-parse", "HEAD")
        self._git(source, "switch", "-q", "-c", "bundle-head")
        (source / "two.txt").write_text("bundle\n", encoding="utf-8")
        self._git(source, "add", "two.txt")
        self._git(source, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-q", "-m", "bundle")
        head_sha = self._git(source, "rev-parse", "HEAD")
        bundle_path = root / "candidate.bundle"
        if two_refs:
            self._git(source, "branch", "second-head", head_sha)
            self._git(source, "bundle", "create", str(bundle_path), "bundle-head", "second-head")
        else:
            bundle_revision = f"{base_sha}..HEAD" if head_ref else f"{base_sha}..bundle-head"
            self._git(source, "bundle", "create", str(bundle_path), bundle_revision)
        raw = bundle_path.read_bytes()
        artifact = {
            "path": "candidate.bundle",
            "kind": "git_bundle",
            "sha256": hashlib.sha256(raw).hexdigest(),
            "bytes": len(raw),
            "base_sha": base_sha,
            "head_sha": head_sha,
        }
        return source, raw, artifact

    def _delivered_bundle_state(self, root: Path, raw: bytes, artifact: dict, **entry_overrides) -> Path:
        state = root / "state"
        results = state / "exec-results"
        results.mkdir(parents=True)
        saved = results / "res_1234567890abcdef_candidate.bundle"
        saved.write_bytes(raw)
        saved.chmod(0o600)
        work_id = self.vec["work_id"]
        result_id = "res_1234567890abcdef"
        manifest, truncated = _load_cf()._result_artifact_manifest([dict(artifact)])
        entry = {
            "disposition": "accepted",
            "notice_sent": True,
            "work_id": work_id,
            "worker": "bundle-worker",
            "client_label": "bundle-coder",
            "repo": "acme-org/widget-service",
            "seq": 1,
            "status": "done",
            "proof_requirement": "turn_evidence",
            "proof_satisfied": True,
            "artifact_paths": [str(saved)],
            "artifact_manifest": manifest,
            "artifact_manifest_truncated": truncated,
            "checks": "not_run",
            "push": "not_performed",
        }
        entry.update(entry_overrides)
        (state / "exec-delivered-results.json").write_text(
            json.dumps({"schema": "fleetkit.exec_delivered_results.v1", "delivered": {result_id: entry}}, sort_keys=True),
            encoding="utf-8",
        )
        return state

    def test_1_shared_vector_fetches_all_artifacts_and_names_files_and_commit(self):
        self.assertEqual(MAX_BUNDLE_ARTIFACT_BYTES, self.vec["bundle_max_bytes"])
        wid = self.vec["work_id"]
        cb = self.vec["candidate_bundle"]
        rm = self.vec["report_md"]
        self.assertEqual(work_artifact_blob_path(wid, cb["artifact"]["path"], cb["artifact"]["sha256"]), cb["expected_blob_path"])
        self.assertEqual(work_artifact_blob_path(wid, rm["artifact"]["path"], rm["artifact"]["sha256"]), rm["expected_blob_path"])

        self.srv.artifact_blobs[cb["expected_blob_path"]] = cb["content_utf8"].encode("utf-8")
        self.srv.artifact_blobs[rm["expected_blob_path"]] = rm["content_utf8"].encode("utf-8")

        rcpt = validate_result_receipt(self._receipt([cb["artifact"], rm["artifact"]], resolved_rev=cb["artifact"]["head_sha"]))
        res = fetch_and_save_all_receipt_artifacts(
            transport=self._transport(),
            rcpt=rcpt,
            dest_dir=Path(self.tmp.name) / "arts",
        )
        self.assertEqual(len(res["fetched"]), 2)
        self.assertEqual(res["damaged"], [])
        self.assertEqual(res["pending"], [])
        self.assertEqual(res["omitted"], [])

        saved_paths = [item["saved_path"] for item in res["fetched"]]
        self.assertEqual(Path(saved_paths[0]).read_bytes(), cb["content_utf8"].encode("utf-8"))
        self.assertEqual(Path(saved_paths[1]).read_bytes(), rm["content_utf8"].encode("utf-8"))
        for sp in saved_paths:
            self.assertEqual(os.stat(sp).st_mode & 0o777, 0o600)

        wake = format_exec_result_wake(
            rcpt,
            artifact_paths=saved_paths,
            commit_sha=cb["artifact"]["head_sha"],
            base_sha=cb["artifact"]["base_sha"],
        )
        self.assertIn(saved_paths[0], wake)
        self.assertIn(saved_paths[1], wake)
        self.assertIn(cb["artifact"]["head_sha"], wake)
        self.assertIn(cb["artifact"]["base_sha"], wake)

    def test_2_one_damaged_artifact_reported_and_does_not_hide_others(self):
        cb = self.vec["candidate_bundle"]
        rm = self.vec["report_md"]
        # Corrupt candidate.bundle bytes on server; report.md remains valid!
        self.srv.artifact_blobs[cb["expected_blob_path"]] = b"CORRUPTED_BUNDLE"
        self.srv.artifact_blobs[rm["expected_blob_path"]] = rm["content_utf8"].encode("utf-8")

        rcpt = validate_result_receipt(self._receipt([cb["artifact"], rm["artifact"]], resolved_rev=cb["artifact"]["head_sha"]))
        res = fetch_and_save_all_receipt_artifacts(
            transport=self._transport(),
            rcpt=rcpt,
            dest_dir=Path(self.tmp.name) / "arts_dmg",
        )
        self.assertEqual(len(res["fetched"]), 1)
        self.assertEqual(res["fetched"][0]["artifact_path"], "report.md")
        self.assertEqual(len(res["damaged"]), 1)
        self.assertEqual(res["damaged"][0]["artifact_path"], "candidate.bundle")
        self.assertEqual(res["damaged"][0]["error"], "invalid_brief_digest")

        wake = format_exec_result_wake(
            rcpt,
            artifact_paths=[x["saved_path"] for x in res["fetched"]],
            damaged_artifacts=res["damaged"],
            commit_sha=cb["artifact"]["head_sha"],
        )
        self.assertIn(res["fetched"][0]["saved_path"], wake)
        self.assertIn("candidate.bundle", wake)
        self.assertIn("invalid_brief_digest", wake)

    def test_3_omitted_too_large_bundle_reported_without_http_get_and_other_artifact_fetched(self):
        tl = self.vec["too_large_bundle"]["artifact"]
        rm = self.vec["report_md"]
        self.srv.artifact_blobs[rm["expected_blob_path"]] = rm["content_utf8"].encode("utf-8")

        rcpt = validate_result_receipt(self._receipt([tl, rm["artifact"]], resolved_rev=tl["head_sha"]))
        res = fetch_and_save_all_receipt_artifacts(
            transport=self._transport(),
            rcpt=rcpt,
            dest_dir=Path(self.tmp.name) / "arts_omit",
        )
        # Omitted bundle must NOT be fetched over HTTP; report.md still fetched!
        self.assertEqual(len(res["fetched"]), 1)
        self.assertEqual(res["fetched"][0]["artifact_path"], "report.md")
        self.assertEqual(len(res["omitted"]), 1)
        self.assertEqual(res["omitted"][0]["reason"], "candidate_bundle_too_large")
        self.assertEqual(self.srv.artifact_gets, [rm["expected_blob_path"]])

        wake = format_exec_result_wake(
            rcpt,
            artifact_paths=[x["saved_path"] for x in res["fetched"]],
            omitted_artifacts=res["omitted"],
            commit_sha=tl["head_sha"],
            base_sha=tl["base_sha"],
        )
        self.assertIn("candidate.bundle", wake)
        self.assertIn("candidate_bundle_too_large", wake)
        self.assertIn(res["fetched"][0]["saved_path"], wake)

    def test_4_materializes_delivered_bundle_without_touching_the_source_worktree(self):
        cf = _load_cf()
        root = Path(self.tmp.name) / "bundle_happy"
        root.mkdir()
        source, raw, artifact = self._real_bundle_result(root, head_ref=True)
        (source / "dirty.txt").write_text("leave me", encoding="utf-8")
        before_status = self._git(source, "status", "--porcelain")
        state = self._delivered_bundle_state(root, raw, artifact)
        out_dir = root / "isolated-checkout"

        result = cf.materialize_delivered_bundle(
            state_dir=state,
            selector="bundle-worker",
            expected_base_sha=artifact["base_sha"],
            branch="fleet/bundle-1",
            out_dir=out_dir,
            source_repo=source,
        )

        self.assertEqual(result["work_id"], self.vec["work_id"])
        self.assertEqual(result["base_sha"], artifact["base_sha"])
        self.assertEqual(result["head_sha"], artifact["head_sha"])
        self.assertEqual(result["branch"], "fleet/bundle-1")
        self.assertEqual(result["delivery"], "candidate_bundle_verified")
        self.assertEqual(result["proof_requirement"], "turn_evidence")
        self.assertEqual(result["checks"], "not_run")
        self.assertEqual(result["push"], "not_performed")
        wake = format_exec_result_wake(
            self._receipt([artifact], resolved_rev=artifact["head_sha"]),
            {"worker": "bundle-worker", "exec_role": "bundle-coder"},
            artifact_paths=[str(state / "exec-results" / "res_1234567890abcdef_candidate.bundle")],
        )
        self.assertIn("bundle delivered and checksum verified; checks not run; no push performed", wake)
        self.assertEqual(self._git(out_dir, "rev-parse", "HEAD"), artifact["head_sha"])
        self.assertEqual(self._git(out_dir, "branch", "--show-current"), "fleet/bundle-1")
        self.assertEqual(self._git(out_dir, "merge-base", "--is-ancestor", artifact["base_sha"], artifact["head_sha"]), "")
        self.assertEqual(self._git(source, "status", "--porcelain"), before_status)
        self.assertTrue((source / "dirty.txt").is_file())
        self.assertNotIn("https://", json.dumps(result))
        self.assertNotIn("?", json.dumps(result))

    def test_5_materialization_refuses_bad_proof_branch_ref_size_or_hash(self):
        cf = _load_cf()
        cases = ("wrong_proof", "existing_branch", "two_refs", "wrong_base", "wrong_hash")
        for case in cases:
            with self.subTest(case=case):
                root = Path(self.tmp.name) / ("bundle_bad_" + case)
                root.mkdir()
                source, raw, artifact = self._real_bundle_result(root, two_refs=(case == "two_refs"))
                entry_overrides = {}
                expected_base = artifact["base_sha"]
                branch = "fleet/bundle-1"
                fetched = raw
                if case == "wrong_proof":
                    entry_overrides["proof_requirement"] = "landed_commit"
                elif case == "existing_branch":
                    branch = self._git(source, "branch", "--show-current")
                elif case == "wrong_base":
                    expected_base = "f" * 40
                elif case == "wrong_hash":
                    fetched = raw + b"corrupt"
                state = self._delivered_bundle_state(root, raw, artifact, **entry_overrides)
                if case == "wrong_hash":
                    saved = Path(json.loads((state / "exec-delivered-results.json").read_text())["delivered"][[*json.loads((state / "exec-delivered-results.json").read_text())["delivered"]][0]]["artifact_paths"][0])
                    saved.write_bytes(raw + b"corrupt")

                class RawTransport:
                    def fetch_work_artifact(self, **_kwargs):
                        return fetched

                with self.assertRaises(cf.FloorBundleError):
                    cf.materialize_delivered_bundle(
                        state_dir=state,
                        selector="bundle-worker",
                        expected_base_sha=expected_base,
                        branch=branch,
                        out_dir=root / ("out_" + case),
                        source_repo=source,
                        transport=RawTransport(),
                    )
                self.assertFalse((root / ("out_" + case)).exists())

    def test_6_materialization_refetches_after_saved_file_expiry_without_signed_url(self):
        cf = _load_cf()
        root = Path(self.tmp.name) / "bundle_refetch"
        root.mkdir()
        source, raw, artifact = self._real_bundle_result(root)
        state = self._delivered_bundle_state(root, raw, artifact)
        delivered_path = state / "exec-delivered-results.json"
        doc = json.loads(delivered_path.read_text(encoding="utf-8"))
        entry = next(iter(doc["delivered"].values()))
        for path in entry["artifact_paths"]:
            Path(path).unlink()
        entry["delivered_at"] = 0
        entry["artifact_manifest"][0]["blob_ref"] = "https://signed.example.invalid/secret?sig=never-print"
        delivered_path.write_text(json.dumps(doc, sort_keys=True), encoding="utf-8")
        calls = []

        class ExistingTransport:
            def fetch_work_artifact(self, **kwargs):
                calls.append(dict(kwargs))
                return raw

        result = cf.materialize_delivered_bundle(
            state_dir=state,
            selector=self.vec["work_id"],
            expected_base_sha=artifact["base_sha"],
            branch="fleet/refetched",
            out_dir=root / "out_refetch",
            source_repo=source,
            transport=ExistingTransport(),
        )

        self.assertEqual(result["head_sha"], artifact["head_sha"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["artifact_path"], "candidate.bundle")
        self.assertNotIn("url", calls[0])
        self.assertNotIn("blob_ref", calls[0])

    def test_7_supervisor_runner_delivers_all_artifacts_and_retries_only_pending(self):
        cf = _load_cf()
        def _read_records_bounded(sdir):
            cdir = Path(str(sdir)) / "cloud"
            recs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(cdir.glob("*.json"))] if cdir.is_dir() else []
            return {"records": recs}
        cf.D = {"parse_bounded": json.loads, "read_records_bounded": _read_records_bounded, "H": {"COS_AGENT": "chief-of-staff"}}
        cb = self.vec["candidate_bundle"]
        rm = self.vec["report_md"]
        self.srv.artifact_blobs[cb["expected_blob_path"]] = cb["content_utf8"].encode("utf-8")
        self.srv.artifact_blobs[rm["expected_blob_path"]] = rm["content_utf8"].encode("utf-8")
        # Make candidate.bundle fail transiently (503) on tick 1; report.md succeeds on tick 1!
        self.srv.fail_path_transient.add(cb["expected_blob_path"])

        # Receipt resolved_rev is base_sha (!= head_sha): wake MUST prefer git_bundle.head_sha!
        rcpt = self._receipt([cb["artifact"], rm["artifact"]], resolved_rev=cb["artifact"]["base_sha"])
        from fleetkit.exec_client.codec import blob_receipt_path
        self.srv.blobs[blob_receipt_path("sup-laptop-main", 1)] = json.dumps(rcpt).encode("utf-8")

        state_dir = Path(self.tmp.name) / "sb_state"
        (state_dir / "cloud").mkdir(parents=True, exist_ok=True)
        (state_dir / "cloud" / "coder-1.json").write_text(json.dumps({
            "worker": "coder-1",
            "backend": "floor",
            "exec_transport": "queue",
            "work_id": "",
            "exec_idempotency_key": "idem_multi_1",
            "reports_to": "req-lane",
            "repo": "acme-org/widget-service",
        }) + "\n", encoding="utf-8")

        sent = []

        class FakeEng:
            audit = None
            def send(self, sender, to, text, **kw):
                sent.append((to, text))
                return {"sent": True}

        env = {
            "CW_FLOOR_EXEC_QUEUE": "1",
            "CW_FLOOR_QUEUE_URL": self.srv.queue_url,
            "CW_FLOOR_BLOB_URL": self.srv.blob_url,
            "CW_FLOOR_ARTIFACTS_BLOB_URL": self.srv.artifacts_url,
            "CW_FLOOR_EXEC_OWNER": "owner-1",
            "CW_FLOOR_EXEC_SUPERVISOR_ID": "sup-laptop-main",
            "FLEET_EXEC_KERNEL_BIN": _exec_kernel_bin(),
        }
        runner = cf.ExecSupervisorRunner(str(state_dir), env=env)
        with mock.patch("fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider", return_value=lambda: "SYNTH_TOKEN"):
            t1 = runner.tick(engine=FakeEng(), env=env)
        # #587: candidate.bundle failed transiently (503) -> ACK held, 0 notices sent yet, report.md already saved locally!
        self.assertEqual(t1["delivered"], 0)
        self.assertEqual(len(sent), 0)
        # Pending artifacts file should contain ONLY candidate.bundle (not already-fetched report.md).
        pdoc = json.loads((state_dir / "exec-pending-artifacts.json").read_text(encoding="utf-8"))
        pent = pdoc["pending"][rcpt["result_id"]]
        self.assertTrue(pent.get("ack_held"))
        self.assertEqual([a["path"] for a in pent["pending_artifacts"]], ["candidate.bundle"])
        self.assertEqual(len(pent["saved_paths"]), 1)

        # Tick 2: transient 503 clears -> retries ONLY candidate.bundle, saves it, sends 1 single notice with BOTH files & queues ACK!
        self.srv.fail_path_transient.clear()
        pent["next_retry_at"] = 0
        (state_dir / "exec-pending-artifacts.json").write_text(json.dumps(pdoc), encoding="utf-8")
        with mock.patch("fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider", return_value=lambda: "SYNTH_TOKEN"):
            t2 = runner.tick(engine=FakeEng(), env=env)
        self.assertEqual(t2["delivered"], 1)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][0], "req-lane")
        self.assertIn("report.md", sent[0][1])
        self.assertIn("candidate.bundle", sent[0][1])
        self.assertIn(f"commit={cb['artifact']['head_sha']}", sent[0][1])
        self.assertIn(f"base={cb['artifact']['base_sha']}", sent[0][1])
        delivered = json.loads((state_dir / "exec-delivered-results.json").read_text(encoding="utf-8"))
        journal_entry = delivered["delivered"][rcpt["result_id"]]
        self.assertEqual(journal_entry["client_label"], "coder")
        self.assertEqual(journal_entry["repo"], "acme-org/widget-service")
        self.assertEqual(journal_entry["proof_requirement"], "turn_evidence")
        self.assertEqual(
            journal_entry["artifact_manifest"],
            [
                {
                    "path": a["path"],
                    "kind": str(a.get("kind") or ""),
                    "sha256": a["sha256"],
                    "bytes": a["bytes"],
                    "base_sha": str(a.get("base_sha") or ""),
                    "head_sha": str(a.get("head_sha") or ""),
                }
                for a in (cb["artifact"], rm["artifact"])
            ],
        )
        self.assertNotIn("signed", json.dumps(journal_entry["artifact_manifest"]).lower())


if __name__ == "__main__":
    unittest.main()
