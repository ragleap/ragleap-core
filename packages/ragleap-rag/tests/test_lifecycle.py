"""Tests for document lifecycle: list_documents, delete_document, and update_document."""


def test_list_documents_returns_ingested_docs(rag):
    rag.ingest_text(filename="a.txt", text="content about apples")
    rag.ingest_text(filename="b.txt", text="content about bananas")

    docs = rag.list_documents()
    filenames = {d["filename"] for d in docs}
    assert filenames == {"a.txt", "b.txt"}


def test_list_documents_includes_chunk_count(rag):
    rag.ingest_text(filename="a.txt", text="content about apples")
    docs = rag.list_documents()
    assert docs[0]["chunk_count"] >= 1


def test_list_documents_ordered_most_recent_first(rag):
    rag.ingest_text(filename="first.txt", text="first content")
    rag.ingest_text(filename="second.txt", text="second content")
    docs = rag.list_documents()
    assert docs[0]["filename"] == "second.txt"
    assert docs[1]["filename"] == "first.txt"


def test_delete_document_removes_it_and_returns_true(rag):
    result = rag.ingest_text(filename="temp.txt", text="temporary content")
    deleted = rag.delete_document(result.document_id)
    assert deleted is True
    assert result.document_id not in {d["document_id"] for d in rag.list_documents()}


def test_delete_document_unknown_id_returns_false(rag):
    deleted = rag.delete_document("00000000-0000-0000-0000-000000000000")
    assert deleted is False


def test_delete_document_cascades_to_chunks(rag, database_url):
    result = rag.ingest_text(filename="temp.txt", text="temporary content")
    rag.delete_document(result.document_id)

    import psycopg2
    conn = psycopg2.connect(database_url)
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM chunks WHERE document_id = %s", (result.document_id,))
    remaining = cur.fetchone()[0]
    cur.close()
    conn.close()
    assert remaining == 0


def test_update_document_creates_new_document_id(rag):
    original = rag.ingest_text(filename="v1.txt", text="version one content")
    updated = rag.update_document(original.document_id, text="version two content")
    assert updated.document_id != original.document_id
    assert original.document_id not in {d["document_id"] for d in rag.list_documents()}


def test_update_document_preserves_filename_if_not_given(rag):
    original = rag.ingest_text(filename="stable-name.txt", text="version one")
    updated_id = rag.update_document(original.document_id, text="version two").document_id
    docs = {d["document_id"]: d["filename"] for d in rag.list_documents()}
    assert docs[updated_id] == "stable-name.txt"


def test_update_document_renames_when_filename_given(rag):
    original = rag.ingest_text(filename="old-name.txt", text="content")
    updated = rag.update_document(original.document_id, text="content v2", filename="new-name.txt")
    docs = {d["document_id"]: d["filename"] for d in rag.list_documents()}
    assert docs[updated.document_id] == "new-name.txt"


def test_update_document_preserves_metadata_by_default(rag):
    original = rag.ingest_text(filename="tagged.txt", text="content", metadata={"tenant": "acme"})
    updated = rag.update_document(original.document_id, text="content v2")
    docs = {d["document_id"]: d for d in rag.list_documents()}
    assert docs[updated.document_id]["metadata"] == {"tenant": "acme"}


def test_update_document_keeps_legacy_behavior_when_backend_cannot_read_metadata(
    monkeypatch, caplog
):
    from ragleap import RagLeap

    class LegacyBackend:
        def get_document_filename(self, _document_id):
            return "legacy.txt"

        def get_document_metadata(self, _document_id):
            raise NotImplementedError

    rag = RagLeap.__new__(RagLeap)
    rag._vector_backend = LegacyBackend()
    rag._require_tenant = False
    captured = {}
    result = object()

    monkeypatch.setattr(RagLeap, "delete_document", lambda self, _document_id: True)

    def capture_ingest(self, filename, text, metadata=None):
        captured.update(filename=filename, text=text, metadata=metadata)
        return result

    monkeypatch.setattr(RagLeap, "ingest_text", capture_ingest)

    assert rag.update_document("document-id", text="content v2") is result
    assert captured == {
        "filename": "legacy.txt",
        "text": "content v2",
        "metadata": {},
    }
    assert "cannot read document metadata" in caplog.text


def test_update_document_with_filename_and_unknown_id_ingests_new_document(
    monkeypatch,
):
    from ragleap import RagLeap

    class Backend:
        def get_document_filename(self, _document_id):
            return None

    rag = RagLeap.__new__(RagLeap)
    rag._vector_backend = Backend()
    rag._require_tenant = False
    captured = {}
    result = object()

    def capture_ingest(self, filename, text, metadata=None):
        captured.update(filename=filename, text=text, metadata=metadata)
        return result

    monkeypatch.setattr(RagLeap, "ingest_text", capture_ingest)

    assert rag.update_document("missing-id", "new content", filename="new.txt") is result
    assert captured == {
        "filename": "new.txt",
        "text": "new content",
        "metadata": None,
    }


def test_update_document_replaces_metadata_when_supplied(rag):
    original = rag.ingest_text(filename="tagged.txt", text="content", metadata={"tenant": "acme"})
    updated = rag.update_document(
        original.document_id, text="content v2", metadata={"tenant": "globex"}
    )
    docs = {d["document_id"]: d for d in rag.list_documents()}
    assert docs[updated.document_id]["metadata"] == {"tenant": "globex"}


def test_update_document_can_clear_metadata(rag):
    original = rag.ingest_text(filename="tagged.txt", text="content", metadata={"tenant": "acme"})
    updated = rag.update_document(original.document_id, text="content v2", metadata={})
    docs = {d["document_id"]: d for d in rag.list_documents()}
    assert docs[updated.document_id]["metadata"] == {}
