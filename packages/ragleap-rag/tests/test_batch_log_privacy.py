"""Batch-ingest failure logs must not include input or exception contents."""

import pytest


@pytest.mark.asyncio
async def test_batch_failure_log_omits_url_and_exception_text(caplog):
    from ragleap import RagLeap

    rag = RagLeap.__new__(RagLeap)
    rag._require_tenant = False
    url = "https://example.invalid/doc?token=private-url-token"

    async def fail_ingest(_url, metadata=None):
        raise RuntimeError("provider echoed private-exception-text")

    rag.aingest_url = fail_ingest

    with caplog.at_level("WARNING"):
        result = await rag.ingest_batch([{"type": "url", "url": url}])

    assert result[0]["success"] is False
    assert "url" in caplog.text
    assert "RuntimeError" in caplog.text
    assert "private-url-token" not in caplog.text
    assert "private-exception-text" not in caplog.text
