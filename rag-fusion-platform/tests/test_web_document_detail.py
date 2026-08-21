import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT / "apps" / "web" / "src"


class WebDocumentDetailTest(unittest.TestCase):
    def setUp(self):
        self.detail = (SRC_DIR / "components" / "documents" / "DocumentDetailPanel.tsx").read_text(encoding="utf-8")
        self.chunks = (SRC_DIR / "components" / "documents" / "ChunkPreviewList.tsx").read_text(encoding="utf-8")
        self.citations = (SRC_DIR / "components" / "query" / "CitationPanel.tsx").read_text(encoding="utf-8")
        self.documents_api = (SRC_DIR / "api" / "documents.ts").read_text(encoding="utf-8")
        self.knowledge_bases_page = (SRC_DIR / "pages" / "KnowledgeBasesPage.tsx").read_text(encoding="utf-8")
        self.traceable_chunks = (SRC_DIR / "components" / "ingestion" / "TraceableChunkPanel.tsx").read_text(encoding="utf-8")
        self.readable_text_path = SRC_DIR / "utils" / "readableSourceText.ts"

    def test_document_detail_ui_mount_points_exist(self):
        self.assertIn("文档详情", self.detail)
        self.assertIn("chunk 质量摘要", self.detail)
        self.assertIn("ChunkPreviewList", self.chunks)

    def test_document_detail_fetches_scoped_api(self):
        self.assertIn("getDocument", self.documents_api)
        self.assertIn("getDocumentChunks", self.documents_api)
        self.assertIn("/chunks?q=", self.documents_api)
        indexing_page = (SRC_DIR / "pages" / "IndexingPage.tsx").read_text(encoding="utf-8")
        self.assertIn("getDocument(", indexing_page)
        self.assertIn("getDocumentChunks(", indexing_page)
        self.assertIn("handleSelectDocument", indexing_page)

    def test_citation_panel_renders_user_facing_source_metadata(self):
        self.assertIn("CitationPanel", self.citations)
        self.assertIn("sourceDocumentTitle", self.citations)
        self.assertIn("formatPageLabel", self.citations)
        self.assertIn("sourceTypeLabel", self.citations)
        self.assertNotIn("citationSnippet", self.citations)

    def test_citation_panel_can_open_traceable_source_details(self):
        query_page = (SRC_DIR / "pages" / "QueryPage.tsx").read_text(encoding="utf-8")
        self.assertIn("getCitationSource", query_page)
        self.assertIn("SourceVerificationDialog", query_page)
        self.assertIn("source-verification-dialog", query_page)
        self.assertIn("evidence?.text_passages", query_page)
        self.assertIn("source?.assets?.length", query_page)
        self.assertIn("readableSourceText(passage.text)", query_page)
        self.assertNotIn("source?.source_blocks", query_page)
        self.assertNotIn("source?.chunk", query_page)
        self.assertNotIn("getCitationSource", self.citations)

    def test_chunk_preview_shows_source_and_quality_flags(self):
        self.assertIn("source_name", self.chunks)
        self.assertIn("quality_flags", self.chunks)
        self.assertIn("flags.length", self.chunks)
        self.assertNotIn("质量正常", self.chunks)


    def test_chunk_preview_supports_traceable_chunk_text(self):
        self.assertIn("text?: string", self.documents_api)
        self.assertIn("chunk.content || chunk.text", self.chunks)

    def test_chunk_text_views_use_readable_source_text(self):
        self.assertTrue(self.readable_text_path.exists())
        readable_text = self.readable_text_path.read_text(encoding="utf-8")

        self.assertIn("export function readableSourceText", readable_text)
        self.assertIn("[表格来源]", readable_text)
        self.assertIn("[图片/绘图来源]", readable_text)
        self.assertIn("[公式来源]", readable_text)
        self.assertIn("readableSourceText(chunk.content || chunk.text)", self.chunks)
        self.assertIn("readableSourceText(chunk.text)", self.traceable_chunks)
        self.assertIn("readableSourceText(chunk)", self.knowledge_bases_page)

    def test_knowledge_base_detail_opens_chunk_compare_modal(self):
        self.assertIn("getSourceBlocks", self.knowledge_bases_page)
        self.assertIn("chunkCompareOpen", self.knowledge_bases_page)
        self.assertIn("handleOpenChunkCompare", self.knowledge_bases_page)
        self.assertIn("chunk-compare-button", self.knowledge_bases_page)
        self.assertIn("chunk-compare-dialog", self.knowledge_bases_page)
        self.assertIn('role="dialog"', self.knowledge_bases_page)
        self.assertIn("<SourcePreviewPanel", self.knowledge_bases_page)
        self.assertIn("<TraceableChunkPanel", self.knowledge_bases_page)
        self.assertIn("selectedOriginalId", self.knowledge_bases_page)
        self.assertIn("hoveredOriginalId", self.knowledge_bases_page)
        self.assertIn("hoveredChunkId", self.knowledge_bases_page)
        self.assertIn("linkedChunkIds", self.knowledge_bases_page)
        self.assertNotIn("<section className=\"kb-chunk-detail\">", self.knowledge_bases_page)
        self.assertNotIn("kb-original-contrast", self.knowledge_bases_page)
        self.assertIn("chunkLimit = Math.max(detail.chunk_count || 100, 100)", self.knowledge_bases_page)
        self.assertIn("getDocumentChunks(selectedKnowledgeBaseId, nextDocumentId, \"\", chunkLimit)", self.knowledge_bases_page)


if __name__ == "__main__":
    unittest.main()
