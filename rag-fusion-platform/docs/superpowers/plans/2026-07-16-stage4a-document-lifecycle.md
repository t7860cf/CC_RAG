# Stage 4-A Document Lifecycle Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build recoverable document and knowledge-base lifecycle operations for version replacement, reparse/reindex, deletion, recovery, and paginated management.

**Architecture:** Product SQLite remains the control-plane fact source. A new `LifecycleService` persists an idempotent operation before calling LightRAG, reconciles asynchronous upstream state, and only activates or removes product records after verification. Queries accept only active versions and return 409 during short maintenance windows.

**Tech Stack:** Python 3.11, FastAPI, Pydantic, SQLite, LightRAG HTTP API, React, TypeScript, Vitest, pytest.

---

## File Map

- Create `apps/api/rag_fusion_api/lifecycle.py`: lifecycle state machine, deletion verification, compensation and runtime cleanup.
- Modify `apps/api/rag_fusion_api/store.py`: version fields, lifecycle persistence, paged document queries and maintenance state.
- Modify `apps/api/rag_fusion_api/models.py`: lifecycle and page contracts.
- Modify `apps/api/rag_fusion_api/lightrag_client.py`: typed deletion response and document-state lookup.
- Modify `apps/api/rag_fusion_api/main.py`: endpoints, upload semantics, query gate and reconciliation.
- Modify `apps/web/src/api/documents.ts`, `apps/web/src/api/ingestion.ts`: page and lifecycle clients.
- Modify `apps/web/src/pages/KnowledgeBasesPage.tsx`, `apps/web/src/pages/DocumentIngestionWizardPage.tsx`: lifecycle UI.
- Test `tests/test_product_store.py`, `tests/test_single_document_ingestion_api.py`, `tests/test_product_api_persistence.py` and related Vitest files.

### Task 1: Persist version and lifecycle state

**Files:**
- Modify: `apps/api/rag_fusion_api/store.py`
- Modify: `apps/api/rag_fusion_api/models.py`
- Test: `tests/test_product_store.py`

- [ ] **Step 1: Write failing schema and idempotency tests**

```python
def test_lifecycle_operation_is_idempotent(self):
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
    assert first["id"] == second["id"]
```

Also assert legacy DB migration and that active-list queries exclude inactive, superseded and deleted rows.

- [ ] **Step 2: Run and verify failure**

Run: `.venv\Scripts\python.exe -m pytest tests/test_product_store.py -q`  
Expected: FAIL because lifecycle methods and columns do not exist.

- [ ] **Step 3: Add minimal schema and store methods**

Add document columns `version_group_id`, `version_number`, `is_active`, `deleted_at`; add `lifecycle_operations` and a small `knowledge_base_maintenance` table. Use `_ensure_column` for migration and unique `idempotency_key`. Implement create/get/update/retry operation, active-version switch, maintenance state, soft tombstone and SQL pagination.

```sql
CREATE UNIQUE INDEX IF NOT EXISTS idx_lifecycle_operations_idempotency
ON lifecycle_operations(idempotency_key);
CREATE INDEX IF NOT EXISTS idx_documents_active_page
ON documents(knowledge_base_id, is_active, deleted_at, updated_at DESC);
```

- [ ] **Step 4: Run store tests and commit**

```powershell
.venv\Scripts\python.exe -m pytest tests/test_product_store.py -q
git add apps/api/rag_fusion_api/store.py apps/api/rag_fusion_api/models.py tests/test_product_store.py
git commit -m "feat: persist document lifecycle operations"
```

Expected: PASS; commit contains only the three files.

### Task 2: Enforce active-version query consistency

**Files:**
- Modify: `apps/api/rag_fusion_api/main.py`
- Test: `tests/test_product_api_persistence.py`

- [ ] **Step 1: Write failing query-gate tests**

Test that inactive replacement candidates are removed before evidence composition. Set KB maintenance and assert `/query` returns 409 before `query_data` is called.

```python
response = client.post("/v1/knowledge-bases/kb-a/query", json={"question": "alpha", "mode": "hybrid"})
assert response.status_code == 409
assert fake_client.query_calls == []
```

- [ ] **Step 2: Run the new tests and confirm failure**

Run each new test by node ID; expected FAIL.

- [ ] **Step 3: Add maintenance gate and active evidence filter**

Return a stable error with `code="knowledge_base_maintenance"` and `retryable=true`. Build allowed document IDs and stable filenames from active rows and filter `/query/data` candidates before answer/evidence composition. Historical persisted citations remain unchanged.

- [ ] **Step 4: Run and commit**

```powershell
.venv\Scripts\python.exe -m pytest tests/test_product_api_persistence.py -q
git add apps/api/rag_fusion_api/main.py tests/test_product_api_persistence.py
git commit -m "feat: enforce active document versions in queries"
```

Expected: PASS.

### Task 3: Verify asynchronous LightRAG deletion

**Files:**
- Create: `apps/api/rag_fusion_api/lifecycle.py`
- Modify: `apps/api/rag_fusion_api/lightrag_client.py`
- Test: `tests/test_lightrag_client_mapping.py`
- Test: `tests/test_single_document_ingestion_api.py`

- [ ] **Step 1: Write failing deletion-state tests**

Cover `deletion_started`, `busy`, pipeline busy-to-idle, `deletion_failed` metadata, missing doc status and runtime-file verification failure. A success test must require all postconditions, not only the initial response.

- [ ] **Step 2: Run tests and verify failure**

Run: `.venv\Scripts\python.exe -m pytest tests/test_lightrag_client_mapping.py tests/test_single_document_ingestion_api.py -q`  
Expected: new tests FAIL.

- [ ] **Step 3: Implement typed result and one-step reconciliation**

```python
@dataclass(frozen=True)
class DeleteDocumentResult:
    status: str
    message: str

def get_document_status(self, doc_id: str) -> dict[str, Any] | None:
    return next((row for row in self.list_documents() if str(row.get("id")) == doc_id), None)
```

`LifecycleService.reconcile_delete()` succeeds only when pipeline is idle, target status is absent, no visible deletion-failure metadata exists, and product-owned files were removed and verified. A `busy` response increments attempt and remains retryable.

- [ ] **Step 4: Run and commit**

```powershell
.venv\Scripts\python.exe -m pytest tests/test_lightrag_client_mapping.py tests/test_single_document_ingestion_api.py -q
git add apps/api/rag_fusion_api/lifecycle.py apps/api/rag_fusion_api/lightrag_client.py tests/test_lightrag_client_mapping.py tests/test_single_document_ingestion_api.py
git commit -m "feat: verify asynchronous LightRAG deletions"
```

Expected: PASS.

### Task 4: Save real changed-content versions

**Files:**
- Modify: `apps/api/rag_fusion_api/main.py`
- Modify: `apps/api/rag_fusion_api/models.py`
- Test: `tests/test_single_document_ingestion_api.py`

- [ ] **Step 1: Write four failing upload tests**

Assert exact hash returns `duplicate_kind="exact"` without a new file; same logical filename with changed bytes saves a new file under a new document ID; new and old bytes differ; versioned stable upstream basenames differ.

- [ ] **Step 2: Run the four tests and confirm changed-content failure**

- [ ] **Step 3: Split exact duplicate and version-candidate lookup**

Exact hash returns existing. Changed content always writes the new source, creates inactive document version `n+1`, and sets `supersedes_document_id`; it does not start replacement until explicit confirmation. The immutable upstream basename includes the new product document ID/version.

- [ ] **Step 4: Run and commit**

```powershell
.venv\Scripts\python.exe -m pytest tests/test_single_document_ingestion_api.py -q
git add apps/api/rag_fusion_api/main.py apps/api/rag_fusion_api/models.py tests/test_single_document_ingestion_api.py
git commit -m "fix: preserve uploaded bytes for document versions"
```

Expected: PASS.

### Task 5: Implement recoverable different-content replacement

**Files:**
- Modify: `apps/api/rag_fusion_api/lifecycle.py`
- Modify: `apps/api/rag_fusion_api/main.py`
- Test: `tests/test_single_document_ingestion_api.py`

- [ ] **Step 1: Write the replacement failure matrix**

Cover new parse failure, new index failure, old delete busy, old delete failure, restart before reconciliation, success and duplicate click. Every failure keeps old active; success leaves exactly one active version and no old upstream doc.

- [ ] **Step 2: Run new tests and verify failure**

- [ ] **Step 3: Implement persisted transitions**

```text
pending -> parsing -> indexing_new -> waiting_new_processed
-> maintenance -> deleting_old -> switching -> succeeded
```

Before maintenance, failures mark only new version failed. Delete failure leaves old active/new inactive and sets `recovery_required`. Reconciliation resumes from stored stage and idempotency key after restart.

- [ ] **Step 4: Run and commit**

```powershell
.venv\Scripts\python.exe -m pytest tests/test_single_document_ingestion_api.py -q
git add apps/api/rag_fusion_api/lifecycle.py apps/api/rag_fusion_api/main.py tests/test_single_document_ingestion_api.py
git commit -m "feat: add recoverable document replacement"
```

Expected: PASS and no repeated upstream call for the same operation.

### Task 6: Add same-content reparse/reindex compensation

**Files:**
- Modify: `apps/api/rag_fusion_api/lifecycle.py`
- Modify: `apps/api/rag_fusion_api/main.py`
- Test: `tests/test_single_document_ingestion_api.py`

- [ ] **Step 1: Write failing compensation tests**

Assert forced rebuild enters maintenance, deletes old upstream state, uses `reprocess_abnormal_documents` for a failed new record, restores the saved source/parse bundle after terminal failure, and reports `recovery_required` if restoration also fails.

- [ ] **Step 2: Run and verify failure**

- [ ] **Step 3: Implement reparse/reindex endpoints and compensation**

Use product-owned source and parse bundle as restore facts. Return `cache_cleanup_scope="chunk_linked_only"`; do not claim complete per-document summary/query cache removal. Preserve the attempt chain.

- [ ] **Step 4: Run and commit**

```powershell
.venv\Scripts\python.exe -m pytest tests/test_single_document_ingestion_api.py -q
git add apps/api/rag_fusion_api/lifecycle.py apps/api/rag_fusion_api/main.py tests/test_single_document_ingestion_api.py
git commit -m "feat: recover failed document rebuilds"
```

Expected: PASS.

### Task 7: Orchestrate document and knowledge-base deletion

**Files:**
- Modify: `apps/api/rag_fusion_api/lifecycle.py`
- Modify: `apps/api/rag_fusion_api/main.py`
- Modify: `apps/api/rag_fusion_api/store.py`
- Test: `tests/test_product_api_persistence.py`

- [ ] **Step 1: Write failing deletion tests**

Cover successful document delete, busy retry, partial upstream failure, file cleanup failure, repeated request idempotency, audit retention, KB multi-document partial failure and continuation.

- [ ] **Step 2: Run and verify failure**

- [ ] **Step 3: Implement soft tombstone flows**

Document DELETE creates an operation and sets `deleting/is_active=0`; failed deletion restores prior state. KB DELETE creates parent and child operations, rejects new query/upload, cleans each upstream doc plus runtime files, and never deletes audit rows. Partial failure returns `recovery_required`, not success.

- [ ] **Step 4: Run and commit**

```powershell
.venv\Scripts\python.exe -m pytest tests/test_product_api_persistence.py -q
git add apps/api/rag_fusion_api/lifecycle.py apps/api/rag_fusion_api/main.py apps/api/rag_fusion_api/store.py tests/test_product_api_persistence.py
git commit -m "feat: orchestrate document and knowledge base deletion"
```

Expected: PASS.

### Task 8: Add paged management and frontend controls

**Files:**
- Modify: `apps/api/rag_fusion_api/main.py`
- Modify: `apps/web/src/api/documents.ts`
- Modify: `apps/web/src/api/ingestion.ts`
- Modify: `apps/web/src/pages/KnowledgeBasesPage.tsx`
- Modify: `apps/web/src/pages/DocumentIngestionWizardPage.tsx`
- Modify: `apps/web/src/styles/layout.css`
- Test: `tests/test_product_api_persistence.py`
- Test: `apps/web/src/api/documents.test.ts`
- Test: `apps/web/src/api/ingestion.test.ts`
- Test: `apps/web/src/pages/productCopy.test.tsx`

- [ ] **Step 1: Write failing pagination and UI contract tests**

Seed 1000 documents; page 2 must return 50 items and total 1000. Frontend must call only selected KB page/summary and use lifecycle endpoints.

- [ ] **Step 2: Run backend and Vitest cases; verify failure**

- [ ] **Step 3: Implement `/documents/page` and `/document-summary`**

Return `{items,total,limit,offset}` from indexed SQL. Keep old list endpoint. Remove background full-document-list requests for unselected KBs and load chunks/source/assets only after detail selection.

- [ ] **Step 4: Add document commands**

Add reparse, reindex, replace, delete and retry-recovery commands with explicit confirmation and operation progress. Exact duplicate copy must not claim new-content replacement.

- [ ] **Step 5: Run and commit**

```powershell
.venv\Scripts\python.exe -m pytest tests/test_product_api_persistence.py -q
npm test -- --run src/api/documents.test.ts src/api/ingestion.test.ts src/pages/productCopy.test.tsx
npm run build
git add apps/api/rag_fusion_api/main.py apps/web/src/api/documents.ts apps/web/src/api/ingestion.ts apps/web/src/pages/KnowledgeBasesPage.tsx apps/web/src/pages/DocumentIngestionWizardPage.tsx apps/web/src/styles/layout.css tests/test_product_api_persistence.py apps/web/src/api/documents.test.ts apps/web/src/api/ingestion.test.ts apps/web/src/pages/productCopy.test.tsx
git commit -m "feat: add paged lifecycle management UI"
```

Expected: all tests and build PASS.

### Task 9: Run fault-injection and real-sample acceptance

**Files:**
- Create: `tests/test_stage4_lifecycle_acceptance.py`

- [ ] **Step 1: Add deterministic fault fixtures**

Cover every destructive stage with temporary runtime directories, plus exact duplicate, changed-content replacement and same-content rebuild.

- [ ] **Step 2: Run complete regression**

```powershell
.venv\Scripts\python.exe -m pytest tests/test_product_store.py tests/test_single_document_ingestion_api.py tests/test_product_api_persistence.py tests/test_stage4_lifecycle_acceptance.py -q
npm test -- --run src/api/documents.test.ts src/api/ingestion.test.ts src/pages/productCopy.test.tsx
npm run build
```

Expected: PASS.

- [ ] **Step 3: Run disposable real-sample acceptance**

Use copies of the retained medical PDF, resume DOCX and image PDF. Verify replacement, failed-rebuild recovery and deletion. Never delete retained real KBs.

- [ ] **Step 4: Commit acceptance coverage**

```powershell
git add tests/test_stage4_lifecycle_acceptance.py
git commit -m "test: cover stage 4 lifecycle recovery"
```
