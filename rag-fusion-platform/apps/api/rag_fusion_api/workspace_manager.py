from __future__ import annotations

import os
from pathlib import Path
from subprocess import Popen, STDOUT, TimeoutExpired
from threading import Lock
from time import monotonic, sleep
from typing import Any, BinaryIO
from urllib.error import URLError
from urllib.request import Request, urlopen

from .config import Settings
from .lightrag_client import LightRagClientError


class LightRagWorkspaceManager:
    def __init__(self, settings: Settings):
        self._settings = settings
        self._lock = Lock()
        self._processes: dict[str, Popen] = {}
        self._logs: dict[str, BinaryIO] = {}

    def close(self) -> None:
        for log_handle in self._logs.values():
            log_handle.close()
        self._logs.clear()

    def stop(self, backend: dict[str, Any]) -> None:
        if backend.get("is_legacy") or not backend.get("workspace"):
            return
        workspace = str(backend["workspace"])
        with self._lock:
            process = self._processes.pop(workspace, None)
            if process is not None and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)
            log_handle = self._logs.pop(workspace, None)
            if log_handle is not None:
                log_handle.close()

    def ensure_running(self, backend: dict[str, Any]) -> None:
        if backend["is_legacy"] or self._is_healthy(backend["base_url"]):
            return

        workspace = str(backend["workspace"])
        with self._lock:
            if self._is_healthy(backend["base_url"]):
                return
            process = self._processes.get(workspace)
            if process is None or process.poll() is not None:
                process = self._start(backend)

            deadline = monotonic() + self._settings.lightrag_startup_timeout_seconds
            while monotonic() < deadline:
                if process.poll() is not None:
                    raise LightRagClientError(
                        f"LightRAG workspace {workspace} exited during startup"
                    )
                if self._is_healthy(backend["base_url"]):
                    return
                sleep(0.25)

        raise LightRagClientError(
            f"LightRAG workspace {workspace} did not become ready"
        )

    def _start(self, backend: dict[str, Any]) -> Popen:
        executable = Path(self._settings.lightrag_server_executable)
        if not executable.is_file():
            raise LightRagClientError(f"LightRAG server not found: {executable}")

        workspace = str(backend["workspace"])
        runtime = Path(self._settings.lightrag_workspace_runtime_root) / workspace
        storage_dir = runtime / "storage"
        input_dir = runtime / "inputs"
        log_dir = runtime / "logs"
        for path in (storage_dir, input_dir, log_dir):
            path.mkdir(parents=True, exist_ok=True)

        env = os.environ.copy()
        env.update(
            {
                "PYTHONIOENCODING": "utf-8",
                "TIKTOKEN_CACHE_DIR": self._settings.tiktoken_cache_dir,
                "LOG_DIR": str(log_dir),
                "WORKING_DIR": str(storage_dir),
                "INPUT_DIR": str(input_dir),
                "EMBEDDING_TIMEOUT": "180",
                "EMBEDDING_BATCH_NUM": "4",
                "EMBEDDING_FUNC_MAX_ASYNC": "2",
                "ENABLE_LLM_CACHE": "false",
                "ENABLE_LLM_CACHE_FOR_EXTRACT": "true",
                "MINERU_IR_GRANULARITY": self._settings.mineru_ir_granularity,
                "VLM_PROCESS_ENABLE": (
                    "true" if self._settings.lightrag_vlm_process_enable else "false"
                ),
                "RAG_FUSION_MODEL_USAGE_LOG": self._settings.model_usage_log_path,
                "RAG_FUSION_WORKSPACE": workspace,
            }
        )
        env.update(self._native_rerank_env())
        command = [
            str(executable),
            "--host",
            "127.0.0.1",
            "--port",
            str(backend["port"]),
            "--workspace",
            workspace,
        ]
        log_handle = (log_dir / "lightrag.log").open("ab")
        process = Popen(
            command,
            cwd=self._settings.lightrag_server_root,
            env=env,
            stdout=log_handle,
            stderr=STDOUT,
            creationflags=getattr(__import__("subprocess"), "CREATE_NO_WINDOW", 0),
        )
        self._processes[workspace] = process
        self._logs[workspace] = log_handle
        return process

    def _native_rerank_env(self) -> dict[str, str]:
        env = {"RERANK_MODEL": self._settings.rerank_model}
        if self._settings.rerank_binding:
            env["RERANK_BINDING"] = self._settings.rerank_binding
        if self._settings.rerank_api_key:
            env["RERANK_BINDING_API_KEY"] = self._settings.rerank_api_key
        if self._settings.rerank_binding_host:
            env["RERANK_BINDING_HOST"] = self._settings.rerank_binding_host
        if self._settings.min_rerank_score is not None:
            env["MIN_RERANK_SCORE"] = str(self._settings.min_rerank_score)
        return env

    @staticmethod
    def _is_healthy(base_url: str) -> bool:
        request = Request(f"{base_url.rstrip('/')}/health", method="GET")
        try:
            with urlopen(request, timeout=2):
                return True
        except (OSError, URLError):
            return False
