import type {
  DocumentId,
  FailureReason,
  KnowledgeBaseId,
  TaskId,
  TaskStage,
  TaskStatus,
  Timestamped,
} from "../../shared/types";

export interface IngestionTask extends Timestamped {
  id: TaskId;
  knowledgeBaseId: KnowledgeBaseId;
  documentId?: DocumentId;
  status: TaskStatus;
  stage: TaskStage;
  progress: number;
  failure?: FailureReason;
}
