import { requestJson } from "./client";

export type ContentListPreviewItem = {
  index: number;
  type: string;
  page_idx?: number | null;
  text: string;
};

export type SidecarBlock = {
  blockid: string;
  content: string;
  heading?: string;
  parent_headings?: string[];
  level?: number;
  positions?: Array<Record<string, unknown>>;
};

export type SidecarSemanticChunk = {
  id: string;
  chunk_index: number;
  content: string;
  char_count: number;
  heading?: string;
  parent_headings?: string[];
  positions?: Array<Record<string, unknown>>;
  blockid?: string;
};

export type SidecarPocResponse = {
  poc_id: string;
  document_name: string;
  parser: string;
  parse_method: string;
  raganything_doc_id?: string | null;
  raganything_output_dir?: string;
  raw_dir: string;
  parsed_dir: string;
  content_list_count: number;
  content_type_counts: Record<string, number>;
  content_list_preview: ContentListPreviewItem[];
  sidecar: {
    doc_id: string;
    parse_format: string;
    content: string;
    blocks_path: string;
    block_count: number;
    blocks: SidecarBlock[];
    files: Array<{ name: string; path: string; size: number }>;
  };
  semantic_chunks: SidecarSemanticChunk[];
  checks: {
    block_count: number;
    chunk_preview_count: number;
    content_matches_blocks_join: boolean;
    chunks_have_blockids: boolean;
    missing_blockid_count: number;
  };
};

export function runContentListSidecarPoc(
  file: File,
  parser: string,
  parseMethod: string
): Promise<SidecarPocResponse> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("parser", parser);
  formData.append("parse_method", parseMethod);
  return requestJson<SidecarPocResponse>("/v1/poc/content-list-sidecar", {
    method: "POST",
    body: formData,
  });
}
