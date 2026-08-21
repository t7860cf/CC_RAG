from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json_dumps(value: Any) -> str:
    return json.dumps(value if value is not None else {}, ensure_ascii=False)


def _json_loads(value: str | None, default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return default


class ProductStore:
    def __init__(self, db_path: str | Path):
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self._db_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _ensure_column(
        self,
        connection: sqlite3.Connection,
        table: str,
        column: str,
        definition: str,
    ) -> None:
        columns = {
            row["name"]
            for row in connection.execute(f"PRAGMA table_info({table})").fetchall()
        }
        if column not in columns:
            connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    def _ensure_scoped_documents(self, connection: sqlite3.Connection) -> None:
        columns = connection.execute("PRAGMA table_info(documents)").fetchall()
        id_column = next(row for row in columns if row["name"] == "id")
        knowledge_base_column = next(
            row for row in columns if row["name"] == "knowledge_base_id"
        )
        if id_column["pk"] != 1 or knowledge_base_column["pk"] != 0:
            return

        connection.execute("ALTER TABLE documents RENAME TO documents_old")
        connection.execute(
            """
            CREATE TABLE documents (
                id TEXT NOT NULL,
                knowledge_base_id TEXT NOT NULL,
                title TEXT NOT NULL,
                source_file TEXT NOT NULL,
                status TEXT NOT NULL,
                file_size INTEGER NOT NULL DEFAULT 0,
                mime_type TEXT NOT NULL DEFAULT '',
                chunk_count INTEGER NOT NULL DEFAULT 0,
                last_error TEXT,
                processed_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (knowledge_base_id, id)
            )
            """
        )
        target_columns = [
            "id",
            "knowledge_base_id",
            "title",
            "source_file",
            "status",
            "file_size",
            "mime_type",
            "chunk_count",
            "last_error",
            "processed_at",
            "created_at",
            "updated_at",
        ]
        old_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(documents_old)").fetchall()
        }
        copy_columns = [column for column in target_columns if column in old_columns]
        columns_sql = ", ".join(copy_columns)
        connection.execute(
            f"INSERT OR IGNORE INTO documents ({columns_sql}) SELECT {columns_sql} FROM documents_old"
        )
        connection.execute("DROP TABLE documents_old")

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS knowledge_bases (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS documents (
                    id TEXT NOT NULL,
                    knowledge_base_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    source_file TEXT NOT NULL,
                    status TEXT NOT NULL,
                    file_size INTEGER NOT NULL DEFAULT 0,
                    mime_type TEXT NOT NULL DEFAULT '',
                    content_hash TEXT NOT NULL DEFAULT '',
                    supersedes_document_id TEXT,
                    version_group_id TEXT NOT NULL DEFAULT '',
                    version_number INTEGER NOT NULL DEFAULT 1,
                    is_active INTEGER NOT NULL DEFAULT 1,
                    correlation_id TEXT,
                    deleted_at TEXT,
                    chunk_count INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT,
                    processed_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (knowledge_base_id, id)
                );

                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY,
                    knowledge_base_id TEXT NOT NULL,
                    document_id TEXT,
                    status TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    task_type TEXT NOT NULL DEFAULT '',
                    message TEXT NOT NULL DEFAULT '',
                    error_stage TEXT,
                    error_message TEXT,
                    started_at TEXT,
                    finished_at TEXT,
                    elapsed_seconds REAL NOT NULL DEFAULT 0,
                    correlation_id TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS queries (
                    id TEXT PRIMARY KEY,
                    knowledge_base_id TEXT NOT NULL,
                    question TEXT NOT NULL,
                    answer TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    correlation_id TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS citations (
                    id TEXT PRIMARY KEY,
                    query_id TEXT NOT NULL,
                    document_id TEXT NOT NULL,
                    chunk_id TEXT,
                    title TEXT,
                    snippet TEXT,
                    score REAL,
                    raw_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS model_usage (
                    id TEXT PRIMARY KEY,
                    source_event_id TEXT,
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
                    event_kind TEXT NOT NULL DEFAULT 'model_call',
                    stage TEXT NOT NULL DEFAULT '',
                    lifecycle_operation_id TEXT,
                    task_id TEXT,
                    query_id TEXT,
                    correlation_id TEXT,
                    parent_event_id TEXT,
                    attempt INTEGER NOT NULL DEFAULT 1,
                    attribution_method TEXT NOT NULL DEFAULT 'explicit',
                    raw_json TEXT NOT NULL DEFAULT '{}'
                );

                CREATE TABLE IF NOT EXISTS lifecycle_operations (
                    id TEXT PRIMARY KEY,
                    operation_type TEXT NOT NULL,
                    knowledge_base_id TEXT NOT NULL,
                    document_id TEXT,
                    replacement_document_id TEXT,
                    status TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    attempt INTEGER NOT NULL DEFAULT 1,
                    snapshot_json TEXT NOT NULL DEFAULT '{}',
                    result_json TEXT NOT NULL DEFAULT '{}',
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    finished_at TEXT
                );

                CREATE UNIQUE INDEX IF NOT EXISTS idx_lifecycle_operations_idempotency
                ON lifecycle_operations(idempotency_key);

                CREATE TABLE IF NOT EXISTS knowledge_base_maintenance (
                    knowledge_base_id TEXT PRIMARY KEY,
                    operation_id TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_model_usage_kb_created
                ON model_usage(knowledge_base_id, created_at);

                CREATE TABLE IF NOT EXISTS knowledge_base_backends (
                    knowledge_base_id TEXT PRIMARY KEY,
                    workspace TEXT NOT NULL,
                    base_url TEXT NOT NULL,
                    port INTEGER,
                    is_legacy INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE UNIQUE INDEX IF NOT EXISTS idx_kb_backends_port
                ON knowledge_base_backends(port)
                WHERE port IS NOT NULL;
                """
            )
            self._ensure_scoped_documents(connection)
            self._ensure_column(
                connection,
                "knowledge_bases",
                "status",
                "TEXT NOT NULL DEFAULT 'active'",
            )
            self._ensure_column(connection, "knowledge_bases", "deleted_at", "TEXT")
            self._ensure_column(connection, "documents", "file_size", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(connection, "documents", "mime_type", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(connection, "documents", "content_hash", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(connection, "documents", "supersedes_document_id", "TEXT")
            self._ensure_column(connection, "documents", "version_group_id", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(connection, "documents", "version_number", "INTEGER NOT NULL DEFAULT 1")
            self._ensure_column(connection, "documents", "is_active", "INTEGER NOT NULL DEFAULT 1")
            self._ensure_column(connection, "documents", "correlation_id", "TEXT")
            self._ensure_column(connection, "documents", "deleted_at", "TEXT")
            self._ensure_column(connection, "documents", "chunk_count", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(connection, "documents", "last_error", "TEXT")
            self._ensure_column(connection, "documents", "processed_at", "TEXT")
            self._ensure_column(connection, "tasks", "task_type", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(connection, "tasks", "message", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(connection, "tasks", "error_stage", "TEXT")
            self._ensure_column(connection, "tasks", "error_message", "TEXT")
            self._ensure_column(connection, "tasks", "started_at", "TEXT")
            self._ensure_column(connection, "tasks", "finished_at", "TEXT")
            self._ensure_column(connection, "tasks", "elapsed_seconds", "REAL NOT NULL DEFAULT 0")
            self._ensure_column(connection, "tasks", "correlation_id", "TEXT")
            self._ensure_column(connection, "queries", "correlation_id", "TEXT")
            self._ensure_column(connection, "model_usage", "source_event_id", "TEXT")
            self._ensure_column(
                connection,
                "model_usage",
                "event_kind",
                "TEXT NOT NULL DEFAULT 'model_call'",
            )
            self._ensure_column(connection, "model_usage", "stage", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(connection, "model_usage", "lifecycle_operation_id", "TEXT")
            self._ensure_column(connection, "model_usage", "task_id", "TEXT")
            self._ensure_column(connection, "model_usage", "query_id", "TEXT")
            self._ensure_column(connection, "model_usage", "correlation_id", "TEXT")
            self._ensure_column(connection, "model_usage", "parent_event_id", "TEXT")
            self._ensure_column(connection, "model_usage", "attempt", "INTEGER NOT NULL DEFAULT 1")
            self._ensure_column(
                connection,
                "model_usage",
                "attribution_method",
                "TEXT NOT NULL DEFAULT 'explicit'",
            )
            connection.execute(
                """
                UPDATE model_usage
                SET event_kind = 'process'
                WHERE event_kind = 'model_call'
                  AND attribution_method = 'explicit'
                  AND (
                    operation IN (
                      'upload', 'profile', 'raganything_parse', 'parse_preview',
                      'query_data', 'index_event', 'lightrag_index_submit'
                    )
                    OR (
                      operation IN ('query_rewrite', 'rerank', 'confirm_index')
                      AND total_tokens = 0
                    )
                  )
                """
            )
            connection.execute(
                "UPDATE documents SET version_group_id = id WHERE version_group_id = ''"
            )
            connection.execute(
                "UPDATE documents SET is_active = 0 WHERE lower(status) IN ('superseded', 'deleted')"
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_documents_active_page
                ON documents(knowledge_base_id, is_active, deleted_at, updated_at DESC)
                """
            )
            connection.executescript(
                """
                CREATE INDEX IF NOT EXISTS idx_model_usage_correlation_created
                ON model_usage(correlation_id, created_at);
                CREATE INDEX IF NOT EXISTS idx_model_usage_task
                ON model_usage(task_id, created_at);
                CREATE INDEX IF NOT EXISTS idx_model_usage_query
                ON model_usage(query_id, created_at);
                CREATE INDEX IF NOT EXISTS idx_model_usage_lifecycle_status
                ON model_usage(lifecycle_operation_id, status, created_at);
                CREATE INDEX IF NOT EXISTS idx_model_usage_provider_model
                ON model_usage(provider, model, created_at);
                """
            )
            connection.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_model_usage_source_event
                ON model_usage(source_event_id)
                WHERE source_event_id IS NOT NULL AND source_event_id != ''
                """
            )
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS document_chunks (
                    id TEXT PRIMARY KEY,
                    knowledge_base_id TEXT NOT NULL,
                    document_id TEXT NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    content TEXT NOT NULL,
                    char_count INTEGER NOT NULL,
                    source_name TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_document_chunks_document
                ON document_chunks(knowledge_base_id, document_id, chunk_index);

                CREATE TABLE IF NOT EXISTS document_profiles (
                    knowledge_base_id TEXT NOT NULL,
                    document_id TEXT NOT NULL,
                    profile_json TEXT NOT NULL,
                    recommendation_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (knowledge_base_id, document_id)
                );

                CREATE TABLE IF NOT EXISTS source_blocks (
                    knowledge_base_id TEXT NOT NULL,
                    document_id TEXT NOT NULL,
                    id TEXT NOT NULL,
                    block_index INTEGER NOT NULL,
                    page_idx INTEGER,
                    block_type TEXT NOT NULL,
                    text TEXT NOT NULL DEFAULT '',
                    bbox_json TEXT NOT NULL DEFAULT '[]',
                    asset_id TEXT,
                    parent_block_id TEXT,
                    section_path TEXT,
                    raw_json TEXT NOT NULL DEFAULT '{}',
                    PRIMARY KEY (knowledge_base_id, document_id, id)
                );

                CREATE TABLE IF NOT EXISTS document_assets (
                    knowledge_base_id TEXT NOT NULL,
                    document_id TEXT NOT NULL,
                    id TEXT NOT NULL,
                    asset_type TEXT NOT NULL,
                    page_idx INTEGER,
                    bbox_json TEXT NOT NULL DEFAULT '[]',
                    caption TEXT NOT NULL DEFAULT '',
                    ocr_text TEXT NOT NULL DEFAULT '',
                    table_json TEXT NOT NULL DEFAULT '{}',
                    stored_path TEXT,
                    raw_json TEXT NOT NULL DEFAULT '{}',
                    PRIMARY KEY (knowledge_base_id, document_id, id)
                );

                CREATE TABLE IF NOT EXISTS traceable_chunks (
                    knowledge_base_id TEXT NOT NULL,
                    document_id TEXT NOT NULL,
                    id TEXT NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    text TEXT NOT NULL,
                    char_count INTEGER NOT NULL,
                    token_estimate INTEGER NOT NULL DEFAULT 0,
                    source_type TEXT NOT NULL,
                    source_block_ids_json TEXT NOT NULL,
                    page_start INTEGER,
                    page_end INTEGER,
                    bbox_list_json TEXT NOT NULL DEFAULT '[]',
                    asset_ids_json TEXT NOT NULL DEFAULT '[]',
                    quality_flags_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (knowledge_base_id, document_id, id)
                );

                CREATE INDEX IF NOT EXISTS idx_documents_content_hash
                ON documents(knowledge_base_id, content_hash);
                """
            )

    def ensure_knowledge_base(
        self,
        knowledge_base_id: str,
        name: str | None = None,
        description: str = "",
    ) -> dict[str, Any]:
        now = utc_now()
        with self._connect() as connection:
            existing = connection.execute(
                "SELECT * FROM knowledge_bases WHERE id = ?",
                (knowledge_base_id,),
            ).fetchone()
            if existing:
                return dict(existing)

            connection.execute(
                """
                INSERT INTO knowledge_bases (id, name, description, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (knowledge_base_id, name or knowledge_base_id, description, now, now),
            )
            row = connection.execute(
                "SELECT * FROM knowledge_bases WHERE id = ?",
                (knowledge_base_id,),
            ).fetchone()
        return dict(row)

    def list_knowledge_bases(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM knowledge_bases
                WHERE lower(status) != 'deleted' AND deleted_at IS NULL
                ORDER BY created_at ASC
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def get_knowledge_base(self, knowledge_base_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM knowledge_bases
                WHERE id = ? AND lower(status) != 'deleted' AND deleted_at IS NULL
                """,
                (knowledge_base_id,),
            ).fetchone()
        return dict(row) if row else None

    def set_knowledge_base_state(
        self,
        knowledge_base_id: str,
        *,
        status: str,
        deleted: bool = False,
    ) -> dict[str, Any]:
        now = utc_now()
        with self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE knowledge_bases
                SET status = ?, deleted_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (status, now if deleted else None, now, knowledge_base_id),
            )
            if cursor.rowcount == 0:
                raise KeyError(knowledge_base_id)
            row = connection.execute(
                "SELECT * FROM knowledge_bases WHERE id = ?",
                (knowledge_base_id,),
            ).fetchone()
        return dict(row)

    def set_knowledge_base_maintenance(
        self,
        knowledge_base_id: str,
        *,
        operation_id: str,
        reason: str,
    ) -> dict[str, Any]:
        now = utc_now()
        self.ensure_knowledge_base(knowledge_base_id)
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO knowledge_base_maintenance
                  (knowledge_base_id, operation_id, reason, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(knowledge_base_id) DO UPDATE SET
                  operation_id = excluded.operation_id,
                  reason = excluded.reason,
                  updated_at = excluded.updated_at
                """,
                (knowledge_base_id, operation_id, reason, now, now),
            )
            row = connection.execute(
                "SELECT * FROM knowledge_base_maintenance WHERE knowledge_base_id = ?",
                (knowledge_base_id,),
            ).fetchone()
        return dict(row)

    def get_knowledge_base_maintenance(self, knowledge_base_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM knowledge_base_maintenance WHERE knowledge_base_id = ?",
                (knowledge_base_id,),
            ).fetchone()
        return dict(row) if row else None

    def clear_knowledge_base_maintenance(self, knowledge_base_id: str) -> bool:
        with self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM knowledge_base_maintenance WHERE knowledge_base_id = ?",
                (knowledge_base_id,),
            )
        return cursor.rowcount > 0

    def delete_knowledge_base(self, knowledge_base_id: str) -> bool:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT 1 FROM knowledge_bases WHERE id = ?",
                (knowledge_base_id,),
            ).fetchone()
            if existing is None:
                return False

            query_rows = connection.execute(
                "SELECT id FROM queries WHERE knowledge_base_id = ?",
                (knowledge_base_id,),
            ).fetchall()
            query_ids = [row["id"] for row in query_rows]
            for query_id in query_ids:
                connection.execute("DELETE FROM citations WHERE query_id = ?", (query_id,))

            for table in (
                "queries",
                "model_usage",
                "document_chunks",
                "document_profiles",
                "source_blocks",
                "document_assets",
                "traceable_chunks",
                "tasks",
                "documents",
                "knowledge_base_backends",
            ):
                connection.execute(f"DELETE FROM {table} WHERE knowledge_base_id = ?", (knowledge_base_id,))
            connection.execute("DELETE FROM knowledge_bases WHERE id = ?", (knowledge_base_id,))
        return True

    def ensure_lightrag_backend(
        self,
        knowledge_base_id: str,
        default_base_url: str,
        port_start: int,
    ) -> dict[str, Any]:
        self.ensure_knowledge_base(knowledge_base_id)
        now = utc_now()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT * FROM knowledge_base_backends WHERE knowledge_base_id = ?",
                (knowledge_base_id,),
            ).fetchone()
            if existing is not None:
                return self._backend_row(existing)

            has_existing_lightrag_data = connection.execute(
                """
                SELECT EXISTS(
                    SELECT 1 FROM documents
                    WHERE knowledge_base_id = ?
                      AND lower(status) IN ('processed', 'indexed', 'completed', 'succeeded')
                )
                """,
                (knowledge_base_id,),
            ).fetchone()[0]

            if has_existing_lightrag_data:
                workspace = ""
                base_url = default_base_url.rstrip("/")
                port = None
                is_legacy = 1
            else:
                used_ports = {
                    row[0]
                    for row in connection.execute(
                        "SELECT port FROM knowledge_base_backends WHERE port IS NOT NULL"
                    ).fetchall()
                }
                port = port_start
                while port in used_ports:
                    port += 1
                workspace = f"kb_{sha256(knowledge_base_id.encode('utf-8')).hexdigest()[:16]}"
                parsed = urlsplit(default_base_url)
                host = parsed.hostname or "127.0.0.1"
                base_url = urlunsplit(
                    (parsed.scheme or "http", f"{host}:{port}", "", "", "")
                )
                is_legacy = 0

            connection.execute(
                """
                INSERT INTO knowledge_base_backends
                  (knowledge_base_id, workspace, base_url, port, is_legacy, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (knowledge_base_id, workspace, base_url, port, is_legacy, now),
            )
            row = connection.execute(
                "SELECT * FROM knowledge_base_backends WHERE knowledge_base_id = ?",
                (knowledge_base_id,),
            ).fetchone()
        return self._backend_row(row)

    @staticmethod
    def _backend_row(row: sqlite3.Row) -> dict[str, Any]:
        backend = dict(row)
        backend["is_legacy"] = bool(backend["is_legacy"])
        return backend

    def get_lightrag_backend(self, knowledge_base_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM knowledge_base_backends WHERE knowledge_base_id = ?",
                (knowledge_base_id,),
            ).fetchone()
        return self._backend_row(row) if row else None

    def get_knowledge_base_id_by_workspace(self, workspace: str) -> str | None:
        if not workspace:
            return None
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT knowledge_base_id FROM knowledge_base_backends
                WHERE workspace = ?
                """,
                (workspace,),
            ).fetchone()
        return str(row["knowledge_base_id"]) if row else None

    def record_document(
        self,
        knowledge_base_id: str,
        document_id: str,
        title: str,
        source_file: str,
        status: str,
        file_size: int = 0,
        mime_type: str = "",
        last_error: str | None = None,
        content_hash: str = "",
        supersedes_document_id: str | None = None,
        version_group_id: str | None = None,
        version_number: int = 1,
        is_active: bool | None = None,
        correlation_id: str | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        resolved_is_active = (
            status.lower() not in {"superseded", "deleted"}
            if is_active is None
            else bool(is_active)
        )
        self.ensure_knowledge_base(knowledge_base_id)
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO documents
                  (id, knowledge_base_id, title, source_file, status, file_size,
                   mime_type, content_hash, supersedes_document_id, version_group_id,
                   version_number, is_active, correlation_id, last_error, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(knowledge_base_id, id) DO UPDATE SET
                  title = excluded.title,
                  source_file = excluded.source_file,
                  status = excluded.status,
                  file_size = excluded.file_size,
                  mime_type = excluded.mime_type,
                  content_hash = CASE
                    WHEN excluded.content_hash != '' THEN excluded.content_hash
                    ELSE documents.content_hash
                  END,
                  correlation_id = COALESCE(excluded.correlation_id, documents.correlation_id),
                  last_error = excluded.last_error,
                  updated_at = excluded.updated_at
                """,
                (
                    document_id,
                    knowledge_base_id,
                    title,
                    source_file,
                    status,
                    file_size,
                    mime_type,
                    content_hash,
                    supersedes_document_id,
                    version_group_id or document_id,
                    max(int(version_number), 1),
                    int(resolved_is_active),
                    correlation_id,
                    last_error,
                    now,
                    now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM documents WHERE knowledge_base_id = ? AND id = ?",
                (knowledge_base_id, document_id),
            ).fetchone()
        return dict(row)

    def list_active_documents(self, knowledge_base_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM documents
                WHERE knowledge_base_id = ?
                  AND is_active = 1
                  AND deleted_at IS NULL
                  AND lower(status) NOT IN ('superseded', 'deleted')
                ORDER BY created_at DESC
                """,
                (knowledge_base_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def soft_delete_document(self, knowledge_base_id: str, document_id: str) -> dict[str, Any]:
        now = utc_now()
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE documents
                SET status = 'deleted', is_active = 0, deleted_at = ?, updated_at = ?
                WHERE knowledge_base_id = ? AND id = ?
                """,
                (now, now, knowledge_base_id, document_id),
            )
            row = connection.execute(
                "SELECT * FROM documents WHERE knowledge_base_id = ? AND id = ?",
                (knowledge_base_id, document_id),
            ).fetchone()
        if row is None:
            raise KeyError(document_id)
        return dict(row)

    def set_document_lifecycle_state(
        self,
        knowledge_base_id: str,
        document_id: str,
        *,
        status: str,
        is_active: bool,
        last_error: str | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        with self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE documents
                SET status = ?, is_active = ?, last_error = ?, updated_at = ?
                WHERE knowledge_base_id = ? AND id = ?
                """,
                (
                    status,
                    int(is_active),
                    last_error,
                    now,
                    knowledge_base_id,
                    document_id,
                ),
            )
            if cursor.rowcount == 0:
                raise KeyError(document_id)
            row = connection.execute(
                "SELECT * FROM documents WHERE knowledge_base_id = ? AND id = ?",
                (knowledge_base_id, document_id),
            ).fetchone()
        return dict(row)

    def purge_document_runtime_records(
        self,
        knowledge_base_id: str,
        document_id: str,
    ) -> None:
        with self._connect() as connection:
            for table in (
                "document_chunks",
                "document_profiles",
                "source_blocks",
                "document_assets",
                "traceable_chunks",
            ):
                connection.execute(
                    f"DELETE FROM {table} WHERE knowledge_base_id = ? AND document_id = ?",
                    (knowledge_base_id, document_id),
                )

    def create_lifecycle_operation(
        self,
        *,
        operation_type: str,
        knowledge_base_id: str,
        idempotency_key: str,
        document_id: str | None = None,
        replacement_document_id: str | None = None,
        snapshot_json: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT OR IGNORE INTO lifecycle_operations
                  (id, operation_type, knowledge_base_id, document_id,
                   replacement_document_id, status, stage, idempotency_key,
                   attempt, snapshot_json, result_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 'pending', 'pending', ?, 1, ?, '{}', ?, ?)
                """,
                (
                    f"op-{uuid4().hex}",
                    operation_type,
                    knowledge_base_id,
                    document_id,
                    replacement_document_id,
                    idempotency_key,
                    _json_dumps(snapshot_json or {}),
                    now,
                    now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM lifecycle_operations WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
        return self._lifecycle_operation_row(row)

    def get_lifecycle_operation(self, operation_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM lifecycle_operations WHERE id = ?",
                (operation_id,),
            ).fetchone()
        return self._lifecycle_operation_row(row) if row else None

    def get_lifecycle_operation_by_idempotency_key(
        self,
        idempotency_key: str,
    ) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM lifecycle_operations WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
        return self._lifecycle_operation_row(row) if row else None

    def update_lifecycle_operation(
        self,
        operation_id: str,
        *,
        status: str | None = None,
        stage: str | None = None,
        attempt: int | None = None,
        snapshot_json: dict[str, Any] | None = None,
        result_json: dict[str, Any] | None = None,
        error_message: str | None = None,
        finished: bool = False,
        reopen: bool = False,
    ) -> dict[str, Any]:
        updates = ["updated_at = ?"]
        values: list[Any] = [utc_now()]
        for column, value in (
            ("status", status),
            ("stage", stage),
            ("attempt", attempt),
        ):
            if value is not None:
                updates.append(f"{column} = ?")
                values.append(value)
        if snapshot_json is not None:
            updates.append("snapshot_json = ?")
            values.append(_json_dumps(snapshot_json))
        if result_json is not None:
            updates.append("result_json = ?")
            values.append(_json_dumps(result_json))
        if error_message is not None:
            updates.append("error_message = ?")
            values.append(error_message)
        if reopen:
            updates.extend(["error_message = NULL", "finished_at = NULL"])
        if finished:
            updates.append("finished_at = ?")
            values.append(values[0])
        values.append(operation_id)
        with self._connect() as connection:
            cursor = connection.execute(
                f"UPDATE lifecycle_operations SET {', '.join(updates)} WHERE id = ?",
                values,
            )
            if cursor.rowcount == 0:
                raise KeyError(operation_id)
            row = connection.execute(
                "SELECT * FROM lifecycle_operations WHERE id = ?",
                (operation_id,),
            ).fetchone()
        return self._lifecycle_operation_row(row)

    def activate_replacement(
        self,
        knowledge_base_id: str,
        old_document_id: str,
        new_document_id: str,
    ) -> None:
        now = utc_now()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            old_document = connection.execute(
                "SELECT * FROM documents WHERE knowledge_base_id = ? AND id = ?",
                (knowledge_base_id, old_document_id),
            ).fetchone()
            new_document = connection.execute(
                "SELECT * FROM documents WHERE knowledge_base_id = ? AND id = ?",
                (knowledge_base_id, new_document_id),
            ).fetchone()
            if old_document is None or new_document is None:
                raise KeyError(old_document_id if old_document is None else new_document_id)
            if str(new_document["supersedes_document_id"] or "") != old_document_id:
                raise ValueError("replacement document does not supersede the active document")
            if not bool(old_document["is_active"]):
                raise ValueError("superseded document is not active")
            if str(new_document["status"] or "").lower() != "indexed":
                raise ValueError("replacement document is not indexed")
            connection.execute(
                """
                UPDATE documents
                SET status = 'superseded', is_active = 0, updated_at = ?
                WHERE knowledge_base_id = ? AND id = ?
                """,
                (now, knowledge_base_id, old_document_id),
            )
            connection.execute(
                """
                UPDATE documents
                SET status = 'indexed', is_active = 1, deleted_at = NULL,
                    last_error = NULL, updated_at = ?
                WHERE knowledge_base_id = ? AND id = ?
                """,
                (now, knowledge_base_id, new_document_id),
            )

    @staticmethod
    def _lifecycle_operation_row(row: sqlite3.Row) -> dict[str, Any]:
        operation = dict(row)
        operation["snapshot_json"] = _json_loads(operation.get("snapshot_json"), {})
        operation["result_json"] = _json_loads(operation.get("result_json"), {})
        return operation

    def list_documents(self, knowledge_base_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM documents
                WHERE knowledge_base_id = ?
                  AND deleted_at IS NULL
                  AND lower(status) != 'deleted'
                ORDER BY created_at DESC
                """,
                (knowledge_base_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def list_documents_page(
        self,
        knowledge_base_id: str,
        *,
        limit: int,
        offset: int,
    ) -> tuple[list[dict[str, Any]], int]:
        where = "knowledge_base_id = ? AND deleted_at IS NULL AND lower(status) != 'deleted'"
        with self._connect() as connection:
            total = int(
                connection.execute(
                    f"SELECT COUNT(*) FROM documents WHERE {where}",
                    (knowledge_base_id,),
                ).fetchone()[0]
            )
            rows = connection.execute(
                f"""
                SELECT * FROM documents
                WHERE {where}
                ORDER BY created_at DESC, id DESC
                LIMIT ? OFFSET ?
                """,
                (knowledge_base_id, limit, offset),
            ).fetchall()
        return [dict(row) for row in rows], total

    def summarize_documents(self, knowledge_base_id: str) -> dict[str, int]:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT
                  COUNT(*) AS document_count,
                  SUM(CASE WHEN lower(status) IN
                    ('indexed', 'processed', 'completed', 'succeeded')
                    THEN 1 ELSE 0 END) AS indexed_count,
                  COALESCE(SUM(chunk_count), 0) AS chunk_count
                FROM documents
                WHERE knowledge_base_id = ?
                  AND deleted_at IS NULL
                  AND lower(status) != 'deleted'
                """,
                (knowledge_base_id,),
            ).fetchone()
        return {
            "document_count": int(row["document_count"] or 0),
            "indexed_count": int(row["indexed_count"] or 0),
            "chunk_count": int(row["chunk_count"] or 0),
        }

    def list_all_documents(self, knowledge_base_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM documents
                WHERE knowledge_base_id = ?
                ORDER BY created_at DESC
                """,
                (knowledge_base_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_document(self, knowledge_base_id: str, document_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT
                    d.*,
                    t.task_id AS latest_task_id,
                    t.status AS latest_task_status,
                    t.stage AS latest_task_stage,
                    t.updated_at AS latest_task_updated_at
                FROM documents d
                LEFT JOIN tasks t ON t.task_id = (
                    SELECT task_id
                    FROM tasks
                    WHERE knowledge_base_id = d.knowledge_base_id
                      AND document_id = d.id
                    ORDER BY updated_at DESC
                    LIMIT 1
                )
                WHERE d.knowledge_base_id = ? AND d.id = ?
                """,
                (knowledge_base_id, document_id),
            ).fetchone()
        return dict(row) if row else None

    def update_document_index_state(
        self,
        knowledge_base_id: str,
        document_id: str,
        status: str,
        *,
        chunk_count: int | None = None,
        last_error: str | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        processed_at = now if status.lower() in {"indexed", "processed", "completed", "succeeded"} else None
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE documents
                SET status = ?,
                    chunk_count = COALESCE(?, chunk_count),
                    last_error = ?,
                    processed_at = CASE WHEN ? IS NOT NULL THEN ? ELSE processed_at END,
                    updated_at = ?
                WHERE knowledge_base_id = ? AND id = ?
                """,
                (
                    status,
                    chunk_count,
                    last_error,
                    processed_at,
                    processed_at,
                    now,
                    knowledge_base_id,
                    document_id,
                ),
            )
            row = connection.execute(
                "SELECT * FROM documents WHERE knowledge_base_id = ? AND id = ?",
                (knowledge_base_id, document_id),
            ).fetchone()
        if row is None:
            raise KeyError(document_id)
        return dict(row)

    def replace_document_chunks(
        self,
        knowledge_base_id: str,
        document_id: str,
        chunks: list[dict[str, Any]],
    ) -> None:
        now = utc_now()
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM document_chunks WHERE knowledge_base_id = ? AND document_id = ?",
                (knowledge_base_id, document_id),
            )
            for chunk in chunks:
                content = str(chunk["content"])
                connection.execute(
                    """
                    INSERT INTO document_chunks
                      (id, knowledge_base_id, document_id, chunk_index, content, char_count, source_name, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"chunk-{uuid4().hex}",
                        knowledge_base_id,
                        document_id,
                        int(chunk["chunk_index"]),
                        content,
                        len(content),
                        str(chunk.get("source_name") or ""),
                        now,
                    ),
                )
            connection.execute(
                """
                UPDATE documents
                SET chunk_count = ?, updated_at = ?
                WHERE knowledge_base_id = ? AND id = ?
                """,
                (len(chunks), now, knowledge_base_id, document_id),
            )

    def list_document_chunks(
        self,
        knowledge_base_id: str,
        document_id: str,
        query: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        sql = """
            SELECT * FROM document_chunks
            WHERE knowledge_base_id = ? AND document_id = ?
        """
        params: list[Any] = [knowledge_base_id, document_id]
        if query:
            sql += " AND content LIKE ?"
            params.append(f"%{query}%")
        sql += " ORDER BY chunk_index ASC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        with self._connect() as connection:
            rows = connection.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def first_document_chunk(self, knowledge_base_id: str, document_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM document_chunks
                WHERE knowledge_base_id = ? AND document_id = ?
                ORDER BY chunk_index ASC
                LIMIT 1
                """,
                (knowledge_base_id, document_id),
            ).fetchone()
        return dict(row) if row else None

    def find_duplicate_document(
        self,
        knowledge_base_id: str,
        content_hash: str,
        source_file: str,
    ) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = None
            if content_hash:
                row = connection.execute(
                    """
                    SELECT *, 'content_hash_match' AS duplicate_reason
                    FROM documents
                    WHERE knowledge_base_id = ?
                      AND content_hash = ?
                      AND status != 'superseded'
                    ORDER BY is_active DESC, created_at DESC
                    LIMIT 1
                    """,
                    (knowledge_base_id, content_hash),
                ).fetchone()
            if row is None and source_file:
                row = connection.execute(
                    """
                    SELECT *, 'name_match' AS duplicate_reason
                    FROM documents
                    WHERE knowledge_base_id = ?
                      AND source_file = ?
                      AND status != 'superseded'
                    ORDER BY is_active DESC, created_at DESC
                    LIMIT 1
                    """,
                    (knowledge_base_id, source_file),
                ).fetchone()
        return dict(row) if row else None

    def find_active_document_by_title(
        self,
        knowledge_base_id: str,
        title: str,
    ) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM documents
                WHERE knowledge_base_id = ?
                  AND title = ?
                  AND is_active = 1
                  AND deleted_at IS NULL
                  AND lower(status) NOT IN ('superseded', 'deleted')
                ORDER BY version_number DESC, created_at DESC
                LIMIT 1
                """,
                (knowledge_base_id, title),
            ).fetchone()
        return dict(row) if row else None

    def next_document_version_number(
        self,
        knowledge_base_id: str,
        version_group_id: str,
    ) -> int:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT COALESCE(MAX(version_number), 0) AS current_version
                FROM documents
                WHERE knowledge_base_id = ? AND version_group_id = ?
                """,
                (knowledge_base_id, version_group_id),
            ).fetchone()
        return int(row["current_version"] or 0) + 1

    def find_documents_by_content_hash(
        self,
        knowledge_base_id: str,
        content_hash: str,
        excluding_document_id: str | None = None,
    ) -> list[dict[str, Any]]:
        sql = """
            SELECT * FROM documents
            WHERE knowledge_base_id = ?
              AND content_hash = ?
              AND status != 'superseded'
        """
        params: list[Any] = [knowledge_base_id, content_hash]
        if excluding_document_id is not None:
            sql += " AND id != ?"
            params.append(excluding_document_id)
        sql += " ORDER BY created_at DESC"
        with self._connect() as connection:
            rows = connection.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def save_document_profile(
        self,
        knowledge_base_id: str,
        document_id: str,
        profile: dict[str, Any],
        recommendation: dict[str, Any] | None = None,
    ) -> None:
        now = utc_now()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO document_profiles
                  (knowledge_base_id, document_id, profile_json, recommendation_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(knowledge_base_id, document_id) DO UPDATE SET
                  profile_json = excluded.profile_json,
                  recommendation_json = excluded.recommendation_json,
                  updated_at = excluded.updated_at
                """,
                (
                    knowledge_base_id,
                    document_id,
                    _json_dumps(profile),
                    _json_dumps(recommendation or {}),
                    now,
                    now,
                ),
            )

    def get_document_profile(self, knowledge_base_id: str, document_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT profile_json FROM document_profiles
                WHERE knowledge_base_id = ? AND document_id = ?
                """,
                (knowledge_base_id, document_id),
            ).fetchone()
        return _json_loads(row["profile_json"], {}) if row else None

    def get_document_recommendation(self, knowledge_base_id: str, document_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT recommendation_json FROM document_profiles
                WHERE knowledge_base_id = ? AND document_id = ?
                """,
                (knowledge_base_id, document_id),
            ).fetchone()
        return _json_loads(row["recommendation_json"], {}) if row else None

    def replace_source_blocks(
        self,
        knowledge_base_id: str,
        document_id: str,
        blocks: list[dict[str, Any]],
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM source_blocks WHERE knowledge_base_id = ? AND document_id = ?",
                (knowledge_base_id, document_id),
            )
            for block in blocks:
                connection.execute(
                    """
                    INSERT INTO source_blocks
                      (knowledge_base_id, document_id, id, block_index, page_idx, block_type,
                       text, bbox_json, asset_id, parent_block_id, section_path, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        knowledge_base_id,
                        document_id,
                        str(block["id"]),
                        int(block.get("block_index") or 0),
                        block.get("page_idx"),
                        str(block.get("block_type") or "unknown"),
                        str(block.get("text") or ""),
                        _json_dumps(block.get("bbox") or []),
                        block.get("asset_id"),
                        block.get("parent_block_id"),
                        block.get("section_path"),
                        _json_dumps(block.get("raw") or block),
                    ),
                )

    def list_source_blocks(self, knowledge_base_id: str, document_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT sb.*,
                       COALESCE((
                           SELECT json_group_array(tc.id)
                           FROM traceable_chunks tc
                           WHERE tc.knowledge_base_id = sb.knowledge_base_id
                             AND tc.document_id = sb.document_id
                             AND EXISTS (
                                SELECT 1 FROM json_each(tc.source_block_ids_json)
                                WHERE value = sb.id
                             )
                       ), '[]') AS source_chunk_ids_json
                FROM source_blocks sb
                WHERE sb.knowledge_base_id = ? AND sb.document_id = ?
                ORDER BY sb.block_index ASC
                """,
                (knowledge_base_id, document_id),
            ).fetchall()
        return [self._source_block_row(row) for row in rows]

    def list_source_block_sidecar_id_map(self, knowledge_base_id: str, document_id: str) -> dict[str, str]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, raw_json
                FROM source_blocks
                WHERE knowledge_base_id = ? AND document_id = ?
                """,
                (knowledge_base_id, document_id),
            ).fetchall()
        mapping: dict[str, str] = {}
        for row in rows:
            raw = _json_loads(row["raw_json"], {})
            sidecar_block_id = str(raw.get("sidecar_blockid") or raw.get("blockid") or "").strip()
            if sidecar_block_id:
                mapping[sidecar_block_id] = str(row["id"])
        return mapping

    def list_source_block_raw_rows(self, knowledge_base_id: str, document_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, raw_json
                FROM source_blocks
                WHERE knowledge_base_id = ? AND document_id = ?
                ORDER BY block_index ASC
                """,
                (knowledge_base_id, document_id),
            ).fetchall()
        return [
            {
                "id": str(row["id"]),
                "raw": _json_loads(row["raw_json"], {}),
            }
            for row in rows
        ]

    def list_source_blocks_by_ids(
        self,
        knowledge_base_id: str,
        document_id: str,
        block_ids: list[str],
    ) -> list[dict[str, Any]]:
        if not block_ids:
            return []
        placeholders = ", ".join("?" for _ in block_ids)
        with self._connect() as connection:
            rows = connection.execute(
                f"""
                SELECT *, '[]' AS source_chunk_ids_json
                FROM source_blocks
                WHERE knowledge_base_id = ? AND document_id = ? AND id IN ({placeholders})
                ORDER BY block_index ASC
                """,
                [knowledge_base_id, document_id, *block_ids],
            ).fetchall()
        return [self._source_block_row(row) for row in rows]

    @staticmethod
    def _source_block_row(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["bbox"] = _json_loads(item.pop("bbox_json", "[]"), [])
        item["source_chunk_ids"] = _json_loads(item.pop("source_chunk_ids_json", "[]"), [])
        item.pop("raw_json", None)
        return item

    def replace_document_assets(
        self,
        knowledge_base_id: str,
        document_id: str,
        assets: list[dict[str, Any]],
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM document_assets WHERE knowledge_base_id = ? AND document_id = ?",
                (knowledge_base_id, document_id),
            )
            for asset in assets:
                connection.execute(
                    """
                    INSERT INTO document_assets
                      (knowledge_base_id, document_id, id, asset_type, page_idx, bbox_json,
                       caption, ocr_text, table_json, stored_path, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        knowledge_base_id,
                        document_id,
                        str(asset["id"]),
                        str(asset.get("asset_type") or "unknown"),
                        asset.get("page_idx"),
                        _json_dumps(asset.get("bbox") or []),
                        str(asset.get("caption") or ""),
                        str(asset.get("ocr_text") or ""),
                        _json_dumps(asset.get("table") or {}),
                        asset.get("stored_path"),
                        _json_dumps(asset.get("raw") or asset),
                    ),
                )

    def list_document_assets(self, knowledge_base_id: str, document_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM document_assets
                WHERE knowledge_base_id = ? AND document_id = ?
                ORDER BY id ASC
                """,
                (knowledge_base_id, document_id),
            ).fetchall()
        return [self._document_asset_row(row) for row in rows]

    def get_document_asset(
        self,
        knowledge_base_id: str,
        document_id: str,
        asset_id: str,
    ) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM document_assets
                WHERE knowledge_base_id = ? AND document_id = ? AND id = ?
                """,
                (knowledge_base_id, document_id, asset_id),
            ).fetchone()
        return self._document_asset_row(row) if row else None

    def list_document_assets_by_ids(
        self,
        knowledge_base_id: str,
        document_id: str,
        asset_ids: list[str],
    ) -> list[dict[str, Any]]:
        if not asset_ids:
            return []
        placeholders = ", ".join("?" for _ in asset_ids)
        with self._connect() as connection:
            rows = connection.execute(
                f"""
                SELECT * FROM document_assets
                WHERE knowledge_base_id = ? AND document_id = ? AND id IN ({placeholders})
                ORDER BY id ASC
                """,
                [knowledge_base_id, document_id, *asset_ids],
            ).fetchall()
        return [self._document_asset_row(row) for row in rows]

    @staticmethod
    def _document_asset_row(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["bbox"] = _json_loads(item.pop("bbox_json", "[]"), [])
        item["table"] = _json_loads(item.pop("table_json", "{}"), {})
        item["raw"] = _json_loads(item.pop("raw_json", "{}"), {})
        item["visual_summary"] = str(
            item["raw"].get("visual_summary")
            or item["raw"].get("vlm_summary")
            or item["raw"].get("image_summary")
            or ""
        )
        return item

    def replace_traceable_chunks(
        self,
        knowledge_base_id: str,
        document_id: str,
        chunks: list[dict[str, Any]],
    ) -> None:
        now = utc_now()
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM traceable_chunks WHERE knowledge_base_id = ? AND document_id = ?",
                (knowledge_base_id, document_id),
            )
            for chunk in chunks:
                text = str(chunk.get("text") or "")
                connection.execute(
                    """
                    INSERT INTO traceable_chunks
                      (knowledge_base_id, document_id, id, chunk_index, text, char_count,
                       token_estimate, source_type, source_block_ids_json, page_start,
                       page_end, bbox_list_json, asset_ids_json, quality_flags_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        knowledge_base_id,
                        document_id,
                        str(chunk["id"]),
                        int(chunk.get("chunk_index") or 0),
                        text,
                        int(chunk.get("char_count") or len(text)),
                        int(chunk.get("token_estimate") or 0),
                        str(chunk.get("source_type") or "text"),
                        _json_dumps(chunk.get("source_block_ids") or []),
                        chunk.get("page_start"),
                        chunk.get("page_end"),
                        _json_dumps(chunk.get("bbox_list") or []),
                        _json_dumps(chunk.get("asset_ids") or []),
                        _json_dumps(chunk.get("quality_flags") or []),
                        now,
                    ),
                )
            connection.execute(
                """
                UPDATE documents
                SET updated_at = ?
                WHERE knowledge_base_id = ? AND id = ?
                """,
                (now, knowledge_base_id, document_id),
            )

    def list_traceable_chunks(self, knowledge_base_id: str, document_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM traceable_chunks
                WHERE knowledge_base_id = ? AND document_id = ?
                ORDER BY chunk_index ASC
                """,
                (knowledge_base_id, document_id),
            ).fetchall()
        return [self._traceable_chunk_row(row) for row in rows]

    def get_traceable_chunk(
        self,
        knowledge_base_id: str,
        document_id: str,
        chunk_id: str,
    ) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM traceable_chunks
                WHERE knowledge_base_id = ? AND document_id = ? AND id = ?
                """,
                (knowledge_base_id, document_id, chunk_id),
            ).fetchone()
        return self._traceable_chunk_row(row) if row else None

    def find_traceable_chunk_by_id(
        self,
        knowledge_base_id: str,
        chunk_id: str,
    ) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM traceable_chunks
                WHERE knowledge_base_id = ? AND id = ?
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (knowledge_base_id, chunk_id),
            ).fetchone()
        return self._traceable_chunk_row(row) if row else None

    @staticmethod
    def _traceable_chunk_row(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["source_block_ids"] = _json_loads(item.pop("source_block_ids_json", "[]"), [])
        item["bbox_list"] = _json_loads(item.pop("bbox_list_json", "[]"), [])
        item["asset_ids"] = _json_loads(item.pop("asset_ids_json", "[]"), [])
        item["quality_flags"] = _json_loads(item.pop("quality_flags_json", "[]"), [])
        return item
    def record_task(
        self,
        task_id: str,
        knowledge_base_id: str,
        document_id: str | None,
        status: str,
        stage: str,
        task_type: str = "",
        error: str | None = None,
        message: str = "",
        correlation_id: str | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        self.ensure_knowledge_base(knowledge_base_id)
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO tasks
                  (task_id, knowledge_base_id, document_id, status, stage, task_type,
                   message, error_stage, error_message, started_at, finished_at,
                   elapsed_seconds, correlation_id, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                  status = excluded.status,
                  stage = excluded.stage,
                  task_type = excluded.task_type,
                  message = excluded.message,
                  error_stage = excluded.error_stage,
                  error_message = excluded.error_message,
                  finished_at = excluded.finished_at,
                  elapsed_seconds = excluded.elapsed_seconds,
                  correlation_id = COALESCE(excluded.correlation_id, tasks.correlation_id),
                  updated_at = excluded.updated_at
                """,
                (
                    task_id,
                    knowledge_base_id,
                    document_id,
                    status,
                    stage,
                    task_type,
                    message,
                    stage if error else None,
                    error,
                    now,
                    now if status in {"succeeded", "failed", "rebuild_required"} else None,
                    0,
                    correlation_id,
                    now,
                    now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM tasks WHERE task_id = ?",
                (task_id,),
            ).fetchone()
        return self._task_row(row)

    def update_task_status(
        self,
        task_id: str,
        status: str,
        error: str | None = None,
        stage: str | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        processed_at = now if status.lower() in {"processed", "completed", "parsed", "indexed", "succeeded"} else None
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE tasks
                SET status = ?,
                    stage = COALESCE(?, stage),
                    error_message = ?,
                    error_stage = CASE WHEN ? IS NOT NULL THEN COALESCE(?, stage) ELSE error_stage END,
                    finished_at = CASE WHEN ? IN ('succeeded', 'failed', 'processed', 'completed', 'parsed', 'indexed', 'rebuild_required') THEN ? ELSE finished_at END,
                    elapsed_seconds = COALESCE(
                        (julianday(?) - julianday(COALESCE(started_at, created_at))) * 86400.0,
                        elapsed_seconds
                    ),
                    updated_at = ?
                WHERE task_id = ?
                """,
                (status, stage, error, error, stage, status, now, now, now, task_id),
            )
            row = connection.execute(
                "SELECT * FROM tasks WHERE task_id = ?",
                (task_id,),
            ).fetchone()
            if row is not None and row["document_id"]:
                connection.execute(
                    """
                    UPDATE documents
                    SET status = ?,
                        updated_at = ?,
                        last_error = ?,
                        processed_at = CASE WHEN ? IS NOT NULL THEN ? ELSE processed_at END
                    WHERE id = ? AND knowledge_base_id = ?
                    """,
                    (
                        status,
                        now,
                        error,
                        processed_at,
                        processed_at,
                        row["document_id"],
                        row["knowledge_base_id"],
                    ),
                )
        if row is None:
            raise KeyError(task_id)
        return self._task_row(row)

    def list_tasks(self, knowledge_base_id: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as connection:
            if knowledge_base_id is None:
                rows = connection.execute(
                    "SELECT * FROM tasks ORDER BY created_at DESC"
                ).fetchall()
            else:
                rows = connection.execute(
                    """
                    SELECT * FROM tasks
                    WHERE knowledge_base_id = ?
                    ORDER BY created_at DESC
                    """,
                    (knowledge_base_id,),
                ).fetchall()
        return [self._task_row(row) for row in rows]

    @staticmethod
    def _task_row(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["error"] = item.get("error_message")
        return item

    def record_model_usage(
        self,
        *,
        provider: str,
        model: str,
        operation: str,
        status: str,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_tokens: int | None = None,
        cache_hit: bool = False,
        workspace: str = "",
        knowledge_base_id: str | None = None,
        document_id: str | None = None,
        chunk_id: str | None = None,
        elapsed_seconds: float = 0,
        error_message: str | None = None,
        raw_json: dict[str, Any] | None = None,
        source_event_id: str | None = None,
        created_at: str | None = None,
        event_kind: str | None = None,
        stage: str = "",
        lifecycle_operation_id: str | None = None,
        task_id: str | None = None,
        query_id: str | None = None,
        correlation_id: str | None = None,
        parent_event_id: str | None = None,
        attempt: int = 1,
        attribution_method: str | None = None,
    ) -> dict[str, Any]:
        now = created_at or utc_now()
        usage_id = f"usage-{uuid4().hex}"
        prompt = max(0, int(prompt_tokens or 0))
        completion = max(0, int(completion_tokens or 0))
        total = max(0, int(total_tokens if total_tokens is not None else prompt + completion))
        resolved_event_kind = event_kind or "model_call"
        resolved_attribution = attribution_method or (
            "source_event" if source_event_id else "explicit"
        )
        with self._connect() as connection:
            if source_event_id:
                existing = connection.execute(
                    "SELECT * FROM model_usage WHERE source_event_id = ?",
                    (source_event_id,),
                ).fetchone()
                if existing is not None:
                    existing_raw = _json_loads(existing["raw_json"], {})
                    merged_raw = {
                        **existing_raw,
                        **(raw_json or {}),
                    }
                    connection.execute(
                        """
                        UPDATE model_usage
                        SET knowledge_base_id = COALESCE(knowledge_base_id, ?),
                            document_id = COALESCE(document_id, ?),
                            chunk_id = COALESCE(chunk_id, ?),
                            lifecycle_operation_id = COALESCE(lifecycle_operation_id, ?),
                            task_id = COALESCE(task_id, ?),
                            query_id = COALESCE(query_id, ?),
                            correlation_id = COALESCE(correlation_id, ?),
                            parent_event_id = COALESCE(parent_event_id, ?),
                            stage = CASE WHEN stage = '' THEN ? ELSE stage END,
                            attribution_method = CASE
                              WHEN ? != '' AND attribution_method IN ('', 'unobservable', 'source_event')
                              THEN ? ELSE attribution_method END,
                            raw_json = ?
                        WHERE source_event_id = ?
                        """,
                        (
                            knowledge_base_id,
                            document_id,
                            chunk_id,
                            lifecycle_operation_id,
                            task_id,
                            query_id,
                            correlation_id,
                            parent_event_id,
                            stage,
                            resolved_attribution,
                            resolved_attribution,
                            _json_dumps(merged_raw),
                            source_event_id,
                        ),
                    )
                    existing = connection.execute(
                        "SELECT * FROM model_usage WHERE source_event_id = ?",
                        (source_event_id,),
                    ).fetchone()
                    return self._model_usage_row(existing)
            connection.execute(
                """
                INSERT INTO model_usage
                  (id, source_event_id, created_at, provider, model, operation, status, prompt_tokens,
                   completion_tokens, total_tokens, cache_hit, workspace,
                  knowledge_base_id, document_id, chunk_id, elapsed_seconds,
                   error_message, event_kind, stage, lifecycle_operation_id, task_id,
                   query_id, correlation_id, parent_event_id, attempt, attribution_method, raw_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    usage_id,
                    source_event_id,
                    now,
                    provider,
                    model,
                    operation,
                    status,
                    prompt,
                    completion,
                    total,
                    1 if cache_hit else 0,
                    workspace,
                    knowledge_base_id,
                    document_id,
                    chunk_id,
                    float(elapsed_seconds or 0),
                    error_message,
                    resolved_event_kind,
                    stage,
                    lifecycle_operation_id,
                    task_id,
                    query_id,
                    correlation_id,
                    parent_event_id,
                    max(1, int(attempt or 1)),
                    resolved_attribution,
                    _json_dumps(raw_json),
                ),
            )
            row = connection.execute(
                "SELECT * FROM model_usage WHERE id = ?",
                (usage_id,),
            ).fetchone()
        return self._model_usage_row(row)

    def list_model_usage(
        self,
        knowledge_base_id: str | None = None,
        date: str | None = None,
        operation: str | None = None,
        model: str | None = None,
        limit: int | None = None,
        descending: bool = False,
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM model_usage WHERE 1 = 1"
        params: list[Any] = []
        if knowledge_base_id:
            sql += " AND knowledge_base_id = ?"
            params.append(knowledge_base_id)
        if date:
            sql += " AND substr(created_at, 1, 10) = ?"
            params.append(date)
        if operation:
            sql += " AND operation = ?"
            params.append(operation)
        if model:
            sql += " AND model = ?"
            params.append(model)
        sql += f" ORDER BY created_at {'DESC' if descending else 'ASC'}"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(max(1, int(limit)))
        with self._connect() as connection:
            rows = connection.execute(sql, params).fetchall()
        return [self._model_usage_row(row) for row in rows]

    @staticmethod
    def _operation_event_filters(**filters: Any) -> tuple[str, list[Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        exact_columns = (
            "knowledge_base_id",
            "document_id",
            "task_id",
            "query_id",
            "lifecycle_operation_id",
            "correlation_id",
            "operation",
            "stage",
            "event_kind",
            "provider",
            "model",
            "status",
            "attribution_method",
        )
        for column in exact_columns:
            value = filters.get(column)
            if value not in (None, ""):
                clauses.append(f"{column} = ?")
                params.append(value)
        if filters.get("date_from"):
            clauses.append("substr(created_at, 1, 10) >= ?")
            params.append(str(filters["date_from"])[:10])
        if filters.get("date_to"):
            clauses.append("substr(created_at, 1, 10) <= ?")
            params.append(str(filters["date_to"])[:10])
        return (" AND ".join(clauses) if clauses else "1 = 1"), params

    def list_operation_events(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        **filters: Any,
    ) -> dict[str, Any]:
        where, params = self._operation_event_filters(**filters)
        with self._connect() as connection:
            total = int(
                connection.execute(
                    f"SELECT COUNT(*) FROM model_usage WHERE {where}",
                    params,
                ).fetchone()[0]
            )
            rows = connection.execute(
                f"""
                SELECT * FROM model_usage
                WHERE {where}
                ORDER BY created_at DESC, id DESC
                LIMIT ? OFFSET ?
                """,
                [*params, max(1, int(limit)), max(0, int(offset))],
            ).fetchall()
        return {
            "items": [self._model_usage_row(row) for row in rows],
            "total": total,
            "limit": max(1, int(limit)),
            "offset": max(0, int(offset)),
        }

    def summarize_operation_event_trends(
        self,
        *,
        bucket: str = "day",
        **filters: Any,
    ) -> list[dict[str, Any]]:
        where, params = self._operation_event_filters(**filters)
        bucket_expression = "substr(created_at, 1, 13)" if bucket == "hour" else "substr(created_at, 1, 10)"
        with self._connect() as connection:
            rows = connection.execute(
                f"""
                SELECT {bucket_expression} AS bucket,
                       COUNT(*) AS total_events,
                       SUM(CASE WHEN event_kind = 'model_call' THEN 1 ELSE 0 END) AS model_calls,
                       SUM(CASE WHEN event_kind = 'model_call' THEN total_tokens ELSE 0 END) AS total_tokens,
                       SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed_events,
                       SUM(CASE WHEN event_kind = 'retry' THEN 1 ELSE 0 END) AS retry_events
                FROM model_usage
                WHERE {where}
                GROUP BY {bucket_expression}
                ORDER BY bucket ASC
                """,
                params,
            ).fetchall()
        return [dict(row) for row in rows]

    def summarize_model_usage(
        self,
        knowledge_base_id: str | None = None,
        date: str | None = None,
    ) -> dict[str, Any]:
        rows = self.list_model_usage(knowledge_base_id=knowledge_base_id, date=date)
        summary = {
            "date": date,
            "knowledge_base_id": knowledge_base_id,
            "total_calls": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "cache_hit": 0,
            "cache_miss": 0,
            "updated_at": None,
            "last_event_at": None,
            "by_operation": {},
            "by_model": {},
            "total_events": len(rows),
            "by_event_kind": {},
        }
        for row in rows:
            event_kind = str(row.get("event_kind") or "model_call")
            summary["by_event_kind"][event_kind] = (
                int(summary["by_event_kind"].get(event_kind) or 0) + 1
            )
            created_at = str(row.get("created_at") or "")
            if created_at and (
                not summary.get("last_event_at")
                or created_at > str(summary["last_event_at"])
            ):
                summary["last_event_at"] = created_at
            if self._is_process_event(row):
                continue
            self._add_usage_to_summary(summary, row)
            self._add_usage_to_summary(
                summary["by_operation"].setdefault(
                    str(row["operation"]),
                    self._empty_usage_group(),
                ),
                row,
            )
            self._add_usage_to_summary(
                summary["by_model"].setdefault(
                    str(row["model"]),
                    self._empty_usage_group(),
                ),
                row,
            )
        return summary

    @staticmethod
    def _is_process_event(row: dict[str, Any]) -> bool:
        if str(row.get("event_kind") or "model_call") != "model_call":
            return True
        raw = row.get("raw_json") if isinstance(row.get("raw_json"), dict) else {}
        return str(raw.get("token_scope") or "") == "process_event"

    @staticmethod
    def _empty_usage_group() -> dict[str, int]:
        return {
            "total_calls": 0,
            "succeeded_calls": 0,
            "failed_calls": 0,
            "fallback_calls": 0,
            "skipped_calls": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "cache_hit": 0,
            "cache_miss": 0,
            "updated_at": None,
            "last_event_at": None,
        }

    @staticmethod
    def _add_usage_to_summary(summary: dict[str, Any], row: dict[str, Any]) -> None:
        summary["total_calls"] += 1
        summary["prompt_tokens"] += int(row["prompt_tokens"] or 0)
        summary["completion_tokens"] += int(row["completion_tokens"] or 0)
        summary["total_tokens"] += int(row["total_tokens"] or 0)
        created_at = str(row.get("created_at") or "")
        if created_at and (not summary.get("updated_at") or created_at > str(summary["updated_at"])):
            summary["updated_at"] = created_at
            summary["last_event_at"] = created_at
        if row["cache_hit"]:
            summary["cache_hit"] += 1
        else:
            summary["cache_miss"] += 1
        status = str(row.get("status") or "")
        if status == "succeeded":
            summary["succeeded_calls"] = summary.get("succeeded_calls", 0) + 1
        elif status == "failed":
            summary["failed_calls"] = summary.get("failed_calls", 0) + 1
        elif status == "fallback":
            summary["fallback_calls"] = summary.get("fallback_calls", 0) + 1
        elif status == "skipped":
            summary["skipped_calls"] = summary.get("skipped_calls", 0) + 1

    @staticmethod
    def _model_usage_row(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["cache_hit"] = bool(item["cache_hit"])
        item["raw_json"] = _json_loads(item.get("raw_json"), {})
        return item

    def record_query(
        self,
        knowledge_base_id: str,
        question: str,
        answer: str,
        mode: str,
        citations: list[dict[str, Any]],
        query_id: str | None = None,
        correlation_id: str | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        resolved_query_id = query_id or f"query-{uuid4().hex}"
        self.ensure_knowledge_base(knowledge_base_id)
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO queries
                  (id, knowledge_base_id, question, answer, mode, correlation_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    resolved_query_id,
                    knowledge_base_id,
                    question,
                    answer,
                    mode,
                    correlation_id,
                    now,
                ),
            )
            for citation in citations:
                connection.execute(
                    """
                    INSERT INTO citations
                      (id, query_id, document_id, chunk_id, title, snippet, score, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"citation-{uuid4().hex}",
                        resolved_query_id,
                        str(citation.get("document_id") or ""),
                        citation.get("chunk_id"),
                        citation.get("title"),
                        citation.get("snippet"),
                        citation.get("score"),
                        json.dumps(citation, ensure_ascii=False),
                    ),
                )
        return self.get_query(resolved_query_id)

    def list_citations(self, query_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM citations
                WHERE query_id = ?
                ORDER BY rowid ASC
                """,
                (query_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_citation(
        self,
        knowledge_base_id: str,
        citation_id: str,
    ) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT c.*, q.answer AS query_answer, q.question AS query_question
                FROM citations c
                JOIN queries q ON q.id = c.query_id
                WHERE q.knowledge_base_id = ? AND c.id = ?
                """,
                (knowledge_base_id, citation_id),
            ).fetchone()
        return dict(row) if row else None

    def get_query(self, query_id: str) -> dict[str, Any]:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT q.*, COUNT(c.id) AS citation_count
                FROM queries q
                LEFT JOIN citations c ON c.query_id = q.id
                WHERE q.id = ?
                GROUP BY q.id
                """,
                (query_id,),
            ).fetchone()
        if row is None:
            raise KeyError(query_id)
        return dict(row)

    def list_queries(self, knowledge_base_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT q.*, COUNT(c.id) AS citation_count
                FROM queries q
                LEFT JOIN citations c ON c.query_id = q.id
                WHERE q.knowledge_base_id = ?
                GROUP BY q.id
                ORDER BY q.created_at DESC
                """,
                (knowledge_base_id,),
            ).fetchall()
        return [dict(row) for row in rows]
