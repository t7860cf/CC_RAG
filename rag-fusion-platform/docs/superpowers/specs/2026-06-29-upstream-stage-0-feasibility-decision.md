# 阶段 0 上游可行性确认结论

日期：2026-06-29

## 1. 阶段目标

本阶段目标是确认 RAG Fusion 后续主链路应如何使用 RAG-Anything/MinerU 和 LightRAG，尤其确认以下问题：

- RAG-Anything 是否能作为解析、画像、按页文本和 provenance 来源。
- LightRAG 是否能作为最终 chunk、索引、检索、来源证据事实源。
- 是否存在“只生成最终 chunk，不正式入库”的 staging 能力。
- 是否可以导入产品层预切 chunk 并保持 LightRAG provenance。
- 短期路线和目标路线分别应怎么走。

本阶段只做只读研究和决策，不改业务代码。

## 2. 子智能体复核结果

本阶段复用了两个既有上游研究子智能体：

- RAG-Anything 上游研究子智能体。
- LightRAG 上游研究子智能体。

两个子智能体结论一致：

- RAG-Anything/MinerU 适合做解析、content_list、按页信息、图片/表格/公式结构、解析预览和轻量画像。
- RAG-Anything `parse_document()` 不生成最终检索 chunk。
- RAG-Anything `insert_content_list()` 适合“先解析预览、再确认入库”的上游入口，但纯文本最终 chunk 仍由 LightRAG 生成。
- LightRAG 适合作为最终 chunk、embedding、图谱、检索、references 和 provenance 的事实源。
- LightRAG 没有现成的产品级 staging 索引空间。
- LightRAG chunker 可以被独立调用，但独立调用结果不是最终索引事实源。
- 不推荐导入产品层预切 chunk 作为 LightRAG 最终 chunk。

## 3. RAG-Anything 可行性结论

### 3.1 `parse_document()`

位置：

- `I:\codex\本地RAG\upstream\RAG-Anything\raganything\processor.py:388`

结论：

- 返回 `(content_list, doc_id)`。
- 只负责解析，不写入 LightRAG。
- 不生成最终检索 chunk。
- 适合上传后解析预览、缓存 staging 解析产物、生成轻量文件画像。

适合产品用途：

- 文件画像。
- 解析预览。
- 按页文本视图。
- 图片/表格/公式来源展示。
- 解析结果人工确认。

不适合产品用途：

- 不能把 `content_list` item 当成最终检索 chunk。
- 不能把产品层基于 `content_list` 生成的 chunk 包装成 LightRAG final chunk。

### 3.2 `process_document_complete()`

位置：

- `I:\codex\本地RAG\upstream\RAG-Anything\raganything\processor.py:1660`

实际链路：

```text
parse_document
  -> separate_content
  -> insert_text_content
  -> lightrag.ainsert
  -> multimodal processors
```

结论：

- 这是 RAG-Anything 的完整处理入口。
- 纯文本内容最终交给 LightRAG `ainsert()`。
- 多模态内容走 RAG-Anything 的图片、表格、公式 processors。
- 最终文本 chunk 仍由 LightRAG 生成。

适合产品用途：

- 不需要人工确认时，直接解析并入库。

不适合产品用途：

- 不适合作为“入库前最终 chunk 预览”入口。
- 因为它会直接进入处理/入库流程。

### 3.3 `insert_content_list()`

位置：

- `I:\codex\本地RAG\upstream\RAG-Anything\raganything\processor.py:2104`

实际链路：

```text
已有 content_list
  -> separate_content
  -> text_content 交给 LightRAG ainsert
  -> multimodal_items 交给 RAG-Anything processors
```

结论：

- 这是“先解析预览，用户确认后再入库”的 RAG-Anything 侧推荐入口。
- 允许复用已经缓存的 `content_list`，避免重复解析。
- item 按列表顺序处理。
- `page_idx` 是 0-based。
- 图片路径要求绝对路径。
- 但最终文本 chunk 仍由 LightRAG 生成。

适合产品用途：

- 上传后先调用 `parse_document()`。
- 缓存 `content_list`、markdown、图片等 artifacts。
- 用户确认解析质量后，调用 `insert_content_list()` 入库。

限制：

- 入库前看到的仍是解析产物，不是 LightRAG final chunks。
- 如果要入库前预览最终 chunk，还需要 LightRAG chunker/staging 方案。

### 3.4 文件画像能力

结论：

- RAG-Anything 没有成熟的 `profile_file` 这类独立画像 API。
- 可用的是 `content_list` 和 MinerU artifacts 中的字段。

可统计字段：

- 页数。
- 文本块数量。
- 标题块数量。
- 图片块数量。
- 表格块数量。
- 公式块数量。
- `page_idx`。
- `bbox`，如果上游输出。
- `text_level`。
- 图片路径、caption、footnote。
- 表格 body、caption、footnote。

产品决策：

- 可以做“基于上游解析字段的轻量画像”。
- 不能宣称这是 RAG-Anything 提供的成熟文件画像能力。
- 每个画像字段应标注来源。

## 4. LightRAG 可行性结论

### 4.1 `/documents/upload`

位置：

- `I:\codex\本地RAG\upstream\LightRAG\lightrag\api\routers\document_routes.py:2515`
- `I:\codex\本地RAG\upstream\LightRAG\lightrag\api\routers\document_routes.py:1581`

结论：

- 接收原始文件。
- 保存文件。
- 入队为 `docs_format="pending_parse"`。
- 不在路由内完成 chunk。
- 后续 pipeline worker 执行 parse/chunk/index。

适合产品用途：

- 短期正式入库主路线。
- LightRAG 生成最终 chunk、embedding、图谱和 references。

限制：

- 上传即进入 LightRAG 入库链路。
- 不天然支持“先生成最终 chunk 给用户确认，再正式入库”。

### 4.2 `/documents/texts`

位置：

- `I:\codex\本地RAG\upstream\LightRAG\lightrag\api\routers\document_routes.py:2866`
- `I:\codex\本地RAG\upstream\LightRAG\lightrag\api\routers\document_routes.py:1895`

结论：

- 接收多条纯文本。
- 不走文件 parser。
- 每条 text 是一条文档输入，不是“一个文档的多个 chunk”。
- 可传 `file_sources` 和 chunking 参数。

产品决策：

- 不应把产品层 preview chunks 作为多条 texts 提交给 `/documents/texts`。
- 这样会把一个原始文档拆成多个 LightRAG 文档，并破坏 doc_id、file_path、provenance 一致性。
- 如短期必须用 `/documents/texts`，只能“一份原始文件对应一条合并文本”，并接受 provenance 较弱。

### 4.3 `apipeline_enqueue_documents()`

位置：

- `I:\codex\本地RAG\upstream\LightRAG\lightrag\pipeline.py:231`

结论：

- 只负责规范化输入、生成/去重 doc_id、写 `full_docs` 和 `doc_status=PENDING`。
- 不做 chunk。
- 不做 embedding。
- 不做图谱抽取。
- 可理解为入队阶段，不是最终 chunk staging。

产品意义：

- 可以代表“待处理”状态。
- 不能代表“最终 chunk 已生成但未入库”。

### 4.4 `apipeline_process_enqueue_documents()` 与 `process_single_document()`

位置：

- `I:\codex\本地RAG\upstream\LightRAG\lightrag\pipeline.py:909`
- `I:\codex\本地RAG\upstream\LightRAG\lightrag\pipeline.py:1980`

实际链路：

```text
读取 PENDING/PARSING/ANALYZING/PROCESSING 队列
  -> parse
  -> analyze
  -> chunk
  -> sidecar backfill
  -> build_chunks_dict_from_chunking_result
  -> chunks_vdb.upsert
  -> text_chunks.upsert
  -> doc_status.chunks_list/chunks_count
  -> KG extraction
```

结论：

- 这是 LightRAG 最终 chunk 和索引事实源。
- chunk id、`full_doc_id`、`file_path`、`text_chunks`、`chunks_vdb`、`doc_status.chunks_list` 都在这里形成。
- 来源核验应以这里的最终产物为准。

### 4.5 chunker 独立调用

位置：

- `I:\codex\本地RAG\upstream\LightRAG\lightrag\chunker\__init__.py`
- `I:\codex\本地RAG\upstream\LightRAG\lightrag\chunker\paragraph_semantic.py`
- `I:\codex\本地RAG\upstream\LightRAG\lightrag\chunker\token_size.py`

结论：

- F/R/V/P chunker 本身可以独立调用。
- 但独立调用只能得到候选 chunk 结果。
- 最终 chunk 事实源还需要 pipeline 完成：
  - chunk id 规范化。
  - `full_doc_id/file_path` 注入。
  - sidecar backfill。
  - 写入 `text_chunks/chunks_vdb/doc_status`。

产品决策：

- 可以研究独立调用 chunker 作为目标路线的 staging 技术基础。
- 不能把独立调用结果直接当成 LightRAG 最终索引事实。

### 4.6 sidecar / provenance

位置：

- `I:\codex\本地RAG\upstream\LightRAG\lightrag\sidecar\writer.py:60`
- `I:\codex\本地RAG\upstream\LightRAG\lightrag\sidecar\backfill.py:187`
- `I:\codex\本地RAG\upstream\LightRAG\lightrag\parser\external\mineru\ir_builder.py:77`

结论：

- LightRAG 有 sidecar 体系。
- sidecar 包含 `*.blocks.jsonl`、`*.tables.json`、`*.drawings.json`、`*.equations.json`、assets。
- P chunker 可直接读取 `.blocks.jsonl`。
- F/R/V chunk 可以通过 backfill 把 chunk 映射回 sidecar block。

产品意义：

- 入库后来源核验应使用 LightRAG final chunk 的 sidecar/provenance。
- 原文高亮可以基于 final chunk -> sidecar refs -> blocks.jsonl 实现。

限制：

- 需要保证 RAG-Anything/MinerU 解析产物能稳定转换成 LightRAG sidecar/IR。
- 这个转换是目标路线的核心工作。

### 4.7 导入预切 chunk

位置：

- `I:\codex\本地RAG\upstream\LightRAG\lightrag\lightrag.py:1512`

结论：

- SDK 有 `ainsert_custom_chunks()`，但已标记 deprecated。
- 该方法旁路主 pipeline。
- chunk id 基于 chunk 文本 hash。
- 不走正常 `doc_status.chunks_list`、parser provenance、sidecar 主链路。

产品决策：

- 不采用 `ainsert_custom_chunks()` 作为产品入库方案。
- 不支持把产品层预切 chunk 导入 LightRAG 并声明为最终 chunk。

## 5. 阶段 0 决策

### 5.1 短期路线

短期目标是先让事实源不再混乱。

采用路线：

```text
上传文件
  -> RAG-Anything/MinerU parse_document 做解析预览和文件画像
  -> 产品层展示按页解析文本、结构化解析产物
  -> 不把产品层 preview chunk 叫作最终 chunk
  -> 用户确认解析质量
  -> 调用 LightRAG 文件 pipeline 或 RAG-Anything insert_content_list 入库
  -> LightRAG pipeline 生成最终 chunks
  -> 知识库详情展示 LightRAG final chunks
  -> 检索问答使用 LightRAG query/query data/references
```

短期产品规则：

- 入库前允许用户确认解析质量。
- 入库前不承诺看到最终 chunk，除非后续完成 staging 技术验证。
- 入库完成后展示 LightRAG 最终 chunk。
- 当前产品层 preview chunks 必须降级为“解析产物/临时展示项”。

短期禁止：

- 禁止把产品层 preview chunks 作为多条 `/documents/texts` 提交给 LightRAG。
- 禁止把 `content_list` item 叫作最终检索 chunk。
- 禁止写简历专项 chunk 规则。
- 禁止本地改写答案或伪造引用证据。

### 5.2 目标路线

目标路线是实现入库前最终候选 chunk 预览。

采用方向：

```text
RAG-Anything/MinerU 解析
  -> content_list / markdown / assets / page_idx / bbox
  -> 转换为 LightRAG IRDoc / sidecar
  -> LightRAG P/F/R/V chunker 生成候选 chunks
  -> 产品层 staging 展示
  -> 用户确认
  -> LightRAG pipeline 复用同一 sidecar/chunk 参数正式索引
  -> final chunks / text_chunks / chunks_vdb / doc_status
```

关键工作：

- 建立 `content_list -> LightRAG IRDoc/sidecar` 适配。
- 研究 LightRAG chunker 独立调用结果与 pipeline final chunk 的一致性。
- 设计 staging document/chunk 数据结构。
- 确认用户确认后如何复用同一 sidecar 和 chunk 参数。

当前判断：

- 目标路线可行，但不是简单配置项。
- 需要专门阶段实现。
- 不能在没有验证的情况下直接承诺“入库前看到的就是最终 chunk”。

### 5.3 不采用路线

以下路线明确不采用：

1. 产品层自己切最终 chunk。
2. 产品层 preview chunks 走 `/documents/texts` 多文本提交。
3. `ainsert_custom_chunks()` 作为正式产品入库链路。
4. 根据单个简历样例写时间段/header 专项修复。
5. 检索页本地 fallback 生成答案替代 LightRAG 结果。

## 6. 下一阶段建议

阶段 1 应先做“事实源短期收口”：

- 页面文案和 API 字段上，不再把产品层 preview chunks 称为最终 chunk。
- 解析预览显示上游解析产物。
- 确认入库后，以 LightRAG final chunks 为知识库详情和检索来源事实。
- 检索证据使用 LightRAG references/query data。

阶段 2 再做“上游文件画像与解析预览”：

- 上传前只展示基础检测。
- 画像字段来自 RAG-Anything/MinerU 输出。
- 原文阅读视图按页还原，不展示 block 调试字段。

阶段 3 再做“最终 chunk 来源收口”：

- 研究并实现 RAG-Anything/MinerU 到 LightRAG sidecar/chunker 的目标路线。
- 如果目标路线短期复杂，则先采用 LightRAG 入库后展示 final chunks 的短期路线。

## 7. 本阶段完成状态

阶段 0 已完成。

完成项：

- 已复用两个既有上游研究子智能体。
- 已确认 RAG-Anything/MinerU 适合解析、画像、解析预览。
- 已确认 RAG-Anything 不生成最终检索 chunk。
- 已确认 LightRAG 是最终 chunk、索引、检索、来源证据事实源。
- 已确认 LightRAG 没有成熟产品级 staging 索引。
- 已确认产品层预切 chunk 不应导入 LightRAG 作为最终 chunk。
- 已定出短期路线和目标路线。
