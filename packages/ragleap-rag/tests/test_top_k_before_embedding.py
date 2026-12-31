"""Public query APIs validate top_k before invoking the embedder."""

import pytest


def _rag_with_embedder_spy():
    from ragleap import RagLeap

    rag = RagLeap.__new__(RagLeap)
    rag._require_tenant = False
    calls = []

    def embed(query):
        calls.append(query)
        raise AssertionError("embedder should not run for invalid top_k")

    rag._embed_query_cached = embed
    return rag, calls


@pytest.mark.parametrize("top_k", [0, -1, True, 1.5, None])
def test_ask_rejects_invalid_top_k_before_embedding(top_k):
    rag, calls = _rag_with_embedder_spy()

    with pytest.raises(ValueError, match="top_k must be a positive integer"):
        rag.ask("question", top_k=top_k)

    assert calls == []


def test_sync_stream_rejects_invalid_top_k_before_embedding():
    rag, calls = _rag_with_embedder_spy()
    stream = rag.ask_stream("question", top_k=False)

    with pytest.raises(ValueError, match="top_k must be a positive integer"):
        next(stream)

    assert calls == []


@pytest.mark.asyncio
async def test_async_ask_rejects_invalid_top_k_before_embedding():
    rag, calls = _rag_with_embedder_spy()

    with pytest.raises(ValueError, match="top_k must be a positive integer"):
        await rag.aask("question", top_k=0)

    assert calls == []


@pytest.mark.asyncio
async def test_async_stream_rejects_invalid_top_k_before_embedding():
    rag, calls = _rag_with_embedder_spy()

    async def consume():
        async for _ in rag.aask_stream("question", top_k=-1):
            pass

    with pytest.raises(ValueError, match="top_k must be a positive integer"):
        await consume()

    assert calls == []
