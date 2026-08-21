# 阶段三收口实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use test-driven development for every behavior change. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在保持现有上游驱动链路的情况下，补齐阶段三真实状态契约并完成多文档 3-G 回归。

**Architecture:** 保持 RAG-Anything/MinerU 解析、LightRAG workspace 索引和查询不变。图片语义复用 LightRAG `Pi!` / `analyze_multimodal`，产品 API 只补充结构适配、来源包装、图片语义降级与真实 rerank 状态，不创建第二套视觉理解或检索系统。

**Tech Stack:** FastAPI、SQLite ProductStore、RAG-Anything 1.3.1、LightRAG、React/Vite、pytest、Vitest。

---

### Task 1：上游能力核查

**Files:**
- Read: `../upstream/RAG-Anything/raganything/modalprocessors.py`
- Read: `../upstream/RAG-Anything/raganything/processor.py`
- Read: `../upstream/LightRAG/lightrag/utils.py`
- Read: `../upstream/LightRAG/lightrag/api/routers/query_routes.py`

- [x] 记录图片描述入口、模型依赖和输出去向。
- [x] 记录 rerank 返回体和不可观测边界。
- [x] 确认阶段三不需要修改上游代码。

### Task 2：图片语义降级契约

**Files:**
- Modify: `apps/api/rag_fusion_api/main.py`
- Modify: `apps/api/rag_fusion_api/models.py`
- Test: `tests/test_product_api_persistence.py`

- [x] 先写失败测试：只有图片路径、没有 caption/OCR/visual summary 时，不生成描述性资产答案。
- [x] 先写失败测试：有 visual summary 时，答案、citation 和 usage 使用同一资产。
- [x] 实现最小状态字段，区分 `semantic_available` 和 `display_only`。
- [x] 运行相关测试并确认通过。

### Task 3：rerank 真实状态契约

**Files:**
- Modify: `apps/api/rag_fusion_api/main.py`
- Test: `tests/test_product_api_persistence.py`

- [x] 先写失败测试：有 chunks 但上游无单次 trace 时返回 `unknown_unobservable`。
- [x] 先写失败测试：无 chunks 返回 `skipped_no_chunks`，禁用时返回 `disabled`。
- [x] 在 usage raw data 中记录 requested、candidate count 和 observability，禁止输出伪 executed。
- [x] 运行相关测试并确认通过。

### Task 4：自动化验证

**Files:**
- Test: `tests/test_product_api_persistence.py`
- Test: `tests/test_web_query_source_verification.py`
- Test: `tests/test_web_query_debug.py`

- [x] 运行阶段三后端相关测试。
- [x] 运行全部已修改后端测试。
- [x] 运行 `npm test`。
- [x] 运行 `npm run build`。

### Task 5：真实 3-G 回归

**Files:**
- Create: `docs/stage3-final-acceptance-2026-07-10.md`

- [x] 启动 J 盘 Product API、Web 和 LightRAG workspace 服务。
- [x] 对简历、医学、产品文档和图片 PDF 执行固定问题集。
- [x] 逐项核对答案、引用、来源弹窗、资产去重和 usage。
- [x] 把真实响应事实和未通过项写入验收报告。
- [x] 只有全部必修项通过后，标记阶段三完成。
