from __future__ import annotations

from hashlib import md5
import json
import shutil
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

from .config import Settings


class SidecarPocError(RuntimeError):
    pass


def build_sidecar_from_content_list(
    *,
    content_list: list[dict[str, Any]],
    document_name: str,
    runtime_dir: Path,
    settings: Settings,
    source_output_dir: Path | None = None,
) -> dict[str, Any]:
    if not isinstance(content_list, list):
        raise SidecarPocError("content_list must be a JSON array")

    _add_lightrag_path(settings)
    try:
        from lightrag.parser.external.mineru.ir_builder import MinerUIRBuilder
        from lightrag.sidecar.writer import write_sidecar
    except Exception as exc:
        raise SidecarPocError(f"LightRAG sidecar modules unavailable: {exc}") from exc

    poc_id = f"sidecar-poc-{uuid4().hex[:12]}"
    raw_dir = runtime_dir / poc_id / "mineru_raw"
    parsed_dir = runtime_dir / poc_id / "lightrag_sidecar"
    raw_dir.mkdir(parents=True, exist_ok=True)
    _prepare_raw_bundle(raw_dir, content_list, source_output_dir)

    ir = MinerUIRBuilder().normalize_from_workdir(raw_dir, document_name=document_name)
    doc_id = _stable_doc_id(document_name, content_list)
    parsed = write_sidecar(ir, parsed_dir=parsed_dir, doc_id=doc_id, engine="raganything-mineru")
    blocks = _read_sidecar_blocks(Path(parsed["blocks_path"]))
    semantic_chunks = _semantic_chunks_from_blocks(blocks)

    return {
        "poc_id": poc_id,
        "document_name": document_name,
        "raw_dir": str(raw_dir),
        "parsed_dir": str(parsed_dir),
        "content_list_count": len(content_list),
        "content_type_counts": _content_type_counts(content_list),
        "content_list_preview": _content_list_preview(content_list),
        "sidecar": {
            "doc_id": parsed["doc_id"],
            "parse_format": parsed["parse_format"],
            "content": parsed["content"],
            "blocks_path": parsed["blocks_path"],
            "block_count": len(blocks),
            "blocks": blocks,
            "files": _sidecar_files(parsed_dir),
        },
        "semantic_chunks": semantic_chunks,
        "checks": _build_checks(parsed["content"], blocks, semantic_chunks),
    }


def _stable_doc_id(document_name: str, content_list: list[dict[str, Any]]) -> str:
    payload = json.dumps(
        {"document_name": document_name, "content_list": content_list},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return f"doc-{md5(payload.encode('utf-8')).hexdigest()}"


def _add_lightrag_path(settings: Settings) -> None:
    root = Path(settings.lightrag_server_root)
    if not root.exists():
        raise SidecarPocError(f"LightRAG root not found: {root}")
    root_text = str(root)
    if root_text not in sys.path:
        sys.path.insert(0, root_text)


def _prepare_raw_bundle(
    raw_dir: Path,
    content_list: list[dict[str, Any]],
    source_output_dir: Path | None,
) -> None:
    raw_dir.mkdir(parents=True, exist_ok=True)
    (raw_dir / "content_list.json").write_text(
        json.dumps(content_list, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    if source_output_dir and source_output_dir.exists():
        for target_name, patterns in {
            "full.md": ("full.md", "*.md"),
            "middle.json": ("middle.json", "*_middle.json"),
            "layout.pdf": ("layout.pdf", "*_layout.pdf"),
            "content_list_v2.json": ("content_list_v2.json", "*_content_list_v2.json"),
        }.items():
            _copy_first_matching(source_output_dir, raw_dir / target_name, patterns)
        _normalize_content_list_v2_for_lightrag(raw_dir / "content_list_v2.json")
        images_dir = source_output_dir / "images"
        if images_dir.is_dir():
            shutil.copytree(images_dir, raw_dir / "images", dirs_exist_ok=True)
    _copy_referenced_assets(content_list, raw_dir)


def _normalize_content_list_v2_for_lightrag(path: Path) -> None:
    if not path.is_file():
        return
    try:
        pages = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    if not isinstance(pages, list):
        return

    changed = False
    for page in pages:
        if not isinstance(page, list):
            continue
        for item in page:
            if not isinstance(item, dict) or str(item.get("type") or "").lower() not in {
                "image",
                "picture",
                "drawing",
                "chart",
            }:
                continue
            content = item.get("content") if isinstance(item.get("content"), dict) else {}
            image_source = content.get("image_source")
            image_path = ""
            if isinstance(image_source, dict):
                image_path = str(image_source.get("path") or image_source.get("src") or "").strip()
            elif isinstance(image_source, str):
                image_path = image_source.strip()
            if image_path and not (item.get("img_path") or item.get("path")):
                item["img_path"] = image_path
                changed = True

            captions = _content_list_v2_texts(
                content.get("image_caption") or content.get("chart_caption")
            )
            if captions and not item.get("image_caption"):
                item["image_caption"] = captions
                changed = True
            if captions and not str(item.get("caption") or "").strip():
                item["caption"] = " ".join(captions)
                changed = True

            footnotes = _content_list_v2_texts(
                content.get("image_footnote") or content.get("chart_footnote")
            )
            if footnotes and not item.get("image_footnote"):
                item["image_footnote"] = footnotes
                changed = True

    if changed:
        path.write_text(
            json.dumps(pages, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )


def _content_list_v2_texts(value: object) -> list[str]:
    if isinstance(value, str):
        text = value.strip()
        return [text] if text else []
    if not isinstance(value, list):
        return []
    texts: list[str] = []
    for item in value:
        if isinstance(item, dict):
            text = str(item.get("content") or item.get("text") or "").strip()
        else:
            text = str(item or "").strip()
        if text:
            texts.append(text)
    return texts


def _copy_first_matching(source_root: Path, target: Path, patterns: tuple[str, ...]) -> None:
    for pattern in patterns:
        matches = sorted(path for path in source_root.rglob(pattern) if path.is_file())
        if not matches:
            continue
        shutil.copyfile(matches[0], target)
        return


def _copy_referenced_assets(content_list: list[dict[str, Any]], raw_dir: Path) -> None:
    images_dir = raw_dir / "images"
    for item in content_list:
        for key in ("img_path", "image_path"):
            value = item.get(key)
            if not isinstance(value, str) or not value.strip():
                continue
            source = Path(value)
            if not source.is_file():
                continue
            images_dir.mkdir(parents=True, exist_ok=True)
            target = images_dir / source.name
            if source.resolve() != target.resolve():
                shutil.copyfile(source, target)


def _read_sidecar_blocks(blocks_path: Path) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    for line in blocks_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("type") == "content":
            blocks.append(row)
    return blocks


def _sidecar_files(parsed_dir: Path) -> list[dict[str, Any]]:
    files: list[dict[str, Any]] = []
    for path in sorted(parsed_dir.glob("*")):
        if path.is_file():
            files.append({"name": path.name, "path": str(path), "size": path.stat().st_size})
    return files


def _semantic_chunks_from_blocks(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    chunks = []
    for index, block in enumerate(blocks):
        content = str(block.get("content") or "").strip()
        if not content:
            continue
        positions = block.get("positions") if isinstance(block.get("positions"), list) else []
        chunks.append(
            {
                "id": f"poc-chunk-{index + 1}",
                "chunk_index": index,
                "content": content,
                "char_count": len(content),
                "heading": block.get("heading") or "",
                "parent_headings": block.get("parent_headings") or [],
                "positions": positions,
                "blockid": block.get("blockid"),
            }
        )
    return chunks


def _build_checks(
    merged_content: str,
    blocks: list[dict[str, Any]],
    semantic_chunks: list[dict[str, Any]],
) -> dict[str, Any]:
    joined_blocks = "\n\n".join(str(block.get("content") or "").strip() for block in blocks if block.get("content"))
    return {
        "block_count": len(blocks),
        "chunk_preview_count": len(semantic_chunks),
        "content_matches_blocks_join": merged_content == joined_blocks,
        "chunks_have_blockids": all(bool(chunk.get("blockid")) for chunk in semantic_chunks),
        "missing_blockid_count": sum(1 for chunk in semantic_chunks if not chunk.get("blockid")),
    }


def _content_type_counts(content_list: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in content_list:
        item_type = str(item.get("type") or item.get("label") or "unknown")
        counts[item_type] = counts.get(item_type, 0) + 1
    return counts


def _content_list_preview(content_list: list[dict[str, Any]]) -> list[dict[str, Any]]:
    preview = []
    for index, item in enumerate(content_list[:80]):
        preview.append(
            {
                "index": index,
                "type": item.get("type") or item.get("label") or "unknown",
                "page_idx": item.get("page_idx"),
                "text": _preview_text(item),
            }
        )
    return preview


def _preview_text(item: dict[str, Any]) -> str:
    for key in ("text", "table_body", "latex", "equation", "content", "caption"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:1000]
    for key in ("image_caption", "img_caption", "table_caption"):
        value = item.get(key)
        if isinstance(value, list):
            joined = " ".join(str(part) for part in value if str(part).strip()).strip()
            if joined:
                return joined[:1000]
        if isinstance(value, str) and value.strip():
            return value.strip()[:1000]
    return ""
