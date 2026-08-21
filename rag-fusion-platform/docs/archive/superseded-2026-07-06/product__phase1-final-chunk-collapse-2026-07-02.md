# 阶段一：final chunk 结构坍缩诊断与处理口径

日期：2026-07-02

## 阶段一边界

阶段一目标是把正式入库事实源切到 LightRAG 文件 pipeline：

```text
上传文档
  -> RAG-Anything/MinerU 解析
  -> 预置 LightRAG MinerU raw bundle
  -> LightRAG sidecar / pipeline
  -> LightRAG final chunks / doc_status / 索引
```

阶段一只验收入库事实源和 final chunk 可用性，不验收完整来源核验 UI、rerank、query rewrite、完整用量审计。这些分别属于后续阶段。

## 当前问题

事实源已经切到 LightRAG final chunks，但真实样例显示 final chunk 结构发生坍缩：

```text
RAG-Anything/MinerU content_list: 166 项
LightRAG sidecar content blocks: 27 个
LightRAG final chunks: 4 个
```

新增诊断接口：

```text
GET /v1/knowledge-bases/{knowledge_base_id}/documents/{document_id}/index-diagnostics
```

在当前样例 `poc-kb / doc-9157d7302568` 上的诊断结果：

```json
{
  "document_status": "indexed",
  "raw_bundle": {
    "content_list_count": 166,
    "files": {
      "content_list.json": true,
      "content_list_v2.json": true,
      "full.md": true,
      "middle.json": true,
      "layout.pdf": true
    },
    "type_counts": {"text": 159, "image": 6, "list": 1},
    "text_level_counts": {"2": 27, "none": 132}
  },
  "final_chunks": {
    "chunk_count": 4,
    "max_refs_per_chunk": 10
  },
  "sidecar": {
    "block_count": 27,
    "level_counts": {"2": 27},
    "parent_path_count": 2
  },
  "structure_analysis": {
    "status": "collapsed",
    "likely_cause": "sidecar_structure_too_flat_for_lightrag_p_chunker",
    "next_step": "repair_adapter_structure_mapping"
  },
  "warnings": [
    "final_chunks_merge_multiple_sidecar_blocks",
    "sidecar_blocks_share_single_level",
    "final_chunk_count_lower_than_sidecar_blocks"
  ]
}
```

这说明问题不在“没有入库”或“仍使用 preview chunk”，而在上游结构传递后 LightRAG P chunker 的输入层级过平。

## 根因判断

已用 CodeGraph 索引和源码核查确认：

1. RAG-Anything `insert_content_list()` 不保证 content_list item 成为 final chunk。它会把文本合并成普通文本再交给 LightRAG。
2. LightRAG MinerU 正式链路是 `content_list.json -> MinerUIRBuilder -> write_sidecar -> paragraph_semantic(P) chunker`。
3. LightRAG `MinerUIRBuilder` 当前主要读取 `content_list.json`，不读取 `middle_json` 作为层级来源。
4. 当前样例里 sidecar block 几乎都是 `level=2`，parent path 变化很少。
5. LightRAG P 模式会合并同级、同 parent、低于 ideal token 的 block，因此 27 个 sidecar blocks 合并成 4 个 final chunks 是当前输入结构下的合理结果。

已对当前样例补充核查：

- `middle_json` 的 `pdf_info[].preproc_blocks[]` 里有 MinerU block type、bbox、index、lines/spans 和 `level`，但当前样例的标题层级仍主要是 `level=2`。
- markdown 产物同样大量使用 `##`，不能直接提供比 `content_list.text_level` 更可靠的父子层级。
- RAG-Anything 原始输出使用前缀文件名，例如 `*_middle.json`、`*.md`、`*_layout.pdf`、`*_content_list_v2.json`；阶段一已修复产品侧 raw bundle staging，使这些文件以 LightRAG/MinerU 约定的 canonical 文件名进入 workspace。
- 但 LightRAG `MinerUIRBuilder` 当前仍只消费 `content_list.json` 生成 sidecar；补齐 `middle.json/full.md/content_list_v2.json` 是必要输入完整性修复，不会单独改变当前 final chunk 坍缩。
- 因此当前不能据此直接实现通用层级修复；下一步必须继续围绕 LightRAG MinerU adapter 如何消费稳定结构证据做设计，而不是从样例文本写规则。

本质问题：

```text
adapter / sidecar 层没有把上游解析结构充分表达成 LightRAG 可消费的 heading、level、parent_headings、positions。
```

## 解决方案

### 1. 保留 LightRAG final chunks 为正式事实源

继续保持：

- 知识库管理展示 LightRAG final chunks。
- `doc_status.chunks_count / chunks_list` 与产品层文档状态一致。
- 产品层 preview / traceable chunks 不参与正式索引、知识库 chunk 展示和检索事实源。

### 2. 用诊断接口解释结构坍缩

阶段一先要求任何入库文档都能解释三层数量变化：

```text
content_list count
  -> sidecar block count
  -> final chunk count
```

诊断需要展示：

- raw bundle 中 `content_list` 数量、类型分布、`text_level` 分布。
- raw bundle 中 canonical 辅助文件存在性：`content_list_v2.json`、`full.md`、`middle.json`、`layout.pdf`。
- raw bundle 中被识别为标题的 `heading_items`，包括 index、page_idx、text_level、text。
- final chunk 数量。
- 每个 final chunk 合并的 sidecar refs 数量。
- 每个 final chunk 的 sidecar refs 对应到哪些 sidecar block heading。
- sidecar block 数量。
- sidecar level 分布。
- sidecar parent path 分布。
- 阶段一风险 warning。

当前已实现后端只读诊断接口，作为后续修复 adapter 的事实依据。

### 3. 最小修复切入点：adapter 结构映射

下一步修复点不是产品层重新切 chunk，也不是单独调 `CHUNK_P_SIZE`。

优先检查和改进：

1. `content_list.text_level` 是否足以表达标题层级。
2. `middle_json` 或 markdown 是否包含更可靠的标题、段落、页序、层级信息。
3. 产品预置 raw bundle 是否已经完整复制 `middle.json` / markdown / assets。当前已完成文件名适配和诊断验证。
4. LightRAG `MinerUIRBuilder` 是否只能从 `content_list.json` 推断层级；如果是，是否需要通过上游可接受的 adapter 输入补足层级，而不是产品层生成 final chunks。当前结论是：它只读 `content_list.json`。
5. sidecar `heading / level / parent_headings / positions` 是否能表达文档主要结构。

不做：

- 不写“简历日期是标题”这类样例规则。
- 不把 preview chunks 再提交给 LightRAG。
- 不把阶段二来源核验 UI、阶段三 rerank、阶段四用量审计混入阶段一验收。

## 阶段一验收标准

### 必须通过

1. 确认入库走 LightRAG 文件 pipeline，不走产品层 traceable chunks。
2. 知识库管理展示 LightRAG final chunks。
3. LightRAG `doc_status.chunks_count / chunks_list` 与产品文档状态和 chunk 展示一致。
4. 入库诊断接口能读取 final chunks 和 sidecar blocks。
5. 入库诊断接口能读取 raw bundle canonical 辅助文件存在性。
6. 入库诊断接口能解释 `sidecar blocks -> final chunks` 的数量变化。
7. 如果 final chunks 明显少于 sidecar blocks，系统能标记合并风险。
8. 如果 sidecar blocks 大量同级同 parent，系统能标记结构压平风险。
9. 任何修复不得把产品层 preview chunks 重新变成正式索引事实源。

### 不作为阶段一验收

1. 答案中哪句话用了哪个证据。
2. 来源核验弹窗的完整展示。
3. chunk 在按页原文中的高亮定位。
4. rerank 是否真实调用。
5. query rewrite / answer token 明细。
6. embedding、entity/relation、summary 的完整模型调用审计。
7. 异常重复调用治理。

这些属于阶段二、三、四。

## 本轮上游修复结论

已在上游 LightRAG 增加通用结构透传和合并边界协议：

- `MinerUIRBuilder` 会保留 heading item 上显式携带的 `parent_headings`。
- 对 MinerU 常见的扁平 heading 文档，如果多个 heading 全部处于同一 `text_level`，adapter 会在有正文/表格/图片/公式 payload 的 section block 上声明 `merge_boundary=true`。
- 纯标题标签 block 不声明边界，由 P chunker 前向粘到后一个有内容的 section，避免标题单独成为无意义 chunk。
- `write_sidecar` 会把 `IRBlock.merge_boundary` 写入 `blocks.jsonl`。
- `paragraph_semantic(P)` chunker 在 LevelMerge 时不跨越右侧 `merge_boundary`，但允许纯标题标签前向粘到同级边界 section。

这不是产品层 chunk 规则，也不是针对简历样例的标题修正。修复点在 LightRAG 上游 adapter/sidecar/chunker 协议，解决的是“sidecar 结构过扁导致 P chunker 合理但过度合并”的问题。

对当前真实样例离线验证：

```text
MinerU raw bundle
  -> patched MinerUIRBuilder
  -> patched write_sidecar
  -> patched paragraph_semantic(P), chunk_token_size=2000, overlap=100
```

结果：

```text
IR blocks: 27
merge_boundary blocks: 25
heading-only blocks: 2
final chunks: 25
max refs per chunk: 2
tokenizer: gpt-4o-mini / tiktoken
```

对比当前存量索引诊断：

```text
旧 final chunks: 4
旧 max refs per chunk: 10
patched final chunks: 25
patched max refs per chunk: 2
```

说明阶段一核心坍缩问题已在上游链路层定位并修复。当前产品运行时的已入库文档仍是旧索引结果，需在接入 patched LightRAG 后重新入库/重建索引，才能让产品诊断接口从 `collapsed` 变为正常。

## 当前已验证

已新增测试：

```text
tests/test_document_visual_acceptance_api.py::DocumentVisualAcceptanceApiTest::test_document_index_diagnostics_explains_final_chunk_merging_from_sidecar_refs
tests/test_single_document_ingestion_api.py::SingleDocumentIngestionApiTest::test_generate_profile_stages_mineru_raw_bundle_for_lightrag_pipeline
upstream/LightRAG/tests/parser/external/mineru/test_ir_builder.py::test_adapter_preserves_explicit_parent_headings_on_content_items
upstream/LightRAG/tests/parser/external/mineru/test_ir_builder.py::test_adapter_marks_flat_heading_sections_as_merge_boundaries
upstream/LightRAG/tests/sidecar/test_writer.py::test_writer_emits_merge_boundary_when_block_declares_it
upstream/LightRAG/tests/chunker/test_paragraph_semantic_merge_and_fallback.py::test_paragraph_semantic_respects_merge_boundary_rows
upstream/LightRAG/tests/chunker/test_paragraph_semantic_merge_and_fallback.py::test_merge_boundary_keeps_heading_only_label_with_next_section
```

已运行：

```text
cd upstream/LightRAG
python -m pytest tests/chunker/test_paragraph_semantic_merge_and_fallback.py tests/sidecar/test_writer.py tests/parser/external/mineru/test_ir_builder.py -q

cd rag-fusion-platform
python -m pytest tests/test_document_visual_acceptance_api.py tests/test_sidecar_poc.py tests/test_lightrag_workspace_manager.py tests/test_single_document_ingestion_api.py -q
```

结果：

```text
83 passed, 2 warnings
63 passed, 1 warning
```
