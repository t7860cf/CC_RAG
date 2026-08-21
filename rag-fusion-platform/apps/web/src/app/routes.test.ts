import { describe, expect, it } from "vitest";
import { routes } from "./routes";

describe("product routes", () => {
  it("keeps the public menu focused on the formal product flow", () => {
    expect(routes.map((route) => route.label)).toEqual([
      "首页概览",
      "知识库管理",
      "文档入库",
      "检索问答",
      "系统配置/用量监控",
    ]);
    expect(routes.map((route) => route.id)).toEqual([
      "overview",
      "knowledge-bases",
      "document-ingestion",
      "query",
      "settings",
    ]);
    const routeIds = routes.map((route) => String(route.id));
    expect(routeIds).not.toContain("sidecar-poc");
  });
});
