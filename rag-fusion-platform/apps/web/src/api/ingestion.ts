import { requestJson } from "./client";

export type FileProfile = {
  file_type: string;
  page_count?: number | null;
  has_text_layer?: boolean | null;
  is_scanned_likely?: boolean;
  table_density?: string;
  image_count?: number;
  equation_likely?: boolean;
  language?: string | null;
  file_size_bytes?: number;
  duplicate_state?: string;
  estimated_parse_seconds?: number | null;
  estimated_index_seconds?: number | null;
  estimated_parse_seconds_range?: [number, number] | { min?: number | null; max?: number | null } | null;
  estimated_index_seconds_range?: [number, number] | { min?: number | null; max?: number | null } | null;
  estimate_basis?: string[];
  profile_source?: "upload_basic" | "raganything_parse" | "product_plain_text_adapter" | "product_legacy" | string;
  source_confidence?: "upstream" | "product_precheck" | "product_adapter" | "product_estimated" | string;
  upstream_doc_id?: string | null;
  upstream_parser?: string | null;
  upstream_parse_method?: string | null;
  upstream_output_dir?: string | null;
  content_block_count?: number;
  content_type_counts?: Record<string, number>;
  asset_counts?: Record<string, number>;
  field_sources?: Record<string, string>;
  field_confidences?: Record<string, number | string | null>;
  field_confidence?: Record<string, number | string | null>;
  features?: Array<{
    key?: string;
    label?: string;
    value?: string | number | boolean | null;
    evidence?: string;
    confidence?: number | string | null;
    basis?: string;
  }>;
};

export type ExistingDocumentVersion = {
  document_id?: string | null;
  has_profile?: boolean | null;
  has_parsed?: boolean | null;
  has_indexed?: boolean | null;
  profile?: FileProfile | null;
  recommendation?: Recommendation | null;
  task?: IngestionTask | null;
};

export type DuplicateContext = {
  document?: {
    id?: string | null;
    title?: string | null;
    status?: string | null;
    file_size?: number | null;
    mime_type?: string | null;
    updated_at?: string | null;
  } | null;
  has_parse_result?: boolean | null;
  is_indexed?: boolean | null;
  traceable_chunk_count?: number | null;
  source_block_count?: number | null;
};

export type Recommendation = {
  parser: string;
  parse_method: string;
  indexing_mode: string;
  reason?: string[];
  risk_flags?: string[];
  source?: Record<string, string>;
};

export type IngestionTask = {
  id?: string;
  task_id?: string;
  stage?: string;
  status?: string;
  user_stage?: string | null;
  user_message?: string | null;
  message?: string;
  error?: string | null;
  error_stage?: string | null;
  error_message?: string | null;
  elapsed_seconds?: number | null;
  updated_at?: string | null;
};

export type LifecycleOperation = {
  id: string;
  status: string;
  stage: string;
  error_message?: string | null;
};

export type SourceBlock = {
  id: string;
  block_index: number;
  page_idx?: number | null;
  block_type: string;
  text?: string;
  bbox?: number[];
  asset_id?: string | null;
  source_chunk_ids?: string[];
};

export type OriginalViewBlock = {
  id: string;
  kind: "paragraph" | "heading" | "table" | "image" | "equation" | "page_note";
  type?: string;
  page_idx?: number | null;
  text?: string;
  display?: string;
  caption?: string;
  ocr_text?: string;
  table?: DocumentAsset["table"] | DocumentAsset["table_json"];
  source_block_ids?: string[];
  chunk_ids?: string[];
};

export type OriginalViewMapping = {
  item_id: string;
  source_block_ids?: string[];
  chunk_ids?: string[];
};

export type OriginalViewEnvelope = {
  source_view_kind?: string;
  source_view_label?: string;
  source_view_note?: string;
  blocks?: OriginalViewBlock[];
  items?: OriginalViewBlock[];
  mappings?: OriginalViewMapping[];
};

export type DocumentAsset = {
  id: string;
  asset_type: string;
  page_idx?: number | null;
  bbox?: number[];
  caption?: string;
  ocr_text?: string;
  table?: {
    rows?: Array<Array<{ text?: string; colspan?: number; rowspan?: number }>>;
    table_body?: string;
    html?: string;
    content?: string;
    text?: string;
  };
  table_json?: {
    rows?: Array<Array<{ text?: string; colspan?: number; rowspan?: number }>>;
    table_body?: string;
    html?: string;
    content?: string;
    text?: string;
  };
  path?: string;
  stored_path?: string | null;
  preview_url?: string | null;
  source_ref?: string;
};

export type TraceableChunk = {
  id: string;
  chunk_index: number;
  text: string;
  char_count: number;
  source_type: string;
  source_block_ids: string[];
  page_start?: number | null;
  page_end?: number | null;
  asset_ids?: string[];
  quality_flags?: string[];
};

export type UploadIngestionResponse = {
  document_id?: string;
  duplicate?: boolean;
  duplicate_document_id?: string | null;
  duplicate_reason?: string | null;
  duplicate_context?: DuplicateContext | null;
  available_actions?: Array<{ id?: string; label?: string }>;
  user_stage?: string | null;
  user_message?: string | null;
  existing_version?: ExistingDocumentVersion | null;
  existing_document?: ExistingDocumentVersion | null;
  message?: string;
  profile?: FileProfile;
  recommendation?: Recommendation;
  task?: IngestionTask;
};

export type ParsePreviewResponse = {
  document_id?: string;
  task?: IngestionTask;
  source_view_kind?: string;
  source_view_label?: string;
  source_view_note?: string;
  source_document_url?: string | null;
  profile?: FileProfile | null;
  recommendation?: Recommendation | null;
  source_blocks?: SourceBlock[];
  original_view?: OriginalViewBlock[] | OriginalViewEnvelope;
  content_list?: OriginalViewBlock[];
  chunks?: TraceableChunk[];
  traceable_chunks?: TraceableChunk[];
  assets?: DocumentAsset[];
};

export type ConfirmIndexResponse = {
  document_id?: string;
  task?: IngestionTask;
  message?: string;
};

export type CitationSourceResponse = {
  citation_id?: string;
  document_id?: string;
  evidence_id?: string | null;
  answer_text?: string | null;
  evidence?: {
    kind?: "text" | "table" | "image" | "mixed";
    document_title?: string;
    answer_text?: string;
    page_start?: number | null;
    page_end?: number | null;
    text_passages?: Array<{
      text?: string;
      page_idx?: number | null;
      is_direct?: boolean;
    }>;
  } | null;
  chunk?: TraceableChunk | null;
  source_blocks?: SourceBlock[];
  assets?: DocumentAsset[];
  source_chain?: {
    citation_id?: string;
    document_id?: string;
    chunk_id?: string;
    evidence_id?: string | null;
    hit_source_block_ids?: string[];
    context_source_block_ids?: string[];
    asset_ids?: string[];
    raw_placeholder_types?: string[];
    positions?: Array<{
      source_block_id?: string;
      page_idx?: number | null;
      bbox?: number[];
    }>;
  };
  source_summary?: {
    source_type?: string;
    display_mode?: string;
    has_text_context?: boolean;
    has_assets?: boolean;
    page_start?: number | null;
    page_end?: number | null;
    raw_placeholder_types?: string[];
  };
  warning?: string | null;
  preview?: {
    page_idx?: number | null;
    highlight_block_ids?: string[];
    highlight_bbox?: number[];
  };
};

export function uploadForIngestion(knowledgeBaseId: string, file: File): Promise<UploadIngestionResponse> {
  const formData = new FormData();
  formData.append("file", file);
  return requestJson<UploadIngestionResponse>(
    `/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/ingestion/uploads`,
    {
      method: "POST",
      body: formData,
    }
  );
}

export function parsePreview(knowledgeBaseId: string, documentId: string): Promise<ParsePreviewResponse> {
  return requestJson<ParsePreviewResponse>(
    `/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/documents/${encodeURIComponent(
      documentId
    )}/parse-preview`,
    { method: "POST" }
  );
}

export function generateProfile(knowledgeBaseId: string, documentId: string): Promise<ParsePreviewResponse> {
  return requestJson<ParsePreviewResponse>(
    `/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/documents/${encodeURIComponent(
      documentId
    )}/profile/generate`,
    { method: "POST" }
  );
}

export function confirmIndex(
  knowledgeBaseId: string,
  documentId: string,
  replaceExisting: boolean
): Promise<ConfirmIndexResponse> {
  return requestJson<ConfirmIndexResponse>(
    `/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/documents/${encodeURIComponent(
      documentId
    )}/confirm-index`,
    {
      method: "POST",
      body: JSON.stringify({ replace_existing: replaceExisting }),
    }
  );
}

export function reparseDocumentVersion(
  knowledgeBaseId: string,
  documentId: string,
  apiBase?: string
): Promise<LifecycleOperation> {
  return requestJson<LifecycleOperation>(
    `/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/documents/${encodeURIComponent(
      documentId
    )}/reparse`,
    { method: "POST" },
    apiBase
  );
}

export function getSourceBlocks(knowledgeBaseId: string, documentId: string): Promise<SourceBlock[]> {
  return requestJson<SourceBlock[]>(
    `/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/documents/${encodeURIComponent(
      documentId
    )}/source-blocks`
  );
}

export function getTraceableChunks(
  knowledgeBaseId: string,
  documentId: string,
  apiBase?: string
): Promise<TraceableChunk[]> {
  return requestJson<TraceableChunk[]>(
    `/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/documents/${encodeURIComponent(
      documentId
    )}/chunks?limit=1000&offset=0`,
    {},
    apiBase
  );
}

export function getDocumentAsset(
  knowledgeBaseId: string,
  documentId: string,
  assetId: string
): Promise<DocumentAsset> {
  return requestJson<DocumentAsset>(
    `/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/documents/${encodeURIComponent(
      documentId
    )}/assets/${encodeURIComponent(assetId)}`
  );
}

export function getCitationSource(knowledgeBaseId: string, citationId: string): Promise<CitationSourceResponse> {
  return requestJson<CitationSourceResponse>(
    `/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/citations/${encodeURIComponent(citationId)}/source`
  );
}
