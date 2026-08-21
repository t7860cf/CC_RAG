# 阶段一当前上传文档差异报告（2026-07-03）

## 结论

当前上传的医学 PDF 已经成功进入 LightRAG 文件 pipeline，但 final chunk 结构质量不满足阶段一“final chunk 可用性”要求。

问题不在“是否入库成功”，也不在知识库页面读取了 preview chunk，而在：

```text
MinerU content_list
  -> LightRAG MinerU sidecar
  -> LightRAG paragraph semantic final chunks
```

这条链路中，sidecar 没有把混合 H1/H2 文档的 section 边界充分传给 P chunker，导致 final chunk 偏长并存在跨 section 合并风险。

## 样本文档

- 产品文档 ID：`doc-4d9653de27dd`
- 标题：`Maturi RK. JAMA Ophthalmol. 2018.pdf`
- 产品状态：`indexed`
- 产品记录 chunk 数：`16`
- LightRAG workspace：`kb_8cff79bb4f07ca8c`
- LightRAG 入库方式：`lightrag_file_pipeline`
- LightRAG process options：`P!`
- chunking mode：`P`
- KG：阶段一默认跳过，`skip_kg=true`

## 三层产物对比

### 1. MinerU raw bundle

raw bundle 路径：

```text
runtime/lightrag-workspaces/kb_8cff79bb4f07ca8c/inputs/kb_8cff79bb4f07ca8c/__parsed__/doc-4d9653de27dd.pdf.mineru_raw
```

关键文件存在：

- `content_list.json`
- `content_list_v2.json`
- `middle.json`
- `full.md`
- `layout.pdf`
- `images/`

`content_list.json` 统计：

- 总 item 数：`192`
- 类型分布：
  - `text`: `112`
  - `footer`: `38`
  - `header`: `19`
  - `page_number`: `10`
  - `page_footnote`: `6`
  - `table`: `4`
  - `chart`: `2`
  - `image`: `1`
- 标题层级：
  - H1：`1`
  - H2：`17`

`middle.json` 统计：

- 约 `311` 个带 bbox/type 的结构项。
- 比 `content_list.json` 更细，但当前 LightRAG `MinerUIRBuilder` 主要消费 `content_list.json`，没有把 `middle.json` 作为层级事实源。

### 2. LightRAG sidecar

sidecar 路径：

```text
runtime/lightrag-workspaces/kb_8cff79bb4f07ca8c/inputs/kb_8cff79bb4f07ca8c/__parsed__/doc-4d9653de27dd.pdf.parsed/doc-4d9653de27dd.blocks.jsonl
```

统计：

- sidecar content blocks：`19`
- `merge_boundary=true`：`0`
- H1/H2 section 被合并为较粗的 section block。

代表性 block：

- H1 title block：约 `5479` 字符
- `Methods`：约 `608` 字符
- `Study Population`：约 `1051` 字符
- `Treatment Protocol`：约 `2119` 字符
- `DME Treatment`：约 `6765` 字符
- `Safety`：约 `6257` 字符
- `Discussion`：约 `5880` 字符
- `Conclusions`：约 `18320` 字符
- `REFERENCES`：约 `4248` 字符

### 3. LightRAG final chunks

final chunk 统计：

- final chunks：`16`
- 最短：约 `1205` 字符
- 平均：约 `3990` 字符
- 最长：约 `7717` 字符
- 超过 `3000` 字符：`12`
- 超过 `5000` 字符：`5`

典型合并：

- chunk 1 合并了 `Methods` 到 `Statistical Analysis` 多个 section，约 `7717` 字符。
- chunk 6 合并了 `Effect of Treatment`、`Visual Acuity`、`Retinal Thickening`。
- chunk 10 合并了 `Discussion` 和 `Strengths and Limitations`。
- `Conclusions` 因单个 section 太长，被切成多个 chunk，但 refs 仍来自同一个大 section block。

## 根因判断

当前根因分两层：

1. 已确认的阶段一主问题：
   - LightRAG `MinerUIRBuilder` 对混合 H1/H2 文档没有给 H2 section 写入 `merge_boundary`。
   - P chunker 因此可以跨 section 合并。
   - 这解释了 final chunk 数量少、chunk 偏长和跨节风险。

2. 后续可能问题：
   - 部分单个 section 本身已经很长，例如 `DME Treatment`、`Safety`、`Conclusions`。
   - 即使修复 `merge_boundary`，这类 section 仍可能产生较长 chunk。
   - 这需要再评估是否进入 `middle.json/content_list_v2` 的 paragraph-level sidecar 方案。

## 方案判断

### 推荐先执行方案 A

在上游 LightRAG 修 MinerU sidecar 边界传递：

- 对混合 H1/H2 文档中带正文 payload 的 H2/H3 section 设置 `merge_boundary=true`。
- H1 文档标题不强制作为独立边界。
- 不根据“论文”“简历”“Methods”等关键词写规则。
- 不在产品层重新切 final chunk。

该方案直接对应已确认根因，改动最小，且可通过重新入库验证。

### 暂不直接执行方案 B

方案 B 是使用 `middle.json/content_list_v2` 生成 paragraph-level sidecar。

它解决的是更细粒度结构表达问题，适合在方案 A 后判断是否需要继续做：

- 如果方案 A 后不再跨 section 合并，阶段一主问题可收口。
- 如果单 section 过长仍影响 final chunk 可用性，再进入方案 B。

## 验收标准

重新接入 patched LightRAG 并重新入库该文档后，至少应满足：

1. 产品文档状态仍为 `indexed`。
2. 知识库管理页面读取的是 LightRAG final chunks，不是 preview chunks。
3. sidecar H2 section 中带正文的 block 写入 `merge_boundary=true`。
4. final chunks 不再把多个无关 H2 section 合并为一个长 chunk。
5. `final chunk -> sidecar.refs -> blocks.jsonl` 可追溯。
6. 如果仍有长 chunk，诊断报告能区分：
   - 跨 section 合并导致；
   - 单 section 本身过长导致。

## 当前执行状态

- 已完成事实差异核查。
- 已新增上游 LightRAG 失败测试，覆盖混合 H1/H2 文档的 section boundary 场景。
- 已确认该测试在旧实现下失败：H2 `Methods` / `Results` 的 `merge_boundary=False`。
- 已按方案 A 修改上游 LightRAG `MinerUIRBuilder`，对带正文 payload 的 H2/H3 或有 parent path 的 section 设置 `merge_boundary=true`。
- 已运行上游相关测试：

  ```text
  python -m pytest tests\parser\external\mineru\test_ir_builder.py tests\sidecar\test_writer.py tests\chunker\test_paragraph_semantic_merge_and_fallback.py -q
  ```

  结果：

  ```text
  86 passed, 2 warnings
  ```

- 已用当前上传医学 PDF 的 raw bundle 做离线验证。patched builder 输出：

  ```text
  ir_blocks: 19
  merge_boundary_blocks: 15
  final_chunks_tiktoken: 23
  max_refs_per_chunk: 2
  ```

- 该离线验证不修改当前运行中的 LightRAG 索引。要让产品页面看到新结果，需要重启使用 patched LightRAG 的服务，并重新入库或重建该文档索引。

## 线上重新入库复测

复测文档：

- 产品文档 ID：`doc-e142e4333cb4`
- 知识库：`医学0703`
- LightRAG workspace：`kb_3f9e19bff8e32032`
- LightRAG base_url：`http://127.0.0.1:9632`
- LightRAG doc_status：`processed`

复测结果：

```text
sidecar blocks: 19
merge_boundary blocks: 15
final chunks: 23
max refs per chunk: 2
```

对比旧索引：

```text
旧索引 final chunks: 16
旧索引 merge_boundary blocks: 0
新索引 final chunks: 23
新索引 merge_boundary blocks: 15
```

质量判断：

- `Methods`、`Study Population`、`Key Points`、`Study Design`、`Treatment Protocol`、`Statistical Analysis` 已拆为独立 final chunk。
- `Discussion` 和 `Strengths and Limitations` 已拆为独立 final chunk。
- `Results` + `Study Participants` 合并，属于纯标题 label 向后粘到正文 section。
- `Effect of Treatment` + `Visual Acuity` 合并，属于纯标题 label 向后粘到正文 section。
- `DME Treatment`、`Safety`、`Conclusions` 的长内容仍来自单个 sidecar section block 本身过粗，不是跨 section 合并。

剩余问题：

- H1 题名/摘要块仍有约 `5524` 字符。
- `Discussion` 单 chunk 约 `5880` 字符。
- `Conclusions` sidecar block 约 `18320` 字符，被切成 4 个 final chunks，其中包含 funder、site costs、研究人员名单等后文内容。
- 表格 chunk 仍以 LightRAG sidecar table markup 进入 final chunk，可读展示需要后续阶段处理。

结论：

方案 A 已解决阶段一的主要结构坍缩问题：P chunker 不再大范围跨 H2 section 合并。剩余长 chunk 属于单 section 粒度过粗，需在方案 B 中研究 `middle.json/content_list_v2` 的 paragraph-level sidecar。
