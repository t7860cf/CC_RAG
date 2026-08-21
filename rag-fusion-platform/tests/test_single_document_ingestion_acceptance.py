import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient


MANUAL_ACCEPTANCE_STEPS = """
Real PDF sample directory:
I:\\codex\\本地RAG\\联合治疗-共识推荐+参考文献

1. Start Product API, LightRAG, and Web.
2. Open the document ingestion workflow.
3. Upload one PDF from the sample directory.
4. Verify profile and exactly one recommendation.
5. Click parse preview; verify source blocks and traceable chunks exist.
6. Select a chunk; verify it traces to page/source block.
7. If a table exists, verify table block and table_json/table view.
8. Click confirm index; verify stage, status, and elapsed_seconds.
9. Query document-specific content after indexing completes.
10. Open a citation source; verify chunk/source blocks/assets trace back.
"""


API_DIR = Path(__file__).resolve().parents[1] / "apps" / "api"
sys.path.insert(0, str(API_DIR))

from rag_fusion_api.config import Settings
from rag_fusion_api.main import (
    app,
    get_lightrag_client,
    get_raganything_parser,
    get_settings,
)
from rag_fusion_api.models import QueryResponse, SubmitDocumentResult


class FakeRagAnythingParser:
    def __init__(self):
        self.calls = []

    async def parse_file(self, file_path, output_dir, parser, parse_method):
        self.calls.append(
            {
                "file_path": Path(file_path).name,
                "parser": parser,
                "parse_method": parse_method,
            }
        )
        return {
            "doc_id": "rag-doc-1",
            "content_list": [
                {
                    "type": "text",
                    "text": "Combination therapy consensus recommendation.",
                    "page_idx": 0,
                    "bbox": [10, 20, 100, 40],
                },
                {
                    "type": "table",
                    "table_body": "| Recommendation | Evidence |\n| A | B |",
                    "page_idx": 0,
                    "bbox": [10, 50, 100, 90],
                },
                {
                    "type": "image",
                    "img_caption": ["Figure 1 treatment pathway"],
                    "page_idx": 1,
                    "bbox": [10, 100, 100, 160],
                },
            ],
            "raw": {"parser_kwargs": {"backend": "pipeline"}},
        }


class FakeLightRagClient:
    def __init__(self):
        self.submitted_texts = []
        self.file_sources = []
        self.upload_calls = []

    def insert_texts(self, texts, file_sources):
        self.submitted_texts.extend(texts)
        self.file_sources.extend(file_sources)
        return SubmitDocumentResult(
            document_id="doc-consensus.pdf",
            task_id="index-task-1",
            raw={"status": "accepted"},
        )

    def upload_filename(self, filename, indexing_mode="full", parser=None):
        return filename

    def upload_file(
        self,
        filename,
        content,
        content_type,
        indexing_mode="full",
        parser=None,
    ):
        self.upload_calls.append(
            {
                "filename": filename,
                "content": content,
                "content_type": content_type,
                "indexing_mode": indexing_mode,
            }
        )
        self.submitted_texts.append(filename)
        return SubmitDocumentResult(
            document_id=filename,
            task_id="index-task-1",
            raw={"status": "accepted"},
        )

    def query_data(self, question, mode, top_k):
        if not self.submitted_texts:
            return QueryResponse(answer="", citations=[], raw={"fake_indexed": False})
        return QueryResponse(
            answer="The recommendation cites the indexed table source. [E1]",
            citations=[
                {
                    "evidence_id": "E1",
                    "id": "citation-1",
                    "citation_id": "citation-1",
                    "document_id": "consensus.pdf#chunk-0",
                    "chunk_id": "lightrag-internal-chunk-id",
                    "source_block_ids": ["block-sidecar-1"],
                    "page_idx": 0,
                    "source_type": "lightrag_sidecar",
                    "snippet": "Recommendation Evidence",
                    "score": 0.91,
                }
            ],
            raw={
                "fake_indexed": True,
                "answer": {
                    "evidence_binding_version": "chunk-bindings-v18",
                    "evidence_binding_status": "valid",
                    "invalid_evidence_ids": [],
                },
            },
        )


class SingleDocumentIngestionAcceptanceTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "product.sqlite3"
        self.fake_parser = FakeRagAnythingParser()
        self.fake_lightrag = FakeLightRagClient()

        def settings_override():
            return Settings(product_db_path=str(self.db_path))

        app.dependency_overrides[get_settings] = settings_override
        app.dependency_overrides[get_raganything_parser] = lambda: self.fake_parser
        app.dependency_overrides[get_lightrag_client] = lambda: self.fake_lightrag
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        self.temp_dir.cleanup()

    def test_upload_parse_confirm_query_and_citation_source_are_traceable(self):
        upload = self.client.post(
            "/v1/knowledge-bases/kb-acceptance/ingestion/uploads",
            files={
                "file": (
                    "consensus.pdf",
                    b"%PDF-1.4 fake acceptance pdf bytes",
                    "application/pdf",
                )
            },
        )

        self.assertEqual(upload.status_code, 200, upload.text)
        upload_body = upload.json()
        document_id = upload_body["document_id"]
        profile = upload_body["profile"]

        self.assertFalse(upload_body["duplicate"])
        self.assertEqual(profile["file_type"], "pdf")
        self.assertIsNone(upload_body["recommendation"])

        profile_response = self.client.get(
            f"/v1/knowledge-bases/kb-acceptance/documents/{document_id}/profile"
        )
        self.assertEqual(profile_response.status_code, 200, profile_response.text)
        profile_body = profile_response.json()
        recommendation = profile_body["recommendation"]
        self.assert_unique_recommendation_without_fallback(recommendation)

        early_query = self.client.post(
            "/v1/knowledge-bases/kb-acceptance/query",
            json={"question": "What is the recommendation?", "mode": "hybrid", "top_k": 3},
        )
        self.assertEqual(early_query.status_code, 200, early_query.text)
        self.assertEqual(
            early_query.json()["citations"],
            [],
            "Upload/profile must not index before parse preview and manual confirm.",
        )

        parse_preview = self.client.post(
            f"/v1/knowledge-bases/kb-acceptance/documents/{document_id}/parse-preview"
        )
        self.assertEqual(parse_preview.status_code, 200, parse_preview.text)
        parse_preview_body = parse_preview.json()
        self.assertEqual(self.fake_parser.calls[0]["parser"], recommendation["parser"])
        self.assertEqual(
            self.fake_parser.calls[0]["parse_method"],
            recommendation["parse_method"],
        )
        self.assertEqual(
            self.fake_lightrag.submitted_texts,
            [],
            "Parse preview must not submit chunks to LightRAG.",
        )
        self.assert_task_has_elapsed_seconds(parse_preview_body["task"])

        source_blocks = self.client.get(
            f"/v1/knowledge-bases/kb-acceptance/documents/{document_id}/source-blocks"
        )
        final_chunks_before_index = self.client.get(
            f"/v1/knowledge-bases/kb-acceptance/documents/{document_id}/chunks"
        )
        self.assertEqual(source_blocks.status_code, 200, source_blocks.text)
        self.assertEqual(final_chunks_before_index.status_code, 200, final_chunks_before_index.text)
        self.assertEqual(final_chunks_before_index.json(), [])
        source_block_body = source_blocks.json()
        chunk_body = parse_preview_body["traceable_chunks"]
        self.assertTrue(source_block_body)
        self.assertTrue(chunk_body)
        self.assertTrue(
            any(block["block_type"] == "lightrag_sidecar" for block in source_block_body),
            "Parse preview must preserve a sidecar source block for traceability.",
        )
        self.assert_all_chunks_have_source_blocks(chunk_body)

        table_assets = [
            asset for asset in parse_preview_body["assets"] if asset["asset_type"] == "table"
        ]
        self.assertTrue(table_assets)
        table_asset = self.client.get(
            f"/v1/knowledge-bases/kb-acceptance/documents/{document_id}"
            f"/assets/{table_assets[0]['id']}"
        )
        self.assertEqual(table_asset.status_code, 200, table_asset.text)
        self.assert_table_json_preserved(table_asset.json())

        confirm = self.client.post(
            f"/v1/knowledge-bases/kb-acceptance/documents/{document_id}/confirm-index",
            json={"replace_existing": False},
        )
        self.assertEqual(confirm.status_code, 200, confirm.text)
        self.assert_task_has_elapsed_seconds(confirm.json()["task"])
        self.assertEqual(self.fake_lightrag.file_sources, [])
        self.assertEqual(len(self.fake_lightrag.upload_calls), 1)
        self.assertEqual(self.fake_lightrag.upload_calls[0]["filename"], "consensus.pdf")

        query = self.client.post(
            "/v1/knowledge-bases/kb-acceptance/query",
            json={"question": "What is the recommendation?", "mode": "hybrid", "top_k": 3},
        )
        self.assertEqual(query.status_code, 200, query.text)
        query_body = query.json()
        self.assertTrue(query_body["citations"])
        self.assertEqual(
            query_body["answer"],
            "The recommendation cites the indexed table source. [E1]",
        )
        citation_id = self.extract_citation_id(query_body["citations"][0])

        citation_source = self.client.get(
            f"/v1/knowledge-bases/kb-acceptance/citations/{citation_id}/source"
        )
        self.assertEqual(citation_source.status_code, 200, citation_source.text)
        self.assert_citation_source_is_traceable(citation_source.json(), document_id)

    def assert_unique_recommendation_without_fallback(self, recommendation):
        self.assertEqual(recommendation["parser"], "mineru")
        self.assertEqual(recommendation["parse_method"], "auto")
        self.assertEqual(recommendation["indexing_mode"], "full")
        self.assertIsInstance(recommendation.get("reason"), list)
        self.assertTrue(recommendation["reason"])
        self.assertNotIn("fallback", recommendation)
        self.assertNotIn("alternatives", recommendation)

    def assert_task_has_elapsed_seconds(self, task):
        self.assertIn("stage", task)
        self.assertIn("status", task)
        self.assertIn("elapsed_seconds", task)
        self.assertIsInstance(task["elapsed_seconds"], (int, float))

    def assert_all_chunks_have_source_blocks(self, chunks):
        for chunk in chunks:
            self.assertTrue(
                chunk.get("source_block_ids"),
                f"Chunk {chunk.get('id')} must keep source_block_ids.",
            )

    def assert_table_json_preserved(self, asset):
        self.assertEqual(asset["asset_type"], "table")
        table_json = asset.get("table_json") or asset.get("table")
        self.assertIsInstance(table_json, dict)
        self.assertTrue(table_json.get("rows"))
        self.assertTrue(table_json.get("source_block_id"))

    def extract_citation_id(self, citation):
        citation_id = citation.get("citation_id") or citation.get("id")
        self.assertTrue(
            citation_id,
            "Query citations must expose an id/citation_id for source traceback.",
        )
        return citation_id

    def assert_citation_source_is_traceable(self, source, document_id):
        self.assertEqual(source["document_id"], document_id)
        self.assertEqual(source["chunk"]["id"], "chunk-sidecar-1")
        self.assertEqual(source["chunk"]["source_block_ids"], ["block-sidecar-1"])
        self.assertTrue(source["source_blocks"])
        self.assertIn("block-sidecar-1", [block["id"] for block in source["source_blocks"]])
        self.assertTrue(source["assets"])
        table_asset = next(asset for asset in source["assets"] if asset["asset_type"] == "table")
        self.assert_table_json_preserved(table_asset)
        self.assertEqual(source["preview"]["page_idx"], 0)
        self.assertIn("block-sidecar-1", source["preview"]["highlight_block_ids"])


if __name__ == "__main__":
    unittest.main()
