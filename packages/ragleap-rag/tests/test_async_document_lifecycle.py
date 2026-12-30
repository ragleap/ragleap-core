"""Async wrappers for document listing and deletion."""

import pytest


@pytest.mark.asyncio
async def test_base_async_document_list_and_delete_forward_arguments():
    from ragleap import RagLeap

    rag = RagLeap.__new__(RagLeap)
    rag._require_tenant = False
    calls = []
    documents = [{"document_id": "d1"}]
    rag.list_documents = lambda limit=100, offset=0: (
        calls.append(("list", limit, offset)) or documents
    )
    rag.delete_document = lambda document_id: (
        calls.append(("delete", document_id)) or True
    )

    assert await rag.alist_documents(limit=7, offset=3) is documents
    assert await rag.adelete_document("d1") is True
    assert calls == [("list", 7, 3), ("delete", "d1")]


@pytest.mark.asyncio
async def test_base_async_document_methods_keep_tenant_guard():
    from ragleap import RagLeap
    from ragleap.tenant import TenantRequiredError

    rag = RagLeap.__new__(RagLeap)
    rag._require_tenant = True

    with pytest.raises(TenantRequiredError):
        await rag.alist_documents()
    with pytest.raises(TenantRequiredError):
        await rag.adelete_document("d1")


@pytest.mark.asyncio
async def test_tenant_async_document_list_and_delete_use_scoped_methods():
    from ragleap.tenant import TenantRagLeap

    view = TenantRagLeap(object(), "acme")
    calls = []
    documents = [{"document_id": "acme-doc"}]
    view.list_documents = lambda limit=100, offset=0: (
        calls.append(("list", limit, offset)) or documents
    )
    view.delete_document = lambda document_id: (
        calls.append(("delete", document_id)) or True
    )

    assert await view.alist_documents(limit=5, offset=2) is documents
    assert await view.adelete_document("acme-doc") is True
    assert calls == [("list", 5, 2), ("delete", "acme-doc")]
