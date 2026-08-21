# Document Management Visual Acceptance Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a knowledge-base-scoped document center, document detail view, chunk preview, and citation verification flow so users can see what was uploaded, processed, chunked, and cited.

**Architecture:** Keep the current lightweight `apps/web` and FastAPI `apps/api` structure. Add product-side chunk preview storage for visual acceptance without replacing LightRAG indexing. All new API routes remain scoped under `/v1/knowledge-bases/{knowledge_base_id}`.

**Tech Stack:** FastAPI, Pydantic, SQLite, unittest, plain HTML/CSS/JavaScript, optional PyMuPDF for PDF preview extraction, Python stdlib ZIP/XML parsing for DOCX preview extraction.

---

## Persistent Role Ownership

- 主智能体: owns integration, scope control, final review, commits.
- 子智能体 A: 产品前端负责人, owns `apps/web/**` UI and frontend tests.
- 子智能体 B: 后端/API 与 RAG 编排负责人, owns `apps/api/**` and API/store tests.
- 子智能体 C: 测试与验收负责人, owns `tests/**` coverage and manual acceptance path.
- 子智能体 D: 上游能力顾问, read-only reference for LightRAG and LightRAG WebUI behavior.

These are persistent product roles. Do not create new phase-specific roles.

## File Structure

Create:

- `apps/api/rag_fusion_api/chunk_preview.py`  
  Product-side preview extraction and simple deterministic chunking. This module only supports visual acceptance and does not replace LightRAG indexing.

- `tests/test_chunk_preview.py`  
  Unit tests for text, Markdown, DOCX extraction, chunk splitting, and failure summaries.

- `tests/test_document_visual_acceptance_api.py`  
  API contract tests for document detail and chunk endpoints.

- `tests/test_web_document_detail.py`  
  Static frontend contract tests for document center/detail/chunk UI wiring.

Modify:

- `apps/api/rag_fusion_api/store.py`  
  Add document metadata columns, chunk preview table, document detail helpers, chunk list helpers, citation enrichment helpers.

- `apps/api/rag_fusion_api/models.py`  
  Add `DocumentDetail`, `DocumentChunk`, and citation fields needed by the UI.

- `apps/api/rag_fusion_api/main.py`  
  Add document detail/chunk endpoints, wire chunk preview generation into upload/text submission, enrich query citations.

- `apps/api/requirements.txt`  
  Add `PyMuPDF>=1.24.0` for PDF preview extraction.

- `apps/web/index.html`  
  Add document detail and chunk preview sections.

- `apps/web/app.js`  
  Fetch document details/chunks, render document center/detail, render enriched citations.

- `apps/web/styles.css`  
  Style document detail, chunk list, citation metadata, and compact controls.

- Existing tests under `tests/`  
  Update API/frontend tests when response shape intentionally grows.

## Implementation Tasks

### Task 1: Store Schema and Document Detail Methods

**Owner:** 子智能体 B, reviewed by 子智能体 C.

**Files:**
- Modify: `apps/api/rag_fusion_api/store.py`
- Modify: `apps/api/rag_fusion_api/models.py`
- Modify: `tests/test_product_store.py`

- [ ] **Step 1: Write failing store tests**

Append these tests to `tests/test_product_store.py`:

```python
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
                    {"chunk_index": 0, "content": "alpha treatment", "source_name": "doc-1.md"},
                    {"chunk_index": 1, "content": "beta control", "source_name": "doc-1.md"},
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
```

- [ ] **Step 2: Run failing tests**

Run:

```powershell
& '.\.venv\Scripts\python.exe' -m unittest tests\test_product_store.py
```

Expected: fail because `record_document()` does not accept `file_size`, `update_task_status()` does not accept `error`, and chunk methods do not exist.

- [ ] **Step 3: Add schema migration helpers and chunk table**

In `apps/api/rag_fusion_api/store.py`, add a private helper near `_initialize()`:

```python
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
```

After the existing `executescript()` call in `_initialize()`, call:

```python
            self._ensure_column(connection, "documents", "file_size", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(connection, "documents", "mime_type", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(connection, "documents", "chunk_count", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(connection, "documents", "last_error", "TEXT")
            self._ensure_column(connection, "documents", "processed_at", "TEXT")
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
                """
            )
```

- [ ] **Step 4: Extend store methods**

Change `record_document()` signature to:

```python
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
    ) -> dict[str, Any]:
```

Insert/update `file_size`, `mime_type`, and `last_error` in the SQL.

Change `update_task_status()` signature to:

```python
    def update_task_status(
        self,
        task_id: str,
        status: str,
        error: str | None = None,
    ) -> dict[str, Any]:
```

When a task has a document, update `documents.status`, `documents.updated_at`, `documents.last_error`, and set `processed_at` to `now` only when `status` matches `processed` or `completed`.

Add these methods:

```python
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
```

- [ ] **Step 5: Extend Pydantic models**

In `apps/api/rag_fusion_api/models.py`, extend `DocumentRecord`:

```python
class DocumentRecord(BaseModel):
    id: str
    knowledge_base_id: str
    title: str
    source_file: str
    status: str
    file_size: int = 0
    mime_type: str = ""
    chunk_count: int = 0
    last_error: str | None = None
    processed_at: str | None = None
    created_at: str
    updated_at: str
```

Add:

```python
class DocumentDetail(DocumentRecord):
    latest_task_id: str | None = None
    latest_task_status: str | None = None
    latest_task_stage: str | None = None
    latest_task_updated_at: str | None = None


class DocumentChunk(BaseModel):
    id: str
    knowledge_base_id: str
    document_id: str
    chunk_index: int
    content: str
    char_count: int
    source_name: str
    created_at: str
```

- [ ] **Step 6: Run store tests**

Run:

```powershell
& '.\.venv\Scripts\python.exe' -m unittest tests\test_product_store.py
```

Expected: all tests in `test_product_store.py` pass.

- [ ] **Step 7: Commit**

```powershell
git add apps/api/rag_fusion_api/store.py apps/api/rag_fusion_api/models.py tests/test_product_store.py
git commit -m "Add document detail and chunk preview storage"
```

### Task 2: Chunk Preview Extraction Module

**Owner:** 子智能体 B, reviewed by 子智能体 C.

**Files:**
- Create: `apps/api/rag_fusion_api/chunk_preview.py`
- Create: `tests/test_chunk_preview.py`
- Modify: `apps/api/requirements.txt`

- [ ] **Step 1: Write failing chunk preview tests**

Create `tests/test_chunk_preview.py`:

```python
import io
import sys
import unittest
import zipfile
from pathlib import Path


API_DIR = Path(__file__).resolve().parents[1] / "apps" / "api"
sys.path.insert(0, str(API_DIR))

from rag_fusion_api.chunk_preview import build_chunk_previews, split_text


class ChunkPreviewTest(unittest.TestCase):
    def test_split_text_creates_stable_chunks(self):
        chunks = split_text("alpha\n\nbeta\n\ngamma", max_chars=10)

        self.assertEqual(
            chunks,
            [
                {"chunk_index": 0, "content": "alpha", "source_name": ""},
                {"chunk_index": 1, "content": "beta", "source_name": ""},
                {"chunk_index": 2, "content": "gamma", "source_name": ""},
            ],
        )

    def test_text_file_preview_uses_filename_as_source(self):
        chunks, error = build_chunk_previews(
            filename="demo.md",
            content=b"# Title\n\nalpha beta",
            content_type="text/markdown",
        )

        self.assertIsNone(error)
        self.assertEqual(chunks[0]["source_name"], "demo.md")
        self.assertIn("Title", chunks[0]["content"])

    def test_docx_preview_extracts_document_xml_text(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr(
                "word/document.xml",
                (
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                    "<w:body><w:p><w:r><w:t>联合治疗</w:t></w:r></w:p></w:body></w:document>"
                ),
            )

        chunks, error = build_chunk_previews(
            filename="demo.docx",
            content=buffer.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )

        self.assertIsNone(error)
        self.assertIn("联合治疗", chunks[0]["content"])

    def test_binary_without_extractor_returns_readable_error(self):
        chunks, error = build_chunk_previews(
            filename="demo.bin",
            content=b"\x00\x01\x02",
            content_type="application/octet-stream",
        )

        self.assertEqual(chunks, [])
        self.assertEqual(error, "该文件类型暂不支持产品侧 chunk 预览")


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run failing tests**

```powershell
& '.\.venv\Scripts\python.exe' -m unittest tests\test_chunk_preview.py
```

Expected: fail because `rag_fusion_api.chunk_preview` does not exist.

- [ ] **Step 3: Implement chunk preview module**

Create `apps/api/rag_fusion_api/chunk_preview.py`:

```python
from __future__ import annotations

import re
import zipfile
from html import unescape
from io import BytesIO
from typing import Any
from xml.etree import ElementTree


TEXT_EXTENSIONS = {".txt", ".md", ".markdown", ".csv", ".json"}
WORD_NAMESPACE = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def build_chunk_previews(
    filename: str,
    content: bytes,
    content_type: str,
    max_chars: int = 1200,
) -> tuple[list[dict[str, Any]], str | None]:
    lower_name = filename.lower()
    try:
        if any(lower_name.endswith(extension) for extension in TEXT_EXTENSIONS) or content_type.startswith("text/"):
            text = content.decode("utf-8", errors="replace")
        elif lower_name.endswith(".docx"):
            text = extract_docx_text(content)
        elif lower_name.endswith(".pdf"):
            text = extract_pdf_text(content)
        else:
            return [], "该文件类型暂不支持产品侧 chunk 预览"
    except Exception as exc:
        return [], f"chunk 预览生成失败: {exc}"

    chunks = split_text(text, max_chars=max_chars)
    for chunk in chunks:
        chunk["source_name"] = filename
    if not chunks:
        return [], "未提取到可预览文本"
    return chunks, None


def split_text(text: str, max_chars: int = 1200) -> list[dict[str, Any]]:
    normalized = re.sub(r"\r\n?", "\n", text)
    paragraphs = [paragraph.strip() for paragraph in re.split(r"\n{2,}", normalized) if paragraph.strip()]
    chunks: list[dict[str, Any]] = []
    current = ""
    for paragraph in paragraphs:
        candidate = paragraph if not current else f"{current}\n\n{paragraph}"
        if len(candidate) <= max_chars:
            current = candidate
            continue
        if current:
            chunks.append({"chunk_index": len(chunks), "content": current, "source_name": ""})
        while len(paragraph) > max_chars:
            chunks.append(
                {
                    "chunk_index": len(chunks),
                    "content": paragraph[:max_chars].strip(),
                    "source_name": "",
                }
            )
            paragraph = paragraph[max_chars:].strip()
        current = paragraph
    if current:
        chunks.append({"chunk_index": len(chunks), "content": current, "source_name": ""})
    return chunks


def extract_docx_text(content: bytes) -> str:
    with zipfile.ZipFile(BytesIO(content)) as archive:
        xml_bytes = archive.read("word/document.xml")
    root = ElementTree.fromstring(xml_bytes)
    texts = [node.text or "" for node in root.iter(f"{WORD_NAMESPACE}t")]
    return unescape("\n".join(text for text in texts if text.strip()))


def extract_pdf_text(content: bytes) -> str:
    import fitz

    text_parts: list[str] = []
    with fitz.open(stream=content, filetype="pdf") as document:
        for page in document:
            text_parts.append(page.get_text("text"))
    return "\n\n".join(text_parts)
```

- [ ] **Step 4: Add PDF extraction dependency**

Append to `apps/api/requirements.txt`:

```text
PyMuPDF>=1.24.0
```

- [ ] **Step 5: Run chunk preview tests**

```powershell
& '.\.venv\Scripts\python.exe' -m unittest tests\test_chunk_preview.py
```

Expected: all tests pass. If PyMuPDF is not installed yet, these tests still pass because they do not import PDF extraction unless a PDF is processed.

- [ ] **Step 6: Commit**

```powershell
git add apps/api/rag_fusion_api/chunk_preview.py apps/api/requirements.txt tests/test_chunk_preview.py
git commit -m "Add product-side chunk preview extraction"
```

### Task 3: Document Detail and Chunk API Endpoints

**Owner:** 子智能体 B, reviewed by 子智能体 C.

**Files:**
- Create: `tests/test_document_visual_acceptance_api.py`
- Modify: `apps/api/rag_fusion_api/main.py`
- Modify: `apps/api/rag_fusion_api/models.py`

- [ ] **Step 1: Write failing API tests**

Create `tests/test_document_visual_acceptance_api.py`:

```python
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient


API_DIR = Path(__file__).resolve().parents[1] / "apps" / "api"
sys.path.insert(0, str(API_DIR))

from rag_fusion_api.config import Settings
from rag_fusion_api.main import app, get_settings
from rag_fusion_api.store import ProductStore


class DocumentVisualAcceptanceApiTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "product.sqlite3"

        def settings_override():
            return Settings(product_db_path=str(self.db_path))

        app.dependency_overrides[get_settings] = settings_override
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        self.temp_dir.cleanup()

    def test_document_detail_returns_latest_task_and_metadata(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-1", "Doc 1", "doc-1.pdf", "failed", last_error="parse failed")
        store.record_task("task-1", "kb-a", "doc-1", "failed", "ingestion_full")

        response = self.client.get("/v1/knowledge-bases/kb-a/documents/doc-1")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["id"], "doc-1")
        self.assertEqual(body["last_error"], "parse failed")
        self.assertEqual(body["latest_task_id"], "task-1")

    def test_document_detail_is_knowledge_base_scoped(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-1", "Doc 1", "doc-1.pdf", "processed")

        response = self.client.get("/v1/knowledge-bases/kb-b/documents/doc-1")

        self.assertEqual(response.status_code, 404)

    def test_document_chunks_support_limit_offset_and_query(self):
        store = ProductStore(self.db_path)
        store.record_document("kb-a", "doc-1", "Doc 1", "doc-1.md", "processed")
        store.replace_document_chunks(
            "kb-a",
            "doc-1",
            [
                {"chunk_index": 0, "content": "alpha", "source_name": "doc-1.md"},
                {"chunk_index": 1, "content": "beta", "source_name": "doc-1.md"},
            ],
        )

        response = self.client.get("/v1/knowledge-bases/kb-a/documents/doc-1/chunks?q=beta&limit=5&offset=0")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()[0]["content"], "beta")
```

- [ ] **Step 2: Run failing API tests**

```powershell
& '.\.venv\Scripts\python.exe' -m unittest tests\test_document_visual_acceptance_api.py
```

Expected: fail because document detail and chunk routes do not exist.

- [ ] **Step 3: Import response models**

In `apps/api/rag_fusion_api/main.py`, add `DocumentDetail` and `DocumentChunk` to the models import list.

- [ ] **Step 4: Add API routes**

Add after the existing document list route. Define the `/chunks` route before the generic `{document_id:path}` route so the path converter does not consume `/chunks` as part of the document id:

```python
@app.get(
    "/v1/knowledge-bases/{knowledge_base_id}/documents/{document_id:path}/chunks",
    response_model=list[DocumentChunk],
)
def list_document_chunks(
    knowledge_base_id: str,
    document_id: str,
    q: str | None = None,
    limit: int = 20,
    offset: int = 0,
    store: ProductStore = Depends(get_store),
) -> list[dict]:
    if limit < 1 or limit > 100:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 100")
    if offset < 0:
        raise HTTPException(status_code=400, detail="offset must be greater than or equal to 0")
    document = store.get_document(knowledge_base_id, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return store.list_document_chunks(knowledge_base_id, document_id, query=q, limit=limit, offset=offset)


@app.get(
    "/v1/knowledge-bases/{knowledge_base_id}/documents/{document_id:path}",
    response_model=DocumentDetail,
)
def get_document_detail(
    knowledge_base_id: str,
    document_id: str,
    store: ProductStore = Depends(get_store),
) -> dict:
    document = store.get_document(knowledge_base_id, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return document
```

- [ ] **Step 5: Run API tests**

```powershell
& '.\.venv\Scripts\python.exe' -m unittest tests\test_document_visual_acceptance_api.py
```

Expected: all tests pass.

- [ ] **Step 6: Run related API test suite**

```powershell
& '.\.venv\Scripts\python.exe' -m unittest tests\test_product_api_persistence.py tests\test_document_visual_acceptance_api.py
```

Expected: all tests pass.

- [ ] **Step 7: Commit**

```powershell
git add apps/api/rag_fusion_api/main.py apps/api/rag_fusion_api/models.py tests/test_document_visual_acceptance_api.py
git commit -m "Add document detail and chunk preview API"
```

### Task 4: Generate Chunk Previews During Upload and Text Submission

**Owner:** 子智能体 B, reviewed by 子智能体 C.

**Files:**
- Modify: `apps/api/rag_fusion_api/main.py`
- Modify: `tests/test_product_api_persistence.py`

- [ ] **Step 1: Add failing integration tests**

Append to `tests/test_product_api_persistence.py`:

```python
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
        response = self.client.post(
            "/v1/knowledge-bases/kb-a/documents/files",
            files={"file": ("demo.md", b"# Demo\n\nalpha", "text/markdown")},
        )
        document = self.client.get("/v1/knowledge-bases/kb-a/documents/kb-a/demo.md")
        chunks = self.client.get("/v1/knowledge-bases/kb-a/documents/kb-a/demo.md/chunks")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(document.json()["file_size"], len(b"# Demo\n\nalpha"))
        self.assertEqual(document.json()["mime_type"], "text/markdown")
        self.assertEqual(document.json()["chunk_count"], 1)
        self.assertIn("Demo", chunks.json()[0]["content"])
```

- [ ] **Step 2: Run failing integration tests**

```powershell
& '.\.venv\Scripts\python.exe' -m unittest tests\test_product_api_persistence.py
```

Expected: fail because upload/text routes do not generate chunks or metadata yet.

- [ ] **Step 3: Wire chunk preview into `insert_texts()`**

In `apps/api/rag_fusion_api/main.py`, import:

```python
from .chunk_preview import build_chunk_previews
```

After `store.record_document(...)` in `insert_texts()`, add:

```python
    chunks, preview_error = build_chunk_previews(
        filename=source.split("/")[-1],
        content="\n\n".join(request.texts).encode("utf-8"),
        content_type="text/plain",
    )
    if chunks:
        store.replace_document_chunks(knowledge_base_id, result.document_id, chunks)
    if preview_error:
        store.record_document(
            knowledge_base_id=knowledge_base_id,
            document_id=result.document_id,
            title=source.split("/")[-1],
            source_file=source,
            status="submitted",
            last_error=preview_error,
        )
```

- [ ] **Step 4: Wire chunk preview into `upload_file()`**

Change the `store.record_document(...)` call in `upload_file()` to include:

```python
        file_size=len(content),
        mime_type=file.content_type or "application/octet-stream",
```

After recording the document, add:

```python
    chunks, preview_error = build_chunk_previews(
        filename=filename,
        content=content,
        content_type=file.content_type or "application/octet-stream",
    )
    if chunks:
        store.replace_document_chunks(knowledge_base_id, document_id, chunks)
    if preview_error:
        store.record_document(
            knowledge_base_id=knowledge_base_id,
            document_id=document_id,
            title=filename,
            source_file=filename,
            status="submitted",
            file_size=len(content),
            mime_type=file.content_type or "application/octet-stream",
            last_error=preview_error,
        )
```

- [ ] **Step 5: Run API integration tests**

```powershell
& '.\.venv\Scripts\python.exe' -m unittest tests\test_product_api_persistence.py tests\test_document_visual_acceptance_api.py tests\test_chunk_preview.py
```

Expected: all tests pass.

- [ ] **Step 6: Commit**

```powershell
git add apps/api/rag_fusion_api/main.py tests/test_product_api_persistence.py
git commit -m "Generate chunk previews during document ingestion"
```

### Task 5: Citation Enrichment for Query Results

**Owner:** 子智能体 B, reviewed by 子智能体 C.

**Files:**
- Modify: `apps/api/rag_fusion_api/store.py`
- Modify: `apps/api/rag_fusion_api/main.py`
- Modify: `apps/api/rag_fusion_api/models.py`
- Modify: `tests/test_product_api_persistence.py`

- [ ] **Step 1: Add failing citation enrichment test**

In `FakeLightRagClient.query_data()` in `tests/test_product_api_persistence.py`, keep the existing citation. Add this test:

```python
    def test_query_response_uses_product_chunk_snippet_when_citation_has_no_snippet(self):
        def query_without_snippet(question, mode, top_k):
            return QueryResponse(
                answer="generated answer",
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
        self.assertEqual(response.json()["citations"][0]["snippet"], "alpha chunk preview")
```

- [ ] **Step 2: Run failing test**

```powershell
& '.\.venv\Scripts\python.exe' -m unittest tests\test_product_api_persistence.py
```

Expected: fail because query response does not enrich missing snippets.

- [ ] **Step 3: Add store helper**

Add to `ProductStore`:

```python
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
```

- [ ] **Step 4: Enrich citations before returning query response**

In `query()` in `apps/api/rag_fusion_api/main.py`, build enriched citation models before `store.record_query()`:

```python
    enriched_citations = []
    for citation in result.citations:
        citation_data = citation.model_dump()
        if not citation_data.get("snippet") and citation_data.get("document_id"):
            chunk = store.first_document_chunk(knowledge_base_id, citation_data["document_id"])
            if chunk:
                citation_data["snippet"] = chunk["content"]
                citation_data["chunk_id"] = citation_data.get("chunk_id") or chunk["id"]
        enriched_citations.append(citation_data)
```

Use `enriched_citations` in `store.record_query(...)`, then return:

```python
    return QueryResponse(answer=result.answer, citations=enriched_citations, raw=result.raw)
```

- [ ] **Step 5: Run query tests**

```powershell
& '.\.venv\Scripts\python.exe' -m unittest tests\test_product_api_persistence.py tests\test_product_store.py
```

Expected: all tests pass.

- [ ] **Step 6: Commit**

```powershell
git add apps/api/rag_fusion_api/store.py apps/api/rag_fusion_api/main.py apps/api/rag_fusion_api/models.py tests/test_product_api_persistence.py
git commit -m "Enrich query citations with product chunk snippets"
```

### Task 6: Frontend Document Detail and Chunk Preview UI

**Owner:** 子智能体 A, reviewed by 子智能体 C.

**Files:**
- Create: `tests/test_web_document_detail.py`
- Modify: `apps/web/index.html`
- Modify: `apps/web/app.js`
- Modify: `apps/web/styles.css`

- [ ] **Step 1: Write failing frontend contract tests**

Create `tests/test_web_document_detail.py`:

```python
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class WebDocumentDetailTest(unittest.TestCase):
    def setUp(self):
        self.html = (ROOT / "apps" / "web" / "index.html").read_text(encoding="utf-8")
        self.javascript = (ROOT / "apps" / "web" / "app.js").read_text(encoding="utf-8")
        self.styles = (ROOT / "apps" / "web" / "styles.css").read_text(encoding="utf-8")

    def test_document_detail_ui_mount_points_exist(self):
        self.assertIn('id="documentDetailOutput"', self.html)
        self.assertIn('id="chunkSearchInput"', self.html)
        self.assertIn('id="documentChunksOutput"', self.html)

    def test_document_detail_fetches_scoped_api(self):
        self.assertIn("loadDocumentDetail", self.javascript)
        self.assertIn("/documents/${encodeURIComponent(documentId)}", self.javascript)
        self.assertIn("/chunks?q=", self.javascript)

    def test_document_detail_has_dedicated_styles(self):
        self.assertIn(".documentDetail", self.styles)
        self.assertIn(".chunkList", self.styles)
        self.assertIn(".chunkItem", self.styles)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run failing frontend tests**

```powershell
& '.\.venv\Scripts\python.exe' -m unittest tests\test_web_document_detail.py
```

Expected: fail because the UI mount points and functions do not exist.

- [ ] **Step 3: Add HTML mount points**

In `apps/web/index.html`, inside the left panel after the existing `已入库文档` section, add:

```html
          <section class="stateSection documentDetail" aria-label="文档详情">
            <div class="sectionHeader">
              <h3>文档详情</h3>
              <input id="chunkSearchInput" class="compactInput" placeholder="筛选当前文档片段" />
            </div>
            <div id="documentDetailOutput" class="detailOutput">选择一个文档查看详情。</div>
            <div id="documentChunksOutput" class="chunkList"></div>
          </section>
```

- [ ] **Step 4: Wire elements and document click behavior**

In `apps/web/app.js`, add element references:

```javascript
  documentDetailOutput: document.querySelector("#documentDetailOutput"),
  chunkSearchInput: document.querySelector("#chunkSearchInput"),
  documentChunksOutput: document.querySelector("#documentChunksOutput"),
```

Add state:

```javascript
  selectedDocumentId: "",
```

In the `renderCompactList(elements.documentsOutput, ...)` call, after rendering the title and detail, add a button:

```javascript
      const button = document.createElement("button");
      button.type = "button";
      button.className = "inlineAction";
      button.textContent = "查看";
      button.addEventListener("click", () => loadDocumentDetail(documentRecord.id));
      row.appendChild(button);
```

- [ ] **Step 5: Add document detail rendering functions**

Add to `apps/web/app.js`:

```javascript
async function loadDocumentDetail(documentId) {
  const knowledgeBaseId = currentKnowledgeBaseId();
  const encodedKnowledgeBaseId = encodeURIComponent(knowledgeBaseId);
  state.selectedDocumentId = documentId;
  elements.documentDetailOutput.textContent = "正在读取文档详情...";
  elements.documentChunksOutput.textContent = "";
  const query = elements.chunkSearchInput.value.trim();
  const [documentRecord, chunks] = await Promise.all([
    requestJson(`/v1/knowledge-bases/${encodedKnowledgeBaseId}/documents/${encodeURIComponent(documentId)}`),
    requestJson(
      `/v1/knowledge-bases/${encodedKnowledgeBaseId}/documents/${encodeURIComponent(documentId)}/chunks?q=${encodeURIComponent(query)}&limit=20&offset=0`
    ),
  ]);
  renderDocumentDetail(documentRecord);
  renderDocumentChunks(chunks || []);
}

function renderDocumentDetail(documentRecord) {
  elements.documentDetailOutput.textContent = "";
  const summary = document.createElement("div");
  summary.className = "detailGrid";
  const fields = [
    ["文件名", documentRecord.title],
    ["状态", label(documentRecord.status)],
    ["大小", `${documentRecord.file_size || 0} 字节`],
    ["类型", documentRecord.mime_type || "-"],
    ["片段数", documentRecord.chunk_count || 0],
    ["最近任务", documentRecord.latest_task_id || "-"],
    ["失败原因", documentRecord.last_error || "-"],
  ];
  for (const [name, value] of fields) {
    const item = document.createElement("div");
    item.innerHTML = `<span>${name}</span><strong></strong>`;
    item.querySelector("strong").textContent = String(value);
    summary.appendChild(item);
  }
  elements.documentDetailOutput.appendChild(summary);
}

function renderDocumentChunks(chunks) {
  elements.documentChunksOutput.textContent = "";
  if (!chunks.length) {
    elements.documentChunksOutput.textContent = "暂无可预览片段。";
    return;
  }
  for (const chunk of chunks) {
    const item = document.createElement("article");
    item.className = "chunkItem";
    const heading = document.createElement("strong");
    heading.textContent = `片段 ${chunk.chunk_index + 1} | ${chunk.char_count} 字`;
    const body = document.createElement("p");
    body.textContent = chunk.content;
    item.appendChild(heading);
    item.appendChild(body);
    elements.documentChunksOutput.appendChild(item);
  }
}
```

- [ ] **Step 6: Add chunk search listener**

At the bottom of `apps/web/app.js`, add:

```javascript
elements.chunkSearchInput.addEventListener("change", () => {
  if (state.selectedDocumentId) loadDocumentDetail(state.selectedDocumentId);
});
```

- [ ] **Step 7: Add CSS**

Append to `apps/web/styles.css`:

```css
.sectionHeader {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.compactInput {
  min-width: 180px;
  max-width: 260px;
}

.documentDetail {
  border-top: 1px solid var(--border);
  padding-top: 14px;
}

.detailGrid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
  gap: 10px;
}

.detailGrid div {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px;
  background: var(--surface-muted);
}

.detailGrid span {
  display: block;
  color: var(--muted);
  font-size: 12px;
}

.chunkList {
  display: grid;
  gap: 10px;
  margin-top: 12px;
}

.chunkItem {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px;
  background: var(--surface);
}

.chunkItem p {
  margin: 8px 0 0;
  white-space: pre-wrap;
}

.inlineAction {
  flex-shrink: 0;
  padding: 6px 10px;
}
```

- [ ] **Step 8: Run frontend tests and syntax check**

```powershell
& '.\.venv\Scripts\python.exe' -m unittest tests\test_web_document_detail.py tests\test_web_file_upload.py tests\test_web_processing_progress.py
node --check apps\web\app.js
```

Expected: all tests pass and `node --check` exits with code 0.

- [ ] **Step 9: Commit**

```powershell
git add apps/web/index.html apps/web/app.js apps/web/styles.css tests/test_web_document_detail.py
git commit -m "Add document detail and chunk preview UI"
```

### Task 7: Frontend Citation Verification Panel

**Owner:** 子智能体 A, reviewed by 子智能体 C.

**Files:**
- Modify: `apps/web/app.js`
- Modify: `apps/web/styles.css`
- Modify: `tests/test_web_document_detail.py`

- [ ] **Step 1: Add failing citation UI test**

Append to `tests/test_web_document_detail.py`:

```python
    def test_citation_panel_renders_document_and_snippet_metadata(self):
        self.assertIn("renderCitations", self.javascript)
        self.assertIn("citationMeta", self.javascript)
        self.assertIn("citationSnippet", self.javascript)
        self.assertIn(".citationMeta", self.styles)
        self.assertIn(".citationSnippet", self.styles)
```

- [ ] **Step 2: Run failing test**

```powershell
& '.\.venv\Scripts\python.exe' -m unittest tests\test_web_document_detail.py
```

Expected: fail because `citationMeta` and `citationSnippet` are not used yet.

- [ ] **Step 3: Replace citation rendering detail**

In `renderCitations(citations)` in `apps/web/app.js`, replace the citation detail creation with:

```javascript
    const meta = document.createElement("div");
    meta.className = "citationMeta";
    meta.textContent = [
      citation.document_id ? `文档: ${citation.document_id}` : "",
      citation.chunk_id ? `片段: ${citation.chunk_id}` : "",
      citation.score !== null && citation.score !== undefined ? `分数: ${citation.score}` : "",
    ].filter(Boolean).join(" | ");

    const snippet = document.createElement("p");
    snippet.className = "citationSnippet";
    snippet.textContent = citation.snippet || "该引用未返回可展示片段。";

    item.appendChild(meta);
    item.appendChild(snippet);
```

Keep the existing title element before this metadata.

- [ ] **Step 4: Add citation styles**

Append to `apps/web/styles.css`:

```css
.citationMeta {
  color: var(--muted);
  font-size: 12px;
  margin-top: 4px;
}

.citationSnippet {
  margin: 8px 0 0;
  white-space: pre-wrap;
}
```

- [ ] **Step 5: Run frontend tests**

```powershell
& '.\.venv\Scripts\python.exe' -m unittest tests\test_web_document_detail.py tests\test_web_file_upload.py tests\test_web_processing_progress.py
node --check apps\web\app.js
```

Expected: all tests pass and JavaScript syntax check passes.

- [ ] **Step 6: Commit**

```powershell
git add apps/web/app.js apps/web/styles.css tests/test_web_document_detail.py
git commit -m "Improve citation verification display"
```

### Task 8: Full Verification and Manual Acceptance Notes

**Owner:** 子智能体 C, integrated by 主智能体.

**Files:**
- Modify: `docs/daily/2026-06-22.md`

- [ ] **Step 1: Run full automated tests**

```powershell
& '.\.venv\Scripts\python.exe' -m unittest discover -s tests
node --check apps\web\app.js
```

Expected: all Python tests pass and JavaScript syntax check exits with code 0.

- [ ] **Step 2: Run optional dependency check**

```powershell
& '.\.venv\Scripts\python.exe' -c "import fitz; print('pymupdf-ok')"
```

Expected: prints `pymupdf-ok`. If this fails, install API dependencies before manual PDF chunk preview validation:

```powershell
& '.\.venv\Scripts\python.exe' -m pip install -r apps\api\requirements.txt
```

- [ ] **Step 3: Start local API for manual validation**

```powershell
& '.\.venv\Scripts\python.exe' -m uvicorn rag_fusion_api.main:app --app-dir apps/api --host 127.0.0.1 --port 8081
```

Expected: API starts on `http://127.0.0.1:8081`.

- [ ] **Step 4: Start local web UI**

In a second terminal:

```powershell
& '.\scripts\start-web.ps1'
```

Expected: web UI starts and prints a local URL.

- [ ] **Step 5: Manual acceptance with the 联合治疗 PDF**

Use a PDF from:

```text
I:\codex\本地RAG\联合治疗-共识推荐+参考文献
```

Manual checks:

- Create or select a test knowledge base.
- Upload the PDF in quick mode first.
- Confirm the document appears in 已入库文档.
- Click 查看.
- Confirm 文档详情 shows file size, type, status, task, and chunk count.
- Confirm chunk preview contains readable medical text.
- Ask a question based on the PDF.
- Confirm 引用来源 shows document metadata and a snippet.
- If processing fails, confirm the UI shows a readable failure reason.

- [ ] **Step 6: Update daily note**

Append to `docs/daily/2026-06-22.md`:

```markdown

## 文档管理与可视化验收实施结果

- 新增知识库级文档详情与 chunk 预览能力。
- 前端新增文档详情、chunk 预览和引用验收展示。
- 自动化验证：`python -m unittest discover -s tests` 通过；`node --check apps\web\app.js` 通过。
- 人工验收样本：`I:\codex\本地RAG\联合治疗-共识推荐+参考文献`。
- 已知限制：chunk 预览是产品侧验收数据，不替代 LightRAG 内部索引；PDF 预览依赖 PyMuPDF。
```

- [ ] **Step 7: Commit verification note**

```powershell
git add docs/daily/2026-06-22.md
git commit -m "Document visual acceptance verification results"
```

## Final Verification Command Set

Run before declaring the feature complete:

```powershell
& '.\.venv\Scripts\python.exe' -m unittest discover -s tests
node --check apps\web\app.js
git status --short
```

Expected:

- Python reports all tests passing.
- Node syntax check exits with code 0.
- `git status --short` is empty after final commit.

## Self-Review

Spec coverage:

- 文档中心: Task 6 updates document list actions and detail area.
- 文档详情: Task 1 and Task 3 add store/API detail data; Task 6 renders it.
- 处理状态、最近任务、失败原因: Task 1 store fields and Task 3 API response expose them.
- chunk 预览: Task 1 stores chunks, Task 2 extracts them, Task 3 exposes them, Task 6 renders them.
- 问答引用来源: Task 5 enriches API citations, Task 7 renders citation metadata and snippets.
- 中文前端文案: Task 6 and Task 7 use Chinese UI labels.
- LightRAG WebUI 边界: implementation keeps current plain web app and does not migrate upstream WebUI.

Placeholder scan:

- The plan contains no placeholder markers or unspecified implementation steps.
- Each code-changing task includes concrete files, code snippets, commands, and expected outcomes.

Type consistency:

- `DocumentDetail` extends `DocumentRecord`.
- `DocumentChunk` matches `document_chunks` table fields.
- API route names match frontend fetch paths.
- Store method names are consistent across tests and implementation steps.
