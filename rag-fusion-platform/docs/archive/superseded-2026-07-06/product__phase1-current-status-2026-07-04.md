# 阶段一当前进度状态：2026-07-04

## 当前结论

阶段一主链路继续围绕：

```text
文档上传 -> RAG-Anything/MinerU 解析 -> LightRAG sidecar 入库 -> LightRAG final chunks -> 检索问答 -> 来源核验
```

本轮重点处理的是医学论文 PDF 中“双栏正文 + 右上 Key Points 旁注框”导致的 final chunk 顺序和归属问题。

当前可以确认：

- 该具体双栏旁注问题已经在完整产品链路中端到端验证通过。
- 最新验证不是只跑离线脚本，而是通过产品 API 完整执行了上传、解析预览、确认入库、LightRAG indexing、读取最终 `kv_store_text_chunks.json`。
- 旧知识库和旧文档索引不会自动修复；必须用最新代码重新入库或重建索引。
- 这次修复不是按文件名、论文名、`Key Points` 文本或 `addition to` 文本硬编码，但它仍属于 bbox/layout 启发式修复，不等于所有复杂双栏 PDF 已完全闭环。

## 本轮已完成

### 1. 上游 LightRAG 侧修复

修改位置：

```text
I:\codex\本地RAG\upstream\LightRAG\lightrag\parser\external\mineru\ir_builder.py
I:\codex\本地RAG\upstream\LightRAG\lightrag\chunker\paragraph_semantic.py
```

主要改动：

- MinerU paragraph granularity 路径识别右上区域的旁注/说明框，标记为 `session_type="aside"`。
- `aside` 不更新正文当前 heading，避免正文续段被错误归到旁注标题下。
- `body` 与 `aside` 不允许在 P chunker 中跨 session 合并。
- `aside` 先缓冲，等当前正文连续段落处理完成后再输出，避免旁注插入正文流中间。
- 旁注判定使用 bbox 左边界、顶部区域和垂直连续性，不使用具体文档标题或文本内容。

### 2. 新增/加强回归测试

修改位置：

```text
I:\codex\本地RAG\upstream\LightRAG\tests\parser\external\mineru\test_ir_builder.py
I:\codex\本地RAG\upstream\LightRAG\tests\chunker\test_paragraph_semantic_merge_and_fallback.py
```

覆盖场景：

- `Study Population` 正文被右上 `Key Points` 旁注打断时，正文续段必须继续属于 `Study Population/body`。
- `Key Points` 必须作为独立 `aside` 输出。
- P chunker 不允许把 `body` 与 `aside` 跨 session 合并。
- 测试 fixture 使用真实样本暴露出的 bbox 形态：旁注结束在 y=280，正文续段从 y=308 开始。

验证结果：

```text
python -m pytest tests\parser\external\mineru\test_ir_builder.py tests\sidecar\test_writer.py tests\chunker\test_paragraph_semantic_merge_and_fallback.py tests\chunker\test_paragraph_semantic_split_long_block.py -q

102 passed, 2 warnings
```

`git diff --check` 无错误，仅有 Windows 下 LF/CRLF 换行提示。

## 端到端验证记录

本轮用产品 API 真实跑了一次端到端验证。

验证对象：

```text
临时知识库：e2e-phase1-aside-013112
文档 ID：doc-0f4eab222f39
源 PDF：Maturi RK. JAMA Ophthalmol. 2018.pdf
LightRAG workspace：kb_44f0a13786fb0949
```

执行链路：

```text
POST /v1/knowledge-bases
POST /v1/knowledge-bases/{kb}/ingestion/uploads
POST /v1/knowledge-bases/{kb}/documents/{doc}/parse-preview
POST /v1/knowledge-bases/{kb}/documents/{doc}/confirm-index
GET  /v1/knowledge-bases/{kb}/documents
读取 LightRAG kv_store_text_chunks.json
```

验证结果：

```text
parse-preview: succeeded
confirm-index: submitted
document status: indexed
final chunk count: 38
自动断言：PASS
```

关键 final chunks：

```text
chunk 6:
heading = Study Population
包含完整正文，包括：
"... 8 weeks (in ... addition to the >3 anti-VEGF injections needed for eligibility) ..."

chunk 7:
heading = Key Points
独立 aside，不包含 "addition to..."

chunk 8:
heading = Study Design
```

这说明“Key Points 旁注插入正文并污染正文续段”的问题，在最新代码和完整产品链路中已通过。

## 当前服务状态

最近一次重启后检查结果：

```text
RAG Fusion Web: http://127.0.0.1:5173/ -> 200
RAG Fusion API: http://127.0.0.1:8081/health -> ok
LightRAG: http://127.0.0.1:9621/health -> healthy
pipeline busy: false
```

注意：如果再次修改上游 LightRAG 代码，需要重启主 LightRAG、产品 API、前端，以及所有 workspace LightRAG 进程，旧进程不会自动加载新代码。

## 当前工作区状态

产品仓库：

```text
I:\codex\本地RAG\rag-fusion-platform
```

当前无本轮代码改动。仍有历史未跟踪文件：

```text
docs/RAG-Fusion-产品功能架构与实现设计-2026-06-25.docx
docs/mvp-target-chain-design-2026-06-29.docx
package.json
scripts/generate_product_design_doc.py
```

上游 LightRAG 仓库：

```text
I:\codex\本地RAG\upstream\LightRAG
```

当前有本轮未提交改动：

```text
M lightrag/chunker/paragraph_semantic.py
M lightrag/parser/external/mineru/ir_builder.py
M tests/chunker/test_paragraph_semantic_merge_and_fallback.py
M tests/parser/external/mineru/test_ir_builder.py
?? .codegraph/
?? .venv_broken_copied_from_other_machine/
```

其中 `.codegraph/`、`.venv_broken_copied_from_other_machine/` 是历史未跟踪目录，本轮未处理。

## 已解决的问题

### P0-1：final chunk 数量塌缩

状态：已显著改善。

事实：

- 早期同一医学 PDF 出现过 `16` 个 final chunks，且存在粗粒度 section block。
- B1/B1.1 后增加 paragraph-level sidecar，final chunk 数量提升到 `34/42`。
- 本轮 aside 排序修复后，端到端验证 final chunk 数为 `38`。

判断：

- “只剩 4/5 个 chunk”的严重塌缩问题已不再复现。
- chunk 数不作为固定验收值，只作为结构质量参考。

### P0-2：右上旁注污染正文

状态：当前样本端到端通过。

已确认：

- `Key Points` 不再包含正文续段 `addition to...`。
- `addition to...` 回到 `Study Population`。
- `Study Population` 正文前半和后半在 final chunk 中连续。
- `Key Points` 作为独立 chunk 输出。

### P0-3：final chunk 来源可追溯

状态：基础闭环可用，但 UI 仍需继续完善。

当前已具备：

```text
LightRAG final chunk -> sidecar.refs -> blocks.jsonl
```

已验证 final chunks 有 `sidecar.refs`，可以回到 source blocks。

## 仍需收口的问题

### 1. 多样本文档验收不足

当前端到端确认主要覆盖了医学论文双栏 PDF。阶段一不能只凭一个文件收口。

还需要至少覆盖：

- 简历/项目经历类 PDF。
- 普通长 PDF。
- 表格/图片混排 PDF。
- 中文文件名/非 ASCII 文件名文档。

验收重点不是固定 chunk 数，而是：

- 不丢正文。
- 不把布局旁注插入正文语义流。
- 标题不孤立成无意义 chunk。
- final chunk 可追溯到 source blocks。
- 知识库页面显示 final chunks，而不是 preview chunks。

### 2. 复杂版式仍可能需要后续方案

本轮是 bbox/layout 启发式修复，适用于右上独立旁注框。

仍可能存在风险：

- 多个旁注框。
- 跨页旁注。
- 左侧旁注或中栏说明框。
- 图表说明与正文交错。
- MinerU 自身阅读顺序异常。

这些问题不能继续用单文件硬编码解决，需要继续走“上游结构能力 + adapter 映射 + 差异报告”的方式处理。

### 3. 来源核验 UI 仍未完全产品化

后端来源链路已有基础，但前端仍需要明确展示：

- 答案中哪句话用了该证据。
- 命中的 final chunk 原文。
- chunk 在解析文本上下文中的位置。
- 不向用户展示 `source mapping missing` 等调试字段。

### 4. 用量审计仍需继续补齐

阶段一仍应继续补齐：

- MinerU/RAG-Anything 解析耗时和状态。
- LightRAG indexing/doc_status。
- embedding、entity/relation、summary 等索引阶段模型调用。
- 查询阶段 rewrite、answer、rerank 调用。
- 异常重复调用和失败重试。

当前已经能看到部分 LightRAG 调用与耗时，但还不是完整产品化审计面板。

## 下一步建议

### 优先级 P0

1. 提交当前 LightRAG 上游补丁。
2. 用 3 到 5 类代表性文档跑阶段一验收集。
3. 对每个样本生成差异检查：
   - MinerU raw item 数。
   - sidecar block 数。
   - final chunk 数。
   - refs 覆盖率。
   - 关键标题/段落顺序。
   - 是否存在 aside/body 错配。
4. 若多样本验收通过，再标记阶段一主链路可收口。

### 优先级 P1

1. 前端来源核验最小闭环产品化。
2. 用量审计面板补齐。
3. 文档详情页增加 final chunk 与 source blocks 的上下文查看。
4. 将“解析预览块数”和“LightRAG final chunk 数”继续明确区分。

## 当前判断

阶段一不是完全结束，但主链路已经比 7 月 2 日稳定很多。

当前最关键的事实是：

- 右上旁注污染正文这一轮问题，已在完整产品 API 入库链路中验证通过。
- 还不能把这个结论外推为所有复杂 PDF 版式都已解决。
- 下一步应做多样本验收，而不是继续只围绕同一篇医学论文调规则。

## 2026-07-06 补充记录：非文本资产映射与 DOCX 阶段归属

### 1. 医学论文 table/drawing 来源映射问题

验证对象：

```text
知识库：医学
文档：doc-97cf2af97075
文件：Maturi RK. JAMA Ophthalmol. 2018.pdf
```

已确认事实：

- 上传文件与原始测试文件 SHA256 一致，原 PDF 本身没有被移动或上传过程截断。
- 原 PDF 共 10 页，MinerU `full.md` 能抽到末尾参考文献，整体文本没有丢到最后一页之前。
- LightRAG final chunk 数为 `38`，产品文档记录的 `chunk_count` 也是 `38`。
- 产品侧 `source_blocks` 为 `19`，`document_assets` 为 `5`。
- final chunk 中仍存在少量未映射到产品 `block-sidecar-*` 的 LightRAG source ref：
  - chunk 16 命中 table placeholder，对应 MinerU table bbox 和产品 `asset-table-3`。
  - chunk 24 命中 drawing placeholder，对应 Figure 2 / Safety 附近的 drawing bbox，但当前产品资产表没有保存 drawing asset。

阶段归属：

- 这不是 PDF 正文主链路丢文本的问题，而是 table/drawing 这类非文本资产的来源映射与展示没有产品化。
- 该问题进入阶段二“来源核验与资产展示”处理。
- 阶段一保留记录和风险提示，不把完整表格、图片、drawing 区域展示作为阶段一收口阻塞项。

阶段二处理方向：

- 建立 `LightRAG final chunk ref -> sidecar refs -> table/drawing/image asset -> page/bbox -> 原文页区域` 的映射。
- table 在来源核验中按结构化表格或可读摘要展示，不直接展示 HTML/table placeholder 源码。
- drawing/image 在来源核验中展示原文页区域或资产预览，不把 `<drawing ...>` 暴露给普通用户。
- 对没有进入 `document_assets` 的 drawing placeholder 补齐资产落库或可定位的 page/bbox source 记录。

### 2. DOCX 阶段归属

验证对象：

```text
知识库：安全沙箱
文档：doc-e6ba18c8d5b7
文件：北信源内网安全管理系统V8.1-安全沙箱功能-详细使用手册-20250815.docx
```

已确认事实：

- 当前 DOCX 入库失败原因是运行环境缺少 LibreOffice `soffice`，RAG-Anything/MinerU 的 Office 转换链路无法启动。
- 这是 Office 文档转换依赖问题，不是本轮 PDF final chunk 映射修复导致的问题。

明确结论：

- DOCX 不作为阶段一收口阻塞项。
- 阶段一验收范围先限定为 PDF 主链路：上传、解析、入库、final chunk、基础来源追溯。
- DOCX 归入阶段二/部署依赖完善：安装并配置 LibreOffice，验证 `DOCX -> PDF/中间格式 -> MinerU/RAG-Anything -> LightRAG` 的完整链路。
- 若后续产品要求 MVP 必须支持 DOCX，则需要单独调整阶段一验收范围，并把 LibreOffice 依赖安装、失败提示和 DOCX 回归样本纳入阶段一。
