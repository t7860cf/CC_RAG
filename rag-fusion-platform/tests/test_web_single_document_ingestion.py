import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT / "apps" / "web" / "src"


class WebSingleDocumentIngestionTest(unittest.TestCase):
    def setUp(self):
        self.routes = (SRC_DIR / "app" / "routes.ts").read_text(encoding="utf-8")
        self.app = (SRC_DIR / "app" / "App.tsx").read_text(encoding="utf-8")
        self.shell = (SRC_DIR / "components" / "layout" / "AppShell.tsx").read_text(encoding="utf-8")
        self.page_path = SRC_DIR / "pages" / "DocumentIngestionWizardPage.tsx"
        self.api_path = SRC_DIR / "api" / "ingestion.ts"
        self.layout_path = SRC_DIR / "styles" / "layout.css"
        self.status_path = SRC_DIR / "components" / "ingestion" / "IngestionTaskStatus.tsx"
        self.source_path = SRC_DIR / "components" / "ingestion" / "SourcePreviewPanel.tsx"
        self.chunk_path = SRC_DIR / "components" / "ingestion" / "TraceableChunkPanel.tsx"
        self.profile_path = SRC_DIR / "components" / "ingestion" / "FileProfilePanel.tsx"
        self.asset_path = SRC_DIR / "components" / "ingestion" / "StructuredAssetPanel.tsx"

    def test_routes_include_document_ingestion_page(self):
        self.assertIn("document-ingestion", self.routes)
        self.assertIn("文档入库", self.routes)
        self.assertIn("DocumentIngestionWizardPage", self.app)
        self.assertIn("<DocumentIngestionWizardPage />", self.app)

    def test_ingestion_api_only_uses_product_api_and_exposes_original_view_contract(self):
        api = self.api_path.read_text(encoding="utf-8")

        for token in (
            "uploadForIngestion",
            "generateProfile",
            "parsePreview",
            "confirmIndex",
            "getSourceBlocks",
            "getTraceableChunks",
            "original_view",
            "OriginalViewMapping",
            "mappings",
            "item_id",
            "display",
            "type?: string",
            "content_list",
            "duplicate",
            "duplicate_context",
            "available_actions",
            "user_stage",
            "user_message",
            "features",
            "estimated_parse_seconds_range",
            "estimated_index_seconds_range",
            "estimate_basis",
            "existing_version",
            "/ingestion/uploads",
            "/profile/generate",
            "/parse-preview",
            "/confirm-index",
            "/source-blocks",
            "/chunks",
            "requestJson",
        ):
            self.assertIn(token, api)

        self.assertNotIn("lightrag", api.lower())
        self.assertNotIn("rag-anything", api.lower())
        self.assertNotIn("available_actions?: string[]", api)
        self.assertIn("available_actions?: Array<{ id?: string; label?: string }>", api)

    def test_frontend_copy_is_utf8_chinese_without_replacement_characters(self):
        files = [
            self.page_path,
            self.status_path,
            self.profile_path,
            self.source_path,
            self.chunk_path,
            self.asset_path,
            SRC_DIR / "app" / "routes.ts",
        ]
        for path in files:
            content = path.read_text(encoding="utf-8")
            self.assertNotIn("\ufffd", content, f"{path} contains unicode replacement character")

        combined = "\n".join(path.read_text(encoding="utf-8") for path in files)
        for token in (
            "文档入库",
            "上传文件",
            "生成上传前检测",
            "生成文件画像",
            "上传前检测与上游画像",
            "解析预览",
            "确认入库",
            "解析文本视图",
            "内容以解析器输出为准",
            "右栏",
            "解析候选块预览",
            "等待解析",
            "来源位置",
            "来源文档第",
            "第",
            "页",
            "是",
            "否",
        ):
            self.assertIn(token, combined)

    def test_workbench_uses_three_equal_height_internal_scroll_columns(self):
        page = self.page_path.read_text(encoding="utf-8")
        layout = self.layout_path.read_text(encoding="utf-8")

        for token in (
            "ingestion-workbench",
            "ingestion-control-column",
            "ingestion-document-column",
            "ingestion-chunk-column",
            "<SourcePreviewPanel",
            "<TraceableChunkPanel",
        ):
            self.assertIn(token, page)

        self.assertIn("height: calc(100vh -", layout)
        self.assertIn("overflow: hidden", layout)
        self.assertIn("overflow-y: auto", layout)
        self.assertIn("grid-template-columns: minmax(260px, 0.85fr) minmax(420px, 1.65fr) minmax(300px, 1fr)", layout)
        ingestion_layout = layout.split(".ingestion-workbench", 1)[1].split(".sidecar-poc-workbench", 1)[0]
        self.assertNotIn("position: sticky", ingestion_layout)

    def test_ingestion_page_selects_knowledge_base_locally(self):
        page = self.page_path.read_text(encoding="utf-8")

        for token in (
            "listKnowledgeBases",
            "selectedKnowledgeBaseId",
            "handleSelectKnowledgeBase",
            "setKnowledgeBaseId",
            "uploadForIngestion(selectedKnowledgeBaseId",
            "parsePreview(selectedKnowledgeBaseId",
            "getSourceBlocks(selectedKnowledgeBaseId",
            "getTraceableChunks(selectedKnowledgeBaseId",
            "confirmIndex(selectedKnowledgeBaseId",
            "<select",
        ):
            self.assertIn(token, page)

    def test_ingestion_page_does_not_restore_previous_parse_preview_on_refresh(self):
        page = self.page_path.read_text(encoding="utf-8")

        for forbidden in (
            "listDocuments(selectedKnowledgeBaseId)",
            "RESTORABLE_DOCUMENT_STATUSES",
            "restorePreviewDocument",
            "getDocumentAsset(selectedKnowledgeBaseId",
            "sourceBlocksToOriginalView(sourceBlocks, nextAssets)",
            "setStatusMessage(\"已恢复最近一次解析预览",
        ):
            self.assertNotIn(forbidden, page)

    def test_left_column_shows_upload_precheck_then_traceable_upstream_profile(self):
        api = self.api_path.read_text(encoding="utf-8")
        page = self.page_path.read_text(encoding="utf-8")
        profile_panel = self.profile_path.read_text(encoding="utf-8")

        for token in (
            "features",
            "estimated_parse_seconds_range",
            "estimated_index_seconds_range",
            "estimate_basis",
            "profile_source",
            "content_type_counts",
            "field_sources",
        ):
            self.assertIn(token, api)

        self.assertIn("上传前检测与上游画像", page)
        self.assertIn("上传文件、生成文件画像、解析预览、确认入库", page)
        self.assertIn("生成画像会调用上游解析并缓存同一份解析预览事实源，解析预览只是展示缓存", page)
        self.assertNotIn("推荐方案", page)
        self.assertIn("<FileProfilePanel", page)
        self.assertIn("showUpstreamProfile={hasGeneratedProfile && !isDuplicatePending}", page)
        self.assertIn("上游画像字段", profile_panel)
        self.assertIn("入库前检查", profile_panel)
        self.assertIn("upstreamFields", profile_panel)
        self.assertIn("precheckFields", profile_panel)
        self.assertIn("showUpstreamProfile", profile_panel)
        self.assertIn("profile_source", profile_panel)
        self.assertIn("content_type_counts", profile_panel)
        self.assertIn("source_confidence", profile_panel)
        self.assertIn("来源：", profile_panel)
        self.assertIn("可信度：", profile_panel)
        self.assertNotIn("buildConclusion", profile_panel)
        self.assertNotIn("recommendationReasons", profile_panel)
        self.assertNotIn("riskFlags", profile_panel)
        self.assertNotIn("上传前检测建议", profile_panel)
        self.assertNotIn("检测依据", profile_panel)
        self.assertNotIn("建议依据", profile_panel)
        self.assertNotIn("风险提示", profile_panel)
        self.assertNotIn("estimated_parse_seconds_range", profile_panel)
        self.assertNotIn("estimated_index_seconds_range", profile_panel)
        self.assertNotIn("estimate_basis", profile_panel)
        self.assertNotIn("耗时展示", profile_panel)
        self.assertNotIn("真实耗时", profile_panel)
        self.assertNotIn("JSON.stringify({ profile, recommendation }", profile_panel)
        self.assertNotIn("<h2>选择解析方式</h2>", page)
        self.assertNotIn("本次解析参数", profile_panel)
        self.assertNotIn("hasParseParameters", profile_panel)
        self.assertNotIn("recommendation?.source?.parser", profile_panel)
        self.assertNotIn("blockid", profile_panel.lower())
        self.assertNotIn("block_id", profile_panel.lower())
        self.assertNotIn("bbox", profile_panel.lower())
        self.assertNotIn("self_ref", profile_panel.lower())

    def test_duplicate_upload_shows_existing_version_and_three_clear_actions(self):
        page = self.page_path.read_text(encoding="utf-8")
        api = self.api_path.read_text(encoding="utf-8")

        for token in (
            "DuplicateContext",
            "duplicate_context",
            "available_actions",
            "user_stage",
            "has_parse_result",
            "is_indexed",
            "traceable_chunk_count",
            "source_block_count",
        ):
            self.assertIn(token, api)

        for token in (
            "response.duplicate_context",
            "has_parse_result",
            "is_indexed",
            "document.id",
            "existing_version",
            "existing_document",
        ):
            self.assertIn(token, page)

        for token in (
            "该文件已存在",
            "已有版本状态",
            "是否已检测",
            "是否已解析",
            "是否已入库",
            "使用已有版本",
            "重新解析当前版本",
            "取消/更换文件",
            "handleUseExistingVersion",
            "handleReparseExistingVersion",
            "handleCancelDuplicate",
        ):
            self.assertIn(token, page)

        self.assertNotIn("覆盖旧版本重新解析", page)
        self.assertNotIn("duplicate_reason", page)

    def test_single_primary_action_switches_from_parse_preview_to_confirm_index(self):
        page = self.page_path.read_text(encoding="utf-8")
        api = self.api_path.read_text(encoding="utf-8")

        self.assertIn("generateProfile", api)
        self.assertIn("generateProfile(selectedKnowledgeBaseId", page)
        self.assertIn("handleGenerateProfile", page)
        self.assertIn("handlePrimaryAction", page)
        self.assertIn("handleGenerateProfile()", page)
        self.assertIn("handleParsePreview()", page)
        self.assertIn("handleConfirmIndex()", page)
        self.assertIn("isProfiling", page)
        self.assertIn("hasGeneratedProfile", page)
        self.assertIn("isIndexingSubmitted", page)
        self.assertIn("系统正在后台索引", page)
        self.assertIn("生成文件画像", page)
        self.assertIn("上传文件", page)
        self.assertIn("入库处理中", page)
        self.assertIn("解析预览", page)
        self.assertIn("确认入库", page)
        self.assertIn("parsePreview(", page)
        self.assertNotIn("生成上传前检测", page)
        self.assertNotIn("上传前检测已完成，请检查上游参数", page)
        self.assertNotIn("解析文件", page)
        self.assertNotIn("预览结果", page)

    def test_confirm_index_rebuild_required_primes_replace_retry(self):
        page = self.page_path.read_text(encoding="utf-8")
        client = (SRC_DIR / "api" / "client.ts").read_text(encoding="utf-8")
        confirm_start = page.find("async function handleConfirmIndex()")
        confirm_end = page.find("async function refreshIndexStatusAfterConfirm")
        confirm_handler = page[confirm_start:confirm_end]

        self.assertIn("payload", client)
        self.assertIn("error instanceof ApiError", confirm_handler)
        self.assertIn("error.status === 409", confirm_handler)
        self.assertIn("rebuild_required", confirm_handler)
        self.assertIn("setReplaceExisting(true)", confirm_handler)
        self.assertIn("再次点击确认入库", confirm_handler)

    def test_original_view_drives_middle_column_without_technical_ids(self):
        api = self.api_path.read_text(encoding="utf-8")
        page = self.page_path.read_text(encoding="utf-8")
        source_panel = self.source_path.read_text(encoding="utf-8")
        layout = self.layout_path.read_text(encoding="utf-8")

        self.assertIn("OriginalViewBlock", api)
        self.assertIn("normalizeOriginalView", page)
        self.assertIn("originalView", page)
        self.assertIn("original_view", page)
        self.assertIn("original_view.mappings", page)
        self.assertIn("source_view_kind", api)
        self.assertIn("source_view_label", api)
        self.assertIn("source_view_note", api)
        self.assertIn("source_document_url", api)
        self.assertIn("sourceDocumentUrl", page)
        self.assertIn("sourceViewLabel", page)
        self.assertIn("sourceViewNote", page)
        self.assertIn("mergeOriginalViewMappings", page)
        self.assertIn("mapping.item_id", page)
        self.assertIn("source_block_ids: mapping.source_block_ids", page)
        self.assertIn("chunk_ids: mapping.chunk_ids", page)
        self.assertIn('type === "table"', page)
        self.assertIn('type === "image_placeholder"', page)
        self.assertIn("display || block.text", page)
        self.assertIn("content_list", page)
        self.assertIn("解析文本视图", source_panel)
        self.assertIn("sourceDocumentUrl", source_panel)
        self.assertIn("original-document-flow", source_panel)
        self.assertIn("continuous-original-flow", source_panel)
        self.assertIn("original-flow-segment", source_panel)
        self.assertIn("onKeyDown", source_panel)
        self.assertIn(".continuous-original-flow", layout)
        self.assertIn(".original-flow-segment", layout)
        self.assertIn("个解析段", source_panel)
        self.assertIn("来源文档第", source_panel)
        self.assertIn("表格占位", source_panel)
        self.assertIn("图片占位", source_panel)
        self.assertNotIn("source_block_ids", source_panel)
        self.assertNotIn("chunk_ids", source_panel)
        self.assertNotIn("sourceChunkIds", source_panel)
        self.assertNotIn("chunk:", source_panel)
        self.assertNotIn("Block {", source_panel)
        self.assertNotIn("<footer>", source_panel)

    def test_chunk_panel_shows_user_facing_chunk_acceptance_metadata_only(self):
        chunk_panel = self.chunk_path.read_text(encoding="utf-8")

        for token in (
            "右栏",
            "解析候选块预览",
            "上游解析候选块",
            "正式入库后的最终 chunk 由 LightRAG 索引完成后生成",
            "来源位置",
            "页码",
            "来源映射缺失",
            "chunk-list",
        ):
            self.assertIn(token, chunk_panel)

        self.assertNotIn("将提交给 LightRAG 入库的语义 chunk", chunk_panel)
        self.assertIn("source_block_ids", chunk_panel)
        self.assertIn("readableSourceText", chunk_panel)
        self.assertIn("readableSourceText(chunk.text)", chunk_panel)
        self.assertNotIn("source_block_ids:", chunk_panel)
        self.assertNotIn("Chunk {chunk.chunk_index", chunk_panel)

    def test_original_preview_does_not_render_raw_html_table_markup_as_text(self):
        source_panel = self.source_path.read_text(encoding="utf-8")

        self.assertIn("readableText", source_panel)
        self.assertIn("replace(/<[^>]+>/g", source_panel)

    def test_right_column_keeps_chunks_interactive_above_asset_panel(self):
        layout = self.layout_path.read_text(encoding="utf-8")

        self.assertIn(".ingestion-chunk-column {", layout)
        self.assertIn("grid-template-rows: minmax(0, 1fr) auto", layout)
        self.assertIn("overflow: hidden", layout)
        self.assertIn(".traceable-chunk-panel,\n.structured-asset-panel", layout)
        self.assertIn("display: flex", layout)
        self.assertIn("flex-direction: column", layout)
        self.assertIn(".chunk-list,\n.asset-list", layout)
        self.assertIn("overflow-y: auto", layout)
        self.assertIn("position: relative", layout)
        self.assertIn("z-index: 1", layout)
        self.assertNotIn("position: absolute", layout)

    def test_bidirectional_hover_click_scroll_contract_is_preserved(self):
        page = self.page_path.read_text(encoding="utf-8")
        source_panel = self.source_path.read_text(encoding="utf-8")
        chunk_panel = self.chunk_path.read_text(encoding="utf-8")

        for token in (
            "selectedOriginalId",
            "selectedChunkId",
            "hoveredOriginalId",
            "hoveredChunkId",
            "setHoveredOriginalId",
            "setHoveredChunkId",
            "hoveredChunkOriginalIds",
            "linkedChunkIds",
        ):
            self.assertIn(token, page)

        for content in (source_panel, chunk_panel):
            self.assertIn("useEffect", content)
            self.assertIn("scrollIntoView({ block: \"center\" })", content)
            self.assertIn("onMouseEnter", content)
            self.assertIn("onMouseLeave", content)
            self.assertIn("is-hovered", content)
            self.assertIn("is-selected", content)

    def test_ingestion_page_removes_debug_task_status_block(self):
        api = self.api_path.read_text(encoding="utf-8")
        status = self.status_path.read_text(encoding="utf-8")
        page = self.page_path.read_text(encoding="utf-8")

        self.assertIn("user_stage?: string | null", api)
        self.assertIn("user_message?: string | null", api)

        for token in (
            "等待上传",
            "已生成上传前检测",
            "发现重复文件",
            "等待解析预览",
            "解析预览中",
            "解析预览完成",
            "入库处理中",
            "已提交入库",
            "处理失败",
            "userStageLabels",
            "task.user_stage",
            "task.user_message",
        ):
            self.assertIn(token, status)

        self.assertIn("formatUserError", page)
        self.assertNotIn("中文错误提示", page)
        self.assertLess(status.find("task.user_stage"), status.find("task.stage"))
        self.assertNotIn("当前阶段", status)
        self.assertNotIn("task.stage ||", status)
        self.assertNotIn("0.0 秒", status)
        self.assertIn("刚开始", status)
        self.assertNotIn("IngestionTaskStatus", page)
        self.assertNotIn("status-section", page)
        self.assertNotIn("<h2>任务状态</h2>", page)
        self.assertNotIn("Bad Request", page)

    def test_parse_preview_failed_task_stops_empty_preview_and_surfaces_error(self):
        page = self.page_path.read_text(encoding="utf-8")
        parse_start = page.find("async function handleParsePreview()")
        parse_end = page.find("async function handleConfirmIndex()")
        parse_handler = page[parse_start:parse_end]

        self.assertIn("isParseFailedResponse", page)
        self.assertIn("parsePreviewTaskError", page)
        self.assertLess(parse_handler.find("isParseFailedResponse(response)"), parse_handler.find("Promise.all(["))
        self.assertIn("setErrorMessage(parsePreviewTaskError(response.task)", parse_handler)
        self.assertIn("task?.error", page)

    def test_profile_panel_hides_developer_fields_from_main_view(self):
        profile_panel = self.profile_path.read_text(encoding="utf-8")

        for token in (
            "上游画像字段",
            "入库前检查",
            "showUpstreamProfile",
            "hasUpstreamProfile",
            "profile_source",
            "content_type_counts",
            "page_count",
            "table_density",
            "equation_likely",
            "来源：",
            "可信度：",
        ):
            self.assertIn(token, profile_panel)

        for product_layer_copy in (
            "上传前检测建议",
            "建议依据",
            "检测依据",
            "风险提示",
            "推荐理由",
            "画像结论",
            "recommendationReasons",
            "riskFlags",
            "buildConclusion",
            "estimate_basis",
            "耗时展示",
            "真实耗时",
            "本次解析参数",
            "hasParseParameters",
        ):
            self.assertNotIn(product_layer_copy, profile_panel)

        self.assertIn("file_size_bytes", profile_panel)
        self.assertNotIn("feature.evidence", profile_panel)
        self.assertNotIn("feature.confidence", profile_panel)
        self.assertNotIn("特征证据", profile_panel)

    def test_structured_assets_are_collapsed_summary_by_default(self):
        asset_panel = self.asset_path.read_text(encoding="utf-8")

        for token in (
            "<details",
            "解析附件",
            "表格",
            "图片",
            "默认折叠",
            "查看解析附件",
        ):
            self.assertIn(token, asset_panel)

        self.assertNotIn("<table", asset_panel)
        self.assertNotIn("<tr", asset_panel)

    def test_original_preview_renders_continuous_document_flow(self):
        source_panel = self.source_path.read_text(encoding="utf-8")

        self.assertIn("continuous-original-flow", source_panel)
        self.assertIn("original-page-break", source_panel)
        self.assertIn("pageLabel(block.page_idx)", source_panel)
        self.assertNotIn("originalTypeLabels", source_panel)
        self.assertNotIn("第 {(block.page_idx ?? 0) + 1} 页 /", source_panel)

    def test_context_panel_only_renders_on_overview_route(self):
        layout = self.layout_path.read_text(encoding="utf-8")

        self.assertIn('className={`app-shell route-${activeRoute}`}', self.shell)
        self.assertIn('activeRoute === "overview"', self.shell)
        self.assertIn("{activeRoute === \"overview\" ? <ContextPanel /> : null}", self.shell)
        self.assertIn(".app-shell.route-overview", layout)
        self.assertIn("grid-template-columns: 240px minmax(0, 1fr)", layout)
        self.assertIn("grid-template-columns: 240px minmax(0, 1fr) 300px", layout)
        self.assertNotIn(".route-document-ingestion .context-panel", layout)


if __name__ == "__main__":
    unittest.main()
