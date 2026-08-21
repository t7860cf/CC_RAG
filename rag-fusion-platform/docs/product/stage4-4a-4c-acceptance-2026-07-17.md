# 阶段四 4-A / 4-C 收口验收记录

日期：2026-07-17
状态：自动化验收通过

## 1. 本轮范围

- 4-A：文档和知识库生命周期，包括版本、替换、重新解析、重新入库、删除、失败恢复、幂等和分页管理。
- 4-C：入库、查询和生命周期操作的统一事件账本，包括真实模型用量、关联链、筛选、趋势、导出和前端监控。
- 不修改 MinerU、RAG-Anything 或 LightRAG 的解析、切分和检索算法。

## 2. 4-A 验收结果

| 验收项 | 结果 | 证据 |
|---|---|---|
| 同内容重复上传阻断 | 通过 | 重复文件返回已有版本；重复操作不产生第二次有效执行 |
| 同名不同内容创建新版本 | 通过 | 新字节、新 document ID、新版本号和独立 LightRAG 文件名 |
| 新版本失败时保留旧版本 | 通过 | 解析失败、索引失败、旧版本删除 busy/失败均保持旧版本 active |
| 替换成功后单一激活版本 | 通过 | 激活切换后只保留一个 active 版本，查询过滤 inactive/superseded 证据 |
| 同内容重新解析/入库恢复 | 通过 | 失败进入补偿；补偿失败进入 recovery_required，不误报成功 |
| 单文档删除 | 通过 | 上游删除完成后才软删除并清理本地运行产物；失败恢复原 active 状态 |
| 知识库删除 | 通过 | 逐文档编排；部分失败可重试；审计记录保留 |
| 分页管理 | 通过 | 文档分页和汇总由数据库完成，前端只加载当前知识库当前页 |
| 前端生命周期操作 | 通过 | 重解析、重入库、替换、删除、恢复重试和操作状态均已接入 |

## 3. 4-C 验收结果

| 验收项 | 结果 | 证据 |
|---|---|---|
| 入库关联链 | 通过 | document、task 和 upload/profile/parse/index 事件共享 correlation ID |
| 查询关联链 | 通过 | query rewrite、query_data、fallback、answer、rerank 共享 query/correlation ID |
| 上游调用归因 | 通过 | 唯一任务窗口可推断；并发重叠任务保持 unobservable，不猜测归属 |
| 真实模型调用计数 | 通过 | 只统计 event_kind=model_call；无 usage 的提交、失败和编排事件计为 process |
| 历史事件迁移 | 通过 | 已明确的零 token query/index 编排事件从 model_call 保守迁移为 process |
| 重试和重复阻断 | 通过 | attempt、parent_event、失败原因和 blocked_duplicate 均可追踪 |
| 幂等导入 | 通过 | source_event_id 防止 JSONL 重复和轮转后重复计费 |
| 筛选、趋势和导出 | 通过 | 时间、KB、文档、操作、阶段、类型、provider、model、状态、归因和 correlation 筛选；支持小时/天趋势和安全 CSV |
| 前端审计监控 | 通过 | 桌面 1440x900 和移动端 390x844 实际渲染无横向溢出，详情抽屉和分页可用 |

## 4. 回归结果

- 后端全量：`443 passed, 1 skipped, 1 warning, 2 subtests passed`。
- 前端全量：`21 passed`。
- 前端生产构建：通过，Vite 完成 1607 个模块构建。
- 跳过项：`fast_langdetect` 未安装时跳过一个可选语言检测测试，不属于 4-A/4-C 阻断项。
- 警告项：Starlette TestClient 的 httpx 兼容弃用警告，不影响当前行为。

## 5. 真实运行数据只读核查

核查使用 `runtime/rag_fusion.sqlite3` 的临时副本，没有修改现有用户数据。

- 当前可见真实文档包括简历 PDF、Maturi 医学 PDF 和项目 DOCX，状态均为 indexed、active。
- 简历 28 chunks，医学论文 41 chunks，项目 DOCX 309 chunks。
- 迁移副本共有 263 条审计事件，其中 230 次真实模型调用，共 388,828 token。
- 33 条零 token 编排事件被正确归类为 process：confirm_index 3、index_event 6、query_data 8、query_rewrite 8、rerank 8。
- 真实模型调用保留为 answer 8、chat.completions 123、embeddings 99。

## 6. 保留事项

- 运行库中仍有历史测试知识库 `kb-a` 和两条乱码知识库 ID。本轮未获得删除授权，因此没有清理。
- 阶段四新增 correlation 只对新操作完整；历史文档 correlation 为空时保持不可观测，不伪造关联。
- 当前服务未启动，本记录完成的是自动化、构建、浏览器布局和真实数据只读验收；后续可直接进行一次前端人工冒烟，不需要重新清空或上传真实数据。

## 7. 相关提交

- 4-A 生命周期：`3194c49` 至 `68454b8`。
- 4-C 事件账本和监控：`8d82eee`、`4713360`、`5f33f98`、`f0cca75`、`e4b1d39`、`48ad9c2`、`d7eb8f3`。
- 最终审计修正和验收：`51d7aff`、`a6661e1`。
