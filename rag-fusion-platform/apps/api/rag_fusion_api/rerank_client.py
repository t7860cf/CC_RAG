from __future__ import annotations

import json
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .config import Settings


class RerankClientError(RuntimeError):
    pass


class RerankHttpClient:
    def __init__(self, settings: Settings):
        self._settings = settings

    @property
    def enabled(self) -> bool:
        return bool(self._settings.rerank_api_key)

    def rerank(self, question: str, documents: list[str], top_n: int | None = None) -> list[tuple[int, float]]:
        if not self.enabled:
            raise RerankClientError("rerank api key is not configured")
        if not documents:
            return []

        body: dict[str, Any] = {
            "model": self._settings.rerank_model,
            "input": {
                "query": question,
                "documents": documents,
            },
            "parameters": {},
        }
        if top_n is not None:
            body["parameters"]["top_n"] = top_n

        request = Request(
            url=self._rerank_url(),
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._settings.rerank_api_key}",
            },
            method="POST",
        )

        try:
            with urlopen(request, timeout=self._settings.request_timeout_seconds) as response:
                raw = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="ignore")
            raise RerankClientError(f"rerank HTTP {exc.code}: {detail}") from exc
        except (URLError, TimeoutError) as exc:
            raise RerankClientError(f"rerank request failed: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise RerankClientError("rerank response was not valid JSON") from exc

        return _parse_rerank_results(raw)

    def _rerank_url(self) -> str:
        base_url = self._settings.rerank_base_url.rstrip("/")
        endpoint_path = self._settings.rerank_endpoint_path.strip("/")
        if not endpoint_path:
            return base_url
        return f"{base_url}/{endpoint_path}"


def _parse_rerank_results(raw: dict[str, Any]) -> list[tuple[int, float]]:
    output = raw.get("output")
    results = output.get("results") if isinstance(output, dict) else None
    if results is None:
        results = raw.get("results") or raw.get("data") or []
    parsed: list[tuple[int, float]] = []
    for item in results:
        if not isinstance(item, dict):
            continue
        index = item.get("index")
        score = item.get("relevance_score", item.get("score"))
        if index is None or score is None:
            continue
        parsed.append((int(index), float(score)))
    return parsed
