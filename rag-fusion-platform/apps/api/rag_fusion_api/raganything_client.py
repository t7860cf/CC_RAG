from __future__ import annotations

import json
import sys
import os
import shutil
from pathlib import Path
from typing import Any

from .config import Settings


def inspect_rag_anything(settings: Settings) -> dict[str, Any]:
    root = Path(settings.rag_anything_root)
    package_init = root / "raganything" / "__init__.py"
    example_entry = root / "examples" / "raganything_example.py"
    checks = {
        "root_exists": root.exists(),
        "package_exists": package_init.exists(),
        "example_entry_exists": example_entry.exists(),
    }
    status = "unconfigured"
    if checks["root_exists"]:
        status = "configured"
    if all(checks.values()):
        status = "available"
    return {
        "status": status,
        "root": str(root),
        "checks": checks,
        "message": _message(status),
    }


def _message(status: str) -> str:
    if status == "available":
        return "RAG-Anything adapter source is available for future content_list integration."
    if status == "configured":
        return "RAG-Anything root is configured, but package or example entry is incomplete."
    return "RAG-Anything root is not configured or does not exist."


class RagAnythingParserError(RuntimeError):
    pass


OFFICE_DOCUMENT_EXTENSIONS = {".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx"}


class RagAnythingDocumentParser:
    def __init__(self, settings: Settings):
        self._settings = settings

    async def parse_file(
        self,
        file_path: Path,
        output_dir: Path,
        parser: str,
        parse_method: str,
    ) -> dict[str, Any]:
        self._add_upstream_paths()
        self._ensure_office_converter(file_path)
        try:
            from raganything import RAGAnything, RAGAnythingConfig
        except ModuleNotFoundError as exc:
            raise RagAnythingParserError(
                f"RAG-Anything dependency missing: {exc.name}"
            ) from exc
        except Exception as exc:
            raise RagAnythingParserError(f"RAG-Anything import failed: {exc}") from exc

        output_dir.mkdir(parents=True, exist_ok=True)
        working_dir = output_dir.parent / "_raganything_working"
        working_dir.mkdir(parents=True, exist_ok=True)
        config = RAGAnythingConfig(
            working_dir=str(working_dir),
            parser_output_dir=str(output_dir),
            parser=parser,
            parse_method=parse_method,
            display_content_stats=False,
        )
        rag = RAGAnything(config=config)
        try:
            parser_kwargs = self._parser_kwargs(parser)
            content_list, doc_id = await rag.parse_document(
                file_path=str(file_path),
                output_dir=str(output_dir),
                parse_method=parse_method,
                display_stats=False,
                **parser_kwargs,
            )
        except Exception as exc:
            recovered = self._recover_partial_parse(
                output_dir=output_dir,
                parser=parser,
                parse_method=parse_method,
                parser_kwargs=parser_kwargs,
                parse_error=exc,
            )
            if recovered is not None:
                return recovered
            raise RagAnythingParserError(f"RAG-Anything parse failed: {exc}") from exc
        finally:
            finalize = getattr(rag, "finalize_storages", None)
            if finalize is not None:
                try:
                    await finalize()
                except Exception:
                    pass

        return {
            "doc_id": doc_id,
            "content_list": content_list,
            "enhanced_markdown": "",
            "raw": {
                "parser": parser,
                "parse_method": parse_method,
                "output_dir": str(output_dir),
                "parser_kwargs": parser_kwargs,
            },
        }

    def _recover_partial_parse(
        self,
        output_dir: Path,
        parser: str,
        parse_method: str,
        parser_kwargs: dict[str, Any],
        parse_error: Exception,
    ) -> dict[str, Any] | None:
        if not output_dir.exists():
            return None
        content_jsons = sorted(
            output_dir.rglob("*_content_list.json"),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
        for content_json in content_jsons:
            try:
                content_list = json.loads(content_json.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(content_list, list):
                continue
            markdown_path = content_json.with_name(
                content_json.name.replace("_content_list.json", ".md")
            )
            markdown = ""
            if markdown_path.exists():
                try:
                    markdown = markdown_path.read_text(encoding="utf-8")
                except OSError:
                    markdown = ""
            return {
                "doc_id": output_dir.name,
                "content_list": content_list,
                "enhanced_markdown": markdown,
                "raw": {
                    "parser": parser,
                    "parse_method": parse_method,
                    "output_dir": str(output_dir),
                    "parser_kwargs": parser_kwargs,
                    "recovered_from_output_dir": True,
                    "recovered_content_list_json": str(content_json),
                    "parse_error": str(parse_error),
                },
            }
        return None

    def _add_upstream_paths(self) -> None:
        rag_anything_root = Path(self._settings.rag_anything_root)
        lightrag_root = Path(self._settings.lightrag_server_root)
        for root in (lightrag_root, rag_anything_root):
            root_text = str(root)
            if root.exists() and root_text not in sys.path:
                sys.path.insert(0, root_text)
        for path_entry in self._subprocess_path_entries():
            current_path = os.environ.get("PATH", "")
            if path_entry not in current_path.split(os.pathsep):
                os.environ["PATH"] = path_entry + os.pathsep + current_path
        for key, value in self._model_environment().items():
            if value:
                os.environ.setdefault(key, value)
        self._patch_fast_langdetect_model_path()
        self._ensure_mineru_tools_config()

    def _subprocess_path_entries(self) -> list[str]:
        entries = [str(Path(sys.executable).resolve().parent)]
        configured_libreoffice_dir = os.getenv("LIBREOFFICE_PROGRAM_DIR")
        candidates = [
            Path(self._settings.offline_assets_root) / "tools" / "LibreOffice_26.2.4" / "program",
            Path("C:/Program Files/LibreOffice/program"),
            Path("C:/Program Files (x86)/LibreOffice/program"),
        ]
        if configured_libreoffice_dir:
            candidates.insert(0, Path(configured_libreoffice_dir))
        for candidate in candidates:
            if str(candidate) and candidate.exists():
                entries.append(str(candidate))
        return entries

    def _ensure_office_converter(self, file_path: Path) -> None:
        if file_path.suffix.lower() not in OFFICE_DOCUMENT_EXTENSIONS:
            return
        if self._soffice_executable():
            return
        raise RagAnythingParserError(
            "DOCX/Office parsing requires LibreOffice soffice. "
            "Install LibreOffice, add soffice to PATH, or set LIBREOFFICE_PROGRAM_DIR/SOFFICE_PATH. "
            "PDF parsing is not affected."
        )

    def _soffice_executable(self) -> str | None:
        configured = os.getenv("SOFFICE_PATH")
        if configured:
            path = Path(configured)
            if path.exists():
                return str(path)
        found = shutil.which("soffice")
        if found:
            return found
        for path_entry in self._subprocess_path_entries():
            candidate = Path(path_entry) / "soffice.exe"
            if candidate.exists():
                return str(candidate)
        return None

    def _model_environment(self) -> dict[str, str]:
        return {
            "RAG_FUSION_OFFLINE_ASSETS_ROOT": self._settings.offline_assets_root,
            "MINERU_MODEL_DIR": self._settings.mineru_model_dir,
            "DOCLING_ARTIFACTS_PATH": self._settings.docling_artifacts_path,
            "PADDLEOCR_MODEL_DIR": self._settings.paddleocr_model_dir,
            "LIBREOFFICE_INSTALLER_PATH": self._settings.libreoffice_installer_path,
            "MODELSCOPE_CACHE": self._settings.modelscope_cache_dir,
            "MINERU_PIPELINE_MODEL_DIR": self._settings.mineru_pipeline_model_dir,
            "HF_HOME": self._settings.hf_home,
            "MINERU_MODEL_SOURCE": self._settings.mineru_model_source,
            "MINERU_TOOLS_CONFIG_JSON": self._settings.mineru_tools_config_json,
            "MINERU_BACKEND": self._settings.mineru_backend,
            "FTLANG_SMALL_MODEL": self._settings.fast_langdetect_model_path,
        }

    def _parser_kwargs(self, parser: str) -> dict[str, Any]:
        normalized_parser = parser.lower()
        if normalized_parser == "docling" and self._settings.docling_artifacts_path:
            return {"artifacts_path": self._settings.docling_artifacts_path}
        if normalized_parser == "mineru" and self._settings.mineru_backend:
            return {
                "backend": self._settings.mineru_backend,
                "timeout": self._settings.raganything_parse_timeout_seconds,
            }
        return {}

    def _patch_fast_langdetect_model_path(self) -> None:
        if not self._settings.fast_langdetect_model_path:
            return
        try:
            from fast_langdetect.ft_detect import infer
        except ModuleNotFoundError:
            return
        infer.LOCAL_SMALL_MODEL_PATH = Path(self._settings.fast_langdetect_model_path)

    def _ensure_mineru_tools_config(self) -> None:
        config_path = Path(self._settings.mineru_tools_config_json)
        if not self._settings.mineru_model_dir or not config_path:
            return
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config: dict[str, Any] = {}
        if config_path.exists():
            try:
                existing = json.loads(config_path.read_text(encoding="utf-8"))
                if isinstance(existing, dict):
                    config = existing
            except json.JSONDecodeError:
                config = {}
        config.setdefault("config_version", "1.3.2")
        config["model-source"] = self._settings.mineru_model_source
        models_dir = config.get("models-dir")
        if not isinstance(models_dir, dict):
            models_dir = {}
        models_dir["vlm"] = self._settings.mineru_model_dir
        if self._settings.mineru_pipeline_model_dir:
            models_dir.setdefault("pipeline", self._settings.mineru_pipeline_model_dir)
        config["models-dir"] = models_dir
        config_path.write_text(
            json.dumps(config, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
