"""Batch-ingest results must not expose exception text."""

import pytest


@pytest.mark.asyncio
async def test_batch_result_redacts_raw_exception_details():
    from ragleap import RagLeap

    rag = RagLeap.__new__(RagLeap)
    rag._require_tenant = False

    async def fail_ingest(url, metadata=None):
        raise RuntimeError("provider echoed private-response-token")

    rag.aingest_url = fail_ingest
    result = await rag.ingest_batch([
        {"type": "url", "url": "https://example.invalid/?token=private-input-token"}
    ])

    assert result[0] == {
        "success": False,
        "result": None,
        "error": "Batch item failed",
        "error_type": "RuntimeError",
    }
    assert "private-response-token" not in repr(result)
    assert "private-input-token" not in repr(result)


@pytest.mark.asyncio
async def test_unknown_batch_item_type_does_not_echo_user_value():
    from ragleap import RagLeap

    rag = RagLeap.__new__(RagLeap)
    rag._require_tenant = False
    secret_type = "private-type-name"

    result = await rag.ingest_batch([{"type": secret_type}])

    assert result[0]["error"] == "Unknown batch item type"
    assert result[0]["error_type"] == "ValueError"
    assert secret_type not in repr(result)
