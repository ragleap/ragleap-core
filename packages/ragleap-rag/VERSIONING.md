# ragleap-rag versioning policy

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

- Corrective retrieval: the `retrieval_grader` option of `ask()` and `aask()`.

## Public surface today (generated from the code)

- `IngestResult` (`ragleap/__init__.py`)
- `RagLeap` (`ragleap/__init__.py`): constructor, `for_tenant()`, `init_schema()`, `cache_stats()`, `ingest()`, `ingest_url()`, `ingest_image()`, `ingest_audio()`, `ingest_video()`, `ingest_text()`, `ask()`, `retrieve()`, `ask_stream()`, `get_history()`, `clear_session()`, `evaluate()`, `list_documents()`, `iter_documents()`, `delete_document()`, `update_document()`, `aingest()`, `aingest_text()`, `aingest_url()`, `aingest_image()`, `aingest_audio()`, `aingest_video()`, `aupdate_document()`, `ingest_batch()`, `aask()`, `aask_stream()`, `alist_documents()`, `adelete_document()`
- `TenantRequiredError` (`ragleap/tenant.py`)
- `TenantRagLeap` (`ragleap/tenant.py`): constructor, `ingest()`, `ingest_url()`, `ingest_image()`, `ingest_audio()`, `ingest_video()`, `ingest_text()`, `ask()`, `retrieve()`, `ask_stream()`, `get_history()`, `clear_session()`, `iter_documents()`, `list_documents()`, `delete_document()`, `update_document()`, `aingest()`, `aingest_text()`, `aingest_url()`, `aingest_image()`, `aingest_audio()`, `aingest_video()`, `aupdate_document()`, `aask()`, `alist_documents()`, `adelete_document()`
- `VectorBackend` (`ragleap/vectorstores/base.py`): `init_schema()`, `insert_document()`, `insert_chunk()`, `search_dense()`, `search_sparse()`, `search_hybrid()`, `supports_sparse()`, `list_documents()`, `delete_document()`, `get_document_filename()`, `get_document_metadata()`
