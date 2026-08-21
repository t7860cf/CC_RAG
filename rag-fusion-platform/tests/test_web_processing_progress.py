import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT / "apps" / "web" / "src"


class WebProcessingProgressTest(unittest.TestCase):
    def setUp(self):
        self.task_timeline = (SRC_DIR / "components" / "tasks" / "TaskTimeline.tsx").read_text(encoding="utf-8")
        self.indexing_page = (SRC_DIR / "pages" / "IndexingPage.tsx").read_text(encoding="utf-8")
        self.layout = (SRC_DIR / "styles" / "layout.css").read_text(encoding="utf-8")

    def test_task_panel_exposes_elapsed_time_stage_and_wait_hint(self):
        self.assertIn("已等待", self.task_timeline)
        self.assertIn("当前阶段", self.task_timeline)
        self.assertIn("索引通常需要数十秒到数分钟，请保持页面打开。", self.indexing_page)

    def test_task_polling_wires_elapsed_timer_and_stage_updates(self):
        self.assertIn("elapsedTimer", self.task_timeline)
        self.assertIn("startedAt", self.task_timeline)
        self.assertIn("setInterval(updateElapsed, 1000)", self.task_timeline)
        self.assertIn("setTaskStage", self.task_timeline)
        self.assertIn("/pipeline-status", (SRC_DIR / "api" / "indexing.ts").read_text(encoding="utf-8"))
        self.assertIn("/tasks", (SRC_DIR / "api" / "indexing.ts").read_text(encoding="utf-8"))

    def test_empty_task_state_does_not_start_wait_timer(self):
        self.assertIn("hasActiveTask", self.task_timeline)
        self.assertIn("isActiveTask", self.task_timeline)
        self.assertNotIn('status = "submitted"', self.task_timeline)
        self.assertIn("const latestTask = tasks[0] || null", self.indexing_page)
        self.assertIn("latestTaskIsActive", self.indexing_page)
        self.assertIn("hasActiveTask={latestTaskIsActive}", self.indexing_page)
        self.assertNotIn('|| "submitted"', self.indexing_page)

    def test_panel_heading_does_not_shrink_beside_mode_select(self):
        self.assertIn(".page-header", self.layout)
        self.assertIn("grid-template-columns", self.layout)


if __name__ == "__main__":
    unittest.main()
