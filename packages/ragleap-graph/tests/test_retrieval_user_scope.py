"""GraphRetriever passes user_id to every graph read."""
from ragleap_graph.retrieval import GraphRetrievalConfig, GraphRetriever


class Graph:
    def __init__(self):
        self.calls = []

    def extract_query_entities(self, query, max_entities=10, domain_terms=None):
        return ["alice"]

    def _read(self, names, **kw):
        self.calls.append(kw)
        return []

    find_documents_by_entities = search_related_entities = find_communities = _read


def _run(**kw):
    graph = Graph()
    config = GraphRetrievalConfig(mode="graph_only", include_communities=True)
    GraphRetriever(graph, None, config).retrieve("q", namespace="acme", **kw)
    return graph.calls


def test_user_id_reaches_every_graph_read():
    calls = _run(user_id="u1")
    assert len(calls) == 3
    assert all(c["user_id"] == "u1" and c["namespace"] == "acme" for c in calls)


def test_without_user_id_the_calls_are_unchanged():
    assert all("user_id" not in c and c["namespace"] == "acme" for c in _run())
