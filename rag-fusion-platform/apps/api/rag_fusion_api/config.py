from dataclasses import dataclass
import os
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[3]
WORKSPACE_ROOT = PROJECT_ROOT.parent
DEFAULT_LIGHTRAG_ROOT = WORKSPACE_ROOT / "upstream" / "LightRAG"
DEFAULT_RAG_ANYTHING_ROOT = WORKSPACE_ROOT / "upstream" / "RAG-Anything"
DEFAULT_OFFLINE_ASSETS_ROOT = Path("D:/RAG_OFFLINE_ASSETS")
DEFAULT_MINERU_MODEL_DIR = (
    DEFAULT_OFFLINE_ASSETS_ROOT / "models" / "mineru" / "MinerU2.5-Pro-2605-1.2B"
)
DEFAULT_DOCLING_ARTIFACTS_PATH = (
    DEFAULT_OFFLINE_ASSETS_ROOT / "models" / "docling" / "docling-models"
)
DEFAULT_PADDLEOCR_MODEL_DIR = DEFAULT_OFFLINE_ASSETS_ROOT / "models" / "paddleocr"
DEFAULT_LIBREOFFICE_INSTALLER_PATH = (
    DEFAULT_OFFLINE_ASSETS_ROOT
    / "installers"
    / "LibreOffice"
    / "LibreOffice_26.2.4_Win_x86-64.msi"
)
DEFAULT_MODELSCOPE_CACHE_DIR = DEFAULT_OFFLINE_ASSETS_ROOT / ".cache" / "modelscope"
DEFAULT_MINERU_PIPELINE_MODEL_DIR = (
    DEFAULT_MODELSCOPE_CACHE_DIR
    / "models"
    / "OpenDataLab"
    / "PDF-Extract-Kit-1___0"
)
DEFAULT_HF_HOME = DEFAULT_OFFLINE_ASSETS_ROOT / ".cache" / "huggingface"
DEFAULT_MINERU_TOOLS_CONFIG_JSON = PROJECT_ROOT / "runtime" / "mineru" / "mineru.json"
DEFAULT_FAST_LANGDETECT_MODEL_PATH = (
    DEFAULT_OFFLINE_ASSETS_ROOT / "models" / "fast_langdetect" / "lid.176.ftz"
)
DEFAULT_ALIYUN_RERANK_ENDPOINT = (
    "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank"
)
SUPPORTED_LIGHTRAG_RERANK_BINDINGS = {"null", "cohere", "jina", "aliyun"}


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _env_float(name: str) -> float | None:
    value = os.getenv(name)
    if value is None or not value.strip():
        return None
    return float(value)


def _env_rerank_api_key() -> str | None:
    return (
        os.getenv("RAG_FUSION_RERANK_API_KEY")
        or os.getenv("RERANK_BINDING_API_KEY")
        or os.getenv("RAG_FUSION_EMBEDDING_API_KEY")
        or os.getenv("EMBEDDING_BINDING_API_KEY")
    )


def _env_lightrag_rerank_binding(rerank_api_key: str | None) -> str | None:
    raw = os.getenv("RAG_FUSION_RERANK_BINDING") or os.getenv("RERANK_BINDING")
    if raw is None or not raw.strip():
        return "aliyun" if rerank_api_key else None
    binding = raw.strip().lower()
    if binding not in SUPPORTED_LIGHTRAG_RERANK_BINDINGS:
        supported = ", ".join(sorted(SUPPORTED_LIGHTRAG_RERANK_BINDINGS))
        raise ValueError(
            f"Unsupported RERANK_BINDING {raw!r}; LightRAG supports: {supported}"
        )
    return binding


def _env_lightrag_rerank_binding_host(binding: str | None) -> str | None:
    raw = os.getenv("RAG_FUSION_RERANK_BINDING_HOST") or os.getenv("RERANK_BINDING_HOST")
    if raw is not None and raw.strip():
        return raw.strip()
    if binding == "aliyun":
        return DEFAULT_ALIYUN_RERANK_ENDPOINT
    return None


@dataclass(frozen=True)
class Settings:
    app_name: str = "RAG Fusion API"
    lightrag_base_url: str = "http://127.0.0.1:9621"
    lightrag_api_key: str | None = None
    request_timeout_seconds: float = 180.0
    product_db_path: str = str(PROJECT_ROOT / "runtime" / "rag_fusion.sqlite3")
    lightrag_workspace_port_start: int = 9630
    lightrag_server_executable: str = str(
        DEFAULT_LIGHTRAG_ROOT / ".venv" / "Scripts" / "lightrag-server.exe"
    )
    lightrag_server_root: str = str(DEFAULT_LIGHTRAG_ROOT)
    rag_anything_root: str = str(DEFAULT_RAG_ANYTHING_ROOT)
    offline_assets_root: str = str(DEFAULT_OFFLINE_ASSETS_ROOT)
    mineru_model_dir: str = str(DEFAULT_MINERU_MODEL_DIR)
    docling_artifacts_path: str = str(DEFAULT_DOCLING_ARTIFACTS_PATH)
    paddleocr_model_dir: str = str(DEFAULT_PADDLEOCR_MODEL_DIR)
    libreoffice_installer_path: str = str(DEFAULT_LIBREOFFICE_INSTALLER_PATH)
    modelscope_cache_dir: str = str(DEFAULT_MODELSCOPE_CACHE_DIR)
    mineru_pipeline_model_dir: str = str(DEFAULT_MINERU_PIPELINE_MODEL_DIR)
    hf_home: str = str(DEFAULT_HF_HOME)
    mineru_model_source: str = "local"
    mineru_tools_config_json: str = str(DEFAULT_MINERU_TOOLS_CONFIG_JSON)
    mineru_backend: str = "pipeline"
    raganything_parse_timeout_seconds: int = 1800
    fast_langdetect_model_path: str = str(DEFAULT_FAST_LANGDETECT_MODEL_PATH)
    lightrag_workspace_runtime_root: str = str(
        PROJECT_ROOT / "runtime" / "lightrag-workspaces"
    )
    mineru_ir_granularity: str = "paragraph"
    lightrag_vlm_process_enable: bool = False
    tiktoken_cache_dir: str = str(PROJECT_ROOT / "runtime" / "tiktoken_cache")
    model_usage_log_path: str = str(PROJECT_ROOT / "runtime" / "model_usage.jsonl")
    lightrag_startup_timeout_seconds: float = 60.0
    lightrag_query_enable_rerank: bool = False
    rerank_base_url: str = DEFAULT_ALIYUN_RERANK_ENDPOINT
    rerank_endpoint_path: str = ""
    rerank_api_key: str | None = None
    rerank_binding: str | None = None
    rerank_binding_host: str | None = None
    rerank_model: str = "qwen3-rerank"
    min_rerank_score: float | None = None


def load_settings() -> Settings:
    timeout = os.getenv("RAG_FUSION_REQUEST_TIMEOUT_SECONDS", "180")
    rerank_api_key = _env_rerank_api_key()
    rerank_binding = _env_lightrag_rerank_binding(rerank_api_key)
    return Settings(
        lightrag_base_url=os.getenv(
            "LIGHTRAG_BASE_URL", "http://127.0.0.1:9621"
        ).rstrip("/"),
        lightrag_api_key=os.getenv("LIGHTRAG_API_KEY"),
        request_timeout_seconds=float(timeout),
        product_db_path=os.getenv(
            "RAG_FUSION_DB_PATH", str(PROJECT_ROOT / "runtime" / "rag_fusion.sqlite3")
        ),
        lightrag_workspace_port_start=int(
            os.getenv("LIGHTRAG_WORKSPACE_PORT_START", "9630")
        ),
        lightrag_server_executable=os.getenv(
            "LIGHTRAG_SERVER_EXECUTABLE",
            str(DEFAULT_LIGHTRAG_ROOT / ".venv" / "Scripts" / "lightrag-server.exe"),
        ),
        lightrag_server_root=os.getenv(
            "LIGHTRAG_SERVER_ROOT", str(DEFAULT_LIGHTRAG_ROOT)
        ),
        rag_anything_root=os.getenv(
            "RAG_ANYTHING_ROOT", str(DEFAULT_RAG_ANYTHING_ROOT)
        ),
        offline_assets_root=os.getenv(
            "RAG_FUSION_OFFLINE_ASSETS_ROOT", str(DEFAULT_OFFLINE_ASSETS_ROOT)
        ),
        mineru_model_dir=os.getenv("MINERU_MODEL_DIR", str(DEFAULT_MINERU_MODEL_DIR)),
        docling_artifacts_path=os.getenv(
            "DOCLING_ARTIFACTS_PATH", str(DEFAULT_DOCLING_ARTIFACTS_PATH)
        ),
        paddleocr_model_dir=os.getenv(
            "PADDLEOCR_MODEL_DIR", str(DEFAULT_PADDLEOCR_MODEL_DIR)
        ),
        libreoffice_installer_path=os.getenv(
            "LIBREOFFICE_INSTALLER_PATH", str(DEFAULT_LIBREOFFICE_INSTALLER_PATH)
        ),
        modelscope_cache_dir=os.getenv(
            "MODELSCOPE_CACHE", str(DEFAULT_MODELSCOPE_CACHE_DIR)
        ),
        mineru_pipeline_model_dir=os.getenv(
            "MINERU_PIPELINE_MODEL_DIR", str(DEFAULT_MINERU_PIPELINE_MODEL_DIR)
        ),
        hf_home=os.getenv("HF_HOME", str(DEFAULT_HF_HOME)),
        mineru_model_source=os.getenv("MINERU_MODEL_SOURCE", "local"),
        mineru_tools_config_json=os.getenv(
            "MINERU_TOOLS_CONFIG_JSON", str(DEFAULT_MINERU_TOOLS_CONFIG_JSON)
        ),
        mineru_backend=os.getenv("MINERU_BACKEND", "pipeline"),
        raganything_parse_timeout_seconds=int(
            os.getenv("RAG_ANYTHING_PARSE_TIMEOUT_SECONDS", "1800")
        ),
        fast_langdetect_model_path=os.getenv(
            "FTLANG_SMALL_MODEL", str(DEFAULT_FAST_LANGDETECT_MODEL_PATH)
        ),
        lightrag_workspace_runtime_root=os.getenv(
            "LIGHTRAG_WORKSPACE_RUNTIME_ROOT",
            str(PROJECT_ROOT / "runtime" / "lightrag-workspaces"),
        ),
        mineru_ir_granularity=os.getenv("MINERU_IR_GRANULARITY", "paragraph").strip(),
        lightrag_vlm_process_enable=_env_bool(
            "RAG_FUSION_VLM_PROCESS_ENABLE",
            _env_bool("VLM_PROCESS_ENABLE", False),
        ),
        tiktoken_cache_dir=os.getenv(
            "TIKTOKEN_CACHE_DIR", str(PROJECT_ROOT / "runtime" / "tiktoken_cache")
        ),
        model_usage_log_path=os.getenv(
            "RAG_FUSION_MODEL_USAGE_LOG",
            str(PROJECT_ROOT / "runtime" / "model_usage.jsonl"),
        ),
        lightrag_startup_timeout_seconds=float(
            os.getenv("LIGHTRAG_STARTUP_TIMEOUT_SECONDS", "60")
        ),
        lightrag_query_enable_rerank=_env_bool("LIGHTRAG_QUERY_ENABLE_RERANK", False),
        rerank_base_url=os.getenv(
            "RAG_FUSION_RERANK_BASE_URL",
            DEFAULT_ALIYUN_RERANK_ENDPOINT,
        ).rstrip("/"),
        rerank_endpoint_path=os.getenv("RAG_FUSION_RERANK_ENDPOINT_PATH", "").strip("/"),
        rerank_api_key=rerank_api_key,
        rerank_binding=rerank_binding,
        rerank_binding_host=_env_lightrag_rerank_binding_host(rerank_binding),
        rerank_model=(
            os.getenv("RAG_FUSION_RERANK_MODEL")
            or os.getenv("RERANK_MODEL")
            or "qwen3-rerank"
        ),
        min_rerank_score=_env_float("MIN_RERANK_SCORE"),
    )
