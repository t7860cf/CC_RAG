# Field-Level Evidence Validation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use test-driven development and execute each task in order.

**Goal:** Reject or repair answer facts whose numeric values, units, technical terms, or table roles do not match their cited LightRAG final chunks.

**Architecture:** Pure validation helpers live in `lightrag/evidence_binding.py`. Both KG and naive non-streaming answer paths call the same validation and one-retry helper. The query route exposes audit metadata, and the product preserves it without generating or rewriting answers.

**Tech Stack:** Python, LightRAG, FastAPI/Pydantic, pytest.

---

### Task 1: Pure fact validation

**Files:**
- Modify: `J:/IP/codex/本地RAG/upstream/LightRAG/lightrag/evidence_binding.py`
- Test: `J:/IP/codex/本地RAG/upstream/LightRAG/tests/test_evidence_binding.py`

- [x] Add failing tests for unsupported acronym, numeric precision, sign/unit, and explicit table-column mismatch.
- [x] Run the focused tests and confirm they fail for missing fact validation.
- [x] Extend binding validation with cited chunk content from `raw_data.data.chunks`.
- [x] Return structured `fact_validation_errors` without domain-specific dictionaries.
- [x] Run the focused tests and require them to pass.

### Task 2: One correction attempt

**Files:**
- Modify: `J:/IP/codex/本地RAG/upstream/LightRAG/lightrag/operate.py`
- Test: `J:/IP/codex/本地RAG/upstream/LightRAG/tests/test_evidence_binding.py`

- [x] Add a failing model-call test: invalid first answer, valid second answer.
- [x] Add a failing model-call test: two invalid answers fail closed.
- [x] Implement one deterministic correction call with explicit validation errors.
- [x] Cache only the final corrected or fail-closed response.
- [x] Record retry count, initial status, and final status in binding metadata.

### Task 3: API and product audit

**Files:**
- Modify: `J:/IP/codex/本地RAG/upstream/LightRAG/lightrag/api/routers/query_routes.py`
- Modify: `J:/IP/codex/本地RAG/rag-fusion-platform/apps/api/rag_fusion_api/main.py`
- Test: existing upstream route and product persistence suites.

- [x] Expose fact errors and correction count in `/query`.
- [x] Preserve those fields in product `evidence_binding_validation` debug data.
- [x] Do not change answer text or citations in the product.

### Task 4: Regression

- [x] Run upstream binding and route tests.
- [x] Run product query, source, ingestion, and visual acceptance tests.
- [x] Run frontend tests/build.
- [x] Restart the J-drive services and verify table precision, Figure 1, cross-paper terminology, vision conclusion, and resume source projection.

### Verification Result

- Upstream focused tests: `47 passed`.
- Product full test suite: `389 passed, 2 subtests passed`.
- Frontend: `14 passed`; production build succeeded.
- Real-data regression: table precision, figure, cross-paper terminology, treatment conclusion, and resume queries all returned valid evidence bindings.
