import json
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient


API_DIR = Path(__file__).resolve().parents[1] / "apps" / "api"
sys.path.insert(0, str(API_DIR))

from rag_fusion_api.config import Settings
from rag_fusion_api.main import app, get_raganything_parser, get_settings
from rag_fusion_api.sidecar_poc import _prepare_raw_bundle, build_sidecar_from_content_list


class FakeRagAnythingParser:
    async def parse_file(self, **kwargs):
        return {
            "doc_id": "raganything-doc-1",
            "content_list": [
                {"type": "text", "text": "工作经历", "text_level": 1, "page_idx": 0},
                {
                    "type": "text",
                    "text": "2023.02-2024.01 / 零信任-环境感知项目集",
                    "page_idx": 1,
                },
                {
                    "type": "text",
                    "text": "项目内容：面向金融、公安等客户交付零信任环境感知项目。",
                    "page_idx": 1,
                },
            ],
            "raw": {
                "parser": kwargs["parser"],
                "parse_method": kwargs["parse_method"],
                "output_dir": str(kwargs["output_dir"]),
            },
        }


class SidecarPocTest(unittest.TestCase):
    def test_raw_bundle_flattens_content_list_v2_image_fields_for_lightrag(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source_dir = root / "source"
            images_dir = source_dir / "images"
            images_dir.mkdir(parents=True)
            (images_dir / "flow.jpg").write_bytes(b"image-bytes")
            content_list_v2 = [
                [
                    {
                        "type": "image",
                        "content": {
                            "image_source": {"path": "images/flow.jpg"},
                            "image_caption": [
                                {"type": "text", "content": "Source verification flow"}
                            ],
                            "image_footnote": [],
                        },
                        "bbox": [10, 20, 300, 200],
                    }
                ]
            ]
            (source_dir / "input_content_list_v2.json").write_text(
                json.dumps(content_list_v2, ensure_ascii=False),
                encoding="utf-8",
            )
            raw_dir = root / "raw"

            _prepare_raw_bundle(raw_dir, [], source_dir)

            staged = json.loads((raw_dir / "content_list_v2.json").read_text(encoding="utf-8"))
            image = staged[0][0]
            self.assertEqual(image["img_path"], "images/flow.jpg")
            self.assertEqual(image["image_caption"], ["Source verification flow"])
            self.assertEqual(image["caption"], "Source verification flow")
            self.assertTrue((raw_dir / "images" / "flow.jpg").is_file())

    def test_content_list_generates_sidecar_blocks_without_reordering_resume_section(self):
        content_list = [
            {
                "type": "text",
                "text": "工作经历",
                "text_level": 1,
                "page_idx": 0,
            },
            {
                "type": "text",
                "text": "2023.02-2024.01 / 零信任-环境感知项目集",
                "page_idx": 1,
            },
            {
                "type": "text",
                "text": "项目内容：面向金融、公安等客户交付零信任环境感知项目。",
                "page_idx": 1,
            },
            {
                "type": "table",
                "table_body": "<table><tr><td>阶段</td><td>成果</td></tr></table>",
                "page_idx": 1,
            },
        ]

        with tempfile.TemporaryDirectory() as temp_dir:
            settings = Settings(lightrag_server_root=str(Path(__file__).resolve().parents[1].parent / "upstream" / "LightRAG"))
            result = build_sidecar_from_content_list(
                content_list=content_list,
                document_name="resume.pdf",
                runtime_dir=Path(temp_dir),
                settings=settings,
            )
            blocks_path = Path(result["sidecar"]["blocks_path"])
            self.assertTrue(blocks_path.is_file())
            first_line = blocks_path.read_text(encoding="utf-8").splitlines()[0]

        merged_content = result["sidecar"]["content"]
        self.assertIn("2023.02-2024.01 / 零信任-环境感知项目集", merged_content)
        self.assertLess(
            merged_content.index("2023.02-2024.01 / 零信任-环境感知项目集"),
            merged_content.index("项目内容：面向金融、公安等客户交付零信任环境感知项目。"),
        )
        self.assertEqual(result["content_list_count"], 4)
        self.assertEqual(result["content_type_counts"]["text"], 3)
        self.assertEqual(result["content_type_counts"]["table"], 1)
        self.assertGreaterEqual(result["sidecar"]["block_count"], 1)
        self.assertTrue(result["sidecar"]["blocks"])
        self.assertTrue(result["checks"]["content_matches_blocks_join"])
        self.assertTrue(result["checks"]["chunks_have_blockids"])
        self.assertEqual(json.loads(first_line)["format"], "lightrag")


class SidecarPocApiTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        project_root = Path(__file__).resolve().parents[1]
        settings = Settings(
            product_db_path=str(Path(self.temp_dir.name) / "rag_fusion.sqlite3"),
            lightrag_server_root=str(project_root.parent / "upstream" / "LightRAG"),
        )
        app.dependency_overrides[get_settings] = lambda: settings
        app.dependency_overrides[get_raganything_parser] = lambda: FakeRagAnythingParser()
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        self.temp_dir.cleanup()

    def test_poc_endpoint_runs_parser_and_returns_sidecar_preview(self):
        response = self.client.post(
            "/v1/poc/content-list-sidecar",
            files={"file": ("resume.pdf", b"%PDF-1.4 fake", "application/pdf")},
            data={"parser": "mineru", "parse_method": "auto"},
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["document_name"], "resume.pdf")
        self.assertEqual(body["parser"], "mineru")
        self.assertEqual(body["parse_method"], "auto")
        self.assertEqual(body["content_list_count"], 3)
        self.assertGreaterEqual(body["sidecar"]["block_count"], 1)
        self.assertIn("2023.02-2024.01 / 零信任-环境感知项目集", body["sidecar"]["content"])
        self.assertTrue(body["semantic_chunks"])
        self.assertTrue(body["checks"]["content_matches_blocks_join"])


if __name__ == "__main__":
    unittest.main()
