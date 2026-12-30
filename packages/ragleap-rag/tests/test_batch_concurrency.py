"""Batch ingestion keeps both active work and task creation bounded."""

import asyncio

import pytest


def _rag():
    from ragleap import RagLeap

    rag = RagLeap.__new__(RagLeap)
    rag._require_tenant = False
    return rag


@pytest.mark.asyncio
async def test_batch_ingestion_respects_concurrency_and_keeps_input_order():
    rag = _rag()
    active = 0
    peak = 0

    async def ingest(url, metadata=None):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        return url

    rag.aingest_url = ingest
    items = [{"type": "url", "url": f"https://example.test/{index}"} for index in range(11)]

    results = await rag.ingest_batch(items, max_concurrency=3)

    assert peak == 3
    assert [result["result"] for result in results] == [
        item["url"] for item in items
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("value", [0, -1, True, False, 1.5, None, 65])
async def test_batch_ingestion_rejects_invalid_concurrency(value):
    with pytest.raises(ValueError, match="max_concurrency must be an integer"):
        await _rag().ingest_batch([], max_concurrency=value)
