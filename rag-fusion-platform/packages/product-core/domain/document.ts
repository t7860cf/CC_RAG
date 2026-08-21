import type {
  Asset,
  ContentList,
  DocumentId,
  DocumentStatus,
  FailureReason,
  KnowledgeBaseId,
  Timestamped,
} from "../../shared/types";

export interface SourceFile {
  filename: string;
  mimeType: string;
  sizeBytes: number;
  sha256?: string;
  uri: string;
}

export interface Document extends Timestamped {
  id: DocumentId;
  knowledgeBaseId: KnowledgeBaseId;
  title: string;
  source: SourceFile;
  status: DocumentStatus;
  content?: ContentList;
  assets?: Asset[];
  failure?: FailureReason;
}
