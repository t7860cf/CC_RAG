# 阶段一：入库链路事实源切换记录

日期：2026-07-01

## 阶段目标

本阶段目标是把正式入库链路从“产品层预览 chunk”切回上游事实源：

1. 上传和解析预览可以继续用于人工验收。
2. 正式入库不能再把产品层 `traceable_chunks` / preview chunk 当成最终索引数据。
3. RAG-Anything/MinerU 解析得到的 `content_list` 要预置成 LightRAG 可识别的 raw bundle。
4. 确认入库时仍然提交原始文件给 LightRAG，由 LightRAG 自己完成 sidecar/pipeline、chunk、索引。
5. 知识库管理和检索看到的 chunk 必须来自 LightRAG 最终索引结果，而不是入库前预览结果。

## 修改前链路

修改前的核心链路如下：

```text
上传 PDF
  -> 产品层保存原文件
  -> 生成文件画像/解析预览时调用 RAG-Anything/MinerU
  -> 产品层基于 content_list 生成 preview source_blocks / traceable_chunks
  -> 确认入库
  -> 产品层上传原 PDF 给 LightRAG
  -> LightRAG 按自己的 parser 处理
```

这个链路的问题是：产品层已经有一份解析预览数据，但正式入库时 LightRAG 不一定使用同一份解析产物。后续知识库 chunk、检索命中和预览 chunk 可能不是同一事实源，导致排查困难。

## 本阶段最终链路

本阶段调整后的目标链路如下：

```text
上传 PDF
  -> 产品层保存原文件
  -> 生成文件画像/解析预览时调用 RAG-Anything/MinerU
  -> 产品层把 content_list 预置为 LightRAG MinerU raw bundle
  -> 确认入库时上传原 PDF 给 LightRAG，并传递 parser=mineru
  -> LightRAG 通过文件名 hint 进入 mineru parser
  -> LightRAG 命中预置 raw bundle，跳过自己的 MinerU local task
  -> LightRAG 根据 raw bundle 构建 sidecar / full_docs / chunks / index
  -> 产品层只展示 LightRAG 最终 chunk
```

## 根因记录

### 问题 1：LightRAG 仍然走 legacy parser

现象：

- 产品层已经生成了 RAG-Anything/MinerU `content_list`。
- 产品层也预置了 `.mineru_raw` 目录。
- 但 LightRAG 日志显示：

```text
[File Extraction]Deferred phase1-small.pdf to legacy parser
```

根因：

- 确认入库时上传给 LightRAG 的文件名还是 `phase1-small.pdf`。
- LightRAG 上游 parser routing 依赖文件名 hint 判断 parser。
- 没有 hint 时，LightRAG 默认进入 legacy parser。
- 因此即使旁边有 `.mineru_raw` bundle，LightRAG 也不会进入 mineru parser，更不会读取该 bundle。

修复：

- 在产品层 LightRAG client 上传文件时增加 parser hint 文件名。
- `parser=mineru` 时上传文件名变成：

```text
phase1-small.[mineru].pdf
```

- quick 模式组合 skip KG hint：

```text
demo.[mineru-!R].pdf
```

涉及文件：

- `apps/api/rag_fusion_api/lightrag_client.py`
  - 新增 `_lightrag_upload_filename(...)`
  - 新增 `_parser_hint_engine(...)`
  - `upload_file(...)` 增加 `parser` 参数
- `apps/api/rag_fusion_api/main.py`
  - `confirm-index` 从 recommendation 中读取 parser
  - 调用 `client.upload_file(..., parser=parser)`
  - usage raw_json 中记录 parser 便于后续审计

### 问题 2：LightRAG 进入 mineru parser 后仍然没有使用预置 raw bundle

修复问题 1 后，新的日志变成：

```text
[File Extraction]Deferred phase1-small.[mineru].pdf to mineru parser
Parsing (mineru): doc-...
MinerU local task submission for 'phase1-small.pdf' failed: HTTP 502 empty response body
```

这说明 parser hint 已经生效，但 LightRAG 没有命中预置 raw bundle，而是又去启动自己的 MinerU local task。

根因：

- LightRAG workspace 启动时带有 `--workspace <workspace>`。
- LightRAG 的 `DocumentManager` 会把基础 `INPUT_DIR` 再追加一层 workspace：

```text
base input dir: <runtime>/lightrag-workspaces/<workspace>/inputs
actual input dir: <runtime>/lightrag-workspaces/<workspace>/inputs/<workspace>
```

- 产品层原来把 raw bundle 放在：

```text
<runtime>/lightrag-workspaces/<workspace>/inputs/__parsed__/phase1-small.pdf.mineru_raw
```

- LightRAG 实际查找的位置是：

```text
<runtime>/lightrag-workspaces/<workspace>/inputs/<workspace>/__parsed__/phase1-small.pdf.mineru_raw
```

- 目录少了一层 workspace，导致 LightRAG cache miss，然后调用自己的 MinerU local task。

修复：

- `stage_mineru_raw_bundle_for_lightrag(...)` 的 `input_dir` 改为 workspace-specific input dir：

```text
Path(settings.lightrag_workspace_runtime_root)
  / workspace
  / "inputs"
  / workspace
```

涉及文件：

- `apps/api/rag_fusion_api/lightrag_mineru_stage.py`
  - 新增/维护 `stage_mineru_raw_bundle_for_lightrag(...)`
  - 使用 LightRAG 上游工具计算 canonical filename、parsed_dir、raw_dir、manifest
  - raw bundle 写入 LightRAG 实际读取目录

### 问题 3：正式 chunk 展示不能回退到 preview chunk

现象：

- 入库前的解析预览会生成 source blocks 和 preview chunks。
- 如果知识库管理接口 fallback 到这些 preview chunks，用户会误以为已经看到最终 LightRAG 索引 chunk。

修复原则：

- 入库前 `/chunks` 应返回空，不能返回预览 chunk。
- 入库后 `/chunks` 只返回 LightRAG 最终 chunk。
- 如果 LightRAG 未完成或失败，知识库管理应显示未入库/入库中/失败状态，而不是拿 preview chunk 顶替。

涉及文件：

- `apps/api/rag_fusion_api/main.py`
  - 文档 chunks 查询优先读取 `_lightrag_final_chunks_for_document(...)`
  - 不再把 preview traceable chunks 当成最终索引结果
- `tests/test_document_visual_acceptance_api.py`
  - 增加/调整断言：只有 preview traceable chunks 时，chunk 质量摘要为 0，chunks 列表为空

## 关键实现点

### 1. LightRAG 上传文件名 hint

文件：`apps/api/rag_fusion_api/lightrag_client.py`

规则：

| 场景 | 上传文件名 |
| --- | --- |
| full + mineru | `demo.[mineru].pdf` |
| quick + mineru | `demo.[mineru-!R].pdf` |
| quick + 默认 parser | `demo.[-!R].pdf` |
| full + legacy/plain-text | `demo.pdf` |

注意：

- `parser` 只允许 `[a-z0-9-]`，其他非法值会被忽略。
- `legacy`、`plain text`、`plain-text` 不添加 parser hint。
- LightRAG 会 canonicalize `demo.[mineru].pdf` 为 `demo.pdf`，所以 raw bundle 目录仍然是 `demo.pdf.mineru_raw`。

### 2. Raw bundle 预置

文件：`apps/api/rag_fusion_api/lightrag_mineru_stage.py`

输入：

- `settings`
- `backend`
- `source_file`
- `document_name`
- `content_list`
- `source_output_dir`

输出：

```json
{
  "status": "staged",
  "filename": "phase1-small.[mineru].pdf",
  "raw_dir": ".../inputs/<workspace>/__parsed__/phase1-small.pdf.mineru_raw",
  "parsed_dir": ".../inputs/<workspace>/__parsed__/phase1-small.pdf.parsed",
  "content_list_count": 2
}
```

写入文件：

```text
content_list.json
_manifest.json
```

manifest 关键字段：

- `engine = mineru`
- `source_content_hash`
- `source_size_bytes`
- `source_filename_at_parse`
- `options_signature`
- `critical_file.path = content_list.json`

### 3. 画像/预览缓存与 LightRAG bundle 的关系

`profile/generate` 仍然会调用 RAG-Anything/MinerU，用于：

- 生成上传前/上游画像字段。
- 生成解析预览。
- 生成 LightRAG 可复用的 raw bundle。

但注意：

- preview chunk 只是人工验收视图。
- raw bundle 是给 LightRAG 正式入库复用的事实源。
- 最终知识库 chunk 只能来自 LightRAG 入库后的结果。

## 验证记录

### 单元/回归测试

执行命令：

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_lightrag_client_mapping tests.test_lightrag_workspace_manager tests.test_single_document_ingestion_api tests.test_document_visual_acceptance_api
```

结果：

```text
Ran 77 tests in 8.968s
OK
```

关键覆盖点：

- `upload_file(..., parser="mineru")` 会添加 `.[mineru]` 文件名 hint。
- quick 模式会组合 `.[mineru-!R]`。
- `profile/generate` 会把 `.mineru_raw` 写入 workspace-specific input dir。
- 旧目录 `inputs/__parsed__` 不再作为 raw bundle 目标目录。
- `confirm-index` 上传原文件给 LightRAG，不再提交产品层 preview chunks。
- 入库前只有 preview traceable chunks 时，知识库 chunk 查询不返回它们。

### 真实 API 端到端验证

验证文件：

```text
runtime/e2e/phase1-small.pdf
```

验证步骤：

1. 上传文件。
2. 调用 `profile/generate`。
3. 检查 `.mineru_raw` 是否写入正确目录。
4. 入库前调用 `/chunks`，确认 count 为 0。
5. 调用 `parse-preview`，确认预览仍可生成。
6. 调用 `confirm-index`。
7. 轮询文档状态和 `/chunks`。
8. 检查 LightRAG `kv_store_doc_status.json` 和 `lightrag.log`。

验证结果：

```json
{
  "stagedRawBundleCount": 1,
  "preIndexChunkCount": 0,
  "previewStatus": "preview_ready",
  "previewChunkCount": 1,
  "finalDocStatus": "succeeded",
  "postIndexChunkCount": 1
}
```

LightRAG 状态关键字段：

```json
{
  "parse_engine": "mineru",
  "status": "processed",
  "file_path": "phase1-small.pdf",
  "parse_stage_skipped": true,
  "source_file": "phase1-small.[mineru].pdf"
}
```

LightRAG 日志关键证据：

```text
[mineru] raw cache hit doc_id=doc-31ae837ca60063b1aef43a760aa0996e
```

未出现：

```text
legacy parser
MinerU local task submission failed
```

最终 chunk API 返回：

```json
{
  "id": "doc-31ae837ca60063b1aef43a760aa0996e-chunk-000",
  "source_type": "lightrag_final",
  "file_path": "phase1-small.pdf",
  "full_doc_id": "doc-31ae837ca60063b1aef43a760aa0996e"
}
```

## 后续排查清单

如果后续再次出现“入库成功但知识库看不到 chunk”或“解析预览和最终检索不一致”，按以下顺序排查：

1. 看产品层 usage/task 记录：
   - `confirm_index` 是否调用了 LightRAG upload。
   - raw_json 里 `index_source` 是否为 `lightrag_file_pipeline`。
   - raw_json 里 `parser` 是否为 `mineru`。
2. 看 LightRAG 上传文件名：
   - 应该是 `xxx.[mineru].pdf` 或 `xxx.[mineru-!R].pdf`。
   - 如果是普通 `xxx.pdf`，说明 parser hint 没传。
3. 看 raw bundle 目录：
   - 正确位置：

```text
lightrag-workspaces/<workspace>/inputs/<workspace>/__parsed__/<canonical>.pdf.mineru_raw
```

   - 错误位置：

```text
lightrag-workspaces/<workspace>/inputs/__parsed__/<canonical>.pdf.mineru_raw
```

4. 看 raw bundle 文件：
   - 必须有 `content_list.json`。
   - 必须有 `_manifest.json`。
   - manifest 中 `engine` 必须是 `mineru`。
   - manifest 中 size/hash 必须和源文件匹配。
5. 看 LightRAG 日志：
   - 正常应出现 `raw cache hit`。
   - 如果出现 `legacy parser`，说明 parser hint 失败。
   - 如果出现 `MinerU local task submission`，说明 raw bundle cache miss。
6. 看 LightRAG doc status：
   - `metadata.parse_engine` 应为 `mineru`。
   - `metadata.parse_stage_skipped` 应为 `true`。
   - `status` 应为 `processed`。
7. 看产品 `/chunks`：
   - 入库前应为 `[]` 或 count 0。
   - 入库后应返回 `source_type = lightrag_final`。
   - 如果返回 preview/source block 类型，说明产品层又回退到了预览数据。

## 已知边界

本阶段没有解决以下问题：

1. RAG-Anything/MinerU 对复杂简历版面可能仍存在排序问题。
2. 大文档入库耗时仍取决于 LightRAG 后续索引、实体关系抽取和 embedding。
3. 检索答案质量、引用策略、query rewrite、rerank 属于后续检索阶段，不在本阶段收口。
4. 前端页面没有在本阶段做视觉改动；本阶段验收以 API、LightRAG 日志和最终 chunk 数据为准。

## 临时验证运行目录

本阶段真实 API 验证使用过的临时运行目录：

```text
runtime/phase1_fact_source_e2e_20260701_213333
runtime/phase1_fact_source_e2e_20260701_220012
```

第一轮验证用于定位问题：

- parser hint 生效。
- raw bundle 目录错误。
- LightRAG 进入 mineru parser 后 cache miss。

第二轮验证用于确认修复：

- raw bundle 目录正确。
- LightRAG raw cache hit。
- 最终 chunk 来自 LightRAG。

## 本阶段结论

阶段一“入库链路事实源切换”已完成后端/API 层闭环：

1. 产品层不再把 preview chunk 当作正式入库事实源。
2. RAG-Anything/MinerU `content_list` 已能预置为 LightRAG 可消费的 raw bundle。
3. LightRAG 正式入库时通过 parser hint 进入 mineru parser。
4. LightRAG 能命中 raw bundle 并跳过自己的 MinerU local task。
5. 知识库最终 chunk 来自 LightRAG，接口返回 `source_type = lightrag_final`。

## 2026-07-02 阶段一剩余问题收口

本次收口只处理入库事实源和状态口径，不处理检索答案策略、rerank、引用排序和最终 chunk 算法调优。

### 已修正

1. `documents.chunk_count` 只表示正式入库后的 LightRAG final chunk 数。
2. 解析预览产生的 traceable/source preview chunk 不再写入 `documents.chunk_count`。
3. 知识库管理页文案统一为“最终 chunk”，避免用户把解析预览候选块理解为最终索引块。
4. `confirm_index` 提交 LightRAG 后记录 `index_event` 流程事件，事件通过 `/v1/model-usage/events?operation=index_event` 可查。
5. LightRAG track status 轮询时，如果返回完成，产品层同步 document status 为 `indexed`，并同步 final chunk count。
6. LightRAG track status 轮询时，如果返回失败，产品层同步 document status 为 `failed`，并记录失败原因。
7. process event 保留在事件明细中，但不计入模型调用汇总，避免把流程事件伪装成 LLM/token 消耗。

### 当前口径

- 解析预览页右栏：展示“解析候选块预览”，只用于入库前人工验收。
- 知识库管理页：展示“最终 chunk”，数据来自 LightRAG final chunks 或 LightRAG track status。
- 文档详情中的 chunk 数：表示最终索引 chunk 数，不再表示解析预览块数。
- 用量/事件页：`index_event` 是流程事件，不是模型调用。

### 已验证

后端相关回归：

```text
.venv\Scripts\python.exe -m unittest tests.test_product_store tests.test_single_document_ingestion_api tests.test_document_visual_acceptance_api tests.test_product_api_persistence
Ran 127 tests in 16.968s
OK
```

前端定向静态测试：

```text
.venv\Scripts\python.exe -m unittest tests.test_web_product_workbench.WebProductWorkbenchTest.test_knowledge_base_detail_uses_final_chunk_endpoint_not_parse_preview_payload tests.test_web_document_detail.WebDocumentDetailTest.test_knowledge_base_detail_opens_chunk_compare_modal tests.test_web_product_workbench.WebProductWorkbenchTest.test_knowledge_base_detail_opens_chunk_compare_modal tests.test_web_single_document_ingestion.WebSingleDocumentIngestionTest.test_chunk_panel_shows_user_facing_chunk_acceptance_metadata_only tests.test_web_single_document_ingestion.WebSingleDocumentIngestionTest.test_frontend_copy_is_utf8_chinese_without_replacement_characters
Ran 5 tests
OK
```

Web 单测入口：

```text
npm test -- --run src/api/usage.test.ts src/app/routes.test.ts src/pages/productCopy.test.tsx
Test Files 3 passed
Tests 8 passed
```

### 未纳入本次收口

1. LightRAG final chunk 边界质量仍是后续阶段问题。
2. RAG-Anything/MinerU 解析候选块与 LightRAG final chunk 不是一一对应，后续需要继续确认上游正式能力和 adapter 策略。
3. 检索答案、query rewrite、rerank、引用证据绑定属于后续检索阶段，不在本次入库口径收口内。
4. 现有部分旧前端静态测试仍在检查历史检索页字段，例如 `citationMeta`、`value="naive"`，这属于检索阶段测试口径更新问题，不作为本次入库口径完成条件。
