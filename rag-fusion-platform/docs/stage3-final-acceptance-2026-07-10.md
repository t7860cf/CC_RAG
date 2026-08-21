# 阶段三最终验收记录（2026-07-10）

## 结论

阶段三必修项已完成，可以进入阶段四。

本结论只覆盖阶段三定义的检索问答范围：LightRAG 查询参数与降级、答案和证据绑定、表格/图片资产参与回答、来源核验、查询用量审计和真实多文档回归。阶段四的完整监控告警、生命周期治理、图谱产品页和通用 E2E 框架不计入本次完成范围。

## 最终链路

```text
用户问题
  -> 产品层意图识别和 LightRAG 参数规划
  -> LightRAG query/query_data
  -> LightRAG answer + references/final chunks
  -> 产品层证据筛选、编号和来源包装
  -> final chunk / multimodal chunk
  -> sidecar refs / asset refs
  -> blocks.jsonl / tables.json / drawings.json
  -> 原文页、bbox、解析文本上下文和资产文件
```

图片入库链路：

```text
RAG-Anything/MinerU parse
  -> content_list/content_list_v2/images
  -> 产品适配层无损提升 v2 嵌套图片字段
  -> LightRAG [mineru-Pi!] 文件管线
  -> analyze_multimodal
  -> llm_analyze_result + multimodal final chunks
```

没有调用 RAG-Anything 的完整入库接口，避免与独立 LightRAG workspace 发生重复 chunk、重复索引和 doc status 冲突；没有修改 RAG-Anything 或 LightRAG 上游代码。

## 本轮完成项

1. 启用 LightRAG 原生 `Pi!` 图片分析，workspace 显式设置 `VLM_PROCESS_ENABLE=true`。
2. 修复 MinerU `content_list_v2` 嵌套 `image_source/image_caption/chart_caption` 到 LightRAG 的通用结构映射。
3. 图片没有 caption、OCR 或 visual summary 时只展示来源，不生成虚构图片描述。
4. 单一 Figure/Table/流程图问题只保留最相关的一个主资产，去除重复 final chunk、drawing 和产品资产。
5. 支持 `Table 3中...`、`Figure 2 中...` 这类中英文混排编号。
6. LightRAG 未输出引用标记时，仅把有明确句子/数值重合的证据绑定到答案；无关来源不生成 `[E]`。
7. VLM multimodal chunk 通过产品图片路径、caption 或 `content_list_v2 self_ref` 恢复页码、同页上下文和资产文件。
8. 来源包装只读取命中 block 的明确 drawing/table ref，不再把相邻上下文或整篇 DOCX 的图片全部展示。
9. rerank 审计记录 requested、candidate count 和 observability；上游不能证明单次执行时如实记录 `unknown_unobservable`。
10. `confirm_index` 审计按实际上传名记录 `Pi!` 和 `analyze_images=true`。

## 真实图片入库验收

知识库：`stage3-final-vlm2-20260710`

文档：`Maturi RK. JAMA Ophthalmol. 2018.pdf`

| 项目 | 结果 |
|---|---:|
| MinerU 解析耗时 | 119.605 秒 |
| PDF 页数 | 10 |
| MinerU 内容块 | 192 |
| 解析预览语义块 | 19 |
| 产品表格资产 | 4 |
| 产品图片资产 | 1 |
| LightRAG final chunks | 41 |
| LightRAG drawings/charts | 3 |
| VLM 成功 | 3/3 |

LightRAG 日志确认实际文件名为 `doc-1f9d142adca6.[mineru-Pi!].pdf`，3 个 drawing/chart 的 `llm_analyze_result.status` 均为 `success`，并生成 3 个多模态 final chunks。不是只在前端显示图片占位。

## 3-G 真实查询矩阵

| 样本 | 问题 | 引用/标记 | 结果 |
|---|---|---:|---|
| 简历 DOCX（`cc`） | 蔡峰最近一份工作是什么？主要负责什么？ | 3/3 | 命中 2021.02-2025.06 最近经历，来源均可打开 |
| 简历 DOCX（`cc`） | 蔡峰第一份工作是哪家公司，时间是什么？ | 3/3 | 命中南京仁齐、2012.09-2015.08，来源均可打开 |
| 产品 PDF | 环境感知分析产品有哪些核心能力？ | 2/2 | 命中核心能力正文，未返回封面/目录 |
| 医学 PDF 表格 | Table 3 中 24 周两组平均视力评分 | 1/1 | 唯一 Table 3 资产；均值 66，表格保留 SD 13.4/15.1 |
| 医学 PDF 流程图 | 这张流程图说明什么？ | 1/1 | 唯一 VLM flowchart chunk，说明受试者筛选、随机分组和 24 周随访 |
| 医学 PDF 图表 | Figure 2 中两组 24 周视力变化趋势 | 1/1 | 唯一 VLM chart chunk，未混入另一张图 |
| 目标链 DOCX | MVP 目标链路和各组件职责 | 5/5 | 回答解析、LightRAG、产品层职责，所有来源可打开 |

“引用/标记”表示最终 citation 数和答案中 `[E]` 数。上述真实问题均一一对应，没有展示未绑定来源。

## 来源闭环验收

代表性结果：

| 证据 | final chunk | 页码（内部索引） | 上下文 | 资产 |
|---|---|---:|---:|---:|
| 医学流程图 | `...-mm-drawing-000` | 2 | 5 个同页 block | 1 张图片 |
| Figure 2 | `...-mm-drawing-001` | 6 | 6 个同页 block | 1 张图表 |
| Table 3 | `asset:asset-table-4` | 5 | 表格资产本体 | 1 个表格 |
| 简历第一份工作 | LightRAG/sidecar chunks | 0-1 | 5-13 个上下文 block | 每条 0-1 个直接相关图片 |

页码为零基 `page_idx`；前端展示时对应第 3、7、6 页。来源接口同时返回 `answer_text`、命中 chunk、source blocks、positions 和资产预览 URL。

## 用量审计

真实知识库均能看到：

- `query_rewrite`：当前规则规划未调用 LLM，记录为 `skipped`。
- `query_data`：记录成功、mode、top_k、候选数和 fallback。
- `answer`：记录 LightRAG answer 调用和耗时/token。
- `rerank`：`requested=true`，记录 candidate count；单次执行无法观测时为 `unknown_unobservable`。
- `confirm_index/index_event`：记录 `Pi!`、图片分析开关、任务和 final chunk 数。
- LightRAG 审计日志记录 embedding 和 chat completion；本次图片索引期间有 3 次 VLM 对应的 chat completion，drawings sidecar 提供逐资产成功状态。

不把 workspace 已配置 rerank 或累计计数伪装成某次 query 已执行 rerank。

## 自动化验证

```powershell
.\.venv\Scripts\python.exe -m pytest `
  tests/test_sidecar_poc.py `
  tests/test_single_document_ingestion_api.py `
  tests/test_lightrag_client_mapping.py `
  tests/test_lightrag_workspace_manager.py `
  tests/test_product_api_persistence.py -q
```

结果：`181 passed, 2 subtests passed`

```powershell
cd apps/web
npm test -- --run
npm run build
```

结果：`10 passed`，生产构建通过。

## 已知边界

1. LightRAG 当前 query API 不提供可关联单次请求的 rerank executed/failed trace，因此状态保持 `unknown_unobservable`。这是上游可观测性边界，不是伪成功。
2. LightRAG 可能同时使用正文的取整统计值与表格精确值。精确表格问题会返回唯一表格来源；验收时应以表格原始值为准。
3. 对完全没有文本或数值重合的 LLM 答案，产品不会强制伪造 `[E]`；会保留上游来源供核验。真实 3-G 矩阵未出现该情况。
4. 完整告警、重复调用自动阻断、跨任务成本预算和通用浏览器 E2E 属于阶段四。
