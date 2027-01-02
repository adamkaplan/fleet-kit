#!/usr/bin/env python3
"""Offline stdlib JSON-RPC 2.0 test fixture for `fleet-generic-exec-kernel` on clean checkouts/CI.

Used ONLY by unit tests when no compiled Lean `fleet-generic-exec-kernel` binary is present;
production code (`fleetkit/exec_client/kernel.py`) NEVER falls back to this fixture.
"""
import json
import re
import sys
from pathlib import Path

_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_EFFECT_RANK = {"read_only": 0, "artifact_only": 1, "workspace_write": 2, "land_gated": 3}
_REPO_RANK = {"read": 0, "write": 1}
_LAND_RANK = {"none": 0, "verify_only": 1, "branch_gated": 2, "main_gated": 3}
_PREVIEW_RANK = {"none": 0, "read": 1}
_EGRESS_RANK = {"read_only": 0, "standard": 1}
_GH_API_RANK = {"none": 0, "read": 1, "write": 2}
_PROOF_RANK = {"turn_evidence": 0, "verify_verdict": 1, "landed_commit": 2}
_ACTIVE_PARENT = frozenset({"admitted", "running"})
_VALID_PARENT = frozenset({"admitted", "running", "cancelling", "indeterminate", "done", "failed", "cancelled"})
_VALID_SUB_STATE = frozenset({"not_submitted", "transport_queued", "admitted", "indeterminate", "rejected"})
_VALID_CLASS = frozenset({"consumed_with_output", "consumed_valid_noop", "failed_after_consumption", "failed_execution", "unknown_outcome"})
_VALID_DISP = frozenset({"accepted", "relaunch_requested", "escalated", "retired"})

_VECTOR_PATH = Path(__file__).resolve().parents[2] / "fsm" / "generic-exec-kernel" / "vectors.json"
try:
    _VECTORS = json.loads(_VECTOR_PATH.read_text(encoding="utf-8"))["vectors"]
except (OSError, ValueError, KeyError):
    _VECTORS = []


def _vector_result(method, params):
    """Exact checked-in golden-vector oracle for newly joined Lean methods."""
    for vector in _VECTORS:
        if vector.get("method") == method and vector.get("params") == params:
            return dict(vector["expected"])
    return None


def _lp(s):
    return f"{len(s)}:{s}"


def _handle_admit(p):
    origin = p["origin"]
    if origin not in ("direct", "delegated"):
        raise ValueError(f"invalid origin: {origin}")
    ec, ra, lp_ = p["effect_class"], p["repo_access"], p["landing_policy"]
    pa, ep, pr = p["preview_access"], p["egress_profile"], p["proof_requirement"]
    gh_api = p.get("github_api_access", "none")
    pstate = p.get("parent_state", "running")
    c = p["ceiling"]
    c_gh_api = c.get("github_api_access", "none")
    for val, tbl, name in (
        (ec, _EFFECT_RANK, "effect_class"), (c["effect_class"], _EFFECT_RANK, "ceiling.effect_class"),
        (ra, _REPO_RANK, "repo_access"), (c["repo_access"], _REPO_RANK, "ceiling.repo_access"),
        (lp_, _LAND_RANK, "landing_policy"), (c["landing_policy"], _LAND_RANK, "ceiling.landing_policy"),
        (pa, _PREVIEW_RANK, "preview_access"), (c["preview_access"], _PREVIEW_RANK, "ceiling.preview_access"),
        (ep, _EGRESS_RANK, "egress_profile"), (c["egress_profile"], _EGRESS_RANK, "ceiling.egress_profile"),
        (gh_api, _GH_API_RANK, "github_api_access"), (c_gh_api, _GH_API_RANK, "ceiling.github_api_access"),
        (pr, _PROOF_RANK, "proof_requirement"), (c["min_proof_requirement"], _PROOF_RANK, "ceiling.min_proof_requirement"),
    ):
        if val not in tbl:
            raise ValueError(f"invalid {name}: {val}")
    if pstate not in _VALID_PARENT:
        raise ValueError(f"invalid parent_state: {pstate}")

    def rej(code):
        return {"decision": "reject", "domain_key": "", "error_code": code}

    if p["schema"] != "workspec.v1":
        return rej("invalid_schema_version")
    if p.get("has_unknown_or_origin_field", False):
        return rej("unknown_field")
    if not (p["operation_id"] and p["idempotency_key"] and p["repo"] and p["ref"] and p["owner"]):
        return rej("missing_required_field")
    if origin == "direct" and not p.get("caller_id"):
        return rej("unauthorized_origin")
    if origin == "delegated" and not p.get("parent_work_id"):
        return rej("unauthorized_origin")
    if not _SHA_RE.fullmatch(p["brief_sha256"]) or not p["brief_digest_matches"]:
        return rej("invalid_brief_digest")
    if origin == "delegated" and pstate not in _ACTIVE_PARENT:
        return rej("parent_not_active")
    hint = p.get("supervisor_hint_target", "")
    if origin == "direct" and hint and hint not in (p.get("allowed_supervisors") or []):
        return rej("unauthorized_origin")
    if p["repo"] not in (p.get("allowed_repos") or []):
        return rej("unauthorized_origin")
    if _EFFECT_RANK[ec] > _EFFECT_RANK[c["effect_class"]]:
        return rej("authority_widening")
    if _REPO_RANK[ra] > _REPO_RANK[c["repo_access"]]:
        return rej("authority_widening")
    gated = lp_ in ("branch_gated", "main_gated")
    read_like = ec in ("read_only", "artifact_only")
    branch = p.get("branch", "")
    dest = p.get("landing_destination", "")
    if read_like and (ra != "read" or branch or gated):
        return rej("authority_widening")
    if _LAND_RANK[lp_] > _LAND_RANK[c["landing_policy"]]:
        return rej("authority_widening")
    if gated and (ra != "write" or ec != "land_gated"):
        return rej("landing_gate_bypass_forbidden")
    if gated and (not dest or dest not in (p.get("allowed_landing_destinations") or [])):
        return rej("landing_gate_bypass_forbidden")
    if not gated and dest:
        return rej("landing_gate_bypass_forbidden")
    if _PREVIEW_RANK[pa] > _PREVIEW_RANK[c["preview_access"]]:
        return rej("authority_widening")
    if _EGRESS_RANK[ep] > _EGRESS_RANK[c["egress_profile"]]:
        return rej("authority_widening")
    if _GH_API_RANK[gh_api] > _GH_API_RANK[c_gh_api]:
        return rej("authority_widening")
    d_allow, d_depth, d_ch = bool(p["delegation_allowed"]), int(p["delegation_max_depth"]), int(p["delegation_max_children"])
    if not d_allow and (d_depth != 0 or d_ch != 0):
        return rej("delegation_forbidden")
    if origin == "delegated" and (not c["delegation_allowed"] or int(c["remaining_depth"]) == 0):
        return rej("delegation_forbidden")
    if origin == "delegated" and int(c["remaining_children"]) == 0:
        return rej("quota_exceeded")
    if d_allow and not c["delegation_allowed"]:
        return rej("delegation_forbidden")
    if d_allow and origin == "direct" and (d_depth > int(c["remaining_depth"]) or d_ch > int(c["remaining_children"])):
        return rej("delegation_forbidden")
    if d_allow and origin == "delegated" and (d_depth >= int(c["remaining_depth"]) or d_ch > int(c["remaining_children"])):
        return rej("delegation_forbidden")
    if _PROOF_RANK[pr] < _PROOF_RANK[c["min_proof_requirement"]]:
        return rej("proof_downgrade_forbidden")
    if lp_ == "verify_only" and _PROOF_RANK[pr] < _PROOF_RANK["verify_verdict"]:
        return rej("proof_downgrade_forbidden")
    if gated and pr != "landed_commit":
        return rej("proof_downgrade_forbidden")
    now_s, dl, to_s = int(p["now_epoch_s"]), int(p["deadline_epoch_s"]), int(p["timeout_seconds"])
    if dl <= now_s or dl > int(c["deadline_epoch_s"]):
        return rej("deadline_widening")
    if to_s == 0 or to_s > int(c["remaining_timeout_seconds"]) or to_s > (dl - now_s):
        return rej("deadline_widening")
    seats, mbb, bbytes = int(p["max_seats"]), int(p["max_brief_bytes"]), int(p["brief_bytes"])
    if seats == 0 or seats > int(c["remaining_seats"]) or int(c["current_inflight"]) + seats > int(c["max_inflight"]):
        return rej("quota_exceeded")
    if mbb == 0 or mbb > int(c["max_brief_bytes"]) or bbytes > mbb:
        return rej("quota_exceeded")
    if "has_child_ceiling" in p:
        if not isinstance(p["has_child_ceiling"], bool):
            raise ValueError("has_child_ceiling must be a boolean")
        has_cc = p["has_child_ceiling"]
    else:
        has_cc = False
    if not has_cc and "child_ceiling" in p:
        raise ValueError("child_ceiling present without has_child_ceiling=true")
    if has_cc:
        if not d_allow:
            return rej("delegation_forbidden")
        cc = p.get("child_ceiling") or {}
        cc_ec = cc["effect_class"]
        cc_ra = cc["repo_access"]
        cc_lp = cc["landing_policy"]
        cc_pa = cc["preview_access"]
        cc_ep = cc["egress_profile"]
        cc_gh = cc.get("github_api_access", "none")
        cc_dests = list(cc.get("allowed_landing_destinations") or [])
        cc_gated = cc_lp in ("branch_gated", "main_gated")
        if cc_ec in ("read_only", "artifact_only") and (cc_ra != "read" or cc_gated):
            return rej("authority_widening")
        if cc_gated and (cc_ra != "write" or cc_ec != "land_gated" or not cc_dests):
            return rej("landing_gate_bypass_forbidden")
        if not cc_gated and cc_dests:
            return rej("landing_gate_bypass_forbidden")
        if any(d not in (p["allowed_landing_destinations"] or []) for d in cc_dests):
            return rej("landing_gate_bypass_forbidden")
        if (
            _EFFECT_RANK[cc_ec] > _EFFECT_RANK[c["effect_class"]]
            or _REPO_RANK[cc_ra] > _REPO_RANK[c["repo_access"]]
            or _LAND_RANK[cc_lp] > _LAND_RANK[c["landing_policy"]]
            or _PREVIEW_RANK[cc_pa] > _PREVIEW_RANK[c["preview_access"]]
            or _EGRESS_RANK[cc_ep] > _EGRESS_RANK[c["egress_profile"]]
            or _GH_API_RANK[cc_gh] > _GH_API_RANK[c.get("github_api_access", "none")]
        ):
            return rej("authority_widening")
    scope_key = p["caller_id"] if origin == "direct" else p["parent_work_id"]
    dk = f"{origin}:{_lp(p['owner'])}:{_lp(scope_key)}:{_lp(p['idempotency_key'])}"
    return {"decision": "admit", "domain_key": dk, "error_code": ""}


def _handle_admission_step(p):
    st = p["state"]
    if st not in _VALID_SUB_STATE:
        raise ValueError(f"invalid state: {st}")
    sha = p.get("stored_spec_sha256", "")
    wid = p.get("stored_work_id", "")
    ev = p["event"]
    if ev == "queue_enqueued":
        if st in ("not_submitted", "transport_queued"):
            return {"next_state": "transport_queued", "action": "queued_not_admitted", "error_code": "", "work_id": "", "allow_new_execution": False}
        return {"next_state": st, "action": "reject", "error_code": "invalid_state_transition", "work_id": wid, "allow_new_execution": False}
    if ev == "durable_admitted":
        nwid = p["work_id"]
        if not nwid:
            return {"next_state": "indeterminate", "action": "indeterminate", "error_code": "missing_required_field", "work_id": "", "allow_new_execution": False}
        if st in ("not_submitted", "transport_queued"):
            return {"next_state": "admitted", "action": "admit", "error_code": "", "work_id": nwid, "allow_new_execution": True}
        if st == "admitted" and nwid == wid:
            return {"next_state": "admitted", "action": "idempotent_replay", "error_code": "", "work_id": nwid, "allow_new_execution": False}
        return {"next_state": st, "action": "reject", "error_code": "invalid_state_transition", "work_id": wid, "allow_new_execution": False}
    if ev == "durable_rejected":
        code = str(p.get("error_code") or "") or "unknown_field"
        if st in ("not_submitted", "transport_queued", "indeterminate"):
            return {"next_state": "rejected", "action": "reject", "error_code": code, "work_id": "", "allow_new_execution": False}
        return {"next_state": st, "action": "reject", "error_code": "invalid_state_transition", "work_id": wid, "allow_new_execution": False}
    if ev == "local_pre_send_rejected":
        code = str(p.get("error_code") or "") or "commissioning_refused"
        if st == "not_submitted":
            return {"next_state": "rejected", "action": "reject", "error_code": code, "work_id": "", "allow_new_execution": False}
        return {"next_state": st, "action": "reject", "error_code": "invalid_state_transition", "work_id": wid, "allow_new_execution": False}
    if ev == "retryable_rejected":
        code = str(p.get("error_code") or "") or "quota_exceeded"
        if st in ("not_submitted", "transport_queued"):
            return {"next_state": "not_submitted", "action": "retryable_reject", "error_code": code, "work_id": "", "allow_new_execution": False}
        return {"next_state": st, "action": "reject", "error_code": "invalid_state_transition", "work_id": wid, "allow_new_execution": False}
    if ev == "reply_lost":
        if st in ("not_submitted", "transport_queued"):
            return {"next_state": "indeterminate", "action": "indeterminate", "error_code": "ambiguous_dispatch_no_replay", "work_id": "", "allow_new_execution": False}
        return {"next_state": st, "action": "unchanged", "error_code": "", "work_id": wid, "allow_new_execution": False}
    if ev == "submit_retry":
        inc = p["incoming_spec_sha256"]
        if st == "not_submitted":
            return {"next_state": "not_submitted", "action": "allow_initial_submit", "error_code": "", "work_id": "", "allow_new_execution": True}
        if st in ("transport_queued", "indeterminate"):
            return {"next_state": "indeterminate", "action": "reject", "error_code": "ambiguous_dispatch_no_replay", "work_id": "", "allow_new_execution": False}
        if st == "admitted":
            if inc == sha:
                return {"next_state": "admitted", "action": "idempotent_replay", "error_code": "", "work_id": wid, "allow_new_execution": False}
            return {"next_state": "admitted", "action": "reject", "error_code": "spec_digest_mismatch", "work_id": wid, "allow_new_execution": False}
        return {"next_state": "rejected", "action": "reject", "error_code": "invalid_state_transition", "work_id": "", "allow_new_execution": False}
    if ev == "lookup_confirmed":
        fwid, fsha = p["work_id"], p["found_spec_sha256"]
        if st in ("indeterminate", "transport_queued"):
            if fwid and fsha == sha:
                return {"next_state": "admitted", "action": "recovered_admitted", "error_code": "", "work_id": fwid, "allow_new_execution": False}
            if fwid and fsha != sha:
                return {"next_state": "indeterminate", "action": "reject", "error_code": "spec_digest_mismatch", "work_id": "", "allow_new_execution": False}
            return {"next_state": "indeterminate", "action": "remain_indeterminate", "error_code": "ambiguous_dispatch_no_replay", "work_id": "", "allow_new_execution": False}
        return {"next_state": st, "action": "unchanged", "error_code": "", "work_id": wid, "allow_new_execution": False}
    if ev == "lookup_absent_or_unknown":
        if st in ("indeterminate", "transport_queued"):
            return {"next_state": "indeterminate", "action": "remain_indeterminate", "error_code": "ambiguous_dispatch_no_replay", "work_id": "", "allow_new_execution": False}
        return {"next_state": st, "action": "unchanged", "error_code": "", "work_id": wid, "allow_new_execution": False}
    if ev == "stored_observation":
        expected_idem = str(p.get("expected_idempotency_key") or "")
        lookup_status = str(p.get("lookup_status") or "not_requested")
        lookup_idem = str(p.get("lookup_idempotency_key") or "")
        lookup_wid = str(p.get("work_id") or "")
        found_sha = str(p.get("found_spec_sha256") or "")
        if st == "rejected":
            code = str(p.get("stored_error_code") or "rejected")
            return {"next_state": "rejected", "action": "stored_rejected", "error_code": code, "work_id": "", "allow_new_execution": False}
        if st == "admitted":
            if not wid:
                return {"next_state": "admitted", "action": "reject", "error_code": "missing_work_id", "work_id": "", "allow_new_execution": False}
            return {"next_state": "admitted", "action": "stored_admitted", "error_code": "", "work_id": wid, "allow_new_execution": False}
        if st == "not_submitted":
            return {"next_state": "not_submitted", "action": "remain_not_submitted", "error_code": "", "work_id": "", "allow_new_execution": False}
        if lookup_status == "not_requested":
            return {"next_state": st, "action": "lookup_required", "error_code": "", "work_id": "", "allow_new_execution": False}
        if expected_idem and lookup_idem != expected_idem:
            return {"next_state": "indeterminate", "action": "reject", "error_code": "idempotency_key_mismatch", "work_id": "", "allow_new_execution": False}
        if lookup_status == "admitted":
            if not lookup_wid:
                return {"next_state": "indeterminate", "action": "reject", "error_code": "missing_work_id", "work_id": "", "allow_new_execution": False}
            if found_sha != sha:
                return {"next_state": "indeterminate", "action": "reject", "error_code": "spec_digest_mismatch", "work_id": "", "allow_new_execution": False}
            return {"next_state": "admitted", "action": "recovered_admitted", "error_code": "", "work_id": lookup_wid, "allow_new_execution": False}
        if lookup_status == "rejected":
            code = str(p.get("lookup_error_code") or "rejected")
            return {"next_state": "rejected", "action": "stored_lookup_rejected", "error_code": code, "work_id": "", "allow_new_execution": False}
        return {"next_state": "indeterminate", "action": "remain_indeterminate", "error_code": "ambiguous_dispatch_no_replay", "work_id": "", "allow_new_execution": False}
    raise ValueError(f"invalid event: {ev}")


def _handle_completion(p):
    pr = p["proof_requirement"]
    cl = p["classification"]
    if pr not in _PROOF_RANK or cl not in _VALID_CLASS:
        raise ValueError("invalid proof_requirement or classification")
    if not p["binding_valid"] or not p["evidence_sha256_valid"]:
        return {"terminal_state": "failed", "proof_satisfied": False, "consumed": False, "publish_artifacts": False, "error_code": "proof_missing_or_invalid"}
    if cl == "unknown_outcome":
        return {"terminal_state": "indeterminate", "proof_satisfied": False, "consumed": False, "publish_artifacts": False, "error_code": "proof_missing_or_invalid"}
    if cl == "failed_after_consumption":
        return {"terminal_state": "failed", "proof_satisfied": False, "consumed": True, "publish_artifacts": False, "error_code": "failed_after_consumption"}
    if cl == "failed_execution":
        return {"terminal_state": "failed", "proof_satisfied": False, "consumed": False, "publish_artifacts": False, "error_code": "failed_execution"}
    if cl == "consumed_valid_noop":
        if not p.get("noop_reason_non_empty", False) or pr != "turn_evidence" or p.get("require_task_output", True):
            return {"terminal_state": "failed", "proof_satisfied": False, "consumed": True, "publish_artifacts": False, "error_code": "proof_missing_or_invalid"}
        return {"terminal_state": "done", "proof_satisfied": True, "consumed": True, "publish_artifacts": False, "error_code": ""}
    if int(p["exit_code"]) != 0 or int(p["fresh_artifact_count"]) == 0:
        return {"terminal_state": "failed", "proof_satisfied": False, "consumed": True, "publish_artifacts": False, "error_code": "proof_missing_or_invalid"}
    if pr == "turn_evidence":
        return {"terminal_state": "done", "proof_satisfied": True, "consumed": True, "publish_artifacts": True, "error_code": ""}
    if pr == "verify_verdict":
        if p.get("verdict_verified", False) and p.get("resolved_rev_non_empty", False):
            return {"terminal_state": "done", "proof_satisfied": True, "consumed": True, "publish_artifacts": True, "error_code": ""}
        return {"terminal_state": "failed", "proof_satisfied": False, "consumed": True, "publish_artifacts": False, "error_code": "proof_missing_or_invalid"}
    if (not p.get("work_cancelling_or_cancelled", False)) and p.get("landed_verified", False) and p.get("landing_dest_exact", False) and p.get("resolved_rev_non_empty", False):
        return {"terminal_state": "done", "proof_satisfied": True, "consumed": True, "publish_artifacts": True, "error_code": ""}
    return {"terminal_state": "failed", "proof_satisfied": False, "consumed": True, "publish_artifacts": False, "error_code": "proof_missing_or_invalid"}


def _handle_delivery_ack(p):
    ev = p["event"]
    lseq = int(p["last_acked_seq"])
    if ev == "transport_wake":
        return {"acked": False, "idempotent": False, "new_last_acked_seq": lseq, "error_code": ""}
    if ev != "supervisor_ack":
        raise ValueError(f"invalid event: {ev}")
    rsup, asup = p["receipt_supervisor"], p["ack_supervisor"]
    rgen, cgen, agen = int(p["receipt_supervisor_gen"]), int(p["active_supervisor_gen"]), int(p["ack_gen"])
    rseq, aseq = int(p["receipt_seq"]), int(p["ack_seq"])
    arid, awid, disp = p["ack_result_id"], p["ack_work_id"], p["disposition"]
    if not rsup or asup != rsup:
        return {"acked": False, "idempotent": False, "new_last_acked_seq": lseq, "error_code": "unauthorized_origin"}
    if disp not in _VALID_DISP:
        return {"acked": False, "idempotent": False, "new_last_acked_seq": lseq, "error_code": "invalid_ack_sequence"}
    if cgen < rgen or agen != cgen:
        return {"acked": False, "idempotent": False, "new_last_acked_seq": lseq, "error_code": "stale_supervisor_generation"}
    if aseq == 0 or aseq > rseq:
        return {"acked": False, "idempotent": False, "new_last_acked_seq": lseq, "error_code": "invalid_ack_sequence"}
    if aseq <= lseq:
        if arid == p.get("committed_result_id", "") and awid == p.get("committed_work_id", "") and disp == p.get("committed_disposition", ""):
            return {"acked": True, "idempotent": True, "new_last_acked_seq": lseq, "error_code": ""}
        return {"acked": False, "idempotent": False, "new_last_acked_seq": lseq, "error_code": "ack_conflict"}
    if aseq == lseq + 1:
        if arid == p.get("receipt_result_id", "") and awid == p.get("receipt_work_id", "") and arid and awid:
            return {"acked": True, "idempotent": False, "new_last_acked_seq": aseq, "error_code": ""}
        return {"acked": False, "idempotent": False, "new_last_acked_seq": lseq, "error_code": "ack_conflict"}
    return {"acked": False, "idempotent": False, "new_last_acked_seq": lseq, "error_code": "invalid_ack_sequence"}


def _handle_supervisor_register(p):
    auth = bool(p["requester_authorized"])
    has_ex = bool(p["has_existing"])
    cgen = int(p["current_gen"])
    crid = str(p.get("current_registration_id") or "")
    rrid = str(p["request_registration_id"])
    is_replaced = bool(p.get("is_replaced_registration_id", False))
    takeover = bool(p.get("takeover", False))
    exp_raw = p.get("expected_generation")
    has_exp = exp_raw is not None
    exp_gen = int(exp_raw) if has_exp else 0
    if not auth:
        return {"decision": "reject", "active_generation": cgen, "new_registration_id": crid, "error_code": "unauthorized_origin", "takeover_applied": False}
    if not rrid:
        return {"decision": "reject", "active_generation": cgen, "new_registration_id": crid, "error_code": "missing_required_field", "takeover_applied": False}
    if is_replaced:
        return {"decision": "reject", "active_generation": cgen, "new_registration_id": crid, "error_code": "stale_supervisor_generation", "takeover_applied": False}
    if not has_ex:
        if takeover:
            return {"decision": "reject", "active_generation": 0, "new_registration_id": "", "error_code": "stale_supervisor_generation", "takeover_applied": False}
        return {"decision": "registered", "active_generation": 1, "new_registration_id": rrid, "error_code": "", "takeover_applied": False}
    if rrid == crid:
        return {"decision": "idempotent_registered", "active_generation": cgen, "new_registration_id": crid, "error_code": "", "takeover_applied": False}
    if not takeover:
        return {"decision": "reject", "active_generation": cgen, "new_registration_id": crid, "error_code": "supervisor_already_registered", "takeover_applied": False}
    if has_exp and exp_gen == cgen:
        return {"decision": "registered", "active_generation": cgen + 1, "new_registration_id": rrid, "error_code": "", "takeover_applied": True}
    return {"decision": "reject", "active_generation": cgen, "new_registration_id": crid, "error_code": "stale_supervisor_generation", "takeover_applied": False}


def _handle_cancel_step(p):
    st = str(p.get("state") or "active")
    if st not in ("active", "cancelling", "cancel_unknown", "cancelled", "terminal_preserved"):
        raise ValueError(f"invalid cancel_state: {st}")
    if st == "cancelled":
        return {"next_state": "cancelled", "mark_record_cancelled": True, "allow_remove_record": True, "label": "cancelled", "error_code": ""}
    if st == "terminal_preserved":
        return {"next_state": "terminal_preserved", "mark_record_cancelled": False, "allow_remove_record": True, "label": "finished", "error_code": ""}
    ev = p["event"]
    if ev == "cancel_reply_lost":
        return {"next_state": "cancel_unknown", "mark_record_cancelled": False, "allow_remove_record": False, "label": "unknown", "error_code": "cancel_outcome_unknown"}
    if ev == "cancel_rejected":
        code = str(p.get("error_code") or "") or "unauthorized_origin"
        return {"next_state": st, "mark_record_cancelled": False, "allow_remove_record": False, "label": "unknown", "error_code": code}
    if ev == "cancel_confirmed":
        ps = str(p["platform_state"])
        tp = bool(p.get("terminal_preserved", False))
        if ps == "cancelled":
            return {"next_state": "cancelled", "mark_record_cancelled": True, "allow_remove_record": True, "label": "cancelled", "error_code": ""}
        if tp and ps == "done":
            return {"next_state": "terminal_preserved", "mark_record_cancelled": False, "allow_remove_record": True, "label": "finished", "error_code": ""}
        if tp and ps == "failed":
            return {"next_state": "terminal_preserved", "mark_record_cancelled": False, "allow_remove_record": True, "label": "failed", "error_code": ""}
        if ps == "cancelling":
            return {"next_state": "cancelling", "mark_record_cancelled": False, "allow_remove_record": False, "label": "cancelling", "error_code": ""}
        return {"next_state": "cancel_unknown", "mark_record_cancelled": False, "allow_remove_record": False, "label": "unknown", "error_code": "invalid_state_transition"}
    if ev == "lookup_observed":
        ls = str(p["lookup_status"])
        ps = str(p.get("platform_state") or "")
        if ls != "admitted":
            return {"next_state": "cancel_unknown", "mark_record_cancelled": False, "allow_remove_record": False, "label": "unknown", "error_code": "cancel_outcome_unknown"}
        if ps == "cancelled":
            return {"next_state": "cancelled", "mark_record_cancelled": True, "allow_remove_record": True, "label": "cancelled", "error_code": ""}
        if ps == "done":
            return {"next_state": "terminal_preserved", "mark_record_cancelled": False, "allow_remove_record": True, "label": "finished", "error_code": ""}
        if ps == "failed":
            return {"next_state": "terminal_preserved", "mark_record_cancelled": False, "allow_remove_record": True, "label": "failed", "error_code": ""}
        if ps == "cancelling":
            return {"next_state": "cancelling", "mark_record_cancelled": False, "allow_remove_record": False, "label": "cancelling", "error_code": ""}
        if ps in ("admitted", "running"):
            return {"next_state": "active", "mark_record_cancelled": False, "allow_remove_record": False, "label": "running", "error_code": ""}
        return {"next_state": "cancel_unknown", "mark_record_cancelled": False, "allow_remove_record": False, "label": "unknown", "error_code": "cancel_outcome_unknown"}
    raise ValueError(f"invalid cancel event: {ev}")


def _handle_observe_state(p):
    ls = str(p.get("lookup_status") or "pending_or_unknown")
    ps = str(p.get("platform_state") or "")
    has_r = bool(p.get("has_receipt", False))
    rts = str(p.get("receipt_terminal_state") or "")
    rps = bool(p.get("receipt_proof_satisfied", False))
    if has_r:
        if rts == "done":
            return {"status_word": "finished" if rps else "failed", "is_terminal": True}
        if rts == "failed":
            return {"status_word": "failed", "is_terminal": True}
        if rts == "cancelled":
            return {"status_word": "cancelled", "is_terminal": True}
        return {"status_word": "unknown", "is_terminal": False}
    if ls == "rejected":
        return {"status_word": "rejected", "is_terminal": True}
    if ls != "admitted":
        return {"status_word": "unknown", "is_terminal": False}
    if ps in ("admitted", "running", "cancelling"):
        return {"status_word": "running", "is_terminal": False}
    if ps == "done":
        return {"status_word": "finished", "is_terminal": True}
    if ps == "failed":
        return {"status_word": "failed", "is_terminal": True}
    if ps == "cancelled":
        return {"status_word": "cancelled", "is_terminal": True}
    return {"status_word": "unknown", "is_terminal": False}


def _handle_commission(p):
    exact = _vector_result("exec.commission_check", p)
    if exact is not None:
        return exact

    required = (
        "authenticated_principal_id", "approver_id", "author_id", "assessor_id", "approval_id",
        "assessment_id", "approved_assessment_id", "requested_deliverable_rev",
        "approved_deliverable_rev", "assessed_deliverable_rev", "requested_plan_rev",
        "approved_plan_rev", "assessed_plan_rev", "requested_criteria_rev",
        "approved_criteria_rev", "assessed_criteria_rev",
    )
    if any(not str(p.get(key) or "") for key in required):
        return {"eligible": False, "error_code": "missing_required_field"}
    checks = (
        (p["approver_id"] != p["authenticated_principal_id"], "approver_principal_mismatch"),
        (p["author_id"] == p["approver_id"], "author_approver_conflict"),
        (p["assessor_id"] in (p["author_id"], p["approver_id"]), "assessor_not_independent"),
        (bool(p["approval_revoked"]), "approval_revoked"),
        (int(p["approval_expires_epoch_s"]) <= int(p["now_epoch_s"]), "approval_stale"),
        (p["assessment_verdict"] != "pass", "assessment_not_passed"),
        (p["approved_assessment_id"] != p["assessment_id"], "assessment_binding_mismatch"),
        (p["requested_deliverable_rev"] != p["approved_deliverable_rev"] or p["requested_deliverable_rev"] != p["assessed_deliverable_rev"], "deliverable_revision_mismatch"),
        (p["requested_plan_rev"] != p["approved_plan_rev"] or p["requested_plan_rev"] != p["assessed_plan_rev"], "plan_revision_mismatch"),
        (p["requested_criteria_rev"] != p["approved_criteria_rev"] or p["requested_criteria_rev"] != p["assessed_criteria_rev"], "criteria_revision_mismatch"),
        (bool(p["delegation_enabled"]) and not bool(p["delegation_supported"]), "unsupported_delegation"),
    )
    for bad, code in checks:
        if bad:
            return {"eligible": False, "error_code": code}
    writes = p["repo_access"] == "write" or p["effect_class"] in ("workspace_write", "land_gated")
    gated = p["landing_policy"] in ("main_gated", "branch_gated")
    if writes and not gated:
        return {"eligible": False, "error_code": "workspace_only_coding_refused"}
    if gated and not p["selected_landing_destination"]:
        return {"eligible": False, "error_code": "missing_landing_destination"}
    if writes and not p["selected_branch"]:
        return {"eligible": False, "error_code": "missing_branch"}
    if p["deliverable_kind"] == "report":
        ok = (
            p["effect_class"] in ("read_only", "artifact_only") and p["repo_access"] == "read"
            and p["landing_policy"] == "none" and not p["selected_branch"]
            and not p["selected_landing_destination"] and p["proof_requirement"] == "turn_evidence"
        )
        return {"eligible": ok, "error_code": "" if ok else "contradictory_proof"}
    if not p["repo_landing_available"]:
        return {"eligible": False, "error_code": "required_landed_code_unavailable"}
    ok = (
        p["effect_class"] == "land_gated" and p["repo_access"] == "write" and gated
        and p["selected_branch"] and p["selected_landing_destination"]
        and p["proof_requirement"] == "landed_commit"
    )
    return {"eligible": bool(ok), "error_code": "" if ok else "contradictory_proof"}


def _handle_mandate_commission(p):
    exact = _vector_result("exec.mandate_commission_check", p)
    if exact is not None:
        return exact

    def refused(code):
        return {"eligible": False, "mandate_id": "", "grant_version": 0, "error_code": code}

    mid, ver = p["mandate_id"], int(p["grant_version"])
    if p["lookup"] == "unreadable":
        return refused("mandate_unreadable")
    if p["lookup"] == "absent":
        return refused("mandate_absent")
    for event in p["events"]:
        if event.get("kind") == "withdrawn" and event.get("mandate_id") == mid and int(event.get("grant_version") or 0) == ver:
            return refused("mandate_withdrawn")
    issued = [event.get("record") for event in p["events"]
              if event.get("kind") == "issued" and event.get("record", {}).get("mandate_id") == mid
              and int(event.get("record", {}).get("grant_version") or 0) == ver]
    if not issued:
        return refused("mandate_absent")
    rec = issued[0]
    if any(event.get("kind") == "issued" and event.get("record", {}).get("mandate_id") == mid
           and int(event.get("record", {}).get("grant_version") or 0) > ver for event in p["events"]):
        return refused("mandate_superseded")
    ceiling = rec.get("ceiling") or {}
    if int(ceiling.get("deadline_epoch_s") or 0) <= int(p["base"]["now_epoch_s"]):
        return refused("mandate_expired")
    if p.get("action_held"):
        return refused("action_held")
    if not p["base"]["approver_id"] or not p["commissioner_id"] or not p["mode_chooser_id"]:
        return refused("missing_actor_id")
    if p["base"]["approver_id"] != rec["granted_approve_actor"]:
        return refused("unauthorized_approver")
    if p["commissioner_id"] != rec["granted_commission_actor"]:
        return refused("unauthorized_commissioner")
    if p["mode_chooser_id"] != rec["granted_choose_mode_actor"]:
        return refused("unauthorized_mode_chooser")
    if p["base"]["approval_id"] != f"{mid}:{ver}":
        return refused("approval_id_mismatch")
    if not p["requested_goal_rev"] or p["requested_goal_rev"] != rec["goal_rev"]:
        return refused("goal_revision_mismatch")
    if not all((rec.get("mandate_repo"), int(rec.get("mandate_issue") or 0), rec.get("source_body_sha256"),
                p.get("requested_source_repo"), int(p.get("requested_source_issue") or 0), p.get("requested_source_body_sha256"))) or not (
        p["requested_source_repo"] == rec["mandate_repo"]
        and int(p["requested_source_issue"]) == int(rec["mandate_issue"])
        and p["requested_source_body_sha256"] == rec["source_body_sha256"]
        and p.get("requested_snapshot_sha256", "") == rec.get("snapshot_sha256", "")
    ):
        return refused("mandate_source_binding_mismatch")
    if p["base"]["deliverable_kind"] != rec["deliverable_kind"]:
        return refused("deliverable_kind_mismatch")
    if (p["base"]["approved_plan_rev"] != rec.get("plan_rev", "")
            or p["base"]["approved_criteria_rev"] != rec["criteria_rev"]
            or p["base"]["approved_deliverable_rev"] != rec["delivery_rev"]):
        return refused("mandate_revision_mismatch")
    if p["base"]["deliverable_kind"] == "required_landed_code" and p["base"]["landing_policy"] != ceiling.get("landing_policy"):
        return refused("landing_policy_mismatch")
    if p["base"].get("delegation_enabled") and not p["base"].get("delegation_supported"):
        return refused("unsupported_delegation")

    exceeds = (
        p["requested_tenant_id"] != rec["tenant_id"] or p["requested_environment"] != rec["environment"]
        or _EFFECT_RANK[p["base"]["effect_class"]] > _EFFECT_RANK[ceiling["effect_class"]]
        or _REPO_RANK[p["base"]["repo_access"]] > _REPO_RANK[ceiling["repo_access"]]
        or _LAND_RANK[p["base"]["landing_policy"]] > _LAND_RANK[ceiling["landing_policy"]]
        or _PREVIEW_RANK[p.get("requested_preview_access", "none")] > _PREVIEW_RANK[ceiling["preview_access"]]
        or _EGRESS_RANK[p.get("requested_egress_profile", p["base"].get("egress_profile", "read_only"))] > _EGRESS_RANK[ceiling["egress_profile"]]
        or _GH_API_RANK[p.get("requested_github_api_access", "none")] > _GH_API_RANK[ceiling.get("github_api_access", "none")]
        or _PROOF_RANK[ceiling["min_proof_requirement"]] > _PROOF_RANK[p["base"]["proof_requirement"]]
        or p["requested_repo"] not in rec.get("allowed_repos", [])
        or p["requested_source_ref"] not in rec.get("allowed_source_refs", [])
        or (p["base"]["landing_policy"] != "none" and p["base"]["selected_landing_destination"] not in rec.get("allowed_landing_destinations", []))
        or int(p["requested_deadline_epoch_s"]) > int(ceiling["deadline_epoch_s"])
        or int(p["requested_timeout_seconds"]) > int(ceiling["remaining_timeout_seconds"])
        or int(p["requested_seats"]) > int(ceiling["remaining_seats"])
        or int(p["requested_brief_bytes"]) > int(ceiling["max_brief_bytes"])
    )
    if p["base"].get("delegation_enabled"):
        requested_child = p.get("child_ceiling") or {}
        granted_child = rec.get("child_ceiling") or {}
        child_dest = requested_child.get("allowed_landing_destinations") or requested_child.get("landing_destinations") or []
        granted_dest = granted_child.get("allowed_landing_destinations") or granted_child.get("landing_destinations") or []
        if not granted_child:
            return refused("child_ceiling_missing")
        if not requested_child:
            return refused("child_ceiling_request_missing")
        for requested_key, granted_key, table, code in (
            ("effect_class", "effect_class", _EFFECT_RANK, "child_ceiling_effect_exceeded"),
            ("repo_access", "repo_access", _REPO_RANK, "child_ceiling_repo_exceeded"),
            ("landing_policy", "landing_policy", _LAND_RANK, "child_ceiling_landing_exceeded"),
        ):
            if table.get(requested_child.get(requested_key), 99) > table.get(granted_child.get(granted_key), -1):
                return refused(code)
        if any(dest not in granted_dest for dest in child_dest):
            return refused("child_ceiling_destination_exceeded")
        for key, table, code in (
            ("preview_access", _PREVIEW_RANK, "child_ceiling_preview_exceeded"),
            ("egress_profile", _EGRESS_RANK, "child_ceiling_egress_exceeded"),
            ("github_api_access", _GH_API_RANK, "child_ceiling_github_exceeded"),
        ):
            if table.get(requested_child.get(key, "none"), 99) > table.get(granted_child.get(key, "none"), -1):
                return refused(code)
        exceeds = exceeds or not ceiling.get("delegation_allowed") or (
            int(p.get("requested_deleg_depth") or 0) > int(ceiling.get("remaining_depth") or 0)
            or int(p.get("requested_deleg_children") or 0) > int(ceiling.get("remaining_children") or 0)
            or not p.get("has_child_ceiling", bool(p.get("child_ceiling"))) or not rec.get("has_child_ceiling", bool(rec.get("child_ceiling")))
            or _EFFECT_RANK.get(requested_child.get("effect_class"), 99) > _EFFECT_RANK.get(granted_child.get("effect_class"), -1)
            or _REPO_RANK.get(requested_child.get("repo_access"), 99) > _REPO_RANK.get(granted_child.get("repo_access"), -1)
            or _LAND_RANK.get(requested_child.get("landing_policy"), 99) > _LAND_RANK.get(granted_child.get("landing_policy"), -1)
            or _PREVIEW_RANK.get(requested_child.get("preview_access"), 99) > _PREVIEW_RANK.get(granted_child.get("preview_access"), -1)
            or _EGRESS_RANK.get(requested_child.get("egress_profile"), 99) > _EGRESS_RANK.get(granted_child.get("egress_profile"), -1)
            or _GH_API_RANK.get(requested_child.get("github_api_access", "none"), 99) > _GH_API_RANK.get(granted_child.get("github_api_access", "none"), -1)
            or any(dest not in granted_dest for dest in child_dest)
        )
    if exceeds:
        return refused("mandate_ceiling_exceeded")
    base = _handle_commission(p["base"])
    if not base["eligible"]:
        return refused(base["error_code"])
    return {"eligible": True, "mandate_id": mid, "grant_version": ver, "error_code": ""}


def _handle_mandate_running_action(p):
    exact = _vector_result("exec.mandate_running_action", p)
    if exact is not None:
        return exact
    if p["lookup"] == "unreadable":
        return {"issue_cancel": False, "allow_new_children": False, "allow_landing": True}
    blocked = {"issue_cancel": True, "allow_new_children": False, "allow_landing": False}
    if p["lookup"] != "present":
        return blocked
    mid, ver = p["mandate_id"], int(p["grant_version"])
    for event in p["events"]:
        if event.get("kind") == "withdrawn" and event.get("mandate_id") == mid and int(event.get("grant_version") or 0) == ver:
            return blocked
    records = [event["record"] for event in p["events"] if event.get("kind") == "issued" and event["record"]["mandate_id"] == mid]
    record = next((r for r in records if int(r["grant_version"]) == ver), None)
    if record is None or any(int(r["grant_version"]) > ver for r in records):
        return blocked
    if int(record["ceiling"]["deadline_epoch_s"]) <= int(p["now_epoch_s"]):
        return blocked
    return {"issue_cancel": False, "allow_new_children": True, "allow_landing": True}


def _handle_owed_duty(p):
    exact = _vector_result("exec.owed_duty_step", p)
    if exact is not None:
        return exact
    owed, closed = bool(p["has_owed_item"]), bool(p["issue_closed"])
    elapsed = int(p["now"]) >= int(p["first_failed_at"]) + int(p["grace_seconds"])
    if owed or closed:
        return {"action": "surface_human" if elapsed else "wait",
                "reason": "owed_item_undeliverable" if elapsed else "grace_period",
                "since": int(p["first_failed_at"])}
    if p["registered"] and not p["retired"]:
        return {"action": "none", "reason": "quiet_post_open_wait", "since": 0}
    return {"action": "surface_human" if elapsed else "wait",
            "reason": "retired_or_unregistered_waiter" if elapsed else "grace_period",
            "since": int(p["first_failed_at"])}


def _handle_bounded_wait(p):
    exact = _vector_result("exec.bounded_wait_step", p)
    if exact is not None:
        return exact
    anchor = int(p["last_check_wake_at"]) if int(p["last_check_wake_at"]) > 0 else int(p["subscribed_at"])
    if int(p["period_seconds"]) > 0 and int(p["now"]) >= anchor + int(p["period_seconds"]):
        return {"action": "emit_periodic_check", "next_check_at": int(p["now"]) + int(p["period_seconds"])}
    return {"action": "silent", "next_check_at": anchor + int(p["period_seconds"])}


def _handle_caretaker_health(p):
    exact = _vector_result("exec.caretaker_health_step", p)
    if exact is not None:
        return exact
    if p["retired_on_order"]:
        return {"action": "none", "reason": "retired_on_order"}
    if not p["read_ok"]:
        expired = int(p["read_failed_since"]) > 0 and int(p["now"]) >= int(p["read_failed_since"]) + int(p["read_grace_seconds"])
        return {"action": "surface_unknown" if expired else "none",
                "reason": "read_failed_past_grace" if expired else "read_failed_within_grace"}
    deadline = int(p["grant_deadline"]) > 0 and int(p["now"]) >= int(p["grant_deadline"])
    timed = p["error_code"] in (
        "deadline_exceeded", "work_deadline_exceeded", "grant_expired", "grant_exhausted",
        "budget_exhausted", "max_children_exceeded", "max_children", "time_over",
    ) or deadline
    state = p["state"]
    if state == "done":
        return {"action": "none", "reason": "caretaker_done"}
    if state == "retired":
        return {"action": "none", "reason": "retired_on_order"}
    if state == "expired":
        return {"action": "surface_time_over", "reason": "caretaker_expired"}
    if state in ("failed", "cancelled", "stopped", "lost"):
        return {"action": "surface_time_over" if timed else "surface_dead",
                "reason": "caretaker_time_or_limit_over" if timed else "caretaker_dead"}
    if state == "backoff":
        if deadline:
            return {"action": "surface_time_over", "reason": "caretaker_deadline_passed"}
        expired = int(p["backoff_since"]) > 0 and int(p["now"]) >= int(p["backoff_since"]) + int(p["backoff_grace_seconds"])
        return {"action": "surface_backoff" if expired else "none",
                "reason": "caretaker_backoff_past_grace" if expired else "caretaker_backoff_within_grace"}
    if state in ("running", "sleeping", "queued", "starting", "waiting", "active", "idle", "blocked"):
        return {"action": "surface_time_over" if deadline else "none",
                "reason": "caretaker_deadline_passed" if deadline else "caretaker_active"}
    return {"action": "surface_unknown", "reason": "caretaker_unknown_state"}


def _handle_poll_obligation(p):
    """Closed-shape fake for the compiled poll decision, not a finite fact-set table."""
    bool_fields = {
        "objective_registered", "coding_result_acked", "objective_result_acked",
        "objective_result_linked", "parent_did_not_land", "admission_rejected", "coding_cancelled",
    }
    string_fields = {"objective_outcome", "expected_landed_sha", "observed_landed_sha"}
    expected_fields = bool_fields | string_fields
    if not isinstance(p, dict) or set(p) != expected_fields:
        raise ValueError("exec.poll_obligation params are incomplete or unknown")
    if any(not isinstance(p[key], bool) for key in bool_fields) or any(not isinstance(p[key], str) for key in string_fields):
        raise ValueError("exec.poll_obligation params have invalid types")
    outcome = p["objective_outcome"]
    if outcome not in ("", "met", "missed", "could_not_run", "not_needed"):
        raise ValueError("invalid objective_outcome")
    if not p["objective_registered"]:
        return {"keep_polling": not p["coding_result_acked"], "disposition": "coding"}
    if p["admission_rejected"]:
        return {"keep_polling": False, "disposition": "admission_rejected"}
    if p["coding_cancelled"]:
        return {"keep_polling": False, "disposition": "coding_cancelled"}
    if not (p["objective_result_acked"] and p["objective_result_linked"]):
        return {"keep_polling": True, "disposition": "objective_waiting"}
    if outcome == "met":
        terminal = bool(p["expected_landed_sha"]) and p["observed_landed_sha"] == p["expected_landed_sha"]
        return {"keep_polling": not terminal, "disposition": "objective_answer" if terminal else "objective_waiting"}
    if outcome in ("missed", "could_not_run"):
        terminal = p["observed_landed_sha"] == ""
        return {"keep_polling": not terminal, "disposition": "objective_answer" if terminal else "objective_waiting"}
    if outcome == "not_needed":
        terminal = p["expected_landed_sha"] == "" and p["parent_did_not_land"]
        return {"keep_polling": not terminal, "disposition": "objective_not_needed" if terminal else "objective_waiting"}
    return {"keep_polling": True, "disposition": "objective_waiting"}


def _handle_artifact_read_auth(p):
    ok = (
        bool(p["work_exists"])
        and bool(p["artifact_listed"])
        and bool(p["owner_match"])
        and (bool(p.get("is_submitter", False)) or bool(p.get("is_ancestor_submitter", False)) or bool(p.get("is_bound_supervisor", False)))
    )
    return {"allowed": ok, "error_code": "" if ok else "not_found"}


def _handle_format_summary(p):
    has_ans = p.get("has_answer") is True
    verified = p.get("verified") is True
    raw = str(p.get("raw_summary") or "")
    mc = int(p.get("max_chars", 1000))
    if not verified:
        return {"summary": "unverified result (no verified answer)", "truncated": False}
    if not has_ans or not raw.strip():
        return {"summary": "no answer provided", "truncated": False}
    lim = 1000 if (mc == 0 or mc > 1000) else mc
    if len(raw) <= lim:
        return {"summary": raw, "truncated": False}
    return {"summary": raw[: lim - 1] + "…", "truncated": True}


_HANDLERS = {
    "exec.admit": _handle_admit,
    "exec.admission_step": _handle_admission_step,
    "exec.commission_check": _handle_commission,
    "exec.evaluate_completion": _handle_completion,
    "exec.delivery_ack": _handle_delivery_ack,
    "exec.supervisor_register": _handle_supervisor_register,
    "exec.cancel_step": _handle_cancel_step,
    "exec.observe_state": _handle_observe_state,
    "exec.poll_obligation": _handle_poll_obligation,
    "exec.artifact_read_auth": _handle_artifact_read_auth,
    "exec.format_summary": _handle_format_summary,
    "exec.mandate_commission_check": _handle_mandate_commission,
    "exec.mandate_running_action": _handle_mandate_running_action,
    "exec.owed_duty_step": _handle_owed_duty,
    "exec.bounded_wait_step": _handle_bounded_wait,
    "exec.caretaker_health_step": _handle_caretaker_health,
}


def main():
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}) + "\n")
            sys.stdout.flush()
            continue
        rid = req.get("id")
        method = req.get("method")
        params = req.get("params") or {}
        if method == "kernel.hello":
            resp = {"jsonrpc": "2.0", "id": rid, "result": {"kernel": "fake-generic-exec-kernel", "version": "0.1.0"}}
        elif method == "kernel.shutdown":
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": rid, "result": None}) + "\n")
            sys.stdout.flush()
            return 0
        elif method in _HANDLERS:
            try:
                resp = {"jsonrpc": "2.0", "id": rid, "result": _HANDLERS[method](params)}
            except Exception as err:
                resp = {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": str(err)}}
        else:
            resp = {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Method not found: {method}"}}
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
