# RAG Fusion 上游驱动完整链路与方案取舍

日期：2026-06-29

## 1. 文档目的

本文档定义 RAG Fusion MVP 后续应收口的完整功能链路，并明确 RAG-Anything、MinerU、LightRAG、产品层分别负责什么。

重点解决当前已经暴露的问题：

- 解析预览看到的 chunk 与最终入库 chunk 不是同一套数据。
- 中栏原文阅读视图存在顺序错乱、内容裁剪、段落移动问题。
- 右侧 chunk 和原文不能稳定对应。
- 检索证据和答案引用有时不能闭环。
- 产品层自研文件画像、chunk、检索补偿，导致问题越修越复杂。

后续原则：

- 上游能做的能力，优先接上游。
- 产品层不再自研核心 RAG 能力。
- 产品层只做流程编排、展示、人工确认、状态管理、权限口子、用量审计、质量验收。
- 预览、入库、检索必须尽量统一到同一条事实源。

## 2. 上游项目分工

| 模块 | 核心职责 | 不应承担的职责 |
|---|---|---|
| RAG-Anything | 文档解析编排、多模态内容处理、调用 MinerU、输出 content_list、图片/表格/公式等结构信息 | 不作为最终检索 chunk 的唯一事实源 |
| MinerU | PDF 版面解析、文本块、标题、图片、表格、公式、OCR 等结构化解析 | 不负责知识库索引和问答 |
| LightRAG | 最终 chunk、索引、向量检索、图谱、query、references、来源证据 | 不负责产品工作流、人工确认、知识库后台 UI |
| 产品层 | 上传、画像展示、方案推荐、解析预览、人工确认、状态管理、知识库管理、用量审计、来源核验 UI | 不自己切最终 chunk，不自己重写答案事实，不伪造 provenance |

## 3. 目标完整链路总览

```text
用户选择知识库并上传文件
  -> 产品层保存原始文件，生成文档记录
  -> 产品层做上传前基础检测
  -> 调用 RAG-Anything / MinerU 生成上游文件画像
  -> 产品层基于上游画像推荐解析方案
  -> 用户点击解析预览
  -> 上游解析生成按页文本、结构信息、附件、provenance
  -> 生成最终候选 chunk
  -> 中栏展示按页还原文本阅读视图
  -> 右栏展示最终候选 chunk
  -> 点击 chunk，高亮原文对应位置
  -> 用户确认入库
  -> LightRAG 正式索引
  -> 知识库后台展示已入库文档和最终 chunk
  -> 用户检索问答
  -> LightRAG 返回答案和 references/query data
  -> 产品层展示答案、证据、来源核验
```

## 4. 分步骤详细链路

### 4.1 上传文件

用户在文档入库页选择目标知识库并上传文件。

产品层负责：

- 保存原始文件。
- 生成产品文档 ID。
- 记录文件名、文件大小、MIME 类型、上传时间、目标知识库。
- 检查重复文件和旧版本。
- 文档状态置为 `uploaded` 或 `profile_pending`。

此阶段不调用 LLM。

### 4.2 上传前基础检测

产品层只做无需上游解析即可确定的基础检测。

字段包括：

| 字段 | 来源 | 是否可参与推荐 |
|---|---|---|
| 文件名 | 上传请求 | 是，弱信号 |
| 文件扩展名 | 上传请求 | 是，弱信号 |
| MIME 类型 | 上传请求/后端检测 | 是，弱信号 |
| 文件大小 | 文件系统 | 是，弱信号 |
| 重复状态 | 产品库 hash/文件名记录 | 是 |
| 目标知识库 | 用户选择 | 是 |

注意：

- 这一阶段不能声称已经完成“成熟文件画像”。
- 不能在页面上展示看似权威的“推荐理由”“风险提示”，除非来自后续上游画像。

### 4.3 文件画像

文件画像优先走 RAG-Anything / MinerU。

目标是初步判断文档结构，用于推荐解析方式和后续预览。

可用字段包括：

| 字段 | 推荐来源 | 说明 |
|---|---|---|
| 页数 | MinerU / PDF metadata | PDF 页数 |
| 文本层是否存在 | MinerU / PDF 文本抽取 | 判断是否可能是扫描件 |
| 文本块数量 | MinerU content_list | text/header/list 等 |
| 图片块数量 | MinerU content_list | image 类型 |
| 表格块数量 | MinerU content_list | table 类型 |
| 公式块数量 | MinerU content_list | equation 类型 |
| OCR 状态 | MinerU/OCR 结果 | 是否需要 OCR |
| 表格密度 | 上游结构统计 | 是否要启用表格保真 |
| 图片密度 | 上游结构统计 | 是否提示 VLM/caption |
| 解析风险 | 产品层基于上游字段归纳 | 必须标注依据 |

产品层职责：

- 将上游输出归一为 `DocumentProfile`。
- 标注每个字段来源：`upload_check`、`rag_anything`、`mineru`、`lightrag`、`product_derived`。
- 不把产品层轻量规则包装成上游事实。

### 4.4 推荐解析方案

推荐方案由产品层生成，但依据必须来自上游画像。

示例规则：

| 场景 | 推荐方案 |
|---|---|
| PDF 有文本层，表格少，图片少 | MinerU 自动解析，普通文本优先 |
| 疑似扫描件 | OCR 路线，提示耗时和质量风险 |
| 表格密集 | 启用表格结构保留，后续检索来源展示表格 |
| 图片密集 | 保留图片来源，后续接 VLM/caption |
| 公式较多 | 保留公式块，提示公式检索能力限制 |
| DOCX/TXT | 按文档类型走对应 parser，必要时转结构化文本 |

推荐方案输出：

- 推荐 parser。
- 推荐 parse method。
- 推荐 chunk 策略。
- 推荐入库模式。
- 预计耗时范围。
- 推荐依据。
- 风险提示。

注意：

- 预计耗时不能写假数据。
- 没有可靠依据时应显示“暂无足够依据”，不要伪造精确时间。

### 4.5 解析预览

解析预览展示的是上游解析产物，不是产品层伪原文。

中栏展示：

- 按页还原的文本阅读视图。
- 不展示 block 卡片。
- 不展示 bbox、source_block_id、调试字段。
- 文本顺序必须接近 PDF 阅读顺序。
- 重要信息不能裁剪。

右栏展示：

- 最终候选 chunk。
- chunk 必须是后续入库会使用的 chunk，或者明确标注只是解析产物而非最终 chunk。

附件区展示：

- 图片来源。
- 表格来源。
- 公式来源。
- 默认折叠，用户需要时展开。

### 4.6 生成最终候选 chunk

这是当前链路最关键的分歧点。

目标：

- 解析预览阶段看到的 chunk，就是后续入库和检索使用的 chunk。
- chunk 可以追溯到原文阅读视图中的位置。
- 不再出现“预览一套、入库一套、检索一套”。

候选 chunk 至少应包含：

| 字段 | 说明 |
|---|---|
| chunk_id | 候选 chunk ID |
| text | chunk 文本 |
| page_range | 来源页码范围 |
| source_spans | 对应原文 span/block/page 信息 |
| content_type | text/table/image/equation/mixed |
| token_estimate | token 或字数估算 |
| parser_source | 来源 parser |
| chunk_strategy | chunk 策略 |
| status | staging/indexed/failed |

下面是第六步的多种实现方案。

## 5. 第六步方案对比

### 方案 A：RAG-Anything 解析，产品层自己切最终候选 chunk

```text
RAG-Anything/MinerU parse_document
  -> content_list
  -> 产品层 normalize
  -> 产品层生成 traceable_chunks
  -> 预览
  -> 确认后提交 LightRAG
```

优点：

- 实现最快。
- 产品层完全可控。
- 容易做 UI 预览和人工确认。

缺点：

- 这是当前问题的主要来源。
- 产品层 chunk 不等于 LightRAG 最终 chunk。
- LightRAG 入库后可能再次切分。
- 检索证据不一定能回到预览 chunk。
- 需要长期维护自研 chunk 规则，成本高。

风险：

- 简历、论文、表格、多栏 PDF 都会不断暴露边界问题。
- 为了修单个样例容易写出场景补丁。
- 不符合“上游能力优先接入”的产品方向。

结论：

- 不推荐作为主线。
- 只能作为临时调试工具或对照视图。

### 方案 B：RAG-Anything 完整链路生成解析产物，再交 LightRAG 入库

```text
RAG-Anything process_document_complete / insert_content_list
  -> separate text / image / table / equation
  -> 文本交给 LightRAG
  -> 多模态内容由 RAG-Anything processors 处理
  -> LightRAG 完成索引和检索
```

优点：

- 更符合 RAG-Anything 的设计。
- 多模态解析能力更完整。
- 可以复用 RAG-Anything 对图片、表格、公式的处理经验。
- 产品层不需要自己处理所有 content_list 细节。

缺点：

- 最终文本 chunk 仍然可能由 LightRAG 决定。
- 如果没有 staging 能力，用户确认前不一定能看到最终 chunk。
- 需要确认 RAG-Anything 与 LightRAG 在当前运行方式下的工作区、文档 ID、状态如何对齐。

风险：

- 如果产品层仍然把 content_list 拿出来自己切 chunk，问题会复发。
- 多模态入库结果和 LightRAG 文本 chunk 的来源核验需要额外映射。

适合场景：

- 多模态文档。
- 后续要吸收 RAG-Anything 多模态 processors。
- 解析质量比纯 LightRAG parser 更重要的场景。

结论：

- 推荐作为解析和多模态主线。
- 但最终候选 chunk 仍要与 LightRAG 索引事实源对齐。

### 方案 C：LightRAG 文件 pipeline 直接解析、chunk、索引

```text
上传文件
  -> LightRAG /documents/upload
  -> LightRAG parser
  -> sidecar/provenance
  -> LightRAG chunker
  -> text_chunks/chunks_vdb/KG
  -> query/references
```

优点：

- 预览、入库、检索最容易统一。
- LightRAG 生成的 chunk 就是最终检索 chunk。
- 来源证据、知识库详情、检索结果可以使用同一事实源。
- 图谱能力也在同一链路里。

缺点：

- 需要确认 LightRAG 的文件解析能力是否覆盖当前 PDF/DOCX 场景。
- 对复杂 PDF、多模态内容的解析可能不如 RAG-Anything/MinerU 完整。
- 如果 LightRAG 原生接口上传即入库，难以实现“入库前人工确认最终 chunk”。

风险：

- 如果没有 staging，就只能先入库再查看 chunk，不符合当前产品确认流程。
- 如果 parser 对复杂版面支持不足，原文顺序和表格/图片质量可能仍有问题。

适合场景：

- 文本文档。
- 结构相对简单的 PDF。
- 需要快速统一检索证据事实源的 MVP 场景。

结论：

- 是最适合作为最终索引事实源的方向。
- 需要补 staging 或临时知识库方案来支持人工确认。

### 方案 D：RAG-Anything/MinerU 解析 + LightRAG chunker 生成 staging chunks

```text
RAG-Anything/MinerU 解析
  -> content_list / markdown / page text / assets / provenance
  -> 转换为 LightRAG 可理解的输入或 sidecar
  -> 调用 LightRAG chunker
  -> 生成 staging chunks
  -> 产品层预览
  -> 用户确认
  -> 同一批 chunks 正式索引
```

优点：

- 解析质量利用 RAG-Anything/MinerU。
- 最终 chunk 利用 LightRAG。
- 预览 chunk 与入库 chunk 可以一致。
- 原文、chunk、检索证据有机会真正闭环。
- 最符合产品目标。

缺点：

- 工程复杂度最高。
- 需要明确 LightRAG chunker 是否能独立调用。
- 需要设计 staging 存储结构。
- 需要处理 sidecar/provenance 的转换。

风险：

- 如果强行调用 LightRAG 内部实现，后续升级上游可能破坏接口。
- 如果转换 sidecar 做错，仍然会出现原文和 chunk 对不上。
- 开发周期比直接调用 `/documents/upload` 更长。

适合场景：

- 产品明确要求“确认入库前看到最终 chunk”。
- PDF 解析质量需要 RAG-Anything/MinerU。
- 检索来源核验必须准确。

结论：

- 推荐作为目标架构。
- 但需要先做可行性验证，不应直接大规模改造。

### 方案 E：临时知识库预索引，确认后迁移或重建正式索引

```text
上传文件
  -> LightRAG 临时工作区/临时知识库索引
  -> 读取最终 chunks 给用户预览
  -> 用户确认
  -> 将文件在正式知识库重新索引，或迁移临时索引
```

优点：

- 不需要拆 LightRAG 内部 chunker。
- 可以拿到真实 LightRAG chunk。
- 能满足“入库前查看最终 chunk”的体验。

缺点：

- 可能重复消耗解析、embedding、LLM token。
- 临时索引清理复杂。
- 如果确认后重新索引，最终 chunk 仍可能因参数/版本不同而有差异。
- 如果迁移索引，需要理解 LightRAG 存储结构。

风险：

- 成本高。
- 临时知识库污染和清理失败会导致数据混乱。
- 用户等待时间更长。

适合场景：

- MVP 快速验证 LightRAG 最终 chunk 预览。
- 暂时无法拆分 LightRAG chunker。

结论：

- 可以作为过渡方案。
- 不适合作为长期正式架构。

## 6. 推荐路线

推荐分两阶段走。

### 阶段一：短期收口

目标是先停止产品层自研 chunk 继续扩大问题。

建议：

- RAG-Anything/MinerU 继续负责解析和画像。
- 解析预览中明确区分：
  - 上游解析文本。
  - 上游结构化产物。
  - 最终入库 chunk。
- 如果暂时拿不到最终入库 chunk，就不要把产品层 chunk 包装成最终 chunk。
- 确认入库优先走 LightRAG 原生文件 pipeline 或 RAG-Anything 完整入库链路。
- 知识库详情和检索来源以 LightRAG 最终 chunk 为准。

短期可接受的产品体验：

- 入库前先确认解析质量。
- 入库后展示最终 LightRAG chunk。
- 明确提示“最终 chunk 由 LightRAG 入库后生成”。

短期不可接受：

- 继续展示产品层 traceable chunk，却声称它是最终入库 chunk。
- 继续把产品层 chunk 作为多段 texts 提交给 LightRAG。

### 阶段二：目标架构

目标是实现入库前最终 chunk 预览。

建议：

- 采用方案 D：RAG-Anything/MinerU 解析 + LightRAG chunker staging。
- 产品层建立 staging document / staging chunk。
- 用户确认后，同一批 staging chunks 进入正式索引。
- 如果 LightRAG 不支持直接索引预切 chunks，则评估方案 E 临时知识库。

## 7. 原文阅读视图设计

用户不关心 block。

中栏应展示：

- 按页还原文本。
- 页码分隔。
- 连续阅读体验。
- 重要内容完整。
- 不展示 block id、bbox、source id。

后台可以保留：

- page number。
- text span。
- source block id。
- bbox。
- content_list item index。

交互：

- 鼠标悬停 chunk：原文范围浅色高亮。
- 点击 chunk：原文范围固定高亮并滚动到对应位置。
- 一个 chunk 对应多个原文范围时，同时高亮多个范围。
- 找不到来源位置时，显示“来源位置缺失”，不做假高亮。

验收样例：

- 简历 PDF 中 `2023.02-2024.01 / 零信任-环境感知项目集` 必须出现在其正文之前。
- “相关技能”“教育经历”“项目经历”等关键段落必须完整展示。
- 该样例只是阅读顺序验收，不允许写专项硬编码。

## 8. 知识库详情链路

知识库详情只展示已入库文档。

文档详情应展示：

- 文档名称。
- 文档状态。
- 文件类型。
- 文件大小。
- 最后处理时间。
- LightRAG 最终 chunk 数。
- 入库任务状态。
- 查看 chunk 详情按钮。

chunk 详情弹窗：

- 左侧：按页还原原文阅读视图。
- 右侧：LightRAG 最终 chunk。
- 点击 chunk，高亮原文。
- 不展示调试字段。
- 表格、图片、公式来源默认折叠。

## 9. 检索问答链路

检索页流程：

```text
用户选择知识库
  -> 输入问题
  -> 选择检索模式
  -> 选择证据数量
  -> Product API 调用 LightRAG query/query data
  -> 可选 rerank
  -> LLM 基于证据生成答案
  -> 前端展示答案和证据
```

检索模式说明：

- naive：基础向量检索，适合简单文本问题。
- local：偏实体局部关系，适合围绕具体概念追问。
- global：偏全局关系，适合总结性问题。
- hybrid/mix：综合向量、关键词、图谱或多策略，作为默认推荐。

来源核验视图：

- 答案中哪一句用了该证据。
- 命中的最终 chunk。
- chunk 在原文阅读视图中的上下文位置和高亮。

不应展示：

- 调试用 block 列表。
- 无解释意义的 source id。
- 与答案无绑定关系的长原文堆叠。
- 两套引用编号。

## 10. 图谱、rerank、VLM 的位置

### 图谱

图谱能力来自 LightRAG。

短期：

- 直接复用 LightRAG 图谱能力做验证。
- 产品侧增加图谱入口。

中期：

- 产品化图谱视图。
- 支持从答案、文档、实体跳转到图谱。

### rerank

rerank 用于检索结果排序增强。

模型：

- `qwen3-rerank`
- 使用 embedding/rerank 专用 key。

注意：

- rerank 不能修复错误 chunk。
- rerank 不负责改写事实。
- rerank 接在 LightRAG 召回之后。

### VLM

VLM 用于图片理解。

用途：

- 图片 caption。
- 扫描件或图文混排补充理解。
- 图表内容解释。
- 来源核验中展示图片语义。

注意：

- VLM 不应先于主链路接入。
- 先把文本解析、chunk、入库、检索闭环做对。

## 11. 用量审计链路

必须记录以下调用：

| 类型 | 示例 |
|---|---|
| parse | RAG-Anything / MinerU 解析 |
| embedding | 文档入库、query embedding |
| llm_extract | LightRAG 抽取实体/关系 |
| llm_answer | 问答生成 |
| rerank | qwen3-rerank |
| vlm | 图片理解 |

用量明细应包括：

- 时间。
- 知识库。
- 文档。
- 操作类型。
- 模型。
- input token。
- output token。
- cache hit/miss。
- 调用耗时。
- 调用状态。
- 错误信息。

页面要求：

- 调用明细固定高度，内部滚动。
- 不因明细过多撑长页面。
- 支持按知识库、文档、操作类型筛选。
- 能定位异常 token 消耗来源。

## 12. 关键决策点

后续实施前必须确认以下问题：

1. LightRAG 是否支持只生成 chunk、不正式索引。
2. LightRAG chunker 是否可以稳定作为内部库调用。
3. LightRAG 是否支持导入预切 chunks 并保持 provenance。
4. RAG-Anything `insert_content_list()` 与当前产品知识库、文档 ID、任务状态如何对齐。
5. 如果采用临时知识库预索引，如何控制成本和清理。
6. 按页原文视图应优先使用 MinerU markdown，还是 content_list 转换结果。
7. 表格、图片、公式在最终 chunk 和来源核验中如何展示。

## 13. 推荐实施顺序

### 第一阶段：链路事实源收口

- 停止把产品层 traceable chunk 当最终 chunk。
- 明确解析预览和最终 chunk 的区别。
- 知识库详情只展示 LightRAG 最终 chunk。
- 检索来源只使用 LightRAG 返回来源。

### 第二阶段：按页原文阅读视图

- 用上游解析结果生成稳定按页文本。
- 不展示 block。
- 建立 span/page 映射。
- 完成 chunk 点击高亮。

### 第三阶段：最终候选 chunk staging

- 验证 LightRAG chunker 可拆分性。
- 设计 staging chunk 表。
- 预览最终候选 chunk。
- 确认后复用同一事实源入库。

### 第四阶段：检索来源核验

- 答案句子与证据绑定。
- 证据与最终 chunk 绑定。
- chunk 与原文上下文绑定。

### 第五阶段：增强能力

- 接入 rerank。
- 接入 LightRAG 图谱。
- 接入 VLM。
- 完善用量审计。

## 14. 本阶段验收标准

本阶段不是验收 UI 美观，而是验收主链路是否正确。

必须满足：

- 上传后能看到基础检测和上游画像字段。
- 解析预览中中栏为按页文本阅读视图。
- 右栏 chunk 明确是最终候选 chunk，或明确标注不是最终 chunk。
- 不再展示 block 调试卡片。
- 简历 PDF 关键内容不丢失、不乱序。
- 点击 chunk 能高亮原文位置。
- 确认入库后，知识库详情展示 LightRAG 最终 chunk。
- 检索答案引用能追到最终 chunk。
- 来源核验能追到原文上下文。
- 没有产品层自研 chunk 被包装成上游事实。
