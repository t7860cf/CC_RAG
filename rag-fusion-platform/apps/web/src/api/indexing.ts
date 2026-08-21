import { requestJson } from "./client";

export type TaskRecord = {
  id?: string;
  task_id?: string;
  document_id?: string;
  status?: string;
  stage?: string;
  created_at?: string;
  updated_at?: string;
  message?: string;
};

export type PipelineStatus = {
  status?: string;
  busy?: boolean;
  stage?: string;
  message?: string;
  queue_size?: number;
};

export type IngestionResponse = {
  task_id?: string;
  document_id?: string;
  status?: string;
  message?: string;
};

export function uploadFile(knowledgeBaseId: string, file: File, indexingMode: "quick" | "full") {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("indexing_mode", indexingMode);
  return requestJson<IngestionResponse>(`/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/documents/files`, {
    method: "POST",
    body: formData,
  });
}

export function insertTexts(knowledgeBaseId: string, text: string, source: string) {
  return requestJson<IngestionResponse>(`/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/documents/texts`, {
    method: "POST",
    body: JSON.stringify({ texts: [text], file_sources: [source] }),
  });
}

export function getPipelineStatus(knowledgeBaseId: string) {
  return requestJson<PipelineStatus>(`/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/pipeline-status`);
}

export function listTasks(knowledgeBaseId: string) {
  return requestJson<TaskRecord[]>(`/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/tasks`);
}

export function recoverTasks(knowledgeBaseId: string) {
  return requestJson<{ recovered?: number; message?: string }>(
    `/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/tasks/recover`,
    { method: "POST" }
  );
}
