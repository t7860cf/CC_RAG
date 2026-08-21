# MVP 目标链路四阶段实施计划（2026-07-01 调整版）

本文取代 `docs/mvp-target-chain-phased-plan-2026-06-29.md` 中的阶段推进顺序。旧文档保留历史讨论，本文件作为后续目标模式和子智能体执行的主计划。

## 阶段顺序调整

调整后的顺序：

1. 阶段 1：入库链路事实源切换。
2. 阶段 2：来源核验与资产展示。
3. 阶段 3：LightRAG 检索能力补齐。
4. 阶段 4：产品化收口与用量审计。

调整原因：

- 检索质量依赖最终 chunk 和 provenance。最终 chunk 事实源不稳定时，先改 query、rerank、引用策略会不断被入库和来源映射问题拖回。
- 来源核验依赖入库事实源。没有稳定的 LightRAG chunk -> sidecar block -> 原文位置链路，来源核验只能继续做产品层包装。
- LightRAG 检索能力补齐应建立在稳定的入库事实源和来源映射上，否则无法判断问题到底出在召回、rerank、引用生成，还是 chunk/provenance。

## 总原则

MVP 最终目标链路：

```text
上传文件
  -> 产品层上传前检测
  -> RAG-Anything / MinerU 解析
  -> 产品层基于上游结果展示画像和解析预览
  -> content_list 转 LightRAG sidecar
  -> LightRAG pipeline 正式入库
  -> LightRAG 生成最终 chunk / vector / graph / doc_status
  -> 产品层做查询意图识别和参数规划
  -> LightRAG query / query_data / rerank
  -> 产品层做答案、来源核验、资产展示和用量审计
```

职责边界：

- RAG-Anything / MinerU：文档解析、多模态结构、content_list、assets。
- LightRAG：sidecar、正式 chunk、索引、图谱、检索、rerank、references。
- 产品层：流程编排、状态、展示、来源核验、查询意图改写、用量审计。

禁止方向：

- 不继续在产品层维护最终 chunk 切分逻辑。
- 不把解析预览 chunk 当最终入库 chunk。
- 不为单个问题写特殊检索补丁。
- 不把 `<drawing>`、HTML table、raw_json、bbox 等内部调试信息直接展示给普通用户。
- 不绕开 LightRAG 原生检索、rerank、sidecar / pipeline 自己重造完整 RAG 主链路。

## 阶段 1：入库链路事实源切换

### 阶段目标

把最终 chunk 主权从产品层 `traceable_chunks` 切回 LightRAG sidecar / pipeline。正式入库不再把产品层预览 chunk 提交给 `/documents/texts`。

### 需要完成的工作

1. 明确解析预览和最终索引边界

   - 解析预览只用于人工验收解析质量。
   - 解析预览右栏命名为“解析候选块 / sidecar 预览”。
   - 不再称为最终 chunk。

2. 建立 content_list -> LightRAG sidecar adapter

   - 输入：RAG-Anything / MinerU `content_list`。
   - 输出：
     - `blocks.jsonl`
     - tables
     - drawings / images
     - equations
     - assets
     - positions
     - manifest / self_ref

3. 正式入库改造

   - 确认入库后提交 sidecar 或原始文件给 LightRAG pipeline。
   - 停止把产品层 `traceable_chunks` 文本列表提交给 LightRAG `/documents/texts`。
   - 产品层只记录任务、状态和映射元数据。

4. 入库状态对齐

   - 对接 LightRAG pipeline status / doc_status。
   - 区分：
     - 解析完成
     - 等待确认
     - 入库中
     - 已入库
     - 入库失败

5. 知识库管理改造

   - 文档列表只展示已正式入库文档。
   - chunk 详情来自 LightRAG 最终索引结果。
   - 文档详情显示 LightRAG doc_status、最终 chunk 数、入库耗时。

### 验收标准

- 确认入库后，最终 chunk 由 LightRAG pipeline 生成。
- 知识库管理页看到的是 LightRAG 最终 chunk，不是解析预览 chunk。
- 产品层 `traceable_chunks` 不再作为正式入库输入。
- 入库状态真实，不出现按钮一直“入库处理中”但后端已完成或失败的情况。
- 重启服务后知识库和文档状态不丢。

### 不在本阶段做

- 不重写检索答案生成。
- 不做产品层最终 chunk 切分补丁。
- 不把 sidecar 适配扩展成自研 PDF 解析器。

## 阶段 2：来源核验与资产展示

### 阶段目标

把来源展示从“产品层包装引用”改成基于 LightRAG chunk 和 sidecar provenance 的可核验来源链。

### 需要完成的工作

1. 建立来源映射链

   来源链路必须固定为：

   ```text
   answer reference
     -> LightRAG chunk
     -> sidecar block
     -> page_idx / bbox / positions
     -> source text / table / image / equation asset
   ```

2. 来源核验弹窗

   弹窗展示三件事：

   - 答案中哪一句使用了该证据。
   - 命中的 LightRAG chunk 原文。
   - 该 chunk 在原始解析文本中的上下文位置，高亮显示。

3. 图片资产展示

   - `<drawing>` 不再直接显示为普通文本。
   - 图片作为 asset 卡片展示。
   - 支持查看图片、caption、OCR/VLM 描述。

4. 表格资产展示

   - 表格不显示 HTML table 源码。
   - 表格来源展示为结构化表格。
   - 表格 caption / summary 可参与检索。

5. 公式资产展示

   - 公式保留 latex/text/image。
   - 来源核验中可折叠查看。

### 验收标准

- 点击证据能定位到对应原文上下文。
- 来源核验不展示 raw_json、bbox、source_block_id 等内部调试字段。
- 图片、表格、公式作为资产展示。
- 不再出现 `<drawing id=...>` 原始标签污染普通文本展示。
- 表格不显示 `<tr><td>` 源码。

### 不在本阶段做

- 不自行生成最终答案替代 LightRAG。
- 不为单个引用问题写特殊映射规则。
- 不把来源核验做成调试面板。

## 阶段 3：LightRAG 检索能力补齐

### 阶段目标

在入库事实源和来源映射链收口后，把 LightRAG 原生检索能力用完整，解决检索参数不足、rerank 可观测性不足、问题意图未稳定转化为检索参数、答案引用与证据绑定不稳定的问题。

### 需要完成的工作

1. 查询参数补齐

   - 后端 QueryRequest 支持：
     - `mode`
     - `top_k`
     - `chunk_top_k`
     - `enable_rerank`
     - `hl_keywords`
     - `ll_keywords`
     - `max_entity_tokens`
     - `max_relation_tokens`
     - `max_total_tokens`
     - `include_references`
     - `include_chunk_content`

2. 默认检索模式调整

   - 默认模式从当前常用 `hybrid` 调整为 LightRAG 推荐的 `mix`。
   - 保留 `naive/local/global/hybrid/mix/bypass` 可选项。

3. LightRAG 请求透传

   - 产品层调用 LightRAG 时完整透传 `chunk_top_k`、`enable_rerank`、keywords 和 token 限制。
   - `/query` 用于正式答案。
   - `/query/data` 用于候选诊断和内部验收。

4. 启用 LightRAG 原生 rerank

   - 配置：
     - `RERANK_BINDING`
     - `RERANK_MODEL=qwen3-rerank`
     - `RERANK_BINDING_API_KEY`
     - `RERANK_BINDING_HOST`
     - `MIN_RERANK_SCORE`
   - 请求里传 `enable_rerank=true`。
   - 用量审计记录 rerank 调用。
   - 如果 LightRAG 不返回 rerank 分数，只记录为上游可观测性限制，不在产品层伪造分数。

5. 查询意图识别 / 参数规划

   - 产品层新增 query planner。
   - 输入用户问题，输出检索参数。
   - 只做参数规划，不生成答案。
   - 需要覆盖：
     - 最近 / 当前
     - 第一份 / 最后一份
     - 某一年 / 某时间段
     - 工作经历 / 项目经历
     - 表格 / 图片 / 公式来源

6. 答案引用绑定治理

   - 不再在答案正文缺少引用编号时，直接把候选列表前 N 条展示为 E1-E5。
   - `### References` 文本不能直接作为最终证据映射事实源，除非能和结构化 chunk id 验证一致。
   - 每个展示给用户的 E 编号必须能映射到 LightRAG chunk。
   - 如果 LightRAG 没有返回稳定引用关系，页面应如实提示“本次答案未返回可核验证据”，不展示伪绑定。

### 验收标准

- 检索请求能看到 `mode=mix`、`chunk_top_k`、`enable_rerank=true`。
- rerank 有真实调用记录，或明确记录 LightRAG 当前接口未返回分数。
- `/query/data` 能返回可检查的 chunks、entities、relationships、references、metadata。
- “最近在做什么”这类问题不再只靠产品层单问题补丁。
- 答案中的每个引用编号都能打开来源核验。
- 来源核验中的 chunk 与答案引用一致。
- 检索页面不展示内部调试字段，但系统日志或用量审计可查参数。

### 不在本阶段做

- 不切换正式入库事实源。
- 不把来源核验做成调试面板。
- 不处理完整图片/表格资产展示。
- 不继续调产品层 chunk 规则。

## 阶段 4：产品化收口与用量审计

### 阶段目标

完成 MVP 主流程产品化验收，使用户能稳定完成上传、解析、入库、检索、来源核验、知识库管理和用量审计。

### 需要完成的工作

1. 知识库管理收口

   - 添加知识库。
   - 删除知识库。
   - 查看知识库文档。
   - 删除文档。
   - 查看最终 chunk 详情。
   - 查看图谱状态。

2. 文档生命周期收口

   - 重复文件提示。
   - 同文件覆盖旧版本或版本管理策略。
   - 入库失败原因。
   - 解析失败原因。
   - 重新解析 / 重新入库入口。

3. 图谱页面

   - 复用 LightRAG 图谱能力。
   - 展示 entities、relationships。
   - 支持按知识库查看。

4. 用量审计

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
     - knowledge_base_id
     - document_id
     - prompt_tokens
     - completion_tokens
     - total_tokens
     - cache_hit
     - elapsed_seconds
     - status
     - error

5. 前端产品化收口

   - 左侧菜单只保留 MVP 必需页面。
   - 页面文案中文化。
   - 不展示内部调试信息。
   - 表格、调用明细等长列表固定高度，内部滚动。

6. E2E 验收脚本

   - 上传 PDF。
   - 解析画像。
   - 解析预览。
   - 确认入库。
   - 查看知识库文档和 chunk。
   - 检索问答。
   - 查看来源核验。
   - 查看用量记录。

### 验收标准

- 用户能完整跑通：

  ```text
  上传 -> 解析 -> 预览 -> 确认入库 -> 知识库管理 -> 检索问答 -> 来源核验 -> 用量审计
  ```

- 重启服务后数据不丢。
- token 异常能定位到具体 operation。
- 页面不显示调试信息。
- 知识库、文档、chunk、来源、用量状态一致。

### 不在本阶段做

- 不扩展批量上传。
- 不做权限隔离。
- 不做多租户。
- 不做复杂报表。
- 不做完全自有化替换上游项目。

## 子智能体协作要求

沿用已建立的固定子智能体，不新建临时角色：

- 上游顾问：负责 LightRAG / RAG-Anything / MinerU 能力确认和接入建议。
- 后端子智能体：负责 API、sidecar、LightRAG 调用、数据状态和用量审计。
- 前端子智能体：负责页面产品化、交互、中文文案、来源核验展示。
- 验收子智能体：必须后置，在前后端完成阶段任务后再执行 Chrome / Playwright / Computer Use 验收。

验收子智能体不得在开发未完成前提前验收。

## 执行状态：2026-07-01

### 阶段 1 已完成的后端事实源切换

- 确认入库不再把产品层 `traceable_chunks` 提交给 LightRAG `/documents/texts`。
- 确认入库改为读取原始上传文件，并通过 LightRAG `/documents/upload` 进入文件 pipeline。
- 产品层 `traceable_chunks` 保留为解析预览和后续来源映射辅助数据，不再作为正式索引输入。
- 用量记录已区分 `index_source=lightrag_file_pipeline`，并记录上传文件名、content type、indexing mode。
- 后端文档详情与 chunks 接口已验证优先使用 LightRAG workspace storage 中的最终 chunk，产品层解析预览 `traceable_chunks` 不再作为知识库管理页的正式 chunk 事实源。
- 前端知识库管理页已验证从 `getDocumentChunks()` 读取最终 chunk 接口，不从 `parse-preview` 或 `traceable_chunks` payload 展示文档详情。
- 使用临时产品库和模拟 LightRAG workspace storage 完成浏览器/API 验收：知识库管理页打开 chunk 详情后展示 `source_type=lightrag_final` 的最终 chunk，未展示产品层 preview chunk。
- 相关后端、验收与知识库管理静态测试已通过：`tests.test_single_document_ingestion_api`、`tests.test_document_visual_acceptance_api`、`tests.test_lightrag_client_mapping`、`tests.test_product_api_persistence`、`tests.test_single_document_ingestion_acceptance`、`tests.test_single_document_ingestion_e2e_script`、`tests.test_web_product_workbench`，共 `144` 条。

### 阶段 1 仍需人工验证

- 在真实 LightRAG 服务中确认 `/documents/upload` 后 doc_status 最终进入完成态。
- 在真实 LightRAG 服务中确认知识库管理展示的是实际索引后的 LightRAG final chunks；当前已用 fixture 完成浏览器/API 验收。
- 确认长时间入库状态是 LightRAG pipeline 正常处理，而不是产品层任务状态阻塞。

### 已转入后续阶段的问题

- 来源核验弹窗、`<drawing>`/表格/图片资产展示、chunk 在原文上下文中的高亮定位：转入阶段 2。
- 检索答案质量、rerank、query rewrite、答案引用编号与证据绑定：转入阶段 3。
- 用量审计页面产品化、异常调用治理、前端全流程收口：转入阶段 4。
