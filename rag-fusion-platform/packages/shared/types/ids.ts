export type ID = string;

export type WorkspaceId = ID;
export type KnowledgeBaseId = ID;
export type DocumentId = ID;
export type TaskId = ID;
export type ChunkId = ID;
export type AssetId = ID;
export type QueryId = ID;

export interface Timestamped {
  createdAt: string;
  updatedAt: string;
}

export interface PageRef {
  pageIndex?: number;
  sectionPath?: string;
}
