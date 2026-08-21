# LightRAG Chunk Evidence Binding Implementation Plan

> **For agentic workers:** Execute tasks in order with test-first development. Do not modify parser, chunker, sidecar, ingestion, or user data.

**Goal:** Make the formal LightRAG `/query` response carry validated, chunk-level evidence bindings and make the product display only those bound sources.

**Architecture:** LightRAG assigns request-local evidence IDs after final rerank/truncation, includes them in the model context, validates IDs used by the answer, and keys query cache entries by the final ordered evidence context. The product consumes the validated bindings, projects exact final chunks to existing source/asset metadata, and fails closed instead of guessing or supplementing evidence.

**Tech Stack:** Python 3.11+, dataclasses, FastAPI/Pydantic, pytest/unittest, existing LightRAG and product HTTP clients.

---

## File Map

Upstream LightRAG:

- Create `lightrag/evidence_binding.py`: pure evidence catalog, fingerprint, prompt-instruction, and answer-binding validation helpers.
- Modify `lightrag/base.py`: opt-in `citation_mode` query parameter.
- Modify `lightrag/operate.py`: apply the same evidence contract to KG and naive final contexts and query cache keys.
- Modify `lightrag/api/routers/query_routes.py`: request validation and response fields for bindings.
- Create `tests/test_evidence_binding.py`: pure contract tests.
- Modify `tests/api/routes/test_query_include_retrieval_data.py`: HTTP contract and compatibility tests.

Product:

- Modify `apps/api/rag_fusion_api/lightrag_client.py`: request `chunk_bindings`, validate returned bindings against same-round chunks, and expose only bound citations.
- Modify `apps/api/rag_fusion_api/main.py`: use bound citations directly, project provenance/assets, and fail closed on missing/invalid bindings.
- Modify `tests/test_lightrag_client_mapping.py`: client payload and binding mapping tests.
- Modify `tests/test_product_api_persistence.py`: same-file multi-chunk, multi-document, unbound, and asset projection regressions.
- Modify `docs/stage3-mvp-user-evidence-acceptance-2026-07-12.md`: record the final verified contract after real-data checks.

## Task 1: Add the Pure Upstream Evidence Contract

**Files:**

- Create: `J:/IP/codex/本地RAG/upstream/LightRAG/lightrag/evidence_binding.py`
- Create: `J:/IP/codex/本地RAG/upstream/LightRAG/tests/test_evidence_binding.py`

- [ ] Write a failing test proving two chunks with the same `file_path` and `reference_id` receive distinct `E1` and `E2` identifiers.
- [ ] Write a failing test proving the context fingerprint changes when ordered chunk IDs, order, or content changes.
- [ ] Write a failing test proving only answer markers present in the catalog become bindings and unknown markers set an invalid status.
- [ ] Run:

```powershell
python -m pytest tests/test_evidence_binding.py -q
```

Expected before implementation: collection fails because `lightrag.evidence_binding` does not exist.

- [ ] Implement only these public helpers:

```python
CHUNK_BINDING_MODE = "chunk_bindings"
CHUNK_BINDING_VERSION = "chunk-bindings-v1"

def assign_evidence_ids(chunks: list[dict]) -> tuple[list[dict], list[dict]]: ...
def evidence_context_fingerprint(chunks: list[dict]) -> str: ...
def merge_binding_instructions(user_prompt: str | None) -> str | None: ...
def validate_answer_bindings(answer: str, catalog: list[dict]) -> dict: ...
```

`validate_answer_bindings` returns `status`, `bindings`, and `invalid_evidence_ids`. Bindings preserve first-use order and map one evidence ID to one exact chunk ID.

- [ ] Re-run the test file and require all tests to pass.

## Task 2: Integrate Bindings After Final Chunk Selection

**Files:**

- Modify: `J:/IP/codex/本地RAG/upstream/LightRAG/lightrag/base.py`
- Modify: `J:/IP/codex/本地RAG/upstream/LightRAG/lightrag/operate.py`
- Modify: `J:/IP/codex/本地RAG/upstream/LightRAG/tests/test_evidence_binding.py`

- [ ] Add failing tests around the context builders proving evidence IDs are assigned only after final chunk processing and appear in both model context and `raw_data.data.evidence_catalog`.
- [ ] Add a failing cache test proving identical query parameters with different final chunk content produce different binding cache identities.
- [ ] Add to `QueryParam`:

```python
citation_mode: Literal["file_references", "chunk_bindings"] = "file_references"
```

- [ ] In both `_build_context_str` and `naive_query`, when binding mode is enabled:

```text
final processed/truncated chunks
  -> assign E IDs
  -> build model context containing evidence_id
  -> expose evidence_catalog in raw_data
```

- [ ] Merge binding instructions into the existing system prompt. They require inline `[E#]` after supported claims, prohibit IDs absent from context, and suppress the old file-level References section in this mode.
- [ ] Add binding version and ordered context fingerprint to the existing query cache hash only in binding mode.
- [ ] After a non-streaming answer, validate its markers and attach validation output under `raw_data.data`/`raw_data.metadata`.
- [ ] Run:

```powershell
python -m pytest tests/test_evidence_binding.py -q
```

## Task 3: Expose the Opt-In HTTP Contract

**Files:**

- Modify: `J:/IP/codex/本地RAG/upstream/LightRAG/lightrag/api/routers/query_routes.py`
- Modify: `J:/IP/codex/本地RAG/upstream/LightRAG/tests/api/routes/test_query_include_retrieval_data.py`

- [ ] Add failing route tests for `citation_mode="chunk_bindings"` that assert `/query` returns the same call's `response`, `data`, `evidence_bindings`, and `evidence_binding_status`.
- [ ] Add a compatibility test proving requests without `citation_mode` keep existing output and QueryParam defaults.
- [ ] Add a route test proving binding mode is rejected for streaming requests rather than returning unverifiable bindings.
- [ ] Extend `QueryRequest.to_query_params()` and `QueryResponse` with the opt-in contract. `/query/data` behavior remains unchanged.
- [ ] Run:

```powershell
python -m pytest tests/api/routes/test_query_include_retrieval_data.py tests/api/routes/test_query_stream_routes.py -q
```

## Task 4: Consume Only Validated Bindings in the Product Client

**Files:**

- Modify: `J:/IP/codex/本地RAG/rag-fusion-platform/apps/api/rag_fusion_api/lightrag_client.py`
- Modify: `J:/IP/codex/本地RAG/rag-fusion-platform/tests/test_lightrag_client_mapping.py`

- [ ] Add a failing test with two chunks sharing the same file and `reference_id`; the upstream answer binds only `E2`, and the client must return only the second chunk citation with `evidence_id="E2"`.
- [ ] Add failing tests for unknown chunk IDs, invalid binding status, and missing bindings; all must return zero citations and retain diagnostic raw data.
- [ ] Make formal `query_data()` send:

```json
{
  "include_retrieval_data": true,
  "citation_mode": "chunk_bindings"
}
```

- [ ] Build citations by joining `evidence_bindings[].chunk_id` to `data.chunks[].chunk_id`. Do not fall back to file references or all retrieved chunks.
- [ ] Store binding status, invalid IDs, and catalog in `QueryResponse.raw` for audit.
- [ ] Run:

```powershell
python -m pytest tests/test_lightrag_client_mapping.py -q
```

## Task 5: Remove Product Guessing From the Formal Query Path

**Files:**

- Modify: `J:/IP/codex/本地RAG/rag-fusion-platform/apps/api/rag_fusion_api/main.py`
- Modify: `J:/IP/codex/本地RAG/rag-fusion-platform/tests/test_product_api_persistence.py`

- [ ] Replace the old impossible test fixtures that assign separate file references to same-document chunks with one shared file path/reference and distinct bound evidence IDs.
- [ ] Add endpoint-level failing tests proving:

```text
same file, E2 bound -> only chunk 2 displayed
two files, E1/E3 bound -> no cross-document supplementation
no valid binding -> verifiable-insufficiency response and no citations
bound final chunk with asset -> existing source popup receives that asset
```

- [ ] In the formal endpoint, retain query planning, LightRAG call, usage recording, exact final-chunk enrichment, persistence, evidence pack, and source projection.
- [ ] Remove these functions from the active query flow without deleting unrelated helpers in this change:

```text
_asset_query_citations answer replacement
_compose_table_row_answer
_compose_asset_grounded_answer
_answer_evidence_citations
_ensure_answer_source_coverage
_bind_unreferenced_answer_evidence
_bind_partial_answer_evidence
```

- [ ] Preserve upstream inline `[E#]` markers. Strip only an obsolete trailing `### References` section.
- [ ] If binding status is not valid, markers reference absent bindings, or no valid binding supports a non-refusal answer, return a fixed evidence-insufficiency message with zero citations. This is a control response, not a generated answer.
- [ ] Run focused tests for the new endpoint behaviors, then run:

```powershell
python -m pytest tests/test_lightrag_client_mapping.py tests/test_product_api_persistence.py -q
```

## Task 6: Regression and Real-Data Verification

**Files:**

- Modify after evidence exists: `J:/IP/codex/本地RAG/rag-fusion-platform/docs/stage3-mvp-user-evidence-acceptance-2026-07-12.md`

- [ ] Run upstream focused and query suites.
- [ ] Run product API suites covering ingestion, LightRAG workspace management, source verification, assets, and query persistence.
- [ ] Start the existing product/API/LightRAG services without clearing user data.
- [ ] Verify these real cases through the formal API and persisted query records:

```text
resume: first job and latest job
medical: Table 3 exact value
medical: Figure/flowchart explanation
medical: comparison across two papers
```

- [ ] For every response assert displayed evidence IDs equal upstream validated bindings, each chunk ID exists in the same-round retrieval data, and no answer-unreferenced citation is stored.
- [ ] Verify source popup projection for one text chunk, one table, and one image.
- [ ] Record exact commands, counts, failures, remaining limitations, and real query IDs in the acceptance document.
- [ ] Do not declare Stage 3 complete unless all required automated and real-data checks have fresh evidence.

## Commit Boundaries

Use selective commits and leave existing unrelated dirty files untouched:

1. `feat: add LightRAG chunk evidence contract`
2. `feat: expose LightRAG chunk evidence bindings`
3. `feat: consume validated query evidence bindings`
4. `fix: remove product query evidence guessing`
5. `docs: record chunk binding acceptance`
