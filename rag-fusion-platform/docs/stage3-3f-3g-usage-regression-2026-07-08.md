# 阶段三 3-F/3-G 用量审计与回归记录（2026-07-08）

## 目标

完成阶段三剩余收口项：

1. 3-F：查询链路用量审计拆分为 `query_rewrite`、`query_data`、`answer`、`rerank`，能看到 LightRAG 查询、答案生成、rerank 状态和失败/回退。
2. 3-G：用真实服务跑代表性文档查询回归，确认答案、引用、来源核验、用量事件链路可追溯。

## 本轮修改

- 查询审计拆分：
  - `query_rewrite`：记录产品层规则改写，当前无 LLM 调用时状态为 `skipped`。
  - `query_data`：记录 LightRAG 检索/查询数据调用，包含 `phase`、`mode`、`top_k`、证据数量、失败与 fallback。
  - `answer`：记录 LightRAG answer 调用的 usage 汇总。
  - `rerank`：不再假装一定执行；无法从 LightRAG 单次 query 明确观测时记录为 `unknown`。
- 引用一致性修复：
  - 增加中文/混合文本的答案-证据相似度评分，避免中文答案下目录、封面、旧经历等低相关 chunk 被排在前面。
  - 增加低价值结构块过滤：封面、目录、版权/商标/免责声明、支持服务、关于公司等块在存在正文证据时不作为主要答案来源。
  - 当 LightRAG 只返回很薄的引用但答案明显包含更多事实时，从同知识库已 indexed 的 traceable chunks 中补充来源；只补来源，不改写 LightRAG 答案。

## 真实回归数据

服务：`http://127.0.0.1:8081`
API 进程：`20904`

| 知识库 | 问题 | 结果 | 来源核验 | 用量事件 |
|---|---|---|---|---|
| `cc` | 蔡峰最近在做什么？ | 200，答案命中当前工作和近期项目，最终来源落在当前工作经历 chunk | 200，返回答案句、chunk、解析上下文 | `query_rewrite/skipped`、`query_data/succeeded(vector)`、`answer/succeeded`、`rerank/unknown` |
| `kb-med-smoke` | What does Table 3 report for 24-week study outcomes? | 200，命中 Table 3 相关正文/表格 chunk | 200，`source_type=mixed`，含表格资产 | `query_rewrite/skipped`、`query_data/succeeded(mix)`、`answer/succeeded`、`rerank/unknown` |
| `kb-docx-smoke` | 阶段三的目标是什么？ | 200，回答文档未明确包含阶段三定义，并引用 MVP 职责边界内容 | 200，返回解析上下文 | `query_rewrite/skipped`、`query_data/succeeded(mix)`、`answer/succeeded`、`rerank/unknown` |
| `stage3-product-regression` | 环境感知分析主要包括哪些能力？ | 200，目录/封面不再进入来源；来源落在“北信源解决方案”和“产品简介/核心能力”正文 chunk | 200，前两个来源均可打开 | `query_rewrite/skipped`、`query_data/succeeded(mix)`、`answer/succeeded`、`rerank/unknown` |

## 验证命令

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_product_api_persistence.py -q
```

结果：`74 passed, 2 subtests passed`

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_web_query_source_verification.py tests/test_web_query_debug.py tests/test_lightrag_client_mapping.py tests/test_rerank_client.py tests/test_single_document_ingestion_api.py tests/test_lightrag_workspace_manager.py -q
```

结果：`102 passed`

## 当前判断

3-F/3-G 可以作为阶段三收口基础。

仍需后续继续监控：

- `rerank` 单次执行状态目前只能记录 `unknown`，除非上游 LightRAG 返回明确 per-query rerank 执行字段。
- `confirm-index` 接口仍是提交索引任务后快速返回，文档随后变为 `indexed`；前端必须持续轮询任务/文档状态，不能把接口返回本身当成最终完成。
- 来源补充是产品层来源包装，不参与答案生成；如果后续要求“每个答案 bullet 都必须有显式 E 标记”，需要单独设计答案引用策略。
