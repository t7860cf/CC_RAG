from __future__ import annotations

from datetime import datetime, timezone
import os
from pathlib import Path
from typing import Any

from .config import Settings
from .sidecar_poc import _add_lightrag_path, _prepare_raw_bundle


class LightRagMineruStageError(RuntimeError):
    pass


def stage_mineru_raw_bundle_for_lightrag(
    *,
    settings: Settings,
    backend: dict[str, Any],
    source_file: Path,
    document_name: str,
    content_list: list[dict[str, Any]],
    source_output_dir: Path | None = None,
) -> dict[str, Any]:
    if backend.get("is_legacy") or not backend.get("workspace"):
        return {"status": "skipped", "reason": "legacy_lightrag_backend"}
    if not content_list:
        return {"status": "skipped", "reason": "empty_content_list"}
    if not source_file.is_file():
        raise LightRagMineruStageError(f"source file not found: {source_file}")

    _add_lightrag_path(settings)
    try:
        from lightrag.parser.external.mineru.cache import (
            clear_dir_contents,
            compute_size_and_hash,
            current_mineru_options_signature,
            raw_dir_for_parsed_dir,
        )
        from lightrag.parser.external.mineru.manifest import (
            Manifest,
            ManifestFile,
            write_manifest,
        )
        from lightrag.utils_pipeline import (
            normalize_document_file_path,
            parsed_artifact_dir_for,
        )
    except Exception as exc:
        raise LightRagMineruStageError(
            f"LightRAG MinerU cache modules unavailable: {exc}"
        ) from exc

    workspace = str(backend["workspace"])
    input_dir = (
        Path(settings.lightrag_workspace_runtime_root)
        / workspace
        / "inputs"
        / workspace
    )
    filename = _sanitize_lightrag_filename(document_name, input_dir)
    parsed_dir = parsed_artifact_dir_for(
        normalize_document_file_path(filename),
        parent_hint=input_dir,
    )
    raw_dir = raw_dir_for_parsed_dir(parsed_dir)
    raw_dir.mkdir(parents=True, exist_ok=True)
    clear_dir_contents(raw_dir)
    _prepare_raw_bundle(raw_dir, content_list, source_output_dir)

    content_list_path = raw_dir / "content_list.json"
    if not content_list_path.is_file():
        raise LightRagMineruStageError("content_list.json was not staged")

    source_size, source_hash = compute_size_and_hash(source_file)
    content_size, content_hash = compute_size_and_hash(content_list_path)
    files = _manifest_files(raw_dir, content_list_path)
    manifest = Manifest(
        source_content_hash=source_hash,
        source_size_bytes=source_size,
        source_filename_at_parse=filename,
        critical_file=ManifestFile(
            path="content_list.json",
            size=content_size,
            sha256=content_hash,
        ),
        files=files,
        total_size_bytes=content_size + sum(item.size for item in files),
        task_id="rag-fusion-prestage",
        api_mode=os.getenv("MINERU_API_MODE", ""),
        engine_version=os.getenv("MINERU_ENGINE_VERSION", ""),
        endpoint_signature="",
        options_signature=current_mineru_options_signature(),
        downloaded_at=datetime.now(timezone.utc).isoformat(),
    )
    write_manifest(raw_dir, manifest)
    return {
        "status": "staged",
        "filename": filename,
        "raw_dir": str(raw_dir),
        "parsed_dir": str(parsed_dir),
        "content_list_count": len(content_list),
    }


def _manifest_files(raw_dir: Path, content_list_path: Path) -> list[Any]:
    files = []
    for path in sorted(raw_dir.rglob("*")):
        if not path.is_file():
            continue
        if path == content_list_path or path.name == "_manifest.json":
            continue
        files.append(
            _manifest_file(
                relative_path=path.relative_to(raw_dir).as_posix(),
                size=path.stat().st_size,
            )
        )
    return files


def _manifest_file(*, relative_path: str, size: int) -> Any:
    from lightrag.parser.external.mineru.manifest import ManifestFile

    return ManifestFile(path=relative_path, size=size)


def _sanitize_lightrag_filename(filename: str, input_dir: Path) -> str:
    clean_name = str(filename or "").replace("/", "").replace("\\", "")
    clean_name = clean_name.replace("..", "")
    clean_name = "".join(c for c in clean_name if ord(c) >= 32 and c != "\x7f")
    clean_name = clean_name.strip().strip(".")
    if not clean_name:
        raise LightRagMineruStageError("invalid document filename")
    final_path = (input_dir / clean_name).resolve()
    try:
        final_path.relative_to(input_dir.resolve())
    except ValueError as exc:
        raise LightRagMineruStageError("unsafe document filename") from exc
    return clean_name
