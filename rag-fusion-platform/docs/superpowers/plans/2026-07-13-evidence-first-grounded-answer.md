# 已废止：Evidence-First Grounded Answer Implementation Plan

> 本计划已被 2026-07-14 的 LightRAG chunk evidence binding 设计与实施计划取代。不得执行本文定义的产品层回答生成链路；保留本文仅用于记录决策演进。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace post-hoc answer-to-citation guessing with a source-agnostic pipeline that retrieves through LightRAG, generates structured claims from normalized evidence, validates every claim, and exposes only evidence actually used by the answer.

**Architecture:** LightRAG remains the retrieval, graph, vector, and rerank engine through `/query/data`. The product converts returned chunks and directly related assets into `EvidenceUnit` objects, calls the configured OpenAI-compatible answer model once for structured claims, validates evidence IDs, support quotes, and exact facts, and fails closed when validation cannot succeed. Existing source verification APIs and frontend evidence rendering remain the user-facing projection.

**Tech Stack:** Python 3.11+, FastAPI, Pydantic v2, urllib OpenAI-compatible HTTP, SQLite `ProductStore`, pytest/unittest, existing React/Vite frontend regression suite.

---

## File Map

- Create `apps/api/rag_fusion_api/grounded_answer.py`: internal evidence model, provenance deduplication, structured answer schema, validation, evidence compaction, and rendering.
- Create `apps/api/rag_fusion_api/grounded_answer_client.py`: OpenAI-compatible structured answer HTTP client and usage parsing.
- Modify `apps/api/rag_fusion_api/config.py`: expose answer endpoint, API key, and model from existing `LLM_*` environment variables.
- Modify `apps/api/rag_fusion_api/lightrag_client.py`: add a clearly named retrieval-only method backed by `/query/data`.
- Modify `apps/api/rag_fusion_api/main.py`: inject the grounded answer client, replace the query orchestration path, record generation/validation usage, and remove obsolete post-hoc binding from the active path.
- Modify `apps/api/README.md`: document retrieval-only LightRAG plus grounded product generation.
- Create `tests/test_grounded_answer.py`: source-agnostic evidence and validation unit tests.
- Create `tests/test_grounded_answer_client.py`: HTTP payload, response, usage, and malformed-response tests.
- Modify `tests/test_lightrag_client_mapping.py`: verify retrieval-only mapping uses `/query/data`.
- Modify `tests/test_product_api_persistence.py`: migrate query tests to the new client and add endpoint-level grounding regressions.
- Modify `docs/stage3-mvp-user-evidence-acceptance-2026-07-12.md`: append the new acceptance baseline after real-data verification.

## Task 1: Add the Unified Evidence Contract

**Files:**
- Create: `apps/api/rag_fusion_api/grounded_answer.py`
- Create: `tests/test_grounded_answer.py`

- [ ] **Step 1: Write failing provenance and deduplication tests**

Add tests that use neutral document fixtures rather than resume, medical, Figure, or Table identifiers:

```python
from rag_fusion_api.grounded_answer import build_evidence_units


def test_same_asset_from_chunk_and_asset_candidate_is_one_evidence_unit():
    units = build_evidence_units([
        {
            "document_id": "doc-a",
            "chunk_id": "chunk-a",
            "source_block_ids": ["block-1"],
            "asset_id": "asset-1",
            "source_type": "lightrag_sidecar",
            "snippet": "Deployment workflow",
        },
        {
            "document_id": "doc-a",
            "chunk_id": "asset:asset-1",
            "source_block_ids": ["block-1"],
            "asset_id": "asset-1",
            "source_type": "asset",
            "snippet": "Deployment workflow with four stages",
        },
    ])

    assert len(units) == 1
    assert units[0].evidence_id == "E1"
    assert units[0].semantic_content == "Deployment workflow with four stages"


def test_equal_text_with_different_provenance_is_not_merged():
    units = build_evidence_units([
        {"document_id": "doc-a", "chunk_id": "a", "snippet": "same text"},
        {"document_id": "doc-b", "chunk_id": "b", "snippet": "same text"},
    ])

    assert [unit.evidence_id for unit in units] == ["E1", "E2"]


def test_table_kind_and_full_rows_come_from_asset_structure_not_asset_id():
    rows = [[{"text": "Metric"}, {"text": "Value"}]] + [
        [{"text": f"row-{index}"}, {"text": str(index)}]
        for index in range(1, 9)
    ]
    units = build_evidence_units([{
        "document_id": "doc-a",
        "chunk_id": "asset:opaque-1",
        "asset_id": "opaque-1",
        "snippet": "Results appendix",
        "_asset_item": {"asset_type": "table", "table": {"rows": rows}},
    }])

    assert units[0].kind == "table"
    assert "row-8 | 8" in units[0].semantic_content
```

- [ ] **Step 2: Run the unit tests and verify the module is missing**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_grounded_answer.py -q
```

Expected: collection fails with `ModuleNotFoundError: rag_fusion_api.grounded_answer`.

- [ ] **Step 3: Implement the minimal evidence models and provenance key**

Create the following public interface in `grounded_answer.py`:

```python
from __future__ import annotations

from dataclasses import dataclass, field
from html import unescape
import re
from typing import Any

from .table_utils import table_rows_from_html


@dataclass(frozen=True)
class EvidenceUnit:
    evidence_id: str
    document_id: str
    document_title: str
    kind: str
    semantic_content: str
    page_start: int | None
    page_end: int | None
    provenance_key: str
    source_citation: dict[str, Any] = field(compare=False)


def _provenance_key(citation: dict[str, Any], ordinal: int) -> str:
    document_id = str(citation.get("_traceable_document_id") or citation.get("document_id") or "")
    asset_id = str(citation.get("asset_id") or "")
    if asset_id:
        return f"asset:{document_id}:{asset_id}"
    block_ids = sorted(str(value) for value in citation.get("source_block_ids") or [] if value)
    if block_ids:
        return f"blocks:{document_id}:{'|'.join(block_ids)}"
    chunk_id = str(citation.get("_traceable_chunk_id") or citation.get("chunk_id") or "")
    if chunk_id:
        return f"chunk:{document_id}:{chunk_id}"
    return f"candidate:{document_id}:{ordinal}"


def _evidence_kind(citation: dict[str, Any]) -> str:
    asset = citation.get("_asset_item") if isinstance(citation.get("_asset_item"), dict) else {}
    if not asset:
        items = citation.get("_lightrag_asset_items") or []
        asset = items[0] if items and isinstance(items[0], dict) else {}
    asset_type = str(asset.get("asset_type") or "").lower()
    if asset_type == "table":
        return "table"
    if asset_type in {"image", "drawing", "chart"}:
        return "image"
    return "text"


def _clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", value or ""))).strip()


def _asset_from_citation(citation: dict[str, Any]) -> dict[str, Any]:
    asset = citation.get("_asset_item") if isinstance(citation.get("_asset_item"), dict) else {}
    if asset:
        return asset
    items = citation.get("_lightrag_asset_items") or []
    return items[0] if items and isinstance(items[0], dict) else {}


def _table_semantic_content(asset: dict[str, Any]) -> str:
    table = asset.get("table") if isinstance(asset.get("table"), dict) else {}
    rows = table.get("rows") if isinstance(table.get("rows"), list) else []
    if len(rows) == 1 and isinstance(rows[0], list) and len(rows[0]) == 1:
        cell = rows[0][0] if isinstance(rows[0][0], dict) else {}
        html = str(cell.get("text") or "")
        if "<table" in html.lower():
            rows = table_rows_from_html(html) or rows
    rendered = []
    for row in rows:
        if not isinstance(row, list):
            continue
        cells = [_clean_text(str(cell.get("text") or "")) for cell in row if isinstance(cell, dict)]
        if any(cells):
            rendered.append(" | ".join(cells))
    return "\n".join(rendered)


def _semantic_content(citation: dict[str, Any]) -> str:
    parts = [str(citation.get("snippet") or "").strip()]
    asset = _asset_from_citation(citation)
    if _evidence_kind(citation) == "table":
        parts.append(_table_semantic_content(asset))
    return "\n".join(dict.fromkeys(part for part in parts if part)).strip()


def build_evidence_units(citations: list[dict[str, Any]]) -> list[EvidenceUnit]:
    selected: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for ordinal, citation in enumerate(citations):
        content = _semantic_content(citation)
        if not content:
            continue
        key = _provenance_key(citation, ordinal)
        current = selected.get(key)
        if current is None:
            selected[key] = dict(citation)
            order.append(key)
        elif len(content) > len(_semantic_content(current)):
            selected[key] = dict(citation)

    units: list[EvidenceUnit] = []
    for index, key in enumerate(order, start=1):
        citation = selected[key]
        units.append(
            EvidenceUnit(
                evidence_id=f"E{index}",
                document_id=str(citation.get("_traceable_document_id") or citation.get("document_id") or ""),
                document_title=str(citation.get("source_title") or citation.get("title") or ""),
                kind=_evidence_kind(citation),
                semantic_content=_semantic_content(citation),
                page_start=citation.get("page_idx"),
                page_end=citation.get("page_idx"),
                provenance_key=key,
                source_citation=dict(citation),
            )
        )
    return units
```

Do not inspect filenames, years, people, or domain vocabulary in this module.

- [ ] **Step 4: Run the evidence tests**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_grounded_answer.py -q
```

Expected: all provenance and structural source-kind tests pass.

- [ ] **Step 5: Commit the contract**

```powershell
git add apps/api/rag_fusion_api/grounded_answer.py tests/test_grounded_answer.py
git commit -m "feat: add unified evidence contract"
```

## Task 2: Add Structured Claims and Deterministic Validation

**Files:**
- Modify: `apps/api/rag_fusion_api/grounded_answer.py`
- Modify: `tests/test_grounded_answer.py`

- [ ] **Step 1: Write failing validation tests**

Cover valid support, unknown evidence IDs, missing quotes, unsupported numbers, and evidence compaction:

```python
from rag_fusion_api.grounded_answer import (
    GroundedAnswerDraft,
    validate_grounded_answer,
    compact_grounded_answer,
)


def test_validation_rejects_unknown_evidence_and_unsupported_number():
    units = build_evidence_units([
        {"document_id": "doc-a", "chunk_id": "a", "snippet": "The service ran for 12 months."},
    ])
    draft = GroundedAnswerDraft.model_validate({
        "claims": [{
            "text": "The service ran for 24 months.",
            "supports": [{"evidence_id": "E9", "support_quote": "24 months"}],
        }],
        "insufficient_evidence": False,
    })

    errors = validate_grounded_answer(draft, units)

    assert "unknown_evidence:E9" in errors
    assert any(error.startswith("unsupported_number:24") for error in errors)


def test_compaction_returns_only_used_evidence_in_first_use_order():
    units = build_evidence_units([
        {"document_id": "doc-a", "chunk_id": "a", "snippet": "alpha"},
        {"document_id": "doc-b", "chunk_id": "b", "snippet": "beta"},
    ])
    draft = GroundedAnswerDraft.model_validate({
        "claims": [{
            "text": "Beta is reported.",
            "supports": [{"evidence_id": "E2", "support_quote": "beta"}],
        }],
        "insufficient_evidence": False,
    })

    compacted, used_units = compact_grounded_answer(draft, units)

    assert compacted.claims[0].supports[0].evidence_id == "E1"
    assert [unit.semantic_content for unit in used_units] == ["beta"]
```

- [ ] **Step 2: Run the tests and verify missing schemas fail**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_grounded_answer.py -q
```

Expected: import fails for `GroundedAnswerDraft` or validation functions.

- [ ] **Step 3: Implement the schemas and validator**

Add Pydantic schemas and these functions:

```python
import re
from pydantic import BaseModel, Field


class ClaimSupport(BaseModel):
    evidence_id: str
    support_quote: str = Field(min_length=1)


class GroundedClaim(BaseModel):
    text: str = Field(min_length=1)
    supports: list[ClaimSupport] = Field(min_length=1)


class GroundedAnswerDraft(BaseModel):
    claims: list[GroundedClaim] = Field(default_factory=list)
    insufficient_evidence: bool = False


def _normalized_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().lower()


def _numbers(value: str) -> set[str]:
    return set(re.findall(r"(?<![A-Za-z])\d+(?:[.,]\d+)*(?:%)?", value))


def validate_grounded_answer(draft: GroundedAnswerDraft, units: list[EvidenceUnit]) -> list[str]:
    by_id = {unit.evidence_id: unit for unit in units}
    errors: list[str] = []
    for claim_index, claim in enumerate(draft.claims):
        support_texts: list[str] = []
        for support in claim.supports:
            unit = by_id.get(support.evidence_id)
            if unit is None:
                errors.append(f"unknown_evidence:{support.evidence_id}")
                continue
            if _normalized_text(support.support_quote) not in _normalized_text(unit.semantic_content):
                errors.append(f"quote_not_found:{claim_index}:{support.evidence_id}")
                continue
            support_texts.append(support.support_quote)
        supported_numbers = _numbers(" ".join(support_texts))
        for number in sorted(_numbers(claim.text) - supported_numbers):
            errors.append(f"unsupported_number:{number}:claim:{claim_index}")
    if not draft.insufficient_evidence and not draft.claims:
        errors.append("missing_claims")
    return errors
```

Implement `compact_grounded_answer()` so it preserves claim order, keeps evidence in first-use order, and rewrites IDs to contiguous `E1..En` without changing claim or quote text.

- [ ] **Step 4: Add answer rendering tests and implementation**

Test and implement:

```python
def render_grounded_answer(draft: GroundedAnswerDraft) -> str:
    rendered = []
    for claim in draft.claims:
        markers = " ".join(f"[{value}]" for value in dict.fromkeys(s.evidence_id for s in claim.supports))
        rendered.append(f"{claim.text.rstrip()} {markers}".strip())
    return "\n\n".join(rendered)
```

Expected: each claim displays only its own evidence markers and no standalone “evidence source” footer.

- [ ] **Step 5: Commit validation**

```powershell
git add apps/api/rag_fusion_api/grounded_answer.py tests/test_grounded_answer.py
git commit -m "feat: validate grounded answer claims"
```

## Task 3: Add the OpenAI-Compatible Grounded Answer Client

**Files:**
- Create: `apps/api/rag_fusion_api/grounded_answer_client.py`
- Modify: `apps/api/rag_fusion_api/config.py`
- Create: `tests/test_grounded_answer_client.py`

- [ ] **Step 1: Write failing client configuration and payload tests**

Test that settings reuse the existing LightRAG model environment and that the client sends only the question and serialized evidence:

```python
def test_load_settings_reuses_lightrag_llm_environment(monkeypatch):
    monkeypatch.setenv("LLM_BINDING_HOST", "https://example.test/v1")
    monkeypatch.setenv("LLM_BINDING_API_KEY", "secret")
    monkeypatch.setenv("LLM_MODEL", "answer-model")

    settings = load_settings()

    assert settings.answer_base_url == "https://example.test/v1"
    assert settings.answer_api_key == "secret"
    assert settings.answer_model == "answer-model"
```

Mock `urlopen` and assert the request targets `/chat/completions`, uses `temperature: 0`, requests JSON output, and includes `E1` plus `semantic_content` without internal block or asset debug structures.

- [ ] **Step 2: Run tests and verify settings/client are missing**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_grounded_answer_client.py -q
```

Expected: imports or `Settings` attributes fail.

- [ ] **Step 3: Add answer settings**

Extend `Settings` and `load_settings()`:

```python
answer_base_url: str = ""
answer_api_key: str | None = None
answer_model: str = ""
```

```python
answer_base_url=(os.getenv("RAG_FUSION_ANSWER_BASE_URL") or os.getenv("LLM_BINDING_HOST") or "").rstrip("/"),
answer_api_key=os.getenv("RAG_FUSION_ANSWER_API_KEY") or os.getenv("LLM_BINDING_API_KEY"),
answer_model=os.getenv("RAG_FUSION_ANSWER_MODEL") or os.getenv("LLM_MODEL") or "",
```

Do not introduce a second `.env` parser; `start-dev-stack.ps1` already injects `LLM_*` variables into the API process.

- [ ] **Step 4: Implement the client**

Create:

```python
from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from pydantic import ValidationError

from .config import Settings
from .grounded_answer import EvidenceUnit, GroundedAnswerDraft


@dataclass(frozen=True)
class GroundedGeneration:
    draft: GroundedAnswerDraft
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    model: str
    raw_response: dict[str, Any]


class GroundedAnswerClientError(RuntimeError):
    pass


class GroundedAnswerFormatError(GroundedAnswerClientError):
    pass


class GroundedAnswerHttpClient:
    def __init__(self, settings: Settings):
        self._settings = settings

    @property
    def enabled(self) -> bool:
        return bool(self._settings.answer_base_url and self._settings.answer_api_key and self._settings.answer_model)

    def generate(
        self,
        question: str,
        evidence: list[EvidenceUnit],
        validation_errors: list[str] | None = None,
    ) -> GroundedGeneration:
        if not self.enabled:
            raise GroundedAnswerClientError("answer model is not configured")
        evidence_payload = [
            {
                "evidence_id": unit.evidence_id,
                "document_title": unit.document_title,
                "kind": unit.kind,
                "page_start": unit.page_start,
                "page_end": unit.page_end,
                "semantic_content": unit.semantic_content,
            }
            for unit in evidence
        ]
        user_payload: dict[str, Any] = {
            "question": question,
            "evidence": evidence_payload,
        }
        if validation_errors:
            user_payload["previous_validation_errors"] = validation_errors
        body = {
            "model": self._settings.answer_model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Answer only from the supplied evidence. Return JSON with claims and "
                        "insufficient_evidence. Every claim must contain supports with an evidence_id "
                        "and an exact support_quote copied from semantic_content. Do not use external "
                        "knowledge. Use the question language. If evidence is insufficient, return no "
                        "claims and set insufficient_evidence to true."
                    ),
                },
                {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
            ],
        }
        request = Request(
            f"{self._settings.answer_base_url}/chat/completions",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self._settings.answer_api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=self._settings.request_timeout_seconds) as response:
                raw = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="ignore")
            raise GroundedAnswerClientError(f"answer HTTP {exc.code}: {detail}") from exc
        except (URLError, TimeoutError) as exc:
            raise GroundedAnswerClientError(f"answer request failed: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise GroundedAnswerFormatError("answer response was not valid JSON") from exc

        try:
            content = raw["choices"][0]["message"]["content"]
            draft = GroundedAnswerDraft.model_validate_json(content)
        except (KeyError, IndexError, TypeError, ValidationError, json.JSONDecodeError) as exc:
            raise GroundedAnswerFormatError("answer response was not valid grounded JSON") from exc
        usage = raw.get("usage") if isinstance(raw.get("usage"), dict) else {}
        return GroundedGeneration(
            draft=draft,
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
            total_tokens=int(usage.get("total_tokens") or 0),
            model=str(raw.get("model") or self._settings.answer_model),
            raw_response=raw,
        )
```

The system prompt must require exact JSON matching `GroundedAnswerDraft`, forbid external knowledge, require exact support quotes, preserve the question language, and set `insufficient_evidence=true` when the supplied evidence is insufficient. The user payload must contain only `evidence_id`, `document_title`, `kind`, `page_start`, `page_end`, and `semantic_content`.

Treat HTTP/network errors as `GroundedAnswerClientError` service failures. Treat invalid JSON or invalid Pydantic structure as `GroundedAnswerFormatError`; only the format error participates in the single allowed validation retry.

- [ ] **Step 5: Run client tests**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_grounded_answer_client.py -q
```

Expected: payload, parsing, usage, HTTP failure, and malformed JSON tests pass.

- [ ] **Step 6: Commit the client**

```powershell
git add apps/api/rag_fusion_api/config.py apps/api/rag_fusion_api/grounded_answer_client.py tests/test_grounded_answer_client.py
git commit -m "feat: add grounded answer model client"
```

## Task 4: Switch LightRAG to Retrieval-Only Querying

**Files:**
- Modify: `apps/api/rag_fusion_api/lightrag_client.py`
- Modify: `tests/test_lightrag_client_mapping.py`
- Modify: `tests/test_product_api_persistence.py`

- [ ] **Step 1: Write a failing retrieval-only mapping test**

Add a test that calls `query_evidence()` and asserts:

```python
assert request.method == "POST"
assert request.full_url.endswith("/query/data")
assert response.answer == ""
assert response.citations[0].chunk_id == "chunk-1"
```

- [ ] **Step 2: Run the mapping test and verify the method is missing**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_lightrag_client_mapping.py -q
```

Expected: `AttributeError: LightRagHttpClient has no attribute query_evidence`.

- [ ] **Step 3: Add the retrieval-only method**

Add a small named wrapper rather than changing the existing public method silently:

```python
def query_evidence(self, question: str, mode: str, top_k: int | None, **kwargs: Any) -> QueryResponse:
    return self.query_retrieval_data(question, mode, top_k, **kwargs)
```

- [ ] **Step 4: Add test-fixture compatibility without preserving old production behavior**

In `FakeLightRagClient`, add:

```python
def query_evidence(self, question, mode, top_k, **kwargs):
    return self.query_data(question, mode, top_k, **kwargs)
```

This keeps existing test-specific retrieval fixtures usable while production calls `/query/data`. Do not read or preserve `QueryResponse.answer` in the new product query path.

- [ ] **Step 5: Run mapping and persistence smoke tests**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_lightrag_client_mapping.py tests\test_product_api_persistence.py -q
```

Expected at this checkpoint: mapping tests pass; persistence failures remain limited to tests that assert the old LightRAG-answer path.

- [ ] **Step 6: Commit retrieval-only support**

```powershell
git add apps/api/rag_fusion_api/lightrag_client.py tests/test_lightrag_client_mapping.py tests/test_product_api_persistence.py
git commit -m "feat: expose retrieval-only LightRAG query"
```

## Task 5: Replace Query Orchestration with Evidence-First Generation

**Files:**
- Modify: `apps/api/rag_fusion_api/main.py`
- Modify: `tests/test_product_api_persistence.py`

- [ ] **Step 1: Add a fake grounded answer client and dependency override**

Add a deterministic fake returning `GroundedGeneration` and track calls/retries:

```python
class FakeGroundedAnswerClient:
    enabled = True

    def __init__(self):
        self.calls = []
        self.drafts = []

    def queue(self, *drafts):
        self.drafts.extend(GroundedAnswerDraft.model_validate(value) for value in drafts)

    def generate(self, question, evidence, validation_errors=None):
        self.calls.append({
            "question": question,
            "evidence_ids": [unit.evidence_id for unit in evidence],
            "validation_errors": list(validation_errors or []),
        })
        if self.drafts:
            draft = self.drafts.pop(0)
        else:
            first = evidence[0]
            draft = GroundedAnswerDraft.model_validate({
                "claims": [{
                    "text": first.semantic_content,
                    "supports": [{
                        "evidence_id": first.evidence_id,
                        "support_quote": first.semantic_content,
                    }],
                }],
                "insufficient_evidence": False,
            })
        return GroundedGeneration(
            draft=draft,
            prompt_tokens=10,
            completion_tokens=5,
            total_tokens=15,
            model="fake-answer-model",
            raw_response={},
        )
```

Extend `setUp()` with an override for `get_grounded_answer_client`, and clear it in `tearDown()`.

- [ ] **Step 2: Write failing endpoint tests for core invariants**

Use generic documents `doc-a` and `doc-b`. Implement these exact cases:

| Test | Retrieval candidates | Generated claims | Required assertion |
|---|---|---|---|
| `test_query_uses_only_evidence_referenced_by_generated_claims` | `alpha`, `beta` | one claim supported by `E2` quote `beta` | one citation remains, renumbered to `E1`, with snippet `beta` |
| `test_query_does_not_add_similar_unreferenced_candidate` | two chunks containing the same organization but different dates | claim supported only by the first chunk | second chunk is absent from citations |
| `test_query_keeps_two_documents_bound_to_their_own_claims` | one candidate per document | two claims, each quoting its own document | each citation `answer_text` contains only its own claim |
| `test_query_retries_once_after_invalid_support_quote` | one candidate `alpha` | first draft quotes `missing`, second quotes `alpha` | two client calls and one final citation |
| `test_query_fails_closed_after_second_invalid_draft` | one candidate `alpha` | both drafts quote `missing` | insufficient-evidence answer and zero citations |
| `test_query_does_not_describe_image_without_semantic_content` | displayable asset with empty snippet | no claims and `insufficient_evidence=true` | zero citations and no generated image description |

For the first case, use this complete assertion pattern after posting the query:

```python
self.fake_answer_client.queue({
    "claims": [{
        "text": "Beta is the supported result.",
        "supports": [{"evidence_id": "E2", "support_quote": "beta"}],
    }],
    "insufficient_evidence": False,
})
response = self.client.post(
    "/v1/knowledge-bases/kb-a/query",
    json={"question": "Which result is supported?", "mode": "vector", "top_k": 5},
)
body = response.json()
assert response.status_code == 200
assert body["answer"] == "Beta is the supported result. [E1]"
assert [item["snippet"] for item in body["citations"]] == ["beta"]
assert [item["evidence_id"] for item in body["citations"]] == ["E1"]
```

- [ ] **Step 3: Run the new endpoint tests and verify they fail on the old path**

Run each new test directly, for example:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_product_api_persistence.py::ProductApiPersistenceTest::test_query_does_not_add_similar_unreferenced_candidate -q
```

Expected: failures show old post-hoc citation selection or missing grounded client dependency.

- [ ] **Step 4: Add grounded answer dependency injection**

Add:

```python
def get_grounded_answer_client(settings: Settings = Depends(get_settings)) -> GroundedAnswerHttpClient:
    return GroundedAnswerHttpClient(settings)
```

Inject it into `query()` and return HTTP 503 before retrieval when the client is not configured. Tests use the fake client, while the real dev stack reuses `LLM_*` settings.

- [ ] **Step 5: Implement one orchestration helper**

Create `_generate_validated_answer()` in `main.py` with this contract:

```python
def _generate_validated_answer(
    answer_client: GroundedAnswerHttpClient,
    question: str,
    evidence_units: list[EvidenceUnit],
) -> tuple[GroundedAnswerDraft, list[EvidenceUnit], dict[str, Any]]:
    attempts = []
    try:
        generation = answer_client.generate(question, evidence_units)
    except GroundedAnswerFormatError:
        generation = None
        errors = ["invalid_grounded_json"]
    else:
        attempts.append(generation)
        errors = validate_grounded_answer(generation.draft, evidence_units)
    if errors:
        try:
            generation = answer_client.generate(question, evidence_units, validation_errors=errors)
        except GroundedAnswerFormatError:
            generation = None
            errors = ["invalid_grounded_json"]
        else:
            attempts.append(generation)
            errors = validate_grounded_answer(generation.draft, evidence_units)
    if errors:
        return GroundedAnswerDraft(claims=[], insufficient_evidence=True), [], {
            "status": "rejected",
            "validation_errors": errors,
            "attempts": attempts,
        }
    assert generation is not None
    compacted, used_units = compact_grounded_answer(generation.draft, evidence_units)
    return compacted, used_units, {"status": "accepted", "validation_errors": [], "attempts": attempts}
```

Do not add fallback scanning, source-count targets, or domain-specific branches.

- [ ] **Step 6: Replace the active query path**

Change `_run_evidence_retrieval()` to use `client.query_evidence()`. After retrieval:

1. Enrich LightRAG citations through the existing traceability resolver.
2. Add only directly matched metadata assets returned by the existing generic asset lookup; this lookup may identify structural labels but must not generate answers or bind claims.
3. Build and deduplicate `EvidenceUnit` objects.
4. Generate and validate claims.
5. Render `answer`, `answer_sections`, and citations from the validated draft and used units.
6. Set each citation's `answer_text` directly from claims that reference it.
7. Persist only used citations.

Do not call `_answer_evidence_citations`, `_limited_evidence_citations`, `_ensure_answer_source_coverage`, `_product_lightrag_answer`, `_bind_unreferenced_answer_evidence`, `_bind_partial_answer_evidence`, or `_prune_unreferenced_evidence` from the new path.

- [ ] **Step 7: Implement fail-closed output**

When there are no evidence units, the draft declares insufficient evidence, or both generation attempts fail validation, return:

```python
answer = "现有资料不足以支持回答。"
final_citations = []
answer_sections = [{"id": "answer", "text": answer, "evidence_ids": []}]
```

Use the English equivalent when the question contains no Chinese characters.

- [ ] **Step 8: Run endpoint tests**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_product_api_persistence.py -q
```

Expected: new grounding tests pass; remaining failures identify obsolete tests for the removed post-hoc behavior.

- [ ] **Step 9: Commit the active pipeline**

```powershell
git add apps/api/rag_fusion_api/main.py tests/test_product_api_persistence.py
git commit -m "feat: generate answers from validated evidence"
```

## Task 6: Record Generation and Validation Audit Data

**Files:**
- Modify: `apps/api/rag_fusion_api/main.py`
- Modify: `tests/test_product_api_persistence.py`

- [ ] **Step 1: Write failing usage tests**

Assert a successful query records:

- one `query_data` operation;
- one `answer` operation with provider `product` and the configured model;
- candidate, normalized, deduplicated, used, and rejected-claim counts;
- validation status `accepted`;
- no `asset_answer` operation.

Assert an invalid first draft records two answer attempts and `retry_reason`, while a double failure records `validation_rejected` and no user citations.

- [ ] **Step 2: Run usage tests and verify missing fields**

Run the new usage test methods directly. Expected: assertions fail because the old `_record_answer_usage()` reads LightRAG raw data.

- [ ] **Step 3: Replace answer usage recording**

Record each `GroundedGeneration` attempt through `ProductStore.record_model_usage()`:

```python
store.record_model_usage(
    provider="product",
    model=generation.model,
    operation="answer",
    status="succeeded" if accepted else "validation_failed",
    prompt_tokens=generation.prompt_tokens,
    completion_tokens=generation.completion_tokens,
    total_tokens=generation.total_tokens,
    workspace=workspace,
    knowledge_base_id=knowledge_base_id,
    raw_json={
        "attempt": attempt_index,
        "validation_errors": validation_errors,
        "candidate_count": candidate_count,
        "normalized_evidence_count": normalized_count,
        "used_evidence_count": used_count,
    },
)
```

Do not store API keys or full prompts. Keep LightRAG `query_data` and rerank audit behavior unchanged.

- [ ] **Step 4: Update query debug output**

Set:

```python
"generator_model": generation.model,
"answer_path": "grounded_structured" if accepted else "insufficient_evidence",
"answer_grounding": "validated_evidence",
"generation_attempts": len(attempts),
"validation_status": status,
```

- [ ] **Step 5: Run persistence tests**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_product_api_persistence.py -q
```

Expected: usage and query response tests pass except tests deliberately tied to helpers removed in Task 7.

- [ ] **Step 6: Commit audit support**

```powershell
git add apps/api/rag_fusion_api/main.py tests/test_product_api_persistence.py
git commit -m "feat: audit grounded answer validation"
```

## Task 7: Remove Obsolete Post-Hoc and Domain-Specific Answer Binding

**Files:**
- Modify: `apps/api/rag_fusion_api/main.py`
- Modify: `tests/test_product_api_persistence.py`
- Modify: `apps/api/README.md`

- [ ] **Step 1: Identify only helpers orphaned by the new query path**

Run:

```powershell
rg -n "_answer_evidence_citations|_ensure_answer_source_coverage|_bind_unreferenced_answer_evidence|_bind_partial_answer_evidence|_compose_resume_experience_sections|_compose_table_row_answer|_compose_asset_grounded_answer" apps/api tests -S
```

Expected: references exist only in helper definitions and legacy tests. Do not delete ingestion-time semantic chunking or source-traceability functions with similar resume/table names unless they are independently proven unused.

- [ ] **Step 2: Remove legacy query-answer helpers and their direct tests**

Remove helpers used only to:

- infer evidence after answer generation;
- force source coverage;
- compose resume answers from the entire store;
- compose table/image answers outside the unified generator;
- rewrite LightRAG document references into guessed evidence IDs.

Delete or rewrite direct unit tests that assert these obsolete behaviors, including the old `test_query_preserves_lightrag_answer_as_final_answer`, ungrounded LightRAG preservation tests, reference rewrite tests, partial-binding tests, and source-count supplementation tests.

Retain tests for source resolution, table parsing, asset display, image zoom, and ingestion chunk quality because those validate independent capabilities.

- [ ] **Step 3: Add a source-code guard against reintroducing domain answer branches**

Add a test that inspects the active query function source and asserts it does not call the removed helpers. The test should check function calls, not ban words such as `table` or `image`, because evidence adapters legitimately handle structural source kinds.

- [ ] **Step 4: Update API documentation**

Replace the outdated statement that `/query/data` is diagnostic-only. Document:

```text
LightRAG /query/data -> normalized evidence -> structured answer model -> deterministic validation -> user evidence
```

State that unsupported claims are removed or rejected and that normal queries perform one answer generation call.

- [ ] **Step 5: Run focused backend suites**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_grounded_answer.py tests\test_grounded_answer_client.py tests\test_lightrag_client_mapping.py tests\test_product_api_persistence.py -q
```

Expected: all focused tests pass.

- [ ] **Step 6: Commit cleanup**

```powershell
git add apps/api/rag_fusion_api/main.py apps/api/README.md tests/test_product_api_persistence.py
git commit -m "refactor: remove post-hoc evidence guessing"
```

## Task 8: Full Regression and Real-Data Acceptance

**Files:**
- Modify: `docs/stage3-mvp-user-evidence-acceptance-2026-07-12.md`

- [ ] **Step 1: Run the complete backend suite**

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q
```

Expected: zero failures. Record the exact pass count in the acceptance document.

- [ ] **Step 2: Run frontend tests and production build**

```powershell
Set-Location apps\web
npm test -- --run
npm run build
Set-Location ..\..
```

Expected: all frontend tests pass and Vite production build exits 0.

- [ ] **Step 3: Restart only after automated tests pass**

Use `scripts/start-dev-stack.ps1` after confirming the existing processes can be safely replaced. Verify:

```powershell
Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8081/health
Invoke-WebRequest -UseBasicParsing http://127.0.0.1:9621/health
```

Expected: both return HTTP 200. Keep the frontend available at `http://127.0.0.1:5173`.

- [ ] **Step 4: Run the real acceptance matrix without changing stored documents**

Use the retained resume and medical knowledge bases for regression only:

1. Exact organization/date fact.
2. Recent experience summary.
3. Exact structured table row values.
4. A figure with caption/OCR/visual summary.
5. A two-document comparison.
6. A negative question whose answer is absent.

For each query verify:

- every answer claim has an `[E]` marker;
- every displayed source is used by a claim;
- every source opens to the correct document and text/table/image;
- no duplicate provenance appears;
- absent evidence produces the insufficient-evidence response;
- usage shows one normal answer call or at most one validation retry.

Do not change code to make an individual matrix question pass. A failure must be reduced to a source-agnostic invariant test before fixing.

- [ ] **Step 5: Append factual acceptance results**

Add a dated section to `docs/stage3-mvp-user-evidence-acceptance-2026-07-12.md` containing query IDs, result status, evidence counts, generation attempts, validation status, test counts, and any remaining upstream parsing limitation.

- [ ] **Step 6: Verify the final diff**

```powershell
git diff --check
git status --short
```

Expected: no whitespace errors. Historical unrelated worktree changes may remain, but the implementation files must be clearly separable.

- [ ] **Step 7: Commit acceptance evidence**

```powershell
git add docs/stage3-mvp-user-evidence-acceptance-2026-07-12.md
git commit -m "docs: verify evidence-first answer workflow"
```

## Completion Gate

The implementation is complete only when all conditions hold:

- Production queries use LightRAG retrieval-only data and do not use its free-form answer as the user answer.
- The final answer is rendered exclusively from validated structured claims.
- Every displayed evidence item is referenced by at least one claim.
- No active query path scans the full knowledge base to supplement citations.
- No active answer binding branch depends on resume, medical, paper, Figure, or Table domain rules.
- Normal queries perform one answer-model call; only validation failure permits one retry.
- Backend tests, frontend tests, production build, and the real-data matrix pass with fresh evidence.
