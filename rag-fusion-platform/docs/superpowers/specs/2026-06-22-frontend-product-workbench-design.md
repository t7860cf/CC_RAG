# RAG Fusion 前端产品化工作台设计

日期: 2026-06-22

## 设计结论

前端正式采用“研究工作台型”产品 UI，而不是继续维护单文件 HTML 控制台，也不是包装 LightRAG / RAG-Anything 的上游 WebUI。

第一版目标用户是知识库管理员和研究人员。界面重点不是普通聊天，而是让用户能反复完成和验收下面的闭环:

```text
选择知识库
  -> 上传/导入文档
  -> RAG-Anything 解析
  -> content_list 预览与质量检查
  -> LightRAG 入库索引
  -> 检索问答
  -> 引用证据核对
  -> 检索调试和问题定位
```

现有 `apps/web/index.html + app.js + styles.css` 只保留为 POC 迁移参考，不再作为长期产品 UI 的承载形态。

## 不采用的方案

### 方案 A: 继续静态 HTML 控制台

优点是快，缺点是结构已经开始失控。后续文档解析、content_list、图谱、评测、配置、任务重试都会继续挤进一个 HTML 和一个 JS 文件，最终维护成本高于重建。

结论: 只适合 POC，不适合作为产品化 UI。

### 方案 C: 包装上游 WebUI

LightRAG WebUI 和 RAG-Anything 示例页面可以参考，但不直接包装为最终产品。原因:

- 上游 UI 以各自项目能力为中心，不以 RAG Fusion 的知识库、任务、引用、权限、审计为中心。
- 直接包装会让产品工作流被上游路由、状态和组件结构绑死。
- 后续自有化时会二次返工。

结论: 上游 WebUI 作为交互参考，不作为产品 UI 主体。

## 推荐方案: Vite + React + TypeScript 工作台

前端改为正式工程结构:

```text
apps/web/
  package.json
  index.html
  src/
    app/
      App.tsx
      routes.tsx
      providers.tsx
    api/
      client.ts
      capabilities.ts
      knowledgeBases.ts
      documents.ts
      parsing.ts
      indexing.ts
      query.ts
      debug.ts
    components/
      layout/
      navigation/
      status/
      knowledge-base/
      documents/
      parsing/
      indexing/
      query/
      debug/
      settings/
    pages/
      OverviewPage.tsx
      KnowledgeBasesPage.tsx
      DocumentParsingPage.tsx
      IndexingPage.tsx
      QueryPage.tsx
      DebugPage.tsx
      GraphPage.tsx
      SettingsPage.tsx
    styles/
      tokens.css
      global.css
      layout.css
    test/
      setup.ts
```

第一阶段只迁移已经存在的 7 个模块和能力状态，不一次性实现图谱编辑、评测集、权限系统。

## 主布局

采用三栏工作台:

```text
左侧导航栏
  - 产品标识
  - 当前知识库
  - 模块导航

中间主工作区
  - 当前页面标题
  - 当前任务流
  - 页面主表格/预览/问答/调试结果

右侧上下文栏
  - Product API / LightRAG / RAG-Anything 状态
  - 当前知识库摘要
  - 最近任务/失败
  - 最近检索与引用摘要
  - 当前页面风险提示
```

这个结构比“顶部 7 个按钮切换 div”更适合长期扩展。用户始终能知道当前知识库、上游能力状态和当前任务风险。

## 页面设计

### 首页概览

用途: 让用户判断当前系统是否能工作。

内容:

- 当前知识库摘要。
- Product API、LightRAG、RAG-Anything 状态。
- 最近任务、最近文档、最近查询。
- 主链路状态: 解析、入库、检索、引用。

不做:

- 不做营销式 hero。
- 不展示无意义大图或装饰卡片。

### 知识库管理

用途: 管理工作上下文。

内容:

- 知识库列表。
- 创建知识库。
- 当前知识库后端 workspace、base_url、端口、文档数、任务数。
- 后续预留删除、归档、迁移入口。

### 文档解析

用途: 接入 RAG-Anything，把复杂文档转为可验收结构。

内容:

- 上传入口。
- 解析任务队列。
- parser、parse_method、耗时、失败原因。
- `content_list` block 统计: text、table、image、equation、custom。
- 抽样预览: 文本块、表格块、图片描述、页码。
- 质量提示: 空页、乱码、表格缺失、图片未描述。

第一阶段状态:

- 当前后端已有 `POST /v1/knowledge-bases/{knowledge_base_id}/documents/parse` 占位接口。
- 前端先展示入口和状态。
- 下一阶段接真实 `parse_document()`。

### 入库索引

用途: 调用 LightRAG 完成索引和检索准备。

内容:

- 文件入库和文本入库。
- quick / full 入库模式。
- LightRAG pipeline 状态。
- 任务时间线。
- 已入库文档列表。
- 文档详情和 chunk preview。

边界:

- 不在前端或产品 API 自研正式 chunk 算法。
- `chunk_preview` 仅用于人工验收展示。

### 检索问答

用途: 面向研究人员提问并核对答案。

内容:

- 问题输入。
- 检索模式选择。
- 答案区域。
- 引用证据面板。
- snippet、document_name、source_type、可用时的 score/raw source 摘要。

不做:

- 不做普通聊天 App 的气泡式主体验。
- 不隐藏引用证据。

### 检索调试

用途: 判断“为什么没有答案”或“为什么引用不好”。

内容:

- 最近一次 query debug。
- mode、top_k、answer_present。
- citation_count、citations_with_snippet。
- raw_summary 中的结构化统计。
- warning 列表。
- 任务和 pipeline 状态。

安全边界:

- 只展示摘要，不展示完整 raw response。
- 不展示密钥、内部路径、完整原文大段内容。

### 图谱浏览

用途: 下一里程碑接入 LightRAG graph 能力。

第一阶段处理:

- 左侧导航预留或隐藏入口均可。
- 不做编辑、merge、delete。

下一阶段只读能力:

- labels。
- search labels。
- popular labels。
- `/graphs` 节点边展示。
- 节点和关系属性面板。

### 系统配置

用途: 展示受控配置和上游能力状态。

内容:

- Product API 状态。
- LightRAG base_url、workspace、pipeline、模型/embedding/rerank 摘要。
- RAG-Anything root、parser、支持文件类型、batch 能力。
- API base url 本地设置。

第一阶段不做任意动态配置编辑，避免提前引入生产级复杂度。

## 组件拆分

核心组件:

```text
AppShell
SidebarNav
WorkspaceHeader
ContextPanel
CapabilityStatusPanel
KnowledgeBaseSelector
TaskTimeline
DocumentQueue
ContentListPreview
DocumentDetailPanel
ChunkPreviewList
QueryComposer
AnswerPanel
CitationPanel
QueryDebugPanel
SystemConfigSummary
```

拆分原则:

- 页面负责组织业务流程。
- 组件负责展示和局部交互。
- API client 负责 HTTP 细节。
- 不在组件中拼接复杂 URL 或理解后端错误结构。

## API Client 分层

前端只调用 `apps/api`，不直接调用 LightRAG 或 RAG-Anything。

```text
api/client.ts
  requestJson()
  ApiError

api/capabilities.ts
  getCapabilities()

api/knowledgeBases.ts
  listKnowledgeBases()
  createKnowledgeBase()
  getKnowledgeBase()

api/documents.ts
  listDocuments()
  getDocument()
  getDocumentChunks()

api/parsing.ts
  parseDocument()

api/indexing.ts
  uploadFile()
  insertTexts()
  getPipelineStatus()
  listTasks()
  recoverTasks()

api/query.ts
  runQuery()
  listQueries()

api/debug.ts
  normalizeQueryDebug()
```

## 状态管理边界

第一阶段不引入复杂全局状态库。使用 React 自身能力:

- URL route 表示当前页面。
- 顶层 provider 保存 `apiBaseUrl` 和当前 `knowledgeBaseId`。
- 页面内用 hook 管理局部数据加载。
- 可复用请求封装为 hooks，例如 `useCapabilities()`、`useKnowledgeBases()`、`usePipelineStatus()`。

只有当图谱、评测、批量任务、权限等复杂度上来之后，再评估引入 TanStack Query 或其他数据层。

## 视觉语言

方向: 研究工作台。

要求:

- 安静、专业、信息密度适中。
- 左侧深色导航强化产品识别和上下文。
- 中间区域以表格、流程条、预览面板为主。
- 右侧上下文栏持续展示能力源和风险提示。
- 使用克制的绿色/青色作为主色，搭配中性灰和少量橙色/红色用于警告。
- 卡片半径不超过 8px。
- 不做营销页 hero、渐变球、装饰性大图。
- 不把所有内容塞进嵌套卡片。

中文文案要面向业务验收，不直接暴露英文状态码作为主要文本。

## 从 LightRAG WebUI 借鉴的内容

借鉴:

- 文档列表与状态筛选的信息组织。
- pipeline 状态解释。
- query 参数分组。
- 答案下挂引用证据。
- 图谱只读浏览模式。

不迁移:

- React 组件源码。
- 上游路由结构。
- 上游 API client 形态。
- 上游配置页面作为产品配置页。

## 第一阶段迁移计划

1. 新建 Vite + React + TypeScript 工程骨架。
2. 建立 AppShell、路由、左导航、右上下文栏。
3. 迁移能力状态、知识库选择、pipeline 状态。
4. 迁移入库索引、文档列表、文档详情、chunk preview。
5. 迁移检索问答、引用面板、检索调试。
6. 建立前端测试和构建命令。
7. 保留旧静态页面直到新前端完成同等功能，再删除旧入口。

## 验收标准

- 前端不再是单 HTML 承载所有页面。
- 每个主模块有独立 page 文件。
- API 调用集中在 `src/api/**`。
- 组件没有直接访问 LightRAG 或 RAG-Anything。
- 页面能展示当前知识库和能力源状态。
- 入库、查询、引用、调试链路与当前 POC 功能等价。
- `npm run build` 通过。
- 前端页面契约测试通过。
- 后端既有 68 个 Python 测试继续通过。

## 风险

- 过早追求完整 UI 会拖慢 RAG-Anything 真实解析接入。第一阶段只迁移等价功能和必要产品结构。
- 如果一次性引入图谱、评测、权限，会导致范围过大。它们应进入后续里程碑。
- 如果直接删除旧静态页面，会影响正在进行的 POC 验收。应在新工作台功能等价后再清理。
