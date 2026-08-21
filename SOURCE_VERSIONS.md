# 源码版本清单

本仓库采用单仓库源码快照，目的是确保一次 clone 即可得到产品及两个支撑项目的完整运行目录。子目录不保留各自的 `.git` 元数据，原始提交号用于审计和对照。

| 目录 | 来源 | 快照提交 | 说明 |
|---|---|---|---|
| `rag-fusion-platform` | 本地产品主线 | `6c70f1a117cad34ed537a0faf61eb3a34a2d48fa` | 产品 API、Web、测试、脚本和已跟踪文档；另加入本次生成的部署手册与产品 PRD Word 版 |
| `upstream/LightRAG` | `https://github.com/HKUDS/LightRAG.git` | `7a3e61c7d1169140f96b2dd52a767e709109428d` | 包含当前产品依赖的本地检索、证据绑定和多文档覆盖增强；不能用官方 `main` 直接替换 |
| `upstream/RAG-Anything` | `https://github.com/HKUDS/RAG-Anything.git` | `32eef6ecc2cc9d84befe9fa042b0559b2a862901` | 文档解析与多模态支撑基线 |

LightRAG 本地增强提交位于官方基线之后，相关回归与产品适配说明记录在 `rag-fusion-platform/handoff/CURRENT_PRODUCT_HANDOFF.md`。
