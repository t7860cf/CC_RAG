# 阶段四 4-A 生命周期与 4-C 用量审计设计

日期：2026-07-16  
状态：设计基线  
范围：阶段四 4-A、4-C，不包含权限治理、生产部署和跨工作区零停机切换。

## 1. 目标

阶段四本轮完成两件事：

1. 让文档和知识库具备可恢复的完整生命周期：删除、版本替换、重新解析、重新入库、失败恢复和可分页管理。
2. 让解析、索引、检索和生命周期操作形成统一、可过滤、可追踪的 operation 事件账本，并区分真实可观测事实和上游不可观测边界。

本设计不修改 MinerU、RAG-Anything 或 LightRAG 的解析、切分、检索算法。产品层只负责生命周期编排、状态持久化、上游能力调用、结果过滤和审计。

## 2. 已确认的现状与问题

### 2.1 生命周期

- 产品 API 目前只有知识库删除，没有单文档删除。
- 知识库删除当前只删除 SQLite 产品记录，不清理 LightRAG workspace、上传源文件、解析产物、资产和缓存。
- 当前“覆盖旧版本重新解析”没有保存本次上传的新字节，而是复用旧文档 ID 和旧源文件，因此不是真正的版本替换。
- 当前替换路径会先删除 LightRAG 旧索引，再重传；重传失败时旧索引已经不可查询，没有恢复闭环。
- `documents.supersedes_document_id` 已存在，但当前没有参与版本切换。
- 文档列表无分页，页面会为多个知识库后台拉取完整文档列表；列表请求还会触发任务状态协调，数据量增加后会持续变慢。

### 2.2 用量审计

- `model_usage` 已记录部分模型和过程事件，并以 `source_event_id` 去重。
- 查询侧已有 rewrite、query_data、answer、rerank、asset_answer 等事件；索引侧可导入 LightRAG 的 `chat.completions` 和 `embeddings` 审计事件。
- 上游事件当前只有 workspace 和通用 operation，缺少产品 operation、task、document、query 的稳定关联。
- 上游 `chat.completions` 不能从现有事件精确区分 entity、relation、summary；当前只能用时间窗口推断归属，不能伪装成精确事实。
- 现有 API 只支持有限筛选，前端缺文档、任务、查询、provider、状态、归因精度、趋势和导出。

### 2.3 上游顾问核验边界

核验基线：LightRAG `e12a0b7f36d38fb59ee71183c080bc62a3f45c1e`，RAG-Anything `32eef6ecc2cc9d84befe9fa042b0559b2a862901`。

- LightRAG 文档 DELETE 返回 `deletion_started` 只代表 BackgroundTask 已受理，不代表删除完成；产品必须等待 pipeline 从 busy 回到 idle，并再次核对 doc status、删除失败元数据和文件结果。
- LightRAG 删除是 KV、vector、graph、file、cache 的分阶段补偿流程，不是跨存储事务；失败后需要以同一 doc ID 续删。
- `delete_llm_cache=true` 只能删除 chunk 记录到的部分缓存，不能完整覆盖 summary/query/keywords 缓存；产品不得显示“该文档全部缓存已清除”。
- 同 workspace 只有“不同正文 hash + 不同规范化 basename + 不同 doc ID”的新旧版本能够并存。版本化 stable filename 是替换方案成立的前提。
- 同内容没有 force rebuild、rollback、restore 或 snapshot API；只能删除后重入库，并由产品侧保留恢复事实源。
- 上游实际模型调用只有通用 `chat.completions`、`chat.completions.stream`、`embeddings` 和 cache-hit operation；没有 document/task/query/correlation 字段，entity/relation 也不能从一次 extract 调用中拆开。

## 3. 方案比较

### 方案 A：继续扩展现有 tasks 和 JSON 字段

改动最小，但任务同时承担上传、解析、索引、删除、替换和恢复，无法稳定表达补偿、幂等和版本切换；JSON 也无法高效过滤。不能满足阶段四验收。

### 方案 B：生命周期操作表 + 扩展现有事件账本（采用）

新增持久化生命周期操作状态机，继续复用 `tasks` 表示耗时执行任务；扩展 `model_usage` 为统一 operation 事件账本。新版本先索引为非激活版本，确认成功后再进入短维护窗口删除旧版本并切换。失败时旧版本仍然可用。

优点：恢复边界清楚、改动集中、兼容现有 API 和数据、无需改写上游算法。  
代价：替换提交和同内容重入库期间存在短暂维护窗口；不是零停机。

### 方案 C：每次替换创建影子 workspace，完成后路由切换

可实现零停机和 workspace 级回滚，但需要复制同知识库其他文档、维护双 workspace、处理增量同步和存储翻倍，属于后续生产级治理，不纳入本轮。

## 4. 总体设计

```mermaid
flowchart LR
    UI[产品前端] --> API[产品 API]
    API --> LC[生命周期编排器]
    API --> QUERY[查询与证据编排]
    LC --> OPS[(lifecycle_operations)]
    LC --> TASKS[(tasks)]
    LC --> DOCS[(documents / versions)]
    LC --> PARSE[RAG-Anything / MinerU 适配]
    LC --> LR[LightRAG API]
    QUERY --> LR
    LC --> EVENTS[(统一 operation 事件账本)]
    QUERY --> EVENTS
    PARSE --> EVENTS
    LR --> AUDIT[上游 audit JSONL]
    AUDIT --> EVENTS
    EVENTS --> MONITOR[用量监控 / 过滤 / 趋势 / 导出]
```

原则：

- 产品数据库是生命周期控制面的事实源，LightRAG 是索引执行面。
- 所有破坏性操作先创建持久化 operation，再调用上游；不能先删产品记录。
- 查询只接受 `active` 文档版本的证据。非激活、删除中、已删除和待清理版本即使短暂存在于 LightRAG，也必须从产品证据层过滤。
- 只有 LightRAG 删除完成且产品文件清理完成后，删除 operation 才能成功。
- 审计保留与业务内容删除分离；删除文档不能删除其历史 operation/usage 事件。

## 5. 数据模型

### 5.1 documents 增量字段

- `version_group_id`：同一逻辑文档的版本组。
- `version_number`：组内递增版本号。
- `is_active`：当前查询可用版本。
- `deleted_at`：软删除时间。
- `supersedes_document_id`：被替换版本，复用现有字段。

状态使用现有 `status` 字段扩展：

- `uploaded`、`profiling`、`parsed`、`indexing`、`indexed`
- `superseded`、`deleting`、`deleted`
- `failed`、`recovery_required`

只有 `status=indexed AND is_active=1 AND deleted_at IS NULL` 的文档可参与产品查询和正常列表。

### 5.2 lifecycle_operations 新表

核心字段：

- `id`、`operation_type`
- `knowledge_base_id`、`document_id`、`replacement_document_id`
- `status`：`pending/running/waiting_upstream/compensating/succeeded/failed/recovery_required`
- `stage`
- `idempotency_key`，唯一索引
- `attempt`
- `snapshot_json`：操作前最小恢复快照，不存大文件内容
- `result_json`、`error_message`
- `created_at/updated_at/finished_at`

operation 类型：

- `document_delete`
- `knowledge_base_delete`
- `document_replace`
- `document_reparse`
- `document_reindex`
- `document_restore`

### 5.3 统一 operation 事件账本

沿用 `model_usage` 表和旧接口，新增：

- `event_kind`：`model_call/process/retry/guard`
- `stage`
- `lifecycle_operation_id`
- `task_id`
- `query_id`
- `correlation_id`
- `parent_event_id`
- `attempt`
- `attribution_method`：`explicit/source_event/window_inferred/unobservable`

兼容规则：

- 模型调用继续记录 provider/model/token/cache。
- 非模型过程事件 token 必须为 0，且不计入模型 token 汇总。
- `source_event_id` 继续承担上游事件幂等去重。
- 不可从上游精确区分的 entity/relation/summary 不生成虚假调用；记录能力边界事件，状态为 `not_invoked` 或 `unobservable`，并说明原因。

## 6. 生命周期流程

### 6.1 重复上传与新版本识别

1. 内容 hash 完全相同：返回已有版本；动作只能是“使用已有版本”或“重新解析/重新入库当前版本”，不能称为替换新内容。
2. 逻辑文件名相同但 hash 不同：完整保存新上传文件，创建新 document ID，继承 `version_group_id`，`version_number + 1`，设置 `supersedes_document_id`，初始 `is_active=0`。
3. 文件名和 hash 均不同：创建新的版本组和激活文档。

逻辑文件名只用于提出替换建议；最终替换必须由用户明确确认，不能仅凭同名自动覆盖。

### 6.2 不同内容的版本替换

```mermaid
sequenceDiagram
    participant U as 用户
    participant P as 产品编排器
    participant DB as 产品数据库
    participant L as LightRAG

    U->>P: 上传新内容并确认替换
    P->>DB: 保存新源文件和非激活版本
    P->>DB: 创建 document_replace operation
    P->>P: 解析新版本
    P->>L: 索引新 document_id/stable filename
    L-->>P: 新版本 processed
    P->>P: 开启知识库短维护窗口
    P->>L: 删除旧 upstream doc
    alt 旧版本删除成功
        P->>DB: 旧版本 superseded，新版本 active/indexed
        P->>P: 结束维护
    else 删除失败或 busy
        P->>DB: 旧版本保持 active，新版本保持 inactive
        P->>DB: operation=recovery_required
        P->>P: 结束维护并安排清理/重试
    end
```

关键行为：

- 新版本解析或索引失败：旧版本从未失效，清理新版本的上游残留并标记失败。
- 新版本索引成功但旧版本删除失败：旧版本继续生效；新版本不进入查询，operation 明确显示待恢复。
- 短维护窗口只覆盖旧版本删除和激活切换，不覆盖新版本解析与索引全程。

### 6.3 同内容重新解析/重新入库

同 hash 不能在同 workspace 中可靠并存，因此使用可恢复维护式流程：

1. 校验并保留源文件、解析产物和映射快照。
2. 开启知识库维护，创建 operation。
3. 删除旧 upstream doc，等待上游 destructive operation 完成。
4. 使用同一事实源重新解析或重新入库。
5. 成功后结束维护。
6. 失败时进入 `compensating`，用操作前源文件和解析产物自动恢复旧索引。
7. 恢复也失败时标记 `recovery_required`，保留完整错误、阶段和重试入口；不能显示成功。

### 6.4 单文档删除

1. 创建 `document_delete` operation，将文档设为 `deleting/is_active=0`。
2. 调用 LightRAG `DELETE /documents/delete_document`，传 upstream doc ID；按 pipeline 状态轮询完成。
3. pipeline 回到 idle 后，再核对 doc status 不存在且没有 `deletion_failed` 元数据；不能只依赖 `deletion_started` 或完成日志。
4. 上游 busy 时按有上限的退避策略重试，并记录每次 retry；超过上限转 `failed`，恢复文档 active 状态。
5. 上游删除成功后删除产品 chunk/source block/asset/profile 等业务子记录和对应运行时文件，并独立核对文件是否消失。
6. 文档主记录软删除为 `deleted`，保留版本关系、operation、task 和 usage 审计。

### 6.5 知识库删除

1. 创建 `knowledge_base_delete` operation，知识库进入维护/删除中，拒绝新上传和查询。
2. 顺序删除知识库内所有激活及残留版本的 upstream doc，记录逐文档结果。
3. 清理 workspace、上传源文件、解析产物和资产目录。
4. 软删除或归档业务对象；保留审计事件所需的知识库 ID 和名称快照。
5. 任一文档未清理时不能返回“删除成功”，operation 进入 `recovery_required` 并支持续跑。

## 7. 查询一致性

- 查询开始前检查知识库维护状态；处于切换、同内容重入库或知识库删除时返回可重试的 409，不生成弱答案。
- `/query/data` 返回的候选必须通过产品版本过滤，只保留 active document IDs。
- 新旧版本短暂共存于 LightRAG 时，inactive 新版本不进入证据和答案。
- 切换完成后，旧版本证据必须不可返回；历史查询仍保留当时的 citation 快照。

## 8. 列表性能

新增分页接口并保留旧接口兼容：

- `GET /v1/knowledge-bases/{kb}/documents/page?limit=&offset=&q=&status=&include_deleted=`
- 响应：`items/total/limit/offset`。
- `GET /v1/knowledge-bases/{kb}/document-summary` 返回聚合计数，页面不再为所有知识库并发拉取完整文档列表。

实现约束：

- 文档分页和总数使用数据库查询，不在 Python 中加载后切片。
- 列表不扫描全部历史 task，只协调当前页文档关联的 active task。
- chunk/source block/asset 只在用户打开文档详情时按需加载。

## 9. 用量与操作审计流程

### 9.1 入库链路

每次上传到入库至少形成同一 `correlation_id` 下的过程事件：

- `upload`
- `profile`
- `raganything_parse`
- `parse_preview`
- `confirm_index`
- `lightrag_index_submit`
- `lightrag_index_complete`
- `embedding`
- `upstream_index_llm_unclassified`，或明确的 `entity/relation/summary not_invoked/unobservable`

事件关联 knowledge_base、document、task、lifecycle operation。上游只有 workspace 的历史事件可继续使用时间窗口归因，但必须标记 `window_inferred`。

### 9.2 查询链路

查询开始时生成 query ID，rewrite、query_data、fallback、rerank、answer、asset/VLM answer 均使用该 query ID 和 correlation ID。最终可在一次查询详情中看到调用顺序、耗时、token、失败和降级原因。

### 9.3 重试和重复阻断

- 同一 idempotency key 的运行中或已成功 operation 不重复执行；记录 `guard/blocked_duplicate` 事件。
- 真实重试使用相同 correlation ID，attempt 递增，parent_event 指向前一次失败事件。
- 上游 JSONL 重复导入由 source_event_id 唯一索引阻断，不增加调用数和 token。

### 9.4 API 与前端

扩展事件筛选：

- 时间范围、知识库、文档、任务、查询、生命周期 operation
- operation、stage、event_kind、provider、model、status、attribution_method
- limit/offset

新增：

- 趋势接口：按日/小时聚合 calls、tokens、errors、elapsed。
- CSV 导出：使用同一筛选条件导出事件；不得导出密钥或完整敏感 prompt。
- 前端详情可从文档任务、查询记录和生命周期 operation 跳转到同一 correlation 事件链。

## 10. API 行为

新增或调整：

- `POST /v1/knowledge-bases/{kb}/documents/{id}/replace`：确认新旧版本关系并启动替换。
- `POST /v1/knowledge-bases/{kb}/documents/{id}/reparse`
- `POST /v1/knowledge-bases/{kb}/documents/{id}/reindex`
- `DELETE /v1/knowledge-bases/{kb}/documents/{id}`
- `GET /v1/lifecycle-operations/{id}`
- `POST /v1/lifecycle-operations/{id}/retry`
- `GET /v1/operation-events`
- `GET /v1/operation-events/summary`
- `GET /v1/operation-events/trends`
- `GET /v1/operation-events/export.csv`

现有 `/v1/model-usage/*` 保持兼容，内部使用同一事件账本。

耗时生命周期接口返回 operation/task，不同步等待整个解析或 LightRAG 删除完成。前端轮询 operation 的明确阶段和结果。

## 11. 验收标准

### 11.1 4-A 必须通过

1. 同 hash 上传不会伪装成新版本，界面明确区分“使用已有版本”和“重新处理当前版本”。
2. 同名不同内容上传会保存新字节并创建新 document ID/版本号，旧版本在新版本索引完成前持续可查询。
3. 新版本解析或索引失败，旧版本答案和来源仍可用，新版本不会混入查询。
4. 旧版本删除失败或 busy，旧版本仍 active，新版本 inactive，operation 显示待恢复；查询不返回重复新旧证据。
5. 替换成功后，只能检索到新版本；旧 upstream doc、final chunks、向量和关联图数据已删除。
6. 同内容重入库失败会自动恢复旧索引；恢复失败必须进入 `recovery_required`，不得显示成功。
7. 单文档删除后，产品列表和查询不可见，LightRAG 不再返回，源文件/解析产物/资产已清理，历史审计仍存在。
8. 知识库删除不会留下可查询文档或运行时孤儿；部分失败可续跑，不能误报成功。
9. 1000 个文档的数据集按 50 条分页；首次列表只加载当前页，不触发全知识库 N+1 文档请求。性能测试使用固定本地阈值并记录 SQL/query 次数，避免只比较人工体感。
10. 重复点击删除、替换、重入库不会创建第二个有效 operation 或重复上游调用。

### 11.2 4-C 必须通过

1. 一次入库可按 correlation ID 展示 upload、parse、index 和实际模型调用；每个事件关联 KB/document/task。
2. 一次查询可按 query ID 展示 rewrite、query_data、rerank、answer 和降级路径。
3. embedding 调用数量/token 来自真实上游事件；entity/relation/summary 只有可精确观测时才标记为调用，否则显示 `not_invoked` 或 `unobservable`。
4. 同一 source_event_id 重复导入不增加事件数或 token。
5. 重试链能显示 attempt、父事件、失败原因和最终状态；重复阻断可见。
6. 时间、KB、文档、任务、查询、operation、provider、model、status 和归因精度筛选返回正确结果。
7. 趋势汇总与明细事件总数/token 对账一致；过程事件不计入模型 token。
8. CSV 导出与当前筛选一致，不泄露 API key 或完整敏感 prompt。

### 11.3 回归

- 现有 PDF/DOCX 上传、解析预览、确认入库、查询、正文/表格/图片来源核验必须保持通过。
- 医学论文、简历和含图片 PDF 的现有真实样本完成替换、重入库、删除副本和查询回归。
- 旧 `/v1/model-usage/*`、旧文档列表接口和现有前端在迁移期间保持兼容。

## 12. 实施边界与顺序

1. 数据迁移、operation 状态机和事件字段。
2. 查询 active-version 过滤和维护门禁。
3. 单文档删除与失败恢复。
4. 真正的新内容版本替换。
5. 同内容重解析/重入库和补偿恢复。
6. 知识库编排删除。
7. 分页列表和前端生命周期操作。
8. operation 事件筛选、趋势、导出和前端审计视图。
9. 真实样本与故障注入回归。

不在本轮实现：影子 workspace 零停机、跨实例分布式队列、组织权限、计费单价和预算熔断。这些进入 4-D 或后续生产化阶段。
