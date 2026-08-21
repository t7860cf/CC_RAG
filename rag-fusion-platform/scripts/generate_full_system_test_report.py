from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

from PIL import Image
from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_ROW_HEIGHT_RULE, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Mm, Pt, RGBColor


ROOT = Path(r"J:\IP\codex\本地RAG\rag-fusion-platform")
RUNTIME = ROOT / "runtime" / "full-system-acceptance-20260717"
REPORT_DIR = ROOT / "docs" / "test-reports"
ASSET_DIR = REPORT_DIR / "assets" / "full-system-acceptance-20260717"
MD_PATH = REPORT_DIR / "RAG-Fusion-完整系统测试报告-2026-07-17.md"
DOCX_PATH = REPORT_DIR / "RAG-Fusion-完整系统测试报告-2026-07-17.docx"

REPORT_TITLE = "RAG Fusion Platform 完整系统测试报告"
REPORT_DATE = "2026-07-17"
REPORT_VERSION = "V1.0"
OVERALL_RESULT = "不通过（入库主链路通过，检索核心用例存在阻断）"


def load_json(name: str) -> Any:
    return json.loads((RUNTIME / name).read_text(encoding="utf-8"))


def fmt_seconds(value: Any) -> str:
    if value is None:
        return "-"
    seconds = float(value)
    if seconds >= 60:
        return f"{seconds / 60:.1f} 分钟"
    return f"{seconds:.1f} 秒"


def fmt_bytes(value: int) -> str:
    if value >= 1024 * 1024:
        return f"{value / 1024 / 1024:.1f} MB"
    return f"{value / 1024:.1f} KB"


def step_seconds(document: dict[str, Any], step_name: str) -> Any:
    for item in document.get("steps", []):
        if item.get("step") == step_name:
            return item.get("elapsed_seconds")
    return None


def screenshot(name: str) -> Path:
    return ASSET_DIR / name


@dataclass
class ReportData:
    ingestion: dict[str, Any]
    queries: dict[str, Any]
    diagnostics: list[dict[str, Any]]
    management: dict[str, Any]
    lifecycle: dict[str, Any]
    errors_responsive: dict[str, Any]
    audit_filter: dict[str, Any]
    table_rerun: dict[str, Any]


class Renderer:
    def title(self, title: str, subtitle: str, metadata: Sequence[tuple[str, str]]) -> None:
        raise NotImplementedError

    def heading(self, level: int, text: str) -> None:
        raise NotImplementedError

    def paragraph(self, text: str, kind: str = "body") -> None:
        raise NotImplementedError

    def bullets(self, items: Sequence[str], numbered: bool = False) -> None:
        raise NotImplementedError

    def table(self, headers: Sequence[str], rows: Sequence[Sequence[Any]], ratios: Sequence[float] | None = None) -> None:
        raise NotImplementedError

    def figure(self, image_path: Path, caption: str) -> None:
        raise NotImplementedError

    def page_break(self) -> None:
        raise NotImplementedError


class MarkdownRenderer(Renderer):
    def __init__(self) -> None:
        self.lines: list[str] = []

    def title(self, title: str, subtitle: str, metadata: Sequence[tuple[str, str]]) -> None:
        self.lines.extend([f"# {title}", "", subtitle, ""])
        for key, value in metadata:
            self.lines.append(f"- **{key}**：{value}")
        self.lines.append("")

    def heading(self, level: int, text: str) -> None:
        self.lines.extend([f"{'#' * level} {text}", ""])

    def paragraph(self, text: str, kind: str = "body") -> None:
        if kind == "result":
            self.lines.extend([f"> **结论**：{text}", ""])
        elif kind == "note":
            self.lines.extend([f"> {text}", ""])
        else:
            self.lines.extend([text, ""])

    def bullets(self, items: Sequence[str], numbered: bool = False) -> None:
        for index, item in enumerate(items, start=1):
            marker = f"{index}." if numbered else "-"
            self.lines.append(f"{marker} {item}")
        self.lines.append("")

    def table(self, headers: Sequence[str], rows: Sequence[Sequence[Any]], ratios: Sequence[float] | None = None) -> None:
        self.lines.append("| " + " | ".join(headers) + " |")
        self.lines.append("| " + " | ".join(["---"] * len(headers)) + " |")
        for row in rows:
            cells = [str(value).replace("|", "\\|").replace("\n", "<br>") for value in row]
            self.lines.append("| " + " | ".join(cells) + " |")
        self.lines.append("")

    def figure(self, image_path: Path, caption: str) -> None:
        if not image_path.exists():
            self.paragraph(f"截图缺失：{image_path.name}", "note")
            return
        relative = image_path.relative_to(REPORT_DIR).as_posix()
        self.lines.extend([f"![{caption}]({relative})", "", f"*{caption}*", ""])

    def page_break(self) -> None:
        self.lines.extend(["---", ""])

    def save(self, path: Path) -> None:
        path.write_text("\n".join(self.lines).rstrip() + "\n", encoding="utf-8")


class WordRenderer(Renderer):
    PAGE_WIDTH_TWIPS = 11906
    PAGE_HEIGHT_TWIPS = 16838
    CONTENT_WIDTH_TWIPS = 9978

    def __init__(self) -> None:
        self.doc = Document()
        self._configure_document()

    @staticmethod
    def _set_run_font(run, size: float | None = None, bold: bool | None = None, color: str | None = None) -> None:
        run.font.name = "Microsoft YaHei"
        run._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "Microsoft YaHei")
        if size is not None:
            run.font.size = Pt(size)
        if bold is not None:
            run.bold = bold
        if color:
            run.font.color.rgb = RGBColor.from_string(color)

    def _configure_document(self) -> None:
        section = self.doc.sections[0]
        section.page_width = Mm(210)
        section.page_height = Mm(297)
        section.top_margin = Mm(18)
        section.bottom_margin = Mm(18)
        section.left_margin = Mm(17)
        section.right_margin = Mm(17)
        section.header_distance = Mm(8)
        section.footer_distance = Mm(8)

        styles = self.doc.styles
        normal = styles["Normal"]
        normal.font.name = "Microsoft YaHei"
        normal._element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
        normal.font.size = Pt(9.5)
        normal.paragraph_format.space_after = Pt(5)
        normal.paragraph_format.line_spacing = 1.18

        heading_tokens = {
            "Title": (24, "173F3A", 0, 8),
            "Subtitle": (11, "5B6870", 0, 10),
            "Heading 1": (16, "0F5A50", 14, 8),
            "Heading 2": (13, "173F3A", 11, 6),
            "Heading 3": (11, "2E5550", 8, 4),
        }
        for name, (size, color, before, after) in heading_tokens.items():
            style = styles[name]
            style.font.name = "Microsoft YaHei"
            style._element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
            style.font.size = Pt(size)
            style.font.color.rgb = RGBColor.from_string(color)
            style.font.bold = name != "Subtitle"
            style.paragraph_format.space_before = Pt(before)
            style.paragraph_format.space_after = Pt(after)
            style.paragraph_format.keep_with_next = True

        for name in ("List Bullet", "List Number"):
            style = styles[name]
            style.font.name = "Microsoft YaHei"
            style._element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
            style.font.size = Pt(9.5)
            style.paragraph_format.left_indent = Mm(7)
            style.paragraph_format.first_line_indent = Mm(-3.5)
            style.paragraph_format.space_after = Pt(3)
            style.paragraph_format.line_spacing = 1.18

        if "Figure Caption" not in styles:
            style = styles.add_style("Figure Caption", WD_STYLE_TYPE.PARAGRAPH)
        else:
            style = styles["Figure Caption"]
        style.font.name = "Microsoft YaHei"
        style._element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
        style.font.size = Pt(8.5)
        style.font.color.rgb = RGBColor.from_string("5B6870")
        style.paragraph_format.space_before = Pt(3)
        style.paragraph_format.space_after = Pt(7)
        style.paragraph_format.keep_with_next = True

        header = section.header.paragraphs[0]
        header.alignment = WD_ALIGN_PARAGRAPH.LEFT
        header.paragraph_format.space_after = Pt(0)
        run = header.add_run("RAG Fusion Platform  |  完整系统测试报告")
        self._set_run_font(run, 8, True, "54706C")

        footer = section.footer.paragraphs[0]
        footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
        footer.paragraph_format.space_before = Pt(0)
        run = footer.add_run("第 ")
        self._set_run_font(run, 8, False, "68757C")
        fld = OxmlElement("w:fldSimple")
        fld.set(qn("w:instr"), "PAGE")
        footer._p.append(fld)
        run = footer.add_run(" 页")
        self._set_run_font(run, 8, False, "68757C")

        self.doc.core_properties.title = REPORT_TITLE
        self.doc.core_properties.subject = "RAG Fusion Platform current-version system acceptance"
        self.doc.core_properties.author = "Codex"
        self.doc.core_properties.keywords = "RAG, LightRAG, MinerU, 系统测试, 验收"

    def title(self, title: str, subtitle: str, metadata: Sequence[tuple[str, str]]) -> None:
        spacer = self.doc.add_paragraph()
        spacer.paragraph_format.space_after = Pt(48)
        kicker = self.doc.add_paragraph()
        kicker.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = kicker.add_run("SYSTEM ACCEPTANCE REPORT")
        self._set_run_font(run, 9, True, "0F7566")
        p = self.doc.add_paragraph(style="Title")
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run(title)
        self._set_run_font(run, 24, True, "173F3A")
        sub = self.doc.add_paragraph(style="Subtitle")
        sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = sub.add_run(subtitle)
        self._set_run_font(run, 11, False, "5B6870")
        self.doc.add_paragraph()
        table = self.doc.add_table(rows=len(metadata), cols=2)
        self._format_table(table, [0.22, 0.78], header=False)
        for row, (key, value) in zip(table.rows, metadata):
            self._set_cell(row.cells[0], key, bold=True, color="54706C")
            self._set_cell(row.cells[1], value, bold=key == "总体结论", color="9B1C1C" if key == "总体结论" else "1E2A2E")
        self.doc.add_paragraph()
        note = self.doc.add_table(rows=1, cols=1)
        self._format_table(note, [1.0], header=False, fill="FFF2D6")
        self._set_cell(note.cell(0, 0), "本报告以独立数据库和独立 LightRAG 工作区执行，不修改正式业务数据。结论以本轮真实截图、API 事实和自动化测试输出为准。", bold=True, color="664B00")
        self.page_break()

    def heading(self, level: int, text: str) -> None:
        self.doc.add_paragraph(text, style=f"Heading {min(level, 3)}")

    def paragraph(self, text: str, kind: str = "body") -> None:
        if kind in {"result", "note"}:
            table = self.doc.add_table(rows=1, cols=1)
            fill = "FCE8E6" if kind == "result" and ("不通过" in text or "失败" in text) else "EAF5F2"
            self._format_table(table, [1.0], header=False, fill=fill)
            self._set_cell(table.cell(0, 0), ("结论：" if kind == "result" else "说明：") + text, bold=kind == "result", color="8A1C1C" if fill == "FCE8E6" else "173F3A")
            self.doc.add_paragraph().paragraph_format.space_after = Pt(1)
            return
        p = self.doc.add_paragraph()
        p.paragraph_format.widow_control = True
        run = p.add_run(text)
        self._set_run_font(run, 9.5, False, "1E2A2E")

    def bullets(self, items: Sequence[str], numbered: bool = False) -> None:
        style = "List Number" if numbered else "List Bullet"
        for item in items:
            p = self.doc.add_paragraph(style=style)
            p.paragraph_format.widow_control = True
            run = p.add_run(item)
            self._set_run_font(run, 9.5, False, "1E2A2E")

    @staticmethod
    def _shade(cell, fill: str) -> None:
        tc_pr = cell._tc.get_or_add_tcPr()
        shd = tc_pr.find(qn("w:shd"))
        if shd is None:
            shd = OxmlElement("w:shd")
            tc_pr.append(shd)
        shd.set(qn("w:fill"), fill)

    @staticmethod
    def _set_cell_margins(cell, top: int = 80, start: int = 110, bottom: int = 80, end: int = 110) -> None:
        tc = cell._tc
        tc_pr = tc.get_or_add_tcPr()
        tc_mar = tc_pr.first_child_found_in("w:tcMar")
        if tc_mar is None:
            tc_mar = OxmlElement("w:tcMar")
            tc_pr.append(tc_mar)
        for margin, value in (("top", top), ("start", start), ("bottom", bottom), ("end", end)):
            node = tc_mar.find(qn(f"w:{margin}"))
            if node is None:
                node = OxmlElement(f"w:{margin}")
                tc_mar.append(node)
            node.set(qn("w:w"), str(value))
            node.set(qn("w:type"), "dxa")

    def _set_cell(self, cell, text: Any, bold: bool = False, color: str = "1E2A2E", size: float = 8.3) -> None:
        cell.text = ""
        cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        self._set_cell_margins(cell)
        p = cell.paragraphs[0]
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing = 1.08
        run = p.add_run(str(text))
        self._set_run_font(run, size, bold, color)

    def _format_table(self, table, ratios: Sequence[float], header: bool = True, fill: str | None = None) -> None:
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        table.autofit = False
        table.style = "Table Grid"
        tbl_pr = table._tbl.tblPr
        tbl_w = tbl_pr.find(qn("w:tblW"))
        if tbl_w is None:
            tbl_w = OxmlElement("w:tblW")
            tbl_pr.append(tbl_w)
        tbl_w.set(qn("w:w"), str(self.CONTENT_WIDTH_TWIPS))
        tbl_w.set(qn("w:type"), "dxa")
        tbl_layout = tbl_pr.find(qn("w:tblLayout"))
        if tbl_layout is None:
            tbl_layout = OxmlElement("w:tblLayout")
            tbl_pr.append(tbl_layout)
        tbl_layout.set(qn("w:type"), "fixed")
        total = sum(ratios)
        widths = [round(self.CONTENT_WIDTH_TWIPS * ratio / total) for ratio in ratios]
        widths[-1] += self.CONTENT_WIDTH_TWIPS - sum(widths)
        grid = table._tbl.tblGrid
        for child in list(grid):
            grid.remove(child)
        for width in widths:
            grid_col = OxmlElement("w:gridCol")
            grid_col.set(qn("w:w"), str(width))
            grid.append(grid_col)
        for row_index, row in enumerate(table.rows):
            row.height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST
            tr_pr = row._tr.get_or_add_trPr()
            cant_split = OxmlElement("w:cantSplit")
            tr_pr.append(cant_split)
            if header and row_index == 0:
                header_node = OxmlElement("w:tblHeader")
                tr_pr.append(header_node)
            for cell, width in zip(row.cells, widths):
                tc_pr = cell._tc.get_or_add_tcPr()
                tc_w = tc_pr.find(qn("w:tcW"))
                if tc_w is None:
                    tc_w = OxmlElement("w:tcW")
                    tc_pr.append(tc_w)
                tc_w.set(qn("w:w"), str(width))
                tc_w.set(qn("w:type"), "dxa")
                if fill:
                    self._shade(cell, fill)

    def table(self, headers: Sequence[str], rows: Sequence[Sequence[Any]], ratios: Sequence[float] | None = None) -> None:
        if not rows:
            self.paragraph("无数据。", "note")
            return
        ratios = list(ratios or [1.0] * len(headers))
        table = self.doc.add_table(rows=1, cols=len(headers))
        for index, header in enumerate(headers):
            self._set_cell(table.rows[0].cells[index], header, bold=True, color="FFFFFF", size=8.2)
            self._shade(table.rows[0].cells[index], "0F7566")
        for row_values in rows:
            row = table.add_row()
            for index, value in enumerate(row_values):
                self._set_cell(row.cells[index], value, size=7.8)
                if len(table.rows) % 2 == 1:
                    self._shade(row.cells[index], "F4F8F7")
        self._format_table(table, ratios, header=True)
        self.doc.add_paragraph().paragraph_format.space_after = Pt(1)

    def figure(self, image_path: Path, caption: str) -> None:
        if not image_path.exists():
            self.paragraph(f"截图缺失：{image_path.name}", "note")
            return
        self.page_break()
        cap = self.doc.add_paragraph(style="Figure Caption")
        cap.alignment = WD_ALIGN_PARAGRAPH.LEFT
        run = cap.add_run(caption)
        self._set_run_font(run, 8.5, True, "405B57")
        with Image.open(image_path) as img:
            width_px, height_px = img.size
        max_width_cm = 17.2
        max_height_cm = 23.2
        scale = min(max_width_cm / width_px, max_height_cm / height_px)
        width_cm = width_px * scale
        height_cm = height_px * scale
        p = self.doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(2)
        run = p.add_run()
        run.add_picture(str(image_path), width=Cm(width_cm), height=Cm(height_cm))
        file_note = self.doc.add_paragraph(style="Figure Caption")
        file_note.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        run = file_note.add_run(f"证据文件：{image_path.name}")
        self._set_run_font(run, 7.5, False, "68757C")

    def page_break(self) -> None:
        self.doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    def save(self, path: Path) -> None:
        self.doc.save(path)


def common_test_case(
    r: Renderer,
    case_id: str,
    title: str,
    precondition: str,
    steps: Sequence[str],
    expected: str,
    actual: str,
    result: str,
    figures: Sequence[tuple[str, str]],
) -> None:
    r.heading(3, f"{case_id} {title}")
    r.table(
        ["字段", "内容"],
        [
            ["前置条件", precondition],
            ["预期结果", expected],
            ["实际结果", actual],
            ["测试结论", result],
        ],
        [0.18, 0.82],
    )
    r.paragraph("执行步骤")
    r.bullets(steps, numbered=True)
    for file_name, caption in figures:
        r.figure(screenshot(file_name), caption)


def build_report(r: Renderer, data: ReportData) -> None:
    ingest_docs = data.ingestion["documents"]
    query_cases = data.queries["cases"]
    diagnostics = {item["caseId"]: item for item in data.diagnostics}

    r.title(
        REPORT_TITLE,
        "当前版本端到端验收：知识库建立、文档入库、索引、检索、来源核验、生命周期与审计",
        [
            ("报告版本", REPORT_VERSION),
            ("执行日期", REPORT_DATE),
            ("被测版本", "Git HEAD 1d413a0，工作区含历史未提交文档变更"),
            ("验收环境", "Windows / Web 5173 / Acceptance API 8081 / LightRAG 9621 与独立 KB 工作区"),
            ("总体结论", OVERALL_RESULT),
        ],
    )

    r.heading(1, "1. 执行摘要")
    r.paragraph(
        "本轮从空数据库开始，通过前端实际建立“蔡峰”“医学”“项目”三个知识库，完成五份指定文档的上传、上游解析、解析预览、确认入库和 LightRAG 索引，并继续执行文本、表格、图片、多文档检索、来源核验、生命周期、用量审计、异常输入、移动端和自动化回归。"
    )
    r.table(
        ["验收域", "结果", "关键事实"],
        [
            ["知识库与入库", "通过", "3 个正式知识库、5 份文档全部 indexed，共 422 个 final chunks"],
            ["解析与来源映射", "基本通过", "预览共 344 个结构段、194 个预览资产；代表性原文与 chunk 映射可打开"],
            ["检索问答", "不通过", "7 个 UI 用例中 4 通过、2 失败、1 个表格用例连续 UI 失败但一次 API 诊断成功"],
            ["来源核验", "部分通过", "文本和图片来源可核验；精确表格问答受检索波动影响"],
            ["生命周期", "通过（含恢复）", "重复文件被阻断；删除首次 busy，原数据回滚，第 3 次重试成功"],
            ["审计", "通过", "357 条流程事件、272 次模型调用、501,178 token，可筛选、查看详情和导出 CSV"],
            ["自动化回归", "通过", "后端 444 passed；前端 21 passed；生产构建成功"],
            ["响应式", "通过", "390px 宽度下 4 个核心页面无页面级横向溢出"],
        ],
        [0.22, 0.18, 0.60],
    )
    r.paragraph(
        "MVP 整体暂不能签署通过。原因不是建库或入库失败，而是“第一份工作”和“三文档比较”这两类核心查询无法形成可核验证据，Table 3 精确值查询还存在同条件重复执行结果不一致。",
        "result",
    )

    r.heading(2, "1.1 阻断项")
    r.bullets(
        [
            "QRY-BLOCK-01：简历首份工作已经召回正确原文，但字段级数值校验把日期中的 2012、9、2015、8 拆开判断，最终拒绝答案。",
            "QRY-BLOCK-02：三篇医学文档比较只形成两篇文档的 scope，最终证据包为空，无法回答跨文档比较问题。",
            "QRY-BLOCK-03：Maturi Table 3 精确值问题首次 UI 拒答、API 诊断重跑成功、第二次 UI 又拒答，稳定性不满足验收。",
        ]
    )

    r.heading(1, "2. 测试范围与策略")
    r.heading(2, "2.1 范围")
    r.bullets(
        [
            "知识库：创建、列表、汇总、选择、删除。",
            "文档入库：PDF、DOCX 上传，画像生成，解析预览，确认入库，后台索引状态收敛。",
            "索引结果：final chunk 数、chunk 质量、原文段与 final chunk 对照。",
            "检索：简历时间问题、普通正文、精确表格、图片/流程图、多文档比较、长文档模块归纳。",
            "来源：答案证据编号、文档、页码、正文/表格/图片资料、原文上下文、图片放大。",
            "治理：重复文件、删除恢复、用量审计、筛选、事件详情、CSV 导出、异常输入。",
            "工程质量：后端全量 pytest、前端 Vitest、TypeScript/Vite 生产构建、移动端布局。",
        ]
    )
    r.heading(2, "2.2 测试原则")
    r.bullets(
        [
            "使用独立 SQLite 数据库和独立 LightRAG workspace，避免污染现有业务数据。",
            "通过真实前端操作产生截图，不用伪造页面或直接写数据库代替主流程。",
            "解析预览和最终入库分别取证，不能把 preview chunk 当作 final chunk。",
            "查询以答案是否可核验为准，不只检查 HTTP 200。",
            "同条件结果不一致按稳定性失败处理，不用一次成功覆盖失败。",
        ]
    )

    r.heading(2, "2.3 测试数据与知识库映射")
    r.table(
        ["知识库", "文档", "格式", "文件大小", "测试重点"],
        [
            [item["knowledgeBase"], item["filename"], Path(item["filename"]).suffix.upper().lstrip("."), fmt_bytes(item["file_size_bytes"]),
             "简历时间线与职责" if item["knowledgeBase"] == "蔡峰" else "DOCX、长文档、表格图片" if item["knowledgeBase"] == "项目" else "医学正文、表格、图片、多文档"]
            for item in ingest_docs
        ],
        [0.10, 0.38, 0.08, 0.12, 0.32],
    )

    r.heading(1, "3. 测试环境")
    r.table(
        ["项目", "配置"],
        [
            ["项目目录", str(ROOT)],
            ["前端", "http://127.0.0.1:5173"],
            ["验收 API", "http://127.0.0.1:8081"],
            ["LightRAG", "主服务 9621；蔡峰 9630；医学 9631；项目 9632"],
            ["独立数据库", str(RUNTIME / "rag_fusion_acceptance.sqlite3")],
            ["独立工作区", str(RUNTIME / "lightrag-workspaces")],
            ["模型用量日志", str(RUNTIME / "model_usage.jsonl")],
            ["截图分辨率", "桌面 1440x900；移动端 390x844"],
        ],
        [0.22, 0.78],
    )

    r.heading(1, "4. 知识库建立测试")
    common_test_case(
        r,
        "TC-KB-001",
        "从空环境建立三个正式知识库",
        "独立验收数据库中不存在知识库。",
        ["打开知识库管理页并确认列表为空。", "依次输入“蔡峰”“医学”“项目”。", "每次点击添加并确认新知识库出现在列表。"],
        "三个知识库均创建成功，可被文档入库页和检索页选择。",
        "三个知识库创建成功。管理页初始为空，最终列表为 3 个。",
        "通过",
        [
            ("TC-KB-001-01-empty-knowledge-bases.png", "图 4-1 空知识库基线"),
            ("TC-KB-001-02-created-caifeng.png", "图 4-2 创建“蔡峰”知识库"),
            ("TC-KB-001-03-created-medical.png", "图 4-3 创建“医学”知识库"),
            ("TC-KB-001-04-created-all-three.png", "图 4-4 三个正式知识库创建完成"),
        ],
    )

    r.heading(1, "5. 文档入库测试")
    r.paragraph(
        "统一执行步骤为：选择目标知识库和文件，上传文件，生成上游文件画像，打开解析预览，核对解析文本/预览 chunk/结构化资产，点击确认入库，等待 LightRAG 后台索引状态收敛，最后在知识库管理页核对 final chunk。"
    )

    ingest_rows = []
    for item in ingest_docs:
        preview = item["preview"]
        quality = item["indexed"]["document"]["chunk_quality"]
        ingest_rows.append(
            [
                item["caseId"],
                item["knowledgeBase"],
                item["filename"],
                fmt_seconds(step_seconds(item, "profile_generated")),
                f"{preview['source_block_count']} / {preview['traceable_chunk_count']} / {preview['asset_count']}",
                item["final_facts"]["chunk_count"],
                fmt_seconds(step_seconds(item, "indexed")),
                item["outcome"],
            ]
        )
    r.table(
        ["用例", "知识库", "文档", "画像耗时", "预览段/chunk/资产", "final chunk", "索引等待", "结果"],
        ingest_rows,
        [0.10, 0.08, 0.27, 0.10, 0.15, 0.09, 0.10, 0.11],
    )
    r.paragraph(
        "TC-ING-CF-001 的 573 秒为测试脚本轮询单文档详情造成的观测偏差。LightRAG 日志显示实际索引约 66 秒；产品只有在文档列表接口中执行状态 reconciliation。该差异不计入产品索引耗时，但说明状态收敛触发点需要在报告中单独说明。",
        "note",
    )

    captions = {
        "TC-ING-CF-001": "蔡峰简历 PDF",
        "TC-ING-MED-001": "Maturi 医学 PDF",
        "TC-ING-MED-002": "Ozsaygılı 医学 PDF",
        "TC-ING-MED-003": "邓爱萍医学 PDF",
        "TC-ING-PRJ-001": "海南智能运维 DOCX",
    }
    for item in ingest_docs:
        case_id = item["caseId"]
        preview = item["preview"]
        quality = item["indexed"]["document"]["chunk_quality"]
        common_test_case(
            r,
            case_id,
            captions[case_id],
            f"知识库“{item['knowledgeBase']}”已创建，服务可用。",
            ["选择文件并上传。", "生成文件画像。", "打开解析预览并检查文本、预览 chunk 与资产。", "确认入库。", "在知识库管理页核对 indexed 状态和 final chunk。"],
            "流程无错误；确认入库只表示提交索引，最终状态应在后台完成后变为已入库；final chunk 可查看。",
            f"状态 indexed；预览 {preview['source_block_count']} 段、{preview['traceable_chunk_count']} 个预览 chunk、{preview['asset_count']} 个资产；final chunk {item['final_facts']['chunk_count']} 个；平均 {quality['average_chars']} 字。",
            "通过",
            [
                (f"{case_id}-01-file-selected.png", f"{case_id} 选择文件"),
                (f"{case_id}-02-uploaded.png", f"{case_id} 文件上传完成"),
                (f"{case_id}-03-profile-generated.png", f"{case_id} 上游画像生成完成"),
                (f"{case_id}-04-parse-preview.png", f"{case_id} 解析预览"),
                (f"{case_id}-05-index-submitted.png", f"{case_id} 提交 LightRAG 后台索引"),
            ],
        )

    r.heading(1, "6. 最终文档与 chunk 质量")
    quality_rows = []
    for item in ingest_docs:
        q = item["indexed"]["document"]["chunk_quality"]
        quality_rows.append([
            item["caseId"], q["total_chunks"], q["average_chars"], q["min_chars"], q["max_chars"], q["short_chunks"], q["long_chunks"], q["possible_noise_chunks"], q["possible_garbled_chunks"]
        ])
    r.table(
        ["用例", "总数", "平均", "最短", "最长", "过短", "过长", "噪声", "乱码"],
        quality_rows,
        [0.17, 0.09, 0.10, 0.09, 0.10, 0.09, 0.09, 0.09, 0.09],
    )
    r.paragraph(
        "五份文档均未检测到乱码。简历 chunk 质量较稳定；三篇医学文档和长 DOCX 存在较多过长/过短 chunk。它们不影响本轮“能否检索和核验”的基础验证，但会扩大召回噪声和上下文成本，列为高优先级质量改进项。",
        "note",
    )
    for kb_id, title in [("CF", "蔡峰"), ("MED", "医学"), ("PRJ", "项目")]:
        r.figure(screenshot(f"TC-KB-002-{kb_id}-01-indexed-overview.png"), f"图 6-{kb_id} {title}知识库最终文档与 chunk 汇总")
        r.figure(screenshot(f"TC-KB-002-{kb_id}-02-document-detail.png"), f"图 6-{kb_id}-2 {title}代表文档详情与 chunk 质量")
        r.figure(screenshot(f"TC-KB-002-{kb_id}-03-chunk-source-mapping.png"), f"图 6-{kb_id}-3 {title} final chunk 与解析文本对照")

    r.heading(1, "7. 检索问答与来源核验")
    query_summary_rows = []
    for case in query_cases:
        if case["outcome"] == "passed":
            inspection = case["inspection"]
            query_summary_rows.append([
                case["caseId"], case["knowledgeBase"], case["question"], "通过", inspection["evidence_count"], ", ".join(inspection["source_kinds"]), fmt_seconds(case.get("elapsed_seconds"))
            ])
        else:
            status = "不稳定" if case["caseId"] == "TC-QRY-MED-001" else "失败"
            query_summary_rows.append([case["caseId"], case["knowledgeBase"], case["question"], status, 0, "-", "-"])
    r.table(
        ["用例", "知识库", "问题", "结果", "证据数", "资料类型", "耗时"],
        query_summary_rows,
        [0.10, 0.08, 0.40, 0.10, 0.08, 0.14, 0.10],
    )

    query_explanations = {
        "TC-QRY-CF-001": ("失败", "召回内容包含 2012.09-2015.08 的正确工作经历，但字段校验将日期数字拆分后判定 unsupported_numeric_value，重试后仍拒答。"),
        "TC-QRY-CF-002": ("通过", "回答最近一份工作，E1 对应简历正文；来源弹窗返回 7 个相关段落，无缺失证据绑定。"),
        "TC-QRY-MED-001": ("不稳定", "首次 UI 拒答；API 诊断重跑以 E3/E4 正确返回 2.7 (9.8) 和 3.0 (7.1)；第二次 UI 重跑再次拒答。"),
        "TC-QRY-MED-002": ("通过", "E1 为 Figure 1 图片资产，答案描述患者筛选、随机分组和随访流程；来源弹窗可显示图片并放大。"),
        "TC-QRY-MED-003": ("失败", "文档 scope 只包含 Maturi 与 Ozsaygılı 两篇，未包含邓爱萍文档；最终证据包为空。"),
        "TC-QRY-PRJ-001": ("通过", "E1 对应 DOCX 正文，总体建设目标可核验。"),
        "TC-QRY-PRJ-002": ("通过", "答案覆盖模块与职责，12 个证据编号全部有绑定，资料类型含正文、表格和图片。"),
    }
    for case in query_cases:
        status, actual = query_explanations[case["caseId"]]
        if case["outcome"] == "passed":
            inspection = case["inspection"]
            figures = [
                (f"{case['caseId']}-01-answer-and-sources.png", f"{case['caseId']} 答案与来源卡片"),
                (f"{case['caseId']}-02-source-verification.png", f"{case['caseId']} 来源核验弹窗"),
            ]
            if case["caseId"] == "TC-QRY-MED-002":
                figures.extend([
                    ("TC-QRY-MED-002-03-image-lightbox-100.png", "TC-QRY-MED-002 图片原始比例查看"),
                    ("TC-QRY-MED-002-04-image-lightbox-150.png", "TC-QRY-MED-002 图片放大至 150%"),
                ])
            expected = f"返回与问题直接相关的答案，资料类型包含 {case['expectedSourceKind']}；答案中的每个 [E] 都能打开来源。"
        else:
            figures = [(case["failure_screenshot"], f"{case['caseId']} 首次 UI 失败现场")]
            if case["caseId"] == "TC-QRY-MED-001":
                figures.append(("TC-QRY-MED-001-R1-01-answer-and-sources.png", "TC-QRY-MED-001 第二次 UI 重跑仍拒答"))
            expected = "返回可核验答案，并显示与答案事实直接相关的文档、正文/表格/图片资料。"
        common_test_case(
            r,
            case["caseId"],
            case["question"],
            f"知识库“{case['knowledgeBase']}”已完成入库和索引。",
            ["选择知识库。", "输入问题并保持综合模式、证据数 5、候选片段数 20。", "点击开始检索。", "核对答案与 [E]。", "打开来源资料并核对原文、表格或图片。"],
            expected,
            actual,
            status,
            figures,
        )

    r.heading(2, "7.1 失败查询诊断")
    diagnostic_rows = []
    for case_id in ("TC-QRY-CF-001", "TC-QRY-MED-001", "TC-QRY-MED-003"):
        item = diagnostics[case_id]
        debug = item["body"]["debug"]
        validation = item["body"]["raw"].get("evidence_binding_validation") or {}
        detail = ""
        if case_id == "TC-QRY-CF-001":
            detail = "unsupported_numeric_value: 2012, 9, 2015, 8"
        elif case_id == "TC-QRY-MED-001":
            detail = "诊断重跑 valid，E3/E4；但 UI 两次均拒答"
        else:
            detail = "document_scope_ids 只有 2 个，缺少第三篇"
        diagnostic_rows.append([
            case_id,
            debug.get("retrieval_candidate_count"),
            debug.get("final_evidence_count"),
            debug.get("answer_path"),
            validation.get("status"),
            detail,
        ])
    r.table(
        ["用例", "候选证据", "最终证据", "答案路径", "绑定状态", "关键诊断"],
        diagnostic_rows,
        [0.14, 0.10, 0.10, 0.17, 0.13, 0.36],
    )

    r.heading(1, "8. 生命周期与异常恢复")
    common_test_case(
        r,
        "TC-LIFE-001~004",
        "临时知识库、重复文件、删除文档和删除知识库",
        "三个正式知识库保持不变；另建临时知识库。",
        ["创建临时知识库。", "上传并入库小型 PDF。", "再次上传同一文件，检查重复文件面板。", "删除文档。", "遇到 LightRAG busy 时保留现场并重试同一操作。", "删除临时知识库。"],
        "重复文件不重复建索引；删除失败时恢复原状态；重试成功后本地数据、上游索引和工作区均清理。",
        "重复文件面板正确显示已有版本。文档删除首次返回 busy，产品恢复文档状态并将操作设为 pending_retry；第 3 次尝试成功。临时知识库最终删除。",
        "通过（验证了可恢复路径）",
        [
            ("TC-LIFE-001-01-temporary-kb-created.png", "临时知识库创建"),
            ("TC-LIFE-001-02-temporary-document-uploaded.png", "临时文档上传"),
            ("TC-LIFE-001-03-temporary-parse-preview.png", "临时文档解析预览"),
            ("TC-LIFE-001-04-temporary-index-submitted.png", "临时文档提交索引"),
            ("TC-LIFE-002-01-duplicate-file-guard.png", "重复文件保护面板"),
            ("TC-LIFE-003-01-before-document-delete.png", "删除文档前"),
            ("TC-LIFE-003-02-document-delete-recovered.png", "删除重试成功后文档已清理"),
            ("TC-LIFE-004-01-temporary-kb-deleted.png", "临时知识库已删除"),
        ],
    )

    r.heading(1, "9. 用量审计")
    audit = data.management["audit"]
    r.table(
        ["指标", "结果"],
        [
            ["模型调用", "272"],
            ["模型 token", "501,178"],
            ["Cache hit / miss", "0 / 272"],
            ["操作事件", "357 条"],
            ["筛选验证", f"医学 + query_data 返回 {data.audit_filter.get('response_total')} 条"],
            ["导出", "CSV 链接包含日期、知识库、操作等筛选参数"],
        ],
        [0.30, 0.70],
    )
    r.paragraph(
        "审计页面能够区分流程事件与模型调用，记录 provider、model、operation、stage、status、token、correlation ID 及关联知识库/文档/查询。rerank 事件存在，但上游实际 rerank 状态仍标记 unknown_unobservable，这属于观测完整性风险。",
        "note",
    )
    r.figure(screenshot("TC-AUD-001-01-usage-overview.png"), "用量审计总览、趋势和操作事件")
    r.figure(screenshot("TC-AUD-001-02-event-detail.png"), "单条操作事件详情")
    r.figure(screenshot("TC-AUD-002-01-filtered-query-events.png"), "按医学知识库和 query_data 操作筛选")

    r.heading(1, "10. 异常输入与响应式")
    r.table(
        ["用例", "场景", "预期", "实际", "结果"],
        [
            ["TC-ERR-001", "未选择文件点击上传", "阻止请求并提示", "提示“请选择一个要入库的文件。”", "通过"],
            ["TC-ERR-002", "空问题点击检索", "阻止请求并提示", "提示“请输入要检索的问题”", "通过"],
        ],
        [0.13, 0.23, 0.25, 0.27, 0.12],
    )
    r.figure(screenshot("TC-ERR-001-01-upload-without-file.png"), "未选择文件的前端校验")
    r.figure(screenshot("TC-ERR-002-01-empty-query.png"), "空问题的前端校验")

    responsive_rows = []
    for item in data.errors_responsive["responsive"]:
        responsive_rows.append([item["id"], item["route"], f"{item['viewport_width']}x{item['viewport_height']}", item["document_width"], "否" if not item["horizontal_overflow"] else "是", "通过" if not item["horizontal_overflow"] else "失败"])
    r.table(["用例", "页面", "视口", "文档宽", "横向溢出", "结果"], responsive_rows, [0.15, 0.23, 0.16, 0.14, 0.16, 0.16])
    for item in data.errors_responsive["responsive"]:
        r.figure(screenshot(item["screenshot"]), f"{item['id']} 移动端 {item['name']} 页面")

    r.heading(1, "11. 自动化回归与构建")
    r.table(
        ["检查项", "命令", "结果"],
        [
            ["后端测试", ".venv/Scripts/python.exe -m pytest -q", "444 passed，2 subtests passed，50.31 秒"],
            ["前端测试", "npm --prefix apps/web test -- --run", "5 个文件、21 个测试全部通过"],
            ["生产构建", "npm --prefix apps/web run build", "TypeScript + Vite 构建成功，1607 modules transformed"],
        ],
        [0.18, 0.46, 0.36],
    )
    r.paragraph(f"原始输出：{RUNTIME / 'backend-pytest.txt'}；{RUNTIME / 'frontend-tests.txt'}；{RUNTIME / 'frontend-build.txt'}。")

    r.heading(1, "12. 缺陷与风险清单")
    r.table(
        ["编号", "级别", "现象", "事实原因", "建议"],
        [
            ["BUG-QRY-001", "P0", "首份工作问题拒答", "正确经历已召回，但日期数值被字段校验误判为无证据", "日期/时间范围按结构化整体校验；支持同一证据组跨 token 验证"],
            ["BUG-QRY-002", "P0", "三文档比较拒答", "scope 只覆盖两篇，未形成分文档证据包", "先按文档拆分子查询，每篇至少形成一个证据，再做受控汇总"],
            ["BUG-QRY-003", "P0", "Table 3 同条件结果波动", "两次 UI 拒答，一次 API 重跑成功，候选和绑定结果不稳定", "固定 query_data 候选快照并记录排序；对精确表格查询增加结构化资产优先和确定性回归"],
            ["BUG-KB-001", "P1", "未访问的知识库卡片显示 0 篇/0 chunk", "汇总按选择懒加载，未加载值被渲染为 0", "显示“未加载”或批量获取摘要，不能用 0 代替未知"],
            ["RISK-CHK-001", "P1", "医学/长 DOCX 过长和过短 chunk 较多", "结构化表格、图片文本与正文在 final chunk 中聚合差异大", "阶段四建立通用 chunk 质量门禁和文档类型回归集"],
            ["RISK-PERF-001", "P1", "13 MB DOCX 全链路约 24.9 分钟", "LibreOffice 转换、MinerU 和 112 个 drawing VLM 处理耗时", "前端显示分阶段进度；缓存转换与 VLM；建立体量基线"],
            ["RISK-AUD-001", "P2", "rerank 实际状态不可观测", "产品审计仅看到 unknown_unobservable", "补齐上游 rerank 请求/响应状态和失败降级原因"],
            ["RISK-LIFE-001", "P2", "删除可能返回 busy", "LightRAG 正忙时拒绝删除", "现有 pending_retry 机制有效；增加自动指数退避和 UI 重试提示"],
        ],
        [0.12, 0.08, 0.22, 0.30, 0.28],
    )

    r.heading(1, "13. 验收结论与复测入口")
    r.paragraph(OVERALL_RESULT, "result")
    r.paragraph(
        "知识库创建、PDF/DOCX 入库、MinerU/RAG-Anything 解析、LightRAG 索引、final chunk 管理、正文和图片来源核验、生命周期恢复、审计及工程回归均具备可验证结果。当前不能收口的部分集中在查询证据形成与字段校验，而不是入库主链路。"
    )
    r.heading(2, "13.1 必须修复后复测")
    r.bullets(
        [
            "同一简历问题连续执行 5 次，均返回 2012.09-2015.08、公司、职位与职责，并且日期由同一证据支持。",
            "三篇医学文档比较必须分别命中三篇文档，每篇至少一个证据；缺任一文档时明确提示缺少哪篇，不能静默丢失。",
            "Table 3 精确值问题连续执行 5 次，答案和值一致，来源为 Table 3 资产或包含该精确行的结构化表格证据。",
            "修复后重新执行本报告第 7 节全部 7 个查询用例；要求 7/7 通过且无无关来源。",
        ]
    )
    r.heading(2, "13.2 可后续优化")
    r.bullets(
        [
            "长文档索引性能和分阶段进度展示。",
            "医学论文和长 DOCX 的 chunk 长短分布优化。",
            "知识库卡片的未知/未加载状态显示。",
            "rerank 上游可观测性、自动删除重试和缓存命中率。",
        ]
    )

    r.heading(1, "附录 A. 事实文件")
    r.table(
        ["类型", "路径"],
        [
            ["入库结果", str(RUNTIME / "ingestion-results.json")],
            ["UI 查询结果", str(RUNTIME / "query-results.json")],
            ["失败查询诊断", str(RUNTIME / "failed-query-diagnostics.json")],
            ["管理/审计结果", str(RUNTIME / "management-audit-results.json")],
            ["生命周期结果", str(RUNTIME / "lifecycle-results.json")],
            ["异常/响应式结果", str(RUNTIME / "errors-responsive-results.json")],
            ["截图目录", str(ASSET_DIR)],
        ],
        [0.22, 0.78],
    )


def main() -> None:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    data = ReportData(
        ingestion=load_json("ingestion-results.json"),
        queries=load_json("query-results.json"),
        diagnostics=load_json("failed-query-diagnostics.json"),
        management=load_json("management-audit-results.json"),
        lifecycle=load_json("lifecycle-results.json"),
        errors_responsive=load_json("errors-responsive-results.json"),
        audit_filter=load_json("audit-filter-results.json"),
        table_rerun=load_json("table-query-ui-rerun.json"),
    )

    markdown = MarkdownRenderer()
    build_report(markdown, data)
    markdown.save(MD_PATH)

    word = WordRenderer()
    build_report(word, data)
    word.save(DOCX_PATH)
    print(MD_PATH)
    print(DOCX_PATH)


if __name__ == "__main__":
    main()
