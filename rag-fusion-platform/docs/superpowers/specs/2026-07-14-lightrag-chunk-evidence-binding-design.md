# LightRAG Chunk Evidence Binding Design

## Status

This document is the authoritative Stage 3 answer-and-evidence architecture as of 2026-07-14.
It supersedes the product-owned grounded-answer design dated 2026-07-13.

## Goal

Keep LightRAG responsible for retrieval, rerank, context construction, and the final answer while making every user-visible citation bind to an exact final chunk from the same query execution.

The product maps those validated bindings to its existing source-verification chain:

```text
answer evidence id
  -> LightRAG final chunk id
  -> sidecar refs
  -> parsed source blocks
  -> original page/context
  -> related table/image assets
```

## Confirmed Current Behavior

- The formal product query already uses LightRAG `/query` with `include_retrieval_data=true`.
- `/query/data` is retrieval-only and remains a diagnostic interface.
- LightRAG currently assigns `reference_id` by `file_path`, so all chunks from one document normally share one reference.
- The answer prompt receives `reference_id` and chunk content, but not a model-visible chunk identifier.
- The product therefore cannot determine which same-file chunk supported a sentence and currently guesses after answer generation.
- Product-side lexical binding, source-count supplementation, and table/image answer replacement can attach irrelevant evidence or change answer ownership.
- Query answer caching does not currently bind the cached answer to the ordered final chunk context.

## Decisions

### Answer ownership

LightRAG `/query` remains the only formal answer-generation path. The product must not replace it with `/query/data` plus a second product-owned answer model.

### Binding mode

Add an opt-in LightRAG query mode named `chunk_bindings`. Default behavior remains backward compatible.

After rerank and context truncation, LightRAG assigns stable request-local identifiers (`E1`, `E2`, ...) to the exact chunks supplied to the answer model. The model sees these identifiers and returns its answer with structured evidence bindings.

### Binding result

For every valid evidence identifier, LightRAG returns at least:

```json
{
  "evidence_id": "E1",
  "chunk_id": "chunk-identifier",
  "reference_id": "1",
  "file_path": "document.pdf"
}
```

Bindings are accepted only when the evidence identifier was present in the final model context. Unknown, fabricated, or truncated identifiers are rejected.

### Product responsibilities

The product:

- requests `chunk_bindings` from `/query`;
- accepts only upstream-validated bindings;
- projects a bound final chunk through existing source and asset mappings;
- shows only evidence actually used by the answer;
- fails closed when the answer has no valid binding.

The product does not:

- lexically guess answer-to-chunk relationships;
- scan all product chunks to supplement a source quota;
- rebalance sources across documents;
- generate replacement answers for resume, table, figure, or other domains;
- expose unreferenced retrieval candidates as answer evidence.

### Cache contract

Chunk-binding mode uses a versioned cache contract. Its answer cache identity includes a fingerprint of the ordered final model context, including chunk IDs and content. A cached answer may only be paired with the same evidence catalog.

### Assets

A validated final-chunk binding can project to related tables or images for display. Assets without caption, OCR, table text, or visual summary may be displayed as source material but cannot support a semantic answer. Asset semantic indexing is separate from citation binding and must not be replaced by product-side answer generation.

## API Compatibility

- Existing query requests without binding mode keep current upstream response compatibility.
- `/query/data` remains unchanged for diagnostics.
- The MVP product continues using non-streaming `/query`.
- Streaming binding support is outside this implementation unless the product starts using `/query/stream`.
- Existing file-level references remain available; chunk evidence identifiers are an additional contract.

## Failure Behavior

- An answer containing no valid evidence identifier returns no user-visible evidence and is treated by the product as ungrounded.
- An individual invalid identifier is omitted and recorded; it is never remapped to a similar chunk.
- No product fallback may add evidence that was not bound during answer generation.
- Failure and cache decisions must remain observable through existing query/usage diagnostics.

## Test Requirements

Upstream tests must cover:

- two chunks with the same `file_path` and file-level `reference_id` receive distinct evidence IDs;
- only chunks remaining after rerank/truncation appear in the evidence catalog;
- unknown evidence IDs are rejected;
- cache identity changes when ordered final chunk IDs or content change;
- default query behavior remains compatible;
- `/query` returns answer, retrieval data, and validated bindings from one execution.

Product tests must cover:

- the client requests binding mode through `/query`, never through `/query/data` for formal answers;
- same-file multi-chunk answers select only the upstream-bound chunk;
- no lexical guessing or whole-store source supplementation occurs;
- multi-document claims do not cross-bind sources;
- a bound chunk can project to its related table/image asset;
- an unbound answer fails closed;
- stage 1 ingestion and stage 2 source display remain unchanged.

## Acceptance Criteria

1. LightRAG remains the owner of the final answer and performs one formal answer-model call.
2. Every displayed `[E]` maps to a validated evidence ID from the same `/query` execution.
3. Every evidence ID maps unambiguously to one LightRAG final chunk.
4. Same-document chunks sharing one file reference cannot be confused.
5. Product code does not append, guess, rebalance, or replace answer evidence.
6. Cache reuse cannot pair an answer with a different final evidence context.
7. Tables and images are displayed only through the bound chunk's provenance.
8. Existing ingestion, final-chunk management, and source-verification workflows do not regress.

## Non-Goals

- Changing MinerU, RAG-Anything, parser, chunker, or sidecar generation.
- Replacing LightRAG retrieval or rerank in the product.
- Implementing product-owned answer generation or semantic validation.
- Adding domain-specific resume, medical, table-number, or figure-number rules.
- Guaranteeing correctness of source content that upstream parsing itself extracted incorrectly.
