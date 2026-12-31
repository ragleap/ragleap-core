"""Lazy, paginated iteration over the base RAG document catalog."""

import pytest


class _Backend:
    def __init__(self):
        self.calls = []
        self.rows = [{"document_id": f"d{i}"} for i in range(5)]

    def list_documents(self, limit, offset):
        self.calls.append((limit, offset))
        return self.rows[offset:offset + limit]


def _rag(backend):
    from ragleap import RagLeap

    rag = RagLeap.__new__(RagLeap)
    rag._require_tenant = False
    rag._vector_backend = backend
    return rag


def test_iter_documents_fetches_pages_only_as_the_iterator_advances():
    backend = _Backend()
    documents = iter(_rag(backend).iter_documents(page_size=2))

    assert backend.calls == []
    assert next(documents)["document_id"] == "d0"
    assert backend.calls == [(2, 0)]
    assert next(documents)["document_id"] == "d1"
    assert backend.calls == [(2, 0)]
    assert next(documents)["document_id"] == "d2"
    assert backend.calls == [(2, 0), (2, 2)]
    assert [row["document_id"] for row in documents] == ["d3", "d4"]
    assert backend.calls == [(2, 0), (2, 2), (2, 4)]


@pytest.mark.parametrize("page_size", [0, -1, True, 1.5, None])
def test_iter_documents_rejects_invalid_page_sizes(page_size):
    with pytest.raises(ValueError, match="page_size must be a positive integer"):
        list(_rag(_Backend()).iter_documents(page_size=page_size))
