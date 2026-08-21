# Stage 3 Final Cleanup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use test-driven development for every behavior change. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the remaining Stage 3 evidence-quality gaps without adding Stage 4 lifecycle, graph, alerting, or budgeting features.

**Architecture:** Keep MinerU/RAG-Anything and LightRAG unchanged. Repair a narrowly identifiable malformed table-header continuation in the product adapter when reading structured table rows, so the same normalized rows drive both generated table answers and source rendering. Keep internal provenance intact while simplifying empty user-facing evidence sections.

**Tech Stack:** FastAPI, SQLite ProductStore, React/Vite, pytest, Vitest, real local LightRAG workspaces.

---

### Task 1: Normalize split table-header continuations

**Files:**
- Modify: `apps/api/rag_fusion_api/main.py`
- Test: `tests/test_product_api_persistence.py`

- [x] Add a failing test whose first header row ends with `+` and whose first data row contains a textual continuation followed by a numeric value.
- [x] Verify the answer currently emits the incomplete header.
- [x] Add a minimal generic normalization step: only join a same-column continuation when the header ends in a connector and the next-row cell contains a nonnumeric prefix plus a numeric suffix.
- [x] Verify the normalized header appears in the generated answer and the numeric cell no longer includes the header continuation.
- [x] Verify already-correct table headers and ordinary text cells are unchanged.

### Task 2: Simplify user-facing evidence chrome

**Files:**
- Modify: `apps/web/src/components/query/CitationPanel.tsx`
- Modify: `apps/web/src/pages/QueryPage.tsx`
- Test: `apps/web/src/pages/productCopy.test.tsx`

- [x] Add a failing rendering guard for duplicate document metadata in a source card.
- [x] Add a failing source-dialog guard that an empty context section is not rendered when there are no text passages.
- [x] Remove only the duplicate source-card document row.
- [x] Render the context section only when one or more passages exist.
- [x] Keep document title, page, evidence type, table/image assets, image controls, and internal API fields unchanged.

### Task 3: Automated and real-data closure

**Files:**
- Modify: `docs/stage3-mvp-user-evidence-acceptance-2026-07-12.md`

- [x] Run the focused backend and frontend tests after each fix.
- [x] Run the complete modified backend suite, complete frontend suite, production build, and `git diff --check`.
- [x] Start the J-drive service stack and run the fixed matrix: resume recent/first work, exact medical table row, medical flowchart/figure, and broad multi-document medical comparison.
- [x] Check every visible `[E]` opens only supporting text/table/image evidence and no retrieval internals.
- [x] Record query IDs, outcomes, upstream observability boundaries, and any remaining non-blocking limitation.

### Commit policy

The worktree already contains mixed Stage 3 and historical documentation changes. Do not create broad commits during implementation. After verification, produce a selective file group for the user to approve and commit separately.
