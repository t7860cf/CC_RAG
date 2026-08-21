import type { ContentBlock, ContentList } from "../../shared/types";

export interface ParseDocumentInput {
  uri: string;
  mimeType: string;
  filename: string;
}

export interface ParserPort {
  parse(input: ParseDocumentInput): Promise<ContentList>;
}

export interface DescribeContentInput {
  block: ContentBlock;
  surroundingText?: string;
}

export interface MultimodalPort {
  describe(input: DescribeContentInput): Promise<ContentBlock>;
}
