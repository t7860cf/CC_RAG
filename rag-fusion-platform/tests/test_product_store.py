import sys
import sqlite3
import tempfile
import unittest
from pathlib import Path


API_DIR = Path(__file__).resolve().parents[1] / "apps" / "api"
sys.path.insert(0, str(API_DIR))

from rag_fusion_api.store import ProductStore


class ProductStoreTest(unittest.TestCase):
    def test_document_versions_default_to_one_active_version(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProductStore(Path(temp_dir) / "product.sqlite3")
            document = store.record_document(
                "kb-a",
                "doc-1",
                "demo.pdf",
                "demo.pdf",
                "indexed",
            )

            active = store.list_active_documents("kb-a")

        self.assertEqual(document["version_group_id"], "doc-1")
        self.assertEqual(document["version_number"], 1)
        self.assertTrue(document["is_active"])
        self.assertIsNone(document["deleted_at"])
        self.assertEqual([item["id"] for item in active], ["doc-1"])

    def test_active_document_list_excludes_inactive_superseded_and_deleted_versions(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProductStore(Path(temp_dir) / "product.sqlite3")
            store.record_document("kb-a", "doc-active", "a.pdf", "a.pdf", "indexed")
            store.record_document(
                "kb-a",
                "doc-next",
                "a.pdf",
                "a-v2.pdf",
                "indexed",
                version_group_id="doc-active",
                version_number=2,
                is_active=False,
                supersedes_document_id="doc-active",
            )
            store.record_document("kb-a", "doc-old", "old.pdf", "old.pdf", "superseded")
            store.record_document("kb-a", "doc-deleted", "gone.pdf", "gone.pdf", "deleted")
            store.soft_delete_document("kb-a", "doc-deleted")

            active = store.list_active_documents("kb-a")

        self.assertEqual([item["id"] for item in active], ["doc-active"])

    def test_lifecycle_operation_creation_is_idempotent(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProductStore(Path(temp_dir) / "product.sqlite3")
            first = store.create_lifecycle_operation(
                operation_type="document_replace",
                knowledge_base_id="kb-a",
                document_id="doc-old",
                replacement_document_id="doc-new",
                idempotency_key="replace:kb-a:doc-old:hash-new",
            )
            second = store.create_lifecycle_operation(
                operation_type="document_replace",
                knowledge_base_id="kb-a",
                document_id="doc-old",
                replacement_document_id="doc-new",
                idempotency_key="replace:kb-a:doc-old:hash-new",
            )

        self.assertEqual(first["id"], second["id"])
        self.assertEqual(first["status"], "pending")
        self.assertEqual(first["stage"], "pending")
        self.assertEqual(first["attempt"], 1)
        self.assertEqual(first["snapshot_json"], {})
        self.assertEqual(first["result_json"], {})

    def test_lifecycle_operation_can_be_updated_and_read_after_reopen(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "product.sqlite3"
            store = ProductStore(db_path)
            operation = store.create_lifecycle_operation(
                operation_type="document_replace",
                knowledge_base_id="kb-a",
                document_id="doc-old",
                replacement_document_id="doc-new",
                idempotency_key="replace:kb-a:doc-old:doc-new",
                snapshot_json={"upstream_doc_ids": ["upstream-old"]},
            )

            store.update_lifecycle_operation(
                operation["id"],
                status="running",
                stage="waiting_upstream_delete",
                result_json={"delete_status": "deletion_started"},
            )
            reopened = ProductStore(db_path)
            updated = reopened.get_lifecycle_operation(operation["id"])

        self.assertEqual(updated["status"], "running")
        self.assertEqual(updated["stage"], "waiting_upstream_delete")
        self.assertEqual(updated["snapshot_json"]["upstream_doc_ids"], ["upstream-old"])
        self.assertEqual(updated["result_json"]["delete_status"], "deletion_started")

    def test_activate_replacement_switches_exactly_one_active_version(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProductStore(Path(temp_dir) / "product.sqlite3")
            store.record_document("kb-a", "doc-old", "demo.pdf", "old.pdf", "indexed")
            store.record_document(
                "kb-a",
                "doc-new",
                "demo.pdf",
                "new.pdf",
                "indexed",
                version_group_id="doc-old",
                version_number=2,
                is_active=False,
                supersedes_document_id="doc-old",
            )

            store.activate_replacement("kb-a", "doc-old", "doc-new")
            old_document = store.get_document("kb-a", "doc-old")
            new_document = store.get_document("kb-a", "doc-new")
            active = store.list_active_documents("kb-a")

        self.assertEqual(old_document["status"], "superseded")
        self.assertFalse(old_document["is_active"])
        self.assertEqual(new_document["status"], "indexed")
        self.assertTrue(new_document["is_active"])
        self.assertEqual([item["id"] for item in active], ["doc-new"])

    def test_duplicate_lookup_prefers_active_version_over_failed_candidate(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProductStore(Path(temp_dir) / "product.sqlite3")
            store.record_document(
                "kb-a",
                "doc-active",
                "demo.pdf",
                "active.pdf",
                "indexed",
                content_hash="same-hash",
            )
            store.record_document(
                "kb-a",
                "doc-failed",
                "demo.pdf",
                "failed.pdf",
                "failed",
                content_hash="same-hash",
                version_group_id="doc-active",
                version_number=2,
                is_active=False,
                supersedes_document_id="doc-active",
            )

            duplicate = store.find_duplicate_document("kb-a", "same-hash", "")

        self.assertEqual(duplicate["id"], "doc-active")

    def test_legacy_documents_gain_lifecycle_defaults_on_reopen(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "product.sqlite3"
            store = ProductStore(db_path)
            store.record_document("kb-a", "doc-1", "demo.pdf", "demo.pdf", "indexed")

            reopened = ProductStore(db_path)
            document = reopened.get_document("kb-a", "doc-1")

        self.assertEqual(document["version_group_id"], "doc-1")
        self.assertEqual(document["version_number"], 1)
        self.assertTrue(document["is_active"])

    def test_knowledge_base_persists_after_reopen(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "product.sqlite3"

            store = ProductStore(db_path)
            created = store.ensure_knowledge_base("kb-a", name="Knowledge A")

            reopened = ProductStore(db_path)
            items = reopened.list_knowledge_bases()

        self.assertEqual(created["id"], "kb-a")
        self.assertEqual(items, [created])

    def test_document_and_task_are_recorded_for_text_submission(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProductStore(Path(temp_dir) / "product.sqlite3")
            store.ensure_knowledge_base("kb-a", name="Knowledge A")

            document = store.record_document(
                knowledge_base_id="kb-a",
                document_id="kb-a/demo.txt",
                title="demo.txt",
                source_file="kb-a/demo.txt",
                status="submitted",
            )
            task = store.record_task(
                task_id="insert-1",
                knowledge_base_id="kb-a",
                document_id="kb-a/demo.txt",
                status="submitted",
                stage="ingestion",
            )

            documents = store.list_documents("kb-a")
            tasks = store.list_tasks()

        self.assertEqual(documents, [document])
        self.assertEqual(tasks, [task])

    def test_ingestion_correlation_survives_document_and_task_updates(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "product.sqlite3"
            store = ProductStore(db_path)
            store.record_document(
                "kb-a",
                "doc-1",
                "demo.pdf",
                "demo.pdf",
                "uploaded",
                correlation_id="corr-ingest-1",
            )
            store.record_task(
                "task-1",
                "kb-a",
                "doc-1",
                "running",
                "indexing",
                correlation_id="corr-ingest-1",
            )

            store.record_document(
                "kb-a",
                "doc-1",
                "demo.pdf",
                "demo.pdf",
                "indexed",
            )
            store.update_task_status("task-1", "succeeded")
            reopened = ProductStore(db_path)
            document = reopened.get_document("kb-a", "doc-1")
            task = reopened.list_tasks("kb-a")[0]

        self.assertEqual(document["correlation_id"], "corr-ingest-1")
        self.assertEqual(task["correlation_id"], "corr-ingest-1")

    def test_task_status_update_is_visible_in_task_and_document_lists(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProductStore(Path(temp_dir) / "product.sqlite3")
            store.ensure_knowledge_base("kb-a", name="Knowledge A")
            store.record_document("kb-a", "doc-1", "Doc 1", "doc-1.txt", "submitted")
            store.record_task("task-1", "kb-a", "doc-1", "submitted", "ingestion")

            updated = store.update_task_status("task-1", "processed")
            document = store.list_documents("kb-a")[0]

        self.assertEqual(updated["status"], "processed")
        self.assertEqual(updated["task_id"], "task-1")
        self.assertEqual(document["status"], "processed")

    def test_query_and_citations_are_recorded(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProductStore(Path(temp_dir) / "product.sqlite3")
            store.ensure_knowledge_base("kb-a", name="Knowledge A")

            query = store.record_query(
                knowledge_base_id="kb-a",
                question="What is RAG Fusion?",
                answer="A product RAG platform.",
                mode="hybrid",
                query_id="query-explicit",
                correlation_id="corr-query-1",
                citations=[
                    {
                        "document_id": "doc-1",
                        "chunk_id": "chunk-1",
                        "title": "Doc 1",
                        "snippet": "RAG Fusion",
                        "score": 0.8,
                    }
                ],
            )
            queries = store.list_queries("kb-a")

        self.assertEqual(len(queries), 1)
        self.assertEqual(queries[0]["id"], query["id"])
        self.assertEqual(queries[0]["citation_count"], 1)
        self.assertEqual(query["id"], "query-explicit")
        self.assertEqual(query["correlation_id"], "corr-query-1")

    def test_query_citations_keep_insertion_order(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProductStore(Path(temp_dir) / "product.sqlite3")
            store.ensure_knowledge_base("kb-a", name="Knowledge A")

            query = store.record_query(
                knowledge_base_id="kb-a",
                question="Which chunks?",
                answer="Two chunks.",
                mode="hybrid",
                citations=[
                    {"document_id": "doc-1", "chunk_id": "chunk-text-2", "snippet": "second"},
                    {"document_id": "doc-1", "chunk_id": "chunk-text-1", "snippet": "first"},
                ],
            )
            citations = store.list_citations(query["id"])

        self.assertEqual([item["chunk_id"] for item in citations], ["chunk-text-2", "chunk-text-1"])

    def test_model_usage_records_and_summarizes_by_operation_and_model(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProductStore(Path(temp_dir) / "product.sqlite3")

            first = store.record_model_usage(
                provider="lightrag",
                model="upstream-default",
                operation="query",
                status="succeeded",
                prompt_tokens=10,
                completion_tokens=5,
                cache_hit=False,
                workspace="kb_workspace",
                knowledge_base_id="kb-a",
                document_id="doc-1",
                chunk_id="chunk-1",
                elapsed_seconds=1.25,
                raw_json={"usage": {"prompt_tokens": 10}},
            )
            store.record_model_usage(
                provider="lightrag",
                model="upstream-default",
                operation="confirm_index",
                status="succeeded",
                prompt_tokens=7,
                completion_tokens=0,
                cache_hit=True,
                knowledge_base_id="kb-a",
            )
            store.record_model_usage(
                provider="lightrag",
                model="other-model",
                operation="query",
                status="succeeded",
                prompt_tokens=100,
                completion_tokens=50,
                cache_hit=False,
                knowledge_base_id="kb-b",
            )

            rows = store.list_model_usage("kb-a")
            summary = store.summarize_model_usage(
                knowledge_base_id="kb-a",
                date=first["created_at"][:10],
            )

        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["total_tokens"], 15)
        self.assertEqual(rows[0]["raw_json"], {"usage": {"prompt_tokens": 10}})
        self.assertEqual(summary["total_calls"], 2)
        self.assertEqual(summary["prompt_tokens"], 17)
        self.assertEqual(summary["completion_tokens"], 5)
        self.assertEqual(summary["total_tokens"], 22)
        self.assertEqual(summary["cache_hit"], 1)
        self.assertEqual(summary["cache_miss"], 1)
        self.assertEqual(summary["last_event_at"], rows[-1]["created_at"])
        self.assertEqual(summary["by_operation"]["query"]["total_tokens"], 15)
        self.assertEqual(summary["by_model"]["upstream-default"]["total_calls"], 2)

    def test_model_usage_source_event_id_prevents_duplicate_imports(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProductStore(Path(temp_dir) / "product.sqlite3")

            first = store.record_model_usage(
                provider="openai-compatible",
                model="embedding-v4",
                operation="embeddings",
                status="succeeded",
                prompt_tokens=9,
                total_tokens=9,
                workspace="kb_workspace",
                knowledge_base_id="kb-a",
                source_event_id="audit:abc123",
            )
            second = store.record_model_usage(
                provider="openai-compatible",
                model="embedding-v4",
                operation="embeddings",
                status="succeeded",
                prompt_tokens=9,
                total_tokens=9,
                workspace="kb_workspace",
                knowledge_base_id="kb-a",
                document_id="doc-1",
                raw_json={"attribution_task_id": "task-1"},
                source_event_id="audit:abc123",
            )

            rows = store.list_model_usage("kb-a")
            summary = store.summarize_model_usage("kb-a", first["created_at"][:10])

        self.assertEqual(first["id"], second["id"])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["source_event_id"], "audit:abc123")
        self.assertEqual(rows[0]["document_id"], "doc-1")
        self.assertEqual(rows[0]["raw_json"]["attribution_task_id"], "task-1")
        self.assertEqual(summary["total_calls"], 1)
        self.assertEqual(summary["total_tokens"], 9)

    def test_model_usage_old_database_adds_source_event_id_before_index(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "product.sqlite3"
            connection = sqlite3.connect(db_path)
            try:
                connection.executescript(
                    """
                    CREATE TABLE model_usage (
                        id TEXT PRIMARY KEY,
                        created_at TEXT NOT NULL,
                        provider TEXT NOT NULL,
                        model TEXT NOT NULL,
                        operation TEXT NOT NULL,
                        status TEXT NOT NULL,
                        prompt_tokens INTEGER NOT NULL DEFAULT 0,
                        completion_tokens INTEGER NOT NULL DEFAULT 0,
                        total_tokens INTEGER NOT NULL DEFAULT 0,
                        cache_hit INTEGER NOT NULL DEFAULT 0,
                        workspace TEXT NOT NULL DEFAULT '',
                        knowledge_base_id TEXT,
                        document_id TEXT,
                        chunk_id TEXT,
                        elapsed_seconds REAL NOT NULL DEFAULT 0,
                        error_message TEXT,
                        raw_json TEXT NOT NULL DEFAULT '{}'
                    );
                    """
                )
            finally:
                connection.close()

            store = ProductStore(db_path)
            row = store.record_model_usage(
                provider="openai-compatible",
                model="embedding-v4",
                operation="embeddings",
                status="succeeded",
                total_tokens=3,
                source_event_id="audit:migrated",
            )

        self.assertEqual(row["source_event_id"], "audit:migrated")

    def test_legacy_usage_migration_does_not_count_process_events_as_model_calls(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "product.sqlite3"
            connection = sqlite3.connect(db_path)
            try:
                connection.executescript(
                    """
                    CREATE TABLE model_usage (
                        id TEXT PRIMARY KEY,
                        created_at TEXT NOT NULL,
                        provider TEXT NOT NULL,
                        model TEXT NOT NULL,
                        operation TEXT NOT NULL,
                        status TEXT NOT NULL,
                        prompt_tokens INTEGER NOT NULL DEFAULT 0,
                        completion_tokens INTEGER NOT NULL DEFAULT 0,
                        total_tokens INTEGER NOT NULL DEFAULT 0,
                        cache_hit INTEGER NOT NULL DEFAULT 0,
                        workspace TEXT NOT NULL DEFAULT '',
                        knowledge_base_id TEXT,
                        document_id TEXT,
                        chunk_id TEXT,
                        elapsed_seconds REAL NOT NULL DEFAULT 0,
                        error_message TEXT,
                        raw_json TEXT NOT NULL DEFAULT '{}'
                    );
                    INSERT INTO model_usage (
                        id, created_at, provider, model, operation, status,
                        total_tokens, knowledge_base_id
                    ) VALUES
                        ('legacy-query', '2026-07-17T01:00:00+00:00', 'lightrag', 'unknown',
                         'query_data', 'succeeded', 0, 'kb-a'),
                        ('legacy-embedding', '2026-07-17T01:01:00+00:00', 'openai-compatible',
                         'embedding-v4', 'embeddings', 'succeeded', 9, 'kb-a');
                    """
                )
                connection.commit()
            finally:
                connection.close()

            store = ProductStore(db_path)
            rows = {row["operation"]: row for row in store.list_model_usage("kb-a")}
            summary = store.summarize_model_usage("kb-a", "2026-07-17")

        self.assertEqual(rows["query_data"]["event_kind"], "process")
        self.assertEqual(rows["embeddings"]["event_kind"], "model_call")
        self.assertEqual(summary["total_events"], 2)
        self.assertEqual(summary["total_calls"], 1)
        self.assertEqual(summary["total_tokens"], 9)

    def test_model_usage_correlates_operation_context_and_preserves_legacy_defaults(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProductStore(Path(temp_dir) / "product.sqlite3")
            legacy = store.record_model_usage(
                provider="product",
                model="process",
                operation="upload",
                status="succeeded",
            )
            correlated = store.record_model_usage(
                provider="lightrag",
                model="embedding-v4",
                operation="embeddings",
                status="succeeded",
                event_kind="model_call",
                stage="index_embedding",
                lifecycle_operation_id="op-1",
                task_id="task-1",
                query_id="query-1",
                correlation_id="corr-1",
                parent_event_id="usage-parent",
                attempt=2,
                attribution_method="explicit",
            )

            rows = store.list_model_usage()

        self.assertEqual(legacy["event_kind"], "model_call")
        self.assertEqual(legacy["attribution_method"], "explicit")
        self.assertEqual(correlated["stage"], "index_embedding")
        self.assertEqual(correlated["lifecycle_operation_id"], "op-1")
        self.assertEqual(correlated["task_id"], "task-1")
        self.assertEqual(correlated["query_id"], "query-1")
        self.assertEqual(correlated["correlation_id"], "corr-1")
        self.assertEqual(correlated["parent_event_id"], "usage-parent")
        self.assertEqual(correlated["attempt"], 2)
        self.assertEqual(len(rows), 2)

    def test_duplicate_source_event_enriches_attribution_without_double_counting(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProductStore(Path(temp_dir) / "product.sqlite3")
            first = store.record_model_usage(
                provider="openai-compatible",
                model="embedding-v4",
                operation="embeddings",
                status="succeeded",
                total_tokens=11,
                source_event_id="audit:enrich",
                attribution_method="unobservable",
            )
            second = store.record_model_usage(
                provider="openai-compatible",
                model="embedding-v4",
                operation="embeddings",
                status="succeeded",
                total_tokens=11,
                source_event_id="audit:enrich",
                knowledge_base_id="kb-a",
                document_id="doc-1",
                task_id="task-1",
                correlation_id="corr-1",
                attribution_method="window_inferred",
            )
            summary = store.summarize_model_usage("kb-a", first["created_at"][:10])

        self.assertEqual(first["id"], second["id"])
        self.assertEqual(second["task_id"], "task-1")
        self.assertEqual(second["correlation_id"], "corr-1")
        self.assertEqual(second["attribution_method"], "window_inferred")
        self.assertEqual(summary["total_calls"], 1)
        self.assertEqual(summary["total_tokens"], 11)

    def test_existing_data_keeps_default_lightrag_backend(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProductStore(Path(temp_dir) / "product.sqlite3")
            store.ensure_knowledge_base("legacy-kb")
            store.record_document(
                "legacy-kb", "legacy/doc.txt", "doc.txt", "doc.txt", "processed"
            )

            backend = store.ensure_lightrag_backend(
                "legacy-kb", "http://127.0.0.1:9621", 9630
            )

        self.assertEqual(backend["base_url"], "http://127.0.0.1:9621")
        self.assertEqual(backend["workspace"], "")
        self.assertTrue(backend["is_legacy"])

    def test_preview_documents_get_managed_lightrag_backend(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProductStore(Path(temp_dir) / "product.sqlite3")
            store.ensure_knowledge_base("kb-preview")
            store.record_document(
                "kb-preview",
                "doc-1",
                "Doc 1",
                "doc-1.pdf",
                "preview_ready",
            )
            store.record_task(
                "parse-1",
                "kb-preview",
                "doc-1",
                "succeeded",
                "parse",
                task_type="parse",
            )

            backend = store.ensure_lightrag_backend(
                "kb-preview", "http://127.0.0.1:9621", 9630
            )

        self.assertEqual(backend["base_url"], "http://127.0.0.1:9630")
        self.assertNotEqual(backend["workspace"], "")
        self.assertFalse(backend["is_legacy"])

    def test_new_knowledge_bases_get_distinct_lightrag_backends(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProductStore(Path(temp_dir) / "product.sqlite3")
            store.ensure_knowledge_base("kb-a")
            store.ensure_knowledge_base("kb-b")

            backend_a = store.ensure_lightrag_backend(
                "kb-a", "http://127.0.0.1:9621", 9630
            )
            backend_b = store.ensure_lightrag_backend(
                "kb-b", "http://127.0.0.1:9621", 9630
            )

        self.assertEqual(backend_a["base_url"], "http://127.0.0.1:9630")
        self.assertEqual(backend_b["base_url"], "http://127.0.0.1:9631")
        self.assertNotEqual(backend_a["workspace"], backend_b["workspace"])
        self.assertFalse(backend_a["is_legacy"])
        self.assertFalse(backend_b["is_legacy"])

    def test_document_detail_includes_metadata_latest_task_and_error(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProductStore(Path(temp_dir) / "product.sqlite3")
            store.record_document(
                "kb-a",
                "doc-1",
                "Doc 1",
                "doc-1.pdf",
                "submitted",
                file_size=123,
                mime_type="application/pdf",
            )
            store.record_task("task-1", "kb-a", "doc-1", "submitted", "ingestion_full")
            store.update_task_status("task-1", "failed", error="parse failed")

            detail = store.get_document("kb-a", "doc-1")

        self.assertEqual(detail["id"], "doc-1")
        self.assertEqual(detail["file_size"], 123)
        self.assertEqual(detail["mime_type"], "application/pdf")
        self.assertEqual(detail["last_error"], "parse failed")
        self.assertEqual(detail["latest_task_id"], "task-1")
        self.assertEqual(detail["latest_task_status"], "failed")

    def test_chunk_previews_are_replaced_and_listed_by_document(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProductStore(Path(temp_dir) / "product.sqlite3")
            store.record_document("kb-a", "doc-1", "Doc 1", "doc-1.md", "submitted")
            store.record_document("kb-b", "doc-2", "Doc 2", "doc-2.md", "submitted")

            store.replace_document_chunks(
                "kb-a",
                "doc-1",
                [
                    {
                        "chunk_index": 0,
                        "content": "alpha treatment",
                        "source_name": "doc-1.md",
                    },
                    {
                        "chunk_index": 1,
                        "content": "beta control",
                        "source_name": "doc-1.md",
                    },
                ],
            )
            store.replace_document_chunks(
                "kb-b",
                "doc-2",
                [{"chunk_index": 0, "content": "other kb", "source_name": "doc-2.md"}],
            )

            all_chunks = store.list_document_chunks("kb-a", "doc-1")
            filtered = store.list_document_chunks("kb-a", "doc-1", query="alpha")
            document = store.get_document("kb-a", "doc-1")

        self.assertEqual([chunk["chunk_index"] for chunk in all_chunks], [0, 1])
        self.assertEqual(filtered[0]["content"], "alpha treatment")
        self.assertEqual(document["chunk_count"], 2)

    def test_same_document_id_can_exist_in_different_knowledge_bases(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProductStore(Path(temp_dir) / "product.sqlite3")

            store.record_document("kb-a", "shared.md", "A", "shared.md", "submitted")
            store.record_document("kb-b", "shared.md", "B", "shared.md", "processed")

            document_a = store.get_document("kb-a", "shared.md")
            document_b = store.get_document("kb-b", "shared.md")

        self.assertEqual(document_a["title"], "A")
        self.assertEqual(document_a["status"], "submitted")
        self.assertEqual(document_b["title"], "B")
        self.assertEqual(document_b["status"], "processed")

    def test_store_records_profile_source_blocks_assets_and_traceable_chunks(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProductStore(Path(temp_dir) / "product.sqlite3")
            store.ensure_knowledge_base("kb-a")
            store.record_document(
                "kb-a",
                "doc-1",
                "demo.pdf",
                "demo.pdf",
                "profiled",
                file_size=123,
                mime_type="application/pdf",
            )

            store.save_document_profile(
                "kb-a",
                "doc-1",
                {"file_type": "pdf", "page_count": 1},
                {"parser": "mineru", "parse_method": "auto", "indexing_mode": "quick"},
            )
            store.replace_source_blocks(
                "kb-a",
                "doc-1",
                [
                    {
                        "id": "block-1",
                        "block_index": 0,
                        "page_idx": 0,
                        "block_type": "text",
                        "text": "alpha",
                        "bbox": [1, 2, 3, 4],
                    },
                ],
            )
            store.replace_document_assets(
                "kb-a",
                "doc-1",
                [
                    {
                        "id": "asset-1",
                        "asset_type": "table",
                        "page_idx": 0,
                        "table": {"rows": [[{"text": "A"}]]},
                    },
                ],
            )
            store.replace_traceable_chunks(
                "kb-a",
                "doc-1",
                [
                    {
                        "id": "chunk-1",
                        "chunk_index": 0,
                        "text": "alpha",
                        "source_block_ids": ["block-1"],
                        "source_type": "text",
                    },
                ],
            )

            self.assertEqual(store.get_document_profile("kb-a", "doc-1")["file_type"], "pdf")
            self.assertEqual(store.get_document_recommendation("kb-a", "doc-1")["parser"], "mineru")
            self.assertEqual(store.list_source_blocks("kb-a", "doc-1")[0]["id"], "block-1")
            self.assertEqual(
                store.list_traceable_chunks("kb-a", "doc-1")[0]["source_block_ids"],
                ["block-1"],
            )
            self.assertEqual(
                store.get_document_asset("kb-a", "doc-1", "asset-1")["asset_type"],
                "table",
            )
            self.assertEqual(
                store.get_document_asset("kb-a", "doc-1", "asset-1")["table"]["rows"][0][0]["text"],
                "A",
            )

    def test_traceable_preview_chunks_do_not_update_final_document_chunk_count(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProductStore(Path(temp_dir) / "product.sqlite3")
            store.ensure_knowledge_base("kb-a")
            store.record_document("kb-a", "doc-1", "demo.pdf", "demo.pdf", "preview_ready")

            store.replace_traceable_chunks(
                "kb-a",
                "doc-1",
                [
                    {
                        "id": "preview-chunk-1",
                        "chunk_index": 0,
                        "text": "preview only",
                        "source_block_ids": ["block-1"],
                        "source_type": "lightrag_sidecar",
                    }
                ],
            )

            document = store.get_document("kb-a", "doc-1")

        self.assertEqual(document["chunk_count"], 0)

    def test_duplicate_lookup_prefers_content_hash(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProductStore(Path(temp_dir) / "product.sqlite3")
            store.record_document(
                "kb-a",
                "doc-1",
                "demo.pdf",
                "demo.pdf",
                "indexed",
                content_hash="hash-a",
            )
            store.record_document(
                "kb-a",
                "doc-2",
                "same-name.pdf",
                "same-name.pdf",
                "indexed",
                content_hash="hash-b",
            )

            duplicate = store.find_duplicate_document("kb-a", content_hash="hash-a", source_file="same-name.pdf")

        self.assertEqual(duplicate["id"], "doc-1")
        self.assertEqual(duplicate["duplicate_reason"], "content_hash_match")

if __name__ == "__main__":
    unittest.main()
