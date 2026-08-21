from dataclasses import replace
import csv
from functools import lru_cache
from hashlib import sha256
from html import unescape
import json
import io
from pathlib import Path
import re
import shutil
from threading import Lock
from time import monotonic, sleep
from typing import Any
from uuid import uuid4

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.middleware.cors import CORSMiddleware

from .chunk_preview import (
    analyze_chunk_quality,
    build_chunk_previews,
    summarize_chunk_quality,
)
from .config import Settings, load_settings
from .lightrag_client import (
    REQUIRED_EVIDENCE_BINDING_VERSION,
    LightRagClientError,
    LightRagHttpClient,
)
from .lifecycle import reconcile_document_replacement, verify_lightrag_document_deleted
from .lightrag_mineru_stage import stage_mineru_raw_bundle_for_lightrag
from .ingestion import (
    content_hash,
    normalize_content_list,
    profile_from_parsed_content,
    profile_upload_basic,
    recommendation_from_parsed_content,
    recommend_ingestion,
)
from .raganything_client import (
    RagAnythingDocumentParser,
    RagAnythingParserError,
    inspect_rag_anything,
)
from .rerank_client import RerankHttpClient
from .sidecar_poc import SidecarPocError, build_sidecar_from_content_list
from .table_utils import table_rows_from_html
from .workspace_manager import LightRagWorkspaceManager
from .models import (
    CapabilitiesResponse,
    CitationSourceResponse,
    ConfirmIndexRequest,
    ConfirmIndexResponse,
    CreateKnowledgeBaseRequest,
    DocumentAsset,
    DocumentChunk,
    DocumentDetail,
    DocumentRecord,
    FileProfile,
    HealthResponse,
    InsertTextsRequest,
    IndexingMode,
    IngestionTaskStatus,
    KnowledgeBase,
    ParseDocumentResponse,
    ParsePreviewResponse,
    PipelineStatus,
    QueryRequest,
    QueryRecord,
    QueryResponse,
    Recommendation,
    SourceBlock,
    SubmitDocumentResult,
    TaskRecord,
    TraceableChunk,
    TrackStatus,
    UploadIngestionResponse,
)
from .store import ProductStore, utc_now
from .usage_audit import AuditContext, UsageAudit


def get_settings() -> Settings:
    return load_settings()


def get_store(settings: Settings = Depends(get_settings)) -> ProductStore:
    return ProductStore(settings.product_db_path)


def _raise_if_knowledge_base_maintenance(
    store: ProductStore,
    knowledge_base_id: str,
) -> None:
    maintenance = store.get_knowledge_base_maintenance(knowledge_base_id)
    if maintenance is None:
        return
    raise HTTPException(
        status_code=409,
        detail={
            "code": "knowledge_base_maintenance",
            "message": "Knowledge base is temporarily unavailable for a lifecycle operation.",
            "retryable": maintenance.get("reason") != "knowledge_base_deleted",
            "operation_id": maintenance["operation_id"],
            "reason": maintenance["reason"],
        },
    )


@lru_cache(maxsize=16)
def get_workspace_manager(settings: Settings = Depends(get_settings)) -> LightRagWorkspaceManager:
    return LightRagWorkspaceManager(settings)


def get_lightrag_client(
    knowledge_base_id: str | None = None,
    settings: Settings = Depends(get_settings),
    store: ProductStore = Depends(get_store),
    manager: LightRagWorkspaceManager = Depends(get_workspace_manager),
) -> LightRagHttpClient:
    if knowledge_base_id is None:
        return LightRagHttpClient(settings)

    backend = store.ensure_lightrag_backend(
        knowledge_base_id,
        settings.lightrag_base_url,
        settings.lightrag_workspace_port_start,
    )
    manager.ensure_running(backend)
    return LightRagHttpClient(replace(settings, lightrag_base_url=backend["base_url"]))


def get_rerank_client(settings: Settings = Depends(get_settings)) -> RerankHttpClient:
    return RerankHttpClient(settings)


def get_raganything_parser(
    settings: Settings = Depends(get_settings),
) -> RagAnythingDocumentParser:
    return RagAnythingDocumentParser(settings)


app = FastAPI(title="RAG Fusion API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5173",
        "http://localhost:5173",
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)

_AUDIT_SYNC_CACHE: set[tuple[str, int, int, str | None, str | None]] = set()
_AUDIT_SYNC_LOCK = Lock()


@app.get("/health", response_model=HealthResponse)
def health(settings: Settings = Depends(get_settings)) -> HealthResponse:
    return HealthResponse(status="ok", app=settings.app_name)


@app.get("/v1/capabilities", response_model=CapabilitiesResponse)
def get_capabilities(settings: Settings = Depends(get_settings)) -> dict:
    return {
        "product_api": {
            "status": "available",
            "version": "workspace-v1",
            "checks": {"health_endpoint": True},
            "message": "Product API is running.",
        },
        "lightrag": {
            "status": "configured",
            "base_url": settings.lightrag_base_url,
            "root": settings.lightrag_server_root,
            "checks": {
                "adapter": True,
                "pipeline_status_endpoint": "/v1/pipeline-status",
                "query_endpoint": "/v1/knowledge-bases/{knowledge_base_id}/query",
                "upload_endpoint": "/v1/knowledge-bases/{knowledge_base_id}/documents/files",
            },
            "message": "LightRAG remains the active indexing and retrieval adapter.",
        },
        "rag_anything": inspect_rag_anything(settings),
    }


@app.post("/v1/poc/content-list-sidecar")
async def run_content_list_sidecar_poc(
    file: UploadFile = File(...),
    parser: str = Form("mineru"),
    parse_method: str = Form("auto"),
    settings: Settings = Depends(get_settings),
    raganything_parser: RagAnythingDocumentParser = Depends(get_raganything_parser),
) -> dict:
    filename = Path(file.filename or "").name
    if not filename or filename in {".", ".."}:
        raise HTTPException(status_code=400, detail="Filename is required")

    runtime_root = Path(settings.product_db_path).parent
    poc_root = runtime_root / "sidecar-poc"
    upload_dir = poc_root / "uploads"
    parse_dir = poc_root / "raganything" / Path(filename).stem
    upload_dir.mkdir(parents=True, exist_ok=True)
    input_path = upload_dir / f"{uuid4().hex}-{filename}"
    input_path.write_bytes(await file.read())

    try:
        parsed = await raganything_parser.parse_file(
            file_path=input_path,
            output_dir=parse_dir,
            parser=parser,
            parse_method=parse_method,
        )
    except RagAnythingParserError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"RAG-Anything parse failed: {exc}") from exc

    content_list = parsed.get("content_list") if isinstance(parsed, dict) else None
    if not isinstance(content_list, list):
        raise HTTPException(status_code=502, detail="RAG-Anything did not return content_list")

    raw = parsed.get("raw") if isinstance(parsed, dict) and isinstance(parsed.get("raw"), dict) else {}
    output_dir = raw.get("output_dir")
    source_output_dir = Path(output_dir) if isinstance(output_dir, str) and output_dir else parse_dir
    try:
        result = build_sidecar_from_content_list(
            content_list=content_list,
            document_name=filename,
            runtime_dir=poc_root,
            settings=settings,
            source_output_dir=source_output_dir,
        )
    except SidecarPocError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    result["parser"] = parser
    result["parse_method"] = parse_method
    result["raganything_doc_id"] = parsed.get("doc_id") if isinstance(parsed, dict) else None
    result["raganything_output_dir"] = str(source_output_dir)
    return result


@app.get("/v1/knowledge-bases", response_model=list[KnowledgeBase])
def list_knowledge_bases(store: ProductStore = Depends(get_store)) -> list[dict]:
    return store.list_knowledge_bases()


@app.post("/v1/knowledge-bases", response_model=KnowledgeBase)
def create_knowledge_base(
    request: CreateKnowledgeBaseRequest,
    store: ProductStore = Depends(get_store),
) -> dict:
    return store.ensure_knowledge_base(request.id, request.name, request.description)


@app.get("/v1/knowledge-bases/{knowledge_base_id}", response_model=KnowledgeBase)
def get_knowledge_base(
    knowledge_base_id: str,
    store: ProductStore = Depends(get_store),
) -> dict:
    knowledge_base = store.get_knowledge_base(knowledge_base_id)
    if knowledge_base is None:
        raise HTTPException(status_code=404, detail="Knowledge base not found")
    return knowledge_base


@app.delete("/v1/knowledge-bases/{knowledge_base_id}", status_code=202)
def delete_knowledge_base(
    knowledge_base_id: str,
    store: ProductStore = Depends(get_store),
    client: LightRagHttpClient = Depends(get_lightrag_client),
) -> dict[str, Any]:
    idempotency_key = f"delete-kb:{knowledge_base_id}"
    existing = store.get_lifecycle_operation_by_idempotency_key(idempotency_key)
    if existing is not None:
        return existing
    knowledge_base = store.get_knowledge_base(knowledge_base_id)
    if knowledge_base is None:
        raise HTTPException(status_code=404, detail="Knowledge base not found")
    documents = store.list_documents(knowledge_base_id)
    upstream_rows = client.list_documents() if hasattr(client, "list_documents") else []
    document_snapshots = []
    all_upstream_ids: list[str] = []
    for document in documents:
        upstream_ids = _lightrag_document_ids_for_product_document(
            client,
            document,
            store.get_document_recommendation(knowledge_base_id, str(document["id"])) or {},
            upstream_rows,
        )
        document_snapshots.append(
            {
                "document_id": str(document["id"]),
                "previous_status": str(document.get("status") or ""),
                "previous_is_active": bool(document.get("is_active")),
                "upstream_doc_ids": upstream_ids,
            }
        )
        for upstream_id in upstream_ids:
            if upstream_id not in all_upstream_ids:
                all_upstream_ids.append(upstream_id)
    operation = store.create_lifecycle_operation(
        operation_type="knowledge_base_delete",
        knowledge_base_id=knowledge_base_id,
        idempotency_key=idempotency_key,
        snapshot_json={
            "documents": document_snapshots,
            "upstream_doc_ids": all_upstream_ids,
        },
    )
    store.set_knowledge_base_state(knowledge_base_id, status="deleting")
    store.set_knowledge_base_maintenance(
        knowledge_base_id,
        operation_id=str(operation["id"]),
        reason="knowledge_base_delete",
    )
    for document in documents:
        store.set_document_lifecycle_state(
            knowledge_base_id,
            str(document["id"]),
            status="deleting",
            is_active=False,
        )
    if not all_upstream_ids:
        return store.update_lifecycle_operation(
            str(operation["id"]),
            status="running",
            stage="waiting_upstream_delete",
            result_json={"delete_status": "not_present"},
        )
    try:
        deletion = client.delete_document(
            all_upstream_ids,
            delete_file=True,
            delete_llm_cache=True,
        )
    except LightRagClientError as exc:
        return store.update_lifecycle_operation(
            str(operation["id"]),
            status="recovery_required",
            stage="delete_request_failed",
            error_message=str(exc),
            finished=True,
        )
    delete_status = str(
        getattr(deletion, "status", "")
        or (deletion.get("status") if isinstance(deletion, dict) else "")
    ).lower()
    if delete_status not in {"deletion_started", "accepted", "success", "succeeded"}:
        return store.update_lifecycle_operation(
            str(operation["id"]),
            status="pending_retry" if delete_status == "busy" else "recovery_required",
            stage="delete_busy" if delete_status == "busy" else "delete_request_failed",
            result_json={"delete_status": delete_status},
            error_message=f"LightRAG deletion returned {delete_status or 'unknown'}.",
            finished=delete_status != "busy",
        )
    return store.update_lifecycle_operation(
        str(operation["id"]),
        status="running",
        stage="waiting_upstream_delete",
        result_json={"delete_status": delete_status},
    )


@app.get(
    "/v1/knowledge-bases/{knowledge_base_id}/documents",
    response_model=list[DocumentRecord],
)
def list_documents(
    knowledge_base_id: str,
    settings: Settings = Depends(get_settings),
    store: ProductStore = Depends(get_store),
    client: LightRagHttpClient = Depends(get_lightrag_client),
) -> list[dict]:
    store.ensure_knowledge_base(knowledge_base_id)
    _reconcile_indexing_tasks(store, knowledge_base_id, client, settings)
    return store.list_documents(knowledge_base_id)


@app.get("/v1/knowledge-bases/{knowledge_base_id}/documents/page")
def list_documents_page(
    knowledge_base_id: str,
    limit: int = 50,
    offset: int = 0,
    settings: Settings = Depends(get_settings),
    store: ProductStore = Depends(get_store),
    client: LightRagHttpClient = Depends(get_lightrag_client),
) -> dict[str, Any]:
    if limit < 1 or limit > 200:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 200")
    if offset < 0:
        raise HTTPException(status_code=400, detail="offset must be greater than or equal to 0")
    store.ensure_knowledge_base(knowledge_base_id)
    _reconcile_indexing_tasks(store, knowledge_base_id, client, settings)
    items, total = store.list_documents_page(
        knowledge_base_id,
        limit=limit,
        offset=offset,
    )
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@app.get("/v1/knowledge-bases/{knowledge_base_id}/document-summary")
def get_document_summary(
    knowledge_base_id: str,
    store: ProductStore = Depends(get_store),
) -> dict[str, int]:
    knowledge_base = store.get_knowledge_base(knowledge_base_id)
    if knowledge_base is None:
        raise HTTPException(status_code=404, detail="Knowledge base not found")
    return store.summarize_documents(knowledge_base_id)


@app.post(
    "/v1/knowledge-bases/{knowledge_base_id}/ingestion/uploads",
    response_model=UploadIngestionResponse,
)
async def upload_for_ingestion(
    knowledge_base_id: str,
    file: UploadFile = File(...),
    settings: Settings = Depends(get_settings),
    store: ProductStore = Depends(get_store),
) -> UploadIngestionResponse:
    started = monotonic()
    filename = Path(file.filename or "").name
    if not filename or filename in {".", ".."}:
        raise HTTPException(status_code=400, detail="Filename is required")

    store.ensure_knowledge_base(knowledge_base_id)
    _raise_if_knowledge_base_maintenance(store, knowledge_base_id)
    runtime_root = Path(settings.product_db_path).parent
    upload_dir = runtime_root / "ingestion" / knowledge_base_id / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)

    content = await file.read()
    digest = content_hash(content)
    correlation_id = f"corr-{uuid4().hex}"
    duplicate = store.find_duplicate_document(knowledge_base_id, digest, "")
    if duplicate is not None:
        duplicate_profile = _profile_uploaded_content(
            content,
            filename,
            file.content_type or "application/octet-stream",
            upload_dir,
        )
        duplicate_recommendation = recommend_ingestion(duplicate_profile)
        store.save_document_profile(
            knowledge_base_id,
            duplicate["id"],
            duplicate_profile,
            duplicate_recommendation,
        )
        UsageAudit(store).guard(
            operation="upload",
            status="blocked_duplicate",
            context=AuditContext(
                knowledge_base_id=knowledge_base_id,
                document_id=str(duplicate["id"]),
                correlation_id=correlation_id,
            ),
            stage="duplicate_check",
            raw={"duplicate_kind": "exact"},
        )
        return UploadIngestionResponse(
            document_id=duplicate["id"],
            duplicate=True,
            duplicate_kind="exact",
            duplicate_reason=duplicate["duplicate_reason"],
            duplicate_document_id=duplicate["id"],
            message="File already uploaded; choose whether to use the existing document or replace it.",
            profile=FileProfile(**duplicate_profile) if duplicate_profile else None,
            recommendation=Recommendation(**duplicate_recommendation) if duplicate_recommendation else None,
            duplicate_context=_duplicate_context(store, knowledge_base_id, duplicate),
            available_actions=_exact_duplicate_actions(),
            user_stage="duplicate_pending",
            task=_task_status(
                "duplicate",
                "duplicate",
                "succeeded",
                started,
                user_stage="duplicate_pending",
            ),
        )

    previous_version = store.find_active_document_by_title(knowledge_base_id, filename)
    document_id = f"doc-{uuid4().hex[:12]}"
    suffix = Path(filename).suffix.lower() or ".bin"
    input_path = upload_dir / f"{document_id}{suffix}"
    input_path.write_bytes(content)

    profile = profile_upload_basic(input_path, filename, file.content_type or "application/octet-stream")
    recommendation = recommend_ingestion(profile)
    version_group_id = (
        str(previous_version.get("version_group_id") or previous_version["id"])
        if previous_version is not None
        else document_id
    )
    version_number = (
        store.next_document_version_number(knowledge_base_id, version_group_id)
        if previous_version is not None
        else 1
    )
    store.record_document(
        knowledge_base_id,
        document_id,
        filename,
        str(input_path),
        "profiled",
        file_size=profile["file_size_bytes"],
        mime_type=file.content_type or "application/octet-stream",
        content_hash=digest,
        supersedes_document_id=(
            str(previous_version["id"]) if previous_version is not None else None
        ),
        version_group_id=version_group_id,
        version_number=version_number,
        is_active=previous_version is None,
        correlation_id=correlation_id,
    )
    store.save_document_profile(knowledge_base_id, document_id, profile, recommendation)
    task = store.record_task(
        f"profile-{uuid4().hex}",
        knowledge_base_id,
        document_id,
        "succeeded",
        "profile",
        task_type="profile",
        correlation_id=correlation_id,
    )
    audit_context = AuditContext(
        knowledge_base_id=knowledge_base_id,
        document_id=document_id,
        task_id=str(task["task_id"]),
        correlation_id=correlation_id,
    )
    audit = UsageAudit(store)
    audit.process(
        operation="upload",
        status="succeeded",
        context=audit_context,
        stage="upload",
        elapsed_seconds=monotonic() - started,
        raw={"mime_type": file.content_type or "application/octet-stream"},
    )
    audit.process(
        operation="profile",
        status="succeeded",
        context=audit_context,
        stage="profile",
        raw={"file_type": profile.get("file_type")},
    )
    if previous_version is not None:
        return UploadIngestionResponse(
            document_id=document_id,
            duplicate=True,
            duplicate_kind="new_version_candidate",
            duplicate_reason="name_match",
            duplicate_document_id=str(previous_version["id"]),
            message="Changed content saved as a new inactive version; confirm replacement or keep both.",
            profile=FileProfile(**profile),
            recommendation=None,
            duplicate_context=_duplicate_context(
                store,
                knowledge_base_id,
                previous_version,
            ),
            available_actions=_version_candidate_actions(),
            user_stage="version_pending",
            task=_task_status(
                str(task["task_id"]),
                "version",
                "succeeded",
                started,
                user_stage="version_pending",
            ),
        )

    return UploadIngestionResponse(
        document_id=document_id,
        duplicate=False,
        duplicate_kind=None,
        profile=FileProfile(**profile),
        recommendation=None,
        available_actions=[{"id": "parse_preview", "label": "Parse preview"}],
        user_stage="profile_ready",
        task=_stored_task_status(task, started),
    )


def _profile_uploaded_content(
    content: bytes,
    filename: str,
    mime_type: str,
    upload_dir: Path,
) -> dict:
    suffix = Path(filename).suffix.lower() or ".bin"
    profile_path = upload_dir / f".profile-{uuid4().hex}{suffix}"
    profile_path.write_bytes(content)
    try:
        return profile_upload_basic(profile_path, filename, mime_type)
    finally:
        try:
            profile_path.unlink()
        except OSError:
            pass


@app.get(
    "/v1/knowledge-bases/{knowledge_base_id}/documents/{document_id:path}/profile",
)
def get_ingestion_profile(
    knowledge_base_id: str,
    document_id: str,
    store: ProductStore = Depends(get_store),
) -> dict:
    profile = store.get_document_profile(knowledge_base_id, document_id)
    recommendation = store.get_document_recommendation(knowledge_base_id, document_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Document profile not found")
    return {"profile": profile, "recommendation": recommendation or {}}


@app.post(
    "/v1/knowledge-bases/{knowledge_base_id}/documents/{document_id:path}/profile/generate",
    response_model=ParsePreviewResponse,
)
async def generate_ingestion_profile(
    knowledge_base_id: str,
    document_id: str,
    settings: Settings = Depends(get_settings),
    store: ProductStore = Depends(get_store),
    raganything_parser: RagAnythingDocumentParser = Depends(get_raganything_parser),
) -> ParsePreviewResponse:
    started = monotonic()
    _raise_if_knowledge_base_maintenance(store, knowledge_base_id)
    document = store.get_document(knowledge_base_id, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found")
    recommendation = store.get_document_recommendation(knowledge_base_id, document_id)
    if not recommendation:
        raise HTTPException(status_code=400, detail="Document recommendation missing")

    task_id = f"profile-{uuid4().hex}"
    store.record_task(task_id, knowledge_base_id, document_id, "running", "profile", task_type="profile")
    try:
        parsed = await _generate_parse_profile_cache(
            knowledge_base_id=knowledge_base_id,
            document_id=document_id,
            document=document,
            recommendation=recommendation,
            settings=settings,
            store=store,
            raganything_parser=raganything_parser,
        )
        task = store.update_task_status(task_id, "succeeded", stage="profile")
        store.record_document(
            knowledge_base_id,
            document_id,
            str(document["title"]),
            str(document["source_file"]),
            "profiled",
            file_size=int(document.get("file_size") or 0),
            mime_type=str(document.get("mime_type") or ""),
            content_hash=str(document.get("content_hash") or ""),
        )
        return _parse_preview_response(
            knowledge_base_id=knowledge_base_id,
            document_id=document_id,
            status="profile_ready",
            task=_stored_task_status(task, started),
            profile=parsed["profile"],
            recommendation=parsed["recommendation"],
            source_blocks=parsed["source_blocks"],
            assets=parsed["assets"],
            traceable_chunks=parsed["traceable_chunks"],
            raw=parsed["raw"],
        )
    except Exception as exc:
        message = f"profile generation failed: {exc}"
        task = store.update_task_status(task_id, "failed", error=message, stage="profile")
        return ParsePreviewResponse(
            document_id=document_id,
            status="profile_failed",
            task=_stored_task_status(task, started, error=message),
            original_view={"items": [], "mappings": []},
            source_blocks=[],
            assets=[],
            traceable_chunks=[],
            raw={},
        )


@app.post(
    "/v1/knowledge-bases/{knowledge_base_id}/documents/{document_id:path}/parse-preview",
    response_model=ParsePreviewResponse,
)
async def parse_preview(
    knowledge_base_id: str,
    document_id: str,
    settings: Settings = Depends(get_settings),
    store: ProductStore = Depends(get_store),
    raganything_parser: RagAnythingDocumentParser = Depends(get_raganything_parser),
) -> ParsePreviewResponse:
    started = monotonic()
    _raise_if_knowledge_base_maintenance(store, knowledge_base_id)
    document = store.get_document(knowledge_base_id, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found")
    correlation_id = str(document.get("correlation_id") or f"corr-{uuid4().hex}")
    if not document.get("correlation_id"):
        document = store.record_document(
            knowledge_base_id,
            document_id,
            str(document["title"]),
            str(document["source_file"]),
            str(document["status"]),
            file_size=int(document.get("file_size") or 0),
            mime_type=str(document.get("mime_type") or ""),
            content_hash=str(document.get("content_hash") or ""),
            correlation_id=correlation_id,
        )
    audit = UsageAudit(store)
    recommendation = store.get_document_recommendation(knowledge_base_id, document_id)
    if not recommendation:
        raise HTTPException(status_code=400, detail="Document recommendation missing")

    cached = _cached_parse_preview(knowledge_base_id, document_id, store)
    if cached is not None:
        task = store.record_task(
            f"parse-{uuid4().hex}",
            knowledge_base_id,
            document_id,
            "succeeded",
            "parse",
            task_type="parse",
            message="Using cached parse profile.",
            correlation_id=correlation_id,
        )
        store.record_document(
            knowledge_base_id,
            document_id,
            str(document["title"]),
            str(document["source_file"]),
            "preview_ready",
            file_size=int(document.get("file_size") or 0),
            mime_type=str(document.get("mime_type") or ""),
            content_hash=str(document.get("content_hash") or ""),
        )
        context = AuditContext(
            knowledge_base_id=knowledge_base_id,
            document_id=document_id,
            task_id=str(task["task_id"]),
            correlation_id=correlation_id,
        )
        audit.process(
            operation="raganything_parse",
            status="skipped_cache_hit",
            context=context,
            stage="parse",
            raw={"cache_hit": True},
        )
        audit.process(
            operation="parse_preview",
            status="succeeded",
            context=context,
            stage="preview_ready",
            elapsed_seconds=monotonic() - started,
        )
        return _parse_preview_response(
            knowledge_base_id=knowledge_base_id,
            document_id=document_id,
            status="preview_ready",
            task=_stored_task_status(task, started),
            profile=cached["profile"],
            recommendation=cached["recommendation"],
            source_blocks=cached["source_blocks"],
            assets=cached["assets"],
            traceable_chunks=cached["traceable_chunks"],
            raw={},
        )

    task_id = f"parse-{uuid4().hex}"
    store.record_task(
        task_id,
        knowledge_base_id,
        document_id,
        "running",
        "parse",
        task_type="parse",
        correlation_id=correlation_id,
    )
    parse_started = monotonic()
    try:
        parsed = await _generate_parse_profile_cache(
            knowledge_base_id=knowledge_base_id,
            document_id=document_id,
            document=document,
            recommendation=recommendation,
            settings=settings,
            store=store,
            raganything_parser=raganything_parser,
        )
        task = store.update_task_status(task_id, "succeeded", stage="parse")
        store.record_document(
            knowledge_base_id,
            document_id,
            str(document["title"]),
            str(document["source_file"]),
            "preview_ready",
            file_size=int(document.get("file_size") or 0),
            mime_type=str(document.get("mime_type") or ""),
            content_hash=str(document.get("content_hash") or ""),
        )
        context = AuditContext(
            knowledge_base_id=knowledge_base_id,
            document_id=document_id,
            task_id=task_id,
            correlation_id=correlation_id,
        )
        audit.process(
            operation=(
                "plain_text_parse"
                if str(recommendation.get("parser") or "").lower() == "plain text"
                else "raganything_parse"
            ),
            status="succeeded",
            context=context,
            stage="parse",
            elapsed_seconds=monotonic() - parse_started,
            raw={
                "parser": recommendation.get("parser"),
                "parse_method": recommendation.get("parse_method"),
            },
        )
        audit.process(
            operation="parse_preview",
            status="succeeded",
            context=context,
            stage="preview_ready",
            elapsed_seconds=monotonic() - started,
        )
        return _parse_preview_response(
            knowledge_base_id=knowledge_base_id,
            document_id=document_id,
            status="preview_ready",
            task=_stored_task_status(task, started),
            profile=parsed["profile"],
            recommendation=parsed["recommendation"],
            source_blocks=parsed["source_blocks"],
            assets=parsed["assets"],
            traceable_chunks=parsed["traceable_chunks"],
            raw=parsed["raw"],
        )
    except Exception as exc:
        message = f"parse failed: {exc}"
        task = store.update_task_status(task_id, "failed", error=message, stage="parse")
        store.record_document(
            knowledge_base_id,
            document_id,
            str(document["title"]),
            str(document["source_file"]),
            "parse_failed",
            file_size=int(document.get("file_size") or 0),
            mime_type=str(document.get("mime_type") or ""),
            last_error=message,
            content_hash=str(document.get("content_hash") or ""),
        )
        context = AuditContext(
            knowledge_base_id=knowledge_base_id,
            document_id=document_id,
            task_id=task_id,
            correlation_id=correlation_id,
        )
        audit.process(
            operation=(
                "plain_text_parse"
                if str(recommendation.get("parser") or "").lower() == "plain text"
                else "raganything_parse"
            ),
            status="failed",
            context=context,
            stage="parse",
            elapsed_seconds=monotonic() - parse_started,
            error_message=message,
        )
        audit.process(
            operation="parse_preview",
            status="failed",
            context=context,
            stage="parse_failed",
            elapsed_seconds=monotonic() - started,
            error_message=message,
        )
        return ParsePreviewResponse(
            document_id=document_id,
            status="parse_failed",
            task=_stored_task_status(task, started, error=message),
            original_view={"items": [], "mappings": []},
            source_blocks=[],
            assets=[],
            traceable_chunks=[],
            raw={},
        )


async def _generate_parse_profile_cache(
    *,
    knowledge_base_id: str,
    document_id: str,
    document: dict,
    recommendation: dict,
    settings: Settings,
    store: ProductStore,
    raganything_parser: RagAnythingDocumentParser,
) -> dict[str, object]:
    base_profile = store.get_document_profile(knowledge_base_id, document_id) or {}
    parse_dir = _raganything_parse_dir(settings, knowledge_base_id, document)
    if str(recommendation["parser"]).lower() == "plain text":
        parsed = _parse_plain_text_document(
            Path(str(document["source_file"])),
            parser=str(recommendation["parser"]),
            parse_method=str(recommendation["parse_method"]),
        )
    else:
        parsed = await raganything_parser.parse_file(
            file_path=Path(str(document["source_file"])),
            output_dir=parse_dir,
            parser=str(recommendation["parser"]),
            parse_method=str(recommendation["parse_method"]),
        )

    content_list = parsed.get("content_list") if isinstance(parsed, dict) else []
    if not isinstance(content_list, list):
        content_list = []
    if isinstance(parsed, dict):
        raw = parsed.get("raw") if isinstance(parsed.get("raw"), dict) else {}
        raw.setdefault("parser", str(recommendation["parser"]))
        raw.setdefault("parse_method", str(recommendation["parse_method"]))
        parsed["raw"] = raw
    parsed_profile = profile_from_parsed_content(
        base_profile=base_profile,
        parsed=parsed if isinstance(parsed, dict) else {},
        content_list=content_list,
        file_size_bytes=int(document.get("file_size") or 0),
    )
    parsed_recommendation = recommendation_from_parsed_content(
        recommendation,
        parsed if isinstance(parsed, dict) else {},
    )
    is_plain_text_parser = str(recommendation["parser"]).lower() == "plain text"
    source_blocks, assets, chunks = normalize_content_list(
        content_list,
        include_text_traceable_chunks=is_plain_text_parser,
    )
    sidecar_raw: dict[str, object] = {}
    lightrag_raw_bundle: dict[str, object] = {}
    if content_list and not is_plain_text_parser:
        sidecar_result = build_sidecar_from_content_list(
            content_list=content_list,
            document_name=str(document["title"]),
            runtime_dir=Path(settings.product_db_path).parent / "sidecar-preview" / knowledge_base_id / document_id,
            settings=settings,
            source_output_dir=parse_dir,
        )
        source_blocks, chunks = _sidecar_preview_blocks_and_chunks(sidecar_result, assets)
        sidecar_raw = _sidecar_preview_raw(sidecar_result)
        backend = store.ensure_lightrag_backend(
            knowledge_base_id,
            settings.lightrag_base_url,
            settings.lightrag_workspace_port_start,
        )
        source_file_path = Path(str(document["source_file"]))
        lightrag_source_filename = _document_lightrag_source_filename(document)
        lightrag_raw_bundle = stage_mineru_raw_bundle_for_lightrag(
            settings=settings,
            backend=backend,
            source_file=source_file_path,
            document_name=_lightrag_upload_filename(
                lightrag_source_filename,
                str(
                    parsed_recommendation.get("indexing_mode")
                    or recommendation.get("indexing_mode")
                    or "full"
                ),
                str(parsed_recommendation.get("parser") or recommendation.get("parser") or ""),
            ),
            content_list=content_list,
            source_output_dir=parse_dir,
        )
    store.save_document_profile(
        knowledge_base_id,
        document_id,
        parsed_profile,
        parsed_recommendation,
    )
    store.replace_source_blocks(knowledge_base_id, document_id, source_blocks)
    store.replace_document_assets(knowledge_base_id, document_id, assets)
    store.replace_traceable_chunks(knowledge_base_id, document_id, chunks)
    return {
        "profile": parsed_profile,
        "recommendation": parsed_recommendation,
        "source_blocks": store.list_source_blocks(knowledge_base_id, document_id),
        "assets": store.list_document_assets(knowledge_base_id, document_id),
        "traceable_chunks": store.list_traceable_chunks(knowledge_base_id, document_id),
        "raw": _parse_raw_with_sidecar(
            parsed.get("raw") if isinstance(parsed, dict) else {},
            sidecar_raw,
            lightrag_raw_bundle,
        ),
    }


def _parse_raw_with_sidecar(
    raw: object,
    sidecar_raw: dict[str, object],
    lightrag_raw_bundle: dict[str, object] | None = None,
) -> dict[str, object]:
    base = dict(raw) if isinstance(raw, dict) else {}
    if sidecar_raw:
        base["sidecar"] = sidecar_raw
    if lightrag_raw_bundle:
        base["lightrag_raw_bundle"] = lightrag_raw_bundle
    return base


def _lightrag_upload_filename(filename: str, indexing_mode: str, parser: str = "") -> str:
    engine = _lightrag_parser_hint(parser)
    options = _lightrag_process_options(indexing_mode, engine)
    if not engine and not options:
        return filename
    if engine and options:
        hint = f"{engine}-{options}"
    elif engine:
        hint = engine
    else:
        hint = f"-{options}"
    stem, separator, suffix = filename.rpartition(".")
    return f"{stem}.[{hint}].{suffix}" if separator else f"{filename}.[{hint}]"


def _lightrag_process_options(indexing_mode: str, engine: str) -> str:
    mode = str(indexing_mode or "full").strip().lower()
    if mode == "quick":
        return "!R"
    if engine == "mineru":
        return "P!"
    return ""


def _lightrag_process_options_from_filename(filename: str, fallback: str = "") -> str:
    matches = re.findall(r"\[([^\]]+)\]", str(filename or ""))
    if not matches:
        return fallback
    candidate = matches[-1].rsplit("-", 1)[-1]
    if candidate and all(char in "FRVPi!" for char in candidate):
        return candidate
    return fallback


def _stable_lightrag_source_filename(
    document_id: str,
    preferred_filename: str,
    source_path: Path,
) -> str:
    clean_name = str(preferred_filename or "").replace("/", "").replace("\\", "")
    clean_name = clean_name.replace("..", "")
    clean_name = "".join(c for c in clean_name if ord(c) >= 32 and c != "\x7f")
    clean_name = clean_name.strip().strip(".")
    if clean_name and clean_name.isascii() and len(Path(clean_name).stem) <= 16:
        return clean_name

    suffix = Path(clean_name).suffix or source_path.suffix
    if not re.fullmatch(r"\.[A-Za-z0-9]{1,10}", suffix or ""):
        suffix = ".bin"
    return f"{document_id}{suffix.lower()}"


def _document_lightrag_source_filename(document: dict[str, Any]) -> str:
    source_path = Path(str(document.get("source_file") or ""))
    preferred_filename = str(document.get("title") or source_path.name)
    if document.get("supersedes_document_id") or int(document.get("version_number") or 1) > 1:
        preferred_filename = ""
    return _stable_lightrag_source_filename(
        str(document.get("id") or "document"),
        preferred_filename,
        source_path,
    )


def _lightrag_parser_hint(parser: str) -> str:
    normalized = str(parser or "").strip().lower().replace("_", "-")
    if normalized in {"", "legacy", "plain text", "plain-text"}:
        return ""
    if not re.fullmatch(r"[a-z0-9-]+", normalized):
        return ""
    return normalized


def _sidecar_preview_raw(sidecar_result: dict[str, object]) -> dict[str, object]:
    sidecar = sidecar_result.get("sidecar") if isinstance(sidecar_result.get("sidecar"), dict) else {}
    return {
        "doc_id": sidecar.get("doc_id"),
        "parse_format": sidecar.get("parse_format"),
        "block_count": sidecar.get("block_count"),
        "blocks_path": sidecar.get("blocks_path"),
        "parsed_dir": sidecar_result.get("parsed_dir"),
        "checks": sidecar_result.get("checks") if isinstance(sidecar_result.get("checks"), dict) else {},
    }


def _sidecar_preview_blocks_and_chunks(
    sidecar_result: dict[str, object],
    assets: list[dict[str, object]],
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    sidecar = sidecar_result.get("sidecar") if isinstance(sidecar_result.get("sidecar"), dict) else {}
    blocks = sidecar.get("blocks") if isinstance(sidecar.get("blocks"), list) else []
    source_blocks: list[dict[str, object]] = []
    traceable_chunks: list[dict[str, object]] = []
    for index, block in enumerate(blocks):
        if not isinstance(block, dict):
            continue
        text = str(block.get("content") or "").strip()
        if not text:
            continue
        block_id = f"block-sidecar-{len(source_blocks) + 1}"
        positions = block.get("positions") if isinstance(block.get("positions"), list) else []
        page_idx = _sidecar_page_idx(positions)
        bbox = _sidecar_first_bbox(positions)
        asset_ids = _sidecar_asset_ids(text, assets)
        source_blocks.append(
            {
                "id": block_id,
                "block_index": len(source_blocks),
                "page_idx": page_idx,
                "block_type": "lightrag_sidecar",
                "text": text,
                "bbox": bbox,
                "asset_id": asset_ids[0] if len(asset_ids) == 1 else None,
                "raw": {
                    "sidecar_blockid": block.get("blockid"),
                    "format": block.get("format"),
                    "heading": block.get("heading"),
                    "parent_headings": block.get("parent_headings") or [],
                    "positions": positions,
                },
            }
        )
        pages = [_sidecar_position_page_idx(position) for position in positions if isinstance(position, dict)]
        pages = [page for page in pages if page is not None]
        traceable_chunks.append(
            {
                "id": f"chunk-sidecar-{len(traceable_chunks) + 1}",
                "chunk_index": len(traceable_chunks),
                "text": text,
                "char_count": len(text),
                "source_type": "lightrag_sidecar",
                "source_block_ids": [block_id],
                "page_start": min(pages) if pages else page_idx,
                "page_end": max(pages) if pages else page_idx,
                "bbox_list": [position.get("range") for position in positions if isinstance(position, dict) and isinstance(position.get("range"), list)],
                "asset_ids": asset_ids,
                "quality_flags": analyze_chunk_quality(text),
            }
        )
    return source_blocks, traceable_chunks


def _sidecar_asset_ids(text: str, assets: list[dict[str, object]]) -> list[str]:
    refs_by_type: dict[str, set[str]] = {"table": set(), "image": set()}
    for tag_match in re.finditer(r"<(table|drawing|image|img)\b[^>]*>", text, flags=re.IGNORECASE):
        tag_name = tag_match.group(1).lower()
        asset_type = "table" if tag_name == "table" else "image"
        for attr_match in re.finditer(
            r"\b(?:id|path|src)=['\"]([^'\"]+)['\"]",
            tag_match.group(0),
            flags=re.IGNORECASE,
        ):
            refs_by_type[asset_type].update(_asset_ref_keys(attr_match.group(1)))

    matched_ids: list[str] = []
    candidates_by_type: dict[str, list[str]] = {"table": [], "image": []}
    matched_types: set[str] = set()
    for asset in assets:
        asset_id = str(asset.get("id") or "").strip()
        asset_type = str(asset.get("asset_type") or "").lower()
        normalized_type = "image" if asset_type in {"image", "drawing"} else asset_type
        if asset_id and normalized_type in candidates_by_type:
            candidates_by_type[normalized_type].append(asset_id)
        refs = refs_by_type.get(normalized_type, set())
        if asset_id and refs and _asset_ref_candidates(asset) & refs:
            matched_ids.append(asset_id)
            matched_types.add(normalized_type)
    for asset_type, refs in refs_by_type.items():
        candidates = candidates_by_type.get(asset_type, [])
        if refs and asset_type not in matched_types and len(candidates) == 1:
            matched_ids.append(candidates[0])
    return matched_ids


def _sidecar_page_idx(positions: list[object]) -> int | None:
    pages = [_sidecar_position_page_idx(position) for position in positions if isinstance(position, dict)]
    pages = [page for page in pages if page is not None]
    return min(pages) if pages else None


def _sidecar_position_page_idx(position: dict[str, object]) -> int | None:
    anchor = position.get("anchor")
    try:
        page_number = int(str(anchor))
    except (TypeError, ValueError):
        return None
    return max(page_number - 1, 0)


def _sidecar_first_bbox(positions: list[object]) -> list[float]:
    for position in positions:
        if not isinstance(position, dict):
            continue
        value = position.get("range")
        if not isinstance(value, list) or len(value) != 4:
            continue
        try:
            return [float(item) for item in value]
        except (TypeError, ValueError):
            return []
    return []


def _cached_parse_preview(
    knowledge_base_id: str,
    document_id: str,
    store: ProductStore,
) -> dict[str, object] | None:
    profile = store.get_document_profile(knowledge_base_id, document_id)
    source_blocks = store.list_source_blocks(knowledge_base_id, document_id)
    if profile is None or not source_blocks:
        return None
    traceable_chunks = store.list_traceable_chunks(knowledge_base_id, document_id)
    recommendation = store.get_document_recommendation(knowledge_base_id, document_id) or {}
    has_text_source = any(
        str(block.get("block_type") or "").lower() in {"text", "list"}
        and str(block.get("text") or "").strip()
        for block in source_blocks
    )
    if has_text_source and not traceable_chunks:
        return None
    if _looks_like_non_plain_legacy_text_chunk_cache(recommendation, traceable_chunks):
        return None
    if _looks_like_legacy_block_preview_cache(source_blocks, traceable_chunks):
        return None
    return {
        "profile": profile,
        "recommendation": recommendation,
        "source_blocks": source_blocks,
        "assets": store.list_document_assets(knowledge_base_id, document_id),
        "traceable_chunks": traceable_chunks,
    }


def _looks_like_non_plain_legacy_text_chunk_cache(
    recommendation: dict,
    traceable_chunks: list[dict],
) -> bool:
    parser = str(recommendation.get("parser") or "").lower()
    if parser == "plain text":
        return False
    if not traceable_chunks:
        return False
    source_types = {str(chunk.get("source_type") or "").lower() for chunk in traceable_chunks}
    return "text" in source_types and "lightrag_sidecar" not in source_types


def _looks_like_legacy_block_preview_cache(
    source_blocks: list[dict],
    traceable_chunks: list[dict],
) -> bool:
    text_block_ids = {
        str(block.get("id"))
        for block in source_blocks
        if str(block.get("block_type") or "").lower() in {"text", "list"}
        and str(block.get("text") or "").strip()
    }
    if len(text_block_ids) < 3:
        return False
    text_chunks = [
        chunk
        for chunk in traceable_chunks
        if str(chunk.get("source_type") or "").lower() == "text"
    ]
    if len(text_chunks) != len(text_block_ids):
        return False
    mapped_ids = []
    for chunk in text_chunks:
        source_block_ids = [str(item) for item in chunk.get("source_block_ids") or []]
        if len(source_block_ids) != 1:
            return False
        mapped_ids.extend(source_block_ids)
    return set(mapped_ids) == text_block_ids


def _parse_preview_response(
    *,
    knowledge_base_id: str,
    document_id: str,
    status: str,
    task: IngestionTaskStatus,
    profile: dict,
    recommendation: dict,
    source_blocks: list[dict],
    assets: list[dict],
    traceable_chunks: list[dict],
    raw: dict,
) -> ParsePreviewResponse:
    return ParsePreviewResponse(
        document_id=document_id,
        status=status,
        task=task,
        source_document_url=f"/v1/knowledge-bases/{knowledge_base_id}/documents/{document_id}/source-file",
        profile=FileProfile(**profile),
        recommendation=Recommendation(**recommendation),
        original_view=_original_view(source_blocks),
        source_blocks=[SourceBlock(**block) for block in source_blocks],
        assets=[DocumentAsset(**asset) for asset in assets],
        traceable_chunks=[TraceableChunk(**chunk) for chunk in traceable_chunks],
        raw=raw,
    )


@app.get(
    "/v1/knowledge-bases/{knowledge_base_id}/documents/{document_id:path}/source-file",
)
def get_document_source_file(
    knowledge_base_id: str,
    document_id: str,
    store: ProductStore = Depends(get_store),
) -> FileResponse:
    document = store.get_document(knowledge_base_id, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found")
    source_file = Path(str(document.get("source_file") or ""))
    if not source_file.exists() or not source_file.is_file():
        raise HTTPException(status_code=404, detail="Source file not found")
    return FileResponse(
        source_file,
        media_type=str(document.get("mime_type") or "application/octet-stream"),
        filename=str(document.get("title") or source_file.name),
        content_disposition_type="inline",
    )


@app.get(
    "/v1/knowledge-bases/{knowledge_base_id}/documents/{document_id:path}/source-blocks",
    response_model=list[SourceBlock],
)
def get_source_blocks(
    knowledge_base_id: str,
    document_id: str,
    store: ProductStore = Depends(get_store),
) -> list[dict]:
    if store.get_document(knowledge_base_id, document_id) is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return store.list_source_blocks(knowledge_base_id, document_id)


@app.get(
    "/v1/knowledge-bases/{knowledge_base_id}/documents/{document_id:path}/assets/{asset_id}",
    response_model=DocumentAsset,
)
def get_document_asset(
    knowledge_base_id: str,
    document_id: str,
    asset_id: str,
    store: ProductStore = Depends(get_store),
) -> dict:
    asset = store.get_document_asset(knowledge_base_id, document_id, asset_id)
    if asset is None:
        raise HTTPException(status_code=404, detail="Document asset not found")
    enriched = _assets_with_preview_urls(knowledge_base_id, document_id, [asset])
    return enriched[0] if enriched else asset


@app.get("/v1/knowledge-bases/{knowledge_base_id}/documents/{document_id:path}/assets/{asset_id}/file")
def get_document_asset_file(
    knowledge_base_id: str,
    document_id: str,
    asset_id: str,
    settings: Settings = Depends(get_settings),
    store: ProductStore = Depends(get_store),
) -> FileResponse:
    asset = _document_asset_for_file(settings, store, knowledge_base_id, document_id, asset_id)
    path = _document_asset_file_path(asset) if asset else None
    if path is None:
        raise HTTPException(status_code=404, detail="Document asset file not found")
    return FileResponse(path)


def _document_asset_for_file(
    settings: Settings,
    store: ProductStore,
    knowledge_base_id: str,
    document_id: str,
    asset_id: str,
) -> dict | None:
    asset = store.get_document_asset(knowledge_base_id, document_id, asset_id)
    if asset:
        return asset
    document = store.get_document(knowledge_base_id, document_id)
    if not document:
        return None
    return _lightrag_sidecar_assets_for_document(settings, store, knowledge_base_id, document).get(asset_id)


def _document_asset_file_path(asset: dict | None) -> Path | None:
    if not asset:
        return None
    raw = asset.get("raw") if isinstance(asset.get("raw"), dict) else {}
    for value in (
        asset.get("stored_path"),
        asset.get("path"),
        raw.get("img_path"),
        raw.get("image_path"),
        raw.get("path"),
        raw.get("src"),
    ):
        if not value:
            continue
        path = Path(str(value))
        if path.is_file():
            return path
    return None


def _parse_plain_text_document(file_path: Path, parser: str, parse_method: str) -> dict:
    text = file_path.read_text(encoding="utf-8", errors="replace")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    content_list = [
        {
            "type": "text",
            "text": line,
            "page_idx": 0,
        }
        for line in lines
    ]
    return {
        "doc_id": file_path.stem,
        "content_list": content_list,
        "enhanced_markdown": text,
        "raw": {
            "parser": parser,
            "parse_method": parse_method,
            "local_plain_text": True,
        },
    }


def _traceable_chunk_text_payload(document: dict, traceable_chunks: list[dict]) -> tuple[list[str], list[str], list[str]]:
    product_document_id = str(document.get("id") or document.get("title") or "document")
    texts: list[str] = []
    file_sources: list[str] = []
    source_traceable_chunk_ids: list[str] = []
    for chunk in traceable_chunks:
        text = str(chunk.get("text") or "").strip()
        if not text:
            continue
        chunk_id = str(chunk.get("id") or f"chunk-{len(texts) + 1}")
        page_start = chunk.get("page_start")
        page_part = f"#page={int(page_start) + 1}" if page_start is not None else ""
        texts.append(text)
        file_sources.append(f"{product_document_id}{page_part}#chunk={chunk_id}")
        source_traceable_chunk_ids.append(chunk_id)
    return texts, file_sources, source_traceable_chunk_ids


@app.post(
    "/v1/knowledge-bases/{knowledge_base_id}/documents/{document_id}/reindex",
    status_code=202,
)
def reindex_document(
    knowledge_base_id: str,
    document_id: str,
    store: ProductStore = Depends(get_store),
    client: LightRagHttpClient = Depends(get_lightrag_client),
) -> dict[str, Any]:
    current = store.get_document(knowledge_base_id, document_id)
    if current is None:
        raise HTTPException(status_code=404, detail="Document not found")
    idempotency_key = f"reindex:{knowledge_base_id}:{document_id}:{current.get('content_hash') or ''}"
    existing = store.get_lifecycle_operation_by_idempotency_key(idempotency_key)
    if existing is not None:
        return existing
    _raise_if_knowledge_base_maintenance(store, knowledge_base_id)
    document = _active_indexed_document(store, knowledge_base_id, document_id)
    candidate = _create_same_content_candidate(
        store,
        knowledge_base_id,
        document,
        copy_parsed_facts=True,
    )
    return _start_same_content_rebuild(
        store,
        client,
        knowledge_base_id,
        document,
        candidate,
        operation_type="document_reindex",
        idempotency_key=idempotency_key,
    )


@app.post(
    "/v1/knowledge-bases/{knowledge_base_id}/documents/{document_id}/reparse",
    status_code=202,
    response_model=None,
)
async def reparse_document(
    knowledge_base_id: str,
    document_id: str,
    settings: Settings = Depends(get_settings),
    store: ProductStore = Depends(get_store),
    client: LightRagHttpClient = Depends(get_lightrag_client),
    raganything_parser: RagAnythingDocumentParser = Depends(get_raganything_parser),
) -> dict[str, Any] | JSONResponse:
    current = store.get_document(knowledge_base_id, document_id)
    if current is None:
        raise HTTPException(status_code=404, detail="Document not found")
    idempotency_key = f"reparse:{knowledge_base_id}:{document_id}:{current.get('content_hash') or ''}"
    existing = store.get_lifecycle_operation_by_idempotency_key(idempotency_key)
    if existing is not None:
        return existing
    _raise_if_knowledge_base_maintenance(store, knowledge_base_id)
    document = _active_indexed_document(store, knowledge_base_id, document_id)
    candidate = _create_same_content_candidate(
        store,
        knowledge_base_id,
        document,
        copy_parsed_facts=False,
    )
    recommendation = store.get_document_recommendation(knowledge_base_id, candidate["id"]) or {}
    try:
        await _generate_parse_profile_cache(
            knowledge_base_id=knowledge_base_id,
            document_id=str(candidate["id"]),
            document=candidate,
            recommendation=recommendation,
            settings=settings,
            store=store,
            raganything_parser=raganything_parser,
        )
    except Exception as exc:
        message = f"reparse failed: {exc}"
        store.update_document_index_state(
            knowledge_base_id,
            str(candidate["id"]),
            "parse_failed",
            last_error=message,
        )
        return JSONResponse(
            status_code=502,
            content={
                "status": "failed",
                "stage": "reparse_failed",
                "document_id": document_id,
                "replacement_document_id": candidate["id"],
                "error": message,
            },
        )
    store.update_document_index_state(
        knowledge_base_id,
        str(candidate["id"]),
        "preview_ready",
    )
    candidate = store.get_document(knowledge_base_id, str(candidate["id"])) or candidate
    return _start_same_content_rebuild(
        store,
        client,
        knowledge_base_id,
        document,
        candidate,
        operation_type="document_reparse",
        idempotency_key=idempotency_key,
    )


def _active_indexed_document(
    store: ProductStore,
    knowledge_base_id: str,
    document_id: str,
) -> dict[str, Any]:
    document = store.get_document(knowledge_base_id, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found")
    if not bool(document.get("is_active")):
        raise HTTPException(status_code=409, detail="Only the active document version can be rebuilt")
    if str(document.get("status") or "").lower() != "indexed":
        raise HTTPException(status_code=409, detail="Document must be indexed before it can be rebuilt")
    return document


def _create_same_content_candidate(
    store: ProductStore,
    knowledge_base_id: str,
    document: dict[str, Any],
    *,
    copy_parsed_facts: bool,
) -> dict[str, Any]:
    source_path = Path(str(document.get("source_file") or ""))
    if not source_path.is_file():
        raise HTTPException(status_code=409, detail="Document source file is unavailable")
    candidate_id = f"doc-{uuid4().hex[:12]}"
    candidate_path = source_path.parent / f"{candidate_id}{source_path.suffix.lower()}"
    candidate_path.write_bytes(source_path.read_bytes())
    version_group_id = str(document.get("version_group_id") or document["id"])
    candidate = store.record_document(
        knowledge_base_id,
        candidate_id,
        str(document.get("title") or source_path.name),
        str(candidate_path),
        "preview_ready" if copy_parsed_facts else "reparse_pending",
        file_size=int(document.get("file_size") or candidate_path.stat().st_size),
        mime_type=str(document.get("mime_type") or "application/octet-stream"),
        content_hash=str(document.get("content_hash") or ""),
        supersedes_document_id=str(document["id"]),
        version_group_id=version_group_id,
        version_number=store.next_document_version_number(knowledge_base_id, version_group_id),
        is_active=False,
    )
    store.save_document_profile(
        knowledge_base_id,
        candidate_id,
        store.get_document_profile(knowledge_base_id, str(document["id"])) or {},
        store.get_document_recommendation(knowledge_base_id, str(document["id"])) or {},
    )
    if copy_parsed_facts:
        store.replace_source_blocks(
            knowledge_base_id,
            candidate_id,
            store.list_source_blocks(knowledge_base_id, str(document["id"])),
        )
        store.replace_document_assets(
            knowledge_base_id,
            candidate_id,
            store.list_document_assets(knowledge_base_id, str(document["id"])),
        )
        store.replace_traceable_chunks(
            knowledge_base_id,
            candidate_id,
            store.list_traceable_chunks(knowledge_base_id, str(document["id"])),
        )
    return candidate


def _start_same_content_rebuild(
    store: ProductStore,
    client: LightRagHttpClient,
    knowledge_base_id: str,
    old_document: dict[str, Any],
    candidate: dict[str, Any],
    *,
    operation_type: str,
    idempotency_key: str,
) -> dict[str, Any]:
    operation = store.create_lifecycle_operation(
        operation_type=operation_type,
        knowledge_base_id=knowledge_base_id,
        document_id=str(old_document["id"]),
        replacement_document_id=str(candidate["id"]),
        idempotency_key=idempotency_key,
        snapshot_json={"mode": "same_content_rebuild"},
    )
    source_filename = _document_lightrag_source_filename(old_document)
    recommendation = store.get_document_recommendation(
        knowledge_base_id, str(old_document["id"])
    ) or {}
    upstream_doc_ids = _lightrag_document_ids_for_upload(
        client,
        source_filename=source_filename,
        upload_filename=client.upload_filename(
            source_filename,
            str(recommendation.get("indexing_mode") or "full"),
            str(recommendation.get("parser") or ""),
        ),
    )
    if not upstream_doc_ids:
        return store.update_lifecycle_operation(
            str(operation["id"]),
            status="recovery_required",
            stage="old_upstream_mapping_missing",
            error_message="The active index could not be mapped to a LightRAG document.",
            finished=True,
        )
    snapshot = dict(operation.get("snapshot_json") or {})
    snapshot["upstream_doc_ids"] = upstream_doc_ids
    store.set_knowledge_base_maintenance(
        knowledge_base_id,
        operation_id=str(operation["id"]),
        reason=operation_type,
    )
    operation = store.update_lifecycle_operation(
        str(operation["id"]),
        status="running",
        stage="deleting_old",
        snapshot_json=snapshot,
    )
    try:
        deletion = client.delete_document(
            upstream_doc_ids,
            delete_file=True,
            delete_llm_cache=True,
        )
    except LightRagClientError as exc:
        store.clear_knowledge_base_maintenance(knowledge_base_id)
        return store.update_lifecycle_operation(
            str(operation["id"]),
            status="recovery_required",
            stage="delete_old_request_failed",
            error_message=str(exc),
            finished=True,
        )
    status = str(
        getattr(deletion, "status", "")
        or (deletion.get("status") if isinstance(deletion, dict) else "")
    ).lower()
    if status != "deletion_started":
        store.clear_knowledge_base_maintenance(knowledge_base_id)
        return store.update_lifecycle_operation(
            str(operation["id"]),
            status="pending_retry" if status == "busy" else "recovery_required",
            stage="delete_old_busy" if status == "busy" else "delete_old_request_failed",
            result_json={"delete_status": status},
            error_message=f"LightRAG deletion returned {status or 'unknown'}.",
            finished=status != "busy",
        )
    return store.update_lifecycle_operation(
        str(operation["id"]),
        status="running",
        stage="waiting_upstream_delete",
        result_json={"delete_status": status},
    )


@app.delete(
    "/v1/knowledge-bases/{knowledge_base_id}/documents/{document_id}",
    status_code=202,
)
def delete_document(
    knowledge_base_id: str,
    document_id: str,
    store: ProductStore = Depends(get_store),
    client: LightRagHttpClient = Depends(get_lightrag_client),
) -> dict[str, Any]:
    idempotency_key = f"delete:{knowledge_base_id}:{document_id}"
    existing = store.get_lifecycle_operation_by_idempotency_key(idempotency_key)
    if existing is not None and existing.get("stage") != "delete_busy":
        return existing
    document = store.get_document(knowledge_base_id, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found")
    if str(document.get("status") or "").lower() == "deleted":
        raise HTTPException(status_code=409, detail="Document is already deleted")
    source_filename = _document_lightrag_source_filename(document)
    recommendation = store.get_document_recommendation(knowledge_base_id, document_id) or {}
    upstream_doc_ids = _lightrag_document_ids_for_upload(
        client,
        source_filename=source_filename,
        upload_filename=client.upload_filename(
            source_filename,
            str(recommendation.get("indexing_mode") or "full"),
            str(recommendation.get("parser") or ""),
        ),
    )
    operation = existing or store.create_lifecycle_operation(
        operation_type="document_delete",
        knowledge_base_id=knowledge_base_id,
        document_id=document_id,
        idempotency_key=idempotency_key,
        snapshot_json={
            "previous_status": str(document.get("status") or ""),
            "previous_is_active": bool(document.get("is_active")),
        },
    )
    if not upstream_doc_ids and str(document.get("status") or "").lower() in {
        "indexed",
        "indexing",
        "processed",
    }:
        return store.update_lifecycle_operation(
            str(operation["id"]),
            status="recovery_required",
            stage="upstream_mapping_missing",
            error_message="The indexed document could not be mapped to LightRAG.",
            finished=True,
        )
    snapshot = dict(operation.get("snapshot_json") or {})
    snapshot["upstream_doc_ids"] = upstream_doc_ids
    store.set_knowledge_base_maintenance(
        knowledge_base_id,
        operation_id=str(operation["id"]),
        reason="document_delete",
    )
    store.set_document_lifecycle_state(
        knowledge_base_id,
        document_id,
        status="deleting",
        is_active=False,
    )
    if not upstream_doc_ids:
        return store.update_lifecycle_operation(
            str(operation["id"]),
            status="running",
            stage="waiting_upstream_delete",
            snapshot_json=snapshot,
            result_json={"delete_status": "not_present"},
        )
    try:
        deletion = client.delete_document(
            upstream_doc_ids,
            delete_file=True,
            delete_llm_cache=True,
        )
    except LightRagClientError as exc:
        _restore_document_after_delete_failure(store, knowledge_base_id, document_id, snapshot, str(exc))
        store.clear_knowledge_base_maintenance(knowledge_base_id)
        return store.update_lifecycle_operation(
            str(operation["id"]),
            status="recovery_required",
            stage="delete_request_failed",
            snapshot_json=snapshot,
            error_message=str(exc),
            finished=True,
        )
    delete_status = str(
        getattr(deletion, "status", "")
        or (deletion.get("status") if isinstance(deletion, dict) else "")
    ).lower()
    if delete_status == "busy":
        _restore_document_after_delete_failure(
            store,
            knowledge_base_id,
            document_id,
            snapshot,
            "LightRAG deletion is busy.",
        )
        store.clear_knowledge_base_maintenance(knowledge_base_id)
        return store.update_lifecycle_operation(
            str(operation["id"]),
            status="pending_retry",
            stage="delete_busy",
            attempt=int(operation.get("attempt") or 1) + 1,
            snapshot_json=snapshot,
            result_json={"delete_status": delete_status},
            error_message="LightRAG deletion is busy.",
        )
    if delete_status not in {"deletion_started", "accepted", "success", "succeeded"}:
        _restore_document_after_delete_failure(
            store,
            knowledge_base_id,
            document_id,
            snapshot,
            f"Unexpected deletion status: {delete_status or 'unknown'}",
        )
        store.clear_knowledge_base_maintenance(knowledge_base_id)
        return store.update_lifecycle_operation(
            str(operation["id"]),
            status="recovery_required",
            stage="delete_request_failed",
            snapshot_json=snapshot,
            result_json={"delete_status": delete_status},
            error_message=f"Unexpected deletion status: {delete_status or 'unknown'}",
            finished=True,
        )
    return store.update_lifecycle_operation(
        str(operation["id"]),
        status="running",
        stage="waiting_upstream_delete",
        snapshot_json=snapshot,
        result_json={"delete_status": delete_status},
    )


@app.post(
    "/v1/knowledge-bases/{knowledge_base_id}/documents/{document_id}/replace",
    status_code=202,
)
def replace_document_version(
    knowledge_base_id: str,
    document_id: str,
    store: ProductStore = Depends(get_store),
    client: LightRagHttpClient = Depends(get_lightrag_client),
) -> dict[str, Any]:
    replacement = store.get_document(knowledge_base_id, document_id)
    if replacement is None:
        raise HTTPException(status_code=404, detail="Replacement document not found")
    old_document_id = str(replacement.get("supersedes_document_id") or "")
    old_document = store.get_document(knowledge_base_id, old_document_id)
    if old_document is None or not bool(old_document.get("is_active")):
        raise HTTPException(status_code=409, detail="Active document version not found")
    if bool(replacement.get("is_active")):
        raise HTTPException(status_code=409, detail="Replacement version is already active")
    if str(replacement.get("status") or "").lower() != "indexed":
        raise HTTPException(
            status_code=409,
            detail="Replacement version must finish indexing before activation",
        )

    operation = store.create_lifecycle_operation(
        operation_type="document_replace",
        knowledge_base_id=knowledge_base_id,
        document_id=old_document_id,
        replacement_document_id=document_id,
        idempotency_key=f"replace:{knowledge_base_id}:{old_document_id}:{document_id}",
        snapshot_json={
            "old_document_status": str(old_document.get("status") or ""),
            "new_document_status": str(replacement.get("status") or ""),
        },
    )
    if operation["stage"] not in {"pending", "delete_old_busy"}:
        return operation

    source_filename = _document_lightrag_source_filename(old_document)
    recommendation = store.get_document_recommendation(knowledge_base_id, old_document_id) or {}
    upload_filename = client.upload_filename(
        source_filename,
        str(recommendation.get("indexing_mode") or "full"),
        str(recommendation.get("parser") or ""),
    )
    upstream_doc_ids = _lightrag_document_ids_for_upload(
        client,
        source_filename=source_filename,
        upload_filename=upload_filename,
    )
    if not upstream_doc_ids:
        return store.update_lifecycle_operation(
            str(operation["id"]),
            status="recovery_required",
            stage="old_upstream_mapping_missing",
            error_message="The active version could not be mapped to a LightRAG document.",
            finished=True,
        )

    snapshot = dict(operation.get("snapshot_json") or {})
    snapshot["upstream_doc_ids"] = upstream_doc_ids
    store.set_knowledge_base_maintenance(
        knowledge_base_id,
        operation_id=str(operation["id"]),
        reason="document_version_replacement",
    )
    operation = store.update_lifecycle_operation(
        str(operation["id"]),
        status="running",
        stage="deleting_old",
        snapshot_json=snapshot,
    )
    try:
        delete_result = client.delete_document(
            upstream_doc_ids,
            delete_file=True,
            delete_llm_cache=True,
        )
    except LightRagClientError as exc:
        store.clear_knowledge_base_maintenance(knowledge_base_id)
        return store.update_lifecycle_operation(
            str(operation["id"]),
            status="recovery_required",
            stage="delete_old_request_failed",
            error_message=str(exc),
            finished=True,
        )

    delete_status = str(
        getattr(delete_result, "status", "")
        or (delete_result.get("status") if isinstance(delete_result, dict) else "")
    ).lower()
    if delete_status == "busy":
        store.clear_knowledge_base_maintenance(knowledge_base_id)
        return store.update_lifecycle_operation(
            str(operation["id"]),
            status="pending_retry",
            stage="delete_old_busy",
            attempt=int(operation.get("attempt") or 1) + 1,
            result_json={"delete_status": delete_status},
            error_message="LightRAG deletion is busy; retry the same operation.",
        )
    if delete_status not in {"deletion_started", "accepted", "success", "succeeded"}:
        store.clear_knowledge_base_maintenance(knowledge_base_id)
        return store.update_lifecycle_operation(
            str(operation["id"]),
            status="recovery_required",
            stage="delete_old_request_failed",
            result_json={"delete_status": delete_status},
            error_message=f"Unexpected LightRAG deletion status: {delete_status or 'unknown'}",
            finished=True,
        )
    return store.update_lifecycle_operation(
        str(operation["id"]),
        status="running",
        stage="waiting_upstream_delete",
        result_json={"delete_status": delete_status},
    )


@app.get(
    "/v1/knowledge-bases/{knowledge_base_id}/lifecycle-operations/{operation_id}",
)
def get_lifecycle_operation(
    knowledge_base_id: str,
    operation_id: str,
    settings: Settings = Depends(get_settings),
    store: ProductStore = Depends(get_store),
    client: LightRagHttpClient = Depends(get_lightrag_client),
    manager: LightRagWorkspaceManager = Depends(get_workspace_manager),
) -> dict[str, Any]:
    operation = store.get_lifecycle_operation(operation_id)
    if operation is None or str(operation.get("knowledge_base_id")) != knowledge_base_id:
        raise HTTPException(status_code=404, detail="Lifecycle operation not found")
    if operation.get("operation_type") == "knowledge_base_delete":
        return _reconcile_knowledge_base_delete(settings, store, client, manager, operation)
    if operation.get("operation_type") == "document_delete":
        return _reconcile_document_delete(settings, store, client, operation)
    if (operation.get("snapshot_json") or {}).get("mode") == "same_content_rebuild":
        return _reconcile_same_content_rebuild(
            settings,
            store,
            client,
            operation,
        )
    return reconcile_document_replacement(store, client, operation)


@app.post(
    "/v1/knowledge-bases/{knowledge_base_id}/lifecycle-operations/{operation_id}/retry",
)
def retry_lifecycle_operation(
    knowledge_base_id: str,
    operation_id: str,
    settings: Settings = Depends(get_settings),
    store: ProductStore = Depends(get_store),
    client: LightRagHttpClient = Depends(get_lightrag_client),
    manager: LightRagWorkspaceManager = Depends(get_workspace_manager),
) -> dict[str, Any]:
    operation = store.get_lifecycle_operation(operation_id)
    if operation is None or str(operation.get("knowledge_base_id")) != knowledge_base_id:
        raise HTTPException(status_code=404, detail="Lifecycle operation not found")
    if operation.get("status") not in {"recovery_required", "pending_retry", "failed"}:
        raise HTTPException(status_code=409, detail="Lifecycle operation is not retryable")
    operation_type = str(operation.get("operation_type") or "")
    if operation_type not in {"document_delete", "knowledge_base_delete"}:
        raise HTTPException(
            status_code=409,
            detail="This lifecycle operation does not support manual retry yet",
        )

    snapshot = dict(operation.get("snapshot_json") or {})
    upstream_doc_ids = [str(item) for item in snapshot.get("upstream_doc_ids") or []]
    needs_delete_request = str(operation.get("stage") or "") not in {
        "local_cleanup_failed",
        "workspace_cleanup_failed",
    }
    delete_status = "already_absent"
    if needs_delete_request and upstream_doc_ids:
        try:
            deletion = client.delete_document(
                upstream_doc_ids,
                delete_file=True,
                delete_llm_cache=True,
            )
        except LightRagClientError as exc:
            return store.update_lifecycle_operation(
                operation_id,
                status="recovery_required",
                stage="delete_request_failed",
                attempt=int(operation.get("attempt") or 1) + 1,
                error_message=str(exc),
                finished=True,
            )
        delete_status = str(
            getattr(deletion, "status", "")
            or (deletion.get("status") if isinstance(deletion, dict) else "")
        ).lower()
        if delete_status not in {"deletion_started", "accepted", "success", "succeeded"}:
            return store.update_lifecycle_operation(
                operation_id,
                status="pending_retry" if delete_status == "busy" else "recovery_required",
                stage="delete_busy" if delete_status == "busy" else "delete_request_failed",
                attempt=int(operation.get("attempt") or 1) + 1,
                result_json={"delete_status": delete_status},
                error_message=f"LightRAG deletion returned {delete_status or 'unknown'}.",
                finished=delete_status != "busy",
            )

    reopened = store.update_lifecycle_operation(
        operation_id,
        status="running",
        stage="waiting_upstream_delete",
        attempt=int(operation.get("attempt") or 1) + 1,
        result_json={"delete_status": delete_status},
        reopen=True,
    )
    if operation_type == "knowledge_base_delete":
        return _reconcile_knowledge_base_delete(settings, store, client, manager, reopened)
    return _reconcile_document_delete(settings, store, client, reopened)


def _reconcile_knowledge_base_delete(
    settings: Settings,
    store: ProductStore,
    client: LightRagHttpClient,
    manager: LightRagWorkspaceManager,
    operation: dict[str, Any],
) -> dict[str, Any]:
    if operation.get("status") in {"succeeded", "recovery_required", "failed"}:
        return operation
    if operation.get("stage") != "waiting_upstream_delete":
        return operation
    knowledge_base_id = str(operation["knowledge_base_id"])
    snapshot = dict(operation.get("snapshot_json") or {})
    verifications = [
        verify_lightrag_document_deleted(client, str(doc_id))
        for doc_id in snapshot.get("upstream_doc_ids") or []
    ]
    failed = next((item for item in verifications if item.status == "failed"), None)
    if failed is not None:
        return store.update_lifecycle_operation(
            str(operation["id"]),
            status="recovery_required",
            stage="partial_delete_failed",
            error_message=failed.message,
            finished=True,
        )
    if verifications and not all(item.complete for item in verifications):
        return operation

    for document_snapshot in snapshot.get("documents") or []:
        document_id = str(document_snapshot.get("document_id") or "")
        document = store.get_document(knowledge_base_id, document_id)
        if document is None:
            continue
        try:
            _cleanup_product_document_runtime(
                settings,
                store,
                knowledge_base_id,
                document,
            )
        except OSError as exc:
            return store.update_lifecycle_operation(
                str(operation["id"]),
                status="recovery_required",
                stage="local_cleanup_failed",
                error_message=f"{document_id}: {exc}",
                finished=True,
            )
        store.purge_document_runtime_records(knowledge_base_id, document_id)
        store.soft_delete_document(knowledge_base_id, document_id)
    try:
        _cleanup_knowledge_base_workspace(settings, store, manager, knowledge_base_id)
    except OSError as exc:
        return store.update_lifecycle_operation(
            str(operation["id"]),
            status="recovery_required",
            stage="workspace_cleanup_failed",
            error_message=str(exc),
            finished=True,
        )
    store.set_knowledge_base_state(
        knowledge_base_id,
        status="deleted",
        deleted=True,
    )
    store.set_knowledge_base_maintenance(
        knowledge_base_id,
        operation_id=str(operation["id"]),
        reason="knowledge_base_deleted",
    )
    return store.update_lifecycle_operation(
        str(operation["id"]),
        status="succeeded",
        stage="completed",
        result_json={
            "deleted_knowledge_base_id": knowledge_base_id,
            "deleted_document_count": len(snapshot.get("documents") or []),
            "audit_retained": True,
            "cache_cleanup_scope": "chunk_linked_only",
        },
        finished=True,
    )


def _cleanup_knowledge_base_workspace(
    settings: Settings,
    store: ProductStore,
    manager: LightRagWorkspaceManager,
    knowledge_base_id: str,
) -> None:
    backend = store.get_lightrag_backend(knowledge_base_id)
    if not backend or backend.get("is_legacy") or not backend.get("workspace"):
        return
    manager.stop(backend)
    runtime_root = Path(settings.lightrag_workspace_runtime_root).resolve()
    workspace_dir = (runtime_root / str(backend["workspace"])).resolve()
    if not workspace_dir.is_relative_to(runtime_root) or workspace_dir == runtime_root:
        raise OSError(f"Refusing to remove workspace outside runtime root: {workspace_dir}")
    if workspace_dir.exists():
        shutil.rmtree(workspace_dir)


def _reconcile_document_delete(
    settings: Settings,
    store: ProductStore,
    client: LightRagHttpClient,
    operation: dict[str, Any],
) -> dict[str, Any]:
    if operation.get("status") in {"succeeded", "recovery_required", "failed"}:
        return operation
    if operation.get("stage") != "waiting_upstream_delete":
        return operation
    knowledge_base_id = str(operation["knowledge_base_id"])
    document_id = str(operation["document_id"])
    snapshot = dict(operation.get("snapshot_json") or {})
    verifications = [
        verify_lightrag_document_deleted(client, str(doc_id))
        for doc_id in snapshot.get("upstream_doc_ids") or []
    ]
    failed = next((item for item in verifications if item.status == "failed"), None)
    if failed is not None:
        _restore_document_after_delete_failure(
            store,
            knowledge_base_id,
            document_id,
            snapshot,
            failed.message,
        )
        store.clear_knowledge_base_maintenance(knowledge_base_id)
        return store.update_lifecycle_operation(
            str(operation["id"]),
            status="recovery_required",
            stage="delete_failed",
            error_message=failed.message,
            finished=True,
        )
    if verifications and not all(item.complete for item in verifications):
        return operation
    document = store.get_document(knowledge_base_id, document_id)
    if document is None:
        return store.update_lifecycle_operation(
            str(operation["id"]),
            status="recovery_required",
            stage="product_document_missing",
            error_message="Product document row is missing.",
            finished=True,
        )
    try:
        _cleanup_product_document_runtime(
            settings,
            store,
            knowledge_base_id,
            document,
        )
    except OSError as exc:
        return store.update_lifecycle_operation(
            str(operation["id"]),
            status="recovery_required",
            stage="local_cleanup_failed",
            error_message=str(exc),
            finished=True,
        )
    store.purge_document_runtime_records(knowledge_base_id, document_id)
    store.soft_delete_document(knowledge_base_id, document_id)
    store.clear_knowledge_base_maintenance(knowledge_base_id)
    return store.update_lifecycle_operation(
        str(operation["id"]),
        status="succeeded",
        stage="completed",
        result_json={
            "deleted_document_id": document_id,
            "audit_retained": True,
            "cache_cleanup_scope": "chunk_linked_only",
        },
        finished=True,
    )


def _restore_document_after_delete_failure(
    store: ProductStore,
    knowledge_base_id: str,
    document_id: str,
    snapshot: dict[str, Any],
    error_message: str,
) -> None:
    store.set_document_lifecycle_state(
        knowledge_base_id,
        document_id,
        status=str(snapshot.get("previous_status") or "indexed"),
        is_active=bool(snapshot.get("previous_is_active", True)),
        last_error=error_message,
    )


def _cleanup_product_document_runtime(
    settings: Settings,
    store: ProductStore,
    knowledge_base_id: str,
    document: dict[str, Any],
) -> None:
    runtime_root = Path(settings.product_db_path).parent.resolve()
    source_path = Path(str(document.get("source_file") or ""))
    _unlink_product_owned_file(runtime_root, source_path)

    sidecar_dir = (
        runtime_root
        / "sidecar-preview"
        / knowledge_base_id
        / str(document["id"])
    )
    _remove_product_owned_tree(runtime_root, sidecar_dir)

    parse_dir = _raganything_parse_dir(settings, knowledge_base_id, document)
    uses_unique_parse_dir = (
        document.get("supersedes_document_id")
        or int(document.get("version_number") or 1) > 1
    )
    other_same_title = any(
        str(item.get("id")) != str(document["id"])
        and str(item.get("title")) == str(document.get("title"))
        for item in store.list_documents(knowledge_base_id)
    )
    if uses_unique_parse_dir or not other_same_title:
        _remove_product_owned_tree(runtime_root, parse_dir)


def _unlink_product_owned_file(runtime_root: Path, path: Path) -> None:
    if not path.exists():
        return
    resolved = path.resolve()
    if not resolved.is_relative_to(runtime_root):
        return
    resolved.unlink()


def _remove_product_owned_tree(runtime_root: Path, path: Path) -> None:
    if not path.exists():
        return
    resolved = path.resolve()
    if not resolved.is_relative_to(runtime_root) or resolved == runtime_root:
        raise OSError(f"Refusing to remove runtime path outside product root: {resolved}")
    shutil.rmtree(resolved)


def _reconcile_same_content_rebuild(
    settings: Settings,
    store: ProductStore,
    client: LightRagHttpClient,
    operation: dict[str, Any],
) -> dict[str, Any]:
    if operation.get("status") in {
        "succeeded",
        "failed_recovered",
        "recovery_required",
        "failed",
    }:
        return operation
    knowledge_base_id = str(operation["knowledge_base_id"])
    old_document = store.get_document(knowledge_base_id, str(operation["document_id"]))
    candidate = store.get_document(
        knowledge_base_id,
        str(operation["replacement_document_id"]),
    )
    if old_document is None or candidate is None:
        return store.update_lifecycle_operation(
            str(operation["id"]),
            status="recovery_required",
            stage="product_snapshot_missing",
            error_message="The rebuild document snapshot is missing.",
            finished=True,
        )
    stage = str(operation.get("stage") or "")
    snapshot = dict(operation.get("snapshot_json") or {})

    if stage == "waiting_upstream_delete":
        verifications = [
            verify_lightrag_document_deleted(client, str(doc_id))
            for doc_id in snapshot.get("upstream_doc_ids") or []
        ]
        failed = next((item for item in verifications if item.status == "failed"), None)
        if failed is not None:
            store.clear_knowledge_base_maintenance(knowledge_base_id)
            return store.update_lifecycle_operation(
                str(operation["id"]),
                status="recovery_required",
                stage="delete_old_failed",
                error_message=failed.message,
                finished=True,
            )
        if not verifications or not all(item.complete for item in verifications):
            return operation
        try:
            result = _submit_rebuild_document(
                settings,
                store,
                client,
                knowledge_base_id,
                candidate,
            )
        except LightRagClientError as exc:
            return _start_previous_index_restore(
                settings,
                store,
                client,
                operation,
                old_document,
                candidate,
                str(exc),
            )
        snapshot["new_track_id"] = result.task_id
        store.update_document_index_state(
            knowledge_base_id,
            str(candidate["id"]),
            "indexing",
        )
        return store.update_lifecycle_operation(
            str(operation["id"]),
            status="running",
            stage="waiting_new_index",
            snapshot_json=snapshot,
            result_json={"new_track_id": result.task_id},
        )

    if stage == "waiting_new_index":
        track_status = _safe_get_track_status(client, str(snapshot.get("new_track_id") or ""))
        ready, chunk_count = _lightrag_index_ready_for_product(
            settings,
            store,
            knowledge_base_id,
            candidate,
            track_status,
        )
        if ready:
            store.update_document_index_state(
                knowledge_base_id,
                str(candidate["id"]),
                "indexed",
                chunk_count=chunk_count,
            )
            store.activate_replacement(
                knowledge_base_id,
                str(old_document["id"]),
                str(candidate["id"]),
            )
            store.clear_knowledge_base_maintenance(knowledge_base_id)
            return store.update_lifecycle_operation(
                str(operation["id"]),
                status="succeeded",
                stage="completed",
                result_json={
                    "active_document_id": str(candidate["id"]),
                    "final_chunk_count": chunk_count,
                    "cache_cleanup_scope": "chunk_linked_only",
                },
                finished=True,
            )
        if _lightrag_track_failed(track_status):
            return _start_previous_index_restore(
                settings,
                store,
                client,
                operation,
                old_document,
                candidate,
                _lightrag_track_error(track_status),
            )
        return operation

    if stage == "waiting_restore_index":
        track_status = _safe_get_track_status(
            client,
            str(snapshot.get("restore_track_id") or ""),
        )
        ready, chunk_count = _lightrag_index_ready_for_product(
            settings,
            store,
            knowledge_base_id,
            old_document,
            track_status,
        )
        if ready:
            store.update_document_index_state(
                knowledge_base_id,
                str(old_document["id"]),
                "indexed",
                chunk_count=chunk_count,
            )
            store.update_document_index_state(
                knowledge_base_id,
                str(candidate["id"]),
                "failed",
                last_error=str(operation.get("error_message") or "rebuild failed"),
            )
            store.clear_knowledge_base_maintenance(knowledge_base_id)
            return store.update_lifecycle_operation(
                str(operation["id"]),
                status="failed_recovered",
                stage="previous_index_restored",
                result_json={
                    "active_document_id": str(old_document["id"]),
                    "final_chunk_count": chunk_count,
                    "cache_cleanup_scope": "chunk_linked_only",
                },
                finished=True,
            )
        if _lightrag_track_failed(track_status):
            if not snapshot.get("reprocess_failed_called"):
                try:
                    client.reprocess_abnormal_documents()
                except LightRagClientError as exc:
                    return store.update_lifecycle_operation(
                        str(operation["id"]),
                        status="recovery_required",
                        stage="restore_failed",
                        error_message=str(exc),
                        finished=True,
                    )
                snapshot["reprocess_failed_called"] = True
                return store.update_lifecycle_operation(
                    str(operation["id"]),
                    status="running",
                    stage="waiting_restore_index",
                    snapshot_json=snapshot,
                )
            return store.update_lifecycle_operation(
                str(operation["id"]),
                status="recovery_required",
                stage="restore_failed",
                error_message=_lightrag_track_error(track_status),
                finished=True,
            )
        return operation

    return operation


def _submit_rebuild_document(
    settings: Settings,
    store: ProductStore,
    client: LightRagHttpClient,
    knowledge_base_id: str,
    document: dict[str, Any],
) -> SubmitDocumentResult:
    source_path = Path(str(document.get("source_file") or ""))
    if not source_path.is_file():
        raise LightRagClientError("Rebuild source file is unavailable.")
    recommendation = store.get_document_recommendation(
        knowledge_base_id,
        str(document["id"]),
    ) or {}
    indexing_mode = str(recommendation.get("indexing_mode") or "full")
    parser = str(recommendation.get("parser") or "")
    source_filename = _document_lightrag_source_filename(document)
    if _lightrag_parser_hint(parser) == "mineru":
        try:
            _stage_existing_parse_for_lightrag(
                settings=settings,
                store=store,
                knowledge_base_id=knowledge_base_id,
                document=document,
                source_file=source_path,
                document_name=client.upload_filename(source_filename, indexing_mode, parser),
            )
        except LightRagClientError as exc:
            if "parse output is missing" not in str(exc):
                raise
    return client.upload_file(
        source_filename,
        source_path.read_bytes(),
        str(document.get("mime_type") or "application/octet-stream"),
        indexing_mode,
        parser=parser,
    )


def _start_previous_index_restore(
    settings: Settings,
    store: ProductStore,
    client: LightRagHttpClient,
    operation: dict[str, Any],
    old_document: dict[str, Any],
    candidate: dict[str, Any],
    rebuild_error: str,
) -> dict[str, Any]:
    knowledge_base_id = str(operation["knowledge_base_id"])
    store.update_document_index_state(
        knowledge_base_id,
        str(candidate["id"]),
        "failed",
        last_error=rebuild_error,
    )
    try:
        restore_result = _submit_rebuild_document(
            settings,
            store,
            client,
            knowledge_base_id,
            old_document,
        )
    except LightRagClientError as exc:
        return store.update_lifecycle_operation(
            str(operation["id"]),
            status="recovery_required",
            stage="restore_submit_failed",
            error_message=f"{rebuild_error}; restore failed: {exc}",
            finished=True,
        )
    snapshot = dict(operation.get("snapshot_json") or {})
    snapshot["restore_track_id"] = restore_result.task_id
    store.update_document_index_state(
        knowledge_base_id,
        str(old_document["id"]),
        "indexing",
        last_error=rebuild_error,
    )
    return store.update_lifecycle_operation(
        str(operation["id"]),
        status="running",
        stage="waiting_restore_index",
        snapshot_json=snapshot,
        result_json={"restore_track_id": restore_result.task_id},
        error_message=rebuild_error,
    )


@app.post(
    "/v1/knowledge-bases/{knowledge_base_id}/documents/{document_id:path}/confirm-index",
    response_model=ConfirmIndexResponse,
)
def confirm_index(
    knowledge_base_id: str,
    document_id: str,
    request: ConfirmIndexRequest,
    settings: Settings = Depends(get_settings),
    store: ProductStore = Depends(get_store),
    client: LightRagHttpClient = Depends(get_lightrag_client),
):
    started = monotonic()
    _raise_if_knowledge_base_maintenance(store, knowledge_base_id)
    document = store.get_document(knowledge_base_id, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found")
    correlation_id = str(document.get("correlation_id") or f"corr-{uuid4().hex}")
    audit = UsageAudit(store)
    audit_context = AuditContext(
        workspace=_usage_workspace(store, knowledge_base_id),
        knowledge_base_id=knowledge_base_id,
        document_id=document_id,
        correlation_id=correlation_id,
    )
    document_status = str(document["status"]).lower()
    if document_status == "indexing":
        _reconcile_indexing_tasks(store, knowledge_base_id, client, settings)
        document = store.get_document(knowledge_base_id, document_id)
        if document is None:
            raise HTTPException(status_code=404, detail="Document not found")
        document_status = str(document["status"]).lower()
    if document_status == "indexed" and not request.replace_existing:
        task = store.record_task(
            f"index-skip-{uuid4().hex}",
            knowledge_base_id,
            document_id,
            "skipped",
            "index_skipped",
            task_type="index",
            message="Document is already indexed; skipped duplicate LightRAG submission.",
            correlation_id=correlation_id,
        )
        audit.guard(
            operation="confirm_index",
            status="blocked_duplicate",
            context=AuditContext(
                **{**audit_context.__dict__, "task_id": str(task["task_id"])}
            ),
            stage="duplicate_guard",
            raw={"reason": "document_already_indexed"},
        )
        return ConfirmIndexResponse(
            document_id=document_id,
            task=_stored_task_status(task, started),
            rebuild_required=False,
        )
    if request.replace_existing:
        if document_status == "indexed" and bool(document.get("is_active")):
            operation = reindex_document(
                knowledge_base_id,
                document_id,
                store,
                client,
            )
            return JSONResponse(status_code=202, content=operation)
        return JSONResponse(
            status_code=409,
            content={
                "document_id": document_id,
                "stage": "rebuild_required",
                "status": "rebuild_required",
                "user_stage": "failed",
                "user_message": _user_message("failed"),
                "elapsed_seconds": round(monotonic() - started, 3),
                "updated_at": utc_now(),
                "error": "Use the recoverable reindex or reparse operation for an active indexed document.",
                "rebuild_required": True,
            },
        )
    if document_status != "preview_ready":
        return _index_error(
            400,
            "parse preview must succeed before indexing",
            started,
        )

    source_path = Path(str(document.get("source_file") or ""))
    if not source_path.exists() or not source_path.is_file():
        return _index_error(
            400,
            "source file must exist before indexing",
            started,
    )
    source_content = source_path.read_bytes()
    source_filename = _document_lightrag_source_filename(document)
    content_type = str(document.get("mime_type") or "application/octet-stream")
    recommendation = store.get_document_recommendation(knowledge_base_id, document_id) or {}
    indexing_mode = str(recommendation.get("indexing_mode") or "full")
    parser = str(recommendation.get("parser") or "")
    parser_engine = _lightrag_parser_hint(parser)
    lightrag_upload_filename = client.upload_filename(source_filename, indexing_mode, parser)
    process_options = _lightrag_process_options_from_filename(
        lightrag_upload_filename,
        _lightrag_process_options(indexing_mode, parser_engine),
    )
    skip_kg = "!" in process_options
    skip_kg_reason = (
        "phase1_default"
        if process_options in {"P!", "Pi!"}
        else "quick_mode"
        if skip_kg
        else ""
    )
    if parser_engine == "mineru":
        try:
            _stage_existing_parse_for_lightrag(
                settings=settings,
                store=store,
                knowledge_base_id=knowledge_base_id,
                document=document,
                source_file=source_path,
                document_name=lightrag_upload_filename,
            )
        except LightRagClientError as stage_exc:
            stage_message = str(stage_exc)
            if "RAG-Anything parse output is missing" in stage_message:
                pass
            else:
                audit.process(
                    operation="confirm_index",
                    status="failed",
                    context=audit_context,
                    stage="stage_parse_cache",
                    elapsed_seconds=monotonic() - started,
                    error_message=stage_message,
                    raw={"before_upload": True},
                )
                return _index_error(502, stage_message, started)

    try:
        result = client.upload_file(
            source_filename,
            source_content,
            content_type,
            indexing_mode,
            parser=parser,
        )
    except LightRagClientError as exc:
        error_message = str(exc)
        if _is_lightrag_processed_duplicate_error(error_message):
            task = store.record_task(
                f"index-rebuild-{uuid4().hex}",
                knowledge_base_id,
                document_id,
                "rebuild_required",
                "rebuild_required",
                task_type="replace",
                error="LightRAG already has an indexed copy; use the recoverable reindex operation.",
                correlation_id=correlation_id,
            )
            audit.guard(
                operation="confirm_index",
                status="blocked_upstream_duplicate",
                context=AuditContext(
                    **{**audit_context.__dict__, "task_id": str(task["task_id"])}
                ),
                stage="upstream_duplicate_guard",
                error_message=error_message,
            )
            return JSONResponse(
                status_code=409,
                content={
                    "document_id": document_id,
                    "stage": "rebuild_required",
                    "status": "rebuild_required",
                    "user_stage": "failed",
                    "user_message": _user_message("failed"),
                    "elapsed_seconds": round(monotonic() - started, 3),
                    "updated_at": task["updated_at"],
                    "error": task["error"],
                    "rebuild_required": True,
                },
            )
        else:
            audit.process(
                provider="lightrag",
                model="lightrag_pipeline",
                operation="confirm_index",
                status="failed",
                context=audit_context,
                stage="index_submit",
                elapsed_seconds=monotonic() - started,
                error_message=error_message,
            )
            return _index_error(502, error_message, started)

    track_status = _safe_get_track_status(client, result.task_id)
    index_ready, final_chunk_count = _lightrag_index_ready_for_product(
        settings,
        store,
        knowledge_base_id,
        document,
        track_status,
    )
    if index_ready:
        task_status = "succeeded"
        task_stage = "index_completed"
        document_status = "indexed"
        task_message = f"Document is indexed with {final_chunk_count} final chunks."
    else:
        track_label = track_status.status if track_status else "unknown"
        task_status = "running"
        task_stage = "index_processing"
        document_status = "indexing"
        task_message = (
            "Source file submitted to LightRAG pipeline; background indexing is still running "
            f"(track status: {track_label})."
        )

    usage = _usage_from_raw(result.raw)
    model_context = AuditContext(
        **{**audit_context.__dict__, "task_id": result.task_id}
    )
    usage_raw = result.raw.get("usage")
    model_call_observed = bool(str(result.raw.get("model") or "").strip()) or (
        isinstance(usage_raw, dict) and bool(usage_raw)
    )
    usage_event_raw = {
        **result.raw,
        "task_id": result.task_id,
        "background_stage": task_stage,
        "knowledge_base_id": knowledge_base_id,
        "document_id": document_id,
        "index_source": "lightrag_file_pipeline",
        "uploaded_filename": source_filename,
        "lightrag_upload_filename": lightrag_upload_filename,
        "process_options": process_options,
        "chunking_mode": next((ch for ch in process_options if ch in "FRVP"), ""),
        "analyze_images": "i" in process_options,
        "skip_kg": skip_kg,
        "skip_kg_reason": skip_kg_reason,
        "content_type": content_type,
        "indexing_mode": indexing_mode,
        "parser": parser,
    }
    if model_call_observed:
        audit.model_call(
            provider="lightrag",
            model=str(usage["model"]),
            operation="confirm_index",
            status="succeeded",
            context=model_context,
            stage=task_stage,
            prompt_tokens=int(usage["prompt_tokens"] or 0),
            completion_tokens=int(usage["completion_tokens"] or 0),
            total_tokens=int(usage["total_tokens"] or 0),
            cache_hit=bool(usage["cache_hit"]),
            elapsed_seconds=monotonic() - started,
            raw=usage_event_raw,
        )
    else:
        audit.process(
            provider="lightrag",
            model="lightrag_pipeline",
            operation="confirm_index",
            status="succeeded",
            context=model_context,
            stage=task_stage,
            elapsed_seconds=monotonic() - started,
            raw=usage_event_raw,
        )
    audit.process(
        operation="lightrag_index_submit",
        status="succeeded",
        context=model_context,
        stage=task_stage,
        elapsed_seconds=monotonic() - started,
        raw={
            "track_status": track_status.status if track_status else "unknown",
            "process_options": process_options,
            "skip_kg": skip_kg,
            "skip_kg_reason": skip_kg_reason,
        },
    )
    if skip_kg:
        for skipped_operation in (
            "index_entity_extraction",
            "index_relation_extraction",
            "index_summary_generation",
        ):
            audit.process(
                operation=skipped_operation,
                status="not_invoked",
                context=model_context,
                stage="indexing",
                raw={"reason": skip_kg_reason, "process_options": process_options},
            )
    _record_index_event(
        store,
        knowledge_base_id,
        document_id,
        result.task_id,
        "submitted",
        "succeeded",
        monotonic() - started,
        {
            "background_stage": task_stage,
            "track_status": track_status.status if track_status else "unknown",
            "final_chunk_count": final_chunk_count,
            "uploaded_filename": source_filename,
            "lightrag_upload_filename": lightrag_upload_filename,
            "process_options": process_options,
            "chunking_mode": next((ch for ch in process_options if ch in "FRVP"), ""),
            "analyze_images": "i" in process_options,
            "skip_kg": skip_kg,
            "skip_kg_reason": skip_kg_reason,
        },
    )

    task = store.record_task(
        result.task_id,
        knowledge_base_id,
        document_id,
        task_status,
        task_stage,
        task_type="index",
        message=task_message,
        correlation_id=correlation_id,
    )
    store.record_document(
        knowledge_base_id,
        document_id,
        str(document["title"]),
        str(document["source_file"]),
        document_status,
        file_size=int(document.get("file_size") or 0),
        mime_type=str(document.get("mime_type") or ""),
        content_hash=str(document.get("content_hash") or ""),
    )
    if document_status == "indexed":
        store.update_document_index_state(
            knowledge_base_id,
            document_id,
            "indexed",
            chunk_count=final_chunk_count,
        )
    return ConfirmIndexResponse(
        document_id=document_id,
        task=_stored_task_status(task, started),
        rebuild_required=False,
    )


@app.get(
    "/v1/knowledge-bases/{knowledge_base_id}/citations/{citation_id}/source",
    response_model=CitationSourceResponse,
)
def citation_source(
    knowledge_base_id: str,
    citation_id: str,
    settings: Settings = Depends(get_settings),
    store: ProductStore = Depends(get_store),
) -> CitationSourceResponse:
    citation = store.get_citation(knowledge_base_id, citation_id)
    if citation is None:
        raise HTTPException(status_code=404, detail="Citation not found")
    citation_raw = _citation_raw_json(citation)
    document_id = str(citation.get("document_id") or "")
    chunk_id = str(citation.get("chunk_id") or "")
    hit_text = str(citation_raw.get("snippet") or citation.get("snippet") or "")
    traceable_document_id = str(citation_raw.get("_traceable_document_id") or document_id)
    traceable_chunk_id = str(citation_raw.get("_traceable_chunk_id") or chunk_id)
    traceable_document_id = (
        _resolve_traceable_document_id(store, knowledge_base_id, traceable_document_id)
        or traceable_document_id
    )
    _normalize_citation_asset_reference(
        store,
        knowledge_base_id,
        traceable_document_id,
        citation_raw,
        hit_text,
        settings,
    )
    asset_response = _citation_asset_source_response(
        store,
        knowledge_base_id,
        citation_id,
        citation_raw,
        traceable_document_id,
        chunk_id,
        hit_text,
        citation.get("query_answer"),
        citation.get("query_question"),
    )
    if asset_response is not None:
        return asset_response
    chunk = (
        store.get_traceable_chunk(knowledge_base_id, traceable_document_id, traceable_chunk_id)
        if traceable_document_id and traceable_chunk_id
        else None
    )
    if chunk is None:
        chunk = _persisted_citation_traceable_chunk(
            store,
            knowledge_base_id,
            traceable_document_id,
            traceable_chunk_id or chunk_id,
            citation_raw,
            hit_text,
        )
    if chunk is None:
        final_chunk_match = _lightrag_final_chunk_for_citation(
            settings,
            store,
            knowledge_base_id,
            citation_raw,
            document_id,
            chunk_id,
        )
        if final_chunk_match is not None:
            final_document_id, final_chunk = final_chunk_match
            blocks = _lightrag_source_context_blocks(
                settings,
                store,
                knowledge_base_id,
                final_document_id,
                final_chunk,
            )
            assets = _citation_related_assets(
                store,
                knowledge_base_id,
                final_document_id,
                final_chunk,
                blocks,
            )
            answer_text = str(citation_raw.get("answer_text") or citation.get("query_answer") or "")
            if not _citation_allows_assets(citation_raw, answer_text, str(citation.get("query_question") or "")):
                assets = []
            else:
                assets = _filter_citation_assets(
                    citation_raw,
                    str(citation.get("query_question") or ""),
                    answer_text,
                    final_chunk,
                    assets,
                )
            return CitationSourceResponse(
                citation_id=citation_id,
                document_id=final_document_id,
                evidence_id=citation_raw.get("evidence_id"),
                answer_text=answer_text,
                chunk=TraceableChunk(**final_chunk),
                source_blocks=[SourceBlock(**block) for block in blocks],
                assets=[DocumentAsset(**asset) for asset in assets],
                source_chain=_citation_source_chain(
                    citation_id,
                    final_document_id,
                    citation_raw.get("evidence_id"),
                    final_chunk,
                    blocks,
                    assets,
                ),
                source_summary=_citation_source_summary(final_chunk, blocks, assets),
                preview={
                    "highlight_block_ids": final_chunk["source_block_ids"],
                    "hit_text": hit_text or final_chunk.get("text"),
                    "hit_source": "lightrag_chunk",
                },
                evidence=_user_evidence(
                    store,
                    knowledge_base_id,
                    final_document_id,
                    answer_text,
                    final_chunk,
                    blocks,
                    assets,
                ),
            )
        fallback_chunk = {"id": chunk_id, "source_block_ids": [], "text": hit_text}
        answer_text = str(citation_raw.get("answer_text") or citation.get("query_answer") or "")
        return CitationSourceResponse(
            citation_id=citation_id,
            document_id=traceable_document_id or document_id,
            evidence_id=citation_raw.get("evidence_id"),
            answer_text=answer_text,
            source_chain=_citation_source_chain(
                citation_id,
                traceable_document_id or document_id,
                citation_raw.get("evidence_id"),
                fallback_chunk,
                [],
                [],
            ),
            source_summary=_citation_source_summary(
                fallback_chunk,
                [],
                [],
            ),
            preview={
                "hit_text": hit_text,
                "hit_source": "lightrag_chunk",
            },
            warning="source mapping missing",
            evidence=_user_evidence(
                store,
                knowledge_base_id,
                traceable_document_id or document_id,
                answer_text,
                fallback_chunk,
                [],
                [],
            ),
        )
    hit_blocks = store.list_source_blocks_by_ids(
        knowledge_base_id,
        traceable_document_id,
        chunk["source_block_ids"],
    )
    blocks = _source_context_blocks(
        store,
        knowledge_base_id,
        traceable_document_id,
        hit_blocks,
    )
    assets = _citation_related_assets(
        store,
        knowledge_base_id,
        traceable_document_id,
        chunk,
        blocks,
    )
    answer_text = str(citation_raw.get("answer_text") or citation.get("query_answer") or "")
    if not _citation_allows_assets(citation_raw, answer_text, str(citation.get("query_question") or "")):
        assets = []
    else:
        assets = _filter_citation_assets(
            citation_raw,
            str(citation.get("query_question") or ""),
            answer_text,
            chunk,
            assets,
        )
    return CitationSourceResponse(
        citation_id=citation_id,
        document_id=traceable_document_id,
        evidence_id=citation_raw.get("evidence_id"),
        answer_text=answer_text,
        chunk=TraceableChunk(**chunk),
        source_blocks=[SourceBlock(**block) for block in blocks],
        assets=[DocumentAsset(**asset) for asset in assets],
        source_chain=_citation_source_chain(
            citation_id,
            traceable_document_id,
            citation_raw.get("evidence_id"),
            chunk,
            blocks,
            assets,
        ),
        source_summary=_citation_source_summary(chunk, blocks, assets),
        preview={
            "page_idx": chunk.get("page_start"),
            "highlight_block_ids": chunk["source_block_ids"],
            "highlight_bbox": [],
            "hit_text": hit_text,
            "hit_source": "lightrag_chunk",
        },
        evidence=_user_evidence(
            store,
            knowledge_base_id,
            traceable_document_id,
            answer_text,
            chunk,
            blocks,
            assets,
        ),
    )


def _citation_source_chain(
    citation_id: str,
    document_id: str,
    evidence_id: Any,
    chunk: dict,
    source_blocks: list[dict],
    assets: list[dict],
) -> dict[str, Any]:
    return {
        "citation_id": citation_id,
        "document_id": document_id,
        "chunk_id": str(chunk.get("id") or ""),
        "evidence_id": evidence_id,
        "hit_source_block_ids": list(chunk.get("source_block_ids") or []),
        "context_source_block_ids": [str(block.get("id") or "") for block in source_blocks if block.get("id")],
        "lightrag_source_block_ids": list(chunk.get("lightrag_source_block_ids") or chunk.get("source_block_ids") or []),
        "asset_ids": _citation_source_asset_ids(chunk, source_blocks, assets),
        "raw_placeholder_types": _raw_placeholder_types(chunk, source_blocks),
        "positions": _citation_source_positions(source_blocks),
    }


def _citation_source_summary(chunk: dict, source_blocks: list[dict], assets: list[dict]) -> dict[str, Any]:
    placeholder_types = _raw_placeholder_types(chunk, source_blocks)
    positions = _citation_source_positions(source_blocks)
    pages = [int(position["page_idx"]) for position in positions if position.get("page_idx") is not None]
    asset_ids = _citation_source_asset_ids(chunk, source_blocks, assets)
    has_text_context = bool(source_blocks)
    return {
        "source_type": _citation_source_type(placeholder_types, asset_ids),
        "display_mode": _citation_display_mode(placeholder_types, asset_ids, has_text_context),
        "has_text_context": has_text_context,
        "has_assets": bool(asset_ids),
        "page_start": min(pages) if pages else None,
        "page_end": max(pages) if pages else None,
        "raw_placeholder_types": placeholder_types,
    }


def _resolve_document_asset_reference(
    store: ProductStore,
    knowledge_base_id: str,
    document_id: str,
    asset_id: str,
    reference_text: str = "",
    asset_type: str = "",
    settings: Settings | None = None,
) -> dict | None:
    if not document_id or not asset_id:
        return None
    direct = store.get_document_asset(knowledge_base_id, document_id, asset_id)
    if direct:
        return direct

    refs = _asset_ref_keys(asset_id)
    for tag_match in re.finditer(r"<(?:table|drawing|image|img)\b[^>]*>", reference_text, flags=re.IGNORECASE):
        for attr_match in re.finditer(
            r"\b(?:id|path|src)=['\"]([^'\"]+)['\"]",
            tag_match.group(0),
            flags=re.IGNORECASE,
        ):
            refs.update(_asset_ref_keys(attr_match.group(1)))
    if not refs:
        return None

    normalized_type = asset_type.strip().lower()
    if normalized_type == "drawing":
        normalized_type = "image"
    matches: list[dict] = []
    for candidate in store.list_document_assets(knowledge_base_id, document_id):
        candidate_type = str(candidate.get("asset_type") or "").strip().lower()
        if candidate_type == "drawing":
            candidate_type = "image"
        if normalized_type and candidate_type != normalized_type:
            continue
        if _asset_ref_candidates(candidate) & refs:
            matches.append(candidate)
    if len(matches) == 1:
        return matches[0]

    if settings is None:
        return None
    document = store.get_document(knowledge_base_id, document_id)
    if not document:
        return None
    sidecar_asset = _lightrag_sidecar_assets_for_document(
        settings,
        store,
        knowledge_base_id,
        document,
    ).get(asset_id)
    if not sidecar_asset:
        return None
    sidecar_file_key = _asset_file_key(sidecar_asset)
    if not sidecar_file_key:
        return None
    exact_file_matches = [
        candidate
        for candidate in store.list_document_assets(knowledge_base_id, document_id)
        if _asset_file_key(candidate) == sidecar_file_key
    ]
    return exact_file_matches[0] if len(exact_file_matches) == 1 else None


def _normalize_citation_asset_reference(
    store: ProductStore,
    knowledge_base_id: str,
    document_id: str,
    citation_data: dict,
    reference_text: str = "",
    settings: Settings | None = None,
) -> None:
    upstream_asset_id = str(citation_data.get("asset_id") or "").strip()
    if not upstream_asset_id:
        return
    asset = _resolve_document_asset_reference(
        store,
        knowledge_base_id,
        document_id,
        upstream_asset_id,
        reference_text or str(citation_data.get("snippet") or ""),
        str(citation_data.get("asset_type") or ""),
        settings,
    )
    if not asset:
        return
    product_asset_id = str(asset.get("id") or "").strip()
    if not product_asset_id:
        return
    if product_asset_id != upstream_asset_id:
        citation_data["upstream_asset_id"] = upstream_asset_id
    citation_data["asset_id"] = product_asset_id
    citation_data["asset_type"] = str(asset.get("asset_type") or citation_data.get("asset_type") or "")


def _persisted_citation_traceable_chunk(
    store: ProductStore,
    knowledge_base_id: str,
    document_id: str,
    chunk_id: str,
    citation_raw: dict,
    hit_text: str,
) -> dict | None:
    source_block_ids = [
        str(block_id)
        for block_id in citation_raw.get("source_block_ids") or []
        if str(block_id).strip()
    ]
    if not document_id or not source_block_ids:
        return None
    hit_blocks = store.list_source_blocks_by_ids(
        knowledge_base_id,
        document_id,
        source_block_ids,
    )
    if not hit_blocks:
        return None

    pages = [
        page
        for page in [
            _safe_int(citation_raw.get("page_idx")),
            *[_safe_int(block.get("page_idx")) for block in hit_blocks],
        ]
        if page is not None
    ]
    bbox_list = [
        list(block.get("bbox") or [])
        for block in hit_blocks
        if isinstance(block.get("bbox"), list) and len(block.get("bbox") or []) >= 4
    ]
    text = hit_text.strip() or "\n\n".join(
        str(block.get("text") or "").strip()
        for block in hit_blocks
        if str(block.get("text") or "").strip()
    )
    asset = _resolve_document_asset_reference(
        store,
        knowledge_base_id,
        document_id,
        str(citation_raw.get("asset_id") or ""),
        hit_text,
        str(citation_raw.get("asset_type") or ""),
    )
    return {
        "id": chunk_id,
        "chunk_index": 0,
        "text": text,
        "char_count": len(text),
        "token_estimate": 0,
        "source_type": str(citation_raw.get("source_type") or "lightrag_final"),
        "source_block_ids": [str(block.get("id")) for block in hit_blocks if block.get("id")],
        "page_start": min(pages) if pages else None,
        "page_end": max(pages) if pages else None,
        "bbox_list": bbox_list,
        "asset_ids": [str(asset.get("id"))] if asset and asset.get("id") else [],
        "quality_flags": [],
    }


def _citation_asset_source_response(
    store: ProductStore,
    knowledge_base_id: str,
    citation_id: str,
    citation_raw: dict,
    document_id: str,
    chunk_id: str,
    hit_text: str,
    answer_text: Any,
    question_text: Any,
) -> CitationSourceResponse | None:
    source_type = str(citation_raw.get("source_type") or "").strip()
    is_direct_asset = source_type == "asset" or chunk_id.startswith("asset:")
    if not is_direct_asset and not (
        source_type == "lightrag_final"
        and _citation_allows_assets(citation_raw, str(answer_text or ""), str(question_text or ""))
    ):
        return None
    asset_id = str(citation_raw.get("asset_id") or "").strip()
    if not asset_id and chunk_id.startswith("asset:"):
        asset_id = chunk_id.removeprefix("asset:")
    if not document_id or not asset_id:
        return None
    asset = _resolve_document_asset_reference(
        store,
        knowledge_base_id,
        document_id,
        asset_id,
        hit_text,
        str(citation_raw.get("asset_type") or ""),
    )
    if not asset:
        return None
    asset_id = str(asset.get("id") or asset_id)
    direct_blocks = [
        block
        for block in store.list_source_blocks(knowledge_base_id, document_id)
        if str(block.get("asset_id") or "") == asset_id
    ]
    blocks = direct_blocks or _same_page_asset_context_blocks(store, knowledge_base_id, document_id, asset)
    chunk = _asset_traceable_chunk(asset, chunk_id or f"asset:{asset_id}", direct_blocks, hit_text)
    assets = _assets_with_preview_urls(knowledge_base_id, document_id, [asset])
    summary = _citation_source_summary(chunk, blocks, assets)
    summary["source_type"] = "asset"
    summary["display_mode"] = "asset"
    summary["page_start"] = summary.get("page_start") if summary.get("page_start") is not None else chunk.get("page_start")
    summary["page_end"] = summary.get("page_end") if summary.get("page_end") is not None else chunk.get("page_end")
    resolved_answer_text = str(citation_raw.get("answer_text") or answer_text or "")
    return CitationSourceResponse(
        citation_id=citation_id,
        document_id=document_id,
        evidence_id=citation_raw.get("evidence_id"),
        answer_text=resolved_answer_text,
        chunk=TraceableChunk(**chunk),
        source_blocks=[SourceBlock(**block) for block in blocks],
        assets=[DocumentAsset(**asset) for asset in assets],
        source_chain=_citation_source_chain(
            citation_id,
            document_id,
            citation_raw.get("evidence_id"),
            chunk,
            blocks,
            assets,
        ),
        source_summary=summary,
        preview={
            "highlight_block_ids": chunk["source_block_ids"],
            "hit_text": hit_text or chunk.get("text"),
            "hit_source": "asset",
        },
        evidence=_user_evidence(
            store,
            knowledge_base_id,
            document_id,
            resolved_answer_text,
            chunk,
            blocks,
            assets,
        ),
    )


def _same_page_asset_context_blocks(
    store: ProductStore,
    knowledge_base_id: str,
    document_id: str,
    asset: dict,
    limit: int = 3,
) -> list[dict]:
    page_idx = _safe_int(asset.get("page_idx"))
    if page_idx is None:
        return []
    same_page = [
        block
        for block in store.list_source_blocks(knowledge_base_id, document_id)
        if _safe_int(block.get("page_idx")) == page_idx
    ]
    asset_type = str(asset.get("asset_type") or "").lower()
    matching_types = {"image", "drawing"} if asset_type in {"image", "drawing"} else {asset_type}
    matching = [
        block
        for block in same_page
        if str(block.get("block_type") or "").lower() in matching_types
    ]
    return (matching or same_page)[:limit]


def _asset_traceable_chunk(asset: dict, chunk_id: str, source_blocks: list[dict], fallback_text: str = "") -> dict:
    page_values = [
        int(value)
        for value in [asset.get("page_idx"), *[block.get("page_idx") for block in source_blocks]]
        if value is not None
    ]
    text = _asset_citation_text(asset) or fallback_text or _asset_caption_for_dedup(asset)
    source_block_ids = [str(block.get("id")) for block in source_blocks if block.get("id")]
    return {
        "id": chunk_id,
        "chunk_index": 0,
        "text": text,
        "char_count": len(text),
        "source_type": "asset",
        "source_block_ids": source_block_ids,
        "page_start": min(page_values) if page_values else None,
        "page_end": max(page_values) if page_values else None,
        "asset_ids": [str(asset.get("id") or "")],
        "quality_flags": [],
    }


def _citation_allows_assets(citation_raw: dict, answer_text: str, question_text: str = "") -> bool:
    source_type = str(citation_raw.get("source_type") or "").strip()
    chunk_id = str(citation_raw.get("chunk_id") or "").strip()
    if source_type == "asset" or chunk_id.startswith("asset:"):
        return True
    asset_id = str(citation_raw.get("asset_id") or "").strip()
    asset_type = str(citation_raw.get("asset_type") or "").strip().lower()
    if asset_id and asset_type in {"table", "image", "drawing", "equation"}:
        return True
    return bool(
        re.search(
            r"\b(?:table|figure|fig\.?|image|drawing|flowchart)\s*\d*\b|表\s*\d+|图\s*\d+|流程图",
            f"{question_text}\n{answer_text}",
            flags=re.IGNORECASE,
        )
    )


def _user_evidence(
    store: ProductStore,
    knowledge_base_id: str,
    document_id: str,
    answer_text: str,
    chunk: dict,
    source_blocks: list[dict],
    assets: list[dict],
) -> dict[str, Any]:
    document = store.get_document(knowledge_base_id, document_id)
    document_title = str((document or {}).get("title") or document_id)
    asset_types = {str(asset.get("asset_type") or "").lower() for asset in assets}
    if asset_types and asset_types <= {"table"}:
        kind = "table"
    elif asset_types and asset_types <= {"image", "drawing"}:
        kind = "image"
    elif asset_types:
        kind = "mixed"
    else:
        kind = "text"

    direct_ids = {
        str(value)
        for value in (
            chunk.get("lightrag_source_block_ids")
            or chunk.get("source_block_ids")
            or []
        )
        if str(value)
    }
    passages: list[dict[str, Any]] = []
    seen_text: set[str] = set()
    for block in source_blocks:
        text = _user_evidence_text(str(block.get("text") or ""))
        if not text or text in seen_text:
            continue
        seen_text.add(text)
        passages.append(
            {
                "text": text,
                "page_idx": _safe_int(block.get("page_idx")),
                "is_direct": str(block.get("id") or "") in direct_ids,
            }
        )

    direct_indexes = [index for index, passage in enumerate(passages) if passage["is_direct"]]
    if direct_indexes:
        selected_indexes = set(direct_indexes)
        target_count = max(5, len(direct_indexes))
        for index in range(len(passages)):
            if len(selected_indexes) >= target_count:
                break
            selected_indexes.add(index)
        passages = [passage for index, passage in enumerate(passages) if index in selected_indexes]
    else:
        passages = passages[:5]

    page_values = [
        value
        for value in [
            _safe_int(chunk.get("page_start")),
            _safe_int(chunk.get("page_end")),
            *[_safe_int(asset.get("page_idx")) for asset in assets],
            *[_safe_int(block.get("page_idx")) for block in source_blocks],
        ]
        if value is not None
    ]
    return {
        "kind": kind,
        "document_title": document_title,
        "answer_text": answer_text,
        "page_start": min(page_values) if page_values else None,
        "page_end": max(page_values) if page_values else None,
        "text_passages": passages,
    }


def _user_evidence_text(text: str) -> str:
    cleaned = _display_lightrag_chunk_text(text)
    cleaned = re.sub(
        r"\[(?:table\s+source|表格来源)\].*$",
        "",
        cleaned,
        flags=re.IGNORECASE | re.DOTALL,
    )
    cleaned = re.sub(
        r"[,，]?\s*[\"']?(?:table_type|table_nest_level|image_source)[\"']?\s*:.*$",
        "",
        cleaned,
        flags=re.IGNORECASE | re.DOTALL,
    )
    cleaned = cleaned.strip(" \t\r\n,，;；")
    if cleaned.lower() in {"[table source]", "[image/drawing source]", "[equation source]"}:
        return ""
    return cleaned


def _citation_related_assets(
    store: ProductStore,
    knowledge_base_id: str,
    document_id: str,
    chunk: dict,
    source_blocks: list[dict],
) -> list[dict]:
    asset_ids = _citation_source_asset_ids(chunk, source_blocks, [])
    assets = store.list_document_assets_by_ids(knowledge_base_id, document_id, asset_ids)
    placeholder_asset_refs = _citation_placeholder_asset_refs(chunk, source_blocks)
    if placeholder_asset_refs:
        matching_assets = _assets_matching_placeholder_refs(assets, placeholder_asset_refs)
        assets = matching_assets or _assets_relevant_to_chunk_pages(chunk, source_blocks, assets)
    known_asset_ids = {str(asset.get("id") or "") for asset in assets}

    if placeholder_asset_refs:
        for asset in store.list_document_assets(knowledge_base_id, document_id):
            asset_id = str(asset.get("id") or "")
            if not asset_id or asset_id in known_asset_ids:
                continue
            if _asset_matches_placeholder_refs(asset, placeholder_asset_refs):
                assets.append(asset)
                known_asset_ids.add(asset_id)
    for asset in chunk.get("lightrag_asset_items") or []:
        if not isinstance(asset, dict):
            continue
        asset_id = str(asset.get("id") or "")
        if not asset_id or asset_id in known_asset_ids:
            continue
        if _asset_duplicates_existing(asset, assets):
            continue
        assets.append(asset)
        known_asset_ids.add(asset_id)
    if len(assets) > 1 and not placeholder_asset_refs:
        assets = _assets_relevant_to_chunk_pages(chunk, source_blocks, assets)
    return _assets_with_preview_urls(knowledge_base_id, document_id, assets)


def _filter_citation_assets(
    citation_raw: dict,
    question_text: str,
    answer_text: str,
    chunk: dict,
    assets: list[dict],
) -> list[dict]:
    source_type = str(citation_raw.get("source_type") or "").strip()
    chunk_id = str(citation_raw.get("chunk_id") or chunk.get("id") or "").strip()
    if source_type == "asset" or chunk_id.startswith("asset:"):
        return assets

    target_text = f"{question_text}\n{answer_text}"
    wants_figure = bool(
        re.search(
            r"\b(?:figure|fig\.?|image|drawing|flowchart)\s*\d*\b|\u56fe\s*\d+|\u6d41\u7a0b\u56fe|\u56fe\u7247|\u7ed8\u56fe",
            target_text,
            flags=re.IGNORECASE,
        )
    )
    table_mentions = _target_table_mentions(target_text)
    if table_mentions:
        matching_tables = [
            asset
            for asset in assets
            if str(asset.get("asset_type") or "").lower() == "table"
            and table_mentions
            & _target_table_mentions(
                f"{asset.get('id') or ''}\n{asset.get('caption') or ''}"
            )
        ]
        if not wants_figure:
            return matching_tables
        matching_visuals = [
            asset
            for asset in assets
            if str(asset.get("asset_type") or "").lower() in {"image", "drawing"}
        ]
        return matching_tables + matching_visuals
    if wants_figure:
        return [
            asset
            for asset in assets
            if str(asset.get("asset_type") or "").lower() in {"image", "drawing"}
        ]
    return assets


def _assets_relevant_to_chunk_pages(
    chunk: dict,
    source_blocks: list[dict],
    assets: list[dict],
) -> list[dict]:
    page_start = _safe_int(chunk.get("page_start"))
    page_end = _safe_int(chunk.get("page_end"))
    pages: set[int] = set()
    if page_start is not None or page_end is not None:
        start = page_start if page_start is not None else page_end
        end = page_end if page_end is not None else page_start
        if start is not None and end is not None:
            pages.update(range(min(start, end), max(start, end) + 1))
    if not pages:
        hit_ids = {str(value) for value in chunk.get("source_block_ids") or [] if str(value)}
        for block in source_blocks:
            if str(block.get("id") or "") not in hit_ids:
                continue
            page_idx = _safe_int(block.get("page_idx"))
            if page_idx is not None:
                pages.add(page_idx)
    if not pages:
        return assets
    filtered = [asset for asset in assets if _safe_int(asset.get("page_idx")) in pages]
    return filtered or assets


def _asset_duplicates_existing(asset: dict, existing_assets: list[dict]) -> bool:
    file_key = _asset_file_key(asset)
    if file_key and any(_asset_file_key(existing) == file_key for existing in existing_assets):
        return True
    signature = _asset_dedup_signature(asset)
    if not signature:
        return False
    return any(_asset_dedup_signature(existing) == signature for existing in existing_assets)


def _asset_dedup_signature(asset: dict) -> tuple[str, str] | None:
    asset_type = str(asset.get("asset_type") or "").strip().lower()
    if asset_type in {"image", "drawing"}:
        asset_type = "visual"
    caption = _asset_caption_for_dedup(asset)
    if not asset_type or not caption:
        return None
    return asset_type, caption


def _asset_caption_for_dedup(asset: dict) -> str:
    caption = str(asset.get("caption") or "")
    caption = re.sub(r"<[^>]+>", "", caption)
    caption = unescape(caption)
    caption = caption.replace("\u00c2\u00b1", "\u00b1")
    return re.sub(r"\s+", " ", caption).strip().lower()


def _asset_file_key(asset: dict) -> str:
    raw = asset.get("raw") if isinstance(asset.get("raw"), dict) else {}
    for value in (
        asset.get("stored_path"),
        asset.get("path"),
        raw.get("img_path"),
        raw.get("image_path"),
        raw.get("path"),
        raw.get("src"),
    ):
        text = str(value or "").strip()
        if text:
            return Path(text.replace("\\", "/")).name.lower()
    return ""


def _matching_product_asset(asset: dict, product_assets: list[dict]) -> dict | None:
    file_key = _asset_file_key(asset)
    if file_key:
        for candidate in product_assets:
            if _asset_file_key(candidate) == file_key:
                return candidate
    signature = _asset_dedup_signature(asset)
    if signature:
        for candidate in product_assets:
            if _asset_dedup_signature(candidate) == signature:
                return candidate
    return None


def _assets_with_preview_urls(knowledge_base_id: str, document_id: str, assets: list[dict]) -> list[dict]:
    enriched: list[dict] = []
    for asset in assets:
        item = dict(asset)
        if str(item.get("asset_type") or "").lower() == "table":
            table = dict(item.get("table") or {})
            rows = _structured_table_rows(item)
            if rows:
                table["rows"] = rows
                item["table"] = table
        if not _asset_is_displayable(item):
            continue
        if _document_asset_file_path(item):
            item["preview_url"] = (
                f"/v1/knowledge-bases/{knowledge_base_id}/documents/{document_id}/assets/{item['id']}/file"
            )
        enriched.append(item)
    return enriched


def _asset_is_displayable(asset: dict) -> bool:
    asset_type = str(asset.get("asset_type") or "")
    if asset_type == "table":
        table = asset.get("table") if isinstance(asset.get("table"), dict) else {}
        rows = table.get("rows")
        return isinstance(rows, list) and any(
            isinstance(row, list) and any(str(cell.get("text") or "").strip() for cell in row if isinstance(cell, dict))
            for row in rows
        )
    if asset_type in {"image", "drawing"}:
        raw = asset.get("raw") if isinstance(asset.get("raw"), dict) else {}
        return bool(
            asset.get("preview_url")
            or asset.get("stored_path")
            or asset.get("path")
            or asset.get("caption")
            or asset.get("ocr_text")
            or _asset_visual_summary(asset)
            or raw.get("img_path")
            or raw.get("image_path")
            or raw.get("path")
            or raw.get("src")
        )
    if asset_type == "equation":
        return bool(asset.get("caption") or asset.get("ocr_text") or asset.get("path"))
    return True


def _raw_placeholder_asset_refs(chunk: dict, source_blocks: list[dict]) -> set[str]:
    text_parts = [_chunk_raw_text(chunk)]
    text_parts.extend(str(block.get("text") or "") for block in source_blocks)
    refs: set[str] = set()
    for text in text_parts:
        for tag_match in re.finditer(r"<(?:drawing|image|img)\b[^>]*>", text, flags=re.IGNORECASE):
            tag = tag_match.group(0)
            for attr_match in re.finditer(r"\b(?:id|path|src)=['\"]([^'\"]+)['\"]", tag, flags=re.IGNORECASE):
                refs.update(_asset_ref_keys(attr_match.group(1)))
        for tag_match in re.finditer(r"<table\b[^>]*>", text, flags=re.IGNORECASE):
            tag = tag_match.group(0)
            for attr_match in re.finditer(r"\b(?:id|path|src)=['\"]([^'\"]+)['\"]", tag, flags=re.IGNORECASE):
                refs.update(_asset_ref_keys(attr_match.group(1)))
    return refs


def _citation_placeholder_asset_refs(chunk: dict, source_blocks: list[dict]) -> set[str]:
    hit_ids = {str(value) for value in chunk.get("source_block_ids") or [] if str(value)}
    hit_blocks = [
        block
        for block in source_blocks
        if not hit_ids or str(block.get("id") or "") in hit_ids
    ]
    return _raw_placeholder_asset_refs(chunk, hit_blocks)


def _asset_matches_placeholder_refs(asset: dict, placeholder_asset_refs: set[str]) -> bool:
    return bool(_asset_ref_candidates(asset) & placeholder_asset_refs)


def _assets_matching_placeholder_refs(
    assets: list[dict],
    placeholder_asset_refs: set[str],
) -> list[dict]:
    return [
        asset
        for asset in assets
        if _asset_matches_placeholder_refs(asset, placeholder_asset_refs)
    ]


def _asset_ref_candidates(asset: dict) -> set[str]:
    raw = asset.get("raw") if isinstance(asset.get("raw"), dict) else {}
    candidates: set[str] = set()
    for value in (
        asset.get("id"),
        asset.get("path"),
        asset.get("stored_path"),
        raw.get("img_path"),
        raw.get("image_path"),
        raw.get("path"),
        raw.get("src"),
        raw.get("id"),
        raw.get("self_ref"),
    ):
        candidates.update(_asset_ref_keys(value))
    return candidates


def _asset_ref_keys(value: object) -> set[str]:
    text = str(value or "").strip()
    if not text:
        return set()
    normalized = text.replace("\\", "/").lower()
    name = normalized.rsplit("/", 1)[-1]
    stem = name.rsplit(".", 1)[0] if "." in name else name
    return {item for item in {normalized, name, stem} if item}


def _citation_source_asset_ids(chunk: dict, source_blocks: list[dict], assets: list[dict]) -> list[str]:
    asset_ids: list[str] = []
    for value in list(chunk.get("asset_ids") or []):
        if value and value not in asset_ids:
            asset_ids.append(str(value))
    for block in source_blocks:
        value = block.get("asset_id")
        if value and value not in asset_ids:
            asset_ids.append(str(value))
    for asset in assets:
        value = asset.get("id")
        if value and value not in asset_ids:
            asset_ids.append(str(value))
    return asset_ids


def _citation_source_positions(source_blocks: list[dict]) -> list[dict[str, Any]]:
    positions: list[dict[str, Any]] = []
    for block in source_blocks:
        bbox = list(block.get("bbox") or [])
        page_idx = block.get("page_idx")
        if page_idx is None and not bbox:
            continue
        positions.append(
            {
                "source_block_id": str(block.get("id") or ""),
                "page_idx": page_idx,
                "bbox": bbox,
            }
        )
    return positions


def _raw_placeholder_types(chunk: dict, source_blocks: list[dict]) -> list[str]:
    text_parts = [_chunk_raw_text(chunk)]
    text_parts.extend(str(block.get("text") or "") for block in source_blocks)
    combined = "\n".join(text_parts)
    placeholder_types: list[str] = []
    for marker, placeholder_type in (
        ("<table", "table"),
        ("<drawing", "drawing"),
        ("<image", "image"),
        ("<img", "image"),
        ("<equation", "equation"),
    ):
        if marker in combined and placeholder_type not in placeholder_types:
            placeholder_types.append(placeholder_type)
    return placeholder_types


def _chunk_raw_text(chunk: dict) -> str:
    return str(chunk.get("_raw_content") or chunk.get("text") or chunk.get("content") or "")


def _citation_source_type(placeholder_types: list[str], asset_ids: list[str]) -> str:
    if not asset_ids:
        return "text"
    if placeholder_types:
        return "mixed"
    return "text"


def _citation_display_mode(placeholder_types: list[str], asset_ids: list[str], has_text_context: bool) -> str:
    if not asset_ids:
        return "text"
    if has_text_context:
        return "mixed"
    return "asset"


def _citation_raw_json(citation: dict) -> dict:
    raw = citation.get("raw_json")
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        parsed = json.loads(str(raw))
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _source_context_blocks(
    store: ProductStore,
    knowledge_base_id: str,
    document_id: str,
    hit_blocks: list[dict],
    radius: int = 2,
) -> list[dict]:
    if not hit_blocks:
        return []
    all_blocks = store.list_source_blocks(knowledge_base_id, document_id)
    if not all_blocks:
        return hit_blocks
    hit_indexes = [int(block.get("block_index") or 0) for block in hit_blocks]
    start = min(hit_indexes) - radius
    end = max(hit_indexes) + radius
    context_blocks = [
        block
        for block in all_blocks
        if start <= int(block.get("block_index") or 0) <= end
    ]
    return context_blocks or hit_blocks


def _lightrag_source_context_blocks(
    settings: Settings,
    store: ProductStore,
    knowledge_base_id: str,
    document_id: str,
    final_chunk: dict,
    radius: int = 2,
) -> list[dict]:
    document = store.get_document(knowledge_base_id, document_id)
    if not document:
        return []
    final_chunks = _lightrag_final_chunks_for_document(settings, store, knowledge_base_id, document)
    sidecar_blocks = _lightrag_sidecar_blocks_for_document(
        settings,
        store,
        knowledge_base_id,
        document,
        final_chunks,
    )
    if not sidecar_blocks:
        return []
    hit_ids = {
        str(block_id)
        for block_id in (final_chunk.get("lightrag_source_block_ids") or final_chunk.get("source_block_ids") or [])
        if str(block_id).strip()
    }
    indexed_blocks = [
        _lightrag_sidecar_source_block(block, index)
        for index, block in enumerate(sidecar_blocks)
    ]
    hit_indexes = [
        int(block["block_index"])
        for block in indexed_blocks
        if str(block.get("id") or "") in hit_ids
    ]
    if not hit_indexes:
        page_start = _safe_int(final_chunk.get("page_start"))
        page_end = _safe_int(final_chunk.get("page_end"))
        if page_start is None and page_end is None:
            return []
        if page_start is None:
            page_start = page_end
        if page_end is None:
            page_end = page_start
        return [
            block
            for block in indexed_blocks
            if block.get("page_idx") is not None
            and page_start is not None
            and page_end is not None
            and min(page_start, page_end) <= int(block["page_idx"]) <= max(page_start, page_end)
        ]
    start = min(hit_indexes) - radius
    end = max(hit_indexes) + radius
    return [
        block
        for block in indexed_blocks
        if start <= int(block.get("block_index") or 0) <= end
    ]


def _lightrag_sidecar_source_block(block: dict, index: int) -> dict:
    positions = block.get("positions") if isinstance(block.get("positions"), list) else []
    page_idx: int | None = None
    bbox: list[float] = []
    for position in positions:
        if not isinstance(position, dict):
            continue
        if page_idx is None:
            anchor = position.get("anchor")
            try:
                page_idx = max(int(str(anchor)) - 1, 0)
            except (TypeError, ValueError):
                page_idx = None
        raw_range = position.get("range")
        if isinstance(raw_range, list) and len(raw_range) >= 4:
            try:
                bbox = [float(value) for value in raw_range[:4]]
            except (TypeError, ValueError):
                bbox = []
        if page_idx is not None or bbox:
            break
    block_id = str(block.get("blockid") or f"lightrag-sidecar-{index}")
    return {
        "id": block_id,
        "block_index": index,
        "page_idx": page_idx,
        "block_type": "lightrag_sidecar",
        "text": str(block.get("content") or block.get("heading") or ""),
        "bbox": bbox,
        "source_chunk_ids": [],
    }


def _lightrag_final_chunks_for_document(
    settings: Settings,
    store: ProductStore,
    knowledge_base_id: str,
    document: dict,
) -> list[dict]:
    backend = store.get_lightrag_backend(knowledge_base_id)
    if not backend or backend.get("is_legacy") or not backend.get("workspace"):
        return []
    workspace = str(backend["workspace"])
    storage_root = Path(settings.lightrag_workspace_runtime_root) / workspace / "storage"
    storage_dirs = [storage_root / workspace, storage_root]
    doc_status = _read_first_lightrag_json(storage_dirs, "kv_store_doc_status.json")
    text_chunks = _read_first_lightrag_json(storage_dirs, "kv_store_text_chunks.json")
    if not isinstance(doc_status, dict) or not isinstance(text_chunks, dict):
        return []

    status_item = _lightrag_doc_status_for_document(doc_status, document)
    if not status_item:
        return []
    chunk_ids = status_item.get("chunks_list") if isinstance(status_item, dict) else None
    if not isinstance(chunk_ids, list):
        return []

    document_id = str(document.get("id") or "")
    sidecar_id_to_source_id = store.list_source_block_sidecar_id_map(knowledge_base_id, document_id)
    chunks: list[dict] = []
    for fallback_index, chunk_id in enumerate(chunk_ids):
        chunk_key = str(chunk_id)
        raw_chunk = text_chunks.get(chunk_key)
        if not isinstance(raw_chunk, dict):
            continue
        raw_content = str(raw_chunk.get("content") or "").strip()
        content = _display_lightrag_chunk_text(raw_content)
        lightrag_source_block_ids = _lightrag_chunk_sidecar_block_ids(raw_chunk)
        source_block_ids = [
            sidecar_id_to_source_id.get(block_id, block_id)
            for block_id in lightrag_source_block_ids
        ]
        chunk_index = int(raw_chunk.get("chunk_order_index") or fallback_index)
        chunks.append(
            {
                "id": chunk_key,
                "chunk_index": chunk_index,
                "text": content,
                "content": content,
                "char_count": len(content),
                "token_estimate": int(raw_chunk.get("tokens") or 0),
                "source_type": "lightrag_final",
                "source_block_ids": source_block_ids,
                "lightrag_source_block_ids": lightrag_source_block_ids,
                "lightrag_asset_refs": _lightrag_chunk_sidecar_asset_refs(raw_chunk),
                "lightrag_asset_items": [],
                "_raw_content": raw_content,
                "page_start": None,
                "page_end": None,
                "bbox_list": [],
                "asset_ids": [],
                "quality_flags": analyze_chunk_quality(content),
                "file_path": raw_chunk.get("file_path"),
                "full_doc_id": raw_chunk.get("full_doc_id"),
            }
        )
    sidecar_blocks = _lightrag_sidecar_blocks_for_document(settings, store, knowledge_base_id, document, chunks)
    sidecar_assets = _lightrag_sidecar_assets_for_document(settings, store, knowledge_base_id, document)
    sidecar_id_to_source_id.update(
        _lightrag_position_source_block_id_map(
            sidecar_blocks,
            store.list_source_block_raw_rows(knowledge_base_id, document_id),
        )
    )
    for chunk in chunks:
        lightrag_source_block_ids = list(chunk.get("lightrag_source_block_ids") or [])
        chunk["source_block_ids"] = _mapped_unique_source_block_ids(
            lightrag_source_block_ids,
            sidecar_id_to_source_id,
        )
        chunk["lightrag_asset_items"] = _lightrag_chunk_sidecar_assets(
            chunk,
            lightrag_source_block_ids,
            sidecar_assets,
        )
        _enrich_lightrag_final_chunk_traceability(
            store,
            knowledge_base_id,
            document_id,
            chunk,
        )
    return sorted(chunks, key=lambda item: int(item.get("chunk_index") or 0))


def _display_lightrag_chunk_text(text: str) -> str:
    text = re.sub(r"<table\b[^>]*>.*?</table>", "[table source]", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"</?table\b[^>]*>", "[table source]", text, flags=re.IGNORECASE)
    text = re.sub(r"<(?:drawing|image|img)\b[^>]*?/?>", "[image/drawing source]", text, flags=re.IGNORECASE)
    text = re.sub(r"<equation\b[^>]*?/?>", "[equation source]", text, flags=re.IGNORECASE)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _public_lightrag_final_chunk(chunk: dict) -> dict:
    return {key: value for key, value in chunk.items() if not str(key).startswith("_")}


def _enrich_lightrag_final_chunk_traceability(
    store: ProductStore,
    knowledge_base_id: str,
    document_id: str,
    chunk: dict,
) -> None:
    source_block_ids = [str(block_id) for block_id in chunk.get("source_block_ids") or [] if str(block_id).strip()]
    source_blocks = store.list_source_blocks_by_ids(knowledge_base_id, document_id, source_block_ids)
    traceable_chunks = [
        item
        for item in store.list_traceable_chunks(knowledge_base_id, document_id)
        if set(source_block_ids) & {str(block_id) for block_id in item.get("source_block_ids") or []}
    ]

    pages: list[int] = []
    bbox_list: list[list[float]] = []
    asset_ids: list[str] = []
    for traceable_chunk in traceable_chunks:
        _append_page_range(pages, traceable_chunk.get("page_start"), traceable_chunk.get("page_end"))
        for bbox in traceable_chunk.get("bbox_list") or []:
            _append_unique_bbox(bbox_list, bbox)
        for asset_id in traceable_chunk.get("asset_ids") or []:
            _append_unique_text(asset_ids, asset_id)
    for block in source_blocks:
        if block.get("page_idx") is not None:
            _append_unique_int(pages, block.get("page_idx"))
        _append_unique_bbox(bbox_list, block.get("bbox"))
        _append_unique_text(asset_ids, block.get("asset_id"))
    product_assets = store.list_document_assets(knowledge_base_id, document_id)
    for asset in chunk.get("lightrag_asset_items") or []:
        if not isinstance(asset, dict):
            continue
        if not _asset_is_displayable(asset):
            continue
        matching_product_asset = _matching_product_asset(asset, product_assets)
        if matching_product_asset:
            _append_unique_text(asset_ids, matching_product_asset.get("id"))
            if matching_product_asset.get("page_idx") is not None:
                _append_unique_int(pages, matching_product_asset.get("page_idx"))
            _append_unique_bbox(bbox_list, matching_product_asset.get("bbox"))
        else:
            _append_unique_text(asset_ids, asset.get("id"))
        if asset.get("page_idx") is not None:
            _append_unique_int(pages, asset.get("page_idx"))
        _append_unique_bbox(bbox_list, asset.get("bbox"))

    if pages:
        chunk["page_start"] = min(pages)
        chunk["page_end"] = max(pages)
    chunk["bbox_list"] = bbox_list
    chunk["asset_ids"] = asset_ids


def _append_page_range(pages: list[int], page_start: object, page_end: object) -> None:
    start = _safe_int(page_start)
    end = _safe_int(page_end)
    if start is None and end is None:
        return
    if start is None:
        start = end
    if end is None:
        end = start
    if start is None or end is None:
        return
    for page in range(min(start, end), max(start, end) + 1):
        _append_unique_int(pages, page)


def _append_unique_int(values: list[int], value: object) -> None:
    parsed = _safe_int(value)
    if parsed is not None and parsed not in values:
        values.append(parsed)


def _append_unique_text(values: list[str], value: object) -> None:
    text = str(value or "").strip()
    if text and text not in values:
        values.append(text)


def _append_unique_bbox(values: list[list[float]], bbox: object) -> None:
    if not isinstance(bbox, list) or len(bbox) < 4:
        return
    try:
        parsed = [float(value) for value in bbox[:4]]
    except (TypeError, ValueError):
        return
    if parsed not in values:
        values.append(parsed)


def _mapped_unique_source_block_ids(block_ids: list[str], block_id_map: dict[str, str]) -> list[str]:
    mapped_ids: list[str] = []
    seen: set[str] = set()
    for block_id in block_ids:
        mapped_id = block_id_map.get(str(block_id), str(block_id))
        if mapped_id and mapped_id not in seen:
            mapped_ids.append(mapped_id)
            seen.add(mapped_id)
    return mapped_ids


def _lightrag_position_source_block_id_map(
    sidecar_blocks: list[dict],
    source_block_rows: list[dict],
) -> dict[str, str]:
    source_id_by_position: dict[tuple[str, tuple[float, ...]], str] = {}
    for row in source_block_rows:
        source_id = str(row.get("id") or "")
        raw = row.get("raw") if isinstance(row.get("raw"), dict) else {}
        positions = raw.get("positions") if isinstance(raw.get("positions"), list) else []
        for position in positions:
            key = _position_key(position)
            if key and source_id:
                source_id_by_position.setdefault(key, source_id)

    mapping: dict[str, str] = {}
    for block in sidecar_blocks:
        block_id = str(block.get("blockid") or "").strip()
        positions = block.get("positions") if isinstance(block.get("positions"), list) else []
        for position in positions:
            key = _position_key(position)
            source_id = source_id_by_position.get(key) if key else None
            if block_id and source_id:
                mapping[block_id] = source_id
                break
    return mapping


def _position_key(position: object) -> tuple[str, tuple[float, ...]] | None:
    if not isinstance(position, dict):
        return None
    raw_range = position.get("range")
    if not isinstance(raw_range, list) or len(raw_range) < 4:
        return None
    try:
        bbox = tuple(round(float(value), 3) for value in raw_range[:4])
    except (TypeError, ValueError):
        return None
    return str(position.get("anchor") or ""), bbox


def _lightrag_sidecar_blocks_for_document(
    settings: Settings,
    store: ProductStore,
    knowledge_base_id: str,
    document: dict,
    final_chunks: list[dict],
) -> list[dict]:
    backend = store.get_lightrag_backend(knowledge_base_id)
    if not backend or backend.get("is_legacy") or not backend.get("workspace"):
        return []
    workspace = str(backend["workspace"])
    input_root = Path(settings.lightrag_workspace_runtime_root) / workspace / "inputs" / workspace
    parsed_root = input_root / "__parsed__"
    if not parsed_root.is_dir():
        return []

    ref_block_ids = {
        str(block_id)
        for chunk in final_chunks
        for block_id in (chunk.get("lightrag_source_block_ids") or chunk.get("source_block_ids") or [])
        if str(block_id).strip()
    }
    candidates = sorted(parsed_root.rglob("*.blocks.jsonl"))
    if not candidates:
        return []

    document_names = {
        str(document.get("id") or ""),
        str(document.get("title") or ""),
        str(document.get("source_file") or ""),
        Path(str(document.get("source_file") or "")).name,
        Path(str(document.get("title") or "")).name,
    }
    document_names = {name for name in document_names if name}
    name_matches: list[Path] = []
    for path in candidates:
        path_text = path.as_posix()
        if any(name and name in path_text for name in document_names):
            name_matches.append(path)

    for path in [*name_matches, *candidates]:
        blocks = _read_lightrag_sidecar_blocks(path)
        if not blocks:
            continue
        if ref_block_ids and ref_block_ids & {str(block.get("blockid") or "") for block in blocks}:
            return blocks
        if path in name_matches:
            return blocks
    return []


def _lightrag_sidecar_assets_for_document(
    settings: Settings,
    store: ProductStore,
    knowledge_base_id: str,
    document: dict,
) -> dict[str, dict]:
    backend = store.get_lightrag_backend(knowledge_base_id)
    if not backend or backend.get("is_legacy") or not backend.get("workspace"):
        return {}
    workspace = str(backend["workspace"])
    parsed_root = Path(settings.lightrag_workspace_runtime_root) / workspace / "inputs" / workspace / "__parsed__"
    if not parsed_root.is_dir():
        return {}

    document_names = {
        str(document.get("id") or ""),
        str(document.get("title") or ""),
        str(document.get("source_file") or ""),
        Path(str(document.get("source_file") or "")).name,
        Path(str(document.get("title") or "")).name,
    }
    document_names = {name for name in document_names if name}
    parsed_dirs = sorted({path.parent for path in parsed_root.rglob("*.blocks.jsonl")})
    name_matches = [
        path
        for path in parsed_dirs
        if any(name and name in path.as_posix() for name in document_names)
    ]
    candidates = name_matches or parsed_dirs

    assets: dict[str, dict] = {}
    for parsed_dir in candidates:
        for kind, suffix in (
            ("table", "*.tables.json"),
            ("drawing", "*.drawings.json"),
            ("equation", "*.equations.json"),
        ):
            for path in sorted(parsed_dir.glob(suffix)):
                for asset in _read_lightrag_sidecar_asset_items(path, kind):
                    asset_id = str(asset.get("id") or "").strip()
                    if asset_id:
                        assets.setdefault(asset_id, asset)
    return assets


def _read_lightrag_sidecar_asset_items(path: Path, kind: str) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []

    raw_items: list[object] = []
    plural_key = f"{kind}s"
    if isinstance(data, list):
        raw_items = data
    elif isinstance(data, dict):
        for key in (plural_key, "items", "data", "assets"):
            value = data.get(key)
            if isinstance(value, list):
                raw_items = value
                break
            if isinstance(value, dict):
                raw_items = list(value.values())
                break
        if not raw_items:
            if data.get("id"):
                raw_items = [data]
            elif all(isinstance(value, dict) for value in data.values()):
                raw_items = list(data.values())

    return [
        asset
        for item in raw_items
        if isinstance(item, dict)
        for asset in [_lightrag_sidecar_asset_item(item, kind, path.parent)]
        if asset
    ]


def _lightrag_sidecar_asset_item(item: dict, kind: str, base_dir: Path) -> dict:
    asset_id = str(item.get("id") or item.get("asset_id") or "").strip()
    if not asset_id:
        return {}
    page_idx, bbox = _lightrag_sidecar_asset_position(item)
    path = _lightrag_sidecar_asset_path(item)
    stored_path = _lightrag_sidecar_asset_stored_path(path, base_dir)
    return {
        "id": asset_id,
        "asset_type": kind,
        "page_idx": page_idx,
        "bbox": bbox,
        "caption": _lightrag_sidecar_asset_caption(item),
        "ocr_text": _lightrag_sidecar_asset_text(item),
        "table": _lightrag_sidecar_table_payload(item) if kind == "table" else {},
        "blockid": str(item.get("blockid") or item.get("block_id") or ""),
        "path": path,
        "stored_path": stored_path,
        "source_ref": str(item.get("self_ref") or item.get("ref") or ""),
        "raw": item,
    }


def _lightrag_sidecar_asset_path(item: dict) -> str:
    path = str(item.get("path") or item.get("src") or item.get("stored_path") or "").strip()
    if path:
        return path
    content = _lightrag_sidecar_content_payload(item)
    image_source = content.get("image_source") if content else None
    if isinstance(image_source, dict):
        return str(image_source.get("path") or image_source.get("src") or "").strip()
    return str(image_source or "").strip()


def _lightrag_sidecar_asset_stored_path(path: str, base_dir: Path) -> str | None:
    if not path:
        return None
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = base_dir / path
    return str(candidate) if candidate.is_file() else None


def _lightrag_sidecar_asset_position(item: dict) -> tuple[int | None, list[float]]:
    positions = item.get("positions") if isinstance(item.get("positions"), list) else []
    page_idx: int | None = None
    bbox: list[float] = []
    for position in positions:
        if not isinstance(position, dict):
            continue
        if page_idx is None:
            try:
                page_idx = max(int(str(position.get("anchor"))) - 1, 0)
            except (TypeError, ValueError):
                page_idx = None
        raw_range = position.get("range")
        if isinstance(raw_range, list) and len(raw_range) >= 4:
            try:
                bbox = [float(value) for value in raw_range[:4]]
            except (TypeError, ValueError):
                bbox = []
        if page_idx is not None or bbox:
            break
    if page_idx is None:
        page_idx = _safe_int(item.get("page_idx"))
    if page_idx is None:
        self_ref = str(item.get("self_ref") or item.get("ref") or "")
        match = re.search(r"content_list_v2\.json#/(\d+)(?:/|$)", self_ref)
        if match:
            page_idx = int(match.group(1))
    if not bbox and isinstance(item.get("bbox"), list):
        try:
            bbox = [float(value) for value in item["bbox"][:4]]
        except (TypeError, ValueError):
            bbox = []
    return page_idx, bbox


def _safe_int(value: object) -> int | None:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def _lightrag_sidecar_asset_caption(item: dict) -> str:
    content = _lightrag_sidecar_content_payload(item)
    for key in ("table_caption", "image_caption", "caption"):
        text = _sidecar_rich_text(content.get(key)) if content else ""
        if text:
            return text
    for key in ("caption", "title", "heading"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, list):
            text = _sidecar_rich_text(value)
            if text:
                return text
    return ""


def _lightrag_sidecar_asset_text(item: dict) -> str:
    result = item.get("llm_analyze_result")
    if isinstance(result, dict):
        for key in ("summary", "description", "text", "content"):
            value = result.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    for key in ("ocr_text", "text", "content", "description"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _lightrag_sidecar_table_payload(item: dict) -> dict[str, Any]:
    content = _lightrag_sidecar_content_payload(item)
    if content:
        for key in ("html", "table_body", "content", "text"):
            value = content.get(key)
            if isinstance(value, str) and value.strip():
                rows = table_rows_from_html(value)
                if rows:
                    return {"rows": rows, "headers": []}
    for key in ("table", "table_json"):
        value = item.get(key)
        if isinstance(value, dict):
            rows = value.get("rows")
            if isinstance(rows, list) and rows:
                return value
            for html_key in ("table_body", "html", "content", "text"):
                rows = table_rows_from_html(str(value.get(html_key) or ""))
                if rows:
                    return {"rows": rows, "headers": value.get("headers") or []}
    rows = item.get("rows")
    if isinstance(rows, list):
        return {"rows": rows}
    for key in ("table_body", "html", "content", "text"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            rows = table_rows_from_html(value)
            if rows:
                return {"rows": rows, "headers": []}
            return {key: value.strip(), "rows": []}
    return {}


def _lightrag_sidecar_content_payload(item: dict) -> dict[str, Any]:
    content = item.get("content")
    if isinstance(content, dict):
        return content
    if not isinstance(content, str) or not content.strip():
        return {}
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _sidecar_rich_text(value: object) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        for key in ("content", "text", "value"):
            text = _sidecar_rich_text(value.get(key))
            if text:
                return text
        return ""
    if isinstance(value, list):
        return " ".join(text for item in value for text in [_sidecar_rich_text(item)] if text).strip()
    return ""


def _lightrag_raw_bundle_diagnostics_for_document(
    settings: Settings,
    store: ProductStore,
    knowledge_base_id: str,
    document: dict,
) -> dict:
    backend = store.get_lightrag_backend(knowledge_base_id)
    if not backend or backend.get("is_legacy") or not backend.get("workspace"):
        return {"content_list_count": 0, "heading_count": 0, "type_counts": {}, "text_level_counts": {}, "heading_items": []}
    workspace = str(backend["workspace"])
    parsed_root = (
        Path(settings.lightrag_workspace_runtime_root)
        / workspace
        / "inputs"
        / workspace
        / "__parsed__"
    )
    if not parsed_root.is_dir():
        return {"content_list_count": 0, "heading_count": 0, "type_counts": {}, "text_level_counts": {}, "heading_items": []}

    document_names = {
        str(document.get("id") or ""),
        str(document.get("title") or ""),
        str(document.get("source_file") or ""),
        Path(str(document.get("source_file") or "")).name,
        Path(str(document.get("title") or "")).name,
    }
    document_names = {name for name in document_names if name}
    candidates = sorted(parsed_root.glob("*.mineru_raw/content_list.json"))
    name_matches = [
        path
        for path in candidates
        if any(name and name in path.as_posix() for name in document_names)
    ]
    for path in [*name_matches, *candidates]:
        try:
            content_list = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(content_list, list):
            continue
        type_counts: dict[str, int] = {}
        text_level_counts: dict[str, int] = {}
        heading_items: list[dict] = []
        for index, item in enumerate(content_list):
            if not isinstance(item, dict):
                continue
            item_type = str(item.get("type") or item.get("label") or "unknown")
            type_counts[item_type] = type_counts.get(item_type, 0) + 1
            if item_type == "text":
                level = item.get("text_level")
                level_key = str(level) if level is not None else "none"
                text_level_counts[level_key] = text_level_counts.get(level_key, 0) + 1
                if level is not None:
                    heading_items.append(
                        {
                            "index": index,
                            "page_idx": item.get("page_idx"),
                            "text_level": level,
                            "text": str(item.get("text") or "").strip()[:300],
                        }
                    )
        return {
            "content_list_count": len(content_list),
            "files": _lightrag_raw_bundle_files(path.parent),
            "heading_count": len(heading_items),
            "type_counts": type_counts,
            "text_level_counts": text_level_counts,
            "heading_items": heading_items[:100],
            "path": str(path),
        }
    return {"content_list_count": 0, "heading_count": 0, "type_counts": {}, "text_level_counts": {}, "heading_items": []}


def _stage_existing_parse_for_lightrag(
    *,
    settings: Settings,
    store: ProductStore,
    knowledge_base_id: str,
    document: dict,
    source_file: Path,
    document_name: str,
) -> dict[str, object]:
    content_list, source_output_dir = _load_existing_raganything_content_list(
        settings,
        knowledge_base_id,
        document,
    )
    if not content_list:
        raise LightRagClientError(
            "RAG-Anything parse output is missing; regenerate parse preview before replacing the LightRAG index."
        )
    backend = store.get_lightrag_backend(knowledge_base_id)
    if backend is None:
        backend = store.ensure_lightrag_backend(
            knowledge_base_id,
            settings.lightrag_base_url,
            settings.lightrag_workspace_port_start,
        )
    return stage_mineru_raw_bundle_for_lightrag(
        settings=settings,
        backend=backend,
        source_file=source_file,
        document_name=document_name,
        content_list=content_list,
        source_output_dir=source_output_dir,
    )


def _load_existing_raganything_content_list(
    settings: Settings,
    knowledge_base_id: str,
    document: dict,
) -> tuple[list[dict[str, Any]], Path | None]:
    parse_roots = [_raganything_parse_dir(settings, knowledge_base_id, document)]
    legacy_root = (
        Path(settings.product_db_path).parent
        / "raganything"
        / knowledge_base_id
        / Path(str(document.get("title") or "")).stem
    )
    if legacy_root not in parse_roots:
        parse_roots.append(legacy_root)
    candidates = sorted(
        [
            path
            for parse_root in parse_roots
            if parse_root.is_dir()
            for path in (
                *parse_root.rglob("*_content_list.json"),
                *parse_root.rglob("content_list.json"),
            )
        ],
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for path in candidates:
        try:
            content_list = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(content_list, list):
            continue
        items = [item for item in content_list if isinstance(item, dict)]
        if items:
            return items, path.parent
    return [], None


def _raganything_parse_dir(
    settings: Settings,
    knowledge_base_id: str,
    document: dict[str, Any],
) -> Path:
    directory_name = (
        str(document.get("id") or "document")
        if document.get("supersedes_document_id")
        or int(document.get("version_number") or 1) > 1
        else Path(str(document.get("title") or "document")).stem
    )
    return (
        Path(settings.product_db_path).parent
        / "raganything"
        / knowledge_base_id
        / directory_name
    )


def _lightrag_raw_bundle_files(raw_dir: Path) -> dict[str, bool]:
    return {
        name: (raw_dir / name).is_file()
        for name in (
            "content_list.json",
            "content_list_v2.json",
            "full.md",
            "middle.json",
            "layout.pdf",
        )
    }


def _read_lightrag_sidecar_blocks(blocks_path: Path) -> list[dict]:
    blocks: list[dict] = []
    try:
        lines = blocks_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for line in lines:
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(row, dict) or row.get("type") != "content":
            continue
        content = str(row.get("content") or "")
        positions = row.get("positions") if isinstance(row.get("positions"), list) else []
        blocks.append(
            {
                "blockid": row.get("blockid"),
                "heading": row.get("heading") or "",
                "level": int(row.get("level") or 0),
                "parent_headings": row.get("parent_headings") if isinstance(row.get("parent_headings"), list) else [],
                "content": content,
                "positions": positions,
                "char_count": len(content),
                "positions_count": len(positions),
            }
        )
    return blocks


def _lightrag_index_diagnostics(final_chunks: list[dict], sidecar_blocks: list[dict], raw_bundle: dict | None = None) -> dict:
    refs_per_chunk = [
        len(chunk.get("lightrag_source_block_ids") or chunk.get("source_block_ids") or [])
        for chunk in final_chunks
    ]
    sidecar_by_id = {
        str(block.get("blockid") or ""): block
        for block in sidecar_blocks
        if str(block.get("blockid") or "").strip()
    }
    level_counts: dict[str, int] = {}
    parent_paths: dict[str, int] = {}
    for block in sidecar_blocks:
        level_key = str(int(block.get("level") or 0))
        level_counts[level_key] = level_counts.get(level_key, 0) + 1
        parent_key = json.dumps(
            {
                "level": int(block.get("level") or 0),
                "parent_headings": block.get("parent_headings") or [],
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        parent_paths[parent_key] = parent_paths.get(parent_key, 0) + 1

    warnings: list[str] = []
    if not final_chunks:
        warnings.append("missing_lightrag_final_chunks")
    if final_chunks and max(refs_per_chunk or [0]) == 0:
        warnings.append("final_chunks_missing_sidecar_refs")
    if any(count > 1 for count in refs_per_chunk):
        warnings.append("final_chunks_merge_multiple_sidecar_blocks")
    if sidecar_blocks and len(level_counts) == 1 and len(sidecar_blocks) > 1:
        warnings.append("sidecar_blocks_share_single_level")
    if sidecar_blocks and len(parent_paths) == 1 and len(sidecar_blocks) > 1:
        warnings.append("sidecar_blocks_share_single_level_and_parent")
    if sidecar_blocks and final_chunks and len(final_chunks) < len(sidecar_blocks):
        warnings.append("final_chunk_count_lower_than_sidecar_blocks")

    raw_text_level_counts = raw_bundle.get("text_level_counts") if isinstance(raw_bundle, dict) else {}
    raw_heading_levels = [
        level
        for level, count in raw_text_level_counts.items()
        if level != "none" and int(count or 0) > 0
    ] if isinstance(raw_text_level_counts, dict) else []
    signals: list[str] = []
    if raw_heading_levels and len(raw_heading_levels) == 1:
        signals.append("raw_headings_single_level")
    if sidecar_blocks and len(level_counts) == 1 and len(sidecar_blocks) > 1:
        signals.append("sidecar_blocks_single_level")
    if sidecar_blocks and len(parent_paths) == 1 and len(sidecar_blocks) > 1:
        signals.append("sidecar_blocks_single_parent_path")
    if any(count > 1 for count in refs_per_chunk):
        signals.append("final_chunks_merge_sidecar_blocks")
    if sidecar_blocks and final_chunks and len(final_chunks) < len(sidecar_blocks):
        signals.append("final_chunk_count_lower_than_sidecar_blocks")

    likely_cause = "unknown"
    next_step = "inspect_raw_bundle_sidecar_and_final_chunks"
    if {
        "sidecar_blocks_single_level",
        "final_chunks_merge_sidecar_blocks",
    }.issubset(signals):
        likely_cause = "sidecar_structure_too_flat_for_lightrag_p_chunker"
        next_step = "repair_adapter_structure_mapping"

    return {
        "final_chunks": {
            "chunk_count": len(final_chunks),
            "max_refs_per_chunk": max(refs_per_chunk or [0]),
            "chunks": [
                {
                    "id": chunk.get("id"),
                    "chunk_index": chunk.get("chunk_index"),
                    "token_estimate": chunk.get("token_estimate"),
                    "source_block_count": len(chunk.get("lightrag_source_block_ids") or chunk.get("source_block_ids") or []),
                    "source_block_ids": list(chunk.get("source_block_ids") or []),
                    "lightrag_source_block_ids": list(chunk.get("lightrag_source_block_ids") or []),
                    "source_blocks": [
                        {
                            "blockid": block_id,
                            "heading": sidecar_by_id.get(str(block_id), {}).get("heading", ""),
                            "level": sidecar_by_id.get(str(block_id), {}).get("level"),
                            "parent_headings": sidecar_by_id.get(str(block_id), {}).get("parent_headings", []),
                        }
                        for block_id in (chunk.get("lightrag_source_block_ids") or chunk.get("source_block_ids") or [])
                    ],
                }
                for chunk in final_chunks
            ],
        },
        "sidecar": {
            "block_count": len(sidecar_blocks),
            "level_counts": level_counts,
            "parent_path_count": len(parent_paths),
            "blocks": sidecar_blocks[:100],
        },
        "structure_analysis": {
            "status": "collapsed" if likely_cause != "unknown" else "needs_inspection",
            "signals": signals,
            "likely_cause": likely_cause,
            "next_step": next_step,
        },
        "warnings": warnings,
    }


def _read_first_lightrag_json(storage_dirs: list[Path], filename: str) -> object:
    for storage_dir in storage_dirs:
        path = storage_dir / filename
        if not path.is_file():
            continue
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
    return None


def _lightrag_doc_status_for_document(doc_status: dict, document: dict) -> dict | None:
    strong_candidates = {
        str(document.get("id") or ""),
        str(document.get("source_file") or ""),
        Path(str(document.get("source_file") or "")).name,
    }
    weak_candidates = {
        str(document.get("title") or ""),
        Path(str(document.get("title") or "")).name,
    }
    strong_candidates = {item for item in strong_candidates if item}
    weak_candidates = {item for item in weak_candidates if item}
    best_item: dict | None = None
    best_score = 0
    for doc_id, item in doc_status.items():
        if not isinstance(item, dict):
            continue
        file_path = str(item.get("file_path") or "")
        metadata = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
        metadata_source = str(metadata.get("source_file") or "")
        item_candidates = {
            str(doc_id),
            file_path,
            Path(file_path).name,
            metadata_source,
            Path(metadata_source).name,
        }
        item_candidates = {candidate for candidate in item_candidates if candidate}
        strong_match = bool(strong_candidates & item_candidates)
        weak_match = bool(weak_candidates & item_candidates)
        if not strong_match and not weak_match:
            continue

        status = str(item.get("status") or "").lower()
        chunks_list = item.get("chunks_list")
        has_chunks = bool(chunks_list) if isinstance(chunks_list, list) else int(item.get("chunks_count") or 0) > 0
        score = 0
        if strong_match:
            score += 40
        if weak_match:
            score += 10
        if status in {"processed", "succeeded", "completed", "indexed"}:
            score += 30
        elif status == "failed":
            score -= 20
        if has_chunks:
            score += 30
        if score > best_score:
            best_score = score
            best_item = item
    return best_item


def _lightrag_chunk_sidecar_block_ids(chunk: dict) -> list[str]:
    block_ids: list[str] = []
    for ref in _lightrag_chunk_sidecar_refs(chunk):
        ref_type = str(ref.get("type") or ref.get("kind") or "block").strip().lower()
        if ref_type not in {"", "block"}:
            continue
        block_id = str(ref.get("id") or "").strip()
        if block_id:
            block_ids.append(block_id)
    return block_ids


def _lightrag_chunk_sidecar_asset_refs(chunk: dict) -> list[dict[str, str]]:
    asset_refs: list[dict[str, str]] = []
    for ref in _lightrag_chunk_sidecar_refs(chunk):
        ref_type = str(ref.get("type") or ref.get("kind") or "").strip().lower()
        ref_id = str(ref.get("id") or "").strip()
        if ref_type in {"table", "drawing", "image", "equation"} and ref_id:
            asset_refs.append({"type": ref_type, "id": ref_id})
    return asset_refs


def _lightrag_chunk_sidecar_refs(chunk: dict) -> list[dict]:
    sidecar = chunk.get("sidecar")
    if not isinstance(sidecar, dict):
        return []
    refs = sidecar.get("refs")
    if not isinstance(refs, list):
        return []
    return [ref for ref in refs if isinstance(ref, dict)]


def _lightrag_chunk_sidecar_assets(
    chunk: dict,
    block_ids: list[str],
    sidecar_assets: dict[str, dict],
) -> list[dict]:
    direct_ids = [
        str(ref.get("id") or "")
        for ref in (chunk.get("lightrag_asset_refs") or [])
        if isinstance(ref, dict) and str(ref.get("id") or "").strip()
    ]
    block_id_set = {str(block_id) for block_id in block_ids if str(block_id).strip()}
    assets: list[dict] = []
    seen: set[str] = set()

    for asset_id in direct_ids:
        asset = sidecar_assets.get(asset_id)
        if asset and asset_id not in seen:
            assets.append(asset)
            seen.add(asset_id)

    for asset in sidecar_assets.values():
        asset_id = str(asset.get("id") or "")
        raw = asset.get("raw") if isinstance(asset.get("raw"), dict) else {}
        block_id = str(asset.get("blockid") or raw.get("blockid") or "")
        if asset_id and block_id in block_id_set and asset_id not in seen:
            assets.append(asset)
            seen.add(asset_id)

    placeholder_refs = _raw_placeholder_asset_refs(chunk, [])
    if placeholder_refs:
        for asset in sidecar_assets.values():
            asset_id = str(asset.get("id") or "")
            if asset_id and asset_id not in seen and _asset_matches_placeholder_refs(asset, placeholder_refs):
                assets.append(asset)
                seen.add(asset_id)

    for asset in _caption_mentioned_sidecar_assets(chunk, sidecar_assets):
        asset_id = str(asset.get("id") or "")
        if asset_id and asset_id not in seen:
            assets.append(asset)
            seen.add(asset_id)

    return assets


def _caption_mentioned_sidecar_assets(chunk: dict, sidecar_assets: dict[str, dict]) -> list[dict]:
    text = str(chunk.get("text") or chunk.get("content") or "")
    table_mentions = {match.group(0).lower().replace(" ", "") for match in re.finditer(r"\bTable\s+\d+[A-Za-z]?\b", text)}
    if not table_mentions:
        return []
    matches: list[dict] = []
    for asset in sidecar_assets.values():
        if str(asset.get("asset_type") or "") != "table":
            continue
        caption_key = str(asset.get("caption") or "").lower().replace(" ", "")
        if any(mention in caption_key for mention in table_mentions):
            matches.append(asset)
    return matches


def _lightrag_final_chunk_for_citation(
    settings: Settings,
    store: ProductStore,
    knowledge_base_id: str,
    citation_raw: dict,
    citation_document_id: str,
    citation_chunk_id: str,
) -> tuple[str, dict] | None:
    target_chunk_id = str(citation_raw.get("chunk_id") or citation_chunk_id or "").strip()
    if not target_chunk_id:
        return None
    target_document = str(citation_raw.get("document_id") or citation_document_id or "")
    target_names = {
        target_document,
        Path(target_document).name,
        target_document.split("#", 1)[0],
        Path(target_document.split("#", 1)[0]).name,
    }
    target_names = {item for item in target_names if item}
    for document in store.list_documents(knowledge_base_id):
        if str(document.get("status") or "").lower() not in {
            "indexed",
            "indexing",
            "processed",
            "succeeded",
            "completed",
        }:
            continue
        document_names = {
            str(document.get("id") or ""),
            str(document.get("title") or ""),
            str(document.get("source_file") or ""),
            Path(str(document.get("source_file") or "")).name,
            Path(str(document.get("title") or "")).name,
        }
        if target_names and document_names and not (target_names & {item for item in document_names if item}):
            continue
        for chunk in _lightrag_final_chunks_for_document(settings, store, knowledge_base_id, document):
            if str(chunk.get("id") or "") == target_chunk_id:
                return str(document["id"]), chunk
    return None


@app.get(
    "/v1/knowledge-bases/{knowledge_base_id}/documents/{document_id:path}/chunks",
)
def list_document_chunks(
    knowledge_base_id: str,
    document_id: str,
    q: str | None = None,
    limit: int = 20,
    offset: int = 0,
    settings: Settings = Depends(get_settings),
    store: ProductStore = Depends(get_store),
) -> list[dict]:
    if limit < 1 or limit > 1000:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 1000")
    if offset < 0:
        raise HTTPException(status_code=400, detail="offset must be greater than or equal to 0")
    document = store.get_document(knowledge_base_id, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found")
    final_chunks = _lightrag_final_chunks_for_document(settings, store, knowledge_base_id, document)
    if final_chunks:
        if q:
            final_chunks = [
                chunk
                for chunk in final_chunks
                if q.lower() in _chunk_raw_text(chunk).lower()
            ]
        return [_public_lightrag_final_chunk(chunk) for chunk in final_chunks[offset : offset + limit]]
    chunks = store.list_document_chunks(
        knowledge_base_id,
        document_id,
        query=q,
        limit=limit,
        offset=offset,
    )
    return [_with_chunk_quality(chunk) for chunk in chunks]


@app.get(
    "/v1/knowledge-bases/{knowledge_base_id}/documents/{document_id:path}/index-diagnostics",
)
def get_document_index_diagnostics(
    knowledge_base_id: str,
    document_id: str,
    settings: Settings = Depends(get_settings),
    store: ProductStore = Depends(get_store),
) -> dict:
    document = store.get_document(knowledge_base_id, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found")
    raw_bundle = _lightrag_raw_bundle_diagnostics_for_document(
        settings,
        store,
        knowledge_base_id,
        document,
    )
    final_chunks = _lightrag_final_chunks_for_document(settings, store, knowledge_base_id, document)
    sidecar_blocks = _lightrag_sidecar_blocks_for_document(
        settings,
        store,
        knowledge_base_id,
        document,
        final_chunks,
    )
    diagnostics = _lightrag_index_diagnostics(final_chunks, sidecar_blocks, raw_bundle)
    return {
        "document_id": document_id,
        "document_status": document.get("status"),
        "raw_bundle": raw_bundle,
        **diagnostics,
    }


@app.get(
    "/v1/knowledge-bases/{knowledge_base_id}/documents/{document_id:path}",
    response_model=DocumentDetail,
)
def get_document_detail(
    knowledge_base_id: str,
    document_id: str,
    settings: Settings = Depends(get_settings),
    store: ProductStore = Depends(get_store),
) -> dict:
    document = store.get_document(knowledge_base_id, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found")
    chunk_limit = max(int(document.get("chunk_count") or 0), 100)
    chunks = _lightrag_final_chunks_for_document(settings, store, knowledge_base_id, document)
    if not chunks:
        chunks = store.list_document_chunks(
            knowledge_base_id,
            document_id,
            limit=chunk_limit,
            offset=0,
        )
    document["chunk_quality"] = summarize_chunk_quality(chunks)
    return document
@app.get("/v1/tasks", response_model=list[TaskRecord])
@app.get(
    "/v1/knowledge-bases/{knowledge_base_id}/tasks",
    response_model=list[TaskRecord],
)
def list_tasks(
    knowledge_base_id: str | None = None,
    store: ProductStore = Depends(get_store),
) -> list[dict]:
    return store.list_tasks(knowledge_base_id)


@app.get(
    "/v1/knowledge-bases/{knowledge_base_id}/queries",
    response_model=list[QueryRecord],
)
def list_queries(
    knowledge_base_id: str,
    store: ProductStore = Depends(get_store),
) -> list[dict]:
    store.ensure_knowledge_base(knowledge_base_id)
    return store.list_queries(knowledge_base_id)


@app.get("/v1/model-usage/summary")
def model_usage_summary(
    date: str | None = None,
    knowledge_base_id: str | None = None,
    settings: Settings = Depends(get_settings),
    store: ProductStore = Depends(get_store),
) -> dict:
    _sync_audit_log_usage(settings, store, knowledge_base_id, date)
    summary = store.summarize_model_usage(
        knowledge_base_id=knowledge_base_id,
        date=date,
    )
    _add_usage_summary_aliases(summary)
    return summary


@app.get("/v1/model-usage/events")
def model_usage_events(
    date: str | None = None,
    knowledge_base_id: str | None = None,
    operation: str | None = None,
    model: str | None = None,
    limit: int = 100,
    settings: Settings = Depends(get_settings),
    store: ProductStore = Depends(get_store),
) -> list[dict]:
    _sync_audit_log_usage(settings, store, knowledge_base_id, date)
    return store.list_model_usage(
        knowledge_base_id=knowledge_base_id,
        date=date,
        operation=operation,
        model=model,
        limit=min(max(int(limit or 100), 1), 1000),
        descending=True,
    )


def _operation_event_filter_args(**values: Any) -> dict[str, Any]:
    return {key: value for key, value in values.items() if value not in (None, "")}


@app.get("/v1/operation-events")
def operation_events(
    date_from: str | None = None,
    date_to: str | None = None,
    knowledge_base_id: str | None = None,
    document_id: str | None = None,
    task_id: str | None = None,
    query_id: str | None = None,
    lifecycle_operation_id: str | None = None,
    correlation_id: str | None = None,
    operation: str | None = None,
    stage: str | None = None,
    event_kind: str | None = None,
    provider: str | None = None,
    model: str | None = None,
    status: str | None = None,
    attribution_method: str | None = None,
    limit: int = 100,
    offset: int = 0,
    settings: Settings = Depends(get_settings),
    store: ProductStore = Depends(get_store),
) -> dict[str, Any]:
    _sync_audit_log_usage(
        settings,
        store,
        knowledge_base_id,
        date_from if date_from and date_from == date_to else None,
    )
    filters = _operation_event_filter_args(
        date_from=date_from,
        date_to=date_to,
        knowledge_base_id=knowledge_base_id,
        document_id=document_id,
        task_id=task_id,
        query_id=query_id,
        lifecycle_operation_id=lifecycle_operation_id,
        correlation_id=correlation_id,
        operation=operation,
        stage=stage,
        event_kind=event_kind,
        provider=provider,
        model=model,
        status=status,
        attribution_method=attribution_method,
    )
    return store.list_operation_events(
        limit=min(max(int(limit or 100), 1), 1000),
        offset=max(int(offset or 0), 0),
        **filters,
    )


@app.get("/v1/operation-events/trends")
def operation_event_trends(
    date_from: str | None = None,
    date_to: str | None = None,
    knowledge_base_id: str | None = None,
    document_id: str | None = None,
    task_id: str | None = None,
    query_id: str | None = None,
    lifecycle_operation_id: str | None = None,
    correlation_id: str | None = None,
    operation: str | None = None,
    stage: str | None = None,
    event_kind: str | None = None,
    provider: str | None = None,
    model: str | None = None,
    status: str | None = None,
    attribution_method: str | None = None,
    bucket: str = "day",
    settings: Settings = Depends(get_settings),
    store: ProductStore = Depends(get_store),
) -> dict[str, Any]:
    resolved_bucket = "hour" if bucket == "hour" else "day"
    _sync_audit_log_usage(settings, store, knowledge_base_id, None)
    filters = _operation_event_filter_args(**locals())
    for key in ("bucket", "settings", "store"):
        filters.pop(key, None)
    return {
        "bucket": resolved_bucket,
        "items": store.summarize_operation_event_trends(
            bucket=resolved_bucket,
            **filters,
        ),
    }


@app.get("/v1/operation-events/export.csv")
def export_operation_events(
    date_from: str | None = None,
    date_to: str | None = None,
    knowledge_base_id: str | None = None,
    document_id: str | None = None,
    task_id: str | None = None,
    query_id: str | None = None,
    lifecycle_operation_id: str | None = None,
    correlation_id: str | None = None,
    operation: str | None = None,
    stage: str | None = None,
    event_kind: str | None = None,
    provider: str | None = None,
    model: str | None = None,
    status: str | None = None,
    attribution_method: str | None = None,
    settings: Settings = Depends(get_settings),
    store: ProductStore = Depends(get_store),
) -> Response:
    _sync_audit_log_usage(settings, store, knowledge_base_id, None)
    filters = _operation_event_filter_args(**locals())
    for key in ("settings", "store"):
        filters.pop(key, None)
    items = store.list_operation_events(limit=10000, offset=0, **filters)["items"]
    columns = [
        "id",
        "created_at",
        "event_kind",
        "stage",
        "operation",
        "status",
        "provider",
        "model",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "cache_hit",
        "elapsed_seconds",
        "knowledge_base_id",
        "document_id",
        "task_id",
        "query_id",
        "lifecycle_operation_id",
        "correlation_id",
        "parent_event_id",
        "attempt",
        "attribution_method",
        "error_message",
    ]
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    writer.writerows({column: item.get(column) for column in columns} for item in items)
    return Response(
        content="\ufeff" + output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=operation-events.csv"},
    )


@app.post(
    "/v1/knowledge-bases/{knowledge_base_id}/documents/texts",
    response_model=SubmitDocumentResult,
)
def insert_texts(
    knowledge_base_id: str,
    request: InsertTextsRequest,
    client: LightRagHttpClient = Depends(get_lightrag_client),
    store: ProductStore = Depends(get_store),
) -> SubmitDocumentResult:
    store.ensure_knowledge_base(knowledge_base_id)
    _raise_if_knowledge_base_maintenance(store, knowledge_base_id)
    file_sources = request.file_sources or [
        f"{knowledge_base_id}/inline-text-{index + 1}.txt"
        for index in range(len(request.texts))
    ]
    if len(file_sources) != len(request.texts):
        raise HTTPException(status_code=400, detail="file_sources must match texts length")

    try:
        result = client.insert_texts(request.texts, file_sources)
    except LightRagClientError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    source = file_sources[0]
    store.record_document(
        knowledge_base_id=knowledge_base_id,
        document_id=result.document_id,
        title=source.split("/")[-1],
        source_file=source,
        status="submitted",
    )
    chunks, preview_error = build_chunk_previews(
        filename=source.split("/")[-1],
        content="\n\n".join(request.texts).encode("utf-8"),
        content_type="text/plain",
    )
    if chunks:
        store.replace_document_chunks(knowledge_base_id, result.document_id, chunks)
    if preview_error:
        store.record_document(
            knowledge_base_id=knowledge_base_id,
            document_id=result.document_id,
            title=source.split("/")[-1],
            source_file=source,
            status="submitted",
            last_error=preview_error,
        )
    store.record_task(
        task_id=result.task_id,
        knowledge_base_id=knowledge_base_id,
        document_id=result.document_id,
        status="submitted",
        stage="ingestion",
    )
    return result


@app.post(
    "/v1/knowledge-bases/{knowledge_base_id}/documents/files",
    response_model=SubmitDocumentResult,
)
async def upload_file(
    knowledge_base_id: str,
    file: UploadFile = File(...),
    indexing_mode: IndexingMode = Form("full"),
    client: LightRagHttpClient = Depends(get_lightrag_client),
    store: ProductStore = Depends(get_store),
) -> SubmitDocumentResult:
    filename = Path(file.filename or "").name
    if not filename or filename in {".", ".."}:
        raise HTTPException(status_code=400, detail="Filename is required")

    store.ensure_knowledge_base(knowledge_base_id)
    _raise_if_knowledge_base_maintenance(store, knowledge_base_id)
    content = await file.read()
    try:
        result = client.upload_file(
            filename,
            content,
            file.content_type or "application/octet-stream",
            indexing_mode,
        )
    except LightRagClientError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    document_id = f"{knowledge_base_id}/{filename}"
    store.record_document(
        knowledge_base_id=knowledge_base_id,
        document_id=document_id,
        title=filename,
        source_file=filename,
        status="submitted",
        file_size=len(content),
        mime_type=file.content_type or "application/octet-stream",
    )
    chunks, preview_error = build_chunk_previews(
        filename=filename,
        content=content,
        content_type=file.content_type or "application/octet-stream",
    )
    if chunks:
        store.replace_document_chunks(knowledge_base_id, document_id, chunks)
    if preview_error:
        store.record_document(
            knowledge_base_id=knowledge_base_id,
            document_id=document_id,
            title=filename,
            source_file=filename,
            status="submitted",
            file_size=len(content),
            mime_type=file.content_type or "application/octet-stream",
            last_error=preview_error,
        )
    store.record_task(
        task_id=result.task_id,
        knowledge_base_id=knowledge_base_id,
        document_id=document_id,
        status="submitted",
        stage=f"ingestion_{indexing_mode}",
    )
    return SubmitDocumentResult(
        document_id=document_id,
        task_id=result.task_id,
        raw=result.raw,
    )


@app.post(
    "/v1/knowledge-bases/{knowledge_base_id}/documents/parse",
    response_model=ParseDocumentResponse,
)
async def parse_document(
    knowledge_base_id: str,
    file: UploadFile = File(...),
    parser: str = Form("mineru"),
    parse_method: str = Form("auto"),
    settings: Settings = Depends(get_settings),
    store: ProductStore = Depends(get_store),
    raganything_parser: RagAnythingDocumentParser = Depends(get_raganything_parser),
) -> dict:
    filename = Path(file.filename or "").name
    if not filename or filename in {".", ".."}:
        raise HTTPException(status_code=400, detail="Filename is required")

    store.ensure_knowledge_base(knowledge_base_id)
    content = await file.read()
    document_id = f"{knowledge_base_id}/{filename}"
    task_id = f"parse-{uuid4().hex}"
    runtime_root = Path(settings.product_db_path).parent
    upload_dir = runtime_root / "uploads" / knowledge_base_id
    parse_dir = runtime_root / "raganything" / knowledge_base_id / Path(filename).stem
    upload_dir.mkdir(parents=True, exist_ok=True)
    input_path = upload_dir / filename
    input_path.write_bytes(content)

    store.record_document(
        knowledge_base_id=knowledge_base_id,
        document_id=document_id,
        title=filename,
        source_file=filename,
        status="parsing",
        file_size=len(content),
        mime_type=file.content_type or "application/octet-stream",
    )
    store.record_task(
        task_id=task_id,
        knowledge_base_id=knowledge_base_id,
        document_id=document_id,
        status="running",
        stage="raganything_parse",
    )

    try:
        parsed = await raganything_parser.parse_file(
            file_path=input_path,
            output_dir=parse_dir,
            parser=parser,
            parse_method=parse_method,
        )
    except RagAnythingParserError as exc:
        store.update_task_status(task_id, "failed", error=str(exc))
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        message = f"RAG-Anything parse failed: {exc}"
        store.update_task_status(task_id, "failed", error=message)
        raise HTTPException(status_code=502, detail=message) from exc

    content_list = parsed.get("content_list") or []
    if not isinstance(content_list, list):
        content_list = []
    preview_blocks = _content_preview_blocks(content_list)
    chunks = [
        {
            "chunk_index": index,
            "content": block["text"],
            "source_name": filename,
        }
        for index, block in enumerate(preview_blocks)
        if block["text"]
    ]
    if chunks:
        store.replace_document_chunks(knowledge_base_id, document_id, chunks)
    store.update_task_status(task_id, "parsed")
    store.record_document(
        knowledge_base_id=knowledge_base_id,
        document_id=document_id,
        title=filename,
        source_file=filename,
        status="parsed",
        file_size=len(content),
        mime_type=file.content_type or "application/octet-stream",
    )

    return {
        "document_id": document_id,
        "task_id": task_id,
        "status": "parsed",
        "parser": parser,
        "parse_method": parse_method,
        "raganything_doc_id": parsed.get("doc_id"),
        "content_block_count": len(content_list),
        "content_type_counts": _content_type_counts(content_list),
        "preview_blocks": preview_blocks[:20],
        "raw": parsed.get("raw") or {},
    }


@app.get("/v1/pipeline-status", response_model=PipelineStatus)
@app.get(
    "/v1/knowledge-bases/{knowledge_base_id}/pipeline-status",
    response_model=PipelineStatus,
)
def get_pipeline_status(
    client: LightRagHttpClient = Depends(get_lightrag_client),
) -> PipelineStatus:
    try:
        return client.get_pipeline_status()
    except LightRagClientError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/v1/tasks/recover")
@app.post("/v1/knowledge-bases/{knowledge_base_id}/tasks/recover")
def recover_abnormal_tasks(
    client: LightRagHttpClient = Depends(get_lightrag_client),
) -> dict[str, object]:
    try:
        return client.reprocess_abnormal_documents()
    except LightRagClientError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/v1/tasks/{task_id}", response_model=TrackStatus)
@app.get(
    "/v1/knowledge-bases/{knowledge_base_id}/tasks/{task_id}",
    response_model=TrackStatus,
)
def get_task_status(
    task_id: str,
    knowledge_base_id: str | None = None,
    client: LightRagHttpClient = Depends(get_lightrag_client),
    settings: Settings = Depends(get_settings),
    store: ProductStore = Depends(get_store),
) -> TrackStatus:
    try:
        status = client.get_track_status(task_id)
    except LightRagClientError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if knowledge_base_id:
        _reconcile_indexing_tasks(
            store,
            knowledge_base_id,
            client,
            settings,
            known_statuses={task_id: status},
        )
    else:
        try:
            store.update_task_status(task_id, status.status)
        except KeyError:
            pass
    return status


@app.post("/v1/knowledge-bases/{knowledge_base_id}/query", response_model=None)
def query(
    knowledge_base_id: str,
    request: QueryRequest,
    client: LightRagHttpClient = Depends(get_lightrag_client),
    rerank_client: RerankHttpClient = Depends(get_rerank_client),
    settings: Settings = Depends(get_settings),
    store: ProductStore = Depends(get_store),
) -> dict:
    started = monotonic()
    store.ensure_knowledge_base(knowledge_base_id)
    _raise_if_knowledge_base_maintenance(store, knowledge_base_id)
    query_id = f"query-{uuid4().hex}"
    correlation_id = f"corr-{uuid4().hex}"
    original_question = request.question
    active_documents = store.list_active_documents(knowledge_base_id)
    named_documents = _documents_named_in_question(
        original_question,
        active_documents,
    )
    document_scope_ids = [str(document.get("id") or "") for document in named_documents]
    document_scope_sources = [
        Path(str(document.get("source_file") or "")).name
        for document in named_documents
        if str(document.get("source_file") or "").strip()
    ]
    query_rewrite = _query_rewrite_plan(request)
    request = _plan_query_request(request, query_rewrite)
    workspace = _usage_workspace(store, knowledge_base_id)
    audit_context = AuditContext(
        workspace=workspace,
        knowledge_base_id=knowledge_base_id,
        query_id=query_id,
        correlation_id=correlation_id,
    )
    _record_query_rewrite_usage(store, audit_context, query_rewrite)
    retrieval_strategy = "evidence_first"
    retrieval_fallback: dict[str, Any] = {"status": "not_needed"}
    try:
        result = _run_evidence_retrieval_with_audit(
            client,
            request,
            store,
            audit_context,
            phase="primary",
            answer_query=original_question,
            document_ids=document_scope_sources,
        )
        if _should_fallback_to_vector(request, result):
            primary_request = request
            primary_result = result
            fallback_request = request.model_copy(update={"mode": "vector"})
            try:
                fallback_result = _run_evidence_retrieval_with_audit(
                    client,
                    fallback_request,
                    store,
                    audit_context,
                    phase="fallback",
                    answer_query=original_question,
                    document_ids=document_scope_sources,
                )
            except LightRagClientError as fallback_exc:
                retrieval_fallback = {
                    "status": "failed",
                    "from_mode": primary_request.mode,
                    "to_mode": fallback_request.mode,
                    "error": str(fallback_exc),
                }
            else:
                if _query_result_has_evidence(fallback_result):
                    request = fallback_request
                    result = fallback_result
                    retrieval_fallback = {
                        "status": "used",
                        "from_mode": primary_request.mode,
                        "to_mode": fallback_request.mode,
                        "primary_raw_summary": _raw_summary(primary_result.raw),
                    }
                else:
                    retrieval_fallback = {
                        "status": "no_evidence",
                        "from_mode": primary_request.mode,
                        "to_mode": fallback_request.mode,
                        "primary_raw_summary": _raw_summary(primary_result.raw),
                        "fallback_raw_summary": _raw_summary(fallback_result.raw),
                    }
    except LightRagClientError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    else:
        _filter_query_result_to_active_documents(
            result,
            store.list_documents(knowledge_base_id),
            active_documents,
        )
        _preserve_raw_lightrag_answer(result.raw, result.answer)
        result.raw["query_plan"] = _query_plan_debug(request)
        result.raw["query_rewrite"] = query_rewrite
        _record_answer_usage(store, audit_context, result.raw, monotonic() - started)
    raw_answer = result.answer
    enriched_citations = _enrich_query_citations(settings, store, knowledge_base_id, result.citations)
    answer_evidence_ids: list[str] = []
    for evidence_id in re.findall(r"\[(E\d+)\]", _strip_lightrag_references(raw_answer)):
        if evidence_id not in answer_evidence_ids:
            answer_evidence_ids.append(evidence_id)
    citation_evidence_ids = [
        str(citation.get("evidence_id") or "")
        for citation in enriched_citations
        if str(citation.get("evidence_id") or "")
    ]
    answer_raw = result.raw.get("answer") if isinstance(result.raw.get("answer"), dict) else {}
    binding_version = str(answer_raw.get("evidence_binding_version") or "")
    binding_status = str(answer_raw.get("evidence_binding_status") or "unbound")
    invalid_evidence_ids = answer_raw.get("invalid_evidence_ids") or []
    uncited_segments = answer_raw.get("uncited_segments") or []
    fact_validation_errors = answer_raw.get("fact_validation_errors") or []
    document_coverage = answer_raw.get("document_coverage") or {}
    binding_retry_count = int(answer_raw.get("evidence_binding_retry_count") or 0)
    binding_initial_status = str(
        answer_raw.get("evidence_binding_initial_status") or binding_status
    )
    initial_fact_validation_errors = (
        answer_raw.get("initial_fact_validation_errors") or []
    )
    initial_invalid_evidence_ids = answer_raw.get("initial_invalid_evidence_ids") or []
    initial_uncited_segments = answer_raw.get("initial_uncited_segments") or []
    binding_correction_status = answer_raw.get("evidence_binding_correction_status")
    correction_invalid_evidence_ids = (
        answer_raw.get("correction_invalid_evidence_ids") or []
    )
    correction_uncited_segments = answer_raw.get("correction_uncited_segments") or []
    correction_fact_validation_errors = (
        answer_raw.get("correction_fact_validation_errors") or []
    )
    bindings_valid = (
        binding_version == REQUIRED_EVIDENCE_BINDING_VERSION
        and binding_status == "valid"
        and not invalid_evidence_ids
        and not uncited_segments
        and not fact_validation_errors
        and bool(answer_evidence_ids)
        and answer_evidence_ids == citation_evidence_ids
        and _citations_match_document_scope(enriched_citations, document_scope_ids)
    )
    if bindings_valid:
        answer = _strip_lightrag_references(raw_answer).strip()
        final_citations = enriched_citations
        grounding_debug: dict[str, Any] = {
            "answer_grounding": "lightrag_bound_answer",
            "answer_path": "lightrag_bound_answer",
        }
    else:
        clarification = _document_clarification_answer(
            store,
            knowledge_base_id,
            original_question,
        )
        answer = clarification or "现有资料不足以提供可核验的答案。"
        final_citations = []
        grounding_debug = {
            "answer_grounding": "clarification_required" if clarification else "insufficient_evidence",
            "answer_path": "clarification_required" if clarification else "insufficient_evidence",
        }
    result.raw["evidence_binding_validation"] = {
        "status": "valid" if bindings_valid else "rejected",
        "upstream_version": binding_version,
        "required_version": REQUIRED_EVIDENCE_BINDING_VERSION,
        "upstream_status": binding_status,
        "answer_evidence_ids": answer_evidence_ids,
        "citation_evidence_ids": citation_evidence_ids,
        "invalid_evidence_ids": invalid_evidence_ids,
        "uncited_segments": uncited_segments,
        "fact_validation_errors": fact_validation_errors,
        "document_coverage": document_coverage,
        "retry_count": binding_retry_count,
        "initial_status": binding_initial_status,
        "initial_invalid_evidence_ids": initial_invalid_evidence_ids,
        "initial_uncited_segments": initial_uncited_segments,
        "initial_fact_validation_errors": initial_fact_validation_errors,
        "correction_status": binding_correction_status,
        "correction_invalid_evidence_ids": correction_invalid_evidence_ids,
        "correction_uncited_segments": correction_uncited_segments,
        "correction_fact_validation_errors": correction_fact_validation_errors,
        "document_scope_ids": document_scope_ids,
    }
    result.raw["asset_query"] = {
        "status": "bound_chunk_projection_only",
        "candidate_count": 0,
        "asset_ids": [
            str(citation.get("asset_id") or "")
            for citation in final_citations
            if str(citation.get("asset_id") or "")
        ],
    }
    rerank_debug = {
        "rerank_applied": False,
        "rerank_status": "disabled_product_postprocess",
        "lightrag_rerank_status": _lightrag_rerank_status(request, result),
        "rerank_model": getattr(getattr(rerank_client, "_settings", None), "rerank_model", None),
    }
    _record_rerank_usage(store, audit_context, request, result, rerank_debug)
    temporal_debug = {"temporal_guard": "disabled_product_postprocess"}
    _attach_evidence_metadata(answer, final_citations)
    _attach_public_citation_asset_types(final_citations, answer, original_question)
    final_citations = _public_citation_data(final_citations)
    answer_sections = _lightrag_answer_sections(answer, final_citations)

    query_record = store.record_query(
        knowledge_base_id=knowledge_base_id,
        question=original_question,
        answer=answer,
        mode=request.mode,
        citations=final_citations,
        query_id=query_id,
        correlation_id=correlation_id,
    )
    stored_citations = store.list_citations(query_record["id"])
    for index, citation in enumerate(final_citations):
        if index < len(stored_citations):
            citation["id"] = stored_citations[index]["id"]
            citation["citation_id"] = stored_citations[index]["id"]
    evidence_pack = _evidence_pack(final_citations)
    debug = _query_debug(request, answer, final_citations, result.raw)
    debug.update(
        {
            "retrieval_strategy": retrieval_strategy,
            "retrieval_candidate_count": len(enriched_citations),
            "final_evidence_count": len(final_citations),
            "answer_section_count": len(answer_sections),
            "generator_model": "lightrag",
            "retrieval_fallback": retrieval_fallback,
            "asset_query": result.raw.get("asset_query", {"candidate_count": 0, "asset_ids": []}),
            **grounding_debug,
            **rerank_debug,
            **temporal_debug,
        }
    )
    response_body = QueryResponse(
        answer=answer,
        citations=final_citations,
        raw=result.raw,
        debug=debug,
        answer_sections=answer_sections,
        evidence_pack=evidence_pack,
    ).model_dump()
    response_body["citations"] = final_citations
    return response_body


def _run_evidence_retrieval(
    client: LightRagHttpClient,
    request: QueryRequest,
    *,
    answer_query: str | None = None,
    document_ids: list[str] | None = None,
) -> QueryResponse:
    kwargs = _query_request_kwargs(
        request,
        answer_query=answer_query,
        document_ids=document_ids,
    )
    try:
        result = client.query_data(request.question, request.mode, request.top_k, **kwargs)
    except TypeError:
        if client.__class__ is LightRagHttpClient:
            raise
        result = client.query_data(request.question, request.mode, request.top_k)
    if request.diagnostic_retrieval:
        diagnostic_kwargs = _query_retrieval_kwargs(
            request,
            answer_query=answer_query,
            document_ids=document_ids,
        )
        try:
            diagnostic = client.query_retrieval_data(
                request.question,
                request.mode,
                request.top_k,
                **diagnostic_kwargs,
            )
        except TypeError:
            if client.__class__ is LightRagHttpClient:
                raise
            diagnostic = client.query_retrieval_data(request.question, request.mode, request.top_k)
        result.raw["retrieval_diagnostic"] = diagnostic.raw
    return result


def _run_evidence_retrieval_with_audit(
    client: LightRagHttpClient,
    request: QueryRequest,
    store: ProductStore,
    context: AuditContext,
    *,
    phase: str,
    answer_query: str | None = None,
    document_ids: list[str] | None = None,
) -> QueryResponse:
    started = monotonic()
    try:
        result = _run_evidence_retrieval(
            client,
            request,
            answer_query=answer_query,
            document_ids=document_ids,
        )
    except LightRagClientError as exc:
        _record_query_data_usage(
            store,
            context,
            request,
            phase=phase,
            elapsed_seconds=monotonic() - started,
            result=None,
            error=str(exc),
        )
        raise
    _record_query_data_usage(
        store,
        context,
        request,
        phase=phase,
        elapsed_seconds=monotonic() - started,
        result=result,
        error=None,
    )
    if request.diagnostic_retrieval and isinstance(result.raw.get("retrieval_diagnostic"), dict):
        UsageAudit(store).process(
            operation="query_retrieval_data",
            status="succeeded",
            context=context,
            provider="lightrag",
            model="lightrag_retrieval",
            stage="retrieval_diagnostic",
            raw={
                "phase": phase,
                "mode": request.mode,
                "query_plan": _query_plan_debug(request),
                "result_summary": _raw_summary(result.raw.get("retrieval_diagnostic") or {}),
            },
        )
    return result


def _record_query_rewrite_usage(
    store: ProductStore,
    context: AuditContext,
    query_rewrite: dict,
) -> None:
    llm_called = bool(query_rewrite.get("llm_called"))
    audit = UsageAudit(store)
    if llm_called:
        audit.model_call(
            provider="product",
            model=str(query_rewrite.get("model") or "unknown"),
            operation="query_rewrite",
            status="succeeded",
            context=context,
            stage="query_rewrite",
            prompt_tokens=int(query_rewrite.get("prompt_tokens") or 0),
            completion_tokens=int(query_rewrite.get("completion_tokens") or 0),
            total_tokens=int(query_rewrite.get("total_tokens") or 0),
            raw=query_rewrite,
        )
    else:
        audit.process(
            operation="query_rewrite",
            status="skipped",
            context=context,
            stage="query_rewrite",
            raw=query_rewrite,
        )


def _record_query_data_usage(
    store: ProductStore,
    context: AuditContext,
    request: QueryRequest,
    *,
    phase: str,
    elapsed_seconds: float,
    result: QueryResponse | None,
    error: str | None,
) -> None:
    raw_json: dict[str, Any] = {
        "phase": phase,
        "mode": request.mode,
        "top_k": request.top_k,
        "query_plan": _query_plan_debug(request),
    }
    if result is not None:
        raw_json.update(
            {
                "evidence_count": len(result.citations),
                "chunk_count": len(_raw_chunks(result.raw.get("data") if isinstance(result.raw.get("data"), dict) else {})),
                "result_summary": _raw_summary(result.raw),
                "lightrag_rerank_status": _lightrag_rerank_status(request, result),
            }
        )
    if error:
        raw_json["error"] = error
    UsageAudit(store).process(
        operation="query_data",
        status="failed" if error else ("fallback" if phase == "fallback" else "succeeded"),
        context=context,
        provider="lightrag",
        model="lightrag_retrieval",
        stage=f"retrieval_{phase}",
        elapsed_seconds=elapsed_seconds,
        error_message=error,
        raw=raw_json,
    )


def _record_answer_usage(
    store: ProductStore,
    context: AuditContext,
    raw: dict,
    elapsed_seconds: float,
) -> None:
    usage = _usage_from_raw(raw)
    UsageAudit(store).model_call(
        provider="lightrag",
        model=str(usage["model"]),
        operation="answer",
        status="succeeded",
        context=context,
        stage="answer",
        prompt_tokens=int(usage["prompt_tokens"] or 0),
        completion_tokens=int(usage["completion_tokens"] or 0),
        total_tokens=int(usage["total_tokens"] or 0),
        cache_hit=bool(usage["cache_hit"]),
        elapsed_seconds=elapsed_seconds,
        raw={
            "query_plan": raw.get("query_plan"),
            "query_rewrite": raw.get("query_rewrite"),
            "usage": {
                "model": usage["model"],
                "prompt_tokens": usage["prompt_tokens"],
                "completion_tokens": usage["completion_tokens"],
                "total_tokens": usage["total_tokens"],
                "cache_hit": usage["cache_hit"],
            },
            "raw_summary": _raw_summary(raw),
        },
    )


def _record_asset_answer_usage(
    store: ProductStore,
    knowledge_base_id: str,
    workspace: str,
    request: QueryRequest,
    citations: list[dict],
    answer_path: str,
) -> None:
    semantic_available = answer_path == "asset_grounded_answer"
    store.record_model_usage(
        provider="product",
        model="asset_grounding",
        operation="asset_answer",
        status="succeeded" if semantic_available else "skipped",
        workspace=workspace,
        knowledge_base_id=knowledge_base_id,
        raw_json={
            "reason": (
                "lightrag_declined_asset_evidence"
                if semantic_available
                else "asset_semantics_unavailable"
            ),
            "answer_path": answer_path,
            "semantic_available": semantic_available,
            "query_plan": _query_plan_debug(request),
            "asset_ids": [str(citation.get("asset_id") or "") for citation in citations if citation.get("asset_id")],
            "evidence_count": len(citations),
        },
    )


def _record_rerank_usage(
    store: ProductStore,
    context: AuditContext,
    request: QueryRequest,
    result: QueryResponse,
    rerank_debug: dict[str, Any],
) -> None:
    status = str(rerank_debug.get("lightrag_rerank_status") or _lightrag_rerank_status(request, result))
    if status in {"disabled", "skipped_no_chunks"}:
        usage_status = "skipped"
    elif status in {"failed", "failed_observed"}:
        usage_status = "failed"
    elif status == "executed_observed":
        usage_status = "succeeded"
    else:
        usage_status = "unknown"
    data = result.raw.get("data") if isinstance(result.raw.get("data"), dict) else {}
    chunk_count = len(_raw_chunks(data))
    candidate_count = max(len(result.citations), chunk_count)
    raw = {
            "mode": request.mode,
            "query_plan": _query_plan_debug(request),
            "lightrag_rerank_status": status,
            "requested": bool(request.enable_rerank),
            "candidate_count": candidate_count,
            "execution_observable": status != "unknown_unobservable",
            "evidence_count": len(result.citations),
            "chunk_count": chunk_count,
        }
    audit = UsageAudit(store)
    if status == "executed_observed":
        audit.model_call(
            provider="lightrag",
            model=str(rerank_debug.get("rerank_model") or "unknown"),
            operation="rerank",
            status=usage_status,
            context=context,
            stage="rerank",
            raw=raw,
            attribution_method="upstream_observed",
        )
    else:
        audit.process(
            operation="rerank",
            status=usage_status,
            context=context,
            provider="lightrag",
            model=str(rerank_debug.get("rerank_model") or "unknown"),
            stage="rerank",
            raw=raw,
            attribution_method=(
                "unobservable" if status == "unknown_unobservable" else "explicit"
            ),
        )


def _should_fallback_to_vector(request: QueryRequest, result: QueryResponse) -> bool:
    return request.mode in {"mix", "hybrid", "graph", "multimodal"} and not _query_result_has_evidence(result)


def _query_result_has_evidence(result: QueryResponse) -> bool:
    if result.citations:
        return True
    data = result.raw.get("data") if isinstance(result.raw.get("data"), dict) else {}
    return bool(_raw_chunks(data))


def _lightrag_rerank_status(request: QueryRequest, result: QueryResponse) -> str:
    if not request.enable_rerank:
        return "disabled"
    if not _query_result_has_evidence(result):
        return "skipped_no_chunks"
    return "unknown_unobservable"


def _query_request_kwargs(
    request: QueryRequest,
    *,
    answer_query: str | None = None,
    document_ids: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "chunk_top_k": request.chunk_top_k,
        "enable_rerank": request.enable_rerank,
        "hl_keywords": request.hl_keywords,
        "ll_keywords": request.ll_keywords,
        "max_entity_tokens": request.max_entity_tokens,
        "max_relation_tokens": request.max_relation_tokens,
        "max_total_tokens": request.max_total_tokens,
        "include_references": request.include_references,
        "include_chunk_content": request.include_chunk_content,
        "user_prompt": _grounded_answer_prompt(),
        "answer_query": answer_query,
        "document_ids": document_ids,
    }


def _query_retrieval_kwargs(
    request: QueryRequest,
    *,
    answer_query: str | None = None,
    document_ids: list[str] | None = None,
) -> dict[str, Any]:
    kwargs = _query_request_kwargs(
        request,
        answer_query=answer_query,
        document_ids=document_ids,
    )
    kwargs.pop("user_prompt", None)
    return kwargs


def _grounded_answer_prompt() -> str:
    return (
        "Answer only the original user question. "
        "Treat any retrieval guidance appended to the query as retrieval-only. "
        "Do not discuss retrieval hints or evidence selection, and do not compare unused alternative evidence. "
        "Use the most direct evidence for each requested fact. "
        "For a named table, figure, or structured asset, prefer its exact structured values "
        "over rounded prose and do not repeat the same fact at conflicting precision. "
        "Put one or more supplied E evidence IDs on the same line as every factual sentence or list item. "
        "Do not emit file-level numeric references such as [1]; use only the supplied E evidence IDs."
    )


def _document_clarification_answer(
    store: ProductStore,
    knowledge_base_id: str,
    question: str,
) -> str | None:
    documents = [
        document
        for document in store.list_documents(knowledge_base_id)
        if str(document.get("status") or "").lower()
        in {"indexed", "indexing", "processed", "succeeded", "completed"}
    ]
    if len(documents) < 2 or _is_multi_source_query(question):
        return None
    if _question_names_document(question, documents):
        return None
    return (
        "当前知识库包含多篇文档，问题未明确指向哪篇文档。"
        "请补充文档名称或研究名称后再提问。"
    )


def _question_names_document(question: str, documents: list[dict]) -> bool:
    return bool(_documents_named_in_question(question, documents))


def _document_title_parts(title: str) -> tuple[str, set[str], set[str], set[str]]:
    stem = Path(str(title or "")).stem.casefold()
    normalized = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", stem)
    latin = {
        token
        for token in re.findall(r"[a-z0-9]{4,}", stem)
        if not token.isdigit()
    }
    han = set(re.findall(r"[\u4e00-\u9fff]+", stem))
    years = set(re.findall(r"(?<!\d)(?:19|20)\d{2}(?!\d)", stem))
    return normalized, latin, han, years


def _documents_named_in_question(question: str, documents: list[dict]) -> list[dict]:
    normalized_question = re.sub(
        r"[^a-z0-9\u4e00-\u9fff]+", "", (question or "").casefold()
    )
    question_years = set(
        re.findall(r"(?<!\d)(?:19|20)\d{2}(?!\d)", question or "")
    )
    generic_tokens = {
        "study",
        "paper",
        "document",
        "journal",
        "jama",
        "ophthalmol",
        "ophthalmology",
    }
    prepared: list[tuple[dict, str, set[str], set[str]]] = []
    owners: dict[str, set[int]] = {}
    for index, document in enumerate(documents):
        normalized_title, latin, han, years = _document_title_parts(
            str(document.get("title") or "")
        )
        aliases = {
            token for token in latin if token not in generic_tokens
        } | {token for token in han if len(token) >= 2}
        prepared.append((document, normalized_title, aliases, years))
        for alias in aliases:
            owners.setdefault(alias, set()).add(index)

    matched: list[dict] = []
    for index, (document, normalized_title, aliases, years) in enumerate(prepared):
        exact_match = bool(
            normalized_title and normalized_title in normalized_question
        )
        alias_match = False
        for alias in aliases:
            if alias not in normalized_question:
                continue
            is_two_han = bool(re.fullmatch(r"[\u4e00-\u9fff]{2}", alias))
            if (owners.get(alias) == {index} and not is_two_han) or (
                years and bool(years & question_years)
            ):
                alias_match = True
                break
        if exact_match or alias_match:
            matched.append(document)
    return matched


def _citations_match_document_scope(
    citations: list[dict], document_scope_ids: list[str]
) -> bool:
    allowed = {str(document_id or "").casefold() for document_id in document_scope_ids}
    if not allowed:
        return True
    for citation in citations:
        identifiers = {
            str(citation.get("document_id") or ""),
            str(citation.get("_traceable_document_id") or ""),
        }
        normalized = {
            Path(value.replace("\\", "/")).stem.casefold()
            for value in identifiers
            if value
        }
        if not normalized.intersection(allowed):
            return False
    return True


def _filter_query_result_to_active_documents(
    result: QueryResponse,
    all_documents: list[dict],
    active_documents: list[dict],
) -> None:
    if not all_documents:
        return

    active_ids = {str(document.get("id") or "") for document in active_documents}
    blocked = _document_identity_tokens(
        [document for document in all_documents if str(document.get("id") or "") not in active_ids]
    )

    def is_allowed(value: object) -> bool:
        data = value.model_dump() if hasattr(value, "model_dump") else dict(value)
        identifiers = [
            data.get("document_id"),
            data.get("_traceable_document_id"),
            data.get("source"),
            data.get("source_title"),
            data.get("title"),
            data.get("file_path"),
        ]
        return not bool(_identity_tokens(identifiers) & blocked)

    result.citations = [citation for citation in result.citations if is_allowed(citation)]
    data = result.raw.get("data") if isinstance(result.raw, dict) else None
    if not isinstance(data, dict) or not isinstance(data.get("chunks"), list):
        return
    data["chunks"] = [chunk for chunk in data["chunks"] if is_allowed(chunk)]


def _document_identity_tokens(documents: list[dict]) -> set[str]:
    return _identity_tokens(
        value
        for document in documents
        for value in (
            document.get("id"),
            document.get("title"),
            document.get("source_file"),
        )
    )


def _identity_tokens(values: Any) -> set[str]:
    tokens: set[str] = set()
    for value in values:
        text = str(value or "").strip().replace("\\", "/")
        if not text:
            continue
        for variant in {text, text.split("#", 1)[0]}:
            tokens.add(variant.casefold())
            path = Path(variant)
            tokens.add(path.name.casefold())
            tokens.add(path.stem.casefold())
    return tokens


def _plan_query_request(request: QueryRequest, rewrite_plan: dict[str, Any] | None = None) -> QueryRequest:
    rewrite_plan = rewrite_plan or _query_rewrite_plan(request)
    updates: dict[str, Any] = {}
    retrieval_query = str(rewrite_plan.get("retrieval_query") or "").strip()
    if retrieval_query and retrieval_query != request.question:
        updates["question"] = retrieval_query
    if request.chunk_top_k is None:
        updates["chunk_top_k"] = rewrite_plan.get("suggested_chunk_top_k") or 20
    if request.enable_rerank is None:
        updates["enable_rerank"] = True
    suggested_mode = str(rewrite_plan.get("suggested_mode") or "").strip()
    if suggested_mode and suggested_mode != request.mode:
        updates["mode"] = suggested_mode
    if not request.hl_keywords and rewrite_plan.get("high_level_keywords"):
        updates["hl_keywords"] = rewrite_plan["high_level_keywords"]
    if not request.ll_keywords and rewrite_plan.get("low_level_keywords"):
        updates["ll_keywords"] = rewrite_plan["low_level_keywords"]
    if not updates:
        return request
    return request.model_copy(update=updates)


def _query_rewrite_plan(request: QueryRequest) -> dict[str, Any]:
    question = request.question.strip()
    person = _extract_query_person(question)
    years = _extract_query_years(question)
    temporal_focus = _detect_temporal_focus(question, years)
    if _looks_like_research_question_query(question):
        intent = "research_question"
    elif _looks_like_resume_or_work_query(question):
        intent = "resume_work"
    else:
        intent = "general"
    high_level_keywords = _planned_high_level_keywords(intent)
    low_level_keywords = _planned_low_level_keywords(
        intent=intent,
        person=person,
        years=years,
        temporal_focus=temporal_focus,
    )
    return {
        "planner": "product_rule",
        "llm_called": False,
        "call_count": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "intent": intent,
        "person": person,
        "time_range": _query_time_range(years),
        "temporal_focus": temporal_focus,
        "original_query": question,
        "retrieval_query": _planned_retrieval_query(
            question=question,
            intent=intent,
            temporal_focus=temporal_focus,
        ),
        "suggested_mode": _planned_query_mode(request, intent, temporal_focus, years),
        "suggested_top_k": request.top_k,
        "suggested_chunk_top_k": 20,
        "high_level_keywords": high_level_keywords,
        "low_level_keywords": low_level_keywords,
    }


def _planned_query_mode(
    request: QueryRequest,
    intent: str,
    temporal_focus: str | None,
    years: list[int],
) -> str:
    if request.mode == "mix" and intent == "resume_work" and (temporal_focus or years):
        return "vector"
    return request.mode


def _planned_retrieval_query(
    *,
    question: str,
    intent: str,
    temporal_focus: str | None,
) -> str:
    if _target_table_mentions(question):
        return (
            f"{question}\n"
            "Retrieval hint: prioritize the exact structured table rows from the named table, "
            "preserve decimal precision, and do not substitute rounded prose values."
        )
    if intent == "research_question":
        return (
            f"{question}\n"
            "Retrieval hint: What is the research question or key question of the study? "
            "Prioritize title, abstract, key points, objective, question, and introduction sections."
        )
    if intent != "resume_work":
        return question
    if temporal_focus == "recent":
        return (
            f"{question}\n"
            "检索约束：优先使用简历中的工作经历、项目经历、带时间范围的条目和主要工作内容回答；"
            "不要把自我评价、求职定位、个人概述作为当前正在做什么的事实来源，除非只用于补充背景。"
        )
    if temporal_focus == "first":
        return (
            f"{question}\n"
            "检索约束：优先使用简历中最早的带时间范围工作经历、公司、职位和主要工作内容回答。"
        )
    if temporal_focus == "range":
        return (
            f"{question}\n"
            "检索约束：优先使用指定时间范围内的工作经历、公司、职位、项目和主要工作内容回答。"
        )
    return (
        f"{question}\n"
        "检索约束：优先使用工作经历、项目经历和主要工作内容，概述类内容只作为补充背景。"
    )


def _looks_like_resume_or_work_query(question: str) -> bool:
    return any(
        token in question
        for token in (
            "最近",
            "当前",
            "现在",
            "目前",
            "第一份",
            "最早",
            "工作",
            "经历",
            "做什么",
            "项目",
            "公司",
        )
    )


def _looks_like_research_question_query(question: str) -> bool:
    normalized = (question or "").replace(" ", "").lower()
    if "research question" in normalized or "key question" in normalized:
        return True
    research_tokens = (
        "\u7814\u7a76\u95ee\u9898",
        "\u6838\u5fc3\u95ee\u9898",
        "\u5173\u952e\u95ee\u9898",
        "\u7814\u7a76\u76ee\u7684",
        "\u7814\u7a76\u76ee\u6807",
    )
    question_tokens = ("\u4ec0\u4e48", "\u662f\u4ec0\u4e48", "\u54ea\u4e2a", "\u54ea\u4e9b")
    return any(token in normalized for token in research_tokens) and any(
        token in normalized for token in question_tokens
    )


def _extract_query_person(question: str) -> str | None:
    patterns = (
        r"([\u4e00-\u9fff]{2,4})(?:最近|目前|当前|现在|第一份|最早)",
        r"([\u4e00-\u9fff]{2,4})(?=(?:20\d{2}|19\d{2}))",
        r"([\u4e00-\u9fff]{2,4})(?:在|做|的)",
    )
    for pattern in patterns:
        match = re.search(pattern, question)
        if not match:
            continue
        person = match.group(1)
        if person not in {"最近", "目前", "当前", "现在", "第一份", "工作", "经历", "项目", "公司"}:
            return person
    return None


def _extract_query_years(question: str) -> list[str]:
    return _unique_strings(re.findall(r"(?:19|20)\d{2}(?:\.\d{1,2})?", question))


def _query_time_range(years: list[str]) -> dict[str, str] | None:
    if len(years) < 2:
        return None
    return {"start": years[0], "end": years[-1]}


def _detect_temporal_focus(question: str, years: list[str]) -> str | None:
    if any(token in question for token in ("第一份", "第一段", "最早", "起始")):
        return "first"
    if len(years) >= 2:
        return "range"
    if any(token in question for token in ("最近", "目前", "当前", "现在", "至今")):
        return "recent"
    if any(token in question for token in ("过往", "之前", "以前", "历史")):
        return "past"
    return None


def _planned_high_level_keywords(intent: str) -> list[str]:
    if intent == "resume_work":
        return ["工作经历", "项目经历"]
    return []


def _planned_low_level_keywords(
    *,
    intent: str,
    person: str | None,
    years: list[str],
    temporal_focus: str | None,
) -> list[str]:
    if intent != "resume_work":
        return []
    keywords: list[str] = []
    if person:
        keywords.append(person)
    if temporal_focus == "recent":
        keywords.extend(["最近", "当前", "至今", "2025", "2024", "工作内容"])
    elif temporal_focus == "first":
        keywords.extend(["第一份", "最早", "起始", "工作内容", "公司"])
    elif temporal_focus == "range":
        keywords.extend(years)
        keywords.extend(["工作内容", "公司", "项目"])
    elif temporal_focus == "past":
        keywords.extend(["过往", "之前", "工作经历", "项目经历"])
    else:
        keywords.extend(["工作内容", "项目经历"])
    return _unique_strings(keywords)


def _unique_strings(values: list[str]) -> list[str]:
    seen: set[str] = set()
    unique: list[str] = []
    for value in values:
        item = str(value).strip()
        if item and item not in seen:
            unique.append(item)
            seen.add(item)
    return unique


def _asset_query_citations(
    store: ProductStore,
    knowledge_base_id: str,
    request: QueryRequest,
) -> list[dict]:
    targets = _asset_query_targets(request.question)
    if not targets["labels"] and not targets["types"] and not targets["tokens"]:
        return []
    indexed_statuses = {"indexed", "processed", "completed", "succeeded"}
    scored: list[tuple[int, int, dict]] = []
    order = 0
    for document in store.list_documents(knowledge_base_id):
        if str(document.get("status") or "").lower() not in indexed_statuses:
            continue
        assets = store.list_document_assets(knowledge_base_id, str(document["id"]))
        blocks = store.list_source_blocks(knowledge_base_id, str(document["id"]))
        blocks_by_asset_id: dict[str, list[dict]] = {}
        for block in blocks:
            asset_id = str(block.get("asset_id") or "")
            if asset_id:
                blocks_by_asset_id.setdefault(asset_id, []).append(block)
        sequence_by_id = _asset_sequence_by_id(assets)
        for asset in assets:
            if not _asset_is_displayable(asset):
                continue
            score = _asset_query_score(asset, blocks_by_asset_id.get(str(asset.get("id") or ""), []), sequence_by_id, targets)
            if score <= 0:
                continue
            score += _document_asset_query_score(document, request.question)
            citation = _citation_from_document_asset(document, asset, blocks_by_asset_id.get(str(asset.get("id") or ""), []), score)
            scored.append((score, order, citation))
            order += 1
    if not scored:
        return []
    scored.sort(key=lambda item: (-item[0], item[1]))
    limit = max(1, min(int(request.top_k or 8), 20))
    citations = [citation for _, _, citation in scored[:limit]]
    for index, citation in enumerate(citations, start=1):
        citation["reference_id"] = str(index)
    return citations


def _asset_query_targets(question: str) -> dict[str, Any]:
    text = question or ""
    labels: list[tuple[str, str]] = []
    for match in re.finditer(
        r"(?<![A-Za-z0-9])(?:figure|fig\.?)\s*([0-9]+[A-Za-z]?)(?![A-Za-z0-9])",
        text,
        flags=re.IGNORECASE,
    ):
        labels.append(("figure", match.group(1).lower()))
    for match in re.finditer(
        r"(?<![A-Za-z0-9])table\s*([0-9]+[A-Za-z]?)(?![A-Za-z0-9])",
        text,
        flags=re.IGNORECASE,
    ):
        labels.append(("table", match.group(1).lower()))
    for match in re.finditer(r"\u56fe\s*([0-9]+[A-Za-z]?)", text, flags=re.IGNORECASE):
        labels.append(("figure", match.group(1).lower()))
    for match in re.finditer(r"\u8868\s*([0-9]+[A-Za-z]?)", text, flags=re.IGNORECASE):
        labels.append(("table", match.group(1).lower()))

    lowered = text.lower()
    types: set[str] = set()
    if re.search(r"\b(?:figure|fig\.?|image|drawing|picture)\b", lowered) or "\u56fe" in text:
        types.update({"image", "drawing"})
    if re.search(r"\btable\b", lowered) or "\u8868" in text:
        types.add("table")
    if re.search(r"\bequation\b", lowered) or "\u516c\u5f0f" in text:
        types.add("equation")
    return {
        "labels": labels,
        "types": types,
        "ordinals": _asset_query_ordinals(text),
        "visual_kinds": _asset_query_visual_kinds(text),
        "tokens": _asset_query_tokens(text),
    }


def _asset_query_visual_kinds(text: str) -> set[str]:
    lowered = (text or "").lower()
    kinds: set[str] = set()
    if "流程图" in (text or "") or re.search(r"\b(?:flowchart|workflow|process\s+diagram)\b", lowered):
        kinds.add("flowchart")
    return kinds


def _asset_query_ordinals(text: str) -> dict[str, int]:
    lowered = (text or "").lower()
    ordinal: int | None = None
    ordinal_patterns = [
        (1, (r"\bfirst\s+(?:figure|fig\.?|image|drawing|picture|table)\b", r"第\s*1\s*(?:张|幅|个)?\s*(?:图|图片|表)", r"第一\s*(?:张|幅|个)?\s*(?:图|图片|表)", r"首\s*(?:张|幅|个)?\s*(?:图|图片|表)")),
        (2, (r"\bsecond\s+(?:figure|fig\.?|image|drawing|picture|table)\b", r"第\s*2\s*(?:张|幅|个)?\s*(?:图|图片|表)", r"第二\s*(?:张|幅|个)?\s*(?:图|图片|表)")),
        (3, (r"\bthird\s+(?:figure|fig\.?|image|drawing|picture|table)\b", r"第\s*3\s*(?:张|幅|个)?\s*(?:图|图片|表)", r"第三\s*(?:张|幅|个)?\s*(?:图|图片|表)")),
    ]
    for value, patterns in ordinal_patterns:
        if any(re.search(pattern, lowered if pattern.startswith(r"\b") else text or "", flags=re.IGNORECASE) for pattern in patterns):
            ordinal = value
            break
    if ordinal is None:
        return {}
    ordinals: dict[str, int] = {}
    if re.search(r"\b(?:figure|fig\.?|image|drawing|picture)\b", lowered) or "图" in (text or ""):
        ordinals["figure"] = ordinal
    if re.search(r"\btable\b", lowered) or "表" in (text or ""):
        ordinals["table"] = ordinal
    return ordinals


def _asset_query_tokens(text: str) -> set[str]:
    stopwords = {
        "what",
        "does",
        "show",
        "shows",
        "shown",
        "report",
        "reports",
        "figure",
        "fig",
        "table",
        "image",
        "drawing",
        "the",
        "and",
        "for",
        "with",
    }
    without_labels = re.sub(
        r"(?<![A-Za-z0-9])(?:figure|fig\.?|table)\s*[0-9]+[A-Za-z]?|[图表]\s*[0-9]+[A-Za-z]?",
        " ",
        text or "",
        flags=re.IGNORECASE,
    )
    return {
        token.lower()
        for token in re.findall(r"[A-Za-z][A-Za-z0-9_-]{3,}|\d+(?:\.\d+)?", without_labels)
        if token.lower() not in stopwords
    }


def _asset_sequence_by_id(assets: list[dict]) -> dict[str, dict[str, int]]:
    counters: dict[str, int] = {}
    sequence: dict[str, dict[str, int]] = {}
    for asset in sorted(assets, key=lambda item: (item.get("page_idx") is None, item.get("page_idx") or 0, str(item.get("id") or ""))):
        asset_id = str(asset.get("id") or "")
        if not asset_id:
            continue
        for asset_type in _asset_query_types(asset):
            counters[asset_type] = counters.get(asset_type, 0) + 1
            sequence.setdefault(asset_id, {})[asset_type] = counters[asset_type]
    return sequence


def _asset_query_types(asset: dict) -> set[str]:
    asset_type = str(asset.get("asset_type") or "").lower()
    query_types = {_asset_query_type(asset_type)}
    if _asset_has_visual_source(asset):
        query_types.add("figure")
    return {item for item in query_types if item}


def _asset_query_type(asset_type: str) -> str:
    if asset_type in {"image", "drawing"}:
        return "figure"
    if asset_type == "table":
        return "table"
    if asset_type == "equation":
        return "equation"
    return asset_type


def _asset_has_visual_source(asset: dict) -> bool:
    raw = asset.get("raw") if isinstance(asset.get("raw"), dict) else {}
    table = asset.get("table") if isinstance(asset.get("table"), dict) else {}
    image_source = table.get("image_source")
    return bool(
        asset.get("stored_path")
        or asset.get("path")
        or raw.get("img_path")
        or raw.get("image_path")
        or raw.get("path")
        or raw.get("src")
        or image_source
    )


def _asset_query_score(asset: dict, source_blocks: list[dict], sequence_by_id: dict[str, dict[str, int]], targets: dict[str, Any]) -> int:
    asset_type = str(asset.get("asset_type") or "").lower()
    query_types = _asset_query_types(asset)
    target_types: set[str] = targets["types"]
    labels: list[tuple[str, str]] = targets["labels"]
    ordinals: dict[str, int] = targets.get("ordinals") or {}
    visual_kinds: set[str] = targets.get("visual_kinds") or set()
    text = _asset_search_text(asset, source_blocks)
    score = 0
    matching_labels = [label for label in labels if label[0] in query_types]
    if matching_labels:
        if any(_asset_label_matches(asset, source_blocks, sequence_by_id, label_type, label_value) for label_type, label_value in matching_labels):
            score += 1000
        else:
            return 0
    elif labels:
        return 0
    matching_ordinals = [(asset_type, ordinal) for asset_type, ordinal in ordinals.items() if asset_type in query_types]
    if matching_ordinals:
        asset_sequence = sequence_by_id.get(str(asset.get("id") or ""), {})
        if any(asset_sequence.get(asset_type) == ordinal for asset_type, ordinal in matching_ordinals):
            score += 900
        elif not matching_labels:
            return 0
    if target_types:
        type_matches = asset_type in target_types or bool(query_types & target_types)
        if type_matches:
            score += 100
        elif not matching_labels:
            return 0
    if "flowchart" in visual_kinds:
        flowchart_score = _asset_flowchart_signal_score(text)
        if flowchart_score <= 0:
            return 0
        score += flowchart_score
    for token in targets["tokens"]:
        if token in text:
            score += 10
    if not labels and not target_types and score < 20:
        return 0
    return score


def _asset_flowchart_signal_score(text: str) -> int:
    normalized = (text or "").lower()
    strong_signals = (
        "flowchart",
        "workflow",
        "pipeline",
        "process",
        "procedure",
        "protocol",
        "scheduled",
        "schedule",
        "visits",
        "visit",
        "randomization",
        "randomized",
        "enrolled",
        "assigned",
        "follow-up",
        "follow up",
        "step",
        "steps",
        "流程",
        "步骤",
        "链路",
        "管线",
        "入库",
        "核验",
        "随机",
        "随访",
    )
    weak_signals = (
        "baseline",
        "weeks",
        "week",
    )
    strong_matches = sum(1 for signal in strong_signals if signal in normalized)
    if strong_matches <= 0:
        return 0
    weak_matches = sum(1 for signal in weak_signals if signal in normalized)
    return (strong_matches * 80) + (weak_matches * 20)


def _document_asset_query_score(document: dict, question: str) -> int:
    query = _normalize_asset_match_text(question)
    if not query:
        return 0
    candidates = [
        str(document.get("title") or ""),
        str(document.get("source_file") or ""),
        str(document.get("id") or ""),
    ]
    score = 0
    for candidate in candidates:
        normalized = _normalize_asset_match_text(candidate)
        if not normalized:
            continue
        stem = re.sub(r"\b(?:pdf|docx?|xlsx?|pptx?)\b$", "", normalized).strip()
        if stem and len(stem) >= 3 and stem in query:
            score = max(score, 2000)
        elif normalized and normalized in query:
            score = max(score, 1200)
    return score


def _normalize_asset_match_text(text: str) -> str:
    cleaned = re.sub(r"[\s_.:/\\-]+", " ", (text or "").lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _asset_label_matches(
    asset: dict,
    source_blocks: list[dict],
    sequence_by_id: dict[str, dict[str, int]],
    label_type: str,
    label_value: str,
) -> bool:
    text = _asset_search_text(asset, source_blocks)
    normalized = re.sub(r"[\s_.:-]+", "", text.lower())
    if label_type == "table":
        if f"table{label_value}" in normalized or f"表{label_value}" in normalized or f"asset-table-{label_value}" in normalized:
            return True
    if label_type == "figure":
        caption = _clean_asset_text(str(asset.get("caption") or "")).lower()
        if str(asset.get("asset_type") or "").lower() == "table" and re.search(r"\btable\s*\d+", caption):
            return False
        if f"figure{label_value}" in normalized or f"fig{label_value}" in normalized or f"图{label_value}" in normalized:
            return True
        if f"asset-image-{label_value}" in normalized or f"asset-drawing-{label_value}" in normalized:
            return True
    try:
        label_number = int(re.match(r"\d+", label_value).group(0))  # type: ignore[union-attr]
    except (AttributeError, ValueError):
        return False
    return sequence_by_id.get(str(asset.get("id") or ""), {}).get(label_type) == label_number


def _asset_search_text(asset: dict, source_blocks: list[dict]) -> str:
    parts = [
        str(asset.get("id") or ""),
        str(asset.get("caption") or ""),
        str(asset.get("ocr_text") or ""),
        _asset_visual_summary(asset),
        _asset_table_text(asset),
    ]
    parts.extend(str(block.get("text") or "") for block in source_blocks)
    return _clean_asset_text("\n".join(parts)).lower()


def _citation_from_document_asset(document: dict, asset: dict, source_blocks: list[dict], score: int) -> dict:
    asset_id = str(asset.get("id") or "")
    source_block_ids = [str(block.get("id")) for block in source_blocks if block.get("id")]
    return {
        "document_id": str(document["id"]),
        "chunk_id": f"asset:{asset_id}",
        "title": document.get("title") or document.get("source_file") or str(document["id"]),
        "snippet": _asset_citation_text(asset),
        "score": float(score),
        "source_block_ids": source_block_ids,
        "page_idx": asset.get("page_idx"),
        "source_type": "asset",
        "asset_id": asset_id,
        "asset_ids": [asset_id],
        "asset_captions": [str(asset.get("caption") or "")] if str(asset.get("caption") or "").strip() else [],
        "_asset_item": dict(asset),
    }


def _compose_asset_grounded_answer(request: QueryRequest, citations: list[dict]) -> str:
    lines: list[str] = []
    targets = _asset_query_targets(request.question)
    asks_for_figure = bool({"image", "drawing"} & set(targets.get("types") or set())) or any(
        label_type == "figure" for label_type, _ in targets.get("labels") or []
    )
    for index, citation in enumerate(citations[: max(1, min(int(request.top_k or 3), 3))], start=1):
        snippet = str(citation.get("snippet") or "").strip()
        if not snippet:
            continue
        source_type = str(citation.get("source_type") or "")
        asset_id = str(citation.get("asset_id") or "")
        if asks_for_figure:
            prefix = "The matched figure/image shows"
        elif source_type == "asset" and "table" in asset_id.lower():
            prefix = "The matched table reports"
        elif source_type == "asset" and any(marker in asset_id.lower() for marker in ("image", "drawing")):
            prefix = "The matched figure/image shows"
        else:
            prefix = "The matched asset contains"
        lines.append(f"{prefix}: {snippet} [{index}]")
    if not lines:
        return "No directly matching asset evidence was found."
    return "\n".join(lines)


def _compose_table_row_answer(request: QueryRequest, citations: list[dict]) -> str | None:
    if "table" not in set(_asset_query_targets(request.question).get("types") or set()):
        return None
    query_tokens = _asset_query_tokens(request.question)
    if not query_tokens:
        return None

    best: tuple[int, int, dict, list[list[dict]], list[dict]] | None = None
    for citation_index, citation in enumerate(citations):
        asset = citation.get("_asset_item") if isinstance(citation.get("_asset_item"), dict) else {}
        if str(asset.get("asset_type") or "").lower() != "table":
            continue
        rows = _structured_table_rows(asset)
        if len(rows) < 2 or not isinstance(rows[0], list):
            continue
        for row in rows[1:]:
            if not isinstance(row, list):
                continue
            row_text = " ".join(str(cell.get("text") or "") for cell in row if isinstance(cell, dict)).lower()
            score = sum(1 for token in query_tokens if token in row_text)
            if score <= 0:
                continue
            candidate = (score, -citation_index, citation, rows, row)
            if best is None or candidate[:2] > best[:2]:
                best = candidate
    if best is None:
        return None

    _, negative_index, citation, rows, row = best
    citation_index = -negative_index
    headers = rows[0]
    row_label = _clean_asset_text(str((row[0] if row else {}).get("text") or ""))
    values: list[tuple[str, str]] = []
    for header, cell in zip(headers[1:], row[1:]):
        header_text = _clean_asset_text(str(header.get("text") or "")) if isinstance(header, dict) else ""
        value_text = _clean_asset_text(str(cell.get("text") or "")) if isinstance(cell, dict) else ""
        if not header_text or not value_text or value_text.upper() in {"NA", "N/A"}:
            continue
        values.append((header_text, value_text))
    if not values:
        return None

    caption = _clean_asset_text(
        str((citation.get("_asset_item") or {}).get("caption") or citation.get("title") or "")
    )
    if re.search(r"[\u4e00-\u9fff]", request.question or ""):
        details = "；".join(f"{header}：{value}" for header, value in values)
        return f"{caption} 中，{row_label} 为：{details}。[{citation_index + 1}]"
    details = "; ".join(f"{header}: {value}" for header, value in values)
    return f"In {caption}, {row_label} is reported as {details}. [{citation_index + 1}]"


def _structured_table_rows(asset: dict) -> list[list[dict[str, Any]]]:
    table = asset.get("table") if isinstance(asset.get("table"), dict) else {}
    rows = table.get("rows") if isinstance(table.get("rows"), list) else []
    structured_rows = rows
    if len(rows) == 1 and isinstance(rows[0], list) and len(rows[0]) == 1:
        cell = rows[0][0] if isinstance(rows[0][0], dict) else {}
        html = str(cell.get("text") or "")
        if "<table" in html.lower():
            structured_rows = table_rows_from_html(html) or rows
    return _repair_table_header_continuations(structured_rows)


def _repair_table_header_continuations(rows: list[list[dict[str, Any]]]) -> list[list[dict[str, Any]]]:
    if len(rows) < 2 or not isinstance(rows[0], list) or not isinstance(rows[1], list):
        return rows
    repaired = [[dict(cell) if isinstance(cell, dict) else cell for cell in row] for row in rows]
    for column_index in range(1, min(len(repaired[0]), len(repaired[1]))):
        header_cell = repaired[0][column_index]
        first_value_cell = repaired[1][column_index]
        if not isinstance(header_cell, dict) or not isinstance(first_value_cell, dict):
            continue
        header_text = _clean_asset_text(str(header_cell.get("text") or ""))
        first_value = _clean_asset_text(str(first_value_cell.get("text") or ""))
        if not re.search(r"(?:\+|&|/)\s*$", header_text):
            continue
        continuation = re.match(r"^([^\d]*[A-Za-z][^\d]*?)\s+([-+]?(?:\d|\.\d).*)$", first_value)
        if not continuation:
            continue
        header_cell["text"] = f"{header_text} {continuation.group(1).strip()}"
        first_value_cell["text"] = continuation.group(2).strip()
    return repaired


def _compose_asset_display_only_answer(request: QueryRequest) -> str:
    if re.search(r"[\u4e00-\u9fff]", request.question or ""):
        return "已找到匹配的图片来源，但上游解析结果未提供可用于回答的图片说明、OCR 文本或视觉摘要。[1]"
    return (
        "A matching image source was found, but the upstream parse did not provide "
        "a caption, OCR text, or visual summary that can support an answer. [1]"
    )


def _asset_citation_text(asset: dict) -> str:
    parts = []
    caption = _clean_asset_text(str(asset.get("caption") or ""))
    if caption:
        parts.append(caption)
    ocr_text = _clean_asset_text(str(asset.get("ocr_text") or ""))
    if ocr_text and ocr_text not in parts:
        parts.append(ocr_text)
    visual_summary = _asset_visual_summary(asset)
    if visual_summary and visual_summary not in parts:
        parts.append(visual_summary)
    table_text = _asset_table_text(asset)
    if table_text:
        parts.append(table_text)
    return "\n".join(parts).strip()


def _asset_visual_summary(asset: dict) -> str:
    raw = asset.get("raw") if isinstance(asset.get("raw"), dict) else {}
    return _clean_asset_text(
        str(
            asset.get("visual_summary")
            or raw.get("visual_summary")
            or raw.get("vlm_summary")
            or raw.get("image_summary")
            or ""
        )
    )


def _asset_table_text(asset: dict) -> str:
    table = asset.get("table") if isinstance(asset.get("table"), dict) else {}
    rows = table.get("rows")
    if not isinstance(rows, list):
        return ""
    rendered_rows: list[str] = []
    for row in rows[:6]:
        if not isinstance(row, list):
            continue
        cells = [
            _clean_asset_text(str(cell.get("text") or ""))
            for cell in row
            if isinstance(cell, dict) and str(cell.get("text") or "").strip()
        ]
        if cells:
            rendered_rows.append(" | ".join(cells[:8]))
    return "\n".join(rendered_rows)


def _clean_asset_text(text: str) -> str:
    cleaned = re.sub(r"<[^>]+>", "", text or "")
    cleaned = unescape(cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _limited_evidence_citations(
    request: QueryRequest,
    citations: list[dict],
    answer: str = "",
) -> list[dict]:
    limit = max(1, min(int(request.top_k or 8), 20))
    deduped = _dedupe_citations(list(citations))
    return _prefer_query_evidence(request, deduped, answer)[:limit]


def _prefer_query_evidence(request: QueryRequest, citations: list[dict], answer: str = "") -> list[dict]:
    preferred = _prefer_research_question_evidence(request, _prefer_resume_work_evidence(request, citations))
    preferred = _prefer_asset_query_evidence(request, preferred, answer)
    return _prefer_table_evidence(request, preferred, answer)


def _prefer_asset_query_evidence(
    request: QueryRequest,
    citations: list[dict],
    answer: str,
) -> list[dict]:
    targets = _asset_query_targets(request.question)
    if not any((targets.get("labels"), targets.get("types"), targets.get("visual_kinds"))):
        return citations

    scored: list[tuple[int, int, dict]] = []
    for index, citation in enumerate(citations):
        asset_id = str(citation.get("asset_id") or "").lower()
        snippet = str(citation.get("snippet") or "")
        searchable = f"{asset_id}\n{snippet}".lower()
        if not asset_id and "[image type]" not in searchable and "<table" not in searchable:
            continue

        direct_asset_score = 0
        if str(citation.get("source_type") or "") == "asset" or str(citation.get("chunk_id") or "").startswith("asset:"):
            try:
                direct_asset_score = int(float(citation.get("score") or 0) * 1_000_000)
            except (TypeError, ValueError):
                direct_asset_score = 0
        score = direct_asset_score + (_answer_citation_score(answer, citation) * 1000)
        visual_kinds = set(targets.get("visual_kinds") or set())
        if "flowchart" in visual_kinds:
            flowchart_score = _asset_flowchart_signal_score(searchable)
            if flowchart_score <= 0:
                continue
            score += flowchart_score

        labels = list(targets.get("labels") or [])
        if labels:
            normalized = re.sub(r"[\s_.:-]+", "", searchable)
            matched = False
            for label_type, label_value in labels:
                if label_type == "figure" and (
                    f"figure{label_value}" in normalized or f"fig{label_value}" in normalized
                ):
                    matched = True
                if label_type == "table" and f"table{label_value}" in normalized:
                    matched = True
            if not matched:
                continue
            score += 1000

        target_types = set(targets.get("types") or set())
        if "table" in target_types:
            if "table" not in asset_id and "<table" not in searchable and "[table" not in searchable:
                continue
            score += 100
        if {"image", "drawing"} & target_types:
            if not any(marker in asset_id for marker in ("image", "drawing", "chart", "im-")) and "[image type]" not in searchable:
                continue
            score += 100
        scored.append((score, index, citation))

    if not scored:
        return citations
    scored.sort(key=lambda item: (-item[0], item[1]))
    ranked = [citation for _, _, citation in scored]
    return ranked[:1] if _is_single_asset_query_target(request) else ranked


def _is_single_asset_query_target(request: QueryRequest) -> bool:
    targets = _asset_query_targets(request.question)
    if targets.get("labels") or targets.get("ordinals"):
        return True
    text = request.question or ""
    if re.search(
        r"(?:\u8fd9|\u8be5|\u54ea|\u7b2c[\u4e00\u4e8c\u4e09])\s*(?:\u5f20|\u4e2a)?\s*(?:\u6d41\u7a0b\u56fe|\u56fe|\u8868)",
        text,
    ):
        return True
    return bool(
        re.search(
            r"\b(?:this|that|which|first|second|third)\s+(?:flowchart|figure|fig\.?|image|drawing|table)\b",
            text,
            flags=re.IGNORECASE,
        )
    )


def _prefer_resume_work_evidence(request: QueryRequest, citations: list[dict]) -> list[dict]:
    if not _is_recent_resume_experience_question(request.question):
        return citations
    preferred = [
        citation
        for citation in citations
        if not _is_resume_background_citation(citation)
    ]
    return preferred or citations


def _is_resume_background_citation(citation: dict) -> bool:
    snippet = str(citation.get("snippet") or "").lstrip()
    background_prefixes = (
        "## \u81ea\u6211\u8bc4\u4ef7",
        "## \u76f8\u5173\u6280\u80fd",
        "## \u6559\u80b2\u7ecf\u5386",
        "## \u8521\u5cf0",
    )
    return any(snippet.startswith(prefix) for prefix in background_prefixes)


def _prefer_research_question_evidence(request: QueryRequest, citations: list[dict]) -> list[dict]:
    if not _looks_like_research_question_query(request.question):
        return citations
    preferred = [
        citation
        for citation in citations
        if not _is_research_metadata_citation(citation)
    ]
    return preferred or citations


def _is_research_metadata_citation(citation: dict) -> bool:
    snippet = str(citation.get("snippet") or "").strip().lower()
    metadata_prefixes = (
        "# references",
        "## references",
        "references\n",
        "author contributions",
        "conflict of interest",
        "conflicts of interest",
        "funding/support",
        "role of the funder",
        "additional contributions",
        "accepted for publication",
        "published online",
        "corresponding author",
        "group information",
        "study concept and design:",
        "acquisition, analysis, or interpretation of data:",
        "drafting of the manuscript:",
        "critical revision of the manuscript",
        "<table",
    )
    return any(snippet.startswith(prefix) for prefix in metadata_prefixes)


def _prefer_table_evidence(request: QueryRequest, citations: list[dict], answer: str) -> list[dict]:
    table_mentions = _target_table_mentions(f"{request.question}\n{answer}")
    if not table_mentions:
        return citations
    scored = [
        (_table_evidence_score(request, answer, table_mentions, citation), index, citation)
        for index, citation in enumerate(citations)
    ]
    preferred = [item for item in scored if item[0] > 0]
    if not preferred:
        return citations
    preferred.sort(key=lambda item: (-item[0], item[1]))
    return [citation for _, _, citation in preferred]


def _target_table_mentions(text: str) -> set[str]:
    mentions = {
        match.group(0).lower().replace(" ", "")
        for match in re.finditer(r"\bTable\s+\d+[A-Za-z]?\b", text or "", flags=re.IGNORECASE)
    }
    mentions.update(
        f"table{match.group(1).lower()}"
        for match in re.finditer(r"\btable[_-]?(\d+[A-Za-z]?)\b", text or "", flags=re.IGNORECASE)
    )
    return mentions


def _table_evidence_score(
    request: QueryRequest,
    answer: str,
    table_mentions: set[str],
    citation: dict,
) -> int:
    snippet = str(citation.get("snippet") or "")
    normalized_snippet = snippet.lower().replace(" ", "")
    snippet_table_mentions = _target_table_mentions(snippet)
    asset_table_mentions = _citation_table_asset_mentions(citation)
    score = 0
    if "<table" in snippet.lower():
        score += 180
    if table_mentions & asset_table_mentions:
        score += 260
    elif asset_table_mentions:
        score -= 260
    if table_mentions & snippet_table_mentions:
        score += 70
    if snippet_table_mentions and not (table_mentions & snippet_table_mentions):
        score -= 90
    if snippet.lstrip().lower().startswith("<sup") and "<table" not in snippet.lower():
        score -= 60
    if "abbreviations:" in snippet[:160].lower() and "<table" not in snippet.lower():
        score -= 40
    for mention in table_mentions:
        if mention in normalized_snippet:
            score += 20
    for token in _table_query_match_tokens(f"{request.question}\n{answer}"):
        if token in snippet.lower():
            score += 6
    return score


def _citation_table_asset_mentions(citation: dict) -> set[str]:
    text_parts: list[str] = []
    for value in citation.get("asset_captions") or []:
        text_parts.append(str(value))
    for value in citation.get("asset_ids") or []:
        text_parts.append(str(value))
    if citation.get("asset_id"):
        text_parts.append(str(citation.get("asset_id")))
    for asset in citation.get("_lightrag_asset_items") or []:
        if not isinstance(asset, dict):
            continue
        if str(asset.get("asset_type") or "").lower() not in {"", "table"}:
            continue
        for key in ("id", "caption", "title", "label"):
            text_parts.append(str(asset.get(key) or ""))
    return _target_table_mentions("\n".join(text_parts))


def _table_query_match_tokens(text: str) -> set[str]:
    tokens = {
        token.lower()
        for token in re.findall(r"[A-Za-z][A-Za-z0-9_-]{2,}|-?\d+(?:\.\d+)?|<\.\d+", text or "")
    }
    stopwords = {
        "the",
        "and",
        "for",
        "with",
        "what",
        "does",
        "report",
        "including",
        "group",
        "groups",
        "table",
    }
    return {token for token in tokens if token not in stopwords}


def _is_multi_source_query(question: str) -> bool:
    text = question or ""
    if any(
        marker in text
        for marker in (
            "\u5206\u522b",
            "\u5404\u81ea",
            "\u4e24\u7bc7",
            "\u4e24\u9879",
            "\u591a\u7bc7",
            "\u591a\u9879",
            "\u6bcf\u7bc7",
            "\u5404\u7bc7",
        )
    ):
        return True
    return bool(
        re.search(
            r"\b(?:both|each|two|multiple)\s+(?:papers?|studies|documents?|sources?)\b",
            text,
            flags=re.IGNORECASE,
        )
    )


def _answer_evidence_citations(
    request: QueryRequest,
    raw_answer: str,
    display_answer: str,
    citations: list[dict],
) -> list[dict]:
    deduped = _dedupe_citations(list(citations))
    candidates = deduped
    referenced_ids = _answer_reference_ids(raw_answer)
    if referenced_ids and not _is_multi_source_query(request.question):
        candidates = [
            citation
            for citation in candidates
            if str(citation.get("reference_id") or "").strip() in referenced_ids
        ]
        if not candidates:
            return []
    if _is_single_asset_query_target(request):
        preferred_assets = _prefer_asset_query_evidence(request, candidates, display_answer or raw_answer)
        direct_assets = [
            citation
            for citation in preferred_assets
            if str(citation.get("source_type") or "") == "asset"
            or str(citation.get("chunk_id") or "").startswith("asset:")
        ]
        if direct_assets:
            return direct_assets[:1]
    candidates = _prefer_table_evidence(request, candidates, display_answer or raw_answer)
    limit = max(1, min(int(request.top_k or 8), 20))
    if _target_table_mentions(f"{request.question}\n{display_answer or raw_answer}"):
        return candidates[:limit]

    scored = [
        (_answer_citation_score(display_answer, citation), index, citation)
        for index, citation in enumerate(candidates)
    ]
    scored.sort(key=lambda item: (-item[0], item[1]))
    content_scored = [item for item in scored if not _is_low_value_structural_citation(item[2])]
    balance_pool = content_scored or scored
    reference_groups: dict[str, list[tuple[int, int, dict]]] = {}
    for item in balance_pool:
        reference_id = str(item[2].get("reference_id") or "").strip()
        if reference_id:
            reference_groups.setdefault(reference_id, []).append(item)
    if _is_multi_source_query(request.question) and len(reference_groups) >= 2:
        reference_order = sorted(
            reference_groups,
            key=lambda value: (0, int(value)) if value.isdigit() else (1, value),
        )
        selected = [reference_groups[reference_id][0] for reference_id in reference_order[:limit]]
        selected_indexes = {item[1] for item in selected}
        selected.extend(
            item
            for item in balance_pool
            if item[1] not in selected_indexes
        )
        selected.sort(key=lambda item: (-item[0], item[1]))
        return [citation for _, _, citation in selected[:limit]]

    positive_scores = [score for score, _, _ in scored if score > 0]
    if positive_scores:
        threshold = max(1, max(positive_scores) // 3)
        scored = [item for item in scored if item[0] >= threshold]
    scored.sort(key=lambda item: (-item[0], item[1]))
    content_scored = [item for item in scored if not _is_low_value_structural_citation(item[2])]
    if content_scored:
        scored = content_scored
    return [citation for _, _, citation in scored[:limit]]


def _answer_reference_ids(answer: str) -> set[str]:
    return set(_ordered_answer_reference_ids(answer))


def _ordered_answer_reference_ids(answer: str) -> list[str]:
    reference_ids: list[str] = []
    answer_body = _strip_lightrag_references(answer)
    for match in re.finditer(r"\[\[(\d+)\]\]|\[\^?(\d+)\]", answer_body or ""):
        reference_id = match.group(1) or match.group(2)
        if reference_id not in reference_ids:
            reference_ids.append(reference_id)
    return reference_ids


def _preserve_raw_lightrag_answer(raw: dict, answer: str) -> None:
    raw_answer = raw.get("answer")
    if isinstance(raw_answer, dict):
        raw_answer.setdefault("response", answer)
        return
    raw["answer"] = {"response": answer}


def _product_lightrag_answer(answer: str, citations: list[dict]) -> str:
    display_answer = _answer_without_internal_source_labels(_strip_lightrag_references(answer))
    return _display_lightrag_chunk_text(_rewrite_answer_references(display_answer, citations))


def _answer_without_internal_source_labels(answer: str) -> str:
    lines: list[str] = []
    for line in (answer or "").splitlines():
        if re.match(
            r"^\s*(?:\*\*)?(?:来源文档|source document)(?:\*\*)?\s*[:：]",
            line,
            flags=re.IGNORECASE,
        ):
            continue
        line = re.sub(
            r"`?\[?doc-[a-z0-9._-]+\.(?:pdf|docx?|xlsx?|pptx?)\]?`?",
            "来源文档",
            line,
            flags=re.IGNORECASE,
        )
        line = re.sub(r"[（(]?\s*(?:引用\s*ID|Ref)\s*\d+\s*[）)]?", "", line, flags=re.IGNORECASE)
        line = re.sub(r"[ \t]+([。！？；，,.!?;:])", r"\1", line)
        lines.append(line)
    return "\n".join(lines).strip()


def _rewrite_answer_references(answer: str, citations: list[dict]) -> str:
    if not answer:
        return answer

    reference_to_evidence: dict[str, str] = {}
    for index, citation in enumerate(citations):
        evidence_id = f"E{index + 1}"
        reference_id = citation.get("reference_id")
        if reference_id is not None and str(reference_id).strip():
            reference_to_evidence.setdefault(str(reference_id).strip(), evidence_id)
    for index, citation in enumerate(citations):
        reference_id = citation.get("reference_id")
        if reference_id is None or not str(reference_id).strip():
            reference_to_evidence.setdefault(str(index + 1), f"E{index + 1}")

    def evidence_marker_for(reference_id: str) -> str:
        evidence_id = reference_to_evidence.get(reference_id)
        return f"[{evidence_id}]" if evidence_id else ""

    def replace_reference_group(match: re.Match[str]) -> str:
        markers: list[str] = []
        for reference_id in re.findall(r"\d+", match.group(1)):
            marker = evidence_marker_for(reference_id)
            if marker and marker not in markers:
                markers.append(marker)
        return " ".join(markers)

    def replace_reference(match: re.Match[str]) -> str:
        reference_id = next((group for group in match.groups() if group), "")
        return evidence_marker_for(reference_id)

    rewritten = re.sub(r"\[\[([0-9,\s\[\]\^]+)\]", replace_reference_group, answer)
    rewritten = re.sub(r"\[\^(\d+)\]|\[(\d+)\]", replace_reference, rewritten)
    rewritten = re.sub(
        r"(?:\s*\[E\d+\]){2,}",
        lambda match: (" " if match.group(0)[:1].isspace() else "")
        + " ".join(
            f"[E{index}]"
            for index in sorted(
                {int(value) for value in re.findall(r"\[E(\d+)\]", match.group(0))}
            )
        ),
        rewritten,
        flags=re.IGNORECASE,
    )
    rewritten = re.sub(r"\[\s*(?:,\s*)+\]", "", rewritten)
    rewritten = re.sub(r"[ \t]+([。！？；，,.!?;:])", r"\1", rewritten)
    return rewritten.strip()


def _answer_has_evidence_marker(answer: str, citations: list[dict]) -> bool:
    available = {f"E{index + 1}" for index, _ in enumerate(citations)}
    return any(
        match.group(1).upper() in available
        for match in re.finditer(r"\[(E\d+)\]", answer or "", flags=re.IGNORECASE)
    )


def _bind_unreferenced_answer_evidence(
    answer: str,
    citations: list[dict],
) -> tuple[str, list[dict]]:
    segments = _answer_binding_segments(answer)
    matches: list[tuple[int, int, str, dict]] = []
    for citation_index, citation in enumerate(citations):
        scored = [(_answer_citation_score(segment, citation), segment) for segment in segments]
        scored = [item for item in scored if item[0] >= 4]
        if not scored:
            continue
        scored.sort(key=lambda item: (-item[0], answer.find(item[1])))
        segment = scored[0][1]
        matches.append((answer.find(segment), citation_index, segment, citation))
    if not matches:
        return answer, citations

    matches.sort(key=lambda item: (item[0], item[1]))
    assignments: dict[str, list[str]] = {}
    kept_citations: list[dict] = []
    for _, _, segment, citation in matches:
        kept_citations.append(citation)
        assignments.setdefault(segment, []).append(f"E{len(kept_citations)}")

    bound_answer = answer
    for segment in sorted(assignments, key=answer.find, reverse=True):
        replacement = _answer_segment_with_evidence_markers(segment, assignments[segment])
        position = bound_answer.rfind(segment, 0, answer.find(segment) + len(segment) + 1)
        if position < 0:
            continue
        bound_answer = bound_answer[:position] + replacement + bound_answer[position + len(segment) :]
    return bound_answer, kept_citations


def _bind_partial_answer_evidence(answer: str, citations: list[dict]) -> str:
    bound_lines: list[str] = []
    active_reference_ids: set[str] | None = None
    require_reference_coverage = False
    reference_order = sorted(
        {
            str(citation.get("reference_id") or "").strip()
            for citation in citations
            if str(citation.get("reference_id") or "").strip()
        },
        key=lambda value: (0, int(value)) if value.isdigit() else (1, value),
    )
    for line in (answer or "").splitlines():
        normalized_line = _move_evidence_markers_to_line_end(line)
        if not normalized_line.strip():
            bound_lines.append(normalized_line)
            continue
        marker_indexes = [
            int(match.group(1)) - 1
            for match in re.finditer(r"\[E(\d+)\]", normalized_line, flags=re.IGNORECASE)
            if 0 < int(match.group(1)) <= len(citations)
        ]
        stripped_line = normalized_line.strip()
        is_markdown_heading = bool(re.match(r"^#{1,6}\s+", stripped_line))
        is_bold_heading = stripped_line.startswith("**") and len(stripped_line) <= 160
        is_cross_reference_summary = is_markdown_heading and bool(
            re.search(
                r"(?:总结|汇总).*(?:对比|比较)|(?:对比|比较).*(?:总结|汇总)|\b(?:summary|comparison)\b",
                stripped_line,
                flags=re.IGNORECASE,
            )
        )
        is_reference_anchor = bool(marker_indexes) and len(stripped_line) <= 240 and bool(
            re.search(
                r"参考(?:文档|文献|资料)|\breference(?:\s+(?:document|source))?\b",
                stripped_line,
                flags=re.IGNORECASE,
            )
        )
        numbered_source_section = re.match(
            r"^#{1,6}\s*(?:(\d+)[.)、:]?|第([一二三四五六七八九十])(?:篇|项|个)?)"
            r"\s*.*(?:study|research|paper|article|document|source|研究|论文|文档|资料)",
            stripped_line,
            flags=re.IGNORECASE,
        )
        if is_markdown_heading or is_bold_heading or is_reference_anchor:
            heading_references = {
                str(citations[index].get("reference_id") or "").strip()
                for index in marker_indexes
                if str(citations[index].get("reference_id") or "").strip()
            }
            if is_cross_reference_summary and len(reference_order) >= 2:
                active_reference_ids = set(reference_order)
                require_reference_coverage = True
            elif heading_references:
                active_reference_ids = heading_references
                require_reference_coverage = False
            elif numbered_source_section:
                section_number = numbered_source_section.group(1)
                if not section_number:
                    section_number = str("一二三四五六七八九十".index(numbered_source_section.group(2)) + 1)
                section_index = int(section_number) - 1
                active_reference_ids = (
                    {reference_order[section_index]}
                    if 0 <= section_index < len(reference_order)
                    else None
                )
                require_reference_coverage = False
            elif is_markdown_heading:
                active_reference_ids = None
                require_reference_coverage = False
        if re.match(r"^\s*#{1,6}\s+", normalized_line):
            bound_lines.append(re.sub(r"\s*\[E\d+\]", "", normalized_line, flags=re.IGNORECASE).rstrip())
            continue
        scored = [
            (_answer_citation_score(normalized_line, citation), index)
            for index, citation in enumerate(citations)
        ]
        if active_reference_ids:
            scoped_scores = [
                (score, index)
                for score, index in scored
                if str(citations[index].get("reference_id") or "").strip() in active_reference_ids
            ]
            if scoped_scores:
                scored = scoped_scores
        coverage_indexes: list[int] = []
        if require_reference_coverage and active_reference_ids:
            for reference_id in reference_order:
                reference_scores = [
                    (score, index)
                    for score, index in scored
                    if str(citations[index].get("reference_id") or "").strip() == reference_id
                ]
                if reference_scores:
                    reference_score, reference_index = max(reference_scores, key=lambda item: (item[0], -item[1]))
                    if reference_score >= 8:
                        coverage_indexes.append(reference_index)
        best = max((score for score, _ in scored), default=0)
        existing_indexes = marker_indexes
        if existing_indexes:
            if best < 8:
                if active_reference_ids:
                    scoped_existing = [
                        index
                        for index in existing_indexes
                        if str(citations[index].get("reference_id") or "").strip() in active_reference_ids
                    ]
                    if set(scoped_existing) != set(existing_indexes):
                        clean_line = re.sub(r"\s*\[E\d+\]\s*", " ", normalized_line, flags=re.IGNORECASE)
                        clean_line = re.sub(r"[ \t]+([。！？；，,.!?;:])", r"\1", clean_line)
                        clean_line = re.sub(r"[ \t]{2,}", " ", clean_line).strip()
                        if scoped_existing:
                            bound_lines.append(
                                _answer_segment_with_evidence_markers(
                                    clean_line,
                                    [f"E{index + 1}" for index in scoped_existing[:2]],
                                )
                            )
                        else:
                            bound_lines.append(clean_line)
                        continue
                bound_lines.append(normalized_line)
                continue
            if len(coverage_indexes) >= 2:
                supported_indexes = coverage_indexes
            else:
                threshold = max(8, best // 2)
                supported_indexes = [
                    index
                    for score, index in sorted(scored, key=lambda item: (-item[0], item[1]))
                    if score >= threshold
                ][:2]
            if set(existing_indexes) == set(supported_indexes):
                bound_lines.append(normalized_line)
                continue
            normalized_line = re.sub(r"\s*\[E\d+\]\s*", " ", normalized_line, flags=re.IGNORECASE)
            normalized_line = re.sub(r"[ \t]+([。！？；，,.!?;:])", r"\1", normalized_line)
            normalized_line = re.sub(r"[ \t]{2,}", " ", normalized_line).strip()
            bound_lines.append(
                _answer_segment_with_evidence_markers(
                    normalized_line,
                    [f"E{index + 1}" for index in supported_indexes],
                )
            )
            continue
        if best < 8:
            bound_lines.append(normalized_line)
            continue
        evidence_ids = (
            [f"E{index + 1}" for index in coverage_indexes]
            if len(coverage_indexes) >= 2
            else [f"E{index + 1}" for score, index in scored if score == best][:2]
        )
        bound_lines.append(_answer_segment_with_evidence_markers(normalized_line, evidence_ids))
    return "\n".join(bound_lines)


def _prune_unreferenced_evidence(answer: str, citations: list[dict]) -> tuple[str, list[dict]]:
    used_indexes: list[int] = []
    for match in re.finditer(r"\[E(\d+)\]", answer or "", flags=re.IGNORECASE):
        index = int(match.group(1)) - 1
        if 0 <= index < len(citations) and index not in used_indexes:
            used_indexes.append(index)
    if not used_indexes:
        return answer, citations
    evidence_map = {
        f"E{old_index + 1}": f"E{new_index + 1}"
        for new_index, old_index in enumerate(used_indexes)
    }

    def replace_marker(match: re.Match[str]) -> str:
        return f"[{evidence_map.get(match.group(1).upper(), match.group(1).upper())}]"

    return (
        re.sub(r"\[(E\d+)\]", replace_marker, answer or "", flags=re.IGNORECASE),
        [citations[index] for index in used_indexes],
    )


def _move_evidence_markers_to_line_end(line: str) -> str:
    evidence_ids: list[str] = []
    marker_matches = list(re.finditer(r"\[(E\d+)\]", line or "", flags=re.IGNORECASE))
    for match in marker_matches:
        evidence_id = match.group(1).upper()
        if evidence_id not in evidence_ids:
            evidence_ids.append(evidence_id)
    if not evidence_ids:
        return line
    first_marker = marker_matches[0]
    last_marker = marker_matches[-1]
    suffix = line[last_marker.end() :].strip()
    if not suffix or not re.search(
        r"(?:\bvs\.?|\bversus|\bcompared\s+with|相比|对比)\s*$",
        line[: first_marker.start()].rstrip(),
        flags=re.IGNORECASE,
    ):
        return line
    clean = re.sub(r"\s*\[E\d+\]\s*", " ", line, flags=re.IGNORECASE)
    clean = re.sub(r"\bvs\s+\.", "vs.", clean, flags=re.IGNORECASE)
    clean = re.sub(r"\s+([,，;；])", r"\1", clean)
    clean = re.sub(r"[ \t]{2,}", " ", clean).strip()
    return _answer_segment_with_evidence_markers(clean, evidence_ids)


def _answer_binding_segments(answer: str) -> list[str]:
    segments: list[str] = []
    for line in (answer or "").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        parts = re.split(r"(?<=[.!?\u3002\uff01\uff1f])\s+", stripped)
        segments.extend(part for part in parts if part.strip())
    return segments


def _answer_segment_with_evidence_markers(segment: str, evidence_ids: list[str]) -> str:
    markers = " ".join(f"[{evidence_id}]" for evidence_id in evidence_ids)
    trailing = re.search(r"([.!?\u3002\uff01\uff1f\uff1b;])$", segment)
    if trailing:
        return f"{segment[:-1].rstrip()} {markers}{trailing.group(1)}"
    return f"{segment.rstrip()} {markers}"


def _answer_has_unmapped_numeric_references(answer: str) -> bool:
    return any(
        not match.group(0).startswith("[E")
        for match in re.finditer(r"\[(?:\^?\d+|E\d+)\]", answer or "", flags=re.IGNORECASE)
    )


def _answer_declines_available_evidence(answer: str) -> bool:
    normalized = (answer or "").lower()
    decline_patterns = [
        "not certain",
        "does not contain",
        "do not contain",
        "does not describe",
        "do not describe",
        "does not mention",
        "do not mention",
        "no mention",
        "no explicit description",
        "no explicit text description",
        "no specific",
        "no specific information",
        "no information",
        "not enough information",
        "do not have enough information",
        "not described",
        "not specify",
        "not found",
        "appears to be corrupted",
        "does not form a coherent question",
        "how can i help",
        "can i help",
        "无法确定",
        "无法回答",
        "无法说明",
        "没有找到",
        "未找到",
        "不包含",
        "没有包含",
        "没有提供",
        "未提供",
        "缺乏具体",
        "没有相关",
        "请问有什么",
        "我可以帮",
    ]
    return any(pattern in normalized for pattern in decline_patterns)


def _append_primary_evidence_marker(answer: str) -> str:
    text = (answer or "").rstrip()
    if not text:
        return "[E1]"
    return f"{text} [E1]"


def _answer_evidence_ids(answer: str, citations: list[dict]) -> list[str]:
    available_in_order = [
        str(citation.get("evidence_id") or f"E{index + 1}").upper()
        for index, citation in enumerate(citations)
    ]
    available = set(available_in_order)
    evidence_ids: list[str] = []
    for match in re.finditer(r"\[(E\d+)\]", answer or "", flags=re.IGNORECASE):
        evidence_id = match.group(1).upper()
        if evidence_id in available and evidence_id not in evidence_ids:
            evidence_ids.append(evidence_id)
    if evidence_ids:
        return evidence_ids
    return available_in_order


def _strip_lightrag_references(answer: str) -> str:
    text = answer or ""
    text = re.sub(r"\n\s*#{1,6}\s*References\b[\s\S]*$", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\n\s*References\s*\n[\s\S]*$", "", text, flags=re.IGNORECASE)
    return text.strip()


def _answer_citation_score(answer: str, citation: dict) -> int:
    answer_text = _normalized_answer_score_text(answer or "")
    snippet = _normalized_answer_score_text(str(citation.get("snippet") or ""))
    score = 0
    for number in _answer_score_numbers(answer_text):
        if number in _answer_score_numbers(snippet):
            score += 8
    for token in _answer_score_terms(answer_text):
        if token and token in snippet:
            score += _answer_score_term_weight(token)
    raw_answer_text = answer or ""
    for line in str(citation.get("snippet") or "").splitlines()[:6]:
        clean = line.strip()
        if len(clean) >= 4 and clean in raw_answer_text:
            score += 4
    return score


def _normalized_answer_score_text(text: str) -> str:
    normalized = re.sub(r"\[\[\d+\]\]|\[\^?\d+\]|\[E\d+\]", " ", text or "", flags=re.IGNORECASE)
    normalized = re.sub(r"\bdoc-[a-z0-9._-]+\b", " ", normalized, flags=re.IGNORECASE)
    normalized = re.sub(r"(?m)^\s*\d+[.)]\s*", " ", normalized)
    return (
        normalized
        .replace("−", "-")
        .replace("–", "-")
        .replace("—", "-")
        .lower()
    )


def _answer_score_numbers(text: str) -> set[str]:
    return set(re.findall(r"-?(?:\d+(?:\.\d+)?|\.\d+)", text or ""))


def _answer_score_terms(text: str) -> set[str]:
    stopwords = {
        "the",
        "and",
        "for",
        "with",
        "both",
        "group",
        "groups",
        "combination",
        "ranibizumab",
        "mean",
        "letter",
        "letters",
        "score",
        "scores",
        "visual",
        "acuity",
        "treatment",
        "adjusted",
        "difference",
        "outcomes",
    }
    terms = {
        token
        for token in re.findall(r"[a-z][a-z0-9_-]{3,}", text or "")
        if token not in stopwords
    }
    terms.update(_cjk_score_terms(text or ""))
    return terms


def _answer_score_term_weight(token: str) -> int:
    if re.search(r"[\u4e00-\u9fff]", token or ""):
        if len(token) >= 4:
            return 3
        if len(token) == 3:
            return 2
    return 1


def _cjk_score_terms(text: str) -> set[str]:
    stopwords = {
        "根据",
        "提供",
        "资料",
        "主要",
        "包括",
        "以下",
        "核心",
        "能力",
        "项目",
        "工作",
        "内容",
        "负责",
        "管理",
        "系统",
        "公司",
        "产品",
        "进行",
        "实现",
        "支持",
        "服务",
        "用户",
        "信息",
        "安全",
        "数据",
        "业务",
        "客户",
    }
    terms: set[str] = set()
    for segment in re.findall(r"[\u4e00-\u9fff]{2,}", text or ""):
        if 2 <= len(segment) <= 10 and segment not in stopwords:
            terms.add(segment)
        for size in (6, 5, 4, 3, 2):
            if len(segment) < size:
                continue
            for index in range(0, len(segment) - size + 1):
                term = segment[index : index + size]
                if term in stopwords:
                    continue
                terms.add(term)
                if len(terms) >= 240:
                    return terms
    return terms


def _is_low_value_structural_citation(citation: dict) -> bool:
    snippet = str(citation.get("snippet") or "").strip()
    if not snippet:
        return False
    first_line = snippet.splitlines()[0].strip()
    compact = re.sub(r"\s+", "", snippet).lower()
    first_compact = re.sub(r"\s+", "", first_line).lower()
    structural_prefixes = (
        "##目录",
        "#目录",
        "##版权声明",
        "##商标声明",
        "##产品声明",
        "##免责声明",
        "##支持与服务",
        "##1.支持与服务",
        "##关于",
        "##2.关于",
        "##tableofcontents",
        "#tableofcontents",
        "##copyright",
        "##trademark",
        "##disclaimer",
        "##support",
        "##about",
    )
    if any(first_compact.startswith(prefix) for prefix in structural_prefixes):
        return True
    if first_line.startswith("# ") and len(snippet) <= 220:
        cover_markers = ("简介", "股份有限公司", "有限公司", "copyright", "company")
        return any(marker in compact for marker in cover_markers)
    return False


def _attach_evidence_metadata(answer: str, citations: list[dict]) -> None:
    for index, citation in enumerate(citations):
        evidence_id = str(citation.get("evidence_id") or f"E{index + 1}")
        citation["evidence_id"] = evidence_id
        citation["answer_text"] = _answer_text_for_evidence(
            answer,
            evidence_id,
            _citation_reference_number(citation, index + 1),
            citation,
        )


def _citation_reference_number(citation: dict, fallback: int) -> int:
    try:
        return int(str(citation.get("reference_id") or "").strip())
    except (TypeError, ValueError):
        return fallback


def _answer_text_for_evidence(answer: str, evidence_id: str, reference_number: int, citation: dict | None = None) -> str:
    text = (answer or "").strip()
    if not text:
        return ""
    if re.search(r"\[E\d+\]", text, flags=re.IGNORECASE):
        markers = {f"[{evidence_id}]"}
    else:
        markers = {
            f"[{reference_number}]",
            f"[^{reference_number}]",
            f"[[{reference_number}]]",
        }
    marker_matches = list(
        re.finditer(r"\[\[\d+\]\]|\[\^?\d+\]|\[E\d+\]", text, flags=re.IGNORECASE)
    )
    matched_segments: list[str] = []
    for index, match in enumerate(marker_matches):
        if match.group(0) not in markers:
            continue
        group_start_index = index
        while group_start_index > 0:
            previous = marker_matches[group_start_index - 1]
            current = marker_matches[group_start_index]
            if _citation_marker_separator_has_content(text[previous.end() : current.start()]):
                break
            group_start_index -= 1
        group_end_index = index
        while group_end_index + 1 < len(marker_matches):
            current = marker_matches[group_end_index]
            following = marker_matches[group_end_index + 1]
            if _citation_marker_separator_has_content(text[current.end() : following.start()]):
                break
            group_end_index += 1
        previous_marker_end = marker_matches[group_start_index - 1].end() if group_start_index > 0 else 0
        line_start = text.rfind("\n", 0, marker_matches[group_start_index].start()) + 1
        start = max(previous_marker_end, line_start)
        segment = text[start : marker_matches[group_end_index].end()].strip()
        segment = segment.lstrip(" \t\r\n;；,，。:")
        if segment and not _answer_segment_is_marker_only(segment):
            if not citation or not (
                _answer_segment_is_generic_reference_intro(segment)
                or _answer_segment_is_section_heading(segment)
            ):
                if segment not in matched_segments:
                    matched_segments.append(segment)
    if matched_segments:
        return "\n".join(matched_segments)
    sentences = [
        segment.strip()
        for segment in re.split(r"(?<=[。！？!?])\s+|\n+", text)
        if segment.strip()
    ]
    for index, sentence in enumerate(sentences):
        if any(marker in sentence for marker in markers):
            if _answer_segment_is_marker_only(sentence):
                continue
            if citation and (
                _answer_sentence_has_generic_reference_intro(sentence, markers)
                or _answer_segment_is_section_heading(sentence)
            ):
                continue
            if sentence in markers and index > 0:
                return f"{sentences[index - 1]} {sentence}"
            return sentence
    if citation:
        supported = _supported_answer_segments(text, citation)
        if supported:
            return _answer_text_with_evidence_marker("\n".join(supported), evidence_id)
    return text


def _supported_answer_segments(answer: str, citation: dict, limit: int = 3) -> list[str]:
    scored = [
        (_answer_citation_score(segment, citation), index, segment)
        for index, segment in enumerate(_answer_binding_segments(answer))
    ]
    positive = [item for item in scored if item[0] >= 4]
    if not positive:
        return []
    best = max(score for score, _, _ in positive)
    threshold = max(4, best // 2)
    return [
        segment
        for score, _, segment in positive
        if score >= threshold
    ][:limit]


def _answer_segment_is_marker_only(segment: str) -> bool:
    clean = re.sub(r"\[\[\d+\]\]|\[\^?\d+\]|\[E\d+\]", "", segment or "", flags=re.IGNORECASE)
    clean = re.sub(r"\breferences?\b|\bsources?\b", "", clean, flags=re.IGNORECASE)
    clean = clean.replace("证据来源", "").replace("来源", "")
    return not clean.strip(" \t\r\n-_*:：;；,，.。、")


def _answer_segment_is_generic_reference_intro(segment: str) -> bool:
    clean = re.sub(r"\[\[\d+\]\]|\[\^?\d+\]|\[E\d+\]", "", segment or "", flags=re.IGNORECASE)
    clean = re.sub(r"[*_`#]", "", clean).strip(" \t\r\n-:：;；,，.。")
    return bool(
        re.fullmatch(r"(?:根据|按照)(?:提供的)?(?:文档|资料|上下文|原文)(?:中|里的|所示)?", clean)
        or re.fullmatch(
            r"(?:based on|according to) (?:the )?(?:provided )?(?:document|context|source|materials?)",
            clean,
            flags=re.IGNORECASE,
        )
    )


def _answer_segment_is_section_heading(segment: str) -> bool:
    clean = re.sub(r"\[\[\d+\]\]|\[\^?\d+\]|\[E\d+\]", "", segment or "", flags=re.IGNORECASE)
    clean = re.sub(r"[*_`]", "", clean).strip()
    if len(clean) > 60:
        return False
    return bool(re.match(r"^(?:#{1,6}\s*)?(?:\d+[.)、]\s*)?[^。！？!?]+$", clean)) and bool(
        re.match(r"^(?:#{1,6}\s+|\d+[.)、]\s+)", clean)
    )


def _answer_sentence_has_generic_reference_intro(sentence: str, markers: set[str]) -> bool:
    if _answer_segment_is_generic_reference_intro(sentence):
        return True
    for marker in markers:
        marker_index = sentence.find(marker)
        if marker_index >= 0 and _answer_segment_is_generic_reference_intro(
            sentence[: marker_index + len(marker)]
        ):
            return True
    return False


def _answer_text_with_evidence_marker(text: str, evidence_id: str) -> str:
    clean = (text or "").strip()
    if not clean:
        return ""
    if re.search(r"\[(?:E\d+|\^?\d+)\]|\[\[\d+\]\]", clean, flags=re.IGNORECASE):
        return clean
    trailing = re.search(r"([。！？.!?])$", clean)
    if trailing:
        return f"{clean[:-1]} [{evidence_id}]{trailing.group(1)}"
    return f"{clean} [{evidence_id}]"


def _citation_marker_separator_has_content(separator: str) -> bool:
    return bool(separator.strip(" \t\r\n,，、;；"))


def _lightrag_answer_sections(answer: str, citations: list[dict]) -> list[dict]:
    if not answer:
        return []
    evidence_ids = _answer_evidence_ids(answer, citations)
    return [{"id": "answer", "text": answer, "evidence_ids": evidence_ids}]


def _enrich_query_citations(
    settings: Settings,
    store: ProductStore,
    knowledge_base_id: str,
    citations: list,
) -> list[dict]:
    enriched_citations = []
    for citation in citations:
        citation_data = citation.model_dump() if hasattr(citation, "model_dump") else dict(citation)
        traceable_chunk = _traceable_chunk_for_citation(
            store,
            knowledge_base_id,
            citation_data,
        )
        if traceable_chunk:
            citation_data["_traceable_document_id"] = traceable_chunk["document_id"]
            citation_data["_traceable_chunk_id"] = traceable_chunk["id"]
            citation_data["source_block_ids"] = traceable_chunk["source_block_ids"]
            citation_data["page_idx"] = traceable_chunk.get("page_start")
            citation_data["source_type"] = traceable_chunk.get("source_type")
            document = store.get_document(knowledge_base_id, str(traceable_chunk["document_id"]))
            if document:
                citation_data["source_title"] = document.get("title") or citation_data.get("source_title")
            if traceable_chunk["asset_ids"]:
                citation_data["asset_id"] = traceable_chunk["asset_ids"][0]
                _attach_citation_asset_metadata(
                    citation_data,
                    store.list_document_assets_by_ids(
                        knowledge_base_id,
                        str(traceable_chunk["document_id"]),
                        traceable_chunk["asset_ids"],
                    ),
                )
                _normalize_citation_asset_reference(
                    store,
                    knowledge_base_id,
                    str(traceable_chunk["document_id"]),
                    citation_data,
                    str(traceable_chunk.get("text") or ""),
                    settings,
                )
        else:
            final_chunk_match = _lightrag_final_chunk_for_citation(
                settings,
                store,
                knowledge_base_id,
                citation_data,
                str(citation_data.get("document_id") or ""),
                str(citation_data.get("chunk_id") or ""),
            )
            if final_chunk_match is not None:
                final_document_id, final_chunk = final_chunk_match
                citation_data["_traceable_document_id"] = final_document_id
                citation_data["_traceable_chunk_id"] = final_chunk["id"]
                citation_data["source_block_ids"] = final_chunk["source_block_ids"]
                citation_data["page_idx"] = final_chunk.get("page_start")
                citation_data["source_type"] = final_chunk.get("source_type")
                document = store.get_document(knowledge_base_id, final_document_id)
                if document:
                    citation_data["source_title"] = document.get("title") or citation_data.get("source_title")
                _attach_citation_asset_metadata(citation_data, final_chunk.get("lightrag_asset_items") or [])
                _normalize_citation_asset_reference(
                    store,
                    knowledge_base_id,
                    final_document_id,
                    citation_data,
                    _chunk_raw_text(final_chunk),
                    settings,
                )
        enriched_citations.append(citation_data)
    return _dedupe_citations(enriched_citations)


def _attach_citation_asset_metadata(citation_data: dict, assets: list[dict]) -> None:
    asset_items = [dict(asset) for asset in assets if isinstance(asset, dict)]
    if not asset_items:
        return
    asset_ids = [str(asset.get("id") or "") for asset in asset_items if str(asset.get("id") or "").strip()]
    captions = [
        str(asset.get("caption") or "")
        for asset in asset_items
        if str(asset.get("caption") or "").strip()
    ]
    if asset_ids:
        if not citation_data.get("asset_id"):
            citation_data["asset_id"] = asset_ids[0]
        citation_data["asset_ids"] = asset_ids
    if captions:
        citation_data["asset_captions"] = captions
    citation_data["_lightrag_asset_items"] = asset_items


def _attach_public_citation_asset_types(
    citations: list[dict],
    answer: str,
    question: str,
) -> None:
    for citation in citations:
        if not _citation_allows_assets(citation, answer, question):
            continue
        asset_id = str(citation.get("asset_id") or "")
        asset_items = citation.get("_lightrag_asset_items") or []
        matched = [
            asset
            for asset in asset_items
            if isinstance(asset, dict) and (not asset_id or str(asset.get("id") or "") == asset_id)
        ]
        asset_types = {
            str(asset.get("asset_type") or "").lower()
            for asset in matched
            if str(asset.get("asset_type") or "").strip()
        }
        if asset_types == {"table"}:
            citation["asset_type"] = "table"
        elif asset_types and asset_types <= {"image", "drawing"}:
            citation["asset_type"] = "image"
        elif asset_types == {"equation"}:
            citation["asset_type"] = "equation"


def _public_citation_data(citations: list[dict]) -> list[dict]:
    internal_keys = {"_lightrag_asset_items", "_asset_item", "asset_ids", "asset_captions"}
    return [
        {key: value for key, value in citation.items() if key not in internal_keys}
        for citation in citations
    ]


def _final_evidence_citations(
    store: ProductStore,
    knowledge_base_id: str,
    request: QueryRequest,
    citations: list[dict],
) -> list[dict]:
    before_year = _resume_before_year(request.question)
    if before_year is not None:
        before_year_citations = _resume_before_year_citations(store, knowledge_base_id, before_year)
        if before_year_citations:
            limit = max(1, min(int(request.top_k or 8), 20))
            return _dedupe_citations(before_year_citations)[:limit]

    final_citations = list(citations)
    if _is_recent_resume_experience_question(request.question):
        final_citations = _resume_experience_citations(store, knowledge_base_id) + final_citations
    limit = max(1, min(int(request.top_k or 8), 20))
    return _dedupe_citations(final_citations)[:limit]


def _apply_temporal_evidence_guard(
    store: ProductStore,
    knowledge_base_id: str,
    request: QueryRequest,
    answer: str,
    citations: list[dict],
) -> tuple[str, list[dict], dict]:
    years = _question_years(request.question)
    if not years:
        return answer, citations, {"temporal_guard": "skipped_no_year"}

    citation_ranges = [
        range_item
        for citation in citations
        for range_item in _text_year_ranges(str(citation.get("snippet") or ""))
    ]
    if not citation_ranges:
        return answer, citations, {"temporal_guard": "skipped_no_citation_range"}
    if any(start <= year <= end for start, end in citation_ranges for year in years):
        return answer, citations, {"temporal_guard": "kept_existing"}

    replacements = _temporal_traceable_citations(store, knowledge_base_id, years)
    if not replacements:
        return answer, citations, {"temporal_guard": "no_temporal_match"}

    limit = max(1, min(int(request.top_k or 8), 20))
    replacements = _dedupe_citations(replacements)[:limit]
    return (
        _compose_temporal_guard_answer(years, replacements),
        replacements,
        {
            "temporal_guard": "replaced_out_of_range_evidence",
            "temporal_guard_years": sorted(years),
            "temporal_guard_evidence_count": len(replacements),
        },
    )


def _question_years(question: str) -> set[int]:
    return {int(match.group(0)) for match in re.finditer(r"(?:19|20)\d{2}", question or "")}


def _text_covers_any_question_year(text: str, years: set[int]) -> bool:
    if not text or not years:
        return False
    return any(start <= year <= end for start, end in _text_year_ranges(text) for year in years)


def _text_year_ranges(text: str) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    pattern = re.compile(
        r"((?:19|20)\d{2})(?:[./-]\d{1,2})?\s*(?:[-—–~至到]+)\s*"
        r"((?:(?:19|20)\d{2})(?:[./-]\d{1,2})?|至今|现在|present|current)",
        re.IGNORECASE,
    )
    for match in pattern.finditer(text or ""):
        start = int(match.group(1))
        end_text = match.group(2)
        end_match = re.match(r"(?:19|20)\d{2}", end_text or "")
        end = int(end_match.group(0)) if end_match else 9999
        if start <= end:
            ranges.append((start, end))
    return ranges


def _temporal_traceable_citations(
    store: ProductStore,
    knowledge_base_id: str,
    years: set[int],
) -> list[dict]:
    citations: list[dict] = []
    indexed_statuses = {"indexed", "processed", "completed", "succeeded"}
    for document in store.list_documents(knowledge_base_id):
        if str(document.get("status") or "").lower() not in indexed_statuses:
            continue
        for chunk in store.list_traceable_chunks(knowledge_base_id, str(document["id"])):
            if _text_covers_any_question_year(str(chunk.get("text") or ""), years):
                citations.append(_citation_from_traceable_chunk(document, chunk))
    return citations


def _compose_temporal_guard_answer(years: set[int], citations: list[dict]) -> str:
    year_text = "、".join(str(year) for year in sorted(years))
    lines = [f"根据问题中的时间范围（{year_text}），匹配到以下证据："]
    for index, citation in enumerate(citations, start=1):
        snippet = str(citation.get("snippet") or "").strip()
        if snippet:
            lines.append(f"{snippet} [{index}]")
    return "\n".join(lines)


def _is_recent_resume_experience_question(question: str) -> bool:
    normalized = question.replace(" ", "")
    if "工作经历" in normalized and ("最近" in normalized or "两段" in normalized or "2段" in normalized):
        return True
    return "工作经历" in question and ("最近" in question or "两段" in question)


def _resume_before_year(question: str) -> int | None:
    match = re.search(r"((?:19|20)\d{2})\s*年?\s*(?:之前|以前|前)", question)
    if match:
        return int(match.group(1))
    match = re.search(r"\bbefore\s*((?:19|20)\d{2})\b", question, re.IGNORECASE)
    if match:
        return int(match.group(1))
    return None


def _resume_before_year_citations(store: ProductStore, knowledge_base_id: str, year: int) -> list[dict]:
    citations: list[dict] = []
    cutoff = year * 100
    for document in store.list_documents(knowledge_base_id):
        if str(document.get("status") or "").lower() not in {"indexed", "processed", "completed", "succeeded"}:
            continue
        chunks = store.list_traceable_chunks(knowledge_base_id, str(document["id"]))
        groups = [
            group
            for group in _extract_resume_experience_groups(chunks)
            if 0 < _date_rank(str(group.get("start") or "")) < cutoff
        ]
        for group in groups:
            group_chunks = [
                chunk
                for chunk in group["chunks"]
                if str(chunk.get("text") or "").strip()
            ]
            if group_chunks:
                citations.append(_citation_from_traceable_chunk(document, group_chunks[0]))
        if citations:
            break
    return citations


def _resume_experience_citations(store: ProductStore, knowledge_base_id: str) -> list[dict]:
    citations: list[dict] = []
    for document in store.list_documents(knowledge_base_id):
        if str(document.get("status") or "").lower() not in {"indexed", "processed", "completed", "succeeded"}:
            continue
        chunks = store.list_traceable_chunks(knowledge_base_id, str(document["id"]))
        for group in _extract_resume_experience_groups(chunks)[:2]:
            for chunk in group["chunks"][:6]:
                citations.append(_citation_from_traceable_chunk(document, chunk))
    return citations


def _ensure_resume_experience_coverage(
    store: ProductStore,
    knowledge_base_id: str,
    request: QueryRequest,
    citations: list[dict],
) -> list[dict]:
    if not _is_recent_resume_experience_question(request.question):
        return citations

    covered = {
        (str(citation.get("document_id") or ""), str(citation.get("chunk_id") or ""))
        for citation in citations
    }
    additions: list[dict] = []
    for document in store.list_documents(knowledge_base_id):
        if str(document.get("status") or "").lower() not in {"indexed", "processed", "completed", "succeeded"}:
            continue
        chunks = store.list_traceable_chunks(knowledge_base_id, str(document["id"]))
        groups = _extract_resume_experience_groups(chunks)[:2]
        for group in groups:
            group_chunks = [
                chunk
                for chunk in group["chunks"]
                if str(chunk.get("text") or "").strip()
            ]
            if not group_chunks:
                continue
            group_keys = {
                (str(document["id"]), str(chunk.get("id") or ""))
                for chunk in group_chunks
            }
            if covered.intersection(group_keys):
                continue
            citation = _citation_from_traceable_chunk(document, group_chunks[0])
            additions.append(citation)
            covered.add((str(citation.get("document_id") or ""), str(citation.get("chunk_id") or "")))
        if additions:
            break
    if not additions:
        return citations
    return _dedupe_citations(citations + additions)


def _ensure_answer_source_coverage(
    store: ProductStore,
    knowledge_base_id: str,
    request: QueryRequest,
    answer: str,
    citations: list[dict],
) -> list[dict]:
    if len(citations) >= 2 or not answer.strip():
        return citations

    limit = max(1, min(int(request.top_k or 8), 20))
    target_count = min(limit, 3)
    if len(citations) >= target_count:
        return citations

    covered = {
        (str(citation.get("document_id") or ""), str(citation.get("chunk_id") or ""))
        for citation in citations
    }
    additions: list[tuple[int, int, dict]] = []
    indexed_statuses = {"indexed", "processed", "completed", "succeeded"}
    order = 0
    for document in store.list_documents(knowledge_base_id):
        if str(document.get("status") or "").lower() not in indexed_statuses:
            continue
        for chunk in store.list_traceable_chunks(knowledge_base_id, str(document["id"])):
            citation = _citation_from_traceable_chunk(document, chunk)
            key = (str(citation.get("document_id") or ""), str(citation.get("chunk_id") or ""))
            if key in covered or _is_low_value_structural_citation(citation):
                continue
            score = _answer_citation_score(answer, citation)
            if score < 8:
                continue
            additions.append((score, order, citation))
            order += 1

    if not additions:
        return citations
    additions.sort(key=lambda item: (-item[0], item[1]))
    needed = max(0, target_count - len(citations))
    supplement = [citation for _, _, citation in additions[:needed]]
    return _dedupe_citations(citations + supplement)


def _extract_resume_experience_groups(chunks: list[dict]) -> list[dict]:
    groups: list[dict] = []
    robust_groups = _extract_resume_experience_groups_v2(chunks)
    if robust_groups:
        return robust_groups
    date_pattern = re.compile(r"((?:19|20)\d{2}\.\d{2})\s*[-–—]\s*((?:19|20)\d{2}\.\d{2}|至今)")
    date_indexes = [
        (index, date_pattern.search(str(chunk.get("text") or "")))
        for index, chunk in enumerate(chunks)
    ]
    date_indexes = [(index, match) for index, match in date_indexes if match]
    for position, (chunk_list_index, match) in enumerate(date_indexes):
        next_index = date_indexes[position + 1][0] if position + 1 < len(date_indexes) else len(chunks)
        group_chunks = chunks[chunk_list_index:next_index]
        if len(group_chunks) < 3:
            continue
        company_text = str(group_chunks[1].get("text") or "")
        if not any(marker in company_text for marker in ("公司", "有限", "集团", "院", "中心")):
            continue
        groups.append(
            {
                "start": match.group(1),
                "end": match.group(2),
                "chunks": group_chunks[:10],
            }
        )
    groups.sort(key=lambda item: (_date_rank(str(item["end"])), _date_rank(str(item["start"]))), reverse=True)
    return groups


def _extract_resume_experience_groups_v2(chunks: list[dict]) -> list[dict]:
    groups: list[dict] = []
    date_pattern = re.compile(
        r"((?:19|20)\d{2}[./-]\d{1,2})\s*[-—–至~]\s*((?:19|20)\d{2}[./-]\d{1,2}|至今)"
    )
    date_indexes = [
        (index, date_pattern.search(str(chunk.get("text") or "")))
        for index, chunk in enumerate(chunks)
    ]
    date_indexes = [(index, match) for index, match in date_indexes if match]
    for position, (chunk_list_index, match) in enumerate(date_indexes):
        next_index = date_indexes[position + 1][0] if position + 1 < len(date_indexes) else len(chunks)
        group_chunks = chunks[chunk_list_index:next_index]
        group_text = "\n".join(str(chunk.get("text") or "") for chunk in group_chunks)
        if not _looks_like_resume_experience_text(group_text):
            continue
        groups.append(
            {
                "start": match.group(1),
                "end": match.group(2),
                "text": group_text,
                "chunks": group_chunks[:10],
            }
        )
    groups.sort(key=lambda item: (_date_rank(str(item["end"])), _date_rank(str(item["start"]))), reverse=True)
    return groups


def _looks_like_resume_experience_text(text: str) -> bool:
    lower_text = text.lower()
    has_org = any(marker in text for marker in ("公司", "有限公司", "集团", "中心", "医院", "学校")) or any(
        marker in lower_text for marker in ("company", "co.", "technology", "integration")
    )
    has_work = any(marker in text for marker in ("工作内容", "主要职责", "负责", "项目")) or any(
        marker in lower_text for marker in ("work content", "responsible", "managed", "project")
    )
    return has_org and has_work


def _date_rank(value: str) -> int:
    if value == "至今":
        return 999999
    normalized = value.replace("/", ".").replace("-", ".")
    match = re.match(r"((?:19|20)\d{2})\.(\d{1,2})", normalized)
    if match:
        return int(match.group(1)) * 100 + int(match.group(2))
    if value == "至今":
        return 999999
    match = re.match(r"((?:19|20)\d{2})\.(\d{2})", value)
    if not match:
        return 0
    return int(match.group(1)) * 100 + int(match.group(2))


def _citation_from_traceable_chunk(document: dict, chunk: dict) -> dict:
    return {
        "document_id": document["id"],
        "chunk_id": chunk["id"],
        "title": document.get("title") or document.get("source_file") or document["id"],
        "snippet": chunk.get("text"),
        "score": None,
        "source_block_ids": chunk.get("source_block_ids") or [],
        "page_idx": chunk.get("page_start"),
        "source_type": chunk.get("source_type"),
        "asset_id": (chunk.get("asset_ids") or [None])[0],
    }


def _dedupe_citations(citations: list[dict]) -> list[dict]:
    seen: set[tuple[str, str, str]] = set()
    deduped: list[dict] = []
    for citation in citations:
        key = (
            str(citation.get("document_id") or ""),
            str(citation.get("chunk_id") or ""),
            str(citation.get("snippet") or ""),
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(citation)
    return deduped


def _renumber_citation_references(citations: list[dict]) -> list[dict]:
    renumbered: list[dict] = []
    for index, citation in enumerate(citations, start=1):
        item = dict(citation)
        item["reference_id"] = str(index)
        renumbered.append(item)
    return renumbered


def _compose_answer_sections(
    store: ProductStore,
    knowledge_base_id: str,
    request: QueryRequest,
    citations: list[dict],
) -> list[dict]:
    if _resume_before_year(request.question) is not None:
        sections = _compose_resume_experience_sections(
            store,
            knowledge_base_id,
            citations,
            max_sections=max(1, min(len(citations), 10)),
        )
        if sections:
            return sections
    if _is_recent_resume_experience_question(request.question):
        sections = _compose_resume_experience_sections(store, knowledge_base_id, citations)
        if sections:
            return sections
    if not citations:
        return []
    evidence_ids = [f"E{index + 1}" for index in range(min(len(citations), 5))]
    content = "；".join(
        f"{str(citation.get('snippet') or '').strip()} [{evidence_ids[index]}]"
        for index, citation in enumerate(citations[:5])
        if citation.get("snippet")
    )
    return [
        {
            "title": "基于证据的回答",
            "content": content or "当前检索到了相关证据，但证据片段缺少可展示文本。",
            "evidence_ids": evidence_ids,
        }
    ]


def _compose_resume_experience_sections(
    store: ProductStore,
    knowledge_base_id: str,
    citations: list[dict],
    max_sections: int = 2,
) -> list[dict]:
    sections: list[dict] = []
    citation_keys = {
        (str(citation.get("document_id") or ""), str(citation.get("chunk_id") or ""))
        for citation in citations
    }
    for document in store.list_documents(knowledge_base_id):
        chunks = store.list_traceable_chunks(knowledge_base_id, str(document["id"]))
        groups = _extract_resume_experience_groups(chunks)
        for group in groups:
            group_chunks = [
                chunk
                for chunk in group["chunks"]
                if (str(document["id"]), str(chunk.get("id") or "")) in citation_keys
            ]
            if not group_chunks:
                continue
            if len(group_chunks) < 3:
                group_chunks = group["chunks"][:6]
            evidence_ids = [
                _evidence_id_for_citation(citations, str(document["id"]), str(chunk["id"]))
                for chunk in group_chunks
            ]
            evidence_ids = [item for item in evidence_ids if item]
            if len(group_chunks) < 3:
                date_text, content = _resume_group_title_content(group_chunks)
                if evidence_ids:
                    content = f"{content} {' '.join(f'[{evidence_id}]' for evidence_id in evidence_ids[:6])}"
                sections.append(
                    {
                        "title": date_text,
                        "content": content,
                        "evidence_ids": evidence_ids[:6],
                    }
                )
                continue
            date_text = str(group_chunks[0].get("text") or "")
            company = str(group_chunks[1].get("text") or "")
            role = str(group_chunks[2].get("text") or "")
            work_items = [
                _clean_bullet(str(chunk.get("text") or ""))
                for chunk in group_chunks[3:]
                if str(chunk.get("text") or "").strip()
            ]
            content = f"{company}，{role}。主要工作内容：{'；'.join(work_items[:5])}"
            if evidence_ids:
                content = f"{content} {' '.join(f'[{evidence_id}]' for evidence_id in evidence_ids[:6])}"
            sections.append(
                {
                    "title": date_text,
                    "content": content,
                    "evidence_ids": evidence_ids[:6],
                }
            )
            if len(sections) >= max_sections:
                break
        if sections:
            break
    return sections


def _clean_bullet(text: str) -> str:
    return text.replace("\uf06c", "").strip(" \t\r\n•-；;")


def _resume_group_title_content(group_chunks: list[dict]) -> tuple[str, str]:
    lines: list[str] = []
    for chunk in group_chunks:
        lines.extend(line.strip() for line in str(chunk.get("text") or "").splitlines() if line.strip())
    if not lines:
        return "工作经历", "未找到可靠证据"
    title = lines[0]
    body = [line for line in lines[1:] if line]
    if not body:
        return title, lines[0]
    company = body[0]
    role = body[1] if len(body) > 1 else ""
    work_items = [_clean_bullet(line) for line in body[2:] if line.strip()]
    summary = company
    if role:
        summary = f"{summary}，{role}"
    if work_items:
        summary = f"{summary}。主要工作内容：{'；'.join(work_items[:5])}"
    return title, summary


def _evidence_id_for_citation(citations: list[dict], document_id: str, chunk_id: str) -> str | None:
    for index, citation in enumerate(citations):
        if str(citation.get("document_id") or "") == document_id and str(citation.get("chunk_id") or "") == chunk_id:
            return f"E{index + 1}"
    return None


def _render_evidence_answer(answer_sections: list[dict], citations: list[dict]) -> str:
    if not answer_sections:
        return "未检索到足够证据生成答案。"
    lines: list[str] = []
    for index, section in enumerate(answer_sections, start=1):
        lines.append(f"{index}. {section['title']}")
        lines.append(str(section["content"]))
    if citations:
        lines.append("")
        lines.append("证据来源：" + " ".join(f"[E{index + 1}]" for index in range(len(citations))))
    return "\n".join(lines)


def _evidence_pack(citations: list[dict]) -> list[dict]:
    used_ids = {
        str(citation.get("evidence_id") or "").strip().upper()
        for citation in citations
        if re.fullmatch(r"E\d+", str(citation.get("evidence_id") or "").strip(), flags=re.IGNORECASE)
    }
    next_number = 1
    evidence_pack: list[dict] = []
    for index, citation in enumerate(citations):
        evidence_id = str(citation.get("evidence_id") or "").strip().upper()
        if not re.fullmatch(r"E\d+", evidence_id):
            while f"E{next_number}" in used_ids:
                next_number += 1
            evidence_id = f"E{next_number}"
            used_ids.add(evidence_id)
        evidence_pack.append({**citation, "evidence_id": evidence_id, "index": index + 1})
    return evidence_pack


def _traceable_chunk_for_citation(
    store: ProductStore,
    knowledge_base_id: str,
    citation_data: dict,
) -> dict | None:
    chunk_id = citation_data.get("chunk_id")
    if chunk_id:
        document_id = citation_data.get("document_id")
        if isinstance(document_id, str) and document_id:
            chunk = store.get_traceable_chunk(knowledge_base_id, document_id, str(chunk_id))
            if chunk:
                return chunk

    file_source = _citation_file_source(citation_data)
    chunk = _traceable_chunk_from_file_source(store, knowledge_base_id, file_source)
    if chunk:
        return chunk

    if chunk_id:
        chunk = store.find_traceable_chunk_by_id(knowledge_base_id, str(chunk_id))
        if chunk:
            return chunk

    return None


def _sync_audit_log_usage(
    settings: Settings,
    store: ProductStore,
    knowledge_base_id: str | None,
    date: str | None,
) -> None:
    audit_path = Path(settings.model_usage_log_path)
    if not audit_path.is_file():
        return
    stat = audit_path.stat()
    cache_key = (
        str(audit_path.resolve()),
        int(stat.st_mtime_ns),
        int(stat.st_size),
        knowledge_base_id,
        date,
    )
    with _AUDIT_SYNC_LOCK:
        if cache_key in _AUDIT_SYNC_CACHE:
            return

        workspace = None
        if knowledge_base_id:
            backend = store.get_lightrag_backend(knowledge_base_id)
            workspace = str(backend.get("workspace") or "") if backend else None

        for row in _iter_audit_usage_rows(store, audit_path, knowledge_base_id, workspace, date):
            store.record_model_usage(
                provider=str(row["provider"]),
                model=str(row["model"]),
                operation=str(row["operation"]),
                status=str(row["status"]),
                prompt_tokens=int(row["prompt_tokens"] or 0),
                completion_tokens=int(row["completion_tokens"] or 0),
                total_tokens=int(row["total_tokens"] or 0),
                cache_hit=bool(row["cache_hit"]),
                workspace=str(row.get("workspace") or ""),
                knowledge_base_id=row.get("knowledge_base_id"),
                document_id=row.get("document_id"),
                chunk_id=row.get("chunk_id"),
                elapsed_seconds=float(row.get("elapsed_seconds") or 0),
                error_message=row.get("error_message"),
                raw_json=row.get("raw_json") if isinstance(row.get("raw_json"), dict) else {},
                source_event_id=str(row["source_event_id"]),
                created_at=str(row["created_at"]),
                task_id=row.get("task_id"),
                query_id=row.get("query_id"),
                correlation_id=row.get("correlation_id"),
                attribution_method=str(row.get("attribution_method") or "source_event"),
            )
        if len(_AUDIT_SYNC_CACHE) > 128:
            _AUDIT_SYNC_CACHE.clear()
        _AUDIT_SYNC_CACHE.add(cache_key)


def _iter_audit_usage_rows(
    store: ProductStore,
    audit_path: Path,
    knowledge_base_id: str | None,
    workspace: str | None,
    date: str | None,
):
    for line in audit_path.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        created_at = str(event.get("created_at") or "")
        if date and created_at[:10] != date:
            continue
        event_kb = event.get("knowledge_base_id")
        event_workspace = str(event.get("workspace") or "")
        if knowledge_base_id:
            if event_kb and event_kb != knowledge_base_id:
                continue
            if workspace is not None and not event_kb and event_workspace != workspace:
                continue
        resolved_kb = str(event_kb) if event_kb else None
        if not resolved_kb and event_workspace:
            resolved_kb = store.get_knowledge_base_id_by_workspace(event_workspace)
        if knowledge_base_id and not resolved_kb:
            resolved_kb = knowledge_base_id
        document_id = event.get("document_id")
        task_id = event.get("task_id")
        query_id = event.get("query_id")
        correlation_id = event.get("correlation_id")
        attribution_method = "source_event"
        raw_event = dict(event)
        if resolved_kb and not document_id:
            task = _index_task_for_usage(store, resolved_kb, created_at)
            if task and task.get("document_id"):
                document_id = task["document_id"]
                task_id = task["task_id"]
                correlation_id = task.get("correlation_id")
                attribution_method = "time_window_unique_task"
                raw_event.setdefault("attribution_task_id", task["task_id"])
                raw_event.setdefault("attribution_stage", task.get("stage") or "index_processing")
            else:
                attribution_method = "unobservable"
        fingerprint = _audit_usage_source_event_id(event)
        yield {
            "source_event_id": fingerprint,
            "created_at": created_at,
            "provider": str(event.get("provider") or "lightrag"),
            "model": str(event.get("model") or "unknown"),
            "operation": str(event.get("operation") or "unknown"),
            "status": str(event.get("status") or "succeeded"),
            "prompt_tokens": int(event.get("prompt_tokens") or 0),
            "completion_tokens": int(event.get("completion_tokens") or 0),
            "total_tokens": int(
                event.get("total_tokens")
                or int(event.get("prompt_tokens") or 0) + int(event.get("completion_tokens") or 0)
            ),
            "cache_hit": bool(event.get("cache_hit")),
            "workspace": event_workspace,
            "knowledge_base_id": resolved_kb,
            "document_id": document_id,
            "chunk_id": event.get("chunk_id"),
            "task_id": task_id,
            "query_id": query_id,
            "correlation_id": correlation_id,
            "attribution_method": attribution_method,
            "elapsed_seconds": float(event.get("elapsed_seconds") or 0),
            "error_message": event.get("error_message"),
            "raw_json": raw_event,
        }


def _index_task_for_usage(store: ProductStore, knowledge_base_id: str, event_created_at: str) -> dict | None:
    active_statuses = {"", "submitted", "queued", "pending", "running", "processing", "indexing"}
    tasks = store.list_tasks(knowledge_base_id)
    active_matches: list[dict] = []
    for task in tasks:
        status = str(task.get("status") or "").lower()
        stage = str(task.get("stage") or "").lower()
        task_type = str(task.get("task_type") or "").lower()
        if status in active_statuses and ("index" in stage or "index" in task_type):
            active_matches.append(task)
    if len(active_matches) == 1:
        return active_matches[0]
    if len(active_matches) > 1:
        return None
    window_matches: list[dict] = []
    for task in tasks:
        stage = str(task.get("stage") or "").lower()
        task_type = str(task.get("task_type") or "").lower()
        if "index" not in stage and "index" not in task_type:
            continue
        started_at = str(task.get("started_at") or task.get("created_at") or "")
        finished_at = str(task.get("finished_at") or task.get("updated_at") or "")
        if started_at and finished_at and started_at <= event_created_at <= finished_at:
            window_matches.append(task)
    return window_matches[0] if len(window_matches) == 1 else None


def _audit_usage_source_event_id(event: dict) -> str:
    canonical = json.dumps(event, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return f"audit:{sha256(canonical.encode('utf-8')).hexdigest()}"


def _add_usage_summary_aliases(summary: dict) -> None:
    summary["calls"] = summary["total_calls"]
    summary["call_count"] = summary["total_calls"]
    summary["cache_hits"] = summary["cache_hit"]
    summary["cache_misses"] = summary["cache_miss"]
    summary["updated_at"] = summary.get("updated_at")


def _usage_workspace(store: ProductStore, knowledge_base_id: str) -> str:
    backend = store.get_lightrag_backend(knowledge_base_id)
    return str(backend.get("workspace") or "") if backend else ""


def _record_index_event(
    store: ProductStore,
    knowledge_base_id: str,
    document_id: str,
    task_id: str,
    event_stage: str,
    status: str,
    elapsed_seconds: float,
    extra: dict[str, object] | None = None,
) -> None:
    document = store.get_document(knowledge_base_id, document_id) if document_id else None
    UsageAudit(store).process(
        operation="index_event",
        status=status,
        context=AuditContext(
            workspace=_usage_workspace(store, knowledge_base_id),
            knowledge_base_id=knowledge_base_id,
            document_id=document_id or None,
            task_id=task_id,
            correlation_id=str(document.get("correlation_id") or "") or None
            if document
            else None,
        ),
        stage=event_stage,
        elapsed_seconds=elapsed_seconds,
        error_message=str((extra or {}).get("error") or "") or None,
        raw={
            "event_stage": event_stage,
            "token_scope": "process_event",
            "track_id": task_id,
            "knowledge_base_id": knowledge_base_id,
            "document_id": document_id,
            **(extra or {}),
        },
        source_event_id=f"index_event:{task_id}:{event_stage}",
    )


def _usage_from_raw(raw: dict) -> dict[str, object]:
    usage_items = list(_iter_usage_items(raw))
    prompt_tokens = sum(int(item.get("prompt_tokens") or 0) for item in usage_items)
    completion_tokens = sum(int(item.get("completion_tokens") or 0) for item in usage_items)
    explicit_total = sum(int(item.get("total_tokens") or 0) for item in usage_items)
    model = _model_from_raw(raw, usage_items)
    return {
        "model": model,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": explicit_total or prompt_tokens + completion_tokens,
        "cache_hit": any(bool(item.get("cache_hit")) for item in usage_items),
    }


def _iter_usage_items(value: object):
    if isinstance(value, dict):
        usage = value.get("usage")
        if isinstance(usage, dict):
            yield usage
        for nested in value.values():
            yield from _iter_usage_items(nested)
    elif isinstance(value, list):
        for item in value:
            yield from _iter_usage_items(item)


def _model_from_raw(raw: dict, usage_items: list[dict]) -> str:
    for item in usage_items:
        model = item.get("model")
        if isinstance(model, str) and model:
            return model
    for value in _iter_raw_values(raw, "model"):
        if isinstance(value, str) and value:
            return value
    return "unknown"


def _iter_raw_values(value: object, key: str):
    if isinstance(value, dict):
        if key in value:
            yield value[key]
        for nested in value.values():
            yield from _iter_raw_values(nested, key)
    elif isinstance(value, list):
        for item in value:
            yield from _iter_raw_values(item, key)


def _citation_file_source(citation_data: dict) -> str:
    for key in ("document_id", "title"):
        value = citation_data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _parse_traceable_file_source(
    knowledge_base_id: str,
    file_source: str,
) -> tuple[str, int] | None:
    prefix = f"{knowledge_base_id}/"
    marker = "#chunk-"
    if marker not in file_source:
        return None
    source = file_source[len(prefix) :] if file_source.startswith(prefix) else file_source
    document_part, chunk_part = source.rsplit(marker, 1)
    if not document_part:
        return None
    try:
        return document_part, int(chunk_part)
    except ValueError:
        return None


def _traceable_chunk_from_file_source(
    store: ProductStore,
    knowledge_base_id: str,
    file_source: str,
) -> dict | None:
    parsed_chunk_ref = _parse_traceable_chunk_ref(knowledge_base_id, file_source)
    if parsed_chunk_ref is not None:
        document_part, chunk_ref = parsed_chunk_ref
        document_id = _resolve_traceable_document_id(store, knowledge_base_id, document_part)
        if document_id:
            chunk = store.get_traceable_chunk(knowledge_base_id, document_id, chunk_ref)
            if chunk:
                return chunk

    parsed = _parse_traceable_file_source(knowledge_base_id, file_source)
    if parsed is None:
        return None
    document_part, chunk_index = parsed
    document_id = _resolve_traceable_document_id(store, knowledge_base_id, document_part)
    if not document_id:
        return None
    for chunk in store.list_traceable_chunks(knowledge_base_id, document_id):
        if int(chunk["chunk_index"]) == chunk_index:
            return chunk
    return None


def _parse_traceable_chunk_ref(
    knowledge_base_id: str,
    file_source: str,
) -> tuple[str, str] | None:
    prefix = f"{knowledge_base_id}/"
    marker = "#chunk="
    if marker not in file_source:
        return None
    source = file_source[len(prefix) :] if file_source.startswith(prefix) else file_source
    document_part, chunk_part = source.rsplit(marker, 1)
    chunk_ref = chunk_part.split("#", 1)[0].strip()
    if not document_part or not chunk_ref:
        return None
    document_part = document_part.split("#", 1)[0]
    return document_part, chunk_ref


def _resolve_traceable_document_id(
    store: ProductStore,
    knowledge_base_id: str,
    document_part: str,
) -> str | None:
    clean_part = Path(document_part).name.split("#", 1)[0].strip()
    if not clean_part:
        return None
    if store.get_document(knowledge_base_id, clean_part):
        return clean_part
    for document in store.list_documents(knowledge_base_id):
        document_id = str(document.get("id") or "")
        title = str(document.get("title") or "")
        source_name = str(document.get("source_name") or document.get("source_file") or "")
        candidates = {
            document_id,
            title,
            source_name,
            Path(title).name if title else "",
            Path(source_name).name if source_name else "",
        }
        if clean_part in candidates:
            return document_id
    return None


def _safe_get_track_status(client: LightRagHttpClient, task_id: str) -> TrackStatus | None:
    try:
        return client.get_track_status(task_id)
    except (AttributeError, LightRagClientError):
        return None


def _track_status_chunk_count(status: TrackStatus | None) -> int | None:
    if status is None:
        return None
    raw = status.raw if isinstance(status.raw, dict) else {}
    for key in ("chunks_count", "chunk_count", "total_chunks"):
        value = raw.get(key)
        if value is not None:
            try:
                return int(value)
            except (TypeError, ValueError):
                pass
    for document in status.documents:
        for key in ("chunks_count", "chunk_count", "total_chunks"):
            value = document.get(key)
            if value is not None:
                try:
                    return int(value)
                except (TypeError, ValueError):
                    pass
    return None


def _readable_lightrag_final_chunk_count(
    settings: Settings,
    store: ProductStore,
    knowledge_base_id: str,
    document: dict | None,
) -> int | None:
    if document is None:
        return None
    chunks = _lightrag_final_chunks_for_document(settings, store, knowledge_base_id, document)
    return len(chunks) if chunks else None


def _lightrag_index_ready_for_product(
    settings: Settings,
    store: ProductStore,
    knowledge_base_id: str,
    document: dict | None,
    track_status: TrackStatus | None,
) -> tuple[bool, int | None]:
    if not _is_lightrag_track_complete(track_status):
        return False, _track_status_chunk_count(track_status)
    track_chunk_count = _track_status_chunk_count(track_status)
    readable_chunk_count = _readable_lightrag_final_chunk_count(
        settings,
        store,
        knowledge_base_id,
        document,
    )
    if readable_chunk_count is None:
        return False, track_chunk_count
    if track_chunk_count is not None and readable_chunk_count < track_chunk_count:
        return False, track_chunk_count
    return True, readable_chunk_count


def _lightrag_track_failed(status: TrackStatus | None) -> bool:
    if status is None:
        return False
    if status.status.lower() in {"failed", "error"}:
        return True
    return any(str(document.get("status") or "").lower() in {"failed", "error"} for document in status.documents)


def _lightrag_track_error(status: TrackStatus | None) -> str:
    if status is None:
        return "LightRAG indexing status is unavailable."
    raw = status.raw if isinstance(status.raw, dict) else {}
    for key in ("error", "error_message", "message"):
        value = raw.get(key)
        if value:
            return f"LightRAG indexing failed: {value}"
    for document in status.documents:
        for key in ("error", "error_message", "message"):
            value = document.get(key)
            if value:
                return f"LightRAG indexing failed: {value}"
    return f"LightRAG indexing failed (track status: {status.status})."


def _reconcile_indexing_tasks(
    store: ProductStore,
    knowledge_base_id: str,
    client: LightRagHttpClient,
    settings: Settings,
    known_statuses: dict[str, TrackStatus] | None = None,
) -> None:
    for task in store.list_tasks(knowledge_base_id):
        if str(task.get("task_type") or "") != "index":
            continue
        if str(task.get("stage") or "").lower() != "index_processing":
            continue
        task_id = str(task["task_id"])
        track_status = (known_statuses or {}).get(task_id) or _safe_get_track_status(
            client,
            task_id,
        )
        document = store.get_document(knowledge_base_id, str(task["document_id"]))
        index_ready, final_chunk_count = _lightrag_index_ready_for_product(
            settings,
            store,
            knowledge_base_id,
            document,
            track_status,
        )
        if index_ready:
            store.update_task_status(
                str(task["task_id"]),
                "succeeded",
                stage="index_completed",
            )
            if task.get("document_id"):
                store.update_document_index_state(
                    knowledge_base_id,
                    str(task["document_id"]),
                    "indexed",
                    chunk_count=final_chunk_count,
                )
            _record_index_event(
                store,
                knowledge_base_id,
                str(task.get("document_id") or ""),
                str(task["task_id"]),
                "completed",
                "succeeded",
                float(task.get("elapsed_seconds") or 0),
                {"track_status": track_status.status, "final_chunk_count": final_chunk_count},
            )
        elif _lightrag_track_failed(track_status):
            error = _lightrag_track_error(track_status)
            store.update_task_status(
                str(task["task_id"]),
                "failed",
                error=error,
                stage="index_failed",
            )
            if task.get("document_id"):
                store.update_document_index_state(
                    knowledge_base_id,
                    str(task["document_id"]),
                    "failed",
                    last_error=error,
                )
            _record_index_event(
                store,
                knowledge_base_id,
                str(task.get("document_id") or ""),
                str(task["task_id"]),
                "failed",
                "failed",
                float(task.get("elapsed_seconds") or 0),
                {"track_status": track_status.status if track_status else "unknown", "error": error},
            )


def _is_lightrag_track_complete(status: TrackStatus | None) -> bool:
    if status is None:
        return False
    return status.status.lower() in {"processed", "completed", "succeeded", "indexed"}


def _task_status(
    task_id: str,
    stage: str,
    status: str,
    started: float,
    error: str | None = None,
    user_stage: str | None = None,
) -> IngestionTaskStatus:
    effective_user_stage = user_stage or _user_stage(stage, status)
    return IngestionTaskStatus(
        task_id=task_id,
        stage=stage,
        status=status,
        user_stage=effective_user_stage,
        user_message=_user_message(effective_user_stage),
        elapsed_seconds=round(monotonic() - started, 3),
        updated_at=utc_now(),
        error=error,
    )


def _stored_task_status(
    task: dict,
    started: float,
    error: str | None = None,
) -> IngestionTaskStatus:
    user_stage = _user_stage(str(task["stage"]), str(task["status"]))
    return IngestionTaskStatus(
        task_id=str(task["task_id"]),
        stage=str(task["stage"]),
        status=str(task["status"]),
        user_stage=user_stage,
        user_message=_user_message(user_stage),
        elapsed_seconds=round(float(task.get("elapsed_seconds") or (monotonic() - started)), 3),
        updated_at=str(task["updated_at"]),
        error=error or task.get("error"),
    )


def _index_error(status_code: int, message: str, started: float) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "stage": "index",
            "status": "failed",
            "user_stage": "failed",
            "user_message": _user_message("failed"),
            "elapsed_seconds": round(monotonic() - started, 3),
            "updated_at": utc_now(),
            "error": message,
            "rebuild_required": False,
        },
    )


def _is_lightrag_processed_duplicate_error(message: str) -> bool:
    normalized = message.lower()
    return (
        "lightrag http 409" in normalized
        and "already contains" in normalized
        and any(
            f"status: {status}" in normalized
            for status in ("processed", "indexed", "completed", "succeeded")
            + ("failed", "error", "processing", "pending", "queued")
        )
    )


def _lightrag_document_ids_for_upload(
    client: LightRagHttpClient,
    *,
    source_filename: str,
    upload_filename: str,
) -> list[str]:
    documents = client.list_documents() if hasattr(client, "list_documents") else []
    matched: list[str] = []
    for document in documents:
        metadata = document.get("metadata") if isinstance(document.get("metadata"), dict) else {}
        candidates = {
            str(document.get("file_path") or ""),
            Path(str(document.get("file_path") or "")).name,
            str(metadata.get("source_file") or ""),
            Path(str(metadata.get("source_file") or "")).name,
        }
        if source_filename in candidates or upload_filename in candidates:
            doc_id = str(document.get("id") or "").strip()
            if doc_id:
                matched.append(doc_id)
    return matched


def _lightrag_document_ids_for_product_document(
    client: LightRagHttpClient,
    document: dict[str, Any],
    recommendation: dict[str, Any],
    upstream_rows: list[dict[str, Any]],
) -> list[str]:
    source_filename = _document_lightrag_source_filename(document)
    upload_filename = client.upload_filename(
        source_filename,
        str(recommendation.get("indexing_mode") or "full"),
        str(recommendation.get("parser") or ""),
    )
    source_file = str(document.get("source_file") or "")
    product_candidates = {
        str(document.get("id") or ""),
        str(document.get("title") or ""),
        source_file,
        Path(source_file).name,
        source_filename,
        upload_filename,
    }
    matched: list[str] = []
    for upstream in upstream_rows:
        metadata = upstream.get("metadata") if isinstance(upstream.get("metadata"), dict) else {}
        file_path = str(upstream.get("file_path") or "")
        metadata_source = str(metadata.get("source_file") or "")
        upstream_candidates = {
            file_path,
            Path(file_path).name,
            metadata_source,
            Path(metadata_source).name,
        }
        if product_candidates.isdisjoint(upstream_candidates):
            continue
        upstream_id = str(upstream.get("id") or "").strip()
        if upstream_id and upstream_id not in matched:
            matched.append(upstream_id)
    return matched


def _wait_lightrag_destructive_operation(client: LightRagHttpClient) -> None:
    if not hasattr(client, "get_pipeline_status"):
        return
    for _ in range(30):
        status = client.get_pipeline_status()
        raw = status.raw if isinstance(status.raw, dict) else {}
        if (
            not status.busy
            and not bool(raw.get("destructive_busy"))
            and not bool(raw.get("scanning"))
            and int(raw.get("pending_enqueues") or 0) == 0
        ):
            return
        sleep(1)


def _duplicate_context(
    store: ProductStore,
    knowledge_base_id: str,
    document: dict,
) -> dict[str, object]:
    document_id = str(document["id"])
    source_blocks = store.list_source_blocks(knowledge_base_id, document_id)
    traceable_chunks = store.list_traceable_chunks(knowledge_base_id, document_id)
    return {
        "document": {
            "id": document_id,
            "title": document.get("title"),
            "status": document.get("status"),
            "file_size": document.get("file_size"),
            "mime_type": document.get("mime_type"),
            "updated_at": document.get("updated_at"),
        },
        "has_parse_result": bool(source_blocks or traceable_chunks),
        "is_indexed": str(document.get("status") or "") == "indexed",
        "traceable_chunk_count": len(traceable_chunks),
        "source_block_count": len(source_blocks),
    }


def _exact_duplicate_actions() -> list[dict[str, str]]:
    return [
        {"id": "use_existing", "label": "Use existing version"},
        {"id": "reprocess_existing", "label": "Reprocess current version"},
        {"id": "cancel", "label": "Cancel upload"},
    ]


def _version_candidate_actions() -> list[dict[str, str]]:
    return [
        {"id": "replace_existing", "label": "Replace existing version"},
        {"id": "keep_both", "label": "Keep as a separate document"},
        {"id": "cancel", "label": "Cancel new version"},
    ]


def _original_view(source_blocks: list[dict]) -> dict[str, object]:
    items = []
    mappings = []
    for index, block in enumerate(source_blocks):
        item_id = f"original-{index + 1}"
        block_type = str(block.get("block_type") or "text")
        text = str(block.get("text") or "")
        items.append(
            {
                "id": item_id,
                "type": _original_item_type(block_type),
                "page_idx": block.get("page_idx"),
                "text": text,
                "display": _original_display(block_type, text),
            }
        )
        mappings.append(
            {
                "item_id": item_id,
                "source_block_ids": [str(block["id"])],
                "chunk_ids": list(block.get("source_chunk_ids") or []),
            }
        )
    return {
        "source_view_kind": "parsed_text",
        "source_view_label": "解析文本视图",
        "source_view_note": "该视图来自 RAG-Anything/MinerU 解析文本块，不等同于 PDF 原始版式。",
        "items": items,
        "mappings": mappings,
    }


def _original_item_type(block_type: str) -> str:
    if block_type == "table":
        return "table"
    if block_type == "image":
        return "image_placeholder"
    return "paragraph"


def _original_display(block_type: str, text: str) -> str:
    if block_type == "table":
        return text or "Table"
    if block_type == "image":
        return text or "Image"
    return text


def _user_stage(stage: str, status: str) -> str:
    status_lower = status.lower()
    stage_lower = stage.lower()
    if status_lower in {"failed", "parse_failed"}:
        return "failed"
    if stage_lower == "duplicate":
        return "duplicate_pending"
    if stage_lower == "profile":
        return "profile_ready"
    if stage_lower == "parse" and status_lower == "running":
        return "parsing"
    if stage_lower == "parse" and status_lower == "succeeded":
        return "ready_to_confirm"
    if stage_lower in {"index_submitting", "index_processing", "index"} and status_lower == "running":
        return "indexing"
    if stage_lower == "index_completed" and status_lower == "succeeded":
        return "indexed"
    if stage_lower == "index_skipped" and status_lower == "skipped":
        return "indexed"
    if status_lower == "indexed":
        return "indexed"
    if stage_lower == "rebuild_required":
        return "failed"
    return "ready_to_parse"


def _user_message(user_stage: str) -> str:
    return {
        "waiting_upload": "Waiting for a file upload.",
        "profile_ready": "File profile is ready.",
        "duplicate_pending": "Duplicate file found; choose how to proceed.",
        "ready_to_parse": "Ready to parse the document.",
        "parsing": "Parsing document preview.",
        "ready_to_confirm": "Preview is ready for confirmation.",
        "indexing": "Indexing confirmed document.",
        "indexed": "Document is indexed.",
        "failed": "The ingestion step failed.",
    }.get(user_stage, "Ready.")


def _with_chunk_quality(chunk: dict) -> dict:
    enriched = dict(chunk)
    enriched["quality_flags"] = analyze_chunk_quality(str(enriched.get("content") or ""))
    return enriched


def _query_debug(
    request: QueryRequest,
    answer: str,
    citations: list[dict],
    raw: dict,
) -> dict[str, object]:
    warnings: list[str] = []
    if not answer:
        warnings.append("answer_missing")
    if not citations:
        warnings.append("citations_missing")
    citations_with_snippet = sum(1 for citation in citations if citation.get("snippet"))
    if citations and citations_with_snippet < len(citations):
        warnings.append("citations_missing_snippet")
    return {
        "question": request.question,
        "mode": request.mode,
        "top_k": request.top_k,
        "chunk_top_k": request.chunk_top_k,
        "query_plan": _query_plan_debug(request),
        "query_rewrite": raw.get("query_rewrite") if isinstance(raw.get("query_rewrite"), dict) else _query_rewrite_plan(request),
        "answer_present": bool(answer),
        "citation_count": len(citations),
        "citations_with_snippet": citations_with_snippet,
        "warnings": warnings,
        "raw_summary": _raw_summary(raw),
    }


def _query_plan_debug(request: QueryRequest) -> dict[str, object]:
    return {
        "mode": request.mode,
        "top_k": request.top_k,
        "chunk_top_k": request.chunk_top_k,
        "enable_rerank": request.enable_rerank,
        "hl_keywords": request.hl_keywords,
        "ll_keywords": request.ll_keywords,
        "max_entity_tokens": request.max_entity_tokens,
        "max_relation_tokens": request.max_relation_tokens,
        "max_total_tokens": request.max_total_tokens,
        "include_references": request.include_references,
        "include_chunk_content": request.include_chunk_content,
    }


def _raw_summary(raw: dict) -> dict[str, object]:
    answer = raw.get("answer") if isinstance(raw.get("answer"), dict) else {}
    data = raw.get("data") if isinstance(raw.get("data"), dict) else {}
    chunks = _raw_chunks(data)
    return {
        "answer_keys": sorted(answer.keys()),
        "data_keys": sorted(data.keys()),
        "data_chunk_count": len(chunks) if isinstance(chunks, list) else 0,
    }


def _raw_chunks(data: dict) -> list:
    chunks = data.get("chunks") or data.get("sources") or []
    if chunks:
        return chunks if isinstance(chunks, list) else []
    nested_data = data.get("data") if isinstance(data.get("data"), dict) else {}
    nested_chunks = nested_data.get("chunks") or nested_data.get("sources") or []
    return nested_chunks if isinstance(nested_chunks, list) else []


def _content_type_counts(content_list: list) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in content_list:
        if not isinstance(item, dict):
            block_type = "unknown"
        else:
            block_type = str(item.get("type") or "unknown")
        counts[block_type] = counts.get(block_type, 0) + 1
    return counts


def _content_preview_blocks(content_list: list) -> list[dict[str, object]]:
    blocks: list[dict[str, object]] = []
    for item in content_list:
        if not isinstance(item, dict):
            text = str(item)
            block_type = "unknown"
            page_idx = None
        else:
            text = _content_block_text(item)
            block_type = str(item.get("type") or "unknown")
            page_idx = item.get("page_idx")
        if not text:
            continue
        blocks.append(
            {
                "type": block_type,
                "page_idx": page_idx if isinstance(page_idx, int) else None,
                "text": text[:1200],
            }
        )
    return blocks


def _content_block_text(item: dict) -> str:
    for key in (
        "text",
        "table_body",
        "latex",
        "equation",
        "content",
        "caption",
    ):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    for key in ("img_caption", "table_caption"):
        value = item.get(key)
        if isinstance(value, list):
            text = " ".join(str(part) for part in value if str(part).strip()).strip()
            if text:
                return text
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""
