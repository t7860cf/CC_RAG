# RAG Fusion 产品化工作台设计

日期: 2026-06-22

## 目标

把当前 POC 控制台升级为第一版产品工作台。第一版先跑通完整产品线:

1. RAG-Anything 作为文档解析、多模态 `content_list`、批处理能力来源。
2. LightRAG 作为入库、索引、检索、图谱和状态能力来源。
3. RAG Fusion 自有产品层负责知识库、文档、任务、查询、引用、调试、配置和可视化验收。

本阶段不自研核心 chunk、召回、rerank、图谱写入算法。产品侧已有 `chunk_preview` 只服务于人工验收和可视化检查，不参与 LightRAG 的正式索引与检索召回。

## 上游依据

上游顾问通过 `handoff/codegraph-indexes` 中的 CodeGraph 索引确认:

| 上游项目 | 索引结论 | 当前用途 |
| --- | --- | --- |
| LightRAG | 529 files / 11783 nodes / 35 routes | 文档 API、pipeline 状态、query、graph、health、WebUI 交互参考 |
| RAG-Anything | 49 files / 935 nodes | `parse_document`、`insert_content_list`、batch parser、enhanced markdown、multimodal processors |

CodeGraph CLI 当前可用命令包括 `status`、`query`、`files`、`callers`、`callees`、`impact`、`affected`。`context` 在文档中出现，但当前本地打包 CLI 不支持，后续上游分析应使用已验证命令。

## 现有 LightRAG WebUI 与新设计边界

LightRAG WebUI 是成熟的上游工具界面，适合作为交互参考，不作为最终产品前端直接迁移。

| LightRAG WebUI 能力 | 可参考点 | RAG Fusion 第一版处理 |
| --- | --- | --- |
| `DocumentManager` | 文档列表、上传、状态筛选、pipeline 状态 | 借鉴信息组织；通过自有 `apps/api` 暴露知识库级文档能力 |
| `UploadDocumentsDialog` | 上传反馈、文件选择 | 保留自有静态前端控件，不迁移 React 组件 |
| `PipelineStatusDialog` | busy、queue、扫描、取消等状态解释 | 第一版展示任务和 pipeline 摘要，不虚构进度百分比 |
| `RetrievalView` | 问答区、参数区、结果区分离 | 拆成“检索问答”和“检索调试”两个产品模块 |
| `QuerySettings` | mode、top_k、token budget、rerank、context/prompt 开关 | 第一版保留基础 mode/top_k；高级参数进入后续检索工作台 |
| `GraphViewer` | labels、graph、节点边面板 | 本轮不进 7 模块范围；下一里程碑做只读图谱工作台 |
| `health` 面板 | LLM、embedding、rerank、storage、workspace、parser routing | 映射到“系统配置”的能力源状态 |

新设计不是“复制 LightRAG WebUI”，而是把上游能力包进 RAG Fusion 的产品对象:

```text
KnowledgeBase
  -> Document
  -> ParseTask / IndexTask
  -> Query
  -> Citation
  -> DebugSummary
  -> CapabilityStatus
```

## 第一版页面结构

本轮按 7 个产品模块组织，而不是继续使用单页 POC 测试台:

| 模块 | 主要职责 | 第一版实现方式 |
| --- | --- | --- |
| 首页概览 | 展示产品主线、服务状态、最近任务摘要 | 读取 API health、pipeline/task 状态，汇总到首页 |
| 知识库管理 | 选择和创建知识库 | 复用现有知识库 API 和前端选择器 |
| 文档解析 | 展示 RAG-Anything 接入位 | 显示 `content_list`、enhanced markdown、批处理能力说明和占位状态 |
| 入库索引 | 上传文件、提交文本、观察 LightRAG 入库任务 | 继续通过产品 API 调 LightRAG adapter |
| 检索问答 | 提问、展示答案和引用 | 调用产品查询 API，不直接调上游 |
| 检索调试 | 展示 query debug、chunk 质量和引用诊断 | 只展示摘要，不暴露完整 raw response |
| 系统配置 | 展示 Product API、LightRAG、RAG-Anything 能力源状态 | 调用 `GET /v1/capabilities` |

## 后端接口设计

第一版新增能力状态接口:

```text
GET /v1/capabilities
```

返回三类状态:

- `product_api`: 当前产品 API 是否可用。
- `lightrag`: 当前 LightRAG adapter 配置、base_url、关键产品接口映射。
- `rag_anything`: RAG-Anything 根目录、包入口、示例入口是否可用。

第一版新增解析占位接口:

```text
POST /v1/knowledge-bases/{knowledge_base_id}/documents/parse
```

该接口当前返回 `501` 和 `adapter_placeholder`，明确说明尚未产出 `content_list`。这样前端可以有稳定入口，但不会误导用户以为已经完成真实解析。

## Adapter 边界

LightRAG adapter 第一版继续承担:

- 文件上传和文本入库。
- pipeline/status/task 查询。
- query 调用。
- 引用和调试摘要归一化。

RAG-Anything adapter 第一版只承担:

- 目录和能力状态检查。
- 解析入口占位。
- 后续 `content_list_adapter` 的接口位置。

下一阶段再接入:

- `parse_document()`。
- `insert_content_list()`。
- batch parser。
- enhanced markdown 导出或预览。

## 不做事项

- 不在产品 API 中重写 LightRAG chunk、embedding、rerank、query planner 或 graph merge。
- 不直接复制 LightRAG router 或 WebUI。
- 不把 RAG-Anything 直接写 LightRAG storage 的内部路径作为长期产品接口。
- 不把完整 raw response 展示到前端调试页，避免路径、密钥、原文片段泄漏。
- 不在第一版引入完整系统配置编辑器，只做受控只读状态展示。

## 下一里程碑

1. 接入 RAG-Anything `parse_document()`，把 PDF/DOCX 解析为 `content_list`，但仍由产品任务表记录状态。
2. 把 `content_list` 映射为产品侧 `ContentBlock`，用于解析预览和入库前验收。
3. 验证 `insert_content_list()` 或等效路径如何进入 LightRAG，同时保持知识库、任务、引用边界。
4. 增加只读图谱工作台，优先接 LightRAG labels/search/graphs，不开放编辑和 merge。
5. 建立评测集，基于真实文档验证解析质量、召回效果、引用准确率。
