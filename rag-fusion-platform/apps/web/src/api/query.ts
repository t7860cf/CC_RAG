import { requestJson } from "./client";

export type Citation = {
  id?: string;
  citation_id?: string;
  reference_id?: string;
  title?: string;
  document_id?: string;
  chunk_id?: string | null;
  source_block_ids?: string[];
  page_idx?: number | null;
  source_type?: string | null;
  asset_id?: string | null;
  asset_type?: string | null;
  score?: number | null;
  rerank_score?: number | null;
  rank?: number | null;
  rank_basis?: string | null;
  ranking_basis?: string | null;
  source?: string | null;
  source_title?: string | null;
  snippet?: string | null;
};

export type AnswerReference = string | number;

export type AnswerBullet = {
  text?: string;
  content?: string;
  citation_ids?: AnswerReference[];
  evidence_ids?: AnswerReference[];
  references?: AnswerReference[];
};

export type AnswerSection = {
  id?: string;
  title?: string;
  heading?: string;
  text?: string;
  content?: string;
  paragraphs?: string[];
  bullets?: Array<string | AnswerBullet>;
  citation_ids?: AnswerReference[];
  evidence_ids?: AnswerReference[];
  references?: AnswerReference[];
};

export type EvidenceItem = Citation & {
  evidence_id?: string;
  reference_id?: string;
  number?: number;
  source?: string | null;
  source_title?: string | null;
};

export type QueryDebug = {
  question?: string;
  mode?: string;
  top_k?: number;
  chunk_top_k?: number;
  query_plan?: Record<string, unknown>;
  answer_present?: boolean;
  citation_count?: number;
  citations_with_snippet?: number;
  warnings?: string[];
  raw_summary?: string | Record<string, unknown>;
};

export type QueryResponse = {
  answer?: string;
  answer_sections?: AnswerSection[];
  citations?: Citation[];
  evidence_pack?: EvidenceItem[];
  debug?: QueryDebug;
  query_debug?: QueryDebug;
  raw?: unknown;
};

export type QueryOptions = {
  mode: string;
  top_k: number;
  chunk_top_k: number;
  enable_rerank: boolean;
  include_references: boolean;
  include_chunk_content: boolean;
  max_entity_tokens: number;
  max_relation_tokens: number;
  max_total_tokens: number;
};

export function runQuery(knowledgeBaseId: string, question: string, options: QueryOptions) {
  return requestJson<QueryResponse>(`/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/query`, {
    method: "POST",
    body: JSON.stringify({ question, ...options }),
  });
}

export type QueryRecord = {
  id?: string;
  question: string;
  mode?: string;
  citation_count?: number;
  debug?: QueryDebug;
};

export function listQueries(knowledgeBaseId: string) {
  return requestJson<QueryRecord[]>(`/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/queries`);
}
