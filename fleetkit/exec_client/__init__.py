"""FleetKit generic execution client (`workspec.v1`).

Thin fail-closed Python IO shell delegating all admission/narrowing, lost-reply,
completion-proof, and supervisor-ack decisions to the compiled Lean 4.36.0
`fleet-generic-exec-kernel` binary over JSON-RPC 2.0.
"""
from fleetkit.exec_client.catalog import RoleCatalogError, load_role_catalog, resolve_role
from fleetkit.exec_client.codec import (
    ACK_DISPOSITIONS,
    CodecError,
    canonical_spec_sha256,
    compute_brief_digest,
    compute_result_id,
    compute_work_id,
    make_ack_envelope,
    make_child_file_envelope,
    make_http_envelope,
    make_queue_blob_envelope,
    make_queue_inline_envelope,
    make_supervisor_register_envelope,
    parse_strict_json,
    validate_ack_envelope,
    validate_envelope,
    validate_idempotency_key,
    validate_lookup_response,
    validate_result_receipt,
    validate_supervisor_register_envelope,
    validate_workspec,
)
from fleetkit.exec_client.http_transport import (
    ExecHttpClient,
    ExecHttpTransport,
    TransportError,
    validate_base_url,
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
from fleetkit.exec_client.supervisor import (
    SupervisorLoop,
    SupervisorReceiptStore,
)

__all__ = [
    "ACK_DISPOSITIONS",
    "CodecError",
    "ExecHttpClient",
    "ExecHttpTransport",
    "ReceiptStore",
    "RoleCatalogError",
    "SubmissionStore",
    "SupervisorLoop",
    "SupervisorReceiptStore",
    "TransportError",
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
    "make_ack_envelope",
    "make_child_file_envelope",
    "make_http_envelope",
    "make_queue_blob_envelope",
    "make_queue_inline_envelope",
    "make_supervisor_register_envelope",
    "parse_strict_json",
    "resolve_exec_kernel_bin",
    "resolve_role",
    "translate_role_to_workspec",
    "validate_ack_envelope",
    "validate_base_url",
    "validate_envelope",
    "validate_idempotency_key",
    "validate_lookup_response",
    "validate_result_receipt",
    "validate_supervisor_register_envelope",
    "validate_workspec",
]
