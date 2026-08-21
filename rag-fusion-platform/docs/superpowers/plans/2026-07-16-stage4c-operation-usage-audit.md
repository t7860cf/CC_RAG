# Stage 4-C Operation Usage Audit Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn existing model usage records into a unified, correlated operation event ledger for ingestion, indexing, querying, lifecycle actions, retries, trends and export without inventing unobservable upstream stages.

**Architecture:** Extend `model_usage` and its compatibility APIs instead of creating a second source of truth. Product-owned events receive explicit document/task/query/lifecycle correlation; imported LightRAG JSONL events preserve exact provider/model/token facts and carry an explicit attribution method when only workspace or time-window inference is available.

**Tech Stack:** Python 3.11, FastAPI, SQLite, CSV streaming, React, TypeScript, Vitest, pytest.

---

## File Map

- Create `apps/api/rag_fusion_api/usage_audit.py`: event writer, correlation, retry links, redaction and export helpers.
- Modify `apps/api/rag_fusion_api/store.py`: event fields, filters, trends and pagination.
- Modify `apps/api/rag_fusion_api/models.py`: event, summary, trend and page contracts.
- Modify `apps/api/rag_fusion_api/main.py`: event emission and APIs.
- Modify `apps/api/rag_fusion_api/lifecycle.py`: lifecycle process/retry/guard events.
- Modify `apps/web/src/api/usage.ts`, `apps/web/src/pages/SettingsPage.tsx`, `apps/web/src/styles/layout.css`: audit monitor.
- Test `tests/test_product_store.py`, `tests/test_product_api_persistence.py`, `tests/test_single_document_ingestion_api.py` and related Vitest files.

### Task 1: Extend the event ledger safely

**Files:**
- Modify: `apps/api/rag_fusion_api/store.py`
- Modify: `apps/api/rag_fusion_api/models.py`
- Test: `tests/test_product_store.py`

- [ ] **Step 1: Write failing migration and compatibility tests**

Open a legacy DB, record one old-style event and one correlated event, then list both. Import the same `source_event_id` twice and assert count/token do not increase while missing attribution metadata may be enriched.

- [ ] **Step 2: Run and verify failure**

Run: `.venv\Scripts\python.exe -m pytest tests/test_product_store.py -q`  
Expected: new tests FAIL.

- [ ] **Step 3: Add columns and indexed defaults**

Add `event_kind`, `stage`, `lifecycle_operation_id`, `task_id`, `query_id`, `correlation_id`, `parent_event_id`, `attempt`, `attribution_method`. Preserve old rows:

```python
event_kind = event_kind or "model_call"
attribution_method = attribution_method or ("source_event" if source_event_id else "explicit")
```

Index date/correlation, KB/document/date, task, query, operation/status and provider/model. Keep the unique source-event index.

- [ ] **Step 4: Run and commit**

```powershell
.venv\Scripts\python.exe -m pytest tests/test_product_store.py -q
git add apps/api/rag_fusion_api/store.py apps/api/rag_fusion_api/models.py tests/test_product_store.py
git commit -m "feat: correlate operation usage events"
```

Expected: PASS.

### Task 2: Centralize event writing and redaction

**Files:**
- Create: `apps/api/rag_fusion_api/usage_audit.py`
- Modify: `apps/api/rag_fusion_api/main.py`
- Test: `tests/test_product_api_persistence.py`

- [ ] **Step 1: Write failing helper tests**

Assert process events have zero tokens, retries link to parent, duplicate guards use `blocked_duplicate`, and raw payload redaction removes `api_key`, `authorization`, `prompt` and full source text.

- [ ] **Step 2: Run focused tests and confirm failure**

- [ ] **Step 3: Implement one writer over `record_model_usage`**

```python
audit.process(operation="upload", status="succeeded", context=context, elapsed_seconds=elapsed)
audit.model_call(operation="answer", status="succeeded", context=context, usage=usage)
audit.retry(operation="document_delete", context=context, attempt=2, parent_event_id=failed_id)
audit.guard(operation="document_replace", status="blocked_duplicate", context=context)
```

No second table or side log. Replace direct writers only in paths touched by this plan and preserve existing operation names used by the current UI/tests.

- [ ] **Step 4: Run and commit**

```powershell
.venv\Scripts\python.exe -m pytest tests/test_product_api_persistence.py -q
git add apps/api/rag_fusion_api/usage_audit.py apps/api/rag_fusion_api/main.py tests/test_product_api_persistence.py
git commit -m "refactor: centralize operation audit events"
```

Expected: PASS.

### Task 3: Correlate the complete ingestion chain

**Files:**
- Modify: `apps/api/rag_fusion_api/main.py`
- Modify: `apps/api/rag_fusion_api/lifecycle.py`
- Test: `tests/test_single_document_ingestion_api.py`

- [ ] **Step 1: Write a failing chain test**

Upload, profile, parse preview and confirm index. Assert one correlation chain contains `upload`, `profile`, `raganything_parse`, `parse_preview`, `confirm_index`, `lightrag_index_submit`, and terminal `lightrag_index_complete`, with KB/document/task IDs when known.

- [ ] **Step 2: Run and verify missing stages/correlation**

- [ ] **Step 3: Emit events at real boundaries**

Generate correlation ID when upload starts and retain it in the document/task/lifecycle context. Record each boundary once. For indexing mode P!, record entity/relation/summary as `not_invoked` only when the mode proves it; otherwise record one `upstream_index_llm_unclassified` boundary with `attribution_method="unobservable"`.

- [ ] **Step 4: Run and commit**

```powershell
.venv\Scripts\python.exe -m pytest tests/test_single_document_ingestion_api.py -q
git add apps/api/rag_fusion_api/main.py apps/api/rag_fusion_api/lifecycle.py tests/test_single_document_ingestion_api.py
git commit -m "feat: audit the ingestion operation chain"
```

Expected: PASS.

### Task 4: Correlate the complete query chain

**Files:**
- Modify: `apps/api/rag_fusion_api/main.py`
- Modify: `apps/api/rag_fusion_api/store.py`
- Test: `tests/test_product_api_persistence.py`

- [ ] **Step 1: Write failing query-chain tests**

Assert rewrite, primary query_data, fallback query_data, rerank, answer and asset/VLM answer share the persisted query ID and one correlation ID. Skipped and failed calls must show reason without invented token values.

- [ ] **Step 2: Run and confirm missing query IDs**

- [ ] **Step 3: Allocate query identity before model calls**

Create a query ID at request start, pass immutable audit context through every path, and finalize answer/citations into that record later. Keep the existing response contract.

- [ ] **Step 4: Run and commit**

```powershell
.venv\Scripts\python.exe -m pytest tests/test_product_api_persistence.py -q
git add apps/api/rag_fusion_api/main.py apps/api/rag_fusion_api/store.py tests/test_product_api_persistence.py
git commit -m "feat: correlate query usage events"
```

Expected: PASS.

### Task 5: Import upstream facts without false precision

**Files:**
- Modify: `apps/api/rag_fusion_api/main.py`
- Modify: `apps/api/rag_fusion_api/usage_audit.py`
- Test: `tests/test_product_api_persistence.py`

- [ ] **Step 1: Write attribution tests**

Cover unique workspace mapping, one unambiguous task window, overlapping tasks, embeddings, chat completions, cache hits and log rotation. Overlap must remain document/task null with `attribution_method="unobservable"`.

- [ ] **Step 2: Run and verify current heuristic misattributes overlap**

- [ ] **Step 3: Implement conservative rules**

Preserve upstream provider/model/operation/token exactly. Map workspace to KB only when unique. Attribute document/task by time only with exactly one candidate interval and mark `window_inferred`. Never split generic `chat.completions` into entity/relation/summary. Keep source-event idempotency through rotation.

- [ ] **Step 4: Run and commit**

```powershell
.venv\Scripts\python.exe -m pytest tests/test_product_api_persistence.py -q
git add apps/api/rag_fusion_api/main.py apps/api/rag_fusion_api/usage_audit.py tests/test_product_api_persistence.py
git commit -m "fix: preserve upstream usage attribution boundaries"
```

Expected: PASS.

### Task 6: Add filters, trends and safe CSV export

**Files:**
- Modify: `apps/api/rag_fusion_api/store.py`
- Modify: `apps/api/rag_fusion_api/main.py`
- Test: `tests/test_product_store.py`
- Test: `tests/test_product_api_persistence.py`

- [ ] **Step 1: Write the failing API matrix**

Seed two dates, KBs, documents, tasks, queries, operations, providers, models and statuses. Assert each filter and combined filters, offset/limit, hourly/daily trend totals and CSV rows.

- [ ] **Step 2: Run and verify failure**

- [ ] **Step 3: Implement indexed filters and page response**

Extend store methods with named SQL parameters. `/v1/operation-events` returns `{items,total,limit,offset}`. Trends group by UTC bucket and return timezone label. CSV streams a fixed allowlist and never includes `raw_json`.

- [ ] **Step 4: Reconcile model totals**

Detail model-call tokens must equal summary/trends. Process/retry/guard events have zero model tokens and are counted by event kind separately.

- [ ] **Step 5: Run and commit**

```powershell
.venv\Scripts\python.exe -m pytest tests/test_product_store.py tests/test_product_api_persistence.py -q
git add apps/api/rag_fusion_api/store.py apps/api/rag_fusion_api/main.py tests/test_product_store.py tests/test_product_api_persistence.py
git commit -m "feat: filter and export operation usage events"
```

Expected: PASS.

### Task 7: Build the audit monitor UI

**Files:**
- Modify: `apps/web/src/api/usage.ts`
- Modify: `apps/web/src/pages/SettingsPage.tsx`
- Modify: `apps/web/src/styles/layout.css`
- Test: `apps/web/src/api/usage.test.ts`
- Test: `apps/web/src/pages/productCopy.test.tsx`

- [ ] **Step 1: Write failing normalization and request tests**

Assert all filters encode correctly, page metadata is retained, nullable/unobservable fields remain explicit, trends do not invent missing values, and export URL reuses current filters.

- [ ] **Step 2: Run and verify failure**

Run: `npm test -- --run src/api/usage.test.ts src/pages/productCopy.test.tsx`  
Expected: FAIL.

- [ ] **Step 3: Add monitor controls and correlation details**

Add date range, KB, document, operation/stage, event kind, provider/model, status and attribution filters. Show correlation chain/retry attempts in a bounded detail drawer, hourly/daily trend toggle, and CSV export. Follow the current visual system without nested cards.

- [ ] **Step 4: Run and commit**

```powershell
npm test -- --run src/api/usage.test.ts src/pages/productCopy.test.tsx
npm run build
git add apps/web/src/api/usage.ts apps/web/src/pages/SettingsPage.tsx apps/web/src/styles/layout.css apps/web/src/api/usage.test.ts apps/web/src/pages/productCopy.test.tsx
git commit -m "feat: add operation usage audit monitor"
```

Expected: tests and build PASS.

### Task 8: Run audit acceptance and reconciliation

**Files:**
- Create: `tests/test_stage4_usage_audit_acceptance.py`

- [ ] **Step 1: Add end-to-end fixtures**

Include successful ingestion, failed/retried ingestion, primary query, fallback query, document replacement, duplicate guard, duplicated JSONL and rotated JSONL.

- [ ] **Step 2: Assert accounting invariants**

Each operation has one correlation chain; retries are linked; imports do not duplicate; model token totals reconcile; unobservable upstream stages remain unobservable.

- [ ] **Step 3: Run complete regression**

```powershell
.venv\Scripts\python.exe -m pytest tests/test_product_store.py tests/test_single_document_ingestion_api.py tests/test_product_api_persistence.py tests/test_stage4_usage_audit_acceptance.py -q
npm test -- --run src/api/usage.test.ts src/pages/productCopy.test.tsx
npm run build
```

Expected: PASS.

- [ ] **Step 4: Commit acceptance coverage**

```powershell
git add tests/test_stage4_usage_audit_acceptance.py
git commit -m "test: verify stage 4 operation usage accounting"
```
