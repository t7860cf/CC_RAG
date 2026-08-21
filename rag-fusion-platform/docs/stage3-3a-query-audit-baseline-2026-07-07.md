# 阶段三 3-0 / 3-A 查询审计与基线报告

更新时间：2026-07-07

关联方向文档：`docs/stage3-lightrag-retrieval-subphases-2026-07-07.md`

本报告只覆盖阶段三 `3-0 现状审计` 和 `3-A 固定检索基线`。本轮没有修改业务代码，没有清理数据，没有调整解析、chunk、来源核验或查询逻辑。

## 执行环境

- 项目路径：`J:\IP\codex\本地RAG\rag-fusion-platform`
- 产品 API：本轮临时启动在 `http://127.0.0.1:8081`
- 前端：已有 `http://127.0.0.1:5173`
- LightRAG 全局服务：已有 `http://127.0.0.1:9621`
- 知识库 workspace 服务：访问产品 API 后观察到 `9630-9635`
- 可解析基线摘要：`runtime/stage3_baseline_3a_20260707_summary.json`
- 原始采集文件：`runtime/stage3_baseline_3a_20260707_valid.json`

说明：原始采集文件保留用于人工追溯，但后续验证发现它不是合法 JSON，因此不作为自动回归证据。后续阶段三回归应使用 `stage3_baseline_3a_20260707_summary.json`。

## 3-0 现状审计结论

### 当前产品查询主链路

前端检索页默认参数：

- `mode = mix`
- `top_k = 5`
- `chunk_top_k = 20`
- `enable_rerank = true`
- `include_references = true`
- `include_chunk_content = true`
- token budget：`6000 / 8000 / 30000`

后端入口：

- `POST /v1/knowledge-bases/{knowledge_base_id}/query`
- 代码位置：`apps/api/rag_fusion_api/main.py`

实际流程：

1. 保存原始问题。
2. 执行产品层 rule-based `query_rewrite`。
3. 执行 `_plan_query_request()`，可能改写查询、补 `chunk_top_k`、补关键词。
4. 通过 `_run_evidence_retrieval()` 调用 `LightRagHttpClient.query_data()`。
5. 当前 `LightRagHttpClient.query_data()` 实际调用 LightRAG `/query`，并强制 `include_retrieval_data=true`。
6. 只有请求 `diagnostic_retrieval=true` 时，才额外调用 LightRAG `/query/data`。
7. 产品层对 LightRAG 返回 citations 做 enrich、筛选、排序、证据编号、答案引用重写。
8. 查询记录写入 `queries`、`citations`、`model_usage`。

### 关键事实

当前前端看到的 evidence 不是 LightRAG 原始 references 的纯透传，中间经过多层产品后处理。

主要产品层处理包括：

- query rewrite 和参数规划。
- evidence candidate 收集。
- citation enrich。
- evidence 过滤、排序、limit。
- resume/time/recent 类问题的专门处理。
- answer reference 重写。
- 来源核验 metadata 包装。

这不一定都是错误，但阶段三继续开发前必须把这些逻辑纳入基线，否则无法判断后续质量变化是 LightRAG 参数改善、rerank 生效，还是产品层规则造成的。

## 当前知识库数据概况

本轮读取数据库和 API 后观察到：

| 知识库 | 文档 | 状态 | final chunks | traceable/source blocks | assets |
|---|---|---:|---:|---:|---:|
| `cc` | 简历 DOCX | indexed | 12 | 14 | 6 |
| `医学` | 医学论文 PDF | indexed | 38 | 19 | 5 |
| `kb-med-smoke` | 医学论文 PDF | indexed | 38 | 19 | 5 |
| `kb-docx-smoke` | 阶段目标 DOCX | indexed | 18 | 15 | 13 |
| `kb-a` | demo parsed | indexed | 3 | 0 | 0 |

## 3-A 固定问题基线

可解析摘要文件：`runtime/stage3_baseline_3a_20260707_summary.json`

本轮固定问题覆盖：

- 简历时间问题：2020 年做什么。
- 简历最近工作问题：最近在做什么。
- 医学论文表格概览：Table 3 24-week outcomes。
- 医学论文表格精确数值：CST adjusted difference 和 P value。
- DOCX 阶段目标问题：阶段三目标是什么。

### 基线结果摘要

| case | 知识库 | 判断 | 主要问题 |
|---|---|---|---|
| `resume_2020` | `cc` | 基本正确 | E1 直接命中，但 E2/E3 是弱相关证据 |
| `resume_recent` | `cc` | 部分正确 | 最直接的 2024.05-2025.06 证据排到 E3，E4/E5 弱相关 |
| `medical_table3_overview` | `医学` | 部分正确 | `mix` fallback 到 vector，E1 是间接讨论，不是最直接表格证据 |
| `medical_table3_cst` | `医学` | 答案事实正确 | 表格资产证据排到 E5，前面混入弱相关 citation |
| `docx_stage3_goal` | `kb-docx-smoke` | 部分正确 | 命中 LightRAG/检索目标内容，但没有清楚命中“阶段三”目标表述 |

## 阶段三当前问题

### P0：rerank 不能被证明真实执行

当前 API/debug 中能看到：

- `enable_rerank=true`
- `lightrag_rerank_status=requested`
- `rerank_status=disabled_product_postprocess`

但这只能证明产品层传了 rerank 请求，不能证明 LightRAG workspace 真实调用了 rerank 模型。

阶段三必须把状态拆开：

- `requested`
- `executed`
- `skipped`
- `failed`

并在用量审计中记录调用次数、耗时、失败原因。

### P1：直接证据排序不稳定

典型现象：

- “最近做什么”时，直接证据排到 E3。
- 医学 Table 3 问题中，表格资产证据排到 E5。
- 答案事实可能正确，但来源核验优先展示弱相关证据。

这属于阶段三核心问题，不是阶段二资产展示问题。

### P1：`mix` 默认模式对医学表格问题不稳定

医学 Table 3 概览问题出现过 `mix -> vector` fallback。阶段三应通过查询模式矩阵确认：

- 医学表格类问题是否应默认增加关键词。
- 是否需要按问题类型切换 mode。
- 是否需要更高 `chunk_top_k` 或更明确的 table keywords。

不能直接针对这一篇论文写规则。

### P2：页码和相关度未返回

当前前端来源中页码和相关度仍可能显示未返回。阶段二已经解决了部分来源核验展示和资产渲染，但阶段三还要确认查询结果中的 citation metadata 是否能稳定携带：

- page。
- score。
- rerank score。
- 排序依据。

### P2：产品层规则需要收敛

后端仍存在较多简历/time/recent 相关后处理函数。阶段三可以保留必要的“参数规划”，但不应继续扩大为“产品层证据排序系统”。

## 下一步建议

先进入 `3-B LightRAG 查询模式矩阵`，并把 `3-C rerank 真实启用验证` 前置并行核查。

执行顺序建议：

1. 用 3-A 固定问题跑 `mode/top_k/chunk_top_k/keywords` 矩阵。
2. 对每次请求记录 LightRAG 原始候选、产品层最终 evidence、答案 citation。
3. 单独核查 rerank workspace 配置、日志和用量记录。
4. 再决定是否调整默认参数和 query planning。

阶段三暂不建议直接改答案生成策略，因为当前最先缺的是检索模式、rerank 真实性和证据排序基线。
