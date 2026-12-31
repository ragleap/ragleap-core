"""Validate document listing bounds before a backend can execute the query."""

import pytest


class _Backend:
    def __init__(self):
        self.calls = []
        self.result = [{"document_id": "d1"}]

    def list_documents(self, limit, offset):
        self.calls.append((limit, offset))
        return self.result


def _rag_with_backend(backend):
    from ragleap import RagLeap

    rag = RagLeap.__new__(RagLeap)
    rag._require_tenant = False
    rag._vector_backend = backend
    return rag


@pytest.mark.parametrize(
    "limit,offset",
    [
        (-1, 0),
        (1, -1),
        (True, 0),
        (1, False),
        (1.5, 0),
        (1, 1.5),
        (None, 0),
        (1, None),
    ],
)
def test_invalid_document_pagination_never_reaches_backend(limit, offset):
    backend = _Backend()

    with pytest.raises(ValueError):
        _rag_with_backend(backend).list_documents(limit=limit, offset=offset)

    assert backend.calls == []


def test_zero_limit_returns_empty_without_backend_call():
    backend = _Backend()

    assert _rag_with_backend(backend).list_documents(limit=0, offset=0) == []
    assert backend.calls == []


def test_valid_pagination_is_forwarded_and_backend_result_is_preserved():
    backend = _Backend()

    result = _rag_with_backend(backend).list_documents(limit=5, offset=10)

    assert result is backend.result
    assert backend.calls == [(5, 10)]
