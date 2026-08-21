import type { ContentList, DocumentId, KnowledgeBaseId, TaskId } from "../../shared/types";
import type { Document, SourceFile } from "../../product-core/domain";

export interface SubmitDocumentInput {
  knowledgeBaseId: KnowledgeBaseId;
  source: SourceFile;
  title?: string;
}

export interface SubmitDocumentResult {
  documentId: DocumentId;
  taskId: TaskId;
}

export interface InsertContentInput {
  knowledgeBaseId: KnowledgeBaseId;
  documentId: DocumentId;
  content: ContentList;
}

export interface IngestionPort {
  submitDocument(input: SubmitDocumentInput): Promise<SubmitDocumentResult>;
  insertContent(input: InsertContentInput): Promise<void>;
  getDocument(documentId: DocumentId): Promise<Document | null>;
}
