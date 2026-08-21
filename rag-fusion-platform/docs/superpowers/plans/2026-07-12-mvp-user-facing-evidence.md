# MVP User-Facing Evidence Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the query page's chunk/block-oriented source verification with sentence-bound, user-facing text, table, and image evidence.

**Architecture:** Keep LightRAG references, final chunks, sidecar refs, source blocks, and assets as internal trace data. Add a product-layer evidence projection to the existing citation source response, improve sentence-to-evidence selection, restrict assets to directly used evidence, and render only the user projection in the query UI.

**Tech Stack:** FastAPI, Pydantic, SQLite product store, React 19, TypeScript, Vitest, pytest.

---

## File Map

- Modify `apps/api/rag_fusion_api/models.py`: add the typed user evidence response models.
- Modify `apps/api/rag_fusion_api/main.py`: build user evidence, improve answer sentence binding, gate assets, and recover direct-asset context.
- Modify `tests/test_product_api_persistence.py`: backend TDD coverage for the evidence contract and current regressions.
- Modify `apps/web/src/api/ingestion.ts`: add the user evidence response type.
- Modify `apps/web/src/pages/QueryPage.tsx`: render document, page, answer sentence, relevant text/table/image only.
- Modify `apps/web/src/styles/layout.css`: simplify the source dialog layout without changing unrelated page styles.
- Modify `apps/web/src/pages/productCopy.test.tsx`: assert that internal RAG terms are absent from user-facing copy.
- Modify `tests/test_web_product_workbench.py`: static regression checks for the new evidence projection.

### Task 1: Correct Answer Sentence Binding

**Files:**
- Modify: `tests/test_product_api_persistence.py`
- Modify: `apps/api/rag_fusion_api/main.py:5496-5551`

- [ ] **Step 1: Write failing tests for generic marker text and over-broad evidence**

Add tests that call `_answer_text_for_evidence()` with an answer whose marker appears in `根据文档 [E1]`, followed by two numeric result bullets. Assert that the returned text contains both supported numeric result lines and does not return only the introductory phrase. Add a second test where the citation snippet supports only one of several conclusions and assert that only the supported sentence is returned.

```python
def test_answer_text_for_evidence_skips_generic_intro_and_returns_supported_result_lines(self):
    answer = (
        "根据文档 [E1] 中的 Table 3，结果如下：\n"
        "* 联合治疗组：66 (13.4)\n"
        "* 对照组：66 (15.1)"
    )
    citation = {"snippet": "Mean (SD) letter score 66 (13.4) 66 (15.1)"}

    result = main_module._answer_text_for_evidence(answer, "E1", 1, citation)

    self.assertIn("66 (13.4)", result)
    self.assertIn("66 (15.1)", result)
    self.assertNotEqual(result, "根据文档 [E1]")
```

- [ ] **Step 2: Run the focused tests and verify RED**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_product_api_persistence.py -k "generic_intro or over_broad_evidence" -q
```

Expected: the generic marker test returns only the introductory segment, or the over-broad test returns unsupported text.

- [ ] **Step 3: Implement minimal supported-segment selection**

Update `_answer_text_for_evidence()` so a marker-adjacent segment is accepted only when it has meaningful overlap with the citation. When it is generic, score answer lines/sentences against the citation, keep only positively supported segments near the best score, preserve answer order, cap the result at three segments, and append the evidence marker once. Reuse `_answer_citation_score()`; do not add document-specific terms or values.

```python
def _supported_answer_segments(answer: str, citation: dict, limit: int = 3) -> list[str]:
    segments = _answer_binding_segments(answer)
    scored = [(_answer_citation_score(segment, citation), index, segment) for index, segment in enumerate(segments)]
    positive = [item for item in scored if item[0] >= 4]
    if not positive:
        return []
    best = max(item[0] for item in positive)
    threshold = max(4, best // 2)
    return [segment for score, _, segment in positive if score >= threshold][:limit]
```

- [ ] **Step 4: Run focused and existing answer-binding tests**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_product_api_persistence.py -k "answer_text_for_evidence or answer_binding" -q
```

Expected: all selected tests pass.

### Task 2: Restrict Assets and Recover Direct Asset Context

**Files:**
- Modify: `tests/test_product_api_persistence.py`
- Modify: `apps/api/rag_fusion_api/main.py:1519-1865`

- [ ] **Step 1: Write failing tests for irrelevant assets and direct table context**

Add an API test where a text citation's internal final chunk contains unrelated table/drawing placeholders. Assert that the source response contains no assets when the citation is not asset-directed. Add a direct table citation with page information but no `source_block_ids`; provide source blocks on that page and assert that the source response recovers limited same-page context.

```python
self.assertEqual(source.json()["assets"], [])
self.assertEqual(source.json()["evidence"]["kind"], "text")

table_source = self.client.get(f"/v1/knowledge-bases/kb-a/citations/{table_citation_id}/source").json()
self.assertEqual(table_source["evidence"]["kind"], "table")
self.assertTrue(table_source["evidence"]["text_passages"])
```

- [ ] **Step 2: Run focused tests and verify RED**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_product_api_persistence.py -k "irrelevant_assets or direct_table_context" -q
```

Expected: unrelated assets are currently returned and direct table context is empty.

- [ ] **Step 3: Implement asset gating and page fallback**

Pass citation metadata into `_citation_related_assets()`. Return assets only when the citation is a direct asset citation, the query is explicitly asset-oriented, or the answer text explicitly identifies the table/figure. For `_citation_asset_source_response()`, when no block directly owns the asset, select a small same-page context set using existing page indexes; do not claim those blocks are direct hits.

```python
def _citation_allows_assets(citation_raw: dict, answer_text: str) -> bool:
    if str(citation_raw.get("source_type") or "") == "asset":
        return True
    if str(citation_raw.get("chunk_id") or "").startswith("asset:"):
        return True
    return bool(re.search(r"\b(?:table|figure|fig\.?|image)\s*\d*\b|表\s*\d+|图\s*\d+|流程图", answer_text or "", re.I))
```

Filter non-renderable drawing assets when they have no preview file, caption, OCR, visual summary, or table data. Keep deduplication based on existing file and caption signatures.

- [ ] **Step 4: Run source mapping and asset tests**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_product_api_persistence.py -k "citation_source or asset" -q
```

Expected: all source and asset tests pass.

### Task 3: Add the User Evidence Projection

**Files:**
- Modify: `apps/api/rag_fusion_api/models.py:344-354`
- Modify: `apps/api/rag_fusion_api/main.py:1519-1780`
- Modify: `tests/test_product_api_persistence.py`

- [ ] **Step 1: Write a failing response-contract test**

Assert that every citation source response includes a user-facing evidence object with no internal identifiers:

```python
evidence = response.json()["evidence"]
self.assertEqual(evidence["document_title"], "Maturi RK. JAMA Ophthalmol. 2018.pdf")
self.assertEqual(evidence["kind"], "table")
self.assertEqual(evidence["page_start"], 5)
self.assertIn("66 (13.4)", evidence["answer_text"])
self.assertNotIn("chunk_id", evidence)
self.assertNotIn("source_block_ids", evidence)
```

- [ ] **Step 2: Run the contract test and verify RED**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_product_api_persistence.py -k "user_evidence_contract" -q
```

Expected: `evidence` is absent.

- [ ] **Step 3: Add typed evidence models and projection helper**

Add models equivalent to:

```python
class UserEvidencePassage(BaseModel):
    text: str
    page_idx: int | None = None
    is_direct: bool = False


class UserEvidence(BaseModel):
    kind: Literal["text", "table", "image", "mixed"]
    document_title: str
    answer_text: str
    page_start: int | None = None
    page_end: int | None = None
    text_passages: list[UserEvidencePassage] = Field(default_factory=list)
```

Add `evidence: UserEvidence | None = None` to `CitationSourceResponse`. Build it through one helper used by direct asset, traceable chunk, LightRAG final chunk, and mapping-missing responses. The helper derives user fields from the existing document, answer text, source summary, blocks, and filtered assets. It must clean serialized table metadata with existing display normalization before adding passages.

- [ ] **Step 4: Run all citation source tests**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_product_api_persistence.py -k "citation_source or user_evidence" -q
```

Expected: all selected tests pass.

### Task 4: Replace the Chunk-Oriented Source Dialog

**Files:**
- Modify: `apps/web/src/api/ingestion.ts:200-250`
- Modify: `apps/web/src/pages/QueryPage.tsx:225-390`
- Modify: `apps/web/src/styles/layout.css:1067-1265`
- Modify: `apps/web/src/pages/productCopy.test.tsx`
- Modify: `tests/test_web_product_workbench.py`

- [ ] **Step 1: Write failing frontend copy and structure tests**

Require user-facing labels and reject internal terms in the dialog section:

```typescript
expect(queryPage).toContain("答案中的依据")
expect(queryPage).toContain("来源资料")
expect(queryPage).toContain("原文上下文")
expect(queryPage).not.toContain("命中 chunk")
expect(queryPage).not.toContain("命中块数")
expect(queryPage).not.toContain("来源待确认")
```

- [ ] **Step 2: Run frontend tests and verify RED**

Run:

```powershell
cd apps\web
npm test -- productCopy.test.tsx
```

Expected: tests fail because the existing dialog exposes chunk/block terminology.

- [ ] **Step 3: Implement the evidence-focused dialog**

Extend the API type with `evidence`. Render:

1. Header: evidence number, document title, and page range.
2. “答案中的依据”: `evidence.answer_text`.
3. “来源资料”: relevant structured table/image, otherwise direct text passage.
4. “原文上下文”: limited `evidence.text_passages` when they add context.

Do not render chunk text, hit counts, source type diagnostics, block IDs, or mapping warnings. Preserve existing table scrolling and image lightbox controls. Use the existing card and modal visual language; do not redesign unrelated query controls.

- [ ] **Step 4: Run frontend tests and production build**

Run:

```powershell
cd apps\web
npm test
npm run build
```

Expected: all tests and build pass.

### Task 5: Full Regression and Real Data Acceptance

**Files:**
- Modify: `docs/stage3-final-acceptance-2026-07-10.md`
- Create: `docs/stage3-mvp-evidence-acceptance-2026-07-12.md`

- [ ] **Step 1: Run the backend regression suite**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_product_api_persistence.py tests/test_document_visual_acceptance_api.py tests/test_single_document_ingestion_api.py tests/test_web_product_workbench.py -q
```

Expected: all tests pass.

- [ ] **Step 2: Restart the API and verify health**

Restart only the API process on port 8081, leaving the real LightRAG workspaces and frontend data intact. Verify `/health`, `/v1/knowledge-bases`, and both retained document lists return 200.

- [ ] **Step 3: Run the real query matrix**

Run these questions against retained data:

```text
cc: 他最近一份工作是什么？主要负责什么？
cc: 他的第一份工作是什么？主要做了哪些项目？
医学: 研究比较了哪两种治疗方案，主要结论是什么？
医学: Table 3 中两组 Mean (SD) letter score 分别是多少？
医学: 这张流程图说明什么？
医学: Figure 2 展示了什么结果？
```

For each response, verify every displayed evidence opens, belongs to the correct document, supports its answer sentence, and shows only related text/table/image material.

- [ ] **Step 4: Record the acceptance result**

Write exact query IDs, evidence counts, answer paths, source kinds, page results, and any documented upstream limitation to `docs/stage3-mvp-evidence-acceptance-2026-07-12.md`. Do not claim VLM acceptance for the retained July 6 medical index unless the document is reindexed through the July 10 VLM pipeline.

- [ ] **Step 5: Run final hygiene checks**

Run:

```powershell
git diff --check
git status --short
```

Expected: no whitespace errors; only files belonging to this task are selected for the eventual commit.
