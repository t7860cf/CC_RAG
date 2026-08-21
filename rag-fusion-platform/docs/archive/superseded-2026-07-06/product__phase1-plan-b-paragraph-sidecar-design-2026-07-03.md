# 阶段一方案 B 设计：MinerU paragraph-level sidecar

日期：2026-07-03

## 1. 结论

方案 B 不是在产品层改 chunk 规则，也不是改用 RAG-Anything `insert_content_list` 直接入库。

推荐方案是：在上游 LightRAG 的 MinerU IR builder 中增加可选的 paragraph-level sidecar 生成能力，让 MinerU/RAG-Anything 已产生的 `content_list_v2.json` / `middle.json` 结构进入 LightRAG `.blocks.jsonl`，再交给 LightRAG P chunker 生成最终 chunks。

产品层只负责：

- 保留并传递 MinerU raw bundle。
- 启用上游 paragraph granularity 开关。
- 展示 LightRAG final chunks。
- 做差异报告和验收。

产品层不负责：

- 自己写最终 chunker。
- 用文档样例规则修标题或段落。
- 用固定 size 参数掩盖结构映射问题。

## 2. 上游事实

### 2.1 RAG-Anything

RAG-Anything 当前的 `insert_content_list()` 和完整处理链路会先调用 `separate_content(content_list)`，把 `type == "text"` 的内容拼成普通文本，再调用 LightRAG 文本插入接口。

这条链路不生成 LightRAG `.blocks.jsonl`，也不会保留 LightRAG P chunker 所需的 `blockid`、`parent_headings`、`merge_boundary`、`sidecar.refs`。

因此它不能直接解决阶段一的 final chunk 事实源问题。

### 2.2 MinerU raw bundle

当前 raw bundle 中可用产物：

- `content_list.json`：现有 LightRAG MinerU builder 主输入，扁平 item，兼容性最高，但会把标题下正文合并成较粗 section block。
- `content_list_v2.json`：按页组织，包含 `title`、`paragraph`、`table`、`list`、`image`、`chart`、`page_footnote` 等类型，粒度更接近 paragraph。
- `middle.json`：包含更细的 page、bbox、line/span、title level、block index 等信息，最适合补充标题层级和来源定位，但结构复杂。
- `full.md`：适合人工阅读顺序核验，不适合作为唯一 provenance 来源，因为缺少 page/bbox/block index/asset 结构。

### 2.3 LightRAG

LightRAG P chunker 的主输入是 `.blocks.jsonl`。

每个 content row 的关键字段包括：

- `blockid`
- `content`
- `heading`
- `parent_headings`
- `level`
- `positions`
- `merge_boundary`

最终 `kv_store_text_chunks.json` 中的 `chunk.sidecar.refs` 来自 `.blocks.jsonl` 的 `blockid`。因此 final chunk 到原始解析块的追溯能力，必须从 sidecar 生成阶段建立。

## 3. 当前问题定位

方案 A 已解决跨 H2 section 大范围合并问题。新入库医学 PDF 已从 16 个 final chunks 改善到 23 个 final chunks，`merge_boundary` 从 0 个变为 15 个。

剩余问题不是“P chunker 不工作”，而是：

- 单个 sidecar section block 仍然过粗。
- `Conclusions` 这类 section 内混入 author notes、funding、group information、site costs 等后文内容。
- final chunk 虽然不再大范围跨 H2，但仍可能来自一个超大的 sidecar block，被 P chunker 在同一 block 内 fallback split。
- 这种 split 的 `sidecar.refs` 仍只指向同一个大 block，后续来源核验粒度不足。

所以方案 B 要解决的是：把 sidecar 的最小可追溯单位从“标题下整段正文”细化到“MinerU 识别出的 paragraph/content item”。

## 4. 可选实现路线

### 路线 B1：content_list_v2-first，middle.json 补标题层级

这是推荐路线。

做法：

- 优先读取 `content_list_v2.json`。
- 按页序和页内 item 序展开为候选 content items。
- 用 `middle.json` 匹配 title 的 `level`，补齐 heading hierarchy。
- 每个 paragraph/list/table/image/chart/page_footnote 生成独立或小粒度 IRBlock。
- 继续复用现有 `IRTable`、`IRDrawing`、`IREquation`、placeholder、asset 复制和 sidecar writer。
- `content_list.json` 作为 fallback，不改变默认旧行为。

优点：

- 粒度接近产品需要的按页原文视图。
- 比直接消费 `middle.json` 简单。
- 对现有 LightRAG sidecar/P chunker 改动小。
- 能解决单 section 过粗导致的来源 refs 粗粒度问题。

风险：

- `content_list_v2` 页码可能需要从外层 page list 推导。
- title level 可能需要依赖 `middle.json` 匹配。
- page header/footer/page number 是否进入索引需要明确策略。

### 路线 B2：middle.json-first，构建完整结构 AST

阶段归属：阶段二候选方案，不进入本轮阶段一实现。

做法：

- 直接以 `middle.json` 的 preproc/para/line/span 为主输入。
- 从中恢复 title、paragraph、bbox、page、asset、自引用路径。
- 再生成 LightRAG IRBlock。

优点：

- 来源定位最强。
- 可为阶段二 source span/highlight 打更完整基础。

风险：

- 实现复杂，容易把 line/span 误当 paragraph，造成碎片化和噪声 chunk。
- 需要定义一套稳定 AST 映射规则，短期风险高。
- 对阶段一“final chunk 可用性收口”来说过重。

阶段二可重新评估它，用于 answer citation 来源核验、按页原文高亮、bbox/source span 精细定位和资产展示。

### 路线 B3：full.md-first

不推荐。

`full.md` 阅读顺序清楚，但缺少 page/bbox/block index/asset provenance。用它做主输入会让阶段一 chunk 看起来更顺，但会破坏阶段二来源核验基础。

### 路线 B4：RAG-Anything insert_content_list

不采用。

它会走普通文本插入，不能产出 LightRAG sidecar refs，不满足阶段一 final chunk 事实源要求。

## 5. 推荐设计

### 5.1 上游改造边界

修改位置应在上游 LightRAG：

```text
upstream/LightRAG/lightrag/parser/external/mineru/ir_builder.py
```

可以新增小的辅助模块，但所有逻辑仍属于 LightRAG MinerU parser adapter。

产品层不实现结构映射规则。产品层最多传入一个上游开关，例如：

```text
MINERU_IR_GRANULARITY=paragraph
```

默认仍保持现有 `heading` granularity，避免影响其他文档和旧测试。

### 5.2 输入选择

读取顺序：

1. 如果开启 paragraph granularity 且 `content_list_v2.json` 存在且结构合法，使用 B1。
2. 如果 `content_list_v2.json` 不可用，阶段一 fallback 到当前 `content_list.json` builder。
3. 阶段二做来源核验/原文高亮时，再评估是否引入 B2 的 `middle.json-first` AST。
4. 否则 fallback 到当前 `content_list.json` builder。

`full.md` 只作为调试和人工差异报告参考，不进入主映射。

### 5.3 paragraph block 映射

展开 `content_list_v2.json` 后，按以下方式生成 IRBlock：

- `title`：更新 heading stack；当标题后无正文时允许生成 heading-only block，让 LightRAG HeadingGlue 向后粘到子内容。
- `paragraph`：生成 paragraph-level body block，继承当前 heading、level、parent_headings。
- `list`：保留列表语义，作为独立 body block 或列表 paragraph block。
- `table`：继续生成 table placeholder 和 `IRTable`，不能降级成纯文本。
- `image/chart`：继续生成 drawing placeholder 和 `IRDrawing`，保留 asset path。
- `page_footnote`：作为独立附注类 block，不能默认挂在前一个正文 section 下面。
- `page_header/page_footer/page_number`：不进入 final chunk 主索引；保留在 raw bundle 和后续按页原文视图中。若上游 sidecar spec 要求正文完全拼接还原，需在上游增加明确的 non-indexed/layout block 设计，不应混进 body chunk。

### 5.4 heading 和 parent_headings

标题层级来源优先级：

1. `middle.json` 中同页、文本、bbox 近似匹配到的 title level。
2. `content_list.json` 中同文本 title 的 `text_level`。
3. 当前 builder 的既有 heading fallback。

生成规则：

- 当前 heading 不重复写入每个 paragraph 的正文开头。
- paragraph block 通过 `heading/level/parent_headings` 携带结构。
- 标题真实出现的位置由 title item 或第一个正文 block 保留，避免 merged text 大量重复标题。
- 需要用测试固定这一点，确保 sidecar merged text 不出现标题重复膨胀。

### 5.5 merge_boundary 策略

不能把每个 paragraph 都设为不可合并，否则 final chunks 会过碎。

推荐规则：

- section 起点的第一个 body paragraph：`merge_boundary=true`。
- `page_footnote`、references、appendix/author notes 等语义区块起点：`merge_boundary=true`。
- 同一 section 内普通连续 paragraph：默认不设 `merge_boundary`，交给 P chunker 按 target/level/parent path 合并。
- 不同 parent_headings 或不同 session_type 之间不能合并。

目标是让 LightRAG 仍负责最终 chunk 合并，但不能把不同语义区块合回一个粗 block。

### 5.6 provenance

每个 paragraph-level IRBlock 必须保留：

- `positions`: page + bbox。
- `self_ref` 或等价 extras：指向 `content_list_v2.json#/page/item` 或 `middle.json#/<path>`。
- `blockid`: 由 sidecar writer 生成，并进入 final chunk `sidecar.refs`。

阶段一只要求 final chunk 能追到 blocks.jsonl 和 page/bbox。阶段二再做 answer citation -> chunk -> block -> 原文高亮 UI。

### 5.7 产品层接入

产品层阶段一只做三件事：

1. 上传/入库时确保 LightRAG 使用 patched upstream 和 paragraph granularity 开关。
2. 知识库详情读取 LightRAG final chunks，不展示产品 preview chunk。
3. 保存差异报告：raw artifact count、sidecar block count、merge_boundary count、final chunk count、orphan asset warning、refs 覆盖率。

不在产品 API 中新增 chunk 规则。

## 6. 实施顺序

这是实施顺序，不是多个并列方案：

1. 写上游失败测试：用最小 `content_list_v2 + middle.json` fixture 复现“多个 paragraph 被合成一个粗 section block”。
2. 在 LightRAG MinerU builder 增加 opt-in paragraph granularity。
3. 保持 table/image/equation placeholder 行为不回退。
4. 运行 LightRAG parser/chunker/sidecar 测试。
5. 用当前医学 PDF、简历类 PDF、表格/图片类 PDF 各重新入库一次，生成差异报告。
6. 产品层只接开关和展示最终 chunks。

## 7. 阶段边界

属于阶段一必须收口：

- LightRAG final chunks 是知识库详情的事实源。
- final chunks 不再由超粗 sidecar block 导致不可解释。
- final chunk 的 `sidecar.refs` 能回到 paragraph-level `blocks.jsonl`。
- 知识库文档详情能展示最终 chunk 列表和 chunk 原文。

不属于阶段一，进入阶段二/三：

- 点击 chunk 高亮按页原文。
- answer citation -> final chunk -> 原文上下文 UI。
- 表格、图片、公式的可视化来源核验。
- rerank 和 answer reference 精细绑定。

## 8. 验收标准

### 8.1 上游 parser/sidecar 验收

- 开启 paragraph granularity 时，`blocks.jsonl` content rows 明显来自 MinerU paragraph/content items，而不是只按 heading 聚合。
- 每个 body content row 有稳定的 `blockid`、`heading`、`level`、`parent_headings`、`positions`。
- section 的第一个正文 paragraph 有 `merge_boundary=true`。
- 同一 section 内普通连续 paragraph 不被强行全部锁死，仍允许 P chunker 合理合并。
- `page_footnote`、references、appendix/author notes 不默认挂在前一个正文 section 下面。
- table/image/equation placeholder 与对应 sidecar JSON 一一对应，没有 orphan warning。
- `content_list_v2` 缺失或异常时，自动 fallback 到现有 `content_list.json` 行为。

### 8.2 final chunk 验收

- final chunk 数量不使用固定数字验收；按文档结构变化，但不能退化成少量超粗 chunks。
- 一个 final chunk 的 `sidecar.refs` 可以覆盖多个 paragraph blocks，但不能跨不同 parent heading path 合并无关 section。
- 长 section 被拆分时，多个 final chunks 的 refs 应分别指向更细 paragraph blocks，而不是都只指向同一个巨型 section block。
- heading-only block 不单独成为最终无意义 chunk；它应向后跟随对应正文或被合理保留为结构标签。
- `kv_store_text_chunks.json` 中每个 chunk 都能通过 `sidecar.refs` 找到 `blocks.jsonl` 中的 source block。

### 8.3 产品层验收

- 知识库管理页文档详情展示 LightRAG final chunks，不展示产品 preview chunks。
- 文档记录的 chunk_count 与 LightRAG doc_status / text_chunks 可解释一致。
- chunk 详情按钮对所有 indexed 文档可见；没有 chunk 时显示可读空状态，不显示调试字段。
- 入库完成状态必须等待 LightRAG doc_status processed 和 final chunks 可读取后再显示成功。
- 差异报告记录 raw items、sidecar blocks、final chunks、refs 覆盖率、asset orphan warning。

### 8.4 多样本验收

验收样本不能只看一个简历文件。

至少覆盖：

- 医学论文 PDF：验证长 section、references、footnotes、tables。
- 简历/项目经历类 PDF：验证时间线、项目段落、标题层级。
- 表格/图片类 PDF：验证 table/drawing placeholder 和 sidecar JSON 不破坏。

通过标准不是固定 chunk 数，而是：

- 结构边界可解释。
- final chunk 能追溯。
- 不跨无关语义区块。
- 不丢重要正文。
- 不把 layout 噪声混成主要检索 chunk。

## 9. 不做事项

- 不改产品层 chunk 规则来修某一个样例。
- 不用 `CHUNK_P_SIZE` / overlap size 作为主解决方案。
- 不把 RAG-Anything `insert_content_list` 当成 LightRAG sidecar pipeline。
- 不把 `full.md` 当成唯一事实源。
- 不提前实现阶段二来源高亮 UI。

## 10. 2026-07-03 执行记录

本轮已执行 B1：

- 上游 LightRAG `MinerUIRBuilder` 增加 opt-in `MINERU_IR_GRANULARITY=paragraph`。
- 开启后优先读取 `content_list_v2.json`，按 page/item 顺序生成 paragraph-level IRBlock。
- `content_list_v2.json` 缺失或异常时 fallback 到现有 `content_list.json` 路径。
- `page_header`、`page_footer`、`page_number` 不进入 final chunk 主索引。
- `page_footnote` 作为 appendix block 输出，不默认挂到前一个正文 section。
- table/image/chart 继续复用现有 `IRTable` / `IRDrawing` placeholder 和 sidecar writer。
- 修复 LightRAG P chunker tail absorption 丢 `blockids` 的 provenance 缺口。
- 产品 API 启动独立 LightRAG workspace 时默认注入 `MINERU_IR_GRANULARITY=paragraph`。

真实医学 PDF raw bundle 离线诊断结果：

```text
sidecar_blocks: 99
merge_boundary: 22
final_chunks_char2000: 58
chunks_with_refs: 58
missing_refs: []
max_block_chars: 3553
max_chunk_chars: 1999
```

这说明 B1 已经解决“单个 heading-level sidecar block 过粗”和“final chunk refs 粒度不足”的主要问题。正式页面验证仍需要重启 LightRAG 服务并重新入库样本，因为旧索引不会自动重建。

## 11. 2026-07-03 B1.1 执行记录

本轮基于新上传医学 PDF 的事实核查继续收口 B1：

- 新入库文档已从旧链路的 16 个 final chunks 改善为 34 个 final chunks。
- LightRAG 日志确认走 `mineru`、写出 99 个 sidecar blocks、使用 `Chunking P: size=2000, overlap=100`。
- `kv_store_text_chunks.json` 中 34/34 个 final chunks 均有 `sidecar.refs`，说明 final chunk -> sidecar block 的 provenance 已可用。
- 暴露的新问题是：`content_list_v2.json` 中部分页面装饰文本会被误标成普通 `paragraph`，导致页眉/页脚/页码进入 final chunks。

B1.1 修正：

- 在上游 LightRAG `MinerUIRBuilder` 的 paragraph granularity 路径中，使用同源 `content_list.json` 的 `header/footer/page_header/page_footer/page_number` 标注构建页面装饰索引。
- 仅当 v2 的 `paragraph/text` 与 v1 装饰项同时满足“文本归一后相同、页码相同、bbox 高重叠”时过滤。
- 不按文件名、期刊名、页眉具体文字、简历字段或业务样例定制规则。
- 缺少 bbox 时不做过滤，避免只凭文本误删正文。

验证：

```text
python -m pytest tests\parser\external\mineru\test_ir_builder.py::test_adapter_paragraph_granularity_filters_v2_decorations_using_v1_marks -q
1 passed, 2 warnings

python -m pytest tests\parser\external\mineru\test_ir_builder.py tests\sidecar\test_writer.py tests\chunker\test_paragraph_semantic_merge_and_fallback.py tests\chunker\test_paragraph_semantic_split_long_block.py -q
100 passed, 2 warnings

python -m pytest tests\test_sidecar_poc.py tests\test_lightrag_workspace_manager.py -q
6 passed, 1 warning
```

后续验证要求：

- 重启服务后新建知识库或重新入库；旧 LightRAG 索引不会自动变更。
- 检查同一医学 PDF 的 first final chunk 不应再是单独页眉。
- 检查 final chunks 仍保留 `sidecar.refs`。
- 用简历类、多页普通 PDF、表格/图片类 PDF 做回归，确认正文短行、标题、公司名、时间段不会被误删。
