"""Failing-first tests for Decision B (#2589): multi-artifact receipt fetching, per-artifact checksum
verification, damaged-artifact isolation, omitted too-large candidate bundles, and requester wakes
naming all saved files and the commit SHA.
"""
from __future__ import annotations

import ast
import copy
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
import time
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

TESTS_SWITCHBOARD_DIR = Path(__file__).resolve().parent
REPO = TESTS_SWITCHBOARD_DIR.parents[1]
if str(TESTS_SWITCHBOARD_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_SWITCHBOARD_DIR))
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from support.core import Base, sb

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
from fleetkit.exec_client.trusted_land import (
    CANDIDATE_IDENTITY_FIELDS,
    LAND_DESTINATION,
    MAX_NORMALIZED_LAND_INPUT_BYTES,
    LandReceiptPending,
    LandReceiptRefusal,
    TrustedLandRequest,
    call_trusted_land_receiver,
    derive_trusted_land_candidate_identity,
    normalize_trusted_land_request,
    verify_trusted_land_receipt,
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


def _load_cloud_worker():
    loader = importlib.machinery.SourceFileLoader("cloud_worker_multi_art_test", str(REPO / "bin/cloud_worker.py"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("cloud_worker_multi_art_test", loader))
    loader.exec_module(module)
    return module


_REAL_CLOUD_WORKER = _load_cloud_worker()
_REAL_CLOUD_WORKER.H.update(vars(sb))


def _load_cf():
    cf_loader = importlib.machinery.SourceFileLoader("cloud_floor_multi_art_test", str(REPO / "bin/cloud_floor.py"))
    cf = importlib.util.module_from_spec(importlib.util.spec_from_loader("cloud_floor_multi_art_test", cf_loader))
    cf_loader.exec_module(cf)
    return cf


def _record_test_dependencies(deps):
    """Install the complete real cloud-record writer dependency table for a test seam."""
    deps = dict(deps)
    deps.update({
        "valid_name": _REAL_CLOUD_WORKER.valid_name,
        "record_lock": _REAL_CLOUD_WORKER.record_lock,
        "save_record": _REAL_CLOUD_WORKER.save_record,
        "remove_record": _REAL_CLOUD_WORKER.remove_record,
        "RECORD_MAX": _REAL_CLOUD_WORKER.RECORD_MAX,
        "CloudError": _REAL_CLOUD_WORKER.CloudError,
    })
    return deps


class _MockArtifactBlobServer:
    """Real loopback HTTP server serving Azure Blob artifacts & queue/receipt blobs."""

    def __init__(self):
        self.artifact_blobs: dict[str, bytes] = {}
        self.blobs: dict[str, bytes] = {}
        self.artifact_gets: list[str] = []
        self.fail_path_transient: set[str] = set()
        self.queue_posts: list[bytes] = []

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
                    parent.queue_posts.append(self.rfile.read(length))
                else:
                    parent.queue_posts.append(b"")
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
    def test_0_record_writer_test_dependencies_cover_production_call_graph(self):
        """A future writer dependency must not reappear as an incomplete test seam."""
        roots = (
            "_merge_cloud_record", "_remove_exact_cloud_record",
            "_atomic_update_cloud_record", "_merge_cloud_record_owned_fields",
            "_mark_objective_check_acknowledged", "_close_cloud_record_from_result",
        )
        tree = ast.parse((REPO / "bin/cloud_floor.py").read_text(encoding="utf-8"))
        functions = {
            node.name: node for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        dependencies = set()
        visited = set()

        def collect(name):
            if name in visited or name not in functions:
                return
            visited.add(name)
            node = functions[name]
            for item in ast.walk(node):
                if isinstance(item, ast.Call) and isinstance(item.func, ast.Name):
                    collect(item.func.id)
                if (
                    isinstance(item, ast.Subscript)
                    and isinstance(item.value, ast.Name)
                    and item.value.id == "D"
                    and isinstance(item.slice, ast.Constant)
                    and isinstance(item.slice.value, str)
                ):
                    dependencies.add(item.slice.value)

        for root in roots:
            collect(root)
        deps = _record_test_dependencies({"parse_bounded": json.loads, "H": {"COS_AGENT": "chief-of-staff"}})
        missing = dependencies - deps.keys()
        self.assertFalse(missing, "incomplete writer dependency seam: %s" % sorted(missing))
        self.assertTrue(all(callable(deps[name]) for name in dependencies if name not in ("H", "RECORD_MAX")))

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
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env.update(GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        return subprocess.run(
            ["git", "-C", str(repo), *args],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
            env=env,
        ).stdout.strip()

    def _real_bundle_result(
        self,
        root: Path,
        *,
        two_refs: bool = False,
        head_ref: bool = False,
        unrelated_head: bool = False,
    ) -> tuple[Path, bytes, dict]:
        source = root / "source"
        source.mkdir()
        self._git(source, "init", "-q", "-b", "main")
        self._git(source, "remote", "add", "origin", "https://github.com/acme-org/widget-service.git")
        (source / "one.txt").write_text("base\n", encoding="utf-8")
        self._git(source, "add", "one.txt")
        self._git(source, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-q", "-m", "base")
        base_sha = self._git(source, "rev-parse", "HEAD")
        if unrelated_head:
            self._git(source, "switch", "-q", "--orphan", "bundle-head")
        else:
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
            bundle_revision = f"{base_sha}..HEAD" if (head_ref or unrelated_head) else f"{base_sha}..bundle-head"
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
        work_id = self.vec["work_id"]
        result_id = compute_result_id(work_id, 1, "done", "a" * 64)
        saved = results / (result_id + "_candidate.bundle")
        saved.write_bytes(raw)
        saved.chmod(0o600)
        manifest, truncated = _load_cf()._result_artifact_manifest([dict(artifact)])
        entry = {
            "disposition": "accepted",
            "notice_sent": True,
            "work_id": work_id,
            "worker": "bundle-worker",
            "client_label": "approval-17.v2",
            "exec_role": "bundle-coder",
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

    def test_3b_wake_claims_bundle_delivery_only_for_exact_saved_candidate_and_bundle_role(self):
        artifact = dict(self.vec["candidate_bundle"]["artifact"], omitted=True, omitted_reason="candidate_bundle_too_large")
        rcpt = self._receipt([artifact])
        record = {"worker": "bundle-worker", "exec_role": "bundle-coder"}
        result_id_prefix = rcpt["result_id"] + "_"
        missing = format_exec_result_wake(
            rcpt,
            record,
            artifact_paths=[f"/private/results/{result_id_prefix}report.md"],
            omitted_artifacts=[{"artifact_path": "candidate.bundle", "reason": "candidate_bundle_too_large"}],
        )
        self.assertIn("bundle not delivered; checks not run; no push performed", missing)
        self.assertNotIn("bundle delivered and checksum verified", missing)

        lookalike = format_exec_result_wake(
            rcpt,
            record,
            artifact_paths=[f"/private/results/{result_id_prefix}candidate.bundle.backup"],
        )
        self.assertIn("bundle not delivered; checks not run; no push performed", lookalike)

        stale_exact = format_exec_result_wake(
            rcpt,
            record,
            artifact_paths=[f"/private/results/{result_id_prefix}candidate.bundle"],
        )
        self.assertIn("bundle not delivered; checks not run; no push performed", stale_exact)

        coder = format_exec_result_wake(
            rcpt,
            {"worker": "ordinary-coder", "exec_role": "coder"},
            artifact_paths=[f"/private/results/{result_id_prefix}candidate.bundle"],
        )
        self.assertNotIn("bundle delivered", coder)
        self.assertNotIn("bundle not delivered", coder)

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
        delivered = json.loads((state / "exec-delivered-results.json").read_text(encoding="utf-8"))
        journal_entry = next(iter(delivered["delivered"].values()))
        wake = format_exec_result_wake(
            self._receipt([artifact], resolved_rev=artifact["head_sha"]),
            {"worker": "bundle-worker", "exec_role": "bundle-coder"},
            artifact_paths=journal_entry["artifact_paths"],
        )
        self.assertIn("bundle delivered and checksum verified; checks not run; no push performed", wake)
        self.assertEqual(self._git(out_dir, "rev-parse", "HEAD"), artifact["head_sha"])
        self.assertEqual(self._git(out_dir, "branch", "--show-current"), "fleet/bundle-1")
        self.assertEqual(self._git(out_dir, "merge-base", "--is-ancestor", artifact["base_sha"], artifact["head_sha"]), "")
        self.assertEqual(self._git(source, "status", "--porcelain"), before_status)
        self.assertTrue((source / "dirty.txt").is_file())
        self.assertNotIn("https://", json.dumps(result))
        self.assertNotIn("?", json.dumps(result))

    def test_4b_materialization_ignores_inherited_repository_selection_environment(self):
        cf = _load_cf()
        root = Path(self.tmp.name) / "bundle_clean_git_env"
        root.mkdir()
        source, raw, artifact = self._real_bundle_result(root)
        state = self._delivered_bundle_state(root, raw, artifact)
        foreign = root / "foreign"
        foreign.mkdir()
        self._git(foreign, "init", "-q")
        (foreign / "foreign.txt").write_text("untouched\n", encoding="utf-8")
        foreign_before = self._git(foreign, "status", "--porcelain")

        inherited = {
            "GIT_DIR": str(foreign / ".git"),
            "GIT_WORK_TREE": str(foreign),
            "GIT_INDEX_FILE": str(foreign / ".git" / "index"),
            "GIT_COMMON_DIR": str(foreign / ".git"),
            "GIT_OBJECT_DIRECTORY": str(foreign / ".git" / "objects"),
            "GIT_NAMESPACE": "foreign-namespace",
        }
        with mock.patch.dict(os.environ, inherited, clear=False):
            result = cf.materialize_delivered_bundle(
                state_dir=state,
                selector="bundle-worker",
                expected_base_sha=artifact["base_sha"],
                branch="fleet/clean-env",
                out_dir=root / "out_clean_env",
                source_repo=source,
            )

        self.assertEqual(result["head_sha"], artifact["head_sha"])
        self.assertEqual(self._git(foreign, "status", "--porcelain"), foreign_before)
        self.assertFalse((foreign / ".git" / "refs" / "heads" / "fleet").exists())

    def test_5_materialization_refuses_every_bundle_guard_family(self):
        cf = _load_cf()
        cases = {
            "wrong_role": ("exec_role", "coder", "not delivered by the bundle-coder role"),
            "not_durably_delivered": ("notice_sent", False, "not durably delivered"),
            "wrong_delivery_accounting": ("checks", "as_reported", "delivery accounting is invalid"),
            "wrong_push_accounting": ("push", "landing_managed", "delivery accounting is invalid"),
            "wrong_proof": ("proof_requirement", "landed_commit", "not satisfied turn_evidence"),
            "proof_false": ("proof_satisfied", False, "not satisfied turn_evidence"),
            "truncated_manifest": ("artifact_manifest_truncated", True, "manifest is truncated"),
            "missing_manifest": ("artifact_manifest", [], "exactly one candidate.bundle"),
        }
        for case, (entry_key, entry_value, message) in cases.items():
            with self.subTest(case=case):
                root = Path(self.tmp.name) / ("bundle_guard_" + case)
                root.mkdir()
                source, raw, artifact = self._real_bundle_result(root)
                state = self._delivered_bundle_state(root, raw, artifact, **{entry_key: entry_value})
                out = root / "out"
                with self.assertRaisesRegex(cf.FloorBundleError, message):
                    cf.materialize_delivered_bundle(
                        state_dir=state,
                        selector="bundle-worker",
                        expected_base_sha=artifact["base_sha"],
                        branch="fleet/new-branch",
                        out_dir=out,
                        source_repo=source,
                    )
                self.assertFalse(out.exists())

        artifact_cases = {
            "duplicate_candidate": (lambda doc: doc["artifact_manifest"].append(dict(doc["artifact_manifest"][0])), "exactly one candidate.bundle"),
            "omitted": (lambda doc: doc["artifact_manifest"][0].update(omitted=True, omitted_reason="too_large"), "was omitted"),
            "wrong_kind": (lambda doc: doc["artifact_manifest"][0].update(kind="zip"), "not declared as a git_bundle"),
            "bad_sha": (lambda doc: doc["artifact_manifest"][0].update(sha256="g" * 64), "sha256 is invalid"),
            "bad_base": (lambda doc: doc["artifact_manifest"][0].update(base_sha="g" * 40), "base_sha or head_sha is invalid"),
            "bad_head": (lambda doc: doc["artifact_manifest"][0].update(head_sha="g" * 40), "base_sha or head_sha is invalid"),
            "bad_size": (lambda doc: doc["artifact_manifest"][0].update(bytes=True), "byte size is invalid"),
            "bad_work_id": (lambda doc: doc.update(work_id="../escape"), "work identity is invalid"),
            "bad_result_identity": (lambda doc: doc.update(result_id="/escape"), "result identity is invalid"),
        }
        for case, (mutate, message) in artifact_cases.items():
            with self.subTest(case=case):
                root = Path(self.tmp.name) / ("bundle_artifact_guard_" + case)
                root.mkdir()
                source, raw, artifact = self._real_bundle_result(root)
                state = self._delivered_bundle_state(root, raw, artifact)
                journal = state / "exec-delivered-results.json"
                doc = json.loads(journal.read_text(encoding="utf-8"))
                entry = next(iter(doc["delivered"].values()))
                if case == "bad_result_identity":
                    entry = doc["delivered"].pop(next(iter(doc["delivered"])))
                    doc["delivered"]["/escape"] = entry
                else:
                    mutate(entry)
                journal.write_text(json.dumps(doc, sort_keys=True), encoding="utf-8")
                out = root / "out"
                with self.assertRaisesRegex(cf.FloorBundleError, message):
                    cf.materialize_delivered_bundle(
                        state_dir=state,
                        selector="bundle-worker",
                        expected_base_sha=artifact["base_sha"],
                        branch="fleet/new-branch",
                        out_dir=out,
                        source_repo=source,
                    )
                self.assertFalse(out.exists())

        integration_cases = {
            "existing_branch": (False, False, "--branch already exists", None),
            "two_refs": (True, False, "exactly one ref", None),
            "wrong_base_argument": (False, False, "ordered base commit", "head"),
            "wrong_hash_same_length": (False, False, "bytes or sha256", None),
            "wrong_size_same_hash": (False, False, "bytes or sha256", None),
            "wrong_bundle_head": (False, False, "does not match the declared head_sha", None),
            "unrelated_head": (False, True, "base ancestry check failed", None),
        }
        for case, (two_refs, unrelated, message, base_choice) in integration_cases.items():
            with self.subTest(case=case):
                root = Path(self.tmp.name) / ("bundle_integration_guard_" + case)
                root.mkdir()
                source, raw, artifact = self._real_bundle_result(root, two_refs=two_refs, unrelated_head=unrelated)
                state_artifact = dict(artifact)
                fetched = raw
                if case == "wrong_hash_same_length":
                    damaged = bytearray(raw)
                    damaged[len(damaged) // 2] ^= 1
                    fetched = bytes(damaged)
                elif case == "wrong_size_same_hash":
                    state_artifact["bytes"] += 1
                elif case == "wrong_bundle_head":
                    state_artifact["head_sha"] = state_artifact["base_sha"]
                state = self._delivered_bundle_state(root, raw, state_artifact)
                if case == "wrong_hash_same_length":
                    journal_path = state / "exec-delivered-results.json"
                    journal = json.loads(journal_path.read_text(encoding="utf-8"))
                    saved_path = next(iter(journal["delivered"].values()))["artifact_paths"][0]
                    Path(saved_path).write_bytes(fetched)

                class RawTransport:
                    def fetch_work_artifact(self, **_kwargs):
                        return fetched

                expected_base = artifact["base_sha"] if base_choice is None else artifact["head_sha"]
                branch = "main" if case == "existing_branch" else "fleet/new-branch"
                out = root / "out"
                with self.assertRaisesRegex(cf.FloorBundleError, message):
                    cf.materialize_delivered_bundle(
                        state_dir=state,
                        selector="bundle-worker",
                        expected_base_sha=expected_base,
                        branch=branch,
                        out_dir=out,
                        source_repo=source,
                        transport=RawTransport(),
                    )
                self.assertFalse(out.exists())

        with self.subTest(case="existing_output"):
            root = Path(self.tmp.name) / "bundle_existing_output"
            root.mkdir()
            source, raw, artifact = self._real_bundle_result(root)
            state = self._delivered_bundle_state(root, raw, artifact)
            out = root / "out"
            out.mkdir()
            marker = out / "keep.txt"
            marker.write_text("keep", encoding="utf-8")
            with self.assertRaisesRegex(cf.FloorBundleError, "output path already exists"):
                cf.materialize_delivered_bundle(
                    state_dir=state,
                    selector="bundle-worker",
                    expected_base_sha=artifact["base_sha"],
                    branch="fleet/new-branch",
                    out_dir=out,
                    source_repo=source,
                )
            self.assertEqual(marker.read_text(encoding="utf-8"), "keep")

        with self.subTest(case="output_inside_source"):
            root = Path(self.tmp.name) / "bundle_output_inside_source"
            root.mkdir()
            source, raw, artifact = self._real_bundle_result(root)
            state = self._delivered_bundle_state(root, raw, artifact)
            with self.assertRaisesRegex(cf.FloorBundleError, "outside the source worktree"):
                cf.materialize_delivered_bundle(
                    state_dir=state,
                    selector="bundle-worker",
                    expected_base_sha=artifact["base_sha"],
                    branch="fleet/new-branch",
                    out_dir=source / "nested-out",
                    source_repo=source,
                )
            self.assertFalse((source / "nested-out").exists())

        with self.subTest(case="output_appears_before_publish"):
            root = Path(self.tmp.name) / "bundle_output_race"
            root.mkdir()
            source, raw, artifact = self._real_bundle_result(root)
            state = self._delivered_bundle_state(root, raw, artifact)
            out = root / "out"
            real_bundle_git = cf._bundle_git

            def racing_git(args, cwd, operation, **kwargs):
                result = real_bundle_git(args, cwd, operation, **kwargs)
                if operation == "new worktree cleanliness check" and not out.exists():
                    out.mkdir()
                    (out / "keep.txt").write_text("created concurrently\n", encoding="utf-8")
                return result

            with mock.patch.object(cf, "_bundle_git", side_effect=racing_git):
                with self.assertRaisesRegex(cf.FloorBundleError, "appeared during materialization"):
                    cf.materialize_delivered_bundle(
                        state_dir=state,
                        selector="bundle-worker",
                        expected_base_sha=artifact["base_sha"],
                        branch="fleet/new-branch",
                        out_dir=out,
                        source_repo=source,
                    )
            self.assertEqual((out / "keep.txt").read_text(encoding="utf-8"), "created concurrently\n")

        with self.subTest(case="output_appears_at_atomic_publish"):
            root = Path(self.tmp.name) / "bundle_output_publish_race"
            root.mkdir()
            source, raw, artifact = self._real_bundle_result(root)
            state = self._delivered_bundle_state(root, raw, artifact)
            out = root / "out"
            real_publish = cf._bundle_publish_no_replace
            raced_inode = []

            def racing_publish(src, dst):
                out.mkdir()
                raced_inode.append(os.lstat(out).st_ino)
                return real_publish(src, dst)

            with mock.patch.object(cf, "_bundle_publish_no_replace", side_effect=racing_publish):
                with self.assertRaisesRegex(cf.FloorBundleError, "appeared during materialization"):
                    cf.materialize_delivered_bundle(
                        state_dir=state,
                        selector="bundle-worker",
                        expected_base_sha=artifact["base_sha"],
                        branch="fleet/new-branch",
                        out_dir=out,
                        source_repo=source,
                    )
            self.assertTrue(out.is_dir())
            self.assertEqual(os.lstat(out).st_ino, raced_inode[0])
            self.assertEqual(list(out.iterdir()), [])

        for case, origin, message in (
            ("other_repo", "https://github.com/acme-org/other.git", "does not match"),
            ("username_origin", "https://token@github.com/acme-org/widget-service.git", "credential-free GitHub"),
            ("password_origin", "https://:token@github.com/acme-org/widget-service.git", "credential-free GitHub"),
            ("query_origin", "https://github.com/acme-org/widget-service.git?token=never", "credential-free GitHub"),
            ("fragment_origin", "https://github.com/acme-org/widget-service.git#token", "credential-free GitHub"),
        ):
            with self.subTest(case=case):
                root = Path(self.tmp.name) / ("bundle_origin_" + case)
                root.mkdir()
                source, raw, artifact = self._real_bundle_result(root)
                self._git(source, "remote", "set-url", "origin", origin)
                state = self._delivered_bundle_state(root, raw, artifact)
                out = root / "out"
                with self.assertRaisesRegex(cf.FloorBundleError, message):
                    cf.materialize_delivered_bundle(
                        state_dir=state,
                        selector="bundle-worker",
                        expected_base_sha=artifact["base_sha"],
                        branch="fleet/new-branch",
                        out_dir=out,
                        source_repo=source,
                    )
                self.assertFalse(out.exists())

        with self.subTest(case="ssh_origin"):
            root = Path(self.tmp.name) / "bundle_origin_ssh"
            root.mkdir()
            source, raw, artifact = self._real_bundle_result(root)
            self._git(source, "remote", "set-url", "origin", "git@github.com:acme-org/widget-service.git")
            state = self._delivered_bundle_state(root, raw, artifact)
            result = cf.materialize_delivered_bundle(
                state_dir=state,
                selector="bundle-worker",
                expected_base_sha=artifact["base_sha"],
                branch="fleet/from-ssh-origin",
                out_dir=root / "out",
                source_repo=source,
            )
            self.assertEqual(result["repo"], "acme-org/widget-service")

    def test_5b_git_output_is_bounded_without_buffering_in_memory(self):
        cf = _load_cf()
        root = Path(self.tmp.name) / "bundle_git_bound"
        fake_bin = root / "bin"
        fake_bin.mkdir(parents=True)
        fake_git = fake_bin / "git"
        fake_git.write_text(
            f"#!{sys.executable}\n"
            "import os\n"
            f"os.write(1, b'x' * {cf._BUNDLE_GIT_OUTPUT_MAX_BYTES + 1})\n",
            encoding="utf-8",
        )
        fake_git.chmod(0o700)
        fake_path = str(fake_bin) + os.pathsep + os.environ.get("PATH", "")
        with mock.patch.dict(os.environ, {"PATH": fake_path}, clear=False):
            with self.assertRaisesRegex(cf.FloorBundleError, "output exceeded its bound"):
                cf._bundle_git(["version"], root, "bounded fake git")

        pid_file = root / "fake-git.pid"
        fake_git.write_text(
            f"#!{sys.executable}\n"
            "import os, time\n"
            f"open({str(pid_file)!r}, 'w').write(str(os.getpid()))\n"
            "time.sleep(30)\n",
            encoding="utf-8",
        )
        fake_git.chmod(0o700)
        with mock.patch.dict(os.environ, {"PATH": fake_path}, clear=False):
            with self.assertRaisesRegex(cf.FloorBundleError, "timed out"):
                cf._bundle_git(["version"], root, "timed fake git", timeout=3.0)
        pid = int(pid_file.read_text(encoding="utf-8"))
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def test_5c_partial_clone_cleanup_allows_retry_without_deleting_preexisting_output(self):
        cf = _load_cf()
        root = Path(self.tmp.name) / "bundle_clone_cleanup"
        root.mkdir()
        source, raw, artifact = self._real_bundle_result(root)
        state = self._delivered_bundle_state(root, raw, artifact)
        out = root / "out"
        real_bundle_git = cf._bundle_git
        fail_once = [True]

        def interrupted(args, cwd, operation, **kwargs):
            if operation == "isolated checkout clone" and fail_once[0]:
                fail_once[0] = False
                Path(args[-1], "partial").mkdir(parents=True, exist_ok=True)
                raise subprocess.TimeoutExpired("git clone", 120)
            return real_bundle_git(args, cwd, operation, **kwargs)

        with mock.patch.object(cf, "_bundle_git", side_effect=interrupted):
            with self.assertRaises(subprocess.TimeoutExpired):
                cf.materialize_delivered_bundle(
                    state_dir=state,
                    selector="bundle-worker",
                    expected_base_sha=artifact["base_sha"],
                    branch="fleet/retry",
                    out_dir=out,
                    source_repo=source,
                )
        self.assertFalse(out.exists())
        self.assertFalse(list(root.glob(".fleet-bundle-worktree-*")))

        result = cf.materialize_delivered_bundle(
            state_dir=state,
            selector="bundle-worker",
            expected_base_sha=artifact["base_sha"],
            branch="fleet/retry",
            out_dir=out,
            source_repo=source,
        )
        self.assertEqual(result["head_sha"], artifact["head_sha"])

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
        self.assertNotIn("signed.example.invalid", json.dumps(calls))
        self.assertNotIn("never-print", json.dumps(calls))

        transport_root = Path(self.tmp.name) / "bundle_transport_setup"
        transport_root.mkdir()
        transport_source, transport_raw, transport_artifact = self._real_bundle_result(transport_root)
        transport_state = self._delivered_bundle_state(transport_root, transport_raw, transport_artifact)
        transport_journal = transport_state / "exec-delivered-results.json"
        transport_doc = json.loads(transport_journal.read_text(encoding="utf-8"))
        next(iter(transport_doc["delivered"].values()))["artifact_paths"] = []
        transport_journal.write_text(json.dumps(transport_doc, sort_keys=True), encoding="utf-8")
        with mock.patch.object(cf, "_exec_http_lifecycle_transport", side_effect=RuntimeError("settings unavailable")):
            with self.assertRaisesRegex(cf.FloorBundleError, "candidate.bundle fetch failed \\(RuntimeError\\)"):
                cf.materialize_delivered_bundle(
                    state_dir=transport_state,
                    selector="bundle-worker",
                    expected_base_sha=transport_artifact["base_sha"],
                    branch="fleet/setup-failure",
                    out_dir=transport_root / "out_setup_failure",
                    source_repo=transport_source,
                )

    def test_6b_artifact_manifest_and_delivered_journal_are_lossy_bounded_not_poisoning(self):
        cf = _load_cf()
        secret = "https://signed.example.invalid/private?sig=never-print"
        oversized = dict(
            self.vec["candidate_bundle"]["artifact"],
            kind="git_bundle" + ("k" * 1000),
            blob_ref=secret,
            url=secret,
            omitted=True,
            omitted_reason="too_large:" + ("r" * 1000),
        )
        manifest, truncated = cf._result_artifact_manifest([oversized])
        self.assertTrue(truncated)
        self.assertEqual(len(manifest), 1)
        item = manifest[0]
        self.assertLessEqual(len(item["kind"]), 32)
        self.assertLessEqual(len(item["omitted_reason"]), 160)
        self.assertNotIn(secret, json.dumps(item))
        for required in ("path", "kind", "sha256", "bytes", "base_sha", "head_sha"):
            self.assertIn(required, item)

        too_many = [dict(self.vec["candidate_bundle"]["artifact"], path=f"artifact-{i}.txt") for i in range(65)]
        manifest, truncated = cf._result_artifact_manifest(too_many)
        self.assertTrue(truncated)
        self.assertLessEqual(len(manifest), cf._EXEC_RESULT_ARTIFACT_MAX_ITEMS)

        runner = object.__new__(cf.ExecSupervisorRunner)
        journal_path = Path(self.tmp.name) / "bounded-delivered.json"
        entries = {}
        entries["res_legacy"] = {
            "delivered_at": -1,
            "summary": "l" * (600 * 1024),
            "artifact_manifest": manifest[:1],
        }
        for i in range(4):
            entries[f"res_{i}"] = {
                "delivered_at": i,
                "notice_sent": True,
                "summary": chr(ord("a") + i) * (600 * 1024),
                "artifact_manifest": manifest[:1],
            }
        entries["res_pending_comment"] = {
            "delivered_at": -2,
            "notice_sent": True,
            "objective_issue_comment_pending": True,
            "summary": "keep pending comment",
        }
        doc = {"schema": "fleetkit.exec_delivered_results.v1", "delivered": entries}
        runner._save_delivered_journal(doc, str(journal_path))
        raw = journal_path.read_bytes()
        self.assertLessEqual(len(raw), cf._EXEC_DELIVERED_MAX_BYTES)
        saved = json.loads(raw)
        self.assertIn("res_3", saved["delivered"])
        self.assertIn("res_pending_comment", saved["delivered"])
        self.assertNotIn("res_legacy", saved["delivered"])
        self.assertNotIn("res_0", saved["delivered"])

        oversized_doc = {
            "schema": "fleetkit.exec_delivered_results.v1",
            "delivered": {"res_huge": {"delivered_at": 9, "notice_sent": False, "summary": "z" * (cf._EXEC_DELIVERED_MAX_BYTES + 1)}},
        }
        before = journal_path.read_bytes()
        with self.assertRaises(OSError):
            runner._save_delivered_journal(oversized_doc, str(journal_path))
        self.assertEqual(journal_path.read_bytes(), before)

    def test_7_supervisor_runner_delivers_all_artifacts_and_retries_only_pending(self):
        cf = _load_cf()
        def _read_records_bounded(sdir):
            cdir = Path(str(sdir)) / "cloud"
            recs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(cdir.glob("*.json"))] if cdir.is_dir() else []
            return {"records": recs}
        cf.D = _record_test_dependencies({"parse_bounded": json.loads, "read_records_bounded": _read_records_bounded, "H": {"COS_AGENT": "chief-of-staff"}})
        cb = self.vec["candidate_bundle"]
        rm = self.vec["report_md"]
        self.srv.artifact_blobs[cb["expected_blob_path"]] = cb["content_utf8"].encode("utf-8")
        self.srv.artifact_blobs[rm["expected_blob_path"]] = rm["content_utf8"].encode("utf-8")
        # Make candidate.bundle fail transiently (503) on tick 1; report.md succeeds on tick 1!
        self.srv.fail_path_transient.add(cb["expected_blob_path"])

        # Receipt resolved_rev is base_sha (!= head_sha): wake MUST prefer git_bundle.head_sha!
        rcpt = self._receipt([cb["artifact"], rm["artifact"]], resolved_rev=cb["artifact"]["base_sha"])
        rcpt["client_label"] = "approval-17.v2"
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
            "exec_role": "bundle-coder",
            "reports_to": "req-lane",
            "repo": "acme-org/widget-service",
        }) + "\n", encoding="utf-8")
        (state_dir / "cloud" / "coder-1.json").chmod(0o600)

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
        self.assertEqual(pent["record"]["worker"], "coder-1", "saved-artifact loop shadowed the cloud work record")
        self.assertEqual(pent["record"]["exec_role"], "bundle-coder", "saved-artifact loop shadowed the cloud work record")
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
        self.assertIn("bundle delivered and checksum verified; checks not run; no push performed", sent[0][1])
        self.assertIn(f"commit={cb['artifact']['head_sha']}", sent[0][1])
        self.assertIn(f"base={cb['artifact']['base_sha']}", sent[0][1])
        delivered = json.loads((state_dir / "exec-delivered-results.json").read_text(encoding="utf-8"))
        journal_entry = delivered["delivered"][rcpt["result_id"]]
        self.assertEqual(journal_entry["client_label"], "approval-17.v2")
        self.assertEqual(journal_entry["worker"], "coder-1", "saved-artifact loop shadowed receiver worker metadata")
        self.assertEqual(journal_entry["exec_role"], "bundle-coder")
        self.assertEqual(journal_entry["checks"], "not_run")
        self.assertEqual(journal_entry["push"], "not_performed")
        self.assertEqual(journal_entry["repo"], "acme-org/widget-service")
        self.assertEqual(journal_entry["proof_requirement"], "turn_evidence")
        closed = json.loads((state_dir / "cloud" / "coder-1.json").read_text(encoding="utf-8"))
        self.assertEqual(closed["state"], "done", "cloud record must close from the real delivery")
        self.assertEqual(closed["floor_state"], "done")
        self.assertEqual(closed["result_id"], rcpt["result_id"])
        self.assertTrue(closed["ended_at"])
        manifest = journal_entry["artifact_manifest"]
        by_path = {item["path"]: item for item in manifest}
        for required in (cb["artifact"], rm["artifact"]):
            actual = by_path[required["path"]]
            self.assertEqual(actual["sha256"], required["sha256"])
            self.assertEqual(actual["bytes"], required["bytes"])
            self.assertEqual(actual["kind"], str(required.get("kind") or ""))
        self.assertNotIn("signed", json.dumps(manifest).lower())

    def test_7a_restart_reverifies_saved_artifacts_before_ack_and_read_only_retrieval(self):
        cf = _load_cf()
        from fleetkit.exec_client.codec import blob_ack_cursor_path, blob_receipt_path

        candidate = self.vec["candidate_bundle"]
        report = self.vec["report_md"]
        candidate_bytes = candidate["content_utf8"].encode("utf-8")
        report_bytes = report["content_utf8"].encode("utf-8")
        self.srv.artifact_blobs[candidate["expected_blob_path"]] = candidate_bytes
        self.srv.artifact_blobs[report["expected_blob_path"]] = report_bytes
        self.srv.fail_path_transient.add(report["expected_blob_path"])

        rcpt = self._receipt([candidate["artifact"], report["artifact"]])
        rcpt["client_label"] = "coder"
        rcpt["proof"] = dict(
            rcpt["proof"],
            requirement="landed_commit",
            landed_sha=candidate["artifact"]["head_sha"],
        )
        self.srv.blobs[blob_receipt_path("sup-laptop-main", 1)] = json.dumps(rcpt).encode("utf-8")
        state_dir = Path(self.tmp.name) / "ordinary_restart_saved_recheck"
        (state_dir / "cloud").mkdir(parents=True, exist_ok=True)
        (state_dir / "cloud" / "coder.json").write_text(json.dumps({
            "worker": "coder",
            "backend": "floor",
            "exec_transport": "queue",
            "work_id": self.vec["work_id"],
            "exec_idempotency_key": rcpt["idempotency_key"],
            "exec_role": "coder",
            "reports_to": "req-lane",
            "repo": "acme-org/widget-service",
        }) + "\n", encoding="utf-8")
        (state_dir / "cloud" / "coder.json").chmod(0o600)

        def _read_records_bounded(sdir):
            cdir = Path(str(sdir)) / "cloud"
            return {"records": [json.loads(p.read_text(encoding="utf-8")) for p in sorted(cdir.glob("*.json"))]}

        cf.D = _record_test_dependencies({"parse_bounded": json.loads, "read_records_bounded": _read_records_bounded, "H": {"COS_AGENT": "chief-of-staff"}})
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
            first = runner.tick(engine=FakeEng(), env=env)
        self.assertEqual(first["delivered"], 0, first)
        self.assertEqual(first.get("queued_acks", []), [])
        self.assertEqual(sent, [])
        pending_path = state_dir / "exec-pending-artifacts.json"
        pending_doc = json.loads(pending_path.read_text(encoding="utf-8"))
        held = pending_doc["pending"][rcpt["result_id"]]
        self.assertEqual([item["path"] for item in held["pending_artifacts"]], [report["artifact"]["path"]])
        self.assertEqual(len(held["saved_paths"]), 1)
        saved_candidate = Path(held["saved_paths"][0])
        self.assertEqual(saved_candidate.read_bytes(), candidate_bytes)
        self.assertEqual(
            [(item["artifact_path"], item["saved_path"]) for item in held["saved_artifacts"]],
            [(candidate["artifact"]["path"], str(saved_candidate))],
        )

        saved_candidate.write_bytes(bytes([candidate_bytes[0] ^ 0x01]) + candidate_bytes[1:])
        self.assertEqual(len(saved_candidate.read_bytes()), len(candidate_bytes), "same-length digest corruption fixture")
        gets_before_restart = list(self.srv.artifact_gets)
        runner.close()
        runner = cf.ExecSupervisorRunner(str(state_dir), env=env)
        self.addCleanup(runner.close)
        with mock.patch("fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider", return_value=lambda: "SYNTH_TOKEN"):
            damaged = runner.tick(engine=FakeEng(), env=env)
        self.assertEqual(damaged["delivered"], 0, damaged)
        self.assertEqual(damaged.get("queued_acks", []), [])
        self.assertEqual(sent, [])
        self.assertGreater(
            self.srv.artifact_gets.count(candidate["expected_blob_path"]),
            gets_before_restart.count(candidate["expected_blob_path"]),
            "same-length saved corruption must force an authorized artifact refetch",
        )
        self.assertEqual(saved_candidate.read_bytes(), candidate_bytes)
        self.assertFalse((state_dir / "exec-delivered-results.json").exists())

        external = state_dir / "outside-artifact-target"
        external.write_bytes(b"SYMLINK_TARGET_MUST_REMAIN_UNCHANGED")
        saved_candidate.unlink()
        saved_candidate.symlink_to(external)
        symlink_gets = self.srv.artifact_gets.count(candidate["expected_blob_path"])
        with mock.patch("fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider", return_value=lambda: "SYNTH_TOKEN"):
            symlink_tick = runner.tick(engine=FakeEng(), env=env)
        self.assertEqual(symlink_tick["delivered"], 0, symlink_tick)
        self.assertEqual(symlink_tick.get("queued_acks", []), [])
        self.assertGreater(self.srv.artifact_gets.count(candidate["expected_blob_path"]), symlink_gets)
        self.assertFalse(saved_candidate.is_symlink(), "receiver must replace, never follow, a saved-path symlink")
        self.assertEqual(saved_candidate.read_bytes(), candidate_bytes)
        self.assertEqual(external.read_bytes(), b"SYMLINK_TARGET_MUST_REMAIN_UNCHANGED")
        self.assertEqual(sent, [])

        saved_candidate.unlink()
        missing_gets = self.srv.artifact_gets.count(candidate["expected_blob_path"])
        with mock.patch("fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider", return_value=lambda: "SYNTH_TOKEN"):
            missing_tick = runner.tick(engine=FakeEng(), env=env)
        self.assertEqual(missing_tick["delivered"], 0, missing_tick)
        self.assertEqual(missing_tick.get("queued_acks", []), [])
        self.assertGreater(self.srv.artifact_gets.count(candidate["expected_blob_path"]), missing_gets)
        self.assertEqual(saved_candidate.read_bytes(), candidate_bytes)
        self.assertEqual(sent, [])

        self.srv.fail_path_transient.clear()
        pending_doc = json.loads(pending_path.read_text(encoding="utf-8"))
        pending_doc["pending"][rcpt["result_id"]]["next_retry_at"] = 0
        pending_path.write_text(json.dumps(pending_doc), encoding="utf-8")
        with mock.patch("fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider", return_value=lambda: "SYNTH_TOKEN"):
            complete = runner.tick(engine=FakeEng(), env=env)
        self.assertEqual(complete["delivered"], 1, complete)
        self.assertEqual(complete["queued_acks"], [1])
        self.assertEqual(len(sent), 1)
        self.assertEqual(len(self.srv.queue_posts), 1)

        # A healthy notice_sent retry must reuse the complete verified saved set even
        # while the authorized artifact source is unavailable: zero fetches, zero
        # new hold, and one unchanged ACK retry.
        delivered_paths = json.loads(
            (state_dir / "exec-delivered-results.json").read_text(encoding="utf-8")
        )["delivered"][rcpt["result_id"]]["artifact_paths"]
        saved_report = next(Path(path) for path in delivered_paths if "report.md" in Path(path).name)
        self.assertEqual(saved_report.read_bytes(), report_bytes)
        unavailable_candidate = self.srv.artifact_blobs.pop(candidate["expected_blob_path"])
        unavailable_report = self.srv.artifact_blobs.pop(report["expected_blob_path"])
        healthy_gets = list(self.srv.artifact_gets)
        with mock.patch("fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider", return_value=lambda: "SYNTH_TOKEN"):
            healthy_retry = runner.tick(engine=FakeEng(), env=env)
        self.assertEqual(
            self.srv.artifact_gets,
            healthy_gets,
            f"healthy saved files must not touch an unavailable source: {healthy_retry}",
        )
        self.assertEqual(healthy_retry["queued_acks"], [1], healthy_retry)
        pending_after_healthy = json.loads((state_dir / "exec-pending-artifacts.json").read_text(encoding="utf-8"))
        self.assertEqual(pending_after_healthy["pending"], {})
        self.assertEqual(len(self.srv.queue_posts), 2)
        self.assertEqual(saved_candidate.read_bytes(), candidate_bytes)
        self.assertEqual(saved_report.read_bytes(), report_bytes)
        self.srv.artifact_blobs[candidate["expected_blob_path"]] = unavailable_candidate
        self.srv.artifact_blobs[report["expected_blob_path"]] = unavailable_report

        # A journal entry already marked notice_sent=True must still reverify custody
        # before the receiver returns a disposition that permits ACK. Corruption of
        # one file must fetch exactly that file and leave its healthy sibling alone.
        notice_candidate_gets = self.srv.artifact_gets.count(candidate["expected_blob_path"])
        notice_report_gets = self.srv.artifact_gets.count(report["expected_blob_path"])
        report_stat = saved_report.stat()
        saved_candidate.write_bytes(bytes([candidate_bytes[0] ^ 0x02]) + candidate_bytes[1:])
        from fleetkit.exec_client.lifecycle import verify_saved_receipt_artifact as real_verify_saved
        with mock.patch("fleetkit.exec_client.lifecycle.verify_saved_receipt_artifact", wraps=real_verify_saved) as verify_notice:
            with mock.patch("fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider", return_value=lambda: "SYNTH_TOKEN"):
                notice_recheck = runner.tick(engine=FakeEng(), env=env)
        self.assertTrue(verify_notice.called, ("notice_sent ACK must enter saved-byte reverification", notice_recheck))
        self.assertEqual(notice_recheck["delivered"], 0, notice_recheck)
        self.assertEqual(notice_recheck["queued_acks"], [1])
        self.assertEqual(len(sent), 1, "notice_sent ACK retry must not duplicate the completion notice")
        self.assertEqual(
            self.srv.artifact_gets.count(candidate["expected_blob_path"]) - notice_candidate_gets,
            1,
            "same-length damaged artifact must be fetched exactly once",
        )
        self.assertEqual(
            self.srv.artifact_gets.count(report["expected_blob_path"]) - notice_report_gets,
            0,
            "verified sibling must not be refetched or replaced",
        )
        self.assertEqual(saved_candidate.read_bytes(), candidate_bytes)
        self.assertEqual(saved_report.read_bytes(), report_bytes)
        self.assertEqual(saved_report.stat().st_ino, report_stat.st_ino, "healthy sibling path must remain untouched")
        self.assertEqual(len(self.srv.queue_posts), 3)

        delivered = json.loads((state_dir / "exec-delivered-results.json").read_text(encoding="utf-8"))
        entry = delivered["delivered"][rcpt["result_id"]]
        self.assertTrue(entry["notice_sent"])
        self.assertEqual(len(entry["artifact_paths"]), 2)
        self.assertIn(str(saved_candidate), entry["artifact_paths"])
        saved_bytes = {Path(path).name: Path(path).read_bytes() for path in entry["artifact_paths"]}
        self.assertEqual(saved_bytes[saved_candidate.name], candidate_bytes)
        self.assertIn(report_bytes, saved_bytes.values())

        self.srv.blobs[blob_ack_cursor_path("sup-laptop-main")] = json.dumps({
            "schema": "workspec.cursor.v1",
            "supervisor_id": "sup-laptop-main",
            "active_generation": 1,
            "last_acked_seq": 1,
            "updated_at": "2026-12-31T00:00:00Z",
            "updated_epoch_s": 1798675200,
        }).encode("utf-8")
        with mock.patch("fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider", return_value=lambda: "SYNTH_TOKEN"):
            confirmed = runner.tick(engine=FakeEng(), env=env)
        self.assertEqual(confirmed["acked"], [1])
        self.assertEqual(confirmed["last_acked_seq"], 1)
        self.assertEqual(len(sent), 1)
        self.assertEqual(len(self.srv.queue_posts), 3, "healthy and recovered notice_sent custody each queue one ACK retry")

        read_one = cf._lookup_delivered_result_for_read(state_dir, worker_name="coder")
        read_two = cf._lookup_delivered_result_for_read(state_dir, work_id=self.vec["work_id"])
        self.assertEqual(read_one, read_two)
        self.assertEqual(read_one, dict(entry, result_id=rcpt["result_id"]))
        self.assertEqual(
            [Path(path).read_bytes() for path in read_one["artifact_paths"]],
            [Path(path).read_bytes() for path in read_two["artifact_paths"]],
        )

    def test_7a1_final_verification_change_holds_and_recheck_exhaustion_is_bounded(self):
        cf = _load_cf()
        from fleetkit.exec_client.codec import blob_receipt_path
        from fleetkit.exec_client.lifecycle import verify_saved_receipt_artifact as real_verify_saved

        candidate = self.vec["candidate_bundle"]
        raw = candidate["content_utf8"].encode("utf-8")
        self.srv.artifact_blobs[candidate["expected_blob_path"]] = raw
        rcpt = self._receipt([candidate["artifact"]])
        rcpt["proof"] = dict(rcpt["proof"], requirement="landed_commit", landed_sha=candidate["artifact"]["head_sha"])
        self.srv.blobs[blob_receipt_path("sup-laptop-main", 1)] = json.dumps(rcpt).encode("utf-8")
        state_dir = Path(self.tmp.name) / "final_verify_race"
        (state_dir / "cloud").mkdir(parents=True)
        (state_dir / "cloud" / "race-worker.json").write_text(json.dumps({
            "worker": "race-worker",
            "work_id": self.vec["work_id"],
            "exec_idempotency_key": rcpt["idempotency_key"],
            "exec_role": "coder",
            "reports_to": "req-lane",
            "repo": "acme-org/widget-service",
        }) + "\n", encoding="utf-8")
        (state_dir / "cloud" / "race-worker.json").chmod(0o600)

        def _read_records_bounded(sdir):
            cdir = Path(str(sdir)) / "cloud"
            return {"records": [json.loads(p.read_text(encoding="utf-8")) for p in sorted(cdir.glob("*.json"))]}

        cf.D = _record_test_dependencies({"parse_bounded": json.loads, "read_records_bounded": _read_records_bounded, "H": {"COS_AGENT": "chief-of-staff"}})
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

        def change_after_fetch(*, path, artifact):
            damaged = bytes([raw[0] ^ 0x04]) + raw[1:]
            Path(path).write_bytes(damaged)
            return real_verify_saved(path=path, artifact=artifact)

        runner = cf.ExecSupervisorRunner(str(state_dir), env=env)
        self.addCleanup(runner.close)
        with mock.patch("fleetkit.exec_client.lifecycle.verify_saved_receipt_artifact", side_effect=change_after_fetch):
            with mock.patch("fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider", return_value=lambda: "SYNTH_TOKEN"):
                raced = runner.tick(engine=FakeEng(), env=env)
        self.assertEqual(raced["delivered"], 0, "post-fetch mutation must fail final custody")
        self.assertEqual(raced.get("queued_acks", []), [])
        self.assertEqual(sent, [])
        pending_path = state_dir / "exec-pending-artifacts.json"
        held = json.loads(pending_path.read_text(encoding="utf-8"))["pending"][rcpt["result_id"]]
        self.assertEqual(held["last_error"], "saved_artifact_changed")
        self.assertFalse(held["exhausted"])

        held["attempts"] = cf._EXEC_ARTIFACT_MAX_ATTEMPTS - 1
        held["next_retry_at"] = 0
        pending_path.write_text(json.dumps({"pending": {rcpt["result_id"]: held}}), encoding="utf-8")
        with mock.patch("fleetkit.exec_client.lifecycle.verify_saved_receipt_artifact", side_effect=change_after_fetch):
            with mock.patch("fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider", return_value=lambda: "SYNTH_TOKEN"):
                exhausted_tick = runner.tick(engine=FakeEng(), env=env)
        self.assertEqual(exhausted_tick["delivered"], 0, exhausted_tick)
        self.assertEqual(exhausted_tick.get("queued_acks", []), [])
        final_held = json.loads(pending_path.read_text(encoding="utf-8"))["pending"][rcpt["result_id"]]
        self.assertTrue(final_held["exhausted"])
        self.assertEqual(final_held["attempts"], cf._EXEC_ARTIFACT_MAX_ATTEMPTS)
        self.assertEqual(final_held["last_error"], "saved_artifact_changed")
        self.assertTrue(final_held["alarm_sent"])
        alarms = [text for _to, text in sent if "artifact custody failed" in text]
        self.assertEqual(len(alarms), 1, "exhaustion must emit one alarm, not an endless retry")
        gets_at_exhaustion = self.srv.artifact_gets.count(candidate["expected_blob_path"])
        with mock.patch("fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider", return_value=lambda: "SYNTH_TOKEN"):
            bounded_again = runner.tick(engine=FakeEng(), env=env)
        self.assertEqual(bounded_again["delivered"], 0)
        self.assertEqual(bounded_again.get("queued_acks", []), [])
        self.assertEqual(self.srv.artifact_gets.count(candidate["expected_blob_path"]), gets_at_exhaustion)
        self.assertEqual(len([text for _to, text in sent if "artifact custody failed" in text]), 1)

    def test_7a2_sanitized_and_truncated_collisions_save_and_verify_separately(self):
        cf = _load_cf()
        from fleetkit.exec_client.codec import blob_receipt_path
        from fleetkit.exec_client.lifecycle import verify_saved_receipt_artifact as real_verify_saved

        raw_one = b"first collision artifact\n"
        raw_two = b"second collision artifact\n"
        artifact_one = {
            "path": "nested/report.txt",
            "kind": "text",
            "sha256": hashlib.sha256(raw_one).hexdigest(),
            "bytes": len(raw_one),
        }
        artifact_two = {
            "path": "nested__report.txt",
            "kind": "text",
            "sha256": hashlib.sha256(raw_two).hexdigest(),
            "bytes": len(raw_two),
        }
        long_common = "x" * 80
        long_one = dict(artifact_one, path=long_common + "A.txt")
        long_two = dict(artifact_two, path=long_common + "B.txt")
        for artifact, raw in ((artifact_one, raw_one), (artifact_two, raw_two), (long_one, raw_one), (long_two, raw_two)):
            self.srv.artifact_blobs[
                work_artifact_blob_path(self.vec["work_id"], artifact["path"], artifact["sha256"])
            ] = raw
        rcpt = self._receipt([artifact_one, artifact_two, long_one, long_two])
        self.srv.blobs[blob_receipt_path("sup-laptop-main", 1)] = json.dumps(rcpt).encode("utf-8")
        state_dir = Path(self.tmp.name) / "artifact_name_collisions"
        (state_dir / "cloud").mkdir(parents=True)
        (state_dir / "cloud" / "collision-worker.json").write_text(json.dumps({
            "worker": "collision-worker",
            "work_id": self.vec["work_id"],
            "exec_idempotency_key": rcpt["idempotency_key"],
            "exec_role": "coder",
            "reports_to": "req-lane",
            "repo": "acme-org/widget-service",
        }) + "\n", encoding="utf-8")
        (state_dir / "cloud" / "collision-worker.json").chmod(0o600)

        def _read_records_bounded(sdir):
            cdir = Path(str(sdir)) / "cloud"
            return {"records": [json.loads(p.read_text(encoding="utf-8")) for p in sorted(cdir.glob("*.json"))]}

        cf.D = _record_test_dependencies({"parse_bounded": json.loads, "read_records_bounded": _read_records_bounded, "H": {"COS_AGENT": "chief-of-staff"}})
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
        self.addCleanup(runner.close)
        with mock.patch("fleetkit.exec_client.lifecycle.verify_saved_receipt_artifact", wraps=real_verify_saved) as verifier:
            with mock.patch("fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider", return_value=lambda: "SYNTH_TOKEN"):
                tick = runner.tick(engine=FakeEng(), env=env)
        self.assertEqual(tick["delivered"], 1, ("collision-proof save names must preserve all required artifacts", tick))
        self.assertEqual(tick["queued_acks"], [1])
        self.assertEqual(len(sent), 1, "one notice may name all collision-safe files")
        self.assertGreaterEqual(verifier.call_count, len(rcpt["artifacts"]))
        journal = json.loads((state_dir / "exec-delivered-results.json").read_text(encoding="utf-8"))
        entry = journal["delivered"][rcpt["result_id"]]
        paths = entry["artifact_paths"]
        from fleetkit.exec_client.lifecycle import receipt_artifact_save_path
        expected_one = receipt_artifact_save_path(rcpt=rcpt, dest_dir=state_dir / "exec-results", artifact=artifact_one)
        expected_two = receipt_artifact_save_path(rcpt=rcpt, dest_dir=state_dir / "exec-results", artifact=artifact_two)
        expected_long_one = receipt_artifact_save_path(rcpt=rcpt, dest_dir=state_dir / "exec-results", artifact=long_one)
        expected_long_two = receipt_artifact_save_path(rcpt=rcpt, dest_dir=state_dir / "exec-results", artifact=long_two)
        self.assertNotEqual(expected_one, expected_two, "sanitized artifact names must not collide")
        self.assertNotEqual(expected_long_one, expected_long_two, "truncated artifact names must not collide")
        for expected, content in (
            (expected_one, raw_one),
            (expected_two, raw_two),
            (expected_long_one, raw_one),
            (expected_long_two, raw_two),
        ):
            self.assertIn(str(expected), paths)
            self.assertEqual(expected.read_bytes(), content)

    def test_7b_bundle_coder_omitted_candidate_is_terminal_and_does_not_hold_later_receipts(self):
        cf = _load_cf()

        def _read_records_bounded(sdir):
            cdir = Path(str(sdir)) / "cloud"
            recs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(cdir.glob("*.json"))] if cdir.is_dir() else []
            return {"records": recs}

        cf.D = _record_test_dependencies({"parse_bounded": json.loads, "read_records_bounded": _read_records_bounded, "H": {"COS_AGENT": "chief-of-staff"}})
        report = self.vec["report_md"]
        self.srv.artifact_blobs[report["expected_blob_path"]] = report["content_utf8"].encode("utf-8")
        rcpt = self._receipt([self.vec["too_large_bundle"]["artifact"], report["artifact"]])
        rcpt["client_label"] = "approval-17.v2"
        bundle_bytes = b"later valid bundle bytes"
        later_artifact = {
            "path": "candidate.bundle",
            "kind": "git_bundle",
            "sha256": hashlib.sha256(bundle_bytes).hexdigest(),
            "bytes": len(bundle_bytes),
            "base_sha": "a" * 40,
            "head_sha": "b" * 40,
        }
        rcpt2 = self._receipt([later_artifact], resolved_rev=later_artifact["head_sha"])
        rcpt2["seq"] = 2
        rcpt2["client_label"] = "approval-17.v2"
        rcpt2["proof"] = dict(rcpt2["proof"], evidence_sha256="b" * 64)
        rcpt2["result_id"] = compute_result_id(self.vec["work_id"], 2, "done", "b" * 64)
        from fleetkit.exec_client.codec import blob_ack_cursor_path, blob_receipt_path
        self.srv.blobs[blob_receipt_path("sup-laptop-main", 1)] = json.dumps(rcpt).encode("utf-8")
        self.srv.blobs[blob_receipt_path("sup-laptop-main", 2)] = json.dumps(rcpt2).encode("utf-8")
        self.srv.artifact_blobs[
            work_artifact_blob_path(self.vec["work_id"], later_artifact["path"], later_artifact["sha256"])
        ] = bundle_bytes

        state_dir = Path(self.tmp.name) / "sb_state_omitted_bundle"
        (state_dir / "cloud").mkdir(parents=True, exist_ok=True)
        (state_dir / "cloud" / "bundle-worker.json").write_text(json.dumps({
            "worker": "bundle-worker",
            "backend": "floor",
            "exec_transport": "queue",
            "work_id": self.vec["work_id"],
            "exec_idempotency_key": "idem_multi_1",
            "exec_role": "bundle-coder",
            "reports_to": "req-lane",
            "repo": "acme-org/widget-service",
        }) + "\n", encoding="utf-8")
        (state_dir / "cloud" / "bundle-worker.json").chmod(0o600)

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
            "CW_FLOOR_EXEC_MAX_PER_TICK": "2",
            "FLEET_EXEC_KERNEL_BIN": _exec_kernel_bin(),
        }
        runner = cf.ExecSupervisorRunner(str(state_dir), env=env)
        self.addCleanup(runner.close)
        with mock.patch("fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider", return_value=lambda: "SYNTH_TOKEN"):
            tick = runner.tick(engine=FakeEng(), env=env)

        self.assertEqual(tick["delivered"], 1)
        self.assertEqual(tick["queued_acks"], [1])
        self.srv.blobs[blob_ack_cursor_path("sup-laptop-main")] = json.dumps({
            "schema": "workspec.cursor.v1",
            "supervisor_id": "sup-laptop-main",
            "active_generation": 1,
            "last_acked_seq": 1,
            "updated_at": "2026-12-31T00:00:00Z",
            "updated_epoch_s": 1798675200,
        }).encode("utf-8")
        tick2 = None
        for _ in range(3):
            with mock.patch("fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider", return_value=lambda: "SYNTH_TOKEN"):
                tick2 = runner.tick(engine=FakeEng(), env=env)
            if tick2["delivered"]:
                break
        self.assertEqual(tick2["delivered"], 1, (tick2, sent))
        self.assertEqual(tick2["queued_acks"], [2])
        self.assertFalse((state_dir / "exec-pending-artifacts.json").exists())
        journal = json.loads((state_dir / "exec-delivered-results.json").read_text(encoding="utf-8"))
        self.assertEqual(set(journal["delivered"]), {rcpt["result_id"], rcpt2["result_id"]})
        notices = [text for _to, text in sent]
        first_notice = next(text for text in notices if rcpt["result_id"] in text)
        self.assertIn("bundle not delivered; checks not run; no push performed", first_notice)
        self.assertIn("bundle_candidate_omitted", first_notice)
        first_entry = journal["delivered"][rcpt["result_id"]]
        self.assertEqual(len(first_entry["artifact_paths"]), 1)
        self.assertTrue(Path(first_entry["artifact_paths"][0]).is_file())
        self.assertIn("report.md", first_notice)
        self.assertIn(report["expected_blob_path"], self.srv.artifact_gets)
        later_notice = next(text for text in notices if rcpt2["result_id"] in text)
        self.assertIn("bundle delivered and checksum verified; checks not run; no push performed", later_notice)

    def test_7c_every_fixed_bundle_receipt_guard_is_terminal_after_artifact_custody(self):
        cf = _load_cf()

        def _read_records_bounded(sdir):
            cdir = Path(str(sdir)) / "cloud"
            recs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(cdir.glob("*.json"))] if cdir.is_dir() else []
            return {"records": recs}

        cf.D = _record_test_dependencies({"parse_bounded": json.loads, "read_records_bounded": _read_records_bounded, "H": {"COS_AGENT": "chief-of-staff"}})
        base_art = dict(self.vec["candidate_bundle"]["artifact"])
        base_blob = self.vec["candidate_bundle"]["content_utf8"].encode("utf-8")
        self.srv.artifact_blobs[self.vec["candidate_bundle"]["expected_blob_path"]] = base_blob
        cases = (
            ("proof_false", [base_art], False, "bundle_proof_not_satisfied", 1),
            ("missing_candidate", [], True, "bundle_candidate_missing_or_duplicate", 0),
            ("duplicate_candidate", [base_art, dict(base_art)], True, "bundle_candidate_missing_or_duplicate", 1),
            ("omitted_candidate", [dict(base_art, omitted=True, omitted_reason="too_large")], True, "bundle_candidate_omitted", 0),
            ("wrong_kind", [dict(base_art, kind="zip")], True, "bundle_candidate_wrong_kind", 1),
        )
        from fleetkit.exec_client.codec import blob_receipt_path
        for index, (case, arts, proof_ok, expected_error, saved_count) in enumerate(cases, 1):
            with self.subTest(case=case):
                rcpt = self._receipt([dict(a) for a in arts])
                rcpt["client_label"] = "approval-17.v2"
                if not proof_ok:
                    rcpt["proof"] = dict(rcpt["proof"], satisfied=False)
                rcpt["seq"] = 1
                rcpt["idempotency_key"] = f"idem_guard_{index}"
                self.srv.blobs[blob_receipt_path("sup-laptop-main", 1)] = json.dumps(rcpt).encode("utf-8")

                state_dir = Path(self.tmp.name) / ("bundle_guard_terminal_" + case)
                (state_dir / "cloud").mkdir(parents=True, exist_ok=True)
                (state_dir / "cloud" / "bundle-worker.json").write_text(json.dumps({
                    "worker": "bundle-worker",
                    "backend": "floor",
                    "exec_transport": "queue",
                    "work_id": self.vec["work_id"],
                    "exec_idempotency_key": rcpt["idempotency_key"],
                    "exec_role": "bundle-coder",
                    "reports_to": "req-lane",
                    "repo": "acme-org/widget-service",
                }) + "\n", encoding="utf-8")
                (state_dir / "cloud" / "bundle-worker.json").chmod(0o600)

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
                self.addCleanup(runner.close)
                with mock.patch("fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider", return_value=lambda: "SYNTH_TOKEN"):
                    tick = runner.tick(engine=FakeEng(), env=env)

                self.assertEqual(tick["delivered"], 1, tick)
                self.assertEqual(tick["queued_acks"], [1])
                pending_path = state_dir / "exec-pending-artifacts.json"
                if pending_path.exists():
                    self.assertEqual(json.loads(pending_path.read_text(encoding="utf-8"))["pending"], {})
                journal = json.loads((state_dir / "exec-delivered-results.json").read_text(encoding="utf-8"))
                entry = journal["delivered"][rcpt["result_id"]]
                self.assertTrue(entry["notice_sent"])
                self.assertIn(entry["disposition"], {"accepted", "escalated"})
                self.assertEqual(len(entry["artifact_paths"]), saved_count)
                self.assertTrue(all(Path(path).is_file() for path in entry["artifact_paths"]))
                self.assertTrue(sent)
                self.assertIn("bundle not delivered", sent[0][1])
                self.assertIn(expected_error, sent[0][1])

    def test_7d_unavailable_bundle_role_holds_after_saving_artifacts_then_resumes(self):
        cf = _load_cf()
        from fleetkit.exec_client.codec import blob_receipt_path

        candidate = self.vec["candidate_bundle"]
        report = self.vec["report_md"]
        self.srv.artifact_blobs[candidate["expected_blob_path"]] = candidate["content_utf8"].encode("utf-8")
        self.srv.artifact_blobs[report["expected_blob_path"]] = report["content_utf8"].encode("utf-8")

        for case in ("missing_record", "temporary_read_error"):
            with self.subTest(case=case):
                rcpt = self._receipt([candidate["artifact"], report["artifact"]])
                rcpt["client_label"] = "approval-17.v2"
                self.srv.blobs[blob_receipt_path("sup-laptop-main", 1)] = json.dumps(rcpt).encode("utf-8")
                state_dir = Path(self.tmp.name) / ("bundle_role_retry_" + case)
                record_dir = state_dir / "cloud"
                record_dir.mkdir(parents=True, exist_ok=True)
                record_path = record_dir / "bundle-worker.json"
                record = {
                    "worker": "bundle-worker",
                    "backend": "floor",
                    "exec_transport": "queue",
                    "work_id": self.vec["work_id"],
                    "exec_idempotency_key": rcpt["idempotency_key"],
                    "exec_role": "bundle-coder",
                    "reports_to": "req-lane",
                    "repo": "acme-org/widget-service",
                }
                if case == "temporary_read_error":
                    record_path.write_text(json.dumps(record) + "\n", encoding="utf-8")
                    record_path.chmod(0o600)

                read_calls = [0]

                def _read_records_bounded(sdir):
                    read_calls[0] += 1
                    if case == "temporary_read_error" and read_calls[0] == 1:
                        raise PermissionError("synthetic temporary read failure")
                    cdir = Path(str(sdir)) / "cloud"
                    recs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(cdir.glob("*.json"))] if cdir.is_dir() else []
                    return {"records": recs}

                cf.D = _record_test_dependencies({"parse_bounded": json.loads, "read_records_bounded": _read_records_bounded, "H": {"COS_AGENT": "chief-of-staff"}})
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
                self.addCleanup(runner.close)
                with mock.patch("fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider", return_value=lambda: "SYNTH_TOKEN"):
                    first = runner.tick(engine=FakeEng(), env=env)

                self.assertEqual(first["delivered"], 0, first)
                self.assertEqual(first.get("queued_acks", []), [])
                self.assertEqual(sent, [])
                pending_path = state_dir / "exec-pending-artifacts.json"
                pending_doc = json.loads(pending_path.read_text(encoding="utf-8"))
                held = pending_doc["pending"][rcpt["result_id"]]
                self.assertTrue(held["ack_held"])
                self.assertEqual(held["custody_error"], "bundle_local_role_record_unavailable")
                self.assertTrue(held["all_artifacts_saved"])
                self.assertEqual(len(held["saved_paths"]), 2)
                self.assertTrue(all(Path(path).is_file() for path in held["saved_paths"]))
                held["attempts"] = cf._EXEC_ARTIFACT_MAX_ATTEMPTS
                held["exhausted"] = True
                held["alarm_sent"] = True
                held["next_retry_at"] = int(time.time()) + 3600
                pending_path.write_text(json.dumps(pending_doc), encoding="utf-8")

                if case == "missing_record":
                    record_path.write_text(json.dumps(record) + "\n", encoding="utf-8")
                    record_path.chmod(0o600)
                gets_after_hold = list(self.srv.artifact_gets)
                with mock.patch("fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider", return_value=lambda: "SYNTH_TOKEN"):
                    second = runner.tick(engine=FakeEng(), env=env)

                self.assertEqual(second["delivered"], 1, second)
                self.assertEqual(second["queued_acks"], [1])
                self.assertEqual(self.srv.artifact_gets, gets_after_hold, "saved artifacts must not be fetched again")
                self.assertTrue(any("bundle delivered and checksum verified" in text for _to, text in sent))
                journal = json.loads((state_dir / "exec-delivered-results.json").read_text(encoding="utf-8"))
                entry = journal["delivered"][rcpt["result_id"]]
                self.assertEqual(entry["exec_role"], "bundle-coder")
                self.assertEqual(len(entry["artifact_paths"]), 2)

    def test_7e_ordinary_coder_receipt_with_candidate_artifact_keeps_normal_accounting(self):
        cf = _load_cf()
        from fleetkit.exec_client.codec import blob_receipt_path

        candidate = self.vec["candidate_bundle"]
        report = self.vec["report_md"]
        self.srv.artifact_blobs[candidate["expected_blob_path"]] = candidate["content_utf8"].encode("utf-8")
        self.srv.artifact_blobs[report["expected_blob_path"]] = report["content_utf8"].encode("utf-8")
        rcpt = self._receipt([candidate["artifact"], report["artifact"]], resolved_rev=candidate["artifact"]["head_sha"])
        rcpt["client_label"] = "coder"
        rcpt["proof"] = dict(
            rcpt["proof"],
            requirement="landed_commit",
            landed_sha=candidate["artifact"]["head_sha"],
        )
        self.srv.blobs[blob_receipt_path("sup-laptop-main", 1)] = json.dumps(rcpt).encode("utf-8")
        state_dir = Path(self.tmp.name) / "ordinary_coder_candidate_artifact"
        (state_dir / "cloud").mkdir(parents=True, exist_ok=True)
        (state_dir / "cloud" / "coder.json").write_text(json.dumps({
            "worker": "coder",
            "backend": "floor",
            "exec_transport": "queue",
            "work_id": self.vec["work_id"],
            "exec_idempotency_key": rcpt["idempotency_key"],
            "exec_role": "coder",
            "reports_to": "req-lane",
            "repo": "acme-org/widget-service",
        }) + "\n", encoding="utf-8")
        (state_dir / "cloud" / "coder.json").chmod(0o600)

        def _read_records_bounded(sdir):
            cdir = Path(str(sdir)) / "cloud"
            return {"records": [json.loads(p.read_text(encoding="utf-8")) for p in sorted(cdir.glob("*.json"))]}

        cf.D = _record_test_dependencies({"parse_bounded": json.loads, "read_records_bounded": _read_records_bounded, "H": {"COS_AGENT": "chief-of-staff"}})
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
        self.addCleanup(runner.close)
        with mock.patch("fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider", return_value=lambda: "SYNTH_TOKEN"):
            tick = runner.tick(engine=FakeEng(), env=env)

        self.assertEqual(tick["delivered"], 1, tick)
        self.assertEqual(tick["queued_acks"], [1])
        self.assertTrue(sent)
        self.assertFalse(any("bundle not delivered" in text for _to, text in sent))
        self.assertFalse(any("bundle delivered and checksum verified" in text for _to, text in sent))
        journal = json.loads((state_dir / "exec-delivered-results.json").read_text(encoding="utf-8"))
        entry = journal["delivered"][rcpt["result_id"]]
        self.assertEqual(entry["exec_role"], "coder")
        self.assertEqual(entry["checks"], "as_reported")
        self.assertEqual(entry["push"], "landing_managed")
        self.assertNotIn("bundle_delivery_error", entry)

    def test_7f_exhausted_missing_bundle_role_is_terminal_after_all_files_are_saved(self):
        cf = _load_cf()
        from fleetkit.exec_client.codec import blob_receipt_path

        candidate = self.vec["candidate_bundle"]
        report = self.vec["report_md"]
        self.srv.artifact_blobs[candidate["expected_blob_path"]] = candidate["content_utf8"].encode("utf-8")
        self.srv.artifact_blobs[report["expected_blob_path"]] = report["content_utf8"].encode("utf-8")
        rcpt = self._receipt([candidate["artifact"], report["artifact"]])
        rcpt["client_label"] = "approval-17.v2"
        self.srv.blobs[blob_receipt_path("sup-laptop-main", 1)] = json.dumps(rcpt).encode("utf-8")
        state_dir = Path(self.tmp.name) / "bundle_role_exhausted"
        (state_dir / "cloud").mkdir(parents=True, exist_ok=True)

        def _read_records_bounded(_sdir):
            return {"records": []}

        cf.D = _record_test_dependencies({"parse_bounded": json.loads, "read_records_bounded": _read_records_bounded, "H": {"COS_AGENT": "chief-of-staff"}})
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
        self.addCleanup(runner.close)
        with mock.patch("fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider", return_value=lambda: "SYNTH_TOKEN"):
            first = runner.tick(engine=FakeEng(), env=env)
        self.assertEqual(first["delivered"], 0)
        self.assertEqual(sent, [])

        pending_path = state_dir / "exec-pending-artifacts.json"
        pending_doc = json.loads(pending_path.read_text(encoding="utf-8"))
        held = pending_doc["pending"][rcpt["result_id"]]
        all_saved_paths = list(held["saved_paths"])
        held["attempts"] = cf._EXEC_ARTIFACT_MAX_ATTEMPTS
        held["exhausted"] = True
        held["alarm_sent"] = True
        held["all_artifacts_saved"] = False
        held["pending_artifacts"] = [dict(report["artifact"])]
        held["saved_paths"] = held["saved_paths"][:1]
        held["next_retry_at"] = int(time.time()) + 3600
        pending_path.write_text(json.dumps(pending_doc), encoding="utf-8")
        gets_before = list(self.srv.artifact_gets)

        with mock.patch("fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider", return_value=lambda: "SYNTH_TOKEN"):
            still_held = runner.tick(engine=FakeEng(), env=env)
        self.assertEqual(still_held["delivered"], 0, still_held)
        self.assertEqual(still_held.get("queued_acks", []), [])
        self.assertEqual(self.srv.artifact_gets, gets_before)
        self.assertEqual(sent, [])

        held["all_artifacts_saved"] = True
        held["pending_artifacts"] = []
        held["saved_paths"] = all_saved_paths
        pending_path.write_text(json.dumps(pending_doc), encoding="utf-8")
        with mock.patch("fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider", return_value=lambda: "SYNTH_TOKEN"):
            second = runner.tick(engine=FakeEng(), env=env)

        self.assertEqual(second["delivered"], 1, second)
        self.assertEqual(second["queued_acks"], [1])
        self.assertEqual(self.srv.artifact_gets, gets_before)
        self.assertTrue(any("bundle_local_role_record_unavailable" in text for _to, text in sent))
        journal = json.loads((state_dir / "exec-delivered-results.json").read_text(encoding="utf-8"))
        entry = journal["delivered"][rcpt["result_id"]]
        self.assertEqual(entry["bundle_delivery_error"], "bundle_local_role_record_unavailable")
        self.assertEqual(entry["checks"], "not_run")
        self.assertEqual(entry["push"], "not_performed")
        self.assertEqual(len(entry["artifact_paths"]), 2)
        self.assertTrue(all(Path(path).is_file() for path in entry["artifact_paths"]))

    def test_7g_landed_commit_without_readable_role_never_enters_bundle_hold(self):
        cf = _load_cf()
        from fleetkit.exec_client.codec import blob_receipt_path

        candidate = self.vec["candidate_bundle"]
        self.srv.artifact_blobs[candidate["expected_blob_path"]] = candidate["content_utf8"].encode("utf-8")
        rcpt = self._receipt([candidate["artifact"]], resolved_rev=candidate["artifact"]["head_sha"])
        rcpt["client_label"] = "coder"
        rcpt["proof"] = dict(
            rcpt["proof"],
            requirement="landed_commit",
            landed_sha=candidate["artifact"]["head_sha"],
        )
        self.srv.blobs[blob_receipt_path("sup-laptop-main", 1)] = json.dumps(rcpt).encode("utf-8")
        state_dir = Path(self.tmp.name) / "landed_commit_without_role"
        (state_dir / "cloud").mkdir(parents=True, exist_ok=True)
        (state_dir / "cloud" / "coder.json").write_text(json.dumps({
            "worker": "coder",
            "backend": "floor",
            "exec_transport": "queue",
            "work_id": self.vec["work_id"],
            "exec_idempotency_key": rcpt["idempotency_key"],
            "reports_to": "req-lane",
            "repo": "acme-org/widget-service",
        }) + "\n", encoding="utf-8")
        (state_dir / "cloud" / "coder.json").chmod(0o600)

        def _read_records_bounded(sdir):
            cdir = Path(str(sdir)) / "cloud"
            return {"records": [json.loads(p.read_text(encoding="utf-8")) for p in sorted(cdir.glob("*.json"))]}

        cf.D = _record_test_dependencies({"parse_bounded": json.loads, "read_records_bounded": _read_records_bounded, "H": {"COS_AGENT": "chief-of-staff"}})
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
        self.addCleanup(runner.close)
        with mock.patch("fleetkit.exec_client.floor_adapter.default_azure_storage_token_provider", return_value=lambda: "SYNTH_TOKEN"):
            tick = runner.tick(engine=FakeEng(), env=env)

        self.assertEqual(tick["delivered"], 1, tick)
        self.assertEqual(tick["queued_acks"], [1])
        self.assertFalse(any("bundle not delivered" in text for _to, text in sent))
        self.assertFalse((state_dir / "exec-pending-artifacts.json").exists())
        journal = json.loads((state_dir / "exec-delivered-results.json").read_text(encoding="utf-8"))
        entry = journal["delivered"][rcpt["result_id"]]
        self.assertEqual(entry["checks"], "as_reported")
        self.assertEqual(entry["push"], "landing_managed")
        self.assertNotIn("bundle_delivery_error", entry)

    def test_7h_partial_local_record_keeps_role_and_requester_from_spec_fallback(self):
        cf = _load_cf()
        state_dir = Path(self.tmp.name) / "partial_local_record"
        state_dir.mkdir()
        partial = {
            "worker": "bundle-worker",
            "work_id": self.vec["work_id"],
            "exec_idempotency_key": "idem_partial",
            "reports_to": "",
            "exec_role": "",
        }

        def _read_records_bounded(_sdir):
            return {"records": [partial]}

        cf.D = {"read_records_bounded": _read_records_bounded}
        (state_dir / "exec-spec-cache.json").write_text(json.dumps({
            "specs": {
                "direct:partial": {
                    "work_id": self.vec["work_id"],
                    "launch_meta": {
                        "worker": "bundle-worker",
                        "reports_to": "req-lane",
                        "repo": "acme-org/widget-service",
                        "idempotency_key": "idem_partial",
                        "exec_role": "bundle-coder",
                    },
                }
            }
        }) + "\n", encoding="utf-8")
        runner = object.__new__(cf.ExecSupervisorRunner)
        runner.state_dir = str(state_dir)

        record = runner._lookup_record_for_work(self.vec["work_id"], idempotency_key="idem_partial")

        self.assertEqual(record["exec_role"], "bundle-coder")
        self.assertEqual(record["reports_to"], "req-lane")
        self.assertEqual(record["repo"], "acme-org/widget-service")


class TestTrustedLandReceiptVerifier(unittest.TestCase):
    """Focused exact controls for normalized trusted-Land receipts, without transport IO."""

    def setUp(self):
        self.saved_result = {
            "work_id": "wrk_land_1",
            "result_id": "res_land_1",
            "repo": "acme-org/widget-service",
            "status": "done",
            "disposition": "accepted",
        }
        self.artifact = {
            "path": "candidate.bundle",
            "kind": "git_bundle",
            "sha256": "e" * 64,
            "bytes": 128,
            "base_sha": "a" * 40,
            "head_sha": "b" * 40,
        }
        self.candidate_tree_sha = "c" * 40
        self.identity = derive_trusted_land_candidate_identity(
            self.saved_result,
            self.artifact,
            self.candidate_tree_sha,
        )
        self.landed_sha = "d" * 40
        self.receipt = {
            "work_id": self.identity["work_id"],
            "result_id": self.identity["result_id"],
            "repo": self.identity["repo"],
            "base_sha": self.identity["base_sha"],
            "candidate_head_sha": self.identity["head_sha"],
            "candidate_tree_sha": self.identity["candidate_tree_sha"],
            "bundle_sha256": self.identity["bundle_sha256"],
            "bundle_bytes": self.identity["bundle_bytes"],
            "destination": LAND_DESTINATION,
            "state": "landed",
            "landed_sha": self.landed_sha,
            "landed_tree_sha": self.candidate_tree_sha,
            "land_checks_receipt": {
                "context": "land/checks",
                "state": "success",
                "sha": self.landed_sha,
                "tree_sha": self.candidate_tree_sha,
                "description": "verified exact tree=" + self.candidate_tree_sha[:12],
            },
            "land_council_receipt": {
                "context": "land/council",
                "state": "success",
                "sha": self.landed_sha,
                "tree_sha": self.candidate_tree_sha,
                "description": "arbitrary non-policy prose",
            },
        }

    def _assert_refusal(self, receipt, code, *, field="", identity=None):
        with self.assertRaises(LandReceiptRefusal) as caught:
            verify_trusted_land_receipt(identity or self.identity, receipt)
        self.assertEqual(code, caught.exception.code)
        self.assertFalse(caught.exception.retryable)
        self.assertNotEqual("", caught.exception.summary)
        if field:
            self.assertEqual(field, caught.exception.field)
        self.assertNotIn("candidate.bundle bytes", caught.exception.summary)
        return caught.exception

    def test_trusted_land_0_uses_only_saved_manifest_identity_and_never_fetches_body(self):
        fetch = mock.Mock(side_effect=AssertionError("artifact fetch must not run"))
        identity_before = copy.deepcopy(self.identity)
        result = verify_trusted_land_receipt(self.identity, self.receipt)

        fetch.assert_not_called()
        self.assertEqual("verified", result["state"])
        self.assertEqual(self.identity["head_sha"], result["candidate_head_sha"])
        self.assertNotEqual(self.identity["head_sha"], result["landed_sha"])
        self.assertEqual(self.candidate_tree_sha, result["landed_tree_sha"])
        self.assertEqual(identity_before, self.identity)
        self.assertTrue(set(self.identity) == {field for field, _receipt in CANDIDATE_IDENTITY_FIELDS})
        for forbidden in ("path", "raw", "body", "bundle", "url", "signed_url", "artifact_payload"):
            self.assertNotIn(forbidden, self.identity)

    def test_trusted_land_1_missing_pending_and_unknown_are_retryable_and_reusable(self):
        # A passing terminal control is anchored first for this request.
        self.assertEqual("verified", verify_trusted_land_receipt(self.identity, self.receipt)["state"])
        compact_pending = {
            receipt_field: self.identity[candidate_field]
            for candidate_field, receipt_field in CANDIDATE_IDENTITY_FIELDS
        }
        pending_receipts = (
            None,
            dict(compact_pending, state="pending"),
            dict(compact_pending, state="unknown"),
        )
        for receipt in pending_receipts:
            identity_before = copy.deepcopy(self.identity)
            receipt_before = copy.deepcopy(receipt)
            with self.assertRaises(LandReceiptPending) as caught:
                verify_trusted_land_receipt(self.identity, receipt)
            self.assertEqual("land_receipt_not_terminal", caught.exception.code)
            self.assertTrue(caught.exception.retryable)
            self.assertEqual(identity_before, self.identity)
            self.assertEqual(receipt_before, receipt)
            self.assertEqual("verified", verify_trusted_land_receipt(self.identity, self.receipt)["state"])

        foreign = dict(self.receipt, state="unknown", work_id="wrk_other_9")
        self._assert_refusal(foreign, "land_receipt_identity_mismatch", field="work_id")

    def test_trusted_land_2_exact_later_duplicate_is_byte_equal_and_does_not_mutate(self):
        identity_before = copy.deepcopy(self.identity)
        receipt_before = copy.deepcopy(self.receipt)
        first = verify_trusted_land_receipt(self.identity, self.receipt)
        second = verify_trusted_land_receipt(self.identity, self.receipt)
        first_bytes = json.dumps(first, sort_keys=True, separators=(",", ":")).encode("utf-8")
        second_bytes = json.dumps(second, sort_keys=True, separators=(",", ":")).encode("utf-8")
        self.assertEqual(first_bytes, second_bytes)
        self.assertEqual(identity_before, self.identity)
        self.assertEqual(receipt_before, self.receipt)
        self.assertNotIn(b"http", first_bytes.lower())
        self.assertNotIn(b"candidate.bundle", first_bytes)

    def test_trusted_land_3_every_production_identity_member_has_one_exact_mutant(self):
        control = verify_trusted_land_receipt(self.identity, self.receipt)
        self.assertEqual("verified", control["state"])
        for candidate_field, receipt_field in CANDIDATE_IDENTITY_FIELDS:
            mutant = copy.deepcopy(self.receipt)
            value = self.receipt[receipt_field]
            if candidate_field == "bundle_bytes":
                mutant[receipt_field] = value + 1
            elif candidate_field == "destination":
                mutant[receipt_field] = "refs/heads/not-main"
            elif candidate_field == "repo":
                mutant[receipt_field] = "acme-org/other-service"
            elif candidate_field in ("base_sha", "head_sha", "candidate_tree_sha"):
                mutant[receipt_field] = "f" * 40
            elif candidate_field == "bundle_sha256":
                mutant[receipt_field] = "f" * 64
            else:
                mutant[receipt_field] = str(value) + "_other"
            with self.subTest(candidate_field=candidate_field):
                code = (
                    "land_receipt_destination_mismatch"
                    if candidate_field == "destination"
                    else "land_receipt_identity_mismatch"
                )
                error = self._assert_refusal(mutant, code, field=candidate_field)
                self.assertIn(candidate_field, error.summary)

    def test_trusted_land_4_terminal_and_land_status_mutants_are_exact_refusals(self):
        self.assertEqual("verified", verify_trusted_land_receipt(self.identity, self.receipt)["state"])
        self._assert_refusal(dict(self.receipt, state="done"), "land_receipt_not_terminal", field="state")
        self._assert_refusal(dict(self.receipt, landed_sha="a" * 40), "land_receipt_status_mismatch", field="land/checks")
        self._assert_refusal(
            dict(self.receipt, landed_tree_sha="f" * 40),
            "land_receipt_tree_mismatch",
            field="landed_tree_sha",
        )

        for status_field, status_context in (
            ("land_checks_receipt", "land/checks"),
            ("land_council_receipt", "land/council"),
        ):
            for member, bad_value in (
                ("context", "land/foreign"),
                ("state", "failure"),
                ("sha", self.identity["head_sha"]),
                ("tree_sha", "8" * 40),
            ):
                mutant = copy.deepcopy(self.receipt)
                mutant[status_field][member] = bad_value
                with self.subTest(status=status_context, member=member):
                    self._assert_refusal(mutant, "land_receipt_status_mismatch", field=status_context)

            missing = copy.deepcopy(self.receipt)
            missing[status_field] = None
            self._assert_refusal(missing, "land_receipt_status_missing", field=status_context)
            duplicate = copy.deepcopy(self.receipt)
            duplicate[status_field] = [duplicate[status_field], copy.deepcopy(duplicate[status_field])]
            self._assert_refusal(duplicate, "land_receipt_status_duplicate", field=status_context)

        wrong_description = copy.deepcopy(self.receipt)
        wrong_description["land_checks_receipt"]["description"] = "verified tree=" + "0" * 12
        self._assert_refusal(wrong_description, "land_receipt_status_mismatch", field="land/checks")
        wrong_context = copy.deepcopy(self.receipt)
        wrong_context["land_council_receipt"] = copy.deepcopy(self.receipt["land_checks_receipt"])
        self._assert_refusal(wrong_context, "land_receipt_status_mismatch", field="land/council")

        council_prose = copy.deepcopy(self.receipt)
        council_prose["land_council_receipt"]["description"] = "independent arbitrary prose"
        self.assertEqual("verified", verify_trusted_land_receipt(self.identity, council_prose)["state"])

    def test_trusted_land_5_exact_trees_are_required_but_candidate_sha_may_differ(self):
        valid = verify_trusted_land_receipt(self.identity, self.receipt)
        self.assertNotEqual(valid["candidate_head_sha"], valid["landed_sha"])
        self.assertEqual(valid["candidate_tree_sha"], valid["landed_tree_sha"])

        receipt = copy.deepcopy(self.receipt)
        receipt["landed_sha"] = self.identity["head_sha"]
        receipt["landed_tree_sha"] = "e" * 40
        receipt["land_checks_receipt"]["sha"] = receipt["landed_sha"]
        receipt["land_checks_receipt"]["tree_sha"] = receipt["landed_tree_sha"]
        receipt["land_checks_receipt"]["description"] = "tree=" + receipt["landed_tree_sha"][:12]
        receipt["land_council_receipt"]["sha"] = receipt["landed_sha"]
        receipt["land_council_receipt"]["tree_sha"] = receipt["landed_tree_sha"]
        self._assert_refusal(receipt, "land_receipt_tree_mismatch", field="landed_tree_sha")

    def test_trusted_land_6_closed_keys_and_bounded_inputs_refuse_before_comparison(self):
        self.assertEqual("verified", verify_trusted_land_receipt(self.identity, self.receipt)["state"])
        candidate_extra = dict(self.identity, unexpected="x")
        with self.assertRaises(LandReceiptRefusal) as candidate_error:
            verify_trusted_land_receipt(candidate_extra, dict(self.receipt, work_id="wrk_other"))
        self.assertEqual("land_receipt_input_invalid", candidate_error.exception.code)

        receipt_extra = dict(self.receipt, unexpected="x")
        with self.assertRaises(LandReceiptRefusal) as receipt_error:
            verify_trusted_land_receipt(self.identity, receipt_extra)
        self.assertEqual("land_receipt_input_invalid", receipt_error.exception.code)

        oversized = copy.deepcopy(self.receipt)
        oversized["land_checks_receipt"]["description"] = "x" * (MAX_NORMALIZED_LAND_INPUT_BYTES + 1)
        with self.assertRaises(LandReceiptRefusal) as size_error:
            verify_trusted_land_receipt(self.identity, oversized)
        self.assertEqual("land_receipt_input_too_large", size_error.exception.code)
        self.assertLessEqual(len(size_error.exception.summary.encode("utf-8")), 256)

    def test_trusted_land_7_each_escape_is_a_typed_pending_or_refusal(self):
        malformed = (
            ([], self.receipt),
            (self.identity, []),
            (dict(self.identity, bundle_bytes=True), self.receipt),
            (self.identity, dict(self.receipt, landed_sha=None)),
        )
        for candidate, receipt in malformed:
            with self.subTest(candidate_type=type(candidate).__name__, receipt_type=type(receipt).__name__):
                with self.assertRaises((LandReceiptPending, LandReceiptRefusal)) as caught:
                    verify_trusted_land_receipt(candidate, receipt)
                self.assertNotIn("verified", caught.exception.summary.lower())


class TestTrustedLandAdapter(unittest.TestCase):
    """Exact fixture controls for the inactive injected trusted-Land adapter."""

    def setUp(self):
        self.manifest = {
            "path": "candidate.bundle",
            "kind": "git_bundle",
            "sha256": "e" * 64,
            "bytes": 128,
            "base_sha": "a" * 40,
            "head_sha": "b" * 40,
        }
        self.saved_result = {
            "work_id": "wrk_land_adapter",
            "result_id": "res_land_adapter",
            "repo": "acme-org/widget-service",
            "disposition": "accepted",
            "status": "done",
            "exec_role": "coder",
            "proof_requirement": "landed_commit",
            "proof_satisfied": True,
            "artifact_manifest": [dict(self.manifest)],
            "artifact_manifest_truncated": False,
        }
        self.grant = {
            "repo": "acme-org/widget-service",
            "destination": LAND_DESTINATION,
            "effect_class": "land_gated",
            "repo_access": "write",
            "landing_policy": "main_gated",
            "proof_requirement": "landed_commit",
        }
        self.adapter_input = {
            "saved_result": self.saved_result,
            "verified_artifact_manifest": self.manifest,
            "original_grant": self.grant,
            "candidate_tree_sha": "c" * 40,
            "expected_repo": self.saved_result["repo"],
            "destination": LAND_DESTINATION,
        }
        self.request = normalize_trusted_land_request(self.adapter_input)

    def _reply(self, request):
        request_dict = request.as_dict()
        landed_sha = "d" * 40
        return dict(
            request_dict,
            state="landed",
            landed_sha=landed_sha,
            landed_tree_sha=request.tree_sha,
            checks_receipt={
                "context": "land/checks",
                "state": "success",
                "sha": landed_sha,
                "tree_sha": request.tree_sha,
                "description": "verified exact tree=" + request.tree_sha[:12],
            },
            council_receipt={
                "context": "land/council",
                "state": "success",
                "sha": landed_sha,
                "tree_sha": request.tree_sha,
            },
        )

    def test_trusted_land_adapter_0_eligible_original_main_grant_calls_once_with_closed_request(self):
        receiver = mock.Mock(side_effect=self._reply)
        verified = call_trusted_land_receiver(self.adapter_input, receiver)

        self.assertIsInstance(receiver.call_args.args[0], TrustedLandRequest)
        self.assertEqual(receiver.call_args.args[0], self.request)
        receiver.assert_called_once_with(self.request)
        self.assertEqual(
            frozenset(self.request.as_dict()),
            frozenset({
                "work_id", "result_id", "repo", "base_sha", "head_sha", "tree_sha",
                "bundle_sha256", "bytes", "idempotency_key",
            }),
        )
        self.assertIsInstance(self.request.bytes, int)
        self.assertNotIn("candidate.bundle", json.dumps(self.request.as_dict()))
        self.assertEqual("verified", verified["state"])
        self.assertEqual(self.request.idempotency_key, verified["idempotency_key"])

    def test_trusted_land_adapter_1_bundle_coder_workspace_write_and_turn_evidence_call_zero(self):
        receiver = mock.Mock(side_effect=AssertionError("ineligible source reached receiver"))
        mutants = []
        turn = copy.deepcopy(self.adapter_input)
        turn["saved_result"]["exec_role"] = "bundle-coder"
        turn["saved_result"]["proof_requirement"] = "turn_evidence"
        turn["saved_result"]["proof_satisfied"] = True
        turn["original_grant"] = dict(self.grant, effect_class="workspace_write", landing_policy="none", proof_requirement="turn_evidence")
        mutants.append(turn)
        workspace = copy.deepcopy(self.adapter_input)
        workspace["original_grant"]["effect_class"] = "workspace_write"
        mutants.append(workspace)
        for mutant in mutants:
            with self.subTest(mutant=mutant["original_grant"]["effect_class"]):
                with self.assertRaises(LandReceiptRefusal):
                    call_trusted_land_receiver(mutant, receiver)
        receiver.assert_not_called()

    def test_trusted_land_adapter_2_every_source_guard_mutant_calls_zero(self):
        receiver = mock.Mock(side_effect=AssertionError("invalid source reached receiver"))
        mutants = []
        for field in ("repo", "destination"):
            item = copy.deepcopy(self.adapter_input)
            item["original_grant"][field] = "acme-org/other-service" if field == "repo" else "refs/heads/staging"
            mutants.append(("grant_" + field, item))
        for field, bad in (
            ("base_sha", "f" * 40),
            ("head_sha", "f" * 40),
            ("sha256", "f" * 64),
            ("bytes", 129),
        ):
            item = copy.deepcopy(self.adapter_input)
            item["verified_artifact_manifest"][field] = bad
            mutants.append(("manifest_" + field, item))
        item = copy.deepcopy(self.adapter_input)
        item["candidate_tree_sha"] = ""
        mutants.append(("missing_tree", item))
        item = copy.deepcopy(self.adapter_input)
        del item["original_grant"]["landing_policy"]
        mutants.append(("missing_grant", item))
        for name, mutant in mutants:
            with self.subTest(name=name):
                with self.assertRaises(LandReceiptRefusal):
                    call_trusted_land_receiver(mutant, receiver)
        receiver.assert_not_called()

    def test_trusted_land_adapter_3_every_reply_identity_mutant_reaches_only_verifier(self):
        self.assertEqual("verified", call_trusted_land_receiver(self.adapter_input, self._reply)["state"])
        for field in self.request.as_dict():
            calls = []

            def receiver(request, field=field):
                reply = self._reply(request)
                value = reply[field]
                if field == "bytes":
                    reply[field] = value + 1
                else:
                    reply[field] = str(value) + "_other"
                calls.append(request.as_dict())
                return reply

            with self.subTest(field=field):
                with self.assertRaises(LandReceiptRefusal) as caught:
                    call_trusted_land_receiver(self.adapter_input, receiver)
                self.assertEqual("land_adapter_reply_identity_mismatch", caught.exception.code)
                self.assertEqual(1, len(calls))

    def test_trusted_land_adapter_4_lost_reply_replays_same_create_once_key_and_exact_output(self):
        baseline_calls = []

        def baseline_receiver(request):
            baseline_calls.append(request)
            return self._reply(request)

        baseline = call_trusted_land_receiver(self.adapter_input, baseline_receiver)
        lossy_calls = []

        def lossy_receiver(request):
            lossy_calls.append(request)
            return None if len(lossy_calls) == 1 else self._reply(request)

        with self.assertRaises(LandReceiptPending) as caught:
            call_trusted_land_receiver(self.adapter_input, lossy_receiver)
        self.assertTrue(caught.exception.retryable)
        replayed = call_trusted_land_receiver(self.adapter_input, lossy_receiver)

        self.assertEqual(2, len(lossy_calls))
        self.assertEqual(lossy_calls[0].idempotency_key, lossy_calls[1].idempotency_key)
        self.assertEqual(lossy_calls[0], lossy_calls[1])
        self.assertEqual(
            json.dumps(baseline, sort_keys=True, separators=(",", ":")),
            json.dumps(replayed, sort_keys=True, separators=(",", ":")),
        )

    def test_trusted_land_adapter_5_same_result_with_different_candidate_refuses_or_replays_mismatch(self):
        changed = copy.deepcopy(self.adapter_input)
        changed["verified_artifact_manifest"]["sha256"] = "f" * 64
        receiver = mock.Mock(side_effect=AssertionError("changed supplied manifest reached receiver"))
        with self.assertRaises(LandReceiptRefusal) as caught:
            call_trusted_land_receiver(changed, receiver)
        self.assertEqual("land_adapter_artifact_mismatch", caught.exception.code)
        receiver.assert_not_called()

        coherent_change = copy.deepcopy(self.adapter_input)
        coherent_change["saved_result"]["artifact_manifest"][0]["sha256"] = "f" * 64
        coherent_change["verified_artifact_manifest"]["sha256"] = "f" * 64
        original_request = normalize_trusted_land_request(self.adapter_input)
        changed_request = normalize_trusted_land_request(coherent_change)
        self.assertEqual(original_request.idempotency_key, changed_request.idempotency_key)
        self.assertNotEqual(original_request.bundle_sha256, changed_request.bundle_sha256)

        def same_result_receiver(request):
            self.assertEqual(original_request.idempotency_key, request.idempotency_key)
            return self._reply(original_request)

        with self.assertRaises(LandReceiptRefusal) as caught:
            call_trusted_land_receiver(coherent_change, same_result_receiver)
        self.assertEqual("land_adapter_reply_identity_mismatch", caught.exception.code)
        self.assertEqual("bundle_sha256", caught.exception.field)

    def test_trusted_land_adapter_6_raw_path_bytes_and_url_are_closed_input_refusals(self):
        receiver = mock.Mock(side_effect=AssertionError("unknown adapter input reached receiver"))
        for key, value in (
            ("bundle_path", "/private/candidate.bundle"),
            ("bundle_bytes", b"raw bundle"),
            ("signed_url", "https://example.invalid/artifact"),
        ):
            mutant = dict(self.adapter_input, **{key: value})
            with self.subTest(key=key):
                with self.assertRaises(LandReceiptRefusal):
                    call_trusted_land_receiver(mutant, receiver)
        receiver.assert_not_called()

    def test_trusted_land_adapter_7_terminal_refusal_and_normalized_verifier_cannot_bypass_checks(self):
        def refused(request):
            return dict(request.as_dict(), state="refused", refusal_reason="destination_not_eligible")

        with self.assertRaises(LandReceiptRefusal) as caught:
            call_trusted_land_receiver(self.adapter_input, refused)
        self.assertEqual("land_receipt_refused", caught.exception.code)
        self.assertEqual("destination_not_eligible", caught.exception.summary)

        def bad_checks(request):
            reply = self._reply(request)
            reply["checks_receipt"]["tree_sha"] = "f" * 40
            return reply

        with self.assertRaises(LandReceiptRefusal) as caught:
            call_trusted_land_receiver(self.adapter_input, bad_checks)
        self.assertEqual("land_receipt_status_mismatch", caught.exception.code)

    def test_trusted_land_adapter_8_production_module_has_no_transport_io_or_status_writer(self):
        source_path = REPO / "fleetkit" / "exec_client" / "trusted_land.py"
        source = source_path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        imports = {
            alias.name.split(".")[0]
            for node in ast.walk(tree)
            if isinstance(node, (ast.Import, ast.ImportFrom))
            for alias in node.names
        }
        self.assertTrue(imports.isdisjoint({"http", "https", "urllib", "requests", "subprocess", "socket", "pathlib", "os"}))
        for forbidden in ("http://", "https://", "/v1/work/results/", "status.write", "open(", "subprocess."):
            self.assertNotIn(forbidden, source)
        self.assertIn("receiver(request)", source)


if __name__ == "__main__":
    unittest.main()
