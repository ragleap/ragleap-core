"""Real OpenSearch bulk contract; enabled explicitly by the pinned CI matrix."""

import os
from uuid import uuid4

import pytest

from ragleap_vectorstores.opensearch_backend import OpenSearchBackend


pytestmark = pytest.mark.skipif(
    os.getenv("RAGLEAP_OPENSEARCH_BULK_LIVE") != "1",
    reason="requires the dedicated disposable local OpenSearch instance",
)


@pytest.fixture
def backend():
    # Intentionally not configurable to a remote or authenticated cluster.
    # Missing client, server, or expected version is a failure when opted in.
    expected = os.environ["RAGLEAP_OPENSEARCH_EXPECTED_VERSION"]
    name = f"ragleap-bulk-test-{uuid4().hex}"
    backend = OpenSearchBackend(
        opensearch_url="http://127.0.0.1:9200",
        index_name=name,
        timeout=15,
        max_retries=0,
    )
    client = backend._client
    initialized = False
    try:
        version = client.info()["version"]
        assert version["distribution"] == "opensearch"
        assert version["number"] == expected
        initialized = True
        backend.init_schema(3)
        # Suppress automatic refresh so the visibility assertion cannot pass
        # merely because the periodic refresh happened between requests.
        client.indices.put_settings(
            index=name, body={"index": {"refresh_interval": "-1"}}
        )
        yield backend
    finally:
        try:
            if initialized:
                # Exact, unique names only, even if schema setup partly failed.
                # Attempt both deletions even if the first fails.
                try:
                    client.indices.delete(index=name, ignore=[404])
                finally:
                    client.indices.delete(
                        index=backend.documents_index_name, ignore=[404]
                    )
        finally:
            client.close()


def chunk(index, *, embedding=None):
    return {
        "document_id": "synthetic-document",
        "document_name": "synthetic.txt",
        "chunk_index": index,
        "text": f"synthetic chunk {index}",
        "token_count": 3,
        "embedding": [1.0, 0.0, 0.0] if embedding is None else embedding,
        "metadata": {"tenant_id": "synthetic-tenant"},
    }


def visible_ids(backend):
    response = backend._client.search(
        index=backend.index_name,
        body={"query": {"match_all": {}}, "size": 10},
    )
    return {hit["_id"] for hit in response["hits"]["hits"]}


def test_bulk_success_across_batches_and_immediate_refresh(backend):
    result = backend.bulk_insert_chunks(
        (chunk(i) for i in range(3)), batch_size=2, refresh=True
    )
    assert result == {"indexed": 3, "failures": []}
    assert visible_ids(backend) == {
        "synthetic-document:0", "synthetic-document:1", "synthetic-document:2",
    }


def test_bulk_rejected_item_does_not_hide_successful_neighbors(backend):
    # Wrong dimension passes the backend's structural checks but the actual
    # k-NN index mapping rejects it at the server, within the same request.
    result = backend.bulk_insert_chunks(
        [chunk(0), chunk(1, embedding=[1.0, 0.0]), chunk(2)],
        batch_size=3,
        refresh=True,
    )
    assert result["indexed"] == 2
    assert len(result["failures"]) == 1
    failure = result["failures"][0]
    assert set(failure) == {"document_id", "chunk_index", "status", "error_type"}
    assert failure["document_id"] == "synthetic-document"
    assert failure["chunk_index"] == 1
    assert failure["status"] == 400
    assert isinstance(failure["error_type"], str)
    assert failure["error_type"]
    assert visible_ids(backend) == {"synthetic-document:0", "synthetic-document:2"}


def test_bulk_default_refresh_requires_explicit_refresh(backend):
    assert backend.bulk_insert_chunks([chunk(0)]) == {"indexed": 1, "failures": []}
    assert visible_ids(backend) == set()
    backend._client.indices.refresh(index=backend.index_name)
    assert visible_ids(backend) == {"synthetic-document:0"}
