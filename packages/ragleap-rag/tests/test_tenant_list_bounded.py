"""Tenant document listing should stop once the requested page is complete."""

import pytest

from ragleap.tenant import TenantRagLeap


class _PagedRag:
    def __init__(self, documents):
        self.documents = documents
        self.offsets = []

    def list_documents(self, limit, offset):
        self.offsets.append(offset)
        return self.documents[offset:offset + limit]


def _doc(index, tenant="acme"):
    return {
        "document_id": f"doc-{index}",
        "filename": f"{index}.txt",
        "metadata": {"tenant_id": tenant},
    }


def test_zero_limit_returns_without_scanning_catalog():
    rag = _PagedRag([_doc(0)])
    tenant = TenantRagLeap(rag, "acme")

    assert tenant.list_documents(limit=0) == []
    assert rag.offsets == []


def test_small_page_stops_after_first_backend_page():
    rag = _PagedRag([_doc(index) for index in range(2500)])
    tenant = TenantRagLeap(rag, "acme")

    result = tenant.list_documents(limit=2, offset=0)

    assert [row["document_id"] for row in result] == ["doc-0", "doc-1"]
    assert rag.offsets == [0]


def test_offset_scans_only_until_requested_tenant_page_is_complete():
    documents = [_doc(index) for index in range(2500)]
    rag = _PagedRag(documents)
    tenant = TenantRagLeap(rag, "acme")

    result = tenant.list_documents(limit=2, offset=1001)

    assert [row["document_id"] for row in result] == ["doc-1001", "doc-1002"]
    assert rag.offsets == [0, 1000]


@pytest.mark.parametrize("limit,offset", [(-1, 0), (1, -1), (True, 0), (1, False)])
def test_invalid_pagination_still_fails_before_catalog_scan(limit, offset):
    rag = _PagedRag([_doc(0)])
    tenant = TenantRagLeap(rag, "acme")

    with pytest.raises(ValueError):
        tenant.list_documents(limit=limit, offset=offset)

    assert rag.offsets == []
