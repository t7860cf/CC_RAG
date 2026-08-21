# CC_RAG

RAG Fusion 多模态知识库产品的可部署源码仓库。本仓库同时包含产品代码、当前实际使用的 LightRAG 本地增强版本和 RAG-Anything 支撑项目，目录关系与产品运行时保持一致。

## 从这里开始

1. 克隆仓库：

   ```powershell
   git clone https://github.com/t7860cf/CC_RAG.git
   cd CC_RAG
   ```

2. 打开完整部署手册：

   [RAG Fusion 系统架构与部署手册](rag-fusion-platform/docs/RAG-Fusion-系统架构与部署手册-2026-08-21.docx)

3. 按手册准备 Python、Node.js、LibreOffice、MinerU 模型与模型服务配置，分别创建产品和 LightRAG 虚拟环境，然后启动开发栈。

> 本仓库已经把三个源码目录放在正确的相对位置。使用本仓库部署时，可以跳过手册中“通过 git bundle 搬运三个代码库”和“分别 checkout 三个历史提交”的步骤，直接从虚拟环境和依赖安装开始。三个目录在本仓库中是源码快照，不是嵌套 Git 仓库。

## 仓库结构

```text
CC_RAG/
├─ rag-fusion-platform/       产品 API、Web、测试、脚本和产品文档
└─ upstream/
   ├─ LightRAG/               当前产品实际依赖的本地增强版本
   └─ RAG-Anything/           文档解析与多模态处理支撑项目
```

产品脚本依赖上述相对路径，请不要只复制 `rag-fusion-platform` 子目录，也不要修改 `upstream` 的层级。

## 部署前必须自行准备

- LLM、Embedding、Rerank，以及启用图片语义时的 VLM 服务和 API Key。
- MinerU、Docling、PaddleOCR、fast-langdetect 等离线模型资产，或可联网下载这些资产的环境。
- LibreOffice，用于 DOCX、PPTX、XLSX 等 Office 文档转换。
- Python 与 Node.js 依赖。虚拟环境、`node_modules` 和模型权重不随仓库提交。

密钥、运行数据库、知识库文件、LightRAG workspace、缓存和日志均不会进入 Git。具体变量、端口、安装命令、启动方式、验收步骤和公网部署边界以完整部署手册为准。

## 源码基线

源码快照和上游来源见 [SOURCE_VERSIONS.md](SOURCE_VERSIONS.md)。第三方项目许可说明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
