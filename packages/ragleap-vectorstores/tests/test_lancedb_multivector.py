"""
Late interaction (multi-vector, MaxSim) on LanceDBBackend. Runs for real against an embedded LanceDB in a temp
directory. The expected scores come from a plain-Python MaxSim (sum over query vectors of the best cosine), so the
tests check LanceDB's ranking and scores against an independent reference.
"""
import math
import random

import pytest

from ragleap_vectorstores.lancedb_backend import LanceDBBackend

DIM = 6


def _unit(v):
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v]


def _vectors(rng, count):
    return [_unit([rng.gauss(0, 1) for _ in range(DIM)]) for _ in range(count)]


def _maxsim(query, doc):
    """Sum over the query vectors of the best cosine against the document vectors (all vectors are unit length)."""
    return sum(max(sum(a * b for a, b in zip(q, d)) for d in doc) for q in query)


@pytest.fixture
def backend(tmp_path):
    b = LanceDBBackend(uri=str(tmp_path / "lancedb_data"))
    b.init_schema(dimensions=3)
    b.init_multivector_schema(dimensions=DIM)
    yield b


def _seed(backend, n_docs=6, seed=11):
    rng = random.Random(seed)
    docs = {}
    for i in range(n_docs):
        doc_id = f"d{i}"
        vecs = _vectors(rng, rng.randint(3, 6))
        docs[doc_id] = vecs
        tenant = "acme" if i % 2 == 0 else "ACME"
        backend.insert_document(doc_id, f"{doc_id}.txt", {})
        backend.insert_chunk_multivector(doc_id, f"{doc_id}.txt", 0, f"text of {doc_id}", len(vecs), vecs, {"tenant_id": tenant})
    return docs, rng


def test_ranking_and_scores_match_a_plain_maxsim_reference(backend):
    docs, rng = _seed(backend)
    for _ in range(5):
        query = _vectors(rng, rng.randint(1, 4))
        expected = sorted(((_maxsim(query, v), k) for k, v in docs.items()), reverse=True)
        got = backend.search_multivector(query, top_k=6)
        assert [r["document_id"] for r in got] == [k for _, k in expected]
        for r, (score, _) in zip(got, expected):
            assert r["maxsim_score"] == pytest.approx(score, abs=1e-4)


def test_similarity_score_uses_the_same_zero_to_one_scale_as_dense_search(backend):
    docs, rng = _seed(backend)
    query = _vectors(rng, 3)
    for r in backend.search_multivector(query, top_k=6):
        mean_distance = (len(query) - r["maxsim_score"]) / len(query)
        assert r["similarity_score"] == pytest.approx(max(0.0, min(1.0, 1.0 - mean_distance / 2.0)), abs=1e-3)
        assert 0.0 <= r["similarity_score"] <= 1.0


def test_result_shape(backend):
    docs, rng = _seed(backend, n_docs=2)
    r = backend.search_multivector(_vectors(rng, 2), top_k=1)[0]
    assert set(r) == {"chunk_id", "text", "maxsim_score", "similarity_score", "document_id", "document_name", "chunk_index"}
    assert r["chunk_id"] == f"{r['document_id']}:0" and r["chunk_index"] == 0 and r["text"] == f"text of {r['document_id']}"


def test_a_single_query_vector_works(backend):
    docs, rng = _seed(backend)
    query = _vectors(rng, 1)
    expected = max(docs, key=lambda k: _maxsim(query, docs[k]))
    assert backend.search_multivector(query, top_k=1)[0]["document_id"] == expected


def test_top_k_limits_the_result(backend):
    docs, rng = _seed(backend)
    assert len(backend.search_multivector(_vectors(rng, 2), top_k=2)) == 2


def test_tenants_whose_ids_differ_only_in_case_do_not_see_each_other(backend):
    docs, rng = _seed(backend)
    query = _vectors(rng, 2)
    lower = backend.search_multivector(query, top_k=6, metadata_filter={"tenant_id": "acme"})
    upper = backend.search_multivector(query, top_k=6, metadata_filter={"tenant_id": "ACME"})
    assert sorted(r["document_id"] for r in lower) == ["d0", "d2", "d4"]
    assert sorted(r["document_id"] for r in upper) == ["d1", "d3", "d5"]
    # inside one tenant the order is still the MaxSim order
    expected = [k for _, k in sorted(((_maxsim(query, docs[k]), k) for k in ("d0", "d2", "d4")), reverse=True)]
    assert [r["document_id"] for r in lower] == expected


def test_the_filter_is_applied_before_the_top_k_cut(backend):
    # the two "acme" chunks are the WORST matches of five: a filter applied after the cut would return nothing
    query = [[1.0] + [0.0] * (DIM - 1)]
    close = [[1.0] + [0.0] * (DIM - 1)]
    far = [[0.0, 1.0] + [0.0] * (DIM - 2)]
    for i in range(3):
        backend.insert_chunk_multivector(f"near{i}", f"near{i}.txt", 0, "near", 1, close, {"tenant_id": "ACME"})
    for i in range(2):
        backend.insert_chunk_multivector(f"far{i}", f"far{i}.txt", 0, "far", 1, far, {"tenant_id": "acme"})
    got = backend.search_multivector(query, top_k=2, metadata_filter={"tenant_id": "acme"})
    assert sorted(r["document_id"] for r in got) == ["far0", "far1"]
    assert [r["document_id"][:4] for r in backend.search_multivector(query, top_k=2)] == ["near", "near"]


def test_untagged_chunks_never_match_a_tenant_filter(backend):
    rng = random.Random(3)
    vecs = _vectors(rng, 3)
    backend.insert_chunk_multivector("u", "u.txt", 0, "no tenant", 3, vecs, {})
    assert backend.search_multivector(vecs[:1], top_k=5, metadata_filter={"tenant_id": "acme"}) == []
    assert len(backend.search_multivector(vecs[:1], top_k=5)) == 1


def test_unknown_filter_key_raises(backend):
    docs, rng = _seed(backend, n_docs=2)
    with pytest.raises(ValueError):
        backend.search_multivector(_vectors(rng, 1), top_k=3, metadata_filter={"colour": "red"})


def test_same_chunk_inserted_twice_is_replaced_not_duplicated(backend):
    rng = random.Random(5)
    first, second = _vectors(rng, 3), _vectors(rng, 4)
    backend.insert_chunk_multivector("d", "d.txt", 0, "old text", 3, first, {})
    backend.insert_chunk_multivector("d", "d.txt", 0, "new text", 4, second, {})
    got = backend.search_multivector(second[:1], top_k=5)
    assert len(got) == 1 and got[0]["text"] == "new text"
    assert got[0]["maxsim_score"] == pytest.approx(_maxsim(second[:1], second), abs=1e-4)


@pytest.mark.parametrize("bad", [[], [[0.1] * (DIM - 1)], [[0.1] * DIM, [0.1] * (DIM + 1)], "abc", None, [0.1] * DIM])
def test_bad_vectors_are_rejected_before_anything_is_stored(backend, bad):
    with pytest.raises(ValueError, match=r"^(vectors|query_vectors)"):
        backend.insert_chunk_multivector("d", "d.txt", 0, "t", 1, bad, {})
    with pytest.raises(ValueError, match=r"^(vectors|query_vectors)"):
        backend.search_multivector(bad, top_k=3)
    assert backend.search_multivector([[1.0] + [0.0] * (DIM - 1)], top_k=3) == []


@pytest.mark.parametrize("bad_k", [0, -1, True, 1.5, "2"])
def test_bad_top_k_is_rejected(backend, bad_k):
    with pytest.raises(ValueError, match="top_k must be a positive integer"):
        backend.search_multivector([[1.0] + [0.0] * (DIM - 1)], top_k=bad_k)


def test_methods_need_the_schema_first(tmp_path):
    b = LanceDBBackend(uri=str(tmp_path / "x"))
    assert b.search_multivector([[1.0, 0.0]], top_k=1) == []
    with pytest.raises(RuntimeError):
        b.insert_chunk_multivector("d", "d.txt", 0, "t", 1, [[1.0, 0.0]], {})
    with pytest.raises(ValueError, match="dimensions must be a positive integer"):
        b.init_multivector_schema(0)


def test_delete_document_removes_the_multivector_chunks_too(backend):
    docs, rng = _seed(backend)
    assert backend.delete_document("d0") is True
    ids = [r["document_id"] for r in backend.search_multivector(_vectors(rng, 2), top_k=10)]
    assert "d0" not in ids and len(ids) == 5


def test_list_documents_counts_multivector_chunks(backend):
    docs, rng = _seed(backend, n_docs=2)
    rows = {r["document_id"]: r["chunk_count"] for r in backend.list_documents(limit=10, offset=0)}
    assert rows == {"d0": 1, "d1": 1}


def test_data_survives_reopening_and_init_is_idempotent(tmp_path):
    uri = str(tmp_path / "lancedb_data")
    rng = random.Random(9)
    vecs = _vectors(rng, 4)
    first = LanceDBBackend(uri=uri)
    first.init_schema(dimensions=3)
    first.init_multivector_schema(DIM)
    first.init_multivector_schema(DIM)
    first.insert_chunk_multivector("d", "d.txt", 0, "kept", 4, vecs, {})
    second = LanceDBBackend(uri=uri)
    second.init_schema(dimensions=3)
    second.init_multivector_schema(DIM)
    got = second.search_multivector(vecs[:2], top_k=3)
    assert len(got) == 1 and got[0]["text"] == "kept"


def test_the_single_vector_path_is_unchanged_by_the_multivector_table(backend):
    backend.insert_chunk("one", "one.txt", 0, "dense text", 2, [0.1, 0.2, 0.3], {})
    got = backend.search_dense([0.1, 0.2, 0.3], top_k=5)
    assert [r["document_id"] for r in got] == ["one"]
    assert backend.multivector_table_name == "ragleap_multivector"


def _writer_with_one_chunk(uri):
    rng = random.Random(21)
    vecs = _vectors(rng, 3)
    writer = LanceDBBackend(uri=uri)
    writer.init_schema(dimensions=3)
    writer.init_multivector_schema(DIM)
    writer.insert_document("gone", "gone.txt", {})
    writer.insert_chunk_multivector("gone", "gone.txt", 0, "secret", 3, vecs, {"tenant_id": "acme"})
    return vecs


def _dense_only_instance(uri):
    """Like the instance ragleap-rag builds: it only knows the dense table."""
    b = LanceDBBackend(uri=uri)
    b.init_schema(dimensions=3)
    return b


def test_delete_through_an_instance_that_never_initialised_the_multivector_table_still_removes_the_chunks(tmp_path):
    uri = str(tmp_path / "lancedb_data")
    vecs = _writer_with_one_chunk(uri)
    assert _dense_only_instance(uri).delete_document("gone") is True
    reader = _dense_only_instance(uri)
    reader.init_multivector_schema(DIM)
    assert reader.search_multivector(vecs[:1], top_k=5) == []


def test_list_documents_through_a_dense_only_instance_counts_the_multivector_chunks(tmp_path):
    uri = str(tmp_path / "lancedb_data")
    _writer_with_one_chunk(uri)
    rows = {r["document_id"]: r["chunk_count"] for r in _dense_only_instance(uri).list_documents(limit=5, offset=0)}
    assert rows == {"gone": 1}


def test_vector_length_does_not_change_the_scores(backend):
    rng = random.Random(17)
    base = {f"s{i}": _vectors(rng, 3) for i in range(4)}
    for i, (k, v) in enumerate(base.items()):
        scaled = [[x * (3.0 + i) for x in vec] for vec in v]
        backend.insert_chunk_multivector(k, f"{k}.txt", 0, k, 3, scaled, {})
    query = _vectors(rng, 2)
    expected = sorted(((_maxsim(query, v), k) for k, v in base.items()), reverse=True)
    got = backend.search_multivector([[x * 0.25 for x in q] for q in query], top_k=4)
    assert [r["document_id"] for r in got] == [k for _, k in expected]
    for r, (score, _) in zip(got, expected):
        assert r["maxsim_score"] == pytest.approx(score, abs=1e-4)


def test_all_zero_vectors_are_rejected(backend):
    zero, one = [0.0] * DIM, [1.0] + [0.0] * (DIM - 1)
    for bad in ([zero], [one, zero]):
        with pytest.raises(ValueError, match=r"^vectors\[\d\] is all zeros"):
            backend.insert_chunk_multivector("z", "z.txt", 0, "zeros", 1, bad, {})
        with pytest.raises(ValueError, match=r"^query_vectors\[\d\] is all zeros"):
            backend.search_multivector(bad, top_k=3)
    assert backend.search_multivector([one], top_k=3) == []
