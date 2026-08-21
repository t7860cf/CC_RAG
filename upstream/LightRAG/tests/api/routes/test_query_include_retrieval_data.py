import sys
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

_original_argv = sys.argv[:]
sys.argv = [sys.argv[0]]
from lightrag.api.routers.query_routes import create_query_routes
sys.argv = _original_argv


class FakeRag:
    def __init__(self):
        self.calls = []

    async def aquery_llm(self, query, param):
        self.calls.append((query, param))
        return {
            "llm_response": {"content": "generated answer"},
            "data": {
                "chunks": [
                    {
                        "reference_id": "1",
                        "chunk_id": "chunk-1",
                        "file_path": "kb/demo.txt",
                        "content": "demo content",
                    },
                    {
                        "reference_id": "1",
                        "chunk_id": "chunk-2",
                        "file_path": "kb/demo.txt",
                        "content": "second demo content",
                    },
                ],
                "references": [
                    {
                        "reference_id": "1",
                        "file_path": "kb/demo.txt",
                    }
                ],
                "evidence_bindings": [
                    {
                        "evidence_id": "E2",
                        "chunk_id": "chunk-2",
                        "reference_id": "1",
                        "file_path": "kb/demo.txt",
                    }
                ],
            },
            "metadata": {
                "evidence_binding": {
                    "version": "chunk-bindings-v18",
                    "status": "valid",
                    "invalid_evidence_ids": [],
                    "uncited_segments": [],
                    "fact_validation_errors": [],
                    "retry_count": 1,
                    "initial_status": "invalid",
                    "initial_fact_validation_errors": [
                        {
                            "type": "unsupported_technical_term",
                            "value": "CRT",
                            "evidence_ids": ["E2"],
                        }
                    ],
                    "initial_invalid_evidence_ids": [],
                    "initial_uncited_segments": ["Uncited heading"],
                    "correction_status": "valid",
                    "correction_fact_validation_errors": [],
                    "correction_invalid_evidence_ids": [],
                    "correction_uncited_segments": [],
                    "document_coverage": {
                        "requested": ["kb/demo.txt", "kb/other.txt"],
                        "matched": ["kb/demo.txt"],
                        "missing": ["kb/other.txt"],
                        "status": "incomplete",
                    },
                }
            },
        }


def _client(fake_rag):
    app = FastAPI()
    app.include_router(create_query_routes(fake_rag))
    return TestClient(app)


class QueryIncludeRetrievalDataTest(unittest.TestCase):
    def test_query_can_return_same_round_retrieval_data_without_query_param_leak(self):
        fake_rag = FakeRag()
        client = _client(fake_rag)

        response = client.post(
            "/query",
            json={
                "query": "what is demo",
                "mode": "mix",
                "include_references": True,
                "include_retrieval_data": True,
            },
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["response"], "generated answer")
        self.assertEqual(body["data"]["chunks"][0]["chunk_id"], "chunk-1")
        self.assertEqual(len(fake_rag.calls), 1)
        self.assertFalse(hasattr(fake_rag.calls[0][1], "include_retrieval_data"))

    def test_query_omits_retrieval_data_by_default(self):
        fake_rag = FakeRag()
        client = _client(fake_rag)

        response = client.post(
            "/query",
            json={
                "query": "what is demo",
                "mode": "mix",
                "include_references": True,
            },
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertIsNone(response.json().get("data"))
        self.assertEqual(fake_rag.calls[0][1].citation_mode, "file_references")

    def test_query_returns_validated_chunk_bindings_from_same_execution(self):
        fake_rag = FakeRag()
        client = _client(fake_rag)

        response = client.post(
            "/query",
            json={
                "query": "what is the second demo",
                "mode": "mix",
                "include_retrieval_data": True,
                "citation_mode": "chunk_bindings",
            },
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(fake_rag.calls[0][1].citation_mode, "chunk_bindings")
        self.assertEqual(body["evidence_binding_status"], "valid")
        self.assertEqual(body["evidence_binding_version"], "chunk-bindings-v18")
        self.assertEqual(body["invalid_evidence_ids"], [])
        self.assertEqual(body["uncited_segments"], [])
        self.assertEqual(body["fact_validation_errors"], [])
        self.assertEqual(body["evidence_binding_retry_count"], 1)
        self.assertEqual(body["evidence_binding_initial_status"], "invalid")
        self.assertEqual(
            body["initial_fact_validation_errors"][0]["value"],
            "CRT",
        )
        self.assertEqual(body["evidence_binding_correction_status"], "valid")
        self.assertEqual(body["correction_fact_validation_errors"], [])
        self.assertEqual(body["initial_uncited_segments"], ["Uncited heading"])
        self.assertEqual(body["correction_uncited_segments"], [])
        self.assertEqual(
            body["document_coverage"],
            {
                "requested": ["kb/demo.txt", "kb/other.txt"],
                "matched": ["kb/demo.txt"],
                "missing": ["kb/other.txt"],
                "status": "incomplete",
            },
        )
        self.assertEqual(
            body["evidence_bindings"],
            [
                {
                    "evidence_id": "E2",
                    "chunk_id": "chunk-2",
                    "reference_id": "1",
                    "file_path": "kb/demo.txt",
                }
            ],
        )

    def test_stream_rejects_chunk_binding_mode(self):
        fake_rag = FakeRag()
        client = _client(fake_rag)

        response = client.post(
            "/query/stream",
            json={
                "query": "stream the second demo",
                "citation_mode": "chunk_bindings",
            },
        )

        self.assertEqual(response.status_code, 400, response.text)
        self.assertEqual(fake_rag.calls, [])


if __name__ == "__main__":
    unittest.main()
