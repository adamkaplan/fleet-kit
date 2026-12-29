"""Regression tests for loading FleetKit's own tools/owed_items.py on the real receiving path.

Guards against a foreign `tools` package on sys.path (e.g., site-packages/tools/__init__.py)
shadowing FleetKit's namespace-directory `tools/` during `cloud_floor.ExecSupervisorRunner.tick`.
"""
from __future__ import annotations

import ast
import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


def _load_switchboard():
    name = "_sb_local_owed_test"
    loader = importlib.machinery.SourceFileLoader(name, str(REPO / "bin" / "fleet-switchboard"))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    loader.exec_module(mod)
    return mod


def _load_local_owed_items():
    path = REPO / "tools" / "owed_items.py"
    spec = importlib.util.spec_from_file_location("owed_items_test_ref", str(path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestCloudFloorLocalOwedImport(unittest.TestCase):
    def test_no_bare_tools_imports_in_production_code(self) -> None:
        """No production module under bin/, fleetkit/, tools/, or cloud/ may `import tools` or `from tools import ...`."""
        offenders: list[str] = []
        for root_name in ("bin", "fleetkit", "tools", "cloud"):
            root = REPO / root_name
            if not root.is_dir():
                continue
            for p in root.rglob("*"):
                if not p.is_file():
                    continue
                if p.suffix != ".py":
                    try:
                        first = p.read_bytes()[:80]
                    except OSError:
                        continue
                    if b"python" not in first:
                        continue
                try:
                    tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
                except (OSError, SyntaxError, UnicodeDecodeError):
                    continue
                for node in ast.walk(tree):
                    if isinstance(node, ast.ImportFrom) and (node.module == "tools" or (node.module or "").startswith("tools.")):
                        offenders.append(f"{p.relative_to(REPO)}:{node.lineno}: from {node.module} import ...")
                    elif isinstance(node, ast.Import):
                        for alias in node.names:
                            if alias.name == "tools" or alias.name.startswith("tools."):
                                offenders.append(f"{p.relative_to(REPO)}:{node.lineno}: import {alias.name}")
        self.assertEqual(offenders, [], f"bare `tools` imports found in production code: {offenders}")

    def test_real_receiving_path_delivers_successful_and_objective_check_results_with_foreign_tools_on_sys_path(self) -> None:
        """With a foreign `tools` package (having __init__.py, no owed_items) at sys.path[0],
        cloud_floor binds FleetKit's own tools/owed_items.py at module load and delivers BOTH
        a successful landed result (seq=1) and its linked objective_check result (seq=2),
        setting notice_sent=True and advancing the ack cursor to 2."""
        from fleetkit.exec_client.codec import compute_result_id

        sb = _load_switchboard()
        owed_ref = _load_local_owed_items()

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            foreign_site = tmp / "foreign_site"
            (foreign_site / "tools").mkdir(parents=True)
            (foreign_site / "tools" / "__init__.py").write_text(
                "# Foreign site-packages/tools package without owed_items\nFOREIGN_TOOLS = True\n",
                encoding="utf-8",
            )

            saved_path = list(sys.path)
            saved_tools = {k: v for k, v in sys.modules.items() if k == "tools" or k.startswith("tools.")}
            try:
                for k in list(saved_tools):
                    sys.modules.pop(k, None)
                sys.path.insert(0, str(foreign_site))

                # Prove the trap is live: `from tools import owed_items` MUST fail with ImportError now.
                with self.assertRaises(ImportError):
                    from tools import owed_items as _should_fail  # noqa: F401

                # Load cloud_floor fresh through cloud_worker.bind(sb.__dict__) with the foreign `tools` active.
                cw = sb.load_module("cloud_worker")
                cw.bind(vars(sb))
                cf = cw.cloud_floor

                # Startup-time binding check: _OWED_ITEMS must already be resolved to FleetKit's own tools/owed_items.py.
                self.assertTrue(hasattr(cf, "_OWED_ITEMS"), "cloud_floor must bind _OWED_ITEMS at module load time")
                self.assertEqual(
                    os.path.realpath(cf._OWED_ITEMS.__file__),
                    os.path.realpath(str(REPO / "tools" / "owed_items.py")),
                )

                state = tmp / "state"
                (state / "cloud").mkdir(parents=True)
                (state / "registry.json").write_text(json.dumps({
                    "entries": {
                        "requester-1": {"session": "ses_req_1", "role": "coder", "dir": "/home/user/r", "repo": "acme/api"},
                        "chief-of-staff": {"session": "ses_cos", "role": "chief-of-staff"},
                    }
                }), encoding="utf-8")

                wid = "wrk_444444444444444444444444"
                oc_wid = f"{wid}:objective_check"
                rid1 = compute_result_id(wid, 1, "done", "4" * 64)
                rid2 = compute_result_id(oc_wid, 2, "done", "5" * 64)
                landed = "a" * 40
                (state / "cloud" / "w-ok-1.json").write_text(json.dumps({
                    "worker": "w-ok-1",
                    "backend": "floor",
                    "exec_transport": "queue",
                    "work_id": wid,
                    "reports_to": "requester-1",
                    "repo": "acme/api",
                    "issue": 114,
                }), encoding="utf-8")

                rcpt1 = {
                    "schema": "workspec.result.v1",
                    "seq": 1,
                    "work_id": wid,
                    "result_id": rid1,
                    "operation_id": "op_4444444444444444",
                    "idempotency_key": "idem_ok_1",
                    "owner": "acme-owner",
                    "supervisor_id": "sup-foreign-tools",
                    "supervisor_generation": 1,
                    "origin": "direct",
                    "parent_work_id": "",
                    "client_label": "coder",
                    "consumed": True,
                    "acked": False,
                    "ack_disposition": "",
                    "ack_generation": 0,
                    "terminal_state": "done",
                    "error_code": "",
                    "summary": "landed clean commit",
                    "resolved_rev": landed,
                    "proof": {"requirement": "landed_commit", "satisfied": True, "evidence_sha256": "4" * 64, "landed_sha": landed},
                    "artifacts": [],
                }
                rcpt2 = {
                    "schema": "workspec.result.v1",
                    "seq": 2,
                    "work_id": oc_wid,
                    "result_id": rid2,
                    "operation_id": "op_4444444444444444:objective_check",
                    "idempotency_key": "idem_ok_1:objective_check",
                    "owner": "acme-owner",
                    "supervisor_id": "sup-foreign-tools",
                    "supervisor_generation": 1,
                    "origin": "direct",
                    "parent_work_id": wid,
                    "client_label": "objective_check.v1",
                    "consumed": True,
                    "acked": False,
                    "ack_disposition": "",
                    "ack_generation": 0,
                    "terminal_state": "done",
                    "error_code": "",
                    "summary": f"objective met on landed commit {landed[:8]}",
                    "resolved_rev": landed,
                    "proof": {"requirement": "verify_verdict", "satisfied": True, "evidence_sha256": "5" * 64, "landed_sha": ""},
                    "artifacts": [],
                }

                sent_messages: list[tuple[str, str]] = []

                class _FakeEngine:
                    def send(self, sender, recipient, text, **kw):
                        sent_messages.append((recipient, text))
                        return {"sent": True, "held": False, "id": f"msg_{len(sent_messages)}"}

                class _FakeTransport:
                    _supports_incremental_fetch = True

                    def __init__(self):
                        self.cursor = 0
                        self.acked: list[int] = []

                    def register_supervisor(self, supervisor_id, registration_id, **kw):
                        return {"registered": True, "active_generation": 1, "last_acked_seq": self.cursor}

                    def read_ack_cursor(self, supervisor_id):
                        return {"schema": "workspec.cursor.v1", "supervisor_id": supervisor_id, "active_generation": 1, "last_acked_seq": self.cursor}

                    def fetch_pending_receipts_with_quarantine(self, *, supervisor_id, after_seq=0, **kw):
                        pending = [r for r in (rcpt1, rcpt2) if r["seq"] > after_seq]
                        return (pending, [])

                    def ack_receipt(self, *, seq, **kw):
                        self.cursor = seq
                        self.acked.append(seq)
                        return {"acked": True, "last_acked_seq": self.cursor}

                env = {
                    "CW_FLOOR_URL": "https://floor.example.internal",
                    "CW_FLOOR_EXEC_QUEUE": "1",
                    "CW_FLOOR_EXEC_QUEUE_URL": "http://127.0.0.1:18080/q",
                    "CW_FLOOR_EXEC_BLOB_URL": "http://127.0.0.1:18080/b",
                    "CW_FLOOR_EXEC_OWNER": "acme-owner",
                    "CW_FLOOR_EXEC_SUPERVISOR_ID": "sup-foreign-tools",
                    "CW_SWITCHBOARD_AUTHORITY": "local",
                }
                tr = _FakeTransport()
                runner = cf.ExecSupervisorRunner(state_dir=state, env=env)
                with mock.patch("fleetkit.exec_client.floor_adapter.build_exec_transport", return_value=tr):
                    runner.tick(engine=_FakeEngine())

                self.assertEqual(tr.cursor, 2, f"cursor did not advance to 2: acked={tr.acked}")
                self.assertEqual(tr.acked, [1, 2])
                req_msgs = [m for recip, m in sent_messages if recip == "requester-1"]
                self.assertEqual(len(req_msgs), 2, f"expected 2 messages to requester-1, got: {sent_messages}")
                journal = json.loads((state / "exec-delivered-results.json").read_text(encoding="utf-8"))
                self.assertTrue(journal["delivered"][rid1]["notice_sent"])
                self.assertTrue(journal["delivered"][rid2]["notice_sent"])
                self.assertEqual(owed_ref.load_strict(state), {})
            finally:
                sys.path[:] = saved_path
                for k in list(sys.modules):
                    if k == "tools" or k.startswith("tools."):
                        sys.modules.pop(k, None)
                sys.modules.update(saved_tools)


if __name__ == "__main__":
    unittest.main()
