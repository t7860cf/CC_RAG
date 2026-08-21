import type { KnowledgeBaseId, QueryResult } from "../../shared/types";

export type QueryMode = "vector" | "graph" | "hybrid" | "multimodal";

export interface QueryInput {
  knowledgeBaseId: KnowledgeBaseId;
  question: string;
  mode: QueryMode;
  topK?: number;
}

export interface QueryPort {
  query(input: QueryInput): Promise<QueryResult>;
  streamQuery?(input: QueryInput): AsyncIterable<string>;
}
