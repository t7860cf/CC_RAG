# 架构说明

## 总体架构

```text
apps/web
  -> apps/api
    -> packages/product-core
    -> packages/rag-core
    -> packages/adapters
```

## 分层职责

### apps/web

自有前端产品。负责:

- 知识库列表。
- 知识库详情。
- 文档中心。
- 问答工作台。
- 图谱中心。
- 模型配置。
- 任务中心。
- 评测看板。
- 审计日志。

### apps/api

自有后端服务。负责:

- 产品 API。
- 用户与权限。
- 知识库管理。
- 文档管理。
- 查询入口。
- 任务编排。
- 引用和资产鉴权。
- 审计和评测接口。

### packages/product-core

业务核心。负责:

- User。
- Workspace。
- KnowledgeBase。
- Document。
- ParseTask。
- Citation。
- Asset。
- QueryLog。
- Feedback。
- AuditLog。
- Evaluation。

### packages/rag-core

RAG 核心。负责:

- 文档 pipeline。
- parser routing。
- chunking。
- indexing。
- retrieval。
- rerank。
- graph extraction。
- graph retrieval。
- multimodal processing。
- citation building。

### packages/adapters

短期适配层。负责:

- 调用 LightRAG。
- 调用 RAG-Anything。
- 隔离上游 API 差异。
- 为后续迁移提供行为对照。

### packages/shared

共享代码。负责:

- 共享类型。
- 常量。
- 错误码。
- 工具函数。

## 演进原则

第一阶段 adapter 可以调用上游项目。

第二阶段把核心能力迁入 `rag-core` 和 `product-core`。

第三阶段移除上游运行时依赖。

