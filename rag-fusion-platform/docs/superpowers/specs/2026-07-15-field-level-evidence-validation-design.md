# Field-Level Evidence Validation Design

## Goal

Extend LightRAG chunk evidence binding so a valid citation also guarantees that
technical terms and numeric facts in each cited answer line are supported by the
cited final chunks. The product remains a transport, audit, and source-display
layer; it does not rewrite answers or add domain rules.

## Decisions

- Validation runs in upstream LightRAG after answer normalization.
- Each cited answer line is checked only against its cited final chunks.
- Numeric values preserve sign and decimal precision. A value with a unit must
  use the same unit found in evidence.
- Uppercase technical terms used by the answer must occur in the cited evidence
  or the user's question.
- Structured table values take priority over rounded prose when a matching table
  row and column are present in the final evidence context.
- Validation failures trigger at most one deterministic correction call using
  the same evidence context. A second failure returns `INSUFFICIENT_EVIDENCE`.
- Correction count and validation errors are returned through the existing
  evidence-binding metadata and query API for usage/debug audit.

## Non-Goals

- No parser, chunker, sidecar, retrieval, or rerank changes.
- No hard-coded medical, resume, document-title, table-number, or figure rules.
- No product-owned answer generation.
- No attempt to correct facts that are already wrong in the parsed source.

## Acceptance

1. `13` is rejected when a matching structured table fact requires `13.4`.
2. `CRT` is rejected when cited evidence and the question only support `CST`.
3. A changed sign, unit, or explicitly named table group is rejected.
4. One correction call can produce a valid bound answer and is audited.
5. A second invalid answer fails closed with no user-visible evidence.
6. Existing chunk binding, document scoping, cache, ingestion, and source display
   tests remain green.
