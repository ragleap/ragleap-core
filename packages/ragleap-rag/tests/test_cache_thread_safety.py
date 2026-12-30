"""Concurrent cache operations must preserve LRU integrity and capacity."""

from concurrent.futures import ThreadPoolExecutor

from ragleap.cache import QueryEmbeddingCache


def test_query_cache_handles_concurrent_reads_writes_clears_and_stats():
    cache = QueryEmbeddingCache(max_size=8)

    def exercise(worker):
        for index in range(400):
            query = f"query-{(index + worker) % 13}"
            if index % 41 == 0:
                cache.clear()
            cache.set(query, "model", [float(worker), float(index)])
            cache.get(query, "model")
            cache.stats()

    with ThreadPoolExecutor(max_workers=12) as executor:
        list(executor.map(exercise, range(12)))

    assert cache.stats()["size"] <= 8
