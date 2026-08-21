export type DocumentStatus =
  | "uploaded"
  | "queued"
  | "parsing"
  | "analyzing_multimodal"
  | "chunking"
  | "indexing"
  | "graph_building"
  | "completed"
  | "failed"
  | "cancelled"
  | "deleting"
  | "deleted";

export type TaskStatus = "pending" | "running" | "succeeded" | "failed" | "cancelled";

export type TaskStage =
  | "upload"
  | "parse"
  | "multimodal_description"
  | "chunk"
  | "embed"
  | "graph"
  | "finalize";

export interface FailureReason {
  code: string;
  message: string;
  retryable: boolean;
}
