# RAG Fusion 当前产品交接

> 更新时间：2026-07-20
> 用途：新对话的首要上下文入口。新对话应先完整读取本文件，再读取本文列出的测试报告和原始数据。
> 重要修正：2026-07-17 发现的 3 个检索 P0 已按通用规则完成代码修复和自动化回归。2026-07-20 隔离复测中 Q1、Q3 均 5/5 通过，Q5 首批 4/5 通过、其中 1 次因模型生成范围引用和未引用总结而安全拒答；随后补测通过，形成连续 5 次 Q5 通过。**核心 P0 已解除，但尚未重跑完整 7/7 UI 矩阵，因此阶段三暂不正式签署收口。**

## 1. 当前事实快照

| 项目 | 当前事实 |
| --- | --- |
| 产品 | RAG Fusion 本地 RAG 平台 |
| 有效项目目录 | `J:\IP\codex\本地RAG\rag-fusion-platform` |
| Git 分支 | `main` |
| 产品代码基线 | 业务代码 `63d2c6d`；实施计划 `34ea8d2` |
| LightRAG 基线 | `J:\IP\codex\本地RAG\upstream\LightRAG`，HEAD `7a3e61c7` |
| RAG-Anything 基线 | `J:\IP\codex\本地RAG\upstream\RAG-Anything`，HEAD `32eef6e` |
| 上游代码索引 | LightRAG 和 RAG-Anything 目录均已有 `.codegraph`，后续上游顾问应复用现有索引 |
| 当前验收结论 | **核心 P0 已解除；等待完整 7/7 UI 回归后重新判定阶段三和 MVP** |
| 当前主任务 | 重跑完整 7/7 UI 矩阵；保留 Q5 偶发安全拒答证据，不通过放宽绑定规则掩盖它 |
| 部署口径 | Windows 本地单机 MVP |

### 1.1 当前服务快照

2026-07-20 验收结束后，`5173`、`8081`、`9621`、`9630`、`9631`、`9632` 均已停止监听。
新对话启动服务前仍必须重新核验端口。独立验收 SQLite、workspace、JSON 和原始截图均保留，
没有重建或覆盖。

## 2. 权威资料顺序

发生文档冲突时按以下顺序判断，排在前面的优先：

1. 本文件：`handoff/CURRENT_PRODUCT_HANDOFF.md`
2. 完整测试报告：`docs/test-reports/RAG-Fusion-完整系统测试报告-2026-07-17.md`
3. 同步 Word 报告：`docs/test-reports/RAG-Fusion-完整系统测试报告-2026-07-17.docx`
4. 原始验收 JSON、SQLite 和日志：`runtime/full-system-acceptance-20260717/`
5. 当前产品代码与 LightRAG 本地补丁
6. 2026-07-17 之前的阶段进度、日报和设计文档

以下旧判断不得继续引用：

- “阶段三已经完整验收通过”
- “阶段一到三全部收口，因此只剩阶段四功能”
- “当前服务未启动”
- “一次 API 成功即可覆盖同条件 UI 失败”

## 3. 产品定位和边界

RAG Fusion 是独立产品化的本地 RAG 平台，当前主链路为：

```text
知识库创建
  -> 文档上传
  -> 文件画像
  -> RAG-Anything / MinerU 解析
  -> 解析文本、content_list、表格和图片资产预览
  -> 用户确认入库
  -> LightRAG final chunk、向量和图谱索引
  -> /query/data 检索候选
  -> 带 [E] 的证据约束答案
  -> 正文、表格或图片来源核验
  -> 生命周期和模型调用审计
```
架构边界：

- RAG-Anything/MinerU 负责解析，不在产品层重写 PDF/DOCX 解析器。
- LightRAG 负责 final chunk、向量、图谱、检索和上游答案证据绑定。
- 产品层负责适配、编排、状态收敛、查询规划、证据合同校验、来源投影、生命周期、审计和 UI。
- 产品层不能为了某篇简历、某篇医学论文或某个问题写定向答案规则。
- 可以在产品层实现通用查询规划和通用证据合同，但不能复制第二套检索引擎。

用户最终期望：

```text
返回一个答案
  -> 答案中的事实都有 [E] 来源
  -> 点击 [E] 能看到文档和页码
  -> 来源可能是正文段落、结构化表格或真实图片
  -> 用户不需要看到 block、chunk、bbox、调试字段和内部映射 ID
```

## 4. 四阶段路线和当前真实状态

### 4.1 阶段一：文档入库事实链

目标：

```text
上传 -> 解析预览 -> 人工确认 -> LightRAG 后台索引
     -> doc status 收敛 -> final chunk 可查看
```

当前状态：**通过，可维持收口结论。**

已验证：

- PDF、DOCX 上传和文件画像。
- RAG-Anything/MinerU 解析预览。
- `parse-preview` 不等于正式入库。
- `confirm-index` 只表示提交后台索引，不应立即冒充索引完成。
- LightRAG final chunk 和 doc status 是正式入库事实源。
- 3 个知识库、5 份真实文档全部 indexed，共 422 个 final chunks。
- DOCX 通过 LibreOffice 转换后进入统一链路。

注意：解析预览 chunk 与 final chunk 不要求 1:1。数量不同不是缺陷；错序、截断、塌缩、来源丢失才是缺陷。

### 4.2 阶段二：来源核验和结构化资产

目标：

```text
answer [E]
  -> LightRAG reference / final chunk / multimodal chunk
  -> sidecar refs / asset refs
  -> blocks.jsonl / source blocks
  -> 正文、表格、图片、页码和上下文
```

当前状态：**基本通过，可维持收口结论。**

已验证：

- 正文来源弹窗。
- 表格资产展示。
- 图片和流程图展示。
- 图片点击、100%/150% 查看。
- 原文上下文和页码。
- 长表格滚动和宽表格横向滚动。

剩余影响主要来自检索是否稳定选中正确证据，而不是弹窗本身。

### 4.3 阶段三：检索问答和证据闭环

目标：基于 LightRAG `/query/data` 形成稳定、可核验、无虚假来源的正文/表格/图片/多文档答案。

当前状态：**核心 P0 已解除，等待完整 7/7 UI 回归后收口。**

当前 evidence-first 链路：

```text
用户问题
  -> 产品层意图和参数规划
  -> LightRAG /query/data
  -> 必要时受控 vector fallback
  -> LightRAG 生成带 E 编号答案
  -> chunk-bindings-v18 evidence bindings
  -> 产品层验证版本、状态、ID、顺序和文档 scope
  -> 验证通过才发布
  -> 验证失败则 fail closed
```

该方向不应回退成“产品层拿一批片段，再完全自建问答引擎”。当前问题是证据合同的三个通用边界没有稳定处理。

### 4.4 阶段四：产品化收口

已经存在并通过独立验收的能力：

- 生命周期：重复文件阻断、文档删除、失败回滚和重试。
- 用量审计：操作事件、模型调用、token、筛选、详情和 CSV。
- 异常输入：未选文件、空问题。
- 移动端：390x844 下四个核心页面无页面级横向溢出。
- 后端、前端和生产构建回归。

仍未完整完成：

- 图谱产品页。
- rerank 上游真实状态的完整可观测性。
- 自动删除退避、预算和超时告警、依赖健康诊断。
- 以 7/7 查询回归为前置条件的正式发布门禁。

阶段四已有功能不代表可以绕过阶段三 P0。

## 5. 2026-07-17 独立完整验收

### 5.1 验收环境

| 项目 | 路径 |
| --- | --- |
| SQLite | `runtime/full-system-acceptance-20260717/rag_fusion_acceptance.sqlite3` |
| LightRAG workspaces | `runtime/full-system-acceptance-20260717/lightrag-workspaces` |
| 模型用量日志 | `runtime/full-system-acceptance-20260717/model_usage.jsonl` |
| API 启动脚本 | `runtime/full-system-acceptance-20260717/start-acceptance-api.ps1` |
| 测试截图 | `docs/test-reports/assets/full-system-acceptance-20260717/` |

### 5.2 正式数据

| 知识库 | 文档 | 状态 | 预览段 / chunk / 资产 | final chunk |
| --- | --- | --- | ---: | ---: |
| 蔡峰 | 蔡峰_AI项目经理_产品项目复合版cs.pdf | indexed | 27 / 27 / 6 | 28 |
| 医学 | Maturi RK. JAMA Ophthalmol. 2018.pdf | indexed | 19 / 19 / 7 | 41 |
| 医学 | Ozsaygılı C.Int Ophthalmol. 2024.pdf | indexed | 15 / 15 / 9 | 28 |
| 医学 | 邓爱萍2023.9 眼科新进展.pdf | indexed | 18 / 18 / 4 | 16 |
| 项目 | 海南社会管理信息化平台智能运维系统概要设计说明书.docx | indexed | 265 / 265 / 168 | 309 |

### 5.3 验收结果摘要

| 验收域 | 结果 | 事实 |
| --- | --- | --- |
| 建库和入库 | 通过 | 3 个正式知识库、5 份文档、422 final chunks |
| 来源映射 | 基本通过 | 代表性正文、表格和图片来源均可打开 |
| 查询 | 不通过 | 7 个 UI 用例中 4 通过、2 失败、1 个不稳定 |
| 生命周期 | 通过（含恢复） | 删除第一次 busy，回滚后第 3 次成功 |
| 审计 | 通过 | 357 个事件、272 次模型调用、501,178 token |
| 自动化 | 通过 | 后端 444 passed；前端 21 passed；构建成功 |
| 响应式 | 通过 | 4 个核心页面在 390px 无横向溢出 |

### 5.4 2026-07-20 检索加固复测

已提交的修复：

- 产品 `0c13542`：识别问题中明确提到的全部文档；
- 产品 `63d2c6d`：透传最终文档覆盖诊断；
- LightRAG `5580f6d8`：等价日期规范化；
- LightRAG `eb3d9b67`：表格脚注和噪声表头规范化；
- LightRAG `6e6d94bc`：显式多文档候选扩展和最终上下文均衡；
- LightRAG `181729c5`：最终文档覆盖不完整时在模型调用前 fail closed；
- LightRAG `7a3e61c7`：问题提供的出版年份可作标签，同时排除无关表格行的精度碰撞。

自动化结果：

- LightRAG 严格事实校验聚焦：19 passed；
- LightRAG evidence binding：59 passed；
- LightRAG 根级、绑定参数和 query 路由扩展回归：86 passed；
- 产品后端：447 passed，2 subtests passed；
- 前端：5 files、21 tests passed；
- TypeScript + Vite 生产构建成功，1607 modules transformed。

隔离 API 复测没有生成截图，也没有覆盖 2026-07-17 原始证据：

| 用例 | 主批次 | 补充验证 | 结论 |
| --- | ---: | ---: | --- |
| Q1 | 5/5 | - | 日期、v18、E 编号和蔡峰来源均通过 |
| Q3 | 5/5 | - | `2.7 (9.8)`、`3.0 (7.1)`、表格 citation 和来源接口均通过 |
| Q5 | 4/5 | 1/1 | 主批次一次安全拒答后，形成连续 5 次通过；三文档覆盖均为 3/3 |

Q5 唯一拒答轮的 `document_coverage` 是 complete 3/3，本次修复的
`unsupported_date(2018/2023/2024)` 和 `2.089 0 -> 2 0` 误判计数均为 0。拒答原因是
模型生成了协议不支持的 `[E11-E16]` 范围引用、一个未引用总结，以及把 `24周` 绑定到
不含该数值的证据；系统正确 fail closed，没有发布错误答案。该现象属于剩余可用性波动，
不能通过放宽 E 编号、未引用段落或数字校验来消除。

新证据：

- `runtime/retrieval-hardening-verification-20260720.json`
- `runtime/retrieval-hardening-q5-supplemental-20260720.json`
- `runtime/retrieval-hardening-q5-stability-20260720.json`（修复前诊断）

## 6. 三个 P0 问题及修复记录

以下各节保留 2026-07-17 的原始复现、根因和禁止方案，作为历史诊断记录；它们不再是
待实施项。当前状态以 5.4 和第 10 节为准。

### 6.1 P0-1：首份工作日期被数值校验误杀（已修复）

复现问题：

```text
蔡峰的第一份工作是什么？时间和主要职责是什么？
```

已确认事实：

- 原始检索已召回正确经历。
- 正确内容包括 `2012.09-2015.08`、南京仁齐科技有限责任公司、研发工程师及职责。
- 失败不是召回不到，而是证据验证阶段把日期拆成 `2012`、`9`、`2015`、`8`。
- 上游 binding 报告 `unsupported_numeric_value`，产品随后按 fail-closed 拒答。

根因层级：

- 主要根因位于 LightRAG 本地证据校验：`upstream/LightRAG/lightrag/evidence_binding.py`，当前错误生成位置约在 548 行。
- 相关回归：`upstream/LightRAG/tests/test_evidence_binding.py`。
- 产品层 `apps/api/rag_fusion_api/main.py` 只消费 binding 状态并拒绝无效答案，不应简单绕过校验。

稳妥解决方向：

1. 在上游 evidence binding 中增加通用的结构化数字语义。
2. 日期、日期区间、版本号、编号、百分数和普通度量值应分型验证。
3. `2012.09-2015.08` 必须作为日期范围整体，在同一证据上下文中核验，不能拆成四个互不相关数值。
4. 保留对真正幻觉数字的拒绝能力，不能关闭数值校验。
5. 先写最小回归测试，再修改实现。

禁止方案：

- 为“蔡峰”“第一份工作”或 `2012.09` 写关键词白名单。
- 产品层忽略所有 `unsupported_numeric_value`。
- 为了让答案通过而关闭 fail-closed。

验收标准：

- 同一问题连续执行 5 次，均返回正确公司、职位、`2012.09-2015.08` 和职责。
- 日期与职责由同一证据或明确的证据组合支持。
- 另外增加普通数值幻觉反例，仍应被拒绝。

### 6.2 P0-2：三文档比较只覆盖两篇文档（已修复）

复现问题：

```text
比较 Maturi 2018、Ozsaygili 2024 和邓爱萍 2023 三篇文档的研究对象、治疗方案和主要结论。
```

已确认事实：

- 医学知识库中三篇文档都已 indexed。
- 查询结果的 `document_scope_ids` 只形成两篇文档。
- 第三篇没有进入最终证据包，最终答案按证据不足拒绝。
- 这是多文档 coverage 问题，不是前端来源弹窗问题。

关键产品代码入口：

- `apps/api/rag_fusion_api/main.py:5830`：从命中文档形成 `document_scope_ids`。
- `apps/api/rag_fusion_api/main.py:5921-5991`：binding 和文档 scope 校验。
- `apps/api/rag_fusion_api/main.py:6070` 附近：调用 LightRAG `query_data`。
- `apps/api/rag_fusion_api/lightrag_client.py:205`：`query_data` 参数和返回映射。

稳妥解决方向：

1. 将“显式多文档比较”识别为通用查询类型，不绑定具体论文名。
2. 先解析用户明确点名的目标文档集合。
3. 对每个目标文档分别执行受 scope 约束的检索，每篇至少形成一个有效证据。
4. 所有文档证据齐备后再做跨文档汇总。
5. 某篇缺失时明确指出缺少哪篇，不能静默漏掉后生成看似完整的比较。
6. 最终引用必须覆盖每篇目标文档。

禁止方案：

- 增加只识别这三篇论文标题的正则。
- 一次混合检索后假定 top-k 自然覆盖全部文档。
- 缺一篇时仍输出三篇比较结论。

验收标准：

- 三篇比较答案必须明确分列三篇文档。
- 每篇至少一个有效来源，最终 `document_scope_ids` 覆盖三篇。
- 删除或停用任一文档后，系统应明确提示该文档缺失。
- 另用两篇和四篇文档测试同一通用逻辑。

### 6.3 P0-3：Table 3 精确表格查询不稳定（已修复）

复现问题：

```text
Maturi 论文 Table 3 中 Change at 24 wk from randomization visit 的两组 Mean (SD) letters 分别是多少？
```

正确答案：

- Dexamethasone + Ranibizumab：`2.7 (9.8)`
- Sham Treatment + Ranibizumab：`3.0 (7.1)`

已确认事实：

- 第一次 UI 查询拒答。
- API 诊断重跑曾正确返回 E3/E4 和两个精确值。
- 同条件第二次 UI 又拒答。
- 数据、表格资产和正确数值存在，但候选、排序、表格行选择或 binding 结果不稳定。
- 一次 API 成功不能覆盖两次 UI 失败，因此本用例判定“不稳定”。

相关代码入口：

- 产品调用和合同校验：`apps/api/rag_fusion_api/lightrag_client.py`、`apps/api/rag_fusion_api/main.py`。
- 上游答案和 binding：`upstream/LightRAG/lightrag/operate.py`、`upstream/LightRAG/lightrag/evidence_binding.py`。
- 上游 API 返回：`upstream/LightRAG/lightrag/api/routers/query_routes.py`。

稳妥解决方向：

1. 把“表号 + 行标签 + 指标 + 组别”作为通用结构化表格查询条件。
2. 候选阶段优先锁定对应 table asset，而不是依赖相邻正文碰巧包含数值。
3. 表格候选排序必须稳定；同分候选使用固定的文档、页码、资产 ID 顺序。
4. 最终 binding 应绑定到包含该行和对应列的结构化表格证据。
5. 不要为 Table 3 或这两个具体数值写答案模板。

验收标准：

- 同一问题连续执行 5 次，答案和证据类型完全一致。
- 两个值、正负号、小数精度和组别均正确。
- 来源必须为 Table 3 资产，或包含对应结构化行的表格证据。
- 增加另一张表、另一行和中文“表 3”表达作为通用回归。

## 7. 失败证据和原始数据

| 内容 | 文件 |
| --- | --- |
| 首轮 UI 查询结果 | `runtime/full-system-acceptance-20260717/query-results.json` |
| 三个失败查询诊断 | `runtime/full-system-acceptance-20260717/failed-query-diagnostics.json` |
| Table 3 UI 重跑 | `runtime/full-system-acceptance-20260717/table-query-ui-rerun.json` |
| 入库完整结果 | `runtime/full-system-acceptance-20260717/ingestion-results.json` |
| 生命周期结果 | `runtime/full-system-acceptance-20260717/lifecycle-results.json` |
| 管理和审计结果 | `runtime/full-system-acceptance-20260717/management-audit-results.json` |
| 异常和响应式结果 | `runtime/full-system-acceptance-20260717/errors-responsive-results.json` |
| 审计筛选结果 | `runtime/full-system-acceptance-20260717/audit-filter-results.json` |

新对话分析问题时应优先读取 JSON 中的：

- 原问题和 query rewrite。
- `document_scope_ids`。
- retrieval candidates 和最终 citations。
- `evidence_binding_version/status`。
- `invalid_evidence_ids`。
- `unsupported_claims`。
- answer path、grounding path 和重试状态。

## 8. 工作区和 Git 安全要求

2026-07-20 收尾前的仓库边界：

- 产品检索加固业务代码和计划均已分批提交；当前只允许选择性提交本交接和两份新验收 JSON。
- 产品仓库仍有既存未跟踪项：`docs/product/rag-fusion-platform-prd-2026-07-16.docx`、
  根目录 `package.json`、`runtime_backup_cleanenv_20260705-001739/`，不得顺手提交或删除。
- LightRAG 检索加固已提交到 `7a3e61c7`；只剩既存未跟踪目录
  `.venv_broken_copied_from_other_machine/`，不得提交或清理。
- 两个仓库的用户既有文件和 2026-07-17 原始验收资料均应保持原样。

严格禁止：

- `git reset --hard`
- 对产品仓库或上游仓库做大范围 checkout
- 清理整个 runtime
- 删除验收 SQLite、workspace、JSON 或截图
- 未确认范围时批量提交所有脏文件
- 重建或覆盖已有上游代码索引

如需提交，必须先按“产品代码 / 上游补丁 / 测试报告与文档 / runtime 证据”分组，选择性提交。

## 9. 下一步执行顺序

建议新对话只建立一个目标：

> 在不修改已通过检索加固代码的前提下，完成 7/7 真实 UI 回归并重新判定阶段三和 MVP；
> 若 Q5 再次安全拒答，先按已有诊断区分模型输出波动和代码回归，不直接放宽校验。

执行顺序：

1. 冻结当前独立验收数据，不清库、不重新上传、不覆盖既有 JSON 或截图。
2. 读取 5.4 的主批次、补充批次和修复前 Q5 诊断，确认当前基线。
3. 只使用 `runtime/full-system-acceptance-20260717/start-acceptance-api.ps1` 启动隔离 API。
4. 启动前端后，对 Q1-Q7 执行完整 UI 回归，核对答案、v18、E 编号和来源弹窗。
5. 对 Q5 的任何拒答保存 binding 诊断；覆盖不完整、模型范围引用和旧 validator 误判必须分开记录。
6. 若 7/7 通过，更新完整测试报告并重新给出阶段三/MVP 结论；若失败，只处理新证据定位到的根因。

不要为追求“每次都有答案”而放宽 fail-closed、E 编号一致性、未引用段落、数字、单位、
精度、换列或 adjusted-difference 校验。当前入库、chunk 和来源弹窗没有新证据表明需要修改。

## 10. 复测矩阵

必须复测的 7 个问题：

| 编号 | 问题类型 | 当前状态 |
| --- | --- | --- |
| Q1 | 蔡峰第一份工作、时间和职责 | 隔离 API 5/5 通过，待 UI 回归 |
| Q2 | 蔡峰最近一份工作和职责 | 通过，回归保护 |
| Q3 | Maturi Table 3 精确值 | 隔离 API 5/5 通过，待 UI 回归 |
| Q4 | Maturi Figure 1 流程图 | 通过，图片回归保护 |
| Q5 | 三篇医学文档比较 | 主批次 4/5，补测后连续 5 次通过；待完整 UI 回归 |
| Q6 | 项目总体建设目标 | 通过，正文回归保护 |
| Q7 | 项目主要模块和组件职责 | 通过，混合证据回归保护 |

最终阶段三收口条件：

- Q1-Q7 全部通过。
- Q1、Q3、Q5 连续执行至少 5 次均通过。
- 每个答案中的所有 `[E]` 都能打开直接相关的正文、表格或图片。
- 不出现无关来源、空来源、虚假页码、重复资产或答案有值但来源没有该值。
- 三个 P0 的修复均有自动化回归测试，不能只靠人工截图。
- 后端全量测试、前端测试和生产构建继续通过。

## 11. 已完成的工程验证

最近一次仓库级结果：

```text
产品后端：447 passed, 2 subtests passed, 49.95s
前端：5 files, 21 tests passed
构建：TypeScript + Vite 成功，1607 modules transformed
LightRAG 聚焦扩展回归：86 passed
```

2026-07-17 原始输出仍保留：

- `runtime/full-system-acceptance-20260717/backend-pytest.txt`
- `runtime/full-system-acceptance-20260717/frontend-tests.txt`
- `runtime/full-system-acceptance-20260717/frontend-build.txt`

## 12. 给新对话的首条指令

可以把下面内容直接作为新对话请求：

```text
请先完整读取：
J:\IP\codex\本地RAG\rag-fusion-platform\handoff\CURRENT_PRODUCT_HANDOFF.md

再读取：
J:\IP\codex\本地RAG\rag-fusion-platform\docs\test-reports\RAG-Fusion-完整系统测试报告-2026-07-17.md
以及 runtime/full-system-acceptance-20260717 下的 query-results.json、
failed-query-diagnostics.json、table-query-ui-rerun.json。

当前不要修改入库、chunk 或前端来源弹窗。先核对检索加固后的事实状态：
1. Q1 和 Q3 已各 5/5 通过；
2. Q5 主批次 4/5，随后补测形成连续 5 次通过；
3. 唯一拒答轮是模型范围引用和未引用总结触发 fail-closed，不是旧的日期/精度误判。

先读取 runtime/retrieval-hardening-verification-20260720.json 和
runtime/retrieval-hardening-q5-supplemental-20260720.json，再完成 Q1-Q7 的真实 UI 回归。
不要重复建立索引、重建文档、覆盖截图，或为单个样本放宽证据校验。
```
