import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT / "apps" / "web" / "src"


class WebQuerySourceVerificationTest(unittest.TestCase):
    def setUp(self):
        self.query_page = (SRC_DIR / "pages" / "QueryPage.tsx").read_text(encoding="utf-8")
        self.citations = (SRC_DIR / "components" / "query" / "CitationPanel.tsx").read_text(encoding="utf-8")
        self.styles = (SRC_DIR / "styles" / "layout.css").read_text(encoding="utf-8")

    def test_query_page_source_verification_copy_is_readable_chinese(self):
        for token in (
            "来源核验",
            "答案中的依据",
            "来源资料",
            "原文上下文",
            "相关段落",
            "当前答案没有可核验的来源句。",
            "当前证据没有可展示的正文、表格或图片。",
            "当前证据暂时无法定位到原文来源。",
            "来源加载失败，请稍后重试。",
        ):
            self.assertIn(token, self.query_page)

        self.assertNotIn("\ufffd", self.query_page)

    def test_source_verification_dialog_shows_answer_material_context_and_assets(self):
        self.assertEqual(self.query_page.count('className="verification-card'), 3)
        for token in (
            "sourceText(evidence?.answer_text || source?.answer_text)",
            "evidence?.text_passages",
            "source?.assets?.length",
            "passage.is_direct",
            "formatEvidencePageRange",
            "renderSourceAsset",
            "readableSourceText(passage.text)",
        ):
            self.assertIn(token, self.query_page)
        self.assertNotIn("source?.source_blocks", self.query_page)
        self.assertNotIn("source?.chunk", self.query_page)
        for debug_token in ("source?.warning", "raw_json", ">bbox<", ">source_block_id<"):
            self.assertNotIn(debug_token, self.query_page)
        for raw_placeholder in ("<drawing", "<equation"):
            self.assertNotIn(raw_placeholder, self.query_page)
        self.assertNotIn("setSourceErrorMessage(error instanceof Error ? error.message", self.query_page)

    def test_source_asset_cards_can_render_preview_images_and_table_fallback_text(self):
        for token in (
            "asset.preview_url",
            "DEFAULT_API_BASE",
            "sourceAssetPreviewUrl",
            "sourceAssetPreviewTitle",
            "openImagePreview",
            "setPreviewImage",
            "source-image-lightbox",
            "source-image-lightbox-stage",
            "source-image-lightbox-close",
            "source-asset-preview-button:hover {",
            "border-color: #c8ddd8;",
            "opacity: 0.96;",
            "sourceAssetCaption",
            "sourceAssetTableFallback",
            "sourceTableMinWidth",
            "source-asset-preview",
            "source-asset-caption",
            "source-asset-table-wrap",
            "source-asset-table-fallback",
            'className="readable-table"',
            "<thead>",
            "<tbody>",
            "max-height: min(420px, 48vh);",
            "overflow-x: scroll;",
            "overflow-y: scroll;",
            "scrollbar-gutter: stable;",
            "scrollbar-color: #126b5d #e2ece9;",
            "::-webkit-scrollbar",
            "height: 14px;",
            "tableLayout: \"fixed\"",
            "columnCount * 420",
            "1280",
        ):
            self.assertIn(token, self.query_page + self.styles)
        self.assertIn("grid-template-columns: minmax(280px, 0.7fr) minmax(520px, 1.3fr);", self.styles)
        self.assertIn("grid-column: 2;", self.styles)
        self.assertIn("grid-row: 1;", self.styles)
        self.assertNotIn("rows.slice(0, 6)", self.query_page)
        self.assertNotIn("repeat(auto-fit, minmax(80px, 1fr))", self.styles)
        self.assertNotIn(".source-asset-preview-button:hover .source-asset-preview", self.styles)

    def test_citation_panel_shows_product_evidence_cards_not_debug_blob(self):
        for token in (
            "答案来源",
            "提交问题后，这里展示用于生成答案的来源。",
            "查看来源资料",
            "未命名文档",
            "页码",
            "资料类型",
            "sourceDocumentTitle",
            "formatPageLabel",
            "sourceTypeLabel",
        ):
            self.assertIn(token, self.citations)

        for internal_copy in (">chunk<", ">命中文本<", ">相关度<", ">排序依据<"):
            self.assertNotIn(internal_copy, self.citations)

        for over_strong_copy in (
            "最终命中的证据",
            "引用证据",
            "上游来源",
        ):
            self.assertNotIn(over_strong_copy, self.citations)

        for debug_token in ("raw_json", "source_block_ids", "chunk_id", "citation_id"):
            self.assertNotIn(f">{debug_token}<", self.citations)
        for debug_copy in ("source mapping missing", "raw/source mapping missing"):
            self.assertNotIn(debug_copy, self.citations)
        self.assertNotIn("\ufffd", self.citations)

    def test_citation_panel_uses_backend_evidence_id_without_reference_grouping(self):
        for token in (
            "displayEvidenceId(evidence)",
            "formatPageLabel(evidence.page_idx)",
            "sourceTypeLabel(evidence)",
        ):
            self.assertIn(token, self.citations)
        for grouping_token in ("groupBy", "referenceGroup", "Map<string, EvidenceItem[]>"):
            self.assertNotIn(grouping_token, self.citations)

    def test_citation_panel_prefers_readable_source_title_over_internal_chunk_key(self):
        self.assertIn(
            "const candidates = [evidence.source_title, evidence.source, evidence.title, evidence.document_id];",
            self.citations,
        )
        self.assertIn("#(?:page|chunk)=", self.citations)

    def test_source_verification_dialog_has_mobile_single_column_rule(self):
        self.assertIn(".source-verification-grid", self.styles)
        self.assertIn("grid-template-columns: 1fr;", self.styles)

    def test_usage_events_table_has_bounded_internal_scroll(self):
        self.assertIn(".usage-events-table", self.styles)
        self.assertIn("max-height: 360px;", self.styles)
        self.assertIn("overflow-y: auto;", self.styles)

    def test_answer_inline_evidence_markers_are_rendered_as_buttons_without_duplicate_tail_row(self):
        self.assertIn("renderAnswerTextWithEvidenceLinks", self.query_page)
        self.assertNotIn("{paragraph}\n            {renderEvidenceReferences", self.query_page)
        self.assertNotIn("{bulletText(bullet)}\n                {renderEvidenceReferences", self.query_page)


if __name__ == "__main__":
    unittest.main()
