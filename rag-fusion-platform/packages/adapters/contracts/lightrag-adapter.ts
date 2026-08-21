import type { KnowledgeBaseId, QueryResult, TaskId } from "../../shared/types";
import type {
  IngestionPort,
  QueryInput,
  QueryPort,
  SubmitDocumentInput,
  SubmitDocumentResult,
} from "../../rag-core/contracts";

export interface LightRagPipelineStatus {
  queued: number;
  processing: number;
  completed: number;
  failed: number;
  raw?: unknown;
}

export interface LightRagTrackStatus {
  taskId: TaskId;
  status: string;
  message?: string;
  raw?: unknown;
}

export interface LightRagGraphLabel {
  id: string;
  label: string;
}

export interface LightRagAdapter extends IngestionPort, QueryPort {
  uploadDocument(input: SubmitDocumentInput): Promise<SubmitDocumentResult>;
  queryData(input: QueryInput): Promise<QueryResult>;
  getPipelineStatus(knowledgeBaseId: KnowledgeBaseId): Promise<LightRagPipelineStatus>;
  getTrackStatus(taskId: TaskId): Promise<LightRagTrackStatus>;
  listGraphLabels(knowledgeBaseId: KnowledgeBaseId): Promise<LightRagGraphLabel[]>;
  getGraph(knowledgeBaseId: KnowledgeBaseId, label: string): Promise<unknown>;
}
