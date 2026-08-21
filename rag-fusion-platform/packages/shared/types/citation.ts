import type { ChunkId, DocumentId, PageRef } from "./ids";

export interface Citation {
  documentId: DocumentId;
  chunkId?: ChunkId;
  page?: PageRef;
  title?: string;
  snippet?: string;
  score?: number;
}

export interface RetrievalContext {
  citations: Citation[];
  graphFacts?: string[];
  multimodalFacts?: string[];
}

export interface QueryResult {
  answer: string;
  context: RetrievalContext;
  raw?: unknown;
}
