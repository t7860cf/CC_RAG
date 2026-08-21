# Stage 2-C / 2-D LibreOffice Retest

Date: 2026-07-07

## Scope

This retest covers:

- 2-C source verification asset display chain for table/drawing placeholders.
- 2-D DOCX/Office conversion dependency with LibreOffice.
- Clean runtime data after installing/configuring LibreOffice support.

It does not judge Stage 3 retrieval quality.

## LibreOffice Handling

The local offline installer exists at:

```text
D:\RAG_OFFLINE_ASSETS\installers\LibreOffice\LibreOffice_26.2.4_Win_x86-64.msi
```

Silent MSI install failed with exit code `1603`. The installer log showed:

```text
MsiSystemRebootPending = 1
```

To avoid requiring an immediate Windows reboot, LibreOffice was extracted with administrative install mode to:

```text
D:\RAG_OFFLINE_ASSETS\tools\LibreOffice_26.2.4\program\soffice.exe
```

The product parser now auto-discovers:

```text
{offline_assets_root}\tools\LibreOffice_26.2.4\program\soffice.exe
```

so future API restarts do not require a manual `SOFFICE_PATH`.

## Clean Data

Runtime test data was archived, not deleted:

```text
runtime\archive\clean-before-docx-2cd-20260707-002458
```

Kept:

- `runtime\logs`
- `runtime\tiktoken_cache`
- `runtime\mineru`

Moved to archive:

- product SQLite database
- uploads
- RAG-Anything parse cache
- sidecar preview cache
- LightRAG workspaces
- model usage log

## Verification Results

### LibreOffice Smoke

Converted DOCX to PDF successfully with extracted `soffice.exe`.

### DOCX Chain

Knowledge base:

```text
kb-docx-smoke
```

Document:

```text
mvp-target-chain-design-2026-06-29.docx
```

Results:

- parse preview: `preview_ready`
- source blocks: `15`
- assets: `13`
- traceable chunks: `15`
- final document status: `indexed`
- final LightRAG/product chunk count: `18`
- latest task: `succeeded / index_completed`

### Medical PDF Chain

Knowledge base:

```text
kb-med-smoke
```

Document:

```text
Maturi RK. JAMA Ophthalmol. 2018.pdf
```

Results:

- parse preview: `preview_ready`
- source blocks: `19`
- assets: `5`
- traceable chunks: `19`
- LightRAG processing completed
- document status after reconciliation: `indexed`
- LightRAG chunk count: `38`

Table-related source verification query produced:

- citation count: `8`
- one asset citation found
- source assets: `5`
- display mode: `mixed`
- raw placeholder types: `table,drawing`

This confirms the real PDF chain can resolve raw table/drawing placeholders to source assets.

## Remaining Observation

For the medical PDF, the first `confirm-index` response returned while LightRAG was still indexing. After LightRAG finished, a second `confirm-index` call reconciled product status to `indexed`.

This is a product status polling/reconciliation UX issue, not a LibreOffice or source asset mapping failure.

## Automated Checks

```text
python -m pytest tests/test_product_capabilities_api.py tests/test_product_api_persistence.py::ProductApiPersistenceTest::test_citation_source_links_lightrag_final_chunk_placeholders_to_document_assets tests/test_web_query_source_verification.py -q
```

Result:

```text
19 passed, 1 skipped, 1 warning
```
