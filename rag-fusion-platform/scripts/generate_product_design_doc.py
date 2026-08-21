from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "RAG-Fusion-产品功能架构与实现设计-2026-06-25.docx"


def set_cell_shading(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), fill)
    tc_pr.append(shd)


def set_run_font(run, size: int | None = None, bold: bool = False) -> None:
    run.font.name = "Microsoft YaHei"
    run._element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
    if size:
        run.font.size = Pt(size)
    run.bold = bold


def add_para(doc: Document, text: str = "", style: str | None = None, bold_prefix: str | None = None):
    paragraph = doc.add_paragraph(style=style)
    if bold_prefix and text.startswith(bold_prefix):
        run = paragraph.add_run(bold_prefix)
        set_run_font(run, bold=True)
        rest = text[len(bold_prefix) :]
        if rest:
            run = paragraph.add_run(rest)
            set_run_font(run)
    else:
        run = paragraph.add_run(text)
        set_run_font(run)
    paragraph.paragraph_format.space_after = Pt(5)
    paragraph.paragraph_format.line_spacing = 1.18
    return paragraph


def add_bullets(doc: Document, items: list[str]) -> None:
    for item in items:
        add_para(doc, item, style="List Bullet")


def add_numbered(doc: Document, items: list[str]) -> None:
    for item in items:
        add_para(doc, item, style="List Number")


def add_table(doc: Document, headers: list[str], rows: list[list[str]], widths: list[float] | None = None):
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    hdr = table.rows[0].cells
    for idx, header in enumerate(headers):
        set_cell_shading(hdr[idx], "DDEFEA")
        run = hdr[idx].paragraphs[0].add_run(header)
        set_run_font(run, bold=True)
        hdr[idx].vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        if widths:
            hdr[idx].width = Cm(widths[idx])
    for row in rows:
        cells = table.add_row().cells
        for idx, value in enumerate(row):
            run = cells[idx].paragraphs[0].add_run(value)
            set_run_font(run)
            cells[idx].vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.TOP
            if widths:
                cells[idx].width = Cm(widths[idx])
    doc.add_paragraph()
    return table


def add_heading(doc: Document, text: str, level: int = 1) -> None:
    paragraph = doc.add_heading(level=level)
    run = paragraph.add_run(text)
    set_run_font(run, size={1: 18, 2: 15, 3: 13}.get(level, 12), bold=True)


def configure_doc(doc: Document) -> None:
    section = doc.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(1.8)
    section.bottom_margin = Cm(1.8)
    section.left_margin = Cm(2.0)
    section.right_margin = Cm(2.0)
    styles = doc.styles
    styles["Normal"].font.name = "Microsoft YaHei"
    styles["Normal"]._element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
    styles["Normal"].font.size = Pt(10.5)
    for name, size in [("Heading 1", 18), ("Heading 2", 15), ("Heading 3", 13)]:
        styles[name].font.name = "Microsoft YaHei"
        styles[name]._element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
        styles[name].font.size = Pt(size)
        styles[name].font.bold = True


def build_doc() -> None:
    doc = Document()
    configure_doc(doc)

    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.add_run("RAG Fusion 产品功能架构与实现设计")
    set_run_font(run, 22, True)
    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = sub.add_run("从文档上传、解析预览、入库索引到检索问答的产品逻辑与实现机制")
    set_run_font(run, 12)
    meta = doc.add_paragraph()
    meta.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = meta.add_run("版本日期：2026-06-25；状态：MVP 产品化迭代中")
    set_run_font(run, 10)

    add_heading(doc, "1. 文档范围和阅读结论", 1)
    add_para(
        doc,
        "本文档按产品主流程组织，不只描述代码结构，也覆盖当前调用的 LightRAG 和 RAG-Anything API、它们在上游项目中的处理机制、我们产品层的封装方式、已经实现的功能、未完成能力和后续路线。",
    )
    add_bullets(
        doc,
        [
            "当前产品已经形成 MVP 主链路：选择知识库、上传文档、生成文件画像、解析预览、原文与 chunk 对照、人工确认入库、知识库文档查看、检索问答和引用证据展示。",
            "当前实现仍处于产品化收口阶段：检索答案质量、证据与答案句子的精确绑定、chunk 切分策略、图谱页面、VLM、多模态资产检索、rerank 正式接入、token 监控和缓存治理仍需要继续完善。",
            "当前设计路线是先通过适配器调用 LightRAG 和 RAG-Anything 跑通完整产品线，再把稳定能力逐步沉淀到自有 rag-core/product-core 中，最终形成独立完整的 RAG 产品。",
            "本文档不记录任何明文 API key。模型密钥、base_url、模型名等只描述配置来源和用途，实际值必须保存在环境变量或本地配置中。",
        ],
    )

    add_heading(doc, "2. 总体功能架构", 1)
    add_para(
        doc,
        "产品采用前端工作台 + Product API + 产品数据库 + 上游能力适配器 + 上游运行时的分层架构。前端只面向产品概念，Product API 负责知识库、文档、任务、引用和用量的产品语义，上游适配器负责把产品请求转换为 LightRAG 和 RAG-Anything 能理解的 API 或 Python SDK 调用。",
    )
    add_table(
        doc,
        ["层级", "当前实现", "职责", "后续方向"],
        [
            [
                "apps/web",
                "React/Vite 前端工作台",
                "首页概览、知识库管理、文档入库、检索问答、系统配置/用量监控。文档入库页已改为三栏产品流程，检索页保留问答、答案、证据三栏。",
                "收口 MVP 页面；移除调试感信息；补图谱视图、来源核验视图和更清晰的任务反馈。",
            ],
            [
                "apps/api",
                "FastAPI Product API",
                "提供 /v1/knowledge-bases、/documents、/parse-preview、/confirm-index、/query、/citations、/model-usage 等产品接口。",
                "继续稳定接口契约；把 debug/fallback 信息变成内部日志；补权限、任务中心和审计口子。",
            ],
            [
                "product store",
                "SQLite",
                "保存知识库、文档、任务、查询、引用、模型用量、文件画像、source block、asset、traceable chunk 等产品数据。",
                "后续可替换为 PostgreSQL/MySQL；增加版本管理、权限隔离和更细粒度的资产索引。",
            ],
            [
                "adapters",
                "LightRAG HTTP client、RAG-Anything Python parser、rerank HTTP client",
                "把产品对象转换为上游请求。LightRAG 负责索引/检索/图谱，RAG-Anything 当前负责解析出 content_list，rerank 客户端已存在但尚未产品化启用。",
                "逐步减少上游运行时耦合，沉淀稳定的解析、切片、索引、检索和引用构建逻辑。",
            ],
            [
                "upstream runtime",
                "upstream/LightRAG、upstream/RAG-Anything",
                "LightRAG 提供文档管线、向量/图谱检索、LLM 回答和图谱 API；RAG-Anything 提供 MinerU/Docling 解析、多模态处理链和 content_list。",
                "先复用成熟能力验证产品，再将必要机制融合到自有产品代码。",
            ],
        ],
        [3.0, 4.0, 8.0, 5.0],
    )

    add_heading(doc, "3. 端到端产品流程", 1)
    add_numbered(
        doc,
        [
            "用户进入文档入库页，在当前页面选择知识库。知识库不再只依赖知识库管理页的全局选择。",
            "用户选择单个文件并上传。后端保存原始文件，计算文件 hash/content hash，检查同知识库内重复文件。",
            "后端生成文件画像：识别文件类型、页数、文本层、扫描倾向、表格密度、图片数量、公式倾向、语言、文件大小和耗时估算依据。",
            "后端给出推荐方案：推荐 parser、parse_method、indexing_mode、推荐理由和风险提示。当前策略是系统给默认方案，用户只需解析预览并人工确认入库。",
            "用户点击解析预览。文本文件走轻量解析；PDF/DOCX 等复杂文件走 RAG-Anything 调 MinerU/Docling 解析，得到 content_list。",
            "Product API 将 content_list 标准化成 source_blocks、document_assets、traceable_chunks。前端中栏展示连续原文，右栏展示 chunk；两侧支持 hover/点击联动高亮。",
            "用户确认解析正确后点击确认入库。后端把 traceable_chunks 作为待索引文本提交给 LightRAG /documents/texts，并保存产品侧 chunk 和任务状态。",
            "LightRAG 后台完成索引，包括文本 chunk 写入、向量 embedding、图谱实体/关系抽取和存储。Product API 通过 track_id 轮询并同步文档状态。",
            "用户在知识库管理页查看已入库文档和 chunk 详情，在检索问答页选择知识库提问。",
            "Product API 调 LightRAG /query 获取答案和 references，构建 Citation/Evidence 返回前端。当前证据展示已能列出命中的 chunk，但答案句子与证据的精确绑定仍是未完成项。",
        ],
    )

    add_heading(doc, "4. 功能模块详细设计", 1)
    add_heading(doc, "4.1 知识库管理", 2)
    add_para(
        doc,
        "产品语义：知识库是文档、索引、检索和图谱的隔离单位。当前暂不做用户权限和多租户隔离，但接口与数据模型已经保留知识库 ID，后续可扩展 workspace/user 维度。",
    )
    add_table(
        doc,
        ["功能点", "当前实现", "实现细节", "未完成/风险"],
        [
            [
                "知识库列表",
                "已实现",
                "前端 KnowledgeBasesPage 调 Product API 获取列表，展示每个知识库的 ID、名称、已入库文档数和 chunk 数。",
                "展示维度还偏工程化，后续应补最近更新时间、索引状态、异常任务数、容量和模型配置摘要。",
            ],
            [
                "新增/删除知识库",
                "已实现基础版",
                "Product API 在 SQLite knowledge_bases 表写入/删除；删除时同步清理文档、任务、引用、chunk、source_blocks、assets 等产品侧数据。",
                "需要删除或归档对应 LightRAG workspace 的策略，目前以产品侧清理为主，后续补资源回收和二次确认。",
            ],
            [
                "文档列表",
                "已实现",
                "只展示已入库或索引中的文档，不展示解析中的临时文件。点击文档后加载详情、质量摘要和 chunk 详情入口。",
                "文档版本管理未完成。同一文件重复上传当前可识别，但覆盖旧版本、版本回滚和重复提示体验仍需完善。",
            ],
            [
                "chunk 详情",
                "部分实现",
                "弹窗复用文档入库的原文/chunk 双栏对照组件。通过 source_block_ids 将 chunk 与原文块关联，高亮展示。",
                "还需要把 chunk 数量、分页/虚拟滚动、表格/图片折叠、来源核验视图统一成产品态。",
            ],
        ],
        [3.2, 3.0, 8.4, 6.0],
    )

    add_heading(doc, "4.2 文件上传与重复文件处理", 2)
    add_para(
        doc,
        "上传入口在文档入库页左栏。后端接收 UploadFile 后读取字节、保存到 runtime/uploads 下，使用 SHA256 生成 content_hash，并在同一知识库内查找 filename/content_hash 命中的已存在文档。",
    )
    add_bullets(
        doc,
        [
            "新文件：创建 document_id，保存原始文件路径、文件大小、mime type、content_hash，状态进入 uploaded/profile_ready。",
            "重复文件：返回 duplicate=true，同时给出 duplicate_document_id、duplicate_policy 和可执行动作。产品预期是提示“已上传”，后续可选择覆盖旧版本或取消。",
            "当前不足：重复文件的交互仍不够产品化，覆盖旧版本逻辑未完成；相同内容不同文件名、同名不同内容的策略还需要明确。",
        ],
    )

    add_heading(doc, "4.3 文件画像功能", 2)
    add_para(
        doc,
        "文件画像不是 LLM 调用，当前是后端本地规则和轻量文件解析。核心实现在 apps/api/rag_fusion_api/ingestion.py 的 profile_file、_profile_pdf、_profile_text、_estimate_table_density、_estimate_times、recommend_ingestion 等函数。",
    )
    add_table(
        doc,
        ["画像字段", "实现方式", "证据/依据", "当前问题"],
        [
            [
                "file_type",
                "根据文件扩展名和 mime type 判断。pdf、txt、md、image 有明确分支，未知格式走 base profile。",
                "上传文件名、content_type。",
                "DOCX 等 Office 类型目前画像能力不足，稳定解析 Office 还需要 LibreOffice/Docling 策略。",
            ],
            [
                "page_count",
                "PDF 使用 PyMuPDF fitz.open(path).page_count；文本按文件大小估算；图片为 1。",
                "PDF metadata/pages 可用时置信度 high。",
                "部分 PDF 元数据异常时可能回退为 1 或估算值，需要在 UI 标注置信度。",
            ],
            [
                "has_text_layer",
                "PDF 遍历 page.get_text('text')，去除空白后统计字符数，text_chars > 0 则认为有文本层。",
                "轻量文本抽取，不调用 OCR。",
                "简历、表格密集 PDF 可能文本层存在但阅读顺序混乱，需要结合解析预览判断。",
            ],
            [
                "is_scanned_likely",
                "PDF 有嵌入图片且文本层缺失、文本页数不足一半、或平均每页字符数低于阈值时判断为扫描倾向。",
                "image_count、text_page_count、chars_per_page。",
                "这是倾向判断，不等于 OCR 质量判断。扫描件最佳方案失败时应报错并解决，不自动 fallback。",
            ],
            [
                "table_density",
                "用 HTML table 标签、竖线、tab、多空格列、table/row/column/treatment/outcome/指标/表格等关键词累计评分，映射 none/low/medium/high。",
                "从轻量抽取文本判断。",
                "当前是启发式，不直接理解表格结构。实际表格来源应以 RAG-Anything/MinerU content_list 的 table block 为准。",
            ],
            [
                "image_count",
                "PDF 用 PyMuPDF page.get_images(full=True) 统计嵌入图像数量；图片文件固定为 1。",
                "文件内部对象统计。",
                "图片是否有 caption/OCR 取决于后续解析和 VLM/OCR，目前产品还不能直接展示图片内容本体。",
            ],
            [
                "equation_likely",
                "通过 LaTeX 片段、数学符号、类似公式赋值模式估算。",
                "文本特征规则。",
                "只是判断风险，不等于公式已被结构化解析。",
            ],
            [
                "estimated_parse_seconds / estimated_index_seconds",
                "由页数、文件大小、图片数量、扫描倾向、表格密度、公式倾向加权估算，并生成区间。",
                "estimate_basis 保存参与估算的字段。",
                "当前仍是估算，不是实际耗时。产品应显示为“预计”，实际耗时应从任务 started_at/finished_at 计算。",
            ],
            [
                "recommendation",
                "根据 file_type、扫描倾向、表格/公式风险生成 parser、parse_method、indexing_mode、reason、risk_flags。",
                "规则：PDF 默认 mineru；扫描倾向用 ocr；表格/公式用 full；普通文本可 quick。",
                "推荐方案和选择解析方式曾重复，产品上应只保留系统推荐和必要的高级展开。",
            ],
        ],
        [3.0, 6.5, 4.5, 5.8],
    )

    add_heading(doc, "4.4 解析预览与原文/chunk 对照", 2)
    add_para(
        doc,
        "解析预览的产品目标是让用户在入库前确认“解析结果可信、chunk 对应原文、表格/图片来源可追溯”。入库必须人工确认，系统不能解析完自动入库。",
    )
    add_table(
        doc,
        ["对象", "定义", "生成方式", "用途"],
        [
            [
                "source_block",
                "原始文档中的一个结构化来源块。",
                "normalize_content_list 遍历 RAG-Anything content_list，为 text/table/image/equation 建立 block_id、page_idx、bbox、text、asset_id、raw。",
                "前端中栏原文阅读区；chunk 溯源；来源核验时展示上下文位置。",
            ],
            [
                "document_asset",
                "结构化资产，当前主要是 table 和 image。",
                "table block 转 asset-table；image block 转 asset-image，保存 caption/OCR、bbox、page_idx、raw。",
                "用于右栏折叠展示表格/图片来源，后续用于多模态检索和回答来源展示。",
            ],
            [
                "traceable_chunk",
                "可入库索引、可追溯到 source_block 的 chunk。",
                "表格/图片/公式若有文本会直接生成 chunk；文本块按长度和日期段规则组合，当前阈值约 900 字符。",
                "提交给 LightRAG 索引；检索证据包；知识库 chunk 详情。",
            ],
        ],
        [3.2, 5.0, 7.0, 5.0],
    )
    add_para(
        doc,
        "当前 chunk 切分策略是产品自有的临时规则：文本块按顺序合并，遇到新的日期范围或合并后超过约 900 字符时开启新 chunk。这能改善简历类文档的工作经历分段，但它不是最终方案。最终应优先复用 LightRAG/RAG-Anything 的成熟切片、语义切分和多模态处理机制，并保证 source_block_ids 可追溯。",
    )

    add_heading(doc, "4.5 确认入库与索引", 2)
    add_para(
        doc,
        "确认入库发生在用户完成解析预览之后。Product API 不把原始文件直接交给 LightRAG，而是把解析得到的 traceable_chunks 作为 texts 提交给 LightRAG /documents/texts。这样产品侧可以保留自己的原文块、资产、chunk 和引用映射。",
    )
    add_bullets(
        doc,
        [
            "Product API 读取当前文档的 traceable_chunks，去重后组装 texts 和 file_sources。",
            "file_sources 用于让 LightRAG 的 references 能反向定位到产品文档/chunk，例如知识库、document_id 和 chunk 序号。",
            "LightRAG 返回 track_id，Product API 保存 task，并通过 /documents/track_status/{track_id} 同步 processed/failed/processing 状态。",
            "如果文档已 indexed，则 confirm-index 不重复提交，会记录 duplicate_guard 用量事件。",
            "当前问题：前端显示“很快入库成功”时，可能只是产品侧提交成功或任务完成标记同步不准确。需要明确区分“已提交索引”“LightRAG 处理中”“索引完成可检索”。",
        ],
    )

    add_heading(doc, "4.6 检索问答", 2)
    add_para(
        doc,
        "检索问答页当前为三栏：左侧提问与检索参数，中间结构化答案，右侧引用证据。用户在当前页面选择知识库，不再依赖知识库管理页的全局选择。",
    )
    add_table(
        doc,
        ["步骤", "当前实现", "机制", "问题和改进"],
        [
            [
                "query request",
                "Product API 接收 knowledge_base_id、question、mode、top_k。",
                "mode 映射：product vector -> LightRAG naive；graph -> global；multimodal -> hybrid；hybrid 透传 hybrid。",
                "需要根据问题类型给默认 mode 建议，例如事实问答、关系问答、表格问答、多模态问答。",
            ],
            [
                "LightRAG 查询",
                "LightRagHttpClient 调 /query，payload 包含 query、mode、top_k、include_references=true、include_chunk_content=true。",
                "LightRAG 内部执行检索和 LLM 回答，返回 response 和 references。",
                "当前过度依赖 LightRAG 生成的完整答案，产品层对答案句子和证据绑定不足。",
            ],
            [
                "引用构建",
                "Product API 从 references 抽取 citation，并尝试根据 raw answer 中出现的引用号过滤。",
                "Citation 包含 document_id、chunk_id、source_block_ids、page_idx、source_type、asset_id、snippet、score。",
                "仍存在证据不覆盖答案第二段、重复编号、来源详情调试化等问题。需要重做来源核验视图。",
            ],
            [
                "local fallback",
                "LightRAG 失败时本地按 token overlap 在 traceable_chunks 上做临时证据检索。",
                "这是服务可用性兜底，不是目标质量方案。",
                "产品化时应降级提示清楚，不能把 fallback 当正常高质量回答。",
            ],
            [
                "rerank",
                "rerank HTTP client 已有，模型计划使用 qwen3-rerank，key 与 embedding key 同一类。",
                "客户端向 /rerank 发送 query、documents、top_n，解析 index 和 relevance_score。",
                "尚未正式接入主检索链路。需要决定在 LightRAG /query/data 后 rerank 再生成，还是使用 LightRAG 内置 enable_rerank。",
            ],
        ],
        [2.6, 4.2, 6.3, 7.2],
    )

    add_heading(doc, "4.7 来源核验视图", 2)
    add_para(
        doc,
        "这是当前最急需完善的产品功能之一。用户不需要看到调试信息，而是需要能回答三个问题：答案中哪一句用了这条证据；检索命中的 chunk 原文是什么；该 chunk 在原始文档中的上下文位置在哪里，并高亮显示。",
    )
    add_table(
        doc,
        ["能力", "当前状态", "目标设计"],
        [
            [
                "答案句子到证据",
                "未完成。当前 answer_sections 基本把证据挂到整段答案上。",
                "后端返回 answer_sentence_id、sentence_text、evidence_ids；前端点击证据时高亮对应答案句。",
            ],
            [
                "chunk 原文",
                "已能显示 citation snippet 或 product chunk 文本，但展示仍像调试数据。",
                "证据卡只显示用户可理解摘要，点击进入核验弹窗展示完整 chunk。",
            ],
            [
                "原始文档上下文",
                "已有 source_block_ids 和 source_blocks，可展示上下文，但检索页尚未产品化。",
                "核验弹窗复用文档入库双栏交互：左侧原文上下文并高亮命中块，右侧命中 chunk 和相邻 chunk。",
            ],
        ],
        [4.0, 5.2, 10.0],
    )

    add_heading(doc, "5. LightRAG 调用与上游实现机制", 1)
    add_para(
        doc,
        "LightRAG 是当前索引、检索、图谱和回答生成的主要上游能力源。我们当前通过 HTTP API 调用它，Product API 只保存产品侧元数据和引用映射。下面分为产品使用的 API、上游 API 语义和上游内部机制。",
    )
    add_table(
        doc,
        ["API", "我们是否调用", "产品用途", "LightRAG 上游机制"],
        [
            [
                "POST /documents/texts",
                "当前确认入库主路径",
                "把 traceable_chunks 作为 texts 提交给 LightRAG，file_sources 保存产品侧来源定位。",
                "document_routes.insert_texts 接收多条文本和 file_sources，创建 track_id，把文本加入后台处理队列，后续由文档管线 chunk、embedding、图谱抽取和状态更新。",
            ],
            [
                "POST /documents/upload",
                "客户端支持但不是当前主路径",
                "可把原始文件直接交给 LightRAG 入库。quick 模式会在文件名注入 upstream 识别的快速处理指令。",
                "upload_to_input_dir 校验文件扩展名和大小，保存到 input 目录，创建 track_id，后台扫描并处理文件。",
            ],
            [
                "GET /documents/pipeline_status",
                "已调用",
                "展示 LightRAG pipeline 是否忙、当前批次、最新消息。",
                "读取 pipeline_status 全局状态，包括 busy、scanning、队列和历史消息。当前 UI 不应在无任务时显示误导性的等待时间。",
            ],
            [
                "GET /documents/track_status/{track_id}",
                "已调用",
                "同步某次入库任务中每个文档的 processed/failed/processing 状态。",
                "根据 track_id 查询关联文档状态，返回 chunk 数、错误、时间戳、file_path 等。",
            ],
            [
                "POST /query",
                "当前检索主路径",
                "获取 LLM 生成答案和 references。",
                "QueryRequest 支持 local/global/hybrid/naive/mix/bypass、top_k、chunk_top_k、keywords、enable_rerank、include_references、include_chunk_content。内部调用 rag.aquery_llm，返回 llm_response 和 data.references。",
            ],
            [
                "POST /query/data",
                "客户端支持但主链路未充分使用",
                "获取不经过 LLM 生成的结构化检索数据，适合调试、rerank、证据构建。",
                "内部调用 rag.aquery_data，返回 entities、relationships、chunks、references、metadata。后续建议用它作为产品证据构建的基础，再单独生成答案。",
            ],
            [
                "GET /graph/label/list、/graph/label/search、/graphs",
                "尚未接入产品页面",
                "图谱页面需要展示实体标签、搜索实体、展开子图。",
                "graph_routes 从 LightRAG 的 chunk_entity_relation_graph 读取 label、popular label、fuzzy search，并调用 rag.get_knowledge_graph 返回连通子图。",
            ],
        ],
        [4.0, 3.2, 5.0, 8.0],
    )
    add_para(
        doc,
        "LightRAG 的核心机制不是简单向量库。索引阶段通常包括文档入队、文本切片、chunk 向量化、实体/关系抽取、图谱写入、文档状态更新和缓存/存储回调。查询阶段根据 mode 决定使用向量、图谱或混合路径：naive 更偏向量；local 偏实体局部关系；global 偏全局关系；hybrid/mix 组合图谱与向量上下文；bypass 则绕过检索直接调用 LLM。references 来自检索上下文和 chunk/file_path 映射，include_chunk_content=true 时可在 references 中携带 chunk 内容。",
    )
    add_para(
        doc,
        "当前产品问题的根源之一是：我们直接消费 /query 的最终答案和 references，但产品需要的是“可核验回答”。后续应优先使用 /query/data 拿到结构化检索包，必要时经过 rerank，再由产品自己的 answer builder 生成带句子级 evidence_id 的答案。",
    )

    add_heading(doc, "6. RAG-Anything 调用与上游实现机制", 1)
    add_para(
        doc,
        "RAG-Anything 是当前复杂文档解析和多模态结构化的主要上游能力源。我们当前调用的是 Python SDK 的 parse_document，目标是拿到 MinerU/Docling 解析后的 content_list，而不是直接使用 RAG-Anything 的完整入库链。",
    )
    add_table(
        doc,
        ["上游能力", "当前产品使用情况", "上游机制", "后续计划"],
        [
            [
                "RAGAnything.parse_document",
                "已使用",
                "RagAnythingDocumentParser 构造 RAGAnythingConfig，设置 working_dir、parser_output_dir、parser、parse_method，然后 await rag.parse_document(file_path, output_dir, parse_method)。返回 content_list 和 doc_id。",
                "继续作为解析预览主入口；失败时只做错误暴露和 partial recovery，不做静默 fallback。",
            ],
            [
                "MinerU / Docling parser",
                "MinerU 当前主用，Docling 作为备选未启用",
                "RAG-Anything 根据 parser/parse_method 调用具体解析器，产出包含 text/table/image/equation、page_idx、bbox、img_path 等字段的 content_list。",
                "MinerU pipeline 模型需完整离线部署；Docling 模型、PaddleOCR、LibreOffice 暂作后续能力。",
            ],
            [
                "separate_content",
                "当前未直接使用完整处理链",
                "上游 utils.separate_content 会把 content_list 分成纯文本内容和多模态内容，供后续文本入库和多模态处理。",
                "后续可以复用该逻辑，避免我们自己粗糙判断 table/image/equation。",
            ],
            [
                "process_document_complete",
                "未作为当前主路径",
                "上游完整链路：解析文档、分离文本和多模态内容、设置上下文、处理多模态内容、写入 LightRAG。",
                "未来在自有化前可作为对照实现，验证多模态文档端到端效果。",
            ],
            [
                "insert_content_list",
                "未作为当前主路径",
                "上游可接收预解析 content_list，生成 doc_id，分离文本/多模态，然后插入 LightRAG 并处理多模态。",
                "适合我们后续在产品侧生成 content_list 后交给 RAG-Anything 完整处理。",
            ],
            [
                "Image/Table/Equation ModalProcessor",
                "当前未完整接入",
                "上游 modalprocessors 为图片、表格、公式生成描述、实体信息、上下文，并把多模态 chunk 存入 LightRAG 存储和图谱。",
                "这是 VLM、表格可检索、图片可检索和多模态来源展示的关键能力，需要纳入下一阶段。",
            ],
            [
                "ContextExtractor",
                "当前只做 source_block 上下文，不调用上游上下文抽取器",
                "上游会按页和相邻内容为多模态块抽取上下文，帮助图片/表格/公式描述更准确。",
                "后续用于表格/图片检索证据，减少只展示 HTML 或空图片来源的问题。",
            ],
        ],
        [4.0, 4.0, 6.2, 6.0],
    )
    add_para(
        doc,
        "当前产品与 RAG-Anything 完整能力的差距：我们只用它产出 content_list，再自己 normalize 和切 chunk；还没有使用它的多模态 processors、上下文感知处理、parse cache 和 LightRAG 集成入库。这也是表格仍显示 HTML、图片不能真正展示和检索、多模态证据不足的核心原因。",
    )

    add_heading(doc, "7. 数据模型和产品 API", 1)
    add_table(
        doc,
        ["数据对象/表", "主要字段", "作用"],
        [
            ["knowledge_bases", "id、name、created_at", "知识库隔离单位。"],
            ["documents", "document_id、kb_id、filename、mime_type、size、status、content_hash、chunk_count、processed_at", "文档生命周期记录。"],
            ["document_profiles", "profile JSON、recommendation JSON", "文件画像和推荐方案。"],
            ["source_blocks", "block_id、document_id、page_idx、block_type、text、bbox、asset_id、raw", "原文阅读和来源定位基础。"],
            ["document_assets", "asset_id、asset_type、page_idx、bbox、caption、ocr_text、table_json、raw", "结构化表格、图片、公式等资产。"],
            ["traceable_chunks", "chunk_id、text、page_start/end、source_block_ids、asset_ids、quality", "可入库、可检索、可核验的 chunk。"],
            ["tasks", "task_id、type、status、message、started_at、finished_at、raw", "上传、解析、入库、同步任务状态。"],
            ["queries/citations", "query_id、question、answer、citation/evidence fields", "检索记录、引用证据和后续审计。"],
            ["model_usage", "provider、model、operation、tokens、cache_hit、raw", "模型调用用量和缓存命中监控。"],
        ],
        [4.2, 7.2, 7.0],
    )
    add_table(
        doc,
        ["Product API", "状态", "功能说明"],
        [
            ["/v1/knowledge-bases", "已实现", "知识库列表、新增和删除。"],
            ["/v1/knowledge-bases/{kb}/documents", "已实现", "查看当前知识库已入库/索引中文档。"],
            ["/v1/knowledge-bases/{kb}/ingestion/uploads", "已实现", "上传文件、生成文件画像和推荐方案、识别重复文件。"],
            ["/v1/knowledge-bases/{kb}/documents/{doc}/parse-preview", "已实现但需稳定", "调用解析器，返回 source_blocks、assets、traceable_chunks 和 original_view。"],
            ["/v1/knowledge-bases/{kb}/documents/{doc}/confirm-index", "已实现但状态需优化", "提交 traceable_chunks 到 LightRAG /documents/texts，创建入库任务。"],
            ["/v1/knowledge-bases/{kb}/documents/{doc}/source-blocks|assets|chunks", "已实现", "知识库管理和来源核验需要的明细数据。"],
            ["/v1/knowledge-bases/{kb}/query", "已实现但质量需优化", "调用 LightRAG 查询，构建答案、citations、evidence_pack。"],
            ["/v1/knowledge-bases/{kb}/citations/{citation_id}/source", "部分实现", "返回某条 citation 的产品侧来源，但前端产品化视图未完成。"],
            ["/v1/model-usage/summary", "基础实现", "统计模型调用、token 和缓存命中情况。"],
            ["图谱 API", "未实现产品层", "计划封装 LightRAG graph label/list/search/graphs。"],
        ],
        [5.2, 3.0, 10.2],
    )

    add_heading(doc, "8. 前端页面与产品状态", 1)
    add_table(
        doc,
        ["页面", "当前状态", "产品目标", "主要差距"],
        [
            [
                "首页概览",
                "基础可用",
                "展示能力源状态、当前知识库、最近任务、用量概览。",
                "需要减少技术状态语言，补异常提示和下一步动作。",
            ],
            [
                "知识库管理",
                "已从调试页改向后台管理页",
                "知识库列表/新增/删除、文档列表、文档详情、chunk 详情。",
                "文档详情质量摘要和 chunk 抽样仍需产品化；版本管理未完成。",
            ],
            [
                "文档入库",
                "MVP 核心页",
                "左栏上传/画像/推荐/确认，中栏连续原文，右栏 chunk 和折叠资产，入库前人工确认。",
                "原文仍需保证不是按 chunk 展示；表格/图片展示和耗时状态需要继续收口。",
            ],
            [
                "检索问答",
                "基础链路可用",
                "选择知识库提问，返回结构化答案、引用证据、来源核验。",
                "答案质量、证据绑定、来源核验、rerank、多模态证据未完成。",
            ],
            [
                "系统配置/用量监控",
                "基础统计",
                "展示模型配置状态、调用次数、token、缓存命中、异常任务。",
                "当前 token 变化可能来自后台任务或 LightRAG 索引，需要增加按任务/操作/模型的 drill-down。",
            ],
            [
                "图谱页面",
                "未上线",
                "复用 LightRAG 图谱接口展示实体、关系、子图和文档来源。",
                "需要先封装后端 API，再做产品页面。",
            ],
        ],
        [3.5, 3.2, 5.4, 7.0],
    )

    add_heading(doc, "9. 未实现和急需完善功能", 1)
    add_table(
        doc,
        ["优先级", "功能", "为什么重要", "建议实现路径"],
        [
            [
                "P0",
                "检索答案质量与证据绑定",
                "当前用户无法确认答案每句话来自哪里，产品可信度不足。",
                "改为先 /query/data 获取检索包，rerank 后生成句子级答案；Citation 与 answer_sentence 强绑定。",
            ],
            [
                "P0",
                "来源核验视图",
                "用户明确不需要调试信息，需要结果可核验。",
                "弹窗/抽屉展示答案句、命中 chunk、原始文档上下文，高亮联动。",
            ],
            [
                "P0",
                "入库任务状态准确性",
                "确认入库显示成功但知识库无数据会破坏主链路信任。",
                "区分 submitted/indexing/indexed/failed，并同步 LightRAG track_status 到产品文档状态。",
            ],
            [
                "P1",
                "chunk 切分策略",
                "切得过碎或不按语义会导致检索质量差、证据难读。",
                "学习 LightRAG/RAG-Anything 现有切片策略，保留 source_block 追踪，减少自研临时规则。",
            ],
            [
                "P1",
                "rerank",
                "混合检索初排常有噪声，rerank 是问答质量关键环节。",
                "接 qwen3-rerank；优先在 /query/data 后对候选 chunk rerank，再生成答案。",
            ],
            [
                "P1",
                "表格/图片/公式多模态",
                "表格来源不能只显示 HTML，图片需要可视化/可检索。",
                "接 RAG-Anything modal processors、VLM caption、表格结构化渲染和资产级引用。",
            ],
            [
                "P1",
                "图谱页面",
                "LightRAG 已有图谱能力，产品需要可视化验证和知识探索。",
                "封装 LightRAG graph API，前端做实体搜索、子图展开、节点来源文档。",
            ],
            [
                "P1",
                "token 用量和缓存治理",
                "今天出现高 token 和低缓存命中，必须可追踪。",
                "记录 operation、task_id、document_id、query_id、cache_hit、prompt/completion tokens；按日期/模型/任务筛选。",
            ],
            [
                "P2",
                "文档版本管理",
                "同一文件重复上传应覆盖旧版本或提示已存在。",
                "以 content_hash 和 filename 建版本策略；索引覆盖需要同步删除旧 LightRAG chunk。",
            ],
            [
                "P2",
                "权限和知识库隔离",
                "未来产品化必需。",
                "保留 workspace/user/role 字段，先不做复杂权限。",
            ],
        ],
        [2.0, 4.0, 6.0, 8.0],
    )

    add_heading(doc, "10. 模型、VLM、Embedding、Rerank 和 Token 监控", 1)
    add_para(
        doc,
        "当前产品涉及多类模型调用：LightRAG 索引阶段可能调用 LLM 抽取实体/关系和生成摘要，检索问答阶段调用 LLM 生成答案，embedding 用于向量索引和查询向量化，rerank 用于候选 chunk 重排，VLM 后续用于图片 caption、图表理解和扫描件视觉信息补充。不同模型的 key 不应混用在代码中，必须通过环境变量和配置层注入。",
    )
    add_table(
        doc,
        ["模型能力", "当前状态", "调用位置", "监控要求"],
        [
            ["LLM", "已用于 LightRAG 索引/问答", "LightRAG 内部、Product API 查询链", "记录 provider/model/operation/task_id/token/cache_hit。"],
            ["Embedding", "已用于 LightRAG 向量化", "LightRAG 索引和查询", "统计向量化批次数、文档/chunk 数、失败重试。"],
            ["Rerank", "客户端存在，主链路待接入", "Product API rerank_client 或 LightRAG enable_rerank", "单独记录 rerank 调用次数和候选数。"],
            ["VLM", "未接入", "RAG-Anything 图片/表格/图表 caption 和理解", "图片级 token 成本高，需要按资产记录。"],
            ["OCR", "MinerU/未来 PaddleOCR", "扫描件解析", "记录 OCR 页数、失败页、耗时，不一定是 LLM token。"],
        ],
        [3.0, 3.5, 6.0, 7.0],
    )
    add_para(
        doc,
        "Token 监控的产品目标不是只显示总数，而是回答“谁在持续消耗 token”。必要字段包括日期、provider、model、operation、knowledge_base_id、document_id、task_id、query_id、prompt_tokens、completion_tokens、total_tokens、cache_hit、status、error。当前已有 model_usage 表和 summary 接口，但 drill-down、异常告警和 LightRAG 后台持续任务定位仍不完整。",
    )

    add_heading(doc, "11. 阶段计划", 1)
    add_table(
        doc,
        ["阶段", "目标", "交付物", "验收标准"],
        [
            [
                "阶段 1：主链路可信",
                "修正文档入库状态、检索证据、来源核验。",
                "入库状态准确；query/data + rerank 方案落地；来源核验弹窗。",
                "上传一份 PDF，解析预览、确认入库、检索问答、点击证据核验完整跑通。",
            ],
            [
                "阶段 2：检索质量",
                "减少错误答案和无关证据。",
                "标准问题集、rerank、句子级 citation、检索评估日志。",
                "简历/医学 PDF/表格文档三类样例均能返回与证据匹配的答案。",
            ],
            [
                "阶段 3：图谱和多模态",
                "接入 LightRAG 图谱和 RAG-Anything 多模态 processors。",
                "图谱页面、表格结构化渲染、图片 caption/VLM 入口。",
                "图谱可搜索实体并展开来源；表格/图片证据能在回答来源中核验。",
            ],
            [
                "阶段 4：可运营产品",
                "token 成本、缓存、任务、版本和异常可治理。",
                "用量监控、任务中心、文档版本、清理/重建索引工具。",
                "能定位一次异常 token 消耗来自哪个任务/模型/文档/查询。",
            ],
            [
                "阶段 5：自有化",
                "吸收 LightRAG/RAG-Anything 稳定能力，降低上游运行时依赖。",
                "rag-core/parser-core/retrieval-core/graph-core 自有模块。",
                "产品可在不依赖上游 WebUI 的情况下完成部署、运维和验收。",
            ],
        ],
        [2.5, 5.0, 6.0, 7.0],
    )

    add_heading(doc, "12. 依据文件和代码位置", 1)
    add_table(
        doc,
        ["范围", "路径", "说明"],
        [
            ["产品架构文档", "docs/architecture.md、docs/upstream-integration.md", "总体目标、模块分层、上游融合路线。"],
            ["日报", "docs/daily/2026-06-25.md", "当天问题、状态、计划和 token 异常记录。"],
            ["后端主入口", "apps/api/rag_fusion_api/main.py", "Product API 路由、上传、解析、确认入库、查询、用量接口。"],
            ["文件画像/切分", "apps/api/rag_fusion_api/ingestion.py", "profile_file、recommend_ingestion、normalize_content_list、traceable chunk 构建。"],
            ["产品数据层", "apps/api/rag_fusion_api/store.py", "SQLite 表结构和 CRUD。"],
            ["LightRAG 适配器", "apps/api/rag_fusion_api/lightrag_client.py", "调用 /documents/texts、/query、pipeline/track 状态等。"],
            ["RAG-Anything 适配器", "apps/api/rag_fusion_api/raganything_client.py", "调用 RAGAnything.parse_document，配置 MinerU/Docling/offline assets。"],
            ["Rerank 适配器", "apps/api/rag_fusion_api/rerank_client.py", "HTTP rerank 客户端。"],
            ["前端入库页", "apps/web/src/pages/DocumentIngestionWizardPage.tsx", "上传、画像、解析预览、原文/chunk 联动、确认入库。"],
            ["前端知识库页", "apps/web/src/pages/KnowledgeBasesPage.tsx", "知识库列表、文档详情、chunk 对照弹窗。"],
            ["前端检索页", "apps/web/src/pages/QueryPage.tsx、apps/web/src/components/CitationPanel.tsx", "检索问答、答案和证据展示。"],
            ["LightRAG 上游", "../upstream/LightRAG/lightrag/api/routers", "document/query/graph API 的真实实现。"],
            ["RAG-Anything 上游", "../upstream/RAG-Anything/raganything", "RAGAnything、processor、modalprocessors、config 的真实机制。"],
        ],
        [3.3, 7.6, 8.0],
    )

    doc.add_section(WD_SECTION.CONTINUOUS)
    footer = doc.sections[-1].footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = footer.add_run("RAG Fusion 产品功能架构与实现设计 - 2026-06-25")
    set_run_font(run, 9)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc.save(OUT)
    print(OUT)


if __name__ == "__main__":
    build_doc()
