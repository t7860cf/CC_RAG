import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
QUERY_PAGE = ROOT / "apps" / "web" / "src" / "pages" / "QueryPage.tsx"


class WebQueryModeCopyTest(unittest.TestCase):
    def test_query_mode_options_use_product_modes_mapped_to_lightrag(self):
        query_page = QUERY_PAGE.read_text(encoding="utf-8")

        for token in (
            '<option value="mix">综合 - 适合多数问题，平衡向量和图谱线索</option>',
            '<option value="vector">向量 - 适合查找相似文本片段</option>',
            '<option value="graph">图谱 - 适合追踪实体关系和整体脉络</option>',
            '<option value="hybrid">混合 - 兼顾文本片段和图谱线索</option>',
            '<option value="multimodal">多模态 - 适合图片、表格等解析内容</option>',
        ):
            self.assertIn(token, query_page)

        self.assertNotIn('value="bypass"', query_page)


if __name__ == "__main__":
    unittest.main()
