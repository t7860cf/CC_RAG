import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT / "apps" / "web" / "src"


class WebQueryDebugTest(unittest.TestCase):
    def setUp(self):
        self.detail = (SRC_DIR / "components" / "documents" / "DocumentDetailPanel.tsx").read_text(encoding="utf-8")
        self.chunks = (SRC_DIR / "components" / "documents" / "ChunkPreviewList.tsx").read_text(encoding="utf-8")
        self.debug = (SRC_DIR / "components" / "query" / "QueryDebugPanel.tsx").read_text(encoding="utf-8")
        self.query_page = (SRC_DIR / "pages" / "QueryPage.tsx").read_text(encoding="utf-8")
        self.query_api = (SRC_DIR / "api" / "query.ts").read_text(encoding="utf-8")
        self.citations = (SRC_DIR / "components" / "query" / "CitationPanel.tsx").read_text(encoding="utf-8")

    def test_document_detail_renders_chunk_quality_summary(self):
        self.assertIn("chunk_quality", self.detail)
        for field in (
            "total_chunks",
            "average_chars",
            "min_chars",
            "max_chars",
            "short_chunks",
            "long_chunks",
            "possible_garbled_chunks",
            "possible_noise_chunks",
            "warnings",
        ):
            self.assertIn(field, self.detail)

    def test_chunk_list_renders_quality_flags(self):
        self.assertIn("quality_flags", self.chunks)
        self.assertIn("qualityFlag", self.chunks)

    def test_query_debug_panel_keeps_legacy_component_but_query_page_omits_it(self):
        self.assertIn("QueryDebugPanel", self.debug)
        self.assertNotIn("result.debug", self.query_page)
        self.assertNotIn("<QueryDebugPanel", self.query_page)
        for field in (
            "question",
            "mode",
            "top_k",
            "answer_present",
            "citation_count",
            "citations_with_snippet",
            "raw_summary",
        ):
            self.assertIn(field, self.debug)

    def test_query_page_wires_product_query_form_result_and_citations(self):
        for token in (
            "const [question",
            "const [answerSections",
            "const [evidencePack",
            "const [selectedEvidenceId",
            "const [knowledgeBases",
            "const [selectedKnowledgeBaseId",
            "listKnowledgeBases",
            "handleSelectKnowledgeBase",
            "setKnowledgeBaseId",
            "handleRunQuery",
            "onClick={handleRunQuery}",
            "runQuery(selectedKnowledgeBaseId",
            "setAnswerSections",
            "setEvidencePack",
            "value={question}",
            "value={selectedKnowledgeBaseId}",
            "<select",
        ):
            self.assertIn(token, self.query_page)
        self.assertNotIn("const [debug", self.query_page)
        self.assertNotIn("setDebug", self.query_page)

    def test_query_page_uses_fixed_product_retrieval_options_without_controls(self):
        for token in (
            'mode: "mix"',
            "top_k: 5",
            "chunk_top_k: 20",
            "enable_rerank: true",
            "include_references: true",
            "include_chunk_content: true",
            "max_entity_tokens: 6000",
            "max_relation_tokens: 8000",
            "max_total_tokens: 30000",
            "runQuery(selectedKnowledgeBaseId, question, DEFAULT_QUERY_OPTIONS)",
        ):
            self.assertIn(token, self.query_page)

        for label in (
            "检索策略",
            "检索模式",
            "召回与证据",
            "证据数量",
            "候选片段数",
            "精排证据",
            "返回来源",
            "上下文预算",
            "总上下文 token",
            "实体 token",
            "关系 token",
        ):
            self.assertNotIn(label, self.query_page)

        for state in (
            "const [queryMode",
            "const [topK",
            "const [chunkTopK",
            "const [enableRerank",
            "const [includeReferences",
            "const [maxEntityTokens",
            "const [maxRelationTokens",
            "const [maxTotalTokens",
            "buildQueryOptions",
        ):
            self.assertNotIn(state, self.query_page)

    def test_query_response_accepts_structured_answer_and_evidence_pack(self):
        for token in (
            "export type AnswerSection",
            "export type EvidenceItem",
            "answer_sections?: AnswerSection[]",
            "evidence_pack?: EvidenceItem[]",
            "query_debug?: QueryDebug",
        ):
            self.assertIn(token, self.query_api)

    def test_query_api_accepts_single_options_object_with_all_supported_fields(self):
        for token in (
            "export type QueryOptions",
            "mode: string",
            "top_k: number",
            "chunk_top_k: number",
            "enable_rerank: boolean",
            "include_references: boolean",
            "include_chunk_content: boolean",
            "max_entity_tokens: number",
            "max_relation_tokens: number",
            "max_total_tokens: number",
            "JSON.stringify({ question, ...options })",
        ):
            self.assertIn(token, self.query_api)
        self.assertNotIn("runQuery(knowledgeBaseId: string, question: string, mode: string, topK = 5)", self.query_api)

    def test_query_page_renders_inline_evidence_links_without_debug_panel(self):
        for token in (
            "normalizeAnswerSections",
            "normalizeEvidencePack",
            "renderAnswerSection",
            "formatEvidenceId",
            "displayEvidenceId",
            "displayEvidenceLabel",
            "renderEvidenceReferences",
            "renderAnswerTextWithEvidenceLinks",
            "answer-reference-button",
            "no-evidence-label",
            "未返回证据绑定",
            "handleSelectEvidence",
            "selectedEvidenceId",
            "CitationPanel",
            "evidenceItems={evidencePack}",
            "selectedEvidenceId={selectedEvidenceId}",
            "onSelectEvidence={handleSelectEvidence}",
        ):
            self.assertIn(token, self.query_page)

    def test_citation_panel_renders_final_evidence_pack_with_selected_state(self):
        for token in (
            "evidenceItems",
            "selectedEvidenceId",
            "onSelectEvidence",
            "displayEvidenceId",
            "evidence-card",
            "citation-number",
            "aria-pressed={selected}",
            "citation-panel",
            "[${nextEvidenceId}]",
        ):
            self.assertIn(token, self.citations)

    def test_query_page_opens_product_source_verification_dialog(self):
        for token in (
            "sourceCitationId",
            "getCitationSource(selectedKnowledgeBaseId, citationId)",
            "SourceVerificationDialog",
            "source-verification-dialog",
            "来源核验",
            "答案中的依据",
            "来源资料",
            "原文上下文",
            "相关段落",
            "evidence?.text_passages",
            "source?.assets?.length",
            "is-highlighted",
        ):
            self.assertIn(token, self.query_page)
        self.assertNotIn("getCitationSource(selectedKnowledgeBaseId, nextEvidenceId)", self.query_page)
        self.assertNotIn("source-detail-panel", self.citations)

    def test_query_page_uses_backend_evidence_labels_without_fabricating_ids(self):
        self.assertNotIn("return `E${index + 1}`", self.query_page)
        self.assertIn("[{displayEvidenceLabel(reference, evidencePack)}]", self.query_page)
        self.assertIn("[${nextEvidenceId}]", self.citations)
        self.assertNotIn("[{evidenceNumber", self.query_page)
        self.assertNotIn("[{evidenceNumber", self.citations)
        self.assertNotIn("citation_ids ||", self.query_page)
        for local_fallback in (
            "evidence.number",
            "String(index + 1)",
            "number: index + 1",
            "displayEvidenceId(evidence, index)",
        ):
            self.assertNotIn(local_fallback, self.query_page)
            self.assertNotIn(local_fallback, self.citations)
        self.assertIn("evidence.evidence_id", self.query_page)
        self.assertIn("evidence.reference_id", self.query_page)
        self.assertIn("evidence.evidence_id", self.citations)

    def test_query_page_expands_legacy_reference_marker_to_all_backend_evidence_ids(self):
        for token in (
            "function matchingEvidenceIds",
            "renderEvidenceButtons",
            "matchingEvidenceIds(reference, evidencePack)",
            "matchesEvidenceReference(evidence, reference)",
            "displayEvidenceId(evidence)",
        ):
            self.assertIn(token, self.query_page)
        self.assertNotIn(
            "return formatEvidenceId(evidence.evidence_id) || formatEvidenceId(evidence.reference_id);",
            self.query_page,
        )
        self.assertNotIn("renderEvidenceButton(evidenceId,", self.query_page)

    def test_query_page_copy_is_readable_chinese(self):
        for token in (
            "检索工作台",
            "检索问答",
            "选择知识库",
            "请输入检索问题",
            "开始检索",
            "等待提问",
            "提交问题后，这里展示带证据编号的答案。",
        ):
            self.assertIn(token, self.query_page)

        for mojibake in ("濡偓", "閻儴鐦?", "鐠囩柉绶?", "瀵偓婵?", "缁涙梹", "\ufffd"):
            self.assertNotIn(mojibake, self.query_page)

    def test_debug_page_loads_recent_queries_tasks_pipeline_and_actions(self):
        debug_page = (SRC_DIR / "pages" / "DebugPage.tsx").read_text(encoding="utf-8")
        for token in (
            "listQueries(",
            "listTasks(",
            "getPipelineStatus(",
            "recoverTasks(",
            "handleRefreshDebug",
            "onClick={handleRefreshDebug}",
            "handleRecoverTasks",
            "onClick={handleRecoverTasks}",
            "setQueries",
            "setTasks",
            "setPipelineStatus",
            "setDebug",
        ):
            self.assertIn(token, debug_page)

    def test_debug_task_list_uses_readable_status_badges(self):
        debug_page = (SRC_DIR / "pages" / "DebugPage.tsx").read_text(encoding="utf-8")
        layout = (SRC_DIR / "styles" / "layout.css").read_text(encoding="utf-8")

        self.assertIn("formatStatusLabel", debug_page)
        self.assertIn("status-badge", layout)


if __name__ == "__main__":
    unittest.main()
