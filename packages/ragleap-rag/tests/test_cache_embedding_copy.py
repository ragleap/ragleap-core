"""The in-memory embedding cache owns its stored vectors."""

from ragleap.cache import QueryEmbeddingCache


def test_mutating_input_after_set_does_not_change_cached_embedding():
    cache = QueryEmbeddingCache(max_size=2)
    embedding = [0.1, 0.2, 0.3]

    cache.set("query", "model", embedding)
    embedding[0] = 9.9

    assert cache.get("query", "model") == [0.1, 0.2, 0.3]


def test_mutating_returned_embedding_does_not_change_cached_embedding():
    cache = QueryEmbeddingCache(max_size=2)
    cache.set("query", "model", [0.1, 0.2, 0.3])

    returned = cache.get("query", "model")
    returned[1] = 9.9

    assert cache.get("query", "model") == [0.1, 0.2, 0.3]
