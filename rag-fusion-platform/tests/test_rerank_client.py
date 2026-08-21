import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


API_DIR = Path(__file__).resolve().parents[1] / "apps" / "api"
sys.path.insert(0, str(API_DIR))

from rag_fusion_api.config import Settings
from rag_fusion_api.rerank_client import RerankHttpClient


class FakeResponse:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self):
        return json.dumps(
            {"output": {"results": [{"index": 1, "relevance_score": 0.9}]}}
        ).encode("utf-8")


class RerankHttpClientTests(unittest.TestCase):
    def test_dashscope_rerank_endpoint_defaults_to_aliyun_text_rerank_path(self):
        settings = Settings(rerank_api_key="test-key")
        client = RerankHttpClient(settings)
        captured = {}

        def fake_urlopen(request, timeout):
            captured["url"] = request.full_url
            captured["timeout"] = timeout
            captured["body"] = json.loads(request.data.decode("utf-8"))
            return FakeResponse()

        with patch("rag_fusion_api.rerank_client.urlopen", fake_urlopen):
            results = client.rerank("question", ["doc a", "doc b"], top_n=1)

        self.assertEqual(
            captured["url"],
            "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank",
        )
        self.assertEqual(
            captured["body"],
            {
                "model": "qwen3-rerank",
                "input": {"query": "question", "documents": ["doc a", "doc b"]},
                "parameters": {"top_n": 1},
            },
        )
        self.assertEqual(results, [(1, 0.9)])


if __name__ == "__main__":
    unittest.main()
