import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT / "apps" / "web" / "src"


class WebFileUploadTest(unittest.TestCase):
    def test_indexing_page_preserves_upload_and_text_ingestion_controls(self):
        source = (SRC_DIR / "pages" / "IndexingPage.tsx").read_text(encoding="utf-8")
        api = (SRC_DIR / "api" / "indexing.ts").read_text(encoding="utf-8")

        self.assertIn("文件入库", source)
        self.assertIn("文本入库", source)
        self.assertIn("quick", source)
        self.assertIn("full", source)
        self.assertIn("new FormData()", api)
        self.assertIn("/documents/files", api)
        self.assertIn('formData.append("indexing_mode"', api)
        self.assertIn("recoverTasks", api)
        self.assertIn("/tasks/recover", api)

    def test_indexing_page_wires_upload_text_documents_and_chunks(self):
        source = (SRC_DIR / "pages" / "IndexingPage.tsx").read_text(encoding="utf-8")

        for token in (
            'type="file"',
            'value={textContent}',
            'value={sourceName}',
            'value={indexingMode}',
            "handleUploadFile",
            "onClick={handleUploadFile}",
            "handleInsertTexts",
            "onClick={handleInsertTexts}",
            "uploadFile(",
            "insertTexts(",
            "listDocuments(",
            "getDocument(",
            "getDocumentChunks(",
            "setDocuments",
            "setSelectedDocument",
            "setChunks",
        ):
            self.assertIn(token, source)

    def test_document_parsing_page_wires_real_content_list_parse_flow(self):
        source = (SRC_DIR / "pages" / "DocumentParsingPage.tsx").read_text(encoding="utf-8")
        api = (SRC_DIR / "api" / "parsing.ts").read_text(encoding="utf-8")

        for token in (
            'type="file"',
            "parseMethod",
            "parserName",
            "handleParseDocument",
            "onClick={handleParseDocument}",
            "parseDocument(",
            "content_type_counts",
            "preview_blocks",
            "content_list block 统计",
            "抽样预览",
        ):
            self.assertIn(token, source)

        self.assertIn("new FormData()", api)
        self.assertIn("/documents/parse", api)
        self.assertIn('formData.append("file"', api)
        self.assertIn('formData.append("parse_method"', api)
        self.assertIn("export type ParseDocumentResponse", api)

    def test_document_list_uses_readable_status_badges_without_breaking_buttons(self):
        source = (SRC_DIR / "pages" / "IndexingPage.tsx").read_text(encoding="utf-8")
        layout = (SRC_DIR / "styles" / "layout.css").read_text(encoding="utf-8")

        self.assertIn("formatStatusLabel", source)
        self.assertIn('className="status-badge"', source)
        self.assertIn("formatStatusLabel(document.status)", source)
        self.assertIn("onClick={() => handleSelectDocument(document.id)}", source)
        self.assertIn(".compact-list li", layout)
        self.assertIn(".status-badge", layout)


if __name__ == "__main__":
    unittest.main()
