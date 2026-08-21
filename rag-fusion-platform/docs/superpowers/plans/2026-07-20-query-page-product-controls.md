# 检索问答页产品化精简实施计划

> **执行方式：** 按用户要求在当前任务内联执行，不使用子代理。步骤使用复选框跟踪。

**目标：** 从检索问答页移除三个调参区块，同时保持请求参数不变。

**架构：** `QueryPage` 不再维护调参状态，直接把已有 `DEFAULT_QUERY_OPTIONS` 传给
`runQuery`。API、后端和证据展示不变。

**技术栈：** React、TypeScript、Python unittest/pytest、Vitest、Vite。

---

### 任务 1：测试先行移除调参区块

**文件：**

- 修改：`tests/test_web_query_debug.py`
- 修改：`apps/web/src/pages/QueryPage.tsx`

- [ ] **步骤 1：修改页面合同测试**

把现有“页面展示调参控件”的断言改为：

```python
for label in ("检索策略", "召回与证据", "上下文预算"):
    self.assertNotIn(label, self.query_page)

self.assertIn(
    "runQuery(selectedKnowledgeBaseId, question, DEFAULT_QUERY_OPTIONS)",
    self.query_page,
)
```

同时断言原调参状态声明不再存在，`DEFAULT_QUERY_OPTIONS` 的九个字段仍保留。

- [ ] **步骤 2：确认测试红灯**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_web_query_debug.py -k "fixed_product_retrieval_options" -q
```

预期：因旧页面仍包含三个区块且尚未直接传递默认参数而失败。

- [ ] **步骤 3：最小修改页面**

在 `QueryPage.tsx` 中：

```tsx
const result = await runQuery(
  selectedKnowledgeBaseId,
  question,
  DEFAULT_QUERY_OPTIONS,
);
```

删除八个调参状态、`buildQueryOptions()` 和三个调参区块 JSX。保留知识库、问题、按钮、
答案、证据和来源弹窗；不清理 CSS。

- [ ] **步骤 4：验证绿灯和构建**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_web_query_debug.py -q
Push-Location apps\web
npm test -- --run
npm run build
Pop-Location
```

- [ ] **步骤 5：审查并提交**

```powershell
git diff --check
git diff -- apps/web/src/pages/QueryPage.tsx tests/test_web_query_debug.py
git add apps/web/src/pages/QueryPage.tsx tests/test_web_query_debug.py
git commit -m "fix: simplify product query controls"
```
