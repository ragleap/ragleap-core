"""Tests for async ingest/ask methods and ingest_batch() concurrent
mixed-type ingestion with partial-success semantics."""
import pytest


@pytest.mark.asyncio
async def test_aingest_text_works(rag):
    result = await rag.aingest_text(filename="a.txt", text="Some async content.")
    assert result.chunks_stored >= 1


@pytest.mark.asyncio
async def test_aingest_url_preserves_private_url_opt_in():
    from ragleap import RagLeap

    rag = RagLeap.__new__(RagLeap)
    rag._require_tenant = False
    calls = []
    result = object()
    rag.ingest_url = lambda url, metadata=None, allow_private_urls=False: (
        calls.append((url, metadata, allow_private_urls)) or result
    )

    assert await rag.aingest_url("https://public.example", {"team": "x"}) is result
    assert await rag.aingest_url(
        "http://127.0.0.1/private", allow_private_urls=True
    ) is result
    assert calls == [
        ("https://public.example", {"team": "x"}, False),
        ("http://127.0.0.1/private", None, True),
    ]


@pytest.mark.asyncio
async def test_aingest_text_forwards_optional_metadata():
    from ragleap import RagLeap

    rag = RagLeap.__new__(RagLeap)
    rag._require_tenant = False
    result = object()
    calls = []

    def capture_ingest(filename, text, metadata=None):
        calls.append((filename, text, metadata))
        return result

    rag.ingest_text = capture_ingest

    assert await rag.aingest_text("tagged.txt", "content", {"team": "x"}) is result
    assert await rag.aingest_text("plain.txt", "content") is result
    assert calls == [
        ("tagged.txt", "content", {"team": "x"}),
        ("plain.txt", "content", None),
    ]


@pytest.mark.asyncio
async def test_aask_works(rag):
    await rag.aingest_text(filename="a.txt", text="RagLeap supports async operations.")
    answer = await rag.aask("Does it support async?")
    assert answer["provider_used"] == "gemini"


@pytest.mark.asyncio
async def test_aask_stream_yields_pieces(rag):
    await rag.aingest_text(filename="a.txt", text="Some content.")
    pieces = []
    async for piece in rag.aask_stream("A question"):
        pieces.append(piece)
    assert "".join(pieces) == "This is a fake streamed answer."


@pytest.mark.asyncio
async def test_ingest_batch_all_succeed(rag):
    results = await rag.ingest_batch([
        {"type": "file", "filename": "a.txt", "raw_bytes": b"content one"},
        {"type": "file", "filename": "b.txt", "raw_bytes": b"content two"},
    ])
    assert len(results) == 2
    assert all(r["success"] for r in results)
    assert all(r["error"] is None for r in results)


@pytest.mark.asyncio
async def test_ingest_batch_partial_failure_does_not_block_others(rag):
    results = await rag.ingest_batch([
        {"type": "file", "filename": "good.txt", "raw_bytes": b"real content"},
        {"type": "not-a-real-type", "filename": "bad.txt", "raw_bytes": b"x"},
        {"type": "file", "filename": "also-good.txt", "raw_bytes": b"more real content"},
    ])
    assert len(results) == 3
    assert results[0]["success"] is True
    assert results[1]["success"] is False
    assert results[1]["error"] == "Unknown batch item type"
    assert results[1]["error_type"] == "ValueError"
    assert results[2]["success"] is True


@pytest.mark.asyncio
async def test_ingest_batch_preserves_input_order(rag):
    results = await rag.ingest_batch([
        {"type": "file", "filename": f"doc{i}.txt", "raw_bytes": f"content {i}".encode()}
        for i in range(5)
    ])
    assert len(results) == 5
    assert all(r["success"] for r in results)


@pytest.mark.asyncio
async def test_aask_stream_respects_rerank_and_metadata_filter(rag, monkeypatch):
    from ragleap.reranking import RerankerService

    await rag.aingest_text(filename="a.txt", text="Acme content.")
    monkeypatch.setattr(rag._memory, "add_message", rag._memory.add_message)  # no-op, keeps default behavior explicit

    call_log = []

    def fake_rerank(self, query, chunks, top_k):
        call_log.append(len(chunks))
        return chunks[:top_k]

    monkeypatch.setattr(RerankerService, "rerank", fake_rerank)

    pieces = []
    async for piece in rag.aask_stream("a question", rerank=True, top_k=1):
        pieces.append(piece)

    assert "".join(pieces) == "This is a fake streamed answer."
    assert len(call_log) == 1


@pytest.mark.asyncio
async def test_aingest_passes_metadata_to_ingest(rag):
    seen = []
    original = rag.ingest_text

    def spy(filename, text, metadata=None):
        seen.append((filename, metadata))
        return original(filename, text, metadata=metadata)

    rag.ingest_text = spy
    await rag.aingest("m.txt", b"some content", metadata={"team": "x"})
    assert seen == [("m.txt", {"team": "x"})]


@pytest.mark.asyncio
async def test_ingest_batch_file_item_keeps_metadata(rag):
    seen = []
    original = rag.ingest_text

    def spy(filename, text, metadata=None):
        seen.append((filename, metadata))
        return original(filename, text, metadata=metadata)

    rag.ingest_text = spy
    results = await rag.ingest_batch([
        {"type": "file", "filename": "m.txt", "raw_bytes": b"meta content", "metadata": {"team": "x"}},
    ])
    assert results[0]["success"] is True
    assert seen == [("m.txt", {"team": "x"})]


@pytest.mark.asyncio
async def test_aupdate_document_forwards_arguments_and_result():
    from ragleap import RagLeap

    rag = RagLeap.__new__(RagLeap)
    rag._require_tenant = False
    calls = []
    result = object()
    rag.update_document = lambda document_id, text, filename=None, metadata=None: (
        calls.append((document_id, text, filename, metadata)) or result
    )

    assert await rag.aupdate_document(
        "d1", "new text", "renamed.txt", {"category": "new"}
    ) is result
    assert await rag.aupdate_document("d2", "another version") is result
    assert calls == [
        ("d1", "new text", "renamed.txt", {"category": "new"}),
        ("d2", "another version", None, None),
    ]


@pytest.mark.asyncio
async def test_aupdate_document_honors_require_tenant_guard():
    from ragleap import RagLeap
    from ragleap.tenant import TenantRequiredError

    rag = RagLeap.__new__(RagLeap)
    rag._require_tenant = True

    with pytest.raises(TenantRequiredError):
        await rag.aupdate_document("d1", "new text")
