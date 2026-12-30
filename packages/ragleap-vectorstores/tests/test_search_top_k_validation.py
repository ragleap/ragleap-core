"""Dense-search backends must agree on top_k validation."""

import pytest

from ragleap_vectorstores.chroma_backend import ChromaBackend
from ragleap_vectorstores.lancedb_backend import LanceDBBackend
from ragleap_vectorstores.opensearch_backend import OpenSearchBackend
from ragleap_vectorstores.redis_backend import RedisBackend
from ragleap_vectorstores.upstash_backend import UpstashBackend


BACKENDS = [
    ChromaBackend,
    LanceDBBackend,
    OpenSearchBackend,
    RedisBackend,
    UpstashBackend,
]


@pytest.mark.parametrize("backend_type", BACKENDS)
@pytest.mark.parametrize("top_k", [0, -1, True, False, 1.5, None])
def test_dense_search_rejects_invalid_top_k_before_backend_access(backend_type, top_k):
    backend = backend_type.__new__(backend_type)

    with pytest.raises(ValueError, match="top_k must be a positive integer"):
        backend.search_dense([], top_k)


@pytest.mark.parametrize("backend_type", BACKENDS)
def test_dense_search_accepts_positive_top_k_for_empty_query(backend_type):
    backend = backend_type.__new__(backend_type)

    assert backend.search_dense([], 1) == []
