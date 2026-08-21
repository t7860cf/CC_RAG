from __future__ import annotations

import re
import zipfile
from html import unescape
from io import BytesIO
from typing import Any
from xml.etree import ElementTree


TEXT_EXTENSIONS = {".txt", ".md", ".markdown", ".csv", ".json"}
WORD_NAMESPACE = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
SHORT_CHUNK_CHARS = 80
LONG_CHUNK_CHARS = 1200


def build_chunk_previews(
    filename: str,
    content: bytes,
    content_type: str,
    max_chars: int = 1200,
) -> tuple[list[dict[str, Any]], str | None]:
    lower_name = filename.lower()
    try:
        if any(lower_name.endswith(extension) for extension in TEXT_EXTENSIONS) or content_type.startswith("text/"):
            text = content.decode("utf-8", errors="replace")
        elif lower_name.endswith(".docx"):
            text = extract_docx_text(content)
        elif lower_name.endswith(".pdf"):
            text = extract_pdf_text(content)
        else:
            return [], "该文件类型暂不支持产品侧 chunk 预览"
    except Exception as exc:
        return [], f"chunk 预览生成失败: {exc}"

    chunks = split_text(text, max_chars=max_chars)
    for chunk in chunks:
        chunk["source_name"] = filename
    if not chunks:
        return [], "未提取到可预览文本"
    return chunks, None


def split_text(text: str, max_chars: int = 1200) -> list[dict[str, Any]]:
    normalized = re.sub(r"\r\n?", "\n", text)
    paragraphs = [
        paragraph.strip()
        for paragraph in re.split(r"\n{2,}", normalized)
        if paragraph.strip()
    ]
    chunks: list[dict[str, Any]] = []
    current = ""
    for paragraph in paragraphs:
        candidate = paragraph if not current else f"{current}\n\n{paragraph}"
        if len(candidate) <= max_chars:
            current = candidate
            continue
        if current:
            chunks.append({"chunk_index": len(chunks), "content": current, "source_name": ""})
        while len(paragraph) > max_chars:
            chunks.append(
                {
                    "chunk_index": len(chunks),
                    "content": paragraph[:max_chars].strip(),
                    "source_name": "",
                }
            )
            paragraph = paragraph[max_chars:].strip()
        current = paragraph
    if current:
        chunks.append({"chunk_index": len(chunks), "content": current, "source_name": ""})
    return chunks


def analyze_chunk_quality(content: str) -> list[str]:
    text = content.strip()
    flags: list[str] = []
    if _looks_garbled(text):
        flags.append("possible_garbled")
    if _looks_like_noise(text):
        flags.append("possible_noise")
    if len(text) < SHORT_CHUNK_CHARS and not flags:
        flags.append("short")
    if len(text) > LONG_CHUNK_CHARS:
        flags.append("long")
    return flags


def summarize_chunk_quality(chunks: list[dict[str, Any]]) -> dict[str, Any]:
    texts = [str(chunk.get("content") or chunk.get("text") or "") for chunk in chunks]
    char_counts = [len(text) for text in texts]
    flag_sets = [analyze_chunk_quality(text) for text in texts]
    total_chunks = len(chunks)
    summary = {
        "total_chunks": total_chunks,
        "average_chars": int(sum(char_counts) / total_chunks) if total_chunks else 0,
        "min_chars": min(char_counts) if char_counts else 0,
        "max_chars": max(char_counts) if char_counts else 0,
        "short_chunks": sum("short" in flags for flags in flag_sets),
        "long_chunks": sum("long" in flags for flags in flag_sets),
        "possible_garbled_chunks": sum("possible_garbled" in flags for flags in flag_sets),
        "possible_noise_chunks": sum("possible_noise" in flags for flags in flag_sets),
        "warnings": [],
    }
    warnings: list[str] = []
    if total_chunks == 0:
        warnings.append("no_chunks")
    if summary["short_chunks"]:
        warnings.append("short_chunks_detected")
    if summary["long_chunks"]:
        warnings.append("long_chunks_detected")
    if summary["possible_garbled_chunks"]:
        warnings.append("possible_garbled_chunks_detected")
    if summary["possible_noise_chunks"]:
        warnings.append("possible_noise_chunks_detected")
    summary["warnings"] = warnings
    return summary


def _looks_garbled(text: str) -> bool:
    replacement_char = chr(0xFFFD)
    return "\\ufffd" in text or "锟斤拷" in text or replacement_char in text


def _looks_like_noise(text: str) -> bool:
    lower = text.lower()
    if "references" in lower or "bibliography" in lower or "参考文献" in text:
        return True
    if len(re.findall(r"\[\d+\]", text)) >= 2:
        return True
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if 0 < len(lines) <= 3 and all(re.fullmatch(r"\d+|page \d+", line.lower()) for line in lines):
        return True
    return False


def extract_docx_text(content: bytes) -> str:
    with zipfile.ZipFile(BytesIO(content)) as archive:
        xml_bytes = archive.read("word/document.xml")
    root = ElementTree.fromstring(xml_bytes)
    texts = [node.text or "" for node in root.iter(f"{WORD_NAMESPACE}t")]
    return unescape("\n".join(text for text in texts if text.strip()))


def extract_pdf_text(content: bytes) -> str:
    import fitz

    text_parts: list[str] = []
    with fitz.open(stream=content, filetype="pdf") as document:
        for page in document:
            text_parts.append(page.get_text("text"))
    return "\n\n".join(text_parts)
