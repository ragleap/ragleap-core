"""Malformed document identifiers are treated as missing by pgvector lookups."""

import pytest

from ragleap.vectorstores.pgvector import PgVectorBackend


class _NoConnectionPool:
    def get_connection(self):
        raise AssertionError("invalid UUIDs must not reach PostgreSQL")


@pytest.mark.parametrize("document_id", ["nope", "", None])
def test_pgvector_document_lookups_treat_invalid_ids_as_missing(document_id):
    backend = object.__new__(PgVectorBackend)
    backend._pool = _NoConnectionPool()

    assert backend.get_document_metadata(document_id) is None
    assert backend.get_document_filename(document_id) is None
