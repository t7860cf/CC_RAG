# RAG Fusion Platform 完整系统测试报告

当前版本端到端验收：知识库建立、文档入库、索引、检索、来源核验、生命周期与审计

- **报告版本**：V1.0
- **执行日期**：2026-07-17
- **被测版本**：Git HEAD 1d413a0，工作区含历史未提交文档变更
- **验收环境**：Windows / Web 5173 / Acceptance API 8081 / LightRAG 9621 与独立 KB 工作区
- **总体结论**：不通过（入库主链路通过，检索核心用例存在阻断）

# 1. 执行摘要

本轮从空数据库开始，通过前端实际建立“蔡峰”“医学”“项目”三个知识库，完成五份指定文档的上传、上游解析、解析预览、确认入库和 LightRAG 索引，并继续执行文本、表格、图片、多文档检索、来源核验、生命周期、用量审计、异常输入、移动端和自动化回归。

| 验收域 | 结果 | 关键事实 |
| --- | --- | --- |
| 知识库与入库 | 通过 | 3 个正式知识库、5 份文档全部 indexed，共 422 个 final chunks |
| 解析与来源映射 | 基本通过 | 预览共 344 个结构段、194 个预览资产；代表性原文与 chunk 映射可打开 |
| 检索问答 | 不通过 | 7 个 UI 用例中 4 通过、2 失败、1 个表格用例连续 UI 失败但一次 API 诊断成功 |
| 来源核验 | 部分通过 | 文本和图片来源可核验；精确表格问答受检索波动影响 |
| 生命周期 | 通过（含恢复） | 重复文件被阻断；删除首次 busy，原数据回滚，第 3 次重试成功 |
| 审计 | 通过 | 357 条流程事件、272 次模型调用、501,178 token，可筛选、查看详情和导出 CSV |
| 自动化回归 | 通过 | 后端 444 passed；前端 21 passed；生产构建成功 |
| 响应式 | 通过 | 390px 宽度下 4 个核心页面无页面级横向溢出 |

> **结论**：MVP 整体暂不能签署通过。原因不是建库或入库失败，而是“第一份工作”和“三文档比较”这两类核心查询无法形成可核验证据，Table 3 精确值查询还存在同条件重复执行结果不一致。

## 1.1 阻断项

- QRY-BLOCK-01：简历首份工作已经召回正确原文，但字段级数值校验把日期中的 2012、9、2015、8 拆开判断，最终拒绝答案。
- QRY-BLOCK-02：三篇医学文档比较只形成两篇文档的 scope，最终证据包为空，无法回答跨文档比较问题。
- QRY-BLOCK-03：Maturi Table 3 精确值问题首次 UI 拒答、API 诊断重跑成功、第二次 UI 又拒答，稳定性不满足验收。

# 2. 测试范围与策略

## 2.1 范围

- 知识库：创建、列表、汇总、选择、删除。
- 文档入库：PDF、DOCX 上传，画像生成，解析预览，确认入库，后台索引状态收敛。
- 索引结果：final chunk 数、chunk 质量、原文段与 final chunk 对照。
- 检索：简历时间问题、普通正文、精确表格、图片/流程图、多文档比较、长文档模块归纳。
- 来源：答案证据编号、文档、页码、正文/表格/图片资料、原文上下文、图片放大。
- 治理：重复文件、删除恢复、用量审计、筛选、事件详情、CSV 导出、异常输入。
- 工程质量：后端全量 pytest、前端 Vitest、TypeScript/Vite 生产构建、移动端布局。

## 2.2 测试原则

- 使用独立 SQLite 数据库和独立 LightRAG workspace，避免污染现有业务数据。
- 通过真实前端操作产生截图，不用伪造页面或直接写数据库代替主流程。
- 解析预览和最终入库分别取证，不能把 preview chunk 当作 final chunk。
- 查询以答案是否可核验为准，不只检查 HTTP 200。
- 同条件结果不一致按稳定性失败处理，不用一次成功覆盖失败。

## 2.3 测试数据与知识库映射

| 知识库 | 文档 | 格式 | 文件大小 | 测试重点 |
| --- | --- | --- | --- | --- |
| 蔡峰 | 蔡峰_AI项目经理_产品项目复合版cs.pdf | PDF | 515.2 KB | 简历时间线与职责 |
| 医学 | Maturi RK. JAMA Ophthalmol. 2018.pdf | PDF | 355.2 KB | 医学正文、表格、图片、多文档 |
| 医学 | Ozsaygılı C.Int Ophthalmol. 2024.pdf | PDF | 1.2 MB | 医学正文、表格、图片、多文档 |
| 医学 | 邓爱萍2023.9 眼科新进展.pdf | PDF | 1.0 MB | 医学正文、表格、图片、多文档 |
| 项目 | 海南社会管理信息化平台智能运维系统概要设计说明书.docx | DOCX | 12.5 MB | DOCX、长文档、表格图片 |

# 3. 测试环境

| 项目 | 配置 |
| --- | --- |
| 项目目录 | J:\IP\codex\本地RAG\rag-fusion-platform |
| 前端 | http://127.0.0.1:5173 |
| 验收 API | http://127.0.0.1:8081 |
| LightRAG | 主服务 9621；蔡峰 9630；医学 9631；项目 9632 |
| 独立数据库 | J:\IP\codex\本地RAG\rag-fusion-platform\runtime\full-system-acceptance-20260717\rag_fusion_acceptance.sqlite3 |
| 独立工作区 | J:\IP\codex\本地RAG\rag-fusion-platform\runtime\full-system-acceptance-20260717\lightrag-workspaces |
| 模型用量日志 | J:\IP\codex\本地RAG\rag-fusion-platform\runtime\full-system-acceptance-20260717\model_usage.jsonl |
| 截图分辨率 | 桌面 1440x900；移动端 390x844 |

# 4. 知识库建立测试

### TC-KB-001 从空环境建立三个正式知识库

| 字段 | 内容 |
| --- | --- |
| 前置条件 | 独立验收数据库中不存在知识库。 |
| 预期结果 | 三个知识库均创建成功，可被文档入库页和检索页选择。 |
| 实际结果 | 三个知识库创建成功。管理页初始为空，最终列表为 3 个。 |
| 测试结论 | 通过 |

执行步骤

1. 打开知识库管理页并确认列表为空。
2. 依次输入“蔡峰”“医学”“项目”。
3. 每次点击添加并确认新知识库出现在列表。

![图 4-1 空知识库基线](assets/full-system-acceptance-20260717/TC-KB-001-01-empty-knowledge-bases.png)

*图 4-1 空知识库基线*

![图 4-2 创建“蔡峰”知识库](assets/full-system-acceptance-20260717/TC-KB-001-02-created-caifeng.png)

*图 4-2 创建“蔡峰”知识库*

![图 4-3 创建“医学”知识库](assets/full-system-acceptance-20260717/TC-KB-001-03-created-medical.png)

*图 4-3 创建“医学”知识库*

![图 4-4 三个正式知识库创建完成](assets/full-system-acceptance-20260717/TC-KB-001-04-created-all-three.png)

*图 4-4 三个正式知识库创建完成*

# 5. 文档入库测试

统一执行步骤为：选择目标知识库和文件，上传文件，生成上游文件画像，打开解析预览，核对解析文本/预览 chunk/结构化资产，点击确认入库，等待 LightRAG 后台索引状态收敛，最后在知识库管理页核对 final chunk。

| 用例 | 知识库 | 文档 | 画像耗时 | 预览段/chunk/资产 | final chunk | 索引等待 | 结果 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| TC-ING-CF-001 | 蔡峰 | 蔡峰_AI项目经理_产品项目复合版cs.pdf | 3.1 分钟 | 27 / 27 / 6 | 28 | 9.6 分钟 | passed |
| TC-ING-MED-001 | 医学 | Maturi RK. JAMA Ophthalmol. 2018.pdf | 2.4 分钟 | 19 / 19 / 7 | 41 | 40.6 秒 | passed |
| TC-ING-MED-002 | 医学 | Ozsaygılı C.Int Ophthalmol. 2024.pdf | 3.0 分钟 | 15 / 15 / 9 | 28 | 35.7 秒 | passed |
| TC-ING-MED-003 | 医学 | 邓爱萍2023.9 眼科新进展.pdf | 2.1 分钟 | 18 / 18 / 4 | 16 | 10.3 秒 | passed |
| TC-ING-PRJ-001 | 项目 | 海南社会管理信息化平台智能运维系统概要设计说明书.docx | 12.2 分钟 | 265 / 265 / 168 | 309 | 12.4 分钟 | passed |

> TC-ING-CF-001 的 573 秒为测试脚本轮询单文档详情造成的观测偏差。LightRAG 日志显示实际索引约 66 秒；产品只有在文档列表接口中执行状态 reconciliation。该差异不计入产品索引耗时，但说明状态收敛触发点需要在报告中单独说明。

### TC-ING-CF-001 蔡峰简历 PDF

| 字段 | 内容 |
| --- | --- |
| 前置条件 | 知识库“蔡峰”已创建，服务可用。 |
| 预期结果 | 流程无错误；确认入库只表示提交索引，最终状态应在后台完成后变为已入库；final chunk 可查看。 |
| 实际结果 | 状态 indexed；预览 27 段、27 个预览 chunk、6 个资产；final chunk 28 个；平均 274 字。 |
| 测试结论 | 通过 |

执行步骤

1. 选择文件并上传。
2. 生成文件画像。
3. 打开解析预览并检查文本、预览 chunk 与资产。
4. 确认入库。
5. 在知识库管理页核对 indexed 状态和 final chunk。

![TC-ING-CF-001 选择文件](assets/full-system-acceptance-20260717/TC-ING-CF-001-01-file-selected.png)

*TC-ING-CF-001 选择文件*

![TC-ING-CF-001 文件上传完成](assets/full-system-acceptance-20260717/TC-ING-CF-001-02-uploaded.png)

*TC-ING-CF-001 文件上传完成*

![TC-ING-CF-001 上游画像生成完成](assets/full-system-acceptance-20260717/TC-ING-CF-001-03-profile-generated.png)

*TC-ING-CF-001 上游画像生成完成*

![TC-ING-CF-001 解析预览](assets/full-system-acceptance-20260717/TC-ING-CF-001-04-parse-preview.png)

*TC-ING-CF-001 解析预览*

![TC-ING-CF-001 提交 LightRAG 后台索引](assets/full-system-acceptance-20260717/TC-ING-CF-001-05-index-submitted.png)

*TC-ING-CF-001 提交 LightRAG 后台索引*

### TC-ING-MED-001 Maturi 医学 PDF

| 字段 | 内容 |
| --- | --- |
| 前置条件 | 知识库“医学”已创建，服务可用。 |
| 预期结果 | 流程无错误；确认入库只表示提交索引，最终状态应在后台完成后变为已入库；final chunk 可查看。 |
| 实际结果 | 状态 indexed；预览 19 段、19 个预览 chunk、7 个资产；final chunk 41 个；平均 1330 字。 |
| 测试结论 | 通过 |

执行步骤

1. 选择文件并上传。
2. 生成文件画像。
3. 打开解析预览并检查文本、预览 chunk 与资产。
4. 确认入库。
5. 在知识库管理页核对 indexed 状态和 final chunk。

![TC-ING-MED-001 选择文件](assets/full-system-acceptance-20260717/TC-ING-MED-001-01-file-selected.png)

*TC-ING-MED-001 选择文件*

![TC-ING-MED-001 文件上传完成](assets/full-system-acceptance-20260717/TC-ING-MED-001-02-uploaded.png)

*TC-ING-MED-001 文件上传完成*

![TC-ING-MED-001 上游画像生成完成](assets/full-system-acceptance-20260717/TC-ING-MED-001-03-profile-generated.png)

*TC-ING-MED-001 上游画像生成完成*

![TC-ING-MED-001 解析预览](assets/full-system-acceptance-20260717/TC-ING-MED-001-04-parse-preview.png)

*TC-ING-MED-001 解析预览*

![TC-ING-MED-001 提交 LightRAG 后台索引](assets/full-system-acceptance-20260717/TC-ING-MED-001-05-index-submitted.png)

*TC-ING-MED-001 提交 LightRAG 后台索引*

### TC-ING-MED-002 Ozsaygılı 医学 PDF

| 字段 | 内容 |
| --- | --- |
| 前置条件 | 知识库“医学”已创建，服务可用。 |
| 预期结果 | 流程无错误；确认入库只表示提交索引，最终状态应在后台完成后变为已入库；final chunk 可查看。 |
| 实际结果 | 状态 indexed；预览 15 段、15 个预览 chunk、9 个资产；final chunk 28 个；平均 1718 字。 |
| 测试结论 | 通过 |

执行步骤

1. 选择文件并上传。
2. 生成文件画像。
3. 打开解析预览并检查文本、预览 chunk 与资产。
4. 确认入库。
5. 在知识库管理页核对 indexed 状态和 final chunk。

![TC-ING-MED-002 选择文件](assets/full-system-acceptance-20260717/TC-ING-MED-002-01-file-selected.png)

*TC-ING-MED-002 选择文件*

![TC-ING-MED-002 文件上传完成](assets/full-system-acceptance-20260717/TC-ING-MED-002-02-uploaded.png)

*TC-ING-MED-002 文件上传完成*

![TC-ING-MED-002 上游画像生成完成](assets/full-system-acceptance-20260717/TC-ING-MED-002-03-profile-generated.png)

*TC-ING-MED-002 上游画像生成完成*

![TC-ING-MED-002 解析预览](assets/full-system-acceptance-20260717/TC-ING-MED-002-04-parse-preview.png)

*TC-ING-MED-002 解析预览*

![TC-ING-MED-002 提交 LightRAG 后台索引](assets/full-system-acceptance-20260717/TC-ING-MED-002-05-index-submitted.png)

*TC-ING-MED-002 提交 LightRAG 后台索引*

### TC-ING-MED-003 邓爱萍医学 PDF

| 字段 | 内容 |
| --- | --- |
| 前置条件 | 知识库“医学”已创建，服务可用。 |
| 预期结果 | 流程无错误；确认入库只表示提交索引，最终状态应在后台完成后变为已入库；final chunk 可查看。 |
| 实际结果 | 状态 indexed；预览 18 段、18 个预览 chunk、4 个资产；final chunk 16 个；平均 937 字。 |
| 测试结论 | 通过 |

执行步骤

1. 选择文件并上传。
2. 生成文件画像。
3. 打开解析预览并检查文本、预览 chunk 与资产。
4. 确认入库。
5. 在知识库管理页核对 indexed 状态和 final chunk。

![TC-ING-MED-003 选择文件](assets/full-system-acceptance-20260717/TC-ING-MED-003-01-file-selected.png)

*TC-ING-MED-003 选择文件*

![TC-ING-MED-003 文件上传完成](assets/full-system-acceptance-20260717/TC-ING-MED-003-02-uploaded.png)

*TC-ING-MED-003 文件上传完成*

![TC-ING-MED-003 上游画像生成完成](assets/full-system-acceptance-20260717/TC-ING-MED-003-03-profile-generated.png)

*TC-ING-MED-003 上游画像生成完成*

![TC-ING-MED-003 解析预览](assets/full-system-acceptance-20260717/TC-ING-MED-003-04-parse-preview.png)

*TC-ING-MED-003 解析预览*

![TC-ING-MED-003 提交 LightRAG 后台索引](assets/full-system-acceptance-20260717/TC-ING-MED-003-05-index-submitted.png)

*TC-ING-MED-003 提交 LightRAG 后台索引*

### TC-ING-PRJ-001 海南智能运维 DOCX

| 字段 | 内容 |
| --- | --- |
| 前置条件 | 知识库“项目”已创建，服务可用。 |
| 预期结果 | 流程无错误；确认入库只表示提交索引，最终状态应在后台完成后变为已入库；final chunk 可查看。 |
| 实际结果 | 状态 indexed；预览 265 段、265 个预览 chunk、168 个资产；final chunk 309 个；平均 539 字。 |
| 测试结论 | 通过 |

执行步骤

1. 选择文件并上传。
2. 生成文件画像。
3. 打开解析预览并检查文本、预览 chunk 与资产。
4. 确认入库。
5. 在知识库管理页核对 indexed 状态和 final chunk。

![TC-ING-PRJ-001 选择文件](assets/full-system-acceptance-20260717/TC-ING-PRJ-001-01-file-selected.png)

*TC-ING-PRJ-001 选择文件*

![TC-ING-PRJ-001 文件上传完成](assets/full-system-acceptance-20260717/TC-ING-PRJ-001-02-uploaded.png)

*TC-ING-PRJ-001 文件上传完成*

![TC-ING-PRJ-001 上游画像生成完成](assets/full-system-acceptance-20260717/TC-ING-PRJ-001-03-profile-generated.png)

*TC-ING-PRJ-001 上游画像生成完成*

![TC-ING-PRJ-001 解析预览](assets/full-system-acceptance-20260717/TC-ING-PRJ-001-04-parse-preview.png)

*TC-ING-PRJ-001 解析预览*

![TC-ING-PRJ-001 提交 LightRAG 后台索引](assets/full-system-acceptance-20260717/TC-ING-PRJ-001-05-index-submitted.png)

*TC-ING-PRJ-001 提交 LightRAG 后台索引*

# 6. 最终文档与 chunk 质量

| 用例 | 总数 | 平均 | 最短 | 最长 | 过短 | 过长 | 噪声 | 乱码 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| TC-ING-CF-001 | 28 | 274 | 66 | 630 | 2 | 0 | 0 | 0 |
| TC-ING-MED-001 | 41 | 1330 | 14 | 6902 | 9 | 18 | 1 | 0 |
| TC-ING-MED-002 | 28 | 1718 | 10 | 6986 | 1 | 13 | 5 | 0 |
| TC-ING-MED-003 | 16 | 937 | 118 | 4288 | 0 | 4 | 1 | 0 |
| TC-ING-PRJ-001 | 309 | 539 | 6 | 2293 | 55 | 54 | 5 | 0 |

> 五份文档均未检测到乱码。简历 chunk 质量较稳定；三篇医学文档和长 DOCX 存在较多过长/过短 chunk。它们不影响本轮“能否检索和核验”的基础验证，但会扩大召回噪声和上下文成本，列为高优先级质量改进项。

![图 6-CF 蔡峰知识库最终文档与 chunk 汇总](assets/full-system-acceptance-20260717/TC-KB-002-CF-01-indexed-overview.png)

*图 6-CF 蔡峰知识库最终文档与 chunk 汇总*

![图 6-CF-2 蔡峰代表文档详情与 chunk 质量](assets/full-system-acceptance-20260717/TC-KB-002-CF-02-document-detail.png)

*图 6-CF-2 蔡峰代表文档详情与 chunk 质量*

![图 6-CF-3 蔡峰 final chunk 与解析文本对照](assets/full-system-acceptance-20260717/TC-KB-002-CF-03-chunk-source-mapping.png)

*图 6-CF-3 蔡峰 final chunk 与解析文本对照*

![图 6-MED 医学知识库最终文档与 chunk 汇总](assets/full-system-acceptance-20260717/TC-KB-002-MED-01-indexed-overview.png)

*图 6-MED 医学知识库最终文档与 chunk 汇总*

![图 6-MED-2 医学代表文档详情与 chunk 质量](assets/full-system-acceptance-20260717/TC-KB-002-MED-02-document-detail.png)

*图 6-MED-2 医学代表文档详情与 chunk 质量*

![图 6-MED-3 医学 final chunk 与解析文本对照](assets/full-system-acceptance-20260717/TC-KB-002-MED-03-chunk-source-mapping.png)

*图 6-MED-3 医学 final chunk 与解析文本对照*

![图 6-PRJ 项目知识库最终文档与 chunk 汇总](assets/full-system-acceptance-20260717/TC-KB-002-PRJ-01-indexed-overview.png)

*图 6-PRJ 项目知识库最终文档与 chunk 汇总*

![图 6-PRJ-2 项目代表文档详情与 chunk 质量](assets/full-system-acceptance-20260717/TC-KB-002-PRJ-02-document-detail.png)

*图 6-PRJ-2 项目代表文档详情与 chunk 质量*

![图 6-PRJ-3 项目 final chunk 与解析文本对照](assets/full-system-acceptance-20260717/TC-KB-002-PRJ-03-chunk-source-mapping.png)

*图 6-PRJ-3 项目 final chunk 与解析文本对照*

# 7. 检索问答与来源核验

| 用例 | 知识库 | 问题 | 结果 | 证据数 | 资料类型 | 耗时 |
| --- | --- | --- | --- | --- | --- | --- |
| TC-QRY-CF-001 | 蔡峰 | 蔡峰的第一份工作是什么？时间和主要职责是什么？ | 失败 | 0 | - | - |
| TC-QRY-CF-002 | 蔡峰 | 蔡峰最近一份工作是什么？主要负责什么？ | 通过 | 1 | text | 2.0 分钟 |
| TC-QRY-MED-001 | 医学 | Maturi 论文 Table 3 中 Change at 24 wk from randomization visit 的两组 Mean (SD) letters 分别是多少？ | 不稳定 | 0 | - | - |
| TC-QRY-MED-002 | 医学 | Maturi 论文 Figure 1 的流程图说明了什么？ | 通过 | 1 | image | 1.9 分钟 |
| TC-QRY-MED-003 | 医学 | 比较 Maturi 2018、Ozsaygılı 2024 和邓爱萍 2023 三篇文档的研究对象、治疗方案和主要结论。 | 失败 | 0 | - | - |
| TC-QRY-PRJ-001 | 项目 | 该智能运维系统的总体建设目标是什么？ | 通过 | 1 | text | 31.9 秒 |
| TC-QRY-PRJ-002 | 项目 | 系统的主要功能模块和组件职责是什么？ | 通过 | 12 | table, image, table, table, image, image, table, table, image, text, text, text | 2.2 分钟 |

### TC-QRY-CF-001 蔡峰的第一份工作是什么？时间和主要职责是什么？

| 字段 | 内容 |
| --- | --- |
| 前置条件 | 知识库“蔡峰”已完成入库和索引。 |
| 预期结果 | 返回可核验答案，并显示与答案事实直接相关的文档、正文/表格/图片资料。 |
| 实际结果 | 召回内容包含 2012.09-2015.08 的正确工作经历，但字段校验将日期数字拆分后判定 unsupported_numeric_value，重试后仍拒答。 |
| 测试结论 | 失败 |

执行步骤

1. 选择知识库。
2. 输入问题并保持综合模式、证据数 5、候选片段数 20。
3. 点击开始检索。
4. 核对答案与 [E]。
5. 打开来源资料并核对原文、表格或图片。

![TC-QRY-CF-001 首次 UI 失败现场](assets/full-system-acceptance-20260717/TC-QRY-CF-001-99-failure.png)

*TC-QRY-CF-001 首次 UI 失败现场*

### TC-QRY-CF-002 蔡峰最近一份工作是什么？主要负责什么？

| 字段 | 内容 |
| --- | --- |
| 前置条件 | 知识库“蔡峰”已完成入库和索引。 |
| 预期结果 | 返回与问题直接相关的答案，资料类型包含 text；答案中的每个 [E] 都能打开来源。 |
| 实际结果 | 回答最近一份工作，E1 对应简历正文；来源弹窗返回 7 个相关段落，无缺失证据绑定。 |
| 测试结论 | 通过 |

执行步骤

1. 选择知识库。
2. 输入问题并保持综合模式、证据数 5、候选片段数 20。
3. 点击开始检索。
4. 核对答案与 [E]。
5. 打开来源资料并核对原文、表格或图片。

![TC-QRY-CF-002 答案与来源卡片](assets/full-system-acceptance-20260717/TC-QRY-CF-002-01-answer-and-sources.png)

*TC-QRY-CF-002 答案与来源卡片*

![TC-QRY-CF-002 来源核验弹窗](assets/full-system-acceptance-20260717/TC-QRY-CF-002-02-source-verification.png)

*TC-QRY-CF-002 来源核验弹窗*

### TC-QRY-MED-001 Maturi 论文 Table 3 中 Change at 24 wk from randomization visit 的两组 Mean (SD) letters 分别是多少？

| 字段 | 内容 |
| --- | --- |
| 前置条件 | 知识库“医学”已完成入库和索引。 |
| 预期结果 | 返回可核验答案，并显示与答案事实直接相关的文档、正文/表格/图片资料。 |
| 实际结果 | 首次 UI 拒答；API 诊断重跑以 E3/E4 正确返回 2.7 (9.8) 和 3.0 (7.1)；第二次 UI 重跑再次拒答。 |
| 测试结论 | 不稳定 |

执行步骤

1. 选择知识库。
2. 输入问题并保持综合模式、证据数 5、候选片段数 20。
3. 点击开始检索。
4. 核对答案与 [E]。
5. 打开来源资料并核对原文、表格或图片。

![TC-QRY-MED-001 首次 UI 失败现场](assets/full-system-acceptance-20260717/TC-QRY-MED-001-99-failure.png)

*TC-QRY-MED-001 首次 UI 失败现场*

![TC-QRY-MED-001 第二次 UI 重跑仍拒答](assets/full-system-acceptance-20260717/TC-QRY-MED-001-R1-01-answer-and-sources.png)

*TC-QRY-MED-001 第二次 UI 重跑仍拒答*

### TC-QRY-MED-002 Maturi 论文 Figure 1 的流程图说明了什么？

| 字段 | 内容 |
| --- | --- |
| 前置条件 | 知识库“医学”已完成入库和索引。 |
| 预期结果 | 返回与问题直接相关的答案，资料类型包含 image；答案中的每个 [E] 都能打开来源。 |
| 实际结果 | E1 为 Figure 1 图片资产，答案描述患者筛选、随机分组和随访流程；来源弹窗可显示图片并放大。 |
| 测试结论 | 通过 |

执行步骤

1. 选择知识库。
2. 输入问题并保持综合模式、证据数 5、候选片段数 20。
3. 点击开始检索。
4. 核对答案与 [E]。
5. 打开来源资料并核对原文、表格或图片。

![TC-QRY-MED-002 答案与来源卡片](assets/full-system-acceptance-20260717/TC-QRY-MED-002-01-answer-and-sources.png)

*TC-QRY-MED-002 答案与来源卡片*

![TC-QRY-MED-002 来源核验弹窗](assets/full-system-acceptance-20260717/TC-QRY-MED-002-02-source-verification.png)

*TC-QRY-MED-002 来源核验弹窗*

![TC-QRY-MED-002 图片原始比例查看](assets/full-system-acceptance-20260717/TC-QRY-MED-002-03-image-lightbox-100.png)

*TC-QRY-MED-002 图片原始比例查看*

![TC-QRY-MED-002 图片放大至 150%](assets/full-system-acceptance-20260717/TC-QRY-MED-002-04-image-lightbox-150.png)

*TC-QRY-MED-002 图片放大至 150%*

### TC-QRY-MED-003 比较 Maturi 2018、Ozsaygılı 2024 和邓爱萍 2023 三篇文档的研究对象、治疗方案和主要结论。

| 字段 | 内容 |
| --- | --- |
| 前置条件 | 知识库“医学”已完成入库和索引。 |
| 预期结果 | 返回可核验答案，并显示与答案事实直接相关的文档、正文/表格/图片资料。 |
| 实际结果 | 文档 scope 只包含 Maturi 与 Ozsaygılı 两篇，未包含邓爱萍文档；最终证据包为空。 |
| 测试结论 | 失败 |

执行步骤

1. 选择知识库。
2. 输入问题并保持综合模式、证据数 5、候选片段数 20。
3. 点击开始检索。
4. 核对答案与 [E]。
5. 打开来源资料并核对原文、表格或图片。

![TC-QRY-MED-003 首次 UI 失败现场](assets/full-system-acceptance-20260717/TC-QRY-MED-003-99-failure.png)

*TC-QRY-MED-003 首次 UI 失败现场*

### TC-QRY-PRJ-001 该智能运维系统的总体建设目标是什么？

| 字段 | 内容 |
| --- | --- |
| 前置条件 | 知识库“项目”已完成入库和索引。 |
| 预期结果 | 返回与问题直接相关的答案，资料类型包含 text；答案中的每个 [E] 都能打开来源。 |
| 实际结果 | E1 对应 DOCX 正文，总体建设目标可核验。 |
| 测试结论 | 通过 |

执行步骤

1. 选择知识库。
2. 输入问题并保持综合模式、证据数 5、候选片段数 20。
3. 点击开始检索。
4. 核对答案与 [E]。
5. 打开来源资料并核对原文、表格或图片。

![TC-QRY-PRJ-001 答案与来源卡片](assets/full-system-acceptance-20260717/TC-QRY-PRJ-001-01-answer-and-sources.png)

*TC-QRY-PRJ-001 答案与来源卡片*

![TC-QRY-PRJ-001 来源核验弹窗](assets/full-system-acceptance-20260717/TC-QRY-PRJ-001-02-source-verification.png)

*TC-QRY-PRJ-001 来源核验弹窗*

### TC-QRY-PRJ-002 系统的主要功能模块和组件职责是什么？

| 字段 | 内容 |
| --- | --- |
| 前置条件 | 知识库“项目”已完成入库和索引。 |
| 预期结果 | 返回与问题直接相关的答案，资料类型包含 text；答案中的每个 [E] 都能打开来源。 |
| 实际结果 | 答案覆盖模块与职责，12 个证据编号全部有绑定，资料类型含正文、表格和图片。 |
| 测试结论 | 通过 |

执行步骤

1. 选择知识库。
2. 输入问题并保持综合模式、证据数 5、候选片段数 20。
3. 点击开始检索。
4. 核对答案与 [E]。
5. 打开来源资料并核对原文、表格或图片。

![TC-QRY-PRJ-002 答案与来源卡片](assets/full-system-acceptance-20260717/TC-QRY-PRJ-002-01-answer-and-sources.png)

*TC-QRY-PRJ-002 答案与来源卡片*

![TC-QRY-PRJ-002 来源核验弹窗](assets/full-system-acceptance-20260717/TC-QRY-PRJ-002-02-source-verification.png)

*TC-QRY-PRJ-002 来源核验弹窗*

## 7.1 失败查询诊断

| 用例 | 候选证据 | 最终证据 | 答案路径 | 绑定状态 | 关键诊断 |
| --- | --- | --- | --- | --- | --- |
| TC-QRY-CF-001 | 0 | 0 | insufficient_evidence | rejected | unsupported_numeric_value: 2012, 9, 2015, 8 |
| TC-QRY-MED-001 | 2 | 2 | lightrag_bound_answer | valid | 诊断重跑 valid，E3/E4；但 UI 两次均拒答 |
| TC-QRY-MED-003 | 0 | 0 | insufficient_evidence | rejected | document_scope_ids 只有 2 个，缺少第三篇 |

# 8. 生命周期与异常恢复

### TC-LIFE-001~004 临时知识库、重复文件、删除文档和删除知识库

| 字段 | 内容 |
| --- | --- |
| 前置条件 | 三个正式知识库保持不变；另建临时知识库。 |
| 预期结果 | 重复文件不重复建索引；删除失败时恢复原状态；重试成功后本地数据、上游索引和工作区均清理。 |
| 实际结果 | 重复文件面板正确显示已有版本。文档删除首次返回 busy，产品恢复文档状态并将操作设为 pending_retry；第 3 次尝试成功。临时知识库最终删除。 |
| 测试结论 | 通过（验证了可恢复路径） |

执行步骤

1. 创建临时知识库。
2. 上传并入库小型 PDF。
3. 再次上传同一文件，检查重复文件面板。
4. 删除文档。
5. 遇到 LightRAG busy 时保留现场并重试同一操作。
6. 删除临时知识库。

![临时知识库创建](assets/full-system-acceptance-20260717/TC-LIFE-001-01-temporary-kb-created.png)

*临时知识库创建*

![临时文档上传](assets/full-system-acceptance-20260717/TC-LIFE-001-02-temporary-document-uploaded.png)

*临时文档上传*

![临时文档解析预览](assets/full-system-acceptance-20260717/TC-LIFE-001-03-temporary-parse-preview.png)

*临时文档解析预览*

![临时文档提交索引](assets/full-system-acceptance-20260717/TC-LIFE-001-04-temporary-index-submitted.png)

*临时文档提交索引*

![重复文件保护面板](assets/full-system-acceptance-20260717/TC-LIFE-002-01-duplicate-file-guard.png)

*重复文件保护面板*

![删除文档前](assets/full-system-acceptance-20260717/TC-LIFE-003-01-before-document-delete.png)

*删除文档前*

![删除重试成功后文档已清理](assets/full-system-acceptance-20260717/TC-LIFE-003-02-document-delete-recovered.png)

*删除重试成功后文档已清理*

![临时知识库已删除](assets/full-system-acceptance-20260717/TC-LIFE-004-01-temporary-kb-deleted.png)

*临时知识库已删除*

# 9. 用量审计

| 指标 | 结果 |
| --- | --- |
| 模型调用 | 272 |
| 模型 token | 501,178 |
| Cache hit / miss | 0 / 272 |
| 操作事件 | 357 条 |
| 筛选验证 | 医学 + query_data 返回 5 条 |
| 导出 | CSV 链接包含日期、知识库、操作等筛选参数 |

> 审计页面能够区分流程事件与模型调用，记录 provider、model、operation、stage、status、token、correlation ID 及关联知识库/文档/查询。rerank 事件存在，但上游实际 rerank 状态仍标记 unknown_unobservable，这属于观测完整性风险。

![用量审计总览、趋势和操作事件](assets/full-system-acceptance-20260717/TC-AUD-001-01-usage-overview.png)

*用量审计总览、趋势和操作事件*

![单条操作事件详情](assets/full-system-acceptance-20260717/TC-AUD-001-02-event-detail.png)

*单条操作事件详情*

![按医学知识库和 query_data 操作筛选](assets/full-system-acceptance-20260717/TC-AUD-002-01-filtered-query-events.png)

*按医学知识库和 query_data 操作筛选*

# 10. 异常输入与响应式

| 用例 | 场景 | 预期 | 实际 | 结果 |
| --- | --- | --- | --- | --- |
| TC-ERR-001 | 未选择文件点击上传 | 阻止请求并提示 | 提示“请选择一个要入库的文件。” | 通过 |
| TC-ERR-002 | 空问题点击检索 | 阻止请求并提示 | 提示“请输入要检索的问题” | 通过 |

![未选择文件的前端校验](assets/full-system-acceptance-20260717/TC-ERR-001-01-upload-without-file.png)

*未选择文件的前端校验*

![空问题的前端校验](assets/full-system-acceptance-20260717/TC-ERR-002-01-empty-query.png)

*空问题的前端校验*

| 用例 | 页面 | 视口 | 文档宽 | 横向溢出 | 结果 |
| --- | --- | --- | --- | --- | --- |
| TC-RWD-001 | knowledge-bases | 390x844 | 390 | 否 | 通过 |
| TC-RWD-002 | document-ingestion | 390x844 | 390 | 否 | 通过 |
| TC-RWD-003 | query | 390x844 | 390 | 否 | 通过 |
| TC-RWD-004 | settings | 390x844 | 390 | 否 | 通过 |

![TC-RWD-001 移动端 knowledge-bases 页面](assets/full-system-acceptance-20260717/TC-RWD-001-01-mobile-knowledge-bases.png)

*TC-RWD-001 移动端 knowledge-bases 页面*

![TC-RWD-002 移动端 document-ingestion 页面](assets/full-system-acceptance-20260717/TC-RWD-002-01-mobile-document-ingestion.png)

*TC-RWD-002 移动端 document-ingestion 页面*

![TC-RWD-003 移动端 query 页面](assets/full-system-acceptance-20260717/TC-RWD-003-01-mobile-query.png)

*TC-RWD-003 移动端 query 页面*

![TC-RWD-004 移动端 settings 页面](assets/full-system-acceptance-20260717/TC-RWD-004-01-mobile-settings.png)

*TC-RWD-004 移动端 settings 页面*

# 11. 自动化回归与构建

| 检查项 | 命令 | 结果 |
| --- | --- | --- |
| 后端测试 | .venv/Scripts/python.exe -m pytest -q | 444 passed，2 subtests passed，50.31 秒 |
| 前端测试 | npm --prefix apps/web test -- --run | 5 个文件、21 个测试全部通过 |
| 生产构建 | npm --prefix apps/web run build | TypeScript + Vite 构建成功，1607 modules transformed |

原始输出：J:\IP\codex\本地RAG\rag-fusion-platform\runtime\full-system-acceptance-20260717\backend-pytest.txt；J:\IP\codex\本地RAG\rag-fusion-platform\runtime\full-system-acceptance-20260717\frontend-tests.txt；J:\IP\codex\本地RAG\rag-fusion-platform\runtime\full-system-acceptance-20260717\frontend-build.txt。

# 12. 缺陷与风险清单

| 编号 | 级别 | 现象 | 事实原因 | 建议 |
| --- | --- | --- | --- | --- |
| BUG-QRY-001 | P0 | 首份工作问题拒答 | 正确经历已召回，但日期数值被字段校验误判为无证据 | 日期/时间范围按结构化整体校验；支持同一证据组跨 token 验证 |
| BUG-QRY-002 | P0 | 三文档比较拒答 | scope 只覆盖两篇，未形成分文档证据包 | 先按文档拆分子查询，每篇至少形成一个证据，再做受控汇总 |
| BUG-QRY-003 | P0 | Table 3 同条件结果波动 | 两次 UI 拒答，一次 API 重跑成功，候选和绑定结果不稳定 | 固定 query_data 候选快照并记录排序；对精确表格查询增加结构化资产优先和确定性回归 |
| BUG-KB-001 | P1 | 未访问的知识库卡片显示 0 篇/0 chunk | 汇总按选择懒加载，未加载值被渲染为 0 | 显示“未加载”或批量获取摘要，不能用 0 代替未知 |
| RISK-CHK-001 | P1 | 医学/长 DOCX 过长和过短 chunk 较多 | 结构化表格、图片文本与正文在 final chunk 中聚合差异大 | 阶段四建立通用 chunk 质量门禁和文档类型回归集 |
| RISK-PERF-001 | P1 | 13 MB DOCX 全链路约 24.9 分钟 | LibreOffice 转换、MinerU 和 112 个 drawing VLM 处理耗时 | 前端显示分阶段进度；缓存转换与 VLM；建立体量基线 |
| RISK-AUD-001 | P2 | rerank 实际状态不可观测 | 产品审计仅看到 unknown_unobservable | 补齐上游 rerank 请求/响应状态和失败降级原因 |
| RISK-LIFE-001 | P2 | 删除可能返回 busy | LightRAG 正忙时拒绝删除 | 现有 pending_retry 机制有效；增加自动指数退避和 UI 重试提示 |

# 13. 验收结论与复测入口

> **结论**：不通过（入库主链路通过，检索核心用例存在阻断）

知识库创建、PDF/DOCX 入库、MinerU/RAG-Anything 解析、LightRAG 索引、final chunk 管理、正文和图片来源核验、生命周期恢复、审计及工程回归均具备可验证结果。当前不能收口的部分集中在查询证据形成与字段校验，而不是入库主链路。

## 13.1 必须修复后复测

- 同一简历问题连续执行 5 次，均返回 2012.09-2015.08、公司、职位与职责，并且日期由同一证据支持。
- 三篇医学文档比较必须分别命中三篇文档，每篇至少一个证据；缺任一文档时明确提示缺少哪篇，不能静默丢失。
- Table 3 精确值问题连续执行 5 次，答案和值一致，来源为 Table 3 资产或包含该精确行的结构化表格证据。
- 修复后重新执行本报告第 7 节全部 7 个查询用例；要求 7/7 通过且无无关来源。

## 13.2 可后续优化

- 长文档索引性能和分阶段进度展示。
- 医学论文和长 DOCX 的 chunk 长短分布优化。
- 知识库卡片的未知/未加载状态显示。
- rerank 上游可观测性、自动删除重试和缓存命中率。

# 附录 A. 事实文件

| 类型 | 路径 |
| --- | --- |
| 入库结果 | J:\IP\codex\本地RAG\rag-fusion-platform\runtime\full-system-acceptance-20260717\ingestion-results.json |
| UI 查询结果 | J:\IP\codex\本地RAG\rag-fusion-platform\runtime\full-system-acceptance-20260717\query-results.json |
| 失败查询诊断 | J:\IP\codex\本地RAG\rag-fusion-platform\runtime\full-system-acceptance-20260717\failed-query-diagnostics.json |
| 管理/审计结果 | J:\IP\codex\本地RAG\rag-fusion-platform\runtime\full-system-acceptance-20260717\management-audit-results.json |
| 生命周期结果 | J:\IP\codex\本地RAG\rag-fusion-platform\runtime\full-system-acceptance-20260717\lifecycle-results.json |
| 异常/响应式结果 | J:\IP\codex\本地RAG\rag-fusion-platform\runtime\full-system-acceptance-20260717\errors-responsive-results.json |
| 截图目录 | J:\IP\codex\本地RAG\rag-fusion-platform\docs\test-reports\assets\full-system-acceptance-20260717 |
