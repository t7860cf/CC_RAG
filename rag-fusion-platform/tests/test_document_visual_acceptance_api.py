import sys
import tempfile
import unittest
import json
from pathlib import Path

from fastapi.testclient import TestClient


API_DIR = Path(__file__).resolve().parents[1] / "apps" / "api"
sys.path.insert(0, str(API_DIR))

from rag_fusion_api.config import Settings
from rag_fusion_api.main import app, get_lightrag_client, get_settings
from rag_fusion_api.models import QueryResponse
from rag_fusion_api.store import ProductStore


class DocumentVisualAcceptanceApiTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "product.sqlite3"
        self.workspace_root = Path(self.temp_dir.name) / "workspaces"

        def settings_override():
            return Settings(
                product_db_path=str(self.db_path),
                lightrag_workspace_runtime_root=str(self.workspace_root),
            )

        app.dependency_overrides[get_settings] = settings_override
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        self.temp_dir.cleanup()

    def test_document_detail_returns_latest_task_and_metadata(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-1", "Doc 1", "doc-1.pdf", "failed", last_error="parse failed")
        store.record_task("task-1", "kb-a", "doc-1", "failed", "ingestion_full")

        response = self.client.get("/v1/knowledge-bases/kb-a/documents/doc-1")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["id"], "doc-1")
        self.assertEqual(body["last_error"], "parse failed")
        self.assertEqual(body["latest_task_id"], "task-1")

    def test_document_detail_is_knowledge_base_scoped(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-1", "Doc 1", "doc-1.pdf", "processed")

        response = self.client.get("/v1/knowledge-bases/kb-b/documents/doc-1")

        self.assertEqual(response.status_code, 404)

    def test_document_chunks_support_limit_offset_and_query(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-1", "Doc 1", "doc-1.md", "processed")
        store.replace_document_chunks(
            "kb-a",
            "doc-1",
            [
                {"chunk_index": 0, "content": "alpha", "source_name": "doc-1.md"},
                {"chunk_index": 1, "content": "beta", "source_name": "doc-1.md"},
            ],
        )

        response = self.client.get("/v1/knowledge-bases/kb-a/documents/doc-1/chunks?q=beta&limit=5&offset=0")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()[0]["content"], "beta")

    def test_document_detail_returns_chunk_quality_summary(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-1", "Doc 1", "doc-1.md", "processed")
        store.replace_document_chunks(
            "kb-a",
            "doc-1",
            [
                {"chunk_index": 0, "content": "short", "source_name": "doc-1.md"},
                {"chunk_index": 1, "content": "x" * 1301, "source_name": "doc-1.md"},
                {
                    "chunk_index": 2,
                    "content": "References\n[1] Alpha\n[2] Beta",
                    "source_name": "doc-1.md",
                },
            ],
        )

        response = self.client.get("/v1/knowledge-bases/kb-a/documents/doc-1")

        self.assertEqual(response.status_code, 200)
        quality = response.json()["chunk_quality"]
        self.assertEqual(quality["total_chunks"], 3)
        self.assertEqual(quality["short_chunks"], 1)
        self.assertEqual(quality["long_chunks"], 1)
        self.assertEqual(quality["possible_noise_chunks"], 1)
        self.assertTrue(quality["warnings"])

    def test_document_detail_quality_summary_does_not_use_preview_traceable_chunks_after_indexing(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-1", "Doc 1", "doc-1.pdf", "indexed")
        store.replace_traceable_chunks(
            "kb-a",
            "doc-1",
            [
                {
                    "id": "chunk-text-1",
                    "chunk_index": 0,
                    "text": (
                        "Traceable paragraph with enough useful medical content for review. "
                        "It should be long enough to avoid the short chunk quality flag."
                    ),
                    "source_type": "text",
                    "source_block_ids": ["block-text-1"],
                    "page_start": 1,
                    "page_end": 1,
                },
                {
                    "id": "chunk-text-2",
                    "chunk_index": 1,
                    "text": "short",
                    "source_type": "text",
                    "source_block_ids": ["block-text-2"],
                    "page_start": 1,
                    "page_end": 1,
                },
            ],
        )

        response = self.client.get("/v1/knowledge-bases/kb-a/documents/doc-1")

        self.assertEqual(response.status_code, 200)
        quality = response.json()["chunk_quality"]
        self.assertEqual(quality["total_chunks"], 0)
        self.assertEqual(quality["average_chars"], 0)
        self.assertEqual(quality["short_chunks"], 0)

    def test_document_chunks_do_not_fallback_to_preview_traceable_chunks_after_indexing(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-1", "Doc 1", "doc-1.pdf", "indexed")
        store.replace_traceable_chunks(
            "kb-a",
            "doc-1",
            [
                {
                    "id": "preview-chunk-1",
                    "chunk_index": 0,
                    "text": "preview-only text must not appear as final chunk",
                    "source_type": "lightrag_sidecar",
                    "source_block_ids": ["block-preview-1"],
                    "page_start": 0,
                    "page_end": 0,
                }
            ],
        )

        response = self.client.get("/v1/knowledge-bases/kb-a/documents/doc-1/chunks")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

    def test_document_detail_quality_summary_ignores_parse_preview_chunks_before_indexing(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-1", "Doc 1", "doc-1.pdf", "preview_ready")
        store.replace_traceable_chunks(
            "kb-a",
            "doc-1",
            [
                {
                    "id": "chunk-text-1",
                    "chunk_index": 0,
                    "text": "preview only",
                    "source_type": "text",
                    "source_block_ids": ["block-text-1"],
                    "page_start": 0,
                    "page_end": 0,
                }
            ],
        )

        response = self.client.get("/v1/knowledge-bases/kb-a/documents/doc-1")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["chunk_quality"]["total_chunks"], 0)

    def test_document_detail_quality_summary_covers_more_than_first_page_of_chunks(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-1", "Doc 1", "doc-1.md", "processed")
        store.replace_document_chunks(
            "kb-a",
            "doc-1",
            [
                {
                    "chunk_index": index,
                    "content": "normal text " * 10,
                    "source_name": "doc-1.md",
                }
                for index in range(100)
            ]
            + [
                {
                    "chunk_index": 100,
                    "content": "References\n[1] Alpha\n[2] Beta",
                    "source_name": "doc-1.md",
                }
            ],
        )

        response = self.client.get("/v1/knowledge-bases/kb-a/documents/doc-1")

        self.assertEqual(response.status_code, 200)
        quality = response.json()["chunk_quality"]
        self.assertEqual(quality["total_chunks"], 101)
        self.assertEqual(quality["possible_noise_chunks"], 1)

    def test_document_chunks_return_quality_flags(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-1", "Doc 1", "doc-1.md", "processed")
        store.replace_document_chunks(
            "kb-a",
            "doc-1",
            [{"chunk_index": 0, "content": "short", "source_name": "doc-1.md"}],
        )

        response = self.client.get("/v1/knowledge-bases/kb-a/documents/doc-1/chunks")

        self.assertEqual(response.status_code, 200)
        self.assertIn("quality_flags", response.json()[0])
        self.assertIn("short", response.json()[0]["quality_flags"])

    def test_document_chunks_do_not_expose_parse_preview_chunks_before_indexing(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-1", "Doc 1", "doc-1.pdf", "preview_ready")
        store.replace_traceable_chunks(
            "kb-a",
            "doc-1",
            [
                {
                    "id": "chunk-sidecar-1",
                    "chunk_index": 0,
                    "text": "preview only",
                    "source_type": "lightrag_sidecar",
                    "source_block_ids": ["block-1"],
                    "page_start": 0,
                    "page_end": 0,
                }
            ],
        )

        response = self.client.get("/v1/knowledge-bases/kb-a/documents/doc-1/chunks")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

    def test_document_chunks_prefer_lightrag_final_text_chunks_when_workspace_kv_exists(self):
        store = ProductStore(self.db_path)
        backend = store.ensure_lightrag_backend("kb-a", "http://127.0.0.1:9621", 9630)
        store.record_document("kb-a", "doc-1", "Doc 1", "doc-final.pdf", "indexed")
        storage_dir = Path(self.temp_dir.name) / "workspaces" / backend["workspace"] / "storage" / backend["workspace"]
        storage_dir.mkdir(parents=True)
        (storage_dir / "kv_store_doc_status.json").write_text(
            json.dumps(
                {
                    "doc-lightrag": {
                        "file_path": "doc-final.pdf",
                        "chunks_count": 2,
                        "chunks_list": ["chunk-final-1", "chunk-final-2"],
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (storage_dir / "kv_store_text_chunks.json").write_text(
            json.dumps(
                {
                    "chunk-final-1": {
                        "content": "final chunk alpha",
                        "tokens": 12,
                        "chunk_order_index": 0,
                        "full_doc_id": "doc-lightrag",
                        "file_path": "doc-final.pdf",
                        "sidecar": {"refs": [{"id": "block-final-1"}]},
                    },
                    "chunk-final-2": {
                        "content": "final chunk beta",
                        "tokens": 9,
                        "chunk_order_index": 1,
                        "full_doc_id": "doc-lightrag",
                        "file_path": "doc-final.pdf",
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        response = self.client.get("/v1/knowledge-bases/kb-a/documents/doc-1/chunks")

        self.assertEqual(response.status_code, 200)
        chunks = response.json()
        self.assertEqual([chunk["id"] for chunk in chunks], ["chunk-final-1", "chunk-final-2"])
        self.assertEqual(chunks[0]["text"], "final chunk alpha")
        self.assertEqual(chunks[0]["source_type"], "lightrag_final")
        self.assertEqual(chunks[0]["source_block_ids"], ["block-final-1"])

    def test_lightrag_final_chunks_map_sidecar_refs_to_product_source_blocks(self):
        store = ProductStore(self.db_path)
        backend = store.ensure_lightrag_backend("kb-a", "http://127.0.0.1:9621", 9630)
        store.record_document("kb-a", "doc-1", "Doc 1", "doc-final.pdf", "indexed")
        store.replace_source_blocks(
            "kb-a",
            "doc-1",
            [
                {
                    "id": "block-sidecar-1",
                    "block_index": 0,
                    "page_idx": 0,
                    "block_type": "lightrag_sidecar",
                    "text": "final source text",
                    "raw": {
                        "sidecar_blockid": "block-final-1",
                        "positions": [
                            {"type": "bbox", "anchor": "1", "range": [10, 20, 30, 40]},
                            {"type": "bbox", "anchor": "1", "range": [50, 60, 70, 80]},
                        ],
                    },
                }
            ],
        )
        parsed_dir = (
            Path(self.temp_dir.name)
            / "workspaces"
            / backend["workspace"]
            / "inputs"
            / backend["workspace"]
            / "__parsed__"
            / "doc-final.pdf.parsed"
        )
        parsed_dir.mkdir(parents=True)
        (parsed_dir / "doc-final.blocks.jsonl").write_text(
            "\n".join(
                [
                    json.dumps(
                        {
                            "type": "content",
                            "blockid": "block-final-1",
                            "content": "final source text",
                            "positions": [{"type": "bbox", "anchor": "1", "range": [10, 20, 30, 40]}],
                        }
                    ),
                    json.dumps(
                        {
                            "type": "content",
                            "blockid": "block-final-2",
                            "content": "continued source text",
                            "positions": [{"type": "bbox", "anchor": "1", "range": [50, 60, 70, 80]}],
                        }
                    ),
                ]
            ),
            encoding="utf-8",
        )
        storage_dir = Path(self.temp_dir.name) / "workspaces" / backend["workspace"] / "storage" / backend["workspace"]
        storage_dir.mkdir(parents=True)
        (storage_dir / "kv_store_doc_status.json").write_text(
            json.dumps(
                {
                    "doc-lightrag": {
                        "file_path": "doc-final.pdf",
                        "chunks_count": 1,
                        "chunks_list": ["chunk-final-1"],
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (storage_dir / "kv_store_text_chunks.json").write_text(
            json.dumps(
                {
                    "chunk-final-1": {
                        "content": "final chunk alpha",
                        "tokens": 12,
                        "chunk_order_index": 0,
                        "full_doc_id": "doc-lightrag",
                        "file_path": "doc-final.pdf",
                        "sidecar": {"refs": [{"id": "block-final-1"}, {"id": "block-final-2"}]},
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        response = self.client.get("/v1/knowledge-bases/kb-a/documents/doc-1/chunks")

        self.assertEqual(response.status_code, 200)
        chunks = response.json()
        self.assertEqual(chunks[0]["source_block_ids"], ["block-sidecar-1"])
        self.assertEqual(chunks[0]["lightrag_source_block_ids"], ["block-final-1", "block-final-2"])

    def test_document_chunks_ignore_stale_failed_doc_status_title_match(self):
        store = ProductStore(self.db_path)
        backend = store.ensure_lightrag_backend("kb-a", "http://127.0.0.1:9621", 9630)
        store.record_document("kb-a", "doc-1", "Original Report.pdf", "doc-1.pdf", "indexed")
        storage_dir = Path(self.temp_dir.name) / "workspaces" / backend["workspace"] / "storage" / backend["workspace"]
        storage_dir.mkdir(parents=True)
        (storage_dir / "kv_store_doc_status.json").write_text(
            json.dumps(
                {
                    "old-failed-doc": {
                        "status": "failed",
                        "file_path": "Original Report.pdf",
                        "chunks_count": 0,
                        "chunks_list": [],
                    },
                    "current-processed-doc": {
                        "status": "processed",
                        "file_path": "doc-1.pdf",
                        "chunks_count": 1,
                        "chunks_list": ["chunk-current-1"],
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (storage_dir / "kv_store_text_chunks.json").write_text(
            json.dumps(
                {
                    "chunk-current-1": {
                        "content": "current final chunk",
                        "tokens": 8,
                        "chunk_order_index": 0,
                        "full_doc_id": "current-processed-doc",
                        "file_path": "doc-1.pdf",
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        response = self.client.get("/v1/knowledge-bases/kb-a/documents/doc-1/chunks")

        self.assertEqual(response.status_code, 200)
        chunks = response.json()
        self.assertEqual([chunk["id"] for chunk in chunks], ["chunk-current-1"])
        self.assertEqual(chunks[0]["text"], "current final chunk")

    def test_document_index_diagnostics_explains_final_chunk_merging_from_sidecar_refs(self):
        store = ProductStore(self.db_path)
        backend = store.ensure_lightrag_backend("kb-a", "http://127.0.0.1:9621", 9630)
        store.record_document("kb-a", "doc-1", "Doc 1", "doc-final.pdf", "indexed")
        workspace = backend["workspace"]
        storage_dir = Path(self.temp_dir.name) / "workspaces" / workspace / "storage" / workspace
        storage_dir.mkdir(parents=True)
        (storage_dir / "kv_store_doc_status.json").write_text(
            json.dumps(
                {
                    "doc-lightrag": {
                        "file_path": "doc-final.pdf",
                        "chunks_count": 1,
                        "chunks_list": ["chunk-final-1"],
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (storage_dir / "kv_store_text_chunks.json").write_text(
            json.dumps(
                {
                    "chunk-final-1": {
                        "content": "merged final chunk",
                        "tokens": 300,
                        "chunk_order_index": 0,
                        "full_doc_id": "doc-lightrag",
                        "file_path": "doc-final.pdf",
                        "sidecar": {
                            "refs": [
                                {"id": "block-1"},
                                {"id": "block-2"},
                                {"id": "block-3"},
                            ]
                        },
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        parsed_dir = (
            Path(self.temp_dir.name)
            / "workspaces"
            / workspace
            / "inputs"
            / workspace
            / "__parsed__"
            / "doc-final.pdf.parsed"
        )
        parsed_dir.mkdir(parents=True)
        (parsed_dir / "doc-final.blocks.jsonl").write_text(
            "\n".join(
                json.dumps(row, ensure_ascii=False)
                for row in [
                    {"type": "meta", "format": "lightrag"},
                    {
                        "type": "content",
                        "blockid": "block-1",
                        "heading": "Section A",
                        "level": 2,
                        "parent_headings": ["Doc 1"],
                        "content": "## Section A\nAlpha",
                    },
                    {
                        "type": "content",
                        "blockid": "block-2",
                        "heading": "Section B",
                        "level": 2,
                        "parent_headings": ["Doc 1"],
                        "content": "## Section B\nBeta",
                    },
                    {
                        "type": "content",
                        "blockid": "block-3",
                        "heading": "Section C",
                        "level": 2,
                        "parent_headings": ["Doc 1"],
                        "content": "## Section C\nGamma",
                    },
                ]
            ),
            encoding="utf-8",
        )
        raw_dir = parsed_dir.parent / "doc-final.pdf.mineru_raw"
        raw_dir.mkdir(parents=True)
        (raw_dir / "content_list.json").write_text(
            json.dumps(
                [
                    {"type": "text", "text": "Section A", "text_level": 2},
                    {"type": "text", "text": "Section B", "text_level": 2},
                    {"type": "text", "text": "Section C", "text_level": 2},
                ],
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (raw_dir / "full.md").write_text("# Section A\n\nAlpha", encoding="utf-8")
        (raw_dir / "middle.json").write_text('{"pdf_info":[]}', encoding="utf-8")
        (raw_dir / "layout.pdf").write_bytes(b"%PDF-1.4 layout")
        (raw_dir / "content_list_v2.json").write_text("[]", encoding="utf-8")

        response = self.client.get("/v1/knowledge-bases/kb-a/documents/doc-1/index-diagnostics")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["raw_bundle"]["content_list_count"], 3)
        self.assertEqual(
            body["raw_bundle"]["files"],
            {
                "content_list.json": True,
                "content_list_v2.json": True,
                "full.md": True,
                "middle.json": True,
                "layout.pdf": True,
            },
        )
        self.assertEqual(body["raw_bundle"]["heading_count"], 3)
        self.assertEqual(
            [item["text"] for item in body["raw_bundle"]["heading_items"]],
            ["Section A", "Section B", "Section C"],
        )
        self.assertEqual(body["final_chunks"]["chunk_count"], 1)
        self.assertEqual(body["final_chunks"]["max_refs_per_chunk"], 3)
        self.assertEqual(
            body["final_chunks"]["chunks"][0]["source_block_ids"],
            ["block-1", "block-2", "block-3"],
        )
        self.assertEqual(
            [block["heading"] for block in body["final_chunks"]["chunks"][0]["source_blocks"]],
            ["Section A", "Section B", "Section C"],
        )
        self.assertEqual(body["sidecar"]["block_count"], 3)
        self.assertEqual(body["sidecar"]["level_counts"], {"2": 3})
        self.assertEqual(body["structure_analysis"]["status"], "collapsed")
        self.assertEqual(
            body["structure_analysis"]["likely_cause"],
            "sidecar_structure_too_flat_for_lightrag_p_chunker",
        )
        self.assertEqual(body["structure_analysis"]["next_step"], "repair_adapter_structure_mapping")
        self.assertIn("raw_headings_single_level", body["structure_analysis"]["signals"])
        self.assertIn("sidecar_blocks_single_level", body["structure_analysis"]["signals"])
        self.assertIn("final_chunks_merge_sidecar_blocks", body["structure_analysis"]["signals"])
        self.assertIn("final_chunks_merge_multiple_sidecar_blocks", body["warnings"])
        self.assertIn("sidecar_blocks_share_single_level", body["warnings"])
        self.assertIn("sidecar_blocks_share_single_level_and_parent", body["warnings"])

    def test_document_detail_quality_summary_prefers_lightrag_final_chunks(self):
        store = ProductStore(self.db_path)
        backend = store.ensure_lightrag_backend("kb-a", "http://127.0.0.1:9621", 9630)
        store.record_document("kb-a", "doc-1", "Doc 1", "doc-final.pdf", "indexed")
        store.replace_traceable_chunks(
            "kb-a",
            "doc-1",
            [
                {
                    "id": "preview-chunk-1",
                    "chunk_index": 0,
                    "text": "preview only",
                    "source_type": "lightrag_sidecar",
                    "source_block_ids": ["block-preview-1"],
                }
            ],
        )
        storage_dir = Path(self.temp_dir.name) / "workspaces" / backend["workspace"] / "storage" / backend["workspace"]
        storage_dir.mkdir(parents=True)
        (storage_dir / "kv_store_doc_status.json").write_text(
            json.dumps(
                {
                    "doc-lightrag": {
                        "file_path": "doc-final.pdf",
                        "chunks_count": 2,
                        "chunks_list": ["chunk-final-1", "chunk-final-2"],
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (storage_dir / "kv_store_text_chunks.json").write_text(
            json.dumps(
                {
                    "chunk-final-1": {
                        "content": "final chunk alpha",
                        "tokens": 12,
                        "chunk_order_index": 0,
                        "full_doc_id": "doc-lightrag",
                        "file_path": "doc-final.pdf",
                    },
                    "chunk-final-2": {
                        "content": "final chunk beta",
                        "tokens": 9,
                        "chunk_order_index": 1,
                        "full_doc_id": "doc-lightrag",
                        "file_path": "doc-final.pdf",
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        response = self.client.get("/v1/knowledge-bases/kb-a/documents/doc-1")

        self.assertEqual(response.status_code, 200)
        quality = response.json()["chunk_quality"]
        self.assertEqual(quality["total_chunks"], 2)
        self.assertNotEqual(quality["average_chars"], len("preview only"))

    def test_query_response_returns_debug_summary_without_full_raw_expansion(self):
        class FakeClient:
            def query_data(self, question, mode, top_k):
                return QueryResponse(
                    answer="generated answer [E1][E2]",
                    citations=[
                        {
                            "evidence_id": "E1",
                            "document_id": "doc-1",
                            "chunk_id": "chunk-1",
                            "title": "Doc 1",
                            "snippet": "alpha",
                            "score": 0.8,
                        },
                        {
                            "evidence_id": "E2",
                            "document_id": "doc-2",
                            "chunk_id": "chunk-2",
                            "title": "Doc 2",
                            "snippet": None,
                            "score": None,
                        },
                    ],
                    raw={
                        "answer": {
                            "response": "generated answer [E1][E2]",
                            "other": "...",
                            "evidence_binding_version": "chunk-bindings-v18",
                            "evidence_binding_status": "valid",
                            "invalid_evidence_ids": [],
                        },
                        "data": {
                            "status": "success",
                            "data": {"chunks": [{"id": "chunk-1"}, {"id": "chunk-2"}]},
                        },
                    },
                )

        app.dependency_overrides[get_lightrag_client] = lambda: FakeClient()

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "question", "mode": "hybrid", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200)
        debug = response.json()["debug"]
        self.assertEqual(debug["question"], "question")
        self.assertEqual(debug["mode"], "hybrid")
        self.assertEqual(debug["top_k"], 5)
        self.assertTrue(debug["answer_present"])
        self.assertEqual(debug["citation_count"], 2)
        self.assertEqual(debug["citations_with_snippet"], 1)
        self.assertEqual(
            debug["raw_summary"]["answer_keys"],
            [
                "evidence_binding_status",
                "evidence_binding_version",
                "invalid_evidence_ids",
                "other",
                "response",
            ],
        )
        self.assertEqual(debug["raw_summary"]["data_keys"], ["data", "status"])
        self.assertEqual(debug["raw_summary"]["data_chunk_count"], 2)
        self.assertNotIn("raw", debug)


if __name__ == "__main__":
    unittest.main()
