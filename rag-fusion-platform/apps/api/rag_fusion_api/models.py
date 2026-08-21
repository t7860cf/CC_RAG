from typing import Any, Literal

from pydantic import BaseModel, Field


QueryMode = Literal["vector", "graph", "hybrid", "mix", "multimodal"]
IndexingMode = Literal["quick", "full"]


class InsertTextsRequest(BaseModel):
    texts: list[str] = Field(min_length=1)
    file_sources: list[str] | None = None


class CreateKnowledgeBaseRequest(BaseModel):
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    description: str = ""


class KnowledgeBase(BaseModel):
    id: str
    name: str
    description: str = ""
    status: str = "active"
    deleted_at: str | None = None
    created_at: str
    updated_at: str


class CapabilityStatus(BaseModel):
    status: str
    root: str | None = None
    base_url: str | None = None
    version: str | None = None
    checks: dict[str, Any] = Field(default_factory=dict)
    message: str | None = None


class CapabilitiesResponse(BaseModel):
    product_api: CapabilityStatus
    lightrag: CapabilityStatus
    rag_anything: CapabilityStatus


class ContentPreviewBlock(BaseModel):
    type: str
    page_idx: int | None = None
    text: str


class ParseDocumentResponse(BaseModel):
    document_id: str
    task_id: str
    status: str
    parser: str
    parse_method: str
    raganything_doc_id: str | None = None
    content_block_count: int
    content_type_counts: dict[str, int]
    preview_blocks: list[ContentPreviewBlock]
    raw: dict[str, Any] = Field(default_factory=dict)


class DocumentRecord(BaseModel):
    id: str
    knowledge_base_id: str
    title: str
    source_file: str
    status: str
    file_size: int = 0
    mime_type: str = ""
    content_hash: str = ""
    chunk_count: int = 0
    last_error: str | None = None
    processed_at: str | None = None
    created_at: str
    updated_at: str


class ChunkQuality(BaseModel):
    total_chunks: int = 0
    average_chars: int = 0
    min_chars: int = 0
    max_chars: int = 0
    short_chunks: int = 0
    long_chunks: int = 0
    possible_garbled_chunks: int = 0
    possible_noise_chunks: int = 0
    warnings: list[str] = Field(default_factory=list)


class DocumentDetail(DocumentRecord):
    latest_task_id: str | None = None
    latest_task_status: str | None = None
    latest_task_stage: str | None = None
    latest_task_updated_at: str | None = None
    chunk_quality: ChunkQuality = Field(default_factory=ChunkQuality)


class DocumentChunk(BaseModel):
    id: str
    knowledge_base_id: str
    document_id: str
    chunk_index: int
    content: str
    char_count: int
    source_name: str
    created_at: str
    quality_flags: list[str] = Field(default_factory=list)


class TaskRecord(BaseModel):
    task_id: str
    knowledge_base_id: str
    document_id: str | None = None
    status: str
    stage: str
    created_at: str
    updated_at: str
    elapsed_seconds: float = 0
    error: str | None = None


class QueryRecord(BaseModel):
    id: str
    knowledge_base_id: str
    question: str
    answer: str
    mode: str
    created_at: str
    citation_count: int = 0


class SubmitDocumentResult(BaseModel):
    document_id: str
    task_id: str
    raw: dict[str, Any]


class PipelineStatus(BaseModel):
    busy: bool
    latest_message: str | None = None
    docs: int = 0
    current_batch: int = 0
    total_batches: int = 0
    raw: dict[str, Any]


class TrackStatus(BaseModel):
    task_id: str
    status: str
    total_count: int = 0
    documents: list[dict[str, Any]] = Field(default_factory=list)
    raw: dict[str, Any]


class QueryRequest(BaseModel):
    question: str = Field(min_length=1)
    mode: QueryMode = "mix"
    top_k: int | None = Field(default=None, ge=1, le=100)
    chunk_top_k: int | None = Field(default=None, ge=1, le=100)
    enable_rerank: bool | None = None
    hl_keywords: list[str] = Field(default_factory=list)
    ll_keywords: list[str] = Field(default_factory=list)
    max_entity_tokens: int | None = Field(default=None, ge=1, le=200000)
    max_relation_tokens: int | None = Field(default=None, ge=1, le=200000)
    max_total_tokens: int | None = Field(default=None, ge=1, le=400000)
    include_references: bool = True
    include_chunk_content: bool = True
    diagnostic_retrieval: bool = False


class Citation(BaseModel):
    id: str | None = None
    citation_id: str | None = None
    evidence_id: str | None = None
    reference_id: str | None = None
    document_id: str
    chunk_id: str | None = None
    source_block_ids: list[str] = Field(default_factory=list)
    page_idx: int | None = None
    source_type: str | None = None
    asset_id: str | None = None
    asset_type: str | None = None
    source: str | None = None
    source_title: str | None = None
    title: str | None = None
    snippet: str | None = None
    score: float | None = None


class AnswerSection(BaseModel):
    id: str | None = None
    title: str = ""
    heading: str | None = None
    text: str | None = None
    content: str = ""
    paragraphs: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)


class EvidenceItem(Citation):
    evidence_id: str
    index: int


class QueryResponse(BaseModel):
    answer: str
    citations: list[Citation]
    raw: dict[str, Any]
    debug: dict[str, Any] | None = None
    answer_sections: list[AnswerSection] = Field(default_factory=list)
    evidence_pack: list[EvidenceItem] = Field(default_factory=list)


class FileProfile(BaseModel):
    file_type: str
    page_count: int | None = None
    has_text_layer: bool | None = None
    is_scanned_likely: bool | None = None
    table_density: str = "none"
    image_count: int | None = None
    equation_likely: bool | None = None
    language: str | None = None
    file_size_bytes: int = 0
    duplicate_state: str = "none"
    estimated_parse_seconds: int | None = None
    estimated_index_seconds: int | None = None
    estimated_parse_seconds_range: list[int] | None = None
    estimated_index_seconds_range: list[int] | None = None
    estimate_basis: list[str] = Field(default_factory=list)
    features: list[dict[str, Any]] = Field(default_factory=list)
    profile_source: str = "product_legacy"
    source_confidence: str = "product_estimated"
    upstream_doc_id: str | None = None
    upstream_parser: str | None = None
    upstream_parse_method: str | None = None
    upstream_output_dir: str | None = None
    content_block_count: int = 0
    content_type_counts: dict[str, int] = Field(default_factory=dict)
    asset_counts: dict[str, int] = Field(default_factory=dict)
    field_sources: dict[str, str] = Field(default_factory=dict)
    field_confidences: dict[str, str] = Field(default_factory=dict)


class Recommendation(BaseModel):
    parser: str
    parse_method: str
    indexing_mode: str
    reason: list[str] = Field(default_factory=list)
    risk_flags: list[str] = Field(default_factory=list)
    source: dict[str, str] = Field(default_factory=dict)


class SourceBlock(BaseModel):
    id: str
    block_index: int
    page_idx: int | None = None
    block_type: str
    text: str = ""
    bbox: list[float] = Field(default_factory=list)
    asset_id: str | None = None
    source_chunk_ids: list[str] = Field(default_factory=list)


class DocumentAsset(BaseModel):
    id: str
    asset_type: str
    page_idx: int | None = None
    bbox: list[float] = Field(default_factory=list)
    caption: str = ""
    ocr_text: str = ""
    visual_summary: str = ""
    table: dict[str, Any] = Field(default_factory=dict)
    path: str = ""
    stored_path: str | None = None
    preview_url: str | None = None
    source_ref: str = ""


class TraceableChunk(BaseModel):
    id: str
    chunk_index: int
    text: str
    char_count: int
    source_type: str
    source_block_ids: list[str]
    page_start: int | None = None
    page_end: int | None = None
    asset_ids: list[str] = Field(default_factory=list)
    quality_flags: list[str] = Field(default_factory=list)


class UserEvidencePassage(BaseModel):
    text: str
    page_idx: int | None = None
    is_direct: bool = False


class UserEvidence(BaseModel):
    kind: Literal["text", "table", "image", "mixed"]
    document_title: str
    answer_text: str
    page_start: int | None = None
    page_end: int | None = None
    text_passages: list[UserEvidencePassage] = Field(default_factory=list)


class IngestionTaskStatus(BaseModel):
    task_id: str
    stage: str
    status: str
    user_stage: str | None = None
    user_message: str | None = None
    elapsed_seconds: float = 0
    updated_at: str
    error: str | None = None


class UploadIngestionResponse(BaseModel):
    document_id: str | None = None
    duplicate: bool
    duplicate_kind: str | None = None
    duplicate_reason: str | None = None
    duplicate_document_id: str | None = None
    message: str | None = None
    profile: FileProfile | None = None
    recommendation: Recommendation | None = None
    duplicate_context: dict[str, Any] | None = None
    available_actions: list[dict[str, Any]] = Field(default_factory=list)
    user_stage: str | None = None
    task: IngestionTaskStatus


class ParsePreviewResponse(BaseModel):
    document_id: str
    status: str
    task: IngestionTaskStatus
    source_view_kind: str = "parsed_text"
    source_view_label: str = "解析文本视图"
    source_view_note: str = "该视图来自 RAG-Anything/MinerU 解析文本块，不等同于 PDF 原始版式。"
    source_document_url: str | None = None
    profile: FileProfile | None = None
    recommendation: Recommendation | None = None
    original_view: dict[str, Any] = Field(default_factory=dict)
    source_blocks: list[SourceBlock] = Field(default_factory=list)
    assets: list[DocumentAsset] = Field(default_factory=list)
    traceable_chunks: list[TraceableChunk] = Field(default_factory=list)
    raw: dict[str, Any] = Field(default_factory=dict)


class ConfirmIndexRequest(BaseModel):
    replace_existing: bool = False


class ConfirmIndexResponse(BaseModel):
    document_id: str
    task: IngestionTaskStatus
    rebuild_required: bool = False


class CitationSourceResponse(BaseModel):
    citation_id: str
    document_id: str
    evidence_id: str | None = None
    answer_text: str | None = None
    chunk: TraceableChunk | None = None
    source_blocks: list[SourceBlock] = Field(default_factory=list)
    assets: list[DocumentAsset] = Field(default_factory=list)
    source_chain: dict[str, Any] = Field(default_factory=dict)
    source_summary: dict[str, Any] = Field(default_factory=dict)
    preview: dict[str, Any] = Field(default_factory=dict)
    warning: str | None = None
    evidence: UserEvidence | None = None


class HealthResponse(BaseModel):
    status: Literal["ok"]
    app: str


class OperationEvent(BaseModel):
    id: str
    source_event_id: str | None = None
    created_at: str
    provider: str
    model: str
    operation: str
    status: str
    event_kind: str = "model_call"
    stage: str = ""
    lifecycle_operation_id: str | None = None
    task_id: str | None = None
    query_id: str | None = None
    correlation_id: str | None = None
    parent_event_id: str | None = None
    attempt: int = 1
    attribution_method: str = "explicit"
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cache_hit: bool = False
    workspace: str = ""
    knowledge_base_id: str | None = None
    document_id: str | None = None
    chunk_id: str | None = None
    elapsed_seconds: float = 0
    error_message: str | None = None
    raw_json: dict[str, Any] = Field(default_factory=dict)
