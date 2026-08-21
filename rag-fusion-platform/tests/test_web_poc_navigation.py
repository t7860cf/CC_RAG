import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT / "apps" / "web" / "src"


class WebProductNavigationTest(unittest.TestCase):
    def test_react_pages_exist_for_product_modules(self):
        for page_file in (
            "OverviewPage.tsx",
            "KnowledgeBasesPage.tsx",
            "DocumentIngestionWizardPage.tsx",
            "QueryPage.tsx",
            "SettingsPage.tsx",
        ):
            self.assertTrue((SRC_DIR / "pages" / page_file).exists())

    def test_sidebar_navigation_only_shows_current_product_modules(self):
        routes = (SRC_DIR / "app" / "routes.ts").read_text(encoding="utf-8")
        nav = (SRC_DIR / "components" / "navigation" / "SidebarNav.tsx").read_text(encoding="utf-8")
        app = (SRC_DIR / "app" / "App.tsx").read_text(encoding="utf-8")

        for route_id in (
            "overview",
            "knowledge-bases",
            "document-ingestion",
            "query",
            "settings",
        ):
            self.assertIn(route_id, routes)

        for removed in (
            'path: "document-parsing"',
            'path: "indexing"',
            'path: "debug"',
        ):
            self.assertNotIn(removed, routes)

        self.assertIn('href={`#/${route.path}`}', nav)
        self.assertIn('case "document-ingestion":', app)
        self.assertIn("<DocumentIngestionWizardPage />", app)
        self.assertNotIn('case "document-parsing":', app)
        self.assertNotIn('case "indexing":', app)
        self.assertNotIn('case "debug":', app)

    def test_knowledge_base_page_lists_indexed_documents_and_details(self):
        page = (SRC_DIR / "pages" / "KnowledgeBasesPage.tsx").read_text(encoding="utf-8")
        documents_api = (SRC_DIR / "api" / "documents.ts").read_text(encoding="utf-8")

        self.assertIn("listDocuments", page)
        self.assertIn("DocumentRecord", page)
        self.assertIn("refreshKnowledgeBases", page)
        self.assertIn("indexedDocuments", page)
        self.assertIn("knowledge-base-management", page)
        self.assertIn("kb-document-list", page)
        self.assertIn("kb-detail-panel", page)
        self.assertIn("getDocument(", page)
        self.assertIn("getDocumentChunks(", page)
        self.assertIn("updated_at?: string", documents_api)
        self.assertIn("file_size?: number", documents_api)


if __name__ == "__main__":
    unittest.main()
