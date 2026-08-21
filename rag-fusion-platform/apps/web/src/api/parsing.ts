import { requestJson } from "./client";

export type PreviewBlock = {
  type: string;
  page_idx?: number | null;
  text: string;
};

export type ParseDocumentResponse = {
  document_id: string;
  task_id: string;
  status: string;
  parser: string;
  parse_method: string;
  raganything_doc_id?: string;
  content_block_count: number;
  content_type_counts: Record<string, number>;
  preview_blocks: PreviewBlock[];
  raw: Record<string, unknown>;
};

export function parseDocument(
  knowledgeBaseId: string,
  file: File,
  parser: string,
  parseMethod: string
) {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("parser", parser);
  formData.append("parse_method", parseMethod);

  return requestJson<ParseDocumentResponse>(
    `/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/documents/parse`,
    {
      method: "POST",
      body: formData,
    }
  );
}
