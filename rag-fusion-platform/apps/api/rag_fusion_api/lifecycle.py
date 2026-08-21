from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .lightrag_client import LightRagHttpClient
from .store import ProductStore


@dataclass(frozen=True)
class DeletionVerification:
    status: str
    complete: bool
    retryable: bool
    message: str


def verify_lightrag_document_deleted(
    client: LightRagHttpClient,
    doc_id: str,
) -> DeletionVerification:
    pipeline = client.get_pipeline_status()
    if pipeline.busy:
        return DeletionVerification(
            status="waiting_upstream",
            complete=False,
            retryable=True,
            message=str(pipeline.latest_message or "LightRAG pipeline is busy"),
        )

    document = client.get_document_status(doc_id)
    if document is None:
        return DeletionVerification(
            status="succeeded",
            complete=True,
            retryable=False,
            message="LightRAG document no longer exists",
        )

    metadata = document.get("metadata") if isinstance(document.get("metadata"), dict) else {}
    if metadata.get("deletion_failed"):
        stage = str(metadata.get("deletion_failure_stage") or "unknown")
        return DeletionVerification(
            status="failed",
            complete=False,
            retryable=True,
            message=f"LightRAG deletion failed at {stage}",
        )

    return DeletionVerification(
        status="waiting_upstream",
        complete=False,
        retryable=True,
        message="LightRAG document still exists",
    )


def reconcile_document_replacement(
    store: ProductStore,
    client: LightRagHttpClient,
    operation: dict[str, Any],
) -> dict[str, Any]:
    if operation.get("status") in {"succeeded", "recovery_required", "failed"}:
        return operation
    if operation.get("stage") != "waiting_upstream_delete":
        return operation

    snapshot = operation.get("snapshot_json") or {}
    upstream_doc_ids = [str(item) for item in snapshot.get("upstream_doc_ids") or []]
    if not upstream_doc_ids:
        return store.update_lifecycle_operation(
            str(operation["id"]),
            status="recovery_required",
            stage="old_upstream_mapping_missing",
            error_message="The active version could not be mapped to a LightRAG document.",
            finished=True,
        )

    verifications = [
        verify_lightrag_document_deleted(client, doc_id) for doc_id in upstream_doc_ids
    ]
    failed = next((item for item in verifications if item.status == "failed"), None)
    if failed is not None:
        store.clear_knowledge_base_maintenance(str(operation["knowledge_base_id"]))
        return store.update_lifecycle_operation(
            str(operation["id"]),
            status="recovery_required",
            stage="delete_old_failed",
            result_json={"deletion_verifications": [_verification_json(item) for item in verifications]},
            error_message=failed.message,
            finished=True,
        )
    if not all(item.complete for item in verifications):
        return store.update_lifecycle_operation(
            str(operation["id"]),
            status="running",
            stage="waiting_upstream_delete",
            result_json={"deletion_verifications": [_verification_json(item) for item in verifications]},
        )

    knowledge_base_id = str(operation["knowledge_base_id"])
    try:
        store.activate_replacement(
            knowledge_base_id,
            str(operation["document_id"]),
            str(operation["replacement_document_id"]),
        )
    except (KeyError, ValueError) as exc:
        return store.update_lifecycle_operation(
            str(operation["id"]),
            status="recovery_required",
            stage="activation_failed",
            error_message=str(exc),
            finished=True,
        )

    store.clear_knowledge_base_maintenance(knowledge_base_id)
    return store.update_lifecycle_operation(
        str(operation["id"]),
        status="succeeded",
        stage="completed",
        result_json={
            "deletion_verifications": [_verification_json(item) for item in verifications],
            "active_document_id": str(operation["replacement_document_id"]),
        },
        finished=True,
    )


def _verification_json(verification: DeletionVerification) -> dict[str, Any]:
    return {
        "status": verification.status,
        "complete": verification.complete,
        "retryable": verification.retryable,
        "message": verification.message,
    }
