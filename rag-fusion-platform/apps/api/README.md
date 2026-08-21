# API POC

This is the first self-owned API layer for the RAG Fusion product.

It wraps LightRAG behind product endpoints so the frontend and product logic do not call upstream APIs directly.

## Environment

```powershell
$env:LIGHTRAG_BASE_URL = "http://127.0.0.1:9621"
$env:LIGHTRAG_API_KEY = ""
```

LightRAG native rerank uses LightRAG's upstream rerank bindings. For DashScope
`qwen3-rerank`, use the upstream `aliyun` binding and text-rerank endpoint:

```powershell
$env:RERANK_BINDING = "aliyun"
$env:RERANK_MODEL = "qwen3-rerank"
$env:RERANK_BINDING_API_KEY = "<dashscope-api-key>"
$env:RERANK_BINDING_HOST = "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank"
$env:MIN_RERANK_SCORE = "0"
```

Do not set `RERANK_BINDING` to `openai-compatible`; upstream LightRAG only
accepts `null`, `cohere`, `jina`, and `aliyun`.

## Run

```powershell
cd I:\codex\本地RAG\rag-fusion-platform_handoff_20260618_201015
.\.venv\Scripts\python.exe -m pip install -r apps\api\requirements.txt
.\.venv\Scripts\python.exe -m uvicorn rag_fusion_api.main:app --app-dir apps/api --host 127.0.0.1 --port 8081
```

For the current POC, LightRAG also needs a local tiktoken cache. The cache file is stored under:

```text
I:\codex\本地RAG\rag-fusion-platform_handoff_20260618_201015\runtime\tiktoken_cache
```

To start both LightRAG and the product API for POC testing:

```powershell
cd I:\codex\本地RAG\rag-fusion-platform_handoff_20260618_201015
.\scripts\start-poc-services.ps1
```

## First POC Endpoints

- `GET /health`
- `POST /v1/knowledge-bases/{knowledge_base_id}/documents/texts`
- `GET /v1/pipeline-status`
- `GET /v1/tasks/{task_id}`
- `POST /v1/knowledge-bases/{knowledge_base_id}/query`

## Current Query Behavior

The product API calls LightRAG `/query` for the generated answer and reference-backed citations. `/query/data` is reserved for structured retrieval diagnostics and should not replace the generated answer path. The response exposes `answer`, `citations`, and `raw`.

If LightRAG is not running at `LIGHTRAG_BASE_URL`, adapter-backed endpoints return `502 Bad Gateway`. `/health` does not require LightRAG.

LightRAG still requires real `LLM_BINDING_API_KEY` and `EMBEDDING_BINDING_API_KEY` values in `..\upstream\LightRAG\.env` before document processing and query generation can complete.

The copied LightRAG virtual environment is not portable across machines. Before starting the full stack, make sure `..\upstream\LightRAG\.venv\Scripts\lightrag-server.exe` exists. If it is missing, run:

```powershell
cd ..\upstream\LightRAG
.\.venv\Scripts\python.exe -m pip install -e ".[api]"
```

## Verify

```powershell
.\.venv\Scripts\python.exe -m unittest tests\test_lightrag_client_mapping.py
Invoke-WebRequest -UseBasicParsing -Uri http://127.0.0.1:8081/health
```

Run the full text RAG POC:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\run-poc-text-rag.ps1
```

The script submits a unique text document, waits for LightRAG indexing to finish, runs a query through the product API, and fails if processing does not reach `processed` or no citation is returned.

## Web UI

Start the full local test stack:

```powershell
cd I:\codex\本地RAG\rag-fusion-platform_handoff_20260618_201015
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\start-dev-stack.ps1
```

Then open:

```text
http://127.0.0.1:5173
```
