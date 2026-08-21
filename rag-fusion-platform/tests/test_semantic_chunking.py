import sys
import unittest
from pathlib import Path


API_DIR = Path(__file__).resolve().parents[1] / "apps" / "api"
sys.path.insert(0, str(API_DIR))

from rag_fusion_api.ingestion import normalize_content_list


class SemanticChunkingTest(unittest.TestCase):
    def test_resume_experience_blocks_merge_into_complete_traceable_chunks(self):
        content_list = [
            {"type": "text", "text": "张三", "page_idx": 0},
            {"type": "text", "text": "2021.02-2025.06", "page_idx": 0},
            {"type": "text", "text": "北信源系统集成有限公司（南京）", "page_idx": 0},
            {"type": "text", "text": "项目经理 | 网络/信息安全", "page_idx": 0},
            {"type": "text", "text": "工作内容：负责需求调研、项目计划、交付验收。", "page_idx": 0},
            {"type": "text", "text": "2015.09-2021.01", "page_idx": 0},
            {"type": "text", "text": "南京药育信息技术有限公司", "page_idx": 0},
            {"type": "text", "text": "研发工程师/项目经理 | 互联网", "page_idx": 0},
            {"type": "text", "text": "工作内容：负责 Java 技术方案、开发测试和上线支持。", "page_idx": 0},
        ]

        source_blocks, _assets, chunks = normalize_content_list(content_list)

        experience_chunks = [chunk for chunk in chunks if "工作内容" in chunk["text"]]
        self.assertEqual(len(experience_chunks), 2)
        self.assertIn("2021.02-2025.06", experience_chunks[0]["text"])
        self.assertIn("北信源系统集成有限公司", experience_chunks[0]["text"])
        self.assertIn("负责需求调研", experience_chunks[0]["text"])
        self.assertGreater(len(experience_chunks[0]["source_block_ids"]), 1)
        self.assertTrue(set(experience_chunks[0]["source_block_ids"]).issubset({block["id"] for block in source_blocks}))

    def test_table_blocks_remain_independent_structured_chunks(self):
        content_list = [
            {"type": "text", "text": "研究结果", "page_idx": 1},
            {"type": "table", "table_body": "<table><tr><td>A</td><td>B</td></tr></table>", "page_idx": 1},
            {"type": "text", "text": "表格说明文字", "page_idx": 1},
        ]

        _source_blocks, assets, chunks = normalize_content_list(content_list)

        table_chunks = [chunk for chunk in chunks if chunk["source_type"] == "table"]
        self.assertEqual(len(table_chunks), 1)
        self.assertEqual(table_chunks[0]["asset_ids"], ["asset-table-1"])
        self.assertEqual(assets[0]["asset_type"], "table")

    def test_project_titles_start_new_chunks_and_keep_work_items_attached(self):
        content_list = [
            {"type": "text", "text": "重点项目", "page_idx": 0},
            {"type": "text", "text": "2026.03-至今", "page_idx": 0},
            {"type": "text", "text": "AI 应用项目经验", "page_idx": 0},
            {"type": "text", "text": "RAG驱动的多模态知识库与汇报生产系统｜RAG知识库 / 多模态文档解析", "page_idx": 0},
            {"type": "text", "text": "职位：AI应用项目负责人", "page_idx": 0},
            {"type": "text", "text": "工作内容：", "page_idx": 0},
            {"type": "text", "text": "负责需求定义、PoC 验证、MVP 迭代与验收标准设计。", "page_idx": 0},
            {"type": "text", "text": "设计四层可复用架构，集成 OCR 与 VLM 处理多格式文档。", "page_idx": 0},
            {"type": "text", "text": "多 Agent 协作看板平台｜Agent 编排 / AI 软件工厂 / 项目可视化", "page_idx": 0},
            {"type": "text", "text": "职位：AI应用项目负责人", "page_idx": 0},
            {"type": "text", "text": "工作内容：", "page_idx": 0},
            {"type": "text", "text": "设计 PM 调度状态机，覆盖需求理解、任务拆解与执行反馈。", "page_idx": 1},
        ]

        _source_blocks, _assets, chunks = normalize_content_list(content_list)

        rag_chunks = [chunk for chunk in chunks if "RAG驱动的多模态知识库" in chunk["text"]]
        agent_chunks = [chunk for chunk in chunks if "多 Agent 协作看板平台" in chunk["text"]]
        self.assertEqual(len(rag_chunks), 1)
        self.assertEqual(len(agent_chunks), 1)
        self.assertIn("设计四层可复用架构", rag_chunks[0]["text"])
        self.assertNotIn("多 Agent 协作看板平台", rag_chunks[0]["text"])
        self.assertIn("设计 PM 调度状态机", agent_chunks[0]["text"])
        self.assertTrue(agent_chunks[0]["text"].startswith("多 Agent 协作看板平台"))

    def test_hard_limit_split_carries_heading_context_to_continuation_chunk(self):
        content_list = [
            {"type": "text", "text": "多 Agent 协作看板平台｜Agent 编排 / AI 软件工厂 / 项目可视化", "page_idx": 0},
            {"type": "text", "text": "职位：AI应用项目负责人", "page_idx": 0},
            {"type": "text", "text": "工作内容：", "page_idx": 0},
            {"type": "text", "text": "负责整体方案设计。" * 120, "page_idx": 0},
            {"type": "text", "text": "设计 PM 调度状态机，覆盖需求理解、任务拆解与执行反馈。", "page_idx": 1},
        ]

        _source_blocks, _assets, chunks = normalize_content_list(content_list)

        agent_chunks = [chunk for chunk in chunks if "多 Agent 协作看板平台" in chunk["text"]]
        self.assertGreaterEqual(len(agent_chunks), 2)
        self.assertIn("设计 PM 调度状态机", agent_chunks[-1]["text"])
        self.assertTrue(agent_chunks[-1]["text"].startswith("多 Agent 协作看板平台"))

    def test_chinese_project_continuation_keeps_nearest_project_context(self):
        content_list = [
            {"type": "text", "text": "AI 应用项目经验", "page_idx": 0},
            {"type": "text", "text": "RAG驱动的多模态知识库与汇报生产系统｜RAG知识库 / 多模态文档解析", "page_idx": 0},
            {"type": "text", "text": "职位：AI应用项目负责人", "page_idx": 0},
            {"type": "text", "text": "项目内容：建设文档解析、知识索引、混合检索、问答生成与来源追溯能力。", "page_idx": 0},
            {"type": "text", "text": "负责整体方案设计。" * 120, "page_idx": 0},
            {"type": "text", "text": "多 Agent 协作看板平台｜Agent 编排 / AI 软件工厂 / 项目可视化", "page_idx": 1},
            {"type": "text", "text": "职位：AI应用项目负责人", "page_idx": 1},
            {"type": "text", "text": "项目内容：用户与 PM Agent 对话后，自动调度多个专业 Agent 完成需求分析、设计、开发、测试与交付。", "page_idx": 1},
            {"type": "text", "text": "定义项目目标、角色边界、任务流程、权限模型与验收口径。", "page_idx": 1},
            {"type": "text", "text": "设计 PM 调度状态机，覆盖需求理解、追问澄清、任务拆解、依赖链分派、执行反馈与汇总交付。", "page_idx": 1},
        ]

        _source_blocks, _assets, chunks = normalize_content_list(content_list)

        rag_chunks = [chunk for chunk in chunks if "RAG驱动的多模态知识库" in chunk["text"]]
        agent_chunks = [chunk for chunk in chunks if "多 Agent 协作看板平台" in chunk["text"]]
        self.assertGreaterEqual(len(rag_chunks), 1)
        self.assertGreaterEqual(len(agent_chunks), 1)
        self.assertNotIn("多 Agent 协作看板平台", rag_chunks[0]["text"])
        self.assertIn("设计 PM 调度状态机", agent_chunks[-1]["text"])
        self.assertTrue(agent_chunks[-1]["text"].startswith("多 Agent 协作看板平台"))
        self.assertIn("项目内容：用户与 PM Agent 对话后", agent_chunks[-1]["text"])

    def test_chinese_project_date_stays_with_following_title(self):
        content_list = [
            {"type": "text", "text": "2024.05-2025.06", "page_idx": 0},
            {"type": "text", "text": "终端安全沙箱项目", "page_idx": 0},
            {"type": "text", "text": "职位：项目经理", "page_idx": 0},
            {"type": "text", "text": "项目内容：终端安全隔离与行为管控项目。", "page_idx": 0},
        ]

        _source_blocks, _assets, chunks = normalize_content_list(content_list)

        self.assertEqual(len(chunks), 1)
        self.assertTrue(chunks[0]["text"].startswith("2024.05-2025.06\n终端安全沙箱项目"))

    def test_late_header_blocks_are_sorted_by_visual_position_into_project_chunk(self):
        content_list = [
            {"type": "text", "text": "Role: project manager", "page_idx": 4, "bbox": [57, 60, 191, 77]},
            {
                "type": "text",
                "text": "Project content: zero trust environment awareness access project.",
                "page_idx": 4,
                "bbox": [55, 86, 942, 124],
            },
            {"type": "header", "text": "2023.02-2024.01", "page_idx": 4, "bbox": [57, 39, 215, 54]},
            {"type": "header", "text": "Zero Trust Environment Awareness Project", "page_idx": 4, "bbox": [744, 39, 942, 55]},
        ]

        _source_blocks, _assets, chunks = normalize_content_list(content_list)

        self.assertEqual(len(chunks), 1)
        self.assertTrue(chunks[0]["text"].startswith("2023.02-2024.01"))
        self.assertIn("Zero Trust Environment Awareness Project", chunks[0]["text"])
        self.assertIn("Project content", chunks[0]["text"])

    def test_chinese_project_result_then_role_starts_new_project_chunk(self):
        content_list = [
            {"type": "text", "text": "内网安全管理系统（含主机安全检测响应系统）项目集", "page_idx": 0},
            {"type": "text", "text": "职位：项目经理", "page_idx": 0},
            {"type": "text", "text": "项目内容：内网终端统一管控类项目群。", "page_idx": 0},
            {"type": "text", "text": "项目成果：", "page_idx": 0},
            {"type": "text", "text": "形成标准化交付方案。", "page_idx": 0},
            {"type": "text", "text": "职位：项目经理", "page_idx": 0},
            {"type": "text", "text": "项目内容：面向全国公安系统的零信任环境感知与准入控制对接项目。", "page_idx": 0},
            {"type": "text", "text": "工作内容：", "page_idx": 0},
            {"type": "text", "text": "负责需求对接、方案设计、项目计划制定与进度管控。", "page_idx": 0},
        ]

        _source_blocks, _assets, chunks = normalize_content_list(content_list)

        self.assertEqual(len(chunks), 2)
        self.assertIn("内网安全管理系统", chunks[0]["text"])
        self.assertNotIn("零信任环境感知", chunks[0]["text"])
        self.assertTrue(chunks[1]["text"].startswith("职位：项目经理"))
        self.assertIn("零信任环境感知", chunks[1]["text"])

    def test_list_items_are_preserved_as_source_text_and_traceable_chunk_content(self):
        content_list = [
            {"type": "text", "text": "相关技能", "page_idx": 4},
            {
                "type": "list",
                "list_items": [
                    "AI 应用与架构：RAG 知识库、多 Agent 协作、LLM 集成",
                    {"text": "AI 技术能力：BM25、向量检索、Rerank、VLM、OCR"},
                    {"content": "技术栈与部署：Java、Spring Boot、MySQL、Linux"},
                ],
                "page_idx": 5,
            },
        ]

        source_blocks, _assets, chunks = normalize_content_list(content_list)

        list_blocks = [block for block in source_blocks if block["block_type"] == "list"]
        self.assertEqual(len(list_blocks), 1)
        self.assertIn("AI 应用与架构", list_blocks[0]["text"])
        self.assertIn("AI 技术能力", list_blocks[0]["text"])
        self.assertIn("技术栈与部署", list_blocks[0]["text"])
        self.assertNotIn("{'text':", list_blocks[0]["text"])
        self.assertNotIn("{'content':", list_blocks[0]["text"])
        self.assertTrue(any("AI 技术能力" in chunk["text"] for chunk in chunks))

    def test_resume_skill_tail_cross_page_continuation_stays_in_one_semantic_chunk(self):
        content_list = [
            {"type": "text", "text": "相关技能", "page_idx": 4},
            {"type": "text", "text": "AI 项目管理：PoC验证、来源追溯、Token/", "page_idx": 4},
            {"type": "text", "text": "调用成本控制", "page_idx": 5},
            {
                "type": "list",
                "list_items": [
                    "AI 应用与架构：RAG 知识库、多 Agent 协作、LLM 集成",
                    "技术栈与部署：Java、Spring Boot、MySQL、Linux",
                ],
                "page_idx": 5,
            },
        ]

        _source_blocks, _assets, chunks = normalize_content_list(content_list)

        skill_chunks = [chunk for chunk in chunks if "相关技能" in chunk["text"]]
        self.assertEqual(len(skill_chunks), 1)
        self.assertIn("Token/\n调用成本控制", skill_chunks[0]["text"])
        self.assertIn("AI 应用与架构", skill_chunks[0]["text"])


if __name__ == "__main__":
    unittest.main()
