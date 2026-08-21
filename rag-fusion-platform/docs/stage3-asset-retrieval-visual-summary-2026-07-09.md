# 阶段三资产检索与 visual_summary 收口记录（2026-07-09）

## 目标

本轮收口阶段三中“图片/表格资产如何参与检索和答案生成”的必修项，重点不是 UI 能显示图片，而是：

- 图片资产已有 caption/OCR/VLM summary 时能参与资产候选召回。
- LightRAG 弱答或拒答但产品侧有明确资产证据时，使用资产兜底答案。
- 中文 `图1/表3`、顺序问法“第一张图”、多文档同编号 Figure/Table 能稳定匹配。
- 资产兜底路径写入 debug 和 usage，便于排查。

## 上游事实边界

固定上游顾问 Copernicus 复核结论：

- RAG-Anything/MinerU 通常能提供 `img_path/image_caption/image_footnote/page_idx`、`table_body/table_caption/table_footnote/page_idx`，但 caption、OCR、bbox、VLM summary 都不是每个资产必有。
- VLM summary 不是 MinerU 原生字段，是 RAG-Anything 或 LightRAG 多模态分析后的后处理结果。
- LightRAG query API 不直接返回完整资产对象；资产要么先变成文本 chunk 进入 LightRAG 检索，要么由产品 adapter 根据 sidecar/reference 映射回产品资产。
- 没有 caption/OCR/VLM summary 时，产品不能声称已经理解图片内容，只能展示图片来源并提示语义证据不足。

## 本轮实现

- `DocumentAsset` 增加 `visual_summary` 响应字段。
- 产品 store 从资产 `raw.visual_summary`、`raw.vlm_summary`、`raw.image_summary` 读取 visual summary，不改数据库 schema。
- 资产检索文本加入 visual summary。
- 资产答案文本加入 visual summary。
- 图片资产即使没有 caption/OCR，只要有 visual summary 或 image path，也能作为可展示资产参与候选。
- 支持中文 `图1/表3` 编号匹配。
- 支持“第一张图/first figure”等顺序问法，按页码顺序匹配，而不是按 asset id。
- 多文档同编号资产按问题中出现的文档名加权，减少 Figure 1 / Table 3 跨文档错配。
- LightRAG 拒答资产问题时，debug 标记：
  - `answer_grounding=asset_grounded_answer`
  - `answer_path=asset_grounded_answer`
  - `asset_query.candidate_count`
- usage 增加 `asset_answer` 事件，记录触发原因和资产 id。

## 验收测试

新增/覆盖测试：

- `test_image_asset_visual_summary_participates_in_asset_answer_and_audit`
- `test_chinese_first_figure_query_uses_page_order_not_asset_id_order`
- `test_same_figure_number_across_documents_prefers_document_named_in_question`
- `test_chinese_figure_and_table_numbers_match_asset_captions`

验证命令：

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_product_api_persistence.py -q
```

结果：`83 passed, 2 subtests passed`

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_web_query_source_verification.py tests/test_web_query_debug.py tests/test_lightrag_client_mapping.py tests/test_rerank_client.py tests/test_single_document_ingestion_api.py tests/test_lightrag_workspace_manager.py -q
```

结果：`102 passed`

```powershell
cd apps\web
npm run build
```

结果：通过。

## 仍需前端真实验证

用真实知识库上传或复用含图片/表格文档后，在前端验证：

- `Figure 1 shows what?`
- `图1说明什么？`
- `第一张图是什么？`
- `这张流程图说明什么？`
- `哪张图展示了来源核验？`
- `Table 3 report what?`
- `表3包含什么？`

通过标准：

- 答案能基于 caption/OCR/table text/visual_summary 回答。
- 如果资产没有语义文本，不能编造图片内容。
- 答案来源能打开图片/表格资产。
- debug/usage 能看出是 LightRAG answer 还是 asset grounded answer。
