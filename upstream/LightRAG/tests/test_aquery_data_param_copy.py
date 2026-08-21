import asyncio

import lightrag.lightrag as lightrag_module
from lightrag.base import QueryParam, QueryResult
from lightrag.lightrag import LightRAG


def test_aquery_data_preserves_binding_scope_parameters(monkeypatch):
    captured_params = []

    async def fake_naive_query(
        _query,
        _chunks_vdb,
        query_param,
        _global_config,
        **_kwargs,
    ):
        captured_params.append(query_param)
        return QueryResult(raw_data={"data": {}, "metadata": {}})

    async def query_done():
        return None

    rag = LightRAG.__new__(LightRAG)
    rag._build_global_config = lambda: {}
    rag.chunks_vdb = object()
    rag.llm_response_cache = None
    rag.text_chunks = object()
    rag._query_done = query_done
    monkeypatch.setattr(lightrag_module, "naive_query", fake_naive_query)

    original = QueryParam(
        mode="naive",
        answer_query="What changed between the documents?",
        document_ids=["a.pdf", "b.pdf"],
        include_references=True,
        citation_mode="chunk_bindings",
    )

    asyncio.run(rag.aquery_data("retrieve both documents", original))

    copied = captured_params[0]
    assert copied.only_need_context is True
    assert copied.answer_query == original.answer_query
    assert copied.document_ids == original.document_ids
    assert copied.document_ids is not original.document_ids
    assert copied.include_references is True
    assert copied.citation_mode == "chunk_bindings"
    assert original.only_need_context is False
