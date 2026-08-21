import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WEB_DIR = ROOT / "apps" / "web"
SRC_DIR = WEB_DIR / "src"


class WebProductWorkbenchTest(unittest.TestCase):
    def setUp(self):
        self.html = (WEB_DIR / "index.html").read_text(encoding="utf-8")

    def test_vite_react_scaffold_exists(self):
        self.assertTrue((WEB_DIR / "package.json").exists())
        self.assertTrue((SRC_DIR / "main.tsx").exists())
        self.assertTrue((SRC_DIR / "app" / "App.tsx").exists())
        self.assertIn('id="root"', self.html)
        self.assertNotIn('<script src="./app.js"></script>', self.html)

    def test_product_branding_replaces_poc_console_language(self):
        react_sources = "\n".join(path.read_text(encoding="utf-8") for path in SRC_DIR.rglob("*.tsx"))
        self.assertIn("RAG Fusion 工作台", react_sources)
        self.assertIn("<title>RAG Fusion 工作台</title>", self.html)
        self.assertNotIn("测试控制台", self.html)
        self.assertNotIn("POC 工作台", self.html)

    def test_capabilities_endpoint_is_loaded_with_chinese_status_copy(self):
        capabilities_path = SRC_DIR / "api" / "capabilities.ts"
        self.assertTrue(capabilities_path.exists())
        api_source = capabilities_path.read_text(encoding="utf-8")
        status_source = "\n".join(
            path.read_text(encoding="utf-8")
            for path in (SRC_DIR / "components" / "status").glob("*.tsx")
        )
        self.assertIn("/v1/capabilities", api_source)
        self.assertIn("getCapabilities", api_source)
        self.assertIn("LightRAG", status_source)
        self.assertIn("RAG-Anything", status_source)
        self.assertIn("Product API", status_source)
        self.assertIn("能力接口暂未就绪", status_source)
        self.assertIn("formatCapabilityStatus", status_source)
        self.assertIn('"available": "可用"', status_source)
        self.assertIn('"configured": "已配置"', status_source)
        self.assertIn("Product API is running", status_source)
        self.assertIn("产品 API 正在运行", status_source)
        self.assertIn("LightRAG remains the active indexing and retrieval adapter", status_source)
        self.assertIn("LightRAG 正在负责索引和检索", status_source)
        self.assertIn("RAG-Anything adapter source is available", status_source)
        self.assertIn("RAG-Anything 适配器源码已就绪", status_source)

    def test_api_calls_are_centralized_under_src_api(self):
        app_sources = "\n".join(path.read_text(encoding="utf-8") for path in SRC_DIR.rglob("*.tsx"))
        api_sources = "\n".join(path.read_text(encoding="utf-8") for path in (SRC_DIR / "api").glob("*.ts"))
        self.assertIn("requestJson", api_sources)
        self.assertNotIn("fetch(", app_sources)
        self.assertIn("/v1/capabilities", api_sources)

    def test_query_api_has_explicit_response_type(self):
        query_api = (SRC_DIR / "api" / "query.ts").read_text(encoding="utf-8")
        self.assertIn("export type QueryResponse", query_api)
        self.assertIn("requestJson<QueryResponse>", query_api)
        self.assertIn("debug?: QueryDebug", query_api)

    def test_research_workbench_layout_styles_exist(self):
        layout = (SRC_DIR / "styles" / "layout.css").read_text(encoding="utf-8")
        self.assertIn(".app-shell", layout)
        self.assertIn(".sidebar", layout)
        self.assertIn(".context-panel", layout)
        self.assertIn("grid-template-columns", layout)

    def test_start_web_uses_vite_dev_server(self):
        script = (ROOT / "scripts" / "start-web.ps1").read_text(encoding="utf-8")
        self.assertIn("npm", script)
        self.assertIn("run dev", script)

    def test_start_dev_stack_uses_vite_dev_server(self):
        script = (ROOT / "scripts" / "start-dev-stack.ps1").read_text(encoding="utf-8")
        self.assertIn("npm", script)
        self.assertIn("run dev", script)

    def test_service_scripts_use_stable_product_usage_paths(self):
        for script_name in ("start-dev-stack.ps1", "start-poc-services.ps1"):
            script = (ROOT / "scripts" / script_name).read_text(encoding="utf-8")
            self.assertIn('$ProductDbPath = Join-Path $RuntimeRoot "rag_fusion.sqlite3"', script)
            self.assertIn('$ModelUsageLogPath = Join-Path $RuntimeRoot "model_usage.jsonl"', script)
            self.assertIn("`$env:RAG_FUSION_DB_PATH = '$ProductDbPath'", script)
            self.assertIn("`$env:RAG_FUSION_MODEL_USAGE_LOG = '$ModelUsageLogPath'", script)
            self.assertNotIn('Join-Path $LightRagRuntimeDir "rag_fusion.sqlite3"', script)
            self.assertNotIn('Join-Path $LightRagRuntimeDir "model_usage.jsonl"', script)

    def test_service_scripts_enable_lightrag_sidecar_vlm(self):
        for script_name in ("start-dev-stack.ps1", "start-poc-services.ps1"):
            script = (ROOT / "scripts" / script_name).read_text(encoding="utf-8")
            self.assertIn("`$env:VLM_PROCESS_ENABLE = 'true'", script)
            self.assertIn("`$env:RAG_FUSION_VLM_PROCESS_ENABLE = 'true'", script)

    def test_knowledge_base_page_wires_list_create_and_context_selection(self):
        page = (SRC_DIR / "pages" / "KnowledgeBasesPage.tsx").read_text(encoding="utf-8")
        self.assertIn("listKnowledgeBases(", page)
        self.assertIn("createKnowledgeBase(", page)
        self.assertIn("handleCreateKnowledgeBase", page)
        self.assertIn("onClick={handleCreateKnowledgeBase}", page)
        self.assertIn("setKnowledgeBaseId", page)
        self.assertIn("selectedKnowledgeBaseId", page)

    def test_knowledge_base_page_is_management_backend(self):
        page = (SRC_DIR / "pages" / "KnowledgeBasesPage.tsx").read_text(encoding="utf-8")
        kb_api = (SRC_DIR / "api" / "knowledgeBases.ts").read_text(encoding="utf-8")

        self.assertIn("deleteKnowledgeBase", kb_api)
        self.assertIn("handleDeleteKnowledgeBase", page)
        self.assertIn("indexedDocuments", page)
        self.assertIn("selectedDocument", page)
        self.assertIn("getDocument(", page)
        self.assertIn("getDocumentChunks(", page)
        self.assertIn("knowledge-base-management", page)
        self.assertIn("kb-document-list", page)
        self.assertIn("kb-detail-panel", page)
        self.assertIn("isKnowledgeBaseVisibleDocument", page)
        self.assertIn('status === "indexing"', page)

    def test_knowledge_base_page_loads_only_the_selected_document_page(self):
        page = (SRC_DIR / "pages" / "KnowledgeBasesPage.tsx").read_text(encoding="utf-8")

        self.assertIn("loadAndSetKnowledgeBaseSummary", page)
        self.assertIn("void loadAndSetKnowledgeBaseSummary(nextId, 0)", page)
        self.assertNotIn("void Promise.allSettled(", page)
        self.assertNotIn("Promise.all(\n        records.map(async (item) => [item.id, await loadDocumentsForKnowledgeBase(item.id)] as const)\n      )", page)

    def test_knowledge_base_detail_sample_supports_traceable_chunk_text(self):
        page = (SRC_DIR / "pages" / "KnowledgeBasesPage.tsx").read_text(encoding="utf-8")

        self.assertIn("chunk.content || chunk.text", page)
        self.assertIn("readableSourceText(chunk)", page)
        self.assertIn("chunk.source_type || chunk.source_name", page)

    def test_query_source_dialog_uses_user_evidence_projection(self):
        page = (SRC_DIR / "pages" / "QueryPage.tsx").read_text(encoding="utf-8")

        self.assertIn("source?.evidence", page)
        self.assertIn("答案中的依据", page)
        self.assertIn("来源资料", page)
        self.assertIn("原文上下文", page)
        self.assertNotIn("命中 chunk", page)
        self.assertNotIn("命中块数", page)

    def test_knowledge_base_detail_uses_final_chunk_endpoint_not_parse_preview_payload(self):
        page = (SRC_DIR / "pages" / "KnowledgeBasesPage.tsx").read_text(encoding="utf-8")
        documents_api = (SRC_DIR / "api" / "documents.ts").read_text(encoding="utf-8")

        self.assertIn("getDocumentChunks(selectedKnowledgeBaseId, nextDocumentId", page)
        self.assertIn("最终 chunk", page)
        self.assertIn("/chunks?q=", documents_api)
        self.assertIn('source_type: chunk.source_type || chunk.source_name || "text"', page)
        self.assertNotIn("getTraceableChunks", page)
        self.assertNotIn("parse-preview", page)
        self.assertNotIn("traceable_chunks", page)

    def test_knowledge_base_detail_opens_chunk_compare_modal(self):
        page = (SRC_DIR / "pages" / "KnowledgeBasesPage.tsx").read_text(encoding="utf-8")
        layout = (SRC_DIR / "styles" / "layout.css").read_text(encoding="utf-8")

        for token in (
            "getSourceBlocks(",
            "documentSourceBlocks",
            "selectedChunkId",
            "selectedChunk",
            "selectedOriginalId",
            "hoveredOriginalId",
            "hoveredChunkId",
            "linkedChunkIds",
            "chunkCompareOpen",
            "handleOpenChunkCompare",
            "handleSelectChunk",
            "chunk-compare-button",
            "chunk-compare-dialog",
            "<SourcePreviewPanel",
            "<TraceableChunkPanel",
        ):
            self.assertIn(token, page)

        self.assertIn(".kb-chunk-overview", layout)
        self.assertIn(".chunk-compare-dialog", layout)
        self.assertIn(".chunk-compare-body", layout)
        self.assertNotIn("<section className=\"kb-chunk-detail\">", page)
        self.assertNotIn("kb-original-contrast", page)
        self.assertNotIn("chunk 抽样", page)
        self.assertNotIn("slice(0, 6)", page)

    def test_query_page_is_product_answer_workbench(self):
        page = (SRC_DIR / "pages" / "QueryPage.tsx").read_text(encoding="utf-8")
        citations = (SRC_DIR / "components" / "query" / "CitationPanel.tsx").read_text(encoding="utf-8")

        self.assertIn("query-workbench", page)
        self.assertIn("query-control-panel", page)
        self.assertIn("query-answer-panel", page)
        self.assertIn("CitationPanel", page)
        self.assertIn('value="mix"', page)
        self.assertIn('value="hybrid"', page)
        self.assertIn('value="vector"', page)
        self.assertIn('value="graph"', page)
        self.assertIn('value="multimodal"', page)
        self.assertNotIn('value="naive"', page)
        self.assertNotIn('value="local"', page)
        self.assertNotIn('value="global"', page)
        self.assertNotIn('value="bypass"', page)
        self.assertIn("selectedEvidenceId", citations)
        self.assertIn("SourceVerificationDialog", page)
        self.assertIn("source-verification-dialog", page)
        self.assertIn("getCitationSource", page)
        self.assertNotIn("source-detail-panel", citations)

    def test_system_settings_does_not_duplicate_capability_panel(self):
        settings = (SRC_DIR / "pages" / "SettingsPage.tsx").read_text(encoding="utf-8")
        context = (SRC_DIR / "components" / "status" / "ContextPanel.tsx").read_text(encoding="utf-8")
        status = (SRC_DIR / "components" / "status" / "CapabilityStatusPanel.tsx").read_text(encoding="utf-8")
        self.assertIn("CapabilityStatusPanel", context)
        self.assertIn("getCapabilities()", status)
        self.assertNotIn("<CapabilityStatusPanel />", settings)

    def test_system_settings_shows_persisted_usage_events(self):
        settings = (SRC_DIR / "pages" / "SettingsPage.tsx").read_text(encoding="utf-8")
        usage_api = (SRC_DIR / "api" / "usage.ts").read_text(encoding="utf-8")

        for token in (
            "getOperationEvents",
            "getOperationEventTrends",
            "operationEventsExportUrl",
            "操作事件",
            "相关性 ID",
            "服务商",
            "归因方式",
            "token",
            "知识库",
            "状态",
        ):
            self.assertIn(token, settings)
        self.assertIn("/v1/operation-events", usage_api)


if __name__ == "__main__":
    unittest.main()
