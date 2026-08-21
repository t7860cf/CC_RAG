import sys
import tempfile
import unittest
import json
import re
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient


API_DIR = Path(__file__).resolve().parents[1] / "apps" / "api"
sys.path.insert(0, str(API_DIR))

from rag_fusion_api.config import Settings
from rag_fusion_api.lightrag_client import LightRagHttpClient
import rag_fusion_api.main as main_module
from rag_fusion_api.main import app, get_lightrag_client, get_rerank_client, get_settings
from rag_fusion_api.models import PipelineStatus, QueryRequest, QueryResponse as QueryResponseModel, SubmitDocumentResult, TrackStatus
from rag_fusion_api.store import ProductStore


def QueryResponse(*, answer, citations, raw, **kwargs):
    normalized_answer = re.sub(
        r"\[\^?(\d+)\]|\[\[(\d+)\]\]",
        lambda match: f"[E{match.group(1) or match.group(2)}]",
        answer,
    )
    marker_ids: list[str] = []
    for evidence_id in re.findall(r"\[(E\d+)\]", normalized_answer):
        if evidence_id not in marker_ids:
            marker_ids.append(evidence_id)

    normalized_citations = []
    for index, citation in enumerate(citations):
        citation_data = citation.model_dump() if hasattr(citation, "model_dump") else dict(citation)
        evidence_id = str(citation_data.get("evidence_id") or "")
        if not evidence_id:
            reference_id = str(citation_data.get("reference_id") or "")
            if reference_id.isdigit():
                evidence_id = f"E{reference_id}"
            elif index < len(marker_ids):
                evidence_id = marker_ids[index]
            else:
                evidence_id = f"E{index + 1}"
        citation_data["evidence_id"] = evidence_id
        if evidence_id in marker_ids:
            normalized_citations.append(citation_data)

    citations_by_id = {
        str(item.get("evidence_id") or ""): item for item in normalized_citations
    }
    normalized_citations = [
        citations_by_id[evidence_id]
        for evidence_id in marker_ids
        if evidence_id in citations_by_id
    ]
    citation_ids = [str(item.get("evidence_id") or "") for item in normalized_citations]
    binding_status = "valid" if marker_ids and marker_ids == citation_ids else "unbound"
    normalized_raw = dict(raw)
    answer_raw = dict(normalized_raw.get("answer") or {})
    answer_raw.update(
        {
            "response": answer_raw.get("response", normalized_answer),
            "evidence_binding_version": answer_raw.get(
                "evidence_binding_version", "chunk-bindings-v18"
            ),
            "evidence_binding_status": binding_status,
            "invalid_evidence_ids": [],
        }
    )
    normalized_raw["answer"] = answer_raw
    return QueryResponseModel(
        answer=normalized_answer,
        citations=normalized_citations if binding_status == "valid" else [],
        raw=normalized_raw,
        **kwargs,
    )


class FakeLightRagClient(LightRagHttpClient):
    def __init__(self):
        super().__init__(Settings())
        self.upload_calls = []
        self.recovery_calls = 0
        self.query_data_calls = 0
        self.query_retrieval_data_calls = 0
        self.query_answer = "generated answer [E1]"
        self.document_coverage = {}
        self.evidence_binding_status = None
        self.last_query_data_call = None
        self.query_data_call_history = []
        self.last_query_retrieval_data_call = None
        self.documents = []
        self.delete_calls = []

    def insert_texts(self, texts, file_sources):
        return SubmitDocumentResult(
            document_id=file_sources[0],
            task_id="insert-123",
            raw={"status": "success", "track_id": "insert-123"},
        )

    def upload_file(self, filename, content, content_type, indexing_mode="full"):
        self.upload_calls.append((filename, content, content_type, indexing_mode))
        return SubmitDocumentResult(
            document_id=filename,
            task_id="upload-123",
            raw={"status": "success", "track_id": "upload-123"},
        )

    def reprocess_abnormal_documents(self):
        self.recovery_calls += 1
        return {"status": "reprocessing_started", "track_id": ""}

    def list_documents(self):
        return list(self.documents)

    def get_document_status(self, doc_id):
        return next(
            (document for document in self.documents if str(document.get("id")) == doc_id),
            None,
        )

    def delete_document(self, doc_ids, *, delete_file=False, delete_llm_cache=False):
        self.delete_calls.append(list(doc_ids))
        return {"status": "deletion_started"}

    def get_pipeline_status(self):
        return PipelineStatus(busy=False, raw={})

    def get_track_status(self, task_id):
        return TrackStatus(
            task_id=task_id,
            status="processed",
            total_count=1,
            documents=[{"status": "processed"}],
            raw={"track_id": task_id},
        )

    def query_data(self, question, mode, top_k, **kwargs):
        self.query_data_calls += 1
        self.last_query_data_call = {
            "question": question,
            "mode": mode,
            "top_k": top_k,
            **kwargs,
        }
        self.query_data_call_history.append(self.last_query_data_call)
        response = QueryResponse(
            answer=self.query_answer,
            citations=[
                {
                    "evidence_id": "E1",
                    "reference_id": "1",
                    "document_id": "kb-a/demo.txt",
                    "chunk_id": "chunk-1",
                    "title": "kb-a/demo.txt",
                    "snippet": "demo content",
                    "score": 0.8,
                }
            ],
            raw={
                "answer": {"document_coverage": self.document_coverage},
                "data": {"status": "success"},
            },
        )
        if self.evidence_binding_status:
            response.raw["answer"]["evidence_binding_status"] = (
                self.evidence_binding_status
            )
            if self.evidence_binding_status != "valid":
                response.citations = []
        return response

    def query_retrieval_data(self, question, mode, top_k, **kwargs):
        self.query_retrieval_data_calls += 1
        self.last_query_retrieval_data_call = {
            "question": question,
            "mode": mode,
            "top_k": top_k,
            **kwargs,
        }
        return QueryResponse(
            answer="",
            citations=[
                {
                    "document_id": "doc-resume#chunk-1",
                    "chunk_id": "chunk-1",
                    "title": "doc-resume#chunk-1",
                    "snippet": "2024.05-2025.06",
                    "score": 0.9,
                }
            ],
            raw={"data": {"chunks": [{"file_path": "doc-resume#chunk-1", "content": "2024.05-2025.06"}]}},
        )

class FakeWorkspaceManager:
    def __init__(self):
        self.backends = []

    def ensure_running(self, backend):
        self.backends.append(backend)


class FakeRerankClient:
    def __init__(self):
        self.calls = []
        self.enabled = True

    def rerank(self, question, documents, top_n=None):
        self.calls.append((question, documents, top_n))
        return [(1, 0.98), (0, 0.12)]

class ProductApiPersistenceTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "product.sqlite3"
        self.workspace_root = Path(self.temp_dir.name) / "workspaces"
        main_module._AUDIT_SYNC_CACHE.clear()

        def settings_override():
            return Settings(
                product_db_path=str(self.db_path),
                model_usage_log_path=str(Path(self.temp_dir.name) / "model_usage.jsonl"),
                lightrag_workspace_runtime_root=str(self.workspace_root),
            )

        app.dependency_overrides[get_settings] = settings_override
        self.fake_client = FakeLightRagClient()
        app.dependency_overrides[get_lightrag_client] = lambda: self.fake_client
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        main_module._AUDIT_SYNC_CACHE.clear()
        self.temp_dir.cleanup()

    def test_usage_audit_writer_links_retries_and_redacts_sensitive_payloads(self):
        from rag_fusion_api.usage_audit import AuditContext, UsageAudit

        store = ProductStore(self.db_path)
        audit = UsageAudit(store)
        context = AuditContext(
            knowledge_base_id="kb-a",
            document_id="doc-1",
            task_id="task-1",
            lifecycle_operation_id="op-1",
            correlation_id="corr-1",
        )

        process_event = audit.process(
            operation="upload",
            status="succeeded",
            context=context,
            elapsed_seconds=0.25,
            raw={
                "api_key": "secret",
                "authorization": "Bearer secret",
                "prompt": "private prompt",
                "source_text": "full source text",
                "safe": "retained",
            },
        )
        retry_event = audit.retry(
            operation="document_delete",
            status="succeeded",
            context=context,
            attempt=2,
            parent_event_id=process_event["id"],
        )
        guard_event = audit.guard(
            operation="document_replace",
            status="blocked_duplicate",
            context=context,
            raw={"reason": "same idempotency key"},
        )

        self.assertEqual(process_event["event_kind"], "process")
        self.assertEqual(process_event["total_tokens"], 0)
        self.assertEqual(process_event["raw_json"], {"safe": "retained"})
        self.assertEqual(retry_event["event_kind"], "retry")
        self.assertEqual(retry_event["parent_event_id"], process_event["id"])
        self.assertEqual(retry_event["attempt"], 2)
        self.assertEqual(retry_event["total_tokens"], 0)
        self.assertEqual(guard_event["event_kind"], "guard")
        self.assertEqual(guard_event["status"], "blocked_duplicate")

    def test_operation_event_api_filters_pages_trends_and_exports_safe_columns(self):
        store = ProductStore(self.db_path)
        store.record_model_usage(
            provider="lightrag",
            model="answer-model",
            operation="answer",
            status="succeeded",
            event_kind="model_call",
            stage="answer",
            knowledge_base_id="kb-a",
            document_id="doc-a",
            query_id="query-a",
            correlation_id="corr-a",
            total_tokens=12,
            created_at="2026-07-17T01:00:00+00:00",
            raw_json={"secret": "must-not-export"},
        )
        store.record_model_usage(
            provider="product",
            model="process",
            operation="query_data",
            status="succeeded",
            event_kind="process",
            stage="retrieval_primary",
            knowledge_base_id="kb-a",
            query_id="query-a",
            correlation_id="corr-a",
            created_at="2026-07-17T01:01:00+00:00",
        )
        store.record_model_usage(
            provider="product",
            model="process",
            operation="upload",
            status="succeeded",
            event_kind="process",
            stage="upload",
            knowledge_base_id="kb-b",
            correlation_id="corr-b",
            created_at="2026-07-16T01:00:00+00:00",
        )

        page = self.client.get(
            "/v1/operation-events",
            params={
                "date_from": "2026-07-17",
                "date_to": "2026-07-17",
                "knowledge_base_id": "kb-a",
                "query_id": "query-a",
                "event_kind": "process",
                "limit": 1,
                "offset": 0,
            },
        )
        trends = self.client.get(
            "/v1/operation-events/trends",
            params={"date_from": "2026-07-17", "date_to": "2026-07-17", "bucket": "day"},
        )
        exported = self.client.get(
            "/v1/operation-events/export.csv",
            params={"knowledge_base_id": "kb-a", "correlation_id": "corr-a"},
        )

        self.assertEqual(page.status_code, 200, page.text)
        self.assertEqual(page.json()["total"], 1)
        self.assertEqual(page.json()["items"][0]["operation"], "query_data")
        self.assertEqual(trends.status_code, 200, trends.text)
        self.assertEqual(trends.json()["items"][0]["total_events"], 2)
        self.assertEqual(trends.json()["items"][0]["model_calls"], 1)
        self.assertEqual(trends.json()["items"][0]["total_tokens"], 12)
        self.assertEqual(exported.status_code, 200, exported.text)
        self.assertIn("correlation_id", exported.text)
        self.assertNotIn("raw_json", exported.text)
        self.assertNotIn("must-not-export", exported.text)

    def test_query_rejects_knowledge_base_maintenance_before_upstream_call(self):
        store = ProductStore(self.db_path)
        store.ensure_knowledge_base("kb-a")
        store.set_knowledge_base_maintenance(
            "kb-a",
            operation_id="op-reindex",
            reason="document_reindex",
        )

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "question", "mode": "vector", "top_k": 5},
        )

        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.fake_client.query_data_calls, 0)
        self.assertEqual(response.json()["detail"]["code"], "knowledge_base_maintenance")
        self.assertTrue(response.json()["detail"]["retryable"])
        self.assertEqual(response.json()["detail"]["operation_id"], "op-reindex")

    def test_query_does_not_return_inactive_document_version_as_evidence(self):
        store = ProductStore(self.db_path)
        store.record_document(
            "kb-a",
            "kb-a/demo.txt",
            "demo.txt",
            "kb-a/demo.txt",
            "indexed",
            is_active=False,
        )

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "question", "mode": "vector", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.fake_client.query_data_calls, 1)
        self.assertEqual(response.json()["citations"], [])
        self.assertEqual(
            response.json()["raw"]["evidence_binding_validation"]["status"],
            "rejected",
        )

    def test_temporal_resume_query_forwards_lightrag_planned_options(self):
        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "蔡峰最近在做什么？", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200)
        call = self.fake_client.last_query_data_call
        self.assertIsNotNone(call)
        self.assertNotEqual(call["question"], "蔡峰最近在做什么？")
        self.assertIn("优先使用", call["question"])
        self.assertIn("工作经历", call["question"])
        self.assertIn("不要把自我评价", call["question"])
        self.assertEqual(call["mode"], "vector")
        self.assertEqual(call["top_k"], 5)
        self.assertEqual(call["chunk_top_k"], 20)
        self.assertTrue(call["enable_rerank"])
        self.assertIn("最近", call["ll_keywords"])
        self.assertIn("工作经历", call["hl_keywords"])
        debug = response.json()["debug"]
        self.assertEqual(debug["query_plan"]["mode"], "vector")
        self.assertTrue(debug["query_plan"]["enable_rerank"])
        self.assertEqual(debug["rerank_status"], "disabled_product_postprocess")
        self.assertEqual(debug["lightrag_rerank_status"], "unknown_unobservable")
        self.assertEqual(response.json()["raw"]["query_plan"]["mode"], "vector")
        self.assertEqual(debug["query_rewrite"]["intent"], "resume_work")
        self.assertEqual(debug["query_rewrite"]["person"], "蔡峰")
        self.assertEqual(debug["query_rewrite"]["temporal_focus"], "recent")
        self.assertEqual(debug["query_rewrite"]["original_query"], "蔡峰最近在做什么？")
        self.assertEqual(debug["query_rewrite"]["retrieval_query"], call["question"])
        self.assertFalse(debug["query_rewrite"]["llm_called"])
        self.assertEqual(debug["query_rewrite"]["total_tokens"], 0)

    def test_named_table_query_prioritizes_exact_structured_values(self):
        request = main_module.QueryRequest(
            question="Maturi 论文 Table 3 中两组的 Mean (SD) letter score 分别是多少？",
            mode="mix",
            top_k=5,
        )

        plan = main_module._query_rewrite_plan(request)

        self.assertIn("exact structured table rows", plan["retrieval_query"])
        self.assertIn("preserve decimal precision", plan["retrieval_query"])

    def test_named_table_query_keeps_retrieval_guidance_out_of_answer_query(self):
        store = ProductStore(self.db_path)
        store.record_document(
            "kb-a",
            "doc-maturi",
            "Maturi RK. JAMA Ophthalmol. 2018.pdf",
            "C:/uploads/doc-maturi.pdf",
            "indexed",
        )
        store.record_document(
            "kb-a",
            "doc-other",
            "Other Study 2024.pdf",
            "C:/uploads/doc-other.pdf",
            "indexed",
        )
        question = "Maturi 论文 Table 3 中两组的 Mean (SD) letter score 分别是多少？"

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": question, "mode": "mix", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        call = self.fake_client.last_query_data_call
        self.assertIn("Retrieval hint:", call["question"])
        self.assertEqual(call["answer_query"], question)
        self.assertEqual(call["document_ids"], ["doc-maturi.pdf"])

    def test_named_document_query_rejects_bound_citation_from_other_document(self):
        store = ProductStore(self.db_path)
        store.record_document(
            "kb-a", "doc-maturi", "Maturi 2018.pdf", "doc-maturi.pdf", "indexed"
        )
        store.record_document(
            "kb-a", "doc-other", "Other 2024.pdf", "doc-other.pdf", "indexed"
        )

        self.fake_client.query_answer = "Wrong document answer [E1]"

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "Maturi 2018 的 Table 3 是什么？", "mode": "mix"},
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["answer"], "现有资料不足以提供可核验的答案。")
        self.assertEqual(response.json()["citations"], [])

    def test_full_document_title_match_does_not_include_shared_journal_title(self):
        documents = [
            {"id": "doc-maturi", "title": "Maturi RK. JAMA Ophthalmol. 2018.pdf"},
            {"id": "doc-other", "title": "Ozsaygılı C.Int Ophthalmol. 2024.pdf"},
        ]

        matched = main_module._documents_named_in_question(
            "Maturi RK. JAMA Ophthalmol. 2018.pdf 中 Figure 1 说明什么？",
            documents,
        )

        self.assertEqual([item["id"] for item in matched], ["doc-maturi"])

    def test_named_documents_include_unique_three_character_chinese_author(self):
        documents = [
            {"id": "doc-maturi", "title": "Maturi RK. JAMA Ophthalmol. 2018.pdf"},
            {"id": "doc-ozsaygili", "title": "Ozsaygılı C. Int Ophthalmol. 2024.pdf"},
            {"id": "doc-deng", "title": "邓爱萍2023.9 眼科新进展.pdf"},
        ]

        matched = main_module._documents_named_in_question(
            "比较 Maturi、Ozsaygılı 和邓爱萍三篇文档的治疗结论。",
            documents,
        )

        self.assertEqual(
            [item["id"] for item in matched],
            ["doc-maturi", "doc-ozsaygili", "doc-deng"],
        )

    def test_ambiguous_two_character_chinese_alias_requires_title_year(self):
        documents = [
            {"id": "doc-2023", "title": "李明2023 眼科进展.pdf"},
            {"id": "doc-2024", "title": "李明2024 眼科进展.pdf"},
        ]

        ambiguous = main_module._documents_named_in_question(
            "李明的研究结论是什么？", documents
        )
        disambiguated = main_module._documents_named_in_question(
            "李明2024的研究结论是什么？", documents
        )

        self.assertEqual(ambiguous, [])
        self.assertEqual([item["id"] for item in disambiguated], ["doc-2024"])

    def test_three_named_documents_forward_all_lightrag_source_ids(self):
        store = ProductStore(self.db_path)
        for document_id, title in (
            ("doc-maturi", "Maturi RK. JAMA Ophthalmol. 2018.pdf"),
            ("doc-ozsaygili", "Ozsaygılı C. Int Ophthalmol. 2024.pdf"),
            ("doc-deng", "邓爱萍2023.9 眼科新进展.pdf"),
        ):
            store.record_document(
                "kb-a",
                document_id,
                title,
                f"C:/uploads/{document_id}.pdf",
                "indexed",
            )

        expected_ids = {"doc-maturi", "doc-ozsaygili", "doc-deng"}
        expected_sources = [
            Path(str(document.get("source_file") or "")).name
            for document in store.list_active_documents("kb-a")
            if str(document.get("id") or "") in expected_ids
        ]
        self.fake_client.document_coverage = {
            "requested": expected_sources,
            "matched": expected_sources[:2],
            "missing": expected_sources[2:],
            "status": "incomplete",
        }
        self.fake_client.evidence_binding_status = "insufficient"
        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={
                "question": "比较 Maturi、Ozsaygılı 和邓爱萍三篇文档的治疗结论。",
                "mode": "mix",
            },
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(
            self.fake_client.last_query_data_call["document_ids"],
            expected_sources,
        )
        self.assertEqual(self.fake_client.query_data_calls, 2)
        body = response.json()
        self.assertEqual(body["citations"], [])
        self.assertEqual(
            body["raw"]["evidence_binding_validation"]["document_coverage"],
            self.fake_client.document_coverage,
        )

    def test_grounded_answer_prompt_suppresses_retrieval_process_commentary(self):
        prompt = main_module._grounded_answer_prompt()

        self.assertIn("Answer only the original user question", prompt)
        self.assertIn("Do not discuss retrieval hints or evidence selection", prompt)
        self.assertIn("same line", prompt)

    def test_temporal_resume_query_uses_vector_for_traceable_chunk_evidence(self):
        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "蔡峰最近在做什么？", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        call = self.fake_client.last_query_data_call
        self.assertEqual(call["mode"], "vector")
        debug = response.json()["debug"]
        self.assertEqual(debug["query_plan"]["mode"], "vector")
        self.assertEqual(debug["lightrag_rerank_status"], "unknown_unobservable")

    def test_query_falls_back_to_vector_when_mix_returns_no_evidence(self):
        def query_with_empty_mix(question, mode, top_k, **kwargs):
            self.fake_client.query_data_calls += 1
            call = {
                "question": question,
                "mode": mode,
                "top_k": top_k,
                **kwargs,
            }
            self.fake_client.last_query_data_call = call
            self.fake_client.query_data_call_history.append(call)
            if mode == "mix":
                return QueryResponse(
                    answer="No relevant context found for the query.",
                    citations=[],
                    raw={"data": {"chunks": []}, "answer": {"response": "No relevant context found for the query."}},
                )
            return QueryResponse(
                answer="vector answer [1]",
                citations=[
                    {
                        "reference_id": "1",
                        "document_id": "kb-a/vector.txt",
                        "chunk_id": "chunk-vector",
                        "title": "kb-a/vector.txt",
                        "snippet": "vector evidence",
                    }
                ],
                raw={
                    "data": {
                        "chunks": [
                            {
                                "file_path": "kb-a/vector.txt",
                                "chunk_id": "chunk-vector",
                                "content": "vector evidence",
                            }
                        ]
                    },
                    "answer": {"response": "vector answer [1]"},
                },
            )

        self.fake_client.query_data = query_with_empty_mix

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "Does adding dexamethasone provide benefits?", "mode": "mix", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([call["mode"] for call in self.fake_client.query_data_call_history], ["mix", "vector"])
        body = response.json()
        self.assertEqual(body["answer"], "vector answer [E1]")
        self.assertEqual(body["debug"]["retrieval_fallback"]["status"], "used")
        self.assertEqual(body["debug"]["retrieval_fallback"]["from_mode"], "mix")
        self.assertEqual(body["debug"]["retrieval_fallback"]["to_mode"], "vector")
        self.assertEqual(body["debug"]["query_plan"]["mode"], "vector")
        self.assertEqual(body["raw"]["query_plan"]["mode"], "vector")

    def test_query_falls_back_to_vector_when_hybrid_returns_no_evidence(self):
        def query_with_empty_hybrid(question, mode, top_k, **kwargs):
            self.fake_client.query_data_calls += 1
            call = {
                "question": question,
                "mode": mode,
                "top_k": top_k,
                **kwargs,
            }
            self.fake_client.last_query_data_call = call
            self.fake_client.query_data_call_history.append(call)
            if mode == "hybrid":
                return QueryResponse(
                    answer="No relevant context found for the query.",
                    citations=[],
                    raw={"data": {"chunks": []}, "answer": {"response": "No relevant context found for the query."}},
                )
            return QueryResponse(
                answer="vector answer [1]",
                citations=[
                    {
                        "reference_id": "1",
                        "document_id": "kb-a/vector.txt",
                        "chunk_id": "chunk-vector",
                        "title": "kb-a/vector.txt",
                        "snippet": "vector evidence",
                    }
                ],
                raw={
                    "data": {
                        "chunks": [
                            {
                                "file_path": "kb-a/vector.txt",
                                "chunk_id": "chunk-vector",
                                "content": "vector evidence",
                            }
                        ]
                    },
                    "answer": {"response": "vector answer [1]"},
                },
            )

        self.fake_client.query_data = query_with_empty_hybrid

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "What does Table 3 report?", "mode": "hybrid", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([call["mode"] for call in self.fake_client.query_data_call_history], ["hybrid", "vector"])
        body = response.json()
        self.assertEqual(body["answer"], "vector answer [E1]")
        self.assertEqual(body["debug"]["retrieval_fallback"]["status"], "used")
        self.assertEqual(body["debug"]["retrieval_fallback"]["from_mode"], "hybrid")
        self.assertEqual(body["debug"]["retrieval_fallback"]["to_mode"], "vector")
        self.assertEqual(body["debug"]["lightrag_rerank_status"], "unknown_unobservable")

    def test_query_rewrites_chinese_research_question_for_english_paper_retrieval(self):
        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "研究问题是什么？", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        call = self.fake_client.last_query_data_call
        self.assertIsNotNone(call)
        self.assertIn("What is the research question", call["question"])
        self.assertIn("key question of the study", call["question"])
        rewrite = response.json()["debug"]["query_rewrite"]
        self.assertEqual(rewrite["intent"], "research_question")
        self.assertEqual(rewrite["retrieval_query"], call["question"])

    def test_research_question_query_preserves_all_upstream_bound_evidence(self):
        def query_with_research_noise(question, mode, top_k, **kwargs):
            return QueryResponse(
                answer="The key question is whether adding dexamethasone improves outcomes. [1][2][3][4][5]",
                citations=[
                    {
                        "reference_id": "1",
                        "document_id": "paper.pdf",
                        "chunk_id": "references",
                        "title": "paper.pdf",
                        "snippet": "## REFERENCES\n1. Prior randomized trial evaluating ranibizumab.",
                    },
                    {
                        "reference_id": "2",
                        "document_id": "paper.pdf",
                        "chunk_id": "title",
                        "title": "paper.pdf",
                        "snippet": "# Effect of Adding Dexamethasone to Continued Ranibizumab Treatment in Patients With Persistent Diabetic Macular Edema",
                    },
                    {
                        "reference_id": "3",
                        "document_id": "paper.pdf",
                        "chunk_id": "authors",
                        "title": "paper.pdf",
                        "snippet": "Author Contributions: Study concept and design: Maturi, Glassman, Beck.",
                    },
                    {
                        "reference_id": "4",
                        "document_id": "paper.pdf",
                        "chunk_id": "table",
                        "title": "paper.pdf",
                        "snippet": '<table id="tb-demo"></table>\n\nAbbreviations: CST, central subfield thickness.',
                    },
                    {
                        "reference_id": "5",
                        "document_id": "paper.pdf",
                        "chunk_id": "contribution_detail",
                        "title": "paper.pdf",
                        "snippet": "Acquisition, analysis, or interpretation of data: Maturi, Glassman, Liu.",
                    },
                ],
                raw={
                    "data": {
                        "chunks": [
                            {"file_path": "paper.pdf", "chunk_id": "references", "content": "## REFERENCES"},
                            {"file_path": "paper.pdf", "chunk_id": "title", "content": "# Effect of Adding Dexamethasone"},
                            {"file_path": "paper.pdf", "chunk_id": "authors", "content": "Author Contributions"},
                            {"file_path": "paper.pdf", "chunk_id": "table", "content": "<table></table>"},
                            {"file_path": "paper.pdf", "chunk_id": "contribution_detail", "content": "Acquisition, analysis, or interpretation of data"},
                        ]
                    },
                    "answer": {"response": "The key question is whether adding dexamethasone improves outcomes. [1][2][3][4][5]"},
                },
            )

        self.fake_client.query_data = query_with_research_noise

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "研究问题是什么？", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        chunk_ids = [citation["chunk_id"] for citation in response.json()["citations"]]
        self.assertEqual(
            chunk_ids,
            ["references", "title", "authors", "table", "contribution_detail"],
        )

    def test_table_question_preserves_all_upstream_bound_chunks(self):
        def query_with_table_noise(question, mode, top_k, **kwargs):
            return QueryResponse(
                answer=(
                    "Table 3 reports 24-week outcomes including visual acuity and CST. "
                    "Mean visual acuity letter scores were 66 in both groups, and CST change had "
                    "an adjusted difference of -52 um with P < .001. [1][2][3][4]"
                ),
                citations=[
                    {
                        "reference_id": "1",
                        "document_id": "paper.pdf",
                        "chunk_id": "table3_footnotes",
                        "title": "paper.pdf",
                        "snippet": (
                            "<sup>e</sup> P = .69 for comparing mean change in visual acuity letter score. "
                            "<sup>g</sup> Optical coherence tomography values were converted. "
                            "<drawing id=\"im-demo\" />"
                        ),
                    },
                    {
                        "reference_id": "2",
                        "document_id": "paper.pdf",
                        "chunk_id": "table3_visual_text",
                        "title": "paper.pdf",
                        "snippet": (
                            "## Visual Acuity\nAt 24 weeks, the mean visual acuity letter scores were 66 "
                            "in both groups. Mean improvement was 2.7 vs 3.0 letters, adjusted difference "
                            "-0.5; P = .73 (Table 3)."
                        ),
                    },
                    {
                        "reference_id": "3",
                        "document_id": "paper.pdf",
                        "chunk_id": "table3_html",
                        "title": "paper.pdf",
                        "_lightrag_asset_items": [
                            {"id": "tb-3", "asset_type": "table", "caption": "Table 3. 24-Week Study Outcomes"}
                        ],
                        "snippet": (
                            "<table id=\"tb-demo\" format=\"html\"><tr><td>CST below sex- and OCT "
                            "machine-specific values</td><td>32 (52)</td><td>20 (31)</td><td>20 "
                            "(3 to 37)</td><td>.02</td></tr><tr><td>Mean (SD), um</td><td>-110 "
                            "(86)</td><td>-62 (97)</td><td>-52 (-82 to -22)</td><td>&lt;.001</td></tr></table>"
                        ),
                    },
                    {
                        "reference_id": "4",
                        "document_id": "paper.pdf",
                        "chunk_id": "table1_table2_background",
                        "title": "paper.pdf",
                        "snippet": (
                            "## Study Participants\nBaseline characteristics by treatment group are presented "
                            "in Table 1 and Table 2. Median age was 65 years."
                        ),
                    },
                ],
                raw={
                    "answer": {
                        "response": (
                            "Table 3 reports 24-week outcomes including visual acuity and CST. "
                            "Mean visual acuity letter scores were 66 in both groups, and CST change had "
                            "an adjusted difference of -52 um with P < .001. [1][2][3][4]"
                        )
                    }
                },
            )

        self.fake_client.query_data = query_with_table_noise

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "What does Table 3 report for 24-week study outcomes?", "mode": "mix", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        chunk_ids = [citation["chunk_id"] for citation in response.json()["citations"]]
        self.assertEqual(
            chunk_ids,
            [
                "table3_footnotes",
                "table3_visual_text",
                "table3_html",
                "table1_table2_background",
            ],
        )
        answer = response.json()["answer"]
        self.assertIn("[E1]", answer)
        self.assertIn("[E2]", answer)
        response_text = json.dumps(response.json(), ensure_ascii=False)
        self.assertIn("table1_table2_background", response_text)
        self.assertNotIn("_lightrag_asset_items", response_text)

    def test_table_question_uses_asset_caption_to_filter_other_tables(self):
        citations = [
            {
                "chunk_id": "table3",
                "snippet": "<table><tr><td>24-week study outcomes</td><td>66</td></tr></table>",
                "_lightrag_asset_items": [
                    {"id": "tb-3", "asset_type": "table", "caption": "Table 3. 24-Week Study Outcomes"}
                ],
            },
            {
                "chunk_id": "table2",
                "snippet": "<table><tr><td>Visual acuity score</td><td>66</td></tr></table>",
                "_lightrag_asset_items": [
                    {"id": "tb-2", "asset_type": "table", "caption": "Table 2. Baseline Ocular Characteristics"}
                ],
            },
            {
                "chunk_id": "table1_background",
                "snippet": "Baseline characteristics by treatment group are presented in Table 1 and Table 2.",
            },
        ]

        ranked = main_module._prefer_table_evidence(
            main_module.QueryRequest(
                question="What does Table 3 report for 24-week study outcomes?",
                mode="mix",
                top_k=5,
            ),
            citations,
            "Table 3 reports 24-week study outcomes including visual acuity.",
        )

        self.assertEqual([citation["chunk_id"] for citation in ranked], ["table3"])

    def test_answer_text_for_evidence_skips_marker_only_reference_line(self):
        answer = (
            "References:\n"
            "- [E1]\n\n"
            "Table 3 reports 24-week outcomes including visual acuity and CST.\n"
            "Mean visual acuity letter scores were 66 in both groups."
        )
        citation = {
            "snippet": "Mean visual acuity letter scores were 66 in both groups.",
        }

        self.assertEqual(
            main_module._answer_text_for_evidence(answer, "E1", 1, citation),
            "Mean visual acuity letter scores were 66 in both groups [E1].",
        )

    def test_answer_text_for_evidence_collects_all_bound_lines_and_ignores_file_reference(self):
        answer = (
            "根据 Maturi 论文（参考文档 [1]）中的 Figure 1，流程如下：\n"
            "* 初始入组 203 名患者、236 只研究眼 [E1][E2]。\n"
            "* 排除 87 名参与者 [E1]。\n"
            "* 最终两组分别有 63 只眼和 64 只眼纳入分析 [E1]。"
        )
        citation = {
            "snippet": "203 patients, 236 study eyes, 87 excluded, 63 and 64 eyes included in primary analysis.",
        }

        result = main_module._answer_text_for_evidence(answer, "E1", 1, citation)

        self.assertIn("初始入组 203 名患者、236 只研究眼", result)
        self.assertIn("排除 87 名参与者", result)
        self.assertIn("最终两组分别有 63 只眼和 64 只眼", result)
        self.assertNotIn("参考文档 [1]", result)

    def test_answer_text_for_evidence_prefers_numeric_overlap_over_generic_terms(self):
        answer = (
            "**Mean Letter Score:** The mean visual acuity letter scores were 66 in both groups.\n"
            "**Change from Randomization:** The mean change was 2.7 letters vs 3.0 letters, "
            "with adjusted difference -0.5 letters and P = .73."
        )
        citation = {
            "snippet": (
                "<table><tr><td>Mean (SD) letters</td><td>2.7 (9.8)</td><td>3.0 (7.1)</td>"
                "<td>-0.5 (-3.6 to 2.5)</td><td>.73</td></tr></table>"
            ),
        }

        self.assertEqual(
            main_module._answer_text_for_evidence(answer, "E3", 3, citation),
            "**Change from Randomization:** The mean change was 2.7 letters vs 3.0 letters, "
            "with adjusted difference -0.5 letters and P = .73 [E3].",
        )

    def test_answer_text_for_evidence_skips_generic_intro_and_returns_supported_result_lines(self):
        answer = (
            "根据文档 [E1] 中的 Table 3，结果如下：\n"
            "* 联合治疗组：66 (13.4)\n"
            "* 对照组：66 (15.1)"
        )
        citation = {
            "snippet": "Mean (SD) letter score 66 (13.4) 66 (15.1)",
        }

        result = main_module._answer_text_for_evidence(answer, "E1", 1, citation)

        self.assertIn("联合治疗组：66 (13.4)", result)
        self.assertIn("对照组：66 (15.1)", result)
        self.assertNotEqual(result, "根据文档 [E1]")

    def test_answer_text_for_evidence_skips_section_heading(self):
        answer = (
            "**2. 主要结论** [E1]\n"
            "联合治疗组的 CMT 降低 110 μm，对照组降低 62 μm。"
        )
        citation = {"snippet": "CMT decreased by 110 μm compared with 62 μm."}

        result = main_module._answer_text_for_evidence(answer, "E1", 1, citation)

        self.assertIn("110 μm", result)
        self.assertNotEqual(result, "**2. 主要结论** [E1]")

    def test_answer_text_for_evidence_excludes_unsupported_conclusions(self):
        answer = (
            "视力评分两组均为 66，标准差分别为 13.4 和 15.1。[E1]\n"
            "联合治疗还显著降低了所有严重不良事件。"
        )
        citation = {
            "snippet": "Mean (SD) letter score 66 (13.4) 66 (15.1)",
        }

        result = main_module._answer_text_for_evidence(answer, "E1", 1, citation)

        self.assertIn("13.4", result)
        self.assertNotIn("严重不良事件", result)

    def test_answer_citation_score_ignores_evidence_markers_and_document_ids(self):
        answer = "另一份文献 doc-09f3fa6d 提供补充说明。[E1] [E2] [E3]"
        citation = {"snippet": "Values were 1, 2, 3, and 9 in the source table."}

        self.assertEqual(main_module._answer_citation_score(answer, citation), 0)

    def test_partial_answer_evidence_moves_markers_and_binds_numeric_lines(self):
        answer = (
            "水肿完全消退比例为 64% vs. 44.2%。\n"
            "眼压升高比例为 20.5% vs. 2.3%。\n"
            "视力提升比例为 72.6% vs [E2]. 44.4%，P=0.018。"
        )
        citations = [
            {"snippet": "Macular edema resolved in 64% compared with 44.2%."},
            {"snippet": "The gain was 72.6% vs. 44.4%, P=0.018."},
            {"snippet": "IOP increase occurred in 20.5% vs. 2.3%."},
        ]

        result = main_module._bind_partial_answer_evidence(answer, citations)

        self.assertIn("64% vs. 44.2% [E1]。", result)
        self.assertIn("20.5% vs. 2.3% [E3]。", result)
        self.assertIn("72.6% vs. 44.4%，P=0.018 [E2]。", result)
        self.assertNotIn("vs [E2]", result)

    def test_rewrite_answer_references_does_not_confuse_chunk_position_with_reference_id(self):
        citations = [
            {"reference_id": "1", "snippet": "first chunk from document one"},
            {"reference_id": "1", "snippet": "second chunk from document one"},
            {"reference_id": "2", "snippet": "first chunk from document two"},
        ]

        result = main_module._rewrite_answer_references("Document one [1]. Document two [2].", citations)

        self.assertEqual(result, "Document one [E1]. Document two [E3].")

    def test_partial_answer_evidence_replaces_an_existing_marker_when_numeric_support_is_stronger(self):
        answer = "水肿完全消退比例为 64% vs. 44.2% [E1]。"
        citations = [
            {"snippet": "The groups received 7.1 and 7.4 injections."},
            {"snippet": "Macular edema resolved in 64% compared with 44.2%."},
        ]

        result = main_module._bind_partial_answer_evidence(answer, citations)

        self.assertEqual(result, "水肿完全消退比例为 64% vs. 44.2% [E2]。")

    def test_partial_answer_evidence_removes_unsupported_markers_when_supported_marker_exists(self):
        answer = "水肿完全消退比例为 64% vs. 44.2% [E1] [E2]。"
        citations = [
            {"snippet": "The groups received 7.1 and 7.4 injections."},
            {"snippet": "Macular edema resolved in 64% compared with 44.2%."},
        ]

        result = main_module._bind_partial_answer_evidence(answer, citations)

        self.assertEqual(result, "水肿完全消退比例为 64% vs. 44.2% [E2]。")

    def test_partial_answer_evidence_drops_markers_from_section_headings(self):
        answer = "### 研究一：联合治疗与单药治疗 [E1] [E2]"

        result = main_module._bind_partial_answer_evidence(answer, [{"snippet": "one"}, {"snippet": "two"}])

        self.assertEqual(result, "### 研究一：联合治疗与单药治疗")

    def test_partial_answer_evidence_keeps_markers_inside_the_active_reference_section(self):
        answer = (
            "**Study A [E1]:**\n"
            "* Follow-up was 24 months [E1] [E2].\n"
            "**Study B [E2]:**\n"
            "* Follow-up was 24 months [E1] [E2]."
        )
        citations = [
            {"reference_id": "1", "snippet": "Study A follow-up was 24 months."},
            {"reference_id": "2", "snippet": "Study B follow-up was 24 months."},
        ]

        result = main_module._bind_partial_answer_evidence(answer, citations)

        self.assertEqual(result.count("Follow-up was 24 months [E1]."), 1)
        self.assertEqual(result.count("Follow-up was 24 months [E2]."), 1)
        self.assertNotIn("24 months [E1] [E2]", result)

    def test_partial_answer_evidence_uses_reference_label_line_as_section_scope(self):
        answer = (
            "Reference document [E1] describes Study A.\n"
            "* Follow-up was 24 months [E1] [E2].\n"
            "Reference document [E2] describes Study B.\n"
            "* Follow-up was 24 months [E1] [E2]."
        )
        citations = [
            {"reference_id": "1", "snippet": "Study A follow-up was 24 months."},
            {"reference_id": "2", "snippet": "Study B follow-up was 24 months."},
        ]

        result = main_module._bind_partial_answer_evidence(answer, citations)

        self.assertEqual(result.count("Follow-up was 24 months [E1]."), 1)
        self.assertEqual(result.count("Follow-up was 24 months [E2]."), 1)

    def test_prune_unreferenced_evidence_renumbers_answer_and_citations(self):
        answer = "第一项由证据支持 [E2]。第二项由另一证据支持 [E4]。"
        citations = [
            {"chunk_id": "unused-1"},
            {"chunk_id": "used-2"},
            {"chunk_id": "unused-3"},
            {"chunk_id": "used-4"},
        ]

        next_answer, next_citations = main_module._prune_unreferenced_evidence(answer, citations)

        self.assertEqual(next_answer, "第一项由证据支持 [E1]。第二项由另一证据支持 [E2]。")
        self.assertEqual([item["chunk_id"] for item in next_citations], ["used-2", "used-4"])

    def test_product_answer_hides_internal_document_ids_and_source_label_lines(self):
        answer = (
            "根据文档 `doc-09f3fa6d6de8.pdf`（引用ID 1）的信息，结论如下。[1]\n"
            "**来源文档：** [doc-09f3fa6d6de8.pdf] (Ref 1) [1]\n"
            "结果没有显著差异。[1]"
        )

        result = main_module._product_lightrag_answer(answer, [{"reference_id": "1"}])

        self.assertNotIn("doc-09f3fa6d6de8", result)
        self.assertNotIn("来源文档：", result)
        self.assertNotIn("引用ID", result)
        self.assertIn("结果没有显著差异。[E1]", result)

    def test_answer_evidence_candidates_keep_strong_support_from_an_unmarked_reference(self):
        request = main_module.QueryRequest(question="比较两项研究", mode="mix", top_k=5)
        citations = [
            {"reference_id": "1", "chunk_id": "ref-1", "snippet": "Follow-up lasted 6 months."},
            {
                "reference_id": "2",
                "chunk_id": "ref-2",
                "snippet": "Macular edema resolved in 64% compared with 44.2% after 12 months.",
            },
        ]

        result = main_module._answer_evidence_citations(
            request,
            "The first study was cited [1].",
            "The second study reported 64% versus 44.2% after 12 months.",
            citations,
        )

        self.assertEqual(result[0]["chunk_id"], "ref-2")

    def test_limited_evidence_does_not_drop_candidates_only_because_raw_answer_omits_their_reference(self):
        request = main_module.QueryRequest(question="比较两项研究", mode="mix", top_k=5)
        citations = [
            {"reference_id": "2", "chunk_id": "ref-2", "snippet": "second study evidence"},
            {"reference_id": "1", "chunk_id": "ref-1", "snippet": "first study evidence"},
        ]

        result = main_module._limited_evidence_citations(request, citations, "Only marker [1] was generated.")

        self.assertEqual([item["chunk_id"] for item in result], ["ref-2", "ref-1"])

    def test_multi_source_question_reserves_evidence_for_each_upstream_reference(self):
        request = main_module.QueryRequest(
            question="请分别概括两篇论文各自的主要结论。",
            mode="mix",
            top_k=4,
        )
        citations = [
            {"reference_id": "1", "chunk_id": "ref-1-a", "snippet": "Result 64% 44.2% 20.5% 2.3%."},
            {"reference_id": "1", "chunk_id": "ref-1-b", "snippet": "Result 12.5 9.3 0.027 0.018."},
            {"reference_id": "1", "chunk_id": "ref-1-c", "snippet": "Result 617.7 292.2 572.6 337.2."},
            {"reference_id": "2", "chunk_id": "ref-2-a", "snippet": "The other study found no visual acuity difference."},
            {"reference_id": "2", "chunk_id": "ref-2-b", "snippet": "The other study reduced retinal thickness."},
        ]
        answer = "第一篇报告64%和44.2%。第二篇发现视力无显著差异，并降低视网膜厚度。"

        result = main_module._answer_evidence_citations(request, "Answer [1].", answer, citations)

        self.assertEqual({item["reference_id"] for item in result}, {"1", "2"})
        self.assertLessEqual(len(result), 4)

    def test_table_row_answer_uses_structured_cells_without_internal_ids(self):
        request = main_module.QueryRequest(
            question="Table 3 中两组 Mean (SD) letter score 分别是多少？",
            mode="mix",
            top_k=5,
        )
        citations = [
            {
                "title": "Medical paper.pdf",
                "asset_id": "asset-table-3",
                "_asset_item": {
                    "id": "asset-table-3",
                    "asset_type": "table",
                    "caption": "Table 3. 24-Week Study Outcomes",
                    "table": {
                        "rows": [
                            [
                                {
                                    "text": (
                                        "<table><tr><td>Outcome</td><td>Dexamethasone + Ranibizumab</td>"
                                        "<td>Sham + Ranibizumab</td><td>Adjusted Difference</td></tr>"
                                        "<tr><td>Mean (SD) letter score</td><td>66 (13.4)</td>"
                                        "<td>66 (15.1)</td><td>NA</td></tr></table>"
                                    )
                                }
                            ]
                        ]
                    },
                },
            }
        ]

        answer = main_module._compose_table_row_answer(request, citations)

        self.assertIn("66 (13.4)", answer)
        self.assertIn("66 (15.1)", answer)
        self.assertIn("[1]", answer)
        self.assertNotIn("asset-table-3", answer)

    def test_table_row_answer_repairs_header_continuation_split_into_first_data_row(self):
        request = main_module.QueryRequest(
            question="表格中两组 Mean score 分别是多少？",
            mode="mix",
            top_k=5,
        )
        asset = {
            "id": "asset-table-generic",
            "asset_type": "table",
            "caption": "Study outcomes",
            "table": {
                "rows": [
                    [
                        {
                            "text": (
                                "<table><tr><td>Outcome</td><td>Treatment +</td><td>Control</td></tr>"
                                "<tr><td>No. enrolled</td><td>Drug A 63</td><td>64</td></tr>"
                                "<tr><td>Mean score</td><td>66 (13.4)</td><td>66 (15.1)</td></tr></table>"
                            )
                        }
                    ]
                ]
            },
        }
        citations = [{"title": "paper.pdf", "asset_id": asset["id"], "_asset_item": asset}]

        rows = main_module._structured_table_rows(asset)
        answer = main_module._compose_table_row_answer(request, citations)

        self.assertEqual(rows[0][1]["text"], "Treatment + Drug A")
        self.assertEqual(rows[1][1]["text"], "63")
        self.assertIn("Treatment + Drug A：66 (13.4)", answer)

    def test_table_header_repair_leaves_complete_headers_and_text_values_unchanged(self):
        asset = {
            "asset_type": "table",
            "table": {
                "rows": [
                    [{"text": "Metric"}, {"text": "Treatment group"}],
                    [{"text": "Status"}, {"text": "Drug A response"}],
                ]
            },
        }

        rows = main_module._structured_table_rows(asset)

        self.assertEqual(rows[0][1]["text"], "Treatment group")
        self.assertEqual(rows[1][1]["text"], "Drug A response")

    def test_figure_label_does_not_match_a_table_only_by_visual_sequence(self):
        asset = {
            "id": "asset-table-1",
            "asset_type": "table",
            "caption": "Table 1. Baseline characteristics",
            "raw": {"img_path": "images/table-1.jpg"},
            "table": {"rows": [[{"text": "Characteristic"}]]},
        }
        targets = main_module._asset_query_targets("Figure 2 中两组 24 周视力变化趋势")

        score = main_module._asset_query_score(asset, [], {"asset-table-1": {"figure": 2}}, targets)

        self.assertEqual(score, 0)

    def test_figure_asset_score_uses_numeric_query_context_to_disambiguate_same_label(self):
        targets = main_module._asset_query_targets("Figure 2 中两组 24 周视力变化趋势")
        older = {
            "id": "asset-image-2",
            "asset_type": "image",
            "caption": "Figure 2. Baseline versus final image after 12 months",
        }
        target = {
            "id": "asset-chart-1",
            "asset_type": "image",
            "caption": "Figure 2. Mean change across 24 weeks",
        }

        older_score = main_module._asset_query_score(older, [], {}, targets)
        target_score = main_module._asset_query_score(target, [], {}, targets)

        self.assertGreater(target_score, older_score)

    def test_explicit_figure_query_keeps_direct_asset_over_number_dense_text_chunk(self):
        request = main_module.QueryRequest(
            question="Figure 2 中两组 24 周视力变化趋势是什么？",
            mode="mix",
            top_k=5,
        )
        answer = "24 周内两组平均变化为 1.9 和 2.5，差异 -0.3，P=.76。"
        citations = [
            {
                "reference_id": "1",
                "chunk_id": "asset:asset-chart-1",
                "source_type": "asset",
                "asset_id": "asset-chart-1",
                "snippet": "Figure 2. Mean change across 24 weeks",
            },
            {
                "reference_id": "1",
                "chunk_id": "text-chunk",
                "source_type": "lightrag_final",
                "asset_id": "asset-table-3",
                "snippet": "At 24 weeks values were 1.9 and 2.5; adjusted difference -0.3; P=.76.",
            },
        ]

        result = main_module._answer_evidence_citations(request, "Answer [1]", answer, citations)

        self.assertEqual([item["chunk_id"] for item in result], ["asset:asset-chart-1"])

    def test_explicit_figure_asset_ranking_prefers_query_match_score_before_answer_overlap(self):
        request = main_module.QueryRequest(
            question="Figure 2 中两组 24 周视力变化趋势是什么？",
            mode="mix",
            top_k=5,
        )
        citations = [
            {
                "chunk_id": "asset:asset-chart-1",
                "source_type": "asset",
                "asset_id": "asset-chart-1",
                "score": 1110,
                "snippet": "Figure 2. Mean change across 24 weeks",
            },
            {
                "chunk_id": "asset:asset-image-other",
                "source_type": "asset",
                "asset_id": "asset-image-other",
                "score": 1100,
                "snippet": "Figure 2. Monotherapy result 1.9 2.5 -0.3 .76 after 12 months",
            },
        ]

        result = main_module._prefer_asset_query_evidence(
            request,
            citations,
            "The answer reports 1.9, 2.5, -0.3 and P=.76.",
        )

        self.assertEqual(result[0]["chunk_id"], "asset:asset-chart-1")

    def test_partial_answer_evidence_scopes_numbered_study_sections_by_reference_order(self):
        answer = (
            "### 1. Paper one\n"
            "* Follow-up was 24 months [E1] [E2].\n"
            "### 2. Paper two\n"
            "* Follow-up was 24 months [E1] [E2]."
        )
        citations = [
            {"reference_id": "2", "snippet": "Study two follow-up was 24 months."},
            {"reference_id": "1", "snippet": "Study one follow-up was 24 months."},
        ]

        result = main_module._bind_partial_answer_evidence(answer, citations)

        self.assertEqual(result.count("Follow-up was 24 months [E2]."), 1)
        self.assertEqual(result.count("Follow-up was 24 months [E1]."), 1)

    def test_partial_answer_evidence_scopes_chinese_ordinal_paper_sections(self):
        answer = (
            "### 第一篇论文：联合治疗研究\n"
            "* 主要结论 [E1] [E2]。\n"
            "### 第二篇论文：另一项治疗研究\n"
            "* 主要结论 [E1] [E2]。"
        )
        citations = [
            {"reference_id": "1", "snippet": "第一篇论文的主要结论。"},
            {"reference_id": "2", "snippet": "第二篇论文的主要结论。"},
        ]

        result = main_module._bind_partial_answer_evidence(answer, citations)

        self.assertEqual(result.count("主要结论 [E1]。"), 1)
        self.assertEqual(result.count("主要结论 [E2]。"), 1)

    def test_partial_answer_evidence_removes_out_of_scope_markers_without_support(self):
        answer = (
            "### 第一篇论文：研究一\n"
            "* 第一篇结论 [E1]。\n"
            "### 第二篇论文：研究二\n"
            "* 无法由第二篇证据验证的补充描述 [E1]。"
        )
        citations = [
            {"reference_id": "1", "snippet": "第一篇结论。"},
            {"reference_id": "2", "snippet": "第二篇只报告视网膜厚度。"},
        ]

        result = main_module._bind_partial_answer_evidence(answer, citations)

        self.assertIn("* 无法由第二篇证据验证的补充描述。", result)
        self.assertNotIn("补充描述 [E1]", result)

    def test_partial_answer_evidence_covers_each_reference_in_comparison_summary(self):
        answer = (
            "### 1. Paper one\n"
            "First result [E1].\n"
            "### 2. Paper two\n"
            "Second result [E2].\n"
            "### 总结对比\n"
            "| 主要结果 | 12 months: 64% vs 44.2% | 6 months: no visual difference [E1] |"
        )
        citations = [
            {"reference_id": "1", "snippet": "12 months 64% 44.2% 20.5% 18% 12.5 9.3."},
            {"reference_id": "2", "snippet": "At 6 months there was no visual difference."},
        ]

        result = main_module._bind_partial_answer_evidence(answer, citations)

        summary_line = result.splitlines()[-1]
        self.assertIn("[E1]", summary_line)
        self.assertIn("[E2]", summary_line)

    def test_public_citation_data_removes_internal_asset_sorting_metadata(self):
        citations = [
            {
                "chunk_id": "table3",
                "snippet": "<table></table>",
                "asset_id": "tb-3",
                "asset_ids": ["tb-3"],
                "asset_captions": ["Table 3. 24-Week Study Outcomes"],
                "_lightrag_asset_items": [
                    {"id": "tb-3", "caption": "Table 3. 24-Week Study Outcomes", "table": {"rows": []}}
                ],
            }
        ]

        public = main_module._public_citation_data(citations)

        self.assertEqual(public[0]["asset_id"], "tb-3")
        self.assertNotIn("asset_ids", public[0])
        self.assertNotIn("asset_captions", public[0])
        self.assertNotIn("_lightrag_asset_items", public[0])

    def test_attach_citation_asset_metadata_sets_asset_id_when_existing_value_is_null(self):
        citation = {"asset_id": None}

        main_module._attach_citation_asset_metadata(
            citation,
            [{"id": "tb-3", "asset_type": "table", "caption": "Table 3. 24-Week Study Outcomes"}],
        )

        self.assertEqual(citation["asset_id"], "tb-3")

    def test_query_response_keeps_readable_source_title_for_evidence_pack(self):
        def query_with_source_title(question, mode, top_k, **kwargs):
            return QueryResponse(
                answer="蔡峰最近在做 AI 应用项目实践。 [1]",
                citations=[
                    {
                        "reference_id": "1",
                        "document_id": "doc-demo#page=3#chunk=chunk-sidecar-12",
                        "chunk_id": "chunk-12",
                        "title": "doc-demo#page=3#chunk=chunk-sidecar-12",
                        "source_title": "蔡峰_AI项目经理_产品项目复合版.pdf",
                        "source": "蔡峰_AI项目经理_产品项目复合版.pdf",
                        "snippet": "2026.03-至今 AI 应用项目经验 方向：RAG 知识库 / 多 Agent 协作。",
                    }
                ],
                raw={"answer": {"response": "蔡峰最近在做 AI 应用项目实践。 [1]", "references": []}},
            )

        self.fake_client.query_data = query_with_source_title

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "蔡峰最近在做什么？", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["citations"][0]["source_title"], "蔡峰_AI项目经理_产品项目复合版.pdf")
        self.assertEqual(body["evidence_pack"][0]["source_title"], "蔡峰_AI项目经理_产品项目复合版.pdf")

    def test_query_does_not_fabricate_evidence_when_reference_id_is_missing(self):
        def query_without_reference_id(question, mode, top_k, **kwargs):
            return QueryResponse(
                answer="蔡峰目前专注 AI 应用项目实践。 [1]",
                citations=[
                    {
                        "document_id": "doc-resume",
                        "chunk_id": "chunk-unlinked",
                        "title": "简历.pdf",
                        "snippet": "自我评价：面向 AI 项目经理方向。",
                    }
                ],
                raw={"answer": {"response": "蔡峰目前专注 AI 应用项目实践。 [1]"}},
            )

        self.fake_client.query_data = query_without_reference_id

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "蔡峰最近在做什么？", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["citations"][0]["evidence_id"], "E1")
        self.assertEqual(body["evidence_pack"][0]["evidence_id"], "E1")
        self.assertIn("[E1]", body["answer"])

    def test_query_does_not_map_unmatched_answer_reference_to_first_chunk(self):
        def query_with_unmatched_reference(question, mode, top_k, **kwargs):
            return QueryResponse(
                answer="蔡峰目前专注 AI 应用项目实践。 [6]",
                citations=[
                    {
                        "reference_id": "1",
                        "document_id": "doc-resume",
                        "chunk_id": "chunk-1",
                        "title": "简历.pdf",
                        "snippet": "自我评价：面向 AI 项目经理方向。",
                    }
                ],
                raw={"answer": {"response": "蔡峰目前专注 AI 应用项目实践。 [6]"}},
            )

        self.fake_client.query_data = query_with_unmatched_reference

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "蔡峰最近在做什么？", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["citations"], [])
        self.assertEqual(body["evidence_pack"], [])
        self.assertNotIn("[E1]", body["answer"])
        self.assertNotIn("[6]", body["answer"])

    def test_query_planner_extracts_person_and_time_range_for_lightrag_keywords(self):
        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "蔡峰2012到2015年在做什么？", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        call = self.fake_client.last_query_data_call
        self.assertIn("蔡峰", call["ll_keywords"])
        self.assertIn("2012", call["ll_keywords"])
        self.assertIn("2015", call["ll_keywords"])
        rewrite = response.json()["debug"]["query_rewrite"]
        self.assertEqual(rewrite["person"], "蔡峰")
        self.assertEqual(rewrite["time_range"], {"start": "2012", "end": "2015"})
        self.assertEqual(rewrite["temporal_focus"], "range")
        self.assertEqual(response.json()["raw"]["query_rewrite"], rewrite)

    def test_query_planner_extracts_first_job_constraint_without_llm_call(self):
        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "蔡峰第一份工作是哪个公司？做什么的？", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        call = self.fake_client.last_query_data_call
        self.assertIn("蔡峰", call["ll_keywords"])
        self.assertIn("第一份", call["ll_keywords"])
        self.assertIn("最早", call["ll_keywords"])
        rewrite = response.json()["debug"]["query_rewrite"]
        self.assertEqual(rewrite["temporal_focus"], "first")
        self.assertEqual(rewrite["call_count"], 0)
        self.assertEqual(rewrite["total_tokens"], 0)

    def test_query_request_can_override_lightrag_retrieval_options(self):
        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={
                "question": "项目经历",
                "mode": "mix",
                "top_k": 3,
                "chunk_top_k": 12,
                "enable_rerank": False,
                "hl_keywords": ["项目经历"],
                "ll_keywords": ["交付"],
                "max_entity_tokens": 4000,
                "max_relation_tokens": 5000,
                "max_total_tokens": 16000,
            },
        )

        self.assertEqual(response.status_code, 200)
        call = self.fake_client.last_query_data_call
        self.assertEqual(call["chunk_top_k"], 12)
        self.assertFalse(call["enable_rerank"])
        self.assertEqual(call["hl_keywords"], ["项目经历"])
        self.assertEqual(call["ll_keywords"], ["交付"])
        self.assertEqual(call["max_entity_tokens"], 4000)
        self.assertEqual(call["max_relation_tokens"], 5000)
        self.assertEqual(call["max_total_tokens"], 16000)
        self.assertEqual(response.json()["debug"]["rerank_status"], "disabled_product_postprocess")
        self.assertEqual(response.json()["debug"]["lightrag_rerank_status"], "disabled")

    def test_query_plan_only_contains_retrieval_parameters_and_is_audited(self):
        expected_plan = {
            "mode": "mix",
            "top_k": 3,
            "chunk_top_k": 12,
            "enable_rerank": False,
            "hl_keywords": ["项目经历"],
            "ll_keywords": ["交付"],
            "max_entity_tokens": 4000,
            "max_relation_tokens": 5000,
            "max_total_tokens": 16000,
            "include_references": False,
            "include_chunk_content": False,
        }

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={
                "question": "项目经历",
                "mode": "mix",
                "top_k": 3,
                "chunk_top_k": 12,
                "enable_rerank": False,
                "hl_keywords": ["项目经历"],
                "ll_keywords": ["交付"],
                "max_entity_tokens": 4000,
                "max_relation_tokens": 5000,
                "max_total_tokens": 16000,
                "include_references": False,
                "include_chunk_content": False,
                "diagnostic_retrieval": True,
            },
        )
        events = self.client.get(
            "/v1/model-usage/events",
            params={"knowledge_base_id": "kb-a", "operation": "query_data"},
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["debug"]["query_plan"], expected_plan)
        self.assertEqual(response.json()["raw"]["query_plan"], expected_plan)
        self.assertEqual(events.status_code, 200, events.text)
        self.assertEqual(len(events.json()), 1)
        self.assertEqual(events.json()[0]["raw_json"]["query_plan"], expected_plan)

    def test_query_can_request_lightrag_retrieval_diagnostic(self):
        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "诊断检索", "mode": "mix", "top_k": 2, "diagnostic_retrieval": True},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.fake_client.query_retrieval_data_calls, 1)
        self.assertEqual(self.fake_client.last_query_retrieval_data_call["mode"], "mix")
        self.assertIn("retrieval_diagnostic", response.json()["raw"])

    def test_query_retrieval_kwargs_exclude_answer_only_prompt(self):
        request = main_module.QueryRequest(
            question="诊断检索",
            mode="mix",
            top_k=2,
            diagnostic_retrieval=True,
        )

        kwargs = main_module._query_retrieval_kwargs(request)

        self.assertNotIn("user_prompt", kwargs)
        self.assertEqual(kwargs["include_references"], True)

    def test_lightrag_client_uses_dedicated_backend_for_new_knowledge_base(self):
        from rag_fusion_api.main import get_lightrag_client

        store = ProductStore(self.db_path)
        store.ensure_knowledge_base("kb-a")
        manager = FakeWorkspaceManager()
        settings = Settings(
            product_db_path=str(self.db_path),
            lightrag_base_url="http://127.0.0.1:9621",
            lightrag_workspace_port_start=9630,
        )

        client = get_lightrag_client("kb-a", settings, store, manager)

        self.assertEqual(client._settings.lightrag_base_url, "http://127.0.0.1:9630")
        self.assertEqual(manager.backends[0]["base_url"], "http://127.0.0.1:9630")
        self.assertEqual(manager.backends[0]["port"], 9630)
        self.assertFalse(manager.backends[0]["is_legacy"])

    def test_create_and_list_knowledge_bases(self):
        created = self.client.post(
            "/v1/knowledge-bases",
            json={"id": "kb-a", "name": "Knowledge A", "description": "Demo"},
        )
        listed = self.client.get("/v1/knowledge-bases")

        self.assertEqual(created.status_code, 200)
        self.assertEqual(created.json()["id"], "kb-a")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.json()[0]["name"], "Knowledge A")

    def test_delete_knowledge_base_is_verified_and_retains_audit_records(self):
        self.client.post(
            "/v1/knowledge-bases",
            json={"id": "kb-delete", "name": "Delete Me", "description": ""},
        )
        self.client.post(
            "/v1/knowledge-bases/kb-delete/documents/texts",
            json={"texts": ["hello"], "file_sources": ["kb-delete/demo.txt"]},
        )
        store = ProductStore(self.db_path)
        store.update_document_index_state("kb-delete", "kb-delete/demo.txt", "indexed")
        store.record_model_usage(
            provider="test",
            model="audit",
            operation="before_kb_delete",
            status="succeeded",
            knowledge_base_id="kb-delete",
            document_id="kb-delete/demo.txt",
        )
        self.fake_client.documents = [
            {
                "id": "upstream-delete",
                "file_path": "kb-delete/demo.txt",
                "metadata": {},
            }
        ]

        deleted = self.client.delete("/v1/knowledge-bases/kb-delete")
        self.fake_client.documents = []
        completed = self.client.get(
            f"/v1/knowledge-bases/kb-delete/lifecycle-operations/{deleted.json()['id']}"
        )
        listed = self.client.get("/v1/knowledge-bases")
        documents = self.client.get("/v1/knowledge-bases/kb-delete/documents")
        rejected_upload = self.client.post(
            "/v1/knowledge-bases/kb-delete/documents/texts",
            json={"texts": ["new"], "file_sources": ["kb-delete/new.txt"]},
        )

        self.assertEqual(deleted.status_code, 202, deleted.text)
        self.assertEqual(deleted.json()["stage"], "waiting_upstream_delete")
        self.assertEqual(completed.json()["status"], "succeeded")
        self.assertNotIn("kb-delete", [item["id"] for item in listed.json()])
        self.assertEqual(documents.json(), [])
        self.assertEqual(rejected_upload.status_code, 409)
        self.assertEqual(
            store.summarize_model_usage(knowledge_base_id="kb-delete")["total_calls"],
            1,
        )

    def test_delete_knowledge_base_waits_for_every_upstream_document(self):
        store = ProductStore(self.db_path)
        store.ensure_knowledge_base("kb-delete", name="Delete Me")
        for document_id in ("doc-a", "doc-b"):
            store.record_document(
                "kb-delete",
                document_id,
                f"{document_id}.pdf",
                f"{document_id}.pdf",
                "indexed",
            )
        self.fake_client.documents = [
            {"id": "up-a", "file_path": "doc-a.pdf", "metadata": {}},
            {"id": "up-b", "file_path": "doc-b.pdf", "metadata": {}},
        ]

        started = self.client.delete("/v1/knowledge-bases/kb-delete")
        self.fake_client.documents = [
            {"id": "up-b", "file_path": "doc-b.pdf", "metadata": {}}
        ]
        partial = self.client.get(
            f"/v1/knowledge-bases/kb-delete/lifecycle-operations/{started.json()['id']}"
        )
        self.fake_client.documents = []
        completed = self.client.get(
            f"/v1/knowledge-bases/kb-delete/lifecycle-operations/{started.json()['id']}"
        )

        self.assertEqual(partial.json()["status"], "running")
        self.assertEqual(partial.json()["stage"], "waiting_upstream_delete")
        self.assertEqual(completed.json()["status"], "succeeded")
        self.assertEqual(len(self.fake_client.delete_calls), 1)
        self.assertEqual(set(self.fake_client.delete_calls[0]), {"up-a", "up-b"})

    def test_delete_knowledge_base_partial_failure_can_retry_same_operation(self):
        store = ProductStore(self.db_path)
        store.ensure_knowledge_base("kb-delete", name="Delete Me")
        store.record_document(
            "kb-delete",
            "doc-a",
            "doc-a.pdf",
            "doc-a.pdf",
            "indexed",
        )
        self.fake_client.documents = [
            {
                "id": "up-a",
                "file_path": "doc-a.pdf",
                "metadata": {
                    "deletion_failed": True,
                    "deletion_failure_stage": "graph_cleanup",
                },
            }
        ]

        started = self.client.delete("/v1/knowledge-bases/kb-delete")
        failed = self.client.get(
            f"/v1/knowledge-bases/kb-delete/lifecycle-operations/{started.json()['id']}"
        )
        self.fake_client.documents[0]["metadata"] = {}
        retried = self.client.post(
            f"/v1/knowledge-bases/kb-delete/lifecycle-operations/{started.json()['id']}/retry"
        )
        self.fake_client.documents = []
        completed = self.client.get(
            f"/v1/knowledge-bases/kb-delete/lifecycle-operations/{started.json()['id']}"
        )

        self.assertEqual(failed.json()["status"], "recovery_required")
        self.assertEqual(retried.json()["stage"], "waiting_upstream_delete")
        self.assertEqual(retried.json()["id"], started.json()["id"])
        self.assertEqual(completed.json()["status"], "succeeded")
        self.assertEqual(len(self.fake_client.delete_calls), 2)

    def test_delete_knowledge_base_removes_dedicated_workspace_runtime(self):
        store = ProductStore(self.db_path)
        store.ensure_knowledge_base("kb-runtime", name="Runtime")
        backend = store.ensure_lightrag_backend(
            "kb-runtime",
            "http://127.0.0.1:9621",
            9630,
        )
        runtime_dir = self.workspace_root / str(backend["workspace"])
        (runtime_dir / "storage").mkdir(parents=True)
        (runtime_dir / "storage" / "marker.json").write_text("{}", encoding="utf-8")

        started = self.client.delete("/v1/knowledge-bases/kb-runtime")
        completed = self.client.get(
            f"/v1/knowledge-bases/kb-runtime/lifecycle-operations/{started.json()['id']}"
        )

        self.assertEqual(completed.json()["status"], "succeeded")
        self.assertFalse(runtime_dir.exists())

    def test_document_page_returns_requested_slice_and_total(self):
        store = ProductStore(self.db_path)
        store.ensure_knowledge_base("kb-page")
        for index in range(1000):
            store.record_document(
                "kb-page",
                f"doc-{index:04d}",
                f"Document {index:04d}",
                f"document-{index:04d}.pdf",
                "indexed",
            )

        response = self.client.get(
            "/v1/knowledge-bases/kb-page/documents/page?limit=50&offset=50"
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["total"], 1000)
        self.assertEqual(body["limit"], 50)
        self.assertEqual(body["offset"], 50)
        self.assertEqual(len(body["items"]), 50)

    def test_document_summary_counts_only_visible_documents(self):
        store = ProductStore(self.db_path)
        store.ensure_knowledge_base("kb-summary")
        store.record_document("kb-summary", "doc-a", "A", "a.pdf", "indexed")
        store.record_document("kb-summary", "doc-b", "B", "b.pdf", "failed")
        store.soft_delete_document("kb-summary", "doc-b")

        response = self.client.get(
            "/v1/knowledge-bases/kb-summary/document-summary"
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["document_count"], 1)
        self.assertEqual(response.json()["indexed_count"], 1)

    def test_text_submission_records_document_and_task(self):
        response = self.client.post(
            "/v1/knowledge-bases/kb-a/documents/texts",
            json={"texts": ["hello"], "file_sources": ["kb-a/demo.txt"]},
        )
        documents = self.client.get("/v1/knowledge-bases/kb-a/documents")
        tasks = self.client.get("/v1/tasks")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(documents.json()[0]["id"], "kb-a/demo.txt")
        self.assertEqual(tasks.json()[0]["task_id"], "insert-123")

    def test_file_upload_records_document_and_task(self):
        response = self.client.post(
            "/v1/knowledge-bases/kb-a/documents/files",
            files={"file": ("demo.md", b"# Demo", "text/markdown")},
        )

        store = ProductStore(self.db_path)
        document = store.list_documents("kb-a")[0]
        task = store.list_tasks()[0]

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["document_id"], "kb-a/demo.md")
        self.assertEqual(document["id"], "kb-a/demo.md")
        self.assertEqual(document["title"], "demo.md")
        self.assertEqual(document["status"], "submitted")
        self.assertEqual(task["task_id"], "upload-123")
        self.assertEqual(task["document_id"], "kb-a/demo.md")
        self.assertEqual(task["stage"], "ingestion_full")

    def test_quick_file_upload_forwards_mode_and_records_task_stage(self):
        response = self.client.post(
            "/v1/knowledge-bases/kb-a/documents/files",
            data={"indexing_mode": "quick"},
            files={"file": ("demo.pdf", b"pdf", "application/pdf")},
        )

        task = ProductStore(self.db_path).list_tasks()[0]

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.fake_client.upload_calls[-1][-1], "quick")
        self.assertEqual(task["stage"], "ingestion_quick")

    def test_recover_abnormal_tasks_calls_lightrag(self):
        response = self.client.post("/v1/tasks/recover")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "reprocessing_started")
        self.assertEqual(self.fake_client.recovery_calls, 1)
    def test_knowledge_base_scoped_status_and_recovery_use_scoped_client(self):
        calls = []

        def scoped_client(knowledge_base_id=None):
            calls.append(knowledge_base_id)
            return self.fake_client

        app.dependency_overrides[get_lightrag_client] = scoped_client
        self.client.post(
            "/v1/knowledge-bases/kb-a/documents/texts",
            json={"texts": ["hello"], "file_sources": ["kb-a/demo.txt"]},
        )
        pipeline = self.client.get("/v1/knowledge-bases/kb-a/pipeline-status")
        task = self.client.get("/v1/knowledge-bases/kb-a/tasks/insert-123")
        recovery = self.client.post("/v1/knowledge-bases/kb-a/tasks/recover")

        self.assertEqual(pipeline.status_code, 200)
        self.assertEqual(task.status_code, 200)
        self.assertEqual(recovery.status_code, 200)
        self.assertEqual(calls, ["kb-a", "kb-a", "kb-a", "kb-a"])

    def test_polling_task_updates_product_task_and_document_status(self):
        self.client.post(
            "/v1/knowledge-bases/kb-a/documents/texts",
            json={"texts": ["hello"], "file_sources": ["kb-a/demo.txt"]},
        )

        response = self.client.get("/v1/tasks/insert-123")

        self.assertEqual(response.status_code, 200)
        store = ProductStore(self.db_path)
        stored_task = store.list_tasks()[0]
        stored_document = store.list_documents("kb-a")[0]
        self.assertEqual(stored_task["status"], "processed")
        self.assertEqual(stored_document["status"], "processed")

    def test_text_submission_generates_chunk_preview(self):
        response = self.client.post(
            "/v1/knowledge-bases/kb-a/documents/texts",
            json={"texts": ["alpha\n\nbeta"], "file_sources": ["kb-a/demo.md"]},
        )
        chunks = self.client.get("/v1/knowledge-bases/kb-a/documents/kb-a/demo.md/chunks")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(chunks.status_code, 200)
        self.assertIn("alpha", chunks.json()[0]["content"])

    def test_file_upload_records_file_metadata_and_chunk_preview(self):
        content = b"# Demo\n\nalpha"
        response = self.client.post(
            "/v1/knowledge-bases/kb-a/documents/files",
            files={"file": ("demo.md", content, "text/markdown")},
        )
        document = self.client.get("/v1/knowledge-bases/kb-a/documents/kb-a/demo.md")
        chunks = self.client.get("/v1/knowledge-bases/kb-a/documents/kb-a/demo.md/chunks")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(document.json()["file_size"], len(content))
        self.assertEqual(document.json()["mime_type"], "text/markdown")
        self.assertEqual(document.json()["chunk_count"], 1)
        self.assertIn("Demo", chunks.json()[0]["content"])
    def test_query_response_does_not_use_product_chunk_snippet_when_citation_has_no_snippet(self):
        def query_without_snippet(question, mode, top_k):
            return QueryResponse(
                answer="generated answer [E1]",
                citations=[
                    {
                        "document_id": "kb-a/demo.md",
                        "chunk_id": None,
                        "title": "demo.md",
                        "snippet": None,
                        "score": None,
                    }
                ],
                raw={"data": {"status": "success"}},
            )

        self.fake_client.query_data = query_without_snippet
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "kb-a/demo.md", "demo.md", "demo.md", "processed")
        store.replace_document_chunks(
            "kb-a",
            "kb-a/demo.md",
            [{"chunk_index": 0, "content": "alpha chunk preview", "source_name": "demo.md"}],
        )

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "question", "mode": "hybrid", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["citations"][0]["snippet"])

    def test_query_preserves_lightrag_answer_as_final_answer(self):
        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "question", "mode": "vector", "top_k": 5},
        )
        usage = self.client.get(
            "/v1/model-usage/summary",
            params={"knowledge_base_id": "kb-a"},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(self.fake_client.query_data_calls, 1)
        self.assertEqual(self.fake_client.query_retrieval_data_calls, 0)
        self.assertEqual(body["answer"], "generated answer [E1]")
        self.assertEqual(body["answer_sections"][0]["text"], "generated answer [E1]")
        self.assertEqual(body["answer_sections"][0]["evidence_ids"], ["E1"])
        self.assertEqual(body["debug"]["generator_model"], "lightrag")
        self.assertNotIn("evidence_composer", usage.json()["by_model"])

    def test_query_displays_only_the_upstream_bound_same_file_chunk(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-shared", "shared.pdf", "shared.pdf", "indexed")
        store.replace_traceable_chunks(
            "kb-a",
            "doc-shared",
            [
                {
                    "id": "product-chunk-1",
                    "chunk_index": 0,
                    "text": "First nearby fact.",
                    "source_type": "text",
                    "source_block_ids": [],
                },
                {
                    "id": "product-chunk-3",
                    "chunk_index": 1,
                    "text": "Another nearby fact.",
                    "source_type": "text",
                    "source_block_ids": [],
                },
            ],
        )

        def query_bound_second_chunk(question, mode, top_k, **kwargs):
            return QueryResponse(
                answer="The second fact is supported [E2].",
                citations=[
                    {
                        "evidence_id": "E2",
                        "reference_id": "1",
                        "document_id": "shared.pdf",
                        "chunk_id": "lightrag-chunk-2",
                        "title": "shared.pdf",
                        "snippet": "The second fact is supported.",
                    }
                ],
                raw={
                    "answer": {
                        "evidence_binding_status": "valid",
                        "invalid_evidence_ids": [],
                    },
                    "data": {"chunks": []},
                },
            )

        self.fake_client.query_data = query_bound_second_chunk

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "Which fact is second?", "mode": "mix", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["answer"], "The second fact is supported [E2].")
        self.assertEqual(len(body["citations"]), 1)
        self.assertEqual(body["citations"][0]["evidence_id"], "E2")
        self.assertEqual(body["evidence_pack"][0]["evidence_id"], "E2")
        self.assertEqual(body["answer_sections"][0]["evidence_ids"], ["E2"])
        self.assertEqual(body["citations"][0]["chunk_id"], "lightrag-chunk-2")

    def test_query_preserves_upstream_field_validation_audit(self):
        def query_with_corrected_binding(question, mode, top_k, **kwargs):
            return QueryResponse(
                answer="The CST score was 66 (13.4) [E1].",
                citations=[
                    {
                        "evidence_id": "E1",
                        "document_id": "demo.pdf",
                        "chunk_id": "chunk-1",
                        "title": "demo.pdf",
                        "snippet": "The CST score was 66 (13.4).",
                    }
                ],
                raw={
                    "answer": {
                        "evidence_binding_status": "valid",
                        "invalid_evidence_ids": [],
                        "uncited_segments": [],
                        "fact_validation_errors": [],
                        "evidence_binding_retry_count": 1,
                        "evidence_binding_initial_status": "invalid",
                        "initial_fact_validation_errors": [
                            {
                                "type": "unsupported_technical_term",
                                "value": "CRT",
                                "evidence_ids": ["E1"],
                            }
                        ],
                        "initial_invalid_evidence_ids": [],
                        "initial_uncited_segments": ["Uncited heading"],
                        "evidence_binding_correction_status": "valid",
                        "correction_fact_validation_errors": [],
                        "correction_invalid_evidence_ids": [],
                        "correction_uncited_segments": [],
                    }
                },
            )

        self.fake_client.query_data = query_with_corrected_binding

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "What was the CST score?", "mode": "mix", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        validation = response.json()["raw"]["evidence_binding_validation"]
        self.assertEqual(validation["fact_validation_errors"], [])
        self.assertEqual(validation["retry_count"], 1)
        self.assertEqual(validation["initial_status"], "invalid")
        self.assertEqual(validation["initial_fact_validation_errors"][0]["value"], "CRT")
        self.assertEqual(validation["correction_status"], "valid")
        self.assertEqual(validation["correction_fact_validation_errors"], [])
        self.assertEqual(validation["initial_uncited_segments"], ["Uncited heading"])
        self.assertEqual(validation["correction_uncited_segments"], [])

    def test_query_fails_closed_for_stale_evidence_binding_contract(self):
        def query_with_stale_binding(question, mode, top_k, **kwargs):
            return QueryResponse(
                answer="A stale answer was accepted [E1].",
                citations=[
                    {
                        "evidence_id": "E1",
                        "document_id": "demo.pdf",
                        "chunk_id": "chunk-1",
                        "title": "demo.pdf",
                        "snippet": "A stale answer was accepted.",
                    }
                ],
                raw={
                    "answer": {
                        "evidence_binding_version": "chunk-bindings-v17",
                        "evidence_binding_status": "valid",
                        "invalid_evidence_ids": [],
                        "uncited_segments": [],
                        "fact_validation_errors": [],
                    }
                },
            )

        self.fake_client.query_data = query_with_stale_binding

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "What was accepted?", "mode": "mix", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["answer"], "现有资料不足以提供可核验的答案。")
        self.assertEqual(body["citations"], [])
        validation = body["raw"]["evidence_binding_validation"]
        self.assertEqual(validation["upstream_version"], "chunk-bindings-v17")
        self.assertEqual(validation["required_version"], "chunk-bindings-v18")

    def test_query_fails_closed_when_lightrag_answer_has_no_valid_binding(self):
        def query_unbound(question, mode, top_k, **kwargs):
            return QueryResponse(
                answer="A fluent answer without evidence.",
                citations=[],
                raw={
                    "answer": {
                        "evidence_binding_status": "unbound",
                        "invalid_evidence_ids": [],
                    },
                    "data": {"chunks": []},
                },
            )

        self.fake_client.query_data = query_unbound

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "question", "mode": "mix", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["answer"], "现有资料不足以提供可核验的答案。")
        self.assertEqual(body["citations"], [])
        self.assertEqual(body["debug"]["answer_grounding"], "insufficient_evidence")

    def test_query_fails_closed_when_upstream_reports_uncited_segments(self):
        def query_with_partial_binding(question, mode, top_k, **kwargs):
            return QueryResponseModel(
                answer="Supported fact [E1]. Unsupported fact.",
                citations=[
                    {
                        "evidence_id": "E1",
                        "document_id": "demo.pdf",
                        "chunk_id": "chunk-1",
                        "snippet": "Supported fact.",
                    }
                ],
                raw={
                    "answer": {
                        "evidence_binding_status": "invalid",
                        "invalid_evidence_ids": [],
                        "uncited_segments": ["Unsupported fact."],
                    }
                },
            )

        self.fake_client.query_data = query_with_partial_binding

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "question", "mode": "mix", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["answer"], "现有资料不足以提供可核验的答案。")
        self.assertEqual(body["citations"], [])
        self.assertEqual(
            body["raw"]["evidence_binding_validation"]["uncited_segments"],
            ["Unsupported fact."],
        )

    def test_query_requests_document_clarification_after_rejected_answer_in_multi_document_kb(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-one", "Study One.pdf", "one.pdf", "indexed")
        store.record_document("kb-a", "doc-two", "Study Two.pdf", "two.pdf", "indexed")

        def query_with_ambiguous_answer(question, mode, top_k, **kwargs):
            return QueryResponseModel(
                answer="The study compared two treatments without a citation.",
                citations=[],
                raw={
                    "answer": {
                        "evidence_binding_status": "invalid",
                        "invalid_evidence_ids": [],
                        "uncited_segments": ["The study compared two treatments without a citation."],
                    },
                    "data": {"chunks": [{"chunk_id": "chunk-1"}]},
                },
            )

        self.fake_client.query_data = query_with_ambiguous_answer

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "研究比较了哪两种治疗方案，主要结论是什么？", "mode": "mix", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertIn("多篇文档", body["answer"])
        self.assertIn("文档名称", body["answer"])
        self.assertEqual(body["citations"], [])
        self.assertEqual(body["debug"]["answer_path"], "clarification_required")

    def test_query_does_not_replace_bound_lightrag_answer_with_asset_answer(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-flow", "flow.pdf", "flow.pdf", "indexed")
        store.replace_document_assets(
            "kb-a",
            "doc-flow",
            [
                {
                    "id": "asset-flow",
                    "asset_type": "image",
                    "page_idx": 0,
                    "caption": "A different product-side flow description.",
                    "raw": {"img_path": "flow.png"},
                }
            ],
        )

        def query_bound_flow_answer(question, mode, top_k, **kwargs):
            return QueryResponse(
                answer="The bound chunk explains the workflow [E1].",
                citations=[
                    {
                        "evidence_id": "E1",
                        "reference_id": "1",
                        "document_id": "flow.pdf",
                        "chunk_id": "flow-chunk-1",
                        "title": "flow.pdf",
                        "snippet": "The bound chunk explains the workflow.",
                    }
                ],
                raw={
                    "answer": {
                        "evidence_binding_status": "valid",
                        "invalid_evidence_ids": [],
                    },
                    "data": {"chunks": []},
                },
            )

        self.fake_client.query_data = query_bound_flow_answer

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "这张流程图说明什么？", "mode": "mix", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["answer"], "The bound chunk explains the workflow [E1].")
        self.assertEqual(body["debug"]["answer_path"], "lightrag_bound_answer")

    def test_query_preserves_ungrounded_lightrag_answer_without_product_rewrite(self):
        self.fake_client.query_answer = "I am not certain. The provided context does not contain specific information."

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "question", "mode": "vector", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["answer"], "现有资料不足以提供可核验的答案。")
        self.assertEqual(body["debug"]["answer_grounding"], "insufficient_evidence")

    def test_query_preserves_generic_or_misread_lightrag_answer_without_product_rewrite(self):
        for generic_answer in [
            "您好！我是 Agnes-2.0-Flash，请问有什么我可以帮您的吗？",
            "The user's query appears to be corrupted and does not form a coherent question.",
        ]:
            with self.subTest(generic_answer=generic_answer):
                self.fake_client.query_answer = generic_answer

                response = self.client.post(
                    "/v1/knowledge-bases/kb-a/query",
                    json={"question": "AI 应用项目负责人经历包括哪些主要工作", "mode": "hybrid", "top_k": 5},
                )

                self.assertEqual(response.status_code, 200, response.text)
                body = response.json()
                self.assertEqual(body["answer"], "现有资料不足以提供可核验的答案。")
                self.assertEqual(body["debug"]["answer_grounding"], "insufficient_evidence")

    def test_query_rejects_answer_with_unmapped_lightrag_reference(self):
        self.fake_client.query_answer = "First supported point [1]. Unsupported generated point [2]."

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "question", "mode": "vector", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["answer"], "现有资料不足以提供可核验的答案。")
        self.assertEqual(body["citations"], [])
        self.assertEqual(body["debug"]["answer_grounding"], "insufficient_evidence")

    def test_answer_text_for_evidence_does_not_cross_into_next_marker(self):
        answer = "alpha details [E1]；beta details [E2]\n\n证据来源：[E1] [E2]"

        self.assertEqual(
            main_module._answer_text_for_evidence(answer, "E1", 1),
            "alpha details [E1]",
        )
        self.assertEqual(
            main_module._answer_text_for_evidence(answer, "E2", 2),
            "beta details [E2]",
        )

    def test_answer_text_for_evidence_keeps_comma_separated_same_sentence_markers(self):
        answer = "同一句答案同时引用多条证据 [E1], [E2], [E3]。"

        self.assertEqual(
            main_module._answer_text_for_evidence(answer, "E1", 1),
            "同一句答案同时引用多条证据 [E1], [E2], [E3]",
        )
        self.assertEqual(
            main_module._answer_text_for_evidence(answer, "E2", 2),
            "同一句答案同时引用多条证据 [E1], [E2], [E3]",
        )
        self.assertEqual(
            main_module._answer_text_for_evidence(answer, "E3", 3),
            "同一句答案同时引用多条证据 [E1], [E2], [E3]",
        )

    def test_query_rejects_legacy_reference_section_without_exact_bindings(self):
        def query_with_mixed_references(question, mode, top_k):
            return QueryResponse(
                answer=(
                    "Before 2020, Cai Feng worked at Nanjing Renqi from 2012.09-2015.08. [3]\n\n"
                    "### References\n\n"
                    "- [1] profile\n"
                    "- [3] work experience"
                ),
                citations=[
                    {
                        "reference_id": "1",
                        "document_id": "doc-resume#chunk-0",
                        "chunk_id": "1",
                        "title": "doc-resume#chunk-0",
                        "snippet": "Cai Feng profile. PMP project manager.",
                        "score": None,
                    },
                    {
                        "reference_id": "3",
                        "document_id": "doc-resume#chunk-3",
                        "chunk_id": "3",
                        "title": "doc-resume#chunk-3",
                        "snippet": "2012.09-2015.08\nNanjing Renqi Technology Company\nSoftware Engineer",
                        "score": None,
                    },
                ],
                raw={
                    "answer": {
                        "response": (
                            "Before 2020, Cai Feng worked at Nanjing Renqi from 2012.09-2015.08. [3]\n\n"
                            "### References\n\n"
                            "- [1] profile\n"
                            "- [3] work experience"
                        )
                    }
                },
            )

        self.fake_client.query_data = query_with_mixed_references

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "What was Cai Feng doing before 2020?", "mode": "hybrid", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["answer"], "现有资料不足以提供可核验的答案。")
        self.assertEqual(body["citations"], [])
        self.assertEqual(body["debug"]["answer_grounding"], "insufficient_evidence")

    def test_query_preserves_chinese_answer_with_explicit_chunk_bindings(self):
        def query_with_same_reference_id(question, mode, top_k):
            return QueryResponse(
                answer=(
                    "环境感知分析主要包括多维感知要素采集、持续信任评估、动态访问控制、"
                    "终端可信标识、感知风险报告和流式分析引擎。[E4][E5]"
                ),
                citations=[
                    {
                        "evidence_id": "E1",
                        "reference_id": "1",
                        "document_id": "doc-product#chunk-cover",
                        "chunk_id": "cover",
                        "title": "doc-product#chunk-cover",
                        "snippet": "# 北信源动态访问控制系统-环境感知分析 V3.0\n# 产品简介\n北京北信源软件股份有限公司",
                        "score": None,
                    },
                    {
                        "evidence_id": "E2",
                        "reference_id": "1",
                        "document_id": "doc-product#chunk-toc",
                        "chunk_id": "toc",
                        "title": "doc-product#chunk-toc",
                        "snippet": "## 目 录\n产品简介\n产品功能\n主要亮点\n应用场景\n支持与服务",
                        "score": None,
                    },
                    {
                        "evidence_id": "E3",
                        "reference_id": "1",
                        "document_id": "doc-product#chunk-support",
                        "chunk_id": "support",
                        "title": "doc-product#chunk-support",
                        "snippet": "## 支持与服务\n热线支持: 400-8188-110\n网址：www.vrv.com.cn",
                        "score": None,
                    },
                    {
                        "evidence_id": "E4",
                        "reference_id": "1",
                        "document_id": "doc-product#chunk-capabilities",
                        "chunk_id": "capabilities",
                        "title": "doc-product#chunk-capabilities",
                        "snippet": (
                            "## 产品功能\n终端可信标识：保证终端唯一、可信。\n"
                            "感知规则个性化定义：为多数据源实时评估提供主要依据。\n"
                            "评分联动控制：将最新评估信息推送给业务访问控制单元。"
                        ),
                        "score": None,
                    },
                    {
                        "evidence_id": "E5",
                        "reference_id": "1",
                        "document_id": "doc-product#chunk-highlights",
                        "chunk_id": "highlights",
                        "title": "doc-product#chunk-highlights",
                        "snippet": (
                            "## 主要亮点\n感知要素多样：具备成熟的环境数据采集和分析能力。\n"
                            "流式分析引擎：实时不间断地对范式化日志流按标准数据入库。"
                        ),
                        "score": None,
                    },
                ],
                raw={"data": {"status": "success"}},
            )

        self.fake_client.query_data = query_with_same_reference_id

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "环境感知分析主要包括哪些能力？", "mode": "mix", "top_k": 3},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual([item["chunk_id"] for item in body["citations"]], ["capabilities", "highlights"])
        self.assertNotIn("cover", [item["chunk_id"] for item in body["citations"]])
        self.assertNotIn("toc", [item["chunk_id"] for item in body["citations"]])
        self.assertNotIn("support", [item["chunk_id"] for item in body["citations"]])

    def test_query_preserves_explicit_recent_resume_chunk_bindings(self):
        def query_with_recent_and_old_resume_chunks(question, mode, top_k):
            return QueryResponse(
                answer=(
                    "蔡峰最近负责内网安全管理系统项目集和终端安全沙箱项目，"
                    "主要做需求对接、方案设计、交付规划和项目验收。[E2][E3]"
                ),
                citations=[
                    {
                        "evidence_id": "E1",
                        "reference_id": "1",
                        "document_id": "doc-resume#chunk-old",
                        "chunk_id": "old",
                        "title": "doc-resume#chunk-old",
                        "snippet": "## 2015.09-2021.01\n南京药育信息技术有限公司\n负责高校信息化项目交付。",
                        "score": None,
                    },
                    {
                        "evidence_id": "E2",
                        "reference_id": "1",
                        "document_id": "doc-resume#chunk-current",
                        "chunk_id": "current",
                        "title": "doc-resume#chunk-current",
                        "snippet": (
                            "## 2024.02-2025.06\n内网安全管理系统项目集\n"
                            "工作内容：负责需求对接、方案设计、交付规划、版本迭代和验收材料。"
                        ),
                        "score": None,
                    },
                    {
                        "evidence_id": "E3",
                        "reference_id": "1",
                        "document_id": "doc-resume#chunk-sandbox",
                        "chunk_id": "sandbox",
                        "title": "doc-resume#chunk-sandbox",
                        "snippet": (
                            "## 2024.05-2025.06\n终端安全沙箱项目\n"
                            "工作内容：牵头客户需求调研、项目整体规划、测试联调和交付验收。"
                        ),
                        "score": None,
                    },
                ],
                raw={"data": {"status": "success"}},
            )

        self.fake_client.query_data = query_with_recent_and_old_resume_chunks

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "蔡峰最近在做什么？", "mode": "mix", "top_k": 3},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual([item["chunk_id"] for item in body["citations"]], ["current", "sandbox"])
        self.assertNotIn("old", [item["chunk_id"] for item in body["citations"]])

    def test_query_does_not_replace_thin_bound_reference_with_local_chunks(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-product", "product.pdf", "product.pdf", "indexed")
        store.replace_traceable_chunks(
            "kb-a",
            "doc-product",
            [
                {
                    "id": "chunk-cover",
                    "chunk_index": 0,
                    "text": "# 北信源动态访问控制系统-环境感知分析 V3.0\n# 产品简介",
                    "source_type": "text",
                    "source_block_ids": ["block-cover"],
                    "page_start": 0,
                },
                {
                    "id": "chunk-capabilities",
                    "chunk_index": 1,
                    "text": (
                        "## 产品功能\n终端可信标识：保证终端唯一、可信。\n"
                        "感知规则个性化定义：为多数据源实时评估提供主要依据。\n"
                        "评分联动控制：将最新评估信息推送给业务访问控制单元。"
                    ),
                    "source_type": "text",
                    "source_block_ids": ["block-capabilities"],
                    "page_start": 1,
                },
                {
                    "id": "chunk-highlights",
                    "chunk_index": 2,
                    "text": (
                        "## 主要亮点\n感知要素多样：具备成熟的环境数据采集和分析能力。\n"
                        "流式分析引擎：实时不间断地对范式化日志流按标准数据入库。"
                    ),
                    "source_type": "text",
                    "source_block_ids": ["block-highlights"],
                    "page_start": 2,
                },
            ],
        )

        def query_with_thin_reference(question, mode, top_k):
            return QueryResponse(
                answer=(
                    "环境感知分析包括终端可信标识、感知规则个性化定义、评分联动控制、"
                    "感知要素多样化采集和流式分析引擎。[1]"
                ),
                citations=[
                    {
                        "reference_id": "1",
                        "document_id": "doc-product#chunk-intro",
                        "chunk_id": "intro",
                        "title": "doc-product#chunk-intro",
                        "snippet": "## 产品简介\n环境感知分析基于零信任安全理念。",
                        "score": None,
                    }
                ],
                raw={"data": {"status": "success"}},
            )

        self.fake_client.query_data = query_with_thin_reference

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "环境感知分析主要包括哪些能力？", "mode": "mix", "top_k": 4},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertIn("[E1]", body["answer"])
        self.assertEqual(
            [item["chunk_id"] for item in body["citations"]],
            ["intro"],
        )
        self.assertEqual(body["citations"][0]["evidence_id"], "E1")
        self.assertNotIn("chunk-cover", [item["chunk_id"] for item in body["citations"]])

    def test_query_uses_evidence_first_resume_sections_with_bound_citations(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-resume", "resume.pdf", "resume.pdf", "succeeded")
        resume_chunks = [
            (16, "2024.05-2025.06"),
            (17, "North Security Integration Company"),
            (18, "Project Manager"),
            (19, "Work content: managed endpoint security delivery projects."),
            (30, "2015.09-2021.01"),
            (31, "Nanjing Product Technology Company"),
            (32, "Engineer and Project Manager | Internet services"),
            (33, "Work content: designed Java services and coordinated releases."),
        ]
        store.replace_traceable_chunks(
            "kb-a",
            "doc-resume",
            [
                {
                    "id": f"chunk-{index}",
                    "chunk_index": index,
                    "text": text,
                    "source_type": "text",
                    "source_block_ids": [f"block-{index}"],
                    "page_start": 0,
                }
                for index, text in resume_chunks
            ],
        )

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "鏈€杩戜袱娈靛伐浣滅粡鍘嗗拰宸ヤ綔鍐呭鏄粈涔堬紵", "mode": "hybrid", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(self.fake_client.query_data_calls, 1)
        self.assertEqual(self.fake_client.query_retrieval_data_calls, 0)
        self.assertEqual(body["answer"], "generated answer [E1]")
        self.assertEqual(body["answer_sections"][0]["text"], "generated answer [E1]")
        self.assertEqual(body["answer_sections"][0]["evidence_ids"], ["E1"])
        self.assertTrue(body["evidence_pack"])
        self.assertEqual(body["debug"]["retrieval_strategy"], "evidence_first")
        self.assertEqual(body["debug"]["generator_model"], "lightrag")

    def test_query_resume_sections_support_semantic_experience_chunks(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-resume", "resume.pdf", "resume.pdf", "indexed")
        store.replace_traceable_chunks(
            "kb-a",
            "doc-resume",
            [
                {
                    "id": "chunk-exp-1",
                    "chunk_index": 0,
                    "text": "2021.02-2025.06\nNorth Security Integration Company\nProject Manager | Network security\nWork content: managed delivery projects.",
                    "source_type": "text",
                    "source_block_ids": ["block-1", "block-2", "block-3", "block-4"],
                    "page_start": 0,
                },
                {
                    "id": "chunk-exp-2",
                    "chunk_index": 1,
                    "text": "2015.09-2021.01\nNanjing Product Technology Company\nEngineer and Project Manager | Internet services\nWork content: designed Java services and coordinated releases.",
                    "source_type": "text",
                    "source_block_ids": ["block-5", "block-6", "block-7", "block-8"],
                    "page_start": 0,
                },
            ],
        )

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "鏈€杩戜袱娈靛伐浣滅粡鍘嗗拰宸ヤ綔鍐呭鏄粈涔堬紵", "mode": "hybrid", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["answer"], "generated answer [E1]")
        self.assertEqual(body["answer_sections"][0]["text"], "generated answer [E1]")
        self.assertEqual(body["answer_sections"][0]["evidence_ids"], ["E1"])
        self.assertEqual(body["debug"]["generator_model"], "lightrag")

    def test_query_resume_before_year_filters_to_matching_experience_sections(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-resume", "resume.pdf", "resume.pdf", "indexed")
        store.replace_traceable_chunks(
            "kb-a",
            "doc-resume",
            [
                {
                    "id": "chunk-profile",
                    "chunk_index": 0,
                    "text": "Cai Feng profile. PMP project manager.",
                    "source_type": "text",
                    "source_block_ids": ["block-profile"],
                    "page_start": 0,
                },
                {
                    "id": "chunk-current",
                    "chunk_index": 1,
                    "text": "2021.02-2025.06\nNorth Security Integration Company\nProject Manager | Network security\nWork content: managed endpoint security delivery projects.",
                    "source_type": "text",
                    "source_block_ids": ["block-current"],
                    "page_start": 0,
                },
                {
                    "id": "chunk-before-1",
                    "chunk_index": 2,
                    "text": "2015.09-2021.01\nNanjing Product Technology Company\nEngineer and Project Manager | Internet services\nWork content: designed Java services and coordinated releases.",
                    "source_type": "text",
                    "source_block_ids": ["block-before-1"],
                    "page_start": 0,
                },
                {
                    "id": "chunk-before-2",
                    "chunk_index": 3,
                    "text": "2012.09-2015.08\nNanjing Renqi Technology Company\nSoftware Engineer | Mobile and web\nWork content: developed Android apps and Java backend services.",
                    "source_type": "text",
                    "source_block_ids": ["block-before-2"],
                    "page_start": 0,
                },
            ],
        )

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "What was Cai Feng doing before 2020?", "mode": "hybrid", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["answer"], "generated answer [E1]")
        self.assertEqual(body["answer_sections"][0]["text"], "generated answer [E1]")
        self.assertEqual(body["answer_sections"][0]["evidence_ids"], ["E1"])
        self.assertEqual(body["debug"]["generator_model"], "lightrag")

    def test_query_does_not_product_rerank_or_compose_unbound_answer(self):
        rerank_client = FakeRerankClient()
        app.dependency_overrides[get_rerank_client] = lambda: rerank_client

        def query_two_candidates(question, mode, top_k):
            return QueryResponse(
                answer="",
                citations=[
                    {
                        "document_id": "doc-a#chunk-0",
                        "chunk_id": "chunk-a",
                        "title": "doc-a",
                        "snippet": "less relevant candidate",
                        "score": 0.8,
                    },
                    {
                        "document_id": "doc-b#chunk-0",
                        "chunk_id": "chunk-b",
                        "title": "doc-b",
                        "snippet": "best reranked candidate",
                        "score": 0.2,
                    },
                ],
                raw={"data": {"chunks": []}},
            )

        self.fake_client.query_data = query_two_candidates

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "which candidate is best?", "mode": "hybrid", "top_k": 2},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(rerank_client.calls, [])
        self.assertEqual(body["answer"], "现有资料不足以提供可核验的答案。")
        self.assertEqual(body["citations"], [])
        self.assertEqual(body["evidence_pack"], [])
        self.assertFalse(body["debug"]["rerank_applied"])
        self.assertEqual(body["debug"]["rerank_status"], "disabled_product_postprocess")

    def test_query_preserves_lightrag_references_without_product_rerank_misbinding(self):
        rerank_client = FakeRerankClient()
        app.dependency_overrides[get_rerank_client] = lambda: rerank_client
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-resume", "蔡峰项目经理简历.pdf", "resume.pdf", "indexed")
        store.replace_source_blocks(
            "kb-a",
            "doc-resume",
            [
                {
                    "id": "block-first-job",
                    "block_index": 0,
                    "page_idx": 0,
                    "block_type": "text",
                    "text": "蔡峰第一份工作在南京仁齐科技有限责任公司。",
                },
                {
                    "id": "block-second-job",
                    "block_index": 1,
                    "page_idx": 0,
                    "block_type": "text",
                    "text": "蔡峰第二段工作在南京奇科科技有限公司。",
                },
            ],
        )
        store.replace_traceable_chunks(
            "kb-a",
            "doc-resume",
            [
                {
                    "id": "chunk-first-job",
                    "chunk_index": 0,
                    "text": "蔡峰第一份工作在南京仁齐科技有限责任公司。",
                    "source_type": "text",
                    "source_block_ids": ["block-first-job"],
                    "page_start": 0,
                },
                {
                    "id": "chunk-second-job",
                    "chunk_index": 1,
                    "text": "蔡峰第二段工作在南京奇科科技有限公司。",
                    "source_type": "text",
                    "source_block_ids": ["block-second-job"],
                    "page_start": 0,
                },
            ],
        )

        def query_answer_with_lightrag_references(question, mode, top_k):
            return QueryResponse(
                answer="蔡峰第一份工作在南京仁齐科技有限责任公司。[1]\n蔡峰第二段工作在南京奇科科技有限公司。[2]",
                citations=[
                    {
                        "reference_id": "1",
                        "document_id": "doc-resume#chunk-0",
                        "chunk_id": "1",
                        "title": "doc-resume#chunk-0",
                        "snippet": "蔡峰第一份工作在南京仁齐科技有限责任公司。",
                        "score": 0.8,
                    },
                    {
                        "reference_id": "2",
                        "document_id": "doc-resume#chunk-1",
                        "chunk_id": "2",
                        "title": "doc-resume#chunk-1",
                        "snippet": "蔡峰第二段工作在南京奇科科技有限公司。",
                        "score": 0.2,
                    },
                ],
                raw={"data": {"status": "success"}},
            )

        self.fake_client.query_data = query_answer_with_lightrag_references

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "蔡峰第一份工作是哪个公司？", "mode": "hybrid", "top_k": 2},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertFalse(body["debug"]["rerank_applied"])
        self.assertEqual(body["citations"][0]["reference_id"], "1")
        self.assertEqual(body["citations"][1]["reference_id"], "2")
        self.assertEqual(
            body["answer"],
            "蔡峰第一份工作在南京仁齐科技有限责任公司。[E1]\n蔡峰第二段工作在南京奇科科技有限公司。[E2]",
        )
        self.assertEqual(body["answer_sections"][0]["text"], body["answer"])
        self.assertEqual(body["answer_sections"][0]["evidence_ids"], ["E1", "E2"])
        first_job_citation = body["citations"][0]
        self.assertEqual(first_job_citation["evidence_id"], "E1")
        self.assertEqual(first_job_citation["answer_text"], "蔡峰第一份工作在南京仁齐科技有限责任公司。[E1]")
        self.assertEqual(body["raw"]["answer"]["response"], body["answer"])

        source = self.client.get(
            f"/v1/knowledge-bases/kb-a/citations/{first_job_citation['citation_id']}/source"
        )

        self.assertEqual(source.status_code, 200, source.text)
        source_body = source.json()
        self.assertEqual(source_body["evidence_id"], "E1")
        self.assertEqual(source_body["answer_text"], "蔡峰第一份工作在南京仁齐科技有限责任公司。[E1]")
        self.assertEqual(source_body["chunk"]["id"], "chunk-first-job")
        self.assertEqual(source_body["preview"]["highlight_block_ids"], ["block-first-job"])

    def test_query_preserves_lightrag_markdown_footnote_references(self):
        rerank_client = FakeRerankClient()
        rerank_client.enabled = False
        app.dependency_overrides[get_rerank_client] = lambda: rerank_client
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-resume", "蔡峰项目经理简历.pdf", "resume.pdf", "indexed")
        store.replace_source_blocks(
            "kb-a",
            "doc-resume",
            [
                {
                    "id": "block-first-job",
                    "block_index": 0,
                    "page_idx": 0,
                    "block_type": "text",
                    "text": "蔡峰第一份工作在南京仁齐科技有限责任公司。",
                },
                {
                    "id": "block-second-job",
                    "block_index": 1,
                    "page_idx": 0,
                    "block_type": "text",
                    "text": "蔡峰第二段工作在南京奇科科技有限公司。",
                },
            ],
        )
        store.replace_traceable_chunks(
            "kb-a",
            "doc-resume",
            [
                {
                    "id": "chunk-first-job",
                    "chunk_index": 0,
                    "text": "蔡峰第一份工作在南京仁齐科技有限责任公司。",
                    "source_type": "text",
                    "source_block_ids": ["block-first-job"],
                    "page_start": 0,
                },
                {
                    "id": "chunk-second-job",
                    "chunk_index": 1,
                    "text": "蔡峰第二段工作在南京奇科科技有限公司。",
                    "source_type": "text",
                    "source_block_ids": ["block-second-job"],
                    "page_start": 0,
                },
            ],
        )

        def query_answer_with_footnote_references(question, mode, top_k):
            return QueryResponse(
                answer="蔡峰第一份工作在南京仁齐科技有限责任公司。[^5]\n蔡峰第二段工作在南京奇科科技有限公司。[^2]",
                citations=[
                    {
                        "reference_id": "5",
                        "document_id": "doc-resume#chunk-0",
                        "chunk_id": "5",
                        "title": "doc-resume#chunk-0",
                        "snippet": "蔡峰第一份工作在南京仁齐科技有限责任公司。",
                        "score": 0.8,
                    },
                    {
                        "reference_id": "2",
                        "document_id": "doc-resume#chunk-1",
                        "chunk_id": "2",
                        "title": "doc-resume#chunk-1",
                        "snippet": "蔡峰第二段工作在南京奇科科技有限公司。",
                        "score": 0.7,
                    },
                ],
                raw={"data": {"status": "success"}},
            )

        self.fake_client.query_data = query_answer_with_footnote_references

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "蔡峰两段工作分别在哪里？", "mode": "hybrid", "top_k": 2},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(
            body["answer"],
            "蔡峰第一份工作在南京仁齐科技有限责任公司。[E5]\n蔡峰第二段工作在南京奇科科技有限公司。[E2]",
        )
        self.assertEqual(body["answer_sections"][0]["text"], body["answer"])
        self.assertEqual(body["answer_sections"][0]["evidence_ids"], ["E5", "E2"])

    def test_query_preserves_lightrag_footnote_references_and_citations(self):
        def query_answer_with_footnote_references(question, mode, top_k):
            return QueryResponse(
                answer="答案只引用第二条证据。[^2]",
                citations=[
                    {
                        "reference_id": "1",
                        "document_id": "doc-a#chunk-0",
                        "chunk_id": "chunk-a",
                        "title": "doc-a",
                        "snippet": "unreferenced citation",
                    },
                    {
                        "reference_id": "2",
                        "document_id": "doc-b#chunk-0",
                        "chunk_id": "chunk-b",
                        "title": "doc-b",
                        "snippet": "second citation",
                    },
                ],
                raw={"data": {"status": "success"}},
            )

        self.fake_client.query_data = query_answer_with_footnote_references

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "只回答第二条", "mode": "hybrid", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["answer"], "答案只引用第二条证据。[E2]")
        self.assertEqual(body["answer_sections"][0]["text"], body["answer"])
        self.assertEqual(len(body["citations"]), 1)
        self.assertEqual([item["reference_id"] for item in body["citations"]], ["2"])
        self.assertEqual([item["evidence_id"] for item in body["citations"]], ["E2"])

    def test_query_rejects_malformed_grouped_lightrag_references(self):
        def query_answer_with_grouped_references(question, mode, top_k):
            return QueryResponse(
                answer="答案引用多条证据。[[2], [3], [4]]\n遗漏编号也不能留下残缺括号。[[5], ]",
                citations=[
                    {
                        "reference_id": "2",
                        "document_id": "doc-a#chunk-0",
                        "chunk_id": "chunk-a",
                        "title": "doc-a",
                        "snippet": "first citation",
                    },
                    {
                        "reference_id": "3",
                        "document_id": "doc-b#chunk-0",
                        "chunk_id": "chunk-b",
                        "title": "doc-b",
                        "snippet": "second citation",
                    },
                    {
                        "reference_id": "4",
                        "document_id": "doc-c#chunk-0",
                        "chunk_id": "chunk-c",
                        "title": "doc-c",
                        "snippet": "third citation",
                    },
                ],
                raw={"answer": {"response": "raw grouped answer"}},
            )

        self.fake_client.query_data = query_answer_with_grouped_references

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "成组引用", "mode": "mix", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["answer"], "现有资料不足以提供可核验的答案。")
        self.assertEqual(body["citations"], [])

    def test_query_keeps_only_the_exact_upstream_bound_chunk(self):
        def query_answer_with_file_reference(question, mode, top_k):
            return QueryResponse(
                answer="答案引用了同一份文件。[1]",
                citations=[
                    {
                        "evidence_id": "E1",
                        "reference_id": "1",
                        "document_id": "resume.pdf#page=1#chunk=chunk-sidecar-1",
                        "chunk_id": "chunk-sidecar-1",
                        "title": "resume.pdf",
                        "snippet": "第一段命中内容。",
                    },
                    {
                        "evidence_id": "E2",
                        "reference_id": "1",
                        "document_id": "resume.pdf#page=2#chunk=chunk-sidecar-2",
                        "chunk_id": "chunk-sidecar-2",
                        "title": "resume.pdf",
                        "snippet": "第二段命中内容。",
                    },
                    {
                        "evidence_id": "E3",
                        "reference_id": "2",
                        "document_id": "other.pdf#page=1#chunk=chunk-sidecar-3",
                        "chunk_id": "chunk-sidecar-3",
                        "title": "other.pdf",
                        "snippet": "未引用文件内容。",
                    },
                ],
                raw={"data": {"status": "success"}},
            )

        self.fake_client.query_data = query_answer_with_file_reference

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "同一文件引用", "mode": "mix", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual([item["reference_id"] for item in body["citations"]], ["1"])
        self.assertEqual(
            [item["chunk_id"] for item in body["citations"]],
            ["chunk-sidecar-1"],
        )
        self.assertEqual([item["evidence_id"] for item in body["citations"]], ["E1"])

    def test_query_orders_citations_by_references_used_in_lightrag_answer(self):
        def query_answer_references_later_candidates(question, mode, top_k):
            return QueryResponse(
                answer=(
                    "蔡峰最近负责终端安全沙箱项目。[[6]]\n"
                    "同时负责内网安全管理系统项目集。[[9]]"
                ),
                citations=[
                    {
                        "reference_id": "1",
                        "document_id": "doc-resume#chunk-personal",
                        "chunk_id": "chunk-personal",
                        "title": "personal",
                        "snippet": "姓名、性别、年龄等基本信息。",
                    },
                    {
                        "reference_id": "2",
                        "document_id": "doc-resume#chunk-old",
                        "chunk_id": "chunk-old",
                        "title": "old",
                        "snippet": "2012.09-2015.08 研发工程师。",
                    },
                    {
                        "reference_id": "6",
                        "document_id": "doc-resume#chunk-recent-a",
                        "chunk_id": "chunk-recent-a",
                        "title": "recent-a",
                        "snippet": "2024.05-2025.06 终端安全沙箱项目。",
                    },
                    {
                        "reference_id": "9",
                        "document_id": "doc-resume#chunk-recent-b",
                        "chunk_id": "chunk-recent-b",
                        "title": "recent-b",
                        "snippet": "2024.02-2025.06 内网安全管理系统项目集。",
                    },
                ],
                raw={"data": {"status": "success"}},
            )

        self.fake_client.query_data = query_answer_references_later_candidates

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "蔡峰最近在做什么", "mode": "mix", "top_k": 2},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual([item["reference_id"] for item in body["citations"]], ["6", "9"])
        self.assertEqual([item["evidence_id"] for item in body["citations"]], ["E6", "E9"])
        self.assertEqual(
            body["answer"],
            "蔡峰最近负责终端安全沙箱项目。[E6]\n同时负责内网安全管理系统项目集。[E9]",
        )
        self.assertEqual(body["answer_sections"][0]["text"], body["answer"])
        self.assertNotIn("[[E1]]", body["answer"])
        self.assertEqual(body["citations"][0]["answer_text"], "蔡峰最近负责终端安全沙箱项目。[E6]")
        self.assertEqual(body["citations"][1]["answer_text"], "同时负责内网安全管理系统项目集。[E9]")

        first_source = self.client.get(
            f"/v1/knowledge-bases/kb-a/citations/{body['citations'][0]['citation_id']}/source"
        )
        second_source = self.client.get(
            f"/v1/knowledge-bases/kb-a/citations/{body['citations'][1]['citation_id']}/source"
        )

        self.assertEqual(first_source.status_code, 200, first_source.text)
        self.assertEqual(second_source.status_code, 200, second_source.text)
        self.assertIn("终端安全沙箱项目", first_source.json()["answer_text"])
        self.assertIn("内网安全管理系统项目集", second_source.json()["answer_text"])

    def test_query_does_not_fill_missing_lightrag_snippet_from_local_chunk(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-a", "doc-a.pdf", "doc-a.pdf", "indexed")
        store.replace_traceable_chunks(
            "kb-a",
            "doc-a",
            [
                {
                    "id": "chunk-a",
                    "chunk_index": 0,
                    "text": "local preview chunk must not become LightRAG snippet",
                    "source_type": "text",
                    "source_block_ids": ["block-a"],
                    "page_start": 0,
                }
            ],
        )
        store.replace_document_chunks(
            "kb-a",
            "doc-a",
            [
                {
                    "chunk_index": 0,
                    "content": "legacy local document chunk must not become LightRAG snippet",
                    "source_name": "doc-a.pdf",
                }
            ],
        )

        def query_without_snippet(question, mode, top_k):
            return QueryResponse(
                answer="LightRAG answer without snippet. [E1]",
                citations=[
                    {
                        "reference_id": "1",
                        "document_id": "doc-a",
                        "chunk_id": "chunk-a",
                        "title": "doc-a.pdf",
                        "score": 0.8,
                    }
                ],
                raw={"data": {"status": "success"}},
            )

        self.fake_client.query_data = query_without_snippet

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "missing snippet", "mode": "hybrid", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        citation = response.json()["citations"][0]
        self.assertIsNone(citation.get("snippet"))
        self.assertNotEqual(citation.get("snippet"), "legacy local document chunk must not become LightRAG snippet")
        source = self.client.get(
            f"/v1/knowledge-bases/kb-a/citations/{citation['citation_id']}/source"
        )
        self.assertEqual(source.status_code, 200, source.text)
        self.assertEqual(source.json()["document_id"], "doc-a")
        self.assertEqual(source.json()["chunk"]["id"], "chunk-a")

    def test_query_strips_lightrag_references_section_from_product_answer(self):
        answer = (
            "Primary answer from LightRAG.[E1]\n\n"
            "References\n"
            "[E1] doc-a chunk text"
        )

        def query_with_references_section(question, mode, top_k):
            return QueryResponse(
                answer=answer,
                citations=[
                    {
                        "reference_id": "1",
                        "document_id": "doc-a#chunk-0",
                        "chunk_id": "chunk-a",
                        "title": "doc-a",
                        "snippet": "doc-a chunk text",
                    }
                ],
                raw={"data": {"status": "success"}},
            )

        self.fake_client.query_data = query_with_references_section

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "keep references", "mode": "hybrid", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["answer"], "Primary answer from LightRAG.[E1]")
        self.assertEqual(body["answer_sections"][0]["text"], "Primary answer from LightRAG.[E1]")
        self.assertNotIn("References", body["answer"])
        self.assertEqual(body["citations"][0]["answer_text"], "Primary answer from LightRAG.[E1]")
        self.assertEqual(body["raw"]["answer"]["response"], answer)

    def test_query_does_not_replace_lightrag_temporal_evidence_with_product_guard(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-resume", "蔡峰项目经理简历.pdf", "resume.pdf", "indexed")
        store.replace_traceable_chunks(
            "kb-a",
            "doc-resume",
            [
                {
                    "id": "chunk-new",
                    "chunk_index": 0,
                    "text": "2021.02-2025.06\n北信源系统集成有限公司（南京）\n项目经理",
                    "source_type": "text",
                    "source_block_ids": ["block-new"],
                    "page_start": 0,
                },
                {
                    "id": "chunk-old",
                    "chunk_index": 1,
                    "text": "2015.09-2021.01\n南京药育信息技术有限公司\n研发工程师/项目经理",
                    "source_type": "text",
                    "source_block_ids": ["block-old"],
                    "page_start": 1,
                },
            ],
        )

        def query_with_out_of_range_citation(question, mode, top_k):
            return QueryResponse(
                answer="蔡峰 2020 年左右在北信源系统集成有限公司做项目经理。[1]",
                citations=[
                    {
                        "reference_id": "1",
                        "document_id": "doc-resume",
                        "chunk_id": "chunk-new",
                        "title": "蔡峰项目经理简历.pdf",
                        "snippet": "2021.02-2025.06\n北信源系统集成有限公司（南京）\n项目经理",
                    }
                ],
                raw={"data": {"status": "success"}},
            )

        self.fake_client.query_data = query_with_out_of_range_citation

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "蔡峰2020年左右在干什么？", "mode": "hybrid", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertIn("2020 年左右在北信源", body["answer"])
        self.assertEqual(body["citations"][0]["chunk_id"], "chunk-new")

    def test_query_preserves_lightrag_reference_fields_when_traceable_chunk_matches(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-resume", "蔡峰项目经理简历.pdf", "resume.pdf", "indexed")
        store.replace_traceable_chunks(
            "kb-a",
            "doc-resume",
            [
                {
                    "id": "chunk-1",
                    "chunk_index": 1,
                    "text": "蔡峰第一份工作在南京仁齐科技有限责任公司。",
                    "source_type": "text",
                    "source_block_ids": ["block-1"],
                    "page_start": 0,
                }
            ],
        )

        def query_internal_source(question, mode, top_k):
            return QueryResponse(
                answer="蔡峰第一份工作在南京仁齐科技有限责任公司。[1]",
                citations=[
                    {
                        "reference_id": "1",
                        "document_id": "doc-resume#chunk-1",
                        "chunk_id": "lightrag-chunk-1",
                        "title": "doc-resume#chunk-1",
                        "snippet": "蔡峰第一份工作在南京仁齐科技有限责任公司。",
                        "score": 0.82,
                    }
                ],
                raw={"data": {"chunks": []}},
            )

        self.fake_client.query_data = query_internal_source

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "蔡峰第一份工作是哪个公司？", "mode": "hybrid", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        citation = body["citations"][0]
        self.assertEqual(citation["document_id"], "doc-resume#chunk-1")
        self.assertEqual(citation["chunk_id"], "lightrag-chunk-1")
        self.assertEqual(citation["title"], "doc-resume#chunk-1")
        self.assertEqual(citation["snippet"], "蔡峰第一份工作在南京仁齐科技有限责任公司。")
        self.assertEqual(citation["score"], 0.82)
        self.assertEqual(body["evidence_pack"][0]["document_id"], "doc-resume#chunk-1")
        self.assertEqual(body["evidence_pack"][0]["chunk_id"], "lightrag-chunk-1")
        self.assertEqual(body["evidence_pack"][0]["title"], "doc-resume#chunk-1")

    def test_citation_source_returns_lightrag_hit_text_without_traceable_mapping(self):
        def query_unmapped_reference(question, mode, top_k):
            return QueryResponse(
                answer="LightRAG answer.[1]",
                citations=[
                    {
                        "reference_id": "1",
                        "document_id": "lightrag/internal/file#chunk-77",
                        "chunk_id": "lightrag-chunk-77",
                        "title": "upstream-title",
                        "snippet": "LightRAG returned hit content.",
                        "score": 0.73,
                    }
                ],
                raw={"answer": {"references": []}},
            )

        self.fake_client.query_data = query_unmapped_reference

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "what did LightRAG return?", "mode": "hybrid", "top_k": 1},
        )

        self.assertEqual(response.status_code, 200, response.text)
        citation_id = response.json()["citations"][0]["citation_id"]
        source = self.client.get(f"/v1/knowledge-bases/kb-a/citations/{citation_id}/source")

        self.assertEqual(source.status_code, 200, source.text)
        source_body = source.json()
        self.assertEqual(source_body["document_id"], "lightrag/internal/file#chunk-77")
        self.assertEqual(source_body["preview"]["hit_text"], "LightRAG returned hit content.")
        self.assertEqual(source_body["preview"]["hit_source"], "lightrag_chunk")
        self.assertEqual(source_body["warning"], "source mapping missing")

    def test_citation_source_reads_lightrag_final_chunk_from_workspace_kv(self):
        store = ProductStore(self.db_path)
        backend = store.ensure_lightrag_backend("kb-a", "http://127.0.0.1:9621", 9630)
        store.record_document("kb-a", "doc-1", "Doc 1", "doc-final.pdf", "indexed")
        storage_dir = self.workspace_root / backend["workspace"] / "storage" / backend["workspace"]
        storage_dir.mkdir(parents=True)
        (storage_dir / "kv_store_doc_status.json").write_text(
            json.dumps(
                {
                    "doc-lightrag": {
                        "file_path": "doc-final.pdf",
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
                        "content": "LightRAG final chunk content.",
                        "tokens": 5,
                        "chunk_order_index": 0,
                        "full_doc_id": "doc-lightrag",
                        "file_path": "doc-final.pdf",
                        "sidecar": {"refs": [{"id": "block-final-1"}]},
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        sidecar_dir = self.workspace_root / backend["workspace"] / "inputs" / backend["workspace"] / "__parsed__" / "doc-final.pdf.parsed"
        sidecar_dir.mkdir(parents=True)
        (sidecar_dir / "doc-final.blocks.jsonl").write_text(
            "\n".join(
                [
                    json.dumps({"type": "meta", "format": "lightrag"}),
                    json.dumps(
                        {
                            "type": "content",
                            "blockid": "block-before",
                            "content": "Before context.",
                            "heading": "Before",
                            "level": 2,
                            "positions": [{"anchor": "1", "range": [1, 2, 3, 4]}],
                        }
                    ),
                    json.dumps(
                        {
                            "type": "content",
                            "blockid": "block-final-1",
                            "content": "LightRAG final block content.",
                            "heading": "Final",
                            "level": 2,
                            "positions": [{"anchor": "2", "range": [10, 20, 30, 40]}],
                        }
                    ),
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        def query_final_chunk(question, mode, top_k):
            return QueryResponse(
                answer="Table 1 and Figure 1 contain supporting results.[1]",
                citations=[
                    {
                        "reference_id": "1",
                        "document_id": "doc-final.pdf",
                        "chunk_id": "chunk-final-1",
                        "title": "doc-final.pdf",
                        "snippet": "LightRAG final chunk content.",
                        "score": 0.9,
                    }
                ],
                raw={"retrieval": {"data": {"chunks": []}}},
            )

        self.fake_client.query_data = query_final_chunk

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "What do Table 1 and Figure 1 show?", "mode": "hybrid", "top_k": 1},
        )
        citation = response.json()["citations"][0]
        self.assertEqual(citation["source_type"], "lightrag_final")
        self.assertEqual(citation["source_block_ids"], ["block-final-1"])
        citation_id = citation["citation_id"]
        source = self.client.get(f"/v1/knowledge-bases/kb-a/citations/{citation_id}/source")

        self.assertEqual(source.status_code, 200, source.text)
        source_body = source.json()
        self.assertEqual(source_body["chunk"]["id"], "chunk-final-1")
        self.assertEqual(source_body["chunk"]["source_type"], "lightrag_final")
        self.assertEqual(source_body["chunk"]["source_block_ids"], ["block-final-1"])
        self.assertEqual(
            [block["id"] for block in source_body["source_blocks"]],
            ["block-before", "block-final-1"],
        )
        self.assertEqual(source_body["source_blocks"][1]["page_idx"], 1)
        self.assertEqual(source_body["source_blocks"][1]["bbox"], [10, 20, 30, 40])
        self.assertEqual(
            source_body["source_chain"],
            {
                "citation_id": citation_id,
                "document_id": "doc-1",
                "chunk_id": "chunk-final-1",
                "evidence_id": "E1",
                "hit_source_block_ids": ["block-final-1"],
                "context_source_block_ids": ["block-before", "block-final-1"],
                "lightrag_source_block_ids": ["block-final-1"],
                "asset_ids": [],
                "raw_placeholder_types": [],
                "positions": [
                    {"source_block_id": "block-before", "page_idx": 0, "bbox": [1, 2, 3, 4]},
                    {"source_block_id": "block-final-1", "page_idx": 1, "bbox": [10, 20, 30, 40]},
                ],
            },
        )
        self.assertEqual(
            source_body["source_summary"],
            {
                "source_type": "text",
                "display_mode": "text",
                "has_text_context": True,
                "has_assets": False,
                "page_start": 0,
                "page_end": 1,
                "raw_placeholder_types": [],
            },
        )
        self.assertIsNone(source_body["warning"])

    def test_citation_source_links_lightrag_final_chunk_placeholders_to_document_assets(self):
        store = ProductStore(self.db_path)
        backend = store.ensure_lightrag_backend("kb-a", "http://127.0.0.1:9621", 9630)
        store.record_document("kb-a", "doc-1", "Doc 1", "doc-assets.pdf", "indexed")
        store.replace_document_assets(
            "kb-a",
            "doc-1",
            [
                {
                    "id": "asset-table-1",
                    "asset_type": "table",
                    "page_idx": 1,
                    "bbox": [10, 20, 30, 40],
                    "caption": "Table 1",
                    "table": {"rows": [[{"text": "A"}, {"text": "B"}]]},
                },
                {
                    "id": "asset-image-1",
                    "asset_type": "image",
                    "page_idx": 1,
                    "bbox": [50, 60, 70, 80],
                    "caption": "Figure 1",
                    "ocr_text": "figure text",
                    "raw": {"img_path": "doc-assets.blocks.assets/figure-one.jpg"},
                },
                {
                    "id": "asset-image-2",
                    "asset_type": "image",
                    "page_idx": 3,
                    "bbox": [150, 160, 170, 180],
                    "caption": "Unrelated figure",
                    "ocr_text": "unrelated figure text",
                    "raw": {"img_path": "doc-assets.blocks.assets/unrelated.jpg"},
                },
            ],
        )
        storage_dir = self.workspace_root / backend["workspace"] / "storage" / backend["workspace"]
        storage_dir.mkdir(parents=True)
        (storage_dir / "kv_store_doc_status.json").write_text(
            json.dumps(
                {
                    "doc-lightrag": {
                        "file_path": "doc-assets.pdf",
                        "chunks_list": ["chunk-final-assets"],
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (storage_dir / "kv_store_text_chunks.json").write_text(
            json.dumps(
                {
                    "chunk-final-assets": {
                        "content": "Result uses <table>table placeholder</table> and <drawing path=\"doc-assets.blocks.assets/figure-one.jpg\" />.",
                        "tokens": 9,
                        "chunk_order_index": 0,
                        "full_doc_id": "doc-lightrag",
                        "file_path": "doc-assets.pdf",
                        "sidecar": {"refs": [{"id": "block-assets"}]},
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        sidecar_dir = self.workspace_root / backend["workspace"] / "inputs" / backend["workspace"] / "__parsed__" / "doc-assets.pdf.parsed"
        sidecar_dir.mkdir(parents=True)
        (sidecar_dir / "doc-assets.blocks.jsonl").write_text(
            "\n".join(
                [
                    json.dumps({"type": "meta", "format": "lightrag"}),
                    json.dumps(
                        {
                            "type": "content",
                            "blockid": "block-assets",
                            "content": "Block has <table>table placeholder</table> and <drawing path=\"doc-assets.blocks.assets/figure-one.jpg\" />.",
                            "positions": [{"anchor": "2", "range": [10, 20, 30, 40]}],
                        }
                    ),
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        def query_final_chunk(question, mode, top_k):
            return QueryResponse(
                answer="Table 1 and Figure 1 contain supporting results.[1]",
                citations=[
                    {
                        "reference_id": "1",
                        "document_id": "doc-assets.pdf",
                        "chunk_id": "chunk-final-assets",
                        "title": "doc-assets.pdf",
                        "snippet": "Result uses table and drawing.",
                        "score": 0.9,
                    }
                ],
                raw={"retrieval": {"data": {"chunks": []}}},
            )

        self.fake_client.query_data = query_final_chunk

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "What do Table 1 and Figure 1 show?", "mode": "hybrid", "top_k": 1},
        )
        citation_id = response.json()["citations"][0]["citation_id"]
        source = self.client.get(f"/v1/knowledge-bases/kb-a/citations/{citation_id}/source")

        self.assertEqual(source.status_code, 200, source.text)
        source_body = source.json()
        self.assertEqual(
            [asset["id"] for asset in source_body["assets"]],
            ["asset-image-1"],
        )
        self.assertEqual(source_body["source_chain"]["asset_ids"], ["asset-image-1"])
        self.assertEqual(source_body["source_chain"]["raw_placeholder_types"], ["table", "drawing"])
        self.assertEqual(source_body["source_summary"]["display_mode"], "mixed")
        self.assertTrue(source_body["source_summary"]["has_assets"])
        self.assertEqual(source_body["source_summary"]["raw_placeholder_types"], ["table", "drawing"])

    def test_citation_source_prefers_explicit_asset_id_with_traceable_document_over_chunk_placeholders(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-1", "Doc 1", "doc-assets.pdf", "indexed")
        store.replace_document_assets(
            "kb-a",
            "doc-1",
            [
                {
                    "id": "asset-table-1",
                    "asset_type": "table",
                    "page_idx": 1,
                    "caption": "Table 1",
                    "table": {"rows": [[{"text": "A"}]]},
                },
                {
                    "id": "asset-table-2",
                    "asset_type": "table",
                    "page_idx": 1,
                    "caption": "Table 2",
                    "table": {"rows": [[{"text": "B"}]]},
                },
                {
                    "id": "asset-image-1",
                    "asset_type": "image",
                    "page_idx": 1,
                    "caption": "Figure 1",
                    "raw": {"img_path": "figure-one.jpg"},
                },
            ],
        )
        query = store.record_query(
            knowledge_base_id="kb-a",
            question="What does Table 1 report?",
            answer="Table 1 reports A [E1]",
            mode="mix",
            citations=[
                {
                    "evidence_id": "E1",
                    "reference_id": "1",
                    "document_id": "doc-assets.pdf",
                    "chunk_id": "chunk-final-assets",
                    "title": "doc-assets.pdf",
                    "snippet": "<table id=\"asset-table-1\"></table>",
                    "asset_id": "asset-table-1",
                    "_traceable_document_id": "doc-1",
                    "_traceable_chunk_id": "chunk-final-assets",
                    "source_block_ids": ["block-assets"],
                    "source_type": "lightrag_final",
                }
            ],
        )
        citation_id = store.list_citations(query["id"])[0]["id"]

        response = self.client.get(f"/v1/knowledge-bases/kb-a/citations/{citation_id}/source")

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["document_id"], "doc-1")
        self.assertEqual([asset["id"] for asset in body["assets"]], ["asset-table-1"])
        self.assertEqual(body["source_summary"]["display_mode"], "asset")

    def test_citation_source_uses_persisted_blocks_and_resolves_upstream_asset_reference(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-1", "Architecture", "architecture.docx", "indexed")
        store.replace_source_blocks(
            "kb-a",
            "doc-1",
            [
                {
                    "id": "block-sidecar-1",
                    "block_index": 0,
                    "page_idx": 4,
                    "block_type": "lightrag_sidecar",
                    "text": "Technical architecture has three layers.",
                    "bbox": [10, 20, 30, 40],
                    "asset_id": "asset-image-1",
                    "raw": {},
                }
            ],
        )
        store.replace_document_assets(
            "kb-a",
            "doc-1",
            [
                {
                    "id": "asset-image-1",
                    "asset_type": "image",
                    "page_idx": 4,
                    "bbox": [10, 20, 30, 40],
                    "caption": "Technical architecture",
                    "raw": {"img_path": "architecture.blocks.assets/target-image.jpg"},
                }
            ],
        )
        query = store.record_query(
            knowledge_base_id="kb-a",
            question="Explain the system layers.",
            answer="The system has three layers [E1].",
            mode="mix",
            citations=[
                {
                    "evidence_id": "E1",
                    "reference_id": "1",
                    "document_id": "architecture.docx",
                    "chunk_id": "chunk-final-1",
                    "title": "architecture.docx",
                    "snippet": '<drawing id="im-upstream-1" path="architecture.blocks.assets/target-image.jpg" />',
                    "asset_id": "im-upstream-1",
                    "asset_type": "image",
                    "source_block_ids": ["block-sidecar-1"],
                    "page_idx": 4,
                    "source_type": "lightrag_final",
                    "_traceable_document_id": "doc-1",
                    "_traceable_chunk_id": "chunk-final-1",
                }
            ],
        )
        citation_id = store.list_citations(query["id"])[0]["id"]

        response = self.client.get(f"/v1/knowledge-bases/kb-a/citations/{citation_id}/source")

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertIsNone(body["warning"])
        self.assertEqual(body["chunk"]["source_block_ids"], ["block-sidecar-1"])
        self.assertEqual([asset["id"] for asset in body["assets"]], ["asset-image-1"])
        self.assertEqual(body["source_summary"]["display_mode"], "asset")

    def test_citation_source_uses_persisted_text_blocks_without_lightrag_workspace_scan(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-1", "Architecture", "architecture.docx", "indexed")
        store.replace_source_blocks(
            "kb-a",
            "doc-1",
            [
                {
                    "id": "block-sidecar-1",
                    "block_index": 0,
                    "page_idx": 4,
                    "block_type": "lightrag_sidecar",
                    "text": "Technical architecture has three layers.",
                    "bbox": [10, 20, 30, 40],
                    "asset_id": None,
                    "raw": {},
                }
            ],
        )
        query = store.record_query(
            knowledge_base_id="kb-a",
            question="How many system layers are there?",
            answer="The system has three layers [E1].",
            mode="mix",
            citations=[
                {
                    "evidence_id": "E1",
                    "reference_id": "1",
                    "document_id": "architecture.docx",
                    "chunk_id": "chunk-final-1",
                    "title": "architecture.docx",
                    "snippet": "Technical architecture has three layers.",
                    "source_block_ids": ["block-sidecar-1"],
                    "page_idx": 4,
                    "source_type": "lightrag_final",
                    "_traceable_document_id": "doc-1",
                    "_traceable_chunk_id": "chunk-final-1",
                }
            ],
        )
        citation_id = store.list_citations(query["id"])[0]["id"]

        response = self.client.get(f"/v1/knowledge-bases/kb-a/citations/{citation_id}/source")

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertIsNone(body["warning"])
        self.assertEqual(body["chunk"]["source_block_ids"], ["block-sidecar-1"])
        self.assertEqual(body["source_blocks"][0]["text"], "Technical architecture has three layers.")
        self.assertEqual(body["assets"], [])

    def test_lightrag_final_chunks_expose_mapped_pages_and_assets_without_raw_drawing_tags(self):
        store = ProductStore(self.db_path)
        backend = store.ensure_lightrag_backend("kb-a", "http://127.0.0.1:9621", 9630)
        store.record_document("kb-a", "doc-1", "Doc 1", "doc-assets.pdf", "indexed")
        store.replace_source_blocks(
            "kb-a",
            "doc-1",
            [
                {
                    "id": "block-sidecar-1",
                    "block_index": 0,
                    "page_idx": 2,
                    "block_type": "lightrag_sidecar",
                    "text": "Block with figure.",
                    "bbox": [10, 20, 30, 40],
                    "raw": {
                        "sidecar_blockid": "block-assets",
                        "positions": [{"anchor": "3", "range": [10, 20, 30, 40]}],
                    },
                }
            ],
        )
        store.replace_traceable_chunks(
            "kb-a",
            "doc-1",
            [
                {
                    "id": "chunk-sidecar-1",
                    "chunk_index": 0,
                    "text": "Traceable block with figure.",
                    "source_type": "lightrag_sidecar",
                    "source_block_ids": ["block-sidecar-1"],
                    "page_start": 2,
                    "page_end": 2,
                    "bbox_list": [[10, 20, 30, 40], [50, 60, 70, 80]],
                    "asset_ids": ["asset-image-1"],
                }
            ],
        )
        image_file = Path(self.temp_dir.name) / "figure-one.jpg"
        image_file.write_bytes(b"fake image bytes")
        store.replace_document_assets(
            "kb-a",
            "doc-1",
            [
                {
                    "id": "asset-image-1",
                    "asset_type": "image",
                    "page_idx": 2,
                    "bbox": [50, 60, 70, 80],
                    "caption": "Figure 1",
                    "raw": {"img_path": str(image_file)},
                }
            ],
        )
        storage_dir = self.workspace_root / backend["workspace"] / "storage" / backend["workspace"]
        storage_dir.mkdir(parents=True)
        (storage_dir / "kv_store_doc_status.json").write_text(
            json.dumps(
                {
                    "doc-lightrag": {
                        "file_path": "doc-assets.pdf",
                        "chunks_list": ["chunk-final-assets"],
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (storage_dir / "kv_store_text_chunks.json").write_text(
            json.dumps(
                {
                    "chunk-final-assets": {
                        "content": 'Result uses <drawing id="im-demo" format="" path="" src="" /> evidence.',
                        "tokens": 9,
                        "chunk_order_index": 0,
                        "full_doc_id": "doc-lightrag",
                        "file_path": "doc-assets.pdf",
                        "sidecar": {"refs": [{"type": "block", "id": "block-assets"}]},
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        sidecar_dir = self.workspace_root / backend["workspace"] / "inputs" / backend["workspace"] / "__parsed__" / "doc-assets.pdf.parsed"
        sidecar_dir.mkdir(parents=True)
        (sidecar_dir / "doc-assets.blocks.jsonl").write_text(
            "\n".join(
                [
                    json.dumps({"type": "meta", "format": "lightrag"}),
                    json.dumps(
                        {
                            "type": "content",
                            "blockid": "block-assets",
                            "content": 'Block has <drawing id="im-demo" format="" path="" src="" />.',
                            "positions": [{"anchor": "3", "range": [10, 20, 30, 40]}],
                        }
                    ),
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        response = self.client.get("/v1/knowledge-bases/kb-a/documents/doc-1/chunks?limit=100")

        self.assertEqual(response.status_code, 200, response.text)
        chunks = response.json()
        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0]["page_start"], 2)
        self.assertEqual(chunks[0]["page_end"], 2)
        self.assertEqual(chunks[0]["bbox_list"], [[10, 20, 30, 40], [50, 60, 70, 80]])
        self.assertEqual(chunks[0]["asset_ids"], ["asset-image-1"])
        self.assertNotIn("<drawing", chunks[0]["text"])
        self.assertNotIn("<drawing", chunks[0]["content"])
        asset = self.client.get("/v1/knowledge-bases/kb-a/documents/doc-1/assets/asset-image-1")
        self.assertEqual(asset.status_code, 200, asset.text)
        self.assertEqual(
            asset.json()["preview_url"],
            "/v1/knowledge-bases/kb-a/documents/doc-1/assets/asset-image-1/file",
        )

    def test_citation_source_does_not_attach_all_document_images_for_unresolved_drawing_placeholder(self):
        store = ProductStore(self.db_path)
        backend = store.ensure_lightrag_backend("kb-a", "http://127.0.0.1:9621", 9630)
        store.record_document("kb-a", "doc-1", "Doc 1", "doc-assets.pdf", "indexed")
        store.replace_document_assets(
            "kb-a",
            "doc-1",
            [
                {
                    "id": "asset-image-1",
                    "asset_type": "image",
                    "page_idx": 1,
                    "bbox": [50, 60, 70, 80],
                    "raw": {"img_path": "doc-assets.blocks.assets/figure-one.jpg"},
                },
                {
                    "id": "asset-image-2",
                    "asset_type": "image",
                    "page_idx": 3,
                    "bbox": [150, 160, 170, 180],
                    "raw": {"img_path": "doc-assets.blocks.assets/unrelated.jpg"},
                },
            ],
        )
        storage_dir = self.workspace_root / backend["workspace"] / "storage" / backend["workspace"]
        storage_dir.mkdir(parents=True)
        (storage_dir / "kv_store_doc_status.json").write_text(
            json.dumps(
                {
                    "doc-lightrag": {
                        "file_path": "doc-assets.pdf",
                        "chunks_list": ["chunk-final-assets"],
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (storage_dir / "kv_store_text_chunks.json").write_text(
            json.dumps(
                {
                    "chunk-final-assets": {
                        "content": "Result uses an unresolved <drawing /> placeholder.",
                        "tokens": 9,
                        "chunk_order_index": 0,
                        "full_doc_id": "doc-lightrag",
                        "file_path": "doc-assets.pdf",
                        "sidecar": {"refs": [{"id": "block-assets"}]},
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        sidecar_dir = self.workspace_root / backend["workspace"] / "inputs" / backend["workspace"] / "__parsed__" / "doc-assets.pdf.parsed"
        sidecar_dir.mkdir(parents=True)
        (sidecar_dir / "doc-assets.blocks.jsonl").write_text(
            "\n".join(
                [
                    json.dumps({"type": "meta", "format": "lightrag"}),
                    json.dumps(
                        {
                            "type": "content",
                            "blockid": "block-assets",
                            "content": "Block has unresolved <drawing /> placeholder.",
                            "positions": [{"anchor": "2", "range": [10, 20, 30, 40]}],
                        }
                    ),
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        def query_final_chunk(question, mode, top_k):
            return QueryResponse(
                answer="Table 3 and the sidecar figure contain supporting results.[1]",
                citations=[
                    {
                        "reference_id": "1",
                        "document_id": "doc-assets.pdf",
                        "chunk_id": "chunk-final-assets",
                        "title": "doc-assets.pdf",
                        "snippet": "Result uses unresolved drawing.",
                        "score": 0.9,
                    }
                ],
                raw={"retrieval": {"data": {"chunks": []}}},
            )

        self.fake_client.query_data = query_final_chunk

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "What do Table 3 and the figure show?", "mode": "hybrid", "top_k": 1},
        )
        citation_id = response.json()["citations"][0]["citation_id"]
        source = self.client.get(f"/v1/knowledge-bases/kb-a/citations/{citation_id}/source")

        self.assertEqual(source.status_code, 200, source.text)
        source_body = source.json()
        self.assertEqual(source_body["assets"], [])
        self.assertEqual(source_body["source_chain"]["asset_ids"], [])
        self.assertEqual(source_body["source_chain"]["raw_placeholder_types"], ["drawing"])
        self.assertFalse(source_body["source_summary"]["has_assets"])
        self.assertEqual(source_body["source_summary"]["source_type"], "text")
        self.assertEqual(source_body["source_summary"]["display_mode"], "text")

    def test_citation_source_resolves_direct_lightrag_sidecar_asset_refs(self):
        store = ProductStore(self.db_path)
        backend = store.ensure_lightrag_backend("kb-a", "http://127.0.0.1:9621", 9630)
        store.record_document("kb-a", "doc-1", "Doc 1", "doc-assets.pdf", "indexed")
        storage_dir = self.workspace_root / backend["workspace"] / "storage" / backend["workspace"]
        storage_dir.mkdir(parents=True)
        (storage_dir / "kv_store_doc_status.json").write_text(
            json.dumps(
                {
                    "doc-lightrag": {
                        "file_path": "doc-assets.pdf",
                        "chunks_list": ["chunk-final-assets"],
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (storage_dir / "kv_store_text_chunks.json").write_text(
            json.dumps(
                {
                    "chunk-final-assets": {
                        "content": 'Result uses <table id="tb-demo"></table> and <drawing id="im-demo" />.',
                        "tokens": 9,
                        "chunk_order_index": 0,
                        "full_doc_id": "doc-lightrag",
                        "file_path": "doc-assets.pdf",
                        "sidecar": {
                            "refs": [
                                {"type": "block", "id": "block-assets"},
                                {"type": "table", "id": "tb-demo"},
                                {"type": "table", "id": "tb-empty"},
                                {"type": "drawing", "id": "im-demo"},
                            ]
                        },
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        sidecar_dir = self.workspace_root / backend["workspace"] / "inputs" / backend["workspace"] / "__parsed__" / "doc-assets.pdf.parsed"
        sidecar_dir.mkdir(parents=True)
        (sidecar_dir / "doc-assets.blocks.jsonl").write_text(
            "\n".join(
                [
                    json.dumps({"type": "meta", "format": "lightrag"}),
                    json.dumps(
                        {
                            "type": "content",
                            "blockid": "block-assets",
                            "content": 'Block has <table id="tb-demo"></table> and <drawing id="im-demo" />.',
                            "positions": [{"anchor": "2", "range": [10, 20, 30, 40]}],
                        }
                    ),
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        (sidecar_dir / "doc-assets.tables.json").write_text(
            json.dumps(
                [
                        {
                            "id": "tb-demo",
                            "blockid": "block-assets",
                            "positions": [{"anchor": "2", "range": [11, 21, 31, 41]}],
                            "content": json.dumps(
                                {
                                    "table_caption": [
                                        {"type": "text", "content": "Table 3. 24-Week Study Outcomes"}
                                    ],
                                    "html": "<table><tr><td>Outcome</td><td>Combination</td><td>Control</td></tr><tr><td>CST change</td><td>-110</td><td>-62</td></tr></table>",
                                }
                            ),
                        },
                        {
                            "id": "tb-empty",
                            "blockid": "block-assets",
                            "caption": "Empty sidecar table",
                            "positions": [{"anchor": "2", "range": [12, 22, 32, 42]}],
                            "content": "",
                        }
                    ],
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (sidecar_dir / "doc-assets.drawings.json").write_text(
            json.dumps(
                [
                    {
                        "id": "im-demo",
                        "blockid": "block-assets",
                        "caption": "Sidecar figure",
                        "path": "doc-assets.blocks.assets/figure-one.jpg",
                        "positions": [{"anchor": "2", "range": [50, 60, 70, 80]}],
                    }
                ],
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        asset_dir = sidecar_dir / "doc-assets.blocks.assets"
        asset_dir.mkdir()
        (asset_dir / "figure-one.jpg").write_bytes(b"fake image bytes")

        def query_final_chunk(question, mode, top_k):
            return QueryResponse(
                answer="Table 3 and the sidecar figure contain supporting results.[1]",
                citations=[
                    {
                        "reference_id": "1",
                        "document_id": "doc-assets.pdf",
                        "chunk_id": "chunk-final-assets",
                        "title": "doc-assets.pdf",
                        "snippet": "Result uses table and drawing.",
                        "score": 0.9,
                    }
                ],
                raw={"retrieval": {"data": {"chunks": []}}},
            )

        self.fake_client.query_data = query_final_chunk

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "What do Table 3 and the figure show?", "mode": "hybrid", "top_k": 1},
        )
        citation_id = response.json()["citations"][0]["citation_id"]
        source = self.client.get(f"/v1/knowledge-bases/kb-a/citations/{citation_id}/source")

        self.assertEqual(source.status_code, 200, source.text)
        source_body = source.json()
        self.assertEqual([asset["id"] for asset in source_body["assets"]], ["tb-demo", "im-demo"])
        self.assertEqual([asset["asset_type"] for asset in source_body["assets"]], ["table", "drawing"])
        self.assertEqual(source_body["assets"][0]["caption"], "Table 3. 24-Week Study Outcomes")
        self.assertEqual(source_body["assets"][0]["table"]["rows"][0][0]["text"], "Outcome")
        self.assertEqual(source_body["assets"][0]["table"]["rows"][1][0]["text"], "CST change")
        self.assertEqual(source_body["assets"][0]["table"]["rows"][1][1]["text"], "-110")
        self.assertEqual(source_body["assets"][1]["caption"], "Sidecar figure")
        self.assertEqual(
            source_body["assets"][1]["preview_url"],
            "/v1/knowledge-bases/kb-a/documents/doc-1/assets/im-demo/file",
        )
        asset_file = self.client.get(source_body["assets"][1]["preview_url"])
        self.assertEqual(asset_file.status_code, 200)
        self.assertEqual(asset_file.content, b"fake image bytes")
        self.assertEqual(source_body["source_chain"]["asset_ids"], ["tb-demo", "im-demo"])
        self.assertEqual(source_body["source_summary"]["display_mode"], "mixed")
        self.assertTrue(source_body["source_summary"]["has_assets"])

    def test_direct_vlm_asset_source_recovers_product_page_and_context(self):
        store = ProductStore(self.db_path)
        backend = store.ensure_lightrag_backend("kb-a", "http://127.0.0.1:9621", 9630)
        store.record_document("kb-a", "doc-1", "Doc 1", "doc-assets.pdf", "processed")
        store.replace_source_blocks(
            "kb-a",
            "doc-1",
            [
                {
                    "id": "source-figure-1",
                    "block_index": 0,
                    "page_idx": 2,
                    "block_type": "image",
                    "text": "Figure 1 participant flowchart.",
                    "bbox": [120, 80, 888, 593],
                    "asset_id": "asset-image-1",
                }
            ],
        )
        store.replace_document_assets(
            "kb-a",
            "doc-1",
            [
                {
                    "id": "asset-image-1",
                    "asset_type": "image",
                    "page_idx": 2,
                    "bbox": [120, 80, 888, 593],
                    "caption": "Protocol-specified visits (\u00b11 week) through 24 weeks.",
                    "raw": {"img_path": "C:/parser/images/flow.jpg"},
                }
            ],
        )
        storage_dir = self.workspace_root / backend["workspace"] / "storage" / backend["workspace"]
        storage_dir.mkdir(parents=True)
        (storage_dir / "kv_store_doc_status.json").write_text(
            json.dumps(
                {"doc-lightrag": {"file_path": "doc-assets.pdf", "chunks_list": ["mm-flow"]}},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (storage_dir / "kv_store_text_chunks.json").write_text(
            json.dumps(
                {
                    "mm-flow": {
                        "content": "[Image Type]Flowchart. Participants progress through the trial.",
                        "tokens": 12,
                        "chunk_order_index": 0,
                        "full_doc_id": "doc-lightrag",
                        "file_path": "doc-assets.pdf",
                        "sidecar": {"refs": [{"type": "drawing", "id": "im-demo"}]},
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        sidecar_dir = self.workspace_root / backend["workspace"] / "inputs" / backend["workspace"] / "__parsed__" / "doc-assets.pdf.parsed"
        sidecar_dir.mkdir(parents=True)
        asset_dir = sidecar_dir / "doc-assets.blocks.assets"
        asset_dir.mkdir()
        (asset_dir / "flow.jpg").write_bytes(b"fake image bytes")
        (sidecar_dir / "doc-assets.drawings.json").write_text(
            json.dumps(
                {
                    "version": "1.0",
                    "drawings": {
                        "im-demo": {
                            "id": "im-demo",
                            "caption": "Protocol-specified visits (\u00c2\u00b11 week) through 24 weeks.",
                            "path": "doc-assets.blocks.assets/flow.jpg",
                            "self_ref": "content_list_v2.json#/2/8",
                            "llm_analyze_result": {
                                "status": "success",
                                "description": "Participants progress through the trial.",
                            },
                        }
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (sidecar_dir / "doc-assets.blocks.jsonl").write_text(
            "\n".join(
                [
                    json.dumps({"type": "meta", "format": "lightrag"}),
                    json.dumps(
                        {
                            "type": "content",
                            "blockid": "block-before",
                            "content": "Study participants entered the run-in phase.",
                            "positions": [{"anchor": "3", "range": [100, 600, 480, 760]}],
                        }
                    ),
                    json.dumps(
                        {
                            "type": "content",
                            "blockid": "block-after",
                            "content": "Results describe the randomized groups.",
                            "positions": [{"anchor": "3", "range": [100, 760, 480, 860]}],
                        }
                    ),
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        query = store.record_query(
            knowledge_base_id="kb-a",
            question="Explain the system layers.",
            answer="Participants progress through the trial.[E1]",
            mode="mix",
            citations=[
                {
                    "evidence_id": "E1",
                    "reference_id": "1",
                    "document_id": "doc-assets.pdf",
                    "chunk_id": "mm-flow",
                    "title": "doc-assets.pdf",
                    "snippet": "[Image Type]Flowchart. Participants progress through the trial.",
                    "asset_id": "im-demo",
                    "source_type": "lightrag_final",
                }
            ],
        )
        citation_id = store.list_citations(query["id"])[0]["id"]
        source = self.client.get(f"/v1/knowledge-bases/kb-a/citations/{citation_id}/source")

        self.assertEqual(source.status_code, 200, source.text)
        body = source.json()
        self.assertEqual(body["source_summary"]["page_start"], 2)
        self.assertEqual(body["source_summary"]["page_end"], 2)
        self.assertEqual(
            [block["id"] for block in body["source_blocks"]],
            ["source-figure-1"],
        )
        self.assertEqual(body["source_chain"]["positions"][0]["page_idx"], 2)
        self.assertEqual(body["source_chain"]["positions"][0]["bbox"], [120.0, 80.0, 888.0, 593.0])
        self.assertEqual([asset["id"] for asset in body["assets"]], ["asset-image-1"])

    def test_lightrag_v2_asset_self_ref_recovers_page_index(self):
        page_idx, bbox = main_module._lightrag_sidecar_asset_position(
            {"self_ref": "content_list_v2.json#/6/0"}
        )

        self.assertEqual(page_idx, 6)
        self.assertEqual(bbox, [])

    def test_caption_mentioned_sidecar_table_asset_matches_table_number(self):
        assets = main_module._caption_mentioned_sidecar_assets(
            {"text": "Additional OCT outcomes are presented in Table 3."},
            {
                "tb-1": {"id": "tb-1", "asset_type": "table", "caption": "Table 1. Baseline Patient Characteristics"},
                "tb-3": {"id": "tb-3", "asset_type": "table", "caption": "Table 3. 24-Week Study Outcomes"},
            },
        )

        self.assertEqual([asset["id"] for asset in assets], ["tb-3"])

    def test_sidecar_asset_dedup_matches_product_asset_by_type_and_caption(self):
        self.assertTrue(
            main_module._asset_duplicates_existing(
                {"id": "tb-sidecar", "asset_type": "table", "caption": "Table 3. 24-Week Study Outcomes<sup>a</sup>"},
                [{"id": "asset-table-4", "asset_type": "table", "caption": "Table 3. 24-Week Study Outcomesa"}],
            )
        )

    def test_unreferenced_multi_asset_chunk_keeps_only_assets_on_hit_pages(self):
        assets = main_module._assets_relevant_to_chunk_pages(
            {
                "page_start": 1,
                "page_end": 1,
                "source_block_ids": ["hit-block"],
            },
            [
                {"id": "context-before", "page_idx": 0},
                {"id": "hit-block", "page_idx": 1},
                {"id": "context-after", "page_idx": 2},
            ],
            [
                {"id": "asset-page-0", "page_idx": 0},
                {"id": "asset-page-1", "page_idx": 1},
                {"id": "asset-page-3", "page_idx": 3},
            ],
        )

        self.assertEqual([asset["id"] for asset in assets], ["asset-page-1"])

    def test_figure_question_drops_neighbor_table_assets_from_text_evidence(self):
        assets = main_module._filter_citation_assets(
            {"source_type": "lightrag_final", "chunk_id": "doc-demo-chunk-010"},
            "Maturi 论文 Figure 1 从入组到最终分析的人数流程是什么？",
            "114 名参与者完成随访 [E2]。",
            {
                "id": "doc-demo-chunk-010",
                "text": "Study participants completed follow-up. Table 1 and Table 2 follow.",
            },
            [
                {"id": "asset-table-1", "asset_type": "table", "caption": "Table 1. Baseline characteristics"},
                {"id": "asset-table-2", "asset_type": "table", "caption": "Table 2. Ocular characteristics"},
            ],
        )

        self.assertEqual(assets, [])

    def test_named_table_question_keeps_only_the_matching_table_asset(self):
        assets = main_module._filter_citation_assets(
            {"source_type": "lightrag_final", "chunk_id": "doc-demo-chunk-021"},
            "Table 3 中两组的 Mean (SD) letter score 分别是多少？",
            "两组分别为 66 (13.4) 和 66 (15.1) [E1]。",
            {"id": "doc-demo-chunk-021", "text": "Table 3. 24-Week Study Outcomes"},
            [
                {"id": "asset-table-1", "asset_type": "table", "caption": "Table 1. Baseline characteristics"},
                {"id": "asset-table-3", "asset_type": "table", "caption": "Table 3. 24-Week Study Outcomes"},
            ],
        )

        self.assertEqual([asset["id"] for asset in assets], ["asset-table-3"])

    def test_explicit_drawing_path_filters_oversized_chunk_asset_ids(self):
        refs = main_module._asset_ref_keys("document.blocks.assets/target-image.jpg")
        assets = main_module._assets_matching_placeholder_refs(
            [
                {"id": "asset-1", "raw": {"img_path": "parser/images/unrelated.jpg"}},
                {"id": "asset-2", "raw": {"img_path": "parser/images/target-image.jpg"}},
                {"id": "asset-3", "raw": {"img_path": "parser/images/another.jpg"}},
            ],
            refs,
        )

        self.assertEqual([asset["id"] for asset in assets], ["asset-2"])

    def test_sidecar_asset_ids_match_only_the_explicit_drawing_path(self):
        asset_ids = main_module._sidecar_asset_ids(
            '<drawing id="im-target" path="document.blocks.assets/target-image.jpg" />',
            [
                {
                    "id": "asset-image-1",
                    "asset_type": "image",
                    "raw": {"img_path": "parser/images/unrelated.jpg"},
                },
                {
                    "id": "asset-image-2",
                    "asset_type": "image",
                    "raw": {"img_path": "parser/images/target-image.jpg"},
                },
                {
                    "id": "asset-image-3",
                    "asset_type": "image",
                    "raw": {"img_path": "parser/images/another.jpg"},
                },
            ],
        )

        self.assertEqual(asset_ids, ["asset-image-2"])

    def test_explicit_citation_asset_does_not_depend_on_question_keywords(self):
        allowed = main_module._citation_allows_assets(
            {
                "source_type": "lightrag_final",
                "chunk_id": "chunk-final-1",
                "asset_id": "asset-image-1",
                "asset_type": "image",
            },
            "The system has three layers [E1].",
            "Explain the system layers.",
        )

        self.assertTrue(allowed)

    def test_citation_asset_reference_is_normalized_to_product_asset_id(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-1", "Architecture", "architecture.docx", "indexed")
        store.replace_document_assets(
            "kb-a",
            "doc-1",
            [
                {
                    "id": "asset-image-1",
                    "asset_type": "image",
                    "page_idx": 4,
                    "raw": {"img_path": "architecture.blocks.assets/target-image.jpg"},
                },
                {
                    "id": "asset-image-2",
                    "asset_type": "image",
                    "page_idx": 5,
                    "raw": {"img_path": "architecture.blocks.assets/unrelated.jpg"},
                },
            ],
        )
        citation = {
            "asset_id": "im-upstream-1",
            "asset_type": "image",
        }

        main_module._normalize_citation_asset_reference(
            store,
            "kb-a",
            "doc-1",
            citation,
            '<drawing id="im-upstream-1" path="architecture.blocks.assets/target-image.jpg" />',
        )

        self.assertEqual(citation["upstream_asset_id"], "im-upstream-1")
        self.assertEqual(citation["asset_id"], "asset-image-1")
        self.assertEqual(citation["asset_type"], "image")

    def test_table_citation_source_maps_nested_sidecar_image_path_to_product_asset(self):
        store = ProductStore(self.db_path)
        backend = store.ensure_lightrag_backend("kb-a", "http://127.0.0.1:9621", 9630)
        store.record_document("kb-a", "doc-1", "Paper", "paper.pdf", "indexed")
        store.replace_document_assets(
            "kb-a",
            "doc-1",
            [
                {
                    "id": "asset-table-4",
                    "asset_type": "table",
                    "page_idx": 4,
                    "caption": "Table 3. 24-Week Study Outcomes",
                    "table": {
                        "rows": [
                            [
                                {"text": "Outcome"},
                                {"text": "Combination"},
                                {"text": "Control"},
                            ],
                            [
                                {"text": "Mean (SD) letters"},
                                {"text": "2.7 (9.8)"},
                                {"text": "3.0 (7.1)"},
                            ],
                        ]
                    },
                    "raw": {"img_path": "parser/images/table-3-hash.jpg"},
                }
            ],
        )
        sidecar_dir = (
            self.workspace_root
            / backend["workspace"]
            / "inputs"
            / backend["workspace"]
            / "__parsed__"
            / "paper.pdf.parsed"
        )
        sidecar_dir.mkdir(parents=True)
        (sidecar_dir / "paper.blocks.jsonl").write_text(
            json.dumps({"type": "meta", "format": "lightrag"}) + "\n",
            encoding="utf-8",
        )
        (sidecar_dir / "paper.tables.json").write_text(
            json.dumps(
                [
                    {
                        "id": "tb-upstream-0004",
                        "positions": [{"anchor": "5", "range": [100, 200, 800, 700]}],
                        "content": json.dumps(
                            {
                                "image_source": {"path": "images/table-3-hash.jpg"},
                                "table_caption": "Table 3. 24-Week Study Outcomes",
                                "html": (
                                    "<table><tr><td>Outcome</td><td>Combination</td><td>Control</td></tr>"
                                    "<tr><td>Mean (SD) letters</td><td>2.7 (9.8)</td>"
                                    "<td>3.0 (7.1)</td></tr></table>"
                                ),
                            }
                        ),
                    }
                ],
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        query = store.record_query(
            knowledge_base_id="kb-a",
            question="What are the two Mean (SD) letters values in Table 3?",
            answer="The values are 2.7 (9.8) and 3.0 (7.1) [E1].",
            mode="mix",
            citations=[
                {
                    "evidence_id": "E1",
                    "reference_id": "1",
                    "document_id": "doc-1",
                    "chunk_id": "chunk-table-fragment",
                    "title": "paper.pdf",
                    "snippet": "Mean (SD) letters | 2.7 (9.8) | 3.0 (7.1)",
                    "asset_id": "tb-upstream-0004",
                    "asset_type": "table",
                    "source_type": "lightrag_final",
                }
            ],
        )
        citation_id = store.list_citations(query["id"])[0]["id"]

        source = self.client.get(f"/v1/knowledge-bases/kb-a/citations/{citation_id}/source")

        self.assertEqual(source.status_code, 200, source.text)
        body = source.json()
        self.assertEqual([asset["id"] for asset in body["assets"]], ["asset-table-4"])
        self.assertEqual(body["source_summary"]["display_mode"], "asset")
        self.assertEqual(body["evidence"]["kind"], "table")

    def test_asset_refs_ignore_drawings_from_neighbor_context_blocks(self):
        refs = main_module._citation_placeholder_asset_refs(
            {"source_block_ids": ["hit-block"], "text": "matched text"},
            [
                {
                    "id": "neighbor-block",
                    "text": '<drawing path="assets/neighbor.jpg" />',
                },
                {
                    "id": "hit-block",
                    "text": '<drawing path="assets/hit.jpg" />',
                },
            ],
        )

        self.assertIn("hit.jpg", refs)
        self.assertNotIn("neighbor.jpg", refs)

    def test_product_lightrag_answer_does_not_expose_raw_asset_tags(self):
        answer = main_module._product_lightrag_answer(
            'Context mentions <drawing id="im-demo" /> and <table id="tb-demo"></table> [1].',
            [{"reference_id": "1"}],
        )

        self.assertNotIn("<drawing", answer)
        self.assertNotIn("<table", answer)
        self.assertIn("[image/drawing source]", answer)
        self.assertIn("[E1]", answer)

    def test_figure_query_does_not_use_product_asset_when_lightrag_answer_is_unbound(self):
        store = ProductStore(self.db_path)
        store.record_document(
            "kb-a",
            "doc-med",
            "Medical paper.pdf",
            "Medical paper.pdf",
            "indexed",
        )
        store.replace_source_blocks(
            "kb-a",
            "doc-med",
            [
                {
                    "id": "block-figure-1",
                    "block_index": 0,
                    "page_idx": 2,
                    "block_type": "image",
                    "text": "Figure 1. Protocol-specified visits.",
                    "bbox": [120, 837, 179, 852],
                    "asset_id": "asset-image-1",
                }
            ],
        )
        store.replace_document_assets(
            "kb-a",
            "doc-med",
            [
                {
                    "id": "asset-image-1",
                    "asset_type": "image",
                    "page_idx": 2,
                    "bbox": [120, 837, 179, 852],
                    "caption": (
                        "Protocol-specified visits occurred at baseline and every 4 weeks "
                        "through 24 weeks after randomization."
                    ),
                    "ocr_text": "",
                    "table": {},
                }
            ],
        )

        def query_declines(question, mode, top_k, **kwargs):
            return QueryResponse(
                answer='The Context does not describe the content of Figure 1.',
                citations=[
                    {
                        "reference_id": "1",
                        "document_id": "doc-med",
                        "chunk_id": "chunk-unrelated",
                        "title": "Medical paper.pdf",
                        "snippet": "Unrelated table placeholder",
                        "score": 0.2,
                    }
                ],
                raw={"data": {"chunks": []}},
            )

        self.fake_client.query_data = query_declines

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "Figure 1 shows what?", "mode": "mix", "top_k": 3},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["answer"], "现有资料不足以提供可核验的答案。")
        self.assertEqual(body["citations"], [])
        self.assertEqual(body["debug"]["answer_path"], "insufficient_evidence")

    def test_table_query_does_not_use_product_asset_when_lightrag_answer_is_unbound(self):
        store = ProductStore(self.db_path)
        store.record_document(
            "kb-a",
            "doc-med",
            "Medical paper.pdf",
            "Medical paper.pdf",
            "indexed",
        )
        store.replace_source_blocks(
            "kb-a",
            "doc-med",
            [
                {
                    "id": "block-table-3",
                    "block_index": 0,
                    "page_idx": 4,
                    "block_type": "table",
                    "text": "Table 3. 24-Week Study Outcomes",
                    "bbox": [119, 630, 496, 655],
                    "asset_id": "asset-table-3",
                }
            ],
        )
        store.replace_document_assets(
            "kb-a",
            "doc-med",
            [
                {
                    "id": "asset-table-3",
                    "asset_type": "table",
                    "page_idx": 4,
                    "bbox": [119, 630, 496, 655],
                    "caption": "Table 3. 24-Week Study Outcomes",
                    "ocr_text": "",
                    "table": {
                        "rows": [
                            [{"text": "Outcome"}, {"text": "Dexamethasone + Ranibizumab"}, {"text": "Sham + Ranibizumab"}],
                            [{"text": "Mean (SD) letter score"}, {"text": "66 (13.4)"}, {"text": "66 (15.1)"}],
                        ]
                    },
                }
            ],
        )

        def query_declines(question, mode, top_k, **kwargs):
            return QueryResponse(
                answer="The Context does not contain Table 3.",
                citations=[],
                raw={"data": {"chunks": []}},
            )

        self.fake_client.query_data = query_declines

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "What does Table 3 report?", "mode": "mix", "top_k": 3},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["answer"], "现有资料不足以提供可核验的答案。")
        self.assertEqual(body["citations"], [])
        self.assertEqual(body["debug"]["answer_path"], "insufficient_evidence")

    def test_figure_query_does_not_promote_unbound_table_asset_with_image_path(self):
        image_path = Path(self.temp_dir.name) / "figure-1.jpg"
        image_path.write_bytes(b"\xff\xd8\xff\xe0fake-jpeg")
        store = ProductStore(self.db_path)
        store.record_document(
            "kb-a",
            "doc-docx",
            "design.docx",
            "design.docx",
            "indexed",
        )
        store.replace_document_assets(
            "kb-a",
            "doc-docx",
            [
                {
                    "id": "asset-table-1",
                    "asset_type": "table",
                    "page_idx": 0,
                    "bbox": [],
                    "caption": "",
                    "ocr_text": "",
                    "table": {
                        "rows": [
                            [{"text": "MVP target chain overview"}],
                            [{"text": "Upload File -> MinerU Parsing -> LightRAG Query -> Source Verification"}],
                        ]
                    },
                    "raw": {"type": "table", "img_path": str(image_path)},
                }
            ],
        )

        def query_declines(question, mode, top_k, **kwargs):
            return QueryResponse(
                answer='There is no explicit description of "Figure 1" in the provided context.',
                citations=[],
                raw={"data": {"chunks": []}},
            )

        self.fake_client.query_data = query_declines

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "Figure 1 shows what?", "mode": "mix", "top_k": 3},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["answer"], "现有资料不足以提供可核验的答案。")
        self.assertEqual(body["citations"], [])

    def test_unbound_visual_summary_does_not_create_product_answer_or_audit_event(self):
        image_path = Path(self.temp_dir.name) / "source-verification-flow.jpg"
        image_path.write_bytes(b"\xff\xd8\xff\xe0fake-jpeg")
        store = ProductStore(self.db_path)
        store.record_document(
            "kb-a",
            "doc-flow",
            "source verification design.pdf",
            "source verification design.pdf",
            "indexed",
        )
        store.replace_document_assets(
            "kb-a",
            "doc-flow",
            [
                {
                    "id": "asset-image-flow",
                    "asset_type": "image",
                    "page_idx": 0,
                    "bbox": [10, 20, 300, 220],
                    "caption": "",
                    "ocr_text": "",
                    "table": {},
                    "raw": {
                        "img_path": str(image_path),
                        "visual_summary": "A flowchart showing answer citation to LightRAG chunk to sidecar refs to original page source verification.",
                    },
                }
            ],
        )

        def query_declines(question, mode, top_k, **kwargs):
            return QueryResponse(
                answer="The provided context does not mention a source verification flowchart.",
                citations=[],
                raw={"data": {"chunks": []}},
            )

        self.fake_client.query_data = query_declines

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "哪张图展示了来源核验？", "mode": "mix", "top_k": 3},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["answer"], "现有资料不足以提供可核验的答案。")
        self.assertEqual(body["citations"], [])
        self.assertEqual(body["debug"]["answer_grounding"], "insufficient_evidence")
        self.assertEqual(body["debug"]["answer_path"], "insufficient_evidence")
        self.assertEqual(body["debug"]["asset_query"]["candidate_count"], 0)
        usage = self.client.get("/v1/model-usage/events?knowledge_base_id=kb-a&limit=20")
        self.assertEqual(usage.status_code, 200, usage.text)
        asset_events = [event for event in usage.json() if event["operation"] == "asset_answer"]
        self.assertEqual(asset_events, [])

    def test_unbound_image_without_semantic_text_fails_closed(self):
        image_path = Path(self.temp_dir.name) / "unlabelled-figure.jpg"
        image_path.write_bytes(b"\xff\xd8\xff\xe0fake-jpeg")
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-image", "image-only.pdf", "image-only.pdf", "indexed")
        store.replace_document_assets(
            "kb-a",
            "doc-image",
            [
                {
                    "id": "asset-image-1",
                    "asset_type": "image",
                    "page_idx": 0,
                    "caption": "",
                    "ocr_text": "",
                    "table": {},
                    "raw": {"img_path": str(image_path)},
                }
            ],
        )

        def query_declines(question, mode, top_k, **kwargs):
            return QueryResponse(
                answer="根据提供的上下文，无法回答图片内容。",
                citations=[],
                raw={"data": {"chunks": []}},
            )

        self.fake_client.query_data = query_declines

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "图1说明什么？", "mode": "mix", "top_k": 3},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["debug"]["answer_path"], "insufficient_evidence")
        self.assertEqual(body["answer"], "现有资料不足以提供可核验的答案。")
        self.assertEqual(body["citations"], [])

        usage = self.client.get("/v1/model-usage/events?knowledge_base_id=kb-a&limit=20")
        self.assertFalse(any(event["operation"] == "asset_answer" for event in usage.json()))

    def test_chinese_flowchart_query_fails_closed_when_lightrag_binding_is_missing(self):
        image_path = Path(self.temp_dir.name) / "protocol-flowchart.jpg"
        image_path.write_bytes(b"\xff\xd8\xff\xe0fake-jpeg")
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-flow", "clinical paper.pdf", "clinical paper.pdf", "indexed")
        store.replace_document_assets(
            "kb-a",
            "doc-flow",
            [
                {
                    "id": "asset-image-flow",
                    "asset_type": "image",
                    "page_idx": 2,
                    "caption": "",
                    "ocr_text": "",
                    "raw": {
                        "img_path": str(image_path),
                        "visual_summary": "The flowchart describes scheduled protocol visits from randomization through 24 weeks.",
                    },
                }
            ],
        )

        def query_weak_answer(question, mode, top_k, **kwargs):
            return QueryResponse(
                answer="根据提供的上下文，无法回答这个问题；并没有提供该流程图本身的图像或具体的视觉描述内容。",
                citations=[
                    {
                        "reference_id": "1",
                        "document_id": "clinical paper.pdf",
                        "chunk_id": "chunk-table-noise",
                        "title": "clinical paper.pdf",
                        "snippet": "<table><tr><td>unrelated table</td></tr></table>",
                    }
                ],
                raw={"data": {"chunks": []}},
            )

        self.fake_client.query_data = query_weak_answer

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "这张流程图说明什么？", "mode": "mix", "top_k": 3},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["debug"]["answer_path"], "insufficient_evidence")
        self.assertEqual(body["answer"], "现有资料不足以提供可核验的答案。")
        self.assertEqual(body["citations"], [])

    def test_unmarked_flowchart_answer_is_not_bound_to_product_asset(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-flow", "clinical paper.pdf", "clinical paper.pdf", "indexed")
        store.replace_document_assets(
            "kb-a",
            "doc-flow",
            [
                {
                    "id": "asset-image-flow",
                    "asset_type": "image",
                    "page_idx": 2,
                    "caption": "Protocol visits from enrollment through the 24-week analysis.",
                    "raw": {"img_path": "flow.jpg"},
                }
            ],
        )

        def query_with_vlm_answer(question, mode, top_k, **kwargs):
            return QueryResponse(
                answer=(
                    "The flowchart shows 203 patients entering the run-in phase, "
                    "129 eyes randomized, and 127 eyes included in the primary analysis."
                ),
                citations=[
                    {
                        "document_id": "clinical paper.pdf",
                        "chunk_id": "mm-flow",
                        "title": "clinical paper.pdf",
                        "snippet": (
                            "[Image Type]Flowchart. The image shows 203 patients entering the "
                            "run-in phase, 129 eyes randomized, and 127 eyes analyzed."
                        ),
                        "asset_id": "im-flow",
                    },
                    {
                        "document_id": "clinical paper.pdf",
                        "chunk_id": "mm-chart",
                        "title": "clinical paper.pdf",
                        "snippet": "[Image Type]Chart. Mean visual acuity by week.",
                        "asset_id": "im-chart",
                    },
                    {
                        "document_id": "clinical paper.pdf",
                        "chunk_id": "drawing-placeholder",
                        "title": "clinical paper.pdf",
                        "snippet": "Protocol visits from enrollment through the 24-week analysis.",
                        "asset_id": "im-flow",
                    },
                ],
                raw={"data": {"chunks": []}},
            )

        self.fake_client.query_data = query_with_vlm_answer

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "这张流程图说明什么？", "mode": "mix", "top_k": 8},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["answer"], "现有资料不足以提供可核验的答案。")
        self.assertEqual(body["citations"], [])

    def test_unreferenced_lightrag_answer_is_not_posthoc_bound(self):
        def query_without_references(question, mode, top_k, **kwargs):
            return QueryResponse(
                answer=(
                    "The first role was at Nanjing Renqi from 2012.09 to 2015.08. "
                    "The latest role was project manager from 2021.02 to 2025.06."
                ),
                citations=[
                    {
                        "document_id": "resume.docx",
                        "chunk_id": "first-role",
                        "snippet": "Nanjing Renqi, 2012.09-2015.08, development engineer.",
                    },
                    {
                        "document_id": "resume.docx",
                        "chunk_id": "latest-role",
                        "snippet": "Project manager, 2021.02-2025.06, latest work experience.",
                    },
                    {
                        "document_id": "resume.docx",
                        "chunk_id": "education-noise",
                        "snippet": "Bachelor degree in computer science.",
                    },
                ],
                raw={"data": {"chunks": []}},
            )

        self.fake_client.query_data = query_without_references
        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "Summarize the first and latest roles.", "mode": "mix", "top_k": 8},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["answer"], "现有资料不足以提供可核验的答案。")
        self.assertEqual(body["citations"], [])

    def test_flowchart_query_does_not_select_product_asset_without_binding(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-flow", "clinical paper.pdf", "clinical paper.pdf", "indexed")
        store.replace_document_assets(
            "kb-a",
            "doc-flow",
            [
                {
                    "id": "asset-image-scan",
                    "asset_type": "image",
                    "page_idx": 1,
                    "caption": "Fig. 1 SD-OCT eye scan at baseline.",
                    "raw": {"img_path": "scan.jpg"},
                },
                {
                    "id": "asset-image-flow",
                    "asset_type": "image",
                    "page_idx": 2,
                    "caption": "Protocol-specified visits occurred at baseline and every 4 weeks through 24 weeks.",
                    "raw": {"img_path": "flow.jpg"},
                },
            ],
        )

        def query_weak_answer(question, mode, top_k, **kwargs):
            return QueryResponse(answer="无法回答，未提供具体视觉描述。", citations=[], raw={"data": {"chunks": []}})

        self.fake_client.query_data = query_weak_answer

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "这张流程图说明什么？", "mode": "mix", "top_k": 3},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["answer"], "现有资料不足以提供可核验的答案。")
        self.assertEqual(body["citations"], [])

    def test_chinese_first_figure_query_requires_upstream_binding(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-figures", "figures.pdf", "figures.pdf", "indexed")
        store.replace_document_assets(
            "kb-a",
            "doc-figures",
            [
                {
                    "id": "asset-image-z",
                    "asset_type": "image",
                    "page_idx": 1,
                    "bbox": [10, 10, 100, 100],
                    "caption": "First figure shows the document upload pipeline.",
                    "raw": {"img_path": "first.jpg"},
                },
                {
                    "id": "asset-image-a",
                    "asset_type": "image",
                    "page_idx": 4,
                    "bbox": [10, 10, 100, 100],
                    "caption": "Second figure explains the audit table.",
                    "raw": {"img_path": "second.jpg"},
                },
            ],
        )

        def query_declines(question, mode, top_k, **kwargs):
            return QueryResponse(answer="没有找到第一张图的说明。", citations=[], raw={"data": {"chunks": []}})

        self.fake_client.query_data = query_declines

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "第一张图是什么？", "mode": "mix", "top_k": 3},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["answer"], "现有资料不足以提供可核验的答案。")
        self.assertEqual(body["citations"], [])

    def test_same_figure_number_across_documents_requires_upstream_binding(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-paper-b", "Paper B.pdf", "Paper B.pdf", "indexed")
        store.record_document("kb-a", "doc-paper-a", "Paper A.pdf", "Paper A.pdf", "indexed")
        store.replace_document_assets(
            "kb-a",
            "doc-paper-a",
            [
                {
                    "id": "asset-image-a1",
                    "asset_type": "image",
                    "page_idx": 0,
                    "caption": "Figure 1. Enrollment diagram for Paper A.",
                    "raw": {"img_path": "paper-a-figure-1.jpg"},
                }
            ],
        )
        store.replace_document_assets(
            "kb-a",
            "doc-paper-b",
            [
                {
                    "id": "asset-image-b1",
                    "asset_type": "image",
                    "page_idx": 0,
                    "caption": "Figure 1. Source verification architecture for Paper B.",
                    "raw": {"img_path": "paper-b-figure-1.jpg"},
                }
            ],
        )

        def query_declines(question, mode, top_k, **kwargs):
            return QueryResponse(answer="No explicit description of Figure 1.", citations=[], raw={"data": {"chunks": []}})

        self.fake_client.query_data = query_declines

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "Paper B 的 Figure 1 shows what?", "mode": "mix", "top_k": 3},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["answer"], "现有资料不足以提供可核验的答案。")
        self.assertEqual(body["citations"], [])

    def test_chinese_figure_and_table_queries_require_upstream_bindings(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-cn", "中文图表.pdf", "中文图表.pdf", "indexed")
        store.replace_document_assets(
            "kb-a",
            "doc-cn",
            [
                {
                    "id": "asset-image-cn-1",
                    "asset_type": "image",
                    "page_idx": 0,
                    "caption": "图1. 来源核验流程图",
                    "raw": {"img_path": "figure-cn-1.jpg"},
                },
                {
                    "id": "asset-table-cn-3",
                    "asset_type": "table",
                    "page_idx": 2,
                    "caption": "表3. 阶段三验收矩阵",
                    "table": {
                        "rows": [
                            [{"text": "能力"}, {"text": "验收"}],
                            [{"text": "来源核验"}, {"text": "答案句子绑定证据"}],
                        ]
                    },
                },
            ],
        )

        def query_declines(question, mode, top_k, **kwargs):
            return QueryResponse(answer="没有找到相关图表。", citations=[], raw={"data": {"chunks": []}})

        self.fake_client.query_data = query_declines

        figure_response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "图1说明什么？", "mode": "mix", "top_k": 3},
        )
        table_response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "表3包含什么？", "mode": "mix", "top_k": 3},
        )

        self.assertEqual(figure_response.status_code, 200, figure_response.text)
        self.assertEqual(table_response.status_code, 200, table_response.text)
        self.assertEqual(figure_response.json()["citations"], [])
        self.assertEqual(table_response.json()["citations"], [])
        self.assertEqual(figure_response.json()["debug"]["answer_path"], "insufficient_evidence")
        self.assertEqual(table_response.json()["debug"]["answer_path"], "insufficient_evidence")

    def test_english_table_label_before_chinese_text_is_a_single_asset_target(self):
        request = QueryRequest(question="Table 3中24周结果是什么？")

        targets = main_module._asset_query_targets(request.question)

        self.assertEqual(targets["labels"], [("table", "3")])
        self.assertTrue(main_module._is_single_asset_query_target(request))

    def test_query_returns_502_without_local_fallback_when_lightrag_query_fails(self):
        from rag_fusion_api.lightrag_client import LightRagClientError

        def query_failure(question, mode, top_k):
            raise LightRagClientError("LightRAG HTTP 500: AllocationQuota.FreeTierOnly")

        self.fake_client.query_data = query_failure
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-1", "Doc 1", "doc-1.pdf", "indexed")
        store.replace_source_blocks(
            "kb-a",
            "doc-1",
            [
                {
                    "id": "block-1",
                    "block_index": 0,
                    "page_idx": 0,
                    "block_type": "text",
                    "text": "alpha therapy improves vision outcome",
                }
            ],
        )
        store.replace_traceable_chunks(
            "kb-a",
            "doc-1",
            [
                {
                    "id": "chunk-1",
                    "chunk_index": 0,
                    "text": "alpha therapy improves vision outcome",
                    "source_type": "text",
                    "source_block_ids": ["block-1"],
                    "page_start": 0,
                }
            ],
        )

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "unrelated question", "mode": "hybrid", "top_k": 5},
        )

        self.assertEqual(response.status_code, 502)
        self.assertIn("AllocationQuota.FreeTierOnly", response.text)

        usage = self.client.get(
            "/v1/model-usage/summary",
            params={"knowledge_base_id": "kb-a"},
        )
        self.assertEqual(usage.status_code, 200)
        self.assertEqual(usage.json()["total_calls"], 0)
        self.assertEqual(usage.json()["total_events"], 2)
        self.assertEqual(usage.json()["by_event_kind"]["process"], 2)
        self.assertEqual(usage.json()["by_operation"], {})
        self.assertNotIn("local_evidence", usage.json()["by_model"])

    def test_citation_source_answer_text_keeps_chinese_sentence_with_trailing_evidence_marker(self):
        def query_with_citation(question, mode, top_k):
            return QueryResponse(
                answer="蔡峰第一份工作在南京仁齐科技有限责任公司。 [E1]",
                citations=[
                    {
                        "document_id": "doc-resume#chunk-first-job",
                        "chunk_id": "chunk-first-job",
                        "title": "doc-resume#chunk-first-job",
                        "snippet": "蔡峰第一份工作在南京仁齐科技有限责任公司。",
                        "score": 0.9,
                        "evidence_id": "E1",
                    }
                ],
                raw={"data": {"status": "success"}},
            )

        self.fake_client.query_data = query_with_citation
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-resume", "蔡峰项目经理简历.pdf", "resume.pdf", "indexed")
        store.replace_source_blocks(
            "kb-a",
            "doc-resume",
            [
                {
                    "id": "block-first-job",
                    "block_index": 0,
                    "page_idx": 0,
                    "block_type": "text",
                    "text": "蔡峰第一份工作在南京仁齐科技有限责任公司。",
                }
            ],
        )
        store.replace_traceable_chunks(
            "kb-a",
            "doc-resume",
            [
                {
                    "id": "chunk-first-job",
                    "chunk_index": 0,
                    "text": "蔡峰第一份工作在南京仁齐科技有限责任公司。",
                    "source_type": "text",
                    "source_block_ids": ["block-first-job"],
                    "page_start": 0,
                }
            ],
        )

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "蔡峰第一份工作是哪个公司？", "mode": "hybrid", "top_k": 1},
        )

        self.assertEqual(response.status_code, 200, response.text)
        citation_id = response.json()["citations"][0]["citation_id"]
        source = self.client.get(f"/v1/knowledge-bases/kb-a/citations/{citation_id}/source")

        self.assertEqual(source.status_code, 200, source.text)
        self.assertEqual(
            source.json()["answer_text"],
            "蔡峰第一份工作在南京仁齐科技有限责任公司。 [E1]",
        )

        usage = self.client.get(
            "/v1/model-usage/summary",
            params={"knowledge_base_id": "kb-a"},
        )
        self.assertEqual(usage.status_code, 200)
        self.assertEqual(usage.json()["total_calls"], 1)
        self.assertEqual(usage.json()["total_events"], 4)
        self.assertEqual(usage.json()["total_tokens"], 0)
        self.assertEqual(usage.json()["by_model"]["unknown"]["total_calls"], 1)
        self.assertEqual(usage.json()["by_operation"]["answer"]["total_calls"], 1)
        self.assertNotIn("evidence_composer", usage.json()["by_model"])

    def test_citation_source_returns_original_context_around_hit_blocks(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-context", "Doc", "doc.pdf", "indexed")
        store.replace_source_blocks(
            "kb-a",
            "doc-context",
            [
                {"id": "block-before", "block_index": 1, "page_idx": 0, "block_type": "text", "text": "上文"},
                {"id": "block-hit", "block_index": 2, "page_idx": 0, "block_type": "text", "text": "命中段落"},
                {"id": "block-after", "block_index": 3, "page_idx": 0, "block_type": "text", "text": "下文"},
            ],
        )
        store.replace_traceable_chunks(
            "kb-a",
            "doc-context",
            [
                {
                    "id": "chunk-hit",
                    "chunk_index": 1,
                    "text": "命中段落",
                    "source_type": "text",
                    "source_block_ids": ["block-hit"],
                    "page_start": 0,
                }
            ],
        )
        query = store.record_query(
            "kb-a",
            "question",
            "answer [E1]",
            "hybrid",
            [
                {
                    "document_id": "doc-context",
                    "chunk_id": "chunk-hit",
                    "snippet": "命中段落",
                    "evidence_id": "E1",
                    "answer_text": "answer [E1]",
                }
            ],
        )
        citation = store.list_citations(query["id"])[0]

        response = self.client.get(f"/v1/knowledge-bases/kb-a/citations/{citation['id']}/source")

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual([block["id"] for block in body["source_blocks"]], ["block-before", "block-hit", "block-after"])
        self.assertEqual(body["preview"]["highlight_block_ids"], ["block-hit"])
        self.assertEqual(body["evidence"]["kind"], "text")
        self.assertEqual(body["evidence"]["document_title"], "Doc")
        self.assertEqual(
            [passage["is_direct"] for passage in body["evidence"]["text_passages"]],
            [False, True, False],
        )

    def test_user_evidence_uses_resolved_lightrag_block_ids_for_direct_passages(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-resume", "Resume.docx", "resume.docx", "indexed")
        source_blocks = [
            {"id": "before-1", "block_index": 1, "page_idx": 1, "text": "参与项目："},
            {"id": "before-2", "block_index": 2, "page_idx": 1, "text": "上一份经历的项目"},
            {"id": "hit-title", "block_index": 3, "page_idx": 1, "text": "2012.09-2015.08 南京仁齐科技"},
            {"id": "hit-role", "block_index": 4, "page_idx": 1, "text": "研发工程师"},
            {"id": "hit-duty-1", "block_index": 5, "page_idx": 1, "text": "负责 Android 应用开发"},
            {"id": "hit-duty-2", "block_index": 6, "page_idx": 1, "text": "负责 Java 后端开发"},
        ]
        chunk = {
            "id": "resume-chunk-4",
            "source_block_ids": ["block-sidecar-6"],
            "lightrag_source_block_ids": ["hit-title", "hit-role", "hit-duty-1", "hit-duty-2"],
            "page_start": 1,
            "page_end": 1,
        }

        evidence = main_module._user_evidence(
            store,
            "kb-a",
            "doc-resume",
            "第一份工作是南京仁齐科技研发工程师 [E1]",
            chunk,
            source_blocks,
            [],
        )

        direct_passages = [passage for passage in evidence["text_passages"] if passage["is_direct"]]
        self.assertEqual(
            [passage["text"] for passage in direct_passages],
            [
                "2012.09-2015.08 南京仁齐科技",
                "研发工程师",
                "负责 Android 应用开发",
                "负责 Java 后端开发",
            ],
        )

    def test_public_citation_type_uses_allowed_table_asset_metadata(self):
        citations = [
            {
                "source_type": "lightrag_final",
                "asset_id": "tb-table-3",
                "_lightrag_asset_items": [
                    {"id": "tb-table-3", "asset_type": "table", "caption": "Table 3"}
                ],
            }
        ]

        main_module._attach_public_citation_asset_types(
            citations,
            "Table 3 reports 66 (13.4) and 66 (15.1) [E2]",
            "What does Table 3 report?",
        )

        self.assertEqual(citations[0]["asset_type"], "table")

    def test_text_evidence_does_not_allow_incidental_chunk_assets(self):
        self.assertFalse(
            main_module._citation_allows_assets(
                {"source_type": "lightrag_final", "asset_id": "asset-table-1"},
                "两组视力改善没有显著差异 [E1]。",
            )
        )
        self.assertTrue(
            main_module._citation_allows_assets(
                {"source_type": "asset", "asset_id": "asset-table-1"},
                "两组 Mean (SD) letter score 分别为 66 (13.4) 和 66 (15.1)。",
            )
        )

    def test_direct_asset_context_falls_back_to_same_page_and_type(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-table", "Paper", "paper.pdf", "indexed")
        store.replace_source_blocks(
            "kb-a",
            "doc-table",
            [
                {"id": "page-text", "block_index": 0, "page_idx": 4, "block_type": "text", "text": "正文"},
                {"id": "page-table", "block_index": 1, "page_idx": 4, "block_type": "table", "text": "Table 3"},
                {"id": "other-table", "block_index": 2, "page_idx": 5, "block_type": "table", "text": "Table 4"},
            ],
        )

        blocks = main_module._same_page_asset_context_blocks(
            store,
            "kb-a",
            "doc-table",
            {"asset_type": "table", "page_idx": 4},
        )

        self.assertEqual([block["id"] for block in blocks], ["page-table"])

    def test_user_evidence_text_removes_serialized_asset_metadata(self):
        text = '正文结论。 [table source]", "table_type":"simple_table", "table_nest_level":1}'

        self.assertEqual(main_module._user_evidence_text(text), "正文结论。")

    def test_query_records_model_usage_and_summary_endpoint_filters_by_knowledge_base(self):
        def query_with_usage(question, mode, top_k):
            return QueryResponse(
                answer="generated answer",
                citations=[],
                raw={
                    "answer": {
                        "model": "hunyuan-large",
                        "usage": {
                            "prompt_tokens": 12,
                            "completion_tokens": 4,
                            "total_tokens": 16,
                            "cache_hit": False,
                        },
                    }
                },
            )

        self.fake_client.query_data = query_with_usage
        other_store = ProductStore(self.db_path)
        other_store.record_model_usage(
            provider="lightrag",
            model="hunyuan-large",
            operation="query",
            status="succeeded",
            prompt_tokens=100,
            completion_tokens=100,
            knowledge_base_id="kb-other",
        )

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "question", "mode": "vector", "top_k": 5},
        )
        usage = self.client.get(
            "/v1/model-usage/summary",
            params={"knowledge_base_id": "kb-a"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(usage.status_code, 200)
        body = usage.json()
        self.assertEqual(body["knowledge_base_id"], "kb-a")
        self.assertEqual(body["total_calls"], 1)
        self.assertEqual(body["total_events"], 4)
        self.assertEqual(body["by_event_kind"], {"process": 3, "model_call": 1})
        self.assertEqual(body["prompt_tokens"], 12)
        self.assertEqual(body["completion_tokens"], 4)
        self.assertEqual(body["total_tokens"], 16)
        self.assertEqual(body["cache_miss"], 1)
        self.assertEqual(body["cache_hit"], 0)
        self.assertEqual(body["by_operation"]["answer"]["total_calls"], 1)
        self.assertEqual(set(body["by_operation"]), {"answer"})
        self.assertEqual(body["by_model"]["hunyuan-large"]["total_tokens"], 16)
        self.assertNotIn("evidence_composer", body["by_model"])

    def test_query_usage_audit_records_rewrite_query_data_answer_and_rerank_events(self):
        def query_with_usage(question, mode, top_k):
            return QueryResponse(
                answer="generated answer",
                citations=[],
                raw={
                    "answer": {
                        "model": "hunyuan-large",
                        "usage": {
                            "prompt_tokens": 12,
                            "completion_tokens": 4,
                            "total_tokens": 16,
                            "cache_hit": False,
                        },
                    }
                },
            )

        self.fake_client.query_data = query_with_usage

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "question", "mode": "mix", "top_k": 5},
        )
        events = self.client.get(
            "/v1/model-usage/events",
            params={"knowledge_base_id": "kb-a", "limit": 10},
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(events.status_code, 200, events.text)
        event_items = events.json()
        by_operation = {event["operation"]: event for event in event_items}
        self.assertEqual(set(by_operation), {"query_rewrite", "query_data", "answer", "rerank"})
        query_ids = {event["query_id"] for event in event_items}
        correlation_ids = {event["correlation_id"] for event in event_items}
        self.assertEqual(len(query_ids), 1)
        self.assertNotIn(None, query_ids)
        self.assertEqual(len(correlation_ids), 1)
        self.assertNotIn(None, correlation_ids)
        stored_query = ProductStore(self.db_path).get_query(next(iter(query_ids)))
        self.assertEqual(stored_query["correlation_id"], next(iter(correlation_ids)))
        self.assertEqual(by_operation["query_rewrite"]["provider"], "product")
        self.assertEqual(by_operation["query_rewrite"]["status"], "skipped")
        self.assertEqual(by_operation["query_rewrite"]["event_kind"], "process")
        self.assertEqual(by_operation["query_rewrite"]["raw_json"]["llm_called"], False)
        self.assertEqual(by_operation["query_data"]["provider"], "lightrag")
        self.assertEqual(by_operation["query_data"]["event_kind"], "process")
        self.assertEqual(by_operation["query_data"]["raw_json"]["mode"], "mix")
        self.assertEqual(by_operation["query_data"]["total_tokens"], 0)
        self.assertEqual(by_operation["answer"]["model"], "hunyuan-large")
        self.assertEqual(by_operation["answer"]["event_kind"], "model_call")
        self.assertEqual(by_operation["answer"]["total_tokens"], 16)
        self.assertEqual(by_operation["rerank"]["model"], "qwen3-rerank")
        self.assertEqual(by_operation["rerank"]["event_kind"], "process")
        self.assertEqual(by_operation["rerank"]["attribution_method"], "explicit")
        self.assertEqual(by_operation["rerank"]["raw_json"]["lightrag_rerank_status"], "skipped_no_chunks")

    def test_query_usage_marks_rerank_execution_unobservable_for_returned_chunks(self):
        def query_with_evidence(question, mode, top_k, **kwargs):
            return QueryResponse(
                answer="Direct answer [1]",
                citations=[
                    {
                        "reference_id": "1",
                        "document_id": "doc-a",
                        "chunk_id": "chunk-a",
                        "title": "source.pdf",
                        "snippet": "Direct answer evidence",
                    }
                ],
                raw={"data": {"chunks": [{"chunk_id": "chunk-a", "content": "Direct answer evidence"}]}},
            )

        self.fake_client.query_data = query_with_evidence

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "question", "mode": "vector", "top_k": 5, "enable_rerank": True},
        )
        events = self.client.get(
            "/v1/model-usage/events",
            params={"knowledge_base_id": "kb-a", "limit": 10},
        )

        self.assertEqual(response.status_code, 200, response.text)
        rerank_event = next(event for event in events.json() if event["operation"] == "rerank")
        self.assertEqual(rerank_event["status"], "unknown")
        self.assertEqual(rerank_event["raw_json"]["lightrag_rerank_status"], "unknown_unobservable")
        self.assertEqual(rerank_event["raw_json"]["requested"], True)
        self.assertEqual(rerank_event["raw_json"]["candidate_count"], 1)
        self.assertEqual(rerank_event["raw_json"]["execution_observable"], False)

    def test_query_usage_audit_records_primary_and_fallback_query_data_calls(self):
        def query_with_empty_mix(question, mode, top_k, **kwargs):
            self.fake_client.query_data_calls += 1
            if mode == "mix":
                return QueryResponse(
                    answer="No relevant context found for the query.",
                    citations=[],
                    raw={"data": {"chunks": []}, "answer": {"response": "No relevant context found for the query."}},
                )
            return QueryResponse(
                answer="vector answer [1]",
                citations=[
                    {
                        "reference_id": "1",
                        "document_id": "kb-a/vector.txt",
                        "chunk_id": "chunk-vector",
                        "title": "kb-a/vector.txt",
                        "snippet": "vector evidence",
                    }
                ],
                raw={
                    "data": {
                        "chunks": [
                            {
                                "file_path": "kb-a/vector.txt",
                                "chunk_id": "chunk-vector",
                                "content": "vector evidence",
                            }
                        ]
                    },
                    "answer": {"response": "vector answer [1]"},
                },
            )

        self.fake_client.query_data = query_with_empty_mix

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "Does adding dexamethasone provide benefits?", "mode": "mix", "top_k": 5},
        )
        events = self.client.get(
            "/v1/model-usage/events",
            params={"knowledge_base_id": "kb-a", "operation": "query_data", "limit": 10},
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(events.status_code, 200, events.text)
        query_events = list(reversed(events.json()))
        self.assertEqual([event["raw_json"]["phase"] for event in query_events], ["primary", "fallback"])
        self.assertEqual([event["raw_json"]["mode"] for event in query_events], ["mix", "vector"])
        self.assertEqual(query_events[0]["raw_json"]["evidence_count"], 0)
        self.assertGreater(query_events[1]["raw_json"]["evidence_count"], 0)

    def test_model_usage_summary_includes_lightrag_audit_log_and_frontend_aliases(self):
        audit_log = Path(self.temp_dir.name) / "model_usage.jsonl"

        def settings_override():
            return Settings(
                product_db_path=str(self.db_path),
                model_usage_log_path=str(audit_log),
            )

        app.dependency_overrides[get_settings] = settings_override
        store = ProductStore(self.db_path)
        backend = store.ensure_lightrag_backend("kb-a", "http://127.0.0.1:9621", 9630)
        audit_log.write_text(
            json.dumps(
                {
                    "created_at": "2026-06-24T09:00:00+08:00",
                    "provider": "openai-compatible",
                    "model": "embedding-v4",
                    "operation": "embeddings",
                    "status": "succeeded",
                    "prompt_tokens": 9,
                    "completion_tokens": 0,
                    "total_tokens": 9,
                    "cache_hit": False,
                    "workspace": backend["workspace"],
                },
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )

        response = self.client.get(
            "/v1/model-usage/summary",
            params={"knowledge_base_id": "kb-a", "date": "2026-06-24"},
        )
        refreshed = self.client.get(
            "/v1/model-usage/summary",
            params={"knowledge_base_id": "kb-a", "date": "2026-06-24"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(refreshed.status_code, 200)
        body = response.json()
        refreshed_body = refreshed.json()
        self.assertEqual(body["total_calls"], 1)
        self.assertEqual(body["calls"], 1)
        self.assertEqual(body["total_tokens"], 9)
        self.assertEqual(body["cache_miss"], 1)
        self.assertEqual(body["by_operation"]["embeddings"]["total_tokens"], 9)
        self.assertEqual(body["by_model"]["embedding-v4"]["total_calls"], 1)
        self.assertEqual(body["updated_at"], "2026-06-24T09:00:00+08:00")
        self.assertEqual(refreshed_body["updated_at"], body["updated_at"])

    def test_model_usage_audit_log_sync_is_cached_until_file_changes(self):
        audit_log = Path(self.temp_dir.name) / "model_usage.jsonl"

        def settings_override():
            return Settings(
                product_db_path=str(self.db_path),
                model_usage_log_path=str(audit_log),
            )

        app.dependency_overrides[get_settings] = settings_override
        store = ProductStore(self.db_path)
        backend = store.ensure_lightrag_backend("kb-a", "http://127.0.0.1:9621", 9630)

        def event(created_at: str, tokens: int):
            return json.dumps(
                {
                    "created_at": created_at,
                    "provider": "openai-compatible",
                    "model": "embedding-v4",
                    "operation": "embeddings",
                    "status": "succeeded",
                    "prompt_tokens": tokens,
                    "completion_tokens": 0,
                    "total_tokens": tokens,
                    "cache_hit": False,
                    "workspace": backend["workspace"],
                },
                ensure_ascii=False,
            )

        audit_log.write_text(event("2026-06-24T09:00:00+08:00", 9) + "\n", encoding="utf-8")

        with mock.patch.object(
            main_module,
            "_iter_audit_usage_rows",
            wraps=main_module._iter_audit_usage_rows,
        ) as audit_iter:
            first = self.client.get(
                "/v1/model-usage/summary",
                params={"knowledge_base_id": "kb-a", "date": "2026-06-24"},
            )
            second = self.client.get(
                "/v1/model-usage/events",
                params={"knowledge_base_id": "kb-a", "date": "2026-06-24"},
            )
            audit_log.write_text(
                event("2026-06-24T09:00:00+08:00", 9) + "\n"
                + event("2026-06-24T10:00:00+08:00", 11)
                + "\n",
                encoding="utf-8",
            )
            third = self.client.get(
                "/v1/model-usage/summary",
                params={"knowledge_base_id": "kb-a", "date": "2026-06-24"},
            )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(third.status_code, 200)
        self.assertEqual(audit_iter.call_count, 2)
        self.assertEqual(first.json()["total_calls"], 1)
        self.assertEqual(third.json()["total_calls"], 2)
        self.assertEqual(third.json()["total_tokens"], 20)

    def test_model_usage_audit_log_without_document_is_attributed_to_active_index_task(self):
        audit_log = Path(self.temp_dir.name) / "model_usage.jsonl"

        def settings_override():
            return Settings(
                product_db_path=str(self.db_path),
                model_usage_log_path=str(audit_log),
            )

        app.dependency_overrides[get_settings] = settings_override
        store = ProductStore(self.db_path)
        backend = store.ensure_lightrag_backend("kb-a", "http://127.0.0.1:9621", 9630)
        store.record_document("kb-a", "doc-index", "indexed.pdf", "indexed.pdf", "indexing")
        store.record_task(
            "task-index",
            "kb-a",
            "doc-index",
            "submitted",
            "index_processing",
            task_type="index_processing",
            correlation_id="corr-index-1",
        )
        audit_log.write_text(
            json.dumps(
                {
                    "created_at": "2026-06-24T09:00:00+08:00",
                    "provider": "openai-compatible",
                    "model": "embedding-v4",
                    "operation": "embeddings",
                    "status": "succeeded",
                    "prompt_tokens": 9,
                    "completion_tokens": 0,
                    "total_tokens": 9,
                    "cache_hit": False,
                    "workspace": backend["workspace"],
                },
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )

        response = self.client.get(
            "/v1/model-usage/events",
            params={"knowledge_base_id": "kb-a", "date": "2026-06-24"},
        )

        self.assertEqual(response.status_code, 200)
        events = response.json()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["document_id"], "doc-index")
        self.assertEqual(events[0]["task_id"], "task-index")
        self.assertEqual(events[0]["correlation_id"], "corr-index-1")
        self.assertEqual(events[0]["attribution_method"], "time_window_unique_task")
        self.assertEqual(events[0]["raw_json"]["attribution_task_id"], "task-index")
        self.assertEqual(events[0]["raw_json"]["attribution_stage"], "index_processing")

    def test_model_usage_audit_log_does_not_guess_between_overlapping_index_tasks(self):
        audit_log = Path(self.temp_dir.name) / "model_usage.jsonl"

        def settings_override():
            return Settings(
                product_db_path=str(self.db_path),
                model_usage_log_path=str(audit_log),
            )

        app.dependency_overrides[get_settings] = settings_override
        store = ProductStore(self.db_path)
        backend = store.ensure_lightrag_backend("kb-a", "http://127.0.0.1:9621", 9630)
        for suffix in ("a", "b"):
            store.record_document("kb-a", f"doc-{suffix}", f"{suffix}.pdf", f"{suffix}.pdf", "indexing")
            store.record_task(
                f"task-{suffix}",
                "kb-a",
                f"doc-{suffix}",
                "running",
                "index_processing",
                task_type="index",
                correlation_id=f"corr-{suffix}",
            )
        audit_log.write_text(
            json.dumps(
                {
                    "created_at": "2026-06-24T09:00:00+08:00",
                    "provider": "openai-compatible",
                    "model": "embedding-v4",
                    "operation": "embeddings",
                    "status": "succeeded",
                    "total_tokens": 9,
                    "workspace": backend["workspace"],
                }
            )
            + "\n",
            encoding="utf-8",
        )

        response = self.client.get(
            "/v1/model-usage/events",
            params={"knowledge_base_id": "kb-a", "date": "2026-06-24"},
        )

        self.assertEqual(response.status_code, 200)
        event = response.json()[0]
        self.assertIsNone(event["document_id"])
        self.assertIsNone(event["task_id"])
        self.assertIsNone(event["correlation_id"])
        self.assertEqual(event["attribution_method"], "unobservable")

    def test_model_usage_audit_log_is_attributed_when_event_is_inside_completed_index_task_window(self):
        audit_log = Path(self.temp_dir.name) / "model_usage.jsonl"

        def settings_override():
            return Settings(
                product_db_path=str(self.db_path),
                model_usage_log_path=str(audit_log),
            )

        app.dependency_overrides[get_settings] = settings_override
        store = ProductStore(self.db_path)
        backend = store.ensure_lightrag_backend("kb-a", "http://127.0.0.1:9621", 9630)
        store.record_document("kb-a", "doc-index", "indexed.pdf", "indexed.pdf", "indexing")
        task = store.record_task(
            "task-index",
            "kb-a",
            "doc-index",
            "running",
            "index_processing",
            task_type="index",
        )
        store.update_task_status("task-index", "succeeded", stage="index_completed")
        audit_log.write_text(
            json.dumps(
                {
                    "created_at": task["created_at"],
                    "provider": "openai-compatible",
                    "model": "embedding-v4",
                    "operation": "embeddings",
                    "status": "succeeded",
                    "prompt_tokens": 9,
                    "completion_tokens": 0,
                    "total_tokens": 9,
                    "cache_hit": False,
                    "workspace": backend["workspace"],
                },
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )

        response = self.client.get(
            "/v1/model-usage/events",
            params={"knowledge_base_id": "kb-a", "date": task["created_at"][:10]},
        )

        self.assertEqual(response.status_code, 200)
        events = response.json()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["document_id"], "doc-index")
        self.assertEqual(events[0]["raw_json"]["attribution_task_id"], "task-index")

    def test_model_usage_audit_log_is_imported_once_and_survives_log_rotation(self):
        audit_log = Path(self.temp_dir.name) / "model_usage.jsonl"

        def settings_override():
            return Settings(
                product_db_path=str(self.db_path),
                model_usage_log_path=str(audit_log),
            )

        app.dependency_overrides[get_settings] = settings_override
        store = ProductStore(self.db_path)
        backend = store.ensure_lightrag_backend("kb-a", "http://127.0.0.1:9621", 9630)
        audit_log.write_text(
            "\n".join(
                [
                    json.dumps(
                        {
                            "created_at": "2026-06-24T09:00:00+08:00",
                            "provider": "openai-compatible",
                            "model": "embedding-v4",
                            "operation": "embeddings",
                            "status": "succeeded",
                            "prompt_tokens": 9,
                            "completion_tokens": 0,
                            "total_tokens": 9,
                            "cache_hit": False,
                            "workspace": backend["workspace"],
                        },
                        ensure_ascii=False,
                    ),
                    json.dumps(
                        {
                            "created_at": "2026-06-24T09:00:00+08:00",
                            "provider": "openai-compatible",
                            "model": "embedding-v4",
                            "operation": "embeddings",
                            "status": "succeeded",
                            "prompt_tokens": 9,
                            "completion_tokens": 0,
                            "total_tokens": 9,
                            "cache_hit": False,
                            "workspace": backend["workspace"],
                        },
                        ensure_ascii=False,
                    ),
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        first = self.client.get(
            "/v1/model-usage/summary",
            params={"knowledge_base_id": "kb-a", "date": "2026-06-24"},
        )
        second = self.client.get(
            "/v1/model-usage/summary",
            params={"knowledge_base_id": "kb-a", "date": "2026-06-24"},
        )
        audit_log.unlink()
        after_rotation = self.client.get(
            "/v1/model-usage/events",
            params={"knowledge_base_id": "kb-a", "date": "2026-06-24", "operation": "embeddings"},
        )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(after_rotation.status_code, 200)
        self.assertEqual(first.json()["total_calls"], 1)
        self.assertEqual(second.json()["total_calls"], 1)
        events = after_rotation.json()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["operation"], "embeddings")
        self.assertEqual(events[0]["total_tokens"], 9)
        self.assertEqual(events[0]["knowledge_base_id"], "kb-a")
        self.assertTrue(events[0]["source_event_id"].startswith("audit:"))

    def test_query_records_query_and_citation(self):
        response = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "question", "mode": "hybrid", "top_k": 5},
        )
        queries = self.client.get("/v1/knowledge-bases/kb-a/queries")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(queries.status_code, 200)
        self.assertEqual(queries.json()[0]["answer"], "generated answer [E1]")
        self.assertEqual(queries.json()[0]["citation_count"], 1)


if __name__ == "__main__":
    unittest.main()
