import type { ContentBlock, ContentList, KnowledgeBaseId, QueryResult } from "../../shared/types";
import type { DescribeContentInput, MultimodalPort, ParseDocumentInput, ParserPort } from "../../rag-core/contracts";

export interface ContextExtractionInput {
  content: ContentList;
  targetBlockId: string;
}

export interface ContextExtractionResult {
  surroundingText: string;
  relatedBlockIds: string[];
}

export interface MultimodalQueryInput {
  knowledgeBaseId: KnowledgeBaseId;
  question: string;
  contentHints?: ContentBlock[];
}

export interface RagAnythingAdapter extends ParserPort, MultimodalPort {
  parseDocument(input: ParseDocumentInput): Promise<ContentList>;
  insertContentList(knowledgeBaseId: KnowledgeBaseId, content: ContentList): Promise<void>;
  extractContext(input: ContextExtractionInput): Promise<ContextExtractionResult>;
  describeContent(input: DescribeContentInput): Promise<ContentBlock>;
  queryWithMultimodal(input: MultimodalQueryInput): Promise<QueryResult>;
}
