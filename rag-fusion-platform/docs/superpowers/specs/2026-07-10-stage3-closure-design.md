# 阶段三收口设计

## 目标

在不改变阶段一、二已验收事实链的前提下，完成阶段三检索问答收口：查询模式和降级可解释、答案与证据绑定、图片/表格资产可参与回答、查询调用可审计，并用真实多文档矩阵完成最终验收。

## 事实边界

- LightRAG final chunks、references 和 query answer 仍是正式检索事实源。
- 产品层只做参数规划、无证据降级、来源包装和审计，不重写 chunk，不替代 LightRAG 生成普通文本答案。
- RAG-Anything 1.3.1 的 `ImageModalProcessor.generate_description_only()` 可以调用 `vision_model_func` 生成图片描述；`process_document_complete()` / `insert_content_list()` 会自行把多模态描述写入 LightRAG，因此不能与当前正式索引链并行调用。
- 当前产品只调用 RAG-Anything 解析，正式索引由独立 LightRAG workspace pipeline 完成。图片分析复用 LightRAG 文件管线原生 `Pi!` 和 `analyze_multimodal`，不切换到 RAG-Anything 完整入库，避免重复 chunks、workspace 和 doc status 冲突。
- LightRAG 当前 `/query` 和 `/query/data` 不返回可稳定关联单次请求的 rerank executed/failed 字段。产品必须保留 `unknown_unobservable`，不得根据 requested 或全局计数伪造 executed。

## 设计

### 图片语义

资产检索按以下优先级使用上游数据：

1. `visual_summary` / `vlm_summary` / `image_summary`。
2. MinerU/RAG-Anything caption 和 OCR。
3. 只有图片路径但没有语义文本时，仅作为可展示来源，不生成描述性答案。

本轮不在产品层新增视觉模型实现，也不把 RAG-Anything 完整入库并入已验收 LightRAG pipeline。适配层把 MinerU `content_list_v2` 的嵌套图片路径、caption 和 footnote 无损提升为 LightRAG 可读取字段；LightRAG `Pi!` 负责生成多模态 final chunks 和 `llm_analyze_result`。若上游没有生成 caption、OCR 或 visual summary，则返回明确的“图片可展示但语义不足”状态，不生成描述性答案。

### Rerank 状态

状态契约固定为：

- `disabled`
- `skipped_no_chunks`
- `unknown_unobservable`
- `failed_observed`（只有收到明确错误时）

workspace 健康状态可以证明已配置 rerank，但不能证明某次请求执行成功。用量记录必须保留 requested、候选数量、workspace 配置和可观测性，不把 unknown 显示成 executed。

### 最终回归

真实回归覆盖简历 PDF/DOCX、医学论文 PDF、产品技术 PDF、包含图片或扫描页的 PDF。每个问题保存产品 answer、citations、source verification、answer path 和 usage operations。验收重点是直接证据、无关证据、资产去重、图片语义边界以及每个展示引用能否打开来源闭环。

## 验收标准

- 时间、最近经历和精确事实问题优先返回直接证据；无证据的 mix/hybrid/graph 能记录并降级到 vector。
- 表格和图片问题能命中唯一主资产，不重复展示同一资产。
- 有 caption/OCR/visual summary 的图片可以参与答案；没有语义文本的图片不被模型化描述。
- 每个答案引用能返回答案中使用的文本、final chunk 或资产，以及解析上下文。
- query rewrite、query_data、answer、asset_answer、rerank 均有可审计事件；rerank 不可观测时如实记录 unknown。
- 最新代码通过后端测试、前端测试和生产构建，并完成真实 3-G 矩阵报告。

## 非目标

- 不修改 LightRAG 或 RAG-Anything 上游代码。
- 不新增产品层 PDF 解析、OCR、视觉识别或 chunk 规则。
- 不把阶段四的完整监控告警、生命周期管理、图谱页面和通用 E2E 框架提前纳入。
