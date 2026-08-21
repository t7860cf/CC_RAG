import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class ApiRequirementsTest(unittest.TestCase):
    def test_rag_anything_parse_dependencies_are_declared(self):
        requirements = (ROOT / "apps" / "api" / "requirements.txt").read_text(encoding="utf-8")

        for dependency in ("numpy", "huggingface_hub", "mineru[core]", "tqdm"):
            self.assertIn(dependency, requirements)

    def test_api_readme_documents_lightrag_native_aliyun_rerank(self):
        readme = (ROOT / "apps" / "api" / "README.md").read_text(encoding="utf-8")

        self.assertIn('$env:RERANK_BINDING = "aliyun"', readme)
        self.assertIn(
            "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank",
            readme,
        )
        self.assertNotIn("RERANK_BINDING = \"openai-compatible\"", readme)


if __name__ == "__main__":
    unittest.main()
