# 能力迁移矩阵

日期: 2026-06-16

## 1. 目的

本文汇总 LightRAG 后端调研和 RAG-Anything 多模态调研结论, 用于指导 `rag-fusion-platform` 的短期 adapter、 中期吸收和长期替换。

总体路线:

```text
短期调用验证 -> 中期选择性吸收 -> 后期完全产品化自有
```

分类定义:

| 分类 | 含义 |
|---|---|
| Adapter | 第一阶段通过适配层调用上游能力, 用于验证 |
| Absorb | 第二阶段迁入自有 `product-core` 或 `rag-core` |
| Replace | 第三阶段用自有实现替换, 或不纳入最终产品 |

## 2. LightRAG 后端能力矩阵

| 能力 | 短期 | 中期 | 长期 | 依据 |
|---|---|---|---|---|
| 文档上传 API | Adapter | Replace | 自有 Document API | `document_routes.py:2515` |
| 批量文本插入 | Adapter | Replace | 自有 ingestion API | `document_routes.py:2866` |
| 文档扫描 | Adapter | Partial Absorb | 自有同步/扫描任务 | `document_routes.py:2392` |
| 文档分页与状态统计 | Adapter | Absorb | 自有 Document/Task 状态 | `document_routes.py:3314`, `:3628`, `:3809` |
| pipeline status | Adapter | Absorb | 自有任务中心 | `document_routes.py:3213` |
| 失败重处理 | Adapter | Absorb | 自有 retry policy | `document_routes.py:3836` |
| pipeline cancel | Adapter | Absorb | 自有任务取消 | `document_routes.py:3882` |
| 文档删除 | Adapter with caution | Absorb | 自有一致性删除 | `document_routes.py:3426` |
| 清库/清缓存 | Adapter with caution | Replace | 自有管理员操作 | `document_routes.py:2990`, `:3520` |
| query | Adapter | Absorb | 自有 query service | `query_routes.py:200` |
| query stream | Adapter | Absorb | 自有 streaming protocol | `query_routes.py:520` |
| query data | Adapter | Absorb | 自有 retrieval/citation result | `query_routes.py:755` |
| graph browse | Adapter | Absorb | 自有 graph API | `graph_routes.py:188` |
| graph label search | Adapter | Absorb | 自有 graph search | `graph_routes.py:121`, `:138`, `:162` |
| graph edit/create/merge/delete | Adapter with caution | Partial Absorb | 自有 graph governance | `graph_routes.py:249`, `:480`, `:648`, `:732` |
| storage abstraction | Reference | Absorb interfaces | 自有 storage layer | `base.py:220`, `:383`, `:446`, `:868` |
| storage implementations | Adapter/Reference | Selective Absorb | Product-selected storage | `kg/__init__.py:114` |
| auth | Adapter | Replace | 自有 user/role/permission | `auth.py:27`, `:118` |
| model config | Adapter/Reference | Absorb concepts | 自有 ModelProfile | `config.py:159`, `:490`, `:559` |
| parser routing | Adapter/Reference | Absorb contract | 自有 parser registry | `pipeline.py:44`, `:411` |
| chunking strategies | Adapter/Reference | Absorb selectively | 自有 chunking module | `pipeline.py:411` |
| pipeline concurrency semantics | Reference | Absorb design | 自有 DB/queue locks | `document_routes.py:1167`, `:1248`, `:1296` |

## 3. RAG-Anything 多模态能力矩阵

| 能力 | 短期 | 中期 | 长期 | 依据 |
|---|---|---|---|---|
| `RAGAnything` 总入口 | Adapter | Replace | 自有 orchestration | `raganything.py:50`, `:56` |
| `_ensure_lightrag_initialized` | Adapter for probe | Replace | 自有 lifecycle | `raganything.py:258` |
| `process_document_complete` | Adapter for probe | Partial Absorb | 自有 document pipeline | `processor.py:1660` |
| `insert_content_list` | Adapter | Absorb | 自有 ContentList ingestion | `processor.py:2104` |
| `content_list` schema | Adapter | Absorb | 自有 ContentBlock schema | `examples/insert_content_list_example.py:104` |
| `separate_content` | Adapter | Absorb | 自有 multimodal splitter | `utils.py:172` |
| `ContextExtractor` | Adapter | Absorb | 自有 context builder | `modalprocessors.py:55`, `:68` |
| `ImageModalProcessor` | Adapter | Absorb | 自有 image processor | `modalprocessors.py:832`, `:860` |
| `TableModalProcessor` | Adapter | Absorb | 自有 table processor | `modalprocessors.py:1076`, `:1079` |
| `EquationModalProcessor` | Adapter | Absorb | 自有 equation processor | `modalprocessors.py:1271`, `:1274` |
| `GenericModalProcessor` | Adapter | Absorb selectively | 自有 generic asset processor | `modalprocessors.py:1454`, `:1457` |
| `_process_multimodal_content_batch_type_aware` | Adapter | Absorb flow | 自有 batch multimodal stage | `processor.py:884` |
| `_convert_to_lightrag_chunks_type_aware` | Adapter | Replace | 自有 chunk builder | `processor.py:1061` |
| LightRAG-bound storage writes | Avoid | Replace | 自有 storage writes | `modalprocessors.py:385`, `:390`, `:813` |
| `aquery_with_multimodal` | Adapter | Absorb concept | 自有 multimodal query planning | `query.py:195` |
| `aquery_vlm_enhanced` | Adapter for probe | Partial Absorb | 自有 VLM context flow | `query.py:349` |
| parse cache key | Adapter/Reference | Absorb design | 自有 parser cache | `processor.py:50`, `:433` |
| parser registry | Reference | Absorb concept | 自有 parser registry | `parser.py:2482`, `:2582` |
| MinerU/Docling/PaddleOCR dependency bundle | Adapter only | Replace as plugins | Optional workers | `pyproject.toml:25`, `:26`, `:34` |

## 4. 第一阶段 Adapter 优先级

### 4.1 LightRAG Adapter

优先验证:

1. `POST /documents/texts`
2. `POST /documents/upload`
3. `GET /documents/pipeline_status`
4. `GET /documents/track_status/{track_id}`
5. `POST /query/data`
6. `POST /query/stream`
7. `GET /graphs`
8. `GET /graph/label/list`

暂缓验证:

- `DELETE /documents/delete_document`
- `DELETE /documents`
- graph edit/create/merge/delete

原因: 这些操作跨 graph/vector/KV/doc_status 多存储同步, POC 中应先建立隔离测试数据。

### 4.2 RAG-Anything Adapter

优先验证:

1. `ProcessorMixin.insert_content_list`
2. `utils.separate_content`
3. `ContextExtractor.extract_context`
4. `ImageModalProcessor.generate_description_only`
5. `TableModalProcessor.generate_description_only`
6. `EquationModalProcessor.generate_description_only`
7. `QueryMixin.aquery_with_multimodal`

暂缓验证:

- `process_document_complete_lightrag_api`
- 完整 MinerU/Docling/PaddleOCR 依赖链
- 直接写 LightRAG 内部 storage 的多模态入图逻辑

## 5. 中期吸收优先级

### P0 必须吸收

- 自有 `ContentBlock` / `ContentList` schema。
- 自有 Document 状态机。
- 自有 ParseTask/Task 模型。
- 自有 Citation 结构。
- 自有 Asset 结构。
- 自有 QueryResult / RetrievalResult 结构。
- 自有 parser/model profile。
- 自有权限校验和资产鉴权。

### P1 应吸收

- Query mode 概念和参数模型。
- Hybrid/mix retrieval 思路。
- Graph storage 接口边界。
- Context-aware multimodal processing。
- Image/Table/Equation description stage。
- Parser cache key 策略。
- Pipeline 并发互斥语义。

### P2 选择性吸收

- 特定 storage backend 实现。
- 特定 parser adapter。
- 特定 LLM/Embedding/Rerank/VLM provider 封装。
- Graph edit/merge 具体算法。
- Rerank 策略。

## 6. 不建议吸收

- LightRAG `document_routes.py` 这种巨型 router 结构。
- LightRAG `shared_storage` 全局共享锁/Manager 机制。
- 通过字符串和动态 import 驱动的 storage factory 作为产品核心插件机制。
- LightRAG server 级 auth 作为正式账号权限系统。
- RAG-Anything `BaseModalProcessor` 对 LightRAG 内部 storage 的直接绑定。
- RAG-Anything 直接调用 `lightrag.operate.extract_entities/merge_nodes_and_edges` 的方式。
- RAG-Anything `process_document_complete_lightrag_api` 反向兼容入口。
- `atexit.register(self.close)` 生命周期模式。
- 原样复制 prompt JSON 容错解析。

## 7. 关键风险

| 风险 | 说明 | 应对 |
|---|---|---|
| 版本兼容 | RAG-Anything 依赖 `lightrag-hku<1.5`, 本地 LightRAG 已是新版能力线 | POC 建兼容矩阵, 中期吸收而非长期依赖 |
| 动态调用 | storage、parser、provider 均依赖字符串/动态 import | Adapter 固定版本和配置快照 |
| 状态机不一致 | LightRAG 状态贯穿 full_docs/doc_status/chunks | 自有 Document/Task 状态机先行 |
| 并发破坏性操作 | scan/delete/clear/enqueue 共享 pipeline 状态和锁 | POC 禁止并发破坏性操作 |
| 存储一致性 | 索引写多个 KV/vector/graph/doc_status | 自有事务/补偿/重试策略 |
| 多模态入图耦合 | RAG-Anything 直接写 LightRAG 内部 storage | 中期重写为自有 asset/chunk/entity pipeline |
| 部署依赖膨胀 | MinerU/Docling/PaddleOCR/VLM/多数据库依赖复杂 | 解析器插件化, POC 使用最小组合 |
| License 和三方依赖 | LightRAG/RAG-Anything 是 MIT, 但三方依赖需逐项审查 | 建 license 清单 |

## 8. 下一步工程任务

1. 在 `packages/adapters` 建 LightRAG HTTP adapter。
2. 在 `packages/adapters` 建 RAG-Anything content_list adapter。
3. 在 `packages/rag-core` 定义自有 `ContentBlock` / `ContentList` / `Citation` 类型。
4. 在 `packages/product-core` 定义 Document/Task 状态枚举。
5. 编写 POC 脚本:
   - 文本插入 -> query/data。
   - content_list -> 多模态描述 -> LightRAG query。
6. 输出 POC 运行记录和兼容性矩阵。

