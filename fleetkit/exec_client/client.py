"""Thin FleetKit generic execution client shell.

Translates FleetKit roles to canonical `workspec.v1` capability requests,
delegates all admission/narrowing, lost-reply, completion-proof, and
supervisor-ack decisions to the compiled Lean `fleet-generic-exec-kernel`,
and persists durable local submission & result-receipt state across restarts.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from fleetkit.exec_client.catalog import resolve_role
from fleetkit.exec_client.codec import (
    CodecError,
    WORKSPEC_SCHEMA,
    canonical_spec_sha256,
    compute_brief_digest,
    compute_result_id,
    compute_work_id,
    parse_strict_json,
    validate_workspec,
)
from fleetkit.exec_client.kernel import (
    decide_admission_step,
    decide_admit,
    decide_completion,
    decide_delivery_ack,
)


def _atomic_write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".exec-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, sort_keys=True, indent=2, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def translate_role_to_workspec(
    *,
    role_name: str,
    operation_id: str,
    idempotency_key: str,
    repo: str,
    ref: str,
    brief_text: str,
    deadline_epoch_s: int,
    branch: str = "",
    landing_destination: str = "",
    timeout_seconds: int | None = None,
    max_seats: int | None = None,
    max_brief_bytes: int | None = None,
    supervisor_delivery_target: str | None = None,
    correlation_id: str | None = None,
    catalog: dict[str, dict] | None = None,
    catalog_path: str | Path | None = None,
) -> dict:
    """Translate a FleetKit-defined role into a canonical `workspec.v1` object.

    Used identically by direct launches and caretaker-delegated child launches.
    """
    role = resolve_role(role_name, catalog=catalog, path=catalog_path)
    brief_sha, brief_bytes = compute_brief_digest(brief_text)
    defaults = role["default_limits"]
    spec: dict = {
        "schema": WORKSPEC_SCHEMA,
        "operation_id": operation_id,
        "idempotency_key": idempotency_key,
        "client_label": role["client_label"],
        "target": {
            "repo": repo,
            "ref": ref,
            "branch": branch,
            "landing_destination": landing_destination,
        },
        "brief": {
            "text": brief_text,
            "sha256": brief_sha,
            "bytes": brief_bytes,
        },
        "authority": {
            "effect_class": role["authority"]["effect_class"],
            "repo_access": role["authority"]["repo_access"],
            "landing_policy": role["authority"]["landing_policy"],
            "preview_access": role["authority"]["preview_access"],
            "egress_profile": role["authority"]["egress_profile"],
            "delegation": dict(role["authority"]["delegation"]),
        },
        "limits": {
            "deadline_epoch_s": int(deadline_epoch_s),
            "timeout_seconds": int(defaults["timeout_seconds"] if timeout_seconds is None else timeout_seconds),
            "max_seats": int(defaults["max_seats"] if max_seats is None else max_seats),
            "max_brief_bytes": int(defaults["max_brief_bytes"] if max_brief_bytes is None else max_brief_bytes),
        },
        "proof_requirement": role["proof_requirement"],
    }
    if supervisor_delivery_target:
        hint: dict = {"delivery_target": supervisor_delivery_target}
        if correlation_id:
            hint["correlation_id"] = correlation_id
        spec["supervisor_hint"] = hint
    validate_workspec(spec)
    return spec


def _admit_params_from_spec(spec: dict, auth_origin: dict, has_unknown: bool = False) -> dict:
    target = spec.get("target") or {}
    brief = spec.get("brief") or {}
    auth = spec.get("authority") or {}
    deleg = auth.get("delegation") or {}
    limits = spec.get("limits") or {}
    hint = spec.get("supervisor_hint") or {}
    ceiling = auth_origin.get("grant_ceiling") or {}
    c_deleg = ceiling.get("delegation") or {}
    brief_text = brief.get("text")
    digest_ok = False
    if isinstance(brief_text, str):
        sha, bcount = compute_brief_digest(brief_text)
        digest_ok = (brief.get("sha256") == sha and brief.get("bytes") == bcount)
    return {
        "schema": str(spec.get("schema") or ""),
        "has_unknown_or_origin_field": bool(has_unknown),
        "operation_id": str(spec.get("operation_id") or ""),
        "idempotency_key": str(spec.get("idempotency_key") or ""),
        "client_label": str(spec.get("client_label") or ""),
        "repo": str(target.get("repo") or ""),
        "ref": str(target.get("ref") or ""),
        "branch": str(target.get("branch") or ""),
        "landing_destination": str(target.get("landing_destination") or ""),
        "brief_sha256": str(brief.get("sha256") or ""),
        "brief_bytes": int(brief.get("bytes") or 0),
        "brief_digest_matches": digest_ok,
        "effect_class": str(auth.get("effect_class") or ""),
        "repo_access": str(auth.get("repo_access") or ""),
        "landing_policy": str(auth.get("landing_policy") or ""),
        "preview_access": str(auth.get("preview_access") or ""),
        "egress_profile": str(auth.get("egress_profile") or ""),
        "delegation_allowed": bool(deleg.get("allowed", False)),
        "delegation_max_depth": int(deleg.get("max_depth") or 0),
        "delegation_max_children": int(deleg.get("max_children") or 0),
        "deadline_epoch_s": int(limits.get("deadline_epoch_s") or 0),
        "timeout_seconds": int(limits.get("timeout_seconds") or 0),
        "max_seats": int(limits.get("max_seats") or 0),
        "max_brief_bytes": int(limits.get("max_brief_bytes") or 0),
        "proof_requirement": str(spec.get("proof_requirement") or ""),
        "supervisor_hint_target": str(hint.get("delivery_target") or ""),
        "origin": str(auth_origin.get("origin") or ""),
        "caller_id": str(auth_origin.get("caller_id") or ""),
        "owner": str(auth_origin.get("owner") or ""),
        "parent_work_id": str(auth_origin.get("parent_work_id") or ""),
        "parent_state": str(auth_origin.get("parent_state") or "running"),
        "allowed_supervisors": list(auth_origin.get("allowed_supervisors") or []),
        "allowed_repos": list(auth_origin.get("allowed_repos") or []),
        "allowed_landing_destinations": list(auth_origin.get("allowed_landing_destinations") or []),
        "ceiling": {
            "effect_class": str(ceiling.get("effect_class") or ""),
            "repo_access": str(ceiling.get("repo_access") or ""),
            "landing_policy": str(ceiling.get("landing_policy") or ""),
            "preview_access": str(ceiling.get("preview_access") or ""),
            "egress_profile": str(ceiling.get("egress_profile") or ""),
            "delegation_allowed": bool(c_deleg.get("allowed", False)),
            "remaining_depth": int(c_deleg.get("remaining_depth") or 0),
            "remaining_children": int(c_deleg.get("remaining_children") or 0),
            "min_proof_requirement": str(ceiling.get("min_proof_requirement") or "turn_evidence"),
            "deadline_epoch_s": int(ceiling.get("deadline_epoch_s") or 0),
            "remaining_timeout_seconds": int(ceiling.get("remaining_timeout_seconds") or 0),
            "remaining_seats": int(ceiling.get("remaining_seats") or 0),
            "max_inflight": int(ceiling.get("max_inflight") or 0),
            "current_inflight": int(ceiling.get("current_inflight") or 0),
            "max_brief_bytes": int(ceiling.get("max_brief_bytes") or 0),
        },
        "now_epoch_s": int(auth_origin.get("now_epoch_s") or 0),
    }


def admit_workspec(spec: dict, auth_origin: dict, binary: str | None = None, expected_sha256: str | None = None) -> dict:
    """Validate `WorkSpec v1` and delegate admission/narrowing to the compiled Lean kernel."""
    try:
        meta = validate_workspec(spec)
    except CodecError as err:
        return {"decision": "reject", "error_code": err.code, "work_id": "", "domain_key": "", "spec_sha256": ""}
    params = _admit_params_from_spec(spec, auth_origin, has_unknown=meta["has_unknown_or_origin_field"])
    dec = decide_admit(params, binary=binary, expected_sha256=expected_sha256)
    if dec["decision"] == "admit":
        wid = compute_work_id(dec["domain_key"])
        return {
            "decision": "admit",
            "error_code": "",
            "work_id": wid,
            "domain_key": dec["domain_key"],
            "spec_sha256": meta["spec_sha256"],
        }
    return {
        "decision": "reject",
        "error_code": dec["error_code"],
        "work_id": "",
        "domain_key": "",
        "spec_sha256": meta["spec_sha256"],
    }


def evaluate_work_completion(
    *,
    proof_requirement: str,
    require_task_output: bool,
    turn_evidence: dict,
    expected_work_id: str,
    expected_session_id: str,
    expected_turn_num: int,
    expected_cmd_id: str,
    expected_prompt_sha256: str,
    expected_turn_nonce: str,
    verdict_verified: bool = False,
    landed_verified: bool = False,
    landing_dest_exact: bool = False,
    resolved_rev: str = "",
    work_cancelling_or_cancelled: bool = False,
    binary: str | None = None,
    expected_sha256: str | None = None,
) -> dict:
    """Verify turn-evidence binding and delegate completion policy to the compiled Lean kernel."""
    te = turn_evidence if isinstance(turn_evidence, dict) else {}
    binding_valid = (
        te.get("schema") == "turn_evidence.v1"
        and te.get("work_id") == expected_work_id
        and te.get("session_id") == expected_session_id
        and te.get("turn_num") == expected_turn_num
        and te.get("cmd_id") == expected_cmd_id
        and te.get("prompt_sha256") == expected_prompt_sha256
        and te.get("turn_nonce") == expected_turn_nonce
    )
    ev_sha = str(te.get("evidence_sha256") or "")
    ev_sha_valid = len(ev_sha) == 64 and all(c in "0123456789abcdef" for c in ev_sha)
    artifacts = te.get("fresh_artifacts") if isinstance(te.get("fresh_artifacts"), list) else []
    params = {
        "proof_requirement": str(proof_requirement),
        "require_task_output": bool(require_task_output),
        "classification": str(te.get("classification") or "unknown_outcome"),
        "exit_code": int(te.get("exit_code") if isinstance(te.get("exit_code"), int) else 1),
        "binding_valid": bool(binding_valid),
        "evidence_sha256_valid": bool(ev_sha_valid),
        "fresh_artifact_count": len(artifacts),
        "noop_reason_non_empty": bool(str(te.get("noop_reason") or "").strip()),
        "verdict_verified": bool(verdict_verified),
        "landed_verified": bool(landed_verified),
        "landing_dest_exact": bool(landing_dest_exact),
        "resolved_rev_non_empty": bool(str(resolved_rev or "").strip()),
        "work_cancelling_or_cancelled": bool(work_cancelling_or_cancelled),
    }
    return decide_completion(params, binary=binary, expected_sha256=expected_sha256)


class SubmissionStore:
    """Durable local submission state store backed by compiled Lean `exec.admission_step`."""

    def __init__(self, path: str | Path, binary: str | None = None, expected_sha256: str | None = None):
        self.path = Path(path)
        self.binary = binary
        self.expected_sha256 = expected_sha256

    def _load(self) -> dict:
        if not self.path.exists():
            return {"entries": {}}
        raw = self.path.read_text(encoding="utf-8")
        doc = parse_strict_json(raw)
        if not isinstance(doc, dict) or not isinstance(doc.get("entries"), dict):
            raise CodecError("unknown_field", "corrupt submission store")
        return doc

    def _save(self, doc: dict) -> None:
        _atomic_write_json(self.path, doc)

    def get(self, domain_key: str) -> dict | None:
        return self._load()["entries"].get(domain_key)

    def step(self, domain_key: str, spec_sha256: str, event: str, **event_fields) -> dict:
        doc = self._load()
        cur = doc["entries"].get(domain_key) or {
            "state": "not_submitted",
            "spec_sha256": spec_sha256,
            "work_id": "",
        }
        params = {
            "state": cur["state"],
            "stored_spec_sha256": cur["spec_sha256"],
            "stored_work_id": cur["work_id"],
            "event": event,
            **event_fields,
        }
        dec = decide_admission_step(params, binary=self.binary, expected_sha256=self.expected_sha256)
        doc["entries"][domain_key] = {
            "state": dec["next_state"],
            "spec_sha256": cur["spec_sha256"],
            "work_id": dec["work_id"] or cur["work_id"],
        }
        self._save(doc)
        return dec


class ReceiptStore:
    """Durable restart-persistent result receipt outbox & generation-fenced supervisor ack store."""

    def __init__(self, path: str | Path, binary: str | None = None, expected_sha256: str | None = None):
        self.path = Path(path)
        self.binary = binary
        self.expected_sha256 = expected_sha256

    def _load(self) -> dict:
        if not self.path.exists():
            return {"receipts": [], "cursors": {}, "acked_records": {}}
        raw = self.path.read_text(encoding="utf-8")
        doc = parse_strict_json(raw)
        if not isinstance(doc, dict) or not isinstance(doc.get("receipts"), list):
            raise CodecError("unknown_field", "corrupt receipt store")
        doc.setdefault("cursors", {})
        doc.setdefault("acked_records", {})
        return doc

    def _save(self, doc: dict) -> None:
        _atomic_write_json(self.path, doc)

    def record_receipt(
        self,
        *,
        work_id: str,
        operation_id: str,
        idempotency_key: str,
        origin: str,
        owner: str,
        parent_work_id: str,
        supervisor_id: str,
        supervisor_generation: int,
        terminal_state: str,
        consumed: bool,
        client_label: str,
        resolved_rev: str,
        proof: dict,
        artifacts: list[dict],
        error_code: str = "",
        summary: str = "",
    ) -> dict:
        doc = self._load()
        sup_key = f"{owner}:{supervisor_id}"
        existing_for_sup = [r for r in doc["receipts"] if f"{r['owner']}:{r['supervisor_id']}" == sup_key]
        seq = len(existing_for_sup) + 1
        ev_sha = str((proof or {}).get("evidence_sha256") or "")
        result_id = compute_result_id(work_id, seq, terminal_state, ev_sha)
        receipt = {
            "schema": "workspec.result.v1",
            "result_id": result_id,
            "work_id": work_id,
            "operation_id": operation_id,
            "idempotency_key": idempotency_key,
            "origin": origin,
            "owner": owner,
            "parent_work_id": parent_work_id,
            "supervisor_id": supervisor_id,
            "supervisor_generation": int(supervisor_generation),
            "seq": seq,
            "terminal_state": terminal_state,
            "consumed": bool(consumed),
            "client_label": client_label,
            "resolved_rev": resolved_rev,
            "proof": dict(proof),
            "artifacts": list(artifacts),
            "error_code": error_code,
            "summary": summary,
        }
        doc["receipts"].append(receipt)
        self._save(doc)
        return receipt

    def pending_for_supervisor(self, owner: str, supervisor_id: str) -> list[dict]:
        """Return all unacked receipts for `(owner, supervisor_id)` in contiguous `seq` order."""
        doc = self._load()
        sup_key = f"{owner}:{supervisor_id}"
        last_acked = int(doc["cursors"].get(sup_key, 0))
        pending = [
            r for r in doc["receipts"]
            if r["owner"] == owner and r["supervisor_id"] == supervisor_id and int(r["seq"]) > last_acked
        ]
        pending.sort(key=lambda r: int(r["seq"]))
        return pending

    def record_transport_wake(self, owner: str, supervisor_id: str, seq: int, active_supervisor_gen: int) -> dict:
        """Record a transport wake; Lean policy proves this NEVER marks the receipt acked."""
        doc = self._load()
        receipt = self._find_receipt(doc, owner, supervisor_id, seq)
        sup_key = f"{owner}:{supervisor_id}"
        last_acked = int(doc["cursors"].get(sup_key, 0))
        return decide_delivery_ack(
            {
                "receipt_supervisor": receipt["supervisor_id"],
                "receipt_supervisor_gen": int(receipt["supervisor_generation"]),
                "active_supervisor_gen": int(active_supervisor_gen),
                "receipt_seq": int(receipt["seq"]),
                "receipt_result_id": receipt["result_id"],
                "receipt_work_id": receipt["work_id"],
                "last_acked_seq": last_acked,
                "event": "transport_wake",
            },
            binary=self.binary,
            expected_sha256=self.expected_sha256,
        )

    def submit_ack(
        self,
        *,
        owner: str,
        ack_supervisor: str,
        ack_gen: int,
        active_supervisor_gen: int,
        ack_seq: int,
        ack_result_id: str,
        ack_work_id: str,
        disposition: str,
        target_supervisor: str | None = None,
    ) -> dict:
        """Submit an explicit supervisor ack; verified by compiled Lean `exec.delivery_ack`."""
        doc = self._load()
        sup = target_supervisor or ack_supervisor
        receipt = self._find_receipt(doc, owner, sup, ack_seq)
        sup_key = f"{owner}:{sup}"
        last_acked = int(doc["cursors"].get(sup_key, 0))
        committed = doc["acked_records"].get(f"{sup_key}:{ack_seq}") or {}
        dec = decide_delivery_ack(
            {
                "receipt_supervisor": receipt["supervisor_id"],
                "receipt_supervisor_gen": int(receipt["supervisor_generation"]),
                "active_supervisor_gen": int(active_supervisor_gen),
                "receipt_seq": int(receipt["seq"]),
                "receipt_result_id": receipt["result_id"],
                "receipt_work_id": receipt["work_id"],
                "last_acked_seq": last_acked,
                "committed_result_id": str(committed.get("result_id") or ""),
                "committed_work_id": str(committed.get("work_id") or ""),
                "committed_disposition": str(committed.get("disposition") or ""),
                "event": "supervisor_ack",
                "ack_supervisor": ack_supervisor,
                "ack_gen": int(ack_gen),
                "ack_seq": int(ack_seq),
                "ack_result_id": ack_result_id,
                "ack_work_id": ack_work_id,
                "disposition": disposition,
            },
            binary=self.binary,
            expected_sha256=self.expected_sha256,
        )
        if dec["acked"] and not dec["idempotent"]:
            doc["cursors"][sup_key] = dec["new_last_acked_seq"]
            doc["acked_records"][f"{sup_key}:{ack_seq}"] = {
                "result_id": ack_result_id,
                "work_id": ack_work_id,
                "disposition": disposition,
                "ack_gen": int(ack_gen),
            }
            self._save(doc)
        return dec

    @staticmethod
    def _find_receipt(doc: dict, owner: str, supervisor_id: str, seq: int) -> dict:
        for r in doc["receipts"]:
            if r["owner"] == owner and r["supervisor_id"] == supervisor_id and int(r["seq"]) == int(seq):
                return r
        raise CodecError("invalid_ack_sequence", "receipt not found for supervisor and seq")
