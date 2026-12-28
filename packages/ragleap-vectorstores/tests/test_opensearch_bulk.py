"""Mock-based tests for OpenSearch bulk chunk indexing."""

import pytest

from ragleap_vectorstores.opensearch_backend import OpenSearchBackend


class BulkClient:
    def __init__(self, responses=None):
        self.responses = list(responses or [])
        self.calls = []

    def bulk(self, *, body, refresh):
        self.calls.append({"body": body, "refresh": refresh})
        if self.responses:
            return self.responses.pop(0)
        items = [
            {"index": {"status": 201, "_id": body[i]["index"]["_id"]}}
            for i in range(0, len(body), 2)
        ]
        return {"errors": False, "items": items}


def make_backend(client=None):
    backend = object.__new__(OpenSearchBackend)
    backend.index_name = "chunks"
    backend._client = client or BulkClient()
    return backend


def chunk(document_id, chunk_index, **overrides):
    return {
        "document_id": document_id,
        "document_name": f"{document_id}.txt",
        "chunk_index": chunk_index,
        "text": f"chunk {chunk_index}",
        "token_count": 2,
        "embedding": [0.1, 0.2, 0.3],
        "metadata": {},
        **overrides,
    }


def test_bulk_insert_chunks_splits_batches_and_preserves_metadata():
    client = BulkClient()
    backend = make_backend(client)
    chunks = [
        chunk("doc-a", 0, metadata={"tenant_id": "acme", "source": "upload"}),
        chunk("doc-a", 1),
        chunk("doc-b", 0),
    ]

    result = backend.bulk_insert_chunks(chunks, batch_size=2, refresh=True)

    assert result == {"indexed": 3, "failures": []}
    assert [len(call["body"]) // 2 for call in client.calls] == [2, 1]
    assert all(call["refresh"] is True for call in client.calls)
    first_action, first_source = client.calls[0]["body"][:2]
    assert first_action == {"index": {"_index": "chunks", "_id": "doc-a:0"}}
    assert first_source["document_id"] == "doc-a"
    assert first_source["metadata"] == '{"tenant_id": "acme", "source": "upload"}'
    assert first_source["tenant_id"] == "acme"


def test_bulk_insert_chunks_reports_partial_item_failures_with_identifiers():
    client = BulkClient([{
        "errors": True,
        "items": [
            {"index": {"status": 201}},
            {"index": {
                "status": 400,
                "error": {"type": "mapper_parsing_exception", "reason": "sensitive detail"},
            }},
        ],
    }])
    backend = make_backend(client)

    result = backend.bulk_insert_chunks(
        [chunk("doc-a", 0), chunk("doc-b", 3)],
        batch_size=2,
    )

    assert result == {
        "indexed": 1,
        "failures": [{
            "document_id": "doc-b",
            "chunk_index": 3,
            "status": 400,
            "error_type": "mapper_parsing_exception",
        }],
    }
    assert "sensitive detail" not in repr(result)
    assert client.calls[0]["refresh"] is False


def test_bulk_insert_chunks_empty_input_makes_no_request():
    client = BulkClient()

    assert make_backend(client).bulk_insert_chunks([]) == {
        "indexed": 0,
        "failures": [],
    }
    assert client.calls == []


@pytest.mark.parametrize(
    ("batch_size", "error"),
    [
        (0, ValueError),
        (1001, ValueError),
        (True, TypeError),
        (1.5, TypeError),
    ],
)
def test_bulk_insert_chunks_validates_bounded_batch_size(batch_size, error):
    client = BulkClient()

    with pytest.raises(error, match="batch_size"):
        make_backend(client).bulk_insert_chunks([], batch_size=batch_size)

    assert client.calls == []


def test_bulk_insert_chunks_rejects_missing_fields_before_request():
    client = BulkClient()

    with pytest.raises(ValueError, match="missing required fields"):
        make_backend(client).bulk_insert_chunks([{"document_id": "doc-a"}])

    assert client.calls == []


def test_bulk_insert_chunks_rejects_incomplete_response():
    client = BulkClient([{"errors": False, "items": []}])

    with pytest.raises(RuntimeError, match="one result per chunk"):
        make_backend(client).bulk_insert_chunks([chunk("doc-a", 0)])


@pytest.mark.parametrize(
    "item_result",
    [
        {},
        {"index": {"status": 503}},
        {"index": {"status": "201"}},
        {"index": {"status": True}},
    ],
)
def test_bulk_insert_chunks_does_not_count_malformed_or_non_2xx_items_as_indexed(
    item_result,
):
    client = BulkClient([{"errors": False, "items": [item_result]}])

    result = make_backend(client).bulk_insert_chunks([chunk("doc-a", 0)])

    assert result == {
        "indexed": 0,
        "failures": [{
            "document_id": "doc-a",
            "chunk_index": 0,
            "status": item_result.get("index", {}).get("status")
            if type(item_result.get("index", {}).get("status")) is int
            else None,
            "error_type": (
                "unexpected_status"
                if isinstance(item_result.get("index"), dict)
                else "malformed_bulk_item"
            ),
        }],
    }


def test_bulk_insert_chunks_documents_partial_write_when_later_input_is_invalid():
    client = BulkClient()
    backend = make_backend(client)
    valid = chunk("doc-a", 0)
    invalid = {"document_id": "doc-b"}

    with pytest.raises(ValueError, match="missing required fields"):
        backend.bulk_insert_chunks([valid, invalid], batch_size=1)

    assert len(client.calls) == 1
    assert client.calls[0]["body"][1]["document_id"] == "doc-a"
