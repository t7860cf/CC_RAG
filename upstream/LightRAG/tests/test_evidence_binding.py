import asyncio

import pytest

from lightrag import evidence_binding as binding_module
from lightrag import operate as operate_module
from lightrag.base import QueryContextResult
from lightrag.evidence_binding import (
    CHUNK_BINDING_INSTRUCTIONS,
    INSUFFICIENT_EVIDENCE_RESPONSE,
    assign_evidence_ids,
    build_binding_correction_prompt,
    evidence_context_fingerprint,
    format_evidence_content,
    normalize_answer_bindings,
    validate_answer_bindings,
)
from lightrag.base import QueryParam
from lightrag.operate import _build_context_str, naive_query


def _same_file_chunks() -> list[dict]:
    return [
        {
            "chunk_id": "chunk-a",
            "reference_id": "1",
            "file_path": "document.pdf",
            "content": "First supported fact.",
        },
        {
            "chunk_id": "chunk-b",
            "reference_id": "1",
            "file_path": "document.pdf",
            "content": "Second supported fact.",
        },
    ]


def test_assigns_distinct_evidence_ids_to_same_file_chunks():
    chunks, catalog = assign_evidence_ids(_same_file_chunks())

    assert [chunk["evidence_id"] for chunk in chunks] == ["E1", "E2"]
    assert [item["evidence_id"] for item in catalog] == ["E1", "E2"]
    assert [item["chunk_id"] for item in catalog] == ["chunk-a", "chunk-b"]
    assert [item["reference_id"] for item in catalog] == ["1", "1"]


def test_context_fingerprint_covers_order_chunk_id_and_content():
    chunks = _same_file_chunks()

    original = evidence_context_fingerprint(chunks)
    reordered = evidence_context_fingerprint(list(reversed(chunks)))
    changed_id = evidence_context_fingerprint(
        [{**chunks[0], "chunk_id": "chunk-x"}, chunks[1]]
    )
    changed_content = evidence_context_fingerprint(
        [{**chunks[0], "content": "Changed fact."}, chunks[1]]
    )

    assert len({original, reordered, changed_id, changed_content}) == 4


def test_multi_document_binding_expands_candidates_and_reserves_each_source():
    chunks = [
        {"chunk_id": "a-1", "file_path": "a.pdf", "content": "best A"},
        {"chunk_id": "a-2", "file_path": "a.pdf", "content": "second A"},
        {"chunk_id": "b-1", "file_path": "b.pdf", "content": "best B"},
    ]

    assert binding_module.scoped_binding_candidate_top_k(
        2, "chunk_bindings", ["a.pdf", "b.pdf"]
    ) == 4
    assert [
        item["chunk_id"]
        for item in binding_module.select_scoped_binding_chunks(
            chunks, ["a.pdf", "b.pdf"], 2
        )
    ] == ["a-1", "b-1"]
    assert binding_module.build_document_coverage(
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

    assert binding_module.scoped_binding_candidate_top_k(
        1, "chunk_bindings", ["a.pdf"]
    ) == 1
    assert binding_module.select_scoped_binding_chunks(
        chunks, ["a.pdf"], 1
    ) == chunks[:1]


def test_document_coverage_reports_missing_source_after_final_truncation():
    assert binding_module.build_document_coverage(
        [{"chunk_id": "a-1", "file_path": "A.PDF"}],
        ["a.pdf", "b.pdf"],
    ) == {
        "requested": ["a.pdf", "b.pdf"],
        "matched": ["a.pdf"],
        "missing": ["b.pdf"],
        "status": "incomplete",
    }


def test_formats_html_table_with_explicit_column_value_pairs():
    content = (
        'Before <table id="table-a" format="html">'
        "<tr><td>Metric</td><td>Group A</td><td>Group B</td><td>P value</td></tr>"
        "<tr><td>Score</td><td>66 (13.4)</td><td>66 (15.1)</td><td>NA</td></tr>"
        "</table> After"
    )

    formatted = format_evidence_content(content)

    assert "Columns: C1=Metric | C2=Group A | C3=Group B | C4=P value" in formatted
    assert "Row 1: C1=Score | C2=66 (13.4) | C3=66 (15.1) | C4=NA" in formatted
    assert "Before" in formatted
    assert "After" in formatted


def test_formats_json_table_and_leaves_plain_text_unchanged():
    table = '<table format="json">[["Metric","Value"],["Accuracy","98%"]]</table>'

    formatted = format_evidence_content(table)

    assert "Columns: C1=Metric | C2=Value" in formatted
    assert "Row 1: C1=Accuracy | C2=98%" in formatted
    assert format_evidence_content("plain paragraph") == "plain paragraph"


def test_validates_only_catalog_ids_and_reports_unknown_markers():
    _, catalog = assign_evidence_ids(_same_file_chunks())

    result = validate_answer_bindings(
        "Second fact [E2]. Repeated [E2]. Unsupported [E9].",
        catalog,
    )

    assert result["status"] == "invalid"
    assert result["invalid_evidence_ids"] == ["E9"]
    assert result["bindings"] == [catalog[1]]


def test_valid_bindings_preserve_first_use_order():
    _, catalog = assign_evidence_ids(_same_file_chunks())

    result = validate_answer_bindings("Second [E2], then first [E1].", catalog)

    assert result["status"] == "valid"
    assert result["invalid_evidence_ids"] == []
    assert [item["evidence_id"] for item in result["bindings"]] == ["E2", "E1"]


def _fact_validation_chunks() -> tuple[list[dict], list[dict]]:
    chunks = [
        {
            "chunk_id": "chunk-prose",
            "reference_id": "1",
            "file_path": "study.pdf",
            "content": (
                "The CST change was -52 μm. The mean scores were "
                "66 (13) for Group A and 66 (15) for Group B."
            ),
        },
        {
            "chunk_id": "chunk-table",
            "reference_id": "1",
            "file_path": "study.pdf",
            "content": (
                '<table format="html">'
                "<tr><td>Metric</td><td>Group A</td><td>Group B</td></tr>"
                "<tr><td>CST Mean (SD) score</td><td>66 (13.4)</td>"
                "<td>66 (15.1)</td></tr>"
                "</table>"
            ),
        },
    ]
    return assign_evidence_ids(chunks)


def test_fact_validation_rejects_unsupported_technical_term():
    chunks, catalog = _fact_validation_chunks()

    result = validate_answer_bindings(
        "The CRT change was -52 μm [E1].",
        catalog,
        evidence_chunks=chunks,
        question="What was the CST change?",
    )

    assert result["status"] == "invalid"
    assert result["fact_validation_errors"] == [
        {
            "type": "unsupported_technical_term",
            "value": "CRT",
            "evidence_ids": ["E1"],
        }
    ]


def test_fact_validation_prefers_exact_table_precision_over_rounded_prose():
    chunks, catalog = _fact_validation_chunks()

    result = validate_answer_bindings(
        "Group A had a mean score of 66 (13) [E1].",
        catalog,
        evidence_chunks=chunks,
        question="What was the mean score?",
    )

    assert result["status"] == "invalid"
    assert result["fact_validation_errors"] == [
        {
            "type": "structured_precision_conflict",
            "value": "66 (13)",
            "preferred_value": "66 (13.4)",
            "evidence_ids": ["E1"],
        }
    ]


def test_fact_validation_rejects_changed_sign_or_unit():
    chunks, catalog = _fact_validation_chunks()

    result = validate_answer_bindings(
        "The CST change was 52 mm [E1].",
        catalog,
        evidence_chunks=chunks,
        question="What was the CST change?",
    )

    assert result["status"] == "invalid"
    assert {item["type"] for item in result["fact_validation_errors"]} == {
        "unsupported_numeric_value",
        "unsupported_numeric_unit",
    }


def test_fact_validation_rejects_explicit_table_column_swap():
    chunks, catalog = _fact_validation_chunks()

    result = validate_answer_bindings(
        "Group A had a mean score of 66 (15.1) [E2].",
        catalog,
        evidence_chunks=chunks,
        question="Compare Group A and Group B.",
    )

    assert result["status"] == "invalid"
    assert result["fact_validation_errors"] == [
        {
            "type": "structured_table_role_mismatch",
            "value": "66 (15.1)",
            "claimed_header": "Group A",
            "evidence_header": "Group B",
            "evidence_ids": ["E2"],
        }
    ]


def _noisy_table_three_chunks():
    return assign_evidence_ids(
        [
            {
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
            }
        ]
    )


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


def test_fact_validation_ignores_list_numbers_and_unrelated_table_precision():
    chunks, catalog = assign_evidence_ids(
        [
            {
                "chunk_id": "chunk-result",
                "reference_id": "1",
                "file_path": "study.pdf",
                "content": "Study 2024 reported a CST change of -110 (86) μm.",
            },
            {
                "chunk_id": "chunk-other-table",
                "reference_id": "1",
                "file_path": "study.pdf",
                "content": (
                    '<table format="html">'
                    "<tr><td>Metric</td><td>Group A</td></tr>"
                    "<tr><td>Other score</td><td>2.5 (4.4)</td></tr>"
                    "</table>"
                ),
            },
        ]
    )

    result = validate_answer_bindings(
        "**1. Study 2024**\nThe CST change was -110 μm [E1].",
        catalog,
        evidence_chunks=chunks,
        question="What did Study 2024 report?",
    )

    assert result["fact_validation_errors"] == []
    assert result["status"] == "valid"


def test_fact_validation_ignores_unrelated_table_row_collision_with_year():
    chunks, catalog = assign_evidence_ids(
        [
            {
                "chunk_id": "chunk-result",
                "reference_id": "1",
                "file_path": "maturi.pdf",
                "content": "Maturi reported an improvement.",
            },
            {
                "chunk_id": "chunk-unrelated-table",
                "reference_id": "2",
                "file_path": "deng.pdf",
                "content": (
                    "<table><tr><td>Metric</td><td>Value</td></tr>"
                    "<tr><td>F</td><td>2.089 0</td></tr></table>"
                ),
            },
        ]
    )

    result = validate_answer_bindings(
        "Maturi 2018 reported an improvement [E1].",
        catalog,
        evidence_chunks=chunks,
        question="What did Maturi 2018 report?",
    )

    assert result["status"] == "valid"
    assert result["fact_validation_errors"] == []


def test_fact_validation_normalizes_equivalent_quantity_words():
    chunks, catalog = assign_evidence_ids(
        [
            {
                "chunk_id": "chunk-treatment",
                "reference_id": "1",
                "file_path": "study.pdf",
                "content": "Patients received a single implant at baseline.",
            }
        ]
    )

    result = validate_answer_bindings(
        "Patients received 1 implant at baseline [E1].",
        catalog,
        evidence_chunks=chunks,
        question="How many implants did patients receive?",
    )

    assert result["fact_validation_errors"] == []
    assert result["status"] == "valid"


def test_fact_validation_accepts_equivalent_chinese_and_dotted_dates():
    chunks, catalog = assign_evidence_ids(
        [
            {
                "chunk_id": "resume-first-job",
                "reference_id": "1",
                "file_path": "resume.docx",
                "content": "2012.09-2015.08 南京仁齐制药有限公司，负责市场推广。",
            }
        ]
    )

    result = validate_answer_bindings(
        "第一份工作是南京仁齐制药有限公司，时间为2012年9月至2015年8月 [E1]。",
        catalog,
        evidence_chunks=chunks,
        question="蔡峰第一份工作、时间和职责是什么？",
    )

    assert result["status"] == "valid"
    assert result["fact_validation_errors"] == []


def test_fact_validation_accepts_publication_year_supplied_by_question():
    chunks, catalog = assign_evidence_ids(
        [
            {
                "chunk_id": "maturi-result",
                "reference_id": "1",
                "file_path": "maturi.pdf",
                "content": "Maturi reported a 2.7 letter score change.",
            }
        ]
    )

    result = validate_answer_bindings(
        "Maturi 2018 reported a 2.7 letter score change [E1].",
        catalog,
        evidence_chunks=chunks,
        question="What did Maturi 2018 report?",
    )

    assert result["status"] == "valid"
    assert result["fact_validation_errors"] == []


def test_fact_validation_rejects_publication_year_changed_from_question():
    chunks, catalog = assign_evidence_ids(
        [
            {
                "chunk_id": "maturi-result",
                "reference_id": "1",
                "file_path": "maturi.pdf",
                "content": "Maturi reported a 2.7 letter score change.",
            }
        ]
    )

    result = validate_answer_bindings(
        "Maturi 2019 reported a 2.7 letter score change [E1].",
        catalog,
        evidence_chunks=chunks,
        question="What did Maturi 2018 report?",
    )

    assert result["status"] == "invalid"
    assert any(
        item["type"] == "unsupported_date" and item["value"] == "2019"
        for item in result["fact_validation_errors"]
    )


def test_fact_validation_rejects_changed_canonical_date():
    chunks, catalog = assign_evidence_ids(
        [
            {
                "chunk_id": "resume-first-job",
                "reference_id": "1",
                "file_path": "resume.docx",
                "content": "2012.09-2015.08 南京仁齐制药有限公司。",
            }
        ]
    )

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


def test_fact_validation_suggests_chunks_that_support_misbound_values():
    chunks, catalog = assign_evidence_ids(
        [
            {
                "chunk_id": "chunk-summary",
                "reference_id": "1",
                "file_path": "study.pdf",
                "content": "The treatment used an implant.",
            },
            {
                "chunk_id": "chunk-protocol",
                "reference_id": "1",
                "file_path": "study.pdf",
                "content": "The protocol specified a 0.3 mg dose.",
            },
        ]
    )

    result = validate_answer_bindings(
        "The protocol used a 0.3 mg dose [E1].",
        catalog,
        evidence_chunks=chunks,
        question="What dose did the protocol use?",
    )

    assert result["fact_validation_errors"] == [
        {
            "type": "unsupported_numeric_value",
            "value": "0.3",
            "evidence_ids": ["E1"],
            "supporting_evidence_ids": ["E2"],
        },
        {
            "type": "unsupported_numeric_unit",
            "value": "0.3 mg",
            "evidence_ids": ["E1"],
            "supporting_evidence_ids": ["E2"],
        },
    ]
    assert result["status"] == "invalid"


def test_fact_validation_normalizes_spaced_formula_and_table_footnote_numbers():
    chunks, catalog = assign_evidence_ids(
        [
            {
                "chunk_id": "chunk-table",
                "reference_id": "1",
                "file_path": "study.pdf",
                "content": (
                    "<table><tr><td>Mean (SD)</td>"
                    r"<td>$2 9 2 . 2 { \pm } 5 1 . 5$</td>"
                    "<td>.73e</td></tr></table>"
                ),
            }
        ]
    )

    result = validate_answer_bindings(
        "The mean (SD) was 292.2 (51.5), with P = .73 [E1].",
        catalog,
        evidence_chunks=chunks,
        question="What were the mean, SD, and P value?",
    )

    assert result["fact_validation_errors"] == []
    assert result["status"] == "valid"


def test_fact_validation_does_not_treat_standalone_p_value_as_rounded_zero():
    chunks, catalog = assign_evidence_ids(
        [
            {
                "chunk_id": "chunk-result",
                "reference_id": "1",
                "file_path": "study.pdf",
                "content": (
                    "The baseline value was 0."
                    "<table><tr><td>P value</td><td>0.001</td></tr></table>"
                ),
            }
        ]
    )

    result = validate_answer_bindings(
        "The baseline value was 0 [E1].",
        catalog,
        evidence_chunks=chunks,
        question="What was the baseline value?",
    )

    assert result["fact_validation_errors"] == []
    assert result["status"] == "valid"


def test_correction_prompt_requires_removal_or_rebinding_of_invalid_fields():
    prompt = build_binding_correction_prompt(
        "Use the supplied context.",
        "The dose was 0.3 mg [E1].",
        {
            "fact_validation_errors": [
                {
                    "type": "unsupported_numeric_value",
                    "value": "0.3",
                    "evidence_ids": ["E1"],
                    "supporting_evidence_ids": ["E2"],
                },
                {
                    "type": "unsupported_technical_term",
                    "value": "CRT",
                    "evidence_ids": ["E1"],
                },
            ]
        },
    )

    assert "cite the listed supporting_evidence_ids" in prompt
    assert "remove that field or claim" in prompt
    assert "Do not introduce new facts" in prompt


def test_answer_without_evidence_markers_is_unbound():
    _, catalog = assign_evidence_ids(_same_file_chunks())

    result = validate_answer_bindings("An answer without evidence.", catalog)

    assert result == {
        "status": "invalid",
        "bindings": [],
        "invalid_evidence_ids": [],
        "uncited_segments": ["An answer without evidence."],
    }


def test_rejects_answer_with_uncited_factual_segment():
    _, catalog = assign_evidence_ids(_same_file_chunks())

    result = validate_answer_bindings(
        "First supported fact [E1].\nSecond unsupported factual claim.",
        catalog,
    )

    assert result["status"] == "invalid"
    assert result["bindings"] == [catalog[0]]
    assert result["uncited_segments"] == ["Second unsupported factual claim."]


def test_normalizes_trailing_list_binding_onto_each_list_item():
    _, catalog = assign_evidence_ids(_same_file_chunks())
    answer = (
        "The requested values are:\n\n"
        "* Combination group: 66 (13.4)\n"
        "* Control group: 66 (15.1)\n\n"
        "[E2]"
    )

    normalized = normalize_answer_bindings(answer)
    result = validate_answer_bindings(normalized, catalog)

    assert "* Combination group: 66 (13.4) [E2]" in normalized
    assert "* Control group: 66 (15.1) [E2]" in normalized
    assert normalized.splitlines()[-1] != "[E2]"
    assert result["status"] == "valid"
    assert result["uncited_segments"] == []


def test_normalization_removes_duplicate_marker_lines_and_internal_process_commentary():
    answer = (
        "In Study A (reference document 1), the requested values are:\n"
        "* Group A: 66 (13.4) [E2]\n"
        "* Group B: 66 (15.1) [E2]\n\n"
        "Note: according to the requirement to prioritize exact structured table values, "
        "rounded alternatives were not used [E2].\n"
        "[E2]"
    )

    normalized = normalize_answer_bindings(answer)

    assert "reference document 1" not in normalized
    assert "according to the requirement" not in normalized
    assert normalized.count("[E2]") == 2
    assert "66 (13.4)" in normalized
    assert "66 (15.1)" in normalized


def test_normalization_removes_uncited_context_preamble_before_bound_answer():
    _, catalog = assign_evidence_ids(_same_file_chunks())
    answer = (
        "\u6839\u636e\u63d0\u4f9b\u7684\u6587\u6863\u5185\u5bb9\uff0c"
        "Figure 1 \u672a\u76f4\u63a5\u63d0\u4f9b\u5b8c\u6574\u6d41\u7a0b\u3002\n"
        "\u4ee5\u4e0b\u662f\u57fa\u4e8e\u4e0a\u4e0b\u6587\u63a8\u65ad\u51fa\u7684\u5173\u952e\u6d41\u7a0b\uff1a\n"
        "* 203 participants entered the run-in phase [E1]."
    )

    normalized = normalize_answer_bindings(answer)
    result = validate_answer_bindings(normalized, catalog)

    assert normalized == "* 203 participants entered the run-in phase [E1]."
    assert result["status"] == "valid"


def test_allows_short_preamble_before_fully_cited_answer_list():
    _, catalog = assign_evidence_ids(_same_file_chunks())

    result = validate_answer_bindings(
        "The requested table reports two values.\n"
        "According to the retrieved rows:\n"
        "- First value: 66 (13.4) [E1].\n"
        "- Second value: 66 (15.1) [E2].",
        catalog,
    )

    assert result["status"] == "valid"
    assert result["uncited_segments"] == []


def test_binding_contract_prefers_exact_structured_values_over_rounded_prose():
    assert "prefer the exact structured value" in CHUNK_BINDING_INSTRUCTIONS


def test_binding_contract_preserves_technical_terms_from_evidence():
    assert "Preserve proper nouns, drug names, metric labels, units" in (
        CHUNK_BINDING_INSTRUCTIONS
    )


def test_binding_contract_preserves_table_value_roles():
    assert "Never substitute an adjusted difference for a group value" in (
        CHUNK_BINDING_INSTRUCTIONS
    )


def test_fact_validation_rejects_adjusted_difference_used_as_group_value():
    chunks, catalog = assign_evidence_ids(
        [
            {
                "chunk_id": "chunk-table-continuation",
                "reference_id": "1",
                "file_path": "study.pdf",
                "content": (
                    "<table><thead><tr><th>Outcome</th>"
                    "<th>Dexamethasone + Ranibizumab</th>"
                    "<th>Sham Treatment + Ranibizumab</th>"
                    "<th>Adjusted Difference (95% CI)</th>"
                    "<th>P Value</th></tr></thead>"
                    "<tr><td>Mean (SD) letters</td><td>2.7 (9.8)</td>"
                    "<td>3.0 (7.1)</td><td>-0.5 (-3.6 to 2.5)</td>"
                    "<td>.73</td></tr></table>"
                ),
            }
        ]
    )

    wrong = validate_answer_bindings(
        "两组的 Mean (SD) letters 分别为 -0.5 和 3.0 [E1]。",
        catalog,
        evidence_chunks=chunks,
        question="两组的 Mean (SD) letters 分别是多少？",
    )
    correct = validate_answer_bindings(
        "两组的 Mean (SD) letters 分别为 2.7 (9.8) 和 3.0 (7.1) [E1]。",
        catalog,
        evidence_chunks=chunks,
        question="两组的 Mean (SD) letters 分别是多少？",
    )

    assert wrong["status"] == "invalid"
    assert wrong["fact_validation_errors"] == [
        {
            "type": "structured_table_role_mismatch",
            "value": "-0.5",
            "claimed_role": "group_value",
            "evidence_role": "derived_value",
            "evidence_ids": ["E1"],
        }
    ]
    assert correct["status"] == "valid"
    assert correct["fact_validation_errors"] == []


def test_normalization_removes_uncited_evidence_comparison_reasoning():
    answer = (
        "如果指的是另一个研究，其基线视力分数不同。\n\n"
        "考虑到 E1 是正文叙述，E2 是表格，E2 更可能对应所问表格。\n\n"
        "最终答案基于 E2 中的精确数值：\n"
        "* Combination group: 66 (13.4) [E2]\n"
        "* Control group: 66 (15.1) [E2]"
    )

    normalized = normalize_answer_bindings(answer)

    assert normalized == (
        "* Combination group: 66 (13.4) [E2]\n"
        "* Control group: 66 (15.1) [E2]"
    )


def test_normalization_removes_informal_evidence_id_discussion():
    answer = (
        "The named study (the treatment comparison, evidence E1 and E2) "
        "reports 66 (13.4) and 66 (15.1) [E2]."
    )

    normalized = normalize_answer_bindings(answer)

    assert normalized == (
        "The named study (the treatment comparison) "
        "reports 66 (13.4) and 66 (15.1) [E2]."
    )


def test_normalization_removes_empty_evidence_discussion_parentheses():
    normalized = normalize_answer_bindings(
        "The table (corresponding to evidence E2) reports 66 (13.4) [E2]."
    )

    assert normalized == "The table reports 66 (13.4) [E2]."


def test_normalization_keeps_last_cited_revision_before_answer_marker():
    answer = (
        "* Combination group: 66 (13) [E1]\n"
        "* Control group: 66 (15) [E1]\n\n"
        "Let us re-check the structured table.\n"
        "Row 3 contains the exact values.\n\n"
        "* Combination group: 66 (13.4) [E2]\n"
        "* Control group: 66 (15.1) [E2]\n\n"
        "Answer:\n"
        "66 (13.4) and 66 (15.1) [E2]"
    )

    normalized = normalize_answer_bindings(answer)

    assert normalized == (
        "* Combination group: 66 (13.4) [E2]\n"
        "* Control group: 66 (15.1) [E2]"
    )


def test_allows_numbered_bold_section_title_before_cited_paragraph():
    _, catalog = assign_evidence_ids(_same_file_chunks())
    answer = (
        "**Study A 2018 (first treatment comparison)**\n"
        "The first study compared two treatments [E1].\n\n"
        "**Study B 2024 (second treatment comparison)**\n"
        "The second study reported a different result [E2]."
    )

    result = validate_answer_bindings(answer, catalog)

    assert result["status"] == "valid"
    assert result["uncited_segments"] == []


def test_allows_chinese_colon_preamble_before_cited_list():
    _, catalog = assign_evidence_ids(_same_file_chunks())

    result = validate_answer_bindings(
        "该岗位时间为 2024 年至 2025 年 [E1]。\n"
        "主要工作内容如下：\n"
        "* 第一项受支持的事实 [E1]。\n"
        "* 第二项受支持的事实 [E1]。",
        catalog,
    )

    assert result["status"] == "valid"
    assert result["uncited_segments"] == []


def test_insufficient_evidence_sentinel_is_not_a_valid_bound_answer():
    _, catalog = assign_evidence_ids(_same_file_chunks())

    result = validate_answer_bindings(INSUFFICIENT_EVIDENCE_RESPONSE, catalog)

    assert result == {
        "status": "insufficient",
        "bindings": [],
        "invalid_evidence_ids": [],
        "uncited_segments": [],
    }


class _FakeTokenizer:
    def encode(self, content: str) -> list[int]:
        return [ord(char) for char in content]

    def decode(self, tokens: list[int]) -> str:
        return "".join(chr(token) for token in tokens)


class _FakeChunksVDB:
    cosine_better_than_threshold = 0.0

    def __init__(self, chunks: list[dict]):
        self.chunks = chunks
        self.query_top_ks = []

    async def query(self, *_args, **kwargs):
        self.query_top_ks.append(kwargs.get("top_k"))
        return [
            {**chunk, "id": chunk.get("id") or chunk.get("chunk_id")}
            for chunk in self.chunks
        ]


class _FakeKVStorage:
    def __init__(self):
        self.global_config = {"enable_llm_cache": True}
        self._store: dict = {}

    async def get_by_id(self, key):
        return self._store.get(key)

    async def upsert(self, entries):
        self._store.update(entries)


def _query_config(llm_func) -> dict:
    return {
        "tokenizer": _FakeTokenizer(),
        "role_llm_funcs": {"query": llm_func},
        "llm_cache_identities": {
            "query": {
                "role": "query",
                "binding": "test",
                "model": "test-model",
                "host": "local",
            }
        },
        "min_rerank_score": 0.0,
        "max_total_tokens": 4096,
    }


@pytest.mark.offline
def test_naive_query_exposes_and_validates_same_file_chunk_bindings():
    prompts: list[str] = []

    async def query_model(*_args, **kwargs):
        prompts.append(str(kwargs.get("system_prompt") or ""))
        return "The second fact is supported [E2]."

    result = asyncio.run(
        naive_query(
            "which fact is second",
            _FakeChunksVDB(_same_file_chunks()),
            QueryParam(
                mode="naive",
                enable_rerank=False,
                citation_mode="chunk_bindings",
            ),
            _query_config(query_model),
        )
    )

    assert '"evidence_id": "E1"' in prompts[0]
    assert '"evidence_id": "E2"' in prompts[0]
    assert "Every factual paragraph or list item must include" in prompts[0]
    assert "output exactly INSUFFICIENT_EVIDENCE" in prompts[0]
    assert "Generate a **References** section" not in prompts[0]
    assert result.raw_data["data"]["evidence_catalog"][1]["chunk_id"] == "chunk-b"
    assert result.raw_data["data"]["evidence_bindings"] == [
        result.raw_data["data"]["evidence_catalog"][1]
    ]
    assert result.raw_data["metadata"]["evidence_binding"]["status"] == "valid"


@pytest.mark.offline
def test_kg_context_assigns_chunk_bindings_after_final_chunk_processing():
    context, raw_data = asyncio.run(
        _build_context_str(
            entities_context=[],
            relations_context=[],
            merged_chunks=_same_file_chunks(),
            query="which fact is second",
            query_param=QueryParam(
                mode="mix",
                enable_rerank=False,
                citation_mode="chunk_bindings",
            ),
            global_config=_query_config(lambda *_args, **_kwargs: "unused"),
        )
    )

    assert '"evidence_id": "E1"' in context
    assert '"evidence_id": "E2"' in context
    assert '"reference_id": "1"' not in context
    assert "document.pdf" not in context
    assert [
        item["chunk_id"] for item in raw_data["data"]["evidence_catalog"]
    ] == ["chunk-a", "chunk-b"]
    assert raw_data["data"]["evidence_catalog"][0]["reference_id"] == "1"
    assert raw_data["metadata"]["evidence_binding"]["status"] == "pending"


@pytest.mark.offline
def test_naive_query_uses_answer_query_instead_of_retrieval_guidance():
    user_queries: list[str] = []

    async def query_model(user_query, **_kwargs):
        user_queries.append(str(user_query))
        return "The answer is supported [E1]."

    result = asyncio.run(
        naive_query(
            "What is the result?\nRetrieval hint: prioritize the exact table row.",
            _FakeChunksVDB(_same_file_chunks()),
            QueryParam(
                mode="naive",
                enable_rerank=False,
                citation_mode="chunk_bindings",
                answer_query="What is the result?",
            ),
            _query_config(query_model),
        )
    )

    assert user_queries == ["What is the result?"]
    assert result.raw_data["metadata"]["evidence_binding"]["status"] == "valid"


@pytest.mark.offline
def test_binding_answer_generation_is_deterministic_and_disables_cot():
    model_calls: list[dict] = []

    async def query_model(_user_query, **kwargs):
        model_calls.append(kwargs)
        return "The answer is supported [E1]."

    asyncio.run(
        naive_query(
            "What is the result?",
            _FakeChunksVDB(_same_file_chunks()),
            QueryParam(
                mode="naive",
                enable_rerank=False,
                citation_mode="chunk_bindings",
            ),
            _query_config(query_model),
        )
    )

    assert model_calls[0]["enable_cot"] is False
    assert model_calls[0]["temperature"] == 0


@pytest.mark.offline
def test_binding_retries_once_when_field_validation_fails_and_caches_correction():
    model_calls: list[dict] = []

    async def query_model(_user_query, **kwargs):
        model_calls.append(kwargs)
        if len(model_calls) == 1:
            return "The CRT score was 66 (13) [E1]."
        return "The CST score was 66 (13.4) [E2]."

    chunks, _catalog = _fact_validation_chunks()
    chunks_vdb = _FakeChunksVDB(chunks)
    cache = _FakeKVStorage()
    param = QueryParam(
        mode="naive",
        enable_rerank=False,
        citation_mode="chunk_bindings",
        answer_query="What was the CST score?",
    )

    first = asyncio.run(
        naive_query(
            "retrieve the exact score",
            chunks_vdb,
            param,
            _query_config(query_model),
            hashing_kv=cache,
        )
    )
    second = asyncio.run(
        naive_query(
            "retrieve the exact score",
            chunks_vdb,
            param,
            _query_config(query_model),
            hashing_kv=cache,
        )
    )

    binding = first.raw_data["metadata"]["evidence_binding"]
    assert first.content == "The CST score was 66 (13.4) [E2]."
    assert binding["status"] == "valid"
    assert binding["retry_count"] == 1
    assert binding["initial_status"] == "invalid"
    assert {item["type"] for item in binding["initial_fact_validation_errors"]} == {
        "unsupported_technical_term",
        "structured_precision_conflict",
    }
    assert "Field-level evidence validation failed" in model_calls[1]["system_prompt"]
    assert second.content == first.content
    assert len(model_calls) == 2


@pytest.mark.offline
def test_binding_fails_closed_after_one_invalid_correction():
    model_calls: list[dict] = []

    async def query_model(_user_query, **kwargs):
        model_calls.append(kwargs)
        return "The CRT score was 66 (13) [E1]."

    chunks, _catalog = _fact_validation_chunks()
    result = asyncio.run(
        naive_query(
            "retrieve the exact score",
            _FakeChunksVDB(chunks),
            QueryParam(
                mode="naive",
                enable_rerank=False,
                citation_mode="chunk_bindings",
                answer_query="What was the CST score?",
            ),
            _query_config(query_model),
        )
    )

    binding = result.raw_data["metadata"]["evidence_binding"]
    assert result.content == INSUFFICIENT_EVIDENCE_RESPONSE
    assert binding["status"] == "insufficient"
    assert binding["retry_count"] == 1
    assert binding["initial_status"] == "invalid"
    assert binding["initial_invalid_evidence_ids"] == []
    assert binding["initial_uncited_segments"] == []
    assert binding["correction_invalid_evidence_ids"] == []
    assert binding["correction_uncited_segments"] == []
    assert binding["correction_status"] == "invalid"
    assert result.raw_data["data"]["evidence_bindings"] == []
    assert len(model_calls) == 2


@pytest.mark.offline
def test_binding_removes_uncited_tail_after_invalid_correction():
    model_calls: list[dict] = []

    async def query_model(_user_query, **kwargs):
        model_calls.append(kwargs)
        return (
            "First supported fact [E1].\n\n"
            "**Summary**\n"
            "This uncited summary must not survive validation."
        )

    result = asyncio.run(
        naive_query(
            "retrieve the first fact",
            _FakeChunksVDB(_same_file_chunks()),
            QueryParam(
                mode="naive",
                enable_rerank=False,
                citation_mode="chunk_bindings",
                answer_query="What is the first fact?",
            ),
            _query_config(query_model),
        )
    )

    binding = result.raw_data["metadata"]["evidence_binding"]
    assert result.content == "First supported fact [E1]."
    assert binding["status"] == "valid"
    assert binding["retry_count"] == 1
    assert binding["correction_status"] == "valid"
    assert binding["removed_uncited_segments"] == [
        "**Summary**",
        "This uncited summary must not survive validation.",
    ]
    assert len(model_calls) == 2


@pytest.mark.offline
def test_binding_document_scope_excludes_chunks_from_other_documents():
    prompts: list[str] = []

    async def query_model(_user_query, **kwargs):
        prompts.append(str(kwargs.get("system_prompt") or ""))
        return "The scoped fact is supported [E1]."

    result = asyncio.run(
        naive_query(
            "What is the scoped fact?",
            _FakeChunksVDB(
                [
                    {
                        "chunk_id": "chunk-a",
                        "reference_id": "1",
                        "file_path": "document-a.pdf",
                        "content": "Scoped fact from document A.",
                    },
                    {
                        "chunk_id": "chunk-b",
                        "reference_id": "2",
                        "file_path": "document-b.pdf",
                        "content": "Unrelated fact from document B.",
                    },
                ]
            ),
            QueryParam(
                mode="naive",
                enable_rerank=False,
                citation_mode="chunk_bindings",
                document_ids=["document-a.pdf"],
            ),
            _query_config(query_model),
        )
    )

    assert "Scoped fact from document A." in prompts[0]
    assert "Unrelated fact from document B." not in prompts[0]
    assert [
        item["file_path"] for item in result.raw_data["data"]["evidence_catalog"]
    ] == ["document-a.pdf"]


@pytest.mark.offline
def test_naive_multi_document_binding_expands_and_balances_final_chunks():
    async def query_model(_user_query, **_kwargs):
        return "Fact A is supported [E1]. Fact B is supported [E2]."

    chunks_vdb = _FakeChunksVDB(
        [
            {
                "chunk_id": "a-1",
                "file_path": "a.pdf",
                "content": "Fact A is supported.",
            },
            {
                "chunk_id": "a-2",
                "file_path": "a.pdf",
                "content": "Another fact from A.",
            },
            {
                "chunk_id": "b-1",
                "file_path": "b.pdf",
                "content": "Fact B is supported.",
            },
        ]
    )

    result = asyncio.run(
        naive_query(
            "compare A and B",
            chunks_vdb,
            QueryParam(
                mode="naive",
                chunk_top_k=2,
                enable_rerank=False,
                citation_mode="chunk_bindings",
                document_ids=["a.pdf", "b.pdf"],
            ),
            _query_config(query_model),
        )
    )

    assert chunks_vdb.query_top_ks == [4]
    assert [
        item["file_path"] for item in result.raw_data["data"]["evidence_catalog"]
    ] == ["a.pdf", "b.pdf"]
    assert result.raw_data["metadata"]["evidence_binding"]["document_coverage"] == {
        "requested": ["a.pdf", "b.pdf"],
        "matched": ["a.pdf", "b.pdf"],
        "missing": [],
        "status": "complete",
    }


@pytest.mark.offline
def test_kg_context_balances_multi_document_chunks_before_final_limit():
    _context, raw_data = asyncio.run(
        _build_context_str(
            entities_context=[],
            relations_context=[],
            merged_chunks=[
                {"chunk_id": "a-1", "file_path": "a.pdf", "content": "A1"},
                {"chunk_id": "a-2", "file_path": "a.pdf", "content": "A2"},
                {"chunk_id": "b-1", "file_path": "b.pdf", "content": "B1"},
            ],
            query="compare A and B",
            query_param=QueryParam(
                mode="mix",
                chunk_top_k=2,
                enable_rerank=False,
                citation_mode="chunk_bindings",
                document_ids=["a.pdf", "b.pdf"],
            ),
            global_config=_query_config(lambda *_args, **_kwargs: "unused"),
        )
    )

    assert [
        item["file_path"] for item in raw_data["data"]["evidence_catalog"]
    ] == ["a.pdf", "b.pdf"]
    assert raw_data["metadata"]["evidence_binding"]["document_coverage"][
        "status"
    ] == "complete"


@pytest.mark.offline
def test_incomplete_document_coverage_fails_before_answer_model_call():
    model_calls = []

    async def query_model(*args, **kwargs):
        model_calls.append((args, kwargs))
        return "This answer must not be generated [E1]."

    result = asyncio.run(
        naive_query(
            "compare A and B",
            _FakeChunksVDB(
                [
                    {
                        "chunk_id": "a-1",
                        "file_path": "a.pdf",
                        "content": "Only document A was retrieved.",
                    }
                ]
            ),
            QueryParam(
                mode="naive",
                chunk_top_k=2,
                enable_rerank=False,
                citation_mode="chunk_bindings",
                document_ids=["a.pdf", "b.pdf"],
            ),
            _query_config(query_model),
        )
    )

    assert model_calls == []
    assert result.content == INSUFFICIENT_EVIDENCE_RESPONSE
    assert result.raw_data["metadata"]["evidence_binding"] == {
        "version": binding_module.CHUNK_BINDING_VERSION,
        "status": "insufficient",
        "context_fingerprint": result.raw_data["metadata"]["evidence_binding"][
            "context_fingerprint"
        ],
        "document_coverage": {
            "requested": ["a.pdf", "b.pdf"],
            "matched": ["a.pdf"],
            "missing": ["b.pdf"],
            "status": "incomplete",
        },
        "failure_reason": "incomplete_document_coverage",
    }


@pytest.mark.offline
def test_kg_incomplete_document_coverage_fails_before_answer_model_call(
    monkeypatch,
):
    model_calls = []
    raw_data = {
        "data": {"evidence_catalog": [{"evidence_id": "E1"}]},
        "metadata": {
            "evidence_binding": {
                "version": binding_module.CHUNK_BINDING_VERSION,
                "status": "pending",
                "document_coverage": {
                    "requested": ["a.pdf", "b.pdf"],
                    "matched": ["a.pdf"],
                    "missing": ["b.pdf"],
                    "status": "incomplete",
                },
            }
        },
    }

    async def query_model(*args, **kwargs):
        model_calls.append((args, kwargs))
        return "This answer must not be generated [E1]."

    async def fake_keywords(*_args, **_kwargs):
        return ["high"], ["low"]

    async def fake_context(*_args, **_kwargs):
        return QueryContextResult(context="bound context", raw_data=raw_data)

    monkeypatch.setattr(operate_module, "get_keywords_from_query", fake_keywords)
    monkeypatch.setattr(operate_module, "_build_query_context", fake_context)

    result = asyncio.run(
        operate_module.kg_query(
            "compare A and B",
            None,
            None,
            None,
            None,
            QueryParam(
                mode="mix",
                citation_mode="chunk_bindings",
                document_ids=["a.pdf", "b.pdf"],
            ),
            _query_config(query_model),
        )
    )

    assert model_calls == []
    assert result.content == INSUFFICIENT_EVIDENCE_RESPONSE
    assert raw_data["metadata"]["evidence_binding"]["status"] == "insufficient"
    assert raw_data["metadata"]["evidence_binding"]["failure_reason"] == (
        "incomplete_document_coverage"
    )


@pytest.mark.offline
def test_empty_document_coverage_fails_closed_with_metadata():
    model_calls = []

    async def query_model(*args, **kwargs):
        model_calls.append((args, kwargs))
        return "This answer must not be generated."

    result = asyncio.run(
        naive_query(
            "compare A and B",
            _FakeChunksVDB(
                [
                    {
                        "chunk_id": "c-1",
                        "file_path": "c.pdf",
                        "content": "An unrelated document.",
                    }
                ]
            ),
            QueryParam(
                mode="naive",
                citation_mode="chunk_bindings",
                document_ids=["a.pdf", "b.pdf"],
                enable_rerank=False,
            ),
            _query_config(query_model),
        )
    )

    assert model_calls == []
    assert result.content == INSUFFICIENT_EVIDENCE_RESPONSE
    assert result.raw_data["metadata"]["evidence_binding"]["document_coverage"] == {
        "requested": ["a.pdf", "b.pdf"],
        "matched": [],
        "missing": ["a.pdf", "b.pdf"],
        "status": "incomplete",
    }


@pytest.mark.offline
def test_binding_context_does_not_expose_unbound_graph_summaries():
    context, _raw_data = asyncio.run(
        _build_context_str(
            entities_context=[{"entity": "unbound entity summary"}],
            relations_context=[{"relation": "unbound relation summary"}],
            merged_chunks=_same_file_chunks(),
            query="which fact is second",
            query_param=QueryParam(
                mode="mix",
                enable_rerank=False,
                citation_mode="chunk_bindings",
            ),
            global_config=_query_config(lambda *_args, **_kwargs: "unused"),
        )
    )

    assert "unbound entity summary" not in context
    assert "unbound relation summary" not in context
    assert "First supported fact." in context


@pytest.mark.offline
def test_kg_binding_context_formats_table_without_changing_raw_chunk():
    original = (
        '<table format="html"><tr><td>Metric</td><td>Group A</td></tr>'
        "<tr><td>Score</td><td>66 (13.4)</td></tr></table>"
    )
    context, raw_data = asyncio.run(
        _build_context_str(
            entities_context=[],
            relations_context=[],
            merged_chunks=[
                {
                    "chunk_id": "chunk-table",
                    "reference_id": "1",
                    "file_path": "document.pdf",
                    "content": original,
                }
            ],
            query="what is the score",
            query_param=QueryParam(
                mode="mix",
                enable_rerank=False,
                citation_mode="chunk_bindings",
            ),
            global_config=_query_config(lambda *_args, **_kwargs: "unused"),
        )
    )

    assert "Columns: C1=Metric | C2=Group A" in context
    assert "Row 1: C1=Score | C2=66 (13.4)" in context
    assert raw_data["data"]["chunks"][0]["content"] == original


@pytest.mark.offline
def test_binding_cache_identity_changes_with_final_chunk_context():
    calls = 0

    async def query_model(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return "First supported fact [E1]."
        return "A changed supported fact [E1]."

    chunks_vdb = _FakeChunksVDB([_same_file_chunks()[0]])
    cache = _FakeKVStorage()
    param = QueryParam(
        mode="naive",
        enable_rerank=False,
        citation_mode="chunk_bindings",
    )

    first = asyncio.run(
        naive_query(
            "same question",
            chunks_vdb,
            param,
            _query_config(query_model),
            hashing_kv=cache,
        )
    )
    chunks_vdb.chunks[0]["content"] = "A changed supported fact."
    second = asyncio.run(
        naive_query(
            "same question",
            chunks_vdb,
            param,
            _query_config(query_model),
            hashing_kv=cache,
        )
    )

    assert first.content == "First supported fact [E1]."
    assert second.content == "A changed supported fact [E1]."
    assert calls == 2
    assert len(cache._store) == 2
