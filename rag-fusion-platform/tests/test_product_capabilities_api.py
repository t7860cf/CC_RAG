import sys
import json
import os
import tempfile
import unittest
import asyncio
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient


API_DIR = Path(__file__).resolve().parents[1] / "apps" / "api"
sys.path.insert(0, str(API_DIR))

from rag_fusion_api.config import Settings
from rag_fusion_api.ingestion import normalize_content_list
from rag_fusion_api.main import app, get_raganything_parser, get_settings
from rag_fusion_api.raganything_client import RagAnythingDocumentParser


class FakeRagAnythingParser:
    async def parse_file(self, **kwargs):
        return {
            "doc_id": "raganything-doc-1",
            "content_list": [
                {"type": "text", "text": "alpha paragraph", "page_idx": 0},
                {"type": "table", "table_body": "| A | B |", "page_idx": 1},
                {"type": "image", "img_caption": ["chart caption"], "page_idx": 2},
            ],
            "enhanced_markdown": "alpha paragraph\n\n| A | B |",
            "raw": {"parser": kwargs["parser"], "parse_method": kwargs["parse_method"]},
        }


class MissingDependencyParser:
    async def parse_file(self, **kwargs):
        raise RuntimeError("RAG-Anything dependency missing: numpy")


class ProductCapabilitiesApiTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.raganything_root = Path(self.temp_dir.name) / "RAG-Anything"
        (self.raganything_root / "raganything").mkdir(parents=True)
        (self.raganything_root / "raganything" / "__init__.py").write_text(
            "__version__ = 'test'\n",
            encoding="utf-8",
        )
        (self.raganything_root / "examples").mkdir()
        (self.raganything_root / "examples" / "raganything_example.py").write_text(
            "print('example')\n",
            encoding="utf-8",
        )

        def settings_override():
            return Settings(rag_anything_root=str(self.raganything_root))

        app.dependency_overrides[get_settings] = settings_override
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        self.temp_dir.cleanup()

    def test_normalize_content_list_parses_html_table_rows(self):
        _blocks, assets, _chunks = normalize_content_list(
            [
                {
                    "type": "table",
                    "table_body": (
                        "<table><tr><td>Outcome</td><td>Combination</td><td>Control</td></tr>"
                        "<tr><td>CST change</td><td>-110</td><td>-62</td></tr></table>"
                    ),
                    "page_idx": 0,
                }
            ]
        )

        self.assertEqual(assets[0]["table"]["rows"][0][0]["text"], "Outcome")
        self.assertEqual(assets[0]["table"]["rows"][0][1]["text"], "Combination")
        self.assertEqual(assets[0]["table"]["rows"][1][0]["text"], "CST change")
        self.assertEqual(assets[0]["table"]["rows"][1][2]["text"], "-62")

    def test_normalize_content_list_preserves_mineru_chart_as_image_asset(self):
        blocks, assets, chunks = normalize_content_list(
            [
                {
                    "type": "chart",
                    "img_path": "images/figure-2.jpg",
                    "chart_caption": ["Figure 2. Mean change across 24 weeks"],
                    "chart_footnote": ["Error bars indicate 95% CIs."],
                    "page_idx": 6,
                    "bbox": [125, 116, 691, 363],
                }
            ]
        )

        self.assertEqual(assets[0]["id"], "asset-chart-1")
        self.assertEqual(assets[0]["asset_type"], "image")
        self.assertEqual(assets[0]["caption"], "Figure 2. Mean change across 24 weeks")
        self.assertEqual(assets[0]["page_idx"], 6)
        self.assertEqual(blocks[0]["asset_id"], "asset-chart-1")
        self.assertEqual(chunks[0]["source_type"], "chart")

    def test_capabilities_returns_product_lightrag_and_rag_anything_status(self):
        response = self.client.get("/v1/capabilities")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["product_api"]["status"], "available")
        self.assertIn("version", body["product_api"])
        self.assertEqual(body["lightrag"]["status"], "configured")
        self.assertIn("base_url", body["lightrag"])
        self.assertIn("pipeline_status_endpoint", body["lightrag"]["checks"])
        self.assertEqual(body["rag_anything"]["status"], "available")
        self.assertTrue(body["rag_anything"]["checks"]["root_exists"])
        self.assertTrue(body["rag_anything"]["checks"]["package_exists"])
        self.assertTrue(body["rag_anything"]["checks"]["example_entry_exists"])
        self.assertEqual(body["rag_anything"]["root"], str(self.raganything_root))

    def test_parse_endpoint_returns_content_list_summary_and_records_document(self):
        app.dependency_overrides[get_raganything_parser] = lambda: FakeRagAnythingParser()

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/documents/parse",
            files={"file": ("demo.pdf", b"%PDF-1.4 fake", "application/pdf")},
            data={"parser": "mineru", "parse_method": "auto"},
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "parsed")
        self.assertEqual(body["document_id"], "kb-a/demo.pdf")
        self.assertEqual(body["content_block_count"], 3)
        self.assertEqual(body["content_type_counts"]["text"], 1)
        self.assertEqual(body["content_type_counts"]["table"], 1)
        self.assertEqual(body["content_type_counts"]["image"], 1)
        self.assertEqual(body["preview_blocks"][0]["text"], "alpha paragraph")

        detail = self.client.get("/v1/knowledge-bases/kb-a/documents/kb-a/demo.pdf")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["status"], "parsed")

    def test_parse_endpoint_records_dependency_failure_as_failed_task(self):
        app.dependency_overrides[get_raganything_parser] = lambda: MissingDependencyParser()

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/documents/parse",
            files={"file": ("demo.pdf", b"%PDF-1.4 fake", "application/pdf")},
            data={"parser": "mineru", "parse_method": "auto"},
        )

        self.assertEqual(response.status_code, 502)
        self.assertIn("dependency missing", response.json()["detail"].lower())

        documents = self.client.get("/v1/knowledge-bases/kb-a/documents")
        self.assertEqual(documents.status_code, 200)
        self.assertEqual(documents.json()[0]["status"], "failed")
        self.assertIn("numpy", documents.json()[0]["last_error"])

    def test_raganything_parser_adds_venv_scripts_to_subprocess_path(self):
        parser = RagAnythingDocumentParser(Settings(rag_anything_root=str(self.raganything_root)))
        scripts_dir = str(Path(sys.executable).resolve().parent)

        parser._add_upstream_paths()

        self.assertIn(scripts_dir, parser._subprocess_path_entries())

    def test_raganything_parser_recovers_written_content_list_after_parse_error(self):
        (self.raganything_root / "raganything" / "__init__.py").write_text(
            "\n".join(
                [
                    "import json",
                    "from pathlib import Path",
                    "class RAGAnythingConfig:",
                    "    def __init__(self, **kwargs):",
                    "        self.__dict__.update(kwargs)",
                    "class RAGAnything:",
                    "    def __init__(self, config):",
                    "        self.config = config",
                    "    async def parse_document(self, file_path, output_dir, parse_method, display_stats, **kwargs):",
                    "        out = Path(output_dir) / 'input_hash' / parse_method",
                    "        out.mkdir(parents=True, exist_ok=True)",
                    "        (out / 'input_hash_content_list.json').write_text(json.dumps([{'type': 'text', 'text': 'recovered'}]), encoding='utf-8')",
                    "        raise RuntimeError('image copy failed')",
                    "    async def finalize_storages(self):",
                    "        pass",
                ]
            ),
            encoding="utf-8",
        )
        sys.modules.pop("raganything", None)
        settings = Settings(rag_anything_root=str(self.raganything_root))
        parser = RagAnythingDocumentParser(settings)
        input_file = Path(self.temp_dir.name) / "demo.pdf"
        input_file.write_bytes(b"%PDF-1.4")

        result = asyncio.run(
            parser.parse_file(
                file_path=input_file,
                output_dir=Path(self.temp_dir.name) / "parsed",
                parser="mineru",
                parse_method="auto",
            )
        )

        self.assertEqual(result["content_list"], [{"type": "text", "text": "recovered"}])
        self.assertTrue(result["raw"]["recovered_from_output_dir"])
        self.assertIn("image copy failed", result["raw"]["parse_error"])

    def test_raganything_parser_sets_local_model_environment(self):
        settings = Settings(
            rag_anything_root=str(self.raganything_root),
            offline_assets_root="D:/RAG_OFFLINE_ASSETS",
            mineru_model_dir="D:/RAG_OFFLINE_ASSETS/models/mineru/MinerU2.5-Pro-2605-1.2B",
            docling_artifacts_path="D:/RAG_OFFLINE_ASSETS/models/docling/docling-models",
            paddleocr_model_dir="D:/RAG_OFFLINE_ASSETS/models/paddleocr",
            libreoffice_installer_path="D:/RAG_OFFLINE_ASSETS/installers/LibreOffice/LibreOffice_26.2.4_Win_x86-64.msi",
            modelscope_cache_dir="D:/RAG_OFFLINE_ASSETS/.cache/modelscope",
            mineru_pipeline_model_dir="D:/RAG_OFFLINE_ASSETS/.cache/modelscope/models/OpenDataLab/PDF-Extract-Kit-1___0",
            hf_home="D:/RAG_OFFLINE_ASSETS/.cache/huggingface",
            mineru_model_source="local",
            mineru_tools_config_json=str(Path(self.temp_dir.name) / "mineru.json"),
            mineru_backend="pipeline",
            fast_langdetect_model_path="D:/RAG_OFFLINE_ASSETS/models/fast_langdetect/lid.176.ftz",
        )
        parser = RagAnythingDocumentParser(settings)
        keys = set(parser._model_environment())
        original_env = {key: os.environ.get(key) for key in keys}

        try:
            for key in keys:
                os.environ.pop(key, None)
            parser._add_upstream_paths()

            self.assertEqual(os.environ["MINERU_MODEL_DIR"], settings.mineru_model_dir)
            self.assertEqual(os.environ["DOCLING_ARTIFACTS_PATH"], settings.docling_artifacts_path)
            self.assertEqual(os.environ["PADDLEOCR_MODEL_DIR"], settings.paddleocr_model_dir)
            self.assertEqual(os.environ["MODELSCOPE_CACHE"], settings.modelscope_cache_dir)
            self.assertEqual(os.environ["MINERU_PIPELINE_MODEL_DIR"], settings.mineru_pipeline_model_dir)
            self.assertEqual(os.environ["HF_HOME"], settings.hf_home)
            self.assertEqual(os.environ["MINERU_MODEL_SOURCE"], "local")
            self.assertEqual(os.environ["MINERU_TOOLS_CONFIG_JSON"], settings.mineru_tools_config_json)
            self.assertEqual(os.environ["MINERU_BACKEND"], "pipeline")
            self.assertEqual(os.environ["FTLANG_SMALL_MODEL"], settings.fast_langdetect_model_path)
            mineru_config = json.loads(Path(settings.mineru_tools_config_json).read_text(encoding="utf-8"))
            self.assertEqual(mineru_config["model-source"], "local")
            self.assertEqual(mineru_config["models-dir"]["vlm"], settings.mineru_model_dir)
            self.assertEqual(mineru_config["models-dir"]["pipeline"], settings.mineru_pipeline_model_dir)
        finally:
            for key, value in original_env.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def test_raganything_parser_passes_docling_artifacts_path(self):
        settings = Settings(
            rag_anything_root=str(self.raganything_root),
            docling_artifacts_path="D:/RAG_OFFLINE_ASSETS/models/docling/docling-models",
            raganything_parse_timeout_seconds=1800,
        )
        parser = RagAnythingDocumentParser(settings)

        self.assertEqual(
            parser._parser_kwargs("docling"),
            {"artifacts_path": settings.docling_artifacts_path},
        )
        self.assertEqual(
            parser._parser_kwargs("mineru"),
            {"backend": "pipeline", "timeout": 1800},
        )

    def test_raganything_parser_patches_fast_langdetect_model_path(self):
        try:
            from fast_langdetect.ft_detect import infer
        except ModuleNotFoundError:
            self.skipTest("fast_langdetect is not installed")

        original_path = infer.LOCAL_SMALL_MODEL_PATH
        settings = Settings(
            rag_anything_root=str(self.raganything_root),
            fast_langdetect_model_path="D:/RAG_OFFLINE_ASSETS/models/fast_langdetect/lid.176.ftz",
        )
        parser = RagAnythingDocumentParser(settings)

        try:
            parser._patch_fast_langdetect_model_path()
            self.assertEqual(
                infer.LOCAL_SMALL_MODEL_PATH,
                Path(settings.fast_langdetect_model_path),
            )
        finally:
            infer.LOCAL_SMALL_MODEL_PATH = original_path

    def test_raganything_parser_preserves_existing_mineru_pipeline_config(self):
        config_path = Path(self.temp_dir.name) / "mineru.json"
        config_path.write_text(
            json.dumps(
                {
                    "config_version": "1.3.2",
                    "model-source": "modelscope",
                    "models-dir": {"pipeline": "D:/pipeline-models"},
                }
            ),
            encoding="utf-8",
        )
        settings = Settings(
            rag_anything_root=str(self.raganything_root),
            mineru_model_dir="D:/RAG_OFFLINE_ASSETS/models/mineru/MinerU2.5-Pro-2605-1.2B",
            mineru_tools_config_json=str(config_path),
        )
        parser = RagAnythingDocumentParser(settings)

        parser._ensure_mineru_tools_config()

        mineru_config = json.loads(config_path.read_text(encoding="utf-8"))
        self.assertEqual(mineru_config["model-source"], "local")
        self.assertEqual(mineru_config["models-dir"]["pipeline"], "D:/pipeline-models")
        self.assertEqual(mineru_config["models-dir"]["vlm"], settings.mineru_model_dir)

    def test_raganything_parser_fails_office_documents_early_when_soffice_is_missing(self):
        settings = Settings(
            rag_anything_root=str(self.raganything_root),
            offline_assets_root=str(Path(self.temp_dir.name) / "empty-offline-assets"),
        )
        parser = RagAnythingDocumentParser(settings)
        input_file = Path(self.temp_dir.name) / "demo.docx"
        input_file.write_bytes(b"fake docx")

        with mock.patch("shutil.which", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "LibreOffice.*soffice"):
                asyncio.run(
                    parser.parse_file(
                        file_path=input_file,
                        output_dir=Path(self.temp_dir.name) / "parsed-docx",
                        parser="mineru",
                        parse_method="auto",
                    )
                )

    def test_raganything_parser_discovers_extracted_libreoffice_from_offline_assets(self):
        offline_assets_root = Path(self.temp_dir.name) / "offline-assets"
        libreoffice_program = offline_assets_root / "tools" / "LibreOffice_26.2.4" / "program"
        libreoffice_program.mkdir(parents=True)
        soffice = libreoffice_program / "soffice.exe"
        soffice.write_bytes(b"fake exe")
        settings = Settings(
            rag_anything_root=str(self.raganything_root),
            offline_assets_root=str(offline_assets_root),
        )
        parser = RagAnythingDocumentParser(settings)

        self.assertIn(str(libreoffice_program), parser._subprocess_path_entries())
        with mock.patch("shutil.which", return_value=None):
            self.assertEqual(parser._soffice_executable(), str(soffice))


if __name__ == "__main__":
    unittest.main()
