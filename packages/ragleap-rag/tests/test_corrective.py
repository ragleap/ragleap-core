"""Corrective retrieval: off by default, one retry, same filters, fails open."""
import pytest

from ragleap import RagLeap

pytestmark = pytest.mark.no_database


def _chunk(i):
    return {"chunk_id": i, "text": i, "document_id": i, "chunk_index": 0}


class Backend:
    def __init__(self, fail_second=False):
        self.calls = []
        self.fail_second = fail_second

    def search_dense(self, embedding, top_k, metadata_filter=None):
        self.calls.append((embedding, metadata_filter))
        if len(self.calls) == 1:
            return [_chunk("a")]
        if self.fail_second:
            raise RuntimeError("example failure")
        return [_chunk("b"), _chunk("a")]


class Generator:
    def __init__(self, rewrite="rewritten"):
        self.rewrite = rewrite
        self.seen = []

    def generate_answer(self, query=None, chunks=None, *args, **kwargs):
        if "system_prompt" in kwargs and not chunks:
            return {"answer": self.rewrite}
        chunks = chunks if chunks is not None else args[0]
        self.seen = [c["chunk_id"] for c in chunks]
        return {"answer": "ok", "chunks_sent": len(chunks)}


class Cost:
    cumulative_cost_usd = 0.0

    def is_over_budget(self):
        return False

    def record(self, *args):
        return None


def _rag(backend, generator):
    rag = RagLeap.__new__(RagLeap)
    rag._require_tenant = False
    rag._budget_fallback = None
    rag._cost_tracker = Cost()
    rag._generator = generator
    rag._vector_backend = backend
    rag._reranker = None
    rag._on_query = rag._on_answer = None
    rag._output_guardrails = None
    rag._embed_query_cached = lambda text: text
    return rag


def _ask(rag, **kw):
    return rag.ask("q", hybrid=False, metadata_filter={"tenant_id": "acme"}, **kw)


def test_off_by_default():
    backend = Backend()
    result = _ask(_rag(backend, Generator()))
    assert "corrective" not in result and len(backend.calls) == 1


def test_accepted_results_are_not_searched_again():
    backend = Backend()
    result = _ask(_rag(backend, Generator()), retrieval_grader=lambda q, c: True)
    assert result["corrective"]["triggered"] is False and len(backend.calls) == 1


def test_rejected_results_are_searched_once_more_with_the_same_filter():
    backend, generator = Backend(), Generator()
    result = _ask(_rag(backend, generator), retrieval_grader=lambda q, c: False)
    assert result["corrective"] == {"triggered": True, "rewritten_query": "rewritten", "error": None}
    assert backend.calls == [("q", {"tenant_id": "acme"}), ("rewritten", {"tenant_id": "acme"})]
    assert generator.seen == ["a", "b"]


def test_top_k_still_limits_the_merged_result():
    generator = Generator()
    _ask(_rag(Backend(), generator), top_k=1, retrieval_grader=lambda q, c: False)
    assert generator.seen == ["a"]


@pytest.mark.parametrize("backend, rewrite, grader, error", [
    (Backend(), "rewritten", lambda q, c: 1 / 0, "grader_failed"),
    (Backend(), "", lambda q, c: False, "rewrite_failed"),
    (Backend(fail_second=True), "rewritten", lambda q, c: False, "search_failed"),
])
def test_every_failure_keeps_the_first_results(backend, rewrite, grader, error):
    generator = Generator(rewrite)
    result = _ask(_rag(backend, generator), retrieval_grader=grader)
    assert result["corrective"]["error"] == error and generator.seen == ["a"]


def test_the_grader_cannot_change_the_chunks():
    generator = Generator()

    def grader(query, chunks):
        chunks[0]["chunk_id"] = "changed"
        return True

    _ask(_rag(Backend(), generator), retrieval_grader=grader)
    assert generator.seen == ["a"]
