import type { KnowledgeBaseId, Timestamped, WorkspaceId } from "../../shared/types";

export interface KnowledgeBase extends Timestamped {
  id: KnowledgeBaseId;
  workspaceId: WorkspaceId;
  name: string;
  description?: string;
}
