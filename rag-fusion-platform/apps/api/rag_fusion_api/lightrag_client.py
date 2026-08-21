from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import re
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen
from uuid import uuid4

from .config import Settings
from .models import PipelineStatus, QueryResponse, SubmitDocumentResult, TrackStatus


REQUIRED_EVIDENCE_BINDING_VERSION = "chunk-bindings-v18"


class LightRagClientError(RuntimeError):
    pass


@dataclass(frozen=True)
class DeleteDocumentResult:
    status: str
    message: str
    raw: dict[str, Any]


def _lightrag_upload_filename(
    filename: str,
    indexing_mode: str = "full",
    parser: str | None = None,
    analyze_images: bool = False,
) -> str:
    engine = _parser_hint_engine(parser)
    options = _process_options(indexing_mode, engine, analyze_images)
    if not engine and not options:
        return filename
    if engine and options:
        hint = f"{engine}-{options}"
    elif engine:
        hint = engine
    else:
        hint = f"-{options}"
    stem, separator, suffix = filename.rpartition(".")
    return f"{stem}.[{hint}].{suffix}" if separator else f"{filename}.[{hint}]"


def _process_options(indexing_mode: str, engine: str, analyze_images: bool = False) -> str:
    mode = str(indexing_mode or "full").strip().lower()
    if mode == "quick":
        return "!R"
    if engine == "mineru":
        return "Pi!" if analyze_images else "P!"
    return ""


def _parser_hint_engine(parser: str | None) -> str:
    normalized = str(parser or "").strip().lower().replace("_", "-")
    if normalized in {"", "legacy", "plain text", "plain-text"}:
        return ""
    if not re.fullmatch(r"[a-z0-9-]+", normalized):
        return ""
    return normalized


class LightRagHttpClient:
    def __init__(self, settings: Settings):
        self._settings = settings

    def insert_texts(self, texts: list[str], file_sources: list[str]) -> SubmitDocumentResult:
        raw = self._request_json(
            "POST",
            "/documents/texts",
            {"texts": texts, "file_sources": file_sources},
        )
        task_id = str(raw.get("track_id") or "")
        if not task_id:
            raise LightRagClientError("LightRAG did not return track_id for /documents/texts")

        return SubmitDocumentResult(
            document_id=file_sources[0],
            task_id=task_id,
            raw=raw,
        )

    def upload_file(
        self,
        filename: str,
        content: bytes,
        content_type: str,
        indexing_mode: str = "full",
        parser: str | None = None,
    ) -> SubmitDocumentResult:
        upload_filename = self.upload_filename(filename, indexing_mode, parser)

        raw = self._request_multipart_json(
            "POST",
            "/documents/upload",
            upload_filename,
            content,
            content_type,
        )
        task_id = str(raw.get("track_id") or "")
        if not task_id:
            raise LightRagClientError("LightRAG did not return track_id for /documents/upload")

        return SubmitDocumentResult(
            document_id=filename,
            task_id=task_id,
            raw=raw,
        )

    def upload_filename(
        self,
        filename: str,
        indexing_mode: str = "full",
        parser: str | None = None,
    ) -> str:
        return _lightrag_upload_filename(
            filename,
            indexing_mode,
            parser,
            analyze_images=self._settings.lightrag_vlm_process_enable,
        )

    def list_documents(self) -> list[dict[str, Any]]:
        raw = self._request_json("GET", "/documents")
        statuses = raw.get("statuses") if isinstance(raw.get("statuses"), dict) else {}
        documents: list[dict[str, Any]] = []
        for status_docs in statuses.values():
            if isinstance(status_docs, list):
                documents.extend(item for item in status_docs if isinstance(item, dict))
        return documents

    def get_document_status(self, doc_id: str) -> dict[str, Any] | None:
        return next(
            (document for document in self.list_documents() if str(document.get("id") or "") == doc_id),
            None,
        )

    def delete_document(
        self,
        doc_ids: list[str],
        *,
        delete_file: bool = False,
        delete_llm_cache: bool = False,
    ) -> DeleteDocumentResult:
        raw = self._request_json(
            "DELETE",
            "/documents/delete_document",
            {
                "doc_ids": doc_ids,
                "delete_file": delete_file,
                "delete_llm_cache": delete_llm_cache,
            },
        )
        return DeleteDocumentResult(
            status=str(raw.get("status") or "unknown"),
            message=str(raw.get("message") or ""),
            raw=raw,
        )

    def get_pipeline_status(self) -> PipelineStatus:
        raw = self._request_json("GET", "/documents/pipeline_status")
        return PipelineStatus(
            busy=bool(raw.get("busy", False)),
            latest_message=raw.get("latest_message"),
            docs=int(raw.get("docs") or 0),
            current_batch=int(raw.get("cur_batch") or 0),
            total_batches=int(raw.get("batchs") or 0),
            raw=raw,
        )

    def get_track_status(self, task_id: str) -> TrackStatus:
        raw = self._request_json("GET", f"/documents/track_status/{task_id}")
        documents = raw.get("documents") or []
        status = "unknown"
        if documents:
            statuses = [str(document.get("status") or "").lower() for document in documents]
            complete_statuses = {"processed", "completed", "succeeded", "indexed"}
            failed_statuses = {"failed", "error"}
            if statuses and all(item in complete_statuses for item in statuses):
                status = "processed"
            elif any(item in failed_statuses for item in statuses):
                status = "failed"
            elif any(item in {"processing", "parsing", "analyzing", "pending"} for item in statuses):
                status = "processing"
            else:
                status = str(documents[0].get("status") or status)

        return TrackStatus(
            task_id=str(raw.get("track_id") or task_id),
            status=status,
            total_count=int(raw.get("total_count") or len(documents)),
            documents=documents,
            raw=raw,
        )

    def reprocess_abnormal_documents(self) -> dict[str, Any]:
        return self._request_json("POST", "/documents/reprocess_failed")

    def query_data(
        self,
        question: str,
        mode: str,
        top_k: int | None,
        *,
        chunk_top_k: int | None = None,
        enable_rerank: bool | None = None,
        hl_keywords: list[str] | None = None,
        ll_keywords: list[str] | None = None,
        max_entity_tokens: int | None = None,
        max_relation_tokens: int | None = None,
        max_total_tokens: int | None = None,
        include_references: bool | None = True,
        include_chunk_content: bool | None = True,
        user_prompt: str | None = None,
        answer_query: str | None = None,
        document_ids: list[str] | None = None,
    ) -> QueryResponse:
        answer_raw = self._request_json(
            "POST",
            "/query",
            self._build_query_payload(
                question,
                mode,
                top_k,
                chunk_top_k=chunk_top_k,
                enable_rerank=enable_rerank,
                hl_keywords=hl_keywords,
                ll_keywords=ll_keywords,
                max_entity_tokens=max_entity_tokens,
                max_relation_tokens=max_relation_tokens,
                max_total_tokens=max_total_tokens,
                include_references=include_references,
                include_chunk_content=include_chunk_content,
                user_prompt=user_prompt,
                answer_query=answer_query,
                document_ids=document_ids,
                include_retrieval_data=True,
                citation_mode="chunk_bindings",
            ),
        )

        answer = answer_raw.get("response")
        if not isinstance(answer, str):
            raise LightRagClientError("LightRAG /query did not return response text")

        retrieval_data = answer_raw.get("data") if isinstance(answer_raw.get("data"), dict) else None
        citations = self._extract_bound_citations(answer_raw)
        raw: dict[str, Any] = {"answer": answer_raw}
        if retrieval_data is not None:
            raw["data"] = retrieval_data
            raw["retrieval"] = {"data": retrieval_data}
        return QueryResponse(
            answer=answer,
            citations=citations,
            raw=raw,
        )

    def query_retrieval_data(
        self,
        question: str,
        mode: str,
        top_k: int | None,
        *,
        chunk_top_k: int | None = None,
        enable_rerank: bool | None = None,
        hl_keywords: list[str] | None = None,
        ll_keywords: list[str] | None = None,
        max_entity_tokens: int | None = None,
        max_relation_tokens: int | None = None,
        max_total_tokens: int | None = None,
        include_references: bool | None = True,
        include_chunk_content: bool | None = True,
        answer_query: str | None = None,
        document_ids: list[str] | None = None,
    ) -> QueryResponse:
        payload = self._build_query_payload(
            question,
            mode,
            top_k,
            chunk_top_k=chunk_top_k,
            enable_rerank=enable_rerank,
            hl_keywords=hl_keywords,
            ll_keywords=ll_keywords,
            max_entity_tokens=max_entity_tokens,
            max_relation_tokens=max_relation_tokens,
            max_total_tokens=max_total_tokens,
            include_references=include_references,
            include_chunk_content=include_chunk_content,
            answer_query=answer_query,
            document_ids=document_ids,
        )

        raw = self._request_json("POST", "/query/data", payload)
        citations = self._extract_citations(raw)
        return QueryResponse(
            answer="",
            citations=citations,
            raw=raw,
        )

    def _build_query_payload(
        self,
        question: str,
        mode: str,
        top_k: int | None,
        *,
        chunk_top_k: int | None = None,
        enable_rerank: bool | None = None,
        hl_keywords: list[str] | None = None,
        ll_keywords: list[str] | None = None,
        max_entity_tokens: int | None = None,
        max_relation_tokens: int | None = None,
        max_total_tokens: int | None = None,
        include_references: bool | None = None,
        include_chunk_content: bool | None = None,
        user_prompt: str | None = None,
        answer_query: str | None = None,
        document_ids: list[str] | None = None,
        include_retrieval_data: bool | None = None,
        citation_mode: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "query": question,
            "mode": self._to_lightrag_mode(mode),
        }
        if top_k is not None:
            payload["top_k"] = top_k
        if chunk_top_k is not None:
            payload["chunk_top_k"] = chunk_top_k
        if hl_keywords:
            payload["hl_keywords"] = hl_keywords
        if ll_keywords:
            payload["ll_keywords"] = ll_keywords
        if max_entity_tokens is not None:
            payload["max_entity_tokens"] = max_entity_tokens
        if max_relation_tokens is not None:
            payload["max_relation_tokens"] = max_relation_tokens
        if max_total_tokens is not None:
            payload["max_total_tokens"] = max_total_tokens
        if include_references is not None:
            payload["include_references"] = include_references
        if include_chunk_content is not None:
            payload["include_chunk_content"] = include_chunk_content
        if user_prompt:
            payload["user_prompt"] = user_prompt
        if answer_query:
            payload["answer_query"] = answer_query
        if document_ids:
            payload["document_ids"] = document_ids
        if include_retrieval_data is not None:
            payload["include_retrieval_data"] = include_retrieval_data
        if citation_mode is not None:
            payload["citation_mode"] = citation_mode
        if enable_rerank is not None:
            payload["enable_rerank"] = enable_rerank
        elif self._settings.lightrag_query_enable_rerank:
            payload["enable_rerank"] = True
        return payload

    def _request_json(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        data = None
        headers = {"Accept": "application/json"}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        return self._send_json_request(method, path, data, headers)

    def _request_multipart_json(
        self,
        method: str,
        path: str,
        filename: str,
        content: bytes,
        content_type: str,
    ) -> dict[str, Any]:
        boundary = f"rag-fusion-{uuid4().hex}"
        ascii_filename = filename.encode("ascii", errors="ignore").decode("ascii") or "upload.bin"
        if ascii_filename.startswith("."):
            digest = sha256(filename.encode("utf-8")).hexdigest()[:12]
            ascii_filename = f"upload-{digest}{ascii_filename}"
        disposition = (
            f'form-data; name="file"; filename="{ascii_filename}"; '
            f"filename*=UTF-8''{quote(filename, safe='')}"
        )
        data = b"".join(
            [
                f"--{boundary}\r\n".encode("ascii"),
                f"Content-Disposition: {disposition}\r\n".encode("ascii"),
                f"Content-Type: {content_type or 'application/octet-stream'}\r\n\r\n".encode("ascii"),
                content,
                f"\r\n--{boundary}--\r\n".encode("ascii"),
            ]
        )
        return self._send_json_request(
            method,
            path,
            data,
            {"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )

    def _send_json_request(
        self,
        method: str,
        path: str,
        data: bytes | None,
        headers: dict[str, str],
    ) -> dict[str, Any]:
        headers = {"Accept": "application/json", **headers}
        if self._settings.lightrag_api_key:
            headers["X-API-Key"] = self._settings.lightrag_api_key

        request = Request(
            url=f"{self._settings.lightrag_base_url}{path}",
            data=data,
            headers=headers,
            method=method,
        )

        try:
            with urlopen(request, timeout=self._settings.request_timeout_seconds) as response:
                content = response.read().decode("utf-8")
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise LightRagClientError(f"LightRAG HTTP {exc.code}: {detail}") from exc
        except TimeoutError as exc:
            raise LightRagClientError("LightRAG request timed out") from exc
        except URLError as exc:
            raise LightRagClientError(f"Cannot connect to LightRAG: {exc.reason}") from exc

        if not content:
            return {}
        parsed = json.loads(content)
        if not isinstance(parsed, dict):
            raise LightRagClientError("LightRAG returned non-object JSON")
        return parsed

    @staticmethod
    def _to_lightrag_mode(mode: str) -> str:
        if mode == "vector":
            return "naive"
        if mode == "graph":
            return "global"
        if mode == "multimodal":
            return "hybrid"
        return mode

    @staticmethod
    def _extract_citations(raw: dict[str, Any]) -> list[dict[str, Any]]:
        data = raw.get("data") if isinstance(raw.get("data"), dict) else {}
        chunks = data.get("chunks") or data.get("sources") or []
        citations: list[dict[str, Any]] = []
        for item in chunks:
            if not isinstance(item, dict):
                continue
            citations.append(
                {
                    "document_id": str(item.get("file_path") or item.get("document_id") or ""),
                    "chunk_id": item.get("chunk_id") or item.get("id"),
                    "reference_id": str(item.get("reference_id")) if item.get("reference_id") is not None else None,
                    "title": item.get("file_path") or item.get("title"),
                    "snippet": item.get("content") or item.get("snippet"),
                    "score": item.get("score", item.get("rerank_score")),
                }
            )
        return citations

    @staticmethod
    def _extract_bound_citations(raw: dict[str, Any]) -> list[dict[str, Any]]:
        if str(raw.get("evidence_binding_version") or "") != REQUIRED_EVIDENCE_BINDING_VERSION:
            return []
        if str(raw.get("evidence_binding_status") or "") != "valid":
            return []
        if raw.get("invalid_evidence_ids"):
            return []

        bindings = raw.get("evidence_bindings") or []
        data = raw.get("data") if isinstance(raw.get("data"), dict) else {}
        chunks = data.get("chunks") or []
        chunks_by_id = {
            str(item.get("chunk_id") or item.get("id") or ""): item
            for item in chunks
            if isinstance(item, dict) and str(item.get("chunk_id") or item.get("id") or "")
        }

        answer_ids: list[str] = []
        for evidence_id in re.findall(r"\[(E\d+)\]", str(raw.get("response") or "")):
            if evidence_id not in answer_ids:
                answer_ids.append(evidence_id)
        binding_ids = [
            str(item.get("evidence_id") or "")
            for item in bindings
            if isinstance(item, dict)
        ]
        if not answer_ids or answer_ids != binding_ids:
            return []

        citations: list[dict[str, Any]] = []
        for binding in bindings:
            if not isinstance(binding, dict):
                return []
            chunk_id = str(binding.get("chunk_id") or "")
            chunk = chunks_by_id.get(chunk_id)
            if chunk is None:
                return []
            reference_id = binding.get("reference_id", chunk.get("reference_id"))
            file_path = binding.get("file_path") or chunk.get("file_path") or ""
            citations.append(
                {
                    "evidence_id": str(binding.get("evidence_id") or ""),
                    "reference_id": str(reference_id) if reference_id is not None else None,
                    "document_id": str(file_path),
                    "chunk_id": chunk_id,
                    "title": file_path or chunk.get("title"),
                    "snippet": chunk.get("content") or chunk.get("snippet"),
                    "score": chunk.get("score", chunk.get("rerank_score")),
                }
            )
        return citations

    @staticmethod
    def _extract_query_references(raw: dict[str, Any]) -> list[dict[str, Any]]:
        references = raw.get("references") or []
        citations: list[dict[str, Any]] = []
        for item in references:
            if not isinstance(item, dict):
                continue
            content = item.get("content")
            snippet = ""
            if isinstance(content, list):
                snippet = "\n\n".join(str(part) for part in content if part)
            elif isinstance(content, str):
                snippet = content
            reference_id = item.get("reference_id")
            citations.append(
                {
                    "reference_id": str(reference_id) if reference_id is not None else None,
                    "document_id": str(item.get("file_path") or item.get("document_id") or ""),
                    "chunk_id": str(reference_id) if reference_id is not None else item.get("chunk_id"),
                    "title": item.get("file_path") or item.get("title"),
                    "snippet": snippet or item.get("snippet"),
                    "score": item.get("score", item.get("rerank_score")),
                }
            )
        return citations
