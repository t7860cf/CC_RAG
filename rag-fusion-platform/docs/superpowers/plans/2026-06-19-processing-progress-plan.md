# Processing Progress UI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在现有中文测试控制台中显示任务已等待时间、当前处理阶段和真实耗时提示。

**Architecture:** 保留现有 5 秒后端轮询，在浏览器本地增加 1 秒界面计时器。任务阶段只由任务状态和流水线 `busy` 状态推导，不新增后端字段，不估算百分比或剩余时间。

**Tech Stack:** 静态 HTML、CSS、原生 JavaScript、Python `unittest`、浏览器验证。

---

### Task 1: Add A Failing Web Progress Contract Test

**Files:**
- Create: `tests/test_web_processing_progress.py`
- Read: `apps/web/index.html`
- Read: `apps/web/app.js`

- [ ] **Step 1: Write the failing contract test**

```python
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class WebProcessingProgressTest(unittest.TestCase):
    def setUp(self):
        self.html = (ROOT / "apps" / "web" / "index.html").read_text(encoding="utf-8")
        self.javascript = (ROOT / "apps" / "web" / "app.js").read_text(encoding="utf-8")

    def test_task_panel_exposes_elapsed_time_stage_and_wait_hint(self):
        self.assertIn('id="taskElapsedText"', self.html)
        self.assertIn('id="taskStageText"', self.html)
        self.assertIn("索引通常需要数十秒到数分钟，请保持页面打开。", self.html)

    def test_task_polling_wires_elapsed_timer_and_stage_updates(self):
        self.assertIn("elapsedTimer", self.javascript)
        self.assertIn("startedAt", self.javascript)
        self.assertIn("setInterval(updateElapsed, 1000)", self.javascript)
        self.assertIn("setTaskStage(task.status, pipeline.busy)", self.javascript)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run the test and verify RED**

Run:

```powershell
& '.\.venv\Scripts\python.exe' -m unittest tests\test_web_processing_progress.py
```

Expected: both tests fail because the new DOM elements and timer wiring do not exist.

### Task 2: Implement The Minimal Progress UI

**Files:**
- Modify: `apps/web/index.html:29-30,69-80`
- Modify: `apps/web/app.js:3-30,240-317`
- Modify: `apps/web/styles.css:238-262`
- Test: `tests/test_web_processing_progress.py`

- [ ] **Step 1: Add elapsed time, stage, and wait hint markup**

Change the guide text to:

```html
<span>索引通常需要数十秒到数分钟，等待状态变成“已处理”后继续。</span>
```

Extend `.statusGrid` with:

```html
<div>
  <span>已等待</span>
  <strong id="taskElapsedText">-</strong>
</div>
<div>
  <span>当前阶段</span>
  <strong id="taskStageText">未开始</strong>
</div>
```

Add immediately after the grid:

```html
<p class="processingHint">索引通常需要数十秒到数分钟，请保持页面打开。</p>
```

- [ ] **Step 2: Add browser-local timer state and stage rendering**

Add element references:

```javascript
taskElapsedText: document.querySelector("#taskElapsedText"),
taskStageText: document.querySelector("#taskStageText"),
```

Extend state:

```javascript
startedAt: null,
elapsedTimer: null,
```

Add focused helpers:

```javascript
function formatElapsed(elapsedMilliseconds) {
  const totalSeconds = Math.max(0, Math.floor(elapsedMilliseconds / 1000));
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = String(totalSeconds % 60).padStart(2, "0");
  return `${minutes}:${seconds}`;
}

function updateElapsed() {
  if (state.startedAt === null) return;
  elements.taskElapsedText.textContent = formatElapsed(Date.now() - state.startedAt);
}

function setTaskStage(status, pipelineBusy = false) {
  const normalized = String(status || "").toLowerCase();
  if (/processed|completed/.test(normalized)) {
    elements.taskStageText.textContent = "已完成";
  } else if (normalized === "failed") {
    elements.taskStageText.textContent = "处理失败";
  } else if (pipelineBusy || normalized === "processing") {
    elements.taskStageText.textContent = "索引处理中";
  } else {
    elements.taskStageText.textContent = "等待处理";
  }
}

function startElapsedTimer() {
  stopElapsedTimer();
  state.startedAt = Date.now();
  updateElapsed();
  state.elapsedTimer = window.setInterval(updateElapsed, 1000);
}

function stopElapsedTimer() {
  if (state.elapsedTimer) {
    window.clearInterval(state.elapsedTimer);
    state.elapsedTimer = null;
  }
}
```

- [ ] **Step 3: Wire submission and polling to the progress UI**

After a successful submission:

```javascript
elements.taskStatusText.textContent = "已提交";
setTaskStage("submitted");
startElapsedTimer();
```

During polling:

```javascript
elements.taskStatusText.textContent = label(task.status);
setTaskStage(task.status, pipeline.busy);
```

Replace the terminal-state condition with:

```javascript
if (/processed|completed|failed/i.test(task.status)) {
  stopPollingTask();
  stopElapsedTimer();
}
```

- [ ] **Step 4: Keep the status layout compact and responsive**

Use four stable columns on wide screens and two on narrow screens:

```css
.statusGrid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
}

.processingHint {
  margin: -4px 0 0;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.5;
}

@media (max-width: 1100px) {
  .statusGrid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
```

- [ ] **Step 5: Run the contract test and verify GREEN**

Run:

```powershell
& '.\.venv\Scripts\python.exe' -m unittest tests\test_web_processing_progress.py
```

Expected: 2 tests pass.

### Task 3: Verify The Full Workflow And Record The Result

**Files:**
- Modify: `docs/daily/2026-06-19.md`

- [ ] **Step 1: Run syntax and regression checks**

```powershell
node --check apps\web\app.js
& '.\.venv\Scripts\python.exe' -m unittest tests\test_web_processing_progress.py tests\test_product_store.py tests\test_product_api_persistence.py tests\test_lightrag_client_mapping.py
```

Expected: JavaScript exits 0 and 14 tests pass.

- [ ] **Step 2: Verify in the local browser**

Open `http://127.0.0.1:5173/`, reload, and check desktop and mobile widths. Submit the default text and verify the elapsed value increases, the stage transitions from “等待处理” to “索引处理中”, and the timer stops when the task reaches “已完成” or “处理失败”.

- [ ] **Step 3: Append the verified result to the daily report**

Add one concise sentence to `Progress` in `docs/daily/2026-06-19.md` recording the new progress display and verification result. This workspace is not a Git repository, so commit steps are intentionally omitted.
