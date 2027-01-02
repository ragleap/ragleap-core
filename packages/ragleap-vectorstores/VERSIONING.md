# ragleap-vectorstores versioning policy

**Status: rules adopted on 2027-01-02.** The package is still before 1.0.0, and the gates below are not yet met.

## Rules

- Stable means: no removal, rename or behaviour-breaking default change of anything listed below without a major version.
- New optional parameters and new methods with unchanged defaults are allowed in a minor version.
- A removal gets a `DeprecationWarning` for at least one minor version first, and the CHANGELOG names the replacement.
- Names starting with `_`, storage layouts and performance are not covered.

## Gates before 1.0.0

1. The public surface below is reviewed, and anything not meant to be public is renamed or marked experimental.
2. The deprecation warning rule is in place.
3. Every listed backend or feature is tested against a real server, or marked experimental.
4. Load and large-data tests are run and their results published.
5. Any claim that a feature improves answers is measured.
6. API documentation and an upgrade guide exist.

## Experimental

These may change in a minor version and are not covered by the rules above.

- Multi-vector search on `LanceDBBackend`: `init_multivector_schema()`, `insert_chunk_multivector()`, `search_multivector()`.

## Public surface today (generated from the code)

- `ChromaBackend` (`ragleap_vectorstores/chroma_backend.py`): constructor, `init_schema()`, `insert_document()`, `insert_chunk()`, `search_dense()`, `supports_sparse()`, `list_documents()`, `delete_document()`, `get_document_metadata()`, `get_document_filename()`
- `LanceDBBackend` (`ragleap_vectorstores/lancedb_backend.py`): constructor, `init_schema()`, `insert_document()`, `insert_chunk()`, `search_dense()`, `multivector_table_name`, `init_multivector_schema()`, `insert_chunk_multivector()`, `search_multivector()`, `supports_sparse()`, `list_documents()`, `delete_document()`, `get_document_metadata()`, `get_document_filename()`
- `OpenSearchBackend` (`ragleap_vectorstores/opensearch_backend.py`): constructor, `init_schema()`, `insert_document()`, `insert_chunk()`, `bulk_insert_chunks()`, `search_dense()`, `supports_sparse()`, `list_documents()`, `delete_document()`, `get_document_metadata()`, `get_document_filename()`
- `RedisBackend` (`ragleap_vectorstores/redis_backend.py`): constructor, `init_schema()`, `insert_document()`, `insert_chunk()`, `search_dense()`, `supports_sparse()`, `list_documents()`, `delete_document()`, `get_document_metadata()`, `get_document_filename()`
- `UpstashBackend` (`ragleap_vectorstores/upstash_backend.py`): constructor, `init_schema()`, `insert_document()`, `insert_chunk()`, `search_dense()`, `supports_sparse()`, `list_documents()`, `delete_document()`, `get_document_metadata()`, `get_document_filename()`
