# 单文档入库主流程设计

日期: 2026-06-22

## 目标

本阶段把现有“文档解析”和“入库索引”两个 POC 页面收敛为一个面向普通用户的单文档入库主流程:

```text
上传文件
  -> 文件画像分析
  -> 推荐唯一最佳解析/入库方案
  -> 人工点击解析预览
  -> 展示原文、source blocks、traceable chunks 和质量信息
  -> 人工确认入库
  -> 执行 LightRAG 索引
  -> 展示索引进度与耗时
  -> 检索引用回溯到原文/chunk/表格来源
```

这条链路是产品主入口。现有“文档解析”“入库索引”“检索调试”页面保留为高级调试入口，但普通用户不应再被要求理解 parser、parse_method、quick/full 等技术参数。

## 硬约束

- 不做自动 fallback。文件画像阶段给出唯一推荐方案；推荐方案解析失败时暴露错误并修复根因，不静默改用其他解析器。
- 入库必须人工确认。解析和 chunk 验收完成前，不写入 LightRAG 索引。
- 同一知识库下重复文件必须提示已上传。用户确认覆盖后，替换旧版本的文档记录、source blocks、chunks 和索引。
- 表格必须作为结构化 table block 保留。检索引用命中表格时，前端展示表格来源和表格视图，不把表格只降级成 markdown 文本。
- 图片第一阶段只做来源追溯、caption/OCR 文本和原文位置展示，不做完整图片语义检索。
- 暂不做批量上传和权限系统，但数据结构和 API 预留 `batch_id`、`workspace_id`、`owner_id`。
- 所有长任务必须展示阶段、状态、耗时和错误原因。

## 用户视角流程

### 1. 上传文件

用户在“文档入库向导”页面选择一个文件。第一阶段只支持单文件。

系统立即创建上传会话，保存原始文件，并计算:

- 文件名、扩展名、MIME 类型、大小
- 内容 hash
- 所属知识库
- 上传时间
- 预留字段: `workspace_id`、`owner_id`、`batch_id`

如果当前知识库中已存在相同 `content_hash` 或同名同源文件，页面显示重复提示:

```text
该文件已上传。可以查看旧版本，或确认覆盖后重新解析入库。
```

未确认覆盖前，不启动解析，不创建新索引。

### 2. 文件画像分析

系统对文件做轻量画像，生成可解释的推荐方案。

画像字段:

- `file_type`: pdf/docx/txt/md/image/unknown
- `page_count`
- `has_text_layer`
- `is_scanned_likely`
- `table_density`: none/low/medium/high
- `image_count`
- `equation_likely`
- `language`
- `file_size_bytes`
- `duplicate_state`: none/hash_match/name_match
- `estimated_parse_seconds`
- `estimated_index_seconds`

画像分析只决定推荐方案，不做正式解析。

### 3. 推荐唯一最佳方案

推荐结果必须可解释:

```json
{
  "parser": "mineru",
  "parse_method": "auto",
  "indexing_mode": "quick",
  "reason": [
    "PDF has text layer",
    "table density is medium",
    "not likely scanned",
    "MinerU pipeline is configured"
  ],
  "risk_flags": [
    "table-rich document; verify table blocks before indexing"
  ]
}
```

推荐策略第一版:

| 文件画像 | 推荐解析器 | 推荐方式 | 入库模式 |
| --- | --- | --- | --- |
| PDF，有文本层，非扫描件 | MinerU | auto | quick |
| PDF，疑似扫描件 | MinerU | ocr | quick |
| PDF，表格/公式较多 | MinerU | auto | full |
| DOCX/PPTX/HTML | Docling | auto | quick |
| TXT/MD | plain text | txt | quick |
| 图片 | MinerU | ocr | quick |

当前环境已优先跑通 MinerU pipeline。Docling、PaddleOCR 可以作为后续能力，但不参与本阶段自动 fallback。

### 4. 解析预览

用户点击“解析预览”后，系统使用推荐方案执行解析，产出统一中间层:

```text
source_document
  -> source_pages
  -> source_blocks
  -> traceable_chunks
```

解析成功后页面展示:

- 原文预览: PDF 页视图或文本视图
- source block 列表和统计
- traceable chunk 列表
- block 类型统计: text/table/image/equation/header/footer/page_number
- 质量提示: 空块、疑似页眉页脚、疑似乱码、过短 chunk、过长 chunk、无来源 chunk
- 耗时: 上传耗时、画像耗时、解析耗时、chunk 生成耗时

解析失败时:

- 文档进入 `parse_failed`
- 任务记录 `stage=parse`
- 显示推荐方案、失败阶段、错误摘要、完整 task id
- 不自动切换解析器
- 不允许确认入库

### 5. 原文和 chunk 双向验收

验收界面采用左右协同:

```text
左侧: 原文预览
右侧: traceable chunk 列表
下方/侧栏: source block / table / image 详情
```

交互要求:

- 点击 chunk: 原文跳到对应页，并高亮该 chunk 的来源 block/bbox。
- 点击原文 block: chunk 列表滚动到包含该 block 的 chunk，并高亮。
- 鼠标悬停 chunk: 原文临时高亮来源区域。
- 鼠标悬停原文 block: chunk 列表临时高亮相关 chunk。
- 表格 block: 展示结构化表格视图，保留行列和单元格文本。
- 图片 block: 展示图片区域、caption/OCR 文本、页码和 bbox。

第一版可先用 `page_idx + block_id` 实现稳定联动；有 bbox 的 PDF 再做区域高亮。没有 bbox 的文本文件用 block 行号/段落位置高亮。

### 6. 人工确认入库

只有满足以下条件时按钮可用:

- 解析任务成功
- 至少生成 1 个 traceable chunk
- 所有 chunk 都有 source block 映射
- 没有阻断级质量错误

用户点击“确认入库”后，系统把确认后的 chunks 和来源元数据提交给索引流程。入库对象是“验收后的 chunk”，不是重新上传原始文件给另一条不可追溯链路。

如果用户上传重复文件并确认覆盖:

- 旧文档状态标记为 `superseded` 或直接被当前版本替换
- 旧 source blocks、chunks、assets 从产品库删除或归档
- 旧 LightRAG 索引需要清理或重建
- 新版本索引成功后成为当前有效版本

第一版如果 LightRAG 无法精确删除单文档索引，覆盖策略固定降级为“重建当前知识库 workspace”。只把旧文档标记为不可见不能满足覆盖语义，因为旧索引仍可能被召回。

### 7. 索引进度与耗时

确认入库后进入索引任务:

```text
index_queued
  -> index_submitting
  -> lightrag_processing
  -> index_completed
```

页面展示:

- 当前阶段
- 状态文案
- 已耗时
- 最近更新时间
- LightRAG pipeline busy 状态
- 错误原因

不展示虚假的百分比。只有上游能提供真实进度时才展示百分比。

### 8. 检索验收和引用回溯

索引完成后，页面提供“检索验收”入口。

检索答案引用必须包含:

- `document_id`
- `chunk_id`
- `source_block_ids`
- `page_idx`
- `source_type`: text/table/image/equation
- `snippet`
- `score`
- `asset_id`，表格/图片/公式存在时使用

点击引用时:

- text 引用: 打开原文页并高亮文本来源 block。
- table 引用: 打开表格来源视图，展示结构化表格，并在原文页高亮表格区域。
- image 引用: 打开图片来源位置、caption/OCR 文本和上下文，不承诺图片语义检索。
- chunk 引用: 同时展示 chunk 文本和来源 block。

## 后端设计

### 数据模型

本阶段在现有 SQLite store 上补齐以下业务对象。

#### documents

新增或补齐字段:

- `workspace_id`: 预留，默认 `default`
- `owner_id`: 预留，可为空
- `batch_id`: 预留，可为空
- `knowledge_base_id`
- `document_id`
- `original_filename`
- `stored_path`
- `mime_type`
- `file_ext`
- `file_size_bytes`
- `content_hash`
- `version`
- `supersedes_document_id`
- `status`
- `profile_json`
- `recommendation_json`
- `last_task_id`
- `error_stage`
- `error_message`
- `uploaded_at`
- `updated_at`

#### document_profiles

保存文件画像:

- `document_id`
- `file_type`
- `page_count`
- `has_text_layer`
- `is_scanned_likely`
- `table_density`
- `image_count`
- `equation_likely`
- `language`
- `estimated_parse_seconds`
- `estimated_index_seconds`
- `risk_flags_json`
- `created_at`

#### source_blocks

统一解析后的原文来源块:

- `id`
- `document_id`
- `block_index`
- `page_idx`
- `block_type`: text/table/image/equation/header/footer/page_number
- `text`
- `bbox_json`
- `asset_id`
- `parent_block_id`
- `section_path`
- `raw_json`

#### document_assets

表格、图片、公式等非纯文本资产:

- `id`
- `document_id`
- `asset_type`: table/image/equation
- `page_idx`
- `bbox_json`
- `caption`
- `ocr_text`
- `table_json`
- `stored_path`
- `raw_json`

表格的 `table_json` 至少包含:

```json
{
  "rows": [
    [{"text": "A", "rowspan": 1, "colspan": 1}]
  ],
  "headers": [],
  "source_block_id": "block-1"
}
```

#### traceable_chunks

产品侧可验收和可引用的 chunk:

- `id`
- `document_id`
- `knowledge_base_id`
- `chunk_index`
- `text`
- `char_count`
- `token_estimate`
- `source_type`: text/table/image/equation/mixed
- `source_block_ids_json`
- `page_start`
- `page_end`
- `bbox_list_json`
- `asset_ids_json`
- `quality_flags_json`
- `created_at`

#### ingestion_tasks

长任务状态:

- `id`
- `knowledge_base_id`
- `document_id`
- `task_type`: profile/parse/chunk/index/replace
- `stage`
- `status`: queued/running/succeeded/failed/cancelled
- `message`
- `error_stage`
- `error_message`
- `started_at`
- `updated_at`
- `finished_at`
- `elapsed_seconds`

### API

#### 上传和画像

`POST /v1/knowledge-bases/{kb}/ingestion/uploads`

请求: multipart file

响应:

```json
{
  "document_id": "doc-...",
  "duplicate": false,
  "duplicate_document_id": null,
  "profile": {},
  "recommendation": {},
  "task": {}
}
```

重复文件时:

```json
{
  "duplicate": true,
  "duplicate_reason": "content_hash_match",
  "duplicate_document_id": "doc-old",
  "message": "该文件已上传，确认覆盖后才会重新解析入库。"
}
```

#### 解析预览

`POST /v1/knowledge-bases/{kb}/documents/{document_id}/parse-preview`

行为:

- 使用推荐方案解析
- 生成 source blocks、assets、traceable chunks
- 不入库索引

响应返回任务和摘要，前端轮询详情接口。

#### 入库确认

`POST /v1/knowledge-bases/{kb}/documents/{document_id}/confirm-index`

请求:

```json
{
  "replace_existing": true
}
```

行为:

- 校验解析和 chunk 状态
- 校验人工确认
- 提交 LightRAG 索引
- 记录索引任务

#### 详情和预览

- `GET /v1/knowledge-bases/{kb}/documents/{document_id}/profile`
- `GET /v1/knowledge-bases/{kb}/documents/{document_id}/source-blocks`
- `GET /v1/knowledge-bases/{kb}/documents/{document_id}/chunks`
- `GET /v1/knowledge-bases/{kb}/documents/{document_id}/assets/{asset_id}`
- `GET /v1/knowledge-bases/{kb}/documents/{document_id}/tasks`

#### 引用回溯

`GET /v1/knowledge-bases/{kb}/citations/{citation_id}/source`

返回:

```json
{
  "citation_id": "cite-1",
  "document_id": "doc-1",
  "chunk": {},
  "source_blocks": [],
  "assets": [],
  "preview": {
    "page_idx": 0,
    "highlight_block_ids": ["block-1"],
    "highlight_bbox": []
  }
}
```

### 文件画像策略

第一版实现保守画像:

- PDF 页数和文本层: 使用本地 PDF 工具读取 metadata 和抽样文本。
- 扫描件判断: 抽样页文本很少且图像占比高时标记为疑似扫描件。
- 表格密度: MinerU 解析前无法完全准确时，先用 PDF 文本中的表格线索、页面布局和抽样检测估计；解析后用实际 table block 修正。
- 语言: 优先从抽样文本检测。
- 耗时估计: 基于页数、扫描件标记、表格密度给区间估计。

画像不是质量判断的最终依据，最终质量以解析预览和 chunk 验收为准。

### Chunk 生成策略

第一版不做复杂调优，但必须保证 traceability:

- 从 source blocks 生成 chunk。
- 每个 chunk 必须有 `source_block_ids`。
- 页眉、页脚、页码默认不进入 chunk，但保留 source block 供验收。
- table block 可以单独成为 table chunk，chunk text 用于检索摘要，table_json 用于展示来源。
- image block 第一版只在有 caption/OCR 文本时生成 image chunk；否则仅作为 asset 保留。
- 长 text block 可拆分，但拆分后的 chunk 仍引用同一个 source block，并记录局部 offset 或 bbox 能力缺失。

## 前端设计

### 页面结构

新增主页面: `DocumentIngestionWizardPage`

左侧导航建议新增“文档入库”，作为普通用户主入口。现有:

- 文档解析
- 入库索引
- 检索调试

保留为高级调试入口，可放在“高级工具”分组或后续折叠。

### 向导步骤

1. 上传文件
   - 文件选择
   - 当前知识库
   - 重复文件提示
   - 覆盖确认

2. 文件画像和推荐方案
   - 文件类型、页数、文本层、扫描件判断、表格密度、图片数
   - 推荐解析器、解析方式、入库模式
   - 推荐理由和风险提示
   - 预计解析耗时和预计索引耗时
   - “开始解析预览”按钮

3. 解析预览和 chunk 验收
   - 原文预览
   - source block 图层
   - chunk 列表
   - 表格/图片/公式详情
   - 质量摘要
   - “确认入库”按钮

4. 索引进度
   - 任务阶段
   - 已耗时
   - LightRAG pipeline 状态
   - 错误原因

5. 检索验收
   - 问题输入
   - 答案
   - 引用列表
   - 点击引用回到原文/chunk/table/image 来源

### 视觉和交互要求

- 操作区必须按步骤组织，避免把所有测试功能堆在一个页面。
- 默认只展示推荐方案，不暴露 parser 技术选择；高级参数折叠展示。
- 长任务状态必须持续显示“当前阶段 + 已耗时”，没有任务时不显示等待秒数。
- 中文文案面向业务用户，不直接暴露英文状态码作为主文本。
- 表格来源用表格组件展示，不用纯 markdown 字符串承担最终证据展示。

## 子智能体分工

沿用 `docs/subagents.md` 的固定长期角色，不新增临时角色。

### 产品前端负责人

负责:

- `apps/web` 中的“文档入库向导”页面。
- 原文/chunk 双向验收交互。
- 表格和图片来源展示。
- 中文状态文案、任务耗时展示。
- 前端 API client 和页面契约测试。

不得直接修改 `apps/api` 业务实现。

### 后端/API 与 RAG 编排负责人

负责:

- 文件上传、重复检测、覆盖策略。
- 文件画像和推荐策略。
- source blocks、assets、traceable chunks 数据模型。
- parse-preview、confirm-index、citation source API。
- MinerU/RAG-Anything 到统一中间层的转换。
- LightRAG 索引提交和任务状态。
- 后端单元测试。

不得修改 `apps/web` 页面和样式。

### 测试与验收负责人

负责:

- 测试矩阵。
- 后端 API 测试。
- 前端流程测试。
- 端到端人工验收脚本。
- 使用 `I:\codex\本地RAG\联合治疗-共识推荐+参考文献` 下的 PDF 做验收样本。
- 验证上传、画像、解析预览、chunk/原文映射、确认入库、检索引用回溯。

### 上游能力顾问

负责只读调研:

- LightRAG 如何接收文本/chunk、pipeline 状态和索引限制。
- RAG-Anything/MinerU content_list 的 block/table/image 字段。
- LightRAG WebUI 可借鉴的文档/引用交互，不迁移上游 UI。
- 优先使用已有 CodeGraph 索引，不全量重复读上游代码。

## 错误处理

| 阶段 | 失败处理 |
| --- | --- |
| 上传 | 显示文件保存失败原因，不创建后续任务 |
| 画像 | 显示画像失败，允许重新分析，不允许解析 |
| 解析 | 显示推荐方案和解析错误，不 fallback，不允许入库 |
| chunk 生成 | 显示 chunk 生成错误，不允许入库 |
| 人工确认 | 校验失败时显示缺失条件 |
| 索引 | 显示 LightRAG 提交/处理错误，保留已解析产物 |
| 引用回溯 | 引用缺少来源时显示“来源映射缺失”，不伪造高亮 |

## 测试设计

### 后端单元测试

- 上传相同 hash 文件返回重复提示。
- 覆盖确认后旧版本不再作为当前文档展示。
- 文件画像对 PDF/TXT/扫描疑似样本给出唯一推荐方案。
- parse-preview 成功后生成 source blocks、assets、traceable chunks。
- 每个 chunk 至少有一个 source block。
- table block 生成 table asset，并能通过 citation source API 返回。
- confirm-index 在未解析成功时拒绝入库。
- confirm-index 在无 traceable chunks 时拒绝入库。
- 索引任务记录 elapsed_seconds、stage、status、error_message。

### 前端测试

- 上传后展示画像和唯一推荐方案。
- 重复文件展示已上传提示和覆盖确认入口。
- 点击解析预览后展示 source blocks 和 chunks。
- 点击 chunk 后原文区域高亮对应来源。
- 点击原文 block 后 chunk 列表高亮对应 chunk。
- 未解析成功前“确认入库”不可用。
- 入库任务展示阶段和已耗时。
- 表格引用点击后展示表格视图。

### 端到端验收

样本:

- `I:\codex\本地RAG\联合治疗-共识推荐+参考文献` 下的 PDF。

路径:

1. 启动 Product API、LightRAG 和 Web。
2. 进入“文档入库”。
3. 上传单个 PDF。
4. 查看文件画像和推荐方案。
5. 点击“解析预览”。
6. 确认 source blocks 和 traceable chunks 存在。
7. 点击一个 chunk，检查原文定位。
8. 如果存在表格，检查表格 block 和表格视图。
9. 点击“确认入库”。
10. 等待索引完成，检查已耗时和阶段状态。
11. 提问文档相关问题。
12. 点击引用，回溯到 chunk/source block/table 来源。

## 阶段出口标准

- 有本设计文档和实施计划。
- Web 上存在“文档入库”主流程页面。
- 上传 PDF 后能看到文件画像和唯一推荐方案。
- 推荐方案不会自动 fallback。
- MinerU 解析后能看到 source blocks 和 traceable chunks。
- 每个 chunk 至少能追溯到页码和 source block。
- 入库必须人工确认。
- 重复文件会提示已上传，确认后覆盖旧版本。
- 表格以结构化 table block/asset 保存，并可在引用来源中展示。
- 图片至少保留来源位置、caption/OCR 文本和 source block。
- 索引任务展示阶段、状态、耗时和错误原因。
- 入库完成后能检索，并能看到引用来源。
- 后端测试、前端测试和端到端验收通过。

## 非目标

- 不做批量上传。
- 不做权限系统。
- 不做完整图片语义检索。
- 不做复杂人工编辑 chunk。
- 不做自动 fallback。
- 不迁移 LightRAG 或 RAG-Anything 的整套 WebUI。
- 不在本阶段完成完整自有索引替代。
