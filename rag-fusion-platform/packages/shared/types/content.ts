import type { AssetId, PageRef } from "./ids";

export type ContentBlockType = "text" | "image" | "table" | "equation" | "generic";

export interface ContentBlockBase {
  id: string;
  type: ContentBlockType;
  order: number;
  page?: PageRef;
  metadata?: Record<string, unknown>;
}

export interface TextBlock extends ContentBlockBase {
  type: "text";
  text: string;
}

export interface ImageBlock extends ContentBlockBase {
  type: "image";
  assetId: AssetId;
  caption?: string;
  description?: string;
}

export interface TableBlock extends ContentBlockBase {
  type: "table";
  markdown?: string;
  csv?: string;
  description?: string;
}

export interface EquationBlock extends ContentBlockBase {
  type: "equation";
  latex?: string;
  description?: string;
}

export interface GenericBlock extends ContentBlockBase {
  type: "generic";
  text?: string;
}

export type ContentBlock = TextBlock | ImageBlock | TableBlock | EquationBlock | GenericBlock;
export type ContentList = ContentBlock[];

export interface Asset {
  id: AssetId;
  mimeType: string;
  uri: string;
  sha256?: string;
  sizeBytes?: number;
}
