# 已废止：证据优先的通用回答与来源绑定设计

> 本文档已被 `2026-07-14-lightrag-chunk-evidence-binding-design.md` 取代。不得实施本文定义的“`/query/data` + 产品层重新生成答案”架构；保留本文仅用于记录决策演进。

## 1. 目标

将当前“LightRAG 先生成自由文本答案，产品层再猜测答案使用了哪些来源”的查询链，调整为“先确定可引用证据，再生成带证据契约的答案，最后校验后返回”。

本设计解决以下通用问题：

- 答案事实正确，但绑定了相似而非直接支持该事实的 chunk。
- 同一物理来源通过 final chunk、sidecar 和 asset 多次进入来源列表。
- 多文档回答中的结论和文档交叉绑定。
- 表格或图片参与了答案，但来源中展示了无关资产。
- 为补足来源数量，从知识库中追加了答案没有实际使用的候选。

目标不是针对简历、医学论文、Figure 1 或 Table 3 增加规则，而是建立对正文、表格、图片和多文档查询一致适用的证据契约。

## 2. 已确认事实

### 2.1 上游能力

- LightRAG `/query/data` 可以返回本轮检索到的 `chunk_id`、`content`、`file_path` 和 references。
- LightRAG 继续负责向量、图谱、混合检索和上游 rerank。
- LightRAG 默认答案提示词使用文档 `reference_id`，未提供严格的答案句子到 chunk 的结构化绑定。
- LightRAG 的 `reference_id` 按 `file_path` 分组。产品当前入库时为 traceable chunk 生成独立 `file_source`，但这一实现细节仍不能保证模型逐句输出可靠引用。

相关上游代码：

- `upstream/LightRAG/lightrag/utils.py:4936-5036`
- `upstream/LightRAG/lightrag/prompt.py:334-385`
- `upstream/LightRAG/lightrag/operate.py:4934-4958`

### 2.2 当前产品问题

当前查询链在 LightRAG 返回答案后执行引用筛选、引用号改写、关键词和数字相似度绑定、整库来源补充以及场景化答案重组。该链路无法证明某条来源确实被答案生成过程使用。

以下逻辑只能作为现状迁移对象，不能继续作为通用答案绑定核心：

- 简历年份、第一份工作和最近经历重组。
- Table/Figure 单独答案生成路径。
- 多文档问题按 reference 强制分配来源。
- 来源不足时从整库补足到目标数量。
- 答案生成后按词面相似度猜测句子和来源。

相关产品代码：

- `apps/api/rag_fusion_api/main.py:3921-4071`
- `apps/api/rag_fusion_api/main.py:5389-5456`
- `apps/api/rag_fusion_api/main.py:5507-5596`
- `apps/api/rag_fusion_api/main.py:6512-6553`
- `apps/api/rag_fusion_api/main.py:6679-6804`

## 3. 设计边界

### 3.1 产品层负责

- 调用 LightRAG 检索接口并接收候选。
- 将检索候选和来源资产转换为统一证据单元。
- 按来源链去重，形成稳定的本轮证据 ID。
- 基于本轮证据生成结构化答案。
- 校验答案事实和证据之间的绑定。
- 只向用户展示答案实际使用的证据。
- 记录生成、校验、重试、拒答和模型用量。

### 3.2 产品层不负责

- 重写 MinerU/RAG-Anything 解析。
- 自行实现向量检索、图谱检索或 rerank 算法。
- 在检索未命中时扫描整个知识库猜测来源。
- 修改原始正文、表格值、OCR 或视觉摘要中的事实。
- 使用领域或文件名规则决定答案和证据绑定。

### 3.3 上游依赖边界

产品只能对上游实际返回或已入库的可追溯资料生成答案。上游解析遗漏、OCR 错误或视觉摘要错误不能由来源绑定层修正；这些情况必须保留诊断并按证据不足处理。

## 4. 统一证据模型

所有可用于回答的资料转换为内部 `EvidenceUnit`：

```json
{
  "evidence_id": "E1",
  "document_id": "doc-id",
  "document_title": "document.pdf",
  "kind": "text",
  "semantic_content": "可供模型回答和校验的完整语义文本",
  "page_start": 2,
  "page_end": 2,
  "render_payload": {},
  "provenance": {
    "final_chunk_id": "chunk-id",
    "sidecar_ref_ids": ["ref-id"],
    "source_block_ids": ["block-id"],
    "asset_id": null
  },
  "retrieval": {
    "source": "lightrag",
    "score": null,
    "rank": 1
  }
}
```

### 4.1 正文证据

- `semantic_content` 使用未改写的 final chunk 或其可追溯原文段落。
- `render_payload` 保存用于来源弹窗的正文段落、页码和定位信息。

### 4.2 表格证据

- `semantic_content` 使用表名、表头、行名、列名和值组成的可读文本。
- `render_payload` 保存结构化表格和预览信息。
- 表格值不得只依赖图片 OCR 后的无结构字符串进行精确回答；存在结构化表格时必须优先使用结构化数据。

### 4.3 图片证据

- `semantic_content` 只允许由 caption、OCR 和已记录的 visual summary 组成。
- `render_payload` 保存原图、页码和可用的定位信息。
- 缺少可核验语义内容时，图片可以展示，但不能支持描述图片含义的确定性答案。

### 4.4 去重规则

证据去重基于真实来源链，而不是问题文本或文件领域：

1. 同一 `asset_id` 只形成一个资产证据。
2. final chunk 和 sidecar chunk 指向相同 source blocks 时合并为一个证据。
3. 同一物理文档、同一页、相同来源块集合形成同一 provenance key。
4. 仅文本相似但 provenance 不同的资料不得错误合并。

## 5. 查询与回答流程

```text
用户问题
  -> 查询规划和必要的 query rewrite
  -> LightRAG /query/data 检索
  -> 将 chunks、可追溯来源和相关资产转换为 EvidenceUnit
  -> 按 provenance 去重和按检索结果排序
  -> 结构化答案生成
  -> 确定性校验
  -> 必要时受约束重生成
  -> 仍不通过则删除无支持内容或拒答
  -> 返回答案和答案实际使用的证据
```

知识图谱实体和关系可以帮助 LightRAG 召回，但只有能够追溯到 final chunk 或资产的资料才能成为用户证据。

## 6. 结构化回答契约

答案模型只能看到本轮选定的 EvidenceUnit，并必须返回：

```json
{
  "claims": [
    {
      "text": "该项目实施时间为2024.01至2024.12。",
      "supports": [
        {
          "evidence_id": "E1",
          "support_quote": "项目实施时间：2024.01-2024.12"
        }
      ]
    }
  ],
  "insufficient_evidence": false
}
```

约束如下：

- 每个事实、数字、日期、比较和结论必须位于一个 claim 中。
- 每个 claim 至少包含一个 support。
- `evidence_id` 只能引用输入给模型的证据。
- `support_quote` 必须是对应 `semantic_content` 中的原始支持内容。
- 模型不得输出候选证据以外的来源。
- 多文档综合结论分别绑定各自证据，不按文档数量强制平均分配。

前端答案可以将 claims 渲染为自然段或列表，并在每个 claim 后显示去重后的 `[E]`。

## 7. 校验与失败策略

### 7.1 确定性校验

返回用户前必须检查：

- 所有 `evidence_id` 均存在于本轮 EvidenceUnit 集合。
- 所有 `support_quote` 均可在对应证据中定位。
- claim 中的数字、日期、金额、比例必须在至少一条支持内容中出现。
- 表格精确值必须能在同一表格的有效行列关系中找到。
- 图片含义只能由该图片的 caption、OCR 或 visual summary 支持。
- 最终展示证据集合等于 claims 实际引用证据集合。
- 相同 provenance key 不得重复展示。

### 7.2 语义边界

确定性校验可以证明来源存在和精确事实一致，但不能数学意义上保证所有概括均无语义偏差。为降低风险：

- 提示词要求保守概括，不允许引入证据之外的因果关系或结论。
- 精确事实优先使用接近原文的表达。
- 语义跨度较大的综合结论必须绑定多条支持内容。
- 无法通过结构、引用和关键事实校验的 claim 不得显示。

### 7.3 失败处理

1. 首次生成未通过校验时，只携带失败原因和原 EvidenceUnit 进行一次受约束重生成。
2. 重生成后仍失败，删除不受支持的 claim。
3. 删除后无法回答核心问题，返回“现有资料不足以支持回答”。
4. 不允许通过增加弱相关候选或扫描整库来使校验通过。

## 8. 调用与用量

- LightRAG `/query/data` 负责检索，不调用 LightRAG 自由文本答案作为最终用户答案。
- 产品调用一次配置的答案模型生成结构化 claims。
- 仅校验失败时允许一次受约束重生成。
- 生成和重生成均记录模型、token、耗时、结果和失败原因。
- 记录 retrieval candidate count、normalized evidence count、deduped evidence count、used evidence count 和 rejected claim count。
- rerank 仍按上游可观测事实记录；不可观测时保留 `unknown_unobservable`。

该方案默认不增加正常查询的答案模型调用次数：它以产品结构化答案调用替代现有 LightRAG 自由文本答案调用。

## 9. 迁移原则

- 先用测试固定通用不变量，再切换查询主链。
- 保留现有来源解析和前端 `evidence_pack`/来源接口，优先复用已有数据模型。
- 新链路稳定后，移除主查询链中的答案后猜测、整库补证据和领域重组。
- 简历、医学论文、表格和图片只作为真实回归样本，不参与规则判断。
- 迁移期间不得同时维护两套会改变用户答案的默认路径；旧路径仅作为对照诊断，不对用户输出。

## 10. 验收标准

### 10.1 通用不变量

- 每个展示的 `[E]` 均来自本轮 LightRAG 检索结果或其直接可追溯资产。
- 每个 claim 至少有一个可定位的原始支持内容。
- 最终来源中不存在答案未引用的候选。
- 不通过“至少显示 N 条来源”补足证据。
- 相同 provenance 的正文、sidecar 和资产不会重复显示。
- 新增其他领域文档时，不需要增加领域专用答案绑定代码。

### 10.2 精确事实

- 姓名、组织、日期、金额、比例和数量与支持内容一致。
- 表格问题的行、列和值可以在同一结构化表格中核验。
- 答案中出现而证据中不存在的数字或日期会被拒绝。

### 10.3 多文档

- 每个文档的结论绑定到该文档的证据，不交叉绑定。
- 综合结论引用所有实际支持该结论的证据，不按文档数量机械补齐。
- references、目录等低价值候选不能因为词面相似成为最终证据。

### 10.4 图片

- 图片描述只来自该图片的可核验语义内容。
- 没有 caption、OCR 或 visual summary 时，不生成图片含义。
- 来源弹窗只展示答案实际使用的图片，不附带同页其他图片或表格。

### 10.5 失败与审计

- 检索无直接证据时明确拒答，不使用模型常识补充。
- 校验失败、重生成、claim 删除和最终拒答均有审计记录。
- 正常请求只发生一次答案生成调用，失败重试不会超过一次。

## 11. 非目标

- 本设计不修改 LightRAG、RAG-Anything 或 MinerU 上游代码。
- 不在产品层实现新的解析、OCR、视觉识别、向量检索或 rerank 算法。
- 不保证上游错误解析出的事实正确，只保证用户答案不超出可追溯证据。
- 不在本阶段实现复杂事实推理证明、专业医学结论审查或人工审核工作流。

## 12. 决策

采用“LightRAG 检索 + 产品统一证据 + 结构化答案生成 + 确定性校验 + 失败关闭”的通用方案。

不采用继续增加简历、Table/Figure、多论文等场景规则的方案；暂不修改 LightRAG 上游引用协议，以避免维护上游分支。
