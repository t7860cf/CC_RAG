import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

import fitz
from fastapi.testclient import TestClient


API_DIR = Path(__file__).resolve().parents[1] / "apps" / "api"
sys.path.insert(0, str(API_DIR))

from rag_fusion_api.config import Settings
from rag_fusion_api.ingestion import content_hash, profile_file, profile_upload_basic, recommend_ingestion
from rag_fusion_api.main import (
    app,
    get_lightrag_client,
    get_raganything_parser,
    get_settings,
)
from rag_fusion_api.store import ProductStore


PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x04\x00\x00\x00\xb5\x1c\x0c\x02\x00\x00\x00\x0bIDATx\xdac\xfc"
    b"\xff\x1f\x00\x03\x03\x02\x00\xef\xbf\xa7\xdb\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _write_text_pdf(path: Path):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text(
        (72, 72),
        "Clinical trial evidence table\n"
        "Treatment    Outcome    Risk\n"
        "Drug A       Better     0.32\n"
        "Drug B       Worse      0.61\n"
        "Equation: E = mc^2 and \\frac{a}{b}",
    )
    page.insert_image(fitz.Rect(72, 180, 120, 228), stream=PNG_1X1)
    doc.new_page().insert_text((72, 72), "Follow-up page with English text.")
    doc.save(path)
    doc.close()


def _write_image_only_pdf(path: Path):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_image(fitz.Rect(72, 72, 400, 500), stream=PNG_1X1)
    doc.save(path)
    doc.close()


def _write_mostly_image_pdf(path: Path):
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "Long text layer page. " * 80)
    for _ in range(2):
        page = doc.new_page()
        page.insert_image(fitz.Rect(72, 72, 400, 500), stream=PNG_1X1)
    doc.save(path)
    doc.close()


class FakeParser:
    def __init__(self, fail: bool = False):
        self.calls = []
        self.fail = fail
        self.content_list = None
        self.write_prefixed_raw_outputs = False

    async def parse_file(self, file_path, output_dir, parser, parse_method):
        self.calls.append(
            {
                "file_path": str(file_path),
                "output_dir": str(output_dir),
                "parser": parser,
                "parse_method": parse_method,
            }
        )
        if self.fail:
            raise RuntimeError("parser exploded")
        if self.content_list is not None:
            content_list = self.content_list
        else:
            content_list = [
                {
                    "type": "text",
                    "text": "Alpha paragraph",
                    "page_idx": 0,
                    "bbox": [10, 20, 100, 40],
                },
                {
                    "type": "table",
                    "table_body": "| A | B |",
                    "page_idx": 0,
                    "bbox": [10, 50, 100, 90],
                },
                {
                    "type": "image",
                    "img_caption": ["Figure 1"],
                    "page_idx": 0,
                    "bbox": [10, 100, 100, 160],
                },
            ]
        if self.write_prefixed_raw_outputs:
            raw_dir = Path(output_dir) / "input_abc" / "auto"
            raw_dir.mkdir(parents=True, exist_ok=True)
            (raw_dir / "input_abc.md").write_text("# Alpha\n\nBody", encoding="utf-8")
            (raw_dir / "input_abc_middle.json").write_text('{"pdf_info":[]}', encoding="utf-8")
            (raw_dir / "input_abc_layout.pdf").write_bytes(b"%PDF-1.4 layout")
            (raw_dir / "input_abc_content_list.json").write_text(
                json.dumps(content_list),
                encoding="utf-8",
            )
            (raw_dir / "input_abc_content_list_v2.json").write_text("[]", encoding="utf-8")
        return {
            "doc_id": "rag-doc-1",
            "content_list": content_list,
            "raw": {
                "output_dir": str(output_dir),
                "parser_kwargs": {"backend": "pipeline"},
            },
        }


class FakeLightRagClient:
    def __init__(self):
        self.insert_calls = []
        self.upload_calls = []
        self.query_citation = None
        self.fail_insert = False
        self.insert_error_message = "LightRAG HTTP 500: quota exceeded"
        self.upload_error_messages = []
        self.documents = []
        self.delete_calls = []
        self.delete_status = "deletion_started"
        self.pipeline_busy = False
        self.track_status = "processing"
        self.track_chunks_count = 0
        self.analyze_images = False
        self.reprocess_calls = 0

    def insert_texts(self, texts, file_sources):
        if self.fail_insert:
            from rag_fusion_api.lightrag_client import LightRagClientError

            raise LightRagClientError(self.insert_error_message)
        self.insert_calls.append({"texts": texts, "file_sources": file_sources})
        from rag_fusion_api.models import SubmitDocumentResult

        return SubmitDocumentResult(
            document_id=file_sources[0],
            task_id="track-1",
            raw={
                "track_id": "track-1",
                "usage": {
                    "prompt_tokens": 21,
                    "completion_tokens": 0,
                    "total_tokens": 21,
                    "cache_hit": False,
                },
                "model": "hunyuan-extract",
            },
        )

    def upload_file(self, filename, content, content_type, indexing_mode="full", parser=None):
        if self.upload_error_messages:
            from rag_fusion_api.lightrag_client import LightRagClientError

            raise LightRagClientError(self.upload_error_messages.pop(0))
        if self.fail_insert:
            from rag_fusion_api.lightrag_client import LightRagClientError

            raise LightRagClientError(self.insert_error_message)
        self.upload_calls.append(
            {
                "filename": filename,
                "content": content,
                "content_type": content_type,
                "indexing_mode": indexing_mode,
                "parser": parser,
            }
        )
        from rag_fusion_api.models import SubmitDocumentResult

        return SubmitDocumentResult(
            document_id=filename,
            task_id="track-1",
            raw={
                "track_id": "track-1",
                "usage": {
                    "prompt_tokens": 21,
                    "completion_tokens": 0,
                    "total_tokens": 21,
                    "cache_hit": False,
                },
                "model": "hunyuan-extract",
            },
        )

    def get_track_status(self, task_id):
        from rag_fusion_api.models import TrackStatus

        return TrackStatus(
            task_id=task_id,
            status=self.track_status,
            total_count=1,
            documents=[{"status": self.track_status, "chunks_count": self.track_chunks_count}],
            raw={
                "track_id": task_id,
                "documents": [{"status": self.track_status, "chunks_count": self.track_chunks_count}],
            },
        )

    def query_data(self, question, mode, top_k):
        from rag_fusion_api.models import QueryResponse

        citation = dict(self.query_citation) if self.query_citation else None
        if citation is not None:
            citation["evidence_id"] = "E1"
        return QueryResponse(
            answer="answer [E1]" if citation else "answer",
            citations=[citation] if citation else [],
            raw={
                "fake": True,
                "answer": {
                    "evidence_binding_version": "chunk-bindings-v18",
                    "evidence_binding_status": "valid" if citation else "unbound",
                    "invalid_evidence_ids": [],
                },
            },
        )

    def list_documents(self):
        return list(self.documents)

    def upload_filename(self, filename, indexing_mode="full", parser=None):
        if parser == "mineru" and indexing_mode == "full":
            stem, separator, suffix = filename.rpartition(".")
            options = "Pi!" if self.analyze_images else "P!"
            return f"{stem}.[mineru-{options}].{suffix}" if separator else f"{filename}.[mineru-{options}]"
        return filename

    def get_pipeline_status(self):
        from rag_fusion_api.models import PipelineStatus

        return PipelineStatus(
            busy=self.pipeline_busy,
            latest_message=None,
            docs=0,
            current_batch=0,
            total_batches=0,
            raw={"destructive_busy": False, "pending_enqueues": 0, "scanning": False},
        )

    def delete_document(self, doc_ids, *, delete_file=False, delete_llm_cache=False):
        self.delete_calls.append(
            {
                "doc_ids": list(doc_ids),
                "delete_file": delete_file,
                "delete_llm_cache": delete_llm_cache,
            }
        )
        return {"status": self.delete_status, "doc_id": ", ".join(doc_ids)}

    def get_document_status(self, doc_id):
        return next(
            (document for document in self.documents if str(document.get("id")) == doc_id),
            None,
        )

    def reprocess_abnormal_documents(self):
        self.reprocess_calls += 1
        return {"status": "reprocessing_started"}


class SingleDocumentIngestionApiTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "product.sqlite3"
        self.workspace_root = Path(self.temp_dir.name) / "lightrag-workspaces"
        self.fake_parser = FakeParser()
        self.fake_lightrag = FakeLightRagClient()

        def settings_override():
            return Settings(
                product_db_path=str(self.db_path),
                lightrag_workspace_runtime_root=str(self.workspace_root),
                model_usage_log_path=str(Path(self.temp_dir.name) / "model_usage.jsonl"),
            )

        app.dependency_overrides[get_settings] = settings_override
        app.dependency_overrides[get_raganything_parser] = lambda: self.fake_parser
        app.dependency_overrides[get_lightrag_client] = lambda: self.fake_lightrag
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        self.temp_dir.cleanup()

    def _upload_pdf(self, content=b"%PDF-1.4\nalpha\n", filename="demo.pdf"):
        return self.client.post(
            "/v1/knowledge-bases/kb-a/ingestion/uploads",
            files={"file": (filename, content, "application/pdf")},
        )

    def _upload_real_pdf(self):
        pdf_path = Path(self.temp_dir.name) / "real-upload.pdf"
        _write_text_pdf(pdf_path)
        return self.client.post(
            "/v1/knowledge-bases/kb-a/ingestion/uploads",
            files={"file": ("real-upload.pdf", pdf_path.read_bytes(), "application/pdf")},
        )

    def _upload_parse_preview(self):
        upload = self._upload_pdf()
        self.assertEqual(upload.status_code, 200)
        document_id = upload.json()["document_id"]
        preview = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/parse-preview"
        )
        self.assertEqual(preview.status_code, 200)
        return document_id, preview.json()

    def _write_lightrag_final_chunks(self, knowledge_base_id, document_id, count=5):
        store = ProductStore(self.db_path)
        backend = store.get_lightrag_backend(knowledge_base_id)
        document = store.get_document(knowledge_base_id, document_id)
        self.assertIsNotNone(backend)
        self.assertIsNotNone(document)
        workspace = backend["workspace"]
        storage_dir = self.workspace_root / workspace / "storage" / workspace
        storage_dir.mkdir(parents=True, exist_ok=True)
        chunk_ids = [f"chunk-{index}" for index in range(count)]
        (storage_dir / "kv_store_doc_status.json").write_text(
            json.dumps(
                {
                    "doc-final": {
                        "status": "processed",
                        "file_path": Path(document["source_file"]).name,
                        "chunks_count": count,
                        "chunks_list": chunk_ids,
                    }
                }
            ),
            encoding="utf-8",
        )
        (storage_dir / "kv_store_text_chunks.json").write_text(
            json.dumps(
                {
                    chunk_id: {
                        "content": f"Final chunk {index}",
                        "chunk_order_index": index,
                        "file_path": Path(document["source_file"]).name,
                    }
                    for index, chunk_id in enumerate(chunk_ids)
                }
            ),
            encoding="utf-8",
        )

    def test_upload_profiles_pdf_and_stores_internal_recommendation(self):
        response = self._upload_pdf()

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertFalse(body["duplicate"])
        self.assertEqual(body["profile"]["file_type"], "pdf")
        self.assertEqual(body["profile"]["profile_source"], "upload_basic")
        self.assertIsNone(body["profile"]["page_count"])
        self.assertEqual(body["profile"]["content_type_counts"], {})
        self.assertIsNone(body["recommendation"])
        stored_recommendation = ProductStore(self.db_path).get_document_recommendation("kb-a", body["document_id"])
        self.assertEqual(stored_recommendation["parser"], "mineru")
        self.assertEqual(stored_recommendation["parse_method"], "auto")
        self.assertEqual(stored_recommendation["source"]["parser"], "system_default")
        self.assertEqual(body["task"]["stage"], "profile")
        self.assertIn("elapsed_seconds", body["task"])
        self.assertIn("error", body["task"])
        self.assertEqual(body["task"]["user_stage"], "profile_ready")

    def test_ingestion_audit_events_share_one_persisted_correlation(self):
        document_id, _ = self._upload_parse_preview()

        response = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/confirm-index",
            json={"replace_existing": False},
        )

        self.assertEqual(response.status_code, 200)
        store = ProductStore(self.db_path)
        document = store.get_document("kb-a", document_id)
        events = store.list_model_usage(knowledge_base_id="kb-a", limit=100)
        correlated = [
            event
            for event in events
            if event.get("correlation_id") == document["correlation_id"]
        ]
        operations = {event["operation"] for event in correlated}
        self.assertTrue(document["correlation_id"])
        self.assertTrue(
            {
                "upload",
                "profile",
                "raganything_parse",
                "parse_preview",
                "confirm_index",
                "lightrag_index_submit",
                "index_entity_extraction",
                "index_relation_extraction",
                "index_summary_generation",
            }.issubset(operations)
        )
        self.assertTrue(all(event["document_id"] == document_id for event in correlated))
        index_task = next(task for task in store.list_tasks("kb-a") if task["task_type"] == "index")
        self.assertEqual(index_task["correlation_id"], document["correlation_id"])
        self.assertTrue(
            all(
                event["status"] == "not_invoked"
                for event in correlated
                if event["operation"].startswith("index_")
                and event["operation"] != "index_event"
            )
        )

    def test_upload_profile_returns_explanations_estimate_ranges_and_user_stage(self):
        response = self._upload_real_pdf()

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        profile = body["profile"]
        feature_names = {feature["name"] for feature in profile["features"]}

        self.assertFalse(body["duplicate"])
        self.assertEqual(body["user_stage"], "profile_ready")
        self.assertEqual(body["task"]["user_stage"], "profile_ready")
        self.assertEqual(profile["profile_source"], "upload_basic")
        self.assertIn("file_type", feature_names)
        self.assertIn("file_size_bytes", feature_names)
        self.assertIsNone(profile["estimated_parse_seconds_range"])
        self.assertIsNone(profile["estimated_index_seconds_range"])
        self.assertEqual(profile["estimate_basis"], [])
        self.assertIsNone(body["recommendation"])
        stored_recommendation = ProductStore(self.db_path).get_document_recommendation("kb-a", body["document_id"])
        self.assertTrue(
            any("system default" in reason.lower() for reason in stored_recommendation["reason"])
        )

    def test_upload_basic_profile_does_not_claim_pdf_layout_facts(self):
        pdf_path = Path(self.temp_dir.name) / "real-profile.pdf"
        _write_text_pdf(pdf_path)

        profile = profile_upload_basic(pdf_path, "real-profile.pdf", "application/pdf")

        self.assertEqual(profile["profile_source"], "upload_basic")
        self.assertEqual(profile["file_type"], "pdf")
        self.assertIsNone(profile["page_count"])
        self.assertIsNone(profile["has_text_layer"])
        self.assertIsNone(profile["is_scanned_likely"])
        self.assertEqual(profile["table_density"], "unknown")
        self.assertIsNone(profile["image_count"])
        self.assertIsNone(profile["equation_likely"])
        self.assertEqual(profile["content_type_counts"], {})
        self.assertEqual(profile["field_confidences"]["file_type"], "exact")
        self.assertEqual(profile["field_confidences"]["page_count"], "unknown")

    def test_profile_file_reads_real_pdf_text_images_tables_and_equations(self):
        pdf_path = Path(self.temp_dir.name) / "real-profile.pdf"
        _write_text_pdf(pdf_path)

        profile = profile_file(pdf_path, "real-profile.pdf", "application/pdf")
        recommendation = recommend_ingestion(profile)

        self.assertEqual(profile["page_count"], 2)
        self.assertTrue(profile["has_text_layer"])
        self.assertFalse(profile["is_scanned_likely"])
        self.assertGreaterEqual(profile["image_count"], 1)
        self.assertIn(profile["table_density"], {"medium", "high"})
        self.assertTrue(profile["equation_likely"])
        self.assertEqual(profile["language"], "en")
        self.assertGreaterEqual(profile["estimated_parse_seconds"], 4)
        self.assertEqual(recommendation["parse_method"], "auto")
        self.assertEqual(recommendation["indexing_mode"], "full")

    def test_profile_file_detects_image_only_pdf_as_scanned_and_recommends_ocr(self):
        pdf_path = Path(self.temp_dir.name) / "scan.pdf"
        _write_image_only_pdf(pdf_path)

        profile = profile_file(pdf_path, "scan.pdf", "application/pdf")
        recommendation = recommend_ingestion(profile)

        self.assertEqual(profile["page_count"], 1)
        self.assertFalse(profile["has_text_layer"])
        self.assertTrue(profile["is_scanned_likely"])
        self.assertGreaterEqual(profile["image_count"], 1)
        self.assertEqual(recommendation["parse_method"], "auto")
        self.assertTrue(
            any("system default" in reason.lower() for reason in recommendation["reason"])
        )

    def test_profile_file_detects_mostly_image_pdf_as_scanned_even_with_some_text(self):
        pdf_path = Path(self.temp_dir.name) / "mostly-scan.pdf"
        _write_mostly_image_pdf(pdf_path)

        profile = profile_file(pdf_path, "mostly-scan.pdf", "application/pdf")

        self.assertEqual(profile["page_count"], 3)
        self.assertTrue(profile["has_text_layer"])
        self.assertTrue(profile["is_scanned_likely"])
        self.assertGreaterEqual(profile["image_count"], 2)

    def test_profile_source_keeps_utf8_keywords_and_math_symbols(self):
        source = (API_DIR / "rag_fusion_api" / "ingestion.py").read_text(encoding="utf-8")

        self.assertNotIn("\ufffd", source)
        self.assertIn("\u6307\u6807|\u8868\u683c|\u5217|\u884c", source)
        self.assertIn("\u2211\u221a\u2248\u2264\u2265\u00b1\u00d7\u00f7\u221e", source)

    def test_profile_file_detects_chinese_table_keywords_and_math_symbols(self):
        text_path = Path(self.temp_dir.name) / "zh-math.md"
        text_path.write_text(
            "\u6307\u6807 \u8868\u683c \u5217 \u884c\n"
            "\u516c\u5f0f \u2211 \u221a \u2248 \u2264 \u2265 \u00b1 \u00d7 \u00f7 \u221e",
            encoding="utf-8",
        )

        profile = profile_file(text_path, "zh-math.md", "text/markdown")

        self.assertIn(profile["table_density"], {"medium", "high"})
        self.assertTrue(profile["equation_likely"])

    def test_profile_file_estimates_text_file_language_tables_and_equations(self):
        text_path = Path(self.temp_dir.name) / "notes.md"
        text_path.write_text(
            "| 闂傚倸鍊风粈浣革耿闁秮鈧箓宕煎婵囨そ閺佸啴宕掑☉妯瑰嚱?| value |\n| --- | --- |\n| alpha | E = mc^2 |\n濠电姷鏁搁崑鐐哄垂閸洖绠归柍鍝勬噹閸屻劌霉閻樺樊鍎忛柛?and English",
            encoding="utf-8",
        )

        profile = profile_file(text_path, "notes.md", "text/markdown")
        recommendation = recommend_ingestion(profile)

        self.assertEqual(profile["file_type"], "md")
        self.assertIsNone(profile["page_count"])
        self.assertEqual(profile["language"], "mixed")
        self.assertIn(profile["table_density"], {"medium", "high"})
        self.assertTrue(profile["equation_likely"])
        self.assertEqual(recommendation["indexing_mode"], "full")

    def test_upload_stores_parser_file_under_short_internal_name(self):
        response = self.client.post(
            "/v1/knowledge-bases/kb-a/ingestion/uploads",
            files={
                "file": (
                    "very-long-clinical-document-name-that-should-not-drive-mineru-output-path.pdf",
                    b"%PDF-1.4\nalpha\n",
                    "application/pdf",
                )
            },
        )
        document_id = response.json()["document_id"]
        document = ProductStore(self.db_path).get_document("kb-a", document_id)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(Path(document["source_file"]).name, f"{document_id}.pdf")
        self.assertLessEqual(len(Path(document["source_file"]).stem), 16)
        self.assertEqual(document["title"], "very-long-clinical-document-name-that-should-not-drive-mineru-output-path.pdf")

    def test_duplicate_upload_returns_duplicate_without_parsing_or_index_task(self):
        first = self._upload_pdf()
        first_document = ProductStore(self.db_path).get_document(
            "kb-a", first.json()["document_id"]
        )
        upload_dir = Path(first_document["source_file"]).parent
        stored_files_before = sorted(upload_dir.glob("*"))
        second = self._upload_pdf()
        store = ProductStore(self.db_path)
        tasks = store.list_tasks("kb-a")

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertTrue(second.json()["duplicate"])
        self.assertEqual(second.json()["duplicate_kind"], "exact")
        self.assertEqual(second.json()["duplicate_reason"], "content_hash_match")
        self.assertEqual(sorted(upload_dir.glob("*")), stored_files_before)
        self.assertEqual(len(self.fake_parser.calls), 0)
        self.assertFalse([task for task in tasks if task["stage"].startswith("index")])

    def test_same_filename_with_changed_content_is_saved_as_inactive_new_version(self):
        first = self._upload_pdf(b"%PDF-1.4\nold version\n", filename="demo.pdf")
        old_id = first.json()["document_id"]

        second = self._upload_pdf(b"%PDF-1.4\nnew version\n", filename="demo.pdf")
        body = second.json()
        store = ProductStore(self.db_path)
        old_document = store.get_document("kb-a", old_id)
        new_document = store.get_document("kb-a", body["document_id"])

        self.assertEqual(second.status_code, 200, second.text)
        self.assertTrue(body["duplicate"])
        self.assertEqual(body["duplicate_kind"], "new_version_candidate")
        self.assertEqual(body["duplicate_document_id"], old_id)
        self.assertNotEqual(body["document_id"], old_id)
        self.assertEqual(Path(new_document["source_file"]).read_bytes(), b"%PDF-1.4\nnew version\n")
        self.assertNotEqual(Path(new_document["source_file"]).name, Path(old_document["source_file"]).name)
        self.assertFalse(new_document["is_active"])
        self.assertEqual(new_document["version_group_id"], old_document["version_group_id"])
        self.assertEqual(new_document["version_number"], 2)
        self.assertEqual(new_document["supersedes_document_id"], old_id)
        self.assertEqual(body["user_stage"], "version_pending")
        self.assertEqual(
            [action["id"] for action in body["available_actions"]],
            ["replace_existing", "keep_both", "cancel"],
        )

    def test_changed_content_replacement_switches_only_after_upstream_delete_is_verified(self):
        old_id = self._upload_pdf(
            b"%PDF-1.4\nold version\n", filename="demo.pdf"
        ).json()["document_id"]
        new_id = self._upload_pdf(
            b"%PDF-1.4\nnew version\n", filename="demo.pdf"
        ).json()["document_id"]
        store = ProductStore(self.db_path)
        store.update_document_index_state("kb-a", old_id, "indexed")
        store.update_document_index_state("kb-a", new_id, "indexed")
        self.fake_lightrag.documents = [
            {"id": "upstream-old", "file_path": "demo.pdf", "metadata": {}}
        ]

        started = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{new_id}/replace"
        )
        operation_id = started.json()["id"]
        old_before = store.get_document("kb-a", old_id)
        new_before = store.get_document("kb-a", new_id)

        self.assertEqual(started.status_code, 202, started.text)
        self.assertEqual(started.json()["stage"], "waiting_upstream_delete")
        self.assertTrue(old_before["is_active"])
        self.assertFalse(new_before["is_active"])
        self.assertEqual(len(self.fake_lightrag.delete_calls), 1)
        self.assertIsNotNone(store.get_knowledge_base_maintenance("kb-a"))

        self.fake_lightrag.documents = []
        completed = self.client.get(
            f"/v1/knowledge-bases/kb-a/lifecycle-operations/{operation_id}"
        )
        old_after = store.get_document("kb-a", old_id)
        new_after = store.get_document("kb-a", new_id)

        self.assertEqual(completed.status_code, 200, completed.text)
        self.assertEqual(completed.json()["status"], "succeeded")
        self.assertEqual(completed.json()["stage"], "completed")
        self.assertFalse(old_after["is_active"])
        self.assertEqual(old_after["status"], "superseded")
        self.assertTrue(new_after["is_active"])
        self.assertIsNone(store.get_knowledge_base_maintenance("kb-a"))

    def test_changed_content_replacement_is_idempotent(self):
        old_id = self._upload_pdf(b"%PDF-1.4\nold\n", filename="demo.pdf").json()[
            "document_id"
        ]
        new_id = self._upload_pdf(b"%PDF-1.4\nnew\n", filename="demo.pdf").json()[
            "document_id"
        ]
        store = ProductStore(self.db_path)
        store.update_document_index_state("kb-a", old_id, "indexed")
        store.update_document_index_state("kb-a", new_id, "indexed")
        self.fake_lightrag.documents = [
            {"id": "upstream-old", "file_path": "demo.pdf", "metadata": {}}
        ]

        first = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{new_id}/replace"
        )
        second = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{new_id}/replace"
        )

        self.assertEqual(first.status_code, 202, first.text)
        self.assertEqual(second.status_code, 202, second.text)
        self.assertEqual(first.json()["id"], second.json()["id"])
        self.assertEqual(len(self.fake_lightrag.delete_calls), 1)

    def test_changed_content_replacement_delete_failure_keeps_old_active(self):
        old_id = self._upload_pdf(b"%PDF-1.4\nold\n", filename="demo.pdf").json()[
            "document_id"
        ]
        new_id = self._upload_pdf(b"%PDF-1.4\nnew\n", filename="demo.pdf").json()[
            "document_id"
        ]
        store = ProductStore(self.db_path)
        store.update_document_index_state("kb-a", old_id, "indexed")
        store.update_document_index_state("kb-a", new_id, "indexed")
        self.fake_lightrag.documents = [
            {
                "id": "upstream-old",
                "file_path": "demo.pdf",
                "metadata": {
                    "deletion_failed": True,
                    "deletion_failure_stage": "vector_cleanup",
                },
            }
        ]

        started = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{new_id}/replace"
        )
        operation_id = started.json()["id"]
        failed = self.client.get(
            f"/v1/knowledge-bases/kb-a/lifecycle-operations/{operation_id}"
        )

        self.assertEqual(failed.status_code, 200, failed.text)
        self.assertEqual(failed.json()["status"], "recovery_required")
        self.assertEqual(failed.json()["stage"], "delete_old_failed")
        self.assertTrue(store.get_document("kb-a", old_id)["is_active"])
        self.assertFalse(store.get_document("kb-a", new_id)["is_active"])
        self.assertIsNone(store.get_knowledge_base_maintenance("kb-a"))

    def test_changed_content_replacement_rejects_failed_new_index(self):
        old_id = self._upload_pdf(b"%PDF-1.4\nold\n", filename="demo.pdf").json()[
            "document_id"
        ]
        new_id = self._upload_pdf(b"%PDF-1.4\nnew\n", filename="demo.pdf").json()[
            "document_id"
        ]
        store = ProductStore(self.db_path)
        store.update_document_index_state("kb-a", old_id, "indexed")
        store.update_document_index_state("kb-a", new_id, "failed", last_error="quota")

        response = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{new_id}/replace"
        )

        self.assertEqual(response.status_code, 409, response.text)
        self.assertTrue(store.get_document("kb-a", old_id)["is_active"])
        self.assertFalse(store.get_document("kb-a", new_id)["is_active"])
        self.assertEqual(self.fake_lightrag.delete_calls, [])

    def test_changed_content_version_uses_a_distinct_lightrag_upload_filename(self):
        old_id, _ = self._upload_parse_preview()
        old_confirm = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{old_id}/confirm-index",
            json={"replace_existing": False},
        )
        ProductStore(self.db_path).update_document_index_state("kb-a", old_id, "indexed")
        new_upload = self._upload_pdf(
            b"%PDF-1.4\nchanged version\n",
            filename="demo.pdf",
        )
        new_id = new_upload.json()["document_id"]
        preview = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{new_id}/parse-preview"
        )
        new_confirm = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{new_id}/confirm-index",
            json={"replace_existing": False},
        )

        self.assertEqual(old_confirm.status_code, 200, old_confirm.text)
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(new_confirm.status_code, 200, new_confirm.text)
        self.assertEqual(len(self.fake_lightrag.upload_calls), 2)
        old_filename = self.fake_lightrag.upload_calls[0]["filename"]
        new_filename = self.fake_lightrag.upload_calls[1]["filename"]
        self.assertNotEqual(old_filename, new_filename)
        self.assertIn(new_id, new_filename)
        self.assertFalse(ProductStore(self.db_path).get_document("kb-a", new_id)["is_active"])

    def test_changed_content_replacement_retries_busy_without_duplicate_accepted_delete(self):
        old_id = self._upload_pdf(b"%PDF-1.4\nold\n", filename="demo.pdf").json()[
            "document_id"
        ]
        new_id = self._upload_pdf(b"%PDF-1.4\nnew\n", filename="demo.pdf").json()[
            "document_id"
        ]
        store = ProductStore(self.db_path)
        store.update_document_index_state("kb-a", old_id, "indexed")
        store.update_document_index_state("kb-a", new_id, "indexed")
        self.fake_lightrag.documents = [
            {"id": "upstream-old", "file_path": "demo.pdf", "metadata": {}}
        ]
        self.fake_lightrag.delete_status = "busy"

        busy = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{new_id}/replace"
        )
        self.assertEqual(busy.status_code, 202, busy.text)
        self.assertEqual(busy.json()["status"], "pending_retry")
        self.assertTrue(store.get_document("kb-a", old_id)["is_active"])
        self.assertIsNone(store.get_knowledge_base_maintenance("kb-a"))

        self.fake_lightrag.delete_status = "deletion_started"
        accepted = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{new_id}/replace"
        )
        duplicate = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{new_id}/replace"
        )

        self.assertEqual(accepted.json()["stage"], "waiting_upstream_delete")
        self.assertEqual(duplicate.json()["id"], accepted.json()["id"])
        self.assertEqual(len(self.fake_lightrag.delete_calls), 2)

    def test_reindex_uses_an_inactive_candidate_and_switches_after_new_index_completes(self):
        document_id, _ = self._upload_parse_preview()
        store = ProductStore(self.db_path)
        store.update_document_index_state("kb-a", document_id, "indexed", chunk_count=3)
        self.fake_lightrag.documents = [
            {"id": "upstream-old", "file_path": "demo.pdf", "metadata": {}}
        ]

        started = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/reindex"
        )
        candidate_id = started.json()["replacement_document_id"]

        self.assertEqual(started.status_code, 202, started.text)
        self.assertEqual(started.json()["stage"], "waiting_upstream_delete")
        self.assertTrue(store.get_document("kb-a", document_id)["is_active"])
        self.assertFalse(store.get_document("kb-a", candidate_id)["is_active"])
        self.assertEqual(len(self.fake_lightrag.delete_calls), 1)

        self.fake_lightrag.documents = []
        submitted = self.client.get(
            f"/v1/knowledge-bases/kb-a/lifecycle-operations/{started.json()['id']}"
        )
        self.assertEqual(submitted.json()["stage"], "waiting_new_index")
        self.assertEqual(len(self.fake_lightrag.upload_calls), 1)
        self.assertIn(candidate_id, self.fake_lightrag.upload_calls[0]["filename"])

        self.fake_lightrag.track_status = "processed"
        self.fake_lightrag.track_chunks_count = 2
        self._write_lightrag_final_chunks("kb-a", candidate_id, count=2)
        completed = self.client.get(
            f"/v1/knowledge-bases/kb-a/lifecycle-operations/{started.json()['id']}"
        )

        self.assertEqual(completed.json()["status"], "succeeded")
        self.assertEqual(completed.json()["stage"], "completed")
        self.assertFalse(store.get_document("kb-a", document_id)["is_active"])
        self.assertTrue(store.get_document("kb-a", candidate_id)["is_active"])
        self.assertIsNone(store.get_knowledge_base_maintenance("kb-a"))

    def test_reindex_upload_failure_restores_previous_active_index(self):
        document_id, _ = self._upload_parse_preview()
        store = ProductStore(self.db_path)
        store.update_document_index_state("kb-a", document_id, "indexed", chunk_count=3)
        self.fake_lightrag.documents = [
            {"id": "upstream-old", "file_path": "demo.pdf", "metadata": {}}
        ]

        started = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/reindex"
        )
        candidate_id = started.json()["replacement_document_id"]
        self.fake_lightrag.documents = []
        self.fake_lightrag.upload_error_messages = ["LightRAG HTTP 500: rebuild failed"]
        recovering = self.client.get(
            f"/v1/knowledge-bases/kb-a/lifecycle-operations/{started.json()['id']}"
        )

        self.assertEqual(recovering.json()["stage"], "waiting_restore_index")
        self.assertEqual(len(self.fake_lightrag.upload_calls), 1)
        self.assertEqual(self.fake_lightrag.upload_calls[0]["filename"], "demo.pdf")
        self.assertTrue(store.get_document("kb-a", document_id)["is_active"])
        self.assertFalse(store.get_document("kb-a", candidate_id)["is_active"])

        self.fake_lightrag.track_status = "processed"
        self.fake_lightrag.track_chunks_count = 3
        self._write_lightrag_final_chunks("kb-a", document_id, count=3)
        recovered = self.client.get(
            f"/v1/knowledge-bases/kb-a/lifecycle-operations/{started.json()['id']}"
        )

        self.assertEqual(recovered.json()["status"], "failed_recovered")
        self.assertEqual(recovered.json()["stage"], "previous_index_restored")
        self.assertTrue(store.get_document("kb-a", document_id)["is_active"])
        self.assertEqual(store.get_document("kb-a", document_id)["status"], "indexed")
        self.assertEqual(store.get_document("kb-a", candidate_id)["status"], "failed")
        self.assertIsNone(store.get_knowledge_base_maintenance("kb-a"))

    def test_reindex_duplicate_click_reuses_operation_without_second_delete(self):
        document_id, _ = self._upload_parse_preview()
        store = ProductStore(self.db_path)
        store.update_document_index_state("kb-a", document_id, "indexed")
        self.fake_lightrag.documents = [
            {"id": "upstream-old", "file_path": "demo.pdf", "metadata": {}}
        ]

        first = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/reindex"
        )
        second = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/reindex"
        )

        self.assertEqual(first.status_code, 202, first.text)
        self.assertEqual(second.status_code, 202, second.text)
        self.assertEqual(first.json()["id"], second.json()["id"])
        self.assertEqual(first.json()["replacement_document_id"], second.json()["replacement_document_id"])
        self.assertEqual(len(self.fake_lightrag.delete_calls), 1)

    def test_reparse_failure_does_not_delete_or_deactivate_current_index(self):
        document_id, _ = self._upload_parse_preview()
        store = ProductStore(self.db_path)
        store.update_document_index_state("kb-a", document_id, "indexed")
        self.fake_parser.fail = True

        response = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/reparse"
        )

        self.assertEqual(response.status_code, 502, response.text)
        self.assertTrue(store.get_document("kb-a", document_id)["is_active"])
        self.assertEqual(store.get_document("kb-a", document_id)["status"], "indexed")
        self.assertEqual(self.fake_lightrag.delete_calls, [])

    def test_reparse_uses_candidate_specific_parse_output_and_can_complete(self):
        document_id, _ = self._upload_parse_preview()
        store = ProductStore(self.db_path)
        store.update_document_index_state("kb-a", document_id, "indexed")
        self.fake_lightrag.documents = [
            {"id": "upstream-old", "file_path": "demo.pdf", "metadata": {}}
        ]

        started = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/reparse"
        )
        candidate_id = started.json()["replacement_document_id"]

        self.assertEqual(started.status_code, 202, started.text)
        self.assertTrue(self.fake_parser.calls[-1]["output_dir"].endswith(candidate_id))
        self.assertTrue(store.get_document("kb-a", document_id)["is_active"])
        self.assertFalse(store.get_document("kb-a", candidate_id)["is_active"])

        self.fake_lightrag.documents = []
        submitted = self.client.get(
            f"/v1/knowledge-bases/kb-a/lifecycle-operations/{started.json()['id']}"
        )
        self.assertEqual(submitted.json()["stage"], "waiting_new_index")
        self.fake_lightrag.track_status = "processed"
        self.fake_lightrag.track_chunks_count = 2
        self._write_lightrag_final_chunks("kb-a", candidate_id, count=2)
        completed = self.client.get(
            f"/v1/knowledge-bases/kb-a/lifecycle-operations/{started.json()['id']}"
        )

        self.assertEqual(completed.json()["status"], "succeeded")
        self.assertTrue(store.get_document("kb-a", candidate_id)["is_active"])

    def test_restore_terminal_failure_is_visible_and_keeps_query_maintenance_gate(self):
        document_id, _ = self._upload_parse_preview()
        store = ProductStore(self.db_path)
        store.update_document_index_state("kb-a", document_id, "indexed")
        self.fake_lightrag.documents = [
            {"id": "upstream-old", "file_path": "demo.pdf", "metadata": {}}
        ]
        started = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/reindex"
        )
        self.fake_lightrag.documents = []
        self.fake_lightrag.upload_error_messages = ["LightRAG HTTP 500: rebuild failed"]
        recovering = self.client.get(
            f"/v1/knowledge-bases/kb-a/lifecycle-operations/{started.json()['id']}"
        )
        self.assertEqual(recovering.json()["stage"], "waiting_restore_index")
        self.fake_lightrag.track_status = "failed"

        first_failure = self.client.get(
            f"/v1/knowledge-bases/kb-a/lifecycle-operations/{started.json()['id']}"
        )
        terminal = self.client.get(
            f"/v1/knowledge-bases/kb-a/lifecycle-operations/{started.json()['id']}"
        )

        self.assertEqual(first_failure.json()["stage"], "waiting_restore_index")
        self.assertEqual(self.fake_lightrag.reprocess_calls, 1)
        self.assertEqual(terminal.json()["status"], "recovery_required")
        self.assertEqual(terminal.json()["stage"], "restore_failed")
        self.assertIsNotNone(store.get_knowledge_base_maintenance("kb-a"))

    def test_document_delete_hides_then_tombstones_only_after_upstream_verification(self):
        document_id, _ = self._upload_parse_preview()
        store = ProductStore(self.db_path)
        store.update_document_index_state("kb-a", document_id, "indexed")
        source_file = Path(store.get_document("kb-a", document_id)["source_file"])
        store.record_model_usage(
            provider="test",
            model="audit",
            operation="before_delete",
            status="succeeded",
            knowledge_base_id="kb-a",
            document_id=document_id,
        )
        self.fake_lightrag.documents = [
            {"id": "upstream-old", "file_path": "demo.pdf", "metadata": {}}
        ]

        started = self.client.delete(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}"
        )
        hidden = store.get_document("kb-a", document_id)

        self.assertEqual(started.status_code, 202, started.text)
        self.assertEqual(started.json()["stage"], "waiting_upstream_delete")
        self.assertEqual(hidden["status"], "deleting")
        self.assertFalse(hidden["is_active"])
        self.assertTrue(source_file.exists())

        self.fake_lightrag.documents = []
        completed = self.client.get(
            f"/v1/knowledge-bases/kb-a/lifecycle-operations/{started.json()['id']}"
        )
        listed = self.client.get("/v1/knowledge-bases/kb-a/documents")

        self.assertEqual(completed.json()["status"], "succeeded")
        self.assertEqual(completed.json()["stage"], "completed")
        self.assertEqual(store.get_document("kb-a", document_id)["status"], "deleted")
        self.assertFalse(source_file.exists())
        self.assertEqual(listed.json(), [])
        self.assertEqual(
            store.summarize_model_usage(knowledge_base_id="kb-a")["total_calls"],
            1,
        )

    def test_document_delete_failure_restores_previous_active_state(self):
        document_id, _ = self._upload_parse_preview()
        store = ProductStore(self.db_path)
        store.update_document_index_state("kb-a", document_id, "indexed")
        self.fake_lightrag.documents = [
            {
                "id": "upstream-old",
                "file_path": "demo.pdf",
                "metadata": {
                    "deletion_failed": True,
                    "deletion_failure_stage": "graph_cleanup",
                },
            }
        ]

        started = self.client.delete(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}"
        )
        failed = self.client.get(
            f"/v1/knowledge-bases/kb-a/lifecycle-operations/{started.json()['id']}"
        )
        restored = store.get_document("kb-a", document_id)

        self.assertEqual(failed.json()["status"], "recovery_required")
        self.assertEqual(failed.json()["stage"], "delete_failed")
        self.assertEqual(restored["status"], "indexed")
        self.assertTrue(restored["is_active"])
        self.assertIsNone(store.get_knowledge_base_maintenance("kb-a"))

    def test_document_delete_duplicate_click_does_not_repeat_upstream_request(self):
        document_id, _ = self._upload_parse_preview()
        store = ProductStore(self.db_path)
        store.update_document_index_state("kb-a", document_id, "indexed")
        self.fake_lightrag.documents = [
            {"id": "upstream-old", "file_path": "demo.pdf", "metadata": {}}
        ]

        first = self.client.delete(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}"
        )
        second = self.client.delete(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}"
        )

        self.assertEqual(first.status_code, 202, first.text)
        self.assertEqual(second.status_code, 202, second.text)
        self.assertEqual(first.json()["id"], second.json()["id"])
        self.assertEqual(len(self.fake_lightrag.delete_calls), 1)

    def test_document_delete_local_cleanup_failure_is_not_reported_as_success(self):
        document_id, _ = self._upload_parse_preview()
        store = ProductStore(self.db_path)
        store.update_document_index_state("kb-a", document_id, "indexed")
        self.fake_lightrag.documents = [
            {"id": "upstream-old", "file_path": "demo.pdf", "metadata": {}}
        ]
        started = self.client.delete(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}"
        )
        self.fake_lightrag.documents = []

        with patch(
            "rag_fusion_api.main._cleanup_product_document_runtime",
            side_effect=OSError("file locked"),
        ):
            failed = self.client.get(
                f"/v1/knowledge-bases/kb-a/lifecycle-operations/{started.json()['id']}"
            )

        self.assertEqual(failed.json()["status"], "recovery_required")
        self.assertEqual(failed.json()["stage"], "local_cleanup_failed")
        self.assertIsNotNone(store.get_knowledge_base_maintenance("kb-a"))

        retried = self.client.post(
            f"/v1/knowledge-bases/kb-a/lifecycle-operations/{started.json()['id']}/retry"
        )

        self.assertEqual(retried.status_code, 200, retried.text)
        self.assertEqual(retried.json()["status"], "succeeded")
        self.assertGreater(retried.json()["attempt"], failed.json()["attempt"])
        self.assertIsNone(store.get_knowledge_base_maintenance("kb-a"))

    def test_duplicate_upload_returns_existing_document_context_and_actions(self):
        first_document_id, _ = self._upload_parse_preview()
        confirm = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{first_document_id}/confirm-index",
            json={"replace_existing": False},
        )
        duplicate = self._upload_pdf()
        body = duplicate.json()

        self.assertEqual(confirm.status_code, 200)
        self.assertEqual(duplicate.status_code, 200)
        self.assertTrue(body["duplicate"])
        self.assertEqual(body["document_id"], first_document_id)
        self.assertEqual(body["user_stage"], "duplicate_pending")
        self.assertEqual(body["task"]["user_stage"], "duplicate_pending")
        self.assertIsNotNone(body["profile"])
        self.assertIsNotNone(body["recommendation"])
        self.assertEqual(body["duplicate_context"]["document"]["id"], first_document_id)
        self.assertEqual(body["duplicate_context"]["document"]["status"], "indexing")
        self.assertTrue(body["duplicate_context"]["has_parse_result"])
        self.assertFalse(body["duplicate_context"]["is_indexed"])
        self.assertEqual(
            [action["id"] for action in body["available_actions"]],
            ["use_existing", "reprocess_existing", "cancel"],
        )

    def test_duplicate_upload_refreshes_legacy_profile_from_uploaded_content(self):
        pdf_path = Path(self.temp_dir.name) / "legacy-profile.pdf"
        _write_text_pdf(pdf_path)
        content = pdf_path.read_bytes()
        store = ProductStore(self.db_path)
        document_id = "doc-legacy"
        store.record_document(
            "kb-a",
            document_id,
            "legacy-profile.pdf",
            str(pdf_path),
            "profiled",
            file_size=len(content),
            mime_type="application/pdf",
            content_hash=content_hash(content),
        )
        store.save_document_profile(
            "kb-a",
            document_id,
            {
                "file_type": "pdf",
                "page_count": 1,
                "has_text_layer": True,
                "is_scanned_likely": False,
                "table_density": "none",
                "image_count": 0,
                "equation_likely": False,
                "language": None,
                "file_size_bytes": len(content),
                "duplicate_state": "none",
                "estimated_parse_seconds": 1,
                "estimated_index_seconds": 1,
            },
            {
                "parser": "mineru",
                "parse_method": "auto",
                "indexing_mode": "quick",
                "reason": ["legacy"],
                "risk_flags": [],
            },
        )

        response = self.client.post(
            "/v1/knowledge-bases/kb-a/ingestion/uploads",
            files={"file": ("legacy-profile.pdf", content, "application/pdf")},
        )
        body = response.json()
        stored_profile = store.get_document_profile("kb-a", document_id)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(body["duplicate"])
        self.assertEqual(body["document_id"], document_id)
        self.assertEqual(body["profile"]["profile_source"], "upload_basic")
        self.assertIsNone(body["profile"]["page_count"])
        self.assertTrue(body["profile"]["features"])
        self.assertIsNone(body["profile"]["estimated_parse_seconds_range"])
        self.assertEqual(body["profile"]["estimate_basis"], [])
        self.assertEqual(body["recommendation"]["indexing_mode"], "full")
        self.assertEqual(stored_profile["profile_source"], "upload_basic")
        self.assertIsNone(stored_profile["page_count"])
        self.assertTrue(stored_profile["features"])

    def test_parse_preview_uses_upstream_content_items_without_text_semantic_chunks(self):
        document_id, body = self._upload_parse_preview()

        self.assertEqual(self.fake_parser.calls[0]["parser"], "mineru")
        self.assertEqual(self.fake_parser.calls[0]["parse_method"], "auto")
        self.assertEqual(body["document_id"], document_id)
        self.assertEqual(body["task"]["stage"], "parse")
        self.assertEqual(body["task"]["status"], "succeeded")
        self.assertEqual(body["task"]["user_stage"], "ready_to_confirm")
        self.assertEqual(body["profile"]["profile_source"], "raganything_parse")
        self.assertEqual(body["profile"]["source_confidence"], "upstream")
        self.assertEqual(body["profile"]["upstream_doc_id"], "rag-doc-1")
        self.assertEqual(body["profile"]["upstream_parser"], "mineru")
        self.assertEqual(body["profile"]["upstream_parse_method"], "auto")
        self.assertEqual(body["profile"]["content_block_count"], 3)
        self.assertEqual(body["profile"]["content_type_counts"], {"text": 1, "table": 1, "image": 1})
        self.assertEqual(body["profile"]["page_count"], 1)
        self.assertTrue(body["profile"]["has_text_layer"])
        self.assertEqual(body["profile"]["field_sources"]["page_count"], "raganything_parse")
        self.assertEqual(body["profile"]["field_sources"]["content_type_counts"], "raganything_parse")
        self.assertEqual(body["profile"]["field_sources"]["is_scanned_likely"], "product_derived")
        self.assertEqual(body["profile"]["field_confidences"]["page_count"], "derived")
        self.assertEqual(body["profile"]["field_confidences"]["content_type_counts"], "exact")
        self.assertEqual(body["profile"]["field_confidences"]["is_scanned_likely"], "derived")
        self.assertEqual(body["profile"]["image_count"], 1)
        self.assertEqual(body["profile"]["table_density"], "low")
        self.assertFalse(body["profile"]["equation_likely"])
        self.assertEqual(body["recommendation"]["source"]["parser"], "raganything_request")
        self.assertEqual(body["recommendation"]["source"]["parse_method"], "raganything_request")
        stored_profile = ProductStore(self.db_path).get_document_profile("kb-a", document_id)
        self.assertEqual(stored_profile["profile_source"], "raganything_parse")
        self.assertEqual(stored_profile["content_type_counts"]["table"], 1)
        self.assertEqual(
            [(block["block_type"], block["text"], block["page_idx"]) for block in body["source_blocks"]],
            [
                (
                    "lightrag_sidecar",
                    'Alpha paragraph\n<table id="tb-03a1f1bfc968ab2d8f73dbac3baa6ca8-0001" format="html">| A | B |</table>\n<drawing id="im-03a1f1bfc968ab2d8f73dbac3baa6ca8-0001" format="" path="" src="" />',
                    0,
                ),
            ],
        )
        self.assertEqual(body["source_blocks"][0]["bbox"], [10.0, 20.0, 100.0, 40.0])
        sidecar_chunks = [
            chunk for chunk in body["traceable_chunks"] if chunk["source_type"] == "lightrag_sidecar"
        ]
        self.assertEqual(len(sidecar_chunks), 1)
        self.assertIn("Alpha paragraph", sidecar_chunks[0]["text"])
        self.assertIn("| A | B |", sidecar_chunks[0]["text"])
        self.assertEqual(sidecar_chunks[0]["source_block_ids"], ["block-sidecar-1"])
        self.assertEqual(body["raw"]["sidecar"]["checks"]["content_matches_blocks_join"], True)
        table_assets = [
            asset for asset in body["assets"] if asset["asset_type"] == "table"
        ]
        self.assertEqual(table_assets[0]["table"]["rows"][0][0]["text"], "A")
        self.assertTrue(body["original_view"]["items"])
        self.assertTrue(body["original_view"]["mappings"])
        self.assertFalse(
            any("chunk_id" in item or "source_block_id" in item for item in body["original_view"]["items"])
        )
        self.assertTrue(
            all(mapping["source_block_ids"] for mapping in body["original_view"]["mappings"])
        )
        self.assertTrue(
            any(mapping["chunk_ids"] for mapping in body["original_view"]["mappings"])
        )

    def test_generate_profile_caches_parse_result_for_parse_preview(self):
        upload = self._upload_pdf()
        document_id = upload.json()["document_id"]
        self.assertEqual(upload.status_code, 200)
        self.assertEqual(len(self.fake_parser.calls), 0)

        generated = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/profile/generate"
        )
        self.assertEqual(generated.status_code, 200, generated.text)
        generated_body = generated.json()
        self.assertEqual(len(self.fake_parser.calls), 1)
        self.assertEqual(generated_body["profile"]["profile_source"], "raganything_parse")
        self.assertTrue(
            [chunk for chunk in generated_body["traceable_chunks"] if chunk["source_type"] == "lightrag_sidecar"]
        )

        preview = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/parse-preview"
        )
        self.assertEqual(preview.status_code, 200, preview.text)
        preview_body = preview.json()

        self.assertEqual(len(self.fake_parser.calls), 1)
        self.assertEqual(preview_body["profile"], generated_body["profile"])
        self.assertEqual(preview_body["source_blocks"], generated_body["source_blocks"])
        self.assertEqual(preview_body["traceable_chunks"], generated_body["traceable_chunks"])

    def test_generate_profile_stages_mineru_raw_bundle_for_lightrag_pipeline(self):
        self.fake_parser.write_prefixed_raw_outputs = True
        upload = self._upload_pdf()
        document_id = upload.json()["document_id"]

        generated = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/profile/generate"
        )

        self.assertEqual(generated.status_code, 200, generated.text)
        backend = ProductStore(self.db_path).get_lightrag_backend("kb-a")
        self.assertIsNotNone(backend)
        raw_root = (
            self.workspace_root
            / backend["workspace"]
            / "inputs"
            / backend["workspace"]
            / "__parsed__"
        )
        legacy_raw_root = self.workspace_root / backend["workspace"] / "inputs" / "__parsed__"
        raw_dirs = list(raw_root.glob("*.mineru_raw"))
        self.assertEqual(len(raw_dirs), 1)
        self.assertFalse(legacy_raw_root.exists())
        raw_dir = raw_dirs[0]
        self.assertEqual(
            json.loads((raw_dir / "content_list.json").read_text(encoding="utf-8")),
            self.fake_parser.content_list
            or [
                {
                    "type": "text",
                    "text": "Alpha paragraph",
                    "page_idx": 0,
                    "bbox": [10, 20, 100, 40],
                },
                {
                    "type": "table",
                    "table_body": "| A | B |",
                    "page_idx": 0,
                    "bbox": [10, 50, 100, 90],
                },
                {
                    "type": "image",
                    "img_caption": ["Figure 1"],
                    "page_idx": 0,
                    "bbox": [10, 100, 100, 160],
                },
            ],
        )
        manifest = json.loads((raw_dir / "_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual((raw_dir / "full.md").read_text(encoding="utf-8"), "# Alpha\n\nBody")
        self.assertEqual(json.loads((raw_dir / "middle.json").read_text(encoding="utf-8")), {"pdf_info": []})
        self.assertEqual((raw_dir / "layout.pdf").read_bytes(), b"%PDF-1.4 layout")
        self.assertEqual(json.loads((raw_dir / "content_list_v2.json").read_text(encoding="utf-8")), [])
        document = ProductStore(self.db_path).get_document("kb-a", document_id)
        source_path = Path(document["source_file"])
        self.assertEqual(manifest["source_size_bytes"], source_path.stat().st_size)
        self.assertTrue(manifest["source_content_hash"].startswith("sha256:"))
        self.assertEqual(manifest["critical_file"]["path"], "content_list.json")
        self.assertTrue(manifest["critical_file"]["sha256"].startswith("sha256:"))
        self.assertTrue(manifest["options_signature"].startswith("sha256:"))
        lightrag_root = Settings().lightrag_server_root
        if lightrag_root not in sys.path:
            sys.path.insert(0, lightrag_root)
        from lightrag.parser.external.mineru.cache import is_bundle_valid

        self.assertTrue(is_bundle_valid(raw_dir, source_path))

    def test_generate_profile_stages_mineru_raw_bundle_with_stable_ascii_filename(self):
        upload = self._upload_pdf(filename="\u4e2d\u6587\u62a5\u544a.pdf")
        document_id = upload.json()["document_id"]

        generated = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/profile/generate"
        )

        self.assertEqual(generated.status_code, 200, generated.text)
        backend = ProductStore(self.db_path).get_lightrag_backend("kb-a")
        raw_root = (
            self.workspace_root
            / backend["workspace"]
            / "inputs"
            / backend["workspace"]
            / "__parsed__"
        )
        raw_dirs = list(raw_root.glob("*.mineru_raw"))
        self.assertEqual([raw_dir.name for raw_dir in raw_dirs], [f"{document_id}.pdf.mineru_raw"])
        manifest = json.loads((raw_dirs[0] / "_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["source_filename_at_parse"], f"{document_id}.[mineru-P!].pdf")

    def test_generate_profile_stages_long_ascii_name_with_stable_lightrag_filename(self):
        upload = self._upload_pdf(filename="Maturi RK. JAMA Ophthalmol. 2018.pdf")
        document_id = upload.json()["document_id"]

        generated = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/profile/generate"
        )

        self.assertEqual(generated.status_code, 200, generated.text)
        backend = ProductStore(self.db_path).get_lightrag_backend("kb-a")
        raw_root = (
            self.workspace_root
            / backend["workspace"]
            / "inputs"
            / backend["workspace"]
            / "__parsed__"
        )
        raw_dirs = list(raw_root.glob("*.mineru_raw"))
        self.assertEqual([raw_dir.name for raw_dir in raw_dirs], [f"{document_id}.pdf.mineru_raw"])
        manifest = json.loads((raw_dirs[0] / "_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["source_filename_at_parse"], f"{document_id}.[mineru-P!].pdf")

    def test_generate_profile_uses_semantic_preview_chunks_and_labels_parsed_text_view(self):
        self.fake_parser.content_list = [
            {"type": "text", "text": "Relevant skills", "page_idx": 4},
            {"type": "text", "text": "AI project management: RAG, multi-agent workflow, Token/", "page_idx": 4},
            {"type": "text", "text": "usage tracking", "page_idx": 5},
            {
                "type": "list",
                "list_items": [
                    "AI applications: RAG knowledge base, multi-agent collaboration, LLM integration",
                    "Stack: Java, Spring Boot, MySQL, Linux",
                ],
                "page_idx": 5,
            },
        ]
        upload = self._upload_pdf()
        document_id = upload.json()["document_id"]

        generated = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/profile/generate"
        )

        self.assertEqual(generated.status_code, 200, generated.text)
        body = generated.json()
        text_chunks = [chunk for chunk in body["traceable_chunks"] if chunk["source_type"] == "lightrag_sidecar"]
        self.assertEqual(len(text_chunks), 1)
        self.assertIn("Token/\nusage tracking", text_chunks[0]["text"])
        self.assertIn("AI applications", text_chunks[0]["text"])
        self.assertEqual(body["source_view_kind"], "parsed_text")
        self.assertEqual(body["source_view_label"], "\u89e3\u6790\u6587\u672c\u89c6\u56fe")
        self.assertEqual(
            body["source_document_url"],
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/source-file",
        )
        self.assertEqual(body["original_view"]["source_view_kind"], "parsed_text")
        self.assertEqual(body["original_view"]["source_view_label"], "\u89e3\u6790\u6587\u672c\u89c6\u56fe")

    def test_document_source_file_endpoint_returns_uploaded_pdf_for_preview(self):
        upload = self._upload_pdf(content=b"%PDF-1.4\nsource-preview\n")
        document_id = upload.json()["document_id"]

        response = self.client.get(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/source-file"
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["content-type"], "application/pdf")
        self.assertIn("inline", response.headers.get("content-disposition", "").lower())
        self.assertIn(b"source-preview", response.content)

    def test_parse_preview_regenerates_incomplete_text_cache_without_chunks(self):
        upload = self._upload_pdf()
        document_id = upload.json()["document_id"]
        store = ProductStore(self.db_path)
        store.replace_source_blocks(
            "kb-a",
            document_id,
            [
                {
                    "id": "block-text-legacy",
                    "block_index": 0,
                    "page_idx": 0,
                    "block_type": "text",
                    "text": "legacy text without chunk",
                    "bbox": [],
                    "asset_id": None,
                    "raw": {"type": "text", "text": "legacy text without chunk"},
                }
            ],
        )
        store.replace_traceable_chunks("kb-a", document_id, [])

        preview = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/parse-preview"
        )
        body = preview.json()

        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(len(self.fake_parser.calls), 1)
        self.assertTrue(body["traceable_chunks"])
        self.assertNotEqual(body["source_blocks"][0]["id"], "block-text-legacy")

    def test_parse_preview_regenerates_legacy_one_block_per_chunk_cache(self):
        content_list = [
            {"type": "text", "text": "Relevant skills", "page_idx": 4},
            {"type": "text", "text": "AI project management: RAG, multi-agent workflow, Token/", "page_idx": 4},
            {"type": "text", "text": "usage tracking", "page_idx": 5},
            {
                "type": "list",
                "list_items": [
                    "AI applications: RAG knowledge base, multi-agent collaboration, LLM integration",
                    "Stack: Java, Spring Boot, MySQL, Linux",
                ],
                "page_idx": 5,
            },
        ]
        self.fake_parser.content_list = content_list
        upload = self._upload_pdf()
        document_id = upload.json()["document_id"]
        store = ProductStore(self.db_path)
        legacy_source_blocks = [
            {
                "id": f"block-text-{index + 1}",
                "block_index": index,
                "page_idx": item.get("page_idx"),
                "block_type": "text",
                "text": str(item.get("text") or "\n".join(item.get("list_items", []))),
                "bbox": [],
                "asset_id": None,
                "raw": item,
            }
            for index, item in enumerate(content_list)
        ]
        store.save_document_profile(
            "kb-a",
            document_id,
            {
                "file_type": "pdf",
                "page_count": 6,
                "has_text_layer": True,
                "is_scanned_likely": False,
                "table_density": "none",
                "image_count": 0,
                "equation_likely": False,
                "language": "zh",
                "file_size_bytes": 100,
                "duplicate_state": "none",
            },
            {"parser": "mineru", "parse_method": "auto", "indexing_mode": "full", "reason": []},
        )
        store.replace_source_blocks("kb-a", document_id, legacy_source_blocks)
        store.replace_traceable_chunks(
            "kb-a",
            document_id,
            [
                {
                    "id": f"chunk-text-{index + 1}",
                    "chunk_index": index,
                    "text": block["text"],
                    "char_count": len(block["text"]),
                    "source_type": "text",
                    "source_block_ids": [block["id"]],
                    "page_start": block["page_idx"],
                    "page_end": block["page_idx"],
                    "asset_ids": [],
                    "quality_flags": [],
                }
                for index, block in enumerate(legacy_source_blocks)
            ],
        )

        preview = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/parse-preview"
        )

        self.assertEqual(preview.status_code, 200, preview.text)
        body = preview.json()
        text_chunks = [chunk for chunk in body["traceable_chunks"] if chunk["source_type"] == "lightrag_sidecar"]
        self.assertEqual(len(self.fake_parser.calls), 1)
        self.assertEqual(len(text_chunks), 1)
        self.assertIn("AI applications", text_chunks[0]["text"])

    def test_parse_preview_regenerates_non_plain_legacy_text_chunk_cache(self):
        self.fake_parser.content_list = [
            {"type": "text", "text": "2021.02-2025.06", "page_idx": 0},
            {"type": "text", "text": "North Security Co.", "page_idx": 0},
            {"type": "text", "text": "Project Manager", "page_idx": 0},
            {"type": "text", "text": "Work: security delivery.", "page_idx": 0},
        ]
        upload = self._upload_pdf()
        document_id = upload.json()["document_id"]
        store = ProductStore(self.db_path)
        store.save_document_profile(
            "kb-a",
            document_id,
            {
                "file_type": "pdf",
                "page_count": 1,
                "has_text_layer": True,
                "is_scanned_likely": False,
                "table_density": "none",
                "image_count": 0,
                "equation_likely": False,
                "language": "en",
                "file_size_bytes": 100,
                "duplicate_state": "none",
            },
            {"parser": "mineru", "parse_method": "auto", "indexing_mode": "full", "reason": []},
        )
        store.replace_source_blocks(
            "kb-a",
            document_id,
            [
                {
                    "id": f"block-text-{index + 1}",
                    "block_index": index,
                    "page_idx": 0,
                    "block_type": "text",
                    "text": text,
                    "bbox": [],
                    "asset_id": None,
                    "raw": {"type": "text", "text": text},
                }
                for index, text in enumerate(
                    [
                        "2021.02-2025.06",
                        "North Security Co.",
                        "Project Manager",
                        "Work: security delivery.",
                    ]
                )
            ],
        )
        store.replace_traceable_chunks(
            "kb-a",
            document_id,
            [
                {
                    "id": "chunk-text-1",
                    "chunk_index": 0,
                    "text": "2021.02-2025.06 North Security Co.",
                    "char_count": 34,
                    "source_type": "text",
                    "source_block_ids": ["block-text-1", "block-text-2"],
                    "page_start": 0,
                    "page_end": 0,
                    "asset_ids": [],
                    "quality_flags": [],
                },
                {
                    "id": "chunk-text-2",
                    "chunk_index": 1,
                    "text": "Project Manager Work: security delivery.",
                    "char_count": 40,
                    "source_type": "text",
                    "source_block_ids": ["block-text-3", "block-text-4"],
                    "page_start": 0,
                    "page_end": 0,
                    "asset_ids": [],
                    "quality_flags": [],
                },
            ],
        )

        preview = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/parse-preview"
        )

        self.assertEqual(preview.status_code, 200, preview.text)
        body = preview.json()
        self.assertEqual(len(self.fake_parser.calls), 1)
        self.assertTrue(body["traceable_chunks"])
        self.assertTrue(
            all(chunk["source_type"] == "lightrag_sidecar" for chunk in body["traceable_chunks"])
        )

    def test_parse_preview_plain_text_uses_source_items_with_traceable_chunks(self):
        content = (
            b"2021.02-2025.06\n"
            b"North Security Co.\n"
            b"Project Manager\n"
            b"Work: managed security delivery and acceptance.\n\n"
            b"2015.09-2021.01\n"
            b"Nanjing Product Co.\n"
            b"Engineer and Project Manager\n"
            b"Work: designed Java services and supported releases.\n"
        )
        upload = self.client.post(
            "/v1/knowledge-bases/kb-a/ingestion/uploads",
            files={"file": ("resume.txt", content, "text/plain")},
        )
        document_id = upload.json()["document_id"]

        preview = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/parse-preview"
        )

        self.assertEqual(preview.status_code, 200, preview.text)
        body = preview.json()
        self.assertEqual(body["status"], "preview_ready")
        self.assertEqual(len(self.fake_parser.calls), 0)
        self.assertGreaterEqual(len(body["source_blocks"]), 2)
        self.assertTrue(body["traceable_chunks"])
        self.assertTrue(
            any(mapping["chunk_ids"] for mapping in body["original_view"]["mappings"])
        )

    def test_parse_preview_failure_does_not_fallback_or_allow_indexing(self):
        upload = self._upload_pdf()
        document_id = upload.json()["document_id"]
        self.fake_parser.fail = True

        preview = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/parse-preview"
        )
        confirm = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/confirm-index",
            json={"replace_existing": False},
        )
        store = ProductStore(self.db_path)

        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.json()["task"]["stage"], "parse")
        self.assertEqual(preview.json()["task"]["status"], "failed")
        self.assertEqual(preview.json()["status"], "parse_failed")
        self.assertEqual(len(self.fake_parser.calls), 1)
        self.assertEqual(
            store.get_document_recommendation("kb-a", document_id)["parser"],
            "mineru",
        )
        self.assertEqual(confirm.status_code, 400)
        self.assertEqual(confirm.json()["stage"], "index")
        self.assertEqual(confirm.json()["status"], "failed")

    def test_confirm_index_requires_successful_parse_preview(self):
        upload = self._upload_pdf()
        document_id = upload.json()["document_id"]

        response = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/confirm-index",
            json={"replace_existing": False},
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("parse preview must succeed", response.json()["error"])
        self.assertEqual(response.json()["stage"], "index")
        self.assertIn("elapsed_seconds", response.json())

    def test_confirm_index_does_not_require_preview_chunks_for_lightrag_pipeline(self):
        upload = self._upload_pdf()
        document_id = upload.json()["document_id"]
        store = ProductStore(self.db_path)
        document = store.get_document("kb-a", document_id)
        store.record_document(
            "kb-a",
            document_id,
            "demo.pdf",
            document["source_file"],
            "preview_ready",
            file_size=int(document.get("file_size") or 0),
            mime_type=str(document.get("mime_type") or ""),
            content_hash=str(document.get("content_hash") or ""),
        )
        store.replace_traceable_chunks("kb-a", document_id, [])

        response = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/confirm-index",
            json={"replace_existing": False},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(self.fake_lightrag.insert_calls), 0)
        self.assertEqual(len(self.fake_lightrag.upload_calls), 1)
        self.assertEqual(self.fake_lightrag.upload_calls[0]["filename"], "demo.pdf")
        self.assertEqual(self.fake_lightrag.upload_calls[0]["content_type"], "application/pdf")

    def test_confirm_index_uploads_original_file_to_lightrag_pipeline(self):
        document_id, _ = self._upload_parse_preview()

        response = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/confirm-index",
            json={"replace_existing": False},
        )
        document = ProductStore(self.db_path).get_document("kb-a", document_id)
        source_content = Path(document["source_file"]).read_bytes()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["task"]["stage"], "index_processing")
        self.assertEqual(response.json()["task"]["status"], "running")
        self.assertEqual(response.json()["task"]["user_stage"], "indexing")
        self.assertEqual(len(self.fake_lightrag.insert_calls), 0)
        self.assertEqual(len(self.fake_lightrag.upload_calls), 1)
        self.assertEqual(self.fake_lightrag.upload_calls[0]["filename"], "demo.pdf")
        self.assertEqual(self.fake_lightrag.upload_calls[0]["content"], source_content)
        self.assertEqual(self.fake_lightrag.upload_calls[0]["content_type"], "application/pdf")
        self.assertEqual(self.fake_lightrag.upload_calls[0]["indexing_mode"], "full")
        self.assertEqual(self.fake_lightrag.upload_calls[0]["parser"], "mineru")
        self.assertEqual(document["status"], "indexing")

    def test_confirm_index_waits_for_readable_final_chunks_before_marking_indexed(self):
        document_id, _ = self._upload_parse_preview()
        self.fake_lightrag.track_status = "processed"
        self.fake_lightrag.track_chunks_count = 5

        response = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/confirm-index",
            json={"replace_existing": False},
        )
        document = ProductStore(self.db_path).get_document("kb-a", document_id)

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["task"]["stage"], "index_processing")
        self.assertEqual(response.json()["task"]["status"], "running")
        self.assertEqual(response.json()["task"]["user_stage"], "indexing")
        self.assertNotIn("background indexing is still running", response.json()["task"]["user_message"])
        self.assertEqual(document["status"], "indexing")
        self.assertEqual(document["chunk_count"], 0)

    def test_confirm_index_records_product_message_after_final_chunks_are_ready(self):
        document_id, _ = self._upload_parse_preview()
        self.fake_lightrag.track_status = "processed"
        self.fake_lightrag.track_chunks_count = 5
        self._write_lightrag_final_chunks("kb-a", document_id, count=5)

        response = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/confirm-index",
            json={"replace_existing": False},
        )
        tasks = ProductStore(self.db_path).list_tasks("kb-a")
        stored_task = next(task for task in tasks if task["task_id"] == response.json()["task"]["task_id"])

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["task"]["stage"], "index_completed")
        self.assertEqual(response.json()["task"]["status"], "succeeded")
        self.assertEqual(response.json()["task"]["user_message"], "Document is indexed.")
        self.assertEqual(stored_task["message"], "Document is indexed with 5 final chunks.")
        self.assertNotIn("background indexing is still running", stored_task["message"])
        self.assertNotIn("LightRAG track is processed", stored_task["message"])

    def test_confirm_index_restages_existing_parse_before_upload(self):
        self.fake_parser.write_prefixed_raw_outputs = True
        document_id, _ = self._upload_parse_preview()
        restage_calls = []

        def fake_stage_before_upload(**kwargs):
            restage_calls.append(kwargs)
            self.assertEqual(kwargs["document_name"], "demo.[mineru-P!].pdf")
            self.assertEqual(len(kwargs["content_list"]), 3)
            self.assertTrue(str(kwargs["source_output_dir"]).endswith("auto"))
            return {"status": "staged", "content_list_count": len(kwargs["content_list"])}

        with patch(
            "rag_fusion_api.main.stage_mineru_raw_bundle_for_lightrag",
            side_effect=fake_stage_before_upload,
        ):
            response = self.client.post(
                f"/v1/knowledge-bases/kb-a/documents/{document_id}/confirm-index",
                json={"replace_existing": False},
            )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(restage_calls), 1)
        self.assertEqual(len(self.fake_lightrag.upload_calls), 1)

    def test_confirm_index_uploads_non_ascii_filename_with_stable_lightrag_name(self):
        upload = self._upload_pdf(filename="\u4e2d\u6587\u62a5\u544a.pdf")
        self.assertEqual(upload.status_code, 200)
        document_id = upload.json()["document_id"]
        preview = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/parse-preview"
        )
        self.assertEqual(preview.status_code, 200, preview.text)

        response = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/confirm-index",
            json={"replace_existing": False},
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.fake_lightrag.upload_calls[0]["filename"], f"{document_id}.pdf")

    def test_confirm_index_uploads_long_ascii_filename_with_stable_lightrag_name(self):
        upload = self._upload_pdf(filename="Maturi RK. JAMA Ophthalmol. 2018.pdf")
        self.assertEqual(upload.status_code, 200)
        document_id = upload.json()["document_id"]
        preview = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/parse-preview"
        )
        self.assertEqual(preview.status_code, 200, preview.text)

        response = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/confirm-index",
            json={"replace_existing": False},
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.fake_lightrag.upload_calls[0]["filename"], f"{document_id}.pdf")

    def test_document_list_reconciles_completed_lightrag_index_task(self):
        document_id, _ = self._upload_parse_preview()

        response = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/confirm-index",
            json={"replace_existing": False},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(ProductStore(self.db_path).get_document("kb-a", document_id)["status"], "indexing")

        self.fake_lightrag.track_status = "processed"
        self.fake_lightrag.track_chunks_count = 5
        self._write_lightrag_final_chunks("kb-a", document_id, count=5)
        documents = self.client.get("/v1/knowledge-bases/kb-a/documents")

        self.assertEqual(documents.status_code, 200)
        reconciled = ProductStore(self.db_path).get_document("kb-a", document_id)
        self.assertEqual(reconciled["status"], "indexed")
        self.assertEqual(reconciled["chunk_count"], 5)
        self.assertEqual(documents.json()[0]["status"], "indexed")
        self.assertEqual(documents.json()[0]["chunk_count"], 5)

    def test_scoped_task_poll_reconciles_completed_lightrag_index_task(self):
        document_id, _ = self._upload_parse_preview()

        response = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/confirm-index",
            json={"replace_existing": False},
        )
        task_id = response.json()["task"]["task_id"]
        self.fake_lightrag.track_status = "processed"
        self.fake_lightrag.track_chunks_count = 5
        self._write_lightrag_final_chunks("kb-a", document_id, count=5)
        ProductStore(self.db_path).update_task_status(task_id, "processed")

        polled = self.client.get(f"/v1/knowledge-bases/kb-a/tasks/{task_id}")

        self.assertEqual(polled.status_code, 200)
        store = ProductStore(self.db_path)
        task = next(item for item in store.list_tasks("kb-a") if item["task_id"] == task_id)
        document = store.get_document("kb-a", document_id)
        self.assertEqual(task["status"], "succeeded")
        self.assertEqual(task["stage"], "index_completed")
        self.assertEqual(document["status"], "indexed")
        self.assertEqual(document["chunk_count"], 5)

    def test_document_list_reconciles_failed_lightrag_index_task(self):
        document_id, _ = self._upload_parse_preview()

        response = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/confirm-index",
            json={"replace_existing": False},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(ProductStore(self.db_path).get_document("kb-a", document_id)["status"], "indexing")

        self.fake_lightrag.track_status = "failed"
        documents = self.client.get("/v1/knowledge-bases/kb-a/documents")

        self.assertEqual(documents.status_code, 200)
        reconciled = ProductStore(self.db_path).get_document("kb-a", document_id)
        self.assertEqual(reconciled["status"], "failed")
        self.assertIn("LightRAG", reconciled["last_error"])
        self.assertEqual(documents.json()[0]["status"], "failed")

    def test_confirm_index_ignores_product_traceable_chunks_for_lightrag_pipeline(self):
        document_id, _ = self._upload_parse_preview()
        store = ProductStore(self.db_path)
        store.replace_traceable_chunks(
            "kb-a",
            document_id,
            [
                {
                    "id": "chunk-a",
                    "chunk_index": 0,
                    "text": "Repeated footer",
                    "source_type": "footer",
                    "source_block_ids": ["block-a"],
                },
                {
                    "id": "chunk-b",
                    "chunk_index": 1,
                    "text": "Repeated footer",
                    "source_type": "footer",
                    "source_block_ids": ["block-b"],
                },
            ],
        )

        response = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/confirm-index",
            json={"replace_existing": False},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(self.fake_lightrag.insert_calls), 0)
        self.assertEqual(len(self.fake_lightrag.upload_calls), 1)
        self.assertNotIn(b"Repeated footer", self.fake_lightrag.upload_calls[0]["content"])

    def test_confirm_index_records_elapsed_status(self):
        document_id, _ = self._upload_parse_preview()

        response = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/confirm-index",
            json={"replace_existing": False},
        )

        task = response.json()["task"]
        self.assertEqual(response.status_code, 200)
        self.assertIn("stage", task)
        self.assertIn("status", task)
        self.assertEqual(task["user_stage"], "indexing")
        self.assertIn("elapsed_seconds", task)
        self.assertIn("updated_at", task)
        self.assertIn("error", task)

    def test_confirm_index_records_model_usage_for_lightrag_submission(self):
        document_id, _ = self._upload_parse_preview()

        response = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/confirm-index",
            json={"replace_existing": False},
        )
        usage = self.client.get(
            "/v1/model-usage/summary",
            params={"knowledge_base_id": "kb-a"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(usage.status_code, 200)
        body = usage.json()
        self.assertEqual(body["total_calls"], 1)
        self.assertEqual(body["prompt_tokens"], 21)
        self.assertEqual(body["total_tokens"], 21)
        self.assertEqual(body["cache_miss"], 1)
        self.assertEqual(body["by_operation"]["confirm_index"]["total_calls"], 1)
        self.assertEqual(body["by_model"]["hunyuan-extract"]["total_tokens"], 21)

    def test_confirm_index_without_upstream_usage_is_a_process_event(self):
        document_id, _ = self._upload_parse_preview()

        def upload_without_usage(filename, content, content_type, indexing_mode="full", parser=None):
            from rag_fusion_api.models import SubmitDocumentResult

            self.fake_lightrag.upload_calls.append(
                {
                    "filename": filename,
                    "content": content,
                    "content_type": content_type,
                    "indexing_mode": indexing_mode,
                    "parser": parser,
                }
            )
            return SubmitDocumentResult(
                document_id=filename,
                task_id="track-1",
                raw={"track_id": "track-1"},
            )

        self.fake_lightrag.upload_file = upload_without_usage

        response = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/confirm-index",
            json={"replace_existing": False},
        )
        events = self.client.get(
            "/v1/model-usage/events",
            params={"knowledge_base_id": "kb-a", "operation": "confirm_index"},
        ).json()
        summary = self.client.get(
            "/v1/model-usage/summary",
            params={"knowledge_base_id": "kb-a"},
        ).json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(events[0]["event_kind"], "process")
        self.assertEqual(events[0]["total_tokens"], 0)
        self.assertEqual(summary["total_calls"], 0)
        self.assertGreaterEqual(summary["by_event_kind"]["process"], 1)

    def test_confirm_index_usage_raw_json_tracks_background_index_context(self):
        document_id, _ = self._upload_parse_preview()

        response = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/confirm-index",
            json={"replace_existing": False},
        )
        events = self.client.get(
            "/v1/model-usage/events",
            params={"knowledge_base_id": "kb-a", "operation": "confirm_index"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(events.status_code, 200)
        event = events.json()[0]
        self.assertEqual(event["document_id"], document_id)
        self.assertEqual(event["raw_json"]["task_id"], "track-1")
        self.assertEqual(event["raw_json"]["background_stage"], "index_processing")
        self.assertEqual(event["raw_json"]["knowledge_base_id"], "kb-a")
        self.assertEqual(event["raw_json"]["document_id"], document_id)
        self.assertEqual(event["raw_json"]["index_source"], "lightrag_file_pipeline")
        self.assertEqual(event["raw_json"]["uploaded_filename"], "demo.pdf")
        self.assertEqual(event["raw_json"]["lightrag_upload_filename"], "demo.[mineru-P!].pdf")
        self.assertEqual(event["raw_json"]["process_options"], "P!")
        self.assertEqual(event["raw_json"]["chunking_mode"], "P")
        self.assertEqual(event["raw_json"]["skip_kg"], True)
        self.assertEqual(event["raw_json"]["skip_kg_reason"], "phase1_default")
        self.assertEqual(event["raw_json"]["content_type"], "application/pdf")
        self.assertEqual(event["raw_json"]["indexing_mode"], "full")
        self.assertNotIn("file_sources", event["raw_json"])
        self.assertNotIn("source_traceable_chunk_ids", event["raw_json"])

    def test_confirm_index_usage_tracks_actual_image_analysis_process_options(self):
        self.fake_lightrag.analyze_images = True
        document_id, _ = self._upload_parse_preview()

        response = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/confirm-index",
            json={"replace_existing": False},
        )
        events = self.client.get(
            "/v1/model-usage/events",
            params={"knowledge_base_id": "kb-a", "operation": "confirm_index"},
        )

        self.assertEqual(response.status_code, 200)
        event = events.json()[0]
        self.assertEqual(event["raw_json"]["lightrag_upload_filename"], "demo.[mineru-Pi!].pdf")
        self.assertEqual(event["raw_json"]["process_options"], "Pi!")
        self.assertEqual(event["raw_json"]["chunking_mode"], "P")
        self.assertEqual(event["raw_json"]["analyze_images"], True)

    def test_confirm_index_records_index_pipeline_event(self):
        document_id, _ = self._upload_parse_preview()

        response = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/confirm-index",
            json={"replace_existing": False},
        )
        events = self.client.get(
            "/v1/model-usage/events",
            params={"knowledge_base_id": "kb-a", "operation": "index_event"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(events.status_code, 200)
        event = events.json()[0]
        self.assertEqual(event["document_id"], document_id)
        self.assertEqual(event["event_kind"], "process")
        self.assertEqual(
            event["correlation_id"],
            ProductStore(self.db_path).get_document("kb-a", document_id)["correlation_id"],
        )
        self.assertEqual(event["task_id"], "track-1")
        self.assertEqual(event["raw_json"]["event_stage"], "submitted")
        self.assertEqual(event["raw_json"]["track_id"], "track-1")
        self.assertEqual(event["raw_json"]["token_scope"], "process_event")

    def test_confirm_index_records_failed_model_usage_when_lightrag_submission_fails(self):
        document_id, _ = self._upload_parse_preview()
        self.fake_lightrag.fail_insert = True

        response = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/confirm-index",
            json={"replace_existing": False},
        )
        usage = self.client.get(
            "/v1/model-usage/summary",
            params={"knowledge_base_id": "kb-a"},
        )
        events = self.client.get(
            "/v1/model-usage/events",
            params={"knowledge_base_id": "kb-a", "operation": "confirm_index"},
        )

        self.assertEqual(response.status_code, 502)
        self.assertEqual(usage.status_code, 200)
        self.assertEqual(events.status_code, 200)
        body = usage.json()
        self.assertEqual(body["total_calls"], 0)
        self.assertEqual(events.json()[0]["event_kind"], "process")
        self.assertEqual(events.json()[0]["status"], "failed")
        self.assertEqual(body["total_tokens"], 0)
        self.assertNotIn("confirm_index", body["by_operation"])

    def test_confirm_index_requires_rebuild_when_lightrag_processed_duplicate_exists_without_replace(self):
        document_id, _ = self._upload_parse_preview()
        self.fake_lightrag.upload_error_messages = [
            "LightRAG HTTP 409: {\"detail\":\"Document storage already contains "
            "'doc-123.[mineru-P!].pdf' (Status: processed). Delete the existing "
            "record before re-uploading.\"}"
        ]

        response = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/confirm-index",
            json={"replace_existing": False},
        )
        document = ProductStore(self.db_path).get_document("kb-a", document_id)

        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["stage"], "rebuild_required")
        self.assertEqual(response.json()["rebuild_required"], True)
        self.assertEqual(document["status"], "preview_ready")
        self.assertEqual(len(self.fake_lightrag.upload_calls), 0)
        self.assertEqual(len(self.fake_lightrag.delete_calls), 0)

    def test_confirm_index_replace_refuses_legacy_destructive_preview_replacement(self):
        self.fake_parser.write_prefixed_raw_outputs = True
        document_id, _ = self._upload_parse_preview()
        self.fake_lightrag.upload_error_messages = [
            "LightRAG HTTP 409: {\"detail\":\"Document storage already contains "
            "'doc-123.[mineru-P!].pdf' (Status: processed). Delete the existing "
            "record before re-uploading.\"}"
        ]
        self.fake_lightrag.documents = [
            {
                "id": "doc-old",
                "file_path": "demo.pdf",
                "metadata": {"source_file": "demo.[mineru-P!].pdf"},
            }
        ]
        restage_delete_counts = []

        def fake_stage_after_delete(**kwargs):
            restage_delete_counts.append(len(self.fake_lightrag.delete_calls))
            self.assertEqual(kwargs["document_name"], "demo.[mineru-P!].pdf")
            self.assertEqual(len(kwargs["content_list"]), 3)
            self.assertTrue(str(kwargs["source_output_dir"]).endswith("auto"))
            return {"status": "staged", "content_list_count": len(kwargs["content_list"])}

        with patch(
            "rag_fusion_api.main.stage_mineru_raw_bundle_for_lightrag",
            side_effect=fake_stage_after_delete,
        ):
            response = self.client.post(
                f"/v1/knowledge-bases/kb-a/documents/{document_id}/confirm-index",
                json={"replace_existing": True},
            )
        document = ProductStore(self.db_path).get_document("kb-a", document_id)

        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["stage"], "rebuild_required")
        self.assertEqual(document["status"], "preview_ready")
        self.assertEqual(self.fake_lightrag.delete_calls, [])
        self.assertEqual(restage_delete_counts, [])
        self.assertEqual(len(self.fake_lightrag.upload_calls), 0)

    def test_confirm_index_replace_reindexes_product_indexed_document(self):
        self.fake_parser.write_prefixed_raw_outputs = True
        document_id, _ = self._upload_parse_preview()
        store = ProductStore(self.db_path)
        document = store.get_document("kb-a", document_id)
        store.update_document_index_state("kb-a", document_id, "indexed", chunk_count=4)
        self.fake_lightrag.upload_error_messages = [
            "LightRAG HTTP 409: {\"detail\":\"Document storage already contains "
            "'doc-123.[mineru-P!].pdf' (Status: processed). Delete the existing "
            "record before re-uploading.\"}"
        ]
        self.fake_lightrag.documents = [
            {
                "id": "doc-old",
                "file_path": "demo.pdf",
                "metadata": {"source_file": "demo.[mineru-P!].pdf"},
            }
        ]

        response = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/confirm-index",
            json={"replace_existing": True},
        )
        updated = ProductStore(self.db_path).get_document("kb-a", document_id)

        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(response.json()["stage"], "waiting_upstream_delete")
        self.assertEqual(updated["status"], "indexed")
        self.assertTrue(updated["is_active"])
        self.assertEqual(self.fake_lightrag.delete_calls[0]["doc_ids"], ["doc-old"])
        self.assertEqual(len(self.fake_lightrag.upload_calls), 0)

    def test_confirm_index_replace_refuses_failed_document_destructive_replacement(self):
        self.fake_parser.write_prefixed_raw_outputs = True
        document_id, _ = self._upload_parse_preview()
        store = ProductStore(self.db_path)
        store.update_document_index_state("kb-a", document_id, "failed", last_error="previous failure")
        self.fake_lightrag.upload_error_messages = [
            "LightRAG HTTP 409: {\"detail\":\"Document storage already contains "
            "'doc-123.[mineru-P!].pdf' (Status: failed). Delete the existing "
            "record before re-uploading.\"}"
        ]
        self.fake_lightrag.documents = [
            {
                "id": "doc-old",
                "file_path": "demo.pdf",
                "metadata": {"source_file": "demo.[mineru-P!].pdf"},
            }
        ]

        response = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/confirm-index",
            json={"replace_existing": True},
        )
        updated = ProductStore(self.db_path).get_document("kb-a", document_id)

        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["stage"], "rebuild_required")
        self.assertEqual(updated["status"], "failed")
        self.assertEqual(self.fake_lightrag.delete_calls, [])
        self.assertEqual(len(self.fake_lightrag.upload_calls), 0)

    def test_confirm_index_skips_already_indexed_document_without_lightrag_call(self):
        document_id, _ = self._upload_parse_preview()
        store = ProductStore(self.db_path)
        document = store.get_document("kb-a", document_id)
        store.record_document(
            "kb-a",
            document_id,
            document["title"],
            document["source_file"],
            "indexed",
            file_size=int(document.get("file_size") or 0),
            mime_type=str(document.get("mime_type") or ""),
            content_hash=str(document.get("content_hash") or ""),
        )

        second = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{document_id}/confirm-index",
            json={"replace_existing": False},
        )

        self.assertEqual(second.status_code, 200)
        self.assertEqual(len(self.fake_lightrag.insert_calls), 0)
        self.assertEqual(len(self.fake_lightrag.upload_calls), 0)
        self.assertEqual(second.json()["task"]["stage"], "index_skipped")
        self.assertEqual(second.json()["task"]["status"], "skipped")

    def test_confirm_index_replacement_requires_workspace_rebuild_when_delete_unavailable(self):
        self.fake_lightrag.delete_document = None
        old_doc = self._upload_pdf(b"%PDF-1.4\nold\n").json()["document_id"]
        store = ProductStore(self.db_path)
        store.record_document(
            "kb-a",
            old_doc,
            "demo.pdf",
            "demo.pdf",
            "indexed",
            content_hash="same-hash",
        )
        new_doc = "replacement-demo.pdf"
        store.record_document(
            "kb-a",
            new_doc,
            "replacement-demo.pdf",
            "replacement-demo.pdf",
            "preview_ready",
            content_hash="same-hash",
        )
        store.save_document_profile(
            "kb-a",
            new_doc,
            {"file_type": "pdf"},
            {"parser": "mineru", "parse_method": "auto", "indexing_mode": "quick"},
        )
        store.replace_source_blocks(
            "kb-a",
            new_doc,
            [{"id": "block-1", "block_index": 0, "block_type": "text", "text": "new"}],
        )
        store.replace_traceable_chunks(
            "kb-a",
            new_doc,
            [{"id": "chunk-1", "chunk_index": 0, "text": "new", "source_type": "text", "source_block_ids": ["block-1"]}],
        )

        response = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{new_doc}/confirm-index",
            json={"replace_existing": True},
        )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["status"], "rebuild_required")
        self.assertTrue(response.json()["rebuild_required"])

    def test_citation_source_returns_chunk_blocks_and_table_asset(self):
        document_id, _ = self._upload_parse_preview()
        store = ProductStore(self.db_path)
        table_chunk = [
            chunk
            for chunk in store.list_traceable_chunks("kb-a", document_id)
            if chunk["source_type"] == "lightrag_sidecar"
        ][0]
        query = store.record_query(
            "kb-a",
            "What does the table report?",
            "The table reports the indexed values [E1].",
            "hybrid",
            [
                {
                    "document_id": document_id,
                    "chunk_id": table_chunk["id"],
                    "snippet": table_chunk["text"],
                    "score": 0.9,
                }
            ],
        )
        citation = store.list_citations(query["id"])[0]

        response = self.client.get(
            f"/v1/knowledge-bases/kb-a/citations/{citation['id']}/source"
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["citation_id"], citation["id"])
        self.assertEqual(body["chunk"]["id"], table_chunk["id"])
        sidecar_source_blocks = [
            block for block in body["source_blocks"] if block["block_type"] == "lightrag_sidecar"
        ]
        self.assertTrue(sidecar_source_blocks)
        self.assertIn(sidecar_source_blocks[0]["id"], body["preview"]["highlight_block_ids"])
        table_assets = [asset for asset in body["assets"] if asset["asset_type"] == "table"]
        self.assertTrue(table_assets)
        self.assertEqual(table_assets[0]["table"]["rows"][0][0]["text"], "A")

    def test_query_maps_lightrag_file_source_chunk_to_traceable_source(self):
        document_id, _ = self._upload_parse_preview()
        store = ProductStore(self.db_path)
        table_chunk = [
            chunk
            for chunk in store.list_traceable_chunks("kb-a", document_id)
            if chunk["source_type"] == "lightrag_sidecar"
        ][0]
        self.fake_lightrag.query_citation = {
            "document_id": f"kb-a/{document_id}#chunk-{table_chunk['chunk_index']}",
            "chunk_id": "lightrag-internal-chunk-id",
            "snippet": table_chunk["text"],
            "score": 0.87,
        }

        query = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "what is in the table", "mode": "hybrid", "top_k": 3},
        )
        citation = query.json()["citations"][0]
        citation_id = citation["citation_id"]
        source = self.client.get(
            f"/v1/knowledge-bases/kb-a/citations/{citation_id}/source"
        )

        self.assertEqual(query.status_code, 200, query.text)
        self.assertEqual(citation["document_id"], f"kb-a/{document_id}#chunk-{table_chunk['chunk_index']}")
        self.assertEqual(citation["chunk_id"], "lightrag-internal-chunk-id")
        self.assertEqual(citation["source_block_ids"], table_chunk["source_block_ids"])
        self.assertEqual(citation["source_type"], "lightrag_sidecar")
        self.assertEqual(source.status_code, 200, source.text)
        self.assertEqual(source.json()["chunk"]["id"], table_chunk["id"])
        self.assertEqual(source.json()["preview"]["hit_text"], table_chunk["text"])

    def test_query_maps_lightrag_basename_file_source_to_traceable_source(self):
        document_id, _ = self._upload_parse_preview()
        store = ProductStore(self.db_path)
        table_chunk = [
            chunk
            for chunk in store.list_traceable_chunks("kb-a", document_id)
            if chunk["source_type"] == "lightrag_sidecar"
        ][0]
        self.fake_lightrag.query_citation = {
            "document_id": f"{document_id}#chunk-{table_chunk['chunk_index']}",
            "chunk_id": "lightrag-internal-chunk-id",
            "snippet": table_chunk["text"],
            "score": 0.87,
        }

        query = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "what is in the table", "mode": "hybrid", "top_k": 3},
        )
        citation = query.json()["citations"][0]
        citation_id = citation["citation_id"]
        source = self.client.get(
            f"/v1/knowledge-bases/kb-a/citations/{citation_id}/source"
        )

        self.assertEqual(query.status_code, 200, query.text)
        self.assertEqual(citation["document_id"], f"{document_id}#chunk-{table_chunk['chunk_index']}")
        self.assertEqual(citation["chunk_id"], "lightrag-internal-chunk-id")
        self.assertEqual(citation["source_block_ids"], table_chunk["source_block_ids"])
        self.assertEqual(source.status_code, 200, source.text)
        self.assertEqual(source.json()["chunk"]["id"], table_chunk["id"])
        self.assertEqual(source.json()["preview"]["hit_text"], table_chunk["text"])

    def test_query_maps_lightrag_filename_chunk_source_to_traceable_source(self):
        document_id, _ = self._upload_parse_preview()
        store = ProductStore(self.db_path)
        table_chunk = [
            chunk
            for chunk in store.list_traceable_chunks("kb-a", document_id)
            if chunk["source_type"] == "lightrag_sidecar"
        ][0]
        self.fake_lightrag.query_citation = {
            "document_id": f"demo.pdf#page=1#chunk={table_chunk['id']}",
            "chunk_id": "lightrag-internal-chunk-id",
            "snippet": table_chunk["text"],
            "score": 0.87,
        }

        query = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "what is in the table", "mode": "hybrid", "top_k": 3},
        )
        citation = query.json()["citations"][0]
        source = self.client.get(
            f"/v1/knowledge-bases/kb-a/citations/{citation['citation_id']}/source"
        )

        self.assertEqual(query.status_code, 200, query.text)
        self.assertEqual(citation["source_block_ids"], table_chunk["source_block_ids"])
        self.assertEqual(citation["source_type"], "lightrag_sidecar")
        self.assertEqual(source.status_code, 200, source.text)
        self.assertEqual(source.json()["document_id"], document_id)
        self.assertEqual(source.json()["chunk"]["id"], table_chunk["id"])

    def test_query_file_source_mapping_wins_when_lightrag_chunk_id_collides(self):
        first_document_id, _ = self._upload_parse_preview()
        second_upload = self._upload_pdf(b"%PDF-1.4\nsecond\n")
        second_document_id = second_upload.json()["document_id"]
        second_preview = self.client.post(
            f"/v1/knowledge-bases/kb-a/documents/{second_document_id}/parse-preview"
        )
        self.assertEqual(second_preview.status_code, 200)
        store = ProductStore(self.db_path)
        first_table_chunk = [
            chunk
            for chunk in store.list_traceable_chunks("kb-a", first_document_id)
            if chunk["source_type"] == "lightrag_sidecar"
        ][0]
        second_table_chunk = [
            chunk
            for chunk in store.list_traceable_chunks("kb-a", second_document_id)
            if chunk["source_type"] == "lightrag_sidecar"
        ][0]
        self.assertEqual(first_table_chunk["id"], second_table_chunk["id"])
        self.fake_lightrag.query_citation = {
            "document_id": f"kb-a/{first_document_id}#chunk-{first_table_chunk['chunk_index']}",
            "chunk_id": second_table_chunk["id"],
            "snippet": first_table_chunk["text"],
            "score": 0.87,
        }

        query = self.client.post(
            "/v1/knowledge-bases/kb-a/query",
            json={"question": "what is in the first table", "mode": "hybrid", "top_k": 3},
        )
        citation = query.json()["citations"][0]
        source = self.client.get(
            f"/v1/knowledge-bases/kb-a/citations/{citation['citation_id']}/source"
        )

        self.assertEqual(query.status_code, 200, query.text)
        self.assertEqual(
            citation["document_id"],
            f"kb-a/{first_document_id}#chunk-{first_table_chunk['chunk_index']}",
        )
        self.assertEqual(citation["chunk_id"], second_table_chunk["id"])
        self.assertEqual(source.status_code, 200, source.text)
        self.assertEqual(source.json()["document_id"], first_document_id)
        self.assertEqual(source.json()["chunk"]["id"], first_table_chunk["id"])


if __name__ == "__main__":
    unittest.main()
