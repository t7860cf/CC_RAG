from __future__ import annotations

from hashlib import sha256
from math import ceil
from pathlib import Path
import re
from typing import Any

from .table_utils import table_rows_from_html, table_rows_from_markdown


def file_hash(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def content_hash(content: bytes) -> str:
    return sha256(content).hexdigest()


def _file_type_from_upload(filename: str, mime_type: str) -> str:
    suffix = Path(filename).suffix.lower().lstrip(".")
    if suffix in {"jpg", "jpeg", "png", "webp", "tif", "tiff"}:
        return "image"
    if suffix:
        return suffix
    if mime_type == "application/pdf":
        return "pdf"
    if mime_type.startswith("text/"):
        return "txt"
    return "unknown"


def profile_upload_basic(path: Path, filename: str, mime_type: str) -> dict[str, Any]:
    file_type = _file_type_from_upload(filename, mime_type)
    size = path.stat().st_size if path.exists() else 0
    return {
        "file_type": file_type,
        "page_count": None,
        "has_text_layer": None,
        "is_scanned_likely": None,
        "table_density": "unknown",
        "image_count": None,
        "equation_likely": None,
        "language": None,
        "file_size_bytes": size,
        "duplicate_state": "none",
        "estimated_parse_seconds": None,
        "estimated_index_seconds": None,
        "estimated_parse_seconds_range": None,
        "estimated_index_seconds_range": None,
        "estimate_basis": [],
        "features": [
            _feature(
                "file_type",
                file_type,
                "Detected from uploaded filename and MIME type.",
                "high",
                source="product_upload",
            ),
            _feature(
                "file_size_bytes",
                size,
                "Measured from uploaded file bytes.",
                "high",
                source="product_upload",
            ),
        ],
        "profile_source": "upload_basic",
        "source_confidence": "product_precheck",
        "upstream_doc_id": None,
        "upstream_parser": None,
        "upstream_parse_method": None,
        "upstream_output_dir": None,
        "content_block_count": 0,
        "content_type_counts": {},
        "asset_counts": {},
        "field_sources": {
            "file_type": "product_upload",
            "file_size_bytes": "product_upload",
            "duplicate_state": "product_store",
            "page_count": "not_available",
            "has_text_layer": "not_available",
            "is_scanned_likely": "not_available",
            "table_density": "not_available",
            "image_count": "not_available",
            "equation_likely": "not_available",
        },
        "field_confidences": {
            "file_type": "exact",
            "file_size_bytes": "exact",
            "duplicate_state": "exact",
            "page_count": "unknown",
            "has_text_layer": "unknown",
            "is_scanned_likely": "unknown",
            "table_density": "unknown",
            "image_count": "unknown",
            "equation_likely": "unknown",
        },
    }


def profile_file(path: Path, filename: str, mime_type: str) -> dict[str, Any]:
    file_type = _file_type_from_upload(filename, mime_type)

    size = path.stat().st_size if path.exists() else 0
    if file_type == "pdf":
        return _profile_pdf(path, file_type, size)
    if file_type in {"txt", "md"}:
        return _profile_text(path, file_type, size)
    if file_type == "image":
        return _profile_base(
            file_type,
            size,
            page_count=None,
            has_text_layer=None,
            is_scanned_likely=True,
            image_count=1,
            estimated_parse_seconds=max(2, min(90, size // 400_000 + 2)),
            estimated_index_seconds=max(1, min(60, size // 1_000_000 + 1)),
        )
    return _profile_base(
        file_type,
        size,
        page_count=None,
        has_text_layer=None,
        estimated_parse_seconds=max(1, min(60, size // 500_000 + 1)),
        estimated_index_seconds=max(1, min(60, size // 1_000_000 + 1)),
    )


def _profile_base(
    file_type: str,
    size: int,
    *,
    page_count: int | None,
    has_text_layer: bool | None,
    is_scanned_likely: bool = False,
    table_density: str = "none",
    image_count: int = 0,
    equation_likely: bool = False,
    language: str | None = None,
    estimated_parse_seconds: int | None = None,
    estimated_index_seconds: int | None = None,
) -> dict[str, Any]:
    profile = {
        "file_type": file_type,
        "page_count": page_count,
        "has_text_layer": has_text_layer,
        "is_scanned_likely": is_scanned_likely,
        "table_density": table_density,
        "image_count": image_count,
        "equation_likely": equation_likely,
        "language": language,
        "file_size_bytes": size,
        "duplicate_state": "none",
        "estimated_parse_seconds": estimated_parse_seconds
        if estimated_parse_seconds is not None
        else max(1, min(60, size // 500_000 + 1)),
        "estimated_index_seconds": estimated_index_seconds
        if estimated_index_seconds is not None
        else max(1, min(60, size // 1_000_000 + 1)),
    }
    profile["estimated_parse_seconds_range"] = _estimate_range(
        int(profile["estimated_parse_seconds"] or 1)
    )
    profile["estimated_index_seconds_range"] = _estimate_range(
        int(profile["estimated_index_seconds"] or 1)
    )
    profile["estimate_basis"] = _estimate_basis(profile)
    profile["features"] = _profile_features(profile)
    return profile


def _estimate_range(seconds: int) -> list[int]:
    low = max(1, int(seconds * 0.75))
    high = max(low + 1, ceil(seconds * 1.35))
    return [low, high]


def _estimate_basis(profile: dict[str, Any]) -> list[str]:
    basis = [f"file_size_bytes={profile.get('file_size_bytes', 0)}"]
    if profile.get("page_count") is not None:
        basis.append(f"page_count={profile['page_count']}")
    if profile.get("is_scanned_likely"):
        basis.append("ocr_cost=scanned_like")
    if int(profile.get("image_count") or 0) > 0:
        basis.append(f"image_count={profile['image_count']}")
    if profile.get("table_density") not in {None, "none"}:
        basis.append(f"table_density={profile['table_density']}")
    if profile.get("equation_likely"):
        basis.append("equation_likely=true")
    return basis


def _profile_features(profile: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        _feature(
            "page_count",
            profile.get("page_count"),
            "Read from PDF metadata/pages when available.",
            "high" if profile.get("page_count") is not None else "low",
        ),
        _feature(
            "has_text_layer",
            profile.get("has_text_layer"),
            "Detected by lightweight page text extraction.",
            "high" if profile.get("has_text_layer") is not None else "low",
        ),
        _feature(
            "is_scanned_likely",
            profile.get("is_scanned_likely"),
            "Inferred from missing or sparse text plus embedded images.",
            "medium",
        ),
        _feature(
            "image_count",
            profile.get("image_count"),
            "Counted embedded PDF images or image input.",
            "high",
        ),
        _feature(
            "table_density",
            profile.get("table_density"),
            "Estimated from table-like separators, spacing, HTML tags, and keywords.",
            "medium",
        ),
        _feature(
            "equation_likely",
            profile.get("equation_likely"),
            "Estimated from LaTeX and mathematical symbol patterns.",
            "medium",
        ),
        _feature(
            "language",
            profile.get("language"),
            "Estimated from CJK and Latin character counts.",
            "medium" if profile.get("language") else "low",
        ),
        _feature(
            "file_size_bytes",
            profile.get("file_size_bytes"),
            "Measured from the uploaded file size.",
            "high",
        ),
    ]


def _feature(
    name: str,
    value: Any,
    evidence: str,
    confidence: str,
    *,
    source: str = "product_legacy",
) -> dict[str, Any]:
    return {
        "name": name,
        "value": value,
        "evidence": evidence,
        "confidence": confidence,
        "basis": evidence,
        "source": source,
    }


def _profile_pdf(path: Path, file_type: str, size: int) -> dict[str, Any]:
    try:
        import fitz

        doc = fitz.open(path)
    except Exception:
        return _profile_base(
            file_type,
            size,
            page_count=None,
            has_text_layer=None,
            estimated_parse_seconds=max(1, min(60, size // 500_000 + 1)),
            estimated_index_seconds=max(1, min(60, size // 1_000_000 + 1)),
        )

    try:
        page_count = doc.page_count
        text_parts: list[str] = []
        image_count = 0
        text_page_count = 0
        for page in doc:
            page_text = page.get_text("text") or ""
            if page_text.strip():
                text_page_count += 1
            text_parts.append(page_text)
            image_count += len(page.get_images(full=True))
    finally:
        doc.close()

    text = "\n".join(text_parts)
    text_chars = len(re.sub(r"\s+", "", text))
    has_text_layer = text_chars > 0
    chars_per_page = text_chars / max(page_count, 1)
    is_scanned_likely = image_count > 0 and (
        not has_text_layer
        or text_page_count < max(1, page_count // 2)
        or chars_per_page < 40
    )
    table_density = _estimate_table_density(text)
    equation_likely = _equation_likely(text)
    language = _detect_language(text)
    parse_seconds, index_seconds = _estimate_times(
        size=size,
        page_count=page_count,
        image_count=image_count,
        is_scanned_likely=is_scanned_likely,
        table_density=table_density,
        equation_likely=equation_likely,
    )
    return _profile_base(
        file_type,
        size,
        page_count=page_count,
        has_text_layer=has_text_layer,
        is_scanned_likely=is_scanned_likely,
        table_density=table_density,
        image_count=image_count,
        equation_likely=equation_likely,
        language=language,
        estimated_parse_seconds=parse_seconds,
        estimated_index_seconds=index_seconds,
    )


def _profile_text(path: Path, file_type: str, size: int) -> dict[str, Any]:
    text = ""
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")[:1_000_000]
    except OSError:
        text = ""
    table_density = _estimate_table_density(text)
    equation_likely = _equation_likely(text)
    parse_seconds, index_seconds = _estimate_times(
        size=size,
        page_count=max(1, size // 4_000),
        image_count=0,
        is_scanned_likely=False,
        table_density=table_density,
        equation_likely=equation_likely,
    )
    return _profile_base(
        file_type,
        size,
        page_count=None,
        has_text_layer=None,
        table_density=table_density,
        equation_likely=equation_likely,
        language=_detect_language(text),
        estimated_parse_seconds=max(1, min(30, parse_seconds // 3)),
        estimated_index_seconds=index_seconds,
    )


def _estimate_table_density(text: str) -> str:
    if not text.strip():
        return "none"
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    score = 0
    score += len(re.findall(r"<\s*/{0,1}\s*(table|tr|td|th)\b", text, re.IGNORECASE)) * 3
    score += sum(2 for line in lines if line.count("|") >= 2)
    score += sum(1 for line in lines if "\t" in line)
    score += sum(1 for line in lines if re.search(r"\S\s{2,}\S\s{2,}\S", line))
    score += len(re.findall(r"\b(table|row|column|treatment|outcome|risk|指标|表格|列|行)\b", text, re.IGNORECASE))

    if score >= 8:
        return "high"
    if score >= 4:
        return "medium"
    if score >= 1:
        return "low"
    return "none"


def _equation_likely(text: str) -> bool:
    if not text.strip():
        return False
    return bool(
        re.search(r"\\(frac|sum|int|sqrt|begin\{equation\})", text)
        or re.search(r"[$][^$\n]{1,120}[$]", text)
        or re.search(r"[∑√≈≤≥±×÷∞]", text)
        or re.search(r"\b[A-Za-z]\s*=\s*[^,\n]{1,40}(\^|/|\*|[0-9])", text)
    )


def _detect_language(text: str) -> str | None:
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    if cjk == 0 and latin == 0:
        return None
    if cjk >= 3 and latin >= 10:
        return "mixed"
    if cjk >= 3:
        return "zh"
    if latin >= 10:
        return "en"
    return None


def _estimate_times(
    *,
    size: int,
    page_count: int,
    image_count: int,
    is_scanned_likely: bool,
    table_density: str,
    equation_likely: bool,
) -> tuple[int, int]:
    table_weight = {"none": 0, "low": 1, "medium": 4, "high": 8}.get(table_density, 0)
    size_mb = size / 1_000_000
    parse_seconds = int(page_count * 2 + size_mb * 2 + image_count * 2 + table_weight)
    if is_scanned_likely:
        parse_seconds += page_count * 12 + image_count * 4
    if equation_likely:
        parse_seconds += max(2, page_count)
    index_seconds = int(max(1, page_count) + size_mb * 3 + table_weight + (3 if equation_likely else 0))
    return max(1, min(1800, parse_seconds)), max(1, min(600, index_seconds))


def recommend_ingestion(
    profile: dict[str, Any],
    capabilities: dict[str, Any] | None = None,
) -> dict[str, Any]:
    file_type = str(profile.get("file_type") or "unknown").lower()
    if file_type in {"txt", "md"}:
        return {
            "parser": "plain text",
            "parse_method": "txt",
            "indexing_mode": "full",
            "reason": [
                "System default route: plain text uses the product text adapter before LightRAG indexing.",
            ],
            "risk_flags": [],
            "source": {
                "parser": "system_default",
                "parse_method": "system_default",
                "indexing_mode": "system_default",
            },
        }

    return {
        "parser": "mineru",
        "parse_method": "auto",
        "indexing_mode": "full",
        "reason": [
            "System default route: document files use the configured RAG-Anything/MinerU pipeline.",
        ],
        "risk_flags": [],
        "source": {
            "parser": "system_default",
            "parse_method": "system_default",
            "indexing_mode": "system_default",
        },
    }


def profile_from_parsed_content(
    *,
    base_profile: dict[str, Any] | None,
    parsed: dict[str, Any],
    content_list: list[dict[str, Any]],
    file_size_bytes: int = 0,
) -> dict[str, Any]:
    raw = parsed.get("raw") if isinstance(parsed.get("raw"), dict) else {}
    parser = str(raw.get("parser") or "").strip() or None
    parse_method = str(raw.get("parse_method") or "").strip() or None
    profile_source = "product_plain_text_adapter" if parser == "plain text" else "raganything_parse"
    source_confidence = "product_adapter" if profile_source == "product_plain_text_adapter" else "upstream"
    type_counts = _content_type_counts(content_list)
    page_indices = [
        value
        for value in (_int_or_none(item.get("page_idx")) for item in content_list if isinstance(item, dict))
        if value is not None
    ]
    text_count = type_counts.get("text", 0)
    image_count = type_counts.get("image", 0) + type_counts.get("chart", 0) + type_counts.get("drawing", 0)
    table_count = type_counts.get("table", 0)
    equation_count = type_counts.get("equation", 0)
    page_count = max(page_indices) + 1 if page_indices else None
    table_density = _table_density_from_count(table_count, len(content_list))
    has_text_layer = text_count > 0 if content_list else None
    profile = {
        "file_type": (base_profile or {}).get("file_type") or "unknown",
        "page_count": page_count,
        "has_text_layer": has_text_layer,
        "is_scanned_likely": bool(image_count and not text_count),
        "table_density": table_density,
        "image_count": image_count,
        "equation_likely": equation_count > 0,
        "language": _detect_language("\n".join(_content_text(item) for item in content_list if isinstance(item, dict))),
        "file_size_bytes": int((base_profile or {}).get("file_size_bytes") or file_size_bytes or 0),
        "duplicate_state": (base_profile or {}).get("duplicate_state") or "none",
        "estimated_parse_seconds": None,
        "estimated_index_seconds": None,
        "estimated_parse_seconds_range": None,
        "estimated_index_seconds_range": None,
        "estimate_basis": [],
        "features": [
            _feature(
                "page_count",
                page_count,
                "Derived from RAG-Anything/MinerU content_list page_idx values.",
                "high" if page_count is not None else "low",
                source=profile_source,
            ),
            _feature(
                "content_type_counts",
                type_counts,
                "Counted block types from RAG-Anything/MinerU content_list.",
                "high",
                source=profile_source,
            ),
            _feature(
                "has_text_layer",
                has_text_layer,
                "Derived from text blocks in RAG-Anything/MinerU content_list.",
                "high" if has_text_layer is not None else "low",
                source=profile_source,
            ),
            _feature(
                "file_size_bytes",
                int((base_profile or {}).get("file_size_bytes") or file_size_bytes or 0),
                "Measured from uploaded file bytes.",
                "high",
                source=(base_profile or {}).get("field_sources", {}).get("file_size_bytes", "product_upload"),
            ),
        ],
        "profile_source": profile_source,
        "source_confidence": source_confidence,
        "upstream_doc_id": parsed.get("doc_id"),
        "upstream_parser": parser,
        "upstream_parse_method": parse_method,
        "upstream_output_dir": raw.get("output_dir"),
        "content_block_count": len(content_list),
        "content_type_counts": type_counts,
        "asset_counts": {
            "table": table_count,
            "image": image_count,
            "equation": equation_count,
        },
        "field_sources": {
            "page_count": profile_source,
            "has_text_layer": "product_derived",
            "is_scanned_likely": "product_derived",
            "table_density": "product_derived",
            "image_count": profile_source,
            "equation_likely": profile_source,
            "language": profile_source,
            "content_block_count": profile_source,
            "content_type_counts": profile_source,
            "asset_counts": profile_source,
            "file_size_bytes": (base_profile or {}).get("field_sources", {}).get("file_size_bytes", "product_upload"),
        },
        "field_confidences": {
            "page_count": "derived",
            "has_text_layer": "derived",
            "is_scanned_likely": "derived",
            "table_density": "derived",
            "image_count": "exact",
            "equation_likely": "exact",
            "language": "derived",
            "content_block_count": "exact",
            "content_type_counts": "exact",
            "asset_counts": "exact",
            "file_size_bytes": (base_profile or {}).get("field_confidences", {}).get("file_size_bytes", "exact"),
        },
    }
    return profile


def recommendation_from_parsed_content(
    current: dict[str, Any],
    parsed: dict[str, Any],
) -> dict[str, Any]:
    raw = parsed.get("raw") if isinstance(parsed.get("raw"), dict) else {}
    parser = raw.get("parser") or current.get("parser") or "mineru"
    parse_method = raw.get("parse_method") or current.get("parse_method") or "auto"
    indexing_mode = current.get("indexing_mode") or "full"
    parser_source = "raganything_request" if raw.get("parser") else current.get("source", {}).get("parser", "system_default")
    parse_method_source = (
        "raganything_request" if raw.get("parse_method") else current.get("source", {}).get("parse_method", "system_default")
    )
    return {
        "parser": parser,
        "parse_method": parse_method,
        "indexing_mode": indexing_mode,
        "reason": [
            f"parser={parser} from {parser_source}",
            f"parse_method={parse_method} from {parse_method_source}",
            f"indexing_mode={indexing_mode} from {current.get('source', {}).get('indexing_mode', 'system_default')}",
        ],
        "risk_flags": list(current.get("risk_flags") or []),
        "source": {
            "parser": parser_source,
            "parse_method": parse_method_source,
            "indexing_mode": current.get("source", {}).get("indexing_mode", "system_default"),
        },
    }


def _content_type_counts(content_list: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in content_list:
        if not isinstance(item, dict):
            key = "text"
        else:
            key = str(item.get("type") or "unknown").lower()
        counts[key] = counts.get(key, 0) + 1
    return counts


def _table_density_from_count(table_count: int, block_count: int) -> str:
    if table_count <= 0:
        return "none"
    if table_count >= 4:
        return "high"
    if table_count >= 2:
        return "medium"
    return "low"


def normalize_content_list(
    content_list: list[dict[str, Any]],
    include_text_traceable_chunks: bool = True,
    text_chunk_mode: str = "semantic",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    source_blocks: list[dict[str, Any]] = []
    assets: list[dict[str, Any]] = []
    chunks: list[dict[str, Any]] = []
    type_counts: dict[str, int] = {}

    for index, item in enumerate(content_list):
        if not isinstance(item, dict):
            item = {"type": "text", "text": str(item)}
        block_type = str(item.get("type") or "unknown").lower()
        type_counts[block_type] = type_counts.get(block_type, 0) + 1
        type_index = type_counts[block_type]
        block_id = f"block-{block_type}-{type_index}"
        asset_id: str | None = None
        text = _content_text(item)

        if block_type == "table":
            asset_id = f"asset-table-{type_index}"
            table = _table_json(item, block_id)
            assets.append(
                {
                    "id": asset_id,
                    "asset_type": "table",
                    "page_idx": _int_or_none(item.get("page_idx")),
                    "bbox": _bbox(item.get("bbox")),
                    "caption": _caption_text(item.get("table_caption")),
                    "ocr_text": "",
                    "table": table,
                    "raw": item,
                }
            )
        elif block_type in {"image", "chart", "drawing"}:
            asset_id = f"asset-{block_type}-{type_index}"
            caption = _caption_text(
                item.get("chart_caption")
                or item.get("image_caption")
                or item.get("img_caption")
                or item.get("caption")
            )
            ocr_text = str(item.get("ocr_text") or item.get("text") or "").strip()
            text = " ".join(part for part in (caption, ocr_text) if part).strip()
            assets.append(
                {
                    "id": asset_id,
                    "asset_type": "image",
                    "page_idx": _int_or_none(item.get("page_idx")),
                    "bbox": _bbox(item.get("bbox")),
                    "caption": caption,
                    "ocr_text": ocr_text,
                    "table": {},
                    "raw": item,
                }
            )

        source_blocks.append(
            {
                "id": block_id,
                "block_index": index,
                "page_idx": _int_or_none(item.get("page_idx")),
                "block_type": block_type,
                "text": text,
                "bbox": _bbox(item.get("bbox")),
                "asset_id": asset_id,
                "raw": item,
            }
        )
        if text and block_type in {"table", "image", "chart", "drawing", "equation"}:
            chunks.append(_traceable_chunk_from_blocks([source_blocks[-1]], len(chunks), block_type))

    if include_text_traceable_chunks:
        if text_chunk_mode == "block":
            chunks.extend(_build_block_text_traceable_chunks(source_blocks, len(chunks)))
        else:
            chunks.extend(_build_text_traceable_chunks(source_blocks, len(chunks)))
    chunks.sort(key=_chunk_source_order)
    for index, chunk in enumerate(chunks):
        chunk["chunk_index"] = index
    return source_blocks, assets, chunks


def _build_text_traceable_chunks(source_blocks: list[dict[str, Any]], start_index: int) -> list[dict[str, Any]]:
    text_blocks = [
        block
        for block in source_blocks
        if _is_traceable_text_block(block) and str(block.get("text") or "").strip()
    ]
    text_blocks.sort(key=_block_visual_key)
    chunks: list[dict[str, Any]] = []
    current: list[dict[str, Any]] = []

    for block in text_blocks:
        text = str(block.get("text") or "").strip()
        starts_new_unit = (
            _looks_like_date_range(text)
            or _looks_like_project_title(text)
            or (_starts_role_line(text) and _has_project_result(current))
        )
        if current and starts_new_unit:
            if not (_current_is_only_date(current) and _looks_like_project_title(text)):
                chunks.append(_traceable_chunk_from_blocks(current, start_index + len(chunks), "text"))
                current = []
        current.append(block)
        if _merged_text_length(current) > 900:
            chunks.append(_traceable_chunk_from_blocks(current, start_index + len(chunks), "text"))
            current = _continuation_context(current)

    if current:
        chunks.append(_traceable_chunk_from_blocks(current, start_index + len(chunks), "text"))
    return chunks


def _build_block_text_traceable_chunks(source_blocks: list[dict[str, Any]], start_index: int) -> list[dict[str, Any]]:
    text_blocks = [
        block
        for block in source_blocks
        if _is_traceable_text_block(block) and str(block.get("text") or "").strip()
    ]
    text_blocks.sort(key=_block_visual_key)
    return [
        _traceable_chunk_from_blocks([block], start_index + index, "text")
        for index, block in enumerate(text_blocks)
    ]


def _is_traceable_text_block(block: dict[str, Any]) -> bool:
    return str(block.get("block_type") or "").lower() in {"text", "list", "header"}


def _traceable_chunk_from_blocks(blocks: list[dict[str, Any]], chunk_index: int, source_type: str) -> dict[str, Any]:
    text = "\n".join(str(block.get("text") or "").strip() for block in blocks if str(block.get("text") or "").strip())
    pages = [block.get("page_idx") for block in blocks if block.get("page_idx") is not None]
    asset_ids = [block["asset_id"] for block in blocks if block.get("asset_id")]
    source_block_ids = [str(block["id"]) for block in blocks]
    return {
        "id": f"chunk-{source_type}-{chunk_index + 1}",
        "chunk_index": chunk_index,
        "text": text,
        "char_count": len(text),
        "source_type": source_type,
        "source_block_ids": source_block_ids,
        "source_block_indexes": [int(block.get("block_index") or 0) for block in blocks],
        "source_visual_order": min((_block_visual_key(block) for block in blocks), default=(10**9, 10**9, 10**9, 10**9)),
        "page_start": min(pages) if pages else None,
        "page_end": max(pages) if pages else None,
        "asset_ids": asset_ids,
        "quality_flags": [],
    }


def _chunk_source_order(chunk: dict[str, Any]) -> tuple[int, int, int, int]:
    visual_order = chunk.get("source_visual_order")
    if isinstance(visual_order, tuple) and len(visual_order) == 4:
        return visual_order
    indexes = chunk.get("source_block_indexes") or []
    if indexes:
        index = min(int(index) for index in indexes)
        return (10**9, 10**9, 10**9, index)
    return (10**9, 10**9, 10**9, int(chunk.get("chunk_index") or 0))


def _block_visual_key(block: dict[str, Any]) -> tuple[int, int, int, int]:
    page_idx = block.get("page_idx")
    bbox = block.get("bbox") or []
    block_index = int(block.get("block_index") or 0)
    page = int(page_idx) if isinstance(page_idx, int) else 10**6
    if isinstance(bbox, list) and len(bbox) >= 4:
        return (page, int(float(bbox[1]) * 100), int(float(bbox[0]) * 100), block_index)
    return (page, 10**9, 10**9, block_index)


def _merged_text_length(blocks: list[dict[str, Any]]) -> int:
    return sum(len(str(block.get("text") or "")) for block in blocks)


def _current_is_only_date(blocks: list[dict[str, Any]]) -> bool:
    return len(blocks) == 1 and _looks_like_date_range(str(blocks[0].get("text") or "").strip())


def _starts_role_line(text: str) -> bool:
    return text.startswith(("职位：", "角色："))


def _has_project_result(blocks: list[dict[str, Any]]) -> bool:
    return any(str(block.get("text") or "").strip().startswith("项目成果：") for block in blocks)


def _looks_like_date_range(text: str) -> bool:
    return bool(
        re.search(
            r"(?:19|20)\d{2}[./-]\d{1,2}\s*[-—–至到~]\s*(?:(?:19|20)\d{2}[./-]\d{1,2}|至今|现在|present|current)",
            text,
            re.IGNORECASE,
        )
    )




def _looks_like_project_title(text: str) -> bool:
    clean = text.strip()
    if not clean or len(clean) > 80:
        return False
    if "｜" in clean or "|" in clean:
        role_part = re.split(r"[｜|]", clean, maxsplit=1)[0]
        if any(token in role_part for token in ("经理", "工程师", "负责人", "职位")):
            return False
        return any(token in clean for token in ("项目", "项目集", "平台", "系统", "知识库", "工作流", "Agent", "AI"))
    return bool(re.search(r"(项目|项目集|平台|系统|知识库|工作流)$", clean))


def _continuation_context(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    context: list[dict[str, Any]] = []
    for block in reversed(blocks):
        text = str(block.get("text") or "").strip()
        if _is_continuation_context_line(text):
            context.append(block)
        if len(context) >= 3:
            break
    return list(reversed(context))


def _is_continuation_context_line(text: str) -> bool:
    if _looks_like_project_title(text):
        return True
    return text.startswith(
        (
            "职位：",
            "角色：",
            "项目内容：",
            "工作内容：",
            "主要工作内容：",
        )
    )


def _content_text(item: dict[str, Any]) -> str:
    for key in ("text", "table_body", "latex", "equation", "content", "caption"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    list_items = item.get("list_items")
    if isinstance(list_items, list):
        text = "\n".join(_list_item_text(part) for part in list_items if _list_item_text(part)).strip()
        if text:
            return text
    for key in ("image_caption", "img_caption", "chart_caption", "table_caption"):
        text = _caption_text(item.get(key))
        if text:
            return text
    return ""


def _list_item_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        for key in ("text", "content", "value"):
            item = value.get(key)
            if isinstance(item, str) and item.strip():
                return item.strip()
        nested = value.get("items")
        if isinstance(nested, list):
            return "\n".join(_list_item_text(item) for item in nested if _list_item_text(item)).strip()
    if isinstance(value, list):
        return "\n".join(_list_item_text(item) for item in value if _list_item_text(item)).strip()
    return ""


def _caption_text(value: Any) -> str:
    if isinstance(value, list):
        return " ".join(str(part) for part in value if str(part).strip()).strip()
    if isinstance(value, str):
        return value.strip()
    return ""


def _table_json(item: dict[str, Any], block_id: str) -> dict[str, Any]:
    body = str(item.get("table_body") or item.get("text") or "").strip()
    rows = table_rows_from_html(body) or table_rows_from_markdown(body)
    return {"rows": rows, "headers": [], "source_block_id": block_id}


def _bbox(value: Any) -> list[float]:
    if not isinstance(value, list):
        return []
    result = []
    for item in value:
        if isinstance(item, (int, float)):
            result.append(float(item))
    return result


def _int_or_none(value: Any) -> int | None:
    return value if isinstance(value, int) else None
