export type RouteId =
  | "overview"
  | "knowledge-bases"
  | "document-ingestion"
  | "sidecar-poc"
  | "query"
  | "settings";

export const routes: Array<{ id: Exclude<RouteId, "sidecar-poc">; path: Exclude<RouteId, "sidecar-poc">; label: string }> = [
  { id: "overview", path: "overview", label: "首页概览" },
  { id: "knowledge-bases", path: "knowledge-bases", label: "知识库管理" },
  { id: "document-ingestion", path: "document-ingestion", label: "文档入库" },
  { id: "query", path: "query", label: "检索问答" },
  { id: "settings", path: "settings", label: "系统配置/用量监控" },
];
