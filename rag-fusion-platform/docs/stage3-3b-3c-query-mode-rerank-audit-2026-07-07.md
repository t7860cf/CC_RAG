# 阶段三 3-B / 3-C 查询模式与 Rerank 审计

更新时间：2026-07-07

关联文档：

- `docs/stage3-lightrag-retrieval-subphases-2026-07-07.md`
- `docs/stage3-3a-query-audit-baseline-2026-07-07.md`

本轮目标：

- `3-B`：用固定问题对比 LightRAG 查询模式。
- `3-C`：确认 rerank 是只被请求，还是在 LightRAG workspace 中真实执行。

本轮没有修改业务代码、没有清理数据、没有调整入库或来源核验逻辑。

## 产物

- 矩阵脚本：`runtime/stage3_query_matrix_20260707.py`
- 矩阵结果：`runtime/stage3_query_matrix_3b_20260707.json`
- rerank 审计脚本：`runtime/stage3_rerank_audit_20260707.py`

## 上游顾问核查结论

固定上游顾问 Copernicus 已核对 LightRAG 上游代码和文档，关键事实如下。

LightRAG mode 差异：

- `naive`：纯文本 chunk 向量检索。
- `global`：KG relationship 检索。
- `hybrid`：local + global，即 entity + relationship。
- `mix`：local + global + naive/vector chunk。

产品层当前映射：

- `vector -> naive`
- `graph -> global`
- `multimodal -> hybrid`
- `mix/hybrid` 原样透传

重要结论：

- LightRAG 的 `references` 由最终 `chunks` 生成，不由 `entities/relationships` 直接生成。
- `global/hybrid` 如果没有最终 chunks，就会出现 `references=[]`。
- `mix` 和 `naive/vector` 更适合产品当前“答案 citation -> final chunk -> 来源核验”的闭环。
- `/query` 和 `/query/data` 当前不返回结构化的 `rerank_executed`、`rerank_skipped`、`rerank_failed`，也不稳定返回 `rerank_score` 给产品层。

## 3-B 查询模式矩阵结果

固定参数：

- `top_k=5`
- `chunk_top_k=20`
- `enable_rerank=true`
- `include_references=true`
- `include_chunk_content=true`
- `diagnostic_retrieval=true`

测试 modes：

- `mix`
- `hybrid`
- `vector`
- `graph`

### 结果汇总

| case | mode | citations | direct evidence rank | elapsed |
|---|---:|---:|---:|---:|
| resume_recent | mix | 4 | 2 | 39.14s |
| resume_recent | hybrid | 0 | - | 18.74s |
| resume_recent | vector | 3 | 1 | 20.58s |
| resume_recent | graph | 0 | - | 6.27s |
| medical_table3_overview | mix | 5 | 1 | 85.43s |
| medical_table3_overview | hybrid | 0 | - | 34.56s |
| medical_table3_overview | vector | 5 | 1 | 31.07s |
| medical_table3_overview | graph | 0 | - | 16.26s |
| medical_table3_cst | mix | 5 | 1 | 30.98s |
| medical_table3_cst | hybrid | 0 | - | 45.71s |
| medical_table3_cst | vector | 5 | 1 | 21.15s |
| medical_table3_cst | graph | 0 | - | 116.40s |
| docx_stage3_goal | mix | 5 | 1 | 26.96s |
| docx_stage3_goal | hybrid | 0 | - | 5.93s |
| docx_stage3_goal | vector | 5 | 1 | 48.29s |
| docx_stage3_goal | graph | 0 | - | 38.42s |

### 3-B 结论

1. `hybrid` 和 `graph` 不适合作为当前产品默认问答模式。

   它们在本轮 4 个固定问题里全部返回 0 citation。结合上游事实，这是因为它们主要走 KG 分支，最终可能没有 chunks/references。对当前产品的来源核验闭环来说，这会直接导致“答案有了但来源打不开或为空”的风险。

2. `vector` 是当前最稳定的来源闭环模式。

   本轮 `vector` 在 4 个固定问题里都返回 citation，并且直接证据都排第 1。它对应 LightRAG `naive`，也就是纯 chunk 向量召回。

3. `mix` 可以保留为默认候选，但不是无条件最优。

   `mix` 在 4 个固定问题里都返回 citation，但简历“最近做什么”直接证据排第 2，且医学 Table 3 概览耗时明显更高。它的优势是融合 KG 和 vector，风险是耗时和排序波动。

4. 阶段三下一步不应改 chunk，也不应写单文档规则。

   应该做“按问题意图规划 LightRAG 参数”：

   - 时间/最近经历/精确事实类：优先 `vector` 或 `mix`，但必须保证 citation 不为空。
   - 表格精确数值类：优先 `vector` 或带表格关键词的 `mix`。
   - 宏观总结/关系推理类：可以尝试 `mix`，但不能直接用 `graph/hybrid` 替代来源闭环。
   - 如果用户选择 `graph/hybrid`，UI/API 应明确这是 KG 模式，可能没有 chunk citation。

## 3-C Rerank 审计结果

### 产品 API 当前 debug

产品 API 当前返回：

- `lightrag_rerank_status=requested`
- `rerank_status=disabled_product_postprocess`

代码事实：

- `lightrag_rerank_status` 是产品层根据 `request.enable_rerank` 手动写成 `requested`。
- 它不是从 LightRAG 返回体解析出的执行结果。

因此，产品 API 当前 debug 只能证明“请求了 rerank”，不能证明“本次查询 rerank 已执行”。

### LightRAG workspace 健康状态

本轮检查了正在运行的 workspace `/health`。

代表性结果：

| 知识库 | workspace | enable_rerank | binding | model | rerank completed |
|---|---|---:|---|---|---:|
| cc | `kb_355b1bbfc96725cd` | true | aliyun | qwen3-rerank | 14 |
| 医学 | `kb_8cff79bb4f07ca8c` | true | aliyun | qwen3-rerank | 23 |
| kb-docx-smoke | `kb_92bbdb3e37375753` | true | aliyun | qwen3-rerank | 8 |

这说明：运行中的 LightRAG workspace 确实配置了 rerank，并且 rerank 队列有 completed 计数。

### LightRAG 日志证据

本轮矩阵请求对应的 workspace 日志中出现：

- `Successfully reranked: 12 chunks from 12 original chunks`
- `Successfully reranked: 20 chunks from 20 original chunks`
- `Successfully reranked: 18 chunks from 18 original chunks`

这些日志与本轮 `mix/vector` 请求时间能对上。

因此，当前准确结论是：

- `mix/vector` 且有 chunks 的请求，LightRAG workspace 实际执行了 rerank。
- `hybrid/graph` 返回 0 chunks 的请求，没有可 rerank 的 chunks。
- 产品 API 没有把这个 executed/skipped 事实结构化返回。

### 用量审计缺口

`runtime/model_usage.jsonl`：

- total events：198
- rerank events：0

SQLite `model_usage`：

- rerank rows：0

所以，当前用量审计不能证明 rerank 调用次数、耗时、失败、重试或 token/成本。

### 配置口径风险

在当前 shell 里直接 `load_settings()` 看到：

- `rerank_api_key = UNSET`
- `rerank_binding = None`

但运行中的 workspace `/health` 显示：

- `enable_rerank = true`
- `rerank_binding = aliyun`
- `rerank_model = qwen3-rerank`

这说明：后续判断 rerank 状态时，不能只读当前 shell 的配置。必须以“正在运行的 workspace `/health` + 查询日志/审计”为准。

## 阶段三下一步修改方向

### 3-D-1：修正查询模式规划

目标：

- 不再把 `hybrid/graph` 当成可稳定产生 citations 的普通问答模式。
- 默认查询仍可使用 `mix`，但时间/精确事实类问题应优先评估 `vector`。
- 当某个 mode 返回 0 citation 时，应能 fallback 到 `vector` 或 `mix`，并在 debug 中记录。

验收：

- `resume_recent` 直接证据优先。
- 医学 Table 3 精确数值问题 citation 不为空。
- `hybrid/graph` 0 citation 时不误导用户“有完整来源”。

### 3-D-2：补 rerank 状态适配

目标：

- 产品 API debug 至少区分：
  - `requested`
  - `workspace_configured`
  - `executed_observed`
  - `skipped_no_chunks`
  - `unknown_unobservable`
  - `failed`

短期可行方案：

- 请求前读取 workspace `/health`，确认 `enable_rerank`。
- 请求后结合返回 chunks 数和 LightRAG `/health.rerank_queue_status.completed_total` 增量判断是否执行。
- 如果无法可靠关联单次请求，状态标记为 `unknown_unobservable`，不要假装 executed。

中期方案：

- 在 LightRAG sidecar/adapter 层包一层 rerank 审计，记录 query_id、input_count、output_count、duration、error。

验收：

- UI 不再只显示 requested。
- 用量审计能看到 rerank 是否执行、次数、耗时。

### 3-D-3：补查询用量审计

目标：

- LightRAG answer 调用要有实际模型、耗时、token 或至少调用计数。
- `/query`、`/query/data`、rerank 分开记录。
- `model_usage` 不应继续只有 `lightrag|unknown|query|0 tokens`。

验收：

- 任意一次查询能复盘：rewrite、query、query_data、rerank、answer。
- rerank 失败或无 chunks skipped 可以在审计中看到。

## 当前阶段三判断

`3-B` 和 `3-C` 的事实核查已经完成，可以进入实现阶段。

优先级建议：

1. 先修查询模式规划和 fallback。
2. 再修 rerank 状态结构化。
3. 再补查询用量审计。

不要先改答案生成提示词，也不要先做前端样式优化。当前主要问题是 retrieval mode、rerank 状态和 evidence 质量证据链。
