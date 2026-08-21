# Text RAG POC Acceptance

Date: 2026-06-18

## Latest Result

Passed on 2026-06-18 after adding generated-answer support.

```json
{
  "passed": true,
  "runId": "20260618_162952",
  "document": "poc/rag-fusion-poc-script-20260618-163001.txt",
  "taskId": "insert_20260618_163001_2032a024",
  "finalStatus": "processed",
  "citationCount": 1,
  "queryStatus": "success",
  "queryAnswerLength": 742
}
```

## Previous Result

Passed.

## Command

```powershell
cd I:\codex\本地RAG\rag-fusion-platform_handoff_20260618_201015
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\run-poc-text-rag.ps1
```

## Output Summary

```json
{
  "passed": true,
  "runId": "20260618_162331",
  "document": "poc/rag-fusion-poc-script-20260618-162342.txt",
  "taskId": "insert_20260618_162343_e13a3a46",
  "finalStatus": "processed",
  "citationCount": 1,
  "queryStatus": "success"
}
```

## Configuration Notes

- LightRAG uses OpenAI-compatible mode for both providers.
- LLM endpoint: DeepSeek.
- Embedding endpoint: DashScope compatible mode.
- `EMBEDDING_MODEL=text-embedding-v4`
- `EMBEDDING_DIM=1024`
- `EMBEDDING_BATCH_NUM=1`

## Query Behavior

The product API query endpoint now combines:

- LightRAG `/query` for generated answers.
- LightRAG `/query/data` for citations and structured retrieval data.

The response includes `answer`, `citations`, and `raw`.
