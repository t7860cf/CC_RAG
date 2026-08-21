import { requestJson } from "./client";

export type KnowledgeBaseRecord = {
  id: string;
  name?: string;
  description?: string;
};

export type KnowledgeBaseLifecycleOperation = {
  id: string;
  status: string;
  stage: string;
  error_message?: string | null;
};

export function listKnowledgeBases() {
  return requestJson<KnowledgeBaseRecord[]>("/v1/knowledge-bases");
}

export function createKnowledgeBase(id: string) {
  return requestJson<KnowledgeBaseRecord>("/v1/knowledge-bases", {
    method: "POST",
    body: JSON.stringify({ id, name: id, description: "" }),
  });
}

export function deleteKnowledgeBase(id: string) {
  return requestJson<KnowledgeBaseLifecycleOperation>(`/v1/knowledge-bases/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}
