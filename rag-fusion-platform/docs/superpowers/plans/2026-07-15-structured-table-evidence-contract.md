# Structured Table Evidence Contract Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use test-driven development and execute each task in order. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Prevent split table fragments from losing column roles and prevent role-swapped numeric answers from being accepted as grounded.

**Architecture:** MinerU normalization records a conservative header schema for HTML tables that omit `<thead>`, and paragraph-semantic chunking repeats that schema in every split fragment. LightRAG validates table claims against row and column roles and publishes a versioned validation contract. The product remains fail-closed and accepts only the current contract; it does not generate answers or add document-specific rules.

**Tech Stack:** Python, LightRAG sidecar IR, paragraph-semantic chunker, FastAPI/Pydantic, pytest.

---

### Task 1: Preserve MinerU table headers

**Files:**
- Modify: `J:/IP/codex/本地RAG/upstream/LightRAG/lightrag/parser/external/mineru/ir_builder.py`
- Test: `J:/IP/codex/本地RAG/upstream/LightRAG/tests/parser/external/mineru/test_ir_builder.py`

- [ ] Add a failing test using ordinary MinerU `<tr><td>` HTML whose first row contains column labels.
- [ ] Add a failing test proving a numeric first row is not promoted to a header.
- [ ] Implement conservative first-row header recovery with `HTMLParser`; preserve explicit `<thead>` and explicit `header` precedence.
- [ ] Run the focused parser tests.

### Task 2: Carry schema into every table fragment

**Files:**
- Modify: `J:/IP/codex/本地RAG/upstream/LightRAG/lightrag/chunker/paragraph_semantic.py`
- Test: `J:/IP/codex/本地RAG/upstream/LightRAG/tests/chunker/test_paragraph_semantic_table_split.py`

- [ ] Add a failing HTML split test matching the real Table 3 shape.
- [ ] Verify every continuation fragment contains the recovered header and remains within the token cap.
- [ ] Implement the minimum header-injection correction needed by the failing test.
- [ ] Run all paragraph-semantic table tests.

### Task 3: Validate row and column roles

**Files:**
- Modify: `J:/IP/codex/本地RAG/upstream/LightRAG/lightrag/evidence_binding.py`
- Test: `J:/IP/codex/本地RAG/upstream/LightRAG/tests/test_evidence_binding.py`

- [ ] Add a failing continuation-fragment test for `2.7`, `3.0`, and adjusted difference `-0.5`.
- [ ] Prove the current wrong claim `-0.5 vs 3.0` is rejected while `2.7 vs 3.0` is accepted.
- [ ] Validate the requested row against the first two group columns and keep adjusted/P-value columns distinct.
- [ ] Increment the evidence contract version and expose it through the query response.
- [ ] Run evidence binding and query route tests.

### Task 4: Enforce the upstream contract at the product boundary

**Files:**
- Modify: `J:/IP/codex/本地RAG/rag-fusion-platform/apps/api/rag_fusion_api/lightrag_client.py`
- Modify: `J:/IP/codex/本地RAG/rag-fusion-platform/apps/api/rag_fusion_api/main.py`
- Test: `J:/IP/codex/本地RAG/rag-fusion-platform/tests/test_lightrag_client_mapping.py`
- Test: `J:/IP/codex/本地RAG/rag-fusion-platform/tests/test_product_api_persistence.py`

- [ ] Add a failing test showing that an old or missing validation contract is rejected.
- [ ] Preserve the upstream validation version in the client mapping.
- [ ] Require the current contract version before returning a bound answer.
- [ ] Preserve failure details in query audit metadata.
- [ ] Run focused product API tests.

### Task 5: Regression and real-data reindex

- [ ] Run the full upstream parser, chunker, evidence, and query route suites.
- [ ] Run the product API and frontend query/source suites.
- [ ] Reindex the medical document in a clean validation knowledge base.
- [ ] Verify the Table 3 question five times: group values are `2.7 (9.8)` and `3.0 (7.1)`; `-0.5` is only the adjusted difference.
- [ ] Verify cross-document comparison, ordinary prose, figure, and resume queries do not regress.
- [ ] Record raw retrieval candidates, validation status/version, retry count, final citations, and source pages.

### Superseded Constraint

This plan supersedes the `No parser, chunker ... changes` non-goal in
`2026-07-15-field-level-evidence-validation-design.md`. The real failure occurs
before answer validation: split table fragments do not carry a usable schema.
Keeping the old constraint would only permit another symptom-level patch.
