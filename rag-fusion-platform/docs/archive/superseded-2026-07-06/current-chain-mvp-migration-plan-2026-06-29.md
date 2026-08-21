# 当前链路到 MVP 目标链路改造清单

日期：2026-06-29

本文只描述从当前实现改到 MVP 最终目标链路需要修改的内容，不再列短期过渡链路。

## 1. 当前链路的核心问题

当前产品已经能完成“上传、解析预览、确认入库、检索问答、来源展示”的表面流程，但底层链路还不是 MVP 目标链路。

当前实际链路是：

```text
上传文件
  -> 产品层保存文件、轻量检测
  -> 产品层调用 RAG-Anything / MinerU 解析
  -> 产品层 normalize content_list
  -> 产品层生成 source_blocks / traceable_chunks / document_assets
  -> 前端展示原文与 chunk 预览
  -> 用户确认入库
  -> 产品层把 traceable_chunks 文本列表提交给 LightRAG /documents/texts
  -> LightRAG 对这些文本做索引、图谱、检索
  -> 产品层用 LightRAG references 反查产品层 traceable_chunks
  -> 前端展示答案、引用证据、来源核验
```

这条链路最大的问题是：**产品层预览 chunk 被当成正式入库 chunk 使用**。

因此目前的 chunk 主权在产品层，不在 LightRAG sidecar / pipeline。这会导致：

- 解析预览 chunk 和 LightRAG 最终索引 chunk 概念混淆。
- LightRAG 只能看到产品层切好的文本，无法完整理解 page、bbox、block、asset、table、drawing、equation。
- 图片 `<drawing ...>` 作为普通文本混入 chunk。
- 表格没有作为结构化 asset 进入检索与来源核验。
- 来源核验依赖产品层后包装，容易出现 mapping missing 或上下文无意义。
- Rerank、`chunk_top_k`、`mix`、`hl_keywords/ll_keywords` 等 LightRAG 上游检索能力没有完整启用。
- 每次检索质量问题容易诱导产品层继续打补丁，而不是回到上游 pipeline。

## 2. MVP 最终目标链路

MVP 最终目标链路是：

```text
上传文件
  -> 产品层保存原始文件、hash、重复检测
  -> 产品层展示上传前轻量检测
  -> RAG-Anything / MinerU 解析
  -> 产出 content_list / markdown / assets / page_idx / bbox / block type
  -> 产品层基于上游解析结果生成文件画像和解析预览
  -> 用户确认解析结果
  -> content_list 转 LightRAG sidecar
  -> LightRAG pipeline 正式入库
  -> LightRAG 生成最终 chunks / vector / graph / doc_status / references
  -> 检索前产品层做意图识别和查询参数规划
  -> LightRAG /query 或 /query/data 执行检索
  -> LightRAG 原生 rerank 重排候选
  -> LightRAG 生成答案和 references
  -> 产品层基于 reference -> chunk -> sidecar block -> page/bbox/asset 做来源核验展示
```

职责边界：

- RAG-Anything / MinerU：复杂文档解析、多模态结构提取、content_list、图片/表格/公式资产。
- LightRAG sidecar / pipeline：正式 chunk、索引、图谱、检索、rerank、doc_status、references。
- 产品层：流程编排、知识库/文档状态、用户界面、文件画像展示、解析预览展示、查询意图改写、来源核验展示、用量审计。

产品层不再负责最终 chunk 生成。

## 3. 需要修改的功能点

### 3.1 文档入库：停止把 traceable_chunks 当最终入库 chunk

当前问题：

- 确认入库时，产品层把 `traceable_chunks` 文本提交给 LightRAG `/documents/texts`。
- LightRAG 正式索引的数据来源变成产品层预览 chunk。
- 这导致最终检索效果受产品层 chunk 规则影响。

目标修改：

- `traceable_chunks` 只用于解析预览和人工验收。
- 确认入库时不再提交产品层 chunk 文本列表。
- 改为提交原始文件或 LightRAG sidecar，让 LightRAG pipeline 生成最终 chunk。

涉及模块：

- `apps/api/rag_fusion_api/main.py`
- `apps/api/rag_fusion_api/lightrag_client.py`
- `apps/api/rag_fusion_api/raganything_client.py`
- `apps/api/rag_fusion_api/ingestion.py`
- 可能新增或调整 sidecar adapter 模块。

验收标准：

- 知识库管理页显示的 chunk 来自 LightRAG 正式索引结果。
- 文档入库页右栏明确标注为解析预览块或候选块，不再表示最终索引 chunk。
- 确认入库后，最终 chunk 数量和内容以 LightRAG pipeline 为准。

### 3.2 Sidecar：建立 RAG-Anything content_list 到 LightRAG sidecar 的正式适配

当前问题：

- 产品层已经能从 content_list 生成预览结构，但不是 LightRAG 正式 sidecar pipeline。
- page、bbox、block type、asset、table、drawing、equation 没有作为 LightRAG sidecar 事实源正式入库。

目标修改：

- 将 RAG-Anything / MinerU `content_list` 转为 LightRAG sidecar 格式。
- sidecar 必须保留：
  - block id
  - content
  - heading / parent headings
  - page_idx
  - bbox / positions
  - table asset
  - drawing / image asset
  - equation asset
  - content_list self_ref
- 正式入库使用 sidecar pipeline。

验收标准：

- source reference 能从 LightRAG chunk 回查到 sidecar block。
- sidecar block 能回查到 page / bbox / asset。
- 图片和表格不再以 `<drawing>` 或 HTML table 源码作为普通文本展示。

### 3.3 解析预览：降级为解析质量验收，不再冒充最终入库结果

当前问题：

- 用户看到的解析预览 chunk 容易被理解为最终入库 chunk。
- 点击解析预览后，原文和 chunk 展示与最终索引结果不是严格同源。

目标修改：

- 文档入库页中栏显示“解析文本视图”。
- 右栏显示“解析候选块 / sidecar 预览”，不写“最终 chunk”。
- 页面文案明确：解析预览用于人工确认解析质量，最终索引结果在知识库管理中查看。

验收标准：

- 用户不会把解析预览块误认为最终索引 chunk。
- 刷新页面不会恢复旧文件的解析预览，除非明确选择最近解析记录。
- 原文阅读顺序以 RAG-Anything / MinerU 解析产物为事实源；如解析产物错序，提示解析质量风险。

### 3.4 文件画像：字段来源必须清晰

当前问题：

- 上传前检测和解析后画像混在一起。
- 有些字段看起来像上游成熟画像，但实际是产品层轻量规则。

目标修改：

- 上传后只展示可低成本确认字段：
  - 文件名
  - 文件类型
  - 文件大小
  - hash / 重复状态
  - 知识库
- 解析完成后展示上游画像：
  - 页数
  - text / image / table / equation block 数量
  - 图片资产数量
  - 表格资产数量
  - 解析器
  - 解析方式
  - 解析耗时
  - 解析质量风险
- 每个字段标记来源：
  - 上传前检测
  - RAG-Anything
  - MinerU
  - LightRAG
  - 产品层补充

验收标准：

- 页面不再把产品层轻量检测包装成成熟文件画像。
- 解析前不可确认字段显示“待解析确认”。
- 解析后画像字段来自真实解析产物。

### 3.5 检索：补全 LightRAG 原生检索参数

当前问题：

- 产品查询只暴露少量参数。
- 默认 mode 不是 LightRAG WebUI 推荐的 `mix`。
- 没有完整传 `chunk_top_k`、`enable_rerank`、`hl_keywords/ll_keywords`。

目标修改：

- QueryRequest 增加：
  - `chunk_top_k`
  - `enable_rerank`
  - `hl_keywords`
  - `ll_keywords`
  - `max_entity_tokens`
  - `max_relation_tokens`
  - `max_total_tokens`
  - `include_references`
  - `include_chunk_content`
- 默认检索模式调整为 `mix`。
- 用户界面保留简洁模式，但后端要支持完整参数。

涉及模块：

- `apps/api/rag_fusion_api/models.py`
- `apps/api/rag_fusion_api/lightrag_client.py`
- `apps/api/rag_fusion_api/main.py`
- `apps/web/src` 检索问答页面。

验收标准：

- 检索请求中能看到 `mode=mix`、`chunk_top_k`、`enable_rerank=true`。
- `/query/data` 可用于诊断候选 chunk、entities、relationships、metadata。
- 用户无需看到调试字段，但系统内部要记录参数。

### 3.6 Rerank：启用 LightRAG 原生 rerank

当前问题：

- 产品层有 rerank client 和函数，但主链路没有调用。
- LightRAG 原生 rerank 没有配置启用。
- 用量表里没有 rerank 调用记录。

目标修改：

- 优先启用 LightRAG 原生 rerank。
- 配置：
  - `RERANK_BINDING`
  - `RERANK_MODEL=qwen3-rerank`
  - `RERANK_BINDING_API_KEY`
  - `RERANK_BINDING_HOST`
  - `MIN_RERANK_SCORE`
- 查询请求传 `enable_rerank=true`。
- 产品层记录 rerank 是否启用、是否成功、候选数量、耗时。

验收标准：

- 用量监控能看到 rerank 调用记录。
- 查询 debug 或内部日志能看到 rerank enabled。
- 证据排序和 `/query/data` 候选顺序能看到 rerank 后变化。

### 3.7 意图识别 / 查询改写：只生成检索参数，不替代 LightRAG 回答

当前问题：

- “最近在做什么”等问题直接原样交给 LightRAG，导致召回偏向自我评价或 AI 项目。
- 产品层曾经有简历特殊兜底逻辑，但不应继续用单问题补丁。

目标修改：

- 产品层新增轻量 query planner。
- 输入：用户问题、知识库、可选文档类型上下文。
- 输出：
  - normalized query
  - mode
  - top_k
  - chunk_top_k
  - hl_keywords
  - ll_keywords
  - enable_rerank
  - intent type
- 不直接生成答案。
- 不直接过滤事实，只增强 LightRAG 检索输入。

验收标准：

- “最近、当前、第一份、2020 年之前、某项目、某表格”等问题能生成不同查询参数。
- 最终答案仍来自 LightRAG。
- 页面不展示 query planner 调试信息，只在系统配置/用量审计中可查。

### 3.8 来源核验：改成 LightRAG chunk -> sidecar block -> 原文位置

当前问题：

- 当前来源核验依赖产品层 traceable chunk。
- 证据详情里曾出现 `source mapping missing`、`- [2]` 这种无意义内容。

目标修改：

- 来源核验链路固定为：

```text
answer reference
  -> LightRAG chunk id
  -> sidecar refs / block id
  -> blocks.jsonl position
  -> page_idx / bbox
  -> source text / table / image asset
  -> 前端高亮展示
```

- 来源核验弹窗展示三件事：
  - 答案中哪一句用了这条证据
  - 命中的 LightRAG chunk 原文
  - 该 chunk 在解析文本视图中的上下文位置，高亮显示

验收标准：

- 用户点击证据能看到对应原文上下文。
- 不显示内部调试字段。
- 引用证据和答案句子之间有可理解关系。

### 3.9 图片、表格、公式：资产化处理

当前问题：

- `<drawing>` 混入文本 chunk。
- 表格可能显示 HTML table 源码。
- 图片没有作为可查看来源资产展示。

目标修改：

- 图片：
  - `<drawing>` 只作为 sidecar asset 引用。
  - 前端展示图片来源卡片。
  - 后续 VLM/OCR 生成 caption 后作为可检索文本。
- 表格：
  - table body 转结构化表格展示。
  - table summary / caption 可参与检索。
  - 点击来源能看到表格本体。
- 公式：
  - equation latex / text / image 作为资产。
  - 可折叠展示。

验收标准：

- 普通答案和 chunk 展示不出现 `<drawing id=...>` 原始标签。
- 表格来源不显示 `<tr><td>` 源码。
- 图片/表格/公式能在来源核验中作为资产查看。

### 3.10 知识库管理：显示最终索引数据

当前问题：

- 知识库管理页可能展示产品层记录或旧状态。
- 用户难以确认最终入库 chunk 是否完成。

目标修改：

- 知识库列表展示：
  - 知识库 ID
  - 文档数
  - 最终 chunk 数
  - 图谱状态
  - 最近更新时间
- 文档详情展示：
  - 文档状态
  - LightRAG doc_status
  - 最终 chunk 数
  - 解析器
  - 入库耗时
  - chunk 详情按钮
- chunk 详情来自 LightRAG 最终索引结果。

验收标准：

- 入库完成前状态为入库中。
- 入库完成后 chunk 数与 LightRAG doc_status 一致。
- 删除知识库和清理测试数据功能可用。

### 3.11 用量审计：记录每个模型调用

当前问题：

- 用户已经发现 token 消耗异常。
- 当前记录还不能完整说明入库、检索、rerank、embedding、VLM 的调用关系。

目标修改：

- 记录：
  - LLM chat
  - embedding
  - rerank
  - VLM
  - LightRAG query
  - LightRAG indexing
- 字段：
  - provider
  - model
  - operation
  - document_id
  - knowledge_base_id
  - prompt_tokens
  - completion_tokens
  - total_tokens
  - cache_hit
  - elapsed_seconds
  - status
  - error

验收标准：

- 入库完成后仍有 LLM 调用时能定位来源。
- rerank 是否调用可见。
- 页面调用明细有固定高度，不无限向下延伸。

## 4. 不应该继续做的事

- 不继续在产品层为某一个问题写特殊检索规则。
- 不继续维护产品层最终 chunk 切分逻辑。
- 不把 `<drawing>` 和 HTML table 当普通文本修修补补。
- 不把解析预览块当知识库最终 chunk。
- 不在来源核验里展示用户看不懂的内部调试信息。

## 5. MVP 验收标准

MVP 通过标准：

1. 上传 PDF 后，上传前检测只显示基础字段。
2. 解析后文件画像来自 RAG-Anything / MinerU 解析产物。
3. 解析预览能看到按页文本、图片/表格资产和解析候选块。
4. 确认入库后，最终 chunk 由 LightRAG pipeline 产生。
5. 知识库管理页能查看最终入库文档和最终 chunk。
6. 检索默认走 LightRAG `mix`，支持 `chunk_top_k` 和 `enable_rerank`。
7. Rerank 有真实调用记录。
8. “最近在做什么”类问题经过意图识别生成检索参数，而不是产品层直接回答。
9. 引用证据能定位到 LightRAG chunk 和原文上下文。
10. 图片、表格、公式作为资产展示，不污染普通文本。
11. 用量审计能解释每次 LLM / embedding / rerank 调用。
