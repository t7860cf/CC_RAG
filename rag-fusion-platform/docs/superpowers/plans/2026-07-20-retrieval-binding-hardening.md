# 检索与证据绑定加固实施计划

> 本计划在当前任务内串行执行。每项修改都先写失败测试、确认失败原因，再写最小
> 实现；不得跳过红灯阶段，也不得并行修改共享检索链路。

**目标：** 修复已经确认的文档识别、多文档最终上下文覆盖、日期等价格式和表格
脚注/列角色问题，同时保持 LightRAG 负责答案、v18 同轮绑定和 fail-closed。

**架构：** 产品端只负责识别问题明确提到的所有活跃文档，并把对应 LightRAG
source ID 传给上游。LightRAG 只对显式多文档绑定查询扩大候选，在统一的最终
chunk 处理点均衡文档，token 截断后计算覆盖率；覆盖不完整时不调用答案模型。
日期、表头、候选选择和覆盖计算均实现为可独立测试的纯函数。

**技术栈：** Python 3.11、FastAPI/Pydantic、LightRAG、pytest/unittest、
React/Vitest、PowerShell、Git。

---

## 仓库和文件边界

产品仓库：`J:/IP/codex/本地RAG/rag-fusion-platform`

- `apps/api/rag_fusion_api/main.py`：文档身份识别和覆盖诊断透传。
- `tests/test_product_api_persistence.py`：文档识别与正式查询路由回归。
- `tests/test_lightrag_client_mapping.py`：HTTP 返回的覆盖字段保留验证。

LightRAG 仓库：`J:/IP/codex/本地RAG/upstream/LightRAG`

- `lightrag/evidence_binding.py`：日期/表格归一化、范围候选选择和覆盖计算。
- `lightrag/utils.py`：在现有 rerank/`chunk_top_k` 边界执行文档均衡。
- `lightrag/operate.py`：扩大向量候选、写入最终覆盖率、缺文档时提前拒答。
- `lightrag/lightrag.py`：修复 `aquery_data()` 参数复制。
- `lightrag/api/routers/query_routes.py`：在 `/query` 返回覆盖诊断。
- `tests/test_evidence_binding.py`：Q1/Q3/Q5 的最小回归与查询链测试。
- `tests/test_aquery_data_param_copy.py`：新增参数一致性单元测试。
- `tests/api/routes/test_query_include_retrieval_data.py`：API 字段测试。

不修改 parser、chunker、向量存储实现、前端组件、绑定版本和产品层遗留答案
组合 helper。

## 任务 1：识别问题中明确提到的全部文档

**文件：**

- 修改 `tests/test_product_api_persistence.py`
- 修改 `apps/api/rag_fusion_api/main.py`

- [ ] **步骤 1：先增加三字中文作者和短名称消歧测试**

在已有 `test_full_document_title_match_does_not_include_shared_journal_title`
附近增加：

```python
def test_named_documents_include_unique_three_character_chinese_author(self):
    documents = [
        {"id": "doc-maturi", "title": "Maturi RK. JAMA Ophthalmol. 2018.pdf"},
        {"id": "doc-ozsaygili", "title": "Ozsaygılı C. Int Ophthalmol. 2024.pdf"},
        {"id": "doc-deng", "title": "邓爱萍2023.9 眼科新进展.pdf"},
    ]

    matched = main_module._documents_named_in_question(
        "比较 Maturi、Ozsaygılı 和邓爱萍三篇文档的治疗结论。",
        documents,
    )

    self.assertEqual(
        [item["id"] for item in matched],
        ["doc-maturi", "doc-ozsaygili", "doc-deng"],
    )


def test_ambiguous_two_character_chinese_alias_requires_title_year(self):
    documents = [
        {"id": "doc-2023", "title": "李明2023 眼科进展.pdf"},
        {"id": "doc-2024", "title": "李明2024 眼科进展.pdf"},
    ]

    ambiguous = main_module._documents_named_in_question(
        "李明的研究结论是什么？", documents
    )
    disambiguated = main_module._documents_named_in_question(
        "李明2024的研究结论是什么？", documents
    )

    self.assertEqual(ambiguous, [])
    self.assertEqual([item["id"] for item in disambiguated], ["doc-2024"])
```

- [ ] **步骤 2：增加正式查询只调用一次并转发三篇文档的测试**

```python
def test_three_named_documents_forward_all_lightrag_source_ids(self):
    store = ProductStore(self.db_path)
    for document_id, title in (
        ("doc-maturi", "Maturi RK. JAMA Ophthalmol. 2018.pdf"),
        ("doc-ozsaygili", "Ozsaygılı C. Int Ophthalmol. 2024.pdf"),
        ("doc-deng", "邓爱萍2023.9 眼科新进展.pdf"),
    ):
        store.record_document(
            "kb-a", document_id, title, f"C:/uploads/{document_id}.pdf", "indexed"
        )

    response = self.client.post(
        "/v1/knowledge-bases/kb-a/query",
        json={
            "question": "比较 Maturi、Ozsaygılı 和邓爱萍三篇文档的治疗结论。",
            "mode": "mix",
        },
    )

    self.assertEqual(response.status_code, 200, response.text)
    self.assertEqual(
        self.fake_client.last_query_data_call["document_ids"],
        ["doc-maturi.pdf", "doc-ozsaygili.pdf", "doc-deng.pdf"],
    )
    self.assertEqual(self.fake_client.query_data_calls, 1)
```

- [ ] **步骤 3：运行新增测试，确认红灯原因正确**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_product_api_persistence.py -k "three_character_chinese_author or ambiguous_two_character_chinese_alias or three_named_documents" -q
```

预期：三字作者和三文档转发测试因 `邓爱萍` 未命中而失败；不能接受导入错误、
fixture 错误等非目标失败。

- [ ] **步骤 4：用有序聚合替换完整标题命中后的提前返回**

在 `_documents_named_in_question()` 附近增加小型标题拆分 helper。核心数据结构和
判断如下；必须保留当前已有的通用词集合，不写入任何验收作者或文件名：

```python
def _document_title_parts(title: str) -> tuple[str, set[str], set[str], set[str]]:
    stem = Path(str(title or "")).stem.casefold()
    normalized = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", stem)
    latin = {
        token
        for token in re.findall(r"[a-z0-9]{4,}", stem)
        if not token.isdigit()
    }
    han = set(re.findall(r"[\u4e00-\u9fff]+", stem))
    years = set(re.findall(r"(?<!\d)(?:19|20)\d{2}(?!\d)", stem))
    return normalized, latin, han, years
```

`_documents_named_in_question()` 必须：

1. 一次准备所有文档的完整标题、别名和年份；
2. 统计每个别名属于哪些文档；
3. 完整标题直接命中，但不提前返回；
4. 三字及以上汉字或非通用拉丁 token 只有唯一时可单独命中；
5. 两字汉字或共享别名必须由同标题年份消歧；
6. 按输入文档顺序返回并去重。

- [ ] **步骤 5：运行相邻匹配和正式路由测试**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_product_api_persistence.py -k "named_document or named_table or three_character_chinese_author or ambiguous_two_character_chinese_alias or three_named_documents" -q
```

预期：全部通过，完整标题仍只选择目标论文，正式查询仍只有一次上游调用。

- [ ] **步骤 6：提交产品文档识别修复**

```powershell
git add apps/api/rag_fusion_api/main.py tests/test_product_api_persistence.py
git commit -m "fix: resolve all named query documents"
```

## 任务 2：在普通数字校验前规范化等价日期

**文件：**

- 修改 `tests/test_evidence_binding.py`
- 修改 `lightrag/evidence_binding.py`

- [ ] **步骤 1：增加 Q1 最小回归和错误日期反例**

```python
def test_fact_validation_accepts_equivalent_chinese_and_dotted_dates():
    chunks, catalog = assign_evidence_ids([{
        "chunk_id": "resume-first-job",
        "reference_id": "1",
        "file_path": "resume.docx",
        "content": "2012.09-2015.08 南京仁齐制药有限公司，负责市场推广。",
    }])
    result = validate_answer_bindings(
        "第一份工作是南京仁齐制药有限公司，时间为2012年9月至2015年8月 [E1]。",
        catalog,
        evidence_chunks=chunks,
        question="蔡峰第一份工作、时间和职责是什么？",
    )
    assert result["status"] == "valid"
    assert result["fact_validation_errors"] == []


def test_fact_validation_rejects_changed_canonical_date():
    chunks, catalog = assign_evidence_ids([{
        "chunk_id": "resume-first-job",
        "reference_id": "1",
        "file_path": "resume.docx",
        "content": "2012.09-2015.08 南京仁齐制药有限公司。",
    }])
    result = validate_answer_bindings(
        "任职时间为2012年10月至2015年8月 [E1]。",
        catalog,
        evidence_chunks=chunks,
        question="任职时间是什么？",
    )
    assert result["status"] == "invalid"
    assert any(
        item["type"] == "unsupported_date" and item["value"] == "2012年10月"
        for item in result["fact_validation_errors"]
    )
```

- [ ] **步骤 2：运行测试并确认正确红灯**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_evidence_binding.py -k "equivalent_chinese_and_dotted_dates or changed_canonical_date" -q
```

预期：等价日期因数字形式不同失败；错误日期虽然可能被普通数字拒绝，但没有
`unsupported_date`。

- [ ] **步骤 3：实现日期 span 和规范值 helper**

```python
_DATE_RE = re.compile(
    r"(?<!\d)(?P<year>(?:19|20)\d{2})"
    r"(?:\s*(?:[./-]\s*|年\s*)(?P<month>0?[1-9]|1[0-2])\s*月?)?"
    r"(?!\d)"
)


def _date_spans(text: str) -> list[tuple[int, int, tuple[int, int | None], str]]:
    spans = []
    for match in _DATE_RE.finditer(str(text or "")):
        month = match.group("month")
        spans.append((
            match.start(),
            match.end(),
            (int(match.group("year")), int(month) if month else None),
            match.group(0),
        ))
    return spans


def _remove_text_spans(text: str, spans: list[tuple[int, int]]) -> str:
    chars = list(text)
    for start, end in spans:
        chars[start:end] = " " * (end - start)
    return "".join(chars)
```

在 `_validate_cited_facts()` 中先比较答案日期与引用证据日期：

- 等价日期记录其答案 span，普通数字/单位提取改用移除这些 span 后的文本；
- 不等价日期追加 `unsupported_date`，保留 `evidence_ids`；
- 证据侧数字提取不变；
- 问题中的数字不能替代引用证据对日期的支持。

- [ ] **步骤 4：运行日期及现有数字/精度测试**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_evidence_binding.py -k "date or numeric or precision or changed_sign" -q
```

预期：等价日期通过；错误年月、错误符号、错误精度和普通不支持数字仍失败。

- [ ] **步骤 5：提交日期修复**

```powershell
git add lightrag/evidence_binding.py tests/test_evidence_binding.py
git commit -m "fix: validate equivalent date notation"
```

## 任务 3：归一化表格脚注，同时保留严格列角色

**文件：**

- 修改 `tests/test_evidence_binding.py`
- 修改 `lightrag/evidence_binding.py`

- [ ] **步骤 1：增加 Q3 噪声表头正例和真实换列反例**

```python
def _noisy_table_three_chunks():
    return assign_evidence_ids([{
        "chunk_id": "table-3",
        "reference_id": "1",
        "file_path": "maturi.pdf",
        "content": (
            "<table><tr><td>Outcome</td>"
            "<td>Dexamethasone + Ranibizumaba</td>"
            "<td>Sham Treatment + Ranibizumabb</td>"
            "<td>Adjusted Difference</td></tr>"
            "<tr><td>Mean (SD) letter score change at 24 wkf</td>"
            "<td>2.7 (9.8)</td><td>3.0 (7.1)</td><td>-0.3</td></tr></table>"
        ),
    }])


def test_fact_validation_accepts_noisy_footnote_table_headers_and_unit():
    chunks, catalog = _noisy_table_three_chunks()
    result = validate_answer_bindings(
        (
            "At 24 wk, Dexamethasone + Ranibizumab was 2.7 (9.8), "
            "and Sham Treatment + Ranibizumab was 3.0 (7.1) [E1]."
        ),
        catalog,
        evidence_chunks=chunks,
        question="What were the two groups' Mean (SD) letter score changes at 24 wk?",
    )
    assert result["status"] == "valid"
    assert result["fact_validation_errors"] == []


def test_fact_validation_still_rejects_noisy_table_column_swap():
    chunks, catalog = _noisy_table_three_chunks()
    result = validate_answer_bindings(
        (
            "Dexamethasone + Ranibizumab was 3.0 (7.1), and "
            "Sham Treatment + Ranibizumab was 2.7 (9.8) [E1]."
        ),
        catalog,
        evidence_chunks=chunks,
        question="Compare both treatment groups.",
    )
    assert result["status"] == "invalid"
    assert any(
        item["type"] == "structured_table_role_mismatch"
        for item in result["fact_validation_errors"]
    )
```

现有 adjusted-difference 测试保持原样，作为第三个反例。

- [ ] **步骤 2：运行测试并确认正确答案当前被误拒绝**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_evidence_binding.py -k "noisy_footnote_table or noisy_table_column_swap or adjusted_difference" -q
```

预期：正确组合句因表头/`24 wkf` 失败；换列和 adjusted difference 继续无效。

- [ ] **步骤 3：允许已知单位后单个脚注字母**

修改 `_NUMBER_WITH_UNIT_RE` 和 `_UNIT_TOKEN_RE`，保持 `unit` 命名组不包含脚注：

```python
r"(?P<unit>%|％|μm|µm|mm|cm|km|mg|kg|μg|µg|ng|"
r"ml|ms|min|hours?|hrs?|days?|weeks?|wks?|months?|years?|letters?|points?)"
r"(?P<footnote>[a-z])?(?![A-Za-z])"
```

这样 `_normalize_unit(match.group("unit"))` 会把 `wkf` 作为 `wk` 处理，但未知
单位仍不能通过。

- [ ] **步骤 4：按规范化表头位置切分各组数值子句**

增加 sibling 脚注根和表头规范化 helper：

```python
def _header_footnote_roots(headers: list[str]) -> set[str]:
    tokens = [
        token
        for header in headers
        for token in re.findall(r"[a-z]{3,}", unescape(header).casefold())
    ]
    roots: dict[str, set[str]] = {}
    for token in tokens:
        roots.setdefault(token[:-1], set()).add(token[-1])
    return {root for root, suffixes in roots.items() if len(suffixes) > 1}


def _canonical_table_label(value: str, footnote_roots: set[str]) -> str:
    text = re.sub(
        r"<sup\b[^>]*>.*?</sup>", "", str(value or ""),
        flags=re.IGNORECASE | re.DOTALL,
    )
    tokens = re.findall(r"[a-z0-9\u4e00-\u9fff]+", unescape(text).casefold())
    return "".join(
        token[:-1] if token[:-1] in footnote_roots else token
        for token in tokens
    )
```

替换 `_structured_role_error()` 中当前 `mentioned_headers` 分支：

1. 使用同一组 `footnote_roots` 规范化证据表头和答案；
2. 只有规范化后在表头数组中唯一、且在答案中唯一出现的表头才参与判断；
3. 按答案位置排序，从当前表头截到下一个表头，形成该组的值子句；
4. 该子句包含其他列单元格且不包含本列单元格时才返回换列错误；
5. 当前“组值不能替代 derived/adjusted difference”的第二分支不改。

- [ ] **步骤 5：运行全部表格、单位、精度和差值保护测试**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_evidence_binding.py -k "table or unit or precision or adjusted_difference" -q
```

预期：噪声正例通过，换列、错误单位、错误精度和 adjusted difference 反例失败。

- [ ] **步骤 6：提交表格修复**

```powershell
git add lightrag/evidence_binding.py tests/test_evidence_binding.py
git commit -m "fix: normalize table footnote annotations"
```

## 任务 4：均衡显式多文档最终上下文并记录覆盖率

**文件：**

- 修改 `tests/test_evidence_binding.py`
- 修改 `lightrag/evidence_binding.py`
- 修改 `lightrag/utils.py`
- 修改 `lightrag/operate.py`

- [ ] **步骤 1：增加候选扩展、文档预留和覆盖率纯函数测试**

```python
def test_multi_document_binding_expands_candidates_and_reserves_each_source():
    chunks = [
        {"chunk_id": "a-1", "file_path": "a.pdf", "content": "best A"},
        {"chunk_id": "a-2", "file_path": "a.pdf", "content": "second A"},
        {"chunk_id": "b-1", "file_path": "b.pdf", "content": "best B"},
    ]
    assert scoped_binding_candidate_top_k(
        2, "chunk_bindings", ["a.pdf", "b.pdf"]
    ) == 4
    assert [
        item["chunk_id"]
        for item in select_scoped_binding_chunks(chunks, ["a.pdf", "b.pdf"], 2)
    ] == ["a-1", "b-1"]
    assert build_document_coverage(
        [chunks[0], chunks[2]], ["a.pdf", "b.pdf"]
    ) == {
        "requested": ["a.pdf", "b.pdf"],
        "matched": ["a.pdf", "b.pdf"],
        "missing": [],
        "status": "complete",
    }


def test_single_document_binding_keeps_existing_candidate_limit_and_order():
    chunks = [
        {"chunk_id": "a-2", "file_path": "a.pdf"},
        {"chunk_id": "a-1", "file_path": "a.pdf"},
    ]
    assert scoped_binding_candidate_top_k(1, "chunk_bindings", ["a.pdf"]) == 1
    assert select_scoped_binding_chunks(chunks, ["a.pdf"], 1) == chunks[:1]


def test_document_coverage_reports_missing_source_after_final_truncation():
    assert build_document_coverage(
        [{"chunk_id": "a-1", "file_path": "A.PDF"}],
        ["a.pdf", "b.pdf"],
    ) == {
        "requested": ["a.pdf", "b.pdf"],
        "matched": ["a.pdf"],
        "missing": ["b.pdf"],
        "status": "incomplete",
    }
```

- [ ] **步骤 2：运行纯函数测试，确认因函数不存在而红灯**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_evidence_binding.py -k "expands_candidates or existing_candidate_limit or coverage_reports_missing" -q
```

- [ ] **步骤 3：在 `evidence_binding.py` 实现四个最小 helper**

实现以下职责，复用现有 `_normalized_source_id()`：

```python
def _ordered_document_ids(document_ids: list[str] | None) -> list[tuple[str, str]]:
    ordered = []
    seen = set()
    for value in document_ids or []:
        original = str(value or "").strip()
        normalized = _normalized_source_id(original)
        if normalized and normalized not in seen:
            seen.add(normalized)
            ordered.append((original, normalized))
    return ordered


def is_multi_document_binding(
    citation_mode: str, document_ids: list[str] | None
) -> bool:
    return (
        citation_mode == CHUNK_BINDING_MODE
        and len(_ordered_document_ids(document_ids)) > 1
    )


def scoped_binding_candidate_top_k(
    base_top_k: int,
    citation_mode: str,
    document_ids: list[str] | None,
) -> int:
    count = len(_ordered_document_ids(document_ids))
    if citation_mode == CHUNK_BINDING_MODE and count > 1:
        return base_top_k * count
    return base_top_k


def select_scoped_binding_chunks(
    chunks: list[dict],
    document_ids: list[str] | None,
    limit: int | None,
) -> list[dict]:
    requested = _ordered_document_ids(document_ids)
    if len(requested) <= 1:
        return chunks[:limit] if limit and limit > 0 else list(chunks)

    first_by_source = {}
    for chunk in chunks:
        source = _normalized_source_id(chunk.get("file_path"))
        first_by_source.setdefault(source, chunk)
    selected = [
        first_by_source[source]
        for _, source in requested
        if source in first_by_source
    ]
    selected_ids = {
        str(chunk.get("chunk_id") or chunk.get("id") or id(chunk))
        for chunk in selected
    }
    selected.extend(
        chunk
        for chunk in chunks
        if str(chunk.get("chunk_id") or chunk.get("id") or id(chunk))
        not in selected_ids
    )
    return selected[:limit] if limit and limit > 0 else selected


def build_document_coverage(
    chunks: list[dict], document_ids: list[str] | None
) -> dict[str, object]:
    requested = _ordered_document_ids(document_ids)
    if not requested:
        return {}
    present = {
        _normalized_source_id(chunk.get("file_path")) for chunk in chunks
    }
    matched = [
        original for original, normalized in requested if normalized in present
    ]
    missing = [
        original for original, normalized in requested if normalized not in present
    ]
    return {
        "requested": [original for original, _ in requested],
        "matched": matched,
        "missing": missing,
        "status": "incomplete" if missing else "complete",
    }
```

具体不变量：

- document ID 先按规范化 basename 去重，保留请求顺序；
- 只有 v18 binding 模式且文档数大于 1 时扩大候选；
- 预留阶段每篇文档只取当前顺序中的第一个 chunk；
- 填充阶段继续使用原全局顺序并按 `chunk_id` 去重；
- `matched` 和 `missing` 使用原请求字符串，匹配大小写不敏感。

- [ ] **步骤 4：只在 `_get_vector_context()` 扩大向量候选**

```python
base_top_k = query_param.chunk_top_k or query_param.top_k
search_top_k = scoped_binding_candidate_top_k(
    base_top_k,
    query_param.citation_mode,
    query_param.document_ids,
)
```

该函数同时服务 KG/mix 的向量分支和 naive 查询；实体/关系 top-k 不改。

- [ ] **步骤 5：在 `process_chunks_unified()` 的既有边界执行预留**

```python
balance_documents = is_multi_document_binding(
    query_param.citation_mode, query_param.document_ids
)
```

- 启用均衡时，rerank 的 `top_n` 使用完整范围候选数量；
- 现有最低 rerank 分数过滤之后，调用
  `select_scoped_binding_chunks(unique_chunks, query_param.document_ids, query_param.chunk_top_k)`；
- 未启用均衡时保留当前 `unique_chunks[:chunk_top_k]`；
- token 截断顺序和实现不改。

- [ ] **步骤 6：token 截断后写入覆盖率，并防止答案校验覆盖 metadata**

在 `_build_context_str()` 中使用最终 `truncated_chunks`，在 `naive_query()` 中
使用最终 `processed_chunks_with_ref_ids` 计算覆盖率。空最终上下文也必须在现有空
raw data 上写入同一覆盖结果。

把 `attach_answer_bindings()` 从替换整个 dict 改为更新现有 dict：

```python
binding_metadata = metadata.setdefault("evidence_binding", {})
binding_metadata.update({
    "version": CHUNK_BINDING_VERSION,
    "status": validation["status"],
    "invalid_evidence_ids": validation["invalid_evidence_ids"],
    "uncited_segments": validation["uncited_segments"],
    "fact_validation_errors": validation.get("fact_validation_errors", []),
})
```

这样 `context_fingerprint` 和 `document_coverage` 不会在答案校验时丢失。

- [ ] **步骤 7：运行覆盖、范围和上下文测试**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_evidence_binding.py -k "document_scope or document_binding or document_coverage or kg_context or naive_query_exposes" -q
```

预期：多文档覆盖测试通过，单文档和无范围顺序不变。

- [ ] **步骤 8：提交多文档选择链路**

```powershell
git add lightrag/evidence_binding.py lightrag/utils.py lightrag/operate.py tests/test_evidence_binding.py
git commit -m "fix: preserve scoped document coverage"
```

## 任务 5：覆盖不完整时在模型调用前拒答，并修复诊断一致性

**文件：**

- 修改 `tests/test_evidence_binding.py`
- 新建 `tests/test_aquery_data_param_copy.py`
- 修改 `tests/api/routes/test_query_include_retrieval_data.py`
- 修改 `lightrag/operate.py`
- 修改 `lightrag/lightrag.py`
- 修改 `lightrag/api/routers/query_routes.py`

- [ ] **步骤 1：增加缺文档时零模型调用测试**

```python
@pytest.mark.offline
def test_incomplete_document_coverage_fails_before_answer_model_call():
    model_calls = []

    async def query_model(*args, **kwargs):
        model_calls.append((args, kwargs))
        return "Partial answer [E1]."

    result = asyncio.run(naive_query(
        "compare both documents",
        _FakeChunksVDB([{
            "chunk_id": "a-1",
            "file_path": "a.pdf",
            "content": "Only document A was retrieved.",
        }]),
        QueryParam(
            mode="naive",
            chunk_top_k=2,
            enable_rerank=False,
            citation_mode="chunk_bindings",
            document_ids=["a.pdf", "b.pdf"],
        ),
        _query_config(query_model),
    ))

    assert result.content == INSUFFICIENT_EVIDENCE_RESPONSE
    assert model_calls == []
    binding = result.raw_data["metadata"]["evidence_binding"]
    assert binding["status"] == "insufficient"
    assert binding["document_coverage"]["missing"] == ["b.pdf"]
    assert result.raw_data["data"]["evidence_bindings"] == []
```

- [ ] **步骤 2：增加 `aquery_data()` 四字段复制测试**

新建 `tests/test_aquery_data_param_copy.py`，用 `LightRAG.__new__(LightRAG)` 和
monkeypatch 的 `kg_query` 捕获内部 `QueryParam`，断言：

```python
assert copied.only_need_context is True
assert copied.answer_query == "original question"
assert copied.document_ids == ["a.pdf", "b.pdf"]
assert copied.citation_mode == "chunk_bindings"
assert copied.include_references is True
```

测试不得启动 API 或调用模型。

- [ ] **步骤 3：增加 `/query` 覆盖字段测试**

在路由测试 `FakeRag` 的 `metadata.evidence_binding` 中加入：

```python
"document_coverage": {
    "requested": ["a.pdf", "b.pdf"],
    "matched": ["a.pdf", "b.pdf"],
    "missing": [],
    "status": "complete",
},
```

断言响应 `body["document_coverage"]` 与其完全相等。

- [ ] **步骤 4：运行三类新增测试并确认红灯**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_evidence_binding.py tests\test_aquery_data_param_copy.py tests\api\routes\test_query_include_retrieval_data.py -k "incomplete_document_coverage or preserves_scope_binding or document_coverage" -q
```

预期：当前会调用答案模型、内部参数缺四个字段、API 响应缺覆盖字段。

- [ ] **步骤 5：在 KG 和 naive 共用同一覆盖失败判断**

在 `operate.py` 增加：

```python
def _has_incomplete_document_coverage(raw_data: dict) -> bool:
    coverage = (
        raw_data.get("metadata", {})
        .get("evidence_binding", {})
        .get("document_coverage", {})
    )
    return coverage.get("status") == "incomplete"


def _mark_document_coverage_insufficient(raw_data: dict) -> None:
    binding = raw_data.setdefault("metadata", {}).setdefault("evidence_binding", {})
    binding["status"] = "insufficient"
    binding["invalid_evidence_ids"] = []
    binding["uncited_segments"] = []
    binding["fact_validation_errors"] = []
    raw_data.setdefault("data", {})["evidence_bindings"] = []
```

KG 和 naive 都必须先保留 `only_need_context` 返回，再在 prompt/cache/model 之前
检查覆盖率并返回 `INSUFFICIENT_EVIDENCE`。该分支不允许调用纠正模型或写答案
cache。

- [ ] **步骤 6：在 `aquery_data()` 复制遗漏字段**

```python
answer_query=param.answer_query,
document_ids=list(param.document_ids),
include_references=param.include_references,
citation_mode=param.citation_mode,
```

- [ ] **步骤 7：在 `/query` 返回可选覆盖字段**

`QueryResponse` 增加：

```python
document_coverage: Optional[Dict[str, Any]] = Field(default=None)
```

chunk-binding 模式从 `binding_metadata` 读取，并在两个非流式响应构造分支原样
返回。版本继续是 v18。

- [ ] **步骤 8：运行完整聚焦测试**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_evidence_binding.py tests\test_aquery_data_param_copy.py tests\api\routes\test_query_include_retrieval_data.py -q
```

预期：全部通过；缺文档为零模型调用，context-only 仍返回诊断数据。

- [ ] **步骤 9：提交拒答与诊断修复**

```powershell
git add lightrag/operate.py lightrag/lightrag.py lightrag/api/routers/query_routes.py tests/test_evidence_binding.py tests/test_aquery_data_param_copy.py tests/api/routes/test_query_include_retrieval_data.py
git commit -m "fix: fail closed on incomplete document coverage"
```

## 任务 6：产品透传覆盖诊断并完成系统验证

**文件：**

- 修改 `tests/test_lightrag_client_mapping.py`
- 修改 `tests/test_product_api_persistence.py`
- 修改 `apps/api/rag_fusion_api/main.py`
- 只验证两个仓库和 `apps/web`

- [ ] **步骤 1：增加 HTTP client 与产品 debug 透传测试**

在 `test_lightrag_client_mapping.py` 的 fake `/query` 返回中加入完整覆盖对象，断言：

```python
assert result.raw["answer"]["document_coverage"]["status"] == "complete"
```

产品 fake client 增加 `self.document_coverage = {}`，并通过
`raw["answer"]["document_coverage"]` 传入现有 `QueryResponse` 测试 helper。
在三文档路由测试中设置：

```python
self.fake_client.document_coverage = {
    "requested": ["doc-maturi.pdf", "doc-ozsaygili.pdf", "doc-deng.pdf"],
    "matched": ["doc-maturi.pdf", "doc-ozsaygili.pdf"],
    "missing": ["doc-deng.pdf"],
    "status": "incomplete",
}
```

断言该对象出现在 `raw.evidence_binding_validation.document_coverage`，且上游
`insufficient` 时产品 citations 为空。

- [ ] **步骤 2：运行测试，确认只缺产品 debug 字段**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_lightrag_client_mapping.py tests\test_product_api_persistence.py -k "document_coverage or three_named_documents" -q
```

- [ ] **步骤 3：只在产品绑定诊断中增加覆盖字段**

```python
document_coverage = answer_raw.get("document_coverage") or {}
```

写入：

```python
"document_coverage": document_coverage,
```

不得用它生成答案、追加 citations 或绕过既有 v18/status/E 编号检查。

- [ ] **步骤 4：运行产品聚焦测试并提交**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_lightrag_client_mapping.py tests\test_product_api_persistence.py -q
git add apps/api/rag_fusion_api/main.py tests/test_lightrag_client_mapping.py tests/test_product_api_persistence.py
git commit -m "fix: expose document coverage diagnostics"
```

- [ ] **步骤 5：在不动验收环境的前提下执行仓库全量验证**

LightRAG 仓库：

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_evidence_binding.py tests\test_aquery_data_param_copy.py tests\api\routes\test_query_include_retrieval_data.py -q
.\.venv\Scripts\python.exe -m pytest tests -m "not integration and not requires_api" -q
git diff --check
git status --short
```

产品仓库：

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q
Push-Location apps\web
npm test
npm run build
Pop-Location
git diff --check
git status --short
```

所有命令必须退出码为 0。不得暂存既有未跟踪 PRD、根目录 `package.json`、runtime
备份和损坏的 LightRAG 虚拟环境。

- [ ] **步骤 6：复核架构不变量**

```powershell
rg -n "_compose_asset_grounded_answer|_compose_table_row_answer|_bind_partial_answer_evidence" J:\IP\codex\本地RAG\rag-fusion-platform\apps\api\rag_fusion_api\main.py
rg -n "CHUNK_BINDING_VERSION" J:\IP\codex\本地RAG\upstream\LightRAG\lightrag\evidence_binding.py
```

确认没有新增遗留产品答案 helper 调用点，绑定版本仍是 `chunk-bindings-v18`。

- [ ] **步骤 7：仓库测试通过后才重启隔离验收服务**

只使用：

- `runtime/full-system-acceptance-20260717/start-acceptance-api.ps1`
- 对应隔离 SQLite 和 `lightrag-workspaces`

不得指向普通开发数据库或工作区。分别验证：

- Q1：中文日期等价格式通过，绑定到第一份工作 chunk；
- Q3：两组精确值在同一答案中通过，覆盖状态完整，来源弹窗定位 Table 3；
- Q5：三篇 source filename 全部 requested/matched；若任一缺失，必须列出缺失文件
  并拒答，不能返回部分比较答案。

Q1、Q3、Q5 各连续执行 5 次，共 15 次，全部满足相同的绑定和覆盖断言。新结果
保存到新文件，不覆盖 2026-07-17 原始证据，不重新生成截图。

- [ ] **步骤 8：真实验收后更新交接记录**

新增 `runtime/retrieval-hardening-verification-20260720.json`，并更新
`handoff/CURRENT_PRODUCT_HANDOFF.md`，记录确切 commit、测试数量、端口、输出路径
和仍存在的问题。文档独立提交：

```powershell
git add handoff/CURRENT_PRODUCT_HANDOFF.md runtime/retrieval-hardening-verification-20260720.json
git commit -m "docs: record retrieval hardening verification"
```

## 任务 7：消除隔离验收暴露的事实校验误判

**文件：**

- 修改 `J:/IP/codex/本地RAG/upstream/LightRAG/tests/test_evidence_binding.py`
- 修改 `J:/IP/codex/本地RAG/upstream/LightRAG/lightrag/evidence_binding.py`

本任务只修复 Q5 稳定性诊断已经复现的两个校验误判，不修改检索、rerank、生成、
引用协议、超时或产品层代码。

- [ ] **步骤 1：增加问题年份标签回归并确认红灯**

增加两个测试：问题和答案都使用 `Maturi 2018`、证据只支持正文事实时，`2018`
可作为问题提供的文档标签；答案擅自改成 `Maturi 2019` 时仍返回
`unsupported_date`。运行两个测试，确认前者因 `unsupported_date` 失败、后者保持
失败保护。

- [ ] **步骤 2：最小复用问题日期并确认绿灯**

在 `_validate_cited_facts()` 中只计算一次问题日期的规范值，并传给
`_validate_dates()`。答案日期仅在与引用证据或问题中的规范日期完全相同时通过；
不同年份或月份不得放行。运行现有日期测试和新增测试，确认全部通过。

- [ ] **步骤 3：增加无关表格行碰撞回归并确认红灯**

构造答案包含 `Maturi 2018`、另一表格行标签为 `F` 且单元格为 `2.089 0` 的最小
fixture。确认当前实现把 `2.089 0` 舍入为 `2 0` 后与年份中的 `20` 碰撞，错误返回
`structured_precision_conflict`。

- [ ] **步骤 4：只对相关指标行执行精度冲突检查**

给 `_structured_precision_error()` 传入问题。表格行标签必须完整出现在问题/答案，
或至少有两个长度不小于 2 的标签词同时出现，才允许该行参与精度冲突判断。单字母
OCR 行和仅有一个泛化词重合的无关行跳过。现有 `CST Mean (SD) score` 的真实精度
冲突仍应命中。

- [ ] **步骤 5：验证严格校验没有退化**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_evidence_binding.py -k "date or precision or table or unit or adjusted_difference" -q
.\.venv\Scripts\python.exe -m pytest tests\test_evidence_binding.py tests\test_aquery_data_param_copy.py tests\api\routes\test_query_include_retrieval_data.py -q
git diff --check
```

除新增合法样例外，改年、真实舍入、换列、错误单位和 adjusted difference 误用的测试
必须继续失败。全部通过后单独提交 LightRAG 修改，再进入任务 6 的产品全量和隔离验收。
