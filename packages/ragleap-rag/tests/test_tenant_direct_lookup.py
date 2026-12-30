"""Tenant ownership checks should use direct backend lookups when available."""

from ragleap.tenant import TenantRagLeap


class _DirectBackend:
    def __init__(self, metadata, filename="doc.txt"):
        self.metadata = metadata
        self.filename = filename
        self.metadata_calls = []
        self.filename_calls = []

    def get_document_metadata(self, document_id):
        self.metadata_calls.append(document_id)
        return self.metadata

    def get_document_filename(self, document_id):
        self.filename_calls.append(document_id)
        return self.filename


class _Rag:
    def __init__(self, backend):
        self._vector_backend = backend
        self.list_calls = []

    def list_documents(self, limit, offset):
        self.list_calls.append(offset)
        raise AssertionError("direct lookup should not scan the catalog")


def test_direct_lookup_returns_only_matching_tenant_document():
    backend = _DirectBackend({"tenant_id": "acme", "team": "legal"})
    rag = _Rag(backend)
    tenant = TenantRagLeap(rag, "acme")

    result = tenant._find("doc-1")

    assert result == {
        "document_id": "doc-1",
        "filename": "doc.txt",
        "metadata": {"tenant_id": "acme", "team": "legal"},
    }
    assert backend.metadata_calls == ["doc-1"]
    assert backend.filename_calls == ["doc-1"]
    assert rag.list_calls == []


def test_direct_lookup_denies_foreign_tenant_without_filename_or_listing():
    backend = _DirectBackend({"tenant_id": "globex"})
    rag = _Rag(backend)
    tenant = TenantRagLeap(rag, "acme")

    assert tenant._find("doc-1") is None
    assert backend.filename_calls == []
    assert rag.list_calls == []


def test_custom_backend_without_metadata_lookup_uses_fail_closed_listing():
    class ListingBackend:
        def get_document_metadata(self, _document_id):
            raise NotImplementedError

    class ListingRag:
        _vector_backend = ListingBackend()

        def list_documents(self, limit, offset):
            rows = [
                {"document_id": "other", "metadata": {"tenant_id": "globex"}},
                {"document_id": "doc-1", "filename": "doc.txt", "metadata": {"tenant_id": "acme"}},
            ]
            return rows[offset:offset + limit]

    tenant = TenantRagLeap(ListingRag(), "acme")

    assert tenant._find("doc-1") == {
        "document_id": "doc-1",
        "filename": "doc.txt",
        "metadata": {"tenant_id": "acme"},
    }
