from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .store import ProductStore


_SENSITIVE_KEYS = {
    "api_key",
    "apikey",
    "authorization",
    "prompt",
    "messages",
    "source_text",
    "source_content",
    "document_text",
    "full_text",
}


@dataclass(frozen=True)
class AuditContext:
    workspace: str = ""
    knowledge_base_id: str | None = None
    document_id: str | None = None
    chunk_id: str | None = None
    task_id: str | None = None
    query_id: str | None = None
    lifecycle_operation_id: str | None = None
    correlation_id: str | None = None


def redact_raw_payload(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            str(key): redact_raw_payload(item)
            for key, item in value.items()
            if str(key).lower() not in _SENSITIVE_KEYS
        }
    if isinstance(value, list):
        return [redact_raw_payload(item) for item in value]
    return value


class UsageAudit:
    def __init__(self, store: ProductStore):
        self._store = store

    def process(
        self,
        *,
        operation: str,
        status: str,
        context: AuditContext,
        provider: str = "product",
        model: str = "process",
        stage: str = "",
        elapsed_seconds: float = 0,
        error_message: str | None = None,
        raw: dict[str, Any] | None = None,
        source_event_id: str | None = None,
        attribution_method: str = "explicit",
    ) -> dict[str, Any]:
        return self._write(
            event_kind="process",
            provider=provider,
            model=model,
            operation=operation,
            status=status,
            context=context,
            stage=stage,
            elapsed_seconds=elapsed_seconds,
            error_message=error_message,
            raw=raw,
            source_event_id=source_event_id,
            attribution_method=attribution_method,
        )

    def model_call(
        self,
        *,
        provider: str,
        model: str,
        operation: str,
        status: str,
        context: AuditContext,
        stage: str = "",
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_tokens: int | None = None,
        cache_hit: bool = False,
        elapsed_seconds: float = 0,
        error_message: str | None = None,
        raw: dict[str, Any] | None = None,
        source_event_id: str | None = None,
        attribution_method: str = "explicit",
    ) -> dict[str, Any]:
        return self._write(
            event_kind="model_call",
            provider=provider,
            model=model,
            operation=operation,
            status=status,
            context=context,
            stage=stage,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            cache_hit=cache_hit,
            elapsed_seconds=elapsed_seconds,
            error_message=error_message,
            raw=raw,
            source_event_id=source_event_id,
            attribution_method=attribution_method,
        )

    def retry(
        self,
        *,
        operation: str,
        status: str,
        context: AuditContext,
        attempt: int,
        parent_event_id: str | None = None,
        stage: str = "",
        error_message: str | None = None,
        raw: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return self._write(
            event_kind="retry",
            provider="product",
            model="process",
            operation=operation,
            status=status,
            context=context,
            stage=stage,
            attempt=attempt,
            parent_event_id=parent_event_id,
            error_message=error_message,
            raw=raw,
        )

    def guard(
        self,
        *,
        operation: str,
        status: str,
        context: AuditContext,
        stage: str = "",
        error_message: str | None = None,
        raw: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return self._write(
            event_kind="guard",
            provider="product",
            model="guard",
            operation=operation,
            status=status,
            context=context,
            stage=stage,
            error_message=error_message,
            raw=raw,
        )

    def _write(
        self,
        *,
        event_kind: str,
        provider: str,
        model: str,
        operation: str,
        status: str,
        context: AuditContext,
        stage: str = "",
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_tokens: int | None = None,
        cache_hit: bool = False,
        elapsed_seconds: float = 0,
        error_message: str | None = None,
        raw: dict[str, Any] | None = None,
        source_event_id: str | None = None,
        parent_event_id: str | None = None,
        attempt: int = 1,
        attribution_method: str = "explicit",
    ) -> dict[str, Any]:
        has_model_tokens = event_kind == "model_call"
        return self._store.record_model_usage(
            provider=provider,
            model=model,
            operation=operation,
            status=status,
            prompt_tokens=prompt_tokens if has_model_tokens else 0,
            completion_tokens=completion_tokens if has_model_tokens else 0,
            total_tokens=total_tokens if has_model_tokens else 0,
            cache_hit=cache_hit if has_model_tokens else False,
            workspace=context.workspace,
            knowledge_base_id=context.knowledge_base_id,
            document_id=context.document_id,
            chunk_id=context.chunk_id,
            task_id=context.task_id,
            query_id=context.query_id,
            lifecycle_operation_id=context.lifecycle_operation_id,
            correlation_id=context.correlation_id,
            parent_event_id=parent_event_id,
            attempt=attempt,
            event_kind=event_kind,
            stage=stage,
            elapsed_seconds=elapsed_seconds,
            error_message=error_message,
            raw_json=redact_raw_payload(raw or {}),
            source_event_id=source_event_id,
            attribution_method=attribution_method,
        )
