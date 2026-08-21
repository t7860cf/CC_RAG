# RAG Fusion 当前进度与阶段切换记录

> 历史状态说明：本文记录 2026-07-06 的阶段切换快照，当前权威判断入口为 `handoff/CURRENT_PRODUCT_HANDOFF.md`。

记录日期：2026-07-06

本文是当前项目判断入口。早期阶段计划、问题台账、差异报告中与本文冲突的判断，以本文为准；旧文档仅作为历史排查记录。

## 当前阶段结论

阶段一可以按 PDF 主链路功能性收口，进入阶段二。

当前阶段切换口径：

```text
阶段一：PDF 入库链路事实源切换，功能性收口。
阶段二：来源核验与资产展示，开始实施。
```

这里的“阶段一收口”不是指所有文档类型、所有来源核验、所有检索质量都完成，而是指阶段一原目标已经达到可进入下一阶段的程度：

- 正式入库 final chunk 事实源来自 LightRAG pipeline。
- 知识库管理页读取 LightRAG final chunks，不把解析预览块当最终 chunk。
- 产品层不再用 preview/traceable chunks 作为正式入库输入。
- 已用 3 篇 PDF 做当前运行库复核，PDF 主链路可跑通。

## 四阶段边界

当前路线仍按 2026-07-01 四阶段推进：

1. 阶段一：入库链路事实源切换。
2. 阶段二：来源核验与资产展示。
3. 阶段三：LightRAG 检索能力补齐。
4. 阶段四：产品化收口与用量审计。

职责边界：

- RAG-Anything / MinerU：文档解析、多模态结构、content_list、assets。
- LightRAG：sidecar、final chunks、索引、图谱、检索、references。
- 产品层：流程编排、状态、adapter 落库、来源展示、参数规划、用量审计。

禁止方向：

- 不在产品层重写最终 chunk 规则。
- 不把解析预览 chunk 当 final chunk。
- 不为单个样本文档写特殊规则。
- 不把 `<table>`、`<drawing>`、raw_json、bbox、source block id 等内部字段直接展示给普通用户。
- 不绕开 LightRAG 自造检索和引用事实。

## 阶段一当前事实

当前运行库位于：

```text
J:\IP\codex\本地RAG\rag-fusion-platform\runtime\rag_fusion.sqlite3
```

当前复核样本：

| 知识库 | 文档 | 状态 | final chunks | source 映射 | 当前判断 |
| --- | --- | ---: | ---: | --- | --- |
| 医学 | `Maturi RK. JAMA Ophthalmol. 2018.pdf` | indexed | 38 | API 每个 chunk 都有产品 `source_block_ids` | PDF 主链路通过；table/drawing 展示转阶段二 |
| cc002 | `蔡峰_AI项目经理_产品项目复合版cs.pdf` | indexed | 25 | API 每个 chunk 都有产品 `source_block_ids` | 简历末尾截断已排除 |
| 安全沙箱 | `北信源动态访问控制系统-环境感知分析V3.0_产品简介.pdf` | indexed | 13 | API 每个 chunk 都有产品 `source_block_ids` | 原文末句已确认正常 |
| 安全沙箱 | `北信源内网安全管理系统V8.1-安全沙箱功能-详细使用手册-20250815.docx` | failed | 0 | 无 | 缺 LibreOffice，转阶段二/部署依赖项 |

阶段一历史问题的当前状态：

| 历史问题 | 当前状态 | 当前口径 |
| --- | --- | --- |
| final chunk 数量塌缩到 4/5 个 | 当前未复现 | 不作为阶段一遗留阻塞 |
| 简历末尾技能列表截断 | 当前已排除 | 不作为阶段一遗留阻塞 |
| 医学论文正文错序 / Key Points 污染正文 | 当前已通过产品链路验证 | 不作为阶段一遗留阻塞 |
| 安全沙箱 PDF 最后一段疑似截断 | 原文确认本来如此 | 不作为阶段一遗留阻塞 |
| 知识库 chunk 详情缺失 | 当前 API 可返回 final chunks | 不作为阶段一遗留阻塞 |

## 阶段一非阻塞遗留

以下问题已记录，但不阻塞进入阶段二：

1. 入库状态提示文案不准确。
   - 现象：任务已 `succeeded/index_completed`，message 仍写 `background indexing is still running`。
   - 影响：误导用户判断，但不影响已入库数据。
   - 处理阶段：阶段二或阶段四顺手修。

2. 解析预览块数和 final chunk 数需要更明确说明。
   - 现象：解析预览块数与 LightRAG final chunk 数不同。
   - 当前口径：这是预览事实源和 final chunk 事实源不同导致，不等于内容丢失。
   - 处理阶段：阶段二/四做页面文案和信息架构收口。

3. DOCX 不能入库。
   - 现象：`LibreOffice command 'soffice' not found`。
   - 当前口径：Office 转换环境依赖问题，不是 PDF 主链路问题。
   - 处理阶段：阶段二/部署依赖项；安装并配置 LibreOffice 后单独验收。

4. raw `<table>` / `<drawing>` 出现在 final chunk 内容中。
   - 当前口径：这是 LightRAG sidecar 的多模态占位符设计，不是 chunk 塌缩、正文错序或文本截断。
   - 处理阶段：阶段二来源核验与资产展示。

## 阶段二已知问题

阶段二主题：来源核验与资产展示。

当前必须处理的问题：

1. 来源核验闭环还没有产品化。
   - 要固定为：

     ```text
     answer citation
       -> LightRAG reference / final chunk
       -> final_chunk.sidecar.refs
       -> blocks.jsonl / product source_blocks
       -> source text / table / drawing / image asset
       -> 原文页 / 上下文 / 资产区域
     ```

2. raw `<table>` 不应裸露给用户。
   - 医学 PDF final chunks 中仍可见 raw table 内容。
   - 表格应来自 sidecar `tables.json` 或产品 `document_assets`，在来源核验中渲染为可读表格或表格摘要。

3. raw `<drawing>` 不应裸露给用户。
   - 医学 PDF 和简历 PDF final chunks 中仍可见 raw drawing 占位符。
   - drawing/image 应展示为资产卡片、缩略图、caption/OCR/VLM 描述，或原文页 bbox 区域。

4. 原文页定位与上下文高亮需要产品化。
   - 上游 `positions` 可提供 page/bbox。
   - 风险：bbox 多数是 block 级，不一定精确到答案句。
   - 阶段二先做 block 级高亮和上下文阅读，不承诺句子级 bbox 精度。

5. DOCX 环境依赖需要处理。
   - 安装 LibreOffice。
   - 配置 `soffice` 可执行文件路径。
   - 用 DOCX 样本重新跑上传、解析、入库、final chunk、来源核验。

## 阶段二解决方案

### 后端

1. 读取 LightRAG final chunk。
   - 以 LightRAG workspace storage 中的 `kv_store_text_chunks.json` 为 final chunk 事实源。
   - 保留 `lightrag_source_block_ids` 作为上游 provenance。
   - 映射到产品 `source_block_ids` 作为 UI 和权限层入口。

2. 建立 sidecar provenance adapter。
   - 读取 LightRAG sidecar：
     - `blocks.jsonl`
     - `tables.json`
     - `drawings.json`
     - `equations.json`
     - assets 目录
   - 建立：

     ```text
     sidecar block id -> product source_blocks.id
     table/drawing/equation id -> product document_assets.id
     source block -> page/bbox/positions
     ```

3. 完善 citation source API。
   - 输入：answer citation / reference id / final chunk id。
   - 输出：
     - 答案中使用该证据的句子。
     - 命中的 final chunk 原文。
     - 相关 source blocks。
     - 命中 block 前后上下文。
     - table/image/drawing/equation assets。
     - page/bbox 定位信息。
   - 不输出 raw_json、内部 source_block_id、调试错误给普通用户。

4. 不做的事。
   - 不重新切 final chunk。
   - 不重排正文。
   - 不伪造 citation。
   - 不用产品层替代 LightRAG 检索或 answer references。

### 前端

1. 来源核验面板展示三层：
   - 答案句。
   - 命中的 final chunk。
   - 原文页上下文。

2. 表格展示：
   - 渲染结构化表格。
   - 不展示 HTML/table 源码。
   - 表格过大时提供摘要、横向滚动、折叠。

3. 图片 / drawing 展示：
   - 展示资产预览或原文页区域。
   - 展示 caption、OCR/VLM 描述字段。
   - 不展示 `<drawing ...>`。

4. 原文定位：
   - 支持按页查看。
   - 高亮 block bbox。
   - 展示命中 block 前后上下文。

## 阶段二验收标准

阶段二完成时至少满足：

- 每个可展示 citation 都能打开来源核验。
- 每个 citation 能定位到 LightRAG final chunk。
- 每个 final chunk 能通过 `sidecar.refs` 找到至少一个 source block，或明确展示“该引用无可核验来源”而不是伪造证据。
- 来源核验能展示命中 chunk 原文。
- 来源核验能展示 chunk 在原文页/上下文中的位置。
- raw `<table>` 不以源码形式展示给最终用户。
- raw `<drawing>` 不以源码形式展示给最终用户。
- 表格、图片、drawing、equation 能作为资产展示。
- DOCX 在安装 LibreOffice 后能单独跑通或给出明确环境错误。
- 页面不展示 `source mapping missing`、raw_json、内部 bbox/source id 等调试字段。

## 阶段三与阶段四提醒

阶段二不要提前扩大到阶段三、阶段四。

阶段三再处理：

- LightRAG 检索参数补齐。
- query planner / query rewrite。
- rerank 调用和可观测性。
- answer reference 与证据绑定治理。
- 固定问题集检索质量优化。

阶段四再处理：

- 用量审计完整产品化。
- 异常调用治理。
- 知识库和文档生命周期完整收口。
- 图谱页面。
- E2E 自动化验收脚本。

## 当前判断入口

后续讨论阶段状态时优先阅读本文。

旧文档若出现以下说法，应按历史背景理解，不再作为当前判断：

- 阶段一仍因 chunk 塌缩阻塞。
- 阶段一仍因简历末尾截断阻塞。
- 阶段一仍因医学论文正文错序阻塞。
- 阶段一必须先完成完整表格/图片资产展示。
- 阶段一必须先完成 DOCX 入库。

当前唯一口径：

```text
阶段一 PDF 主链路功能性收口。
阶段二开始处理来源核验与资产展示。
DOCX 作为阶段二/部署依赖项处理。
```
