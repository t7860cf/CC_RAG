# MVP Product State Design

## Goal

Add the first product-owned state layer so the API can persist knowledge bases, documents, tasks, queries, and citations independently of LightRAG runtime state.

## Scope

This change keeps LightRAG as the short-term adapter backend. It does not move ingestion, indexing, graph, model, or parser logic into `rag-core`. It also does not add users, permissions, audit logs, or multimodal parsing.

## Architecture

The API owns a small SQLite database under `runtime/rag_fusion.sqlite3` by default. A new `rag_fusion_api.store` module is the only code that opens SQLite directly. `main.py` records product objects before and after adapter calls, while keeping existing POC response shapes stable.

## Data Model

- `knowledge_bases`: `id`, `name`, `description`, timestamps.
- `documents`: product document records keyed by source file path for text POC.
- `tasks`: product task records keyed by LightRAG `track_id`.
- `queries`: saved user question and generated answer.
- `citations`: saved citations returned from LightRAG `/query/data`.

## API Additions

- `GET /v1/knowledge-bases`
- `POST /v1/knowledge-bases`
- `GET /v1/knowledge-bases/{knowledge_base_id}`
- `GET /v1/knowledge-bases/{knowledge_base_id}/documents`
- `GET /v1/tasks`
- `GET /v1/knowledge-bases/{knowledge_base_id}/queries`

Existing endpoints remain:

- `POST /v1/knowledge-bases/{knowledge_base_id}/documents/texts`
- `GET /v1/tasks/{task_id}`
- `POST /v1/knowledge-bases/{knowledge_base_id}/query`

## UI Changes

The WebUI will load knowledge bases from the product API, create a knowledge base if needed, and render a compact document/task history. The query form continues to use the selected knowledge base.

## Testing

Unit tests cover store persistence without LightRAG. API tests use FastAPI `TestClient` and a fake LightRAG client to verify that API calls persist product records while preserving adapter behavior. The existing mapping tests remain unchanged.

