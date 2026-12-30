"""Built-in vector stores share positive-integer top_k semantics."""

import pytest

from ragleap.vectorstores.faiss_backend import FAISSBackend
from ragleap.vectorstores.milvus_backend import MilvusBackend
from ragleap.vectorstores.pgvector import PgVectorBackend
from ragleap.vectorstores.pinecone_backend import PineconeBackend
from ragleap.vectorstores.qdrant_backend import QdrantBackend
from ragleap.vectorstores.weaviate_backend import WeaviateBackend


BACKENDS = [
    FAISSBackend,
    MilvusBackend,
    PgVectorBackend,
    PineconeBackend,
    QdrantBackend,
    WeaviateBackend,
]


@pytest.mark.parametrize("backend_type", BACKENDS)
@pytest.mark.parametrize("top_k", [0, -1, True, 1.5, None])
def test_dense_search_rejects_invalid_top_k_before_backend_access(backend_type, top_k):
    backend = backend_type.__new__(backend_type)

    with pytest.raises(ValueError, match="top_k must be a positive integer"):
        backend.search_dense([], top_k)


@pytest.mark.parametrize("backend_type", BACKENDS)
@pytest.mark.parametrize(
    "method,args",
    [
        ("search_sparse", ("",)),
        ("search_hybrid", ("", [])),
    ],
)
@pytest.mark.parametrize("top_k", [0, -1, True, 1.5, None])
def test_sparse_and_hybrid_search_reject_invalid_top_k(backend_type, method, args, top_k):
    backend = backend_type.__new__(backend_type)

    with pytest.raises(ValueError, match="top_k must be a positive integer"):
        getattr(backend, method)(*args, top_k)
