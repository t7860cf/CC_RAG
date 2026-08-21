from hashlib import sha256
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


API_DIR = Path(__file__).resolve().parents[1] / "apps" / "api"
sys.path.insert(0, str(API_DIR))

from rag_fusion_api.config import Settings, load_settings
from rag_fusion_api.lifecycle import verify_lightrag_document_deleted
from rag_fusion_api.lightrag_client import DeleteDocumentResult, LightRagClientError, LightRagHttpClient


class FakeLightRagClient(LightRagHttpClient):
    def __init__(self, settings=None):
        super().__init__(settings or Settings())
        self.calls = []
        self.multipart_calls = []

    def _request_json(self, method, path, body=None):
        self.calls.append((method, path, body))
        if path == "/documents/texts":
            return {"status": "success", "track_id": "insert-123"}
        if path == "/documents/pipeline_status":
            return {
                "busy": True,
                "latest_message": "indexing",
                "docs": 2,
                "cur_batch": 1,
                "batchs": 2,
            }
        if path == "/documents/track_status/insert-123":
            return {
                "track_id": "insert-123",
                "total_count": 1,
                "documents": [{"status": "PROCESSED"}],
            }
        if path == "/documents/reprocess_failed":
            return {"status": "reprocessing_started", "track_id": ""}
        if path == "/documents/delete_document":
            return {"status": "deletion_started", "message": "Deletion scheduled"}
        if path == "/documents":
            return {
                "statuses": {
                    "processed": [
                        {"id": "doc-1", "status": "processed", "metadata": {}}
                    ]
                }
            }
        if path == "/query/data":
            return {
                "status": "success",
                "data": {
                    "chunks": [
                        {
                            "id": "chunk-1",
                            "file_path": "kb/demo.txt",
                            "content": "demo content",
                            "score": 0.8,
                        }
                    ]
                },
            }
        if path == "/query":
            return {
                "response": "generated answer [E1]",
                "evidence_binding_version": "chunk-bindings-v18",
                "evidence_binding_status": "valid",
                "invalid_evidence_ids": [],
                "document_coverage": {
                    "requested": ["kb/demo.txt"],
                    "matched": ["kb/demo.txt"],
                    "missing": [],
                    "status": "complete",
                },
                "evidence_bindings": [
                    {
                        "evidence_id": "E1",
                        "chunk_id": "chunk-1",
                        "reference_id": "1",
                        "file_path": "kb/demo.txt",
                    }
                ],
                "data": {
                    "chunks": [
                        {
                            "reference_id": "1",
                            "chunk_id": "chunk-1",
                            "file_path": "kb/demo.txt",
                            "content": "demo content",
                            "score": 0.8,
                        }
                    ],
                    "references": [
                        {
                            "reference_id": "1",
                            "file_path": "kb/demo.txt",
                        }
                    ],
                },
                "references": [
                    {
                        "reference_id": "1",
                        "file_path": "kb/demo.txt",
                        "content": ["demo content"],
                    }
                ],
            }
        return {}

    def _request_multipart_json(self, method, path, filename, content, content_type):
        self.multipart_calls.append((method, path, filename, content, content_type))
        return {"status": "success", "track_id": "upload-123"}


class CapturingMultipartClient(LightRagHttpClient):
    def __init__(self, settings=None):
        super().__init__(settings or Settings())
        self.request_data = b""

    def _send_json_request(self, method, path, data, headers):
        self.request_data = data or b""
        return {"status": "success", "track_id": "upload-123"}


class LightRagClientMappingTest(unittest.TestCase):
    def test_default_request_timeout_allows_long_queries(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(load_settings().request_timeout_seconds, 180.0)

    def test_load_settings_defaults_dashscope_native_rerank_to_aliyun_when_key_configured(self):
        with patch.dict(
            "os.environ",
            {
                "RERANK_BINDING_API_KEY": "rerank-key",
            },
            clear=True,
        ):
            settings = load_settings()

        self.assertEqual(settings.rerank_binding, "aliyun")
        self.assertEqual(settings.rerank_model, "qwen3-rerank")
        self.assertEqual(settings.rerank_api_key, "rerank-key")
        self.assertEqual(
            settings.rerank_binding_host,
            "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank",
        )

    def test_load_settings_accepts_product_vlm_switch(self):
        with patch.dict(
            "os.environ",
            {"RAG_FUSION_VLM_PROCESS_ENABLE": "true"},
            clear=True,
        ):
            settings = load_settings()

        self.assertTrue(settings.lightrag_vlm_process_enable)

    def test_load_settings_accepts_lightrag_native_aliyun_rerank_env(self):
        with patch.dict(
            "os.environ",
            {
                "RERANK_BINDING": "aliyun",
                "RERANK_MODEL": "qwen3-rerank",
                "RERANK_BINDING_API_KEY": "rerank-key",
                "RERANK_BINDING_HOST": "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank",
                "MIN_RERANK_SCORE": "0.25",
            },
            clear=True,
        ):
            settings = load_settings()

        self.assertEqual(settings.rerank_binding, "aliyun")
        self.assertEqual(settings.rerank_model, "qwen3-rerank")
        self.assertEqual(settings.rerank_api_key, "rerank-key")
        self.assertEqual(
            settings.rerank_binding_host,
            "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank",
        )
        self.assertEqual(settings.min_rerank_score, 0.25)

    def test_load_settings_rejects_unsupported_lightrag_native_rerank_binding(self):
        with patch.dict("os.environ", {"RERANK_BINDING": "openai-compatible"}, clear=True):
            with self.assertRaisesRegex(ValueError, "Unsupported RERANK_BINDING"):
                load_settings()

    @patch("rag_fusion_api.lightrag_client.urlopen", side_effect=TimeoutError("timed out"))
    def test_request_timeout_maps_to_client_error(self, _urlopen):
        client = LightRagHttpClient(Settings())

        with self.assertRaisesRegex(LightRagClientError, "timed out"):
            client.get_pipeline_status()

    def test_insert_texts_maps_to_lightrag_payload(self):
        client = FakeLightRagClient()

        result = client.insert_texts(["hello"], ["kb/demo.txt"])

        self.assertEqual(result.task_id, "insert-123")
        self.assertEqual(
            client.calls[0],
            ("POST", "/documents/texts", {"texts": ["hello"], "file_sources": ["kb/demo.txt"]}),
        )

    def test_upload_file_maps_to_lightrag_multipart_endpoint(self):
        client = FakeLightRagClient()

        result = client.upload_file("demo.md", b"# Demo", "text/markdown")

        self.assertEqual(result.document_id, "demo.md")
        self.assertEqual(result.task_id, "upload-123")
        self.assertEqual(
            client.multipart_calls[0],
            ("POST", "/documents/upload", "demo.md", b"# Demo", "text/markdown"),
        )

    def test_upload_file_keeps_extension_for_non_ascii_filename(self):
        client = CapturingMultipartClient()

        client.upload_file("中文报告.docx", b"content", "application/octet-stream")

        digest = sha256("中文报告.docx".encode("utf-8")).hexdigest()[:12]
        self.assertIn(f'filename="upload-{digest}.docx"'.encode(), client.request_data)


    def test_quick_upload_adds_skip_kg_filename_hint(self):
        client = CapturingMultipartClient()

        client.upload_file("demo.pdf", b"content", "application/pdf", "quick")

        self.assertIn(b'filename="demo.[-!R].pdf"', client.request_data)

    def test_full_mineru_upload_adds_paragraph_semantic_parser_hint(self):
        client = CapturingMultipartClient()

        client.upload_file("demo.pdf", b"content", "application/pdf", parser="mineru")

        self.assertIn(b'filename="demo.[mineru-P!].pdf"', client.request_data)

    def test_full_mineru_upload_adds_image_analysis_when_vlm_is_enabled(self):
        client = CapturingMultipartClient(Settings(lightrag_vlm_process_enable=True))

        client.upload_file("demo.pdf", b"content", "application/pdf", parser="mineru")

        self.assertIn(b'filename="demo.[mineru-Pi!].pdf"', client.request_data)

    def test_quick_upload_combines_parser_and_skip_kg_hint(self):
        client = CapturingMultipartClient()

        client.upload_file("demo.pdf", b"content", "application/pdf", "quick", parser="mineru")

        self.assertIn(b'filename="demo.[mineru-!R].pdf"', client.request_data)

    def test_reprocess_abnormal_documents_maps_to_lightrag_endpoint(self):
        client = FakeLightRagClient()

        result = client.reprocess_abnormal_documents()

        self.assertEqual(result["status"], "reprocessing_started")
        self.assertEqual(client.calls[-1], ("POST", "/documents/reprocess_failed", None))

    def test_pipeline_status_mapping(self):
        client = FakeLightRagClient()

        status = client.get_pipeline_status()

        self.assertTrue(status.busy)
        self.assertEqual(status.current_batch, 1)
        self.assertEqual(status.total_batches, 2)

    def test_delete_document_maps_asynchronous_acceptance(self):
        client = FakeLightRagClient()

        result = client.delete_document(
            ["doc-1"],
            delete_file=True,
            delete_llm_cache=True,
        )

        self.assertIsInstance(result, DeleteDocumentResult)
        self.assertEqual(result.status, "deletion_started")
        self.assertEqual(result.message, "Deletion scheduled")
        self.assertEqual(
            client.calls[-1],
            (
                "DELETE",
                "/documents/delete_document",
                {
                    "doc_ids": ["doc-1"],
                    "delete_file": True,
                    "delete_llm_cache": True,
                },
            ),
        )

    def test_get_document_status_reads_status_groups(self):
        document = FakeLightRagClient().get_document_status("doc-1")

        self.assertEqual(document["status"], "processed")

    def test_delete_verification_waits_while_pipeline_is_busy(self):
        verification = verify_lightrag_document_deleted(FakeLightRagClient(), "doc-1")

        self.assertEqual(verification.status, "waiting_upstream")
        self.assertFalse(verification.complete)
        self.assertTrue(verification.retryable)

    def test_delete_verification_reports_upstream_failure_metadata(self):
        class FailedDeletionClient(FakeLightRagClient):
            def get_pipeline_status(self):
                status = super().get_pipeline_status()
                return status.model_copy(update={"busy": False})

            def get_document_status(self, doc_id):
                return {
                    "id": doc_id,
                    "status": "processed",
                    "metadata": {
                        "deletion_failed": True,
                        "deletion_failure_stage": "delete_full_docs",
                    },
                }

        verification = verify_lightrag_document_deleted(FailedDeletionClient(), "doc-1")

        self.assertEqual(verification.status, "failed")
        self.assertFalse(verification.complete)
        self.assertTrue(verification.retryable)
        self.assertIn("delete_full_docs", verification.message)

    def test_delete_verification_completes_only_after_document_disappears(self):
        class DeletedDocumentClient(FakeLightRagClient):
            def get_pipeline_status(self):
                status = super().get_pipeline_status()
                return status.model_copy(update={"busy": False})

            def get_document_status(self, doc_id):
                return None

        verification = verify_lightrag_document_deleted(DeletedDocumentClient(), "doc-1")

        self.assertEqual(verification.status, "succeeded")
        self.assertTrue(verification.complete)
        self.assertFalse(verification.retryable)

    def test_track_status_mapping(self):
        client = FakeLightRagClient()

        status = client.get_track_status("insert-123")

        self.assertEqual(status.task_id, "insert-123")
        self.assertEqual(status.status, "processed")
        self.assertEqual(status.total_count, 1)

    def test_track_status_only_processed_when_all_documents_processed(self):
        class MixedTrackClient(FakeLightRagClient):
            def _request_json(self, method, path, body=None):
                if path == "/documents/track_status/insert-123":
                    return {
                        "track_id": "insert-123",
                        "total_count": 2,
                        "documents": [{"status": "processed"}, {"status": "parsing"}],
                    }
                return super()._request_json(method, path, body)

        status = MixedTrackClient().get_track_status("insert-123")

        self.assertEqual(status.status, "processing")

    def test_query_data_uses_single_lightrag_query_and_preserves_document_coverage(self):
        client = FakeLightRagClient()

        result = client.query_data("question", "vector", 5)

        self.assertEqual(
            [call[0:2] for call in client.calls],
            [
                ("POST", "/query"),
            ],
        )
        self.assertTrue(client.calls[0][2]["include_retrieval_data"])
        self.assertEqual(client.calls[0][2]["citation_mode"], "chunk_bindings")
        self.assertEqual(result.answer, "generated answer [E1]")
        self.assertEqual(result.citations[0].evidence_id, "E1")
        self.assertEqual(result.citations[0].reference_id, "1")
        self.assertEqual(result.citations[0].chunk_id, "chunk-1")
        self.assertEqual(result.citations[0].document_id, "kb/demo.txt")
        self.assertEqual(result.citations[0].snippet, "demo content")
        self.assertEqual(result.raw["answer"]["response"], "generated answer [E1]")
        self.assertEqual(
            result.raw["answer"]["document_coverage"]["status"], "complete"
        )
        self.assertEqual(result.raw["data"]["chunks"][0]["chunk_id"], "chunk-1")

    def test_query_data_does_not_fall_back_to_file_references_without_bindings(self):
        class ReferencesOnlyClient(FakeLightRagClient):
            def _request_json(self, method, path, body=None):
                self.calls.append((method, path, body))
                if path == "/query":
                    return {
                        "response": "generated answer",
                        "references": [
                            {
                                "reference_id": "7",
                                "file_path": "kb/reference-only.txt",
                                "content": ["reference only content"],
                            }
                        ],
                    }
                return super()._request_json(method, path, body)

        client = ReferencesOnlyClient()

        result = client.query_data("question", "mix", 3)

        self.assertEqual([call[0:2] for call in client.calls], [("POST", "/query")])
        self.assertEqual(result.citations, [])

    def test_query_data_selects_only_the_bound_chunk_when_file_reference_is_shared(self):
        class SameFileClient(FakeLightRagClient):
            def _request_json(self, method, path, body=None):
                self.calls.append((method, path, body))
                if path == "/query":
                    return {
                        "response": "The second fact is supported [E2].",
                        "evidence_binding_version": "chunk-bindings-v18",
                        "evidence_binding_status": "valid",
                        "invalid_evidence_ids": [],
                        "evidence_bindings": [
                            {
                                "evidence_id": "E2",
                                "chunk_id": "chunk-2",
                                "reference_id": "1",
                                "file_path": "kb/demo.txt",
                            }
                        ],
                        "data": {
                            "chunks": [
                                {
                                    "reference_id": "1",
                                    "chunk_id": "chunk-1",
                                    "file_path": "kb/demo.txt",
                                    "content": "First fact.",
                                },
                                {
                                    "reference_id": "1",
                                    "chunk_id": "chunk-2",
                                    "file_path": "kb/demo.txt",
                                    "content": "Second fact.",
                                },
                            ]
                        },
                    }
                return super()._request_json(method, path, body)

        result = SameFileClient().query_data("question", "mix", 3)

        self.assertEqual(len(result.citations), 1)
        self.assertEqual(result.citations[0].evidence_id, "E2")
        self.assertEqual(result.citations[0].chunk_id, "chunk-2")
        self.assertEqual(result.citations[0].snippet, "Second fact.")

    def test_query_data_rejects_invalid_or_missing_chunk_bindings(self):
        class InvalidBindingClient(FakeLightRagClient):
            def __init__(self, status, chunk_id):
                super().__init__()
                self.status = status
                self.chunk_id = chunk_id

            def _request_json(self, method, path, body=None):
                self.calls.append((method, path, body))
                if path == "/query":
                    return {
                        "response": "Unsupported answer [E9].",
                        "evidence_binding_status": self.status,
                        "invalid_evidence_ids": ["E9"] if self.status == "invalid" else [],
                        "evidence_bindings": [
                            {
                                "evidence_id": "E9",
                                "chunk_id": self.chunk_id,
                                "reference_id": "1",
                                "file_path": "kb/demo.txt",
                            }
                        ],
                        "data": {
                            "chunks": [
                                {
                                    "reference_id": "1",
                                    "chunk_id": "chunk-1",
                                    "file_path": "kb/demo.txt",
                                    "content": "Known fact.",
                                }
                            ]
                        },
                    }
                return super()._request_json(method, path, body)

        invalid = InvalidBindingClient("invalid", "chunk-1").query_data(
            "question", "mix", 3
        )
        missing_chunk = InvalidBindingClient("valid", "chunk-9").query_data(
            "question", "mix", 3
        )

        self.assertEqual(invalid.citations, [])
        self.assertEqual(missing_chunk.citations, [])

    def test_query_data_rejects_stale_evidence_binding_contract(self):
        class StaleBindingClient(FakeLightRagClient):
            def _request_json(self, method, path, body=None):
                raw = super()._request_json(method, path, body)
                if path == "/query":
                    raw["evidence_binding_version"] = "chunk-bindings-v17"
                return raw

        result = StaleBindingClient().query_data("question", "mix", 3)

        self.assertEqual(result.citations, [])
        self.assertEqual(
            result.raw["answer"]["evidence_binding_version"],
            "chunk-bindings-v17",
        )

    def test_query_data_can_explicitly_enable_lightrag_context_rerank(self):
        client = FakeLightRagClient(Settings(lightrag_query_enable_rerank=True))

        client.query_data("question", "hybrid", 5)

        self.assertEqual(client.calls[0][2]["enable_rerank"], True)

    def test_query_retrieval_data_can_explicitly_enable_lightrag_context_rerank(self):
        client = FakeLightRagClient(Settings(lightrag_query_enable_rerank=True))

        client.query_retrieval_data("question", "hybrid", 5)

        self.assertEqual(client.calls[0][1], "/query/data")
        self.assertEqual(client.calls[0][2]["enable_rerank"], True)

    def test_query_data_forwards_lightrag_retrieval_options(self):
        client = FakeLightRagClient()

        client.query_data(
            "蔡峰最近在做什么？",
            "mix",
            5,
            chunk_top_k=20,
            enable_rerank=True,
            hl_keywords=["工作经历", "项目经历"],
            ll_keywords=["最近", "至今"],
            max_entity_tokens=6000,
            max_relation_tokens=8000,
            max_total_tokens=30000,
        )

        self.assertEqual(client.calls[0][1], "/query")
        self.assertEqual(
            client.calls[0][2],
            {
                "query": "蔡峰最近在做什么？",
                "mode": "mix",
                "top_k": 5,
                "chunk_top_k": 20,
                "hl_keywords": ["工作经历", "项目经历"],
                "ll_keywords": ["最近", "至今"],
                "max_entity_tokens": 6000,
                "max_relation_tokens": 8000,
                "max_total_tokens": 30000,
                "include_references": True,
                "include_chunk_content": True,
                "include_retrieval_data": True,
                "citation_mode": "chunk_bindings",
                "enable_rerank": True,
            },
        )
        self.assertEqual(len(client.calls), 1)

    def test_query_data_forwards_grounded_answer_instructions(self):
        client = FakeLightRagClient()

        client.query_data(
            "Table 3 中两组的 Mean (SD) letter score 分别是多少？",
            "mix",
            5,
            user_prompt=(
                "For a named table, prefer exact structured table values over rounded prose. "
                "Do not repeat the same fact at conflicting precision."
            ),
        )

        payload = client.calls[0][2]
        self.assertIn("prefer exact structured table values", payload["user_prompt"])
        self.assertEqual(payload["citation_mode"], "chunk_bindings")

    def test_query_data_forwards_original_answer_query_separately(self):
        client = FakeLightRagClient()

        client.query_data(
            "What is the result?\nRetrieval hint: prioritize the exact table row.",
            "mix",
            5,
            answer_query="What is the result?",
        )

        payload = client.calls[0][2]
        self.assertEqual(payload["query"], "What is the result?\nRetrieval hint: prioritize the exact table row.")
        self.assertEqual(payload["answer_query"], "What is the result?")

    def test_query_data_forwards_document_scope(self):
        client = FakeLightRagClient()

        client.query_data(
            "What does the named document report?",
            "mix",
            5,
            document_ids=["doc-a.pdf"],
        )

        payload = client.calls[0][2]
        self.assertEqual(payload["document_ids"], ["doc-a.pdf"])

    def test_query_retrieval_data_forwards_diagnostic_options(self):
        client = FakeLightRagClient()

        client.query_retrieval_data(
            "蔡峰最近在做什么？",
            "mix",
            5,
            chunk_top_k=20,
            enable_rerank=True,
            hl_keywords=["工作经历"],
            ll_keywords=["最近"],
            include_references=False,
            include_chunk_content=False,
        )

        self.assertEqual(client.calls[0][1], "/query/data")
        self.assertEqual(client.calls[0][2]["mode"], "mix")
        self.assertEqual(client.calls[0][2]["chunk_top_k"], 20)
        self.assertEqual(client.calls[0][2]["enable_rerank"], True)
        self.assertEqual(client.calls[0][2]["hl_keywords"], ["工作经历"])
        self.assertEqual(client.calls[0][2]["ll_keywords"], ["最近"])
        self.assertEqual(client.calls[0][2]["include_references"], False)
        self.assertEqual(client.calls[0][2]["include_chunk_content"], False)


if __name__ == "__main__":
    unittest.main()
