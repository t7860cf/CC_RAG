import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "run-single-document-ingestion-e2e.ps1"


class SingleDocumentIngestionE2EScriptTest(unittest.TestCase):
    def test_script_exists_and_targets_single_document_workflow(self):
        self.assertTrue(SCRIPT.exists(), "single-document e2e script is missing")
        script = SCRIPT.read_text(encoding="utf-8")

        for token in (
            "/ingestion/uploads",
            "/parse-preview",
            "/source-blocks",
            "/chunks",
            "/confirm-index",
            "/query",
            "/citations/",
            "sourceBlockCount",
            "traceableChunkCount",
            "citationSourceTraceable",
            "ConvertTo-Json",
        ):
            self.assertIn(token, script)

    def test_script_uses_product_api_and_real_runtime_configuration(self):
        script = SCRIPT.read_text(encoding="utf-8")

        for token in (
            "RAG_FUSION_DB_PATH",
            "RAG_ANYTHING_ROOT",
            "LIGHTRAG_SERVER_ROOT",
            "MINERU_PIPELINE_MODEL_DIR",
            "FTLANG_SMALL_MODEL",
            "Wait-HttpOk",
        ):
            self.assertIn(token, script)

        self.assertNotIn("/documents/texts", script)
        self.assertNotIn("/documents/upload", script)

    def test_script_prefers_real_acceptance_pdf_directory(self):
        script = SCRIPT.read_text(encoding="utf-8")

        for token in ("preferredSampleName", "0x8054", "0x53c2", "0x732e"):
            self.assertIn(token, script)
        self.assertIn("preferredSampleDir", script)

    def test_script_asserts_profile_recommendation_and_task_observability(self):
        script = SCRIPT.read_text(encoding="utf-8")

        for token in (
            "profileFileType",
            'profileFileType -ne "pdf"',
            "recommendationParser",
            "recommendationParseMethod",
            "recommendationIndexingMode",
            "Upload recommendation is missing required fields",
            "parseTaskStatus",
            "parseTaskElapsedSeconds",
            "parseTaskError",
            "Update-ParseTaskSummary",
            "-TimeoutSec 1800",
            "indexTaskElapsedSeconds",
            "indexTaskError",
            "indexPolls",
        ):
            self.assertIn(token, script)

    def test_script_records_table_asset_and_citation_source_statistics(self):
        script = SCRIPT.read_text(encoding="utf-8")

        for token in (
            "tableBlockCount",
            "tableAssetCount",
            "imageAssetCount",
            "sourceBlockTypeCounts",
            "citationSourceBlockCount",
            "citationSourceAssetCount",
            "citationSourceTableAssetCount",
            "citationSourcePageIdx",
            "Citation source did not return a preview page",
            "Table source blocks were found but no table assets were preserved",
        ):
            self.assertIn(token, script)


if __name__ == "__main__":
    unittest.main()
