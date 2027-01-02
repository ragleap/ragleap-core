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


def test_set_waits_for_the_cache_lock():
    import threading

    cache = QueryEmbeddingCache(max_size=2)
    writer = threading.Thread(target=cache.set, args=("q", "m", [1.0]), daemon=True)
    with cache._lock:
        writer.start()
        writer.join(timeout=0.2)
        assert writer.is_alive()
    writer.join(timeout=2)
    assert not writer.is_alive()
