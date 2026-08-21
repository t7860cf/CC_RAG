# MVP 目标链路四阶段实施计划

日期：2026-06-29

> **2026-07-01 更新：本文件的阶段推进顺序已调整。**
>
> 后续执行以 `docs/mvp-target-chain-phased-plan-2026-07-01.md` 为准：
>
> - 原阶段 2“入库链路事实源切换”调整为新阶段 1。
> - 原阶段 3“来源核验与资产展示”调整为新阶段 2。
> - 原阶段 1“LightRAG 检索能力补齐”调整为新阶段 3。
> - 原阶段 4“产品化收口与用量审计”保持为阶段 4。
>
> 调整原因：当前检索和引用问题依赖最终 chunk、sidecar provenance、来源映射事实源。如果先改检索层，会继续在不稳定事实源上反复修补；更合理的顺序是先统一入库事实源，再完成来源核验，最后补齐 LightRAG 检索参数、rerank 和引用策略。

本文用于约束后续开发方向，防止偏离 MVP 目标链路。后续任务应围绕本文四个阶段推进，不再围绕单个页面或单个问题反复打补丁。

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

## 阶段 1：LightRAG 检索能力补齐

### 阶段目标

在不大改入库主结构的前提下，先把 LightRAG 原生检索能力用完整，解决当前检索参数不足、rerank 未启用、问题意图未转化为检索参数的问题。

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

### 验收标准

- 检索请求能看到 `mode=mix`、`chunk_top_k`、`enable_rerank=true`。
- rerank 有真实调用记录。
- `/query/data` 能返回可检查的 chunks、entities、relationships、references、metadata。
- “最近在做什么”这类问题不再只靠产品层单问题补丁。
- 检索页面不展示内部调试字段，但系统日志或用量审计可查参数。

### 不在本阶段做

- 不切换正式入库事实源。
- 不重做来源核验弹窗。
- 不处理完整图片/表格资产展示。
- 不继续调产品层 chunk 规则。

## 阶段 2：入库链路事实源切换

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

## 阶段 3：来源核验与资产展示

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

## 阶段推进顺序

本文件原推荐顺序已于 2026-07-01 调整。后续不再按下列旧顺序执行，应改按 `docs/mvp-target-chain-phased-plan-2026-07-01.md` 执行：

1. 新阶段 1：入库链路事实源切换。
2. 新阶段 2：来源核验与资产展示。
3. 新阶段 3：LightRAG 检索能力补齐。
4. 阶段 4：产品化收口与用量审计。

调整原因：

- 检索、引用、rerank 的准确性依赖最终 chunk 和来源映射事实源。
- 入库链路事实源未统一时，先补检索会继续在不稳定数据上打补丁。
- 来源核验依赖阶段 1 的 sidecar provenance。
- 阶段 4 是完整 MVP 验收，不应提前做表面产品化。

## 子智能体协作要求

沿用已建立的固定子智能体，不新建临时角色：

- 上游顾问：负责 LightRAG / RAG-Anything / MinerU 能力确认和接入建议。
- 后端子智能体：负责 API、sidecar、LightRAG 调用、数据状态和用量审计。
- 前端子智能体：负责页面产品化、交互、中文文案、来源核验展示。
- 验收子智能体：必须后置，在前后端完成阶段任务后再执行 Chrome / Playwright / Computer Use 验收。

验收子智能体不得在开发未完成前提前验收。
