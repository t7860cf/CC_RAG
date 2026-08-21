import { readFileSync } from "node:fs";
import { join } from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { SourcePreviewPanel } from "../components/ingestion/SourcePreviewPanel";
import { CitationPanel } from "../components/query/CitationPanel";

const srcRoot = join(process.cwd(), "src");

describe("product copy and layout guardrails", () => {
  it("shows parsed blocks instead of the source PDF iframe by default", () => {
    const html = renderToStaticMarkup(
      <SourcePreviewPanel
        sourceDocumentUrl="http://127.0.0.1:8081/v1/demo.pdf"
        blocks={[
          {
            id: "block-1",
            kind: "paragraph",
            page_idx: 0,
            text: "parsed block text",
          },
        ]}
        onSelectOriginal={vi.fn()}
        onHoverOriginal={vi.fn()}
      />
    );

    expect(html).toContain("parsed block text");
    expect(html).not.toContain("iframe");
    expect(html).not.toContain("PDF");
  });

  it("keeps citation verification focused on user-facing evidence", () => {
    const queryPage = readFileSync(join(srcRoot, "pages", "QueryPage.tsx"), "utf8");

    expect(queryPage).toContain("答案中的依据");
    expect(queryPage).toContain("来源资料");
    expect(queryPage).toContain("原文上下文");
    expect(queryPage).not.toContain("命中 chunk");
    expect(queryPage).not.toContain("命中块数");
    expect(queryPage).not.toContain("来源待确认");
  });

  it("does not expose retrieval internals in the answer source cards", () => {
    const html = renderToStaticMarkup(
      <CitationPanel
        evidenceItems={[
          {
            evidence_id: "E1",
            source_title: "medical-paper.pdf",
            page_idx: 5,
            chunk_id: "asset:asset-table-4",
            rerank_score: 1130,
            ranking_basis: "internal-rank-order",
            snippet: "internal retrieval snippet",
          },
        ]}
      />
    );

    expect(html).toContain("[E1]");
    expect(html).toContain("medical-paper.pdf");
    expect(html.match(/medical-paper\.pdf/g)).toHaveLength(1);
    expect(html).not.toContain("asset:asset-table-4");
    expect(html).not.toContain("1130");
    expect(html).not.toContain("internal-rank-order");
    expect(html).not.toContain("internal retrieval snippet");
  });

  it("does not render an empty source-context message for asset-only evidence", () => {
    const queryPage = readFileSync(join(srcRoot, "pages", "QueryPage.tsx"), "utf8");

    expect(queryPage).not.toContain("当前证据没有额外的原文上下文。");
  });

  it("labels chart evidence as an image source", () => {
    const html = renderToStaticMarkup(
      <CitationPanel
        evidenceItems={[
          {
            evidence_id: "E1",
            source_title: "medical-paper.pdf",
            source_type: "asset",
            asset_id: "asset-chart-1",
          },
        ]}
      />
    );

    expect(html).toContain("资料类型");
    expect(html).toContain("图片");
  });

  it("labels a LightRAG final citation by its resolved table asset type", () => {
    const html = renderToStaticMarkup(
      <CitationPanel
        evidenceItems={[
          {
            evidence_id: "E2",
            source_title: "medical-paper.pdf",
            source_type: "lightrag_final",
            asset_id: "tb-medical-0004",
            asset_type: "table",
          },
        ]}
      />
    );

    expect(html).toContain("[E2]");
    expect(html).toContain("表格");
  });

  it("bounds the usage event detail list inside a scrollable region", () => {
    const settingsPage = readFileSync(join(srcRoot, "pages", "SettingsPage.tsx"), "utf8");
    const layoutCss = readFileSync(join(srcRoot, "styles", "layout.css"), "utf8");

    expect(settingsPage).toContain("getOperationEvents");
    expect(settingsPage).toContain("operationEventsExportUrl");
    expect(settingsPage).toContain("usage-detail-drawer");
    expect(settingsPage).toContain("相关性 ID");
    expect(settingsPage).toContain("服务商");
    expect(settingsPage).toContain("模型");
    expect(settingsPage).toContain("归因方式");
    expect(settingsPage).toContain('updateDraft("provider"');
    expect(settingsPage).toContain('updateDraft("model"');
    expect(settingsPage).toContain('updateDraft("attributionMethod"');
    expect(layoutCss).toContain(".usage-events-table");
    expect(layoutCss).toContain("max-height: 360px");
    expect(layoutCss).toContain("overflow-y: auto");
    expect(layoutCss).toContain(".usage-filter-bar");
    expect(layoutCss).toContain(".usage-detail-drawer");
  });

  it("uses paged document loading and lifecycle commands in knowledge base management", () => {
    const page = readFileSync(join(srcRoot, "pages", "KnowledgeBasesPage.tsx"), "utf8");

    expect(page).toContain("listDocumentsPage");
    expect(page).toContain("reindexDocument");
    expect(page).toContain("reparseDocument");
    expect(page).toContain("deleteDocument");
    expect(page).toContain("retryLifecycleOperation");
    expect(page).not.toContain("Promise.allSettled");
  });

  it("does not describe an exact duplicate rebuild as a new-content replacement", () => {
    const page = readFileSync(join(srcRoot, "pages", "DocumentIngestionWizardPage.tsx"), "utf8");

    expect(page).toContain("重新解析当前版本");
    expect(page).toContain("reparseDocumentVersion");
    expect(page).not.toContain("覆盖旧版本重新解析");
  });

  it("collapses knowledge base management before its three columns overflow", () => {
    const layoutCss = readFileSync(join(srcRoot, "styles", "layout.css"), "utf8");

    expect(layoutCss).toContain("@media (max-width: 1320px)");
    expect(layoutCss).toContain(".kb-detail-panel");
    expect(layoutCss).toContain("grid-column: 1 / -1");
  });
});
