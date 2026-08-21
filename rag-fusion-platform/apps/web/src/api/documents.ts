import { requestJson } from "./client";

export type DocumentRecord = {
  id: string;
  knowledge_base_id?: string;
  title?: string;
  source_name?: string;
  status?: string;
  file_size?: number;
  mime_type?: string;
  chunk_count?: number;
  processed_at?: string | null;
  created_at?: string;
  updated_at?: string;
  version_number?: number;
  is_active?: boolean;
  supersedes_document_id?: string | null;
  last_error?: string | null;
  chunk_quality?: {
    total_chunks?: number;
    average_chars?: number;
    min_chars?: number;
    max_chars?: number;
    short_chunks?: number;
    long_chunks?: number;
    possible_garbled_chunks?: number;
    possible_noise_chunks?: number;
    warnings?: string[];
  };
};

export type DocumentChunk = {
  id: string;
  chunk_index: number;
  content?: string;
  text?: string;
  char_count: number;
  source_name?: string;
  source_type?: string;
  source_block_ids?: string[];
  page_start?: number | null;
  page_end?: number | null;
  quality_flags?: string[];
};

export type DocumentPage = {
  items: DocumentRecord[];
  total: number;
  limit: number;
  offset: number;
};

export type DocumentSummary = {
  document_count: number;
  indexed_count: number;
  chunk_count: number;
};

export type LifecycleOperation = {
  id: string;
  operation_type: string;
  status: string;
  stage: string;
  attempt?: number;
  document_id?: string | null;
  replacement_document_id?: string | null;
  error_message?: string | null;
};

export function listDocuments(knowledgeBaseId: string) {
  return requestJson<DocumentRecord[]>(`/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/documents`);
}

export function listDocumentsPage(
  knowledgeBaseId: string,
  limit = 50,
  offset = 0,
  apiBase?: string
) {
  return requestJson<DocumentPage>(
    `/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/documents/page?limit=${limit}&offset=${offset}`,
    {},
    apiBase
  );
}

export function getDocumentSummary(knowledgeBaseId: string, apiBase?: string) {
  return requestJson<DocumentSummary>(
    `/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/document-summary`,
    {},
    apiBase
  );
}

function lifecycleDocumentCommand(
  knowledgeBaseId: string,
  documentId: string,
  command: "reindex" | "reparse" | "replace",
  apiBase?: string
) {
  return requestJson<LifecycleOperation>(
    `/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/documents/${encodeURIComponent(documentId)}/${command}`,
    { method: "POST" },
    apiBase
  );
}

export function reindexDocument(knowledgeBaseId: string, documentId: string, apiBase?: string) {
  return lifecycleDocumentCommand(knowledgeBaseId, documentId, "reindex", apiBase);
}

export function reparseDocument(knowledgeBaseId: string, documentId: string, apiBase?: string) {
  return lifecycleDocumentCommand(knowledgeBaseId, documentId, "reparse", apiBase);
}

export function replaceDocument(knowledgeBaseId: string, documentId: string, apiBase?: string) {
  return lifecycleDocumentCommand(knowledgeBaseId, documentId, "replace", apiBase);
}

export function deleteDocument(knowledgeBaseId: string, documentId: string, apiBase?: string) {
  return requestJson<LifecycleOperation>(
    `/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/documents/${encodeURIComponent(documentId)}`,
    { method: "DELETE" },
    apiBase
  );
}

export function getLifecycleOperation(knowledgeBaseId: string, operationId: string, apiBase?: string) {
  return requestJson<LifecycleOperation>(
    `/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/lifecycle-operations/${encodeURIComponent(operationId)}`,
    {},
    apiBase
  );
}

export function retryLifecycleOperation(knowledgeBaseId: string, operationId: string, apiBase?: string) {
  return requestJson<LifecycleOperation>(
    `/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/lifecycle-operations/${encodeURIComponent(operationId)}/retry`,
    { method: "POST" },
    apiBase
  );
}

export function getDocument(knowledgeBaseId: string, documentId: string) {
  return requestJson<DocumentRecord>(
    `/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/documents/${encodeURIComponent(documentId)}`
  );
}

export function getDocumentChunks(
  knowledgeBaseId: string,
  documentId: string,
  query = "",
  limit = 1000,
  apiBase?: string
) {
  return requestJson<DocumentChunk[]>(
    `/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/documents/${encodeURIComponent(
      documentId
    )}/chunks?q=${encodeURIComponent(query)}&limit=${limit}&offset=0`,
    {},
    apiBase
  );
}
