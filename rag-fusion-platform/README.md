# RAG Fusion Knowledge Platform

自有企业级多模态 RAG 产品工程。

## 项目定位

本工程是最终产品主线。`..\upstream\LightRAG` 和 `..\upstream\RAG-Anything` 只作为前期能力验证、参考实现和临时适配来源。

长期目标是形成独立运行、独立部署、独立维护的完整 RAG 产品。

技术路线:

```text
短期调用验证 -> 中期选择性吸收 -> 后期完全产品化自有
```

## 当前阶段

当前处于第一阶段: 调用验证期。

本阶段目标:

- 建立自有工程结构。
- 通过 adapter 验证 LightRAG 和 RAG-Anything 的能力。
- 不修改上游项目。
- 不整包复制上游源码。
- 形成兼容性矩阵和迁移计划。

## 目录结构

```text
apps/
  api/                  自有后端服务
  web/                  自有前端产品
packages/
  product-core/         业务核心: 知识库、文档、任务、引用、权限、审计、评测
  rag-core/             RAG 核心: pipeline、索引、查询、图谱、多模态
  adapters/             短期上游适配层
  shared/               共享类型、常量、工具
configs/                配置模板
scripts/                本地脚本
docs/                   架构、迁移、兼容性和决策记录
tests/                  集成测试和验收测试
```

## 上游项目

```text
..\upstream\LightRAG
..\upstream\RAG-Anything
```

使用原则:

- 前期可以调用。
- 中期选择性吸收能力。
- 后期不作为运行时必需依赖。

## 禁止事项

- 不在上游项目目录中开发产品功能。
- 不直接把两个上游项目整包复制进本工程。
- 不让产品 API 和 UI 被上游工程结构长期绑定。

## 前端产品工作台

`apps/web` 已迁移为 Vite + React + TypeScript 工作台。当前前端只调用本项目 `apps/api`，不直接调用 LightRAG 或 RAG-Anything。

本地开发启动：

```powershell
.\scripts\start-web.ps1
```

或直接运行：

```powershell
cd apps\web
npm run dev
```

构建验证：

```powershell
npm --prefix apps\web run build
```

页面地址：

```text
http://127.0.0.1:5173/
```
