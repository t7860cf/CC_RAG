# Single Document Ingestion Workflow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use the fixed long-running project roles from `docs/subagents.md`. The main agent coordinates integration. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the first working version of the single-document ingestion workflow: upload, file profiling, one recommended parse/index plan, parse preview, traceable chunks, manual confirm indexing, elapsed task status, and citation source traceback.

**Architecture:** Add a product-owned ingestion layer in `apps/api` that stores original files, profiles, source blocks, assets, traceable chunks, and task state before LightRAG indexing. Add a dedicated React wizard page in `apps/web` that consumes only Product API endpoints and keeps existing parse/index/debug pages as advanced tools. Verification is split between backend unit tests, frontend contract tests, and one manual/e2e acceptance path using the `联合治疗-共识推荐+参考文献` PDFs.

**Tech Stack:** FastAPI, SQLite, current ProductStore, RAG-Anything/MinerU adapter, LightRAG adapter, Vite React TypeScript, unittest-based Python tests, existing static frontend contract tests.

---

## Current Constraints

- Keep existing dirty MinerU/offline-model changes; do not revert them.
- Do not modify upstream `..\upstream\LightRAG` or `..\upstream\RAG-Anything`.
- Do not directly call LightRAG or RAG-Anything from the frontend.
- Do not implement auto fallback. The recommendation is unique and parse failures must surface.
- Manual confirm is required before indexing.
- If LightRAG cannot delete one document from an index, replacement must rebuild the current knowledge-base workspace rather than only hiding the old document in Product API.

## File Structure

### Backend

- Create `apps/api/rag_fusion_api/ingestion.py`
  - File profiling, recommendation strategy, content hash, source block normalization, traceable chunk generation, elapsed task helpers.
- Modify `apps/api/rag_fusion_api/store.py`
  - Add tables and methods for document profiles, source blocks, document assets, traceable chunks, ingestion task updates, duplicate lookup, replacement state.
- Modify `apps/api/rag_fusion_api/models.py`
  - Add Pydantic response models for ingestion upload, profile, recommendation, source blocks, assets, traceable chunks, confirm-index, citation source.
- Modify `apps/api/rag_fusion_api/main.py`
  - Add upload/profile/parse-preview/confirm-index/source/citation routes.
  - Keep existing `/documents/parse`, `/documents/files`, `/documents/texts` routes for advanced POC tools.
- Modify `apps/api/rag_fusion_api/raganything_client.py`
  - Reuse current parse result; no broad refactor.
- Test `tests/test_single_document_ingestion_api.py`
  - New end-to-end API-level tests using fake parser and fake LightRAG client.
- Modify `tests/test_product_store.py`
  - Store-level coverage for duplicate lookup and traceable source data.

### Frontend

- Create `apps/web/src/api/ingestion.ts`
  - Typed client for upload, parse preview, source blocks, chunks, assets, confirm index, citation source.
- Create `apps/web/src/pages/DocumentIngestionWizardPage.tsx`
  - Main wizard page.
- Create `apps/web/src/components/ingestion/FileProfilePanel.tsx`
  - File profile and unique recommendation.
- Create `apps/web/src/components/ingestion/SourcePreviewPanel.tsx`
  - Original/source block preview with selected block state.
- Create `apps/web/src/components/ingestion/TraceableChunkPanel.tsx`
  - Chunk list with selected chunk state and quality flags.
- Create `apps/web/src/components/ingestion/StructuredAssetPanel.tsx`
  - Table/image/equation source view.
- Create `apps/web/src/components/ingestion/IngestionTaskStatus.tsx`
  - Stage, status, elapsed time, error reason.
- Modify `apps/web/src/app/routes.ts`
  - Add `document-ingestion` route labelled `文档入库`.
- Modify `apps/web/src/app/App.tsx`
  - Render the new page.
- Modify `apps/web/src/api/query.ts` and `apps/web/src/components/query/CitationPanel.tsx`
  - Preserve citation fields needed for traceback and add source lookup hook in the UI.
- Test `tests/test_web_single_document_ingestion.py`
  - Static contract tests for route, page, API wiring, manual confirm, source/chunk interaction names, and elapsed status text.

### Verification

- Create `tests/test_single_document_ingestion_acceptance.py`
  - API-level fake acceptance path: upload -> profile -> parse preview -> chunk source mapping -> confirm index -> query citation source.
- Keep full suite command: `.\.venv\Scripts\python.exe -m unittest discover -s tests`
- Keep frontend build command: `cd apps\web; npm run build`

---

### Task 1: Backend Store And Models

**Owner:** Backend/API 与 RAG 编排负责人

**Files:**
- Modify: `apps/api/rag_fusion_api/store.py`
- Modify: `apps/api/rag_fusion_api/models.py`
- Test: `tests/test_product_store.py`
- Test: `tests/test_single_document_ingestion_api.py`

- [ ] **Step 1: Add failing store tests**

Add tests that prove the store can persist and retrieve profile/source/chunk/asset data:

```python
def test_store_records_profile_source_blocks_assets_and_traceable_chunks(self):
    store = ProductStore(db_path)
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
    store.save_document_profile("kb-a", "doc-1", {"file_type": "pdf", "page_count": 1})
    store.replace_source_blocks("kb-a", "doc-1", [
        {"id": "block-1", "block_index": 0, "page_idx": 0, "block_type": "text", "text": "alpha", "bbox": [1, 2, 3, 4]},
    ])
    store.replace_document_assets("kb-a", "doc-1", [
        {"id": "asset-1", "asset_type": "table", "page_idx": 0, "table": {"rows": [[{"text": "A"}]]}},
    ])
    store.replace_traceable_chunks("kb-a", "doc-1", [
        {"id": "chunk-1", "chunk_index": 0, "text": "alpha", "source_block_ids": ["block-1"], "source_type": "text"},
    ])

    assert store.get_document_profile("kb-a", "doc-1")["file_type"] == "pdf"
    assert store.list_source_blocks("kb-a", "doc-1")[0]["id"] == "block-1"
    assert store.list_traceable_chunks("kb-a", "doc-1")[0]["source_block_ids"] == ["block-1"]
    assert store.get_document_asset("kb-a", "doc-1", "asset-1")["asset_type"] == "table"
```

- [ ] **Step 2: Run store tests and verify failure**

Run:

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_product_store
```

Expected: failure because the new store methods do not exist.

- [ ] **Step 3: Implement schema migration and store methods**

Add these tables in `ProductStore._initialize()`:

```sql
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
```

Add explicit JSON serialization/deserialization helpers in `store.py`; do not return raw JSON strings from store methods.

- [ ] **Step 4: Add models**

Add Pydantic models in `models.py` for:

```python
class FileProfile(BaseModel):
    file_type: str
    page_count: int | None = None
    has_text_layer: bool | None = None
    is_scanned_likely: bool = False
    table_density: str = "none"
    image_count: int = 0
    equation_likely: bool = False
    language: str | None = None
    file_size_bytes: int = 0
    duplicate_state: str = "none"
    estimated_parse_seconds: int | None = None
    estimated_index_seconds: int | None = None

class Recommendation(BaseModel):
    parser: str
    parse_method: str
    indexing_mode: str
    reason: list[str] = Field(default_factory=list)
    risk_flags: list[str] = Field(default_factory=list)

class SourceBlock(BaseModel):
    id: str
    block_index: int
    page_idx: int | None = None
    block_type: str
    text: str = ""
    bbox: list[float] = Field(default_factory=list)
    asset_id: str | None = None
    source_chunk_ids: list[str] = Field(default_factory=list)

class DocumentAsset(BaseModel):
    id: str
    asset_type: str
    page_idx: int | None = None
    bbox: list[float] = Field(default_factory=list)
    caption: str = ""
    ocr_text: str = ""
    table: dict[str, Any] = Field(default_factory=dict)

class TraceableChunk(BaseModel):
    id: str
    chunk_index: int
    text: str
    char_count: int
    source_type: str
    source_block_ids: list[str]
    page_start: int | None = None
    page_end: int | None = None
    asset_ids: list[str] = Field(default_factory=list)
    quality_flags: list[str] = Field(default_factory=list)
```

Field names must match the design doc and frontend API types.

- [ ] **Step 5: Verify backend store tests pass**

Run:

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_product_store tests.test_single_document_ingestion_api
```

Expected: all store/model tests pass or only route tests remain failing until Task 3.

- [ ] **Step 6: Commit backend store slice**

Commit only backend store/model/test files:

```powershell
git add apps/api/rag_fusion_api/store.py apps/api/rag_fusion_api/models.py tests/test_product_store.py tests/test_single_document_ingestion_api.py
git commit -m "feat: add traceable ingestion storage"
```

---

### Task 2: Backend Profiling And Parse Preview

**Owner:** Backend/API 与 RAG 编排负责人

**Files:**
- Create: `apps/api/rag_fusion_api/ingestion.py`
- Modify: `apps/api/rag_fusion_api/main.py`
- Test: `tests/test_single_document_ingestion_api.py`

- [ ] **Step 1: Write failing API tests**

Add tests for:

- `test_upload_profiles_pdf_and_returns_unique_recommendation`
  - POST upload returns `duplicate == False`.
  - Response includes `profile.file_type == "pdf"`.
  - Response includes one `recommendation.parser == "mineru"`.
  - Response includes `recommendation.parse_method == "auto"`.
- `test_duplicate_upload_returns_duplicate_without_parsing`
  - Upload same bytes twice.
  - Second response includes `duplicate == True`.
  - Parser fake call count remains zero.
  - No index task is created.
- `test_parse_preview_uses_recommendation_and_generates_traceable_chunks`
  - POST parse-preview uses stored recommendation.
  - Response includes source blocks.
  - Response includes traceable chunks.
  - Every returned chunk has non-empty `source_block_ids`.
- `test_parse_preview_failure_does_not_fallback_or_allow_indexing`
  - Fake parser raises once.
  - Response is a failure with `stage == "parse"`.
  - Stored recommendation is unchanged.
  - Confirm-index returns an error for the failed document.

Use a fake parser dependency returning:

```python
{
    "doc_id": "rag-doc-1",
    "content_list": [
        {"type": "text", "text": "Alpha paragraph", "page_idx": 0, "bbox": [10, 20, 100, 40]},
        {"type": "table", "table_body": "| A | B |", "page_idx": 0, "bbox": [10, 50, 100, 90]},
        {"type": "image", "img_caption": ["Figure 1"], "page_idx": 0, "bbox": [10, 100, 100, 160]},
    ],
    "raw": {"parser_kwargs": {"backend": "hybrid-engine"}},
}
```

- [ ] **Step 2: Implement profiling helpers**

Create `ingestion.py` functions:

```python
def file_hash(path: Path) -> str:
    """Return a stable sha256 hex digest for duplicate detection."""

def profile_file(path: Path, filename: str, mime_type: str) -> dict[str, Any]:
    """Return the lightweight file profile used by recommendation."""

def recommend_ingestion(profile: dict[str, Any], capabilities: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return one parser/parse_method/indexing_mode recommendation."""

def normalize_content_list(content_list: list[dict[str, Any]]) -> tuple[list[dict], list[dict], list[dict]]:
    """Return source_blocks, document_assets, traceable_chunks."""
```

Rules:

- PDF defaults to `mineru + auto + quick`.
- PDF with high table/equation flags recommends `mineru + auto + full`.
- TXT/MD uses `plain text + txt + quick`.
- Image uses `mineru + ocr + quick`.
- The result is a single recommendation, never a list of alternatives.

- [ ] **Step 3: Add upload route**

Add:

```python
@app.post("/v1/knowledge-bases/{knowledge_base_id}/ingestion/uploads", response_model=UploadIngestionResponse)
async def upload_for_ingestion(
    knowledge_base_id: str,
    file: UploadFile = File(...),
    store: ProductStore = Depends(get_store),
) -> UploadIngestionResponse:
    """Save one file, profile it, and return a unique recommendation."""
```

Behavior:

- Save file under `runtime/ingestion/{knowledge_base_id}/uploads`.
- Compute hash.
- Detect duplicates by hash first.
- Return duplicate response without parse/index side effects.
- Save document/profile/recommendation when not duplicate.

- [ ] **Step 4: Add parse-preview route**

Add:

```python
@app.post("/v1/knowledge-bases/{knowledge_base_id}/documents/{document_id:path}/parse-preview", response_model=ParsePreviewResponse)
async def parse_preview(
    knowledge_base_id: str,
    document_id: str,
    store: ProductStore = Depends(get_store),
    raganything_parser: RagAnythingDocumentParser = Depends(get_raganything_parser),
) -> ParsePreviewResponse:
    """Parse with the stored recommendation and persist preview artifacts."""
```

Behavior:

- Load saved recommendation.
- Call `RagAnythingDocumentParser.parse_file()` using recommended `parser` and `parse_method`.
- Normalize `content_list` into source blocks, assets, and traceable chunks.
- Save normalized results.
- Mark task success/failure with elapsed seconds.
- On parser error, record `parse_failed` and do not fallback.

- [ ] **Step 5: Add read routes**

Add:

```python
GET /v1/knowledge-bases/{kb}/documents/{document_id}/profile
GET /v1/knowledge-bases/{kb}/documents/{document_id}/source-blocks
GET /v1/knowledge-bases/{kb}/documents/{document_id}/assets/{asset_id}
```

Reuse existing chunks route or add a query parameter that returns traceable chunks with source metadata.

- [ ] **Step 6: Verify API tests pass**

Run:

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_single_document_ingestion_api tests.test_product_capabilities_api
```

Expected: upload/profile/parse-preview tests pass.

- [ ] **Step 7: Commit parse preview slice**

```powershell
git add apps/api/rag_fusion_api/ingestion.py apps/api/rag_fusion_api/main.py tests/test_single_document_ingestion_api.py
git commit -m "feat: add ingestion upload and parse preview api"
```

---

### Task 3: Manual Confirm Index And Citation Source

**Owner:** Backend/API 与 RAG 编排负责人

**Files:**
- Modify: `apps/api/rag_fusion_api/main.py`
- Modify: `apps/api/rag_fusion_api/store.py`
- Modify: `apps/api/rag_fusion_api/lightrag_client.py` only if needed for chunk text submission
- Test: `tests/test_single_document_ingestion_api.py`
- Test: `tests/test_document_visual_acceptance_api.py`

- [ ] **Step 1: Write failing confirm-index tests**

Add tests:

- `test_confirm_index_requires_successful_parse_preview`
  - A profiled-only document cannot be indexed.
  - Response explains that parse preview must succeed first.
- `test_confirm_index_requires_traceable_chunks`
  - A parsed document with no chunks cannot be indexed.
  - Response explains that traceable chunks are missing.
- `test_confirm_index_submits_confirmed_chunks_to_lightrag`
  - Fake LightRAG client receives chunk texts and stable source names.
  - Product document status moves to indexed/completed.
- `test_confirm_index_records_elapsed_status`
  - Task response includes `stage`, `status`, `elapsed_seconds`, and `updated_at`.
- `test_citation_source_returns_chunk_blocks_and_table_asset`
  - Citation source response includes chunk, source block, and table asset.

- [ ] **Step 2: Implement confirm-index**

Add:

```python
@app.post("/v1/knowledge-bases/{knowledge_base_id}/documents/{document_id:path}/confirm-index", response_model=ConfirmIndexResponse)
def confirm_index(
    knowledge_base_id: str,
    document_id: str,
    request: ConfirmIndexRequest,
    store: ProductStore = Depends(get_store),
    client: LightRagClient = Depends(get_lightrag_client),
) -> ConfirmIndexResponse:
    """Index only the user-confirmed traceable chunks."""
```

Behavior:

- Reject if document parse status is not parsed/preview_ready.
- Reject if no traceable chunks.
- Reject if any chunk has empty source block mapping.
- Submit confirmed chunk texts to LightRAG with stable file source names.
- Record task stages: `index_queued`, `index_submitting`, `lightrag_processing`, `index_completed`.
- Return elapsed seconds and task id.

- [ ] **Step 3: Implement replacement behavior**

For duplicate replacement:

- Add `replace_existing` request field.
- When replacement is requested, mark old document as superseded before indexing new version.
- If single-document LightRAG deletion is unavailable, call the existing knowledge-base workspace rebuild path or add an explicit `rebuild_required` task state; do not silently leave old index active.

- [ ] **Step 4: Implement citation source route**

Add:

```python
@app.get("/v1/knowledge-bases/{knowledge_base_id}/citations/{citation_id}/source", response_model=CitationSourceResponse)
def citation_source(
    knowledge_base_id: str,
    citation_id: str,
    store: ProductStore = Depends(get_store),
) -> CitationSourceResponse:
    """Resolve a citation to chunk, source blocks, and structured assets."""
```

Behavior:

- Resolve citation -> chunk -> source blocks -> assets.
- For table chunk, include `table_json`.
- For image chunk, include caption/OCR/source position.
- If mapping is missing, return a structured warning; do not invent a source.

- [ ] **Step 5: Verify confirm/citation tests**

Run:

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_single_document_ingestion_api tests.test_document_visual_acceptance_api
```

- [ ] **Step 6: Commit index/citation slice**

```powershell
git add apps/api/rag_fusion_api/main.py apps/api/rag_fusion_api/store.py apps/api/rag_fusion_api/lightrag_client.py tests/test_single_document_ingestion_api.py tests/test_document_visual_acceptance_api.py
git commit -m "feat: add manual confirm indexing and citation source"
```

---

### Task 4: Frontend Ingestion Wizard

**Owner:** 产品前端负责人

**Files:**
- Create: `apps/web/src/api/ingestion.ts`
- Create: `apps/web/src/pages/DocumentIngestionWizardPage.tsx`
- Create: `apps/web/src/components/ingestion/FileProfilePanel.tsx`
- Create: `apps/web/src/components/ingestion/IngestionTaskStatus.tsx`
- Modify: `apps/web/src/app/routes.ts`
- Modify: `apps/web/src/app/App.tsx`
- Test: `tests/test_web_single_document_ingestion.py`

- [ ] **Step 1: Write failing frontend contract tests**

Create tests asserting:

- `test_routes_include_document_ingestion_page`
  - `routes.ts` contains `document-ingestion`.
  - `App.tsx` renders `DocumentIngestionWizardPage`.
- `test_ingestion_api_exposes_upload_parse_confirm_and_source_calls`
  - `api/ingestion.ts` exports upload, parse preview, confirm index, source block, chunk, and citation source calls.
- `test_wizard_shows_profile_recommendation_manual_parse_and_confirm`
  - Page source contains `解析预览`, `确认入库`, `推荐方案`, and `重复文件`.
- `test_wizard_uses_elapsed_status_without_fake_progress_percent`
  - Status component contains `elapsed_seconds` or `elapsedSeconds`.
  - Status component does not render a fake `progress` percentage unless provided by API.

- [ ] **Step 2: Implement API client**

`ingestion.ts` must export:

```ts
export function uploadForIngestion(knowledgeBaseId: string, file: File): Promise<UploadIngestionResponse>;
export function parsePreview(knowledgeBaseId: string, documentId: string): Promise<ParsePreviewResponse>;
export function confirmIndex(knowledgeBaseId: string, documentId: string, replaceExisting: boolean): Promise<ConfirmIndexResponse>;
export function getSourceBlocks(knowledgeBaseId: string, documentId: string): Promise<SourceBlock[]>;
export function getTraceableChunks(knowledgeBaseId: string, documentId: string): Promise<TraceableChunk[]>;
export function getCitationSource(knowledgeBaseId: string, citationId: string): Promise<CitationSourceResponse>;
```

- [ ] **Step 3: Add route and page skeleton**

Add route:

```ts
{ id: "document-ingestion", path: "document-ingestion", label: "文档入库" }
```

Render `DocumentIngestionWizardPage` in `App.tsx`.

- [ ] **Step 4: Implement upload/profile/recommendation UI**

The page must:

- Show current knowledge base.
- Upload one file.
- Display duplicate warning when `duplicate === true`.
- Display unique recommendation with parser, parse method, indexing mode, reasons, risk flags, estimated seconds.
- Hide technical choices behind a read-only advanced details area.

- [ ] **Step 5: Implement parse preview and manual confirm states**

The page must:

- Call `parsePreview` only when user clicks `解析预览`.
- Disable `确认入库` until parse preview succeeds and chunks exist.
- Call `confirmIndex` only when user clicks `确认入库`.
- Show stage/status/elapsed/error via `IngestionTaskStatus`.

- [ ] **Step 6: Verify frontend contract tests**

Run:

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_web_single_document_ingestion tests.test_web_product_workbench
```

- [ ] **Step 7: Commit frontend wizard slice**

```powershell
git add apps/web/src/api/ingestion.ts apps/web/src/pages/DocumentIngestionWizardPage.tsx apps/web/src/components/ingestion apps/web/src/app/routes.ts apps/web/src/app/App.tsx tests/test_web_single_document_ingestion.py
git commit -m "feat: add document ingestion wizard"
```

---

### Task 5: Frontend Source/Chunk/Table Traceback

**Owner:** 产品前端负责人

**Files:**
- Create: `apps/web/src/components/ingestion/SourcePreviewPanel.tsx`
- Create: `apps/web/src/components/ingestion/TraceableChunkPanel.tsx`
- Create: `apps/web/src/components/ingestion/StructuredAssetPanel.tsx`
- Modify: `apps/web/src/pages/DocumentIngestionWizardPage.tsx`
- Modify: `apps/web/src/components/query/CitationPanel.tsx`
- Test: `tests/test_web_single_document_ingestion.py`
- Test: `tests/test_web_document_detail.py`

- [ ] **Step 1: Write failing interaction contract tests**

Tests assert the source includes:

- `selectedBlockId`
- `selectedChunkId`
- `source_block_ids`
- `onSelectChunk`
- `onSelectBlock`
- `table_json`
- `结构化表格`
- `来源位置`

- [ ] **Step 2: Implement SourcePreviewPanel**

Props:

```ts
type Props = {
  blocks: SourceBlock[];
  selectedBlockId?: string | null;
  selectedChunkBlockIds?: string[];
  onSelectBlock: (blockId: string) => void;
};
```

Behavior:

- Render page index and block type.
- Highlight selected block.
- Highlight blocks referenced by selected chunk.
- Support text/table/image labels.

- [ ] **Step 3: Implement TraceableChunkPanel**

Props:

```ts
type Props = {
  chunks: TraceableChunk[];
  selectedChunkId?: string | null;
  onSelectChunk: (chunk: TraceableChunk) => void;
};
```

Behavior:

- Render chunk index, source type, char count, quality flags, page range.
- Click selects chunk and drives source preview highlight.
- Warn when source block mapping is missing.

- [ ] **Step 4: Implement StructuredAssetPanel**

Behavior:

- Render table assets with HTML table from `table_json.rows`.
- Render image assets with caption/OCR text/source position.
- Never render table evidence as only markdown text.

- [ ] **Step 5: Extend CitationPanel**

Add a source action for citations with citation ids:

- Click calls `getCitationSource`.
- Show chunk, source blocks, and table/image asset details.
- If source is missing, show `来源映射缺失`.

- [ ] **Step 6: Verify frontend build**

Run:

```powershell
cd apps\web
npm run build
```

Expected: TypeScript build succeeds.

- [ ] **Step 7: Commit frontend traceback slice**

```powershell
git add apps/web/src/components/ingestion apps/web/src/pages/DocumentIngestionWizardPage.tsx apps/web/src/components/query/CitationPanel.tsx tests/test_web_single_document_ingestion.py tests/test_web_document_detail.py
git commit -m "feat: add source chunk traceback UI"
```

---

### Task 6: Acceptance Verification

**Owner:** 测试与验收负责人

**Files:**
- Create: `tests/test_single_document_ingestion_acceptance.py`
- Modify: `docs/daily/2026-06-22.md` if recording the stage result is needed

- [ ] **Step 1: Add fake end-to-end API acceptance test**

Test path:

```python
upload -> profile/recommendation -> parse-preview -> source blocks/chunks -> confirm-index -> query -> citation source
```

Assertions:

- Recommendation is unique.
- Parse preview does not index.
- Confirm index is required before indexing.
- Every chunk has source block ids.
- Table asset survives as table JSON.
- Elapsed seconds exists on long task responses.
- Citation source returns chunk/source blocks/assets.

- [ ] **Step 2: Run full backend tests**

Run:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

Expected: all tests pass.

- [ ] **Step 3: Run frontend build**

Run:

```powershell
cd apps\web
npm run build
```

Expected: build succeeds.

- [ ] **Step 4: Run real MinerU smoke if services are available**

Use one PDF from:

```text
I:\codex\本地RAG\联合治疗-共识推荐+参考文献
```

Expected:

- Upload returns profile/recommendation.
- Parse preview generates source blocks and traceable chunks.
- Confirm index submits to LightRAG.
- Query returns answer/citation.
- Citation source can be opened.

- [ ] **Step 5: Record acceptance notes**

Add a short section to `docs/daily/2026-06-22.md`:

```markdown
## 单文档入库主流程

- 完成内容:
- 自动化验证:
- 手工验证:
- 未覆盖风险:
```

- [ ] **Step 6: Commit acceptance slice**

```powershell
git add tests/test_single_document_ingestion_acceptance.py docs/daily/2026-06-22.md
git commit -m "test: add single document ingestion acceptance coverage"
```

---

## Integration Checklist

- [ ] Backend routes are documented in tests and used by frontend API client.
- [ ] New route appears in sidebar as `文档入库`.
- [ ] Existing advanced pages still load.
- [ ] Duplicate upload does not parse or index until replacement is confirmed.
- [ ] Parse preview does not call LightRAG indexing.
- [ ] Confirm index cannot run before successful parse preview.
- [ ] Every traceable chunk has `source_block_ids`.
- [ ] Table source is available as `table_json`.
- [ ] Images keep source/caption/OCR metadata but do not claim semantic image retrieval.
- [ ] Long task responses include stage/status/elapsed/error fields.
- [ ] Full backend test suite passes.
- [ ] Frontend build passes.

## Subagent Dispatch Plan

- Backend worker: Tasks 1-3, write scope `apps/api/**` and backend tests only.
- Frontend worker: Tasks 4-5, write scope `apps/web/**` and frontend contract tests only.
- Verification worker: Task 6, write scope acceptance tests and daily notes only; may run tests and report failures but should not patch backend/frontend implementation.
- Main agent: resolve integration conflicts, review subagent patches, run final verification, and keep goal status active until all completion criteria are proven.
