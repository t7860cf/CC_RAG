# 2026-06-27 测试问题记录

## 待汇总处理

### ISSUE-001 知识库数量与当前知识库显示不一致

- 发现时间：2026-06-27
- 页面/位置：左侧工作台/知识库相关显示
- 现象：知识库列表显示 `0 个知识库`，但当前知识库显示为 `poc-kb`。
- 补充现象：刷新页面后，知识库列表显示 `1 个知识库`，并出现默认的 `poc-kb` 知识库。
- 用户要求：目前只记录问题，不验证、不修复，后续测试完成后统一汇总解决。
- 状态：待汇总

### ISSUE-002 解析预览不是上游事实源原文，存在剪辑和边界错位

- 发现时间：2026-06-27
- 页面/位置：文档入库 / 解析预览
- 现象：解析预览中的“原文”仍然像被切割、剪辑后的文本，不是用户期望的原文阅读视图。
- 复现特征：与昨日问题现象一致，工作经历、教育经历等标题或内容会被写入上一个 chunk。
- 初步归因：当前解析预览调用 RAG-Anything 取得 `content_list` 后，产品层继续自建 `source_blocks`、`original_view`、`traceable_chunks`，二次重组和切分可能破坏上游解析结构。
- 状态：待统一处理

### ISSUE-003 文件画像由产品层轻量规则生成，未以上游成熟画像能力为事实源

- 发现时间：2026-06-27
- 页面/位置：文档入库 / 文件画像与推荐方案
- 现象：文件画像、估算依据、推荐方案看起来像产品层规则结果，不像上游解析器真实分析结果。
- 用户要求：文件画像也要复用上游成熟画像能力；产品层只做编排和展示，不要另造一套画像能力。
- 初步归因：当前 `profile_file`、`recommend_ingestion` 由产品层读取文件大小、PDF 文本层、图片数、表格密度等轻量规则生成。
- 状态：待统一处理

### ISSUE-004 chunk 切分由产品层启发式生成，和最终融合路线不一致

- 发现时间：2026-06-27
- 页面/位置：解析预览、知识库 chunk 详情、检索证据
- 现象：chunk 边界仍不稳定，简历类文档出现工作经历/教育经历边界错位。
- 用户要求：不要产品层自写切分逻辑，应优先复用 RAG-Anything / LightRAG 的成熟切分与索引能力；最终要把上游能力融合到产品中，而不是旁路新写一套。
- 初步归因：当前 `normalize_content_list` 和 `_build_text_traceable_chunks` 在产品层基于 source blocks 重新切 traceable chunks，属于自研启发式逻辑。
- 状态：待统一处理

### ISSUE-005 检索效果受产品层包装影响，未直接体现 LightRAG/RAG-Anything 原生能力

- 发现时间：2026-06-27
- 页面/位置：检索问答、引用证据、来源核验
- 现象：检索效果不好，答案、证据、来源核验之间仍可能出现不一致。
- 用户判断：问题可能不是 LightRAG 本身，而是产品层又包装了一套检索、证据、fallback 和后处理逻辑。
- 初步归因：当前查询虽然调用 LightRAG `/query`，但产品层又执行引用筛选、rerank、时间范围 guard、本地 fallback、答案重写、证据包重组和来源核验映射。
- 状态：待统一处理

## 阶段处理原则

- 产品层职责：知识库/文档工作流、状态、任务、用户确认、权限预留、页面展示、用量审计。
- 上游职责：解析、画像、OCR/VLM、chunk 切分、索引、检索、图谱、证据来源。
- 当前阶段不继续扩大产品层自研 RAG 能力。
- 后续修复优先方向：以上游 RAG-Anything/MinerU/LightRAG 输出作为事实源，产品层只做最小 adapter 和产品化展示。

## 2026-06-27 本轮收口处理记录

### 已处理
- 入库索引：`confirm-index` 已从提交产品层 traceable chunks 改为提交原始文件给 LightRAG `/documents/upload`，用 LightRAG 负责实际索引。
- 入库文案：接口与前端不再显示“提交 chunks 给 LightRAG”，改为“提交原始文件/系统后台索引”。
- 检索 fallback：LightRAG `/query` 调用失败时不再使用产品层本地 traceable chunks fallback 生成答案，直接返回 502 并记录失败用量。
- 检索后处理：主链路中的 rerank、temporal guard、resume 特化答案重写已禁用；保留的 citation/evidence 逻辑仅作为前端来源核验展示 adapter。
- 前端口径：删除/替换页面中的“文件画像”“source block”“预留”“结构化答案”“最终命中”等容易暴露调试或误导用户的表达。
- 证据编号：前端不再用列表 `number` 伪造显示证据 ID；没有后端证据绑定时显示未绑定。
- 进程治理：全量测试遗留的临时 LightRAG workspace 进程已清理，保留验收主服务栈。

### 仍需后续处理
- 解析预览与 chunk 切分仍依赖产品层 `content_list -> source_blocks/original_view/traceable_chunks` 的 adapter，边界问题需要继续向 RAG-Anything/LightRAG 上游输出对齐。
- 上传前检测仍是产品层轻量规则结果，已降级为“上传前检测”，但后续应接入上游成熟画像/解析诊断能力。
- citation/evidence/source verification 仍有产品层映射 adapter，需要继续收敛为上游 provenance 的最小展示。
- 图谱、VLM、rerank 实际生产链路仍待接入和产品化验收。

### 本轮验证
- 后端全量测试：`python -m unittest discover tests`，209 tests OK。
- 前端测试：`npm test -- --run`，3 files / 8 tests OK。
- 前端构建：`npm run build` 通过。
