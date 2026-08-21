# MVP Product State Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Persist the first product-owned knowledge base, document, task, query, and citation records around the existing LightRAG adapter flow.

**Architecture:** Add a focused SQLite-backed `ProductStore` under `apps/api/rag_fusion_api/store.py`. Keep LightRAG integration in `lightrag_client.py`; `main.py` coordinates API request handling and product persistence.

**Tech Stack:** Python 3.10, FastAPI, Pydantic, stdlib `sqlite3`, existing static HTML/CSS/JS WebUI.

---

### Task 1: SQLite Product Store

**Files:**
- Create: `apps/api/rag_fusion_api/store.py`
- Test: `tests/test_product_store.py`

- [x] Write failing tests for knowledge base creation, text document/task persistence, query/citation persistence, and persistence after reopening the database.
- [x] Implement `ProductStore` with schema initialization and focused methods.
- [x] Run `python -m unittest tests/test_product_store.py`.

### Task 2: API Persistence

**Files:**
- Modify: `apps/api/rag_fusion_api/config.py`
- Modify: `apps/api/rag_fusion_api/main.py`
- Modify: `apps/api/rag_fusion_api/models.py`
- Test: `tests/test_product_api_persistence.py`

- [x] Write failing API tests using `TestClient` and a fake LightRAG client.
- [x] Add settings for `RAG_FUSION_DB_PATH`.
- [x] Add knowledge base, document, task, and query endpoints.
- [x] Record product objects around existing insert/query/task calls.
- [x] Run `python -m unittest tests/test_product_api_persistence.py tests/test_lightrag_client_mapping.py`.

### Task 3: Minimal WebUI Product State

**Files:**
- Modify: `apps/web/index.html`
- Modify: `apps/web/app.js`
- Modify: `apps/web/styles.css`

- [x] Load knowledge base list on startup.
- [x] Add create/select knowledge base controls.
- [x] Refresh document and task history after submit/poll/query.
- [x] Keep the existing text ingestion/query workflow intact.

### Task 4: Verification

**Files:**
- Existing tests and scripts.

- [x] Run backend unit tests.
- [x] Run PowerShell parse checks for scripts.
- [x] Run the end-to-end POC script after confirming services are running.

Verification note: the first live POC run exposed a LightRAG embedding worker timeout during vector flush. The POC/dev startup scripts now set conservative embedding runtime values (`EMBEDDING_TIMEOUT=180`, `EMBEDDING_BATCH_NUM=4`, `EMBEDDING_FUNC_MAX_ASYNC=2`), and the rerun passed.

Runtime note: API SQLite state is bound to the same runtime directory as the LightRAG storage for each script. The dev stack uses `runtime/lightrag`; isolated POC runs use their own `runtime/poc_text_rag_*` directory.
