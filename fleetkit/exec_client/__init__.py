"""FleetKit generic execution client (`workspec.v1`).

Thin fail-closed Python IO shell delegating all admission/narrowing, lost-reply,
completion-proof, and supervisor-ack decisions to the compiled Lean 4.36.0
`fleet-generic-exec-kernel` binary over JSON-RPC 2.0.
"""
from fleetkit.exec_client.catalog import RoleCatalogError, load_role_catalog, resolve_role
from fleetkit.exec_client.codec import (
    CodecError,
    canonical_spec_sha256,
    compute_brief_digest,
    compute_result_id,
    compute_work_id,
    make_child_file_envelope,
    make_http_envelope,
    make_queue_blob_envelope,
    make_queue_inline_envelope,
    parse_strict_json,
    validate_envelope,
    validate_workspec,
)
from fleetkit.exec_client.kernel import (
    decide_admission_step,
    decide_admit,
    decide_completion,
    decide_delivery_ack,
    resolve_exec_kernel_bin,
)
from fleetkit.exec_client.client import (
    ReceiptStore,
    SubmissionStore,
    admit_workspec,
    evaluate_work_completion,
    translate_role_to_workspec,
)

__all__ = [
    "CodecError",
    "ReceiptStore",
    "RoleCatalogError",
    "SubmissionStore",
    "admit_workspec",
    "canonical_spec_sha256",
    "compute_brief_digest",
    "compute_result_id",
    "compute_work_id",
    "decide_admission_step",
    "decide_admit",
    "decide_completion",
    "decide_delivery_ack",
    "evaluate_work_completion",
    "load_role_catalog",
    "make_child_file_envelope",
    "make_http_envelope",
    "make_queue_blob_envelope",
    "make_queue_inline_envelope",
    "parse_strict_json",
    "resolve_exec_kernel_bin",
    "resolve_role",
    "translate_role_to_workspec",
    "validate_envelope",
    "validate_workspec",
]
