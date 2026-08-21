# Frontend Product Workbench Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use the fixed frontend subagent for implementation work in `apps/web/**`. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the static POC web console with a Vite + React + TypeScript product workbench that preserves current behavior and separates pages, API clients, layout, and components.

**Architecture:** Build a new React app in `apps/web/src` with an AppShell, hash-based routing, API client modules, and page-level modules for the approved research-workbench UI. The old static functionality is migrated, not expanded: no real RAG-Anything parser, graph editing, evaluation set, or permissions in this phase.

**Tech Stack:** Vite, React, TypeScript, CSS modules/global CSS, existing Python static contract tests, `npm run build`, existing FastAPI backend.

---

## File Structure

Create or replace:

```text
apps/web/package.json
apps/web/tsconfig.json
apps/web/tsconfig.node.json
apps/web/vite.config.ts
apps/web/index.html
apps/web/src/main.tsx
apps/web/src/app/App.tsx
apps/web/src/app/routes.ts
apps/web/src/app/providers.tsx
apps/web/src/api/client.ts
apps/web/src/api/capabilities.ts
apps/web/src/api/knowledgeBases.ts
apps/web/src/api/documents.ts
apps/web/src/api/indexing.ts
apps/web/src/api/parsing.ts
apps/web/src/api/query.ts
apps/web/src/components/layout/AppShell.tsx
apps/web/src/components/navigation/SidebarNav.tsx
apps/web/src/components/status/CapabilityStatusPanel.tsx
apps/web/src/components/status/ContextPanel.tsx
apps/web/src/components/tasks/TaskTimeline.tsx
apps/web/src/components/documents/DocumentList.tsx
apps/web/src/components/documents/DocumentDetailPanel.tsx
apps/web/src/components/documents/ChunkPreviewList.tsx
apps/web/src/components/query/CitationPanel.tsx
apps/web/src/components/query/QueryDebugPanel.tsx
apps/web/src/pages/OverviewPage.tsx
apps/web/src/pages/KnowledgeBasesPage.tsx
apps/web/src/pages/DocumentParsingPage.tsx
apps/web/src/pages/IndexingPage.tsx
apps/web/src/pages/QueryPage.tsx
apps/web/src/pages/DebugPage.tsx
apps/web/src/pages/SettingsPage.tsx
apps/web/src/styles/tokens.css
apps/web/src/styles/global.css
apps/web/src/styles/layout.css
```

Modify:

```text
tests/test_web_poc_navigation.py
tests/test_web_product_workbench.py
scripts/start-web.ps1
scripts/start-dev-stack.ps1
README.md
docs/daily/2026-06-22.md
```

Do not modify in this phase:

```text
apps/api/**
packages/**
upstream/**
```

---

## Task 1: Scaffold React Frontend

**Files:**
- Create: `apps/web/package.json`
- Create: `apps/web/tsconfig.json`
- Create: `apps/web/tsconfig.node.json`
- Create: `apps/web/vite.config.ts`
- Replace: `apps/web/index.html`
- Create: `apps/web/src/main.tsx`
- Create: `apps/web/src/app/App.tsx`
- Create: `apps/web/src/styles/tokens.css`
- Create: `apps/web/src/styles/global.css`
- Test: `tests/test_web_product_workbench.py`

- [ ] **Step 1: Update failing scaffold test**

Add expectations to `tests/test_web_product_workbench.py`:

```python
def test_vite_react_scaffold_exists(self):
    self.assertTrue((ROOT / "apps" / "web" / "package.json").exists())
    self.assertTrue((ROOT / "apps" / "web" / "src" / "main.tsx").exists())
    self.assertTrue((ROOT / "apps" / "web" / "src" / "app" / "App.tsx").exists())
    self.assertIn('id="root"', self.html)
    self.assertNotIn("<script src=\"./app.js\"></script>", self.html)
```

- [ ] **Step 2: Run scaffold test and verify RED**

Run:

```powershell
& '.\.venv\Scripts\python.exe' -m unittest tests\test_web_product_workbench.py
```

Expected: fail because `package.json`, `src/main.tsx`, or `id="root"` does not exist yet.

- [ ] **Step 3: Implement scaffold**

Create `apps/web/package.json`:

```json
{
  "name": "rag-fusion-workbench",
  "private": true,
  "version": "0.1.0",
  "type": "module",
  "scripts": {
    "dev": "vite --host 127.0.0.1 --port 5173",
    "build": "tsc -b && vite build",
    "preview": "vite preview --host 127.0.0.1 --port 4173"
  },
  "dependencies": {
    "@vitejs/plugin-react": "^5.0.0",
    "vite": "^7.0.0",
    "typescript": "^5.0.0",
    "react": "^19.0.0",
    "react-dom": "^19.0.0",
    "lucide-react": "^0.468.0"
  },
  "devDependencies": {}
}
```

Use minimal `index.html`:

```html
<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>RAG Fusion 工作台</title>
  </head>
  <body>
    <div id="root"></div>
    <script type="module" src="/src/main.tsx"></script>
  </body>
</html>
```

Create `src/main.tsx`:

```tsx
import React from "react";
import { createRoot } from "react-dom/client";
import { App } from "./app/App";
import "./styles/tokens.css";
import "./styles/global.css";

createRoot(document.getElementById("root") as HTMLElement).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
```

Create `src/app/App.tsx`:

```tsx
export function App() {
  return <div>RAG Fusion 工作台</div>;
}
```

- [ ] **Step 4: Run scaffold verification**

Run:

```powershell
& '.\.venv\Scripts\python.exe' -m unittest tests\test_web_product_workbench.py
```

Expected: scaffold test passes; older static HTML assertions may still fail and are updated in later tasks.

- [ ] **Step 5: Install dependencies and build**

Run:

```powershell
cd apps\web
npm install
npm run build
cd ..\..
```

Expected: `npm run build` exits 0 and creates `apps/web/dist`.

---

## Task 2: App Shell and Routing

**Files:**
- Create: `apps/web/src/app/routes.ts`
- Create: `apps/web/src/app/providers.tsx`
- Create: `apps/web/src/components/layout/AppShell.tsx`
- Create: `apps/web/src/components/navigation/SidebarNav.tsx`
- Create: `apps/web/src/components/status/ContextPanel.tsx`
- Create: page files under `apps/web/src/pages/**`
- Modify: `apps/web/src/app/App.tsx`
- Test: `tests/test_web_poc_navigation.py`

- [ ] **Step 1: Update failing routing/navigation test**

Change `tests/test_web_poc_navigation.py` to read React source files and assert these route IDs and labels:

```python
def test_react_pages_exist_for_product_modules(self):
    for page_file in (
        "OverviewPage.tsx",
        "KnowledgeBasesPage.tsx",
        "DocumentParsingPage.tsx",
        "IndexingPage.tsx",
        "QueryPage.tsx",
        "DebugPage.tsx",
        "SettingsPage.tsx",
    ):
        self.assertTrue((ROOT / "apps" / "web" / "src" / "pages" / page_file).exists())

def test_sidebar_navigation_uses_product_modules(self):
    routes = (ROOT / "apps" / "web" / "src" / "app" / "routes.ts").read_text(encoding="utf-8")
    for label in ("首页概览", "知识库管理", "文档解析", "入库索引", "检索问答", "检索调试", "系统配置"):
        self.assertIn(label, routes)
```

- [ ] **Step 2: Run routing test and verify RED**

Run:

```powershell
& '.\.venv\Scripts\python.exe' -m unittest tests\test_web_poc_navigation.py
```

Expected: fail because route/page files are missing.

- [ ] **Step 3: Implement route model and shell**

Create `routes.ts` with route IDs:

```ts
export type RouteId =
  | "overview"
  | "knowledge-bases"
  | "document-parsing"
  | "indexing"
  | "query"
  | "debug"
  | "settings";

export const routes = [
  { id: "overview", label: "首页概览" },
  { id: "knowledge-bases", label: "知识库管理" },
  { id: "document-parsing", label: "文档解析" },
  { id: "indexing", label: "入库索引" },
  { id: "query", label: "检索问答" },
  { id: "debug", label: "检索调试" },
  { id: "settings", label: "系统配置" },
] as const;
```

Implement `AppShell` with left navigation, central slot, and right context panel. Use hash routing (`window.location.hash`) to avoid adding a router dependency in this phase.

- [ ] **Step 4: Add placeholder pages**

Each page must export a named component and show the approved Chinese page title. Example:

```tsx
export function DocumentParsingPage() {
  return (
    <section>
      <h1>文档解析</h1>
      <p>接入 RAG-Anything，将复杂文档解析为可验收的 content_list。</p>
    </section>
  );
}
```

- [ ] **Step 5: Run routing verification**

Run:

```powershell
& '.\.venv\Scripts\python.exe' -m unittest tests\test_web_poc_navigation.py
npm --prefix apps\web run build
```

Expected: tests and build pass.

---

## Task 3: API Client and Shared Providers

**Files:**
- Create: `apps/web/src/api/client.ts`
- Create: `apps/web/src/api/capabilities.ts`
- Create: `apps/web/src/api/knowledgeBases.ts`
- Create: `apps/web/src/api/documents.ts`
- Create: `apps/web/src/api/indexing.ts`
- Create: `apps/web/src/api/parsing.ts`
- Create: `apps/web/src/api/query.ts`
- Modify: `apps/web/src/app/providers.tsx`
- Test: `tests/test_web_product_workbench.py`

- [ ] **Step 1: Add failing API boundary test**

Add:

```python
def test_api_calls_are_centralized_under_src_api(self):
    app_sources = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (ROOT / "apps" / "web" / "src").rglob("*.tsx")
    )
    api_sources = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (ROOT / "apps" / "web" / "src" / "api").glob("*.ts")
    )
    self.assertIn("requestJson", api_sources)
    self.assertNotIn("fetch(", app_sources)
    self.assertIn("/v1/capabilities", api_sources)
```

- [ ] **Step 2: Run API boundary test and verify RED**

Run:

```powershell
& '.\.venv\Scripts\python.exe' -m unittest tests\test_web_product_workbench.py
```

Expected: fail because `src/api` modules are missing.

- [ ] **Step 3: Implement API client**

Create `client.ts`:

```ts
export const DEFAULT_API_BASE = "http://127.0.0.1:8081";

export class ApiError extends Error {
  constructor(message: string, public readonly status: number) {
    super(message);
  }
}

export async function requestJson<T>(path: string, init: RequestInit = {}, apiBase = DEFAULT_API_BASE): Promise<T> {
  const headers = new Headers(init.headers);
  if (!(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(`${apiBase}${path}`, { ...init, headers });
  const text = await response.text();
  const data = text ? JSON.parse(text) : null;
  if (!response.ok) {
    const detail = data?.detail?.message || data?.detail || response.statusText;
    throw new ApiError(String(detail), response.status);
  }
  return data as T;
}
```

Add endpoint modules that export typed functions. Do not call LightRAG or RAG-Anything directly.

- [ ] **Step 4: Run API boundary verification**

Run:

```powershell
& '.\.venv\Scripts\python.exe' -m unittest tests\test_web_product_workbench.py
npm --prefix apps\web run build
```

Expected: tests and build pass.

---

## Task 4: Migrate Core POC Workflows

**Files:**
- Modify pages: `KnowledgeBasesPage.tsx`, `DocumentParsingPage.tsx`, `IndexingPage.tsx`, `QueryPage.tsx`, `DebugPage.tsx`, `SettingsPage.tsx`
- Modify components under `src/components/**`
- Test: `tests/test_web_product_workbench.py`
- Test: existing `tests/test_web_file_upload.py`, `tests/test_web_document_detail.py`, `tests/test_web_query_debug.py`

- [ ] **Step 1: Update failing workflow contract tests**

Adjust old static tests to assert React source contains equivalent controls and labels:

```python
def test_indexing_page_preserves_upload_and_text_ingestion_controls(self):
    source = (ROOT / "apps" / "web" / "src" / "pages" / "IndexingPage.tsx").read_text(encoding="utf-8")
    self.assertIn("文件入库", source)
    self.assertIn("文本入库", source)
    self.assertIn("quick", source)
    self.assertIn("full", source)

def test_query_page_preserves_answer_and_citation_areas(self):
    source = (ROOT / "apps" / "web" / "src" / "pages" / "QueryPage.tsx").read_text(encoding="utf-8")
    self.assertIn("检索问答", source)
    self.assertIn("引用证据", source)
    self.assertIn("runQuery", source)
```

- [ ] **Step 2: Run workflow tests and verify RED**

Run:

```powershell
& '.\.venv\Scripts\python.exe' -m unittest tests\test_web_product_workbench.py tests\test_web_file_upload.py tests\test_web_document_detail.py tests\test_web_query_debug.py
```

Expected: fail until React pages expose the migrated workflow controls.

- [ ] **Step 3: Implement minimal equivalent workflows**

Implement the same behavior currently in `app.js`:

- list/create/select knowledge bases.
- upload file with `indexing_mode`.
- insert text with source name.
- poll pipeline/task status.
- list documents.
- show document detail and chunks.
- run query.
- show answer and citations.
- show query debug summary.
- show `/v1/capabilities` status.

Keep implementation minimal; avoid introducing extra features.

- [ ] **Step 4: Run workflow verification**

Run:

```powershell
& '.\.venv\Scripts\python.exe' -m unittest tests\test_web_product_workbench.py tests\test_web_file_upload.py tests\test_web_document_detail.py tests\test_web_query_debug.py
npm --prefix apps\web run build
```

Expected: tests and build pass.

---

## Task 5: Product Styling and Scripts

**Files:**
- Modify: `apps/web/src/styles/tokens.css`
- Modify: `apps/web/src/styles/global.css`
- Modify: `apps/web/src/styles/layout.css`
- Modify: `scripts/start-web.ps1`
- Modify: `scripts/start-dev-stack.ps1`
- Modify: `README.md`

- [ ] **Step 1: Add failing style/script tests**

Extend `tests/test_web_product_workbench.py`:

```python
def test_research_workbench_layout_styles_exist(self):
    layout = (ROOT / "apps" / "web" / "src" / "styles" / "layout.css").read_text(encoding="utf-8")
    self.assertIn(".app-shell", layout)
    self.assertIn(".sidebar", layout)
    self.assertIn(".context-panel", layout)
    self.assertIn("grid-template-columns", layout)

def test_start_web_uses_vite_dev_server(self):
    script = (ROOT / "scripts" / "start-web.ps1").read_text(encoding="utf-8")
    self.assertIn("npm", script)
    self.assertIn("run dev", script)
```

- [ ] **Step 2: Run style/script tests and verify RED**

Run:

```powershell
& '.\.venv\Scripts\python.exe' -m unittest tests\test_web_product_workbench.py
```

Expected: fail until styles/scripts are migrated.

- [ ] **Step 3: Implement research-workbench visual system**

Use:

- left dark green navigation.
- central neutral work area.
- right context panel.
- cards/panels with radius <= 8px.
- no decorative gradient orbs.
- Chinese business-facing labels.

Update `start-web.ps1` to run:

```powershell
Set-Location (Join-Path $ProductRoot "apps\web")
npm run dev -- --host 127.0.0.1 --port 5173
```

- [ ] **Step 4: Run style/script verification**

Run:

```powershell
& '.\.venv\Scripts\python.exe' -m unittest tests\test_web_product_workbench.py
npm --prefix apps\web run build
```

Expected: tests and build pass.

---

## Task 6: Final Verification and Cleanup

**Files:**
- Modify: `docs/daily/2026-06-22.md`

- [ ] **Step 1: Run full verification**

Run:

```powershell
& '.\.venv\Scripts\python.exe' -m unittest discover -s tests
npm --prefix apps\web run build
git diff --check
```

Expected: all commands exit 0.

- [ ] **Step 2: Restart web service**

Run:

```powershell
.\scripts\start-web.ps1
```

Expected: Vite serves the workbench at `http://127.0.0.1:5173/`.

- [ ] **Step 3: HTTP smoke**

Run:

```powershell
Invoke-WebRequest -UseBasicParsing http://127.0.0.1:5173/ -TimeoutSec 10
Invoke-RestMethod http://127.0.0.1:8081/v1/capabilities -TimeoutSec 10
```

Expected: web returns 200; capabilities returns statuses for Product API, LightRAG, and RAG-Anything.

- [ ] **Step 4: Update daily report**

Append:

- React/Vite workbench migration status.
- Build and test results.
- Which old static behavior is preserved.
- Known gaps: real RAG-Anything parsing not included, graph/evaluation/permission out of scope.

- [ ] **Step 5: Commit**

Run:

```powershell
git add apps\web scripts README.md tests docs\daily\2026-06-22.md
git commit -m "Build React product workbench"
```

Expected: commit succeeds and `git status --short` is clean.

---

## Plan Self-Review

- Spec coverage: covers Vite/React/TypeScript scaffold, three-column research workbench layout, seven pages, API client separation, existing workflow migration, tests, build, smoke, and daily report.
- Scope guard: real RAG-Anything parser, graph editing, evaluation, and permissions are explicitly excluded.
- TDD: each implementation task starts by updating a failing contract test, verifying RED, implementing, and verifying GREEN.
- Subagent boundary: fixed frontend subagent owns `apps/web/**` implementation; main thread owns integration, validation, and final commit review.
