"""get_document_metadata() on all five backends. Chroma and LanceDB are real; the others use stand-ins."""
import json
import sqlite3

import pytest

from ragleap_vectorstores.opensearch_backend import OpenSearchBackend
from ragleap_vectorstores.redis_backend import RedisBackend
from ragleap_vectorstores.upstash_backend import UpstashBackend

META = {"tenant_id": "acme", "tags": ["a"], "n": 1}


def _check(backend):
    assert backend.get_document_metadata("d") == META
    assert backend.get_document_metadata("empty") == {}
    assert backend.get_document_metadata("missing") is None


@pytest.mark.parametrize("cls", [RedisBackend, UpstashBackend])
def test_registry_backends(cls):
    backend = object.__new__(cls)
    backend._conn = sqlite3.connect(":memory:")
    backend._conn.execute("CREATE TABLE documents (id TEXT, filename TEXT, metadata TEXT, uploaded_at TEXT)")
    for key, value in (("d", json.dumps(META)), ("empty", None)):
        backend._conn.execute("INSERT INTO documents VALUES (?, 'f', ?, 'x')", (key, value))
    _check(backend)


def test_chroma(tmp_path):
    pytest.importorskip("chromadb")
    from ragleap_vectorstores.chroma_backend import ChromaBackend

    backend = ChromaBackend(persist_directory=str(tmp_path / "c"))
    backend.insert_document("d", "f", META)
    backend.insert_document("empty", "f", {})
    _check(backend)


def test_lancedb(tmp_path):
    pytest.importorskip("lancedb")
    from ragleap_vectorstores.lancedb_backend import LanceDBBackend

    backend = LanceDBBackend(uri=str(tmp_path / "l"))
    backend.insert_document("d", "f", META)
    backend.insert_document("empty", "f", {})
    _check(backend)


def test_opensearch():
    class Client:
        def get(self, index, id):
            docs = {"d": {"metadata": json.dumps(META)}, "empty": {}}
            return {"_source": docs[id]}

    backend = object.__new__(OpenSearchBackend)
    backend._client = Client()
    backend.documents_index_name = "docs"
    _check(backend)
