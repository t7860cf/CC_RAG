# 阶段三：LightRAG 检索问答子阶段

更新时间：2026-07-07

本文档用于阶段三执行时做方向校验。凡是方案偏向“产品层重写检索/回答/证据排序”，或者只针对单个样例硬编码规则，都应回到本文档重新核对边界。

## 阶段三总目标

阶段三的目标是把“检索问答”做稳：查询参数、检索模式、rerank、答案生成和引用排序都应尽量复用 LightRAG 的原生能力。产品层只做必要的意图识别、参数规划、来源包装、审计记录和 UI 展示，不自造一套检索系统。

阶段三不是继续修解析入库质量，也不是重新定义 chunk。解析、sidecar、final chunk、表格/图片资产已经属于阶段一和阶段二的底座。阶段三应基于这些底座验证检索问答是否能稳定命中正确 final chunk 和资产。

## 上游事实边界

- LightRAG 支持 `/query`，可通过 `include_retrieval_data` 返回检索数据。
- LightRAG 支持 `/query/data`，可用于诊断检索候选、实体、关系、chunks、references。
- LightRAG 支持 `mode`、`top_k`、`chunk_top_k`、`hl_keywords`、`ll_keywords`、`enable_rerank`、token budget 等查询参数。
- rerank 是否真的执行，不能只看产品层“requested”，需要从 LightRAG 返回、日志或用量审计中确认。
- 产品层可以做参数透传和来源包装，但不能把答案排序、证据选择和回答生成长期变成自己的规则系统。

## 3-0：现状审计

目标：在不改业务代码的前提下，把当前查询链路查清楚。

要确认：
- 前端默认查询参数是什么。
- 后端实际调用 LightRAG 的哪个接口。
- 产品层做了哪些 query rewrite、参数规划、证据排序、答案引用重写。
- 当前 rerank 状态是“请求了”还是“确实执行了”。
- 当前 query/model usage 能记录到哪些调用，缺哪些字段。

产出：
- 查询链路审计报告。
- 当前风险点清单。

验收：
- 能说清楚 `用户问题 -> 产品 API -> LightRAG -> 产品后处理 -> 前端来源核验` 的实际链路。
- 能标出哪些行为来自 LightRAG，哪些行为来自产品层。

## 3-A：固定问题基线

目标：建立一组固定问题，作为后续阶段三改动的回归基线。

样本至少覆盖：
- 简历时间问题：例如 2020 年做什么、最近做什么。
- 医学论文表格问题：例如 Table 3 的 24 周结果、CST adjusted difference 和 P value。
- DOCX 文档问题：例如阶段目标、方案定义类问题。

记录字段：
- 问题、知识库、耗时。
- answer 是否命中关键事实。
- citation 数量。
- retrieval candidate 数量。
- final evidence 数量。
- 最直接证据排第几。
- 是否混入弱相关证据。
- page、score、rerank 状态是否返回。

验收：
- 基线文件可被脚本解析。
- 每个问题都有明确的“答案质量”和“证据质量”判断。
- 后续改动可以用同一组问题对比。

## 3-B：LightRAG 查询模式矩阵

目标：用固定问题对比 LightRAG 原生查询参数，而不是先改业务逻辑。

要比较：
- `mode`: `mix`、`hybrid`、`local`、`global`、`naive`、`bypass`，以实际可用模式为准。
- `top_k` 和 `chunk_top_k` 对候选质量的影响。
- `hl_keywords` / `ll_keywords` 对时间类、表格类问题的影响。
- `include_references` / `include_chunk_content` 对来源核验数据的影响。

验收：
- 每类问题能选出推荐默认参数。
- 能说明哪些场景应该用固定默认值，哪些场景需要按意图规划。
- 不新增文档定制规则。

## 3-C：rerank 真实启用验证

目标：确认 rerank 是 LightRAG 真实执行，而不是产品层只传了 `enable_rerank=true`。

要确认：
- LightRAG workspace 服务是否具备 rerank 配置。
- rerank 模型、API key、binding 是否实际传入 workspace 进程。
- LightRAG 日志或返回数据是否能证明 rerank 调用。
- 用量审计能否记录 rerank 调用次数、耗时、失败重试。

验收：
- 能区分 `requested`、`executed`、`skipped`、`failed`。
- UI/审计不再把“请求 rerank”误展示为“已 rerank”。
- 直接证据排序有可解释改善，或明确证明 rerank 对当前问题无效。

## 3-D：查询意图与参数规划

目标：把产品层 query rewrite 限定为“参数规划”，而不是替代 LightRAG 检索。

允许做：
- 识别时间类、最近经历类、表格类、定义类、对比类问题。
- 生成 LightRAG 查询参数建议。
- 补充高低层关键词。
- 记录 rewrite 调用和 token。

不允许做：
- 针对单个简历、单篇医学论文、某个固定答案写规则。
- 在产品层手写答案或手写证据排序主逻辑。

验收：
- 意图识别结果可审计。
- 参数规划可解释。
- 固定基线问题质量不倒退。

## 3-E：答案生成与引用一致性

目标：让答案句子和引用证据更一致。

要解决：
- 答案事实正确但引用弱相关。
- E1/E2 与答案句子不对应。
- 表格答案引用正文而不是表格资产。
- 时间类问题混入其他时间段证据。

验收：
- 每个引用能说明对应答案中的哪句话。
- 命中 final chunk、资产、解析上下文三者能闭环。
- 不展示调试字段或 `source mapping missing` 给用户。

## 3-F：查询用量审计

目标：补齐查询阶段调用记录。

要记录：
- query rewrite 是否调用 LLM、次数、token、耗时。
- LightRAG answer 调用次数、token、耗时。
- retrieval/query_data 调用次数、耗时。
- rerank 是否调用、是否失败、是否重试。
- 异常重复调用。

验收：
- 每次查询能在审计中复盘调用链路。
- 失败和重试能被定位。
- 不能只记录一个 `lightrag|unknown|query|0 tokens`。

## 3-G：阶段三回归验收

固定验收问题不得只围绕单个简历文件。

验收覆盖：
- 简历 PDF/DOCX。
- 医学论文 PDF，含表格问题。
- 产品/技术文档 PDF。
- 阶段目标类 DOCX。

通过标准：
- 答案命中正确事实。
- 直接证据优先级合理。
- 引用与答案句子对应。
- 来源核验能打开 final chunk、资产和解析上下文。
- rerank 状态真实。
- 查询用量可审计。

## 防跑偏检查

如果出现以下情况，应暂停实现并重新审计：

- 为某一个文件写专门规则。
- 在产品层重排所有证据，但说不清 LightRAG 原始返回是什么。
- 只看答案对不对，不看引用是否对应。
- 只看 `enable_rerank=true`，不验证 rerank 是否执行。
- 只修 UI 展示，不验证 API 数据来源。
- 把阶段二的表格/图片资产问题和阶段三的检索排序问题混在一起。
