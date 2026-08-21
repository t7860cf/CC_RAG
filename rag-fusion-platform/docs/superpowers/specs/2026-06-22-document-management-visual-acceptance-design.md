# 文档管理与可视化验收设计

**日期：** 2026-06-22

## 目标

让用户能清楚判断一个文档是否已经被系统正确接收、处理、切块、索引，并能在问答结果中看到答案引用来自哪个文档和哪个片段。

本阶段优先解决“后台一直处理中看不懂”和“查询答案不知道依据哪里来”的问题，不扩展到完整生产级文档治理。

## 范围

本阶段做：

- 当前知识库下的文档中心。
- 文档详情页。
- 处理状态、最近任务、失败原因展示。
- chunk 预览，用于人工验收 PDF/DOCX 切块效果。
- 问答结果的引用来源展示。
- 中文前端文案与面向验收的页面结构。

本阶段不做：

- 多用户权限。
- 复杂文档版本管理。
- 批量删除和彻底清理 LightRAG workspace。
- RAG-Anything 多模态 `content_list` 正式接入。
- 图谱中心、评测看板和审计日志。

## 设计原则

- 先让处理过程可见，再扩展处理能力。
- 产品前端只调用自有 API，不直接调用 LightRAG 上游接口。
- 可以借鉴 LightRAG WebUI 的成熟交互，但不迁移整个 React/Vite/Tailwind 前端。
- 不虚构 LightRAG 没有提供的处理百分比。
- chunk 预览先服务验收，不要求与 LightRAG 内部存储完全一致。

## LightRAG WebUI 现有设计参考

上游 LightRAG WebUI 是工具型界面，适合参考交互模式，不适合作为最终产品前端直接迁移。

| LightRAG WebUI 文件 | 可参考内容 | 本阶段处理 |
| --- | --- | --- |
| `src/features/DocumentManager.tsx` | 文档列表、上传、状态筛选 | 借鉴“列表 + 状态 + 操作”的信息组织 |
| `src/components/documents/UploadDocumentsDialog.tsx` | 上传入口与文件选择 | 借鉴上传反馈，不迁移组件 |
| `src/components/documents/PipelineStatusDialog.tsx` | pipeline 状态展示 | 借鉴状态解释，不显示虚构百分比 |
| `src/features/RetrievalView.tsx` | 问答工作台布局 | 借鉴查询和回答区域分离 |
| `src/components/retrieval/ChatMessage.tsx` | 答案消息与引用承载 | 借鉴答案下挂引用的模式 |
| `src/components/retrieval/QuerySettings.tsx` | 查询参数集中管理 | 暂不做复杂查询参数，只保留模式选择 |
| `src/features/GraphViewer.tsx` | 图谱查看 | 本阶段不做 |
| `src/components/ui/*` | Badge、Progress、Tabs、Table 等控件模式 | 只借鉴控件语义，自有轻量实现 |

## 自有产品新设计

自有产品前端以知识库为上下文组织信息。用户进入一个知识库后，应该能完成“上传、等待、查看、提问、核对引用”的闭环。

### 页面结构

1. 知识库工作台
   - 展示当前知识库名称、后端状态、文档数量、最近任务状态。
   - 提供上传入口、文档中心入口、问答工作台入口。

2. 文档中心
   - 列表字段：文件名、类型、大小、处理状态、chunk 数、上传时间、最近更新时间。
   - 状态标签：等待处理、处理中、已完成、失败。
   - 行操作：查看详情、重新查看任务、后续预留删除。

3. 文档详情
   - 顶部展示文件基础信息和最终状态。
   - 中部展示处理阶段：已上传、已提交索引、索引处理中、已完成或失败。
   - 失败时展示失败原因和最近任务 ID。
   - 下方展示 chunk 预览列表。

4. chunk 预览
   - 每个 chunk 显示序号、字符数、文本预览、来源文件。
   - 默认展示前若干条，避免大文档一次性撑爆页面。
   - 支持按关键词在当前文档 chunk 中过滤。

5. 问答工作台
   - 保留当前问题输入与答案展示。
   - 答案下方展示引用面板。
   - 引用面板字段：文档名、片段预览、来源类型、可用时展示相似度或 raw source。

### 中文文案

界面文案以验收和业务理解为目标：

- `queued` / `pending`：等待处理
- `processing`：处理中
- `processed` / `completed`：已完成
- `failed`：处理失败
- pipeline busy：索引服务正在处理
- no chunks：暂无可预览片段

不使用仅面向开发者的英文状态码作为主要展示文本。

## 后端数据设计

现有 SQLite 已保存知识库、文档、任务、查询和引用。本阶段在产品侧补充可视化验收所需的数据。

新增或补充的数据：

- 文档记录补充 `chunk_count`、`last_error`、`processed_at`。
- 新增产品侧 chunk 预览表，至少包含：
  - `id`
  - `knowledge_base_id`
  - `document_id`
  - `chunk_index`
  - `content`
  - `char_count`
  - `source_name`
  - `created_at`

chunk 预览表用于验收和展示，不替代 LightRAG 内部检索索引。短期内它可以来自上传时的本地文本抽取和简单切块；后续接入 RAG-Anything 后，再用 `content_list` 产物替换或增强。

## API 设计

新增知识库级接口：

- `GET /v1/knowledge-bases/{knowledge_base_id}/documents`
  - 返回当前知识库文档列表和摘要状态。

- `GET /v1/knowledge-bases/{knowledge_base_id}/documents/{document_id}`
  - 返回单个文档详情、最近任务、失败原因。

- `GET /v1/knowledge-bases/{knowledge_base_id}/documents/{document_id}/chunks`
  - 返回该文档的 chunk 预览，支持 `limit`、`offset`、`q`。

调整现有查询响应：

- 保持当前问答 API 兼容。
- 在 citations 中尽量补齐 `document_id`、`document_name`、`snippet`。
- 如果 LightRAG raw 结果无法稳定提供片段，则先展示产品侧可匹配的来源文档和 raw source。

## 数据流

### 上传与处理

1. 用户在当前知识库上传 PDF/DOCX/TXT/MD。
2. 产品 API 创建文档记录和上传任务。
3. 产品 API 将文件提交给当前知识库对应的 LightRAG 后端。
4. 产品 API 同步或异步生成产品侧 chunk 预览。
5. 前端轮询知识库级任务和 pipeline 状态。
6. 任务完成后文档状态变为已完成；失败时写入失败原因。

### 查询与引用

1. 用户在当前知识库提问。
2. 产品 API 调用该知识库对应的 LightRAG 后端。
3. 产品 API 保存查询日志和引用记录。
4. 前端展示答案。
5. 前端在答案下方展示引用文档和片段预览。

## 错误处理

- 上传失败：文档保持失败状态，显示失败原因。
- LightRAG 提交失败：任务失败，文档失败，保留原始错误摘要。
- chunk 预览生成失败：不阻断 LightRAG 索引，但文档详情显示“chunk 预览生成失败”。
- 查询引用缺失：答案仍展示，引用面板显示“未返回可展示引用”。
- 状态轮询失败：保留上一次状态，并提示状态刷新失败，不把网络错误判定为任务失败。

## 测试设计

后端测试：

- 文档列表只返回当前知识库文档。
- 文档详情返回状态、最近任务、失败原因。
- chunk 接口按文档和知识库隔离。
- 查询响应中引用字段兼容旧数据。

前端测试：

- 上传成功后文档中心出现新文档。
- 文档状态中文展示正确。
- 文档详情能展示失败原因和 chunk 预览。
- 查询结果能展示引用面板。
- 当前知识库切换后，不显示其他知识库文档和 chunk。

人工验收：

- 使用 `I:\codex\本地RAG\联合治疗-共识推荐+参考文献` 中的 PDF 上传测试。
- 等待处理完成。
- 打开文档详情，检查 chunk 是否可读、是否来自正确文件。
- 提问文档相关问题，检查答案引用是否指向该文件或片段。

## 阶段出口标准

- 用户能在前端完成上传、等待、查看文档详情、查看 chunk、提问、核对引用。
- 文档处理失败时，页面能显示失败原因，不再只表现为一直处理中。
- 新页面和接口均按知识库隔离。
- 不引入 React/Vite/Tailwind 重构，不迁移 LightRAG WebUI 整包。
- 后端单元测试、前端契约测试、JavaScript 语法检查通过。

## 后续扩展

- 用 RAG-Anything `content_list` 替换简单 chunk 预览来源。
- 增加图片、表格、公式片段的可视化展示。
- 增加文档删除和 LightRAG workspace 清理。
- 增加图谱视图和评测看板。
