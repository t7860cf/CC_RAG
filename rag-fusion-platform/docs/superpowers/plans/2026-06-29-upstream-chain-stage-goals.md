# 上游驱动链路阶段目标计划

> **给目标模式/子智能体执行时使用：** 本计划用于分阶段推进，不要求一次性完成全部功能。执行时应复用既有 RAG-Anything 与 LightRAG 上游研究子智能体，前端、后端、验收角色按既定分工推进，不要随意新建子智能体。每个阶段都应先确认事实源，再做实现，最后验收。

**总目标：** 把 RAG Fusion MVP 主链路拉回上游驱动：RAG-Anything/MinerU 负责解析和文件画像，LightRAG 负责最终 chunk、索引、检索、图谱和证据来源，产品层只负责编排、展示、确认、状态管理和用量审计。

**总体架构：** Product API 作为流程和状态编排层。RAG-Anything/MinerU 提供解析和画像事实，LightRAG 提供最终入库 chunk、query 结果、references、图谱事实。前端只展示、核验和审计这些事实，不再把产品层临时 chunk 或本地补偿结果包装成最终事实。

**技术栈：** FastAPI、SQLite ProductStore、RAG-Anything adapter、MinerU 解析产物、LightRAG HTTP/internal adapter、React/Vite 前端、Python unittest、Vitest、Playwright/Chrome 验收。

---

## 阶段 0：上游可行性确认

**状态：已完成。**

**阶段结论文档：** `docs/superpowers/specs/2026-06-29-upstream-stage-0-feasibility-decision.md`

**目标：** 在改主流程前，先确认哪条上游链路能支持最终 chunk 预览和来源映射。

**范围：**

- 查清 LightRAG 文件上传 pipeline、chunker、sidecar/provenance、最终 chunk 存储。
- 查清 LightRAG 是否支持“只生成 chunk、不立即进入可检索索引”。
- 查清 LightRAG 是否支持导入预切 chunk，并保留稳定 provenance。
- 查清 RAG-Anything `parse_document()`、`process_document_complete()`、`insert_content_list()` 的接入点。
- 定出短期路线和目标路线：
  - 短期路线：LightRAG 入库后展示最终 chunk，入库前只确认解析质量。
  - 目标路线：RAG-Anything/MinerU 解析 + LightRAG chunker staging + 用户确认后正式索引。

**不做：**

- 不重做 UI。
- 不继续调产品层 chunk 规则。
- 不做简历专项补丁。

**子智能体分工：**

- RAG-Anything 上游研究子智能体：确认 parse/content_list/insert_content_list 行为。
- LightRAG 上游研究子智能体：确认 chunker/staging/sidecar/index 行为。
- 主智能体：综合结论，确定目标架构和后续实施路线。

**验收标准：**

- 有一份明确的最终 chunk 生成路线结论。
- 结论明确说明 LightRAG chunker 是否能 staging。
- 结论列出要使用的具体 API 或内部入口。
- 明确禁止产品层自研 chunk 作为最终事实源。

---

## 阶段 1：事实源短期收口

**目标：** 先阻止当前产品流程继续把产品层 preview chunk 当成最终 chunk。

**范围：**

- 当前解析预览里的产品层 chunk，重命名或标注为“解析产物/临时展示项”。
- 页面文案不能暗示产品层 chunk 是最终入库 chunk。
- 知识库详情优先展示 LightRAG 最终 chunk。
- 检索证据优先使用 LightRAG 返回的 references/query data。
- RAG-Anything/MinerU 的解析产物继续用于解析预览和文件画像展示。

**不做：**

- 不实现最终 chunk staging。
- 不新增产品层 chunk 规则。
- 不做本地 fallback 答案。
- 不为简历或时间问题写专项逻辑。

**子智能体分工：**

- 后端子智能体：清理 API 和数据契约。
- 前端子智能体：清理文案和展示方式。
- 验收子智能体：验证页面不再把临时 preview chunk 叫作最终 chunk。

**验收标准：**

- 解析预览能清楚区分解析产物和最终入库 chunk。
- 知识库文档详情显示 LightRAG 最终 chunk 数和最终 chunk。
- 检索页证据卡展示上游/LightRAG 来源，不展示产品层伪造证据。
- 确认入库流程不再默认声称 preview chunk 与 LightRAG 最终 chunk 一致，除非它们确实来自同一事实源。

---

## 阶段 2：上游文件画像与解析预览

**目标：** 上传画像和解析预览使用上游事实，不再使用产品层伪成熟画像。

**范围：**

- 上传前只展示基础产品事实：
  - 文件名。
  - 扩展名/MIME 类型。
  - 文件大小。
  - 重复/版本状态。
  - 目标知识库。
- 文件画像阶段调用 RAG-Anything/MinerU，展示上游字段：
  - 页数。
  - 文本层/文本块信号。
  - 图片数量。
  - 表格数量。
  - 公式/方程信号。
  - OCR/扫描倾向，如果上游可用。
  - parser 来源。
- 推荐解析方式基于上游画像字段生成。
- 解析预览中栏展示按页还原文本，不展示 block 卡片。
- 解析预览右栏根据阶段 0 结论展示：
  - 最终 chunk；或
  - 明确标注为“非最终”的解析产物。

**不做：**

- 暂不接 VLM 图片 caption。
- 暂不做完整表格渲染，只做折叠来源预览。
- 暂不接图谱视图。

**子智能体分工：**

- RAG-Anything 上游研究子智能体：确认 content_list/MinerU 输出中哪些字段可靠。
- 后端子智能体：把上游画像归一成产品数据契约。
- 前端子智能体：实现产品化画像和解析预览展示。
- 验收子智能体：用简历 PDF 和医学 PDF 验证。

**验收标准：**

- 上传后、解析前不展示伪造的最终画像字段。
- 上游画像生成后，每个字段都能说明来源。
- 解析推荐基于画像字段，不是固定文案。
- 中栏原文阅读视图是连续按页文本。
- 用户看不到 block id、bbox、source_block_id 等调试字段。
- 简历样例关键段落顺序可读，重要内容不丢失。

---

## 阶段 3：最终 chunk 来源收口

**目标：** 让预览 chunk、入库 chunk、知识库 chunk 围绕 LightRAG 最终 chunk 事实源收口。

**范围：**

- 执行阶段 0 选定的最终 chunk 路线。
- 优先目标路线：
  - RAG-Anything/MinerU 解析文档。
  - 解析产物转换成 LightRAG 可理解的输入或 sidecar。
  - LightRAG chunker 生成 staging chunks。
  - 用户预览 staging chunks。
  - 确认入库复用同一批 staging chunk 事实。
- 如果目标路线短期不可行，则使用短期路线：
  - 用户先确认解析质量。
  - LightRAG 正式索引文档。
  - 产品在索引完成后展示 LightRAG 最终 chunks。
  - UI 明确说明最终 chunk 在入库阶段生成。

**不做：**

- 不把产品层 semantic chunker 作为最终事实源。
- 不硬编码简历 header/time 规则。
- 不做本地证据改写。

**子智能体分工：**

- LightRAG 上游研究子智能体：确认最终 chunk 存储、sidecar/provenance 字段。
- 后端子智能体：实现 staging/final chunk 数据契约。
- 前端子智能体：实现最终 chunk 列表和状态展示。
- 验收子智能体：对比预览 chunk 与知识库最终 chunk 是否一致或是否清楚标注差异。

**验收标准：**

- 产品能明确说明最终 chunk 来自哪里。
- 预览 chunk 和最终 chunk 要么是同一对象，要么 UI 明确说明最终 chunk 需入库后生成。
- 知识库详情绝不把产品层临时 chunk 展示为最终 chunk。
- chunk 数量、chunk ID、chunk 文本能追溯到 LightRAG 最终 chunk 数据。
- 简历样例不再因为产品层 chunk 导致 `2023.02-2024.01 / 零信任-环境感知项目集` 丢失。

---

## 阶段 4：原文阅读视图与 chunk 高亮

**目标：** 建立用户能理解的“按页原文阅读视图 -> 最终 chunk”联动。

**范围：**

- 中栏展示按页还原文本。
- 右栏展示最终 chunk。
- 后端提供 chunk 到 source span 的映射。
- 鼠标悬停 chunk 时，原文对应范围浅色高亮。
- 点击 chunk 时，原文滚动到对应位置并固定高亮。
- 映射缺失时明确提示“来源位置缺失”，不做假高亮。
- 复用同一套交互到：
  - 文档入库预览。
  - 知识库 chunk 详情。
  - 检索来源核验弹窗。

**不做：**

- 不做 PDF canvas/bbox 可视高亮。
- 不做图片 OCR/VLM 高亮。
- 不做表格单元格级高亮。

**子智能体分工：**

- 后端子智能体：映射 API 和 source span 数据契约。
- 前端子智能体：共享原文/chunk 对照组件。
- 验收子智能体：用真实 PDF 在浏览器中验收交互。

**验收标准：**

- 用户在原文视图里看不到 block 调试字段。
- 点击 chunk 能高亮对应原文。
- 支持一个 chunk 对应多个原文范围。
- 缺少 source span 时如实提示，不伪造对应关系。
- 简历 PDF 和医学 PDF 都通过原文/chunk 交互检查。

---

## 阶段 5：检索问答来源核验闭环

**目标：** 让问答证据能从答案句子追到最终 chunk，再追到原文上下文。

**范围：**

- 检索页在当前页面选择知识库。
- 问答结果使用 LightRAG query/query data 作为上游事实。
- 证据卡统一引用格式，例如 `[E1]`。
- 来源核验视图展示：
  - 答案中使用该证据的句子。
  - 命中的最终 chunk。
  - 原文上下文和高亮。
- final chunk 来源稳定后，再接 rerank。
- rerank 模型使用 `qwen3-rerank`，使用 embedding/rerank 专用 key。

**不做：**

- 不做产品层答案重写来迎合期望结果。
- 不做具体简历问题的本地 fallback。
- 暂不依赖图谱推理。

**子智能体分工：**

- 后端子智能体：LightRAG reference/query data 契约和可选 rerank。
- 前端子智能体：答案、证据、来源核验 UI。
- 验收子智能体：用多组问题验证答案和证据对应关系。

**验收标准：**

- 答案引用只使用一种格式。
- 每个可点击引用都能映射到返回的 evidence。
- evidence 能映射到最终 chunk。
- 最终 chunk 在有 provenance 时能映射到原文上下文。
- LightRAG 没有返回足够证据时，页面如实提示，不伪造证据。

---

## 阶段 6：产品化增强能力

**目标：** 主链路稳定后，补齐 MVP 产品化能力。

**范围：**

- LightRAG 图谱视图入口。
- rerank 指标、开关和状态。
- VLM/caption 规划和后续入口。
- 表格来源产品化展示。
- 用量审计强化：
  - LLM 调用。
  - embedding 调用。
  - rerank 调用。
  - VLM 调用。
  - cache hit/miss。
  - 成本估算。
  - 异常调用检测。
- 知识库删除和清理。
- 稳定测试数据重置工具。

**不做：**

- 暂不做高级权限。
- 暂不做批量上传。
- 暂不做完整企业后台管理模型。

**子智能体分工：**

- 后端子智能体：能力接口和用量 API。
- 前端子智能体：图谱、用量、表格、图片相关 UI。
- 验收子智能体：完整 MVP 流程验证。

**验收标准：**

- 图谱页能打开，并展示 LightRAG 图谱数据或清晰空状态。
- rerank 调用可统计、可审计。
- 用量明细区域固定高度并支持筛选。
- token/成本异常能定位到操作、模型、文档。
- 知识库清理不依赖手工删文件。

---

## 推荐执行顺序

1. 阶段 0：上游可行性确认。
2. 阶段 1：事实源短期收口。
3. 阶段 2：上游文件画像与解析预览。
4. 阶段 3：最终 chunk 来源收口。
5. 阶段 4：原文阅读视图与 chunk 高亮。
6. 阶段 5：检索问答来源核验闭环。
7. 阶段 6：产品化增强能力。

## 目标模式提示词

### 目标 1

按 `docs/superpowers/plans/2026-06-29-upstream-chain-stage-goals.md` 执行阶段 0 和阶段 1：复用既有 RAG-Anything 与 LightRAG 上游研究子智能体，确认最终 chunk/staging 可行性，并先停止产品层 preview chunk 被包装成最终 chunk。不要新增子智能体，不做业务代码发散，只完成事实源决策和必要的短期收口。

### 目标 2

按 `docs/superpowers/plans/2026-06-29-upstream-chain-stage-goals.md` 执行阶段 2：把上传画像和解析预览改为上游事实驱动。上传前只展示基础检测，画像字段来自 RAG-Anything/MinerU，解析预览中栏展示按页还原文本，右栏只展示最终 chunk 或明确标注为非最终解析产物。

### 目标 3

按 `docs/superpowers/plans/2026-06-29-upstream-chain-stage-goals.md` 执行阶段 3：完成最终 chunk 来源收口。优先验证并实现 RAG-Anything/MinerU 解析 + LightRAG chunker staging；如果不可行，采用 LightRAG 索引后展示最终 chunk 的短期路线，但必须保证知识库详情和检索来源以 LightRAG final chunks 为准。

### 目标 4

按 `docs/superpowers/plans/2026-06-29-upstream-chain-stage-goals.md` 执行阶段 4：实现按页原文阅读视图与最终 chunk 的互动高亮。用户不看到 block 调试字段，点击 chunk 能滚动并高亮原文对应位置，无法定位时明确提示来源位置缺失。

### 目标 5

按 `docs/superpowers/plans/2026-06-29-upstream-chain-stage-goals.md` 执行阶段 5：收口检索问答来源核验。答案引用、证据卡、最终 chunk、原文上下文必须闭环；接入 qwen3-rerank 只能作为排序增强，不允许产品层改写答案事实或伪造证据。

### 目标 6

按 `docs/superpowers/plans/2026-06-29-upstream-chain-stage-goals.md` 执行阶段 6：在主链路稳定后补齐产品化增强能力，包括 LightRAG 图谱入口、表格/图片来源展示、VLM 规划、用量审计强化、知识库删除和测试数据清理工具。
